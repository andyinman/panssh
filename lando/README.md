# 🖥️ PanSSH under Lando

This file is an optional part of the [PanSSH](https://github.com/andyinman/panssh) utility. It provides service and tooling setup to facilitate use of PanSSH under [Lando](https://lando.dev/).

## ✅ Requirements

- A Lando application built using the [Lando Pantheon Plugin](https://docs.lando.dev/plugins/pantheon/index.html) or other configuration which meets [PanSSH requirements](https://github.com/andyinman/panssh/blob/main/README.md#-requirements).

## 📦 Installation

1. Either clone the [PanSSH repository](https://github.com/andyinman/panssh) or download `.lando.panssh.yml` directly:

```
curl -fsSo .lando.panssh.yml https://raw.githubusercontent.com/andyinman/panssh/refs/tags/latest/lando/.lando.panssh.yml
```
2. Place `.lando.panssh.yml` in the same location as your application's `.lando.yml` file.

2. Do one of:
     1. Rename it to `.lando.local.yml`, or merge it into your existing `.lando.local.yml` file, if present.
     2. Add `.lando.panssh.yml` into the `postLandoFiles` section of your `~/.lando/config.yml` (recommended).

    ⚙️ In either case, see: https://docs.lando.dev/landofile/#configuration for further information. You may need to create `~/.lando/config.yml` if it is currently missing or empty.

3. Run `lando rebuild` to apply the changes. This will download and install the relevant components into your Lando application:
   * The PanSSH script.
   * Supporting OS packages (Python, rsync, nano and bash-completion).
   * PanSSH sites configuration file (runs Terminus).

## Commands provided:

* `lando panssh <site.env>` — starts PanSSH for the specified site and environment.
* `lando pssh` — starts PanSSH for the related site and environment name matching your current git branch.

---
