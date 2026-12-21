#!/usr/bin/env python3
"""
Profile creation, folder linking (symlinks/junctions/mirror-sync), isolation, and stats management.

Standalone usage:
  python backend/profiles.py
  python backend/profiles.py --list
  python backend/profiles.py --stats Default
  python backend/profiles.py --links Default
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

_pkg_dir = Path(__file__).resolve().parent
_root_dir = _pkg_dir.parent if _pkg_dir.name == "backend" else _pkg_dir
for _p in (str(_pkg_dir), str(_root_dir)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from config import (  # noqa: E402
    _active_utils,
    ensure_utf8_stdio,
    runtime_download_dir,
    runtime_get_dir,
    runtime_load_config,
    runtime_root_dir,
    runtime_save_config,
    runtime_utils,
)

LINKABLE_GAME_SUBFOLDERS = ("saves", "mods", "resourcepacks", "shaderpacks", "screenshots", "source")


def safe_profile_folder_name(name: str) -> str:
    """Return a clean filesystem-safe folder name for a profile."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "").strip()).strip("._-")
    return cleaned or "profile"


def build_profile_dirs(
    profile_name: str,
    base_dir: str = None,
    isolate_versions: bool = False,
    single_version_only: bool = False,
    link_saves_mode: str = "isolated",
    link_saves_profile: str = None,
    custom_saves_dir: str = None,
    **extra,
) -> dict:
    """Construct a complete, normalized profile directory entry for launcher_config.json."""
    slug = safe_profile_folder_name(profile_name)
    if base_dir:
        base_str = str(base_dir).replace("\\", "/")
    elif profile_name == "Default":
        base_str = "minecraft_downloads"
    else:
        base_str = f"minecraft_downloads/profiles/{slug}"

    if single_version_only:
        isolate_versions = True

    shared_root = "minecraft_downloads"
    base_clean = base_str.rstrip("/")
    if isolate_versions:
        ver_str = f"{base_clean}/versions"
    else:
        ver_str = f"{shared_root}/versions"

    if link_saves_mode == "custom" and custom_saves_dir:
        saves_str = str(custom_saves_dir).replace("\\", "/")
    elif link_saves_mode == "profile" and link_saves_profile:
        saves_str = f"{base_clean}/saves"
    else:
        link_saves_mode = "isolated"
        saves_str = f"{base_clean}/saves"

    entry = {
        "base": base_str,
        "assets": f"{shared_root}/assets",
        "libraries": f"{shared_root}/libraries",
        "versions": ver_str,
        "java": f"{shared_root}/java",
        "indexes": f"{shared_root}/indexes",
        # Per-profile folders are separate by default
        "saves": saves_str,
        "mods": f"{base_clean}/mods",
        "resourcepacks": f"{base_clean}/resourcepacks",
        "shaderpacks": f"{base_clean}/shaderpacks",
        "screenshots": f"{base_clean}/screenshots",
        "source": f"{base_clean}/source",
        "isolate_versions": bool(isolate_versions),
        "single_version_only": bool(single_version_only),
        "saves_link_mode": link_saves_mode,
    }
    if link_saves_profile:
        entry["saves_link_profile"] = link_saves_profile
    for k, v in extra.items():
        if v is not None:
            entry[k] = v
    return entry


def _is_reparse_or_symlink(p: Path) -> bool:
    """Return True if path is a POSIX symlink or Windows symlink/NTFS directory junction."""
    try:
        if p.is_symlink():
            return True
    except Exception:
        pass
    if os.name == "nt":
        try:
            st = os.lstat(str(p))
            return bool(getattr(st, "st_file_attributes", 0) & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT
        except Exception:
            pass
    return False


def _remove_link_only(link_path: Path) -> bool:
    """Remove a symlink or Windows junction without deleting target directory contents."""
    try:
        if link_path.is_symlink():
            link_path.unlink()
            return True
        if os.name == "nt" and _is_reparse_or_symlink(link_path):
            os.rmdir(str(link_path))
            return True
    except Exception:
        pass
    return False


def _create_os_dir_link(link_p: Path, target_p: Path) -> tuple[bool, str]:
    """Attempt native symlink (POSIX/macOS/Win DevMode) then Windows NTFS junction (`mklink /J`)."""
    try:
        os.symlink(str(target_p.resolve()), str(link_p), target_is_directory=True)
        return True, f"Linked {link_p.name} -> {target_p}"
    except OSError as sym_err:
        if os.name == "nt":
            try:
                res = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(link_p), str(target_p.resolve())],
                    capture_output=True, text=True, timeout=10,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                )
                if res.returncode == 0 and (link_p.exists() or _is_reparse_or_symlink(link_p)):
                    return True, f"Junctioned {link_p.name} -> {target_p}"
                err = (res.stderr or res.stdout or str(sym_err)).strip()
                return False, err
            except Exception as j_err:
                return False, str(j_err)
        return False, str(sym_err)


def _sync_dir_newer(src: Path, dst: Path) -> None:
    """Copy missing or newer files from `src` into `dst` safely without deleting existing extras."""
    if not src.exists() or not src.is_dir():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.name == ".fastmcl_link_target":
            continue
        out = dst / item.name
        if item.is_dir():
            _sync_dir_newer(item, out)
        elif item.is_file():
            try:
                if not out.exists() or item.stat().st_mtime > out.stat().st_mtime + 0.5:
                    shutil.copy2(str(item), str(out))
            except Exception:
                pass


def link_profile_subfolder(link_path: Path, target_path: Path) -> tuple[bool, str]:
    """
    Create a safe directory link (symlink on POSIX/macOS, symlink or NTFS junction on Windows)
    at `link_path` pointing to `target_path`, or fall back cleanly to bidirectional mirror sync
    if the underlying filesystem disallows symlinks/junctions (e.g. exFAT / sandbox).
    """
    try:
        link_p = Path(link_path)
        target_p = Path(target_path)
        target_p.mkdir(parents=True, exist_ok=True)
        link_p.parent.mkdir(parents=True, exist_ok=True)

        if str(link_p.resolve()) == str(target_p.resolve()) and (link_p.exists() or _is_reparse_or_symlink(link_p)):
            if _is_reparse_or_symlink(link_p):
                return True, f"Already linked to {target_p}"
            return True, f"Same directory ({target_p})"

        probe = link_p.parent / f".fastmcl_link_probe_{os.getpid()}"
        if probe.exists() or _is_reparse_or_symlink(probe):
            _remove_link_only(probe)
        can_link, link_msg = _create_os_dir_link(probe, target_p)
        if _is_reparse_or_symlink(probe) or probe.exists():
            _remove_link_only(probe)
            if probe.exists():
                try:
                    probe.rmdir()
                except Exception:
                    pass

        if can_link:
            if _is_reparse_or_symlink(link_p):
                _remove_link_only(link_p)
            elif link_p.exists():
                if link_p.is_dir():
                    marker = link_p / ".fastmcl_link_target"
                    if marker.exists():
                        marker.unlink(missing_ok=True)
                    for child in list(link_p.iterdir()):
                        dest = target_p / child.name
                        if dest.exists():
                            dest = target_p / f"{child.name}_imported"
                            idx = 2
                            while dest.exists():
                                dest = target_p / f"{child.name}_imported_{idx}"
                                idx += 1
                        shutil.move(str(child), str(dest))
                    link_p.rmdir()
                else:
                    return False, f"Existing file conflicts with folder link: {link_p}"
            ok, msg = _create_os_dir_link(link_p, target_p)
            if ok:
                return True, msg

        link_p.mkdir(parents=True, exist_ok=True)
        marker = link_p / ".fastmcl_link_target"
        _sync_dir_newer(link_p, target_p)
        _sync_dir_newer(target_p, link_p)
        marker.write_text(str(target_p.resolve()), encoding="utf-8")
        return True, f"Mirror-synced {link_p.name} <-> {target_p} ({link_msg})"
    except Exception as e:
        return False, str(e)


def unlink_profile_subfolder(link_path: Path) -> bool:
    """Break a folder link cleanly (never deleting target contents) and restore an isolated directory."""
    link_p = Path(link_path)
    if _is_reparse_or_symlink(link_p):
        _remove_link_only(link_p)
    marker = link_p / ".fastmcl_link_target"
    if marker.is_file():
        try:
            marker.unlink()
        except Exception:
            pass
    link_p.mkdir(parents=True, exist_ok=True)
    return True


def sync_profile_mirror_links_back(profile_name: str = None) -> None:
    """Sync changes back to link targets for any folders using mirror-sync fallback (e.g. after game exit)."""
    config = runtime_load_config()
    active = profile_name or config.get("active_profile", "Default")
    base_dir = runtime_get_dir("base", profile_name=active)
    for folder in LINKABLE_GAME_SUBFOLDERS:
        link_p = base_dir / folder
        marker = link_p / ".fastmcl_link_target"
        if not _is_reparse_or_symlink(link_p) and marker.is_file():
            try:
                target_str = marker.read_text(encoding="utf-8").strip()
                if target_str:
                    _sync_dir_newer(link_p, Path(target_str))
            except Exception:
                pass


def ensure_profile_links(profile_name: str = None) -> list[str]:
    """Synchronize linked subfolders (saves, resourcepacks, shaderpacks, screenshots) for a profile."""
    messages = []
    config = runtime_load_config()
    profiles = config.get("profiles", {})
    active = profile_name or config.get("active_profile", "Default")
    dirs = profiles.get(active, {})
    if not isinstance(dirs, dict):
        return messages
    base_dir = runtime_get_dir("base", profile_name=active)
    base_dir.mkdir(parents=True, exist_ok=True)

    for folder in LINKABLE_GAME_SUBFOLDERS:
        mode = dirs.get(f"{folder}_link_mode", "isolated")
        link_p = base_dir / folder
        if mode in ("profile", "custom"):
            target_p = runtime_get_dir(folder, profile_name=active)
            if str(target_p.resolve()) != str(link_p.resolve()) or _is_reparse_or_symlink(link_p):
                if str(target_p.resolve()) != str(link_p.resolve()):
                    ok, msg = link_profile_subfolder(link_p, target_p)
                    if ok:
                        messages.append(msg)
        else:
            if _is_reparse_or_symlink(link_p) or (link_p / ".fastmcl_link_target").is_file():
                unlink_profile_subfolder(link_p)
                messages.append(f"Restored isolated {folder} folder for {active}")
    return messages


def inspect_profile_directory_links(profile_name: str) -> list[dict]:
    """
    Inspect every directory path of `profile_name` and automatically detect:
    - Configured cross-profile links (`saves_link_profile`, etc.)
    - Active filesystem symlinks, Windows NTFS junctions, or mirror-sync fallback markers
    - Shared engine/version directories used by multiple profiles
    - Reverse links where OTHER profiles link to or share this exact directory!
    """
    config = runtime_load_config()
    profiles = config.get("profiles") or {}
    dirs = profiles.get(profile_name, {})
    if not isinstance(dirs, dict):
        dirs = {}

    dir_defs = [
        ("base", "Base (Game Dir)", "profile_root"),
        ("saves", "Worlds (saves/)", "profile_content"),
        ("mods", "Mods (mods/)", "profile_content"),
        ("resourcepacks", "Resource Packs", "profile_content"),
        ("shaderpacks", "Shader Packs", "profile_content"),
        ("screenshots", "Screenshots", "profile_content"),
        ("source", "Source Code (source/)", "profile_content"),
        ("versions", "Versions", "versions"),
        ("assets", "Assets (Sounds & Textures)", "shared_engine"),
        ("indexes", "Asset Indexes", "shared_engine"),
        ("libraries", "Libraries", "shared_engine"),
        ("java", "Java Runtimes", "shared_engine"),
    ]

    _resolved_cache: dict[Path, str] = {}

    def _resolve_str(p: Path) -> str:
        s = _resolved_cache.get(p)
        if s is None:
            try:
                s = str(p.resolve())
            except Exception:
                s = str(p)
            _resolved_cache[p] = s
        return s

    reverse_users: dict[tuple[str, str], list[str]] = {}
    for other_name in profiles.keys():
        if other_name == profile_name:
            continue
        for k, _, _cat in dir_defs:
            try:
                rp = _resolve_str(runtime_get_dir(k, profile_name=other_name))
                reverse_users.setdefault((k, rp), []).append(other_name)
            except Exception:
                pass

    results: list[dict] = []
    base_dir = runtime_get_dir("base", profile_name=profile_name)
    base_vers_resolved = _resolve_str(base_dir / "versions")
    prof_vers_resolved = _resolve_str(runtime_get_dir("versions", profile_name=profile_name))
    is_single_ver = bool(dirs.get("single_version_only")) and (
        bool(dirs.get("isolate_versions"))
        or base_vers_resolved == prof_vers_resolved
    )
    is_iso_ver = bool(dirs.get("isolate_versions")) or (
        base_vers_resolved == prof_vers_resolved
    )
    for key, label, category in dir_defs:
        resolved_p = runtime_get_dir(key, profile_name=profile_name)
        resolved_str = _resolve_str(resolved_p)
        cfg_val = str(dirs.get(key) or "")
        link_p = (base_dir / key) if key in LINKABLE_GAME_SUBFOLDERS else resolved_p

        link_mode = dirs.get(f"{key}_link_mode", "isolated") if key in LINKABLE_GAME_SUBFOLDERS else None
        link_target_prof = dirs.get(f"{key}_link_profile") if key in LINKABLE_GAME_SUBFOLDERS else None

        is_sym = False
        is_junc = False
        is_mirror = False
        real_fs_target = None
        if _is_reparse_or_symlink(link_p):
            try:
                if link_p.is_symlink():
                    is_sym = True
                else:
                    is_junc = True
                real_fs_target = _resolve_str(link_p)
            except Exception:
                pass
        elif (link_p / ".fastmcl_link_target").is_file():
            is_mirror = True
            try:
                real_fs_target = (link_p / ".fastmcl_link_target").read_text(encoding="utf-8").strip()
            except Exception:
                pass

        shared_by = reverse_users.get((key, resolved_str), [])

        if category == "shared_engine":
            shared_default_p = str((runtime_download_dir() / key).resolve())
            if resolved_str == shared_default_p:
                badge = "Shared Engine Cache (Downloaded once for all profiles)"
                status = "shared_engine"
            elif shared_by:
                preview = ", ".join(shared_by[:3]) + ("..." if len(shared_by) > 3 else "")
                badge = f"Custom Shared with {len(shared_by)} profile(s): {preview}"
                status = "shared_with_others"
            else:
                badge = "Custom Dedicated Folder (This profile only)"
                status = "isolated"
        elif key == "versions":
            if is_single_ver:
                badge = "One Version Only (This profile only)"
                status = "isolated"
            elif is_iso_ver:
                badge = "Multiple Versions (Separate to this profile)"
                status = "isolated"
            elif shared_by:
                preview = ", ".join(shared_by[:3]) + ("..." if len(shared_by) > 3 else "")
                badge = f"Shared Versions Pool (Shared with {len(shared_by)}: {preview})"
                status = "shared_with_others"
            else:
                badge = "Shared Versions Pool (All non-isolated profiles)"
                status = "shared_engine"
        elif link_mode == "profile" and link_target_prof:
            mech = "Symlink" if is_sym else ("Junction" if is_junc else ("Mirror Sync" if is_mirror else "Pending Link"))
            badge = f"Linked -> Profile '{link_target_prof}' ({mech})"
            status = "linked_profile"
        elif link_mode == "custom":
            mech = "Symlink" if is_sym else ("Junction" if is_junc else ("Mirror Sync" if is_mirror else "Custom"))
            badge = f"Linked -> Custom Folder ({mech})"
            status = "linked_custom"
        elif is_sym or is_junc:
            mech = "OS Symlink" if is_sym else "NTFS Junction"
            badge = f"{mech} -> {real_fs_target or resolved_str}"
            status = "os_symlink" if is_sym else "os_junction"
        elif is_mirror:
            badge = f"Mirror-Synced <-> {real_fs_target or resolved_str}"
            status = "mirror_sync"
        elif shared_by:
            preview = ", ".join(shared_by[:3]) + ("..." if len(shared_by) > 3 else "")
            badge = f"Shared by {len(shared_by)} profile(s): {preview}"
            status = "shared_with_others"
        else:
            badge = "Separate (This profile only)"
            status = "isolated"

        results.append({
            "key": key,
            "label": label,
            "category": category,
            "configured": cfg_val or str(resolved_p),
            "resolved": resolved_str,
            "exists": resolved_p.exists(),
            "status": status,
            "badge": badge,
            "shared_by": shared_by,
        })
    return results


def get_profile_stats(profile_name: str) -> dict:
    """Return quick counts of worlds, mods, packs, versions, and link settings for a profile."""
    u = runtime_utils()
    config = runtime_load_config()
    dirs = (config.get("profiles") or {}).get(profile_name, {})
    if not isinstance(dirs, dict):
        dirs = {}
    base_dir = runtime_get_dir("base", profile_name=profile_name)
    saves_dir = runtime_get_dir("saves", profile_name=profile_name)
    mods_dir = runtime_get_dir("mods", profile_name=profile_name)
    rp_dir = runtime_get_dir("resourcepacks", profile_name=profile_name)
    sp_dir = runtime_get_dir("shaderpacks", profile_name=profile_name)

    worlds = []
    if saves_dir.exists():
        worlds = [d.name for d in saves_dir.iterdir() if d.is_dir() and (d / "level.dat").exists()]
    active_mods = []
    disabled_mods = []
    if mods_dir.exists():
        for f in mods_dir.iterdir():
            if f.is_file():
                if f.suffix.lower() == ".jar":
                    active_mods.append(f.name)
                elif f.name.lower().endswith(".jar.disabled"):
                    disabled_mods.append(f.name)

    rp_cnt = len([p for p in rp_dir.iterdir() if not p.name.startswith(".")]) if rp_dir.exists() else 0
    sp_cnt = len([p for p in sp_dir.iterdir() if not p.name.startswith(".")]) if sp_dir.exists() else 0
    raw_vers = u.get_downloaded_versions(profile_name=profile_name)
    hidden_deps = u.get_hidden_dependency_versions(profile_name=profile_name, downloaded_versions=raw_vers)
    vers = set(raw_vers) - hidden_deps

    ver_cfg = str(dirs.get("versions", "")).replace("\\", "/")
    is_isolated_vers = bool(dirs.get("isolate_versions")) or (
        bool(ver_cfg)
        and str((base_dir / "versions").resolve()).replace("\\", "/")
        == str(runtime_get_dir("versions", profile_name=profile_name).resolve()).replace("\\", "/")
    )
    is_single_ver = bool(dirs.get("single_version_only")) and is_isolated_vers

    return {
        "base_dir": str(base_dir),
        "saves_dir": str(saves_dir),
        "mods_dir": str(mods_dir),
        "worlds": sorted(worlds),
        "active_mods": sorted(active_mods),
        "disabled_mods": sorted(disabled_mods),
        "resourcepacks_count": rp_cnt,
        "shaderpacks_count": sp_cnt,
        "versions": sorted(vers),
        "isolate_versions": is_isolated_vers,
        "single_version_only": is_single_ver,
        "saves_link_mode": dirs.get("saves_link_mode", "isolated"),
        "saves_link_profile": dirs.get("saves_link_profile"),
        "preferred_loader": dirs.get("preferred_loader"),
        "preferred_version": dirs.get("preferred_version"),
        "ram_mb": dirs.get("ram_mb"),
    }


def enforce_single_version_for_profile(profile_name: str, keep_version_id: Optional[str] = None) -> list[str]:
    """
    When `profile_name` uses One-Version-Per-Profile mode (`single_version_only=True`),
    remove any other version folders/files from that profile's isolated versions/ directory
    except `keep_version_id`. Returns list of removed version IDs.
    """
    u = runtime_utils()
    cfg = runtime_load_config()
    dirs = (cfg.get("profiles") or {}).get(profile_name, {})
    if not isinstance(dirs, dict) or not dirs.get("single_version_only"):
        return []

    with u.profile_context(profile_name):
        installed = sorted(u.get_downloaded_versions(profile_name=profile_name))
        if keep_version_id is None and installed:
            keep_version_id = installed[-1]
        keep_closure = {str(keep_version_id)} if keep_version_id else set()
        if keep_version_id:
            keep_closure |= u.collect_version_parent_ids(str(keep_version_id), profile_name=profile_name)
        to_remove = [vid for vid in installed if vid not in keep_closure]
        removed: list[str] = []
        for vid in to_remove:
            if u.delete_version_files(vid):
                removed.append(vid)
        if keep_version_id:
            cfg = runtime_load_config()
            dirs = (cfg.get("profiles") or {}).get(profile_name, {})
            if isinstance(dirs, dict):
                changed_cfg = False
                if isinstance(dirs.get("downloaded_latest_configs"), list):
                    kept_cfgs = [
                        c for c in dirs["downloaded_latest_configs"]
                        if isinstance(c, dict) and str(c.get("resolved_version") or "") == str(keep_version_id)
                    ]
                    if len(kept_cfgs) != len(dirs["downloaded_latest_configs"]):
                        dirs["downloaded_latest_configs"] = kept_cfgs
                        changed_cfg = True
                parent_deps = sorted(keep_closure - {str(keep_version_id)})
                old_deps = [
                    str(v)
                    for v in (dirs.get("dependency_versions") or [])
                    if str(v) in keep_closure and str(v) != str(keep_version_id)
                ]
                merged_deps = sorted(set(old_deps) | set(parent_deps))
                if merged_deps != (dirs.get("dependency_versions") or []):
                    dirs["dependency_versions"] = merged_deps
                    changed_cfg = True
                if isinstance(dirs.get("explicit_versions"), list):
                    kept_exp = [str(v) for v in dirs["explicit_versions"] if str(v) == str(keep_version_id)]
                    if kept_exp != dirs["explicit_versions"]:
                        dirs["explicit_versions"] = kept_exp
                        changed_cfg = True
                if changed_cfg:
                    runtime_save_config(cfg)
        return removed


def rename_profile_in_config(old_name: str, new_name: str) -> tuple[bool, str]:
    new_n = (new_name or "").strip()
    if not new_n:
        return False, "Profile name cannot be empty."
    config = runtime_load_config()
    profiles = config.get("profiles") or {}
    if old_name not in profiles:
        return False, f"Profile '{old_name}' not found."
    if new_n in profiles and new_n != old_name:
        return False, f"Profile '{new_n}' already exists."
    if new_n == old_name:
        return True, "Unchanged."

    new_profiles = {}
    for k, v in profiles.items():
        key = new_n if k == old_name else k
        if isinstance(v, dict):
            for folder in LINKABLE_GAME_SUBFOLDERS:
                if v.get(f"{folder}_link_profile") == old_name:
                    v[f"{folder}_link_profile"] = new_n
        new_profiles[key] = v
    config["profiles"] = new_profiles
    if config.get("active_profile") == old_name:
        config["active_profile"] = new_n
    runtime_save_config(config)
    return True, f"Renamed '{old_name}' to '{new_n}'."


def duplicate_profile_in_config(
    src_name: str,
    new_name: str,
    copy_mods: bool = True,
    copy_saves: bool = False,
    isolate_versions: bool = None,
) -> tuple[bool, str]:
    new_n = (new_name or "").strip()
    if not new_n:
        return False, "New profile name cannot be empty."
    config = runtime_load_config()
    profiles = config.get("profiles") or {}
    if src_name not in profiles:
        return False, f"Source profile '{src_name}' not found."
    if new_n in profiles:
        return False, f"Profile '{new_n}' already exists."

    src_dirs = profiles[src_name] if isinstance(profiles[src_name], dict) else {}
    src_stats = get_profile_stats(src_name)
    iso_v = src_stats["isolate_versions"] if isolate_versions is None else bool(isolate_versions)

    new_entry = build_profile_dirs(
        new_n,
        isolate_versions=iso_v,
        single_version_only=bool(src_stats.get("single_version_only")) and iso_v,
        link_saves_mode=src_dirs.get("saves_link_mode", "isolated") if not copy_saves else "isolated",
        link_saves_profile=src_dirs.get("saves_link_profile") if not copy_saves else None,
        preferred_loader=src_dirs.get("preferred_loader"),
        preferred_version=src_dirs.get("preferred_version"),
        ram_mb=src_dirs.get("ram_mb"),
    )
    new_base = runtime_root_dir() / new_entry["base"]
    new_base.mkdir(parents=True, exist_ok=True)
    src_base = runtime_get_dir("base", profile_name=src_name)

    def _copy_if_exists(sub: str):
        s = src_base / sub
        if s.exists():
            d = new_base / sub
            if s.is_dir():
                shutil.copytree(str(s), str(d), dirs_exist_ok=True)
            elif s.is_file():
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(s), str(d))

    for item_name in ("config", "resourcepacks", "shaderpacks", "options.txt", "servers.dat"):
        _copy_if_exists(item_name)
    if copy_mods:
        _copy_if_exists("mods")
    if copy_saves:
        _copy_if_exists("saves")

    profiles[new_n] = new_entry
    config["profiles"] = profiles
    runtime_save_config(config)
    u = _active_utils()
    if u is not None and hasattr(u, "ensure_profile_links"):
        u.ensure_profile_links(new_n)
    else:
        ensure_profile_links(new_n)
    return True, f"Duplicated '{src_name}' into '{new_n}'."


def get_profile_launch_settings(profile_name: str = None) -> dict:
    """Return optional per-profile launch settings (ram_mb, jvm_args, resolution, preferred loader/version)."""
    config = runtime_load_config()
    active = profile_name or config.get("active_profile", "Default")
    dirs = (config.get("profiles") or {}).get(active, {})
    if not isinstance(dirs, dict):
        dirs = {}
    return {
        "ram_mb": dirs.get("ram_mb"),
        "jvm_args": dirs.get("jvm_args", ""),
        "win_width": dirs.get("win_width"),
        "win_height": dirs.get("win_height"),
        "preferred_loader": dirs.get("preferred_loader"),
        "preferred_version": dirs.get("preferred_version"),
    }


def main() -> int:
    import argparse

    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="FastMCL Profile & Directory Link Manager",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python backend/profiles.py --list
  python backend/profiles.py --stats Default
  python backend/profiles.py --links Default
  python backend/profiles.py --create "Modded 1.21" --isolate-versions
""",
    )
    parser.add_argument("--list", action="store_true", help="List configured profiles (default)")
    parser.add_argument("--stats", nargs="?", const="__ACTIVE__", metavar="PROFILE", help="Show worlds/mods/versions counts for a profile")
    parser.add_argument("--links", nargs="?", const="__ACTIVE__", metavar="PROFILE", help="Inspect directory links for a profile")
    parser.add_argument("--sync-links", nargs="?", const="__ACTIVE__", metavar="PROFILE", help="Apply/refresh symlink or junction links")
    parser.add_argument("--activate", metavar="PROFILE", help="Set active profile in launcher_config.json")
    parser.add_argument("--create", metavar="NAME", help="Create a new profile")
    parser.add_argument("--isolate-versions", action="store_true", help="Isolate versions/ for --create")
    parser.add_argument("--single-version", action="store_true", help="Single-version-per-profile for --create")
    parser.add_argument("--link-saves-from", metavar="OTHER_PROFILE", help="Link saves/ from another profile when using --create")
    parser.add_argument("--rename", nargs=2, metavar=("OLD", "NEW"), help="Rename an existing profile")
    parser.add_argument("--duplicate", nargs=2, metavar=("SRC", "NEW"), help="Duplicate an existing profile")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    cfg = runtime_load_config()
    active_name = cfg.get("active_profile", "Default")

    if args.stats:
        pname = active_name if args.stats == "__ACTIVE__" else args.stats
        st = get_profile_stats(pname)
        print(json.dumps(st, indent=2))
        return 0

    if args.links:
        pname = active_name if args.links == "__ACTIVE__" else args.links
        links = inspect_profile_directory_links(pname)
        if args.json:
            print(json.dumps(links, indent=2))
        else:
            print(f"Directory Links for '{pname}':")
            for row in links:
                print(f"  {row['label']:30} | {row['badge']} | {row['resolved']}")
        return 0

    if args.sync_links:
        pname = active_name if args.sync_links == "__ACTIVE__" else args.sync_links
        msgs = ensure_profile_links(pname)
        print(json.dumps({"profile": pname, "messages": msgs}, indent=2) if args.json else ("\n".join(msgs) or f"Links up to date for '{pname}'."))
        return 0

    if args.activate:
        profiles = cfg.get("profiles") or {}
        if args.activate not in profiles:
            print(f"[Error] Profile '{args.activate}' not found.", file=sys.stderr)
            return 1
        cfg["active_profile"] = args.activate
        runtime_save_config(cfg)
        print(f"Activated profile '{args.activate}'.")
        return 0

    if args.create:
        profiles = cfg.get("profiles") or {}
        if args.create in profiles:
            print(f"[Error] Profile '{args.create}' already exists.", file=sys.stderr)
            return 1
        entry = build_profile_dirs(
            args.create,
            isolate_versions=args.isolate_versions or args.single_version,
            single_version_only=args.single_version,
            link_saves_mode="profile" if args.link_saves_from else "isolated",
            link_saves_profile=args.link_saves_from,
        )
        profiles[args.create] = entry
        cfg["profiles"] = profiles
        runtime_save_config(cfg)
        ensure_profile_links(args.create)
        print(f"Created profile '{args.create}' at {entry['base']}")
        return 0

    if args.rename:
        ok, msg = rename_profile_in_config(args.rename[0], args.rename[1])
        print(msg, file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1

    if args.duplicate:
        ok, msg = duplicate_profile_in_config(args.duplicate[0], args.duplicate[1])
        print(msg, file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1

    # Default: --list
    profiles = cfg.get("profiles") or {}
    if args.json:
        print(json.dumps({"active_profile": active_name, "profiles": profiles}, indent=2))
    else:
        print(f"Profiles ({len(profiles)}):")
        for pname, pdata in profiles.items():
            mark = " [Active]" if pname == active_name else ""
            base = pdata.get("base", "") if isinstance(pdata, dict) else ""
            ver_mode = "Single-Ver" if (isinstance(pdata, dict) and pdata.get("single_version_only")) else ("Isolated" if (isinstance(pdata, dict) and pdata.get("isolate_versions")) else "Shared")
            print(f"  - {pname}{mark} | Versions: {ver_mode} | Base: {base}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
