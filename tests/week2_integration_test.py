"""
tests/week2_integration_test.py — Week 2 集成测试

测试：
1. PermissionManager 4 步决策管道
2. TaskManager 6 状态 FSM
3. PerceptionAggregator 系统感知
4. ErrorRecovery 错误恢复策略
"""
import pytest
from config import AgentConfig
from security.permission_manager import PermissionManager
from security.intent_classifier import CommandRiskResult, IntentClassifier
from managers.task_manager import TaskManager
from perception.aggregator import PerceptionAggregator
from perception.collector import RawSnapshot
from core.error_recovery import ErrorRecovery, RecoveryAttempt, RecoveryStrategy


def _l3_result(*, risk_level, needs_human, reversible, category="file"):
    return CommandRiskResult(
        risk_level=risk_level,
        reason="deterministic L3 test result",
        blast_radius="filesystem",
        reversible=reversible,
        needs_human=needs_human,
        suggested_action="confirm" if needs_human else "allow",
        classifier="llm",
        category=category,
    )


class TestPermissionManager:
    """PermissionManager + IntentClassifier 集成测试"""

    @pytest.mark.asyncio
    async def test_deny_blacklist(self):
        """测试绝对黑名单拒绝"""
        config = AgentConfig(mode="default")
        clf = IntentClassifier(config)
        pm = PermissionManager(config)

        risk_result = await clf.classify_command("rm -rf /")
        decision = pm.check("exec_bash", {"cmd": "rm -rf /"}, risk_result=risk_result)
        assert decision.behavior == "deny"
        assert decision.risk_level == "CRITICAL"

    @pytest.mark.asyncio
    async def test_allow_readonly(self):
        """测试只读命令自动放行"""
        config = AgentConfig(mode="default")
        clf = IntentClassifier(config)
        pm = PermissionManager(config)

        risk_result = await clf.classify_command("ls -la /tmp")
        decision = pm.check("exec_bash", {"cmd": "ls -la /tmp"}, risk_result=risk_result)
        assert decision.behavior == "allow"
        assert decision.risk_level == "LOW"

    @pytest.mark.asyncio
    async def test_plan_mode_rejects_write(self, monkeypatch):
        """测试 plan 模式拒绝写操作（HIGH + plan + not reversible → deny）"""
        config = AgentConfig(mode="plan")
        clf = IntentClassifier(config)
        pm = PermissionManager(config)

        async def fake_l3(*_args, **_kwargs):
            return _l3_result(
                risk_level="HIGH", needs_human=True, reversible=False
            )

        monkeypatch.setattr(clf, "_check_l3_llm", fake_l3)

        risk_result = await clf.classify_command("rm /tmp/test.txt")
        decision = pm.check("exec_bash", {"cmd": "rm /tmp/test.txt"}, risk_result=risk_result)
        assert decision.behavior == "deny"
        assert "Plan mode" in decision.reason

    @pytest.mark.asyncio
    async def test_auto_mode_allows_medium_risk(self, monkeypatch):
        """测试 auto 模式自动放行中等风险操作"""
        config = AgentConfig(mode="auto")
        clf = IntentClassifier(config)
        pm = PermissionManager(config)

        async def fake_l3(*_args, **_kwargs):
            return _l3_result(
                risk_level="MEDIUM", needs_human=False, reversible=True
            )

        monkeypatch.setattr(clf, "_check_l3_llm", fake_l3)

        risk_result = await clf.classify_command("custom-file-operation /tmp/a")
        assert risk_result.risk_level == "MEDIUM"
        assert risk_result.needs_human is False
        decision = pm.check(
            "exec_bash",
            {"cmd": "custom-file-operation /tmp/a"},
            risk_result=risk_result,
        )
        assert decision.behavior == "allow"

    @pytest.mark.asyncio
    async def test_ask_for_high_risk(self, monkeypatch):
        """测试高风险操作询问用户（default 模式下 HIGH → ask）"""
        config = AgentConfig(mode="default")
        clf = IntentClassifier(config)
        pm = PermissionManager(config)

        async def fake_l3(*_args, **_kwargs):
            return _l3_result(
                risk_level="HIGH", needs_human=True, reversible=False
            )

        monkeypatch.setattr(clf, "_check_l3_llm", fake_l3)

        risk_result = await clf.classify_command("rm /tmp/test.txt")
        decision = pm.check("exec_bash", {"cmd": "rm /tmp/test.txt"}, risk_result=risk_result)
        assert decision.behavior == "ask"
        assert decision.risk_level == "HIGH"

    def test_non_bash_tool_allowed(self):
        """非 exec_bash 工具直接放行"""
        config = AgentConfig(mode="default")
        pm = PermissionManager(config)

        decision = pm.check("read_file", {"path": "/tmp/test"})
        assert decision.behavior == "allow"

    def test_empty_command_denied(self):
        """空命令直接拒绝"""
        config = AgentConfig(mode="default")
        pm = PermissionManager(config)

        decision = pm.check("exec_bash", {"cmd": ""})
        assert decision.behavior == "deny"


class TestTaskManager:
    """TaskManager 测试"""

    def test_create_task(self, tmp_path):
        """测试创建任务"""
        config = AgentConfig(db_path=str(tmp_path / "tasks.db"))
        tm = TaskManager(config)

        task = tm.create_task("Test task", risk_level="MEDIUM")
        assert task.status == "pending"
        assert task.title == "Test task"
        assert task.risk_level == "MEDIUM"

    def test_state_transitions(self, tmp_path):
        """测试状态转移"""
        config = AgentConfig(db_path=str(tmp_path / "tasks.db"))
        tm = TaskManager(config)

        task = tm.create_task("Test task")
        assert task.status == "pending"

        # pending → running
        task = tm.transition(task.id, "running", op_id="op123")
        assert task.status == "running"
        assert task.op_id == "op123"

        # running → success
        task = tm.transition(task.id, "success")
        assert task.status == "success"

    def test_invalid_transition(self, tmp_path):
        """测试无效的状态转移"""
        config = AgentConfig(db_path=str(tmp_path / "tasks.db"))
        tm = TaskManager(config)

        task = tm.create_task("Test task")
        with pytest.raises(ValueError):
            tm.transition(task.id, "success")  # pending 不能直接转移到 success

    def test_blocking_tasks(self, tmp_path):
        """测试任务阻塞"""
        config = AgentConfig(db_path=str(tmp_path / "tasks.db"))
        tm = TaskManager(config)

        task1 = tm.create_task("Task 1")
        task2 = tm.create_task("Task 2")

        # Task 2 被 Task 1 阻塞
        task2 = tm.transition(task2.id, "blocked", blocked_by=[task1.id])
        assert task2.status == "blocked"
        assert task2.blocked_by == [task1.id]

        # Task 1 完成，解除 Task 2 的阻塞
        tm.transition(task1.id, "running")
        tm.transition(task1.id, "success")
        unblocked = tm.unblock_tasks(task1.id)
        assert len(unblocked) == 1
        assert unblocked[0].id == task2.id

    def test_list_tasks_by_status(self, tmp_path):
        """测试按状态列出任务"""
        config = AgentConfig(db_path=str(tmp_path / "tasks.db"))
        tm = TaskManager(config)

        tm.create_task("Task 1")
        tm.create_task("Task 2")
        task3 = tm.create_task("Task 3")

        tm.transition(task3.id, "running")

        pending = tm.list_tasks(status="pending")
        running = tm.list_tasks(status="running")

        assert len(pending) == 2
        assert len(running) == 1


class TestPerceptionAggregator:
    """PerceptionAggregator 测试"""

    @pytest.mark.asyncio
    async def test_snapshot(self, monkeypatch):
        """测试系统快照"""
        config = AgentConfig()
        pa = PerceptionAggregator(config)

        raw = RawSnapshot(
            timestamp=123.0,
            load_avg=(0.1, 0.2, 0.3),
            mem_total_b=1024,
            mem_avail_b=512,
            swap_total_b=0,
            swap_used_b=0,
            disks=[],
            processes=[],
            networks=[],
            log_errors=[],
            errors={},
        )

        async def fake_collect():
            return raw

        monkeypatch.setattr(pa._collector, "collect", fake_collect)

        snapshot = await pa.snapshot()
        assert snapshot.timestamp == 123.0
        assert snapshot.has_change is False
        assert snapshot.alerts == []
        assert pa.get_last_snapshot() is raw

    @pytest.mark.asyncio
    async def test_snapshot_to_dict(self, monkeypatch):
        """测试快照转换为字典"""
        config = AgentConfig()
        pa = PerceptionAggregator(config)

        raw = RawSnapshot(
            timestamp=456.0,
            load_avg=(0.0, 0.0, 0.0),
            mem_total_b=0,
            mem_avail_b=0,
            swap_total_b=0,
            swap_used_b=0,
            disks=[],
            processes=[],
            networks=[],
            log_errors=[],
            errors={},
        )

        async def fake_collect():
            return raw

        monkeypatch.setattr(pa._collector, "collect", fake_collect)

        snapshot = await pa.snapshot()
        data = pa.to_dict(snapshot)

        assert "timestamp" in data
        assert data == {
            "timestamp": 456.0,
            "has_change": False,
            "alerts": [],
            "all_alerts_count": 0,
        }


class TestErrorRecovery:
    """ErrorRecovery 测试"""

    @pytest.mark.asyncio
    async def test_backoff_retry_success(self):
        """测试指数退避重试成功"""
        config = AgentConfig()
        er = ErrorRecovery(config)

        call_count = 0

        async def failing_fn():
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise ValueError("Temporary error")
            return "success"

        result = await er.backoff_retry(failing_fn)
        assert result == "success"
        assert call_count == 3

    @pytest.mark.asyncio
    async def test_backoff_retry_failure(self):
        """测试指数退避重试失败"""
        config = AgentConfig(max_recovery_attempts=2)
        er = ErrorRecovery(config)

        async def always_failing():
            raise ValueError("Persistent error")

        with pytest.raises(ValueError):
            await er.backoff_retry(always_failing)

        attempts = er.get_attempts()
        assert len(attempts) == 1  # 最后一次不记录

    @pytest.mark.asyncio
    async def test_compact_retry(self):
        """测试上下文压缩重试"""
        config = AgentConfig()
        er = ErrorRecovery(config)

        call_count = 0
        compact_called = False

        async def failing_fn():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise ValueError("Context overflow")
            return "success"

        def compact_fn():
            nonlocal compact_called
            compact_called = True

        result = await er.compact_retry(failing_fn, compact_fn)
        assert result == "success"
        assert compact_called

    def test_fallback_to_readonly(self):
        """测试降级到只读模式"""
        config = AgentConfig()
        er = ErrorRecovery(config)

        er.fallback_to_readonly()
        attempts = er.get_attempts()
        assert len(attempts) == 1
        assert attempts[0].strategy == RecoveryStrategy.FALLBACK

    def test_should_fallback(self):
        """测试是否应该降级"""
        config = AgentConfig(max_recovery_attempts=3)
        er = ErrorRecovery(config)

        # 添加 3 次失败
        for _ in range(3):
            er._attempts.append(
                RecoveryAttempt(
                    strategy=RecoveryStrategy.BACKOFF,
                    attempt_num=1,
                    delay_ms=100,
                    success=False,
                    error="Test error",
                )
            )

        assert er.should_fallback()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
