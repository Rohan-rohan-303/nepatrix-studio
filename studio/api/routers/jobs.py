"""Jobs and results endpoints (design §7, §8.3, §11)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse

from ...jobs import (
    JobError,
    accept_result,
    claim_job,
    compute_result_diff,
    create_job,
    fail_job,
    import_result_text,
    list_jobs,
    load_job,
    load_result,
    reject_result,
    render_context_pack,
    reopen_job,
    submit_job,
    update_claim_verified,
)
from ...jobs.errors import ResultNotFoundError
from ..deps import AppState, get_state
from ..schemas import (
    ClaimUpdateRequest,
    JobClaimRequest,
    JobCreate,
    JobFailRequest,
    JobImportResultRequest,
    JobReopenRequest,
    JobSubmitRequest,
    ResultAcceptRequest,
    ResultRejectRequest,
)

router = APIRouter(prefix="/api", tags=["jobs"])


def _raise_job_http(exc: JobError) -> None:
    if exc.errors is not None:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"message": str(exc), "errors": exc.errors},
        ) from exc
    if exc.code:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"message": str(exc), "code": exc.code},
        ) from exc
    raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/jobs")
def get_jobs(
    state: str | None = Query(None),
    type: str | None = Query(None),
    story: str | None = Query(None),
    runner: str | None = Query(None),
    app_state: AppState = Depends(get_state),
) -> list[dict[str, Any]]:
    config = app_state.config()
    try:
        items = list_jobs(config)
    except JobError as exc:
        _raise_job_http(exc)

    if state:
        items = [job for job in items if job.get("status") == state]
    if type:
        items = [job for job in items if job.get("type") == type]
    if story:
        normalized = story if story.startswith("stories/") else f"stories/{story}"
        items = [job for job in items if job.get("story") == normalized]
    if runner:
        items = [
            job
            for job in items
            if isinstance(job.get("claim"), dict)
            and job["claim"].get("runner") == runner
        ]
    return items


@router.post("/jobs", status_code=201)
def post_job(
    body: JobCreate,
    app_state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = app_state.config()
    hf = None
    try:
        if any(item.kind == "blob" for item in (body.inputs or [])):
            hf = app_state.hf()
        job = create_job(
            config,
            job_type=body.type,
            story=body.story,
            inputs=body.inputs,
            prompt=body.prompt,
            params=body.params,
            output_schema=body.output_schema,
            constraints=body.constraints,
            hf=hf,
        )
    except JobError as exc:
        _raise_job_http(exc)

    app_state.broker.publish("job.created", {"id": job["id"], "type": job["type"], "story": job["story"]})
    return job


@router.get("/jobs/{job_id}")
def get_job(
    job_id: str,
    app_state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = app_state.config()
    try:
        job, _state, _path = load_job(config, job_id)
    except JobError as exc:
        _raise_job_http(exc)

    result = None
    diff = None
    try:
        result, _res_path = load_result(config, job_id)
        diff = compute_result_diff(config, job_id)
    except ResultNotFoundError:
        pass
    except JobError:
        pass
    return {"job": job, "result": result, "diff": diff}


@router.post("/jobs/{job_id}/claim")
def post_claim_job(
    job_id: str,
    body: JobClaimRequest,
    app_state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = app_state.config()
    try:
        job = claim_job(config, job_id, body.runner, push=body.push)
    except JobError as exc:
        _raise_job_http(exc)
    app_state.broker.publish("job.claimed", {"id": job["id"], "runner": body.runner})
    return job


@router.post("/jobs/{job_id}/submit")
def post_submit_job(
    job_id: str,
    body: JobSubmitRequest,
    app_state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = app_state.config()
    try:
        job, result = submit_job(
            config,
            job_id,
            runner=body.runner,
            model=body.model,
            output=body.output,
            artifacts=[item.model_dump() for item in body.artifacts],
            cost_npr=body.cost_npr,
            notes=body.notes,
            push=body.push,
        )
    except JobError as exc:
        _raise_job_http(exc)
    app_state.broker.publish("job.submitted", {"id": job["id"], "runner": body.runner, "model": body.model})
    return {"job": job, "result": result}


@router.post("/jobs/{job_id}/fail")
def post_fail_job(
    job_id: str,
    body: JobFailRequest,
    app_state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = app_state.config()
    try:
        job = fail_job(config, job_id, body.error, push=body.push)
    except JobError as exc:
        _raise_job_http(exc)
    app_state.broker.publish("job.failed", {"id": job["id"], "error": body.error})
    return job


@router.post("/jobs/{job_id}/reopen")
def post_reopen_job(
    job_id: str,
    body: JobReopenRequest | None = None,
    app_state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = app_state.config()
    reason = body.reason if body else None
    push = body.push if body else False
    try:
        job = reopen_job(config, job_id, reason=reason, push=push)
    except JobError as exc:
        _raise_job_http(exc)
    app_state.broker.publish("job.reopened", {"id": job["id"], "reason": reason})
    return job


@router.get("/jobs/{job_id}/context-pack")
def get_context_pack(
    job_id: str,
    confirm_confidential: bool = Query(False),
    app_state: AppState = Depends(get_state),
) -> PlainTextResponse:
    config = app_state.config()
    try:
        markdown = render_context_pack(
            config, job_id, confirm_confidential=confirm_confidential
        )
    except JobError as exc:
        _raise_job_http(exc)
    return PlainTextResponse(content=markdown, media_type="text/markdown; charset=utf-8")


@router.post("/jobs/{job_id}/import-result")
def post_import_result(
    job_id: str,
    body: JobImportResultRequest,
    app_state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = app_state.config()
    try:
        job, result, valid = import_result_text(
            config,
            job_id,
            body.text,
            model=body.model,
            runner=body.runner,
            notes=body.notes,
        )
    except JobError as exc:
        _raise_job_http(exc)
    app_state.broker.publish(
        "result.imported",
        {"job_id": job_id, "schema_valid": valid, "model": body.model},
    )
    return {"job": job, "result": result, "schema_valid": valid}


@router.get("/results/{job_id}")
def get_result(
    job_id: str,
    app_state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = app_state.config()
    try:
        result, _res_path = load_result(config, job_id)
    except JobError as exc:
        _raise_job_http(exc)
    return result


@router.get("/results/{job_id}/diff")
def get_result_diff(
    job_id: str,
    app_state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = app_state.config()
    try:
        return compute_result_diff(config, job_id)
    except JobError as exc:
        _raise_job_http(exc)


@router.post("/results/{job_id}/accept")
def post_accept_result(
    job_id: str,
    body: ResultAcceptRequest | None = None,
    app_state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = app_state.config()
    edited = body.output if body else None
    try:
        result, accepted_path = accept_result(config, job_id, edited_output=edited)
    except JobError as exc:
        _raise_job_http(exc)
    app_state.broker.publish(
        "result.accepted",
        {"job_id": job_id, "accepted_path": accepted_path},
    )
    return {"result": result, "accepted_path": accepted_path}


@router.post("/results/{job_id}/reject")
def post_reject_result(
    job_id: str,
    body: ResultRejectRequest,
    app_state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = app_state.config()
    try:
        result, reopened_job = reject_result(
            config, job_id, reason=body.reason, reopen=body.reopen
        )
    except JobError as exc:
        _raise_job_http(exc)
    app_state.broker.publish(
        "result.rejected",
        {"job_id": job_id, "reason": body.reason, "reopened": reopened_job is not None},
    )
    return {"result": result, "job": reopened_job}


@router.post("/results/{job_id}/claims/{claim_id}")
def post_update_claim(
    job_id: str,
    claim_id: str,
    body: ClaimUpdateRequest,
    app_state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = app_state.config()
    try:
        result = update_claim_verified(
            config, job_id, claim_id, verified=body.verified
        )
    except JobError as exc:
        _raise_job_http(exc)
    unverified = sum(
        1 for item in result.get("claims", []) if item.get("status") == "unverified"
    )
    app_state.broker.publish(
        "result.claims_updated",
        {
            "job_id": job_id,
            "claim_id": claim_id,
            "verified": body.verified,
            "unverified_count": unverified,
        },
    )
    return {"result": result}
