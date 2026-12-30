from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.db.videos_repo import (
    BulkTaxonomyOp,
    InvalidTaxonomyReferenceError,
    VideoNotFoundError,
    bulk_update_videos,
    insert_scanned_video,
)
from backend.media.interfaces import (
    ProbeResult,
    ThumbnailCandidatesResult,
    ThumbnailResult,
)


class _DummyProcessor:
    def probe(self, file_path: Path) -> ProbeResult:
        return ProbeResult(ok=False, error_code="binary_missing", error_message="unused")

    def generate_thumbnail(
        self, file_path: Path, output_path: Path, *, duration: float | None = None
    ) -> ThumbnailResult:
        return ThumbnailResult(ok=False, error_code="binary_missing", error_message="unused")

    def extract_thumbnail_candidates(
        self,
        file_path: Path,
        output_dir: Path,
        *,
        duration: float | None = None,
        count: int = 5,
        randomize: bool = False,
    ) -> ThumbnailCandidatesResult:
        return ThumbnailCandidatesResult(
            ok=False, error_code="binary_missing", error_message="unused"
        )


def _setup_two_libraries(tmp_path: Path):
    db_path = tmp_path / "layer4.db"
    cache_dir = tmp_path / ".cache"
    app = create_app(
        bin_dir=tmp_path / "empty_bin",
        cache_dir=cache_dir,
        db_path=db_path,
        media_processor=_DummyProcessor(),
    )
    client = TestClient(app)
    lib_a = client.post("/api/libraries", json={"name": "Films"}).json()["id"]
    lib_b = client.post("/api/libraries", json={"name": "Gaming"}).json()["id"]

    a_vids = []
    for i in range(4):
        vid = insert_scanned_video(
            db_path,
            library_id=lib_a,
            folder_id=None,
            file_path=f"D:\\Films\\clip_{i}.mp4",
            filename=f"clip_{i}.mp4",
            title=f"Film Clip {i}",
            fingerprint=f"fp_a_{i}",
            file_size=1024 + i,
            mtime=1000.0 + i,
            duration=60.0 + i,
            width=1920,
            height=1080,
            video_codec="h264",
            audio_codec="aac",
        )
        a_vids.append(vid)

    b_vid = insert_scanned_video(
        db_path,
        library_id=lib_b,
        folder_id=None,
        file_path="D:\\Gaming\\match_0.mp4",
        filename="match_0.mp4",
        title="Gaming Match 0",
        fingerprint="fp_b_0",
        file_size=2048,
        mtime=2000.0,
        duration=120.0,
        width=1920,
        height=1080,
        video_codec="h264",
        audio_codec="aac",
    )

    def mk(lib_id: int, kind: str, name: str) -> int:
        res = client.post(f"/api/libraries/{lib_id}/taxonomy/{kind}", json={"name": name})
        assert res.status_code == 201
        return res.json()["id"]

    tax_a = {
        "t_action": mk(lib_a, "tags", "Action"),
        "t_scifi": mk(lib_a, "tags", "SciFi"),
        "t_classic": mk(lib_a, "tags", "Classic"),
        "p_alice": mk(lib_a, "people", "Alice"),
        "p_bob": mk(lib_a, "people", "Bob"),
        "p_carol": mk(lib_a, "people", "Carol"),
        "ch_studio": mk(lib_a, "channels", "StudioOne"),
        "ch_indie": mk(lib_a, "channels", "IndieHub"),
        "cat_feature": mk(lib_a, "categories", "Feature"),
        "cat_short": mk(lib_a, "categories", "Short"),
    }
    tax_b = {
        "t_fps": mk(lib_b, "tags", "FPS"),
        "p_dave": mk(lib_b, "people", "Dave"),
        "ch_twitch": mk(lib_b, "channels", "TwitchVOD"),
        "cat_ranked": mk(lib_b, "categories", "Ranked"),
    }
    return client, db_path, lib_a, lib_b, a_vids, b_vid, tax_a, tax_b


def test_bulk_tags_and_people_add_remove_replace_semantics(tmp_path: Path) -> None:
    client, _, lib_a, _, a_vids, _, t, _ = _setup_two_libraries(tmp_path)
    v0, v1, v2, v3 = a_vids

    # Seed initial state on v0, v1, v2, v3 (v3 stays unselected throughout).
    assert client.patch(
        f"/api/libraries/{lib_a}/videos/{v0}",
        json={"tag_ids": [t["t_action"]], "person_ids": [t["p_alice"]]},
    ).status_code == 200
    assert client.patch(
        f"/api/libraries/{lib_a}/videos/{v1}",
        json={"tag_ids": [t["t_scifi"]], "person_ids": [t["p_bob"]]},
    ).status_code == 200
    assert client.patch(
        f"/api/libraries/{lib_a}/videos/{v2}",
        json={"tag_ids": [t["t_action"], t["t_classic"]], "person_ids": [t["p_alice"], t["p_bob"]]},
    ).status_code == 200
    assert client.patch(
        f"/api/libraries/{lib_a}/videos/{v3}",
        json={"tag_ids": [t["t_classic"]], "person_ids": [t["p_carol"]]},
    ).status_code == 200

    # ADD (also test duplicate video_ids & tag IDs are deduplicated safely).
    res = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={
            "video_ids": [v0, v1, v2, v1],
            "tags": {"mode": "add", "ids": [t["t_action"], t["t_scifi"], t["t_action"]]},
            "people": {"ids": [t["p_carol"]]},  # default mode == "add"
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["updated_count"] == 3
    by_id = {v["id"]: v for v in body["videos"]}

    assert {x["id"] for x in by_id[v0]["tags"]} == {t["t_action"], t["t_scifi"]}
    assert {x["id"] for x in by_id[v1]["tags"]} == {t["t_action"], t["t_scifi"]}
    assert {x["id"] for x in by_id[v2]["tags"]} == {t["t_action"], t["t_scifi"], t["t_classic"]}
    assert {x["id"] for x in by_id[v0]["people"]} == {t["p_alice"], t["p_carol"]}
    assert {x["id"] for x in by_id[v1]["people"]} == {t["p_bob"], t["p_carol"]}
    assert {x["id"] for x in by_id[v2]["people"]} == {t["p_alice"], t["p_bob"], t["p_carol"]}

    # REMOVE strips only targeted tags/people.
    res = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={
            "video_ids": [v0, v1, v2],
            "tags": {"mode": "remove", "ids": [t["t_action"]]},
            "people": {"mode": "remove", "ids": [t["p_bob"]]},
        },
    )
    assert res.status_code == 200
    by_id = {v["id"]: v for v in res.json()["videos"]}
    assert {x["id"] for x in by_id[v0]["tags"]} == {t["t_scifi"]}
    assert {x["id"] for x in by_id[v1]["tags"]} == {t["t_scifi"]}
    assert {x["id"] for x in by_id[v2]["tags"]} == {t["t_scifi"], t["t_classic"]}
    assert {x["id"] for x in by_id[v0]["people"]} == {t["p_alice"], t["p_carol"]}
    assert {x["id"] for x in by_id[v1]["people"]} == {t["p_carol"]}
    assert {x["id"] for x in by_id[v2]["people"]} == {t["p_alice"], t["p_carol"]}

    # REPLACE overwrites completely.
    res = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={
            "video_ids": [v0, v1, v2],
            "tags": {"mode": "replace", "ids": [t["t_classic"]]},
            "people": {"mode": "replace", "ids": []},  # clears all people
        },
    )
    assert res.status_code == 200
    by_id = {v["id"]: v for v in res.json()["videos"]}
    for vid in (v0, v1, v2):
        assert {x["id"] for x in by_id[vid]["tags"]} == {t["t_classic"]}
        assert by_id[vid]["people"] == []

    # Unselected video v3 remained untouched.
    unselected = client.get(f"/api/libraries/{lib_a}/videos/{v3}").json()
    assert {x["id"] for x in unselected["tags"]} == {t["t_classic"]}
    assert {x["id"] for x in unselected["people"]} == {t["p_carol"]}


def test_bulk_single_fields_and_fts5_sync(tmp_path: Path) -> None:
    client, _, lib_a, _, a_vids, _, t, _ = _setup_two_libraries(tmp_path)
    v0, v1, v2, v3 = a_vids

    # Set channel, category, watch_status, tags, and people on v0..v2.
    res = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={
            "video_ids": [v0, v1, v2],
            "channel_id": t["ch_studio"],
            "categories": {"mode": "add", "ids": [t["cat_feature"]]},
            "watch_status": "watched",
            "tags": {"mode": "add", "ids": [t["t_scifi"]]},
            "people": {"mode": "add", "ids": [t["p_alice"]]},
        },
    )
    assert res.status_code == 200
    for item in res.json()["videos"]:
        assert item["channel_id"] == t["ch_studio"]
        assert [c["id"] for c in item["categories"]] == [t["cat_feature"]]
        assert item["watch_status"] == "watched"

    # FTS5 search reflects newly added channel, category, tag, and person.
    for term in ("StudioOne", "Feature", "SciFi", "Alice"):
        found = client.get(f"/api/libraries/{lib_a}/videos", params={"q": term}).json()
        assert {v["id"] for v in found} == {v0, v1, v2}

    # Clear channel & category, remove tag, replace person -> FTS5 removes stale tokens.
    res = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={
            "video_ids": [v0, v1],
            "channel_id": None,
            "categories": {"mode": "replace", "ids": []},
            "watch_status": "in_progress",
            "tags": {"mode": "remove", "ids": [t["t_scifi"]]},
            "people": {"mode": "replace", "ids": [t["p_bob"]]},
        },
    )
    assert res.status_code == 200
    for item in res.json()["videos"]:
        assert item["channel_id"] is None
        assert item["categories"] == []
        assert item["watch_status"] == "in_progress"

    assert {
        v["id"]
        for v in client.get(f"/api/libraries/{lib_a}/videos", params={"q": "StudioOne"}).json()
    } == {v2}
    assert {
        v["id"]
        for v in client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Feature"}).json()
    } == {v2}
    assert {
        v["id"]
        for v in client.get(f"/api/libraries/{lib_a}/videos", params={"q": "SciFi"}).json()
    } == {v2}
    assert {
        v["id"]
        for v in client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Alice"}).json()
    } == {v2}
    assert {
        v["id"]
        for v in client.get(f"/api/libraries/{lib_a}/videos", params={"q": "Bob"}).json()
    } == {v0, v1}

    # Watch status filter + unselected v3 intact.
    assert {
        v["id"]
        for v in client.get(
            f"/api/libraries/{lib_a}/videos", params={"watch_status": "in_progress"}
        ).json()
    } == {v0, v1}
    assert {
        v["id"]
        for v in client.get(
            f"/api/libraries/{lib_a}/videos", params={"watch_status": "watched"}
        ).json()
    } == {v2}
    v3_data = client.get(f"/api/libraries/{lib_a}/videos/{v3}").json()
    assert v3_data["channel_id"] is None
    assert v3_data["watch_status"] == "unwatched"


def test_bulk_empty_and_invalid_payloads(tmp_path: Path) -> None:
    client, _, lib_a, _, a_vids, _, _, _ = _setup_two_libraries(tmp_path)
    v0 = a_vids[0]

    # Non-existent library.
    res = client.post(
        "/api/libraries/9999/videos/bulk",
        json={"video_ids": [v0], "watch_status": "watched"},
    )
    assert res.status_code == 404

    # Empty video_ids.
    res = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={"video_ids": [], "watch_status": "watched"},
    )
    assert res.status_code == 422

    # Missing all mutation fields.
    res = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={"video_ids": [v0]},
    )
    assert res.status_code == 400

    # Invalid mode.
    res = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={"video_ids": [v0], "tags": {"mode": "merge", "ids": []}},
    )
    assert res.status_code == 422

    # Explicit nulls on non-nullable fields.
    for field in ("tags", "people", "categories", "watch_status"):
        res = client.post(
            f"/api/libraries/{lib_a}/videos/bulk",
            json={"video_ids": [v0], field: None},
        )
        assert res.status_code == 400

    # Invalid watch status value.
    res = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={"video_ids": [v0], "watch_status": "completed"},
    )
    assert res.status_code == 422


def test_bulk_strict_two_library_isolation_and_atomicity(tmp_path: Path) -> None:
    client, db_path, lib_a, lib_b, a_vids, b_vid, tax_a, tax_b = _setup_two_libraries(tmp_path)
    v0, v1 = a_vids[0], a_vids[1]

    # Seed valid baseline on v0 so we can prove rollback leaves it untouched.
    client.patch(
        f"/api/libraries/{lib_a}/videos/{v0}",
        json={"channel_id": tax_a["ch_studio"], "tag_ids": [tax_a["t_action"]]},
    )

    # Cross-library video_id mixed with valid video_id -> 404, zero partial changes.
    res = client.post(
        f"/api/libraries/{lib_a}/videos/bulk",
        json={
            "video_ids": [v0, b_vid],
            "channel_id": tax_a["ch_indie"],
            "tags": {"mode": "add", "ids": [tax_a["t_scifi"]]},
        },
    )
    assert res.status_code == 404
    assert client.get(f"/api/libraries/{lib_a}/videos/{v0}").json()["channel_id"] == tax_a["ch_studio"]
    assert client.get(f"/api/libraries/{lib_b}/videos/{b_vid}").json()["channel_id"] is None

    # Cross-library taxonomy IDs (tag, person, channel, category) -> 400, zero partial changes.
    cross_payloads = [
        {"video_ids": [v0, v1], "channel_id": tax_a["ch_indie"], "tags": {"mode": "add", "ids": [tax_b["t_fps"]]}},
        {"video_ids": [v0, v1], "channel_id": tax_a["ch_indie"], "people": {"mode": "replace", "ids": [tax_b["p_dave"]]}},
        {"video_ids": [v0, v1], "channel_id": tax_b["ch_twitch"]},
        {"video_ids": [v0, v1], "categories": {"mode": "add", "ids": [tax_b["cat_ranked"]]}, "watch_status": "watched"},
    ]
    for payload in cross_payloads:
        res = client.post(f"/api/libraries/{lib_a}/videos/bulk", json=payload)
        assert res.status_code == 400

    # Verify v0, v1, and b_vid were never partially mutated.
    v0_after = client.get(f"/api/libraries/{lib_a}/videos/{v0}").json()
    v1_after = client.get(f"/api/libraries/{lib_a}/videos/{v1}").json()
    b_after = client.get(f"/api/libraries/{lib_b}/videos/{b_vid}").json()
    assert v0_after["channel_id"] == tax_a["ch_studio"]
    assert [x["id"] for x in v0_after["tags"]] == [tax_a["t_action"]]
    assert v1_after["channel_id"] is None
    assert v1_after["watch_status"] == "unwatched"
    assert b_after["channel_id"] is None
    assert b_after["tags"] == []

    # Direct repo-level checks raise typed errors.
    with pytest.raises(VideoNotFoundError):
        bulk_update_videos(db_path, lib_a, [v0, b_vid], watch_status="watched")
    with pytest.raises(InvalidTaxonomyReferenceError):
        bulk_update_videos(
            db_path,
            lib_a,
            [v0],
            tags=BulkTaxonomyOp(mode="add", ids=(tax_a["t_action"], tax_b["t_fps"])),
        )
