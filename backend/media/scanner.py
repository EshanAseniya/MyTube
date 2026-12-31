from __future__ import annotations

import os
import threading
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal

from backend.db.libraries_repo import LibraryFolderRecord, get_library
from backend.db.videos_repo import (
    VideoScanState,
    insert_scanned_video,
    load_library_scan_states,
    relink_video,
    seed_video_taxonomy_if_empty,
    set_video_thumb_path,
    set_videos_missing_flag,
    update_video_on_rescan,
)
from backend.media.fingerprint import compute_fingerprint
from backend.media.interfaces import MediaProcessor

VIDEO_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".mp4",
        ".mkv",
        ".ts",
        ".avi",
        ".mov",
        ".webm",
        ".m4v",
        ".wmv",
        ".flv",
        ".mpg",
        ".mpeg",
        ".mts",
        ".m2ts",
        ".vob",
        ".ogv",
        ".3gp",
    }
)

MAX_WARNINGS = 50
MTIME_TOLERANCE = 1e-3

ScanState = Literal["idle", "running", "completed", "failed"]


@dataclass(frozen=True)
class ScanStatus:
    library_id: int
    state: ScanState = "idle"
    phase: str = "idle"
    total_files: int = 0
    processed_files: int = 0
    added: int = 0
    updated: int = 0
    relinked: int = 0
    unchanged: int = 0
    missing: int = 0
    restored: int = 0
    thumbs_generated: int = 0
    current_file: str | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)
    error: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


@dataclass(frozen=True)
class DiscoveredFile:
    folder_id: int
    root_path: Path
    file_path: Path
    path_key: str
    file_size: int
    mtime: float


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _path_key(path: Path | str) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _parent_seed_name(file_path: Path, root_path: Path) -> str | None:
    parent = file_path.parent
    if _path_key(parent) == _path_key(root_path):
        return None
    name = parent.name.strip()
    return name if name else None


def _is_under_folder(file_path_str: str, folder_path: Path) -> bool:
    file_norm = _path_key(file_path_str)
    folder_norm = _path_key(folder_path)
    if file_norm == folder_norm:
        return True
    sep = os.sep
    prefix = folder_norm if folder_norm.endswith(sep) else folder_norm + sep
    return file_norm.startswith(prefix)


def _walk_folder(
    folder: LibraryFolderRecord,
    *,
    seen_keys: set[str],
    warnings: list[str],
) -> tuple[list[DiscoveredFile], bool]:
    root_path = Path(folder.path)
    if not root_path.is_dir():
        _add_warning(warnings, f"Root folder unavailable (skipped): {folder.path}")
        return [], False

    discovered: list[DiscoveredFile] = []
    for dirpath, dirnames, filenames in os.walk(root_path, followlinks=False):
        dirnames.sort(key=str.lower)
        for filename in sorted(filenames, key=str.lower):
            suffix = os.path.splitext(filename)[1].lower()
            if suffix not in VIDEO_EXTENSIONS:
                continue
            full_path = Path(dirpath) / filename
            key = _path_key(full_path)
            if key in seen_keys:
                continue
            try:
                stat = full_path.stat()
            except OSError as exc:
                _add_warning(warnings, f"Could not stat {full_path}: {exc}")
                continue
            seen_keys.add(key)
            discovered.append(
                DiscoveredFile(
                    folder_id=folder.id,
                    root_path=root_path,
                    file_path=full_path,
                    path_key=key,
                    file_size=int(stat.st_size),
                    mtime=float(stat.st_mtime),
                )
            )
    return discovered, True


def _add_warning(
    warnings: list[str],
    message: str,
    *,
    dedupe_set: set[str] | None = None,
) -> None:
    if dedupe_set is not None:
        if message in dedupe_set:
            return
        dedupe_set.add(message)
    if len(warnings) < MAX_WARNINGS:
        warnings.append(message)


def _ensure_thumbnail(
    *,
    db_path: Path,
    cache_dir: Path,
    processor: MediaProcessor,
    library_id: int,
    video_id: int,
    file_path: Path,
    duration: float | None,
    existing_thumb_path: str | None,
    warnings: list[str],
    seen_binary_warnings: set[str],
) -> bool:
    rel_path = existing_thumb_path or f"{library_id}/thumbs/{video_id}.jpg"
    full_thumb_path = cache_dir / Path(rel_path)
    if existing_thumb_path and full_thumb_path.is_file() and full_thumb_path.stat().st_size > 0:
        return False

    result = processor.generate_thumbnail(file_path, full_thumb_path, duration=duration)
    if result.ok:
        set_video_thumb_path(
            db_path,
            library_id=library_id,
            video_id=video_id,
            thumb_path=rel_path.replace("\\", "/"),
        )
        return True

    if result.error_code == "binary_missing":
        _add_warning(
            warnings,
            result.error_message or "ffmpeg binary not found",
            dedupe_set=seen_binary_warnings,
        )
    else:
        _add_warning(
            warnings,
            f"Thumbnail failed for {file_path.name}: {result.error_message}",
        )
    return False


def scan_library(
    *,
    db_path: Path,
    cache_dir: Path,
    library_id: int,
    processor: MediaProcessor,
    auto_seed_channel: bool | None = None,
    auto_seed_category: bool | None = None,
    on_progress: Callable[[ScanStatus], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> ScanStatus:
    """Recursively scan a library's root folders (strictly read-only).

    Handles incremental rescans, partial-hash fingerprint relinking,
    optional folder-name auto-seeding, missing-file flagging, and Phase 1
    thumbnail generation.
    """
    started_at = _now_iso()
    library = get_library(db_path, library_id)
    if library is None:
        return ScanStatus(
            library_id=library_id,
            state="failed",
            phase="error",
            error=f"Library {library_id} not found",
            started_at=started_at,
            finished_at=_now_iso(),
        )

    seed_channel = (
        library.auto_seed_channel if auto_seed_channel is None else auto_seed_channel
    )
    seed_category = (
        library.auto_seed_category if auto_seed_category is None else auto_seed_category
    )

    warnings: list[str] = []
    seen_binary_warnings: set[str] = set()
    status = ScanStatus(
        library_id=library_id,
        state="running",
        phase="discovering",
        started_at=started_at,
    )

    def emit(updated: ScanStatus) -> None:
        nonlocal status
        status = updated
        if on_progress is not None:
            on_progress(status)

    emit(status)

    seen_disk_keys: set[str] = set()
    discovered: list[DiscoveredFile] = []
    accessible_folders: list[LibraryFolderRecord] = []
    unavailable_folders: list[LibraryFolderRecord] = []

    for folder in library.folders:
        if cancel_event is not None and cancel_event.is_set():
            break
        found, accessible = _walk_folder(
            folder, seen_keys=seen_disk_keys, warnings=warnings
        )
        discovered.extend(found)
        if accessible:
            accessible_folders.append(folder)
        else:
            unavailable_folders.append(folder)

    existing_rows = load_library_scan_states(db_path, library_id)
    existing_by_key: dict[str, VideoScanState] = {
        _path_key(row.file_path): row for row in existing_rows
    }
    unmatched_by_fp: dict[str, list[VideoScanState]] = defaultdict(list)
    seen_video_ids: set[int] = set()

    emit(
        replace(
            status,
            phase="scanning",
            total_files=len(discovered),
            warnings=tuple(warnings),
        )
    )

    added = 0
    updated = 0
    relinked = 0
    unchanged = 0
    restored = 0
    thumbs_generated = 0
    processed = 0
    unmatched_files: list[DiscoveredFile] = []

    # Pass 1: exact path matches
    for item in discovered:
        if cancel_event is not None and cancel_event.is_set():
            cancelled_status = replace(
                status,
                state="failed",
                phase="cancelled",
                processed_files=processed,
                added=added,
                updated=updated,
                relinked=relinked,
                unchanged=unchanged,
                restored=restored,
                thumbs_generated=thumbs_generated,
                current_file=None,
                warnings=tuple(warnings),
                error="Scan cancelled due to shutdown.",
                finished_at=_now_iso(),
            )
            emit(cancelled_status)
            return cancelled_status
        existing = existing_by_key.get(item.path_key)
        if existing is None:
            unmatched_files.append(item)
            continue

        seen_video_ids.add(existing.id)
        emit(replace(status, current_file=item.file_path.name))

        parent_name = (
            _parent_seed_name(item.file_path, item.root_path)
            if (seed_channel or seed_category)
            else None
        )
        seed_ch = parent_name if seed_channel else None
        seed_cat = parent_name if seed_category else None

        size_same = item.file_size == existing.file_size
        mtime_same = abs(item.mtime - existing.mtime) < MTIME_TOLERANCE

        if size_same and mtime_same:
            if existing.is_missing:
                restored += set_videos_missing_flag(
                    db_path,
                    library_id=library_id,
                    video_ids=[existing.id],
                    is_missing=False,
                )
            seed_video_taxonomy_if_empty(
                db_path,
                library_id=library_id,
                video_id=existing.id,
                seed_channel_name=seed_ch,
                seed_category_name=seed_cat,
            )
            if _ensure_thumbnail(
                db_path=db_path,
                cache_dir=cache_dir,
                processor=processor,
                library_id=library_id,
                video_id=existing.id,
                file_path=item.file_path,
                duration=existing.duration,
                existing_thumb_path=existing.thumb_path,
                warnings=warnings,
                seen_binary_warnings=seen_binary_warnings,
            ):
                thumbs_generated += 1
            unchanged += 1
        else:
            fingerprint = _safe_fingerprint(item.file_path, warnings)
            probe = processor.probe(item.file_path)
            _record_probe_warning(probe, item.file_path.name, warnings, seen_binary_warnings)
            update_video_on_rescan(
                db_path,
                library_id=library_id,
                video_id=existing.id,
                folder_id=item.folder_id,
                file_path=str(item.file_path),
                filename=item.file_path.name,
                fingerprint=fingerprint,
                file_size=item.file_size,
                mtime=item.mtime,
                duration=probe.duration if probe.ok else existing.duration,
                width=probe.width if probe.ok else None,
                height=probe.height if probe.ok else None,
                video_codec=probe.video_codec if probe.ok else None,
                audio_codec=probe.audio_codec if probe.ok else None,
                seed_channel_name=seed_ch,
                seed_category_name=seed_cat,
            )
            if existing.is_missing:
                restored += 1
            thumb_duration = probe.duration if probe.ok else existing.duration
            if _ensure_thumbnail(
                db_path=db_path,
                cache_dir=cache_dir,
                processor=processor,
                library_id=library_id,
                video_id=existing.id,
                file_path=item.file_path,
                duration=thumb_duration,
                existing_thumb_path=None,
                warnings=warnings,
                seen_binary_warnings=seen_binary_warnings,
            ):
                thumbs_generated += 1
            updated += 1

        processed += 1
        emit(
            replace(
                status,
                processed_files=processed,
                added=added,
                updated=updated,
                relinked=relinked,
                unchanged=unchanged,
                restored=restored,
                thumbs_generated=thumbs_generated,
                warnings=tuple(warnings),
            )
        )

    # Index unmatched existing rows by fingerprint for relinking
    for row in existing_rows:
        if row.id not in seen_video_ids and row.fingerprint:
            unmatched_by_fp[row.fingerprint].append(row)

    # Pass 2: relink moved/renamed files by fingerprint, or insert new videos
    for item in unmatched_files:
        if cancel_event is not None and cancel_event.is_set():
            cancelled_status = replace(
                status,
                state="failed",
                phase="cancelled",
                processed_files=processed,
                added=added,
                updated=updated,
                relinked=relinked,
                unchanged=unchanged,
                restored=restored,
                thumbs_generated=thumbs_generated,
                current_file=None,
                warnings=tuple(warnings),
                error="Scan cancelled due to shutdown.",
                finished_at=_now_iso(),
            )
            emit(cancelled_status)
            return cancelled_status
        emit(replace(status, current_file=item.file_path.name))
        fingerprint = _safe_fingerprint(item.file_path, warnings)
        parent_name = (
            _parent_seed_name(item.file_path, item.root_path)
            if (seed_channel or seed_category)
            else None
        )
        seed_ch = parent_name if seed_channel else None
        seed_cat = parent_name if seed_category else None

        candidates = unmatched_by_fp.get(fingerprint, []) if fingerprint else []
        relink_target = candidates.pop(0) if candidates else None

        if relink_target is not None:
            seen_video_ids.add(relink_target.id)
            relink_video(
                db_path,
                library_id=library_id,
                video_id=relink_target.id,
                folder_id=item.folder_id,
                file_path=str(item.file_path),
                filename=item.file_path.name,
                file_size=item.file_size,
                mtime=item.mtime,
                seed_channel_name=seed_ch,
                seed_category_name=seed_cat,
            )
            if relink_target.is_missing:
                restored += 1
            if _ensure_thumbnail(
                db_path=db_path,
                cache_dir=cache_dir,
                processor=processor,
                library_id=library_id,
                video_id=relink_target.id,
                file_path=item.file_path,
                duration=relink_target.duration,
                existing_thumb_path=relink_target.thumb_path,
                warnings=warnings,
                seen_binary_warnings=seen_binary_warnings,
            ):
                thumbs_generated += 1
            relinked += 1
        else:
            probe = processor.probe(item.file_path)
            _record_probe_warning(probe, item.file_path.name, warnings, seen_binary_warnings)
            video_id = insert_scanned_video(
                db_path,
                library_id=library_id,
                folder_id=item.folder_id,
                file_path=str(item.file_path),
                filename=item.file_path.name,
                title=item.file_path.stem,
                fingerprint=fingerprint,
                file_size=item.file_size,
                mtime=item.mtime,
                duration=probe.duration if probe.ok else None,
                width=probe.width if probe.ok else None,
                height=probe.height if probe.ok else None,
                video_codec=probe.video_codec if probe.ok else None,
                audio_codec=probe.audio_codec if probe.ok else None,
                seed_channel_name=seed_ch,
                seed_category_name=seed_cat,
            )
            seen_video_ids.add(video_id)
            if _ensure_thumbnail(
                db_path=db_path,
                cache_dir=cache_dir,
                processor=processor,
                library_id=library_id,
                video_id=video_id,
                file_path=item.file_path,
                duration=probe.duration if probe.ok else None,
                existing_thumb_path=None,
                warnings=warnings,
                seen_binary_warnings=seen_binary_warnings,
            ):
                thumbs_generated += 1
            added += 1

        processed += 1
        emit(
            replace(
                status,
                processed_files=processed,
                added=added,
                updated=updated,
                relinked=relinked,
                unchanged=unchanged,
                restored=restored,
                thumbs_generated=thumbs_generated,
                warnings=tuple(warnings),
            )
        )

    # Pass 3: flag missing files without deleting metadata
    if cancel_event is not None and cancel_event.is_set():
        cancelled_status = replace(
            status,
            state="failed",
            phase="cancelled",
            processed_files=processed,
            added=added,
            updated=updated,
            relinked=relinked,
            unchanged=unchanged,
            restored=restored,
            thumbs_generated=thumbs_generated,
            current_file=None,
            warnings=tuple(warnings),
            error="Scan cancelled.",
            finished_at=_now_iso(),
        )
        emit(cancelled_status)
        return cancelled_status

    accessible_ids = {f.id for f in accessible_folders}
    unavailable_roots = [Path(f.path) for f in unavailable_folders]
    missing_ids: list[int] = []
    for row in existing_rows:
        if row.id in seen_video_ids:
            continue
        if any(_is_under_folder(row.file_path, root) for root in unavailable_roots):
            continue
        if row.folder_id is None or row.folder_id in accessible_ids or not unavailable_folders:
            missing_ids.append(row.id)

    missing_flagged = set_videos_missing_flag(
        db_path,
        library_id=library_id,
        video_ids=missing_ids,
        is_missing=True,
    )
    total_missing_now = sum(
        1
        for row in existing_rows
        if row.id not in seen_video_ids
        and (row.id in missing_ids or row.is_missing)
    )

    final_status = ScanStatus(
        library_id=library_id,
        state="completed",
        phase="done",
        total_files=len(discovered),
        processed_files=processed,
        added=added,
        updated=updated,
        relinked=relinked,
        unchanged=unchanged,
        missing=total_missing_now if total_missing_now >= missing_flagged else missing_flagged,
        restored=restored,
        thumbs_generated=thumbs_generated,
        current_file=None,
        warnings=tuple(warnings),
        error=None,
        started_at=started_at,
        finished_at=_now_iso(),
    )
    emit(final_status)
    return final_status


def _safe_fingerprint(file_path: Path, warnings: list[str]) -> str | None:
    try:
        return compute_fingerprint(file_path)
    except OSError as exc:
        _add_warning(warnings, f"Fingerprint failed for {file_path.name}: {exc}")
        return None


def _record_probe_warning(
    probe: object,
    filename: str,
    warnings: list[str],
    seen_binary_warnings: set[str],
) -> None:
    ok = getattr(probe, "ok", False)
    if ok:
        return
    code = getattr(probe, "error_code", None)
    msg = getattr(probe, "error_message", None) or "ffprobe failed"
    if code == "binary_missing":
        _add_warning(warnings, msg, dedupe_set=seen_binary_warnings)
    else:
        _add_warning(warnings, f"Probe failed for {filename}: {msg}")


class ScanAlreadyRunningError(Exception):
    pass


class ScanManager:
    def __init__(
        self,
        *,
        db_path: Path,
        cache_dir: Path,
        processor: MediaProcessor,
    ) -> None:
        self._db_path = db_path
        self._cache_dir = cache_dir
        self._processor = processor
        self._lock = threading.Lock()
        self._statuses: dict[int, ScanStatus] = {}
        self._threads: dict[int, threading.Thread] = {}
        self._cancel_events: dict[int, threading.Event] = {}
        self._cancel_event = threading.Event()
        self._shutdown = False

    def get_status(self, library_id: int) -> ScanStatus:
        with self._lock:
            return self._statuses.get(library_id, ScanStatus(library_id=library_id))

    def is_running(self, library_id: int) -> bool:
        with self._lock:
            status = self._statuses.get(library_id)
            thread = self._threads.get(library_id)
            return (status is not None and status.state == "running") or (
                thread is not None and thread.is_alive()
            )

    def active_library_ids(self) -> set[int]:
        with self._lock:
            active: set[int] = {
                lid for lid, st in self._statuses.items() if st.state == "running"
            }
            for lid, thread in self._threads.items():
                if thread.is_alive():
                    active.add(lid)
            return active

    def cancel_library(self, library_id: int, timeout: float = 5.0) -> ScanStatus:
        with self._lock:
            event = self._cancel_events.get(library_id)
            if event is not None:
                event.set()
            thread = self._threads.get(library_id)
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        with self._lock:
            return self._statuses.get(library_id, ScanStatus(library_id=library_id))

    def start_scan(
        self,
        library_id: int,
        *,
        auto_seed_channel: bool | None = None,
        auto_seed_category: bool | None = None,
    ) -> ScanStatus:
        with self._lock:
            if self._shutdown:
                raise RuntimeError("Server is shutting down.")
            existing = self._statuses.get(library_id)
            if existing is not None and existing.state == "running":
                raise ScanAlreadyRunningError(
                    f"Scan already running for library {library_id}"
                )
            initial = ScanStatus(
                library_id=library_id,
                state="running",
                phase="starting",
                started_at=_now_iso(),
            )
            lib_cancel_event = threading.Event()
            if self._cancel_event.is_set():
                lib_cancel_event.set()
            self._statuses[library_id] = initial
            self._cancel_events[library_id] = lib_cancel_event

        def _worker() -> None:
            def _on_progress(progress: ScanStatus) -> None:
                with self._lock:
                    self._statuses[library_id] = progress

            try:
                final = scan_library(
                    db_path=self._db_path,
                    cache_dir=self._cache_dir,
                    library_id=library_id,
                    processor=self._processor,
                    auto_seed_channel=auto_seed_channel,
                    auto_seed_category=auto_seed_category,
                    on_progress=_on_progress,
                    cancel_event=lib_cancel_event,
                )
                with self._lock:
                    self._statuses[library_id] = final
            except Exception as exc:
                with self._lock:
                    self._statuses[library_id] = ScanStatus(
                        library_id=library_id,
                        state="failed",
                        phase="error",
                        error=str(exc),
                        started_at=initial.started_at,
                        finished_at=_now_iso(),
                    )

        thread = threading.Thread(
            target=_worker,
            name=f"mytube-scan-{library_id}",
            daemon=True,
        )
        with self._lock:
            self._threads[library_id] = thread
        thread.start()
        return initial

    def wait_for(self, library_id: int, timeout: float = 10.0) -> ScanStatus:
        with self._lock:
            thread = self._threads.get(library_id)
        if thread is not None:
            thread.join(timeout=timeout)
        return self.get_status(library_id)

    def shutdown(self, timeout: float = 3.0) -> None:
        with self._lock:
            self._shutdown = True
            self._cancel_event.set()
            for ev in self._cancel_events.values():
                ev.set()
            threads = list(self._threads.values())
        import time

        deadline = time.monotonic() + timeout
        for thread in threads:
            remaining = max(0.0, deadline - time.monotonic())
            if thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=remaining)
