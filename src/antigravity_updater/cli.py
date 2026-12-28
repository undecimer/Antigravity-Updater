"""Command-line interface for antigravity-updater."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from . import __version__
from .config import (
    TARGETS,
    Paths,
    TargetSpec,
    detect_arch,
    load_config,
    save_config,
)
from .desktop import (
    install_cli_symlink,
    install_desktop_entry,
    install_icons,
    pin_to_gnome_dash,
    refresh_desktop_caches,
    remove_desktop_integration,
)
from .doctor import run_diagnostics
from .inspector import get_install_summary, get_installed_version, is_target_running
from .installer import (
    InstallError,
    acquire_lock,
    install_from_archive,
    remove_target_files,
    rollback_target,
)
from .notify import send_notification
from .scheduler import disable_timer, enable_timer, timer_status
from .self_update import fetch_latest_self_release, is_managed_install, run_self_update
from .upstream import download_file, fetch_latest_releases, is_newer, verify_sha512


def _resolve_targets(choice: str, paths: Paths, installed_only: bool = False) -> List[TargetSpec]:
    if choice in TARGETS:
        return [TARGETS[choice]]
    all_targets = [TARGETS["app"], TARGETS["ide"], TARGETS["cli"]]
    if installed_only:
        installed = [t for t in all_targets if get_installed_version(paths, t) is not None]
        return installed if installed else all_targets
    return all_targets


def _integrate_desktop(
    paths: Paths,
    target: TargetSpec,
    cfg: Dict[str, object],
    pin: bool = False,
) -> None:
    install_cli_symlink(paths, target)
    if not target.has_desktop_entry:
        return
    install_icons(paths, target)
    extra_map = cfg.get("extra_flags")
    extra_flags: Sequence[str] = ()
    if isinstance(extra_map, dict) and isinstance(extra_map.get(target.key), list):
        extra_flags = [str(f) for f in extra_map[target.key]]
    wayland_hint = bool(cfg.get("wayland_ozone_hint", True))
    install_desktop_entry(paths, target, wayland_ozone_hint=wayland_hint, extra_flags=extra_flags)
    refresh_desktop_caches(paths, target)
    if pin or bool(cfg.get("pin_gnome_dash", False)):
        pin_to_gnome_dash(target)


def _post_install_cli_setup(paths: Paths, target: TargetSpec) -> None:
    """Run upstream `agy install --dir <bin_dir>` softly and ensure managed symlink stays intact."""
    if target.key != "cli":
        return
    symlink = paths.cli_symlink(target)
    if not symlink.exists():
        return
    try:
        subprocess.run(
            [str(symlink), "install", "--dir", str(paths.bin_dir)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass
    # Keep ~/.local/bin/agy pointing at our atomically managed install dir
    install_cli_symlink(paths, target)


def _perform_install_or_update(
    paths: Paths,
    targets: Sequence[TargetSpec],
    cfg: Dict[str, object],
    *,
    force: bool = False,
    from_file: Optional[Path] = None,
    pin: bool = False,
    keep_rollback: bool = True,
    quiet: bool = False,
) -> Dict[str, Dict[str, Optional[str]]]:
    results: Dict[str, Dict[str, Optional[str]]] = {}

    if from_file is not None:
        if len(targets) != 1:
            raise InstallError("--from-file requires selecting a single target ('app', 'ide', or 'cli').")
        target = targets[0]
        cur = get_installed_version(paths, target)
        with acquire_lock(paths):
            new_ver = install_from_archive(from_file, paths, target, keep_rollback=keep_rollback)
            _integrate_desktop(paths, target, cfg, pin=pin)
            _post_install_cli_setup(paths, target)
        results[target.key] = {"before": cur, "after": new_ver, "status": "installed"}
        if not quiet:
            print(f"[OK] {target.display_name} installed from {from_file} (version {new_ver or 'unknown'}).")
        return results

    arch = detect_arch()
    releases = fetch_latest_releases(arch)

    with acquire_lock(paths):
        for target in targets:
            rel = releases.get(target.key)
            if rel is None:
                results[target.key] = {"before": None, "after": None, "status": "unavailable"}
                if not quiet:
                    print(f"[WARN] No upstream release found for {target.display_name} ({arch}).")
                continue

            cur = get_installed_version(paths, target)
            if not force and cur is not None and not is_newer(rel.version, cur):
                results[target.key] = {"before": cur, "after": cur, "status": "up-to-date"}
                if not quiet:
                    print(f"[OK] {target.display_name} is already up to date ({cur}).")
                continue

            if not quiet:
                action = "Installing" if cur is None else f"Updating ({cur} -> {rel.version})"
                print(f"==> {action} {target.display_name} [{arch}]...")

            paths.cache_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=str(paths.cache_dir)) as tmp_dl:
                archive = Path(tmp_dl) / f"{target.install_dirname}-{rel.version}.tar.gz"
                download_file(rel.url, archive, show_progress=not quiet)
                if rel.sha512:
                    if not quiet:
                        print("  Verifying SHA-512 checksum...")
                    verify_sha512(archive, rel.sha512)
                new_ver = install_from_archive(
                    archive,
                    paths,
                    target,
                    keep_rollback=keep_rollback,
                    expected_version=rel.version,
                )
                _integrate_desktop(paths, target, cfg, pin=pin)
                _post_install_cli_setup(paths, target)

            status = "installed" if cur is None else "updated"
            results[target.key] = {"before": cur, "after": new_ver or rel.version, "status": status}
            if not quiet:
                note = " (relaunch to apply)" if is_target_running(paths, target) else ""
                print(f"[OK] {target.display_name} {status}: {new_ver or rel.version}{note}")

    return results


def cmd_install(args: argparse.Namespace, paths: Paths) -> int:
    cfg = load_config(paths)
    if args.no_wayland_hint:
        cfg["wayland_ozone_hint"] = False
        save_config(paths, cfg)
    targets = _resolve_targets(args.target, paths, installed_only=False)
    from_file = Path(args.from_file).expanduser() if args.from_file else None
    _perform_install_or_update(
        paths,
        targets,
        cfg,
        force=args.force,
        from_file=from_file,
        pin=args.pin,
        keep_rollback=not args.no_rollback and bool(cfg.get("keep_rollback", True)),
    )
    return 0


def cmd_update(args: argparse.Namespace, paths: Paths) -> int:
    cfg = load_config(paths)
    if not args.no_self_update and bool(cfg.get("auto_self_update", True)):
        try:
            self_res = run_self_update(paths, quiet=False)
            if self_res["status"] == "updated":
                print(
                    f"[OK] antigravity-updater self-updated: "
                    f"{self_res['before']} -> {self_res['after']}"
                )
            elif self_res["status"] == "unmanaged":
                print(
                    f"[INFO] New antigravity-updater release available: "
                    f"v{self_res['after']} ({self_res['url']})"
                )
        except Exception as exc:
            print(f"[WARN] Skipped updater self-check: {exc}", file=sys.stderr)

    targets = _resolve_targets(args.target, paths, installed_only=(args.target == "all"))
    _perform_install_or_update(
        paths,
        targets,
        cfg,
        force=args.force,
        pin=args.pin,
        keep_rollback=not args.no_rollback and bool(cfg.get("keep_rollback", True)),
    )
    return 0


def cmd_self_update(args: argparse.Namespace, paths: Paths) -> int:
    rel = fetch_latest_self_release()
    if args.check:
        latest = rel.version if rel else None
        payload = {
            "installed": __version__,
            "latest": latest,
            "update_available": is_newer(latest, __version__),
            "managed_install": is_managed_install(paths),
            "url": rel.html_url if rel else None,
        }
        if args.json:
            print(json.dumps(payload, indent=2))
            return 0
        lat_s = latest or "no releases published yet"
        tag = " [UPDATE AVAILABLE]" if payload["update_available"] else ""
        print(f"antigravity-updater  installed={__version__:14s} latest={lat_s}{tag}")
        return 0

    res = run_self_update(paths, force=args.force, release=rel)
    status = res["status"]
    if status == "no-release":
        print(f"[OK] No GitHub Releases published yet (current: v{__version__}).")
    elif status == "up-to-date":
        print(f"[OK] antigravity-updater is already up to date (v{__version__}).")
    elif status == "unmanaged":
        print(
            f"[INFO] antigravity-updater v{res['after']} is available ({res['url']}), "
            f"but this copy is not a managed install in {paths.data_dir / 'src'}. "
            "Update via git pull / pipx upgrade."
        )
    elif status == "updated":
        print(f"[OK] antigravity-updater updated: v{res['before']} -> v{res['after']}")
    return 0


def cmd_check(args: argparse.Namespace, paths: Paths) -> int:
    cfg = load_config(paths)
    arch = detect_arch()
    try:
        releases = fetch_latest_releases(arch)
    except RuntimeError as exc:
        if args.notify or args.auto:
            # Stay quiet when offline during background timer runs
            return 0
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    targets = _resolve_targets(
        args.target,
        paths,
        installed_only=(args.notify or args.auto),
    )

    report: List[Dict[str, object]] = []
    outdated_for_notify: List[str] = []
    auto_updated: List[str] = []

    for target in targets:
        cur = get_installed_version(paths, target)
        rel = releases.get(target.key)
        latest = rel.version if rel else None
        needs_update = cur is not None and is_newer(latest, cur)
        running = is_target_running(paths, target)

        entry = {
            "target": target.key,
            "display_name": target.display_name,
            "installed": cur,
            "latest": latest,
            "update_available": needs_update,
            "running": running,
            "url": rel.url if rel else None,
        }
        report.append(entry)

        if needs_update and latest:
            if args.auto and not running:
                try:
                    _perform_install_or_update(
                        paths,
                        [target],
                        cfg,
                        keep_rollback=bool(cfg.get("keep_rollback", True)),
                        quiet=True,
                    )
                    auto_updated.append(f"{target.display_name} {latest}")
                except Exception:
                    outdated_for_notify.append(f"{target.key.upper()} {cur} -> {latest}")
            elif args.notify or args.auto:
                outdated_for_notify.append(f"{target.key.upper()} {cur} -> {latest}")

    # Also check for a newer GitHub release of antigravity-updater itself
    self_rel = None
    if not args.no_self_check:
        try:
            self_rel = fetch_latest_self_release()
        except RuntimeError:
            self_rel = None

    if self_rel and is_newer(self_rel.version, __version__):
        if args.auto and bool(cfg.get("auto_self_update", True)) and is_managed_install(paths):
            try:
                res = run_self_update(paths, quiet=True, release=self_rel)
                if res["status"] == "updated":
                    auto_updated.append(f"antigravity-updater {res['after']}")
            except Exception:
                outdated_for_notify.append(f"updater {__version__} -> {self_rel.version}")
        elif args.notify or args.auto:
            outdated_for_notify.append(f"updater {__version__} -> {self_rel.version}")

    if auto_updated:
        send_notification(
            "Antigravity updated automatically",
            "Updated: " + ", ".join(auto_updated),
        )
    if outdated_for_notify:
        send_notification(
            "Antigravity update available",
            " | ".join(outdated_for_notify) + " — run 'antigravity-updater update'",
        )

    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    if not args.notify and not args.auto:
        for item in report:
            cur_s = item["installed"] or "not installed"
            lat_s = item["latest"] or "unknown"
            tag = " [UPDATE AVAILABLE]" if item["update_available"] else ""
            print(f"{item['display_name']:20s} installed={cur_s:14s} latest={lat_s}{tag}")
        if self_rel and is_newer(self_rel.version, __version__):
            print(
                f"{'antigravity-updater':20s} installed={__version__:14s} "
                f"latest={self_rel.version} [UPDATE AVAILABLE]"
            )

    return 0


def cmd_status(args: argparse.Namespace, paths: Paths) -> int:
    summaries = [
        get_install_summary(paths, t)
        for t in (TARGETS["app"], TARGETS["ide"], TARGETS["cli"])
    ]
    sched = timer_status(paths)
    payload = {
        "updater_version": __version__,
        "arch": detect_arch(),
        "targets": summaries,
        "timer": sched,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    print(f"antigravity-updater v{__version__} ({payload['arch']})")
    print("-" * 60)
    for s in summaries:
        state = f"v{s['version']}" if s["installed"] else "not installed"
        run_tag = " [running]" if s["running"] else ""
        rb_tag = f" (rollback: v{s['rollback_version']})" if s["rollback_available"] else ""
        print(f"  {s['display_name']:20s} {state}{run_tag}{rb_tag}")
        if s["installed"]:
            print(f"    dir:     {s['install_dir']}")
            if s.get("has_desktop_entry", True):
                print(f"    desktop: {'OK' if s['desktop_present'] else 'missing'} ({s['desktop_file']})")
            print(f"    cli:     {'OK' if s['cli_present'] else 'missing'} ({s['cli_symlink']})")
    print("-" * 60)
    print(f"  Timer: {'active' if sched['active'] else 'inactive'} ({sched['backend']})")
    return 0


def cmd_rollback(args: argparse.Namespace, paths: Paths) -> int:
    cfg = load_config(paths)
    target = TARGETS[args.target]
    with acquire_lock(paths):
        restored = rollback_target(paths, target)
        _integrate_desktop(paths, target, cfg)
    print(f"[OK] Rolled back {target.display_name} to version {restored or 'unknown'}.")
    return 0


def cmd_timer(args: argparse.Namespace, paths: Paths) -> int:
    cfg = load_config(paths)
    if args.timer_action == "enable":
        info = enable_timer(paths, interval=args.interval, mode=args.mode, backend=args.backend)
        cfg["timer_interval"] = args.interval
        cfg["timer_mode"] = args.mode
        save_config(paths, cfg)
        print(
            f"[OK] Enabled {info['backend']} timer (interval={info['interval']}, mode={info['mode']})."
        )
        return 0
    if args.timer_action == "disable":
        disable_timer(paths)
        print("[OK] Disabled scheduled Antigravity update checks.")
        return 0
    st = timer_status(paths)
    print(f"Backend: {st['backend']}")
    print(f"Active:  {st['active']}")
    print(st["details"])
    return 0


def cmd_doctor(_args: argparse.Namespace, paths: Paths) -> int:
    checks = run_diagnostics(paths)
    has_fail = False
    for c in checks:
        if c.status == "FAIL":
            has_fail = True
        print(f"[{c.status:4s}] {c.name:24s} {c.detail}")
    return 1 if has_fail else 0


def cmd_uninstall(args: argparse.Namespace, paths: Paths) -> int:
    targets = _resolve_targets(args.target, paths, installed_only=False)
    with acquire_lock(paths):
        for target in targets:
            removed = remove_target_files(paths, target)
            remove_desktop_integration(paths, target)
            if removed:
                print(f"[OK] Removed {target.display_name} (user data in ~/.config preserved).")
            else:
                print(f"[--] {target.display_name} was not installed.")
    if args.target == "all":
        disable_timer(paths)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="antigravity-updater",
        description="Cross-distro Linux installer, atomic updater, and desktop integrator for Google Antigravity.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # install
    p_inst = sub.add_parser("install", help="Freshly install Antigravity App, IDE, and/or CLI (agy)")
    p_inst.add_argument("target", nargs="?", default="app", choices=("app", "ide", "cli", "all"))
    p_inst.add_argument("--from-file", help="Install offline from a local .tar.gz archive")
    p_inst.add_argument("--pin", action="store_true", help="Pin to GNOME Dash favorites (GNOME only)")
    p_inst.add_argument("--no-wayland-hint", action="store_true", help="Do not add --ozone-platform-hint=auto to IDE")
    p_inst.add_argument("--no-rollback", action="store_true", help="Do not keep a .prev rollback copy")
    p_inst.add_argument("--force", action="store_true", help="Reinstall even if already on latest")
    p_inst.set_defaults(func=cmd_install)

    # update
    p_upd = sub.add_parser("update", help="Atomically update installed Antigravity App, IDE, and/or CLI")
    p_upd.add_argument("target", nargs="?", default="all", choices=("app", "ide", "cli", "all"))
    p_upd.add_argument("--force", action="store_true", help="Re-download and reinstall even if up to date")
    p_upd.add_argument("--pin", action="store_true", help="Pin to GNOME Dash favorites (GNOME only)")
    p_upd.add_argument("--no-rollback", action="store_true", help="Do not keep a .prev rollback copy")
    p_upd.add_argument("--no-self-update", action="store_true", help="Skip checking GitHub Releases for updater self-update")
    p_upd.set_defaults(func=cmd_update)

    # self-update
    p_self = sub.add_parser("self-update", help="Update antigravity-updater itself from GitHub Releases")
    p_self.add_argument("--check", action="store_true", help="Only check for a newer GitHub Release")
    p_self.add_argument("--json", action="store_true", help="Output JSON (with --check)")
    p_self.add_argument("--force", action="store_true", help="Reinstall even if already on latest release")
    p_self.set_defaults(func=cmd_self_update)

    # check
    p_chk = sub.add_parser("check", help="Check installed vs latest official versions")
    p_chk.add_argument("target", nargs="?", default="all", choices=("app", "ide", "cli", "all"))
    p_chk.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    p_chk.add_argument("--notify", action="store_true", help="Send desktop notification if outdated")
    p_chk.add_argument(
        "--auto",
        action="store_true",
        help="Silently auto-update if app is not running (otherwise send a notification)",
    )
    p_chk.add_argument("--no-self-check", action="store_true", help="Skip checking GitHub Releases for updater updates")
    p_chk.set_defaults(func=cmd_check)

    # status
    p_st = sub.add_parser("status", help="Show installed versions, paths, and timer status")
    p_st.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    p_st.set_defaults(func=cmd_status)

    # rollback
    p_rb = sub.add_parser("rollback", help="Roll back to the previous installed version")
    p_rb.add_argument("target", choices=("app", "ide", "cli"))
    p_rb.set_defaults(func=cmd_rollback)

    # timer
    p_tmr = sub.add_parser("timer", help="Manage background update timer (systemd user / cron)")
    p_tmr.add_argument("timer_action", choices=("enable", "disable", "status"))
    p_tmr.add_argument(
        "--interval",
        default="daily",
        help="Check interval: hourly, 6h, 12h, daily (default), weekly, or systemd OnCalendar expression",
    )
    p_tmr.add_argument(
        "--mode",
        default="notify",
        choices=("notify", "auto"),
        help="notify (default): desktop alert only; auto: silently update when app is not running",
    )
    p_tmr.add_argument("--backend", choices=("systemd", "cron"), help="Force scheduler backend")
    p_tmr.set_defaults(func=cmd_timer)

    # doctor
    p_doc = sub.add_parser("doctor", help="Diagnose Linux desktop, PATH, sandbox, and timer setup")
    p_doc.set_defaults(func=cmd_doctor)

    # uninstall
    p_rm = sub.add_parser("uninstall", help="Remove Antigravity binaries and desktop entries")
    p_rm.add_argument("target", choices=("app", "ide", "cli", "all"))
    p_rm.set_defaults(func=cmd_uninstall)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    paths = Paths.from_env()
    try:
        return int(args.func(args, paths))
    except (InstallError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
