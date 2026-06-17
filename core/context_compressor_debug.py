"""
core/context_compressor_debug.py — 调试版上下文压缩器

包装 ContextCompressor，记录每次操作的完整逻辑链到本地日志。
用于开发调试和测试验证，不影响生产代码。
"""

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Awaitable

from core.context_compressor import ContextCompressor


@dataclass
class _DebugEntry:
    ts: str
    phase: str
    event: str
    detail: dict = field(default_factory=dict)


class DebugContextCompressor:
    """调试包装器：记录每次压缩操作的完整逻辑链。

    日志写到 .task_outputs/<session>/compressor_debug.jsonl，每行一条记录。
    """

    def __init__(self, compressor: ContextCompressor):
        self._c = compressor
        self._entries: list[_DebugEntry] = []
        self._log_path = compressor._output_dir / "compressor_debug.jsonl"
        self._summary_count = 0
        self._log("init", "created", {
            "session_id": compressor._session_id,
            "context_limit": compressor._context_limit,
            "persist_threshold": compressor.PERSIST_THRESHOLD,
            "token_ratio": compressor.TOKEN_RATIO,
        })

    # ═══════════════════════════════════════════════════════════════
    # L1 API（透明代理 + 日志）
    # ═══════════════════════════════════════════════════════════════

    def on_message_added(self, msg: dict) -> None:
        before = self._c._running_tokens
        tokens_added = self._c._calculate_tokens(msg)
        self._c.on_message_added(msg)
        self._log("l1", "message_added", {
            "role": msg.get("role"),
            "turn": msg.get("_turn", "?"),
            "content_chars": len(msg.get("content") or ""),
            "reasoning_chars": len(msg.get("reasoning_content") or ""),
            "has_tool_calls": "tool_calls" in msg,
            "tokens_added": tokens_added,
            "running_tokens": self._c._running_tokens,
            "ratio": f"{self._c.token_usage_ratio():.2%}",
        })

    def on_message_removed(self, msg) -> None:
        tokens_removed = self._c._calculate_tokens(msg)
        self._c.on_message_removed(msg)
        self._log("l1", "message_removed", {
            "role": msg.get("role"),
            "turn": msg.get("_turn", "?"),
            "tokens_removed": tokens_removed,
            "running_tokens": self._c._running_tokens,
        })

    def maybe_persist(self, op_id: str, output: str,
                      tool_name: str = "exec_bash", cmd: str = "") -> str:
        original_len = len(output)
        result = self._c.maybe_persist(op_id, output, tool_name, cmd)
        was_persisted = result != output
        self._log("l1a", "persist_check", {
            "op_id": op_id,
            "cmd": cmd[:100],
            "original_chars": original_len,
            "result_chars": len(result),
            "was_persisted": was_persisted,
            "persist_path": str(self._c._output_dir / f"{op_id}.txt") if was_persisted else None,
        })
        return result

    def micro_compact(self, messages: list[dict], current_turn: int) -> list[dict]:
        before_tokens = self._c._running_tokens
        before_count = len(messages)
        cleared = []

        for i, msg in enumerate(messages):
            turn = msg.get("_turn", 0)
            if turn >= current_turn - 1:
                continue
            if msg.get("role") == "tool":
                cmd = msg.get("_cmd", "")
                if self._c._is_pure_data(msg.get("_tool_call_name", ""), cmd):
                    cleared.append({
                        "index": i,
                        "turn": turn,
                        "cmd": cmd[:80],
                        "content_chars": len(msg.get("content", "")),
                    })

        self._c.micro_compact(messages, current_turn)

        after_tokens = self._c._running_tokens
        self._log("l1b", "micro_compact", {
            "current_turn": current_turn,
            "messages_before": before_count,
            "messages_after": len(messages),
            "tokens_before": before_tokens,
            "tokens_after": after_tokens,
            "tokens_saved": before_tokens - after_tokens,
            "cleared_count": len(cleared),
            "cleared": cleared,
        })
        return messages

    # ═══════════════════════════════════════════════════════════════
    # L2 全量摘要
    # ═══════════════════════════════════════════════════════════════

    async def compact_history(
        self,
        messages: list[dict],
        summarize_fn: Callable[[str], Awaitable[str]],
        summary_dir: str = ".memory/summaries",
        digest_path: str = ".memory/session_digest.md",
    ) -> list[dict]:
        """L2 全量摘要压缩。

        summarize_fn: async (prompt) → summary_text
        """
        before_tokens = self._c._running_tokens
        before_count = len(messages)
        self._summary_count += 1

        # 1. 找安全切割点
        cut = self._find_safe_cut_index(messages)
        self._log("l2", "cut_index", {
            "total_messages": before_count,
            "cut_index": cut,
            "to_summarize": before_count - cut,
            "to_keep": cut,
        })

        if cut <= 1:
            self._log("l2", "skip", {"reason": "cut_index <= 1, nothing worth compacting"})
            return messages

        # 2. 提取待压缩部分
        to_summarize = messages[:cut]
        recent = messages[cut:]

        # 3. 构建 prompt，调 LLM
        prompt = self._c._build_summary_prompt(to_summarize)
        summary = await summarize_fn(prompt)

        self._log("l2", "summary_generated", {
            "prompt_chars": len(prompt),
            "summary_chars": len(summary),
            "compaction_ratio": f"{len(summary) / max(len(prompt), 1):.2%}",
        })

        # 4. 归档
        archive_path = self._archive_summary(summary, summary_dir)
        self._update_digest(summary, digest_path)

        # 5. 重建 messages
        for old in to_summarize:
            self.on_message_removed(old)

        new_messages = [
            {"role": "user", "content": "[系统提示] 上下文已被压缩，以下是历史摘要和最近的操作记录。"},
            {"role": "user", "content": summary},
        ] + recent

        # 量新消息
        for msg in new_messages:
            self.on_message_added(msg)

        self._log("l2", "done", {
            "tokens_before": before_tokens,
            "tokens_after": self._c._running_tokens,
            "tokens_saved": before_tokens - self._c._running_tokens,
            "messages_before": before_count,
            "messages_after": len(new_messages),
            "summary_archived": str(archive_path),
            "digest_updated": str(digest_path),
        })
        return new_messages

    # ═══════════════════════════════════════════════════════════════
    # 内部
    # ═══════════════════════════════════════════════════════════════

    def _find_safe_cut_index(self, messages: list[dict]) -> int:
        """逆序找切割点，保证 tool_use + tool_result 不分离。"""
        # 1. 找最后一个 tool 消息的 index
        last_tool_idx = -1
        for i in range(len(messages) - 1, -1, -1):
            if messages[i].get("role") == "tool":
                last_tool_idx = i
                break

        if last_tool_idx < 1:
            return 0

        # 2. 向前找对应的 assistant(tool_calls) 消息
        tool_ids_needed: set = set()
        for i in range(last_tool_idx, -1, -1):
            if messages[i].get("role") == "tool":
                tool_ids_needed.add(messages[i].get("tool_call_id", ""))

        cut = 0
        for i in range(last_tool_idx, -1, -1):
            msg = messages[i]
            if msg.get("role") == "assistant" and "tool_calls" in msg:
                for tc in msg["tool_calls"]:
                    tid = tc.get("id", "")
                    if tid in tool_ids_needed:
                        tool_ids_needed.discard(tid)
                if cut == 0:
                    cut = i
            if not tool_ids_needed:
                break

        return max(cut, 0)

    def _archive_summary(self, summary: str, summary_dir: str) -> Path:
        d = Path(summary_dir)
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"compact_{self._summary_count:03d}.md"
        path.write_text(summary, encoding="utf-8")
        return path

    def _update_digest(self, summary: str, digest_path: str) -> None:
        p = Path(digest_path)
        p.parent.mkdir(parents=True, exist_ok=True)

        # 提取摘要的前 3 行作为概要
        lines = summary.strip().split("\n")[:3]
        digest_entry = " ".join(lines)[:300]

        existing = p.read_text(encoding="utf-8") if p.exists() else ""
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        entry = f"## Compact #{self._summary_count:03d} ({now})\n{digest_entry}\n\n"

        # 滚动：保持不超过 1 页（~3000 chars）
        new_content = entry + existing
        if len(new_content) > 3000:
            # 保留最新的 2500 chars
            new_content = new_content[:2500] + "\n... (older entries trimmed)\n"

        p.write_text(new_content, encoding="utf-8")

    def _log(self, phase: str, event: str, detail: dict) -> None:
        entry = _DebugEntry(
            ts=datetime.now(timezone.utc).isoformat(),
            phase=phase,
            event=event,
            detail=detail,
        )
        self._entries.append(entry)
        line = json.dumps({
            "ts": entry.ts,
            "phase": entry.phase,
            "event": entry.event,
            "detail": entry.detail,
        }, ensure_ascii=False, default=str)
        with open(self._log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    # ═══════════════════════════════════════════════════════════════
    # 透传属性
    # ═══════════════════════════════════════════════════════════════

    @property
    def _running_tokens(self):      return self._c._running_tokens
    @property
    def _session_id(self):          return self._c._session_id
    @property
    def _output_dir(self):          return self._c._output_dir
    @property
    def _context_limit(self):       return self._c._context_limit

    def token_usage_ratio(self) -> float:
        return self._c.token_usage_ratio()
