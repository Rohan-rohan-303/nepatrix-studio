from __future__ import annotations

import json
from pathlib import Path

import pytest

from studio.sync import manifest


def test_parse_ffprobe_json():
    data = {
        "streams": [
            {
                "codec_type": "video",
                "avg_frame_rate": "24/1",
                "width": 1920,
                "height": 1080,
                "duration": "63.2",
            }
        ],
        "format": {"duration": "63.2", "start_time": "0.000000"},
    }
    parsed = manifest.parse_ffprobe_json(data)
    assert parsed["duration_s"] == 63.2
    assert parsed["fps"] == "24/1"
    assert parsed["width"] == 1920
    assert parsed["height"] == 1080
    assert parsed["start_tc"] == "00:00:00:00"


def test_parse_ffprobe_json_handles_missing_and_invalid():
    parsed = manifest.parse_ffprobe_json(
        {"streams": [{"codec_type": "video", "avg_frame_rate": "0/0", "width": "N/A"}], "format": {}}
    )
    assert parsed == manifest.empty_media()


def test_parse_ffprobe_json_uses_timecode_tag():
    data = {
        "streams": [{"codec_type": "video", "avg_frame_rate": "24/1", "tags": {"timecode": "01:00:00:00"}}],
        "format": {},
    }
    assert manifest.parse_ffprobe_json(data)["start_tc"] == "01:00:00:00"


def test_probe_media_returns_empty_when_ffprobe_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(manifest, "find_ffprobe", lambda: None)
    assert manifest.probe_media(tmp_path / "whatever.mp4") == manifest.empty_media()


def test_safe_relative_path_rejects_traversal():
    assert manifest.safe_relative_path("stories\\x\\raw\\a.mp4") == "stories/x/raw/a.mp4"
    for bad in ("", "/abs", "../escape", "a/../b", "a//b/.."):
        with pytest.raises(manifest.ManifestError):
            manifest.safe_relative_path(bad)


def test_save_load_list_and_validate_entry(workspace):
    data_dir = workspace.data
    entry = manifest.build_entry(
        sha256="ab" + "0" * 62,
        rel_path="stories/s1/raw/a.mp4",
        size=10,
        mime="video/mp4",
        media=manifest.empty_media(),
        now="2026-12-26T08:00:00Z",
    )
    path = manifest.save_entry(data_dir, entry)
    assert path == data_dir / "manifest" / "ab" / ("ab" + "0" * 62 + ".json")
    loaded = manifest.load_entry(data_dir, entry["sha256"])
    assert loaded == entry
    assert manifest.list_entries(data_dir) == [entry]


def test_save_entry_rejects_invalid_schema(workspace):
    from studio.core.schemas import SchemaValidationError

    entry = manifest.build_entry(
        sha256="ab" + "0" * 62,
        rel_path="stories/s1/raw/a.mp4",
        size=10,
        mime="video/mp4",
        media=manifest.empty_media(),
    )
    entry["state"] = "hot"
    with pytest.raises(SchemaValidationError):
        manifest.save_entry(workspace.data, entry)


def test_entry_from_media_file(workspace):
    media = workspace.media / "stories" / "s1" / "raw" / "clip.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"0123456789")
    entry = manifest.entry_from_media_file(
        media,
        "stories/s1/raw/clip.mp4",
        rights={"permission": "library", "licence": "CC0", "ai_generated": False, "source_url": None},
    )
    assert entry["size"] == 10
    assert entry["state"] == "local"
    assert entry["rights"]["permission"] == "library"
    assert entry["remote"] is None
    manifest.validate_entry(workspace.data, entry)


def test_resolve_targets_exact_prefix_slug_and_absolute(workspace):
    e1 = manifest.build_entry(
        sha256="a" * 64,
        rel_path="stories/2026-12-momo/raw/one.mp4",
        size=1,
        mime="video/mp4",
        media=manifest.empty_media(),
    )
    e2 = manifest.build_entry(
        sha256="b" * 64,
        rel_path="stories/2026-12-momo/raw/two.mp4",
        size=1,
        mime="video/mp4",
        media=manifest.empty_media(),
    )
    entries = [e1, e2]
    assert [e["sha256"] for e in manifest.resolve_targets(entries, "stories/2026-12-momo/raw/one.mp4")] == ["a" * 64]
    assert len(manifest.resolve_targets(entries, "stories/2026-12-momo")) == 2
    assert len(manifest.resolve_targets(entries, "2026-12-momo")) == 2
    abs_path = workspace.media / "stories" / "2026-12-momo" / "raw" / "two.mp4"
    assert [e["sha256"] for e in manifest.resolve_targets(entries, str(abs_path), workspace.media)] == ["b" * 64]
    with pytest.raises(manifest.TargetNotFoundError):
        manifest.resolve_targets(entries, "nope")
