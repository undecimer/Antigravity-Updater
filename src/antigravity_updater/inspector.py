"""Pure-Python Electron ASAR parser, version inspector, and /proc running-process detector."""

from __future__ import annotations

import json
import os
import re
import struct
import subprocess
from pathlib import Path
from typing import Dict, Optional

from .config import Paths, TargetSpec


class AsarError(RuntimeError):
    """Raised when an Electron .asar archive cannot be parsed."""


def read_asar_file(asar_path: Path, inner_path: str) -> bytes:
    """Read a single file from an Electron .asar archive using only Python stdlib."""
    if not asar_path.is_file():
        raise AsarError(f"ASAR file not found: {asar_path}")

    try:
        with asar_path.open("rb") as f:
            header_prefix = f.read(16)
            if len(header_prefix) < 16:
                raise AsarError("ASAR header truncated")
            _s1, payload_size, _s3, str_len = struct.unpack("<IIII", header_prefix)
            header_bytes = f.read(str_len)
            if len(header_bytes) < str_len:
                raise AsarError("ASAR JSON header truncated")
            header = json.loads(header_bytes.decode("utf-8"))
            base_offset = 8 + payload_size

            node = header
            for part in [p for p in inner_path.strip("/").split("/") if p]:
                files = node.get("files")
                if not isinstance(files, dict) or part not in files:
                    raise AsarError(f"'{inner_path}' not found inside {asar_path}")
                node = files[part]

            if "offset" not in node or "size" not in node:
                raise AsarError(f"'{inner_path}' is not a regular packed file in {asar_path}")

            f.seek(base_offset + int(node["offset"]))
            return f.read(int(node["size"]))
    except (OSError, json.JSONDecodeError, ValueError, struct.error) as exc:
        raise AsarError(f"Failed to parse {asar_path}: {exc}") from exc


def get_installed_version(paths: Paths, target: TargetSpec) -> Optional[str]:
    """Return the installed version string for `target`, or None if not installed."""
    install_dir = paths.install_dir(target)
    if not install_dir.is_dir():
        return None
    return get_version_in_dir(install_dir, target)


def get_version_in_dir(install_dir: Path, target: TargetSpec) -> Optional[str]:
    """Inspect a specific directory (current or .prev rollback slot) for its version."""
    if not install_dir.is_dir():
        return None

    if target.key == "app":
        asar = install_dir / "resources" / "app.asar"
        if not asar.is_file():
            return None
        try:
            raw = read_asar_file(asar, "package.json")
            pkg = json.loads(raw.decode("utf-8"))
            ver = pkg.get("version")
            return str(ver) if ver else None
        except (AsarError, json.JSONDecodeError, UnicodeDecodeError):
            return None

    if target.key == "ide":
        product_json = install_dir / "resources" / "app" / "product.json"
        if not product_json.is_file():
            return None
        try:
            data = json.loads(product_json.read_text(encoding="utf-8"))
            ver = data.get("ideVersion") or data.get("version")
            return str(ver) if ver else None
        except (OSError, json.JSONDecodeError):
            return None

    version_file = install_dir / ".antigravity-version"
    if version_file.is_file():
        try:
            raw_ver = version_file.read_text(encoding="utf-8").strip()
            if raw_ver:
                return raw_ver
        except OSError:
            pass

    if target.key == "cli":
        binary = target.resolve_binary(install_dir)
        if binary.is_file() and os.access(binary, os.X_OK):
            try:
                res = subprocess.run(
                    [str(binary), "--version"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                match = re.search(r"(\d+\.\d+\.\d+)", (res.stdout or "") + "\n" + (res.stderr or ""))
                if match:
                    return match.group(1)
            except (OSError, subprocess.TimeoutExpired):
                pass

    return None


def is_target_running(paths: Paths, target: TargetSpec) -> bool:
    """Check Linux /proc to see if any live process belongs to `target`'s install dir."""
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return False

    install_dir = paths.install_dir(target)
    try:
        resolved_dir = str(install_dir.resolve())
    except OSError:
        resolved_dir = str(install_dir)
    raw_dir = str(install_dir)
    my_pid = os.getpid()

    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == my_pid:
            continue
        try:
            exe = os.readlink(entry / "exe")
            # Strip trailing " (deleted)" if binary was already replaced
            exe_clean = exe.removesuffix(" (deleted)")
            if exe_clean.startswith(resolved_dir + "/") or exe_clean.startswith(raw_dir + "/"):
                return True
        except OSError:
            continue
    return False


def get_install_summary(paths: Paths, target: TargetSpec) -> Dict[str, object]:
    """Collect a structured status dictionary for a target."""
    inst_dir = paths.install_dir(target)
    prev_dir = paths.prev_dir(target)
    binary = target.resolve_binary(inst_dir)
    has_desktop = target.has_desktop_entry
    desktop_file_str = str(paths.desktop_file(target)) if has_desktop else None
    desktop_present = paths.desktop_file(target).is_file() if has_desktop else True
    return {
        "target": target.key,
        "display_name": target.display_name,
        "installed": binary.is_file(),
        "version": get_installed_version(paths, target),
        "install_dir": str(inst_dir),
        "rollback_available": prev_dir.is_dir(),
        "rollback_version": get_version_in_dir(prev_dir, target) if prev_dir.is_dir() else None,
        "running": is_target_running(paths, target),
        "has_desktop_entry": has_desktop,
        "desktop_file": desktop_file_str,
        "desktop_present": desktop_present,
        "cli_symlink": str(paths.cli_symlink(target)),
        "cli_present": paths.cli_symlink(target).exists(),
    }
