from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio.api.app import create_app
from studio.core.files import atomic_write_json
from studio.sync import manifest
from studio.workers.assembly import find_ffmpeg


def _seed_story(data_dir: Path, slug: str = "momo-ad") -> None:
    story_dir = data_dir / "stories" / slug
    story_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(
        story_dir / "story.json",
        {
            "slug": slug,
            "title": "Momo Ad",
            "series": "labs",
            "status": "ASSEMBLY",
            "priority": 1,
            "platforms": ["tiktok"],
            "owner": "rohan",
            "gates": {"facts_verified": True},
            "confidential": False,
            "killed_reason": None,
            "created_at": "2026-12-25T00:00:00Z",
            "updated_at": "2026-12-25T00:00:00Z",
        },
    )


def _require_ffmpeg():
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg is unavailable on this host")
    return ffmpeg


def _generate_clip(path: Path, color: str, *, fps: int = 30, duration: float = 1.5) -> None:
    ffmpeg = _require_ffmpeg()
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
    ffmpeg = _require_ffmpeg()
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


def _sample_transcript(*, first_text: str = "पहिलो वाक्य।", corrected: bool = False) -> dict:
    return {
        "language": "ne",
        "segments": [
            {
                "id": "s1",
                "start": 0.0,
                "end": 1.0,
                "text": first_text,
                "speaker": None,
                "corrected": corrected,
            },
            {
                "id": "s2",
                "start": 1.0,
                "end": 2.0,
                "text": "दोस्रो वाक्य।",
                "speaker": None,
                "corrected": False,
            },
        ],
    }


def _sample_shotlist() -> dict:
    return {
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


def _seed_media_manifest(workspace) -> None:
    for color, name in (("red", "red.mp4"), ("blue", "blue.mp4")):
        rel = f"broll/{name}"
        file_path = workspace.media / rel
        _generate_clip(file_path, color)
        entry = manifest.entry_from_media_file(file_path, rel)
        manifest.save_entry(workspace.data, entry)
    _generate_wav(workspace.media / "audio" / "narration.wav")


def test_api_assembly_build_preview_exports_and_transcript_versions(workspace):
    _seed_story(workspace.data)
    _seed_media_manifest(workspace)
    story_dir = workspace.data / "stories" / "momo-ad"
    atomic_write_json(story_dir / "transcript.v1.json", _sample_transcript())
    atomic_write_json(story_dir / "shotlist.v1.json", _sample_shotlist())
    client = TestClient(create_app(workspace.config))

    state = client.get("/api/assembly/momo-ad")
    assert state.status_code == 200
    body = state.json()
    assert body["transcript_version"] == "v1"
    assert body["shotlist_version"] == "v1"
    assert body["edit_plan"] is None
    assert body["preview_available"] is False
    assert body["fps_options"] == [24, 25, 30, 50, 60]

    resp = client.post(
        "/api/assembly/momo-ad/build",
        json={
            "fps": 30,
            "narration_path": "audio/narration.wav",
            "preview_width": 160,
            "preview_height": 90,
        },
    )
    assert resp.status_code == 200, resp.text
    built = resp.json()
    assert built["version"] == "v1"
    outputs = built["outputs"]
    assert outputs["preview_status"] == "rendered"
    assert outputs["preview"] == "stories/momo-ad/assembly/preview.mp4"
    assert outputs["preview_frames"] == 60
    assert outputs["preview_expected_frames"] == 60
    assert outputs["preview_frame_check"] == "ok"
    assert outputs["preview_audio"] is True
    assert outputs["preview_audio_verified"] is True
    assert built["preview_available"] is True
    assert built["missing_shots"] == []
    assert [clip["kind"] for clip in built["edit_plan"]["clips"]] == ["own", "stock"]
    assert (story_dir / "assembly" / "edit_plan.v1.json").is_file()
    assert (story_dir / "assembly" / "preview.mp4").is_file()

    preview = client.get("/api/assembly/momo-ad/preview.mp4")
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "video/mp4"
    assert len(preview.content) > 1000
    assert b"ftyp" in preview.content[:32]

    edl = client.get("/api/assembly/momo-ad/export?fmt=edl")
    assert edl.status_code == 200
    assert "TITLE: MOMO_AD" in edl.text
    assert "attachment" in edl.headers["content-disposition"]
    srt = client.get("/api/assembly/momo-ad/export?fmt=srt")
    assert srt.status_code == 200
    assert "पहिलो वाक्य।" in srt.text
    assert client.get("/api/assembly/momo-ad/export?fmt=fcpxml").status_code == 501
    assert client.get("/api/assembly/momo-ad/export?fmt=vtt").status_code == 422

    state = client.get("/api/assembly/momo-ad").json()
    assert state["edit_plan_version"] == "v1"
    assert state["preview_available"] is True
    assert state["outputs"] == {
        "edit_plan": True,
        "edl": True,
        "srt": True,
        "missing_shots": True,
        "preview": True,
    }

    # Transcript corrections are saved as immutable versions.
    corrected = _sample_transcript(first_text="सच्याइएको पहिलो वाक्य।", corrected=True)
    saved = client.put(
        "/api/assembly/momo-ad/transcript", json={"transcript": corrected}
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] == "v2"
    assert (story_dir / "transcript.v2.json").is_file()
    assert (story_dir / "transcript.v1.json").is_file()
    assert client.get("/api/assembly/momo-ad").json()["transcript_version"] == "v2"

    invalid = client.put(
        "/api/assembly/momo-ad/transcript", json={"transcript": {"segments": "nope"}}
    )
    assert invalid.status_code == 422
    assert "errors" in invalid.json()["detail"]

    # A second build loads transcript v2 + shotlist v1 + manifest assets by default.
    resp2 = client.post(
        "/api/assembly/momo-ad/build",
        json={
            "fps": 30,
            "narration_path": "audio/narration.wav",
            "preview_width": 160,
            "preview_height": 90,
        },
    )
    assert resp2.status_code == 200, resp2.text
    built2 = resp2.json()
    assert built2["version"] == "v2"
    assert built2["transcript_version"] == "v2"
    assert built2["shotlist_version"] == "v1"
    assert built2["outputs"]["preview_frame_check"] == "ok"
    srt2 = client.get("/api/assembly/momo-ad/export?fmt=srt")
    assert "सच्याइएको पहिलो वाक्य।" in srt2.text


def test_api_assembly_inline_validation_missing_and_errors(workspace):
    _seed_story(workspace.data)
    _seed_story(workspace.data, "empty-ad")
    client = TestClient(create_app(workspace.config))

    # Empty story state and missing artifacts.
    state = client.get("/api/assembly/empty-ad")
    assert state.status_code == 200
    assert state.json()["transcript"] is None
    assert state.json()["edit_plan"] is None
    assert state.json()["preview_available"] is False
    assert client.get("/api/assembly/empty-ad/preview.mp4").status_code == 404
    assert client.get("/api/assembly/empty-ad/export?fmt=edl").status_code == 404
    assert client.get("/api/assembly/not-a-story").status_code == 404
    assert client.post("/api/assembly/not-a-story/build", json={}).status_code == 404

    # A story exists but has no transcript/shotlist inputs yet.
    missing_inputs = client.post("/api/assembly/empty-ad/build", json={})
    assert missing_inputs.status_code == 422
    assert "No transcript" in missing_inputs.json()["detail"]

    # Inline transcript/shotlist with no shot assignments builds and reports misses.
    transcript = {
        "language": "ne",
        "segments": [{"start": 0.0, "end": 1.0, "text": "परीक्षण वाक्य।"}],
    }
    resp = client.post(
        "/api/assembly/empty-ad/build",
        json={
            "fps": 24,
            "transcript": transcript,
            "shotlist": {"shots": []},
            "render_preview": False,
        },
    )
    assert resp.status_code == 200, resp.text
    built = resp.json()
    assert built["edit_plan"]["fps"] == 24
    assert built["edit_plan"]["total_frames"] == 24
    assert built["outputs"]["preview_status"] == "skipped:disabled"
    assert built["preview_available"] is False
    assert built["missing_shots"] == [
        {
            "segment_id": "seg_001",
            "shot_id": None,
            "rec_in": 0,
            "rec_out": 24,
            "duration_frames": 24,
            "reason": "no shot assigned",
            "text": "परीक्षण वाक्य।",
        }
    ]
    assert client.get("/api/assembly/empty-ad/preview.mp4").status_code == 404
    assert client.get("/api/assembly/empty-ad/export?fmt=edl").status_code == 200
    state = client.get("/api/assembly/empty-ad").json()
    assert state["preview_available"] is False
    assert state["edit_plan_version"] == "v1"
    assert state["missing_shots"][0]["reason"] == "no shot assigned"

    # Strict media mode surfaces missing assets through AssemblyError translation.
    strict = client.post(
        "/api/assembly/empty-ad/build",
        json={
            "fps": 30,
            "transcript": transcript,
            "shotlist": {
                "shots": [
                    {
                        "id": "sh1",
                        "segment_id": "seg_001",
                        "asset": "broll/nope.mp4",
                        "in_frame": 0,
                    }
                ]
            },
            "assets": [],
            "strict_media": True,
            "render_preview": False,
        },
    )
    assert strict.status_code == 422
    assert strict.json()["detail"]["code"] == "MissingMediaError"

    # Invalid inline transcript schema fails before assembly.
    bad = client.post(
        "/api/assembly/empty-ad/build",
        json={"transcript": {"segments": [{"start": 0, "end": 1, "text": ""}]}, "shotlist": {"shots": []}},
    )
    assert bad.status_code == 422
    assert "transcript.v1.json" in bad.json()["detail"]["message"]
