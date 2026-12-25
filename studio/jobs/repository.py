"""File-first storage helpers for jobs and results."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..core.config import Config
from ..core.files import atomic_write_json, read_json
from ..core.index import update_job_if_indexed
from ..core.schemas import SchemaValidationError, validate_with_schema
from .errors import (
    JobConflictError,
    JobNotFoundError,
    JobValidationError,
)

JOB_STATES = ("open", "claimed", "done", "failed")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
JOB_TYPES = (
    "radar.fetch",
    "radar.rank",
    "story.research",
    "script.hooks",
    "script.draft",
    "script.adapt",
    "shotlist.make",
    "asr.transcribe",
    "asset.generate.image",
    "asset.generate.video",
    "assembly.rough_cut",
    "export.platforms",
    "analytics.summarise",
)
DEFAULT_OUTPUT_SCHEMAS = {
    "script.draft": "schemas/script.v1.json",
    "script.adapt": "schemas/script.v1.json",
    "asr.transcribe": "schemas/transcript.v1.json",
}


def validate_job_id(job_id: str) -> str:
    if not isinstance(job_id, str) or not JOB_ID_RE.fullmatch(job_id):
        raise JobNotFoundError(f"Job not found: {job_id!r}")
    return job_id


def job_rel_path(state: str, job_id: str) -> str:
    return f"jobs/{state}/{job_id}.json"


def job_file_path(config: Config, state: str, job_id: str) -> Path:
    return config.data_dir / "jobs" / state / f"{job_id}.json"


def result_rel_path(job_id: str) -> str:
    return f"results/{job_id}.json"


def result_file_path(config: Config, job_id: str) -> Path:
    return config.data_dir / "results" / f"{job_id}.json"


def validate_job(config: Config, job: dict[str, Any]) -> None:
    validate_with_schema(
        job, config.data_dir / "schemas" / "job.v1.json"
    )


def read_job_file(config: Config, path: Path) -> dict[str, Any]:
    rel_path = path.relative_to(config.data_dir).as_posix()
    try:
        job = read_json(path)
    except (OSError, ValueError) as exc:
        raise JobValidationError(f"Could not read job {rel_path}: {exc}") from exc
    if not isinstance(job, dict):
        raise JobValidationError(f"Job is not a JSON object: {rel_path}")
    validate_job(config, job)
    return job


def find_job_file(config: Config, job_id: str) -> tuple[str, Path] | None:
    validate_job_id(job_id)
    for state in JOB_STATES:
        path = job_file_path(config, state, job_id)
        if path.is_file():
            return state, path
    return None


def load_job(config: Config, job_id: str) -> tuple[dict[str, Any], str, Path]:
    found = find_job_file(config, job_id)
    if found is None:
        raise JobNotFoundError(f"Job not found: {job_id}")
    state, path = found
    job = read_job_file(config, path)
    if job["id"] != job_id:
        raise JobValidationError(
            f"Job filename does not match job id: {path.name} != {job_id}"
        )
    if job["status"] != state:
        raise JobValidationError(
            f"Job {job_id} is in jobs/{state}/ but status is {job['status']}"
        )
    return job, state, path


def list_jobs(config: Config) -> list[dict[str, Any]]:
    jobs_dir = config.data_dir / "jobs"
    if not jobs_dir.is_dir():
        return []
    jobs: list[dict[str, Any]] = []
    for state in JOB_STATES:
        state_dir = jobs_dir / state
        if not state_dir.is_dir():
            continue
        for path in sorted(state_dir.glob("*.json")):
            job = read_job_file(config, path)
            if job["status"] != state:
                raise JobValidationError(
                    f"Job {job['id']} is in jobs/{state}/ but status is {job['status']}"
                )
            jobs.append(job)
    jobs.sort(key=lambda item: (item["created_at"], item["id"]), reverse=True)
    return jobs


def persist_job(
    config: Config,
    job: dict[str, Any],
    *,
    old_path: Path | None = None,
    extra_paths: list[Path] | None = None,
    message: str | None = None,
    git: Any | None = None,
    commit: bool = True,
    push: bool = False,
) -> tuple[Path, bool, list[Path]]:
    """Validate and write a job, move states when needed, and optionally commit/push.

    The file is written before the index and git are touched. Pushing is done by
    callers that need optimistic locking so they can handle rollback themselves.
    """
    validate_job(config, job)
    new_path = job_file_path(config, job["status"], job["id"])
    if old_path is not None:
        same = old_path.resolve() == new_path.resolve()
        if not same and new_path.exists():
            raise JobConflictError(
                f"Job destination already exists: {new_path.relative_to(config.data_dir).as_posix()}"
            )
        atomic_write_json(new_path, job)
        if not same:
            try:
                old_path.unlink()
            except FileNotFoundError:
                pass
    else:
        atomic_write_json(new_path, job)

    update_job_if_indexed(
        config, job, new_path.relative_to(config.data_dir).as_posix()
    )

    changed: list[Path] = []
    if old_path is not None:
        changed.append(old_path)
    changed.append(new_path)
    for extra in extra_paths or []:
        changed.append(extra)

    committed = False
    if commit and git is not None and message:
        committed = git.commit_paths(changed, message)
    if push and git is not None:
        git.push()
    return new_path, committed, changed


def read_result_file(config: Config, path: Path) -> dict[str, Any]:
    try:
        result = read_json(path)
    except (OSError, ValueError) as exc:
        rel = path.relative_to(config.data_dir).as_posix()
        raise JobValidationError(f"Could not read result {rel}: {exc}") from exc
    if not isinstance(result, dict):
        raise JobValidationError(f"Result is not a JSON object: {path.name}")
    try:
        validate_with_schema(
            result, config.data_dir / "schemas" / "result.v1.json"
        )
    except SchemaValidationError as exc:
        raise JobValidationError(
            f"Invalid result {path.name}: {exc}", errors=exc.errors
        ) from exc
    return result


__all__ = [
    "DEFAULT_OUTPUT_SCHEMAS",
    "JOB_ID_RE",
    "JOB_STATES",
    "JOB_TYPES",
    "find_job_file",
    "job_file_path",
    "job_rel_path",
    "list_jobs",
    "load_job",
    "persist_job",
    "read_job_file",
    "read_result_file",
    "result_file_path",
    "result_rel_path",
    "validate_job",
    "validate_job_id",
]
