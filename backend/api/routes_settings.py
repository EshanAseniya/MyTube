from __future__ import annotations

from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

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


def build_settings_router(
    db_path: Path,
    loopback_hosts: Collection[str] = _DEFAULT_LOOPBACK_HOSTS,
    encoder_status_provider: Callable[[], dict[str, Any]] | None = None,
    startup_sync_fn: Callable[[bool], None] | None = None,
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
