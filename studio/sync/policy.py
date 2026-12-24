"""Sync policy helpers: .studioignore matching and auto-offload rules."""

from __future__ import annotations

import fnmatch
from pathlib import Path
from typing import Any


def blob_path(sha256: str) -> str:
    return f"blobs/sha256/{sha256[:2]}/{sha256}"


def load_ignore_patterns(root: Path) -> list[str]:
    ignore_file = Path(root) / ".studioignore"
    if not ignore_file.is_file():
        return []
    patterns: list[str] = []
    for raw in ignore_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            patterns.append(line)
    return patterns


def is_ignored(rel_path: str, patterns: list[str]) -> bool:
    """Match a repo-relative POSIX path using simple gitignore-style globs."""
    path = rel_path.replace("\\", "/").lstrip("/")
    parts = path.split("/")
    for pattern in patterns:
        p = pattern.replace("\\", "/").lstrip("/")
        dir_only = p.endswith("/")
        p = p.rstrip("/")
        if dir_only:
            if any(fnmatch.fnmatch(part, p) for part in parts[:-1]):
                return True
            continue
        if fnmatch.fnmatch(path, p):
            return True
        if "/" not in p and any(fnmatch.fnmatch(part, p) for part in parts):
            return True
        if p.startswith("**/") and fnmatch.fnmatch(path, p[3:]):
            return True
    return False


def auto_offload_candidates(
    entries: list[dict[str, Any]],
    *,
    enabled: bool,
    published_days: int = 14,
    story_status: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Preview candidates: warm/local entries that are not pinned or locked.

    Story age is not wired until the story index exists (T0.3); callers can pass
    story_status to filter by PUBLISHED/ARCHIVED stories.
    """
    if not enabled:
        return []
    story_status = story_status or {}
    candidates: list[dict[str, Any]] = []
    for entry in entries:
        if entry.get("pinned") or entry.get("locked_by"):
            continue
        if entry.get("state") not in ("warm", "local"):
            continue
        if story_status:
            parts = entry.get("path", "").split("/")
            if len(parts) >= 3 and parts[0] == "stories":
                status = story_status.get(parts[1])
                if status not in ("PUBLISHED", "ARCHIVED"):
                    continue
        candidates.append(entry)
    candidates.sort(key=lambda e: e.get("size", 0), reverse=True)
    return candidates
