# MyTube

MyTube is a local, library-first desktop video manager for Windows. It organizes mixed-format video folders (`.mp4`, `.mkv`, `.ts`, `.avi`, `.mov`, `.webm`, etc.) inside strictly isolated Libraries, caches metadata and thumbnails in SQLite (with FTS5 search), generates stitched muted WebM hover previews in the background, and launches unlimited detached native playback windows via portable `mpv`.

User video files are **never modified, moved, renamed, or deleted**.

## Architecture

- **Backend (`backend/`):** Python + FastAPI + Uvicorn + Pydantic v2 + stdlib `sqlite3` (WAL mode, FTS5).
  - `config.py` — centralized `APP_NAME = "MyTube"`, paths, and `./bin/` binary resolver.
  - `server.py` — Uvicorn server runner with graceful `POST /api/shutdown` support (loopback-only).
  - `db/` — schema, migrations, and repository modules (`libraries_repo.py`, `videos_repo.py`, `taxonomy_repo.py`, `history_repo.py`). All SQL stays strictly inside `backend/db/`.
  - `media/` — partial-hash fingerprinting, recursive scanner, `ffprobe`/`ffmpeg` processor (thumbnails, 5-frame picker, stitched WebM hover previews), and throttled background preview queue.
  - `player/` — multi-window detached `mpv.exe` launcher and Windows named-pipe IPC progress tracker.
  - `api/` — thin FastAPI routers delegating to repositories and managers.
- **Frontend (`frontend/`):** React + TypeScript + Vite with modular CSS.
  - `src/themes/` — semantic design tokens (`tokens.css`, `dark.css`, `light.css`, `registry.ts`). Zero hardcoded colors, radii, or shadows outside `themes/`.
  - `src/api/` — typed API client layer (components never call `fetch()` directly).
  - `src/pages/` — `LibraryPicker` (startup home screen) and `LibraryView`.
  - `src/components/` — focused cards, filter bar, bulk action bar, detail drawer, thumbnail picker, scan/preview status strips, and history drawer.
- **Scripts (`scripts/`):** Windows launcher, windowless entry point, shutdown helper, and Desktop shortcut creator.

## Setup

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

## Themes

The default theme is `dark`. Use the **Light theme / Dark theme** button in the header to toggle themes (persisted in `localStorage`). To add a custom theme:
1. Copy `frontend/src/themes/dark.css` to a new file (e.g. `nord.css`) with `[data-theme="nord"]`.
2. Import it in `frontend/src/main.tsx`.
3. Register it in `frontend/src/themes/registry.ts`.

## Backup & Restore

- **Backup:** Stop MyTube first (`.\scripts\stop_mytube.ps1` or header **Quit**), then copy `mytube.db` (and any `-wal`/`-shm` files if present) to your backup location. This file contains all Libraries, folders, cached metadata, tags, people, channels, categories, watch progress, and view history.
- **Restore:** Stop MyTube, replace `mytube.db` with your backup copy, and relaunch.
- **Cache (`.cache/`):** Safe to omit from backups or delete while MyTube is stopped. Phase 1 thumbnails regenerate on rescan, and Phase 2 WebM hover previews regenerate from the background queue (note: custom picked thumbnail frames are stored in `.cache/<library_id>/thumbs/`, so back up `.cache/` too if you want to preserve manual thumbnail overrides).

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest -v backend\tests
npm --prefix frontend run build
```
