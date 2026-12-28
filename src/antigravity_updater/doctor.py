"""Cross-distro health diagnostics (`antigravity-updater doctor`)."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List

from .config import TARGETS, Paths, detect_arch, detect_distro
from .desktop import detect_desktop_environment
from .scheduler import timer_status


@dataclass(frozen=True)
class CheckResult:
    status: str  # "OK", "WARN", "FAIL"
    name: str
    detail: str


def run_diagnostics(paths: Paths) -> List[CheckResult]:
    results: List[CheckResult] = []

    # 1. Distro & architecture
    distro = detect_distro()
    try:
        arch = detect_arch()
        results.append(CheckResult("OK", "Platform", f"{distro} ({arch})"))
    except RuntimeError as exc:
        results.append(CheckResult("FAIL", "Platform", str(exc)))

    # 2. Desktop Environment & session
    de = detect_desktop_environment()
    results.append(
        CheckResult("OK", "Desktop session", f"{de['desktop']} ({de['session_type']})")
    )

    # 3. ~/.local/bin in PATH
    path_entries = [Path(p).expanduser().resolve() for p in os.environ.get("PATH", "").split(":") if p]
    bin_resolved = paths.bin_dir.expanduser().resolve()
    if bin_resolved in path_entries:
        results.append(CheckResult("OK", "PATH", f"{paths.bin_dir} is in $PATH"))
    else:
        results.append(
            CheckResult(
                "WARN",
                "PATH",
                f"{paths.bin_dir} is not in $PATH — add `export PATH=\"$HOME/.local/bin:$PATH\"` to your shell profile.",
            )
        )

    # 4. Ubuntu 24.04+ AppArmor unprivileged userns check (common Electron launch blocker)
    apparmor_userns = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")
    if apparmor_userns.is_file():
        try:
            val = apparmor_userns.read_text(encoding="utf-8").strip()
            if val == "1":
                results.append(
                    CheckResult(
                        "WARN",
                        "Ubuntu AppArmor userns",
                        "kernel.apparmor_restrict_unprivileged_userns=1 is active. "
                        "If Electron fails to start with a sandbox error, create an AppArmor profile "
                        "for ~/.local/opt/antigravity/antigravity or launch with `--no-sandbox`.",
                    )
                )
            else:
                results.append(CheckResult("OK", "AppArmor userns", "Unprivileged user namespaces allowed"))
        except OSError:
            pass

    # 5. Desktop notification backend
    backends = [tool for tool in ("notify-send", "gdbus", "kdialog") if shutil.which(tool)]
    if backends:
        results.append(CheckResult("OK", "Notifications", f"Available backend(s): {', '.join(backends)}"))
    else:
        results.append(
            CheckResult(
                "WARN",
                "Notifications",
                "No notification CLI found (install `libnotify` / `libnotify-bin` for desktop alerts).",
            )
        )

    # 6. Validate installed .desktop entries and CLI symlinks
    validator = shutil.which("desktop-file-validate")
    for target in TARGETS.values():
        inst_dir = paths.install_dir(target)
        binary = target.resolve_binary(inst_dir)
        if binary.is_file():
            link = paths.cli_symlink(target)
            if link.exists() and os.access(link, os.X_OK):
                results.append(CheckResult("OK", f"CLI symlink ({target.key})", f"OK: {link}"))
            else:
                results.append(
                    CheckResult(
                        "WARN",
                        f"CLI symlink ({target.key})",
                        f"Missing or broken symlink: {link} — run `antigravity-updater install {target.key} --force`.",
                    )
                )
        if not target.has_desktop_entry:
            continue
        df = paths.desktop_file(target)
        if not df.is_file():
            continue
        if validator:
            res = subprocess.run([validator, str(df)], capture_output=True, text=True)
            if res.returncode == 0:
                results.append(CheckResult("OK", f"Desktop entry ({target.key})", f"Valid: {df}"))
            else:
                msg = (res.stdout + res.stderr).strip() or "validation failed"
                results.append(CheckResult("WARN", f"Desktop entry ({target.key})", msg))
        else:
            results.append(CheckResult("OK", f"Desktop entry ({target.key})", f"Present: {df}"))

    # 7. Check for stale Chromium SingletonLock (e.g. after hostname change)
    hostname = socket.gethostname()
    for cfg_name in ("Antigravity", "Antigravity IDE"):
        lock = paths.home / ".config" / cfg_name / "SingletonLock"
        if lock.is_symlink():
            try:
                target_str = os.readlink(lock)
                if "-" in target_str:
                    lock_host = target_str.rsplit("-", 1)[0]
                    if lock_host and lock_host != hostname:
                        results.append(
                            CheckResult(
                                "WARN",
                                f"SingletonLock ({cfg_name})",
                                f"Stale lock points to old hostname '{lock_host}' (current: '{hostname}'). "
                                f"Remove `{lock}` if the app refuses to open.",
                            )
                        )
            except OSError:
                pass

    # 8. Scheduler status
    sched = timer_status(paths)
    if sched["active"]:
        results.append(CheckResult("OK", "Update timer", f"Active via {sched['backend']}"))
    else:
        results.append(
            CheckResult(
                "WARN",
                "Update timer",
                "Not enabled. Run `antigravity-updater timer enable` for daily checks.",
            )
        )

    return results
