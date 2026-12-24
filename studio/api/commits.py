"""Shared git commit helper for API mutations."""

from __future__ import annotations

from pathlib import Path

from fastapi import HTTPException

from ..core.config import Config
from ..sync.git import GitError, GitRepo


def commit_paths(config: Config, paths: list[Path], message: str) -> bool:
    repo = GitRepo(config.data_dir)
    if not repo.is_repo():
        return False
    try:
        return repo.commit_paths(paths, message)
    except GitError as exc:
        raise HTTPException(
            status_code=500, detail=f"Could not commit change: {exc}"
        ) from exc
