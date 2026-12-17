"""Unit tests for upstream HTML release parsing and version comparison."""

import unittest

from antigravity_updater.upstream import is_newer, parse_releases_from_html, parse_version_tuple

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


if __name__ == "__main__":
    unittest.main()
