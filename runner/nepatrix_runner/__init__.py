"""Standalone Nepatrix job runner package (design §8.2)."""

from .runner import (
    Runner,
    RunnerError,
    RunnerValidationError,
    RunMode,
    VALID_RUN_MODES,
    validate_output,
)

from .whisper import (
    WhisperSetupError,
    load_whisper_model,
    transcribe_audio,
)

__all__ = [
    "RunMode",
    "Runner",
    "RunnerError",
    "RunnerValidationError",
    "VALID_RUN_MODES",
    "WhisperSetupError",
    "load_whisper_model",
    "transcribe_audio",
    "validate_output",
]
