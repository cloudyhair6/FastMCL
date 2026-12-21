"""
Compile launcher.py together with backend modules, images, Windows/macOS version
properties, and Python requirements into FastMCL (GUI by default when run with
no arguments, or CLI with --no-gui / flags).
"""
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.compiler_common import (  # noqa: E402
    BuildMetadata,
    create_macos_zip,
    default_metadata_for,
    ensure_build_dependencies,
    generate_windows_version_file,
    patch_macos_info_plist,
    prepare_icon,
    prepare_pyinstaller_work_dir,
    run_compiler_entrypoint,
    run_subprocess_streaming,
    sign_artifact_if_requested,
    sync_version_in_sources,
)


def build_launcher(meta: BuildMetadata | None = None, log_cb=None) -> Path:
    meta = meta or default_metadata_for("launcher")

    def log(msg: str):
        if log_cb:
            log_cb(msg)
        else:
            print(msg, flush=True)

    ensure_build_dependencies(force_install=meta.install_reqs, log_cb=log_cb)

    if meta.update_source_version or meta.sync_default_channel:
        ch_val = ("prerelease" if meta.is_prerelease else "stable") if meta.sync_default_channel else None
        sync_version_in_sources(
            meta.version if meta.update_source_version else None,
            default_channel=ch_val,
            is_prerelease=meta.is_prerelease if meta.update_source_version else None,
            log_cb=log_cb,
        )

    spec_dir, pyi_work_dir = prepare_pyinstaller_work_dir("launcher", clean=meta.clean)
    out_dir = Path(meta.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    backend_dir = ROOT_DIR / "backend"
    backend_modules = sorted(
        p.stem for p in backend_dir.glob("*.py")
        if p.stem != "__init__" and not p.stem.startswith("_") and p.stem != "compiler_common"
    )

    ui_dir = backend_dir / "ui"
    ui_modules = sorted(
        p.stem for p in ui_dir.glob("*.py")
        if p.is_file() and p.name != "__init__.py"
    ) if ui_dir.is_dir() else []

    hidden_imports = [
        "backend",
        "backend.ui",
        "PyQt6",
        "PyQt6.QtCore",
        "PyQt6.QtGui",
        "PyQt6.QtWidgets",
        "PyQt6.QtSvg",
        "PyQt6.QtSvgWidgets",
        "PyQt6.QtOpenGLWidgets",
        "PyQt6.QtNetwork",
        "PyQt6.QtWebChannel",
        "PyQt6.QtWebEngineCore",
        "PyQt6.QtWebEngineWidgets",
        "PyQt6.sip",
        "requests",
        "urllib3",
        "charset_normalizer",
        "idna",
        "certifi",
        "nbt",
        "nbtlib",
        "minecraft_launcher_lib",
        "msal",
        "packaging",
        "packaging.version",
        "packaging.markers",
        "packaging.requirements",
        "packaging.specifiers",
    ]
    for mod in backend_modules:
        hidden_imports.append(mod)
        hidden_imports.append(f"backend.{mod}")
    for mod in ui_modules:
        hidden_imports.append(f"backend.ui.{mod}")

    use_onedir = meta.onedir or (sys.platform == "darwin")
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--name",
        "FastMCL",
        "--onedir" if use_onedir else "--onefile",
        "--console" if meta.console else "--windowed",
        "--distpath",
        str(out_dir),
        "--workpath",
        str(pyi_work_dir),
        "--specpath",
        str(spec_dir),
        "--paths",
        str(ROOT_DIR),
        "--paths",
        str(backend_dir),
    ]
    if meta.clean:
        cmd.append("--clean")

    icon_path = prepare_icon(spec_dir, target_kind="launcher")
    if icon_path:
        cmd.extend(["--icon", icon_path])

    if sys.platform == "win32":
        ver_file = generate_windows_version_file(meta, spec_dir, "FastMCL.exe")
        cmd.extend(["--version-file", str(ver_file)])
    elif sys.platform == "darwin":
        cmd.extend(["--osx-bundle-identifier", "com.cloudyhair6.fastmcl"])

    sep = os.pathsep
    data_entries = [
        (ROOT_DIR / "images", "images"),
        (ROOT_DIR / "download_options.json", "."),
        (backend_dir / "requirements.txt", "backend"),
    ]
    for src, dest in data_entries:
        if src.exists():
            cmd.extend(["--add-data", f"{src}{sep}{dest}"])

    for pkg in ("certifi", "minecraft_launcher_lib"):
        cmd.extend(["--collect-data", pkg])
    for pkg in ("msal", "nbt", "nbtlib", "charset_normalizer"):
        cmd.extend(["--collect-all", pkg])
    if sys.platform == "win32":
        cmd.extend(["--collect-all", "pymsalruntime"])

    for hi in hidden_imports:
        cmd.extend(["--hidden-import", hi])

    for excl in (
        "compiler_common",
        "backend.compiler_common",
        "PyQt5",
        "PySide6",
        "PySide2",
        "tkinter",
        "PyInstaller",
        "PyAudio",
        "capstone",
    ):
        cmd.extend(["--exclude-module", excl])

    cmd.append(str(ROOT_DIR / "launcher.py"))

    log(f"[*] Building FastMCL ({meta.version}, {'Pre-release' if meta.is_prerelease else 'Stable'})...")
    run_subprocess_streaming(cmd, ROOT_DIR, log_cb=log_cb)

    if sys.platform == "darwin":
        artifact = out_dir / "FastMCL.app"
        if artifact.exists():
            patch_macos_info_plist(artifact, meta)
            sign_artifact_if_requested(artifact, meta, log_cb=log_cb)
            zip_out = out_dir / "FastMCL.app.zip"
            create_macos_zip(artifact, zip_out)
            log(f"[OK] Built macOS bundle: {artifact} (and zip: {zip_out})")
        return artifact

    if sys.platform == "win32":
        artifact = (out_dir / "FastMCL" / "FastMCL.exe") if use_onedir else (out_dir / "FastMCL.exe")
    else:
        artifact = (out_dir / "FastMCL" / "FastMCL") if use_onedir else (out_dir / "FastMCL")

    sign_artifact_if_requested(artifact, meta, log_cb=log_cb)
    size_mb = artifact.stat().st_size / (1024 * 1024) if artifact.is_file() else 0.0
    log(f"[OK] Built FastMCL executable: {artifact} ({size_mb:.1f} MB)")
    return artifact


if __name__ == "__main__":
    run_compiler_entrypoint(
        "launcher",
        "Compile launcher.py with backend modules, images, requirements, and Windows/macOS metadata.",
        build_launcher,
    )
