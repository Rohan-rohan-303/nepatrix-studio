from __future__ import annotations

import asyncio
import json
import threading
import time

from fastapi.testclient import TestClient

from studio.api.app import create_app
from studio.api.events import EventBroker, format_sse


def test_format_sse():
    text = format_sse("story.created", {"slug": "momo", "title": "Momo"})
    assert text.startswith("event: story.created\ndata: ")
    assert text.endswith("\n\n")
    payload = json.loads(text.split("data: ", 1)[1].strip())
    assert payload == {"type": "story.created", "data": {"slug": "momo", "title": "Momo"}}

    sanitized = format_sse("bad\r\nevent", {})
    assert sanitized.startswith("event: bad  event\n")


def test_event_broker_fanout_thread_safe():
    broker = EventBroker()
    received: list = []

    async def scenario():
        q1 = broker.register()
        q2 = broker.register()
        assert broker.subscriber_count == 2

        def publish_from_thread():
            broker.publish("story.moved", {"slug": "s1", "to_status": "READY"})

        thread = threading.Thread(target=publish_from_thread)
        thread.start()
        thread.join()

        e1 = await asyncio.wait_for(q1.get(), timeout=1)
        e2 = await asyncio.wait_for(q2.get(), timeout=1)
        received.extend([e1, e2])

        broker.unregister(q1)
        broker.unregister(q2)
        assert broker.subscriber_count == 0
        # Publishing with no subscribers is a harmless no-op.
        broker.publish("sync.completed", {"ok": True})

    asyncio.run(scenario())
    assert len(received) == 2
    assert received[0].type == "story.moved"
    assert received[0].data == {"slug": "s1", "to_status": "READY"}
    assert received[0].at.endswith("Z")


def _read_sse_event(lines):
    event_name = None
    data = None
    for line in lines:
        if line.startswith("event: "):
            event_name = line[len("event: ") :]
        elif line.startswith("data: "):
            data = json.loads(line[len("data: ") :])
            break
    return event_name, data


def test_sse_endpoint_streams_connected_and_live_events(workspace, fake_hf):
    app = create_app(workspace.config, hf_factory=lambda cfg: fake_hf)
    with TestClient(app) as client:
        with client.stream("GET", "/api/events") as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            lines = response.iter_lines()
            name, data = _read_sse_event(lines)
            assert name == "connected"
            assert data["data"]["ok"] is True

            # Publishing from another thread must wake the SSE stream.
            publisher = threading.Thread(
                target=app.state.studio_state.broker.publish,
                args=("story.created", {"slug": "momo"}),
            )
            publisher.start()
            publisher.join()

            name, data = _read_sse_event(lines)
            assert name == "story.created"
            assert data["data"]["slug"] == "momo"
            assert data["data"]["type"] == "story.created"
            assert data["data"]["at"].endswith("Z")

        # Give the server a moment to run generator cleanup.
        deadline = time.time() + 2
        while (
            app.state.studio_state.broker.subscriber_count
            and time.time() < deadline
        ):
            time.sleep(0.01)
        assert app.state.studio_state.broker.subscriber_count == 0


def test_mutating_endpoints_publish_events(workspace, fake_hf):
    app = create_app(workspace.config, hf_factory=lambda cfg: fake_hf)
    broker = app.state.studio_state.broker
    captured: list = []
    original_publish = broker.publish

    def capture(event_type, data=None):
        event = original_publish(event_type, data)
        captured.append(event)
        return event

    broker.publish = capture  # type: ignore[method-assign]
    with TestClient(app) as client:
        client.post(
            "/api/stories", json={"slug": "event-story", "title": "Event"}
        ).raise_for_status()
        client.patch(
            "/api/stories/event-story", json={"gates": {"facts_verified": True}}
        ).raise_for_status()
        client.post(
            "/api/stories/event-story/move", json={"status": "SCRIPTING"}
        ).raise_for_status()

        source = workspace.tmp / "event.bin"
        source.write_bytes(b"event media")
        from studio.sync import engine

        engine.add_file(
            workspace.config,
            source,
            dest="stories/event-story/raw/event.bin",
        )
        client.post("/api/storage/pin", json={"story": "event-story"}).raise_for_status()

    types = [event.type for event in captured]
    assert types == [
        "story.created",
        "story.updated",
        "story.moved",
        "storage.pin",
    ]
    moved = captured[2]
    assert moved.data["from_status"] == "IDEA"
    assert moved.data["to_status"] == "SCRIPTING"
