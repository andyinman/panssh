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

## Future

### Review architecture: consider a rewrite in Python
Most bugs fixed so far came from multiple layers of shell quoting and from
readx running a nested interactive bash. Python could build argument lists
directly and use `readline`/`prompt_toolkit` for completion in-process.
The expect test suite tests panssh from the outside, so it can be reused.
Consider Python availability on macOS and under Lando.
