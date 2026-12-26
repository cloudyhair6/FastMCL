#!/usr/bin/env python3
"""
External launcher auto-discovery and profile/world/modpack import utilities.

Supports Official Minecraft Launcher (.minecraft & Store Edition), Modrinth App (SQLite app.db),
CurseForge, Prism Launcher, PolyMC, MultiMC, ATLauncher, GDLauncher, Technic Launcher,
and custom/backup folders.

Standalone usage:
  python backend/importers.py
  python backend/importers.py --detect
  python backend/importers.py --scan "C:\\Users\\Name\\AppData\\Roaming\\.minecraft"
  python backend/importers.py --import "C:\\path\\to\\instance" --name "My Modpack"
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import zipfile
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
    runtime_get_dir,
    runtime_load_config,
    runtime_root_dir,
    runtime_save_config,
)


def _inspect_jar_mod_hint(jar_path: Path):
    from download_mods import _inspect_jar_mod_hint as _impl

    return _impl(jar_path)
from profiles import (  # noqa: E402
    build_profile_dirs,
    ensure_profile_links,
    link_profile_subfolder,
    safe_profile_folder_name,
)
from quick_play import _discover_worlds_in_dir  # noqa: E402

_OFFICIAL_INTERNAL_DIRS = {
    "assets", "backups", "backup", "bin", "cache", "caches", "config", "crash-reports",
    "debug", "defaultconfigs", "distant_horizons_server_data", "downloads", "essential",
    "journeymap", "kubejs", "libraries", "local", "logs", "mods", "natives",
    "patchouli_books", "replay_recordings", "resourcepacks", "runtime", "saves",
    "schematics", "screenshots", "shaderpacks", "temp", "tmp", "versions",
    "webcache", "webcache2", "xaeromap", "xaerominimap", "xaeroworldmap",
    ".cache", ".fabric", ".mixin.out", ".quilt",
}

_NON_INSTANCE_SUBDIR_NAMES = {
    "_launcher_temp", "_mmc_temp", "backups", "backup", "cache", ".cache",
    "catpacks", "crash-reports", "downloads", "icons", "java", "libraries",
    "logs", "meta", "temp", "tmp", ".tmp",
}

_OS_JUNK_FILENAMES = {"desktop.ini", "thumbs.db", ".ds_store"}

_NON_MOD_LOOSE_JAR_TOKENS = (
    "installer", "minecraft_server", "server.jar", "bootstrap", "launcher", "optifine_hd",
)


def _safe_is_dir(p: Path) -> bool:
    try:
        return Path(p).is_dir()
    except OSError:
        return False


def _safe_is_file(p: Path) -> bool:
    try:
        return Path(p).is_file()
    except OSError:
        return False


def _safe_exists(p: Path) -> bool:
    try:
        return Path(p).exists()
    except OSError:
        return False


def _safe_iterdir(p: Path) -> list[Path]:
    try:
        return sorted(Path(p).iterdir(), key=lambda x: x.name.lower())
    except OSError:
        return []


def _safe_resolve(p: Path) -> str:
    try:
        return str(Path(p).resolve())
    except OSError:
        return str(p)


def _canonical_path_key(p: Path | str) -> str:
    try:
        real = os.path.realpath(str(p))
    except OSError:
        real = _safe_resolve(Path(p))
    return os.path.normcase(os.path.normpath(real))


def _is_valid_flat_version_json(json_file: Path) -> bool:
    """Return True only when a flat `versions/<id>.json` is a real Minecraft version spec (never `version_manifest_v2.json`)."""
    stem_low = json_file.stem.lower()
    if stem_low.startswith("version_manifest") or stem_low in ("manifest", "index", "profiles"):
        return False
    parent = json_file.parent
    if _safe_is_file(parent / f"{json_file.stem}.jar") or _safe_is_file(parent / f"{json_file.stem}-client.jar"):
        return True
    try:
        data = json.loads(json_file.read_text(encoding="utf-8", errors="ignore"))
        if isinstance(data, dict) and data.get("id") == json_file.stem and (
            data.get("mainClass") or data.get("inheritsFrom") or data.get("libraries")
        ):
            return True
    except Exception:
        pass
    return False


def _is_opaque_profile_id(text: str) -> bool:
    s = str(text or "").strip()
    if not s:
        return True
    return bool(re.fullmatch(r"[0-9a-fA-F]{24,64}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", s))


def _looks_like_mc_root_dir(d: Path) -> bool:
    """Return True if folder `d` resembles a Minecraft/instance root directory."""
    if not d.is_dir():
        return False
    markers = ("saves", "versions", "config", "options.txt", "servers.dat", "manifest.json", "modrinth.index.json", "instance.cfg", ".minecraft", "overrides")
    return any((d / m).exists() for m in markers)


def _parse_jvm_ram_mb(java_args: str) -> Optional[int]:
    """Parse -Xmx value (e.g. -Xmx4G or -Xmx4096M) from JVM arguments string into megabytes."""
    m = re.search(r"-Xmx(\d+)\s*([gGmMkK])", str(java_args or ""))
    if not m:
        return None
    val = int(m.group(1))
    unit = m.group(2).lower()
    if unit == "g":
        return val * 1024
    if unit == "k":
        return max(128, val // 1024)
    return val


def _detect_version_meta_from_dir(ver_id: str, versions_dir: Optional[Path]) -> tuple[str, str]:
    """Infer (loader_id, mc_version) for a version ID using local version.json when available."""
    vid = str(ver_id or "").strip()
    if not vid or vid in ("latest-release", "latest-snapshot"):
        return "none", ""
    ver_json = None
    if versions_dir and _safe_is_dir(Path(versions_dir)):
        vd = Path(versions_dir)
        for jp in (vd / vid / f"{vid}.json", vd / f"{vid}.json"):
            if _safe_is_file(jp):
                try:
                    ver_json = json.loads(jp.read_text(encoding="utf-8", errors="ignore"))
                    break
                except Exception:
                    pass
    try:
        import download_mod_loaders
        lid, mc_ver, _b = download_mod_loaders.detect_version_loader(vid, ver_json)
        return str(lid or "none"), str(mc_ver or "")
    except Exception:
        low = vid.lower()
        for cand in ("neoforge", "fabric", "quilt", "forge", "legacy-fabric", "ornithe", "babric"):
            if cand in low:
                return cand.replace("-", "_"), ""
        return "none", ""


def _read_modrinth_app_db_profiles(app_root: Path) -> dict[str, dict]:
    """
    Read-only lookup of Modrinth App `app.db` (`profiles` table) keyed by folder `path` (and normalized lowercase).
    Supports modern Modrinth App builds that store profile metadata in SQLite rather than `profile.json`.
    """
    db_file = Path(app_root) / "app.db"
    if not _safe_is_file(db_file):
        return {}
    result: dict[str, dict] = {}
    conn = None
    try:
        uri = f"file:{db_file.resolve().as_posix()}?mode=ro&immutable=1"
        conn = sqlite3.connect(uri, uri=True, timeout=1.0)
        cur = conn.cursor()
        cols = [r[1] for r in cur.execute("PRAGMA table_info(profiles)").fetchall()]
        if not cols or "path" not in cols:
            return {}
        col_set = set(cols)
        rows = cur.execute(f"SELECT {', '.join(cols)} FROM profiles").fetchall()
        for row in rows:
            rec = dict(zip(cols, row))
            p_key = str(rec.get("path") or "").strip()
            if not p_key:
                continue
            ldr = str(rec.get("loader") or "").strip().lower()
            mc_v = str(rec.get("game_version") or "").strip()
            if not ldr and "mod_loader" in col_set:
                ldr = str(rec.get("mod_loader") or "").strip().lower()
            ram_val = None
            mem_raw = rec.get("memory") or rec.get("java_globals")
            if isinstance(mem_raw, str) and mem_raw.strip().startswith("{"):
                try:
                    mj = json.loads(mem_raw)
                    max_m = mj.get("maximum") or mj.get("max")
                    if isinstance(max_m, (int, float)) and int(max_m) >= 512:
                        ram_val = int(max_m)
                except Exception:
                    pass
            entry = {
                "name": str(rec.get("name") or p_key).strip(),
                "game_version": mc_v,
                "loader": ldr,
                "ram_mb": ram_val,
            }
            result[p_key] = entry
            result[p_key.lower()] = entry
    except Exception:
        pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return result


def parse_official_launcher_profiles(mc_root: Path) -> list[dict]:
    """
    Parse `.minecraft/launcher_profiles.json` (and Microsoft Store variant / custom instance subfolders)
    to discover every profile directory (`gameDir`) configured in Official Minecraft Launcher.
    """
    mc_root = Path(mc_root)
    if not _safe_is_dir(mc_root):
        return []
    root_res = _safe_resolve(mc_root)

    root_versions_dir = mc_root / "versions"
    versions_src_str = _safe_resolve(root_versions_dir) if _safe_is_dir(root_versions_dir) else ""

    raw_profiles: list[dict] = []
    has_profiles_manifest = False
    for prof_fname in ("launcher_profiles.json", "launcher_profiles_microsoft_store.json"):
        pf = mc_root / prof_fname
        if not _safe_is_file(pf):
            continue
        try:
            pdata = json.loads(pf.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        prof_map = pdata.get("profiles") if isinstance(pdata, dict) else None
        if not isinstance(prof_map, dict):
            continue
        if prof_map:
            has_profiles_manifest = True
        for pid, entry in prof_map.items():
            if not isinstance(entry, dict):
                continue
            ptype = str(entry.get("type") or "").strip().lower()
            pname = str(entry.get("name") or "").strip()
            raw_gdir = str(entry.get("gameDir") or "").strip()
            if raw_gdir:
                gpath = Path(raw_gdir)
                if not gpath.is_absolute():
                    gpath = mc_root / gpath
            else:
                gpath = mc_root

            if not pname:
                if ptype == "latest-release" or pid == "latest-release":
                    pname = "Official Latest Release"
                elif ptype == "latest-snapshot" or pid == "latest-snapshot":
                    pname = "Official Latest Snapshot"
                elif gpath != mc_root and gpath.name:
                    pname = gpath.name
                elif not _is_opaque_profile_id(str(pid)):
                    pname = str(pid).strip()
                else:
                    pname = "Official Minecraft"
            elif gpath != mc_root and _is_opaque_profile_id(pname) and gpath.name:
                pname = gpath.name

            last_vid = str(entry.get("lastVersionId") or "").strip()
            ram_mb = _parse_jvm_ram_mb(entry.get("javaArgs") or "")
            raw_profiles.append({
                "profile_id": str(pid or ""),
                "name": pname,
                "type": ptype,
                "path_obj": gpath,
                "last_version_id": last_vid,
                "ram_mb": ram_mb,
            })

    known_paths: set[str] = {_canonical_path_key(rp["path_obj"]) for rp in raw_profiles}

    for container_name in ("instances", "profiles"):
        cdir = mc_root / container_name
        if _safe_is_dir(cdir):
            for ch in _safe_iterdir(cdir):
                if (
                    _safe_is_dir(ch)
                    and not ch.name.startswith(".")
                    and ch.name.lower() not in _NON_INSTANCE_SUBDIR_NAMES
                    and _looks_like_mc_root_dir(ch)
                ):
                    rp_key = _canonical_path_key(ch)
                    if rp_key not in known_paths:
                        known_paths.add(rp_key)
                        raw_profiles.append({
                            "profile_id": ch.name,
                            "name": ch.name,
                            "type": "custom",
                            "path_obj": ch,
                            "last_version_id": "",
                            "ram_mb": None,
                        })

    # Only scan unreferenced sibling folders inside mc_root when NO launcher_profiles.json
    # manifest defines the user's profiles (prevents resurrecting deleted profiles, '- Copy'
    # Explorer backups, or mod data subdirectories).
    if not has_profiles_manifest:
        for ch in _safe_iterdir(mc_root):
            low_name = ch.name.lower()
            if not _safe_is_dir(ch) or ch.name.startswith(".") or low_name in _OFFICIAL_INTERNAL_DIRS:
                continue
            if " - copy" in low_name or low_name.endswith(("_copy", ".bak", "_backup")):
                continue
            has_real_sub_data = (
                bool(_discover_worlds_in_dir(ch / "saves", max_depth=1))
                or any(
                    _safe_is_file(p) and p.suffix.lower() == ".jar"
                    for p in (_safe_iterdir(ch / "mods") if _safe_is_dir(ch / "mods") else [])
                )
            )
            if has_real_sub_data:
                rp_key = _canonical_path_key(ch)
                if rp_key not in known_paths:
                    known_paths.add(rp_key)
                    raw_profiles.append({
                        "profile_id": ch.name,
                        "name": ch.name,
                        "type": "custom",
                        "path_obj": ch,
                        "last_version_id": "",
                        "ram_mb": None,
                    })

    grouped: dict[str, list[dict]] = {}
    key_to_res: dict[str, str] = {}
    root_key = _canonical_path_key(mc_root)
    explicit_root_profile = False
    for rp in raw_profiles:
        gpath = rp["path_obj"]
        if not _safe_is_dir(gpath):
            continue
        ckey = _canonical_path_key(gpath)
        if ckey == root_key:
            explicit_root_profile = True
        res_p = key_to_res.setdefault(ckey, _safe_resolve(gpath))
        grouped.setdefault(res_p, []).append(rp)

    if root_key not in key_to_res:
        key_to_res[root_key] = root_res
        grouped[root_res] = [{
            "profile_id": "root",
            "name": "Official Minecraft",
            "type": "root",
            "path_obj": mc_root,
            "last_version_id": "",
            "ram_mb": None,
        }]

    non_root_res_keys = [k for k in grouped.keys() if _canonical_path_key(k) != root_key]
    sub_profile_dirs_under_root = {
        _canonical_path_key(k)
        for k in non_root_res_keys
        if _canonical_path_key(Path(k).parent) == root_key
    }

    discovered: list[dict] = []
    ordered_keys = non_root_res_keys + ([key_to_res[root_key]] if root_key in key_to_res else [])
    for res_p in ordered_keys:
        items = grouped[res_p]
        is_root = (_canonical_path_key(res_p) == root_key)
        gpath = Path(res_p)
        info = analyze_import_directory(
            gpath,
            _scan_official_profiles=False,
            _exclude_child_dirs=(sub_profile_dirs_under_root if is_root else None),
        )
        if not info.get("exists"):
            continue

        best_vid = ""
        best_ldr = info.get("detected_loader") or "none"
        best_mc = info.get("detected_mc_version") or ""
        best_ram = None
        best_name = "Official Minecraft" if is_root else gpath.name
        sub_names: list[str] = []
        for it in items:
            if it["name"] not in sub_names:
                sub_names.append(it["name"])
            if not is_root and it.get("type") == "custom" and it.get("name") and not _is_opaque_profile_id(it["name"]):
                best_name = it["name"]
            elif is_root and len(items) == 1 and it.get("type") == "custom" and it.get("name") and not _is_opaque_profile_id(it["name"]):
                best_name = it["name"]
            if it.get("ram_mb") and not best_ram:
                best_ram = it["ram_mb"]
            lvid = it.get("last_version_id") or ""
            if lvid:
                ldr_h, mc_h = _detect_version_meta_from_dir(
                    lvid,
                    (gpath / "versions") if _safe_is_dir(gpath / "versions") else root_versions_dir,
                )
                if not best_vid or (ldr_h != "none" and best_ldr == "none"):
                    best_vid = lvid
                if best_ldr == "none" and ldr_h != "none":
                    best_ldr = ldr_h
                if not best_mc and mc_h:
                    best_mc = mc_h

        has_playable_user_files = any([
            info.get("mods_count", 0) > 0,
            info.get("worlds_count", 0) > 0,
            info.get("resourcepacks_count", 0) > 0,
            info.get("shaderpacks_count", 0) > 0,
        ])
        has_own_user_files = has_playable_user_files or bool(info.get("has_options_txt")) or bool(info.get("has_servers_dat"))
        versions_cnt = len(info.get("versions_found") or [])
        if is_root:
            # Do NOT report an empty .minecraft shell (with only leftover options.txt/servers.dat and
            # 0 worlds, 0 mods, 0 versions, 0 resourcepacks, 0 shaderpacks), nor a root directory that
            # only holds shared versions/libraries for custom gameDir sub-profiles.
            has_content = has_playable_user_files or (
                versions_cnt > 0 and (explicit_root_profile or has_own_user_files) and not discovered
            )
        else:
            version_exists_locally = bool(
                best_vid
                and best_vid not in ("latest-release", "latest-snapshot")
                and (
                    _safe_is_file(root_versions_dir / best_vid / f"{best_vid}.json")
                    or _safe_is_file(gpath / "versions" / best_vid / f"{best_vid}.json")
                )
            )
            has_content = has_playable_user_files or versions_cnt > 0 or version_exists_locally or (
                has_own_user_files and bool(best_vid)
            )
        if not has_content:
            continue

        discovered.append({
            "source_app": "Official Minecraft Launcher",
            "name": best_name,
            "path": res_p,
            "is_root": is_root,
            "sub_profile_names": sub_names,
            "last_version_id": best_vid,
            "preferred_version": best_vid or (info["versions_found"][0] if info.get("versions_found") else ""),
            "loader": best_ldr or "none",
            "mc_version": best_mc,
            "ram_mb": best_ram,
            "versions_source_dir": "" if info.get("versions_found") else versions_src_str,
            "mods_count": int(info.get("mods_count", 0)),
            "worlds_count": int(info.get("worlds_count", 0)),
            "versions_count": len(info.get("versions_found") or []),
            "resourcepacks_count": int(info.get("resourcepacks_count", 0)),
            "shaderpacks_count": int(info.get("shaderpacks_count", 0)),
        })

    return discovered


def analyze_import_directory(
    source_dir: Path,
    _scan_official_profiles: bool = True,
    _exclude_child_dirs: Optional[set[str]] = None,
) -> dict:
    """
    Scan a Minecraft, Modpack, Prism/MultiMC, CurseForge, or mixed backup directory
    and detect its contents, accidental subfolder selection, non-standard layouts, and loader/MC hints.
    """
    orig_dir = Path(source_dir)
    if not _safe_exists(orig_dir) or not _safe_is_dir(orig_dir):
        return {"exists": False, "resolved_root": str(orig_dir)}

    root = orig_dir
    picked_subfolder_kind = None
    parent_candidate = None
    accidental_warning = None

    if _safe_is_dir(root / ".minecraft") and not (_safe_is_dir(root / "mods") or _safe_is_dir(root / "saves")):
        root = root / ".minecraft"
    elif _safe_is_dir(root / "minecraft") and not (_safe_is_dir(root / "mods") or _safe_is_dir(root / "saves")):
        root = root / "minecraft"
    elif _safe_is_dir(root / "overrides") and not (_safe_is_dir(root / "mods") or _safe_is_dir(root / "saves")):
        root = root / "overrides"

    folder_lower = orig_dir.name.lower()
    if _safe_is_file(orig_dir / "level.dat") and not _safe_is_dir(orig_dir / "saves"):
        picked_subfolder_kind = "single_world"
        cand = orig_dir.parent.parent if orig_dir.parent.name.lower() in ("saves", "worlds") else orig_dir.parent
        if _looks_like_mc_root_dir(cand):
            parent_candidate = str(cand)
            accidental_warning = (
                f"It looks like you picked a single world folder ('{orig_dir.name}') inside '{cand.name}'. "
                f"You can switch to '{cand.name}' to import the full Minecraft setup, or import just this world into saves/."
            )
    elif folder_lower in ("mods", "saves", "worlds", "resourcepacks", "shaderpacks", "config", "versions", "screenshots"):
        has_mc_children = any(_safe_exists(orig_dir / m) for m in ("mods", "saves", "versions", "options.txt"))
        if not has_mc_children:
            picked_subfolder_kind = "saves" if folder_lower == "worlds" else folder_lower
            if _looks_like_mc_root_dir(orig_dir.parent):
                parent_candidate = str(orig_dir.parent)
                accidental_warning = (
                    f"It looks like you selected just a '{orig_dir.name}' subfolder inside '{orig_dir.parent.name}'. "
                    f"Click 'Use Full Parent Folder' to import everything (worlds, mods & settings), or continue with only '{orig_dir.name}'."
                )

    detected_loader = None
    detected_mc = None
    detected_ram_mb = None
    _SYSTEM_PARENT_DIRS = {
        "roaming", "local", "application support", "home", "users",
        Path.home().name.lower(),
    }
    if root.name.lower() in (".minecraft", "minecraft", "overrides") and root.parent.name:
        if root.parent.name.lower() in _SYSTEM_PARENT_DIRS and root.name.lower() in (".minecraft", "minecraft"):
            suggested_name = "Official Minecraft"
        else:
            suggested_name = root.parent.name
    else:
        suggested_name = root.name
    if picked_subfolder_kind and parent_candidate:
        suggested_name = Path(parent_candidate).name

    if orig_dir.parent.name.lower() == "profiles" and _safe_is_file(orig_dir.parent.parent / "app.db"):
        mr_db = _read_modrinth_app_db_profiles(orig_dir.parent.parent)
        mr_rec = mr_db.get(orig_dir.name) or mr_db.get(orig_dir.name.lower())
        if isinstance(mr_rec, dict):
            if mr_rec.get("name"):
                suggested_name = mr_rec["name"]
            if mr_rec.get("game_version"):
                detected_mc = mr_rec["game_version"]
            if mr_rec.get("loader") and mr_rec["loader"] not in ("vanilla", "none"):
                detected_loader = mr_rec["loader"]
            if mr_rec.get("ram_mb"):
                detected_ram_mb = mr_rec["ram_mb"]

    if orig_dir.parent.name.lower() == "modpacks" and _safe_is_file(orig_dir.parent.parent / "installedPacks"):
        try:
            tp = json.loads((orig_dir.parent.parent / "installedPacks").read_text(encoding="utf-8", errors="ignore"))
            packs = tp.get("installedPacks") if isinstance(tp, dict) else None
            if isinstance(packs, dict) and orig_dir.name in packs and isinstance(packs[orig_dir.name], dict):
                p_info = packs[orig_dir.name]
                if p_info.get("name"):
                    suggested_name = str(p_info["name"]).strip()
        except Exception:
            pass
    if _safe_is_file(orig_dir / "bin" / "version.json") and not detected_mc:
        try:
            vj = json.loads((orig_dir / "bin" / "version.json").read_text(encoding="utf-8", errors="ignore"))
            vid_t = str(vj.get("id") or orig_dir.name)
            import download_mod_loaders as _dml
            ldr_t, mc_t, _ = _dml.detect_version_loader(vid_t, vj)
            if ldr_t and ldr_t != "none" and not detected_loader:
                detected_loader = str(ldr_t)
            if mc_t and not detected_mc:
                detected_mc = str(mc_t)
        except Exception:
            pass

    for base_meta in (root, orig_dir, root.parent):
        mmc_pack = base_meta / "mmc-pack.json"
        if _safe_is_file(mmc_pack) and not detected_mc:
            try:
                pack_data = json.loads(mmc_pack.read_text(encoding="utf-8", errors="ignore"))
                for comp in pack_data.get("components", []):
                    uid = str(comp.get("uid", "")).lower()
                    ver = str(comp.get("version", ""))
                    if uid == "net.minecraft":
                        detected_mc = ver
                    elif "fabric" in uid:
                        detected_loader = "fabric"
                    elif "quilt" in uid:
                        detected_loader = "quilt"
                    elif "neoforge" in uid:
                        detected_loader = "neoforge"
                    elif "forge" in uid:
                        detected_loader = "forge"
            except Exception:
                pass

        inst_cfg = base_meta / "instance.cfg"
        if inst_cfg.is_file():
            try:
                for line in inst_cfg.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("name=") and line.split("=", 1)[1].strip():
                        suggested_name = line.split("=", 1)[1].strip()
                    elif line.startswith("MaxMemAlloc="):
                        try:
                            mb_val = int(line.split("=", 1)[1].strip())
                            if mb_val >= 512:
                                detected_ram_mb = mb_val
                        except Exception:
                            pass
            except Exception:
                pass

        inst_json = base_meta / "instance.json"
        if inst_json.is_file() and not detected_mc:
            try:
                ij = json.loads(inst_json.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(ij, dict):
                    lblk = ij.get("launcher") if isinstance(ij.get("launcher"), dict) else {}
                    nm = lblk.get("name") or ij.get("name") or ij.get("title")
                    if nm:
                        suggested_name = str(nm).strip()
                    mc_val = ij.get("minecraftVersion") or lblk.get("minecraft") or ij.get("id")
                    if isinstance(mc_val, str) and "." in mc_val:
                        detected_mc = mc_val.strip()
                    mod_ldr = ij.get("modLoader") or ""
                    if not mod_ldr and isinstance(lblk.get("loaderVersion"), dict):
                        mod_ldr = lblk["loaderVersion"].get("type") or lblk["loaderVersion"].get("id") or ""
                    if mod_ldr:
                        ml_low = str(mod_ldr).lower()
                        for cand in ("neoforge", "fabric", "quilt", "forge"):
                            if cand in ml_low:
                                detected_loader = cand
                                break
                    ram_cand = lblk.get("maximumMemory") or (ij.get("javaConfig") or {}).get("maxMem")
                    if isinstance(ram_cand, (int, float)) and int(ram_cand) >= 512 and not detected_ram_mb:
                        detected_ram_mb = int(ram_cand)
            except Exception:
                pass

        cf_manifest = base_meta / "manifest.json"
        if cf_manifest.is_file() and not detected_mc:
            try:
                cf = json.loads(cf_manifest.read_text(encoding="utf-8", errors="ignore"))
                if cf.get("name"):
                    suggested_name = str(cf["name"]).strip()
                mc_blk = cf.get("minecraft") or {}
                if mc_blk.get("version"):
                    detected_mc = str(mc_blk["version"])
                for ml in mc_blk.get("modLoaders", []):
                    ml_id = str(ml.get("id", "")).lower()
                    for cand in ("neoforge", "fabric", "quilt", "forge"):
                        if cand in ml_id:
                            detected_loader = cand
                            break
            except Exception:
                pass

        mr_idx = base_meta / "modrinth.index.json"
        if mr_idx.is_file() and not detected_mc:
            try:
                mr = json.loads(mr_idx.read_text(encoding="utf-8", errors="ignore"))
                if mr.get("name"):
                    suggested_name = str(mr["name"]).strip()
                deps = mr.get("dependencies") or {}
                if deps.get("minecraft"):
                    detected_mc = str(deps["minecraft"])
                for k in ("fabric-loader", "quilt-loader", "neoforge", "forge"):
                    if k in deps:
                        detected_loader = k.replace("-loader", "")
                        break
            except Exception:
                pass

        mr_prof = base_meta / "profile.json"
        if mr_prof.is_file() and not detected_mc:
            try:
                mp = json.loads(mr_prof.read_text(encoding="utf-8", errors="ignore"))
                meta = mp.get("metadata") if isinstance(mp.get("metadata"), dict) else mp
                if meta.get("name"):
                    suggested_name = str(meta["name"]).strip()
                if meta.get("game_version"):
                    detected_mc = str(meta["game_version"]).strip()
                ldr_val = str(meta.get("loader") or "").lower()
                for cand in ("neoforge", "fabric", "quilt", "forge"):
                    if cand in ldr_val:
                        detected_loader = cand
                        break
            except Exception:
                pass

        cf_inst = base_meta / "minecraftinstance.json"
        if cf_inst.is_file() and not detected_mc:
            try:
                ci = json.loads(cf_inst.read_text(encoding="utf-8", errors="ignore"))
                if ci.get("name"):
                    suggested_name = str(ci["name"]).strip()
                if ci.get("gameVersion"):
                    detected_mc = str(ci["gameVersion"]).strip()
                bml = ci.get("baseModLoader") or {}
                bml_name = str(bml.get("name") or "").lower()
                for cand in ("neoforge", "fabric", "quilt", "forge"):
                    if cand in bml_name:
                        detected_loader = cand
                        break
                alloc = ci.get("allocatedMemory")
                if isinstance(alloc, (int, float)) and int(alloc) >= 512 and not detected_ram_mb:
                    detected_ram_mb = int(alloc)
            except Exception:
                pass

    mod_paths: list[Path] = []
    seen_mods = set()
    mods_scan_dirs = [root / "mods"] if _safe_is_dir(root / "mods") else []
    if _safe_is_dir(root / "overrides" / "mods"):
        mods_scan_dirs.append(root / "overrides" / "mods")
    if picked_subfolder_kind == "mods":
        mods_scan_dirs.append(orig_dir)
    for md in mods_scan_dirs:
        for p in _safe_iterdir(md):
            if _safe_is_file(p) and (p.suffix.lower() in (".jar", ".zip") or p.name.lower().endswith(".jar.disabled")):
                rp = _safe_resolve(p)
                if rp not in seen_mods:
                    seen_mods.add(rp)
                    mod_paths.append(p)
                    if not detected_loader and p.suffix.lower() == ".jar":
                        detected_loader = _inspect_jar_mod_hint(p)

    loose_mods: list[Path] = []
    if picked_subfolder_kind != "mods":
        for p in _safe_iterdir(root):
            if _safe_is_file(p) and p.suffix.lower() == ".jar":
                low_jar = p.name.lower()
                if "client" in low_jar or any(tok in low_jar for tok in _NON_MOD_LOOSE_JAR_TOKENS):
                    continue
                hint = _inspect_jar_mod_hint(p)
                if hint:
                    rp = _safe_resolve(p)
                    if rp not in seen_mods:
                        seen_mods.add(rp)
                        loose_mods.append(p)
                        mod_paths.append(p)
                        if not detected_loader:
                            detected_loader = hint

    raw_world_paths = _discover_worlds_in_dir(root, max_depth=2)
    if _exclude_child_dirs:
        world_paths = [
            w for w in raw_world_paths
            if not any(
                _canonical_path_key(w) == ex or _canonical_path_key(w).startswith(ex + os.sep)
                for ex in _exclude_child_dirs
            )
        ]
    else:
        world_paths = raw_world_paths
    saves_sub = Path(_safe_resolve(root / "saves")) if _safe_is_dir(root / "saves") else None
    loose_worlds = [w for w in world_paths if not saves_sub or str(w.parent) != str(saves_sub) and _safe_resolve(w.parent) != str(saves_sub)]
    is_single_world = _safe_is_file(root / "level.dat") and not _safe_exists(root / "saves")

    versions_found = []
    if _safe_is_dir(root / "versions"):
        for d in _safe_iterdir(root / "versions"):
            if _safe_is_dir(d) and _safe_is_file(d / f"{d.name}.json"):
                versions_found.append(d.name)
            elif _safe_is_file(d) and d.suffix.lower() == ".json" and _is_valid_flat_version_json(d):
                versions_found.append(d.stem)

    resourcepacks = [
        p for p in (_safe_iterdir(root / "resourcepacks") if _safe_is_dir(root / "resourcepacks") else [])
        if not p.name.startswith(".") and p.name.lower() not in _OS_JUNK_FILENAMES
    ]
    shaderpacks = [
        p for p in (_safe_iterdir(root / "shaderpacks") if _safe_is_dir(root / "shaderpacks") else [])
        if not p.name.startswith(".") and p.name.lower() not in _OS_JUNK_FILENAMES
    ]
    screenshots = [
        p for p in (_safe_iterdir(root / "screenshots") if _safe_is_dir(root / "screenshots") else [])
        if _safe_is_file(p) and p.name.lower() not in _OS_JUNK_FILENAMES
    ]

    has_nonstandard_layout = bool(
        (loose_worlds and not is_single_world and not _safe_is_dir(root / "saves"))
        or loose_mods
        or _safe_is_dir(root / "overrides")
    )

    official_profiles: list[dict] = []
    if _scan_official_profiles:
        if (
            _safe_is_file(root / "launcher_profiles.json")
            or _safe_is_file(root / "launcher_profiles_microsoft_store.json")
            or _safe_is_dir(root / "instances")
            or _safe_is_dir(root / "profiles")
        ):
            official_profiles = parse_official_launcher_profiles(root)
        elif not any(_safe_is_dir(root / m) for m in ("mods", "saves", "versions", "resourcepacks", "shaderpacks")):
            cand_app = "Custom Launcher"
            low_path = str(root).lower()
            for tok, lbl in (
                ("modrinth", "Modrinth App"),
                ("theseus", "Modrinth App"),
                ("curseforge", "CurseForge"),
                ("prism", "Prism Launcher"),
                ("polymc", "PolyMC"),
                ("multimc", "MultiMC"),
                ("atlauncher", "ATLauncher"),
                ("gdlauncher", "GDLauncher"),
                (".technic", "Technic Launcher"),
            ):
                if tok in low_path:
                    cand_app = lbl
                    break
            multi = discover_external_installations(custom_sources=[(cand_app, "instances", root)])
            if multi:
                official_profiles = multi
                if len(multi) == 1 and multi[0].get("name"):
                    suggested_name = multi[0]["name"]
        if not detected_loader:
            for op in official_profiles:
                if op.get("loader") and op["loader"] != "none":
                    detected_loader = op["loader"]
                    if not detected_mc and op.get("mc_version"):
                        detected_mc = op["mc_version"]
                    break
        if not detected_mc:
            for op in official_profiles:
                if op.get("mc_version"):
                    detected_mc = op["mc_version"]
                    break

    has_multiple_official_dirs = bool(
        len(official_profiles) > 1 or any(not op.get("is_root") for op in official_profiles)
    )

    return {
        "exists": True,
        "resolved_root": str(root),
        "orig_dir": str(orig_dir),
        "suggested_name": suggested_name or "Imported Profile",
        "detected_loader": detected_loader or "none",
        "detected_mc_version": detected_mc,
        "picked_subfolder_kind": picked_subfolder_kind,
        "parent_candidate": parent_candidate,
        "accidental_warning": accidental_warning,
        "has_nonstandard_layout": has_nonstandard_layout,
        "mods_count": len(mod_paths),
        "loose_mods_count": len(loose_mods),
        "mod_paths": [str(p) for p in mod_paths],
        "worlds_count": len(world_paths),
        "loose_worlds_count": len(loose_worlds),
        "world_paths": [str(w) for w in world_paths],
        "versions_found": sorted(set(versions_found)),
        "resourcepacks_count": len(resourcepacks),
        "shaderpacks_count": len(shaderpacks),
        "screenshots_count": len(screenshots),
        "has_config": _safe_is_dir(root / "config") or _safe_is_dir(root / "overrides" / "config"),
        "has_options_txt": _safe_is_file(root / "options.txt"),
        "has_servers_dat": _safe_is_file(root / "servers.dat"),
        "is_single_world": is_single_world,
        "official_profiles": official_profiles,
        "has_multiple_official_dirs": has_multiple_official_dirs,
        "ram_mb": detected_ram_mb,
    }


def _copy_merge_tree(src: Path, dst: Path) -> None:
    if src.is_dir():
        dst.mkdir(parents=True, exist_ok=True)
        for item in src.iterdir():
            _copy_merge_tree(item, dst / item.name)
    elif src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            shutil.copy2(str(src), str(dst))


def import_worlds_to_profile(sources: list, profile_name: str, as_links: bool = False) -> list[str]:
    """
    Import worlds from any list of world folders, saves/ folders, custom backup folders, or .zip archives.
    Cleanly organizes discovered `level.dat` worlds into `get_dir("saves", profile_name=profile_name)`.
    """
    saves_dir = runtime_get_dir("saves", profile_name=profile_name)
    saves_dir.mkdir(parents=True, exist_ok=True)
    imported_names: list[str] = []

    u = _active_utils()
    link_fn = u.link_profile_subfolder if (u is not None and hasattr(u, "link_profile_subfolder")) else link_profile_subfolder

    def _next_dest(w_name: str) -> Path:
        cand = saves_dir / w_name
        if not cand.exists():
            return cand
        idx = 2
        while (saves_dir / f"{w_name}_{idx}").exists():
            idx += 1
        return saves_dir / f"{w_name}_{idx}"

    for raw_src in sources:
        sp = Path(raw_src)
        if sp.is_file() and sp.suffix.lower() == ".zip":
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as ztd:
                try:
                    with zipfile.ZipFile(sp, "r") as zf:
                        zf.extractall(ztd)
                    for w_dir in _discover_worlds_in_dir(Path(ztd), max_depth=3):
                        w_name = sp.stem if w_dir == Path(ztd) else w_dir.name
                        dest = _next_dest(w_name)
                        shutil.copytree(str(w_dir), str(dest))
                        imported_names.append(dest.name)
                except Exception:
                    pass
        elif sp.is_dir():
            for w_dir in _discover_worlds_in_dir(sp, max_depth=2):
                dest = _next_dest(w_dir.name)
                if as_links:
                    ok, _ = link_fn(dest, w_dir)
                    if ok:
                        imported_names.append(dest.name)
                else:
                    shutil.copytree(str(w_dir), str(dest))
                    imported_names.append(dest.name)
    return imported_names


def import_profile_from_directory(
    source_dir: Path,
    profile_name: str,
    mode: str = "organize",
    share_versions: bool = True,
    single_version_only: bool = False,
    link_saves_from: str = None,
    auto_sort_loose: bool = True,
    preferred_loader: str = None,
    preferred_version: str = None,
    set_active: bool = True,
    ram_mb: int = None,
    include_mods: bool = True,
    include_worlds: bool = True,
    include_resourcepacks: bool = True,
    include_shaderpacks: bool = True,
    include_config: bool = True,
    include_versions: bool = True,
    versions_source_dir: Optional[Path] = None,
) -> dict:
    """
    Create or import a launcher profile from `source_dir`:
    - mode='organize': copies & auto-sorts files cleanly into `minecraft_downloads/profiles/<slug>/`
    - mode='in_place': points profile directly at the resolved directory (optionally sorting loose files inside it)
    """
    info = analyze_import_directory(source_dir)
    if not info.get("exists"):
        raise FileNotFoundError(f"Directory does not exist: {source_dir}")

    src_root = Path(info["resolved_root"])
    p_name = (profile_name or info.get("suggested_name") or "Imported").strip()
    slug = safe_profile_folder_name(p_name)

    copied_items = 0
    if mode == "organize":
        rel_base = f"minecraft_downloads/profiles/{slug}"
        target_base = runtime_root_dir() / rel_base
        target_base.mkdir(parents=True, exist_ok=True)

        folders_map = []
        if include_mods:
            folders_map.append("mods")
        if include_config:
            folders_map.append("config")
        if include_resourcepacks:
            folders_map.append("resourcepacks")
        if include_shaderpacks:
            folders_map.append("shaderpacks")
        folders_map.append("screenshots")
        if include_worlds and not link_saves_from:
            folders_map.append("saves")
        if include_versions and not share_versions:
            if (src_root / "versions").is_dir():
                folders_map.append("versions")
            elif versions_source_dir and Path(versions_source_dir).is_dir() and preferred_version:
                vsrc = Path(versions_source_dir)
                v_dst_root = target_base / "versions"
                vids_to_copy = [preferred_version]
                seen_vids = {preferred_version}
                q_vids = [preferred_version]
                while q_vids:
                    cvid = q_vids.pop(0)
                    for jp in (vsrc / cvid / f"{cvid}.json", vsrc / f"{cvid}.json"):
                        if jp.is_file():
                            try:
                                vdata = json.loads(jp.read_text(encoding="utf-8", errors="ignore"))
                                for k in ("inheritsFrom", "jar"):
                                    pval = str((vdata or {}).get(k) or "").strip()
                                    if pval and pval not in seen_vids:
                                        seen_vids.add(pval)
                                        vids_to_copy.append(pval)
                                        q_vids.append(pval)
                            except Exception:
                                pass
                            break
                for vid in vids_to_copy:
                    cand_dir = vsrc / vid
                    if cand_dir.is_dir():
                        _copy_merge_tree(cand_dir, v_dst_root / vid)
                        copied_items += 1
                    for ext in (".json", ".jar", "-client.jar"):
                        fp = vsrc / f"{vid}{ext}"
                        if fp.is_file() and not (v_dst_root / fp.name).exists():
                            v_dst_root.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(str(fp), str(v_dst_root / fp.name))
                            copied_items += 1

        for sub in folders_map:
            for base_cand in (src_root, src_root / "overrides"):
                src_sub = base_cand / sub
                if src_sub.is_dir():
                    _copy_merge_tree(src_sub, target_base / sub)
                    copied_items += 1

        if include_worlds and not link_saves_from:
            saves_dest = target_base / "saves"
            saves_dest.mkdir(parents=True, exist_ok=True)
            for wp_str in info.get("world_paths") or []:
                wp = Path(wp_str)
                if wp.is_dir():
                    dest_w = saves_dest / wp.name
                    if not dest_w.exists():
                        _copy_merge_tree(wp, dest_w)
                        copied_items += 1

        if include_mods and auto_sort_loose:
            (target_base / "mods").mkdir(parents=True, exist_ok=True)
            for mp_str in info.get("mod_paths") or []:
                mp = Path(mp_str)
                if mp.is_file():
                    dest = target_base / "mods" / mp.name
                    if not dest.exists():
                        shutil.copy2(str(mp), str(dest))
                        copied_items += 1

        if include_config:
            for base_cand in (src_root, src_root / "overrides"):
                for fname in ("options.txt", "servers.dat"):
                    fp = base_cand / fname
                    if fp.is_file() and not (target_base / fname).exists():
                        shutil.copy2(str(fp), str(target_base / fname))
                        copied_items += 1

        base_cfg_val = rel_base
    else:
        target_base = src_root
        target_base.mkdir(parents=True, exist_ok=True)
        if auto_sort_loose and not info.get("is_single_world"):
            for p in list(target_base.iterdir()):
                if p.is_file() and p.suffix.lower() == ".jar":
                    low_jar = p.name.lower()
                    if "client" in low_jar or any(tok in low_jar for tok in _NON_MOD_LOOSE_JAR_TOKENS):
                        continue
                    hint = _inspect_jar_mod_hint(p)
                    if hint:
                        (target_base / "mods").mkdir(parents=True, exist_ok=True)
                        dest = target_base / "mods" / p.name
                        if not dest.exists():
                            shutil.move(str(p), str(dest))
                            copied_items += 1
                elif p.is_dir() and (p / "level.dat").exists():
                    (target_base / "saves").mkdir(parents=True, exist_ok=True)
                    dest = target_base / "saves" / p.name
                    if not dest.exists():
                        shutil.move(str(p), str(dest))
                        copied_items += 1
        base_cfg_val = str(target_base.resolve()).replace("\\", "/")

    link_mode = "profile" if link_saves_from else "isolated"
    entry = build_profile_dirs(
        p_name,
        base_dir=base_cfg_val,
        isolate_versions=(not bool(share_versions)) or bool(single_version_only),
        single_version_only=bool(single_version_only),
        link_saves_mode=link_mode,
        link_saves_profile=link_saves_from,
        preferred_loader=preferred_loader or info.get("detected_loader"),
        preferred_version=preferred_version or (info["versions_found"][0] if info.get("versions_found") else None),
        ram_mb=ram_mb if ram_mb is not None else info.get("ram_mb"),
    )

    config = runtime_load_config()
    profiles = config.get("profiles") or {}
    if not isinstance(profiles, dict):
        profiles = {}
    profiles[p_name] = entry
    config["profiles"] = profiles
    if set_active:
        config["active_profile"] = p_name
    runtime_save_config(config)

    u = _active_utils()
    link_fn = u.ensure_profile_links if (u is not None and hasattr(u, "ensure_profile_links")) else ensure_profile_links
    link_msgs = link_fn(p_name)
    return {
        "profile_name": p_name,
        "entry": entry,
        "analysis": info,
        "copied_items": copied_items,
        "link_messages": link_msgs,
    }


def discover_external_installations(custom_sources: Optional[list[tuple[str, str, Path]]] = None) -> list[dict]:
    """
    Auto-detect existing Minecraft installations/instances from Official Launcher,
    CurseForge, Modrinth App, and Prism/MultiMC so new users can import in 1 click.
    """
    sources: list[tuple[str, str, Path]] = []
    if custom_sources is not None:
        sources.extend(custom_sources)
    else:
        home = Path.home()
        appdata = Path(os.environ.get("APPDATA", "")) if os.environ.get("APPDATA") else None
        localappdata = Path(os.environ.get("LOCALAPPDATA", "")) if os.environ.get("LOCALAPPDATA") else None
        if sys.platform == "win32":
            if appdata:
                sources.extend([
                    ("Official Minecraft Launcher", "root", appdata / ".minecraft"),
                    ("Modrinth App", "instances", appdata / "ModrinthApp" / "profiles"),
                    ("Modrinth App", "instances", appdata / "com.modrinth.theseus" / "profiles"),
                    ("Prism Launcher", "instances", appdata / "PrismLauncher" / "instances"),
                    ("PolyMC", "instances", appdata / "PolyMC" / "instances"),
                    ("MultiMC", "instances", appdata / "MultiMC" / "instances"),
                    ("ATLauncher", "instances", appdata / "ATLauncher" / "Instances"),
                    ("GDLauncher", "instances", appdata / "gdlauncher_carbon" / "data" / "instances"),
                    ("GDLauncher", "instances", appdata / "gdlauncher_next" / "instances"),
                    ("GDLauncher", "instances", appdata / "gdlauncher" / "instances"),
                    ("Technic Launcher", "instances", appdata / ".technic" / "modpacks"),
                ])
            if localappdata:
                sources.extend([
                    ("Official Minecraft Launcher", "root", localappdata / "Packages" / "Microsoft.4297127D64EC6_8wekyb3d8bbwe" / "LocalCache" / "Local" / ".minecraft"),
                    ("Prism Launcher", "instances", localappdata / "Programs" / "PrismLauncher" / "instances"),
                ])
            sources.extend([
                ("CurseForge", "instances", home / "curseforge" / "minecraft" / "Instances"),
                ("CurseForge", "instances", home / "Documents" / "curseforge" / "minecraft" / "Instances"),
                ("CurseForge", "instances", home / "OneDrive" / "Documents" / "curseforge" / "minecraft" / "Instances"),
            ])
        elif sys.platform == "darwin":
            app_sup = home / "Library" / "Application Support"
            sources.extend([
                ("Official Minecraft Launcher", "root", app_sup / "minecraft"),
                ("CurseForge", "instances", home / "Documents" / "curseforge" / "minecraft" / "Instances"),
                ("CurseForge", "instances", app_sup / "curseforge" / "minecraft" / "Instances"),
                ("Modrinth App", "instances", app_sup / "ModrinthApp" / "profiles"),
                ("Modrinth App", "instances", app_sup / "com.modrinth.theseus" / "profiles"),
                ("Prism Launcher", "instances", app_sup / "PrismLauncher" / "instances"),
                ("PolyMC", "instances", app_sup / "PolyMC" / "instances"),
                ("MultiMC", "instances", app_sup / "MultiMC" / "instances"),
                ("MultiMC", "instances", Path("/Applications/MultiMC.app/Data/instances")),
                ("ATLauncher", "instances", app_sup / "ATLauncher" / "Instances"),
                ("GDLauncher", "instances", app_sup / "gdlauncher_carbon" / "data" / "instances"),
                ("Technic Launcher", "instances", app_sup / "technic" / "modpacks"),
            ])
        else:
            sources.extend([
                ("Official Minecraft Launcher", "root", home / ".minecraft"),
                ("Modrinth App", "instances", home / ".config" / "ModrinthApp" / "profiles"),
                ("Modrinth App", "instances", home / ".local" / "share" / "ModrinthApp" / "profiles"),
                ("Modrinth App", "instances", home / ".config" / "com.modrinth.theseus" / "profiles"),
                ("Prism Launcher", "instances", home / ".local" / "share" / "PrismLauncher" / "instances"),
                ("Prism Launcher", "instances", home / ".var" / "app" / "org.prismlauncher.PrismLauncher" / "data" / "PrismLauncher" / "instances"),
                ("PolyMC", "instances", home / ".local" / "share" / "PolyMC" / "instances"),
                ("MultiMC", "instances", home / ".local" / "share" / "MultiMC" / "instances"),
                ("ATLauncher", "instances", home / ".local" / "share" / "ATLauncher" / "Instances"),
                ("ATLauncher", "instances", home / ".atlauncher" / "Instances"),
                ("GDLauncher", "instances", home / ".local" / "share" / "gdlauncher_carbon" / "data" / "instances"),
                ("Technic Launcher", "instances", home / ".technic" / "modpacks"),
            ])

    found: list[dict] = []
    seen_paths: set[str] = set()
    if custom_sources is None:
        # Never auto-detect FastMCL's own runtime root, shared downloads dir, or already-configured FastMCL profile dirs.
        try:
            rt_root = runtime_root_dir()
            seen_paths.add(_canonical_path_key(rt_root))
            seen_paths.add(_canonical_path_key(rt_root / "minecraft_downloads"))
            cfg = runtime_load_config()
            for p_entry in ((cfg.get("profiles") or {}).values() if isinstance(cfg, dict) else ()):
                if isinstance(p_entry, dict) and p_entry.get("base_dir"):
                    bp = Path(str(p_entry["base_dir"]))
                    if not bp.is_absolute():
                        bp = rt_root / bp
                    seen_paths.add(_canonical_path_key(bp))
        except Exception:
            pass

    _INSTANCE_META_MARKERS = (
        "minecraftinstance.json",
        "manifest.json",
        "modrinth.index.json",
        "profile.json",
        "instance.cfg",
        "mmc-pack.json",
        "instance.json",
        "bin/version.json",
    )

    def _inspect_candidate(source_app: str, path: Path, fallback_name: str, is_instance_child: bool = False):
        try:
            if not _safe_is_dir(path):
                return
            resolved = _safe_resolve(path)
            ckey = _canonical_path_key(path)
            if ckey in seen_paths:
                return
            info = analyze_import_directory(path, _scan_official_profiles=not is_instance_child)
            if not info.get("exists"):
                return
            res_root = Path(info["resolved_root"])
            res_key = _canonical_path_key(res_root)
            if res_key in seen_paths:
                return
            has_instance_meta = any(
                _safe_is_file(path / m) or _safe_is_file(res_root / m)
                for m in _INSTANCE_META_MARKERS
            )
            has_playable_data = any([
                info.get("mods_count", 0) > 0,
                info.get("worlds_count", 0) > 0,
                len(info.get("versions_found") or []) > 0,
                info.get("resourcepacks_count", 0) > 0,
                info.get("shaderpacks_count", 0) > 0,
            ])
            has_content = has_playable_data or (is_instance_child and has_instance_meta)
            if not has_content:
                return
            seen_paths.add(ckey)
            seen_paths.add(res_key)
            name = fallback_name if fallback_name else (info.get("suggested_name") or path.name)
            if source_app != "Official Minecraft Launcher" and info.get("suggested_name"):
                name = info["suggested_name"]
            found.append({
                "source_app": source_app,
                "name": name,
                "path": resolved,
                "loader": info.get("detected_loader") or "none",
                "mc_version": info.get("detected_mc_version") or "",
                "mods_count": int(info.get("mods_count", 0)),
                "worlds_count": int(info.get("worlds_count", 0)),
                "versions_count": len(info.get("versions_found") or []),
                "resourcepacks_count": int(info.get("resourcepacks_count", 0)),
                "shaderpacks_count": int(info.get("shaderpacks_count", 0)),
                "ram_mb": info.get("ram_mb"),
            })
        except Exception:
            pass

    for source_app, kind, base_p in sources:
        if not base_p or not _safe_is_dir(base_p):
            continue
        try:
            if kind == "root":
                official_entries = parse_official_launcher_profiles(base_p)
                for oe in official_entries:
                    res_p = oe.get("path")
                    if res_p:
                        ckey = _canonical_path_key(res_p)
                        if ckey not in seen_paths:
                            seen_paths.add(ckey)
                            found.append(oe)
            else:
                for child in _safe_iterdir(base_p):
                    low_c = child.name.lower()
                    if (
                        _safe_is_dir(child)
                        and not child.name.startswith(".")
                        and low_c not in _NON_INSTANCE_SUBDIR_NAMES
                        and not low_c.startswith(("_", "."))
                    ):
                        _inspect_candidate(source_app, child, child.name, is_instance_child=True)
        except Exception:
            pass
    return found


def main() -> int:
    import argparse

    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="FastMCL External Launcher Auto-Detection & Profile Importer",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python backend/importers.py --detect
  python backend/importers.py --scan "C:\\Users\\Name\\AppData\\Roaming\\.minecraft"
  python backend/importers.py --import "C:\\path\\to\\modpack" --name "Modpack"
""",
    )
    parser.add_argument("--detect", action="store_true", help="Auto-detect installed launchers & instances (default)")
    parser.add_argument("--scan", metavar="DIR", help="Analyze a folder for worlds, mods, versions, and loader hints")
    parser.add_argument("--import", dest="import_dir", metavar="DIR", help="Import a folder into a launcher profile")
    parser.add_argument("--name", help="Target profile name for --import")
    parser.add_argument("--mode", choices=("organize", "in_place"), default="organize", help="Import copy/link strategy")
    parser.add_argument("--isolated", action="store_true", help="Isolate versions/ inside the imported profile")
    parser.add_argument("--single-version", action="store_true", help="Single version only for imported profile")
    parser.add_argument("--link-saves-from", help="Link saves/ from an existing profile")
    parser.add_argument("--import-worlds", nargs="+", metavar="SRC", help="Import world folders or .zip files into --profile")
    parser.add_argument("--profile", default="Default", help="Target profile for --import-worlds")
    parser.add_argument("--link", action="store_true", help="Link worlds instead of copying when using --import-worlds")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    if args.scan:
        info = analyze_import_directory(Path(args.scan))
        print(json.dumps(info, indent=2))
        return 0 if info.get("exists") else 1

    if args.import_dir:
        res = import_profile_from_directory(
            Path(args.import_dir),
            profile_name=args.name or "",
            mode=args.mode,
            share_versions=not (args.isolated or args.single_version),
            single_version_only=args.single_version,
            link_saves_from=args.link_saves_from,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.import_worlds:
        imported = import_worlds_to_profile(args.import_worlds, profile_name=args.profile, as_links=args.link)
        if args.json:
            print(json.dumps({"profile": args.profile, "imported_worlds": imported}, indent=2))
        else:
            print(f"Imported {len(imported)} world(s) into '{args.profile}': {', '.join(imported) or 'none'}")
        return 0

    # Default: --detect
    found = discover_external_installations()
    if args.json:
        print(json.dumps(found, indent=2))
    else:
        print(f"Detected {len(found)} external Minecraft installation(s):")
        for item in found:
            ldr = item.get("loader") or "none"
            mc = item.get("mc_version") or "?"
            print(
                f"  [{item.get('source_app')}] {item.get('name')} | {ldr} ({mc}) | "
                f"mods={item.get('mods_count', 0)}, worlds={item.get('worlds_count', 0)} | {item.get('path')}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
