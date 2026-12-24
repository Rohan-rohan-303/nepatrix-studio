from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from studio.core import index
from studio.core.files import atomic_write_json
from studio.sync import engine
from studio.sync.manifest import load_entry, save_entry


def sample_file(workspace, name: str = "clip.mp4", content: bytes = b"index clip") -> Path:
    path = workspace.tmp / "incoming" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def write_story(
    workspace,
    slug: str = "2026-12-momo",
    *,
    status: str = "SCRIPTING",
    title: str = "Momo pilot",
    confidential: bool = True,
) -> dict:
    document = {
        "slug": slug,
        "title": title,
        "series": "labs",
        "status": status,
        "priority": 1,
        "platforms": ["youtube", "tiktok"],
        "owner": "rohan",
        "gates": {"facts_verified": True},
        "confidential": confidential,
        "created_at": "2026-12-26T08:00:00Z",
        "updated_at": "2026-12-26T08:30:00Z",
    }
    path = workspace.data / "stories" / slug / "story.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, document)
    return document


def write_job(
    workspace,
    job_id: str = "job-claimed-1",
    *,
    state: str = "claimed",
) -> dict:
    claim = None
    if state == "claimed":
        claim = {"runner": "runner-a", "at": "2026-12-26T09:01:00Z"}
    document = {
        "id": job_id,
        "schema": "job.v1",
        "type": "script.draft",
        "story": "stories/2026-12-momo",
        "inputs": [{"kind": "text", "ref": "stories/2026-12-momo/facts.md"}],
        "prompt": "prompts/script_draft.md",
        "params": {"platform": "tiktok", "language": "ne"},
        "output_schema": "schemas/script.v1.json",
        "constraints": {"no_new_facts": True, "max_cost_npr": 0},
        "created_at": "2026-12-26T09:00:00Z",
        "status": state,
        "claim": claim,
    }
    path = workspace.data / "jobs" / state / f"{job_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, document)
    return document


def write_result(workspace, job_id: str = "job-claimed-1") -> dict:
    document = {
        "job_id": job_id,
        "schema": "result.v1",
        "runner": "runner-a",
        "model": "model-x",
        "produced_at": "2026-12-26T09:05:00Z",
        "output": {"text": "script draft"},
        "artifacts": [
            {
                "sha256": "a" * 64,
                "path": "stories/2026-12-momo/draft.json",
                "ai_generated": False,
            }
        ],
        "cost": {"npr": 0},
        "notes": "test result",
    }
    path = workspace.data / "results" / f"{job_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, document)
    return document


def query_all(db_path: Path, table: str) -> list[sqlite3.Row]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(f"SELECT * FROM {table}").fetchall()
    finally:
        conn.close()


def test_reindex_builds_sqlite_from_all_data_files(workspace):
    added = engine.add_file(workspace.config, sample_file(workspace)).entry
    write_story(workspace)
    write_job(workspace)
    write_result(workspace)

    info = engine.reindex(workspace.config)
    assert info["entries"] == 1
    assert info["by_state"] == {"local": 1}
    assert info["stories"] == 1
    assert info["jobs"] == 1
    assert info["results"] == 1
    assert info["sqlite"] is True
    db_path = Path(info["index_path"])
    assert db_path == workspace.root / ".studio" / "index.sqlite"
    assert db_path.is_file()
    assert list((workspace.root / ".studio").glob("*.tmp")) == []

    meta = {row["key"]: row["value"] for row in query_all(db_path, "meta")}
    assert meta["schema_version"] == str(index.INDEX_SCHEMA_VERSION)
    assert meta["rebuilt_at"] == info["indexed_at"]

    assets = query_all(db_path, "assets")
    assert len(assets) == 1
    asset = assets[0]
    assert asset["sha256"] == added["sha256"]
    assert asset["path"] == "clip.mp4"
    assert asset["state"] == "local"
    assert asset["pinned"] == 0
    assert asset["locked_by"] is None
    assert asset["manifest_file"] == f"manifest/{added['sha256'][:2]}/{added['sha256']}.json"

    stories = query_all(db_path, "stories")
    assert len(stories) == 1
    story = stories[0]
    assert story["slug"] == "2026-12-momo"
    assert story["title"] == "Momo pilot"
    assert story["series"] == "labs"
    assert story["status"] == "SCRIPTING"
    assert story["priority"] == 1
    assert json.loads(story["platforms_json"]) == ["youtube", "tiktok"]
    assert json.loads(story["gates_json"]) == {"facts_verified": True}
    assert story["confidential"] == 1
    assert story["file_path"] == "stories/2026-12-momo/story.json"

    jobs = query_all(db_path, "jobs")
    assert len(jobs) == 1
    job = jobs[0]
    assert job["id"] == "job-claimed-1"
    assert job["type"] == "script.draft"
    assert job["status"] == "claimed"
    assert job["runner"] == "runner-a"
    assert job["claimed_at"] == "2026-12-26T09:01:00Z"
    assert json.loads(job["params_json"]) == {"platform": "tiktok", "language": "ne"}
    assert json.loads(job["inputs_json"])[0]["ref"] == "stories/2026-12-momo/facts.md"
    assert json.loads(job["constraints_json"])["no_new_facts"] is True
    assert job["file_path"] == "jobs/claimed/job-claimed-1.json"

    results = query_all(db_path, "results")
    assert len(results) == 1
    result = results[0]
    assert result["job_id"] == "job-claimed-1"
    assert result["runner"] == "runner-a"
    assert result["model"] == "model-x"
    assert result["cost_npr"] == 0.0
    assert json.loads(result["output_json"]) == {"text": "script draft"}
    assert json.loads(result["artifacts_json"])[0]["path"] == "stories/2026-12-momo/draft.json"
    assert result["notes"] == "test result"
    assert result["file_path"] == "results/job-claimed-1.json"

    assert index.counts(workspace.config) == {
        "assets": 1,
        "stories": 1,
        "jobs": 1,
        "results": 1,
    }


def test_rebuild_removes_stale_rows(workspace):
    engine.add_file(workspace.config, sample_file(workspace))
    write_story(workspace)
    write_job(workspace)
    write_result(workspace)
    engine.reindex(workspace.config)

    (workspace.data / "stories" / "2026-12-momo" / "story.json").unlink()
    (workspace.data / "results" / "job-claimed-1.json").unlink()
    info = engine.reindex(workspace.config)
    assert info["stories"] == 0
    assert info["results"] == 0
    assert info["jobs"] == 1
    assert info["entries"] == 1

    manifest_files = list((workspace.data / "manifest").glob("*/*.json"))
    assert len(manifest_files) == 1
    manifest_files[0].unlink()
    info = engine.reindex(workspace.config)
    assert info["entries"] == 0
    assert info["jobs"] == 1


def test_rebuild_failure_preserves_previous_index_and_cleans_tmp(workspace):
    engine.add_file(workspace.config, sample_file(workspace))
    write_story(workspace)
    engine.reindex(workspace.config)
    db_path = workspace.root / ".studio" / "index.sqlite"
    before = db_path.read_bytes()

    bad_story = workspace.data / "stories" / "2026-12-momo" / "story.json"
    bad_story.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(index.IndexBuildError):
        engine.reindex(workspace.config)

    assert db_path.read_bytes() == before
    assert list((workspace.root / ".studio").glob("*.tmp")) == []
    counts = index.counts(workspace.config)
    assert counts["assets"] == 1
    assert counts["stories"] == 1

    # A schema-invalid document also fails atomically.
    bad_story.write_text(json.dumps({"slug": "bad"}), encoding="utf-8")
    with pytest.raises(index.IndexBuildError):
        engine.reindex(workspace.config)
    assert db_path.read_bytes() == before


def test_reindex_rejects_manifest_filename_sha_mismatch(workspace):
    entry = {
        "sha256": "a" * 64,
        "path": "clip.mp4",
        "size": 1,
        "mime": "video/mp4",
        "remote": None,
        "state": "local",
        "pinned": False,
        "locked_by": None,
        "media": {"duration_s": None, "fps": None, "width": None, "height": None, "start_tc": None},
        "rights": {"permission": "own", "licence": None, "ai_generated": False, "source_url": None},
        "added_at": "2026-12-26T08:00:00Z",
        "updated_at": "2026-12-26T08:00:00Z",
    }
    wrong_path = workspace.data / "manifest" / "aa" / f"{'b' * 64}.json"
    atomic_write_json(wrong_path, entry)
    with pytest.raises(index.IndexBuildError) as exc:
        engine.reindex(workspace.config)
    assert "filename" in str(exc.value) or "sha256" in str(exc.value)
    assert not (workspace.root / ".studio" / "index.sqlite").exists()


def test_status_auto_builds_index_and_recovers_corrupt_db(workspace):
    engine.add_file(workspace.config, sample_file(workspace))
    db_path = workspace.root / ".studio" / "index.sqlite"
    assert not db_path.exists()

    report = engine.status_report(workspace.config)
    assert report["summary"]["entries"] == 1
    assert db_path.is_file()

    db_path.write_bytes(b"this is not a sqlite database")
    report = engine.status_report(workspace.config)
    assert report["summary"]["entries"] == 1
    assert report["entries"][0]["path"] == "clip.mp4"
    # The rebuilt file is valid SQLite again.
    assert query_all(db_path, "meta")


def test_status_reads_index_and_reindex_picks_up_external_manifest_edit(workspace):
    added = engine.add_file(workspace.config, sample_file(workspace)).entry
    report = engine.status_report(workspace.config)
    assert report["entries"][0]["path"] == "clip.mp4"

    # Simulate an external file edit that bypasses incremental index updates.
    entry = load_entry(workspace.data, added["sha256"])
    entry["path"] = "renamed/clip.mp4"
    save_entry(workspace.data, entry)

    stale = engine.status_report(workspace.config)
    assert stale["entries"][0]["path"] == "clip.mp4"

    engine.reindex(workspace.config)
    fresh = engine.status_report(workspace.config)
    assert fresh["entries"][0]["path"] == "renamed/clip.mp4"


def test_asset_mutations_incrementally_update_existing_index(workspace, fake_hf):
    added = engine.add_file(workspace.config, sample_file(workspace)).entry
    sha = added["sha256"]
    engine.reindex(workspace.config)
    db_path = workspace.root / ".studio" / "index.sqlite"

    def asset_row() -> sqlite3.Row:
        rows = query_all(db_path, "assets")
        assert len(rows) == 1
        return rows[0]

    assert asset_row()["state"] == "local"

    engine.pin_entries(workspace.config, [load_entry(workspace.data, sha)], True)
    assert asset_row()["pinned"] == 1
    engine.pin_entries(workspace.config, [load_entry(workspace.data, sha)], False)
    assert asset_row()["pinned"] == 0

    engine.lock_entries(workspace.config, [load_entry(workspace.data, sha)], True, owner="alice")
    assert asset_row()["locked_by"] == "alice"
    engine.lock_entries(workspace.config, [load_entry(workspace.data, sha)], False)
    assert asset_row()["locked_by"] is None

    engine.push_entries(workspace.config, [load_entry(workspace.data, sha)], fake_hf)
    row = asset_row()
    assert row["state"] == "warm"
    assert row["remote"] == fake_hf.remote_uri(sha)

    engine.offload_entries(workspace.config, [load_entry(workspace.data, sha)], fake_hf)
    assert asset_row()["state"] == "cold"

    engine.pull_entries(workspace.config, [load_entry(workspace.data, sha)], fake_hf)
    assert asset_row()["state"] == "warm"


def test_index_not_updated_when_corrupt_then_status_rebuilds(workspace):
    added = engine.add_file(workspace.config, sample_file(workspace)).entry
    db_path = workspace.root / ".studio" / "index.sqlite"
    db_path.write_bytes(b"corrupt index")
    # Incremental update silently skips an unusable index; file writes still succeed.
    engine.pin_entries(workspace.config, [load_entry(workspace.data, added["sha256"])], True)
    assert db_path.read_bytes() == b"corrupt index"

    report = engine.status_report(workspace.config)
    assert report["entries"][0]["pinned"] is True
    assert query_all(db_path, "assets")[0]["pinned"] == 1
