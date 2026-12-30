# STATUS.md — MyTube

## Current Progress
- **Completed Layer:** Layer 4 — Bulk Selection & Bulk Editing
- **Next Layer:** Layer 5 — Phase 2 Background WebM Hover Previews

## Portable Binary Status
- `./bin/ffmpeg.exe`: present (110.6 MB) — detected by `/api/health`, live thumbnail smoke test **passed** (Layer 2), live 5-frame candidate extraction & thumbnail override smoke test **passed** (Layer 3)
- `./bin/ffprobe.exe`: present (110.4 MB) — detected by `/api/health`, live probe smoke test **passed** (Layer 2)
- `./bin/mpv/mpv.exe`: present (126.6 MB, helper files intact in `./bin/mpv/`) — detected by `/api/health`
- **Pending live smoke tests:** WebM hover preview stitch (Layer 5), 2-window `mpv` playback & IPC resume (Layer 6).

## Verification Commands & Results
- Backend unit + live tests: `.\.venv\Scripts\python.exe -m pytest -v backend\tests` → **29 passed**, 0 skipped, 1 non-blocking warning (includes Layer 0–3 tests plus Layer 4 bulk Add/Remove/Replace semantics, single-field Set/Clear, FTS5 updates after bulk edits, empty/invalid payload rejection, and strict two-library isolation + atomic rollback)
- Frontend typecheck + build: `npm --prefix frontend run build` → passed (`tsc --noEmit && vite build`)
- Hardcoded theme token check outside `frontend/src/themes/` → 0 hardcoded hex, `rgb`/`rgba`, `hsl`/`hsla`, raw `border-radius`, or raw `box-shadow` values
- SQL isolation check outside `backend/db/` and `backend/tests/` → 0 matches

## Layer 4 Notes
- `backend/db/videos_repo.py` adds `BulkTaxonomyOp` and `bulk_update_videos` inside a single explicit SQLite transaction (`BEGIN IMMEDIATE` with rollback on any error), verifying every `video_id` and taxonomy ID belongs to `library_id` in chunks (for large selections), supporting `add`/`remove`/`replace` for Tags & People plus Set/Clear for Channel & Category and Set for Watch Status, and re-syncing `videos_fts` for every affected video.
- `backend/api/routes_videos.py` adds `POST /api/libraries/{library_id}/videos/bulk` with Pydantic validation, explicit `model_fields_set` handling for Clear (`null` on channel/category), clean 400/404/422 errors, and returns `{ updated_count, videos }`.
- `frontend/src/types/models.ts` and `frontend/src/api/videos.ts` add typed bulk payload/response models and `bulkUpdateVideos`.
- `frontend/src/components/VideoCard.tsx` / `.css` add hover/focus/selection-mode corner checkboxes, selected styling via theme tokens, Ctrl/Meta/Shift-click multi & range select, and move the `Missing` badge to bottom-left to avoid overlapping the checkbox; normal clicks open the Detail Drawer and pill clicks filter when not in selection mode.
- `frontend/src/components/BulkActionBar.tsx` / `.css` provide a sticky, theme-token-only bar with selection count, `Select All Filtered`, `Clear Selection`, collapsible edit fields, `No change`/`Add`/`Remove`/`Replace` modes for Tags & People, Set/Clear for Channel & Category, Set for Watch Status, and inline creation of new taxonomy items.
- `frontend/src/pages/LibraryView.tsx` / `.css` wire explicit `Select` toggle, Escape exit, Shift-click range selection, selection pruning when visible rows change, and instant grid/taxonomy refresh after applying bulk edits.

## Layer 3 Notes
- `backend/db/schema.py` bumps `SCHEMA_VERSION = 2` and adds `thumb_version INTEGER NOT NULL DEFAULT 1` to `videos` with automatic migration from v1 databases.
- `backend/db/taxonomy_repo.py` keeps all library-scoped CRUD SQL for `tags`, `people`, `channels`, and `categories` inside `backend/db/`, syncing `videos_fts` on rename and delete.
- `backend/db/videos_repo.py` adds `VideoQuery` (safe FTS5 prefix search with punctuation fallback, deduplicated AND/OR multi-select Tags & People, Channel/Category/Watch-Status filters, and all 6 sort modes including seeded/unseeded random), batched taxonomy hydration (no N+1), `get_video`, `update_video_metadata` (strict cross-library ref validation + FTS5 sync), and monotonic `thumb_version` bumping on `set_video_thumb_path`.
- `backend/media/interfaces.py` and `backend/media/ffmpeg_processor.py` add `extract_thumbnail_candidates` (5 evenly-spaced read-only candidate frames with atomic temp writes and EOF retry).
- `backend/api/routes_taxonomy.py` exposes `/api/libraries/{id}/taxonomy` CRUD; `backend/api/routes_videos.py` exposes filtered `GET /videos`, `GET /videos/{vid}`, `PATCH /videos/{vid}`, `POST /videos/{vid}/thumbnail/candidates`, and `POST /videos/{vid}/thumbnail/select` (returning cache-busted `/cache/...?v={thumb_version}` URLs); `backend/api/routes_scan.py` keeps only scan endpoints.
- Frontend adds theme tokens (`--drawer-width`, semantic pill & subtle accent tokens), `frontend/src/api/taxonomy.ts`, updated `frontend/src/api/videos.ts`, `GridSizeSlider.tsx` (`localStorage`-persisted `--card-min-width`), `FilterBar.tsx` (search, dropdowns, AND/OR toggle, chip toggles, 6 sorts + Shuffle), `ThumbnailPicker.tsx` (5-frame extraction + cache-busted override), `VideoDetailDrawer.tsx` (editable title, status, channel/category/tags/people assign + create, clickable filter pills, embedded `ThumbnailPicker`), clickable pills on `VideoCard.tsx`, and updated `LibraryView.tsx`.

## Known Issues
- Inside the sandbox, `py -3` does not locate the installed Python 3.13; use `.\.venv\Scripts\python.exe` for backend commands.
- `pytest` emits one non-blocking `StarletteDeprecationWarning` about `httpx` vs `httpx2` in `fastapi.testclient`.
- `npm --prefix frontend install` previously printed an `allowScripts` notice for `esbuild@0.25.12`, though `vite build` succeeds cleanly.
- `bin/*.exe`, `bin/mpv/`, `bin/*.dll`, `bin/*.bat`, and `bin/*.com` are gitignored; existing user binaries in `./bin/` were left untouched.
