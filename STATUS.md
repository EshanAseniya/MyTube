# STATUS.md — MyTube

## Current Progress
- **Completed Layer:** Layer 2 — Scanner, Partial-Hash Fingerprint & Phase 1 Thumbnails
- **Next Layer:** Layer 3 — Taxonomy, Detail Drawer, Thumbnail Picker & Filtering

## Portable Binary Status
- `./bin/ffmpeg.exe`: present (110.6 MB) — detected by `/api/health`, live thumbnail smoke test **passed** (Layer 2)
- `./bin/ffprobe.exe`: present (110.4 MB) — detected by `/api/health`, live probe smoke test **passed** (Layer 2)
- `./bin/mpv/mpv.exe`: present (126.6 MB, helper files intact in `./bin/mpv/`) — detected by `/api/health`
- **Pending live smoke tests:** WebM hover preview stitch (Layer 5), 2-window `mpv` playback & IPC resume (Layer 6).

## Verification Commands & Results
- Backend unit + live tests: `.\.venv\Scripts\python.exe -m pytest -v backend\tests` → 20 passed (Layer 0–1 tests plus fingerprint tests, mocked scanner tests covering extensions, isolation, FTS5 sync, fingerprint relinking, duplicate copies, missing-file flagging, offline root protection, folder auto-seeding, scan API & graceful missing binaries, and live `ffprobe` + thumbnail + read-only scan smoke test against a synthetic clip in temp dir)
- Scanner targeted re-run (after removing unused `os` import): `.\.venv\Scripts\python.exe -m pytest -v backend\tests\test_scanner.py` → passed
- Frontend typecheck + build: `npm --prefix frontend run build` → passed (`tsc --noEmit && vite build`)
- Hardcoded theme token check outside `frontend/src/themes/` → 0 hardcoded hex, `rgb`/`rgba`, `hsl`/`hsla`, `border-radius`, or `box-shadow` values
- SQL isolation check outside `backend/db/` and `backend/tests/` → 0 matches

## Layer 2 Notes
- `backend/media/fingerprint.py` computes read-only SHA-256 partial fingerprints from file size + first 64 KiB + last 64 KiB.
- `backend/media/interfaces.py` defines `MediaProcessor` protocol, `ProbeResult`, and `ThumbnailResult`.
- `backend/media/ffmpeg_processor.py` wraps `./bin/ffprobe.exe` and `./bin/ffmpeg.exe` (Phase 1 smart `thumbnail` filter, atomic temp write into `.cache/<library_id>/thumbs/`, structured `binary_missing` errors when binaries are absent).
- `backend/db/videos_repo.py` keeps all video/scanner/auto-seed/FTS5 SQL inside `backend/db/`.
- `backend/media/scanner.py` performs strictly read-only recursive scanning, incremental skip of unchanged files, one-to-one partial-hash fingerprint relinking (preserving metadata, tags, progress, and view history), missing-file flagging without metadata loss (with offline root-folder protection), optional parent-folder auto-seeding for empty `channel`/`category`, deduplicated `binary_missing` warnings, and threaded `ScanManager`.
- `backend/api/routes_scan.py` exposes `POST /api/libraries/{id}/scan` (202), `GET /api/libraries/{id}/scan/status`, and `GET /api/libraries/{id}/videos`; `backend/app.py` always creates/mounts `/cache` so freshly generated thumbnails load immediately.
- Frontend adds `frontend/src/api/videos.ts`, `ScanStatusBar.tsx`, `VideoCard.tsx`, and updates `LibraryView.tsx` (loads cached videos, polls scan status, renders responsive `--card-min-width` grid) and `App.tsx` (refreshes library counts after scans).

## Known Issues
- Inside the sandbox, `py -3` does not locate the installed Python 3.13; use `.\.venv\Scripts\python.exe` for backend commands.
- `pytest` emits one non-blocking `StarletteDeprecationWarning` about `httpx` vs `httpx2` in `fastapi.testclient`.
- `npm --prefix frontend install` previously printed an `allowScripts` notice for `esbuild@0.25.12`, though `vite build` succeeds cleanly.
- `bin/*.exe`, `bin/mpv/`, `bin/*.dll`, `bin/*.bat`, and `bin/*.com` are gitignored; existing user binaries in `./bin/` were left untouched.
