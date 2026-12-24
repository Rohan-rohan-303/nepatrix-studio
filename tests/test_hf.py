from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from studio.sync.hf import HFClient, HFError, remote_uri_for
from studio.sync.policy import blob_path


class FakeApi:
    def __init__(self):
        self.commit_calls = []
        self.infos = {}
        self.info_error = None

    def create_commit(self, **kwargs):
        self.commit_calls.append(kwargs)
        return SimpleNamespace(commit_url="https://hf.test/commit/1")

    def get_paths_info(self, **kwargs):
        if self.info_error:
            raise self.info_error
        return [self.infos[p] for p in kwargs["paths"] if p in self.infos]


def make_file(tmp_path: Path, data: bytes) -> tuple[Path, str]:
    path = tmp_path / "blob.bin"
    path.write_bytes(data)
    return path, hashlib.sha256(data).hexdigest()


def test_blob_path_and_remote_uri():
    sha = "ab" + "0" * 62
    assert blob_path(sha) == f"blobs/sha256/ab/{sha}"
    assert remote_uri_for("u/nepatrix-media", sha) == f"hf://u/nepatrix-media/blobs/sha256/ab/{sha}"


def test_upload_blobs_batches_into_one_commit(tmp_path: Path):
    api = FakeApi()
    client = HFClient("u/nepatrix-media", api=api)
    p1, s1 = make_file(tmp_path, b"one")
    p2 = tmp_path / "blob2.bin"
    p2.write_bytes(b"two")
    s2 = hashlib.sha256(b"two").hexdigest()
    client.upload_blobs({s1: p1, s2: p2})
    assert len(api.commit_calls) == 1
    call = api.commit_calls[0]
    assert call["repo_id"] == "u/nepatrix-media"
    assert call["repo_type"] == "dataset"
    ops = call["operations"]
    assert len(ops) == 2
    assert {op.path_in_repo for op in ops} == {blob_path(s1), blob_path(s2)}


def test_upload_blobs_wraps_errors(tmp_path: Path):
    class BoomApi(FakeApi):
        def create_commit(self, **kwargs):
            raise RuntimeError("network down")

    p, s = make_file(tmp_path, b"one")
    client = HFClient("u/nepatrix-media", api=BoomApi())
    with pytest.raises(HFError):
        client.upload_blobs({s: p})


def test_verify_blobs_checks_lfs_sha_and_size(tmp_path: Path):
    api = FakeApi()
    data = b"hello"
    sha = hashlib.sha256(data).hexdigest()
    path = blob_path(sha)
    api.infos[path] = SimpleNamespace(
        path=path, size=len(data), lfs=SimpleNamespace(sha256=sha)
    )
    client = HFClient("u/nepatrix-media", api=api)
    entry = {"sha256": sha, "size": len(data)}
    assert client.verify_blobs([entry]) == {sha: None}

    api.infos[path] = SimpleNamespace(
        path=path, size=len(data) + 1, lfs=SimpleNamespace(sha256=sha)
    )
    assert "size mismatch" in client.verify_blobs([entry])[sha]

    api.infos[path] = SimpleNamespace(
        path=path, size=len(data), lfs=SimpleNamespace(sha256="0" * 64)
    )
    assert "sha256 mismatch" in client.verify_blobs([entry])[sha]

    api.infos.clear()
    assert "missing" in client.verify_blobs([entry])[sha]


def test_verify_blobs_falls_back_to_download_without_lfs(tmp_path: Path):
    api = FakeApi()
    data = b"small file"
    sha = hashlib.sha256(data).hexdigest()
    local = tmp_path / "cached"
    local.write_bytes(data)
    path = blob_path(sha)
    api.infos[path] = SimpleNamespace(path=path, size=len(data), lfs=None)
    client = HFClient(
        "u/nepatrix-media",
        api=api,
        downloader=lambda **kwargs: str(local),
    )
    entry = {"sha256": sha, "size": len(data)}
    assert client.verify_blobs([entry]) == {sha: None}


def test_download_blob_uses_downloader(tmp_path: Path):
    captured = {}
    local = tmp_path / "x"
    local.write_bytes(b"x")

    def downloader(**kwargs):
        captured.update(kwargs)
        return str(local)

    client = HFClient(
        "u/nepatrix-media", token="tok", cache_dir=tmp_path / "cache", downloader=downloader
    )
    entry = {"sha256": "cd" + "1" * 62, "size": 1}
    assert client.download_blob(entry, force_download=True) == local
    assert captured["repo_id"] == "u/nepatrix-media"
    assert captured["repo_type"] == "dataset"
    assert captured["filename"] == blob_path(entry["sha256"])
    assert captured["token"] == "tok"
    assert captured["force_download"] is True
