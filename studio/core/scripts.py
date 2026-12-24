"""Script helpers: word count, duration estimate, versions, and diffs."""

from __future__ import annotations

import difflib
import re
from typing import Any

FILENAME_RE = re.compile(r"^script\.v([1-9][0-9]*)\.json$")
VERSION_RE = re.compile(r"^v([1-9][0-9]*)$")
WORDS_PER_SECOND = 2.5


def count_words(text: str) -> int:
    return len([token for token in re.split(r"\s+", text.strip()) if token])


def estimate_duration(word_count: int) -> float:
    """Rough speaking-time estimate in seconds (used until audio exists)."""
    return round(max(0, int(word_count)) / WORDS_PER_SECOND, 1)


def parse_version(value: str) -> int:
    match = VERSION_RE.fullmatch(value.strip().lower())
    if not match:
        raise ValueError(f"Invalid script version: {value!r}; expected v1, v2, ...")
    return int(match.group(1))


def version_label(number: int) -> str:
    return f"v{number}"


def script_to_lines(script: dict[str, Any]) -> list[str]:
    lines = [
        f"platform: {script['platform']}",
        f"language: {script['language']}",
        "hook:",
        script["hook"],
    ]
    for beat in script["beats"]:
        lines.append(f"beat {beat['name']}:")
        lines.extend(beat["text"].splitlines() or [""])
    lines.append("text:")
    lines.extend(script["text"].splitlines() or [""])
    based_on = script.get("based_on")
    lines.append(f"based_on: {based_on if based_on is not None else '-'}")
    lines.append(f"word_count: {script['word_count']}")
    lines.append(f"est_duration: {script['est_duration']}")
    return lines


def diff_scripts(
    a_label: str,
    b_label: str,
    a_script: dict[str, Any],
    b_script: dict[str, Any],
) -> dict[str, Any]:
    a_lines = script_to_lines(a_script)
    b_lines = script_to_lines(b_script)
    raw = list(
        difflib.unified_diff(
            a_lines,
            b_lines,
            fromfile=f"script.{a_label}.json",
            tofile=f"script.{b_label}.json",
            lineterm="",
        )
    )
    lines: list[dict[str, str]] = []
    for line in raw:
        if line.startswith(("+++", "---", "@@")):
            kind = "meta"
            text = line
        elif line.startswith("+"):
            kind = "add"
            text = line[1:]
        elif line.startswith("-"):
            kind = "remove"
            text = line[1:]
        elif line.startswith(" "):
            kind = "equal"
            text = line[1:]
        else:
            kind = "meta"
            text = line
        lines.append({"kind": kind, "text": text})
    return {
        "a": a_label,
        "b": b_label,
        "unified": "\n".join(raw),
        "lines": lines,
    }
