"""Standalone Nepatrix job runner package (design §8.2)."""

from .runner import (
    Runner,
    RunnerError,
    RunnerValidationError,
    RunMode,
    VALID_RUN_MODES,
    validate_output,
)

__all__ = [
    "RunMode",
    "Runner",
    "RunnerError",
    "RunnerValidationError",
    "VALID_RUN_MODES",
    "validate_output",
]
