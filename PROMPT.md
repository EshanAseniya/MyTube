# PROMPT.md — MyTube (Local Library-First Desktop Video Manager)

## Goal
Build **MyTube**, a fast, local, YouTube-style desktop video manager for Windows that organizes low thousands of mixed-format videos (`.mp4`, `.mkv`, `.ts`, `.avi`, `.mov`, `.webm`, etc.) inside **strictly isolated Libraries**. The app opens to a clean Library Picker (zero videos shown at launch), loads grids instantaneously from a local SQLite cache, supports rich tagging/filtering/bulk-editing, shows smooth stitched WebM hover previews, and launches unlimited detached native playback windows via portable `mpv` with view history and resume tracking.

---

## Features

### 1. Isolated Libraries & Startup Screen
- **Home screen = Library Picker:** Opens directly to a grid/list of user-created Libraries (no videos visible until a Library is selected).
- **Unlimited Libraries:** Create, rename, edit folders, or delete Libraries (e.g., `Films`, `Gaming`, etc.). Each Library maps to one or more root folders on disk.
- **Strict isolation:** Root folders, videos, tags, people, channels/networks, categories, view history, and watch progress are all scoped to `library_id` and never leak across Libraries.

### 2. Fast Scanning, Caching & Fingerprint Relinking
- Recursively scans a Library's root folders for video files (strictly **read-only** on user video folders).
- Extracts duration, resolution, video/audio codec, file size, and `mtime` via `ffprobe` and caches everything in SQLite (`FTS5` indexed for fast search).
- **Partial-file fingerprint:** Hash first 64 KB + last 64 KB + file size so files moved or renamed outside the app automatically re-link to their existing metadata, tags, people, and history on rescan.
- Incremental rescans detect new, moved, and missing files (flag missing files cleanly without destroying metadata immediately).
- **Optional folder-name auto-seeding:** Per-Library toggle during scan to auto-fill `Channel` or `Category` from a video's immediate parent folder name if currently empty.

### 3. Cached Thumbnails, Stitched Hover Previews & Picker
- **Two-phase media pipeline:**
  - *Phase 1 (fast):* Extract a smart non-black thumbnail (`ffmpeg` `thumbnail` filter) into `.cache/<library_id>/thumbs/` so videos appear immediately.
  - *Phase 2 (background queue):* Generate a muted 4–6s WebM hover preview loop stitched from evenly-spaced timestamps using fast input seeking (`-ss` before `-i`), saved to `.cache/<library_id>/previews/`. Queue must be throttled, pausable, resumable across restarts, and able to prioritize requested/visible cards.
- **Thumbnail picker:** From a video's detail panel, extract 5 evenly-spaced candidate frames on demand and let the user pick one to replace the cached thumbnail.

### 4. Taxonomy, Filtering, Grid Controls & Bulk Editing
- Per-video metadata (all library-scoped):
  - **Tags** (many-to-many)
  - **People / Name tags** (many-to-many)
  - **Channel / Network** (single per video, managed list per Library)
  - **Category** (single per video, managed list per Library)
- **Clickable pills:** Clicking any Tag, Person, Channel, or Category on a card or detail panel immediately filters the Library grid.
- **Filter & Sort bar:**
  - Instant text search (title, filename, tags, people, channel, category via SQLite FTS5).
  - Multi-select Tags and People with an explicit **AND / OR match toggle** (match all selected vs. match any selected).
  - Filter by Channel, Category, and Watch Status (`All`, `Unwatched`, `In Progress`, `Watched`).
  - Sort by: Recently Added, File Modified Date, Duration, Last Watched, Title, Random.
- **Grid resize slider:** Persistent slider controlling card size smoothly via a CSS custom property (`--card-min-width`).
- **Bulk-edit mode:** Toggle multi-select on the video grid (with Shift-click range select) to batch-edit selected videos:
  - Tags & People support **Add** (default), **Remove**, and **Replace** modes.
  - Batch-assign or clear **Channel** and **Category**.

### 5. Detached Multi-Window Player, Progress & View History
- Launches portable `mpv.exe` as detached OS windows—supports **multiple simultaneous video popups** with zero transcoding across `.mkv`, `.ts`, `.mp4`, `.avi`, HEVC, AV1, multi-audio, and subtitles.
- Connects to each `mpv` instance via Windows named pipe IPC (`--input-ipc-server=\\.\pipe\...`) to poll playback time/duration:
  - Saves resume timestamp (pass `--start=<sec>` on reopen; option to restart from 0).
  - Renders a YouTube-style progress bar along the bottom of each video card.
  - Logs sessions into a per-Library **View History** tab (sortable by most recent, filterable/clearable).

### 6. Theme System, Graceful Binary Notice & Desktop Launch
- **Centralized branding:** Define `APP_NAME = "MyTube"` once in config so the window title, UI header, and shortcut stay consistent and easy to rename.
- **Default dark theme, swappable by design:** Zero hardcoded colors, radii, or shadows in components. All visual values live in semantic CSS tokens (`frontend/src/themes/dark.css` activated via `data-theme="dark"`). Adding a new theme later only requires adding one token file and registering its name.
- **Graceful missing-binary UX:** If `ffmpeg.exe`, `ffprobe.exe`, or `mpv.exe` are not yet placed in `./bin/`, MyTube must still launch and browse cleanly, displaying a dismissible setup banner listing which binaries are missing and where to drop them.
- **Double-click desktop launch:** `launch.pyw` (runs via Windows `pyw.exe`, no console window) starts the FastAPI backend on a local port, serves the built frontend, opens a chromeless desktop window (`msedge --app=http://127.0.0.1:<port>`, falling back to the default browser), and exits cleanly when closed.
- **Optional shortcut creator:** Provide `scripts/create-shortcut.ps1` (never auto-run) that creates a `MyTube.lnk` Desktop shortcut pointing to `launch.pyw` so the user can double-click or pin it to the taskbar.

---

## Not Wanted
- **No modifications to user video files on disk** (no move, rename, delete, or transcode-in-place).
- **No Electron or Tauri/Rust** (keeps dependencies minimal and build layers small).
- **No live FFmpeg/HLS streaming or transcoding** (all playback goes through `mpv.exe`).
- **No OS background file-system watchers** (use explicit manual Rescan + optional scan-on-open).
- **No AI auto-tagging, face recognition, user accounts, LAN/mobile streaming, or video editing.**
- **No system-level changes** (no PATH edits, registry edits, global npm/pip installs, auto-downloaded binaries, or auto-created Desktop shortcuts without asking).

---

## Tech

### Stack
- **Backend:** Python (`py -3`) in local `.venv` using **FastAPI**, **Uvicorn**, **Pydantic v2**, and stdlib **sqlite3** (WAL mode + FTS5).
- **Frontend:** **React + TypeScript + Vite** (`node v24` / `npm v11`), plain modular CSS with semantic CSS custom properties (no heavy UI framework).

### Portable Binaries & Non-Blocking Build Policy
- The user provides portable Windows binaries manually inside the gitignored `./bin/` directory (no system installs or PATH edits):
  - `./bin/ffmpeg.exe` and `./bin/ffprobe.exe` (from static essentials build, e.g. `gyan.dev/ffmpeg/builds`)
  - `./bin/mpv/mpv.exe` (extracted from `shinchiro/mpv-winbuild-cmake` release so helper files stay beside `mpv.exe`; resolver should also check `./bin/mpv.exe` as a fallback)
- **Non-blocking development:** The user may not drop these files into `./bin/` until later. Never stall, fail a build layer, or auto-download binaries when `./bin/` is empty.
  - Every layer touching `ffmpeg`/`ffprobe`/`mpv` must pass automated unit/integration tests using mocked subprocesses/pipes.
  - If the real `.exe` files are present, also run a live smoke test; if absent, record `"live binary smoke test pending"` in `STATUS.md` and proceed cleanly.

### Architecture & Blast-Radius Rules (Worker-Friendly)
Keep files small (target <= 200 lines), single-responsibility, and typed with explicit signatures so individual files can be safely handed to stateless single-file workers:
- **Backend layout (`backend/`):**
  - `config.py` — `APP_NAME = "MyTube"`, paths, binary resolver (`./bin/`), ports, settings loader.
  - `db/schema.py` — SQLite DDL, migrations, FTS5 setup.
  - `db/libraries_repo.py`, `db/videos_repo.py`, `db/taxonomy_repo.py`, `db/history_repo.py` — all SQL lives strictly in `db/*_repo.py`; routes never write SQL.
  - `media/interfaces.py` — `MediaProcessor` protocol/types.
  - `media/fingerprint.py` — partial 64 KB head/tail + size hash.
  - `media/scanner.py` — recursive folder walk + relink + optional folder-name seeding.
  - `media/ffmpeg_processor.py` — `ffprobe`, smart thumbnail, 5-frame picker, stitched WebM hover preview.
  - `media/preview_queue.py` — throttled background worker queue (pausable/resumable, priority bump).
  - `player/interfaces.py` — `PlayerAdapter` protocol/types.
  - `player/mpv_adapter.py` — spawn detached `mpv.exe` + Windows named pipe IPC tracker.
  - `api/routes_*.py` — thin FastAPI routers delegating to repos/services.
  - `app.py` — FastAPI app factory, CORS, static asset & `.cache` serving.
- **Frontend layout (`frontend/src/`):**
  - `themes/tokens.css`, `themes/dark.css` — all colors, spacing, radii, shadows, and `--card-min-width`.
  - `api/client.ts` + `api/*.ts` — single typed API layer (components never call `fetch()` directly).
  - `types/models.ts` — shared TypeScript interfaces matching backend schemas.
  - `pages/LibraryPicker.tsx`, `pages/LibraryView.tsx`, `pages/HistoryView.tsx`
  - `components/` — small focused components (`BinaryStatusBanner.tsx`, `VideoCard.tsx`, `FilterBar.tsx`, `BulkActionBar.tsx`, `VideoDetailDrawer.tsx`, `ThumbnailPicker.tsx`, `GridSizeSlider.tsx`, `LibraryModal.tsx`, `ScanStatusBar.tsx`).

### Resume & Workflow Convention
- Maintain `STATUS.md` at the repo root tracking: current completed layer, next layer, binary status / pending live checks, known issues, and exact verification commands.
- End every build layer with: (1) its check passing, (2) `STATUS.md` updated, and (3) a clean git commit.

---

## Build Order

### Layer 0 — Repo Skeleton, Config & Portable Binary Setup
- Initialize `MyTube` repo structure (`backend/`, `frontend/`, `scripts/`, `bin/README.txt`, `.gitignore` ignoring `bin/*.exe`, `bin/mpv/`, `.cache/`, `.venv/`, `*.db`), local Python `.venv`, `config.py` (`APP_NAME = "MyTube"` + binary resolver), and `GET /api/health` returning app name + per-binary availability (`ffmpeg`, `ffprobe`, `mpv`).
- Scaffold Vite + React + TypeScript frontend titled `MyTube` with `themes/tokens.css`, `themes/dark.css` (zero hardcoded colors), and `BinaryStatusBanner.tsx`.
- **Check:** `py -3` backend starts and `/api/health` returns accurate JSON whether `./bin/` is empty or populated; `npm run build` succeeds; `git commit` + update `STATUS.md`.

### Layer 1 — SQLite Schema & Library CRUD + Library Picker UI
- Implement `db/schema.py` (all tables scoped by `library_id`, including `libraries`, `library_folders`, `videos`, `tags`, `people`, `channels`, `categories`, join tables, `view_history`, and FTS5 table) and `db/libraries_repo.py`.
- Implement `/api/libraries` CRUD endpoints and the startup **Library Picker** screen (create/edit/delete Libraries and assign multiple root folders; zero videos shown on home).
- **Check:** Create two Libraries (`Films`, `Gaming`), reload app, verify both persist in SQLite and open into empty Library views; `git commit` + update `STATUS.md`.

### Layer 2 — Scanner, Partial-Hash Fingerprint & Phase 1 Thumbnails
- Implement `media/fingerprint.py`, `media/ffmpeg_processor.py` (`ffprobe` + smart thumbnail; return clean structured error if binary missing), and `media/scanner.py` (recursive scan, relink moved/renamed files by fingerprint, optional folder-name auto-seeding, mark missing files).
- Add scan trigger + status endpoints (`POST /api/libraries/{id}/scan`, `GET /api/libraries/{id}/scan/status`) and `ScanStatusBar.tsx` + initial `VideoCard.tsx` grid.
- **Check:** Automated tests verify scanning, fingerprint relinking on moved/renamed files, missing-file flagging, and folder auto-seeding using a mocked `MediaProcessor` (plus live `ffprobe`/thumbnail test if `./bin/ffmpeg.exe` & `ffprobe.exe` are present); `git commit` + update `STATUS.md`.

### Layer 3 — Taxonomy, Detail Drawer, Thumbnail Picker & Filtering
- Implement `db/taxonomy_repo.py`, `db/videos_repo.py` query builder (FTS5 search, **AND / OR** toggle for Tags & People, Channel/Category/Watch-Status filters, sorting), and taxonomy CRUD endpoints.
- Build `FilterBar.tsx`, `GridSizeSlider.tsx` (persisted `--card-min-width`), clickable card pills, `VideoDetailDrawer.tsx`, and `ThumbnailPicker.tsx` (5 candidate frames).
- **Check:** Verify strict tag/person/channel/category isolation between two Libraries, clickable pill filtering, AND vs. OR query accuracy, grid slider persistence, and thumbnail override flow (mocked if `ffmpeg.exe` absent); `git commit` + update `STATUS.md`.

### Layer 4 — Bulk-Edit Mode
- Add batch mutation endpoint (`POST /api/libraries/{id}/videos/bulk`) supporting **Add / Remove / Replace** for Tags and People, plus set/clear Channel and Category.
- Build multi-select grid state (checkboxes + Shift-range select) and `BulkActionBar.tsx`.
- **Check:** Automated + UI check on 3+ selected videos confirming Add keeps existing tags, Remove strips only targeted tags, and Replace overwrites cleanly without affecting unselected videos; `git commit` + update `STATUS.md`.

### Layer 5 — Phase 2 Background WebM Hover Previews
- Implement stitched 4–6s muted WebM generator (fast `-ss` input seeking) in `ffmpeg_processor.py` and throttled, resumable `media/preview_queue.py` with pause/resume and visible-card priority bump endpoints.
- Wire hover playback in `VideoCard.tsx` (graceful fallback to static thumbnail until preview is ready or if `ffmpeg.exe` is absent; zero layout shift).
- **Check:** Automated tests verify queue throttling, pause/resume across simulated restart, and priority bump (plus live WebM stitch smoke test if `./bin/ffmpeg.exe` is present); `git commit` + update `STATUS.md`.

### Layer 6 — Multi-Window `mpv` Player, IPC Progress & View History
- Implement `player/interfaces.py`, `player/mpv_adapter.py` (detached `mpv.exe` spawn + Windows named pipe IPC polling + clean error response if `mpv.exe` missing), and `db/history_repo.py`.
- Add play/resume endpoints, card watch-progress bars, watch-status filtering, and per-Library `HistoryView.tsx`.
- **Check:** Automated tests verify multi-instance session tracking, resume timestamp persistence, progress bar calculation, and per-Library history isolation via a mocked `PlayerAdapter` (plus live 2-window `mpv` playback & resume test if `./bin/mpv/mpv.exe` is present); `git commit` + update `STATUS.md`.

### Layer 7 — Desktop Launcher, Shortcut Script & Polish
- Build `launch.pyw` (starts backend serving built `frontend/dist`, opens chromeless `msedge --app=http://127.0.0.1:<port>` titled `MyTube`, shuts down cleanly on exit) and optional `scripts/create-shortcut.ps1` (creates `MyTube.lnk` on Desktop when user chooses to run it).
- Verify zero hardcoded hex/rgb values exist outside `frontend/src/themes/`.
- **Check:** Double-clicking `launch.pyw` opens the standalone dark-themed `MyTube` window with no console flash, loads a seeded 1,000+ video test DB smoothly, and closes cleanly with no orphan Python processes; `git commit` + update `STATUS.md`.

---

## Done When
- Opening **MyTube** via `launch.pyw` (or its optional Desktop shortcut) launches a standalone dark-themed desktop window directly to the **Library Picker** with zero videos visible.
- Multiple Libraries can be created and managed, with complete isolation of folders, tags, people, channels, categories, and view history.
- Scanning mixed-format libraries (`.mp4`, `.mkv`, `.ts`, `.avi`, long movies, game clips) caches metadata, thumbnails, and stitched WebM hover previews so subsequent opens load near-instantly from SQLite, and moved/renamed files retain their metadata via partial-hash relinking.
- Filtering (search, clickable pills, AND/OR tags/people, channel, category, watch status, sort), grid resizing, thumbnail picking, and bulk editing (Add/Remove/Replace) all work smoothly.
- Multiple videos can play simultaneously in detached `mpv` windows while tracking resume position, card progress bars, and per-Library view history—and if binaries aren't in `./bin/` yet, MyTube degrades gracefully with a clear setup banner rather than crashing.
- All colors/theme tokens are isolated under `frontend/src/themes/`, backend/frontend seams stay small and modular, and zero user video files or system settings are altered.