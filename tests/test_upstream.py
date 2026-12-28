"""Unit tests for upstream HTML release parsing and version comparison."""

import hashlib
import tempfile
import unittest
from pathlib import Path

from antigravity_updater.upstream import (
    is_newer,
    parse_cli_manifest,
    parse_releases_from_html,
    parse_version_tuple,
    verify_sha512,
)

SAMPLE_HTML = """
<html><body>
<a href="https://storage.googleapis.com/antigravity-public/antigravity-hub/2.41.2-6477684595884032/linux-x64/Antigravity.tar.gz">App x64</a>
<a href="https://storage.googleapis.com/antigravity-public/antigravity-hub/2.41.2-6477684595884032/linux-arm/Antigravity.tar.gz">App arm</a>
<a href="https://edgedl.me.gvt1.com/edgedl/release2/j0qc3/antigravity/stable/2.10.0-5643617398816768/linux-x64/Antigravity%20IDE.tar.gz">IDE x64</a>
<a href="https://edgedl.me.gvt1.com/edgedl/release2/j0qc3/antigravity/stable/2.10.0-5643617398816768/linux-arm/Antigravity%20IDE.tar.gz">IDE arm</a>
</body></html>
"""


class TestUpstream(unittest.TestCase):
    def test_parse_x64_releases(self) -> None:
        rel = parse_releases_from_html(SAMPLE_HTML, "linux-x64")
        self.assertIn("app", rel)
        self.assertIn("ide", rel)
        self.assertEqual(rel["app"].version, "2.41.2")
        self.assertTrue(rel["app"].url.endswith("/linux-x64/Antigravity.tar.gz"))
        self.assertEqual(rel["ide"].version, "2.10.0")
        self.assertTrue(rel["ide"].url.endswith("/linux-x64/Antigravity%20IDE.tar.gz"))

    def test_parse_arm_releases(self) -> None:
        rel = parse_releases_from_html(SAMPLE_HTML, "linux-arm")
        self.assertEqual(rel["app"].version, "2.41.2")
        self.assertIn("/linux-arm/", rel["app"].url)
        self.assertEqual(rel["ide"].version, "2.10.0")
        self.assertIn("/linux-arm/", rel["ide"].url)

    def test_version_comparison(self) -> None:
        self.assertEqual(parse_version_tuple("2.41.2"), (2, 41, 2))
        self.assertTrue(is_newer("2.41.2", "2.37.0"))
        self.assertTrue(is_newer("2.10.0", "2.9.9"))
        self.assertTrue(is_newer("2.41.2", None))
        self.assertFalse(is_newer("2.41.2", "2.41.2"))
        self.assertFalse(is_newer("2.37.0", "2.41.2"))

    def test_parse_cli_manifest(self) -> None:
        payload = {
            "version": "1.6.4",
            "url": "https://storage.googleapis.com/antigravity-public/antigravity-cli/1.6.4/linux-x64/cli_linux_x64.tar.gz",
            "sha512": "ABCDEF01",
        }
        rel = parse_cli_manifest(payload, "linux-x64")
        self.assertIsNotNone(rel)
        assert rel is not None
        self.assertEqual(rel.target_key, "cli")
        self.assertEqual(rel.version, "1.6.4")
        self.assertEqual(rel.sha512, "abcdef01")
        self.assertIsNone(parse_cli_manifest({"version": "1.6.4"}, "linux-x64"))

    def test_verify_sha512(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "cli.tar.gz"
            data = b"antigravity-cli-binary-test"
            p.write_bytes(data)
            expected = hashlib.sha512(data).hexdigest()
            verify_sha512(p, expected)
            verify_sha512(p, expected.upper())
            with self.assertRaises(RuntimeError):
                verify_sha512(p, "0" * 128)


if __name__ == "__main__":
    unittest.main()
