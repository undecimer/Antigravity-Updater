"""Discover latest official Antigravity Linux releases and download archives safely."""

from __future__ import annotations

import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

from . import __version__
from .config import detect_cli_manifest_platform

DOWNLOAD_PAGE_URL = "https://antigravity.google/download?os=linux"
CLI_MANIFEST_BASE_URL = (
    "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests"
)
USER_AGENT = f"antigravity-updater/{__version__} (+https://github.com/undecimer/Antigravity-Updater)"

# Regexes matching Google's official download endpoints for x64 and arm64
APP_URL_TEMPLATE = (
    r"https://storage\.googleapis\.com/antigravity-public/antigravity-hub/"
    r"([0-9]+\.[0-9]+\.[0-9]+)-[^\"'\s/]+/{arch}/Antigravity\.tar\.gz"
)
IDE_URL_TEMPLATE = (
    r"https://edgedl\.me\.gvt1\.com/edgedl/release2/[^\"'\s/]+/antigravity/stable/"
    r"([0-9]+\.[0-9]+\.[0-9]+)-[^\"'\s/]+/{arch}/Antigravity(?:%20|\s)IDE\.tar\.gz"
)


@dataclass(frozen=True)
class ReleaseInfo:
    target_key: str
    version: str
    url: str
    arch: str
    sha512: Optional[str] = None


def parse_version_tuple(version: Optional[str]) -> Tuple[int, ...]:
    if not version:
        return ()
    nums = re.findall(r"\d+", version)
    return tuple(int(n) for n in nums)


def is_newer(latest: Optional[str], installed: Optional[str]) -> bool:
    if not latest:
        return False
    if not installed:
        return True
    latest_t = parse_version_tuple(latest)
    inst_t = parse_version_tuple(installed)
    if latest_t and inst_t:
        return latest_t > inst_t
    return latest != installed


def parse_releases_from_html(html: str, arch: str) -> Dict[str, ReleaseInfo]:
    """Extract official App and IDE release URLs and versions for the given arch."""
    releases: Dict[str, ReleaseInfo] = {}
    arch_re = re.escape(arch)

    app_match = re.search(APP_URL_TEMPLATE.format(arch=arch_re), html)
    if app_match:
        releases["app"] = ReleaseInfo(
            target_key="app",
            version=app_match.group(1),
            url=app_match.group(0),
            arch=arch,
        )

    ide_match = re.search(IDE_URL_TEMPLATE.format(arch=arch_re), html)
    if ide_match:
        url = ide_match.group(0).replace(" ", "%20")
        releases["ide"] = ReleaseInfo(
            target_key="ide",
            version=ide_match.group(1),
            url=url,
            arch=arch,
        )

    return releases


def parse_cli_manifest(payload: dict, arch: str) -> Optional[ReleaseInfo]:
    """Parse an official Antigravity CLI manifest JSON payload into ReleaseInfo."""
    if not isinstance(payload, dict):
        return None
    version = str(payload.get("version") or "").strip()
    url = str(payload.get("url") or "").strip()
    if not version or not url:
        return None
    sha_raw = payload.get("sha512")
    sha512 = str(sha_raw).strip().lower() if sha_raw else None
    return ReleaseInfo(
        target_key="cli",
        version=version,
        url=url,
        arch=arch,
        sha512=sha512,
    )


def fetch_cli_release(
    arch: str,
    timeout: float = 15.0,
    retries: int = 2,
    manifest_base_url: str = CLI_MANIFEST_BASE_URL,
) -> Optional[ReleaseInfo]:
    """Fetch official Antigravity CLI release manifest with retry backoff."""
    platform_slug = detect_cli_manifest_platform(arch)
    manifest_url = f"{manifest_base_url.rstrip('/')}/{platform_slug}.json"
    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                manifest_url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            rel = parse_cli_manifest(payload, arch)
            if rel is None:
                raise RuntimeError(f"Malformed CLI manifest received from {manifest_url}")
            return rel
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Failed to fetch CLI release manifest from {manifest_url}: {last_err}")


def verify_sha512(file_path: Path, expected_sha512: str) -> None:
    """Stream-verify SHA-512 checksum of `file_path` against `expected_sha512`."""
    expected = expected_sha512.strip().lower()
    if not expected:
        return
    h = hashlib.sha512()
    with file_path.open("rb") as fh:
        while True:
            chunk = fh.read(256 * 1024)
            if not chunk:
                break
            h.update(chunk)
    actual = h.hexdigest().lower()
    if actual != expected:
        raise RuntimeError(
            f"SHA-512 checksum mismatch for {file_path.name}: expected {expected}, got {actual}"
        )


def fetch_latest_releases(
    arch: str,
    timeout: float = 20.0,
    retries: int = 2,
    download_page_url: str = DOWNLOAD_PAGE_URL,
    cli_manifest_base_url: str = CLI_MANIFEST_BASE_URL,
) -> Dict[str, ReleaseInfo]:
    """Fetch official Antigravity Linux App/IDE HTML releases and CLI JSON manifest."""
    releases: Dict[str, ReleaseInfo] = {}
    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                download_page_url,
                headers={"User-Agent": USER_AGENT},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
            releases = parse_releases_from_html(html, arch)
            last_err = None
            break
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))

    # Also attempt fetching the official CLI manifest (non-fatal if App/IDE succeeded)
    cli_err: Optional[Exception] = None
    try:
        cli_rel = fetch_cli_release(
            arch,
            timeout=min(timeout, 15.0),
            retries=retries,
            manifest_base_url=cli_manifest_base_url,
        )
        if cli_rel is not None:
            releases["cli"] = cli_rel
    except RuntimeError as exc:
        cli_err = exc

    if not releases:
        detail = last_err or cli_err or "no release URLs found"
        raise RuntimeError(
            f"Failed to fetch release metadata from {download_page_url}: {detail}"
        )
    return releases


def download_file(
    url: str,
    dest: Path,
    timeout: float = 60.0,
    show_progress: bool = True,
) -> Path:
    """Stream-download a URL to `dest` with optional terminal progress bar."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    dest.parent.mkdir(parents=True, exist_ok=True)
    is_tty = show_progress and sys.stderr.isatty()

    with urllib.request.urlopen(req, timeout=timeout) as resp:
        total_hdr = resp.headers.get("Content-Length")
        total = int(total_hdr) if total_hdr and total_hdr.isdigit() else 0
        downloaded = 0
        chunk_size = 256 * 1024
        last_print = 0.0

        with dest.open("wb") as out:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                now = time.monotonic()
                if is_tty and (now - last_print >= 0.1 or (total and downloaded >= total)):
                    last_print = now
                    _render_progress(downloaded, total)

    if is_tty:
        sys.stderr.write("\n")
        sys.stderr.flush()
    return dest


def _render_progress(downloaded: int, total: int) -> None:
    mb_done = downloaded / (1024 * 1024)
    if total > 0:
        pct = min(100.0, (downloaded / total) * 100.0)
        mb_total = total / (1024 * 1024)
        bars = int(pct / 4)
        bar = "#" * bars + "-" * (25 - bars)
        sys.stderr.write(f"\r  [{bar}] {pct:5.1f}% ({mb_done:.1f}/{mb_total:.1f} MiB)")
    else:
        sys.stderr.write(f"\r  Downloaded {mb_done:.1f} MiB...")
    sys.stderr.flush()
