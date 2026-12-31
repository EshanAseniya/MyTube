from __future__ import annotations

import hmac
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.api.routes_folders import build_folders_router
from backend.api.routes_libraries import build_libraries_router
from backend.api.routes_player import build_player_router
from backend.api.routes_previews import build_previews_router
from backend.api.routes_scan import build_scan_router
from backend.api.routes_settings import build_settings_router
from backend.api.routes_system import FolderPickerFn, build_system_router
from backend.api.routes_taxonomy import build_taxonomy_router
from backend.api.routes_videos import build_videos_router
from backend.config import (
    APP_NAME,
    APP_VERSION,
    get_backups_dir,
    get_bin_dir,
    get_binaries_status,
    get_cache_dir,
    get_data_dir,
    get_db_path,
    get_frontend_dist_dir,
    get_mpv_config_dir,
)
from backend.db.schema import init_db
from backend.db.settings_repo import get_setting
from backend.media.ffmpeg_processor import FFmpegMediaProcessor
from backend.media.interfaces import MediaProcessor
from backend.media.preview_queue import PreviewQueueManager
from backend.media.scanner import ScanManager
from backend.player.interfaces import PlayerAdapter
from backend.player.manager import PlaybackManager
from backend.player.mpv_adapter import MpvPlayerAdapter
from backend.windows_startup import set_windows_startup_enabled


class BinaryStatusModel(BaseModel):
    name: str
    available: bool
    path: str | None
    expected_path: str
    download_hint: str


class HealthResponse(BaseModel):
    app_name: str
    app_version: str
    status: Literal["ok"]
    pid: int
    data_dir: str
    binaries: dict[str, BinaryStatusModel]


class ShutdownResponse(BaseModel):
    app_name: str
    status: Literal["shutting_down"]


class RestartResponse(BaseModel):
    app_name: str
    status: Literal["restarting"]


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


def create_app(
    *,
    app_dir: Path | None = None,
    data_dir: Path | None = None,
    bin_dir: Path | None = None,
    cache_dir: Path | None = None,
    mpv_config_dir: Path | None = None,
    backups_dir: Path | None = None,
    dist_dir: Path | None = None,
    db_path: Path | None = None,
    auth_token: str | None = None,
    media_processor: MediaProcessor | None = None,
    player_adapter: PlayerAdapter | None = None,
    folder_picker: FolderPickerFn | None = None,
    startup_sync_fn: Callable[[bool], None] | None = None,
    shutdown_callback: Callable[[], None] | None = None,
    restart_callback: Callable[[], None] | None = None,
) -> FastAPI:
    resolved_data_dir = data_dir if data_dir is not None else get_data_dir()
    resolved_bin = bin_dir if bin_dir is not None else get_bin_dir(app_dir)
    resolved_db = db_path if db_path is not None else get_db_path(data_dir)
    resolved_backups = (
        backups_dir
        if backups_dir is not None
        else (get_backups_dir(data_dir) if db_path is None else None)
    )
    init_db(resolved_db, backups_dir=resolved_backups)

    resolved_cache = cache_dir if cache_dir is not None else get_cache_dir(data_dir)
    resolved_cache.mkdir(parents=True, exist_ok=True)

    resolved_mpv_config = (
        mpv_config_dir
        if mpv_config_dir is not None
        else (resolved_cache / "mpv" if cache_dir is not None else get_mpv_config_dir(data_dir))
    )

    effective_token = (
        auth_token.strip()
        if auth_token is not None
        else os.environ.get("MYTUBE_AUTH_TOKEN", "").strip()
    ) or None

    processor = (
        media_processor
        if media_processor is not None
        else FFmpegMediaProcessor(
            bin_dir=resolved_bin,
            hardware_accel_provider=lambda: str(
                get_setting(resolved_db, "media.hardware_accel")
            ),
            preview_quality_provider=lambda: str(
                get_setting(resolved_db, "media.preview_quality")
            ),
        )
    )
    scan_manager = ScanManager(
        db_path=resolved_db,
        cache_dir=resolved_cache,
        processor=processor,
    )
    preview_queue = PreviewQueueManager(
        db_path=resolved_db,
        cache_dir=resolved_cache,
        processor=processor,
        max_workers=1,
    )
    resolved_player = (
        player_adapter
        if player_adapter is not None
        else MpvPlayerAdapter(bin_dir=resolved_bin)
    )
    playback_manager = PlaybackManager(
        db_path=resolved_db,
        adapter=resolved_player,
        cache_dir=resolved_cache,
        mpv_config_dir=resolved_mpv_config,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            scan_manager.shutdown()
            preview_queue.shutdown()
            playback_manager.shutdown()

    app = FastAPI(title=APP_NAME, lifespan=lifespan)
    app.state.scan_manager = scan_manager
    app.state.preview_queue = preview_queue
    app.state.playback_manager = playback_manager
    app.state.shutdown_callback = shutdown_callback
    app.state.restart_callback = restart_callback

    @app.middleware("http")
    async def no_cache_html(request: Request, call_next):
        response = await call_next(request)
        content_type = response.headers.get("content-type", "")
        if "text/html" in content_type.lower():
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
            response.headers["Pragma"] = "no-cache"
        return response

    if effective_token is not None:

        @app.middleware("http")
        async def require_auth_token(request: Request, call_next):
            if request.method.upper() == "OPTIONS":
                return await call_next(request)
            path = request.url.path
            if path == "/api" or path.startswith("/api/"):
                provided = request.headers.get("X-MyTube-Token")
                if not provided or not hmac.compare_digest(provided, effective_token):
                    return JSONResponse(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        content={"detail": "Invalid or missing authentication token."},
                    )
            elif path == "/cache" or path.startswith("/cache/"):
                provided = request.headers.get("X-MyTube-Token") or request.query_params.get(
                    "token"
                )
                if not provided or not hmac.compare_digest(provided, effective_token):
                    return JSONResponse(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        content={"detail": "Invalid or missing authentication token."},
                    )
            return await call_next(request)

        app.add_middleware(
            CORSMiddleware,
            allow_origins=[
                "http://tauri.localhost",
                "tauri://localhost",
            ],
            allow_origin_regex=r"^http://(127\.0\.0\.1|localhost)(:\d+)?$",
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    else:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[
                "http://127.0.0.1:5173",
                "http://localhost:5173",
            ],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        statuses = get_binaries_status(resolved_bin)
        return HealthResponse(
            app_name=APP_NAME,
            app_version=APP_VERSION,
            status="ok",
            pid=os.getpid(),
            data_dir=str(resolved_data_dir),
            binaries={
                key: BinaryStatusModel(**asdict(info))
                for key, info in statuses.items()
            },
        )

    @app.post("/api/shutdown", response_model=ShutdownResponse)
    def shutdown(
        request: Request,
        background_tasks: BackgroundTasks,
    ) -> ShutdownResponse:
        client_host = request.client.host if request.client else None
        if client_host not in _LOOPBACK_HOSTS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Shutdown is only allowed from localhost.",
            )
        callback: Callable[[], None] | None = app.state.shutdown_callback
        if callback is not None:
            background_tasks.add_task(callback)
        return ShutdownResponse(app_name=APP_NAME, status="shutting_down")

    @app.post("/api/restart", response_model=RestartResponse)
    def restart(
        request: Request,
        background_tasks: BackgroundTasks,
    ) -> RestartResponse:
        client_host = request.client.host if request.client else None
        if client_host not in _LOOPBACK_HOSTS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Restart is only allowed from localhost.",
            )
        callback: Callable[[], None] | None = app.state.restart_callback
        if callback is not None:
            background_tasks.add_task(callback)
        return RestartResponse(app_name=APP_NAME, status="restarting")

    app.include_router(
        build_libraries_router(
            resolved_db,
            cache_dir=resolved_cache,
            scan_manager=scan_manager,
            preview_queue=preview_queue,
        )
    )
    app.include_router(build_folders_router(resolved_db))
    encoder_status_provider = getattr(processor, "get_encoder_status", None)
    app.include_router(
        build_settings_router(
            resolved_db,
            loopback_hosts=_LOOPBACK_HOSTS,
            encoder_status_provider=(
                encoder_status_provider if callable(encoder_status_provider) else None
            ),
            startup_sync_fn=(
                startup_sync_fn
                if startup_sync_fn is not None
                else set_windows_startup_enabled
            ),
            cache_dir=resolved_cache,
            active_libraries_provider=lambda: (
                scan_manager.active_library_ids() | preview_queue.active_library_ids()
            ),
        )
    )
    app.include_router(
        build_system_router(
            folder_picker=folder_picker,
            loopback_hosts=_LOOPBACK_HOSTS,
        )
    )
    app.include_router(build_scan_router(resolved_db, scan_manager))
    app.include_router(build_previews_router(resolved_db, preview_queue))
    app.include_router(build_taxonomy_router(resolved_db))
    app.include_router(
        build_videos_router(
            resolved_db,
            resolved_cache,
            processor,
            preview_queue=preview_queue,
        )
    )
    app.include_router(build_player_router(resolved_db, playback_manager))

    app.mount("/cache", StaticFiles(directory=str(resolved_cache)), name="cache")

    resolved_dist = dist_dir if dist_dir is not None else get_frontend_dist_dir(app_dir)
    if resolved_dist.is_dir():
        app.mount("/", StaticFiles(directory=str(resolved_dist), html=True), name="frontend")

    return app


_default_app: FastAPI | None = None


def __getattr__(name: str):
    if name == "app":
        global _default_app
        if _default_app is None:
            _default_app = create_app()
        return _default_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
