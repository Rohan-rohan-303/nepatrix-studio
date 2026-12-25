from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from studio.api.app import create_app
from studio.core.files import atomic_write_json


def _seed_story(data_dir: Path, slug: str = "momo-ad") -> None:
    story_dir = data_dir / "stories" / slug
    story_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(
        story_dir / "story.json",
        {
            "slug": slug,
            "title": "Momo Ad",
            "series": "labs",
            "status": "SCRIPTING",
            "priority": 1,
            "platforms": ["tiktok"],
            "owner": "rohan",
            "gates": {"facts_verified": True},
            "confidential": False,
            "killed_reason": None,
            "created_at": "2026-12-25T00:00:00Z",
            "updated_at": "2026-12-25T00:00:00Z",
        },
    )
    (story_dir / "facts.md").write_text("- Verified fact one.\n", encoding="utf-8")


def _sample_script(text: str = "यो नेपाली स्क्रिप्ट हो।") -> dict:
    return {
        "platform": "tiktok",
        "language": "ne",
        "hook": "हुक लाइन",
        "beats": [{"name": "Hook", "text": "सुरु"}],
        "text": text,
        "word_count": len(text.split()),
        "est_duration": round(len(text.split()) / 2.5, 1),
        "based_on": None,
    }


def test_api_jobs_end_to_end_and_events(workspace, fake_hf):
    _seed_story(workspace.data)
    app = create_app(config=workspace.config, hf_factory=lambda _cfg: fake_hf)
    client = TestClient(app)

    # Create job
    resp = client.post(
        "/api/jobs",
        json={"type": "script.draft", "story": "momo-ad", "params": {"platform": "tiktok"}},
    )
    assert resp.status_code == 201, resp.text
    job = resp.json()
    job_id = job["id"]

    # List with filters
    resp = client.get("/api/jobs", params={"state": "open", "type": "script.draft"})
    assert resp.status_code == 200
    assert [item["id"] for item in resp.json()] == [job_id]

    # Context pack
    resp = client.get(f"/api/jobs/{job_id}/context-pack")
    assert resp.status_code == 200
    assert f"# NEPATRIX JOB {job_id}" in resp.text
    assert "Verified fact one." in resp.text

    # Claim
    resp = client.post(
        f"/api/jobs/{job_id}/claim", json={"runner": "agent:local", "push": False}
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "claimed"

    # Submit invalid output -> 422
    resp = client.post(
        f"/api/jobs/{job_id}/submit",
        json={"runner": "agent:local", "model": "free", "output": {"bad": True}, "push": False},
    )
    assert resp.status_code == 422

    # Submit valid output
    resp = client.post(
        f"/api/jobs/{job_id}/submit",
        json={
            "runner": "agent:local",
            "model": "free",
            "output": _sample_script("नयाँ एपीआई स्क्रिप्ट।"),
            "push": False,
        },
    )
    assert resp.status_code == 200
    submitted = resp.json()
    assert submitted["job"]["status"] == "done"
    claims = submitted["result"]["claims"]
    assert claims and claims[0]["status"] == "unverified"

    # Check a factual claim off; unknown claims are 404.
    claim_id = claims[0]["id"]
    resp = client.post(
        f"/api/results/{job_id}/claims/{claim_id}", json={"verified": True}
    )
    assert resp.status_code == 200
    assert resp.json()["result"]["claims"][0]["status"] == "verified"
    assert resp.json()["result"]["claims"][0]["verified_at"]
    missing_claim = client.post(
        f"/api/results/{job_id}/claims/claim_missing", json={"verified": True}
    )
    assert missing_claim.status_code == 404

    # Get job + result + diff
    resp = client.get(f"/api/jobs/{job_id}")
    assert resp.status_code == 200
    assert resp.json()["result"]["job_id"] == job_id
    assert resp.json()["diff"] is not None

    resp = client.get(f"/api/results/{job_id}/diff")
    assert resp.status_code == 200
    assert resp.json()["b"] == "proposed"

    # Accept result -> writes script.v1.json
    resp = client.post(f"/api/results/{job_id}/accept", json={})
    assert resp.status_code == 200
    assert resp.json()["accepted_path"] == "stories/momo-ad/scripts/script.v1.json"

    # Missing job -> 404
    assert client.get("/api/jobs/does-not-exist").status_code == 404


def test_api_import_and_reject_with_reopen(workspace, fake_hf):
    _seed_story(workspace.data)
    app = create_app(config=workspace.config, hf_factory=lambda _cfg: fake_hf)
    client = TestClient(app)

    job = client.post("/api/jobs", json={"type": "script.draft", "story": "momo-ad"}).json()
    job_id = job["id"]

    # Import invalid schema -> recorded as rejected:schema
    resp = client.post(
        f"/api/jobs/{job_id}/import-result",
        json={"text": '{"oops": 1}', "model": "chat-a"},
    )
    assert resp.status_code == 200
    assert resp.json()["schema_valid"] is False
    assert resp.json()["result"]["review"]["status"] == "rejected:schema"

    # Import valid JSON
    payload = json.dumps(_sample_script("च्याट स्क्रिप्ट"), ensure_ascii=False)
    resp = client.post(
        f"/api/jobs/{job_id}/import-result",
        json={"text": f"```json\n{payload}\n```", "model": "chat-b"},
    )
    assert resp.status_code == 200
    assert resp.json()["schema_valid"] is True
    assert resp.json()["job"]["status"] == "done"

    # Reject with reopen
    resp = client.post(
        f"/api/results/{job_id}/reject",
        json={"reason": "needs stronger hook", "reopen": True},
    )
    assert resp.status_code == 200
    assert resp.json()["result"]["review"]["status"] == "rejected"
    assert resp.json()["job"]["status"] == "open"


def test_api_context_pack_confidential_requires_confirmation(workspace, fake_hf):
    story_dir = workspace.data / "stories" / "momo-ad"
    _seed_story(workspace.data)
    story = json.loads((story_dir / "story.json").read_text(encoding="utf-8"))
    story["confidential"] = True
    (story_dir / "story.json").write_text(json.dumps(story), encoding="utf-8")

    app = create_app(config=workspace.config, hf_factory=lambda _cfg: fake_hf)
    client = TestClient(app)
    job = client.post("/api/jobs", json={"type": "script.draft", "story": "momo-ad"}).json()

    resp = client.get(f"/api/jobs/{job['id']}/context-pack")
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "confidential"

    resp = client.get(
        f"/api/jobs/{job['id']}/context-pack",
        params={"confirm_confidential": "true"},
    )
    assert resp.status_code == 200
    assert "Verified fact one." in resp.text
