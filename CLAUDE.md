# PanSSH

Bash tool that emulates an interactive SSH login to a Pantheon site, using
only Pantheon's limited SSH service. See `README.md` for usage, and `TODO.md`
for known issues and future plans.

There are two versions:
- `panssh` with `readx.source.sh`: the released Bash version, which emulates a session.
- `panssh.py`: its replacement, on branch `python-rewrite`, which opens a real remote
  terminal. New work goes here. `TODO.md` has the findings, decisions and what's left.

## Python version (`panssh.py`)

A single file, standard library only, Python 3.9+.

### Testing
```
PANSSH_HOST=mysite.dev tests/panssh-py-test.exp
```
- Run from the repo root. It takes several minutes, and uses a **real Pantheon site**
  (default `ngd11.dev`), creating and deleting files in its `/tmp`.
- It uses a temporary HOME and a fake editor. Each check is shown as it runs, and
  failures are listed again at the end.
- The sessions' output goes to `/tmp/panssh-py-test-<pid>.log`, never to the terminal,
  whose state their control sequences would change. The log is kept only if a check fails.
- Names are unique to each run (by expect's PID), so runs can't interfere. A session
  which doesn't end is killed after 30 seconds, rather than waited for.
- Ctrl-C (or SIGTERM) ends the open session and removes the test's files, local and remote.
  After `kill -9`, clean up its processes and files yourself.
- Most failures so far were mistakes in the tests: patterns which match the echoed
  command, or keys sent before the prompt was ready. Look at the output before deciding.

### How it works
- Remote commands run as `echo <quoted script> | bash`, as Pantheon refuses commands
  which don't start with `echo`. ssh's stdin is saved as fd 3 first, if needed.
- `script` on the remote provides the terminal. PanSSH passes keys and output through,
  and uses further channels of the same ssh connection for everything else: resizing,
  redrawing, file transfers, completion and cleanup.
- Each session has a remote directory (`~/.panssh-<random>`) with its init file, history,
  PID and terminal name. It's removed at the end.
- Ctrl-] opens the local prompt. It stays open until a command succeeds, or an empty line
  or Ctrl-D is entered. `help` and errors keep it open.

### Rules
- **The remote is not trusted.** The site's PHP runs as the same user as our shell, so
  anything there can imitate it. Local actions are started only from the local keyboard,
  and the remote never chooses a local path or command. Keep remote output held back
  during local commands, and keep ignoring the key within pasted text.
- Never lose a user's edits: if they can't be uploaded, keep them in `~/.panssh/unsaved`.
- Insert values into remote scripts with `quote()`, using `fill()` for templates.
- Split typed commands with `split_words()`, not `shlex.split`, which differs from bash.

## Bash version

The rest of this file is about the Bash version, except where stated.

### Testing

```
PANSSH_HOST=mysite.dev tests/panssh-test.exp
```

- Run from the repo root (paths such as `./panssh` are relative to it).
- This connects to a **real Pantheon site** (default `ngd11.dev`) and creates and
  deletes files there, in `/tmp` and the remote home. There is no offline mode.
- Needs `expect`, `rsync`, a registered SSH key and `~/.panssh.sites`.
- Tab-completion must be working locally: `send_cmd` expects each
  command to be echoed twice, which only happens when readx is in use.
- `check` failures are counted and reported at the end; `await` timeouts abort
  the run, and may just mean a slow site.
- `tests/bin/ssh` makes ssh ignore `~/.ssh/config`, so that personal settings
  can't hide missing options. Keep it on the PATH for tests.
- Syntax check without a site: `bash -n panssh && bash -n readx.source.sh`.
- Both versions: the user may have PanSSH sessions open. Only ever kill processes which
  the tests started, never by a pattern which could match others.

### How it works

- Remote commands run as `echo <%q-quoted cmd> | bash`, via `ssh_exec` (or
  `_readx_exec` for tab-completion).
  Pantheon refuses commands which don't start with `echo`; don't "simplify" it.
  Here the pipe replaces stdin, hence no interactive prompts. `panssh.py` avoids
  that by saving ssh's stdin as fd 3 first.
- Each command is a new remote shell. `ssh_exec_track` restores the directory
  and `$?`, then reads the new directory back from a temporary remote file. Other
  shell state (variables, functions) does not persist between commands.
- Interactive mode reuses one connection (ControlMaster). Non-interactive mode
  doesn't, and exits before the interactive functions are defined.
- For each input line, `panssh` starts a nested interactive Bash with
  `readx.source.sh` as its init file. They communicate through exported variables:
  `READX_EXEC`, `READX_PROMPT`, `READX_FIRST_TIME`, `REMOTE_ENV` and `CWD`.
- readx's stdout is captured as the typed command. Only the result may go there
  (via fd 3); everything else goes to stderr.
- File transfers use rsync, not scp, which fails under Lando.

### Quoting

Most past bugs were quoting bugs. A value may pass through the local shell, ssh's
own option parsing, the remote `echo`, and the remote `bash`.

- Use `printf '%q'` for values inserted into remote commands. Double quotes alone
  don't stop `$` or backticks being expanded remotely.
- Never let text typed before Tab be executed, locally or remotely.
- Build commands as arrays. `rsync -e` takes a single string: see `rsync_exec`.
- ssh expands `%` and splits on whitespace in some option values: see
  `UserKnownHostsFile`.
- Test with spaces (including consecutive ones), quotes, `$`, backticks and `%`.

### Compatibility

- Bash 4.3+ is required, and checked at startup. The check itself must still parse
  and run on Bash 3.2 (stock macOS), so that those users see the error message.
- To test on a specific version: `docker run --rm -v "$PWD":/p:ro bash:4.3 bash /p/panssh`
- Local commands must work on both Linux and macOS.
- `panssh` must remain usable as a single downloaded file, without readx.

### When changing things

- Version: update `PANSSH_VERSION` in `panssh` and the welcome message expected in
  `tests/panssh-test.exp`, plus "Recent changes" in `README.md` for a release.
- Prompt: the logic is duplicated in `tests/get-prompt.sh`.
- Dot-commands: update the `case` in `interactive`, `show_commands` and `README.md`.
- Quote parsing: `split_args` (`panssh`) and `_readx_dequote` (`readx.source.sh`)
  use the same rules.
- Users download from the `latest` tag, and Lando installs from the `lando` branch,
  so moving either one is a release. Don't do so unless asked.
- Development happens on `dev`; `main` is the PR target.
