"""Unit tests for atomic install, update, rollback, uninstall, and tar-slip rejection."""

import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

from antigravity_updater.config import TARGETS, Paths
from antigravity_updater.inspector import get_installed_version
from antigravity_updater.installer import (
    InstallError,
    acquire_lock,
    install_from_archive,
    remove_target_files,
    rollback_target,
    safe_extract_tar_gz,
)
from tests.test_inspector import build_synthetic_asar


def make_app_tarball(dest: Path, version: str) -> None:
    with tempfile.TemporaryDirectory() as work:
        root = Path(work) / "Antigravity-x64"
        root.mkdir()
        exe = root / "antigravity"
        exe.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
        exe.chmod(0o755)
        build_synthetic_asar(
            root / "resources" / "app.asar",
            {"package.json": json.dumps({"version": version}).encode()},
        )
        with tarfile.open(dest, "w:gz") as tf:
            tf.add(root, arcname="Antigravity-x64")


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
