"""Unit tests for atomic install, update, rollback, uninstall, and tar-slip rejection."""

import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

from antigravity_updater.config import TARGETS, Paths
from antigravity_updater.desktop import install_cli_symlink, render_desktop_entry
from antigravity_updater.inspector import get_install_summary, get_installed_version
from antigravity_updater.installer import (
    InstallError,
    acquire_lock,
    install_from_archive,
    remove_target_files,
    rollback_target,
    safe_extract_tar_gz,
)
from tests.test_inspector import build_synthetic_asar


def make_app_tarball(dest: Path, version: str, binary_name: str = "antigravity-app") -> None:
    with tempfile.TemporaryDirectory() as work:
        root = Path(work) / "Antigravity-x64"
        root.mkdir()
        exe = root / binary_name
        exe.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
        exe.chmod(0o755)
        build_synthetic_asar(
            root / "resources" / "app.asar",
            {"package.json": json.dumps({"version": version}).encode()},
        )
        with tarfile.open(dest, "w:gz") as tf:
            tf.add(root, arcname="Antigravity-x64")


def make_cli_tarball(dest: Path, version: str, binary_name: str = "antigravity") -> None:
    with tempfile.TemporaryDirectory() as work:
        exe = Path(work) / binary_name
        exe.write_text(f"#!/bin/sh\necho 'Antigravity CLI {version}'\n", encoding="utf-8")
        exe.chmod(0o755)
        with tarfile.open(dest, "w:gz") as tf:
            tf.add(exe, arcname=binary_name)


class TestInstaller(unittest.TestCase):
    def test_install_update_rollback_uninstall_cycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths.from_env({"HOME": tmp})
            t1 = Path(tmp) / "v1.tar.gz"
            t2 = Path(tmp) / "v2.tar.gz"
            make_app_tarball(t1, "2.37.0")
            make_app_tarball(t2, "2.41.2")

            with acquire_lock(paths):
                v1 = install_from_archive(t1, paths, TARGETS["app"], keep_rollback=True)
                self.assertEqual(v1, "2.37.0")
                self.assertFalse(paths.prev_dir(TARGETS["app"]).exists())

                v2 = install_from_archive(t2, paths, TARGETS["app"], keep_rollback=True)
                self.assertEqual(v2, "2.41.2")
                self.assertTrue(paths.prev_dir(TARGETS["app"]).is_dir())

                rolled = rollback_target(paths, TARGETS["app"])
                self.assertEqual(rolled, "2.37.0")
                self.assertEqual(get_installed_version(paths, TARGETS["app"]), "2.37.0")

                self.assertTrue(remove_target_files(paths, TARGETS["app"]))
                self.assertIsNone(get_installed_version(paths, TARGETS["app"]))

    def test_supports_legacy_and_renamed_app_binary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths.from_env({"HOME": tmp})
            legacy_tar = Path(tmp) / "v2.38.0.tar.gz"
            new_tar = Path(tmp) / "v2.42.0.tar.gz"
            make_app_tarball(legacy_tar, "2.38.0", binary_name="antigravity")
            make_app_tarball(new_tar, "2.42.0", binary_name="antigravity-app")

            target = TARGETS["app"]
            with acquire_lock(paths):
                self.assertEqual(install_from_archive(legacy_tar, paths, target), "2.38.0")
                self.assertTrue(get_install_summary(paths, target)["installed"])
                link = install_cli_symlink(paths, target)
                self.assertEqual(link.resolve().name, "antigravity")
                self.assertIn("/antigravity %U", render_desktop_entry(paths, target))

                self.assertEqual(install_from_archive(new_tar, paths, target), "2.42.0")
                self.assertTrue(get_install_summary(paths, target)["installed"])
                link = install_cli_symlink(paths, target)
                self.assertEqual(link.resolve().name, "antigravity-app")
                self.assertIn("/antigravity-app %U", render_desktop_entry(paths, target))

                self.assertEqual(rollback_target(paths, target), "2.38.0")
                self.assertTrue(get_install_summary(paths, target)["installed"])
                link = install_cli_symlink(paths, target)
                self.assertEqual(link.resolve().name, "antigravity")

    def test_cli_install_version_stamp_symlink_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths.from_env({"HOME": tmp})
            t1 = Path(tmp) / "cli-v1.tar.gz"
            t2 = Path(tmp) / "cli-v2.tar.gz"
            make_cli_tarball(t1, "1.6.3")
            make_cli_tarball(t2, "1.6.4")

            target = TARGETS["cli"]
            with acquire_lock(paths):
                v1 = install_from_archive(t1, paths, target, keep_rollback=True, expected_version="1.6.3")
                self.assertEqual(v1, "1.6.3")
                link = install_cli_symlink(paths, target)
                self.assertEqual(link.name, "agy")
                self.assertEqual(link.resolve(), paths.install_dir(target) / "antigravity")
                self.assertTrue((paths.install_dir(target) / "agy").is_symlink())
                summary = get_install_summary(paths, target)
                self.assertTrue(summary["installed"])
                self.assertFalse(summary["has_desktop_entry"])
                self.assertIsNone(summary["desktop_file"])

                v2 = install_from_archive(t2, paths, target, keep_rollback=True, expected_version="1.6.4")
                self.assertEqual(v2, "1.6.4")
                self.assertEqual(get_installed_version(paths, target), "1.6.4")

                rolled = rollback_target(paths, target)
                self.assertEqual(rolled, "1.6.3")
                self.assertEqual(get_installed_version(paths, target), "1.6.3")

                self.assertTrue(remove_target_files(paths, target))
                self.assertIsNone(get_installed_version(paths, target))

    def test_rejects_tar_slip_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            evil_tar = Path(tmp) / "evil.tar.gz"
            with tarfile.open(evil_tar, "w:gz") as tf:
                info = tarfile.TarInfo(name="../../escape.txt")
                data = b"pwned"
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))

            with self.assertRaises(InstallError):
                safe_extract_tar_gz(evil_tar, Path(tmp) / "out")


if __name__ == "__main__":
    unittest.main()
