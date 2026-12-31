from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from backend.db.videos_repo import (
    count_library_preview_stats,
    get_video,
    list_videos_for_preview,
    set_video_preview_ready,
    set_video_preview_status,
)
from backend.media.interfaces import MediaProcessor, PreviewResult

MAX_PREVIEW_WARNINGS = 20
PreviewQueueState = Literal[
    "idle",
    "running",
    "paused",
    "cancelled",
    "completed",
    "binary_missing",
]
_CancelReason = Literal["pause", "cancel", "shutdown", "superseded"]


@dataclass(frozen=True)
class PreviewQueueStatus:
    library_id: int
    state: PreviewQueueState = "idle"
    queued: int = 0
    active: int = 0
    completed: int = 0
    skipped: int = 0
    failed: int = 0
    total_videos: int = 0
    ready_videos: int = 0
    current_video_id: int | None = None
    current_file: str | None = None
    binary_missing: bool = False
    error: str | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)
    started_at: str | None = None
    finished_at: str | None = None


@dataclass(frozen=True)
class _PreviewJob:
    library_id: int
    video_id: int
    file_path: str
    duration: float | None
    preview_status: str
    old_preview_path: str | None = None
    force: bool = False


@dataclass
class _LibraryQueueState:
    pending: deque[_PreviewJob] = field(default_factory=deque)
    pending_ids: set[int] = field(default_factory=set)
    active_count: int = 0
    paused: bool = False
    cancelled: bool = False
    binary_missing: bool = False
    completed: int = 0
    skipped: int = 0
    failed: int = 0
    current_video_id: int | None = None
    current_file: str | None = None
    error: str | None = None
    warnings: list[str] = field(default_factory=list)
    started_at: str | None = None
    finished_at: str | None = None
    last_terminal_state: PreviewQueueState | None = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _append_warning(warnings: list[str], message: str) -> None:
    if len(warnings) >= MAX_PREVIEW_WARNINGS:
        warnings.pop(0)
    warnings.append(message)


def _is_valid_preview_file(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


class PreviewQueueManager:
    def __init__(
        self,
        *,
        db_path: Path,
        cache_dir: Path,
        processor: MediaProcessor,
        max_workers: int = 1,
    ) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be >= 1")
        self._db_path = db_path
        self._cache_dir = cache_dir
        self._processor = processor
        self._max_workers = max_workers

        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._libraries: dict[int, _LibraryQueueState] = {}
        self._library_order: deque[int] = deque()
        self._active_events: dict[tuple[int, int], threading.Event] = {}
        self._cancel_reasons: dict[tuple[int, int], _CancelReason] = {}
        self._single_regen_keys: set[tuple[int, int]] = set()
        self._threads: list[threading.Thread] = []
        self._shutdown = False

    def _get_or_create_state_locked(self, library_id: int) -> _LibraryQueueState:
        state = self._libraries.get(library_id)
        if state is None:
            state = _LibraryQueueState()
            self._libraries[library_id] = state
        if library_id not in self._library_order:
            self._library_order.append(library_id)
        return state

    def _ensure_workers_locked(self) -> None:
        if self._shutdown:
            return
        self._threads = [t for t in self._threads if t.is_alive()]
        while len(self._threads) < self._max_workers:
            idx = len(self._threads) + 1
            thread = threading.Thread(
                target=self._worker_loop,
                name=f"mytube-preview-worker-{idx}",
                daemon=True,
            )
            self._threads.append(thread)
            thread.start()

    def _preview_rel_path(self, library_id: int, video_id: int) -> str:
        return f"{library_id}/previews/{video_id}.mp4"

    def _preview_abs_path(self, library_id: int, video_id: int) -> Path:
        return self._cache_dir / str(library_id) / "previews" / f"{video_id}.mp4"

    def _legacy_webm_rel_path(self, library_id: int, video_id: int) -> str:
        return f"{library_id}/previews/{video_id}.webm"

    def _legacy_webm_abs_path(self, library_id: int, video_id: int) -> Path:
        return self._cache_dir / str(library_id) / "previews" / f"{video_id}.webm"

    def _safe_cache_abs_path(self, rel_path: str) -> Path | None:
        try:
            resolved_cache = self._cache_dir.resolve()
            candidate = (self._cache_dir / rel_path).resolve()
            candidate.relative_to(resolved_cache)
            return candidate
        except (OSError, ValueError):
            return None

    def _find_existing_preview_rel_path(
        self,
        library_id: int,
        video_id: int,
        db_preview_path: str | None,
    ) -> str | None:
        mp4_rel = self._preview_rel_path(library_id, video_id)
        if _is_valid_preview_file(self._preview_abs_path(library_id, video_id)):
            return mp4_rel

        if db_preview_path:
            existing_abs = self._safe_cache_abs_path(db_preview_path)
            if existing_abs is not None and _is_valid_preview_file(existing_abs):
                return db_preview_path

        webm_rel = self._legacy_webm_rel_path(library_id, video_id)
        if _is_valid_preview_file(self._legacy_webm_abs_path(library_id, video_id)):
            return webm_rel

        return None

    def _cleanup_old_preview(
        self,
        library_id: int,
        video_id: int,
        previous_rel_path: str | None,
        new_rel_path: str,
    ) -> None:
        new_abs = self._safe_cache_abs_path(new_rel_path)
        candidates: set[Path] = set()

        legacy_webm = self._legacy_webm_abs_path(library_id, video_id)
        safe_legacy = self._safe_cache_abs_path(self._legacy_webm_rel_path(library_id, video_id))
        if safe_legacy is not None and safe_legacy != new_abs:
            candidates.add(legacy_webm)

        if previous_rel_path and previous_rel_path != new_rel_path:
            prev_abs = self._safe_cache_abs_path(previous_rel_path)
            if prev_abs is not None and prev_abs != new_abs:
                candidates.add(prev_abs)

        for old_path in candidates:
            try:
                if old_path.is_file():
                    old_path.unlink(missing_ok=True)
            except OSError:
                pass

    def _build_status_snapshot(
        self,
        library_id: int,
        state: _LibraryQueueState | None,
    ) -> PreviewQueueStatus:
        stats = count_library_preview_stats(self._db_path, library_id)
        if state is None:
            return PreviewQueueStatus(
                library_id=library_id,
                state="idle",
                total_videos=stats["total"],
                ready_videos=stats["ready"],
            )
        with self._lock:
            queued = len(state.pending)
            active = state.active_count
            if state.binary_missing:
                q_state: PreviewQueueState = "binary_missing"
            elif state.cancelled and active == 0:
                q_state = "cancelled"
            elif state.paused:
                q_state = "paused"
            elif active > 0 or queued > 0:
                q_state = "running"
            elif state.last_terminal_state is not None:
                q_state = state.last_terminal_state
            else:
                q_state = "idle"

            return PreviewQueueStatus(
                library_id=library_id,
                state=q_state,
                queued=queued,
                active=active,
                completed=state.completed,
                skipped=state.skipped,
                failed=state.failed,
                total_videos=stats["total"],
                ready_videos=stats["ready"],
                current_video_id=state.current_video_id,
                current_file=state.current_file,
                binary_missing=state.binary_missing,
                error=state.error,
                warnings=tuple(state.warnings),
                started_at=state.started_at,
                finished_at=state.finished_at,
            )

    def get_status(self, library_id: int) -> PreviewQueueStatus:
        with self._lock:
            state = self._libraries.get(library_id)
        return self._build_status_snapshot(library_id, state)

    def active_library_ids(self) -> set[int]:
        with self._lock:
            active: set[int] = set()
            for lid, _vid in self._active_events:
                active.add(lid)
            for lid, _vid in self._single_regen_keys:
                active.add(lid)
            for lid, st in self._libraries.items():
                if st.active_count > 0 or (not st.paused and len(st.pending) > 0):
                    active.add(lid)
            return active

    def cancel_and_wait(self, library_id: int, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        with self._cond:
            state = self._libraries.get(library_id)
            if state is not None:
                state.pending.clear()
                state.pending_ids.clear()
                state.paused = False
                state.cancelled = True
                state.binary_missing = False
                state.last_terminal_state = "cancelled"
                state.finished_at = _now_iso()
            for (lid, vid), event in list(self._active_events.items()):
                if lid == library_id:
                    self._cancel_reasons[(lid, vid)] = "cancel"
                    event.set()
            self._cond.notify_all()

            while True:
                st = self._libraries.get(library_id)
                still_busy = (
                    (st is not None and st.active_count > 0)
                    or any(lid == library_id for (lid, _vid) in self._active_events)
                    or any(lid == library_id for (lid, _vid) in self._single_regen_keys)
                )
                if not still_busy:
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._cond.wait(timeout=remaining)

            st = self._libraries.get(library_id)
            if st is not None and st.active_count == 0 and len(st.pending) == 0:
                if not any(lid == library_id for (lid, _vid) in self._single_regen_keys):
                    self._libraries.pop(library_id, None)
                    try:
                        self._library_order.remove(library_id)
                    except ValueError:
                        pass

    def drop_videos(
        self,
        library_id: int,
        video_ids: list[int] | set[int],
        timeout: float = 5.0,
    ) -> None:
        if not video_ids:
            return
        targets = {int(vid) for vid in video_ids}
        deadline = time.monotonic() + timeout
        with self._cond:
            state = self._libraries.get(library_id)
            if state is not None and state.pending:
                state.pending = deque(
                    job for job in state.pending if job.video_id not in targets
                )
                state.pending_ids -= targets
            for (lid, vid), event in list(self._active_events.items()):
                if lid == library_id and vid in targets:
                    self._cancel_reasons[(lid, vid)] = "cancel"
                    event.set()
            self._cond.notify_all()

            while True:
                still_busy = any(
                    lid == library_id and vid in targets
                    for (lid, vid) in (set(self._active_events) | self._single_regen_keys)
                )
                if not still_busy:
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._cond.wait(timeout=remaining)

    def enqueue_library(
        self,
        library_id: int,
        *,
        video_ids: list[int] | None = None,
        force: bool = False,
    ) -> PreviewQueueStatus:
        candidates = list_videos_for_preview(
            self._db_path,
            library_id,
            video_ids=video_ids,
        )
        skipped_now = 0
        to_queue: list[_PreviewJob] = []

        for item in candidates:
            if not force:
                existing_rel = self._find_existing_preview_rel_path(
                    library_id, item.id, item.preview_path
                )
                if existing_rel is not None:
                    if item.preview_status != "ready" or item.preview_path != existing_rel:
                        set_video_preview_ready(
                            self._db_path,
                            library_id=library_id,
                            video_id=item.id,
                            preview_path=existing_rel,
                        )
                    skipped_now += 1
                    continue
            to_queue.append(
                _PreviewJob(
                    library_id=library_id,
                    video_id=item.id,
                    file_path=item.file_path,
                    duration=item.duration,
                    preview_status=item.preview_status,
                    old_preview_path=item.preview_path,
                    force=force,
                )
            )

        with self._cond:
            state = self._get_or_create_state_locked(library_id)
            was_idle = state.active_count == 0 and len(state.pending) == 0
            if was_idle:
                state.completed = 0
                state.skipped = 0
                state.failed = 0
                state.warnings.clear()
                state.started_at = _now_iso()
                state.finished_at = None

            state.paused = False
            state.cancelled = False
            state.binary_missing = False
            state.error = None
            state.last_terminal_state = None
            state.skipped += skipped_now

            active_vids = {
                vid
                for (lid, vid) in (set(self._active_events) | self._single_regen_keys)
                if lid == library_id
            }
            for job in to_queue:
                if job.video_id in state.pending_ids or job.video_id in active_vids:
                    continue
                state.pending.append(job)
                state.pending_ids.add(job.video_id)

            if state.active_count == 0 and len(state.pending) == 0:
                state.finished_at = _now_iso()
                state.last_terminal_state = "completed"
            else:
                self._ensure_workers_locked()
                self._cond.notify_all()

        return self._build_status_snapshot(library_id, state)

    def pause(self, library_id: int) -> PreviewQueueStatus:
        with self._cond:
            state = self._get_or_create_state_locked(library_id)
            state.paused = True
            state.cancelled = False
            for (lid, vid), event in list(self._active_events.items()):
                if lid == library_id:
                    self._cancel_reasons[(lid, vid)] = "pause"
                    event.set()
            self._cond.notify_all()
        return self._build_status_snapshot(library_id, state)

    def resume(self, library_id: int) -> PreviewQueueStatus:
        with self._lock:
            existing = self._libraries.get(library_id)
            has_pending = existing is not None and len(existing.pending) > 0
            is_binary_missing = existing is not None and existing.binary_missing

        if not has_pending or is_binary_missing:
            return self.enqueue_library(library_id)

        with self._cond:
            state = self._get_or_create_state_locked(library_id)
            state.paused = False
            state.cancelled = False
            state.binary_missing = False
            state.error = None
            state.last_terminal_state = None
            if state.pending:
                self._ensure_workers_locked()
                self._cond.notify_all()
        return self._build_status_snapshot(library_id, state)

    def cancel(self, library_id: int) -> PreviewQueueStatus:
        with self._cond:
            state = self._get_or_create_state_locked(library_id)
            state.pending.clear()
            state.pending_ids.clear()
            state.paused = False
            state.cancelled = True
            state.binary_missing = False
            state.last_terminal_state = "cancelled"
            state.finished_at = _now_iso()
            for (lid, vid), event in list(self._active_events.items()):
                if lid == library_id:
                    self._cancel_reasons[(lid, vid)] = "cancel"
                    event.set()
            self._cond.notify_all()
        return self._build_status_snapshot(library_id, state)

    def prioritize(
        self,
        library_id: int,
        video_ids: list[int],
    ) -> PreviewQueueStatus:
        wanted = list(dict.fromkeys(int(vid) for vid in video_ids))
        with self._cond:
            state = self._libraries.get(library_id)
            if state is not None and state.pending and wanted:
                by_id = {job.video_id: job for job in state.pending}
                reordered: deque[_PreviewJob] = deque()
                moved: set[int] = set()
                for vid in wanted:
                    if vid in by_id:
                        reordered.append(by_id[vid])
                        moved.add(vid)
                for job in state.pending:
                    if job.video_id not in moved:
                        reordered.append(job)
                state.pending = reordered
                self._cond.notify_all()
        return self._build_status_snapshot(library_id, state)

    def wait_for_idle(
        self,
        library_id: int | None = None,
        timeout: float = 10.0,
    ) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if library_id is None:
                    busy = any(
                        (not st.paused and len(st.pending) > 0) or st.active_count > 0
                        for st in self._libraries.values()
                    )
                else:
                    st = self._libraries.get(library_id)
                    busy = (
                        st is not None
                        and ((not st.paused and len(st.pending) > 0) or st.active_count > 0)
                    )
            if not busy:
                return True
            time.sleep(0.02)
        return False

    def shutdown(self, timeout: float = 5.0) -> None:
        with self._cond:
            self._shutdown = True
            for key, event in list(self._active_events.items()):
                self._cancel_reasons[key] = "shutdown"
                event.set()
            threads = list(self._threads)
            self._cond.notify_all()
        deadline = time.monotonic() + timeout
        for thread in threads:
            remaining = max(0.0, deadline - time.monotonic())
            thread.join(timeout=remaining)

    def regenerate_single_video(
        self,
        library_id: int,
        video_id: int,
        *,
        randomize: bool = False,
        wait_timeout: float = 15.0,
    ) -> PreviewResult:
        record = get_video(self._db_path, library_id, video_id)
        if record is None:
            return PreviewResult(
                ok=False,
                error_code="video_not_found",
                error_message=f"Video {video_id} not found in library {library_id}",
            )

        file_path = Path(record.file_path)
        if record.is_missing or not file_path.is_file():
            return PreviewResult(
                ok=False,
                error_code="file_missing",
                error_message=f"Video file not found on disk: {file_path}",
            )

        key = (library_id, video_id)
        deadline = time.monotonic() + wait_timeout

        def _remove_pending_locked(st: _LibraryQueueState | None) -> None:
            if st is None or video_id not in st.pending_ids:
                return
            st.pending = deque(job for job in st.pending if job.video_id != video_id)
            st.pending_ids.discard(video_id)

        with self._cond:
            _remove_pending_locked(self._libraries.get(library_id))
            while key in self._single_regen_keys or key in self._active_events:
                active_event = self._active_events.get(key)
                if active_event is not None:
                    self._cancel_reasons[key] = "superseded"
                    active_event.set()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return PreviewResult(
                        ok=False,
                        error_code="preview_busy",
                        error_message="Preview regeneration timed out waiting for active job",
                    )
                self._cond.wait(timeout=remaining)
            _remove_pending_locked(self._libraries.get(library_id))
            self._single_regen_keys.add(key)

        try:
            out_path = self._preview_abs_path(library_id, video_id)
            rel_path = self._preview_rel_path(library_id, video_id)
            result = self._processor.generate_preview(
                file_path,
                out_path,
                duration=record.duration,
                randomize=randomize,
            )
            if result.ok:
                set_video_preview_ready(
                    self._db_path,
                    library_id=library_id,
                    video_id=video_id,
                    preview_path=rel_path,
                )
                self._cleanup_old_preview(
                    library_id,
                    video_id,
                    record.preview_path,
                    rel_path,
                )
            return result
        finally:
            with self._cond:
                self._single_regen_keys.discard(key)
                self._cond.notify_all()

    def _pop_next_job_locked(self) -> _PreviewJob | None:
        count = len(self._library_order)
        for _ in range(count):
            library_id = self._library_order.popleft()
            self._library_order.append(library_id)
            state = self._libraries.get(library_id)
            if state is None or state.paused or state.binary_missing or not state.pending:
                continue
            front_job = state.pending[0]
            if (front_job.library_id, front_job.video_id) in self._single_regen_keys:
                continue
            job = state.pending.popleft()
            state.pending_ids.discard(job.video_id)
            cancel_event = threading.Event()
            key = (job.library_id, job.video_id)
            self._active_events[key] = cancel_event
            state.active_count += 1
            state.current_video_id = job.video_id
            state.current_file = Path(job.file_path).name
            return job
        return None

    def _worker_loop(self) -> None:
        while True:
            with self._cond:
                while not self._shutdown:
                    job = self._pop_next_job_locked()
                    if job is not None:
                        cancel_event = self._active_events[(job.library_id, job.video_id)]
                        break
                    self._cond.wait()
                else:
                    return

            self._process_job(job, cancel_event)

    def _process_job(
        self,
        job: _PreviewJob,
        cancel_event: threading.Event,
    ) -> None:
        key = (job.library_id, job.video_id)
        file_path = Path(job.file_path)
        out_path = self._preview_abs_path(job.library_id, job.video_id)
        rel_path = self._preview_rel_path(job.library_id, job.video_id)

        requeue_front = False
        outcome_kind: str = "completed"
        warning_msg: str | None = None
        binary_missing_msg: str | None = None

        try:
            existing_rel = (
                None
                if job.force
                else self._find_existing_preview_rel_path(
                    job.library_id, job.video_id, job.old_preview_path
                )
            )
            if existing_rel is not None:
                set_video_preview_ready(
                    self._db_path,
                    library_id=job.library_id,
                    video_id=job.video_id,
                    preview_path=existing_rel,
                )
                outcome_kind = "skipped"
            elif not file_path.is_file():
                outcome_kind = "skipped"
                warning_msg = f"Source file missing (skipped): {file_path.name}"
            else:
                result = self._processor.generate_preview(
                    file_path,
                    out_path,
                    duration=job.duration,
                    cancel_event=cancel_event,
                )
                if result.ok:
                    set_video_preview_ready(
                        self._db_path,
                        library_id=job.library_id,
                        video_id=job.video_id,
                        preview_path=rel_path,
                    )
                    self._cleanup_old_preview(
                        job.library_id,
                        job.video_id,
                        job.old_preview_path,
                        rel_path,
                    )
                    outcome_kind = "completed"
                elif result.error_code == "cancelled":
                    outcome_kind = "cancelled"
                    with self._lock:
                        reason = self._cancel_reasons.get(key)
                    if reason in {"pause", "shutdown"}:
                        requeue_front = True
                elif result.error_code == "binary_missing":
                    outcome_kind = "binary_missing"
                    requeue_front = True
                    binary_missing_msg = (
                        result.error_message
                        or "ffmpeg binary not found in ./bin/ffmpeg.exe"
                    )
                elif result.error_code == "file_missing":
                    outcome_kind = "skipped"
                    warning_msg = (
                        result.error_message
                        or f"Source file missing (skipped): {file_path.name}"
                    )
                else:
                    set_video_preview_status(
                        self._db_path,
                        library_id=job.library_id,
                        video_id=job.video_id,
                        preview_status="failed",
                    )
                    outcome_kind = "failed"
                    warning_msg = (
                        f"Preview failed for {file_path.name}: "
                        f"{result.error_message or 'unknown error'}"
                    )
        except Exception as exc:
            outcome_kind = "failed"
            warning_msg = f"Preview error for {file_path.name}: {exc}"
            try:
                set_video_preview_status(
                    self._db_path,
                    library_id=job.library_id,
                    video_id=job.video_id,
                    preview_status="failed",
                )
            except Exception:
                pass
        finally:
            with self._cond:
                self._active_events.pop(key, None)
                self._cancel_reasons.pop(key, None)
                state = self._libraries.get(job.library_id)
                if state is not None:
                    state.active_count = max(0, state.active_count - 1)
                    if state.active_count == 0:
                        state.current_video_id = None
                        state.current_file = None

                    if requeue_front and not state.cancelled:
                        if job.video_id not in state.pending_ids:
                            state.pending.appendleft(job)
                            state.pending_ids.add(job.video_id)

                    if outcome_kind == "completed":
                        state.completed += 1
                    elif outcome_kind == "skipped":
                        state.skipped += 1
                    elif outcome_kind == "failed":
                        state.failed += 1
                    elif outcome_kind == "binary_missing":
                        state.binary_missing = True
                        state.paused = True
                        state.error = binary_missing_msg
                        state.last_terminal_state = "binary_missing"
                        state.finished_at = _now_iso()

                    if warning_msg:
                        _append_warning(state.warnings, warning_msg)

                    if (
                        state.active_count == 0
                        and len(state.pending) == 0
                        and not state.paused
                        and not state.cancelled
                        and not state.binary_missing
                    ):
                        state.last_terminal_state = "completed"
                        state.finished_at = _now_iso()
                self._cond.notify_all()
