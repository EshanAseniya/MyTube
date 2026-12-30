from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel

from backend.api.routes_videos import VideoOut, _to_video_out
from backend.db.history_repo import (
    ViewHistoryEntry,
    clear_library_view_history,
    delete_view_history_entry,
    list_view_history,
)
from backend.db.libraries_repo import get_library
from backend.db.videos_repo import get_video
from backend.player.interfaces import PlaybackSessionInfo
from backend.player.manager import PlaybackManager


class PlayVideoIn(BaseModel):
    from_start: bool = False


class PlaybackSessionOut(BaseModel):
    session_id: str
    library_id: int
    video_id: int
    history_id: int
    pipe_name: str
    pid: int | None
    start_position: float
    current_position: float
    duration: float | None
    watch_status: str
    active: bool
    started_at: str


class PlayVideoOut(BaseModel):
    session: PlaybackSessionOut
    video: VideoOut


class ViewHistoryEntryOut(BaseModel):
    id: int
    library_id: int
    video_id: int
    video_title: str
    video_filename: str
    thumb_url: str | None
    video_duration: float | None
    video_watch_status: str
    video_resume_position: float
    video_is_missing: bool
    started_at: str
    ended_at: str | None
    position_seconds: float
    duration_seconds: float | None


class ClearHistoryOut(BaseModel):
    deleted_count: int


def _to_session_out(info: PlaybackSessionInfo) -> PlaybackSessionOut:
    return PlaybackSessionOut(
        session_id=info.session_id,
        library_id=info.library_id,
        video_id=info.video_id,
        history_id=info.history_id,
        pipe_name=info.pipe_name,
        pid=info.pid,
        start_position=info.start_position,
        current_position=info.current_position,
        duration=info.duration,
        watch_status=info.watch_status,
        active=info.active,
        started_at=info.started_at,
    )


def _to_history_out(entry: ViewHistoryEntry) -> ViewHistoryEntryOut:
    thumb_url = (
        f"/cache/{entry.thumb_path}?v={entry.thumb_version}"
        if entry.thumb_path
        else None
    )
    return ViewHistoryEntryOut(
        id=entry.id,
        library_id=entry.library_id,
        video_id=entry.video_id,
        video_title=entry.video_title,
        video_filename=entry.video_filename,
        thumb_url=thumb_url,
        video_duration=entry.video_duration,
        video_watch_status=entry.video_watch_status,
        video_resume_position=entry.video_resume_position,
        video_is_missing=entry.video_is_missing,
        started_at=entry.started_at,
        ended_at=entry.ended_at,
        position_seconds=entry.position_seconds,
        duration_seconds=entry.duration_seconds,
    )


def build_player_router(
    db_path: Path,
    playback_manager: PlaybackManager,
) -> APIRouter:
    router = APIRouter(
        prefix="/api/libraries/{library_id}",
        tags=["player"],
    )

    def _require_library(library_id: int) -> None:
        if get_library(db_path, library_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Library {library_id} not found",
            )

    @router.post("/videos/{video_id}/play", response_model=PlayVideoOut)
    def api_play_video(
        library_id: int,
        video_id: int,
        payload: PlayVideoIn | None = None,
    ) -> PlayVideoOut:
        _require_library(library_id)
        opts = payload or PlayVideoIn()
        result = playback_manager.play_video(
            library_id,
            video_id,
            from_start=opts.from_start,
        )
        if not result.ok or result.session is None:
            code = result.error_code or "launch_failed"
            message = result.error_message or "Failed to start playback"
            if code == "binary_missing":
                http_status = status.HTTP_503_SERVICE_UNAVAILABLE
            elif code == "video_not_found":
                http_status = status.HTTP_404_NOT_FOUND
            elif code == "file_missing":
                http_status = status.HTTP_409_CONFLICT
            else:
                http_status = status.HTTP_500_INTERNAL_SERVER_ERROR
            raise HTTPException(
                status_code=http_status,
                detail={"code": code, "message": message},
            )

        updated = get_video(db_path, library_id, video_id)
        if updated is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "video_not_found",
                    "message": f"Video {video_id} not found in library {library_id}",
                },
            )
        return PlayVideoOut(
            session=_to_session_out(result.session),
            video=_to_video_out(updated),
        )

    @router.get("/player/sessions", response_model=list[PlaybackSessionOut])
    def api_list_sessions(library_id: int) -> list[PlaybackSessionOut]:
        _require_library(library_id)
        return [
            _to_session_out(s)
            for s in playback_manager.list_active_sessions(library_id)
        ]

    @router.get("/history", response_model=list[ViewHistoryEntryOut])
    def api_list_history(
        library_id: int,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        q: str | None = None,
    ) -> list[ViewHistoryEntryOut]:
        _require_library(library_id)
        entries = list_view_history(
            db_path,
            library_id,
            limit=limit,
            offset=offset,
            search=q,
        )
        return [_to_history_out(entry) for entry in entries]

    @router.delete("/history/{history_id}", status_code=status.HTTP_204_NO_CONTENT)
    def api_delete_history_entry(library_id: int, history_id: int) -> Response:
        _require_library(library_id)
        deleted = delete_view_history_entry(db_path, library_id, history_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"History entry {history_id} not found in library {library_id}",
            )
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.delete("/history", response_model=ClearHistoryOut)
    def api_clear_history(library_id: int) -> ClearHistoryOut:
        _require_library(library_id)
        deleted_count = clear_library_view_history(db_path, library_id)
        return ClearHistoryOut(deleted_count=deleted_count)

    return router
