#!/usr/bin/env python3
"""PanSSH - interactive SSH sessions for Pantheon sites.

PROTOTYPE of the Python rewrite: a real remote terminal session, rather than
an emulated one. No built-in (dot) commands yet.

Author: Andy Inman - ainman@netgenius.co.uk
License: MIT
SPDX-License-Identifier: MIT
"""

import getpass
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import termios
import threading
import tty
from pathlib import Path
from shlex import quote

VERSION = "PanSSH 2.0.0-dev"

SITES_FILE = Path.home() / ".panssh.sites"
STORAGE_DIR = Path.home() / ".panssh"
HISTORY_LINES = 1000

REMOTE_HOME = "/tmp/panssh-home.{}.{}".format(
    getpass.getuser(), socket.gethostname().split(".")[0])
REMOTE_ENV = "export HOME={0} XDG_CACHE_HOME={0}/.cache WP_CLI_CACHE_DIR={0}/.cache/wp-cli".format(
    quote(REMOTE_HOME))

# Init file for the remote interactive bash. @NAME@ placeholders are replaced
# with values which are already shell-quoted.
REMOTE_RC = r"""
tty > @DIR@/tty
echo $$ > @DIR@/pid
stty rows @ROWS@ cols @COLS@
@ENV@
export SHELL=/bin/bash LANG="${LANG:-C.UTF-8}" TERM=@TERM@
# Use a common terminal type if ours is unknown here.
tput cols >/dev/null 2>&1 || TERM=xterm-256color
PS1=@PS1@
# Load earlier history, but write only this session's commands to HISTFILE.
HISTCONTROL=ignorespace:ignoredups
HISTSIZE=5000
HISTFILE=@DIR@/seed
history -c; history -r
HISTFILE=@DIR@/history
shopt -s histappend checkwinsize
PROMPT_COMMAND='history -a'
cd /code
"""


def message(text):
    print(text, file=sys.stderr, flush=True)


class Connection:
    """Runs commands on one Pantheon environment."""

    def __init__(self, site_id, env):
        self.target = f"{env}.{site_id}@appserver.{env}.{site_id}.drush.in"
        # ssh splits this value on whitespace and expands % tokens, so quote it
        # and escape any % as %%.
        known_hosts = str(STORAGE_DIR / "known_hosts").replace("%", "%%")
        self.options = [
            "-o", "ConnectTimeout=30",
            "-o", "LogLevel=info",
            "-o", "Port=2222",
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", f'UserKnownHostsFile="{known_hosts}"',
        ]
        self.socket_dir = None

    def share(self):
        """Use one connection for all further commands."""
        # Not $TMPDIR: socket paths are limited to about 100 characters, and
        # on macOS that is already half used.
        self.socket_dir = tempfile.mkdtemp(prefix="panssh-", dir="/tmp")
        self.options += [
            # Notice a dead connection within about 45 seconds.
            "-o", "ServerAliveInterval=15",
            "-o", "ControlMaster=auto",
            "-o", f"ControlPath={self.socket_dir}/ssh",
            # Closed explicitly by close(). The limit applies if we are killed.
            "-o", "ControlPersist=60",
        ]

    def close(self):
        if self.socket_dir:
            subprocess.run(["ssh", "-O", "exit", *self.options, self.target],
                           stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            shutil.rmtree(self.socket_dir, ignore_errors=True)
            self.socket_dir = None

    def command(self, script, use_stdin=False):
        """Return the ssh command line which runs a bash script on the remote.

        Pantheon refuses any command which doesn't start with `echo`, but then
        gives the whole line to bash. The script itself arrives on bash's
        stdin, so with use_stdin, ssh's stdin is available to it as fd 3.
        """
        remote = f"echo {quote(script)} | bash"
        if use_stdin:
            remote = f"echo -n; exec 3<&0; {remote}"
        return ["ssh", *self.options, self.target, remote]

    def run(self, script, input=None, **kwargs):
        """Run a bash script on the remote, with optional input (bytes) on fd 3."""
        if input is None:
            kwargs.setdefault("stdin", subprocess.DEVNULL)
        else:
            kwargs["input"] = input
        return subprocess.run(self.command(script, input is not None), **kwargs)


class Session:
    """An interactive bash session in a terminal on the remote."""

    def __init__(self, connection, site, env):
        self.connection = connection
        self.site, self.env = site, env
        self.history_file = STORAGE_DIR / f"{site}.{env}.history"
        self.remote_dir = f"{REMOTE_HOME}/.panssh-{secrets.token_hex(8)}"
        self.resized = threading.Event()

    def run(self):
        """Run the session, return its exit status."""
        self.prepare()
        interrupted = True
        try:
            status = self.attach()
            # 255 is ssh's own failure status, e.g. connection lost.
            interrupted = status == 255
            return status
        finally:
            self.finish(interrupted)

    def prepare(self):
        """Create this session's remote directory, init file and history."""
        size = os.get_terminal_size(sys.stdin.fileno())
        values = {
            "DIR": quote(self.remote_dir),
            "ROWS": str(size.lines),
            "COLS": str(size.columns),
            "ENV": REMOTE_ENV,
            "TERM": quote(os.environ.get("TERM", "dumb")),
            "PS1": quote(self.prompt()),
        }
        rc = re.sub(r"@([A-Z0-9]+)@", lambda m: values[m[1]], REMOTE_RC)
        directory = quote(self.remote_dir)
        result = self.connection.run(
            f"umask 077; mkdir -p {directory} && cat <&3 > {directory}/seed"
            f" && echo {quote(rc)} > {directory}/rc || exit 1\n"
            "[ -w /code ] && echo writable || echo read-only",
            input=self.load_history(), stdout=subprocess.PIPE)
        if result.returncode != 0:
            raise SystemExit("❌ Failed to set up the remote session.")
        if result.stdout.strip() == b"writable":
            message("🟡 /code directory is writable (SFTP mode)\n")
        else:
            message("🚫 /code directory is read-only (Git mode)\n")

    def prompt(self):
        if os.environ.get("TERM", "dumb") == "dumb":
            return rf"{self.site}.{self.env}:\w\$ "

        def colour(number, text):
            return rf"\[\e[{number}m\]{text}\[\e[0m\]"
        return f"{colour(31, self.site)}.{colour(33, self.env)}:{colour(36, chr(92) + 'w')}\\$ "

    def attach(self):
        """Connect the local terminal to a remote one until the session ends."""
        shell = f"exec bash --rcfile {quote(self.remote_dir + '/rc')} -i"
        # script(1) provides the terminal, since Pantheon's ssh service won't.
        script = f"SHELL=/bin/bash exec script -qefc {quote(shell)} /dev/null <&3"

        stdin = sys.stdin.fileno()
        saved = termios.tcgetattr(stdin)
        signal.signal(signal.SIGWINCH, lambda *_: self.resized.set())
        threading.Thread(target=self.resize_loop, daemon=True).start()
        try:
            # Every key, including Ctrl-C, goes to the remote terminal.
            tty.setraw(stdin, termios.TCSADRAIN)
            return subprocess.call(self.connection.command(script, use_stdin=True))
        finally:
            signal.signal(signal.SIGWINCH, signal.SIG_DFL)
            # ssh can leave the terminal in non-blocking mode.
            for fd in (0, 1, 2):
                try:
                    os.set_blocking(fd, True)
                except OSError:
                    pass
            try:
                termios.tcsetattr(stdin, termios.TCSADRAIN, saved)
            except termios.error:
                pass  # The terminal has gone.

    def resize_loop(self):
        """Pass on changes of window size, using a second ssh channel."""
        while True:
            self.resized.wait()
            # Dragging a window edge gives many signals: wait for a pause.
            while self.resized.is_set():
                self.resized.clear()
                self.resized.wait(0.15)
            try:
                size = os.get_terminal_size(sys.stdin.fileno())
            except OSError:
                return
            self.connection.run(
                f'stty -F "$(cat {quote(self.remote_dir)}/tty)"'
                f" rows {size.lines} cols {size.columns}",
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def finish(self, interrupted):
        """Save history, remove remote files, stop anything left running."""
        directory = quote(self.remote_dir)
        script = f"cat {directory}/history 2>/dev/null; rm -rf {directory}"
        if interrupted:
            # Like a real terminal closing. Without this, a command which was
            # running would continue. The shell's PID is also its session ID.
            script = (f'pid=$(cat {directory}/pid 2>/dev/null)'
                      ' && pkill -HUP -s "$pid" && sleep 0.5\n' + script)
        try:
            result = self.connection.run(
                script, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
        except subprocess.TimeoutExpired:
            result = None
        if result is None or result.returncode != 0:
            message("🟡 Could not clean up the remote session:"
                    " its last command may still be running.")
        elif result.stdout:
            with open(self.history_file, "ab") as file:
                file.write(result.stdout)

    def load_history(self):
        """Return recent local history, keeping only the last of any duplicates."""
        try:
            lines = self.history_file.read_bytes().splitlines()
        except FileNotFoundError:
            return b""
        unique = list(dict.fromkeys(reversed(lines)))[:HISTORY_LINES]
        return b"".join(line + b"\n" for line in reversed(unique))


def find_site_id(site):
    try:
        text = SITES_FILE.read_text()
    except FileNotFoundError:
        raise SystemExit(
            f"\n{VERSION}\n\n🟡 Sites file not found at: {SITES_FILE}\n\nTo create it, run:\n"
            f"  terminus site:list --format=csv --fields=name,id > {SITES_FILE}\n")
    for line in text.splitlines():
        name, _, site_id = line.partition(",")
        if name == site and site_id:
            return site_id.split(",")[0].strip()
    raise SystemExit(f"❌ Site '{site}' not found in {SITES_FILE}")


def exit_on_signal(number, _frame):
    raise SystemExit(128 + number)


def main():
    match = re.fullmatch(r"([a-zA-Z0-9-]+)\.([a-zA-Z0-9-]+)", sys.argv[1] if sys.argv[1:] else "")
    if not match:
        raise SystemExit(
            f"\n{VERSION}\n\nUsage examples:\n\n  panssh site.env\n  panssh site.env \"commands\"\n"
            "  panssh site.env < script.sh\n  echo \"commands\" | panssh site.env\n")
    site, env = match.groups()
    connection = Connection(find_site_id(site), env)
    STORAGE_DIR.mkdir(mode=0o700, exist_ok=True)

    # Non-interactive: commands from the command line or stdin.
    if len(sys.argv) > 2 or not sys.stdin.isatty():
        commands = " ".join(sys.argv[2:]) if len(sys.argv) > 2 else sys.stdin.read()
        return connection.run(f"{REMOTE_ENV}; {commands}").returncode

    # Clean up if our terminal is closed or we are asked to stop.
    signal.signal(signal.SIGHUP, exit_on_signal)
    signal.signal(signal.SIGTERM, exit_on_signal)
    try:
        connection.share()
        status = connection.run("exit").returncode
        if status != 0:
            message(f"\n{VERSION}: Failed to connect to {site}.{env}\n")
            return status
        message(f"\n{VERSION}: Connected to {site}.{env}\n")
        status = Session(connection, site, env).run()
        message(f"\nConnection to {site}.{env} closed.")
        return status
    finally:
        connection.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
