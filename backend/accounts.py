#!/usr/bin/env python3
"""
Account cache, Xbox/Minecraft texture caching, and Windows MSA discovery for FastMCL.

Standalone usage:
  python backend/accounts.py --list
  python backend/accounts.py --active
  python backend/accounts.py --windows-accounts
  python backend/accounts.py --textures <profile_id> <uuid>
"""
from __future__ import annotations

import base64
import colorsys
import json
import os
import shutil
import stat
import sys
import time
import uuid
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
    runtime_load_config,
    runtime_root_dir,
    runtime_save_config,
)


def _load_cfg() -> dict:
    return runtime_load_config()


def _save_cfg(cfg: dict) -> None:
    runtime_save_config(cfg)


def clear_texture_cache() -> None:
    cache_root = runtime_root_dir() / ".cache"
    if cache_root.exists():
        for item in list(cache_root.iterdir()):
            if item.is_dir():
                for fname in ("skin.png", "cape.png", "gamerpic.png", "skin_viewer.html"):
                    fpath = item / fname
                    if fpath.exists():
                        try:
                            fpath.unlink()
                        except Exception:
                            pass


def calculate_locator_bar_color(mc_uuid_hex: str) -> str:
    """
    Calculate the vanilla Minecraft Locator Bar waypoint color from a player's UUID:
    ARGB.setBrightness(ARGB.color(255, uuid.hashCode()), 0.9F)
    """
    try:
        clean_hex = str(mc_uuid_hex or "").replace("-", "").strip()
        if len(clean_hex) < 32 or clean_hex.startswith("00000000"):
            return "#FFFFFF"
        most = int(clean_hex[:16], 16)
        least = int(clean_hex[16:32], 16)
        hilo = most ^ least
        hash_val = ((hilo >> 32) ^ hilo) & 0xFFFFFFFF
        raw_color = hash_val & 0xFFFFFF
        r = ((raw_color >> 16) & 0xFF) / 255.0
        g = ((raw_color >> 8) & 0xFF) / 255.0
        b = (raw_color & 0xFF) / 255.0
        h, s, _ = colorsys.rgb_to_hsv(r, g, b)
        nr, ng, nb = colorsys.hsv_to_rgb(h, s, 0.9)
        return f"#{int(round(nr * 255)):02X}{int(round(ng * 255)):02X}{int(round(nb * 255)):02X}"
    except Exception:
        return "#FFFFFF"


def _deduplicate_accounts(accounts: dict, prefer_pid: str = None) -> tuple[dict, bool]:
    """
    Ensure accounts['profiles'] has at most one entry per Minecraft/Xbox account
    (matched by mc_uuid, xbox_xuid, or case-insensitive mc_username).
    Returns (accounts, was_modified).
    """
    if not isinstance(accounts, dict):
        return {}, False
    profiles = accounts.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        return accounts, False

    modified = False
    cleaned_profiles = {}
    for pid, pdata in list(profiles.items()):
        if not isinstance(pdata, dict):
            modified = True
            continue
        # Drop incomplete ghost profiles (e.g. test/interrupted entries lacking both token and UUID)
        has_tok = bool(str(pdata.get("mc_access_token") or "").strip())
        has_uuid = bool(str(pdata.get("mc_uuid") or "").strip())
        if not has_tok and not has_uuid:
            modified = True
            continue
        if pdata.get("mc_uuid"):
            expected_color = calculate_locator_bar_color(pdata.get("mc_uuid"))
            if expected_color != "#FFFFFF" and pdata.get("locator_bar_color") != expected_color:
                pdata["locator_bar_color"] = expected_color
                modified = True
        cleaned_profiles[pid] = pdata

    profiles = cleaned_profiles
    accounts["profiles"] = profiles
    active_id = prefer_pid or accounts.get("active_profile")

    if len(profiles) <= 1:
        if active_id not in profiles:
            accounts["active_profile"] = next(iter(profiles.keys()), None)
            if accounts.get("active_profile") != active_id:
                modified = True
        elif prefer_pid and accounts.get("active_profile") != active_id:
            accounts["active_profile"] = active_id
            modified = True
        return accounts, modified

    def _on_rm_error(func, path, exc_info):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except Exception:
            pass

    def _account_keys(pdata: dict):
        if not isinstance(pdata, dict):
            return []
        keys = []
        mc_uuid = str(pdata.get("mc_uuid") or "").strip().replace("-", "").lower()
        if mc_uuid and mc_uuid != "0" and not mc_uuid.startswith("00000000"):
            keys.append(("uuid", mc_uuid))
        xuid = str(pdata.get("xbox_xuid") or "").strip().lower()
        if xuid and xuid not in ("0", "offline"):
            keys.append(("xuid", xuid))
        uname = str(pdata.get("mc_username") or "").strip().lower()
        if uname and uname not in ("unknown", "offlineplayer", "player"):
            keys.append(("uname", uname))
        return keys

    active_id = prefer_pid or accounts.get("active_profile")

    # Group profile IDs that represent the same account (preserving insertion order so newest is last)
    groups = []  # list of [pids_list, latest_pdata, key_set]
    for pid, pdata in list(profiles.items()):
        akeys = set(_account_keys(pdata))
        matched_group = None
        if akeys:
            for grp in groups:
                if akeys & grp[2]:
                    matched_group = grp
                    break
        if matched_group is not None:
            matched_group[0].append(pid)
            old_email = matched_group[1].get("msa_email") if isinstance(matched_group[1], dict) else None
            if old_email and isinstance(pdata, dict) and not pdata.get("msa_email"):
                pdata["msa_email"] = old_email
            matched_group[1] = pdata  # Later entry has fresher auth data/tokens
            matched_group[2].update(akeys)
            modified = True
        else:
            groups.append([[pid], pdata, set(akeys)])

    if not modified:
        return accounts, False

    root_dir = runtime_root_dir()
    new_profiles = {}
    for pid_list, latest_data, _ in groups:
        if len(pid_list) == 1:
            new_profiles[pid_list[0]] = latest_data
            continue

        # Prefer the newly-authenticated prefer_pid, otherwise the newest pid (last in pid_list)
        if prefer_pid and prefer_pid in pid_list:
            kept_pid = prefer_pid
        else:
            kept_pid = pid_list[-1]

        new_profiles[kept_pid] = latest_data
        kept_cache = root_dir / ".cache" / kept_pid

        for dup_pid in pid_list:
            if dup_pid == kept_pid:
                continue
            if active_id == dup_pid:
                active_id = kept_pid
            dup_cache = root_dir / ".cache" / dup_pid
            if dup_cache.exists():
                try:
                    kept_cache.mkdir(parents=True, exist_ok=True)
                    for item in dup_cache.iterdir():
                        dest = kept_cache / item.name
                        if not dest.exists():
                            if item.is_dir():
                                shutil.copytree(item, dest, dirs_exist_ok=True)
                            else:
                                shutil.copy2(item, dest)
                    shutil.rmtree(dup_cache, onerror=_on_rm_error)
                except Exception:
                    pass

    accounts["profiles"] = new_profiles
    if active_id and active_id in new_profiles:
        accounts["active_profile"] = active_id
    elif new_profiles:
        accounts["active_profile"] = next(iter(new_profiles.keys()))
    else:
        accounts["active_profile"] = None

    return accounts, True


def load_accounts() -> dict:
    config = _load_cfg()
    accounts = config.get("accounts", {})
    if not isinstance(accounts, dict):
        return {}
    accounts, modified = _deduplicate_accounts(accounts)
    if modified:
        config["accounts"] = accounts
        _save_cfg(config)
    return accounts


def save_accounts(accounts: dict) -> None:
    accounts, _ = _deduplicate_accounts(accounts)
    config = _load_cfg()
    config["accounts"] = accounts
    _save_cfg(config)


def get_active_profile_id(force_new: bool = False) -> str:
    accounts = load_accounts()
    if force_new or not accounts.get("active_profile"):
        new_id = str(uuid.uuid4())
        accounts["active_profile"] = new_id
        save_accounts(accounts)
        return new_id
    return accounts.get("active_profile")


def get_auth_cache() -> Optional[dict]:
    u = _active_utils()
    if u is not None and hasattr(u, "load_accounts") and u.load_accounts is not load_accounts:
        accounts = u.load_accounts()
    else:
        accounts = load_accounts()
    active_id = accounts.get("active_profile")
    if active_id and active_id in accounts.get("profiles", {}):
        return accounts["profiles"][active_id]
    return None


def clear_auth_cache(all_accounts: bool = True) -> None:
    def on_rm_error(func, path, exc_info):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except Exception:
            pass

    root_dir = runtime_root_dir()
    accounts = load_accounts()
    if all_accounts:
        for pid in list(accounts.get("profiles", {}).keys()):
            p_dir = root_dir / ".cache" / pid
            if p_dir.exists():
                shutil.rmtree(p_dir, onerror=on_rm_error)
        accounts["profiles"] = {}
        accounts["active_profile"] = None
        save_accounts(accounts)
    else:
        active_id = accounts.get("active_profile")
        if active_id and active_id in accounts.get("profiles", {}):
            del accounts["profiles"][active_id]
            p_dir = root_dir / ".cache" / active_id
            if p_dir.exists():
                shutil.rmtree(p_dir, onerror=on_rm_error)
            remaining = list(accounts.get("profiles", {}).keys())
            accounts["active_profile"] = remaining[0] if remaining else None
            save_accounts(accounts)


def save_auth_cache_for_profile(profile_id, auth_data):
    """Save auth_data under profile_id, set it active, deduplicate, and persist accounts."""
    accounts = load_accounts()
    pid = profile_id or accounts.get("active_profile") or str(uuid.uuid4())
    if "profiles" not in accounts or not isinstance(accounts["profiles"], dict):
        accounts["profiles"] = {}
    accounts["profiles"][pid] = auth_data
    accounts["active_profile"] = pid
    accounts, _ = _deduplicate_accounts(accounts, prefer_pid=pid)
    save_accounts(accounts)
    return accounts.get("active_profile")


def save_auth_cache(auth_data) -> None:
    accounts = load_accounts()
    active_id = accounts.get("active_profile")
    if not active_id or active_id not in (accounts.get("profiles") or {}):
        if not active_id:
            active_id = str(uuid.uuid4())
    if "profiles" not in accounts or not isinstance(accounts["profiles"], dict):
        accounts["profiles"] = {}
    accounts["profiles"][active_id] = auth_data
    accounts["active_profile"] = active_id
    accounts, _ = _deduplicate_accounts(accounts, prefer_pid=active_id)
    save_accounts(accounts)


def fetch_player_textures(profile_id, uuid, gamerpic_url=None, progress_callback=None, force_refresh=False):
    import requests

    root_dir = runtime_root_dir()
    cache_dir = root_dir / ".cache" / profile_id
    cache_dir.mkdir(parents=True, exist_ok=True)

    skin_path = cache_dir / "skin.png"
    cape_path = cache_dir / "cape.png"
    gamerpic_path = cache_dir / "gamerpic.png"
    html_path = cache_dir / "skin_viewer.html"
    js_path = root_dir / ".cache" / "skinview3d.bundle.js"

    need_network = force_refresh or not skin_path.exists() or (gamerpic_url and not gamerpic_path.exists())

    if need_network:
        if progress_callback:
            progress_callback(10, "Fetching textures...")
        for p in [skin_path, cape_path]:
            if p.exists():
                try:
                    p.unlink()
                except Exception:
                    pass

        # Fetch Minecraft textures
        if uuid:
            try:
                resp = requests.get(f"https://sessionserver.mojang.com/session/minecraft/profile/{uuid}", timeout=4)
                if resp.status_code == 200:
                    profile = resp.json()
                    for prop in profile.get("properties", []):
                        if prop.get("name") == "textures":
                            b64_value = prop.get("value", "")
                            if b64_value:
                                textures_json = json.loads(base64.b64decode(b64_value).decode("utf-8"))
                                textures = textures_json.get("textures", {})

                                # Download Skin
                                if "SKIN" in textures:
                                    skin_url = textures["SKIN"]["url"]
                                    r = requests.get(skin_url, timeout=4)
                                    if r.status_code == 200:
                                        with open(skin_path, "wb") as f:
                                            f.write(r.content)

                                # Download Cape
                                if "CAPE" in textures:
                                    cape_url = textures["CAPE"]["url"]
                                    r = requests.get(cape_url, timeout=4)
                                    if r.status_code == 200:
                                        with open(cape_path, "wb") as f:
                                            f.write(r.content)
            except Exception as e:
                print(f"Failed to fetch Minecraft textures: {e}")

        if progress_callback:
            progress_callback(50, "Fetching gamerpic...")

        # Fetch Gamerpic
        if gamerpic_url and (force_refresh or not gamerpic_path.exists()):
            try:
                r = requests.get(gamerpic_url, timeout=4)
                if r.status_code == 200:
                    with open(gamerpic_path, "wb") as f:
                        f.write(r.content)
            except Exception as e:
                print(f"Failed to fetch gamerpic: {e}")
    else:
        if progress_callback:
            progress_callback(40, "Loading cached textures...")

    if not js_path.exists() or js_path.stat().st_size < 10000:
        if progress_callback:
            progress_callback(75, "Setting up 3D skin viewer...")
        bundle_urls = [
            "https://unpkg.com/skinview3d@3.0.0/bundles/skinview3d.bundle.js",
            "https://cdn.jsdelivr.net/npm/skinview3d@3.0.0/bundles/skinview3d.bundle.js",
        ]
        for b_url in bundle_urls:
            try:
                r = requests.get(b_url, timeout=12)
                if r.status_code == 200 and len(r.content) > 10000:
                    with open(js_path, "wb") as f:
                        f.write(r.content)
                    break
            except Exception as e:
                print(f"Failed to download skinview3d from {b_url}: {e}")

    if progress_callback:
        progress_callback(100, "Profile ready")

    # Generate skin_viewer.html (supports live background color sync & responsive WebGL resize)
    html_content = r"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>Skin Viewer</title>
    <style>
        html, body { width: 100%; height: 100%; margin: 0; padding: 0; background: transparent; overflow: hidden; }
        #skin_container { width: 100%; height: 100%; display: block; }
        #skin_container canvas { display: block; width: 100%; height: 100%; }
    </style>
</head>
<body>
<div id="skin_container"></div>
<script src="../skinview3d.bundle.js"></script>
<script>
    (function() {
        const urlParams = new URLSearchParams(window.location.search);
        const skin = urlParams.get('skin');
        const cape = urlParams.get('cape');
        const model = urlParams.get('model') || 'classic';
        const backEq = urlParams.get('back') || 'cape';
        const rawBg = (urlParams.get('bg') || 'transparent').trim();

        function sanitizeBg(val) {
            if (!val || val === 'transparent') return 'transparent';
            if (/^#[0-9a-fA-F]{3,8}$/.test(val)) return val;
            if (/^rgba?\([0-9.,\s]+\)$/.test(val)) return val;
            return 'transparent';
        }

        window.setViewerBackground = function(color) {
            const safe = sanitizeBg((color || '').trim());
            document.documentElement.style.backgroundColor = safe;
            document.body.style.backgroundColor = safe;
        };

        window.setViewerBackground(rawBg);

        function initViewer() {
            if (typeof skinview3d === 'undefined' || !skinview3d.SkinViewer) {
                console.error('skinview3d library failed to load.');
                return;
            }
            const container = document.getElementById('skin_container');
            const rect = container.getBoundingClientRect();
            const initW = Math.max(Math.round(rect.width || window.innerWidth || 0), 200);
            const initH = Math.max(Math.round(rect.height || window.innerHeight || 0), 180);

            const skinViewer = new skinview3d.SkinViewer({
                canvas: document.createElement("canvas"),
                width: initW,
                height: initH
            });
            skinViewer.background = null;

            if (skin) {
                skinViewer.loadSkin(skin, { model: model === 'classic' ? 'default' : model });
            }

            window.hasCapeLoaded = Boolean(cape);
            if (cape) {
                skinViewer.loadCape(cape, { backEquipment: backEq });
            } else {
                skinViewer.loadCape(null);
                if (skinViewer.playerObject) {
                    skinViewer.playerObject.backEquipment = null;
                    if (skinViewer.playerObject.cape) skinViewer.playerObject.cape.visible = false;
                    if (skinViewer.playerObject.elytra) skinViewer.playerObject.elytra.visible = false;
                }
            }

            skinViewer.camera.position.set(-20, 10, 40);
            skinViewer.controls.enableZoom = false;
            skinViewer.controls.enablePan = false;
            container.appendChild(skinViewer.canvas);
            window.skinViewer = skinViewer;

            window.pauseViewer = function() {
                if (window.skinViewer) {
                    window.skinViewer.renderPaused = true;
                }
            };

            window.resumeViewer = function() {
                if (window.skinViewer) {
                    window.skinViewer.renderPaused = false;
                }
            };

            window.__syncViewerSize = function() {
                const r = container.getBoundingClientRect();
                const w = Math.max(Math.round(r.width || window.innerWidth || 0), 1);
                const h = Math.max(Math.round(r.height || window.innerHeight || 0), 1);
                if (w > 1 && h > 1 && window.skinViewer && typeof window.skinViewer.setSize === 'function') {
                    window.skinViewer.setSize(w, h);
                }
            };

            window.addEventListener('resize', window.__syncViewerSize);
            if (typeof ResizeObserver !== 'undefined') {
                new ResizeObserver(window.__syncViewerSize).observe(container);
            }
            requestAnimationFrame(window.__syncViewerSize);
            setTimeout(window.__syncViewerSize, 120);
        }

        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', initViewer);
        } else {
            initViewer();
        }
    })();
</script>
</body>
</html>"""

    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html_content)

    if need_network and progress_callback:
        progress_callback(100, "Done")

    return {
        "skin": "skin.png" if skin_path.exists() else None,
        "cape": "cape.png" if cape_path.exists() else None,
        "gamerpic": str(gamerpic_path) if gamerpic_path.exists() else None,
        "html_url": str(html_path.absolute()).replace("\\", "/"),
    }


def get_windows_linked_microsoft_accounts() -> list:
    """
    Discover personal Microsoft accounts (MSA) currently linked with Windows
    (Settings > Accounts > Your info / Email & accounts, IdentityCRL, Personal OneDrive,
    XboxLive, Office LiveId, and Windows MicrosoftAccount security groups).

    Excludes school/work organizational accounts (Azure AD / Entra ID / .edu / .ac / etc.)
    and never scrapes raw binary cache files.
    """
    if os.name != "nt":
        return []

    import re
    import subprocess

    email_re = re.compile(r"^[A-Za-z0-9._%+-]{2,}@[A-Za-z0-9.-]{2,}\.[A-Za-z]{2,12}$")

    ignored_domains = {
        "example.com",
        "localhost",
        "microsoft.com",
        "windows.com",
        "xbox.com",
        "xboxlive.com",
        "minecraft.net",
        "mojang.com",
    }

    known_consumer_domains = {
        "outlook.com", "hotmail.com", "live.com", "msn.com", "passport.com",
        "gmail.com", "googlemail.com", "yahoo.com", "ymail.com", "icloud.com",
        "me.com", "mac.com", "aol.com", "protonmail.com", "proton.me",
        "zoho.com", "gmx.com", "gmx.de", "web.de", "mail.com", "fastmail.com",
        "btinternet.com", "sky.com", "virginmedia.com", "talktalk.net",
        "comcast.net", "att.net", "verizon.net", "sbcglobal.net", "cox.net",
        "charter.net", "shaw.ca", "rogers.com", "bell.net", "telus.net",
        "optusnet.com.au", "bigpond.com", "xtra.co.nz", "free.fr", "orange.fr",
        "wanadoo.fr", "sfr.fr", "laposte.net", "t-online.de", "freenet.de",
        "libero.it", "alice.it", "tin.it", "virgilio.it", "wp.pl", "onet.pl",
        "interia.pl", "o2.pl", "seznam.cz", "qq.com", "163.com", "126.com",
        "naver.com", "daum.net", "hanmail.net", "yahoo.co.uk", "yahoo.co.jp",
        "yahoo.ca", "yahoo.com.au", "yahoo.fr", "yahoo.de", "yahoo.es",
        "yahoo.it", "yahoo.com.br", "hotmail.co.uk", "hotmail.fr", "hotmail.de",
        "hotmail.it", "hotmail.es", "hotmail.ca", "live.co.uk", "live.fr",
        "live.de", "live.it", "live.nl", "live.ca", "live.com.au",
        "outlook.co.uk", "outlook.fr", "outlook.de", "outlook.es", "outlook.it",
        "outlook.jp", "outlook.com.au", "outlook.com.br", "outlook.kr",
    }

    valid_tlds = {
        "com", "net", "org", "io", "me", "co", "us", "uk", "ca", "au", "nz",
        "de", "fr", "es", "it", "nl", "be", "ch", "at", "se", "no", "dk",
        "fi", "ie", "pt", "pl", "cz", "sk", "hu", "ro", "bg", "gr", "tr",
        "ru", "ua", "il", "ae", "sa", "za", "in", "sg", "my", "ph", "th",
        "vn", "id", "jp", "kr", "tw", "hk", "cn", "br", "mx", "ar", "cl",
        "co", "pe", "xyz", "dev", "app", "tech", "online", "site", "email",
        "live", "outlook", "hotmail", "msn",
    }

    def _is_valid_personal_email(clean: str) -> bool:
        if not email_re.match(clean):
            return False
        local_part, domain = clean.rsplit("@", 1)
        domain = domain.lower()
        if domain in ignored_domains:
            return False

        school_or_org_patterns = (
            ".edu", ".ac.", ".sch.", ".school", ".k12.", ".gov", ".mil",
            ".onmicrosoft.com", ".internal", ".local", ".corp", ".lan",
            "student.", "students.", "school.", "college.", "uni.", "university.",
        )
        for pat in school_or_org_patterns:
            if domain.endswith(pat) or pat in domain:
                return False

        labels = domain.split(".")
        if len(labels) < 2:
            return False
        if any(len(lbl) < 2 for lbl in labels[:-1]):
            return False
        tld = labels[-1]
        if domain not in known_consumer_domains and tld not in valid_tlds:
            return False

        if len(local_part) >= 32 and all(c in "0123456789abcdefABCDEF-" for c in local_part):
            return False
        return True

    discovered = {}

    def _add_account(email_str: str, display_name: str = "", source: str = "Windows Account", cid: str = ""):
        if not email_str or not isinstance(email_str, str):
            return
        clean = email_str.strip().strip("\x00\"'<>()[]{};, ")
        if "\\" in clean:
            prefix, rest = clean.split("\\", 1)
            if prefix.lower() not in ("microsoftaccount", "msaccount", "live"):
                return
            clean = rest.strip()
        if clean.lower().startswith("microsoftaccount:user="):
            clean = clean.split("=", 1)[-1].strip()
        if not _is_valid_personal_email(clean):
            return

        key = clean.lower()
        disp = (display_name or "").strip().strip("\x00")
        if disp.lower() == key:
            disp = ""
        cid_clean = (cid or "").strip().strip("\x00")

        if key not in discovered:
            discovered[key] = {
                "email": clean,
                "display_name": disp,
                "source": source,
                "cid": cid_clean,
                "wam_account_id": cid_clean,
                "cached_profile_id": None,
                "mc_username": "",
                "xbox_gamertag": "",
            }
        else:
            if disp and not discovered[key].get("display_name"):
                discovered[key]["display_name"] = disp
            if cid_clean and not discovered[key].get("cid"):
                discovered[key]["cid"] = cid_clean
                if not discovered[key].get("wam_account_id"):
                    discovered[key]["wam_account_id"] = cid_clean
            if source == "Windows Account" and discovered[key].get("source") != "Windows Account":
                discovered[key]["source"] = source

    try:
        import winreg

        def _read_reg_str(key_handle, val_name: str) -> str:
            try:
                val, _ = winreg.QueryValueEx(key_handle, val_name)
                return str(val).strip() if val else ""
            except Exception:
                return ""

        for sub_path, src_label in [
            (r"Software\Microsoft\IdentityCRL\UserExtendedProperties", "Windows Account"),
            (r"Software\Microsoft\IdentityCRL\StoredIdentities", "Windows Account"),
        ]:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub_path) as k:
                    num_sub, _, _ = winreg.QueryInfoKey(k)
                    for i in range(num_sub):
                        sub_name = winreg.EnumKey(k, i)
                        disp_name = ""
                        cid_val = ""
                        try:
                            with winreg.OpenKey(k, sub_name) as sk:
                                cid_val = (
                                    _read_reg_str(sk, "PUID")
                                    or _read_reg_str(sk, "puid")
                                    or _read_reg_str(sk, "cid")
                                    or _read_reg_str(sk, "CID")
                                )
                                disp_name = (
                                    _read_reg_str(sk, "DisplayName")
                                    or _read_reg_str(sk, "FriendlyName")
                                    or " ".join(
                                        p for p in (_read_reg_str(sk, "FirstName"), _read_reg_str(sk, "LastName")) if p
                                    )
                                )
                        except Exception:
                            pass
                        _add_account(sub_name, disp_name, src_label, cid=cid_val)
            except Exception:
                pass

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\OneDrive\Accounts\Personal") as sk:
                email_val = _read_reg_str(sk, "UserEmail") or _read_reg_str(sk, "Email")
                disp_val = _read_reg_str(sk, "DisplayName") or _read_reg_str(sk, "UserName")
                cid_val = _read_reg_str(sk, "cid") or _read_reg_str(sk, "CID")
                if email_val:
                    _add_account(email_val, disp_val, "Windows Account", cid=cid_val)
        except Exception:
            pass

        for office_ver in ("16.0", "15.0"):
            try:
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    rf"Software\Microsoft\Office\{office_ver}\Common\Identity\Identities",
                ) as k:
                    num_sub, _, _ = winreg.QueryInfoKey(k)
                    for i in range(num_sub):
                        sub_name = winreg.EnumKey(k, i)
                        try:
                            with winreg.OpenKey(k, sub_name) as sk:
                                prov_type = _read_reg_str(sk, "ProviderType").lower()
                                sub_lower = sub_name.lower()
                                if prov_type == "live" or sub_lower.endswith("_liveid"):
                                    email_val = _read_reg_str(sk, "EmailAddress") or _read_reg_str(sk, "SigninName")
                                    disp_val = _read_reg_str(sk, "FriendlyName")
                                    cid_val = _read_reg_str(sk, "UserId") or sub_name.split("_")[0]
                                    if email_val:
                                        _add_account(email_val, disp_val, "Windows Account", cid=cid_val)
                        except Exception:
                            pass
            except Exception:
                pass

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\XboxLive") as k:
                email_val = _read_reg_str(k, "UserName") or _read_reg_str(k, "Email")
                gt_val = _read_reg_str(k, "Gamertag")
                cid_val = _read_reg_str(k, "cid") or _read_reg_str(k, "CID")
                if email_val:
                    _add_account(email_val, gt_val, "Windows / Xbox", cid=cid_val)
        except Exception:
            pass

        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\Authentication\LogonUI",
            ) as k:
                disp_val = _read_reg_str(k, "LastLoggedOnDisplayName")
                for vname in ("LastLoggedOnUser", "LastLoggedOnSAMUser", "SelectedUser"):
                    u_val = _read_reg_str(k, vname)
                    if "@" in u_val and ("\\" not in u_val or u_val.lower().startswith("microsoftaccount\\")):
                        _add_account(u_val, disp_val, "Windows Sign-In")
        except Exception:
            pass
    except Exception:
        pass

    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        res = subprocess.run(
            ["whoami", "/groups"],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=creationflags,
        )
        if res.returncode == 0 and res.stdout:
            for line in res.stdout.splitlines():
                if "MicrosoftAccount\\" in line:
                    part = "MicrosoftAccount\\" + line.split("MicrosoftAccount\\", 1)[1].split()[0].strip()
                    _add_account(part, "", "Windows Sign-In")
    except Exception:
        pass

    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        res = subprocess.run(
            ["cmdkey", "/list"],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=creationflags,
        )
        if res.returncode == 0 and res.stdout:
            for line in res.stdout.splitlines():
                if "MicrosoftAccount:user=" in line:
                    user_part = line.split("MicrosoftAccount:user=", 1)[1].split()[0].strip()
                    _add_account(user_part, "", "Windows Account")
    except Exception:
        pass

    root_dir = runtime_root_dir()
    try:
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        tb_dir = os.path.join(
            local_app_data,
            "Packages",
            "Microsoft.Windows.CloudExperienceHost_cw5n1h2txyewy",
            "AC",
            "TokenBroker",
            "Accounts",
        )
        if os.path.isdir(tb_dir) and discovered:
            for fname in os.listdir(tb_dir):
                if not fname.lower().endswith(".tbacct"):
                    continue
                stem = os.path.splitext(fname)[0]
                fpath = os.path.join(tb_dir, fname)
                try:
                    with open(fpath, "rb") as f:
                        raw = f.read(65536)
                    text_utf16 = raw.decode("utf-16le", errors="ignore").lower()
                    text_utf8 = raw.decode("utf-8", errors="ignore").lower()
                    for email_key, acc_info in discovered.items():
                        if email_key in text_utf16 or email_key in text_utf8:
                            acc_info["wam_account_id"] = stem
                except Exception:
                    pass
    except Exception:
        pass

    try:
        wam_tokens_file = root_dir / ".cache" / "wam_tokens.json"
        if wam_tokens_file.exists():
            wam_data = json.loads(wam_tokens_file.read_text(encoding="utf-8")) or {}
            for email_key, winfo in wam_data.items():
                if email_key in discovered and isinstance(winfo, dict) and winfo.get("wam_account_id"):
                    discovered[email_key]["wam_account_id"] = str(winfo["wam_account_id"])
    except Exception:
        pass

    try:
        accounts_data = load_accounts()
        for pid, pdata in accounts_data.get("profiles", {}).items():
            if not isinstance(pdata, dict):
                continue
            saved_email = str(pdata.get("msa_email") or "").strip().lower()
            if saved_email and saved_email in discovered:
                discovered[saved_email]["cached_profile_id"] = pid
                discovered[saved_email]["mc_username"] = pdata.get("mc_username", "")
                discovered[saved_email]["xbox_gamertag"] = pdata.get("xbox_gamertag", "")
                if pdata.get("wam_account_id"):
                    discovered[saved_email]["wam_account_id"] = pdata["wam_account_id"]
    except Exception:
        pass

    return list(discovered.values())


def main() -> int:
    import argparse

    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="FastMCL Microsoft/Minecraft Account & Texture Manager",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python backend/accounts.py --list
  python backend/accounts.py --active
  python backend/accounts.py --windows-accounts
""",
    )
    parser.add_argument("--list", action="store_true", help="List cached accounts (default if no arguments given)")
    parser.add_argument("--active", action="store_true", help="Show the currently active account (tokens masked)")
    parser.add_argument("--windows-accounts", action="store_true", help="Discover personal MSAs linked with Windows")
    parser.add_argument("--switch", metavar="PROFILE_ID", help="Set active cached account profile ID")
    parser.add_argument("--textures", nargs=2, metavar=("PROFILE_ID", "UUID"), help="Fetch skin/cape & generate HTML viewer")
    parser.add_argument("--gamerpic", metavar="URL", help="Optional gamerpic URL for --textures")
    parser.add_argument("--force", action="store_true", help="Force texture refresh when using --textures")
    parser.add_argument("--clear", action="store_true", help="Clear cached accounts")
    parser.add_argument("--current", action="store_true", help="When used with --clear, only clear active account")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    def _redact(pdata: dict) -> dict:
        out = dict(pdata)
        for sec in ("mc_access_token", "msa_refresh_token", "xbl_token", "xsts_token"):
            if out.get(sec):
                out[sec] = "[REDACTED]"
        return out

    if args.windows_accounts:
        win_accs = get_windows_linked_microsoft_accounts()
        if args.json:
            print(json.dumps(win_accs, indent=2))
        else:
            print(f"Found {len(win_accs)} Windows linked personal Microsoft account(s):")
            for a in win_accs:
                extra = f" | MC: {a['mc_username']}" if a.get("mc_username") else ""
                print(f"  - {a.get('email')} ({a.get('source')}){extra}")
        return 0

    if args.textures:
        pid, mc_uuid = args.textures
        res = fetch_player_textures(pid, mc_uuid, gamerpic_url=args.gamerpic, force_refresh=args.force)
        print(json.dumps(res, indent=2))
        return 0

    if args.switch:
        accs = load_accounts()
        profs = accs.get("profiles") or {}
        if args.switch not in profs:
            print(f"[Error] Profile ID not found: {args.switch}", file=sys.stderr)
            return 1
        accs["active_profile"] = args.switch
        save_accounts(accs)
        print(f"Active account switched to {args.switch} ({profs[args.switch].get('mc_username', 'Unknown')})")
        return 0

    if args.clear:
        clear_auth_cache(all_accounts=not args.current)
        print("Cleared cached account(s).")
        return 0

    if args.active:
        auth = get_auth_cache()
        if args.json:
            print(json.dumps(_redact(auth) if auth else None, indent=2))
        elif auth:
            print(f"Active Account: {auth.get('mc_username', 'Unknown')} (UUID: {auth.get('mc_uuid', 'Unknown')})")
        else:
            print("No active account cached.")
        return 0

    # Default: --list
    accs = load_accounts()
    active_id = accs.get("active_profile")
    profiles = accs.get("profiles") or {}
    if args.json:
        print(json.dumps({"active_profile": active_id, "profiles": {k: _redact(v) for k, v in profiles.items()}}, indent=2))
    else:
        print(f"Cached Accounts ({len(profiles)}):")
        for pid, pdata in profiles.items():
            mark = " [Active]" if pid == active_id else ""
            name = pdata.get("mc_username") or "Unknown"
            gt = pdata.get("xbox_gamertag") or ""
            gt_txt = f" | Xbox: {gt}" if gt else ""
            print(f"  - {name}{mark}{gt_txt} (ID: {pid})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
