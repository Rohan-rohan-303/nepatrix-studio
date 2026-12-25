"""Pydantic request models for the Studio API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StoryCreate(APIModel):
    slug: str = Field(..., pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    title: str = Field(..., min_length=1)
    series: str = Field("default", min_length=1)
    status: str = "IDEA"
    priority: int = Field(0, ge=0)
    platforms: list[str] = Field(default_factory=list)
    owner: str | None = Field(None, min_length=1)
    gates: dict[str, Any] = Field(default_factory=dict)
    confidential: bool = False
    killed_reason: str | None = None


class StoryUpdate(APIModel):
    title: str | None = Field(None, min_length=1)
    series: str | None = Field(None, min_length=1)
    priority: int | None = Field(None, ge=0)
    platforms: list[str] | None = None
    owner: str | None = Field(None, min_length=1)
    gates: dict[str, Any] | None = None
    confidential: bool | None = None


class MoveRequest(APIModel):
    status: str
    reason: str | None = None
    killed_reason: str | None = None


class StorageRequest(APIModel):
    paths: list[str] | None = None
    story: str | None = Field(None, min_length=1)
    owner: str | None = Field(None, min_length=1)


class BeatIn(APIModel):
    name: str = Field(..., min_length=1)
    text: str = ""


class ScriptCreate(APIModel):
    platform: str = Field(..., min_length=1)
    language: str = Field("ne", min_length=1)
    hook: str = ""
    beats: list[BeatIn] = Field(default_factory=list)
    text: str = Field(..., min_length=1)
    based_on: str | None = None
    word_count: int | None = Field(None, ge=0)
    est_duration: float | None = Field(None, ge=0)


class SourceItem(APIModel):
    url: str = Field(..., min_length=1)
    publisher: str = Field(..., min_length=1)
    published_at: str | None = None
    type: Literal["primary", "secondary", "discovery"] = "primary"
    verified: bool = False
    notes: str | None = None


class SourcesUpdate(APIModel):
    sources: list[SourceItem]


class FactsUpdate(APIModel):
    facts: str


class JobInputIn(APIModel):
    kind: Literal["text", "blob"]
    ref: str = Field(..., min_length=1)
    name: str | None = Field(None, min_length=1)
    path: str | None = Field(None, min_length=1)


class JobCreate(APIModel):
    type: str = Field(..., min_length=1)
    story: str | None = None
    inputs: list[JobInputIn] | None = None
    prompt: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    output_schema: str | None = None
    constraints: dict[str, Any] | None = None


class JobClaimRequest(APIModel):
    runner: str = Field(..., min_length=1)
    push: bool = True


class JobSubmitArtifactIn(APIModel):
    sha256: str = Field(..., pattern=r"^[a-f0-9]{64}$")
    path: str = Field(..., min_length=1)
    ai_generated: bool = False


class JobSubmitRequest(APIModel):
    runner: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    output: Any
    artifacts: list[JobSubmitArtifactIn] = Field(default_factory=list)
    cost_npr: float = Field(0.0, ge=0)
    notes: str | None = None
    push: bool = True


class JobFailRequest(APIModel):
    error: str = Field(..., min_length=1)
    push: bool = False


class JobReopenRequest(APIModel):
    reason: str | None = None
    push: bool = False


class JobImportResultRequest(APIModel):
    text: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    runner: str | None = None
    notes: str | None = None


class ResultAcceptRequest(APIModel):
    output: Any = None


class ResultRejectRequest(APIModel):
    reason: str = Field(..., min_length=1)
    reopen: bool = False


class ClaimUpdateRequest(APIModel):
    verified: bool


class AssemblyBuildRequest(APIModel):
    fps: int = Field(30, ge=1)
    narration_path: str | None = None
    transcript: dict[str, Any] | None = None
    shotlist: dict[str, Any] | None = None
    assets: list[dict[str, Any]] | None = None
    strict_media: bool = False
    render_preview: bool = True
    preview_width: int = Field(640, ge=16, le=3840)
    preview_height: int = Field(360, ge=16, le=3840)


class TranscriptSaveRequest(APIModel):
    transcript: dict[str, Any]
