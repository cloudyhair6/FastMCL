#!/usr/bin/env python3
"""
Launcher configuration manager for FastMCL.

Manages `launcher_config.json` in the root directory cleanly (separate from
`updater_config.json` and `compiler_config.json`), including atomic writes,
mtime-cached reads, install queue state, dynamic 'Latest ...' configuration
tracking, and first-time setup flags.

Can also be executed directly as a CLI tool:
  python backend/config.py --show
  python backend/config.py --paths
  python backend/config.py --migrate
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any, Optional

_pkg_dir = Path(__file__).resolve().parent
_root_dir = _pkg_dir.parent if _pkg_dir.name == "backend" else _pkg_dir
for _p in (str(_pkg_dir), str(_root_dir)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def get_root_dir() -> Path:
    """Resolve persistent app data/executable root directory (source & compiled builds)."""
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
    p = Path(__file__).resolve().parent
    return p.parent if p.name == "backend" else p


def get_resource_dir() -> Path:
    """Resolve read-only bundled resource root (sys._MEIPASS when compiled, else project root)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False) and meipass:
        return Path(meipass)
    return get_root_dir()


_cfg_cache: Optional[dict] = None
_cfg_mtime_sig: Optional[tuple[int, int]] = None
_cfg_path_cached: Optional[Path] = None


class LazyModule:
    """Defer importing heavy modules until first attribute access while staying patch.object-safe."""

    def __init__(self, module_name: str, fallback_pkg: str = "backend"):
        object.__setattr__(self, "_module_name", module_name)
        object.__setattr__(self, "_fallback_pkg", fallback_pkg)
        object.__setattr__(self, "_mod", None)

    def _load(self):
        mod = object.__getattribute__(self, "_mod")
        if mod is not None:
            return mod
        name = object.__getattribute__(self, "_module_name")
        pkg = object.__getattribute__(self, "_fallback_pkg")
        try:
            mod = importlib.import_module(name)
        except ImportError:
            mod = importlib.import_module(f"{pkg}.{name}")
        object.__setattr__(self, "_mod", mod)
        return mod

    def __getattr__(self, item: str):
        return getattr(self._load(), item)

    def __setattr__(self, item: str, value):
        setattr(self._load(), item, value)

    def __delattr__(self, item: str):
        delattr(self._load(), item)

    def __dir__(self):
        return dir(self._load())


class LazyHttpSession:
    """Thread-safe requests.Session proxy that defers importing requests/urllib3 until first use."""

    def __init__(self, pool_size: int = 64, headers: Optional[dict[str, str]] = None):
        object.__setattr__(self, "_pool_size", int(pool_size))
        object.__setattr__(self, "_init_headers", dict(headers or {}))
        object.__setattr__(self, "_lock", threading.Lock())
        object.__setattr__(self, "_session", None)

    def _ensure(self):
        sess = object.__getattribute__(self, "_session")
        if sess is not None:
            return sess
        lock = object.__getattribute__(self, "_lock")
        with lock:
            sess = object.__getattribute__(self, "_session")
            if sess is None:
                import requests
                import requests.adapters

                pool_sz = object.__getattribute__(self, "_pool_size")
                hdrs = object.__getattribute__(self, "_init_headers")
                s = requests.Session()
                adapter = requests.adapters.HTTPAdapter(pool_connections=pool_sz, pool_maxsize=pool_sz)
                s.mount("https://", adapter)
                s.mount("http://", adapter)
                if hdrs:
                    s.headers.update(hdrs)
                object.__setattr__(self, "_session", s)
                sess = s
        return sess

    def __getattr__(self, item: str):
        return getattr(self._ensure(), item)


def _active_utils():
    """Return active `utils` module if imported so test patches on utils.* stay authoritative."""
    return sys.modules.get("utils") or sys.modules.get("backend.utils")


def runtime_utils():
    """Return `utils`, importing it lazily if not yet loaded."""
    u = _active_utils()
    if u is not None:
        return u
    import importlib
    return importlib.import_module("utils")


def runtime_root_dir() -> Path:
    """Resolve persistent root dir honoring any test override on utils.ROOT_DIR."""
    u = _active_utils()
    if u is not None and hasattr(u, "ROOT_DIR"):
        return Path(u.ROOT_DIR)
    return get_root_dir()


def runtime_download_dir() -> Path:
    """Resolve download dir honoring any override on utils.DOWNLOAD_DIR or set_download_dir."""
    u = _active_utils()
    if u is not None:
        if hasattr(u, "get_download_dir"):
            return Path(u.get_download_dir())
        if hasattr(u, "DOWNLOAD_DIR"):
            return Path(u.DOWNLOAD_DIR)
    return runtime_root_dir() / "minecraft_downloads"


def runtime_get_dir(name: str, profile_name: Optional[str] = None) -> Path:
    """Resolve a profile/engine directory via active utils.get_dir."""
    return Path(runtime_utils().get_dir(name, profile_name=profile_name))


def runtime_load_config() -> dict:
    """Load launcher config honoring utils.load_launcher_config patches when active."""
    return _load_cfg()


def runtime_save_config(cfg: dict) -> None:
    """Save launcher config honoring utils.save_launcher_config patches when active."""
    _save_cfg(cfg)


def write_json_atomic(path: Path, data: dict, indent: int = 4) -> None:
    """Write JSON atomically via temp file + os.replace."""
    _write_json_atomic(path, data, indent=indent)


def ensure_utf8_stdio() -> None:
    """Ensure UTF-8 stdout/stderr on Windows without failing in restricted handles."""
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                try:
                    stream.reconfigure(encoding="utf-8", errors="replace")
                except Exception:
                    pass


def register_module_alias(mod_name: str, base_name: str) -> None:
    """Keep `<base_name>` and `backend.<base_name>` pointing to one module object."""
    mod = sys.modules.get(mod_name)
    if mod is not None:
        sys.modules.setdefault(base_name, mod)
        sys.modules.setdefault(f"backend.{base_name}", mod)


register_module_alias(__name__, "config")


def get_launcher_config_path(root_dir: Optional[Path] = None) -> Path:
    if root_dir is not None:
        return Path(root_dir) / "launcher_config.json"
    u = _active_utils()
    base = Path(getattr(u, "ROOT_DIR", get_root_dir())) if u is not None else get_root_dir()
    return base / "launcher_config.json"


def _write_json_atomic(path: Path, data: dict, indent: int = 4) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(data, indent=indent) + "\n").encode("utf-8")
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_bytes(payload)
        os.replace(str(tmp), str(path))
    except Exception:
        path.write_bytes(payload)
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass


def _read_json_dict(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def migrate_split_root_configs(root_dir: Optional[Path] = None) -> dict[str, bool]:
    """
    Merge any legacy `updater_config.json` (or flat top-level updater keys) into
    `launcher_config.json["updater"]` and keep `compiler` settings in `compiler_config.json`.
    Returns a summary dict showing which files were updated/migrated.
    """
    base = Path(root_dir) if root_dir is not None else get_launcher_config_path().parent
    l_path = base / "launcher_config.json"
    u_path = base / "updater_config.json"
    c_path = base / "compiler_config.json"
    res = {"updater_migrated": False, "compiler_migrated": False, "launcher_cleaned": False}

    raw = _read_json_dict(l_path)
    legacy_u = _read_json_dict(u_path) if u_path.is_file() else {}
    if not raw and not legacy_u and not u_path.exists():
        return res

    changed = False
    existing_upd = dict(raw.get("updater")) if isinstance(raw.get("updater"), dict) else {}

    # 1. Fold any flat top-level updater keys into `updater` sub-dict
    flat_upd = {}
    for k in ("current_version", "selected_options", "channel", "build_type", "install_dir"):
        if k in raw:
            flat_upd[k] = raw.pop(k)
            changed = True

    # 2. Merge legacy updater_config.json into launcher_config.json["updater"] and remove updater_config.json
    if legacy_u or flat_upd:
        merged_upd = {**flat_upd, **legacy_u, **existing_upd}
        if merged_upd != existing_upd or "updater" not in raw:
            raw["updater"] = merged_upd
            changed = True
            res["updater_migrated"] = True
    if u_path.exists():
        try:
            u_path.unlink()
            res["updater_migrated"] = True
        except OSError:
            pass

    # 3. Migrate compiler block -> compiler_config.json
    if "compiler" in raw:
        comp_block = raw.pop("compiler", None)
        changed = True
        if isinstance(comp_block, dict) and comp_block and not c_path.exists():
            _write_json_atomic(c_path, {"compiler": comp_block})
            res["compiler_migrated"] = True

    if changed:
        _write_json_atomic(l_path, raw)
        res["launcher_cleaned"] = True
        invalidate_cache()
    return res


def invalidate_cache() -> None:
    global _cfg_cache, _cfg_mtime_sig, _cfg_path_cached
    _cfg_cache = None
    _cfg_mtime_sig = None
    _cfg_path_cached = None


def load_launcher_config(root_dir: Optional[Path] = None) -> dict[str, Any]:
    """Load `launcher_config.json` (including its `updater` section), auto-merging legacy `updater_config.json`."""
    global _cfg_cache, _cfg_mtime_sig, _cfg_path_cached
    config_path = get_launcher_config_path(root_dir)
    legacy_u_path = config_path.parent / "updater_config.json"
    if legacy_u_path.exists():
        migrate_split_root_configs(config_path.parent)
    try:
        st = config_path.stat()
    except OSError:
        return {}
    sig = (st.st_mtime_ns, st.st_size)
    if _cfg_cache is not None and _cfg_path_cached == config_path and sig == _cfg_mtime_sig:
        return dict(_cfg_cache)
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            if "compiler" in data or any(
                k in data for k in ("current_version", "selected_options", "install_dir")
            ):
                migrate_split_root_configs(config_path.parent)
                data = json.loads(config_path.read_text(encoding="utf-8"))
                st = config_path.stat()
                sig = (st.st_mtime_ns, st.st_size)
            _cfg_cache = data
            _cfg_mtime_sig = sig
            _cfg_path_cached = config_path
            return dict(_cfg_cache)
    except Exception:
        pass
    return {}


def save_launcher_config(config: dict, root_dir: Optional[Path] = None) -> None:
    """Persist `launcher_config.json` atomically while preserving any existing `updater` block."""
    global _cfg_cache, _cfg_mtime_sig, _cfg_path_cached
    config_path = get_launcher_config_path(root_dir)
    clean = dict(config or {})
    clean.pop("compiler", None)
    if "updater" not in clean:
        prev_upd = None
        if _cfg_cache is not None and _cfg_path_cached == config_path and isinstance(_cfg_cache.get("updater"), dict):
            prev_upd = dict(_cfg_cache["updater"])
        elif config_path.is_file():
            disk_raw = _read_json_dict(config_path)
            if isinstance(disk_raw.get("updater"), dict):
                prev_upd = dict(disk_raw["updater"])
        if prev_upd:
            clean["updater"] = prev_upd
    _write_json_atomic(config_path, clean)
    try:
        st = config_path.stat()
        _cfg_cache = dict(clean)
        _cfg_mtime_sig = (st.st_mtime_ns, st.st_size)
        _cfg_path_cached = config_path
    except Exception:
        invalidate_cache()


def _load_cfg() -> dict:
    u = _active_utils()
    if u is not None and hasattr(u, "load_launcher_config"):
        return u.load_launcher_config()
    return load_launcher_config()


def _save_cfg(cfg: dict) -> None:
    u = _active_utils()
    if u is not None and hasattr(u, "save_launcher_config"):
        u.save_launcher_config(cfg)
    else:
        save_launcher_config(cfg)


def make_install_queue_id(profile: str, loader_id: str, mc_version: str, build_ver: str = "") -> str:
    return f"{profile or 'Default'}|{(loader_id or 'none').lower()}|{mc_version}|{build_ver or ''}"


def get_pending_install_queue() -> list[dict]:
    """Return persisted list of queued install targets for the Play tab & Versions tab."""
    cfg = _load_cfg()
    q = cfg.get("pending_install_queue")
    return [dict(item) for item in q if isinstance(item, dict)] if isinstance(q, list) else []


def save_pending_install_queue(items: list[dict]) -> None:
    cfg = _load_cfg()
    cfg["pending_install_queue"] = [dict(item) for item in (items or []) if isinstance(item, dict)]
    _save_cfg(cfg)


def add_pending_install_items(new_items: list[dict]) -> list[dict]:
    """Add new install targets to the persisted queue (deduplicated by target id)."""
    existing = get_pending_install_queue()
    seen = {
        str(
            x.get("id")
            or make_install_queue_id(
                x.get("profile", "Default"),
                x.get("loader_id", "none"),
                x.get("mc_version", ""),
                str((x.get("build_entry") or {}).get("version") or ""),
            )
        )
        for x in existing
    }
    added = []
    for raw in (new_items or []):
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        bver = str((item.get("build_entry") or {}).get("version") or item.get("build_version") or "")
        qid = str(
            item.get("id")
            or make_install_queue_id(
                item.get("profile", "Default"),
                item.get("loader_id", "none"),
                item.get("mc_version", ""),
                bver,
            )
        )
        item["id"] = qid
        if qid not in seen:
            seen.add(qid)
            existing.append(item)
            added.append(item)
    save_pending_install_queue(existing)
    return added


def remove_pending_install_items(item_ids: set[str]) -> list[dict]:
    """Remove install targets matching item_ids from the persisted queue."""
    existing = get_pending_install_queue()
    kept = [x for x in existing if str(x.get("id") or "") not in item_ids]
    save_pending_install_queue(kept)
    return kept


def make_latest_config_id(loader_id: str, mc_spec: str, build_spec: str = "") -> str:
    """
    Build a canonical dynamic target ID ('latest-release', 'latest-snapshot', or
    'latest-loader:<loader>:<mc_spec>:<build_channel>') if any axis uses a dynamic Latest selector.
    Returns '' if the selection is completely concrete.
    """
    lid = str(loader_id or "none").strip().lower()
    mc = str(mc_spec or "").strip()
    b = str(build_spec or "").strip()

    if lid != "none" and mc.startswith("latest-loader:"):
        parts = mc.split(":", 3)
        lid = parts[1].strip().lower() if len(parts) > 1 and parts[1].strip() else lid
        mc = parts[2].strip() if len(parts) > 2 else ""
        if not b and len(parts) > 3:
            b = parts[3].strip()

    mc_is_dyn = mc in ("latest", "latest-release", "latest-snapshot") or mc.startswith("latest-loader:")
    if lid == "none":
        if mc in ("latest", "latest-release"):
            return "latest-release"
        if mc == "latest-snapshot":
            return "latest-snapshot"
        return mc if mc.startswith("latest-loader:") else ""

    b_map = {
        "__latest_recommended__": "recommended",
        "__latest_beta__": "beta",
        "__latest__": "latest",
        "recommended": "recommended",
        "beta": "beta",
        "latest": "latest",
    }
    b_norm = b_map.get(b, b)
    b_is_dyn = b in b_map
    if not mc_is_dyn and not b_is_dyn:
        return ""

    mc_tok = "latest-release" if mc == "latest" else mc
    if b_norm:
        return f"latest-loader:{lid}:{mc_tok}:{b_norm}"
    return f"latest-loader:{lid}:{mc_tok}" if mc_tok else f"latest-loader:{lid}"


def format_latest_config_label(
    entry: dict,
    loader_names: Optional[dict] = None,
    available_versions: Optional[list] = None,
    is_offline: bool = False,
) -> str:
    """Format a downloaded dynamic configuration entry consistently for Play tab and Create Shortcut."""
    lid = str(entry.get("loader_id") or "none").strip().lower()
    mc_spec = str(entry.get("mc_spec") or "").strip()
    b_spec = str(entry.get("build_spec") or "").strip()
    resolved_ver = str(entry.get("resolved_version") or "").strip()

    if lid == "none":
        is_snap = mc_spec == "latest-snapshot"
        chan = "Snapshot" if is_snap else "Release"
        online_mc = None
        for v_id, v_type, _d in (available_versions or []):
            if (is_snap and v_type in ("snapshot", "release")) or (not is_snap and v_type == "release"):
                online_mc = str(v_id)
                break
        if online_mc and resolved_ver and online_mc != resolved_ver:
            base = f"Latest Minecraft ({chan}: {resolved_ver} downloaded — {online_mc} latest)"
        elif resolved_ver:
            base = f"Latest Minecraft ({chan}: {resolved_ver})"
        else:
            base = f"Latest Minecraft ({chan})"
    else:
        ldr_disp = (loader_names or {}).get(lid) or lid.replace("_", " ").title()
        if mc_spec in ("latest", "latest-release"):
            mc_disp = "Latest Release"
        elif mc_spec == "latest-snapshot":
            mc_disp = "Latest Snapshot"
        elif mc_spec:
            mc_disp = f"MC {mc_spec}"
        else:
            mc_disp = "Latest Compatible MC"

        b_labels = {
            "__latest_recommended__": "Latest Recommended",
            "recommended": "Latest Recommended",
            "__latest_beta__": "Latest Beta",
            "beta": "Latest Beta",
            "__latest__": "Latest Build",
            "latest": "Latest Build",
        }
        b_disp = b_labels.get(b_spec, b_spec)
        head = f"{ldr_disp} — {b_disp}" if b_disp else ldr_disp
        tail = f"{mc_disp}: {resolved_ver}" if resolved_ver else mc_disp
        base = f"{head} ({tail})"

    if is_offline:
        base += " (Offline)"
    return base + " [Downloaded]"


def format_latest_config_short_tag(entry: dict) -> str:
    """Short badge tag describing a dynamic config for Profiles -> Downloaded Versions list."""
    lid = str(entry.get("loader_id") or "none").strip().lower()
    mc_spec = str(entry.get("mc_spec") or "").strip()
    b_spec = str(entry.get("build_spec") or "").strip()
    parts = []
    if lid == "none":
        parts.append("Latest Snapshot" if mc_spec == "latest-snapshot" else "Latest Release")
    else:
        b_map = {
            "__latest_recommended__": "Latest Recommended",
            "recommended": "Latest Recommended",
            "__latest_beta__": "Latest Beta",
            "beta": "Latest Beta",
            "__latest__": "Latest Build",
            "latest": "Latest Build",
        }
        if b_spec in b_map:
            parts.append(b_map[b_spec])
        if mc_spec in ("latest", "latest-release"):
            parts.append("Latest Release")
        elif mc_spec == "latest-snapshot":
            parts.append("Latest Snapshot")
    return " / ".join(parts) or "Latest"


def get_downloaded_latest_configs(profile_name: str = None, downloaded_versions: set = None) -> list[dict]:
    """Return downloaded dynamic/latest configurations for profile_name whose resolved version exists on disk."""
    cfg = _load_cfg()
    prof = profile_name or cfg.get("active_profile", "Default")
    prof_entry = (cfg.get("profiles") or {}).get(prof)
    if not isinstance(prof_entry, dict):
        return []
    raw_list = prof_entry.get("downloaded_latest_configs")
    if not isinstance(raw_list, list):
        return []
    if downloaded_versions is not None:
        dl_set = set(downloaded_versions)
    else:
        u = _active_utils()
        if u is not None and hasattr(u, "get_downloaded_versions"):
            dl_set = set(u.get_downloaded_versions(profile_name=prof))
        else:
            dl_set = set(cfg.get("downloaded_versions") or [])
    valid: list[dict] = []
    seen_ids: set[str] = set()
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        tid = str(item.get("target_id") or "").strip()
        rver = str(item.get("resolved_version") or "").strip()
        if tid and rver in dl_set and tid not in seen_ids:
            seen_ids.add(tid)
            valid.append(dict(item))
    return valid


def _ensure_profile_entry(cfg: dict, prof: str) -> dict:
    profiles = cfg.setdefault("profiles", {})
    if prof not in profiles or not isinstance(profiles.get(prof), dict):
        u = _active_utils()
        if u is not None and hasattr(u, "build_profile_dirs"):
            profiles[prof] = u.build_profile_dirs(prof)
        else:
            import profiles as _profs
            profiles[prof] = _profs.build_profile_dirs(prof)
    return profiles[prof]


def record_downloaded_latest_config(
    profile_name: Optional[str],
    loader_id: str,
    mc_spec: str,
    build_spec: str,
    resolved_mc: str,
    resolved_version: str,
) -> Optional[str]:
    """Persist a dynamic 'Latest ...' / loader channel configuration that the user downloaded."""
    target_id = make_latest_config_id(loader_id, mc_spec, build_spec)
    rver = str(resolved_version or "").strip()
    if not target_id or not rver:
        return None

    cfg = _load_cfg()
    prof = profile_name or cfg.get("active_profile", "Default")
    p_entry = _ensure_profile_entry(cfg, prof)
    existing = p_entry.get("downloaded_latest_configs")
    if not isinstance(existing, list):
        existing = []

    b_norm = {
        "__latest_recommended__": "recommended",
        "__latest_beta__": "beta",
        "__latest__": "latest",
    }.get(str(build_spec or "").strip(), str(build_spec or "").strip())

    entry = {
        "target_id": target_id,
        "loader_id": str(loader_id or "none").strip().lower(),
        "mc_spec": str(mc_spec or "").strip(),
        "build_spec": b_norm,
        "resolved_mc": str(resolved_mc or "").strip(),
        "resolved_version": rver,
    }
    replaced_versions = []
    updated = []
    for x in existing:
        if not isinstance(x, dict):
            continue
        if str(x.get("target_id") or "").strip() == target_id:
            prev_rver = str(x.get("resolved_version") or "").strip()
            if prev_rver and prev_rver != rver and prev_rver not in replaced_versions:
                replaced_versions.append(prev_rver)
            continue
        updated.append(dict(x))
    updated.insert(0, entry)
    p_entry["downloaded_latest_configs"] = updated

    exp_list = p_entry.get("explicit_versions")
    if isinstance(exp_list, list) and rver in exp_list:
        p_entry["explicit_versions"] = [x for x in exp_list if str(x).strip() != rver]

    dep_list = list(p_entry.get("dependency_versions") or [])
    dep_list = [str(x).strip() for x in dep_list if str(x).strip() and str(x).strip() != rver]

    remaining_dyn = {str(c.get("resolved_version") or "").strip() for c in updated}
    remaining_exp = {str(v).strip() for v in (p_entry.get("explicit_versions") or []) if str(v).strip()}
    for old_ver in replaced_versions:
        if old_ver not in remaining_dyn and old_ver not in remaining_exp and old_ver not in dep_list:
            dep_list.append(old_ver)

    if "dependency_versions" in p_entry or dep_list:
        p_entry["dependency_versions"] = dep_list
    _save_cfg(cfg)
    return target_id


def get_explicit_downloaded_versions(profile_name: str = None) -> set[str]:
    """Return concrete version IDs explicitly requested by the user for `profile_name`."""
    cfg = _load_cfg()
    prof = profile_name or cfg.get("active_profile", "Default")
    prof_entry = (cfg.get("profiles") or {}).get(prof)
    if not isinstance(prof_entry, dict):
        return set()
    raw = prof_entry.get("explicit_versions")
    if not isinstance(raw, list):
        return set()
    return {str(v).strip() for v in raw if str(v).strip()}


def get_hidden_dependency_versions(profile_name: str = None, downloaded_versions: set = None) -> set[str]:
    """
    Return dependency-only base MC version IDs that were auto-downloaded solely to support a mod loader
    and should NOT appear as separate user-installed Vanilla versions in the UI.
    """
    cfg = _load_cfg()
    prof = profile_name or cfg.get("active_profile", "Default")
    prof_entry = (cfg.get("profiles") or {}).get(prof)
    if not isinstance(prof_entry, dict):
        return set()
    dep_raw = prof_entry.get("dependency_versions")
    if not isinstance(dep_raw, list) or not dep_raw:
        return set()

    dep_set = {str(v).strip() for v in dep_raw if str(v).strip()}
    explicit_set = get_explicit_downloaded_versions(profile_name=prof)
    if downloaded_versions is not None:
        dl_set = set(downloaded_versions)
    else:
        u = _active_utils()
        if u is not None and hasattr(u, "get_downloaded_versions"):
            dl_set = set(u.get_downloaded_versions(profile_name=prof))
        else:
            dl_set = set(cfg.get("downloaded_versions") or [])
    vanilla_dyn = {
        str(c.get("resolved_version") or "").strip()
        for c in get_downloaded_latest_configs(profile_name=prof, downloaded_versions=dl_set)
        if str(c.get("loader_id") or "none").lower() == "none"
    }
    return {v for v in dep_set if v in dl_set and v not in explicit_set and v not in vanilla_dyn}


def record_downloaded_explicit_version(profile_name: Optional[str], version_id: str) -> None:
    """Mark `version_id` as an explicitly user-installed concrete version for `profile_name`."""
    vid = str(version_id or "").strip()
    if not vid:
        return
    cfg = _load_cfg()
    prof = profile_name or cfg.get("active_profile", "Default")
    p_entry = _ensure_profile_entry(cfg, prof)

    exp = [str(v).strip() for v in (p_entry.get("explicit_versions") or []) if str(v).strip()]
    if vid not in exp:
        exp.append(vid)
    p_entry["explicit_versions"] = exp

    deps = [str(v).strip() for v in (p_entry.get("dependency_versions") or []) if str(v).strip() and str(v).strip() != vid]
    if "dependency_versions" in p_entry or deps:
        p_entry["dependency_versions"] = deps
    _save_cfg(cfg)


def record_downloaded_dependency_version(
    profile_name: Optional[str],
    base_mc_version: str,
    preserve_if_existing: bool = False,
) -> None:
    """
    Record `base_mc_version` as an internal dependency of a mod loader unless the user already
    explicitly installed it as Vanilla (in which case it remains visible).
    """
    vid = str(base_mc_version or "").strip()
    if not vid:
        return
    cfg = _load_cfg()
    prof = profile_name or cfg.get("active_profile", "Default")
    p_entry = _ensure_profile_entry(cfg, prof)

    exp = [str(v).strip() for v in (p_entry.get("explicit_versions") or []) if str(v).strip()]
    if vid in exp:
        return
    vanilla_dyn = {
        str(c.get("resolved_version") or "").strip()
        for c in (p_entry.get("downloaded_latest_configs") or [])
        if isinstance(c, dict) and str(c.get("loader_id") or "none").lower() == "none"
    }
    if vid in vanilla_dyn:
        return

    deps = [str(v).strip() for v in (p_entry.get("dependency_versions") or []) if str(v).strip()]
    if preserve_if_existing and vid not in deps:
        exp.append(vid)
        p_entry["explicit_versions"] = exp
        _save_cfg(cfg)
        return

    if vid not in deps:
        deps.append(vid)
        p_entry["dependency_versions"] = deps
        _save_cfg(cfg)


def needs_first_time_setup() -> bool:
    """Return True when the launcher has not completed initial onboarding / setup yet."""
    cfg = _load_cfg()
    if "first_time_setup_done" in cfg:
        return not bool(cfg.get("first_time_setup_done"))
    if cfg.get("profiles"):
        return False
    u = _active_utils()
    if u is not None and hasattr(u, "has_any_downloads"):
        return not u.has_any_downloads()
    return True


def mark_first_time_setup_done(done: bool = True) -> None:
    """Persist whether initial setup / import onboarding has been completed."""
    cfg = _load_cfg()
    cfg["first_time_setup_done"] = bool(done)
    _save_cfg(cfg)


def _import_qt_image_helpers():
    """Return ``(Qt, QBuffer, QByteArray, QIODevice, QImage, QPainter)`` using PyQt6 or PyQt5."""
    pref = (os.environ.get("FASTMCL_QT_API") or "").strip()
    order = ("PyQt5", "PyQt6") if pref == "5" else (("PyQt6",) if pref == "6" else ("PyQt6", "PyQt5"))
    last_exc = None
    for pkg in order:
        try:
            if pkg == "PyQt6":
                from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt
                from PyQt6.QtGui import QImage, QPainter
            else:
                from PyQt5.QtCore import QBuffer, QByteArray, QIODevice, Qt
                from PyQt5.QtGui import QImage, QPainter
            return Qt, QBuffer, QByteArray, QIODevice, QImage, QPainter
        except ImportError as exc:
            last_exc = exc
    raise ImportError(f"No Qt image backend available: {last_exc}")


def _pad_qimage_square(img, Qt):
    """Return an RGBA8888 square copy of `img` without distorting non-square artwork."""
    _, _, _, _, QImage, QPainter = _import_qt_image_helpers()

    rgba = img.convertToFormat(QImage.Format.Format_RGBA8888)
    w0, h0 = rgba.width(), rgba.height()
    if w0 <= 0 or h0 <= 0:
        return None
    if w0 == h0:
        return rgba
    side = max(w0, h0)
    canvas = QImage(side, side, QImage.Format.Format_RGBA8888)
    canvas.fill(0)
    painter = QPainter(canvas)
    painter.drawImage((side - w0) // 2, (side - h0) // 2, rgba)
    painter.end()
    return canvas


def encode_qimage_to_ico_bytes(img, sizes: tuple[int, ...] = (256, 128, 64, 48, 32, 24, 16)) -> Optional[bytes]:
    """Encode a QImage into multi-size PNG-in-ICO bytes using nearest-neighbor for pixel art."""
    import struct

    try:
        Qt, QBuffer, QByteArray, QIODevice, _, _ = _import_qt_image_helpers()

        if img is None or img.isNull():
            return None
        square = _pad_qimage_square(img, Qt)
        if square is None:
            return None
        side = square.width()
        frames: list[tuple[int, bytes]] = []
        for sz in sizes:
            mode = (
                Qt.TransformationMode.FastTransformation
                if (sz >= side or side <= 64)
                else Qt.TransformationMode.SmoothTransformation
            )
            scaled = square.scaled(sz, sz, Qt.AspectRatioMode.IgnoreAspectRatio, mode)
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            if not scaled.save(buf, "PNG"):
                continue
            blob = bytes(ba)
            if blob:
                frames.append((sz, blob))
        if not frames:
            return None
        header = struct.pack("<HHH", 0, 1, len(frames))
        entries = bytearray()
        body = bytearray()
        offset = 6 + 16 * len(frames)
        for sz, blob in frames:
            dim = 0 if sz >= 256 else sz
            entries.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset))
            body.extend(blob)
            offset += len(blob)
        return bytes(header + entries + body)
    except Exception:
        return None


def write_crisp_ico_from_path(
    src_path: Path,
    dest_ico: Path,
    sizes: tuple[int, ...] = (256, 128, 64, 48, 32, 24, 16),
) -> Optional[Path]:
    """Convert an image file into a crisp multi-size Windows .ico without requiring Pillow."""
    try:
        _, _, _, _, QImage, _ = _import_qt_image_helpers()

        img = QImage(str(src_path))
        ico_bytes = encode_qimage_to_ico_bytes(img, sizes=sizes)
        if ico_bytes:
            dest_ico.parent.mkdir(parents=True, exist_ok=True)
            dest_ico.write_bytes(ico_bytes)
            if dest_ico.exists() and dest_ico.stat().st_size > 0:
                return dest_ico
    except Exception:
        pass
    try:
        from PIL import Image

        src = Image.open(src_path).convert("RGBA")
        w0, h0 = src.size
        frames = [
            src.resize(
                (sz, sz),
                Image.Resampling.NEAREST if (sz >= min(w0, h0) or max(w0, h0) <= 64) else Image.Resampling.BICUBIC,
            )
            for sz in sizes
        ]
        dest_ico.parent.mkdir(parents=True, exist_ok=True)
        frames[0].save(str(dest_ico), format="ICO", append_images=frames[1:])
        if dest_ico.exists() and dest_ico.stat().st_size > 0:
            return dest_ico
    except Exception:
        pass
    return None


def write_crisp_icns_from_path(src_path: Path, dest_icns: Path) -> Optional[Path]:
    """Convert an image file into an Apple .icns (PNG chunks ic07/ic08) without requiring Pillow."""
    import struct

    try:
        Qt, QBuffer, QByteArray, QIODevice, QImage, _ = _import_qt_image_helpers()

        img = QImage(str(src_path))
        if not img.isNull():
            square = _pad_qimage_square(img, Qt)
            if square is not None:
                side = square.width()
                chunks = bytearray()
                for chunk_type, sz in ((b"ic07", 128), (b"ic08", 256)):
                    mode = (
                        Qt.TransformationMode.FastTransformation
                        if (sz >= side or side <= 64)
                        else Qt.TransformationMode.SmoothTransformation
                    )
                    scaled = square.scaled(sz, sz, Qt.AspectRatioMode.IgnoreAspectRatio, mode)
                    ba = QByteArray()
                    buf = QBuffer(ba)
                    buf.open(QIODevice.OpenModeFlag.WriteOnly)
                    if scaled.save(buf, "PNG"):
                        png_bytes = bytes(ba)
                        chunks.extend(chunk_type + struct.pack(">I", 8 + len(png_bytes)) + png_bytes)
                if chunks:
                    dest_icns.parent.mkdir(parents=True, exist_ok=True)
                    dest_icns.write_bytes(b"icns" + struct.pack(">I", 8 + len(chunks)) + bytes(chunks))
                    if dest_icns.exists() and dest_icns.stat().st_size > 0:
                        return dest_icns
    except Exception:
        pass
    try:
        from PIL import Image

        im = Image.open(src_path).convert("RGBA")
        w0, h0 = im.size
        if max(w0, h0) <= 64:
            im = im.resize((256, 256), Image.Resampling.NEAREST)
        dest_icns.parent.mkdir(parents=True, exist_ok=True)
        im.save(dest_icns, format="ICNS")
        if dest_icns.exists() and dest_icns.stat().st_size > 0:
            return dest_icns
    except Exception:
        pass
    return None


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="FastMCL configuration inspector & migration utility",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python backend/config.py --paths
  python backend/config.py --show
  python backend/config.py --migrate
""",
    )
    parser.add_argument("--paths", action="store_true", help="Print all config and cache file locations")
    parser.add_argument("--show", action="store_true", help="Display current launcher, updater, and compiler configs")
    parser.add_argument("--migrate", action="store_true", help="Split any legacy updater/compiler blocks out of launcher_config.json")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")

    if len(sys.argv) == 1:
        parser.print_help()
        return 0

    args = parser.parse_args()
    root = get_root_dir()

    if args.migrate:
        mig = migrate_split_root_configs(root)
        if args.json:
            print(json.dumps(mig, indent=2))
        else:
            print(f"[Migrate] {mig}")

    if args.paths:
        paths = {
            "root_dir": str(root),
            "launcher_config": str(root / "launcher_config.json"),
            "compiler_config": str(root / "compiler_config.json"),
            "download_options": str(root / "download_options.json"),
            "cache_dir": str(root / ".cache"),
        }
        if args.json:
            print(json.dumps(paths, indent=2))
        else:
            for k, v in paths.items():
                print(f"  {k:18}: {v}")

    if args.show:
        l_cfg = load_launcher_config(root)
        payload = {
            "launcher_config": l_cfg,
            "updater_config": l_cfg.get("updater", {}),
            "compiler_config": _read_json_dict(root / "compiler_config.json"),
        }
        print(json.dumps(payload, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
