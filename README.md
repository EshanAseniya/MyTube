# MyTube

MyTube is a fast, local desktop video library manager for Windows. Point it at folders of videos (`.mp4`, `.mkv`, `.ts`, `.avi`, `.mov`, `.webm`, and more), browse them with thumbnails and smooth hover previews, organize them with tags, people, channels, and categories, and play them in detached native `mpv` windows with automatic resume.

> **Read-only guarantee:** MyTube **never** modifies, moves, renames, or deletes your video files. Everything it generates (database, thumbnails, hover previews, logs, and backups) lives separately in its own app data folder.

## Key Features

- **Isolated Libraries & Virtual Folders** — Group video folders into separate libraries with drag-and-drop sidebar ordering, persisted library card sizes (`S` / `M` / `L`), and an `All Videos | Folders` browser view.
- **Fast Search & Multi-Filter** — Instant full-text search (SQLite FTS5), filter chips for channels, categories, people, and tags, `AND`/`OR` matching, and adjustable grid columns (`2`–`8`).
- **Thumbnails & H.264 `.mp4` Hover Previews** — Background thumbnail extraction, a 5-frame custom thumbnail picker, and GPU-accelerated muted H.264 `.mp4` hover previews (opt-in/out under **Settings → Media / Previews**).
- **Rich Metadata & History Modals** — Clean modal views for editing video details, bulk tagging, managing taxonomy, and browsing watch history without crowding the grid.
- **Native `mpv` Playback** — Launch unlimited detached `mpv` windows with remembered window size, double-click to pause/play, scroll-wheel volume, and automatic resume tracking.
- **Desktop Integration** — Native Tauri v2 desktop shell with system tray minimize, single-instance focus, opt-in silent Windows startup (`--minimized`), and dark/light themes with adjustable font scale and reduced motion.

## Download & Install (Windows)

**Requirements:** Windows 10 or Windows 11 (64-bit).

1. Download the latest `MyTube_<version>_x64-setup.exe` installer from **GitHub Releases**.
2. Run the installer. It installs per-user to `%LOCALAPPDATA%\MyTube` with no administrator prompt required. If the Microsoft Edge WebView2 runtime is missing, the installer bootstraps it silently.
3. Launch **MyTube** from the Start Menu or Desktop shortcut.

> **Windows SmartScreen note:** Release installers are currently unsigned. On first run, Windows may show *"Windows protected your PC"*. Click **More info → Run anyway**. You can verify the download's SHA-256 hash in PowerShell with:
> ```powershell
> Get-FileHash .\MyTube_<version>_x64-setup.exe -Algorithm SHA256
> ```

**Tray & Startup Behavior:**
- Closing the window minimizes MyTube to the system tray by default (**Settings → General → Minimize to system tray when closing window**). Use **Quit** in the header or tray menu to exit cleanly.
- Launching MyTube while it is already running focuses the existing window.
- Enabling **Settings → General → Start MyTube on Windows startup** starts MyTube quietly in the tray when you sign in.

## Upgrading & Uninstalling

- **Upgrading (Keep & migrate vs. Fresh install):** Running a newer installer stops any running MyTube processes. If an existing database is found in `%LOCALAPPDATA%\com.mytube.desktop\mytube.db`, the installer prompts you to:
  - **Keep & migrate existing libraries/data (Recommended)** — preserves all libraries, metadata, watch progress, settings, and custom `mpv` configs. Before applying any database schema upgrade, MyTube automatically creates a WAL-safe backup in `backups/`.
  - **Fresh install** — resets MyTube's app data after a second explicit confirmation. Your actual video folders on disk are **never** touched.
- **Uninstalling:** Stops running MyTube processes and removes `%LOCALAPPDATA%\MyTube`, shortcuts, and the Windows startup entry. By default, your data in `%LOCALAPPDATA%\com.mytube.desktop` is **kept** so you can reinstall later without losing anything. Check **Delete app data** in the uninstaller only if you want to remove MyTube's database, cache, and configs too.

## Where Your Data Lives & Backups

MyTube stores all writable user data separately from the app installation folder at:

```text
%LOCALAPPDATA%\com.mytube.desktop\
```

You can open it anytime from **Settings → General → Open Data Folder**.

| Path | Contents |
| --- | --- |
| `mytube.db` | Libraries, folder paths, metadata, tags, people, channels, categories, watch progress, settings, and history (`-wal`/`-shm` appear while running). |
| `cache/` | Generated thumbnails, candidate frames, and H.264 `.mp4` hover previews. |
| `mpv/` | Your optional `mpv` configuration (`mpv.conf`, `input.conf`, `scripts/`). MyTube writes only its managed `mytube-input.conf` here. |
| `logs/` | Sidecar backend logs (`mytube-sidecar.log`). |
| `backups/` | Automatic pre-migration SQLite backups (`mytube-v<old>-<timestamp>.db`, newest 5 kept). |
| `window-state.json` | Remembered desktop window size and position. |

**Manual backup & restore:**
- **Back up:** Quit MyTube first, then copy `mytube.db` (plus any `-wal`/`-shm` files if present). Include `cache/` if you want to keep custom-picked thumbnail frames.
- **Restore:** Quit MyTube, replace `mytube.db` with your backup copy, and relaunch.
- **Reclaiming space:** Use **Settings → Media / Previews → Clean Up Orphaned Cache** to remove leftover cache files safely. Deleting `cache/` while MyTube is stopped is also safe—thumbnails rebuild on rescan and previews regenerate from the queue.

## Optional: Custom `mpv` Skins (ModernZ / uosc)

MyTube leaves your personal `mpv` files untouched and only writes its own `mytube-input.conf` (double-click to pause/play and scroll-wheel volume).

To install a custom on-screen controller such as [ModernZ](https://github.com/Samillion/ModernZ) or [uosc](https://github.com/tomasklaen/uosc):

1. Open **Settings → General → Open Data Folder** and go into the `mpv\` subfolder (`%LOCALAPPDATA%\com.mytube.desktop\mpv\`).
2. Extract the skin's `scripts/` (and any `fonts/` or `script-opts/`) directly into that `mpv\` folder.
3. Add `osc=no` to `mpv\mpv.conf` as directed by the skin's README.

---

## For Developers / Building from Source

### Prerequisites

- **Python** 3.11+ (with `venv`)
- **Node.js** 18+ and `npm`
- **Rust** toolchain (`rustup`, MSVC build tools on Windows) for the Tauri v2 shell

### Setup

1. **Python virtual environment:**
   ```powershell
   py -3 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
   ```
2. **Frontend dependencies:**
   ```powershell
   npm --prefix frontend install
   ```
3. **Portable binaries (`./bin/`, gitignored):**
   Place the following under `./bin/` so scanning, thumbnails, previews, and playback work locally (see [`bin/README.txt`](bin/README.txt)):
   - `./bin/ffmpeg.exe` and `./bin/ffprobe.exe` (static essentials build, e.g. `gyan.dev/ffmpeg/builds`)
   - `./bin/mpv/mpv.exe` (from `shinchiro/mpv-winbuild-cmake`, keeping helper files intact)

### Running in Development

- **Desktop shell (Tauri dev):**
  ```powershell
  npx @tauri-apps/cli dev
  ```
  Starts Vite (`http://127.0.0.1:5173`), spawns the managed Python sidecar (`backend.server`) on a dynamic loopback port with a random `MYTUBE_AUTH_TOKEN`, and opens the Tauri window.
- **Optional browser dev mode:**
  ```powershell
  .\.venv\Scripts\python.exe scripts\launcher.py           # start/reuse backend and open UI
  .\.venv\Scripts\python.exe scripts\launcher.py --status  # check health
  .\.venv\Scripts\python.exe scripts\launcher.py --stop    # stop cleanly
  ```

### Verification

```powershell
.\.venv\Scripts\python.exe -m pytest -q backend\tests --ignore=backend\tests\test_mpv_live.py
npm --prefix frontend run build
cargo check --manifest-path src-tauri\Cargo.toml
```

(Run `cargo test --manifest-path src-tauri\Cargo.toml` for Rust unit tests.)

### Building the Windows Release Installer (NSIS)

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\build_release.ps1
```

Optional flags `-SkipFrontend` and `-SkipBackend` speed up iterative builds. The script validates `./bin/`, builds `frontend/dist`, freezes the `--onedir` Python sidecar (`packaging/pyinstaller/mytube_backend.spec`), stages resources into gitignored `src-tauri/resources/` (excluding any personal `bin/mpv/portable_config/`), builds the solid-LZMA NSIS installer under `src-tauri\target\release\bundle\nsis\`, and prints its path, size, and SHA-256 hash.

### Project Layout

- `backend/` — FastAPI + Uvicorn + Pydantic v2 + stdlib `sqlite3` (WAL, FTS5). All SQL lives in `backend/db/`.
- `frontend/` — React + TypeScript + Vite with tokenized CSS under `frontend/src/themes/`. All `fetch()` calls live in `frontend/src/api/client.ts`.
- `src-tauri/` — Tauri v2 desktop shell, managed sidecar lifecycle, Job Object cleanup, system tray, single-instance lock, and NSIS hooks (`windows/hooks.nsh`).
- `scripts/` — Release packaging (`build_release.ps1`, `build_backend.ps1`), sidecar smoke test, and dev helpers.
- `packaging/pyinstaller/` — Frozen backend sidecar spec.
