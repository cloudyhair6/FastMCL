"""Shared utilities for Minecraft launcher scripts."""

from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import json
import os
import platform
import subprocess
import sys
import threading
from pathlib import Path
from typing import Optional

_pkg_dir = Path(__file__).resolve().parent
_root_dir = _pkg_dir.parent if _pkg_dir.name == "backend" else _pkg_dir
for _p in (str(_pkg_dir), str(_root_dir)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import config as _config_mod

_config_mod.register_module_alias(__name__, "utils")

MINECRAFT_VERSION_MANIFEST_URL = "https://launchermeta.mojang.com/mc/game/version_manifest.json"

def get_root_dir() -> Path:
    """Resolve persistent app data/executable root directory (works for both source & compiled builds)."""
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
    if p.name == "backend":
        return p.parent
    return p


def get_resource_dir() -> Path:
    """Resolve read-only bundled resource root (sys._MEIPASS when compiled, else project root)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False) and meipass:
        return Path(meipass)
    p = Path(__file__).resolve().parent
    if p.name == "backend":
        return p.parent
    return p


ROOT_DIR = get_root_dir()
RESOURCE_DIR = get_resource_dir()
DOWNLOAD_DIR = ROOT_DIR / "minecraft_downloads"


def get_image_path(rel_path: str) -> str:
    """Resolve an image path from disk overrides or bundled resources ('images' or 'files')."""
    for base in (ROOT_DIR, RESOURCE_DIR):
        for folder in ("images", "files"):
            cand = base / folder / rel_path
            if cand.exists():
                return str(cand)
    return str(ROOT_DIR / "images" / rel_path)

# Lazy pooled HTTP session so startup doesn't pay requests/urllib3 import cost until network I/O runs
http_session = _config_mod.LazyHttpSession(pool_size=64)

# In-memory caches to avoid redundant disk reads and network fetches across steps
_manifest_memory_cache = None
_manifest_memory_time = 0.0
_manifest_last_fail_time = 0.0
_MANIFEST_TLS = threading.local()
_available_versions_parsed_cache = None
_available_versions_parsed_src_id = None


@contextmanager
def version_manifest_cache_only():
    """Temporarily prevent fetch_version_manifest() from doing synchronous network I/O."""
    prev = getattr(_MANIFEST_TLS, "cache_only", False)
    _MANIFEST_TLS.cache_only = True
    try:
        yield
    finally:
        _MANIFEST_TLS.cache_only = prev
_version_json_memory_cache = {}
_launcher_config_cache = None
_launcher_config_sig = None
_launcher_config_root = None

# Global directory override
_custom_download_dir = None

def set_download_dir(custom_dir):
    """Set a custom download directory (use before calling ensure_download_dir)."""
    global _custom_download_dir
    if custom_dir:
        _custom_download_dir = Path(custom_dir)
    else:
        _custom_download_dir = None

def get_download_dir():
    """Get the current download directory (custom or default)."""
    if _custom_download_dir:
        return _custom_download_dir
    return DOWNLOAD_DIR

LINKABLE_GAME_SUBFOLDERS = ("saves", "mods", "resourcepacks", "shaderpacks", "screenshots", "source")
_PROFILE_TLS = threading.local()


def _get_effective_profile_name() -> Optional[str]:
    return getattr(_PROFILE_TLS, "active_profile", None)


@contextmanager
def profile_context(profile_name: Optional[str]):
    """Temporarily direct get_dir(name) calls in the current thread to profile_name without mutating config."""
    prev = getattr(_PROFILE_TLS, "active_profile", None)
    _PROFILE_TLS.active_profile = profile_name
    try:
        yield
    finally:
        _PROFILE_TLS.active_profile = prev


def _resolve_profile_base(dirs: dict, active: str) -> Path:
    if isinstance(dirs, dict) and dirs.get("base"):
        b = Path(dirs["base"])
        return b if b.is_absolute() else ROOT_DIR / b
    return get_download_dir()


def get_dir(name: str, profile_name: str = None, _seen: set = None, config: dict = None) -> Path:
    """Get the path for a specific directory type from config or defaults."""
    if _custom_download_dir and not profile_name:
        base = _custom_download_dir
        if name == 'base':
            return base
        return base / name

    if config is None:
        config = load_launcher_config()
    active = profile_name or getattr(_PROFILE_TLS, "active_profile", None) or config.get("active_profile", "Default")
    profiles = config.get("profiles", {})

    if active in profiles:
        dirs = profiles[active]
    else:
        dirs = config.get("directories", {})
    if not isinstance(dirs, dict):
        dirs = {}

    base = _resolve_profile_base(dirs, active)
    if name == 'base':
        return base

    # Support linking saves / resourcepacks / shaderpacks / screenshots from another profile or custom folder
    if name in LINKABLE_GAME_SUBFOLDERS:
        link_mode = dirs.get(f"{name}_link_mode")
        if link_mode == "profile":
            target_prof = dirs.get(f"{name}_link_profile")
            seen = set(_seen or ())
            if target_prof and target_prof in profiles and target_prof not in seen:
                seen.add(active)
                return get_dir(name, profile_name=target_prof, _seen=seen, config=config)

    if name in dirs and str(dirs[name] or "").strip():
        sub = Path(dirs[name])
        return sub if sub.is_absolute() else ROOT_DIR / sub

    return base / name


def ensure_download_dir():
    """Create download directory structure if it doesn't exist."""
    get_download_dir().mkdir(parents=True, exist_ok=True)
    get_dir("versions").mkdir(parents=True, exist_ok=True)
    get_dir("assets").mkdir(parents=True, exist_ok=True)
    get_dir("indexes").mkdir(parents=True, exist_ok=True)
    get_dir("libraries").mkdir(parents=True, exist_ok=True)
    get_dir("java").mkdir(parents=True, exist_ok=True)


def resolve_library_file(rel_path: str, libraries_dir: Path = None, expected_sha1: str = None) -> Path:
    """Resolve a library JAR path inside `libraries_dir`, syncing from profile/base fallbacks if needed."""
    import shutil
    primary_dir = Path(libraries_dir) if libraries_dir else get_dir("libraries")
    rel = Path(str(rel_path or "").replace("\\", "/"))
    primary = primary_dir / rel
    try:
        if primary.is_file() and primary.stat().st_size > 0:
            if not expected_sha1 or verify_sha1(primary, expected_sha1):
                return primary
    except Exception:
        pass

    candidates = [
        get_dir("base") / "libraries",
        get_download_dir() / "libraries",
    ]
    try:
        cfg = load_launcher_config()
        for pname, pdirs in (cfg.get("profiles") or {}).items():
            if isinstance(pdirs, dict):
                candidates.append(_resolve_profile_base(pdirs, pname) / "libraries")
                if pdirs.get("libraries"):
                    lp = Path(pdirs["libraries"])
                    candidates.append(lp if lp.is_absolute() else ROOT_DIR / lp)
    except Exception:
        pass

    seen = set()
    try:
        seen.add(str(primary_dir.resolve()).lower())
    except Exception:
        pass
    for lib_root in candidates:
        try:
            key = str(lib_root.resolve()).lower()
        except Exception:
            key = str(lib_root).lower()
        if key in seen:
            continue
        seen.add(key)
        cand = lib_root / rel
        try:
            if cand.is_file() and cand.stat().st_size > 0:
                if expected_sha1 and not verify_sha1(cand, expected_sha1):
                    continue
                try:
                    primary.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(cand, primary)
                    if primary.is_file() and primary.stat().st_size > 0:
                        return primary
                except Exception:
                    return cand
        except Exception:
            pass
    return primary

def fetch_version_manifest(use_cache=True, allow_network=True):
    """Fetch the version manifest from Mojang's launcher (with non-blocking cache-only startup option)."""
    import time
    global _manifest_memory_cache, _manifest_memory_time, _manifest_last_fail_time
    effective_allow_net = bool(allow_network) and not getattr(_MANIFEST_TLS, "cache_only", False)
    now = time.time()
    if use_cache and _manifest_memory_cache is not None and (not effective_allow_net or (now - _manifest_memory_time) < 1800):
        return _manifest_memory_cache

    cache_file = ROOT_DIR / ".cache" / "version_manifest.json"
    if use_cache:
        try:
            st = cache_file.stat()
            if (not effective_allow_net) or (now - st.st_mtime) < 1800:
                with open(cache_file, "r", encoding="utf-8") as f:
                    _manifest_memory_cache = json.load(f)
                    _manifest_memory_time = st.st_mtime if not effective_allow_net else now
                    return _manifest_memory_cache
        except OSError:
            pass
        except Exception:
            pass

    if not effective_allow_net:
        return _manifest_memory_cache if use_cache else None

    # Avoid hammering unreachable network repeatedly when offline unless test mocked http_session.get
    is_mocked = "get" in getattr(http_session, "__dict__", {})
    if use_cache and not is_mocked and _manifest_last_fail_time and (now - _manifest_last_fail_time) < 20.0:
        if _manifest_memory_cache is not None:
            return _manifest_memory_cache
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                _manifest_memory_cache = json.load(f)
                _manifest_memory_time = now
                return _manifest_memory_cache
        except Exception:
            return None

    try:
        response = http_session.get(MINECRAFT_VERSION_MANIFEST_URL, timeout=5)
        response.raise_for_status()
        data = response.json()
        _manifest_memory_cache = data
        _manifest_memory_time = now
        _manifest_last_fail_time = 0.0
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except Exception:
            pass
        return data
    except Exception as e:
        _manifest_last_fail_time = now
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                _manifest_memory_cache = json.load(f)
                _manifest_memory_time = now
                return _manifest_memory_cache
        except Exception:
            pass
        print(f"Error fetching version manifest: {e}")
        return None

def get_available_versions(allow_network: bool = True):
    """Get list of all available Minecraft versions with their types and release dates."""
    global _available_versions_parsed_cache, _available_versions_parsed_src_id
    manifest = fetch_version_manifest(allow_network=allow_network)
    if not manifest:
        return []

    mid = id(manifest)
    if _available_versions_parsed_src_id == mid and _available_versions_parsed_cache is not None:
        return list(_available_versions_parsed_cache)

    versions = []
    seen = set()
    if 'versions' in manifest:
        for version in manifest['versions']:
            version_id = version.get("id", "Unknown")
            version_type = version.get("type", "unknown")
            release_time = version.get("releaseTime", "Unknown")
            if "T" in release_time:
                release_date = release_time.split("T")[0]
            else:
                release_date = release_time

            if version_id not in seen:
                versions.append((version_id, version_type, release_date))
                seen.add(version_id)

    _available_versions_parsed_src_id = mid
    _available_versions_parsed_cache = versions
    return list(versions)

def get_version_info(version_id):
    """Get detailed info for a specific version."""
    manifest = fetch_version_manifest()
    if not manifest:
        return None
    
    if 'versions' in manifest:
        for version in manifest['versions']:
            if version.get("id") == version_id:
                return version
    
    return None

def download_file(url, file_path, expected_sha1=None, show_progress=True, json_output=False):
    """Download a file and optionally verify its SHA-1 hash with retries."""
    import requests
    file_path = Path(file_path)
    max_retries = 3
    for attempt in range(max_retries):
        try:
            response = http_session.get(url, timeout=30, stream=True)
            response.raise_for_status()

            total_size = int(response.headers.get('content-length', 0))
            downloaded = 0
            last_percent = -1

            file_path.parent.mkdir(parents=True, exist_ok=True)
            with open(file_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        if show_progress and total_size:
                            percent = (downloaded / total_size) * 100
                            if json_output:
                                if percent - last_percent >= 1.0 or percent == 100:
                                    import json
                                    print(json.dumps({"type": "progress", "progress": percent, "status": f"Downloading: {percent:.1f}%"}), flush=True)
                                    last_percent = percent
                            else:
                                print(f"\rDownloading: {percent:.1f}%", end="")

            if show_progress and total_size:
                if not json_output:
                    print("\rDownload completed!      ")

            if expected_sha1:
                if not verify_sha1(file_path, expected_sha1):
                    if attempt < max_retries - 1:
                        import time
                        time.sleep(1)
                        continue
                    try:
                        file_path.unlink(missing_ok=True)
                    except Exception:
                        pass
                    return False
            return True

        except (requests.RequestException, OSError) as e:
            if attempt < max_retries - 1:
                import time
                time.sleep(1)
                continue
            print(f"Error downloading {url}: {e}")
            try:
                file_path.unlink(missing_ok=True)
            except Exception:
                pass
            return False

def verify_sha1(file_path, expected_sha1):
    """Verify SHA-1 hash of a file using fast C-level file_digest when available."""
    import hashlib
    
    try:
        with open(file_path, 'rb') as f:
            if hasattr(hashlib, 'file_digest'):
                actual_sha1 = hashlib.file_digest(f, 'sha1').hexdigest()
            else:
                sha1_hash = hashlib.sha1()
                for chunk in iter(lambda: f.read(131072), b""):
                    sha1_hash.update(chunk)
                actual_sha1 = sha1_hash.hexdigest()
        
        if actual_sha1.lower() == expected_sha1.lower():
            return True
        else:
            print(f"SHA-1 mismatch! Expected: {expected_sha1}, Got: {actual_sha1}")
            return False
    except Exception as e:
        print(f"Error verifying {file_path}: {e}")
        return False

def _merge_inherited_version_json(child: dict, parent: dict) -> dict:
    """Merge a child mod-loader version JSON onto its parent Mojang version JSON."""
    merged = dict(parent)
    for k, v in child.items():
        if k in ("libraries", "arguments", "inheritsFrom"):
            continue
        merged[k] = v

    # Libraries: child libraries first (so overrides/ASM/Mixin precede vanilla on classpath), then parent
    child_libs = list(child.get("libraries") or [])
    parent_libs = list(parent.get("libraries") or [])
    child_has_asm = any(
        isinstance(lib, dict) and str(lib.get("name") or "").startswith("org.ow2.asm:asm:")
        for lib in child_libs
    )
    child_is_knot = "knot" in str(child.get("mainClass") or "").lower()
    seen_coords = set()
    combined_libs = []
    for lib in child_libs:
        name = str(lib.get("name") or "")
        parts = name.split(":")
        # Distinguish distinct classifiers (4th part) while overriding same group:artifact:classifier
        if len(parts) >= 2:
            cls_part = parts[3] if len(parts) >= 4 else ""
            seen_coords.add((parts[0], parts[1], cls_part))
        combined_libs.append(lib)
    for lib in parent_libs:
        name = str(lib.get("name") or "")
        parts = name.split(":")
        if len(parts) >= 2:
            cls_part = parts[3] if len(parts) >= 4 else ""
            coord = (parts[0], parts[1], cls_part)
            # Prevent duplicate ASM classes when Fabric/Quilt/Babric/Ornithe brings ASM 9.x alongside legacy parent asm-all 4.1
            if child_has_asm and (parts[0], parts[1]) == ("org.ow2.asm", "asm-all"):
                continue
            if child_is_knot and (parts[0], parts[1]) == ("net.minecraft", "launchwrapper"):
                continue
            # Only drop duplicate when neither has platform-specific classifiers map
            if coord in seen_coords and "natives" not in lib and not (len(parts) >= 4 and "natives" in cls_part):
                continue
        combined_libs.append(lib)
    merged["libraries"] = combined_libs

    # Arguments: concatenate JVM and game args preserving parent defaults + child additions
    p_args = parent.get("arguments")
    c_args = child.get("arguments")
    if isinstance(p_args, dict) or isinstance(c_args, dict):
        p_jvm = list((p_args or {}).get("jvm") or [])
        c_jvm = list((c_args or {}).get("jvm") or [])
        p_game = list((p_args or {}).get("game") or [])
        c_game = list((c_args or {}).get("game") or [])
        # Legacy parent (only minecraftArguments) + modern child (arguments.game) fallback
        if not p_game and isinstance(parent.get("minecraftArguments"), str):
            p_game = parent["minecraftArguments"].split()
        merged["arguments"] = {
            "jvm": p_jvm + c_jvm,
            "game": p_game + c_game,
        }

    base_id = parent.get("_jar_version_id") or child.get("jar") or parent.get("jar") or parent.get("id")
    if base_id:
        merged["_jar_version_id"] = base_id
    if child.get("inheritsFrom"):
        merged["_inherits_from"] = child.get("inheritsFrom")
    return merged


def get_version_json(version_id, resolve_inheritance: bool = True, _seen: set = None):
    """Download and return the version.json for a specific version (resolving inheritsFrom cleanly)."""
    import json
    from pathlib import Path

    if _seen is None:
        _seen = set()
    if version_id in _seen:
        return None
    _seen = _seen | {version_id}

    v_dir = get_dir("versions")
    b_dir = get_dir("base")
    local_path = v_dir / version_id / f'{version_id}.json'
    cache_key = (str(local_path), version_id, bool(resolve_inheritance))
    if cache_key in _version_json_memory_cache:
        return _version_json_memory_cache[cache_key]

    raw_data = None
    # Try to load from local disk cache first across standard candidate locations
    for candidate_path in [
        local_path,
        v_dir / f'{version_id}.json',
        b_dir / 'versions' / version_id / f'{version_id}.json',
        b_dir / f'{version_id}.json',
    ]:
        if candidate_path.exists():
            try:
                with open(candidate_path, 'r', encoding='utf-8') as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict):
                        raw_data = loaded
                        break
            except Exception:
                pass

    if raw_data is None:
        version_info = get_version_info(version_id)
        if not version_info or 'url' not in version_info:
            print(f"Version {version_id} not found or has no URL")
            return None

        try:
            response = http_session.get(version_info['url'], timeout=10)
            response.raise_for_status()
            raw_data = response.json()

            # Save to local cache
            try:
                local_path.parent.mkdir(parents=True, exist_ok=True)
                with open(local_path, 'w', encoding='utf-8') as f:
                    json.dump(raw_data, f, indent=2)
            except Exception as e:
                print(f"Failed to cache version JSON: {e}")
        except Exception as e:
            print(f"Error fetching version JSON for {version_id}: {e}")
            return None

    result = raw_data
    parent_id = raw_data.get("inheritsFrom") if isinstance(raw_data, dict) else None
    if resolve_inheritance and parent_id and parent_id != version_id:
        parent_data = get_version_json(parent_id, resolve_inheritance=True, _seen=_seen)
        if parent_data is None and isinstance(parent_id, str) and parent_id.endswith("-vanilla"):
            parent_data = get_version_json(parent_id[:-len("-vanilla")], resolve_inheritance=True, _seen=_seen)
        if isinstance(parent_data, dict):
            result = _merge_inherited_version_json(raw_data, parent_data)

    _version_json_memory_cache[cache_key] = result
    return result

def load_launcher_config():
    """Load launcher_config.json with single-stat caching, honoring ROOT_DIR & _launcher_config_cache overrides."""
    global _launcher_config_cache, _launcher_config_sig, _launcher_config_root
    config_path = ROOT_DIR / "launcher_config.json"
    if _launcher_config_cache is None or _launcher_config_root != ROOT_DIR:
        _config_mod.invalidate_cache()
        _launcher_config_sig = None
        _launcher_config_root = ROOT_DIR
    try:
        st = config_path.stat()
    except OSError:
        return {}
    sig = (st.st_mtime_ns, st.st_size)
    if _launcher_config_cache is not None and sig == _launcher_config_sig:
        return dict(_launcher_config_cache)
    try:
        data = _config_mod.load_launcher_config(ROOT_DIR)
        if isinstance(data, dict):
            st2 = config_path.stat()
            _launcher_config_cache = data
            _launcher_config_sig = (st2.st_mtime_ns, st2.st_size)
            _launcher_config_root = ROOT_DIR
            return dict(_launcher_config_cache)
    except Exception:
        pass
    return {}


def save_launcher_config(config):
    """Save launcher_config.json cleanly via backend.config and update in-memory cache."""
    global _launcher_config_cache, _launcher_config_sig, _launcher_config_root
    _config_mod.save_launcher_config(config, ROOT_DIR)
    try:
        config_path = ROOT_DIR / "launcher_config.json"
        st = config_path.stat()
        _launcher_config_cache = dict(config or {})
        _launcher_config_sig = (st.st_mtime_ns, st.st_size)
        _launcher_config_root = ROOT_DIR
    except Exception:
        _launcher_config_cache = None
        _launcher_config_sig = None

def sync_existing_version_configs(profile_name: str = None, downloaded_versions=None):
    """
    Update existing versions/<version>/command_config.json and launcher_config.json
    when loading or switching to a directory that already has downloaded versions.
    """
    try:
        v_dir = get_dir("versions", profile_name=profile_name)
        b_dir = get_dir("base", profile_name=profile_name)
        a_dir = get_dir("assets", profile_name=profile_name)
        l_dir = get_dir("libraries", profile_name=profile_name)
        j_dir = get_dir("java", profile_name=profile_name)

        if downloaded_versions is not None and v_dir.exists():
            base_str = str(b_dir.resolve())
            assets_str = str(a_dir.resolve())
            libs_str = str(l_dir.resolve())
            java_str = str(j_dir.resolve())

            for v_id in downloaded_versions:
                cfg_path = v_dir / v_id / "command_config.json"
                if not cfg_path.exists():
                    continue
                try:
                    with open(cfg_path, "r", encoding="utf-8") as f:
                        cfg = json.load(f)
                    if not isinstance(cfg, dict):
                        continue

                    changed = False
                    old_base = cfg.get("minecraft_downloads") or cfg.get("game_directory")

                    for k, new_val in (
                        ("minecraft_downloads", base_str),
                        ("game_directory", base_str),
                        ("game_assets", assets_str),
                        ("assets_root", assets_str),
                        ("natives_directory", str((l_dir / "natives" / v_id).resolve())),
                    ):
                        if cfg.get(k) != new_val:
                            cfg[k] = new_val
                            changed = True

                    if old_base and isinstance(old_base, str) and old_base != base_str:
                        if isinstance(cfg.get("java_path"), str) and old_base in cfg["java_path"]:
                            cfg["java_path"] = cfg["java_path"].replace(old_base, base_str)
                            changed = True
                        if isinstance(cfg.get("classpath"), str) and old_base in cfg["classpath"]:
                            cfg["classpath"] = cfg["classpath"].replace(old_base, base_str)
                            changed = True

                    # Remove any legacy raw tokens from command_config.json if present
                    for secret_key in ("auth_access_token", "auth_session", "session"):
                        if secret_key in cfg:
                            del cfg[secret_key]
                            changed = True

                    if changed:
                        with open(cfg_path, "w", encoding="utf-8") as f:
                            json.dump(cfg, f, indent=2)
                except Exception:
                    pass

        if downloaded_versions is not None:
            config = load_launcher_config()
            dl_list = sorted(downloaded_versions)
            if config.get("downloaded_versions") != dl_list:
                config["downloaded_versions"] = dl_list
                save_launcher_config(config)
    except Exception:
        pass


def get_downloaded_versions(profile_name: str = None):
    """
    Get the set of downloaded version IDs dynamically by scanning only the versions directory:
    - Configured versions directory
    - Base / 'versions' directory
    Detects both standard Minecraft formats (<version>/<version>.jar, <version>/<version>.json)
    and FastMCL formats (<version>-client.jar, <version>.json).
    """
    candidate_dirs = []
    try:
        v_dir = get_dir('versions', profile_name=profile_name)
        if v_dir.exists():
            candidate_dirs.append(v_dir)
    except Exception:
        pass

    try:
        b_dir = get_dir('base', profile_name=profile_name)
        if b_dir.exists():
            sub_v = b_dir / 'versions'
            if sub_v.exists() and sub_v not in candidate_dirs:
                candidate_dirs.append(sub_v)
    except Exception:
        pass

    downloaded = set()
    ignored_version_names = {
        "assets", "libraries", "versions", "java", "saves", "indexes", "objects",
        "source", "resources", "logs", "crash-reports", "screenshots", "shaderpacks",
        "resourcepacks", "mods", "config", ".cache", "bin", "natives", "virtual",
        "legacy", "pre-1.6", "runtime", "jre-legacy", "java-runtime-alpha",
        "java-runtime-beta", "java-runtime-gamma", "java-runtime-delta", "java-runtime-epsilon",
        "downloads", "telemetry", "server-resource-packs", "debug", "backups",
        "datapacks", "schematics", "custom_skins", "capes", "realms_persistence"
    }
    ignored_json = {
        "command_config.json", "launcher_config.json", "directories.json", 
        "quickPlay.json", "verified_java.json", "version_manifest.json", 
        "version_manifest_v2.json", "launcher_profiles.json", "profile.json", 
        "usercache.json", "usernamecache.json", "realms_persistence.json",
        "treatment_tags.json", "telemetry_info.json", "launcher_accounts.json",
        "whitelist.json", "ops.json", "banned-players.json", "banned-ips.json", "log.json"
    }

    def _is_valid_version_json(json_path: Path, expected_id: str = None) -> bool:
        """Verify that a .json file is actually a Minecraft version manifest and not game/launcher data."""
        try:
            if not json_path.is_file() or json_path.stat().st_size == 0 or json_path.stat().st_size > 5_000_000:
                return False
            with open(json_path, "r", encoding="utf-8", errors="ignore") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                return False
            if expected_id and data.get("id") and str(data.get("id")) != expected_id:
                return False
            version_keys = {"mainClass", "libraries", "inheritsFrom", "arguments", "minecraftArguments", "assetIndex"}
            return bool(version_keys & data.keys())
        except Exception:
            return False

    def _is_nonempty_file(p: Path) -> bool:
        try:
            return p.is_file() and p.stat().st_size > 0
        except Exception:
            return False

    for search_dir in candidate_dirs:
        try:
            for item in search_dir.iterdir():
                if item.is_dir():
                    v_name = item.name
                    if v_name.lower() in ignored_version_names:
                        continue
                    has_json = _is_valid_version_json(item / f"{v_name}.json", expected_id=v_name)
                    has_jar = (
                        _is_nonempty_file(item / f"{v_name}.jar")
                        or _is_nonempty_file(item / f"{v_name}-client.jar")
                        or _is_nonempty_file(item / "client.jar")
                        or _is_nonempty_file(search_dir / f"{v_name}-client.jar")
                        or _is_nonempty_file(search_dir / f"{v_name}.jar")
                    )
                    if has_jar or has_json:
                        downloaded.add(v_name)
                elif item.is_file():
                    name = item.name
                    if name.endswith("-client.jar") and _is_nonempty_file(item):
                        v_name = name[:-11]
                        if v_name.lower() not in ignored_version_names:
                            downloaded.add(v_name)
                    elif name.endswith(".jar") and _is_nonempty_file(item):
                        v_name = name[:-4]
                        if v_name.lower() not in ignored_version_names:
                            downloaded.add(v_name)
                    elif name.endswith(".json") and name not in ignored_json:
                        v_name = name[:-5]
                        if v_name.lower() not in ignored_version_names and _is_valid_version_json(item, expected_id=v_name):
                            downloaded.add(v_name)
        except Exception:
            pass

    sync_existing_version_configs(profile_name=profile_name, downloaded_versions=downloaded)
    return downloaded




import shutil
import time

def _to_extended_path(p: Path) -> str:
    p_str = str(p.resolve())
    if os.name == 'nt' and not p_str.startswith('\\\\?\\'):
        return '\\\\?\\' + p_str
    return p_str


def _index_and_delete_targets(targets, progress_callback=None, log_callback=None) -> bool:
    """
    Two-phase deletion designed for both SSDs and HDDs:
    Phase 1: Index all files and directories under `targets` while emitting `progress_callback(-1, ...)`
             so the UI displays a responsive indexing animation with live item count.
    Phase 2: Delete indexed files and directories bottom-up while emitting `progress_callback(0..100, ...)`
             so the UI displays an accurate progress bar.
    """
    import stat

    def _log(msg):
        if log_callback:
            log_callback(msg)
        else:
            print(msg)

    def _on_rm_error(func, path, exc_info):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except Exception:
            pass

    files_to_delete = []
    dirs_to_delete = []
    last_emit = 0.0

    if progress_callback:
        progress_callback(-1, "Indexing files to delete... (0 items found)")

    for label, target_path in targets:
        if not target_path.exists():
            continue
        if target_path.is_file() or target_path.is_symlink():
            files_to_delete.append((f"{label}/{target_path.name}", _to_extended_path(target_path)))
            now = time.monotonic()
            if progress_callback and (now - last_emit) >= 0.04:
                total_found = len(files_to_delete) + len(dirs_to_delete)
                progress_callback(-1, f"Indexing {label}... ({total_found} items found)")
                last_emit = now
        elif target_path.is_dir():
            ext_root = _to_extended_path(target_path)
            for root, dirs, files in os.walk(ext_root, topdown=False):
                for fname in files:
                    fpath = os.path.join(root, fname)
                    files_to_delete.append((fname, fpath))
                    now = time.monotonic()
                    if progress_callback and (now - last_emit) >= 0.04:
                        total_found = len(files_to_delete) + len(dirs_to_delete)
                        progress_callback(-1, f"Indexing {label}... ({total_found} items found)")
                        last_emit = now
                dirs_to_delete.append((os.path.basename(root) or label, root))
                now = time.monotonic()
                if progress_callback and (now - last_emit) >= 0.04:
                    total_found = len(files_to_delete) + len(dirs_to_delete)
                    progress_callback(-1, f"Indexing {label}... ({total_found} items found)")
                    last_emit = now

    total_items = len(files_to_delete) + len(dirs_to_delete)
    if total_items == 0:
        if progress_callback:
            progress_callback(100, "Nothing to delete.")
        return True

    if progress_callback:
        progress_callback(0, f"Deleting 0/{total_items} items (0.0%)...")

    done = 0
    last_emit = 0.0

    # Delete all files first
    for disp_name, fpath in files_to_delete:
        try:
            os.unlink(fpath)
        except PermissionError:
            try:
                os.chmod(fpath, stat.S_IWRITE)
                os.unlink(fpath)
            except Exception:
                pass
        except FileNotFoundError:
            pass
        except Exception:
            pass

        done += 1
        now = time.monotonic()
        if progress_callback and ((now - last_emit) >= 0.035 or done == total_items):
            pct = (done / total_items) * 100.0
            short_name = disp_name[-40:] if len(disp_name) > 40 else disp_name
            progress_callback(pct, f"Deleting ({done}/{total_items} - {pct:.1f}%): {short_name}")
            last_emit = now

    # Delete directories bottom-up
    for disp_name, dpath in dirs_to_delete:
        try:
            os.rmdir(dpath)
        except PermissionError:
            try:
                os.chmod(dpath, stat.S_IWRITE)
                os.rmdir(dpath)
            except Exception:
                try:
                    shutil.rmtree(dpath, onerror=_on_rm_error)
                except Exception:
                    pass
        except FileNotFoundError:
            pass
        except OSError:
            try:
                shutil.rmtree(dpath, onerror=_on_rm_error)
            except Exception:
                pass

        done += 1
        now = time.monotonic()
        if progress_callback and ((now - last_emit) >= 0.035 or done == total_items):
            pct = (done / total_items) * 100.0
            short_name = disp_name[-40:] if len(disp_name) > 40 else disp_name
            progress_callback(pct, f"Deleting ({done}/{total_items} - {pct:.1f}%): {short_name}")
            last_emit = now

    if progress_callback:
        progress_callback(100, f"Deleted {total_items} items.")
    return True


def delete_version_files(version_id, log_callback=None, progress_callback=None):
    """Delete the downloaded version files with indexing and progress reporting."""
    def log(msg):
        if log_callback:
            log_callback(msg)
        else:
            print(msg)

    jar_path = get_dir("versions") / f"{version_id}-client.jar"
    json_path = get_dir("versions") / f"{version_id}.json"
    version_dir = get_dir("versions") / version_id

    targets = []
    for p in (jar_path, json_path, version_dir):
        if p.exists():
            targets.append((p.name, p))

    try:
        ok = _index_and_delete_targets(targets, progress_callback=progress_callback, log_callback=log_callback)
        for _, p in targets:
            if not p.exists():
                log(f"Deleted: {p}")
        if ok:
            try:
                cfg = load_launcher_config()
                active_p = _get_effective_profile_name() or cfg.get("active_profile", "Default")
                prof_entry = (cfg.get("profiles") or {}).get(active_p)
                if isinstance(prof_entry, dict):
                    changed_cfg = False
                    if isinstance(prof_entry.get("downloaded_latest_configs"), list):
                        kept = [
                            c for c in prof_entry["downloaded_latest_configs"]
                            if isinstance(c, dict) and str(c.get("resolved_version") or "") != str(version_id)
                        ]
                        if len(kept) != len(prof_entry["downloaded_latest_configs"]):
                            prof_entry["downloaded_latest_configs"] = kept
                            changed_cfg = True
                    for list_key in ("explicit_versions", "dependency_versions"):
                        if isinstance(prof_entry.get(list_key), list):
                            new_l = [v for v in prof_entry[list_key] if str(v) != str(version_id)]
                            if len(new_l) != len(prof_entry[list_key]):
                                prof_entry[list_key] = new_l
                                changed_cfg = True
                    if changed_cfg:
                        save_launcher_config(cfg)
            except Exception:
                pass
        return ok
    except Exception as e:
        log(f"Error deleting version files for {version_id}: {e}")
        return False


def has_any_downloads():
    for folder_key in ("versions", "libraries", "java", "indexes"):
        d = get_dir(folder_key)
        if d.exists() and any(d.iterdir()):
            return True
    assets_dir = get_dir("assets")
    if assets_dir.exists():
        for sub in ("objects", "indexes", "virtual"):
            sd = assets_dir / sub
            if sd.exists() and any(sd.iterdir()):
                return True
    return False


def has_any_source():
    source_dir = get_dir("source")
    if source_dir.exists() and any(source_dir.iterdir()):
        return True
    mappings_dir = get_dir("base") / "mappings"
    if mappings_dir.exists() and any(mappings_dir.iterdir()):
        return True
    assets_dir = get_dir("assets")
    reserved_assets = {"indexes", "objects", "virtual", "skins"}
    if assets_dir.exists():
        for item in assets_dir.iterdir():
            if item.name not in reserved_assets:
                return True
    return False


def delete_source_folder(progress_callback=None, log_callback=None):
    import subprocess
    try:
        # Kill any lingering CFR decompiler java processes that might be locking the source folder
        if os.name == 'nt':
            try:
                subprocess.run(
                    ['powershell', '-NoProfile', '-Command',
                     "Get-CimInstance Win32_Process -Filter \"Name = 'java.exe'\" | Where-Object { $_.CommandLine -like '*cfr-*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5
                )
            except Exception:
                pass
        else:
            try:
                subprocess.run(['pkill', '-f', 'cfr-'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            except Exception:
                pass

        targets = [
            ("source", get_dir("source")),
            ("mappings", get_dir("base") / "mappings")
        ]

        # Also include unpacked dev-mode assets inside assets_dir (e.g., assets/icons, assets/minecraft, assets/pack.mcmeta)
        assets_dir = get_dir("assets")
        reserved_assets = {"indexes", "objects", "virtual", "skins"}
        if assets_dir.exists():
            for item in list(assets_dir.iterdir()):
                if item.name not in reserved_assets:
                    targets.append((f"assets/{item.name}", item))

        return _index_and_delete_targets(targets, progress_callback=progress_callback, log_callback=log_callback)
    except Exception as e:
        print(f"Error deleting source folder: {e}")
        return False


def delete_all_downloads(progress_callback=None, log_callback=None):
    try:
        # Delete downloaded versions, assets, indexes, libraries, java, and resources without touching saves/worlds
        targets = [
            ("versions", get_dir("versions")),
            ("assets", get_dir("assets")),
            ("indexes", get_dir("indexes")),
            ("libraries", get_dir("libraries")),
            ("java", get_dir("java")),
            ("resources", get_dir("base") / "resources")
        ]
        ok = _index_and_delete_targets(targets, progress_callback=progress_callback, log_callback=log_callback)
        if ok:
            try:
                cfg = load_launcher_config()
                changed = False
                for p_entry in (cfg.get("profiles") or {}).values():
                    if isinstance(p_entry, dict) and p_entry.get("downloaded_latest_configs"):
                        p_entry["downloaded_latest_configs"] = []
                        changed = True
                if changed:
                    save_launcher_config(cfg)
            except Exception:
                pass
        return ok
    except Exception:
        return False


# Account cache, Xbox/Minecraft texture caching, and Quick Play helpers live in dedicated modules
from accounts import (
    _deduplicate_accounts,
    calculate_locator_bar_color,
    clear_auth_cache,
    clear_texture_cache,
    fetch_player_textures,
    get_active_profile_id,
    get_auth_cache,
    load_accounts,
    save_accounts,
    save_auth_cache,
    save_auth_cache_for_profile,
)
from quick_play import (
    _discover_worlds_in_dir,
    fetch_realms_options,
    get_quick_play_options,
)

def get_process_tree_pids(parent_pid: int) -> set:
    """Return parent_pid plus all descendant child PIDs on Windows."""
    if os.name != 'nt' or not parent_pid:
        return {parent_pid} if parent_pid else set()
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32

        TH32CS_SNAPPROCESS = 0x00000002
        class PROCESSENTRY32(ctypes.Structure):
            _fields_ = [
                ('dwSize', wintypes.DWORD),
                ('cntUsage', wintypes.DWORD),
                ('th32ProcessID', wintypes.DWORD),
                ('th32DefaultHeapID', ctypes.c_size_t),
                ('th32ModuleID', wintypes.DWORD),
                ('cntThreads', wintypes.DWORD),
                ('th32ParentProcessID', wintypes.DWORD),
                ('pcPriClassBase', wintypes.LONG),
                ('dwFlags', wintypes.DWORD),
                ('szExeFile', ctypes.c_char * 260)
            ]

        h_snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if h_snap == -1 or h_snap == 0:
            return {parent_pid}

        pe = PROCESSENTRY32()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32)

        children_map = {}
        if kernel32.Process32First(h_snap, ctypes.byref(pe)):
            while True:
                p_id = int(pe.th32ProcessID)
                pp_id = int(pe.th32ParentProcessID)
                children_map.setdefault(pp_id, []).append(p_id)
                if not kernel32.Process32Next(h_snap, ctypes.byref(pe)):
                    break
        kernel32.CloseHandle(h_snap)

        all_pids = set()
        queue = [parent_pid]
        while queue:
            curr = queue.pop(0)
            all_pids.add(curr)
            for ch in children_map.get(curr, []):
                if ch not in all_pids:
                    queue.append(ch)
        return all_pids
    except Exception:
        return {parent_pid} if parent_pid else set()


def is_minecraft_window_visible(pid: int = None, version: str = None) -> bool:
    """Return True if an actual visible top-level game window exists for the given PID tree or Minecraft version."""
    if platform.system() == 'Darwin':
        try:
            cmd = [
                'osascript', '-e',
                f'''
                tell application "System Events"
                    if {pid or 0} > 0 then
                        set procs to every process whose unix id is {pid or 0}
                        if (count of procs) > 0 then
                            return (count of (every window of (item 1 of procs))) > 0
                        end if
                    end if
                    set mcProcs to (every process whose name contains "java" or name contains "Minecraft")
                    repeat with p in mcProcs
                        if (count of (every window of p)) > 0 then
                            return true
                        end if
                    end repeat
                    return false
                end tell
                '''
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=1)
            return 'true' in res.stdout.lower()
        except Exception:
            return False

    if os.name != 'nt':
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32

        pids = get_process_tree_pids(pid) if pid else set()
        found = [False]

        def enum_cb(hwnd, _):
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True

                length = user32.GetWindowTextLengthW(hwnd)
                title = ""
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    title = buf.value

                win_pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
                w_pid = int(win_pid.value)

                # If pid was provided, window must belong to that process tree
                if pids:
                    if w_pid not in pids:
                        return True
                else:
                    # No pid provided: check if title has Minecraft
                    if "Minecraft" not in title:
                        return True

                rect = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                w = rect.right - rect.left
                h = rect.bottom - rect.top
                # Normal Minecraft game window is at least 250x200
                if w >= 250 and h >= 200:
                    found[0] = True
                    return False
            except Exception:
                pass
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
        return found[0]
    except Exception:
        return False


def is_fullscreen_app_active(exclude_pid: int = None) -> bool:
    """Return True when a third-party/game fullscreen window is in the foreground."""
    import platform
    my_pid = int(exclude_pid or os.getpid())
    if platform.system() == 'Darwin':
        try:
            cmd = [
                'osascript', '-e',
                'tell application "System Events" to get value of attribute "AXFullScreen" '
                'of front window of (first process whose frontmost is true)'
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=0.6)
            return 'true' in res.stdout.lower()
        except Exception:
            return False

    if os.name != 'nt':
        return False

    try:
        import ctypes
        from ctypes import wintypes

        # 1. Inspect the foreground window first so our own launcher or desktop windows never pause the UI
        user32 = ctypes.windll.user32
        fg = user32.GetForegroundWindow()
        if not fg or not user32.IsWindowVisible(fg) or user32.IsIconic(fg):
            return False

        fg_pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid))
        if int(fg_pid.value) == my_pid:
            return False

        cls_buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(fg, cls_buf, 128)
        if cls_buf.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            return False

        # Skip UWP/system cloaked windows or floating tool windows
        try:
            cloaked = ctypes.c_int(0)
            if ctypes.windll.dwmapi.DwmGetWindowAttribute(fg, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value:
                return False
        except Exception:
            pass
        ex_style = user32.GetWindowLongW(fg, -20)  # GWL_EXSTYLE
        if ex_style & 0x00000080:  # WS_EX_TOOLWINDOW
            return False

        # 2. Native Windows D3D exclusive fullscreen / presentation state (ignore QUNS_BUSY=2 which triggers under Focus Assist/desktop)
        try:
            state = ctypes.c_int(0)
            hr = ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
            if hr == 0 and state.value in (3, 4):  # QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE
                return True
        except Exception:
            pass

        # 3. Borderless fullscreen check against nearest monitor, excluding normal maximized captioned desktop apps
        style = user32.GetWindowLongW(fg, -16)  # GWL_STYLE
        has_caption = (style & 0x00C00000) == 0x00C00000  # WS_CAPTION
        if user32.IsZoomed(fg) and has_caption:
            return False

        win_rect = wintypes.RECT()
        if not user32.GetWindowRect(fg, ctypes.byref(win_rect)):
            return False

        class MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        hmon = user32.MonitorFromWindow(fg, 2)  # MONITOR_DEFAULTTONEAREST
        if not hmon:
            return False
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            return False

        mon = mi.rcMonitor
        return (
            win_rect.left <= mon.left + 2
            and win_rect.top <= mon.top + 2
            and win_rect.right >= mon.right - 2
            and win_rect.bottom >= mon.bottom - 2
        )
    except Exception:
        return False


# Cross-platform shortcuts and Windows linked MSA discovery live in dedicated modules
from accounts import get_windows_linked_microsoft_accounts
from shortcuts import (
    _WIN_SHELL_CS,
    create_macos_shortcut,
    create_windows_shortcut,
    create_windows_shortcut_detailed,
    get_applications_dir,
    get_desktop_dir,
    get_start_menu_programs_dir,
)

def is_allowed_by_rules(rules: list) -> bool:
    """Evaluates Mojang version.json rules for OS, architecture, and features."""
    import platform
    if not rules:
        return True

    sysname = platform.system().lower()
    if sysname == 'windows':
        os_name = 'windows'
    elif sysname == 'darwin':
        os_name = 'osx'
    else:
        os_name = 'linux'

    is_64bit = sys.maxsize > 2**32
    machine = platform.machine().lower()
    is_arm = 'arm' in machine or 'aarch' in machine

    first_rule = rules[0]
    if first_rule.get('action') == 'disallow' and ('os' in first_rule or 'features' in first_rule):
        allowed = True
    else:
        allowed = False

    for rule in rules:
        action = rule.get('action', 'allow')
        if 'features' in rule:
            continue
        os_rule = rule.get('os')
        match = True
        if isinstance(os_rule, dict):
            if 'name' in os_rule and os_rule['name'] != os_name:
                match = False
            if 'arch' in os_rule:
                req_arch = os_rule['arch'].lower()
                if req_arch == 'x86' and (is_64bit or is_arm):
                    match = False
                elif req_arch in ('x64', 'x86_64', 'amd64') and (not is_64bit or is_arm):
                    match = False
                elif ('arm' in req_arch or 'aarch' in req_arch) and not is_arm:
                    match = False
            if 'version' in os_rule and sysname == 'darwin':
                ver_pattern = os_rule['version']
                # Older Mojang manifests hardcoded ^10\. for all macOS versions before Big Sur (macOS 11.0+)
                if ver_pattern != '^10\\.' and ver_pattern != r'^10\.':
                    import re
                    mac_ver = platform.mac_ver()[0]
                    if mac_ver and not re.search(ver_pattern, mac_ver):
                        match = False
        if match:
            allowed = (action == 'allow')

    return allowed


# Profile management, mod helpers, and external launcher importers live in dedicated modules
from download_mods import _inspect_jar_mod_hint, import_mods_to_profile
from profiles import (
    _create_os_dir_link,
    _is_reparse_or_symlink,
    _remove_link_only,
    _sync_dir_newer,
    build_profile_dirs,
    duplicate_profile_in_config,
    enforce_single_version_for_profile,
    ensure_profile_links,
    get_profile_launch_settings,
    get_profile_stats,
    inspect_profile_directory_links,
    link_profile_subfolder,
    rename_profile_in_config,
    safe_profile_folder_name,
    sync_profile_mirror_links_back,
    unlink_profile_subfolder,
)
from importers import (
    _OFFICIAL_INTERNAL_DIRS,
    _copy_merge_tree,
    _detect_version_meta_from_dir,
    _is_opaque_profile_id,
    _looks_like_mc_root_dir,
    _parse_jvm_ram_mb,
    _read_modrinth_app_db_profiles,
    _safe_exists,
    _safe_is_dir,
    _safe_is_file,
    _safe_iterdir,
    _safe_resolve,
    analyze_import_directory,
    import_profile_from_directory,
    import_worlds_to_profile,
    parse_official_launcher_profiles,
)

from config import (
    add_pending_install_items,
    format_latest_config_label,
    format_latest_config_short_tag,
    get_downloaded_latest_configs,
    get_pending_install_queue,
    make_install_queue_id,
    make_latest_config_id,
    record_downloaded_latest_config,
    remove_pending_install_items,
    save_pending_install_queue,
)

def collect_version_parent_ids(version_id: str, profile_name: str = None) -> set[str]:
    """Return transitive inheritsFrom / jar parent version IDs required on disk for `version_id`."""
    parents: set[str] = set()
    if not version_id:
        return parents
    search_dirs: list[Path] = []
    for d_kind in ("versions", "base"):
        try:
            p = get_dir(d_kind, profile_name=profile_name)
            cand = p if d_kind == "versions" else (p / "versions")
            if cand.exists() and cand not in search_dirs:
                search_dirs.append(cand)
        except Exception:
            pass

    queue = [str(version_id)]
    visited = {str(version_id)}
    while queue:
        cur = queue.pop(0)
        raw = None
        for sd in search_dirs:
            for jp in (sd / cur / f"{cur}.json", sd / f"{cur}.json"):
                if jp.is_file():
                    try:
                        loaded = json.loads(jp.read_text(encoding="utf-8", errors="ignore"))
                        if isinstance(loaded, dict):
                            raw = loaded
                            break
                    except Exception:
                        pass
            if raw is not None:
                break
        if not isinstance(raw, dict):
            continue
        for key in ("inheritsFrom", "jar"):
            pval = str(raw.get(key) or "").strip()
            if pval and pval not in visited:
                visited.add(pval)
                parents.add(pval)
                queue.append(pval)
    return parents


from config import (
    get_explicit_downloaded_versions,
    get_hidden_dependency_versions,
    mark_first_time_setup_done,
    needs_first_time_setup,
    record_downloaded_dependency_version,
    record_downloaded_explicit_version,
)
from importers import discover_external_installations

def inspect_and_switch_options_to_opengl(
    base_dir: Path,
    force_apply: Optional[bool] = None,
    extra_vulkan_failed: bool = False,
    last_exit_code: Optional[int] = None,
    acknowledged_log_mtime: Optional[float] = None,
) -> dict:
    """
    Inspect `base_dir / options.txt` and `logs / latest.log` for Vulkan incompatibilities
    or unclean startups (such as -1073741819 SDL/Vulkan crashes) and optionally switch
    preferred graphics backend settings to OpenGL.
    """
    import re as _re

    bdir = Path(base_dir)
    options_txt = bdir / "options.txt"
    latest_log = bdir / "logs" / "latest.log"

    opt_content = ""
    has_options = options_txt.is_file()
    if has_options:
        try:
            opt_content = options_txt.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            opt_content = ""

    has_pref_opengl = bool(_re.search(r'(?im)^\s*preferredGraphicsBackend\s*:\s*["\']?opengl["\']?\s*$', opt_content))
    has_api_opengl = bool(_re.search(r'(?im)^\s*graphicsApiPreference\s*:\s*["\']?(?:prefer_)?opengl["\']?\s*$', opt_content))
    already_opengl = has_pref_opengl or has_api_opengl

    has_non_opengl_pref = bool(_re.search(r'(?im)^\s*preferredGraphicsBackend\s*:\s*["\']?(?:default|vulkan)["\']?\s*$', opt_content))
    has_non_opengl_api = bool(_re.search(r'(?im)^\s*graphicsApiPreference\s*:\s*["\']?(?:default|prefer_vulkan|vulkan)["\']?\s*$', opt_content))
    has_any_pref = bool(_re.search(r'(?im)^\s*preferredGraphicsBackend\s*:', opt_content))
    has_any_api = bool(_re.search(r'(?im)^\s*graphicsApiPreference\s*:', opt_content))
    has_unclean = bool(_re.search(r'(?im)^\s*startedCleanly\s*:\s*false\s*$', opt_content))

    log_vulkan_failed = False
    log_mtime = None
    if latest_log.is_file():
        try:
            log_mtime = latest_log.stat().st_mtime
            if acknowledged_log_mtime is None or abs(log_mtime - float(acknowledged_log_mtime)) > 0.5:
                with open(latest_log, "rb") as lf:
                    chunk = lf.read(262144).decode("utf-8", errors="ignore")
                if (
                    "Failed to create backend Vulkan" in chunk
                    or "does not support Vulkan" in chunk
                    or ("does not support required features" in chunk and "Vulkan" in chunk)
                ):
                    log_vulkan_failed = True
        except Exception:
            pass

    access_violation = last_exit_code in (-1073741819, 3221225477, -1073740791)
    needs_switch = (
        not already_opengl
        and (
            (has_unclean and (has_non_opengl_pref or has_non_opengl_api or not has_options or (not has_any_pref and not has_any_api)))
            or log_vulkan_failed
            or bool(extra_vulkan_failed)
            or (access_violation and (has_non_opengl_pref or has_non_opengl_api or not has_options or (not has_any_pref and not has_any_api)))
        )
    )

    reason = ""
    if log_vulkan_failed or extra_vulkan_failed:
        reason = "vulkan_unsupported"
    elif access_violation:
        reason = "graphics_crash"
    elif has_unclean:
        reason = "unclean_startup"

    changed = False
    if force_apply is True and needs_switch:
        new_content = opt_content
        if has_any_pref:
            new_content = _re.sub(
                r'(?im)^(\s*preferredGraphicsBackend\s*:\s*).*$',
                r'\1"opengl"',
                new_content,
            )
        if has_any_api:
            new_content = _re.sub(
                r'(?im)^(\s*graphicsApiPreference\s*:\s*).*$',
                r'\1prefer_opengl',
                new_content,
            )
        if not has_any_pref and not has_any_api:
            sep = "" if (not new_content or new_content.endswith("\n")) else "\n"
            new_content = f'{new_content}{sep}preferredGraphicsBackend:"opengl"\n'
        new_content = _re.sub(r'(?im)^(\s*startedCleanly\s*:\s*)false(\s*)$', r'\1true\2', new_content)
        try:
            bdir.mkdir(parents=True, exist_ok=True)
            options_txt.write_text(new_content, encoding="utf-8")
            changed = True
        except Exception:
            changed = False
    elif force_apply is False and has_options and has_unclean:
        try:
            new_content = _re.sub(r'(?im)^(\s*startedCleanly\s*:\s*)false(\s*)$', r'\1true\2', opt_content)
            if new_content != opt_content:
                options_txt.write_text(new_content, encoding="utf-8")
                changed = True
        except Exception:
            pass

    return {
        "needs_prompt": bool(needs_switch),
        "reason": reason,
        "changed": changed,
        "already_opengl": already_opengl,
        "has_unclean": has_unclean,
        "log_vulkan_failed": log_vulkan_failed,
        "log_mtime": log_mtime,
    }


if __name__ == "__main__":
    import argparse
    import sys
    parser = argparse.ArgumentParser(
        description="Minecraft Launcher Utilities CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python utils.py --dirs
  python utils.py --accounts
  python utils.py --versions
  python utils.py --windows-accounts
"""
    )
    parser.add_argument("--dirs", action="store_true", help="Print configured launcher directories")
    parser.add_argument("--accounts", action="store_true", help="List saved launcher profiles and active profile")
    parser.add_argument("--versions", action="store_true", help="List downloaded Minecraft versions")
    parser.add_argument("--windows-accounts", action="store_true", help="List personal Microsoft accounts linked with Windows")

    if len(sys.argv) == 1:
        parser.print_help()
        sys.exit(0)

    args = parser.parse_args()

    if args.dirs:
        print("[Launcher Directories]")
        for dname in ("base", "versions", "assets", "libraries", "natives", "java", "profiles", "shortcuts", "source"):
            print(f"  {dname:12}: {get_dir(dname)}")

    if args.accounts:
        accs = load_accounts() or {}
        active = accs.get("active_profile", "None")
        profs = accs.get("profiles", {})
        print(f"[Launcher Accounts] Active: {active} ({len(profs)} profiles)")
        for pid, pdata in profs.items():
            uname = pdata.get("mc_username", "Unknown")
            email = pdata.get("msa_email", "")
            gt = pdata.get("xbox_gamertag", "")
            print(f"  * {uname} (Profile: {pid}, Email: {email}, Xbox: {gt})")

    if args.versions:
        vers = get_downloaded_versions()
        print(f"[Downloaded Versions] ({len(vers)} total)")
        for v in vers:
            print(f"  - {v}")

    if args.windows_accounts:
        linked = get_windows_linked_microsoft_accounts()
        print(f"[Windows-Linked Microsoft Accounts] ({len(linked)} total)")
        for a in linked:
            em = a.get("email", "")
            gt = a.get("xbox_gamertag", "")
            mc = a.get("mc_username", "")
            print(f"  - {em} (Minecraft: {mc or 'Not yet logged in'}, Xbox: {gt or 'N/A'})")



