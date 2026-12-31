from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field, field_validator

from backend.cache_cleanup import remove_library_cache_dir, remove_video_cache_files
from backend.db.libraries_repo import (
    LibraryConflictError,
    LibraryNotFoundError,
    LibraryRecord,
    ViewMode,
    create_library,
    delete_library,
    get_library,
    list_libraries,
    reorder_libraries,
    update_library_with_removed_cache,
)

if TYPE_CHECKING:
    from backend.media.preview_queue import PreviewQueueManager
    from backend.media.scanner import ScanManager


class LibraryFolderOut(BaseModel):
    id: int
    library_id: int
    path: str
    created_at: str


class LibraryOut(BaseModel):
    id: int
    name: str
    auto_seed_channel: bool
    auto_seed_category: bool
    view_mode: str
    sort_order: int | None = None
    folders: list[LibraryFolderOut]
    video_count: int
    missing_count: int
    created_at: str
    updated_at: str


class LibraryCreateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    folders: list[str] = Field(default_factory=list)
    auto_seed_channel: bool = False
    auto_seed_category: bool = False
    view_mode: ViewMode = "flat"

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Library name cannot be blank")
        return cleaned


class LibraryUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    folders: list[str] | None = None
    auto_seed_channel: bool | None = None
    auto_seed_category: bool | None = None
    view_mode: ViewMode | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Library name cannot be blank")
        return cleaned


class ReorderLibrariesIn(BaseModel):
    ordered_library_ids: list[int]


def _to_library_out(record: LibraryRecord) -> LibraryOut:
    return LibraryOut(
        id=record.id,
        name=record.name,
        auto_seed_channel=record.auto_seed_channel,
        auto_seed_category=record.auto_seed_category,
        view_mode=record.view_mode,
        sort_order=record.sort_order,
        folders=[LibraryFolderOut(**asdict(folder)) for folder in record.folders],
        video_count=record.video_count,
        missing_count=record.missing_count,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def build_libraries_router(
    db_path: Path,
    *,
    cache_dir: Path | None = None,
    scan_manager: ScanManager | None = None,
    preview_queue: PreviewQueueManager | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/libraries", tags=["libraries"])

    @router.get("", response_model=list[LibraryOut])
    def api_list_libraries() -> list[LibraryOut]:
        return [_to_library_out(item) for item in list_libraries(db_path)]

    @router.post("", response_model=LibraryOut, status_code=status.HTTP_201_CREATED)
    def api_create_library(payload: LibraryCreateIn) -> LibraryOut:
        try:
            record = create_library(
                db_path,
                name=payload.name,
                folders=payload.folders,
                auto_seed_channel=payload.auto_seed_channel,
                auto_seed_category=payload.auto_seed_category,
                view_mode=payload.view_mode,
            )
        except LibraryConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        return _to_library_out(record)

    @router.put("/order", response_model=list[LibraryOut])
    def api_reorder_libraries(payload: ReorderLibrariesIn) -> list[LibraryOut]:
        try:
            records = reorder_libraries(db_path, payload.ordered_library_ids)
        except LibraryNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        return [_to_library_out(item) for item in records]

    @router.get("/{library_id}", response_model=LibraryOut)
    def api_get_library(library_id: int) -> LibraryOut:
        record = get_library(db_path, library_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Library {library_id} not found",
            )
        return _to_library_out(record)

    @router.patch("/{library_id}", response_model=LibraryOut)
    def api_update_library(library_id: int, payload: LibraryUpdateIn) -> LibraryOut:
        try:
            record, removed_refs = update_library_with_removed_cache(
                db_path,
                library_id,
                name=payload.name,
                folders=payload.folders,
                auto_seed_channel=payload.auto_seed_channel,
                auto_seed_category=payload.auto_seed_category,
                view_mode=payload.view_mode,
            )
        except LibraryNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except LibraryConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        if removed_refs:
            if preview_queue is not None:
                preview_queue.drop_videos(
                    library_id, [ref.video_id for ref in removed_refs]
                )
            if cache_dir is not None:
                for ref in removed_refs:
                    remove_video_cache_files(cache_dir, library_id, ref)
        return _to_library_out(record)

    @router.delete("/{library_id}", status_code=status.HTTP_204_NO_CONTENT)
    def api_delete_library(library_id: int) -> Response:
        if get_library(db_path, library_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Library {library_id} not found",
            )
        if scan_manager is not None:
            scan_manager.cancel_library(library_id)
        if preview_queue is not None:
            preview_queue.cancel_and_wait(library_id)
        deleted = delete_library(db_path, library_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Library {library_id} not found",
            )
        if cache_dir is not None:
            remove_library_cache_dir(cache_dir, library_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router
