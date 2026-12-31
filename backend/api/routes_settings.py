from __future__ import annotations

from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from backend.cache_cleanup import cleanup_orphaned_cache, scan_orphaned_cache
from backend.db.settings_repo import (
    SETTINGS_REGISTRY,
    SettingValidationError,
    get_all_settings,
    get_default_settings,
    get_setting,
    reset_settings,
    update_settings,
    validate_setting_value,
)
from backend.db.videos_repo import get_cache_reference_snapshot
from backend.windows_startup import WindowsStartupError

_DEFAULT_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


class SettingsResponse(BaseModel):
    settings: dict[str, Any]
    defaults: dict[str, Any]


class SettingsPatchIn(BaseModel):
    settings: dict[str, Any] = Field(default_factory=dict)


class SettingsResetIn(BaseModel):
    keys: list[str] | None = None


class WindowBoundsIn(BaseModel):
    width: int
    height: int


class WindowBoundsResponse(BaseModel):
    saved: bool
    settings: dict[str, Any]


class EncoderStatusResponse(BaseModel):
    available: bool
    codec: str | None
    label: str
    is_hardware: bool
    hwaccel: str | None
    mode: str
    active_codec: str | None
    active_label: str


class OrphanedCacheStatsResponse(BaseModel):
    orphan_file_count: int
    orphan_library_dir_count: int
    reclaimable_bytes: int
    skipped_active_libraries: list[int]


class OrphanedCacheCleanupResponse(BaseModel):
    deleted_file_count: int
    deleted_dir_count: int
    freed_bytes: int
    skipped_locked_count: int
    skipped_active_libraries: list[int]


def build_settings_router(
    db_path: Path,
    loopback_hosts: Collection[str] = _DEFAULT_LOOPBACK_HOSTS,
    encoder_status_provider: Callable[[], dict[str, Any]] | None = None,
    startup_sync_fn: Callable[[bool], None] | None = None,
    cache_dir: Path | None = None,
    active_libraries_provider: Callable[[], set[int]] | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/settings", tags=["settings"])

    @router.get("", response_model=SettingsResponse)
    def api_get_settings() -> SettingsResponse:
        return SettingsResponse(
            settings=get_all_settings(db_path),
            defaults=get_default_settings(),
        )

    @router.get("/encoder", response_model=EncoderStatusResponse)
    def api_get_encoder_status() -> EncoderStatusResponse:
        mode = str(get_setting(db_path, "media.hardware_accel"))
        if encoder_status_provider is None:
            return EncoderStatusResponse(
                available=False,
                codec=None,
                label="Unknown",
                is_hardware=False,
                hwaccel=None,
                mode=mode,
                active_codec=None,
                active_label="Unknown",
            )
        info = encoder_status_provider()
        return EncoderStatusResponse(**info)

    @router.get("/cache/orphans", response_model=OrphanedCacheStatsResponse)
    def api_get_orphaned_cache() -> OrphanedCacheStatsResponse:
        if cache_dir is None:
            return OrphanedCacheStatsResponse(
                orphan_file_count=0,
                orphan_library_dir_count=0,
                reclaimable_bytes=0,
                skipped_active_libraries=[],
            )
        snapshot = get_cache_reference_snapshot(db_path)
        active_ids = (
            active_libraries_provider() if active_libraries_provider is not None else set()
        )
        stats = scan_orphaned_cache(cache_dir, snapshot, active_ids)
        return OrphanedCacheStatsResponse(
            orphan_file_count=stats.orphan_file_count,
            orphan_library_dir_count=stats.orphan_library_dir_count,
            reclaimable_bytes=stats.reclaimable_bytes,
            skipped_active_libraries=list(stats.skipped_active_libraries),
        )

    @router.post("/cache/orphans/cleanup", response_model=OrphanedCacheCleanupResponse)
    def api_cleanup_orphaned_cache() -> OrphanedCacheCleanupResponse:
        if cache_dir is None:
            return OrphanedCacheCleanupResponse(
                deleted_file_count=0,
                deleted_dir_count=0,
                freed_bytes=0,
                skipped_locked_count=0,
                skipped_active_libraries=[],
            )
        snapshot = get_cache_reference_snapshot(db_path)
        active_ids = (
            active_libraries_provider() if active_libraries_provider is not None else set()
        )
        result = cleanup_orphaned_cache(cache_dir, snapshot, active_ids)
        return OrphanedCacheCleanupResponse(
            deleted_file_count=result.deleted_file_count,
            deleted_dir_count=result.deleted_dir_count,
            freed_bytes=result.freed_bytes,
            skipped_locked_count=result.skipped_locked_count,
            skipped_active_libraries=list(result.skipped_active_libraries),
        )

    @router.patch("", response_model=SettingsResponse)
    def api_patch_settings(payload: SettingsPatchIn) -> SettingsResponse:
        try:
            for key, value in payload.settings.items():
                validate_setting_value(key, value)
        except SettingValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

        if "app.start_on_login" in payload.settings and startup_sync_fn is not None:
            try:
                startup_sync_fn(bool(payload.settings["app.start_on_login"]))
            except WindowsStartupError as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=str(exc),
                ) from exc

        try:
            updated = update_settings(db_path, payload.settings)
        except SettingValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
        return SettingsResponse(
            settings=updated,
            defaults=get_default_settings(),
        )

    @router.post("/window", response_model=WindowBoundsResponse)
    def api_save_window_bounds(
        payload: WindowBoundsIn,
        request: Request,
    ) -> WindowBoundsResponse:
        client_host = request.client.host if request.client else None
        if client_host not in loopback_hosts:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Window size updates are only allowed from localhost.",
            )
        if not get_setting(db_path, "app.remember_window_size"):
            return WindowBoundsResponse(
                saved=False,
                settings=get_all_settings(db_path),
            )
        try:
            updated = update_settings(
                db_path,
                {
                    "app.window_width": payload.width,
                    "app.window_height": payload.height,
                },
            )
        except SettingValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
        return WindowBoundsResponse(saved=True, settings=updated)

    @router.post("/reset", response_model=SettingsResponse)
    def api_reset_settings(
        payload: SettingsResetIn | None = None,
    ) -> SettingsResponse:
        keys = payload.keys if payload is not None else None
        if keys is not None:
            for key in keys:
                if key not in SETTINGS_REGISTRY:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail=f"Unknown setting key: {key!r}",
                    )

        resetting_startup = keys is None or "app.start_on_login" in keys
        if (
            resetting_startup
            and startup_sync_fn is not None
            and bool(get_setting(db_path, "app.start_on_login"))
        ):
            try:
                startup_sync_fn(False)
            except WindowsStartupError as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=str(exc),
                ) from exc

        try:
            updated = reset_settings(db_path, keys)
        except SettingValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc
        return SettingsResponse(
            settings=updated,
            defaults=get_default_settings(),
        )

    return router
