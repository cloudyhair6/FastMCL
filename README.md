# FastMCL (Fast Minecraft Launcher)

A fast, lightweight, and modern Minecraft launcher built with Python and PyQt6, supporting both **Windows** and **macOS** (macOS 11.0 Big Sur and newer, covering Apple Silicon M1–M4 and Intel).

---

## Prerequisites

If your planning on running the launcher from the python file or from macOS, make sure you have the following installed on your system:

- **Python 3.10 or newer** (Python 3.11 or 3.12 64-bit recommended).
  - **Windows**: Install Python 3 via the [Microsoft store](https://apps.microsoft.com/detail/9ncvdn91xzqp?hl=en-GB&gl=GB) or the official [Python.org windows installer](https://www.python.org/ftp/python/3.12.7/python-3.12.7-amd64.exe). Make sure to check **"Add Python to PATH"** during installation.
  - **macOS**: Install Python 3 via the official [Python.org macOS installer](https://www.python.org/ftp/python/3.12.7/python-3.12.7-macos11.pkg) or via Homebrew (`brew install python`).
- **Operating System**:
  - **Windows**: Windows 10 or Windows 11 (64-bit).
  - **macOS**: macOS 11.0 Big Sur, Monterey 12, Ventura 13, Sonoma 14, Sequoia 15+ (Apple Silicon `arm64` and Intel `x86_64`).

---

## Installation

 - For windows only:
   - Download the latest version from the [Releases](https://github.com/cloudyhair6/FastMCL/releases/latest) page, or download [`FastMCL-Installer.exe`](https://github.com/cloudyhair6/FastMCL/releases/latest/download/FastMCL-Installer.exe) to set up the launcher automatically.
 - For macOS or from the python file:
   - Download the latest version from the [Releases](https://github.com/cloudyhair6/FastMCL/releases/latest) page, or download [`installer.py`](https://github.com/cloudyhair6/FastMCL/releases/latest/download/installer.py) to set up the launcher automatically.

---

## Quick Start (Automatic)

You can automatically check dependencies and launch the application with a single double-click:

### On Windows
Double-click:
```cmd
setup-start.bat
```

### On macOS
Double-click:
```bash
setup-start.command
```

> [!TIP]
> **macOS First-Time Setup**: If macOS displays an execution permission alert when double-clicking for the first time, open Terminal in the launcher folder and run:
> ```bash
> chmod +x setup-start.command
> ```

---

## Manual Setup & Launch

If you prefer to install dependencies and run the launcher from a terminal:

### On Windows (Command Prompt / PowerShell)
```cmd
pip install -r backend\requirements.txt
python launcher.py
```

### On macOS / Linux (Terminal)
```bash
python3 -m pip install -r backend/requirements.txt
python3 launcher.py
```

---

## Key Features

- **Cross-Platform**: Full support for Windows 10/11 and macOS Big Sur 11.0+ (Apple Silicon and Intel).
- **Automated Java Runtime Management**: Automatically detects, downloads, and configures the exact required Eclipse Adoptium Temurin Java runtime (Java 8, 16, 17, 21, or 25) for each Minecraft version.
- **High-Speed Parallel Downloads**: Multi-threaded parallel downloading for assets, libraries, and client jars.
- **Authentication**: Seamless Microsoft Account login (OAuth 2.0 device flow with automatic clipboard copy) and offline player support.
- **Desktop & Start / Applications Shortcuts**: Create one-click launch shortcuts on your Desktop and Start Menu (Windows) or native `.app` application bundles in `~/Applications` (macOS).
- **Source Code Decompiler**: Built-in Minecraft client decompiler powered by CFR with progress tracking.
- **Multi-Instance Profiles**: Manage multiple game directories, version profiles, and custom Java paths independently.

---

## Project Structure

- `launcher.py` — Main graphical launcher interface and window controller (`LauncherGUI`, PyQt6).
- `installer.py` — Standalone graphical installer & updater (`PyQt6`).
- `launcher_config.json`, `updater_config.json`, `compiler_config.json` — Cleanly separated root configuration files (alongside `download_options.json`).
- `setup-start.bat` — One-click launcher script for Windows.
- `setup-start.command` — Double-clickable launcher script for macOS.
- `setup-start.sh` — Terminal launcher script for macOS / Linux.
- `backend/` — Standalone runnable CLI & importable modules:
  - `ui/` — Modular UI components (`theme.py`, `widgets.py`, `banner.py`, `workers.py`, `dialogs.py`, `profiles_tab.py`, `_compat.py`).
  - `config.py` — Root config manager (`launcher_config.json`, migration cleanup, install queue, dynamic Latest targets).
  - `accounts.py` — Account cache, Xbox/Minecraft texture caching, and Windows MSA discovery.
  - `quick_play.py` — Quick Play singleplayer worlds, servers, Realms lookup, and direct launch.
  - `shortcuts.py` — Windows `.lnk` (with AUMID + Start Menu pin) and macOS `.app` / `.command` shortcut builder.
  - `profiles.py` — Profile creation, folder linking (symlinks/junctions/mirror-sync), isolation, and stats.
  - `importers.py` — Auto-detection and profile/world import from Official Launcher, Modrinth App, CurseForge, Prism, MultiMC, ATLauncher, GDLauncher, and Technic.
  - `download_mods.py` — Modrinth v2 search, download + required dependency resolver, JAR inspection, and enable/disable CLI.
  - `download_minecraft.py` — Version manifest parser and client/server JAR downloader.
  - `download_mod_loaders.py` — Fabric, Quilt, Forge, NeoForge, LiteLoader, Legacy Fabric, Ornithe, Babric, Rift, NilLoader, Risugami's ModLoader, and Java Agent indexer & installer.
  - `download_libraries.py` — Parallel library downloader & native binary extractor.
  - `download_assets.py` — Minecraft asset index and parallel sound/texture downloader.
  - `download_java.py` — Automated Java runtime downloader (Adoptium Temurin API, bundle path resolution, Gatekeeper quarantine clearance).
  - `extract_source_code.py` — CFR Java decompiler & Mojang ProGuard mappings integration.
  - `garbage_collect.py` — Reference-counted cache & superseded version cleanup utility.
  - `command_executor.py` — Prepares JVM launch arguments (`-XstartOnFirstThread` for macOS GLFW), classpaths, and runs Minecraft.
  - `ms_accounts.py` — Microsoft and Xbox Live authentication.
  - `launcher_update.py` — Built-in updater and requirements verification.
  - `compiler_common.py` — Shared PyInstaller build metadata, compiler config persistence, and macOS signing helpers.
  - `utils.py` — Core download/manifest helpers and backwards-compatible re-exports.
  - `requirements.txt` — Python package requirements.
- `images/` — Launcher icons, logos, and UI assets.

---

## Bug Reports & Contributing

If you encounter any issues or bugs, please submit an issue on the [Issues Tab](https://github.com/cloudyhair6/FastMCL/issues/new).
