"""
Compile launcher.py together with backend modules, images, Windows/macOS version
properties, and Python requirements into FastMCL (GUI by default when run with
no arguments, or CLI with --no-gui / flags).
"""
from __future__ import annotations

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
    resolve_build_python,
    run_compiler_entrypoint,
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

    target_win7 = bool(getattr(meta, "target_win7", False) and sys.platform == "win32")
    build_py = resolve_build_python(meta)
    ensure_build_dependencies(force_install=meta.install_reqs, log_cb=log_cb, python_exe=build_py)

    if meta.update_source_version or meta.sync_default_channel:
        ch_val = ("prerelease" if meta.is_prerelease else "stable") if meta.sync_default_channel else None
        sync_version_in_sources(
            meta.version if meta.update_source_version else None,
            default_channel=ch_val,
            is_prerelease=meta.is_prerelease if meta.update_source_version else None,
            log_cb=log_cb,
        )

    exe_name = "FastMCL-Win7" if target_win7 else "FastMCL"
    spec_dir, pyi_work_dir = prepare_pyinstaller_work_dir(
        "launcher-win7" if target_win7 else "launcher",
        clean=meta.clean,
    )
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

    if target_win7:
        qt_hidden = [
            "PyQt5",
            "PyQt5.QtCore",
            "PyQt5.QtGui",
            "PyQt5.QtWidgets",
            "PyQt5.QtSvg",
            "PyQt5.QtNetwork",
            "PyQt5.QtWebChannel",
            "PyQt5.QtWebEngineCore",
            "PyQt5.QtWebEngineWidgets",
            "PyQt5.QtPrintSupport",
            "PyQt5.sip",
        ]
    else:
        qt_hidden = [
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
        ]

    hidden_imports = [
        "backend",
        "backend.ui",
        *qt_hidden,
        "requests",
        "urllib3",
        "charset_normalizer",
        "idna",
        "certifi",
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
    spec_args = [
        "--name",
        exe_name,
        "--onedir" if use_onedir else "--onefile",
        "--console" if meta.console else "--windowed",
        "--specpath",
        str(spec_dir),
        "--paths",
        str(ROOT_DIR),
        "--paths",
        str(backend_dir),
    ]

    icon_path = prepare_icon(spec_dir, target_kind="launcher")
    if icon_path:
        spec_args.extend(["--icon", icon_path])

    if sys.platform == "win32":
        ver_file = generate_windows_version_file(meta, spec_dir, f"{exe_name}.exe")
        spec_args.extend(["--version-file", str(ver_file)])
    elif sys.platform == "darwin":
        spec_args.extend(["--osx-bundle-identifier", "com.cloudyhair6.fastmcl"])

    sep = os.pathsep
    data_entries = [
        (ROOT_DIR / "images", "images"),
        (ROOT_DIR / "download_options.json", "."),
        (backend_dir / "requirements.txt", "backend"),
    ]
    for src, dest in data_entries:
        if src.exists():
            spec_args.extend(["--add-data", f"{src}{sep}{dest}"])

    for pkg in ("certifi", "minecraft_launcher_lib"):
        spec_args.extend(["--collect-data", pkg])
    for pkg in ("msal", "charset_normalizer"):
        spec_args.extend(["--collect-all", pkg])
    if sys.platform == "win32" and not target_win7:
        spec_args.extend(["--collect-all", "pymsalruntime"])

    for hi in hidden_imports:
        spec_args.extend(["--hidden-import", hi])

    qt_prefix = "PyQt5" if target_win7 else "PyQt6"
    qt_other = "PyQt6" if target_win7 else "PyQt5"
    exclusions = [
        "compiler_common",
        "backend.compiler_common",
        qt_other,
        *(["pymsalruntime"] if target_win7 else []),
        "PySide6",
        "PySide2",
        "tkinter",
        "PyInstaller",
        "PyAudio",
        "capstone",
        "numpy",
        "scipy",
        "PIL",
        "Pillow",
        "nbt",
        "nbtlib",
        "pydoc",
        "pydoc_data",
        "unittest",
        "doctest",
        "_pyrepl",
        "test",
        "setuptools",
        "pkg_resources",
        "_distutils_hack",
        f"{qt_prefix}.QtPdf",
        f"{qt_prefix}.QtPdfWidgets",
        f"{qt_prefix}.QtMultimedia",
        f"{qt_prefix}.QtMultimediaWidgets",
        f"{qt_prefix}.QtQuick3D",
        f"{qt_prefix}.QtShaderTools",
        f"{qt_prefix}.QtSpatialAudio",
        f"{qt_prefix}.QtRemoteObjects",
        f"{qt_prefix}.QtBluetooth",
        f"{qt_prefix}.QtNfc",
        f"{qt_prefix}.QtSensors",
        f"{qt_prefix}.QtSerialPort",
        f"{qt_prefix}.QtSql",
        f"{qt_prefix}.QtTest",
        f"{qt_prefix}.QtDesigner",
        f"{qt_prefix}.QtHelp",
        f"{qt_prefix}.QtCharts",
        f"{qt_prefix}.QtDataVisualization",
        f"{qt_prefix}.Qt3DCore",
        f"{qt_prefix}.Qt3DRender",
        f"{qt_prefix}.Qt3DInput",
        f"{qt_prefix}.Qt3DLogic",
        f"{qt_prefix}.Qt3DExtras",
        f"{qt_prefix}.Qt3DAnimation",
        f"{qt_prefix}.QtStateMachine",
        f"{qt_prefix}.QtTextToSpeech",
        f"{qt_prefix}.QtWebSockets",
        f"{qt_prefix}.QtXml",
    ]
    for excl in exclusions:
        spec_args.extend(["--exclude-module", excl])

    spec_args.append(str(ROOT_DIR / "launcher.py"))

    log(f"[*] Building {exe_name} ({meta.version}, {'Pre-release' if meta.is_prerelease else 'Stable'})...")
    build_with_pruned_spec(
        "launcher",
        spec_args,
        out_dir=out_dir,
        pyi_work_dir=pyi_work_dir,
        spec_dir=spec_dir,
        exe_name=exe_name,
        clean=meta.clean,
        log_cb=log_cb,
        python_exe=build_py,
    )

    if sys.platform == "darwin":
        artifact = out_dir / f"{exe_name}.app"
        if artifact.exists():
            patch_macos_info_plist(artifact, meta)
            sign_artifact_if_requested(artifact, meta, log_cb=log_cb)
            zip_out = out_dir / f"{exe_name}.app.zip"
            create_macos_zip(artifact, zip_out)
            log(f"[OK] Built macOS bundle: {artifact} (and zip: {zip_out})")
        return artifact

    if sys.platform == "win32":
        artifact = (out_dir / exe_name / f"{exe_name}.exe") if use_onedir else (out_dir / f"{exe_name}.exe")
    else:
        artifact = (out_dir / exe_name / exe_name) if use_onedir else (out_dir / exe_name)

    sign_artifact_if_requested(artifact, meta, log_cb=log_cb)
    size_mb = artifact.stat().st_size / (1024 * 1024) if artifact.is_file() else 0.0
    log(f"[OK] Built {exe_name} executable: {artifact} ({size_mb:.1f} MB)")
    return artifact


if __name__ == "__main__":
    run_compiler_entrypoint(
        "launcher",
        "Compile launcher.py with backend modules, images, requirements, and Windows/macOS metadata.",
        build_launcher,
    )
