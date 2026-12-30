from __future__ import annotations

import sys
import json
import os
import re
import threading
import logging
from typing import Optional, List, Dict
from pathlib import Path

def _resolve_launcher_root_dir() -> Path:
    """Resolve persistent app data/executable root directory (works in source & compiled builds)."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        if sys.platform == "darwin":
            for parent in exe.parents:
                if parent.suffix == ".app":
                    app_parent = parent.parent
                    if os.access(app_parent, os.W_OK):
                        return app_parent
                    support_dir = Path.home() / "Library" / "Application Support" / "FastMCL"
                    support_dir.mkdir(parents=True, exist_ok=True)
                    return support_dir
        return exe.parent
    return Path(__file__).resolve().parent


# Redirect Python bytecode cache (__pycache__) into .cache/pycache to keep workspace root clean
_root_dir = _resolve_launcher_root_dir()
_resource_dir = Path(getattr(sys, "_MEIPASS", _root_dir))
_cache_dir = _root_dir / ".cache"
_pycache_dir = _cache_dir / "pycache"
try:
    if not getattr(sys, "frozen", False):
        _pycache_dir.mkdir(parents=True, exist_ok=True)
        sys.pycache_prefix = str(_pycache_dir)
except Exception:
    pass

# Guard sys.stdout and sys.stderr when launched via pythonw.exe (windowless Desktop/Start shortcuts)
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

def get_python_cli_executable() -> str:
    """Return python.exe (not pythonw.exe) or compiled executable for child QProcesses."""
    if getattr(sys, "frozen", False):
        return str(Path(sys.executable).resolve())
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        console_exe = exe.with_name("python.exe")
        if console_exe.exists():
            return str(console_exe)
    return sys.executable

def get_python_gui_executable() -> str:
    """Return pythonw.exe (if available) or compiled executable so shortcuts don't spawn a console window."""
    if getattr(sys, "frozen", False):
        return str(Path(sys.executable).resolve())
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        gui_exe = exe.with_name("pythonw.exe")
        if gui_exe.exists():
            return str(gui_exe)
    return sys.executable

# Trim Chromium renderer/cache RAM usage while keeping WebGL + hardware/ANGLE clean
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "--disable-logging --renderer-process-limit=1 --disable-gpu-shader-disk-cache "
    "--disable-extensions --disable-background-networking --disable-sync "
    "--js-flags=--max-old-space-size=64",
)
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")

# Ensure backend directory is in sys.path
_backend_dir = _root_dir / "backend"
_res_backend_dir = _resource_dir / "backend"
for _p in (_backend_dir, _res_backend_dir, _root_dir, _resource_dir):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

if __name__ == "__main__":
    if "--internal-ms-auth" in sys.argv[1:]:
        sys.argv = [sys.argv[0]] + [a for a in sys.argv[1:] if a != "--internal-ms-auth"]
        try:
            import ms_accounts
        except ImportError:
            from backend import ms_accounts
        sys.exit(ms_accounts.main() or 0)
    if "--internal-update" in sys.argv[1:]:
        rem_args = [a for a in sys.argv[1:] if a != "--internal-update"]
        try:
            import launcher_update
        except ImportError:
            from backend import launcher_update
        sys.exit(launcher_update.run_cli(rem_args) or 0)

def get_script_path(script_name: str) -> str:
    """Resolve backend script path, preferring backend/ directory."""
    for base in (_root_dir, _resource_dir):
        b_path = base / "backend" / script_name
        if b_path.exists():
            return str(b_path)
        r_path = base / script_name
        if r_path.exists():
            return str(r_path)
    return script_name

def get_image_path(rel_path: str) -> str:
    """Resolve image path from images/ (checking disk root then bundled resources)."""
    for base in (_root_dir, _resource_dir):
        for folder in ("images", "files"):
            cand = base / folder / rel_path
            if cand.exists():
                return str(cand)
    return str(_root_dir / "images" / rel_path)

# Lazy proxies delay importing heavy backend/HTTP modules until needed while staying patch.object-safe
from config import LazyModule

download_java = LazyModule("download_java")
download_minecraft = LazyModule("download_minecraft")
extract_source_code = LazyModule("extract_source_code")
download_libraries = LazyModule("download_libraries")
download_assets = LazyModule("download_assets")
command_executor = LazyModule("command_executor")
download_mod_loaders = LazyModule("download_mod_loaders")

from backend.ui._qt import (
    Qt,
    QtCore,
    QtGui,
    QtWidgets,
    import_qt_webengine,
    supports_windows_wam,
)
try:
    QtCore.QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
except Exception:
    pass
QUrl, QUrlQuery, QProcess, QTimer, QRect, QEvent, QTime, QObject = (
    QtCore.QUrl, QtCore.QUrlQuery, QtCore.QProcess, QtCore.QTimer, QtCore.QRect, QtCore.QEvent, QtCore.QTime, QtCore.QObject,
)
QByteArray, QBuffer, QIODevice = QtCore.QByteArray, QtCore.QBuffer, QtCore.QIODevice
(
    QApplication, QMainWindow, QWidget, QVBoxLayout, QGridLayout,
    QLabel, QProgressBar, QTextEdit, QHBoxLayout, QPushButton, QMessageBox,
    QStackedWidget, QComboBox, QDialog, QCheckBox, QStyledItemDelegate, QStyle, QFileDialog, QGroupBox, QRadioButton,
    QListWidget, QListWidgetItem, QAbstractItemView, QSizePolicy, QSpinBox, QSplitter, QButtonGroup, QTabWidget, QScrollArea, QMenu, QFrame,
    QTreeWidget, QTreeWidgetItem, QHeaderView, QFormLayout, QLineEdit, QInputDialog,
) = (
    QtWidgets.QApplication, QtWidgets.QMainWindow, QtWidgets.QWidget, QtWidgets.QVBoxLayout, QtWidgets.QGridLayout,
    QtWidgets.QLabel, QtWidgets.QProgressBar, QtWidgets.QTextEdit, QtWidgets.QHBoxLayout, QtWidgets.QPushButton, QtWidgets.QMessageBox,
    QtWidgets.QStackedWidget, QtWidgets.QComboBox, QtWidgets.QDialog, QtWidgets.QCheckBox, QtWidgets.QStyledItemDelegate, QtWidgets.QStyle, QtWidgets.QFileDialog, QtWidgets.QGroupBox, QtWidgets.QRadioButton,
    QtWidgets.QListWidget, QtWidgets.QListWidgetItem, QtWidgets.QAbstractItemView, QtWidgets.QSizePolicy, QtWidgets.QSpinBox, QtWidgets.QSplitter, QtWidgets.QButtonGroup, QtWidgets.QTabWidget, QtWidgets.QScrollArea, QtWidgets.QMenu, QtWidgets.QFrame,
    QtWidgets.QTreeWidget, QtWidgets.QTreeWidgetItem, QtWidgets.QHeaderView, QtWidgets.QFormLayout, QtWidgets.QLineEdit, QtWidgets.QInputDialog,
)
QFont, QIcon, QPalette, QColor, QImage, QPainter, QPixmap, QMouseEvent, QCursor, QTextCursor, QAction, QGuiApplication, QDesktopServices = (
    QtGui.QFont, QtGui.QIcon, QtGui.QPalette, QtGui.QColor, QtGui.QImage, QtGui.QPainter, QtGui.QPixmap,
    QtGui.QMouseEvent, QtGui.QCursor, QtGui.QTextCursor, QtGui.QAction, QtGui.QGuiApplication, QtGui.QDesktopServices,
)
from utils import (
    ROOT_DIR, LINKABLE_GAME_SUBFOLDERS, profile_context, get_dir, get_available_versions, get_downloaded_versions, get_quick_play_options,
    delete_version_files, load_launcher_config, 
    save_launcher_config, get_auth_cache, save_auth_cache, save_auth_cache_for_profile, clear_auth_cache, get_active_profile_id, load_accounts, save_accounts, 
    has_any_downloads, delete_all_downloads, has_any_source, delete_source_folder, fetch_player_textures,
    is_minecraft_window_visible, is_fullscreen_app_active, get_desktop_dir, get_start_menu_programs_dir, get_applications_dir,
    create_windows_shortcut, create_windows_shortcut_detailed, create_macos_shortcut,
    calculate_locator_bar_color, get_windows_linked_microsoft_accounts,
    build_profile_dirs, analyze_import_directory, import_profile_from_directory, enforce_single_version_for_profile,
    import_worlds_to_profile, import_mods_to_profile, inspect_profile_directory_links,
    ensure_profile_links, sync_profile_mirror_links_back, get_profile_stats, rename_profile_in_config, duplicate_profile_in_config,
    inspect_and_switch_options_to_opengl,
    make_install_queue_id, get_pending_install_queue, save_pending_install_queue, add_pending_install_items, remove_pending_install_items,
    make_latest_config_id, format_latest_config_label, format_latest_config_short_tag, get_downloaded_latest_configs, record_downloaded_latest_config,
    get_explicit_downloaded_versions, get_hidden_dependency_versions, record_downloaded_explicit_version, record_downloaded_dependency_version,
    needs_first_time_setup, mark_first_time_setup_done, discover_external_installations,
    version_manifest_cache_only,
)

import struct



# UI submodules (re-exported here to preserve all launcher.* public symbols & test patches)
from backend.ui.theme import (
    DEFAULT_PERSONALISATION,
    _build_dark_palette,
    _build_light_palette,
    _get_cache_root,
    _get_themed_svg_path,
    _load_svg_icon,
    _persist_ico_path,
    _populate_version_mode_combo,
    _render_svg_pixmap,
    _resolve_widget_dpr,
    _safe_widget_delay,
    _save_qimage_as_ico,
    _theme_tokens,
    apply_launcher_theme,
    detect_os_dark_mode,
    ensure_default_minecraft_ico,
    get_effective_is_dark,
    get_fastmcl_ico_path,
    get_fastmcl_icon,
    get_theme_window_bg_hex,
    image_to_ico,
    load_personalisation_options,
    save_personalisation_options,
    set_taskbar_progress_state,
)
from backend.ui.widgets import (
    GroupedInstallationsTree,
    InstanceLogWindow,
    LauncherLogWindow,
    LocatorBarWidget,
    _SmoothScrollFilter,
    _append_plain_log_line,
    _build_grouped_picker_controls,
    _configure_skin_webview,
    _enable_smooth_scroll,
    _format_discovered_profile_label,
    _populate_official_subprofiles_picker,
)
from backend.ui.workers import (
    LOADER_DISPLAY_NAMES,
    _DYNAMIC_LATEST_OPTIONS,
    DownloadPipelineWorker,
    _BatchInstallWorker,
    _ModLoaderBuildsWorker,
    _ModLoaderInstallWorker,
    _ModLoaderMCWorker,
    _SourceExtractWorker,
    _ThreadStdout,
    build_downloaded_version_combo_items,
    collect_profile_installed_info,
    resolve_dynamic_loader_build,
    resolve_dynamic_version_target,
    run_deletion_with_progress,
)
from backend.ui.banner import (
    ChangeSkinDialog,
    PersonalisationDialog,
    PlayerDataOptionsDialog,
    ProfileBannerWidget,
    get_animation_js,
)
from backend.ui.dialogs import (
    AccountSwitchDialog,
    AddProfileDialog,
    CreateShortcutDialog,
    DirectoriesDialog,
    DownloadModsDialog,
    FirstTimeSetupDialog,
    ModLoadersDialog,
    VersionOptionsDialog,
    WindowsLinkedAccountsDialog,
    _import_profile_entries_batch,
)

class LauncherGUI(QMainWindow):
    def __init__(self, startup_args=None):
        super().__init__()
        self.setWindowTitle("FastMCL")
        self._startup_args = startup_args
        try:
            self.setWindowIcon(get_fastmcl_icon())
        except Exception:
            pass

        self.is_offline = False
        self.browser_window = None
        self.process = None
        self._step_worker = None
        self._pipeline_worker = None
        self.auth_data = get_auth_cache()
        self.is_just_logging_in = False
        self.is_pipeline_running = False
        self.is_authenticating = False
        self._shortcut_launch_pending = bool(getattr(startup_args, "shortcut_launch", False))
        self._pending_banner_refresh = False
        self._pending_auth_profile = None
        self._refresh_profile_id = None
        self._has_been_shown = False
        self._is_closing = False
        self._game_perf_paused = False
        config = load_launcher_config()
        self._banner_collapsed = bool(config.get("ui_collapse_banner", False))
        self._left_collapsed = bool(config.get("ui_collapse_left", False))
        self._right_collapsed = bool(config.get("ui_collapse_right", False))
        self._saved_left_w = 235
        self._saved_right_w = 245
        self._perf_poll_timer = None
        self.running_instances = []
        self._next_instance_id = 1
        self._raw_log_lines = []

        # Mod Loaders metadata loaded lazily when Tab 2 / Mod Loaders browser is opened
        self._loaders_cache = None
        self._loader_map_cache = None
        self._loader_base_names = {**LOADER_DISPLAY_NAMES, "none": "No Mods (Vanilla)"}
        self._versions_browser_widgets_ready = False
        self._active_loader_id = "none"
        self._available_versions_cache = []
        self._installed_info = {"by_loader": {}, "by_id": {}}
        self._selected_left_mc = None
        self._all_mc_versions = []
        self._all_loader_versions = []
        self._mc_req_seq = 0
        self._build_req_seq = 0
        self._realms_req_seq = 0
        self._mc_worker = None
        self._build_worker = None
        self._install_worker = None
        self._batch_install_worker = None
        self._realms_thread = None
        self._manifest_worker = None
        self._loader_workers = []
        self._syncing_mc_selection = False
        self._defer_profile_card_refresh = False
        self._profiles_tab_widget = None
        self._profiles_tab_placeholder = None
        self._profiles_tab_dirty = False
        self._versions_browser_dirty = False
        
        self.show_console = config.get("show_console", False)
        self.show_access_token = config.get("show_access_token", False)
        self.remember_version = config.get("remember_version", False)
        self.last_played_version = config.get("last_played_version", None)
        self.version_filters = config.get("version_filters", ["release"])
        self.show_downloaded_only = config.get("show_downloaded_only", False)
        self.skip_verification = config.get("skip_verification", True)
        self.dev_mode = config.get("dev_mode", False)

        # Removing all custom CSS to let the native Windows 11/10 dll (windowsvista style) 
        # render all the controls (dropdowns, progress bars, buttons) natively.
        
        # Outer Window Layout (Play Tab + Profiles & Directories Tab + bottom update status bar)
        self.central_widget = QWidget()
        self.setCentralWidget(self.central_widget)
        self.layout = QVBoxLayout(self.central_widget)
        self.layout.setContentsMargins(16, 14, 16, 14)
        self.layout.setSpacing(8)

        self.main_tabs = QTabWidget()
        self.layout.addWidget(self.main_tabs, stretch=1)

        self.play_tab_widget = QWidget()
        play_tab_layout = QVBoxLayout(self.play_tab_widget)
        play_tab_layout.setContentsMargins(0, 0, 0, 0)
        play_tab_layout.setSpacing(0)

        # Horizontal splitter: Play controls (left, scrollable) + Console Log (right)
        self.play_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.play_splitter.setChildrenCollapsible(False)
        self.play_splitter.setHandleWidth(6)
        play_tab_layout.addWidget(self.play_splitter, stretch=1)

        # Scrollable Play tab viewport so controls never go off-screen on compact or high-DPI displays
        self.play_scroll_area = QScrollArea()
        self.play_scroll_area.setWidgetResizable(True)
        self.play_scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.play_scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.play_scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        _enable_smooth_scroll(self.play_scroll_area)
        self.play_splitter.addWidget(self.play_scroll_area)

        # Collapsible Top Banner toggle container (embedded inline in main toolbar to save vertical space)
        self.layout_toggle_bar = QWidget()
        lt_h = QHBoxLayout(self.layout_toggle_bar)
        lt_h.setContentsMargins(0, 0, 0, 0)
        lt_h.setSpacing(0)

        self.toggle_banner_btn = QPushButton("▲ Hide Profile && 3D Banner")
        self.toggle_banner_btn.setCheckable(True)
        self.toggle_banner_btn.setChecked(True)
        self.toggle_banner_btn.setToolTip("Collapse or expand the top bar (3D skin model, Change Skin/Cape, Xbox/MC info & Locator Bar)")
        self.toggle_banner_btn.clicked.connect(lambda checked: self.set_banner_collapsed(not checked))
        lt_h.addWidget(self.toggle_banner_btn)

        # --- CENTER PLAY TAB CONTENT ---
        self.center_panel = QWidget()
        self.center_layout = QVBoxLayout(self.center_panel)
        self.center_layout.setContentsMargins(8, 4, 8, 4)
        self.center_layout.setSpacing(6)
        self.play_scroll_area.setWidget(self.center_panel)

        # Collapsible Top Profile Banner Area (3D model, skin button, Personalisation, MC/Xbox profile & Locator Bar)
        self.top_banner_wrapper = QWidget()
        self.top_banner_wrapper.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.banner_container = QVBoxLayout(self.top_banner_wrapper)
        self.banner_container.setContentsMargins(0, 0, 0, 0)
        self.banner_container.setSpacing(0)
        self.center_layout.addWidget(self.top_banner_wrapper)

        # Profile Preview Cards Strip + quick '+ New / Import' button
        self.profile_preview_cards: Dict[str, QFrame] = {}
        profile_strip_row = QHBoxLayout()
        profile_strip_row.setSpacing(6)
        self.profile_cards_scroll = QScrollArea()
        self.profile_cards_scroll.setWidgetResizable(True)
        self.profile_cards_scroll.setFixedHeight(56)
        self.profile_cards_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.profile_cards_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.profile_cards_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.profile_cards_container = QWidget()
        self.profile_cards_layout = QHBoxLayout(self.profile_cards_container)
        self.profile_cards_layout.setContentsMargins(0, 0, 0, 0)
        self.profile_cards_layout.setSpacing(8)
        self.profile_cards_scroll.setWidget(self.profile_cards_container)
        profile_strip_row.addWidget(self.profile_cards_scroll, stretch=1)

        self.play_add_profile_btn = QPushButton("+ New / Import")
        self.play_add_profile_btn.setFixedHeight(44)
        self.play_add_profile_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_add_profile_btn.setToolTip("Create a new profile or import from Official Launcher, CurseForge, Modrinth, or Prism")
        self.play_add_profile_btn.clicked.connect(self.open_add_profile_dialog)
        profile_strip_row.addWidget(self.play_add_profile_btn)
        self.center_layout.addLayout(profile_strip_row)

        # Main Controls Toolbar (Settings | Folder Links | Create Shortcut | Login | Switch Account | Logout)
        self.top_layout = QHBoxLayout()
        self.options_btn = QPushButton("Settings")
        self.options_btn.setToolTip("Version filters, theme personalisation, console & launcher options")
        self.options_btn.clicked.connect(self.open_options_dialog)

        self.dirs_btn = QPushButton("Folder Links")
        self.dirs_btn.setToolTip("Manage profile folders, world/mod sharing links, and disk storage")
        self.dirs_btn.clicked.connect(self.open_directories_dialog)

        self.shortcut_btn = QPushButton("Create Shortcut")
        self.shortcut_btn.setToolTip("Create a Desktop shortcut or pin to Start Menu for a profile, version, or world")
        self.shortcut_btn.clicked.connect(self.open_create_shortcut_dialog)

        self.login_btn = QPushButton("Sign In")
        self.login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.login_btn.clicked.connect(self.do_login)

        self.switch_account_btn = QPushButton("Switch Account")
        self.switch_account_btn.clicked.connect(self.switch_account)
        self.logout_btn = QPushButton("Logout")
        self.logout_btn.clicked.connect(self.logout)

        # Hide logout button if there is no valid auth cache
        import os, json, time
        accounts = load_accounts()
        is_expired = False
        active_id = accounts.get("active_profile")
        if not isinstance(self.auth_data, dict) or not self.auth_data.get("mc_access_token"):
            self.auth_data = get_auth_cache()
        is_logged_in = bool(
            isinstance(self.auth_data, dict)
            and self.auth_data.get("mc_access_token")
        )
        if not is_logged_in and active_id and isinstance((accounts.get("profiles") or {}).get(active_id), dict):
            prof_entry = accounts["profiles"][active_id]
            is_logged_in = bool(prof_entry.get("mc_access_token"))

        self.logout_btn.setVisible(is_logged_in)
        self.switch_account_btn.setVisible(is_logged_in)
        self.login_btn.setVisible(not is_logged_in or is_expired)

        self.top_layout.addWidget(self.options_btn)
        self.top_layout.addWidget(self.dirs_btn)
        self.top_layout.addWidget(self.shortcut_btn)
        self.top_layout.addWidget(self.layout_toggle_bar)
        self.top_layout.addStretch()
        self.top_layout.addWidget(self.login_btn)
        self.top_layout.addWidget(self.switch_account_btn)
        self.top_layout.addWidget(self.logout_btn)
        self.center_layout.addLayout(self.top_layout)

        # Clean Play Launch Console Card (Version + Install Versions helper + Quick Play + Primary Play button)
        self.play_launch_card = QFrame()
        self.play_launch_card.setObjectName("playLaunchCard")
        plc_v = QVBoxLayout(self.play_launch_card)
        plc_v.setContentsMargins(12, 10, 12, 10)
        plc_v.setSpacing(8)

        # Downloaded Versions Selector Row (placed BELOW Options / Directories / Switch Account / Logout!)
        self.downloaded_ver_layout = QHBoxLayout()
        self.version_label = QLabel("Downloaded Versions:")
        self.version_label.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.version_combo = QComboBox()
        self.version_combo.setMinimumHeight(32)
        self.version_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.version_combo.setMinimumContentsLength(20)
        self.version_combo.setMinimumWidth(160)
        self.version_combo.currentIndexChanged.connect(self.on_version_changed)
        self.play_install_hint_btn = QPushButton("Browse && Install Versions →")
        self.play_install_hint_btn.setMinimumHeight(32)
        self.play_install_hint_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_install_hint_btn.setToolTip("Download Minecraft vanilla or Fabric/Forge/NeoForge/Quilt builds")
        self.play_install_hint_btn.clicked.connect(self.open_versions_browser_tab)
        self.downloaded_ver_layout.addWidget(self.version_label)
        self.downloaded_ver_layout.addWidget(self.version_combo, stretch=1)
        self.downloaded_ver_layout.addWidget(self.play_install_hint_btn)
        plc_v.addLayout(self.downloaded_ver_layout)

        # Action row will be inserted right inside play_launch_card cleanly below!
        self._play_launch_card_layout = plc_v
        self.center_layout.addWidget(self.play_launch_card)

        # Install & Launch Queue Strip on Play Tab (view-only + 2 checkboxes + remove; add/edit in Profiles -> Versions)
        self.play_queue_group = QGroupBox("Queued Versions (Select Just Install vs Launch && Install)")
        pq_v = QVBoxLayout(self.play_queue_group)
        pq_v.setContentsMargins(8, 6, 8, 6)
        pq_v.setSpacing(4)

        self.play_install_queue_tree = QTreeWidget()
        self.play_install_queue_tree.setColumnCount(3)
        self.play_install_queue_tree.setHeaderLabels(["Queued Version / Profile", "Just Install", "Launch & Install"])
        self.play_install_queue_tree.setRootIsDecorated(False)
        self.play_install_queue_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        hdr = self.play_install_queue_tree.header()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.play_install_queue_tree.setMinimumHeight(44)
        self.play_install_queue_tree.setMaximumHeight(68)
        self.play_install_queue_tree.itemChanged.connect(self._on_play_queue_item_changed)
        pq_v.addWidget(self.play_install_queue_tree)

        pq_btns = QHBoxLayout()
        pq_btns.setSpacing(6)
        self.play_run_queue_btn = QPushButton("▶ Run Checked (Install / Launch)")
        self.play_run_queue_btn.setToolTip("Install checked 'Just Install' items on their profiles and launch checked 'Launch & Install' items")
        self.play_run_queue_btn.clicked.connect(self._play_tab_run_queue)
        self.play_remove_queue_btn = QPushButton("Remove")
        self.play_remove_queue_btn.setToolTip("Remove selected item(s) from the queue")
        self.play_remove_queue_btn.clicked.connect(self._play_tab_remove_queued)
        self.play_browse_versions_btn = QPushButton("Manage Queue in Versions...")
        self.play_browse_versions_btn.setToolTip("Open Profiles & Directories -> Versions tab to add or modify queued versions")
        self.play_browse_versions_btn.clicked.connect(self.open_versions_browser_tab)
        pq_btns.addWidget(self.play_run_queue_btn)
        pq_btns.addWidget(self.play_remove_queue_btn)
        pq_btns.addStretch()
        pq_btns.addWidget(self.play_browse_versions_btn)
        pq_v.addLayout(pq_btns)
        self.play_queue_group.setVisible(False)
        self.center_layout.addWidget(self.play_queue_group)

        # Defer duplicate card rebuilds during construction until single apply_theme() pass
        self._defer_profile_card_refresh = True
        self.reload_profiles_combo()

        # Bottom Step & Task Progress Bars (added to root layout below tabs!)
        self.step_progress_bar = QProgressBar()
        self.step_progress_bar.setTextVisible(True)
        self.step_progress_bar.setRange(0, 100)
        self.step_progress_bar.setValue(0)
        self.step_progress_bar.setVisible(False)

        self.task_progress_bar = QProgressBar()
        self.task_progress_bar.setTextVisible(True)
        self.task_progress_bar.setRange(0, 100)
        self.task_progress_bar.setValue(0)
        self.task_progress_bar.setFormat("Current Task: %p%")
        self.task_progress_bar.setVisible(False)
        
        self.banner_widget = None
        if self._shortcut_launch_pending:
            self.step_progress_bar.setVisible(True)
            self.step_progress_bar.setRange(0, 0)
            self.step_progress_bar.setFormat("Preparing shortcut launch...")
        elif is_logged_in:
            self.step_progress_bar.setVisible(True)
            self.step_progress_bar.setValue(10)
            self.step_progress_bar.setFormat("Loading profile and textures... (%p%)")
        QTimer.singleShot(0, self.update_profile_banner)

        # Console Output (docked along the right side of the Play tab)
        self.console_panel = QWidget()
        self.console_panel.setMinimumWidth(260)
        console_v = QVBoxLayout(self.console_panel)
        console_v.setContentsMargins(6, 4, 6, 4)
        console_v.setSpacing(4)
        console_hdr = QHBoxLayout()
        console_hdr.setContentsMargins(0, 0, 0, 0)
        console_title = QLabel("Console Log")
        console_title.setStyleSheet("font-weight: bold;")
        console_hdr.addWidget(console_title)
        console_hdr.addStretch(1)
        self.log_window = None
        self.pop_log_btn = QPushButton("Pop Out Log")
        self.pop_log_btn.setToolTip("Show the log in its own window")
        self.pop_log_btn.clicked.connect(self.toggle_log_popout)
        self.pop_log_btn.setVisible(self.show_console)
        console_hdr.addWidget(self.pop_log_btn)
        console_v.addLayout(console_hdr)

        self.results_text = QTextEdit()
        self.results_text.setReadOnly(True)
        self.results_text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.results_text.setVisible(self.show_console)
        console_v.addWidget(self.results_text, stretch=1)

        self.console_panel.setVisible(self.show_console)
        self.play_splitter.addWidget(self.console_panel)
        self.play_splitter.setStretchFactor(0, 3)
        self.play_splitter.setStretchFactor(1, 2)
        self.play_splitter.setSizes([660, 340])

        # Status Label & Warning Label (grouped cleanly inside play_launch_card)
        initial_status = (
            "Preparing shortcut launch..."
            if self._shortcut_launch_pending
            else ("Loading profile and textures..." if is_logged_in else "Ready to launch.")
        )
        self.status_label = QLabel(initial_status)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumWidth(0)

        self.warning_label = QLabel("Warning: This specific version will not automatically update.")
        self.warning_label.setStyleSheet("color: #cc8800; font-style: italic;")
        self.warning_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.warning_label.setWordWrap(True)
        self.warning_label.setVisible(False)

        # Play Button and Stop Button Layout (placed cleanly inside play_launch_card!)
        self.action_layout = QHBoxLayout()
        self.action_layout.setSpacing(8)
        self.play_button = QPushButton("▶  PLAY MINECRAFT")
        self.play_button.setMinimumHeight(38)
        self.play_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_button.clicked.connect(self.start_launch_sequence)

        self.stop_button = QPushButton("Stop Game")
        self.stop_button.setMinimumHeight(38)
        self.stop_button.setStyleSheet("color: #cc0000; font-weight: bold;")
        self.stop_button.clicked.connect(self.stop_running_games)
        self.stop_button.setVisible(False)

        self.setup_quick_play()
        self.action_layout.addWidget(self.play_button, stretch=3)
        self.action_layout.addWidget(self.stop_button, stretch=1)
        if hasattr(self, "_play_launch_card_layout"):
            self._play_launch_card_layout.addLayout(self.action_layout)
            self._play_launch_card_layout.addWidget(self.status_label)
            self._play_launch_card_layout.addWidget(self.warning_label)
        else:
            self.center_layout.addLayout(self.action_layout)
            self.center_layout.addWidget(self.status_label)
            self.center_layout.addWidget(self.warning_label)

        # Running Minecraft Instances section (shown when >1 instance is running)
        self.instances_group = QGroupBox("Running Minecraft Instances")
        self.instances_layout = QVBoxLayout(self.instances_group)
        self.instances_layout.setContentsMargins(10, 8, 10, 8)
        self.instances_layout.setSpacing(6)
        self.instances_group.setVisible(False)
        self.center_layout.addWidget(self.instances_group)
        
        # Responsive minimum width guard + flexible trailing stretch
        self.dummy_width_widget = QWidget()
        self.dummy_width_widget.setMinimumWidth(480)
        self.dummy_width_widget.setFixedHeight(0)
        self.center_layout.addWidget(self.dummy_width_widget)
        self.center_layout.addStretch(1)

        # Add Play tab upfront and construct Profiles & Content lazily on first switch/access
        self._profiles_tab_widget = None
        self._profiles_tab_placeholder = QWidget()
        self._profiles_tab_placeholder.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.main_tabs.addTab(self.play_tab_widget, "▶  Play")
        self.main_tabs.addTab(self._profiles_tab_placeholder, "📦  Profiles && Content")
        self.main_tabs.currentChanged.connect(self._on_main_tab_changed)

        # Put both progress bars at the very bottom of the window (below Play & Profiles tabs!)
        self.layout.addWidget(self.step_progress_bar)
        self.layout.addWidget(self.task_progress_bar)

        # Restore persisted banner collapse preference cleanly and hide banner toggle when logged out
        self._sync_banner_visibility_and_toggle()
        if self._banner_collapsed:
            self.set_banner_collapsed(True, persist=False, update_size=False)

        self.update_window_size(shrink_to_fit=(self._banner_collapsed or not is_logged_in))
        
        # Pipeline State
        self.pipeline_steps = []
        self.current_step = 0
        self.selected_version = "1.21.1"
        
        self.load_versions(defer_versions_browser=True, startup_cache_only=True)
        if self._has_profiles_tab():
            self.select_loader("none")
        else:
            self._active_loader_id = "none"
            self._versions_browser_dirty = True
        self.refresh_play_install_queue()

        if self._startup_args:
            self.apply_startup_args(self._startup_args)

        # Start non-blocking background auth refresh process immediately when logged in
        if is_logged_in and not is_expired:
            self._refresh_profile_id = get_active_profile_id()
            self._start_background_auth_refresh()

        _safe_widget_delay(self, 60, self._start_background_manifest_refresh)

        # Run startup garbage collection after UI is shown
        QTimer.singleShot(100, self.run_startup_garbage_collection)

        # Update status row (bottom of the window), changelog after updates, and requirements check
        try:
            from launcher_update import UpdateController
            self.update_controller = UpdateController(self)
        except Exception as e:
            print(f"[Warning] Update checker unavailable: {e}")

        # Populate profile cards cleanly once via apply_theme() at the end of __init__
        self._defer_profile_card_refresh = False
        self.apply_theme()

        # Periodically monitor running games / fullscreen apps / window visibility to pause heavy 3D WebGL & timers
        self._perf_poll_timer = QTimer(self)
        self._perf_poll_timer.setInterval(1500)
        self._perf_poll_timer.timeout.connect(self._evaluate_game_performance_mode)
        self._perf_poll_timer.start()

    @property
    def _loaders(self):
        if self._loaders_cache is None:
            self._loaders_cache = download_mod_loaders.list_mod_loaders()
            self._loader_map_cache = {item["id"]: item for item in self._loaders_cache}
        return self._loaders_cache

    @property
    def _loader_map(self):
        if self._loader_map_cache is None:
            _ = self._loaders
        return self._loader_map_cache

    def _has_versions_browser_widgets(self) -> bool:
        return bool(getattr(self, "_versions_browser_widgets_ready", False))

    def _ensure_versions_browser_widgets(self):
        if getattr(self, "_versions_browser_widgets_ready", False):
            return
        self._versions_browser_widgets_ready = True

        self.left_versions_panel = QGroupBox("Minecraft Versions (Multi-Select)")
        self.left_versions_panel.setMinimumWidth(220)
        left_panel_layout = QVBoxLayout(self.left_versions_panel)
        left_panel_layout.setContentsMargins(8, 10, 8, 8)
        left_panel_layout.setSpacing(6)

        self.mc_search_edit = QLineEdit()
        self.mc_search_edit.setPlaceholderText("Search Minecraft version...")
        self.mc_search_edit.textChanged.connect(self._filter_mc_versions_panel)
        left_panel_layout.addWidget(self.mc_search_edit)

        self.mc_versions_list = QListWidget()
        _enable_smooth_scroll(self.mc_versions_list)
        self.mc_versions_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.mc_versions_list.currentItemChanged.connect(self._on_left_mc_version_selected)
        self.mc_versions_list.itemSelectionChanged.connect(lambda: self._update_mod_loader_buttons())
        left_panel_layout.addWidget(self.mc_versions_list, stretch=1)

        self.right_loader_panel = QGroupBox("Mod Loader Versions")
        self.right_loader_panel.setMinimumWidth(220)
        right_panel_layout = QVBoxLayout(self.right_loader_panel)
        right_panel_layout.setContentsMargins(8, 10, 8, 8)
        right_panel_layout.setSpacing(6)

        ldr_ctrl_layout = QHBoxLayout()
        self.loader_search_edit = QLineEdit()
        self.loader_search_edit.setPlaceholderText("Filter loader builds...")
        self.loader_search_edit.textChanged.connect(self._filter_loader_versions_panel)
        self.loader_refresh_btn = QPushButton("Refresh")
        self.loader_refresh_btn.setToolTip("Refresh versions from official loader index")
        self.loader_refresh_btn.clicked.connect(self._on_loader_refresh_clicked)
        ldr_ctrl_layout.addWidget(self.loader_search_edit, stretch=1)
        ldr_ctrl_layout.addWidget(self.loader_refresh_btn)
        right_panel_layout.addLayout(ldr_ctrl_layout)

        self.loader_versions_list = QListWidget()
        _enable_smooth_scroll(self.loader_versions_list)
        self.loader_versions_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.loader_versions_list.currentItemChanged.connect(lambda _c, _p: self._update_mod_loader_buttons())
        self.loader_versions_list.itemSelectionChanged.connect(lambda: self._update_mod_loader_buttons())
        self.loader_versions_list.itemDoubleClicked.connect(lambda _it: self._profiles_tab_widget._queue_selected_multi() if self._has_profiles_tab() else None)
        right_panel_layout.addWidget(self.loader_versions_list, stretch=1)

        self.loader_install_status = QLabel("Select a Mod Loader above to view builds.")
        self.loader_install_status.setWordWrap(True)
        right_panel_layout.addWidget(self.loader_install_status)

        self.mod_loaders_group = QGroupBox("Choose Vanilla or Mod Loader")
        ml_vbox = QVBoxLayout(self.mod_loaders_group)
        ml_vbox.setContentsMargins(10, 10, 10, 8)
        ml_vbox.setSpacing(6)

        self.loader_buttons: Dict[str, QRadioButton] = {}
        self.loader_btn_group = QButtonGroup(self)
        self.loader_btn_group.setExclusive(True)

        primary_row = QHBoxLayout()
        primary_row.setSpacing(12)

        self.no_mods_btn = QRadioButton("No Mods (Vanilla) (0)")
        self.no_mods_btn.setChecked(True)
        self.no_mods_btn.setToolTip("Play standard unmodded vanilla Minecraft")
        self.no_mods_btn.clicked.connect(lambda _c=False: self.select_loader("none"))
        self.loader_btn_group.addButton(self.no_mods_btn)
        self.loader_buttons["none"] = self.no_mods_btn
        primary_row.addWidget(self.no_mods_btn)

        primary_ids = {"fabric", "forge", "neoforge", "quilt"}
        self._secondary_loader_ids: set[str] = set()
        secondary_infos: list[dict] = []
        for info in self._loaders:
            lid = info["id"]
            rb = QRadioButton(f"{info['name']} (0)")
            rb.setToolTip(info["description"])
            rb.clicked.connect(lambda _c=False, k=lid: self.select_loader(k))
            self.loader_btn_group.addButton(rb)
            self.loader_buttons[lid] = rb
            if lid in primary_ids:
                primary_row.addWidget(rb)
            else:
                self._secondary_loader_ids.add(lid)
                secondary_infos.append(info)
        primary_row.addStretch()
        ml_vbox.addLayout(primary_row)

        if secondary_infos:
            sec_bar = QHBoxLayout()
            self.more_loaders_toggle_btn = QPushButton(f"▸  More / Legacy Loaders ({len(secondary_infos)})")
            self.more_loaders_toggle_btn.setCheckable(True)
            self.more_loaders_toggle_btn.setChecked(False)
            self.more_loaders_toggle_btn.setFlat(True)
            self.more_loaders_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.more_loaders_toggle_btn.setStyleSheet("text-align: left; font-size: 11px; padding: 2px 4px;")
            sec_bar.addWidget(self.more_loaders_toggle_btn)
            sec_bar.addStretch()
            ml_vbox.addLayout(sec_bar)

            self.more_loaders_container = QWidget()
            self.more_loaders_container.setVisible(False)
            ml_grid = QGridLayout(self.more_loaders_container)
            ml_grid.setContentsMargins(0, 2, 0, 2)
            ml_grid.setHorizontalSpacing(12)
            ml_grid.setVerticalSpacing(4)
            ml_cols = 4
            for pos, info in enumerate(secondary_infos):
                rb = self.loader_buttons[info["id"]]
                ml_grid.addWidget(rb, pos // ml_cols, pos % ml_cols)
            ml_vbox.addWidget(self.more_loaders_container)

            def _on_more_loaders_toggled(checked: bool):
                self.more_loaders_container.setVisible(checked)
                self.more_loaders_toggle_btn.setText(
                    ("▾  " if checked else "▸  ") + f"More / Legacy Loaders ({len(secondary_infos)})"
                )

            self.more_loaders_toggle_btn.toggled.connect(_on_more_loaders_toggled)

        self.loader_desc_label = QLabel("No Mods (Vanilla): Standard unmodded Minecraft.")
        self.loader_desc_label.setWordWrap(True)
        ml_vbox.addWidget(self.loader_desc_label)

        self.local_file_box = QGroupBox("Custom Mod / Java Agent File")
        lf_layout = QFormLayout(self.local_file_box)
        lf_row = QHBoxLayout()
        self.local_file_edit = QLineEdit()
        self.local_file_edit.setPlaceholderText("Select local .jar or .zip file...")
        self.local_file_edit.textChanged.connect(lambda _t: self._update_mod_loader_buttons())
        self.browse_local_btn = QPushButton("Browse...")
        self.browse_local_btn.clicked.connect(self._browse_loader_local_file)
        lf_row.addWidget(self.local_file_edit, stretch=1)
        lf_row.addWidget(self.browse_local_btn)
        lf_layout.addRow("File:", lf_row)
        self.agent_args_edit = QLineEdit()
        self.agent_args_edit.setPlaceholderText("Optional Java Agent arguments (after '=')")
        lf_layout.addRow("Agent Args:", self.agent_args_edit)
        self.local_file_box.setVisible(False)
        ml_vbox.addWidget(self.local_file_box)
        self._update_loader_option_counts()

    _LAZY_BROWSER_WIDGETS = {
        "left_versions_panel", "right_loader_panel", "mod_loaders_group",
        "mc_versions_list", "loader_versions_list", "loader_buttons", "loader_btn_group",
        "no_mods_btn", "more_loaders_toggle_btn", "more_loaders_container",
        "local_file_box", "local_file_edit", "browse_local_btn", "agent_args_edit",
        "mc_search_edit", "loader_search_edit", "loader_refresh_btn",
        "loader_install_status", "loader_desc_label",
    }

    def __getattr__(self, name: str):
        if name in self._LAZY_BROWSER_WIDGETS:
            self._ensure_versions_browser_widgets()
            return object.__getattribute__(self, name)
        raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")

    def _has_profiles_tab(self) -> bool:
        return getattr(self, "_profiles_tab_widget", None) is not None

    def _ensure_profiles_tab(self):
        pt = getattr(self, "_profiles_tab_widget", None)
        if pt is not None:
            return pt
        self._ensure_versions_browser_widgets()
        from backend.ui.profiles_tab import ProfilesManagerTab

        pt = ProfilesManagerTab(self)
        self._profiles_tab_widget = pt
        if hasattr(self, "main_tabs") and getattr(self, "_profiles_tab_placeholder", None) is not None:
            idx = self.main_tabs.indexOf(self._profiles_tab_placeholder)
            if idx >= 0:
                was_cur = self.main_tabs.currentIndex() == idx
                self.main_tabs.blockSignals(True)
                self.main_tabs.removeTab(idx)
                self.main_tabs.insertTab(idx, pt, "📦  Profiles && Content")
                if was_cur:
                    self.main_tabs.setCurrentIndex(idx)
                self.main_tabs.blockSignals(False)
            self._profiles_tab_placeholder.deleteLater()
            self._profiles_tab_placeholder = None
        on_tab = bool(hasattr(self, "main_tabs") and self.main_tabs.currentWidget() is pt)
        pol = QSizePolicy.Policy.Preferred if on_tab else QSizePolicy.Policy.Ignored
        pt.setSizePolicy(pol, pol)
        if hasattr(pt, "apply_theme_styles"):
            pt.apply_theme_styles(get_effective_is_dark())
        if getattr(self, "_versions_browser_dirty", False):
            self._flush_versions_browser_if_dirty()
        elif getattr(self, "_active_loader_id", "none") == "none" and not getattr(self, "_all_mc_versions", None):
            self._populate_mc_versions_for_none()
        return pt

    @property
    def profiles_tab(self):
        return self._ensure_profiles_tab()

    def _start_background_auth_refresh(self):
        if getattr(self, "_is_closing", False):
            return
        if self._is_launch_or_auth_busy() or getattr(self, "refresh_process", None) is not None:
            return
        prof_id = getattr(self, "_refresh_profile_id", None) or get_active_profile_id()
        self._refresh_profile_id = prof_id
        self.refresh_process = QProcess()
        self.refresh_process.setProgram(get_python_cli_executable())
        refresh_head = "--internal-ms-auth" if getattr(sys, "frozen", False) else get_script_path("ms_accounts.py")
        self.refresh_process.setArguments([refresh_head, "--json", "--silent", "--profile", prof_id])
        self.refresh_process.readyReadStandardOutput.connect(self.handle_refresh_stdout)
        self.refresh_process.start()

    def _start_background_manifest_refresh(self):
        if getattr(self, "_is_closing", False) or getattr(self, "_manifest_worker", None) is not None:
            return
        if self._is_launch_or_auth_busy():
            return
        # Skip network fetch if manifest is already fresh (<30 min) on disk/memory
        try:
            import time as _t
            cache_file = ROOT_DIR / ".cache" / "version_manifest.json"
            if getattr(self, "_available_versions_cache", None) and cache_file.exists():
                if (_t.time() - cache_file.stat().st_mtime) < 1800:
                    return
        except Exception:
            pass

        parent_ref = self

        class _ManifestRefreshWorker(QtCore.QThread):
            ready = QtCore.pyqtSignal(list)

            def run(self_w):
                try:
                    vers = list(get_available_versions() or [])
                except Exception:
                    vers = []
                self_w.ready.emit(vers)

        worker = _ManifestRefreshWorker(self)
        self._manifest_worker = worker

        def _on_done(vers: list):
            if parent_ref._manifest_worker is worker:
                parent_ref._manifest_worker = None
            if vers and vers != getattr(parent_ref, "_available_versions_cache", []):
                parent_ref._available_versions_cache = vers
                parent_ref.load_versions(defer_versions_browser=not parent_ref._has_profiles_tab())

        worker.ready.connect(_on_done)
        self._track_and_start_loader_worker(worker)

    def _is_launch_or_auth_busy(self) -> bool:
        return bool(
            getattr(self, "is_pipeline_running", False)
            or getattr(self, "is_authenticating", False)
            or getattr(self, "_shortcut_launch_pending", False)
        )

    def _apply_step_progress(self, current_step: int, total_steps: int, step_name: str, task_percent: float, status_str: str):
        tot = max(1, int(total_steps))
        cur = max(1, min(tot, int(current_step)))
        pct_task = max(0.0, min(100.0, float(task_percent)))
        base_percent = ((cur - 1) / tot) * 100.0
        added_percent = (pct_task / 100.0) * (100.0 / tot)
        overall = int(max(0, min(100, round(base_percent + added_percent))))
        if getattr(self, "_monotonic_progress_active", False):
            overall = max(int(getattr(self, "_max_launch_pct", 0)), overall)
            self._max_launch_pct = overall
        self.step_progress_bar.setVisible(True)
        self.step_progress_bar.setRange(0, 100)
        self.step_progress_bar.setValue(overall)
        self.step_progress_bar.setFormat(f"Step {cur}/{tot} - %p%")
        self.task_progress_bar.setVisible(True)
        self.task_progress_bar.setRange(0, 100)
        self.task_progress_bar.setValue(int(round(pct_task)))
        self.task_progress_bar.setFormat("Current Task: %p%")
        if status_str:
            self.status_label.setText(status_str)

    def _update_auth_progress(self, sub_pct: float, task_msg: str = ""):
        clamped_sub = max(float(getattr(self, "_auth_sub_pct", 0.0)), max(0.0, min(100.0, float(sub_pct))))
        self._auth_sub_pct = clamped_sub
        if getattr(self, "_auth_from_launch", False):
            auth_step = 1 + int(getattr(self, "_launch_step_offset", 0))
            total_steps = max(auth_step + 1, int(getattr(self, "_launch_total_steps", 6)))
            self._apply_step_progress(auth_step, total_steps, "Authentication", clamped_sub, task_msg)
            return
        pct_int = int(round(clamped_sub))
        if getattr(self, "_monotonic_progress_active", False):
            pct_int = max(int(getattr(self, "_max_launch_pct", 0)), pct_int)
            self._max_launch_pct = pct_int
        tp = getattr(self, "task_progress_bar", None)
        if hasattr(tp, "setVisible"):
            tp.setVisible(False)
        sp = getattr(self, "step_progress_bar", None)
        if hasattr(sp, "setVisible"):
            sp.setVisible(True)
            sp.setRange(0, 100)
            sp.setValue(pct_int)
            fmt_msg = task_msg or "Authenticating with Microsoft..."
            sp.setFormat(f"{fmt_msg} (%p%)")
        st = getattr(self, "status_label", None)
        if task_msg and hasattr(st, "setText"):
            st.setText(task_msg)

    def _is_external_minecraft_foreground(self) -> bool:
        """Return True if an external Minecraft game window currently has OS foreground focus (Windows)."""
        if os.name != "nt":
            return False
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            fg = user32.GetForegroundWindow()
            if not fg or not user32.IsWindowVisible(fg):
                return False
            fg_pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid))
            pid_val = int(fg_pid.value)
            if pid_val == os.getpid():
                return False
            length = user32.GetWindowTextLengthW(fg)
            if length <= 0 or length > 256:
                return False
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(fg, buf, length + 1)
            title = buf.value.strip().lower()
            if not title or "fastmcl" in title or not title.startswith("minecraft"):
                return False

            # Match actual Minecraft game window classes / Java/Bedrock binaries rather than browser tabs or folders
            cls_buf = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(fg, cls_buf, 128)
            cls_name = cls_buf.value.strip()
            if cls_name in ("GLFW30", "LWJGL", "SunAwtFrame"):
                return True

            proc_exe = ""
            try:
                h_proc = kernel32.OpenProcess(0x1000, False, pid_val)  # PROCESS_QUERY_LIMITED_INFORMATION
                if h_proc:
                    try:
                        p_buf = ctypes.create_unicode_buffer(1024)
                        p_len = wintypes.DWORD(1024)
                        if kernel32.QueryFullProcessImageNameW(h_proc, 0, p_buf, ctypes.byref(p_len)):
                            proc_exe = os.path.basename(p_buf.value).lower()
                    finally:
                        kernel32.CloseHandle(h_proc)
            except Exception:
                pass
            return proc_exe in ("javaw.exe", "java.exe", "minecraft.windows.exe")
        except Exception:
            return False

    def _evaluate_game_performance_mode(self):
        """Pause heavy 3D skin rendering & locator bar timers while Minecraft or any fullscreen game is active."""
        try:
            has_running_mc = bool(getattr(self, "running_instances", []))
            has_shown = getattr(self, "_has_been_shown", False)
            is_hidden_or_min = bool(self.windowState() & Qt.WindowState.WindowMinimized) or (has_shown and not self.isVisible())
            is_fullscreen_other = False
            is_fg_mc = False

            # Never treat our own active foreground window as covered by an external game/fullscreen app
            is_self_active = bool(self.isActiveWindow()) if hasattr(self, "isActiveWindow") else False
            if has_shown and not has_running_mc and not is_hidden_or_min and not is_self_active:
                if os.name == "nt":
                    is_fg_mc = self._is_external_minecraft_foreground()
                    if not is_fg_mc:
                        is_fullscreen_other = is_fullscreen_app_active(exclude_pid=os.getpid())
                elif sys.platform == "darwin":
                    app = QApplication.instance()
                    if app and app.applicationState() != Qt.ApplicationState.ApplicationActive:
                        if not getattr(self, "_macos_fs_probe_disabled", False):
                            try:
                                is_fullscreen_other = is_fullscreen_app_active(exclude_pid=os.getpid())
                            except Exception:
                                self._macos_fs_probe_disabled = True

            should_pause = has_running_mc or is_hidden_or_min or bool(getattr(self, "_banner_collapsed", False)) or is_fullscreen_other or is_fg_mc
            if should_pause == getattr(self, "_game_perf_paused", False):
                return
            self._game_perf_paused = should_pause
            bw = getattr(self, "banner_widget", None)
            if bw:
                if should_pause and hasattr(bw, "pause_for_game"):
                    bw.pause_for_game()
                elif not should_pause and hasattr(bw, "resume_from_game"):
                    bw.resume_from_game()
            if not should_pause and getattr(self, "_pending_banner_refresh", False) and not self._is_launch_or_auth_busy():
                self._pending_banner_refresh = False
                prev_status = self.status_label.text() if hasattr(self, "status_label") else ""
                self.update_profile_banner()
                if prev_status and prev_status not in ("Loading profile and textures...", "Preparing shortcut launch...", "Profile ready"):
                    self.status_label.setText(prev_status)
        except Exception:
            pass

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.WindowStateChange, QEvent.Type.ActivationChange):
            QTimer.singleShot(0, self._evaluate_game_performance_mode)

    def showEvent(self, event):
        self._has_been_shown = True
        super().showEvent(event)
        QTimer.singleShot(50, self._evaluate_game_performance_mode)

    def hideEvent(self, event):
        super().hideEvent(event)
        QTimer.singleShot(0, self._evaluate_game_performance_mode)

    def apply_theme(self):
        is_dark = apply_launcher_theme()
        if getattr(self, "warning_label", None):
            warn_col = "#ffb347" if is_dark else "#cc8800"
            self.warning_label.setStyleSheet(f"color: {warn_col}; font-style: italic;")
        if getattr(self, "stop_button", None):
            stop_col = "#ff6b6b" if is_dark else "#cc0000"
            self.stop_button.setStyleSheet(f"color: {stop_col}; font-weight: bold;")
        self._apply_redesign_theme(is_dark)
        if self._has_profiles_tab() and hasattr(self._profiles_tab_widget, "apply_theme_styles"):
            self._profiles_tab_widget.apply_theme_styles(is_dark)
        if getattr(self, "banner_widget", None) and hasattr(self.banner_widget, "apply_theme"):
            self.banner_widget.apply_theme(is_dark)
        if getattr(self, "update_controller", None) and hasattr(self.update_controller, "apply_theme"):
            self.update_controller.apply_theme(is_dark)
        if getattr(self, "running_instances", None) and hasattr(self, "update_instances_ui"):
            self.update_instances_ui()
        if hasattr(self, "profile_cards_container"):
            self.refresh_profile_cards()

    def _apply_redesign_theme(self, is_dark: Optional[bool] = None):
        """Style primary Play cards, CTAs, and helper buttons cleanly for Light & Dark themes."""
        t = _theme_tokens(is_dark)
        if hasattr(self, "play_launch_card"):
            self.play_launch_card.setStyleSheet(
                f"QFrame#playLaunchCard {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 9px; }}"
            )
        if hasattr(self, "play_button"):
            self.play_button.setStyleSheet(
                f"QPushButton {{ background: {t['play_bg']}; color: #ffffff; font-weight: bold; font-size: 13px; border-radius: 6px; border: none; padding: 6px 14px; }}"
                f"QPushButton:hover {{ background: {t['play_hover']}; }}"
                f"QPushButton:disabled {{ background: {t['chip_bg']}; color: {t['muted']}; }}"
            )
        if hasattr(self, "login_btn"):
            self.login_btn.setStyleSheet(
                f"QPushButton {{ background: {t['accent']}; color: #ffffff; font-weight: bold; border-radius: 5px; border: none; padding: 4px 12px; }}"
                f"QPushButton:hover {{ background: {t['accent_hover']}; }}"
            )
        if hasattr(self, "play_add_profile_btn"):
            self.play_add_profile_btn.setStyleSheet(
                f"QPushButton {{ background: {t['card_alt']}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 0 12px; font-weight: bold; }}"
                f"QPushButton:hover {{ border-color: {t['border_active']}; }}"
            )
        if hasattr(self, "play_install_hint_btn"):
            idx = self.version_combo.currentIndex() if hasattr(self, "version_combo") else -1
            has_dl = bool(idx >= 0 and self.version_combo.currentData() is not None)
            if not has_dl:
                self.play_install_hint_btn.setStyleSheet(
                    f"QPushButton {{ background: {t['accent']}; color: #ffffff; font-weight: bold; border-radius: 6px; border: none; padding: 4px 12px; }}"
                    f"QPushButton:hover {{ background: {t['accent_hover']}; }}"
                )
            else:
                self.play_install_hint_btn.setStyleSheet("")

    # --- Main Page Mod Loaders + Left/Right Version Split Sync ---
    def _track_and_start_loader_worker(self, worker: QtCore.QThread):
        self._loader_workers.append(worker)
        worker.finished.connect(
            lambda w=worker: self._loader_workers.remove(w) if w in self._loader_workers else None
        )
        worker.start()

    def _wait_mod_loader_workers(self):
        for w in list(getattr(self, "_loader_workers", [])):
            try:
                if w.isRunning():
                    w.wait(5000)
            except Exception:
                pass

    def _resolve_base_mc_version(self, ver_id: Optional[str]) -> Optional[str]:
        if not ver_id:
            return None
        s_ver = str(ver_id)
        if s_ver in ("latest", "latest-release", "latest-snapshot") or s_ver.startswith("latest-loader:"):
            res = resolve_dynamic_version_target(
                s_ver,
                profile_name=self.get_active_profile_name(),
                available_versions=getattr(self, "_available_versions_cache", None),
            )
            if res.get("mc_version"):
                return str(res["mc_version"])
            return None
        try:
            for root_dir in (get_dir("versions"), get_dir("base") / "versions"):
                cand = root_dir / s_ver / f"{s_ver}.json"
                if cand.is_file():
                    data = json.loads(cand.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and data.get("inheritsFrom"):
                        return str(data["inheritsFrom"])
        except Exception:
            pass
        return s_ver

    def _browse_loader_local_file(self):
        fpath, _ = QFileDialog.getOpenFileName(
            self,
            "Select Mod / Java Agent Archive",
            "",
            "Java / Mod Archives (*.jar *.zip);;All Files (*)",
        )
        if fpath:
            self.local_file_edit.setText(fpath)

    def _refresh_installed_info(self, profile_name: Optional[str] = None) -> Dict:
        """Build per-loader installed version index using current downloaded versions."""
        if profile_name is None:
            profile_name = getattr(self, "_browser_profile_name", None)
        self._installed_info = collect_profile_installed_info(profile_name=profile_name)
        if self._has_versions_browser_widgets():
            self._update_loader_option_counts()
        return self._installed_info

    def _refresh_browser_for_profile(self, pname: str):
        """Refresh the Versions & Mod Loaders browser highlights & counts for the selected profile in Profiles tab."""
        self._browser_profile_name = pname
        self._refresh_installed_info(profile_name=pname)
        if not self._has_versions_browser_widgets():
            self._versions_browser_dirty = True
            return
        if getattr(self, "_active_loader_id", "none") == "none":
            self._populate_mc_versions_for_none()
        elif getattr(self, "_all_mc_versions", None):
            self._filter_mc_versions_panel()
            if getattr(self, "_all_loader_versions", None):
                self._filter_loader_versions_panel()

    def _update_loader_option_counts(self):
        if not self._has_versions_browser_widgets():
            return
        by_loader = (self._installed_info or {}).get("by_loader") or {}
        for lid, btn in self.loader_buttons.items():
            base = self._loader_base_names.get(lid, lid)
            cnt = len((by_loader.get(lid) or {}).get("entries") or [])
            btn.setText(f"{base} ({cnt})")

    def select_loader(self, loader_id: str, refresh: bool = False):
        loader_id = (loader_id or "none").lower().strip()
        if loader_id != "none" and loader_id not in self._loader_map:
            return
        self._ensure_versions_browser_widgets()
        self._active_loader_id = loader_id
        for lid, btn in self.loader_buttons.items():
            btn.setChecked(lid == loader_id)
        if (
            loader_id in getattr(self, "_secondary_loader_ids", set())
            and hasattr(self, "more_loaders_toggle_btn")
            and not self.more_loaders_toggle_btn.isChecked()
        ):
            self.more_loaders_toggle_btn.setChecked(True)

        self._refresh_installed_info()

        if loader_id == "none":
            self.loader_desc_label.setText("No Mods (Vanilla): Standard unmodded Minecraft.")
            self.local_file_box.setVisible(False)
            self._all_loader_versions = []
            self.loader_search_edit.setEnabled(False)
            self.loader_refresh_btn.setEnabled(False)
            self.loader_versions_list.clear()
            hint_item = QListWidgetItem("No Mods (Vanilla) selected.\n\nPick a Mod Loader in the middle to install builds.")
            hint_item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.loader_versions_list.addItem(hint_item)
            self.loader_install_status.setText("Vanilla selected (no mod loader needed).")
            self._populate_mc_versions_for_none()
            # If version_combo currently holds a modded version, switch to its base vanilla MC version
            cur_ver = self.version_combo.currentData() if hasattr(self, "version_combo") else None
            base_mc = self._resolve_base_mc_version(cur_ver)
            if base_mc and base_mc != cur_ver:
                self._sync_version_combo_to_mc(base_mc)
            self._update_mod_loader_buttons()
            self.update_ui_state()
            return

        self._selected_left_mc = None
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

        self.loader_search_edit.setEnabled(True)
        self.loader_refresh_btn.setEnabled(True)
        self.loader_versions_list.clear()
        self._all_loader_versions = []
        self._reload_mc_versions_panel(refresh=refresh)

    def _on_loader_refresh_clicked(self):
        if self._active_loader_id and self._active_loader_id != "none":
            self._reload_mc_versions_panel(refresh=True)

    def _populate_mc_versions_for_none(self):
        avail = list(getattr(self, "_available_versions_cache", []) or [])
        if not avail:
            avail = list(get_available_versions() or [])
            self._available_versions_cache = avail
        installed = self._refresh_installed_info()
        vanilla_downloaded = (installed.get("by_loader") or {}).get("none", {}).get("mc_versions", set())
        entries: List[Dict] = []
        if avail:
            for v_id, v_type, _v_date in avail:
                if v_type not in self.version_filters:
                    continue
                if self.show_downloaded_only and v_id not in vanilla_downloaded:
                    continue
                entries.append({"id": v_id, "type": v_type, "stable": v_type == "release"})
        else:
            for v_id in sorted(vanilla_downloaded, reverse=True):
                entries.append({"id": v_id, "type": "release", "stable": True})
        self._all_mc_versions = entries
        self._filter_mc_versions_panel()

    def _reload_mc_versions_panel(self, refresh: bool = False):
        loader_id = self._active_loader_id
        if not loader_id or loader_id == "none":
            self._populate_mc_versions_for_none()
            return
        self._mc_req_seq += 1
        req_id = self._mc_req_seq
        include_snaps = any(t != "release" for t in self.version_filters)

        self.mc_versions_list.blockSignals(True)
        self.mc_versions_list.clear()
        loading_item = QListWidgetItem(f"Loading Minecraft versions for {self._loader_map[loader_id]['name']}...")
        loading_item.setFlags(Qt.ItemFlag.NoItemFlags)
        self.mc_versions_list.addItem(loading_item)
        self.mc_versions_list.blockSignals(False)

        self.loader_versions_list.clear()
        self.loader_install_status.setText(f"Indexing {self._loader_map[loader_id]['name']} versions...")
        self._update_mod_loader_buttons()

        worker = _ModLoaderMCWorker(req_id, loader_id, include_snaps, refresh, self)
        self._mc_worker = worker
        worker.loaded.connect(self._on_mc_versions_loaded)
        self._track_and_start_loader_worker(worker)

    def _on_mc_versions_loaded(self, req_id: int, loader_id: str, items: list, err: str):
        if req_id != self._mc_req_seq or loader_id != self._active_loader_id:
            return
        self._all_mc_versions = items
        self._filter_mc_versions_panel()
        if err:
            self.loader_install_status.setText(f"Warning loading MC versions: {err}")
        elif items:
            self.loader_install_status.setText(f"Loaded {len(items)} Minecraft version(s) for {self._loader_map[loader_id]['name']}.")
        else:
            self.loader_install_status.setText(f"No compatible MC versions found for {self._loader_map[loader_id]['name']}.")

    def _filter_mc_versions_panel(self):
        query = self.mc_search_edit.text().strip().lower()
        prev_item = self.mc_versions_list.currentItem()
        prev_id = prev_item.data(Qt.ItemDataRole.UserRole) if prev_item else None
        combo_ver = self.version_combo.currentData() if hasattr(self, "version_combo") else None
        preferred = prev_id or self._selected_left_mc or self._resolve_base_mc_version(combo_ver)

        installed = self._installed_info or self._refresh_installed_info()
        loader_installed_mcs = (installed.get("by_loader") or {}).get(self._active_loader_id, {}).get("mc_versions", set())

        # In offline mode or if remote index failed, fall back cleanly to locally installed MC versions for this loader
        source_entries = list(self._all_mc_versions)
        if not source_entries and self._active_loader_id != "none" and loader_installed_mcs:
            source_entries = [{"id": mc, "type": "release", "stable": True} for mc in sorted(loader_installed_mcs, reverse=True)]

        self._syncing_mc_selection = True
        self.mc_versions_list.blockSignals(True)
        self.mc_versions_list.clear()
        target_row = -1
        try:
            # Dynamic Latest channels directly inside Minecraft Versions list
            if not self.show_downloaded_only and source_entries:
                rel_entry = next((e for e in source_entries if e.get("type", "release") == "release"), source_entries[0])
                snap_entry = next((e for e in source_entries if e.get("type", "release") != "release"), source_entries[0])
                dyn_rows = [
                    (f"Latest Release ({rel_entry.get('id')})", "latest-release"),
                    (f"Latest Snapshot ({snap_entry.get('id')})", "latest-snapshot"),
                ]
                for dyn_label, dyn_key in dyn_rows:
                    if query and query not in dyn_label.lower() and query not in dyn_key:
                        continue
                    d_item = QListWidgetItem(dyn_label)
                    d_item.setData(Qt.ItemDataRole.UserRole, dyn_key)
                    self.mc_versions_list.addItem(d_item)
                    if preferred == dyn_key and target_row < 0:
                        target_row = self.mc_versions_list.count() - 1

            first_concrete_row = -1
            for entry in source_entries:
                mc_id = str(entry.get("id") or "")
                if query and query not in mc_id.lower():
                    continue
                is_loader_dl = mc_id in loader_installed_mcs
                if self._active_loader_id != "none" and self.show_downloaded_only and not is_loader_dl:
                    continue
                v_type = entry.get("type", "release")
                label = mc_id
                if v_type != "release":
                    label += f" ({v_type})"
                if is_loader_dl:
                    label += " [Downloaded]"
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, mc_id)
                self.mc_versions_list.addItem(item)
                if first_concrete_row < 0:
                    first_concrete_row = self.mc_versions_list.count() - 1
                if preferred and mc_id == preferred and target_row < 0:
                    target_row = self.mc_versions_list.count() - 1
        finally:
            self.mc_versions_list.blockSignals(False)
            self._syncing_mc_selection = False

        if self.mc_versions_list.count() > 0:
            if target_row < 0:
                target_row = first_concrete_row if first_concrete_row >= 0 else 0
            self.mc_versions_list.blockSignals(True)
            self.mc_versions_list.setCurrentRow(target_row)
            self.mc_versions_list.blockSignals(False)
            if self._active_loader_id != "none":
                self._on_left_mc_version_selected(self.mc_versions_list.currentItem(), None)
        else:
            msg_empty = (
                f"No downloaded {self._loader_base_names.get(self._active_loader_id, 'loader')} versions."
                if self.show_downloaded_only and self._active_loader_id != "none"
                else "No matching Minecraft versions."
            )
            empty = QListWidgetItem(msg_empty)
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.mc_versions_list.addItem(empty)
            if self._active_loader_id != "none":
                self.loader_versions_list.clear()
                r_empty = QListWidgetItem(msg_empty)
                r_empty.setFlags(Qt.ItemFlag.NoItemFlags)
                self.loader_versions_list.addItem(r_empty)
        self._update_mod_loader_buttons()

    def _sync_version_combo_to_mc(self, mc_ver: str):
        if not mc_ver or not hasattr(self, "version_combo"):
            return
        idx = self.version_combo.findData(mc_ver)
        target_mc = mc_ver
        if idx < 0 and mc_ver in ("latest-release", "latest-snapshot"):
            resolved_mc = self._resolve_dynamic_mc_from_list(mc_ver)
            if resolved_mc:
                target_mc = resolved_mc
                # Check if this dynamic channel is already downloaded under mc_ver (or don't overwrite logical key)
        if idx >= 0:
            self._selected_left_mc = None
            if self.version_combo.currentIndex() != idx:
                self._syncing_mc_selection = True
                try:
                    self.version_combo.setCurrentIndex(idx)
                finally:
                    self._syncing_mc_selection = False
                self.on_version_changed(idx)
            else:
                self.update_ui_state()
        else:
            self._selected_left_mc = mc_ver
            if not self._is_launch_or_auth_busy():
                disp_mc = (
                    f"Latest Release ({target_mc})"
                    if mc_ver == "latest-release" and target_mc != mc_ver
                    else (
                        f"Latest Snapshot ({target_mc})"
                        if mc_ver == "latest-snapshot" and target_mc != mc_ver
                        else mc_ver
                    )
                )
                self.status_label.setText(f"Selected Minecraft {disp_mc} (not yet downloaded).")
            self.update_ui_state()

    def _resolve_dynamic_mc_from_list(self, logical_mc: str) -> Optional[str]:
        entries = list(self._all_mc_versions or [])
        if not entries:
            return None
        if logical_mc == "latest-release":
            for e in entries:
                if e.get("type", "release") == "release":
                    return str(e.get("id") or "")
        elif logical_mc == "latest-snapshot":
            for e in entries:
                if e.get("type", "release") != "release":
                    return str(e.get("id") or "")
        return str(entries[0].get("id") or "")

    def _on_left_mc_version_selected(self, current, _previous):
        if self._syncing_mc_selection or not current:
            return
        raw_mc = current.data(Qt.ItemDataRole.UserRole)
        if not raw_mc:
            if self._active_loader_id != "none":
                self.loader_versions_list.clear()
            self._update_mod_loader_buttons()
            return

        if self._active_loader_id == "none":
            self._sync_version_combo_to_mc(str(raw_mc))
            self._update_mod_loader_buttons()
            return

        fetch_mc = (
            self._resolve_dynamic_mc_from_list(str(raw_mc))
            if str(raw_mc) in ("latest-release", "latest-snapshot")
            else str(raw_mc)
        )
        if not fetch_mc:
            self.loader_versions_list.clear()
            self._update_mod_loader_buttons()
            return

        self._resolved_left_mc_for_builds = fetch_mc
        self._build_req_seq += 1
        req_id = self._build_req_seq
        loader_id = self._active_loader_id

        self.loader_versions_list.clear()
        loading_item = QListWidgetItem(f"Loading {self._loader_map[loader_id]['name']} builds for {fetch_mc}...")
        loading_item.setFlags(Qt.ItemFlag.NoItemFlags)
        self.loader_versions_list.addItem(loading_item)
        self.loader_install_status.setText(f"Fetching {self._loader_map[loader_id]['name']} builds for {fetch_mc}...")
        self._update_mod_loader_buttons()

        worker = _ModLoaderBuildsWorker(req_id, loader_id, fetch_mc, False, self)
        self._build_worker = worker
        worker.loaded.connect(self._on_loader_versions_loaded)
        self._track_and_start_loader_worker(worker)

    def _on_loader_versions_loaded(self, req_id: int, loader_id: str, mc_version: str, items: list, err: str):
        cur_mc = self.mc_versions_list.currentItem()
        cur_mc_raw = cur_mc.data(Qt.ItemDataRole.UserRole) if cur_mc else None
        cur_mc_resolved = (
            self._resolve_dynamic_mc_from_list(str(cur_mc_raw))
            if cur_mc_raw in ("latest-release", "latest-snapshot")
            else cur_mc_raw
        )
        if req_id != self._build_req_seq or loader_id != self._active_loader_id or mc_version != cur_mc_resolved:
            return
        self._all_loader_versions = items
        self._filter_loader_versions_panel()
        if err:
            self.loader_install_status.setText(f"Warning: {err}")
        else:
            self.loader_install_status.setText(
                f"Found {len(items)} {self._loader_map[loader_id]['name']} build(s) for {mc_version}."
            )

    def _filter_loader_versions_panel(self):
        if self._active_loader_id == "none":
            return
        query = self.loader_search_edit.text().strip().lower()
        cur_mc = self.mc_versions_list.currentItem()
        cur_mc_raw = cur_mc.data(Qt.ItemDataRole.UserRole) if cur_mc else None
        cur_mc_id = (
            self._resolve_dynamic_mc_from_list(str(cur_mc_raw))
            if cur_mc_raw in ("latest-release", "latest-snapshot")
            else cur_mc_raw
        )
        installed = self._installed_info or self._refresh_installed_info()
        ldr_slot = (installed.get("by_loader") or {}).get(self._active_loader_id, {})
        installed_builds = ldr_slot.get("builds", {}).get(cur_mc_id, set())

        # Merge any installed local builds for (loader, mc_version) that might not appear in online index
        entries_to_show = list(self._all_loader_versions or [])
        known_vers = {str(e.get("version") or "") for e in entries_to_show} | {str(e.get("full_id") or "") for e in entries_to_show}
        for inst_entry in (ldr_slot.get("entries") or []):
            if inst_entry.get("mc_version") != cur_mc_id:
                continue
            b_ver = str(inst_entry.get("build") or inst_entry.get("version_id") or "")
            if b_ver and b_ver not in known_vers and str(inst_entry.get("version_id")) not in known_vers:
                entries_to_show.insert(0, {
                    "version": b_ver,
                    "full_id": inst_entry.get("version_id"),
                    "mc_version": cur_mc_id,
                    "tag": "installed",
                })
                known_vers.add(b_ver)

        self.loader_versions_list.clear()

        # Prepend dynamic Latest Recommended / Latest Beta / Latest Build options right inside Mod Loader Versions
        first_concrete_row = -1
        if not self.show_downloaded_only and self._active_loader_id != "java_agent" and entries_to_show and cur_mc_id:
            rec_entry = next(
                (e for e in entries_to_show if any(k in str(e.get("tag") or "").lower() for k in ("recommended", "stable"))),
                entries_to_show[0],
            )
            beta_entry = next(
                (
                    e for e in entries_to_show
                    if any(k in str(e.get("tag") or "").lower() or k in str(e.get("version") or "").lower() for k in ("beta", "alpha", "pre", "rc", "experimental", "unstable"))
                ),
                None,
            )
            dyn_builds = [
                (
                    f"Latest Recommended ({rec_entry.get('version')})",
                    {"version": "__latest_recommended__", "mc_version": cur_mc_id, "tag": "latest recommended"},
                )
            ]
            if beta_entry:
                dyn_builds.append((
                    f"Latest Beta ({beta_entry.get('version')})",
                    {"version": "__latest_beta__", "mc_version": cur_mc_id, "tag": "latest beta"},
                ))
            dyn_builds.append((
                f"Latest Build ({entries_to_show[0].get('version')})",
                {"version": "__latest__", "mc_version": cur_mc_id, "tag": "latest"},
            ))
            for disp_lbl, d_entry in dyn_builds:
                if query and query not in disp_lbl.lower():
                    continue
                item = QListWidgetItem(disp_lbl)
                item.setData(Qt.ItemDataRole.UserRole, d_entry)
                self.loader_versions_list.addItem(item)

        for entry in entries_to_show:
            ver_str = str(entry.get("version") or entry.get("full_id") or "")
            full_id = str(entry.get("full_id") or "")
            tag = str(entry.get("tag") or "")
            is_build_dl = bool(ver_str in installed_builds or (full_id and full_id in installed_builds))
            if self.show_downloaded_only and not is_build_dl:
                continue
            display = f"{ver_str}  [{tag}]" if tag else ver_str
            if is_build_dl:
                display += " [Downloaded]"
            if query and query not in display.lower():
                continue
            item = QListWidgetItem(display)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.loader_versions_list.addItem(item)
            if first_concrete_row < 0:
                first_concrete_row = self.loader_versions_list.count() - 1

        if self.loader_versions_list.count() > 0:
            self.loader_versions_list.setCurrentRow(first_concrete_row if first_concrete_row >= 0 else 0)
        else:
            empty_msg = (
                "No downloaded builds for this Minecraft version."
                if self.show_downloaded_only
                else "No loader builds available for this version."
            )
            empty = QListWidgetItem(empty_msg)
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.loader_versions_list.addItem(empty)
        self._update_mod_loader_buttons()

    def _is_mod_loader_installing(self) -> bool:
        return bool(
            (getattr(self, "_install_worker", None) and self._install_worker.isRunning())
            or (getattr(self, "_batch_install_worker", None) and self._batch_install_worker.isRunning())
        )

    def _update_mod_loader_buttons(self):
        if not self._has_versions_browser_widgets():
            return
        installing = self._is_mod_loader_installing()
        busy = self._is_launch_or_auth_busy()
        is_mod = bool(self._active_loader_id and self._active_loader_id != "none")
        cur_mc = self.mc_versions_list.currentItem()
        cur_build = self.loader_versions_list.currentItem()
        mc_ver = cur_mc.data(Qt.ItemDataRole.UserRole) if cur_mc else None
        build_entry = cur_build.data(Qt.ItemDataRole.UserRole) if cur_build else None

        can_install = bool(not installing and not busy and mc_ver and (not is_mod or isinstance(build_entry, dict)))
        if can_install and self._active_loader_id == "java_agent":
            lf = self.local_file_edit.text().strip()
            can_install = bool(lf and Path(lf).is_file())

        self.loader_refresh_btn.setEnabled(not installing and not busy and is_mod)
        for btn in self.loader_buttons.values():
            btn.setEnabled(not installing and not busy)
        if self._has_profiles_tab():
            pt = self._profiles_tab_widget
            for b_name in ("queue_selected_multi_btn", "launch_selected_multi_btn"):
                b = getattr(pt, b_name, None)
                if b is not None:
                    b.setEnabled(can_install)

    def _start_loader_install(self):
        if self._has_profiles_tab():
            self._profiles_tab_widget._queue_selected_multi()

    def _on_loader_install_progress(self, pct: int, msg: str):
        self.loader_install_status.setText(msg)
        if hasattr(self, "task_progress_bar"):
            self.task_progress_bar.setValue(pct)
        if not self._is_launch_or_auth_busy():
            self.status_label.setText(msg)

    def _on_loader_install_finished(self, ok: bool, ver_id: str, msg: str):
        self._update_mod_loader_buttons()
        if ok:
            self.loader_install_status.setText(f"Installed: {ver_id}")
            self.log(f"[ModLoader] {msg}")
            self.load_versions()
            self._refresh_installed_info()
            self._filter_mc_versions_panel()
            self._filter_loader_versions_panel()
            if ver_id:
                idx = self.version_combo.findData(ver_id)
                if idx >= 0:
                    self._syncing_mc_selection = True
                    try:
                        self.version_combo.setCurrentIndex(idx)
                    finally:
                        self._syncing_mc_selection = False
                    self.on_version_changed(idx)
            if not self._is_launch_or_auth_busy():
                self.status_label.setText(f"Ready to launch {ver_id}.")
            if self._has_profiles_tab():
                pt = self._profiles_tab_widget
                pt.refresh_profiles(pt._selected_profile_name())
            QMessageBox.information(self, "Mod Loader Installed", f"{msg}\n\nSelected version:\n{ver_id}")
        else:
            self.loader_install_status.setText(f"Failed: {msg}")
            self.log(f"[Error] Mod loader install failed: {msg}")
            if not self._is_launch_or_auth_busy():
                self.status_label.setText("Mod loader installation failed.")
            QMessageBox.critical(self, "Installation Failed", msg or "Unknown installation error.")

    def open_mod_loaders_dialog(self):
        self.open_versions_browser_tab()
        if self._active_loader_id == "none" and self._loaders:
            self.select_loader(self._loaders[0]["id"])

    def open_versions_browser_tab(self):
        if hasattr(self, "main_tabs"):
            pt = self._ensure_profiles_tab()
            pt.refresh_profiles()
            if hasattr(pt, "versions_tab") and hasattr(pt, "profile_subtabs"):
                pt.profile_subtabs.setCurrentWidget(pt.versions_tab)
            self.main_tabs.setCurrentWidget(pt)

    def open_create_shortcut_dialog(self):
        dlg = CreateShortcutDialog(self)
        dlg.exec()

    def apply_startup_args(self, args):
        """Apply CLI arguments passed from a Desktop or Start Menu shortcut and trigger auto-launch if requested."""
        try:
            # 1. Select Profile if specified
            if getattr(args, "profile", None):
                self.set_active_profile(args.profile)

            # 2. Select Version if specified (supports concrete IDs AND latest-release / latest-snapshot / latest-loader:*)
            if getattr(args, "version", None):
                target_ver = str(args.version)
                v_idx = self.version_combo.findData(target_ver)
                if v_idx < 0 and (target_ver in ("latest", "latest-release", "latest-snapshot") or target_ver.startswith("latest-loader:")):
                    res = resolve_dynamic_version_target(target_ver, profile_name=self.get_active_profile_name())
                    if res.get("kind") == "vanilla" and res.get("version_id") and not res.get("already_downloaded"):
                        # Keep dynamic target selected so start_launch_sequence records it once installed
                        pass
                    elif res.get("kind") == "exact" and res.get("version_id"):
                        target_ver = str(res["version_id"])
                    v_idx = self.version_combo.findData(target_ver)

                if v_idx < 0:
                    is_dyn_target = target_ver in ("latest", "latest-release", "latest-snapshot") or target_ver.startswith("latest-loader:")
                    is_dl = target_ver in get_downloaded_versions(profile_name=self.get_active_profile_name())
                    label = f"{target_ver} [Downloaded]" if is_dl else target_ver
                    self.version_combo.insertItem(0, label, target_ver)
                    if is_dl or is_dyn_target:
                        self.version_combo.setItemData(0, True, Qt.ItemDataRole.UserRole + 1)
                    v_idx = 0
                self.version_combo.setCurrentIndex(v_idx)

            # 3. Select Quick Play World / Server / Realm if specified
            qp_type = getattr(args, "quick_play_type", None)
            qp_id = getattr(args, "quick_play_id", None)
            if qp_type and qp_id and hasattr(self, "quick_play_combo"):
                matched_idx = -1
                for i in range(self.quick_play_combo.count()):
                    d = self.quick_play_combo.itemData(i)
                    if isinstance(d, dict) and d.get("type") == qp_type and str(d.get("id")) == str(qp_id):
                        matched_idx = i
                        break
                if matched_idx < 0:
                    disp = getattr(args, "quick_play_display", None) or f"{qp_type.title()}: {qp_id}"
                    qp_obj = {"type": qp_type, "id": qp_id, "display": disp}
                    self.quick_play_combo.addItem(disp, qp_obj)
                    matched_idx = self.quick_play_combo.count() - 1
                self.quick_play_combo.setCurrentIndex(matched_idx)

            # 4. Trigger launch sequence automatically when launched via shortcut
            if getattr(args, "shortcut_launch", False):
                self._shortcut_launch_pending = True
                target_ver_disp = self.version_combo.currentData() or getattr(args, "version", None) or "Minecraft"
                self.status_label.setText(f"Preparing launch for Minecraft {target_ver_disp}...")
                self.step_progress_bar.setVisible(True)
                self.step_progress_bar.setRange(0, 0)
                self.step_progress_bar.setFormat(f"Preparing shortcut launch ({target_ver_disp})...")
                self.setWindowTitle(f"Minecraft - {target_ver_disp} - Preparing...")
                self.log("[Shortcut] Auto-launching from shortcut...")
                QTimer.singleShot(50, self.start_launch_sequence)
        except Exception as e:
            self._shortcut_launch_pending = False
            self.log(f"[Warning] Failed to apply shortcut arguments: {e}")

    def run_startup_garbage_collection(self):
        if getattr(self, "_is_closing", False):
            return
        if getattr(self, "_gc_thread", None) and self._gc_thread.isRunning():
            return
        active_in_use = {str(i.get("version") or "") for i in getattr(self, "running_instances", []) if i.get("version")}

        class _GCThread(QtCore.QThread):
            log_msg = QtCore.pyqtSignal(str)
            def run(self_thread):
                try:
                    from garbage_collect import perform_garbage_collection
                    perform_garbage_collection(
                        log_callback=self_thread.log_msg.emit,
                        active_versions_in_use=active_in_use,
                    )
                except Exception as e:
                    self_thread.log_msg.emit(f"Error during startup garbage collection: {e}")
        self._gc_thread = _GCThread(self)
        self._gc_thread.log_msg.connect(self.log)
        self._gc_thread.start()

    def _kill_qprocess_tree(self, proc: QProcess):
        if not proc or proc.state() == QProcess.ProcessState.NotRunning:
            return
        pid = proc.processId()
        if pid:
            if os.name == 'nt':
                import subprocess
                try:
                    subprocess.run(
                        ['taskkill', '/F', '/T', '/PID', str(pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                    )
                except Exception:
                    pass
            else:
                import signal
                try:
                    os.kill(pid, signal.SIGKILL)
                except Exception:
                    pass
        try:
            proc.kill()
            proc.waitForFinished(1500)
        except Exception:
            pass

    def closeEvent(self, event):
        self._is_closing = True
        if getattr(self, '_perf_poll_timer', None):
            try:
                self._perf_poll_timer.stop()
            except Exception:
                pass
        if getattr(self, '_pipeline_worker', None) and self._pipeline_worker.isRunning():
            self._pipeline_worker.cancel()
            self._pipeline_worker.wait(1000)
        bw_worker = getattr(self, '_batch_install_worker', None)
        if bw_worker is not None:
            try:
                if bw_worker.isRunning():
                    bw_worker.cancel()
                    bw_worker.wait(4000)
            except Exception:
                pass
        rt = getattr(self, '_realms_thread', None)
        if rt is not None:
            try:
                if rt.isRunning():
                    rt.wait(1500)
            except Exception:
                pass
        try:
            if "download_mod_loaders" in sys.modules or "backend.download_mod_loaders" in sys.modules:
                download_mod_loaders.cancel_active_installs()
        except Exception:
            pass
        uc = getattr(self, 'update_controller', None)
        if uc and hasattr(uc, 'cleanup'):
            try:
                uc.cleanup()
            except Exception:
                pass
        gc_t = getattr(self, "_gc_thread", None)
        if gc_t is not None:
            try:
                if gc_t.isRunning():
                    gc_t.wait(1000)
            except Exception:
                pass
        self._wait_mod_loader_workers()
        self._cleanup_browser()
        bw = getattr(self, 'banner_widget', None)
        if bw and hasattr(bw, 'cleanup'):
            try:
                bw.cleanup()
            except Exception:
                pass
        self._kill_qprocess_tree(getattr(self, 'refresh_process', None))
        self._kill_qprocess_tree(getattr(self, 'process', None))
        for inst in list(getattr(self, 'running_instances', [])):
            if inst.get('window_timer'):
                inst['window_timer'].stop()
            if inst.get('fallback_timer'):
                inst['fallback_timer'].stop()
            if inst.get('startup_timer'):
                inst['startup_timer'].stop()
            log_win = inst.get('log_window')
            if log_win:
                try:
                    log_win.close()
                except Exception:
                    pass
            self._kill_qprocess_tree(inst.get('process'))
        refresh_proc = getattr(self, 'refresh_process', None)
        if refresh_proc and refresh_proc.state() != QProcess.ProcessState.NotRunning:
            try:
                refresh_proc.kill()
                refresh_proc.waitForFinished(1500)
            except Exception:
                pass
        event.accept()

    def update_ui_state(self):
        """Enable/disable buttons and update labels accurately based on current launcher & game state."""
        is_busy = self._is_launch_or_auth_busy()
        running_list = getattr(self, 'running_instances', [])
        started_instances = [inst for inst in running_list if inst.get('started')]
        running_count = len(started_instances)

        idx = self.version_combo.currentIndex() if hasattr(self, 'version_combo') else -1
        combo_ver = self.version_combo.currentData() if idx >= 0 else None
        pending_left = getattr(self, "_selected_left_mc", None)
        selected_ver = combo_ver or pending_left
        has_versions = bool(selected_ver is not None)
        is_selected_downloaded = bool(combo_ver is not None and self.version_combo.itemData(idx, Qt.ItemDataRole.UserRole + 1)) if idx >= 0 else False
        is_selected_ver_running = any(inst.get('version') == selected_ver for inst in running_list)

        # Play / Start Another Instance Button
        if hasattr(self, 'play_button'):
            self.play_button.setEnabled(not is_busy and has_versions)
            if running_count > 0:
                self.play_button.setText("START ANOTHER INSTANCE")
            elif getattr(self, 'is_offline', False):
                self.play_button.setText("PLAY MINECRAFT OFFLINE")
            elif pending_left:
                p_lbl = {
                    "latest-release": "Latest Release",
                    "latest-snapshot": "Latest Snapshot",
                }.get(pending_left, pending_left)
                self.play_button.setText(f"PLAY MINECRAFT ({p_lbl})")
            elif getattr(self, 'auth_data', None) and self.auth_data.get("owns_minecraft") is False:
                self.play_button.setText("PLAY MINECRAFT TRIAL")
            else:
                self.play_button.setText("PLAY MINECRAFT")

        # Stop Game Button (in main action bar)
        if hasattr(self, 'stop_button'):
            if running_count == 1:
                self.stop_button.setText("Stop Game")
                self.stop_button.setVisible(True)
                self.stop_button.setEnabled(True)
            elif running_count > 1:
                self.stop_button.setText("Stop All Games")
                self.stop_button.setVisible(True)
                self.stop_button.setEnabled(True)
            elif is_busy and getattr(self, '_pipeline_worker', None) and self._pipeline_worker.isRunning():
                self.stop_button.setText("Cancel Launch")
                self.stop_button.setVisible(True)
                self.stop_button.setEnabled(True)
            else:
                self.stop_button.setVisible(False)

        # Dropdowns & Top Bar Buttons
        if hasattr(self, 'version_combo'):
            self.version_combo.setEnabled(not is_busy and has_versions)
        if hasattr(self, 'quick_play_combo') and self.quick_play_combo:
            self.quick_play_combo.setEnabled(not is_busy and has_versions)
        if hasattr(self, 'options_btn'):
            self.options_btn.setEnabled(not is_busy)
        if hasattr(self, 'dirs_btn'):
            self.dirs_btn.setEnabled(not is_busy)
        if hasattr(self, 'play_install_queue_tree'):
            t = self.play_install_queue_tree
            q_has_items = t.topLevelItemCount() > 0 and t.topLevelItem(0).data(0, Qt.ItemDataRole.UserRole) is not None
            if hasattr(self, 'play_run_queue_btn'):
                self.play_run_queue_btn.setEnabled(not is_busy and not self._is_mod_loader_installing() and q_has_items)
            if hasattr(self, 'play_remove_queue_btn'):
                self.play_remove_queue_btn.setEnabled(not is_busy and not self._is_mod_loader_installing() and q_has_items)
        if hasattr(self, 'play_install_hint_btn'):
            self.play_install_hint_btn.setEnabled(not is_busy)
            if not is_selected_downloaded and not has_versions:
                t_tok = _theme_tokens()
                self.play_install_hint_btn.setText("Browse && Install Versions →")
                self.play_install_hint_btn.setStyleSheet(
                    f"QPushButton {{ background: {t_tok['accent']}; color: #ffffff; font-weight: bold; border-radius: 6px; border: none; padding: 4px 12px; }}"
                    f"QPushButton:hover {{ background: {t_tok['accent_hover']}; }}"
                )
            else:
                self.play_install_hint_btn.setText("Install More Versions...")
                self.play_install_hint_btn.setStyleSheet("")
        self._update_mod_loader_buttons()
        self._refresh_auth_buttons()
        if hasattr(self, 'login_btn'):
            self.login_btn.setEnabled(not is_busy)
        if hasattr(self, 'switch_account_btn'):
            self.switch_account_btn.setEnabled(not is_busy)
        if hasattr(self, 'logout_btn'):
            self.logout_btn.setEnabled(not is_busy and len(running_list) == 0)
            if len(running_list) > 0:
                self.logout_btn.setToolTip("Close running Minecraft instances before logging out.")
            else:
                self.logout_btn.setToolTip("")

        if hasattr(self, 'banner_widget') and self.banner_widget:
            try:
                if hasattr(self.banner_widget, 'change_skin_btn') and self.banner_widget.change_skin_btn:
                    self.banner_widget.change_skin_btn.setEnabled(not is_busy)
                if hasattr(self.banner_widget, 'options_btn') and self.banner_widget.options_btn:
                    self.banner_widget.options_btn.setEnabled(not is_busy)
            except RuntimeError:
                self.banner_widget = None

    def update_running_instances_ui(self):
        """Show the running instances list below the main buttons when >1 instance is running."""
        if not hasattr(self, 'instances_group') or not hasattr(self, 'instances_layout'):
            return

        while self.instances_layout.count():
            item = self.instances_layout.takeAt(0)
            w = item.widget()
            if w:
                w.setParent(None)
                w.deleteLater()

        running_list = getattr(self, 'running_instances', [])
        if len(running_list) > 1:
            for inst in running_list:
                row_widget = QWidget()
                row_layout = QHBoxLayout(row_widget)
                row_layout.setContentsMargins(4, 2, 4, 2)
                row_layout.setSpacing(8)

                prof_name = inst.get('profile') or 'Default'
                user_name = inst.get('username') or ''
                ver_name = inst.get('version') or 'Unknown'
                started = inst.get('started', False)
                status_tag = "" if started else " (Starting...)"

                if user_name:
                    info_text = f"Profile: {prof_name} ({user_name})   |   Version: {ver_name}{status_tag}"
                else:
                    info_text = f"Profile: {prof_name}   |   Version: {ver_name}{status_tag}"

                info_lbl = QLabel(info_text)
                info_lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                row_layout.addWidget(info_lbl, stretch=1)

                logs_btn = QPushButton("Show Logs")
                logs_btn.setFixedWidth(95)
                logs_btn.clicked.connect(lambda checked=False, target_inst=inst: self.open_instance_log_window(target_inst))
                row_layout.addWidget(logs_btn)

                stop_btn = QPushButton("Stop Game")
                stop_col = "#ff6b6b" if get_effective_is_dark() else "#cc0000"
                stop_btn.setStyleSheet(f"color: {stop_col}; font-weight: bold;")
                stop_btn.setFixedWidth(100)
                stop_btn.clicked.connect(lambda checked=False, target_inst=inst: self.stop_instance(target_inst))
                row_layout.addWidget(stop_btn)

                self.instances_layout.addWidget(row_widget)

            self.instances_group.setVisible(True)
        else:
            self.instances_group.setVisible(False)

        self.update_ui_state()
        self.update_window_size()

    def open_instance_log_window(self, inst: dict):
        """Open or bring to front the dedicated log window for a specific Minecraft instance."""
        if not inst:
            return
        log_win = inst.get("log_window")
        if not log_win:
            log_win = InstanceLogWindow(self, inst, parent=self)
            inst["log_window"] = log_win
        log_win.show()
        log_win.raise_()
        log_win.activateWindow()

    def stop_instance(self, inst: dict):
        """Stop a specific running Minecraft instance."""
        if not inst:
            return
        inst['stopped_by_user'] = True
        if inst.get('window_timer'):
            inst['window_timer'].stop()
            inst['window_timer'] = None
        if inst.get('fallback_timer'):
            inst['fallback_timer'].stop()
            inst['fallback_timer'] = None
        if inst.get('startup_timer'):
            inst['startup_timer'].stop()
            inst['startup_timer'] = None
        ver = inst.get('version', 'Unknown')
        prof = inst.get('profile', 'Default')
        self.log(f"[System] Stopping Minecraft {ver} (Profile: {prof})...")
        self._kill_qprocess_tree(inst.get('process'))

    def stop_running_games(self):
        """Stop running game(s) or cancel the active launch pipeline."""
        if getattr(self, '_pipeline_worker', None) and self._pipeline_worker.isRunning():
            self.log("[System] Cancelling launch sequence...")
            self._pipeline_worker.cancel()
        for inst in list(self.running_instances):
            self.stop_instance(inst)

    def handle_refresh_stdout(self):
        try:
            data = self.refresh_process.readAllStandardOutput().data().decode('utf-8')
            target_pid = getattr(self, "_refresh_profile_id", None)
            for line in data.splitlines():
                line = line.strip()
                if not line: continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict) and "mc_username" in obj and obj.get("mc_access_token"):
                        if target_pid:
                            saved_pid = save_auth_cache_for_profile(target_pid, obj)
                        else:
                            save_auth_cache(obj)
                            saved_pid = None
                        cur_active = (load_accounts() or {}).get("active_profile")
                        if not target_pid or cur_active in (target_pid, saved_pid):
                            self.auth_data = obj
                            if self._is_launch_or_auth_busy() or getattr(self, "_game_perf_paused", False):
                                self._pending_banner_refresh = True
                            else:
                                # Remove the old banner and recreate it so the updated skin/presence show
                                self.update_profile_banner()
                except Exception:
                    pass
        except Exception:
            pass
    def set_progress_visible(self, visible):
        self.step_progress_bar.setVisible(visible)
        self.task_progress_bar.setVisible(visible)
        self.update_window_size()

    def on_version_changed(self, index):
        if index < 0:
            if hasattr(self, 'warning_label'):
                self.warning_label.setVisible(False)
            self.update_ui_state()
            return
        if not getattr(self, "_syncing_mc_selection", False):
            self._selected_left_mc = None
        if hasattr(self, 'warning_label'):
            self.warning_label.setVisible(self.remember_version)
        if (
            not getattr(self, "_syncing_mc_selection", False)
            and getattr(self, "_active_loader_id", "none") == "none"
            and self._has_versions_browser_widgets()
        ):
            sel_ver = self.version_combo.itemData(index)
            if sel_ver:
                self._syncing_mc_selection = True
                try:
                    for r in range(self.mc_versions_list.count()):
                        it = self.mc_versions_list.item(r)
                        if it and it.data(Qt.ItemDataRole.UserRole) == sel_ver:
                            self.mc_versions_list.setCurrentRow(r)
                            break
                finally:
                    self._syncing_mc_selection = False
        self.update_ui_state()
        
    def delete_selected_version(self):
        version_id = self.version_combo.currentData()
        if not version_id: return
        if isinstance(version_id, str) and (version_id in ("latest", "latest-release", "latest-snapshot") or version_id.startswith("latest-loader:")):
            matched = next(
                (
                    str(c.get("resolved_version") or "")
                    for c in get_downloaded_latest_configs(profile_name=self.get_active_profile_name())
                    if str(c.get("target_id") or "") == version_id
                ),
                "",
            )
            if not matched:
                matched = str(resolve_dynamic_version_target(version_id, profile_name=self.get_active_profile_name(), available_versions=getattr(self, "_available_versions_cache", None)).get("version_id") or "")
            version_id = matched
            if not version_id:
                return
        if any(inst.get('version') == version_id for inst in getattr(self, 'running_instances', [])):
            QMessageBox.warning(self, "Version In Use", f"Minecraft {version_id} is currently running. Stop the game before deleting it.")
            return
        
        reply = QMessageBox.question(self, 'Confirm Delete', 
                                     f"Are you sure you want to delete Minecraft {version_id}?\n\n(This will NOT delete your saves, worlds, or source folder)",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                     QMessageBox.StandardButton.No)
        
        if reply == QMessageBox.StandardButton.Yes:
            self.log(f"[System] Deleting version {version_id}...")

            def _do_delete_and_gc(prog_cb, log_cb):
                if not delete_version_files(version_id, log_callback=log_cb, progress_callback=prog_cb):
                    return False
                log_cb(f"[System] Successfully deleted Minecraft {version_id}.")
                try:
                    from garbage_collect import perform_garbage_collection
                    log_cb("[System] Running garbage collection to clean up orphaned assets/libraries...")
                    perform_garbage_collection(log_callback=log_cb, progress_callback=prog_cb)
                    log_cb("[System] Garbage collection finished.")
                except Exception as e:
                    log_cb(f"[Error] Failed to run garbage collection: {e}")
                return True

            ok = run_deletion_with_progress(
                self,
                f"Deleting Minecraft {version_id}...",
                _do_delete_and_gc,
                log_callback=self.log
            )
            self.load_versions()
            if not ok:
                self.log(f"[Error] Failed to delete Minecraft {version_id}.")

    def logout(self):
        reply = QMessageBox.question(self, 'Confirm Logout', 
                                     "Are you sure you want to logout? You will need to sign in with Microsoft again.",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self.set_progress_visible(True)
            self.step_progress_bar.setFormat("Logging out...")
            self.task_progress_bar.setFormat("Current Task: %p%")
            self.task_progress_bar.setValue(25)
            self.status_label.setText("Removing authentication cache...")
            self.log("Removing authentication cache...")
            QApplication.processEvents()
            
            clear_auth_cache()
            self.task_progress_bar.setValue(50)
                
            self.status_label.setText("Clearing player textures...")
            self.log("Clearing player textures...")
            QApplication.processEvents()
            
            from utils import clear_texture_cache
            clear_texture_cache()
            
            self.task_progress_bar.setValue(75)
            self.status_label.setText("Clearing browser cache...")
            self.log("Clearing browser cache...")
            QApplication.processEvents()
            # Clear web engine cache
            profile = QWebEngineProfile.defaultProfile()
            profile.clearHttpCache()
            profile.cookieStore().deleteAllCookies()
            
            self.task_progress_bar.setValue(100)
            self.step_progress_bar.setFormat("%p%")
            self.step_progress_bar.setValue(0)
            self.task_progress_bar.setFormat("Current Task: %p%")
            self.task_progress_bar.setValue(0)
            self.log("[System] Successfully logged out.")
            
            self.auth_data = get_auth_cache()
            is_logged_in = bool(isinstance(self.auth_data, dict) and self.auth_data.get("mc_access_token"))
            
            self.logout_btn.setVisible(is_logged_in)
            self.switch_account_btn.setVisible(is_logged_in)
            self.login_btn.setVisible(not is_logged_in)
            
            if is_logged_in:
                self.status_label.setText("Switched to next account.")
                self.update_profile_banner()
            else:
                self.status_label.setText("Logout complete.")
                self._clear_banner_widget()
            self._sync_banner_visibility_and_toggle()
            self.set_progress_visible(False)
            self.update_ui_state()
            self.update_window_size(shrink_to_fit=not self._has_active_banner())
            QApplication.processEvents()

    
    def switch_account(self):
        dialog = AccountSwitchDialog(self)
        if dialog.exec():
            # Handle reloading logic
            self.auth_data = get_auth_cache()
            is_logged_in = bool(isinstance(self.auth_data, dict) and self.auth_data.get("mc_access_token"))
            
            self.logout_btn.setVisible(is_logged_in)
            self.switch_account_btn.setVisible(is_logged_in)
            self.login_btn.setVisible(not is_logged_in)
            
            if is_logged_in:
                self.update_profile_banner()
            else:
                self._clear_banner_widget()
            self._sync_banner_visibility_and_toggle()
            self.update_ui_state()
            if not is_logged_in:
                self.update_window_size(shrink_to_fit=True)

            if dialog.wants_new_account:
                # Clear banner for new account before logging in
                self._clear_banner_widget()
                self._sync_banner_visibility_and_toggle()
                self._force_new_login = True
                self.do_login()

    def _prompt_windows_linked_accounts(self, header_text: Optional[str] = None) -> tuple:
        """
        Show Microsoft accounts linked with Windows when WAM did not complete sign-in.
        Returns (should_proceed: bool, selected_account: Optional[dict]).
        """
        try:
            linked_accounts = get_windows_linked_microsoft_accounts()
        except Exception as e:
            self.log(f"[Warning] Could not query Windows-linked Microsoft accounts: {e}")
            linked_accounts = []

        if not linked_accounts:
            return True, None

        dialog = WindowsLinkedAccountsDialog(linked_accounts, parent=self, header_text=header_text)
        result = dialog.exec()
        if result != QDialog.DialogCode.Accepted:
            self.log("[System] Login cancelled by user.")
            return False, None

        if dialog.use_other_method or not dialog.selected_account:
            self.log("[System] Proceeding with standard login method...")
            return True, None

        selected = dialog.selected_account
        self.log(f"[System] Selected Windows-linked Microsoft account: {selected.get('email')}")
        return True, selected

    def _revert_cancelled_auth_profile(self):
        accounts = load_accounts() or {}
        profiles = accounts.get("profiles") or {}
        prev_prof = getattr(self, "previous_active_profile", None)
        if prev_prof and prev_prof in profiles and accounts.get("active_profile") != prev_prof:
            accounts["active_profile"] = prev_prof
            save_accounts(accounts)

        cancelled_prof = getattr(self, "_auth_cancelled_profile", None)
        if cancelled_prof and cancelled_prof != prev_prof and cancelled_prof not in profiles:
            import shutil
            cache_path = ROOT_DIR / ".cache" / cancelled_prof
            if cache_path.exists():
                shutil.rmtree(cache_path, ignore_errors=True)

        self.previous_active_profile = None
        self._auth_cancelled_profile = None
        self._pending_auth_profile = None

    def _begin_auth_flow(
        self,
        from_launch: bool = False,
        selected_win_acc: Optional[dict] = None,
        force_popup: bool = False,
        preserve_force_new: Optional[bool] = None,
        reset_progress: bool = True,
    ):
        import uuid as _uuid
        self.clear_progress_error()
        if not from_launch:
            self.log("Starting Microsoft authentication...")
        self.is_just_logging_in = not from_launch
        self.is_authenticating = True
        self._auth_from_launch = bool(from_launch)
        self._login_succeeded = False
        self._last_auth_error_details = ""
        self._browser_auth_done = False
        self._pending_login_hint = selected_win_acc.get("email") if isinstance(selected_win_acc, dict) else None
        if reset_progress:
            self._auth_sub_pct = 0.0
            if not getattr(self, "_monotonic_progress_active", False):
                self._monotonic_progress_active = True
                self._max_launch_pct = 0

        if from_launch:
            self.set_progress_visible(True)
            auth_step = 1 + int(getattr(self, "_launch_step_offset", 0))
            tot_steps = max(auth_step + 1, int(getattr(self, "_launch_total_steps", 6)))
            self._update_auth_progress(
                5.0 if reset_progress else 15.0,
                f"[{auth_step}/{tot_steps}] Authenticating with Microsoft...",
            )
            self.update_ui_state()
        else:
            self._update_auth_progress(
                20.0 if reset_progress else 25.0,
                "Authenticating with Microsoft...",
            )
            self.update_ui_state()

        accounts = load_accounts() or {}
        profiles = accounts.get("profiles") or {}
        current_profile = accounts.get("active_profile")
        force_new = getattr(self, "_force_new_login", False) if preserve_force_new is None else bool(preserve_force_new)
        self._auth_was_force_new = force_new
        cached_pid = selected_win_acc.get("cached_profile_id") if isinstance(selected_win_acc, dict) else None

        # Keep active_profile on disk untouched until auth succeeds so closing/failing mid-login never logs the user out
        if cached_pid:
            self.previous_active_profile = current_profile
            target_pid = cached_pid
        elif force_new or self._pending_login_hint or not current_profile or current_profile not in profiles:
            self.previous_active_profile = current_profile if (current_profile and current_profile in profiles) else None
            target_pid = str(_uuid.uuid4())
        else:
            self.previous_active_profile = current_profile
            target_pid = current_profile

        self._pending_auth_profile = target_pid
        self._auth_cancelled_profile = target_pid

        use_wam = supports_windows_wam() and not force_popup
        self._wam_fallback_eligible = use_wam

        auth_head = "--internal-ms-auth" if getattr(sys, "frozen", False) else get_script_path("ms_accounts.py")
        cmd_args = [auth_head, "--json", "--profile", target_pid]
        if use_wam:
            cmd_args.extend(["--wam", "--hwnd", str(int(self.winId()))])
            if self._pending_login_hint:
                cmd_args.extend(["--login-hint", self._pending_login_hint])
            wam_id = (selected_win_acc.get("wam_account_id") or selected_win_acc.get("cid")) if isinstance(selected_win_acc, dict) else None
            if wam_id:
                cmd_args.extend(["--wam-id", str(wam_id)])
        else:
            cmd_args.extend(["--popup", "--ipc-popup"])
            if self._pending_login_hint:
                cmd_args.extend(["--login-hint", self._pending_login_hint])

        self.process = QProcess()
        self.process.setProgram(get_python_cli_executable())
        self.process.setArguments(cmd_args)
        self._force_new_login = False
        self.process.readyReadStandardOutput.connect(self.handle_auth_stdout)
        self.process.readyReadStandardError.connect(self.handle_stderr)
        self.process.finished.connect(self.auth_finished)
        self.process.start()

    def do_login(self):
        self.clear_progress_error()
        self._auth_sub_pct = 0.0
        self._max_launch_pct = 0
        self._monotonic_progress_active = True
        self._auth_from_launch = False
        self._update_auth_progress(5.0, "Starting sign-in...")
        QApplication.processEvents()
        self._begin_auth_flow(from_launch=False, reset_progress=False)

    def update_profile_banner(self):
        if getattr(self, "_is_closing", False):
            return
        seq = getattr(self, "_banner_build_seq", 0) + 1
        self._banner_build_seq = seq
        # Clear existing banner and immediately clear self.banner_widget reference
        # so QApplication.processEvents() inside banner_progress cannot touch a deleted C++ widget
        self._clear_banner_widget()

        auth_data = get_auth_cache()
        if auth_data:
            def banner_progress(percent, msg):
                if getattr(self, "_banner_build_seq", 0) != seq or getattr(self, "_is_closing", False):
                    return
                if getattr(self, "is_authenticating", False):
                    mapped = 80.0 + (max(0.0, min(100.0, float(percent))) / 100.0) * 18.0
                    self._update_auth_progress(mapped, msg)
                    QApplication.processEvents()
                    return
                if self._is_launch_or_auth_busy() or getattr(self, "_batch_install_worker", None) is not None:
                    QApplication.processEvents()
                    return
                self.step_progress_bar.setVisible(True)
                self.step_progress_bar.setRange(0, 100)
                self.step_progress_bar.setValue(percent)
                self.step_progress_bar.setFormat(f"{msg} ({percent}%)")
                self.status_label.setText(msg)
                QApplication.processEvents()

            bw = ProfileBannerWidget(auth_data, self, progress_callback=banner_progress)
            if getattr(self, "_banner_build_seq", 0) != seq or getattr(self, "_is_closing", False):
                try:
                    if hasattr(bw, "pause_for_game"):
                        bw.pause_for_game()
                    bw.deleteLater()
                except Exception:
                    pass
                return
            # Re-clear right before inserting so concurrent calls can never leave two banners stacked
            self._clear_banner_widget()
            self.banner_widget = bw
            if not getattr(self, "_banner_collapsed", False):
                h = self.banner_widget.sizeHint()
                if h.isValid() and h.height() > 0:
                    self.banner_widget.setMinimumHeight(h.height())
                    if hasattr(self, "top_banner_wrapper"):
                        self.top_banner_wrapper.setMinimumHeight(h.height())
                    self._banner_last_h = h.height()
                elif getattr(self, "_banner_last_h", 0):
                    self.banner_widget.setMinimumHeight(self._banner_last_h)
                    if hasattr(self, "top_banner_wrapper"):
                        self.top_banner_wrapper.setMinimumHeight(self._banner_last_h)
            elif hasattr(self, "top_banner_wrapper"):
                self.top_banner_wrapper.setMinimumHeight(0)
            self.banner_container.addWidget(self.banner_widget)
            if not getattr(self, "_banner_collapsed", False):
                self.banner_widget.show()
                self.banner_container.activate()
            else:
                self._game_perf_paused = True
            if getattr(self, "_game_perf_paused", False) and hasattr(self.banner_widget, "pause_for_game"):
                self.banner_widget.pause_for_game()
            
            # Hide the progress bar after it's done loading, unless a launch pipeline, shortcut launch, batch install, or authentication is active
            if (
                not self._is_launch_or_auth_busy()
                and getattr(self, "_batch_install_worker", None) is None
                and (not getattr(self, 'task_progress_bar', None) or not self.task_progress_bar.isVisible())
            ):
                self.step_progress_bar.setRange(0, 100)
                self.step_progress_bar.setValue(100)
                self.step_progress_bar.setFormat("Ready! (100%)")
                self.status_label.setText("Ready to launch.")
                QTimer.singleShot(600, lambda: self.step_progress_bar.setVisible(False) if (not self._is_launch_or_auth_busy() and getattr(self, "_batch_install_worker", None) is None) else None)
        else:
            if not self._is_launch_or_auth_busy() and getattr(self, "_batch_install_worker", None) is None:
                self.step_progress_bar.setVisible(False)
                self.status_label.setText("Ready to launch.")

        self._sync_banner_visibility_and_toggle()
        self._sync_collapse_buttons_ui()
        self.update_ui_state()
        self.update_window_size(shrink_to_fit=(not self._has_active_banner()) or bool(getattr(self, "_banner_collapsed", False)))

    def _refresh_auth_buttons(self):
        """Show Login when no valid account is signed in; otherwise show Switch/Logout."""
        if not all(hasattr(self, n) for n in ("login_btn", "logout_btn", "switch_account_btn")):
            return
        try:
            auth = get_auth_cache()
            logged_in = bool(isinstance(auth, dict) and auth.get("mc_access_token"))
            if not logged_in:
                accounts = load_accounts() or {}
                active = accounts.get("active_profile")
                pdata = (accounts.get("profiles") or {}).get(active)
                logged_in = bool(isinstance(pdata, dict) and pdata.get("mc_access_token"))
        except Exception:
            logged_in = False
        self.login_btn.setVisible(not logged_in)
        self.logout_btn.setVisible(logged_in)
        self.switch_account_btn.setVisible(logged_in)

    def _apply_console_visibility(self):
        popped = bool(self.log_window and self.log_window.isVisible())
        docked_visible = self.show_console and not popped
        if hasattr(self, "console_panel"):
            self.console_panel.setVisible(docked_visible)
        self.results_text.setVisible(docked_visible)
        self.pop_log_btn.setVisible(self.show_console)
        self.pop_log_btn.setText("Dock Log" if popped else "Pop Out Log")
        if docked_visible and hasattr(self, "play_splitter"):
            sizes = self.play_splitter.sizes()
            if len(sizes) == 2 and sizes[1] < 220:
                total_w = max(900, self.width())
                self.play_splitter.setSizes([int(total_w * 0.62), int(total_w * 0.38)])
        self.update_window_size()
        if docked_visible:
            self._refresh_console_log()

    def toggle_log_popout(self):
        if self.log_window and self.log_window.isVisible():
            self.log_window.close()
            return
        if not self.log_window:
            self.log_window = LauncherLogWindow(self)
            self.log_window.closed_sig.connect(lambda: QTimer.singleShot(0, self._apply_console_visibility))
        else:
            self.log_window.refresh()
        self.log_window.show()
        self.log_window.raise_()
        self.log_window.activateWindow()
        self._apply_console_visibility()

    def _has_active_banner(self) -> bool:
        bw = getattr(self, "banner_widget", None)
        if not bw:
            return False
        try:
            _ = bw.objectName()
            return True
        except RuntimeError:
            self.banner_widget = None
            return False

    def _clear_banner_widget(self):
        self.banner_widget = None
        if not hasattr(self, "banner_container"):
            return
        while self.banner_container.count():
            item = self.banner_container.takeAt(0)
            widget = item.widget() if item else None
            if widget:
                if hasattr(widget, "cleanup"):
                    widget.cleanup()
                widget.setParent(None)
                widget.deleteLater()

    def _sync_banner_visibility_and_toggle(self):
        has_banner = self._has_active_banner()
        collapsed = bool(getattr(self, "_banner_collapsed", False))
        if hasattr(self, "layout_toggle_bar"):
            self.layout_toggle_bar.setVisible(has_banner)
        if hasattr(self, "top_banner_wrapper"):
            show_banner = bool(has_banner and not collapsed)
            if not show_banner:
                self.top_banner_wrapper.setMinimumHeight(0)
                self.top_banner_wrapper.setMaximumHeight(0)
            else:
                self.top_banner_wrapper.setMaximumHeight(16777215)
            self.top_banner_wrapper.setVisible(show_banner)

    def _lock_banner_minimum(self):
        """Stop the profile banner from being squashed below its natural size when expanded."""
        if getattr(self, "_banner_collapsed", False) or not self._has_active_banner():
            if hasattr(self, "top_banner_wrapper"):
                self.top_banner_wrapper.setMinimumHeight(0)
            return
        bw = getattr(self, "banner_widget", None)
        if not bw:
            if hasattr(self, "top_banner_wrapper"):
                self.top_banner_wrapper.setMinimumHeight(0)
            return
        try:
            if bw.isVisible() or not bw.isHidden():
                h = bw.sizeHint()
                if h.isValid() and h.height() > 0:
                    if h.height() != bw.minimumHeight():
                        bw.setMinimumHeight(h.height())
                    if hasattr(self, "top_banner_wrapper"):
                        self.top_banner_wrapper.setMinimumHeight(h.height())
                    self._banner_last_h = h.height()
        except RuntimeError:
            self.banner_widget = None

    def _save_ui_collapse_prefs(self):
        try:
            cfg = load_launcher_config()
            cfg["ui_collapse_left"] = bool(getattr(self, "_left_collapsed", False))
            cfg["ui_collapse_right"] = bool(getattr(self, "_right_collapsed", False))
            cfg["ui_collapse_banner"] = bool(getattr(self, "_banner_collapsed", False))
            save_launcher_config(cfg)
        except Exception:
            pass

    def _sync_collapse_buttons_ui(self):
        left_c = bool(getattr(self, "_left_collapsed", False))
        right_c = bool(getattr(self, "_right_collapsed", False))
        banner_c = bool(getattr(self, "_banner_collapsed", False))
        if hasattr(self, "toggle_left_panel_btn"):
            self.toggle_left_panel_btn.blockSignals(True)
            self.toggle_left_panel_btn.setChecked(not left_c)
            self.toggle_left_panel_btn.setText("▶ Show Versions" if left_c else "◀ Hide Versions")
            self.toggle_left_panel_btn.blockSignals(False)
        if hasattr(self, "toggle_right_panel_btn"):
            self.toggle_right_panel_btn.blockSignals(True)
            self.toggle_right_panel_btn.setChecked(not right_c)
            self.toggle_right_panel_btn.setText("◀ Show Loaders" if right_c else "Hide Loaders ▶")
            self.toggle_right_panel_btn.blockSignals(False)
        if hasattr(self, "toggle_banner_btn"):
            self.toggle_banner_btn.blockSignals(True)
            self.toggle_banner_btn.setChecked(not banner_c)
            if banner_c:
                uname = (self.auth_data or {}).get("mc_username") if isinstance(getattr(self, "auth_data", None), dict) else ""
                tag = f" ({uname})" if uname else ""
                self.toggle_banner_btn.setText(f"▼ Show Profile && 3D Banner{tag}")
            else:
                self.toggle_banner_btn.setText("▲ Hide Profile && 3D Banner")
            self.toggle_banner_btn.blockSignals(False)

    def _on_splitter_moved(self, _pos: int = 0, _index: int = 0):
        if not hasattr(self, "main_splitter"):
            return
        sizes = self.main_splitter.sizes()
        if len(sizes) != 3:
            return
        left_c = (sizes[0] == 0) or (not self.left_versions_panel.isVisible())
        right_c = (sizes[2] == 0) or (not self.right_loader_panel.isVisible())
        if sizes[0] > 0:
            self._saved_left_w = sizes[0]
        if sizes[2] > 0:
            self._saved_right_w = sizes[2]
        changed = (left_c != getattr(self, "_left_collapsed", False)) or (right_c != getattr(self, "_right_collapsed", False))
        self._left_collapsed = left_c
        self._right_collapsed = right_c
        self.left_versions_panel.setMinimumWidth(0 if left_c else 220)
        self.right_loader_panel.setMinimumWidth(0 if right_c else 220)
        if changed:
            self._sync_collapse_buttons_ui()
            self._save_ui_collapse_prefs()
            self.update_window_size(shrink_to_fit=True)

    def set_left_panel_collapsed(self, collapsed: bool, persist: bool = True, update_size: bool = True):
        collapsed = bool(collapsed)
        sizes = self.main_splitter.sizes() if hasattr(self, "main_splitter") else [235, 650, 245]
        if collapsed and len(sizes) == 3 and sizes[0] > 0:
            self._saved_left_w = sizes[0]
        self._left_collapsed = collapsed
        self.left_versions_panel.setMinimumWidth(0 if collapsed else 220)
        self.left_versions_panel.setVisible(not collapsed)
        if hasattr(self, "main_splitter"):
            cur = self.main_splitter.sizes()
            rw = cur[2] if len(cur) == 3 and not getattr(self, "_right_collapsed", False) else 0
            lw = 0 if collapsed else max(220, getattr(self, "_saved_left_w", 235))
            cw = max(650, cur[1] if len(cur) == 3 else 650)
            self.main_splitter.setSizes([lw, cw, rw])
        self._sync_collapse_buttons_ui()
        if persist:
            self._save_ui_collapse_prefs()
        if update_size:
            self.update_window_size(shrink_to_fit=collapsed)

    def set_right_panel_collapsed(self, collapsed: bool, persist: bool = True, update_size: bool = True):
        collapsed = bool(collapsed)
        sizes = self.main_splitter.sizes() if hasattr(self, "main_splitter") else [235, 650, 245]
        if collapsed and len(sizes) == 3 and sizes[2] > 0:
            self._saved_right_w = sizes[2]
        self._right_collapsed = collapsed
        self.right_loader_panel.setMinimumWidth(0 if collapsed else 220)
        self.right_loader_panel.setVisible(not collapsed)
        if hasattr(self, "main_splitter"):
            cur = self.main_splitter.sizes()
            lw = cur[0] if len(cur) == 3 and not getattr(self, "_left_collapsed", False) else 0
            rw = 0 if collapsed else max(220, getattr(self, "_saved_right_w", 245))
            cw = max(650, cur[1] if len(cur) == 3 else 650)
            self.main_splitter.setSizes([lw, cw, rw])
        self._sync_collapse_buttons_ui()
        if persist:
            self._save_ui_collapse_prefs()
        if update_size:
            self.update_window_size(shrink_to_fit=collapsed)

    def set_banner_collapsed(self, collapsed: bool, persist: bool = True, update_size: bool = True):
        collapsed = bool(collapsed)
        self._banner_collapsed = collapsed
        self._sync_banner_visibility_and_toggle()
        if not collapsed:
            self._lock_banner_minimum()
        self._sync_collapse_buttons_ui()
        self._evaluate_game_performance_mode()
        if persist:
            self._save_ui_collapse_prefs()
        if update_size:
            self.update_window_size(shrink_to_fit=collapsed or not self._has_active_banner())

    def _flush_versions_browser_if_dirty(self):
        if not getattr(self, "_versions_browser_dirty", False):
            return
        self._versions_browser_dirty = False
        browser_prof = getattr(self, "_browser_profile_name", None) or self.get_active_profile_name()
        self._refresh_installed_info(profile_name=browser_prof)
        if not self._has_versions_browser_widgets():
            return
        if getattr(self, "_active_loader_id", "none") == "none":
            self._populate_mc_versions_for_none()
        elif getattr(self, "_all_mc_versions", None):
            self._filter_mc_versions_panel()
            if getattr(self, "_all_loader_versions", None):
                self._filter_loader_versions_panel()

    def _on_main_tab_changed(self, idx: int):
        cur_w = self.main_tabs.widget(idx) if hasattr(self, "main_tabs") else None
        is_prof_tab = (
            cur_w is not None
            and (
                cur_w is getattr(self, "_profiles_tab_placeholder", None)
                or (self._has_profiles_tab() and cur_w is self._profiles_tab_widget)
            )
        )
        if is_prof_tab:
            was_built = self._has_profiles_tab()
            pt = self._ensure_profiles_tab()
            pt.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
            if was_built and getattr(self, "_profiles_tab_dirty", False):
                pt.refresh_profiles(self.get_active_profile_name())
            self._profiles_tab_dirty = False
            pt.sync_dev_mode_tab()
            self._flush_versions_browser_if_dirty()
        elif self._has_profiles_tab():
            self._profiles_tab_widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.update_window_size()

    def _apply_profile_preferences(self, profile_name: str = None):
        """Apply preferred mod loader & version stored on a profile when switching profiles."""
        try:
            cfg = load_launcher_config()
            pname = profile_name or cfg.get("active_profile", "Default")
            dirs = (cfg.get("profiles") or {}).get(pname) or {}
            if not isinstance(dirs, dict):
                return
            pref_loader = dirs.get("preferred_loader")
            if pref_loader and (pref_loader == "none" or pref_loader in self._loader_map):
                if getattr(self, "_active_loader_id", "none") != pref_loader:
                    self.select_loader(pref_loader)
            pref_ver = dirs.get("preferred_version")
            if pref_ver and hasattr(self, "version_combo"):
                for i in range(self.version_combo.count()):
                    if self.version_combo.itemData(i) == pref_ver:
                        self.version_combo.setCurrentIndex(i)
                        break
        except Exception:
            pass

    def _available_screen_window_budget(self):
        """Return `(max_w, max_h, avail_rect)` clamped safely inside the active monitor's work area."""
        scr = None
        try:
            scr = self.screen()
        except Exception:
            scr = None
        if scr is None:
            scr = QApplication.primaryScreen()
        if scr is None:
            return 1600, 960, None
        avail = scr.availableGeometry()
        max_w = max(520, avail.width() - 24)
        max_h = max(380, avail.height() - 48)
        return max_w, max_h, avail

    def _keep_window_within_screen(self, avail) -> None:
        if avail is None:
            return
        try:
            fg = self.frameGeometry()
            nx = self.x()
            ny = self.y()
            if fg.right() > avail.right():
                nx = max(avail.left() + 4, avail.right() - fg.width())
            if fg.bottom() > avail.bottom():
                ny = max(avail.top() + 4, avail.bottom() - fg.height())
            if nx < avail.left():
                nx = avail.left() + 4
            if ny < avail.top():
                ny = avail.top() + 4
            if nx != self.x() or ny != self.y():
                self.move(nx, ny)
        except Exception:
            pass

    def _compute_layout_minimums(self):
        """Return (min_w, min_h, hint) reflecting active tab, banner collapse state, and screen bounds."""
        on_profiles_tab = bool(hasattr(self, "main_tabs") and self.main_tabs.currentIndex() == 1)
        if self._has_profiles_tab():
            pol = QSizePolicy.Policy.Preferred if on_profiles_tab else QSizePolicy.Policy.Ignored
            self._profiles_tab_widget.setSizePolicy(pol, pol)

        for w_name in ("top_banner_wrapper", "center_panel", "console_panel", "play_scroll_area", "play_splitter", "play_tab_widget", "_profiles_tab_widget", "main_tabs", "central_widget"):
            w = getattr(self, w_name, None)
            if w is not None:
                w.updateGeometry()
        if hasattr(self, "center_layout"):
            self.center_layout.invalidate()
            self.center_layout.activate()
        self.layout.invalidate()
        self.layout.activate()
        mhint = self.central_widget.minimumSizeHint()
        max_w, max_h, _avail = self._available_screen_window_budget()

        if on_profiles_tab:
            min_w = min(max_w, max(820, mhint.width()))
            min_h = min(max_h, max(560, min(mhint.height(), 760)))
            target_hint = QtCore.QSize(min(max_w, max(920, mhint.width())), min(max_h, max(min_h, min(mhint.height(), 800))))
            return min_w, min_h, target_hint

        center_hint = self.center_panel.minimumSizeHint() if hasattr(self, "center_panel") else mhint
        play_tab_hint = self.play_tab_widget.minimumSizeHint() if hasattr(self, "play_tab_widget") else mhint
        chrome_h = max(72, mhint.height() - play_tab_hint.height())
        banner_effectively_hidden = (not self._has_active_banner()) or bool(getattr(self, "_banner_collapsed", False))
        console_shown = bool(hasattr(self, "console_panel") and self.console_panel.isVisible())

        raw_w = max(640, center_hint.width() + 40 + (320 if console_shown else 0), mhint.width())
        if banner_effectively_hidden and not console_shown:
            raw_h = max(290, min(center_hint.height() + chrome_h, 430))
        else:
            raw_h = max(500, center_hint.height() + chrome_h)

        min_w = min(max_w, raw_w)
        min_h = min(max_h, raw_h)
        return min_w, min_h, QtCore.QSize(min_w, min_h)

    def update_window_size(self, shrink_to_fit: bool = False):
        # Use SetDefaultConstraint so manual dynamic setMinimumSize values aren't pinned to stale expanded hints.
        self.layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetDefaultConstraint)
        self.layout.setContentsMargins(14, 10, 14, 10)
        if not hasattr(self, 'dummy_width_widget'):
            return  # UI still being constructed
        console_shown = self.results_text.isVisible()
        self.results_text.setMinimumHeight(140 if console_shown else 0)
        self.setMaximumHeight(16777215)
        self._sync_banner_visibility_and_toggle()
        self._lock_banner_minimum()
        max_w, max_h, avail = self._available_screen_window_budget()
        min_w, min_h, mhint = self._compute_layout_minimums()
        self.setMinimumSize(min_w, min_h)
        if not (self.isMaximized() or self.isFullScreen()):
            if shrink_to_fit:
                self._pending_shrink_fit = True
                target_w = min(max_w, min_w)
                target_h = min(max_h, max(min_h, mhint.height()))
                self.resize(target_w, target_h)
            else:
                target_w = min(max_w, max(self.width(), min_w))
                target_h = min(max_h, max(self.height(), mhint.height()))
                self.resize(target_w, target_h)
            self._keep_window_within_screen(avail)

        # Re-measure once banner/tabs settle while preserving collapsed dimensions & screen bounds
        if not getattr(self, "_min_remeasure_pending", False):
            self._min_remeasure_pending = True

            def _again():
                self._min_remeasure_pending = False
                do_shrink = bool(getattr(self, "_pending_shrink_fit", False))
                self._pending_shrink_fit = False
                try:
                    self._sync_banner_visibility_and_toggle()
                    self._lock_banner_minimum()
                    mx_w, mx_h, av = self._available_screen_window_budget()
                    mw, mh, h = self._compute_layout_minimums()
                    self.setMinimumSize(mw, mh)
                    if not (self.isMaximized() or self.isFullScreen()):
                        if do_shrink:
                            self.resize(min(mx_w, mw), min(mx_h, max(mh, h.height())))
                        else:
                            self.resize(min(mx_w, max(self.width(), mw)), min(mx_h, max(self.height(), h.height())))
                        self._keep_window_within_screen(av)
                except RuntimeError:
                    pass
            QTimer.singleShot(400, _again)
            QTimer.singleShot(1500, _again)

    def load_versions(self, force_manifest_refresh: bool = False, defer_versions_browser: bool = False, startup_cache_only: bool = False):
        old_selected = self.version_combo.currentData()
        if old_selected is None and self.remember_version and self.last_played_version:
            old_selected = self.last_played_version

        self.version_combo.blockSignals(True)
        self.version_combo.clear()

        if not force_manifest_refresh and getattr(self, "_available_versions_cache", None):
            versions = list(self._available_versions_cache)
        else:
            if startup_cache_only:
                with version_manifest_cache_only():
                    versions = list(get_available_versions() or [])
            else:
                versions = list(get_available_versions() or [])
            self._available_versions_cache = versions
        self.is_offline = not bool(versions)

        active_prof = self.get_active_profile_name()
        installed_info = self._refresh_installed_info(profile_name=active_prof)
        by_id = installed_info.get("by_id") or {}

        # Version dropdown shows downloaded versions AND downloaded dynamic ('Latest ...' / loader channel) configurations
        loader_names = dict(LOADER_DISPLAY_NAMES)
        if getattr(self, "_loaders_cache", None):
            loader_names.update({item["id"]: item["name"] for item in self._loaders_cache})
        loader_names["none"] = "Vanilla"
        config = load_launcher_config()
        hide_date = config.get("hide_release_date", False)

        entries = build_downloaded_version_combo_items(
            profile_name=active_prof,
            installed_info=installed_info,
            available_versions=versions,
            loader_names=loader_names,
            hide_date=hide_date,
            is_offline=self.is_offline,
        )
        for text, target_data, _is_dyn in entries:
            self.version_combo.addItem(text, target_data)
            idx = self.version_combo.count() - 1
            self.version_combo.setItemData(idx, True, Qt.ItemDataRole.UserRole + 1)

        count = len(by_id)
        if not entries:
            self.version_combo.addItem("No versions downloaded yet — click Browse & Install Versions →", None)
        else:
            idx_to_select = 0
            if old_selected:
                for i in range(self.version_combo.count()):
                    if self.version_combo.itemData(i) == old_selected:
                        idx_to_select = i
                        break
            self.version_combo.setCurrentIndex(idx_to_select)

        self.version_combo.blockSignals(False)

        mode_msg = (
            f"[System] Offline mode. Loaded {count} downloaded version(s)."
            if self.is_offline
            else f"[System] Loaded {count} downloaded version(s)."
        )
        self.log(mode_msg)

        # Refresh Versions & Loaders browser panels (defer if caller is switching profiles on Play tab or Profiles tab not yet built)
        on_profiles_tab = bool(
            hasattr(self, "main_tabs")
            and self._has_profiles_tab()
            and self.main_tabs.currentWidget() is self._profiles_tab_widget
        )
        if (defer_versions_browser or not self._has_profiles_tab()) and not on_profiles_tab:
            self._versions_browser_dirty = True
        else:
            self._versions_browser_dirty = False
            browser_prof = getattr(self, "_browser_profile_name", None) or active_prof
            if browser_prof != active_prof:
                self._refresh_installed_info(profile_name=browser_prof)
            if self._has_versions_browser_widgets():
                if getattr(self, "_active_loader_id", "none") == "none":
                    self._populate_mc_versions_for_none()
                elif getattr(self, "_all_mc_versions", None):
                    self._filter_mc_versions_panel()
                    if getattr(self, "_all_loader_versions", None):
                        self._filter_loader_versions_panel()

        # Ensure UI updates to reflect the initially selected version
        self.on_version_changed(self.version_combo.currentIndex())
        self.update_ui_state()
        if not getattr(self, "_defer_profile_card_refresh", False):
            if hasattr(self, "profile_cards_container"):
                self.refresh_profile_cards()
            if hasattr(self, "play_install_queue_tree"):
                self.refresh_play_install_queue()

    def get_active_profile_name(self) -> str:
        cfg = load_launcher_config()
        active = str(cfg.get("active_profile") or "Default")
        profiles = cfg.get("profiles") or {"Default": {}}
        if active not in profiles and profiles:
            return next(iter(profiles.keys()))
        return active

    def set_active_profile(self, profile_name: str):
        if not profile_name:
            return
        cfg = load_launcher_config()
        profiles = cfg.get("profiles") or {"Default": {}}
        if profile_name not in profiles:
            return
        if cfg.get("active_profile") != profile_name:
            cfg["active_profile"] = profile_name
            save_launcher_config(cfg)
        ensure_profile_links(profile_name)
        on_profiles_tab = bool(
            hasattr(self, "main_tabs")
            and self._has_profiles_tab()
            and self.main_tabs.currentWidget() is self._profiles_tab_widget
        )
        self._defer_profile_card_refresh = True
        try:
            self.load_versions(defer_versions_browser=True)
            self.setup_quick_play()
            self._apply_profile_preferences(profile_name)
        finally:
            self._defer_profile_card_refresh = False
        self.refresh_profile_cards()
        self.refresh_play_install_queue()
        if self._has_profiles_tab() and on_profiles_tab:
            self._profiles_tab_dirty = False
            self._profiles_tab_widget.refresh_profiles(profile_name)
        else:
            self._profiles_tab_dirty = True

    def reload_profiles_combo(self):
        if not getattr(self, "_defer_profile_card_refresh", False):
            if hasattr(self, "profile_cards_container"):
                self.refresh_profile_cards()
            if hasattr(self, "play_install_queue_tree"):
                self.refresh_play_install_queue()

    def on_profile_changed(self):
        pname = self.get_active_profile_name()
        ensure_profile_links(pname)
        on_profiles_tab = bool(
            hasattr(self, "main_tabs")
            and self._has_profiles_tab()
            and self.main_tabs.currentWidget() is self._profiles_tab_widget
        )
        self._defer_profile_card_refresh = True
        try:
            self.load_versions(defer_versions_browser=True)
            self.setup_quick_play()
            self._apply_profile_preferences(pname)
        finally:
            self._defer_profile_card_refresh = False
        self.refresh_profile_cards()
        self.refresh_play_install_queue()
        if self._has_profiles_tab() and on_profiles_tab:
            self._profiles_tab_dirty = False
            self._profiles_tab_widget.refresh_profiles(pname)
        else:
            self._profiles_tab_dirty = True

    def open_add_profile_dialog(self):
        dlg = AddProfileDialog(self, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.created_profile_name:
            self._defer_profile_card_refresh = True
            try:
                self.load_versions(defer_versions_browser=True)
                self.setup_quick_play()
                self._apply_profile_preferences(dlg.created_profile_name)
            finally:
                self._defer_profile_card_refresh = False
            self.refresh_profile_cards()
            self.refresh_play_install_queue()
            if self._has_profiles_tab():
                self._profiles_tab_widget.refresh_profiles(dlg.created_profile_name)
            else:
                self._profiles_tab_dirty = True

    def _activate_profile_from_card(self, profile_name: str):
        if profile_name:
            self.set_active_profile(profile_name)

    def quick_play_profile_target(self, profile_name: str, qp_type: str = None, qp_id: str = None, version_id: str = None, _launch_step_offset: Optional[int] = None):
        """Switch to profile_name (if needed), select optional Quick Play world/server or version, and launch."""
        cfg = load_launcher_config()
        if profile_name and profile_name in (cfg.get("profiles") or {}):
            if cfg.get("active_profile") != profile_name:
                self.set_active_profile(profile_name)

        if version_id and hasattr(self, "version_combo"):
            idx = self.version_combo.findData(version_id)
            if idx < 0:
                cur_data = self.version_combo.currentData()
                cur_resolved = ""
                if isinstance(cur_data, str) and (cur_data in ("latest", "latest-release", "latest-snapshot") or cur_data.startswith("latest-loader:")):
                    cur_resolved = str(
                        resolve_dynamic_version_target(
                            cur_data,
                            profile_name=profile_name,
                            available_versions=getattr(self, "_available_versions_cache", None),
                        ).get("version_id")
                        or ""
                    )
                if cur_resolved == version_id:
                    idx = self.version_combo.currentIndex()
            if idx < 0:
                is_dl = version_id in get_downloaded_versions(profile_name=profile_name)
                lbl = f"{version_id} [Downloaded]" if is_dl else version_id
                self.version_combo.insertItem(0, lbl, version_id)
                self.version_combo.setItemData(0, is_dl, Qt.ItemDataRole.UserRole + 1)
                idx = 0
            self.version_combo.setCurrentIndex(idx)

        if not self.version_combo.currentData():
            QMessageBox.information(
                self,
                "No Version Selected",
                f"Profile '{profile_name}' has no version selected yet.\n"
                "Open Profiles & Directories -> Versions to select or install one.",
            )
            if hasattr(self, "main_tabs"):
                self.main_tabs.setCurrentIndex(0)
            return

        if qp_type and qp_id and hasattr(self, "quick_play_combo"):
            matched_idx = -1
            for i in range(self.quick_play_combo.count()):
                d = self.quick_play_combo.itemData(i)
                if isinstance(d, dict) and d.get("type") == qp_type and str(d.get("id")) == str(qp_id):
                    matched_idx = i
                    break
            if matched_idx < 0:
                qp_obj = {"type": qp_type, "id": str(qp_id), "display": f"{qp_type.title()}: {qp_id}"}
                self.quick_play_combo.addItem(qp_obj["display"], qp_obj)
                matched_idx = self.quick_play_combo.count() - 1
            self.quick_play_combo.setCurrentIndex(matched_idx)
        elif qp_type is None and hasattr(self, "quick_play_combo"):
            self.quick_play_combo.setCurrentIndex(0)

        if hasattr(self, "main_tabs"):
            self.main_tabs.setCurrentIndex(0)

        if not self._is_launch_or_auth_busy():
            if _launch_step_offset is not None:
                self.start_launch_sequence(step_offset=_launch_step_offset)
            else:
                self.start_launch_sequence()

    def refresh_profile_cards(self):
        """Rebuild clean clickable Profile Preview Cards (versions, worlds, mods, links & queued count — no dropdown/QP clutter)."""
        if not hasattr(self, "profile_cards_layout") or not hasattr(self, "profile_cards_container"):
            return
        while self.profile_cards_layout.count():
            item = self.profile_cards_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self.profile_preview_cards = {}

        cfg = load_launcher_config()
        profiles = cfg.get("profiles") or {"Default": {}}
        active_name = cfg.get("active_profile", "Default")
        pending_q = get_pending_install_queue()
        is_dark = get_effective_is_dark()

        for pname in profiles.keys():
            stats = get_profile_stats(pname)
            links = inspect_profile_directory_links(pname)
            linked_labels = [row["label"] for row in links if row.get("status") not in ("isolated", "shared_engine", None)]
            q_cnt = sum(1 for q in pending_q if q.get("profile") == pname)

            n_vers = len(stats.get("versions") or [])
            n_worlds = len(stats.get("worlds") or [])
            n_mods = len(stats.get("active_mods") or [])
            pref_ldr = stats.get("preferred_loader") or ""
            ldr_tag = f" [{pref_ldr}]" if pref_ldr and pref_ldr != "none" else ""
            link_tag = f" • 🔗{len(linked_labels)}" if linked_labels else ""
            q_tag = f" • ⬇{q_cnt}" if q_cnt else ""

            t = _theme_tokens(is_dark)
            is_active = (pname == active_name)
            bg = t["card_active"] if is_active else t["card"]
            border = t["border_active"] if is_active else t["border"]
            title_fg = t["text"]
            sub_fg = t["link_fg"] if is_active else t["muted"]

            card = QFrame(self.profile_cards_container)
            card.setObjectName("profilePreviewCard")
            card.setFixedHeight(50)
            card.setMinimumWidth(185)
            card.setMaximumWidth(340)
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            card.setStyleSheet(
                f"QFrame#profilePreviewCard {{ background: {bg}; border: {'2px' if is_active else '1px'} solid {border}; border-radius: 8px; }}"
            )
            tip_lines = [
                f"Profile: {pname}" + (" (Active)" if is_active else ""),
                f"Downloaded versions: {n_vers}",
                f"Worlds: {n_worlds}",
                f"Active mods: {n_mods} (Disabled: {len(stats.get('disabled_mods') or [])})",
                f"Queued installs: {q_cnt}",
                f"Base dir: {stats.get('base_dir')}",
            ]
            if linked_labels:
                tip_lines.append("Links / Shared: " + ", ".join(linked_labels))
            card.setToolTip("\n".join(tip_lines))

            cv = QVBoxLayout(card)
            cv.setContentsMargins(9, 4, 9, 4)
            cv.setSpacing(2)

            title_btn = QPushButton(f"{'● ' if is_active else ''}{pname}{ldr_tag}")
            title_btn.setFlat(True)
            title_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            title_btn.setStyleSheet(
                f"QPushButton {{ text-align: left; border: none; padding: 0px; font-weight: bold; color: {title_fg}; background: transparent; }}"
            )
            title_btn.clicked.connect(lambda _c=False, p=pname: self._activate_profile_from_card(p))
            cv.addWidget(title_btn)

            stats_lbl = QLabel(f"{n_vers} ver • {n_worlds} worlds • {n_mods} mods{link_tag}{q_tag}")
            stats_lbl.setStyleSheet(f"color: {sub_fg}; font-size: 11px; border: none; background: transparent;")
            cv.addWidget(stats_lbl)

            card.setProperty("stats_text", stats_lbl.text())
            self.profile_cards_layout.addWidget(card)
            self.profile_preview_cards[pname] = card

        self.profile_cards_layout.addStretch()

    def refresh_play_install_queue(self):
        """Populate the read-only Play tab queue with 'Just Install' and 'Launch & Install' checkboxes per item."""
        if not hasattr(self, "play_install_queue_tree"):
            return
        t = self.play_install_queue_tree
        was_vis = self.play_queue_group.isVisible() if hasattr(self, "play_queue_group") else False
        t.blockSignals(True)
        try:
            t.clear()
            items = get_pending_install_queue()
            if hasattr(self, "play_queue_group"):
                self.play_queue_group.setVisible(bool(items))
            if not items:
                empty_it = QTreeWidgetItem(["No versions queued yet — add/modify items in Profiles & Directories -> Versions.", "", ""])
                empty_it.setFlags(Qt.ItemFlag.ItemIsEnabled)
                empty_it.setData(0, Qt.ItemDataRole.UserRole, None)
                t.addTopLevelItem(empty_it)
                self.update_ui_state()
                if was_vis:
                    self.update_window_size(shrink_to_fit=True)
                return
            for item in items:
                lbl = str(item.get("label") or f"{item.get('profile', 'Default')}: {item.get('mc_version', '')}")
                row = QTreeWidgetItem([lbl, "", ""])
                row.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                row.setData(0, Qt.ItemDataRole.UserRole, item)
                is_launch = (str(item.get("mode") or "install").lower() == "launch")
                row.setCheckState(1, Qt.CheckState.Unchecked if is_launch else Qt.CheckState.Checked)
                row.setCheckState(2, Qt.CheckState.Checked if is_launch else Qt.CheckState.Unchecked)
                t.addTopLevelItem(row)
        finally:
            t.blockSignals(False)
        if t.topLevelItemCount() > 0 and t.currentItem() is None:
            t.setCurrentItem(t.topLevelItem(0))
        self.update_ui_state()
        if not was_vis:
            self.update_window_size()

    def _on_play_queue_item_changed(self, item: QTreeWidgetItem, column: int):
        if item is None or item.data(0, Qt.ItemDataRole.UserRole) is None:
            return
        t = self.play_install_queue_tree
        if column == 1 and item.checkState(1) == Qt.CheckState.Checked:
            t.blockSignals(True)
            item.setCheckState(2, Qt.CheckState.Unchecked)
            t.blockSignals(False)
        elif column == 2 and item.checkState(2) == Qt.CheckState.Checked:
            t.blockSignals(True)
            item.setCheckState(1, Qt.CheckState.Unchecked)
            t.blockSignals(False)

    def _collect_play_queue_actions(self) -> tuple[List[Dict], List[Dict]]:
        just_install: List[Dict] = []
        launch_install: List[Dict] = []
        if not hasattr(self, "play_install_queue_tree"):
            return just_install, launch_install
        t = self.play_install_queue_tree
        for i in range(t.topLevelItemCount()):
            row = t.topLevelItem(i)
            d = row.data(0, Qt.ItemDataRole.UserRole) if row else None
            if not isinstance(d, dict):
                continue
            item_copy = dict(d)
            if row.checkState(2) == Qt.CheckState.Checked:
                item_copy["mode"] = "launch"
                launch_install.append(item_copy)
            elif row.checkState(1) == Qt.CheckState.Checked:
                item_copy["mode"] = "install"
                just_install.append(item_copy)
        return just_install, launch_install

    def _play_tab_run_queue(self):
        just_inst, launch_inst = self._collect_play_queue_actions()
        combined = just_inst + launch_inst
        if not combined:
            QMessageBox.information(self, "Nothing Checked", "Check 'Just Install' or 'Launch & Install' on one or more queued rows first.")
            return
        launch_target = launch_inst[0] if launch_inst else None
        self.start_batch_install(
            combined,
            target_profile=str((launch_target or combined[0]).get("profile") or self.get_active_profile_name()),
            launch_last=bool(launch_inst),
        )

    def _play_tab_remove_queued(self):
        if not hasattr(self, "play_install_queue_tree"):
            return
        t = self.play_install_queue_tree
        rem_ids = set()
        for row in t.selectedItems():
            d = row.data(0, Qt.ItemDataRole.UserRole)
            if isinstance(d, dict) and d.get("id"):
                rem_ids.add(str(d["id"]))
        if not rem_ids and t.currentItem():
            d = t.currentItem().data(0, Qt.ItemDataRole.UserRole)
            if isinstance(d, dict) and d.get("id"):
                rem_ids.add(str(d["id"]))
        if not rem_ids:
            return
        remove_pending_install_items(rem_ids)
        self.refresh_play_install_queue()
        if self._has_profiles_tab():
            self._profiles_tab_widget.refresh_versions_queue()
        else:
            self._profiles_tab_dirty = True
        self.refresh_profile_cards()

    def start_batch_install(
        self,
        items: List[Dict],
        target_profile: Optional[str] = None,
        launch_last: bool = False,
        quick_play: Optional[dict] = None,
        _step_offset: int = 0,
        _keep_progress: bool = False,
    ):
        """Install 1 or many queued Vanilla/Mod-Loader items onto their target profiles (including Java, Client, Libraries & Assets) and optionally launch."""
        if not items or self._is_mod_loader_installing():
            return
        if launch_last and target_profile:
            self.set_active_profile(target_profile)

        dev_mode = bool(getattr(self, "dev_mode", False))
        batch_count = _BatchInstallWorker.count_total_steps(items, dev_mode=dev_mode)
        post_steps = (1 if getattr(self, "skip_verification", True) else (7 if dev_mode else 5)) if launch_last else 0

        # If Launch & Install was requested and the user still needs online login, authenticate FIRST
        # so progress never resets from 100% back to Step 1 for login after installing.
        if launch_last and _step_offset == 0 and not getattr(self, "is_offline", False):
            cached_auth = get_auth_cache()
            if not (isinstance(cached_auth, dict) and cached_auth.get("mc_access_token")):
                self.clear_progress_error()
                self._pending_batch_after_auth = {
                    "items": [dict(x) for x in items],
                    "target_profile": target_profile,
                    "quick_play": quick_play,
                }
                self._launch_step_offset = 0
                self._launch_total_steps = 1 + batch_count + post_steps
                self._max_launch_pct = 0
                self._monotonic_progress_active = True
                self.is_pipeline_running = True
                if not self.running_instances:
                    self.results_text.clear()
                    self._raw_log_lines = []
                self.log("[InstallQueue] Authenticating before install and launch...")
                self._begin_auth_flow(from_launch=True)
                return

        if not _keep_progress:
            self.clear_progress_error()
            self._max_launch_pct = 0
            self._monotonic_progress_active = True
            self.set_progress_visible(True)
            self.step_progress_bar.setRange(0, 100)
            self.step_progress_bar.setValue(0)
            self.step_progress_bar.setFormat(f"Preparing {len(items)} install(s)... (%p%)")
            self.task_progress_bar.setRange(0, 100)
            self.task_progress_bar.setValue(0)
            self.task_progress_bar.setFormat("Current Task: %p%")
        else:
            self._monotonic_progress_active = True
            self.set_progress_visible(True)

        if self._has_versions_browser_widgets():
            self.loader_install_status.setText(f"Starting install ({len(items)} item(s))...")
        self.status_label.setText(f"Installing {len(items)} item(s)...")
        self.log(f"[InstallQueue] Starting install ({len(items)} item(s))...")

        worker = _BatchInstallWorker(
            items,
            dev_mode=dev_mode,
            step_offset=_step_offset,
            post_steps=post_steps,
            parent=self,
        )
        self._batch_install_worker = worker

        def _on_step_prog(cur_s: int, tot_s: int, step_name: str, task_pct: float, status_str: str):
            self._apply_step_progress(cur_s, tot_s, step_name, task_pct, status_str)
            if status_str and self._has_versions_browser_widgets():
                self.loader_install_status.setText(status_str)

        def _on_item_done(qid: str, ok: bool, installed_vid: str, msg: str):
            if ok:
                self.log(f"[InstallQueue] Completed: {installed_vid} ({msg})")
                if qid:
                    remove_pending_install_items({qid})
            else:
                self.log(f"[Error] Batch item failed: {msg}")
            self.load_versions()
            if self._has_profiles_tab():
                pt = self._profiles_tab_widget
                pt.refresh_profiles(pt._selected_profile_name())
                pt.refresh_versions_queue()
            else:
                self._profiles_tab_dirty = True
            self.refresh_play_install_queue()

        def _on_all_done(ok_count: int, fail_count: int, last_prof: str, last_ver: str):
            recorded_map = dict(getattr(worker, "last_recorded_by_profile", {}) or {})
            superseded_flag = bool(getattr(worker, "has_superseded_versions", False))
            self._batch_install_worker = None
            will_launch = bool(launch_last and ok_count > 0 and last_ver)
            if not will_launch:
                self._monotonic_progress_active = False
                self._max_launch_pct = 0
                self.step_progress_bar.setValue(100 if ok_count else 0)
                self.task_progress_bar.setValue(100 if ok_count else 0)
            self._update_mod_loader_buttons()
            self.update_ui_state()
            self.load_versions()
            active_p = self.get_active_profile_name()
            if ok_count > 0 and active_p in recorded_map and hasattr(self, "version_combo"):
                sel_idx = self.version_combo.findData(recorded_map[active_p])
                if sel_idx >= 0:
                    self.version_combo.setCurrentIndex(sel_idx)
            if superseded_flag:
                self.run_startup_garbage_collection()
            if self._has_profiles_tab():
                pt = self._profiles_tab_widget
                pt.refresh_profiles(pt._selected_profile_name())
                pt.refresh_versions_queue()
            else:
                self._profiles_tab_dirty = True
            self.refresh_play_install_queue()
            summary = f"Installed {ok_count} item(s)" + (f", {fail_count} failed" if fail_count else "")
            if self._has_versions_browser_widgets():
                self.loader_install_status.setText(summary)
            if will_launch:
                qp_t = (quick_play or {}).get("type") if isinstance(quick_play, dict) else None
                qp_i = str((quick_play or {}).get("id")) if isinstance(quick_play, dict) and (quick_play or {}).get("id") else None
                self.quick_play_profile_target(
                    last_prof or active_p,
                    qp_t,
                    qp_i,
                    version_id=last_ver,
                    _launch_step_offset=_step_offset + batch_count,
                )
                return
            self.set_progress_visible(False)
            self.status_label.setText(summary + ".")

        worker.step_progress.connect(_on_step_prog)
        worker.log_sig.connect(self.log)
        worker.item_finished.connect(_on_item_done)
        worker.all_finished.connect(_on_all_done)
        self._update_mod_loader_buttons()
        self.update_ui_state()
        self._track_and_start_loader_worker(worker)

    def open_directories_dialog(self):
        if hasattr(self, "main_tabs"):
            pt = self._ensure_profiles_tab()
            pt.refresh_profiles()
            if hasattr(pt, "dirs_tab") and hasattr(pt, "profile_subtabs"):
                pt.profile_subtabs.setCurrentWidget(pt.dirs_tab)
            self.main_tabs.setCurrentWidget(pt)
            return
        dialog = DirectoriesDialog(self)
        if dialog.exec():
            dialog.save_directories()
            self.reload_profiles_combo()
            self.load_versions()
            self.setup_quick_play()

    def open_first_time_setup_wizard(self):
        """Open the friendly setup & CurseForge/Modrinth/Official Launcher importer anytime."""
        dlg = FirstTimeSetupDialog(self, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and not dlg.skipped:
            self.reload_profiles_combo()
            self.load_versions()
            self.setup_quick_play()
            if dlg.created_profiles:
                self._apply_profile_preferences(dlg.created_profiles[0])
            self.refresh_profile_cards()
            if self._has_profiles_tab():
                self._profiles_tab_widget.refresh_profiles(self.get_active_profile_name())
            else:
                self._profiles_tab_dirty = True
            if getattr(dlg, "open_versions_after", False):
                self.open_versions_browser_tab()

    def maybe_show_first_time_setup(self):
        """Show FirstTimeSetupDialog once when the launcher starts cleanly for the first time."""
        if getattr(self, "_shortcut_launch_pending", False):
            return
        if not needs_first_time_setup():
            return
        self.open_first_time_setup_wizard()
        # Ensure setup is recorded done even if user closed the dialog via window X
        if needs_first_time_setup():
            cfg = load_launcher_config()
            if not cfg.get("profiles"):
                cfg["profiles"] = {"Default": build_profile_dirs("Default")}
                cfg["active_profile"] = "Default"
                save_launcher_config(cfg)
            mark_first_time_setup_done(True)
            self.refresh_profile_cards()
            if self._has_profiles_tab():
                self._profiles_tab_widget.refresh_profiles(self.get_active_profile_name())
            else:
                self._profiles_tab_dirty = True

    
    def open_options_dialog(self):
        config = load_launcher_config()
        hide_release_date = config.get("hide_release_date", False)
        dev_mode = config.get("dev_mode", getattr(self, "dev_mode", False))
        show_access_token = config.get("show_access_token", getattr(self, "show_access_token", False))
        installed = self._refresh_installed_info()
        downloaded_ids = set((installed.get("by_id") or {}).keys())
        dialog = VersionOptionsDialog(
            self.version_filters,
            self.show_downloaded_only,
            self.skip_verification,
            self.show_console,
            self.remember_version,
            hide_release_date,
            dev_mode,
            show_access_token,
            self
        )
        dialog.downloaded_cb.setText(f"Show only downloaded versions ({len(downloaded_ids)})")

        # Disable "Show only downloaded" if none exist
        if not downloaded_ids:
            self.show_downloaded_only = False
            dialog.downloaded_cb.setChecked(False)
            dialog.downloaded_cb.setEnabled(False)
            dialog.downloaded_cb.setToolTip("No versions have been downloaded yet.")
            
        if dialog.exec():
            self.version_filters = dialog.get_selected_filters()
            self.show_downloaded_only = dialog.get_downloaded_only()
            self.skip_verification = dialog.get_skip_verification()
            self.show_console = dialog.get_show_console()
            
            old_show_token = getattr(self, 'show_access_token', False)
            self.show_access_token = dialog.get_show_access_token()
            self.remember_version = dialog.get_remember_version()
            self.hide_release_date = dialog.get_hide_release_date()
            self.dev_mode = dialog.get_dev_mode()

            self._apply_console_visibility()

            # Save to config
            config = load_launcher_config()
            config["version_filters"] = self.version_filters
            config["show_downloaded_only"] = self.show_downloaded_only
            config["skip_verification"] = self.skip_verification
            config["show_console"] = self.show_console
            config["show_access_token"] = self.show_access_token
            config["remember_version"] = self.remember_version
            config["hide_release_date"] = self.hide_release_date
            config["dev_mode"] = self.dev_mode
            gc_del_logs, gc_log_val, gc_log_unit = dialog.get_log_gc_settings()
            config["gc_delete_logs"] = gc_del_logs
            config["gc_log_max_age_value"] = gc_log_val
            config["gc_log_max_age_unit"] = gc_log_unit
            save_launcher_config(config)
            if old_show_token != self.show_access_token:
                self._refresh_console_log()
            try:
                from garbage_collect import perform_garbage_collection
                perform_garbage_collection(log_callback=self.log)
            except Exception:
                pass
            
            self.update_profile_banner()
            self.load_versions()
            if self._has_profiles_tab():
                self._profiles_tab_widget.sync_dev_mode_tab()
            if getattr(self, "_active_loader_id", "none") != "none":
                self._reload_mc_versions_panel(refresh=False)
                self._filter_loader_versions_panel()
            if not self.running_instances and not self.is_pipeline_running:
                self.status_label.setText("Ready to launch.")

    def setup_quick_play(self):
        prev_qp = None
        if hasattr(self, 'quick_play_combo') and self.quick_play_combo:
            prev_qp = self.quick_play_combo.currentData()
        else:
            self.quick_play_combo = QComboBox()
            self.quick_play_combo.setMinimumHeight(35)
            self.action_layout.insertWidget(0, self.quick_play_combo, stretch=2)

        prev_key = (
            (prev_qp.get("type"), str(prev_qp.get("id")))
            if isinstance(prev_qp, dict)
            else None
        )

        self.quick_play_combo.blockSignals(True)
        self.quick_play_combo.clear()
        self.quick_play_combo.addItem("No Quick Play", None)
        try:
            for qp in get_quick_play_options(get_dir("base"), include_realms=False):
                self.quick_play_combo.addItem(qp['display'], qp)
                if prev_key and (qp.get("type"), str(qp.get("id"))) == prev_key:
                    self.quick_play_combo.setCurrentIndex(self.quick_play_combo.count() - 1)
        except Exception as e:
            print("Failed to load quick play options:", e)
        self.quick_play_combo.blockSignals(False)
        self.update_ui_state()
        if not getattr(self, "_defer_profile_card_refresh", False) and hasattr(self, "profile_cards_container"):
            self.refresh_profile_cards()

        # Defer background Realms fetch until after paint and skip when offline/logged out
        self._realms_req_seq = getattr(self, "_realms_req_seq", 0) + 1
        req_id = self._realms_req_seq

        auth_now = getattr(self, "auth_data", None) or {}
        tok_now = auth_now.get("mc_access_token") if isinstance(auth_now, dict) else None
        if not (tok_now and tok_now != "offline"):
            return

        class _RealmsThread(QtCore.QThread):
            loaded = QtCore.pyqtSignal(int, list)
            def __init__(self_thread, r_id: int, parent=None):
                super().__init__(parent)
                self_thread.r_id = r_id
            def run(self_thread):
                try:
                    from utils import fetch_realms_options
                    self_thread.loaded.emit(self_thread.r_id, list(fetch_realms_options() or []))
                except Exception:
                    self_thread.loaded.emit(self_thread.r_id, [])

        def _on_realms_loaded(r_id: int, realms_list: list):
            if r_id != getattr(self, "_realms_req_seq", 0):
                return
            if not hasattr(self, 'quick_play_combo') or not self.quick_play_combo:
                return
            existing_keys = set()
            for i in range(self.quick_play_combo.count()):
                d = self.quick_play_combo.itemData(i)
                if isinstance(d, dict):
                    existing_keys.add((d.get("type"), str(d.get("id"))))
            for qp in realms_list:
                key = (qp.get("type"), str(qp.get("id")))
                if key in existing_keys:
                    continue
                self.quick_play_combo.addItem(qp['display'], qp)
                idx = self.quick_play_combo.count() - 1
                if qp.get('expired'):
                    item = self.quick_play_combo.model().item(idx)
                    if item:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                elif prev_key and key == prev_key:
                    self.quick_play_combo.setCurrentIndex(idx)

        def _start_realms_worker():
            if getattr(self, "_is_closing", False) or req_id != getattr(self, "_realms_req_seq", 0):
                return
            self._realms_thread = _RealmsThread(req_id, self)
            self._realms_thread.loaded.connect(_on_realms_loaded)
            self._track_and_start_loader_worker(self._realms_thread)

        _safe_widget_delay(self, 250, _start_realms_worker)

    def _format_log_line(self, line: str) -> str:
        cleaned = re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', str(line or ""))
        if getattr(self, 'show_access_token', False):
            return cleaned
        if hasattr(self, 'auth_data') and self.auth_data:
            token = self.auth_data.get('mc_access_token')
            if token and token != 'offline' and len(token) > 5 and token in cleaned:
                cleaned = cleaned.replace(token, "[ACCESS_TOKEN_HIDDEN]")
        cleaned = re.sub(r'(--accessToken\s+)(\S+)', r'\1[ACCESS_TOKEN_HIDDEN]', cleaned)
        cleaned = re.sub(r'("auth_access_token":\s*")[^"]+(")', r'\1[ACCESS_TOKEN_HIDDEN]\2', cleaned)
        cleaned = re.sub(r'(\baccessToken=)[^\s&,)]+', r'\1[ACCESS_TOKEN_HIDDEN]', cleaned)
        return cleaned

    def _refresh_console_log(self):
        if not hasattr(self, 'results_text'):
            return
        self.results_text.clear()
        for raw_line in getattr(self, '_raw_log_lines', []):
            _append_plain_log_line(self.results_text, self._format_log_line(raw_line))
        scrollbar = self.results_text.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
        if getattr(self, 'log_window', None) and self.log_window.isVisible():
            self.log_window.refresh()

    def log(self, message):
        clean_msg = str(message or "").rstrip("\r\n").strip()
        if not hasattr(self, '_raw_log_lines'):
            self._raw_log_lines = []
        self._raw_log_lines.append(clean_msg)
        formatted = self._format_log_line(clean_msg)
        _append_plain_log_line(self.results_text, formatted)
        scrollbar = self.results_text.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
        if getattr(self, 'log_window', None) and self.log_window.isVisible():
            self.log_window.append_line(formatted)

    def check_opengl_backend_prompt(
        self,
        extra_vulkan_failed: bool = False,
        last_exit_code: Optional[int] = None,
        profile_name: Optional[str] = None,
    ):
        """Prompt user before changing preferred graphics backend to OpenGL in options.txt."""
        try:
            pname = profile_name or self.get_active_profile_name()
            base_dir = get_dir("base", profile_name=pname)
            cfg = load_launcher_config()
            prof_cfg = (cfg.get("profiles") or {}).get(pname) or {}
            ack_mtime = prof_cfg.get("vulkan_prompt_ack_mtime") if isinstance(prof_cfg, dict) else None
            info = inspect_and_switch_options_to_opengl(
                base_dir,
                force_apply=None,
                extra_vulkan_failed=extra_vulkan_failed,
                last_exit_code=last_exit_code,
                acknowledged_log_mtime=ack_mtime,
            )
            if not info.get("needs_prompt"):
                return

            reason = info.get("reason")
            if reason == "vulkan_unsupported":
                msg = (
                    "Minecraft detected that this GPU/driver does not support Vulkan (or Vulkan initialization failed).\n\n"
                    "Switching options.txt to prefer OpenGL (preferredGraphicsBackend: \"opengl\") prevents startup crashes on subsequent launches.\n\n"
                    "Switch to OpenGL now?"
                )
            elif reason == "graphics_crash":
                msg = (
                    "Minecraft exited with a native graphics/memory access violation (-1073741819) during startup.\n"
                    "On GPUs or drivers without full Vulkan 1.2 support, forcing OpenGL fixes repeat crashes.\n\n"
                    "Switch graphics settings to prefer OpenGL (preferredGraphicsBackend: \"opengl\")?"
                )
            else:
                msg = (
                    "Minecraft previously had an unclean startup (it may have crashed).\n\n"
                    "Do you want to change your settings to prefer OpenGL (preferredGraphicsBackend: \"opengl\")?"
                )

            reply = QMessageBox.warning(
                self,
                "Graphics Settings Warning",
                msg,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            yes = (reply == QMessageBox.StandardButton.Yes)
            inspect_and_switch_options_to_opengl(
                base_dir,
                force_apply=yes,
                extra_vulkan_failed=extra_vulkan_failed,
                last_exit_code=last_exit_code,
            )
            if yes:
                self.log('[INFO] User confirmed: Switched preferred graphics backend to OpenGL in options.txt')
            else:
                if info.get("log_mtime") is not None and isinstance(prof_cfg, dict):
                    cfg = load_launcher_config()
                    if isinstance((cfg.get("profiles") or {}).get(pname), dict):
                        cfg["profiles"][pname]["vulkan_prompt_ack_mtime"] = info["log_mtime"]
                        save_launcher_config(cfg)
                self.log('[INFO] User declined: Kept current graphics backend in options.txt')
        except Exception as e:
            self.log(f"[Warning] Failed checking graphics backend settings: {e}")

    def start_launch_sequence(self, step_offset: Optional[int] = None):
        is_continuing_progress = step_offset is not None
        cur_offset = max(0, int(step_offset or 0))
        self._is_source_pipeline = False
        raw_sel = self.version_combo.currentData() or getattr(self, "_selected_left_mc", None)
        if not raw_sel:
            self._shortcut_launch_pending = False
            return
        pname = self.get_active_profile_name()
        qp_data = self.quick_play_combo.currentData() if hasattr(self, 'quick_play_combo') else None

        # Automatically resolve dynamic Latest channels ("Latest Release", "Latest Fabric", etc.) & install if missing
        self._pending_launch_dynamic_meta = None
        self._pending_launch_target_id = None
        if isinstance(raw_sel, str) and (raw_sel in ("latest", "latest-release", "latest-snapshot") or raw_sel.startswith("latest-loader:")):
            res = resolve_dynamic_version_target(raw_sel, profile_name=pname, available_versions=getattr(self, "_available_versions_cache", None))
            self._pending_launch_target_id = "latest-release" if raw_sel == "latest" else raw_sel
            if res.get("kind") == "loader" and not res.get("already_downloaded"):
                mc_v = res.get("mc_version")
                if not mc_v:
                    self._shortcut_launch_pending = False
                    QMessageBox.warning(self, "Version Resolution Failed", f"Could not resolve a compatible Minecraft version for {raw_sel}.")
                    return
                self._selected_left_mc = None
                parts = raw_sel.split(":", 3)
                mc_spec_tok = parts[2].strip() if len(parts) > 2 and parts[2].strip() else "latest-release"
                b_tok = parts[3].strip() if len(parts) > 3 and parts[3].strip() else ""
                b_map = {"recommended": "__latest_recommended__", "beta": "__latest_beta__", "latest": "__latest__"}
                b_entry = {"version": b_map[b_tok], "tag": b_tok} if b_tok in b_map else res.get("build_entry")
                self.start_batch_install(
                    [{
                        "id": make_install_queue_id(pname, res.get("loader_id", "none"), mc_spec_tok, str((b_entry or {}).get("version") or "__latest__")),
                        "profile": pname,
                        "loader_id": res.get("loader_id", "none"),
                        "mc_version": mc_spec_tok,
                        "build_entry": b_entry,
                        "label": f"{pname}: {raw_sel}",
                    }],
                    target_profile=pname,
                    launch_last=True,
                    quick_play=qp_data,
                )
                return
            resolved_ver = res.get("version_id")
            if not resolved_ver:
                self._shortcut_launch_pending = False
                QMessageBox.warning(self, "Version Resolution Failed", f"Could not resolve {raw_sel}.")
                return
            if raw_sel.startswith("latest-loader:"):
                parts = raw_sel.split(":", 3)
                mc_spec_tok = parts[2].strip() if len(parts) > 2 else ""
                b_spec_tok = parts[3].strip() if len(parts) > 3 else ""
            else:
                mc_spec_tok = "latest-release" if raw_sel == "latest" else raw_sel
                b_spec_tok = ""
            self._pending_launch_dynamic_meta = (
                pname,
                res.get("loader_id", "none"),
                mc_spec_tok,
                b_spec_tok,
                res.get("mc_version") or resolved_ver,
                resolved_ver,
            )
            self.selected_version = resolved_ver
        else:
            self.selected_version = str(raw_sel)

        self._selected_left_mc = None

        self.clear_progress_error()
        self.check_opengl_backend_prompt(profile_name=pname)

        self.selected_profile_name = pname
        self.selected_quick_play = qp_data
        self.is_pipeline_running = True
        self._shortcut_launch_pending = False
        self._launch_step_offset = cur_offset
        self._monotonic_progress_active = True
        if not is_continuing_progress:
            self._max_launch_pct = 0
            self.status_label.setText(f"Starting launch sequence for Minecraft {self.selected_version}...")
            self.step_progress_bar.setRange(0, 100)
            self.step_progress_bar.setValue(0)
            self.step_progress_bar.setFormat("Starting launch sequence...")
            self.task_progress_bar.setFormat("Current Task: %p%")
        else:
            self.status_label.setText(f"Preparing launch for Minecraft {self.selected_version}...")
        self.update_ui_state()
        if not self.running_instances and not is_continuing_progress:
            self.results_text.clear()
            self._raw_log_lines = []
        else:
            self.log("")
        
        self.log(f"=== Starting Launch Sequence for Minecraft {self.selected_version} ===")
        self.setWindowTitle(f"Minecraft - {self.selected_version} - Downloading...")
        
        # Check Auth Cache first
        cached_auth = get_auth_cache()
        if isinstance(cached_auth, dict) and cached_auth.get("mc_access_token"):
            self.log("[System] Found valid authentication cache. Skipping login.")
            self.auth_data = cached_auth
            self._launch_total_steps = DownloadPipelineWorker.estimate_step_count(
                self.selected_version,
                bool(getattr(self, "is_offline", False)),
                bool(getattr(self, "dev_mode", False)),
                bool(getattr(self, "skip_verification", True)),
                include_auth=False,
                step_offset=cur_offset,
            )
            # Skip auth step and go directly to the download/launch pipeline
            self.start_download_pipeline(step_offset=cur_offset)
            return
        
        if getattr(self, 'is_offline', False):
            self.log("[System] Offline mode detected. Skipping online authentication.")
            
            cache_loaded = False
            try:
                cache_root = _get_cache_root()
                active_profile_file = cache_root / 'active_profile.txt'
                if active_profile_file.exists():
                    with open(active_profile_file, 'r') as f:
                        active_profile = f.read().strip()
                    account_file = cache_root / active_profile / 'account.json'
                    if account_file.exists():
                        with open(account_file, 'r') as f:
                            acc = json.load(f)
                        self.auth_data = {
                            'mc_username': acc.get('mc_username', 'OfflinePlayer'),
                            'mc_uuid': acc.get('mc_uuid', '00000000-0000-0000-0000-000000000000'),
                            'mc_access_token': acc.get('mc_access_token', 'offline'),
                            'xbox_xuid': acc.get('xbox_xuid', 'offline'),
                            'launch_client_id': acc.get('launch_client_id', 'FastMCL')
                        }
                        self.log("[System] Loaded offline auth from .cache folder.")
                        cache_loaded = True
            except Exception as e:
                self.log(f"[Warning] Failed to load from .cache: {e}")

            if not cache_loaded:
                config_path = get_dir("versions") / self.selected_version / "command_config.json"
                if config_path.exists():
                    try:
                        with open(config_path, "r") as f:
                            cfg = json.load(f)
                        self.auth_data = {
                            'mc_username': cfg.get('auth_player_name', 'OfflinePlayer'),
                            'mc_uuid': cfg.get('auth_uuid', '00000000-0000-0000-0000-000000000000'),
                            'mc_access_token': cfg.get('auth_access_token', 'offline'),
                            'xbox_xuid': cfg.get('auth_xuid', 'offline'),
                            'launch_client_id': cfg.get('clientid', 'FastMCL')
                        }
                        self.log("[System] Loaded offline auth from command_config.json.")
                    except Exception as e:
                        self.log(f"[Error] Failed to parse command_config: {e}")
                        self.auth_data = {'mc_username': 'OfflinePlayer', 'mc_uuid': '0', 'mc_access_token': '0', 'xbox_xuid': '0', 'launch_client_id': '0'}
                else:
                    self.log("[System] No command_config found. Using generic offline profile.")
                    self.auth_data = {'mc_username': 'OfflinePlayer', 'mc_uuid': '0', 'mc_access_token': '0', 'xbox_xuid': '0', 'launch_client_id': '0'}
            self._launch_total_steps = DownloadPipelineWorker.estimate_step_count(
                self.selected_version,
                True,
                bool(getattr(self, "dev_mode", False)),
                bool(getattr(self, "skip_verification", True)),
                include_auth=False,
                step_offset=cur_offset,
            )
            self.start_download_pipeline(step_offset=cur_offset)
            return

        # Step 1 (+ cur_offset): Authentication (tries native Windows sign-in first on Windows, then linked-accounts fallback on close/failure)
        self._launch_total_steps = DownloadPipelineWorker.estimate_step_count(
            self.selected_version,
            False,
            bool(getattr(self, "dev_mode", False)),
            bool(getattr(self, "skip_verification", True)),
            include_auth=True,
            step_offset=cur_offset,
        )
        self._begin_auth_flow(from_launch=True)

    def handle_auth_stdout(self):
        data = self.process.readAllStandardOutput().data().decode('utf-8')
        for line in data.splitlines():
            line = line.strip()
            if not line: continue
            
            try:
                obj = json.loads(line)
                if not isinstance(obj, dict):
                    self.log(f"AUTH: {line}")
                    continue
            except json.JSONDecodeError:
                self.log(f"AUTH: {line}")
                continue

            if obj.get("status") == "pending_oauth_popup":
                url = obj.get("auth_url")
                hint = obj.get("login_hint") or getattr(self, "_pending_login_hint", None)
                self.log("[System] Waiting for user to complete Microsoft login in popup window...")
                self._update_auth_progress(25.0, "Waiting for Microsoft sign-in in popup...")
                self.open_browser(url, login_hint=hint, mode="oauth_popup")
            elif obj.get("status") == "pending_browser_login":
                code = obj.get("user_code") or ""
                url = obj.get("verification_uri") or "https://www.microsoft.com/link"
                self.log(f"[System] Opened default web browser for sign-in ({url}). Code: {code}")
                if code:
                    try:
                        cb = QGuiApplication.clipboard()
                        if cb:
                            cb.setText(code)
                    except Exception:
                        pass
                    self._update_auth_progress(25.0, f"Finish signing in in your browser (Code copied: {code})")
                else:
                    self._update_auth_progress(25.0, "Finish signing in in your default web browser...")
            elif obj.get("status") == "pending_login":
                url = obj.get("verification_uri")
                code = obj.get("user_code")
                hint = obj.get("login_hint") or getattr(self, "_pending_login_hint", None)
                if code:
                    self.log(f"[System] Authentication code: {code} (Copied to clipboard)")
                    try:
                        cb = QGuiApplication.clipboard()
                        if cb:
                            cb.setText(code)
                    except Exception:
                        pass
                self.log("[System] Waiting for user to complete Microsoft login in popup window...")
                self._update_auth_progress(25.0, "Waiting for Microsoft verification...")
                self.open_browser(url, login_hint=hint, user_code=code, mode="device_code")
            elif obj.get("status") == "needs_mc_profile_creation":
                self._cleanup_browser()
                self.log("[System] Microsoft account owns Minecraft: Java Edition, but has no Java profile yet.")
                self._update_auth_progress(68.0, "Choose a Minecraft username to create your profile...")
                QTimer.singleShot(0, lambda: self._prompt_create_minecraft_profile())
            elif obj.get("status") == "mc_profile_create_error":
                err_txt = str(obj.get("details") or "Could not create Minecraft profile.")
                self.log(f"[Error] {err_txt}")
                QTimer.singleShot(0, lambda m=err_txt: self._prompt_create_minecraft_profile(initial_error=m))
            elif "mc_username" in obj:
                if getattr(self, "_pending_login_hint", None) and not obj.get("msa_email"):
                    obj["msa_email"] = self._pending_login_hint
                self.auth_data = obj
                self._login_succeeded = True
                target_pid = getattr(self, "_pending_auth_profile", None)
                if target_pid:
                    save_auth_cache_for_profile(target_pid, obj)
                else:
                    save_auth_cache(obj)
                self._cleanup_browser()
                self._update_auth_progress(75.0, "Loading profile and textures...")
                QApplication.processEvents()
            elif "error" in obj:
                err_details = str(obj.get("details") or "")
                if err_details:
                    self._last_auth_error_details = err_details
                self.log(f"[Error] {obj.get('error')}: {err_details}")

    def _finalize_auth(self, obj):
        target_pid = getattr(self, "_pending_auth_profile", None)
        if target_pid:
            save_auth_cache_for_profile(target_pid, obj)
        else:
            save_auth_cache(obj)
        self._pending_auth_profile = None
        self.previous_active_profile = None
        self._auth_cancelled_profile = None
        self.logout_btn.setVisible(True)
        self.switch_account_btn.setVisible(True)
        self.login_btn.setVisible(False)
        self.update_profile_banner()
        self.log(f"[Success] Authenticated as {obj['mc_username']}")

    def _prompt_create_minecraft_profile(self, initial_error: Optional[str] = None):
        """Prompt user to choose a Java Edition username when they own Minecraft but never created a profile."""
        proc = getattr(self, "process", None)
        if not proc:
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("Create Minecraft: Java Edition Profile")
        dlg.setMinimumWidth(440)
        v = QVBoxLayout(dlg)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(10)

        info_lbl = QLabel(
            "Your Microsoft account owns <b>Minecraft: Java Edition</b>, but doesn't have a "
            "Java Edition username/profile yet (this happens if you've never opened the official "
            "Minecraft Launcher before).<br><br>"
            "Enter your desired in-game Minecraft username to create it now:"
        )
        info_lbl.setWordWrap(True)
        v.addWidget(info_lbl)

        err_lbl = QLabel(initial_error or "")
        err_lbl.setWordWrap(True)
        err_lbl.setStyleSheet("color: #ff6b6b; font-weight: bold;")
        err_lbl.setVisible(bool(initial_error))
        v.addWidget(err_lbl)

        name_edit = QLineEdit()
        name_edit.setMaxLength(16)
        name_edit.setPlaceholderText("3-16 characters (letters, numbers, _)")
        v.addWidget(name_edit)

        hint_lbl = QLabel("Allowed: 3-16 characters using A-Z, 0-9, and _ only.")
        hint_lbl.setStyleSheet("color: #888; font-size: 11px;")
        v.addWidget(hint_lbl)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        create_btn = QPushButton("Create Profile")
        create_btn.setDefault(True)
        create_btn.setEnabled(False)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(create_btn)
        v.addLayout(btn_row)

        def _validate(txt: str):
            ok = bool(re.fullmatch(r"[A-Za-z0-9_]{3,16}", txt.strip()))
            create_btn.setEnabled(ok)

        name_edit.textChanged.connect(_validate)
        create_btn.clicked.connect(dlg.accept)
        cancel_btn.clicked.connect(dlg.reject)
        name_edit.setFocus()

        if dlg.exec() == QDialog.DialogCode.Accepted:
            chosen = name_edit.text().strip()
            self.log(f"[System] Creating Minecraft: Java Edition profile '{chosen}'...")
            self._update_auth_progress(72.0, f"Creating Minecraft profile '{chosen}'...")
            try:
                proc.write((json.dumps({"create_profile": True, "profile_name": chosen}) + "\n").encode("utf-8"))
            except Exception as e:
                self.log(f"[Error] Failed to send profile creation request: {e}")
        else:
            try:
                proc.write(b'{"cancel": true}\n')
                proc.closeWriteChannel()
            except Exception:
                pass

    def handle_stderr(self):
        if not self.process: return
        data = self.process.readAllStandardError().data().decode('utf-8')
        for line in data.splitlines():
            line = line.strip()
            if line:
                self.log(line)

    def auth_finished(self, exitCode, exitStatus):
        self._cleanup_browser()

        if exitCode != 0 or not getattr(self, "_login_succeeded", False) or not self.auth_data:
            self._revert_cancelled_auth_profile()

            if getattr(self, "_wam_fallback_eligible", False) and supports_windows_wam():
                self._wam_fallback_eligible = False
                from_launch = getattr(self, "_auth_from_launch", False)
                preserve_force = getattr(self, "_auth_was_force_new", False)
                self.log("[System] Windows sign-in did not complete; checking Windows-linked accounts...")
                self.status_label.setText("Select an account or another sign-in method...")
                proceed, selected_win_acc = self._prompt_windows_linked_accounts(
                    header_text=(
                        "Windows sign-in did not complete or was closed.\n"
                        "Would you like to log in with one of these Windows-linked accounts?"
                    )
                )
                if proceed:
                    self._begin_auth_flow(
                        from_launch=from_launch,
                        selected_win_acc=selected_win_acc,
                        force_popup=True,
                        preserve_force_new=preserve_force,
                        reset_progress=False,
                    )
                    return

            self.is_authenticating = False
            self._monotonic_progress_active = False
            self._max_launch_pct = 0
            self._launch_step_offset = 0
            self._pending_batch_after_auth = None
            self.step_progress_bar.setVisible(False)
            self.step_progress_bar.setRange(0, 100)
            self.is_pipeline_running = False
            self.setWindowTitle("FastMCL")
            self.log("[Error] Authentication failed or cancelled.")
            last_err = str(getattr(self, "_last_auth_error_details", "") or "")
            if any(
                tok in last_err
                for tok in (
                    "does not own Minecraft: Java Edition",
                    "owns Minecraft: Bedrock Edition only",
                    "does not have a Minecraft: Java Edition profile",
                    "minecraft/profile",
                )
            ):
                self.status_label.setText("This Microsoft account does not own Minecraft: Java Edition.")
                self.show_progress_error("Authentication", "Minecraft: Java Edition not found on this account")
                QMessageBox.warning(
                    self,
                    "Minecraft: Java Edition Not Found",
                    last_err,
                )
            else:
                self.status_label.setText("Authentication Failed.")
                self.show_progress_error("Authentication", "Login Failed or Cancelled")

            self.auth_data = get_auth_cache()  # Reload reverted profile's auth data
            self.update_profile_banner()  # Show previous account's banner
            self._refresh_auth_buttons()
            self.update_running_instances_ui()
            self.update_ui_state()
            return

        # Keep the loading bar visible while finalizing authentication & loading profile textures
        self._update_auth_progress(80.0, "Finalizing authentication...")
        QApplication.processEvents()

        self._finalize_auth(self.auth_data)
        self._update_auth_progress(
            100.0,
            "Login complete!" if self.is_just_logging_in else "Authentication complete.",
        )
        self.is_authenticating = False

        if self.is_just_logging_in:
            self._monotonic_progress_active = False
            self._max_launch_pct = 0
            self.is_pipeline_running = False
            self.step_progress_bar.setRange(0, 100)
            self.step_progress_bar.setValue(100)
            self.step_progress_bar.setFormat("Login complete! (100%)")
            self.log("[System] Login complete. Ready to play.")
            self.status_label.setText("Ready to launch.")
            self.update_ui_state()
            self.update_window_size()
            QTimer.singleShot(800, lambda: self.step_progress_bar.setVisible(False) if not getattr(self, 'is_pipeline_running', False) and not getattr(self, 'is_authenticating', False) else None)
        elif getattr(self, "_pending_batch_after_auth", None):
            pending_batch = self._pending_batch_after_auth
            self._pending_batch_after_auth = None
            self.is_pipeline_running = False
            self.start_batch_install(
                pending_batch["items"],
                target_profile=pending_batch.get("target_profile"),
                launch_last=True,
                quick_play=pending_batch.get("quick_play"),
                _step_offset=1,
                _keep_progress=True,
            )
        else:
            next_offset = int(getattr(self, "_launch_step_offset", 0)) + 1
            self.start_download_pipeline(step_offset=next_offset)
        
    def start_download_pipeline(self, step_offset: Optional[int] = None):
        self.clear_progress_error()
        self.is_pipeline_running = True
        cur_offset = int(getattr(self, "_launch_step_offset", 0)) if step_offset is None else max(0, int(step_offset))
        self._launch_step_offset = cur_offset
        self._monotonic_progress_active = True
        self.task_progress_bar.setFormat("Current Task: %p%")
        self.set_progress_visible(True)
        self.update_ui_state()
        self.log("")
        self.log("=== Authentication Complete. Proceeding to Downloads ===")

        is_trial = bool(self.auth_data and self.auth_data.get("owns_minecraft") is False)
        self._pipeline_worker = DownloadPipelineWorker(
            version=self.selected_version,
            auth_data=self.auth_data,
            is_offline=getattr(self, 'is_offline', False),
            is_trial=is_trial,
            dev_mode=getattr(self, 'dev_mode', False),
            quick_play=getattr(self, 'selected_quick_play', None),
            skip_verification=getattr(self, 'skip_verification', True),
            step_offset=cur_offset,
            profile_name=getattr(self, 'selected_profile_name', None),
            parent=self
        )
        self._pipeline_worker.progress_sig.connect(self._on_worker_progress)
        self._pipeline_worker.log_sig.connect(self.log)
        self._pipeline_worker.done_sig.connect(self._on_worker_done)
        self._pipeline_worker.start()

    def _on_worker_progress(self, current_step: int, total_steps: int, step_name: str, task_percent: float, status_str: str):
        if not self.is_pipeline_running:
            return
        self._apply_step_progress(current_step, total_steps, step_name, task_percent, status_str)

    def _on_worker_done(self, success: bool, result, error_msg: str):
        self._pipeline_worker = None
        self._monotonic_progress_active = False
        self._max_launch_pct = 0
        self._launch_step_offset = 0
        if not success:
            self.is_pipeline_running = False
            self.log("")
            self.log(f"[Error] {error_msg}")
            started_remaining = [x for x in getattr(self, 'running_instances', []) if x.get('started')]
            if started_remaining:
                # Other instances are already running: inform user without breaking the running games
                rem_count = len(started_remaining)
                self.status_label.setText(f"[Error] Launch failed: {error_msg}. {rem_count} instance{'s' if rem_count > 1 else ''} still running.")
                self.task_progress_bar.setRange(0, 100)
                self.task_progress_bar.setValue(100)
                self.task_progress_bar.setFormat(f"Game Running! ({rem_count} instances)" if rem_count > 1 else "Game Running!")
                self.step_progress_bar.setRange(0, 100)
                self.step_progress_bar.setValue(100)
            else:
                self.status_label.setText(f"Launch Failed: {error_msg}")
                self.show_progress_error("Launch Pipeline", error_msg)
            self.update_running_instances_ui()
            self.update_ui_state()
            return

        self.clear_progress_error()
        filled_command, cwd = result
        dyn_meta = getattr(self, "_pending_launch_dynamic_meta", None)
        launch_target_id = getattr(self, "_pending_launch_target_id", None)
        self._pending_launch_dynamic_meta = None
        self._pending_launch_target_id = None
        dyn_superseded = False
        if dyn_meta:
            try:
                dyn_p, _dyn_l, _dyn_mc, _dyn_b, _dyn_rmc, dyn_rver = dyn_meta
                dyn_tid = make_latest_config_id(_dyn_l, _dyn_mc, _dyn_b)
                prev_rver = next(
                    (
                        str(c.get("resolved_version") or "")
                        for c in get_downloaded_latest_configs(profile_name=dyn_p)
                        if str(c.get("target_id") or "") == dyn_tid
                    ),
                    "",
                )
                record_downloaded_latest_config(*dyn_meta)
                if prev_rver and prev_rver != dyn_rver:
                    dyn_superseded = True
            except Exception:
                pass
        self.load_versions()
        if dyn_target_to_select := (make_latest_config_id(dyn_meta[1], dyn_meta[2], dyn_meta[3]) if dyn_meta else None):
            idx_dyn = self.version_combo.findData(dyn_target_to_select)
            if idx_dyn >= 0:
                self.version_combo.setCurrentIndex(idx_dyn)
        if dyn_superseded:
            self.run_startup_garbage_collection()

        self.step_progress_bar.setValue(100)
        self.step_progress_bar.setFormat("Step Done - 100%")
        self.task_progress_bar.setRange(0, 0)
        self.task_progress_bar.setFormat("Launching...")
        self.status_label.setText(f"Launching Minecraft {self.selected_version}...")

        self.log("")
        self.log(f"[COMMAND] {' '.join(filled_command)}")

        self._launch_game_instance(filled_command, cwd, target_id=launch_target_id)

    def _launch_game_instance(self, command: list, cwd: str, target_id: Optional[str] = None):
        """Spawn a dedicated QProcess for a Minecraft game instance so multiple instances can run concurrently."""
        game_proc = QProcess(self)
        if cwd:
            game_proc.setWorkingDirectory(cwd)
        program = command[0]
        args = command[1:]
        game_proc.setProgram(program)
        game_proc.setArguments(args)

        inst_id = self._next_instance_id
        self._next_instance_id += 1

        profile_name = getattr(self, 'selected_profile_name', None) or self.get_active_profile_name()
        mc_username = self.auth_data.get('mc_username', 'Player') if self.auth_data else 'Player'

        inst = {
            "id": inst_id,
            "process": game_proc,
            "version": self.selected_version,
            "target_id": target_id or self.selected_version,
            "profile": profile_name,
            "username": mc_username,
            "started": False,
            "stopped_by_user": False,
            "window_timer": None,
            "fallback_timer": None,
            "log_lines": [],
            "log_window": None,
        }
        self.running_instances.append(inst)
        if len(self.running_instances) > 1:
            self.log(f"[System] Starting instance {inst_id} ({self.selected_version}). Individual game logs are available via 'Show Logs'.")
        self._evaluate_game_performance_mode()
        self.update_ui_state()

        game_proc.readyReadStandardOutput.connect(lambda i=inst: self._handle_instance_stdout(i))
        game_proc.readyReadStandardError.connect(lambda i=inst: self._handle_instance_stderr(i))
        game_proc.finished.connect(
            lambda exitCode, exitStatus, i=inst: self._on_instance_finished(i, exitCode, exitStatus)
        )
        game_proc.start()

        # Window detection timer: polls every 150ms for the actual game window
        window_timer = QTimer(self)
        window_timer.setInterval(150)
        window_timer.timeout.connect(lambda i=inst: self._poll_instance_window(i))
        inst["window_timer"] = window_timer
        window_timer.start()

        # Fallback timer (60s) in case window enumeration doesn't catch it
        fallback_timer = QTimer(self)
        fallback_timer.setSingleShot(True)
        fallback_timer.timeout.connect(lambda i=inst: self._mark_instance_started(i))
        inst["fallback_timer"] = fallback_timer
        fallback_timer.start(60000)

    def _poll_instance_window(self, inst: dict):
        if inst.get("started") or inst not in self.running_instances:
            if inst.get("window_timer"):
                inst["window_timer"].stop()
                inst["window_timer"] = None
            return

        proc = inst.get("process")
        if not proc or proc.state() == QProcess.ProcessState.NotRunning:
            if inst.get("window_timer"):
                inst["window_timer"].stop()
                inst["window_timer"] = None
            return

        pid = proc.processId()
        if not pid:
            return

        try:
            if is_minecraft_window_visible(pid, inst.get("version", "")):
                self._mark_instance_started(inst)
        except Exception:
            pass

    def _mark_instance_started(self, inst: dict):
        if inst.get("started") or inst not in self.running_instances:
            return
        proc = inst.get("process")
        if not proc or proc.state() == QProcess.ProcessState.NotRunning:
            return

        if inst.get("window_timer"):
            inst["window_timer"].stop()
            inst["window_timer"] = None
        if inst.get("fallback_timer"):
            inst["fallback_timer"].stop()
            inst["fallback_timer"] = None
        if inst.get("startup_timer"):
            inst["startup_timer"].stop()
            inst["startup_timer"] = None

        inst["started"] = True
        self.is_pipeline_running = False
        self.clear_progress_error()

        self.step_progress_bar.setRange(0, 100)
        self.step_progress_bar.setValue(100)
        self.step_progress_bar.setFormat("Step Done - 100%")
        self.task_progress_bar.setRange(0, 100)
        self.task_progress_bar.setValue(100)

        started_count = len([x for x in self.running_instances if x.get("started")])
        if started_count > 1:
            self.task_progress_bar.setFormat(f"Game Running! ({started_count} instances)")
            self.setWindowTitle(f"FastMCL - {started_count} Instances Playing")
            self.status_label.setText(f"Minecraft is running ({started_count} active instances).")
        else:
            self.task_progress_bar.setFormat("Game Running!")
            self.setWindowTitle(f"Minecraft - {inst['version']} - Playing")
            self.status_label.setText(f"Minecraft {inst['version']} is now running.")

        if self.remember_version:
            remembered = inst.get("target_id") or inst["version"]
            config = load_launcher_config()
            config["last_played_version"] = remembered
            save_launcher_config(config)
            self.last_played_version = remembered

        self.log(f"[SUCCESS] Minecraft {inst['version']} ({inst['profile']}) launched successfully!")
        self._evaluate_game_performance_mode()
        self.update_running_instances_ui()

    def _check_instance_output_line(self, inst: dict, line: str):
        if "Failed to create backend Vulkan" in line or "does not support Vulkan" in line:
            inst["vulkan_failed"] = True
        if not inst.get("started"):
            if (
                "OpenAL initialized" in line
                or "Sound engine started" in line
                or "Created: " in line
                or "Backend library: LWJGL" in line
            ):
                self._mark_instance_started(inst)

    def _log_instance_line(self, inst: dict, line: str):
        if "log_lines" not in inst:
            inst["log_lines"] = []
        inst["log_lines"].append(line)

        log_win = inst.get("log_window")
        if log_win and hasattr(log_win, "append_log"):
            log_win.append_log(self._format_log_line(line))

        # When only 1 instance is running, mirror to the main console log
        # When multiple instances are running, main console log displays main python program logs
        running_count = len(getattr(self, 'running_instances', []))
        if running_count <= 1:
            self.log(line)

    def _handle_instance_stdout(self, inst: dict):
        proc = inst.get("process")
        if not proc:
            return
        data = proc.readAllStandardOutput().data().decode("utf-8", errors="replace")
        for line in data.splitlines():
            line = line.strip()
            if not line:
                continue
            self._check_instance_output_line(inst, line)
            self._log_instance_line(inst, line)

    def _handle_instance_stderr(self, inst: dict):
        proc = inst.get("process")
        if not proc:
            return
        data = proc.readAllStandardError().data().decode("utf-8", errors="replace")
        for line in data.splitlines():
            line = line.strip()
            if not line:
                continue
            self._check_instance_output_line(inst, line)
            self._log_instance_line(inst, line)

    def show_progress_error(self, step_title: str, error_detail: str):
        """Show a failure using the native progress bar style plus the red Windows taskbar error state."""
        self.step_progress_bar.setStyleSheet("")
        self.task_progress_bar.setStyleSheet("")
        self.step_progress_bar.setRange(0, 100)
        self.step_progress_bar.setValue(0)
        self.step_progress_bar.setFormat(f"Failed: {step_title}")

        self.task_progress_bar.setRange(0, 100)
        self.task_progress_bar.setValue(0)
        self.task_progress_bar.setFormat(f"Error: {error_detail}")

        self.set_progress_visible(True)
        set_taskbar_progress_state(self, "error")

    def clear_progress_error(self):
        """Restore default progress bar styling and clear the taskbar error state."""
        self.step_progress_bar.setStyleSheet("")
        self.task_progress_bar.setStyleSheet("")
        set_taskbar_progress_state(self, "none")

    def _on_instance_finished(self, inst: dict, exitCode: int, exitStatus):
        if inst.get("window_timer"):
            inst["window_timer"].stop()
            inst["window_timer"] = None
        if inst.get("fallback_timer"):
            inst["fallback_timer"].stop()
            inst["fallback_timer"] = None
        if inst.get("startup_timer"):
            inst["startup_timer"].stop()
            inst["startup_timer"] = None

        was_started = inst.get("started", False)
        stopped_by_user = inst.get("stopped_by_user", False)
        is_crash = (exitCode != 0 and not stopped_by_user)

        if inst in self.running_instances:
            self.running_instances.remove(inst)
        self._evaluate_game_performance_mode()
        try:
            sync_profile_mirror_links_back(inst.get("profile"))
        except Exception:
            pass
        # Refresh Quick Play worlds/servers cleanly after a Minecraft instance closes
        self.setup_quick_play()
        self.refresh_profile_cards()

        ver = inst.get("version", "Unknown")
        prof = inst.get("profile", "Default")

        log_win = inst.get("log_window")
        if log_win and hasattr(log_win, "update_instance_state"):
            log_win.update_instance_state(is_running=False, exit_code=exitCode)

        self.log("")
        if stopped_by_user:
            self.log(f"=== Minecraft {ver} ({prof}) Stopped! ===")
        elif is_crash:
            if not was_started:
                self.log(f"[Error] Minecraft {ver} ({prof}) crashed during startup with code {exitCode}.")
            else:
                self.log(f"[Error] Minecraft {ver} ({prof}) crashed with exit code {exitCode}.")
            if exitCode in (-1073741819, 3221225477, -1073740791) or inst.get("vulkan_failed"):
                self.log(
                    "[Tip] Native graphics/access violation (-1073741819) often happens on older/non-Vulkan 1.2 GPUs "
                    "trying Vulkan/SDL. Switching preferredGraphicsBackend to OpenGL resolves repeat crashes."
                )
                self.check_opengl_backend_prompt(
                    extra_vulkan_failed=bool(inst.get("vulkan_failed")),
                    last_exit_code=exitCode,
                    profile_name=prof,
                )
        else:
            self.log(f"=== Minecraft {ver} ({prof}) Closed! ===")

        started_remaining = [x for x in self.running_instances if x.get("started")]
        unstarted_remaining = [x for x in self.running_instances if not x.get("started")]

        # If this instance was still starting, ensure pipeline is marked not running
        if not was_started and not unstarted_remaining:
            self.is_pipeline_running = False

        if started_remaining:
            # Other instances are still running
            # Reset task progress bar from any indeterminate (0, 0) state
            self.task_progress_bar.setRange(0, 100)
            self.task_progress_bar.setValue(100)
            self.step_progress_bar.setRange(0, 100)
            self.step_progress_bar.setValue(100)

            rem_count = len(started_remaining)
            if rem_count > 1:
                self.task_progress_bar.setFormat(f"Game Running! ({rem_count} instances)")
                self.setWindowTitle(f"FastMCL - {rem_count} Instances Playing")
            else:
                self.task_progress_bar.setFormat("Game Running!")
                self.setWindowTitle(f"Minecraft - {started_remaining[0]['version']} - Playing")

            surviving_text = f"{rem_count} instance{'s' if rem_count > 1 else ''} still running"
            if is_crash:
                phase = "during startup" if not was_started else "unexpectedly"
                self.status_label.setText(f"[Crash] Minecraft {ver} ({prof}) crashed {phase} (code {exitCode}). {surviving_text}.")
            elif stopped_by_user:
                self.status_label.setText(f"Stopped Minecraft {ver} ({prof}). {surviving_text}.")
            else:
                self.status_label.setText(f"Minecraft {ver} ({prof}) closed. {surviving_text}.")

            self.update_running_instances_ui()
            self.update_ui_state()

        elif unstarted_remaining:
            # Another instance is currently in the middle of launching
            if is_crash:
                self.log(f"[Warning] Minecraft {ver} ({prof}) crashed (code {exitCode}) while next instance is starting.")
            self.update_running_instances_ui()
            self.update_ui_state()

        else:
            # 0 instances left
            self.update_running_instances_ui()
            if not self.is_pipeline_running:
                if is_crash:
                    self.show_progress_error(
                        f"Minecraft {ver} Crashed",
                        f"Process exited with code {exitCode}"
                    )
                    self.status_label.setText(f"Launch Failed: Minecraft {ver} ({prof}) exited with code {exitCode}.")
                    self.update_ui_state()
                else:
                    self.status_label.setText("Game stopped." if stopped_by_user else "Game closed.")
                    self.reset_ui()

    def reset_ui(self):
        self.is_pipeline_running = False
        self.is_authenticating = False
        self._shortcut_launch_pending = False
        self.clear_progress_error()
        self._evaluate_game_performance_mode()
        started_remaining = [x for x in getattr(self, 'running_instances', []) if x.get('started')]
        if started_remaining:
            if len(started_remaining) > 1:
                self.setWindowTitle(f"FastMCL - {len(started_remaining)} Instances Playing")
                self.task_progress_bar.setFormat(f"Game Running! ({len(started_remaining)} instances)")
            else:
                self.setWindowTitle(f"Minecraft - {started_remaining[0]['version']} - Playing")
                self.task_progress_bar.setFormat("Game Running!")
            self.step_progress_bar.setRange(0, 100)
            self.step_progress_bar.setValue(100)
            self.task_progress_bar.setRange(0, 100)
            self.task_progress_bar.setValue(100)
            self.update_running_instances_ui()
            self.update_ui_state()
            return

        if getattr(self, "_pending_banner_refresh", False) and not getattr(self, "_game_perf_paused", False):
            self._pending_banner_refresh = False
            prev_status = self.status_label.text() if hasattr(self, "status_label") else ""
            self.update_profile_banner()
            if prev_status and prev_status not in ("Loading profile and textures...", "Preparing shortcut launch...", "Profile ready"):
                self.status_label.setText(prev_status)

        self.setWindowTitle("FastMCL")
        self.step_progress_bar.setRange(0, 100)
        self.step_progress_bar.setValue(100)
        self.step_progress_bar.setFormat("%p%")
        self.task_progress_bar.setRange(0, 100)
        self.task_progress_bar.setValue(100)
        self.task_progress_bar.setFormat("Current Task: %p%")
        self.set_progress_visible(False)
        self.update_running_instances_ui()
        self.update_ui_state()

    # --- Browser Window Code (from old GUI) ---
    def open_browser(self, url, login_hint: Optional[str] = None, user_code: Optional[str] = None, mode: str = "device_code"):
        class LoginBrowserWindow(QMainWindow):
            def __init__(self, parent_launcher):
                super().__init__()
                self.parent_launcher = parent_launcher
            def closeEvent(self, event):
                if getattr(self, '_is_closing', False):
                    super().closeEvent(event)
                    return
                self._is_closing = True
                
                # Immediately destroy the browser to violently abort any active Passkey/WebAuthn prompts
                self.parent_launcher._cleanup_browser()
                
                if (
                    (
                        getattr(self.parent_launcher, 'is_just_logging_in', False)
                        or getattr(self.parent_launcher, 'is_authenticating', False)
                    )
                    and not getattr(self.parent_launcher, '_login_succeeded', False)
                    and not getattr(self.parent_launcher, '_browser_auth_done', False)
                ):
                    proc = getattr(self.parent_launcher, 'process', None)
                    if proc:
                        try:
                            if getattr(self.parent_launcher, '_browser_mode', '') == 'oauth_popup':
                                proc.write(b'{"error": "cancelled"}\n')
                                proc.closeWriteChannel()
                        except Exception:
                            pass
                        proc.kill()
                        try:
                            proc.waitForFinished(1000)
                        except Exception:
                            pass
                super().closeEvent(event)

        self._browser_login_hint = (login_hint or "").strip() or None
        self._browser_user_code = (user_code or "").strip() or None
        self._browser_mode = mode or "device_code"
        self._browser_start_url = url
        self._browser_auth_done = False
        self._initial_load_finished = False
        self.browser_window = LoginBrowserWindow(self)
        if user_code:
            self.browser_window.setWindowTitle(f"Microsoft Login - Code: {user_code} (Copied to Clipboard)")
        else:
            self.browser_window.setWindowTitle("Microsoft Login - Minecraft Launcher")
        self.browser_window.resize(600, 780)
        self.browser_window.setMinimumSize(520, 660)
        
        self.browser_central = QWidget()
        main_layout = QVBoxLayout(self.browser_central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        if user_code:
            code_banner = QWidget()
            code_banner.setStyleSheet("background-color: #0078D7; color: white;")
            banner_layout = QHBoxLayout(code_banner)
            banner_layout.setContentsMargins(12, 8, 12, 8)
            banner_lbl = QLabel(f"Code: <b><font size='+1'>{user_code}</font></b>  (Copied to clipboard - paste if prompted)")
            banner_lbl.setStyleSheet("color: white; font-size: 13px;")
            banner_layout.addWidget(banner_lbl, stretch=1)
            copy_btn = QPushButton("Copy Code")
            copy_btn.setStyleSheet("background-color: white; color: #0078D7; font-weight: bold; border-radius: 4px; padding: 4px 12px;")
            copy_btn.clicked.connect(lambda: QGuiApplication.clipboard().setText(user_code))
            banner_layout.addWidget(copy_btn)
            main_layout.addWidget(code_banner)

        browser_helper_bar = QWidget()
        browser_helper_bar.setStyleSheet("background-color: #252526; border-bottom: 1px solid #3c3c3c;")
        helper_layout = QHBoxLayout(browser_helper_bar)
        helper_layout.setContentsMargins(12, 6, 12, 6)
        helper_layout.setSpacing(8)
        default_helper_text = (
            "Using a phone or iCloud passkey? Click 'Open in Default Browser'."
            if os.name != "nt"
            else "Trouble with passkey or sign-in? You can switch to your default browser."
        )
        self.browser_helper_label = QLabel(default_helper_text)
        self.browser_helper_label.setWordWrap(True)
        self.browser_helper_label.setStyleSheet("color: #d4d4d4; font-size: 12px;")
        helper_layout.addWidget(self.browser_helper_label, stretch=1)
        self.browser_use_pwd_btn = QPushButton("Use Password")
        self.browser_use_pwd_btn.setVisible(False)
        self.browser_use_pwd_btn.setStyleSheet(
            "background-color: #4a4a4d; color: white; font-weight: bold; "
            "border-radius: 4px; padding: 5px 12px; font-size: 12px;"
        )
        self.browser_use_pwd_btn.clicked.connect(self._abort_webauthn_for_password)
        helper_layout.addWidget(self.browser_use_pwd_btn)
        open_ext_btn = QPushButton("Open in Default Browser")
        open_ext_btn.setStyleSheet(
            "background-color: #0078D7; color: white; font-weight: bold; "
            "border-radius: 4px; padding: 5px 12px; font-size: 12px;"
        )
        open_ext_btn.clicked.connect(self._switch_to_default_browser_login)
        helper_layout.addWidget(open_ext_btn)
        main_layout.addWidget(browser_helper_bar)

        view_container = QWidget()
        self.browser_layout = QGridLayout(view_container)
        self.browser_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(view_container, stretch=1)

        self._webauthn_js_active = False
        self._webauthn_os_active = False

        self.loading_widget = QWidget()
        self.loading_widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.loading_widget.setAutoFillBackground(True)
        self.loading_widget.setStyleSheet("background-color: rgba(32, 32, 32, 220);")
        loading_layout = QVBoxLayout(self.loading_widget)
        loading_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.loading_label = QLabel("Loading Secure Login...")
        self.loading_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.loading_label.setStyleSheet(
            "color: white; font-size: 18px; font-weight: bold; "
            "background-color: rgba(20, 20, 20, 210); padding: 18px 28px; border-radius: 8px;"
        )
        loading_layout.addWidget(self.loading_label)
        
        _web_core, _web_widgets = import_qt_webengine()
        QWebEnginePage, QWebEngineProfile, QWebEngineScript = (
            _web_core.QWebEnginePage,
            _web_core.QWebEngineProfile,
            _web_core.QWebEngineScript,
        )
        QWebEngineView = _web_widgets.QWebEngineView
        from utils import get_active_profile_id
        active_id = get_active_profile_id()

        if not hasattr(self, '_profile_cache'):
            self._profile_cache = {}
        if not self._browser_login_hint:
            # Off-the-record profile so prior sessions cannot silently log in the wrong user
            if "__ephemeral__" not in self._profile_cache:
                ep_prof = QWebEngineProfile()
                try:
                    ep_prof.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
                    ep_prof.setHttpCacheMaximumSize(8 * 1024 * 1024)
                    ep_prof.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies)
                except Exception:
                    pass
                self._profile_cache["__ephemeral__"] = ep_prof
            self.web_profile = self._profile_cache["__ephemeral__"]
            try:
                self.web_profile.cookieStore().deleteAllCookies()
            except Exception:
                pass
        else:
            profile_path = str((_get_cache_root() / active_id / "browser_cache").resolve())
            os.makedirs(profile_path, exist_ok=True)
            if active_id not in self._profile_cache:
                p = QWebEngineProfile(active_id)
                p.setPersistentStoragePath(profile_path)
                p.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
                try:
                    p.setHttpCacheMaximumSize(16 * 1024 * 1024)
                except Exception:
                    pass
                self._profile_cache[active_id] = p
            self.web_profile = self._profile_cache[active_id]

        from ms_accounts import build_webauthn_js_hook, supports_webauthn_in_qt
        _webauthn_supported = supports_webauthn_in_qt(QWebEnginePage)
        script = QWebEngineScript()
        script.setSourceCode(
            build_webauthn_js_hook(
                auto_fallback_ms=(3500 if (os.name != "nt" or not _webauthn_supported) else 0),
                disable_webauthn=(not _webauthn_supported),
            )
        )
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        script.setRunsOnSubFrames(True)
        script.setName("webauthn_hook_v2")
        
        # Remove old hook if present and insert updated hook
        for existing_s in list(self.web_profile.scripts().toList()):
            if existing_s.name() in ("webauthn_hook", "webauthn_hook_v2"):
                self.web_profile.scripts().remove(existing_s)
        self.web_profile.scripts().insert(script)
            
        class LoginWebPage(QWebEnginePage):
            def __init__(self, profile, parent_gui):
                super().__init__(profile)
                self.parent_gui = parent_gui
                
            def javaScriptConsoleMessage(self, level, message, lineNumber, sourceID):
                if message == "AGY_LOGIN_PAGE_COMPLETE":
                    self.parent_gui._browser_auth_done = True
                    if getattr(self.parent_gui, "browser_window", None):
                        self.parent_gui.browser_window.hide()
                    self.parent_gui._update_auth_progress(55.0, "Completing sign-in and fetching Minecraft profile...")
                    QApplication.processEvents()
                    return
                if message == "AGY_WEBAUTHN_START":
                    btn = getattr(self.parent_gui, "browser_use_pwd_btn", None)
                    if btn:
                        btn.setVisible(True)
                    if self.parent_gui._has_native_windows_webauthn(self):
                        self.parent_gui._set_webauthn_loading(js_active=True)
                    else:
                        self.parent_gui._set_browser_helper_notice(
                            "Passkey / security key check active. If no prompt opens, click 'Use Password' above or 'Open in Default Browser'.",
                            warning=False,
                        )
                    return
                if message == "AGY_WEBAUTHN_SUCCESS":
                    btn = getattr(self.parent_gui, "browser_use_pwd_btn", None)
                    if btn:
                        btn.setVisible(False)
                    if self.parent_gui._has_native_windows_webauthn(self):
                        self.parent_gui._webauthn_completed = True
                        self.parent_gui._set_webauthn_loading(js_active=True)
                        _safe_widget_delay(self.parent_gui, 6000, self.parent_gui._clear_stuck_webauthn_loading)
                    return
                if message in ("AGY_WEBAUTHN_AUTO_FALLBACK", "AGY_WEBAUTHN_END", "AGY_WEBAUTHN_CANCEL"):
                    btn = getattr(self.parent_gui, "browser_use_pwd_btn", None)
                    if btn:
                        btn.setVisible(False)
                    self.parent_gui._webauthn_completed = False
                    self.parent_gui._set_webauthn_loading(js_active=False)
                    if not self.parent_gui._has_native_windows_webauthn(self) or message == "AGY_WEBAUTHN_AUTO_FALLBACK":
                        self.parent_gui._set_browser_helper_notice(
                            "Passkey couldn't open in the embedded window. Choose 'Other ways to sign in' / Password below, or click 'Open in Default Browser'.",
                            warning=True,
                        )
                    return
                super().javaScriptConsoleMessage(level, message, lineNumber, sourceID)
                
        self.web_page = LoginWebPage(self.web_profile, self)
        try:
            for existing_ps in list(self.web_page.scripts().toList()):
                if existing_ps.name() in ("webauthn_hook", "webauthn_hook_v2"):
                    self.web_page.scripts().remove(existing_ps)
            self.web_page.scripts().insert(script)
        except Exception:
            pass
        try:
            from ms_accounts import attach_webauthn_ux_handler
            attach_webauthn_ux_handler(
                self.web_page,
                parent_window=self.browser_window,
                on_switch_browser=self._switch_to_default_browser_login,
            )
        except Exception as e:
            self.log(f"[System] Optional Qt WebAuthn dialog setup skipped: {e}")
        
        self.browser = QWebEngineView()
        self.browser.setPage(self.web_page)
        
        self.browser_layout.addWidget(self.browser, 0, 0)
        self.browser_layout.addWidget(self.loading_widget, 0, 0)

        self._browser_page_loading = True
        self._webauthn_completed = False
        self.browser.loadStarted.connect(self._on_browser_load_started)
        self.browser.load(QUrl(url))
        self.browser.loadFinished.connect(self.on_browser_load_finished)
        self.browser.urlChanged.connect(self.on_browser_url_changed)

        if self._has_native_windows_webauthn(self.web_page):
            # Poll for native Windows Security (WebAuthn / Passkey / Security Key) modal dialog on Windows 10+
            self._webauthn_poll_timer = QTimer(self.browser_window)
            self._webauthn_poll_timer.setInterval(120)
            self._webauthn_poll_timer.timeout.connect(self._poll_windows_webauthn_dialog)
            self._webauthn_poll_timer.start()
        else:
            self._webauthn_poll_timer = None
            if os.name == "nt":
                self._set_browser_helper_notice(
                    "Passkeys aren't supported in the legacy Windows 7 browser. Sign in with your password / email code below, or click 'Open in Default Browser'.",
                    warning=False,
                )

        self.browser_window.setCentralWidget(self.browser_central)
        self.loading_widget.show()
        self.loading_widget.raise_()
        _safe_widget_delay(self.browser_window, 8000, self._clear_stuck_initial_loading)
        self.browser_window.show()

    def _has_native_windows_webauthn(self, page_or_cls=None) -> bool:
        if os.name != "nt":
            return False
        try:
            from ms_accounts import supports_webauthn_in_qt
            target = page_or_cls if page_or_cls is not None else getattr(self, "web_page", None)
            return bool(supports_webauthn_in_qt(target))
        except Exception:
            return False

    def _abort_webauthn_for_password(self):
        btn = getattr(self, "browser_use_pwd_btn", None)
        if btn:
            try:
                btn.setVisible(False)
            except RuntimeError:
                pass
        page = getattr(self, "web_page", None)
        if page:
            try:
                page.runJavaScript(
                    "window.__agy_webauthn_ux_active = false;"
                    "window.__agy_abort_webauthn && window.__agy_abort_webauthn('Switched to password sign-in.');"
                )
            except RuntimeError:
                pass

    def _set_browser_helper_notice(self, text: str, warning: bool = False):
        lbl = getattr(self, "browser_helper_label", None)
        if not lbl:
            return
        try:
            lbl.setText(text)
            if warning:
                lbl.setStyleSheet("color: #ffd479; font-size: 12px; font-weight: bold;")
            else:
                lbl.setStyleSheet("color: #d4d4d4; font-size: 12px;")
        except RuntimeError:
            pass

    def _clear_stuck_initial_loading(self):
        if getattr(self, "_browser_page_loading", False) and not getattr(self, "_initial_load_finished", False):
            self._browser_page_loading = False
            self._set_webauthn_loading()

    def _clear_stuck_webauthn_loading(self):
        if getattr(self, "_webauthn_completed", False) and not getattr(self, "_browser_auth_done", False):
            self._webauthn_completed = False
            self._webauthn_js_active = False
            self._set_webauthn_loading()

    def _switch_to_default_browser_login(self):
        if getattr(self, "_browser_auth_done", False):
            return
        self._browser_auth_done = True
        mode = getattr(self, "_browser_mode", "")
        proc = getattr(self, "process", None)
        if mode == "oauth_popup" and proc:
            self.log("[System] Switching Microsoft sign-in to default web browser...")
            self._update_auth_progress(35.0, "Opening your default web browser for sign-in...")
            try:
                proc.write(b'{"switch_to_browser": true}\n')
                proc.closeWriteChannel()
            except Exception as e:
                self.log(f"[Error] Could not switch popup to browser mode: {e}")
            self._cleanup_browser()
            return

        # Fallback when already in device_code mode
        target_url = getattr(self, "_browser_start_url", None) or "https://www.microsoft.com/link"
        try:
            QDesktopServices.openUrl(QUrl(target_url))
        except Exception:
            pass
        self._cleanup_browser()

    def _on_browser_load_started(self):
        if getattr(self, "_initial_load_finished", False):
            return
        self._browser_page_loading = True
        if hasattr(self, 'loading_widget') and self.loading_widget:
            self.loading_widget.show()
            self.loading_widget.raise_()

    def _set_webauthn_loading(self, js_active: Optional[bool] = None, os_active: Optional[bool] = None):
        if js_active is not None:
            self._webauthn_js_active = js_active
        if os_active is not None:
            self._webauthn_os_active = os_active

        if not hasattr(self, 'loading_widget') or not self.loading_widget:
            return

        if (
            self._webauthn_js_active
            or self._webauthn_os_active
            or getattr(self, '_webauthn_completed', False)
            or getattr(self, '_browser_page_loading', False)
        ):
            self.loading_widget.show()
            self.loading_widget.raise_()
        else:
            self.loading_widget.hide()

    def _poll_windows_webauthn_dialog(self):
        """Detect if the native Windows Security (Passkey / Security Key / Hello) dialog is active."""
        if os.name != "nt" or not getattr(self, "browser_window", None):
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            is_open = False
            for cls_name in ("Credential Dialog Xaml Host", "AuthUXWnd"):
                hwnd = user32.FindWindowW(cls_name, None)
                if hwnd and user32.IsWindowVisible(hwnd):
                    is_open = True
                    break
            if not is_open:
                hwnd = user32.FindWindowW(None, "Windows Security")
                if hwnd and user32.IsWindowVisible(hwnd):
                    is_open = True
            if is_open != getattr(self, "_webauthn_os_active", False):
                self._set_webauthn_loading(os_active=is_open)
        except Exception:
            pass
    def _cleanup_browser(self):
        if getattr(self, '_is_cleaning_up', False):
            return
        self._is_cleaning_up = True
        self._webauthn_js_active = False
        self._webauthn_os_active = False
        self._webauthn_completed = False
        self._browser_page_loading = False
        self._initial_load_finished = False
        self._browser_start_url = None
        if getattr(self, '_webauthn_poll_timer', None):
            try:
                self._webauthn_poll_timer.stop()
            except Exception:
                pass
            self._webauthn_poll_timer = None
        if getattr(self, 'browser_window', None):
            try:
                self.browser_window.close()
            except RuntimeError:
                pass
            
            # Keep references locally
            browser = getattr(self, 'browser', None)
            page = getattr(self, 'web_page', None)
            prof = getattr(self, 'web_profile', None)
            
            # Remove them from self
            self.browser = None
            self.web_page = None
            self.web_profile = None
            self.loading_widget = None
            self.browser_helper_label = None
            
            # 1. Delete view
            if browser:
                try: browser.setPage(None)
                except: pass
                try: browser.deleteLater()
                except: pass
                del browser
                
            # 2. Synchronously delete page by dropping the last reference
            if page:
                try: page.deleteLater()
                except: pass
                del page
                
            # 3. We now cache profiles indefinitely in self._profile_cache to avoid Qt's strict teardown warnings
            pass

            if getattr(self, 'browser_window', None):
                try: self.browser_window.deleteLater()
                except RuntimeError: pass
            self.browser_window = None
        self._is_cleaning_up = False

    def on_browser_load_finished(self, ok):
        self._initial_load_finished = True
        self._browser_page_loading = False
        self._set_webauthn_loading()
        if ok and getattr(self, 'browser', None):
            code_val = json.dumps(getattr(self, '_browser_user_code', None) or "")
            hint_val = json.dumps(getattr(self, '_browser_login_hint', None) or "")
            js_code = f"""
                (function() {{
                    var targetCode = {code_val};
                    var targetHint = {hint_val};

                    function tryFillCodeAndHint() {{
                        if (targetCode) {{
                            var otc = document.querySelector('#otc, input[name="otc"], input#user_code, input[name="user_code"]');
                            if (otc && otc.offsetParent !== null && !otc.value) {{
                                otc.value = targetCode;
                                otc.dispatchEvent(new Event('input', {{ bubbles: true }}));
                                otc.dispatchEvent(new Event('change', {{ bubbles: true }}));
                                var nextBtn = document.querySelector('#idSIButton9, input[type=submit], button[type=submit]');
                                if (nextBtn && nextBtn.offsetParent !== null) {{
                                    setTimeout(function() {{ nextBtn.click(); }}, 250);
                                }}
                            }}
                        }}
                        if (targetHint) {{
                            var email = document.querySelector('input[type="email"], input[name="loginfmt"]');
                            if (email && email.offsetParent !== null && !email.value) {{
                                email.value = targetHint;
                                email.dispatchEvent(new Event('input', {{ bubbles: true }}));
                                email.dispatchEvent(new Event('change', {{ bubbles: true }}));
                            }}
                        }}
                    }}

                    function checkCompleteAndClick() {{
                        tryFillCodeAndHint();
                        var bodyText = (document.body && document.body.innerText) ? document.body.innerText.toLowerCase() : "";
                        var completeEl = document.querySelector('#message_Complete, #idDiv_RemoteConnect_Success, #idDiv_RemoteConnect_SuccessTitle');
                        if (
                            completeEl ||
                            bodyText.indexOf("you have signed in") !== -1 ||
                            bodyText.indexOf("you're signed in") !== -1 ||
                            bodyText.indexOf("you have now logged in") !== -1 ||
                            bodyText.indexOf("all done") !== -1 ||
                            bodyText.indexOf("you can close this window") !== -1 ||
                            bodyText.indexOf("you can now close this window") !== -1
                        ) {{
                            console.log("AGY_LOGIN_PAGE_COMPLETE");
                            return;
                        }}

                        // Do not auto-click Next if a visible empty email, password, or code input is waiting for the user
                        var visibleInputs = document.querySelectorAll('input[type="email"], input[name="loginfmt"], input[type="password"], input[name="passwd"], input#otc, input[name="otc"]');
                        for (var i = 0; i < visibleInputs.length; i++) {{
                            var inp = visibleInputs[i];
                            if (inp.offsetParent !== null && !inp.value) {{
                                return;
                            }}
                        }}

                        var consentBtn = document.querySelector('#acceptButton, [data-testid="appConsentPrimaryButton"]');
                        if (consentBtn && consentBtn.offsetParent !== null) {{
                            consentBtn.click();
                            return;
                        }}

                        var isKmsiPage = Boolean(document.querySelector('#KmsiDescription, #idDiv_Kmsi, input[name="DontShowAgain"]'));
                        if (isKmsiPage) {{
                            var yesBtn = document.querySelector('#idSIButton9, input[type=submit], button[type=submit]');
                            if (yesBtn && yesBtn.offsetParent !== null && yesBtn.value !== 'Cancel' && yesBtn.innerText !== 'Cancel') {{
                                yesBtn.click();
                            }}
                        }}
                    }}

                    var checkCount = 0;
                    var timer = setInterval(function() {{
                        checkCount++;
                        checkCompleteAndClick();
                        if (checkCount >= 25) {{
                            clearInterval(timer);
                        }}
                    }}, 400);
                    checkCompleteAndClick();
                }})();
            """
            self.browser.page().runJavaScript(js_code)

    def on_browser_url_changed(self, url):
        import urllib.parse
        url_str = url.toString()
        parsed = urllib.parse.urlparse(url_str)
        is_desktop_cb = (
            parsed.netloc.lower() == "login.live.com"
            and parsed.path.rstrip("/") == "/oauth20_desktop.srf"
        )
        qs_params = urllib.parse.parse_qs(parsed.query)
        if not qs_params and parsed.fragment:
            qs_params = urllib.parse.parse_qs(parsed.fragment)
        has_oauth_result = is_desktop_cb and ("code" in qs_params or "error" in qs_params)

        if has_oauth_result or "login.live.com/undefined" in url_str:
            if getattr(self, "_browser_auth_done", False):
                return
            self._browser_auth_done = True
            if getattr(self, "_browser_mode", "") == "oauth_popup" and getattr(self, "process", None):
                try:
                    payload = (json.dumps({"redirect_url": url_str}) + "\n").encode("utf-8")
                    self.process.write(payload)
                    self.process.closeWriteChannel()
                except Exception:
                    pass
            if self.browser_window:
                self.browser_window.hide()
            self._update_auth_progress(55.0, "Completing sign-in and fetching Minecraft profile...")
            QApplication.processEvents()

def __getattr__(name: str):
    if name == "ProfilesManagerTab":
        from backend.ui.profiles_tab import ProfilesManagerTab
        return ProfilesManagerTab
    if name == "CustomWebPage":
        from backend.ui.widgets import CustomWebPage
        return CustomWebPage
    if name == "QWebEngineView":
        _, _web_widgets = import_qt_webengine()
        return _web_widgets.QWebEngineView
    if name in ("QWebEngineProfile", "QWebEnginePage"):
        _web_core, _ = import_qt_webengine()
        return getattr(_web_core, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


if __name__ == '__main__':
    if '--internal-ms-auth' in sys.argv[1:]:
        sys.argv = [sys.argv[0]] + [a for a in sys.argv[1:] if a != '--internal-ms-auth']
        try:
            import ms_accounts
        except ImportError:
            from backend import ms_accounts
        sys.exit(ms_accounts.main() or 0)

    if '--internal-update' in sys.argv[1:]:
        rem_args = [a for a in sys.argv[1:] if a != '--internal-update']
        try:
            import launcher_update
        except ImportError:
            from backend import launcher_update
        sys.exit(launcher_update.run_cli(rem_args) or 0)

    import argparse
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--shortcut-launch", "--auto-launch", action="store_true", dest="shortcut_launch")
    parser.add_argument("--profile", type=str, default=None)
    parser.add_argument("--version", type=str, default=None)
    parser.add_argument("--quick-play-type", type=str, default=None)
    parser.add_argument("--quick-play-id", type=str, default=None)
    parser.add_argument("--quick-play-display", type=str, default=None)
    cli_args, _ = parser.parse_known_args()

    # If launched from a shortcut specifying a profile, set it active before initializing GUI
    if getattr(cli_args, "profile", None):
        try:
            cfg = load_launcher_config()
            if cli_args.profile in cfg.get("profiles", {}):
                cfg["active_profile"] = cli_args.profile
                save_launcher_config(cfg)
        except Exception:
            pass

    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("cloudyhair6.fastmcl")
        except Exception:
            pass

    os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
    app = QApplication(sys.argv)
    app.setApplicationName("FastMCL")
    app.setApplicationDisplayName("FastMCL")
    app.setOrganizationName("cloudyhair6")
    try:
        import launcher_update as _lu_meta
        app.setApplicationVersion(getattr(_lu_meta, "DEFAULT_LAUNCHER_VERSION", "v3.1"))
    except Exception:
        pass
    apply_launcher_theme()
    try:
        app.setWindowIcon(get_fastmcl_icon())
    except Exception:
        pass
    
    window = LauncherGUI(startup_args=cli_args)
    window.show()
    window.maybe_show_first_time_setup()
    sys.exit(app.exec())
