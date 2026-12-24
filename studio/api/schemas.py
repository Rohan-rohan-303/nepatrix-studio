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
