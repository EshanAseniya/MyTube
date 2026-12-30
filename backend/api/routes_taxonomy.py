from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator

from backend.db.libraries_repo import get_library
from backend.db.taxonomy_repo import (
    TaxonomyConflictError,
    TaxonomyItemRecord,
    TaxonomyKind,
    TaxonomyNotFoundError,
    create_taxonomy_item,
    delete_taxonomy_item,
    get_library_taxonomy,
    list_taxonomy_items,
    prune_unused_taxonomy,
    rename_taxonomy_item,
)


class TaxonomyItemOut(BaseModel):
    id: int
    library_id: int
    name: str
    video_count: int
    created_at: str


class LibraryTaxonomyOut(BaseModel):
    tags: list[TaxonomyItemOut]
    people: list[TaxonomyItemOut]
    channels: list[TaxonomyItemOut]
    categories: list[TaxonomyItemOut]


class DeletedTaxonomyCountsOut(BaseModel):
    tags: int
    people: int
    channels: int
    categories: int


class PruneUnusedTaxonomyOut(BaseModel):
    deleted_counts: DeletedTaxonomyCountsOut
    total_deleted: int


class TaxonomyNameIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Taxonomy name cannot be blank")
        return cleaned


def _to_item_out(record: TaxonomyItemRecord) -> TaxonomyItemOut:
    return TaxonomyItemOut(
        id=record.id,
        library_id=record.library_id,
        name=record.name,
        video_count=record.video_count,
        created_at=record.created_at,
    )


def build_taxonomy_router(db_path: Path) -> APIRouter:
    router = APIRouter(
        prefix="/api/libraries/{library_id}/taxonomy",
        tags=["taxonomy"],
    )

    def _require_library(library_id: int) -> None:
        if get_library(db_path, library_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Library {library_id} not found",
            )

    @router.get("", response_model=LibraryTaxonomyOut)
    def api_get_library_taxonomy(library_id: int) -> LibraryTaxonomyOut:
        _require_library(library_id)
        data = get_library_taxonomy(db_path, library_id)
        return LibraryTaxonomyOut(
            tags=[_to_item_out(item) for item in data.tags],
            people=[_to_item_out(item) for item in data.people],
            channels=[_to_item_out(item) for item in data.channels],
            categories=[_to_item_out(item) for item in data.categories],
        )

    @router.get("/{kind}", response_model=list[TaxonomyItemOut])
    def api_list_taxonomy(library_id: int, kind: TaxonomyKind) -> list[TaxonomyItemOut]:
        _require_library(library_id)
        return [_to_item_out(item) for item in list_taxonomy_items(db_path, library_id, kind)]

    @router.post(
        "/{kind}",
        response_model=TaxonomyItemOut,
        status_code=status.HTTP_201_CREATED,
    )
    def api_create_taxonomy(
        library_id: int,
        kind: TaxonomyKind,
        payload: TaxonomyNameIn,
    ) -> TaxonomyItemOut:
        _require_library(library_id)
        try:
            item = create_taxonomy_item(db_path, library_id, kind, payload.name)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        except TaxonomyConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc
        return _to_item_out(item)

    @router.patch("/{kind}/{item_id}", response_model=TaxonomyItemOut)
    def api_rename_taxonomy(
        library_id: int,
        kind: TaxonomyKind,
        item_id: int,
        payload: TaxonomyNameIn,
    ) -> TaxonomyItemOut:
        _require_library(library_id)
        try:
            item = rename_taxonomy_item(db_path, library_id, kind, item_id, payload.name)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        except TaxonomyNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except TaxonomyConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc
        return _to_item_out(item)

    @router.delete("/unused", response_model=PruneUnusedTaxonomyOut)
    def api_prune_unused_taxonomy(
        library_id: int,
        kind: TaxonomyKind | None = Query(default=None),
    ) -> PruneUnusedTaxonomyOut:
        _require_library(library_id)
        result = prune_unused_taxonomy(db_path, library_id, kind=kind)
        return PruneUnusedTaxonomyOut(
            deleted_counts=DeletedTaxonomyCountsOut(
                tags=result.deleted_counts["tags"],
                people=result.deleted_counts["people"],
                channels=result.deleted_counts["channels"],
                categories=result.deleted_counts["categories"],
            ),
            total_deleted=result.total_deleted,
        )

    @router.delete("/{kind}/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
    def api_delete_taxonomy(
        library_id: int,
        kind: TaxonomyKind,
        item_id: int,
    ) -> Response:
        _require_library(library_id)
        deleted = delete_taxonomy_item(db_path, library_id, kind, item_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Item {item_id} not found in {kind} for library {library_id}",
            )
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router
