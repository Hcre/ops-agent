"""
core/context_compressor.py — 上下文压缩器

L1a: 大输出按行截断 + 原子落盘（纯本地）
L1b: 旧工具结果占位替换（纯本地，仿 Claude Code MicroCompact）
L2:  全量摘要压缩（调 LLM，qwen3-8b）
"""

import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Awaitable

logger = logging.getLogger(__name__)


class ContextCompressor:
    # L1a
    PER_TOOL_MAX_OUTPUT = {
        "exec_bash": 3000,
        "get_logs": 2000,
        "get_disk_detail": 1000,
        "read_file": 5000,
    }
    PREVIEW_LINES = 50

    # L1b
    MICRO_COMPACT_KEEP = 5

    # L2
    COMPACT_TOKEN_THRESHOLD = 150000
    TOKEN_RATIO = 3.0

    def __init__(self, session_id: str, output_dir: str = ".task_outputs",
                 memory_dir: str = ".memory") -> None:
        self._session_id = session_id
        self._output_dir = Path(output_dir) / session_id
        self._output_dir.mkdir(parents=True, exist_ok=True)
        self._cleanup_tmp_files()
        self._memory_dir = Path(memory_dir)
        self._memory_dir.mkdir(parents=True, exist_ok=True)
        self._running_tokens: int = 0
        self._compact_count: int = 0
        self._recount_interval = 3
        self._recount_counter: int = 0
        logger.info("ContextCompressor: session=%s", session_id)

    # ═══════════════════════════════════════════════════════════════
    # Token 计数
    # ═══════════════════════════════════════════════════════════════

    @staticmethod
    def _count(msg: dict) -> int:
        length = len(msg.get("content") or "")
        length += len(msg.get("reasoning_content") or "")
        if "tool_calls" in msg:
            length += len(json.dumps(msg["tool_calls"], ensure_ascii=False))
        return max(length // int(ContextCompressor.TOKEN_RATIO), 1)

    @property
    def token_count(self) -> int:
        return self._running_tokens

    def on_message_added(self, msg: dict) -> None:
        """新消息加入历史时累加 token 计数（L2 路径需要）。"""
        delta = self._count(msg)
        self._running_tokens += delta
        logger.debug("L2 on_message_added: +%d tokens (total=%d)", delta, self._running_tokens)

    def on_message_removed(self, msg: dict) -> None:
        """消息从历史中移除时减去 token 计数（L2 路径需要）。"""
        delta = self._count(msg)
        self._running_tokens = max(0, self._running_tokens - delta)
        logger.debug("L2 on_message_removed: -%d tokens (total=%d)", delta, self._running_tokens)

    def recount_if_due(self, messages: list[dict]) -> int:
        """每 N 次对话全量重算一次 token 数。"""
        self._recount_counter += 1
        if self._recount_counter >= self._recount_interval:
            self._running_tokens = sum(self._count(m) for m in messages)
            self._recount_counter = 0
        return self._running_tokens

    # ═══════════════════════════════════════════════════════════════
    # L1a: 大输出截断
    # ═══════════════════════════════════════════════════════════════

    def maybe_persist(self, op_id: str, output: str,
                      tool_name: str = "exec_bash",
                      cmd: str = "") -> str:
        limit = self.PER_TOOL_MAX_OUTPUT.get(tool_name, 2000)
        if len(output) <= limit:
            return output
        if self._is_readback(cmd):
            return output

        lines = output.splitlines()
        if len(lines) <= self.PREVIEW_LINES:
            return output

        preview = "\n".join(lines[:self.PREVIEW_LINES])
        tmp_path = self._output_dir / f".{op_id}.tmp"
        final_path = self._output_dir / f"{op_id}.txt"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(output)
            os.replace(tmp_path, final_path)
            logger.info("L1a persist: %s (%d lines → %s)", op_id, len(lines), final_path)
        except OSError:
            logger.warning("L1a persist failed for %s", op_id)
            return output

        return (
            f"<persisted-output>\n"
            f"完整输出 ({len(lines)}行, {len(output)}chars) 已保存: {final_path}\n"
            f"预览 (前 {self.PREVIEW_LINES} 行):\n{preview}\n"
            f"</persisted-output>"
        )

    def _is_readback(self, cmd: str) -> bool:
        return bool(re.search(r'\bcat\b.*\.task_outputs/', cmd))

    def _cleanup_tmp_files(self) -> None:
        for tmp in self._output_dir.glob(".*.tmp"):
            try:
                tmp.unlink()
            except OSError:
                pass

    # ═══════════════════════════════════════════════════════════════
    # L1b: 旧工具结果占位
    # ═══════════════════════════════════════════════════════════════

    def micro_compact(self, messages: list[dict]) -> None:
        tool_indices = [i for i, m in enumerate(messages)
                        if m.get("role") == "tool"]
        to_compact = set(tool_indices[:-self.MICRO_COMPACT_KEEP])
        for i in to_compact:
            old_tokens = self._count(messages[i])
            messages[i]["content"] = "[旧工具结果已压缩]"
            self._running_tokens += self._count(messages[i]) - old_tokens

    # ═══════════════════════════════════════════════════════════════
    # L2: 全量摘要压缩
    # ═══════════════════════════════════════════════════════════════

    async def compact_history(
        self,
        messages: list[dict],
        summarize_fn: Callable[[str], "Awaitable[str]"],
    ) -> list[dict]:
        before_tokens = self._running_tokens
        before_count = len(messages)

        cut = self._find_cut_index(messages)
        if cut <= 0:
            return messages

        to_summarize = messages[:cut]
        recent = messages[cut:]

        prompt = self._build_summary_prompt(to_summarize)
        summary = await summarize_fn(prompt)
        logger.info("L2 summary: %d chars → %d chars", len(prompt), len(summary))

        self._compact_count += 1
        self._archive_summary(summary)
        self._update_digest(summary)

        for old in to_summarize:
            self.on_message_removed(old)

        boundary = {
            "role": "system",
            "content": "",
            "message": {
                "type": "compact_boundary",
                "compact_type": "auto",
                "pre_tokens": before_tokens,
                "post_tokens": self._running_tokens,
                "compact_index": self._compact_count,
            },
        }
        new_messages = [boundary, {"role": "user", "content": summary}] + recent

        for msg in new_messages:
            self.on_message_added(msg)

        logger.info("L2 done: %d→%d msgs, %d→%d tokens",
                    before_count, len(new_messages), before_tokens, self._running_tokens)
        return new_messages

    def _find_cut_index(self, messages: list[dict]) -> int:
        # 从后往前找 compact_boundary，只压 boundary 之后的内容
        boundary_idx = -1
        for i in range(len(messages) - 1, -1, -1):
            m = messages[i]
            if m.get("role") == "system" and isinstance(m.get("message"), dict):
                if m["message"].get("type") == "compact_boundary":
                    boundary_idx = i
                    break

        # 以 role=user 为轮次边界，保留最后 2 轮
        user_indices = [j for j in range(boundary_idx + 1, len(messages))
                        if messages[j].get("role") == "user"]

        keep_rounds = 2
        if self._has_critical_safety_event(messages, user_indices, keep_rounds):
            keep_rounds = 3

        if len(user_indices) <= keep_rounds:
            return 0

        return user_indices[-(keep_rounds + 1)]

    def _has_critical_safety_event(self, messages: list[dict],
                                    user_indices: list[int],
                                    keep_rounds: int) -> bool:
        if len(user_indices) < keep_rounds:
            return False
        slice_start = user_indices[-(keep_rounds)]
        for i in range(slice_start, len(messages)):
            content = messages[i].get("content", "")
            if isinstance(content, str) and (
                "CRITICAL" in content or "HIGH" in content
            ):
                return True
        return False

    @staticmethod
    def _build_summary_prompt(messages: list[dict]) -> str:
        conversation = []
        for m in messages:
            role = m.get("role", "?")
            content = m.get("content", "")
            if m.get("_cmd"):
                content = f"[cmd: {m['_cmd'][:200]}] {content}"
            conversation.append(f"[{role}] {content}")

        history = "\n".join(conversation[-60:])
        return f"""将以下对话历史压缩为结构化摘要。禁止虚构信息，缺失项填「无」。

### 压缩摘要模板
- **已完成**: [关键动作]
- **进行中**: [被压缩中断时的未完成任务状态，无则填「无」]
- **已操作文件/路径**: [列表]
- **关键发现**: [PID/错误信息/版本号，无则填「无」]
- **安全事件**: [L3审查结果/用户确认/拒绝记录]

完整历史归档: .memory/summaries/compact_N.md

对话历史：
{history}"""

    # ═══════════════════════════════════════════════════════════════
    # 归档
    # ═══════════════════════════════════════════════════════════════

    def _archive_summary(self, summary: str) -> Path:
        d = self._memory_dir / "summaries"
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"compact_{self._compact_count:03d}.md"
        path.write_text(summary, encoding="utf-8")
        return path

    def _update_digest(self, summary: str) -> None:
        path = self._memory_dir / "session_digest.md"
        lines = summary.strip().split("\n")[:3]
        entry_line = " ".join(lines)[:300]

        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        entry = f"## Compact #{self._compact_count:03d} ({now})\n{entry_line}\n\n"

        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        new_content = entry + existing
        if len(new_content) > 3000:
            new_content = new_content[:2500] + "\n... (older entries trimmed)\n"

        path.write_text(new_content, encoding="utf-8")
