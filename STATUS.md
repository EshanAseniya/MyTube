# STATUS.md — MyTube

## Current Progress
- **Completed Layer:** Layer 0 — Repo Skeleton, Config & Portable Binary Setup
- **Next Layer:** Layer 1 — SQLite Schema & Library CRUD + Library Picker UI

## Portable Binary Status
- `./bin/ffmpeg.exe`: present (110.6 MB) — detected by `/api/health`
- `./bin/ffprobe.exe`: present (110.4 MB) — detected by `/api/health`
- `./bin/mpv/mpv.exe`: present (126.6 MB, helper files intact in `./bin/mpv/`) — detected by `/api/health`
- **Pending live smoke tests:** `ffprobe`/thumbnail (Layer 2), WebM hover preview stitch (Layer 5), 2-window `mpv` playback & IPC resume (Layer 6).

## Verification Commands & Results
- Backend unit tests: `.\.venv\Scripts\python.exe -m pytest -v backend\tests` → 4 passed (empty bin, populated bin, mpv fallback, real bin)
- Live backend probe: `uvicorn backend.app:app --host 127.0.0.1 --port 8765` → `GET /api/health` 200 OK (all 3 binaries ready), `GET /` 200 OK
- Frontend typecheck + build: `npm --prefix frontend run build` → passed (`tsc --noEmit && vite build`)
- Hardcoded color check outside `frontend/src/themes/` → 0 matches

## Notes & Known Issues
- Inside the sandbox, `py -3` does not locate the installed Python 3.13; `.venv` was created directly with `python -m venv .venv` (Python 3.13.3). Use `.\.venv\Scripts\python.exe` for backend commands.
- `pytest` emits one non-blocking `StarletteDeprecationWarning` about `httpx` vs `httpx2` in `fastapi.testclient`.
- `npm --prefix frontend install` printed an `allowScripts` notice for `esbuild@0.25.12`, though `vite build` succeeded cleanly.
- `bin/*.exe`, `bin/mpv/`, `bin/*.dll`, `bin/*.bat`, and `bin/*.com` are gitignored; existing user binaries in `./bin/` were left untouched.
