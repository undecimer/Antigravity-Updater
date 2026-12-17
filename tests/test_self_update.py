"""Unit tests for GitHub Releases self-update and automatic rollback safety."""

from __future__ import annotations

import tarfile
import tempfile
import unittest
from pathlib import Path

from antigravity_updater.config import Paths
from antigravity_updater.installer import InstallError
from antigravity_updater.self_update import (
    SelfReleaseInfo,
    apply_self_update_from_archive,
    is_managed_install,
    parse_github_release,
    run_self_update,
)


def make_release_tarball(dest: Path, version: str, broken: bool = False) -> None:
    with tempfile.TemporaryDirectory() as work:
        root = Path(work) / f"undecimer-Antigravity-Updater-{version}"
        pkg = root / "src" / "antigravity_updater"
        pkg.mkdir(parents=True)
        if broken:
            (pkg / "__init__.py").write_text("this is invalid python syntax !!!\n", encoding="utf-8")
        else:
            (pkg / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
        with tarfile.open(dest, "w:gz") as tf:
            tf.add(root, arcname=root.name)


class TestSelfUpdate(unittest.TestCase):
    def test_parse_github_release(self) -> None:
        rel = parse_github_release(
            {
                "tag_name": "v0.1.1",
                "tarball_url": "https://api.github.com/repos/undecimer/Antigravity-Updater/tarball/v0.1.1",
                "html_url": "https://github.com/undecimer/Antigravity-Updater/releases/tag/v0.1.1",
                "body": "Added self-update support",
            }
        )
        self.assertEqual(rel.tag, "v0.1.1")
        self.assertEqual(rel.version, "0.1.1")
        self.assertTrue(rel.tarball_url.endswith("/v0.1.1"))

    def test_apply_self_update_and_auto_rollback_on_broken_archive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths.from_env({"HOME": tmp})
            good_tar = Path(tmp) / "v0.2.0.tar.gz"
            bad_tar = Path(tmp) / "v0.3.0-broken.tar.gz"
            make_release_tarball(good_tar, "0.2.0", broken=False)
            make_release_tarball(bad_tar, "0.3.0", broken=True)

            ver = apply_self_update_from_archive(good_tar, paths)
            self.assertEqual(ver, "0.2.0")
            self.assertTrue((paths.data_dir / "src" / "antigravity_updater" / "__init__.py").is_file())
            self.assertTrue(
                is_managed_install(
                    paths,
                    module_file=paths.data_dir / "src" / "antigravity_updater" / "self_update.py",
                )
            )

            # Broken release must fail verification and leave v0.2.0 intact
            with self.assertRaises(InstallError):
                apply_self_update_from_archive(bad_tar, paths)
            init_text = (paths.data_dir / "src" / "antigravity_updater" / "__init__.py").read_text(
                encoding="utf-8"
            )
            self.assertIn("0.2.0", init_text)

    def test_unmanaged_install_does_not_overwrite_dev_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths.from_env({"HOME": tmp})
            fake_rel = SelfReleaseInfo(
                tag="v9.9.9",
                version="9.9.9",
                tarball_url="https://example.invalid/v9.9.9.tar.gz",
                html_url="https://example.invalid/releases/v9.9.9",
            )
            res = run_self_update(paths, release=fake_rel)
            self.assertEqual(res["status"], "unmanaged")
            self.assertEqual(res["after"], "9.9.9")


if __name__ == "__main__":
    unittest.main()
