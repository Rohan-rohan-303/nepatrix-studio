from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from studio.core.files import sha256_file
from studio.sync import engine
from studio.sync.manifest import list_entries, load_entry
from tests.conftest import run_git


def incoming(workspace, name: str, content: bytes) -> Path:
    path = workspace.tmp / "incoming" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def add_sample(workspace, name: str = "clip.mp4", content: bytes = b"fake clip data", **kwargs):
    return engine.add_file(workspace.config, incoming(workspace, name, content), **kwargs)


def load(workspace, result_or_sha) -> dict:
    sha = result_or_sha if isinstance(result_or_sha, str) else result_or_sha.entry["sha256"]
    return load_entry(workspace.data, sha)


def test_add_file_copies_into_media_and_saves_manifest(workspace):
    result = add_sample(workspace, dest="stories/2026-12-momo/raw/clip.mp4")
    entry = result.entry
    assert result.created is True
    assert entry["path"] == "stories/2026-12-momo/raw/clip.mp4"
    assert entry["state"] == "local"
    assert entry["remote"] is None
    assert entry["size"] == len(b"fake clip data")
    assert entry["sha256"] == hashlib.sha256(b"fake clip data").hexdigest()
    local = workspace.media / "stories" / "2026-12-momo" / "raw" / "clip.mp4"
    assert local.read_bytes() == b"fake clip data"
    assert (workspace.data / "manifest" / entry["sha256"][:2] / f"{entry['sha256']}.json").is_file()

    # Adding the same content again is idempotent.
    again = engine.add_file(workspace.config, incoming(workspace, "copy.mp4", b"fake clip data"))
    assert again.created is False
    assert again.entry["sha256"] == entry["sha256"]
    assert list_entries(workspace.data) == [entry]


def test_add_file_applies_custom_rights(workspace):
    result = add_sample(
        workspace,
        rights={"permission": "library", "licence": "CC-BY", "ai_generated": True, "source_url": "https://x.test/a"},
    )
    assert result.entry["rights"] == {
        "permission": "library",
        "licence": "CC-BY",
        "ai_generated": True,
        "source_url": "https://x.test/a",
    }


def test_add_file_inside_media_keeps_relative_path(workspace):
    media = workspace.media / "stories" / "s1" / "raw" / "clip.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"inside media")
    result = engine.add_file(workspace.config, media)
    assert result.entry["path"] == "stories/s1/raw/clip.mp4"
    assert media.read_bytes() == b"inside media"


def test_add_file_destination_conflict_with_different_content(workspace):
    add_sample(workspace, dest="same.bin", content=b"first")
    with pytest.raises(engine.SyncError):
        add_sample(workspace, name="second.bin", dest="same.bin", content=b"second")
    assert (workspace.media / "same.bin").read_bytes() == b"first"


def test_add_file_same_destination_same_content_is_ok(workspace):
    first = add_sample(workspace, dest="same.bin", content=b"same")
    second = add_sample(workspace, name="second.bin", dest="same.bin", content=b"same")
    assert first.created is True
    assert second.created is False
    assert second.entry["sha256"] == first.entry["sha256"]


def test_push_uploads_verifies_marks_warm_and_commits(workspace, fake_hf):
    added = add_sample(workspace)
    sha = added.entry["sha256"]
    result = engine.push_entries(workspace.config, [added.entry], fake_hf)
    assert result.uploaded == [sha]
    assert result.failed == {}
    assert result.commit_made is True
    assert len(fake_hf.upload_calls) == 1
    entry = load(workspace, sha)
    assert entry["state"] == "warm"
    assert entry["remote"] == f"hf://test/nepatrix-media/blobs/sha256/{sha[:2]}/{sha}"
    # Local copy stays after push.
    assert (workspace.media / entry["path"]).is_file()
    assert workspace.git.unpushed_count() == 1


def test_push_batches_multiple_blobs_into_one_commit(workspace, fake_hf):
    a = add_sample(workspace, "a.mp4", b"a").entry
    b = add_sample(workspace, "b.mp4", b"b").entry
    result = engine.push_entries(workspace.config, [a, b], fake_hf)
    assert len(result.uploaded) == 2
    assert len(fake_hf.upload_calls) == 1
    assert set(fake_hf.upload_calls[0]) == {a["sha256"], b["sha256"]}
    assert workspace.git.unpushed_count() == 1


def test_push_already_warm_is_noop(workspace, fake_hf):
    added = add_sample(workspace)
    engine.push_entries(workspace.config, [added.entry], fake_hf)
    again = engine.push_entries(workspace.config, [load(workspace, added.entry["sha256"])], fake_hf)
    assert again.uploaded == []
    assert again.skipped_warm == [added.entry["sha256"]]
    assert len(fake_hf.upload_calls) == 1


def test_simulated_upload_failure_does_not_delete_or_mark_warm(workspace, fake_hf):
    added = add_sample(workspace)
    fake_hf.fail_upload = True
    with pytest.raises(engine.SyncError):
        engine.push_entries(workspace.config, [added.entry], fake_hf)
    entry = load(workspace, added.entry["sha256"])
    assert entry["state"] == "local"
    assert entry["remote"] is None
    assert (workspace.media / entry["path"]).read_bytes() == b"fake clip data"
    assert workspace.git.unpushed_count() == 0


def test_verification_failure_leaves_local_and_no_delete(workspace, fake_hf):
    added = add_sample(workspace)
    fake_hf.fail_verify = True
    result = engine.push_entries(workspace.config, [added.entry], fake_hf)
    assert result.uploaded == []
    assert added.entry["sha256"] in result.failed
    entry = load(workspace, added.entry["sha256"])
    assert entry["state"] == "local"
    assert (workspace.media / entry["path"]).is_file()


def test_push_refuses_changed_local_file(workspace, fake_hf):
    added = add_sample(workspace)
    (workspace.media / added.entry["path"]).write_bytes(b"changed after add")
    result = engine.push_entries(workspace.config, [added.entry], fake_hf)
    assert result.uploaded == []
    assert "changed" in result.failed[added.entry["sha256"]]
    assert fake_hf.upload_calls == []


def test_offload_pushes_verifies_deletes_and_marks_cold(workspace, fake_hf):
    added = add_sample(workspace)
    sha = added.entry["sha256"]
    result = engine.offload_entries(workspace.config, [added.entry], fake_hf)
    assert result.offloaded == [sha]
    assert result.failed == {}
    entry = load(workspace, sha)
    assert entry["state"] == "cold"
    assert entry["remote"] is not None
    assert not (workspace.media / entry["path"]).exists()
    assert sha in fake_hf.blobs
    assert workspace.git.unpushed_count() >= 1


def test_offload_already_cold_is_noop(workspace, fake_hf):
    added = add_sample(workspace)
    engine.offload_entries(workspace.config, [added.entry], fake_hf)
    calls = len(fake_hf.upload_calls)
    cold = load(workspace, added.entry["sha256"])
    result = engine.offload_entries(workspace.config, [cold], fake_hf)
    assert result.offloaded == []
    assert result.already_cold == [added.entry["sha256"]]
    assert len(fake_hf.upload_calls) == calls


def test_offload_refuses_pinned_and_locked(workspace, fake_hf):
    pinned = add_sample(workspace, "pinned.mp4", b"pinned").entry
    engine.pin_entries(workspace.config, [pinned], True)
    with pytest.raises(engine.SyncError):
        engine.offload_entries(workspace.config, [load(workspace, pinned["sha256"])], fake_hf)
    assert (workspace.media / pinned["path"]).is_file()
    assert fake_hf.upload_calls == []

    locked = add_sample(workspace, "locked.mp4", b"locked").entry
    engine.lock_entries(workspace.config, [locked], True, owner="alice")
    with pytest.raises(engine.SyncError):
        engine.offload_entries(workspace.config, [load(workspace, locked["sha256"])], fake_hf)
    assert (workspace.media / locked["path"]).is_file()


def test_offload_upload_failure_does_not_delete(workspace, fake_hf):
    added = add_sample(workspace)
    fake_hf.fail_upload = True
    with pytest.raises(engine.SyncError):
        engine.offload_entries(workspace.config, [added.entry], fake_hf)
    entry = load(workspace, added.entry["sha256"])
    assert entry["state"] == "local"
    assert (workspace.media / entry["path"]).is_file()


def test_offload_verification_failure_does_not_delete(workspace, fake_hf):
    added = add_sample(workspace)
    fake_hf.fail_verify = True
    with pytest.raises(engine.SyncError):
        engine.offload_entries(workspace.config, [added.entry], fake_hf)
    entry = load(workspace, added.entry["sha256"])
    assert entry["state"] == "local"
    assert (workspace.media / entry["path"]).is_file()


def test_offload_local_changed_after_warm_is_not_deleted(workspace, fake_hf):
    added = add_sample(workspace)
    engine.push_entries(workspace.config, [added.entry], fake_hf)
    warm = load(workspace, added.entry["sha256"])
    (workspace.media / warm["path"]).write_bytes(b"local edit after push")
    result = engine.offload_entries(workspace.config, [warm], fake_hf)
    assert result.offloaded == []
    assert "changed" in result.failed[added.entry["sha256"]]
    assert (workspace.media / warm["path"]).read_bytes() == b"local edit after push"
    assert load(workspace, added.entry["sha256"])["state"] == "warm"


def push_and_offload(workspace, fake_hf, name="clip.mp4", content=b"fake clip data"):
    added = add_sample(workspace, name, content)
    engine.push_entries(workspace.config, [added.entry], fake_hf)
    engine.offload_entries(workspace.config, [load(workspace, added.entry["sha256"])], fake_hf)
    return load(workspace, added.entry["sha256"])


def test_pull_restores_cold_blob_and_marks_warm(workspace, fake_hf):
    cold = push_and_offload(workspace, fake_hf)
    assert cold["state"] == "cold"
    result = engine.pull_entries(workspace.config, [cold], fake_hf)
    assert result.restored == [cold["sha256"]]
    assert result.failed == {}
    entry = load(workspace, cold["sha256"])
    assert entry["state"] == "warm"
    assert (workspace.media / entry["path"]).read_bytes() == b"fake clip data"


def test_pull_hash_mismatch_retries_once_then_marks_corrupt(workspace, fake_hf):
    cold = push_and_offload(workspace, fake_hf)
    sha = cold["sha256"]
    fake_hf.blobs[sha] = b"corrupted remote bytes"
    fake_hf.download_calls = 0
    fake_hf.force_download_calls = 0
    result = engine.pull_entries(workspace.config, [cold], fake_hf)
    assert result.corrupt == [sha]
    assert sha in result.failed
    assert fake_hf.download_calls == 2
    assert fake_hf.force_download_calls == 1
    entry = load(workspace, sha)
    assert entry["state"] == "corrupt"
    assert not (workspace.media / entry["path"]).exists()


def test_pull_hash_mismatch_can_recover_on_retry(workspace, fake_hf):
    cold = push_and_offload(workspace, fake_hf)
    sha = cold["sha256"]
    good = fake_hf.blobs[sha]
    fake_hf.download_responses[sha] = [b"bad bytes", good]
    result = engine.pull_entries(workspace.config, [cold], fake_hf)
    assert result.restored == [sha]
    assert result.corrupt == []
    assert fake_hf.download_calls == 2
    assert fake_hf.force_download_calls == 1
    entry = load(workspace, sha)
    assert entry["state"] == "warm"
    assert (workspace.media / entry["path"]).read_bytes() == good


def test_pull_local_only_fails_without_download(workspace, fake_hf):
    added = add_sample(workspace)
    result = engine.pull_entries(workspace.config, [added.entry], fake_hf)
    assert added.entry["sha256"] in result.failed
    assert fake_hf.download_calls == 0


def test_pull_refuses_to_overwrite_changed_local_file(workspace, fake_hf):
    cold = push_and_offload(workspace, fake_hf)
    local = workspace.media / cold["path"]
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_bytes(b"local changed")
    result = engine.pull_entries(workspace.config, [cold], fake_hf)
    assert cold["sha256"] in result.failed
    assert local.read_bytes() == b"local changed"
    assert load(workspace, cold["sha256"])["state"] == "cold"


def test_pull_download_failure_leaves_cold(workspace, fake_hf):
    cold = push_and_offload(workspace, fake_hf)
    fake_hf.fail_download = True
    result = engine.pull_entries(workspace.config, [cold], fake_hf)
    assert cold["sha256"] in result.failed
    entry = load(workspace, cold["sha256"])
    assert entry["state"] == "cold"
    assert not (workspace.media / entry["path"]).exists()


def test_pull_already_warm_is_noop(workspace, fake_hf):
    added = add_sample(workspace)
    engine.push_entries(workspace.config, [added.entry], fake_hf)
    warm = load(workspace, added.entry["sha256"])
    result = engine.pull_entries(workspace.config, [warm], fake_hf)
    assert result.already_warm == [warm["sha256"]]
    assert result.restored == []
    assert fake_hf.download_calls == 0


def test_pin_unpin_lock_unlock_and_commits(workspace, fake_hf):
    entry = add_sample(workspace).entry
    pinned = engine.pin_entries(workspace.config, [entry], True)
    assert pinned.changed == [entry["sha256"]]
    assert load(workspace, entry["sha256"])["pinned"] is True
    assert engine.pin_entries(workspace.config, [load(workspace, entry["sha256"])], True).changed == []
    engine.pin_entries(workspace.config, [load(workspace, entry["sha256"])], False)
    assert load(workspace, entry["sha256"])["pinned"] is False

    locked = engine.lock_entries(workspace.config, [entry], True, owner="alice")
    assert locked.changed == [entry["sha256"]]
    assert load(workspace, entry["sha256"])["locked_by"] == "alice"
    with pytest.raises(engine.SyncError):
        engine.lock_entries(workspace.config, [load(workspace, entry["sha256"])], True, owner="bob")
    assert engine.lock_entries(workspace.config, [load(workspace, entry["sha256"])], True, owner="alice").changed == []
    engine.lock_entries(workspace.config, [load(workspace, entry["sha256"])], False)
    assert load(workspace, entry["sha256"])["locked_by"] is None


def test_status_reports_states_changes_disk_and_unpushed(workspace, fake_hf):
    added = add_sample(workspace)
    sha = added.entry["sha256"]
    report = engine.status_report(workspace.config)
    row = report["entries"][0]
    assert row["state"] == "local"
    assert row["local_exists"] is True
    assert row["local_hash_matches"] is True
    assert row["changed"] is False
    assert report["summary"]["local_only"] == 1
    assert report["summary"]["changed"] == 0
    assert report["summary"]["disk_usage_bytes"] == len(b"fake clip data")
    assert report["summary"]["unpushed_commits"] == 0

    (workspace.media / row["path"]).write_bytes(b"modified")
    report = engine.status_report(workspace.config)
    assert report["entries"][0]["changed"] is True
    assert report["summary"]["changed"] == 1
    (workspace.media / row["path"]).write_bytes(b"fake clip data")

    engine.push_entries(workspace.config, [load(workspace, sha)], fake_hf)
    report = engine.status_report(workspace.config)
    assert report["summary"]["warm"] == 1
    assert report["summary"]["unpushed_commits"] == 1

    (workspace.media / added.entry["path"]).unlink()
    report = engine.status_report(workspace.config)
    assert report["entries"][0]["local_exists"] is False
    assert report["entries"][0]["missing_local"] is True
    assert report["summary"]["missing_local"] == 1


def test_status_after_offload_reports_cold(workspace, fake_hf):
    cold = push_and_offload(workspace, fake_hf)
    report = engine.status_report(workspace.config)
    assert report["entries"][0]["state"] == "cold"
    assert report["summary"]["cold"] == 1
    assert report["entries"][0]["local_exists"] is False


def test_reindex_counts_entries(workspace):
    add_sample(workspace)
    info = engine.reindex(workspace.config)
    assert info["entries"] == 1
    assert info["by_state"] == {"local": 1}
    assert info["stories"] == 0
    assert info["jobs"] == 0
    assert info["results"] == 0
    assert info["sqlite"] is True
    assert Path(info["index_path"]).is_file()


def test_sync_pulls_and_pushes_data_repo(workspace, fake_hf):
    added = add_sample(workspace)
    engine.push_entries(workspace.config, [added.entry], fake_hf)
    result = engine.sync_data(workspace.config)
    assert result.pushed is True
    assert result.entries == 1
    assert result.results == 0
    assert workspace.git.unpushed_count() == 0
    tree = run_git(workspace.remote, "ls-tree", "-r", "--name-only", "main").stdout
    assert f"manifest/{added.entry['sha256'][:2]}/{added.entry['sha256']}.json" in tree


def test_sync_reports_new_results_from_remote(workspace, fake_hf):
    other = workspace.tmp / "other-clone"
    run_git(workspace.tmp, "clone", str(workspace.remote), str(other))
    run_git(other, "config", "user.name", "Other")
    run_git(other, "config", "user.email", "other@example.com")
    (other / "results").mkdir(exist_ok=True)
    result_doc = {
        "job_id": "job1",
        "schema": "result.v1",
        "runner": "test-runner",
        "model": "test-model",
        "produced_at": "2026-12-26T09:00:00Z",
        "output": {"text": "hello"},
        "artifacts": [],
        "cost": {"npr": 0},
    }
    (other / "results" / "job1.json").write_text(
        json.dumps(result_doc), encoding="utf-8"
    )
    run_git(other, "add", "-A")
    run_git(other, "commit", "-m", "add result")
    run_git(other, "push")

    result = engine.sync_data(workspace.config)
    assert result.results == 1
    assert (workspace.data / "results" / "job1.json").is_file()
    sqlite_path = workspace.root / ".studio" / "index.sqlite"
    assert sqlite_path.is_file()


def test_sync_requires_git_repo(workspace):
    workspace.config.root = workspace.tmp / "not-a-repo"
    with pytest.raises(engine.SyncError):
        engine.sync_data(workspace.config)
