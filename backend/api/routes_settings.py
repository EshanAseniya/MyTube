from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from backend.db.settings_repo import (
    SettingValidationError,
    get_all_settings,
    get_default_settings,
    reset_settings,
    update_settings,
)


class SettingsResponse(BaseModel):
    settings: dict[str, Any]
    defaults: dict[str, Any]


class SettingsPatchIn(BaseModel):
    settings: dict[str, Any] = Field(default_factory=dict)


class SettingsResetIn(BaseModel):
    keys: list[str] | None = None


def build_settings_router(db_path: Path) -> APIRouter:
    router = APIRouter(prefix="/api/settings", tags=["settings"])

    @router.get("", response_model=SettingsResponse)
    def api_get_settings() -> SettingsResponse:
        return SettingsResponse(
            settings=get_all_settings(db_path),
            defaults=get_default_settings(),
        )

    @router.patch("", response_model=SettingsResponse)
    def api_patch_settings(payload: SettingsPatchIn) -> SettingsResponse:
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

    @router.post("/reset", response_model=SettingsResponse)
    def api_reset_settings(
        payload: SettingsResetIn | None = None,
    ) -> SettingsResponse:
        keys = payload.keys if payload is not None else None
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
