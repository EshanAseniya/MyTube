# MyTube

MyTube is a local, library-first desktop video manager for Windows. It organizes mixed-format video folders (`.mp4`, `.mkv`, `.ts`, `.avi`, `.mov`, `.webm`, etc.) inside strictly isolated Libraries, caches metadata and thumbnails in SQLite (with FTS5 search), generates stitched muted WebM hover previews in the background, and launches unlimited detached native playback windows via portable `mpv`.

User video files are **never modified, moved, renamed, or deleted**.

## Architecture

- **Backend (`backend/`):** Python + FastAPI + Uvicorn + Pydantic v2 + stdlib `sqlite3` (WAL mode, FTS5).
  - `config.py` — centralized `APP_NAME = "MyTube"`, paths, and `./bin/` binary resolver.
  - `server.py` — Uvicorn server runner with graceful `POST /api/shutdown` support (loopback-only).
  - `db/` — schema, migrations, and repository modules (`libraries_repo.py`, `videos_repo.py`, `taxonomy_repo.py`, `history_repo.py`, `settings_repo.py`). All SQL stays strictly inside `backend/db/`.
  - `media/` — partial-hash fingerprinting, recursive scanner, `ffprobe`/`ffmpeg` processor (thumbnails, 5-frame picker, stitched WebM hover previews), and throttled background preview queue.
  - `player/` — multi-window detached `mpv.exe` launcher, global window-size persistence, managed `input.conf` bindings, and Windows named-pipe IPC progress tracker.
  - `system_dialogs.py` — native Windows folder picker dialog helper (subprocess `tkinter` with PowerShell `FolderBrowserDialog` fallback).
  - `api/` — thin FastAPI routers delegating to repositories and managers (including `/api/settings` and loopback-only `/api/system/pick-folder`).
- **Frontend (`frontend/`):** React + TypeScript + Vite with modular CSS.
  - `src/themes/` — semantic design tokens (`tokens.css`, `dark.css`, `light.css`, `registry.ts`) plus custom slim scrollbar tokens. Zero hardcoded colors, radii, or shadows outside `themes/`.
  - `src/api/` — typed API client layer (components never call `fetch()` directly).
  - `src/hooks/useSettings.tsx` — shared settings context persisted in SQLite (`app_settings`) and mirrored to `localStorage` for instant load.
  - `src/pages/` — `LibraryPicker` (startup home screen), `LibraryView`, and `SettingsPage`.
  - `src/components/` — collapsible `Sidebar`, focused cards with click-to-play and horizontal `⋯` menu, `FilterBar` with smooth column slider (`2`–`8`), `BulkActionBar`, docked `VideoDetailDrawer` & `HistoryDrawer` (no dark overlay), `ThumbnailPicker`, scan/preview status strips, and modular `settings/` section registry (`General`, `Appearance`, `Playback`, `Player (mpv)`).
- **Scripts (`scripts/`):** Windows launcher, windowless entry point, shutdown helper, and Desktop shortcut creator.

## Desktop App Installation, Data & Upgrades (Windows)

MyTube packages as a standalone per-user Windows NSIS installer (`MyTube_<version>_x64-setup.exe`) containing the Tauri desktop shell, frozen Python backend sidecar, and bundled `ffmpeg`, `ffprobe`, and `mpv`.

- **Install location (read-only app files):** `%LOCALAPPDATA%\MyTube` (no admin rights required; WebView2 runtime bootstraps silently if missing).
- **Unsigned build SmartScreen note:** Release installers are currently unsigned. On first run, Windows SmartScreen may show *"Windows protected your PC"* — click **More info → Run anyway** (you can also verify the installer's SHA-256 hash with `Get-FileHash <installer.exe> -Algorithm SHA256`).
- **User data directory (`%LOCALAPPDATA%\com.mytube.desktop`):** Cleanly separated from the install folder (also accessible via **Settings → General → Open Data Folder**):
  - `mytube.db` (plus `-wal`/`-shm` while running) — all libraries, folder paths, metadata, taxonomy, watch progress, and history.
  - `cache/` — generated thumbnails and H.264 `.mp4` hover previews.
  - `mpv/` — user `mpv` configuration (`mpv.conf`, `input.conf`, `scripts/` for custom OSCs like `ModernZ`/`uosc`); MyTube writes only its managed `mytube-input.conf` here.
  - `logs/` — sidecar logs (`mytube-sidecar.log`).
  - `backups/` — automatic WAL-safe pre-migration SQLite backups (`mytube-v<old>-<timestamp>.db`, newest 5 kept) created before any schema upgrade.
  - `window-state.json` — persisted desktop window bounds.
- **System tray, single instance & Windows startup:**
  - Closing the window minimizes MyTube to the system tray by default (**Settings → General → Minimize to system tray when closing window**); use **Quit** in the header or tray menu to stop the backend cleanly.
  - Launching MyTube while already running focuses the existing window.
  - Enabling **Settings → General → Start MyTube on Windows startup** registers `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\MyTube` with `--minimized` so MyTube starts quietly in the tray.
- **Upgrading:** Running a newer installer stops any running MyTube processes and, if `%LOCALAPPDATA%\com.mytube.desktop\mytube.db` exists, prompts you to **Keep & migrate existing libraries/data (Recommended)** or perform a **Fresh install** (requiring explicit confirmation; only deletes MyTube app data — your video files on disk are **never** touched).
- **Uninstalling:** Stops running MyTube processes, removes `%LOCALAPPDATA%\MyTube`, shortcuts, and the `HKCU\...\Run\MyTube` startup entry. By default, user data in `%LOCALAPPDATA%\com.mytube.desktop` (`mytube.db`, `mpv/`, `backups/`) is preserved unless you explicitly check **Delete app data** during uninstall.

### Building a Windows Release Installer

With `.venv`, `frontend`, and `./bin/` (`ffmpeg.exe`, `ffprobe.exe`, `mpv/mpv.exe`) set up:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\build_release.ps1
```

Optional flags `-SkipFrontend` and `-SkipBackend` speed up iterative packaging. The script validates `./bin/`, builds `frontend/dist`, freezes the `--onedir` Python sidecar, stages resources into gitignored `src-tauri/resources/` (excluding any personal `bin/mpv/portable_config/`), builds a solid-LZMA NSIS installer under `src-tauri\target\release\bundle\nsis\`, and prints its path, size, and SHA-256 hash.

## Setup (Development)

1. **Backend virtual environment:**
   ```powershell
   py -3 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
   ```
2. **Frontend build:**
   ```powershell
   npm --prefix frontend install
   npm --prefix frontend run build
   ```
3. **Portable binaries (`./bin/`, gitignored):**
   MyTube still launches and browses cleanly if binaries are missing, showing a dismissible setup banner. For scanning, thumbnails, previews, and playback, place:
   - `./bin/ffmpeg.exe` and `./bin/ffprobe.exe` (static essentials build, e.g. `gyan.dev/ffmpeg/builds`)
   - `./bin/mpv/mpv.exe` (extracted from `shinchiro/mpv-winbuild-cmake` with helper files intact; `./bin/mpv.exe` is also recognized as a fallback)

   See [`bin/README.txt`](bin/README.txt) for details.

## Launching & Desktop Shortcut

- **Windowless launcher (recommended):** Double-click `scripts\launch.pyw` (or run `.\.venv\Scripts\pythonw.exe scripts\launch.pyw`).
  - Starts the FastAPI backend via `.\.venv\Scripts\python.exe -m backend.server` with no console window (logs go to `mytube-server.log`, gitignored).
  - Waits for `http://127.0.0.1:8765/api/health`.
  - Opens MyTube in app-mode (`msedge.exe` or `chrome.exe` `--app=...`), falling back to the default browser.
  - If MyTube is already running on `127.0.0.1:8765`, reuses the existing server and opens the UI instead of conflicting on the port.
- **CLI launcher:**
  ```powershell
  .\.venv\Scripts\python.exe scripts\launcher.py           # start/reuse and open UI
  .\.venv\Scripts\python.exe scripts\launcher.py --status  # check health
  .\.venv\Scripts\python.exe scripts\launcher.py --stop    # stop cleanly
  ```
- **Stop helper script:**
  ```powershell
  .\scripts\stop_mytube.ps1
  ```
  You can also stop the server from the **Quit** button in the top-right header.
- **Optional Desktop shortcut** (never auto-run by setup/tests; safe to re-run):
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\create_desktop_shortcut.ps1
  ```
  Creates `MyTube.lnk` on your Desktop pointing to `scripts\launch.pyw` with `frontend\public\favicon.ico`.

## Player Ergonomics & Optional OSC (`mpv`)

- **Global window size memory:** MyTube remembers the last resized `mpv` window size globally in `app_settings` (default `960x540`, with `--autofit-larger=85%x85%` so 4K videos never open oversized). Fullscreen, maximized, and minimized states are ignored. Toggle or reset this under **Settings → Player (mpv)**.
- **Double-click to pause/play:** Enabled by default. MyTube passes a managed `.cache/mpv/input.conf` file with:
  ```text
  MBTN_LEFT_DBL cycle pause
  WHEEL_UP add volume 5
  WHEEL_DOWN add volume -5
  ```
- **Optional YouTube-style OSC (`ModernZ` / `uosc`):** MyTube leaves `./bin/mpv/portable_config/` untouched (gitignored via `bin/mpv/`). To install a modern on-screen controller, place scripts and configs inside `./bin/mpv/portable_config/scripts/` (e.g., [ModernZ](https://github.com/Samillion/ModernZ) or [uosc](https://github.com/tomasklaen/uosc)) and set `osc=no` in `./bin/mpv/portable_config/mpv.conf` as instructed by the script's README.

## Settings & Themes

Open **Settings** from the left sidebar to configure:
- **General:** Read-only guarantee, portable binary status, and reset all settings.
- **Appearance:** Theme (`dark` / `light`, also toggleable in the sidebar footer), Grid Columns (`2`–`8`), and sidebar collapsed state.
- **Playback:** Default click playback action (`From start` or `Resume from last position`). Card clicks launch `mpv` directly; use the card's horizontal `⋯` menu for **Details & Edit**, **Play from start**, **Resume**, or **Select**.
- **Player (mpv):** Global window size memory, width/height override, and double-click pause toggle.

To add a custom settings section later, add a focused component in `frontend/src/components/settings/` and register it in `frontend/src/components/settings/registry.ts` (and register any new backend keys/validators in `backend/db/settings_repo.py`).

The default theme is `dark`. To add a custom theme:
1. Copy `frontend/src/themes/dark.css` to a new file (e.g. `nord.css`) with `[data-theme="nord"]`.
2. Import it in `frontend/src/main.tsx`.
3. Register it in `frontend/src/themes/registry.ts`.

## Backup & Restore

- **Automatic pre-migration backups:** Before applying any SQLite schema upgrade, MyTube creates an atomic WAL-safe backup under `<data_dir>/backups/mytube-v<old>-<timestamp>.db` (retaining the newest 5).
- **Manual backup:** Quit MyTube first (header/tray **Quit**, or `.\scripts\stop_mytube.ps1` in dev mode), then copy `mytube.db` (and any `-wal`/`-shm` files if present) from `%LOCALAPPDATA%\com.mytube.desktop\` (installed app) or the repo root (dev mode). This file contains all Libraries, folders, cached metadata, tags, people, channels, categories, watch progress, and view history.
- **Restore:** Quit MyTube, replace `mytube.db` with your backup copy, and relaunch.
- **Cache (`cache/` or dev `.cache/`):** Safe to omit from backups or delete while MyTube is stopped. Phase 1 thumbnails regenerate on rescan, and Phase 2 hover previews regenerate from the background queue (note: custom picked thumbnail frames are stored in `cache/<library_id>/thumbs/`, so back up the cache folder too if you want to preserve manual thumbnail overrides).

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest -v backend\tests
npm --prefix frontend run build
```
