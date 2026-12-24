from __future__ import annotations

import json
import os
import shutil
import stat
import sys
from pathlib import Path
import time

_pkg_dir = Path(__file__).resolve().parent
_root_dir = _pkg_dir.parent if _pkg_dir.name == "backend" else _pkg_dir
for _p in [str(_pkg_dir), str(_root_dir)]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

from utils import (
    ROOT_DIR,
    collect_version_parent_ids,
    get_active_profile_id,
    get_dir,
    get_download_dir,
    get_downloaded_versions,
    get_hidden_dependency_versions,
    is_allowed_by_rules,
    load_accounts,
    load_launcher_config,
    save_launcher_config,
)


def _on_rm_error(func, path, exc_info):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception:
        pass


def _safe_unlink(file_path: Path):
    try:
        os.chmod(file_path, stat.S_IWRITE)
    except Exception:
        pass
    try:
        file_path.unlink()
    except Exception:
        pass


def _expand_dir_for_deletion(dir_path: Path, files_out: list, dirs_out: list, progress_callback=None, last_emit_ref=None):
    """Walk a directory bottom-up and append all files and subdirectories to files_out and dirs_out."""
    for root, dirs, files in os.walk(dir_path, topdown=False):
        root_p = Path(root)
        for fname in files:
            files_out.append((fname, root_p / fname))
            if progress_callback and last_emit_ref is not None:
                now = time.monotonic()
                if (now - last_emit_ref[0]) >= 0.04:
                    progress_callback(-1, f"Indexing unused files... ({len(files_out) + len(dirs_out)} items to delete)")
                    last_emit_ref[0] = now
        dirs_out.append((root_p.name, root_p))


def _maven_rel_path(coords: str) -> str | None:
    clean = str(coords or "").strip()
    if not clean:
        return None
    ext = "jar"
    if "@" in clean:
        clean, ext = clean.rsplit("@", 1)
    parts = clean.split(":")
    if len(parts) < 3:
        return None
    grp, art, ver = parts[0], parts[1], parts[2]
    cls = parts[3] if len(parts) >= 4 else ""
    fname = f"{art}-{ver}-{cls}.{ext}" if cls else f"{art}-{ver}.{ext}"
    return f"{grp.replace('.', '/')}/{art}/{ver}/{fname}"


def _read_raw_version_json(v_id: str, search_dirs: list[Path]) -> dict | None:
    for sd in search_dirs:
        for jp in (sd / v_id / f"{v_id}.json", sd / f"{v_id}.json"):
            if jp.is_file():
                try:
                    data = json.loads(jp.read_text(encoding="utf-8", errors="ignore"))
                    if isinstance(data, dict):
                        return data
                except Exception:
                    pass
    return None


def _load_version_chain_local(v_id: str, search_dirs: list[Path]) -> list[dict]:
    """Return [root_parent, ..., child] raw JSON dicts from local disk without network calls."""
    chain: list[dict] = []
    seen: set[str] = set()
    cur = str(v_id or "").strip()
    while cur and cur not in seen:
        seen.add(cur)
        raw = _read_raw_version_json(cur, search_dirs)
        if not raw:
            break
        chain.append(raw)
        parent = str(raw.get("inheritsFrom") or "").strip()
        if not parent or parent == cur:
            break
        cur = parent
    chain.reverse()
    return chain


def _extract_modloader_runtime_refs(
    chain: list[dict],
    libs_dir: Path,
    used_libraries: set[str],
    used_lib_prefixes: set[str],
):
    """Preserve libraries, -javaagent JARs, JVM module paths, and Forge/NeoForge FML outputs."""
    fml_vals: dict[str, str] = {}
    libs_dir_norm = str(libs_dir.resolve()).replace("\\", "/").rstrip("/").lower()

    def _add_path_token(raw_tok: str):
        tok = str(raw_tok or "").strip().strip('"').strip("'")
        if not tok:
            return
        tok_norm = tok.replace("\\", "/")
        for var in ("${library_directory}", "${libraries_directory}"):
            if var in tok_norm:
                rel = tok_norm.split(var, 1)[1].lstrip("/")
                if rel:
                    used_libraries.add(rel)
                return
        tok_low = tok_norm.lower()
        if tok_low.startswith(libs_dir_norm + "/"):
            used_libraries.add(tok_norm[len(libs_dir_norm) + 1:])
            return
        if "/libraries/" in tok_low:
            used_libraries.add(tok_norm[tok_low.index("/libraries/") + len("/libraries/"):])

    for node in chain:
        # 1. Version JSON libraries (including classifiers and @ext)
        for lib in (node.get("libraries") or []):
            if not isinstance(lib, dict):
                continue
            if not is_allowed_by_rules(lib.get("rules", [])):
                continue

            downloads_node = lib.get("downloads") or {}
            artifact = downloads_node.get("artifact") or {}
            path_str = artifact.get("path") if isinstance(artifact, dict) else None
            if path_str:
                rel_p = str(Path(path_str).as_posix())
                used_libraries.add(rel_p)
                if any(tok in rel_p for tok in ("net/minecraftforge/forge/", "net/neoforged/neoforge/", "net/neoforged/forge/", "net/minecraft/client/")):
                    used_lib_prefixes.add(rel_p.rsplit("/", 1)[0] + "/")

            classifiers = downloads_node.get("classifiers") or {}
            if isinstance(classifiers, dict):
                for cls_artifact in classifiers.values():
                    if isinstance(cls_artifact, dict) and cls_artifact.get("path"):
                        used_libraries.add(str(Path(cls_artifact["path"]).as_posix()))

            if not path_str and lib.get("name"):
                rel_p = _maven_rel_path(lib["name"])
                if rel_p:
                    used_libraries.add(rel_p)
                    if any(tok in rel_p for tok in ("net/minecraftforge/forge/", "net/neoforged/neoforge/", "net/neoforged/forge/", "net/minecraft/client/")):
                        used_lib_prefixes.add(rel_p.rsplit("/", 1)[0] + "/")

        # 2. JVM & Game arguments (-javaagent:, -p / --module-path, --fml.*)
        args_node = node.get("arguments")
        jvm_items: list[str] = []
        game_items: list[str] = []
        if isinstance(args_node, dict):
            for entry in (args_node.get("jvm") or []):
                if isinstance(entry, str):
                    jvm_items.append(entry)
                elif isinstance(entry, dict) and "value" in entry and is_allowed_by_rules(entry.get("rules", [])):
                    val = entry.get("value")
                    if isinstance(val, list):
                        jvm_items.extend(str(x) for x in val)
                    elif isinstance(val, str):
                        jvm_items.append(val)
            for entry in (args_node.get("game") or []):
                if isinstance(entry, str):
                    game_items.append(entry)
                elif isinstance(entry, dict) and "value" in entry and is_allowed_by_rules(entry.get("rules", [])):
                    val = entry.get("value")
                    if isinstance(val, list):
                        game_items.extend(str(x) for x in val)
                    elif isinstance(val, str):
                        game_items.append(val)
        elif isinstance(node.get("minecraftArguments"), str):
            game_items.extend(node["minecraftArguments"].split())

        for i, arg in enumerate(jvm_items):
            if arg.startswith("-javaagent:"):
                agent_spec = arg[len("-javaagent:"):]
                # Trim optional '=args' after .jar/.zip
                jar_idx = agent_spec.lower().find(".jar=")
                if jar_idx >= 0:
                    agent_spec = agent_spec[: jar_idx + 4]
                elif "=" in agent_spec and not Path(agent_spec).exists():
                    agent_spec = agent_spec.split("=", 1)[0]
                _add_path_token(agent_spec)
            elif "${library_directory}/" in arg or "${libraries_directory}/" in arg:
                cleaned = arg.replace("${classpath_separator}", os.pathsep)
                for seg in cleaned.split(os.pathsep):
                    if "${library_directory}" in seg or "${libraries_directory}" in seg:
                        _add_path_token(seg)

        for i, arg in enumerate(game_items):
            if arg.startswith("--fml.") and i + 1 < len(game_items):
                fml_vals[arg[len("--fml."):]] = str(game_items[i + 1]).strip()

    mc_v = fml_vals.get("mcVersion", "")
    mcp_v = fml_vals.get("mcpVersion", "") or fml_vals.get("neoFormVersion", "")
    forge_v = fml_vals.get("forgeVersion", "")
    nf_v = fml_vals.get("neoForgeVersion", "")
    forge_grp = fml_vals.get("forgeGroup", "net.minecraftforge").replace(".", "/")
    if mc_v and mcp_v:
        used_lib_prefixes.add(f"net/minecraft/client/{mc_v}-{mcp_v}/")
        used_lib_prefixes.add(f"de/oceanlabs/mcp/mcp_config/{mc_v}-{mcp_v}/")
        used_lib_prefixes.add(f"net/neoforged/neoform/{mc_v}-{mcp_v}/")
    elif mc_v and (forge_v or nf_v):
        used_lib_prefixes.add(f"net/minecraft/client/{mc_v}-")
        used_lib_prefixes.add(f"de/oceanlabs/mcp/mcp_config/{mc_v}-")
        used_lib_prefixes.add(f"net/neoforged/neoform/{mc_v}-")
    if mc_v and forge_v:
        used_lib_prefixes.add(f"{forge_grp}/forge/{mc_v}-{forge_v}/")
    if nf_v:
        used_lib_prefixes.add(f"net/neoforged/neoforge/{nf_v}/")
        if mc_v:
            used_lib_prefixes.add(f"net/neoforged/forge/{mc_v}-{nf_v}/")


def _clean_launcher_cache(log_callback=print):
    """Remove orphaned profile folders and obsolete token files from the .cache folder."""
    import re
    cache_root = ROOT_DIR / ".cache"
    if not cache_root.is_dir():
        return
    try:
        known = set((load_accounts() or {}).get("profiles", {}).keys())
    except Exception:
        return  # cannot tell which profiles are valid; delete nothing
    try:
        known.add(get_active_profile_id())
    except Exception:
        pass
    uuid_re = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
    week_ago = time.time() - 7 * 86400
    for entry in list(cache_root.iterdir()):
        try:
            if entry.is_dir() and uuid_re.match(entry.name) and entry.name not in known:
                if entry.stat().st_mtime < week_ago:
                    log_callback(f"[Garbage Collection] Removing orphaned profile cache: {entry.name}")
                    shutil.rmtree(entry, onerror=_on_rm_error)
            elif entry.is_file() and entry.name == "wam_tokens.json":
                log_callback("[Garbage Collection] Removing obsolete wam_tokens.json")
                _safe_unlink(entry)
        except Exception:
            pass


def perform_garbage_collection(log_callback=print, progress_callback=None, active_versions_in_use=None):
    _clean_launcher_cache(log_callback)

    base_dir = get_dir("base")
    versions_dir = get_dir("versions")
    assets_dir = get_dir("assets")
    indexes_dir = get_dir("indexes")
    java_dir = get_dir("java")
    libs_dir = get_dir("libraries")

    used_asset_indexes = set()
    used_asset_objects = set()
    used_asset_names = set()
    used_java_components = set()
    used_libraries = set()
    needs_legacy_resources = False

    if progress_callback:
        progress_callback(-1, "Indexing installed versions and dependencies...")

    def _safe_res(p: Path) -> str:
        try:
            return str(p.resolve()).lower()
        except Exception:
            return str(p).lower()

    v_dir_key = _safe_res(versions_dir)
    libs_dir_key = _safe_res(libs_dir)
    assets_dir_key = _safe_res(assets_dir)
    indexes_dir_key = _safe_res(indexes_dir)
    java_dir_key = _safe_res(java_dir)

    raw_downloaded_current = set(get_downloaded_versions())
    hidden_deps_current = get_hidden_dependency_versions(downloaded_versions=raw_downloaded_current)
    user_installed_current = raw_downloaded_current - hidden_deps_current

    # Include kept versions from sibling profiles that share versions/, libraries/, assets/, or java/
    profiles_cfg = (load_launcher_config() or {}).get("profiles") or {}
    kept_versions_in_vdir: set[str] = set()
    version_sources: list[tuple[set[str], list[Path], bool, bool, bool]] = []

    if isinstance(profiles_cfg, dict) and profiles_cfg:
        for pname in profiles_cfg.keys():
            try:
                p_vdir = get_dir("versions", profile_name=pname)
                p_bdir = get_dir("base", profile_name=pname)
                p_libs = get_dir("libraries", profile_name=pname)
                p_assets = get_dir("assets", profile_name=pname)
                p_indexes = get_dir("indexes", profile_name=pname)
                p_java = get_dir("java", profile_name=pname)
            except Exception:
                continue

            shares_v = (_safe_res(p_vdir) == v_dir_key)
            shares_libs = (_safe_res(p_libs) == libs_dir_key)
            shares_assets = (_safe_res(p_assets) == assets_dir_key or _safe_res(p_indexes) == indexes_dir_key)
            shares_java = (_safe_res(p_java) == java_dir_key)
            if not (shares_v or shares_libs or shares_assets or shares_java):
                continue

            p_raw = set(get_downloaded_versions(profile_name=pname))
            p_hidden = get_hidden_dependency_versions(profile_name=pname, downloaded_versions=p_raw)
            p_user = p_raw - p_hidden
            p_kept = set(p_user)
            for uv in p_user:
                p_kept |= (collect_version_parent_ids(uv, profile_name=pname) & p_raw)
            if shares_v:
                kept_versions_in_vdir |= p_kept

            p_search = [d for d in (p_vdir, p_bdir / "versions") if d.exists()]
            if p_kept and p_search:
                version_sources.append((p_kept, p_search, shares_libs, shares_assets, shares_java))

    # Fallback / mocked-get_dir compatibility: ensure current active profile versions are always protected
    active_use_set = {str(v).strip() for v in (active_versions_in_use or []) if str(v).strip()}
    current_kept = set(user_installed_current) | (active_use_set & raw_downloaded_current)
    for uv in list(current_kept):
        current_kept |= (collect_version_parent_ids(uv) & raw_downloaded_current)
    if not kept_versions_in_vdir:
        kept_versions_in_vdir = set(current_kept)
    else:
        protected_now = (current_kept - hidden_deps_current) | (active_use_set & raw_downloaded_current)
        kept_versions_in_vdir |= protected_now
        for uv in list(protected_now):
            kept_versions_in_vdir |= (collect_version_parent_ids(uv) & raw_downloaded_current)

    cur_search = [d for d in (versions_dir, base_dir / "versions") if d.exists()]
    if current_kept and cur_search:
        version_sources.append((current_kept, cur_search, True, True, True))

    downloaded_versions = kept_versions_in_vdir

    files_to_delete = []
    dirs_to_delete = []
    empty_check_dirs = []
    last_emit = [0.0]

    def _maybe_emit_index(label="Indexing unused files..."):
        if progress_callback:
            now = time.monotonic()
            if (now - last_emit[0]) >= 0.04:
                progress_callback(-1, f"{label} ({len(files_to_delete) + len(dirs_to_delete)} items to delete)")
                last_emit[0] = now

    # 0. Clean up incomplete or unreferenced dependency/orphaned version folders/files in versions_dir
    if versions_dir.exists():
        for item in list(versions_dir.iterdir()):
            if item.is_dir():
                if item.name not in downloaded_versions:
                    log_callback(f"[Garbage Collection] Removing unused version folder: {item.name}")
                    _expand_dir_for_deletion(item, files_to_delete, dirs_to_delete, progress_callback, last_emit)
            elif item.is_file():
                if item.name.endswith("-client.jar"):
                    v_name = item.name[:-len("-client.jar")]
                    if v_name not in downloaded_versions:
                        log_callback(f"[Garbage Collection] Removing unused client jar: {item.name}")
                        files_to_delete.append((item.name, item))
                elif item.name.endswith(".jar"):
                    v_name = item.stem
                    if v_name not in downloaded_versions:
                        log_callback(f"[Garbage Collection] Removing unused version jar: {item.name}")
                        files_to_delete.append((item.name, item))
                elif item.name.endswith(".json"):
                    v_name = item.stem
                    if v_name not in downloaded_versions:
                        log_callback(f"[Garbage Collection] Removing unused version json: {item.name}")
                        files_to_delete.append((item.name, item))
            _maybe_emit_index("Indexing versions...")

    # Clean stale dependency_versions references from launcher_config once pruned
    if isinstance(profiles_cfg, dict) and profiles_cfg:
        cfg_changed = False
        full_cfg = load_launcher_config()
        for pname, p_entry in (full_cfg.get("profiles") or {}).items():
            if not isinstance(p_entry, dict):
                continue
            try:
                if _safe_res(get_dir("versions", profile_name=pname)) != v_dir_key:
                    continue
            except Exception:
                continue
            deps = p_entry.get("dependency_versions")
            if isinstance(deps, list):
                new_deps = [d for d in deps if str(d) in downloaded_versions]
                if new_deps != deps:
                    p_entry["dependency_versions"] = new_deps
                    cfg_changed = True
        if cfg_changed:
            try:
                save_launcher_config(full_cfg)
            except Exception:
                pass

    # 1. Gather all required dependencies from still-downloaded versions (walking inheritsFrom chains)
    used_library_prefixes: set[str] = set()
    seen_version_chains: set[tuple[str, str]] = set()
    for kept_set, p_search, shares_libs, shares_assets, shares_java in version_sources:
        search_key = "|".join(str(d) for d in p_search)
        for v_id in kept_set:
            if (search_key, v_id) in seen_version_chains:
                continue
            seen_version_chains.add((search_key, v_id))
            chain = _load_version_chain_local(v_id, p_search)
            if not chain:
                continue

            # Resolve merged fields across inheritance chain (parent first -> child overrides)
            merged_asset_index = None
            merged_java_version = None
            for node in chain:
                if isinstance(node.get("assetIndex"), dict) and node["assetIndex"].get("id"):
                    merged_asset_index = node["assetIndex"]
                if isinstance(node.get("javaVersion"), dict) and node["javaVersion"].get("component"):
                    merged_java_version = node["javaVersion"]

            if shares_assets:
                asset_id = (merged_asset_index or {}).get("id", "legacy")
                used_asset_indexes.add(asset_id)
                if asset_id in ("legacy", "pre-1.6"):
                    needs_legacy_resources = True
                for candidate_idx in (assets_dir / "indexes" / f"{asset_id}.json", indexes_dir / f"{asset_id}.json"):
                    if candidate_idx.exists():
                        try:
                            with open(candidate_idx, 'r', encoding='utf-8') as f:
                                idx_data = json.load(f)
                                for obj_name, obj in idx_data.get('objects', {}).items():
                                    used_asset_names.add(str(Path(obj_name).as_posix()))
                                    h = obj.get('hash')
                                    if h:
                                        used_asset_objects.add(h)
                        except Exception:
                            pass

            if shares_java:
                component = (merged_java_version or {}).get("component", "jre-legacy")
                used_java_components.add(component)

            if shares_libs:
                _extract_modloader_runtime_refs(chain, libs_dir, used_libraries, used_library_prefixes)

    # 2. Index unused files across all directories

    # 2a. Java Runtimes
    if java_dir.exists():
        for comp_dir in list(java_dir.iterdir()):
            if comp_dir.is_dir() and comp_dir.name not in used_java_components:
                log_callback(f"[Garbage Collection] Removing unused Java component: {comp_dir.name}")
                _expand_dir_for_deletion(comp_dir, files_to_delete, dirs_to_delete, progress_callback, last_emit)
            elif comp_dir.is_file() and comp_dir.name.endswith('.archive'):
                files_to_delete.append((comp_dir.name, comp_dir))

    # 2b. Asset Indexes (check both assets/indexes and indexes_dir)
    for idx_folder in {assets_dir / "indexes", indexes_dir}:
        if idx_folder.exists():
            for idx_file in list(idx_folder.iterdir()):
                if idx_file.is_file() and idx_file.name.endswith('.json'):
                    asset_id = idx_file.stem
                    if asset_id not in used_asset_indexes:
                        log_callback(f"[Garbage Collection] Removing unused asset index: {idx_file.name}")
                        files_to_delete.append((idx_file.name, idx_file))

    # 2c. Asset Objects
    removed_objects = 0
    objects_dir = assets_dir / "objects"
    if objects_dir.exists():
        for sub_dir in list(objects_dir.iterdir()):
            if sub_dir.is_dir():
                for obj_file in list(sub_dir.iterdir()):
                    if obj_file.is_file() and obj_file.name not in used_asset_objects:
                        files_to_delete.append((obj_file.name, obj_file))
                        removed_objects += 1
                    _maybe_emit_index("Indexing asset objects...")
                empty_check_dirs.append(sub_dir)

    # 2c-dev. Dev-Mode Unpacked Assets in assets_dir (outside indexes, objects, virtual, skins)
    removed_dev_assets = 0
    if assets_dir.exists():
        reserved_roots = {"indexes", "objects", "virtual", "skins"}
        for item in list(assets_dir.iterdir()):
            if item.name in reserved_roots:
                continue
            if item.is_file():
                rel_name = item.name
                if rel_name not in used_asset_names:
                    files_to_delete.append((item.name, item))
                    removed_dev_assets += 1
            elif item.is_dir():
                for root, dirs, files in os.walk(item, topdown=False):
                    root_p = Path(root)
                    for file in files:
                        fp = root_p / file
                        rel_name = str(fp.relative_to(assets_dir).as_posix())
                        if rel_name not in used_asset_names:
                            files_to_delete.append((file, fp))
                            removed_dev_assets += 1
                        _maybe_emit_index("Indexing unpacked dev assets...")
                    empty_check_dirs.append(root_p)

    # 2d. Legacy Resources
    resources_dir = base_dir / "resources"
    if resources_dir.exists() and not needs_legacy_resources:
        log_callback("[Garbage Collection] Removing unused legacy resources folder.")
        _expand_dir_for_deletion(resources_dir, files_to_delete, dirs_to_delete, progress_callback, last_emit)

    legacy_virtual = assets_dir / "virtual"
    if legacy_virtual.exists() and not needs_legacy_resources:
        log_callback("[Garbage Collection] Removing unused legacy virtual assets.")
        _expand_dir_for_deletion(legacy_virtual, files_to_delete, dirs_to_delete, progress_callback, last_emit)

    # 2e. Libraries
    removed_libs = 0
    if libs_dir.exists():
        for root, dirs, files in os.walk(libs_dir, topdown=False):
            root_path = Path(root)
            for file in files:
                if file.endswith('.jar') or file.endswith('.zip') or file.endswith('.sha1'):
                    file_path = root_path / file
                    rel_path = str(file_path.relative_to(libs_dir).as_posix())

                    # Ignore natives folder and cached CFR decompiler jar
                    if 'natives' in rel_path.split('/') or rel_path.startswith('org/benf/cfr/'):
                        continue

                    is_used = (
                        rel_path in used_libraries
                        or any(rel_path.startswith(pfx) for pfx in used_library_prefixes)
                    )
                    if file.endswith('.jar') or file.endswith('.zip'):
                        if not is_used:
                            files_to_delete.append((file, file_path))
                            removed_libs += 1
                    elif file.endswith('.sha1'):
                        parent_jar_rel = rel_path[:-len('.sha1')]
                        parent_used = (
                            parent_jar_rel in used_libraries
                            or any(parent_jar_rel.startswith(pfx) for pfx in used_library_prefixes)
                        )
                        if not parent_used and not (root_path / file[:-len('.sha1')]).exists():
                            files_to_delete.append((file, file_path))
                _maybe_emit_index("Indexing libraries...")

            if root_path != libs_dir:
                empty_check_dirs.append(root_path)

    # 2f. Natives
    natives_dir = libs_dir / "natives"
    if natives_dir.exists():
        _expand_dir_for_deletion(natives_dir, files_to_delete, dirs_to_delete, progress_callback, last_emit)

    # 2g. Logs cleanup based on user-configured retention time
    removed_logs = 0
    config = load_launcher_config()
    age_val = float(config.get("gc_log_max_age_value", 7))
    age_unit = config.get("gc_log_max_age_unit", "Days").lower()
    if config.get("gc_delete_logs", True):
        if age_unit.startswith("min"):
            max_age_seconds = age_val * 60.0
        elif age_unit.startswith("hour"):
            max_age_seconds = age_val * 3600.0
        else:
            max_age_seconds = age_val * 86400.0

        now_ts = time.time()

        for log_folder_name in ("logs", "crash-reports"):
            log_dir = base_dir / log_folder_name
            if log_dir.exists() and log_dir.is_dir():
                for item in list(log_dir.rglob("*")):
                    if item.is_file():
                        try:
                            if (now_ts - item.stat().st_mtime) >= max_age_seconds:
                                files_to_delete.append((item.name, item))
                                removed_logs += 1
                        except Exception:
                            pass
                empty_check_dirs.append(log_dir)

        dl_log_json = base_dir / "downloads" / "log.json"
        if dl_log_json.exists() and dl_log_json.is_file():
            try:
                if (now_ts - dl_log_json.stat().st_mtime) >= max_age_seconds:
                    files_to_delete.append((dl_log_json.name, dl_log_json))
                    removed_logs += 1
                    empty_check_dirs.append(base_dir / "downloads")
            except Exception:
                pass

        if base_dir.exists():
            for item in list(base_dir.glob("*.log")):
                if item.is_file():
                    try:
                        if (now_ts - item.stat().st_mtime) >= max_age_seconds:
                            files_to_delete.append((item.name, item))
                            removed_logs += 1
                    except Exception:
                        pass

    # 3. Execute deletions with progress reporting
    total_to_delete = len(files_to_delete) + len(dirs_to_delete)
    if total_to_delete > 0:
        done = 0
        last_del_emit = 0.0
        if progress_callback:
            progress_callback(0.0, f"Deleting unused files (0/{total_to_delete} - 0.0%)...")

        for disp_name, fp in files_to_delete:
            _safe_unlink(fp)
            done += 1
            if progress_callback:
                now = time.monotonic()
                if (now - last_del_emit) >= 0.035 or done == total_to_delete:
                    pct = (done / total_to_delete) * 100.0
                    short_name = disp_name[-40:] if len(disp_name) > 40 else disp_name
                    progress_callback(pct, f"Deleting unused files ({done}/{total_to_delete} - {pct:.1f}%): {short_name}")
                    last_del_emit = now

        for disp_name, dp in dirs_to_delete:
            try:
                if dp.exists():
                    dp.rmdir()
            except Exception:
                try:
                    shutil.rmtree(dp, onerror=_on_rm_error)
                except Exception:
                    pass
            done += 1
            if progress_callback:
                now = time.monotonic()
                if (now - last_del_emit) >= 0.035 or done == total_to_delete:
                    pct = (done / total_to_delete) * 100.0
                    short_name = disp_name[-40:] if len(disp_name) > 40 else disp_name
                    progress_callback(pct, f"Deleting unused files ({done}/{total_to_delete} - {pct:.1f}%): {short_name}")
                    last_del_emit = now

    # Prune empty directories
    for d in empty_check_dirs:
        try:
            if d.exists() and not any(d.iterdir()):
                d.rmdir()
        except Exception:
            pass

    if removed_objects > 0:
        log_callback(f"[Garbage Collection] Removed {removed_objects} unused asset objects.")
    if removed_dev_assets > 0:
        log_callback(f"[Garbage Collection] Removed {removed_dev_assets} unused dev-mode asset files.")
    if removed_libs > 0:
        log_callback(f"[Garbage Collection] Removed {removed_libs} unused libraries.")
    if removed_logs > 0:
        log_callback(f"[Garbage Collection] Deleted {removed_logs} log file(s) older than {int(age_val)} {age_unit}.")

    if progress_callback:
        progress_callback(100.0, "Cleanup complete.")


if __name__ == "__main__":
    import argparse
    import sys
    parser = argparse.ArgumentParser(
        description="Garbage collection and asset cleanup utility for Minecraft Launcher",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python garbage_collect.py
  python garbage_collect.py --help
"""
    )
    parser.add_argument("--dir", type=str, help="Custom Minecraft base directory")
    args = parser.parse_args()
    if args.dir:
        from utils import set_download_dir
        set_download_dir(args.dir)
    perform_garbage_collection()
