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
prompt with completion, `edit`, `view`, `copy`, `copyr`, `rsync`, `help`. Also `.ls`,
which stays a command of the remote shell, as it does nothing locally.
Any PanSSH command can also be run from a script: `panssh site.env -d copy <source> <target>`
(or `--do`), with relative remote paths starting from `/code`.

### To do
1. **Mac support.** Nothing has been run on macOS yet. Andy has a Mac, which is to be
   set up so that we can ssh into it from the Linux development machine. Check:
   - Local prompt: completion, listing of matches and pressing Ctrl-] twice, since
     Python's `readline` there may really be libedit.
   - Copying names with spaces: Apple's rsync, or versions before 3.2.4, may not quote
     them for the remote.
   - Which Python is available (3.9 is the intended minimum), and window resizing,
     closing the terminal and `edit` with a real editor.
   - The test suite itself, which uses `pgrep`, `pkill` and GNU-style options.
2. **Bash completion of site.environment** when launching `panssh.py`. The existing
   `bash-completion/panssh` is registered only for the command name `panssh`. Consider
   zsh too, the default shell on macOS (perhaps by `bashcompinit`).
3. Run real sessions with Python 3.9 (so far only checked that the script loads).
4. Lando: may need `python3` installed by `lando/.lando.panssh.yml`.
5. Test with test/live environments, long idle times and laptop sleep.
6. Try `edit` with real editors (the tests use a fake one), and the local prompt while
   vim is open on the remote.
7. Replace the Bash version, remove readx, update README, release 2.0.0.
