from __future__ import annotations

import os
import uuid
from pathlib import Path

from backend.config import get_cache_dir, get_mpv_config_dir
from backend.db.history_repo import (
    compute_start_position,
    delete_view_history_entry,
    start_playback_history,
    update_playback_progress,
)
from backend.db.settings_repo import get_all_settings, get_setting, update_settings
from backend.db.videos_repo import get_video
from backend.player.interfaces import (
    LaunchRequest,
    PlaybackSessionInfo,
    PlayerAdapter,
    PlayResult,
)

DEFAULT_MPV_INPUT_CONF = (
    "# MyTube managed mpv bindings (generated automatically when double-click pause is enabled)\n"
    "MBTN_LEFT_DBL cycle pause\n"
    "WHEEL_UP add volume 5\n"
    "WHEEL_DOWN add volume -5\n"
)


def make_mpv_pipe_name(session_id: str) -> str:
    return rf"\\.\pipe\mytube-mpv-{session_id}"


def ensure_managed_input_conf(mpv_config_dir: Path) -> Path:
    mpv_config_dir.mkdir(parents=True, exist_ok=True)
    target = mpv_config_dir / "mytube-input.conf"
    try:
        if target.is_file() and target.read_text(encoding="utf-8") == DEFAULT_MPV_INPUT_CONF:
            return target
    except OSError:
        pass
    tmp = mpv_config_dir / f"mytube-input.{uuid.uuid4().hex}.tmp"
    tmp.write_text(DEFAULT_MPV_INPUT_CONF, encoding="utf-8")
    os.replace(tmp, target)
    return target


class PlaybackManager:
    def __init__(
        self,
        db_path: Path,
        adapter: PlayerAdapter,
        cache_dir: Path | None = None,
        mpv_config_dir: Path | None = None,
    ) -> None:
        self._db_path = db_path
        self._adapter = adapter
        self._cache_dir = cache_dir if cache_dir is not None else get_cache_dir()
        if mpv_config_dir is not None:
            self._mpv_config_dir = mpv_config_dir
        elif cache_dir is not None:
            self._mpv_config_dir = cache_dir / "mpv"
        else:
            self._mpv_config_dir = get_mpv_config_dir()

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

        settings = get_all_settings(self._db_path)
        window_width = int(settings["player.window_width"])
        window_height = int(settings["player.window_height"])
        window_geometry = f"{window_width}x{window_height}"
        autofit_larger = "85%x85%"
        mpv_config_dir: Path | None = self._mpv_config_dir
        try:
            self._mpv_config_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            mpv_config_dir = None

        input_conf_path: Path | None = None
        if settings["player.double_click_pause"] and mpv_config_dir is not None:
            try:
                input_conf_path = ensure_managed_input_conf(mpv_config_dir)
            except OSError:
                input_conf_path = None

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
            window_geometry=window_geometry,
            autofit_larger=autofit_larger,
            input_conf_path=input_conf_path,
            mpv_config_dir=mpv_config_dir,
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

        def _on_window_size(width: int, height: int) -> None:
            try:
                if not get_setting(self._db_path, "player.remember_window_size"):
                    return
                update_settings(
                    self._db_path,
                    {
                        "player.window_width": int(width),
                        "player.window_height": int(height),
                    },
                )
            except Exception:
                pass

        result = self._adapter.launch(
            request,
            on_progress=_on_progress,
            on_exit=_on_exit,
            on_window_size=_on_window_size,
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
