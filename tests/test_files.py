from __future__ import annotations

import json
from pathlib import Path

import pytest

from studio.core import files


def test_atomic_write_json_roundtrip_and_no_tmp_left(tmp_path: Path):
    target = tmp_path / "nested" / "entry.json"
    files.atomic_write_json(target, {"a": 1, "b": "नमस्ते"})
    assert json.loads(target.read_text(encoding="utf-8")) == {"a": 1, "b": "नमस्ते"}
    assert list(tmp_path.rglob("*.tmp")) == []


def test_atomic_write_replaces_existing(tmp_path: Path):
    target = tmp_path / "a.txt"
    files.atomic_write_text(target, "old")
    files.atomic_write_text(target, "new")
    assert target.read_text(encoding="utf-8") == "new"


def test_atomic_write_failure_preserves_original_and_cleans_tmp(tmp_path, monkeypatch):
    target = tmp_path / "a.txt"
    files.atomic_write_text(target, "original")

    def boom(src, dst):
        raise OSError("simulated replace failure")

    monkeypatch.setattr("studio.core.files.os.replace", boom)
    with pytest.raises(OSError):
        files.atomic_write_text(target, "new")
    assert target.read_text(encoding="utf-8") == "original"
    assert list(tmp_path.glob("*.tmp")) == []


def test_sha256_file(tmp_path: Path):
    path = tmp_path / "x.bin"
    path.write_bytes(b"hello")
    assert files.sha256_file(path) == (
        "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    )


def test_atomic_copy_file(tmp_path: Path):
    src = tmp_path / "src.bin"
    src.write_bytes(b"abc" * 1000)
    dst = tmp_path / "out" / "dst.bin"
    files.atomic_copy_file(src, dst)
    assert dst.read_bytes() == src.read_bytes()
    assert list(tmp_path.rglob("*.tmp")) == []
