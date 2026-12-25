"""Result review: schema check, diff preview, accept/reject (design §7.4)."""

from __future__ import annotations

import difflib
import json
from pathlib import Path
from typing import Any

from ..core.config import Config
from ..core.files import atomic_write_json, read_json, utc_now_iso
from ..core.index import update_result_if_indexed
from ..core.schemas import SchemaValidationError, validate_with_schema
from ..core.scripts import (
    FILENAME_RE as SCRIPT_FILENAME_RE,
    count_words,
    diff_scripts,
    estimate_duration,
    version_label,
)
from ..sync.git import GitRepo
from .claims import compute_claims
from .errors import (
    JobValidationError,
    ResultConflictError,
    ResultNotFoundError,
    ResultValidationError,
)
from .lifecycle import reopen_job, validate_output_against_job
from .repository import load_job, read_result_file, result_file_path, result_rel_path


def load_result(config: Config, job_id: str) -> tuple[dict[str, Any], Path]:
    path = result_file_path(config, job_id)
    if not path.is_file():
        raise ResultNotFoundError(f"Result not found for job: {job_id}")
    result = read_result_file(config, path)
    if result["job_id"] != job_id:
        raise JobValidationError(
            f"Result job_id mismatch: {result['job_id']} != {job_id}"
        )
    return result, path


def _latest_script(config: Config, story_ref: str | None) -> tuple[str | None, dict[str, Any] | None]:
    if not story_ref or not story_ref.startswith("stories/"):
        return None, None
    slug = story_ref.split("/", 1)[1]
    scripts_dir = config.data_dir / "stories" / slug / "scripts"
    if not scripts_dir.is_dir():
        return None, None
    best_num = 0
    best_path: Path | None = None
    for path in scripts_dir.glob("script.v*.json"):
        match = SCRIPT_FILENAME_RE.match(path.name)
        if not match:
            continue
        num = int(match.group(1))
        if num > best_num:
            best_num = num
            best_path = path
    if best_path is None:
        return None, None
    return version_label(best_num), read_json(best_path)


def _next_script_path(config: Config, slug: str) -> tuple[int, Path]:
    scripts_dir = config.data_dir / "stories" / slug / "scripts"
    max_num = 0
    if scripts_dir.is_dir():
        for path in scripts_dir.glob("script.v*.json"):
            match = SCRIPT_FILENAME_RE.match(path.name)
            if match:
                max_num = max(max_num, int(match.group(1)))
    next_num = max_num + 1
    return next_num, scripts_dir / f"script.v{next_num}.json"


def _is_script_job(job: dict[str, Any]) -> bool:
    schema = str(job.get("output_schema") or "")
    return schema.endswith("/script.v1.json") or schema == "script.v1.json"


def _json_diff(a_label: str, b_label: str, a_obj: Any, b_obj: Any) -> dict[str, Any]:
    a_lines = json.dumps(a_obj, ensure_ascii=False, indent=2).splitlines() if a_obj is not None else []
    b_lines = json.dumps(b_obj, ensure_ascii=False, indent=2).splitlines()
    raw = list(
        difflib.unified_diff(
            a_lines,
            b_lines,
            fromfile=a_label,
            tofile=b_label,
            lineterm="",
        )
    )
    lines: list[dict[str, str]] = []
    for line in raw:
        if line.startswith(("+++", "---", "@@")):
            kind, text = "meta", line
        elif line.startswith("+"):
            kind, text = "add", line[1:]
        elif line.startswith("-"):
            kind, text = "remove", line[1:]
        elif line.startswith(" "):
            kind, text = "equal", line[1:]
        else:
            kind, text = "meta", line
        lines.append({"kind": kind, "text": text})
    return {"a": a_label, "b": b_label, "unified": "\n".join(raw), "lines": lines}


def compute_result_diff(
    config: Config, job_id: str
) -> dict[str, Any]:
    """Compute a human-readable diff between current story content and a result."""
    job, _state, _path = load_job(config, job_id)
    result, _res_path = load_result(config, job_id)
    output = result["output"]

    if (
        _is_script_job(job)
        and isinstance(output, dict)
        and not validate_output_against_job(config, job, output)
    ):
        prev_label, prev_script = _latest_script(config, job.get("story"))
        if prev_script is not None and prev_label is not None:
            return diff_scripts(prev_label, "proposed", prev_script, output)
        return _json_diff("none", "proposed", None, output)

    # Invalid outputs are shown as a JSON diff instead of crashing script diffing.
    return _json_diff("none", "proposed", None, output)


def accept_result(
    config: Config,
    job_id: str,
    *,
    edited_output: Any = None,
    git: GitRepo | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Accept a job result (optionally edited) and write the next version file.

    Returns ``(updated_result, accepted_rel_path)``.
    """
    job, _state, _path = load_job(config, job_id)
    result, res_path = load_result(config, job_id)

    review = result.get("review") or {}
    if isinstance(review, dict) and review.get("status") == "accepted":
        raise ResultConflictError(f"Result for job {job_id} is already accepted")

    candidate = result["output"] if edited_output is None else edited_output
    errors = validate_output_against_job(config, job, candidate)
    if errors:
        now = utc_now_iso()
        updated = dict(result)
        if edited_output is not None:
            updated["output"] = candidate
        updated["review"] = {
            "status": "rejected:schema",
            "reason": "Output failed schema validation on accept",
            "errors": errors,
            "reviewed_at": now,
            "accepted_path": None,
        }
        atomic_write_json(res_path, updated)
        update_result_if_indexed(config, updated, result_rel_path(job_id))
        raise ResultValidationError(
            f"Cannot accept result for {job_id}: output failed {job['output_schema']}",
            errors=errors,
        )

    accepted_rel: str | None = None
    extra_paths: list[Path] = []
    story_ref = job.get("story")

    if _is_script_job(job):
        if not isinstance(story_ref, str) or not story_ref.startswith("stories/"):
            raise ResultValidationError(
                f"Cannot accept script result for {job_id}: job has no valid story reference"
            )
        slug = story_ref.split("/", 1)[1]
        if not slug or "/" in slug or "\\" in slug or not (config.data_dir / "stories" / slug / "story.json").is_file():
            raise ResultValidationError(
                f"Cannot accept script result for {job_id}: story not found ({story_ref})"
            )
        _next_num, script_path = _next_script_path(config, slug)
        script_doc = dict(candidate)
        script_doc["based_on"] = job_id
        if "word_count" not in script_doc or edited_output is not None:
            wc = count_words(str(script_doc.get("text", "")))
            script_doc["word_count"] = wc
            script_doc["est_duration"] = estimate_duration(wc)
        try:
            validate_with_schema(
                script_doc, config.data_dir / "schemas" / "script.v1.json"
            )
        except SchemaValidationError as exc:
            raise ResultValidationError(
                f"Script output failed script.v1.json: {exc}", errors=exc.errors
            ) from exc
        atomic_write_json(script_path, script_doc)
        accepted_rel = script_path.relative_to(config.data_dir).as_posix()
        extra_paths.append(script_path)

    now = utc_now_iso()
    updated_result = dict(result)
    if edited_output is not None:
        updated_result["output"] = candidate
    if edited_output is not None or "claims" not in result:
        updated_result["claims"] = compute_claims(
            config, job, candidate, existing=result.get("claims")
        )
    updated_result["review"] = {
        "status": "accepted",
        "reason": None,
        "reviewed_at": now,
        "accepted_path": accepted_rel,
    }
    atomic_write_json(res_path, updated_result)
    update_result_if_indexed(config, updated_result, result_rel_path(job_id))

    repo = git if git is not None else GitRepo(config.data_dir)
    if repo.is_repo():
        repo.commit_paths([res_path, *extra_paths], f"accept {job_id}")

    return updated_result, accepted_rel


def reject_result(
    config: Config,
    job_id: str,
    *,
    reason: str,
    reopen: bool = False,
    git: GitRepo | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Reject a result with a required reason and optionally reopen the job."""
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise JobValidationError("A non-empty reason is required to reject a result")

    result, res_path = load_result(config, job_id)
    review = result.get("review") or {}
    if isinstance(review, dict) and review.get("status") == "accepted":
        raise ResultConflictError(
            f"Result for job {job_id} is already accepted and cannot be rejected"
        )
    now = utc_now_iso()
    updated_result = dict(result)
    updated_result["review"] = {
        "status": "rejected",
        "reason": clean_reason,
        "reviewed_at": now,
        "accepted_path": None,
    }
    atomic_write_json(res_path, updated_result)
    update_result_if_indexed(config, updated_result, result_rel_path(job_id))

    repo = git if git is not None else GitRepo(config.data_dir)
    if repo.is_repo():
        repo.commit_paths([res_path], f"reject {job_id}: {clean_reason}")

    reopened_job: dict[str, Any] | None = None
    if reopen:
        reopened_job = reopen_job(config, job_id, reason=clean_reason, git=repo)

    return updated_result, reopened_job


def update_claim_verified(
    config: Config,
    job_id: str,
    claim_id: str,
    *,
    verified: bool,
    git: GitRepo | None = None,
) -> dict[str, Any]:
    """Mark one factual claim in a stored result as checked or unchecked."""
    result, res_path = load_result(config, job_id)
    claims = [dict(item) for item in (result.get("claims") or [])]
    target: dict[str, Any] | None = None
    for item in claims:
        if item.get("id") == claim_id:
            target = item
            break
    if target is None:
        raise ResultNotFoundError(
            f"Claim not found in result for job {job_id}: {claim_id}"
        )

    target["status"] = "verified" if verified else "unverified"
    if verified:
        target["verified_at"] = utc_now_iso()
    else:
        target.pop("verified_at", None)

    updated = dict(result)
    updated["claims"] = claims
    try:
        validate_with_schema(
            updated, config.data_dir / "schemas" / "result.v1.json"
        )
    except SchemaValidationError as exc:
        raise ResultValidationError(
            f"Result for job {job_id} does not match result.v1.json: {exc}",
            errors=exc.errors,
        ) from exc

    atomic_write_json(res_path, updated)
    update_result_if_indexed(config, updated, result_rel_path(job_id))

    repo = git if git is not None else GitRepo(config.data_dir)
    if repo.is_repo():
        repo.commit_paths(
            [res_path],
            f"claims {job_id}: {claim_id} {'verified' if verified else 'unverified'}",
        )
    return updated


__all__ = [
    "accept_result",
    "compute_result_diff",
    "load_result",
    "reject_result",
    "update_claim_verified",
]
