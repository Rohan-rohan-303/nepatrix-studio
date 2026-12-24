"""Storage status and sync mutation endpoints (design §9)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from ...sync import engine
from ..deps import AppState, get_state
from ..schemas import StorageRequest

router = APIRouter(prefix="/api/storage", tags=["storage"])


def _resolve_request_entries(
    config, body: StorageRequest
) -> list[dict[str, Any]]:
    targets: list[str] = []
    if body.paths:
        targets.extend(body.paths)
    if body.story:
        targets.append(body.story)
    if not targets:
        raise HTTPException(
            status_code=422, detail="Provide at least one of 'paths' or 'story'"
        )

    by_sha: dict[str, dict[str, Any]] = {}
    for target in targets:
        try:
            entries = engine.resolve_entries(config, target)
        except engine.SyncError as exc:
            message = str(exc)
            if "No manifest entries match target" in message:
                raise HTTPException(status_code=404, detail=message) from exc
            raise HTTPException(status_code=400, detail=message) from exc
        for entry in entries:
            by_sha.setdefault(entry["sha256"], entry)
    return list(by_sha.values())


def _sync_error(exc: engine.SyncError) -> HTTPException:
    message = str(exc)
    lower = message.lower()
    if "no manifest entries match target" in lower:
        return HTTPException(status_code=404, detail=message)
    if "refusing to offload" in lower or "already locked" in lower:
        return HTTPException(status_code=409, detail=message)
    if "offload aborted" in lower:
        return HTTPException(status_code=409, detail=message)
    if (
        "hf upload failed" in lower
        or "hf verification failed" in lower
        or "hf remote verification failed" in lower
        or "hugging face client is required" in lower
        or "verification failed" in lower
    ):
        return HTTPException(status_code=502, detail=message)
    return HTTPException(status_code=400, detail=message)


def _entry_paths(entries: list[dict[str, Any]]) -> list[str]:
    return [entry["path"] for entry in entries]


def _failed_response(
    operation: str,
    paths: list[str],
    data: dict[str, Any],
    state: AppState,
) -> None:
    failed = data.get("failed") or {}
    if not failed:
        return
    state.broker.publish(
        "storage." + operation,
        {
            "operation": operation,
            "ok": False,
            "paths": paths,
            "result": data,
        },
    )
    raise HTTPException(
        status_code=409,
        detail={
            "message": f"Storage operation '{operation}' completed with failures",
            "operation": operation,
            "paths": paths,
            "result": data,
        },
    )


def _emit_success(
    operation: str,
    paths: list[str],
    data: dict[str, Any],
    state: AppState,
) -> dict[str, Any]:
    payload = {"operation": operation, "paths": paths, **data}
    state.broker.publish(
        "storage." + operation,
        {"operation": operation, "ok": True, "paths": paths, "result": data},
    )
    return payload


@router.get("/status")
def storage_status(state: AppState = Depends(get_state)) -> dict[str, Any]:
    return engine.status_report(state.config())


@router.post("/push")
def storage_push(
    body: StorageRequest, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    config = state.config()
    entries = _resolve_request_entries(config, body)
    paths = _entry_paths(entries)
    try:
        result = engine.push_entries(config, entries, state.hf())
    except engine.SyncError as exc:
        state.broker.publish(
            "storage.push", {"operation": "push", "ok": False, "paths": paths, "error": str(exc)}
        )
        raise _sync_error(exc) from exc
    data = asdict(result)
    _failed_response("push", paths, data, state)
    return _emit_success("push", paths, data, state)


@router.post("/pull")
def storage_pull(
    body: StorageRequest, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    config = state.config()
    entries = _resolve_request_entries(config, body)
    paths = _entry_paths(entries)
    try:
        result = engine.pull_entries(config, entries, state.hf())
    except engine.SyncError as exc:
        state.broker.publish(
            "storage.pull", {"operation": "pull", "ok": False, "paths": paths, "error": str(exc)}
        )
        raise _sync_error(exc) from exc
    data = asdict(result)
    _failed_response("pull", paths, data, state)
    return _emit_success("pull", paths, data, state)


@router.post("/offload")
def storage_offload(
    body: StorageRequest, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    config = state.config()
    entries = _resolve_request_entries(config, body)
    paths = _entry_paths(entries)
    try:
        result = engine.offload_entries(config, entries, state.hf())
    except engine.SyncError as exc:
        state.broker.publish(
            "storage.offload",
            {"operation": "offload", "ok": False, "paths": paths, "error": str(exc)},
        )
        raise _sync_error(exc) from exc
    data = asdict(result)
    _failed_response("offload", paths, data, state)
    return _emit_success("offload", paths, data, state)


def _run_mutation(
    operation: str,
    body: StorageRequest,
    state: AppState,
) -> dict[str, Any]:
    config = state.config()
    entries = _resolve_request_entries(config, body)
    paths = _entry_paths(entries)
    try:
        if operation == "pin":
            result = engine.pin_entries(config, entries, True)
        elif operation == "unpin":
            result = engine.pin_entries(config, entries, False)
        elif operation == "lock":
            result = engine.lock_entries(config, entries, True, owner=body.owner)
        elif operation == "unlock":
            result = engine.lock_entries(config, entries, False, owner=body.owner)
        else:  # pragma: no cover - internal misuse
            raise HTTPException(status_code=404, detail="Unknown storage operation")
    except engine.SyncError as exc:
        state.broker.publish(
            "storage." + operation,
            {"operation": operation, "ok": False, "paths": paths, "error": str(exc)},
        )
        raise _sync_error(exc) from exc
    return _emit_success(operation, paths, asdict(result), state)


@router.post("/pin")
def storage_pin(
    body: StorageRequest, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    return _run_mutation("pin", body, state)


@router.post("/unpin")
def storage_unpin(
    body: StorageRequest, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    return _run_mutation("unpin", body, state)


@router.post("/lock")
def storage_lock(
    body: StorageRequest, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    return _run_mutation("lock", body, state)


@router.post("/unlock")
def storage_unlock(
    body: StorageRequest, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    return _run_mutation("unlock", body, state)
