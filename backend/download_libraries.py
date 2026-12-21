"""Download Minecraft libraries for a specific version."""

import argparse
import sys
import json
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
import os

# Enable UTF-8 output on Windows without replacing/closing sys.stdout.buffer
if sys.platform == 'win32':
    os.environ['PYTHONIOENCODING'] = 'utf-8'
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)

_pkg_dir = Path(__file__).resolve().parent
_root_dir = _pkg_dir.parent if _pkg_dir.name == "backend" else _pkg_dir
for _p in [str(_pkg_dir), str(_root_dir)]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

from utils import (
    get_dir,
    ensure_download_dir,
    get_available_versions,
    get_version_json,
    resolve_library_file,
    verify_sha1,
    download_file,
    set_download_dir,
    get_download_dir
)
import requests
import requests.adapters

import os
MAX_WORKERS = min(32, max(16, (os.cpu_count() or 4) * 4))  # Dynamically scale parallel downloads based on CPU cores

# Shared session for connection pooling (sized well above MAX_WORKERS to avoid pool-full warnings)
session = requests.Session()
adapter = requests.adapters.HTTPAdapter(pool_connections=max(64, MAX_WORKERS * 2), pool_maxsize=max(64, MAX_WORKERS * 2))
session.mount('https://', adapter)
session.mount('http://', adapter)

# Global settings
dev_mode = False
download_dir_name = "minecraft_downloads"
json_output = False

# Thread-safe progress tracking
progress_lock = Lock()
progress_data = {
    'completed_size': 0,
    'total_size': 0,
    'eff_completed': 0,
    'eff_total': 0,
    'completed': 0,
    'failed': 0,
    'start_time': 0,
    'current_lib': ''
}

def format_size(bytes_size):
    """Format bytes to human-readable size."""
    for unit in ['B', 'KB', 'MB', 'GB']:
        if bytes_size < 1024:
            return f"{bytes_size:.1f}{unit}"
        bytes_size /= 1024
    return f"{bytes_size:.1f}TB"

def format_time(seconds):
    """Format seconds to human-readable time."""
    if seconds < 60:
        return f"{seconds:.1f}s"
    elif seconds < 3600:
        return f"{seconds/60:.1f}m"
    else:
        return f"{seconds/3600:.1f}h"

def download_library_worker(lib_name, lib_url, lib_size, lib_hash, lib_path):
    """Download a single library file."""
    # Create parent directories
    lib_path.parent.mkdir(parents=True, exist_ok=True)
    
    # Check if already downloaded and valid
    if lib_path.exists() and lib_hash:
        if verify_sha1(lib_path, lib_hash):
            with progress_lock:
                progress_data['completed'] += 1
                progress_data['completed_size'] += lib_size
                progress_data['current_lib'] = lib_name
            return True, lib_name, lib_size
    
    max_retries = 3
    for attempt in range(max_retries):
        try:
            response = session.get(lib_url, timeout=30, stream=True)
            response.raise_for_status()

            actual_bytes = 0
            with open(lib_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=16384):
                    if chunk:
                        f.write(chunk)
                        actual_bytes += len(chunk)

            # Verify SHA-1 if provided
            if lib_hash and not verify_sha1(lib_path, lib_hash):
                try:
                    lib_path.unlink(missing_ok=True)
                except Exception:
                    pass
                if attempt < max_retries - 1:
                    import time
                    time.sleep(1)
                    continue
                return False, lib_name, lib_size

            eff_size = lib_size if (lib_size and lib_size > 0) else 65536
            with progress_lock:
                progress_data['completed'] += 1
                progress_data['completed_size'] += actual_bytes or lib_size
                progress_data['eff_completed'] += eff_size
                progress_data['current_lib'] = lib_name

            return True, lib_name, actual_bytes or lib_size

        except Exception as e:
            try:
                lib_path.unlink(missing_ok=True)
            except Exception:
                pass
            if attempt < max_retries - 1:
                import time
                time.sleep(1)
                continue
            return False, lib_name, lib_size
        
def update_progress_display(total_libraries):
    """Display current progress with ETA (mapped cleanly to 20%..100% during downloads)."""
    with progress_lock:
        completed = progress_data['completed']
        completed_size = progress_data['completed_size']
        eff_completed = progress_data.get('eff_completed', 0)
        eff_total = progress_data.get('eff_total', 0)
        start_time = progress_data['start_time']
        current_lib = progress_data['current_lib']

    elapsed = time.time() - start_time
    if eff_total > 0:
        dl_ratio = min(1.0, max(0.0, eff_completed / eff_total))
    else:
        dl_ratio = min(1.0, max(0.0, completed / max(total_libraries, 1)))
    dl_percent = dl_ratio * 100.0
    overall_percent = 20.0 + (dl_ratio * 80.0)

    # Calculate speed based on completed size
    if elapsed > 1:
        speed = completed_size / elapsed
    else:
        speed = 0

    # Calculate ETA based on remaining files and average size per file
    remaining_files = total_libraries - completed
    if completed > 0 and speed > 0:
        avg_size_per_file = completed_size / completed
        remaining_size = remaining_files * avg_size_per_file
        eta_seconds = remaining_size / speed
        eta_str = format_time(eta_seconds)
    else:
        eta_str = "calculating..."

    speed_str = format_size(speed) + "/s"
    lib_display = current_lib[:50] if current_lib else "libraries"
    status_line = f"[{completed}/{total_libraries}] {dl_percent:.1f}% | Speed: {speed_str:>9s} | ETA: {eta_str:>6s} | {lib_display}"

    global json_output
    if globals().get('json_output', False):
        now = time.monotonic()
        last_json_t = globals().get('_last_lib_json_emit_t', 0.0)
        if (now - last_json_t) >= 0.035 or completed >= total_libraries:
            globals()['_last_lib_json_emit_t'] = now
            print(json.dumps({"type": "progress", "progress": overall_percent, "status": status_line}), flush=True)
    else:
        sys.stdout.write(f"\r{status_line:<120}")
        sys.stdout.flush()

def list_versions():
    """Display all available Minecraft versions."""
    print("Fetching available versions...")
    versions = get_available_versions()
    
    if not versions:
        print("Error: Could not fetch version list")
        return
    
    print(f"\nAvailable Minecraft versions ({len(versions)} total):")
    print("-" * 70)
    print(f"{'Version':<20} {'Type':<15} {'Release Date':<30}")
    print("-" * 70)
    
    for version_id, version_type, release_date in versions:
        type_label = version_type.replace("old_", "").upper()
        print(f"{version_id:<20} {type_label:<15} {release_date:<30}")
    
    print("-" * 70)

def download_libraries(version_id, json_mode=None, is_dev_mode=None):
    """Download Minecraft libraries for a specific version using parallel downloads."""
    global dev_mode, download_dir_name, json_output
    if json_mode is not None:
        json_output = json_mode
    if is_dev_mode is not None:
        dev_mode = is_dev_mode

    with progress_lock:
        progress_data['completed_size'] = 0
        progress_data['total_size'] = 0
        progress_data['completed'] = 0
        progress_data['failed'] = 0
        progress_data['start_time'] = time.time()
        progress_data['current_lib'] = ''
    
    ensure_download_dir()
    
    print(f"Downloading Minecraft {version_id} libraries...")
    
    # Get version JSON which contains library information
    version_json = get_version_json(version_id)
    if not version_json:
        print(f"Error: Could not fetch metadata for version {version_id}")
        return False
    
    # Check if libraries section exists
    if 'libraries' not in version_json:
        print(f"Error: No libraries found for version {version_id}")
        return False
    
    try:
        from utils import is_allowed_by_rules
    except ImportError:
        try:
            from garbage_collect import is_allowed_by_rules
        except ImportError:
            def is_allowed_by_rules(rules):
                return True
    libraries = [lib for lib in version_json['libraries'] if is_allowed_by_rules(lib.get('rules', []))]
    print(f"Found {len(libraries)} libraries for current OS")
    
    # Prepare libraries directory
    libraries_dir = get_dir("libraries")
    libraries_dir.mkdir(parents=True, exist_ok=True)
    
    # Gather all candidate artifacts & native classifiers for current OS
    import platform
    sysname = platform.system().lower()
    os_key = 'osx' if sysname == 'darwin' else ('windows' if sysname == 'windows' else 'linux')
    arch_bits = '64' if sys.maxsize > 2**32 else '32'
    machine = platform.machine().lower()
    is_arm = 'arm' in machine or 'aarch' in machine

    candidate_items = []
    for library in libraries:
        if library.get('clientreq') is False:
            continue
        downloads = library.get('downloads') or {}
        if 'artifact' in downloads:
            artifact = downloads['artifact']
            art_path = artifact.get('path')
            if not art_path and library.get('name'):
                coords = str(library['name']).split('@', 1)[0]
                ext = library['name'].rsplit('@', 1)[1] if '@' in library['name'] else 'jar'
                parts = coords.split(':')
                if len(parts) >= 3:
                    cls = parts[3] if len(parts) >= 4 else ''
                    fname = f"{parts[1]}-{parts[2]}-{cls}.{ext}" if cls else f"{parts[1]}-{parts[2]}.{ext}"
                    art_path = f"{parts[0].replace('.', '/')}/{parts[1]}/{parts[2]}/{fname}"
            if artifact.get('url') and art_path:
                candidate_items.append((
                    art_path.split('/')[-1],
                    artifact['url'],
                    artifact.get('size', 0),
                    artifact.get('sha1', ''),
                    libraries_dir / art_path,
                ))
            elif art_path:
                # Processor-generated local artifact (e.g. Forge/NeoForge -client.jar with empty url): sync from profile/base if needed
                resolved_local = resolve_library_file(
                    art_path,
                    libraries_dir=libraries_dir,
                    expected_sha1=artifact.get('sha1') or None,
                )
                if not resolved_local.is_file():
                    print(f"[Warning] Local processor-generated library missing: {resolved_local} (reinstall mod loader if launch fails)")
        elif library.get('name') and not library.get('natives') and 'classifiers' not in downloads:
            # Maven-style mod loader library entry (Fabric, Quilt, Forge, Legacy Fabric, Ornithe, etc.)
            coords = library['name']
            ext = 'jar'
            if '@' in coords:
                coords, ext = coords.rsplit('@', 1)
            parts = coords.split(':')
            if len(parts) >= 3:
                grp, art, ver = parts[0], parts[1], parts[2]
                cls = parts[3] if len(parts) >= 4 else ''
                fname = f"{art}-{ver}-{cls}.{ext}" if cls else f"{art}-{ver}.{ext}"
                rel_path = f"{grp.replace('.', '/')}/{art}/{ver}/{fname}"
                base_url = library.get('url') or "https://libraries.minecraft.net/"
                if base_url.startswith("http://files.minecraftforge.net/maven"):
                    base_url = "https://maven.minecraftforge.net/"
                elif base_url.startswith("http://repo.liteloader.com"):
                    base_url = base_url.replace("http://", "https://", 1)
                elif base_url.startswith("http://repo1.maven.org"):
                    base_url = base_url.replace("http://", "https://", 1)
                elif base_url.rstrip("/") == "https://repo.spongepowered.org/maven":
                    base_url = "https://repo.spongepowered.org/repository/maven-public/"
                full_url = f"{base_url.rstrip('/')}/{rel_path}"
                lib_target = resolve_library_file(rel_path, libraries_dir=libraries_dir, expected_sha1=library.get('sha1') or None)
                # Avoid forcing re-download of local processor-generated Forge client/srg jars unless explicitly downloadable
                if library.get('url') or not lib_target.exists():
                    candidate_items.append((
                        fname,
                        full_url,
                        library.get('size', 0),
                        library.get('sha1', ''),
                        libraries_dir / rel_path,
                    ))
        if 'classifiers' in downloads:
            classifiers = downloads['classifiers']
            natives_map = library.get('natives')
            target_keys = []
            if isinstance(natives_map, dict):
                raw_cls_key = natives_map.get(os_key)
                if raw_cls_key:
                    formatted_key = raw_cls_key.replace('${arch}', arch_bits)
                    if sysname == 'darwin' and is_arm:
                        arm_key = f"{formatted_key}-arm64"
                        if arm_key in classifiers:
                            target_keys.append(arm_key)
                        else:
                            target_keys.append(formatted_key)
                    else:
                        target_keys.append(formatted_key)
            if not target_keys:
                if sysname == 'darwin':
                    if is_arm:
                        # Prefer arm64 classifiers if available on Apple Silicon
                        target_keys = [
                            k for k in classifiers.keys()
                            if ('osx' in k.lower() or 'macos' in k.lower()) and 'arm64' in k.lower()
                        ]
                    if not target_keys:
                        target_keys = [
                            k for k in classifiers.keys()
                            if 'osx' in k.lower() or 'macos' in k.lower()
                        ]
                else:
                    target_keys = [
                        k for k in classifiers.keys()
                        if os_key in k.lower() or ('osx' if os_key == 'osx' else os_key) in k.lower()
                    ] or list(classifiers.keys())
            for classifier_key in target_keys:
                if classifier_key not in classifiers:
                    continue
                classifier = classifiers[classifier_key]
                if not isinstance(classifier, dict) or not classifier.get('url') or not classifier.get('path'):
                    continue
                candidate_items.append((
                    classifier['path'].split('/')[-1],
                    classifier['url'],
                    classifier.get('size', 0),
                    classifier.get('sha1', ''),
                    libraries_dir / classifier['path'],
                ))
        elif isinstance(library.get('natives'), dict) and library.get('name'):
            natives_map = library['natives']
            raw_cls_key = natives_map.get(os_key) or (natives_map.get('macos') if os_key == 'osx' else None)
            if raw_cls_key:
                formatted_key = raw_cls_key.replace('${arch}', arch_bits)
                coords = str(library['name']).split('@', 1)[0]
                parts = coords.split(':')
                if len(parts) >= 3:
                    grp, art, ver = parts[0], parts[1], parts[2]
                    fname = f"{art}-{ver}-{formatted_key}.jar"
                    rel_path = f"{grp.replace('.', '/')}/{art}/{ver}/{fname}"
                    base_url = (library.get('url') or "https://libraries.minecraft.net/").rstrip('/')
                    candidate_items.append((
                        fname,
                        f"{base_url}/{rel_path}",
                        library.get('size', 0),
                        library.get('sha1', ''),
                        libraries_dir / rel_path,
                    ))

    # Deduplicate candidate libraries by target file path
    dedup_items = []
    seen_paths = set()
    for it in candidate_items:
        key = str(it[4]).lower()
        if key not in seen_paths:
            seen_paths.add(key)
            dedup_items.append(it)
    candidate_items = dedup_items

    libs_to_download = []
    total_size = 0
    eff_total = 0
    print("Verifying existing libraries (this may take a moment)...")

    def _verify_lib_item(item):
        lib_name, lib_url, lib_size, lib_hash, lib_path = item
        is_valid = lib_path.exists() and (not lib_hash or verify_sha1(lib_path, lib_hash))
        return is_valid, item

    total_candidates = max(len(candidate_items), 1)
    last_verify_percent = -1
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as verify_pool:
        for idx, (is_valid, item) in enumerate(verify_pool.map(_verify_lib_item, candidate_items)):
            lib_name, lib_url, lib_size, lib_hash, lib_path = item
            if globals().get('json_output', False):
                verify_pct = ((idx + 1) / total_candidates) * 100.0
                overall_pct = verify_pct * 0.20
                if verify_pct - last_verify_percent >= 2.0 or idx == total_candidates - 1:
                    print(json.dumps({"type": "progress", "progress": overall_pct, "status": f"Verifying Libraries: {verify_pct:.1f}%"}), flush=True)
                    last_verify_percent = verify_pct
            if not is_valid:
                libs_to_download.append(item)
                total_size += (lib_size or 0)
                eff_total += (lib_size if (lib_size and lib_size > 0) else 65536)
            else:
                with progress_lock:
                    progress_data['completed'] += 1
                    progress_data['completed_size'] += (lib_size or 0)
    
    if not libs_to_download:
        if globals().get('json_output', False):
            print(json.dumps({"type": "progress", "progress": 100.0, "status": f"All {len(libraries)} libraries verified."}), flush=True)
        print(f"[OK] All {len(libraries)} libraries already downloaded")
        return True
    
    total_libraries = len(libs_to_download)
    mode_str = " (dev-mode)" if dev_mode else ""
    print(f"Downloading {len(libs_to_download)} new libraries ({format_size(total_size)} total){mode_str}")
    print(f"Starting parallel download with {MAX_WORKERS} concurrent connections...\n")
    
    # Initialize progress data for the missing libraries to download
    with progress_lock:
        progress_data['completed'] = 0
        progress_data['completed_size'] = 0
        progress_data['total_size'] = total_size
        progress_data['eff_completed'] = 0
        progress_data['eff_total'] = eff_total
        progress_data['start_time'] = time.time()
        progress_data['current_lib'] = ''
    
    failed_libraries = []
    
    # Use ThreadPoolExecutor for parallel downloads
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {}
        
        for lib_name, lib_url, lib_size, lib_hash, lib_path in libs_to_download:
            future = executor.submit(download_library_worker, lib_name, lib_url, lib_size, lib_hash, lib_path)
            futures[future] = lib_name
        
        # Process completed downloads
        for future in as_completed(futures):
            success, lib_name, lib_size = future.result()
            
            if not success:
                with progress_lock:
                    progress_data['failed'] += 1
                failed_libraries.append(lib_name)
            
            update_progress_display(total_libraries)
    
    # Final summary
    print()  # New line after progress
    
    with progress_lock:
        downloaded = progress_data['completed'] - len(libraries) + len(libs_to_download)
        failed = progress_data['failed']
    
    print(f"\n{'='*70}")
    print(f"Library Download Complete!")
    print(f"{'='*70}")
    print(f"Downloaded: {len(libs_to_download)} new libraries ({format_size(total_size)})")
    print(f"Already cached: {len(libraries) - len(libs_to_download)} libraries")
    if failed_libraries:
        print(f"Failed: {len(failed_libraries)} libraries")
        for lib in failed_libraries[:5]:
            print(f"  - {lib}")
        if len(failed_libraries) > 5:
            print(f"  ... and {len(failed_libraries) - 5} more")
        return False
    else:
        print(f"[OK] Successfully downloaded all libraries for version {version_id}")
        print(f"Location: {libraries_dir}")
        print(f"{'='*70}\n")
        return True

def main():
    global dev_mode, download_dir_name
    
    parser = argparse.ArgumentParser(
        description="Download Minecraft libraries for a specific version",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\nExamples:\n  python download_libraries.py --version list\n  python download_libraries.py --version 1.21.1\n  python download_libraries.py --version 1.21.1 --source\n  python download_libraries.py --version 1.21.1 --dir custom_minecraft/\n        """
    )
    
    parser.add_argument(
        "--version",
        required=True,
        help='Minecraft version to download or "list" to see available versions'
    )
    
    parser.add_argument(
        "--source",
        "--dev-mode",
        dest="source",
        action="store_true",
        help="Source mode: save to dev_minecraft_downloads/"
    )
    
    parser.add_argument(
        "--dir",
        type=str,
        help="Custom download directory (default: minecraft_downloads/)"
    )
    
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output progress as JSON"
    )
    
    if len(sys.argv) == 1:
        parser.print_help()
        sys.exit(0)

    args = parser.parse_args()
    
    global json_output
    json_output = args.json
    
    # Handle directory setup (respect active profile in launcher_config.json unless --dir is passed)
    if args.source:
        dev_mode = True
    if args.dir:
        set_download_dir(args.dir)
        download_dir_name = args.dir
    
    if args.version.lower() == "list":
        list_versions()
    else:
        success = download_libraries(args.version)
        sys.exit(0 if success else 1)

if __name__ == "__main__":
    main()

