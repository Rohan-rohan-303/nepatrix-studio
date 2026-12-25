"""Job lifecycle operations with git-based optimistic locking (design §7.2)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..core.config import Config
from ..core.files import atomic_write_json, utc_now_iso
from ..core.index import update_job_if_indexed, update_result_if_indexed
from ..core.schemas import SchemaValidationError, validate_with_schema
from ..sync.git import GitConflictError, GitError, GitRepo
from .claims import compute_claims
from .errors import (
    JobConflictError,
    JobPushError,
    JobValidationError,
    ResultValidationError,
)
from .repository import (
    job_file_path,
    list_jobs,
    load_job,
    persist_job,
    result_file_path,
    result_rel_path,
)


def _resolve_git(config: Config, git: GitRepo | None) -> GitRepo | None:
    if git is not None:
        return git if git.is_repo() else None
    repo = GitRepo(config.data_dir)
    return repo if repo.is_repo() else None


def _has_origin(git: GitRepo | None) -> bool:
    if git is None:
        return False
    return git.has_remote("origin")


def _parse_iso(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _rollback_move(
    config: Config,
    original_job: dict[str, Any],
    old_path: Path,
    new_path: Path,
) -> None:
    """Best-effort revert of a local job file move when a push loses a race."""
    try:
        if old_path.resolve() != new_path.resolve():
            atomic_write_json(old_path, original_job)
            if new_path.exists():
                new_path.unlink()
            update_job_if_indexed(
                config,
                original_job,
                old_path.relative_to(config.data_dir).as_posix(),
            )
    except OSError:
        pass


def validate_output_against_job(
    config: Config, job: dict[str, Any], output: Any
) -> list[str]:
    """Return schema validation errors for a job output (empty list if valid)."""
    schema_path = config.data_dir / job["output_schema"]
    if not schema_path.is_file():
        return [f"Output schema not found: {job['output_schema']}"]
    try:
        validate_with_schema(output, schema_path)
    except SchemaValidationError as exc:
        return list(exc.errors) if exc.errors else [str(exc)]
    return []


def claim_job(
    config: Config,
    job_id: str,
    runner: str,
    *,
    git: GitRepo | None = None,
    push: bool = True,
) -> dict[str, Any]:
    """Claim an open job via git mv + commit (+ optional push with race check)."""
    clean_runner = (runner or "").strip()
    if not clean_runner:
        raise JobValidationError("runner must be a non-empty string")

    job, state, old_path = load_job(config, job_id)
    if state != "open":
        raise JobConflictError(
            f"Job {job_id} cannot be claimed from state {state!r}"
        )

    original = dict(job)
    updated = dict(job)
    updated["status"] = "claimed"
    updated["claim"] = {"runner": clean_runner, "at": utc_now_iso()}

    git_repo = _resolve_git(config, git)
    new_path, _committed, _changed = persist_job(
        config,
        updated,
        old_path=old_path,
        message=f"claim {job_id}",
        git=git_repo,
        commit=True,
        push=False,
    )

    if push and _has_origin(git_repo):
        assert git_repo is not None
        try:
            git_repo.push()
        except GitError as exc:
            # Optimistic lock failed: reset our unpushed claim commit and pull remote state.
            try:
                git_repo.reset_hard("HEAD~1")
                git_repo.pull_rebase()
            except GitError:
                _rollback_move(config, original, old_path, new_path)
            raise JobConflictError(
                f"Job {job_id} claim rejected by remote (likely claimed by another runner): {exc}"
            ) from exc

    return updated


def submit_job(
    config: Config,
    job_id: str,
    *,
    runner: str,
    model: str,
    output: Any,
    artifacts: list[dict[str, Any]] | None = None,
    cost_npr: float = 0.0,
    notes: str | None = None,
    produced_at: str | None = None,
    allow_open: bool = False,
    git: GitRepo | None = None,
    push: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Validate output, write results/<id>.json, and move job to jobs/done/."""
    clean_runner = (runner or "").strip()
    clean_model = (model or "").strip()
    if not clean_runner:
        raise JobValidationError("runner must be a non-empty string")
    if not clean_model:
        raise JobValidationError("model must be a non-empty string")

    job, state, old_path = load_job(config, job_id)
    allowed_states = ("claimed", "open") if allow_open else ("claimed",)
    if state not in allowed_states:
        raise JobConflictError(
            f"Job {job_id} cannot be submitted from state {state!r}"
        )

    output_errors = validate_output_against_job(config, job, output)
    if output_errors:
        raise ResultValidationError(
            f"Output for job {job_id} does not match {job['output_schema']}",
            errors=output_errors,
        )

    result: dict[str, Any] = {
        "job_id": job_id,
        "schema": "result.v1",
        "runner": clean_runner,
        "model": clean_model,
        "produced_at": produced_at or utc_now_iso(),
        "output": output,
        "artifacts": list(artifacts or []),
        "cost": {"npr": float(cost_npr)},
        "notes": notes,
        "claims": compute_claims(config, job, output),
    }
    try:
        validate_with_schema(
            result, config.data_dir / "schemas" / "result.v1.json"
        )
    except SchemaValidationError as exc:
        raise ResultValidationError(
            f"Result for job {job_id} does not match result.v1.json: {exc}",
            errors=exc.errors,
        ) from exc

    res_path = result_file_path(config, job_id)
    atomic_write_json(res_path, result)
    update_result_if_indexed(config, result, result_rel_path(job_id))

    updated_job = dict(job)
    updated_job["status"] = "done"

    git_repo = _resolve_git(config, git)
    persist_job(
        config,
        updated_job,
        old_path=old_path,
        extra_paths=[res_path],
        message=f"result {job_id}",
        git=git_repo,
        commit=True,
        push=False,
    )

    if push and _has_origin(git_repo):
        assert git_repo is not None
        try:
            git_repo.push()
        except GitError as exc:
            raise JobPushError(f"Could not push result for {job_id}: {exc}") from exc

    return updated_job, result


def fail_job(
    config: Config,
    job_id: str,
    error: str,
    *,
    git: GitRepo | None = None,
    push: bool = False,
) -> dict[str, Any]:
    """Move a job to jobs/failed/ with an error message."""
    clean_error = (error or "").strip()
    if not clean_error:
        raise JobValidationError("error message must be non-empty")

    job, state, old_path = load_job(config, job_id)
    if state not in ("open", "claimed"):
        raise JobConflictError(
            f"Job {job_id} cannot be failed from state {state!r}"
        )

    updated = dict(job)
    updated["status"] = "failed"
    updated["error"] = clean_error

    git_repo = _resolve_git(config, git)
    persist_job(
        config,
        updated,
        old_path=old_path,
        message=f"fail {job_id}",
        git=git_repo,
        commit=True,
        push=False,
    )
    if push and _has_origin(git_repo):
        assert git_repo is not None
        try:
            git_repo.push()
        except GitError as exc:
            raise JobPushError(f"Could not push failed job {job_id}: {exc}") from exc
    return updated


def reopen_job(
    config: Config,
    job_id: str,
    *,
    reason: str | None = None,
    git: GitRepo | None = None,
    push: bool = False,
) -> dict[str, Any]:
    """Move a claimed, failed, or done job back to jobs/open/."""
    job, state, old_path = load_job(config, job_id)
    if state == "open":
        return job

    updated = dict(job)
    updated["status"] = "open"
    updated["claim"] = None
    updated.pop("error", None)

    msg = f"reopen {job_id}"
    if reason and reason.strip():
        msg = f"reopen {job_id}: {reason.strip()}"

    git_repo = _resolve_git(config, git)
    persist_job(
        config,
        updated,
        old_path=old_path,
        message=msg,
        git=git_repo,
        commit=True,
        push=False,
    )
    if push and _has_origin(git_repo):
        assert git_repo is not None
        try:
            git_repo.push()
        except GitError as exc:
            raise JobPushError(f"Could not push reopened job {job_id}: {exc}") from exc
    return updated


def release_stale_claims(
    config: Config,
    max_age_hours: float = 6.0,
    *,
    now: datetime | None = None,
    git: GitRepo | None = None,
    push: bool = False,
) -> list[dict[str, Any]]:
    """Return claimed jobs older than ``max_age_hours`` back to open."""
    if max_age_hours <= 0:
        raise JobValidationError("max_age_hours must be positive")
    reference = now.astimezone(timezone.utc) if now else datetime.now(timezone.utc)
    cutoff = reference - timedelta(hours=max_age_hours)

    released: list[dict[str, Any]] = []
    for job in list_jobs(config):
        if job["status"] != "claimed":
            continue
        claim = job.get("claim")
        if not isinstance(claim, dict) or not claim.get("at"):
            continue
        claimed_at = _parse_iso(str(claim["at"]))
        if claimed_at <= cutoff:
            released.append(
                reopen_job(
                    config,
                    job["id"],
                    reason=f"stale claim > {max_age_hours:g}h",
                    git=git,
                    push=push,
                )
            )
    return released


__all__ = [
    "claim_job",
    "fail_job",
    "release_stale_claims",
    "reopen_job",
    "submit_job",
    "validate_output_against_job",
]
