"""
tests/test_audit_and_l2.py — P1 三件事的验证测试

覆盖：
  1. AuditLogger Phase Literal 扩展（complete/confirm 在内）
  2. ContextCompressor.on_message_added / on_message_removed 维护 token 计数
  3. compact_history 不再因 on_message_added 未定义而崩溃
  4. AuditLogger 端到端：写入 JSONL，包含全部 8 phase
  5. agent_loop._phase5_archive 写入 audit
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("OPENAI_API_KEY", "test-key-for-p1-activation")
os.environ.setdefault("DEEPSEEK_API_KEY", "test-key-for-p1-activation")


# ---------------------------------------------------------------------------
# Test 1: AuditLogger Phase Literal 扩展
# ---------------------------------------------------------------------------

def test_audit_logger_phase_complete_in_enum() -> None:
    """Phase Literal 必须包含 'complete' 和 'confirm'，否则 P1 接入会 TypeError。"""
    from managers.audit_logger import Phase

    # 静态类型检查无法直接 assert，但 import 即验证
    import typing
    assert hasattr(typing, "get_args")
    args = typing.get_args(Phase)
    assert "complete" in args, f"Phase 必须包含 'complete', 当前 {args}"
    assert "confirm" in args, f"Phase 必须包含 'confirm', 当前 {args}"
    # 原有 6 个仍在
    for p in ("receive", "perceive", "reason", "validate", "snapshot", "execute"):
        assert p in args, f"Phase 丢失原有值: {p}"


# ---------------------------------------------------------------------------
# Test 2: on_message_added 更新 token 计数
# ---------------------------------------------------------------------------

def test_l2_on_message_added_updates_tokens(tmp_path) -> None:
    """on_message_added 应该把新消息的 token 加到 _running_tokens。"""
    from core.context_compressor import ContextCompressor

    c = ContextCompressor(session_id="test-add", output_dir=str(tmp_path))
    initial = c.token_count
    assert initial == 0

    msg1 = {"role": "user", "content": "x" * 300}   # 100 tokens (TOKEN_RATIO=3.0)
    c.on_message_added(msg1)
    assert c.token_count == initial + 100

    msg2 = {"role": "assistant", "content": "y" * 600}  # 200 tokens
    c.on_message_added(msg2)
    assert c.token_count == initial + 300


# ---------------------------------------------------------------------------
# Test 3: on_message_removed 减去 token
# ---------------------------------------------------------------------------

def test_l2_on_message_removed_updates_tokens(tmp_path) -> None:
    from core.context_compressor import ContextCompressor

    c = ContextCompressor(session_id="test-remove", output_dir=str(tmp_path))
    msg = {"role": "user", "content": "x" * 300}  # 100 tokens
    c.on_message_added(msg)
    assert c.token_count == 100

    c.on_message_removed(msg)
    assert c.token_count == 0


def test_l2_on_message_removed_clamps_to_zero(tmp_path) -> None:
    """移除比添加更多时不应出现负数。"""
    from core.context_compressor import ContextCompressor

    c = ContextCompressor(session_id="test-clamp", output_dir=str(tmp_path))
    msg = {"role": "user", "content": "x" * 30}  # 10 tokens
    # 故意不 add，直接 remove — 应当 clamp 到 0
    c.on_message_removed(msg)
    assert c.token_count == 0


# ---------------------------------------------------------------------------
# Test 4: compact_history 不再因 on_message_added 未定义崩溃
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_l2_compact_history_no_crash(tmp_path) -> None:
    """模拟 L2 触发路径：messages 数量足以触发 cut_index > 0，调用 compact_history 不崩。"""
    from core.context_compressor import ContextCompressor

    c = ContextCompressor(session_id="test-crash", output_dir=str(tmp_path))

    # 构造足够多的消息，让 _find_cut_index 返回 > 0
    messages: list[dict] = []
    for i in range(20):
        messages.append({"role": "user", "content": f"user msg {i} " + "x" * 200})
        messages.append({"role": "assistant", "content": f"assistant reply {i} " + "y" * 200})

    # 让 recount 触发
    c.recount_if_due(messages)

    async def fake_summarize(prompt: str) -> str:
        return "## 摘要\n- 已完成：20 轮对话\n- 进行中：无"

    # 关键断言：不再因 on_message_added 未定义而抛 AttributeError
    new_messages = await c.compact_history(messages, fake_summarize)
    assert isinstance(new_messages, list)
    assert len(new_messages) > 0
    # 应该有 compact_boundary 在最前
    assert any(m.get("message", {}).get("type") == "compact_boundary" for m in new_messages)


# ---------------------------------------------------------------------------
# Test 5: AuditLogger 端到端 — 8 phase JSONL
# ---------------------------------------------------------------------------

def test_audit_logger_writes_8_phases_to_jsonl(tmp_path) -> None:
    """直接调用 log() 写入 8 个不同 phase，全部能正确序列化到 JSONL。"""
    from managers.audit_logger import AuditLogger

    session_id = "test-8phases"
    auditor = AuditLogger(audit_dir=tmp_path, session_id=session_id)
    phases = ["receive", "perceive", "reason", "validate", "snapshot", "execute", "confirm", "complete"]
    for phase in phases:
        auditor.log(
            phase=phase,
            outcome="success",
            turn_id=1,
            source="core",
            initiator="test",
            detail={"phase_marker": phase},
        )

    # 读取 JSONL 验证
    jsonl_path = tmp_path / f"{session_id}.jsonl"
    assert jsonl_path.exists()
    lines = jsonl_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 8
    parsed = [json.loads(line) for line in lines]

    recorded_phases = [r["phase"] for r in parsed]
    assert recorded_phases == phases

    # 哈希链：每条都有 prev_hash
    assert parsed[0]["prev_hash"] is None
    for r in parsed[1:]:
        assert r["prev_hash"] is not None
        assert len(r["prev_hash"]) == 64  # SHA-256 hex

    # detail 完整保留
    for r in parsed:
        assert r["detail"]["phase_marker"] == r["phase"]


# ---------------------------------------------------------------------------
# Test 6: AuditLogger handles auditor=None 不崩（不构造 AgentLoop，避开 pwd）
# ---------------------------------------------------------------------------

@pytest.mark.skipif(
    sys.platform.startswith("win"),
    reason="AgentLoop.__init__ 触发 security.intent_classifier 在 Windows 上因 pwd 不可用而失败",
)
def test_agent_loop_audit_method_handles_none(tmp_path) -> None:
    """agent_loop._audit 在 auditor=None 时应静默跳过。"""
    from config import AgentConfig
    from core.agent_loop import AgentLoop
    from unittest.mock import MagicMock

    config = MagicMock(spec=AgentConfig)
    config.get_model_profile.return_value = {
        "api_key_env": "OPENAI_API_KEY",
        "base_url": "https://example.com",
        "model_id": "test-model",
        "context_limit": 8000,
    }
    config.max_turns = 5
    config.audit_dir = str(tmp_path)

    loop = AgentLoop(config=config, registry=None, auditor=None)
    loop._audit(  # noqa: SLF001 — 测试私有方法
        phase="receive",
        outcome="success",
        source="core",
        initiator="test",
        detail={"test": True},
    )


# ---------------------------------------------------------------------------
# Test 7: 主流程集成 — AgentLoop 调用 _phase5_archive 后 JSONL 增长（仅 POSIX）
# ---------------------------------------------------------------------------

@pytest.mark.skipif(
    sys.platform.startswith("win"),
    reason="同上，Windows 跳过",
)
def test_phase5_archive_writes_to_jsonl(tmp_path) -> None:
    """直接调用 _phase5_archive 应产生一条 complete 记录的 JSONL。"""
    from managers.audit_logger import AuditLogger, set_audit_logger
    from config import AgentConfig
    from core.agent_loop import AgentLoop, LoopState
    from unittest.mock import MagicMock

    session_id = "test-archive"
    auditor = AuditLogger(audit_dir=tmp_path, session_id=session_id)
    set_audit_logger(auditor)

    config = MagicMock(spec=AgentConfig)
    config.get_model_profile.return_value = {
        "api_key_env": "OPENAI_API_KEY",
        "base_url": "https://example.com",
        "model_id": "test-model",
        "context_limit": 8000,
    }
    config.max_turns = 5

    loop = AgentLoop(config=config, registry=None, auditor=auditor, session_id=session_id)
    state = LoopState(messages=[], session_id=session_id, turn_count=3)

    asyncio.run(loop._phase5_archive(state, "测试回答" * 10))  # noqa: SLF001

    jsonl_path = tmp_path / f"{session_id}.jsonl"
    lines = jsonl_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["phase"] == "complete"
    assert parsed["detail"]["total_turns"] == 3