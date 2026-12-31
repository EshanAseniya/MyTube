from __future__ import annotations

import os
import secrets
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from backend.db.libraries_repo import get_library
from backend.db.settings_repo import get_setting
from backend.db.videos_repo import (
    UNSET,
    BulkMode,
    BulkTaxonomyOp,
    DeletedVideoCacheRef,
    InvalidTaxonomyReferenceError,
    MatchMode,
    SortMode,
    VideoNotFoundError,
    VideoQuery,
    VideoRecord,
    WatchStatus,
    WatchStatusFilter,
    bulk_update_videos,
    delete_missing_videos,
    delete_video,
    get_video,
    list_videos,
    reorder_videos,
    set_video_thumb_path,
    update_video_metadata,
)
from backend.media.interfaces import MediaProcessor

if TYPE_CHECKING:
    from backend.media.preview_queue import PreviewQueueManager


class TaxonomyRefOut(BaseModel):
    id: int
    name: str


class VideoOut(BaseModel):
    id: int
    library_id: int
    folder_id: int | None
    file_path: str
    filename: str
    title: str
    file_size: int
    mtime: float
    duration: float | None
    width: int | None
    height: int | None
    video_codec: str | None
    audio_codec: str | None
    channel_id: int | None
    channel_name: str | None
    categories: list[TaxonomyRefOut]
    tags: list[TaxonomyRefOut]
    people: list[TaxonomyRefOut]
    thumb_url: str | None
    preview_url: str | None
    preview_status: str
    sort_order: int | None
    resume_position: float
    watch_count: int
    watch_status: str
    last_watched_at: str | None
    is_missing: bool
    added_at: str
    updated_at: str


class VideoUpdateIn(BaseModel):
    title: str | None = None
    channel_id: int | None = None
    category_ids: list[int] | None = None
    tag_ids: list[int] | None = None
    person_ids: list[int] | None = None
    watch_status: WatchStatus | None = None
    sort_order: int | None = None


class VideoOrderItemIn(BaseModel):
    video_id: int
    sort_order: int | None = None


class ReorderVideosIn(BaseModel):
    ordered_video_ids: list[int] | None = None
    items: list[VideoOrderItemIn] | None = None
    reset_video_ids: list[int] | None = None


class ReorderVideosOut(BaseModel):
    updated_count: int
    videos: list[VideoOut]


class BulkTaxonomyOpIn(BaseModel):
    mode: BulkMode = "add"
    ids: list[int] = Field(default_factory=list)


class BulkUpdateVideosIn(BaseModel):
    video_ids: list[int] = Field(..., min_length=1)
    tags: BulkTaxonomyOpIn | None = None
    people: BulkTaxonomyOpIn | None = None
    categories: BulkTaxonomyOpIn | None = None
    channel_id: int | None = None
    watch_status: WatchStatus | None = None


class BulkUpdateVideosOut(BaseModel):
    updated_count: int
    videos: list[VideoOut]


class ThumbnailCandidatesIn(BaseModel):
    randomize: bool = False


class PreviewRegenerateIn(BaseModel):
    randomize: bool = False


class ThumbnailCandidateOut(BaseModel):
    index: int
    timestamp: float
    url: str


class ThumbnailCandidatesOut(BaseModel):
    video_id: int
    candidates: list[ThumbnailCandidateOut]


class ThumbnailSelectIn(BaseModel):
    candidate_index: int = Field(..., ge=0, le=4)


class PurgeMissingOut(BaseModel):
    removed_count: int
    removed_ids: list[int]


def _remove_video_cache_files(
    cache_dir: Path,
    library_id: int,
    ref: DeletedVideoCacheRef,
) -> None:
    cache_root = cache_dir.resolve()
    for rel in (ref.thumb_path, ref.preview_path):
        if not rel:
            continue
        try:
            target = (cache_root / rel).resolve()
            if target.is_relative_to(cache_root) and target.is_file():
                target.unlink(missing_ok=True)
        except OSError:
            pass
    candidates_dir = (
        cache_root / str(library_id) / "thumbs" / "candidates" / str(ref.video_id)
    ).resolve()
    if candidates_dir.is_relative_to(cache_root) and candidates_dir.is_dir():
        shutil.rmtree(candidates_dir, ignore_errors=True)


def _to_video_out(record: VideoRecord) -> VideoOut:
    thumb_url = (
        f"/cache/{record.thumb_path}?v={record.thumb_version}"
        if record.thumb_path
        else None
    )
    preview_url = (
        f"/cache/{record.preview_path}?v={record.preview_version}"
        if record.preview_path
        else None
    )
    return VideoOut(
        id=record.id,
        library_id=record.library_id,
        folder_id=record.folder_id,
        file_path=record.file_path,
        filename=record.filename,
        title=record.title,
        file_size=record.file_size,
        mtime=record.mtime,
        duration=record.duration,
        width=record.width,
        height=record.height,
        video_codec=record.video_codec,
        audio_codec=record.audio_codec,
        channel_id=record.channel_id,
        channel_name=record.channel_name,
        categories=[TaxonomyRefOut(id=c.id, name=c.name) for c in record.categories],
        tags=[TaxonomyRefOut(id=t.id, name=t.name) for t in record.tags],
        people=[TaxonomyRefOut(id=p.id, name=p.name) for p in record.people],
        thumb_url=thumb_url,
        preview_url=preview_url,
        preview_status=record.preview_status,
        sort_order=record.sort_order,
        resume_position=record.resume_position,
        watch_count=record.watch_count,
        watch_status=record.watch_status,
        last_watched_at=record.last_watched_at,
        is_missing=record.is_missing,
        added_at=record.added_at,
        updated_at=record.updated_at,
    )


def build_videos_router(
    db_path: Path,
    cache_dir: Path,
    processor: MediaProcessor,
    preview_queue: PreviewQueueManager | None = None,
) -> APIRouter:
    router = APIRouter(
        prefix="/api/libraries/{library_id}/videos",
        tags=["videos"],
    )

    def _require_library(library_id: int) -> None:
        if get_library(db_path, library_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Library {library_id} not found",
            )

    @router.get("", response_model=list[VideoOut])
    def api_list_videos(
        library_id: int,
        q: str | None = None,
        tag_ids: list[int] = Query(default=[]),
        person_ids: list[int] = Query(default=[]),
        category_ids: list[int] = Query(default=[]),
        match_mode: MatchMode = "and",
        channel_id: int | None = None,
        watch_status: WatchStatusFilter = "all",
        sort: SortMode = "recently_added",
        random_seed: int | None = None,
    ) -> list[VideoOut]:
        _require_library(library_id)
        query = VideoQuery(
            search=q,
            tag_ids=tuple(tag_ids),
            person_ids=tuple(person_ids),
            category_ids=tuple(category_ids),
            match_mode=match_mode,
            channel_id=channel_id,
            watch_status=watch_status,
            sort=sort,
            random_seed=random_seed,
        )
        return [_to_video_out(row) for row in list_videos(db_path, library_id, query)]

    @router.post("/bulk", response_model=BulkUpdateVideosOut)
    def api_bulk_update_videos(
        library_id: int,
        payload: BulkUpdateVideosIn,
    ) -> BulkUpdateVideosOut:
        _require_library(library_id)
        fields = payload.model_fields_set
        if "tags" in fields and payload.tags is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="tags cannot be null; use mode='replace' with ids=[] to clear",
            )
        if "people" in fields and payload.people is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="people cannot be null; use mode='replace' with ids=[] to clear",
            )
        if "categories" in fields and payload.categories is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="categories cannot be null; use mode='replace' with ids=[] to clear",
            )
        if "watch_status" in fields and payload.watch_status is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="watch_status cannot be null",
            )

        tags_op = (
            BulkTaxonomyOp(mode=payload.tags.mode, ids=tuple(payload.tags.ids))
            if payload.tags is not None
            else None
        )
        people_op = (
            BulkTaxonomyOp(mode=payload.people.mode, ids=tuple(payload.people.ids))
            if payload.people is not None
            else None
        )
        categories_op = (
            BulkTaxonomyOp(
                mode=payload.categories.mode, ids=tuple(payload.categories.ids)
            )
            if payload.categories is not None
            else None
        )
        try:
            updated = bulk_update_videos(
                db_path,
                library_id,
                payload.video_ids,
                tags=tags_op,
                people=people_op,
                categories=categories_op,
                channel_id=payload.channel_id if "channel_id" in fields else UNSET,
                watch_status=payload.watch_status if "watch_status" in fields else UNSET,
            )
        except VideoNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except (InvalidTaxonomyReferenceError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        return BulkUpdateVideosOut(
            updated_count=len(updated),
            videos=[_to_video_out(row) for row in updated],
        )

    @router.put("/order", response_model=ReorderVideosOut)
    def api_reorder_videos(
        library_id: int,
        payload: ReorderVideosIn,
    ) -> ReorderVideosOut:
        _require_library(library_id)
        try:
            updated = reorder_videos(
                db_path,
                library_id,
                ordered_video_ids=payload.ordered_video_ids,
                items=(
                    [(item.video_id, item.sort_order) for item in payload.items]
                    if payload.items is not None
                    else None
                ),
                reset_video_ids=payload.reset_video_ids,
            )
        except VideoNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        return ReorderVideosOut(
            updated_count=len(updated),
            videos=[_to_video_out(row) for row in updated],
        )

    @router.get("/{video_id}", response_model=VideoOut)
    def api_get_video(library_id: int, video_id: int) -> VideoOut:
        _require_library(library_id)
        record = get_video(db_path, library_id, video_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Video {video_id} not found in library {library_id}",
            )
        return _to_video_out(record)

    @router.patch("/{video_id}", response_model=VideoOut)
    def api_update_video(
        library_id: int,
        video_id: int,
        payload: VideoUpdateIn,
    ) -> VideoOut:
        _require_library(library_id)
        fields = payload.model_fields_set
        if "category_ids" in fields and payload.category_ids is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="category_ids cannot be null; pass [] to clear",
            )
        if "tag_ids" in fields and payload.tag_ids is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="tag_ids cannot be null; pass [] to clear",
            )
        if "person_ids" in fields and payload.person_ids is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="person_ids cannot be null; pass [] to clear",
            )
        try:
            updated = update_video_metadata(
                db_path,
                library_id,
                video_id,
                title=payload.title if "title" in fields else UNSET,
                channel_id=payload.channel_id if "channel_id" in fields else UNSET,
                category_ids=payload.category_ids if "category_ids" in fields else UNSET,
                tag_ids=payload.tag_ids if "tag_ids" in fields else UNSET,
                person_ids=payload.person_ids if "person_ids" in fields else UNSET,
                watch_status=payload.watch_status if "watch_status" in fields else UNSET,
                sort_order=payload.sort_order if "sort_order" in fields else UNSET,
            )
        except VideoNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except (InvalidTaxonomyReferenceError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        return _to_video_out(updated)

    @router.post(
        "/{video_id}/thumbnail/candidates",
        response_model=ThumbnailCandidatesOut,
    )
    def api_extract_thumbnail_candidates(
        library_id: int,
        video_id: int,
        payload: ThumbnailCandidatesIn | None = None,
    ) -> ThumbnailCandidatesOut:
        _require_library(library_id)
        record = get_video(db_path, library_id, video_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Video {video_id} not found in library {library_id}",
            )

        randomize = payload.randomize if payload is not None else False
        candidates_dir = (
            cache_dir / str(library_id) / "thumbs" / "candidates" / str(video_id)
        )
        result = processor.extract_thumbnail_candidates(
            Path(record.file_path),
            candidates_dir,
            duration=record.duration,
            count=5,
            randomize=randomize,
        )
        if not result.ok:
            code = result.error_code
            detail = result.error_message or "Failed to extract candidate frames"
            if code == "binary_missing":
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail
                )
            if code == "file_missing":
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail=detail
                )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=detail
            )

        nonce = f"{int(time.time() * 1000)}_{secrets.token_hex(4)}"
        return ThumbnailCandidatesOut(
            video_id=video_id,
            candidates=[
                ThumbnailCandidateOut(
                    index=item.index,
                    timestamp=item.timestamp,
                    url=(
                        f"/cache/{library_id}/thumbs/candidates/{video_id}/"
                        f"{item.output_path.name}?v={nonce}"
                    ),
                )
                for item in result.candidates
            ],
        )

    @router.post("/{video_id}/preview/regenerate", response_model=VideoOut)
    def api_regenerate_video_preview(
        library_id: int,
        video_id: int,
        payload: PreviewRegenerateIn | None = None,
    ) -> VideoOut:
        _require_library(library_id)
        if not bool(get_setting(db_path, "media.previews_enabled")):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "previews_disabled",
                    "message": "Hover preview generation is disabled in Settings.",
                },
            )
        if preview_queue is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={
                    "code": "queue_unavailable",
                    "message": "Preview queue is not available",
                },
            )

        randomize = payload.randomize if payload is not None else False
        result = preview_queue.regenerate_single_video(
            library_id,
            video_id,
            randomize=randomize,
        )
        if not result.ok:
            code = result.error_code or "preview_failed"
            message = result.error_message or "Failed to regenerate hover preview"
            if code == "binary_missing":
                http_status = status.HTTP_503_SERVICE_UNAVAILABLE
            elif code == "file_missing":
                http_status = status.HTTP_409_CONFLICT
            elif code == "video_not_found":
                http_status = status.HTTP_404_NOT_FOUND
            else:
                http_status = status.HTTP_500_INTERNAL_SERVER_ERROR
            raise HTTPException(
                status_code=http_status,
                detail={"code": code, "message": message},
            )

        updated = get_video(db_path, library_id, video_id)
        if updated is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "video_not_found",
                    "message": f"Video {video_id} not found in library {library_id}",
                },
            )
        return _to_video_out(updated)

    @router.post("/{video_id}/thumbnail/select", response_model=VideoOut)
    def api_select_thumbnail_candidate(
        library_id: int,
        video_id: int,
        payload: ThumbnailSelectIn,
    ) -> VideoOut:
        _require_library(library_id)
        record = get_video(db_path, library_id, video_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Video {video_id} not found in library {library_id}",
            )

        candidate_path = (
            cache_dir
            / str(library_id)
            / "thumbs"
            / "candidates"
            / str(video_id)
            / f"frame_{payload.candidate_index}.jpg"
        )
        if not candidate_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Candidate frame {payload.candidate_index} not found",
            )

        thumbs_dir = cache_dir / str(library_id) / "thumbs"
        thumbs_dir.mkdir(parents=True, exist_ok=True)
        dest_path = thumbs_dir / f"{video_id}.jpg"
        temp_path = thumbs_dir / f"{video_id}.tmp.jpg"
        shutil.copyfile(candidate_path, temp_path)
        os.replace(temp_path, dest_path)

        rel_thumb_path = f"{library_id}/thumbs/{video_id}.jpg"
        set_video_thumb_path(
            db_path,
            library_id=library_id,
            video_id=video_id,
            thumb_path=rel_thumb_path,
        )
        updated = get_video(db_path, library_id, video_id)
        assert updated is not None
        return _to_video_out(updated)

    @router.delete("/missing", response_model=PurgeMissingOut)
    def api_delete_missing_videos(library_id: int) -> PurgeMissingOut:
        _require_library(library_id)
        removed = delete_missing_videos(db_path, library_id)
        for ref in removed:
            _remove_video_cache_files(cache_dir, library_id, ref)
        return PurgeMissingOut(
            removed_count=len(removed),
            removed_ids=[ref.video_id for ref in removed],
        )

    @router.delete("/{video_id}", status_code=status.HTTP_204_NO_CONTENT)
    def api_delete_video(library_id: int, video_id: int) -> Response:
        _require_library(library_id)
        try:
            ref = delete_video(db_path, library_id, video_id)
        except VideoNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        _remove_video_cache_files(cache_dir, library_id, ref)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router
