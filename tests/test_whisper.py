from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER_DIR = ROOT / "runner"
if str(RUNNER_DIR) not in sys.path:
    sys.path.insert(0, str(RUNNER_DIR))

from nepatrix_runner.whisper import (  # noqa: E402
    load_whisper_model,
    transcribe_audio,
)


class _FakeModel:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def transcribe(self, audio: str, **kwargs):
        self.calls.append((audio, kwargs))
        segments = [
            SimpleNamespace(start=-0.2, end=1.23456, text="  नमस्ते।  "),
            SimpleNamespace(start=1.5, end=2.0, text="   "),
            SimpleNamespace(start=2.1, end=3.4567, text="आजको कथा।"),
        ]
        return iter(segments), SimpleNamespace(language="ne")


def test_load_whisper_model_uses_injected_loader():
    captured = {}

    def loader(size, **kwargs):
        captured["size"] = size
        captured["kwargs"] = kwargs
        return "model-object"

    model = load_whisper_model(
        "large-v3",
        device="cuda",
        compute_type="float16",
        download_root="/tmp/models",
        model_loader=loader,
    )
    assert model == "model-object"
    assert captured == {
        "size": "large-v3",
        "kwargs": {
            "device": "cuda",
            "compute_type": "float16",
            "download_root": "/tmp/models",
        },
    }
    with pytest.raises(ValueError):
        load_whisper_model("  ", model_loader=loader)


def test_load_whisper_model_reports_missing_optional_dependency(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "faster_whisper":
            raise ImportError("simulated missing faster-whisper")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(RuntimeError, match="faster-whisper is not installed"):
        load_whisper_model()


def test_transcribe_audio_builds_transcript_segments():
    model = _FakeModel()
    output = transcribe_audio(
        Path("narration.wav"),
        model=model,
        language="ne",
        initial_prompt="  ममो पसल  ",
    )

    assert len(model.calls) == 1
    audio, kwargs = model.calls[0]
    assert audio == "narration.wav"
    assert kwargs == {
        "beam_size": 5,
        "vad_filter": True,
        "language": "ne",
        "initial_prompt": "ममो पसल",
    }
    assert output == {
        "language": "ne",
        "segments": [
            {
                "id": "seg_001",
                "start": 0.0,
                "end": 1.235,
                "text": "नमस्ते।",
                "speaker": None,
                "corrected": False,
            },
            {
                "id": "seg_002",
                "start": 2.1,
                "end": 3.457,
                "text": "आजको कथा।",
                "speaker": None,
                "corrected": False,
            },
        ],
    }


def test_transcribe_audio_rejects_invalid_segment_timing():
    class BadModel:
        def transcribe(self, audio: str, **kwargs):
            return iter([SimpleNamespace(start=2.0, end=2.0, text="oops")]), SimpleNamespace(
                language="ne"
            )

    with pytest.raises(ValueError, match="invalid segment timing"):
        transcribe_audio("x.wav", model=BadModel())
