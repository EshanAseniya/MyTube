from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from backend.db.schema import connect
from backend.db.videos_repo import VideoNotFoundError, WatchStatus

WATCHED_RATIO_THRESHOLD = 0.90
WATCHED_REMAINING_SECONDS = 10.0
MIN_DURATION_FOR_REMAINING_RULE = 15.0


@dataclass(frozen=True)
class ViewHistoryEntry:
    id: int
    library_id: int
    video_id: int
    video_title: str
    video_filename: str
    thumb_path: str | None
    thumb_version: int
    video_duration: float | None
    video_watch_status: str
    video_resume_position: float
    video_is_missing: bool
    started_at: str
    ended_at: str | None
    position_seconds: float
    duration_seconds: float | None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _is_positive_finite(value: float | None) -> bool:
    return value is not None and math.isfinite(value) and value > 0.0


def compute_watch_progress_state(
    position_sec: float,
    duration_sec: float | None,
    *,
    eof_reached: bool = False,
) -> tuple[float, WatchStatus]:
    pos = max(0.0, float(position_sec)) if math.isfinite(position_sec) else 0.0
    has_duration = _is_positive_finite(duration_sec)
    if has_duration:
        assert duration_sec is not None
        pos = min(pos, duration_sec)

    if eof_reached:
        final_pos = duration_sec if has_duration and duration_sec is not None else pos
        return (round(float(final_pos), 2), "watched")

    if has_duration:
        assert duration_sec is not None
        ratio = pos / duration_sec
        remaining = duration_sec - pos
        if ratio >= WATCHED_RATIO_THRESHOLD or (
            duration_sec > MIN_DURATION_FOR_REMAINING_RULE
            and pos > 0.0
            and remaining <= WATCHED_REMAINING_SECONDS
        ):
            return (round(pos, 2), "watched")

    return (round(pos, 2), "in_progress")


def compute_start_position(
    resume_position: float,
    duration: float | None,
    watch_status: str,
    *,
    from_start: bool = False,
) -> float:
    if from_start or watch_status == "watched":
        return 0.0
    if not math.isfinite(resume_position) or resume_position <= 0.0:
        return 0.0
    if _is_positive_finite(duration):
        assert duration is not None
        if resume_position / duration >= WATCHED_RATIO_THRESHOLD or (
            duration > MIN_DURATION_FOR_REMAINING_RULE
            and (duration - resume_position) <= WATCHED_REMAINING_SECONDS
        ):
            return 0.0
    return round(float(resume_position), 2)


def start_playback_history(
    db_path: Path,
    *,
    library_id: int,
    video_id: int,
    start_position: float,
    duration: float | None,
) -> int:
    now = _now_iso()
    clean_start = max(0.0, float(start_position)) if math.isfinite(start_position) else 0.0
    clean_duration = float(duration) if _is_positive_finite(duration) else None

    conn = connect(db_path)
    try:
        with conn:
            cursor = conn.execute(
                """
                UPDATE videos
                SET watch_count = watch_count + 1,
                    resume_position = ?,
                    watch_status = 'in_progress',
                    last_watched_at = ?,
                    updated_at = ?
                WHERE library_id = ? AND id = ?
                """,
                (round(clean_start, 2), now, now, library_id, video_id),
            )
            if cursor.rowcount == 0:
                raise VideoNotFoundError(
                    f"Video {video_id} not found in library {library_id}"
                )
            insert = conn.execute(
                """
                INSERT INTO view_history (
                    library_id, video_id, started_at, ended_at,
                    position_seconds, duration_seconds
                )
                VALUES (?, ?, ?, NULL, ?, ?)
                """,
                (library_id, video_id, now, round(clean_start, 2), clean_duration),
            )
            return int(insert.lastrowid)
    finally:
        conn.close()


def update_playback_progress(
    db_path: Path,
    *,
    library_id: int,
    video_id: int,
    history_id: int,
    position_seconds: float | None,
    duration_seconds: float | None = None,
    eof_reached: bool = False,
    finished: bool = False,
) -> WatchStatus | None:
    now = _now_iso()
    conn = connect(db_path)
    try:
        with conn:
            row = conn.execute(
                """
                SELECT duration, resume_position, watch_status
                FROM videos
                WHERE library_id = ? AND id = ?
                """,
                (library_id, video_id),
            ).fetchone()
            if row is None:
                return None

            existing_duration = (
                float(row["duration"]) if row["duration"] is not None else None
            )
            effective_duration = (
                float(duration_seconds)
                if _is_positive_finite(duration_seconds)
                else existing_duration
            )

            if position_seconds is not None or eof_reached:
                raw_pos = (
                    float(position_seconds)
                    if position_seconds is not None
                    else float(row["resume_position"])
                )
                clamped_pos, new_status = compute_watch_progress_state(
                    raw_pos,
                    effective_duration,
                    eof_reached=eof_reached,
                )
                conn.execute(
                    """
                    UPDATE videos
                    SET resume_position = ?,
                        watch_status = ?,
                        duration = COALESCE(duration, ?),
                        last_watched_at = ?,
                        updated_at = ?
                    WHERE library_id = ? AND id = ?
                    """,
                    (
                        clamped_pos,
                        new_status,
                        effective_duration if _is_positive_finite(effective_duration) else None,
                        now,
                        now,
                        library_id,
                        video_id,
                    ),
                )
                if finished:
                    conn.execute(
                        """
                        UPDATE view_history
                        SET position_seconds = ?,
                            duration_seconds = COALESCE(?, duration_seconds),
                            ended_at = ?
                        WHERE library_id = ? AND id = ? AND video_id = ?
                        """,
                        (
                            clamped_pos,
                            effective_duration if _is_positive_finite(effective_duration) else None,
                            now,
                            library_id,
                            history_id,
                            video_id,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE view_history
                        SET position_seconds = ?,
                            duration_seconds = COALESCE(?, duration_seconds)
                        WHERE library_id = ? AND id = ? AND video_id = ?
                        """,
                        (
                            clamped_pos,
                            effective_duration if _is_positive_finite(effective_duration) else None,
                            library_id,
                            history_id,
                            video_id,
                        ),
                    )
                return new_status

            if finished:
                conn.execute(
                    """
                    UPDATE view_history
                    SET ended_at = ?
                    WHERE library_id = ? AND id = ? AND video_id = ?
                    """,
                    (now, library_id, history_id, video_id),
                )
            current_status = str(row["watch_status"])
            if current_status in {"unwatched", "in_progress", "watched"}:
                return current_status  # type: ignore[return-value]
            return "in_progress"
    finally:
        conn.close()


def list_view_history(
    db_path: Path,
    library_id: int,
    *,
    limit: int = 100,
    offset: int = 0,
    search: str | None = None,
) -> list[ViewHistoryEntry]:
    safe_limit = max(1, min(int(limit), 500))
    safe_offset = max(0, int(offset))
    conditions: list[str] = ["vh.library_id = ?"]
    params: list[object] = [library_id]

    if search is not None and search.strip():
        pattern = f"%{_escape_like(search.strip())}%"
        conditions.append(
            "(v.title LIKE ? ESCAPE '\\' OR v.filename LIKE ? ESCAPE '\\')"
        )
        params.extend([pattern, pattern])

    where_sql = " AND ".join(conditions)
    params.extend([safe_limit, safe_offset])

    conn = connect(db_path)
    try:
        rows = conn.execute(
            f"""
            SELECT
                vh.id,
                vh.library_id,
                vh.video_id,
                v.title AS video_title,
                v.filename AS video_filename,
                v.thumb_path,
                v.thumb_version,
                v.duration AS video_duration,
                v.watch_status AS video_watch_status,
                v.resume_position AS video_resume_position,
                v.is_missing AS video_is_missing,
                vh.started_at,
                vh.ended_at,
                vh.position_seconds,
                vh.duration_seconds
            FROM view_history vh
            JOIN videos v
                ON v.id = vh.video_id AND v.library_id = vh.library_id
            WHERE {where_sql}
            ORDER BY vh.started_at DESC, vh.id DESC
            LIMIT ? OFFSET ?
            """,
            params,
        ).fetchall()
        return [
            ViewHistoryEntry(
                id=int(row["id"]),
                library_id=int(row["library_id"]),
                video_id=int(row["video_id"]),
                video_title=str(row["video_title"]),
                video_filename=str(row["video_filename"]),
                thumb_path=str(row["thumb_path"]) if row["thumb_path"] is not None else None,
                thumb_version=int(row["thumb_version"]),
                video_duration=float(row["video_duration"]) if row["video_duration"] is not None else None,
                video_watch_status=str(row["video_watch_status"]),
                video_resume_position=float(row["video_resume_position"]),
                video_is_missing=bool(row["video_is_missing"]),
                started_at=str(row["started_at"]),
                ended_at=str(row["ended_at"]) if row["ended_at"] is not None else None,
                position_seconds=float(row["position_seconds"]),
                duration_seconds=(
                    float(row["duration_seconds"])
                    if row["duration_seconds"] is not None
                    else None
                ),
            )
            for row in rows
        ]
    finally:
        conn.close()


def delete_view_history_entry(
    db_path: Path,
    library_id: int,
    history_id: int,
) -> bool:
    conn = connect(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "DELETE FROM view_history WHERE library_id = ? AND id = ?",
                (library_id, history_id),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()


def clear_library_view_history(db_path: Path, library_id: int) -> int:
    conn = connect(db_path)
    try:
        with conn:
            cursor = conn.execute(
                "DELETE FROM view_history WHERE library_id = ?",
                (library_id,),
            )
            return int(cursor.rowcount)
    finally:
        conn.close()
