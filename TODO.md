# PanSSH TODO

## Known issues

### Tab-completion of names containing a single quote fails
Typing e.g. `cat it\'<Tab>` completes nothing. In `readx.source.sh`, the
`%q`-escaped command is inserted inside the single quotes of
`READX_EXEC`'s `'echo %s | bash'`, so a `'` in the typed text ends that
quoting and the local `eval` fails with a syntax error. Not exploitable
(all typed characters reach the `eval` escaped), but completion silently
fails. Fix: have readx build the final ssh argument itself with `%q`,
rather than substituting into a pre-quoted template (changes the interface
between `panssh` and `readx.source.sh`).

### Remote error messages can appear as completions
Pantheon's remote output can include stderr, so if the completion's remote
command fails (e.g. `cd` to a directory that no longer exists), the error
message is offered as a completion and inserted into the command line.
Fix: discard stderr for the whole remote completion command.

## Python rewrite (in progress: `panssh.py`, branch `python-rewrite`)

A single Python file, standard library only, to replace both `panssh` and
`readx.source.sh`. It opens a real remote terminal session instead of emulating
one, which also removes both known issues above.

### Findings about Pantheon's ssh service (tested on ngd11.dev)
- Commands tried without `echo` first (`id`, `bash`, `bash -c`, `exec`) are refused.
  With `echo` first, the whole line is run by `bash -c`.
- ssh's stdin is connected, so it can be saved before the pipe replaces it:
  `echo -n; exec 3<&0; echo '<script using fd 3>' | bash`
- Terminal requests (`ssh -t`) are refused, but `script` on the remote provides one.
- If the connection drops, an idle remote shell exits but a running command
  continues, so PanSSH has to stop it.
- Separate connections reached the same container. 9 minutes idle was fine.
- The remote has no `LANG`, `SHELL` is `/sbin/nologin`, and there is no `nano`.

### Design decision: local actions are only started locally
The site's PHP runs as the same user as our remote shell, so a compromised site can
imitate anything that the shell could send us. So PanSSH's own commands are typed at
a local prompt (Ctrl-], or `$PANSSH_KEY`), not in the remote shell. PanSSH only asks
the remote for information, such as its current directory. An earlier version, where
remote functions sent requests to PanSSH, was dropped for this reason.

### Done
Interactive sessions, window resizing, history, cleanup, non-interactive mode, local
prompt with completion, `edit`, `view`, `help`.

### To do
1. `copy`, `copyr`, `rsync` at the local prompt. Decide whether to keep `.ls`.
2. Test with Python 3.9, macOS, Lando (may need `python3` installed), and test/live
   environments. Check what happens after long idle times and laptop sleep.
3. Replace the Bash version, remove readx, update docs, release 2.0.0.
