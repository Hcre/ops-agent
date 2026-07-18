from __future__ import annotations

import shutil
import asyncio
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.app import _format_sse, create_app
from config import AgentConfig
from managers.audit_logger import AuditLogger
from managers.task_manager import TaskManager


@pytest.fixture
def work_dir() -> Path:
    path = Path("tests") / f".web-api-{uuid.uuid4().hex}"
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _config(work_dir: Path) -> AgentConfig:
    return AgentConfig(
        db_path=str(work_dir / "ops-agent-test.db"),
        audit_dir=str(work_dir / "audit"),
        skills_dir=str(work_dir / "skills"),
    )


def test_health_and_public_config_do_not_require_api_key(work_dir: Path) -> None:
    client = TestClient(create_app(_config(work_dir)))

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["features"]["agent_execution"] is False

    public_config = client.get("/api/config")
    assert public_config.status_code == 200
    assert "api_key" not in str(public_config.json()).lower()


def test_session_message_round_trip_is_explicitly_non_executing(work_dir: Path) -> None:
    client = TestClient(create_app(_config(work_dir)))
    created = client.post("/api/sessions", json={"mode": "plan"})
    session_id = created.json()["id"]

    received = client.post(
        f"/api/sessions/{session_id}/messages",
        json={"content": "check disk usage"},
    )
    assert received.status_code == 202
    assert received.json()["execution_enabled"] is False

    session = client.get(f"/api/sessions/{session_id}")
    assert session.json()["messages"][0]["content"] == "check disk usage"


def test_tasks_and_audit_expose_existing_persisted_state(work_dir: Path) -> None:
    config = _config(work_dir)
    TaskManager(config).create_task("inspect disk", risk_level="LOW")
    auditor = AuditLogger(Path(config.audit_dir), "session-1")
    auditor.log(
        phase="receive",
        outcome="success",
        turn_id=1,
        source="core",
        initiator="user",
        detail={"message": "inspect disk"},
    )

    client = TestClient(create_app(config))
    tasks = client.get("/api/tasks")
    assert tasks.status_code == 200
    assert tasks.json()["items"][0]["title"] == "inspect disk"

    audit = client.get("/api/audit", params={"session_id": "session-1"})
    assert audit.status_code == 200
    assert audit.json()["records"][0]["phase"] == "receive"


def test_rejects_invalid_filters_and_missing_sessions(work_dir: Path) -> None:
    client = TestClient(create_app(_config(work_dir)))

    assert client.get("/api/tasks", params={"status": "unknown"}).status_code == 400
    assert client.get("/api/audit", params={"session_id": ".."}).status_code == 400
    assert client.get("/api/sessions/missing").status_code == 404


def test_built_frontend_is_served_as_spa(work_dir: Path, monkeypatch) -> None:
    web_dist = work_dir / "dist"
    assets = web_dist / "assets"
    assets.mkdir(parents=True)
    (web_dist / "index.html").write_text(
        "<!doctype html><title>OpsAgent Console</title>",
        encoding="utf-8",
    )
    (assets / "app.js").write_text("window.opsAgent = true;", encoding="utf-8")
    monkeypatch.setattr("api.app.WEB_DIST", web_dist)

    client = TestClient(create_app(_config(work_dir)))
    root = client.get("/")
    assert root.status_code == 200
    assert "OpsAgent Console" in root.text
    assert client.get("/workspace").status_code == 200
    assert client.get("/assets/app.js").status_code == 200
    assert client.get("/api/missing").status_code == 404


class FakeAgentService:
    def __init__(self, config, *, publisher, result_callback) -> None:
        self.publisher = publisher
        self.result_callback = result_callback
        self.sessions: set[str] = set()

    def create_session(self, session_id: str) -> None:
        self.sessions.add(session_id)

    def submit_message(self, session_id: str, content: str) -> str:
        assert session_id in self.sessions
        assert content
        return "request-1"

    async def close(self) -> None:
        return None


def test_readonly_message_receipt_busy_guard_and_event_replay(
    work_dir: Path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("OPS_WEB_AGENT_MODE", "readonly")
    app = create_app(
        _config(work_dir),
        agent_service_factory=FakeAgentService,
    )

    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["features"]["agent_execution"] is True
        assert health["features"]["command_execution"] is False

        created = client.post("/api/sessions", json={"mode": "plan"}).json()
        session_id = created["id"]
        assert created["capability_mode"] == "readonly"

        receipt = client.post(
            f"/api/sessions/{session_id}/messages",
            json={"content": "inspect disk"},
        )
        assert receipt.status_code == 202
        assert receipt.json()["agent_enabled"] is True
        assert receipt.json()["command_execution_enabled"] is False

        busy = client.post(
            f"/api/sessions/{session_id}/messages",
            json={"content": "second turn"},
        )
        assert busy.status_code == 409

        runtime = app.state.runtime
        runtime.publish_event(
            session_id,
            "request-1",
            "assistant.delta",
            {"text": "safe answer"},
        )

        async def read_replay() -> list[dict]:
            stream = runtime.iter_events(session_id)
            events = [
                await stream.__anext__(),
                await stream.__anext__(),
            ]
            await stream.aclose()
            return events

        events = asyncio.run(read_replay())
        assert [event["event"] for event in events] == [
            "session.ready",
            "assistant.delta",
        ]
        assert events[1]["payload"] == {"text": "safe answer"}
        assert "reasoning_content" not in str(events)


def test_sse_formatter_uses_named_event_and_json_payload() -> None:
    rendered = _format_sse(
        {
            "sequence": 7,
            "event": "assistant.delta",
            "payload": {"text": "ok"},
        }
    )
    assert rendered.startswith("id: 7\nevent: assistant.delta\n")
    assert '"text":"ok"' in rendered
    assert rendered.endswith("\n\n")
