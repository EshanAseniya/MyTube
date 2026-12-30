from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.db.folders_repo import natural_sort_key, normalize_relative_path
from backend.db.libraries_repo import create_library, delete_library, get_library
from backend.db.schema import SCHEMA_VERSION, connect, init_db
from backend.db.videos_repo import (
    delete_video,
    insert_scanned_video,
    set_video_preview_ready,
    set_video_thumb_path,
    update_video_metadata,
)
from backend.media.interfaces import ProbeResult, ThumbnailResult
from backend.media.scanner import scan_library


class _FakeScannerProcessor:
    def probe(self, file_path: Path) -> ProbeResult:
        return ProbeResult(
            ok=True,
            duration=60.0,
            width=1280,
            height=720,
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
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"\xff\xd8\xff\xe0FAKE")
        return ThumbnailResult(ok=True, output_path=output_path)


def _make_client(tmp_path: Path, db_name: str = "mytube.db") -> tuple[TestClient, Path]:
    db_path = tmp_path / db_name
    app = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=tmp_path / ".cache",
        db_path=db_path,
    )
    return TestClient(app), db_path


def _add_video(
    db_path: Path,
    *,
    library_id: int,
    folder_id: int,
    root: Path,
    rel_file: str,
    title: str | None = None,
    watch_status: str = "unwatched",
    thumb: bool = False,
    preview: bool = False,
    is_missing: bool = False,
) -> int:
    full_path = root / Path(rel_file)
    filename = full_path.name
    vid = insert_scanned_video(
        db_path,
        library_id=library_id,
        folder_id=folder_id,
        file_path=str(full_path),
        filename=filename,
        title=title if title is not None else full_path.stem,
        fingerprint=f"fp-{library_id}-{rel_file}",
        file_size=1024,
        mtime=1700000000.0,
        duration=120.0,
        width=1920,
        height=1080,
        video_codec="h264",
        audio_codec="aac",
    )
    if watch_status != "unwatched":
        update_video_metadata(db_path, library_id, vid, watch_status=watch_status)
    if thumb:
        set_video_thumb_path(
            db_path,
            library_id=library_id,
            video_id=vid,
            thumb_path=f"{library_id}/thumbs/{vid}.jpg",
        )
    if preview:
        set_video_preview_ready(
            db_path,
            library_id=library_id,
            video_id=vid,
            preview_path=f"{library_id}/previews/{vid}.mp4",
        )
    if is_missing:
        conn = connect(db_path)
        try:
            with conn:
                conn.execute("UPDATE videos SET is_missing = 1 WHERE id = ?", (vid,))
        finally:
            conn.close()
    return vid


def test_migration_v4_to_v5_is_idempotent_and_defaults_view_mode(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    conn = connect(db_path)
    try:
        # Simulate a v4 database without libraries.view_mode, videos.sort_order, or folder_metadata
        conn.executescript(
            """
            CREATE TABLE libraries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                auto_seed_channel INTEGER NOT NULL DEFAULT 0,
                auto_seed_category INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE library_folders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
                path TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(library_id, path),
                UNIQUE(id, library_id)
            );
            CREATE TABLE videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                library_id INTEGER NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
                folder_id INTEGER,
                file_path TEXT NOT NULL,
                filename TEXT NOT NULL,
                title TEXT NOT NULL,
                fingerprint TEXT,
                file_size INTEGER NOT NULL DEFAULT 0,
                mtime REAL NOT NULL DEFAULT 0,
                duration REAL,
                width INTEGER,
                height INTEGER,
                video_codec TEXT,
                audio_codec TEXT,
                channel_id INTEGER,
                category_id INTEGER,
                thumb_path TEXT,
                thumb_version INTEGER NOT NULL DEFAULT 1,
                preview_path TEXT,
                preview_version INTEGER NOT NULL DEFAULT 1,
                preview_status TEXT NOT NULL DEFAULT 'pending',
                resume_position REAL NOT NULL DEFAULT 0,
                watch_count INTEGER NOT NULL DEFAULT 0,
                watch_status TEXT NOT NULL DEFAULT 'unwatched',
                last_watched_at TEXT,
                is_missing INTEGER NOT NULL DEFAULT 0,
                added_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(library_id, file_path),
                UNIQUE(id, library_id)
            );
            INSERT INTO libraries (name, created_at, updated_at)
            VALUES ('Anime', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
            PRAGMA user_version = 4;
            """
        )
        conn.commit()
    finally:
        conn.close()

    # Run init_db twice to verify idempotency
    init_db(db_path)
    init_db(db_path)

    conn = connect(db_path)
    try:
        assert conn.execute("PRAGMA user_version;").fetchone()[0] == SCHEMA_VERSION
        lib_cols = {
            r["name"] for r in conn.execute("PRAGMA table_info(libraries);").fetchall()
        }
        assert "view_mode" in lib_cols
        vid_cols = {
            r["name"] for r in conn.execute("PRAGMA table_info(videos);").fetchall()
        }
        assert "sort_order" in vid_cols
        fm_cols = {
            r["name"] for r in conn.execute("PRAGMA table_info(folder_metadata);").fetchall()
        }
        assert {
            "library_id",
            "root_folder_id",
            "relative_path",
            "display_name",
            "sort_order",
            "cover_video_id",
            "node_type",
            "extra_json",
        }.issubset(fm_cols)
    finally:
        conn.close()

    lib = get_library(db_path, 1)
    assert lib is not None
    assert lib.name == "Anime"
    assert lib.view_mode == "flat"


def test_folder_metadata_fk_isolation_and_cover_delete_trigger(tmp_path: Path) -> None:
    db_path = tmp_path / "mytube.db"
    init_db(db_path)
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    lib_a = create_library(db_path, name="A", folders=[str(root_a)])
    lib_b = create_library(db_path, name="B", folders=[str(root_b)])
    vid_a = _add_video(
        db_path, library_id=lib_a.id, folder_id=lib_a.folders[0].id, root=root_a, rel_file="Show/ep1.mp4"
    )
    vid_b = _add_video(
        db_path, library_id=lib_b.id, folder_id=lib_b.folders[0].id, root=root_b, rel_file="Other/ep1.mp4"
    )

    conn = connect(db_path)
    try:
        now = "2026-01-01T00:00:00+00:00"
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO folder_metadata (
                    library_id, root_folder_id, relative_path, created_at, updated_at
                ) VALUES (?, ?, 'Show', ?, ?)
                """,
                (lib_a.id, lib_b.folders[0].id, now, now),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO folder_metadata (
                    library_id, root_folder_id, relative_path, cover_video_id, created_at, updated_at
                ) VALUES (?, ?, 'Show', ?, ?, ?)
                """,
                (lib_a.id, lib_a.folders[0].id, vid_b, now, now),
            )

        conn.execute(
            """
            INSERT INTO folder_metadata (
                library_id, root_folder_id, relative_path, display_name, cover_video_id, created_at, updated_at
            ) VALUES (?, ?, 'Show', 'Custom Show', ?, ?, ?)
            """,
            (lib_a.id, lib_a.folders[0].id, vid_a, now, now),
        )
        conn.commit()
    finally:
        conn.close()

    # Deleting the pinned cover video clears cover_video_id via trigger without deleting metadata row
    delete_video(db_path, lib_a.id, vid_a)
    conn = connect(db_path)
    try:
        row = conn.execute(
            "SELECT display_name, cover_video_id FROM folder_metadata WHERE library_id = ?",
            (lib_a.id,),
        ).fetchone()
        assert row is not None
        assert row["display_name"] == "Custom Show"
        assert row["cover_video_id"] is None
    finally:
        conn.close()

    assert delete_library(db_path, lib_a.id) is True
    conn = connect(db_path)
    try:
        assert conn.execute(
            "SELECT COUNT(*) FROM folder_metadata WHERE library_id = ?",
            (lib_a.id,),
        ).fetchone()[0] == 0
    finally:
        conn.close()


def test_natural_sort_and_path_normalization_helpers() -> None:
    names = ["Ep 10", "Ep 2", "Ep 1", "S01E10", "S01E02", "S02E01"]
    assert sorted(names, key=natural_sort_key) == [
        "Ep 1",
        "Ep 2",
        "Ep 10",
        "S01E02",
        "S01E10",
        "S02E01",
    ]
    assert normalize_relative_path(r"\Show A\\Season 1/") == "Show A/Season 1"
    assert normalize_relative_path("  /  ") == ""
    with pytest.raises(ValueError):
        normalize_relative_path("../escape")
    with pytest.raises(ValueError):
        normalize_relative_path("Show/./Season 1")


def test_view_mode_natural_sort_explicit_ordering_and_reset(tmp_path: Path) -> None:
    client, db_path = _make_client(tmp_path)
    root = tmp_path / "Anime"
    lib = client.post(
        "/api/libraries",
        json={"name": "Anime", "folders": [str(root)]},
    ).json()
    assert lib["view_mode"] == "flat"
    lib_id = lib["id"]
    root_id = lib["folders"][0]["id"]

    # Invalid view mode rejected
    assert (
        client.patch(f"/api/libraries/{lib_id}", json={"view_mode": "invalid"}).status_code
        == 422
    )
    updated_lib = client.patch(
        f"/api/libraries/{lib_id}", json={"view_mode": "folders"}
    ).json()
    assert updated_lib["view_mode"] == "folders"

    ep10 = _add_video(db_path, library_id=lib_id, folder_id=root_id, root=root, rel_file="Show/Ep 10.mp4")
    ep2 = _add_video(db_path, library_id=lib_id, folder_id=root_id, root=root, rel_file="Show/Ep 2.mp4")
    s1e10 = _add_video(db_path, library_id=lib_id, folder_id=root_id, root=root, rel_file="Show/S01E10.mp4")
    s1e02 = _add_video(db_path, library_id=lib_id, folder_id=root_id, root=root, rel_file="Show/S01E02.mp4")
    ova = _add_video(db_path, library_id=lib_id, folder_id=root_id, root=root, rel_file="Show/OVA Special.mp4")

    # Default natural sort
    browse = client.get(f"/api/libraries/{lib_id}/browse", params={"path": "Show"}).json()
    assert [v["title"] for v in browse["videos"]] == [
        "Ep 2",
        "Ep 10",
        "OVA Special",
        "S01E02",
        "S01E10",
    ]

    # Explicit sort_order takes precedence over natural sort
    resp = client.put(
        f"/api/libraries/{lib_id}/videos/order",
        json={"ordered_video_ids": [ova, ep10]},
    )
    assert resp.status_code == 200
    browse = client.get(f"/api/libraries/{lib_id}/browse", params={"path": "Show"}).json()
    assert [v["id"] for v in browse["videos"]] == [ova, ep10, ep2, s1e02, s1e10]
    assert [v["sort_order"] for v in browse["videos"][:2]] == [0, 1]
    assert browse["videos"][2]["sort_order"] is None

    # Single-video PATCH sort_order and reset to null
    assert (
        client.patch(
            f"/api/libraries/{lib_id}/videos/{s1e10}",
            json={"sort_order": -5},
        ).status_code
        == 200
    )
    browse = client.get(f"/api/libraries/{lib_id}/browse", params={"path": "Show"}).json()
    assert browse["videos"][0]["id"] == s1e10

    assert (
        client.put(
            f"/api/libraries/{lib_id}/videos/order",
            json={"reset_video_ids": [ova, ep10, s1e10]},
        ).status_code
        == 200
    )
    browse = client.get(f"/api/libraries/{lib_id}/browse", params={"path": "Show"}).json()
    assert [v["id"] for v in browse["videos"]] == [ep2, ep10, ova, s1e02, s1e10]

    # Existing flat endpoint remains backward-compatible and exposes sort_order
    flat = client.get(f"/api/libraries/{lib_id}/videos").json()
    assert len(flat) == 5
    assert "sort_order" in flat[0]


def test_multilevel_browse_counts_inherited_media_pin_and_search(tmp_path: Path) -> None:
    client, db_path = _make_client(tmp_path)
    root = tmp_path / "Series"
    lib = client.post(
        "/api/libraries",
        json={"name": "Series", "folders": [str(root)], "view_mode": "folders"},
    ).json()
    lib_id = lib["id"]
    root_id = lib["folders"][0]["id"]

    # Nested structure with Season 2 and Season 10 to test hierarchical natural sort
    s2_ep2 = _add_video(
        db_path,
        library_id=lib_id,
        folder_id=root_id,
        root=root,
        rel_file="Show Alpha/Season 2/Ep 2.mp4",
        watch_status="watched",
        thumb=False,
        preview=False,
    )
    s2_ep10 = _add_video(
        db_path,
        library_id=lib_id,
        folder_id=root_id,
        root=root,
        rel_file="Show Alpha/Season 2/Ep 10.mp4",
        watch_status="unwatched",
        thumb=True,
        preview=True,
    )
    s10_ep1 = _add_video(
        db_path,
        library_id=lib_id,
        folder_id=root_id,
        root=root,
        rel_file="Show Alpha/Season 10/Ep 1.mp4",
        watch_status="watched",
        thumb=True,
        preview=False,
    )
    _add_video(
        db_path,
        library_id=lib_id,
        folder_id=root_id,
        root=root,
        rel_file="Show Alpha/Season 10/Gone.mp4",
        is_missing=True,
    )
    _add_video(
        db_path,
        library_id=lib_id,
        folder_id=root_id,
        root=root,
        rel_file="Show Beta/Pilot.mp4",
        thumb=True,
    )
    loose = _add_video(
        db_path,
        library_id=lib_id,
        folder_id=root_id,
        root=root,
        rel_file="Trailer.mp4",
    )

    # Root browse
    top = client.get(f"/api/libraries/{lib_id}/browse").json()
    assert top["path"] == ""
    assert top["breadcrumbs"] == [
        {"name": "Series", "raw_name": "", "relative_path": "", "root_folder_id": None}
    ]
    assert [f["raw_name"] for f in top["folders"]] == ["Show Alpha", "Show Beta"]
    assert [v["id"] for v in top["videos"]] == [loose]

    alpha = top["folders"][0]
    assert alpha["display_name"] == "Show Alpha"
    assert alpha["video_count"] == 3  # excludes missing
    assert alpha["watched_count"] == 2
    assert alpha["missing_count"] == 1
    # s2_ep2 has no thumb/preview, so hierarchical natural sort inherits from s2_ep10 (before Season 10/Ep 1!)
    assert alpha["cover_video_id"] == s2_ep10
    assert alpha["pinned_cover_video_id"] is None
    assert alpha["thumbnail_url"] and f"/cache/{lib_id}/thumbs/{s2_ep10}.jpg?v=" in alpha["thumbnail_url"]
    assert alpha["preview_url"] and f"/cache/{lib_id}/previews/{s2_ep10}.mp4?v=" in alpha["preview_url"]
    assert alpha["preview_version"] is not None

    # Virtual rename + pin cover + node_type + extra_json
    patch_resp = client.patch(
        f"/api/libraries/{lib_id}/folders",
        json={
            "root_folder_id": root_id,
            "relative_path": "show alpha",  # case-insensitive match
            "display_name": "Alpha Chronicles",
            "cover_video_id": s10_ep1,
            "node_type": "series",
            "extra_json": {"year": 2025},
        },
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["node_type"] == "series"
    assert patch_resp.json()["extra_json"] == {"year": 2025}

    # Reorder sibling folders: Beta before Alpha
    assert (
        client.put(
            f"/api/libraries/{lib_id}/folders/order",
            json={"root_folder_id": root_id, "ordered_paths": ["Show Beta", "Show Alpha"]},
        ).status_code
        == 200
    )

    top2 = client.get(f"/api/libraries/{lib_id}/browse").json()
    assert [f["raw_name"] for f in top2["folders"]] == ["Show Beta", "Show Alpha"]
    alpha2 = top2["folders"][1]
    assert alpha2["display_name"] == "Alpha Chronicles"
    assert alpha2["pinned_cover_video_id"] == s10_ep1
    assert alpha2["cover_video_id"] == s10_ep1
    assert alpha2["node_type"] == "series"

    # Reset sibling folder order preserves display_name & pinned cover
    assert (
        client.put(
            f"/api/libraries/{lib_id}/folders/order",
            json={"root_folder_id": root_id, "reset": True, "parent_path": ""},
        ).status_code
        == 200
    )
    top3 = client.get(f"/api/libraries/{lib_id}/browse").json()
    assert [f["display_name"] for f in top3["folders"]] == [
        "Alpha Chronicles",
        "Show Beta",
    ]
    assert top3["folders"][0]["sort_order"] is None
    assert top3["folders"][0]["pinned_cover_video_id"] == s10_ep1

    # Drill into Show Alpha — breadcrumbs reflect virtual display name, children sorted Season 2 < Season 10
    sub = client.get(
        f"/api/libraries/{lib_id}/browse",
        params={"path": "Show Alpha", "root_folder_id": root_id},
    ).json()
    assert sub["breadcrumbs"][1]["name"] == "Alpha Chronicles"
    assert sub["breadcrumbs"][1]["raw_name"] == "Show Alpha"
    assert [f["raw_name"] for f in sub["folders"]] == ["Season 2", "Season 10"]
    assert sub["videos"] == []

    # Search scoped to subtree (finds video title inside Season 2)
    searched = client.get(
        f"/api/libraries/{lib_id}/browse",
        params={"path": "Show Alpha", "q": "Ep 2"},
    ).json()
    assert [f["raw_name"] for f in searched["folders"]] == ["Season 2"]
    assert searched["folders"][0]["video_count"] == 1
    assert searched["videos"] == []

    # Search matches virtual folder display_name at root
    searched_root = client.get(
        f"/api/libraries/{lib_id}/browse",
        params={"q": "Chronicles"},
    ).json()
    assert [f["display_name"] for f in searched_root["folders"]] == ["Alpha Chronicles"]
    assert searched_root["videos"] == []

    # Clearing all metadata fields back to defaults removes the folder_metadata row
    clear_resp = client.patch(
        f"/api/libraries/{lib_id}/folders",
        json={
            "root_folder_id": root_id,
            "relative_path": "Show Alpha",
            "display_name": "   ",
            "cover_video_id": None,
            "node_type": None,
            "extra_json": None,
        },
    )
    assert clear_resp.status_code == 200
    assert clear_resp.json()["display_name"] is None
    assert clear_resp.json()["node_type"] == "folder"
    conn = connect(db_path)
    try:
        assert conn.execute(
            "SELECT COUNT(*) FROM folder_metadata WHERE library_id = ?",
            (lib_id,),
        ).fetchone()[0] == 0
    finally:
        conn.close()

    # Path traversal rejected
    assert (
        client.get(f"/api/libraries/{lib_id}/browse", params={"path": "../etc"}).status_code
        == 400
    )
    assert s2_ep2 != s2_ep10


def test_virtual_folder_rename_survives_rescan_without_touching_disk(tmp_path: Path) -> None:
    client, db_path = _make_client(tmp_path)
    root = tmp_path / "Media"
    orig_dir = root / "Raw_Anime_Name" / "Season 1"
    orig_dir.mkdir(parents=True)
    ep_file = orig_dir / "Ep 01.mp4"
    ep_file.write_bytes(b"FAKEVIDEO" * 64)

    lib = client.post(
        "/api/libraries",
        json={"name": "Anime", "folders": [str(root)], "view_mode": "folders"},
    ).json()
    lib_id = lib["id"]
    root_id = lib["folders"][0]["id"]

    proc = _FakeScannerProcessor()
    scan1 = scan_library(
        db_path=db_path, cache_dir=tmp_path / ".cache", library_id=lib_id, processor=proc
    )
    assert scan1.added == 1

    # Virtual rename
    assert (
        client.patch(
            f"/api/libraries/{lib_id}/folders",
            json={
                "root_folder_id": root_id,
                "relative_path": "Raw_Anime_Name",
                "display_name": "Pretty Anime Title",
                "node_type": "series",
            },
        ).status_code
        == 200
    )

    # Disk directory & file are completely untouched
    assert orig_dir.is_dir()
    assert ep_file.is_file()
    assert not (root / "Pretty Anime Title").exists()

    # Add a second episode on disk and rescan
    ep2_file = orig_dir / "Ep 02.mp4"
    ep2_file.write_bytes(b"SECONDVIDEO" * 64)
    scan2 = scan_library(
        db_path=db_path, cache_dir=tmp_path / ".cache", library_id=lib_id, processor=proc
    )
    assert scan2.added == 1

    browse = client.get(f"/api/libraries/{lib_id}/browse").json()
    assert len(browse["folders"]) == 1
    folder = browse["folders"][0]
    assert folder["raw_name"] == "Raw_Anime_Name"
    assert folder["display_name"] == "Pretty Anime Title"
    assert folder["node_type"] == "series"
    assert folder["video_count"] == 2
    assert orig_dir.is_dir()
    assert ep_file.is_file()
    assert ep2_file.is_file()


def test_multi_root_colliding_folder_names_stay_distinct(tmp_path: Path) -> None:
    client, db_path = _make_client(tmp_path)
    root_a = tmp_path / "DriveA"
    root_b = tmp_path / "DriveB"
    lib = client.post(
        "/api/libraries",
        json={"name": "Multi", "folders": [str(root_a), str(root_b)]},
    ).json()
    lib_id = lib["id"]
    root_a_id = lib["folders"][0]["id"]
    root_b_id = lib["folders"][1]["id"]

    _add_video(db_path, library_id=lib_id, folder_id=root_a_id, root=root_a, rel_file="Shared/ep1.mp4")
    _add_video(db_path, library_id=lib_id, folder_id=root_b_id, root=root_b, rel_file="Shared/ep2.mp4")

    assert (
        client.patch(
            f"/api/libraries/{lib_id}/folders",
            json={
                "root_folder_id": root_a_id,
                "relative_path": "Shared",
                "display_name": "Shared (A)",
            },
        ).status_code
        == 200
    )

    browse = client.get(f"/api/libraries/{lib_id}/browse").json()
    assert len(browse["folders"]) == 2
    by_root = {f["root_folder_id"]: f["display_name"] for f in browse["folders"]}
    assert by_root == {root_a_id: "Shared (A)", root_b_id: "Shared"}

    sub_b = client.get(
        f"/api/libraries/{lib_id}/browse",
        params={"path": "Shared", "root_folder_id": root_b_id},
    ).json()
    assert [v["filename"] for v in sub_b["videos"]] == ["ep2.mp4"]
