# 🖥️ PanSSH
## An interactive SSH login for [Pantheon](https://pantheon.io/) sites

Pantheon's SSH service runs single commands only: it doesn't offer an interactive login. PanSSH gives you one anyway, as a real terminal session on the site's application container, using only that limited service.

Everything works as in a normal SSH login, including programs such as `vim`, `less`, `top` and interactive prompts from `drush` or `rm -i`. PanSSH adds local editing of remote files, file copying with rsync, and command history kept between sessions.

### Quick start

##### Download and run the [main script](https://github.com/andyinman/panssh/raw/refs/tags/latest/panssh)

```
curl -so panssh https://github.com/andyinman/panssh/raw/refs/tags/latest/panssh
chmod +x panssh
./panssh
```
Further instructions will then be displayed.

### Recent changes

* 2.0.0 (in development):
  * **Rewritten in Python**, as a real remote terminal session rather than an emulated one. All interactive programs now work.
  * PanSSH's own commands are typed at a local prompt, opened with **Ctrl-]**, instead of as dot-commands in the remote shell. This means the site can never start a local action.
  * `panssh site.env -d <command>` runs one of PanSSH's commands from a script, e.g. to copy files.
  * Requires Python 3.9 or later, instead of Bash 4.3. No separate tab-completion script (`readx.source.sh`) is needed.
* 1.3.3:
  * Bash 4.3 or later is now required.
* 1.3.1:
  * Added `.copy`, `.copyr` and `.rsync` built-in commands to copy/sync directories to/from the remote site.
* 1.2.1:
  * Added [.lando.panssh.yml](https://github.com/andyinman/panssh/raw/refs/tags/latest/lando/.lando.panssh.yml), which provides [easy setup](https://github.com/andyinman/panssh/raw/refs/tags/latest/lando/README.md) of PanSSH in a [Lando](https://lando.dev/) project.
* 1.2.0: Tab-completion of local site and environment names.

---

## 📌 Usage

### Interactive
```
panssh site.env
```

### Non-interactive

##### From the command line:
```
panssh site.env "command1; command2; ..."
```
##### From stdin:
```
panssh site.env < script.sh
echo "commands" | panssh site.env
```
##### One of PanSSH's commands, e.g. in a script:
```
panssh site.env -d copy web/sites/default/settings.php local:backup/
panssh site.env --do copyr "local:$dir" web/themes/
```
The exit status shows whether it succeeded. Relative remote paths start from `/code`.

- `site` — the Pantheon site name.
- `env` — the environment identifier (`dev`, `test`, `live`, or multidev ID).

---

## 🧰 Commands

In the remote shell, use commands in the normal way, and type `exit` to end the session.

### PanSSH commands

Press **Ctrl-]** to open the local `panssh>` prompt, then type one of these. Tab-completion works for command names, and for remote and local file names.

- `edit <file>` — Edit a remote file in your local editor (alias `ed`).
- `view <file>` — View a remote file in your local editor (`vw`).
- `copy <source>... <target>` — Copy files to or from the remote (`cp`).
- `copyr <source>... <target>` — Copy directories and their contents (`cr`).
- `rsync [options] <source>... <target>` — Run rsync with your own options (`rs`).
- `send-key` — Send Ctrl-] itself to the remote. Pressing Ctrl-] twice does the same.
- `help` — Show the command list.

The prompt stays open for further commands. Press Enter on an empty line, or Ctrl-D, to return to the remote shell, which is then redrawn as it was.

In the remote shell, `.ls` turns automatic directory listing (after each change of directory) on or off.

### Editing files

The file is downloaded, opened in your editor, and uploaded when the editor exits, if it was changed. If the remote file was changed meanwhile, you're asked before it's overwritten. Changes which can't be uploaded are kept locally, in `~/.panssh/unsaved/`.

### Copying files and directories

Local paths start with `local:`, and all others are remote. Either the target or all of the sources must be local.

- `copy` runs rsync with its options to keep modification times, compress, and show progress.
- `copyr` adds rsync's `recursive` option, but is otherwise identical to `copy`.
- `rsync` runs rsync with only the options you give.

For example, to copy the local file `settings.php` to the remote current directory:
```
copy local:settings.php ./
```

To copy all files and sub-directories from the remote `web/sites/default/files/` to the local `/tmp/files/`:
```
copyr web/sites/default/files/ local:/tmp/files/
```

---

## ✅ Requirements

- A Pantheon user account, with an SSH key registered.
- Python 3.9 or later. Only its standard library is used.
- An SSH client.
- rsync, for copying files.
- For viewing and editing files: `nano` or `vim` on your PATH, or `$EDITOR` set to your editor.
- [Terminus CLI](https://pantheon.io/docs/terminus) (needed only to fetch a list of your accessible sites).

---

## 📦 Installation

### No installation

The only required file is the `panssh` script.

##### Download just the main script

```
curl -so panssh https://github.com/andyinman/panssh/raw/refs/tags/latest/panssh
```
* Mark the script as executable: `chmod +x panssh`
* Run it as just `./panssh` to see further instructions.

### Minimal installation

Clone the [PanSSH repository](https://github.com/andyinman/panssh) or download and unzip the [zip archive](https://github.com/andyinman/panssh/archive/refs/tags/latest.zip).

Mark the main `panssh` script as executable, then copy or move it to any suitable directory that's included in your PATH.

```
chmod +x panssh
sudo mv panssh /usr/local/bin/
```

Run it as just `panssh` to see further instructions.

### Optional: tab-completion of local site and environment names

Copy the `panssh` completion script from `bash-completion/` to the `bash-completion/completions` directory on your system.
* For recent Ubuntu distributions, you can probably use `/usr/local/share/bash-completion/completions/`
* For MacOS, maybe `/opt/homebrew/etc/bash_completion.d/` or `/usr/local/etc/bash_completion.d`, depending on your system.

Test tab-completion by entering `panssh ` then pressing the tab key (create a sites configuration file first).

---

## ⚙️ Configuration

A simple CSV file holding name and ID of the sites you want to connect to is required at:

```
$HOME/.panssh.sites
```

To generate or update it, run:

```
terminus site:list --format=csv --fields=name,id > $HOME/.panssh.sites
```

This file maps Pantheon site names to their site IDs, which are used to form SSH host and user names.

Optional environment variables:
- `PANSSH_KEY` — a different key for the local prompt, e.g. `PANSSH_KEY='^G'` for Ctrl-G.
- `EDITOR` — your editor, for `edit` and `view`.

---

## ✨ Features

- A real terminal: full-screen and interactive programs work, and window resizing is passed on.
- Local viewing and editing of remote files, with automatic download and upload.
- Copying files and directories to and from the site, with rsync.
- Command history, kept locally between sessions (in `~/.panssh/`).
- Non-interactive execution from local scripts or piped input.
- Tab-completion of site and environment names, and of file names at the local prompt.
- One SSH connection is shared for everything, for the best responsiveness.
- If the connection is lost or the terminal closed, anything left running on the remote is stopped.

---

## ⚠️ Limitations

- The remote `HOME` is set to a writable directory under `/tmp`, since the site's own home directory isn't writable. Files there may not last.
- No port or X11 forwarding.
- **Relies on discoverable but publicly undocumented features of Pantheon's SSH service, and their user and host naming conventions.**

---

## 👤 Author

**Andy Inman**  
[ainman@netgenius.co.uk](mailto:ainman@netgenius.co.uk)

---

## 🪪 License

**MIT**
