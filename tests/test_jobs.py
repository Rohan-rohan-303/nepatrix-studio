from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from studio.core.config import Config
from studio.core.files import atomic_write_json, read_json
from studio.core.index import rebuild
from studio.jobs import (
    ConfidentialContentError,
    JobConflictError,
    JobPushError,
    JobValidationError,
    ResultConflictError,
    ResultImportError,
    ResultValidationError,
    accept_result,
    claim_job,
    compute_result_diff,
    create_job,
    extract_json_from_text,
    fail_job,
    import_result_text,
    list_jobs,
    load_job,
    load_result,
    reject_result,
    release_stale_claims,
    render_context_pack,
    reopen_job,
    submit_job,
    update_claim_verified,
)
from studio.sync import engine
from studio.sync.git import GitRepo
from tests.conftest import run_git


def _seed_story(data_dir: Path, slug: str = "momo-ad") -> Path:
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
    (story_dir / "facts.md").write_text("- Momo shop opened in 2024.\n", encoding="utf-8")
    atomic_write_json(
        story_dir / "sources.json",
        {
            "sources": [
                {
                    "url": "https://example.com/momo",
                    "publisher": "Example",
                    "published_at": "2026-12-01",
                    "type": "primary",
                    "verified": True,
                    "notes": None,
                }
            ]
        },
    )
    (data_dir / "prompts").mkdir(parents=True, exist_ok=True)
    (data_dir / "prompts" / "script_draft.v1.md").write_text(
        "Write a crisp Nepali conversational script using ONLY facts.", encoding="utf-8"
    )
    return story_dir


def _sample_script(text: str = "यो ममो पसल २०२४ मा खुल्यो।", based_on: str | None = None) -> dict:
    return {
        "platform": "tiktok",
        "language": "ne",
        "hook": "काठमाडौँको यो ममो पसल!",
        "beats": [{"name": "Hook", "text": "सुरुवात"}],
        "text": text,
        "word_count": len(text.split()),
        "est_duration": round(len(text.split()) / 2.5, 1),
        "based_on": based_on,
    }


def _seed_script_v1(story_dir: Path) -> Path:
    scripts_dir = story_dir / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    path = scripts_dir / "script.v1.json"
    atomic_write_json(path, _sample_script("पुरानो स्क्रिप्ट।"))
    return path


def test_create_job_derives_inputs_and_indexes(workspace):
    _seed_story(workspace.data)
    rebuild(workspace.config)

    job = create_job(
        workspace.config,
        job_type="script.draft",
        story="momo-ad",
        prompt="prompts/script_draft.v1.md",
        params={"platform": "tiktok", "language": "ne"},
    )
    assert job["status"] == "open"
    assert job["story"] == "stories/momo-ad"
    assert job["output_schema"] == "schemas/script.v1.json"
    refs = [item["ref"] for item in job["inputs"]]
    assert "stories/momo-ad/facts.md" in refs
    assert "stories/momo-ad/sources.json" in refs
    assert (workspace.data / "jobs" / "open" / f"{job['id']}.json").is_file()
    assert len(list_jobs(workspace.config)) == 1

    asr_job = create_job(
        workspace.config,
        job_type="asr.transcribe",
        story="momo-ad",
        inputs=[{"kind": "text", "name": "narration_notes", "ref": "stories/momo-ad/facts.md"}],
        params={"language": "ne"},
    )
    assert asr_job["output_schema"] == "schemas/transcript.v1.json"


def test_create_job_auto_pushes_blob_input_and_fails_safely(workspace, fake_hf):
    _seed_story(workspace.data)
    source = workspace.tmp / "narration.wav"
    source.write_bytes(b"RIFFfakewavdata")
    add_result = engine.add_file(workspace.config, source, dest="stories/momo-ad/narration.wav")
    sha = add_result.entry["sha256"]

    # Simulated upload failure must NOT create an open job.
    fake_hf.fail_upload = True
    with pytest.raises(JobPushError):
        create_job(
            workspace.config,
            job_type="script.draft",
            story="momo-ad",
            inputs=[{"kind": "blob", "name": "narration", "ref": f"sha256:{sha}"}],
            hf=fake_hf,
        )
    assert list((workspace.data / "jobs" / "open").glob("*.json")) == []

    # Retry with working upload succeeds and pushes blob to HF first.
    fake_hf.fail_upload = False
    job = create_job(
        workspace.config,
        job_type="script.draft",
        story="momo-ad",
        inputs=[{"kind": "blob", "name": "narration", "ref": f"sha256:{sha}"}],
        hf=fake_hf,
    )
    assert sha in fake_hf.blobs
    assert job["status"] == "open"


def test_claim_race_between_two_runners(workspace):
    _seed_story(workspace.data)
    job = create_job(workspace.config, job_type="script.draft", story="momo-ad")
    job_id = job["id"]
    run_git(workspace.data, "push", "origin", "main")

    # Prepare a second runner clone of the same bare remote.
    root2 = workspace.tmp / "runner2_root"
    root2.mkdir(parents=True, exist_ok=True)
    clone2 = root2 / "data"
    subprocess.run(
        ["git", "clone", str(workspace.remote), str(clone2)],
        check=True,
        capture_output=True,
        text=True,
    )
    run_git(clone2, "config", "user.name", "Runner Two")
    run_git(clone2, "config", "user.email", "runner2@example.com")
    config2_path = root2 / "studio.toml"
    config2_path.write_text(
        f"""[paths]
root = "{root2.as_posix()}"

[repos]
data_git = "{workspace.remote.as_posix()}"
hf_media = "test/nepatrix-media"
""",
        encoding="utf-8",
    )
    config2 = Config.load(config2_path)

    # Runner 1 claims and pushes first -> wins.
    claimed = claim_job(workspace.config, job_id, "runner:one", push=True)
    assert claimed["status"] == "claimed"
    assert claimed["claim"]["runner"] == "runner:one"

    # Runner 2 tries to claim the same job without pulling first -> loses race.
    with pytest.raises(JobConflictError):
        claim_job(config2, job_id, "runner:two", git=GitRepo(clone2), push=True)

    # After pulling, runner 2 sees runner 1's claim.
    job_after, state_after, _ = load_job(config2, job_id)
    assert state_after == "claimed"
    assert job_after["claim"]["runner"] == "runner:one"


def test_lifecycle_claim_submit_fail_reopen_and_stale(workspace):
    _seed_story(workspace.data)
    job = create_job(workspace.config, job_type="script.draft", story="momo-ad")
    job_id = job["id"]

    # Cannot submit before claim unless allow_open=True.
    with pytest.raises(JobConflictError):
        submit_job(
            workspace.config,
            job_id,
            runner="agent:test",
            model="free-model",
            output=_sample_script(),
            push=False,
        )

    claimed = claim_job(workspace.config, job_id, "agent:test", push=False)
    assert claimed["status"] == "claimed"

    # Backdate claim to test stale claim release.
    stale_path = workspace.data / "jobs" / "claimed" / f"{job_id}.json"
    stale_doc = read_json(stale_path)
    old_time = (datetime.now(timezone.utc) - timedelta(hours=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    stale_doc["claim"]["at"] = old_time
    atomic_write_json(stale_path, stale_doc)

    released = release_stale_claims(workspace.config, max_age_hours=6, push=False)
    assert [j["id"] for j in released] == [job_id]
    assert load_job(workspace.config, job_id)[1] == "open"

    # Re-claim, validate bad output rejected, then submit valid output.
    claim_job(workspace.config, job_id, "agent:test", push=False)
    with pytest.raises(ResultValidationError):
        submit_job(
            workspace.config,
            job_id,
            runner="agent:test",
            model="free-model",
            output={"bad": "shape"},
            push=False,
        )

    done_job, result = submit_job(
        workspace.config,
        job_id,
        runner="agent:test",
        model="free-model",
        output=_sample_script("नयाँ स्क्रिप्ट।"),
        push=False,
    )
    assert done_job["status"] == "done"
    assert result["job_id"] == job_id
    assert (workspace.data / "results" / f"{job_id}.json").is_file()

    # Fail + reopen flow on a separate job.
    job2 = create_job(workspace.config, job_type="script.draft", story="momo-ad")
    failed = fail_job(workspace.config, job2["id"], "timeout", push=False)
    assert failed["status"] == "failed"
    assert failed["error"] == "timeout"
    reopened = reopen_job(workspace.config, job2["id"], reason="retry", push=False)
    assert reopened["status"] == "open"
    assert reopened["claim"] is None


def test_context_pack_and_extract_json(workspace):
    _seed_story(workspace.data)
    job = create_job(
        workspace.config,
        job_type="script.draft",
        story="momo-ad",
        prompt="prompts/script_draft.v1.md",
        params={"platform": "tiktok"},
    )
    pack = render_context_pack(workspace.config, job["id"])
    assert f"# NEPATRIX JOB {job['id']}" in pack
    assert "## Instructions" in pack
    assert "Momo shop opened in 2024." in pack
    assert "## Output format" in pack
    assert "## Rules" in pack

    assert extract_json_from_text('{"a": 1}') == {"a": 1}
    assert extract_json_from_text('Here you go:\n```json\n{"b": 2}\n```\nDone!') == {"b": 2}
    assert extract_json_from_text('Answer: {"c": [1, 2]} thanks') == {"c": [1, 2]}
    with pytest.raises(ResultImportError):
        extract_json_from_text("no json anywhere")


def test_context_pack_renders_params_and_guards_confidential(workspace):
    story_dir = _seed_story(workspace.data)
    (workspace.data / "prompts" / "templated.md").write_text(
        "Write for {{ platform }} in {{ language }}; keep {{ unknown }} literal.",
        encoding="utf-8",
    )
    story_doc = read_json(story_dir / "story.json")
    story_doc["confidential"] = True
    atomic_write_json(story_dir / "story.json", story_doc)

    job = create_job(
        workspace.config,
        job_type="script.draft",
        story="momo-ad",
        prompt="prompts/templated.md",
        params={"platform": "tiktok", "language": "ne"},
    )
    with pytest.raises(ConfidentialContentError):
        render_context_pack(workspace.config, job["id"])

    pack = render_context_pack(
        workspace.config, job["id"], confirm_confidential=True
    )
    assert "Write for tiktok in ne; keep {{ unknown }} literal." in pack
    assert "Momo shop opened in 2024." in pack


def test_invalid_script_result_with_existing_script_diffs_as_json(workspace):
    story_dir = _seed_story(workspace.data)
    _seed_script_v1(story_dir)
    job = create_job(workspace.config, job_type="script.draft", story="momo-ad")
    import_result_text(
        workspace.config,
        job["id"],
        '{"platform": "tiktok"}',
        model="chat:test",
    )
    diff = compute_result_diff(workspace.config, job["id"])
    assert diff["a"] == "none"
    assert diff["b"] == "proposed"
    assert any('"platform": "tiktok"' in line["text"] for line in diff["lines"])


def test_import_result_valid_and_rejected_schema(workspace):
    _seed_story(workspace.data)
    job_bad = create_job(workspace.config, job_type="script.draft", story="momo-ad")
    _j, bad_result, valid = import_result_text(
        workspace.config,
        job_bad["id"],
        '```json\n{"platform": "tiktok"}\n```',
        model="gemini-chat",
    )
    assert valid is False
    assert bad_result["runner"] == "chat:gemini-chat"
    assert bad_result["review"]["status"] == "rejected:schema"
    assert bad_result["review"]["errors"]

    job_ok = create_job(workspace.config, job_type="script.draft", story="momo-ad")
    payload = json.dumps(_sample_script("च्याटबाट आएको स्क्रिप्ट।"), ensure_ascii=False)
    done_job, ok_result, valid_ok = import_result_text(
        workspace.config,
        job_ok["id"],
        f"Here is the script:\n```json\n{payload}\n```",
        model="free-frontier",
    )
    assert valid_ok is True
    assert done_job["status"] == "done"
    assert ok_result["runner"] == "chat:free-frontier"
    assert ok_result["claims"]
    assert all(item["status"] == "unverified" for item in ok_result["claims"])

    job_invalid_claims = create_job(
        workspace.config, job_type="script.draft", story="momo-ad"
    )
    _j, invalid_claims_result, valid_claims = import_result_text(
        workspace.config,
        job_invalid_claims["id"],
        '{"platform": "tiktok", "uncertain": ["Price is unknown."]}',
        model="gemini-chat",
    )
    assert valid_claims is False
    assert invalid_claims_result["claims"] == [
        {
            "id": invalid_claims_result["claims"][0]["id"],
            "text": "Price is unknown.",
            "status": "unverified",
        }
    ]


def test_accept_with_diff_writes_next_version_and_reject_reopens(workspace):
    story_dir = _seed_story(workspace.data)
    _seed_script_v1(story_dir)
    job = create_job(workspace.config, job_type="script.draft", story="momo-ad")
    claim_job(workspace.config, job["id"], "agent:test", push=False)
    submit_job(
        workspace.config,
        job["id"],
        runner="agent:test",
        model="free-model",
        output=_sample_script("नयाँ प्रस्तावित स्क्रिप्ट।"),
        push=False,
    )

    diff = compute_result_diff(workspace.config, job["id"])
    assert diff["a"] == "v1"
    assert diff["b"] == "proposed"
    assert any(line["kind"] == "add" for line in diff["lines"])
    assert any(line["kind"] == "remove" for line in diff["lines"])

    # Edit then accept writes script.v2.json with based_on=job_id and leaves v1 untouched.
    edited = _sample_script("सम्पादित अन्तिम स्क्रिप्ट।")
    accepted_result, accepted_path = accept_result(
        workspace.config, job["id"], edited_output=edited
    )
    assert accepted_result["review"]["status"] == "accepted"
    assert accepted_path == "stories/momo-ad/scripts/script.v2.json"
    v1 = read_json(story_dir / "scripts" / "script.v1.json")
    v2 = read_json(story_dir / "scripts" / "script.v2.json")
    assert v1["text"] == "पुरानो स्क्रिप्ट।"
    assert v2["text"] == "सम्पादित अन्तिम स्क्रिप्ट।"
    assert v2["based_on"] == job["id"]

    # Double accept is blocked, and an accepted result cannot be rejected.
    with pytest.raises(ResultConflictError):
        accept_result(workspace.config, job["id"])
    with pytest.raises(ResultConflictError):
        reject_result(workspace.config, job["id"], reason="too late")

    # Reject requires reason and can reopen the job.
    job2 = create_job(workspace.config, job_type="script.draft", story="momo-ad")
    claim_job(workspace.config, job2["id"], "agent:test", push=False)
    submit_job(
        workspace.config,
        job2["id"],
        runner="agent:test",
        model="free-model",
        output=_sample_script("अस्वीकृत स्क्रिप्ट।"),
        push=False,
    )
    with pytest.raises(JobValidationError):
        reject_result(workspace.config, job2["id"], reason="   ")

    rejected, reopened = reject_result(
        workspace.config, job2["id"], reason="tone off", reopen=True
    )
    assert rejected["review"]["status"] == "rejected"
    assert rejected["review"]["reason"] == "tone off"
    assert reopened is not None and reopened["status"] == "open"
    stored_result, _ = load_result(workspace.config, job2["id"])
    assert stored_result["review"]["status"] == "rejected"


def test_claims_tag_new_script_sentences_and_preserve_verification(workspace):
    story_dir = _seed_story(workspace.data)
    (story_dir / "facts.md").write_text(
        "- Momo shop opened in 2024.\n", encoding="utf-8"
    )
    job = create_job(workspace.config, job_type="script.draft", story="momo-ad")
    script = _sample_script(
        "Momo shop opened in 2024. नयाँ दाबी: ममोको मूल्य २०० रुपैयाँ हो।"
    )
    script["uncertain"] = ["Exact opening date is unconfirmed."]
    claim_job(workspace.config, job["id"], "agent:test", push=False)
    _done, result = submit_job(
        workspace.config,
        job["id"],
        runner="agent:test",
        model="free-model",
        output=script,
        push=False,
    )

    by_text = {item["text"]: item for item in result["claims"]}
    assert "Momo shop opened in 2024." not in by_text
    assert "नयाँ दाबी: ममोको मूल्य २०० रुपैयाँ हो।" in by_text
    assert "Exact opening date is unconfirmed." in by_text
    assert all(item["status"] == "unverified" for item in result["claims"])

    new_claim = by_text["नयाँ दाबी: ममोको मूल्य २०० रुपैयाँ हो।"]
    verified = update_claim_verified(
        workspace.config, job["id"], new_claim["id"], verified=True
    )
    checked = next(item for item in verified["claims"] if item["id"] == new_claim["id"])
    assert checked["status"] == "verified"
    assert checked["verified_at"]

    # Acceptance recomputes claims for edited text but keeps checks on unchanged text.
    edited = dict(script)
    edited["hook"] = "नयाँ हुक"
    accepted, accepted_path = accept_result(
        workspace.config, job["id"], edited_output=edited
    )
    assert accepted_path == "stories/momo-ad/scripts/script.v1.json"
    accepted_checked = next(
        item for item in accepted["claims"] if item["text"] == new_claim["text"]
    )
    assert accepted_checked["status"] == "verified"
    assert accepted_checked["verified_at"] == checked["verified_at"]

    # Unchecking clears the timestamp and survives reload.
    unchecked = update_claim_verified(
        workspace.config, job["id"], new_claim["id"], verified=False
    )
    unchecked_claim = next(
        item for item in unchecked["claims"] if item["id"] == new_claim["id"]
    )
    assert unchecked_claim["status"] == "unverified"
    assert "verified_at" not in unchecked_claim
    reloaded, _ = load_result(workspace.config, job["id"])
    assert next(
        item for item in reloaded["claims"] if item["id"] == new_claim["id"]
    )["status"] == "unverified"
