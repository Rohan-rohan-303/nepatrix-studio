from __future__ import annotations

import json
from pathlib import Path

import pytest

from studio.workers.assembly import (
    DuplicateIdError,
    InvalidRangeError,
    MissingMediaError,
    UnsupportedTimebaseError,
    assemble_story,
    build_edit_plan,
    check_timebase,
    frame_to_seconds,
    frame_to_timecode,
    render_edl,
    render_missing_shots_md,
    render_srt,
    seconds_to_frame,
    seconds_to_srt_timestamp,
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

    monkeypatch.setattr("studio.workers.assembly.shutil.which", lambda _cmd: None)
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
    )
    assert res["outputs"]["edl_path"].is_file()
    assert res["outputs"]["srt_path"].is_file()
    assert res["outputs"]["missing_shots_path"].is_file()
