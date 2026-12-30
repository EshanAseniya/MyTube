from __future__ import annotations

import uuid
from pathlib import Path

from backend.db.history_repo import (
    compute_start_position,
    delete_view_history_entry,
    start_playback_history,
    update_playback_progress,
)
from backend.db.videos_repo import get_video
from backend.player.interfaces import (
    LaunchRequest,
    PlaybackSessionInfo,
    PlayerAdapter,
    PlayResult,
)


def make_mpv_pipe_name(session_id: str) -> str:
    return rf"\\.\pipe\mytube-mpv-{session_id}"


class PlaybackManager:
    def __init__(self, db_path: Path, adapter: PlayerAdapter) -> None:
        self._db_path = db_path
        self._adapter = adapter

    def play_video(
        self,
        library_id: int,
        video_id: int,
        *,
        from_start: bool = False,
    ) -> PlayResult:
        video = get_video(self._db_path, library_id, video_id)
        if video is None:
            return PlayResult(
                ok=False,
                error_code="video_not_found",
                error_message=f"Video {video_id} not found in library {library_id}",
            )

        file_path = Path(video.file_path)
        if not file_path.is_file():
            return PlayResult(
                ok=False,
                error_code="file_missing",
                error_message=f"Video file not found on disk: {video.file_path}",
            )

        available, avail_msg = self._adapter.check_available()
        if not available:
            return PlayResult(
                ok=False,
                error_code="binary_missing",
                error_message=avail_msg or "mpv binary not found.",
            )

        start_pos = compute_start_position(
            video.resume_position,
            video.duration,
            video.watch_status,
            from_start=from_start,
        )
        history_id = start_playback_history(
            self._db_path,
            library_id=library_id,
            video_id=video_id,
            start_position=start_pos,
            duration=video.duration,
        )

        session_id = uuid.uuid4().hex
        pipe_name = make_mpv_pipe_name(session_id)
        request = LaunchRequest(
            session_id=session_id,
            pipe_name=pipe_name,
            library_id=library_id,
            video_id=video_id,
            history_id=history_id,
            file_path=file_path,
            title=video.title,
            start_position=start_pos,
            duration=video.duration,
        )

        def _on_progress(
            pos: float,
            dur: float | None,
            eof: bool,
        ) -> None:
            try:
                update_playback_progress(
                    self._db_path,
                    library_id=library_id,
                    video_id=video_id,
                    history_id=history_id,
                    position_seconds=pos,
                    duration_seconds=dur,
                    eof_reached=eof,
                    finished=False,
                )
            except Exception:
                pass

        def _on_exit(
            final_pos: float | None,
            dur: float | None,
            eof: bool,
        ) -> None:
            try:
                update_playback_progress(
                    self._db_path,
                    library_id=library_id,
                    video_id=video_id,
                    history_id=history_id,
                    position_seconds=final_pos,
                    duration_seconds=dur,
                    eof_reached=eof,
                    finished=True,
                )
            except Exception:
                pass

        result = self._adapter.launch(
            request,
            on_progress=_on_progress,
            on_exit=_on_exit,
        )
        if not result.ok:
            try:
                delete_view_history_entry(self._db_path, library_id, history_id)
            except Exception:
                pass
            return result
        return result

    def list_active_sessions(self, library_id: int) -> list[PlaybackSessionInfo]:
        return self._adapter.list_active_sessions(library_id)

    def shutdown(self, *, terminate_processes: bool = False) -> None:
        self._adapter.shutdown(terminate_processes=terminate_processes)
