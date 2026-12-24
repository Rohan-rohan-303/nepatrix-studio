"""Versioned story scripts and script diffs."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from ...core.config import Config
from ...core.files import atomic_write_json, read_json
from ...core.schemas import validate_with_schema
from ...core.scripts import (
    FILENAME_RE,
    count_words,
    diff_scripts,
    estimate_duration,
    parse_version,
    version_label,
)
from ..commits import commit_paths
from ..deps import AppState, get_state
from ..schemas import ScriptCreate

router = APIRouter(tags=["scripts"])

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _story_dir(config: Config, slug: str) -> Path:
    if not SLUG_RE.fullmatch(slug):
        raise HTTPException(status_code=404, detail=f"Story not found: {slug}")
    story_dir = config.data_dir / "stories" / slug
    if not (story_dir / "story.json").is_file():
        raise HTTPException(status_code=404, detail=f"Story not found: {slug}")
    return story_dir


def _validate_script(config: Config, script: dict[str, Any]) -> None:
    validate_with_schema(
        script, config.data_dir / "schemas" / "script.v1.json"
    )


def _load_script(
    config: Config, story_dir: Path, version: str, *, requested: str
) -> dict[str, Any]:
    match = re.fullmatch(r"v([1-9][0-9]*)", version)
    if not match:
        raise HTTPException(
            status_code=422, detail=f"Invalid script version: {requested!r}"
        )
    number = int(match.group(1))
    path = story_dir / "scripts" / f"script.v{number}.json"
    if not path.is_file():
        raise HTTPException(
            status_code=404, detail=f"Script {version_label(number)} not found"
        )
    try:
        document = read_json(path)
    except (OSError, ValueError) as exc:
        raise HTTPException(
            status_code=500, detail=f"Could not read script {path}: {exc}"
        ) from exc
    if not isinstance(document, dict):
        raise HTTPException(status_code=500, detail=f"Script is not an object: {path}")
    _validate_script(config, document)
    return document


def _versions_on_disk(config: Config, story_dir: Path) -> list[tuple[int, dict[str, Any]]]:
    scripts_dir = story_dir / "scripts"
    if not scripts_dir.is_dir():
        return []
    found: list[tuple[int, dict[str, Any]]] = []
    for path in sorted(scripts_dir.glob("script.v*.json")):
        match = FILENAME_RE.fullmatch(path.name)
        if not match:
            continue
        number = int(match.group(1))
        try:
            document = read_json(path)
        except (OSError, ValueError) as exc:
            raise HTTPException(
                status_code=500, detail=f"Could not read script {path}: {exc}"
            ) from exc
        if not isinstance(document, dict):
            raise HTTPException(
                status_code=500, detail=f"Script is not an object: {path}"
            )
        _validate_script(config, document)
        found.append((number, document))
    return sorted(found, key=lambda item: item[0])


@router.get("/api/stories/{slug}/scripts")
def list_scripts(
    slug: str, state: AppState = Depends(get_state)
) -> list[dict[str, Any]]:
    config = state.config()
    story_dir = _story_dir(config, slug)
    return [
        {"version": version_label(number), "script": script}
        for number, script in _versions_on_disk(config, story_dir)
    ]


@router.post("/api/stories/{slug}/scripts", status_code=status.HTTP_201_CREATED)
def create_script(
    slug: str, body: ScriptCreate, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    config = state.config()
    story_dir = _story_dir(config, slug)
    existing = _versions_on_disk(config, story_dir)
    next_version = (existing[-1][0] + 1) if existing else 1

    word_count = (
        body.word_count if body.word_count is not None else count_words(body.text)
    )
    estimated = (
        body.est_duration
        if body.est_duration is not None
        else estimate_duration(word_count)
    )
    script: dict[str, Any] = {
        "platform": body.platform,
        "language": body.language,
        "hook": body.hook,
        "beats": [{"name": beat.name, "text": beat.text} for beat in body.beats],
        "text": body.text,
        "word_count": int(word_count),
        "est_duration": float(estimated),
        "based_on": body.based_on or None,
    }
    _validate_script(config, script)

    path = story_dir / "scripts" / f"script.v{next_version}.json"
    if path.exists():
        raise HTTPException(
            status_code=409, detail=f"Script {version_label(next_version)} already exists"
        )
    atomic_write_json(path, script)
    commit_paths(config, [path], f"story: add {slug} script v{next_version}")
    version = version_label(next_version)
    state.broker.publish(
        "story.script_created",
        {"slug": slug, "version": version, "script": script},
    )
    return {"version": version, "script": script}


@router.get("/api/stories/{slug}/diff")
def diff_script_versions(
    slug: str,
    a: str,
    b: str,
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = state.config()
    story_dir = _story_dir(config, slug)
    try:
        a_version = version_label(parse_version(a))
        b_version = version_label(parse_version(b))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    a_script = _load_script(config, story_dir, a_version, requested=a)
    b_script = _load_script(config, story_dir, b_version, requested=b)
    return diff_scripts(a_version, b_version, a_script, b_script)
