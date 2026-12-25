from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from studio.workers.assembly import (
    DuplicateIdError,
    InvalidRangeError,
    MissingMediaError,
    PreviewRenderError,
    PreviewVerificationError,
    UnsupportedTimebaseError,
    assemble_story,
    build_edit_plan,
    check_timebase,
    find_ffmpeg,
    frame_to_seconds,
    frame_to_timecode,
    render_edl,
    render_missing_shots_md,
    render_preview_mp4,
    render_srt,
    seconds_to_frame,
    seconds_to_srt_timestamp,
    verify_preview_frames,
    write_assembly_outputs,
)


def _sample_transcript() -> dict:
    return {
        "segments": [
            {"id": "s1", "start": 0.0, "end": 2.0, "text": "नमस्ते काठमाडौँ!"},
            {"id": "s2", "start": 2.0, "end": 5.5, "text": "आजको कथा ममो पसलको हो।"},
        ]
    }


def _sample_shotlist() -> dict:
    return {
        "shots": [
            {"id": "sh1", "segment_id": "s1", "asset": "broll/street.mp4", "in_frame": 10, "out_frame": 100, "description": "Street wide"},
            {"id": "sh2", "segment_id": "s2", "asset": "broll/momo.mp4", "in_frame": 0, "out_frame": 200, "description": "Steaming momo"},
        ]
    }


def _sample_assets() -> list[dict]:
    return [
        {"path": "broll/street.mp4", "fps": 30, "r_frame_rate": "30/1", "avg_frame_rate": "30/1", "vfr": False},
        {"path": "broll/momo.mp4", "fps": 30, "r_frame_rate": "30/1", "avg_frame_rate": "30/1", "vfr": False},
    ]


def test_frame_and_timecode_math():
    assert seconds_to_frame(0.0, 30) == 0
    assert seconds_to_frame(1.0, 30) == 30
    assert seconds_to_frame(2.5, 30) == 75
    assert frame_to_seconds(75, 30) == 2.5

    assert frame_to_timecode(0, 30) == "00:00:00:00"
    assert frame_to_timecode(29, 30) == "00:00:00:29"
    assert frame_to_timecode(30, 30) == "00:00:01:00"
    assert frame_to_timecode(3600 * 30 + 61 * 30 + 5, 30) == "01:01:01:05"

    assert seconds_to_srt_timestamp(0.0) == "00:00:00,000"
    assert seconds_to_srt_timestamp(65.432) == "00:01:05,432"

    with pytest.raises(UnsupportedTimebaseError):
        seconds_to_frame(1.0, 29)  # type: ignore[arg-type]
    with pytest.raises(InvalidRangeError):
        seconds_to_frame(-0.5, 30)


def test_build_edit_plan_aligns_picture_to_speech_out_exclusive():
    plan, missing = build_edit_plan(
        _sample_transcript(),
        _sample_shotlist(),
        _sample_assets(),
        fps=30,
        story_slug="momo-ad",
    )
    assert missing == []
    assert plan["out_exclusive"] is True
    assert plan["total_frames"] == 165  # 5.5s * 30
    assert len(plan["clips"]) == 2

    c1, c2 = plan["clips"]
    # Clip 1: 0.0 -> 2.0s = frames [0, 60) duration 60; picture matches speech without stretching.
    assert (c1["rec_in"], c1["rec_out"], c1["duration_frames"]) == (0, 60, 60)
    assert (c1["src_in"], c1["src_out"]) == (10, 70)
    # Clip 2: 2.0 -> 5.5s = frames [60, 165) duration 105; exact contiguity, no off-by-one.
    assert (c2["rec_in"], c2["rec_out"], c2["duration_frames"]) == (60, 165, 105)
    assert (c2["src_in"], c2["src_out"]) == (0, 105)
    assert c1["rec_out"] == c2["rec_in"]


def test_rejects_vfr_and_mismatched_timebases():
    with pytest.raises(UnsupportedTimebaseError, match="VFR"):
        check_timebase({"path": "phone.mp4", "vfr": True})

    with pytest.raises(UnsupportedTimebaseError, match="mismatched frame rates"):
        check_timebase({"path": "phone.mp4", "r_frame_rate": "30/1", "avg_frame_rate": "29.4/1"})

    with pytest.raises(UnsupportedTimebaseError, match="does not match project fps"):
        check_timebase({"path": "clip.mp4", "fps": 24}, expected_fps=30)

    # Constant frame rate matching expected_fps passes.
    check_timebase({"path": "clip.mp4", "fps": 30, "r_frame_rate": "30/1", "avg_frame_rate": "30/1"}, expected_fps=30)


def test_invalid_ranges_and_duplicate_ids():
    # Duplicate segment ID
    with pytest.raises(DuplicateIdError):
        build_edit_plan(
            {"segments": [
                {"id": "dup", "start": 0.0, "end": 1.0, "text": "a"},
                {"id": "dup", "start": 1.0, "end": 2.0, "text": "b"},
            ]},
            {"shots": []},
            [],
        )

    # Overlapping segments
    with pytest.raises(InvalidRangeError, match="overlaps"):
        build_edit_plan(
            {"segments": [
                {"id": "s1", "start": 0.0, "end": 2.0, "text": "a"},
                {"id": "s2", "start": 1.5, "end": 3.0, "text": "b"},
            ]},
            {"shots": []},
            [],
        )

    # end <= start
    with pytest.raises(InvalidRangeError, match="invalid range"):
        build_edit_plan(
            {"segments": [{"id": "s1", "start": 2.0, "end": 1.0, "text": "a"}]},
            {"shots": []},
            [],
        )

    # Duplicate shot ID
    with pytest.raises(DuplicateIdError):
        build_edit_plan(
            _sample_transcript(),
            {"shots": [
                {"id": "sh1", "segment_id": "s1", "asset": "a.mp4"},
                {"id": "sh1", "segment_id": "s2", "asset": "b.mp4"},
            ]},
            [],
        )


def test_missing_media_and_strict_mode():
    transcript = _sample_transcript()
    shotlist = {
        "shots": [
            {"id": "sh1", "segment_id": "s1", "asset": "broll/missing.mp4"},
        ]
    }
    plan, missing = build_edit_plan(transcript, shotlist, [], fps=30, story_slug="momo-ad")
    assert plan["missing_count"] == 2
    assert len(missing) == 2
    md = render_missing_shots_md(missing, story_slug="momo-ad")
    assert "broll/missing.mp4" in md
    assert "no shot assigned" in md

    with pytest.raises(MissingMediaError):
        build_edit_plan(transcript, shotlist, [], fps=30, strict_media=True)


def test_render_edl_srt_and_versioned_outputs(tmp_path: Path, workspace, monkeypatch):
    transcript = _sample_transcript()
    plan, missing = build_edit_plan(
        transcript, _sample_shotlist(), _sample_assets(), fps=30, story_slug="momo-ad"
    )
    edl = render_edl(plan, title="MOMO_AD")
    assert "TITLE: MOMO_AD" in edl
    assert "FCM: NON-DROP FRAME" in edl
    assert "00:00:00:00 00:00:02:00" in edl
    assert "* FROM CLIP NAME: broll/street.mp4" in edl

    srt = render_srt(transcript, fps=30)
    assert "1\n00:00:00,000 --> 00:00:02,000\nनमस्ते काठमाडौँ!" in srt
    assert "2\n00:00:02,000 --> 00:00:05,500\nआजको कथा ममो पसलको हो।" in srt

    monkeypatch.setattr("studio.workers.assembly.find_ffmpeg", lambda: None)
    out1 = write_assembly_outputs(tmp_path / "asm", plan, transcript=transcript, missing_shots=missing)
    out2 = write_assembly_outputs(tmp_path / "asm", plan, transcript=transcript, missing_shots=missing)
    assert out1["version"] == "v1"
    assert out2["version"] == "v2"
    assert out1["edit_plan_path"].is_file()
    assert out2["edit_plan_path"].is_file()
    assert out1["preview_status"] == "skipped:ffmpeg_unavailable"
    assert json.loads(out1["edit_plan_path"].read_text(encoding="utf-8"))["total_frames"] == 165

    res = assemble_story(
        workspace.config,
        "momo-ad",
        transcript=transcript,
        shotlist=_sample_shotlist(),
        assets=_sample_assets(),
        render_preview=False,
    )
    assert res["outputs"]["edl_path"].is_file()
    assert res["outputs"]["srt_path"].is_file()
    assert res["outputs"]["missing_shots_path"].is_file()
    assert res["outputs"]["preview_status"] == "skipped:disabled"


def _generate_clip(path: Path, color: str, *, fps: int = 30, duration: float = 1.5) -> None:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg is unavailable on this host")
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=320x180:r={fps}:d={duration}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )


def _generate_wav(path: Path, *, duration: float = 2.5) -> None:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg is unavailable on this host")
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=44100:duration={duration}",
            "-c:a",
            "pcm_s16le",
            str(path),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )


def test_preview_renders_narration_and_verifies_decoded_frames(tmp_path: Path, workspace):
    _generate_clip(workspace.media / "broll" / "red.mp4", "red")
    _generate_clip(workspace.media / "broll" / "blue.mp4", "blue")
    _generate_wav(workspace.media / "audio" / "narration.wav")
    transcript = {
        "language": "ne",
        "segments": [
            {"id": "s1", "start": 0.0, "end": 1.0, "text": "पहिलो वाक्य।"},
            {"id": "s2", "start": 1.0, "end": 2.0, "text": "दोस्रो वाक्य।"},
        ],
    }
    shotlist = {
        "shots": [
            {
                "id": "sh1",
                "segment_id": "s1",
                "asset": "broll/red.mp4",
                "in_frame": 0,
                "kind": "own",
                "description": "Red slate",
            },
            {
                "id": "sh2",
                "segment_id": "s2",
                "asset": "broll/blue.mp4",
                "in_frame": 0,
                "kind": "stock",
                "description": "Blue slate",
            },
        ]
    }
    assets = [
        {"path": "broll/red.mp4", "fps": 30, "r_frame_rate": "30/1", "avg_frame_rate": "30/1", "vfr": False},
        {"path": "broll/blue.mp4", "fps": 30, "r_frame_rate": "30/1", "avg_frame_rate": "30/1", "vfr": False},
    ]
    res = assemble_story(
        workspace.config,
        "momo-ad",
        transcript=transcript,
        shotlist=shotlist,
        assets=assets,
        fps=30,
        narration_path="audio/narration.wav",
        preview_size=(160, 90),
    )
    outputs = res["outputs"]
    preview = outputs["preview_path"]
    assert outputs["preview_status"] == "rendered"
    assert preview is not None and preview.is_file()
    assert outputs["preview_frames"] == 60
    assert outputs["preview_expected_frames"] == 60
    assert outputs["preview_frame_check"] == "ok"
    assert outputs["preview_audio"] is True
    assert outputs["preview_audio_verified"] is True
    assert [clip["kind"] for clip in res["edit_plan"]["clips"]] == ["own", "stock"]

    # The verification helper decodes the final MP4 and rejects wrong expectations.
    assert (
        verify_preview_frames(
            preview, expected_frames=60, width=160, height=90
        )
        == 60
    )
    with pytest.raises(PreviewVerificationError, match="expects 59"):
        verify_preview_frames(
            preview, expected_frames=59, width=160, height=90
        )


def test_preview_black_fallback_for_missing_shots(workspace):
    _generate_wav(workspace.media / "audio" / "narration.wav", duration=1.0)
    transcript = {
        "segments": [{"id": "s1", "start": 0.0, "end": 1.0, "text": "कथा।"}]
    }
    res = assemble_story(
        workspace.config,
        "momo-ad",
        transcript=transcript,
        shotlist={"shots": []},
        assets=[],
        fps=30,
        narration_path="audio/narration.wav",
        preview_size=(160, 90),
    )
    outputs = res["outputs"]
    assert outputs["preview_status"] == "rendered"
    assert outputs["preview_frames"] == 30
    assert outputs["preview_audio_verified"] is True
    assert res["edit_plan"]["clips"][0]["status"] == "missing"
    assert res["edit_plan"]["clips"][0]["kind"] is None


@pytest.mark.parametrize(
    ("narration", "source", "match"),
    [
        ("../secret.wav", "broll/red.mp4", "must not contain"),
        ("/etc/passwd", "broll/red.mp4", "must be relative"),
        (None, "../secret.mp4", "must not contain"),
        (None, "C:/secret.mp4", "must be relative"),
    ],
)
def test_preview_rejects_media_paths_escaping_media_dir(
    tmp_path: Path, narration, source, match
):
    media = tmp_path / "media"
    media.mkdir()
    (tmp_path / "secret.wav").write_bytes(b"not audio")
    plan = {
        "fps": 30,
        "total_frames": 30,
        "narration": narration,
        "clips": [
            {
                "id": "clip_001",
                "rec_in": 0,
                "rec_out": 30,
                "duration_frames": 30,
                "status": "ready",
                "source": source,
                "src_in": 0,
            }
        ],
    }
    with pytest.raises(PreviewRenderError, match=match):
        render_preview_mp4(
            plan,
            media_dir=media,
            output_path=tmp_path / "out" / "preview.mp4",
            narration_path=narration,
            width=160,
            height=90,
            ffmpeg="ffmpeg",
        )
