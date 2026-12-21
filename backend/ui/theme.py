"""Theme, palette, SVG/ICO icon caching, personalisation, and Windows taskbar progress helpers."""
from __future__ import annotations

import os
import re
import struct
import sys
from pathlib import Path
from typing import Optional

from PyQt6 import QtCore
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QTimer, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPalette, QPixmap
from PyQt6.QtWidgets import QApplication, QComboBox

from backend.ui._compat import (
    _root_dir,
    bridge_call,
    get_image_path,
    get_runtime_root_dir,
    load_launcher_config,
    save_launcher_config,
)


def _safe_widget_delay(parent_obj, ms: int, fn):
    """Schedule a one-shot callback owned by `parent_obj` so Qt cancels it if the widget is deleted."""
    try:
        t = QTimer(parent_obj)
    except RuntimeError:
        return None
    t.setSingleShot(True)

    def _run():
        try:
            t.deleteLater()
        except RuntimeError:
            pass
        try:
            fn()
        except RuntimeError:
            pass

    t.timeout.connect(_run)
    t.start(ms)
    return t



def _save_qimage_as_ico(img: QImage, ico_path: Path) -> Optional[Path]:
    """Encode an unsmoothed multi-size .ico (via Pillow NEAREST) or 64x64 Qt FastTransformation .ico."""
    try:
        ico_path.parent.mkdir(parents=True, exist_ok=True)
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        raw_png_bytes = bytes(ba)
        try:
            import io as _io
            from PIL import Image as _PilImage

            pil_src = _PilImage.open(_io.BytesIO(raw_png_bytes)).convert("RGBA")
            w0, h0 = pil_src.size
            resample = _PilImage.Resampling.NEAREST
            if w0 > 128 or h0 > 128:
                resample = _PilImage.Resampling.BICUBIC
            frames = []
            for sz in (256, 128, 64, 48, 32, 24, 16):
                mode_sz = _PilImage.Resampling.NEAREST if sz >= max(w0, h0) or max(w0, h0) <= 64 else resample
                frames.append(pil_src.resize((sz, sz), mode_sz))
            frames[0].save(str(ico_path), format="ICO", append_images=frames[1:])
            if ico_path.exists() and ico_path.stat().st_size > 0:
                return ico_path
        except Exception:
            pass

        scaled = img.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
        ba2 = QByteArray()
        buf2 = QBuffer(ba2)
        buf2.open(QIODevice.OpenModeFlag.WriteOnly)
        scaled.save(buf2, "PNG")
        png_bytes = bytes(ba2)
        w = scaled.width() if scaled.width() < 256 else 0
        h = scaled.height() if scaled.height() < 256 else 0
        header = struct.pack("<HHH", 0, 1, 1)
        entry = struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(png_bytes), 22)
        ico_path.write_bytes(header + entry + png_bytes)
        return ico_path
    except Exception:
        return None



def _get_cache_root() -> Path:
    """Return persistent launcher .cache directory anchored to ROOT_DIR (safe regardless of CWD)."""
    return get_runtime_root_dir() / ".cache"



def _persist_ico_path(src_ico: Path, safe_stem: str = "FastMCL") -> Path:
    """
    If `src_ico` sits inside PyInstaller's temporary sys._MEIPASS (_MEI...) folder or system temp,
    copy it into persistent `.cache/icons/` so Windows shortcuts never break after exit.
    """
    try:
        resolved = Path(src_ico).resolve()
        meipass = getattr(sys, "_MEIPASS", None)
        is_temp = False
        if meipass:
            try:
                resolved.relative_to(Path(meipass).resolve())
                is_temp = True
            except ValueError:
                pass
        if not is_temp:
            import tempfile as _tf
            try:
                resolved.relative_to(Path(_tf.gettempdir()).resolve())
                is_temp = True
            except ValueError:
                pass
        if is_temp and resolved.is_file():
            clean_stem = re.sub(r'[<>:"/\\|?*]', '_', safe_stem) or "FastMCL"
            dest = _get_cache_root() / "icons" / f"{clean_stem}.ico"
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = resolved.read_bytes()
            if not dest.is_file() or dest.read_bytes() != data:
                dest.write_bytes(data)
            return dest
        return resolved
    except Exception:
        return src_ico



def get_fastmcl_ico_path() -> Optional[Path]:
    """Return a persistent FastMCL-icon.ico file path if present (never returning transient _MEI temp paths)."""
    candidates = [
        _root_dir / "images" / "icon" / "FastMCL-icon.ico",
    ]
    try:
        resolved = Path(get_image_path("icon/FastMCL-icon.ico"))
        candidates.append(resolved)
    except Exception:
        pass
    for cand in candidates:
        if cand.exists() and cand.stat().st_size > 0:
            return _persist_ico_path(cand, "FastMCL")
    return None



def _resolve_widget_dpr(widget=None) -> float:
    """Resolve effective device pixel ratio for crisp icon rendering."""
    dpr = 1.0
    if widget is not None and hasattr(widget, "devicePixelRatioF"):
        try:
            dpr = max(dpr, float(widget.devicePixelRatioF() or 1.0))
        except Exception:
            pass
    app = QApplication.instance()
    if app is not None and hasattr(app, "devicePixelRatio"):
        try:
            dpr = max(dpr, float(app.devicePixelRatio() or 1.0))
        except Exception:
            pass
    return dpr



def _render_svg_pixmap(
    svg_path: str,
    width: int,
    height: int,
    widget=None,
    scale: Optional[float] = None,
) -> QPixmap:
    """Render an SVG vector file sharply into a DPR-aware QPixmap preserving aspect ratio."""
    path_str = str(svg_path or "")
    if not path_str or not os.path.exists(path_str) or width <= 0 or height <= 0:
        return QPixmap()

    dpr = _resolve_widget_dpr(widget)
    effective_scale = float(scale) if scale is not None else dpr
    px_w = max(1, int(width * effective_scale + 0.5))
    px_h = max(1, int(height * effective_scale + 0.5))

    try:
        from PyQt6.QtSvg import QSvgRenderer

        renderer = QSvgRenderer(path_str)
        if renderer.isValid():
            default_sz = renderer.defaultSize()
            if default_sz.isValid() and default_sz.width() > 0 and default_sz.height() > 0:
                src_w, src_h = float(default_sz.width()), float(default_sz.height())
            else:
                vb = renderer.viewBoxF()
                src_w = float(vb.width()) if vb.width() > 0 else float(width)
                src_h = float(vb.height()) if vb.height() > 0 else float(height)
            ratio = min(px_w / src_w, px_h / src_h)
            draw_w = src_w * ratio
            draw_h = src_h * ratio
            target_rect = QtCore.QRectF(
                (px_w - draw_w) / 2.0,
                (px_h - draw_h) / 2.0,
                draw_w,
                draw_h,
            )

            pix = QPixmap(px_w, px_h)
            pix.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            renderer.render(painter, target_rect)
            painter.end()
            pix.setDevicePixelRatio(effective_scale)
            return pix
    except Exception:
        pass

    fallback = QPixmap(path_str)
    if not fallback.isNull():
        upscaling = px_w > fallback.width() or px_h > fallback.height() or max(fallback.width(), fallback.height()) <= 64
        tx_mode = Qt.TransformationMode.FastTransformation if upscaling else Qt.TransformationMode.SmoothTransformation
        scaled = fallback.scaled(
            px_w,
            px_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            tx_mode,
        )
        scaled.setDevicePixelRatio(effective_scale)
        return scaled
    return QPixmap()



def _load_svg_icon(
    svg_path: str,
    sizes=(16, 20, 24, 32, 48, 64, 128, 256),
    fallback_path: Optional[str] = None,
) -> QIcon:
    """Build a multi-resolution QIcon rendered cleanly from an SVG with optional fallback file."""
    icon = QIcon()
    path_str = str(svg_path or "")
    if path_str and os.path.exists(path_str) and os.path.getsize(path_str) > 0:
        for sz in sizes:
            pix = _render_svg_pixmap(path_str, sz, sz, scale=1.0)
            if not pix.isNull():
                icon.addPixmap(pix)
        if icon.isNull():
            icon.addFile(path_str)

    if icon.isNull() and fallback_path:
        fb_str = str(fallback_path)
        if os.path.exists(fb_str):
            icon.addFile(fb_str)
    return icon



def _get_themed_svg_path(light_rel: str, dark_rel: str, is_dark: Optional[bool] = None) -> str:
    """Resolve light or dark SVG asset path with automatic fallback if one variant is absent."""
    dark_mode = get_effective_is_dark() if is_dark is None else bool(is_dark)
    ordered = (dark_rel, light_rel) if dark_mode else (light_rel, dark_rel)
    first_candidate = ""
    for rel in ordered:
        cand = get_image_path(rel)
        if not first_candidate:
            first_candidate = cand
        if os.path.exists(cand) and os.path.getsize(cand) > 0:
            return cand
    return first_candidate



def get_fastmcl_icon() -> QIcon:
    """Return the official FastMCL QIcon trying FastMCL-icon.png first (no smoothing), with .ico fallback."""
    icon = QIcon()
    png_candidates = [
        _root_dir / "images" / "icon" / "FastMCL-icon.png",
    ]
    try:
        png_candidates.append(Path(get_image_path("icon/FastMCL-icon.png")))
    except Exception:
        pass
    for png_path in png_candidates:
        if png_path.exists() and png_path.stat().st_size > 0:
            raw = QPixmap(str(png_path))
            if not raw.isNull():
                for sz in (16, 20, 24, 30, 32, 36, 40, 48, 54, 60, 64, 68, 72, 80, 96, 128, 256):
                    icon.addPixmap(raw.scaled(sz, sz, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation))
                break

    if icon.isNull():
        ico_path = get_fastmcl_ico_path()
        if ico_path and ico_path.exists():
            icon = QIcon(str(ico_path))

    if icon.isNull():
        fallback_ico = ensure_default_minecraft_ico()
        if fallback_ico and fallback_ico.exists():
            icon = QIcon(str(fallback_ico))
    return icon



def ensure_default_minecraft_ico() -> Optional[Path]:
    """Return official FastMCL-icon.ico if present, or generate and return fallback grass block .ico in .cache/icons/."""
    official_ico = get_fastmcl_ico_path()
    if official_ico and official_ico.exists():
        return official_ico

    ico_path = _get_cache_root() / "icons" / "fastmcl_grass.ico"
    if ico_path.exists() and ico_path.stat().st_size > 100:
        return ico_path

    # Draw a 16x16 pixel-art Minecraft grass block and scale to 64x64
    img = QImage(16, 16, QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    p = QPainter(img)

    # Dirt base
    p.fillRect(1, 1, 14, 14, QColor("#866043"))
    # Dirt texture speckles
    for dx, dy, col in [
        (2, 6, "#6b4c35"), (5, 8, "#9c7252"), (9, 7, "#6b4c35"), (12, 6, "#593e2b"),
        (3, 10, "#9c7252"), (7, 11, "#6b4c35"), (11, 10, "#9c7252"), (4, 13, "#593e2b"),
        (8, 13, "#9c7252"), (13, 12, "#6b4c35"), (2, 12, "#6b4c35"), (10, 13, "#593e2b"),
    ]:
        p.fillRect(dx, dy, 1, 1, QColor(col))

    # Grass top and overhanging blades
    p.fillRect(1, 1, 14, 3, QColor("#5b8731"))
    for gx, gy, gh, col in [
        (1, 4, 2, "#5b8731"), (2, 4, 1, "#6da13b"), (4, 4, 2, "#5b8731"), (5, 4, 3, "#4c7228"),
        (7, 4, 1, "#6da13b"), (8, 4, 2, "#5b8731"), (10, 4, 3, "#5b8731"), (11, 4, 1, "#4c7228"),
        (13, 4, 2, "#6da13b"), (14, 4, 1, "#5b8731"),
        (2, 1, 1, "#6da13b"), (6, 2, 1, "#6da13b"), (11, 1, 1, "#6da13b"), (9, 2, 1, "#4c7228"),
    ]:
        p.fillRect(gx, gy, 1, gh, QColor(col))

    # Crisp dark border
    p.setPen(QColor("#2c1e14"))
    p.drawRect(0, 0, 15, 15)
    p.end()

    return _save_qimage_as_ico(img, ico_path)



def image_to_ico(source_path: str, ico_name: str) -> Optional[Path]:
    """Convert a PNG/JPG/SVG/ICO image file into a persistent Windows .ico file in .cache/icons/."""
    src = Path(source_path)
    if not src.exists():
        return ensure_default_minecraft_ico()
    safe_stem = re.sub(r'[<>:"/\\|?*]', '_', ico_name)
    if src.suffix.lower() == ".ico":
        return _persist_ico_path(src, safe_stem)
    if src.suffix.lower() == ".svg":
        img = _render_svg_pixmap(str(src), 64, 64, scale=1.0).toImage()
    else:
        img = QImage(str(src))
    if img.isNull():
        if "fastmcl" in src.name.lower():
            official_ico = get_fastmcl_ico_path()
            if official_ico and official_ico.exists():
                return _persist_ico_path(official_ico, "FastMCL")
        return ensure_default_minecraft_ico()
    out_ico = _get_cache_root() / "icons" / f"{safe_stem}.ico"
    return _save_qimage_as_ico(img, out_ico) or ensure_default_minecraft_ico()



DEFAULT_PERSONALISATION = {
    "theme": "system",  # "system", "light", "dark"
    "show_3d_skin": True,
    "show_change_skin_btn": True,
    "show_java_profile": True,
    "show_xbox_profile": True,
    "show_locator_bar": True,
}



def load_personalisation_options(config: Optional[dict] = None) -> dict:
    """Load personalisation & theme settings with legacy player_data_options compatibility."""
    cfg = config if isinstance(config, dict) else load_launcher_config()
    merged = dict(DEFAULT_PERSONALISATION)
    legacy = cfg.get("player_data_options")
    if isinstance(legacy, dict):
        merged.update({k: legacy[k] for k in legacy if k in DEFAULT_PERSONALISATION})
    pers = cfg.get("personalisation")
    if isinstance(pers, dict):
        merged.update({k: pers[k] for k in pers if k in DEFAULT_PERSONALISATION})
    theme = str(merged.get("theme", "system")).lower()
    if theme not in ("system", "light", "dark"):
        merged["theme"] = "system"
    else:
        merged["theme"] = theme
    return merged



def save_personalisation_options(options: dict, config: Optional[dict] = None):
    """Persist personalisation & theme settings while syncing legacy player_data_options keys."""
    cfg = config if isinstance(config, dict) else load_launcher_config()
    clean = dict(DEFAULT_PERSONALISATION)
    for k in DEFAULT_PERSONALISATION:
        if k in options:
            clean[k] = options[k]
    cfg["personalisation"] = clean
    cfg["player_data_options"] = {
        k: bool(clean.get(k, True))
        for k in (
            "show_3d_skin",
            "show_change_skin_btn",
            "show_java_profile",
            "show_xbox_profile",
            "show_locator_bar",
        )
    }
    save_launcher_config(cfg)



def detect_os_dark_mode() -> bool:
    """Detect whether the host OS currently uses Dark Mode."""
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return int(val) == 0
        except Exception:
            pass
    elif sys.platform == "darwin":
        try:
            import subprocess
            res = subprocess.run(
                ["defaults", "read", "-g", "AppleInterfaceStyle"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if res.returncode == 0 and "dark" in res.stdout.lower():
                return True
            if res.returncode != 0:
                return False
        except Exception:
            pass

    app = QApplication.instance()
    if app is not None:
        try:
            hints = app.styleHints()
            if hasattr(hints, "colorScheme") and hasattr(Qt, "ColorScheme"):
                return hints.colorScheme() == Qt.ColorScheme.Dark
        except Exception:
            pass
    return False



def _call_load_personalisation(config: Optional[dict] = None) -> dict:
    return bridge_call("load_personalisation_options", load_personalisation_options, config)


def _call_get_effective_is_dark(mode: Optional[str] = None) -> bool:
    return bridge_call("get_effective_is_dark", get_effective_is_dark, mode)


def get_effective_is_dark(mode: Optional[str] = None) -> bool:
    """Resolve effective dark/light state from explicit mode or saved personalisation."""
    theme = (mode or _call_load_personalisation().get("theme", "system")).lower()
    if theme == "dark":
        return True
    if theme == "light":
        return False
    return detect_os_dark_mode()



def _build_dark_palette() -> QPalette:
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#1e1e1e"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#eaeaea"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#252526"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#2d2d30"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#252526"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#eaeaea"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#eaeaea"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#2d2d30"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#eaeaea"))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Link, QColor("#4da6ff"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#0078d7"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    if hasattr(QPalette.ColorRole, "PlaceholderText"):
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#8a8a8a"))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor("#777777"))
    return pal



def _build_light_palette() -> QPalette:
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#f0f0f0"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#111111"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#f7f7f7"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#ffffdc"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#111111"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#111111"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#e6e6e6"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#111111"))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Link, QColor("#0066cc"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#0078d7"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    if hasattr(QPalette.ColorRole, "PlaceholderText"):
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#777777"))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor("#888888"))
    return pal



def get_theme_window_bg_hex(is_dark: Optional[bool] = None) -> str:
    """Return concrete window background color hex so embedded WebEngine views match cleanly."""
    dark = _call_get_effective_is_dark() if is_dark is None else bool(is_dark)
    if dark:
        return "#1e1e1e"
    app = QApplication.instance()
    if app is not None:
        try:
            col = app.palette().color(QPalette.ColorRole.Window)
            if col.isValid() and (col.red() + col.green() + col.blue()) > 380:
                return col.name()
        except Exception:
            pass
    return "#ececec" if sys.platform == "darwin" else "#f0f0f0"



def _theme_tokens(is_dark: Optional[bool] = None) -> dict:
    """Centralized semantic UI colors that adapt cleanly to both Light and Dark themes."""
    dark = _call_get_effective_is_dark() if is_dark is None else bool(is_dark)
    if dark:
        return {
            "is_dark": True,
            "window": "#1b1d21",
            "card": "#23262d",
            "card_alt": "#2a2e37",
            "card_active": "#1e2e46",
            "border": "#363b45",
            "border_active": "#3b82f6",
            "text": "#eef2f6",
            "muted": "#9ca3af",
            "accent": "#3b82f6",
            "accent_hover": "#2563eb",
            "accent_fg": "#ffffff",
            "play_bg": "#16a34a",
            "play_hover": "#15803d",
            "success": "#34d399",
            "success_bg": "rgba(16, 185, 129, 0.14)",
            "link_fg": "#60a5fa",
            "link_bg": "rgba(59, 130, 246, 0.15)",
            "warn_fg": "#fbbf24",
            "warn_bg": "rgba(245, 158, 11, 0.14)",
            "danger": "#f87171",
            "chip_bg": "#2e333d",
        }
    return {
        "is_dark": False,
        "window": "#f3f5f8",
        "card": "#ffffff",
        "card_alt": "#f8fafc",
        "card_active": "#eff6ff",
        "border": "#d6dde6",
        "border_active": "#2563eb",
        "text": "#0f172a",
        "muted": "#64748b",
        "accent": "#2563eb",
        "accent_hover": "#1d4ed8",
        "accent_fg": "#ffffff",
        "play_bg": "#16a34a",
        "play_hover": "#15803d",
        "success": "#059669",
        "success_bg": "#ecfdf5",
        "link_fg": "#2563eb",
        "link_bg": "#eff6ff",
        "warn_fg": "#b45309",
        "warn_bg": "#fffbeb",
        "danger": "#dc2626",
        "chip_bg": "#e2e8f0",
    }



def _populate_version_mode_combo(combo: QComboBox):
    """Populate standard version storage mode selector cleanly across dialogs & tabs."""
    combo.clear()
    combo.addItem("Shared across profiles (save disk space)", "shared")
    combo.addItem("Separate per profile (multiple versions — Modrinth/CurseForge style)", "isolated_multi")
    combo.addItem("One version per profile (clean single-version pack)", "isolated_single")



def apply_launcher_theme(mode: Optional[str] = None) -> bool:
    """Apply Light, Dark, or System-matched Qt style and palette globally; returns is_dark."""
    pref = (mode or _call_load_personalisation().get("theme", "system")).lower()
    is_dark = _call_get_effective_is_dark(pref)
    app = QApplication.instance()
    if app is None:
        return is_dark

    if is_dark:
        app.setStyle("Fusion")
        app.setPalette(_build_dark_palette())
        app.setStyleSheet(
            "QToolTip { color: #eaeaea; background-color: #252526; border: 1px solid #454545; } "
            "QGroupBox { border: 1px solid #3c3c3c; border-radius: 4px; margin-top: 8px; padding-top: 6px; } "
            "QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; }"
        )
    else:
        if sys.platform == "win32":
            app.setStyle("windowsvista")
            app.setPalette(app.style().standardPalette())
        elif sys.platform == "darwin" and pref == "light" and detect_os_dark_mode():
            # Force light controls via Fusion even when macOS system appearance is dark
            app.setStyle("Fusion")
            app.setPalette(_build_light_palette())
        else:
            if sys.platform == "darwin":
                app.setStyle("macintosh")
            else:
                app.setStyle("Fusion")
            app.setPalette(app.style().standardPalette())
        app.setStyleSheet("")

    try:
        hints = app.styleHints()
        if hasattr(hints, "setColorScheme") and hasattr(Qt, "ColorScheme"):
            if pref == "system" and hasattr(hints, "unsetColorScheme"):
                hints.unsetColorScheme()
            else:
                hints.setColorScheme(Qt.ColorScheme.Dark if is_dark else Qt.ColorScheme.Light)
    except Exception:
        pass

    return is_dark



def set_taskbar_progress_state(widget, state: str):
    """Set the native Windows taskbar progress state ('none', 'normal', 'error') for a window."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes
        flags = {"none": 0x0, "normal": 0x2, "error": 0x4}[state]
        ole32 = ctypes.windll.ole32
        ole32.CoInitialize(None)

        class GUID(ctypes.Structure):
            _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]

        def mk(a, b, c, *d):
            return GUID(a, b, c, (ctypes.c_ubyte * 8)(*d))

        clsid = mk(0x56FDF344, 0xFD6D, 0x11D0, 0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90)
        iid = mk(0xEA1AFB91, 0x9E28, 0x4B86, 0x90, 0xE9, 0x9E, 0x9E, 0x5A, 0xEF, 0xAF)
        ptr = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(ptr))
        if hr != 0 or not ptr.value:
            return
        vtbl = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        hwnd = wintypes.HWND(int(widget.winId()))
        HrInit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtbl[3])
        SetValue = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.HWND, ctypes.c_ulonglong, ctypes.c_ulonglong)(vtbl[9])
        SetState = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.HWND, ctypes.c_int)(vtbl[10])
        Release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
        HrInit(ptr)
        if state == "error":
            SetValue(ptr, hwnd, 100, 100)
        SetState(ptr, hwnd, flags)
        Release(ptr)
    except Exception:
        pass

