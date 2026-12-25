"""Optional faster-whisper helpers for ASR jobs (design §8, §14.2).

The default runner install stays lightweight: importing this module does not
require ``faster_whisper``. The dependency and model weights are loaded only
when ``load_whisper_model`` runs (for example in the Kaggle GPU notebook).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable


class WhisperSetupError(RuntimeError):
    """Raised when optional faster-whisper support is unavailable."""


def load_whisper_model(
    model_size: str = "large-v3",
    *,
    device: str = "cuda",
    compute_type: str = "float16",
    download_root: str | None = None,
    model_loader: Callable[..., Any] | None = None,
) -> Any:
    """Load a faster-whisper model (or use an injected loader in tests)."""
    clean_size = (model_size or "").strip()
    if not clean_size:
        raise ValueError("model_size must be non-empty")
    kwargs: dict[str, Any] = {"device": device, "compute_type": compute_type}
    if download_root:
        kwargs["download_root"] = download_root
    if model_loader is not None:
        return model_loader(clean_size, **kwargs)
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise WhisperSetupError(
            "faster-whisper is not installed. Run: pip install faster-whisper"
        ) from exc
    return WhisperModel(clean_size, **kwargs)


def transcribe_audio(
    wav_path: Path | str,
    *,
    model: Any,
    language: str | None = "ne",
    beam_size: int = 5,
    vad_filter: bool = True,
    initial_prompt: str | None = None,
) -> dict[str, Any]:
    """Transcribe one WAV file into a ``transcript.v1``-shaped dictionary."""
    kwargs: dict[str, Any] = {
        "beam_size": beam_size,
        "vad_filter": vad_filter,
    }
    if language:
        kwargs["language"] = language
    if initial_prompt and initial_prompt.strip():
        kwargs["initial_prompt"] = initial_prompt.strip()

    raw_segments, info = model.transcribe(str(wav_path), **kwargs)
    segments: list[dict[str, Any]] = []
    for segment in raw_segments:
        text = str(getattr(segment, "text", "")).strip()
        if not text:
            continue
        start = round(max(0.0, float(segment.start)), 3)
        end = round(float(segment.end), 3)
        if end <= start:
            raise ValueError(
                f"ASR returned invalid segment timing: start={start}, end={end}, text={text!r}"
            )
        segments.append(
            {
                "id": f"seg_{len(segments) + 1:03d}",
                "start": start,
                "end": end,
                "text": text,
                "speaker": None,
                "corrected": False,
            }
        )

    detected = getattr(info, "language", None) or language or "ne"
    return {"language": str(detected), "segments": segments}


__all__ = [
    "WhisperSetupError",
    "load_whisper_model",
    "transcribe_audio",
]
