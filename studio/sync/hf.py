"""Hugging Face content-addressed blob storage client."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ..core.files import sha256_file
from .policy import blob_path


class HFError(RuntimeError):
    pass


def remote_uri_for(repo_id: str, sha256: str) -> str:
    return f"hf://{repo_id}/{blob_path(sha256)}"


def _lfs_sha(info: Any) -> str | None:
    lfs = getattr(info, "lfs", None)
    if lfs is None and isinstance(info, dict):
        lfs = info.get("lfs")
    if lfs is None:
        return None
    if isinstance(lfs, dict):
        value = lfs.get("sha256") or lfs.get("oid")
    else:
        value = getattr(lfs, "sha256", None) or getattr(lfs, "oid", None)
    return str(value).lower() if value else None


class HFClient:
    def __init__(
        self,
        repo_id: str,
        token: str | None = None,
        cache_dir: Path | None = None,
        *,
        api: Any | None = None,
        downloader: Callable[..., str] | None = None,
    ):
        self.repo_id = repo_id
        self.token = token
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self._api_obj = api
        self._downloader = downloader

    @property
    def api(self) -> Any:
        if self._api_obj is None:
            from huggingface_hub import HfApi

            self._api_obj = HfApi(token=self.token)
        return self._api_obj

    def blob_path(self, sha256: str) -> str:
        return blob_path(sha256)

    def remote_uri(self, sha256: str) -> str:
        return remote_uri_for(self.repo_id, sha256)

    def upload_blobs(self, uploads: dict[str, Path]) -> str | None:
        """Upload all blobs in one batched HF commit."""
        if not uploads:
            return None
        from huggingface_hub import CommitOperationAdd

        operations = [
            CommitOperationAdd(
                path_in_repo=blob_path(sha),
                path_or_fileobj=str(path),
            )
            for sha, path in sorted(uploads.items())
        ]
        try:
            commit = self.api.create_commit(
                repo_id=self.repo_id,
                repo_type="dataset",
                operations=operations,
                commit_message=f"Nepatrix Studio: upload {len(operations)} blob(s)",
                token=self.token,
            )
        except Exception as exc:  # noqa: BLE001 - normalize HF/network errors
            raise HFError(f"HF upload failed: {exc}") from exc
        return getattr(commit, "commit_url", None) or getattr(commit, "oid", None)

    def verify_blobs(self, entries: list[dict[str, Any]]) -> dict[str, str | None]:
        """Verify remote size and sha256. Returns sha -> error or None."""
        if not entries:
            return {}
        paths = [blob_path(e["sha256"]) for e in entries]
        try:
            infos = self.api.get_paths_info(
                repo_id=self.repo_id,
                paths=paths,
                repo_type="dataset",
                token=self.token,
            )
        except Exception as exc:  # noqa: BLE001
            raise HFError(f"HF remote verification failed: {exc}") from exc
        by_path = {getattr(info, "path", None) or info.get("path"): info for info in infos}

        results: dict[str, str | None] = {}
        for entry in entries:
            sha = entry["sha256"]
            info = by_path.get(blob_path(sha))
            if info is None:
                results[sha] = "remote blob missing"
                continue
            size = getattr(info, "size", None)
            if size is None and isinstance(info, dict):
                size = info.get("size")
            if size != entry["size"]:
                results[sha] = f"remote size mismatch: expected {entry['size']}, got {size}"
                continue
            remote_sha = _lfs_sha(info)
            if remote_sha is None:
                # Small/non-LFS files have no LFS sha256 metadata: verify by download.
                try:
                    local = self.download_blob(entry)
                    actual = sha256_file(Path(local))
                except Exception as exc:  # noqa: BLE001
                    results[sha] = f"remote hash unavailable: {exc}"
                    continue
                if actual != sha:
                    results[sha] = "remote sha256 mismatch"
                else:
                    results[sha] = None
            elif remote_sha != sha:
                results[sha] = f"remote sha256 mismatch: expected {sha}, got {remote_sha}"
            else:
                results[sha] = None
        return results

    def download_blob(
        self, entry: dict[str, Any], *, force_download: bool = False
    ) -> Path:
        sha = entry["sha256"]
        try:
            if self._downloader is not None:
                downloaded = self._downloader(
                    repo_id=self.repo_id,
                    filename=blob_path(sha),
                    repo_type="dataset",
                    token=self.token,
                    force_download=force_download,
                )
            else:
                from huggingface_hub import hf_hub_download

                kwargs: dict[str, Any] = {
                    "repo_id": self.repo_id,
                    "filename": blob_path(sha),
                    "repo_type": "dataset",
                    "token": self.token,
                    "force_download": force_download,
                }
                if self.cache_dir is not None:
                    kwargs["cache_dir"] = str(self.cache_dir)
                downloaded = hf_hub_download(**kwargs)
        except Exception as exc:  # noqa: BLE001
            raise HFError(f"HF download failed for {sha}: {exc}") from exc
        return Path(downloaded)
