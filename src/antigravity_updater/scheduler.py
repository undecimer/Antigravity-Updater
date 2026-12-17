"""Cross-distro background scheduling: systemd user timers with automatic crontab fallback."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict, Optional

from .config import Paths

SERVICE_NAME = "antigravity-updater.service"
TIMER_NAME = "antigravity-updater.timer"
CRON_MARKER = "# antigravity-updater-managed"

INTERVAL_TO_SYSTEMD = {
    "hourly": "hourly",
    "6h": "*-*-* 00/6:00:00",
    "12h": "*-*-* 00/12:00:00",
    "daily": "daily",
    "weekly": "weekly",
}

INTERVAL_TO_CRON = {
    "hourly": "15 * * * *",
    "6h": "15 */6 * * *",
    "12h": "15 */12 * * *",
    "daily": "15 10 * * *",
    "weekly": "15 10 * * 1",
}


def has_systemd_user() -> bool:
    """Return True when systemd --user is running and reachable."""
    if not shutil.which("systemctl"):
        return False
    if not Path("/run/systemd/system").is_dir():
        return False
    res = subprocess.run(
        ["systemctl", "--user", "show-environment"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return res.returncode == 0


def render_systemd_service(exec_bin: str, mode: str) -> str:
    flag = "--auto" if mode == "auto" else "--notify"
    return (
        "[Unit]\n"
        "Description=Google Antigravity background update check\n"
        "After=network-online.target\n"
        "\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"ExecStart={exec_bin} check {flag}\n"
    )


def render_systemd_timer(interval: str) -> str:
    on_calendar = INTERVAL_TO_SYSTEMD.get(interval, interval)
    return (
        "[Unit]\n"
        f"Description=Scheduled Google Antigravity update check ({interval})\n"
        "\n"
        "[Timer]\n"
        f"OnCalendar={on_calendar}\n"
        "RandomizedDelaySec=15m\n"
        "Persistent=true\n"
        "\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )


def update_crontab_text(existing: str, cron_line: Optional[str]) -> str:
    """Insert, replace, or remove the managed crontab line cleanly."""
    kept = [
        line for line in existing.splitlines() if CRON_MARKER not in line
    ]
    if cron_line:
        kept.append(f"{cron_line} {CRON_MARKER}")
    return ("\n".join(kept).strip() + "\n") if kept else ""


def _resolve_exec_bin(paths: Paths) -> str:
    candidate = paths.bin_dir / "antigravity-updater"
    if candidate.exists():
        return str(candidate)
    found = shutil.which("antigravity-updater")
    if found:
        return found
    return str(candidate)


def enable_timer(
    paths: Paths,
    interval: str = "daily",
    mode: str = "notify",
    backend: Optional[str] = None,
) -> Dict[str, str]:
    """Enable scheduled update checks using systemd user timer or crontab fallback."""
    if mode not in ("notify", "auto"):
        raise ValueError(f"Unsupported timer mode: {mode!r} (expected 'notify' or 'auto')")

    exec_bin = _resolve_exec_bin(paths)
    chosen = backend or ("systemd" if has_systemd_user() else "cron")

    if chosen == "systemd":
        paths.systemd_user_dir.mkdir(parents=True, exist_ok=True)
        svc_path = paths.systemd_user_dir / SERVICE_NAME
        tmr_path = paths.systemd_user_dir / TIMER_NAME
        svc_path.write_text(render_systemd_service(exec_bin, mode), encoding="utf-8")
        tmr_path.write_text(render_systemd_timer(interval), encoding="utf-8")
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", "--now", TIMER_NAME], check=True)
        return {
            "backend": "systemd",
            "interval": interval,
            "mode": mode,
            "service": str(svc_path),
            "timer": str(tmr_path),
        }

    if chosen == "cron":
        if not shutil.which("crontab"):
            raise RuntimeError(
                "Neither systemd --user nor crontab is available on this system."
            )
        schedule = INTERVAL_TO_CRON.get(interval, "15 10 * * *")
        flag = "--auto" if mode == "auto" else "--notify"
        cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        existing = cur.stdout if cur.returncode == 0 else ""
        uid = os.getuid()
        env_prefix = f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus"
        new_text = update_crontab_text(existing, f"{schedule} {env_prefix} {exec_bin} check {flag}")
        subprocess.run(["crontab", "-"], input=new_text, text=True, check=True)
        return {"backend": "cron", "interval": interval, "mode": mode}

    raise ValueError(f"Unknown scheduler backend: {chosen!r}")


def disable_timer(paths: Paths) -> Dict[str, object]:
    """Disable and remove both systemd user timer and managed crontab entry if present."""
    removed_systemd = False
    removed_cron = False

    if has_systemd_user():
        subprocess.run(
            ["systemctl", "--user", "disable", "--now", TIMER_NAME],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    for fname in (SERVICE_NAME, TIMER_NAME):
        p = paths.systemd_user_dir / fname
        if p.exists():
            p.unlink()
            removed_systemd = True
    if removed_systemd and has_systemd_user():
        subprocess.run(
            ["systemctl", "--user", "daemon-reload"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    if shutil.which("crontab"):
        cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        if cur.returncode == 0 and CRON_MARKER in cur.stdout:
            cleaned = update_crontab_text(cur.stdout, None)
            if cleaned.strip():
                subprocess.run(["crontab", "-"], input=cleaned, text=True, check=True)
            else:
                subprocess.run(
                    ["crontab", "-r"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            removed_cron = True

    return {"removed_systemd": removed_systemd, "removed_cron": removed_cron}


def timer_status(paths: Paths) -> Dict[str, object]:
    """Inspect active scheduler state across systemd user timers and crontab."""
    status: Dict[str, object] = {
        "backend": "none",
        "active": False,
        "details": "No scheduled update timer enabled.",
    }
    if has_systemd_user():
        tmr = paths.systemd_user_dir / TIMER_NAME
        res = subprocess.run(
            ["systemctl", "--user", "is-active", TIMER_NAME],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 or tmr.is_file():
            info = subprocess.run(
                ["systemctl", "--user", "list-timers", TIMER_NAME, "--no-pager"],
                capture_output=True,
                text=True,
            )
            status = {
                "backend": "systemd",
                "active": res.stdout.strip() == "active",
                "details": info.stdout.strip() or res.stdout.strip(),
            }
            return status

    if shutil.which("crontab"):
        cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        if cur.returncode == 0 and CRON_MARKER in cur.stdout:
            lines = [ln for ln in cur.stdout.splitlines() if CRON_MARKER in ln]
            status = {
                "backend": "cron",
                "active": True,
                "details": "\n".join(lines),
            }

    return status
