from __future__ import annotations

import pytest

from studio.core.gates import (
    GATE_REQUIREMENTS,
    STATUSES,
    check_move,
)


def test_statuses_and_gate_requirements_match_workflow():
    assert STATUSES == (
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
    assert GATE_REQUIREMENTS == {
        "SCRIPTING": ("facts_verified",),
        "RECORDING": ("script_approved",),
        "READY": ("publish_review",),
    }


@pytest.mark.parametrize(
    "status", ["IDEA", "SHORTLISTED", "RESEARCHING", "ASSEMBLY", "EDITING", "PUBLISHED", "ARCHIVED"]
)
def test_ungated_statuses_are_allowed(status):
    decision = check_move({"gates": {}}, status)
    assert decision.allowed is True
    assert decision.reasons == ()


@pytest.mark.parametrize(
    "target, gate",
    [
        ("SCRIPTING", "facts_verified"),
        ("RECORDING", "script_approved"),
        ("READY", "publish_review"),
    ],
)
def test_gated_status_requires_strict_true_flag(target, gate):
    for gates in ({}, {gate: False}, {gate: 1}, {gate: "true"}):
        decision = check_move({"gates": gates}, target)
        assert decision.allowed is False
        assert any(gate in reason for reason in decision.reasons)

    allowed = check_move({"gates": {gate: True}}, target)
    assert allowed.allowed is True
    assert allowed.reasons == ()


def test_unknown_status_is_blocked():
    decision = check_move({"gates": {}}, "UNKNOWN")
    assert decision.allowed is False
    assert "Unknown story status" in decision.reasons[0]


def test_killed_requires_non_empty_reason():
    for reason in (None, "", "   "):
        decision = check_move({"gates": {}}, "KILLED", reason=reason)
        assert decision.allowed is False
        assert "KILLED" in decision.reasons[0]

    decision = check_move({"gates": {}}, "KILLED", reason=" story no longer needed ")
    assert decision.allowed is True


def test_only_target_gate_is_checked():
    # The spec says moving into a gated column is blocked until that gate is true.
    decision = check_move({"gates": {"publish_review": True}}, "READY")
    assert decision.allowed is True
