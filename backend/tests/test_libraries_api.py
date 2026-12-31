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
