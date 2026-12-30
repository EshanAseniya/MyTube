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
