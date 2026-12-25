"""Context-pack export and pasted-result import for chat-only models (design §8.3)."""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath
from typing import Any

from ..core.config import Config
from ..core.files import atomic_write_json, read_json, utc_now_iso
from ..core.index import update_result_if_indexed
from ..core.schemas import SchemaValidationError, validate_with_schema
from ..sync.git import GitRepo
from .claims import compute_claims
from .errors import (
    ConfidentialContentError,
    JobConflictError,
    JobValidationError,
    ResultImportError,
)
from .lifecycle import submit_job, validate_output_against_job
from .repository import load_job, result_file_path, result_rel_path

FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)
PROMPT_PARAM_RE = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")


def _safe_data_path(config: Config, ref: Any, label: str) -> Path:
    if not isinstance(ref, str) or not ref.strip():
        raise JobValidationError(f"{label} must be a non-empty relative path")
    normalized = ref.strip().replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise JobValidationError(f"{label} must be relative: {ref!r}")
    pure = PurePosixPath(normalized)
    if any(part == ".." for part in pure.parts):
        raise JobValidationError(f"{label} must not contain '..': {ref!r}")
    root = config.data_dir.resolve()
    target = (config.data_dir / pure.as_posix()).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise JobValidationError(f"{label} escapes the data repository: {ref!r}") from exc
    return target


def _story_is_confidential(config: Config, job: dict[str, Any]) -> bool:
    story_ref = job.get("story")
    if not isinstance(story_ref, str) or not story_ref.startswith("stories/"):
        return False
    slug = story_ref.split("/", 1)[1]
    if not slug or "/" in slug or "\\" in slug:
        return False
    story_path = config.data_dir / "stories" / slug / "story.json"
    if not story_path.is_file():
        return False
    try:
        doc = read_json(story_path)
    except (OSError, ValueError) as exc:
        raise JobValidationError(
            f"Could not check confidentiality for story {slug}: {exc}"
        ) from exc
    return isinstance(doc, dict) and doc.get("confidential") is True


def _render_prompt(text: str, params: dict[str, Any]) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in params:
            return match.group(0)
        value = params[key]
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)

    return PROMPT_PARAM_RE.sub(replace, text)


def render_context_pack(
    config: Config, job_id: str, *, confirm_confidential: bool = False
) -> str:
    """Render a single markdown block ready to paste into a free frontier chat model."""
    job, _state, _path = load_job(config, job_id)
    if not confirm_confidential and _story_is_confidential(config, job):
        raise ConfidentialContentError(
            f"Story {job.get('story')} is confidential; confirm before exporting a context pack"
        )
    sections: list[str] = [
        f"# NEPATRIX JOB {job['id']}  (type: {job['type']})",
        "",
        "## Instructions",
    ]

    prompt_rel = job.get("prompt")
    if prompt_rel:
        prompt_path = _safe_data_path(config, prompt_rel, "prompt")
        if prompt_path.is_file():
            sections.append(
                _render_prompt(
                    prompt_path.read_text(encoding="utf-8").strip(),
                    dict(job.get("params") or {}),
                )
            )
        else:
            sections.append(f"(Prompt file missing: `{prompt_rel}`)")
    else:
        sections.append(f"Complete the `{job['type']}` job using only the provided inputs.")

    if job.get("params"):
        sections.extend(
            [
                "",
                "Parameters:",
                "```json",
                json.dumps(job["params"], ensure_ascii=False, indent=2),
                "```",
            ]
        )

    sections.extend(["", "## Inputs"])
    inputs = job.get("inputs") or []
    if not inputs:
        sections.append("(No inputs attached.)")
    else:
        for item in inputs:
            label = item.get("name") or item["ref"]
            if item["kind"] == "text":
                input_path = _safe_data_path(config, item["ref"], f"input {label}")
                sections.append(f"### {label} (`{item['ref']}`)")
                if input_path.is_file():
                    sections.append(input_path.read_text(encoding="utf-8").strip())
                else:
                    sections.append(f"(File missing: `{item['ref']}`)")
                sections.append("")
            else:
                logical = item.get("path") or label
                sections.append(f"- Binary blob `{logical}`: `{item['ref']}`")

    schema_path = _safe_data_path(config, job["output_schema"], "output_schema")
    schema_text = (
        schema_path.read_text(encoding="utf-8").strip()
        if schema_path.is_file()
        else "{}"
    )
    sections.extend(
        [
            "",
            "## Output format",
            "Return ONLY a JSON object valid against this schema:",
            "```json",
            schema_text,
            "```",
            "",
            "## Rules",
            "- Do not invent facts. Put doubts in \"uncertain\".",
            "- Nepali conversational style, English tech terms allowed.",
            f"- Constraints: {json.dumps(job.get('constraints') or {}, ensure_ascii=False)}",
        ]
    )
    return "\n".join(sections).strip() + "\n"


def extract_json_from_text(raw_text: str) -> Any:
    """Extract a JSON object or array from pasted chat output."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ResultImportError("Pasted result text is empty")

    text = raw_text.strip()
    candidates: list[str] = [text]
    for match in FENCED_JSON_RE.finditer(text):
        snippet = match.group(1).strip()
        if snippet:
            candidates.append(snippet)

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, (dict, list)):
            return parsed

    # Fallback: scan for the first balanced JSON object/array inside prose.
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(text):
        if ch not in "{[":
            continue
        try:
            parsed, _end = decoder.raw_decode(text[idx:])
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, (dict, list)):
            return parsed

    raise ResultImportError("Could not find a valid JSON object or array in the pasted text")


def import_result_text(
    config: Config,
    job_id: str,
    raw_text: str,
    *,
    model: str,
    runner: str | None = None,
    notes: str | None = None,
    git: GitRepo | None = None,
    push: bool = False,
) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Import pasted chat model text as ``results/<job_id>.json``.

    Returns ``(job, result, schema_valid)``. When the extracted JSON fails the
    job's ``output_schema``, the result is still recorded with
    ``review.status = "rejected:schema"`` and ``review.errors`` (design §7.4).
    """
    clean_model = (model or "").strip()
    if not clean_model:
        raise JobValidationError("model name is required when importing a result")
    clean_runner = (runner or f"chat:{clean_model}").strip()

    job, state, _path = load_job(config, job_id)
    if state not in ("open", "claimed"):
        raise JobConflictError(
            f"Cannot import result for job {job_id} in state {state!r}"
        )

    parsed_output = extract_json_from_text(raw_text)
    output_errors = validate_output_against_job(config, job, parsed_output)

    if output_errors:
        now = utc_now_iso()
        invalid_result: dict[str, Any] = {
            "job_id": job_id,
            "schema": "result.v1",
            "runner": clean_runner,
            "model": clean_model,
            "produced_at": now,
            "output": parsed_output,
            "artifacts": [],
            "cost": {"npr": 0},
            "notes": notes,
            "claims": compute_claims(config, job, parsed_output),
            "review": {
                "status": "rejected:schema",
                "reason": "Output failed schema validation",
                "errors": output_errors,
                "reviewed_at": now,
                "accepted_path": None,
            },
        }
        try:
            validate_with_schema(
                invalid_result, config.data_dir / "schemas" / "result.v1.json"
            )
        except SchemaValidationError as exc:
            raise ResultImportError(
                f"Could not store invalid result: {exc}", errors=exc.errors
            ) from exc

        res_path = result_file_path(config, job_id)
        atomic_write_json(res_path, invalid_result)
        update_result_if_indexed(config, invalid_result, result_rel_path(job_id))
        repo = git if git is not None else GitRepo(config.data_dir)
        if repo.is_repo():
            repo.commit_paths([res_path], f"result: reject schema {job_id}")
        return job, invalid_result, False

    updated_job, result = submit_job(
        config,
        job_id,
        runner=clean_runner,
        model=clean_model,
        output=parsed_output,
        artifacts=[],
        cost_npr=0.0,
        notes=notes,
        allow_open=True,
        git=git,
        push=push,
    )
    return updated_job, result, True


__all__ = [
    "extract_json_from_text",
    "import_result_text",
    "render_context_pack",
]
