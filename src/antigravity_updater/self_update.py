"""Self-update support for antigravity-updater via official GitHub Releases."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import __version__
from .config import Paths
from .installer import InstallError, acquire_lock, safe_extract_tar_gz
from .upstream import USER_AGENT, download_file, is_newer

DEFAULT_GITHUB_REPO = "undecimer/Antigravity-Updater"


@dataclass(frozen=True)
class SelfReleaseInfo:
    tag: str
    version: str
    tarball_url: str
    html_url: str
    notes: str = ""


def github_repo_slug() -> str:
    return os.environ.get("ANTIGRAVITY_UPDATER_GITHUB_REPO", DEFAULT_GITHUB_REPO).strip()


def parse_github_release(payload: dict) -> SelfReleaseInfo:
    """Parse a GitHub `/releases/latest` JSON object into SelfReleaseInfo."""
    tag = str(payload.get("tag_name") or "").strip()
    if not tag:
        raise RuntimeError("GitHub release payload missing 'tag_name'.")
    version = tag.lstrip("vV")
    tarball_url = str(payload.get("tarball_url") or "").strip()
    if not tarball_url:
        raise RuntimeError(f"GitHub release {tag} missing 'tarball_url'.")
    html_url = str(payload.get("html_url") or "").strip()
    notes = str(payload.get("body") or "").strip()
    return SelfReleaseInfo(
        tag=tag,
        version=version,
        tarball_url=tarball_url,
        html_url=html_url,
        notes=notes,
    )


def fetch_latest_self_release(
    repo: Optional[str] = None,
    timeout: float = 15.0,
) -> Optional[SelfReleaseInfo]:
    """Fetch the latest GitHub Release for antigravity-updater. Returns None if no release exists (404)."""
    slug = repo or github_repo_slug()
    url = f"https://api.github.com/repos/{slug}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return parse_github_release(payload)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise RuntimeError(f"GitHub Releases API returned HTTP {exc.code} for {slug}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Failed to check GitHub Releases for {slug}: {exc}") from exc


def is_managed_install(paths: Paths, module_file: Optional[Path] = None) -> bool:
    """Return True if antigravity-updater is running from ~/.local/share/antigravity-updater/src."""
    src_dir = (paths.data_dir / "src").resolve()
    current = (module_file or Path(__file__)).resolve()
    try:
        current.relative_to(src_dir)
        return True
    except ValueError:
        return False


def locate_package_src_dir(extract_dir: Path) -> Path:
    """Find the `src` directory containing `antigravity_updater/__init__.py` in an extracted release."""
    for init_py in extract_dir.rglob("antigravity_updater/__init__.py"):
        pkg_dir = init_py.parent
        src_dir = pkg_dir.parent
        if src_dir.is_dir():
            return src_dir
    raise InstallError("Could not find 'antigravity_updater/__init__.py' in downloaded release archive.")


def _verify_src_importable(src_dir: Path) -> str:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(src_dir)
    res = subprocess.run(
        [sys.executable, "-c", "import antigravity_updater; print(antigravity_updater.__version__)"],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )
    if res.returncode != 0:
        raise InstallError(
            f"Self-update verification failed: {(res.stderr or res.stdout).strip()}"
        )
    return res.stdout.strip()


def apply_self_update_from_archive(archive_path: Path, paths: Paths) -> str:
    """Atomically replace `~/.local/share/antigravity-updater/src` from a release tarball with auto-rollback."""
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    target_src = paths.data_dir / "src"
    backup_src = paths.data_dir / "src.prev"

    staging_parent = Path(
        tempfile.mkdtemp(prefix=".self-update-stage-", dir=str(paths.data_dir))
    )
    try:
        extract_dir = staging_parent / "extracted"
        safe_extract_tar_gz(archive_path, extract_dir)
        new_src = locate_package_src_dir(extract_dir)

        # Pre-verify the staged package imports cleanly before swapping
        staged_ver = _verify_src_importable(new_src)

        if backup_src.exists():
            shutil.rmtree(backup_src)

        had_existing = target_src.exists()
        if had_existing:
            target_src.rename(backup_src)

        try:
            new_src.rename(target_src)
            verified_ver = _verify_src_importable(target_src)
        except Exception:
            if target_src.exists():
                shutil.rmtree(target_src, ignore_errors=True)
            if had_existing and backup_src.exists():
                backup_src.rename(target_src)
            raise

        if backup_src.exists():
            shutil.rmtree(backup_src, ignore_errors=True)

        return verified_ver or staged_ver
    finally:
        shutil.rmtree(staging_parent, ignore_errors=True)


def run_self_update(
    paths: Paths,
    *,
    force: bool = False,
    quiet: bool = False,
    allow_unmanaged: bool = False,
    release: Optional[SelfReleaseInfo] = None,
) -> dict:
    """Check GitHub Releases and atomically self-update antigravity-updater if newer."""
    rel = release if release is not None else fetch_latest_self_release()
    if rel is None:
        return {
            "status": "no-release",
            "before": __version__,
            "after": __version__,
            "url": None,
        }

    if not force and not is_newer(rel.version, __version__):
        return {
            "status": "up-to-date",
            "before": __version__,
            "after": __version__,
            "url": rel.html_url,
        }

    if not allow_unmanaged and not is_managed_install(paths):
        return {
            "status": "unmanaged",
            "before": __version__,
            "after": rel.version,
            "url": rel.html_url,
        }

    paths.cache_dir.mkdir(parents=True, exist_ok=True)
    with acquire_lock(paths):
        with tempfile.TemporaryDirectory(dir=str(paths.cache_dir)) as tmp_dl:
            archive = Path(tmp_dl) / f"antigravity-updater-{rel.version}.tar.gz"
            if not quiet:
                print(f"==> Updating antigravity-updater ({__version__} -> {rel.version})...")
            download_file(rel.tarball_url, archive, show_progress=not quiet)
            new_ver = apply_self_update_from_archive(archive, paths)

    return {
        "status": "updated",
        "before": __version__,
        "after": new_ver,
        "url": rel.html_url,
    }
