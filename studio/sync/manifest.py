"""Manifest entries: hashing, metadata, states, and target resolution."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any

from ..core.config import Config
from ..core.files import atomic_write_json, read_json, sha256_file, utc_now_iso
from ..core.schemas import validate_with_schema

SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
FPS_RE = re.compile(r"^[0-9]+/[0-9]+$")
TC_RE = re.compile(r"^[0-9]{2}:[0-9]{2}:[0-9]{2}:[0-9]{2}$")


class ManifestError(ValueError):
    pass


class TargetNotFoundError(ManifestError):
    pass


def empty_media() -> dict[str, Any]:
    return {
        "duration_s": None,
        "fps": None,
        "width": None,
        "height": None,
        "start_tc": None,
    }


def _to_float(value: Any) -> float | None:
    if value in (None, "", "N/A"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> int | None:
    if value in (None, "", "N/A"):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _valid_fps(value: Any) -> str | None:
    if not isinstance(value, str) or not FPS_RE.match(value):
        return None
    num, den = value.split("/", 1)
    if int(den) == 0 or int(num) == 0:
        return None
    return value


def _seconds_to_tc(seconds: float, fps: str) -> str:
    num, den = (int(x) for x in fps.split("/", 1))
    fps_float = num / den if den else 24.0
    total_frames = int(round(seconds * fps_float))
    fps_int = max(1, int(round(fps_float)))
    frames = total_frames % fps_int
    total_seconds = total_frames // fps_int
    secs = total_seconds % 60
    mins = (total_seconds // 60) % 60
    hours = total_seconds // 3600
    return f"{hours:02d}:{mins:02d}:{secs:02d}:{frames:02d}"


def parse_ffprobe_json(data: dict[str, Any]) -> dict[str, Any]:
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None and streams:
        video = streams[0]
    video = video or {}
    fmt = data.get("format") or {}

    duration = _to_float(fmt.get("duration"))
    if duration is None:
        duration = _to_float(video.get("duration"))
    if duration is not None and duration < 0:
        duration = None

    fps = _valid_fps(video.get("avg_frame_rate")) or _valid_fps(video.get("r_frame_rate"))

    width = _to_int(video.get("width"))
    if width is not None and width < 1:
        width = None
    height = _to_int(video.get("height"))
    if height is not None and height < 1:
        height = None

    tags = {}
    if isinstance(fmt.get("tags"), dict):
        tags.update(fmt["tags"])
    if isinstance(video.get("tags"), dict):
        tags.update(video["tags"])
    start_tc = None
    tag_tc = tags.get("timecode")
    if isinstance(tag_tc, str) and TC_RE.match(tag_tc):
        start_tc = tag_tc
    elif fps:
        start = _to_float(fmt.get("start_time"))
        if start is not None:
            start_tc = _seconds_to_tc(max(0.0, start), fps)

    return {
        "duration_s": duration,
        "fps": fps,
        "width": width,
        "height": height,
        "start_tc": start_tc,
    }


def find_ffprobe() -> str | None:
    configured = os.environ.get("FFPROBE")
    if configured:
        return configured
    return shutil.which("ffprobe")


def probe_media(path: Path) -> dict[str, Any]:
    exe = find_ffprobe()
    if not exe:
        return empty_media()
    try:
        proc = subprocess.run(
            [
                exe,
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return empty_media()
    if proc.returncode != 0:
        return empty_media()
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return empty_media()
    if not isinstance(data, dict):
        return empty_media()
    return parse_ffprobe_json(data)


def guess_mime(path: Path) -> str:
    return mimetypes.guess_type(str(path))[0] or "application/octet-stream"


def safe_relative_path(value: str) -> str:
    raw = str(value).replace("\\", "/").strip()
    while raw.startswith("./"):
        raw = raw[2:]
    if not raw or raw.startswith("/"):
        raise ManifestError(f"Invalid relative media path: {value!r}")
    parts = PurePosixPath(raw).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise ManifestError(f"Invalid relative media path: {value!r}")
    return PurePosixPath(*parts).as_posix()


def manifest_entry_path(data_dir: Path, sha256: str) -> Path:
    return Path(data_dir) / "manifest" / sha256[:2] / f"{sha256}.json"


def media_file_path(config: Config, entry_or_path: dict[str, Any] | str) -> Path:
    rel = entry_or_path["path"] if isinstance(entry_or_path, dict) else entry_or_path
    safe = safe_relative_path(rel)
    return config.media_dir.joinpath(*PurePosixPath(safe).parts)


def validate_entry(data_dir: Path, entry: dict[str, Any]) -> None:
    validate_with_schema(
        entry, Path(data_dir) / "schemas" / "manifest_entry.v1.json"
    )


def save_entry(data_dir: Path, entry: dict[str, Any]) -> Path:
    validate_entry(data_dir, entry)
    path = manifest_entry_path(data_dir, entry["sha256"])
    atomic_write_json(path, entry)
    return path


def load_entry(data_dir: Path, sha256: str) -> dict[str, Any] | None:
    path = manifest_entry_path(data_dir, sha256)
    if not path.is_file():
        return None
    entry = read_json(path)
    validate_entry(data_dir, entry)
    return entry


def list_entries(data_dir: Path) -> list[dict[str, Any]]:
    root = Path(data_dir) / "manifest"
    if not root.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    for path in sorted(root.glob("*/*.json")):
        if path.name.endswith(".tmp"):
            continue
        if not SHA256_RE.match(path.stem):
            continue
        entry = read_json(path)
        validate_entry(data_dir, entry)
        entries.append(entry)
    entries.sort(key=lambda e: e["path"])
    return entries


def build_entry(
    *,
    sha256: str,
    rel_path: str,
    size: int,
    mime: str,
    media: dict[str, Any],
    rights: dict[str, Any] | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    ts = now or utc_now_iso()
    return {
        "sha256": sha256,
        "path": safe_relative_path(rel_path),
        "size": int(size),
        "mime": mime,
        "remote": None,
        "state": "local",
        "pinned": False,
        "locked_by": None,
        "media": media,
        "rights": rights
        or {
            "permission": "own",
            "licence": None,
            "ai_generated": False,
            "source_url": None,
        },
        "added_at": ts,
        "updated_at": ts,
    }


def entry_from_media_file(
    file_path: Path,
    rel_path: str,
    rights: dict[str, Any] | None = None,
    *,
    sha256: str | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    file_path = Path(file_path)
    sha = sha256 or sha256_file(file_path)
    return build_entry(
        sha256=sha,
        rel_path=rel_path,
        size=file_path.stat().st_size,
        mime=guess_mime(file_path),
        media=probe_media(file_path),
        rights=rights,
        now=now,
    )


def resolve_targets(
    entries: list[dict[str, Any]],
    target: str,
    media_dir: Path | None = None,
) -> list[dict[str, Any]]:
    raw = str(target)
    if media_dir is not None:
        candidate = Path(raw).expanduser()
        try:
            rel = candidate.resolve().relative_to(Path(media_dir).resolve())
        except (ValueError, OSError):
            pass
        else:
            raw = rel.as_posix()
    raw = raw.replace("\\", "/").strip()
    while raw.startswith("./"):
        raw = raw[2:]
    raw = raw.rstrip("/")
    if not raw or raw == ".":
        raise TargetNotFoundError(f"No manifest entries match target: {target!r}")

    exact = [e for e in entries if e["path"] == raw]
    if exact:
        return sorted(exact, key=lambda e: e["path"])

    prefix = raw + "/"
    matches = [e for e in entries if e["path"].startswith(prefix)]
    if not matches and "/" not in raw:
        matches = [e for e in entries if e["path"].startswith(f"stories/{raw}/")]
    if not matches:
        raise TargetNotFoundError(f"No manifest entries match target: {target!r}")
    return sorted(matches, key=lambda e: e["path"])
