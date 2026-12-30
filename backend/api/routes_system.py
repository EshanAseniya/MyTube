from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from backend.system_dialogs import FolderPickerError, pick_folder_dialog

FolderPickerFn = Callable[[str | None], str | None]

_DEFAULT_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


class PickFolderIn(BaseModel):
    initial_dir: str | None = None


class PickFolderOut(BaseModel):
    path: str | None
    cancelled: bool


def build_system_router(
    folder_picker: FolderPickerFn | None = None,
    loopback_hosts: frozenset[str] = _DEFAULT_LOOPBACK_HOSTS,
) -> APIRouter:
    router = APIRouter(prefix="/api/system", tags=["system"])
    picker: FolderPickerFn = (
        folder_picker if folder_picker is not None else pick_folder_dialog
    )

    @router.post("/pick-folder", response_model=PickFolderOut)
    def api_pick_folder(
        request: Request,
        payload: PickFolderIn | None = None,
    ) -> PickFolderOut:
        client_host = request.client.host if request.client else None
        if client_host not in loopback_hosts:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Folder picker is only allowed from localhost.",
            )
        initial_dir = payload.initial_dir if payload is not None else None
        try:
            chosen = picker(initial_dir)
        except FolderPickerError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "picker_unavailable", "message": str(exc)},
            ) from exc
        return PickFolderOut(path=chosen, cancelled=chosen is None)

    return router
