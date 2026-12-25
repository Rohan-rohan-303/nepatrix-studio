"""Unverified factual-claim tagging for results (design §7.4 step 5)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from ..core.config import Config


SENTENCE_SPLIT_RE = re.compile(r"(?<=[\u0964!?\.])\s+|\n+")


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _claim_id(normalized_text: str) -> str:
    digest = hashlib.sha1(normalized_text.encode("utf-8")).hexdigest()[:10]
    return f"claim_{digest}"


def _facts_text(config: Config, job: dict[str, Any]) -> str:
    story_ref = job.get("story")
    if not isinstance(story_ref, str) or not story_ref.startswith("stories/"):
        return ""
    slug = story_ref.split("/", 1)[1]
    if not slug or "/" in slug or "\\" in slug:
        return ""
    facts_path = config.data_dir / "stories" / slug / "facts.md"
    if not facts_path.is_file():
        return ""
    try:
        return facts_path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _texts_from_value(value: Any) -> list[str]:
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    if isinstance(value, list):
        found: list[str] = []
        for item in value:
            if isinstance(item, str):
                if item.strip():
                    found.append(item.strip())
            elif isinstance(item, dict):
                found.extend(_texts_from_value(item.get("text")))
        return found
    return []


def extract_claim_texts(config: Config, job: dict[str, Any], output: Any) -> list[str]:
    """Return new/uncertain factual claims from a result output, preserving order."""
    raw: list[str] = []
    if isinstance(output, dict):
        # Explicit doubts or claims supplied by the model are always unverified.
        raw.extend(_texts_from_value(output.get("uncertain")))
        raw.extend(_texts_from_value(output.get("claims")))

        # For scripts, flag sentences not already present in verified facts.md.
        if isinstance(output.get("text"), str):
            facts_norm = _normalize(_facts_text(config, job)).casefold()
            for sentence in SENTENCE_SPLIT_RE.split(output["text"]):
                clean = sentence.strip()
                if not clean:
                    continue
                if _normalize(clean).casefold() in facts_norm:
                    continue
                raw.append(clean)

    seen: set[str] = set()
    claims: list[str] = []
    for item in raw:
        normalized = _normalize(item)
        if not normalized:
            continue
        key = normalized.casefold()
        if key in seen:
            continue
        seen.add(key)
        claims.append(normalized)
    return claims


def compute_claims(
    config: Config,
    job: dict[str, Any],
    output: Any,
    existing: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build result claims, preserving verified status for unchanged claim text."""
    previous = {
        _normalize(str(item.get("text", ""))).casefold(): item
        for item in (existing or [])
        if isinstance(item, dict) and item.get("text")
    }
    claims: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    for text in extract_claim_texts(config, job, output):
        claim_id = _claim_id(text)
        suffix = 1
        while claim_id in used_ids:
            suffix += 1
            claim_id = f"{_claim_id(text)}_{suffix}"
        used_ids.add(claim_id)
        key = text.casefold()
        prior = previous.get(key)
        if prior and prior.get("status") == "verified":
            claim: dict[str, Any] = {
                "id": claim_id,
                "text": text,
                "status": "verified",
            }
            if prior.get("verified_at"):
                claim["verified_at"] = prior["verified_at"]
        else:
            claim = {"id": claim_id, "text": text, "status": "unverified"}
        claims.append(claim)
    return claims


def unverified_count(claims: list[dict[str, Any]] | None) -> int:
    return sum(1 for item in (claims or []) if item.get("status") == "unverified")


__all__ = [
    "compute_claims",
    "extract_claim_texts",
    "unverified_count",
]
