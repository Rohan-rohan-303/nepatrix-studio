"""Story workflow rules and gate checks (design §5.2).

Gate flags live in ``story.json`` under ``gates``. The v1 gate keys are:
- ``facts_verified``: required to move into ``SCRIPTING``
- ``script_approved``: required to move into ``RECORDING``
- ``publish_review``: required to move into ``READY``

Moving to ``KILLED`` is allowed from any state but requires a non-empty reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

STATUSES: tuple[str, ...] = (
    "IDEA",
    "SHORTLISTED",
    "RESEARCHING",
    "SCRIPTING",
    "RECORDING",
    "ASSEMBLY",
    "EDITING",
    "READY",
    "PUBLISHED",
    "ARCHIVED",
    "KILLED",
)

GATE_REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "SCRIPTING": ("facts_verified",),
    "RECORDING": ("script_approved",),
    "READY": ("publish_review",),
}


@dataclass(frozen=True)
class GateDecision:
    allowed: bool
    reasons: tuple[str, ...] = ()


def check_move(
    story: dict[str, Any],
    target_status: str,
    *,
    reason: str | None = None,
) -> GateDecision:
    """Return whether a story may move to target_status, with blocking reasons."""
    if target_status not in STATUSES:
        return GateDecision(False, (f"Unknown story status: {target_status}",))

    if target_status == "KILLED":
        text = (reason or "").strip()
        if not text:
            return GateDecision(False, ("Moving to KILLED requires a non-empty reason",))
        return GateDecision(True)

    gates = story.get("gates") or {}
    reasons: list[str] = []
    for gate in GATE_REQUIREMENTS.get(target_status, ()):
        if gates.get(gate) is not True:
            reasons.append(
                f"Gate '{gate}' must be true before moving to {target_status}"
            )
    return GateDecision(not reasons, tuple(reasons))
