from __future__ import annotations

import asyncio
import shutil
import uuid
from pathlib import Path

import pytest

from config import AgentConfig
from core.agent_service import (
    AgentService,
    WEB_READONLY_TOOL_NAMES,
    WebReadOnlyUI,
)
from tools.registry import ToolRegistry


@pytest.fixture
def work_dir() -> Path:
    path = Path("tests") / f".agent-service-{uuid.uuid4().hex}"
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


def _schema_names(registry) -> set[str]:
    return {
        schema["function"]["name"]
        for schema in registry.get_schemas()
    }


def test_filtered_registry_hides_every_non_allowlisted_tool() -> None:
    source = ToolRegistry()
    filtered = source.filtered(WEB_READONLY_TOOL_NAMES)

    assert _schema_names(filtered) == WEB_READONLY_TOOL_NAMES
    assert set(filtered.handlers) == WEB_READONLY_TOOL_NAMES
    assert filtered.get_handler("exec_bash") is None
    assert filtered.get_handler("read_file") is None
    assert filtered.get_handler("list_dir") is None

    with pytest.raises(ValueError, match="not allowed"):
        asyncio.run(filtered.call("exec_bash", cmd="echo unsafe"))


class FakeLoop:
    instances: list["FakeLoop"] = []

    def __init__(self, config, **kwargs) -> None:
        self.registry = kwargs["registry"]
        self.ui = kwargs["ui"]
        self.event_sink = kwargs["event_sink"]
        self.allowed_tool_names = kwargs["allowed_tool_names"]
        self.initialized = False
        FakeLoop.instances.append(self)

    async def initialize(self) -> None:
        self.initialized = True

    async def handle_message(self, content, state) -> str:
        self.event_sink.emit("assistant.delta", {"text": "readonly answer"})
        state.messages.append({"role": "user", "content": content})
        return "readonly answer"


def test_agent_service_runs_serialized_readonly_turn(work_dir: Path) -> None:
    events: list[tuple[str, str | None, str, dict]] = []
    results: list[tuple[str, str, str | None, str | None]] = []

    async def exercise() -> None:
        service = AgentService(
            _config(work_dir),
            publisher=lambda *args: events.append(args),
            result_callback=lambda *args: results.append(args),
            loop_factory=FakeLoop,
        )
        service.create_session("session-1")
        request_id = service.submit_message("session-1", "inspect disk")
        context = service.get_session("session-1")
        assert context is not None
        task = context.active_task
        assert task is not None
        await task

        assert request_id
        assert context.state.permission_mode == "plan"
        assert results == [
            ("session-1", request_id, "readonly answer", None)
        ]
        assert [event[2] for event in events] == [
            "message.accepted",
            "assistant.delta",
            "assistant.completed",
        ]

        loop = FakeLoop.instances[-1]
        assert loop.initialized is True
        assert loop.allowed_tool_names == WEB_READONLY_TOOL_NAMES
        assert _schema_names(loop.registry) == WEB_READONLY_TOOL_NAMES
        await service.close()

    asyncio.run(exercise())


def test_web_ui_rejects_terminal_confirmation() -> None:
    ui = WebReadOnlyUI()

    with pytest.raises(RuntimeError, match="cannot confirm"):
        asyncio.run(ui.confirm("continue?"))
    with pytest.raises(RuntimeError, match="cannot confirm"):
        asyncio.run(ui.confirm_tool_execution("exec_bash", {}, None))
