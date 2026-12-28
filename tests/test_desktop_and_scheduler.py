"""Unit tests for XDG desktop entries, icon extraction, and scheduler templates."""

import json
import struct
import tempfile
import unittest
from pathlib import Path

from antigravity_updater.config import TARGETS, Paths
from antigravity_updater.desktop import (
    install_desktop_entry,
    install_icons,
    pin_to_gnome_dash,
    remove_desktop_integration,
    render_desktop_entry,
)
from antigravity_updater.scheduler import (
    CRON_MARKER,
    render_systemd_service,
    render_systemd_timer,
    update_crontab_text,
)
from tests.test_inspector import build_synthetic_asar


def make_png_header(w: int, h: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + struct.pack(">II", w, h) + b"\x00" * 12


class TestDesktopAndScheduler(unittest.TestCase):
    def test_desktop_entry_rendering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths.from_env({"HOME": tmp})
            ide_entry = render_desktop_entry(paths, TARGETS["ide"], wayland_ozone_hint=True)
            self.assertIn("--ozone-platform-hint=auto %F", ide_entry)
            self.assertIn("StartupWMClass=antigravity-ide", ide_entry)
            self.assertIn("[Desktop Action new-empty-window]", ide_entry)

            ide_no_hint = render_desktop_entry(paths, TARGETS["ide"], wayland_ozone_hint=False)
            self.assertNotIn("--ozone-platform-hint=auto", ide_no_hint)

            written = install_desktop_entry(paths, TARGETS["app"])
            self.assertTrue(written.is_file())
            self.assertIn("StartupWMClass=antigravity-app\n", written.read_text(encoding="utf-8"))

            # Legacy v2.38.0 binary layout keeps StartupWMClass=antigravity
            app_dir = paths.install_dir(TARGETS["app"])
            app_dir.mkdir(parents=True, exist_ok=True)
            legacy_bin = app_dir / "antigravity"
            legacy_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            legacy_entry = render_desktop_entry(paths, TARGETS["app"])
            self.assertIn("StartupWMClass=antigravity\n", legacy_entry)

            # Modern v2.42.0+ binary layout uses StartupWMClass=antigravity-app
            modern_bin = app_dir / "antigravity-app"
            modern_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            modern_entry = render_desktop_entry(paths, TARGETS["app"])
            self.assertIn("StartupWMClass=antigravity-app\n", modern_entry)

    def test_app_icon_extraction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths.from_env({"HOME": tmp})
            asar = paths.install_dir(TARGETS["app"]) / "resources" / "app.asar"
            png = make_png_header(512, 512)
            build_synthetic_asar(
                asar,
                {
                    "package.json": json.dumps({"version": "2.41.2"}).encode(),
                    "icon.png": png,
                },
            )
            icons = install_icons(paths, TARGETS["app"])
            self.assertEqual(len(icons), 1)
            self.assertEqual(icons[0].read_bytes(), png)

    def test_cli_target_desktop_noops(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths.from_env({"HOME": tmp})
            cli = TARGETS["cli"]
            self.assertEqual(install_icons(paths, cli), [])
            self.assertIsNone(install_desktop_entry(paths, cli))
            self.assertFalse(pin_to_gnome_dash(cli))
            # Must not touch applications dir
            remove_desktop_integration(paths, cli)
            self.assertFalse(paths.applications_dir.exists())

    def test_systemd_and_crontab_rendering(self) -> None:
        svc_notify = render_systemd_service("/usr/local/bin/antigravity-updater", "notify")
        self.assertIn("ExecStart=/usr/local/bin/antigravity-updater check --notify", svc_notify)
        svc_auto = render_systemd_service("/usr/local/bin/antigravity-updater", "auto")
        self.assertIn("ExecStart=/usr/local/bin/antigravity-updater check --auto", svc_auto)

        tmr = render_systemd_timer("daily")
        self.assertIn("OnCalendar=daily", tmr)
        self.assertIn("Persistent=true", tmr)

        existing = "0 3 * * * /usr/bin/backup\n"
        added = update_crontab_text(existing, "15 10 * * * antigravity-updater check --notify")
        self.assertIn(CRON_MARKER, added)
        self.assertIn("/usr/bin/backup", added)
        # Idempotent replace
        replaced = update_crontab_text(added, "15 */6 * * * antigravity-updater check --auto")
        self.assertEqual(replaced.count(CRON_MARKER), 1)
        self.assertIn("--auto", replaced)
        # Clean remove
        removed = update_crontab_text(replaced, None)
        self.assertNotIn(CRON_MARKER, removed)
        self.assertIn("/usr/bin/backup", removed)


if __name__ == "__main__":
    unittest.main()
