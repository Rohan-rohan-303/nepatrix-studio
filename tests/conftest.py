from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from studio.core.config import Config
from studio.sync.git import GitRepo

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_FIXTURES_DIR = ROOT / "tests" / "fixtures" / "schemas"


def run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr or proc.stdout}")
    return proc


def _init_data_repo(data_dir: Path, remote: Path) -> None:
    schema_dir = data_dir / "schemas"
    schema_dir.mkdir(parents=True, exist_ok=True)
    for schema_file in SCHEMA_FIXTURES_DIR.glob("*.json"):
        shutil.copy2(schema_file, schema_dir / schema_file.name)
    run_git(data_dir, "init", "-b", "main")
    run_git(data_dir, "config", "user.name", "Test User")
    run_git(data_dir, "config", "user.email", "test@example.com")
    run_git(data_dir, "add", "-A")
    run_git(data_dir, "commit", "-m", "init data repo")

    remote.mkdir(parents=True, exist_ok=True)
    run_git(remote, "init", "--bare", "-b", "main")
    run_git(data_dir, "remote", "add", "origin", str(remote))
    run_git(data_dir, "push", "-u", "origin", "main")


@pytest.fixture
def workspace(tmp_path: Path) -> SimpleNamespace:
    root = tmp_path / "Nepatrix"
    data = root / "data"
    media = root / "media"
    cache = root / "cache"
    for path in (media, cache, root / "projects", root / "exports", root / ".studio"):
        path.mkdir(parents=True, exist_ok=True)
    remote = tmp_path / "remote.git"
    _init_data_repo(data, remote)

    config_path = root / "studio.toml"
    config_path.write_text(
        f"""[paths]
root = "{root.as_posix()}"

[repos]
data_git = "{remote.as_posix()}"
hf_media = "test/nepatrix-media"

[sync]
auto_sync_minutes = 10
ingest_auto_push = false
auto_offload = {{ enabled = false, published_days = 14, min_free_gb = 50 }}

[budget]
currency = "NPR"
monthly_cap = 6000
paid_providers_enabled = false
""",
        encoding="utf-8",
    )
    config = Config.load(config_path)
    return SimpleNamespace(
        tmp=tmp_path,
        root=root,
        data=data,
        media=media,
        cache=cache,
        remote=remote,
        config_path=config_path,
        config=config,
        git=GitRepo(data),
    )


class FakeHF:
    def __init__(self, repo_id: str = "test/nepatrix-media", cache_dir: Path | None = None):
        self.repo_id = repo_id
        self.cache_dir = cache_dir
        self.blobs: dict[str, bytes] = {}
        self.upload_calls: list[dict[str, Path]] = []
        self.download_calls: int = 0
        self.force_download_calls: int = 0
        self.fail_upload = False
        self.fail_verify = False
        self.fail_download = False
        self.download_responses: dict[str, list[bytes]] = {}

    def blob_path(self, sha256: str) -> str:
        return f"blobs/sha256/{sha256[:2]}/{sha256}"

    def remote_uri(self, sha256: str) -> str:
        return f"hf://{self.repo_id}/{self.blob_path(sha256)}"

    def upload_blobs(self, uploads: dict[str, Path]) -> None:
        self.upload_calls.append(dict(uploads))
        if self.fail_upload:
            raise RuntimeError("simulated upload failure")
        for sha, path in uploads.items():
            self.blobs[sha] = Path(path).read_bytes()

    def verify_blobs(self, entries: list[dict]) -> dict[str, str | None]:
        results: dict[str, str | None] = {}
        for entry in entries:
            sha = entry["sha256"]
            if self.fail_verify:
                results[sha] = "simulated verify failure"
                continue
            if sha not in self.blobs:
                results[sha] = "remote blob missing"
                continue
            data = self.blobs[sha]
            if len(data) != entry["size"]:
                results[sha] = (
                    f"remote size mismatch: expected {entry['size']}, got {len(data)}"
                )
                continue
            actual = hashlib.sha256(data).hexdigest()
            results[sha] = None if actual == sha else "remote sha256 mismatch"
        return results

    def download_blob(self, entry: dict, *, force_download: bool = False) -> Path:
        sha = entry["sha256"]
        self.download_calls += 1
        if force_download:
            self.force_download_calls += 1
        if self.fail_download:
            raise RuntimeError("simulated download failure")
        responses = self.download_responses.get(sha)
        if responses:
            data = responses.pop(0)
        else:
            if sha not in self.blobs:
                raise RuntimeError("remote blob missing")
            data = self.blobs[sha]
        assert self.cache_dir is not None
        target = self.cache_dir / "downloads" / f"{sha}.{self.download_calls}"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target


@pytest.fixture
def fake_hf(workspace) -> FakeHF:
    return FakeHF(cache_dir=workspace.cache)
