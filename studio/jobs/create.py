"""Job creation and automatic input preparation (design §7.1-7.2)."""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from ..core.config import Config
from ..core.files import read_json, utc_now_iso
from ..core.schemas import SchemaValidationError, validate_with_schema
from ..sync import engine
from ..sync.git import GitRepo
from ..sync.manifest import load_entry
from .errors import (
    JobConflictError,
    JobNotFoundError,
    JobPushError,
    JobValidationError,
)
from .repository import (
    DEFAULT_OUTPUT_SCHEMAS,
    JOB_STATES,
    JOB_TYPES,
    job_file_path,
    persist_job,
    validate_job,
)

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
BLOB_REF_RE = re.compile(r"^sha256:([a-f0-9]{64})$")
DEFAULT_CONSTRAINTS = {
    "no_new_facts": True,
    "max_cost_npr": 0,
    "needs_gpu": False,
}


def _normalize_rel(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise JobValidationError(f"{label} must be a non-empty relative path")
    raw = value.strip().replace("\\", "/")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise JobValidationError(f"{label} must be relative: {value!r}")
    path = PurePosixPath(raw)
    if any(part == ".." for part in path.parts):
        raise JobValidationError(f"{label} must not contain '..': {value!r}")
    return path.as_posix()


def _resolve_existing_file(config: Config, value: Any, label: str) -> tuple[str, Path]:
    rel = _normalize_rel(value, label)
    root = config.data_dir.resolve()
    path = (config.data_dir / rel).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise JobValidationError(f"{label} escapes the data repository: {rel}") from exc
    if not path.is_file():
        raise JobValidationError(f"{label} not found in data repository: {rel}")
    return rel, path


def _normalize_story(config: Config, story: str | None) -> tuple[str | None, str | None]:
    if story is None:
        return None, None
    raw = story.strip()
    if not raw:
        raise JobValidationError("story must be a story slug or stories/<slug> path")
    slug = raw[len("stories/") :] if raw.startswith("stories/") else raw
    if not SLUG_RE.fullmatch(slug):
        raise JobValidationError(f"Invalid story reference: {story!r}")
    story_path = config.data_dir / "stories" / slug / "story.json"
    if not story_path.is_file():
        raise JobNotFoundError(f"Story not found: {slug}")
    try:
        story_doc = read_json(story_path)
        validate_with_schema(
            story_doc, config.data_dir / "schemas" / "story.v1.json"
        )
    except (OSError, ValueError, SchemaValidationError) as exc:
        raise JobValidationError(f"Could not read story {slug}: {exc}") from exc
    return f"stories/{slug}", str(story_doc.get("series") or "") or None


def _derive_inputs(
    config: Config, story_path: str | None, story_series: str | None
) -> list[dict[str, Any]]:
    if story_path is None:
        return []
    slug = story_path.split("/", 1)[1]
    story_dir = config.data_dir / "stories" / slug
    derived: list[dict[str, Any]] = []
    for filename, name in (("facts.md", "facts"), ("sources.json", "sources")):
        candidate = story_dir / filename
        if candidate.is_file():
            derived.append(
                {
                    "kind": "text",
                    "name": name,
                    "ref": f"stories/{slug}/{filename}",
                }
            )
    if story_series:
        series_path = config.data_dir / "series" / f"{story_series}.json"
        if series_path.is_file():
            derived.append(
                {
                    "kind": "text",
                    "name": "series",
                    "ref": f"series/{story_series}.json",
                }
            )
    return derived


def _normalize_inputs(
    config: Config, inputs: list[Any] | None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[Path]]:
    """Return (inputs, blob_entries, text_paths)."""
    normalized: list[dict[str, Any]] = []
    blob_entries: dict[str, dict[str, Any]] = {}
    text_paths: list[Path] = []

    for index, raw in enumerate(inputs or []):
        if hasattr(raw, "model_dump"):
            item = raw.model_dump(exclude_none=True)
        elif isinstance(raw, dict):
            item = dict(raw)
        else:
            raise JobValidationError(f"inputs[{index}] must be an object")
        kind = item.get("kind")
        if kind not in ("text", "blob"):
            raise JobValidationError(
                f"inputs[{index}].kind must be 'text' or 'blob'"
            )
        clean: dict[str, Any] = {"kind": kind}
        name = item.get("name")
        if name is not None:
            if not isinstance(name, str) or not name:
                raise JobValidationError(f"inputs[{index}].name must be non-empty")
            clean["name"] = name
        ref = item.get("ref")
        if kind == "text":
            rel, path = _resolve_existing_file(config, ref, f"inputs[{index}].ref")
            clean["ref"] = rel
            text_paths.append(path)
        else:
            if not isinstance(ref, str) or not BLOB_REF_RE.fullmatch(ref):
                raise JobValidationError(
                    f"inputs[{index}].ref must look like sha256:<64 lowercase hex>"
                )
            sha = ref.split(":", 1)[1]
            entry = load_entry(config.data_dir, sha)
            if entry is None:
                raise JobValidationError(
                    f"Blob input is not in the manifest: {ref}"
                )
            clean["ref"] = ref
            blob_entries.setdefault(sha, entry)
        logical_path = item.get("path")
        if logical_path is not None:
            clean["path"] = _normalize_rel(
                logical_path, f"inputs[{index}].path"
            )
        normalized.append(clean)
    return normalized, list(blob_entries.values()), text_paths


def _push_blob_inputs(
    config: Config,
    entries: list[dict[str, Any]],
    hf: Any,
    git: GitRepo | None,
) -> None:
    if not entries:
        return
    to_check = [entry for entry in entries if entry["state"] not in ("warm", "cold")]
    if not to_check:
        return
    if hf is None:
        raise JobPushError("Hugging Face client is required to push blob inputs")
    try:
        result = engine.push_entries(config, to_check, hf, git, commit=True)
    except engine.SyncError as exc:
        message = str(exc)
        if "hf " in message.lower() or "hugging face" in message.lower():
            raise JobPushError(message) from exc
        raise JobConflictError(message) from exc
    if result.failed:
        details = "; ".join(
            f"{sha[:12]}: {msg}" for sha, msg in sorted(result.failed.items())
        )
        local_problem = any(
            "local file" in msg.lower() or "hash mismatch" in msg.lower()
            for msg in result.failed.values()
        )
        message = f"Could not push blob inputs: {details}"
        if local_problem:
            raise JobConflictError(message)
        raise JobPushError(message)


def _generate_job_id(config: Config, job_type: str, story_slug: str | None) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M")
    subject = story_slug or "general"
    base = f"{stamp}_{job_type}_{subject}"[:154]
    for _ in range(32):
        candidate = f"{base}_{secrets.token_hex(2)}"
        if not any(
            job_file_path(config, state, candidate).exists() for state in JOB_STATES
        ):
            return candidate
    raise JobPushError("Could not generate a unique job id")


def create_job(
    config: Config,
    *,
    job_type: str,
    story: str | None = None,
    inputs: list[Any] | None = None,
    prompt: str | None = None,
    params: dict[str, Any] | None = None,
    output_schema: str | None = None,
    constraints: dict[str, Any] | None = None,
    hf: Any = None,
    git: GitRepo | None = None,
) -> dict[str, Any]:
    """Create an open job, pushing blob inputs and committing text inputs first."""
    if job_type not in JOB_TYPES:
        raise JobValidationError(f"Unknown job type: {job_type}")

    story_path, story_series = _normalize_story(config, story)
    if inputs is None:
        raw_inputs = _derive_inputs(config, story_path, story_series)
    else:
        raw_inputs = list(inputs)
    normalized_inputs, blob_entries, text_paths = _normalize_inputs(
        config, raw_inputs
    )

    if output_schema is None:
        output_schema = DEFAULT_OUTPUT_SCHEMAS.get(job_type)
        if output_schema is None:
            raise JobValidationError(
                f"output_schema is required for job type {job_type!r}"
            )
    output_rel, _ = _resolve_existing_file(
        config, output_schema, "output_schema"
    )
    if not output_rel.startswith("schemas/"):
        raise JobValidationError("output_schema must be under schemas/")

    prompt_rel: str | None = None
    if prompt is not None and prompt.strip():
        prompt_rel, _ = _resolve_existing_file(config, prompt, "prompt")
    elif prompt is not None and not isinstance(prompt, str):
        raise JobValidationError("prompt must be a relative path or null")

    merged_constraints = dict(DEFAULT_CONSTRAINTS)
    if constraints:
        for key, value in constraints.items():
            merged_constraints[key] = value

    repo = git if git is not None else GitRepo(config.data_dir)
    git_repo = repo if repo.is_repo() else None

    # Push all blobs in one batched HF commit before the job becomes open.
    _push_blob_inputs(config, blob_entries, hf, git_repo)

    story_slug = story_path.split("/", 1)[1] if story_path else None
    job_id = _generate_job_id(config, job_type, story_slug)
    now = utc_now_iso()
    job: dict[str, Any] = {
        "id": job_id,
        "schema": "job.v1",
        "type": job_type,
        "story": story_path,
        "inputs": normalized_inputs,
        "prompt": prompt_rel,
        "params": dict(params or {}),
        "output_schema": output_rel,
        "constraints": merged_constraints,
        "created_at": now,
        "status": "open",
        "claim": None,
    }
    validate_job(config, job)

    unique_text_paths: list[Path] = []
    seen: set[str] = set()
    for path in text_paths:
        key = str(path.resolve())
        if key not in seen:
            seen.add(key)
            unique_text_paths.append(path)

    persist_job(
        config,
        job,
        extra_paths=unique_text_paths,
        message=f"job: create {job_id}",
        git=git_repo,
        commit=True,
    )
    return job


__all__ = ["create_job"]
