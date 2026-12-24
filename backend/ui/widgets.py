"""Reusable Qt6 widgets, WebEngine skin helpers, smooth scrolling, locator bar, and log viewers."""
from __future__ import annotations

import json
import os
from typing import Optional

from backend.ui._qt import Qt, QtCore, QtGui, QtWidgets, import_qt_webengine
QEvent, QObject, QRect, QTime, QTimer = (
    QtCore.QEvent, QtCore.QObject, QtCore.QRect, QtCore.QTime, QtCore.QTimer,
)
QColor, QCursor, QFont, QImage, QMouseEvent, QPainter, QPixmap, QTextCursor = (
    QtGui.QColor, QtGui.QCursor, QtGui.QFont, QtGui.QImage, QtGui.QMouseEvent,
    QtGui.QPainter, QtGui.QPixmap, QtGui.QTextCursor,
)
(
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
) = (
    QtWidgets.QAbstractItemView,
    QtWidgets.QApplication,
    QtWidgets.QCheckBox,
    QtWidgets.QGroupBox,
    QtWidgets.QHBoxLayout,
    QtWidgets.QLabel,
    QtWidgets.QMainWindow,
    QtWidgets.QPushButton,
    QtWidgets.QTextEdit,
    QtWidgets.QTreeWidget,
    QtWidgets.QTreeWidgetItem,
    QtWidgets.QVBoxLayout,
    QtWidgets.QWidget,
)
from backend.ui._compat import get_image_path
from backend.ui.theme import _safe_widget_delay, get_theme_window_bg_hex


_CUSTOM_WEB_PAGE_CLS = None


def _get_custom_web_page_cls():
    """Create CustomWebPage lazily so importing widgets does not eagerly pull Chromium/QtWebEngine."""
    global _CUSTOM_WEB_PAGE_CLS
    if _CUSTOM_WEB_PAGE_CLS is not None:
        return _CUSTOM_WEB_PAGE_CLS
    _web_core, _ = import_qt_webengine()
    QWebEnginePage = _web_core.QWebEnginePage

    class CustomWebPage(QWebEnginePage):
        def javaScriptConsoleMessage(self, level, message, lineNumber, sourceID):
            if "THREE.WebGLProgram" in message or "warning X4713" in message or "Sample Bias" in message:
                return
            super().javaScriptConsoleMessage(level, message, lineNumber, sourceID)

    _CUSTOM_WEB_PAGE_CLS = CustomWebPage
    return _CUSTOM_WEB_PAGE_CLS


def __getattr__(name: str):
    if name == "CustomWebPage":
        return _get_custom_web_page_cls()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _append_plain_log_line(text_edit: QTextEdit, line: str):
    """Append a raw log line safely without Qt HTML tag interpretation."""
    if text_edit is None:
        return
    cursor = text_edit.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    text_edit.setTextCursor(cursor)
    text_edit.insertPlainText(f"{line}\n")



def _configure_skin_webview(web_view, bg_hex: Optional[str] = None):
    """Configure QWebEngineView with file:// texture access, WebGL, bounded RAM cache, and theme background."""
    _web_core, _ = import_qt_webengine()
    QWebEngineProfile, QWebEngineSettings = _web_core.QWebEngineProfile, _web_core.QWebEngineSettings

    profile = web_view.page().profile() if web_view.page() else QWebEngineProfile.defaultProfile()
    try:
        profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
        profile.setHttpCacheMaximumSize(8 * 1024 * 1024)
    except Exception:
        pass
    page = _get_custom_web_page_cls()(profile, web_view)
    web_view.setPage(page)
    try:
        settings = web_view.settings()
        for attr_name in (
            "LocalContentCanAccessFileUrls",
            "LocalContentCanAccessRemoteUrls",
            "WebGLEnabled",
            "Accelerated2dCanvasEnabled",
            "JavascriptEnabled",
        ):
            attr = getattr(QWebEngineSettings.WebAttribute, attr_name, None)
            if attr is not None:
                settings.setAttribute(attr, True)
    except Exception:
        pass
    resolved_bg = bg_hex or get_theme_window_bg_hex()
    try:
        page.setBackgroundColor(QColor(resolved_bg))
    except Exception:
        pass
    return page, resolved_bg



class _SmoothScrollFilter(QObject):
    """Smooth pixel-level wheel scrolling filter for list/tree viewports and QScrollAreas."""

    def __init__(self, target_scroll_area):
        super().__init__(target_scroll_area)
        self._area = target_scroll_area
        self._anim = None
        self._target_val = None

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                return False
            bar = self._area.verticalScrollBar()
            if bar is None or bar.isHidden() or bar.maximum() <= bar.minimum():
                return False
            pix_dy = event.pixelDelta().y()
            ang_dy = event.angleDelta().y()
            if pix_dy != 0:
                if self._anim is not None:
                    self._anim.stop()
                bar.setValue(max(bar.minimum(), min(bar.maximum(), bar.value() - pix_dy)))
                self._target_val = bar.value()
                event.accept()
                return True
            if ang_dy != 0:
                if self._anim is None:
                    self._anim = QtCore.QPropertyAnimation(bar, b"value", self)
                    self._anim.setDuration(130)
                    self._anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
                running = self._anim.state() == QtCore.QAbstractAnimation.State.Running
                cur = self._target_val if (running and self._target_val is not None) else bar.value()
                step_px = -int(round((ang_dy / 120.0) * 64.0))
                if step_px == 0:
                    step_px = -1 if ang_dy > 0 else 1
                new_target = max(bar.minimum(), min(bar.maximum(), cur + step_px))
                self._target_val = new_target
                self._anim.stop()
                self._anim.setStartValue(bar.value())
                self._anim.setEndValue(new_target)
                self._anim.start()
                event.accept()
                return True
        return False



def _enable_smooth_scroll(widget):
    """Enable smooth per-pixel and animated wheel scrolling on list/tree/scroll-area widgets."""
    if widget is None:
        return
    if isinstance(widget, QAbstractItemView):
        widget.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        widget.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    if hasattr(widget, "verticalScrollBar") and widget.verticalScrollBar() is not None:
        widget.verticalScrollBar().setSingleStep(18)
    vp = widget.viewport() if hasattr(widget, "viewport") else widget
    if vp is not None and not getattr(widget, "_smooth_scroll_filter", None):
        flt = _SmoothScrollFilter(widget)
        widget._smooth_scroll_filter = flt
        vp.installEventFilter(flt)



def _format_discovered_profile_label(entry: dict, include_source: bool = True) -> str:
    """Format a detected launcher/custom profile entry consistently across Setup and Import dialogs."""
    parts = []
    ldr = entry.get("loader") or "none"
    if ldr and ldr != "none":
        parts.append(str(ldr).replace("_", " ").title())
    if entry.get("mc_version"):
        parts.append(f"MC {entry['mc_version']}")
    if entry.get("mods_count"):
        parts.append(f"{entry['mods_count']} mods")
    if entry.get("worlds_count"):
        parts.append(f"{entry['worlds_count']} worlds")
    if entry.get("versions_count"):
        parts.append(f"{entry['versions_count']} versions")
    summary = " • ".join(parts) if parts else (
        f"Uses {entry['last_version_id']}" if entry.get("last_version_id") else "Minecraft data detected"
    )
    if include_source:
        src_app = entry.get("source_app") or "Official Minecraft Launcher"
        return f"[{src_app}] {entry['name']}  —  {summary}\n   {entry['path']}"
    return f"{entry['name']}  —  {summary}\n   {entry['path']}"



class GroupedInstallationsTree(QTreeWidget):
    """Collapsible, smooth-scrolling tree grouping discovered installations by launcher."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setColumnCount(1)
        self.setIndentation(20)
        self.setRootIsDecorated(True)
        self.setItemsExpandable(True)
        self.setExpandsOnDoubleClick(True)
        self.setAnimated(True)
        self.setUniformRowHeights(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        _enable_smooth_scroll(self)
        self._child_items: list[QTreeWidgetItem] = []
        self._group_items: dict[str, QTreeWidgetItem] = {}
        self._seen_paths: set[str] = set()

    def clear(self):
        super().clear()
        self._child_items = []
        self._group_items = {}
        self._seen_paths = set()

    def count(self) -> int:
        return len(self._child_items)

    def item(self, index: int) -> Optional[QTreeWidgetItem]:
        if 0 <= index < len(self._child_items):
            return self._child_items[index]
        return None

    def _get_or_create_group(self, source_app: str) -> QTreeWidgetItem:
        grp_key = str(source_app or "Minecraft Launcher").strip() or "Minecraft Launcher"
        grp = self._group_items.get(grp_key)
        if grp is None:
            grp = QTreeWidgetItem([grp_key])
            grp.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsAutoTristate
            )
            f = grp.font(0)
            f.setBold(True)
            grp.setFont(0, f)
            grp.setCheckState(0, Qt.CheckState.Unchecked)
            self.addTopLevelItem(grp)
            grp.setExpanded(True)
            self._group_items[grp_key] = grp
        return grp

    def _refresh_group_headers(self):
        for grp_key, grp in self._group_items.items():
            cnt = grp.childCount()
            suffix = "profile" if cnt == 1 else "profiles"
            grp.setText(0, f"{grp_key} ({cnt} {suffix})")

    def set_entries(self, entries: list[dict], check_default: bool = True):
        self.blockSignals(True)
        try:
            self.clear()
            self.add_entries(entries, check_new=check_default)
        finally:
            self.blockSignals(False)

    def add_entries(self, entries: list[dict], check_new: bool = True) -> int:
        added = 0
        self.blockSignals(True)
        try:
            state = Qt.CheckState.Checked if check_new else Qt.CheckState.Unchecked
            for entry in (entries or []):
                ep = str(entry.get("path") or "").strip()
                if not ep or ep in self._seen_paths:
                    continue
                self._seen_paths.add(ep)
                src_app = str(entry.get("source_app") or "Official Minecraft Launcher").strip()
                grp = self._get_or_create_group(src_app)
                child = QTreeWidgetItem([_format_discovered_profile_label(entry, include_source=False)])
                child.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                child.setData(0, Qt.ItemDataRole.UserRole, dict(entry))
                child.setCheckState(0, state)
                grp.addChild(child)
                self._child_items.append(child)
                added += 1
            self._refresh_group_headers()
        finally:
            self.blockSignals(False)
        return added

    def get_checked_entries(self) -> list[dict]:
        checked: list[dict] = []
        for it in self._child_items:
            if it.checkState(0) == Qt.CheckState.Checked:
                data = it.data(0, Qt.ItemDataRole.UserRole)
                if isinstance(data, dict):
                    checked.append(dict(data))
        return checked

    def set_all_checked(self, checked: bool):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.blockSignals(True)
        try:
            for it in self._child_items:
                it.setCheckState(0, state)
        finally:
            self.blockSignals(False)



def _populate_official_subprofiles_picker(box_widget: QGroupBox, tree_widget: GroupedInstallationsTree, info: dict) -> bool:
    """Show and populate a collapsible sub-profile tree when a .minecraft or multi-instance root is scanned."""
    tree_widget.clear()
    profiles = info.get("official_profiles") or []
    show = bool(info.get("has_multiple_official_dirs") and profiles)
    box_widget.setVisible(show)
    if not show:
        return False
    tree_widget.set_entries(profiles, check_default=True)
    return True



def _build_grouped_picker_controls(summary_text: str, tree_widget: GroupedInstallationsTree, rescan_fn=None):
    """Build shared header bar with Select All, Expand All, Collapse All, and optional Rescan controls."""
    hdr = QHBoxLayout()
    summary_lbl = QLabel(summary_text)
    summary_lbl.setWordWrap(True)
    hdr.addWidget(summary_lbl, stretch=1)

    expand_btn = QPushButton("Expand All")
    expand_btn.setToolTip("Expand all launcher groups")
    expand_btn.clicked.connect(tree_widget.expandAll)
    collapse_btn = QPushButton("Collapse All")
    collapse_btn.setToolTip("Collapse all launcher groups")
    collapse_btn.clicked.connect(tree_widget.collapseAll)

    select_all_cb = QCheckBox("Select All")
    select_all_cb.toggled.connect(tree_widget.set_all_checked)

    hdr.addWidget(expand_btn)
    hdr.addWidget(collapse_btn)
    hdr.addWidget(select_all_cb)
    rescan_btn = None
    if rescan_fn is not None:
        rescan_btn = QPushButton("Rescan")
        rescan_btn.clicked.connect(rescan_fn)
        hdr.addWidget(rescan_btn)
    return hdr, summary_lbl, select_all_cb, expand_btn, collapse_btn, rescan_btn


class LocatorBarWidget(QWidget):
    """
    Interactive Minecraft Locator Bar widget using all vanilla sprites and .mcmeta definitions:
    - locator_bar_background.png (12x5 nine-slice with 5px left/right border caps)
    - locator_bar_arrow_up.png & locator_bar_arrow_down.png (animated 7x5 frames)
    - locator_bar_dot/default_0.png : Square (0-179 blocks)
    - locator_bar_dot/default_1.png : Circle (179-230 blocks)
    - locator_bar_dot/default_2.png : Small square (230-281 blocks)
    - locator_bar_dot/default_3.png : Small circle (>281 blocks)
    - locator_bar_dot/bowtie.png    : Bowtie (<64 blocks when Bowtie style is used, or pinned)
    """
    ICON_MODES = [
        ("auto", "Auto (Distance from Cursor)"),
        ("default_0", "Square (0-179 blocks)"),
        ("default_1", "Circle (179-230 blocks)"),
        ("default_2", "Small square (230-281 blocks)"),
        ("default_3", "Small circle (>281 blocks)"),
        ("bowtie", "Bowtie (Bowtie Style)"),
    ]

    def __init__(self, color_hex, parent=None, status_callback=None):
        super().__init__(parent)
        self.setFixedHeight(54)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_callback = status_callback
        self.bg_scale = 3
        self.dot_x = -1
        self.mouse_y = 0
        self.pitch_dir = "none"  # "none", "up", "down"
        self.distance_blocks = 0
        self.distance_pct = 0
        self.scroll_distance_offset = 0
        self.mode_index = 0
        self.color = QColor(color_hex)
        self._paused = False

        self.track_timer = QTimer(self)
        self.track_timer.timeout.connect(self._track_mouse)
        self.track_timer.start(16)

        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self.update)
        self.anim_timer.start(50)

        import os
        import json
        bg_path = get_image_path("locator_bar/locator_bar_background.png")
        arrow_up_path = get_image_path("locator_bar/locator_bar_arrow_up.png")
        arrow_down_path = get_image_path("locator_bar/locator_bar_arrow_down.png")

        self.bg_pixmap = QPixmap(bg_path)

        self.bg_left = 5
        self.bg_right = 5
        if os.path.exists(bg_path + ".mcmeta"):
            try:
                with open(bg_path + ".mcmeta", "r") as f:
                    meta = json.load(f)
                    border = meta.get("gui", {}).get("scaling", {}).get("border", {})
                    self.bg_left = border.get("left", 5)
                    self.bg_right = border.get("right", 5)
            except Exception:
                pass

        def load_arrow_meta(path):
            frames = [{"index": 0, "time": 10}, {"index": 1, "time": 4}]
            frame_height = 5
            if os.path.exists(path + ".mcmeta"):
                try:
                    with open(path + ".mcmeta", "r") as f:
                        meta = json.load(f)
                        anim = meta.get("animation", {})
                        if "frames" in anim:
                            frames = anim["frames"]
                        if "height" in anim:
                            frame_height = anim["height"]
                except Exception:
                    pass
            # time is in ticks, 1 tick = 50ms
            total_duration = sum([f.get("time", 1) * 50 for f in frames])
            return frames, frame_height, total_duration

        self.arrow_up_meta = load_arrow_meta(arrow_up_path)
        self.arrow_down_meta = load_arrow_meta(arrow_down_path)

        # Helper to load and tint images using exact Minecraft multiplicative tinting
        def load_tinted_pixmap(path, is_arrow=False):
            raw_img = QImage(path)
            if raw_img.isNull():
                return QPixmap()

            if not is_arrow:
                raw_img = raw_img.convertToFormat(QImage.Format.Format_ARGB32)
                for y in range(raw_img.height()):
                    for x in range(raw_img.width()):
                        pixel = raw_img.pixelColor(x, y)
                        if pixel.alpha() > 0:
                            tinted = QColor(
                                (pixel.red() * self.color.red()) // 255,
                                (pixel.green() * self.color.green()) // 255,
                                (pixel.blue() * self.color.blue()) // 255,
                                pixel.alpha()
                            )
                            raw_img.setPixelColor(x, y, tinted)
            scale_factor = self.bg_scale
            return QPixmap.fromImage(raw_img).scaled(
                raw_img.width() * scale_factor,
                raw_img.height() * scale_factor,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation
            )

        # Load all 5 waypoint dot sprites from locator_bar/locator_bar_dot/
        self.dot_pixmaps = {}
        for sprite_name in ("default_0", "default_1", "default_2", "default_3", "bowtie"):
            sprite_path = get_image_path(f"locator_bar/locator_bar_dot/{sprite_name}.png")
            self.dot_pixmaps[sprite_name] = load_tinted_pixmap(sprite_path)

        self.dot_pixmap = self.dot_pixmaps.get("default_0", QPixmap())
        self.arrow_up_pixmap = load_tinted_pixmap(arrow_up_path, is_arrow=True)
        self.arrow_down_pixmap = load_tinted_pixmap(arrow_down_path, is_arrow=True)
        self._last_status_str = ""
        self._update_tooltip_and_status()

    def _get_sprite_for_distance(self, dist_blocks: int) -> tuple[str, str]:
        """
        Return (sprite_key, description) based on Minecraft's Locator Bar distance thresholds:
        - Square       (default_0): 0-179 blocks
        - Circle       (default_1): 179-230 blocks
        - Small square (default_2): 230-281 blocks
        - Small circle (default_3): >281 blocks
        """
        mode_key, _ = self.ICON_MODES[self.mode_index]
        if mode_key == "default_0":
            return "default_0", "Square (0-179 blocks)"
        elif mode_key == "default_1":
            return "default_1", "Circle (179-230 blocks)"
        elif mode_key == "default_2":
            return "default_2", "Small square (230-281 blocks)"
        elif mode_key == "default_3":
            return "default_3", "Small circle (>281 blocks)"
        elif mode_key == "bowtie":
            if dist_blocks < 64:
                return "bowtie", f"Bowtie ({dist_blocks}m, <64 blocks)"
            elif dist_blocks < 179:
                return "default_0", f"Square ({dist_blocks}m, 64-179 blocks)"
            elif dist_blocks < 230:
                return "default_1", f"Circle ({dist_blocks}m, 179-230 blocks)"
            elif dist_blocks <= 281:
                return "default_2", f"Small square ({dist_blocks}m, 230-281 blocks)"
            else:
                return "default_3", f"Small circle ({dist_blocks}m, >281 blocks)"

        # Auto distance mode (percentage of distance to the top/bottom edge of the window)
        pct_str = f"{self.distance_pct}%"
        if dist_blocks < 179:
            return "default_0", f"Square ({dist_blocks} blocks, {pct_str} | 0-179)"
        elif dist_blocks < 230:
            return "default_1", f"Circle ({dist_blocks} blocks, {pct_str} | 179-230)"
        elif dist_blocks <= 281:
            return "default_2", f"Small square ({dist_blocks} blocks, {pct_str} | 230-281)"
        else:
            return "default_3", f"Small circle ({dist_blocks} blocks, {pct_str} | >281)"

    def _update_tooltip_and_status(self):
        _, desc = self._get_sprite_for_distance(self.distance_blocks)
        mode_key, mode_label = self.ICON_MODES[self.mode_index]
        if mode_key == "auto":
            status_str = f"Waypoint: {desc}"
        else:
            status_str = f"Waypoint: {desc} [Pinned - Click bar to cycle]"
        if status_str != self._last_status_str:
            self._last_status_str = status_str
            self.setToolTip(
                f"{status_str}\n"
                "• Move mouse away from bar or scroll wheel to change distance:\n"
                "  Square (0-179) | Circle (179-230) | Small square (230-281) | Small circle (>281)\n"
                "• Click the Locator Bar to cycle / pin icon styles (including Bowtie)"
            )
            if self.status_callback:
                try:
                    self.status_callback(status_str)
                except Exception:
                    pass

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            self.mode_index = (self.mode_index + 1) % len(self.ICON_MODES)
            self._update_tooltip_and_status()
            self.update()
        elif event.button() == Qt.MouseButton.RightButton:
            self.mode_index = 0
            self.scroll_distance_offset = 0
            self._update_tooltip_and_status()
            self.update()
        super().mousePressEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta != 0:
            step = 25 if delta > 0 else -25
            self.scroll_distance_offset = max(0, min(350, self.scroll_distance_offset + step))
            self._track_mouse(force_update=True)
            event.accept()
            return
        super().wheelEvent(event)

    def _center_waypoint(self, update_status: bool = True):
        """Center the waypoint dot on the Locator Bar when tracking stops or pauses."""
        self.dot_x = self.width() // 2 if self.width() > 0 else -1
        self.mouse_y = self.height() // 2
        self.pitch_dir = "none"
        self.distance_blocks = self.scroll_distance_offset
        self.distance_pct = min(100, int(round((self.distance_blocks / 332) * 100)))
        if update_status:
            self._update_tooltip_and_status()
        self.update()

    def set_paused(self, paused: bool):
        paused = bool(paused)
        self._paused = paused
        rt = getattr(self, "_resume_timer", None)
        if rt is not None:
            try:
                rt.stop()
            except RuntimeError:
                pass
        if paused:
            if getattr(self, "track_timer", None):
                self.track_timer.stop()
            if getattr(self, "anim_timer", None):
                self.anim_timer.stop()
            self._center_waypoint(update_status=True)
        else:
            def _ensure_started():
                try:
                    if not getattr(self, "_paused", False) and self.isVisible():
                        if getattr(self, "track_timer", None) and not self.track_timer.isActive():
                            self.track_timer.start(16)
                        if getattr(self, "anim_timer", None) and not self.anim_timer.isActive():
                            self.anim_timer.start(50)
                        self._track_mouse(force_update=False)
                except RuntimeError:
                    pass
            try:
                vis = self.isVisible()
            except RuntimeError:
                return
            if vis:
                _ensure_started()
            else:
                self._resume_timer = _safe_widget_delay(self, 80, _ensure_started)

    def pause(self):
        self.set_paused(True)

    def resume(self):
        self.set_paused(False)

    def showEvent(self, event):
        super().showEvent(event)
        if not getattr(self, "_paused", False):
            if getattr(self, "track_timer", None) and not self.track_timer.isActive():
                self.track_timer.start(16)
            if getattr(self, "anim_timer", None) and not self.anim_timer.isActive():
                self.anim_timer.start(50)
            self._track_mouse(force_update=False)

    def hideEvent(self, event):
        if getattr(self, "track_timer", None):
            self.track_timer.stop()
        if getattr(self, "anim_timer", None):
            self.anim_timer.stop()
        self._center_waypoint(update_status=False)
        super().hideEvent(event)

    def resizeEvent(self, event):
        if getattr(self, "_paused", False) or self.dot_x < 0:
            self.dot_x = self.width() // 2
        super().resizeEvent(event)

    def _track_mouse(self, force_update: bool = False):
        if getattr(self, "_paused", False) or not self.isVisible():
            return
        global_pos = QCursor.pos()
        win = self.window()
        in_window = False
        if win and win.isVisible() and win.isActiveWindow():
            widget = QApplication.widgetAt(global_pos)
            if widget and widget.window() == win:
                in_window = True
            elif win.frameGeometry().contains(global_pos):
                in_window = True

        old_state = (self.dot_x, self.pitch_dir, self.distance_blocks, self.distance_pct, self.mode_index)

        bar_h = 5 * self.bg_scale
        bar_top = (self.height() - bar_h) // 2
        bar_bottom = bar_top + bar_h
        bar_center_y = self.height() / 2.0

        # Max distance in Minecraft's WaypointStyle is DEFAULT_FAR_DISTANCE = 332 blocks (100% at window edge)
        max_blocks = 332

        if in_window and win:
            local_pos = self.mapFromGlobal(global_pos)
            self.dot_x = max(0, min(self.width(), local_pos.x()))
            self.mouse_y = local_pos.y()

            win_top_local = self.mapFromGlobal(win.mapToGlobal(QtCore.QPoint(0, 0))).y()
            win_bottom_local = self.mapFromGlobal(win.mapToGlobal(QtCore.QPoint(0, win.height()))).y()

            # Pitch direction: show Up/Down arrows only when cursor is vertically outside the waypoint dot area
            dot_margin = 2 * self.bg_scale
            up_start_y = bar_top - dot_margin
            down_start_y = bar_bottom + dot_margin

            if self.mouse_y < up_start_y:
                self.pitch_dir = "up"
                outside_px = float(up_start_y - self.mouse_y)
                max_up_px = max(1.0, float(up_start_y - win_top_local))
                pct = max(0.0, min(1.0, outside_px / max_up_px))
            elif self.mouse_y > down_start_y:
                self.pitch_dir = "down"
                outside_px = float(self.mouse_y - down_start_y)
                max_down_px = max(1.0, float(win_bottom_local - down_start_y))
                pct = max(0.0, min(1.0, outside_px / max_down_px))
            else:
                self.pitch_dir = "none"
                pct = 0.0

            self.distance_blocks = int(round(pct * max_blocks)) + self.scroll_distance_offset
            self.distance_pct = min(100, int(round((self.distance_blocks / max_blocks) * 100)))
        else:
            # Keep waypoint dot centered on the bar when cursor is outside the launcher window
            self.dot_x = self.width() // 2 if self.width() > 0 else 0
            self.mouse_y = int(bar_center_y)
            self.pitch_dir = "none"
            self.distance_blocks = self.scroll_distance_offset
            self.distance_pct = min(100, int(round((self.distance_blocks / max_blocks) * 100)))

        if force_update or (self.dot_x, self.pitch_dir, self.distance_blocks, self.distance_pct, self.mode_index) != old_state:
            self._update_tooltip_and_status()
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        bg_scale = self.bg_scale
        h = 5 * bg_scale
        y_offset = (self.height() - h) // 2

        if not self.bg_pixmap.isNull():
            scaled_bg = self.bg_pixmap.scaled(
                self.bg_pixmap.width() * bg_scale,
                self.bg_pixmap.height() * bg_scale,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.FastTransformation
            )

            h = scaled_bg.height()
            y_offset = (self.height() - h) // 2

            # Use the full 5-pixel nine-slice border caps defined in locator_bar_background.png.mcmeta
            left_cap_w = self.bg_left * bg_scale
            right_cap_w = self.bg_right * bg_scale

            # Left cap (x = 0..4 in 12x5 sprite, including the green gradient fade)
            painter.drawPixmap(0, y_offset, scaled_bg.copy(0, 0, left_cap_w, h))

            # Center slice (x = 5..6 in 12x5 sprite)
            center_src_x = self.bg_left * bg_scale
            center_src_w = max(1, (self.bg_pixmap.width() - self.bg_left - self.bg_right)) * bg_scale
            center_rect = QRect(left_cap_w, y_offset, max(0, self.width() - left_cap_w - right_cap_w), h)
            center_pixmap = scaled_bg.copy(center_src_x, 0, center_src_w, h)
            painter.drawPixmap(center_rect, center_pixmap)

            # Right cap (x = 7..11 in 12x5 sprite, including the green gradient fade)
            painter.drawPixmap(
                self.width() - right_cap_w,
                y_offset,
                scaled_bg.copy(scaled_bg.width() - right_cap_w, 0, right_cap_w, h)
            )

        sprite_key, _ = self._get_sprite_for_distance(self.distance_blocks)
        active_dot_pixmap = self.dot_pixmaps.get(sprite_key, self.dot_pixmap)

        dot_x = self.dot_x if self.dot_x >= 0 else (self.width() // 2)
        if not active_dot_pixmap.isNull() and self.width() > 0:
            dot_w = active_dot_pixmap.width()
            dot_h = active_dot_pixmap.height()
            # In Minecraft LocatorBar.class, the 9x9 dot is clamped within the 182px bar (182 - 9 = 173 range)
            # and drawn at y = top - 2 (which centers the 9px dot over the 5px bar)
            draw_x = max(0, min(self.width() - dot_w, int(dot_x - dot_w / 2)))
            draw_y = y_offset - 2 * bg_scale
            painter.drawPixmap(draw_x, draw_y, active_dot_pixmap)

            # Draw animated up/down pitch arrow if cursor is above or below the bar
            # In Minecraft LocatorBar.class: arrow is 7x5, drawn at x = dot_x + 1, y = top - 6 (up) or top + 6 (down)
            if self.pitch_dir != "none":
                t = QTime.currentTime().msecsSinceStartOfDay()

                def get_arrow_frame(meta, current_time_ms):
                    frames, frame_height, total_duration = meta
                    mod_t = current_time_ms % total_duration if total_duration > 0 else 0
                    current_t = 0
                    frame_idx = 0
                    for f in frames:
                        f_time = f.get("time", 1) * 50
                        if mod_t < current_t + f_time:
                            frame_idx = f.get("index", 0)
                            break
                        current_t += f_time
                    return frame_idx, frame_height * bg_scale

                arrow_draw_x = draw_x + 1 * bg_scale
                if self.pitch_dir == "up" and hasattr(self, 'arrow_up_pixmap') and not self.arrow_up_pixmap.isNull():
                    frame_idx, arr_h = get_arrow_frame(self.arrow_up_meta, t)
                    arr_w = self.arrow_up_pixmap.width()
                    src_rect = QRect(0, frame_idx * arr_h, arr_w, arr_h)
                    arrow_draw_y = y_offset - 6 * bg_scale
                    painter.drawPixmap(arrow_draw_x, arrow_draw_y, self.arrow_up_pixmap, src_rect.x(), src_rect.y(), src_rect.width(), src_rect.height())
                elif self.pitch_dir == "down" and hasattr(self, 'arrow_down_pixmap') and not self.arrow_down_pixmap.isNull():
                    frame_idx, arr_h = get_arrow_frame(self.arrow_down_meta, t)
                    arr_w = self.arrow_down_pixmap.width()
                    src_rect = QRect(0, frame_idx * arr_h, arr_w, arr_h)
                    arrow_draw_y = y_offset + 6 * bg_scale
                    painter.drawPixmap(arrow_draw_x, arrow_draw_y, self.arrow_down_pixmap, src_rect.x(), src_rect.y(), src_rect.width(), src_rect.height())



class InstanceLogWindow(QMainWindow):
    """Dedicated log window for an individual Minecraft instance."""
    def __init__(self, launcher, inst: dict, parent=None):
        super().__init__(parent)
        self.launcher = launcher
        self.inst = inst

        ver = inst.get("version", "Unknown")
        prof = inst.get("profile", "Default")
        user = inst.get("username", "")
        user_str = f" ({user})" if user else ""

        self.setWindowTitle(f"Minecraft {ver} - Profile: {prof}{user_str} - Game Log")
        self.resize(800, 500)
        if parent:
            self.setWindowIcon(parent.windowIcon())
            self.setStyleSheet(parent.styleSheet())

        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Top bar with info and controls
        top_bar = QHBoxLayout()
        self.status_lbl = QLabel(f"Instance: Minecraft {ver} | Profile: {prof}{user_str}")
        self.status_lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        top_bar.addWidget(self.status_lbl, stretch=1)

        self.auto_scroll_cb = QCheckBox("Auto-scroll")
        self.auto_scroll_cb.setChecked(True)
        top_bar.addWidget(self.auto_scroll_cb)

        self.wrap_cb = QCheckBox("Wrap Lines")
        self.wrap_cb.setChecked(True)
        self.wrap_cb.toggled.connect(self._toggle_wrap)
        top_bar.addWidget(self.wrap_cb)

        copy_btn = QPushButton("Copy All")
        copy_btn.setFixedWidth(80)
        copy_btn.clicked.connect(self._copy_all)
        top_bar.addWidget(copy_btn)

        clear_btn = QPushButton("Clear")
        clear_btn.setFixedWidth(70)
        clear_btn.clicked.connect(self._clear_log)
        top_bar.addWidget(clear_btn)

        layout.addLayout(top_bar)

        # Text area
        self.text_edit = QTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setFont(QFont("Consolas", 10))
        self.text_edit.setStyleSheet("""
            QTextEdit {
                background-color: #1e1e1e;
                color: #dcdcdc;
                border: 1px solid #3c3c3c;
                border-radius: 4px;
            }
        """)
        self.text_edit.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        layout.addWidget(self.text_edit, stretch=1)

        # Bottom status bar
        self.footer_lbl = QLabel("State: Running")
        self.footer_lbl.setStyleSheet("color: #44bb44; font-size: 11px;")
        layout.addWidget(self.footer_lbl)

        # Load existing buffered lines
        for raw_line in inst.get("log_lines", []):
            formatted = self.launcher._format_log_line(raw_line)
            _append_plain_log_line(self.text_edit, formatted)

        self._scroll_to_bottom()

    def _toggle_wrap(self, checked: bool):
        if checked:
            self.text_edit.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        else:
            self.text_edit.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)

    def _copy_all(self):
        text = self.text_edit.toPlainText()
        if text:
            clipboard = QApplication.clipboard()
            if clipboard:
                clipboard.setText(text)

    def _clear_log(self):
        self.text_edit.clear()

    def append_log(self, formatted_line: str):
        _append_plain_log_line(self.text_edit, formatted_line)
        if self.auto_scroll_cb.isChecked():
            self._scroll_to_bottom()

    def _scroll_to_bottom(self):
        scrollbar = self.text_edit.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def update_instance_state(self, is_running: bool, exit_code: Optional[int] = None):
        ver = self.inst.get("version", "Unknown")
        prof = self.inst.get("profile", "Default")
        if is_running:
            self.footer_lbl.setText("State: Running")
            self.footer_lbl.setStyleSheet("color: #44bb44; font-size: 11px;")
        else:
            if exit_code == 0:
                self.footer_lbl.setText("State: Process finished successfully (exit code 0)")
                self.footer_lbl.setStyleSheet("color: #888888; font-size: 11px;")
            else:
                self.footer_lbl.setText(f"State: Process exited with code {exit_code}")
                self.footer_lbl.setStyleSheet("color: #ff5555; font-size: 11px; font-weight: bold;")
            self.setWindowTitle(f"Minecraft {ver} ({prof}) - Process Finished (Code {exit_code})")

    def closeEvent(self, event):
        event.accept()



class LauncherLogWindow(QMainWindow):
    """Detached window mirroring the launcher's main console log."""
    closed_sig = QtCore.pyqtSignal()

    def __init__(self, launcher):
        super().__init__(None)
        self.launcher = launcher
        self.setWindowTitle("FastMCL - Log")
        self.resize(800, 500)
        self.setWindowIcon(launcher.windowIcon())

        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Top bar with controls
        top_bar = QHBoxLayout()
        self.title_lbl = QLabel("Launcher Console Log")
        self.title_lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        top_bar.addWidget(self.title_lbl, stretch=1)

        self.auto_scroll_cb = QCheckBox("Auto-scroll")
        self.auto_scroll_cb.setChecked(True)
        top_bar.addWidget(self.auto_scroll_cb)

        self.wrap_cb = QCheckBox("Wrap Lines")
        self.wrap_cb.setChecked(True)
        self.wrap_cb.toggled.connect(self._toggle_wrap)
        top_bar.addWidget(self.wrap_cb)

        copy_btn = QPushButton("Copy All")
        copy_btn.setFixedWidth(80)
        copy_btn.clicked.connect(self._copy_all)
        top_bar.addWidget(copy_btn)

        clear_btn = QPushButton("Clear")
        clear_btn.setFixedWidth(70)
        clear_btn.clicked.connect(self._clear_log)
        top_bar.addWidget(clear_btn)

        layout.addLayout(top_bar)

        # Text area with dark console styling
        self.text_edit = QTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setFont(QFont("Consolas", 10))
        self.text_edit.setStyleSheet("""
            QTextEdit {
                background-color: #1e1e1e;
                color: #dcdcdc;
                border: 1px solid #3c3c3c;
                border-radius: 4px;
            }
        """)
        self.text_edit.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        layout.addWidget(self.text_edit, stretch=1)

        self.refresh()

    def _toggle_wrap(self, checked: bool):
        if checked:
            self.text_edit.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        else:
            self.text_edit.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)

    def _copy_all(self):
        text = self.text_edit.toPlainText()
        if text:
            clipboard = QApplication.clipboard()
            if clipboard:
                clipboard.setText(text)

    def _clear_log(self):
        self.text_edit.clear()
        if hasattr(self.launcher, 'results_text'):
            self.launcher.results_text.clear()
        if hasattr(self.launcher, '_raw_log_lines'):
            self.launcher._raw_log_lines = []

    def refresh(self):
        self.text_edit.clear()
        lines = getattr(self.launcher, '_raw_log_lines', [])
        if lines:
            for raw_line in lines:
                formatted = self.launcher._format_log_line(raw_line)
                _append_plain_log_line(self.text_edit, formatted)
        elif hasattr(self.launcher, 'results_text') and self.launcher.results_text.toPlainText():
            self.text_edit.setPlainText(self.launcher.results_text.toPlainText())
        self._scroll_to_bottom()

    def append_line(self, formatted: str):
        _append_plain_log_line(self.text_edit, formatted)
        if self.auto_scroll_cb.isChecked():
            self._scroll_to_bottom()

    def _scroll_to_bottom(self):
        sb = self.text_edit.verticalScrollBar()
        sb.setValue(sb.maximum())

    def closeEvent(self, event):
        self.closed_sig.emit()
        event.accept()

