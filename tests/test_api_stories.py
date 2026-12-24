from __future__ import annotations

import json
import sqlite3

from fastapi.testclient import TestClient

from studio.api.app import create_app
from studio.core.index import index_path
from studio.sync.engine import reindex
from studio.core.schemas import validate_with_schema


def make_client(workspace, fake_hf) -> TestClient:
    app = create_app(workspace.config, hf_factory=lambda cfg: fake_hf)
    return TestClient(app)


def payload(**overrides):
    data = {
        "slug": "2026-12-momo-ad",
        "title": "Momo ad",
        "series": "labs",
        "platforms": ["youtube"],
        "priority": 2,
    }
    data.update(overrides)
    return data


def test_create_read_and_list_story(workspace, fake_hf):
    before = workspace.git.unpushed_count()
    with make_client(workspace, fake_hf) as client:
        response = client.get("/api/stories")
        assert response.status_code == 200
        assert response.json() == []

        created = client.post("/api/stories", json=payload())
        assert created.status_code == 201
        story = created.json()
        assert story["slug"] == "2026-12-momo-ad"
        assert story["title"] == "Momo ad"
        assert story["series"] == "labs"
        assert story["status"] == "IDEA"
        assert story["priority"] == 2
        assert story["platforms"] == ["youtube"]
        assert story["owner"]  # OS user default
        assert story["gates"] == {}
        assert story["confidential"] is False
        assert story["created_at"].endswith("Z")
        assert story["updated_at"].endswith("Z")

        story_file = workspace.data / "stories" / "2026-12-momo-ad" / "story.json"
        assert story_file.is_file()
        on_disk = json.loads(story_file.read_text(encoding="utf-8"))
        assert on_disk == story
        validate_with_schema(
            on_disk, workspace.data / "schemas" / "story.v1.json"
        )

        listed = client.get("/api/stories")
        assert listed.status_code == 200
        assert [s["slug"] for s in listed.json()] == ["2026-12-momo-ad"]

        fetched = client.get("/api/stories/2026-12-momo-ad")
        assert fetched.status_code == 200
        assert fetched.json() == story

        filtered = client.get("/api/stories", params={"status": "IDEA"})
        assert len(filtered.json()) == 1
        assert client.get("/api/stories", params={"status": "READY"}).json() == []
        assert client.get("/api/stories", params={"series": "labs"}).json()
        assert client.get("/api/stories", params={"series": "other"}).json() == []

    assert workspace.git.unpushed_count() == before + 1
    log = workspace.git._run("log", "-1", "--pretty=%s").stdout.strip()
    assert log == "story: create 2026-12-momo-ad"


def test_create_defaults_and_conflicts(workspace, fake_hf):
    with make_client(workspace, fake_hf) as client:
        response = client.post(
            "/api/stories",
            json={"slug": "minimal-story", "title": "Minimal"},
        )
        assert response.status_code == 201
        story = response.json()
        assert story["series"] == "default"
        assert story["status"] == "IDEA"
        assert story["priority"] == 0
        assert story["platforms"] == []

        duplicate = client.post(
            "/api/stories",
            json={"slug": "minimal-story", "title": "Again"},
        )
        assert duplicate.status_code == 409

        bad_slug = client.post(
            "/api/stories",
            json={"slug": "Bad Slug!", "title": "Nope"},
        )
        assert bad_slug.status_code == 422

        duplicate_platforms = client.post(
            "/api/stories",
            json={
                "slug": "dup-platforms",
                "title": "Dup",
                "platforms": ["youtube", "youtube"],
            },
        )
        assert duplicate_platforms.status_code == 422

        extra = client.post(
            "/api/stories",
            json={"slug": "extra", "title": "Extra", "bogus": 1},
        )
        assert extra.status_code == 422

        missing = client.get("/api/stories/no-such-story")
        assert missing.status_code == 404
        assert client.get("/api/stories/../escape").status_code == 404


def test_create_respects_gates_and_killed_reason(workspace, fake_hf):
    with make_client(workspace, fake_hf) as client:
        blocked = client.post(
            "/api/stories",
            json=payload(slug="gated", status="SCRIPTING"),
        )
        assert blocked.status_code == 409
        detail = blocked.json()["detail"]
        assert detail["code"] == "gate_blocked"
        assert any("facts_verified" in r for r in detail["reasons"])
        assert not (workspace.data / "stories" / "gated" / "story.json").exists()

        invalid_status = client.post(
            "/api/stories",
            json=payload(slug="bad-status", status="BOGUS"),
        )
        assert invalid_status.status_code == 422

        allowed = client.post(
            "/api/stories",
            json=payload(
                slug="gated-ok",
                status="SCRIPTING",
                gates={"facts_verified": True},
            ),
        )
        assert allowed.status_code == 201
        assert allowed.json()["status"] == "SCRIPTING"

        killed_no_reason = client.post(
            "/api/stories",
            json=payload(slug="dead", status="KILLED"),
        )
        assert killed_no_reason.status_code == 409
        assert "KILLED" in killed_no_reason.json()["detail"]["reasons"][0]

        killed = client.post(
            "/api/stories",
            json=payload(
                slug="dead-ok", status="KILLED", killed_reason="duplicate idea"
            ),
        )
        assert killed.status_code == 201
        assert killed.json()["killed_reason"] == "duplicate idea"


def test_patch_story_updates_metadata_and_rejects_status(workspace, fake_hf):
    with make_client(workspace, fake_hf) as client:
        original = client.post("/api/stories", json=payload()).json()

        patched = client.patch(
            "/api/stories/2026-12-momo-ad",
            json={
                "title": "Momo ad revised",
                "priority": 5,
                "platforms": ["youtube", "tiktok"],
                "gates": {"facts_verified": True},
                "confidential": True,
            },
        )
        assert patched.status_code == 200
        story = patched.json()
        assert story["title"] == "Momo ad revised"
        assert story["priority"] == 5
        assert story["platforms"] == ["youtube", "tiktok"]
        assert story["gates"] == {"facts_verified": True}
        assert story["confidential"] is True
        assert story["status"] == "IDEA"
        assert story["created_at"] == original["created_at"]

        on_disk = json.loads(
            (
                workspace.data / "stories" / "2026-12-momo-ad" / "story.json"
            ).read_text(encoding="utf-8")
        )
        assert on_disk["title"] == "Momo ad revised"

        # Status changes must go through /move so gates are enforced.
        via_patch = client.patch(
            "/api/stories/2026-12-momo-ad", json={"status": "READY"}
        )
        assert via_patch.status_code == 422

        null_title = client.patch(
            "/api/stories/2026-12-momo-ad", json={"title": None}
        )
        assert null_title.status_code == 422

        invalid_platforms = client.patch(
            "/api/stories/2026-12-momo-ad",
            json={"platforms": ["youtube", "youtube"]},
        )
        assert invalid_platforms.status_code == 422

        assert client.patch("/api/stories/nope", json={"title": "x"}).status_code == 404


def test_move_workflow_with_gates(workspace, fake_hf):
    with make_client(workspace, fake_hf) as client:
        client.post("/api/stories", json=payload()).raise_for_status()
        url = "/api/stories/2026-12-momo-ad/move"

        assert client.post(url, json={"status": "SHORTLISTED"}).json()["status"] == "SHORTLISTED"
        assert client.post(url, json={"status": "RESEARCHING"}).json()["status"] == "RESEARCHING"

        blocked = client.post(url, json={"status": "SCRIPTING"})
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["code"] == "gate_blocked"
        assert blocked.json()["detail"]["required_gates"] == ["facts_verified"]

        # Gate on next column only; current story needs facts_verified now.
        blocked_recording = client.post(url, json={"status": "RECORDING"})
        assert blocked_recording.status_code == 409
        assert blocked_recording.json()["detail"]["required_gates"] == ["script_approved"]

        client.patch(
            "/api/stories/2026-12-momo-ad", json={"gates": {"facts_verified": True}}
        ).raise_for_status()
        assert client.post(url, json={"status": "SCRIPTING"}).status_code == 200

        blocked = client.post(url, json={"status": "RECORDING"})
        assert blocked.status_code == 409
        assert "script_approved" in blocked.json()["detail"]["reasons"][0]

        client.patch(
            "/api/stories/2026-12-momo-ad",
            json={"gates": {"facts_verified": True, "script_approved": True}},
        ).raise_for_status()
        assert client.post(url, json={"status": "RECORDING"}).json()["status"] == "RECORDING"
        assert client.post(url, json={"status": "ASSEMBLY"}).json()["status"] == "ASSEMBLY"
        assert client.post(url, json={"status": "EDITING"}).json()["status"] == "EDITING"

        blocked = client.post(url, json={"status": "READY"})
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["required_gates"] == ["publish_review"]

        client.patch(
            "/api/stories/2026-12-momo-ad",
            json={
                "gates": {
                    "facts_verified": True,
                    "script_approved": True,
                    "publish_review": True,
                }
            },
        ).raise_for_status()
        assert client.post(url, json={"status": "READY"}).json()["status"] == "READY"
        assert client.post(url, json={"status": "PUBLISHED"}).json()["status"] == "PUBLISHED"
        assert client.post(url, json={"status": "ARCHIVED"}).json()["status"] == "ARCHIVED"

        assert client.post(url, json={"status": "BOGUS"}).status_code == 422

        # Moving to the same status is a no-op.
        unchanged = client.post(url, json={"status": "ARCHIVED"})
        assert unchanged.status_code == 200
        assert unchanged.json()["status"] == "ARCHIVED"

        assert client.post("/api/stories/missing/move", json={"status": "IDEA"}).status_code == 404


def test_move_to_killed_requires_reason(workspace, fake_hf):
    with make_client(workspace, fake_hf) as client:
        client.post("/api/stories", json=payload()).raise_for_status()
        url = "/api/stories/2026-12-momo-ad/move"

        for body in ({"status": "KILLED"}, {"status": "KILLED", "reason": "  "}):
            response = client.post(url, json=body)
            assert response.status_code == 409
            assert "KILLED" in response.json()["detail"]["reasons"][0]

        killed = client.post(
            url, json={"status": "KILLED", "reason": "budget dropped"}
        )
        assert killed.status_code == 200
        story = killed.json()
        assert story["status"] == "KILLED"
        assert story["killed_reason"] == "budget dropped"

        on_disk = json.loads(
            (
                workspace.data / "stories" / "2026-12-momo-ad" / "story.json"
            ).read_text(encoding="utf-8")
        )
        validate_with_schema(
            on_disk, workspace.data / "schemas" / "story.v1.json"
        )


def test_story_mutations_update_existing_index(workspace, fake_hf):
    reindex(workspace.config)
    with make_client(workspace, fake_hf) as client:
        client.post("/api/stories", json=payload()).raise_for_status()
        client.patch(
            "/api/stories/2026-12-momo-ad",
            json={"title": "Changed", "gates": {"facts_verified": True}},
        ).raise_for_status()
        client.post(
            "/api/stories/2026-12-momo-ad/move", json={"status": "SCRIPTING"}
        ).raise_for_status()

    with sqlite3.connect(index_path(workspace.config)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM stories").fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert row["slug"] == "2026-12-momo-ad"
    assert row["title"] == "Changed"
    assert row["status"] == "SCRIPTING"
    assert json.loads(row["gates_json"]) == {"facts_verified": True}
    assert row["file_path"] == "stories/2026-12-momo-ad/story.json"
