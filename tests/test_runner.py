from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER_DIR = ROOT / "runner"
if str(RUNNER_DIR) not in sys.path:
    sys.path.insert(0, str(RUNNER_DIR))

from nepatrix_runner import Runner, RunnerError, RunnerValidationError  # noqa: E402
from studio.core.files import atomic_write_json, read_json  # noqa: E402
from tests.conftest import run_git  # noqa: E402


def _seed_job(
    data_dir: Path,
    job_id: str,
    *,
    job_type: str = "script.draft",
    inputs: list[dict] | None = None,
    commit: bool = True,
) -> Path:
    path = data_dir / "jobs" / "open" / f"{job_id}.json"
    atomic_write_json(
        path,
        {
            "id": job_id,
            "schema": "job.v1",
            "type": job_type,
            "story": None,
            "inputs": inputs or [],
            "prompt": None,
            "params": {},
            "output_schema": "schemas/script.v1.json",
            "constraints": {"no_new_facts": True, "max_cost_npr": 0, "needs_gpu": False},
            "created_at": "2026-12-25T00:00:00Z",
            "status": "open",
            "claim": None,
        },
    )
    if commit:
        run_git(data_dir, "add", "-A")
        run_git(data_dir, "commit", "-m", f"seed {job_id}")
        run_git(data_dir, "push", "origin", "main")
    return path


def _sample_script(text: str = "यो रनरबाट आएको स्क्रिप्ट हो।") -> dict:
    return {
        "platform": "tiktok",
        "language": "ne",
        "hook": "हुक",
        "beats": [{"name": "Hook", "text": "सुरु"}],
        "text": text,
        "word_count": len(text.split()),
        "est_duration": round(len(text.split()) / 2.5, 1),
        "based_on": None,
    }


def _clone(remote: Path, dest: Path) -> Path:
    subprocess.run(["git", "clone", str(remote), str(dest)], check=True, capture_output=True, text=True)
    run_git(dest, "config", "user.name", "Runner Test")
    run_git(dest, "config", "user.email", "runner@example.com")
    return dest


def test_dry_run_never_pushes_or_uploads(workspace, fake_hf):
    _seed_job(workspace.data, "job-dry-1")
    before = run_git(workspace.remote, "rev-parse", "main").stdout.strip()

    art_file = workspace.tmp / "frame.png"
    art_bytes = b"fake-png"
    art_file.write_bytes(art_bytes)
    art_sha = hashlib.sha256(art_bytes).hexdigest()

    r = Runner(
        runner_id="test:dry",
        data_dir=workspace.data,
        hf_repo="test/nepatrix-media",
        run_mode="dry_run",
        hf_client=fake_hf,
    )
    claimed = r.claim(types=["script.draft"], limit=1)
    assert len(claimed) == 1
    r.submit(
        claimed[0],
        output=_sample_script(),
        artifacts=[{"sha256": art_sha, "path": "generated/frame.png", "ai_generated": True, "local_path": art_file}],
        model="free-test",
    )

    after = run_git(workspace.remote, "rev-parse", "main").stdout.strip()
    assert before == after
    assert fake_hf.upload_calls == []
    assert (workspace.data / "results" / "job-dry-1.json").is_file()
    assert (workspace.data / "results" / "job-dry-1.log.jsonl").is_file()


def test_claim_race_loser_moves_to_next_job(workspace):
    _seed_job(workspace.data, "job-a")
    _seed_job(workspace.data, "job-b")

    clone2 = _clone(workspace.remote, workspace.tmp / "runner2")
    r1 = Runner(runner_id="runner:1", data_dir=workspace.data, run_mode="resume")
    r2 = Runner(runner_id="runner:2", data_dir=clone2, run_mode="resume")

    # Runner 1 claims job-a and pushes first.
    got1 = r1.claim(limit=1)
    assert [j["id"] for j in got1] == ["job-a"]

    # Runner 2 claims limit=1 (pulls job-a already claimed) -> gets job-b.
    got2 = r2.claim(limit=1)
    assert [j["id"] for j in got2] == ["job-b"]


def test_fetch_text_and_blob_sha_verification(workspace, fake_hf):
    fact_path = workspace.data / "stories" / "demo" / "facts.md"
    fact_path.parent.mkdir(parents=True, exist_ok=True)
    fact_path.write_text("- Verified fact.\n", encoding="utf-8")

    payload = b"RIFFwavbytes"
    sha = hashlib.sha256(payload).hexdigest()
    fake_hf.blobs[sha] = payload

    _seed_job(
        workspace.data,
        "job-io-1",
        inputs=[
            {"kind": "text", "name": "facts", "ref": "stories/demo/facts.md"},
            {"kind": "blob", "name": "narration", "ref": f"sha256:{sha}"},
        ],
    )

    r = Runner(
        runner_id="test:io",
        data_dir=workspace.data,
        hf_repo="test/nepatrix-media",
        run_mode="dry_run",
        hf_client=fake_hf,
    )
    job = r.claim(limit=1)[0]
    assert "Verified fact." in r.fetch_text(job, "facts")

    downloaded = r.fetch_input(job, "narration")
    assert downloaded.read_bytes() == payload

    # Hash mismatch must raise.
    fake_hf.blobs[sha] = b"corrupted!"
    with pytest.raises(RunnerError, match="SHA-256 mismatch"):
        r.fetch_input(job, "narration")

    # Path traversal must raise.
    bad_job = dict(job, inputs=[{"kind": "text", "name": "evil", "ref": "../secret.txt"}])
    with pytest.raises(RunnerError, match=".."):
        r.fetch_text(bad_job, "evil")


def test_resume_vs_overwrite_and_run_once(workspace, fake_hf):
    _seed_job(workspace.data, "job-mode-1")
    r_resume = Runner(
        runner_id="test:resume",
        data_dir=workspace.data,
        run_mode="resume",
        hf_client=fake_hf,
    )
    # Invalid output raises RunnerValidationError and does not create results/.
    job = r_resume.claim(limit=1)[0]
    with pytest.raises(RunnerValidationError):
        r_resume.submit(job, output={"invalid": True}, model="m1")
    assert not (workspace.data / "results" / "job-mode-1.json").exists()

    # Heartbeat updates claim.at.
    hb = r_resume.heartbeat(job)
    assert hb["claim"]["runner"] == "test:resume"

    # First valid submit succeeds.
    r_resume.submit(job, output=_sample_script("पहिलो"), model="m1")

    # In resume mode, overwriting existing result is blocked.
    with pytest.raises(RunnerError, match="resume"):
        r_resume.submit(job, output=_sample_script("दोस्रो"), model="m2")

    # In overwrite mode, replacing existing result succeeds.
    r_over = Runner(
        runner_id="test:over",
        data_dir=workspace.data,
        run_mode="overwrite",
        hf_client=fake_hf,
    )
    r_over.submit(job, output=_sample_script("ओभरराइट"), model="m2")
    assert read_json(workspace.data / "results" / "job-mode-1.json")["model"] == "m2"

    # run_once routes handler exceptions to fail().
    _seed_job(workspace.data, "job-fail-1")

    def boom(_runner, _job):
        raise RuntimeError("gpu oom")

    results = r_resume.run_once(boom, types=["script.draft"], limit=1, model="m3")
    assert results == []
    failed_path = workspace.data / "jobs" / "failed" / "job-fail-1.json"
    assert failed_path.is_file()
    assert read_json(failed_path)["error"] == "gpu oom"


def test_invalid_run_mode_and_repr_hides_tokens(workspace):
    with pytest.raises(RunnerError, match="RUN_MODE"):
        Runner(runner_id="x", data_dir=workspace.data, run_mode="bogus")

    r = Runner(
        runner_id="x",
        data_dir=workspace.data,
        github_token="ghp_supersecret",
        hf_token="hf_supersecret",
        run_mode="dry_run",
    )
    text = repr(r)
    assert "ghp_supersecret" not in text
    assert "hf_supersecret" not in text


def test_kaggle_example_notebook_is_valid_json():
    nb_path = ROOT / "runner" / "examples" / "kaggle_runner_example.ipynb"
    assert nb_path.is_file()
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    assert nb["nbformat"] == 4
    assert len(nb["cells"]) >= 3
    joined = "\n".join("".join(cell["source"]) for cell in nb["cells"])
    assert "RUN_MODE" in joined
    assert "UserSecretsClient" in joined
    assert "faster-whisper" in joined
    assert "load_whisper_model" in joined
    assert "transcribe_audio" in joined
    assert "placeholder" not in joined.lower()
