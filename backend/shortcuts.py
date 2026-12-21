#!/usr/bin/env python3
"""
Cross-platform Desktop, Start Menu, and macOS Application shortcut builder for FastMCL.

Standalone usage:
  python backend/shortcuts.py --paths
  python backend/shortcuts.py --create --version 1.21.4 --name "Minecraft 1.21.4" --desktop
"""
from __future__ import annotations

import base64
import hashlib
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

from config import ensure_utf8_stdio, get_resource_dir, runtime_root_dir  # noqa: E402


def get_desktop_dir() -> Path:
    """Resolve the user's Windows Desktop directory (including OneDrive redirection)."""
    if os.name == "nt":
        try:
            import ctypes
            import ctypes.wintypes
            buf = ctypes.create_unicode_buffer(ctypes.wintypes.MAX_PATH)
            # CSIDL_DESKTOPDIRECTORY = 0x0010
            ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf)
            if buf.value:
                return Path(buf.value)
        except Exception:
            pass
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                val = os.path.expandvars(winreg.QueryValueEx(key, "Desktop")[0])
                if val:
                    return Path(val)
        except Exception:
            pass
    onedrive_desktop = Path.home() / "OneDrive" / "Desktop"
    if onedrive_desktop.exists():
        return onedrive_desktop
    return Path.home() / "Desktop"


def get_start_menu_programs_dir() -> Path:
    """Resolve the user's Windows Start Menu Programs directory."""
    if os.name == "nt":
        try:
            import ctypes
            import ctypes.wintypes
            buf = ctypes.create_unicode_buffer(ctypes.wintypes.MAX_PATH)
            # CSIDL_PROGRAMS = 0x0002
            ctypes.windll.shell32.SHGetFolderPathW(None, 0x0002, None, 0, buf)
            if buf.value:
                return Path(buf.value)
        except Exception:
            pass
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                val = os.path.expandvars(winreg.QueryValueEx(key, "Programs")[0])
                if val:
                    return Path(val)
        except Exception:
            pass
    appdata = os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def get_applications_dir() -> Path:
    """Resolve the user's Applications / Programs directory across platforms."""
    if os.name == "nt":
        return get_start_menu_programs_dir()
    elif sys.platform == "darwin":
        user_apps = Path.home() / "Applications"
        user_apps.mkdir(parents=True, exist_ok=True)
        return user_apps
    else:
        user_apps = Path.home() / ".local" / "share" / "applications"
        user_apps.mkdir(parents=True, exist_ok=True)
        return user_apps


_WIN_SHELL_CS = "\n".join([
    "using System;",
    "using System.Runtime.InteropServices;",
    "using System.Runtime.InteropServices.ComTypes;",
    "public static class FastMCLShellHelper {",
    '    [DllImport("shell32.dll")]',
    "    public static extern void SHChangeNotify(int wEventId, uint uFlags, IntPtr dwItem1, IntPtr dwItem2);",
    '    [ComImport, Guid("00021401-0000-0000-C000-000000000046")]',
    "    private class CShellLink {}",
    '    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")]',
    "    private interface IPropertyStore {",
    "        int GetCount(out uint cProps);",
    "        int GetAt(uint iProp, out PROPERTYKEY pkey);",
    "        int GetValue(ref PROPERTYKEY key, out PROPVARIANT pv);",
    "        int SetValue(ref PROPERTYKEY key, ref PROPVARIANT pv);",
    "        int Commit();",
    "    }",
    "    [StructLayout(LayoutKind.Sequential, Pack = 4)]",
    "    private struct PROPERTYKEY { public Guid fmtid; public uint pid; }",
    "    [StructLayout(LayoutKind.Explicit)]",
    "    private struct PROPVARIANT { [FieldOffset(0)] public ushort vt; [FieldOffset(8)] public IntPtr pwszVal; }",
    '    [DllImport("ole32.dll")]',
    "    private static extern int PropVariantClear(ref PROPVARIANT pvar);",
    "    public static void SetAppIdAndNotify(string lnkPath, string parentDir, string appId) {",
    "        if (!string.IsNullOrEmpty(appId)) {",
    "            var sl = new CShellLink();",
    "            var pf = (IPersistFile)sl;",
    "            pf.Load(lnkPath, 2);",
    "            var ps = (IPropertyStore)sl;",
    '            var pk = new PROPERTYKEY { fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 };',
    "            var pv = new PROPVARIANT { vt = 31, pwszVal = Marshal.StringToCoTaskMemUni(appId) };",
    "            try { ps.SetValue(ref pk, ref pv); ps.Commit(); pf.Save(lnkPath, true); } finally { PropVariantClear(ref pv); }",
    "        }",
    "        IntPtr pLnk = Marshal.StringToCoTaskMemUni(lnkPath);",
    "        IntPtr pDir = Marshal.StringToCoTaskMemUni(parentDir);",
    "        try {",
    "            SHChangeNotify(0x00000002, 0x0005, pLnk, IntPtr.Zero);",
    "            SHChangeNotify(0x00001000, 0x1005, pDir, IntPtr.Zero);",
    "        } finally { Marshal.FreeCoTaskMem(pLnk); Marshal.FreeCoTaskMem(pDir); }",
    "    }",
    "}",
])


def create_windows_shortcut_detailed(
    lnk_path: Path,
    target_exe: str,
    arguments: str,
    working_dir: str,
    icon_path: str = None,
    description: str = "",
    pin_to_start: bool = False,
    app_user_model_id: str = None,
) -> tuple[bool, str, bool]:
    """
    Create a Windows .lnk shortcut via WScript.Shell COM, stamp a unique System.AppUserModel.ID
    via IPropertyStore, notify Windows Explorer (SHChangeNotify), and optionally try pinning to Start.
    Returns (success: bool, message: str, pinned_automatically: bool).
    """
    try:
        lnk_path = Path(lnk_path).resolve()
        lnk_path.parent.mkdir(parents=True, exist_ok=True)

        icon_loc = ""
        if icon_path:
            icon_loc = str(icon_path)
            if "," not in Path(icon_loc).name:
                icon_loc += ",0"

        aumid = (app_user_model_id or "").strip()
        if not aumid:
            digest = hashlib.sha1(f"{lnk_path.name}|{arguments}".encode("utf-8", errors="ignore")).hexdigest()[:12]
            aumid = f"cloudyhair6.fastmcl.sc.{digest}"

        cs_b64 = base64.b64encode(_WIN_SHELL_CS.encode("utf-8")).decode("ascii")

        env = os.environ.copy()
        env["SC_LNK_PATH"] = str(lnk_path)
        env["SC_TARGET"] = str(target_exe)
        env["SC_ARGS"] = str(arguments)
        env["SC_WORKDIR"] = str(working_dir)
        env["SC_ICON"] = icon_loc
        env["SC_DESC"] = str(description)
        env["SC_PIN"] = "1" if pin_to_start else "0"
        env["SC_PARENT"] = str(lnk_path.parent)
        env["SC_NAME"] = str(lnk_path.name)
        env["SC_AUMID"] = aumid

        ps_script = (
            "$ws = New-Object -ComObject WScript.Shell\n"
            "$s = $ws.CreateShortcut($env:SC_LNK_PATH)\n"
            "$s.TargetPath = $env:SC_TARGET\n"
            "$s.Arguments = $env:SC_ARGS\n"
            "$s.WorkingDirectory = $env:SC_WORKDIR\n"
            "if ($env:SC_ICON) { $s.IconLocation = $env:SC_ICON }\n"
            "if ($env:SC_DESC) { $s.Description = $env:SC_DESC }\n"
            "$s.Save()\n"
            "try {\n"
            f"  $cs = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{cs_b64}'))\n"
            "  Add-Type -TypeDefinition $cs -ErrorAction Stop\n"
            "  [FastMCLShellHelper]::SetAppIdAndNotify($env:SC_LNK_PATH, $env:SC_PARENT, $env:SC_AUMID)\n"
            "} catch {}\n"
            "$pinOk = '0'\n"
            "if ($env:SC_PIN -eq '1') {\n"
            "  try {\n"
            "    Start-Sleep -Milliseconds 250\n"
            "    $sh = New-Object -ComObject Shell.Application\n"
            "    $folder = $sh.Namespace($env:SC_PARENT)\n"
            "    if ($folder) {\n"
            "      $item = $folder.ParseName($env:SC_NAME)\n"
            "      if ($item) {\n"
            "        $verb = $item.Verbs() | Where-Object { $_.Name -and ($_.Name.Replace('&','') -match 'Pin to Start') } | Select-Object -First 1\n"
            "        if ($verb) {\n"
            "          $verb.DoIt()\n"
            "        } else {\n"
            "          try { $item.InvokeVerb('pintostartscreen') } catch {}\n"
            "        }\n"
            "        Start-Sleep -Milliseconds 650\n"
            "        $folder2 = $sh.Namespace($env:SC_PARENT)\n"
            "        $item2 = if ($folder2) { $folder2.ParseName($env:SC_NAME) } else { $null }\n"
            "        if ($item2) {\n"
            "          $unpin = $item2.Verbs() | Where-Object { $_.Name -and ($_.Name.Replace('&','') -match 'Unpin from Start') } | Select-Object -First 1\n"
            "          if ($unpin) { $pinOk = '1' }\n"
            "        }\n"
            "      }\n"
            "    }\n"
            "  } catch {}\n"
            "}\n"
            'Write-Output "FASTMCL_PIN_RESULT=$pinOk"\n'
        )

        encoded_cmd = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-STA", "-EncodedCommand", encoded_cmd],
            env=env,
            capture_output=True,
            text=True,
            timeout=25,
            creationflags=creationflags,
        )
        pinned_ok = "FASTMCL_PIN_RESULT=1" in (res.stdout or "")
        if lnk_path.exists():
            return True, str(lnk_path), pinned_ok
        err = res.stderr.strip()
        if "_x000D__x000A_" in err:
            clean = re.sub(r"<[^>]+>", " ", err)
            clean = clean.replace("_x000D__x000A_", "\n").strip()
            err = clean or err
        return False, (err or f"PowerShell exited with code {res.returncode}"), False
    except Exception as e:
        return False, str(e), False


def create_windows_shortcut(
    lnk_path: Path,
    target_exe: str,
    arguments: str,
    working_dir: str,
    icon_path: str = None,
    description: str = "",
    pin_to_start: bool = False,
) -> tuple:
    """Create a Windows .lnk shortcut and optionally attempt Start Menu pinning. Returns (success, message)."""
    ok, msg, _pinned = create_windows_shortcut_detailed(
        lnk_path=lnk_path,
        target_exe=target_exe,
        arguments=arguments,
        working_dir=working_dir,
        icon_path=icon_path,
        description=description,
        pin_to_start=pin_to_start,
    )
    return ok, msg


def create_macos_shortcut(
    dest_path: Path,
    target_exe: str,
    arguments: str,
    working_dir: str,
    icon_path: str = None,
    name: str = "Minecraft",
) -> tuple:
    """
    Create a native macOS .app application bundle or .command launcher shortcut (macOS Big Sur 11.0+).
    Returns (success: bool, message: str).
    """
    try:
        dest_path = Path(dest_path).resolve()
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        if dest_path.suffix == ".app":
            if dest_path.exists():
                if dest_path.is_dir():
                    shutil.rmtree(dest_path)
                else:
                    dest_path.unlink()

            macos_dir = dest_path / "Contents" / "MacOS"
            resources_dir = dest_path / "Contents" / "Resources"
            macos_dir.mkdir(parents=True, exist_ok=True)
            resources_dir.mkdir(parents=True, exist_ok=True)

            launcher_script = macos_dir / "launcher"
            safe_name = re.sub(r"[^A-Za-z0-9_.-]", "", name) or "FastMCL"

            arg_str = str(arguments or "").strip()
            exe_name_low = Path(str(target_exe)).name.lower()
            looks_like_python = exe_name_low.startswith("python") and not getattr(sys, "frozen", False)
            if looks_like_python and "launcher.py" not in arg_str:
                exec_line = f'exec "{target_exe}" launcher.py {arg_str}\n'
            else:
                exec_line = f'exec "{target_exe}" {arg_str}\n' if arg_str else f'exec "{target_exe}"\n'

            script_content = (
                "#!/bin/bash\n"
                f'cd "{working_dir}"\n'
                f"{exec_line}"
            )
            launcher_script.write_text(script_content, encoding="utf-8")
            os.chmod(launcher_script, 0o755)

            plist_content = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                '<plist version="1.0">\n'
                "<dict>\n"
                "    <key>CFBundleExecutable</key>\n"
                "    <string>launcher</string>\n"
                "    <key>CFBundleIdentifier</key>\n"
                f"    <string>com.cloudyhair6.fastmcl.{safe_name.lower()}</string>\n"
                "    <key>CFBundleName</key>\n"
                f"    <string>{name}</string>\n"
                "    <key>CFBundlePackageType</key>\n"
                "    <string>APPL</string>\n"
                "    <key>CFBundleShortVersionString</key>\n"
                "    <string>1.0</string>\n"
                "    <key>CFBundleIconFile</key>\n"
                "    <string>app.icns</string>\n"
                "    <key>NSBluetoothAlwaysUsageDescription</key>\n"
                "    <string>FastMCL uses Bluetooth for passkey and security key sign-in.</string>\n"
                "    <key>NSBluetoothPeripheralUsageDescription</key>\n"
                "    <string>FastMCL uses Bluetooth for passkey and security key sign-in.</string>\n"
                "</dict>\n"
                "</plist>\n"
            )
            (dest_path / "Contents" / "Info.plist").write_text(plist_content, encoding="utf-8")

            if icon_path and Path(icon_path).exists():
                try:
                    src_icon = Path(icon_path)
                    if src_icon.suffix.lower() == ".icns":
                        shutil.copy2(src_icon, resources_dir / "app.icns")
                    elif src_icon.suffix.lower() in (".png", ".ico", ".svg"):
                        converted = False
                        if src_icon.suffix.lower() in (".png", ".ico"):
                            try:
                                from PIL import Image
                                im = Image.open(src_icon).convert("RGBA")
                                w0, h0 = im.size
                                if max(w0, h0) <= 64:
                                    im = im.resize((256, 256), Image.Resampling.NEAREST)
                                im.save(resources_dir / "app.icns", format="ICNS")
                                converted = (resources_dir / "app.icns").exists()
                            except Exception:
                                pass
                        if not converted:
                            shutil.copy2(src_icon, resources_dir / f"app{src_icon.suffix.lower()}")
                except Exception:
                    pass

            return True, str(dest_path)
        else:
            arg_str = str(arguments or "").strip()
            exe_name_low = Path(str(target_exe)).name.lower()
            looks_like_python = exe_name_low.startswith("python") and not getattr(sys, "frozen", False)
            if looks_like_python and "launcher.py" not in arg_str:
                exec_line = f'exec "{target_exe}" launcher.py {arg_str}\n'
            else:
                exec_line = f'exec "{target_exe}" {arg_str}\n' if arg_str else f'exec "{target_exe}"\n'
            script_content = (
                "#!/bin/bash\n"
                f'cd "{working_dir}"\n'
                f"{exec_line}"
            )
            dest_path.write_text(script_content, encoding="utf-8")
            os.chmod(dest_path, 0o755)
            return True, str(dest_path)
    except Exception as e:
        return False, str(e)


def _default_shortcut_target_and_args(
    version: Optional[str] = None,
    profile: Optional[str] = None,
    world: Optional[str] = None,
    server: Optional[str] = None,
    realm: Optional[str] = None,
) -> tuple[str, str, str]:
    root = runtime_root_dir()
    arg_parts = ["--shortcut-launch"]
    if profile:
        arg_parts.extend(["--profile", f'"{profile}"'])
    if version:
        arg_parts.extend(["--version", f'"{version}"'])
    if world:
        arg_parts.extend(["--quick-play-type", "singleplayer", "--quick-play-id", f'"{world}"'])
    elif server:
        arg_parts.extend(["--quick-play-type", "multiplayer", "--quick-play-id", f'"{server}"'])
    elif realm:
        arg_parts.extend(["--quick-play-type", "realms", "--quick-play-id", f'"{realm}"'])

    if getattr(sys, "frozen", False):
        target_exe = sys.executable
        args_str = " ".join(arg_parts)
    else:
        py_exe = Path(sys.executable)
        if os.name == "nt" and py_exe.name.lower() == "python.exe" and py_exe.with_name("pythonw.exe").exists():
            py_exe = py_exe.with_name("pythonw.exe")
        target_exe = str(py_exe)
        launcher_py = str(root / "launcher.py")
        args_str = " ".join([f'"{launcher_py}"'] + arg_parts)
    return target_exe, args_str, str(root)


def main() -> int:
    import argparse

    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="FastMCL Desktop / Start Menu / macOS Shortcut Utility",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python backend/shortcuts.py --paths
  python backend/shortcuts.py --create --version 1.21.4 --name "Minecraft 1.21.4" --desktop
""",
    )
    parser.add_argument("--paths", action="store_true", help="Print resolved Desktop and Start Menu / Applications paths")
    parser.add_argument("--create", action="store_true", help="Create a shortcut")
    parser.add_argument("--name", default="FastMCL", help="Shortcut display name")
    parser.add_argument("--version", help="Minecraft version ID to launch")
    parser.add_argument("--profile", help="Launcher profile name")
    parser.add_argument("--world", help="Quick Play world folder name")
    parser.add_argument("--server", help="Quick Play multiplayer server IP")
    parser.add_argument("--realm", help="Quick Play Realm ID")
    parser.add_argument("--icon", help="Custom .ico / .icns path")
    parser.add_argument("--desktop", action="store_true", help="Create shortcut on Desktop")
    parser.add_argument("--start-menu", action="store_true", help="Create shortcut in Start Menu / Applications")
    parser.add_argument("--pin-to-start", action="store_true", help="Attempt to pin Start Menu shortcut on Windows")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    if args.create:
        dests = []
        if args.desktop or (not args.desktop and not args.start_menu):
            dests.append(get_desktop_dir())
        if args.start_menu:
            dests.append(get_applications_dir())

        target_exe, arguments, working_dir = _default_shortcut_target_and_args(
            version=args.version,
            profile=args.profile,
            world=args.world,
            server=args.server,
            realm=args.realm,
        )
        icon_p = args.icon
        if not icon_p:
            icon_dir = get_resource_dir() / "images" / "icon"
            if sys.platform == "darwin":
                icon_candidates = ("FastMCL-icon.png", "FastMCL.icns", "FastMCL-icon.icns", "FastMCL-icon.ico")
            else:
                icon_candidates = ("FastMCL-icon.png", "FastMCL-icon.ico")
            for fname in icon_candidates:
                res_ico = icon_dir / fname
                if not res_ico.exists():
                    continue
                if os.name == "nt" and res_ico.suffix.lower() == ".png":
                    try:
                        from PIL import Image
                        cache_ico = runtime_root_dir() / ".cache" / "icons" / "FastMCL.ico"
                        cache_ico.parent.mkdir(parents=True, exist_ok=True)
                        im = Image.open(res_ico).convert("RGBA")
                        w0, h0 = im.size
                        frames = [
                            im.resize(
                                (sz, sz),
                                Image.Resampling.NEAREST if (sz >= min(w0, h0) or max(w0, h0) <= 64) else Image.Resampling.BICUBIC,
                            )
                            for sz in (256, 128, 64, 48, 32, 24, 16)
                        ]
                        frames[0].save(str(cache_ico), format="ICO", append_images=frames[1:])
                        if cache_ico.exists():
                            icon_p = str(cache_ico)
                            break
                    except Exception:
                        pass
                    continue
                icon_p = str(res_ico)
                break

        safe_sc_name = re.sub(r'[<>:"/\\|?*]', "", args.name).strip() or "FastMCL"
        results = []
        all_ok = True
        for d in dests:
            if os.name == "nt":
                out_file = Path(d) / f"{safe_sc_name}.lnk"
                ok, msg, pinned = create_windows_shortcut_detailed(
                    out_file, target_exe, arguments, working_dir,
                    icon_path=icon_p, description=f"Launch {args.name}", pin_to_start=args.pin_to_start,
                )
                results.append({"path": str(out_file), "success": ok, "message": msg, "pinned": pinned})
            elif sys.platform == "darwin":
                out_file = Path(d) / f"{safe_sc_name}.app"
                ok, msg = create_macos_shortcut(out_file, target_exe, arguments, working_dir, icon_path=icon_p, name=args.name)
                results.append({"path": str(out_file), "success": ok, "message": msg})
            else:
                out_file = Path(d) / f"{safe_sc_name}.sh"
                ok, msg = create_macos_shortcut(out_file, target_exe, arguments, working_dir, icon_path=icon_p, name=args.name)
                results.append({"path": str(out_file), "success": ok, "message": msg})
            if not ok:
                all_ok = False

        if args.json:
            print(json.dumps(results, indent=2))
        else:
            for r in results:
                status = "[OK]" if r["success"] else "[ERROR]"
                print(f"{status} {r['message']}")
        return 0 if all_ok else 1

    # Default: --paths
    info = {
        "desktop": str(get_desktop_dir()),
        "start_menu_programs": str(get_start_menu_programs_dir()),
        "applications": str(get_applications_dir()),
    }
    if args.json:
        print(json.dumps(info, indent=2))
    else:
        for k, v in info.items():
            print(f"  {k:22}: {v}")
        print("\nUse --create --desktop [--version VER --name NAME] to build a shortcut, or --help for all flags.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
