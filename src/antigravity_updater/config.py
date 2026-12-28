"""XDG paths, platform/architecture detection, target metadata, and user configuration."""

from __future__ import annotations

import json
import os
import platform
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional


@dataclass(frozen=True)
class TargetSpec:
    """Metadata describing an installable Antigravity surface."""

    key: str  # "app" or "ide"
    display_name: str
    generic_name: str
    comment: str
    install_dirname: str
    binary_relpath: str
    cli_relpath: str
    cli_name: str
    desktop_filename: str
    wm_class: str
    icon_name: str
    url_scheme: str
    mime_types: tuple[str, ...]
    keywords: tuple[str, ...]
    supports_wayland_hint: bool
    binary_aliases: tuple[str, ...] = ()
    cli_aliases: tuple[str, ...] = ()
    has_desktop_entry: bool = True

    def candidate_binary_names(self) -> tuple[str, ...]:
        names = [Path(self.binary_relpath).name]
        for alias in self.binary_aliases:
            name = Path(alias).name
            if name not in names:
                names.append(name)
        return tuple(names)

    def resolve_binary(self, install_dir: Path) -> Path:
        for rel in (self.binary_relpath, *self.binary_aliases):
            candidate = install_dir / rel
            if candidate.is_file():
                return candidate
        return install_dir / self.binary_relpath

    def resolve_cli(self, install_dir: Path) -> Path:
        for rel in (self.cli_relpath, *self.cli_aliases):
            candidate = install_dir / rel
            if candidate.is_file():
                return candidate
        return install_dir / self.cli_relpath

    def resolve_wm_class(self, install_dir: Path) -> str:
        """Resolve StartupWMClass / Wayland app_id matching the installed binary."""
        return self.resolve_binary(install_dir).name or self.wm_class


TARGETS: Dict[str, TargetSpec] = {
    "app": TargetSpec(
        key="app",
        display_name="Google Antigravity",
        generic_name="AI Development Platform",
        comment="Agentic Desktop Application by Google",
        install_dirname="antigravity",
        binary_relpath="antigravity-app",
        cli_relpath="antigravity-app",
        binary_aliases=("antigravity",),
        cli_aliases=("antigravity",),
        cli_name="antigravity",
        desktop_filename="antigravity.desktop",
        wm_class="antigravity-app",
        icon_name="antigravity",
        url_scheme="antigravity",
        mime_types=("x-scheme-handler/antigravity",),
        keywords=("Google", "Antigravity", "AI", "Agent", "Gemini", "IDE", "Code", "Development"),
        supports_wayland_hint=False,
    ),
    "ide": TargetSpec(
        key="ide",
        display_name="Antigravity IDE",
        generic_name="AI Code Editor",
        comment="AI-first Integrated Development Environment by Google",
        install_dirname="antigravity-ide",
        binary_relpath="antigravity-ide",
        cli_relpath="bin/antigravity-ide",
        cli_name="antigravity-ide",
        desktop_filename="antigravity-ide.desktop",
        wm_class="antigravity-ide",
        icon_name="antigravity-ide",
        url_scheme="antigravity-ide",
        mime_types=("x-scheme-handler/antigravity-ide", "inode/directory"),
        keywords=("Google", "Antigravity", "IDE", "Code", "Editor", "AI", "Agent", "Gemini", "Development"),
        supports_wayland_hint=True,
    ),
    "cli": TargetSpec(
        key="cli",
        display_name="Antigravity CLI",
        generic_name="AI Terminal Agent",
        comment="Terminal-based AI coding agent by Google (agy)",
        install_dirname="antigravity-cli",
        binary_relpath="antigravity",
        cli_relpath="antigravity",
        binary_aliases=("agy",),
        cli_aliases=("agy",),
        cli_name="agy",
        desktop_filename="",
        wm_class="",
        icon_name="",
        url_scheme="",
        mime_types=(),
        keywords=(),
        supports_wayland_hint=False,
        has_desktop_entry=False,
    ),
}


@dataclass(frozen=True)
class Paths:
    """Resolved XDG-compliant user directories (no root privileges required)."""

    home: Path
    opt_dir: Path
    bin_dir: Path
    data_dir: Path
    config_dir: Path
    cache_dir: Path
    state_dir: Path
    applications_dir: Path
    icons_dir: Path
    systemd_user_dir: Path

    @classmethod
    def from_env(cls, env: Optional[Dict[str, str]] = None) -> "Paths":
        e = env if env is not None else os.environ
        home = Path(e.get("HOME") or str(Path.home())).expanduser()
        local = home / ".local"
        data_home = Path(e.get("XDG_DATA_HOME") or (local / "share")).expanduser()
        config_home = Path(e.get("XDG_CONFIG_HOME") or (home / ".config")).expanduser()
        cache_home = Path(e.get("XDG_CACHE_HOME") or (home / ".cache")).expanduser()
        state_home = Path(e.get("XDG_STATE_HOME") or (local / "state")).expanduser()
        opt_dir = Path(e.get("ANTIGRAVITY_OPT_DIR") or (local / "opt")).expanduser()
        bin_dir = Path(e.get("ANTIGRAVITY_BIN_DIR") or (local / "bin")).expanduser()
        return cls(
            home=home,
            opt_dir=opt_dir,
            bin_dir=bin_dir,
            data_dir=data_home / "antigravity-updater",
            config_dir=config_home / "antigravity-updater",
            cache_dir=cache_home / "antigravity-updater",
            state_dir=state_home / "antigravity-updater",
            applications_dir=data_home / "applications",
            icons_dir=data_home / "icons" / "hicolor",
            systemd_user_dir=config_home / "systemd" / "user",
        )

    def install_dir(self, target: TargetSpec) -> Path:
        return self.opt_dir / target.install_dirname

    def prev_dir(self, target: TargetSpec) -> Path:
        return self.opt_dir / f"{target.install_dirname}.prev"

    def desktop_file(self, target: TargetSpec) -> Path:
        return self.applications_dir / target.desktop_filename

    def cli_symlink(self, target: TargetSpec) -> Path:
        return self.bin_dir / target.cli_name

    def lock_file(self) -> Path:
        return self.state_dir / "updater.lock"

    def config_file(self) -> Path:
        return self.config_dir / "config.json"


DEFAULT_CONFIG: Dict[str, object] = {
    "keep_rollback": True,
    "auto_self_update": True,
    "pin_gnome_dash": False,
    "wayland_ozone_hint": True,
    "extra_flags": {
        "app": [],
        "ide": [],
        "cli": [],
    },
    "timer_mode": "notify",
    "timer_interval": "daily",
}


def load_config(paths: Paths) -> Dict[str, object]:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    path = paths.config_file()
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except (OSError, json.JSONDecodeError):
            pass
    return cfg


def save_config(paths: Paths, cfg: Dict[str, object]) -> None:
    paths.config_dir.mkdir(parents=True, exist_ok=True)
    paths.config_file().write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def detect_arch(machine: Optional[str] = None) -> str:
    """Map uname machine architecture to Google Antigravity Linux download slug."""
    m = (machine or platform.machine()).lower()
    if m in ("x86_64", "amd64"):
        return "linux-x64"
    if m in ("aarch64", "arm64"):
        return "linux-arm"
    raise RuntimeError(f"Unsupported CPU architecture for Antigravity Linux builds: {m}")


def detect_cli_manifest_platform(arch: str) -> str:
    """Map internal release arch slug to the official Antigravity CLI manifest platform name."""
    if arch == "linux-x64":
        return "linux_amd64"
    if arch == "linux-arm":
        return "linux_arm64"
    raise RuntimeError(f"Unsupported architecture for Antigravity CLI manifest: {arch}")


def detect_distro() -> str:
    """Read PRETTY_NAME from /etc/os-release if available."""
    os_release = Path("/etc/os-release")
    if not os_release.is_file():
        return platform.system()
    try:
        for line in os_release.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return platform.system()
