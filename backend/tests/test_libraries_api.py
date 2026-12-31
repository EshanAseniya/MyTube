from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app


def _make_client(tmp_path: Path, db_name: str = "mytube.db") -> TestClient:
    app = create_app(bin_dir=tmp_path / "bin", db_path=tmp_path / db_name)
    return TestClient(app)


def test_create_list_and_persist_libraries_across_restart(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    assert client.get("/api/libraries").json() == []

    films_resp = client.post(
        "/api/libraries",
        json={
            "name": "Films",
            "folders": ["D:\\Videos\\Films\\", r"E:\Archive\Movies", r"d:\videos\films"],
            "auto_seed_channel": True,
            "auto_seed_category": False,
        },
    )
    assert films_resp.status_code == 201
    films = films_resp.json()
    assert films["name"] == "Films"
    assert [f["path"] for f in films["folders"]] == [
        r"D:\Videos\Films",
        r"E:\Archive\Movies",
    ]
    assert films["auto_seed_channel"] is True
    assert films["auto_seed_category"] is False
    assert films["video_count"] == 0

    gaming_resp = client.post(
        "/api/libraries",
        json={"name": "Gaming", "folders": [r"D:\Clips\Gaming"]},
    )
    assert gaming_resp.status_code == 201
    gaming = gaming_resp.json()
    assert gaming["name"] == "Gaming"
    assert [f["path"] for f in gaming["folders"]] == [r"D:\Clips\Gaming"]

    # Simulate backend restart with a fresh app instance pointing at the same SQLite file
    restarted = _make_client(tmp_path)
    listed = restarted.get("/api/libraries").json()
    assert [item["name"] for item in listed] == ["Films", "Gaming"]
    assert len(listed[0]["folders"]) == 2
    assert len(listed[1]["folders"]) == 1


def test_library_validation_and_conflicts(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    assert client.post("/api/libraries", json={"name": "   "}).status_code == 422
    assert client.post("/api/libraries", json={"name": "Films"}).status_code == 201
    assert client.post("/api/libraries", json={"name": "films"}).status_code == 409
    assert client.get("/api/libraries/999").status_code == 404
    assert client.patch("/api/libraries/999", json={"name": "X"}).status_code == 404
    assert client.delete("/api/libraries/999").status_code == 404


def test_update_library_preserves_existing_folder_ids(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    created = client.post(
        "/api/libraries",
        json={"name": "Films", "folders": [r"D:\Films", r"E:\Extras"]},
    ).json()
    original_films_folder_id = created["folders"][0]["id"]

    updated_resp = client.patch(
        f"/api/libraries/{created['id']}",
        json={
            "name": "Cinema",
            "folders": [r"D:\Films", r"F:\4K"],
            "auto_seed_category": True,
        },
    )
    assert updated_resp.status_code == 200
    updated = updated_resp.json()
    assert updated["name"] == "Cinema"
    assert updated["auto_seed_category"] is True
    assert [f["path"] for f in updated["folders"]] == [r"D:\Films", r"F:\4K"]
    assert updated["folders"][0]["id"] == original_films_folder_id

    del_resp = client.delete(f"/api/libraries/{created['id']}")
    assert del_resp.status_code == 204
    assert client.get("/api/libraries").json() == []


def test_library_order_persistence_append_and_validation(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    # Empty reorder is a valid no-op
    empty_resp = client.put("/api/libraries/order", json={"ordered_library_ids": []})
    assert empty_resp.status_code == 200
    assert empty_resp.json() == []

    # Newly created libraries append in creation order (even when reverse-alphabetical)
    zebra = client.post("/api/libraries", json={"name": "Zebra"}).json()
    alpha = client.post("/api/libraries", json={"name": "Alpha"}).json()
    middle = client.post("/api/libraries", json={"name": "Middle"}).json()

    initial = client.get("/api/libraries").json()
    assert [lib["id"] for lib in initial] == [zebra["id"], alpha["id"], middle["id"]]
    assert [lib["sort_order"] for lib in initial] == [0, 1, 2]

    # Duplicate IDs rejected (400)
    dup_resp = client.put(
        "/api/libraries/order",
        json={"ordered_library_ids": [alpha["id"], alpha["id"], middle["id"]]},
    )
    assert dup_resp.status_code == 400

    # Unknown ID rejected (404)
    missing_id_resp = client.put(
        "/api/libraries/order",
        json={"ordered_library_ids": [alpha["id"], zebra["id"], 9999]},
    )
    assert missing_id_resp.status_code == 404

    # Incomplete list rejected (400)
    partial_resp = client.put(
        "/api/libraries/order",
        json={"ordered_library_ids": [alpha["id"], zebra["id"]]},
    )
    assert partial_resp.status_code == 400

    # Valid reorder updates sort_order sequentially and persists across restart
    new_order = [middle["id"], alpha["id"], zebra["id"]]
    reorder_resp = client.put(
        "/api/libraries/order",
        json={"ordered_library_ids": new_order},
    )
    assert reorder_resp.status_code == 200
    reordered = reorder_resp.json()
    assert [lib["id"] for lib in reordered] == new_order
    assert [lib["sort_order"] for lib in reordered] == [0, 1, 2]

    # Creating another library appends at the end without disturbing custom order
    omega = client.post("/api/libraries", json={"name": "Omega"}).json()
    assert omega["sort_order"] == 3

    restarted = _make_client(tmp_path)
    listed = restarted.get("/api/libraries").json()
    assert [lib["id"] for lib in listed] == [
        middle["id"],
        alpha["id"],
        zebra["id"],
        omega["id"],
    ]
    assert [lib["sort_order"] for lib in listed] == [0, 1, 2, 3]


def test_v6_to_v7_library_sort_order_migration_idempotency(tmp_path: Path) -> None:
    from backend.db.schema import SCHEMA_VERSION, connect, init_db

    db_path = tmp_path / "v6.db"
    conn = connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE libraries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                auto_seed_channel INTEGER NOT NULL DEFAULT 0,
                auto_seed_category INTEGER NOT NULL DEFAULT 0,
                view_mode TEXT NOT NULL DEFAULT 'flat',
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
                file_path TEXT NOT NULL,
                filename TEXT NOT NULL,
                title TEXT NOT NULL,
                is_missing INTEGER NOT NULL DEFAULT 0,
                added_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(id, library_id)
            );
            INSERT INTO libraries (name, created_at, updated_at)
            VALUES ('Zebra', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00'),
                   ('Alpha', '2026-01-02T00:00:00+00:00', '2026-01-02T00:00:00+00:00');
            PRAGMA user_version = 6;
            """
        )
        conn.commit()
    finally:
        conn.close()

    # Run migration twice to verify idempotency
    init_db(db_path)
    init_db(db_path)

    conn = connect(db_path)
    try:
        assert conn.execute("PRAGMA user_version;").fetchone()[0] == SCHEMA_VERSION
        cols = {
            str(row["name"])
            for row in conn.execute("PRAGMA table_info(libraries);").fetchall()
        }
        assert "sort_order" in cols
    finally:
        conn.close()

    client = _make_client(tmp_path, db_name="v6.db")
    before_create = client.get("/api/libraries").json()
    assert [lib["name"] for lib in before_create] == ["Alpha", "Zebra"]

    # Adding a new library preserves migrated order and appends at the end
    beta = client.post("/api/libraries", json={"name": "Beta"}).json()
    assert beta["sort_order"] == 2
    after_create = client.get("/api/libraries").json()
    assert [lib["name"] for lib in after_create] == ["Alpha", "Zebra", "Beta"]


def test_v7_to_v8_auto_seed_columns_migration_idempotency_and_persistence(
    tmp_path: Path,
) -> None:
    from backend.db.schema import SCHEMA_VERSION, connect, init_db

    db_path = tmp_path / "v7.db"
    conn = connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE libraries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                view_mode TEXT NOT NULL DEFAULT 'flat',
                sort_order INTEGER,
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
                file_path TEXT NOT NULL,
                filename TEXT NOT NULL,
                title TEXT NOT NULL,
                is_missing INTEGER NOT NULL DEFAULT 0,
                added_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(id, library_id)
            );
            INSERT INTO libraries (name, view_mode, sort_order, created_at, updated_at)
            VALUES ('Clips', 'flat', 0, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
            PRAGMA user_version = 7;
            """
        )
        conn.commit()
    finally:
        conn.close()

    # Run migration twice to verify idempotency
    init_db(db_path)
    init_db(db_path)

    conn = connect(db_path)
    try:
        assert conn.execute("PRAGMA user_version;").fetchone()[0] == SCHEMA_VERSION
        assert SCHEMA_VERSION == 8
        cols = {
            str(row["name"])
            for row in conn.execute("PRAGMA table_info(libraries);").fetchall()
        }
        assert "auto_seed_channel" in cols
        assert "auto_seed_category" in cols
    finally:
        conn.close()

    client = _make_client(tmp_path, db_name="v7.db")
    libs = client.get("/api/libraries").json()
    assert len(libs) == 1
    assert libs[0]["auto_seed_channel"] is False
    assert libs[0]["auto_seed_category"] is False

    # Toggle and persist both flags via PATCH and verify across fresh app instance
    patched = client.patch(
        f"/api/libraries/{libs[0]['id']}",
        json={"auto_seed_channel": True, "auto_seed_category": True},
    )
    assert patched.status_code == 200
    assert patched.json()["auto_seed_channel"] is True
    assert patched.json()["auto_seed_category"] is True

    restarted = _make_client(tmp_path, db_name="v7.db")
    reloaded = restarted.get(f"/api/libraries/{libs[0]['id']}").json()
    assert reloaded["auto_seed_channel"] is True
    assert reloaded["auto_seed_category"] is True

    # Toggle one off and verify the other stays enabled
    patched_one = restarted.patch(
        f"/api/libraries/{libs[0]['id']}",
        json={"auto_seed_channel": False},
    )
    assert patched_one.status_code == 200
    assert patched_one.json()["auto_seed_channel"] is False
    assert patched_one.json()["auto_seed_category"] is True


def test_delete_library_cancels_jobs_and_removes_cache_dir(
    tmp_path: Path, monkeypatch
) -> None:
    cache_dir = tmp_path / ".cache"
    db_path = tmp_path / "mytube.db"
    video_root = tmp_path / "user_videos"
    video_root.mkdir()
    src_video = video_root / "movie.mp4"
    src_video.write_bytes(b"source-video-bytes")

    app = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=cache_dir,
        db_path=db_path,
    )
    client = TestClient(app)

    lib_a = client.post(
        "/api/libraries", json={"name": "LibA", "folders": [str(video_root)]}
    ).json()
    lib_b = client.post(
        "/api/libraries", json={"name": "LibB", "folders": []}
    ).json()

    # Populate cache for both libraries and runtime entries
    (cache_dir / str(lib_a["id"]) / "thumbs" / "candidates" / "1").mkdir(parents=True)
    (cache_dir / str(lib_a["id"]) / "thumbs" / "1.jpg").write_bytes(b"thumb")
    (cache_dir / str(lib_a["id"]) / "thumbs" / "candidates" / "1" / "frame_0.jpg").write_bytes(b"cand")
    (cache_dir / str(lib_a["id"]) / "previews").mkdir(parents=True)
    (cache_dir / str(lib_a["id"]) / "previews" / "1.mp4").write_bytes(b"mp4")

    (cache_dir / str(lib_b["id"]) / "thumbs").mkdir(parents=True)
    keep_thumb = cache_dir / str(lib_b["id"]) / "thumbs" / "1.jpg"
    keep_thumb.write_bytes(b"keep")

    (cache_dir / "mpv").mkdir(parents=True)
    mpv_conf = cache_dir / "mpv" / "input.conf"
    mpv_conf.write_text("key", encoding="utf-8")
    (cache_dir / "browser-profile").mkdir(parents=True)
    browser_pref = cache_dir / "browser-profile" / "Preferences"
    browser_pref.write_text("{}", encoding="utf-8")
    pid_file = cache_dir / "mytube-server.pid"
    pid_file.write_text("1234", encoding="utf-8")

    # Track cancel/wait calls
    events: list[tuple[str, int]] = []
    orig_scan_cancel = app.state.scan_manager.cancel_library
    orig_prev_cancel = app.state.preview_queue.cancel_and_wait

    def _rec_scan_cancel(library_id: int, timeout: float = 5.0):
        events.append(("scan_cancel", library_id))
        return orig_scan_cancel(library_id, timeout=timeout)

    def _rec_prev_cancel(library_id: int, timeout: float = 5.0):
        events.append(("preview_cancel", library_id))
        return orig_prev_cancel(library_id, timeout=timeout)

    monkeypatch.setattr(app.state.scan_manager, "cancel_library", _rec_scan_cancel)
    monkeypatch.setattr(app.state.preview_queue, "cancel_and_wait", _rec_prev_cancel)

    del_resp = client.delete(f"/api/libraries/{lib_a['id']}")
    assert del_resp.status_code == 204
    assert ("scan_cancel", lib_a["id"]) in events
    assert ("preview_cancel", lib_a["id"]) in events

    assert not (cache_dir / str(lib_a["id"])).exists()
    assert keep_thumb.is_file()
    assert mpv_conf.is_file()
    assert browser_pref.is_file()
    assert pid_file.is_file()
    assert src_video.is_file()

    # Transient PermissionError during cache removal does not fail library delete
    orig_unlink = Path.unlink

    def _locked_unlink(self: Path, *args, **kwargs):
        if str(lib_b["id"]) in self.parts:
            raise PermissionError("Simulated Windows lock")
        return orig_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", _locked_unlink)
    del_b_resp = client.delete(f"/api/libraries/{lib_b['id']}")
    assert del_b_resp.status_code == 204
    assert client.get("/api/libraries").json() == []


def test_remove_root_folder_deletes_videos_fts_and_cache(tmp_path: Path) -> None:
    from backend.db.schema import connect
    from backend.db.videos_repo import (
        insert_scanned_video,
        set_video_preview_ready,
        set_video_thumb_path,
    )

    cache_dir = tmp_path / ".cache"
    db_path = tmp_path / "roots.db"
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    root_a.mkdir()
    root_b.mkdir()
    file_a1 = root_a / "remove_me.mp4"
    file_a2 = root_a / "legacy_null_folder.mp4"
    file_b1 = root_b / "keep_me.mp4"
    for f in (file_a1, file_a2, file_b1):
        f.write_bytes(b"video")

    app = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=cache_dir,
        db_path=db_path,
    )
    client = TestClient(app)

    lib = client.post(
        "/api/libraries",
        json={"name": "Mixed", "folders": [str(root_a), str(root_b)]},
    ).json()
    lid = lib["id"]
    fid_a = lib["folders"][0]["id"]
    fid_b = lib["folders"][1]["id"]

    vid_a1 = insert_scanned_video(
        db_path,
        library_id=lid,
        folder_id=fid_a,
        file_path=str(file_a1),
        filename=file_a1.name,
        title="RemoveMeUnique",
        fingerprint="fp-a1",
        file_size=5,
        mtime=1.0,
        duration=10.0,
        width=640,
        height=360,
        video_codec="h264",
        audio_codec="aac",
    )
    vid_a2 = insert_scanned_video(
        db_path,
        library_id=lid,
        folder_id=None,
        file_path=str(file_a2),
        filename=file_a2.name,
        title="LegacyNullFolderUnique",
        fingerprint="fp-a2",
        file_size=5,
        mtime=1.0,
        duration=10.0,
        width=640,
        height=360,
        video_codec="h264",
        audio_codec="aac",
    )
    vid_b1 = insert_scanned_video(
        db_path,
        library_id=lid,
        folder_id=fid_b,
        file_path=str(file_b1),
        filename=file_b1.name,
        title="KeepMeUnique",
        fingerprint="fp-b1",
        file_size=5,
        mtime=1.0,
        duration=10.0,
        width=640,
        height=360,
        video_codec="h264",
        audio_codec="aac",
    )

    # Seed taxonomy join rows for vid_a1 to verify cascade cleanup
    conn = connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO tags (library_id, name, created_at) VALUES (?, 't1', 't')",
                (lid,),
            )
            tid = conn.execute("SELECT id FROM tags WHERE library_id = ?", (lid,)).fetchone()[0]
            conn.execute(
                "INSERT INTO video_tags (library_id, video_id, tag_id) VALUES (?, ?, ?)",
                (lid, vid_a1, tid),
            )
    finally:
        conn.close()

    # Seed cache files including alternate .webm, temp files, and candidate frames
    for vid in (vid_a1, vid_a2, vid_b1):
        thumb_rel = f"{lid}/thumbs/{vid}.jpg"
        prev_rel = f"{lid}/previews/{vid}.mp4"
        (cache_dir / thumb_rel).parent.mkdir(parents=True, exist_ok=True)
        (cache_dir / prev_rel).parent.mkdir(parents=True, exist_ok=True)
        (cache_dir / thumb_rel).write_bytes(b"jpg")
        (cache_dir / prev_rel).write_bytes(b"mp4")
        (cache_dir / f"{lid}/previews/{vid}.webm").write_bytes(b"webm")
        (cache_dir / f"{lid}/thumbs/{vid}.tmp.jpg").write_bytes(b"tmp")
        (cache_dir / f"{lid}/previews/{vid}.tmp.mp4").write_bytes(b"tmp")
        cand = cache_dir / f"{lid}/thumbs/candidates/{vid}/frame_0.jpg"
        cand.parent.mkdir(parents=True, exist_ok=True)
        cand.write_bytes(b"cand")
        set_video_thumb_path(db_path, library_id=lid, video_id=vid, thumb_path=thumb_rel)
        set_video_preview_ready(db_path, library_id=lid, video_id=vid, preview_path=prev_rel)

    # Remove root_a while keeping root_b
    patched = client.patch(
        f"/api/libraries/{lid}",
        json={"folders": [str(root_b)]},
    )
    assert patched.status_code == 200
    assert patched.json()["video_count"] == 1
    assert [f["path"] for f in patched.json()["folders"]] == [str(root_b)]

    # Verify DB & FTS cleanup
    remaining = client.get(f"/api/libraries/{lid}/videos").json()
    assert [v["id"] for v in remaining] == [vid_b1]
    assert client.get(f"/api/libraries/{lid}/videos?q=RemoveMeUnique").json() == []
    assert client.get(f"/api/libraries/{lid}/videos?q=LegacyNullFolderUnique").json() == []
    assert [v["id"] for v in client.get(f"/api/libraries/{lid}/videos?q=KeepMeUnique").json()] == [vid_b1]

    conn = connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM video_tags WHERE library_id = ?", (lid,)).fetchone()[0] == 0
    finally:
        conn.close()

    # Verify cache cleanup for removed videos and preservation for kept video & disk files
    for removed_vid in (vid_a1, vid_a2):
        assert not (cache_dir / f"{lid}/thumbs/{removed_vid}.jpg").exists()
        assert not (cache_dir / f"{lid}/thumbs/{removed_vid}.tmp.jpg").exists()
        assert not (cache_dir / f"{lid}/previews/{removed_vid}.mp4").exists()
        assert not (cache_dir / f"{lid}/previews/{removed_vid}.webm").exists()
        assert not (cache_dir / f"{lid}/previews/{removed_vid}.tmp.mp4").exists()
        assert not (cache_dir / f"{lid}/thumbs/candidates/{removed_vid}").exists()

    assert (cache_dir / f"{lid}/thumbs/{vid_b1}.jpg").is_file()
    assert (cache_dir / f"{lid}/previews/{vid_b1}.mp4").is_file()
    assert (cache_dir / f"{lid}/thumbs/candidates/{vid_b1}/frame_0.jpg").is_file()

    # User source video files on disk are NEVER deleted
    assert file_a1.is_file()
    assert file_a2.is_file()
    assert file_b1.is_file()


def test_delete_video_cleans_siblings_without_affecting_prefix_ids(
    tmp_path: Path,
) -> None:
    from backend.db.videos_repo import set_video_preview_ready, set_video_thumb_path
    from backend.db.schema import connect

    cache_dir = tmp_path / ".cache"
    db_path = tmp_path / "siblings.db"
    root = tmp_path / "v"
    root.mkdir()
    f1 = root / "one.mp4"
    f10 = root / "ten.mp4"
    f1.write_bytes(b"1")
    f10.write_bytes(b"10")

    app = create_app(
        bin_dir=tmp_path / "bin",
        cache_dir=cache_dir,
        db_path=db_path,
    )
    client = TestClient(app)
    lid = client.post("/api/libraries", json={"name": "Lib", "folders": [str(root)]}).json()["id"]

    # Insert explicit IDs 1 and 10 to verify prefix collision safety (1 vs 10)
    conn = connect(db_path)
    try:
        with conn:
            for vid, fp in ((1, f1), (10, f10)):
                conn.execute(
                    """
                    INSERT INTO videos (id, library_id, file_path, filename, title, added_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, '2026-01-01', '2026-01-01')
                    """,
                    (vid, lid, str(fp), fp.name, fp.stem),
                )
    finally:
        conn.close()

    for vid in (1, 10):
        (cache_dir / f"{lid}/thumbs/candidates/{vid}").mkdir(parents=True)
        (cache_dir / f"{lid}/previews").mkdir(parents=True, exist_ok=True)
        (cache_dir / f"{lid}/thumbs/{vid}.jpg").write_bytes(b"jpg")
        (cache_dir / f"{lid}/thumbs/{vid}.tmp.jpg").write_bytes(b"tmp")
        (cache_dir / f"{lid}/previews/{vid}.mp4").write_bytes(b"mp4")
        (cache_dir / f"{lid}/previews/{vid}.webm").write_bytes(b"webm")
        (cache_dir / f"{lid}/previews/{vid}.tmp.mp4").write_bytes(b"tmp")
        (cache_dir / f"{lid}/thumbs/candidates/{vid}/frame_0.jpg").write_bytes(b"cand")
        set_video_thumb_path(db_path, library_id=lid, video_id=vid, thumb_path=f"{lid}/thumbs/{vid}.jpg")
        set_video_preview_ready(db_path, library_id=lid, video_id=vid, preview_path=f"{lid}/previews/{vid}.mp4")

    assert client.delete(f"/api/libraries/{lid}/videos/1").status_code == 204
    assert not (cache_dir / f"{lid}/thumbs/1.jpg").exists()
    assert not (cache_dir / f"{lid}/thumbs/1.tmp.jpg").exists()
    assert not (cache_dir / f"{lid}/previews/1.mp4").exists()
    assert not (cache_dir / f"{lid}/previews/1.webm").exists()
    assert not (cache_dir / f"{lid}/previews/1.tmp.mp4").exists()
    assert not (cache_dir / f"{lid}/thumbs/candidates/1").exists()

    # Video 10's cache files and both disk files remain completely intact
    assert (cache_dir / f"{lid}/thumbs/10.jpg").is_file()
    assert (cache_dir / f"{lid}/previews/10.mp4").is_file()
    assert (cache_dir / f"{lid}/previews/10.webm").is_file()
    assert (cache_dir / f"{lid}/thumbs/candidates/10/frame_0.jpg").is_file()
    assert f1.is_file()
    assert f10.is_file()
