from __future__ import annotations

from studio.sync.policy import auto_offload_candidates, is_ignored, load_ignore_patterns


def test_ignore_patterns(tmp_path):
    (tmp_path / ".studioignore").write_text(
        "# comment\n*.tmp\ncache/**\n*.rxc\nResolveCache/\n", encoding="utf-8"
    )
    patterns = load_ignore_patterns(tmp_path)
    assert pattern_ok(patterns)


def pattern_ok(patterns):
    return (
        is_ignored("a/b/c.tmp", patterns)
        and is_ignored("cache/x/y.bin", patterns)
        and is_ignored("project/file.rxc", patterns)
        and is_ignored("project/ResolveCache/state.db", patterns)
        and not is_ignored("stories/s1/raw/clip.mp4", patterns)
    )


def test_auto_offload_candidates_filters_pinned_locked_and_story_status():
    entries = [
        {"sha256": "a" * 64, "path": "stories/s1/raw/a.mp4", "state": "warm", "size": 10, "pinned": False, "locked_by": None},
        {"sha256": "b" * 64, "path": "stories/s1/raw/b.mp4", "state": "warm", "size": 20, "pinned": True, "locked_by": None},
        {"sha256": "c" * 64, "path": "stories/s1/raw/c.mp4", "state": "warm", "size": 30, "pinned": False, "locked_by": "me"},
        {"sha256": "d" * 64, "path": "stories/s2/raw/d.mp4", "state": "warm", "size": 40, "pinned": False, "locked_by": None},
        {"sha256": "e" * 64, "path": "stories/s2/raw/e.mp4", "state": "cold", "size": 50, "pinned": False, "locked_by": None},
    ]
    assert auto_offload_candidates(entries, enabled=False) == []
    cands = auto_offload_candidates(entries, enabled=True)
    assert [e["sha256"][0] for e in cands] == ["d", "a"]
    cands2 = auto_offload_candidates(
        entries, enabled=True, story_status={"s1": "PUBLISHED", "s2": "EDITING"}
    )
    assert [e["sha256"][0] for e in cands2] == ["a"]
