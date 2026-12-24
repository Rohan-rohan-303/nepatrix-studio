"""Story sources and facts endpoints."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from ...core.config import Config
from ...core.files import atomic_write_json, atomic_write_text, read_json
from ...core.schemas import validate_with_schema
from ..commits import commit_paths
from ..deps import AppState, get_state
from ..schemas import FactsUpdate, SourcesUpdate

router = APIRouter(tags=["sources"])

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _story_dir(config: Config, slug: str) -> Path:
    if not SLUG_RE.fullmatch(slug):
        raise HTTPException(status_code=404, detail=f"Story not found: {slug}")
    story_dir = config.data_dir / "stories" / slug
    if not (story_dir / "story.json").is_file():
        raise HTTPException(status_code=404, detail=f"Story not found: {slug}")
    return story_dir


def _load_sources(config: Config, story_dir: Path) -> list[dict[str, Any]]:
    path = story_dir / "sources.json"
    if not path.is_file():
        return []
    try:
        document = read_json(path)
    except (OSError, ValueError) as exc:
        raise HTTPException(
            status_code=500, detail=f"Could not read sources {path}: {exc}"
        ) from exc
    validate_with_schema(
        document, config.data_dir / "schemas" / "sources.v1.json"
    )
    if not isinstance(document, list):
        raise HTTPException(
            status_code=500, detail=f"Sources file must be a JSON array: {path}"
        )
    return document


def _read_facts(story_dir: Path) -> str:
    path = story_dir / "facts.md"
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise HTTPException(
            status_code=500, detail=f"Could not read facts {path}: {exc}"
        ) from exc


def _payload(config: Config, story_dir: Path) -> dict[str, Any]:
    return {
        "sources": _load_sources(config, story_dir),
        "facts": _read_facts(story_dir),
    }


@router.get("/api/stories/{slug}/sources")
def get_sources(
    slug: str, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    config = state.config()
    return _payload(config, _story_dir(config, slug))


@router.put("/api/stories/{slug}/sources")
def save_sources(
    slug: str, body: SourcesUpdate, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    config = state.config()
    story_dir = _story_dir(config, slug)
    sources = [item.model_dump() for item in body.sources]
    validate_with_schema(
        sources, config.data_dir / "schemas" / "sources.v1.json"
    )
    path = story_dir / "sources.json"
    atomic_write_json(path, sources)
    commit_paths(config, [path], f"story: update {slug} sources")
    state.broker.publish(
        "story.sources_updated", {"slug": slug, "sources": sources}
    )
    return _payload(config, story_dir)


@router.put("/api/stories/{slug}/facts")
def save_facts(
    slug: str, body: FactsUpdate, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    config = state.config()
    story_dir = _story_dir(config, slug)
    path = story_dir / "facts.md"
    atomic_write_text(path, body.facts)
    commit_paths(config, [path], f"story: update {slug} facts")
    state.broker.publish(
        "story.facts_updated", {"slug": slug, "facts": body.facts}
    )
    return {"facts": _read_facts(story_dir)}
