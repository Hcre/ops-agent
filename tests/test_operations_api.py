from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from api.operations import OperationsService
from config import AgentConfig
from perception.collector import HostRaw, RawSnapshot, SectionState
from perception.filter import PerceptionResult


class FakeAggregator:
    def __init__(self) -> None:
        self.calls = 0
        self.raw: RawSnapshot | None = None

    async def snapshot(self) -> PerceptionResult:
        self.calls += 1
        self.raw = RawSnapshot(
            timestamp=1700000000.0 + self.calls,
            load_avg=(0.1, 0.2, 0.3),
            mem_total_b=1000,
            mem_avail_b=500,
            swap_total_b=0,
            swap_used_b=0,
            disks=[],
            processes=[],
            networks=[],
            log_errors=[],
            errors={"logs": "journalctl is not installed"},
            host=HostRaw(
                hostname="kylin",
                os_name="Kylin",
                os_version="V11",
                kernel="6.6",
                architecture="loongarch64",
                uptime_seconds=50,
                cpu_count=4,
            ),
            sections={
                "host": SectionState(source="python-platform"),
                "logs": SectionState(
                    "unavailable",
                    "journalctl",
                    "tool_unavailable",
                    "journalctl is not installed",
                ),
            },
        )
        return PerceptionResult(
            timestamp=self.raw.timestamp,
            alerts=[],
            all_alerts=[],
            has_change=False,
            baseline_age_s=0,
        )

    def get_last_snapshot(self) -> RawSnapshot | None:
        return self.raw


class FakeCompletions:
    def __init__(self) -> None:
        self.calls = 0

    async def create(self, **kwargs):
        self.calls += 1
        assert "tools" not in kwargs
        assert "command" not in str(kwargs)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=(
                            "## 当前事实\nCPU 数据正常。\n\n"
                            "## 需要关注\n日志工具不可用。\n\n"
                            "## 建议下一步\n确认 journalctl 可用性。"
                        )
                    )
                )
            ]
        )


class FakeClient:
    completions = FakeCompletions()

    def __init__(self, **kwargs) -> None:
        assert kwargs["api_key"] == "model-secret"
        self.chat = SimpleNamespace(completions=self.completions)


@pytest.fixture
def configured_app(monkeypatch):
    work_dir = Path("tests") / f".operations-{uuid.uuid4().hex}"
    work_dir.mkdir()
    try:
        config = AgentConfig(
            db_path=str(work_dir / "ops.db"),
            audit_dir=str(work_dir / "audit"),
            skills_dir=str(work_dir / "skills"),
        )
        profile = config.get_model_profile()
        monkeypatch.setenv(profile["api_key_env"], "model-secret")
        monkeypatch.setenv("OPS_WEB_ADMIN_TOKEN", "admin-secret")
        aggregator = FakeAggregator()
        app = create_app(config)
        app.state.runtime.operations = OperationsService(
            config,
            aggregator=aggregator,
            client_factory=FakeClient,
        )
        yield app, aggregator, work_dir
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def test_snapshot_is_cached_and_partial_sections_are_explicit(configured_app) -> None:
    app, aggregator, _ = configured_app
    with TestClient(app) as client:
        first = client.get("/api/operations/snapshot")
        second = client.get("/api/operations/snapshot")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["snapshot_id"] == second.json()["snapshot_id"]
    assert aggregator.calls == 1
    assert first.json()["overall_status"] == "partial"
    assert first.json()["sections"]["logs"]["status"] == "unavailable"
    assert "command" not in str(first.json()).lower()


def test_force_refresh_has_a_two_second_floor(configured_app) -> None:
    app, aggregator, _ = configured_app
    with TestClient(app) as client:
        first = client.get("/api/operations/snapshot")
        forced = client.get("/api/operations/snapshot", params={"force": "true"})
        app.state.runtime.operations._force_floor = 0
        refreshed = client.get("/api/operations/snapshot", params={"force": "true"})

    assert first.json()["snapshot_id"] == forced.json()["snapshot_id"]
    assert refreshed.json()["snapshot_id"] != first.json()["snapshot_id"]
    assert aggregator.calls == 2


def test_interpretation_requires_admin_token_and_allowed_origin(
    configured_app,
) -> None:
    app, _, _ = configured_app
    with TestClient(app) as client:
        snapshot_id = client.get("/api/operations/snapshot").json()["snapshot_id"]
        missing = client.post(
            "/api/operations/snapshot/interpret",
            json={"snapshot_id": snapshot_id},
        )
        denied_origin = client.post(
            "/api/operations/snapshot/interpret",
            json={"snapshot_id": snapshot_id},
            headers={
                "X-Ops-Admin-Token": "admin-secret",
                "Origin": "https://evil.example",
            },
        )

    assert missing.status_code == 401
    assert denied_origin.status_code == 403


def test_interpretation_is_cached_and_audit_is_redacted(configured_app) -> None:
    app, _, tmp_path = configured_app
    FakeClient.completions.calls = 0
    headers = {
        "X-Ops-Admin-Token": "admin-secret",
        "Origin": "http://127.0.0.1:8000",
    }
    with TestClient(app) as client:
        snapshot_id = client.get("/api/operations/snapshot").json()["snapshot_id"]
        first = client.post(
            "/api/operations/snapshot/interpret",
            json={"snapshot_id": snapshot_id},
            headers=headers,
        )
        second = client.post(
            "/api/operations/snapshot/interpret",
            json={"snapshot_id": snapshot_id},
            headers=headers,
        )

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["cached"] is False
    assert second.json()["cached"] is True
    assert FakeClient.completions.calls == 1
    audit = (tmp_path / "audit" / "web-operations.jsonl").read_text(
        encoding="utf-8"
    )
    assert "admin-secret" not in audit
    assert "model-secret" not in audit
    assert "journalctl is not installed" not in audit
