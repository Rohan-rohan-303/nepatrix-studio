from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from studio.api.app import create_app
from studio.sync import engine
from studio.sync.manifest import load_entry


def make_client(workspace, fake_hf) -> TestClient:
    app = create_app(workspace.config, hf_factory=lambda cfg: fake_hf)
    return TestClient(app)


def seed_media(workspace, name="clip.bin", data=b"nepatrix media", dest="stories/s1/raw/clip.bin"):
    source = workspace.tmp / name
    source.write_bytes(data)
    result = engine.add_file(workspace.config, source, dest=dest)
    return result.entry, source


def test_storage_status_and_push_pull(workspace, fake_hf):
    entry, _ = seed_media(workspace)
    sha = entry["sha256"]
    media_path = workspace.media / entry["path"]

    with make_client(workspace, fake_hf) as client:
        status = client.get("/api/storage/status")
        assert status.status_code == 200
        body = status.json()
        assert body["summary"]["entries"] == 1
        assert body["summary"]["local_only"] == 1
        assert body["entries"][0]["sha256"] == sha
        assert body["entries"][0]["local_exists"] is True

        pushed = client.post("/api/storage/push", json={"story": "s1"})
        assert pushed.status_code == 200
        result = pushed.json()
        assert result["operation"] == "push"
        assert result["paths"] == ["stories/s1/raw/clip.bin"]
        assert result["uploaded"] == [sha]
        assert result["failed"] == {}
        assert sha in fake_hf.blobs
        assert media_path.is_file()

        manifest_entry = load_entry(workspace.data, sha)
        assert manifest_entry["state"] == "warm"
        assert manifest_entry["remote"] == fake_hf.remote_uri(sha)

        status = client.get("/api/storage/status").json()
        assert status["summary"]["warm"] == 1
        assert status["entries"][0]["state"] == "warm"

        offloaded = client.post(
            "/api/storage/offload", json={"paths": ["stories/s1/raw/clip.bin"]}
        )
        assert offloaded.status_code == 200
        assert offloaded.json()["offloaded"] == [sha]
        assert not media_path.exists()
        assert load_entry(workspace.data, sha)["state"] == "cold"

        status = client.get("/api/storage/status").json()
        assert status["summary"]["cold"] == 1
        assert status["entries"][0]["local_exists"] is False

        pulled = client.post("/api/storage/pull", json={"story": "s1"})
        assert pulled.status_code == 200
        assert pulled.json()["restored"] == [sha]
        assert media_path.read_bytes() == b"nepatrix media"
        assert load_entry(workspace.data, sha)["state"] == "warm"

    # Push, offload and pull each wrote and committed manifest changes locally.
    assert workspace.git.unpushed_count() == 3


def test_push_failures_leave_local_file_and_manifest_untouched(workspace, fake_hf):
    entry, _ = seed_media(workspace)
    sha = entry["sha256"]
    media_path = workspace.media / entry["path"]

    with make_client(workspace, fake_hf) as client:
        fake_hf.fail_upload = True
        response = client.post("/api/storage/push", json={"story": "s1"})
        assert response.status_code == 502
        assert "HF upload failed" in response.json()["detail"]
        assert media_path.is_file()
        assert load_entry(workspace.data, sha)["state"] == "local"

        fake_hf.fail_upload = False
        fake_hf.fail_verify = True
        response = client.post("/api/storage/push", json={"story": "s1"})
        assert response.status_code == 409
        detail = response.json()["detail"]
        assert detail["operation"] == "push"
        assert sha in detail["result"]["failed"]
        assert media_path.is_file()
        assert load_entry(workspace.data, sha)["state"] == "local"


def test_offload_refuses_pinned_and_locked(workspace, fake_hf):
    entry, _ = seed_media(workspace)
    sha = entry["sha256"]
    media_path = workspace.media / entry["path"]

    with make_client(workspace, fake_hf) as client:
        client.post("/api/storage/push", json={"story": "s1"}).raise_for_status()

        pinned = client.post("/api/storage/pin", json={"story": "s1"})
        assert pinned.status_code == 200
        assert pinned.json()["operation"] == "pin"
        assert pinned.json()["changed"] == [sha]
        assert load_entry(workspace.data, sha)["pinned"] is True

        blocked = client.post("/api/storage/offload", json={"story": "s1"})
        assert blocked.status_code == 409
        assert "pinned" in blocked.json()["detail"]
        assert media_path.is_file()

        unpinned = client.post("/api/storage/unpin", json={"story": "s1"})
        assert unpinned.status_code == 200
        assert unpinned.json()["changed"] == [sha]
        assert load_entry(workspace.data, sha)["pinned"] is False

        # Unpin again is a no-op.
        assert client.post("/api/storage/unpin", json={"story": "s1"}).json()["changed"] == []

        locked = client.post(
            "/api/storage/lock", json={"story": "s1", "owner": "alice"}
        )
        assert locked.status_code == 200
        assert locked.json()["changed"] == [sha]
        assert load_entry(workspace.data, sha)["locked_by"] == "alice"

        blocked = client.post("/api/storage/offload", json={"story": "s1"})
        assert blocked.status_code == 409
        assert "alice" in blocked.json()["detail"]
        assert media_path.is_file()

        unlocked = client.post("/api/storage/unlock", json={"story": "s1"})
        assert unlocked.status_code == 200
        assert unlocked.json()["changed"] == [sha]
        assert load_entry(workspace.data, sha)["locked_by"] is None

        offloaded = client.post("/api/storage/offload", json={"story": "s1"})
        assert offloaded.status_code == 200
        assert offloaded.json()["offloaded"] == [sha]
        assert not media_path.exists()


def test_pull_failure_and_corrupt_remote(workspace, fake_hf):
    entry, _ = seed_media(workspace)
    sha = entry["sha256"]
    media_path = workspace.media / entry["path"]

    with make_client(workspace, fake_hf) as client:
        client.post("/api/storage/push", json={"story": "s1"}).raise_for_status()
        client.post("/api/storage/offload", json={"story": "s1"}).raise_for_status()
        assert not media_path.exists()

        fake_hf.fail_download = True
        failed = client.post("/api/storage/pull", json={"story": "s1"})
        assert failed.status_code == 409
        detail = failed.json()["detail"]
        assert detail["operation"] == "pull"
        assert sha in detail["result"]["failed"]
        assert load_entry(workspace.data, sha)["state"] == "cold"
        assert not media_path.exists()

        fake_hf.fail_download = False
        fake_hf.download_responses[sha] = [b"bad-one", b"bad-two"]
        corrupt = client.post("/api/storage/pull", json={"story": "s1"})
        assert corrupt.status_code == 409
        detail = corrupt.json()["detail"]
        assert detail["result"]["corrupt"] == [sha]
        assert detail["result"]["failed"][sha].startswith("corrupt remote blob")
        assert load_entry(workspace.data, sha)["state"] == "corrupt"
        assert not media_path.exists()


def test_storage_request_validation_and_unknown_targets(workspace, fake_hf):
    with make_client(workspace, fake_hf) as client:
        assert client.post("/api/storage/push", json={}).status_code == 422
        assert (
            client.post("/api/storage/push", json={"paths": []}).status_code == 422
        )
        assert (
            client.post("/api/storage/push", json={"story": "missing"}).status_code
            == 404
        )
        assert (
            client.post("/api/storage/push", json={"paths": ["nope.bin"]}).status_code
            == 404
        )
        assert (
            client.post("/api/storage/push", json={"story": "s1", "bogus": 1}).status_code
            == 422
        )


def test_sync_endpoint_pushes_local_commits(workspace, fake_hf):
    with make_client(workspace, fake_hf) as client:
        client.post(
            "/api/stories",
            json={"slug": "sync-story", "title": "Sync story"},
        ).raise_for_status()
        assert workspace.git.unpushed_count() >= 1

        synced = client.post("/api/sync")
        assert synced.status_code == 200
        body = synced.json()
        assert body["synced"] is True
        assert body["pushed"] is True
        assert workspace.git.unpushed_count() == 0
