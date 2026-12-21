#!/usr/bin/env python3
"""
Quick Play world, server, and Minecraft Realms discovery + direct launch CLI.

Standalone usage:
  python backend/quick_play.py
  python backend/quick_play.py --list --profile Default
  python backend/quick_play.py --worlds --servers
  python backend/quick_play.py --realms
  python backend/quick_play.py --launch --version 1.21.4 --world "New World"
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

_pkg_dir = Path(__file__).resolve().parent
_root_dir = _pkg_dir.parent if _pkg_dir.name == "backend" else _pkg_dir
for _p in (str(_pkg_dir), str(_root_dir)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from config import _active_utils, ensure_utf8_stdio, runtime_get_dir  # noqa: E402


def _discover_worlds_in_dir(root: Path, max_depth: int = 2) -> list[Path]:
    """Find world directories (containing level.dat) up to `max_depth` below `root`, handling custom layouts."""
    found: list[Path] = []
    seen_resolved = set()
    root = Path(root)
    if (root / "level.dat").is_file():
        rp = str(root.resolve())
        seen_resolved.add(rp)
        found.append(root)
        return found

    def _walk(cur: Path, depth: int):
        if depth > max_depth or not cur.is_dir():
            return
        try:
            entries = sorted(cur.iterdir(), key=lambda x: x.name.lower())
        except Exception:
            return
        for item in entries:
            if not item.is_dir():
                continue
            if item.name.lower() in ("assets", "libraries", "versions", "logs", "crash-reports", "natives", "runtime", ".cache"):
                continue
            if (item / "level.dat").is_file():
                rp = str(item.resolve())
                if rp not in seen_resolved:
                    seen_resolved.add(rp)
                    found.append(item)
            elif depth < max_depth:
                _walk(item, depth + 1)

    _walk(root, 1)
    return found


def fetch_realms_options() -> list[dict]:
    import requests

    realms = []
    try:
        u = _active_utils()
        if u is not None and hasattr(u, "get_auth_cache"):
            auth = u.get_auth_cache()
        else:
            import accounts
            auth = accounts.get_auth_cache()

        if auth and "mc_access_token" in auth and "mc_uuid" in auth:
            token = auth["mc_access_token"]
            mc_uuid = auth["mc_uuid"]
            username = auth.get("mc_username", "Player")
            cookies = {
                "sid": f"token:{token}:{mc_uuid}",
                "user": username,
                "version": "1.20.4",
            }
            headers = {
                "Authorization": f"Bearer {token}",
                "User-Agent": "Minecraft/1.20.4",
            }
            r = requests.get("https://pc.realms.minecraft.net/worlds", cookies=cookies, headers=headers, timeout=2.0)
            if r.status_code == 200:
                realms_data = r.json()
                for server in realms_data.get("servers", []):
                    expired = server.get("expired", False)
                    name = server.get("name", "Realm")
                    r_id = server.get("id")
                    disp_str = f"Realm: {name}"
                    if expired:
                        disp_str += " (Expired)"
                    realms.append({
                        "type": "realms",
                        "id": r_id,
                        "display": disp_str,
                        "expired": expired,
                    })
    except Exception:
        pass
    return realms


def get_quick_play_options(minecraft_dir=None, include_realms: bool = True, profile_name: str = None) -> list[dict]:
    options = []

    # 1. Singleplayer Worlds
    saves_dir = Path(minecraft_dir) / "saves" if minecraft_dir and not profile_name else runtime_get_dir("saves", profile_name=profile_name)
    if saves_dir.exists():
        for d in sorted(saves_dir.iterdir(), key=lambda x: x.name.lower()):
            if d.is_dir() and (d / "level.dat").exists():
                icon_file = d / "icon.png"
                options.append({
                    "type": "singleplayer",
                    "id": d.name,
                    "display": f"World: {d.name}",
                    "icon_path": str(icon_file) if icon_file.exists() else None,
                })

    # 2. Multiplayer Servers
    base_dir = Path(minecraft_dir) if minecraft_dir and not profile_name else runtime_get_dir("base", profile_name=profile_name)
    servers_dat = base_dir / "servers.dat"
    if servers_dat.exists():
        try:
            import nbtlib
            nbt_file = nbtlib.load(str(servers_dat))
            if "servers" in nbt_file:
                for server in nbt_file["servers"]:
                    name = str(server.get("name", "Server"))
                    ip = str(server.get("ip", ""))
                    if ip:
                        options.append({
                            "type": "multiplayer",
                            "id": ip,
                            "display": f"Server: {name} ({ip})",
                        })
        except Exception as e:
            print(f"Failed to parse servers.dat: {e}")

    # 3. Realms (optional so UI startup can load Realms asynchronously)
    if include_realms:
        u = _active_utils()
        if u is not None and hasattr(u, "fetch_realms_options") and u.fetch_realms_options is not fetch_realms_options:
            options.extend(u.fetch_realms_options())
        else:
            options.extend(fetch_realms_options())

    return options


def launch_quick_play(
    version_id: str,
    target_type: Optional[str] = None,
    target_id: Optional[str] = None,
    profile_name: Optional[str] = None,
    memory_mb: Optional[int] = None,
) -> bool:
    """Launch Minecraft directly into a world, server, or Realm via command_executor."""
    import command_executor
    from config import runtime_utils

    u = runtime_utils()
    ctx = u.profile_context(profile_name) if profile_name else None
    if ctx is not None:
        with ctx:
            return bool(command_executor.launch_minecraft(
                version_id=version_id,
                quick_play_type=target_type,
                quick_play_id=target_id,
                memory_mb=memory_mb,
            ))
    return bool(command_executor.launch_minecraft(
        version_id=version_id,
        quick_play_type=target_type,
        quick_play_id=target_id,
        memory_mb=memory_mb,
    ))


def main() -> int:
    import argparse

    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="FastMCL Quick Play Explorer & Direct Launcher",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python backend/quick_play.py --list
  python backend/quick_play.py --worlds --servers --profile Default
  python backend/quick_play.py --realms
  python backend/quick_play.py --launch --version 1.21.4 --world "New World"
""",
    )
    parser.add_argument("--profile", help="Target launcher profile (defaults to active profile)")
    parser.add_argument("--list", action="store_true", help="List Quick Play targets (worlds, servers; add --realms for Realms)")
    parser.add_argument("--worlds", action="store_true", help="Show singleplayer worlds")
    parser.add_argument("--servers", action="store_true", help="Show multiplayer servers from servers.dat")
    parser.add_argument("--realms", action="store_true", help="Query Minecraft Realms (requires cached login)")
    parser.add_argument("--launch", action="store_true", help="Launch Minecraft directly with Quick Play")
    parser.add_argument("--version", help="Minecraft version ID for --launch")
    parser.add_argument("--world", help="Singleplayer world folder name for --launch")
    parser.add_argument("--server", help="Multiplayer server host:port for --launch")
    parser.add_argument("--realm", help="Realm ID for --launch")
    parser.add_argument("--memory", type=int, help="Optional RAM limit in MB for --launch")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    if args.launch:
        if not args.version:
            print("[Error] --version is required with --launch", file=sys.stderr)
            return 1
        qtype = None
        qid = None
        if args.world:
            qtype, qid = "singleplayer", args.world
        elif args.server:
            qtype, qid = "multiplayer", args.server
        elif args.realm:
            qtype, qid = "realms", args.realm
        ok = launch_quick_play(
            args.version,
            target_type=qtype,
            target_id=qid,
            profile_name=args.profile,
            memory_mb=args.memory,
        )
        return 0 if ok else 1

    filter_types = set()
    if args.worlds:
        filter_types.add("singleplayer")
    if args.servers:
        filter_types.add("multiplayer")
    if args.realms:
        filter_types.add("realms")

    include_realms = bool(args.realms)
    options = get_quick_play_options(include_realms=include_realms, profile_name=args.profile)
    if filter_types:
        options = [o for o in options if o.get("type") in filter_types]

    if args.json:
        print(json.dumps(options, indent=2))
    else:
        prof_label = args.profile or "Active Profile"
        print(f"Quick Play Options ({prof_label}) - {len(options)} found:")
        for opt in options:
            print(f"  [{opt.get('type')}] {opt.get('display')} (id={opt.get('id')})")
        if not include_realms and not filter_types:
            print("  (Tip: pass --realms to query Realms, or --launch --version <ID> --world <Name>)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
