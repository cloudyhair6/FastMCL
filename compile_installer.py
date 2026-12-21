"""
Compile installer.py together with icon assets, download_options.json, certificates,
and Windows/macOS version properties into FastMCL-Installer (GUI by default
when run with no arguments, or CLI with --no-gui / flags).
"""
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.compiler_common import (  # noqa: E402
    BuildMetadata,
    build_with_pruned_spec,
    create_macos_zip,
    default_metadata_for,
    ensure_build_dependencies,
    generate_windows_version_file,
    patch_macos_info_plist,
    prepare_icon,
    prepare_pyinstaller_work_dir,
    run_compiler_entrypoint,
    sign_artifact_if_requested,
    sync_version_in_sources,
)


def build_installer(meta: BuildMetadata | None = None, log_cb=None) -> Path:
    meta = meta or default_metadata_for("installer")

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

    spec_dir, pyi_work_dir = prepare_pyinstaller_work_dir("installer", clean=meta.clean)
    out_dir = Path(meta.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    use_onedir = meta.onedir or (sys.platform == "darwin")
    spec_args = [
        "--name",
        "FastMCL-Installer",
        "--onedir" if use_onedir else "--onefile",
        "--console" if meta.console else "--windowed",
        "--specpath",
        str(spec_dir),
        "--paths",
        str(ROOT_DIR),
    ]

    icon_path = prepare_icon(spec_dir, target_kind="installer")
    if icon_path:
        spec_args.extend(["--icon", icon_path])

    if sys.platform == "win32":
        ver_file = generate_windows_version_file(meta, spec_dir, "FastMCL-Installer.exe")
        spec_args.extend(["--version-file", str(ver_file)])
    elif sys.platform == "darwin":
        spec_args.extend(["--osx-bundle-identifier", "com.cloudyhair6.fastmcl.installer"])

    sep = os.pathsep
    data_entries = [
        (ROOT_DIR / "images" / "icon", "images/icon"),
        (ROOT_DIR / "download_options.json", "."),
    ]
    for src, dest in data_entries:
        if src.exists():
            spec_args.extend(["--add-data", f"{src}{sep}{dest}"])

    spec_args.extend(["--collect-data", "certifi"])

    for hi in (
        "certifi",
        "PyQt6",
        "PyQt6.QtCore",
        "PyQt6.QtGui",
        "PyQt6.QtWidgets",
        "PyQt6.QtSvg",
    ):
        spec_args.extend(["--hidden-import", hi])

    for excl in (
        "compiler_common",
        "backend.compiler_common",
        "PyQt6.QtWebEngineWidgets",
        "PyQt6.QtWebEngineCore",
        "PyQt6.QtWebEngineQuick",
        "PyQt6.QtWebChannel",
        "PyQt6.QtMultimedia",
        "PyQt6.QtQml",
        "PyQt6.QtQuick",
        "PyQt6.QtPdf",
        "PyQt6.QtPdfWidgets",
        "PyQt6.QtNetwork",
        "PyQt6.QtOpenGL",
        "PyQt6.QtOpenGLWidgets",
        "PyQt5",
        "PySide6",
        "PySide2",
        "PyInstaller",
        "tkinter",
        "numpy",
        "scipy",
        "PyAudio",
        "capstone",
        "minecraft_launcher_lib",
        "msal",
        "pymsalruntime",
        "nbt",
        "nbtlib",
        "backend.ui",
        "ui",
        "PIL",
        "Pillow",
        "pydoc",
        "pydoc_data",
        "unittest",
        "doctest",
        "_pyrepl",
        "test",
        "setuptools",
        "pkg_resources",
        "_distutils_hack",
    ):
        spec_args.extend(["--exclude-module", excl])

    spec_args.append(str(ROOT_DIR / "installer.py"))

    log(f"[*] Building FastMCL-Installer ({meta.version}, {'Pre-release' if meta.is_prerelease else 'Stable'})...")
    build_with_pruned_spec(
        "installer",
        spec_args,
        out_dir=out_dir,
        pyi_work_dir=pyi_work_dir,
        spec_dir=spec_dir,
        exe_name="FastMCL-Installer",
        clean=meta.clean,
        log_cb=log_cb,
    )

    if sys.platform == "darwin":
        artifact = out_dir / "FastMCL-Installer.app"
        if artifact.exists():
            patch_macos_info_plist(artifact, meta)
            sign_artifact_if_requested(artifact, meta, log_cb=log_cb)
            zip_out = out_dir / "FastMCL-Installer.app.zip"
            create_macos_zip(artifact, zip_out)
            log(f"[OK] Built macOS installer bundle: {artifact} (and zip: {zip_out})")
        return artifact

    if sys.platform == "win32":
        artifact = (
            (out_dir / "FastMCL-Installer" / "FastMCL-Installer.exe")
            if use_onedir
            else (out_dir / "FastMCL-Installer.exe")
        )
    else:
        artifact = (
            (out_dir / "FastMCL-Installer" / "FastMCL-Installer")
            if use_onedir
            else (out_dir / "FastMCL-Installer")
        )

    sign_artifact_if_requested(artifact, meta, log_cb=log_cb)
    size_mb = artifact.stat().st_size / (1024 * 1024) if artifact.is_file() else 0.0
    log(f"[OK] Built FastMCL-Installer executable: {artifact} ({size_mb:.1f} MB)")
    return artifact


if __name__ == "__main__":
    run_compiler_entrypoint(
        "installer",
        "Compile installer.py with bundled icon assets, certificates, and Windows/macOS metadata.",
        build_installer,
    )
