from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from studio.api.app import create_app
from studio.core.schemas import validate_with_schema
from studio.core.scripts import (
    count_words,
    diff_scripts,
    estimate_duration,
    parse_version,
    script_to_lines,
)


def make_client(workspace, fake_hf) -> TestClient:
    app = create_app(workspace.config, hf_factory=lambda cfg: fake_hf)
    return TestClient(app)


def create_story(client: TestClient, slug: str = "momo-ad") -> dict:
    response = client.post(
        "/api/stories",
        json={"slug": slug, "title": "Momo ad", "series": "labs"},
    )
    assert response.status_code == 201
    return response.json()


def script_payload(**overrides):
    data = {
        "platform": "tiktok",
        "language": "ne",
        "hook": "Momo ko asli kahani",
        "beats": [
            {"name": "Hook", "text": "Tapai ko momo ma ke chha?"},
            {"name": "Close", "text": "Comment ma bhana"},
        ],
        "text": "Tapai ko momo ma ke chha? Comment ma bhana.",
        "based_on": None,
    }
    data.update(overrides)
    return data


def test_script_helpers():
    assert count_words("  one two\nthree  ") == 3
    assert count_words("") == 0
    assert estimate_duration(5) == 2.0
    assert estimate_duration(0) == 0.0

    assert parse_version("v1") == 1
    assert parse_version("V12") == 12
    for bad in ("1", "v0", "v01", "vx", ""):
        with pytest.raises(ValueError):
            parse_version(bad)

    base = {
        "platform": "tiktok",
        "language": "ne",
        "hook": "Old hook",
        "beats": [{"name": "Hook", "text": "Beat old"}],
        "text": "Old body",
        "word_count": 2,
        "est_duration": 0.8,
        "based_on": None,
    }
    changed = dict(base, hook="New hook", text="New body", word_count=6, est_duration=2.4)
    assert script_to_lines(base)[0] == "platform: tiktok"
    diff = diff_scripts("v1", "v2", base, changed)
    assert diff["a"] == "v1" and diff["b"] == "v2"
    assert "@@" in diff["unified"]
    kinds = {line["kind"] for line in diff["lines"]}
    assert {"meta", "remove", "add"} <= kinds
    assert any(line["kind"] == "remove" and line["text"] == "Old hook" for line in diff["lines"])
    assert any(line["kind"] == "add" and line["text"] == "New hook" for line in diff["lines"])
    assert diff_scripts("v1", "v1", base, base)["lines"] == []


def test_scripts_list_create_archive_versions(workspace, fake_hf):
    app = create_app(workspace.config, hf_factory=lambda cfg: fake_hf)
    with TestClient(app) as client:
        create_story(client)
        assert client.get("/api/stories/momo-ad/scripts").json() == []

        before = workspace.git.unpushed_count()
        created = client.post("/api/stories/momo-ad/scripts", json=script_payload())
        assert created.status_code == 201
        v1 = created.json()
        assert v1["version"] == "v1"
        assert v1["script"]["platform"] == "tiktok"
        assert v1["script"]["language"] == "ne"
        assert v1["script"]["based_on"] is None
        assert v1["script"]["word_count"] == 9
        assert v1["script"]["est_duration"] == 3.6

        v1_path = workspace.data / "stories" / "momo-ad" / "scripts" / "script.v1.json"
        assert v1_path.is_file()
        on_disk_v1 = json.loads(v1_path.read_text(encoding="utf-8"))
        assert on_disk_v1 == v1["script"]
        validate_with_schema(on_disk_v1, workspace.data / "schemas" / "script.v1.json")
        assert workspace.git.unpushed_count() == before + 1
        assert "script v1" in workspace.git._run("log", "-1", "--pretty=%s").stdout

        second = client.post(
            "/api/stories/momo-ad/scripts",
            json=script_payload(
                hook="Naya hook",
                text="Naya script body with five words.",
                based_on="result-123",
                word_count=99,
                est_duration=42.5,
            ),
        )
        assert second.status_code == 201
        v2 = second.json()
        assert v2["version"] == "v2"
        assert v2["script"]["based_on"] == "result-123"
        assert v2["script"]["word_count"] == 99
        assert v2["script"]["est_duration"] == 42.5
        assert json.loads(v1_path.read_text(encoding="utf-8")) == on_disk_v1

        listing = client.get("/api/stories/momo-ad/scripts")
        assert listing.status_code == 200
        items = listing.json()
        assert [item["version"] for item in items] == ["v1", "v2"]
        assert items[0]["script"] == v1["script"]
        assert items[1]["script"] == v2["script"]

        # Empty based_on is normalized to null and passes schema validation.
        third = client.post(
            "/api/stories/momo-ad/scripts",
            json=script_payload(based_on=""),
        )
        assert third.status_code == 201
        assert third.json()["version"] == "v3"
        assert third.json()["script"]["based_on"] is None

        assert client.get("/api/stories/missing/scripts").status_code == 404


def test_script_diff_and_validation(workspace, fake_hf):
    with make_client(workspace, fake_hf) as client:
        create_story(client)
        client.post("/api/stories/momo-ad/scripts", json=script_payload()).raise_for_status()
        client.post(
            "/api/stories/momo-ad/scripts",
            json=script_payload(hook="New hook", text="Brand new body words here."),
        ).raise_for_status()

        diff = client.get(
            "/api/stories/momo-ad/diff", params={"a": "v1", "b": "v2"}
        )
        assert diff.status_code == 200
        body = diff.json()
        assert body["a"] == "v1"
        assert body["b"] == "v2"
        assert "--- script.v1.json" in body["unified"]
        assert "+++ script.v2.json" in body["unified"]
        assert any(
            line["kind"] == "remove" and line["text"] == "Momo ko asli kahani"
            for line in body["lines"]
        )
        assert any(
            line["kind"] == "add" and line["text"] == "New hook"
            for line in body["lines"]
        )

        same = client.get("/api/stories/momo-ad/diff", params={"a": "v1", "b": "v1"})
        assert same.status_code == 200
        assert same.json()["lines"] == []
        assert same.json()["unified"] == ""

        assert (
            client.get(
                "/api/stories/momo-ad/diff", params={"a": "v1", "b": "v9"}
            ).status_code
            == 404
        )
        assert (
            client.get(
                "/api/stories/momo-ad/diff", params={"a": "v0", "b": "v1"}
            ).status_code
            == 422
        )
        assert (
            client.get(
                "/api/stories/momo-ad/diff", params={"a": "1", "b": "v2"}
            ).status_code
            == 422
        )
        assert client.get("/api/stories/momo-ad/diff", params={"a": "v1"}).status_code == 422
        assert (
            client.get(
                "/api/stories/missing/diff", params={"a": "v1", "b": "v2"}
            ).status_code
            == 404
        )

        assert (
            client.post("/api/stories/momo-ad/scripts", json=script_payload(text="")).status_code
            == 422
        )
        assert (
            client.post(
                "/api/stories/momo-ad/scripts", json=script_payload(platform="")
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/stories/momo-ad/scripts",
                json=script_payload(beats=[{"name": "", "text": "x"}]),
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/stories/momo-ad/scripts",
                json=script_payload(extra="nope"),
            ).status_code
            == 422
        )


def test_sources_and_facts_roundtrip(workspace, fake_hf):
    app = create_app(workspace.config, hf_factory=lambda cfg: fake_hf)
    captured = []
    original_publish = app.state.studio_state.broker.publish

    def capture(event_type, data=None):
        event = original_publish(event_type, data)
        captured.append(event)
        return event

    app.state.studio_state.broker.publish = capture  # type: ignore[method-assign]

    with TestClient(app) as client:
        create_story(client)
        initial = client.get("/api/stories/momo-ad/sources")
        assert initial.status_code == 200
        assert initial.json() == {"sources": [], "facts": ""}

        source = {
            "url": "https://example.com/report",
            "publisher": "Example News",
            "published_at": "2026-12-20",
            "type": "primary",
            "verified": True,
            "notes": "Owner interview",
        }
        before = workspace.git.unpushed_count()
        saved = client.put(
            "/api/stories/momo-ad/sources", json={"sources": [source]}
        )
        assert saved.status_code == 200
        assert saved.json() == {"sources": [source], "facts": ""}

        sources_path = workspace.data / "stories" / "momo-ad" / "sources.json"
        assert json.loads(sources_path.read_text(encoding="utf-8")) == [source]
        validate_with_schema(
            [source], workspace.data / "schemas" / "sources.v1.json"
        )
        assert workspace.git.unpushed_count() == before + 1

        fetched = client.get("/api/stories/momo-ad/sources")
        assert fetched.status_code == 200
        assert fetched.json()["sources"] == [source]

        facts_text = "# Verified facts\n\n- Momo originated in Nepal.\n"
        facts = client.put(
            "/api/stories/momo-ad/facts", json={"facts": facts_text}
        )
        assert facts.status_code == 200
        assert facts.json() == {"facts": facts_text}
        facts_path = workspace.data / "stories" / "momo-ad" / "facts.md"
        assert facts_path.read_text(encoding="utf-8") == facts_text

        fetched = client.get("/api/stories/momo-ad/sources")
        assert fetched.json() == {"sources": [source], "facts": facts_text}

        # Replacing with an empty list is valid.
        cleared = client.put(
            "/api/stories/momo-ad/sources", json={"sources": []}
        )
        assert cleared.status_code == 200
        assert cleared.json()["sources"] == []

        invalid_source = dict(source, type="blog")
        bad = client.put(
            "/api/stories/momo-ad/sources", json={"sources": [invalid_source]}
        )
        assert bad.status_code == 422

        missing_url = {k: v for k, v in source.items() if k != "url"}
        assert (
            client.put(
                "/api/stories/momo-ad/sources", json={"sources": [missing_url]}
            ).status_code
            == 422
        )

        empty_date = dict(source, published_at="")
        empty_date_response = client.put(
            "/api/stories/momo-ad/sources", json={"sources": [empty_date]}
        )
        assert empty_date_response.status_code == 422
        assert empty_date_response.json()["detail"]["errors"]

        assert (
            client.put(
                "/api/stories/momo-ad/sources",
                json={"sources": [dict(source, extra="nope")]},
            ).status_code
            == 422
        )
        assert client.get("/api/stories/missing/sources").status_code == 404
        assert (
            client.put(
                "/api/stories/missing/facts", json={"facts": "x"}
            ).status_code
            == 404
        )

    event_types = [event.type for event in captured]
    assert event_types.count("story.sources_updated") == 2
    assert event_types.count("story.facts_updated") == 1
