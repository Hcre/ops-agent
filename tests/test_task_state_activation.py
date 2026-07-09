from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import os
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import AgentConfig
from core.agent_loop import AgentLoop, LoopState
from core.system_prompt import SystemPromptBuilder
from managers.task_manager import TaskManager


def _config():
    db_path = Path(os.environ.get("TEMP", ".")) / f"task_state_test_{uuid.uuid4().hex}.db"
    return replace(AgentConfig(), db_path=str(db_path)), db_path


def _cleanup_db(db_path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        path = Path(str(db_path) + suffix)
        if path.exists():
            path.unlink()


def test_task_manager_persists_success_lifecycle():
    config, db_path = _config()
    tm = TaskManager(config)

    task = tm.create_task("diagnose disk pressure", risk_level="MEDIUM")
    task = tm.transition(task.id, "running", op_id="op123")
    task = tm.transition(task.id, "success")

    reloaded = TaskManager(config)
    restored = reloaded.get_task(task.id)

    assert restored is not None
    assert restored.title == "diagnose disk pressure"
    assert restored.status == "success"
    assert restored.risk_level == "MEDIUM"
    assert restored.op_id == "op123"
    _cleanup_db(db_path)


def test_task_manager_persists_blocked_lifecycle():
    config, db_path = _config()
    tm = TaskManager(config)

    task = tm.create_task("dangerous cleanup request")
    task = tm.transition(task.id, "blocked")

    reloaded = TaskManager(config)
    restored = reloaded.get_task(task.id)

    assert restored is not None
    assert restored.status == "blocked"
    _cleanup_db(db_path)


def test_agent_loop_task_helpers_create_transition_and_summarize():
    config, db_path = _config()
    loop = AgentLoop.__new__(AgentLoop)
    loop._task_mgr = TaskManager(config)
    state = LoopState(messages=[], session_id="session-test")

    task = loop._start_user_task("  check   system logs for auth failures  ", state)
    assert task is not None
    assert state.active_task_id == task.id
    assert loop._task_mgr.get_task(task.id).status == "pending"

    loop._transition_task(task, state, "running")
    assert loop._task_mgr.get_task(task.id).status == "running"

    loop._transition_task(task, state, "success")
    assert loop._task_mgr.get_task(task.id).status == "success"

    reloaded = TaskManager(config)
    assert reloaded.get_task(task.id).status == "success"
    assert task.id in state.task_summary
    assert "check system logs" in state.task_summary
    _cleanup_db(db_path)


def test_agent_loop_task_summary_is_capped():
    config, db_path = _config()
    loop = AgentLoop.__new__(AgentLoop)
    loop._task_mgr = TaskManager(config)

    for i in range(7):
        loop._task_mgr.create_task(f"task {i}")

    summary = loop._build_task_status_section(limit=3)

    lines = [line for line in summary.splitlines() if line.strip()]
    assert len(lines) == 3
    assert all(": pending" in line for line in lines)
    _cleanup_db(db_path)


def test_system_prompt_includes_dynamic_task_summary():
    config, db_path = _config()
    builder = SystemPromptBuilder(config)
    state = LoopState(messages=[], session_id="session-test")
    state.task_summary = "- abc123: running ? inspect disk"

    reminder = builder.build_reminder(state, perception="")

    assert "### 任务状态" in reminder
    assert "abc123: running" in reminder
    _cleanup_db(db_path)
