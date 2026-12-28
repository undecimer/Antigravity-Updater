"""Cross-DE XDG desktop integration (GNOME, KDE Plasma, XFCE, Hyprland, Sway, Cinnamon, COSMIC)."""

from __future__ import annotations

import ast
import os
import shlex
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .config import Paths, TargetSpec
from .inspector import AsarError, read_asar_file

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def detect_desktop_environment(env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    e = env if env is not None else os.environ
    current_desktop = e.get("XDG_CURRENT_DESKTOP") or e.get("DESKTOP_SESSION") or "unknown"
    session_type = e.get("XDG_SESSION_TYPE") or (
        "wayland" if e.get("WAYLAND_DISPLAY") else ("x11" if e.get("DISPLAY") else "headless")
    )
    return {
        "desktop": current_desktop,
        "session_type": session_type.lower(),
    }


def _png_dimensions(data: bytes) -> Optional[tuple[int, int]]:
    if len(data) < 24 or data[:8] != PNG_SIGNATURE:
        return None
    w, h = struct.unpack(">II", data[16:24])
    return (w, h)


def _resize_png_512(src: Path, dst: Path) -> bool:
    """Resize a 1024x1024 PNG to 512x512 using whatever standard Linux helper is present."""
    # 1. Try GdkPixbuf via PyGObject (pre-installed on Fedora/Ubuntu/GNOME)
    try:
        import gi  # type: ignore

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf  # type: ignore

        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(src), 512, 512, True)
        pb.savev(str(dst), "png", [], [])
        return dst.is_file()
    except Exception:
        pass

    # 2. Try Pillow if installed
    try:
        from PIL import Image  # type: ignore

        with Image.open(src) as img:
            img.resize((512, 512), Image.Resampling.LANCZOS).save(dst, format="PNG")
        return dst.is_file()
    except Exception:
        pass

    # 3. Try ImageMagick (`magick` or `convert`) or `ffmpeg`
    for cmd in (
        ["magick", str(src), "-resize", "512x512", str(dst)],
        ["convert", str(src), "-resize", "512x512", str(dst)],
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", "scale=512:512", str(dst)],
    ):
        if shutil.which(cmd[0]):
            res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if res.returncode == 0 and dst.is_file():
                return True

    return False


def install_icons(paths: Paths, target: TargetSpec) -> List[Path]:
    """Extract and install official icons into XDG hicolor icon theme directories."""
    if not target.has_desktop_entry:
        return []
    inst_dir = paths.install_dir(target)
    written: List[Path] = []
    icon_512_dir = paths.icons_dir / "512x512" / "apps"
    icon_512_2x_dir = paths.icons_dir / "512x512@2" / "apps"
    icon_512_dir.mkdir(parents=True, exist_ok=True)

    if target.key == "app":
        asar = inst_dir / "resources" / "app.asar"
        try:
            data = read_asar_file(asar, "icon.png")
            if data[:8] == PNG_SIGNATURE:
                out_512 = icon_512_dir / f"{target.icon_name}.png"
                out_512.write_bytes(data)
                written.append(out_512)
        except AsarError:
            pass
    elif target.key == "ide":
        src = inst_dir / "resources" / "app" / "resources" / "linux" / "code.png"
        if src.is_file():
            raw = src.read_bytes()
            dims = _png_dimensions(raw)
            out_512 = icon_512_dir / f"{target.icon_name}.png"
            if dims and dims[0] >= 1024:
                icon_512_2x_dir.mkdir(parents=True, exist_ok=True)
                out_2x = icon_512_2x_dir / f"{target.icon_name}.png"
                shutil.copy2(src, out_2x)
                written.append(out_2x)
                if not _resize_png_512(src, out_512):
                    shutil.copy2(src, out_512)
                written.append(out_512)
            else:
                shutil.copy2(src, out_512)
                written.append(out_512)

    return written


def render_desktop_entry(
    paths: Paths,
    target: TargetSpec,
    wayland_ozone_hint: bool = True,
    extra_flags: Sequence[str] = (),
) -> str:
    """Render a FreeDesktop-compliant .desktop file for `target`."""
    inst_dir = paths.install_dir(target)
    binary = target.resolve_binary(inst_dir)
    wm_class = target.resolve_wm_class(inst_dir)
    exec_parts: List[str] = [shlex.quote(str(binary))]
    if target.supports_wayland_hint and wayland_ozone_hint:
        exec_parts.append("--ozone-platform-hint=auto")
    for flag in extra_flags:
        if flag.strip():
            exec_parts.append(flag.strip())

    placeholder = "%F" if target.key == "ide" else "%U"
    exec_cmd = " ".join(exec_parts + [placeholder])

    lines = [
        "[Desktop Entry]",
        "Version=1.0",
        "Type=Application",
        f"Name={target.display_name}",
        f"GenericName={target.generic_name}",
        f"Comment={target.comment}",
        f"Exec={exec_cmd}",
        f"Icon={target.icon_name}",
        "Terminal=false",
        "Categories=Development;IDE;",
        f"Keywords={';'.join(target.keywords)};",
        "StartupNotify=true",
        f"StartupWMClass={wm_class}",
        f"MimeType={';'.join(target.mime_types)};",
    ]

    if target.key == "ide":
        new_win_cmd = " ".join(exec_parts + ["--new-window", "%F"])
        lines.extend(
            [
                "Actions=new-empty-window;",
                "",
                "[Desktop Action new-empty-window]",
                "Name=New Empty Window",
                f"Exec={new_win_cmd}",
                f"Icon={target.icon_name}",
            ]
        )

    return "\n".join(lines) + "\n"


def install_cli_symlink(paths: Paths, target: TargetSpec) -> Path:
    """Create or refresh the ~/.local/bin/<cli_name> symlink."""
    paths.bin_dir.mkdir(parents=True, exist_ok=True)
    target_bin = target.resolve_cli(paths.install_dir(target))
    link = paths.cli_symlink(target)
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(target_bin)
    return link


def install_desktop_entry(
    paths: Paths,
    target: TargetSpec,
    wayland_ozone_hint: bool = True,
    extra_flags: Sequence[str] = (),
) -> Optional[Path]:
    """Write and register the XDG .desktop entry for `target`."""
    if not target.has_desktop_entry:
        return None
    paths.applications_dir.mkdir(parents=True, exist_ok=True)
    content = render_desktop_entry(
        paths,
        target,
        wayland_ozone_hint=wayland_ozone_hint,
        extra_flags=extra_flags,
    )
    desktop_path = paths.desktop_file(target)
    desktop_path.write_text(content, encoding="utf-8")
    desktop_path.chmod(0o644)
    return desktop_path


def refresh_desktop_caches(paths: Paths, target: Optional[TargetSpec] = None) -> None:
    """Refresh desktop, icon, MIME, and KDE/GTK caches using whichever tools exist."""
    commands: List[List[str]] = []

    if shutil.which("update-desktop-database"):
        commands.append(["update-desktop-database", str(paths.applications_dir)])
    if shutil.which("gtk-update-icon-cache") and paths.icons_dir.is_dir():
        commands.append(["gtk-update-icon-cache", "-f", "-t", str(paths.icons_dir)])
    if shutil.which("kbuildsycoca6"):
        commands.append(["kbuildsycoca6", "--noincremental"])
    elif shutil.which("kbuildsycoca5"):
        commands.append(["kbuildsycoca5", "--noincremental"])
    if target is not None and target.has_desktop_entry and shutil.which("xdg-mime"):
        commands.append(
            [
                "xdg-mime",
                "default",
                target.desktop_filename,
                f"x-scheme-handler/{target.url_scheme}",
            ]
        )

    for cmd in commands:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def pin_to_gnome_dash(target: TargetSpec) -> bool:
    """Optionally pin `target.desktop_filename` to GNOME Shell favorite-apps (GNOME only)."""
    if not target.has_desktop_entry:
        return False
    de = detect_desktop_environment()["desktop"].lower()
    if "gnome" not in de or not shutil.which("gsettings"):
        return False
    try:
        cur = subprocess.check_output(
            ["gsettings", "get", "org.gnome.shell", "favorite-apps"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        apps = ast.literal_eval(cur) if cur.startswith("[") else []
        if not isinstance(apps, list):
            return False
        if target.desktop_filename not in apps:
            apps.append(target.desktop_filename)
            formatted = "[" + ", ".join(f"'{a}'" for a in apps) + "]"
            subprocess.check_call(
                ["gsettings", "set", "org.gnome.shell", "favorite-apps", formatted],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        return True
    except Exception:
        return False


def remove_desktop_integration(paths: Paths, target: TargetSpec) -> None:
    """Remove desktop entry and hicolor icons for `target` and refresh caches."""
    if not target.has_desktop_entry:
        return
    desktop_path = paths.desktop_file(target)
    if desktop_path.exists():
        desktop_path.unlink()

    for subdir in ("512x512", "512x512@2", "256x256", "scalable"):
        for ext in ("png", "svg"):
            icon = paths.icons_dir / subdir / "apps" / f"{target.icon_name}.{ext}"
            if icon.exists():
                icon.unlink()

    refresh_desktop_caches(paths)
