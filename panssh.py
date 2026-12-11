#!/usr/bin/env python3
"""PanSSH - interactive SSH sessions for Pantheon sites.

PROTOTYPE of the Python rewrite: a real remote terminal session, rather than
an emulated one. Pressing Ctrl-] opens a local prompt for PanSSH's own commands.

Security: the remote isn't trusted, since any code on the site runs as the same
user as our shell. So local actions are only ever started by the local keyboard,
never by the remote, and the remote never chooses a local path or command.

Author: Andy Inman - ainman@netgenius.co.uk
License: MIT
SPDX-License-Identifier: MIT
"""

import getpass
import hashlib
import os
import re
import secrets
import select
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import termios
import threading
import time
import tty
from pathlib import Path
from shlex import quote

try:
    import readline
except ImportError:
    readline = None  # Not in every Python build. Only completion is lost.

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

# PanSSH's own commands are not available here, so explain if they are tried.
_panssh_hint() { echo "Press @KEY@ first, then type the command without the dot." >&2; return 127; }
for _name in edit ed view vw help; do eval ".$_name() { _panssh_hint; }"; done
unset _name

cd /code
"""

# Start of scripts which use the interactive shell's current directory.
CD_SHELL = 'cd -P "/proc/$(cat @DIR@/pid)/cwd" || exit 1\n'

# Reports the state of a file and its full path, with symlinks resolved.
INSPECT = CD_SHELL + r"""
file=$(realpath -m -- @FILE@) || exit 1
if [ -e "$file" ]; then
    if [ ! -f "$file" ]; then state=irregular
    elif [ ! -r "$file" ]; then state=unreadable
    elif [ ! -w "$file" ]; then state=readonly
    else state=writable; fi
elif [ ! -d "${file%/*}/" ]; then state=nodir
elif [ ! -w "${file%/*}/" ]; then state=dir-readonly
else state=new; fi
printf '%s %s' "$state" "$file"
"""

# Lists file names starting with the given text, NUL-terminated.
COMPLETE = CD_SHELL + r"""
shopt -s nullglob
for name in @PREFIX@*; do
    [ -d "$name" ] && name+=/
    printf '%s\0' "$name"
done | head -z -n 1000
"""

# Saves an edited file, given on fd 3. Writes into any existing file, which keeps
# its permissions, rather than replacing it.
UPLOAD = r"""
sum() { sha256sum | cut -c1-64; }
file=@FILE@ new=@DIR@/upload
trap 'rm -f "$new"' EXIT
cat <&3 > "$new" && [ "$(sum < "$new")" = @NEW@ ] || exit 1
current=none
[ -e "$file" ] && current=$(sum < "$file")
[ @EXPECTED@ = any ] || [ "$current" = @EXPECTED@ ] || exit 9
cat "$new" > "$file"
"""
UPLOAD_CONFLICT = 9

HELP = """
PanSSH commands:

  edit [+line] <file>   Edit a remote file in your local editor (or: ed)
  view [+line] <file>   View a remote file in your local editor (or: vw)
  send-key              Send {key} to the remote (or: press {key} again)
  help                  Show this list

Press Enter on an empty line to return to the remote shell.
Set $PANSSH_KEY to use a different key, e.g. PANSSH_KEY='^G' for Ctrl-G.
"""


def fill(template, **values):
    """Replace @NAME@ placeholders with the given (already quoted) values."""
    return re.sub(r"@([A-Z0-9]+)@", lambda match: values[match[1]], template)


def message(text):
    try:
        print(text, file=sys.stderr, flush=True)
    except OSError:
        pass  # The terminal has gone. Cleaning up must still continue.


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


class LocalPrompt:
    """Reads PanSSH commands, completing commands and remote file names."""

    PROMPT = "panssh> "
    COMMANDS = ("edit", "help", "view")

    def __init__(self, list_files, key):
        self.list_files = list_files
        self.matches = []
        if not readline:
            return
        readline.set_auto_history(False)
        # We find the last word ourselves, since readline's idea of words
        # doesn't allow for quoting.
        readline.set_completer_delims("")
        letter = chr(key[0] | 0x40).lower()
        if "libedit" in (readline.__doc__ or ""):
            readline.parse_and_bind("bind ^I rl_complete")
            readline.parse_and_bind(f"bind -s ^{letter.upper()} send-key\\n")
        else:
            readline.parse_and_bind("tab: complete")
            readline.parse_and_bind("set enable-bracketed-paste on")
            letter = "\\\\" if letter == "\\" else letter
            readline.parse_and_bind(f'"\\C-{letter}": "\\C-a\\C-ksend-key\\C-m"')
            readline.set_completion_display_matches_hook(self.show_matches)

    def read(self):
        """Return the words of a command, or an empty list if cancelled."""
        if readline:
            readline.set_completer(self.complete)
        try:
            line = input(self.PROMPT)
        except (EOFError, KeyboardInterrupt):
            print()
            return []
        finally:
            if readline:
                readline.set_completer(None)
        if readline and line.strip() and line != "send-key":
            readline.add_history(line)
        # The added space ends the last word, leaving an empty one to remove.
        words, _, unmatched = split_words(line + " ")
        if unmatched:
            message("❌ Unmatched quote.")
            return []
        return words[:-1]

    def complete(self, line, state):
        if state == 0:
            try:
                self.matches = self.find_matches(line)
            except (OSError, subprocess.SubprocessError):
                self.matches = []
        return self.matches[state] if state < len(self.matches) else None

    def find_matches(self, line):
        words, start, _ = split_words(line)
        word = words[-1]
        if not line[:start].strip():
            return [line[:start] + name + " " for name in self.COMMANDS if name.startswith(word)]
        return [line[:start] + escape(name) + ("" if name.endswith("/") else " ")
                for name in self.list_files(word)]

    def show_matches(self, _substitution, matches, _longest):
        """List only the last part of each match, rather than the whole line."""
        names = []
        for match in matches:
            # A complete match ends with a space, so its last word is empty.
            name = [word for word in split_words(match)[0] if word][-1]
            names.append(name.rstrip("/").rpartition("/")[2] + ("/" if name.endswith("/") else ""))
        width = max(map(len, names)) + 2
        columns = max(1, shutil.get_terminal_size().columns // width)
        print()
        for i in range(0, len(names), columns):
            print("".join(name.ljust(width) for name in names[i:i + columns]).rstrip())
        print(self.PROMPT + readline.get_line_buffer(), end="", flush=True)


class Session:
    """An interactive bash session in a terminal on the remote."""

    def __init__(self, connection, site, env, key):
        self.connection = connection
        self.site, self.env = site, env
        self.history_file = STORAGE_DIR / f"{site}.{env}.history"
        self.remote_dir = f"{REMOTE_HOME}/.panssh-{secrets.token_hex(8)}"
        self.resized = threading.Event()
        self.stdin = sys.stdin.fileno()
        self.saved_tty = None
        self.key = key
        self.key_name = f"Ctrl-{chr(key[0] | 0x40)}"
        self.bracketed_paste = False
        self.local_prompt = LocalPrompt(self.list_files, key)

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
        size = os.get_terminal_size(self.stdin)
        rc = fill(
            REMOTE_RC, DIR=quote(self.remote_dir), ENV=REMOTE_ENV,
            ROWS=str(size.lines), COLS=str(size.columns),
            TERM=quote(os.environ.get("TERM", "dumb")), PS1=quote(self.prompt()),
            KEY=self.key_name)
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
        message(f"ℹ️  Press {self.key_name} for PanSSH commands (edit, view, help)\n")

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

        self.saved_tty = termios.tcgetattr(self.stdin)
        signal.signal(signal.SIGWINCH, lambda *_: self.resized.set())
        threading.Thread(target=self.resize_loop, daemon=True).start()

        # In its own session, so that Ctrl-C in a local editor doesn't reach it.
        ssh = subprocess.Popen(
            self.connection.command(script, use_stdin=True), start_new_session=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            self.raw_mode()
            self.forward(ssh)
            return ssh.wait()
        finally:
            if ssh.poll() is None:
                ssh.kill()
                ssh.wait()
            signal.signal(signal.SIGWINCH, signal.SIG_DFL)
            self.normal_mode()

    def forward(self, ssh):
        """Pass keyboard input to the remote, and its output to the terminal.

        Neither happens during a local command. So a local editor gets the
        keyboard, and remote output can't interfere with it or imitate it.
        """
        output = ssh.stdout.fileno()
        while True:
            ready, _, _ = select.select([self.stdin, output], [], [])
            if output in ready:
                data = os.read(output, 65536)
                if not data:
                    return
                self.track_bracketed_paste(data)
                write_all(sys.stdout.fileno(), data)
            if self.stdin in ready:
                data = os.read(self.stdin, 65536)
                if not data:
                    raise SystemExit(129)  # The terminal has gone.
                # A key press arrives alone. Within other input it's probably
                # pasted text, which mustn't be able to start a local command.
                if data == self.key and not self.local_command():
                    continue
                try:
                    write_all(ssh.stdin.fileno(), data)
                except BrokenPipeError:
                    pass  # The session has ended: output will end too.

    def track_bracketed_paste(self, data):
        on, off = data.rfind(b"\x1b[?2004h"), data.rfind(b"\x1b[?2004l")
        if on != off:
            self.bracketed_paste = on > off

    def raw_mode(self):
        """Receive every key, including Ctrl-C, for the remote terminal."""
        tty.setraw(self.stdin, termios.TCSADRAIN)

    def normal_mode(self):
        try:
            termios.tcsetattr(self.stdin, termios.TCSADRAIN, self.saved_tty)
        except termios.error:
            pass  # The terminal has gone.

    def local_command(self):
        """Read and run one PanSSH command. Returns True to send the key itself."""
        self.normal_mode()
        # Ignore anything typed or pasted before the prompt appears.
        termios.tcflush(self.stdin, termios.TCIFLUSH)
        if self.bracketed_paste:
            write_all(1, b"\x1b[?2004l")
        print(flush=True)
        send_key = False
        try:
            words = self.local_prompt.read()
            # Ctrl-C now applies to local programs, not to us. Not SIG_IGN,
            # since they would inherit that.
            previous = signal.signal(signal.SIGINT, lambda *_: None)
            try:
                send_key = words == ["send-key"]
                if words and not send_key:
                    self.run_command(*words)
            except (OSError, subprocess.SubprocessError) as error:
                message(f"❌ {error}")
            finally:
                signal.signal(signal.SIGINT, previous)
        finally:
            if self.bracketed_paste:
                write_all(1, b"\x1b[?2004h")
        self.raw_mode()
        self.redraw()
        return send_key

    def run_command(self, name, *args):
        name = name.lstrip(".")  # As in earlier versions.
        if name == "help":
            message(HELP.format(key=self.key_name))
        elif name in ("edit", "ed", "view", "vw"):
            line = 0
            if args and re.fullmatch(r"\+[0-9]{1,9}", args[0]):
                line, args = int(args[0]), args[1:]
            if len(args) != 1 or not args[0]:
                message(f"Usage: {name} [+line] <file>")
            else:
                self.edit_file(args[0], line, name in ("edit", "ed"))
        else:
            message(f"❌ Unknown command: {name} (try: help)")

    def redraw(self):
        """Make the remote program redraw its prompt or screen.

        It does so when the window size changes, so change it and back again.
        """
        size = os.get_terminal_size(self.stdin)
        self.connection.run(
            f'tty=$(cat {quote(self.remote_dir)}/tty); stty -F "$tty" rows {size.lines + 1}'
            f' cols {size.columns}; stty -F "$tty" rows {size.lines}',
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def remote_path(self, path):
        """Expand ~/ in a path typed at the local prompt."""
        return REMOTE_HOME + path[1:] if path == "~" or path.startswith("~/") else path

    def list_files(self, prefix):
        """Return remote file names starting with prefix, for completion."""
        full = self.remote_path(prefix)
        result = self.connection.run(
            fill(COMPLETE, DIR=quote(self.remote_dir), PREFIX=quote(full)),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
        names = [os.fsdecode(name) for name in result.stdout.split(b"\0")[:-1]]
        # Control characters in a name could affect the terminal.
        return [prefix + name[len(full):] for name in names
                if name.startswith(full) and name.isprintable()]

    def edit_file(self, path, line, writable):
        """Edit or view a remote file in the local editor."""
        editor = find_editor()
        if not editor:
            message("❌ No editor found. Set $EDITOR or install nano or vim.")
            return

        # The local file name comes from what was typed, not from the remote.
        name = re.sub(r"[\x00-\x1f\x7f]", "_", os.path.basename(path))
        result = self.connection.run(
            fill(INSPECT, DIR=quote(self.remote_dir), FILE=quote(self.remote_path(path))),
            stdout=subprocess.PIPE)
        state, _, path = os.fsdecode(result.stdout).partition(" ")
        problem = {
            "irregular": "🟡 Not a regular file.",
            "unreadable": "🚫 File is not readable.",
            "nodir": "🟡 Directory not found." if writable else "🟡 File not found.",
            "dir-readonly": "🚫 Directory is not writable." if writable else "🟡 File not found.",
            "new": None if writable else "🟡 File not found.",
            "readonly": None,
            "writable": None,
        }.get(state, "❌ Failed to check the file.")
        if problem:
            message(problem)
            return
        if state == "readonly" and writable:
            if not ask("🚫 File is not writable. View it instead?", default=True):
                return
            writable = False

        original = None  # For a new file.
        if state != "new":
            result = self.connection.run(f"cat -- {quote(path)}", stdout=subprocess.PIPE)
            if result.returncode != 0:
                message("❌ Failed to download file.")
                return
            original = result.stdout

        directory = Path(tempfile.mkdtemp(prefix="panssh-edit-"))
        local = directory / name
        saved = not writable
        try:
            if original is not None:
                local.write_bytes(original)
                if not writable:
                    local.chmod(0o400)
            try:
                status = subprocess.call([*editor, *([f"+{line}"] if line else []), str(local)])
            except OSError as error:
                message(f"❌ Failed to run the editor: {error}")
                return
            if not writable:
                return
            if status != 0:
                message(f"🟡 The editor failed (status {status}), so the file was not uploaded.")
                return
            content = read_if_exists(local)
            if content is None or content == original:
                message("🟡 File has not changed.")
                saved = True
                return
            saved = self.upload(path, content, original)
        finally:
            # Also reached if our terminal is closed: never lose any changes.
            if not saved and read_if_exists(local) not in (None, original):
                self.keep(local)
            shutil.rmtree(directory, ignore_errors=True)

    def upload(self, path, content, original):
        """Save an edited file, unless it has changed meanwhile. Returns success."""
        expected = "none" if original is None else hashlib.sha256(original).hexdigest()
        while True:
            result = self.connection.run(
                fill(UPLOAD, FILE=quote(path), DIR=quote(self.remote_dir),
                     NEW=hashlib.sha256(content).hexdigest(), EXPECTED=expected),
                input=content)
            if result.returncode == UPLOAD_CONFLICT:
                if not ask("🟡 The remote file was changed while you were editing."
                           " Overwrite it?", default=False):
                    return False
                expected = "any"
            else:
                if result.returncode != 0:
                    message("❌ Failed to upload file.")
                return result.returncode == 0

    def keep(self, local):
        """Keep a local copy of changes which couldn't be uploaded."""
        directory = STORAGE_DIR / "unsaved"
        directory.mkdir(mode=0o700, exist_ok=True)
        directory = Path(tempfile.mkdtemp(
            prefix=f"{self.site}.{self.env}-{time.strftime('%Y%m%d-%H%M%S')}-", dir=directory))
        shutil.move(str(local), str(directory / local.name))
        message(f"🟡 Your changes were kept in: {directory / local.name}")

    def resize_loop(self):
        """Pass on changes of window size, using a second ssh channel."""
        while True:
            self.resized.wait()
            # Dragging a window edge gives many signals: wait for a pause.
            while self.resized.is_set():
                self.resized.clear()
                self.resized.wait(0.15)
            try:
                size = os.get_terminal_size(self.stdin)
            except OSError:
                return
            self.connection.run(
                f'stty -F "$(cat {quote(self.remote_dir)}/tty)"'
                f" rows {size.lines} cols {size.columns}",
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)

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


def write_all(fd, data):
    while data:
        try:
            data = data[os.write(fd, data):]
        except BlockingIOError:
            select.select([], [fd], [])


def ask(question, default):
    """Ask a yes/no question."""
    try:
        answer = input(f"{question} [{'y' if default else 'n'}] ").strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes") if answer else default


def split_words(line):
    """Split a line into words, with bash's quoting rules but no expansions.

    Returns the words, the position where the last one starts, and whether a
    quote is unmatched. If the line ends with a space, the last word is empty.
    (shlex.split differs from bash for a backslash within double quotes.)
    """
    words, start, word, quoted, started, i = [], 0, "", "", False, 0
    while i < len(line):
        char, following = line[i], line[i + 1:i + 2]
        if quoted and char == quoted:
            quoted = ""
        elif char == "\\" and (not quoted or quoted == '"' and following and following in '"\\$`'):
            word += following
            started = True
            i += 1
        elif quoted:
            word += char
        elif char in "'\"":
            quoted = char
            started = True
        elif char in " \t":
            if started:
                words.append(word)
            start, word, started = i + 1, "", False
        else:
            word += char
            started = True
        i += 1
    return words + [word], start, bool(quoted)


def escape(name):
    """Quote a name with backslashes, as bash does when completing."""
    return re.sub(r"([^\w@%+=:,./~-])", r"\\\1", name)


def local_key():
    """Return the key which opens the local prompt, as received from a terminal."""
    name = os.environ.get("PANSSH_KEY") or "^]"
    # Not keys which are essential, such as Enter, Tab, Ctrl-C and Escape.
    if not re.fullmatch(r"\^[A-Za-z\]\\^_]", name) or name[1].upper() in "CDHIJM":
        raise SystemExit(f"❌ Unsupported PANSSH_KEY: {name} (example: ^G for Ctrl-G)")
    return bytes([ord(name[1].upper()) & 0x1F])


def find_editor():
    """Return the editor command as a list of words, or None."""
    editor = os.environ.get("EDITOR", "").strip()
    if editor:
        # Either just a path, perhaps with spaces, or a command with options.
        return [editor] if shutil.which(editor) else shlex.split(editor)
    for name in ("nano", "vim", "vi"):
        if shutil.which(name):
            return [name]
    return None


def read_if_exists(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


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
    # Once only, so that cleaning up isn't interrupted.
    for each in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(each, lambda *_: None)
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

    key = local_key()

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
        status = Session(connection, site, env, key).run()
        message(f"\nConnection to {site}.{env} closed.")
        return status
    finally:
        connection.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
