"""
tools/skill_tools.py — Skill 加载工具

实现 s05 设计意图：运维手册按需加载。
LLM 通过 load_skill(name) 工具按需读取 SKILL.md 全文，避免污染 system prompt 稳定层。

只读工具：不走 exec_bash，不触发 PermissionManager 的 ask/deny 路径。
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from core.agent_loop import ToolResult

logger = logging.getLogger(__name__)

# 安全约束
_NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9\-]{0,63}$")
_MAX_BYTES = 8_000  # 单次 load_skill 最大返回字节数，防止爆 LLM 上下文


def _validate_skill_name(name: str) -> str | None:
    """校验 skill name 是否合法。返回 None 表示合法，否则返回错误信息。"""
    if not isinstance(name, str):
        return f"name 必须是字符串，得到 {type(name).__name__}"
    if not name:
        return "name 不能为空"
    if not _NAME_PATTERN.match(name):
        return (
            f"name 格式不合法（仅允许小写字母、数字、短横线，长度 1-64，"
            f"必须以字母或数字开头）: {name!r}"
        )
    return None


async def load_skill(name: str) -> ToolResult:
    """按需加载 skill 的完整 SKILL.md 内容。

    Args:
        name: skill 目录名（如 "disk-cleanup"）。

    Returns:
        ToolResult: success=True 时 output 为 SKILL.md 文本；success=False 时 error 为原因。
    """
    # 1. 校验 name（防路径穿越）
    err = _validate_skill_name(name)
    if err is not None:
        return ToolResult(
            tool_call_id="",
            tool_name="load_skill",
            success=False,
            output="",
            error=err,
        )

    # 2. 定位文件：相对项目根的 skills/{name}/SKILL.md
    #    config.py::AgentConfig.skills_dir 已是 "skills"，相对于 main.py 启动 cwd
    skills_root = Path("skills")
    skill_md = skills_root / name / "SKILL.md"

    if not skill_md.exists():
        # 列举可用 skill，给 LLM 友好提示
        try:
            available = sorted(
                p.name for p in skills_root.iterdir()
                if p.is_dir() and (p / "SKILL.md").exists()
                and not p.name.startswith("sdd-")
            )
        except Exception:
            available = []
        avail_hint = f"可用 skill: {', '.join(available)}" if available else ""
        return ToolResult(
            tool_call_id="",
            tool_name="load_skill",
            success=False,
            output="",
            error=f"skill 不存在: {name}。{avail_hint}",
        )

    # 3. 读取全文（UTF-8）
    try:
        text = skill_md.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        return ToolResult(
            tool_call_id="",
            tool_name="load_skill",
            success=False,
            output="",
            error=f"SKILL.md 不是 UTF-8 编码: {e}",
        )
    except OSError as e:
        return ToolResult(
            tool_call_id="",
            tool_name="load_skill",
            success=False,
            output="",
            error=f"读取 SKILL.md 失败: {e}",
        )

    # 4. 截断保护
    truncated = False
    if len(text) > _MAX_BYTES:
        text = text[:_MAX_BYTES]
        truncated = True

    if truncated:
        text += f"\n\n[... 内容超过 {_MAX_BYTES} 字符已截断 ...]"

    logger.info("skill_loaded | name=%s | bytes=%d | truncated=%s", name, len(text), truncated)

    return ToolResult(
        tool_call_id="",
        tool_name="load_skill",
        success=True,
        output=text,
    )