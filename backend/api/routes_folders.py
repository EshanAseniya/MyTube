from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from backend.api.routes_videos import VideoOut, _to_video_out
from backend.db.folders_repo import (
    BrowseFolderItem,
    FolderMetadataRecord,
    FolderNotFoundError,
    InvalidCoverVideoError,
    browse_library,
    reorder_folders,
    upsert_folder_metadata,
)
from backend.db.libraries_repo import LibraryNotFoundError, get_library
from backend.db.videos_repo import UNSET


class BreadcrumbOut(BaseModel):
    name: str
    raw_name: str
    relative_path: str
    root_folder_id: int | None


class BrowseFolderOut(BaseModel):
    library_id: int
    root_folder_id: int
    relative_path: str
    raw_name: str
    display_name: str
    sort_order: int | None
    node_type: str
    extra_json: Any | None
    video_count: int
    watched_count: int
    missing_count: int
    pinned_cover_video_id: int | None
    cover_video_id: int | None
    thumbnail_url: str | None
    preview_url: str | None
    preview_version: int | None


class BrowseResponseOut(BaseModel):
    library_id: int
    root_folder_id: int | None
    path: str
    breadcrumbs: list[BreadcrumbOut]
    folders: list[BrowseFolderOut]
    videos: list[VideoOut]


class FolderMetadataOut(BaseModel):
    library_id: int
    root_folder_id: int
    relative_path: str
    display_name: str | None
    sort_order: int | None
    cover_video_id: int | None
    node_type: str
    extra_json: Any | None
    created_at: str | None
    updated_at: str | None


class FolderMetadataPatchIn(BaseModel):
    root_folder_id: int
    relative_path: str
    display_name: str | None = None
    sort_order: int | None = None
    cover_video_id: int | None = None
    node_type: str | None = None
    extra_json: Any | None = None


class FolderOrderItemIn(BaseModel):
    relative_path: str
    sort_order: int | None = None


class ReorderFoldersIn(BaseModel):
    root_folder_id: int
    ordered_paths: list[str] | None = None
    items: list[FolderOrderItemIn] | None = None
    reset: bool = False
    parent_path: str = ""


class ReorderFoldersOut(BaseModel):
    updated_count: int
    folders: list[FolderMetadataOut]


def _to_folder_meta_out(record: FolderMetadataRecord) -> FolderMetadataOut:
    return FolderMetadataOut(
        library_id=record.library_id,
        root_folder_id=record.root_folder_id,
        relative_path=record.relative_path,
        display_name=record.display_name,
        sort_order=record.sort_order,
        cover_video_id=record.cover_video_id,
        node_type=record.node_type,
        extra_json=record.extra_json,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _to_browse_folder_out(item: BrowseFolderItem) -> BrowseFolderOut:
    return BrowseFolderOut(
        library_id=item.library_id,
        root_folder_id=item.root_folder_id,
        relative_path=item.relative_path,
        raw_name=item.raw_name,
        display_name=item.display_name,
        sort_order=item.sort_order,
        node_type=item.node_type,
        extra_json=item.extra_json,
        video_count=item.video_count,
        watched_count=item.watched_count,
        missing_count=item.missing_count,
        pinned_cover_video_id=item.pinned_cover_video_id,
        cover_video_id=item.cover_video_id,
        thumbnail_url=item.thumbnail_url,
        preview_url=item.preview_url,
        preview_version=item.preview_version,
    )


def build_folders_router(db_path: Path) -> APIRouter:
    router = APIRouter(prefix="/api/libraries/{library_id}", tags=["folders"])

    def _require_library(library_id: int) -> None:
        if get_library(db_path, library_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Library {library_id} not found",
            )

    @router.get("/browse", response_model=BrowseResponseOut)
    def api_browse_library(
        library_id: int,
        path: str = Query(default=""),
        root_folder_id: int | None = Query(default=None),
        q: str | None = Query(default=None),
    ) -> BrowseResponseOut:
        _require_library(library_id)
        try:
            result = browse_library(
                db_path,
                library_id,
                path=path,
                root_folder_id=root_folder_id,
                search=q,
            )
        except (LibraryNotFoundError, FolderNotFoundError) as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        return BrowseResponseOut(
            library_id=result.library_id,
            root_folder_id=result.root_folder_id,
            path=result.path,
            breadcrumbs=[
                BreadcrumbOut(
                    name=b.name,
                    raw_name=b.raw_name,
                    relative_path=b.relative_path,
                    root_folder_id=b.root_folder_id,
                )
                for b in result.breadcrumbs
            ],
            folders=[_to_browse_folder_out(f) for f in result.folders],
            videos=[_to_video_out(v) for v in result.videos],
        )

    @router.patch("/folders", response_model=FolderMetadataOut)
    def api_update_folder_metadata(
        library_id: int,
        payload: FolderMetadataPatchIn,
    ) -> FolderMetadataOut:
        _require_library(library_id)
        fields = payload.model_fields_set
        try:
            record = upsert_folder_metadata(
                db_path,
                library_id,
                payload.root_folder_id,
                payload.relative_path,
                display_name=payload.display_name if "display_name" in fields else UNSET,
                sort_order=payload.sort_order if "sort_order" in fields else UNSET,
                cover_video_id=(
                    payload.cover_video_id if "cover_video_id" in fields else UNSET
                ),
                node_type=payload.node_type if "node_type" in fields else UNSET,
                extra_json=payload.extra_json if "extra_json" in fields else UNSET,
            )
        except (LibraryNotFoundError, FolderNotFoundError) as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except (InvalidCoverVideoError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        return _to_folder_meta_out(record)

    @router.put("/folders/order", response_model=ReorderFoldersOut)
    def api_reorder_folders(
        library_id: int,
        payload: ReorderFoldersIn,
    ) -> ReorderFoldersOut:
        _require_library(library_id)
        try:
            updated = reorder_folders(
                db_path,
                library_id,
                payload.root_folder_id,
                ordered_paths=payload.ordered_paths,
                items=(
                    [(item.relative_path, item.sort_order) for item in payload.items]
                    if payload.items is not None
                    else None
                ),
                reset=payload.reset,
                parent_path=payload.parent_path,
            )
        except (LibraryNotFoundError, FolderNotFoundError) as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        return ReorderFoldersOut(
            updated_count=len(updated),
            folders=[_to_folder_meta_out(rec) for rec in updated],
        )

    return router
