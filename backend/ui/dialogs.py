"""Modal dialogs for shortcuts, directories, first-time setup, profiles, accounts, mod loaders, and mods."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

from backend.ui._qt import Qt, QtCore, QtGui, QtWidgets
QFont, QIcon, QPixmap = QtGui.QFont, QtGui.QIcon, QtGui.QPixmap
QButtonGroup = QtWidgets.QButtonGroup
QCheckBox = QtWidgets.QCheckBox
QComboBox = QtWidgets.QComboBox
QDialog = QtWidgets.QDialog
QFileDialog = QtWidgets.QFileDialog
QFormLayout = QtWidgets.QFormLayout
QFrame = QtWidgets.QFrame
QGridLayout = QtWidgets.QGridLayout
QGroupBox = QtWidgets.QGroupBox
QHBoxLayout = QtWidgets.QHBoxLayout
QInputDialog = QtWidgets.QInputDialog
QLabel = QtWidgets.QLabel
QLineEdit = QtWidgets.QLineEdit
QListWidget = QtWidgets.QListWidget
QListWidgetItem = QtWidgets.QListWidgetItem
QMessageBox = QtWidgets.QMessageBox
QProgressBar = QtWidgets.QProgressBar
QPushButton = QtWidgets.QPushButton
QRadioButton = QtWidgets.QRadioButton
QScrollArea = QtWidgets.QScrollArea
QSpinBox = QtWidgets.QSpinBox
QSplitter = QtWidgets.QSplitter
QStackedWidget = QtWidgets.QStackedWidget
QVBoxLayout = QtWidgets.QVBoxLayout
QWidget = QtWidgets.QWidget

from config import LazyModule

download_mod_loaders = LazyModule("download_mod_loaders")

from backend.ui._compat import (
    _root_dir,
    analyze_import_directory,
    bridge_call,
    build_profile_dirs,
    create_macos_shortcut,
    create_windows_shortcut,
    create_windows_shortcut_detailed,
    discover_external_installations,
    enforce_single_version_for_profile,
    ensure_profile_links,
    get_applications_dir,
    get_available_versions,
    get_desktop_dir,
    get_downloaded_versions,
    get_python_gui_executable,
    get_quick_play_options,
    get_runtime_root_dir,
    get_start_menu_programs_dir,
    import_profile_from_directory,
    load_accounts,
    load_launcher_config,
    mark_first_time_setup_done,
    save_accounts,
    save_launcher_config,
)
from backend.ui.theme import (
    _get_cache_root,
    _get_themed_svg_path,
    _load_svg_icon,
    _populate_version_mode_combo,
    _render_svg_pixmap,
    _resolve_widget_dpr,
    _theme_tokens,
    ensure_default_minecraft_ico,
    get_effective_is_dark,
    get_image_path,
    get_fastmcl_ico_path,
    get_fastmcl_icon,
    image_to_ico,
    load_personalisation_options as _theme_load_personalisation_options,
)
from backend.ui.widgets import (
    GroupedInstallationsTree,
    _build_grouped_picker_controls,
    _enable_smooth_scroll,
    _populate_official_subprofiles_picker,
)
from backend.ui.workers import (
    _ModLoaderBuildsWorker,
    _ModLoaderInstallWorker,
    _ModLoaderMCWorker,
    build_downloaded_version_combo_items,
)


class CreateShortcutDialog(QDialog):
    """Dialog to create a Desktop shortcut or pin to Start Menu for a version, world/Quick Play, or profile."""
    def __init__(self, launcher_gui: 'LauncherGUI'):
        super().__init__(launcher_gui)
        self.launcher_gui = launcher_gui
        self.setWindowTitle("Create Shortcut / Pin to Start")
        self.setMinimumWidth(480)
        self._user_edited_name = False
        self._custom_icon_path = None

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        # 1. Target Selection Group
        target_group = QGroupBox("Launch Target")
        target_form = QFormLayout(target_group)
        target_form.setSpacing(8)

        # Profile selector
        self.profile_combo = QComboBox()
        config = load_launcher_config()
        profiles = list(config.get("profiles", {"Default": {}}).keys())
        if not profiles:
            profiles = ["Default"]
        for p_name in profiles:
            self.profile_combo.addItem(p_name, p_name)
        current_prof = (
            launcher_gui.get_active_profile_name()
            if hasattr(launcher_gui, "get_active_profile_name")
            else (launcher_gui.profile_combo.currentText() if hasattr(launcher_gui, "profile_combo") else "Default")
        )
        p_idx = self.profile_combo.findText(current_prof)
        if p_idx >= 0:
            self.profile_combo.setCurrentIndex(p_idx)
        target_form.addRow("Profile:", self.profile_combo)

        # Version selector
        self.version_combo = QComboBox()
        target_form.addRow("Minecraft Version:", self.version_combo)

        # World / Quick Play selector
        self.qp_combo = QComboBox()
        target_form.addRow("World / Quick Play:", self.qp_combo)

        layout.addWidget(target_group)

        # 2. Shortcut Details & Location Group
        details_group = QGroupBox("Shortcut Details && Destination")
        details_layout = QVBoxLayout(details_group)
        details_layout.setSpacing(8)

        name_form = QFormLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Enter shortcut name...")
        self.name_edit.textEdited.connect(self._on_name_edited_by_user)
        name_form.addRow("Shortcut Name:", self.name_edit)
        details_layout.addLayout(name_form)

        # Icon preview row
        icon_row = QHBoxLayout()
        icon_row.addWidget(QLabel("Shortcut Icon:"))
        self.icon_preview_lbl = QLabel()
        self.icon_preview_lbl.setFixedSize(32, 32)
        self.icon_preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_row.addWidget(self.icon_preview_lbl)

        self.icon_source_lbl = QLabel("Default Minecraft Icon")
        icon_row.addWidget(self.icon_source_lbl, stretch=1)

        self.browse_icon_btn = QPushButton("Browse...")
        self.browse_icon_btn.clicked.connect(self._browse_custom_icon)
        icon_row.addWidget(self.browse_icon_btn)

        self.reset_icon_btn = QPushButton("Reset")
        self.reset_icon_btn.clicked.connect(self._reset_icon)
        self.reset_icon_btn.setVisible(False)
        icon_row.addWidget(self.reset_icon_btn)
        details_layout.addLayout(icon_row)

        # Checkboxes for Desktop & Start Menu
        self.desktop_cb = QCheckBox("Create shortcut on Desktop")
        self.desktop_cb.setChecked(True)
        details_layout.addWidget(self.desktop_cb)

        if sys.platform == "darwin":
            start_lbl = "Add to Applications folder"
        elif sys.platform == "win32" and getattr(sys.getwindowsversion(), "build", 0) >= 22000:
            start_lbl = "Add to Start Menu / Pin to Start (All apps && Search)"
        else:
            start_lbl = "Pin to Start / Add to Start Menu"
        self.start_menu_cb = QCheckBox(start_lbl)
        self.start_menu_cb.setChecked(True)
        details_layout.addWidget(self.start_menu_cb)

        layout.addWidget(details_group)

        # 3. Bottom Action Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.create_btn = QPushButton("Create Shortcut")
        self.create_btn.setDefault(True)
        self.create_btn.clicked.connect(self._on_create_clicked)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.create_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

        # Populate versions and quick play for the initial profile
        self._populate_versions_and_qp(initial=True)

        # Connect change signals
        self.profile_combo.currentIndexChanged.connect(lambda _: self._populate_versions_and_qp(initial=False))
        self.version_combo.currentIndexChanged.connect(self._on_target_selection_changed)
        self.qp_combo.currentIndexChanged.connect(self._on_target_selection_changed)

    def _on_name_edited_by_user(self, _text: str):
        self._user_edited_name = True

    def _populate_versions_and_qp(self, initial: bool = False):
        prof_name = self.profile_combo.currentText()
        prev_ver = self.launcher_gui.version_combo.currentData() if initial else self.version_combo.currentData()
        prev_qp = self.launcher_gui.quick_play_combo.currentData() if (initial and hasattr(self.launcher_gui, "quick_play_combo")) else self.qp_combo.currentData()

        self.version_combo.blockSignals(True)
        self.version_combo.clear()

        avail = list(getattr(self.launcher_gui, "_available_versions_cache", []) or [])
        if not avail:
            try:
                avail = list(get_available_versions() or [])
            except Exception:
                avail = []
        loader_names = {
            item["id"]: item["name"]
            for item in (getattr(self.launcher_gui, "_loaders", None) or download_mod_loaders.list_mod_loaders())
        }
        hide_date = bool(load_launcher_config().get("hide_release_date", False))
        is_offline = bool(getattr(self.launcher_gui, "is_offline", False))

        # Show ONLY actually downloaded versions & downloaded latest configurations for the chosen profile
        entries = build_downloaded_version_combo_items(
            profile_name=prof_name,
            available_versions=avail,
            loader_names=loader_names,
            hide_date=hide_date,
            is_offline=is_offline,
        )
        for disp_txt, target_id, _is_dyn in entries:
            self.version_combo.addItem(disp_txt, target_id)

        has_downloaded = self.version_combo.count() > 0
        if not has_downloaded:
            self.version_combo.addItem("No versions downloaded yet for this profile", None)
        elif prev_ver:
            v_idx = self.version_combo.findData(prev_ver)
            if v_idx >= 0:
                self.version_combo.setCurrentIndex(v_idx)
            else:
                self.version_combo.setCurrentIndex(0)
        else:
            self.version_combo.setCurrentIndex(0)
        self.create_btn.setEnabled(has_downloaded)
        self.version_combo.blockSignals(False)

        # Populate Quick Play options strictly for the chosen profile
        self.qp_combo.blockSignals(True)
        self.qp_combo.clear()
        self.qp_combo.addItem("No Quick Play (Launch to Title Screen)", None)

        seen_qp = set()
        try:
            for qp in get_quick_play_options(include_realms=False, profile_name=prof_name):
                key = (qp.get("type"), str(qp.get("id")))
                if key not in seen_qp:
                    self.qp_combo.addItem(qp["display"], qp)
                    seen_qp.add(key)
        except Exception:
            pass

        # Also pull any already-loaded Realms from the main window's quick_play_combo
        if hasattr(self.launcher_gui, "quick_play_combo"):
            for i in range(self.launcher_gui.quick_play_combo.count()):
                qp_data = self.launcher_gui.quick_play_combo.itemData(i)
                if isinstance(qp_data, dict) and qp_data.get("type") == "realms":
                    key = ("realms", str(qp_data.get("id")))
                    if key not in seen_qp:
                        self.qp_combo.addItem(qp_data["display"], qp_data)
                        seen_qp.add(key)

        if isinstance(prev_qp, dict):
            target_key = (prev_qp.get("type"), str(prev_qp.get("id")))
            for i in range(self.qp_combo.count()):
                d = self.qp_combo.itemData(i)
                if isinstance(d, dict) and (d.get("type"), str(d.get("id"))) == target_key:
                    self.qp_combo.setCurrentIndex(i)
                    break
        self.qp_combo.blockSignals(False)

        self._on_target_selection_changed()

    def _on_target_selection_changed(self):
        if not self._user_edited_name or not self.name_edit.text().strip():
            self.name_edit.setText(self._build_suggested_name())
        self._update_icon_preview()

    def _build_suggested_name(self) -> str:
        prof = self.profile_combo.currentText()
        ver = self.version_combo.currentData()
        qp = self.qp_combo.currentData()

        if ver in ("latest", "latest-release"):
            base = "Minecraft (Latest Release)"
        elif ver == "latest-snapshot":
            base = "Minecraft (Latest Snapshot)"
        elif isinstance(ver, str) and ver.startswith("latest-loader:"):
            parts = ver.split(":", 3)
            ldr_part = parts[1].replace("_", " ").title() if len(parts) > 1 and parts[1] else "Modded"
            mc_tok = parts[2] if len(parts) > 2 else ""
            b_tok = parts[3] if len(parts) > 3 else ""
            b_disp = {"recommended": "Latest Recommended", "beta": "Latest Beta", "latest": "Latest"}.get(b_tok, b_tok)
            mc_disp = {"latest-release": "Latest Release", "latest-snapshot": "Latest Snapshot"}.get(mc_tok, mc_tok)
            details = " - ".join(p for p in (b_disp, mc_disp) if p)
            base = f"Minecraft ({ldr_part} {details})" if details else f"Minecraft (Latest {ldr_part})"
        elif ver:
            base = f"Minecraft {ver}"
        else:
            base = "Minecraft"
        if prof and prof != "Default":
            base += f" ({prof})"

        if isinstance(qp, dict):
            disp = qp.get("display", "")
            for prefix in ("World: ", "Server: ", "Realm: "):
                if disp.startswith(prefix):
                    disp = disp[len(prefix):]
                    break
            disp = re.sub(r"\s*\[Expired\]$", "", disp).strip()
            if disp:
                return f"{base} - {disp}"
        return base

    def _browse_custom_icon(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Shortcut Icon",
            "",
            "Icons & Images (*.ico *.png *.jpg *.jpeg *.bmp)"
        )
        if path:
            self._custom_icon_path = path
            self.reset_icon_btn.setVisible(True)
            self._update_icon_preview()

    def _reset_icon(self):
        self._custom_icon_path = None
        self.reset_icon_btn.setVisible(False)
        self._update_icon_preview()

    def _uses_default_launcher_icon(self) -> bool:
        if self._custom_icon_path and Path(self._custom_icon_path).exists():
            return False
        qp = self.qp_combo.currentData()
        if isinstance(qp, dict) and qp.get("icon_path") and Path(qp["icon_path"]).exists():
            return False
        return True

    def _get_effective_icon_source(self) -> Optional[str]:
        if self._custom_icon_path and Path(self._custom_icon_path).exists():
            return self._custom_icon_path
        qp = self.qp_combo.currentData()
        if isinstance(qp, dict) and qp.get("icon_path") and Path(qp["icon_path"]).exists():
            return qp["icon_path"]
        for png_cand in (_root_dir / "images" / "icon" / "FastMCL-icon.png", Path(get_image_path("icon/FastMCL-icon.png"))):
            if png_cand.exists():
                return str(png_cand)
        ico_cand = get_fastmcl_ico_path()
        if ico_cand and ico_cand.exists():
            return str(ico_cand)
        default_ico = ensure_default_minecraft_ico()
        return str(default_ico) if default_ico else None

    def _resolve_shortcut_ico_location(self, target_exe: str, icon_name: str = "Minecraft Shortcut") -> Optional[str]:
        """Resolve persistent Windows/macOS IconLocation; frozen Windows .exe shortcuts read icon from the .exe itself."""
        if sys.platform == "win32" and getattr(sys, "frozen", False) and self._uses_default_launcher_icon():
            return target_exe
        icon_src = self._get_effective_icon_source()
        ico_file = image_to_ico(icon_src, icon_name) if icon_src else ensure_default_minecraft_ico()
        return str(ico_file.resolve()) if ico_file and ico_file.exists() else None

    def _update_icon_preview(self):
        src = self._get_effective_icon_source()
        if self._custom_icon_path and src == self._custom_icon_path:
            self.icon_source_lbl.setText(f"Custom ({Path(src).name})")
        elif isinstance(self.qp_combo.currentData(), dict) and self.qp_combo.currentData().get("icon_path") == src and src:
            self.icon_source_lbl.setText("World Icon (icon.png)")
        else:
            if getattr(sys, "frozen", False) and sys.platform == "win32":
                self.icon_source_lbl.setText("Default FastMCL Icon (from .exe)")
            else:
                self.icon_source_lbl.setText("Default FastMCL Icon")

        if src and Path(src).exists():
            dpr = _resolve_widget_dpr(self.icon_preview_lbl)
            px_sz = max(1, int(32 * dpr + 0.5))
            if Path(src).suffix.lower() == ".svg":
                pix = _render_svg_pixmap(str(src), 32, 32, widget=self.icon_preview_lbl)
            elif Path(src).suffix.lower() == ".ico":
                pix = QIcon(str(src)).pixmap(px_sz, px_sz)
                if not pix.isNull():
                    pix.setDevicePixelRatio(dpr)
            else:
                raw_pix = QPixmap(str(src))
                if raw_pix.isNull():
                    pix = QPixmap()
                else:
                    upscaling = px_sz > min(raw_pix.width(), raw_pix.height()) or max(raw_pix.width(), raw_pix.height()) <= 64
                    mode = (
                        Qt.TransformationMode.FastTransformation
                        if upscaling
                        else Qt.TransformationMode.SmoothTransformation
                    )
                    pix = raw_pix.scaled(
                        px_sz,
                        px_sz,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        mode,
                    )
                    pix.setDevicePixelRatio(dpr)
            if not pix.isNull():
                self.icon_preview_lbl.setPixmap(pix)
                return
        if self._uses_default_launcher_icon():
            dpr = _resolve_widget_dpr(self.icon_preview_lbl)
            px_sz = max(1, int(32 * dpr + 0.5))
            pix = get_fastmcl_icon().pixmap(px_sz, px_sz)
            if not pix.isNull():
                pix.setDevicePixelRatio(dpr)
                self.icon_preview_lbl.setPixmap(pix)

    def _on_create_clicked(self):
        raw_name = self.name_edit.text().strip()
        if not raw_name:
            QMessageBox.warning(self, "Missing Name", "Please enter a name for the shortcut.")
            return

        to_desktop = self.desktop_cb.isChecked()
        to_start = self.start_menu_cb.isChecked()
        if not to_desktop and not to_start:
            QMessageBox.warning(self, "No Destination Selected", "Please select at least one destination (Desktop or Start Menu).")
            return

        safe_filename = re.sub(r'[<>:"/\\|?*]', "-", raw_name).strip(". ")
        if not safe_filename:
            safe_filename = "Minecraft Shortcut"

        prof = self.profile_combo.currentText()
        ver = self.version_combo.currentData()
        qp = self.qp_combo.currentData()
        if ver is None:
            QMessageBox.warning(
                self,
                "No Downloaded Version",
                "This profile has no downloaded Minecraft versions yet.\nDownload a version first in Profiles & Directories -> Versions.",
            )
            return

        if getattr(sys, "frozen", False):
            target_exe = str(Path(sys.executable).resolve())
            arg_parts = ["--shortcut-launch"]
        else:
            launcher_script = str(_root_dir / "launcher.py")
            arg_parts = [f'"{launcher_script}"', "--shortcut-launch"]
            target_exe = get_python_gui_executable()
        if prof:
            arg_parts.append(f'--profile "{prof}"')
        if ver:
            arg_parts.append(f'--version "{ver}"')
        if isinstance(qp, dict) and qp.get("type") and qp.get("id"):
            arg_parts.append(f'--quick-play-type "{qp["type"]}"')
            arg_parts.append(f'--quick-play-id "{qp["id"]}"')
            if qp.get("display"):
                clean_disp = str(qp["display"]).replace('"', "'")
                arg_parts.append(f'--quick-play-display "{clean_disp}"')

        arguments_str = " ".join(arg_parts)
        working_dir = str(_root_dir)

        ico_str = self._resolve_shortcut_ico_location(target_exe, safe_filename)

        desc_parts = ["Launch Minecraft"]
        if ver:
            desc_parts.append(f"v{ver}")
        if prof:
            desc_parts.append(f"(Profile: {prof})")
        if isinstance(qp, dict) and qp.get("display"):
            desc_parts.append(f"- {qp['display']}")
        description = " ".join(desc_parts)

        created_locations = []
        errors = []
        pin_auto_ok = False
        reveal_start_lnk = None

        if sys.platform == "darwin":
            if to_desktop:
                desktop_app = get_desktop_dir() / f"{safe_filename}.app"
                ok, msg = create_macos_shortcut(
                    dest_path=desktop_app,
                    target_exe=target_exe,
                    arguments=arguments_str,
                    working_dir=working_dir,
                    icon_path=ico_str,
                    name=safe_filename
                )
                if ok:
                    created_locations.append(f"Desktop: {desktop_app}")
                else:
                    errors.append(f"Desktop shortcut failed: {msg}")

            if to_start:
                apps_dir = get_applications_dir()
                app_dest = apps_dir / f"{safe_filename}.app"
                ok, msg = create_macos_shortcut(
                    dest_path=app_dest,
                    target_exe=target_exe,
                    arguments=arguments_str,
                    working_dir=working_dir,
                    icon_path=ico_str,
                    name=safe_filename
                )
                if ok:
                    created_locations.append(f"Applications: {app_dest}")
                else:
                    errors.append(f"Applications shortcut failed: {msg}")
        else:
            if to_desktop:
                desktop_lnk = get_desktop_dir() / f"{safe_filename}.lnk"
                ok, msg = create_windows_shortcut(
                    lnk_path=desktop_lnk,
                    target_exe=target_exe,
                    arguments=arguments_str,
                    working_dir=working_dir,
                    icon_path=ico_str,
                    description=description,
                    pin_to_start=False
                )
                if ok:
                    created_locations.append(f"Desktop: {desktop_lnk}")
                else:
                    errors.append(f"Desktop shortcut failed: {msg}")

            if to_start:
                start_lnk = get_start_menu_programs_dir() / f"{safe_filename}.lnk"
                ok, msg, pin_auto_ok = create_windows_shortcut_detailed(
                    lnk_path=start_lnk,
                    target_exe=target_exe,
                    arguments=arguments_str,
                    working_dir=working_dir,
                    icon_path=ico_str,
                    description=description,
                    pin_to_start=True
                )
                if ok:
                    reveal_start_lnk = str(start_lnk)
                    if pin_auto_ok:
                        created_locations.append(f"Start Menu (Pinned to Start): {start_lnk}")
                    else:
                        created_locations.append(f"Start Menu (All apps && Search): {start_lnk}")
                else:
                    errors.append(f"Start Menu shortcut failed: {msg}")

        for loc in created_locations:
            self.launcher_gui.log(f"[Shortcut] Created {loc}")

        if errors and not created_locations:
            QMessageBox.critical(self, "Shortcut Error", "\n".join(errors))
            return

        summary = "Successfully created shortcut(s):\n\n" + "\n".join(f"• {loc}" for loc in created_locations)
        if errors:
            summary += "\n\nWarnings:\n" + "\n".join(errors)
        if to_start:
            if sys.platform == "darwin":
                summary += "\n\nTip: The shortcut is now in your Applications folder and can be launched directly or dragged to the macOS Dock."
            elif sys.platform == "win32":
                if pin_auto_ok:
                    summary += "\n\nPinned to your Start Menu!"
                else:
                    summary += (
                        "\n\nTip: Your shortcut is now in Start Menu ('All apps' and Windows Search). "
                        "Windows 11 blocks apps from silently modifying Start's Pinned grid — click "
                        "'Reveal in Explorer (to Pin to Start)' below, then right-click the highlighted "
                        "shortcut and select 'Pin to Start'."
                    )

        msg_box = QMessageBox(self)
        msg_box.setIcon(QMessageBox.Icon.Information)
        msg_box.setWindowTitle("Shortcut Created")
        msg_box.setText(summary)
        reveal_btn = None
        if sys.platform == "win32" and to_start and reveal_start_lnk and not pin_auto_ok:
            reveal_btn = msg_box.addButton("Reveal in Explorer (to Pin to Start)", QMessageBox.ButtonRole.ActionRole)
        msg_box.addButton(QMessageBox.StandardButton.Ok)
        msg_box.exec()
        if reveal_btn is not None and msg_box.clickedButton() is reveal_btn:
            try:
                import subprocess as _sp
                _sp.Popen(f'explorer.exe /select,"{reveal_start_lnk}"')
            except Exception:
                pass
        self.accept()



class DirectoriesDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Custom Directories")
        self.setFixedSize(500, 450)
        
        self.config = load_launcher_config()
        self.profiles = self.config.get("profiles", {
            "Default": {
                "base": "minecraft_downloads",
                "assets": "minecraft_downloads/assets",
                "libraries": "minecraft_downloads/libraries",
                "versions": "minecraft_downloads/versions",
                "java": "minecraft_downloads/java",
                "saves": "minecraft_downloads/saves",
                "indexes": "minecraft_downloads/indexes",
                "source": "minecraft_downloads/source"
            }
        })
        self.active_profile = self.config.get("active_profile", "Default")
        if self.active_profile not in self.profiles:
            self.active_profile = list(self.profiles.keys())[0] if self.profiles else "Default"
            if not self.profiles:
                self.profiles["Default"] = {"base": "minecraft_downloads"}
                
        layout = QVBoxLayout(self)
        
        # Profile Selector
        prof_layout = QHBoxLayout()
        prof_layout.addWidget(QLabel("Profile:"))
        self.prof_combo = QComboBox()
        self.prof_combo.addItems(self.profiles.keys())
        self.prof_combo.setCurrentText(self.active_profile)
        self.prof_combo.currentTextChanged.connect(self.load_profile)
        prof_layout.addWidget(self.prof_combo, stretch=1)
        
        add_btn = QPushButton("New")
        add_btn.clicked.connect(self.add_profile)
        del_btn = QPushButton("Delete")
        del_btn.clicked.connect(self.delete_profile)
        prof_layout.addWidget(add_btn)
        prof_layout.addWidget(del_btn)
        layout.addLayout(prof_layout)
        
        layout.addWidget(QLabel("")) # Spacer
        
        self.form_layout = QFormLayout()
        self.inputs = {}
        
        # Base Directory
        base_layout = QHBoxLayout()
        self.base_input = QLineEdit()
        self.base_input.textChanged.connect(self.on_base_changed)
        base_btn = QPushButton("Browse...")
        base_btn.clicked.connect(lambda: self.browse_dir("base", self.base_input))
        base_layout.addWidget(self.base_input)
        base_layout.addWidget(base_btn)
        self.form_layout.addRow("Base (All):", base_layout)
        
        # Subdirectories
        for key in ["assets", "libraries", "versions", "java", "saves", "indexes", "source"]:
            row_layout = QHBoxLayout()
            inp = QLineEdit()
            btn = QPushButton("Browse...")
            btn.clicked.connect(lambda checked=False, k=key, i=inp: self.browse_dir(k, i))
            row_layout.addWidget(inp)
            row_layout.addWidget(btn)
            self.inputs[key] = inp
            self.form_layout.addRow(f"{key.capitalize()}:", row_layout)
            
        layout.addLayout(self.form_layout)
        
        

        
        btn_layout = QHBoxLayout()
        save_btn = QPushButton("Save & Set Active")
        save_btn.clicked.connect(self.accept)
        btn_layout.addStretch()
        btn_layout.addWidget(save_btn)
        
        layout.addLayout(btn_layout)
        
        # Load initially
        self.is_loading = True
        self.load_profile(self.active_profile)
        self.is_loading = False
        
    def load_profile(self, prof_name):
        self.is_loading = True
        dirs = self.profiles.get(prof_name, {})
        self.base_input.setText(dirs.get("base", ""))
        for key, inp in self.inputs.items():
            inp.setText(dirs.get(key, ""))
        self.is_loading = False
        
    def add_profile(self):
        text, ok = QInputDialog.getText(self, "New Profile", "Profile Name:")
        if ok and text and text not in self.profiles:
            # Copy current text values to new profile
            new_dirs = {"base": self.base_input.text()}
            for key, inp in self.inputs.items():
                new_dirs[key] = inp.text()
            self.profiles[text] = new_dirs
            self.prof_combo.addItem(text)
            self.prof_combo.setCurrentText(text)
            
    def delete_profile(self):
        prof = self.prof_combo.currentText()
        if len(self.profiles) <= 1:
            QMessageBox.warning(self, "Warning", "Cannot delete the last profile.")
            return
        reply = QMessageBox.question(self, "Confirm Delete", f"Delete profile '{prof}'?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            del self.profiles[prof]
            self.prof_combo.removeItem(self.prof_combo.currentIndex())
        
    def on_base_changed(self, new_base):
        if self.is_loading: return
        new_base = new_base.strip().replace('\\', '/')
        if not new_base:
            for key, inp in self.inputs.items():
                inp.setText("")
            return
        if not new_base.endswith('/'):
            new_base += '/'
        for key, inp in self.inputs.items():
            inp.setText(f"{new_base}{key}")
            
    def browse_dir(self, key, line_edit):
        folder = QFileDialog.getExistingDirectory(self, f"Select {key.capitalize()} Directory")
        if folder:
            line_edit.setText(folder)
            
    def save_directories(self):
        # Save current inputs to the selected profile
        prof = self.prof_combo.currentText()
        new_dirs = {"base": self.base_input.text()}
        for key, inp in self.inputs.items():
            new_dirs[key] = inp.text()
        self.profiles[prof] = new_dirs
        
        self.config["profiles"] = self.profiles
        self.config["active_profile"] = prof
        save_launcher_config(self.config)



def _import_profile_entries_batch(
    entries: list[dict],
    mode: str = "organize",
    share_versions: bool = True,
    single_version_only: bool = False,
    link_worlds_together: bool = False,
    link_saves_from: Optional[str] = None,
    auto_sort_loose: bool = True,
    ram_mb: Optional[int] = None,
    set_active_first: bool = True,
    include_flags: Optional[dict] = None,
    merge_existing: bool = False,
) -> tuple[list[str], list[str]]:
    """Shared batch profile importer supporting multi-directory .minecraft installations and custom folders."""
    inc = dict(include_flags or {})
    cfg = load_launcher_config()
    existing_names = set((cfg.get("profiles") or {}).keys())
    imported_names: list[str] = []
    warnings: list[str] = []
    first_name: Optional[str] = None

    for idx, entry in enumerate(entries):
        folder_str = str(entry.get("path") or "").strip()
        if not folder_str:
            continue
        cand = str(entry.get("name") or "").strip() or f"Imported {idx + 1}"
        if merge_existing:
            uniq = cand
        else:
            uniq = cand
            suffix = 2
            while uniq in existing_names:
                uniq = f"{cand} ({suffix})"
                suffix += 1
        existing_names.add(uniq)

        eff_link = link_saves_from or (first_name if (link_worlds_together and first_name) else None)
        eff_ram = ram_mb if ram_mb else entry.get("ram_mb")
        vsrc_raw = entry.get("versions_source_dir")
        try:
            res = import_profile_from_directory(
                Path(folder_str),
                uniq,
                mode=mode,
                share_versions=share_versions,
                single_version_only=single_version_only,
                link_saves_from=eff_link,
                auto_sort_loose=auto_sort_loose,
                preferred_loader=(entry.get("loader") if entry.get("loader") != "none" else None),
                preferred_version=(entry.get("preferred_version") or entry.get("last_version_id") or None),
                set_active=(set_active_first and idx == 0),
                ram_mb=eff_ram,
                include_mods=inc.get("mods", True),
                include_worlds=inc.get("worlds", True),
                include_resourcepacks=inc.get("resourcepacks", True),
                include_shaderpacks=inc.get("shaderpacks", True),
                include_config=inc.get("config", True),
                include_versions=inc.get("versions", True),
                versions_source_dir=Path(vsrc_raw) if vsrc_raw else None,
            )
            if single_version_only:
                enforce_single_version_for_profile(res["profile_name"])
            if not first_name:
                first_name = res["profile_name"]
            imported_names.append(res["profile_name"])
        except Exception as e:
            warnings.append(f"Skipped '{cand}': {e}")

    return imported_names, warnings



def _fit_dialog_to_screen(
    dlg: QDialog,
    pref_w: int,
    pref_h: int,
    min_w: int = 560,
    min_h: int = 420,
) -> None:
    """Clamp dialog minimum & initial dimensions safely inside the active monitor's work area."""
    scr = None
    try:
        scr = dlg.screen()
    except Exception:
        scr = None
    if scr is None:
        scr = QApplication.primaryScreen()
    if scr is None:
        dlg.setMinimumSize(min_w, min_h)
        dlg.resize(pref_w, pref_h)
        return
    avail = scr.availableGeometry()
    max_w = max(480, avail.width() - 32)
    max_h = max(360, avail.height() - 48)
    eff_min_w = min(min_w, max_w)
    eff_min_h = min(min_h, max_h)
    eff_w = max(eff_min_w, min(pref_w, max_w))
    eff_h = max(eff_min_h, min(pref_h, max_h))
    dlg.setMinimumSize(eff_min_w, eff_min_h)
    dlg.resize(eff_w, eff_h)


class FirstTimeSetupDialog(QDialog):
    """
    Welcoming first-run setup & migration wizard for new players or users switching from
    the Official Minecraft Launcher, CurseForge, Modrinth App, Prism Launcher, or MultiMC.
    """

    def __init__(self, launcher_gui: Optional['LauncherGUI'] = None, parent=None, auto_scan: bool = True, custom_sources=None):
        super().__init__(parent or launcher_gui)
        self.launcher_gui = launcher_gui
        self._custom_sources = custom_sources
        self._detected: list[dict] = []
        self._custom_analysis: Optional[dict] = None
        self.created_profiles: list[str] = []
        self.open_versions_after: bool = False
        self.skipped: bool = False

        self.setWindowTitle("Welcome to FastMCL — First-Time Setup")
        _fit_dialog_to_screen(self, pref_w=720, pref_h=610, min_w=580, min_h=430)
        t = _theme_tokens()

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(8)

        # Header Hero
        hdr_card = QFrame()
        hdr_card.setStyleSheet(
            f"QFrame {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 10px; }}"
        )
        hv = QHBoxLayout(hdr_card)
        hv.setContentsMargins(12, 8, 12, 8)
        hv.setSpacing(10)
        icon_lbl = QLabel()
        dpr = _resolve_widget_dpr(icon_lbl)
        px_sz = max(1, int(44 * dpr + 0.5))
        pix = QPixmap()
        for png_cand in (_root_dir / "images" / "icon" / "FastMCL-icon.png", Path(get_image_path("icon/FastMCL-icon.png"))):
            if png_cand.exists():
                raw = QPixmap(str(png_cand))
                if not raw.isNull():
                    pix = raw.scaled(px_sz, px_sz, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
                    pix.setDevicePixelRatio(dpr)
                    break
        if pix.isNull():
            pix = get_fastmcl_icon().pixmap(px_sz, px_sz)
            if not pix.isNull():
                pix.setDevicePixelRatio(dpr)
        if not pix.isNull():
            icon_lbl.setPixmap(pix)
        hv.addWidget(icon_lbl)
        txt_col = QVBoxLayout()
        txt_col.setSpacing(2)
        title_lbl = QLabel("Welcome to FastMCL!")
        title_lbl.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        title_lbl.setStyleSheet(f"color: {t['text']}; border: none;")
        sub_lbl = QLabel(
            "Choose how you'd like to get started: create a clean new profile in seconds, "
            "or bring over your worlds, mods, resource packs & instances from the Official Launcher, CurseForge, Modrinth, or Prism."
        )
        sub_lbl.setWordWrap(True)
        sub_lbl.setStyleSheet(f"color: {t['muted']}; font-size: 11px; border: none;")
        txt_col.addWidget(title_lbl)
        txt_col.addWidget(sub_lbl)
        hv.addLayout(txt_col, stretch=1)
        root.addWidget(hdr_card)

        # Path Choice Cards (Start Fresh vs Import)
        choice_row = QHBoxLayout()
        choice_row.setSpacing(8)
        self.choice_fresh_btn = QPushButton("✨  Start Fresh\nCreate a clean new Minecraft profile")
        self.choice_fresh_btn.setCheckable(True)
        self.choice_import_btn = QPushButton("📦  Import From Another Launcher / Folder\nCurseForge, Modrinth, Official .minecraft, Prism, or backup")
        self.choice_import_btn.setCheckable(True)
        for b in (self.choice_fresh_btn, self.choice_import_btn):
            b.setMinimumHeight(48)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.choice_group = QButtonGroup(self)
        self.choice_group.setExclusive(True)
        self.choice_group.addButton(self.choice_fresh_btn, 0)
        self.choice_group.addButton(self.choice_import_btn, 1)
        self.choice_group.idToggled.connect(self._on_mode_toggled)
        choice_row.addWidget(self.choice_fresh_btn, stretch=1)
        choice_row.addWidget(self.choice_import_btn, stretch=1)
        root.addLayout(choice_row)

        # Stacked body
        self.stack = QStackedWidget()

        # Page 0: Start Fresh
        fresh_page = QWidget()
        fp_v = QVBoxLayout(fresh_page)
        fp_v.setContentsMargins(0, 0, 0, 0)
        fp_v.setSpacing(10)

        fresh_card = QGroupBox("Quick Profile Setup")
        ff = QFormLayout(fresh_card)
        ff.setSpacing(9)
        self.fresh_name_edit = QLineEdit("Default")
        self.fresh_name_edit.setPlaceholderText("e.g. Default, Survival 1.21, Create Pack...")
        ff.addRow("Profile Name:", self.fresh_name_edit)

        self.fresh_preset_combo = QComboBox()
        self.fresh_preset_combo.addItem("Standard Profile (Separate saves & mods, shared versions)", "standard")
        self.fresh_preset_combo.addItem("Modpack Isolation (Separate versions, mods & saves — CurseForge/Modrinth style)", "modpack")
        self.fresh_preset_combo.addItem("High-RAM Modpack (6 GB RAM, separate versions & mods)", "modpack_6g")
        self.fresh_preset_combo.currentIndexChanged.connect(self._sync_fresh_preset)
        ff.addRow("Play Style:", self.fresh_preset_combo)

        self.fresh_ver_mode_combo = QComboBox()
        _populate_version_mode_combo(self.fresh_ver_mode_combo)
        ff.addRow("Versions Storage:", self.fresh_ver_mode_combo)

        self.fresh_loader_combo = QComboBox()
        self.fresh_loader_combo.addItem("Vanilla (No Mods)", "none")
        self.fresh_loader_combo.addItem("Fabric (Fast modern mod loader)", "fabric")
        self.fresh_loader_combo.addItem("Forge", "forge")
        self.fresh_loader_combo.addItem("NeoForge", "neoforge")
        self.fresh_loader_combo.addItem("Quilt", "quilt")
        ff.addRow("Preferred Loader:", self.fresh_loader_combo)

        self.fresh_ram_combo = QComboBox()
        for lbl, mb in (("Default (2 GB / 2048 MB)", 0), ("4 GB (4096 MB — light mods)", 4096), ("6 GB (6144 MB — medium modpacks)", 6144), ("8 GB (8192 MB — heavy modpacks)", 8192)):
            self.fresh_ram_combo.addItem(lbl, mb)
        ff.addRow("Game Memory:", self.fresh_ram_combo)

        self.fresh_open_versions_cb = QCheckBox("Take me to the Versions installer right after setup so I can download Minecraft")
        self.fresh_open_versions_cb.setChecked(True)
        ff.addRow("", self.fresh_open_versions_cb)
        fp_v.addWidget(fresh_card)

        tip_card = QFrame()
        tip_card.setStyleSheet(
            f"QFrame {{ background: {t['link_bg']}; border: 1px solid {t['border']}; border-radius: 8px; }}"
        )
        tv = QVBoxLayout(tip_card)
        tv.setContentsMargins(12, 10, 12, 10)
        tip_lbl = QLabel(
            "<b>Friendly defaults:</b> Every profile automatically gets its own separate Worlds, Mods, Resource Packs, Shaders, and Screenshots folders so nothing gets mixed up — while game Assets, Libraries & Java are stored once to save disk space. You can link any folder across profiles anytime in <i>Folder Links</i>."
        )
        tip_lbl.setWordWrap(True)
        tip_lbl.setStyleSheet(f"color: {t['text']}; font-size: 11px; border: none;")
        tv.addWidget(tip_lbl)
        fp_v.addWidget(tip_card)
        fp_v.addStretch()
        self.stack.addWidget(fresh_page)

        # Page 1: Import Existing Launcher / Modpack / Folder
        imp_page = QWidget()
        ip_v = QVBoxLayout(imp_page)
        ip_v.setContentsMargins(0, 0, 0, 0)
        ip_v.setSpacing(8)

        det_box = QGroupBox("Detected Minecraft Launchers && Modpacks on This Computer")
        dv = QVBoxLayout(det_box)
        dv.setSpacing(5)
        self.detected_list = GroupedInstallationsTree()
        self.detected_list.setMinimumHeight(120)
        det_hdr, self.detect_summary_lbl, self.select_all_detected_cb, self._setup_expand_btn, self._setup_collapse_btn, _ = _build_grouped_picker_controls(
            "Scanning standard Official, CurseForge, Modrinth, Prism, ATLauncher & GDLauncher folders...",
            self.detected_list,
            rescan_fn=self.rescan_installations,
        )
        dv.addLayout(det_hdr)
        dv.addWidget(self.detected_list, stretch=1)
        ip_v.addWidget(det_box, stretch=1)

        cust_box = QGroupBox("Or Pick Any Custom Folder (.minecraft, CurseForge zip-extract, World, Mods)")
        cv = QVBoxLayout(cust_box)
        cv.setSpacing(6)
        c_row = QHBoxLayout()
        self.imp_custom_dir_edit = QLineEdit()
        self.imp_custom_dir_edit.setPlaceholderText("Browse a custom folder if not listed above...")
        browse_c_btn = QPushButton("Browse Folder...")
        browse_c_btn.clicked.connect(self._browse_custom_import)
        c_row.addWidget(self.imp_custom_dir_edit, stretch=1)
        c_row.addWidget(browse_c_btn)
        cv.addLayout(c_row)

        self.imp_custom_status_lbl = QLabel("Optional: leave blank if importing only from the detected list above.")
        self.imp_custom_status_lbl.setWordWrap(True)
        self.imp_custom_status_lbl.setStyleSheet(f"color: {t['muted']}; font-size: 11px;")
        cv.addWidget(self.imp_custom_status_lbl)

        opts_grid = QFormLayout()
        opts_grid.setSpacing(6)
        self.imp_copy_mode_radio = QRadioButton("Copy safely into FastMCL (keeps original launcher untouched)")
        self.imp_inplace_mode_radio = QRadioButton("Use original folder(s) directly in-place")
        self.imp_copy_mode_radio.setChecked(True)
        self._imp_mgrp = QButtonGroup(self)
        self._imp_mgrp.addButton(self.imp_copy_mode_radio)
        self._imp_mgrp.addButton(self.imp_inplace_mode_radio)
        opts_grid.addRow("Safety:", self.imp_copy_mode_radio)
        opts_grid.addRow("", self.imp_inplace_mode_radio)

        self.imp_ver_mode_combo = QComboBox()
        _populate_version_mode_combo(self.imp_ver_mode_combo)
        self.imp_ver_mode_combo.setCurrentIndex(1)  # Default Modrinth/CurseForge style isolated_multi for imports
        opts_grid.addRow("Versions Storage:", self.imp_ver_mode_combo)

        self.imp_share_worlds_cb = QCheckBox("Link Worlds (saves/) from the first imported profile across the others")
        self.imp_share_worlds_cb.setChecked(False)
        opts_grid.addRow("World Sharing:", self.imp_share_worlds_cb)
        cv.addLayout(opts_grid)
        ip_v.addWidget(cust_box)
        self.stack.addWidget(imp_page)

        self._body_scroll = QScrollArea()
        self._body_scroll.setWidgetResizable(True)
        self._body_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._body_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        _enable_smooth_scroll(self._body_scroll)
        self._body_scroll.setWidget(self.stack)
        root.addWidget(self._body_scroll, stretch=1)

        # Bottom actions
        footer = QHBoxLayout()
        self.skip_btn = QPushButton("Skip Setup (Use Default)")
        self.skip_btn.clicked.connect(self._on_skip)
        footer.addWidget(self.skip_btn)
        footer.addStretch()
        self.finish_btn = QPushButton("Create Profile && Launch →")
        self.finish_btn.setMinimumHeight(34)
        self.finish_btn.setStyleSheet(
            f"QPushButton {{ background: {t['play_bg']}; color: #ffffff; font-weight: bold; padding: 6px 18px; border-radius: 6px; border: none; }}"
            f"QPushButton:hover {{ background: {t['play_hover']}; }}"
        )
        self.finish_btn.clicked.connect(self._on_finish)
        footer.addWidget(self.finish_btn)
        root.addLayout(footer)

        if auto_scan:
            self.rescan_installations()
        default_idx = 1 if self._detected else 0
        (self.choice_import_btn if default_idx == 1 else self.choice_fresh_btn).setChecked(True)
        self._apply_choice_styles(default_idx)
        self.stack.setCurrentIndex(default_idx)

    def _apply_choice_styles(self, active_idx: int):
        t = _theme_tokens()
        for idx, btn in ((0, self.choice_fresh_btn), (1, self.choice_import_btn)):
            selected = (idx == active_idx)
            bg = t["card_active"] if selected else t["card"]
            bd = t["border_active"] if selected else t["border"]
            bw = "2px" if selected else "1px"
            btn.setStyleSheet(
                f"QPushButton {{ text-align: left; padding: 10px 14px; background: {bg}; color: {t['text']}; border: {bw} solid {bd}; border-radius: 8px; font-weight: bold; }}"
            )

    def _on_mode_toggled(self, btn_id: int, checked: bool):
        if not checked:
            return
        self.stack.setCurrentIndex(btn_id)
        self._apply_choice_styles(btn_id)
        if btn_id == 0:
            self.finish_btn.setText("Create Profile && Get Started →")
        else:
            self.finish_btn.setText("Import Selected && Get Started →")

    def _sync_fresh_preset(self):
        preset = self.fresh_preset_combo.currentData()
        if preset == "modpack":
            self.fresh_ver_mode_combo.setCurrentIndex(1)
        elif preset == "modpack_6g":
            self.fresh_ver_mode_combo.setCurrentIndex(1)
            idx_6g = self.fresh_ram_combo.findData(6144)
            if idx_6g >= 0:
                self.fresh_ram_combo.setCurrentIndex(idx_6g)
        else:
            self.fresh_ver_mode_combo.setCurrentIndex(0)

    def rescan_installations(self):
        self._detected = discover_external_installations(custom_sources=self._custom_sources)
        self.detected_list.clear()
        if not self._detected:
            self.detect_summary_lbl.setText(
                "No Official .minecraft, CurseForge, Modrinth, Prism, ATLauncher, or GDLauncher installations were auto-detected. "
                "You can still browse any folder below or click 'Start Fresh'."
            )
            self.choice_import_btn.setText("📦  Import From Another Launcher / Folder\nPick any .minecraft, modpack, mods/, or world folder")
            self.select_all_detected_cb.setEnabled(False)
            self._setup_expand_btn.setEnabled(False)
            self._setup_collapse_btn.setEnabled(False)
            return

        self.select_all_detected_cb.setEnabled(True)
        self._setup_expand_btn.setEnabled(True)
        self._setup_collapse_btn.setEnabled(True)
        self.choice_import_btn.setText(
            f"📦  Import Detected Profiles ({len(self._detected)} found!)\nCurseForge, Modrinth, Official .minecraft, Prism, or custom folder"
        )
        n_groups = len({str(e.get("source_app") or "Launcher") for e in self._detected})
        grp_txt = f" across {n_groups} launcher(s)" if n_groups > 1 else ""
        self.detect_summary_lbl.setText(
            f"Found {len(self._detected)} existing profile(s){grp_txt}. Expand a launcher to check profiles:"
        )
        auto_check = (len(self._detected) <= 5)
        self.detected_list.set_entries(self._detected, check_default=auto_check)
        self.select_all_detected_cb.blockSignals(True)
        self.select_all_detected_cb.setChecked(auto_check)
        self.select_all_detected_cb.blockSignals(False)

    def _toggle_select_all_detected(self, checked: bool):
        self.detected_list.set_all_checked(checked)

    def _browse_custom_import(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Minecraft, Modpack, CurseForge, Modrinth, or Worlds Folder")
        if folder:
            self.imp_custom_dir_edit.setText(folder)
            info = analyze_import_directory(Path(folder))
            self._custom_analysis = info
            if info.get("exists"):
                if info.get("has_multiple_official_dirs"):
                    added_cnt = self.detected_list.add_entries(info.get("official_profiles") or [], check_new=True)
                    self.select_all_detected_cb.setEnabled(self.detected_list.count() > 0)
                    self._setup_expand_btn.setEnabled(self.detected_list.count() > 0)
                    self._setup_collapse_btn.setEnabled(self.detected_list.count() > 0)
                    tot_dirs = len(info.get("official_profiles") or [])
                    self.imp_custom_status_lbl.setText(
                        f"Found {tot_dirs} profile directories inside folder! Checked them in the collapsible list above ({added_cnt} newly added)."
                    )
                elif info.get("parent_candidate") and info.get("accidental_warning"):
                    self.imp_custom_status_lbl.setText(info["accidental_warning"])
                else:
                    self.imp_custom_status_lbl.setText(
                        f"Ready to import '{info['suggested_name']}' — {info.get('detected_loader', 'none')} "
                        f"({info['mods_count']} mods, {info['worlds_count']} worlds)"
                    )

    def _on_skip(self):
        cfg = load_launcher_config()
        if not cfg.get("profiles"):
            cfg["profiles"] = {"Default": build_profile_dirs("Default")}
            cfg["active_profile"] = "Default"
            save_launcher_config(cfg)
            ensure_profile_links("Default")
        mark_first_time_setup_done(True)
        self.skipped = True
        self.accept()

    def _on_finish(self):
        if self.stack.currentIndex() == 0:
            pname = self.fresh_name_edit.text().strip() or "Default"
            vmode = self.fresh_ver_mode_combo.currentData() or "shared"
            iso = (vmode != "shared")
            single = (vmode == "isolated_single")
            ram_mb = self.fresh_ram_combo.currentData() or None
            pref_ldr = self.fresh_loader_combo.currentData() or None

            cfg = load_launcher_config()
            profiles = cfg.get("profiles") or {}
            profiles[pname] = build_profile_dirs(
                pname,
                isolate_versions=iso,
                single_version_only=single,
                preferred_loader=pref_ldr,
                ram_mb=ram_mb,
            )
            cfg["profiles"] = profiles
            cfg["active_profile"] = pname
            cfg["first_time_setup_done"] = True
            save_launcher_config(cfg)
            ensure_profile_links(pname)
            self.created_profiles = [pname]
            self.open_versions_after = self.fresh_open_versions_cb.isChecked()
            self.accept()
            return

        # Import path
        selected_entries = self.detected_list.get_checked_entries()
        seen_sel_paths: set[str] = {str(e["path"]) for e in selected_entries if e.get("path")}

        custom_raw = self.imp_custom_dir_edit.text().strip()
        if custom_raw:
            cp = Path(custom_raw)
            if not cp.exists():
                QMessageBox.warning(self, "Folder Missing", "The custom import folder does not exist.")
                return
            info = analyze_import_directory(cp)
            if info.get("has_multiple_official_dirs"):
                for op in (info.get("official_profiles") or []):
                    ep = str(op.get("path") or "")
                    if ep and ep not in seen_sel_paths:
                        seen_sel_paths.add(ep)
                        selected_entries.append(dict(op))
            else:
                res_p = str(info.get("resolved_root") or cp)
                if res_p not in seen_sel_paths and str(cp) not in seen_sel_paths:
                    selected_entries.append({
                        "name": info.get("suggested_name") or cp.name,
                        "path": str(cp),
                        "loader": info.get("detected_loader") or "none",
                        "preferred_version": info.get("detected_mc_version") or "",
                    })

        if not selected_entries:
            QMessageBox.warning(
                self,
                "Nothing Selected",
                "Check at least one detected installation, pick a custom folder, or switch to 'Start Fresh'.",
            )
            return

        mode = "organize" if self.imp_copy_mode_radio.isChecked() else "in_place"
        vmode = self.imp_ver_mode_combo.currentData() or "isolated_multi"
        share_v = (vmode == "shared")
        single_v = (vmode == "isolated_single")
        link_others = self.imp_share_worlds_cb.isChecked()

        imported_names, warnings = _import_profile_entries_batch(
            selected_entries,
            mode=mode,
            share_versions=share_v,
            single_version_only=single_v,
            link_worlds_together=link_others,
            auto_sort_loose=True,
            set_active_first=True,
        )
        for wmsg in warnings:
            QMessageBox.warning(self, "Import Warning", wmsg)

        if not imported_names:
            return
        mark_first_time_setup_done(True)
        self.created_profiles = imported_names
        self.open_versions_after = False
        self.accept()



class AddProfileDialog(QDialog):
    """
    Unified Add / Import Profile dialog.
    Supports guided presets OR auto-detected launchers + smart custom folder import
    with smooth scrolling, collapsible launcher groups, and accidental subfolder detection.
    """

    def __init__(self, launcher_gui: 'LauncherGUI', parent=None, auto_scan: bool = True, custom_sources=None):
        super().__init__(parent or launcher_gui)
        self.launcher_gui = launcher_gui
        self._custom_sources = custom_sources
        self._auto_scan = auto_scan
        self._detected: list[dict] = []
        self._detected_scanned = False
        self._last_analysis = None
        self.created_profile_name = None

        self.setWindowTitle("Add or Import Profile")
        _fit_dialog_to_screen(self, pref_w=740, pref_h=640, min_w=600, min_h=440)

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(14, 12, 14, 12)
        outer_layout.setSpacing(10)

        # Source selector
        src_row = QHBoxLayout()
        self.mode_preset_radio = QRadioButton("Create Empty / Preset Profile")
        self.mode_import_radio = QRadioButton("Import Existing Launcher / Modpack / Worlds / Mods Folder")
        self.mode_preset_radio.setChecked(True)
        self._mode_grp = QButtonGroup(self)
        self._mode_grp.addButton(self.mode_preset_radio)
        self._mode_grp.addButton(self.mode_import_radio)
        self.mode_import_radio.toggled.connect(self._sync_mode)
        src_row.addWidget(self.mode_preset_radio)
        src_row.addWidget(self.mode_import_radio)
        outer_layout.addLayout(src_row)

        # Scrollable dialog body so nothing ever clips horizontally or vertically across DPI scales
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        _enable_smooth_scroll(self._scroll)
        body_widget = QWidget()
        layout = QVBoxLayout(body_widget)
        layout.setContentsMargins(2, 2, 6, 2)
        layout.setSpacing(10)

        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("e.g. Survival 1.21, Create Fabric (optional for multi-profile auto-detect)")
        form.addRow("Profile Name:", self.name_edit)

        self.preset_combo = QComboBox()
        self.preset_combo.addItem("Modded Profile (Isolated Mods & Config)", "modded")
        self.preset_combo.addItem("Vanilla Survival", "vanilla")
        self.preset_combo.addItem("High-RAM Modpack (6 GB RAM)", "modpack_6g")
        self.preset_combo.addItem("Snapshot / Testing (Isolated Versions)", "testing")
        self.preset_row_lbl = QLabel("Preset:")
        form.addRow(self.preset_row_lbl, self.preset_combo)
        layout.addLayout(form)

        # Import workspace (auto-detect launchers + custom folder browse + selective toggles)
        self.import_group = QWidget()
        ig_v = QVBoxLayout(self.import_group)
        ig_v.setContentsMargins(0, 0, 0, 0)
        ig_v.setSpacing(8)

        self.detected_box = QGroupBox("Auto-Detected Minecraft Launchers && Profiles")
        dv = QVBoxLayout(self.detected_box)
        dv.setSpacing(6)
        self.detected_list = GroupedInstallationsTree()
        self.detected_list.setMinimumHeight(170)
        det_hdr, self.detect_summary_lbl, self.select_all_detected_cb, self._add_expand_btn, self._add_collapse_btn, _ = _build_grouped_picker_controls(
            "Click 'Rescan' to detect Official .minecraft, Modrinth, CurseForge, Prism, ATLauncher & GDLauncher installs.",
            self.detected_list,
            rescan_fn=self.rescan_installations,
        )
        dv.addLayout(det_hdr)
        dv.addWidget(self.detected_list, stretch=1)
        ig_v.addWidget(self.detected_box)

        folder_box = QGroupBox("Or Import Custom Folder && Auto-Organise")
        iv = QVBoxLayout(folder_box)
        iv.setSpacing(6)

        p_row = QHBoxLayout()
        self.dir_edit = QLineEdit()
        self.dir_edit.setPlaceholderText("Browse .minecraft, modpack, Prism/MultiMC, saves/, mods/, world, or backup folder...")
        browse_btn = QPushButton("Browse Folder...")
        browse_btn.clicked.connect(self._browse_dir)
        scan_btn = QPushButton("Scan")
        scan_btn.clicked.connect(self._scan_dir)
        p_row.addWidget(self.dir_edit, stretch=1)
        p_row.addWidget(browse_btn)
        p_row.addWidget(scan_btn)
        iv.addLayout(p_row)

        # Accidental subfolder warning + 1-click switch to parent
        self.accident_box = QFrame()
        self.accident_box.setFrameShape(QFrame.Shape.StyledPanel)
        ab_v = QVBoxLayout(self.accident_box)
        ab_v.setContentsMargins(8, 6, 8, 6)
        self.accident_lbl = QLabel("")
        self.accident_lbl.setWordWrap(True)
        self.accident_lbl.setStyleSheet("color: #d97706; font-weight: bold;")
        ab_btn_row = QHBoxLayout()
        self.use_parent_btn = QPushButton("Switch to Full Parent Folder Instead")
        self.use_parent_btn.clicked.connect(self._switch_to_parent_candidate)
        ab_btn_row.addWidget(self.use_parent_btn)
        ab_btn_row.addStretch()
        ab_v.addWidget(self.accident_lbl)
        ab_v.addLayout(ab_btn_row)
        self.accident_box.setVisible(False)
        iv.addWidget(self.accident_box)

        self.summary_lbl = QLabel("Optional: browse any custom folder if not listed in auto-detect above.")
        self.summary_lbl.setWordWrap(True)
        iv.addWidget(self.summary_lbl)

        self.subprofiles_box = QGroupBox("Profiles Inside Selected Folder (Collapsible)")
        sp_v = QVBoxLayout(self.subprofiles_box)
        sp_v.setSpacing(4)
        self.subprofiles_list = GroupedInstallationsTree()
        self.subprofiles_list.setMinimumHeight(140)
        sp_hdr, _, self.subprofiles_select_all_cb, _, _, _ = _build_grouped_picker_controls(
            "Check profiles inside the scanned folder:",
            self.subprofiles_list,
        )
        self.subprofiles_select_all_cb.setChecked(True)
        sp_v.addLayout(sp_hdr)
        sp_v.addWidget(self.subprofiles_list)
        self.subprofiles_box.setVisible(False)
        iv.addWidget(self.subprofiles_box)

        # Selective import toggles
        sel_grid = QGridLayout()
        self.cb_mods = QCheckBox("Mods")
        self.cb_worlds = QCheckBox("Worlds / Saves")
        self.cb_rp = QCheckBox("Resource Packs")
        self.cb_sp = QCheckBox("Shader Packs")
        self.cb_cfg = QCheckBox("Configs && Settings")
        self.cb_vers = QCheckBox("Versions")
        for cb in (self.cb_mods, self.cb_worlds, self.cb_rp, self.cb_sp, self.cb_cfg):
            cb.setChecked(True)
        self.cb_vers.setChecked(False)
        sel_grid.addWidget(self.cb_mods, 0, 0)
        sel_grid.addWidget(self.cb_worlds, 0, 1)
        sel_grid.addWidget(self.cb_cfg, 0, 2)
        sel_grid.addWidget(self.cb_rp, 1, 0)
        sel_grid.addWidget(self.cb_sp, 1, 1)
        sel_grid.addWidget(self.cb_vers, 1, 2)
        iv.addLayout(sel_grid)

        self.style_org_radio = QRadioButton("Copy && auto-organise into clean FastMCL folder (keeps originals safe)")
        self.style_inplace_radio = QRadioButton("Use selected folder in-place && sort loose files")
        self.style_org_radio.setChecked(True)
        self._style_grp = QButtonGroup(self)
        self._style_grp.addButton(self.style_org_radio)
        self._style_grp.addButton(self.style_inplace_radio)
        iv.addWidget(self.style_org_radio)
        iv.addWidget(self.style_inplace_radio)
        ig_v.addWidget(folder_box)
        layout.addWidget(self.import_group)

        # Shared profile options
        opt_box = QGroupBox("Profile Storage && Version Mode")
        of = QFormLayout(opt_box)
        self.version_mode_combo = QComboBox()
        _populate_version_mode_combo(self.version_mode_combo)
        self.version_mode_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.version_mode_combo.currentIndexChanged.connect(
            lambda _i=0: self.cb_vers.setChecked(self.version_mode_combo.currentData() != "shared")
            if hasattr(self, "cb_vers") and self._last_analysis and self._last_analysis.get("versions_found")
            else None
        )
        of.addRow("Versions Mode:", self.version_mode_combo)

        folder_note = QLabel("Saves (Worlds), Mods, Resource Packs, Shader Packs, Screenshots, and Source are separate per profile by default (Assets/Libraries/Java are shared to save space).")
        folder_note.setWordWrap(True)
        folder_note.setStyleSheet("color: #9ca3af; font-size: 11px;")
        of.addRow("", folder_note)

        self.link_saves_combo = QComboBox()
        self.link_saves_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.link_saves_combo.addItem("Keep Own / Imported Worlds (Separate)", "")
        cfg = load_launcher_config()
        for existing_p in (cfg.get("profiles") or {}).keys():
            self.link_saves_combo.addItem(f"Link Worlds from '{existing_p}'", existing_p)
        of.addRow("Worlds (saves/):", self.link_saves_combo)

        self.ram_combo = QComboBox()
        self.ram_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for lbl, mb in (("Default (2048 MB)", 0), ("4 GB (4096 MB)", 4096), ("6 GB (6144 MB)", 6144), ("8 GB (8192 MB)", 8192)):
            self.ram_combo.addItem(lbl, mb)
        of.addRow("Memory:", self.ram_combo)

        self.activate_cb = QCheckBox("Switch to this profile on Play tab immediately")
        self.activate_cb.setChecked(True)
        of.addRow("", self.activate_cb)
        layout.addWidget(opt_box)
        layout.addStretch()

        self._scroll.setWidget(body_widget)
        outer_layout.addWidget(self._scroll, stretch=1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        self.ok_btn = QPushButton("Create / Import Profile")
        self.ok_btn.clicked.connect(self._submit)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(self.ok_btn)
        outer_layout.addLayout(btn_row)

        self._sync_mode()

    def rescan_installations(self):
        self._detected_scanned = True
        self._detected = discover_external_installations(custom_sources=self._custom_sources)
        self.detected_list.clear()
        if not self._detected:
            self.detect_summary_lbl.setText(
                "No existing Minecraft launchers were auto-detected. Use 'Browse Folder...' below to import any custom folder."
            )
            self.select_all_detected_cb.setEnabled(False)
            self._add_expand_btn.setEnabled(False)
            self._add_collapse_btn.setEnabled(False)
            return
        self.select_all_detected_cb.setEnabled(True)
        self._add_expand_btn.setEnabled(True)
        self._add_collapse_btn.setEnabled(True)
        n_groups = len({str(e.get("source_app") or "Launcher") for e in self._detected})
        grp_txt = f" across {n_groups} launcher(s)" if n_groups > 1 else ""
        self.detect_summary_lbl.setText(
            f"Found {len(self._detected)} profile(s){grp_txt}. Check the ones you want to import:"
        )
        # Default unchecked in Add/Import so users choose explicitly without clobbering custom folder imports
        self.detected_list.set_entries(self._detected, check_default=False)
        self.select_all_detected_cb.blockSignals(True)
        self.select_all_detected_cb.setChecked(False)
        self.select_all_detected_cb.blockSignals(False)

    def _sync_mode(self):
        imp = self.mode_import_radio.isChecked()
        self.import_group.setVisible(imp)
        self.preset_combo.setVisible(not imp)
        self.preset_row_lbl.setVisible(not imp)
        self.ok_btn.setText("Import Profile" if imp else "Create Profile")
        if imp and self._auto_scan and not self._detected_scanned:
            self.rescan_installations()

    def _browse_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Minecraft, Modpack, Saves, or Mods Folder")
        if folder:
            self.dir_edit.setText(folder)
            self._scan_dir()

    def _scan_dir(self):
        raw = self.dir_edit.text().strip()
        if not raw:
            return
        info = analyze_import_directory(Path(raw))
        self._last_analysis = info
        if not info.get("exists"):
            self.summary_lbl.setText("Selected folder does not exist.")
            self.accident_box.setVisible(False)
            self.subprofiles_box.setVisible(False)
            return

        _populate_official_subprofiles_picker(self.subprofiles_box, self.subprofiles_list, info)

        if info.get("accidental_warning") and info.get("parent_candidate"):
            self.accident_lbl.setText(info["accidental_warning"])
            parent_name = Path(info["parent_candidate"]).name
            self.use_parent_btn.setText(f"Use Full Parent Folder ('{parent_name}') Instead")
            self.accident_box.setVisible(True)
        else:
            self.accident_box.setVisible(False)

        if not self.name_edit.text().strip():
            subs = info.get("official_profiles") or []
            if len(subs) <= 1:
                self.name_edit.setText(info.get("suggested_name") or "Imported Profile")

        self.cb_mods.setText(f"Mods ({info['mods_count']})")
        self.cb_mods.setChecked(info["mods_count"] > 0)
        self.cb_worlds.setText(f"Worlds ({info['worlds_count']})")
        self.cb_worlds.setChecked(info["worlds_count"] > 0)
        self.cb_rp.setText(f"Resource Packs ({info['resourcepacks_count']})")
        self.cb_rp.setChecked(info["resourcepacks_count"] > 0)
        self.cb_sp.setText(f"Shader Packs ({info['shaderpacks_count']})")
        self.cb_sp.setChecked(info["shaderpacks_count"] > 0)
        self.cb_cfg.setChecked(bool(info.get("has_config") or info.get("has_options_txt") or info.get("has_servers_dat")))
        self.cb_vers.setText(f"Versions ({len(info['versions_found'])})")
        self.cb_vers.setChecked(len(info["versions_found"]) > 0 and self.version_mode_combo.currentData() != "shared")

        extra = " | Non-standard layout auto-sorted" if info.get("has_nonstandard_layout") else ""
        sub_note = f"\nDetected {len(info.get('official_profiles') or [])} .minecraft profile directory(ies) below." if info.get("has_multiple_official_dirs") else ""
        self.summary_lbl.setText(
            f"Root: {info['resolved_root']}\n"
            f"Detected Loader: {info.get('detected_loader', 'none')} (MC {info.get('detected_mc_version') or 'Unknown'}){extra}{sub_note}"
        )

    def _switch_to_parent_candidate(self):
        if self._last_analysis and self._last_analysis.get("parent_candidate"):
            self.dir_edit.setText(self._last_analysis["parent_candidate"])
            self._scan_dir()

    def _submit(self):
        pname = self.name_edit.text().strip()
        cfg = load_launcher_config()
        ram_val = self.ram_combo.currentData() or None
        link_from = self.link_saves_combo.currentData() or None
        ver_mode = self.version_mode_combo.currentData() or "shared"
        share_v = (ver_mode == "shared")
        single_v = (ver_mode == "isolated_single")
        set_act = self.activate_cb.isChecked()

        if self.mode_import_radio.isChecked():
            checked_entries: list[dict] = []
            seen_paths: set[str] = set()
            for e in self.detected_list.get_checked_entries():
                ep = str(e.get("path") or "").strip()
                if ep and ep not in seen_paths:
                    seen_paths.add(ep)
                    checked_entries.append(e)
            if not self.subprofiles_box.isHidden():
                for e in self.subprofiles_list.get_checked_entries():
                    ep = str(e.get("path") or "").strip()
                    if ep and ep not in seen_paths:
                        seen_paths.add(ep)
                        checked_entries.append(e)

            raw = self.dir_edit.text().strip()
            mode = "organize" if self.style_org_radio.isChecked() else "in_place"

            if checked_entries:
                if len(checked_entries) == 1 and pname:
                    if pname in (cfg.get("profiles") or {}):
                        reply = QMessageBox.question(
                            self, "Profile Exists",
                            f"Profile '{pname}' already exists. Update/merge into it?",
                            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        )
                        if reply != QMessageBox.StandardButton.Yes:
                            return
                    checked_entries[0]["name"] = pname
                has_custom_scan = not self.subprofiles_box.isHidden()
                inc_flags = {
                    "mods": self.cb_mods.isChecked() if has_custom_scan else True,
                    "worlds": self.cb_worlds.isChecked() if has_custom_scan else True,
                    "resourcepacks": self.cb_rp.isChecked() if has_custom_scan else True,
                    "shaderpacks": self.cb_sp.isChecked() if has_custom_scan else True,
                    "config": self.cb_cfg.isChecked() if has_custom_scan else True,
                    "versions": self.cb_vers.isChecked() if has_custom_scan else True,
                }
                imported_names, warnings = _import_profile_entries_batch(
                    checked_entries,
                    mode=mode,
                    share_versions=share_v,
                    single_version_only=single_v,
                    link_saves_from=link_from,
                    auto_sort_loose=True,
                    ram_mb=ram_val,
                    set_active_first=set_act,
                    include_flags=inc_flags,
                    merge_existing=(len(checked_entries) == 1 and bool(pname)),
                )
                for wmsg in warnings:
                    QMessageBox.warning(self, "Import Warning", wmsg)
                if not imported_names:
                    return
                self.created_profile_name = imported_names[0]
                self.accept()
                return

            if not raw or not Path(raw).exists():
                QMessageBox.warning(self, "Selection Required", "Check at least one detected launcher profile or browse a valid folder to import.")
                return
            if not pname:
                pname = (self._last_analysis or {}).get("suggested_name") or Path(raw).name
            if not pname:
                QMessageBox.warning(self, "Name Required", "Please enter a profile name.")
                return
            if pname in (cfg.get("profiles") or {}):
                reply = QMessageBox.question(
                    self, "Profile Exists",
                    f"Profile '{pname}' already exists. Update/merge into it?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if reply != QMessageBox.StandardButton.Yes:
                    return
            try:
                import_profile_from_directory(
                    Path(raw),
                    pname,
                    mode=mode,
                    share_versions=share_v,
                    single_version_only=single_v,
                    link_saves_from=link_from,
                    auto_sort_loose=True,
                    set_active=set_act,
                    ram_mb=ram_val,
                    include_mods=self.cb_mods.isChecked(),
                    include_worlds=self.cb_worlds.isChecked(),
                    include_resourcepacks=self.cb_rp.isChecked(),
                    include_shaderpacks=self.cb_sp.isChecked(),
                    include_config=self.cb_cfg.isChecked(),
                    include_versions=self.cb_vers.isChecked(),
                )
            except Exception as e:
                QMessageBox.critical(self, "Import Failed", str(e))
                return
        else:
            if not pname:
                QMessageBox.warning(self, "Name Required", "Please enter a profile name.")
                return
            if pname in (cfg.get("profiles") or {}):
                reply = QMessageBox.question(
                    self, "Profile Exists",
                    f"Profile '{pname}' already exists. Update/merge into it?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if reply != QMessageBox.StandardButton.Yes:
                    return
            preset = self.preset_combo.currentData()
            pref_loader = "none" if preset == "vanilla" else None
            if preset == "modpack_6g" and not ram_val:
                ram_val = 6144
            if preset == "testing" and share_v:
                share_v = False
            profiles = cfg.get("profiles") or {}
            profiles[pname] = build_profile_dirs(
                pname,
                isolate_versions=not share_v,
                single_version_only=single_v,
                link_saves_mode="profile" if link_from else "isolated",
                link_saves_profile=link_from,
                preferred_loader=pref_loader,
                ram_mb=ram_val,
            )
            cfg["profiles"] = profiles
            if set_act:
                cfg["active_profile"] = pname
            save_launcher_config(cfg)
            ensure_profile_links(pname)

        self.created_profile_name = pname
        self.accept()



class VersionOptionsDialog(QDialog):
    def __init__(self, current_filters, show_downloaded_only, skip_verification, show_console, remember_version, hide_release_date, dev_mode=False, show_access_token=False, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Version Options")
        self.setFixedSize(360, 465)
        self.setStyleSheet(parent.styleSheet())
        layout = QVBoxLayout(self)
        
        self.filters = current_filters
        self.show_downloaded_only = show_downloaded_only
        self.skip_verification = skip_verification
        self.show_console = show_console
        self.show_access_token = show_access_token
        self.checkboxes = {}
        
        # Version types
        types = [("release", "Releases"), ("snapshot", "Snapshots"), ("old_beta", "Old Beta"), ("old_alpha", "Old Alpha")]
        for t_id, t_name in types:
            cb = QCheckBox(t_name)
            cb.setChecked(t_id in self.filters)
            layout.addWidget(cb)
            self.checkboxes[t_id] = cb
            
        layout.addSpacing(10)
        
        # Downloaded only
        self.downloaded_cb = QCheckBox("Show only downloaded versions")
        self.downloaded_cb.setChecked(self.show_downloaded_only)
        layout.addWidget(self.downloaded_cb)
        
        # Skip verification
        self.skip_verify_cb = QCheckBox("Skip verification for downloaded versions")
        self.skip_verify_cb.setChecked(self.skip_verification)
        layout.addWidget(self.skip_verify_cb)
        
        # Show Console
        self.show_console_cb = QCheckBox("Show Console Log")
        self.show_console_cb.setChecked(self.show_console)
        layout.addWidget(self.show_console_cb)

        # Show Access Token in Console Log (off by default)
        self.show_access_token_cb = QCheckBox("Show Access Token in Console Log")
        self.show_access_token_cb.setChecked(self.show_access_token)
        layout.addWidget(self.show_access_token_cb)
        
        # Remember Version
        self.remember_cb = QCheckBox("Remember last played version")
        self.remember_cb.setChecked(remember_version)
        layout.addWidget(self.remember_cb)

        # Hide Release Date
        self.hide_date_cb = QCheckBox("Hide release date in version list")
        self.hide_date_cb.setChecked(hide_release_date)
        layout.addWidget(self.hide_date_cb)

        # Source Mode (--source)
        self.dev_mode_cb = QCheckBox("Source Mode (--source: unpack readable assets && source)")
        self.dev_mode_cb.setChecked(dev_mode)
        layout.addWidget(self.dev_mode_cb)

        # Garbage Collect Logs Older Than setting
        config = load_launcher_config()
        log_row = QHBoxLayout()
        self.gc_delete_logs_cb = QCheckBox("Auto-delete logs older than:")
        self.gc_delete_logs_cb.setChecked(config.get("gc_delete_logs", True))
        self.gc_log_age_spin = QSpinBox()
        self.gc_log_age_spin.setRange(0, 9999)
        self.gc_log_age_spin.setValue(int(config.get("gc_log_max_age_value", 7)))
        self.gc_log_age_unit = QComboBox()
        self.gc_log_age_unit.addItems(["Minutes", "Hours", "Days"])
        self.gc_log_age_unit.setCurrentText(config.get("gc_log_max_age_unit", "Days"))
        self.gc_delete_logs_cb.toggled.connect(self.gc_log_age_spin.setEnabled)
        self.gc_delete_logs_cb.toggled.connect(self.gc_log_age_unit.setEnabled)
        self.gc_log_age_spin.setEnabled(self.gc_delete_logs_cb.isChecked())
        self.gc_log_age_unit.setEnabled(self.gc_delete_logs_cb.isChecked())
        log_row.addWidget(self.gc_delete_logs_cb)
        log_row.addWidget(self.gc_log_age_spin)
        log_row.addWidget(self.gc_log_age_unit)
        layout.addLayout(log_row)
        
        btn_layout = QHBoxLayout()
        note_lbl = QLabel("Manage Delete All Versions & Source Code under Profiles && Directories.")
        note_lbl.setWordWrap(True)
        note_lbl.setStyleSheet("color: gray; font-size: 11px;")
        layout.addWidget(note_lbl)

        ok_btn = QPushButton("Save")
        ok_btn.clicked.connect(self.accept)
        btn_layout.addStretch()
        btn_layout.addWidget(ok_btn)
        layout.addLayout(btn_layout)

    def get_selected_filters(self):
        return [t_id for t_id, cb in self.checkboxes.items() if cb.isChecked()]
        
    def get_downloaded_only(self):
        return self.downloaded_cb.isChecked()
        
    
    def get_hide_release_date(self):
        return self.hide_date_cb.isChecked()

    def get_skip_verification(self):
        return self.skip_verify_cb.isChecked()
        
    def get_show_console(self):
        return self.show_console_cb.isChecked()

    def get_show_access_token(self):
        return self.show_access_token_cb.isChecked()

    def get_remember_version(self):
        return self.remember_cb.isChecked()

    def get_dev_mode(self):
        return self.dev_mode_cb.isChecked()

    def get_log_gc_settings(self):
        return (
            self.gc_delete_logs_cb.isChecked(),
            self.gc_log_age_spin.value(),
            self.gc_log_age_unit.currentText()
        )



class AccountSwitchDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Switch Account")
        self.setFixedSize(350, 400)
        
        self.wants_new_account = False
        
        layout = QVBoxLayout()
        self.setLayout(layout)
        
        label = QLabel("Select an account:")
        label.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        layout.addWidget(label)
        
        border_col = "#3c3c3c" if get_effective_is_dark() else "#ccc"
        self.list_widget = QListWidget()
        self.list_widget.setStyleSheet(f"QListWidget::item {{ padding: 10px; border-bottom: 1px solid {border_col}; }} QListWidget::item:selected {{ background-color: #0078D7; color: white; }}")
        self.list_widget.setIconSize(QtCore.QSize(40, 40))
        layout.addWidget(self.list_widget)
        
        self.accounts = load_accounts()
        self.profiles = self.accounts.get("profiles", {})
        active_id = self.accounts.get("active_profile")
        
        for pid, pdata in self.profiles.items():
            name = pdata.get("mc_username", "Unknown Account")
            gt = pdata.get("xbox_gamertag", "")
            display = f"{name}"
            if gt and gt != name:
                display += f" ({gt})"
            
            item = QListWidgetItem(display)
            item.setData(Qt.ItemDataRole.UserRole, pid)
            if pid == active_id:
                item.setText(display + " (Active)")
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                
            import urllib.request
            p_cache = get_runtime_root_dir() / ".cache" / pid
            pic_path = p_cache / "gamerpic.png"
            url = pdata.get("xbox_gamerpic_url") or pdata.get("xbox_gamerpic")
            if url and not pic_path.exists():
                try:
                    p_cache.mkdir(parents=True, exist_ok=True)
                    urllib.request.urlretrieve(url, str(pic_path))
                except Exception:
                    pass
            if pic_path.exists():
                item.setIcon(QIcon(str(pic_path)))
                
            self.list_widget.addItem(item)
            
        btn_layout = QHBoxLayout()
        
        self.new_btn = QPushButton("Add New Account")
        self.new_btn.clicked.connect(self.add_new_account)
        btn_layout.addWidget(self.new_btn)
        
        self.remove_btn = QPushButton("Remove Selected")
        self.remove_btn.clicked.connect(self.remove_account)
        btn_layout.addWidget(self.remove_btn)
        
        layout.addLayout(btn_layout)
        
        self.select_btn = QPushButton("Select Account")
        self.select_btn.clicked.connect(self.select_account)
        layout.addWidget(self.select_btn)
        
    def add_new_account(self):
        self.wants_new_account = True
        self.accept()
        
    def remove_account(self):
        item = self.list_widget.currentItem()
        if not item: return
        pid = item.data(Qt.ItemDataRole.UserRole)
        
        if pid in self.profiles:
            del self.profiles[pid]
            # Delete cache
            import shutil
            import os
            cache_dir = str(_get_cache_root() / pid)
            if os.path.exists(cache_dir):
                try: shutil.rmtree(cache_dir, ignore_errors=True)
                except: pass
                
        if self.accounts.get("active_profile") == pid:
            if len(self.profiles) > 0:
                self.accounts["active_profile"] = list(self.profiles.keys())[0]
            else:
                self.accounts["active_profile"] = None
                
        save_accounts(self.accounts)
        self.accept()
        
    def select_account(self):
        item = self.list_widget.currentItem()
        if not item: return
        pid = item.data(Qt.ItemDataRole.UserRole)
        self.accounts["active_profile"] = pid
        save_accounts(self.accounts)
        self.accept()



class WindowsLinkedAccountsDialog(QDialog):
    """
    Dialog presented before login that displays all Microsoft accounts currently linked
    with Windows and asks whether the user wants to log in with one of them or proceed
    to the other login method.
    """
    def __init__(self, linked_accounts: List[Dict], parent=None, header_text: Optional[str] = None):
        super().__init__(parent)
        self.setWindowTitle("Microsoft Accounts Linked with Windows")
        self.setFixedSize(440, 360)

        self.linked_accounts = linked_accounts or []
        self.selected_account: Optional[Dict] = None
        self.use_other_method: bool = False

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        header_lbl = QLabel(
            header_text or (
                "The following Microsoft account(s) are currently linked with Windows.\n"
                "Would you like to log in with one of these accounts?"
            )
        )
        header_lbl.setWordWrap(True)
        header_lbl.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        layout.addWidget(header_lbl)

        border_col = "#3c3c3c" if get_effective_is_dark() else "#ccc"
        self.list_widget = QListWidget()
        self.list_widget.setStyleSheet(
            f"QListWidget::item {{ padding: 10px; border-bottom: 1px solid {border_col}; }} "
            "QListWidget::item:selected { background-color: #0078D7; color: white; }"
        )
        self.list_widget.setIconSize(QtCore.QSize(32, 32))
        self.list_widget.itemDoubleClicked.connect(lambda _: self.login_with_selected())
        layout.addWidget(self.list_widget, stretch=1)

        ms_icon_path = _get_themed_svg_path("xbox-black.svg", "xbox-white.svg")
        default_icon = _load_svg_icon(ms_icon_path) if os.path.exists(ms_icon_path) else QIcon()

        for acc in self.linked_accounts:
            email = acc.get("email", "")
            disp = acc.get("display_name", "")
            source = acc.get("source", "Windows Account")
            mc_name = acc.get("mc_username", "")
            gt = acc.get("xbox_gamertag", "")

            # Show Minecraft username or Xbox Gamertag first if known
            primary_name = mc_name or gt or disp
            if primary_name and primary_name.lower() != email.lower():
                line1 = f"{primary_name} ({email})"
            else:
                line1 = email

            details = [source]
            if mc_name and primary_name != mc_name:
                details.append(f"Minecraft: {mc_name}")
            elif gt and primary_name != gt and gt.lower() != email.lower():
                details.append(f"Xbox: {gt}")
            text = f"{line1}\n   [{' | '.join(details)}]"

            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, acc)

            pid = acc.get("cached_profile_id")
            pic_path = str(_get_cache_root() / pid / "gamerpic.png") if pid else ""
            if pic_path and os.path.exists(pic_path):
                item.setIcon(QIcon(pic_path))
            elif not default_icon.isNull():
                item.setIcon(default_icon)

            self.list_widget.addItem(item)

        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

        self.login_selected_btn = QPushButton("Yes, Login with Selected Account")
        self.login_selected_btn.setDefault(True)
        self.login_selected_btn.setFixedHeight(32)
        self.login_selected_btn.setStyleSheet("font-weight: bold;")
        self.login_selected_btn.clicked.connect(self.login_with_selected)
        layout.addWidget(self.login_selected_btn)

        bottom_row = QHBoxLayout()
        self.other_method_btn = QPushButton("No, Use Other Login Method")
        self.other_method_btn.setFixedHeight(30)
        self.other_method_btn.clicked.connect(self.proceed_other_method)
        bottom_row.addWidget(self.other_method_btn, stretch=1)

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setFixedHeight(30)
        self.cancel_btn.clicked.connect(self.reject)
        bottom_row.addWidget(self.cancel_btn)

        layout.addLayout(bottom_row)

    def login_with_selected(self):
        item = self.list_widget.currentItem()
        if not item and self.list_widget.count() > 0:
            item = self.list_widget.item(0)
        if not item:
            return
        self.selected_account = item.data(Qt.ItemDataRole.UserRole)
        self.use_other_method = False
        self.accept()

    def proceed_other_method(self):
        self.selected_account = None
        self.use_other_method = True
        self.accept()



class ModLoadersDialog(QDialog):
    """
    Unified Mod Loaders browser & installer.
    Top grid lists all supported loaders; clicking any loader displays compatible
    Minecraft versions on the left side and loader versions on the right side.
    """

    def __init__(self, parent=None, initial_mc_version: Optional[str] = None):
        super().__init__(parent)
        self.setWindowTitle("Mod Loaders - FastMCL")
        self.resize(900, 640)
        self.setMinimumSize(760, 520)

        self.initial_mc_version = initial_mc_version
        self.installed_version_id: Optional[str] = None
        self.select_on_finish = True

        self._loaders = download_mod_loaders.list_mod_loaders()
        self._loader_map = {item["id"]: item for item in self._loaders}
        self._active_loader_id: Optional[str] = None
        self._all_mc_versions: List[Dict] = []
        self._all_loader_versions: List[Dict] = []
        self._mc_req_seq = 0
        self._build_req_seq = 0
        self._mc_worker: Optional[_ModLoaderMCWorker] = None
        self._build_worker: Optional[_ModLoaderBuildsWorker] = None
        self._install_worker: Optional[_ModLoaderInstallWorker] = None
        self._worker_pool: List[QtCore.QThread] = []

        root = QVBoxLayout(self)
        root.setSpacing(10)

        # 1. Top Mod Loader Selector Grid
        loader_group = QGroupBox("Select Mod Loader")
        loader_vbox = QVBoxLayout(loader_group)
        grid = QGridLayout()
        grid.setSpacing(6)
        self.loader_buttons: Dict[str, QPushButton] = {}
        cols = 5
        for idx, info in enumerate(self._loaders):
            lid = info["id"]
            btn = QPushButton(info["name"])
            btn.setCheckable(True)
            btn.setToolTip(info["description"])
            color = info.get("color", "#888888")
            btn.setStyleSheet(
                f"QPushButton {{ border-left: 4px solid {color}; text-align: left; padding: 6px 10px; }}"
                f"QPushButton:checked {{ font-weight: bold; border-left: 6px solid {color}; }}"
            )
            btn.clicked.connect(lambda checked=False, k=lid: self.select_loader(k))
            self.loader_buttons[lid] = btn
            grid.addWidget(btn, idx // cols, idx % cols)
        loader_vbox.addLayout(grid)

        self.loader_desc_label = QLabel("Click any mod loader above to browse compatible Minecraft versions.")
        self.loader_desc_label.setWordWrap(True)
        loader_vbox.addWidget(self.loader_desc_label)
        root.addWidget(loader_group)

        # 2. Split Pane: Left = Minecraft Versions, Right = Mod Loader Versions
        self.splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Pane: Minecraft Versions
        left_panel = QGroupBox("1. Minecraft Versions")
        left_layout = QVBoxLayout(left_panel)
        left_controls = QHBoxLayout()
        self.mc_search_edit = QLineEdit()
        self.mc_search_edit.setPlaceholderText("Search Minecraft version...")
        self.mc_search_edit.textChanged.connect(self._filter_mc_versions)
        self.snapshots_cb = QCheckBox("Snapshots / Old")
        self.snapshots_cb.stateChanged.connect(lambda _s: self._reload_mc_versions(refresh=False))
        left_controls.addWidget(self.mc_search_edit, stretch=1)
        left_controls.addWidget(self.snapshots_cb)
        left_layout.addLayout(left_controls)

        self.mc_versions_list = QListWidget()
        self.mc_versions_list.currentItemChanged.connect(self._on_mc_version_selected)
        left_layout.addWidget(self.mc_versions_list, stretch=1)
        self.splitter.addWidget(left_panel)

        # Right Pane: Loader Versions for selected Minecraft version
        right_panel = QGroupBox("2. Mod Loader Versions")
        right_layout = QVBoxLayout(right_panel)
        right_controls = QHBoxLayout()
        self.loader_search_edit = QLineEdit()
        self.loader_search_edit.setPlaceholderText("Filter loader builds...")
        self.loader_search_edit.textChanged.connect(self._filter_loader_versions)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setToolTip("Refresh versions from official loader index")
        self.refresh_btn.clicked.connect(self._on_refresh_clicked)
        right_controls.addWidget(self.loader_search_edit, stretch=1)
        right_controls.addWidget(self.refresh_btn)
        right_layout.addLayout(right_controls)

        self.loader_versions_list = QListWidget()
        self.loader_versions_list.currentItemChanged.connect(lambda _cur, _prev: self._update_buttons())
        self.loader_versions_list.itemDoubleClicked.connect(lambda _item: self._start_install(select_after=True))
        right_layout.addWidget(self.loader_versions_list, stretch=1)

        # Optional Local File / Java Agent Bar (visible for Risugami's ModLoader & Java Agent)
        self.local_file_box = QGroupBox("Custom Mod / Java Agent File")
        lf_layout = QFormLayout(self.local_file_box)
        lf_row = QHBoxLayout()
        self.local_file_edit = QLineEdit()
        self.local_file_edit.setPlaceholderText("Select local .jar or .zip file...")
        self.local_file_edit.textChanged.connect(lambda _t: self._update_buttons())
        self.browse_local_btn = QPushButton("Browse...")
        self.browse_local_btn.clicked.connect(self._browse_local_file)
        lf_row.addWidget(self.local_file_edit, stretch=1)
        lf_row.addWidget(self.browse_local_btn)
        lf_layout.addRow("File:", lf_row)
        self.agent_args_edit = QLineEdit()
        self.agent_args_edit.setPlaceholderText("Optional Java Agent arguments (after '=')")
        lf_layout.addRow("Agent Args:", self.agent_args_edit)
        self.local_file_box.setVisible(False)
        right_layout.addWidget(self.local_file_box)

        self.splitter.addWidget(right_panel)
        self.splitter.setSizes([340, 520])
        root.addWidget(self.splitter, stretch=1)

        # 3. Bottom Progress & Actions
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        root.addWidget(self.progress_bar)

        self.status_label = QLabel("Select a Mod Loader to begin.")
        root.addWidget(self.status_label)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.install_btn = QPushButton("Install")
        self.install_btn.setDefault(True)
        self.install_btn.clicked.connect(lambda: self._start_install(select_after=True))
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.install_btn)
        btn_row.addWidget(self.close_btn)
        root.addLayout(btn_row)

        self._update_buttons()
        if self._loaders:
            self.select_loader(self._loaders[0]["id"])

    def _browse_local_file(self):
        fpath, _ = QFileDialog.getOpenFileName(
            self,
            "Select Mod / Java Agent Archive",
            "",
            "Java / Mod Archives (*.jar *.zip);;All Files (*)",
        )
        if fpath:
            self.local_file_edit.setText(fpath)

    def select_loader(self, loader_id: str, refresh: bool = False):
        loader_id = (loader_id or "").lower().strip()
        if loader_id not in self._loader_map:
            return
        self._active_loader_id = loader_id
        for lid, btn in self.loader_buttons.items():
            btn.setChecked(lid == loader_id)

        info = self._loader_map[loader_id]
        self.loader_desc_label.setText(f"{info['name']}: {info['description']}")
        requires_file = bool(info.get("requires_local_file"))
        self.local_file_box.setVisible(requires_file)
        if loader_id == "java_agent":
            self.local_file_box.setTitle("Java Agent (.jar) — Required")
            self.agent_args_edit.setVisible(True)
        elif loader_id == "risugami":
            self.local_file_box.setTitle("Local ModLoader (.zip/.jar) — Optional Override")
            self.agent_args_edit.setVisible(False)

        self.loader_versions_list.clear()
        self._all_loader_versions = []
        self._reload_mc_versions(refresh=refresh)

    def _on_refresh_clicked(self):
        if self._active_loader_id:
            self._reload_mc_versions(refresh=True)

    def _reload_mc_versions(self, refresh: bool = False):
        if not self._active_loader_id:
            return
        self._mc_req_seq += 1
        req_id = self._mc_req_seq
        loader_id = self._active_loader_id
        include_snaps = self.snapshots_cb.isChecked()

        self.mc_versions_list.clear()
        self.mc_versions_list.addItem(f"Loading compatible Minecraft versions for {self._loader_map[loader_id]['name']}...")
        self.mc_versions_list.item(0).setFlags(Qt.ItemFlag.NoItemFlags)
        self.loader_versions_list.clear()
        self.status_label.setText(f"Indexing {self._loader_map[loader_id]['name']} versions...")
        self._update_buttons()

        worker = _ModLoaderMCWorker(req_id, loader_id, include_snaps, refresh, self)
        self._mc_worker = worker
        worker.loaded.connect(self._on_mc_versions_loaded)
        self._track_and_start(worker)

    def _on_mc_versions_loaded(self, req_id: int, loader_id: str, items: list, err: str):
        if req_id != self._mc_req_seq or loader_id != self._active_loader_id:
            return
        self._all_mc_versions = items
        self._filter_mc_versions()
        if err:
            self.status_label.setText(f"Warning loading MC versions: {err}")
        elif items:
            self.status_label.setText(f"Loaded {len(items)} Minecraft versions for {self._loader_map[loader_id]['name']}.")
        else:
            self.status_label.setText(f"No versions returned for {self._loader_map[loader_id]['name']}.")

    def _filter_mc_versions(self):
        query = self.mc_search_edit.text().strip().lower()
        prev_item = self.mc_versions_list.currentItem()
        prev_id = prev_item.data(Qt.ItemDataRole.UserRole) if prev_item else None
        downloaded = set(get_downloaded_versions())

        self.mc_versions_list.blockSignals(True)
        self.mc_versions_list.clear()
        target_row = -1
        preferred = prev_id or self.initial_mc_version
        for entry in self._all_mc_versions:
            mc_id = str(entry.get("id") or "")
            if query and query not in mc_id.lower():
                continue
            v_type = entry.get("type", "release")
            label = mc_id
            if v_type != "release":
                label += f" ({v_type})"
            if mc_id in downloaded:
                label += " [Base Downloaded]"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, mc_id)
            self.mc_versions_list.addItem(item)
            if preferred and mc_id == preferred and target_row < 0:
                target_row = self.mc_versions_list.count() - 1
        self.mc_versions_list.blockSignals(False)

        if self.mc_versions_list.count() > 0:
            if target_row < 0:
                target_row = 0
            self.mc_versions_list.setCurrentRow(target_row)
            self._on_mc_version_selected(self.mc_versions_list.currentItem(), None)
        else:
            empty = QListWidgetItem("No matching Minecraft versions.")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.mc_versions_list.addItem(empty)
            self.loader_versions_list.clear()
        self._update_buttons()

    def _on_mc_version_selected(self, current, _previous):
        if not current:
            self.loader_versions_list.clear()
            self._update_buttons()
            return
        mc_ver = current.data(Qt.ItemDataRole.UserRole)
        if not mc_ver or not self._active_loader_id:
            self.loader_versions_list.clear()
            self._update_buttons()
            return

        self._build_req_seq += 1
        req_id = self._build_req_seq
        loader_id = self._active_loader_id

        self.loader_versions_list.clear()
        self.loader_versions_list.addItem(f"Loading {self._loader_map[loader_id]['name']} builds for Minecraft {mc_ver}...")
        self.loader_versions_list.item(0).setFlags(Qt.ItemFlag.NoItemFlags)
        self.status_label.setText(f"Fetching {self._loader_map[loader_id]['name']} versions for {mc_ver}...")
        self._update_buttons()

        worker = _ModLoaderBuildsWorker(req_id, loader_id, mc_ver, False, self)
        self._build_worker = worker
        worker.loaded.connect(self._on_loader_versions_loaded)
        self._track_and_start(worker)

    def _on_loader_versions_loaded(self, req_id: int, loader_id: str, mc_version: str, items: list, err: str):
        cur_mc = self.mc_versions_list.currentItem()
        cur_mc_id = cur_mc.data(Qt.ItemDataRole.UserRole) if cur_mc else None
        if req_id != self._build_req_seq or loader_id != self._active_loader_id or mc_version != cur_mc_id:
            return
        self._all_loader_versions = items
        self._filter_loader_versions()
        if err:
            self.status_label.setText(f"Warning: {err}")
        else:
            self.status_label.setText(
                f"Found {len(items)} {self._loader_map[loader_id]['name']} build(s) for Minecraft {mc_version}."
            )

    def _filter_loader_versions(self):
        query = self.loader_search_edit.text().strip().lower()
        self.loader_versions_list.clear()
        for entry in self._all_loader_versions:
            ver_str = str(entry.get("version") or entry.get("full_id") or "")
            tag = str(entry.get("tag") or "")
            display = f"{ver_str}  [{tag}]" if tag else ver_str
            if query and query not in display.lower():
                continue
            item = QListWidgetItem(display)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.loader_versions_list.addItem(item)

        if self.loader_versions_list.count() > 0:
            self.loader_versions_list.setCurrentRow(0)
        else:
            empty = QListWidgetItem("No loader builds available for this version.")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.loader_versions_list.addItem(empty)
        self._update_buttons()

    def _update_buttons(self):
        installing = bool(self._install_worker and self._install_worker.isRunning())
        cur_mc = self.mc_versions_list.currentItem()
        cur_build = self.loader_versions_list.currentItem()
        mc_ver = cur_mc.data(Qt.ItemDataRole.UserRole) if cur_mc else None
        build_entry = cur_build.data(Qt.ItemDataRole.UserRole) if cur_build else None

        can_install = bool(not installing and self._active_loader_id and mc_ver and isinstance(build_entry, dict))
        if can_install and self._active_loader_id == "java_agent":
            lf = self.local_file_edit.text().strip()
            can_install = bool(lf and Path(lf).is_file())

        self.install_btn.setEnabled(can_install)
        self.refresh_btn.setEnabled(not installing and bool(self._active_loader_id))
        self.close_btn.setEnabled(not installing)

    def _start_install(self, select_after: bool = True):
        cur_mc = self.mc_versions_list.currentItem()
        cur_build = self.loader_versions_list.currentItem()
        mc_ver = cur_mc.data(Qt.ItemDataRole.UserRole) if cur_mc else None
        build_entry = cur_build.data(Qt.ItemDataRole.UserRole) if cur_build else None
        if not self._active_loader_id or not mc_ver or not isinstance(build_entry, dict):
            return

        local_file = self.local_file_edit.text().strip() or None
        agent_args = self.agent_args_edit.text().strip() or None
        if self._active_loader_id == "java_agent" and (not local_file or not Path(local_file).is_file()):
            QMessageBox.warning(self, "Java Agent File Required", "Please select a valid Java Agent .jar file first.")
            return

        self.select_on_finish = select_after
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(5)
        self.status_label.setText(f"Installing {self._loader_map[self._active_loader_id]['name']} for Minecraft {mc_ver}...")

        worker = _ModLoaderInstallWorker(
            self._active_loader_id,
            mc_ver,
            build_entry,
            local_file=local_file,
            agent_args=agent_args,
            parent=self,
        )
        self._install_worker = worker
        worker.progress.connect(self._on_install_progress)
        worker.finished_install.connect(self._on_install_finished)
        self._update_buttons()
        self._track_and_start(worker)

    def _track_and_start(self, worker: QtCore.QThread):
        self._worker_pool.append(worker)
        worker.finished.connect(
            lambda w=worker: self._worker_pool.remove(w) if w in self._worker_pool else None
        )
        worker.start()

    def _wait_workers(self):
        for w in list(getattr(self, "_worker_pool", [])):
            try:
                if w.isRunning():
                    w.wait(5000)
            except Exception:
                pass

    def done(self, r: int):
        self._wait_workers()
        super().done(r)

    def closeEvent(self, event):
        self._wait_workers()
        super().closeEvent(event)

    def _on_install_progress(self, pct: int, msg: str):
        self.progress_bar.setValue(pct)
        self.status_label.setText(msg)

    def _on_install_finished(self, ok: bool, ver_id: str, msg: str):
        self._update_buttons()
        if ok:
            self.progress_bar.setValue(100)
            self.status_label.setText(msg)
            self.installed_version_id = ver_id
            QMessageBox.information(self, "Mod Loader Installed", f"{msg}\n\nInstalled version ID:\n{ver_id}")
            if self.select_on_finish:
                self.accept()
        else:
            self.progress_bar.setVisible(False)
            self.status_label.setText(f"Installation failed: {msg}")
            QMessageBox.critical(self, "Installation Failed", msg or "Unknown installation error.")



class _ModSearchWorker(QtCore.QThread):
    finished = QtCore.pyqtSignal(list, str)

    def __init__(self, query: str, mc_version: str = "", loader: str = ""):
        super().__init__()
        self.query = query
        self.mc_version = mc_version
        self.loader = loader

    def run(self):
        try:
            import download_mods

            hits = download_mods.search_modrinth_mods(
                self.query,
                mc_version=self.mc_version or None,
                loader=self.loader or None,
                limit=25,
            )
            self.finished.emit(hits, "")
        except Exception as e:
            self.finished.emit([], str(e))


class _ModDownloadWorker(QtCore.QThread):
    progress = QtCore.pyqtSignal(int, str)
    finished = QtCore.pyqtSignal(dict)

    def __init__(self, slugs: list[str], mc_version: str, loader: str, profile_name: str, install_deps: bool):
        super().__init__()
        self.slugs = slugs
        self.mc_version = mc_version
        self.loader = loader
        self.profile_name = profile_name
        self.install_deps = install_deps

    def run(self):
        import download_mods

        all_dl = []
        all_err = []
        for slug in self.slugs:
            res = download_mods.download_mod(
                slug,
                mc_version=self.mc_version or None,
                loader=self.loader or None,
                profile_name=self.profile_name,
                install_dependencies=self.install_deps,
                progress_callback=lambda p, m: self.progress.emit(int(p), str(m)),
            )
            all_dl.extend(res.get("downloaded") or [])
            all_err.extend(res.get("errors") or [])
        self.finished.emit({"downloaded": all_dl, "errors": all_err})


class DownloadModsDialog(QDialog):
    """Search and download mods (plus required dependencies) from Modrinth into a profile."""

    def __init__(self, profile_name: str, default_mc: str = "", default_loader: str = "", parent=None):
        super().__init__(parent)
        self.profile_name = profile_name or "Default"
        self.setWindowTitle(f"Download Mods (Modrinth) — {self.profile_name}")
        self.setMinimumSize(620, 480)
        self._search_worker = None
        self._dl_worker = None
        self._hits: list[dict] = []

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        filter_row = QHBoxLayout()
        self.query_edit = QLineEdit()
        self.query_edit.setPlaceholderText("Search Modrinth mods (e.g. sodium, iris, jei, create)...")
        self.query_edit.returnPressed.connect(self._on_search)

        self.mc_edit = QLineEdit(default_mc or "")
        self.mc_edit.setPlaceholderText("MC ver (e.g. 1.21.4)")
        self.mc_edit.setMaximumWidth(120)

        self.loader_combo = QComboBox()
        self.loader_combo.addItem("Any Loader", "")
        for lid, lname in (("fabric", "Fabric"), ("neoforge", "NeoForge"), ("forge", "Forge"), ("quilt", "Quilt")):
            self.loader_combo.addItem(lname, lid)
        if default_loader:
            idx = self.loader_combo.findData(str(default_loader).lower())
            if idx >= 0:
                self.loader_combo.setCurrentIndex(idx)

        self.search_btn = QPushButton("Search")
        self.search_btn.clicked.connect(self._on_search)

        filter_row.addWidget(self.query_edit, stretch=1)
        filter_row.addWidget(self.mc_edit)
        filter_row.addWidget(self.loader_combo)
        filter_row.addWidget(self.search_btn)
        layout.addLayout(filter_row)

        self.results_list = QListWidget()
        _enable_smooth_scroll(self.results_list)
        self.results_list.setSelectionMode(self.results_list.SelectionMode.ExtendedSelection)
        layout.addWidget(self.results_list, stretch=1)

        opts_row = QHBoxLayout()
        self.deps_cb = QCheckBox("Automatically download required dependencies")
        self.deps_cb.setChecked(True)
        opts_row.addWidget(self.deps_cb)
        opts_row.addStretch()
        self.status_lbl = QLabel("Enter a search query and click Search.")
        opts_row.addWidget(self.status_lbl)
        layout.addLayout(opts_row)

        self.prog_bar = QProgressBar()
        self.prog_bar.setVisible(False)
        layout.addWidget(self.prog_bar)

        btns = QHBoxLayout()
        btns.addStretch()
        self.download_btn = QPushButton("Download Selected Mod(s)")
        self.download_btn.setEnabled(False)
        self.download_btn.clicked.connect(self._on_download)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btns.addWidget(self.download_btn)
        btns.addWidget(close_btn)
        layout.addLayout(btns)

        self.results_list.itemSelectionChanged.connect(
            lambda: self.download_btn.setEnabled(bool(self.results_list.selectedItems()) and self._dl_worker is None)
        )

    def _on_search(self):
        q = self.query_edit.text().strip()
        self.search_btn.setEnabled(False)
        self.status_lbl.setText("Searching Modrinth...")
        self.results_list.clear()
        self._search_worker = _ModSearchWorker(q, self.mc_edit.text().strip(), str(self.loader_combo.currentData() or ""))
        self._search_worker.finished.connect(self._on_search_done)
        self._search_worker.start()

    def _on_search_done(self, hits: list, err: str):
        self.search_btn.setEnabled(True)
        self._search_worker = None
        if err:
            self.status_lbl.setText(f"Search error: {err}")
            return
        self._hits = hits or []
        for h in self._hits:
            it = QListWidgetItem(f"{h.get('title')} ({h.get('slug')}) — {int(h.get('downloads') or 0):,} downloads | {h.get('description', '')[:80]}")
            it.setData(Qt.ItemDataRole.UserRole, h.get("slug") or h.get("project_id"))
            self.results_list.addItem(it)
        self.status_lbl.setText(f"Found {len(self._hits)} mod(s).")

    def _on_download(self):
        slugs = [it.data(Qt.ItemDataRole.UserRole) for it in self.results_list.selectedItems() if it.data(Qt.ItemDataRole.UserRole)]
        if not slugs:
            return
        self.download_btn.setEnabled(False)
        self.search_btn.setEnabled(False)
        self.prog_bar.setVisible(True)
        self.prog_bar.setRange(0, 100)
        self.prog_bar.setValue(0)
        self.status_lbl.setText(f"Downloading {len(slugs)} mod(s)...")
        self._dl_worker = _ModDownloadWorker(
            slugs,
            self.mc_edit.text().strip(),
            str(self.loader_combo.currentData() or ""),
            self.profile_name,
            self.deps_cb.isChecked(),
        )
        self._dl_worker.progress.connect(lambda p, m: (self.prog_bar.setValue(p), self.status_lbl.setText(m)))
        self._dl_worker.finished.connect(self._on_download_done)
        self._dl_worker.start()

    def _on_download_done(self, res: dict):
        self._dl_worker = None
        self.search_btn.setEnabled(True)
        self.download_btn.setEnabled(bool(self.results_list.selectedItems()))
        dl = res.get("downloaded") or []
        errs = res.get("errors") or []
        self.prog_bar.setValue(100)
        self.status_lbl.setText(f"Installed {len(dl)} file(s)" + (f" ({len(errs)} error(s))" if errs else ""))
        if errs:
            QMessageBox.warning(self, "Mod Download Warnings", "\n".join(errs[:10]))
        elif dl:
            names = ", ".join(d.get("filename", "") for d in dl[:8])
            QMessageBox.information(self, "Mods Installed", f"Downloaded {len(dl)} mod file(s) to '{self.profile_name}':\n{names}")
