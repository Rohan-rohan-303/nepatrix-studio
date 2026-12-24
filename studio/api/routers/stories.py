"""Story CRUD and gated workflow moves (design §5.2, §9)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from ...core.config import Config
from ...core.files import atomic_write_json, read_json, utc_now_iso
from ...core.gates import GATE_REQUIREMENTS, STATUSES, check_move
from ...core.index import update_story_if_indexed
from ...core.schemas import validate_with_schema
from ...sync.engine import default_lock_owner
from ...sync.git import GitError, GitRepo
from ..deps import AppState, get_state
from ..schemas import MoveRequest, StoryCreate, StoryUpdate

router = APIRouter(prefix="/api/stories", tags=["stories"])

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _story_path(config: Config, slug: str) -> Path:
    if not SLUG_RE.fullmatch(slug):
        raise HTTPException(status_code=404, detail=f"Story not found: {slug}")
    return config.data_dir / "stories" / slug / "story.json"


def _validate_story(config: Config, story: dict[str, Any]) -> None:
    validate_with_schema(story, config.data_dir / "schemas" / "story.v1.json")


def _read_story_file(path: Path) -> dict[str, Any]:
    try:
        document = read_json(path)
    except (OSError, ValueError) as exc:
        raise HTTPException(
            status_code=500, detail=f"Could not read story {path}: {exc}"
        ) from exc
    if not isinstance(document, dict):
        raise HTTPException(status_code=500, detail=f"Story is not an object: {path}")
    return document


def _load_story(config: Config, slug: str) -> tuple[dict[str, Any], Path]:
    path = _story_path(config, slug)
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"Story not found: {slug}")
    story = _read_story_file(path)
    _validate_story(config, story)
    return story, path


def _commit_story(config: Config, path: Path, message: str) -> None:
    repo = GitRepo(config.data_dir)
    if not repo.is_repo():
        return
    try:
        repo.commit_paths([path], message)
    except GitError as exc:
        raise HTTPException(
            status_code=500, detail=f"Could not commit story change: {exc}"
        ) from exc


def _persist_story(config: Config, story: dict[str, Any], message: str) -> Path:
    """Write the file, update the index if present, then commit locally (§9)."""
    _validate_story(config, story)
    path = _story_path(config, story["slug"])
    atomic_write_json(path, story)
    update_story_if_indexed(config, story)
    _commit_story(config, path, message)
    return path


@router.get("")
def list_stories(
    status_filter: str | None = Query(None, alias="status"),
    series: str | None = None,
    state: AppState = Depends(get_state),
) -> list[dict[str, Any]]:
    config = state.config()
    stories_dir = config.data_dir / "stories"
    if not stories_dir.is_dir():
        return []
    stories: list[dict[str, Any]] = []
    for path in sorted(stories_dir.glob("*/story.json")):
        story = _read_story_file(path)
        _validate_story(config, story)
        if status_filter is not None and story["status"] != status_filter:
            continue
        if series is not None and story["series"] != series:
            continue
        stories.append(story)
    return stories


@router.post("", status_code=status.HTTP_201_CREATED)
def create_story(
    body: StoryCreate, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    config = state.config()
    path = _story_path(config, body.slug)
    if path.exists():
        raise HTTPException(
            status_code=409, detail=f"Story already exists: {body.slug}"
        )

    now = utc_now_iso()
    story: dict[str, Any] = {
        "slug": body.slug,
        "title": body.title,
        "series": body.series,
        "status": body.status,
        "priority": body.priority,
        "platforms": list(body.platforms),
        "owner": body.owner or default_lock_owner(),
        "gates": dict(body.gates),
        "confidential": body.confidential,
        "created_at": now,
        "updated_at": now,
    }
    if body.killed_reason is not None:
        story["killed_reason"] = body.killed_reason

    if body.status not in STATUSES:
        raise HTTPException(
            status_code=422, detail=f"Unknown story status: {body.status}"
        )

    decision = check_move(story, body.status, reason=body.killed_reason)
    if not decision.allowed:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "gate_blocked",
                "to": body.status,
                "reasons": list(decision.reasons),
            },
        )

    _persist_story(config, story, f"story: create {body.slug}")
    state.broker.publish("story.created", {"slug": body.slug, "story": story})
    return story


@router.get("/{slug}")
def get_story(slug: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    story, _ = _load_story(state.config(), slug)
    return story


@router.patch("/{slug}")
def update_story(
    slug: str, body: StoryUpdate, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    config = state.config()
    story, _ = _load_story(config, slug)
    updates = body.model_dump(exclude_unset=True)
    for key, value in updates.items():
        if value is None:
            raise HTTPException(
                status_code=422, detail=f"Field '{key}' cannot be null"
            )
    story.update(updates)
    story["updated_at"] = utc_now_iso()
    _persist_story(config, story, f"story: update {slug}")
    state.broker.publish("story.updated", {"slug": slug, "story": story})
    return story


@router.post("/{slug}/move")
def move_story(
    slug: str, body: MoveRequest, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    config = state.config()
    story, _ = _load_story(config, slug)
    from_status = story["status"]
    reason = body.killed_reason if body.killed_reason else body.reason

    if body.status not in STATUSES:
        raise HTTPException(
            status_code=422, detail=f"Unknown story status: {body.status}"
        )

    decision = check_move(story, body.status, reason=reason)
    if not decision.allowed:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "gate_blocked",
                "from": from_status,
                "to": body.status,
                "required_gates": list(GATE_REQUIREMENTS.get(body.status, ())),
                "reasons": list(decision.reasons),
            },
        )

    if body.status == from_status:
        return story

    if body.status == "KILLED":
        story["killed_reason"] = reason.strip()
    story["status"] = body.status
    story["updated_at"] = utc_now_iso()
    _persist_story(config, story, f"story: move {slug} to {body.status}")
    state.broker.publish(
        "story.moved",
        {
            "slug": slug,
            "from_status": from_status,
            "to_status": body.status,
            "story": story,
        },
    )
    return story