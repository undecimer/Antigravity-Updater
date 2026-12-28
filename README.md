<p align="center">
  <img src="assets/banner.png" alt="Antigravity Updater">
</p>

# Antigravity-Updater

[![CI](https://github.com/undecimer/Antigravity-Updater/actions/workflows/ci.yml/badge.svg)](https://github.com/undecimer/Antigravity-Updater/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](pyproject.toml)

**Cross-distro Linux installer, atomic updater, and desktop integrator for Google Antigravity App, Antigravity IDE, and Antigravity CLI (`agy`).**

Google currently distributes Linux builds of **Antigravity App** and **Antigravity IDE** only as raw `.tar.gz` archives — with no official `.rpm`/`.deb`/AUR/Flatpak repository or desktop integration — and **Antigravity CLI (`agy`)** via a separate bootstrap script. `antigravity-updater` unifies all three cleanly using **100% Python 3 standard library** (zero third-party dependencies, zero `sudo` required).

---

## Features

- **Full lifecycle management:** `install`, `update`, `self-update`, `check`, `status`, `rollback`, `timer`, `doctor`, and `uninstall` for **Antigravity App**, **Antigravity IDE**, and **Antigravity CLI (`agy`)**.
- **SHA-512 verified CLI installs:** Fetches Google's official Antigravity CLI release manifest (`linux_amd64` / `linux_arm64`), verifies the archive's SHA-512 checksum before installation, stamps version metadata, and links `~/.local/bin/agy` atomically with rollback support.
- **Self-updating via GitHub Releases:** `antigravity-updater` detects new GitHub releases of itself, atomically updates managed installs with import verification & automatic rollback, and integrates into `update` and the daily background timer.
- **Zero-`sudo`, XDG-native, immutable-distro friendly:** Installs cleanly under `~/.local/opt/`, `~/.local/bin/`, `~/.local/share/applications/`, and `~/.local/share/icons/hicolor/`. Works identically on Fedora, Arch, Debian, Ubuntu, openSUSE, Mint, Pop!_OS, Silverblue, Kinoite, Bazzite, and SteamOS.
- **Both `x86_64` and `arm64` (`aarch64`):** Automatically detects CPU architecture and fetches official releases directly from `https://antigravity.google/download?os=linux`.
- **Safe atomic updates + 1-command rollback:** Stages on the same filesystem with `flock` locking and tar-slip path traversal validation, swaps atomically (safe even while Antigravity is open), and keeps the previous version in `.prev` for instant `rollback`.
- **Cross-DE desktop integration:**
  - Extracts official high-DPI icons (`512x512` + `512x512@2`) directly from Electron `app.asar` / IDE resources.
  - Generates FreeDesktop-validated `.desktop` entries with accurate `StartupWMClass` and `antigravity://` / `antigravity-ide://` URL scheme registration (`xdg-mime`).
  - Refreshes `update-desktop-database`, `gtk-update-icon-cache` (GNOME/XFCE/Cinnamon/COSMIC), and `kbuildsycoca6`/`5` (KDE Plasma).
  - Enables native Wayland scaling (`--ozone-platform-hint=auto`) for Antigravity IDE out of the box.
- **Background update checks (notify or silent auto-update):**
  - Uses **systemd user timers** (`OnCalendar=daily`, `Persistent=true`) with automatic **crontab fallback** on non-systemd distros (Void, Artix, Alpine, Gentoo OpenRC).
  - Default **`notify`** mode sends a desktop alert via `notify-send` (with `gdbus` D-Bus & `kdialog` fallbacks).
  - Optional **`auto`** mode silently installs updates when the app is *not* running (and falls back to notifying if it is open).
- **Built-in `doctor`:** Checks `$PATH`, Wayland/X11 session, `.desktop` validation, stale Chromium `SingletonLock` files, notification backends, and **Ubuntu 24.04+ AppArmor user-namespace Electron restrictions**.

---

## Compatibility Matrix

| Distribution | Status | Notes |
| --- | --- | --- |
| **Fedora** (Workstation / Silverblue / Bazzite) | Supported | Native systemd user timer, `notify-send`, Wayland ready |
| **Arch Linux** / EndeavourOS / Manjaro / CachyOS | Supported | Native systemd user timer, `libnotify` |
| **Ubuntu** (22.04 / 24.04+) / Pop!_OS / Mint | Supported | `doctor` detects Ubuntu 24.04+ AppArmor userns sandbox quirks |
| **Debian** (11 / 12 / 13) | Supported | Zero `pip` deps; uses system `python3` |
| **openSUSE** (Tumbleweed / Leap) | Supported | Full GNOME & KDE Plasma support |
| **Void / Artix / Alpine / Gentoo** (non-systemd) | Supported | Automatic `crontab` fallback for scheduled checks |

| Desktop Environment | Icons & Launcher | Notifications | Notes |
| --- | --- | --- | --- |
| **GNOME** (Wayland / X11) | `hicolor` + `gtk-update-icon-cache` | `notify-send` / `gdbus` | Optional `--pin` adds to GNOME Dash |
| **KDE Plasma** (5 / 6) | `hicolor` + `kbuildsycoca6`/`5` | `notify-send` / `kdialog` | Native Wayland scaling for IDE |
| **Hyprland / Sway / COSMIC** | XDG `.desktop` + `hicolor` | `notify-send` (mako/dunst/swaync) | `--json` output great for Waybar |
| **XFCE / Cinnamon / MATE** | XDG `.desktop` + `gtk-update-icon-cache` | `notify-send` | Standard FreeDesktop integration |

---

## Quick Start

### One-line install (no `sudo` required)
```bash
curl -fsSL https://raw.githubusercontent.com/undecimer/Antigravity-Updater/main/install.sh | bash
```

Or install **Antigravity App + IDE** immediately and enable daily update checks in one shot:
```bash
curl -fsSL https://raw.githubusercontent.com/undecimer/Antigravity-Updater/main/install.sh | bash -s -- --install all --timer-mode notify --interval daily
```

### Install from a local clone
```bash
git clone https://github.com/undecimer/Antigravity-Updater.git
cd Antigravity-Updater
./install.sh
```

*(You can also install with `pipx install .` or `pip install --user .`.)*

---

## CLI Reference

```bash
# Freshly install App, IDE, CLI (agy), or all (supports --pin on GNOME, --from-file for offline tarballs)
antigravity-updater install app
antigravity-updater install ide
antigravity-updater install cli
antigravity-updater install all --pin

# Atomically update installed Antigravity apps (and self-update the updater)
antigravity-updater update
antigravity-updater update app --force

# Check or apply updates for antigravity-updater itself from GitHub Releases
antigravity-updater self-update --check
antigravity-updater self-update

# Check installed vs latest versions (supports --json for Waybar/scripts)
antigravity-updater check
antigravity-updater check --json
antigravity-updater check --notify
antigravity-updater check --auto

# Inspect installed versions, paths, rollback slots, and timer state
antigravity-updater status

# Roll back immediately to the previous version if a release breaks
antigravity-updater rollback app
antigravity-updater rollback ide
antigravity-updater rollback cli

# Manage scheduled background checks (systemd user timer or cron fallback)
antigravity-updater timer enable --interval daily --mode notify
antigravity-updater timer enable --interval daily --mode auto
antigravity-updater timer status
antigravity-updater timer disable

# Diagnose PATH, Wayland, .desktop files, AppArmor, and stale locks
antigravity-updater doctor

# Cleanly remove binaries & desktop entries (preserves ~/.config user data)
antigravity-updater uninstall app
antigravity-updater uninstall all
```

---

## Configuration

Optional user config lives at `~/.config/antigravity-updater/config.json`:

```json
{
  "keep_rollback": true,
  "auto_self_update": true,
  "pin_gnome_dash": false,
  "wayland_ozone_hint": true,
  "extra_flags": {
    "app": [],
    "ide": [],
    "cli": []
  },
  "timer_mode": "notify",
  "timer_interval": "daily"
}
```

Override installation roots via environment variables if desired:
- `ANTIGRAVITY_OPT_DIR` (default: `~/.local/opt`)
- `ANTIGRAVITY_BIN_DIR` (default: `~/.local/bin`)
- Standard `XDG_DATA_HOME`, `XDG_CONFIG_HOME`, `XDG_CACHE_HOME`, `XDG_STATE_HOME`

---

## Development & Tests

Zero external test dependencies required — run the full test suite with stdlib `unittest`:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

---

## Disclaimer

This is an independent community-maintained open-source tool and is not affiliated with or endorsed by Google. All binaries are downloaded directly from Google's official download endpoints (`antigravity.google`).

## License

[MIT](LICENSE)
