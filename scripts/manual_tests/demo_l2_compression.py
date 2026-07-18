"""
scripts/manual_tests/demo_l2_compression.py — 模拟多轮对话，触发 L2 全量摘要 + 调试日志
"""

import asyncio
import json
import sys
import os
import uuid
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.context_compressor import ContextCompressor
from core.context_compressor_debug import DebugContextCompressor


def make_user(text, turn):
    return {"role": "user", "content": text, "_turn": turn}


def make_assistant(text, turn, reasoning=""):
    m = {"role": "assistant", "content": text, "_turn": turn}
    if reasoning:
        m["reasoning_content"] = reasoning
    return m


def make_tool_call(text, cmd, turn):
    tid = uuid.uuid4().hex[:8]
    return {
        "role": "assistant", "content": text, "_turn": turn,
        "tool_calls": [{"id": tid, "function": {
            "name": "exec_bash", "arguments": json.dumps({"cmd": cmd})}}],
    }


def make_tool_result(output, cmd, turn):
    return {"role": "tool", "content": output, "_turn": turn,
            "_tool_call_name": "exec_bash", "_cmd": cmd}


def sep(title):
    print(f"\n{'─'*50}\n  {title}\n{'─'*50}")


async def main():
    # 用很小的 context_limit 强制触发 L2（30K 窗口，实际对话可能>3 轮就超 70%）
    base = ContextCompressor(session_id="demo-l2", context_limit=30000)
    c = DebugContextCompressor(base)
    msgs = []

    # 模拟 4 轮对话，每轮都包含 reasoning_content 增加 token 消耗
    tasks = [
        ("清理 /var/log 过期日志", "rm -rf /var/log/*.gz"),
        ("检查 nginx 状态", "systemctl status nginx 2>/dev/null"),
        ("查看磁盘使用", "df -h"),
        ("查找僵尸进程", "ps aux | grep defunct"),
    ]

    for turn_idx, (question, cmd) in enumerate(tasks, 1):
        sep(f"Turn {turn_idx}: {question}")
        msgs.append(make_user(question, turn=turn_idx))
        c.on_message_added(msgs[-1])

        msgs.append(make_tool_call(f"我来执行 {cmd}", cmd, turn=turn_idx))
        c.on_message_added(msgs[-1])

        # 模拟工具输出（每条 3-5KB，模拟真实运维输出）
        fake_output = f"[stdout of {cmd}]\n" + "\n".join(
            f"line_{turn_idx}_{i:04d}  data_{abs(hash(f'{cmd}_{i}'))%100000:05d}"
            for i in range(200)
        )
        msgs.append(make_tool_result(fake_output, cmd, turn=turn_idx))
        c.on_message_added(msgs[-1])

        msgs.append(make_assistant(
            f"已完成: {question}。结果正常。", turn=turn_idx,
            reasoning=f"用户要求{question}，我执行了{cmd}。从输出来看系统运行正常，"
                      f"没有发现异常。接下来可以看用户还有没有其他需要。" * 2))
        c.on_message_added(msgs[-1])

        print(f"  turn={turn_idx}  msgs={len(msgs)}  tokens={c._running_tokens}  "
              f"ratio={c.token_usage_ratio():.1%}")

    # ── 触发 L2 ──
    sep(f"L2 compact_history (ratio={c.token_usage_ratio():.1%})")

    # mock summarize_fn（不调真实 LLM）
    async def mock_summarize(prompt: str) -> str:
        print(f"  [mock] summarize_fn called, prompt={len(prompt)} chars")
        return """### 压缩摘要
- **已完成**: 清理过期日志、检查nginx状态、查看磁盘、查找僵尸进程
- **已操作文件/路径**: /var/log/*.gz
- **关键发现**: nginx状态正常，磁盘使用率正常，无僵尸进程
- **安全事件**: 所有操作经L3审查，均为只读/低风险
- **下一步**: 等待用户后续指令"""

    msgs = await c.compact_history(msgs, mock_summarize)

    # ── 打印压缩后的消息 ──
    sep("压缩后 messages")
    for i, m in enumerate(msgs):
        role = m["role"]
        content = m.get("content", "")
        if len(content) > 200:
            content = content[:200] + "..."
        print(f"  [{i:2d}] {role:11s} | {content}")

    # ── 读调试日志 ──
    sep("调试日志 (compressor_debug.jsonl)")
    log_path = base._output_dir / "compressor_debug.jsonl"
    for line in log_path.read_text().strip().split("\n"):
        rec = json.loads(line)
        print(f"  [{rec['phase']:3s}] {rec['event']:20s} | {json.dumps(rec['detail'], ensure_ascii=False)[:200]}")

    # ── 验证文件 ──
    sep("生成的文件")
    for f in sorted(base._output_dir.rglob("*")):
        if f.is_file():
            print(f"  {f}  ({f.stat().st_size} bytes)")

    mem = os.listdir(".memory/summaries") if os.path.exists(".memory/summaries") else []
    if mem:
        print(f"\n  .memory/summaries/: {mem}")
    digest = Path(".memory/session_digest.md")
    if digest.exists():
        print(f"\n  session_digest.md:\n{digest.read_text()[:500]}")


if __name__ == "__main__":
    asyncio.run(main())
