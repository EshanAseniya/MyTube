from __future__ import annotations

import sqlite3
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.db.schema import SCHEMA_VERSION, connect, init_connection, init_db
from backend.db.videos_repo import insert_scanned_video
from backend.media.interfaces import (
    ProbeResult,
    ThumbnailCandidate,
    ThumbnailCandidatesResult,
    ThumbnailResult,
)


class FakePickerProcessor:
    def __init__(self, *, missing_binaries: bool = False) -> None:
        self.missing_binaries = missing_binaries

    def probe(self, file_path: Path) -> ProbeResult:
        if self.missing_binaries:
            return ProbeResult(ok=False, error_code="binary_missing", error_message="no ffprobe")
        return ProbeResult(
            ok=True,
            duration=100.0,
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
        if self.missing_binaries:
            return ThumbnailResult(ok=False, error_code="binary_missing", error_message="no ffmpeg")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"\xff\xd8\xff\xe0ORIG")
        return ThumbnailResult(ok=True, output_path=output_path)

    def extract_thumbnail_candidates(
        self,
        file_path: Path,
        output_dir: Path,
        *,
        duration: float | None = None,
        count: int = 5,
        randomize: bool = False,
    ) -> ThumbnailCandidatesResult:
        if self.missing_binaries:
            return ThumbnailCandidatesResult(
                ok=False,
                error_code="binary_missing",
                error_message="ffmpeg binary not found in ./bin/ffmpeg.exe",
            )
        output_dir.mkdir(parents=True, exist_ok=True)
        dur = duration if duration is not None else 100.0
        candidates: list[ThumbnailCandidate] = []
        for idx in range(count):
            path = output_dir / f"frame_{idx}.jpg"
            path.write_bytes(f"\xff\xd8\xff\xe0CANDIDATE_{idx}".encode("latin1"))
            candidates.append(
                ThumbnailCandidate(
                    index=idx,
                    timestamp=round(dur * (idx + 1) / (count + 1), 2),
                    output_path=path,
                )
            )
        return ThumbnailCandidatesResult(ok=True, candidates=tuple(candidates))


def _make_seeded_env(tmp_path: Path, *, missing_binaries: bool = False):
    db_path = tmp_path / "layer3.db"
    cache_dir = tmp_path / ".cache"
    app = create_app(
        bin_dir=tmp_path / "empty_bin",
        cache_dir=cache_dir,
        db_path=db_path,
        media_processor=FakePickerProcessor(missing_binaries=missing_binaries),
    )
    client = TestClient(app)
    lib_a = client.post("/api/libraries", json={"name": "Films"}).json()
    lib_b = client.post("/api/libraries", json={"name": "Gaming"}).json()
    return client, db_path, cache_dir, lib_a["id"], lib_b["id"]


def test_schema_v1_migrates_to_v2_with_thumb_version(tmp_path: Path) -> None:
    db_path = tmp_path / "v1.db"
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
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
            CREATE TABLE videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                library_id INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                filename TEXT NOT NULL,
                title TEXT NOT NULL,
                added_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            PRAGMA user_version = 1;
            """
        )
        conn.execute(
            "INSERT INTO libraries (name, created_at, updated_at) VALUES ('Old', '2026-01-01', '2026-01-01')"
        )
        conn.execute(
            """
            INSERT INTO videos (library_id, file_path, filename, title, added_at, updated_at)
            VALUES (1, 'D:\\old.mp4', 'old.mp4', 'Old Video', '2026-01-01', '2026-01-01')
            """
        )
        conn.commit()
        init_connection(conn)
        assert conn.execute("PRAGMA user_version;").fetchone()[0] == SCHEMA_VERSION
        cols = {
            row["name"] for row in conn.execute("PRAGMA table_info(videos);").fetchall()
        }
        assert "thumb_version" in cols
        row = conn.execute("SELECT thumb_version FROM videos WHERE id = 1").fetchone()
        assert int(row["thumb_version"]) == 1
    finally:
        conn.close()


def test_strict_two_library_taxonomy_isolation_and_fts_sync(tmp_path: Path) -> None:
    client, db_path, _, lib_a, lib_b = _make_seeded_env(tmp_path)

    # Same names are allowed independently in two libraries
    tag_a = client.post(f"/api/libraries/{lib_a}/taxonomy/tags", json={"name": "Action"}).json()
    tag_b = client.post(f"/api/libraries/{lib_b}/taxonomy/tags", json={"name": "Action"}).json()
    person_a = client.post(f"/api/libraries/{lib_a}/taxonomy/people", json={"name": "Alex"}).json()
    person_b = client.post(f"/api/libraries/{lib_b}/taxonomy/people", json={"name": "Alex"}).json()
    ch_a = client.post(f"/api/libraries/{lib_a}/taxonomy/channels", json={"name": "StudioX"}).json()
    ch_b = client.post(f"/api/libraries/{lib_b}/taxonomy/channels", json={"name": "StudioX"}).json()
    cat_a = client.post(f"/api/libraries/{lib_a}/taxonomy/categories", json={"name": "Sci-Fi"}).json()
    cat_b = client.post(f"/api/libraries/{lib_b}/taxonomy/categories", json={"name": "Sci-Fi"}).json()

    assert tag_a["id"] != tag_b["id"]
    assert client.post(f"/api/libraries/{lib_a}/taxonomy/tags", json={"name": "action"}).status_code == 409

    vid_a = insert_scanned_video(
        db_path,
        library_id=lib_a,
        folder_id=None,
        file_path=r"D:\Films\alpha.mp4",
        filename="alpha.mp4",
        title="Alpha Film",
        fingerprint="fp-a",
        file_size=100,
        mtime=10.0,
        duration=120.0,
        width=1920,
        height=1080,
        video_codec="h264",
        audio_codec="aac",
    )
    vid_b = insert_scanned_video(
        db_path,
        library_id=lib_b,
        folder_id=None,
        file_path=r"D:\Gaming\beta.mp4",
        filename="beta.mp4",
        title="Beta Clip",
        fingerprint="fp-b",
        file_size=100,
        mtime=20.0,
        duration=60.0,
        width=1280,
        height=720,
        video_codec="h264",
        audio_codec="aac",
    )

    # Cross-library video read/update/taxonomy rename/delete are blocked
    assert client.get(f"/api/libraries/{lib_a}/videos/{vid_b}").status_code == 404
    assert client.patch(
        f"/api/libraries/{lib_a}/taxonomy/tags/{tag_b['id']}", json={"name": "Leak"}
    ).status_code == 404
    assert client.delete(f"/api/libraries/{lib_a}/taxonomy/tags/{tag_b['id']}").status_code == 404

    # Assigning library B taxonomy IDs to library A video is rejected with 400
    assert client.patch(
        f"/api/libraries/{lib_a}/videos/{vid_a}", json={"tag_ids": [tag_b["id"]]}
    ).status_code == 400
    assert client.patch(
        f"/api/libraries/{lib_a}/videos/{vid_a}", json={"person_ids": [person_b["id"]]}
    ).status_code == 400
    assert client.patch(
        f"/api/libraries/{lib_a}/videos/{vid_a}", json={"channel_id": ch_b["id"]}
    ).status_code == 400
    assert client.patch(
        f"/api/libraries/{lib_a}/videos/{vid_a}", json={"category_ids": [cat_b["id"]]}
    ).status_code == 400

    # Valid assignment inside library A succeeds
    patched = client.patch(
        f"/api/libraries/{lib_a}/videos/{vid_a}",
        json={
            "channel_id": ch_a["id"],
            "category_ids": [cat_a["id"]],
            "tag_ids": [tag_a["id"]],
            "person_ids": [person_a["id"]],
        },
    )
    assert patched.status_code == 200
    body = patched.json()
    assert body["channel_name"] == "StudioX"
    assert [c["name"] for c in body["categories"]] == ["Sci-Fi"]
    assert [t["name"] for t in body["tags"]] == ["Action"]
    assert [p["name"] for p in body["people"]] == ["Alex"]

    # Counts in library B stay 0
    tax_b = client.get(f"/api/libraries/{lib_b}/taxonomy").json()
    assert tax_b["tags"][0]["video_count"] == 0
    assert tax_b["people"][0]["video_count"] == 0
    assert tax_b["channels"][0]["video_count"] == 0
    assert tax_b["categories"][0]["video_count"] == 0

    # Search scoped strictly to library A finds Alpha via tag/person/channel/category
    assert len(client.get(f"/api/libraries/{lib_a}/videos", params={"q": "StudioX"}).json()) == 1
    assert client.get(f"/api/libraries/{lib_b}/videos", params={"q": "StudioX"}).json() == []

    # Rename tag -> FTS5 updates immediately
    assert client.patch(
        f"/api/libraries/{lib_a}/taxonomy/tags/{tag_a['id']}",
        json={"name": "Thrilling"},
    ).status_code == 200
    assert client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Action"}).json() == []
    assert [
        v["id"]
        for v in client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Thrilling"}).json()
    ] == [vid_a]

    # Delete tag -> FTS5 updates immediately and library B's same-name tag is untouched
    assert client.delete(f"/api/libraries/{lib_a}/taxonomy/tags/{tag_a['id']}").status_code == 204
    assert client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Thrilling"}).json() == []
    assert len(client.get(f"/api/libraries/{lib_b}/taxonomy/tags").json()) == 1


def test_and_or_filters_fts_and_all_six_sort_modes(tmp_path: Path) -> None:
    client, db_path, _, lib_id, _ = _make_seeded_env(tmp_path)

    t1 = client.post(f"/api/libraries/{lib_id}/taxonomy/tags", json={"name": "space"}).json()["id"]
    t2 = client.post(f"/api/libraries/{lib_id}/taxonomy/tags", json={"name": "sci-fi"}).json()["id"]
    p1 = client.post(f"/api/libraries/{lib_id}/taxonomy/people", json={"name": "Maya"}).json()["id"]
    p2 = client.post(f"/api/libraries/{lib_id}/taxonomy/people", json={"name": "Liam"}).json()["id"]
    ch1 = client.post(f"/api/libraries/{lib_id}/taxonomy/channels", json={"name": "Nebula"}).json()["id"]
    cat1 = client.post(f"/api/libraries/{lib_id}/taxonomy/categories", json={"name": "Feature"}).json()["id"]

    v1 = insert_scanned_video(
        db_path, library_id=lib_id, folder_id=None,
        file_path=r"D:\v1.mp4", filename="v1_file.mp4", title="Charlie",
        fingerprint="1", file_size=10, mtime=300.0, duration=180.0,
        width=1920, height=1080, video_codec="h264", audio_codec="aac",
    )
    v2 = insert_scanned_video(
        db_path, library_id=lib_id, folder_id=None,
        file_path=r"D:\v2.mp4", filename="v2_file.mp4", title="Alpha",
        fingerprint="2", file_size=10, mtime=100.0, duration=60.0,
        width=1920, height=1080, video_codec="h264", audio_codec="aac",
    )
    v3 = insert_scanned_video(
        db_path, library_id=lib_id, folder_id=None,
        file_path=r"D:\v3.mp4", filename="special???clip.mp4", title="Bravo",
        fingerprint="3", file_size=10, mtime=200.0, duration=None,
        width=1920, height=1080, video_codec="h264", audio_codec="aac",
    )

    # Set distinct added_at and last_watched_at timestamps for deterministic sort tests
    conn = connect(db_path)
    try:
        with conn:
            conn.execute(
                "UPDATE videos SET added_at = '2026-01-01T00:00:00Z', last_watched_at = '2026-02-01T00:00:00Z' WHERE id = ?",
                (v1,),
            )
            conn.execute(
                "UPDATE videos SET added_at = '2026-01-03T00:00:00Z', last_watched_at = '2026-02-10T00:00:00Z' WHERE id = ?",
                (v2,),
            )
            conn.execute(
                "UPDATE videos SET added_at = '2026-01-02T00:00:00Z', last_watched_at = NULL WHERE id = ?",
                (v3,),
            )
    finally:
        conn.close()

    # v1: t1, t2, p1, ch1, cat1, watched
    # v2: t1, p2, in_progress
    # v3: t2, p1, unwatched
    client.patch(
        f"/api/libraries/{lib_id}/videos/{v1}",
        json={"tag_ids": [t1, t2], "person_ids": [p1], "channel_id": ch1, "category_ids": [cat1], "watch_status": "watched"},
    )
    client.patch(
        f"/api/libraries/{lib_id}/videos/{v2}",
        json={"tag_ids": [t1], "person_ids": [p2], "watch_status": "in_progress"},
    )
    client.patch(
        f"/api/libraries/{lib_id}/videos/{v3}",
        json={"tag_ids": [t2], "person_ids": [p1], "watch_status": "unwatched"},
    )

    # AND vs OR tags-only (including duplicate IDs)
    assert [
        v["id"]
        for v in client.get(
            f"/api/libraries/{lib_id}/videos",
            params=[("tag_ids", t1), ("tag_ids", t2), ("tag_ids", t1), ("match_mode", "and")],
        ).json()
    ] == [v1]
    assert {
        v["id"]
        for v in client.get(
            f"/api/libraries/{lib_id}/videos",
            params=[("tag_ids", t1), ("tag_ids", t2), ("match_mode", "or")],
        ).json()
    } == {v1, v2, v3}

    # AND vs OR people-only
    assert client.get(
        f"/api/libraries/{lib_id}/videos",
        params=[("person_ids", p1), ("person_ids", p2), ("match_mode", "and")],
    ).json() == []
    assert {
        v["id"]
        for v in client.get(
            f"/api/libraries/{lib_id}/videos",
            params=[("person_ids", p1), ("person_ids", p2), ("match_mode", "or")],
        ).json()
    } == {v1, v2, v3}

    # Combined tags + people
    assert {
        v["id"]
        for v in client.get(
            f"/api/libraries/{lib_id}/videos",
            params=[("tag_ids", t2), ("person_ids", p1), ("match_mode", "and")],
        ).json()
    } == {v1, v3}
    assert {
        v["id"]
        for v in client.get(
            f"/api/libraries/{lib_id}/videos",
            params=[("tag_ids", t1), ("person_ids", p1), ("match_mode", "or")],
        ).json()
    } == {v1, v2, v3}

    # Channel, category, watch status filters
    assert [
        v["id"]
        for v in client.get(
            f"/api/libraries/{lib_id}/videos",
            params={"channel_id": ch1, "category_ids": [cat1], "watch_status": "watched"},
        ).json()
    ] == [v1]
    assert [
        v["id"]
        for v in client.get(f"/api/libraries/{lib_id}/videos", params={"watch_status": "in_progress"}).json()
    ] == [v2]

    # FTS5 search including punctuation, hyphens, operators, quotes
    assert {
        v["id"] for v in client.get(f"/api/libraries/{lib_id}/videos", params={"q": "sci-fi"}).json()
    } == {v1, v3}
    assert {
        v["id"] for v in client.get(f"/api/libraries/{lib_id}/videos", params={"q": "NOT alpha"}).json()
    } == set()
    assert [
        v["id"] for v in client.get(f"/api/libraries/{lib_id}/videos", params={"q": '"v2_file"'}).json()
    ] == [v2]
    assert [
        v["id"] for v in client.get(f"/api/libraries/{lib_id}/videos", params={"q": "???"}).json()
    ] == [v3]

    # All 6 sort modes
    assert [v["id"] for v in client.get(f"/api/libraries/{lib_id}/videos", params={"sort": "recently_added"}).json()] == [v2, v3, v1]
    assert [v["id"] for v in client.get(f"/api/libraries/{lib_id}/videos", params={"sort": "file_modified"}).json()] == [v1, v3, v2]
    assert [v["id"] for v in client.get(f"/api/libraries/{lib_id}/videos", params={"sort": "duration"}).json()] == [v1, v2, v3]
    assert [v["id"] for v in client.get(f"/api/libraries/{lib_id}/videos", params={"sort": "last_watched"}).json()] == [v2, v1, v3]
    assert [v["id"] for v in client.get(f"/api/libraries/{lib_id}/videos", params={"sort": "title"}).json()] == [v2, v3, v1]

    rand_a = [v["id"] for v in client.get(f"/api/libraries/{lib_id}/videos", params={"sort": "random", "random_seed": 42}).json()]
    rand_b = [v["id"] for v in client.get(f"/api/libraries/{lib_id}/videos", params={"sort": "random", "random_seed": 42}).json()]
    assert rand_a == rand_b
    assert set(rand_a) == {v1, v2, v3}
    rand_unseeded = [v["id"] for v in client.get(f"/api/libraries/{lib_id}/videos", params={"sort": "random"}).json()]
    assert set(rand_unseeded) == {v1, v2, v3}


def test_thumbnail_picker_candidates_override_and_missing_ffmpeg(tmp_path: Path) -> None:
    client, db_path, cache_dir, lib_id, _ = _make_seeded_env(tmp_path, missing_binaries=False)
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"fake")

    vid = insert_scanned_video(
        db_path, library_id=lib_id, folder_id=None,
        file_path=str(clip), filename="clip.mp4", title="Clip",
        fingerprint="fp-c", file_size=4, mtime=1.0, duration=60.0,
        width=640, height=360, video_codec="h264", audio_codec="aac",
    )
    thumb_file = cache_dir / str(lib_id) / "thumbs" / f"{vid}.jpg"
    thumb_file.parent.mkdir(parents=True, exist_ok=True)
    thumb_file.write_bytes(b"\xff\xd8\xff\xe0ORIG")
    conn = connect(db_path)
    try:
        with conn:
            conn.execute(
                "UPDATE videos SET thumb_path = ? WHERE library_id = ? AND id = ?",
                (f"{lib_id}/thumbs/{vid}.jpg", lib_id, vid),
            )
    finally:
        conn.close()

    before = client.get(f"/api/libraries/{lib_id}/videos/{vid}").json()
    before_v = int(parse_qs(urlparse(before["thumb_url"]).query)["v"][0])

    # Extract 5 candidates
    cand_resp = client.post(f"/api/libraries/{lib_id}/videos/{vid}/thumbnail/candidates")
    assert cand_resp.status_code == 200
    cand_body = cand_resp.json()
    assert len(cand_body["candidates"]) == 5
    assert "?v=" in cand_body["candidates"][0]["url"]
    assert cand_body["candidates"][0]["timestamp"] == 10.0
    assert cand_body["candidates"][4]["timestamp"] == 50.0

    # Select candidate 3 -> overrides thumbnail and bumps cache-busting ?v=
    sel_resp = client.post(
        f"/api/libraries/{lib_id}/videos/{vid}/thumbnail/select",
        json={"candidate_index": 3},
    )
    assert sel_resp.status_code == 200
    after = sel_resp.json()
    after_v = int(parse_qs(urlparse(after["thumb_url"]).query)["v"][0])
    assert after_v > before_v

    served = client.get(after["thumb_url"])
    assert served.status_code == 200
    assert served.content == b"\xff\xd8\xff\xe0CANDIDATE_3"

    # Graceful 503 when ffmpeg is absent
    client_missing, db_m, _, lib_m, _ = _make_seeded_env(
        tmp_path / "missing", missing_binaries=True
    )
    vid_m = insert_scanned_video(
        db_m, library_id=lib_m, folder_id=None,
        file_path=str(clip), filename="clip.mp4", title="Clip",
        fingerprint="fp-m", file_size=4, mtime=1.0, duration=60.0,
        width=640, height=360, video_codec="h264", audio_codec="aac",
    )
    assert (
        client_missing.post(f"/api/libraries/{lib_m}/videos/{vid_m}/thumbnail/candidates").status_code
        == 503
    )


def test_taxonomy_video_counts_delete_fts_sync_and_prune_unused(tmp_path: Path) -> None:
    client, db_path, _, lib_a, lib_b = _make_seeded_env(tmp_path)

    # Create used + unused items across all 4 kinds in lib_a
    tag_used = client.post(f"/api/libraries/{lib_a}/taxonomy/tags", json={"name": "Action"}).json()
    tag_unused = client.post(f"/api/libraries/{lib_a}/taxonomy/tags", json={"name": "OrphanTag"}).json()
    person_used = client.post(f"/api/libraries/{lib_a}/taxonomy/people", json={"name": "Alex"}).json()
    person_unused = client.post(f"/api/libraries/{lib_a}/taxonomy/people", json={"name": "OrphanPerson"}).json()
    ch_used = client.post(f"/api/libraries/{lib_a}/taxonomy/channels", json={"name": "StudioA"}).json()
    ch_unused = client.post(f"/api/libraries/{lib_a}/taxonomy/channels", json={"name": "OrphanChannel"}).json()
    cat_used = client.post(f"/api/libraries/{lib_a}/taxonomy/categories", json={"name": "Drama"}).json()
    cat_unused = client.post(f"/api/libraries/{lib_a}/taxonomy/categories", json={"name": "OrphanCategory"}).json()

    # Create same-name items in lib_b (all unused in lib_b, must never be pruned by lib_a)
    tag_b = client.post(f"/api/libraries/{lib_b}/taxonomy/tags", json={"name": "OrphanTag"}).json()
    person_b = client.post(f"/api/libraries/{lib_b}/taxonomy/people", json={"name": "OrphanPerson"}).json()
    ch_b = client.post(f"/api/libraries/{lib_b}/taxonomy/channels", json={"name": "OrphanChannel"}).json()
    cat_b = client.post(f"/api/libraries/{lib_b}/taxonomy/categories", json={"name": "OrphanCategory"}).json()

    v1 = insert_scanned_video(
        db_path, library_id=lib_a, folder_id=None,
        file_path=r"D:\Films\v1.mp4", filename="v1.mp4", title="One",
        fingerprint="fp-1", file_size=100, mtime=1.0, duration=60.0,
        width=1280, height=720, video_codec="h264", audio_codec="aac",
    )
    v2 = insert_scanned_video(
        db_path, library_id=lib_a, folder_id=None,
        file_path=r"D:\Films\v2.mp4", filename="v2.mp4", title="Two",
        fingerprint="fp-2", file_size=100, mtime=2.0, duration=60.0,
        width=1280, height=720, video_codec="h264", audio_codec="aac",
    )

    client.patch(
        f"/api/libraries/{lib_a}/videos/{v1}",
        json={
            "tag_ids": [tag_used["id"]],
            "person_ids": [person_used["id"]],
            "channel_id": ch_used["id"],
            "category_ids": [cat_used["id"]],
        },
    )
    client.patch(
        f"/api/libraries/{lib_a}/videos/{v2}",
        json={
            "tag_ids": [tag_used["id"]],
            "category_ids": [cat_used["id"]],
        },
    )

    # Verify video_count accuracy across all 4 types in lib_a
    tax_a = client.get(f"/api/libraries/{lib_a}/taxonomy").json()
    assert {i["id"]: i["video_count"] for i in tax_a["tags"]} == {
        tag_used["id"]: 2,
        tag_unused["id"]: 0,
    }
    assert {i["id"]: i["video_count"] for i in tax_a["people"]} == {
        person_used["id"]: 1,
        person_unused["id"]: 0,
    }
    assert {i["id"]: i["video_count"] for i in tax_a["channels"]} == {
        ch_used["id"]: 1,
        ch_unused["id"]: 0,
    }
    assert {i["id"]: i["video_count"] for i in tax_a["categories"]} == {
        cat_used["id"]: 2,
        cat_unused["id"]: 0,
    }

    # Prune single kind ("tags") -> only unused tag in lib_a removed
    prune_tags = client.delete(
        f"/api/libraries/{lib_a}/taxonomy/unused", params={"kind": "tags"}
    )
    assert prune_tags.status_code == 200
    assert prune_tags.json() == {
        "deleted_counts": {"tags": 1, "people": 0, "channels": 0, "categories": 0},
        "total_deleted": 1,
    }

    # Prune all remaining unused in lib_a -> removes unused person, channel, category only
    prune_all = client.delete(f"/api/libraries/{lib_a}/taxonomy/unused")
    assert prune_all.status_code == 200
    assert prune_all.json() == {
        "deleted_counts": {"tags": 0, "people": 1, "channels": 1, "categories": 1},
        "total_deleted": 3,
    }

    # Verify used items remain in lib_a and lib_b's unused items are untouched
    tax_a_after = client.get(f"/api/libraries/{lib_a}/taxonomy").json()
    assert [i["id"] for i in tax_a_after["tags"]] == [tag_used["id"]]
    assert [i["id"] for i in tax_a_after["people"]] == [person_used["id"]]
    assert [i["id"] for i in tax_a_after["channels"]] == [ch_used["id"]]
    assert [i["id"] for i in tax_a_after["categories"]] == [cat_used["id"]]

    tax_b_after = client.get(f"/api/libraries/{lib_b}/taxonomy").json()
    assert [i["id"] for i in tax_b_after["tags"]] == [tag_b["id"]]
    assert [i["id"] for i in tax_b_after["people"]] == [person_b["id"]]
    assert [i["id"] for i in tax_b_after["channels"]] == [ch_b["id"]]
    assert [i["id"] for i in tax_b_after["categories"]] == [cat_b["id"]]

    # Per-item delete across remaining 3 types syncs FTS5 immediately
    assert len(client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Drama"}).json()) == 2
    assert client.delete(f"/api/libraries/{lib_a}/taxonomy/categories/{cat_used['id']}").status_code == 204
    assert client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Drama"}).json() == []

    assert len(client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Alex"}).json()) == 1
    assert client.delete(f"/api/libraries/{lib_a}/taxonomy/people/{person_used['id']}").status_code == 204
    assert client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Alex"}).json() == []

    assert len(client.get(f"/api/libraries/{lib_a}/videos", params={"q": "StudioA"}).json()) == 1
    assert client.delete(f"/api/libraries/{lib_a}/taxonomy/channels/{ch_used['id']}").status_code == 204
    assert client.get(f"/api/libraries/{lib_a}/videos", params={"q": "StudioA"}).json() == []

    # Invalid kind & missing library return clean 4xx
    assert client.delete(
        f"/api/libraries/{lib_a}/taxonomy/unused", params={"kind": "bogus"}
    ).status_code == 422
    assert client.delete("/api/libraries/99999/taxonomy/unused").status_code == 404
