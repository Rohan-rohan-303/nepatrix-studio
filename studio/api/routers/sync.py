"""Manual git pull/reindex/push endpoint."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from ...sync import engine
from ..deps import AppState, get_state

router = APIRouter(tags=["sync"])


@router.post("/api/sync")
def sync_now(state: AppState = Depends(get_state)) -> dict[str, Any]:
    config = state.config()
    try:
        result = engine.sync_data(config)
    except engine.SyncError as exc:
        message = str(exc)
        lower = message.lower()
        if "conflict" in lower:
            status_code = 409
        elif "not a git repository" in lower:
            status_code = 400
        else:
            status_code = 502
        state.broker.publish("sync.failed", {"ok": False, "error": message})
        raise HTTPException(status_code=status_code, detail=message) from exc
    data = asdict(result)
    payload = {"synced": True, **data}
    state.broker.publish("sync.completed", {"ok": True, **data})
    return payload
