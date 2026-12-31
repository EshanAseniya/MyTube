from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from backend.db.libraries_repo import get_library
from backend.db.settings_repo import get_setting
from backend.media.preview_queue import PreviewQueueManager, PreviewQueueStatus


class PreviewStartIn(BaseModel):
    video_ids: list[int] | None = None
    force: bool = False


class PreviewPrioritizeIn(BaseModel):
    video_ids: list[int] = Field(default_factory=list)


class PreviewQueueStatusOut(BaseModel):
    library_id: int
    state: str
    queued: int
    active: int
    completed: int
    skipped: int
    failed: int
    total_videos: int
    ready_videos: int
    current_video_id: int | None
    current_file: str | None
    binary_missing: bool
    error: str | None
    warnings: list[str]
    started_at: str | None
    finished_at: str | None


def _to_status_out(st: PreviewQueueStatus) -> PreviewQueueStatusOut:
    return PreviewQueueStatusOut(
        library_id=st.library_id,
        state=st.state,
        queued=st.queued,
        active=st.active,
        completed=st.completed,
        skipped=st.skipped,
        failed=st.failed,
        total_videos=st.total_videos,
        ready_videos=st.ready_videos,
        current_video_id=st.current_video_id,
        current_file=st.current_file,
        binary_missing=st.binary_missing,
        error=st.error,
        warnings=list(st.warnings),
        started_at=st.started_at,
        finished_at=st.finished_at,
    )


def build_previews_router(
    db_path: Path,
    preview_queue: PreviewQueueManager,
) -> APIRouter:
    router = APIRouter(
        prefix="/api/libraries/{library_id}/previews",
        tags=["previews"],
    )

    def _require_library(library_id: int) -> None:
        if get_library(db_path, library_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Library {library_id} not found",
            )

    @router.get("/status", response_model=PreviewQueueStatusOut)
    def api_get_preview_status(library_id: int) -> PreviewQueueStatusOut:
        _require_library(library_id)
        return _to_status_out(preview_queue.get_status(library_id))

    @router.post(
        "/start",
        response_model=PreviewQueueStatusOut,
        status_code=status.HTTP_202_ACCEPTED,
    )
    def api_start_previews(
        library_id: int,
        payload: PreviewStartIn | None = None,
    ) -> PreviewQueueStatusOut:
        _require_library(library_id)
        if not bool(get_setting(db_path, "media.previews_enabled")):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "previews_disabled",
                    "message": "Hover preview generation is disabled in Settings.",
                },
            )
        opts = payload or PreviewStartIn()
        st = preview_queue.enqueue_library(
            library_id,
            video_ids=opts.video_ids,
            force=opts.force,
        )
        return _to_status_out(st)

    @router.post("/pause", response_model=PreviewQueueStatusOut)
    def api_pause_previews(library_id: int) -> PreviewQueueStatusOut:
        _require_library(library_id)
        return _to_status_out(preview_queue.pause(library_id))

    @router.post("/resume", response_model=PreviewQueueStatusOut)
    def api_resume_previews(library_id: int) -> PreviewQueueStatusOut:
        _require_library(library_id)
        return _to_status_out(preview_queue.resume(library_id))

    @router.post("/cancel", response_model=PreviewQueueStatusOut)
    def api_cancel_previews(library_id: int) -> PreviewQueueStatusOut:
        _require_library(library_id)
        return _to_status_out(preview_queue.cancel(library_id))

    @router.post("/prioritize", response_model=PreviewQueueStatusOut)
    def api_prioritize_previews(
        library_id: int,
        payload: PreviewPrioritizeIn,
    ) -> PreviewQueueStatusOut:
        _require_library(library_id)
        return _to_status_out(preview_queue.prioritize(library_id, payload.video_ids))

    return router
