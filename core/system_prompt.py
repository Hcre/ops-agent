"""
core/system_prompt.py — SystemPromptBuilder

对应 s10 System Prompt + s10a 消息管道分层

三条并列管道（s10a）：
  PromptParts（稳定层，可缓存）  ← 本文件的 _get_stable_parts()
  NormalizedMessages（消息流）   ← agent_loop 维护的 state.messages，不在此处理
  system-reminder（动态层）      ← 本文件的 build_reminder()，每轮重新生成

调用方式：
  system_prompt = builder.build(state, perception)
  # 等价于：stable_parts + "\n\n" + build_reminder(state, perception)
  # stable_parts 在首次调用后缓存，不重复构建
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from config import AgentConfig
    from core.agent_loop import LoopState

logger = logging.getLogger(__name__)

# runtime skill 排除规则：
#   1. 以 sdd- 开头的 skill 是 Coding Agent 用的开发协议，不注入到运行时
#   2. 显式 denylist 覆盖 sdd-riper 框架内不带 sdd- 前缀的 dev skill
#      （保持与上游同步，避免因命名约定冲突污染 runtime）
_RUNTIME_SKILL_EXCLUDE_PREFIX = "sdd-"
_RUNTIME_SKILL_EXCLUDE_EXPLICIT = frozenset({
    "codemap",          # sdd-riper 框架：项目代码地形索引
    "new-chat-ready",   # sdd-riper 框架：跨会话恢复
})


# ---------------------------------------------------------------------------
# PromptParts 稳定层（可缓存，不随轮次变化）
# ---------------------------------------------------------------------------

CORE_PROMPT = """\
你是 OpsAgent，一个面向 Linux 企业运维的安全 AI Agent。

## 核心原则
- 安全第一：任何破坏性操作必须经过确认
- 最小权限：只申请完成任务所需的最低权限
- 可追溯：所有操作都有审计记录
- 透明：向管理员清晰说明每一步操作的目的和风险

## 能力范围
- 磁盘/进程/网络/日志的查看与分析
- 系统清理、服务管理（需确认）
- 配置文件查看与修改（需确认）
- 故障诊断与根因分析
- 其他等

## 禁止行为
- 不执行绝对黑名单中的命令（rm -rf /、fork bomb 等）
- 不绕过权限检查
- 不在未确认的情况下执行高危操作
"""

TOOL_USAGE_PROMPT = """\
## 工具使用规范
- 优先使用只读工具收集信息，再决定是否需要写操作
- 每次工具调用前，在思考中说明目的和预期结果
- 工具执行失败时，分析原因后再决定是否重试
- 若遇到 <persisted-output> 标记且预览信息不足以判断，可用 exec_bash cat 读取完整路径
"""


# ---------------------------------------------------------------------------
# SystemPromptBuilder
# ---------------------------------------------------------------------------

class SystemPromptBuilder:
    """组装三层 system prompt。

    稳定层（PromptParts）：首次构建后缓存，不随轮次变化。
    动态层（system-reminder）：每轮调用 build() 时重新生成，注入当前状态。
    消息流（NormalizedMessages）：由 agent_loop 维护的 state.messages，不在此处理。
    """

    def __init__(self, config: "AgentConfig") -> None:
        self._config = config
        self._stable_cache: str | None = None   # 稳定层缓存

    def build(self, state: "LoopState", perception: dict) -> str:
        """构建完整 system prompt = 稳定层 + 动态层。

        稳定层只构建一次（可被 LLM API 的 prompt cache 命中）。
        动态层每轮重新生成，反映当前 OS 状态和任务进度。
        """
        stable = self._get_stable_parts()
        reminder = self.build_reminder(state, perception)
        return f"{stable}\n\n{reminder}"

    def build_reminder(self, state: "LoopState", perception: dict) -> str:
        """动态层（system-reminder）：每轮重新生成。

        感知数据（disk/load）只在 turn_count==1 时注入 system-reminder。
        后续轮次的感知变化通过 hook exit 2 注入到 messages，不重复污染 system prompt。
        这样避免多轮对话后 system prompt 里堆积 N 份快照。
        """
        lines = ["## 当前运行状态 [system-reminder]"]
        lines.append(f"- 权限模式: {state.permission_mode}")
        lines.append(f"- 会话轮次: {state.turn_count}")

        
        #未来拒绝旧格式兼容，直接新版本
        # 新格式：perception 是 ContextBuilder.build_prompt_section() 返回的字符串
        if isinstance(perception, str) and perception.strip():
            if state.turn_count <= 1:
                lines.append("")
                lines.append(perception)
        # 旧格式兼容：perception 是 dict
        elif isinstance(perception, dict) and state.turn_count <= 1:
            if perception.get("alerts"):
                lines.append("\n### 当前告警")
                for alert in perception["alerts"]:
                    level = alert.get("level", "INFO") if isinstance(alert, dict) else "INFO"
                    msg = alert.get("message", str(alert)) if isinstance(alert, dict) else str(alert)
                    prefix = {"CRITICAL": "🔴", "HIGH": "🟡", "INFO": "🔵"}.get(level, "•")
                    lines.append(f"- {prefix} [{level}] {msg}")
                    if isinstance(alert, dict) and alert.get("suggested_tools"):
                        tools = "、".join(f"`{t}`" for t in alert["suggested_tools"])
                        lines.append(f"  建议调用：{tools}")

        task_summary = getattr(state, "task_summary", None)
        if task_summary:
            lines.append("\n### 任务状态")
            lines.append(task_summary)

        return "\n".join(lines)

    def invalidate_cache(self) -> None:
        """当 skills/memory 变化时，主动失效稳定层缓存。"""
        self._stable_cache = None

    def _get_stable_parts(self) -> str:
        """稳定层：首次构建后缓存。包含 core + tools + skills + memory。"""
        if self._stable_cache is None:
            parts = [CORE_PROMPT, TOOL_USAGE_PROMPT]
            # s05：注入 runtime skill 标题列表（只列标题，全文通过 load_skill 工具按需加载）
            skill_index = self._build_skill_index()
            if skill_index:
                parts.append(skill_index)
            # Week 7+: 注入跨 Session 记忆摘要
            # memory_summary = self._memory_mgr.summary()
            # if memory_summary:
            #     parts.append(memory_summary)
            self._stable_cache = "\n\n".join(p.strip() for p in parts)
        return self._stable_cache

    def _build_skill_index(self) -> str | None:
        """扫描 skills_dir，列出 runtime skill 的标题 + 第一段描述。

        规则：
          - 仅包含不含 SKILL.md 的目录会被跳过
          - 目录名以 sdd- 开头的视为开发协议 skill（Coding Agent 使用），不注入到运行时
          - 解析失败时降级为"目录名（无描述）"
        """
        skills_dir = Path(self._config.skills_dir)
        if not skills_dir.exists() or not skills_dir.is_dir():
            return None

        entries: list[str] = []
        for child in sorted(skills_dir.iterdir()):
            if not child.is_dir():
                continue
            if child.name.startswith(_RUNTIME_SKILL_EXCLUDE_PREFIX):
                continue
            if child.name in _RUNTIME_SKILL_EXCLUDE_EXPLICIT:
                continue
            skill_md = child / "SKILL.md"
            if not skill_md.exists():
                continue

            title, summary = _parse_skill_md(skill_md)
            entries.append(f"- `{child.name}` — {title}：{summary}")

        if not entries:
            return None

        header = (
            "## 可用 Skill 手册\n"
            "以下 skill 是按需加载的运维手册。如需查看完整内容，请调用工具：\n"
            "    load_skill(name=\"<skill 目录名>\")\n"
            "每本手册的全文通过工具返回（限制 8000 字符）。"
        )
        return header + "\n\n" + "\n".join(entries)


def _parse_skill_md(path: Path) -> tuple[str, str]:
    """从 SKILL.md 提取标题和第一段描述。

    解析策略：
      1. 跳过 YAML frontmatter（如果存在）
      2. 第一个 H1 标题作为 title
      3. 第一个非空段落（去除 markdown 标记）作为 summary
      4. 失败时降级为 (目录名, "无描述")

    Returns:
        (title, summary)
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        logger.warning("skill_index | 读取 %s 失败: %s", path, e)
        return (path.parent.name, "读取失败")

    # 跳过 YAML frontmatter
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            text = parts[2].lstrip()

    # 第一个 H1
    title_match = re.search(r"^#\s+(.+)$", text, flags=re.MULTILINE)
    title = title_match.group(1).strip() if title_match else path.parent.name

    # 第一个非空、非标题、非代码块的段落
    summary = "无描述"
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            continue
        if line.startswith("```"):
            continue
        if line.startswith("|"):
            continue  # 表格行
        # 去掉行内 markdown 标记（粗体、代码、链接）
        cleaned = re.sub(r"\*\*?|`{1,3}|\[|\]\([^)]*\)", "", line)
        summary = cleaned[:120]
        break

    return (title, summary)
