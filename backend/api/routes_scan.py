from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from backend.db.libraries_repo import get_library
from backend.db.videos_repo import VideoRecord, list_videos
from backend.media.scanner import ScanAlreadyRunningError, ScanManager, ScanStatus


class ScanStartIn(BaseModel):
    auto_seed_channel: bool | None = None
    auto_seed_category: bool | None = None


class ScanStatusOut(BaseModel):
    library_id: int
    state: str
    phase: str
    total_files: int
    processed_files: int
    added: int
    updated: int
    relinked: int
    unchanged: int
    missing: int
    restored: int
    thumbs_generated: int
    current_file: str | None
    warnings: list[str]
    error: str | None
    started_at: str | None
    finished_at: str | None


class VideoOut(BaseModel):
    id: int
    library_id: int
    folder_id: int | None
    file_path: str
    filename: str
    title: str
    file_size: int
    mtime: float
    duration: float | None
    width: int | None
    height: int | None
    video_codec: str | None
    audio_codec: str | None
    channel_id: int | None
    channel_name: str | None
    category_id: int | None
    category_name: str | None
    thumb_url: str | None
    preview_url: str | None
    preview_status: str
    resume_position: float
    watch_count: int
    watch_status: str
    last_watched_at: str | None
    is_missing: bool
    added_at: str
    updated_at: str


def _to_scan_status_out(st: ScanStatus) -> ScanStatusOut:
    return ScanStatusOut(
        library_id=st.library_id,
        state=st.state,
        phase=st.phase,
        total_files=st.total_files,
        processed_files=st.processed_files,
        added=st.added,
        updated=st.updated,
        relinked=st.relinked,
        unchanged=st.unchanged,
        missing=st.missing,
        restored=st.restored,
        thumbs_generated=st.thumbs_generated,
        current_file=st.current_file,
        warnings=list(st.warnings),
        error=st.error,
        started_at=st.started_at,
        finished_at=st.finished_at,
    )


def _to_video_out(record: VideoRecord) -> VideoOut:
    return VideoOut(
        id=record.id,
        library_id=record.library_id,
        folder_id=record.folder_id,
        file_path=record.file_path,
        filename=record.filename,
        title=record.title,
        file_size=record.file_size,
        mtime=record.mtime,
        duration=record.duration,
        width=record.width,
        height=record.height,
        video_codec=record.video_codec,
        audio_codec=record.audio_codec,
        channel_id=record.channel_id,
        channel_name=record.channel_name,
        category_id=record.category_id,
        category_name=record.category_name,
        thumb_url=f"/cache/{record.thumb_path}" if record.thumb_path else None,
        preview_url=f"/cache/{record.preview_path}" if record.preview_path else None,
        preview_status=record.preview_status,
        resume_position=record.resume_position,
        watch_count=record.watch_count,
        watch_status=record.watch_status,
        last_watched_at=record.last_watched_at,
        is_missing=record.is_missing,
        added_at=record.added_at,
        updated_at=record.updated_at,
    )


def build_scan_router(db_path: Path, scan_manager: ScanManager) -> APIRouter:
    router = APIRouter(prefix="/api/libraries/{library_id}", tags=["scan", "videos"])

    def _require_library(library_id: int) -> None:
        if get_library(db_path, library_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Library {library_id} not found",
            )

    @router.post(
        "/scan",
        response_model=ScanStatusOut,
        status_code=status.HTTP_202_ACCEPTED,
    )
    def api_start_scan(
        library_id: int,
        payload: ScanStartIn | None = None,
    ) -> ScanStatusOut:
        _require_library(library_id)
        opts = payload or ScanStartIn()
        try:
            st = scan_manager.start_scan(
                library_id,
                auto_seed_channel=opts.auto_seed_channel,
                auto_seed_category=opts.auto_seed_category,
            )
        except ScanAlreadyRunningError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc
        return _to_scan_status_out(st)

    @router.get("/scan/status", response_model=ScanStatusOut)
    def api_get_scan_status(library_id: int) -> ScanStatusOut:
        _require_library(library_id)
        return _to_scan_status_out(scan_manager.get_status(library_id))

    @router.get("/videos", response_model=list[VideoOut])
    def api_list_videos(library_id: int) -> list[VideoOut]:
        _require_library(library_id)
        return [_to_video_out(row) for row in list_videos(db_path, library_id)]

    return router
