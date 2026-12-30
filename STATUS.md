# STATUS.md — MyTube

## Current Progress
- **Completed Layer:** Layer 1 — SQLite Schema & Library CRUD + Library Picker UI
- **Next Layer:** Layer 2 — Scanner, Partial-Hash Fingerprint & Phase 1 Thumbnails

## Portable Binary Status
- `./bin/ffmpeg.exe`: present (110.6 MB) — detected by `/api/health`
- `./bin/ffprobe.exe`: present (110.4 MB) — detected by `/api/health`
- `./bin/mpv/mpv.exe`: present (126.6 MB, helper files intact in `./bin/mpv/`) — detected by `/api/health`
- **Pending live smoke tests:** `ffprobe`/thumbnail (Layer 2), WebM hover preview stitch (Layer 5), 2-window `mpv` playback & IPC resume (Layer 6).

## Verification Commands & Results
- Backend unit tests: `.\.venv\Scripts\python.exe -m pytest -v backend\tests` → 10 passed (schema & `library_id` isolation, cross-library FK rejection, FTS5 scoping & cascade delete, health binary checks, libraries CRUD & restart persistence)
- Live backend restart probe: `uvicorn backend.app:app --host 127.0.0.1 --port 8769` with temp SQLite DB → created `Films` & `Gaming` (201), restarted server, `GET /api/libraries` returned `['Films', 'Gaming']` (200), `GET /` returned 200
- Frontend typecheck + build: `npm --prefix frontend run build` → passed (`tsc --noEmit && vite build`)
- Hardcoded theme token check outside `frontend/src/themes/` → 0 matches (hex, `rgb`/`rgba`, `hsl`/`hsla`, `border-radius`, `box-shadow`)
- SQL isolation check outside `backend/db/` and `backend/tests/` → 0 matches

## Layer 1 Notes
- `backend/db/schema.py` creates SQLite 3.49 schema (WAL mode, `foreign_keys = ON`, `user_version = 1`) with `libraries`, `library_folders`, `channels`, `categories`, `tags`, `people`, `videos`, `video_tags`, `video_people`, `view_history`, and `videos_fts` (FTS5), all scoped by `library_id` with composite foreign keys and cleanup triggers (`BEFORE DELETE` for nullable `folder_id`/`channel_id`/`category_id` and `AFTER DELETE` for `videos_fts`).
- `backend/db/libraries_repo.py` handles all library SQL, Windows-friendly folder path normalization/deduplication, and preserves existing `library_folders.id` rows on updates.
- `backend/api/routes_libraries.py` exposes `GET/POST /api/libraries` and `GET/PATCH/DELETE /api/libraries/{library_id}` with no SQL in routes.
- Frontend opens directly to `LibraryPicker` (zero videos shown at launch), supports create/edit/delete via `LibraryModal` and in-app delete confirmation, and opens each library into an empty `LibraryView`.

## Known Issues
- Inside the sandbox, `py -3` does not locate the installed Python 3.13; use `.\.venv\Scripts\python.exe` for backend commands.
- `pytest` emits one non-blocking `StarletteDeprecationWarning` about `httpx` vs `httpx2` in `fastapi.testclient`.
- `npm --prefix frontend install` previously printed an `allowScripts` notice for `esbuild@0.25.12`, though `vite build` succeeds cleanly.
- `bin/*.exe`, `bin/mpv/`, `bin/*.dll`, `bin/*.bat`, and `bin/*.com` are gitignored; existing user binaries in `./bin/` were left untouched.
