# PanSSH TODO

PanSSH 2.0 is a single Python file (`panssh`), standard library only. It replaced
the Bash version (`panssh` with `readx.source.sh`), whose last version is tagged
`v1.3.3`. It opens a real remote terminal session instead of emulating one.

## Findings about Pantheon's ssh service (tested on ngd11.dev)
- Commands tried without `echo` first (`id`, `bash`, `bash -c`, `exec`) are refused.
  With `echo` first, the whole line is run by `bash -c`.
- ssh's stdin is connected, so it can be saved before the pipe replaces it:
  `echo -n; exec 3<&0; echo '<script using fd 3>' | bash`
- Terminal requests (`ssh -t`) are refused, but `script` on the remote provides one.
- If the connection drops, an idle remote shell exits but a running command
  continues, so PanSSH has to stop it.
- Separate connections reached the same container. 9 minutes idle was fine.
- The remote has no `LANG`, `SHELL` is `/sbin/nologin`, and there is no `nano`.

## Design decision: local actions are only started locally
The site's PHP runs as the same user as our remote shell, so a compromised site can
imitate anything that the shell could send us. So PanSSH's own commands are typed at
a local prompt (Ctrl-], or `$PANSSH_KEY`), not in the remote shell. PanSSH only asks
the remote for information, such as its current directory. An earlier version, where
remote functions sent requests to PanSSH, was dropped for this reason.

## Done
Interactive sessions, window resizing, history, cleanup, non-interactive mode, local
prompt with completion, `edit`, `view`, `copy`, `copyr`, `rsync`, `help`, and `.ls`,
which stays a command of the remote shell, as it does nothing locally. Any PanSSH
command can also be run from a script with `-d` (`--do`).

## To do
1. **Mac support.** Nothing has been run on macOS yet. Andy has a Mac, which is to be
   set up so that we can ssh into it from the Linux development machine. Check:
   - Local prompt: completion, listing of matches and pressing Ctrl-] twice, since
     Python's `readline` there may really be libedit.
   - Copying names with spaces: Apple's rsync, or versions before 3.2.4, may not quote
     them for the remote.
   - Which Python is available (3.9 is the intended minimum), and window resizing,
     closing the terminal and `edit` with a real editor.
   - The test suite itself, which uses `pgrep`, `pkill` and GNU-style options.
   - Completion of site.env in zsh, the default shell on macOS (perhaps by `bashcompinit`).
2. Run real sessions with Python 3.9 (so far only checked that the script loads).
3. Lando: check that `python3` installs and PanSSH runs (`lando/.lando.panssh.yml`).
4. Test with test/live environments, long idle times and laptop sleep.
5. Try `edit` with real editors (the tests use a fake one), and the local prompt while
   vim is open on the remote.
6. Release 2.0.0: version number, "Recent changes" in `README.md`, then move the `latest`
   tag (normal downloads and Lando both use it).
