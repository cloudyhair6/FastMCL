"""Runtime path & test-patch compatibility bridge between `backend.ui.*`, `launcher`, and `backend.utils`."""
from __future__ import annotations

import os
import sys
from pathlib import Path

_ui_dir = Path(__file__).resolve().parent
_backend_default = _ui_dir.parent
_root_default = _backend_default.parent
for _p in (str(_root_default), str(_backend_default)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import utils as _utils  # noqa: E402

_INITIAL_UTILS_ROOT = Path(_utils.ROOT_DIR)
_INITIAL_UTILS_DL = Path(_utils.DOWNLOAD_DIR)


def _resolve_launcher_root_dir() -> Path:
    """Resolve persistent root dir for .cache/data overrides next to EXE or source root."""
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
    return _root_default


_root_dir = _resolve_launcher_root_dir()
_resource_dir = Path(sys._MEIPASS) if (getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")) else _root_dir
_cache_dir = _root_dir / ".cache"
_pycache_dir = _cache_dir / "pycache"
_backend_dir = _root_dir / "backend"
_res_backend_dir = _resource_dir / "backend"


def active_launcher():
    """Return active `launcher` module (or `__main__` when executed as `launcher.py`)."""
    lm = sys.modules.get("launcher")
    if lm is not None:
        return lm
    mm = sys.modules.get("__main__")
    if mm is not None and Path(str(getattr(mm, "__file__", "") or "")).name == "launcher.py":
        return mm
    return None


def active_utils():
    return sys.modules.get("utils") or sys.modules.get("backend.utils") or _utils


def get_runtime_root_dir() -> Path:
    """Resolve ROOT_DIR honoring monkeypatches on either `launcher.ROOT_DIR` or `utils.ROOT_DIR`."""
    lm = active_launcher()
    um = active_utils()
    if lm is not None and hasattr(lm, "ROOT_DIR"):
        l_root = Path(lm.ROOT_DIR)
        if l_root != _INITIAL_UTILS_ROOT:
            return l_root
    if um is not None and hasattr(um, "ROOT_DIR"):
        u_root = Path(um.ROOT_DIR)
        if u_root != _INITIAL_UTILS_ROOT:
            return u_root
    return Path(_utils.ROOT_DIR)


def get_runtime_download_dir() -> Path:
    """Resolve DOWNLOAD_DIR honoring monkeypatches on `launcher` or `utils`."""
    lm = active_launcher()
    um = active_utils()
    if lm is not None and hasattr(lm, "DOWNLOAD_DIR"):
        l_dl = Path(lm.DOWNLOAD_DIR)
        if l_dl != _INITIAL_UTILS_DL:
            return l_dl
    if um is not None and hasattr(um, "DOWNLOAD_DIR"):
        u_dl = Path(um.DOWNLOAD_DIR)
        if u_dl != _INITIAL_UTILS_DL:
            return u_dl
    return Path(_utils.DOWNLOAD_DIR)


def get_python_cli_executable() -> str:
    """Return a clean console Python executable for running backend scripts without spawning windows."""
    if sys.platform == "win32":
        exe_dir = Path(sys.executable).parent
        if Path(sys.executable).name.lower() == "pythonw.exe":
            py_cli = exe_dir / "python.exe"
            if py_cli.exists():
                return str(py_cli)
    return sys.executable


def get_python_gui_executable() -> str:
    """Return windowless Python executable on Windows (pythonw.exe) for silent GUI shortcuts."""
    if sys.platform == "win32":
        exe_dir = Path(sys.executable).parent
        pyw = exe_dir / "pythonw.exe"
        if pyw.exists():
            return str(pyw)
    return sys.executable


def get_script_path(script_name: str) -> str:
    """Resolve a backend script path from disk overrides (`backend/`) or bundled resources."""
    for base in (_backend_dir, _res_backend_dir, _root_dir, _resource_dir):
        candidate = base / script_name
        if candidate.exists():
            return str(candidate)
    return str(_backend_dir / script_name)


def get_image_path(rel_path: str) -> str:
    """Resolve an image path from disk overrides or bundled resources ('images' or 'files')."""
    for base in (_root_dir, _resource_dir):
        for folder in ("images", "files"):
            candidate = base / folder / rel_path
            if candidate.exists():
                return str(candidate)
    return str(_root_dir / "images" / rel_path)


def bridge_call(name: str, fallback_fn, *args, **kwargs):
    """Invoke `name`, preferring monkeypatches on `launcher` or `utils` when present."""
    lm = active_launcher()
    if lm is not None:
        fn = getattr(lm, name, None)
        if fn is not None and fn is not fallback_fn and getattr(fn, "_compat_target", None) is not fallback_fn:
            return fn(*args, **kwargs)
    um = active_utils()
    if um is not None:
        fn = getattr(um, name, None)
        if fn is not None and fn is not fallback_fn and getattr(fn, "_compat_target", None) is not fallback_fn:
            return fn(*args, **kwargs)
    return fallback_fn(*args, **kwargs)


def make_bridge_fn(name: str, fallback_fn):
    def _proxy(*args, **kwargs):
        return bridge_call(name, fallback_fn, *args, **kwargs)

    _proxy.__name__ = name
    _proxy._compat_target = fallback_fn
    return _proxy


# Bridged backend helper callables safe for patch.object(launcher, ...) and patch.object(utils, ...)
add_pending_install_items = make_bridge_fn("add_pending_install_items", _utils.add_pending_install_items)
analyze_import_directory = make_bridge_fn("analyze_import_directory", _utils.analyze_import_directory)
build_profile_dirs = make_bridge_fn("build_profile_dirs", _utils.build_profile_dirs)
calculate_locator_bar_color = make_bridge_fn("calculate_locator_bar_color", _utils.calculate_locator_bar_color)
collect_version_parent_ids = make_bridge_fn("collect_version_parent_ids", _utils.collect_version_parent_ids)
create_macos_shortcut = make_bridge_fn("create_macos_shortcut", _utils.create_macos_shortcut)
create_windows_shortcut = make_bridge_fn("create_windows_shortcut", _utils.create_windows_shortcut)
create_windows_shortcut_detailed = make_bridge_fn("create_windows_shortcut_detailed", _utils.create_windows_shortcut_detailed)
delete_all_downloads = make_bridge_fn("delete_all_downloads", _utils.delete_all_downloads)
delete_source_folder = make_bridge_fn("delete_source_folder", _utils.delete_source_folder)
delete_version_files = make_bridge_fn("delete_version_files", _utils.delete_version_files)
discover_external_installations = make_bridge_fn("discover_external_installations", _utils.discover_external_installations)
duplicate_profile_in_config = make_bridge_fn("duplicate_profile_in_config", _utils.duplicate_profile_in_config)
enforce_single_version_for_profile = make_bridge_fn("enforce_single_version_for_profile", _utils.enforce_single_version_for_profile)
ensure_profile_links = make_bridge_fn("ensure_profile_links", _utils.ensure_profile_links)
fetch_player_textures = make_bridge_fn("fetch_player_textures", _utils.fetch_player_textures)
format_latest_config_label = make_bridge_fn("format_latest_config_label", _utils.format_latest_config_label)
format_latest_config_short_tag = make_bridge_fn("format_latest_config_short_tag", _utils.format_latest_config_short_tag)
get_active_profile_id = make_bridge_fn("get_active_profile_id", _utils.get_active_profile_id)
get_applications_dir = make_bridge_fn("get_applications_dir", _utils.get_applications_dir)
get_auth_cache = make_bridge_fn("get_auth_cache", _utils.get_auth_cache)
get_available_versions = make_bridge_fn("get_available_versions", _utils.get_available_versions)
get_desktop_dir = make_bridge_fn("get_desktop_dir", _utils.get_desktop_dir)
get_dir = make_bridge_fn("get_dir", _utils.get_dir)
get_downloaded_latest_configs = make_bridge_fn("get_downloaded_latest_configs", _utils.get_downloaded_latest_configs)
get_downloaded_versions = make_bridge_fn("get_downloaded_versions", _utils.get_downloaded_versions)
get_explicit_downloaded_versions = make_bridge_fn("get_explicit_downloaded_versions", _utils.get_explicit_downloaded_versions)
get_hidden_dependency_versions = make_bridge_fn("get_hidden_dependency_versions", _utils.get_hidden_dependency_versions)
get_pending_install_queue = make_bridge_fn("get_pending_install_queue", _utils.get_pending_install_queue)
get_profile_launch_settings = make_bridge_fn("get_profile_launch_settings", _utils.get_profile_launch_settings)
get_profile_stats = make_bridge_fn("get_profile_stats", _utils.get_profile_stats)
get_quick_play_options = make_bridge_fn("get_quick_play_options", _utils.get_quick_play_options)
get_start_menu_programs_dir = make_bridge_fn("get_start_menu_programs_dir", _utils.get_start_menu_programs_dir)
has_any_downloads = make_bridge_fn("has_any_downloads", _utils.has_any_downloads)
has_any_source = make_bridge_fn("has_any_source", _utils.has_any_source)
import_mods_to_profile = make_bridge_fn("import_mods_to_profile", _utils.import_mods_to_profile)
import_profile_from_directory = make_bridge_fn("import_profile_from_directory", _utils.import_profile_from_directory)
import_worlds_to_profile = make_bridge_fn("import_worlds_to_profile", _utils.import_worlds_to_profile)
inspect_profile_directory_links = make_bridge_fn("inspect_profile_directory_links", _utils.inspect_profile_directory_links)
load_accounts = make_bridge_fn("load_accounts", _utils.load_accounts)
load_launcher_config = make_bridge_fn("load_launcher_config", _utils.load_launcher_config)
make_install_queue_id = make_bridge_fn("make_install_queue_id", _utils.make_install_queue_id)
mark_first_time_setup_done = make_bridge_fn("mark_first_time_setup_done", _utils.mark_first_time_setup_done)
parse_official_launcher_profiles = make_bridge_fn("parse_official_launcher_profiles", _utils.parse_official_launcher_profiles)
profile_context = make_bridge_fn("profile_context", _utils.profile_context)
record_downloaded_dependency_version = make_bridge_fn("record_downloaded_dependency_version", _utils.record_downloaded_dependency_version)
record_downloaded_explicit_version = make_bridge_fn("record_downloaded_explicit_version", _utils.record_downloaded_explicit_version)
record_downloaded_latest_config = make_bridge_fn("record_downloaded_latest_config", _utils.record_downloaded_latest_config)
remove_pending_install_items = make_bridge_fn("remove_pending_install_items", _utils.remove_pending_install_items)
rename_profile_in_config = make_bridge_fn("rename_profile_in_config", _utils.rename_profile_in_config)
save_accounts = make_bridge_fn("save_accounts", _utils.save_accounts)
save_launcher_config = make_bridge_fn("save_launcher_config", _utils.save_launcher_config)
save_pending_install_queue = make_bridge_fn("save_pending_install_queue", _utils.save_pending_install_queue)

LINKABLE_GAME_SUBFOLDERS = _utils.LINKABLE_GAME_SUBFOLDERS
