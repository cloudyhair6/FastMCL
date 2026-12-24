"""QThread install/download/decompile workers and dynamic Latest configuration resolvers."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

from backend.ui._qt import Qt, QtCore, QtGui, QtWidgets
QDialog, QLabel, QProgressBar, QTextEdit, QVBoxLayout = (
    QtWidgets.QDialog, QtWidgets.QLabel, QtWidgets.QProgressBar, QtWidgets.QTextEdit, QtWidgets.QVBoxLayout,
)
QTextCursor = QtGui.QTextCursor

from config import LazyModule

command_executor = LazyModule("command_executor")
download_assets = LazyModule("download_assets")
download_java = LazyModule("download_java")
download_libraries = LazyModule("download_libraries")
download_minecraft = LazyModule("download_minecraft")
download_mod_loaders = LazyModule("download_mod_loaders")
extract_source_code = LazyModule("extract_source_code")

from backend.ui._compat import (
    collect_version_parent_ids,
    enforce_single_version_for_profile,
    format_latest_config_label,
    get_available_versions,
    get_dir,
    get_downloaded_latest_configs,
    get_downloaded_versions,
    get_hidden_dependency_versions,
    load_launcher_config,
    profile_context,
    record_downloaded_dependency_version,
    record_downloaded_explicit_version,
    record_downloaded_latest_config,
)
from backend.ui.widgets import _append_plain_log_line


def run_deletion_with_progress(parent_widget, title: str, worker_fn, log_callback=None) -> bool:
    """
    Run a deletion callable `worker_fn(progress_cb, log_cb)` in a background QThread while displaying
    a responsive modal progress dialog (indeterminate bar while indexing, 0-100% bar while deleting).
    """
    dlg = QDialog(parent_widget)
    dlg.setWindowTitle(title)
    dlg.setFixedSize(460, 120)
    dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
    dlg.setWindowFlags(dlg.windowFlags() & ~Qt.WindowType.WindowCloseButtonHint)
    if parent_widget and parent_widget.styleSheet():
        dlg.setStyleSheet(parent_widget.styleSheet())

    vlayout = QVBoxLayout(dlg)
    vlayout.setContentsMargins(20, 20, 20, 20)
    vlayout.setSpacing(12)

    status_lbl = QLabel("Indexing files to delete...")
    status_lbl.setWordWrap(True)
    vlayout.addWidget(status_lbl)

    pbar = QProgressBar()
    pbar.setRange(0, 0)  # Start in indeterminate indexing mode
    vlayout.addWidget(pbar)

    class _DeleteWorker(QtCore.QThread):
        progress_sig = QtCore.pyqtSignal(float, str)
        log_sig = QtCore.pyqtSignal(str)
        done_sig = QtCore.pyqtSignal(bool)

        def run(self_thread):
            try:
                res = worker_fn(self_thread.progress_sig.emit, self_thread.log_sig.emit)
                self_thread.done_sig.emit(bool(res))
            except Exception as e:
                self_thread.log_sig.emit(f"[Error] {e}")
                self_thread.done_sig.emit(False)

    result_holder = [False]
    worker = _DeleteWorker(dlg)

    def _on_progress(pct: float, msg: str):
        status_lbl.setText(msg)
        if pct < 0:
            if pbar.maximum() != 0:
                pbar.setRange(0, 0)
        else:
            if pbar.maximum() == 0:
                pbar.setRange(0, 100)
            pbar.setValue(int(pct))
            pbar.setFormat(f"{pct:.1f}%")

    def _on_log(msg: str):
        if log_callback:
            log_callback(msg)

    def _on_done(ok: bool):
        result_holder[0] = ok
        dlg.accept()

    worker.progress_sig.connect(_on_progress)
    worker.log_sig.connect(_on_log)
    worker.done_sig.connect(_on_done)
    worker.start()
    dlg.exec()
    worker.wait()
    return result_holder[0]



class _ThreadStdout:
    """Line-buffered stdout/stderr redirector that collapses CR frames cleanly for worker threads."""
    def __init__(self, callback):
        self.callback = callback
        self.buf = ""

    def write(self, text):
        if not text:
            return
        self.buf += text.replace("\r\n", "\n")
        while "\n" in self.buf:
            chunk, self.buf = self.buf.split("\n", 1)
            if "\r" in chunk:
                chunk = chunk.rsplit("\r", 1)[-1]
            chunk = chunk.strip()
            if chunk:
                self.callback(chunk)

    def flush(self):
        rem = self.buf.rsplit("\r", 1)[-1].strip() if self.buf else ""
        if rem:
            self.callback(rem)
        self.buf = ""



class DownloadPipelineWorker(QtCore.QThread):
    progress_sig = QtCore.pyqtSignal(int, int, str, float, str)
    log_sig = QtCore.pyqtSignal(str)
    done_sig = QtCore.pyqtSignal(bool, object, str)

    def __init__(self, version, auth_data, is_offline, is_trial, dev_mode, quick_play, skip_verification, step_offset=0, profile_name=None, parent=None):
        super().__init__(parent)
        self.version = version
        self.auth_data = auth_data or {}
        self.is_offline = is_offline
        self.is_trial = is_trial
        self.dev_mode = dev_mode
        self.quick_play = quick_play
        self.skip_verification = skip_verification
        self.step_offset = max(0, int(step_offset or 0))
        self.profile_name = profile_name
        self._is_cancelled = False

    def cancel(self):
        self._is_cancelled = True

    @staticmethod
    def is_version_files_complete(version: str) -> bool:
        """Verify locally that the client JAR, Java runtime, asset index, and libraries exist on disk."""
        try:
            from utils import get_version_json, is_allowed_by_rules
            v_json = get_version_json(version, resolve_inheritance=True)
            if not isinstance(v_json, dict):
                return False

            # 1. Game JAR (handles inherited parent vanilla JAR & custom modded JAR)
            v_dir = get_dir("versions")
            jar_ver = v_json.get("_jar_version_id") or v_json.get("jar") or version
            jar_ok = any(
                (p.is_file() and p.stat().st_size > 0)
                for p in (
                    v_dir / version / f"{version}.jar",
                    v_dir / f"{jar_ver}-client.jar",
                    v_dir / f"{jar_ver}.jar",
                    v_dir / str(jar_ver) / f"{jar_ver}.jar",
                )
            )
            if not jar_ok:
                return False

            # 2. Java runtime
            jv = v_json.get("javaVersion") or {}
            comp = jv.get("component")
            maj = jv.get("majorVersion")
            if comp and maj:
                j_home = get_dir("java") / str(comp)
                j_exec = download_java.get_java_executable_in_home(j_home)
                if not j_exec.exists() and not download_java.find_existing_java_runtime(str(comp), int(maj)):
                    return False

            # 3. Asset index
            a_idx = v_json.get("assetIndex") or {}
            if a_idx.get("id"):
                idx_file = get_dir("assets") / "indexes" / f"{a_idx['id']}.json"
                if not idx_file.is_file():
                    return False

            # 4. Required libraries (vanilla + modded, including processor-generated local Forge/NeoForge JARs)
            from utils import resolve_library_file
            libs_dir = get_dir("libraries")
            for lib in (v_json.get("libraries") or []):
                if not isinstance(lib, dict) or not is_allowed_by_rules(lib.get("rules", [])):
                    continue
                dl = lib.get("downloads") or {}
                art = dl.get("artifact")
                art_path = (art.get("path") if isinstance(art, dict) else None) or (
                    download_mod_loaders._maven_rel_path(lib["name"])
                    if isinstance(art, dict) and lib.get("name") and not lib.get("natives") and "classifiers" not in dl
                    else None
                )
                if isinstance(art, dict) and art_path:
                    if not (libs_dir / art_path).is_file():
                        resolved_art = resolve_library_file(art_path, libraries_dir=libs_dir)
                        if not resolved_art.is_file() and art.get("url"):
                            return False
                elif lib.get("name") and lib.get("url") and not lib.get("natives") and "classifiers" not in dl:
                    rel_p = download_mod_loaders._maven_rel_path(lib["name"])
                    if rel_p and not resolve_library_file(rel_p, libraries_dir=libs_dir).is_file():
                        return False
                cls_map = dl.get("classifiers")
                nat = lib.get("natives")
                if isinstance(cls_map, dict) and cls_map:
                    import platform as _plat
                    sn = _plat.system().lower()
                    os_k = "osx" if sn == "darwin" else ("windows" if sn == "windows" else "linux")
                    if isinstance(nat, dict) and nat.get(os_k):
                        k = nat[os_k].replace("${arch}", "64" if sys.maxsize > 2**32 else "32")
                        entry = cls_map.get(k) or cls_map.get(f"{k}-arm64")
                        if isinstance(entry, dict) and entry.get("path") and entry.get("url"):
                            if not (libs_dir / entry["path"]).is_file():
                                return False
                elif isinstance(nat, dict) and lib.get("name"):
                    import platform as _plat
                    sn = _plat.system().lower()
                    os_k = "osx" if sn == "darwin" else ("windows" if sn == "windows" else "linux")
                    if nat.get(os_k):
                        k = nat[os_k].replace("${arch}", "64" if sys.maxsize > 2**32 else "32")
                        parts = str(lib["name"]).split("@", 1)[0].split(":")
                        if len(parts) >= 3:
                            rel_n = download_mod_loaders._maven_rel_path(f"{parts[0]}:{parts[1]}:{parts[2]}:{k}")
                            if rel_n and not resolve_library_file(rel_n, libraries_dir=libs_dir).is_file():
                                return False
            return True
        except Exception:
            return False

    @classmethod
    def estimate_step_count(
        cls,
        version: str,
        is_offline: bool,
        dev_mode: bool,
        skip_verification: bool,
        include_auth: bool = False,
        step_offset: int = 0,
    ) -> int:
        is_downloaded = version in get_downloaded_versions()
        can_skip = is_downloaded and (skip_verification or is_offline) and not dev_mode
        if can_skip and not is_offline:
            can_skip = cls.is_version_files_complete(version)
        dl_steps = 0 if can_skip else (6 if dev_mode else 4)
        return max(1, int(step_offset or 0) + (1 if include_auth else 0) + dl_steps + 1)

    def _is_version_files_complete(self) -> bool:
        return self.is_version_files_complete(self.version)

    def run(self):
        try:
            target_pname = self.profile_name or load_launcher_config().get("active_profile", "Default")
            pre_visible_versions = set(get_downloaded_versions(profile_name=target_pname))
            is_downloaded = self.version in get_downloaded_versions()
            can_skip = is_downloaded and (self.skip_verification or self.is_offline) and not self.dev_mode
            if can_skip and not self.is_offline:
                can_skip = self._is_version_files_complete()
            need_downloads = not can_skip

            cmd_prefix = "FastMCL [built-in]" if getattr(sys, "frozen", False) else "python backend/"
            steps = []
            if need_downloads:
                steps.append((
                    "Java",
                    f"{cmd_prefix}download_java.py --version {self.version}",
                    lambda: download_java.ensure_java_for_version(self.version, json_mode=True)
                ))
                steps.append((
                    "Game Client",
                    f"{cmd_prefix}download_minecraft.py --client --version {self.version}",
                    lambda: download_minecraft.download_version(self.version, jar_type="client", json_mode=True, is_dev_mode=self.dev_mode, extract_source=False)
                ))
                if self.dev_mode:
                    steps.append((
                        "JAR Resources",
                        f"{cmd_prefix}extract_source_code.py --version {self.version} --client --step resources",
                        lambda: extract_source_code.extract_version_source(version_id=self.version, jar_type="client", json_output=True, step="resources")
                    ))
                    steps.append((
                        "Decompiling Classes",
                        f"{cmd_prefix}extract_source_code.py --version {self.version} --client --step decompile",
                        lambda: extract_source_code.extract_version_source(version_id=self.version, jar_type="client", json_output=True, step="decompile")
                    ))
                steps.append((
                    "Libraries",
                    f"{cmd_prefix}download_libraries.py --version {self.version}{' --source' if self.dev_mode else ''}",
                    lambda: download_libraries.download_libraries(self.version, json_mode=True, is_dev_mode=self.dev_mode)
                ))
                steps.append((
                    "Assets",
                    f"{cmd_prefix}download_assets.py --version {self.version}{' --source' if self.dev_mode else ''}",
                    lambda: download_assets.download_assets(self.version, json_mode=True, is_dev_mode=self.dev_mode)
                ))

            total_steps = self.step_offset + len(steps) + 1  # +1 for launching game
            current_step_info = ["", self.step_offset + 1]

            def on_redirect_line(line: str):
                line = line.strip()
                if not line:
                    return
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict) and obj.get("type") == "progress":
                        task_pct = float(obj.get("progress", 0))
                        status_str = obj.get("status", "")
                        self.progress_sig.emit(
                            current_step_info[1],
                            total_steps,
                            current_step_info[0],
                            task_pct,
                            status_str
                        )
                        return
                except Exception:
                    pass
                self.log_sig.emit(line)

            orig_stdout = sys.stdout
            orig_stderr = sys.stderr

            try:
                redirector = _ThreadStdout(on_redirect_line)
                sys.stdout = redirector
                sys.stderr = redirector

                for idx, (step_name, step_cmd, step_fn) in enumerate(steps):
                    if self._is_cancelled:
                        self.done_sig.emit(False, None, "Launch sequence cancelled.")
                        return

                    step_num = self.step_offset + idx + 1
                    current_step_info[0] = step_name
                    current_step_info[1] = step_num

                    self.progress_sig.emit(step_num, total_steps, step_name, 0.0, f"[{step_num}/{total_steps}] Verifying {step_name}...")
                    self.log_sig.emit(f"\n> Running step [{step_num}/{total_steps}]: {step_name}")
                    self.log_sig.emit(f"  Command: {step_cmd}")

                    success = step_fn()
                    redirector.flush()

                    if not success:
                        self.done_sig.emit(False, None, f"Step '{step_name}' failed.")
                        return

                    self.progress_sig.emit(step_num, total_steps, step_name, 100.0, f"[{step_num}/{total_steps}] {step_name} ready.")
            finally:
                sys.stdout = orig_stdout
                sys.stderr = orig_stderr

            if self._is_cancelled:
                self.done_sig.emit(False, None, "Launch sequence cancelled.")
                return

            # Mark any newly downloaded base/parent vanilla versions as hidden dependencies of modded versions
            try:
                for parent_id in collect_version_parent_ids(self.version):
                    if parent_id and parent_id != self.version:
                        record_downloaded_dependency_version(
                            target_pname,
                            parent_id,
                            preserve_if_existing=(parent_id in pre_visible_versions),
                        )
            except Exception:
                pass

            # Prepare launch command
            launch_step_num = total_steps
            launch_cmd_str = f"{'FastMCL [built-in] ' if getattr(sys, 'frozen', False) else 'python backend/'}command_executor.py --version {self.version}"
            if self.is_offline:
                launch_cmd_str += " --offline"
            if self.is_trial:
                launch_cmd_str += " --demo"
            if self.quick_play:
                launch_cmd_str += f" --quickPlayType {self.quick_play.get('type')} --quickPlayId {self.quick_play.get('id')}"

            self.progress_sig.emit(launch_step_num, total_steps, "Launching Game...", 0.0, f"[{launch_step_num}/{total_steps}] Preparing launch command...")
            self.log_sig.emit(f"\n> Running step [{launch_step_num}/{total_steps}]: Launching Game...")
            self.log_sig.emit(f"  Command: {launch_cmd_str}")

            executor = command_executor.CommandExecutor(self.version)
            executor.offline = self.is_offline
            executor.demo = self.is_trial
            if self.quick_play:
                executor.quickPlayType = self.quick_play.get('type')
                executor.quickPlayId = self.quick_play.get('id')

            executor.variables['auth_player_name'] = self.auth_data.get('mc_username', 'OfflinePlayer')
            executor.variables['auth_uuid'] = self.auth_data.get('mc_uuid', '00000000-0000-0000-0000-000000000000')
            executor.variables['auth_access_token'] = self.auth_data.get('mc_access_token', 'offline')
            executor.variables['auth_xuid'] = self.auth_data.get('xbox_xuid', 'offline')
            executor.variables['clientid'] = self.auth_data.get('launch_client_id', 'FastMCL')

            prepared = executor.prepare_launch_command()
            if not prepared:
                self.done_sig.emit(False, None, "Failed to prepare launch command.")
                return

            filled_command, cwd = prepared
            self.done_sig.emit(True, (filled_command, cwd), "")

        except Exception as e:
            self.done_sig.emit(False, None, str(e))



class _ModLoaderMCWorker(QtCore.QThread):
    loaded = QtCore.pyqtSignal(int, str, list, str)

    def __init__(self, req_id: int, loader_id: str, include_snapshots: bool, refresh: bool, parent=None):
        super().__init__(parent)
        self.req_id = req_id
        self.loader_id = loader_id
        self.include_snapshots = include_snapshots
        self.refresh = refresh

    def run(self):
        try:
            items = download_mod_loaders.get_minecraft_versions_for_loader(
                self.loader_id,
                include_snapshots=self.include_snapshots,
                refresh=self.refresh,
            )
            self.loaded.emit(self.req_id, self.loader_id, items or [], "")
        except Exception as e:
            self.loaded.emit(self.req_id, self.loader_id, [], str(e))



class _ModLoaderBuildsWorker(QtCore.QThread):
    loaded = QtCore.pyqtSignal(int, str, str, list, str)

    def __init__(self, req_id: int, loader_id: str, mc_version: str, refresh: bool, parent=None):
        super().__init__(parent)
        self.req_id = req_id
        self.loader_id = loader_id
        self.mc_version = mc_version
        self.refresh = refresh

    def run(self):
        try:
            items = download_mod_loaders.get_loader_versions(
                self.loader_id,
                self.mc_version,
                refresh=self.refresh,
            )
            self.loaded.emit(self.req_id, self.loader_id, self.mc_version, items or [], "")
        except Exception as e:
            self.loaded.emit(self.req_id, self.loader_id, self.mc_version, [], str(e))



LOADER_DISPLAY_NAMES: Dict[str, str] = {
    "none": "Vanilla",
    "fabric": "Fabric",
    "forge": "Forge",
    "neoforge": "NeoForge",
    "babric": "Babric",
    "bta_babric": "BTA (Babric)",
    "java_agent": "Java Agent",
    "legacy_fabric": "Legacy Fabric",
    "liteloader": "LiteLoader",
    "risugami": "Risugami's ModLoader",
    "nilloader": "NilLoader",
    "ornithe": "Ornithe",
    "quilt": "Quilt",
    "rift": "Rift",
}

_DYNAMIC_LATEST_OPTIONS = [
    ("Latest Minecraft (Release)", "latest-release"),
    ("Latest Minecraft (Snapshot)", "latest-snapshot"),
    ("Latest Fabric (Latest Compatible MC)", "latest-loader:fabric"),
    ("Latest Forge (Latest Compatible MC)", "latest-loader:forge"),
    ("Latest NeoForge (Latest Compatible MC)", "latest-loader:neoforge"),
    ("Latest Quilt (Latest Compatible MC)", "latest-loader:quilt"),
    ("Latest Legacy Fabric", "latest-loader:legacy_fabric"),
    ("Latest Ornithe", "latest-loader:ornithe"),
    ("Latest Babric", "latest-loader:babric"),
]



def collect_profile_installed_info(profile_name: Optional[str] = None, include_dependencies: bool = False) -> Dict:
    """Scan downloaded versions for profile_name and index them by loader and concrete version ID."""
    with profile_context(profile_name):
        raw_downloaded = set(get_downloaded_versions(profile_name=profile_name))
        if include_dependencies:
            downloaded = raw_downloaded
        else:
            hidden_deps = get_hidden_dependency_versions(profile_name=profile_name, downloaded_versions=raw_downloaded)
            downloaded = raw_downloaded - hidden_deps
        by_loader: Dict[str, Dict] = {}
        by_id: Dict[str, tuple] = {}
        search_dirs: List[Path] = []
        for d_kind in ("versions", "base"):
            try:
                p = get_dir(d_kind, profile_name=profile_name)
                cand = p if d_kind == "versions" else (p / "versions")
                if cand.exists() and cand not in search_dirs:
                    search_dirs.append(cand)
            except Exception:
                pass

        for ver_id in downloaded:
            ver_json = None
            has_json_file = False
            has_jar_file = False
            for sd in search_dirs:
                jp = sd / ver_id / f"{ver_id}.json"
                if not jp.is_file():
                    jp = sd / f"{ver_id}.json"
                if jp.is_file():
                    has_json_file = True
                    try:
                        ver_json = json.loads(jp.read_text(encoding="utf-8", errors="ignore"))
                    except Exception:
                        pass
                if any(
                    (p.is_file() and p.stat().st_size > 0)
                    for p in (
                        sd / ver_id / f"{ver_id}.jar",
                        sd / ver_id / f"{ver_id}-client.jar",
                        sd / ver_id / "client.jar",
                        sd / f"{ver_id}-client.jar",
                        sd / f"{ver_id}.jar",
                    )
                ):
                    has_jar_file = True

            lid, mc_ver, build = download_mod_loaders.detect_version_loader(ver_id, ver_json)
            if lid == "none" and has_json_file and not has_jar_file:
                continue

            by_id[ver_id] = (lid, mc_ver, build)
            slot = by_loader.setdefault(lid, {"mc_versions": set(), "builds": {}, "entries": []})
            slot["mc_versions"].add(mc_ver)
            bset = slot["builds"].setdefault(mc_ver, set())
            bset.add(ver_id)
            if build:
                bset.add(build)
                bset.add(f"{mc_ver}-{build}")
            slot["entries"].append({"version_id": ver_id, "mc_version": mc_ver, "build": build})

    return {"by_loader": by_loader, "by_id": by_id}



def build_downloaded_version_combo_items(
    profile_name: Optional[str] = None,
    installed_info: Optional[Dict] = None,
    available_versions: Optional[list] = None,
    loader_names: Optional[Dict[str, str]] = None,
    hide_date: bool = False,
    is_offline: bool = False,
) -> List[tuple[str, str, bool]]:
    """
    Build ordered (display_text, target_data, is_dynamic_config) entries for BOTH Play tab
    'Downloaded Versions:' dropdown and 'Create Shortcut' version dropdown.
    """
    info = installed_info if isinstance(installed_info, dict) else collect_profile_installed_info(profile_name)
    by_id = info.get("by_id") or {}
    dl_set = set(by_id.keys())
    raw_dl_set = dl_set | set(get_downloaded_versions(profile_name=profile_name))

    names = dict(loader_names or {})
    if not names:
        names = dict(LOADER_DISPLAY_NAMES)
    names["none"] = "Vanilla"

    avail = list(available_versions) if available_versions is not None else []
    type_lookup = {v_id: (v_type, v_date) for v_id, v_type, v_date in avail}
    mojang_order = {v_id: i for i, (v_id, _, _) in enumerate(avail)}

    entries: List[tuple[str, str, bool]] = []
    covered_by_dyn: set[str] = set()
    # 1. Recorded downloaded dynamic ('Latest ...' / loader channel) configurations first
    for cfg_entry in get_downloaded_latest_configs(profile_name=profile_name, downloaded_versions=raw_dl_set):
        tid = str(cfg_entry.get("target_id") or "").strip()
        if not tid:
            continue
        rver = str(cfg_entry.get("resolved_version") or "").strip()
        if rver:
            covered_by_dyn.add(rver)
        disp = format_latest_config_label(
            cfg_entry,
            loader_names=names,
            available_versions=avail,
            is_offline=is_offline,
        )
        entries.append((disp, tid, True))

    # 2. Concrete downloaded versions on disk (never duplicate versions owned by dynamic Latest configs)
    sorted_ids = sorted(
        by_id.keys(),
        key=lambda vid: (
            0 if by_id[vid][0] != "none" else 1,
            mojang_order.get(by_id[vid][1], 99999),
            vid,
        ),
    )
    for v_id in sorted_ids:
        if v_id in covered_by_dyn:
            continue
        lid, _mc_ver, _build = by_id[v_id]
        ldr_label = names.get(lid, "Vanilla")
        if lid == "none" and v_id in type_lookup:
            v_type, v_date = type_lookup[v_id]
            t_disp = v_type.replace("_", " ").title()
            if hide_date or not v_date:
                text = f"{v_id} ({t_disp})"
            else:
                text = f"{v_id} ({t_disp} - {v_date})"
        elif lid == "none":
            text = f"{v_id} (Vanilla)"
        else:
            text = f"{v_id} ({ldr_label})"
        if is_offline:
            text += " (Offline)"
        text += " [Downloaded]"
        entries.append((text, v_id, False))

    return entries



def resolve_dynamic_version_target(
    target_id: str,
    profile_name: Optional[str] = None,
    available_versions: Optional[list] = None,
) -> Dict:
    """
    Resolve a dynamic target ID ('latest-release', 'latest-snapshot', or
    'latest-loader:<id>[:<mc_or_channel>[:<build_channel>]]') to concrete Minecraft/loader
    metadata and whether it is already downloaded for profile_name.
    """
    downloaded = set(get_downloaded_versions(profile_name=profile_name))
    avail = list(available_versions) if available_versions is not None else list(get_available_versions() or [])

    if target_id in ("latest", "latest-release"):
        mc_ver = None
        for v_id, v_type, _d in avail:
            if v_type == "release":
                mc_ver = v_id
                break
        if not mc_ver:
            for v_id in sorted(downloaded, reverse=True):
                lid, _m, _b = download_mod_loaders.detect_version_loader(v_id, None)
                if lid == "none":
                    mc_ver = v_id
                    break
        return {
            "kind": "vanilla",
            "loader_id": "none",
            "mc_version": mc_ver,
            "version_id": mc_ver,
            "build_entry": None,
            "already_downloaded": bool(mc_ver and mc_ver in downloaded),
        }

    if target_id == "latest-snapshot":
        mc_ver = None
        for v_id, v_type, _d in avail:
            if v_type in ("snapshot", "release"):
                mc_ver = v_id
                break
        if not mc_ver and downloaded:
            mc_ver = sorted(downloaded, reverse=True)[0]
        return {
            "kind": "vanilla",
            "loader_id": "none",
            "mc_version": mc_ver,
            "version_id": mc_ver,
            "build_entry": None,
            "already_downloaded": bool(mc_ver and mc_ver in downloaded),
        }

    if isinstance(target_id, str) and target_id.startswith("latest-loader:"):
        parts = target_id.split(":", 3)
        loader_id = parts[1].strip().lower() if len(parts) > 1 and parts[1].strip() else "fabric"
        mc_spec = parts[2].strip() if len(parts) > 2 else ""
        build_spec = parts[3].strip() if len(parts) > 3 else ""

        include_snaps = (mc_spec == "latest-snapshot")
        mc_ver = None if mc_spec in ("", "latest", "latest-release", "latest-snapshot") else mc_spec
        if not mc_ver:
            try:
                compat_mcs = download_mod_loaders.get_minecraft_versions_for_loader(
                    loader_id, include_snapshots=include_snaps, refresh=False
                ) or []
                if mc_spec == "latest-release":
                    for c in compat_mcs:
                        if c.get("type", "release") == "release":
                            mc_ver = str(c.get("id") or "")
                            break
                if not mc_ver and compat_mcs:
                    mc_ver = str(compat_mcs[0].get("id") or "")
            except Exception:
                mc_ver = None
        # Check already-downloaded matching versions in offline/cache situations
        installed_matches = []
        for dl_v in sorted(downloaded, reverse=True):
            dl_lid, dl_mc, _b = download_mod_loaders.detect_version_loader(dl_v, None)
            if dl_lid == loader_id and (mc_spec in ("", "latest", "latest-release", "latest-snapshot") or not mc_spec or dl_mc == mc_ver):
                installed_matches.append((dl_v, dl_mc))

        if not mc_ver and installed_matches:
            mc_ver = installed_matches[0][1]

        build_entry = None
        expected_vid = None
        if mc_ver:
            try:
                synth_map = {
                    "recommended": {"version": "__latest_recommended__", "tag": "latest recommended"},
                    "__latest_recommended__": {"version": "__latest_recommended__", "tag": "latest recommended"},
                    "beta": {"version": "__latest_beta__", "tag": "latest beta"},
                    "__latest_beta__": {"version": "__latest_beta__", "tag": "latest beta"},
                    "latest": {"version": "__latest__", "tag": "latest"},
                    "__latest__": {"version": "__latest__", "tag": "latest"},
                    "": {"version": "__latest__", "tag": "latest"},
                }
                if build_spec in synth_map:
                    build_entry = resolve_dynamic_loader_build(loader_id, mc_ver, synth_map[build_spec])
                else:
                    builds = download_mod_loaders.get_loader_versions(loader_id, mc_ver, refresh=False) or []
                    for b in builds:
                        if str(b.get("version") or "") == build_spec or str(b.get("full_id") or "") == build_spec:
                            build_entry = dict(b)
                            break
                    if not build_entry:
                        build_entry = {"version": build_spec, "mc_version": mc_ver}
                if isinstance(build_entry, dict):
                    expected_vid = build_entry.get("full_id") or None
            except Exception:
                pass

        # Match against locally installed builds for (loader_id, mc_ver)
        matched_local = None
        for dl_v, dl_mc in installed_matches:
            if expected_vid and dl_v == expected_vid:
                matched_local = dl_v
                break
            if build_entry and build_entry.get("version") and str(build_entry["version"]) in dl_v and dl_mc == mc_ver:
                matched_local = dl_v
                break
        if not matched_local and not build_entry and installed_matches:
            matched_local = installed_matches[0][0]

        ver_id = matched_local or expected_vid
        return {
            "kind": "loader",
            "loader_id": loader_id,
            "mc_version": mc_ver,
            "version_id": ver_id,
            "build_entry": build_entry,
            "already_downloaded": bool(matched_local),
        }

    return {
        "kind": "exact",
        "loader_id": "none",
        "mc_version": target_id,
        "version_id": target_id,
        "build_entry": None,
        "already_downloaded": bool(target_id and target_id in downloaded),
    }



class _ModLoaderInstallWorker(QtCore.QThread):
    progress = QtCore.pyqtSignal(int, str)
    finished_install = QtCore.pyqtSignal(bool, str, str)

    def __init__(
        self,
        loader_id: str,
        mc_version: str,
        version_entry: dict,
        local_file: Optional[str] = None,
        agent_args: Optional[str] = None,
        profile_name: Optional[str] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.loader_id = loader_id
        self.mc_version = mc_version
        self.version_entry = version_entry
        self.local_file = local_file
        self.agent_args = agent_args
        self.profile_name = profile_name

    def run(self):
        try:
            def _cb(pct, msg):
                self.progress.emit(max(0, min(100, int(round(pct)))), str(msg))

            with profile_context(self.profile_name):
                ok, ver_id, msg = download_mod_loaders.install_mod_loader(
                    self.loader_id,
                    self.mc_version,
                    self.version_entry,
                    local_file=self.local_file,
                    agent_args=self.agent_args,
                    progress_callback=_cb,
                    json_mode=False,
                )
            self.finished_install.emit(bool(ok), str(ver_id or ""), str(msg or ""))
        except Exception as e:
            self.finished_install.emit(False, "", str(e))



def resolve_dynamic_loader_build(loader_id: str, mc_ver: str, build_entry: Optional[dict]) -> Optional[dict]:
    """
    Resolve synthetic dynamic build entries ('__latest_recommended__', '__latest_beta__', '__latest__')
    against download_mod_loaders.get_loader_versions(loader_id, mc_ver).
    """
    if not isinstance(build_entry, dict):
        return None
    bver = str(build_entry.get("version") or "")
    if not bver.startswith("__latest"):
        return dict(build_entry)
    builds = download_mod_loaders.get_loader_versions(loader_id, mc_ver, refresh=False) or []
    if not builds:
        return None
    if bver == "__latest_recommended__":
        for b in builds:
            tag = str(b.get("tag") or "").lower()
            if "recommended" in tag or "stable" in tag:
                return dict(b)
        return dict(builds[0])
    if bver == "__latest_beta__":
        for b in builds:
            tag = str(b.get("tag") or "").lower()
            vstr = str(b.get("version") or "").lower()
            if any(k in tag or k in vstr for k in ("beta", "alpha", "pre", "rc", "experimental", "unstable")):
                return dict(b)
        return dict(builds[0])
    return dict(builds[0])



class _BatchInstallWorker(QtCore.QThread):
    """
    Sequentially installs 1 or many queued items (Vanilla MC versions or Mod Loader builds),
    each inside `with profile_context(item["profile"]):` and ALWAYS installs Mod Loader (if modded)
    + Java + Game Client JAR + Libraries + Assets (+ Source if dev_mode), driving both bottom progress bars.
    """
    step_progress = QtCore.pyqtSignal(int, int, str, float, str)  # cur_step, total_steps, step_name, task_pct, status_str
    progress = QtCore.pyqtSignal(int, str, str)                    # overall_pct, current_item_id, status_msg
    log_sig = QtCore.pyqtSignal(str)
    item_finished = QtCore.pyqtSignal(str, bool, str, str)         # item_id, ok, installed_ver_id, msg
    all_finished = QtCore.pyqtSignal(int, int, str, str)           # ok_count, fail_count, launch_profile, launch_ver_id

    @classmethod
    def count_total_steps(cls, items: List[Dict], dev_mode: bool = False) -> int:
        total = 0
        for item in (items or []):
            lid = str(item.get("loader_id") or "none").lower()
            total += 4 + (1 if lid != "none" else 0) + (2 if dev_mode else 0)
        return max(1, total)

    def __init__(self, items: List[Dict], dev_mode: bool = False, step_offset: int = 0, post_steps: int = 0, parent=None):
        super().__init__(parent)
        self.items = [dict(x) for x in (items or [])]
        self.dev_mode = bool(dev_mode)
        self.step_offset = max(0, int(step_offset or 0))
        self.post_steps = max(0, int(post_steps or 0))
        self._cancelled = False
        self.last_recorded_by_profile: Dict[str, str] = {}
        self.has_superseded_versions: bool = False

    def cancel(self):
        self._cancelled = True
        try:
            download_mod_loaders.cancel_active_installs()
        except Exception:
            pass

    def run(self):
        total_items = max(1, len(self.items))
        ok_count = 0
        fail_count = 0
        launch_profile = ""
        launch_ver = ""

        # Count total sub-steps across items for accurate bottom step bar
        item_step_counts = [
            4 + (1 if str(item.get("loader_id") or "none").lower() != "none" else 0) + (2 if self.dev_mode else 0)
            for item in self.items
        ]
        total_steps = max(1, self.step_offset + sum(item_step_counts) + self.post_steps)
        global_step_idx = self.step_offset

        for idx, item in enumerate(self.items):
            if self._cancelled:
                break
            qid = str(item.get("id") or "")
            pname = str(item.get("profile") or "Default")
            loader_id = str(item.get("loader_id") or "none").lower()
            raw_mc = str(item.get("mc_version") or "")
            build_entry = item.get("build_entry") if isinstance(item.get("build_entry"), dict) else None
            local_file = item.get("local_file")
            agent_args = item.get("agent_args")
            item_mode = str(item.get("mode") or "install").lower()
            item_steps_n = item_step_counts[idx]

            def _emit_step_prog(s_idx: int, s_name: str, task_pct: float, status_msg: str):
                pct_clamped = max(0.0, min(100.0, float(task_pct)))
                overall = int(max(0, min(100, round((((s_idx - 1) + (pct_clamped / 100.0)) / total_steps) * 100.0))))
                self.step_progress.emit(s_idx, total_steps, s_name, pct_clamped, status_msg)
                self.progress.emit(overall, qid, status_msg)

            def _run_json_step(s_idx: int, s_name: str, fn):
                def _on_line(line: str):
                    line = line.strip()
                    if not line:
                        return
                    try:
                        obj = json.loads(line)
                        if isinstance(obj, dict) and obj.get("type") == "progress":
                            _emit_step_prog(s_idx, s_name, float(obj.get("progress", 0)), str(obj.get("status") or s_name))
                            return
                    except Exception:
                        pass
                    self.log_sig.emit(line)

                orig_out, orig_err = sys.stdout, sys.stderr
                try:
                    redir = _ThreadStdout(_on_line)
                    sys.stdout = redir
                    sys.stderr = redir
                    return fn()
                finally:
                    try:
                        redir.flush()
                    except Exception:
                        pass
                    sys.stdout = orig_out
                    sys.stderr = orig_err

            try:
                orig_mc_spec = raw_mc
                orig_build_spec = str((build_entry or {}).get("version") or "")
                with profile_context(pname):
                    existing_disk_before = set(get_downloaded_versions(profile_name=pname))
                    existing_hidden_before = get_hidden_dependency_versions(profile_name=pname, downloaded_versions=existing_disk_before)
                    existing_visible_before = existing_disk_before - existing_hidden_before
                    existing_dyn_resolved_before = {
                        str(c.get("resolved_version") or "").strip()
                        for c in get_downloaded_latest_configs(profile_name=pname, downloaded_versions=existing_disk_before)
                    }
                    if loader_id != "none" and raw_mc in ("latest", "latest-release", "latest-snapshot"):
                        compat = download_mod_loaders.get_minecraft_versions_for_loader(
                            loader_id, include_snapshots=(raw_mc == "latest-snapshot"), refresh=False
                        ) or []
                        mc_ver = ""
                        if raw_mc == "latest-release":
                            for c in compat:
                                if c.get("type", "release") == "release":
                                    mc_ver = str(c.get("id") or "")
                                    break
                        if not mc_ver and compat:
                            mc_ver = str(compat[0].get("id") or "")
                    elif raw_mc in ("latest", "latest-release", "latest-snapshot") or raw_mc.startswith("latest-loader:"):
                        res = resolve_dynamic_version_target(raw_mc, profile_name=pname)
                        loader_id = res.get("loader_id") or loader_id
                        mc_ver = str(res.get("mc_version") or "")
                        if raw_mc.startswith("latest-loader:"):
                            parts = raw_mc.split(":", 3)
                            orig_mc_spec = parts[2].strip() if len(parts) > 2 else ""
                            if not orig_build_spec and len(parts) > 3:
                                orig_build_spec = parts[3].strip()
                        if not build_entry and isinstance(res.get("build_entry"), dict):
                            build_entry = res["build_entry"]
                    else:
                        mc_ver = raw_mc

                    if not mc_ver:
                        raise RuntimeError(f"Could not resolve target Minecraft version for {raw_mc or item.get('label')}.")

                    # Step 1 (if Mod Loader): install mod loader JSON + loader libraries
                    if loader_id != "none":
                        global_step_idx += 1
                        cur_s = global_step_idx
                        resolved_build = resolve_dynamic_loader_build(loader_id, mc_ver, build_entry or {"version": "__latest_recommended__"})
                        if not resolved_build:
                            raise RuntimeError(f"No {loader_id} builds available for Minecraft {mc_ver}.")
                        _emit_step_prog(cur_s, f"Mod Loader ({loader_id})", 5.0, f"[{pname}] Installing {loader_id} for {mc_ver}...")
                        ok_ldr, ver_id, ldr_msg = download_mod_loaders.install_mod_loader(
                            loader_id,
                            mc_ver,
                            resolved_build,
                            local_file=local_file,
                            agent_args=agent_args,
                            progress_callback=lambda p, m, cs=cur_s, pn=pname: _emit_step_prog(cs, "Mod Loader", p, f"[{pn}] {m}"),
                            json_mode=False,
                        )
                        if not ok_ldr:
                            raise RuntimeError(ldr_msg or f"Failed to install {loader_id} {mc_ver}")
                        installed_id = str(ver_id or mc_ver)
                    else:
                        installed_id = mc_ver

                    # Step 2: Java runtime (ALWAYS — for BOTH Vanilla & Modded)
                    global_step_idx += 1
                    cur_s = global_step_idx
                    _emit_step_prog(cur_s, "Java", 5.0, f"[{pname}] Preparing Java for {installed_id}...")
                    res_java = _run_json_step(cur_s, "Java", lambda vid=installed_id: download_java.ensure_java_for_version(vid, json_mode=True))
                    if res_java is False:
                        raise RuntimeError(f"Failed preparing Java runtime for {installed_id}.")
                    _emit_step_prog(cur_s, "Java", 100.0, f"[{pname}] Java ready")

                    # Step 3: Game Client JAR (ALWAYS — for BOTH Vanilla & Modded)
                    global_step_idx += 1
                    cur_s = global_step_idx
                    _emit_step_prog(cur_s, "Game Client", 5.0, f"[{pname}] Downloading client for {installed_id}...")
                    res_mc = _run_json_step(
                        cur_s,
                        "Game Client",
                        lambda vid=installed_id, dm=self.dev_mode: download_minecraft.download_version(
                            vid, jar_type="client", json_mode=True, is_dev_mode=dm, extract_source=False
                        ),
                    )
                    if res_mc is False:
                        raise RuntimeError(f"Failed downloading Minecraft client for {installed_id}.")
                    _emit_step_prog(cur_s, "Game Client", 100.0, f"[{pname}] Game Client ready")

                    # Optional Dev / Source extraction
                    if self.dev_mode:
                        global_step_idx += 1
                        cur_s = global_step_idx
                        _emit_step_prog(cur_s, "JAR Resources", 5.0, f"[{pname}] Extracting resources for {installed_id}...")
                        _run_json_step(cur_s, "JAR Resources", lambda vid=installed_id: extract_source_code.extract_version_source(version_id=vid, jar_type="client", json_output=True, step="resources"))
                        global_step_idx += 1
                        cur_s = global_step_idx
                        _emit_step_prog(cur_s, "Decompiling Classes", 5.0, f"[{pname}] Decompiling source for {installed_id}...")
                        _run_json_step(cur_s, "Decompiling Classes", lambda vid=installed_id: extract_source_code.extract_version_source(version_id=vid, jar_type="client", json_output=True, step="decompile"))

                    # Step 4: Libraries (ALWAYS — downloads missing vanilla + loader libraries)
                    global_step_idx += 1
                    cur_s = global_step_idx
                    _emit_step_prog(cur_s, "Libraries", 5.0, f"[{pname}] Downloading libraries for {installed_id}...")
                    res_libs = _run_json_step(
                        cur_s,
                        "Libraries",
                        lambda vid=installed_id, dm=self.dev_mode: download_libraries.download_libraries(vid, json_mode=True, is_dev_mode=dm),
                    )
                    if res_libs is False:
                        raise RuntimeError(f"Failed downloading libraries for {installed_id}.")
                    _emit_step_prog(cur_s, "Libraries", 100.0, f"[{pname}] Libraries ready")

                    # Step 5: Assets (ALWAYS — downloads assets + index)
                    global_step_idx += 1
                    cur_s = global_step_idx
                    _emit_step_prog(cur_s, "Assets", 5.0, f"[{pname}] Downloading assets for {installed_id}...")
                    res_assets = _run_json_step(
                        cur_s,
                        "Assets",
                        lambda vid=installed_id, dm=self.dev_mode: download_assets.download_assets(vid, json_mode=True, is_dev_mode=dm),
                    )
                    if res_assets is False:
                        raise RuntimeError(f"Failed downloading assets for {installed_id}.")
                    _emit_step_prog(cur_s, "Assets", 100.0, f"[{pname}] Installed {installed_id}")

                ok_count += 1
                prev_dyn_map = {
                    str(c.get("target_id") or ""): str(c.get("resolved_version") or "")
                    for c in get_downloaded_latest_configs(profile_name=pname, downloaded_versions=existing_disk_before)
                }
                if loader_id != "none" and mc_ver and mc_ver != installed_id:
                    record_downloaded_dependency_version(
                        pname,
                        mc_ver,
                        preserve_if_existing=(mc_ver in existing_visible_before),
                    )
                rec_tid = record_downloaded_latest_config(
                    pname,
                    loader_id,
                    orig_mc_spec,
                    orig_build_spec,
                    mc_ver,
                    installed_id,
                )
                if rec_tid:
                    old_resolved = prev_dyn_map.get(rec_tid, "")
                    if old_resolved and old_resolved != installed_id:
                        self.has_superseded_versions = True
                else:
                    record_downloaded_explicit_version(pname, installed_id)
                cfg_snap = load_launcher_config()
                prof_cfg = (cfg_snap.get("profiles") or {}).get(pname) or {}
                if isinstance(prof_cfg, dict) and prof_cfg.get("single_version_only"):
                    enforce_single_version_for_profile(pname, keep_version_id=installed_id)
                self.last_recorded_by_profile[pname] = rec_tid or installed_id
                if item_mode == "launch" or not launch_ver:
                    launch_profile = pname
                    launch_ver = installed_id
                self.item_finished.emit(qid, True, installed_id, f"Installed {installed_id} (Java, Client, Libraries, Assets)")
            except Exception as e:
                fail_count += 1
                global_step_idx = max(global_step_idx, self.step_offset + sum(item_step_counts[: idx + 1]))
                self.log_sig.emit(f"[Error] {e}")
                self.item_finished.emit(qid, False, "", str(e))

        self.all_finished.emit(ok_count, fail_count, launch_profile, launch_ver)



class _SourceExtractWorker(QtCore.QThread):
    finished_extract = QtCore.pyqtSignal(bool, str)

    def __init__(self, version_id: str, profile_name: Optional[str] = None, parent=None):
        super().__init__(parent)
        self.version_id = version_id
        self.profile_name = profile_name

    def run(self):
        try:
            with profile_context(self.profile_name):
                res = extract_source_code.extract_version_source(version_id=self.version_id, jar_type="client", json_output=False, step="all")
            ok = bool(res) if isinstance(res, bool) else True
            self.finished_extract.emit(ok, f"Extracted source code & resources for {self.version_id}.")
        except Exception as e:
            self.finished_extract.emit(False, str(e))

