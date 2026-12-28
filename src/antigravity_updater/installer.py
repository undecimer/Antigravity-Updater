"""Atomic install, update, rollback, and uninstall engine with flock locking & tar-slip safety."""

from __future__ import annotations

import contextlib
import fcntl
import os
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import Iterator, Optional

from .config import Paths, TargetSpec
from .inspector import get_version_in_dir


class InstallError(RuntimeError):
    """Raised when extraction, validation, or atomic swap fails."""


@contextlib.contextmanager
def acquire_lock(paths: Paths) -> Iterator[None]:
    """Acquire an exclusive advisory lock so concurrent runs never corrupt installs."""
    paths.state_dir.mkdir(parents=True, exist_ok=True)
    lock_path = paths.lock_file()
    with lock_path.open("a+", encoding="utf-8") as lock_fh:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise InstallError(
                f"Another antigravity-updater process is already running (lock: {lock_path})."
            ) from exc
        try:
            yield
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)


def safe_extract_tar_gz(archive_path: Path, dest_dir: Path) -> None:
    """Extract a .tar.gz archive while blocking path traversal (tar-slip) attacks."""
    dest_resolved = dest_dir.resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)

    with tarfile.open(archive_path, mode="r:gz") as tf:
        members = tf.getmembers()
        for member in members:
            target_path = (dest_dir / member.name).resolve()
            try:
                target_path.relative_to(dest_resolved)
            except ValueError as exc:
                raise InstallError(f"Unsafe path in archive: {member.name!r}") from exc
            if member.issym() or member.islnk():
                link_target = Path(member.linkname)
                if link_target.is_absolute():
                    raise InstallError(f"Unsafe absolute symlink in archive: {member.name!r}")
                resolved_link = (target_path.parent / link_target).resolve()
                try:
                    resolved_link.relative_to(dest_resolved)
                except ValueError as exc:
                    raise InstallError(
                        f"Unsafe symlink escaping extraction root: {member.name!r} -> {member.linkname!r}"
                    ) from exc
        # Python 3.12+ supports filter='data'/'tar'; we already validated every member explicitly
        try:
            tf.extractall(dest_dir, members=members, filter="tar")
        except TypeError:
            tf.extractall(dest_dir, members=members)


def locate_extracted_root(extract_dir: Path, target: TargetSpec) -> Path:
    """Find the directory inside `extract_dir` containing the target executable."""
    candidates = target.candidate_binary_names()
    for root, _dirs, files in os.walk(extract_dir):
        for binary_name in candidates:
            if binary_name in files:
                candidate = Path(root) / binary_name
                if os.access(candidate, os.X_OK):
                    return Path(root)
    expected = ", ".join(f"'{name}'" for name in candidates)
    raise InstallError(
        f"Could not find executable ({expected}) after extracting archive in {extract_dir}"
    )


def install_from_archive(
    archive_path: Path,
    paths: Paths,
    target: TargetSpec,
    keep_rollback: bool = True,
    expected_version: Optional[str] = None,
) -> Optional[str]:
    """
    Atomically install or replace `target` from a local .tar.gz archive.

    Stages on the same filesystem (`paths.opt_dir`) so directory swaps are atomic
    even if the Electron app is currently open.
    """
    paths.opt_dir.mkdir(parents=True, exist_ok=True)
    staging_parent = Path(
        tempfile.mkdtemp(prefix=f".{target.install_dirname}-stage-", dir=str(paths.opt_dir))
    )
    try:
        extract_dir = staging_parent / "extracted"
        safe_extract_tar_gz(archive_path, extract_dir)
        new_root = locate_extracted_root(extract_dir, target)

        if target.key == "cli":
            antigravity_bin = new_root / "antigravity"
            agy_alias = new_root / "agy"
            if antigravity_bin.is_file() and not agy_alias.exists() and not agy_alias.is_symlink():
                agy_alias.symlink_to("antigravity")

        if expected_version and expected_version.strip():
            if get_version_in_dir(new_root, target) is None:
                (new_root / ".antigravity-version").write_text(
                    f"{expected_version.strip()}\n",
                    encoding="utf-8",
                )

        install_dir = paths.install_dir(target)
        prev_dir = paths.prev_dir(target)
        backup_tmp = paths.opt_dir / f".{target.install_dirname}.swap-old"

        if backup_tmp.exists():
            shutil.rmtree(backup_tmp)

        had_existing = install_dir.exists()
        if had_existing:
            install_dir.rename(backup_tmp)

        try:
            new_root.rename(install_dir)
        except Exception:
            if had_existing and backup_tmp.exists() and not install_dir.exists():
                backup_tmp.rename(install_dir)
            raise

        if had_existing and backup_tmp.exists():
            if keep_rollback:
                if prev_dir.exists():
                    shutil.rmtree(prev_dir)
                backup_tmp.rename(prev_dir)
            else:
                shutil.rmtree(backup_tmp)

        return get_version_in_dir(install_dir, target)
    finally:
        shutil.rmtree(staging_parent, ignore_errors=True)


def rollback_target(paths: Paths, target: TargetSpec) -> Optional[str]:
    """Atomically swap the current installation with its `.prev` rollback slot."""
    install_dir = paths.install_dir(target)
    prev_dir = paths.prev_dir(target)
    if not prev_dir.is_dir():
        raise InstallError(
            f"No rollback version available for {target.display_name} (missing {prev_dir})."
        )

    swap_tmp = paths.opt_dir / f".{target.install_dirname}.rollback-tmp"
    if swap_tmp.exists():
        shutil.rmtree(swap_tmp)

    had_current = install_dir.exists()
    if had_current:
        install_dir.rename(swap_tmp)
    try:
        prev_dir.rename(install_dir)
    except Exception:
        if had_current and swap_tmp.exists() and not install_dir.exists():
            swap_tmp.rename(install_dir)
        raise

    if had_current and swap_tmp.exists():
        swap_tmp.rename(prev_dir)

    return get_version_in_dir(install_dir, target)


def remove_target_files(paths: Paths, target: TargetSpec) -> bool:
    """Remove installed binaries, rollback slot, and CLI symlink (leaves user config untouched)."""
    removed = False
    for directory in (paths.install_dir(target), paths.prev_dir(target)):
        if directory.exists():
            shutil.rmtree(directory)
            removed = True

    symlink = paths.cli_symlink(target)
    if symlink.is_symlink() or symlink.exists():
        symlink.unlink()
        removed = True

    return removed
