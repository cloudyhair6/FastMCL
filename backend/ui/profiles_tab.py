"""Profiles & Directories manager tab (Worlds, Mods, Versions, Import/Organise, Directory Links)."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Dict, List, Optional

from backend.ui._qt import Qt, QtGui, QtWidgets
QFont = QtGui.QFont
QAbstractItemView = QtWidgets.QAbstractItemView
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
QPushButton = QtWidgets.QPushButton
QRadioButton = QtWidgets.QRadioButton
QScrollArea = QtWidgets.QScrollArea
QSpinBox = QtWidgets.QSpinBox
QSplitter = QtWidgets.QSplitter
QStackedWidget = QtWidgets.QStackedWidget
QTabWidget = QtWidgets.QTabWidget
QVBoxLayout = QtWidgets.QVBoxLayout
QWidget = QtWidgets.QWidget

from config import LazyModule

download_mod_loaders = LazyModule("download_mod_loaders")

from backend.ui._compat import (
    LINKABLE_GAME_SUBFOLDERS,
    add_pending_install_items,
    analyze_import_directory,
    build_profile_dirs,
    delete_all_downloads,
    delete_source_folder,
    delete_version_files,
    discover_external_installations,
    duplicate_profile_in_config,
    enforce_single_version_for_profile,
    ensure_profile_links,
    format_latest_config_short_tag,
    get_dir,
    get_downloaded_latest_configs,
    get_downloaded_versions,
    get_pending_install_queue,
    get_profile_stats,
    get_runtime_root_dir,
    has_any_downloads,
    has_any_source,
    import_mods_to_profile,
    import_profile_from_directory,
    import_worlds_to_profile,
    inspect_profile_directory_links,
    load_launcher_config,
    make_install_queue_id,
    profile_context,
    remove_pending_install_items,
    rename_profile_in_config,
    save_launcher_config,
    save_pending_install_queue,
)
from backend.ui.dialogs import AddProfileDialog, DownloadModsDialog, _import_profile_entries_batch
from backend.ui.theme import _populate_version_mode_combo, _theme_tokens, get_effective_is_dark
from backend.ui.widgets import (
    GroupedInstallationsTree,
    _build_grouped_picker_controls,
    _enable_smooth_scroll,
    _populate_official_subprofiles_picker,
)
from backend.ui.workers import _SourceExtractWorker, collect_profile_installed_info, run_deletion_with_progress


class ProfilesManagerTab(QWidget):
    """
    Modern Profiles & Content workspace designed cleanly around player workflows:
    Install & Versions, Mods, Worlds, Folder Links & Storage, Import, and Source Code.
    """

    def __init__(self, launcher_gui: 'LauncherGUI'):
        super().__init__(launcher_gui)
        self.launcher_gui = launcher_gui
        self._is_loading = False
        self._last_analysis = None

        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(10, 10, 10, 10)
        root_layout.setSpacing(12)

        # Left column: Clean Profiles sidebar
        self.left_sidebar_card = QFrame()
        self.left_sidebar_card.setObjectName("profilesSidebarCard")
        self.left_sidebar_card.setMinimumWidth(230)
        self.left_sidebar_card.setMaximumWidth(275)
        left_v = QVBoxLayout(self.left_sidebar_card)
        left_v.setContentsMargins(10, 10, 10, 10)
        left_v.setSpacing(8)

        sb_hdr = QHBoxLayout()
        sb_title = QLabel("Profiles")
        sb_title.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self.new_prof_btn = QPushButton("+ New / Import")
        self.new_prof_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_prof_btn.setToolTip("Create a new profile or import from Official .minecraft / CurseForge / Modrinth")
        self.new_prof_btn.clicked.connect(self.open_add_profile_dialog)
        sb_hdr.addWidget(sb_title)
        sb_hdr.addStretch()
        sb_hdr.addWidget(self.new_prof_btn)
        left_v.addLayout(sb_hdr)

        self.profile_list = QListWidget()
        self.profile_list.setSpacing(2)
        self.profile_list.currentItemChanged.connect(self._on_list_profile_changed)
        self.profile_list.itemDoubleClicked.connect(lambda _it: self.activate_selected_profile())
        left_v.addWidget(self.profile_list, stretch=1)

        self.activate_btn = QPushButton("✓  Use This Profile on Play Tab")
        self.activate_btn.setMinimumHeight(30)
        self.activate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.activate_btn.clicked.connect(self.activate_selected_profile)
        left_v.addWidget(self.activate_btn)

        row_actions = QHBoxLayout()
        row_actions.setSpacing(6)
        self.dup_prof_btn = QPushButton("Duplicate")
        self.dup_prof_btn.clicked.connect(self.duplicate_selected_profile)
        self.rename_prof_btn = QPushButton("Rename")
        self.rename_prof_btn.clicked.connect(self.rename_selected_profile)
        self.del_prof_btn = QPushButton("Delete")
        self.del_prof_btn.clicked.connect(self.delete_selected_profile)
        for b in (self.dup_prof_btn, self.rename_prof_btn, self.del_prof_btn):
            row_actions.addWidget(b)
        left_v.addLayout(row_actions)

        self.wizard_btn = QPushButton("Launcher Import / Setup Wizard...")
        self.wizard_btn.setToolTip("Auto-detect Official .minecraft, CurseForge, Modrinth & Prism profiles or run initial setup")
        self.wizard_btn.clicked.connect(lambda: self.launcher_gui.open_first_time_setup_wizard())
        left_v.addWidget(self.wizard_btn)

        root_layout.addWidget(self.left_sidebar_card)

        # Right column: Profile Hero Header + Dedicated Sub-Tabs
        right_container = QWidget()
        right_outer = QVBoxLayout(right_container)
        right_outer.setContentsMargins(0, 0, 0, 0)
        right_outer.setSpacing(8)

        self.prof_hero_card = QFrame()
        self.prof_hero_card.setObjectName("profileHeroCard")
        hero_v = QVBoxLayout(self.prof_hero_card)
        hero_v.setContentsMargins(12, 10, 12, 10)
        hero_v.setSpacing(4)

        hero_top = QHBoxLayout()
        self.prof_title_lbl = QLabel("Default")
        self.prof_title_lbl.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        self.prof_mode_badge_lbl = QLabel("Shared Versions")
        self.prof_mode_badge_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.prof_open_root_btn = QPushButton("Open Profile Folder")
        self.prof_open_root_btn.clicked.connect(lambda: self._open_profile_folder("base"))
        hero_top.addWidget(self.prof_title_lbl)
        hero_top.addWidget(self.prof_mode_badge_lbl)
        hero_top.addStretch()
        hero_top.addWidget(self.prof_open_root_btn)
        hero_v.addLayout(hero_top)

        self.prof_summary_lbl = QLabel("Selected Profile: Default")
        self.prof_summary_lbl.setWordWrap(True)
        hero_v.addWidget(self.prof_summary_lbl)
        right_outer.addWidget(self.prof_hero_card)

        self.profile_subtabs = QTabWidget()
        self.versions_tab = self._build_versions_tab()
        self.mods_tab = self._build_mods_tab()
        self.worlds_tab = self._build_worlds_tab()
        self.dirs_tab = self._build_dirs_tab()
        self.import_tab = self._build_import_tab()
        self.source_tab = self._build_source_tab()

        # Order cleanly by what CurseForge/Modrinth/Official switchers reach for first
        self.profile_subtabs.addTab(self.versions_tab, "Install && Versions")
        self.profile_subtabs.addTab(self.mods_tab, "Mods")
        self.profile_subtabs.addTab(self.worlds_tab, "Worlds (Saves)")
        self.profile_subtabs.addTab(self.dirs_tab, "Folder Links && Storage")
        self.profile_subtabs.addTab(self.import_tab, "Import")
        if bool(getattr(self.launcher_gui, "dev_mode", False)):
            self.profile_subtabs.addTab(self.source_tab, "Source Code")
        self.profile_subtabs.currentChanged.connect(
            lambda _i: self.launcher_gui._flush_versions_browser_if_dirty()
            if hasattr(self.launcher_gui, "_flush_versions_browser_if_dirty")
            else None
        )
        right_outer.addWidget(self.profile_subtabs, stretch=1)

        root_layout.addWidget(right_container, stretch=1)
        self.apply_theme_styles(get_effective_is_dark())
        self.refresh_profiles()

    def apply_theme_styles(self, is_dark: bool):
        t = _theme_tokens(is_dark)
        if hasattr(self, "left_sidebar_card"):
            self.left_sidebar_card.setStyleSheet(
                f"QFrame#profilesSidebarCard {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 8px; }}"
            )
        if hasattr(self, "prof_hero_card"):
            self.prof_hero_card.setStyleSheet(
                f"QFrame#profileHeroCard {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 8px; }}"
            )
        if hasattr(self, "prof_summary_lbl"):
            self.prof_summary_lbl.setStyleSheet(f"color: {t['muted']}; font-size: 11px; border: none;")
        if hasattr(self, "prof_title_lbl"):
            self.prof_title_lbl.setStyleSheet(f"color: {t['text']}; border: none;")
        if hasattr(self, "prof_mode_badge_lbl"):
            self.prof_mode_badge_lbl.setStyleSheet(
                f"background: {t['chip_bg']}; color: {t['text']}; padding: 2px 8px; border-radius: 10px; border: none;"
            )
        if hasattr(self, "new_prof_btn"):
            self.new_prof_btn.setStyleSheet(
                f"QPushButton {{ background: {t['accent']}; color: #ffffff; font-weight: bold; padding: 4px 10px; border-radius: 5px; border: none; }}"
                f"QPushButton:hover {{ background: {t['accent_hover']}; }}"
            )
        if hasattr(self, "launch_selected_multi_btn"):
            self.launch_selected_multi_btn.setStyleSheet(
                f"QPushButton {{ background: {t['play_bg']}; color: #ffffff; font-weight: bold; padding: 7px 14px; border-radius: 6px; border: none; }}"
                f"QPushButton:hover {{ background: {t['play_hover']}; }}"
                f"QPushButton:disabled {{ background: {t['chip_bg']}; color: {t['muted']}; }}"
            )
        if hasattr(self, "save_links_btn"):
            self.save_links_btn.setStyleSheet(
                f"QPushButton {{ background: {t['accent']}; color: #ffffff; font-weight: bold; padding: 6px 14px; border-radius: 5px; border: none; }}"
                f"QPushButton:hover {{ background: {t['accent_hover']}; }}"
            )
        if hasattr(self, "version_mode_desc_lbl"):
            self.version_mode_desc_lbl.setStyleSheet(f"color: {t['muted']}; font-size: 11px;")
        if hasattr(self, "_sync_versions_subnav_styles"):
            self._sync_versions_subnav_styles()

    def _selected_profile_name(self) -> Optional[str]:
        item = self.profile_list.currentItem()
        if item:
            return item.data(Qt.ItemDataRole.UserRole) or item.text()
        cfg = load_launcher_config()
        return cfg.get("active_profile", "Default")

    def _build_worlds_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)

        link_banner = QFrame()
        link_banner.setObjectName("worldsLinkBanner")
        lb_h = QHBoxLayout(link_banner)
        lb_h.setContentsMargins(10, 8, 10, 8)
        self.worlds_link_status_lbl = QLabel("Worlds folder: Separate (this profile only)")
        self.worlds_link_status_lbl.setWordWrap(True)
        lb_h.addWidget(self.worlds_link_status_lbl, stretch=1)
        v.addWidget(link_banner)

        self.worlds_list_widget = QListWidget()
        _enable_smooth_scroll(self.worlds_list_widget)
        self.worlds_list_widget.itemDoubleClicked.connect(lambda _it: self._quick_play_selected_world())
        v.addWidget(self.worlds_list_widget, stretch=1)

        row_btns = QGridLayout()
        row_btns.setSpacing(6)
        imp_w_btn = QPushButton("+ Import World Folder...")
        imp_w_btn.clicked.connect(self._import_world_folders_prompt)
        imp_z_btn = QPushButton("+ Import World .zip...")
        imp_z_btn.clicked.connect(self._import_world_zip_prompt)
        qp_w_btn = QPushButton("▶ Play Selected World")
        qp_w_btn.clicked.connect(self._quick_play_selected_world)
        dup_w_btn = QPushButton("Backup / Duplicate")
        dup_w_btn.clicked.connect(self._duplicate_selected_world)
        open_w_btn = QPushButton("Open saves/")
        open_w_btn.clicked.connect(lambda: self._open_profile_folder("saves"))
        del_w_btn = QPushButton("Delete World")
        del_w_btn.clicked.connect(self._delete_selected_world)
        for i, b in enumerate((qp_w_btn, imp_w_btn, imp_z_btn, dup_w_btn, open_w_btn, del_w_btn)):
            row_btns.addWidget(b, i // 3, i % 3)
        v.addLayout(row_btns)

        link_box = QGroupBox("Quick World Sharing Across Profiles")
        lf = QFormLayout(link_box)
        l_row = QHBoxLayout()
        self.worlds_link_combo = QComboBox()
        self.worlds_link_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.worlds_link_combo.setMinimumContentsLength(12)
        apply_link_btn = QPushButton("Apply Link")
        apply_link_btn.clicked.connect(self._apply_quick_worlds_link)
        copy_srv_btn = QPushButton("Copy Server List (servers.dat)...")
        copy_srv_btn.clicked.connect(lambda: self._copy_config_file_from_profile("servers.dat"))
        l_row.addWidget(self.worlds_link_combo, stretch=1)
        l_row.addWidget(apply_link_btn)
        l_row.addWidget(copy_srv_btn)
        lf.addRow("Share Worlds From:", l_row)
        v.addWidget(link_box)
        return page

    def _build_mods_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)

        self.mods_link_banner_lbl = QLabel("")
        self.mods_link_banner_lbl.setWordWrap(True)
        self.mods_link_banner_lbl.setVisible(False)
        v.addWidget(self.mods_link_banner_lbl)

        pref_box = QGroupBox("Default Mod Loader && Version for This Profile")
        pf = QFormLayout(pref_box)
        r = QHBoxLayout()
        self.pref_loader_combo = QComboBox()
        self.pref_loader_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.pref_loader_combo.setMinimumContentsLength(10)
        self._populate_loader_combo(self.pref_loader_combo)
        self.pref_version_edit = QLineEdit()
        self.pref_version_edit.setPlaceholderText("Optional version ID (e.g. fabric-loader-0.16.9-1.20.1)")
        save_p_btn = QPushButton("Save Defaults")
        save_p_btn.clicked.connect(self._save_loader_defaults)
        r.addWidget(self.pref_loader_combo)
        r.addWidget(self.pref_version_edit, stretch=1)
        r.addWidget(save_p_btn)
        pf.addRow("Auto-Select:", r)
        v.addWidget(pref_box)

        self.mods_list_widget = QListWidget()
        _enable_smooth_scroll(self.mods_list_widget)
        self.mods_list_widget.itemDoubleClicked.connect(lambda _it: self._toggle_selected_mod())
        v.addWidget(self.mods_list_widget, stretch=1)

        m_btns = QGridLayout()
        m_btns.setSpacing(6)
        add_mod_btn = QPushButton("+ Add Mod .jar(s)...")
        add_mod_btn.clicked.connect(self._add_mods_to_profile)
        add_dir_btn = QPushButton("+ Import Mods Folder...")
        add_dir_btn.clicked.connect(self._import_mods_folder_prompt)
        tog_mod_btn = QPushButton("Enable / Disable")
        tog_mod_btn.clicked.connect(self._toggle_selected_mod)
        copy_mod_btn = QPushButton("Copy to Profile...")
        copy_mod_btn.clicked.connect(self._copy_selected_mod_to_profile)
        rem_mod_btn = QPushButton("Remove")
        rem_mod_btn.clicked.connect(self._remove_selected_mod)
        open_mod_btn = QPushButton("Open mods/")
        open_mod_btn.clicked.connect(lambda: self._open_profile_folder("mods"))
        self.download_mods_btn = QPushButton("Download Mods (Modrinth)...")
        self.download_mods_btn.setToolTip("Search and install mods + required dependencies directly from Modrinth")
        self.download_mods_btn.clicked.connect(self._open_download_mods_dialog)
        for i, b in enumerate((add_mod_btn, add_dir_btn, self.download_mods_btn, tog_mod_btn, copy_mod_btn, rem_mod_btn, open_mod_btn)):
            m_btns.addWidget(b, i // 3, i % 3)
        v.addLayout(m_btns)
        return page

    def _switch_versions_subpage(self, idx: int):
        if hasattr(self, "versions_sub_stack"):
            self.versions_sub_stack.setCurrentIndex(idx)
        self._sync_versions_subnav_styles()

    def _sync_versions_subnav_styles(self):
        if not hasattr(self, "versions_sub_btns") or not hasattr(self, "versions_sub_stack"):
            return
        cur = self.versions_sub_stack.currentIndex()
        t = _theme_tokens()
        for idx, btn in enumerate(self.versions_sub_btns):
            active = (idx == cur)
            btn.blockSignals(True)
            btn.setChecked(active)
            btn.blockSignals(False)
            if active:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {t['accent']}; color: #ffffff; font-weight: bold; padding: 6px 12px; border-radius: 6px; border: none; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {t['card_alt']}; color: {t['text']}; padding: 6px 12px; border-radius: 6px; border: 1px solid {t['border']}; }}"
                )

    def _build_versions_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)

        # Compact top Version Storage Mode strip
        iso_card = QFrame()
        iv_outer = QVBoxLayout(iso_card)
        iv_outer.setContentsMargins(0, 0, 0, 0)
        iv_outer.setSpacing(3)
        iv = QHBoxLayout()
        iv.setSpacing(6)
        mode_lbl = QLabel("Version Storage:")
        mode_lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.version_mode_combo = QComboBox()
        _populate_version_mode_combo(self.version_mode_combo)
        self.version_mode_combo.currentIndexChanged.connect(self._update_version_mode_description)
        save_iso_btn = QPushButton("Apply Mode")
        save_iso_btn.clicked.connect(self._apply_version_isolation_setting)
        iv.addWidget(mode_lbl)
        iv.addWidget(self.version_mode_combo, stretch=1)
        iv.addWidget(save_iso_btn)
        iv_outer.addLayout(iv)

        self.version_mode_desc_lbl = QLabel("")
        self.version_mode_desc_lbl.setWordWrap(True)
        iv_outer.addWidget(self.version_mode_desc_lbl)
        self._update_version_mode_description()
        v.addWidget(iso_card)

        # Clean segmented sub-navigation so Browse/Install, Installed, and Queue each get full screen height!
        sub_nav = QHBoxLayout()
        sub_nav.setSpacing(6)
        self.ver_nav_browse_btn = QPushButton("⬇  Browse && Install New")
        self.ver_nav_installed_btn = QPushButton("✓  Installed (0)")
        self.ver_nav_queue_btn = QPushButton("☰  Install Queue (0)")
        self.versions_sub_btns = (self.ver_nav_browse_btn, self.ver_nav_installed_btn, self.ver_nav_queue_btn)
        for idx, btn in enumerate(self.versions_sub_btns):
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, i=idx: self._switch_versions_subpage(i))
            sub_nav.addWidget(btn)
        sub_nav.addStretch()
        v.addLayout(sub_nav)

        self.versions_sub_stack = QStackedWidget()

        # Sub-page 0: Full-height Version & Mod Loader Browser
        browse_page = QWidget()
        bv = QVBoxLayout(browse_page)
        bv.setContentsMargins(0, 4, 0, 0)
        bv.setSpacing(8)
        bv.addWidget(self.launcher_gui.mod_loaders_group)

        self.versions_browser_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.versions_browser_splitter.addWidget(self.launcher_gui.left_versions_panel)
        self.versions_browser_splitter.addWidget(self.launcher_gui.right_loader_panel)
        self.versions_browser_splitter.setStretchFactor(0, 1)
        self.versions_browser_splitter.setStretchFactor(1, 1)
        self.launcher_gui.left_versions_panel.setMinimumHeight(230)
        self.launcher_gui.right_loader_panel.setMinimumHeight(230)
        bv.addWidget(self.versions_browser_splitter, stretch=1)

        multi_row = QHBoxLayout()
        multi_row.setSpacing(8)
        self.queue_selected_multi_btn = QPushButton("+ Add Selected to Queue")
        self.queue_selected_multi_btn.setMinimumHeight(34)
        self.queue_selected_multi_btn.setToolTip("Add selected versions to the Install Queue (run multiple together or inspect on Play tab)")
        self.queue_selected_multi_btn.clicked.connect(self._queue_selected_multi)
        self.launch_selected_multi_btn = QPushButton("▶  Install && Play Selected")
        self.launch_selected_multi_btn.setMinimumHeight(34)
        self.launch_selected_multi_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.launch_selected_multi_btn.setToolTip("Install the selected version (Java, Game JAR, Libraries, Assets & Loader) and launch Minecraft")
        self.launch_selected_multi_btn.clicked.connect(self._launch_install_selected_multi)
        multi_row.addWidget(self.queue_selected_multi_btn, stretch=1)
        multi_row.addWidget(self.launch_selected_multi_btn, stretch=2)
        bv.addLayout(multi_row)
        self.versions_sub_stack.addWidget(browse_page)

        # Sub-page 1: Installed Versions for This Profile (cleanly houses the single Delete All Versions button)
        inst_page = QWidget()
        dv = QVBoxLayout(inst_page)
        dv.setContentsMargins(0, 4, 0, 0)
        dv.setSpacing(8)

        self.versions_info_lbl = QLabel("")
        self.versions_info_lbl.setWordWrap(True)
        dv.addWidget(self.versions_info_lbl)

        self.versions_list_widget = QListWidget()
        _enable_smooth_scroll(self.versions_list_widget)
        self.versions_list_widget.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.versions_list_widget.itemDoubleClicked.connect(lambda _it: self._play_selected_profile_version())
        dv.addWidget(self.versions_list_widget, stretch=1)

        v_btns = QGridLayout()
        v_btns.setSpacing(6)
        play_ver_btn = QPushButton("▶ Play Selected Version")
        play_ver_btn.clicked.connect(self._play_selected_profile_version)
        copy_in_btn = QPushButton("Copy Version Into Profile...")
        copy_in_btn.clicked.connect(self._copy_version_into_profile)
        set_def_btn = QPushButton("Set as Profile Default")
        set_def_btn.clicked.connect(self._set_selected_version_default)
        open_ver_btn = QPushButton("Open versions/")
        open_ver_btn.clicked.connect(lambda: self._open_profile_folder("versions"))
        del_ver_btn = QPushButton("Delete Selected Version(s)")
        del_ver_btn.setStyleSheet("color: #f87171; font-weight: bold;")
        del_ver_btn.clicked.connect(self._delete_selected_profile_version)
        self.delete_all_versions_btn = QPushButton("Delete All Downloaded Versions")
        self.delete_all_versions_btn.setStyleSheet("color: #ef4444; font-weight: bold;")
        self.delete_all_versions_btn.setToolTip("Delete all downloaded Minecraft versions, assets, and libraries across storage")
        self.delete_all_versions_btn.clicked.connect(self._delete_all_downloads_clicked)
        for i, b in enumerate((play_ver_btn, copy_in_btn, set_def_btn, open_ver_btn, del_ver_btn, self.delete_all_versions_btn)):
            v_btns.addWidget(b, i // 3, i % 3)
        dv.addLayout(v_btns)
        self.versions_sub_stack.addWidget(inst_page)

        # Sub-page 2: Edit Install & Launch Queue
        queue_page = QWidget()
        qv = QVBoxLayout(queue_page)
        qv.setContentsMargins(0, 4, 0, 0)
        qv.setSpacing(8)
        self.versions_queue_group = QGroupBox("Queued Versions && Mod Loaders")
        qg_v = QVBoxLayout(self.versions_queue_group)
        qg_v.setSpacing(6)
        self.versions_queue_list = QListWidget()
        _enable_smooth_scroll(self.versions_queue_list)
        self.versions_queue_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        qg_v.addWidget(self.versions_queue_list, stretch=1)

        q_btns = QGridLayout()
        q_btns.setSpacing(6)
        q_tog_btn = QPushButton("Toggle Just Install / Launch && Install")
        q_tog_btn.clicked.connect(self._versions_queue_toggle_mode)
        q_prof_btn = QPushButton("Change Target Profile...")
        q_prof_btn.clicked.connect(self._versions_queue_change_profile)
        q_up_btn = QPushButton("Move Up")
        q_up_btn.clicked.connect(lambda: self._versions_queue_move(-1))
        q_dn_btn = QPushButton("Move Down")
        q_dn_btn.clicked.connect(lambda: self._versions_queue_move(1))
        q_rem_btn = QPushButton("Remove Selected")
        q_rem_btn.clicked.connect(self._versions_queue_remove)
        q_run_btn = QPushButton("▶ Run Queue Now")
        q_run_btn.clicked.connect(self._versions_queue_run)
        for i, b in enumerate((q_tog_btn, q_prof_btn, q_up_btn, q_dn_btn, q_rem_btn, q_run_btn)):
            q_btns.addWidget(b, i // 3, i % 3)
        qg_v.addLayout(q_btns)
        qv.addWidget(self.versions_queue_group, stretch=1)
        self.versions_sub_stack.addWidget(queue_page)

        v.addWidget(self.versions_sub_stack, stretch=1)
        self._switch_versions_subpage(0)
        return page

    def _build_import_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        _enable_smooth_scroll(scroll)
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)

        # Quick Auto-Detect Bar for CurseForge / Modrinth / Official Launcher / Prism / ATLauncher / GDLauncher
        quick_box = QGroupBox("Switching From Official Launcher, CurseForge, Modrinth, Prism, ATLauncher, or GDLauncher?")
        qh = QHBoxLayout(quick_box)
        quick_lbl = QLabel("Scan your PC automatically for existing Minecraft installations & modpacks:")
        quick_lbl.setWordWrap(True)
        scan_inline_btn = QPushButton("Auto-Detect Launchers Inline")
        scan_inline_btn.clicked.connect(self._scan_pc_launchers_inline)
        quick_wizard_btn = QPushButton("Open Setup Import Wizard...")
        quick_wizard_btn.clicked.connect(lambda: self.launcher_gui.open_first_time_setup_wizard())
        qh.addWidget(quick_lbl, stretch=1)
        qh.addWidget(scan_inline_btn)
        qh.addWidget(quick_wizard_btn)
        v.addWidget(quick_box)

        imp_box = QGroupBox("Or Import && Auto-Organise Any Custom Folder")
        iv = QVBoxLayout(imp_box)
        iv.setSpacing(6)

        path_row = QHBoxLayout()
        self.import_dir_edit = QLineEdit()
        self.import_dir_edit.setPlaceholderText("Any .minecraft, CurseForge/Modrinth folder, saves/, mods/, world, or backup...")
        self.import_browse_btn = QPushButton("Browse...")
        self.import_browse_btn.clicked.connect(self._browse_import_folder)
        self.import_scan_btn = QPushButton("Scan")
        self.import_scan_btn.clicked.connect(self._scan_import_folder)
        path_row.addWidget(self.import_dir_edit, stretch=1)
        path_row.addWidget(self.import_browse_btn)
        path_row.addWidget(self.import_scan_btn)
        iv.addLayout(path_row)

        self.import_accident_box = QFrame()
        self.import_accident_box.setFrameShape(QFrame.Shape.StyledPanel)
        ab_v = QVBoxLayout(self.import_accident_box)
        ab_v.setContentsMargins(8, 6, 8, 6)
        self.import_accident_lbl = QLabel("")
        self.import_accident_lbl.setWordWrap(True)
        self.import_accident_lbl.setStyleSheet("color: #d97706; font-weight: bold;")
        self.import_use_parent_btn = QPushButton("Use Full Parent Folder Instead")
        self.import_use_parent_btn.clicked.connect(self._switch_import_to_parent)
        ab_v.addWidget(self.import_accident_lbl)
        ab_v.addWidget(self.import_use_parent_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        self.import_accident_box.setVisible(False)
        iv.addWidget(self.import_accident_box)

        self.import_preview_lbl = QLabel("Pick any folder to automatically detect mods, worlds, resource packs, shaders, versions & layout.")
        self.import_preview_lbl.setWordWrap(True)
        iv.addWidget(self.import_preview_lbl)

        self.import_subprofiles_box = QGroupBox("Detected Launcher Profiles (Collapsible)")
        imp_spv = QVBoxLayout(self.import_subprofiles_box)
        imp_spv.setSpacing(4)
        self.import_subprofiles_list = GroupedInstallationsTree()
        self.import_subprofiles_list.setMinimumHeight(140)
        imp_sp_hdr, self.import_subprofiles_lbl, self.import_subprofiles_select_all_cb, _, _, _ = _build_grouped_picker_controls(
            "Check profiles to import or merge:",
            self.import_subprofiles_list,
        )
        self.import_subprofiles_select_all_cb.setChecked(True)
        imp_spv.addLayout(imp_sp_hdr)
        imp_spv.addWidget(self.import_subprofiles_list)
        self.import_subprofiles_box.setVisible(False)
        iv.addWidget(self.import_subprofiles_box)

        form = QFormLayout()
        tgt_row = QHBoxLayout()
        self.import_target_new = QRadioButton("New Profile:")
        self.import_target_cur = QRadioButton("Merge Into Selected")
        self.import_target_new.setChecked(True)
        self._imp_tgt_grp = QButtonGroup(self)
        self._imp_tgt_grp.addButton(self.import_target_new)
        self._imp_tgt_grp.addButton(self.import_target_cur)
        self.import_name_edit = QLineEdit()
        self.import_name_edit.setPlaceholderText("Auto-filled name...")
        tgt_row.addWidget(self.import_target_new)
        tgt_row.addWidget(self.import_name_edit, stretch=1)
        tgt_row.addWidget(self.import_target_cur)
        form.addRow("Destination:", tgt_row)

        self.import_mode_organize = QRadioButton("Copy && auto-organise into FastMCL folder (keeps originals safe)")
        self.import_mode_inplace = QRadioButton("Use chosen folder in-place && sort loose files")
        self.import_mode_organize.setChecked(True)
        self._imp_style_grp = QButtonGroup(self)
        self._imp_style_grp.addButton(self.import_mode_organize)
        self._imp_style_grp.addButton(self.import_mode_inplace)
        form.addRow("Safety:", self.import_mode_organize)
        form.addRow("", self.import_mode_inplace)

        self.import_version_mode_combo = QComboBox()
        _populate_version_mode_combo(self.import_version_mode_combo)
        self.import_autosort_cb = QCheckBox("Auto-sort loose .jar mods into mods/ && worlds into saves/")
        self.import_autosort_cb.setChecked(True)
        form.addRow("Versions Mode:", self.import_version_mode_combo)
        form.addRow("", self.import_autosort_cb)

        self.import_link_saves_combo = QComboBox()
        self.import_link_saves_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.import_link_saves_combo.setMinimumContentsLength(12)
        form.addRow("Link Worlds:", self.import_link_saves_combo)

        sel_grid = QGridLayout()
        self.imp_cb_mods = QCheckBox("Mods")
        self.imp_cb_worlds = QCheckBox("Worlds")
        self.imp_cb_rp = QCheckBox("Resource Packs")
        self.imp_cb_sp = QCheckBox("Shader Packs")
        self.imp_cb_cfg = QCheckBox("Configs && Settings")
        self.imp_cb_vers = QCheckBox("Versions")
        for cb in (self.imp_cb_mods, self.imp_cb_worlds, self.imp_cb_rp, self.imp_cb_sp, self.imp_cb_cfg, self.imp_cb_vers):
            cb.setChecked(True)
        sel_grid.addWidget(self.imp_cb_mods, 0, 0)
        sel_grid.addWidget(self.imp_cb_worlds, 0, 1)
        sel_grid.addWidget(self.imp_cb_cfg, 0, 2)
        sel_grid.addWidget(self.imp_cb_rp, 1, 0)
        sel_grid.addWidget(self.imp_cb_sp, 1, 1)
        sel_grid.addWidget(self.imp_cb_vers, 1, 2)
        form.addRow("Include:", sel_grid)
        iv.addLayout(form)

        self.import_go_btn = QPushButton("Import && Organise Folder")
        self.import_go_btn.clicked.connect(self._run_tab_import)
        iv.addWidget(self.import_go_btn)
        v.addWidget(imp_box)
        v.addStretch()
        scroll.setWidget(page)
        return scroll

    def _build_dirs_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        _enable_smooth_scroll(scroll)
        inner = QWidget()
        v = QVBoxLayout(inner)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(10)

        # 1. Clear Visual Connection Summary Card
        self.links_overview_card = QFrame()
        self.links_overview_card.setObjectName("linksOverviewCard")
        ov_v = QVBoxLayout(self.links_overview_card)
        ov_v.setContentsMargins(12, 10, 12, 10)
        ov_v.setSpacing(4)
        ov_title = QLabel("🔗  How This Profile's Folders Connect")
        ov_title.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        self.links_overview_lbl = QLabel(
            "Every folder below is separate for this profile by default. Switch any folder to 'Share with Another Profile' "
            "to keep worlds, mods, resource packs, or shaders live-synced across profiles (Game Engine files like Assets, Libraries & Java always stay shared automatically to save space)."
        )
        self.links_overview_lbl.setWordWrap(True)
        ov_v.addWidget(ov_title)
        ov_v.addWidget(self.links_overview_lbl)
        v.addWidget(self.links_overview_card)

        # 2. Unified Interactive Folder Links (Status + Path + Inline Picker + Open all in ONE place!)
        folders_box = QGroupBox("Profile Content Folders (Separate by Default — Click Dropdown to Share or Link)")
        fv = QVBoxLayout(folders_box)
        fv.setSpacing(8)

        self.dir_link_badges: Dict[str, tuple] = {}
        self.link_controls: Dict[str, tuple] = {}
        folder_meta = {
            "saves": ("Worlds (saves/)", "Your singleplayer save worlds"),
            "mods": ("Mods (mods/)", "Fabric / Forge / NeoForge / Quilt mod JARs"),
            "resourcepacks": ("Resource Packs", "Texture packs & audio resource packs"),
            "shaderpacks": ("Shader Packs", "Iris / OptiFine shaders"),
            "screenshots": ("Screenshots", "In-game F2 screenshots"),
            "source": ("Source Code", "Extracted Minecraft source (Source Mode)"),
        }

        for folder in LINKABLE_GAME_SUBFOLDERS:
            title_txt, desc_txt = folder_meta.get(folder, (folder, ""))
            card = QFrame()
            card.setObjectName("folderLinkRowCard")
            row_v = QVBoxLayout(card)
            row_v.setContentsMargins(10, 8, 10, 8)
            row_v.setSpacing(5)

            top_r = QHBoxLayout()
            top_r.setSpacing(8)
            name_lbl = QLabel(f"<b>{title_txt}</b> <span style='font-size:11px; opacity:0.75;'>— {desc_txt}</span>")
            badge_lbl = QLabel("Separate")
            badge_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            open_b = QPushButton("Open")
            open_b.setFixedWidth(56)
            open_b.clicked.connect(lambda _c=False, k=folder: self._open_profile_folder(k))
            top_r.addWidget(name_lbl, stretch=1)
            top_r.addWidget(badge_lbl)
            top_r.addWidget(open_b)
            row_v.addLayout(top_r)

            ctrl_r = QHBoxLayout()
            ctrl_r.setSpacing(6)
            mode_cb = QComboBox()
            mode_cb.addItem("Separate (Own folder)", "isolated")
            mode_cb.addItem("Link / Share with Profile", "profile")
            mode_cb.addItem("Custom Folder Path", "custom")
            target_cb = QComboBox()
            custom_edit = QLineEdit()
            custom_edit.setPlaceholderText("Custom folder path...")
            browse_btn = QPushButton("Browse...")
            browse_btn.clicked.connect(lambda _c=False, e=custom_edit: self._pick_dir_into(e))
            path_lbl = QLabel("")
            path_lbl.setWordWrap(True)
            path_lbl.setStyleSheet("font-size: 10px; opacity: 0.72;")

            def _sync_vis(idx=0, m=mode_cb, t=target_cb, c=custom_edit, b=browse_btn, p=path_lbl):
                md = m.currentData()
                t.setVisible(md == "profile")
                c.setVisible(md == "custom")
                b.setVisible(md == "custom")
                p.setVisible(md != "custom")

            mode_cb.currentIndexChanged.connect(_sync_vis)
            ctrl_r.addWidget(mode_cb)
            ctrl_r.addWidget(target_cb, stretch=1)
            ctrl_r.addWidget(custom_edit, stretch=1)
            ctrl_r.addWidget(browse_btn)
            ctrl_r.addWidget(path_lbl, stretch=2)
            row_v.addLayout(ctrl_r)

            self.dir_link_badges[folder] = (path_lbl, badge_lbl)
            self.link_controls[folder] = (mode_cb, target_cb, custom_edit, browse_btn, _sync_vis)
            fv.addWidget(card)

        save_row = QHBoxLayout()
        save_hint = QLabel("Tip: Changes take effect after clicking Save & Apply Folder Links.")
        save_hint.setStyleSheet("font-size: 11px; opacity: 0.75;")
        self.save_links_btn = QPushButton("Save && Apply Folder Links")
        self.save_links_btn.clicked.connect(self._save_dirs_and_links)
        save_row.addWidget(save_hint, stretch=1)
        save_row.addWidget(self.save_links_btn)
        fv.addLayout(save_row)
        v.addWidget(folders_box)

        # 3. Simple Game Memory & Settings Copy Card
        perf_box = QGroupBox("Game Memory (RAM) && Quick Settings Copy")
        pf = QFormLayout(perf_box)
        pf.setSpacing(8)
        ram_row = QHBoxLayout()
        ram_row.setSpacing(6)
        self.adv_ram_spin = QSpinBox()
        self.adv_ram_spin.setRange(0, 65536)
        self.adv_ram_spin.setSingleStep(512)
        self.adv_ram_spin.setSpecialValueText("Default (2048 MB)")
        self.adv_ram_spin.setSuffix(" MB")
        ram_row.addWidget(self.adv_ram_spin)
        for chip_lbl, mb_val in (("2 GB", 0), ("4 GB", 4096), ("6 GB", 6144), ("8 GB", 8192)):
            cb_btn = QPushButton(chip_lbl)
            cb_btn.setFixedWidth(48)
            cb_btn.clicked.connect(lambda _c=False, m=mb_val: self.adv_ram_spin.setValue(m))
            ram_row.addWidget(cb_btn)
        self.adv_jvm_edit = QLineEdit()
        self.adv_jvm_edit.setPlaceholderText("Optional JVM flags (e.g. -XX:+UseZGC)")
        ram_row.addWidget(self.adv_jvm_edit, stretch=1)
        pf.addRow("Memory & JVM:", ram_row)

        util_row = QHBoxLayout()
        copy_opt_btn = QPushButton("Copy options.txt (Keybinds/Video)...")
        copy_opt_btn.clicked.connect(lambda: self._copy_config_file_from_profile("options.txt"))
        copy_srv_btn = QPushButton("Copy servers.dat (Servers)...")
        copy_srv_btn.clicked.connect(lambda: self._copy_config_file_from_profile("servers.dat"))
        save_mem_btn = QPushButton("Save Settings")
        save_mem_btn.clicked.connect(self._save_dirs_and_links)
        util_row.addWidget(copy_opt_btn)
        util_row.addWidget(copy_srv_btn)
        util_row.addStretch()
        util_row.addWidget(save_mem_btn)
        pf.addRow("Settings:", util_row)
        v.addWidget(perf_box)

        # 4. Collapsible Advanced Shared Engine Cache & Manual Path Overrides
        self.adv_cache_toggle_btn = QPushButton("▸  Shared Engine Cache (Assets, Libraries, Java) && Advanced Path Overrides")
        self.adv_cache_toggle_btn.setCheckable(True)
        self.adv_cache_toggle_btn.setChecked(False)
        self.adv_cache_toggle_btn.setStyleSheet("text-align: left; padding: 6px 10px; font-weight: bold;")
        self.adv_cache_container = QWidget()
        self.adv_cache_container.setVisible(False)
        self.adv_cache_toggle_btn.toggled.connect(
            lambda checked: (
                self.adv_cache_container.setVisible(checked),
                self.adv_cache_toggle_btn.setText(
                    ("▾  " if checked else "▸  ")
                    + "Shared Engine Cache (Assets, Libraries, Java) && Advanced Path Overrides"
                ),
            )
        )
        v.addWidget(self.adv_cache_toggle_btn)

        adv_v = QVBoxLayout(self.adv_cache_container)
        adv_v.setContentsMargins(0, 4, 0, 0)
        adv_v.setSpacing(8)

        status_box = QGroupBox("Base, Versions && Shared Engine Storage Paths")
        sf = QFormLayout(status_box)
        for key, lbl, tip in (
            ("base", "Base (Game Dir):", "Root working directory for this profile"),
            ("versions", "Versions:", "Game JARs & mod loader JSONs"),
            ("assets", "Assets (Sounds/Textures):", "Vanilla textures & sounds (shared once)"),
            ("indexes", "Asset Indexes:", "Mojang asset index manifests"),
            ("libraries", "Libraries (JARs):", "Minecraft & mod loader libraries"),
            ("java", "Java Runtimes:", "Adoptium Java runtimes downloaded by launcher"),
        ):
            r = QHBoxLayout()
            path_lbl = QLabel("")
            path_lbl.setWordWrap(True)
            path_lbl.setToolTip(tip)
            badge_lbl = QLabel("Shared Engine Cache")
            badge_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            open_b = QPushButton("Open")
            open_b.setFixedWidth(55)
            open_b.clicked.connect(lambda _c=False, k=key: self._open_profile_folder(k))
            r.addWidget(path_lbl, stretch=1)
            r.addWidget(badge_lbl)
            r.addWidget(open_b)
            self.dir_link_badges[key] = (path_lbl, badge_lbl)
            sf.addRow(lbl, r)
        adv_v.addWidget(status_box)

        dirs_box = QGroupBox("Manual Directory Overrides (Power Users)")
        df = QFormLayout(dirs_box)
        self.adv_dir_inputs: Dict[str, QLineEdit] = {}
        for key, lbl in (
            ("base", "Base (Game Dir):"),
            ("versions", "Versions Override:"),
            ("saves", "Saves Override:"),
            ("assets", "Assets Cache:"),
            ("libraries", "Libraries Cache:"),
            ("indexes", "Indexes Cache:"),
            ("java", "Java Cache:"),
            ("source", "Source Override:"),
        ):
            r = QHBoxLayout()
            inp = QLineEdit()
            b = QPushButton("Browse...")
            b.clicked.connect(lambda _c=False, e=inp: self._pick_dir_into(e))
            r.addWidget(inp, stretch=1)
            r.addWidget(b)
            self.adv_dir_inputs[key] = inp
            df.addRow(lbl, r)

        adv_save_row = QHBoxLayout()
        auto_fill_btn = QPushButton("Auto-Fill Subfolders From Base")
        auto_fill_btn.clicked.connect(self._autofill_adv_subdirs)
        save_dirs_btn = QPushButton("Save Directories && Apply Links")
        save_dirs_btn.clicked.connect(self._save_dirs_and_links)
        adv_save_row.addWidget(auto_fill_btn)
        adv_save_row.addStretch()
        adv_save_row.addWidget(save_dirs_btn)
        df.addRow("", adv_save_row)
        adv_v.addWidget(dirs_box)
        v.addWidget(self.adv_cache_container)

        v.addStretch()
        scroll.setWidget(inner)
        return scroll

    def _build_source_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)

        src_box = QGroupBox("Minecraft Source Code && Decompiled Assets (Source Mode)")
        sv = QVBoxLayout(src_box)
        sv.setSpacing(6)

        self.source_info_lbl = QLabel("Source directory:")
        self.source_info_lbl.setWordWrap(True)
        sv.addWidget(self.source_info_lbl)

        row = QHBoxLayout()
        row.addWidget(QLabel("Downloaded Version:"))
        self.source_version_combo = QComboBox()
        self.source_version_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source_version_combo.setMinimumContentsLength(14)
        self.extract_source_btn = QPushButton("Extract / Decompile Source")
        self.extract_source_btn.clicked.connect(self._extract_selected_source)
        row.addWidget(self.source_version_combo, stretch=1)
        row.addWidget(self.extract_source_btn)
        sv.addLayout(row)

        self.source_extract_status_lbl = QLabel("Ready. Turn on Source Mode in Settings/Options to auto-extract during launch or extract here.")
        self.source_extract_status_lbl.setWordWrap(True)
        sv.addWidget(self.source_extract_status_lbl)
        v.addWidget(src_box)

        list_box = QGroupBox("Extracted Source Folders")
        lv = QVBoxLayout(list_box)
        self.source_folders_list = QListWidget()
        lv.addWidget(self.source_folders_list, stretch=1)
        btns = QHBoxLayout()
        open_src_btn = QPushButton("Open source/")
        open_src_btn.clicked.connect(lambda: self._open_profile_folder("source"))
        self.delete_source_btn = QPushButton("Delete Source Folder")
        self.delete_source_btn.setStyleSheet("color: #fb923c; font-weight: bold;")
        self.delete_source_btn.setToolTip("Delete extracted Source Code & unpacked dev-mode assets")
        self.delete_source_btn.clicked.connect(self._delete_source_folder_clicked)
        btns.addWidget(open_src_btn)
        btns.addStretch()
        btns.addWidget(self.delete_source_btn)
        lv.addLayout(btns)
        v.addWidget(list_box, stretch=1)
        return page

    def sync_dev_mode_tab(self):
        """Show the Source Code sub-tab iff Source Mode (dev_mode) is enabled."""
        if not hasattr(self, "profile_subtabs") or not hasattr(self, "source_tab"):
            return
        want = bool(getattr(self.launcher_gui, "dev_mode", False))
        idx = self.profile_subtabs.indexOf(self.source_tab)
        if want and idx < 0:
            self.profile_subtabs.addTab(self.source_tab, "Source Code")
        elif not want and idx >= 0:
            self.profile_subtabs.removeTab(idx)
        pname = self._selected_profile_name()
        if pname:
            self._refresh_source_tab(pname)

    def _refresh_source_tab(self, pname: str):
        any_src = has_any_source()
        if hasattr(self, "delete_source_btn"):
            self.delete_source_btn.setVisible(bool(any_src or getattr(self.launcher_gui, "dev_mode", False)))
        if hasattr(self, "delete_all_versions_btn"):
            self.delete_all_versions_btn.setEnabled(has_any_downloads() and len(getattr(self.launcher_gui, "running_instances", [])) == 0)

        if not hasattr(self, "source_version_combo"):
            return
        src_dir = get_dir("source", profile_name=pname)
        assets_dir = get_dir("assets", profile_name=pname)
        self.source_info_lbl.setText(f"Source directory: {src_dir}\nUnpacked assets directory: {assets_dir}")

        self.source_version_combo.clear()
        for vid in sorted(get_downloaded_versions(profile_name=pname)):
            self.source_version_combo.addItem(vid, vid)
        self.extract_source_btn.setEnabled(self.source_version_combo.count() > 0)

        self.source_folders_list.clear()
        if src_dir.exists():
            for child in sorted(src_dir.iterdir(), key=lambda x: x.name.lower()):
                if child.is_dir():
                    it = QListWidgetItem(f"{child.name} ({child})")
                    it.setData(Qt.ItemDataRole.UserRole, str(child))
                    self.source_folders_list.addItem(it)
        if self.source_folders_list.count() == 0:
            empty_it = QListWidgetItem("No extracted source code folders yet.")
            empty_it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.source_folders_list.addItem(empty_it)

    def _populate_loader_combo(self, cb: QComboBox):
        cb.clear()
        cb.addItem("Keep Current / Any", "")
        cb.addItem("No Mods (Vanilla)", "none")
        for info in getattr(self.launcher_gui, "_loaders", []):
            cb.addItem(info["name"], info["id"])

    def _pick_dir_into(self, edit: QLineEdit):
        folder = QFileDialog.getExistingDirectory(self, "Select Directory")
        if folder:
            edit.setText(folder.replace("\\", "/"))

    def refresh_profiles(self, select_name: str = None):
        self._is_loading = True
        try:
            config = load_launcher_config()
            profiles = config.get("profiles") or {"Default": build_profile_dirs("Default")}
            active = config.get("active_profile", "Default")
            target_sel = select_name or (self.profile_list.currentItem().data(Qt.ItemDataRole.UserRole) if self.profile_list.currentItem() else None) or active

            self.profile_list.clear()
            other_names = list(profiles.keys())

            for pname in profiles.keys():
                try:
                    stats = get_profile_stats(pname)
                    tags = []
                    if pname == active:
                        tags.append("Active")
                    if stats.get("preferred_loader") and stats["preferred_loader"] != "none":
                        tags.append(stats["preferred_loader"].capitalize())
                    if stats.get("worlds"):
                        tags.append(f"{len(stats['worlds'])}w")
                    if stats.get("active_mods"):
                        tags.append(f"{len(stats['active_mods'])}m")
                    if stats.get("versions"):
                        tags.append(f"{len(stats['versions'])}v")
                    suffix = f" [{' | '.join(tags)}]" if tags else ""
                except Exception:
                    suffix = " [Active]" if pname == active else ""
                item = QListWidgetItem(f"{pname}{suffix}")
                item.setData(Qt.ItemDataRole.UserRole, pname)
                self.profile_list.addItem(item)
                if pname == target_sel:
                    self.profile_list.setCurrentItem(item)

            if self.profile_list.currentRow() < 0 and self.profile_list.count() > 0:
                self.profile_list.setCurrentRow(0)

            self.import_link_saves_combo.blockSignals(True)
            self.import_link_saves_combo.clear()
            self.import_link_saves_combo.addItem("Keep Own Worlds (Isolated)", "")
            for n in other_names:
                self.import_link_saves_combo.addItem(f"Link Worlds from '{n}'", n)
            self.import_link_saves_combo.blockSignals(False)

            cur = self._selected_profile_name() or active
            self._load_profile_details(cur)
        finally:
            self._is_loading = False

    def _on_list_profile_changed(self, current, _prev):
        if self._is_loading or not current:
            return
        pname = current.data(Qt.ItemDataRole.UserRole) or current.text()
        self._load_profile_details(pname)

    def _load_profile_details(self, pname: str):
        self._is_loading = True
        try:
            config = load_launcher_config()
            profiles = config.get("profiles") or {}
            dirs = profiles.get(pname, {})
            if not isinstance(dirs, dict):
                dirs = {}
            stats = get_profile_stats(pname)

            link_desc = f"Linked -> {stats['saves_link_profile']}" if stats.get("saves_link_mode") == "profile" else ("Custom" if stats.get("saves_link_mode") == "custom" else "Separate")
            if stats.get("single_version_only"):
                vers_desc = "One version per profile"
            elif stats.get("isolate_versions"):
                vers_desc = "Separate (Multiple)"
            else:
                vers_desc = "Shared across profiles"

            active_p_cfg = config.get("active_profile", "Default")
            if hasattr(self, "prof_title_lbl"):
                ldr_label = stats.get("preferred_loader") or ""
                ldr_suffix = f"  •  {ldr_label.capitalize()}" if ldr_label and ldr_label != "none" else ""
                act_suffix = "  ● Active" if pname == active_p_cfg else ""
                self.prof_title_lbl.setText(f"{pname}{ldr_suffix}{act_suffix}")
            if hasattr(self, "prof_mode_badge_lbl"):
                self.prof_mode_badge_lbl.setText(vers_desc)
            self.prof_summary_lbl.setText(
                f"Folder: {stats['base_dir']}  •  "
                f"{len(stats['versions'])} version(s)  •  "
                f"{len(stats['worlds'])} world(s) ({link_desc})  •  "
                f"{len(stats['active_mods'])} active mod(s)"
            )

            # Worlds Tab
            self.worlds_link_status_lbl.setText(f"Current saves/ folder: {stats['saves_dir']} ({link_desc})")
            self.worlds_list_widget.clear()
            for w in stats.get("worlds") or []:
                it = QListWidgetItem(f"{w}" + (f" [Linked from {stats['saves_link_profile']}]" if stats.get("saves_link_profile") else ""))
                it.setData(Qt.ItemDataRole.UserRole, w)
                self.worlds_list_widget.addItem(it)

            self.worlds_link_combo.blockSignals(True)
            self.worlds_link_combo.clear()
            self.worlds_link_combo.addItem("Keep Own Worlds (Separate)", "")
            for n in profiles.keys():
                if n != pname:
                    self.worlds_link_combo.addItem(f"Link Worlds from '{n}'", n)
            sel_lp = stats.get("saves_link_profile") if stats.get("saves_link_mode") == "profile" else ""
            idx_w = self.worlds_link_combo.findData(sel_lp or "")
            if idx_w >= 0:
                self.worlds_link_combo.setCurrentIndex(idx_w)
            self.worlds_link_combo.blockSignals(False)

            # Mods Tab
            idx_pl = self.pref_loader_combo.findData(dirs.get("preferred_loader") or "")
            self.pref_loader_combo.setCurrentIndex(idx_pl if idx_pl >= 0 else 0)
            self.pref_version_edit.setText(str(dirs.get("preferred_version") or ""))
            self._refresh_mods_list(pname)
            if hasattr(self, "mods_link_banner_lbl"):
                mods_lmode = dirs.get("mods_link_mode", "isolated")
                mods_tprof = dirs.get("mods_link_profile")
                t_tok = _theme_tokens()
                if mods_lmode == "profile" and mods_tprof:
                    self.mods_link_banner_lbl.setText(f"🔗  Mods folder is linked live to '{mods_tprof}' — changes affect both profiles.")
                    self.mods_link_banner_lbl.setStyleSheet(
                        f"background: {t_tok['link_bg']}; color: {t_tok['link_fg']}; padding: 6px 10px; border-radius: 6px; font-weight: bold;"
                    )
                    self.mods_link_banner_lbl.setVisible(True)
                elif mods_lmode == "custom":
                    self.mods_link_banner_lbl.setText(f"📁  Mods folder points to custom path: {get_dir('mods', profile_name=pname)}")
                    self.mods_link_banner_lbl.setStyleSheet(
                        f"background: {t_tok['link_bg']}; color: {t_tok['link_fg']}; padding: 6px 10px; border-radius: 6px; font-weight: bold;"
                    )
                    self.mods_link_banner_lbl.setVisible(True)
                else:
                    self.mods_link_banner_lbl.setVisible(False)

            # Versions Tab
            v_mode_key = (
                "isolated_single"
                if stats.get("single_version_only")
                else ("isolated_multi" if stats.get("isolate_versions") else "shared")
            )
            idx_vm = self.version_mode_combo.findData(v_mode_key)
            self.version_mode_combo.blockSignals(True)
            if idx_vm >= 0:
                self.version_mode_combo.setCurrentIndex(idx_vm)
            self.version_mode_combo.blockSignals(False)
            self._update_version_mode_description()
            self._sync_version_browser_selection_mode(bool(stats.get("single_version_only")))

            if stats.get("single_version_only"):
                storage_desc = "one-version-only profile storage"
            elif stats.get("isolate_versions"):
                storage_desc = "profile-only storage (multiple versions)"
            else:
                storage_desc = "shared versions storage"
            self.versions_info_lbl.setText(
                f"Showing {len(stats['versions'])} downloaded version(s) in {storage_desc}: "
                f"{get_dir('versions', profile_name=pname)}"
            )
            self._refresh_versions_list(pname, bool(stats.get("isolate_versions")))
            if hasattr(self, "ver_nav_installed_btn"):
                self.ver_nav_installed_btn.setText(f"✓  Installed ({len(stats['versions'])})")

            # Directories & Links Tab (automatic path/link inspection + visual summary!)
            link_infos = inspect_profile_directory_links(pname)
            t_tok = _theme_tokens()
            linked_out_desc = []
            shared_by_desc = []
            isolated_cnt = 0
            for linfo in link_infos:
                st = linfo["status"]
                if linfo.get("category") == "profile_content":
                    if st in ("linked_profile", "linked_custom", "os_symlink", "os_junction", "mirror_sync"):
                        target_lbl = dirs.get(f"{linfo['key']}_link_profile") or "Custom Folder"
                        linked_out_desc.append(f"{linfo['label']} → {target_lbl}")
                    elif st == "shared_with_others":
                        shared_by_desc.append(f"{linfo['label']} (shared by {', '.join(linfo.get('shared_by') or [])})")
                    else:
                        isolated_cnt += 1
                pair = self.dir_link_badges.get(linfo["key"])
                if not pair:
                    continue
                path_lbl, badge_lbl = pair
                path_lbl.setText(linfo["resolved"])
                badge_lbl.setText(linfo["badge"])
                if st in ("linked_profile", "linked_custom", "os_symlink", "os_junction", "mirror_sync"):
                    badge_lbl.setStyleSheet(
                        f"background: {t_tok['link_bg']}; color: {t_tok['link_fg']}; padding: 2px 8px; border-radius: 9px; font-weight: bold;"
                    )
                elif st in ("shared_with_others", "shared_engine"):
                    badge_lbl.setStyleSheet(
                        f"background: {t_tok['success_bg']}; color: {t_tok['success']}; padding: 2px 8px; border-radius: 9px; font-weight: bold;"
                    )
                else:
                    badge_lbl.setStyleSheet(
                        f"background: {t_tok['chip_bg']}; color: {t_tok['muted']}; padding: 2px 8px; border-radius: 9px; font-weight: bold;"
                    )

            if hasattr(self, "links_overview_lbl"):
                ov_parts = [f"<b>{isolated_cnt} separate folder(s)</b> (private to '{pname}')"]
                if linked_out_desc:
                    ov_parts.append(f"<b>Linked Out ({len(linked_out_desc)}):</b> " + " • ".join(linked_out_desc))
                if shared_by_desc:
                    ov_parts.append(f"<b>Shared by Others ({len(shared_by_desc)}):</b> " + " • ".join(shared_by_desc))
                self.links_overview_lbl.setText(
                    " • ".join(ov_parts)
                    + "<br><span style='font-size:11px;'>Heavy Game Engine files (Assets, Libraries, Java) stay shared once automatically to save disk space.</span>"
                )

            self.adv_ram_spin.setValue(int(dirs.get("ram_mb") or 0))
            self.adv_jvm_edit.setText(str(dirs.get("jvm_args") or ""))
            for folder, (mode_cb, target_cb, custom_edit, _b, sync_fn) in self.link_controls.items():
                target_cb.clear()
                for n in profiles.keys():
                    if n != pname:
                        target_cb.addItem(n, n)
                lmode = dirs.get(f"{folder}_link_mode", "isolated")
                mi = mode_cb.findData(lmode)
                mode_cb.setCurrentIndex(mi if mi >= 0 else 0)
                tprof = dirs.get(f"{folder}_link_profile") or ""
                ti = target_cb.findData(tprof)
                if ti >= 0:
                    target_cb.setCurrentIndex(ti)
                custom_edit.setText(str(dirs.get(folder) or ""))
                sync_fn()

            for k, inp in self.adv_dir_inputs.items():
                inp.setText(str(dirs.get(k) or ""))

            # Source tab & storage maintenance buttons
            self._refresh_source_tab(pname)
            self.refresh_versions_queue()
            if hasattr(self.launcher_gui, "_refresh_browser_for_profile"):
                self.launcher_gui._refresh_browser_for_profile(pname)
        finally:
            self._is_loading = False

    def _open_download_mods_dialog(self):
        pname = self._selected_profile_name()
        if not pname:
            return
        stats = get_profile_stats(pname)
        def_ldr = str(stats.get("preferred_loader") or "").lower()
        def_mc = ""
        pref_v = str(stats.get("preferred_version") or "")
        if pref_v:
            try:
                _lid, mc_v, _b = download_mod_loaders.detect_version_loader(pref_v, None)
                def_mc = mc_v or ""
            except Exception:
                pass
        dlg = DownloadModsDialog(pname, default_mc=def_mc, default_loader=def_ldr, parent=self)
        dlg.exec()
        self._load_profile_details(pname)

    def _refresh_mods_list(self, pname: str):
        self.mods_list_widget.clear()
        mods_dir = get_dir("mods", profile_name=pname)
        if not mods_dir.exists():
            return
        from utils import _inspect_jar_mod_hint
        for p in sorted(mods_dir.iterdir(), key=lambda x: x.name.lower()):
            if p.is_file() and (p.suffix.lower() in (".jar", ".zip") or p.name.lower().endswith(".jar.disabled")):
                disabled = p.name.lower().endswith(".disabled")
                hint = _inspect_jar_mod_hint(p) if p.suffix.lower() == ".jar" else None
                hint_str = f" [{hint.capitalize()}]" if hint else ""
                label = f"{'[Disabled] ' if disabled else ''}{p.name}{hint_str}"
                it = QListWidgetItem(label)
                it.setData(Qt.ItemDataRole.UserRole, str(p))
                self.mods_list_widget.addItem(it)

    def _refresh_versions_list(self, pname: str, is_isolated: bool):
        self.versions_list_widget.clear()
        info = collect_profile_installed_info(pname)
        by_id = info.get("by_id") or {}
        vers = sorted(by_id.keys())
        dyn_tags: Dict[str, list[str]] = {}
        raw_dl = set(get_downloaded_versions(profile_name=pname))
        for cfg_entry in get_downloaded_latest_configs(profile_name=pname, downloaded_versions=raw_dl):
            rver = str(cfg_entry.get("resolved_version") or "")
            if rver:
                dyn_tags.setdefault(rver, []).append(format_latest_config_short_tag(cfg_entry))
        loader_names = {item["id"]: item["name"] for item in getattr(self.launcher_gui, "_loaders", [])}
        prof_v_dir = get_dir("base", profile_name=pname) / "versions"
        for vid in vers:
            is_local = (prof_v_dir / vid).is_dir() or (prof_v_dir / f"{vid}.json").is_file()
            tag = "Profile-Only" if (is_isolated or is_local) else "Shared"
            lid, _mc, _b = by_id.get(vid) or download_mod_loaders.detect_version_loader(vid, None)
            ldr_tag = "Vanilla" if lid == "none" else (loader_names.get(lid) or lid.replace("_", " ").title())
            cfg_parts = dyn_tags.get(vid) or []
            meta_parts = [ldr_tag] + cfg_parts + [tag]
            it = QListWidgetItem(f"{vid} ({' | '.join(meta_parts)})")
            it.setData(Qt.ItemDataRole.UserRole, vid)
            self.versions_list_widget.addItem(it)

    # --- Worlds Tab Actions ---
    def _import_world_folders_prompt(self):
        pname = self._selected_profile_name()
        if not pname:
            return
        folder = QFileDialog.getExistingDirectory(self, "Select World Folder or saves/ Folder to Import")
        if not folder:
            return
        imported = import_worlds_to_profile([Path(folder)], pname)
        if not imported:
            QMessageBox.information(self, "No Worlds Found", "No folders containing level.dat were found in that directory.")
            return
        self._sync_launcher_after_profile_change(pname)
        QMessageBox.information(self, "Worlds Imported", f"Imported {len(imported)} world(s): {', '.join(imported)}")

    def _import_world_zip_prompt(self):
        pname = self._selected_profile_name()
        if not pname:
            return
        files, _ = QFileDialog.getOpenFileNames(self, "Select World .zip Archive(s)", "", "Zip Archives (*.zip);;All Files (*)")
        if not files:
            return
        imported = import_worlds_to_profile([Path(f) for f in files], pname)
        if not imported:
            QMessageBox.information(self, "No Worlds Found", "No level.dat world folder found inside selected zip(s).")
            return
        self._sync_launcher_after_profile_change(pname)
        QMessageBox.information(self, "Worlds Imported", f"Imported {len(imported)} world(s): {', '.join(imported)}")

    def _quick_play_selected_world(self):
        pname = self._selected_profile_name()
        it = self.worlds_list_widget.currentItem()
        if not pname or not it:
            return
        w_name = it.data(Qt.ItemDataRole.UserRole)
        self.launcher_gui.quick_play_profile_target(pname, "singleplayer", w_name)

    def _duplicate_selected_world(self):
        pname = self._selected_profile_name()
        it = self.worlds_list_widget.currentItem()
        if not pname or not it:
            return
        w_name = it.data(Qt.ItemDataRole.UserRole)
        saves_dir = get_dir("saves", profile_name=pname)
        src = saves_dir / w_name
        if not src.is_dir():
            return
        import shutil
        dst = saves_dir / f"{w_name}_backup"
        idx = 2
        while dst.exists():
            dst = saves_dir / f"{w_name}_backup_{idx}"
            idx += 1
        shutil.copytree(str(src), str(dst))
        self._sync_launcher_after_profile_change(pname)

    def _delete_selected_world(self):
        pname = self._selected_profile_name()
        it = self.worlds_list_widget.currentItem()
        if not pname or not it:
            return
        w_name = it.data(Qt.ItemDataRole.UserRole)
        target = get_dir("saves", profile_name=pname) / w_name
        if not target.exists():
            return
        reply = QMessageBox.question(
            self, "Delete World",
            f"Permanently delete world '{w_name}' from {target.parent}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        import shutil
        shutil.rmtree(str(target), ignore_errors=True)
        self._sync_launcher_after_profile_change(pname)

    def _apply_quick_worlds_link(self):
        pname = self._selected_profile_name()
        if not pname:
            return
        config = load_launcher_config()
        profiles = config.get("profiles") or {}
        cur = dict(profiles.get(pname) or build_profile_dirs(pname))
        link_prof = self.worlds_link_combo.currentData() or ""
        base_str = str(cur.get("base") or "minecraft_downloads").rstrip("/\\")
        if link_prof and link_prof != pname:
            cur["saves_link_mode"] = "profile"
            cur["saves_link_profile"] = link_prof
        else:
            cur["saves_link_mode"] = "isolated"
            cur.pop("saves_link_profile", None)
            cur["saves"] = f"{base_str}/saves"
        profiles[pname] = cur
        config["profiles"] = profiles
        save_launcher_config(config)
        ensure_profile_links(pname)
        self._sync_launcher_after_profile_change(pname)

    # --- Mods Tab Actions ---
    def _save_loader_defaults(self):
        pname = self._selected_profile_name()
        if not pname:
            return
        config = load_launcher_config()
        profiles = config.get("profiles") or {}
        cur = dict(profiles.get(pname) or build_profile_dirs(pname))
        pref_l = self.pref_loader_combo.currentData()
        if pref_l:
            cur["preferred_loader"] = pref_l
        else:
            cur.pop("preferred_loader", None)
        pref_v = self.pref_version_edit.text().strip()
        if pref_v:
            cur["preferred_version"] = pref_v
        else:
            cur.pop("preferred_version", None)
        profiles[pname] = cur
        config["profiles"] = profiles
        save_launcher_config(config)
        self._sync_launcher_after_profile_change(pname)

    def _add_mods_to_profile(self):
        pname = self._selected_profile_name()
        if not pname:
            return
        files, _ = QFileDialog.getOpenFileNames(self, "Select Mod Archives", "", "Mod Archives (*.jar *.zip);;All Files (*)")
        if not files:
            return
        imported, _hints = import_mods_to_profile([Path(f) for f in files], pname)
        self._load_profile_details(pname)
        self.refresh_profiles(pname)
        self.launcher_gui.refresh_profile_cards()

    def _import_mods_folder_prompt(self):
        pname = self._selected_profile_name()
        if not pname:
            return
        folder = QFileDialog.getExistingDirectory(self, "Select Folder Containing Mods")
        if not folder:
            return
        imported, _hints = import_mods_to_profile([Path(folder)], pname)
        if not imported:
            QMessageBox.information(self, "No Mods Found", "No .jar mods found in the chosen directory.")
            return
        self._load_profile_details(pname)
        self.refresh_profiles(pname)
        self.launcher_gui.refresh_profile_cards()
        QMessageBox.information(self, "Mods Imported", f"Imported {len(imported)} mod file(s) into '{pname}'.")

    def _toggle_selected_mod(self):
        it = self.mods_list_widget.currentItem()
        if not it:
            return
        p = Path(it.data(Qt.ItemDataRole.UserRole))
        if not p.exists():
            return
        if p.name.lower().endswith(".disabled"):
            new_p = p.with_name(p.name[:-9])
        else:
            new_p = p.with_name(p.name + ".disabled")
        p.rename(new_p)
        pname = self._selected_profile_name()
        self._load_profile_details(pname)
        self.refresh_profiles(pname)
        self.launcher_gui.refresh_profile_cards()

    def _copy_selected_mod_to_profile(self):
        pname = self._selected_profile_name()
        it = self.mods_list_widget.currentItem()
        if not pname or not it:
            return
        config = load_launcher_config()
        others = [k for k in (config.get("profiles") or {}).keys() if k != pname]
        if not others:
            QMessageBox.information(self, "No Other Profile", "Create another profile first.")
            return
        dst_p, ok = QInputDialog.getItem(self, "Copy Mod", "Copy mod to profile:", others, 0, False)
        if not ok or not dst_p:
            return
        src = Path(it.data(Qt.ItemDataRole.UserRole))
        if src.is_file():
            import_mods_to_profile([src], dst_p)
            self.refresh_profiles(pname)
            self.launcher_gui.refresh_profile_cards()

    def _remove_selected_mod(self):
        it = self.mods_list_widget.currentItem()
        if not it:
            return
        p = Path(it.data(Qt.ItemDataRole.UserRole))
        if p.exists():
            p.unlink()
        pname = self._selected_profile_name()
        self._load_profile_details(pname)
        self.refresh_profiles(pname)
        self.launcher_gui.refresh_profile_cards()

    # --- Versions Tab Actions ---
    def _update_version_mode_description(self):
        if not hasattr(self, "version_mode_combo") or not hasattr(self, "version_mode_desc_lbl"):
            return
        mode = self.version_mode_combo.currentData() or "shared"
        if mode == "isolated_single":
            self.version_mode_desc_lbl.setText(
                "Each profile keeps its own separate versions/ folder and stores strictly ONE version — installing a new version replaces the previous one."
            )
        elif mode == "isolated_multi":
            self.version_mode_desc_lbl.setText(
                "Versions are stored separately in this profile's versions/ folder; you can install and keep multiple versions here."
            )
        else:
            self.version_mode_desc_lbl.setText(
                "Versions are stored in the shared minecraft_downloads/versions/ folder so all shared profiles can use them without re-downloading."
            )

    def _sync_version_browser_selection_mode(self, single_only: bool):
        mode = QAbstractItemView.SelectionMode.SingleSelection if single_only else QAbstractItemView.SelectionMode.ExtendedSelection
        for w_name in ("mc_versions_list", "loader_versions_list"):
            w = getattr(self.launcher_gui, w_name, None)
            if w is not None:
                w.setSelectionMode(mode)

    def _apply_version_isolation_setting(self):
        pname = self._selected_profile_name()
        if not pname:
            return
        mode = self.version_mode_combo.currentData() or "shared"
        iso = (mode != "shared")
        single_only = (mode == "isolated_single")

        config = load_launcher_config()
        profiles = config.get("profiles") or {}
        cur = dict(profiles.get(pname) or build_profile_dirs(pname))
        cur["isolate_versions"] = iso
        cur["single_version_only"] = single_only
        base_str = str(cur.get("base") or "minecraft_downloads").rstrip("/\\")
        cur["versions"] = f"{base_str}/versions" if iso else "minecraft_downloads/versions"

        keep_single_vid = None
        if single_only:
            # Check existing isolated versions so switching to single-version doesn't silently delete user versions
            local_v_dir = (Path(cur["versions"]) if Path(cur["versions"]).is_absolute() else get_runtime_root_dir() / cur["versions"])
            existing_local = []
            if local_v_dir.exists():
                with profile_context(pname):
                    existing_local = sorted(get_downloaded_versions(profile_name=pname))
            if len(existing_local) > 1:
                sel_items = self.versions_list_widget.selectedItems() if hasattr(self, "versions_list_widget") else []
                def_idx = 0
                if sel_items:
                    s_vid = sel_items[0].data(Qt.ItemDataRole.UserRole)
                    if s_vid in existing_local:
                        def_idx = existing_local.index(s_vid)
                chosen, ok = QInputDialog.getItem(
                    self,
                    "One Version Per Profile",
                    f"'{pname}' currently has {len(existing_local)} local versions.\n"
                    f"Select the single version to keep (all other local versions in '{pname}' will be removed):",
                    existing_local,
                    def_idx,
                    False,
                )
                if not ok or not chosen:
                    # Revert selector back to saved state
                    self._load_profile_details(pname)
                    return
                keep_single_vid = chosen
            elif len(existing_local) == 1:
                keep_single_vid = existing_local[0]

        profiles[pname] = cur
        config["profiles"] = profiles
        save_launcher_config(config)
        if single_only and keep_single_vid:
            enforce_single_version_for_profile(pname, keep_version_id=keep_single_vid)
        self._sync_launcher_after_profile_change(pname)

    def _copy_version_into_profile(self):
        pname = self._selected_profile_name()
        if not pname:
            return
        shared_v = get_runtime_root_dir() / "minecraft_downloads" / "versions"
        if not shared_v.exists():
            QMessageBox.information(self, "No Shared Versions", "No versions found in minecraft_downloads/versions.")
            return
        cands = sorted([d.name for d in shared_v.iterdir() if d.is_dir() and (d / f"{d.name}.json").is_file()])
        if not cands:
            QMessageBox.information(self, "No Shared Versions", "No downloadable versions available to copy.")
            return
        ver, ok = QInputDialog.getItem(self, "Copy Version", f"Select downloaded version to copy into '{pname}':", cands, 0, False)
        if not ok or not ver:
            return
        import shutil
        dest_v = get_dir("versions", profile_name=pname)
        dest_v.mkdir(parents=True, exist_ok=True)
        for p in (shared_v / ver, shared_v / f"{ver}.json", shared_v / f"{ver}-client.jar"):
            if p.is_dir():
                shutil.copytree(str(p), str(dest_v / p.name), dirs_exist_ok=True)
            elif p.is_file():
                shutil.copy2(str(p), str(dest_v / p.name))
        self._sync_launcher_after_profile_change(pname)
        QMessageBox.information(self, "Copied", f"Copied version '{ver}' into '{pname}'.")

    def _set_selected_version_default(self):
        pname = self._selected_profile_name()
        it = self.versions_list_widget.currentItem()
        if not pname or not it:
            return
        vid = it.data(Qt.ItemDataRole.UserRole)
        self.pref_version_edit.setText(vid)
        self._save_loader_defaults()

    def _play_selected_profile_version(self):
        pname = self._selected_profile_name()
        it = self.versions_list_widget.currentItem()
        if not pname or not it:
            return
        vid = it.data(Qt.ItemDataRole.UserRole)
        self.launcher_gui.quick_play_profile_target(pname, version_id=vid)

    def refresh_versions_queue(self):
        """Render the editable Install & Launch Queue inside Profiles -> Versions tab."""
        if not hasattr(self, "versions_queue_list"):
            return
        self.versions_queue_list.clear()
        items = get_pending_install_queue()
        if hasattr(self, "ver_nav_queue_btn"):
            self.ver_nav_queue_btn.setText(f"☰  Install Queue ({len(items)})")
        if not items:
            empty = QListWidgetItem("Queue is empty — select version(s) in Browse & Install and click '+ Add Selected to Queue'.")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.versions_queue_list.addItem(empty)
            return
        for item in items:
            m_tag = "[Launch & Install]" if item.get("mode") == "launch" else "[Just Install]"
            lbl = str(item.get("label") or f"{item.get('profile', 'Default')}: {item.get('mc_version', '')}")
            li = QListWidgetItem(f"{m_tag}  {lbl}")
            li.setData(Qt.ItemDataRole.UserRole, str(item.get("id") or ""))
            self.versions_queue_list.addItem(li)

    def _selected_queue_ids(self) -> set[str]:
        sel = self.versions_queue_list.selectedItems() if hasattr(self, "versions_queue_list") else []
        if not sel and hasattr(self, "versions_queue_list") and self.versions_queue_list.currentItem():
            sel = [self.versions_queue_list.currentItem()]
        return {str(it.data(Qt.ItemDataRole.UserRole)) for it in sel if it and it.data(Qt.ItemDataRole.UserRole)}

    def _versions_queue_toggle_mode(self):
        qids = self._selected_queue_ids()
        if not qids:
            return
        items = get_pending_install_queue()
        for it in items:
            if str(it.get("id") or "") in qids:
                it["mode"] = "launch" if it.get("mode") != "launch" else "install"
        save_pending_install_queue(items)
        self.refresh_versions_queue()
        self.launcher_gui.refresh_play_install_queue()

    def _versions_queue_change_profile(self):
        qids = self._selected_queue_ids()
        if not qids:
            return
        cfg = load_launcher_config()
        profiles = list((cfg.get("profiles") or {"Default": {}}).keys())
        if not profiles:
            return
        cur_p = self._selected_profile_name() or profiles[0]
        cur_idx = profiles.index(cur_p) if cur_p in profiles else 0
        target_p, ok = QInputDialog.getItem(self, "Change Target Profile", "Assign queued item(s) to profile:", profiles, cur_idx, False)
        if not ok or not target_p:
            return
        items = get_pending_install_queue()
        for it in items:
            if str(it.get("id") or "") in qids:
                old_p = str(it.get("profile") or "")
                it["profile"] = target_p
                bver = str((it.get("build_entry") or {}).get("version") or "")
                it["id"] = make_install_queue_id(target_p, str(it.get("loader_id") or "none"), str(it.get("mc_version") or ""), bver)
                lbl = str(it.get("label") or "")
                if old_p and lbl.startswith(f"{old_p}: "):
                    it["label"] = f"{target_p}: " + lbl[len(old_p) + 2:]
                else:
                    it["label"] = f"{target_p}: {lbl}"
        save_pending_install_queue(items)
        self.refresh_versions_queue()
        self.launcher_gui.refresh_play_install_queue()
        self.launcher_gui.refresh_profile_cards()

    def _versions_queue_move(self, delta: int):
        qids = self._selected_queue_ids()
        if len(qids) != 1:
            return
        qid = next(iter(qids))
        items = get_pending_install_queue()
        idx = next((i for i, x in enumerate(items) if str(x.get("id") or "") == qid), -1)
        new_idx = idx + delta
        if idx < 0 or new_idx < 0 or new_idx >= len(items):
            return
        items[idx], items[new_idx] = items[new_idx], items[idx]
        save_pending_install_queue(items)
        self.refresh_versions_queue()
        self.versions_queue_list.setCurrentRow(new_idx)
        self.launcher_gui.refresh_play_install_queue()

    def _versions_queue_remove(self):
        qids = self._selected_queue_ids()
        if not qids:
            return
        remove_pending_install_items(qids)
        self.refresh_versions_queue()
        self.launcher_gui.refresh_play_install_queue()
        self.launcher_gui.refresh_profile_cards()

    def _versions_queue_run(self):
        items = get_pending_install_queue()
        if not items:
            return
        launch_items = [x for x in items if x.get("mode") == "launch"]
        self.launcher_gui.start_batch_install(
            items,
            target_profile=str((launch_items[0] if launch_items else items[0]).get("profile") or self._selected_profile_name() or "Default"),
            launch_last=bool(launch_items),
        )

    @staticmethod
    def _format_mc_disp(mc_v: str) -> str:
        if mc_v in ("latest", "latest-release"):
            return "Latest Release"
        if mc_v == "latest-snapshot":
            return "Latest Snapshot"
        return f"MC {mc_v}"

    @staticmethod
    def _format_build_disp(b: dict) -> str:
        bv = str(b.get("version") or b.get("full_id") or "")
        if bv == "__latest_recommended__":
            return "Latest Recommended"
        if bv == "__latest_beta__":
            return "Latest Beta"
        if bv == "__latest__":
            return "Latest Build"
        return bv

    def _collect_selected_install_items(self) -> List[Dict]:
        pname = self._selected_profile_name() or "Default"
        gui = self.launcher_gui
        loader_id = getattr(gui, "_active_loader_id", "none") or "none"
        sel_mc_items = gui.mc_versions_list.selectedItems()
        if not sel_mc_items and gui.mc_versions_list.currentItem():
            sel_mc_items = [gui.mc_versions_list.currentItem()]
        mc_versions = [
            str(it.data(Qt.ItemDataRole.UserRole))
            for it in sel_mc_items
            if it and it.data(Qt.ItemDataRole.UserRole)
        ]
        if not mc_versions:
            return []

        loader_name = "Vanilla" if loader_id == "none" else (gui._loader_map.get(loader_id, {}).get("name") or loader_id)
        items: List[Dict] = []

        if loader_id == "none":
            for mc_v in mc_versions:
                items.append({
                    "id": make_install_queue_id(pname, "none", mc_v),
                    "profile": pname,
                    "loader_id": "none",
                    "mc_version": mc_v,
                    "build_entry": None,
                    "mode": "install",
                    "label": f"{pname}: Vanilla {self._format_mc_disp(mc_v)}",
                })
            return items

        sel_build_items = gui.loader_versions_list.selectedItems()
        if not sel_build_items and gui.loader_versions_list.currentItem():
            sel_build_items = [gui.loader_versions_list.currentItem()]
        builds = [
            dict(it.data(Qt.ItemDataRole.UserRole))
            for it in sel_build_items
            if it and isinstance(it.data(Qt.ItemDataRole.UserRole), dict)
        ]
        local_file = gui.local_file_edit.text().strip() or None if hasattr(gui, "local_file_edit") else None
        agent_args = gui.agent_args_edit.text().strip() or None if hasattr(gui, "agent_args_edit") else None

        if len(mc_versions) == 1 and len(builds) >= 1:
            mc_v = mc_versions[0]
            for b in builds:
                bver = str(b.get("version") or b.get("full_id") or "")
                bdisp = self._format_build_disp(b)
                items.append({
                    "id": make_install_queue_id(pname, loader_id, mc_v, bver),
                    "profile": pname,
                    "loader_id": loader_id,
                    "mc_version": mc_v,
                    "build_entry": b,
                    "local_file": local_file,
                    "agent_args": agent_args,
                    "mode": "install",
                    "label": f"{pname}: {loader_name} {bdisp} ({self._format_mc_disp(mc_v)})",
                })
        else:
            for mc_v in mc_versions:
                if builds and (len(builds) == 1 and (str(builds[0].get("version") or "").startswith("__latest") or str(builds[0].get("mc_version") or mc_v) == mc_v)):
                    b = dict(builds[0])
                else:
                    b = {"version": "__latest_recommended__", "tag": "latest recommended"}
                b_ver = str(b.get("version") or "")
                b_disp = self._format_build_disp(b)
                items.append({
                    "id": make_install_queue_id(pname, loader_id, mc_v, b_ver),
                    "profile": pname,
                    "loader_id": loader_id,
                    "mc_version": mc_v,
                    "build_entry": b,
                    "local_file": local_file,
                    "agent_args": agent_args,
                    "mode": "install",
                    "label": f"{pname}: {loader_name} {b_disp} ({self._format_mc_disp(mc_v)})",
                })
        return items

    def _queue_selected_multi(self):
        items = self._collect_selected_install_items()
        if not items:
            QMessageBox.information(self, "No Version Selected", "Select one or more Minecraft versions / mod loader builds first.")
            return
        added = add_pending_install_items(items)
        self.refresh_versions_queue()
        self.launcher_gui.refresh_play_install_queue()
        self.launcher_gui.refresh_profile_cards()
        QMessageBox.information(
            self,
            "Added to Install Queue",
            f"Added {len(added)} new item(s) ({len(items)} selected) to the Install Queue.\n"
            "You can adjust Just Install vs Launch & Install modes here or on the Play tab.",
        )

    def _launch_install_selected_multi(self):
        items = self._collect_selected_install_items()
        if not items:
            QMessageBox.information(self, "No Version Selected", "Select a version to launch & install first.")
            return
        chosen = dict(items[0])
        chosen["mode"] = "launch"
        pname = self._selected_profile_name() or "Default"
        self.launcher_gui.start_batch_install([chosen], target_profile=pname, launch_last=True)

    def _delete_selected_profile_version(self):
        pname = self._selected_profile_name()
        sel_items = self.versions_list_widget.selectedItems()
        if not sel_items and self.versions_list_widget.currentItem():
            sel_items = [self.versions_list_widget.currentItem()]
        vids = [str(it.data(Qt.ItemDataRole.UserRole)) for it in sel_items if it and it.data(Qt.ItemDataRole.UserRole)]
        if not pname or not vids:
            return
        running = {inst.get("version") for inst in getattr(self.launcher_gui, "running_instances", [])}
        in_use = [v for v in vids if v in running]
        if in_use:
            QMessageBox.warning(self, "Version In Use", f"Stop running Minecraft version(s) before deleting: {', '.join(in_use)}")
            return
        reply = QMessageBox.question(
            self,
            "Delete Version(s)",
            f"Delete {len(vids)} version(s) ({', '.join(vids)}) from {get_dir('versions', profile_name=pname)}?\n\n"
            "(This will NOT delete your worlds, saves, or configs.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        def _do_multi_del(prog_cb, log_cb):
            ok_all = True
            with profile_context(pname):
                for vid in vids:
                    if not delete_version_files(vid, log_callback=log_cb, progress_callback=prog_cb):
                        ok_all = False
                    else:
                        log_cb(f"[System] Deleted version {vid} from {pname}.")
                try:
                    from garbage_collect import perform_garbage_collection
                    perform_garbage_collection(log_callback=log_cb, progress_callback=prog_cb)
                except Exception as e:
                    log_cb(f"[Warning] Garbage collection skipped: {e}")
            return ok_all

        run_deletion_with_progress(
            self,
            f"Deleting {len(vids)} Version(s)...",
            _do_multi_del,
            log_callback=self.launcher_gui.log,
        )
        self._sync_launcher_after_profile_change(pname)

    def _delete_all_downloads_clicked(self):
        if getattr(self.launcher_gui, "running_instances", []):
            QMessageBox.warning(self, "Game Running", "Close all running Minecraft instances before deleting downloads.")
            return
        reply = QMessageBox.question(
            self,
            "Confirm Delete All Versions",
            "Are you sure you want to delete ALL downloaded Minecraft versions, assets, and libraries?\n\n"
            "(This will NOT delete your saves, worlds, source folder, or configurations.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        pname = self._selected_profile_name() or "Default"
        self.launcher_gui.log("=== Deleting All Downloaded Versions & Shared Libraries ===")

        def _do_all(prog_cb, log_cb):
            with profile_context(pname):
                return delete_all_downloads(progress_callback=prog_cb, log_callback=log_cb)

        ok = run_deletion_with_progress(
            self,
            "Deleting All Downloads...",
            _do_all,
            log_callback=self.launcher_gui.log,
        )
        self._sync_launcher_after_profile_change(pname)
        if ok:
            QMessageBox.information(self, "Success", "All downloads have been successfully deleted.")
        else:
            QMessageBox.warning(self, "Error", "Failed to delete some files. They may be in use.")

    def _delete_source_folder_clicked(self):
        if getattr(self.launcher_gui, "running_instances", []):
            QMessageBox.warning(self, "Game Running", "Close all running Minecraft instances before deleting source/dev assets.")
            return
        pname = self._selected_profile_name() or "Default"
        reply = QMessageBox.question(
            self,
            "Confirm Delete Source Folder",
            f"Are you sure you want to delete the extracted source code folder ({get_dir('source', profile_name=pname)}) "
            f"and unpacked dev-mode assets in {get_dir('assets', profile_name=pname)}?\n\n"
            "(Normal cached game assets in assets/objects and assets/indexes will NOT be deleted.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        def _do_src(prog_cb, log_cb):
            with profile_context(pname):
                return delete_source_folder(progress_callback=prog_cb, log_callback=log_cb)

        ok = run_deletion_with_progress(
            self,
            "Deleting Source Folder && Dev Assets...",
            _do_src,
            log_callback=self.launcher_gui.log,
        )
        self._refresh_source_tab(pname)
        if ok:
            self.launcher_gui.log("[System] Deleted extracted source folder and unpacked dev-mode assets.")
            QMessageBox.information(self, "Success", "Source folder and unpacked dev-mode assets deleted.")
        else:
            QMessageBox.warning(self, "Error", "Failed to delete some files in source folder.")

    def _extract_selected_source(self):
        pname = self._selected_profile_name() or "Default"
        vid = self.source_version_combo.currentData() if hasattr(self, "source_version_combo") else None
        if not vid:
            return
        self.extract_source_btn.setEnabled(False)
        self.source_extract_status_lbl.setText(f"Extracting & decompiling {vid} for '{pname}'...")
        self.launcher_gui.log(f"[Source] Extracting & decompiling {vid} ({pname})...")
        worker = _SourceExtractWorker(vid, profile_name=pname, parent=self)

        def _done(ok: bool, msg: str):
            self.extract_source_btn.setEnabled(True)
            self.source_extract_status_lbl.setText(msg if ok else f"Failed: {msg}")
            self._refresh_source_tab(pname)
            if ok:
                self.launcher_gui.log(f"[Source] {msg}")
                QMessageBox.information(self, "Source Extracted", msg)
            else:
                self.launcher_gui.log(f"[Error] Source extract failed: {msg}")
                QMessageBox.warning(self, "Extract Failed", msg)

        worker.finished_extract.connect(_done)
        self.launcher_gui._track_and_start_loader_worker(worker)

    # --- Import / Organise Tab Actions ---
    def _browse_import_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Minecraft / Modpack / Saves / Mods Folder")
        if folder:
            self.import_dir_edit.setText(folder)
            self._scan_import_folder()

    def _scan_import_folder(self):
        raw = self.import_dir_edit.text().strip()
        if not raw:
            return
        info = analyze_import_directory(Path(raw))
        self._last_analysis = info
        if not info.get("exists"):
            self.import_preview_lbl.setText("Folder does not exist.")
            self.import_accident_box.setVisible(False)
            self.import_subprofiles_box.setVisible(False)
            return
        _populate_official_subprofiles_picker(self.import_subprofiles_box, self.import_subprofiles_list, info)
        if info.get("accidental_warning") and info.get("parent_candidate"):
            self.import_accident_lbl.setText(info["accidental_warning"])
            p_name = Path(info["parent_candidate"]).name
            self.import_use_parent_btn.setText(f"Use Full Parent Folder ('{p_name}') Instead")
            self.import_accident_box.setVisible(True)
        else:
            self.import_accident_box.setVisible(False)

        if not self.import_name_edit.text().strip():
            self.import_name_edit.setText(info.get("suggested_name") or "Imported Profile")
        self.imp_cb_mods.setText(f"Mods ({info['mods_count']})")
        self.imp_cb_mods.setChecked(info["mods_count"] > 0)
        self.imp_cb_worlds.setText(f"Worlds ({info['worlds_count']})")
        self.imp_cb_worlds.setChecked(info["worlds_count"] > 0)
        self.imp_cb_rp.setText(f"Resource Packs ({info['resourcepacks_count']})")
        self.imp_cb_rp.setChecked(info["resourcepacks_count"] > 0)
        self.imp_cb_sp.setText(f"Shader Packs ({info['shaderpacks_count']})")
        self.imp_cb_sp.setChecked(info["shaderpacks_count"] > 0)
        self.imp_cb_cfg.setChecked(bool(info.get("has_config") or info.get("has_options_txt") or info.get("has_servers_dat")))
        self.imp_cb_vers.setText(f"Versions ({len(info['versions_found'])})")
        imp_v_mode = self.import_version_mode_combo.currentData() if hasattr(self, "import_version_mode_combo") else "shared"
        self.imp_cb_vers.setChecked(len(info["versions_found"]) > 0 and imp_v_mode != "shared")

        ldr = info.get("detected_loader") or "none"
        mc_v = info.get("detected_mc_version") or "Unknown"
        layout_note = " | Non-standard layout detected (will auto-organise)" if info.get("has_nonstandard_layout") else ""
        sub_note = f"\nFound {len(info.get('official_profiles') or [])} .minecraft profile directory(ies) below — check the ones to import." if info.get("has_multiple_official_dirs") else ""
        self.import_preview_lbl.setText(
            f"Detected Root: {info['resolved_root']}\n"
            f"Loader Hint: {ldr} (MC {mc_v}) | Mods: {info['mods_count']} (loose: {info['loose_mods_count']}) | "
            f"Worlds: {info['worlds_count']} (loose: {info['loose_worlds_count']}){layout_note}{sub_note}"
        )

    def _switch_import_to_parent(self):
        if self._last_analysis and self._last_analysis.get("parent_candidate"):
            self.import_dir_edit.setText(self._last_analysis["parent_candidate"])
            self._scan_import_folder()

    def _scan_pc_launchers_inline(self, custom_sources=None):
        found = discover_external_installations(custom_sources=custom_sources)
        self.import_subprofiles_list.clear()
        if not found:
            self.import_subprofiles_box.setVisible(False)
            QMessageBox.information(self, "No Launchers Detected", "No external Minecraft installations were auto-detected. Use 'Browse...' to pick any folder.")
            return
        self.import_subprofiles_box.setVisible(True)
        self.import_subprofiles_list.set_entries(found, check_default=(len(found) <= 5))
        self.import_subprofiles_select_all_cb.blockSignals(True)
        self.import_subprofiles_select_all_cb.setChecked(len(found) <= 5)
        self.import_subprofiles_select_all_cb.blockSignals(False)
        n_groups = len({str(e.get("source_app") or "Launcher") for e in found})
        self.import_subprofiles_lbl.setText(f"Detected {len(found)} profile(s) across {n_groups} launcher(s). Expand groups and check what to import:")

    def _run_tab_import(self):
        checked_subs = (
            self.import_subprofiles_list.get_checked_entries()
            if not self.import_subprofiles_box.isHidden()
            else []
        )
        raw = self.import_dir_edit.text().strip()
        if not checked_subs and (not raw or not Path(raw).exists()):
            QMessageBox.warning(self, "Folder Missing", "Please choose a valid folder to import or check detected launcher profiles.")
            return

        if self.import_target_cur.isChecked():
            pname = self._selected_profile_name() or "Default"
            # Merge directly into selected profile's worlds/mods/etc.
            from utils import _copy_merge_tree
            dirs_to_merge = [Path(s["path"]) for s in checked_subs if s.get("path")] if checked_subs else [Path(raw)]
            count = 0
            for src_dir in dirs_to_merge:
                info = analyze_import_directory(src_dir)
                src_root = Path(info["resolved_root"])
                base_dst = get_dir("base", profile_name=pname)
                if self.imp_cb_worlds.isChecked() and info.get("world_paths"):
                    w_imp = import_worlds_to_profile([src_dir], pname)
                    count += len(w_imp)
                if self.imp_cb_mods.isChecked() and info.get("mod_paths"):
                    m_imp, _ = import_mods_to_profile([Path(p) for p in info["mod_paths"]], pname)
                    count += len(m_imp)
                for flag, sub in ((self.imp_cb_rp.isChecked(), "resourcepacks"), (self.imp_cb_sp.isChecked(), "shaderpacks"), (self.imp_cb_cfg.isChecked(), "config")):
                    if flag and (src_root / sub).is_dir():
                        _copy_merge_tree(src_root / sub, base_dst / sub)
                        count += 1
            self._sync_launcher_after_profile_change(pname)
            QMessageBox.information(self, "Merged", f"Merged {count} item(s)/folder(s) cleanly into profile '{pname}'.")
            return

        pname = self.import_name_edit.text().strip() or (self._last_analysis or {}).get("suggested_name") or Path(raw).name
        config = load_launcher_config()
        link_from = self.import_link_saves_combo.currentData() or None
        mode = "organize" if self.import_mode_organize.isChecked() else "in_place"
        imp_v_mode = self.import_version_mode_combo.currentData() if hasattr(self, "import_version_mode_combo") else "shared"
        share_vers = (imp_v_mode == "shared")
        single_vers_only = (imp_v_mode == "isolated_single")

        if checked_subs:
            if len(checked_subs) == 1 and self.import_name_edit.text().strip():
                checked_subs[0]["name"] = pname
            imported_names, warnings = _import_profile_entries_batch(
                checked_subs,
                mode=mode,
                share_versions=share_vers,
                single_version_only=single_vers_only,
                link_saves_from=link_from,
                auto_sort_loose=self.import_autosort_cb.isChecked(),
                set_active_first=True,
                include_flags={
                    "mods": self.imp_cb_mods.isChecked(),
                    "worlds": self.imp_cb_worlds.isChecked(),
                    "resourcepacks": self.imp_cb_rp.isChecked(),
                    "shaderpacks": self.imp_cb_sp.isChecked(),
                    "config": self.imp_cb_cfg.isChecked(),
                    "versions": self.imp_cb_vers.isChecked(),
                },
            )
            for wmsg in warnings:
                QMessageBox.warning(self, "Import Warning", wmsg)
            if imported_names:
                self._sync_launcher_after_profile_change(imported_names[0])
                QMessageBox.information(
                    self,
                    "Import Complete",
                    f"Imported {len(imported_names)} profile(s) from .minecraft directories:\n"
                    + "\n".join(f"• {n}" for n in imported_names),
                )
            return

        if pname in (config.get("profiles") or {}):
            reply = QMessageBox.question(
                self, "Profile Exists",
                f"Profile '{pname}' already exists. Update/merge into it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        try:
            res = import_profile_from_directory(
                Path(raw),
                pname,
                mode=mode,
                share_versions=share_vers,
                single_version_only=single_vers_only,
                link_saves_from=link_from,
                auto_sort_loose=self.import_autosort_cb.isChecked(),
                set_active=True,
                include_mods=self.imp_cb_mods.isChecked(),
                include_worlds=self.imp_cb_worlds.isChecked(),
                include_resourcepacks=self.imp_cb_rp.isChecked(),
                include_shaderpacks=self.imp_cb_sp.isChecked(),
                include_config=self.imp_cb_cfg.isChecked(),
                include_versions=self.imp_cb_vers.isChecked(),
            )
            if single_vers_only:
                enforce_single_version_for_profile(pname)
            self._sync_launcher_after_profile_change(pname)
            an = res.get("analysis") or {}
            QMessageBox.information(
                self,
                "Import Complete",
                f"Profile '{pname}' is ready!\n\n"
                f"Detected loader: {an.get('detected_loader', 'none')}\n"
                f"Mods: {an.get('mods_count', 0)} | Worlds: {an.get('worlds_count', 0)}\n"
                f"Directory: {res['entry'].get('base')}",
            )
        except Exception as e:
            QMessageBox.critical(self, "Import Failed", str(e))

    # --- Directories & Links Tab Actions ---
    def _save_dirs_and_links(self):
        pname = self._selected_profile_name()
        if not pname:
            return
        config = load_launcher_config()
        profiles = config.get("profiles") or {}
        cur = dict(profiles.get(pname) or {})

        for k, inp in self.adv_dir_inputs.items():
            val = inp.text().strip().replace("\\", "/")
            if val:
                cur[k] = val
            else:
                cur.pop(k, None)

        base_str = str(cur.get("base") or "minecraft_downloads").rstrip("/\\")
        for folder, (mode_cb, target_cb, custom_edit, _b, _s) in self.link_controls.items():
            lmode = mode_cb.currentData() or "isolated"
            cur[f"{folder}_link_mode"] = lmode
            if lmode == "profile" and target_cb.currentData():
                cur[f"{folder}_link_profile"] = target_cb.currentData()
            else:
                cur.pop(f"{folder}_link_profile", None)
            if lmode == "custom" and custom_edit.text().strip():
                cur[folder] = custom_edit.text().strip().replace("\\", "/")
            elif lmode == "isolated" and not custom_edit.text().strip():
                cur[folder] = f"{base_str}/{folder}"

        ram_val = int(self.adv_ram_spin.value())
        if ram_val > 0:
            cur["ram_mb"] = ram_val
        else:
            cur.pop("ram_mb", None)
        jvm_str = self.adv_jvm_edit.text().strip()
        if jvm_str:
            cur["jvm_args"] = jvm_str
        else:
            cur.pop("jvm_args", None)

        profiles[pname] = cur
        config["profiles"] = profiles
        save_launcher_config(config)
        ensure_profile_links(pname)
        self._sync_launcher_after_profile_change(pname)
        QMessageBox.information(self, "Profile Saved", f"Saved directories and links for '{pname}'.")

    def _autofill_adv_subdirs(self):
        base = self.adv_dir_inputs["base"].text().strip().replace("\\", "/").rstrip("/")
        if not base:
            return
        iso = (self.version_mode_combo.currentData() != "shared") if hasattr(self, "version_mode_combo") else False
        for k, inp in self.adv_dir_inputs.items():
            if k == "base":
                continue
            if k == "versions" and not iso:
                inp.setText("minecraft_downloads/versions")
            elif k in ("assets", "libraries", "indexes", "java") and base != "minecraft_downloads":
                inp.setText(f"minecraft_downloads/{k}")
            else:
                inp.setText(f"{base}/{k}")

    def _copy_config_file_from_profile(self, filename: str):
        pname = self._selected_profile_name()
        if not pname:
            return
        config = load_launcher_config()
        others = [k for k in (config.get("profiles") or {}).keys() if k != pname]
        if not others:
            QMessageBox.information(self, "No Other Profile", "Create another profile first to copy from.")
            return
        src_p, ok = QInputDialog.getItem(self, f"Copy {filename}", f"Copy {filename} from profile:", others, 0, False)
        if not ok or not src_p:
            return
        src_f = get_dir("base", profile_name=src_p) / filename
        if not src_f.is_file():
            QMessageBox.warning(self, "Not Found", f"'{src_p}' does not have {filename}.")
            return
        import shutil
        dst_f = get_dir("base", profile_name=pname) / filename
        dst_f.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src_f), str(dst_f))
        QMessageBox.information(self, "Copied", f"Copied {filename} from '{src_p}' to '{pname}'.")

    def _open_profile_folder(self, kind: str):
        pname = self._selected_profile_name()
        if not pname:
            return
        d = get_dir(kind, profile_name=pname)
        d.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform == "win32":
                os.startfile(str(d))
            elif sys.platform == "darwin":
                import subprocess
                subprocess.Popen(["open", str(d)])
            else:
                import subprocess
                subprocess.Popen(["xdg-open", str(d)])
        except Exception as e:
            QMessageBox.warning(self, "Open Folder Failed", str(e))

    def open_add_profile_dialog(self):
        dlg = AddProfileDialog(self.launcher_gui, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.created_profile_name:
            self._sync_launcher_after_profile_change(dlg.created_profile_name)

    def duplicate_selected_profile(self):
        src = self._selected_profile_name()
        if not src:
            return
        text, ok = QInputDialog.getText(self, "Duplicate Profile", "New profile name:", text=f"{src} Copy")
        if not ok or not text.strip():
            return
        ok_dup, msg = duplicate_profile_in_config(src, text.strip())
        if not ok_dup:
            QMessageBox.warning(self, "Duplicate Failed", msg)
            return
        self._sync_launcher_after_profile_change(text.strip())

    def rename_selected_profile(self):
        old_n = self._selected_profile_name()
        if not old_n:
            return
        text, ok = QInputDialog.getText(self, "Rename Profile", "New profile name:", text=old_n)
        if not ok or not text.strip() or text.strip() == old_n:
            return
        ok_r, msg = rename_profile_in_config(old_n, text.strip())
        if not ok_r:
            QMessageBox.warning(self, "Rename Failed", msg)
            return
        self._sync_launcher_after_profile_change(text.strip())

    def delete_selected_profile(self):
        pname = self._selected_profile_name()
        config = load_launcher_config()
        profiles = config.get("profiles") or {}
        if len(profiles) <= 1:
            QMessageBox.warning(self, "Cannot Delete", "Cannot delete the last remaining profile.")
            return
        reply = QMessageBox.question(
            self, "Delete Profile",
            f"Remove profile '{pname}' from launcher?\n(Files on disk in its directory will NOT be deleted.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        profiles.pop(pname, None)
        if config.get("active_profile") == pname:
            config["active_profile"] = next(iter(profiles.keys()))
        config["profiles"] = profiles
        save_launcher_config(config)
        self._sync_launcher_after_profile_change(config["active_profile"])

    def activate_selected_profile(self):
        pname = self._selected_profile_name()
        if not pname:
            return
        config = load_launcher_config()
        config["active_profile"] = pname
        save_launcher_config(config)
        ensure_profile_links(pname)
        self._sync_launcher_after_profile_change(pname)
        if hasattr(self.launcher_gui, "main_tabs"):
            self.launcher_gui.main_tabs.setCurrentIndex(0)

    def _sync_launcher_after_profile_change(self, select_name: str):
        self.launcher_gui.reload_profiles_combo()
        self.launcher_gui.load_versions()
        self.launcher_gui.setup_quick_play()
        self.launcher_gui._apply_profile_preferences(select_name)
        self.launcher_gui.refresh_profile_cards()
        self.refresh_profiles(select_name)

