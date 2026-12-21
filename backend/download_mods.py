#!/usr/bin/env python3
"""
Standalone & importable Minecraft mod manager and Modrinth v2 downloader for FastMCL.

Standalone usage:
  python backend/download_mods.py
  python backend/download_mods.py --list --profile Default
  python backend/download_mods.py --search sodium --mc-version 1.21.4 --loader fabric
  python backend/download_mods.py --download sodium --mc-version 1.21.4 --loader fabric
  python backend/download_mods.py --enable sodium-fabric-0.6.5.jar.disabled
  python backend/download_mods.py --import C:\\path\\to\\mods
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import zipfile
from collections import deque
from pathlib import Path
from typing import Callable, Optional

_pkg_dir = Path(__file__).resolve().parent
_root_dir = _pkg_dir.parent if _pkg_dir.name == "backend" else _pkg_dir
for _p in (str(_pkg_dir), str(_root_dir)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from config import ensure_utf8_stdio, runtime_get_dir  # noqa: E402

MODRINTH_API_BASE = "https://api.modrinth.com/v2"
MODRINTH_USER_AGENT = "cloudyhair6/FastMCL/1.0 (https://github.com/cloudyhair6)"

_modrinth_session = None


def _get_session():
    global _modrinth_session
    if _modrinth_session is None:
        import requests
        import requests.adapters

        s = requests.Session()
        adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        s.headers.update({"User-Agent": MODRINTH_USER_AGENT})
        _modrinth_session = s
    return _modrinth_session


def _inspect_jar_mod_hint(jar_path: Path) -> Optional[str]:
    """Return loader hint ('fabric', 'quilt', 'neoforge', 'forge') if jar looks like a mod archive."""
    try:
        with zipfile.ZipFile(jar_path, "r") as z:
            names = set(z.namelist())
            if "quilt.mod.json" in names:
                return "quilt"
            if "fabric.mod.json" in names:
                return "fabric"
            if "META-INF/neoforge.mods.toml" in names:
                return "neoforge"
            if "META-INF/mods.toml" in names or "mcmod.info" in names:
                return "forge"
    except Exception:
        pass
    return None


def _resolve_mods_dir(profile_name: Optional[str] = None, mods_dir: Optional[Path] = None) -> Path:
    if mods_dir is not None:
        return Path(mods_dir)
    return runtime_get_dir("mods", profile_name=profile_name)


def import_mods_to_profile(
    sources: list,
    profile_name: Optional[str] = None,
    mods_dir: Optional[Path] = None,
) -> tuple[list[str], list[str]]:
    """
    Copy selected .jar/.jar.disabled mod files or folders of mods into the profile's mods/ folder.
    Returns `(imported_filenames, detected_loader_hints)`.
    """
    target_mods_dir = _resolve_mods_dir(profile_name=profile_name, mods_dir=mods_dir)
    target_mods_dir.mkdir(parents=True, exist_ok=True)
    imported: list[str] = []
    hints: list[str] = []

    def _collect(p: Path):
        if p.is_file() and (p.suffix.lower() in (".jar", ".zip") or p.name.lower().endswith(".jar.disabled")):
            dest = target_mods_dir / p.name
            if not dest.exists():
                shutil.copy2(str(p), str(dest))
            imported.append(p.name)
            if p.suffix.lower() == ".jar":
                h = _inspect_jar_mod_hint(p)
                if h and h not in hints:
                    hints.append(h)
        elif p.is_dir():
            scan = p / "mods" if (p / "mods").is_dir() else p
            for ch in sorted(scan.iterdir(), key=lambda x: x.name.lower()):
                if ch.is_file():
                    _collect(ch)

    for raw in sources:
        _collect(Path(raw))
    return imported, hints


def list_installed_mods(profile_name: Optional[str] = None, mods_dir: Optional[Path] = None) -> list[dict]:
    """List installed mods (.jar / .jar.disabled / .zip) in the target profile's mods folder."""
    target_mods_dir = _resolve_mods_dir(profile_name=profile_name, mods_dir=mods_dir)
    if not target_mods_dir.is_dir():
        return []
    items: list[dict] = []
    for f in sorted(target_mods_dir.iterdir(), key=lambda x: x.name.lower()):
        if not f.is_file():
            continue
        low = f.name.lower()
        enabled = low.endswith(".jar") or low.endswith(".zip")
        disabled = low.endswith(".jar.disabled") or low.endswith(".zip.disabled")
        if not enabled and not disabled:
            continue
        loader_hint = _inspect_jar_mod_hint(f) if (low.endswith(".jar") or low.endswith(".jar.disabled")) else None
        try:
            size_bytes = f.stat().st_size
        except OSError:
            size_bytes = 0
        items.append({
            "filename": f.name,
            "path": str(f),
            "enabled": enabled,
            "loader": loader_hint or "unknown",
            "size_bytes": size_bytes,
        })
    return items


def set_mod_enabled(
    filename: str,
    enabled: bool,
    profile_name: Optional[str] = None,
    mods_dir: Optional[Path] = None,
) -> tuple[bool, str]:
    """Enable or disable an installed mod by toggling `.disabled` suffix."""
    target_mods_dir = _resolve_mods_dir(profile_name=profile_name, mods_dir=mods_dir)
    src = target_mods_dir / Path(filename).name
    if not src.is_file():
        alt_name = src.name[:-9] if src.name.lower().endswith(".disabled") else f"{src.name}.disabled"
        alt = target_mods_dir / alt_name
        if alt.is_file():
            src = alt
        else:
            return False, f"Mod file not found: {src}"

    if enabled:
        if not src.name.lower().endswith(".disabled"):
            return True, f"Already enabled: {src.name}"
        dest = src.with_name(src.name[:-9])
    else:
        if src.name.lower().endswith(".disabled"):
            return True, f"Already disabled: {src.name}"
        dest = src.with_name(f"{src.name}.disabled")

    try:
        src.rename(dest)
        return True, f"{'Enabled' if enabled else 'Disabled'} {dest.name}"
    except Exception as e:
        return False, str(e)


def remove_mod(
    filename: str,
    profile_name: Optional[str] = None,
    mods_dir: Optional[Path] = None,
) -> tuple[bool, str]:
    """Delete an installed mod file from the profile's mods folder."""
    target_mods_dir = _resolve_mods_dir(profile_name=profile_name, mods_dir=mods_dir)
    target = target_mods_dir / Path(filename).name
    if not target.is_file():
        return False, f"Mod file not found: {target}"
    try:
        target.unlink()
        return True, f"Removed {target.name}"
    except Exception as e:
        return False, str(e)


def _normalize_loader_slug(loader: Optional[str]) -> Optional[str]:
    if not loader:
        return None
    low = str(loader).strip().lower().replace("_", "-")
    if low in ("", "none", "vanilla"):
        return None
    mapping = {
        "legacy-fabric": "fabric",
        "babric": "fabric",
        "bta-babric": "fabric",
        "ornithe": "fabric",
    }
    return mapping.get(low, low)


def search_modrinth_mods(
    query: str = "",
    mc_version: Optional[str] = None,
    loader: Optional[str] = None,
    limit: int = 15,
    offset: int = 0,
    index: str = "relevance",
    project_type: str = "mod",
) -> list[dict]:
    """Search Modrinth v2 mods filtered by optional Minecraft version and mod loader."""
    sess = _get_session()
    facets = [[f"project_type:{project_type}"]]
    norm_loader = _normalize_loader_slug(loader)
    if norm_loader:
        facets.append([f"categories:{norm_loader}"])
    if mc_version and not str(mc_version).startswith("latest"):
        facets.append([f"versions:{mc_version}"])

    params = {
        "query": str(query or ""),
        "limit": max(1, min(int(limit), 100)),
        "offset": max(0, int(offset)),
        "index": index,
        "facets": json.dumps(facets),
    }
    resp = sess.get(f"{MODRINTH_API_BASE}/search", params=params, timeout=12)
    resp.raise_for_status()
    data = resp.json() or {}
    results = []
    for hit in data.get("hits") or []:
        results.append({
            "project_id": hit.get("project_id") or "",
            "slug": hit.get("slug") or "",
            "title": hit.get("title") or hit.get("slug") or "",
            "description": hit.get("description") or "",
            "author": hit.get("author") or "",
            "downloads": int(hit.get("downloads") or 0),
            "categories": list(hit.get("categories") or []),
            "versions": list(hit.get("versions") or []),
            "icon_url": hit.get("icon_url") or "",
            "latest_version": hit.get("latest_version") or "",
        })
    return results


def get_mod_versions(
    project_id_or_slug: str,
    mc_version: Optional[str] = None,
    loader: Optional[str] = None,
    featured_only: Optional[bool] = None,
) -> list[dict]:
    """Fetch matching Modrinth version records for a project slug or ID."""
    sess = _get_session()
    params = {}
    norm_loader = _normalize_loader_slug(loader)
    if norm_loader:
        params["loaders"] = json.dumps([norm_loader])
    if mc_version and not str(mc_version).startswith("latest"):
        params["game_versions"] = json.dumps([str(mc_version)])
    if featured_only is not None:
        params["featured"] = "true" if featured_only else "false"

    resp = sess.get(f"{MODRINTH_API_BASE}/project/{project_id_or_slug}/version", params=params, timeout=12)
    resp.raise_for_status()
    versions = resp.json()
    return versions if isinstance(versions, list) else []


def _pick_primary_file(version_rec: dict) -> Optional[dict]:
    files = version_rec.get("files") or []
    for f in files:
        if f.get("primary"):
            return f
    for f in files:
        if str(f.get("filename") or "").lower().endswith(".jar"):
            return f
    return files[0] if files else None


def _verify_file_hashes(path: Path, hashes: dict) -> bool:
    if not isinstance(hashes, dict) or not hashes:
        return True
    for algo in ("sha512", "sha1"):
        expected = hashes.get(algo)
        if not expected:
            continue
        try:
            with open(path, "rb") as f:
                if hasattr(hashlib, "file_digest"):
                    actual = hashlib.file_digest(f, algo).hexdigest()
                else:
                    h = hashlib.new(algo)
                    for chunk in iter(lambda: f.read(131072), b""):
                        h.update(chunk)
                    actual = h.hexdigest()
            return actual.lower() == str(expected).lower()
        except Exception:
            return False
    return True


def _download_version_file(
    file_entry: dict,
    dest_dir: Path,
    progress_callback: Optional[Callable[[int, str], None]] = None,
) -> Path:
    raw_name = Path(str(file_entry.get("filename") or "mod.jar")).name
    safe_name = re.sub(r'[<>:"/\\|?*]+', "_", raw_name) or "mod.jar"
    dest_path = dest_dir / safe_name
    hashes = file_entry.get("hashes") or {}

    if dest_path.is_file() and dest_path.stat().st_size > 0 and _verify_file_hashes(dest_path, hashes):
        return dest_path

    url = str(file_entry.get("url") or "")
    if not url:
        raise ValueError(f"Missing download URL for {safe_name}")

    sess = _get_session()
    tmp_path = dest_path.with_name(f"{dest_path.name}.tmp")
    dest_dir.mkdir(parents=True, exist_ok=True)
    with sess.get(url, stream=True, timeout=30) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get("content-length", 0))
        done = 0
        with open(tmp_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    f.write(chunk)
                    done += len(chunk)
                    if progress_callback and total:
                        progress_callback(int(done * 100 / total), f"Downloading {safe_name}...")

    if not _verify_file_hashes(tmp_path, hashes):
        tmp_path.unlink(missing_ok=True)
        raise IOError(f"Hash verification failed for downloaded mod {safe_name}")
    os.replace(str(tmp_path), str(dest_path))
    return dest_path


def download_mod(
    project_id_or_slug: str,
    mc_version: Optional[str] = None,
    loader: Optional[str] = None,
    version_id: Optional[str] = None,
    profile_name: Optional[str] = None,
    mods_dir: Optional[Path] = None,
    install_dependencies: bool = True,
    progress_callback: Optional[Callable[[int, str], None]] = None,
) -> dict:
    """
    Download a Modrinth mod (and optionally its required Modrinth dependencies) into the profile's mods/ folder.
    Returns summary dict with `downloaded` file paths and `skipped`/`errors`.
    """
    target_mods_dir = _resolve_mods_dir(profile_name=profile_name, mods_dir=mods_dir)
    target_mods_dir.mkdir(parents=True, exist_ok=True)

    sess = _get_session()
    queue = deque([("project", project_id_or_slug, version_id)])
    visited_projects: set[str] = set()
    visited_versions: set[str] = set()
    downloaded: list[dict] = []
    errors: list[str] = []

    while queue:
        kind, ref_proj, ref_ver = queue.popleft()
        try:
            ver_rec = None
            if ref_ver and ref_ver not in visited_versions:
                r = sess.get(f"{MODRINTH_API_BASE}/version/{ref_ver}", timeout=12)
                if r.status_code == 200:
                    ver_rec = r.json()
            if ver_rec is None and ref_proj:
                if ref_proj in visited_projects:
                    continue
                versions = get_mod_versions(ref_proj, mc_version=mc_version, loader=loader)
                if not versions and (mc_version or loader):
                    # Retry without strict version/loader filter if a dependency targets broad range
                    versions = get_mod_versions(ref_proj)
                if not versions:
                    errors.append(f"No compatible version found on Modrinth for '{ref_proj}' (MC={mc_version or 'any'}, loader={loader or 'any'})")
                    continue
                # Prefer release versions over beta/alpha when available
                releases = [v for v in versions if v.get("version_type") == "release"]
                ver_rec = releases[0] if releases else versions[0]

            if not isinstance(ver_rec, dict):
                continue
            proj_id = str(ver_rec.get("project_id") or ref_proj or "")
            ver_id = str(ver_rec.get("id") or "")
            if proj_id:
                if proj_id in visited_projects:
                    continue
                visited_projects.add(proj_id)
            if ver_id:
                visited_versions.add(ver_id)

            f_entry = _pick_primary_file(ver_rec)
            if not f_entry:
                errors.append(f"No downloadable jar listed for {ref_proj or ver_id}")
                continue

            out_path = _download_version_file(f_entry, target_mods_dir, progress_callback=progress_callback)
            downloaded.append({
                "project_id": proj_id,
                "version_id": ver_id,
                "version_number": ver_rec.get("version_number") or "",
                "filename": out_path.name,
                "path": str(out_path),
                "is_dependency": bool(kind == "dep"),
            })

            if install_dependencies:
                for dep in ver_rec.get("dependencies") or []:
                    if not isinstance(dep, dict):
                        continue
                    if dep.get("dependency_type") != "required":
                        continue
                    dep_proj = dep.get("project_id")
                    dep_ver = dep.get("version_id")
                    if dep_proj and dep_proj in visited_projects:
                        continue
                    if dep_proj or dep_ver:
                        queue.append(("dep", dep_proj, dep_ver))
        except Exception as e:
            errors.append(f"{ref_proj or ref_ver}: {e}")

    return {
        "mods_dir": str(target_mods_dir),
        "downloaded": downloaded,
        "errors": errors,
        "success": bool(downloaded) and not any(
            not d.get("is_dependency") for d in []
        ) if False else (len(downloaded) > 0 and len(errors) == 0),
    }


def main() -> int:
    import argparse

    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="FastMCL Mod Manager & Modrinth Downloader",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python backend/download_mods.py --list --profile Default
  python backend/download_mods.py --search "sodium" --mc-version 1.21.4 --loader fabric
  python backend/download_mods.py --download sodium lithium --mc-version 1.21.4 --loader fabric
  python backend/download_mods.py --enable sodium-fabric-0.6.5.jar.disabled
""",
    )
    parser.add_argument("--profile", help="Target profile name (defaults to active profile)")
    parser.add_argument("--mods-dir", help="Explicit mods directory override")
    parser.add_argument("--list", action="store_true", help="List installed mods (default when no action given)")
    parser.add_argument("--search", metavar="QUERY", help="Search Modrinth mods")
    parser.add_argument("--versions", metavar="SLUG_OR_ID", help="List Modrinth versions for a project")
    parser.add_argument("--download", nargs="+", metavar="SLUG_OR_ID", help="Download Modrinth mod(s) + required deps")
    parser.add_argument("--mc-version", help="Minecraft version filter (e.g. 1.21.4)")
    parser.add_argument("--loader", help="Mod loader filter (fabric, neoforge, forge, quilt)")
    parser.add_argument("--no-deps", action="store_true", help="Skip required dependency downloads")
    parser.add_argument("--limit", type=int, default=15, help="Max results for --search / --versions")
    parser.add_argument("--import", dest="import_paths", nargs="+", metavar="PATH", help="Import local .jar/.zip files or folders")
    parser.add_argument("--enable", metavar="FILENAME", help="Enable a .disabled mod file")
    parser.add_argument("--disable", metavar="FILENAME", help="Disable an active .jar mod file")
    parser.add_argument("--remove", metavar="FILENAME", help="Delete an installed mod file")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    mods_dir_p = Path(args.mods_dir) if args.mods_dir else None

    if args.search is not None:
        hits = search_modrinth_mods(
            args.search, mc_version=args.mc_version, loader=args.loader, limit=args.limit
        )
        if args.json:
            print(json.dumps(hits, indent=2))
        else:
            print(f"Modrinth Search '{args.search}' ({len(hits)} result(s)):")
            for h in hits:
                print(f"  {h['slug']} ({h['title']}) | {h['downloads']:,} downloads | {h['description'][:70]}")
        return 0

    if args.versions:
        vers = get_mod_versions(args.versions, mc_version=args.mc_version, loader=args.loader)[: args.limit]
        if args.json:
            print(json.dumps(vers, indent=2))
        else:
            print(f"Modrinth Versions for {args.versions} ({len(vers)} shown):")
            for v in vers:
                loaders_str = ",".join(v.get("loaders") or [])
                gvs = ",".join((v.get("game_versions") or [])[:4])
                print(f"  {v.get('version_number')} ({v.get('version_type')}) | loaders={loaders_str} | mc={gvs} | id={v.get('id')}")
        return 0

    if args.download:
        summary = {"downloaded": [], "errors": [], "mods_dir": str(_resolve_mods_dir(args.profile, mods_dir_p))}
        for mod_ref in args.download:
            res = download_mod(
                mod_ref,
                mc_version=args.mc_version,
                loader=args.loader,
                profile_name=args.profile,
                mods_dir=mods_dir_p,
                install_dependencies=not args.no_deps,
            )
            summary["downloaded"].extend(res.get("downloaded") or [])
            summary["errors"].extend(res.get("errors") or [])
        if args.json:
            print(json.dumps(summary, indent=2))
        else:
            for d in summary["downloaded"]:
                tag = "[DEP]" if d.get("is_dependency") else "[MOD]"
                print(f"{tag} Downloaded {d['filename']} -> {d['path']}")
            for err in summary["errors"]:
                print(f"[ERROR] {err}", file=sys.stderr)
        return 0 if not summary["errors"] else 1

    if args.import_paths:
        imported, hints = import_mods_to_profile(args.import_paths, profile_name=args.profile, mods_dir=mods_dir_p)
        if args.json:
            print(json.dumps({"imported": imported, "loader_hints": hints}, indent=2))
        else:
            print(f"Imported {len(imported)} mod(s) (detected loaders: {', '.join(hints) or 'unknown'})")
        return 0

    if args.enable:
        ok, msg = set_mod_enabled(args.enable, True, profile_name=args.profile, mods_dir=mods_dir_p)
        print(msg if ok else f"[Error] {msg}", file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1

    if args.disable:
        ok, msg = set_mod_enabled(args.disable, False, profile_name=args.profile, mods_dir=mods_dir_p)
        print(msg if ok else f"[Error] {msg}", file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1

    if args.remove:
        ok, msg = remove_mod(args.remove, profile_name=args.profile, mods_dir=mods_dir_p)
        print(msg if ok else f"[Error] {msg}", file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1

    # Default: --list
    mods = list_installed_mods(profile_name=args.profile, mods_dir=mods_dir_p)
    target_dir = _resolve_mods_dir(profile_name=args.profile, mods_dir=mods_dir_p)
    if args.json:
        print(json.dumps({"mods_dir": str(target_dir), "mods": mods}, indent=2))
    else:
        print(f"Installed Mods in {target_dir} ({len(mods)} found):")
        for m in mods:
            state = "ON " if m["enabled"] else "OFF"
            print(f"  [{state}] {m['filename']} ({m['loader']}, {m['size_bytes'] // 1024} KB)")
        print("\nUse --search <query> or --download <slug> --mc-version <ver> --loader <loader> to install from Modrinth.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
