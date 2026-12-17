"""Cross-DE Linux desktop notifications (libnotify, raw D-Bus gdbus, KDE kdialog)."""

from __future__ import annotations

import shutil
import subprocess


def send_notification(
    title: str,
    body: str,
    icon: str = "antigravity",
    app_name: str = "Google Antigravity",
) -> bool:
    """Send a desktop notification using the best available backend on the current Linux DE."""
    # 1. Standard FreeDesktop libnotify (`notify-send`) — GNOME, XFCE, Hyprland, Sway, Cinnamon, COSMIC
    if shutil.which("notify-send"):
        res = subprocess.run(
            ["notify-send", "-a", app_name, "-i", icon, title, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if res.returncode == 0:
            return True

    # 2. Raw FreeDesktop D-Bus org.freedesktop.Notifications via `gdbus` (zero libnotify-bin needed)
    if shutil.which("gdbus"):
        res = subprocess.run(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                "org.freedesktop.Notifications",
                "--object-path",
                "/org/freedesktop/Notifications",
                "--method",
                "org.freedesktop.Notifications.Notify",
                app_name,
                "0",
                icon,
                title,
                body,
                "[]",
                "{}",
                "8000",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if res.returncode == 0:
            return True

    # 3. KDE Plasma fallback (`kdialog`)
    if shutil.which("kdialog"):
        res = subprocess.run(
            ["kdialog", "--title", title, "--passivepopup", body, "8"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if res.returncode == 0:
            return True

    return False
