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
import re
import shutil
from fractions import Fraction
from pathlib import Path
from typing import Any

from ..core.config import Config
from ..core.files import atomic_write_json, atomic_write_text, utc_now_iso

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
        clips.append(
            {
                "id": f"clip_{idx + 1:03d}",
                "segment_id": seg["id"],
                "shot_id": shot["id"],
                "source": source_path,
                "status": status,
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
) -> dict[str, Any]:
    """Write versioned ``edit_plan.vN.json``, ``cuts.edl``, ``subs.srt``, and ``missing_shots.md``."""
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

    ffmpeg_available = shutil.which("ffmpeg") is not None
    return {
        "version": f"v{version}",
        "edit_plan_path": plan_path,
        "edl_path": edl_path,
        "srt_path": srt_path,
        "missing_shots_path": missing_path,
        "preview_path": None,
        "preview_status": "not_rendered" if ffmpeg_available else "skipped:ffmpeg_unavailable",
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
) -> dict[str, Any]:
    """Build and write rough-cut assembly artifacts under ``stories/<slug>/assembly/``."""
    edit_plan, missing_shots = build_edit_plan(
        transcript,
        shotlist,
        assets,
        fps=fps,
        story_slug=slug,
        narration_path=narration_path,
    )
    out_dir = config.data_dir / "stories" / slug / "assembly"
    outputs = write_assembly_outputs(
        out_dir,
        edit_plan,
        transcript=transcript,
        missing_shots=missing_shots,
        title=slug.upper().replace("-", "_"),
    )
    return {"edit_plan": edit_plan, "missing_shots": missing_shots, "outputs": outputs}
