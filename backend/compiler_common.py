"""
Shared compiler utilities, Windows PE version-resource generator, source version updater,
Authenticode signer, and PyQt6/Tkinter GUI for compile_launcher.py and compile_installer.py.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
LAUNCHER_UPDATE_PATH = BACKEND_DIR / "launcher_update.py"
INSTALLER_PATH = ROOT_DIR / "installer.py"

LANGUAGE_CHOICES = [
    ("English (United States)", 0x0409, "040904B0"),
    ("English (United Kingdom)", 0x0809, "080904B0"),
    ("English (Australia)", 0x0C09, "0C0904B0"),
    ("English (Canada)", 0x1009, "100904B0"),
    ("Language Neutral", 0x0000, "000004B0"),
]
_LANG_BY_NAME = {name.lower(): (lcid, table) for name, lcid, table in LANGUAGE_CHOICES}
_LANG_BY_HEX = {f"{lcid:04x}": (name, lcid, table) for name, lcid, table in LANGUAGE_CHOICES}


@dataclass
class BuildMetadata:
    target_kind: str  # "launcher" or "installer"
    version: str
    is_prerelease: bool
    product_name: str
    file_description: str
    company_name: str
    copyright_text: str
    language_name: str = "English (United States)"
    update_source_version: bool = True
    sync_default_channel: bool = True
    out_dir: str = str(ROOT_DIR / "dist")
    onedir: bool = False
    clean: bool = True
    console: bool = False
    install_reqs: bool = False
    pfx_path: str = ""
    pfx_password: str = ""
    cert_thumbprint: str = ""
    timestamp_url: str = "http://timestamp.digicert.com"
    codesign_identity: str = ""
    target_win7: bool = (sys.platform == "win32" and sys.version_info < (3, 9))
    target_win11: bool = (sys.platform == "win32" and sys.version_info >= (3, 9))
    target_macos: bool = (sys.platform == "darwin")


COMPILER_CONFIG_PATH = ROOT_DIR / "compiler_config.json"
LEGACY_LAUNCHER_CONFIG_PATH = ROOT_DIR / "launcher_config.json"


def looks_like_prerelease(version: str) -> bool:
    return bool(re.search(r"(?:^|[-._])(pre(?:release)?|alpha|beta|rc|dev)(?=$|[-._0-9])", str(version or "").strip(), re.IGNORECASE))


def resolve_language(language_spec: str) -> tuple[str, int, str]:
    raw = str(language_spec or "English (United States)").strip()
    low = raw.lower()
    if low in _LANG_BY_NAME:
        lcid, table = _LANG_BY_NAME[low]
        canonical = next(n for n, lid, _ in LANGUAGE_CHOICES if lid == lcid)
        return canonical, lcid, table
    hex_clean = low.lstrip("0x").zfill(4)
    if hex_clean in _LANG_BY_HEX:
        return _LANG_BY_HEX[hex_clean]
    if re.fullmatch(r"[0-9a-f]{1,4}", low.lstrip("0x")):
        lcid = int(low.lstrip("0x"), 16)
        return raw, lcid, f"{lcid:04X}04B0"
    return "English (United States)", 0x0409, "040904B0"


def parse_windows_version_tuple(version_str: str) -> tuple[int, int, int, int]:
    """Convert tags like 'v3.1', 'v3.1-pre01', or '3.2.4' to a valid 4-int Windows PE version tuple."""
    raw = str(version_str or "1.0.0.0").strip()
    m = re.match(r"^[vV]?([0-9]+(?:\.[0-9]+)*)(?:[-._]*(.*))?$", raw)
    nums: list[int] = []
    suffix_nums: list[int] = []
    if m:
        nums = [int(x) for x in m.group(1).split(".") if x.isdigit()]
        suffix = (m.group(2) or "").strip()
        if suffix:
            suffix_nums = [int(x) for x in re.findall(r"\d+", suffix)]
    else:
        nums = [int(x) for x in re.findall(r"\d+", raw)]

    while len(nums) < 3:
        nums.append(0)
    major, minor, patch = nums[0], nums[1], nums[2]
    build = nums[3] if len(nums) > 3 else (suffix_nums[0] if suffix_nums else 0)
    return tuple(max(0, min(int(n), 65535)) for n in (major, minor, patch, build))  # type: ignore[return-value]


DOWNLOAD_OPTIONS_PATH = ROOT_DIR / "download_options.json"


def read_source_version_and_channel() -> tuple[str, str]:
    """Read DEFAULT_LAUNCHER_VERSION from launcher_update.py and Default Channel from download_options.json."""
    ver = "v3.1"
    ch = ""
    try:
        txt = LAUNCHER_UPDATE_PATH.read_text(encoding="utf-8")
        mv = re.search(r'^DEFAULT_LAUNCHER_VERSION\s*=\s*["\']([^"\']+)["\']', txt, re.MULTILINE)
        if mv:
            ver = mv.group(1).strip()
        mc = re.search(r'^DEFAULT_CHANNEL\s*=\s*["\']([^"\']+)["\']', txt, re.MULTILINE)
        if mc:
            ch = mc.group(1).strip().lower()
    except Exception:
        pass
    try:
        if DOWNLOAD_OPTIONS_PATH.exists():
            import json
            opts = json.loads(DOWNLOAD_OPTIONS_PATH.read_text(encoding="utf-8"))
            if isinstance(opts, dict):
                raw_ch = opts.get("Default Channel")
                if not raw_ch and isinstance(opts.get("Updater Settings"), dict):
                    raw_ch = opts["Updater Settings"].get("Default Channel")
                if raw_ch:
                    ch = str(raw_ch).strip().lower()
    except Exception:
        pass
    if not ch:
        ch = "prerelease" if looks_like_prerelease(ver) else "stable"
    return ver, ch


def read_source_is_prerelease(version: str | None = None) -> bool:
    """Read DEFAULT_IS_PRERELEASE from source files, falling back to version tag pattern."""
    ver_val = version
    if ver_val is None:
        ver_val, _ = read_source_version_and_channel()
    if looks_like_prerelease(ver_val):
        return True
    for src in (INSTALLER_PATH, LAUNCHER_UPDATE_PATH):
        try:
            if src.exists():
                m = re.search(r"^DEFAULT_IS_PRERELEASE\s*=\s*(True|False)\b", src.read_text(encoding="utf-8"), re.MULTILINE)
                if m:
                    return m.group(1) == "True"
        except Exception:
            pass
    return False


def _replace_python_assignment(path: Path, var_name: str, new_val: str) -> bool:
    if not path.exists():
        return False
    orig_bytes = path.read_bytes()
    orig = orig_bytes.decode("utf-8")
    pattern = rf'^({re.escape(var_name)}\s*=\s*)["\']([^"\']*)["\']'
    updated, count = re.subn(pattern, rf'\g<1>"{new_val}"', orig, flags=re.MULTILINE)
    if count > 0 and (updated != orig or b"\r\n" in orig_bytes):
        path.write_bytes(updated.replace("\r\n", "\n").encode("utf-8"))
        return True
    return count > 0


def _replace_python_bool_assignment(path: Path, var_name: str, new_val: bool) -> bool:
    if not path.exists():
        return False
    orig_bytes = path.read_bytes()
    orig = orig_bytes.decode("utf-8")
    pattern = rf'^({re.escape(var_name)}\s*=\s*)(?:True|False)\b'
    lit = "True" if new_val else "False"
    updated, count = re.subn(pattern, rf'\g<1>{lit}', orig, flags=re.MULTILINE)
    if count > 0 and (updated != orig or b"\r\n" in orig_bytes):
        path.write_bytes(updated.replace("\r\n", "\n").encode("utf-8"))
        return True
    return count > 0


def sync_version_in_sources(
    version: str | None,
    default_channel: str | None = None,
    is_prerelease: bool | None = None,
    log_cb=None,
) -> list[str]:
    """Update DEFAULT_LAUNCHER_VERSION / DEFAULT_IS_PRERELEASE in source files and optional Default Channel in download_options.json."""
    clean_ver = str(version or "").strip() if version is not None else ""
    if version is not None and not clean_ver:
        raise ValueError("Version string cannot be empty.")

    eff_pre = (
        bool(is_prerelease)
        if is_prerelease is not None
        else ((default_channel == "prerelease") or looks_like_prerelease(clean_ver))
    )

    updated_files: list[str] = []
    for target in (LAUNCHER_UPDATE_PATH, INSTALLER_PATH):
        changed_any = False
        if clean_ver:
            changed_any = _replace_python_assignment(target, "DEFAULT_LAUNCHER_VERSION", clean_ver) or changed_any
        if clean_ver or is_prerelease is not None:
            changed_any = _replace_python_bool_assignment(target, "DEFAULT_IS_PRERELEASE", eff_pre) or changed_any
        if changed_any:
            try:
                updated_files.append(str(target.relative_to(ROOT_DIR)))
            except ValueError:
                updated_files.append(str(target))

    if default_channel in ("stable", "prerelease") and DOWNLOAD_OPTIONS_PATH.exists():
        import json
        try:
            opts = json.loads(DOWNLOAD_OPTIONS_PATH.read_text(encoding="utf-8"))
            if isinstance(opts, dict) and opts.get("Default Channel") != default_channel:
                opts["Default Channel"] = default_channel
                DOWNLOAD_OPTIONS_PATH.write_bytes((json.dumps(opts, indent=4) + "\n").encode("utf-8"))
                try:
                    updated_files.append(str(DOWNLOAD_OPTIONS_PATH.relative_to(ROOT_DIR)))
                except ValueError:
                    updated_files.append(str(DOWNLOAD_OPTIONS_PATH))
        except Exception:
            pass

    if log_cb:
        parts = []
        if clean_ver:
            parts.append(f"version='{clean_ver}'")
        if clean_ver or is_prerelease is not None:
            parts.append(f"prerelease={eff_pre}")
        if default_channel in ("stable", "prerelease"):
            parts.append(f"Default Channel='{default_channel}'")
        summary = ", ".join(parts) or "source config"
        log_cb(f"[*] Synced {summary} in {', '.join(updated_files) or 'no changes needed'}.")
    return updated_files


def load_compiler_settings(target_kind: str, config_path: Path | None = None) -> dict:
    """Load saved executable properties and build settings for `target_kind` ('installer' or 'launcher')."""
    import json
    cfg_file = Path(config_path) if config_path else COMPILER_CONFIG_PATH
    try:
        if cfg_file.is_file():
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                comp = data.get("compiler")
                if isinstance(comp, dict) and isinstance(comp.get(target_kind), dict):
                    return dict(comp[target_kind])
        if config_path is None and LEGACY_LAUNCHER_CONFIG_PATH.is_file():
            legacy_data = json.loads(LEGACY_LAUNCHER_CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(legacy_data, dict):
                comp = legacy_data.get("compiler")
                if isinstance(comp, dict) and isinstance(comp.get(target_kind), dict):
                    return dict(comp[target_kind])
    except Exception:
        pass
    return {}


def save_compiler_settings(meta: BuildMetadata, config_path: Path | None = None) -> Path:
    """Persist executable properties and compiler preferences into `compiler_config.json`."""
    import json
    cfg_file = Path(config_path) if config_path else COMPILER_CONFIG_PATH
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    try:
        if cfg_file.is_file():
            loaded = json.loads(cfg_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
    except Exception:
        data = {}

    compiler_node = data.get("compiler")
    if not isinstance(compiler_node, dict):
        compiler_node = {}
    src_ver, _ = read_source_version_and_channel()
    compiler_node[meta.target_kind] = {
        "version": str(meta.version or "").strip(),
        "source_version_snapshot": src_ver,
        "is_prerelease": bool(meta.is_prerelease),
        "product_name": meta.product_name,
        "file_description": meta.file_description,
        "company_name": meta.company_name,
        "copyright_text": meta.copyright_text,
        "language_name": meta.language_name,
        "update_source_version": bool(meta.update_source_version),
        "sync_default_channel": bool(meta.sync_default_channel),
        "out_dir": meta.out_dir,
        "onedir": bool(meta.onedir),
        "clean": bool(meta.clean),
        "console": bool(meta.console),
        "install_reqs": bool(meta.install_reqs),
        "pfx_path": meta.pfx_path,
        "cert_thumbprint": meta.cert_thumbprint,
        "timestamp_url": meta.timestamp_url,
        "codesign_identity": meta.codesign_identity,
        "target_win11": bool(meta.target_win11),
        "target_win7": bool(meta.target_win7),
        "target_macos": bool(meta.target_macos),
    }
    data["compiler"] = compiler_node

    payload = (json.dumps(data, indent=4) + "\n").encode("utf-8")
    tmp_file = cfg_file.with_name(cfg_file.name + ".tmp")
    try:
        tmp_file.write_bytes(payload)
        os.replace(str(tmp_file), str(cfg_file))
    except Exception:
        cfg_file.write_bytes(payload)
        try:
            tmp_file.unlink(missing_ok=True)
        except Exception:
            pass

    # Strip any legacy 'compiler' key from launcher_config.json when saving to default path
    if config_path is None and LEGACY_LAUNCHER_CONFIG_PATH.is_file():
        try:
            l_data = json.loads(LEGACY_LAUNCHER_CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(l_data, dict) and "compiler" in l_data:
                del l_data["compiler"]
                l_tmp = LEGACY_LAUNCHER_CONFIG_PATH.with_name("launcher_config.json.tmp")
                l_tmp.write_bytes((json.dumps(l_data, indent=4) + "\n").encode("utf-8"))
                os.replace(str(l_tmp), str(LEGACY_LAUNCHER_CONFIG_PATH))
        except Exception:
            pass
    return cfg_file


def default_metadata_for(
    target_kind: str,
    include_saved: bool = True,
    config_path: Path | None = None,
) -> BuildMetadata:
    ver, _ch = read_source_version_and_channel()
    src_pre = read_source_is_prerelease(ver)
    is_win = sys.platform == "win32"
    is_legacy_win = is_win and get_true_windows_version()[0] < 10
    if target_kind == "installer":
        meta = BuildMetadata(
            target_kind="installer",
            version=ver,
            is_prerelease=src_pre,
            product_name="FastMCL Installer",
            file_description="FastMCL Installer",
            company_name="cloudyhair6",
            copyright_text="2026 cloudyhair6 on github",
            sync_default_channel=True,
            target_win7=bool(is_win and (is_legacy_win or find_win7_python())),
            target_win11=is_win,
        )
    else:
        meta = BuildMetadata(
            target_kind="launcher",
            version=ver,
            is_prerelease=src_pre,
            product_name="FastMCL",
            file_description="FastMCL",
            company_name="cloudyhair6",
            copyright_text="2026 cloudyhair6 on github",
            sync_default_channel=True,
            target_win7=bool(is_win and (is_legacy_win or sys.version_info < (3, 9))),
            target_win11=bool(is_win and not is_legacy_win and (sys.version_info >= (3, 9) or find_win10_python())),
        )

    if not include_saved:
        return meta

    saved = load_compiler_settings(target_kind, config_path=config_path)
    if not saved:
        return meta

    for str_key in (
        "product_name",
        "file_description",
        "company_name",
        "copyright_text",
        "language_name",
        "out_dir",
        "pfx_path",
        "cert_thumbprint",
        "timestamp_url",
        "codesign_identity",
    ):
        if str_key in saved and isinstance(saved[str_key], str):
            val = saved[str_key]
            # Require non-empty product_name/file_description/out_dir/timestamp_url so blank strings don't break builds
            if str_key in ("product_name", "file_description", "out_dir", "timestamp_url") and not val.strip():
                continue
            setattr(meta, str_key, val)

    for bool_key in (
        "update_source_version",
        "sync_default_channel",
        "onedir",
        "clean",
        "console",
        "install_reqs",
        "target_win11",
        "target_win7",
        "target_macos",
    ):
        if bool_key in saved:
            setattr(meta, bool_key, bool(saved[bool_key]))

    same_src_ver = (saved.get("source_version_snapshot") == ver)
    if same_src_ver:
        if not meta.update_source_version and isinstance(saved.get("version"), str) and saved["version"].strip():
            meta.version = saved["version"].strip()
        if looks_like_prerelease(meta.version):
            meta.is_prerelease = True
        elif "is_prerelease" in saved:
            meta.is_prerelease = bool(saved["is_prerelease"])
    return meta


def get_true_windows_version() -> tuple[int, int, int]:
    """Return un-shimmed ``(major, minor, build)`` Windows version via ``RtlGetVersion``."""
    override = (os.environ.get("FASTMCL_WIN_VER") or "").strip()
    if override:
        parts = [int(x) for x in override.split(".") if x.strip().isdigit()]
        while len(parts) < 3:
            parts.append(0)
        return (parts[0], parts[1], parts[2])
    if sys.platform != "win32":
        return (0, 0, 0)
    try:
        import ctypes

        class _OSVERSIONINFOW(ctypes.Structure):
            _fields_ = [
                ("dwOSVersionInfoSize", ctypes.c_ulong),
                ("dwMajorVersion", ctypes.c_ulong),
                ("dwMinorVersion", ctypes.c_ulong),
                ("dwBuildNumber", ctypes.c_ulong),
                ("dwPlatformId", ctypes.c_ulong),
                ("szCSDVersion", ctypes.c_wchar * 128),
            ]

        info = _OSVERSIONINFOW()
        info.dwOSVersionInfoSize = ctypes.sizeof(_OSVERSIONINFOW)
        if ctypes.windll.ntdll.RtlGetVersion(ctypes.byref(info)) == 0 and info.dwMajorVersion > 0:
            return (int(info.dwMajorVersion), int(info.dwMinorVersion), int(info.dwBuildNumber))
    except Exception:
        pass
    try:
        wv = sys.getwindowsversion()
        return (int(wv.major), int(wv.minor), int(wv.build))
    except Exception:
        return (10, 0, 0)


def find_win10_python() -> str | None:
    """Locate a Python 3.9+ interpreter capable of building Windows 10/11 PyQt6 binaries."""
    if sys.platform != "win32":
        return None
    if sys.version_info >= (3, 9):
        return sys.executable

    candidates: list[str] = []
    env_py = (os.environ.get("FASTMCL_WIN10_PYTHON") or "").strip().strip('"')
    if env_py:
        candidates.append(env_py)

    py_launcher = shutil.which("py")
    if py_launcher:
        for ver_flag in ("-3.13", "-3.12", "-3.11", "-3.10", "-3.9", "-3"):
            try:
                probe = subprocess.run(
                    [py_launcher, ver_flag, "-c", "import sys; print(sys.executable) if sys.version_info >= (3, 9) else None"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                if probe.returncode == 0 and probe.stdout.strip():
                    candidates.append(probe.stdout.strip())
                    break
            except Exception:
                pass

    local_app = os.environ.get("LOCALAPPDATA", "")
    for root_dir in (os.environ.get("ProgramFiles", ""), local_app and str(Path(local_app) / "Programs" / "Python"), "C:\\"):
        if not root_dir or not os.path.isdir(root_dir):
            continue
        for tag in ("Python313", "Python312", "Python311", "Python310", "Python39"):
            candidates.append(str(Path(root_dir) / tag / "python.exe"))

    seen = set()
    for cand in candidates:
        norm = os.path.normcase(os.path.abspath(cand))
        if norm in seen or not os.path.isfile(cand):
            continue
        seen.add(norm)
        try:
            chk = subprocess.run(
                [cand, "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)"],
                capture_output=True,
                timeout=3,
            )
            if chk.returncode == 0:
                return cand
        except Exception:
            pass
    return None


def find_win7_python() -> str | None:
    """Locate a Python 3.8 (<= 3.8.x) interpreter capable of building Windows 7 binaries."""
    if sys.platform != "win32":
        return None
    if sys.version_info[:2] == (3, 8):
        return sys.executable

    candidates: list[str] = []
    env_py = (os.environ.get("FASTMCL_WIN7_PYTHON") or "").strip().strip('"')
    if env_py:
        candidates.append(env_py)
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        candidates.append(str(Path(local_app) / "Programs" / "Python" / "Python38-Win7" / "python.exe"))
        candidates.append(str(Path(local_app) / "Programs" / "Python" / "Python38" / "python.exe"))
        candidates.append(str(Path(local_app) / "Programs" / "Python" / "Python38-32" / "python.exe"))
    for root_dir in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", ""), "C:\\"):
        if root_dir:
            candidates.append(str(Path(root_dir) / "Python38" / "python.exe"))
            candidates.append(str(Path(root_dir) / "Python38-Win7" / "python.exe"))

    py_launcher = shutil.which("py")
    if py_launcher:
        try:
            probe = subprocess.run(
                [py_launcher, "-3.8", "-c", "import sys; print(sys.executable)"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if probe.returncode == 0 and probe.stdout.strip():
                candidates.append(probe.stdout.strip())
        except Exception:
            pass

    seen = set()
    for cand in candidates:
        norm = os.path.normcase(os.path.abspath(cand))
        if norm in seen or not os.path.isfile(cand):
            continue
        seen.add(norm)
        try:
            chk = subprocess.run(
                [cand, "-c", "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 8) else 1)"],
                capture_output=True,
                timeout=3,
            )
            if chk.returncode == 0:
                return cand
        except Exception:
            pass
    return None


def resolve_build_python(meta: BuildMetadata) -> str:
    """Return the Python interpreter to invoke PyInstaller with for this target metadata."""
    if sys.platform != "win32":
        return sys.executable

    is_legacy_win = get_true_windows_version()[0] < 10
    # Universal Windows installer: prefer Python 3.8 + PyQt5 when available so one single
    # FastMCL-Installer.exe runs natively on Windows 7, 8, 10, and 11.
    if getattr(meta, "target_kind", "") == "installer":
        win7_py = find_win7_python()
        if win7_py and (getattr(meta, "target_win7", False) or getattr(meta, "target_win11", True) or is_legacy_win):
            return win7_py
        if is_legacy_win or (getattr(meta, "target_win7", False) and not getattr(meta, "target_win11", False)):
            raise RuntimeError(
                "Windows 7 builds require Python 3.8 + PyQt5 (not found).\n"
                "Install Python 3.8.10 to %LOCALAPPDATA%\\Programs\\Python\\Python38-Win7 (or set FASTMCL_WIN7_PYTHON) "
                "and install backend/requirements.txt under it."
            )
        return find_win10_python() or sys.executable

    if getattr(meta, "target_win7", False):
        win7_py = find_win7_python()
        if win7_py:
            return win7_py
        raise RuntimeError(
            "Windows 7 builds require Python 3.8 + PyQt5 (not found).\n"
            "Install Python 3.8.10 to %LOCALAPPDATA%\\Programs\\Python\\Python38-Win7 (or set FASTMCL_WIN7_PYTHON) "
            "and install backend/requirements.txt under it."
        )

    if is_legacy_win:
        win7_py = find_win7_python()
        if win7_py:
            return win7_py
    win10_py = find_win10_python()
    if win10_py:
        return win10_py
    return sys.executable


def ensure_build_dependencies(force_install: bool = False, log_cb=None, python_exe: str | None = None):
    """Ensure PyInstaller (and backend/requirements.txt if missing) are installed."""
    py = python_exe or sys.executable
    need_install = force_install
    if not need_install:
        res = subprocess.run(
            [py, "-m", "PyInstaller", "--version"],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            need_install = True

    if need_install:
        req_file = BACKEND_DIR / "requirements.txt"
        if log_cb:
            log_cb(f"[*] Installing dependencies from {req_file} using {py}...")
        else:
            print(f"[*] Installing dependencies from {req_file} using {py}...", flush=True)
        subprocess.run(
            [py, "-m", "pip", "install", "--prefer-binary", "-r", str(req_file)],
            check=True,
        )


def prepare_pyinstaller_work_dir(target_name: str, clean: bool = True) -> tuple[Path, Path]:
    """Return `(spec_dir, work_dir)` in system temp, wiping cached work artifacts when `clean` is True."""
    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(target_name or "build")).strip("._") or "build"
    base_dir = Path(tempfile.gettempdir()) / "FastMCL_pyinstaller_build" / safe_name
    base_dir.mkdir(parents=True, exist_ok=True)
    work_dir = base_dir / "work"
    spec_dir = base_dir

    if clean:
        for stale in list(base_dir.glob("*.spec")) + list(base_dir.glob("*_version_info.txt")):
            try:
                stale.unlink()
            except OSError:
                pass
        for old_work in list(base_dir.glob("work*")):
            try:
                if old_work.is_dir():
                    shutil.rmtree(old_work, ignore_errors=True)
                else:
                    old_work.unlink()
            except OSError:
                pass
        if work_dir.exists():
            work_dir = base_dir / f"work_{os.getpid()}"
        # Verify spec_dir is writable in case a lingering handle locked a previous .spec
        probe_spec = spec_dir / (
            "FastMCL.spec" if safe_name == "launcher" else "FastMCL-Installer.spec"
        )
        if probe_spec.exists():
            spec_dir = Path(tempfile.mkdtemp(prefix=f"FastMCL_{safe_name}_", dir=str(base_dir.parent)))

    work_dir.mkdir(parents=True, exist_ok=True)
    return spec_dir, work_dir


def _write_nearest_ico_from_png(png_src: Path, ico_dest: Path) -> Path | None:
    """Convert a crisp pixel-art PNG into a multi-size .ico without requiring Pillow."""
    try:
        from backend.config import write_crisp_ico_from_path

        return write_crisp_ico_from_path(png_src, ico_dest)
    except Exception:
        return None


def prepare_icon(work_dir: Path, target_kind: str = "launcher") -> str | None:
    """Return platform icon path prioritizing .png (upscaled without smoothing) with .ico fallback."""
    icon_dir = ROOT_DIR / "images" / "icon"
    if target_kind == "installer":
        pairs = [
            (icon_dir / "FastMCL-installer-icon.png", icon_dir / "FastMCL-installer-icon.ico"),
            (icon_dir / "FastMCL-icon.png", icon_dir / "FastMCL-icon.ico"),
        ]
        out_stem = "FastMCL-Installer"
    else:
        pairs = [
            (icon_dir / "FastMCL-icon.png", icon_dir / "FastMCL-icon.ico"),
        ]
        out_stem = "FastMCL"

    work_dir.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        from backend.config import write_crisp_icns_from_path

        icns_dest = work_dir / f"{out_stem}.icns"
        for png_src, ico_src in pairs:
            for src in (png_src, ico_src):
                if not src.exists():
                    continue
                if write_crisp_icns_from_path(src, icns_dest) is not None:
                    return str(icns_dest)
    else:
        for png_src, ico_src in pairs:
            if png_src.exists():
                built = _write_nearest_ico_from_png(png_src, work_dir / f"{out_stem}.ico")
                if built is not None:
                    return str(built)
            if ico_src.exists():
                return str(ico_src)

    for _png_src, ico_src in pairs:
        if ico_src.exists():
            return str(ico_src)
    return None


def generate_windows_version_file(meta: BuildMetadata, work_dir: Path, exe_filename: str) -> Path:
    """Generate a PyInstaller VSVersionInfo file setting Properties -> Details, Language & Pre-release flags."""
    import PyInstaller.utils.win32.versioninfo as vi

    work_dir.mkdir(parents=True, exist_ok=True)
    ver_tuple = parse_windows_version_tuple(meta.version)
    dotted_ver = ".".join(str(x) for x in ver_tuple)
    prod_ver_str = str(meta.version).strip() or dotted_ver
    if meta.is_prerelease and "pre-release" not in prod_ver_str.lower() and not looks_like_prerelease(prod_ver_str):
        prod_ver_str = f"{prod_ver_str} (Pre-release)"

    _, lcid, string_table_id = resolve_language(meta.language_name)
    internal_name = os.path.splitext(exe_filename)[0]
    flags = 0x2 if meta.is_prerelease else 0x0  # VS_FF_PRERELEASE = 0x2

    vinfo = vi.VSVersionInfo(
        ffi=vi.FixedFileInfo(
            filevers=ver_tuple,
            prodvers=ver_tuple,
            mask=0x3F,
            flags=flags,
            OS=0x40004,  # VOS_NT_WINDOWS32
            fileType=0x1,  # VFT_APP
            subtype=0x0,
            date=(0, 0),
        ),
        kids=[
            vi.StringFileInfo([
                vi.StringTable(
                    string_table_id,
                    [
                        vi.StringStruct("CompanyName", meta.company_name.strip()),
                        vi.StringStruct("FileDescription", meta.file_description.strip() or meta.product_name.strip()),
                        vi.StringStruct("FileVersion", dotted_ver),
                        vi.StringStruct("InternalName", internal_name),
                        vi.StringStruct("LegalCopyright", meta.copyright_text.strip()),
                        vi.StringStruct("OriginalFilename", exe_filename),
                        vi.StringStruct("ProductName", meta.product_name.strip()),
                        vi.StringStruct("ProductVersion", prod_ver_str),
                        vi.StringStruct("SpecialBuild", "Pre-release" if meta.is_prerelease else ""),
                    ],
                )
            ]),
            vi.VarFileInfo([vi.VarStruct("Translation", [lcid, 1200])]),
        ],
    )

    out_path = work_dir / f"{internal_name}_version_info.txt"
    out_path.write_text(str(vinfo), encoding="utf-8")
    return out_path


def patch_macos_info_plist(app_path: Path, meta: BuildMetadata):
    """Populate CFBundleShortVersionString, CFBundleName, and NSHumanReadableCopyright in Info.plist."""
    plist_path = app_path / "Contents" / "Info.plist"
    if not plist_path.exists():
        return
    try:
        import plistlib
        with open(plist_path, "rb") as f:
            data = plistlib.load(f)
        ver_tuple = parse_windows_version_tuple(meta.version)
        data["CFBundleName"] = meta.product_name.strip()
        data["CFBundleDisplayName"] = meta.file_description.strip() or meta.product_name.strip()
        data["CFBundleShortVersionString"] = str(meta.version).strip().lstrip("vV")
        data["CFBundleVersion"] = ".".join(str(x) for x in ver_tuple)
        data["FastMCLPrerelease"] = bool(meta.is_prerelease)
        if meta.copyright_text.strip():
            data["NSHumanReadableCopyright"] = meta.copyright_text.strip()
        with open(plist_path, "wb") as f:
            plistlib.dump(data, f)
    except Exception:
        pass


def create_macos_zip(app_path: Path, zip_path: Path):
    if zip_path.exists():
        zip_path.unlink()
    ditto_bin = shutil.which("ditto")
    if ditto_bin:
        subprocess.run(
            [ditto_bin, "-c", "-k", "--sequesterRsrc", "--keepParent", str(app_path), str(zip_path)],
            check=True,
        )
        return
    zip_bin = shutil.which("zip")
    if zip_bin:
        subprocess.run([zip_bin, "-qry", str(zip_path), app_path.name], cwd=str(app_path.parent), check=True)


def _find_signtool() -> str | None:
    in_path = shutil.which("signtool")
    if in_path:
        return in_path
    kits_root = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "bin"
    if kits_root.exists():
        cands = sorted(kits_root.glob("**/x64/signtool.exe"), reverse=True)
        if cands:
            return str(cands[0])
    return None


def sign_artifact_if_requested(artifact: Path, meta: BuildMetadata, log_cb=None):
    """Apply Authenticode signing on Windows (.pfx or Cert Thumbprint) or codesign on macOS."""
    def log(msg: str):
        if log_cb:
            log_cb(msg)
        else:
            print(msg, flush=True)

    if sys.platform == "darwin" and meta.codesign_identity.strip() and artifact.exists():
        log(f"[*] Signing macOS bundle with identity '{meta.codesign_identity.strip()}'...")
        subprocess.run(
            ["codesign", "--force", "--deep", "--sign", meta.codesign_identity.strip(), str(artifact)],
            check=True,
        )
        log("[OK] macOS codesign succeeded.")
        return

    if sys.platform != "win32" or not artifact.is_file():
        return

    pfx = meta.pfx_path.strip()
    thumb = meta.cert_thumbprint.strip()
    if not pfx and not thumb:
        return

    ts_url = meta.timestamp_url.strip() or "http://timestamp.digicert.com"
    signtool = _find_signtool()
    if signtool:
        cmd = [signtool, "sign", "/fd", "SHA256", "/tr", ts_url, "/td", "SHA256"]
        if pfx:
            cmd.extend(["/f", pfx])
            if meta.pfx_password:
                cmd.extend(["/p", meta.pfx_password])
        elif thumb:
            cmd.extend(["/sha1", thumb])
        if meta.file_description.strip():
            cmd.extend(["/d", meta.file_description.strip()])
        cmd.append(str(artifact))
        log(f"[*] Signing {artifact.name} with signtool.exe...")
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"signtool failed:\n{res.stderr or res.stdout}")
        log(f"[OK] Authenticode signed: {artifact.name}")
        return

    # Fallback: PowerShell Set-AuthenticodeSignature
    log(f"[*] signtool.exe not found; signing {artifact.name} via PowerShell Set-AuthenticodeSignature...")
    env = os.environ.copy()
    env["FASTMCL_SIGN_TARGET"] = str(artifact)
    env["FASTMCL_SIGN_TS"] = ts_url
    if pfx:
        env["FASTMCL_SIGN_PFX"] = pfx
        env["FASTMCL_SIGN_PASS"] = meta.pfx_password
        ps_body = (
            "$ErrorActionPreference = 'Stop'; "
            "if ($env:FASTMCL_SIGN_PASS) { "
            "$sec = ConvertTo-SecureString -String $env:FASTMCL_SIGN_PASS -AsPlainText -Force; "
            "$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($env:FASTMCL_SIGN_PFX, $sec); "
            "} else { "
            "$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($env:FASTMCL_SIGN_PFX); "
            "}; "
            "$res = Set-AuthenticodeSignature -FilePath $env:FASTMCL_SIGN_TARGET -Certificate $cert -HashAlgorithm SHA256 -TimestampServer $env:FASTMCL_SIGN_TS; "
            "if ($res.Status -ne 'Valid') { throw ('Signature status: ' + $res.Status + ' - ' + $res.StatusMessage) }"
        )
    else:
        env["FASTMCL_SIGN_THUMB"] = thumb
        ps_body = (
            "$ErrorActionPreference = 'Stop'; "
            "$cert = Get-ChildItem -Path Cert:\\CurrentUser\\My\\$env:FASTMCL_SIGN_THUMB; "
            "if (-not $cert) { throw 'Certificate thumbprint not found in Cert:\\CurrentUser\\My' }; "
            "$res = Set-AuthenticodeSignature -FilePath $env:FASTMCL_SIGN_TARGET -Certificate $cert -HashAlgorithm SHA256 -TimestampServer $env:FASTMCL_SIGN_TS; "
            "if ($res.Status -ne 'Valid') { throw ('Signature status: ' + $res.Status + ' - ' + $res.StatusMessage) }"
        )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_body],
        env=env,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Authenticode signing failed:\n{res.stderr or res.stdout}")
    log(f"[OK] Authenticode signed via PowerShell: {artifact.name}")


def run_subprocess_streaming(cmd: list[str], cwd: Path, log_cb=None):
    if log_cb is None:
        subprocess.run(cmd, cwd=str(cwd), check=True)
        return
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=flags,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        log_cb(line.rstrip("\r\n"))
    rc = proc.wait()
    if rc != 0:
        raise subprocess.CalledProcessError(rc, cmd)


_SPEC_FILTER_HELPER = '''
def _fastmcl_keep_toc_entry(entry, target_kind):
    import os
    dest = str(entry[0] if entry else "").replace("\\\\", "/").lower()
    if not dest:
        return True
    base = dest.rsplit("/", 1)[-1]
    stem = base[3:] if base.startswith("lib") else base

    # Drop debug symbols/paks & DevTools resources (~28 MB saved on Launcher)
    if dest.endswith((".debug.pak", ".debug.bin")) or base == "qtwebengine_devtools_resources.pak":
        return False

    # Keep only English Qt translations & WebEngine locale (~13 MB saved)
    if "/qtwebengine_locales/" in dest:
        return base == "en-us.pak"
    if "/translations/" in dest and base.endswith(".qm"):
        return base.endswith(("_en.qm", "_en_us.qm", "_en_gb.qm"))

    # Drop unused Qt plugin categories
    for unused_dir in (
        "/plugins/sqldrivers/",
        "/plugins/assetimporters/",
        "/plugins/sceneparsers/",
        "/plugins/multimedia/",
        "/plugins/qmlls/",
        "/plugins/qmllint/",
        "/plugins/renderers/",
        "/plugins/generic/",
        "/plugins/position/",
    ):
        if unused_dir in dest:
            return False

    if os.name == "nt" and "/plugins/platforms/" in dest and base in ("qminimal.dll", "qoffscreen.dll", "qwebgl.dll"):
        return False
    if os.name == "nt" and "/plugins/platformthemes/" in dest and base == "qxdgdesktopportal.dll":
        return False

    if "/plugins/imageformats/" in dest:
        keep_imgs = ("qico.", "qsvg.", "qgif.", "qjpeg.") if target_kind == "launcher" else ("qico.", "qsvg.")
        if not stem.startswith(keep_imgs):
            return False

    if base == "opengl32sw.dll":
        return False

    if target_kind == "installer":
        if (
            any(p in dest for p in ("/qt6/bin/qt6", "/qt5/bin/qt5"))
            or base.startswith(("qt6", "qt5"))
        ) and not base.startswith((
            "qt6core", "qt6gui", "qt6widgets", "qt6svg",
            "qt5core", "qt5gui", "qt5widgets", "qt5svg",
        )):
            return False
        if "/qml/" in dest:
            return False
    else:
        unused_qt_prefixes = (
            "qt6pdf", "qt6quick3d", "qt6shadertools", "qt6multimedia", "qt6spatialaudio",
            "qt6remoteobjects", "qt6quickcontrols2", "qt6quickdialogs2", "qt6quicktemplates2",
            "qt6quickeffects", "qt6quickshapes", "qt6quickparticles", "qt6quicklayouts",
            "qt6quicktimeline", "qt6quickvectorimage", "qt6quicktest", "qt6sensors", "qt6serialport", "qt6sql",
            "qt6test", "qt6texttospeech", "qt6websockets", "qt6statemachine", "qt6designer",
            "qt6help", "qt6nfc", "qt6bluetooth", "qt6qmlcompiler",
            "qt5pdf", "qt5quick3d", "qt5shadertools", "qt5multimedia", "qt5spatialaudio",
            "qt5remoteobjects", "qt5quickcontrols2", "qt5quickdialogs2", "qt5quicktemplates2",
            "qt5quickparticles", "qt5quicktest", "qt5sensors", "qt5serialport", "qt5sql", "qt5test",
            "qt5texttospeech", "qt5websockets", "qt5statemachine", "qt5designer", "qt5help",
            "qt5nfc", "qt5bluetooth", "qt5qmlcompiler",
        )
        if base.startswith(unused_qt_prefixes):
            return False
        if "/qml/" in dest and not any(k in dest for k in ("/qml/qtwebengine/", "/qml/qtwebchannel/")):
            return False

    return True
'''


def build_with_pruned_spec(
    target_kind: str,
    spec_args: list[str],
    out_dir: Path,
    pyi_work_dir: Path,
    spec_dir: Path,
    exe_name: str,
    clean: bool = True,
    log_cb=None,
    python_exe: str | None = None,
) -> Path:
    """Generate a PyInstaller .spec, prune unused Qt debug/locale/plugin bloat, and build the binary."""
    py = python_exe or sys.executable
    makespec_cmd = [py, "-m", "PyInstaller.utils.cliutils.makespec", *spec_args]
    run_subprocess_streaming(makespec_cmd, ROOT_DIR, log_cb=log_cb)

    spec_file = spec_dir / f"{exe_name}.spec"
    if not spec_file.exists():
        cands = sorted(spec_dir.glob("*.spec"))
        if not cands:
            raise FileNotFoundError(f"Expected .spec file not generated in {spec_dir}")
        spec_file = cands[0]

    spec_src = spec_file.read_text(encoding="utf-8")
    filter_block = (
        f"{_SPEC_FILTER_HELPER}\n"
        f"a.binaries = [e for e in a.binaries if _fastmcl_keep_toc_entry(e, {target_kind!r})]\n"
        f"a.datas = [e for e in a.datas if _fastmcl_keep_toc_entry(e, {target_kind!r})]\n\n"
    )
    marker = "pyz = PYZ("
    if marker in spec_src:
        spec_src = spec_src.replace(marker, filter_block + marker, 1)
    else:
        spec_src = filter_block + spec_src
    spec_file.write_text(spec_src, encoding="utf-8")

    build_cmd = [
        py,
        "-m",
        "PyInstaller",
        "--noconfirm",
        *(["--clean"] if clean else []),
        "--distpath",
        str(out_dir),
        "--workpath",
        str(pyi_work_dir),
        str(spec_file),
    ]
    run_subprocess_streaming(build_cmd, ROOT_DIR, log_cb=log_cb)
    return spec_file


def build_arg_parser(target_kind: str, description: str) -> argparse.ArgumentParser:
    defaults = default_metadata_for(target_kind)
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--gui", action="store_true", help="Launch graphical compiler window (default when run with no flags)")
    p.add_argument("--no-gui", "--cli", action="store_true", dest="no_gui", help="Run headless CLI build without opening GUI")
    p.add_argument("--version", type=str, default=defaults.version, help=f"Version tag (current: {defaults.version})")
    p.add_argument("--prerelease", action="store_true", help="Mark compiled executable & metadata as Pre-release")
    p.add_argument("--stable", action="store_true", help="Explicitly mark compiled executable as Stable release")
    p.add_argument("--no-update-source-version", action="store_true", help="Do not modify DEFAULT_LAUNCHER_VERSION in source files")
    p.add_argument("--sync-default-channel", dest="sync_default_channel", action="store_true", default=None, help="Sync 'Default Channel' in download_options.json to prerelease/stable")
    p.add_argument("--no-sync-default-channel", dest="sync_default_channel", action="store_false", help="Do not modify 'Default Channel' in download_options.json")
    p.add_argument("--product-name", type=str, default=defaults.product_name, help="PE ProductName / macOS CFBundleName")
    p.add_argument("--description", type=str, default=defaults.file_description, help="PE FileDescription / Windows Taskbar label")
    p.add_argument("--author", "--company", "--publisher", type=str, default=defaults.company_name, dest="company_name", help="PE CompanyName (Author / Publisher)")
    p.add_argument("--copyright", type=str, default=defaults.copyright_text, dest="copyright_text", help="PE LegalCopyright string")
    p.add_argument("--language", type=str, default=defaults.language_name, help="PE VersionInfo language (e.g. 'English (United States)', 'English (United Kingdom)', or '0409')")
    p.add_argument("--out-dir", type=str, default=defaults.out_dir, help="Output directory (default: dist)")
    p.add_argument("--onedir", dest="onedir", action="store_true", default=None, help="Build directory bundle instead of single-file executable")
    p.add_argument("--onefile", dest="onedir", action="store_false", help="Build single-file executable")
    p.add_argument("--no-clean", action="store_true", help="Reuse previous PyInstaller cache")
    p.add_argument("--console", dest="console", action="store_true", default=None, help="Keep console window attached for debugging")
    p.add_argument("--windowed", dest="console", action="store_false", help="Hide console window (GUI binary)")
    p.add_argument("--install-reqs", dest="install_reqs", action="store_true", default=None, help="Force pip install -r backend/requirements.txt first")
    p.add_argument("--pfx", type=str, default=defaults.pfx_path, help="Optional .pfx/.p12 Code Signing certificate path for Windows Authenticode signing")
    p.add_argument("--pfx-password", type=str, default="", help="Optional password for --pfx certificate")
    p.add_argument("--cert-thumbprint", type=str, default=defaults.cert_thumbprint, help="Optional SHA-1 certificate thumbprint in Windows Cert:\\CurrentUser\\My")
    p.add_argument("--timestamp-url", type=str, default=defaults.timestamp_url, help="RFC3161 timestamp server URL")
    p.add_argument("--codesign-identity", type=str, default=defaults.codesign_identity, help="Optional macOS codesign identity")
    p.add_argument(
        "--target-win11",
        "--win11",
        "--win10",
        dest="target_win11",
        action="store_true",
        default=None,
        help="Build Windows 10/11 executable (.exe)",
    )
    p.add_argument(
        "--target-win7",
        "--win7",
        dest="target_win7",
        action="store_true",
        default=None,
        help="Build Windows 7+ compatible binary using Python 3.8 + PyQt5 (*-Win7.exe)",
    )
    p.add_argument(
        "--all-win",
        dest="all_win",
        action="store_true",
        default=False,
        help="Build both Windows 10/11 (.exe) and Windows 7+ (*-Win7.exe)",
    )
    p.add_argument(
        "--target-macos",
        "--macos",
        dest="target_macos",
        action="store_true",
        default=None,
        help="Build macOS .app bundle (must be run on macOS)",
    )
    p.add_argument("--save-settings", action="store_true", help="Save executable properties & CLI build options for future compiles")
    return p


def metadata_from_args(args: argparse.Namespace, target_kind: str) -> BuildMetadata:
    defaults = default_metadata_for(target_kind)
    ver_clean = args.version.strip()
    if args.prerelease:
        is_pre = True
    elif args.stable:
        is_pre = False
    elif ver_clean != defaults.version:
        is_pre = looks_like_prerelease(ver_clean)
    else:
        is_pre = defaults.is_prerelease

    is_win = sys.platform == "win32"
    is_legacy_win = is_win and get_true_windows_version()[0] < 10
    if target_kind == "installer" and is_win:
        if getattr(args, "all_win", False) or (args.target_win11 is None and args.target_win7 is None):
            t_win11 = True
            t_win7 = bool(is_legacy_win or find_win7_python())
        else:
            t_win11 = bool(args.target_win11)
            t_win7 = bool(args.target_win7)
    elif getattr(args, "all_win", False):
        t_win11 = is_win
        t_win7 = is_win
    elif args.target_win11 is not None or args.target_win7 is not None:
        t_win11 = bool(args.target_win11)
        t_win7 = bool(args.target_win7)
    elif getattr(args, "no_gui", False):
        t_win7 = bool(is_win and (is_legacy_win or sys.version_info < (3, 9)))
        t_win11 = bool(is_win and not t_win7)
    else:
        t_win11 = defaults.target_win11
        t_win7 = defaults.target_win7

    t_macos = defaults.target_macos if args.target_macos is None else bool(args.target_macos)

    return BuildMetadata(
        target_kind=target_kind,
        version=ver_clean,
        is_prerelease=is_pre,
        product_name=args.product_name,
        file_description=args.description,
        company_name=args.company_name,
        copyright_text=args.copyright_text,
        language_name=args.language,
        update_source_version=not args.no_update_source_version,
        sync_default_channel=(defaults.sync_default_channel if args.sync_default_channel is None else bool(args.sync_default_channel)),
        out_dir=args.out_dir,
        onedir=(defaults.onedir if args.onedir is None else bool(args.onedir)),
        clean=(defaults.clean if not args.no_clean else False),
        console=(defaults.console if args.console is None else bool(args.console)),
        install_reqs=(defaults.install_reqs if args.install_reqs is None else bool(args.install_reqs)),
        pfx_path=args.pfx,
        pfx_password=args.pfx_password,
        cert_thumbprint=args.cert_thumbprint,
        timestamp_url=args.timestamp_url,
        codesign_identity=args.codesign_identity,
        target_win7=t_win7,
        target_win11=t_win11,
        target_macos=t_macos,
    )


def build_selected_targets(meta: BuildMetadata, build_fn, log_cb=None) -> list[Path]:
    """Compile all target platforms selected in `meta` and return their output artifact paths."""
    from dataclasses import replace

    artifacts: list[Path] = []
    if sys.platform == "win32":
        if meta.target_kind == "installer":
            if not (getattr(meta, "target_win11", False) or getattr(meta, "target_win7", False)):
                raise ValueError("Select the Windows build target to compile FastMCL-Installer.exe.")
            use_win7_universal = bool(find_win7_python()) and (
                getattr(meta, "target_win7", False) or getattr(meta, "target_win11", False)
            )
            sub_meta = replace(
                meta,
                target_win7=use_win7_universal,
                target_win11=True,
                target_macos=False,
            )
            artifacts.append(build_fn(sub_meta, log_cb=log_cb))
            return artifacts

        targets: list[tuple[str, bool]] = []
        if getattr(meta, "target_win11", False):
            targets.append(("Windows 10/11", False))
        if getattr(meta, "target_win7", False):
            targets.append(("Windows 7+", True))
        if not targets:
            raise ValueError("Select at least one Windows build target (Windows 10/11 or Windows 7+).")

        for idx, (label, is_win7) in enumerate(targets):
            if log_cb and len(targets) > 1:
                log_cb(f"\n=== [{idx + 1}/{len(targets)}] Compiling target: {label} ===")
            sub_meta = replace(
                meta,
                target_win7=is_win7,
                target_win11=(not is_win7),
                target_macos=False,
                update_source_version=(meta.update_source_version if idx == 0 else False),
                sync_default_channel=(meta.sync_default_channel if idx == 0 else False),
            )
            artifacts.append(build_fn(sub_meta, log_cb=log_cb))
        return artifacts

    if sys.platform == "darwin" and not getattr(meta, "target_macos", True):
        raise ValueError("Select the macOS target to compile on macOS.")
    artifacts.append(build_fn(meta, log_cb=log_cb))
    return artifacts


def run_compiler_entrypoint(target_kind: str, description: str, build_fn, argv: list[str] | None = None):
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_arg_parser(target_kind, description)
    args = parser.parse_args(raw_argv)
    meta = metadata_from_args(args, target_kind)
    if getattr(args, "save_settings", False):
        save_compiler_settings(meta)

    open_gui = args.gui or (len(raw_argv) == 0)
    if open_gui and not args.no_gui:
        run_compiler_gui(meta, build_fn)
        return
    build_selected_targets(meta, build_fn)


def run_compiler_gui(initial_meta: BuildMetadata, build_fn):
    """Launch PyQt6/PyQt5 GUI (with Tkinter fallback) for configuring metadata, updating version, signing, and compiling."""
    pref = (os.environ.get("FASTMCL_QT_API") or "").strip()
    if pref == "5":
        order = ("PyQt5", "PyQt6")
    elif pref == "6":
        order = ("PyQt6",)
    elif sys.platform == "win32" and get_true_windows_version()[0] < 10:
        order = ("PyQt5", "PyQt6")
    else:
        order = ("PyQt6", "PyQt5")
    for pkg in order:
        try:
            if pkg == "PyQt6":
                from PyQt6 import QtCore, QtGui, QtWidgets
            else:
                from PyQt5 import QtCore, QtGui, QtWidgets
                if QtWidgets.QApplication.instance() is None:
                    for attr_name in ("AA_EnableHighDpiScaling", "AA_UseHighDpiPixmaps"):
                        attr = getattr(QtCore.Qt, attr_name, None)
                        if attr is not None:
                            try:
                                QtCore.QCoreApplication.setAttribute(attr, True)
                            except Exception:
                                pass
            _run_qt_compiler_gui(QtCore, QtGui, QtWidgets, initial_meta, build_fn)
            return
        except ImportError:
            continue
    _run_tk_compiler_gui(initial_meta, build_fn)


def _run_qt_compiler_gui(QtCore, QtGui, QtWidgets, initial_meta: BuildMetadata, build_fn):
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"cloudyhair6.fastmcl.compiler.{initial_meta.target_kind}")
        except Exception:
            pass

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    title_kind = "Launcher" if initial_meta.target_kind == "launcher" else "Installer"
    app.setApplicationName(f"FastMCL {title_kind} Compiler")
    app.setApplicationDisplayName(f"FastMCL {title_kind} Compiler")

    icon_dir = ROOT_DIR / "images" / "icon"
    candidates = (
        [
            icon_dir / "FastMCL-installer-icon.png",
            icon_dir / "FastMCL-installer-icon.ico",
            icon_dir / "FastMCL-icon.png",
            icon_dir / "FastMCL-icon.ico",
        ]
        if initial_meta.target_kind == "installer"
        else [
            icon_dir / "FastMCL-icon.png",
            icon_dir / "FastMCL-icon.ico",
        ]
    )
    app_icon = QtGui.QIcon()
    for cand in candidates:
        if not cand.exists():
            continue
        if cand.suffix.lower() == ".png":
            raw = QtGui.QPixmap(str(cand))
            if not raw.isNull():
                for sz in (16, 20, 24, 30, 32, 36, 40, 48, 54, 60, 64, 68, 72, 80, 96, 128, 256):
                    mode = (
                        QtCore.Qt.TransformationMode.FastTransformation
                        if (sz >= min(raw.width(), raw.height()) or max(raw.width(), raw.height()) <= 64)
                        else QtCore.Qt.TransformationMode.SmoothTransformation
                    )
                    app_icon.addPixmap(raw.scaled(sz, sz, QtCore.Qt.AspectRatioMode.KeepAspectRatio, mode))
                if not app_icon.isNull():
                    break
        else:
            app_icon.addFile(str(cand))
            if not app_icon.isNull():
                break
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    win = QtWidgets.QWidget()
    win.setWindowTitle(f"FastMCL {title_kind} Compiler")
    win.resize(720, 680)
    root_layout = QtWidgets.QVBoxLayout(win)
    root_layout.setContentsMargins(16, 16, 16, 16)
    root_layout.setSpacing(10)

    hdr = QtWidgets.QLabel(f"Compile {title_kind} ({'launcher.py' if initial_meta.target_kind == 'launcher' else 'installer.py'})")
    hdr.setStyleSheet("font-size: 16px; font-weight: bold;")
    root_layout.addWidget(hdr)

    # 1. Version & Release Box
    ver_box = QtWidgets.QGroupBox("Version & Source Sync")
    ver_form = QtWidgets.QFormLayout(ver_box)

    ver_edit = QtWidgets.QLineEdit(initial_meta.version)
    ver_edit.setPlaceholderText("e.g. v3.1 or v3.1-pre01")
    ver_form.addRow("Release Version:", ver_edit)

    pre_cb = QtWidgets.QCheckBox("Mark as Pre-release (sets Windows PE VS_FF_PRERELEASE flag + label)")
    pre_cb.setChecked(initial_meta.is_prerelease)
    ver_form.addRow("", pre_cb)

    sync_src_cb = QtWidgets.QCheckBox("Update DEFAULT_LAUNCHER_VERSION && DEFAULT_IS_PRERELEASE in backend/launcher_update.py && installer.py")
    sync_src_cb.setChecked(initial_meta.update_source_version)
    ver_form.addRow("", sync_src_cb)

    sync_ch_cb = QtWidgets.QCheckBox("Also set 'Default Channel' in download_options.json to match Pre-release checkbox")
    sync_ch_cb.setToolTip(
        "Sets 'Default Channel' in download_options.json to 'prerelease' when Pre-release is checked above, "
        "or 'stable' when unchecked."
    )
    sync_ch_cb.setChecked(initial_meta.sync_default_channel)
    ver_form.addRow("", sync_ch_cb)

    ver_state = {"was_pre_tag": looks_like_prerelease(initial_meta.version)}

    def _on_ver_typed(txt: str):
        is_tag_pre = looks_like_prerelease(txt)
        if is_tag_pre:
            pre_cb.setChecked(True)
        elif ver_state["was_pre_tag"]:
            pre_cb.setChecked(False)
        ver_state["was_pre_tag"] = is_tag_pre

    ver_edit.textChanged.connect(_on_ver_typed)
    root_layout.addWidget(ver_box)

    # 2. Windows Details & Taskbar Metadata Box
    meta_box = QtWidgets.QGroupBox("Executable Properties, Taskbar Label && Metadata")
    meta_form = QtWidgets.QFormLayout(meta_box)

    prod_edit = QtWidgets.QLineEdit(initial_meta.product_name)
    desc_edit = QtWidgets.QLineEdit(initial_meta.file_description)
    comp_edit = QtWidgets.QLineEdit(initial_meta.company_name)
    copy_edit = QtWidgets.QLineEdit(initial_meta.copyright_text)
    lang_combo = QtWidgets.QComboBox()
    for lang_name, _, _ in LANGUAGE_CHOICES:
        lang_combo.addItem(lang_name, lang_name)
    idx_lang = lang_combo.findData(initial_meta.language_name)
    if idx_lang >= 0:
        lang_combo.setCurrentIndex(idx_lang)

    meta_form.addRow("Product Name:", prod_edit)
    meta_form.addRow("File Description (Taskbar Name):", desc_edit)
    meta_form.addRow("Author / Publisher (CompanyName):", comp_edit)
    meta_form.addRow("Copyright:", copy_edit)
    meta_form.addRow("Language:", lang_combo)
    root_layout.addWidget(meta_box)

    # 3. Build & Output Options Box
    bld_box = QtWidgets.QGroupBox("Build Options")
    bld_v = QtWidgets.QVBoxLayout(bld_box)
    out_row = QtWidgets.QHBoxLayout()
    out_edit = QtWidgets.QLineEdit(initial_meta.out_dir)
    browse_out = QtWidgets.QPushButton("Browse...")

    def _pick_out():
        chosen = QtWidgets.QFileDialog.getExistingDirectory(win, "Select Output Directory", out_edit.text())
        if chosen:
            out_edit.setText(chosen)

    browse_out.clicked.connect(_pick_out)
    out_row.addWidget(QtWidgets.QLabel("Output Folder:"))
    out_row.addWidget(out_edit, stretch=1)
    out_row.addWidget(browse_out)
    bld_v.addLayout(out_row)

    flags_row = QtWidgets.QHBoxLayout()
    onedir_cb = QtWidgets.QCheckBox("One-Dir bundle (faster startup vs single .exe)")
    onedir_cb.setChecked(initial_meta.onedir)
    clean_cb = QtWidgets.QCheckBox("Clean build cache")
    clean_cb.setChecked(initial_meta.clean)
    console_cb = QtWidgets.QCheckBox("Attach console window")
    console_cb.setChecked(initial_meta.console)
    reqs_cb = QtWidgets.QCheckBox("Re-install requirements")
    reqs_cb.setChecked(initial_meta.install_reqs)
    for w in (onedir_cb, clean_cb, console_cb, reqs_cb):
        flags_row.addWidget(w)
    bld_v.addLayout(flags_row)

    targets_row = QtWidgets.QHBoxLayout()
    targets_row.addWidget(QtWidgets.QLabel("Compile For:"))
    is_win = sys.platform == "win32"
    is_mac = sys.platform == "darwin"
    has_win7_py = bool(find_win7_python()) if is_win else False
    has_win11_py = bool(find_win10_python()) if is_win else False

    if initial_meta.target_kind == "installer":
        can_win_inst = is_win and (has_win7_py or has_win11_py)
        win11_cb = QtWidgets.QCheckBox("Windows 7 / 10 / 11 Universal (FastMCL-Installer.exe)")
        win11_cb.setChecked(bool((initial_meta.target_win11 or initial_meta.target_win7) and can_win_inst))
        win11_cb.setEnabled(can_win_inst)
        win11_cb.setToolTip(
            "Automatically uses Python 3.8 + PyQt5 when available so one single FastMCL-Installer.exe runs on Windows 7, 8, 10, and 11."
            if is_win
            else "Windows executables must be compiled on Windows."
        )
        win7_cb = QtWidgets.QCheckBox()
        win7_cb.setChecked(bool(has_win7_py and win11_cb.isChecked()))
        win7_cb.setVisible(False)
        win11_cb.toggled.connect(lambda checked: win7_cb.setChecked(bool(checked and has_win7_py)))
    else:
        win11_cb = QtWidgets.QCheckBox("Windows 10 / 11 (.exe)")
        win11_cb.setChecked(bool(initial_meta.target_win11 and has_win11_py))
        win11_cb.setEnabled(has_win11_py)
        if not is_win:
            win11_cb.setToolTip("Windows executables must be compiled on Windows.")
        elif not has_win11_py:
            win11_cb.setToolTip("Install Python 3.9+ + PyQt6 to compile Windows 10/11 binaries.")

        win7_cb = QtWidgets.QCheckBox("Windows 7 or above (-Win7.exe)")
        win7_cb.setChecked(bool(initial_meta.target_win7 and has_win7_py))
        win7_cb.setEnabled(has_win7_py)
        if not is_win:
            win7_cb.setToolTip("Windows executables must be compiled on Windows.")
        elif not has_win7_py:
            win7_cb.setToolTip("Install Python 3.8 + PyQt5 (e.g. %LOCALAPPDATA%\\Programs\\Python\\Python38-Win7) to compile Windows 7+ binaries.")

    macos_cb = QtWidgets.QCheckBox("macOS (.app)")
    macos_cb.setChecked(bool(initial_meta.target_macos and is_mac))
    macos_cb.setEnabled(is_mac)
    if not is_mac:
        macos_cb.setToolTip("macOS .app bundles must be compiled on macOS.")

    targets_row.addWidget(win11_cb)
    if initial_meta.target_kind != "installer":
        targets_row.addWidget(win7_cb)
    targets_row.addWidget(macos_cb)
    targets_row.addStretch(1)
    bld_v.addLayout(targets_row)
    root_layout.addWidget(bld_box)

    # 4. Authenticode Code Signing Box
    sign_box = QtWidgets.QGroupBox("Authenticode Digital Code Signing (Optional — Fixes UAC 'Unknown publisher')")
    sign_form = QtWidgets.QFormLayout(sign_box)

    pfx_row = QtWidgets.QHBoxLayout()
    pfx_edit = QtWidgets.QLineEdit(initial_meta.pfx_path)
    pfx_edit.setPlaceholderText("Optional .pfx / .p12 code signing certificate file")
    browse_pfx = QtWidgets.QPushButton("Browse...")

    def _pick_pfx():
        fp, _ = QtWidgets.QFileDialog.getOpenFileName(win, "Select Code Signing Certificate", "", "Certificates (*.pfx *.p12);;All Files (*)")
        if fp:
            pfx_edit.setText(fp)

    browse_pfx.clicked.connect(_pick_pfx)
    pfx_row.addWidget(pfx_edit, stretch=1)
    pfx_row.addWidget(browse_pfx)

    pass_edit = QtWidgets.QLineEdit(initial_meta.pfx_password)
    pass_edit.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
    pass_edit.setPlaceholderText("Certificate password (if any)")

    thumb_edit = QtWidgets.QLineEdit(initial_meta.cert_thumbprint)
    thumb_edit.setPlaceholderText("Or Windows Cert:\\CurrentUser\\My SHA-1 thumbprint")
    ts_edit = QtWidgets.QLineEdit(initial_meta.timestamp_url)

    uac_note = QtWidgets.QLabel(
        "Note: Windows Explorer Properties & Taskbar labels use Version Info above, while Windows 'Run as administrator' "
        "UAC shows 'Verified publisher' only when signed with a Windows-trusted Authenticode Code Signing certificate."
    )
    uac_note.setWordWrap(True)
    uac_note.setStyleSheet("color: #888; font-size: 11px;")

    sign_form.addRow(".pfx / .p12 File:", pfx_row)
    sign_form.addRow("Certificate Password:", pass_edit)
    sign_form.addRow("Store Thumbprint:", thumb_edit)
    sign_form.addRow("Timestamp URL:", ts_edit)
    sign_form.addRow(uac_note)
    root_layout.addWidget(sign_box)

    # 5. Build Log & Progress
    log_view = QtWidgets.QTextEdit()
    log_view.setReadOnly(True)
    log_view.setMinimumHeight(140)
    log_view.setStyleSheet("font-family: Consolas, monospace; font-size: 11px;")
    root_layout.addWidget(log_view, stretch=1)

    pbar = QtWidgets.QProgressBar()
    pbar.setRange(0, 100)
    pbar.setValue(0)
    root_layout.addWidget(pbar)

    btn_row = QtWidgets.QHBoxLayout()
    sync_only_btn = QtWidgets.QPushButton("Update Source Version Only")
    save_props_btn = QtWidgets.QPushButton("Save Properties")
    reset_props_btn = QtWidgets.QPushButton("Reset Defaults")
    open_dist_btn = QtWidgets.QPushButton("Open Output Folder")
    compile_btn = QtWidgets.QPushButton(f"Compile {title_kind}")
    compile_btn.setDefault(True)
    compile_btn.setStyleSheet("font-weight: bold; padding: 6px 14px;")
    btn_row.addWidget(sync_only_btn)
    btn_row.addWidget(save_props_btn)
    btn_row.addWidget(reset_props_btn)
    btn_row.addWidget(open_dist_btn)
    btn_row.addStretch(1)
    btn_row.addWidget(compile_btn)
    root_layout.addLayout(btn_row)

    def _collect_meta() -> BuildMetadata:
        return BuildMetadata(
            target_kind=initial_meta.target_kind,
            version=ver_edit.text().strip() or initial_meta.version,
            is_prerelease=pre_cb.isChecked(),
            product_name=prod_edit.text().strip() or initial_meta.product_name,
            file_description=desc_edit.text().strip() or prod_edit.text().strip() or initial_meta.file_description,
            company_name=comp_edit.text().strip(),
            copyright_text=copy_edit.text().strip(),
            language_name=str(lang_combo.currentData() or "English (United States)"),
            update_source_version=sync_src_cb.isChecked(),
            sync_default_channel=sync_ch_cb.isChecked(),
            out_dir=out_edit.text().strip() or str(ROOT_DIR / "dist"),
            onedir=onedir_cb.isChecked(),
            clean=clean_cb.isChecked(),
            console=console_cb.isChecked(),
            install_reqs=reqs_cb.isChecked(),
            pfx_path=pfx_edit.text().strip(),
            pfx_password=pass_edit.text(),
            cert_thumbprint=thumb_edit.text().strip(),
            timestamp_url=ts_edit.text().strip() or "http://timestamp.digicert.com",
            codesign_identity=initial_meta.codesign_identity,
            target_win7=win7_cb.isChecked(),
            target_win11=win11_cb.isChecked(),
            target_macos=macos_cb.isChecked(),
        )

    def _apply_meta_to_form(m: BuildMetadata):
        ver_state["was_pre_tag"] = looks_like_prerelease(m.version)
        ver_edit.setText(m.version)
        pre_cb.setChecked(m.is_prerelease)
        sync_src_cb.setChecked(m.update_source_version)
        sync_ch_cb.setChecked(m.sync_default_channel)
        prod_edit.setText(m.product_name)
        desc_edit.setText(m.file_description)
        comp_edit.setText(m.company_name)
        copy_edit.setText(m.copyright_text)
        idx_l = lang_combo.findData(m.language_name)
        if idx_l >= 0:
            lang_combo.setCurrentIndex(idx_l)
        out_edit.setText(m.out_dir)
        onedir_cb.setChecked(m.onedir)
        clean_cb.setChecked(m.clean)
        console_cb.setChecked(m.console)
        reqs_cb.setChecked(m.install_reqs)
        win11_cb.setChecked(bool(m.target_win11 and has_win11_py))
        win7_cb.setChecked(bool(m.target_win7 and has_win7_py))
        macos_cb.setChecked(bool(m.target_macos and is_mac))
        pfx_edit.setText(m.pfx_path)
        thumb_edit.setText(m.cert_thumbprint)
        ts_edit.setText(m.timestamp_url)

    def _append_log(msg: str):
        log_view.append(msg)

    def _on_save_only():
        meta = _collect_meta()
        cfg_file = save_compiler_settings(meta)
        _append_log(f"[*] Saved {title_kind} executable properties & settings to {cfg_file.name}.")

    def _on_reset_defaults():
        fresh = default_metadata_for(initial_meta.target_kind, include_saved=False)
        _apply_meta_to_form(fresh)
        save_compiler_settings(fresh)
        _append_log(f"[*] Reset {title_kind} executable properties & settings to defaults.")

    def _on_sync_only():
        meta = _collect_meta()
        save_compiler_settings(meta)
        ch_val = ("prerelease" if meta.is_prerelease else "stable") if meta.sync_default_channel else None
        try:
            changed = sync_version_in_sources(
                meta.version,
                default_channel=ch_val,
                is_prerelease=meta.is_prerelease,
                log_cb=_append_log,
            )
            QtWidgets.QMessageBox.information(
                win,
                "Version Updated",
                f"Synced version '{meta.version}' (Pre-release={meta.is_prerelease}) in:\n"
                + ("\n".join(changed) or "(already up to date)"),
            )
        except Exception as e:
            QtWidgets.QMessageBox.critical(win, "Update Error", str(e))

    def _on_open_out():
        target = Path(out_edit.text().strip() or str(ROOT_DIR / "dist"))
        target.mkdir(parents=True, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(target)))

    class _BuildWorker(QtCore.QThread):
        log_sig = QtCore.pyqtSignal(str)
        done_sig = QtCore.pyqtSignal(bool, str)

        def __init__(self, meta: BuildMetadata):
            super().__init__()
            self.meta = meta

        def run(self):
            try:
                artifacts = build_selected_targets(self.meta, build_fn, log_cb=self.log_sig.emit)
                self.done_sig.emit(True, "\n".join(str(a) for a in artifacts))
            except Exception as e:
                self.done_sig.emit(False, str(e))

    def _on_compile():
        meta = _collect_meta()
        if sys.platform == "win32" and not (meta.target_win11 or meta.target_win7):
            QtWidgets.QMessageBox.warning(
                win,
                "No Target Selected",
                "Please select at least one target platform (Windows 10 / 11 or Windows 7 or above).",
            )
            return
        if sys.platform == "darwin" and not meta.target_macos:
            QtWidgets.QMessageBox.warning(win, "No Target Selected", "Please select macOS (.app) to compile.")
            return
        save_compiler_settings(meta)
        log_view.clear()
        _append_log("[*] Saved executable properties & build settings for future compiles.")
        compile_btn.setEnabled(False)
        sync_only_btn.setEnabled(False)
        save_props_btn.setEnabled(False)
        reset_props_btn.setEnabled(False)
        pbar.setRange(0, 0)

        worker = _BuildWorker(meta)
        win._build_worker = worker
        worker.log_sig.connect(_append_log)

        def _on_done(ok: bool, info: str):
            pbar.setRange(0, 100)
            pbar.setValue(100 if ok else 0)
            compile_btn.setEnabled(True)
            sync_only_btn.setEnabled(True)
            save_props_btn.setEnabled(True)
            reset_props_btn.setEnabled(True)
            if ok:
                QtWidgets.QMessageBox.information(win, "Build Complete", f"Successfully compiled:\n{info}")
            else:
                QtWidgets.QMessageBox.critical(win, "Build Failed", f"Compilation failed:\n{info}")

        worker.done_sig.connect(_on_done)
        worker.start()

    orig_close_event = win.closeEvent

    def _on_close(event):
        try:
            save_compiler_settings(_collect_meta())
        except Exception:
            pass
        return orig_close_event(event)

    win.closeEvent = _on_close
    sync_only_btn.clicked.connect(_on_sync_only)
    save_props_btn.clicked.connect(_on_save_only)
    reset_props_btn.clicked.connect(_on_reset_defaults)
    open_dist_btn.clicked.connect(_on_open_out)
    compile_btn.clicked.connect(_on_compile)

    win.show()
    app.exec()


def _run_tk_compiler_gui(initial_meta: BuildMetadata, build_fn):
    import threading
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    root = tk.Tk()
    title_kind = "Launcher" if initial_meta.target_kind == "launcher" else "Installer"
    root.title(f"FastMCL {title_kind} Compiler")
    icon_dir = ROOT_DIR / "images" / "icon"
    tk_cands = (
        [
            icon_dir / "FastMCL-installer-icon.png",
            icon_dir / "FastMCL-installer-icon.ico",
            icon_dir / "FastMCL-icon.png",
            icon_dir / "FastMCL-icon.ico",
        ]
        if initial_meta.target_kind == "installer"
        else [
            icon_dir / "FastMCL-icon.png",
            icon_dir / "FastMCL-icon.ico",
        ]
    )
    for cand in tk_cands:
        if not cand.exists():
            continue
        try:
            if cand.suffix.lower() == ".png":
                ph = tk.PhotoImage(file=str(cand))
                root.iconphoto(True, ph)
                root._tk_icon_ref = ph
                break
            else:
                root.iconbitmap(str(cand))
                break
        except Exception:
            pass
    root.geometry("680x640")

    frm = tk.Frame(root, padx=12, pady=10)
    frm.pack(fill=tk.BOTH, expand=True)

    ver_var = tk.StringVar(value=initial_meta.version)
    pre_var = tk.BooleanVar(value=initial_meta.is_prerelease)
    sync_src_var = tk.BooleanVar(value=initial_meta.update_source_version)
    sync_ch_var = tk.BooleanVar(value=initial_meta.sync_default_channel)
    prod_var = tk.StringVar(value=initial_meta.product_name)
    desc_var = tk.StringVar(value=initial_meta.file_description)
    comp_var = tk.StringVar(value=initial_meta.company_name)
    copy_var = tk.StringVar(value=initial_meta.copyright_text)
    lang_var = tk.StringVar(value=initial_meta.language_name)
    out_var = tk.StringVar(value=initial_meta.out_dir)
    pfx_var = tk.StringVar(value=initial_meta.pfx_path)
    pass_var = tk.StringVar(value=initial_meta.pfx_password)

    rows = [
        ("Release Version:", tk.Entry(frm, textvariable=ver_var)),
        ("Product Name:", tk.Entry(frm, textvariable=prod_var)),
        ("File Description (Taskbar):", tk.Entry(frm, textvariable=desc_var)),
        ("Author / Publisher:", tk.Entry(frm, textvariable=comp_var)),
        ("Copyright:", tk.Entry(frm, textvariable=copy_var)),
        ("Language:", ttk.Combobox(frm, textvariable=lang_var, values=[n for n, _, _ in LANGUAGE_CHOICES], state="readonly")),
        ("Output Folder:", tk.Entry(frm, textvariable=out_var)),
        ("Signing .pfx (Optional):", tk.Entry(frm, textvariable=pfx_var)),
        (".pfx Password:", tk.Entry(frm, textvariable=pass_var, show="*")),
    ]
    for r_idx, (lbl, widget) in enumerate(rows):
        tk.Label(frm, text=lbl, anchor="w").grid(row=r_idx, column=0, sticky="w", pady=2, padx=(0, 8))
        widget.grid(row=r_idx, column=1, sticky="ew", pady=2)
    frm.columnconfigure(1, weight=1)

    is_win = sys.platform == "win32"
    is_mac = sys.platform == "darwin"
    has_win7_tk = bool(is_win and find_win7_python())
    has_win11_tk = bool(is_win and find_win10_python())
    win11_var = tk.BooleanVar(value=bool(initial_meta.target_win11 and (has_win11_tk or (initial_meta.target_kind == "installer" and has_win7_tk))))
    win7_var = tk.BooleanVar(value=bool(initial_meta.target_win7 and has_win7_tk))
    macos_var = tk.BooleanVar(value=bool(initial_meta.target_macos and is_mac))
    chk_frm = tk.Frame(frm)
    chk_frm.grid(row=len(rows), column=0, columnspan=2, sticky="ew", pady=4)
    tk.Checkbutton(chk_frm, text="Pre-release", variable=pre_var).pack(side=tk.LEFT)
    tk.Checkbutton(chk_frm, text="Update source version", variable=sync_src_var).pack(side=tk.LEFT, padx=8)
    tk.Checkbutton(chk_frm, text="Sync JSON Default Channel", variable=sync_ch_var).pack(side=tk.LEFT)

    tgt_frm = tk.Frame(frm)
    tgt_frm.grid(row=len(rows) + 1, column=0, columnspan=2, sticky="ew", pady=2)
    tk.Label(tgt_frm, text="Compile For:").pack(side=tk.LEFT)
    if initial_meta.target_kind == "installer":
        tk.Checkbutton(
            tgt_frm,
            text="Windows 7/10/11 Universal (.exe)",
            variable=win11_var,
            state=("normal" if (has_win11_tk or has_win7_tk) else "disabled"),
        ).pack(side=tk.LEFT, padx=6)
    else:
        tk.Checkbutton(
            tgt_frm,
            text="Windows 10/11",
            variable=win11_var,
            state=("normal" if has_win11_tk else "disabled"),
        ).pack(side=tk.LEFT, padx=6)
        tk.Checkbutton(
            tgt_frm,
            text="Windows 7+",
            variable=win7_var,
            state=("normal" if has_win7_tk else "disabled"),
        ).pack(side=tk.LEFT, padx=6)
    tk.Checkbutton(
        tgt_frm,
        text="macOS (.app)",
        variable=macos_var,
        state=("normal" if is_mac else "disabled"),
    ).pack(side=tk.LEFT, padx=6)

    log_box = scrolledtext.ScrolledText(frm, height=12)
    log_box.grid(row=len(rows) + 2, column=0, columnspan=2, sticky="nsew", pady=6)
    frm.rowconfigure(len(rows) + 2, weight=1)

    def _append(msg: str):
        root.after(0, lambda m=msg: (log_box.insert(tk.END, m + "\n"), log_box.see(tk.END)))

    btn_compile = tk.Button(frm, text=f"Compile {title_kind}")

    def _collect_tk_meta() -> BuildMetadata:
        return BuildMetadata(
            target_kind=initial_meta.target_kind,
            version=ver_var.get().strip() or initial_meta.version,
            is_prerelease=pre_var.get(),
            product_name=prod_var.get().strip() or initial_meta.product_name,
            file_description=desc_var.get().strip() or prod_var.get().strip() or initial_meta.file_description,
            company_name=comp_var.get().strip(),
            copyright_text=copy_var.get().strip(),
            language_name=lang_var.get(),
            update_source_version=sync_src_var.get(),
            sync_default_channel=sync_ch_var.get(),
            out_dir=out_var.get().strip() or initial_meta.out_dir,
            onedir=initial_meta.onedir,
            clean=initial_meta.clean,
            console=initial_meta.console,
            install_reqs=initial_meta.install_reqs,
            pfx_path=pfx_var.get().strip(),
            pfx_password=pass_var.get(),
            cert_thumbprint=initial_meta.cert_thumbprint,
            timestamp_url=initial_meta.timestamp_url,
            codesign_identity=initial_meta.codesign_identity,
            target_win7=win7_var.get(),
            target_win11=win11_var.get(),
            target_macos=macos_var.get(),
        )

    def _start():
        btn_compile.config(state="disabled")
        log_box.delete("1.0", tk.END)
        meta = _collect_tk_meta()
        save_compiler_settings(meta)

        def _worker():
            try:
                arts = build_selected_targets(meta, build_fn, log_cb=_append)
                joined = "\n".join(str(a) for a in arts)
                root.after(0, lambda: (btn_compile.config(state="normal"), messagebox.showinfo("Done", f"Compiled:\n{joined}")))
            except Exception as e:
                err = str(e)
                root.after(0, lambda m=err: (btn_compile.config(state="normal"), messagebox.showerror("Error", m)))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_tk_close():
        try:
            save_compiler_settings(_collect_tk_meta())
        except Exception:
            pass
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", _on_tk_close)
    btn_compile.config(command=_start)
    btn_compile.grid(row=len(rows) + 3, column=0, columnspan=2, pady=6)
    root.mainloop()
