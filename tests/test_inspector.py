"""Unit tests for pure-Python Electron ASAR parsing and version inspection."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path

from antigravity_updater.config import TARGETS, Paths
from antigravity_updater.inspector import AsarError, get_installed_version, read_asar_file


def build_synthetic_asar(path: Path, files: dict[str, bytes]) -> None:
    """Create a valid Electron ASAR binary archive for testing."""
    payload = bytearray()
    header_files = {}
    for name, content in files.items():
        offset = len(payload)
        payload.extend(content)
        header_files[name] = {"size": len(content), "offset": str(offset)}

    header_json = json.dumps({"files": header_files}).encode("utf-8")
    # Chromium pickle format: s1=4, s2=pickle_payload_size, s3=str_field_size, str_len=len(json)
    str_len = len(header_json)
    pad = (4 - (str_len % 4)) % 4
    padded_json = header_json + (b"\x00" * pad)
    s3 = 4 + len(padded_json)
    s2 = 4 + s3
    prefix = struct.pack("<IIII", 4, s2, s3, str_len)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(prefix + padded_json + bytes(payload))


class TestInspector(unittest.TestCase):
    def test_asar_read_and_app_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths.from_env({"HOME": tmp})
            asar = paths.install_dir(TARGETS["app"]) / "resources" / "app.asar"
            png_stub = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
            build_synthetic_asar(
                asar,
                {
                    "package.json": json.dumps({"name": "antigravity", "version": "2.41.2"}).encode(),
                    "icon.png": png_stub,
                },
            )
            self.assertEqual(get_installed_version(paths, TARGETS["app"]), "2.41.2")
            self.assertEqual(read_asar_file(asar, "icon.png"), png_stub)
            with self.assertRaises(AsarError):
                read_asar_file(asar, "does-not-exist.txt")

    def test_ide_product_json_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths.from_env({"HOME": tmp})
            pj = paths.install_dir(TARGETS["ide"]) / "resources" / "app" / "product.json"
            pj.parent.mkdir(parents=True, exist_ok=True)
            pj.write_text(json.dumps({"ideVersion": "2.10.0", "version": "1.107.0"}), encoding="utf-8")
            self.assertEqual(get_installed_version(paths, TARGETS["ide"]), "2.10.0")


if __name__ == "__main__":
    unittest.main()
