# PanSSH

Python tool which opens an interactive SSH session on a Pantheon site, using only
Pantheon's limited SSH service: a real remote terminal, via `script` on the remote.
See `README.md` for usage, and `TODO.md` for findings, decisions and what's left.

`panssh` is a single file, standard library only, Python 3.9+. It replaced a Bash
version (with `readx.source.sh`), whose last version is tagged `v1.3.3`.

## Testing
```
PANSSH_HOST=mysite.dev tests/panssh-test.exp
```
- Run from the repo root. It takes several minutes, and uses a **real Pantheon site**
  (default `ngd11.dev`), creating and deleting files in its `/tmp`.
- It uses a temporary HOME and a fake editor. Each check is shown as it runs, and
  failures are listed again at the end.
- The sessions' output goes to `/tmp/panssh-test-<pid>.log`, never to the terminal,
  whose state their control sequences would change. The log is kept only if a check fails.
- Names are unique to each run (by expect's PID), so runs can't interfere. A session
  which doesn't end is killed after 30 seconds, rather than waited for.
- Ctrl-C (or SIGTERM) ends the open session and removes the test's files, local and remote.
  After `kill -9`, clean up its processes and files yourself.
- `tests/bin/ssh` makes ssh ignore `~/.ssh/config`, so that personal settings can't hide
  missing options. The tests put it on the PATH themselves.
- The user may have PanSSH sessions open. Only ever kill processes which the tests
  started, never by a pattern which could match others.
- Most failures so far were mistakes in the tests: patterns which match the echoed
  command, or keys sent before the prompt was ready. Look at the output before deciding.

## How it works
- Remote commands run as `echo <quoted script> | bash`, as Pantheon refuses commands
  which don't start with `echo`. ssh's stdin is saved as fd 3 first, if needed.
- `script` on the remote provides the terminal. PanSSH passes keys and output through,
  and uses further channels of the same ssh connection for everything else: resizing,
  redrawing, file transfers, completion and cleanup.
- Each session has a remote directory (`~/.panssh-<random>`) with its init file, history,
  PID and terminal name. It's removed at the end.
- Ctrl-] opens the local prompt. It stays open after each command, until an empty line,
  Ctrl-D or the key again (`send-key`) is entered.

## Rules
- **The remote is not trusted.** The site's PHP runs as the same user as our shell, so
  anything there can imitate it. Local actions are started only from the local keyboard,
  and the remote never chooses a local path or command. Keep remote output held back
  during local commands, and keep ignoring the key within pasted text.
- Never lose a user's edits: if they can't be uploaded, keep them in `~/.panssh/unsaved`.
- Insert values into remote scripts with `quote()`, using `fill()` for templates.
- Split typed commands with `split_words()`, not `shlex.split`, which differs from bash.
- Test names with spaces (including consecutive ones), quotes, `$`, backticks and `%`.

## Compatibility
- Python 3.9+: check that the script still loads with it, e.g.
  `docker run --rm -v "$PWD":/p:ro python:3.9 python /p/panssh`
- Local commands must work on both Linux and macOS.
- `panssh` must remain usable as a single downloaded file.

## When changing things
- PanSSH commands: update `COMMANDS`, `run_command`, `LocalPrompt.COMMANDS`, the remote
  hint list in `REMOTE_RC` and `README.md`.
- Version: update `VERSION` in `panssh`, plus "Recent changes" in `README.md` for a release.
- Users download from the `latest` tag, and Lando installs from the `lando` branch,
  so moving either one is a release. Don't do so unless asked.
- Development happens on `dev`; `main` is the PR target.
