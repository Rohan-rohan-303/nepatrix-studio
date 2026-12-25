"""Rough-cut assembly worker built from design §14.3.

Rules enforced:
- Align picture to speech; never stretch speech.
- Frame-accurate integer frames with ``out`` exclusive (``duration = out - in``).
- Reject unsupported timebases (VFR -> transcode proxy first).
- Never overwrite existing ``edit_plan.vN.json`` versions.
- Degrade gracefully when ``ffmpeg`` is unavailable on the host.
"""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path, PurePosixPath
from typing import Any

from ..core.config import Config
from ..core.files import atomic_write_json, atomic_write_text, utc_now_iso
from ..core.schemas import SchemaValidationError, validate_with_schema

EDIT_PLAN_RE = re.compile(r"^edit_plan\.v([1-9][0-9]*)\.json$")
SUPPORTED_FPS = (24, 25, 30, 50, 60)


class AssemblyError(RuntimeError):
    """Base error for assembly failures."""


class InvalidRangeError(AssemblyError):
    """Raised on invalid frame/time ranges (e.g. out <= in, negative values, overlaps)."""


class DuplicateIdError(AssemblyError):
    """Raised when duplicate segment or shot IDs are detected."""


class UnsupportedTimebaseError(AssemblyError):
    """Raised for VFR or unsupported frame rates."""


class MissingMediaError(AssemblyError):
    """Raised when strict mode encounters missing media."""


class PreviewRenderError(AssemblyError):
    """Raised when ffmpeg cannot render or mux the rough-cut preview."""


class PreviewVerificationError(PreviewRenderError):
    """Raised when a rendered preview fails decode-based verification."""


def find_ffmpeg() -> str | None:
    """Locate ffmpeg via env overrides, PATH, or the optional imageio-ffmpeg wheel."""
    for env_name in ("NEPATRIX_FFMPEG", "FFMPEG_BINARY", "FFMPEG"):
        value = (os.environ.get(env_name) or "").strip()
        if not value:
            continue
        candidate = Path(value)
        if candidate.is_file():
            return str(candidate)
        resolved = shutil.which(value)
        if resolved:
            return resolved
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return str(exe)
    except Exception:
        pass
    return None


def _parse_rate(value: Any) -> Fraction | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        if value <= 0 or math.isnan(value) or math.isinf(value):
            return None
        return Fraction(str(value)).limit_denominator(1001)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            rate = Fraction(text)
            return rate if rate > 0 else None
        except (ValueError, ZeroDivisionError):
            if "/" in text:
                parts = text.split("/", 1)
                try:
                    num, den = float(parts[0]), float(parts[1])
                    if den > 0 and num > 0:
                        return Fraction(str(num / den)).limit_denominator(1001)
                except (ValueError, ZeroDivisionError):
                    return None
            return None
    return None


def check_timebase(asset: dict[str, Any], *, expected_fps: int | None = None) -> None:
    """Reject VFR or unsupported frame rates for a media asset."""
    label = asset.get("path") or asset.get("id") or asset.get("sha256") or "<asset>"
    if asset.get("vfr") is True:
        raise UnsupportedTimebaseError(
            f"Asset {label} is variable frame rate (VFR); transcode to a CFR proxy first"
        )
    r_rate = _parse_rate(asset.get("r_frame_rate"))
    avg_rate = _parse_rate(asset.get("avg_frame_rate"))
    if r_rate is not None and avg_rate is not None:
        if abs(float(r_rate) - float(avg_rate)) > 0.01:
            raise UnsupportedTimebaseError(
                f"Asset {label} has mismatched frame rates "
                f"(r_frame_rate={r_rate}, avg_frame_rate={avg_rate}); likely VFR"
            )
    fps_val = asset.get("fps")
    if fps_val is not None:
        fps_rate = _parse_rate(fps_val)
        if fps_rate is None:
            raise UnsupportedTimebaseError(f"Asset {label} has invalid fps: {fps_val!r}")
        if expected_fps is not None and abs(float(fps_rate) - float(expected_fps)) > 0.01:
            raise UnsupportedTimebaseError(
                f"Asset {label} fps {float(fps_rate):g} does not match project fps {expected_fps}"
            )


def seconds_to_frame(seconds: float, fps: int) -> int:
    """Convert seconds to the nearest non-negative integer frame index."""
    if fps not in SUPPORTED_FPS:
        raise UnsupportedTimebaseError(
            f"Unsupported fps: {fps}. Supported: {SUPPORTED_FPS}"
        )
    if seconds < 0 or math.isnan(seconds) or math.isinf(seconds):
        raise InvalidRangeError(f"Time must be a finite non-negative number, got {seconds!r}")
    return int(round(seconds * fps))


def frame_to_seconds(frame: int, fps: int) -> float:
    if fps <= 0:
        raise UnsupportedTimebaseError(f"Invalid fps: {fps}")
    if frame < 0:
        raise InvalidRangeError(f"Frame index must be non-negative, got {frame}")
    return round(frame / fps, 6)


def frame_to_timecode(frame: int, fps: int) -> str:
    """Format an integer frame index as non-drop-frame ``HH:MM:SS:FF``."""
    if fps <= 0:
        raise UnsupportedTimebaseError(f"Invalid fps: {fps}")
    if frame < 0:
        raise InvalidRangeError(f"Frame index must be non-negative, got {frame}")
    frames_per_hour = fps * 3600
    frames_per_min = fps * 60
    hh = frame // frames_per_hour
    rem = frame % frames_per_hour
    mm = rem // frames_per_min
    rem %= frames_per_min
    ss = rem // fps
    ff = rem % fps
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def seconds_to_srt_timestamp(seconds: float) -> str:
    """Format seconds as SRT timestamp ``HH:MM:SS,mmm``."""
    if seconds < 0 or math.isnan(seconds) or math.isinf(seconds):
        raise InvalidRangeError(f"Invalid SRT timestamp seconds: {seconds!r}")
    total_ms = int(round(seconds * 1000))
    hh = total_ms // 3_600_000
    rem = total_ms % 3_600_000
    mm = rem // 60_000
    rem %= 60_000
    ss = rem // 1000
    ms = rem % 1000
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"


def validate_transcript(transcript: dict[str, Any], *, fps: int) -> list[dict[str, Any]]:
    """Validate transcript segments: unique IDs, valid ranges, non-overlapping order."""
    raw_segments = transcript.get("segments")
    if not isinstance(raw_segments, list):
        raise AssemblyError("transcript.segments must be a list")
    seen_ids: set[str] = set()
    normalized: list[dict[str, Any]] = []
    prev_out = 0

    for idx, seg in enumerate(raw_segments):
        if not isinstance(seg, dict):
            raise AssemblyError(f"transcript.segments[{idx}] must be an object")
        seg_id = str(seg.get("id") or f"seg_{idx + 1:03d}")
        if seg_id in seen_ids:
            raise DuplicateIdError(f"Duplicate transcript segment id: {seg_id}")
        seen_ids.add(seg_id)

        start = float(seg["start"])
        end = float(seg["end"])
        if end <= start:
            raise InvalidRangeError(
                f"Transcript segment {seg_id} has invalid range: start={start}, end={end}"
            )
        in_frame = seconds_to_frame(start, fps)
        out_frame = seconds_to_frame(end, fps)
        if out_frame <= in_frame:
            raise InvalidRangeError(
                f"Transcript segment {seg_id} collapses to 0 frames at {fps} fps "
                f"(in={in_frame}, out={out_frame})"
            )
        if idx > 0 and in_frame < prev_out:
            raise InvalidRangeError(
                f"Transcript segment {seg_id} overlaps previous segment "
                f"(in={in_frame} < prev_out={prev_out})"
            )
        prev_out = out_frame
        normalized.append(
            {
                "id": seg_id,
                "start": start,
                "end": end,
                "in_frame": in_frame,
                "out_frame": out_frame,
                "duration_frames": out_frame - in_frame,
                "text": str(seg.get("text") or "").strip(),
            }
        )
    return normalized


def validate_shotlist(shotlist: dict[str, Any], *, fps: int) -> list[dict[str, Any]]:
    """Validate shot list entries: unique IDs, valid source ranges."""
    raw_shots = shotlist.get("shots")
    if not isinstance(raw_shots, list):
        raise AssemblyError("shotlist.shots must be a list")
    seen_ids: set[str] = set()
    normalized: list[dict[str, Any]] = []

    for idx, shot in enumerate(raw_shots):
        if not isinstance(shot, dict):
            raise AssemblyError(f"shotlist.shots[{idx}] must be an object")
        shot_id = str(shot.get("id") or f"shot_{idx + 1:03d}")
        if shot_id in seen_ids:
            raise DuplicateIdError(f"Duplicate shot id: {shot_id}")
        seen_ids.add(shot_id)

        if "in_frame" in shot and "out_frame" in shot:
            src_in = int(shot["in_frame"])
            src_out = int(shot["out_frame"])
        else:
            src_in = seconds_to_frame(float(shot.get("src_start", 0.0)), fps)
            src_out = (
                seconds_to_frame(float(shot["src_end"]), fps)
                if "src_end" in shot and shot["src_end"] is not None
                else src_in
            )
        if src_in < 0 or (src_out != src_in and src_out < src_in):
            raise InvalidRangeError(
                f"Shot {shot_id} has invalid source range: in={src_in}, out={src_out}"
            )
        normalized.append(
            {
                "id": shot_id,
                "segment_id": shot.get("segment_id"),
                "beat": shot.get("beat"),
                "asset": shot.get("asset"),
                "kind": shot.get("kind"),
                "src_in": src_in,
                "src_out": src_out,
                "description": str(shot.get("description") or "").strip(),
            }
        )
    return normalized


def _index_assets(assets: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_key: dict[str, dict[str, Any]] = {}
    for entry in assets:
        for key in ("id", "path", "sha256"):
            val = entry.get(key)
            if isinstance(val, str) and val:
                by_key[val] = entry
    return by_key


def build_edit_plan(
    transcript: dict[str, Any],
    shotlist: dict[str, Any],
    assets: list[dict[str, Any]],
    *,
    fps: int = 30,
    story_slug: str | None = None,
    narration_path: str | None = None,
    strict_media: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Align shot list entries to speech segments without stretching speech.

    Returns ``(edit_plan, missing_shots)``.
    """
    if fps not in SUPPORTED_FPS:
        raise UnsupportedTimebaseError(
            f"Unsupported fps: {fps}. Supported: {SUPPORTED_FPS}"
        )

    segments = validate_transcript(transcript, fps=fps)
    shots = validate_shotlist(shotlist, fps=fps)
    asset_map = _index_assets(assets)

    # Index shots by segment_id (or fall back to positional matching).
    shots_by_seg: dict[str, dict[str, Any]] = {}
    for shot in shots:
        if shot.get("segment_id"):
            shots_by_seg[str(shot["segment_id"])] = shot

    clips: list[dict[str, Any]] = []
    missing_shots: list[dict[str, Any]] = []

    for idx, seg in enumerate(segments):
        shot = shots_by_seg.get(seg["id"])
        if shot is None and idx < len(shots) and not shots[idx].get("segment_id"):
            shot = shots[idx]

        rec_in = seg["in_frame"]
        rec_out = seg["out_frame"]  # exclusive
        duration = rec_out - rec_in

        if shot is None:
            missing = {
                "segment_id": seg["id"],
                "shot_id": None,
                "rec_in": rec_in,
                "rec_out": rec_out,
                "duration_frames": duration,
                "reason": "no shot assigned",
                "text": seg["text"],
            }
            missing_shots.append(missing)
            clips.append(
                {
                    "id": f"clip_{idx + 1:03d}",
                    "segment_id": seg["id"],
                    "shot_id": None,
                    "source": None,
                    "status": "missing",
                    "kind": None,
                    "src_in": 0,
                    "src_out": duration,
                    "rec_in": rec_in,
                    "rec_out": rec_out,
                    "duration_frames": duration,
                    "description": "",
                }
            )
            continue

        asset_key = shot.get("asset")
        asset = asset_map.get(str(asset_key)) if asset_key else None
        if asset is None:
            reason = f"missing asset: {asset_key}" if asset_key else "no asset specified"
            if strict_media:
                raise MissingMediaError(f"Shot {shot['id']}: {reason}")
            missing_shots.append(
                {
                    "segment_id": seg["id"],
                    "shot_id": shot["id"],
                    "rec_in": rec_in,
                    "rec_out": rec_out,
                    "duration_frames": duration,
                    "reason": reason,
                    "text": seg["text"],
                }
            )
            status = "missing"
            source_path = str(asset_key) if asset_key else None
        else:
            check_timebase(asset, expected_fps=fps)
            status = "ready"
            source_path = str(asset.get("path") or asset_key)

        src_in = shot["src_in"]
        # Picture matches exact speech duration (never stretch speech).
        src_out = src_in + duration
        raw_kind = shot.get("kind")
        kind = raw_kind if raw_kind in ("own", "library", "stock", "ai") else None
        clips.append(
            {
                "id": f"clip_{idx + 1:03d}",
                "segment_id": seg["id"],
                "shot_id": shot["id"],
                "source": source_path,
                "status": status,
                "kind": kind,
                "src_in": src_in,
                "src_out": src_out,
                "rec_in": rec_in,
                "rec_out": rec_out,
                "duration_frames": duration,
                "description": shot["description"],
            }
        )

    total_frames = segments[-1]["out_frame"] if segments else 0
    edit_plan: dict[str, Any] = {
        "schema": "edit_plan.v1",
        "story": story_slug,
        "fps": fps,
        "out_exclusive": True,
        "narration": narration_path,
        "total_frames": total_frames,
        "duration_seconds": frame_to_seconds(total_frames, fps),
        "created_at": utc_now_iso(),
        "clips": clips,
        "missing_count": len(missing_shots),
    }
    return edit_plan, missing_shots


def render_edl(edit_plan: dict[str, Any], *, title: str = "NEPATRIX_ROUGH_CUT") -> str:
    """Render a CMX3600 EDL string from an ``edit_plan.v1`` document."""
    fps = int(edit_plan["fps"])
    lines = [f"TITLE: {title}", "FCM: NON-DROP FRAME", ""]
    for idx, clip in enumerate(edit_plan.get("clips") or [], start=1):
        reel = "BLCK" if clip["status"] == "missing" else f"AX{idx:02d}"
        src_in = frame_to_timecode(int(clip["src_in"]), fps)
        src_out = frame_to_timecode(int(clip["src_out"]), fps)
        rec_in = frame_to_timecode(int(clip["rec_in"]), fps)
        rec_out = frame_to_timecode(int(clip["rec_out"]), fps)
        lines.append(
            f"{idx:03d}  {reel:<8} V     C        {src_in} {src_out} {rec_in} {rec_out}"
        )
        if clip.get("source"):
            lines.append(f"* FROM CLIP NAME: {clip['source']}")
        elif clip["status"] == "missing":
            lines.append(f"* MISSING SHOT: {clip.get('shot_id') or clip.get('segment_id')}")
    return "\n".join(lines).rstrip() + "\n"


def render_srt(transcript: dict[str, Any], *, fps: int = 30) -> str:
    """Render SRT subtitles from a corrected transcript."""
    segments = validate_transcript(transcript, fps=fps)
    blocks: list[str] = []
    for idx, seg in enumerate(segments, start=1):
        start_ts = seconds_to_srt_timestamp(seg["start"])
        end_ts = seconds_to_srt_timestamp(seg["end"])
        text = seg["text"] or "..."
        blocks.append(f"{idx}\n{start_ts} --> {end_ts}\n{text}")
    return ("\n\n".join(blocks) + "\n") if blocks else ""


def render_missing_shots_md(
    missing_shots: list[dict[str, Any]], *, story_slug: str | None = None
) -> str:
    """Render a markdown checklist of missing shots."""
    header = f"# Missing shots — {story_slug}" if story_slug else "# Missing shots"
    if not missing_shots:
        return f"{header}\n\nAll shots are present.\n"
    lines = [header, "", f"{len(missing_shots)} shot(s) missing:", ""]
    for item in missing_shots:
        label = item.get("shot_id") or item.get("segment_id") or "shot"
        lines.append(
            f"- [ ] **{label}** (`{item['segment_id']}`, frames {item['rec_in']}–{item['rec_out']}): "
            f"{item['reason']}"
        )
        if item.get("text"):
            lines.append(f"  - Line: {item['text']}")
    return "\n".join(lines).rstrip() + "\n"


def _resolve_media_file(media_dir: Path | None, value: str | None) -> Path | None:
    if media_dir is None or value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    normalized = raw.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise PreviewRenderError(f"Media path must be relative to the media directory: {value!r}")
    pure = PurePosixPath(normalized)
    if any(part == ".." for part in pure.parts):
        raise PreviewRenderError(f"Media path must not contain '..': {value!r}")
    root = Path(media_dir).resolve()
    target = root.joinpath(*pure.parts).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise PreviewRenderError(f"Media path escapes the media directory: {value!r}") from exc
    return target


def _run_ffmpeg(ffmpeg: str, args: list[str], label: str) -> None:
    command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *args]
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PreviewRenderError(f"{label} failed to run ffmpeg: {exc}") from exc
    if proc.returncode != 0:
        message = (proc.stderr or proc.stdout or "").strip()
        raise PreviewRenderError(
            f"{label} failed: {message[:800] or 'ffmpeg exited with an error'}"
        )


def verify_preview_frames(
    preview_path: Path,
    *,
    expected_frames: int,
    width: int,
    height: int,
    ffmpeg: str | None = None,
) -> int:
    """Decode every video frame of a preview and verify its frame count."""
    if width <= 0 or height <= 0:
        raise InvalidRangeError(f"Invalid preview dimensions: {width}x{height}")
    exe = ffmpeg or find_ffmpeg()
    if exe is None:
        raise PreviewRenderError("ffmpeg is unavailable; cannot decode preview frames")
    path = Path(preview_path)
    if not path.is_file():
        raise PreviewVerificationError(f"Preview file not found: {path}")

    frame_size = width * height
    command = [
        exe,
        "-v",
        "error",
        "-i",
        str(path),
        "-map",
        "0:v:0",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "-",
    ]
    with tempfile.TemporaryFile() as err_file:
        try:
            proc = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=err_file
            )
        except OSError as exc:
            raise PreviewRenderError(f"Could not decode preview: {exc}") from exc
        total_bytes = 0
        assert proc.stdout is not None
        while True:
            chunk = proc.stdout.read(1024 * 1024)
            if not chunk:
                break
            total_bytes += len(chunk)
        returncode = proc.wait(timeout=120)
        err_file.seek(0)
        message = err_file.read().decode("utf-8", "replace").strip()
    if returncode != 0:
        raise PreviewVerificationError(
            f"Could not decode preview frames: {message[:800] or 'ffmpeg decode failed'}"
        )
    if frame_size <= 0 or total_bytes % frame_size != 0:
        raise PreviewVerificationError(
            f"Decoded preview bytes ({total_bytes}) are not a whole number of {width}x{height} frames"
        )
    frames = total_bytes // frame_size
    if frames != expected_frames:
        raise PreviewVerificationError(
            f"Decoded {frames} frames from preview but edit plan expects {expected_frames}"
        )
    return frames


def verify_preview_audio(preview_path: Path, *, ffmpeg: str | None = None) -> bool:
    """Return True if the preview contains a decodable audio stream."""
    exe = ffmpeg or find_ffmpeg()
    if exe is None:
        return False
    command = [
        exe,
        "-v",
        "error",
        "-i",
        str(preview_path),
        "-map",
        "0:a:0",
        "-vn",
        "-f",
        "null",
        "-",
    ]
    try:
        proc = subprocess.run(command, capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def render_preview_mp4(
    edit_plan: dict[str, Any],
    *,
    media_dir: Path | None,
    output_path: Path,
    narration_path: str | None = None,
    width: int = 640,
    height: int = 360,
    ffmpeg: str | None = None,
) -> dict[str, Any]:
    """Render the rough-cut preview, muxing narration, then verify decoded frames."""
    fps = int(edit_plan["fps"])
    total_frames = int(edit_plan["total_frames"])
    if fps not in SUPPORTED_FPS:
        raise UnsupportedTimebaseError(f"Unsupported fps: {fps}")
    if width <= 0 or height <= 0:
        raise InvalidRangeError(f"Invalid preview dimensions: {width}x{height}")
    if total_frames <= 0:
        raise InvalidRangeError("Cannot render a preview with an empty timeline")
    if media_dir is None:
        raise PreviewRenderError("media_dir is required to render a preview")
    exe = ffmpeg or find_ffmpeg()
    if exe is None:
        raise PreviewRenderError("ffmpeg is unavailable")

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    narration_rel = narration_path if narration_path is not None else edit_plan.get("narration")
    narration_file: Path | None = None
    if narration_rel:
        narration_file = _resolve_media_file(media_dir, str(narration_rel))
        if narration_file is None or not narration_file.is_file():
            raise PreviewRenderError(f"Narration audio not found: {narration_rel}")

    segments: list[dict[str, Any]] = []
    cursor = 0
    for clip in edit_plan.get("clips") or []:
        rec_in = int(clip["rec_in"])
        rec_out = int(clip["rec_out"])
        duration = rec_out - rec_in
        if duration <= 0:
            raise InvalidRangeError(
                f"Clip {clip.get('id')} has non-positive duration: {duration}"
            )
        if rec_in < cursor:
            raise InvalidRangeError(
                f"Clip {clip.get('id')} overlaps previous clip at frame {rec_in} < {cursor}"
            )
        if rec_in > cursor:
            segments.append({"kind": "gap", "duration": rec_in - cursor})
            cursor = rec_in
        if clip.get("status") == "ready" and clip.get("source"):
            source_file = _resolve_media_file(media_dir, str(clip["source"]))
            if source_file is None or not source_file.is_file():
                raise PreviewRenderError(
                    f"Media source not found for clip {clip.get('id')}: {clip['source']}"
                )
            segments.append(
                {
                    "kind": "clip",
                    "duration": duration,
                    "source": source_file,
                    "src_in": int(clip.get("src_in", 0)),
                }
            )
        else:
            segments.append({"kind": "black", "duration": duration})
        cursor = rec_out
    if cursor > total_frames:
        raise InvalidRangeError(
            f"Edit plan clips end at frame {cursor}, beyond total_frames {total_frames}"
        )
    if cursor < total_frames:
        segments.append({"kind": "gap", "duration": total_frames - cursor})
    if sum(int(seg["duration"]) for seg in segments) != total_frames:
        raise InvalidRangeError("Preview segments do not sum to edit plan total_frames")

    with tempfile.TemporaryDirectory(prefix=".preview-", dir=output_path.parent) as tmp:
        tmp_path = Path(tmp)
        concat_lines: list[str] = []
        for idx, segment in enumerate(segments):
            duration = int(segment["duration"])
            duration_sec = duration / fps
            segment_path = tmp_path / f"seg_{idx:04d}.mp4"
            if segment["kind"] == "clip":
                src_in_sec = int(segment["src_in"]) / fps
                vf = (
                    f"fps={fps},"
                    f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
                    f"tpad=stop_mode=clone:stop_duration={duration_sec + 1.0:.6f},"
                    "setsar=1,format=yuv420p"
                )
                args = [
                    "-ss",
                    f"{src_in_sec:.6f}",
                    "-i",
                    str(segment["source"]),
                    "-frames:v",
                    str(duration),
                    "-an",
                    "-vf",
                    vf,
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-crf",
                    "28",
                    "-pix_fmt",
                    "yuv420p",
                    "-r",
                    str(fps),
                    str(segment_path),
                ]
            else:
                args = [
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c=black:s={width}x{height}:r={fps}:d={duration_sec + 0.1:.6f}",
                    "-frames:v",
                    str(duration),
                    "-an",
                    "-vf",
                    "format=yuv420p",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-crf",
                    "28",
                    "-pix_fmt",
                    "yuv420p",
                    "-r",
                    str(fps),
                    str(segment_path),
                ]
            _run_ffmpeg(exe, args, f"Render preview segment {idx + 1}")
            escaped = str(segment_path).replace("\\", "/").replace("'", "'\\''")
            concat_lines.append(f"file '{escaped}'")

        concat_list = tmp_path / "concat.txt"
        concat_list.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
        if output_path.exists():
            output_path.unlink()
        total_seconds = total_frames / fps
        if narration_file is not None:
            mux_args = [
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-i",
                str(narration_file),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-t",
                f"{total_seconds:.6f}",
                "-movflags",
                "+faststart",
                str(output_path),
            ]
        else:
            mux_args = [
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c:v",
                "copy",
                "-an",
                "-movflags",
                "+faststart",
                str(output_path),
            ]
        _run_ffmpeg(exe, mux_args, "Mux preview video")

    try:
        frames = verify_preview_frames(
            output_path,
            expected_frames=total_frames,
            width=width,
            height=height,
            ffmpeg=exe,
        )
        audio_verified = False
        if narration_file is not None:
            audio_verified = verify_preview_audio(output_path, ffmpeg=exe)
            if not audio_verified:
                raise PreviewVerificationError(
                    "Preview was rendered but its narration audio stream could not be decoded"
                )
    except PreviewRenderError:
        try:
            output_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return {
        "preview_path": output_path,
        "preview_status": "rendered" if narration_file is not None else "rendered:silent",
        "preview_width": width,
        "preview_height": height,
        "preview_frames": frames,
        "preview_expected_frames": total_frames,
        "preview_frame_check": "ok",
        "preview_audio": narration_file is not None,
        "preview_audio_verified": audio_verified,
    }


def _next_edit_plan_path(output_dir: Path) -> tuple[int, Path]:
    max_num = 0
    if output_dir.is_dir():
        for path in output_dir.glob("edit_plan.v*.json"):
            match = EDIT_PLAN_RE.match(path.name)
            if match:
                max_num = max(max_num, int(match.group(1)))
    next_num = max_num + 1
    return next_num, output_dir / f"edit_plan.v{next_num}.json"


def write_assembly_outputs(
    output_dir: Path,
    edit_plan: dict[str, Any],
    *,
    transcript: dict[str, Any],
    missing_shots: list[dict[str, Any]],
    title: str = "NEPATRIX_ROUGH_CUT",
    media_dir: Path | None = None,
    narration_path: str | None = None,
    render_preview: bool = True,
    preview_size: tuple[int, int] = (640, 360),
    ffmpeg: str | None = None,
) -> dict[str, Any]:
    """Write versioned plan/EDL/SRT/missing list and optionally render ``preview.mp4``."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    version, plan_path = _next_edit_plan_path(output_dir)
    edl_path = output_dir / "cuts.edl"
    srt_path = output_dir / "subs.srt"
    missing_path = output_dir / "missing_shots.md"

    atomic_write_json(plan_path, edit_plan)
    atomic_write_text(edl_path, render_edl(edit_plan, title=title))
    atomic_write_text(srt_path, render_srt(transcript, fps=int(edit_plan["fps"])))
    atomic_write_text(
        missing_path,
        render_missing_shots_md(missing_shots, story_slug=edit_plan.get("story")),
    )

    preview_path: Path | None = None
    preview_status = "not_rendered"
    preview_error: str | None = None
    preview_info: dict[str, Any] = {
        "preview_width": None,
        "preview_height": None,
        "preview_frames": None,
        "preview_expected_frames": int(edit_plan.get("total_frames") or 0),
        "preview_frame_check": None,
        "preview_audio": False,
        "preview_audio_verified": False,
    }
    ffmpeg_exe = ffmpeg if ffmpeg is not None else find_ffmpeg()
    if not render_preview:
        preview_status = "skipped:disabled"
    elif ffmpeg_exe is None:
        preview_status = "skipped:ffmpeg_unavailable"
    elif media_dir is None:
        preview_status = "skipped:media_dir_unavailable"
    elif int(edit_plan.get("total_frames") or 0) <= 0:
        preview_status = "skipped:empty_timeline"
    else:
        width, height = preview_size
        try:
            preview_info = render_preview_mp4(
                edit_plan,
                media_dir=Path(media_dir),
                output_path=output_dir / "preview.mp4",
                narration_path=narration_path,
                width=int(width),
                height=int(height),
                ffmpeg=ffmpeg_exe,
            )
            preview_path = preview_info["preview_path"]
            preview_status = str(preview_info["preview_status"])
        except PreviewRenderError as exc:
            preview_status = "failed"
            preview_error = str(exc)
            try:
                (output_dir / "preview.mp4").unlink(missing_ok=True)
            except OSError:
                pass

    return {
        "version": f"v{version}",
        "edit_plan_path": plan_path,
        "edl_path": edl_path,
        "srt_path": srt_path,
        "missing_shots_path": missing_path,
        "preview_path": preview_path,
        "preview_status": preview_status,
        "preview_error": preview_error,
        **preview_info,
    }


def assemble_story(
    config: Config,
    slug: str,
    *,
    transcript: dict[str, Any],
    shotlist: dict[str, Any],
    assets: list[dict[str, Any]],
    fps: int = 30,
    narration_path: str | None = None,
    strict_media: bool = False,
    render_preview: bool = True,
    preview_size: tuple[int, int] = (640, 360),
    ffmpeg: str | None = None,
) -> dict[str, Any]:
    """Build and write rough-cut assembly artifacts under ``stories/<slug>/assembly/``."""
    edit_plan, missing_shots = build_edit_plan(
        transcript,
        shotlist,
        assets,
        fps=fps,
        story_slug=slug,
        narration_path=narration_path,
        strict_media=strict_media,
    )
    schema_path = config.data_dir / "schemas" / "edit_plan.v1.json"
    try:
        validate_with_schema(edit_plan, schema_path)
    except SchemaValidationError as exc:
        raise AssemblyError(
            f"Edit plan failed edit_plan.v1.json validation: {'; '.join(exc.errors or [str(exc)])}"
        ) from exc
    out_dir = config.data_dir / "stories" / slug / "assembly"
    outputs = write_assembly_outputs(
        out_dir,
        edit_plan,
        transcript=transcript,
        missing_shots=missing_shots,
        title=slug.upper().replace("-", "_"),
        media_dir=config.media_dir,
        narration_path=narration_path,
        render_preview=render_preview,
        preview_size=preview_size,
        ffmpeg=ffmpeg,
    )
    return {"edit_plan": edit_plan, "missing_shots": missing_shots, "outputs": outputs}
