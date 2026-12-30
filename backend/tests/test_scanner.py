from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.db.libraries_repo import create_library
from backend.db.schema import connect, init_db
from backend.db.videos_repo import list_videos
from backend.media.interfaces import ProbeResult, ThumbnailResult
from backend.media.scanner import scan_library


class FakeMediaProcessor:
    def __init__(self, *, missing_binaries: bool = False) -> None:
        self.missing_binaries = missing_binaries
        self.probe_calls: list[Path] = []
        self.thumb_calls: list[tuple[Path, Path]] = []

    def probe(self, file_path: Path) -> ProbeResult:
        self.probe_calls.append(file_path)
        if self.missing_binaries:
            return ProbeResult(
                ok=False,
                error_code="binary_missing",
                error_message="ffprobe binary not found in ./bin/ffprobe.exe",
            )
        return ProbeResult(
            ok=True,
            duration=125.5,
            width=1920,
            height=1080,
            video_codec="h264",
            audio_codec="aac",
        )

    def generate_thumbnail(
        self,
        file_path: Path,
        output_path: Path,
        *,
        duration: float | None = None,
    ) -> ThumbnailResult:
        self.thumb_calls.append((file_path, output_path))
        if self.missing_binaries:
            return ThumbnailResult(
                ok=False,
                error_code="binary_missing",
                error_message="ffmpeg binary not found in ./bin/ffmpeg.exe",
            )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"\xff\xd8\xff\xe0MOCKJPEG")
        return ThumbnailResult(ok=True, output_path=output_path)


def _write_clip(path: Path, seed: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write deterministic unique content (> 64 KB optional; small works too)
    path.write_bytes(seed * 128)


def test_recursive_scan_extensions_isolation_and_fts(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    root_a = tmp_path / "films_root"
    root_b = tmp_path / "gaming_root"
    _write_clip(root_a / "SciFi" / "dune.mp4", b"DUNE_DATA_")
    _write_clip(root_a / "indie.MKV", b"INDIE_DATA_")
    _write_clip(root_a / "capture.ts", b"TS_DATA_")
    (root_a / "notes.txt").write_text("ignore me", encoding="utf-8")
    (root_a / "poster.jpg").write_bytes(b"not a video")
    _write_clip(root_b / "fps_clip.avi", b"GAME_DATA_")

    lib_a = create_library(db_path, name="Films", folders=[str(root_a)])
    lib_b = create_library(db_path, name="Gaming", folders=[str(root_b)])

    proc = FakeMediaProcessor()
    status_a = scan_library(
        db_path=db_path,
        cache_dir=cache_dir,
        library_id=lib_a.id,
        processor=proc,
    )
    assert status_a.state == "completed"
    assert status_a.total_files == 3
    assert status_a.added == 3
    assert status_a.thumbs_generated == 3
    assert status_a.missing == 0

    videos_a = list_videos(db_path, lib_a.id)
    assert {v.filename for v in videos_a} == {"dune.mp4", "indie.MKV", "capture.ts"}
    assert all(v.duration == 125.5 and v.width == 1920 for v in videos_a)
    assert all(v.thumb_path and (cache_dir / v.thumb_path).is_file() for v in videos_a)
    assert list_videos(db_path, lib_b.id) == []

    # FTS5 rows populated and scoped to lib_a
    conn = connect(db_path)
    try:
        hits = conn.execute(
            "SELECT library_id, title FROM videos_fts WHERE videos_fts MATCH 'dune'"
        ).fetchall()
        assert len(hits) == 1
        assert int(hits[0]["library_id"]) == lib_a.id
    finally:
        conn.close()

    # Second rescan should be incremental (no re-probe, no duplicate inserts)
    proc.probe_calls.clear()
    proc.thumb_calls.clear()
    rescan = scan_library(
        db_path=db_path,
        cache_dir=cache_dir,
        library_id=lib_a.id,
        processor=proc,
    )
    assert rescan.added == 0
    assert rescan.unchanged == 3
    assert proc.probe_calls == []
    assert proc.thumb_calls == []


def test_fingerprint_relink_preserves_metadata_and_history(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    root = tmp_path / "library"
    orig = root / "old_dir" / "original_name.mp4"
    _write_clip(orig, b"UNIQUE_RE_LINK_")

    lib = create_library(db_path, name="Films", folders=[str(root)])
    proc = FakeMediaProcessor()
    scan_library(db_path=db_path, cache_dir=cache_dir, library_id=lib.id, processor=proc)

    video = list_videos(db_path, lib.id)[0]
    original_id = video.id

    # Attach user metadata, tag, progress, and view history directly in SQLite
    conn = connect(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO channels (library_id, name, created_at)
                VALUES (?, 'Criterion', '2026-01-01T00:00:00Z')
                """,
                (lib.id,),
            )
            ch_id = conn.execute(
                "SELECT id FROM channels WHERE library_id = ? AND name = 'Criterion'",
                (lib.id,),
            ).fetchone()["id"]
            conn.execute(
                """
                INSERT INTO tags (library_id, name, created_at)
                VALUES (?, 'favorite', '2026-01-01T00:00:00Z')
                """,
                (lib.id,),
            )
            tag_id = conn.execute(
                "SELECT id FROM tags WHERE library_id = ? AND name = 'favorite'",
                (lib.id,),
            ).fetchone()["id"]
            conn.execute(
                """
                INSERT INTO video_tags (library_id, video_id, tag_id)
                VALUES (?, ?, ?)
                """,
                (lib.id, original_id, tag_id),
            )
            conn.execute(
                """
                UPDATE videos
                SET title = 'My Custom Title',
                    channel_id = ?,
                    resume_position = 42.0,
                    watch_status = 'in_progress'
                WHERE id = ? AND library_id = ?
                """,
                (ch_id, original_id, lib.id),
            )
            conn.execute(
                """
                INSERT INTO view_history (
                    library_id, video_id, started_at, position_seconds, duration_seconds
                )
                VALUES (?, ?, '2026-01-02T00:00:00Z', 42.0, 125.5)
                """,
                (lib.id, original_id),
            )
    finally:
        conn.close()

    # Move & rename the file outside the app
    moved = root / "new_dir" / "renamed_clip.mp4"
    moved.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(orig), str(moved))

    rescan = scan_library(
        db_path=db_path,
        cache_dir=cache_dir,
        library_id=lib.id,
        processor=proc,
    )
    assert rescan.relinked == 1
    assert rescan.added == 0
    assert rescan.missing == 0

    after = list_videos(db_path, lib.id)
    assert len(after) == 1
    relinked = after[0]
    assert relinked.id == original_id
    assert relinked.file_path == str(moved)
    assert relinked.filename == "renamed_clip.mp4"
    assert relinked.title == "My Custom Title"
    assert relinked.channel_name == "Criterion"
    assert relinked.resume_position == 42.0
    assert relinked.watch_status == "in_progress"
    assert relinked.is_missing is False

    # Confirm tag + view history still attached
    conn = connect(db_path)
    try:
        tag_count = conn.execute(
            "SELECT COUNT(*) FROM video_tags WHERE library_id = ? AND video_id = ?",
            (lib.id, original_id),
        ).fetchone()[0]
        hist_count = conn.execute(
            "SELECT COUNT(*) FROM view_history WHERE library_id = ? AND video_id = ?",
            (lib.id, original_id),
        ).fetchone()[0]
        assert tag_count == 1
        assert hist_count == 1
    finally:
        conn.close()


def test_duplicate_copy_adds_new_row_instead_of_relinking(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    root = tmp_path / "clips"
    orig = root / "clip.mp4"
    _write_clip(orig, b"DUP_CLIP_")
    lib = create_library(db_path, name="Clips", folders=[str(root)])
    proc = FakeMediaProcessor()
    scan_library(db_path=db_path, cache_dir=cache_dir, library_id=lib.id, processor=proc)

    copy_path = root / "clip_copy.mp4"
    shutil.copy2(orig, copy_path)
    rescan = scan_library(
        db_path=db_path,
        cache_dir=cache_dir,
        library_id=lib.id,
        processor=proc,
    )
    assert rescan.unchanged == 1
    assert rescan.added == 1
    assert rescan.relinked == 0
    assert len(list_videos(db_path, lib.id)) == 2


def test_missing_file_flagging_and_offline_root_protection(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    root = tmp_path / "media"
    clip_a = root / "a.mp4"
    clip_b = root / "b.mp4"
    _write_clip(clip_a, b"CLIP_A_")
    _write_clip(clip_b, b"CLIP_B_")

    lib = create_library(db_path, name="Archive", folders=[str(root)])
    proc = FakeMediaProcessor()
    scan_library(db_path=db_path, cache_dir=cache_dir, library_id=lib.id, processor=proc)

    # Remove clip_a from inside an accessible root -> flagged missing, row preserved
    clip_a.unlink()
    st1 = scan_library(db_path=db_path, cache_dir=cache_dir, library_id=lib.id, processor=proc)
    assert st1.missing == 1
    by_name = {v.filename: v for v in list_videos(db_path, lib.id)}
    assert len(by_name) == 2
    assert by_name["a.mp4"].is_missing is True
    assert by_name["b.mp4"].is_missing is False

    # Restore clip_a -> unflagged
    _write_clip(clip_a, b"CLIP_A_")
    st2 = scan_library(db_path=db_path, cache_dir=cache_dir, library_id=lib.id, processor=proc)
    assert st2.missing == 0
    assert st2.restored == 1
    assert all(not v.is_missing for v in list_videos(db_path, lib.id))

    # Simulate entire root drive offline -> do NOT flag existing videos missing
    shutil.rmtree(root)
    st3 = scan_library(db_path=db_path, cache_dir=cache_dir, library_id=lib.id, processor=proc)
    assert st3.missing == 0
    assert any("unavailable" in w.lower() for w in st3.warnings)
    assert all(not v.is_missing for v in list_videos(db_path, lib.id))


def test_folder_auto_seeding_rules(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    cache_dir = tmp_path / ".cache"
    init_db(db_path)

    root = tmp_path / "root_videos"
    _write_clip(root / "root_level.mp4", b"ROOT_LEVEL_")
    _write_clip(root / "A24" / "moonlight.mp4", b"A24_MOVIE_")
    _write_clip(root / "Nested" / "Docs" / "earth.mp4", b"DOC_EARTH_")

    lib = create_library(
        db_path,
        name="Movies",
        folders=[str(root)],
        auto_seed_channel=True,
        auto_seed_category=False,
    )
    proc = FakeMediaProcessor()
    scan_library(db_path=db_path, cache_dir=cache_dir, library_id=lib.id, processor=proc)

    by_name = {v.filename: v for v in list_videos(db_path, lib.id)}
    assert by_name["root_level.mp4"].channel_name is None
    assert by_name["moonlight.mp4"].channel_name == "A24"
    assert by_name["moonlight.mp4"].categories == ()
    assert by_name["earth.mp4"].channel_name == "Docs"

    # Manually set channel on moonlight to verify rescan never overwrites it
    conn = connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO channels (library_id, name, created_at) VALUES (?, 'Manual', '2026-01-01T00:00:00Z')",
                (lib.id,),
            )
            manual_id = conn.execute(
                "SELECT id FROM channels WHERE library_id = ? AND name = 'Manual'",
                (lib.id,),
            ).fetchone()["id"]
            conn.execute(
                "UPDATE videos SET channel_id = ? WHERE id = ? AND library_id = ?",
                (manual_id, by_name["moonlight.mp4"].id, lib.id),
            )
    finally:
        conn.close()

    # Override category auto-seeding on rescan
    scan_library(
        db_path=db_path,
        cache_dir=cache_dir,
        library_id=lib.id,
        processor=proc,
        auto_seed_channel=True,
        auto_seed_category=True,
    )
    by_name_after = {v.filename: v for v in list_videos(db_path, lib.id)}
    assert by_name_after["moonlight.mp4"].channel_name == "Manual"
    assert [c.name for c in by_name_after["moonlight.mp4"].categories] == ["A24"]
    assert [c.name for c in by_name_after["earth.mp4"].categories] == ["Docs"]
    assert by_name_after["root_level.mp4"].categories == ()


def test_scan_api_and_graceful_missing_binaries(tmp_path: Path) -> None:
    root = tmp_path / "videos"
    _write_clip(root / "Shows" / "ep1.mp4", b"EP1_")
    _write_clip(root / "Shows" / "ep2.mp4", b"EP2_")
    cache_dir = tmp_path / ".cache"

    # 1. Missing binaries degrade gracefully and dedupe binary warnings
    app_missing = create_app(
        bin_dir=tmp_path / "empty_bin",
        cache_dir=cache_dir,
        db_path=tmp_path / "missing.db",
        media_processor=FakeMediaProcessor(missing_binaries=True),
    )
    client_missing = TestClient(app_missing)
    lib = client_missing.post(
        "/api/libraries",
        json={"name": "TV", "folders": [str(root)], "auto_seed_category": True},
    ).json()
    assert client_missing.post("/api/libraries/999/scan").status_code == 404
    assert client_missing.get("/api/libraries/999/scan/status").status_code == 404
    assert client_missing.get("/api/libraries/999/videos").status_code == 404

    start_resp = client_missing.post(f"/api/libraries/{lib['id']}/scan")
    assert start_resp.status_code == 202
    done = app_missing.state.scan_manager.wait_for(lib["id"], timeout=5.0)
    assert done.state == "completed"
    assert done.added == 2
    assert done.thumbs_generated == 0
    # Deduped to one ffprobe + one ffmpeg warning instead of 4
    assert len(done.warnings) == 2

    # 2. Normal processor serves thumbnails under /cache/
    app_ok = create_app(
        bin_dir=tmp_path / "empty_bin",
        cache_dir=cache_dir,
        db_path=tmp_path / "ok.db",
        media_processor=FakeMediaProcessor(missing_binaries=False),
    )
    client_ok = TestClient(app_ok)
    lib_ok = client_ok.post(
        "/api/libraries",
        json={"name": "TV", "folders": [str(root)], "auto_seed_category": True},
    ).json()
    resp = client_ok.post(f"/api/libraries/{lib_ok['id']}/scan")
    assert resp.status_code == 202
    final = app_ok.state.scan_manager.wait_for(lib_ok["id"], timeout=5.0)
    assert final.state == "completed"
    assert final.thumbs_generated == 2

    videos = client_ok.get(f"/api/libraries/{lib_ok['id']}/videos").json()
    assert len(videos) == 2
    assert all([c["name"] for c in v["categories"]] == ["Shows"] for v in videos)
    assert videos[0]["thumb_url"].startswith(f"/cache/{lib_ok['id']}/thumbs/")
    thumb_resp = client_ok.get(videos[0]["thumb_url"])
    assert thumb_resp.status_code == 200
    assert thumb_resp.content.startswith(b"\xff\xd8\xff")


def test_library_counts_exclude_missing_and_delete_endpoints(tmp_path: Path) -> None:
    root_a = tmp_path / "media_a"
    root_b = tmp_path / "media_b"
    clip_a1 = root_a / "a1.mp4"
    clip_a2 = root_a / "a2.mp4"
    clip_b1 = root_b / "b1.mp4"
    _write_clip(clip_a1, b"A1_")
    _write_clip(clip_a2, b"A2_")
    _write_clip(clip_b1, b"B1_")

    cache_dir = tmp_path / ".cache"
    db_path = tmp_path / "counts.db"
    app = create_app(
        bin_dir=tmp_path / "empty_bin",
        cache_dir=cache_dir,
        db_path=db_path,
        media_processor=FakeMediaProcessor(missing_binaries=False),
    )
    client = TestClient(app)

    lib_a = client.post("/api/libraries", json={"name": "A", "folders": [str(root_a)]}).json()
    lib_b = client.post("/api/libraries", json={"name": "B", "folders": [str(root_b)]}).json()

    client.post(f"/api/libraries/{lib_a['id']}/scan")
    app.state.scan_manager.wait_for(lib_a["id"], timeout=5.0)
    client.post(f"/api/libraries/{lib_b['id']}/scan")
    app.state.scan_manager.wait_for(lib_b["id"], timeout=5.0)

    # Delete a1.mp4 from disk and rescan lib_a
    clip_a1.unlink()
    client.post(f"/api/libraries/{lib_a['id']}/scan")
    st = app.state.scan_manager.wait_for(lib_a["id"], timeout=5.0)
    assert st.missing == 1

    # Library A reports video_count=1 (available) and missing_count=1
    lib_a_after = client.get(f"/api/libraries/{lib_a['id']}").json()
    assert lib_a_after["video_count"] == 1
    assert lib_a_after["missing_count"] == 1

    # Purge missing in A removes only missing row in A and its cached thumb
    videos_a = client.get(f"/api/libraries/{lib_a['id']}/videos").json()
    missing_a = next(v for v in videos_a if v["is_missing"])
    thumb_file = cache_dir / f"{lib_a['id']}" / "thumbs" / f"{missing_a['id']}.jpg"
    assert thumb_file.is_file()

    # Cross-library single delete is rejected
    assert client.delete(f"/api/libraries/{lib_b['id']}/videos/{missing_a['id']}").status_code == 404

    purge = client.delete(f"/api/libraries/{lib_a['id']}/videos/missing")
    assert purge.status_code == 200
    assert purge.json() == {"removed_count": 1, "removed_ids": [missing_a["id"]]}
    assert not thumb_file.exists()
    assert clip_a2.is_file()
    assert clip_b1.is_file()

    lib_a_final = client.get(f"/api/libraries/{lib_a['id']}").json()
    assert lib_a_final["video_count"] == 1
    assert lib_a_final["missing_count"] == 0
    assert len(client.get(f"/api/libraries/{lib_a['id']}/videos").json()) == 1

    # Single delete works for library B DB entry without deleting file on disk
    videos_b = client.get(f"/api/libraries/{lib_b['id']}/videos").json()
    assert client.delete(f"/api/libraries/{lib_b['id']}/videos/{videos_b[0]['id']}").status_code == 204
    assert clip_b1.is_file()
    lib_b_final = client.get(f"/api/libraries/{lib_b['id']}").json()
    assert lib_b_final["video_count"] == 0
    assert lib_b_final["missing_count"] == 0
    assert client.delete(f"/api/libraries/{lib_b['id']}/videos/{videos_b[0]['id']}").status_code == 404
