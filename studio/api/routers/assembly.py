"""Rough-cut assembly endpoints (design §9, §11, §14.3)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse

from ...core.config import Config
from ...core.files import atomic_write_json, read_json
from ...core.schemas import SchemaValidationError, validate_with_schema
from ...sync import manifest
from ...workers.assembly import AssemblyError, assemble_story
from ..commits import commit_paths
from ..deps import AppState, get_state
from ..schemas import AssemblyBuildRequest, TranscriptSaveRequest

router = APIRouter(prefix="/api/assembly", tags=["assembly"])

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
VERSIONED_RE = re.compile(r"^(transcript|shotlist)\.v([1-9][0-9]*)\.json$")
EDIT_PLAN_RE = re.compile(r"^edit_plan\.v([1-9][0-9]*)\.json$")


def _story_dir(config: Config, slug: str) -> Path:
    if not SLUG_RE.fullmatch(slug):
        raise HTTPException(status_code=404, detail=f"Story not found: {slug}")
    story_dir = config.data_dir / "stories" / slug
    if not (story_dir / "story.json").is_file():
        raise HTTPException(status_code=404, detail=f"Story not found: {slug}")
    return story_dir


def _read_json_file(path: Path) -> Any:
    try:
        return read_json(path)
    except (OSError, ValueError) as exc:
        raise HTTPException(
            status_code=500, detail=f"Could not read {path.name}: {exc}"
        ) from exc


def _validate_document(
    config: Config, document: Any, schema_name: str, *, label: str
) -> None:
    try:
        validate_with_schema(
            document, config.data_dir / "schemas" / schema_name
        )
    except SchemaValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "message": f"{label} failed {schema_name} validation",
                "errors": exc.errors or [str(exc)],
            },
        ) from exc


def _latest_versioned(
    config: Config,
    story_dir: Path,
    kind: str,
    schema_name: str,
) -> tuple[str | None, int | None, dict[str, Any] | None]:
    best_num = 0
    best_path: Path | None = None
    for path in story_dir.glob(f"{kind}.v*.json"):
        match = VERSIONED_RE.fullmatch(path.name)
        if not match or match.group(1) != kind:
            continue
        num = int(match.group(2))
        if num > best_num:
            best_num = num
            best_path = path
    if best_path is None:
        return None, None, None
    document = _read_json_file(best_path)
    _validate_document(config, document, schema_name, label=best_path.name)
    if not isinstance(document, dict):
        raise HTTPException(
            status_code=500, detail=f"{best_path.name} must contain a JSON object"
        )
    return f"v{best_num}", best_num, document


def _latest_edit_plan(
    config: Config, story_dir: Path
) -> tuple[str | None, dict[str, Any] | None]:
    assembly_dir = story_dir / "assembly"
    if not assembly_dir.is_dir():
        return None, None
    best_num = 0
    best_path: Path | None = None
    for path in assembly_dir.glob("edit_plan.v*.json"):
        match = EDIT_PLAN_RE.fullmatch(path.name)
        if not match:
            continue
        num = int(match.group(1))
        if num > best_num:
            best_num = num
            best_path = path
    if best_path is None:
        return None, None
    document = _read_json_file(best_path)
    if not isinstance(document, dict):
        raise HTTPException(
            status_code=500, detail=f"{best_path.name} must contain a JSON object"
        )
    return f"v{best_num}", document


def _manifest_assets(config: Config) -> list[dict[str, Any]]:
    assets: list[dict[str, Any]] = []
    for entry in manifest.list_entries(config.data_dir):
        if not isinstance(entry, dict) or not entry.get("path"):
            continue
        asset: dict[str, Any] = {
            "id": entry.get("sha256") or entry["path"],
            "path": entry["path"],
        }
        if entry.get("sha256"):
            asset["sha256"] = entry["sha256"]
        media = entry.get("media")
        if isinstance(media, dict):
            if media.get("fps"):
                asset["fps"] = media["fps"]
            if media.get("duration_s") is not None:
                asset["duration_s"] = media["duration_s"]
        assets.append(asset)
    return assets


def _derive_missing(
    edit_plan: dict[str, Any] | None, transcript: dict[str, Any] | None
) -> list[dict[str, Any]]:
    if not edit_plan:
        return []
    texts: dict[str, str] = {}
    for idx, seg in enumerate((transcript or {}).get("segments") or [], start=1):
        if not isinstance(seg, dict):
            continue
        seg_id = str(seg.get("id") or f"seg_{idx:03d}")
        texts[seg_id] = str(seg.get("text") or "")
    missing: list[dict[str, Any]] = []
    for clip in edit_plan.get("clips") or []:
        if clip.get("status") != "missing":
            continue
        source = clip.get("source")
        reason = f"missing asset: {source}" if source else "no shot assigned"
        missing.append(
            {
                "segment_id": clip.get("segment_id"),
                "shot_id": clip.get("shot_id"),
                "rec_in": clip.get("rec_in"),
                "rec_out": clip.get("rec_out"),
                "duration_frames": clip.get("duration_frames"),
                "reason": reason,
                "text": texts.get(str(clip.get("segment_id") or ""), ""),
            }
        )
    return missing


def _outputs_summary(config: Config, outputs: dict[str, Any]) -> dict[str, Any]:
    def rel(value: Any) -> str | None:
        if isinstance(value, Path):
            try:
                return value.resolve().relative_to(config.data_dir.resolve()).as_posix()
            except ValueError:
                return value.name
        return None

    return {
        "version": outputs.get("version"),
        "edit_plan": rel(outputs.get("edit_plan_path")),
        "edl": rel(outputs.get("edl_path")),
        "srt": rel(outputs.get("srt_path")),
        "missing_shots": rel(outputs.get("missing_shots_path")),
        "preview": rel(outputs.get("preview_path")),
        "preview_status": outputs.get("preview_status"),
        "preview_error": outputs.get("preview_error"),
        "preview_width": outputs.get("preview_width"),
        "preview_height": outputs.get("preview_height"),
        "preview_frames": outputs.get("preview_frames"),
        "preview_expected_frames": outputs.get("preview_expected_frames"),
        "preview_frame_check": outputs.get("preview_frame_check"),
        "preview_audio": outputs.get("preview_audio", False),
        "preview_audio_verified": outputs.get("preview_audio_verified", False),
    }


@router.get("/{slug}")
def get_assembly_state(
    slug: str, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    config = state.config()
    story_dir = _story_dir(config, slug)
    transcript_version, _t_num, transcript = _latest_versioned(
        config, story_dir, "transcript", "transcript.v1.json"
    )
    shotlist_version, _s_num, shotlist = _latest_versioned(
        config, story_dir, "shotlist", "shotlist.v1.json"
    )
    edit_plan_version, edit_plan = _latest_edit_plan(config, story_dir)
    assembly_dir = story_dir / "assembly"
    outputs = {
        "edit_plan": edit_plan_version is not None,
        "edl": (assembly_dir / "cuts.edl").is_file(),
        "srt": (assembly_dir / "subs.srt").is_file(),
        "missing_shots": (assembly_dir / "missing_shots.md").is_file(),
        "preview": (assembly_dir / "preview.mp4").is_file(),
    }
    return {
        "slug": slug,
        "transcript_version": transcript_version,
        "transcript": transcript,
        "shotlist_version": shotlist_version,
        "shotlist": shotlist,
        "edit_plan_version": edit_plan_version,
        "edit_plan": edit_plan,
        "missing_shots": _derive_missing(edit_plan, transcript),
        "outputs": outputs,
        "preview_available": outputs["preview"],
        "fps_options": [24, 25, 30, 50, 60],
    }


@router.put("/{slug}/transcript")
def save_transcript_version(
    slug: str, body: TranscriptSaveRequest, state: AppState = Depends(get_state)
) -> dict[str, Any]:
    config = state.config()
    story_dir = _story_dir(config, slug)
    transcript = body.transcript
    _validate_document(
        config, transcript, "transcript.v1.json", label="Transcript"
    )
    max_num = 0
    for path in story_dir.glob("transcript.v*.json"):
        match = VERSIONED_RE.fullmatch(path.name)
        if match and match.group(1) == "transcript":
            max_num = max(max_num, int(match.group(2)))
    next_num = max_num + 1
    path = story_dir / f"transcript.v{next_num}.json"
    atomic_write_json(path, transcript)
    commit_paths(config, [path], f"story: add {slug} transcript v{next_num}")
    version = f"v{next_num}"
    state.broker.publish(
        "story.transcript_updated",
        {"slug": slug, "version": version, "transcript": transcript},
    )
    return {"version": version, "transcript": transcript}


@router.post("/{slug}/build")
def build_assembly(
    slug: str,
    body: AssemblyBuildRequest | None = None,
    state: AppState = Depends(get_state),
) -> dict[str, Any]:
    config = state.config()
    story_dir = _story_dir(config, slug)
    request = body or AssemblyBuildRequest()

    transcript_version: str | None = None
    if request.transcript is not None:
        transcript = request.transcript
        _validate_document(
            config, transcript, "transcript.v1.json", label="Transcript"
        )
    else:
        transcript_version, _num, transcript = _latest_versioned(
            config, story_dir, "transcript", "transcript.v1.json"
        )
    if transcript is None:
        raise HTTPException(
            status_code=422,
            detail="No transcript provided and no stories/<slug>/transcript.vN.json found",
        )

    shotlist_version: str | None = None
    if request.shotlist is not None:
        shotlist = request.shotlist
        _validate_document(config, shotlist, "shotlist.v1.json", label="Shot list")
    else:
        shotlist_version, _num, shotlist = _latest_versioned(
            config, story_dir, "shotlist", "shotlist.v1.json"
        )
    if shotlist is None:
        raise HTTPException(
            status_code=422,
            detail="No shot list provided and no stories/<slug>/shotlist.vN.json found",
        )

    assets = (
        request.assets
        if request.assets is not None
        else _manifest_assets(config)
    )
    try:
        result = assemble_story(
            config,
            slug,
            transcript=transcript,
            shotlist=shotlist,
            assets=assets,
            fps=request.fps,
            narration_path=request.narration_path,
            strict_media=request.strict_media,
            render_preview=request.render_preview,
            preview_size=(request.preview_width, request.preview_height),
        )
    except AssemblyError as exc:
        raise HTTPException(
            status_code=422,
            detail={"message": str(exc), "code": type(exc).__name__},
        ) from exc

    raw_outputs = result["outputs"]
    paths_to_commit = [
        raw_outputs["edit_plan_path"],
        raw_outputs["edl_path"],
        raw_outputs["srt_path"],
        raw_outputs["missing_shots_path"],
    ]
    if raw_outputs.get("preview_path") is not None:
        paths_to_commit.append(raw_outputs["preview_path"])
    commit_paths(
        config,
        [path for path in paths_to_commit if Path(path).is_file()],
        f"assembly: build {slug} {raw_outputs['version']}",
    )

    summary = _outputs_summary(config, raw_outputs)
    response = {
        "slug": slug,
        "version": raw_outputs["version"],
        "edit_plan": result["edit_plan"],
        "missing_shots": result["missing_shots"],
        "outputs": summary,
        "preview_available": summary["preview"] is not None,
        "transcript_version": transcript_version,
        "shotlist_version": shotlist_version,
    }
    state.broker.publish(
        "assembly.built",
        {
            "slug": slug,
            "version": response["version"],
            "preview_status": summary["preview_status"],
            "missing_count": len(result["missing_shots"]),
        },
    )
    return response


@router.get("/{slug}/preview.mp4")
def get_assembly_preview(
    slug: str, state: AppState = Depends(get_state)
) -> FileResponse:
    config = state.config()
    story_dir = _story_dir(config, slug)
    path = story_dir / "assembly" / "preview.mp4"
    if not path.is_file():
        raise HTTPException(
            status_code=404, detail=f"No preview rendered for story {slug}"
        )
    return FileResponse(path, media_type="video/mp4")


@router.get("/{slug}/export")
def export_assembly_artifact(
    slug: str,
    fmt: str = Query(..., pattern=r"^(edl|fcpxml|srt)$"),
    state: AppState = Depends(get_state),
) -> PlainTextResponse:
    config = state.config()
    story_dir = _story_dir(config, slug)
    normalized = fmt.lower()
    if normalized == "fcpxml":
        raise HTTPException(
            status_code=501,
            detail="FCPXML export is deferred per design §14.3 ('later'); use EDL or SRT.",
        )
    file_map = {
        "edl": ("cuts.edl", "text/plain; charset=utf-8"),
        "srt": ("subs.srt", "text/plain; charset=utf-8"),
    }
    filename, media_type = file_map[normalized]
    path = story_dir / "assembly" / filename
    if not path.is_file():
        raise HTTPException(
            status_code=404,
            detail=f"No {normalized.upper()} exported yet for story {slug}",
        )
    return PlainTextResponse(
        content=path.read_text(encoding="utf-8"),
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{slug}.{normalized}"'
        },
    )
