"""
tools/skill_runner.py — Skill 执行引擎

设计意图（mydocs/specs/2026-07-19-windows-ops-p1-design.md §4.2）：
  - 单一入口 `run_skill_action(skill, action, arguments, ctx)`
  - 跨平台：每个 action 声明 platforms；不支持时显式 SKIP（success=False）
  - 风险评级：read=LOW，write=按 action.risk 标注
  - 安全门：write action 必须经 AuditLogger；推荐使用 exec_bash 走 PermissionManager
  - Kylin 隔离：本模块不写任何 Kylin 专属逻辑；Kylin = linux 路径

Skill action 命名约定：`<skill-name>.<action-name>`
  - disk-cleanup.disk_usage
  - disk-cleanup.find_large_logs
  - log-analysis.system_errors
  - process-management.top_cpu

加载机制：skill 目录名含短横线（disk-cleanup），不能直接 import；
通过 importlib.util.spec_from_file_location 按文件路径加载。
"""
from __future__ import annotations

import asyncio
import importlib.util
import logging
import os
import platform as _platform
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping

from core.agent_loop import ToolResult

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------

PLATFORMS = ("linux", "windows", "darwin")
ActionHandler = Callable[..., Awaitable["ActionResult"]]


@dataclass(frozen=True)
class SkillAction:
    """单个 skill 动作的元数据。"""
    skill: str
    name: str                       # 动作短名（如 "disk_usage"）
    full_name: str                  # 完整名（如 "disk-cleanup.disk_usage"）
    risk: str                       # LOW / MEDIUM / HIGH / CRITICAL
    platforms: tuple[str, ...]
    action_type: str                # "read" 或 "write"
    handler: ActionHandler
    description: str = ""


@dataclass
class ActionResult:
    """Skill action 的内部结果（尚未包成 ToolResult）。"""
    success: bool
    output: str = ""
    error: str = ""
    data: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# 平台检测
# ---------------------------------------------------------------------------

_CURRENT_PLATFORM: str = "linux"  # default safe fallback


def detect_platform() -> str:
    """检测当前平台，返回 'linux' / 'windows' / 'darwin'。"""
    global _CURRENT_PLATFORM
    sysname = _platform.system().lower()
    if "linux" in sysname:
        _CURRENT_PLATFORM = "linux"
    elif "windows" in sysname:
        _CURRENT_PLATFORM = "windows"
    elif "darwin" in sysname or sysname == "mac":
        _CURRENT_PLATFORM = "darwin"
    return _CURRENT_PLATFORM


def current_platform() -> str:
    """获取已检测的平台（懒检测）。"""
    if _CURRENT_PLATFORM == "linux" and _platform.system().lower() not in ("linux",):
        # 懒检测
        return detect_platform()
    return _CURRENT_PLATFORM


# ---------------------------------------------------------------------------
# 注册表
# ---------------------------------------------------------------------------

_ACTIONS: dict[str, dict[str, SkillAction]] = {}


def register_action(action: SkillAction) -> None:
    """注册一个 skill action 到全局表。"""
    if action.skill not in _ACTIONS:
        _ACTIONS[action.skill] = {}
    if action.name in _ACTIONS[action.skill]:
        logger.warning(
            "skill_action_overwrite | skill=%s | action=%s",
            action.skill, action.name,
        )
    _ACTIONS[action.skill][action.name] = action


def list_actions(skill: str | None = None) -> list[SkillAction]:
    """列出已注册的 action。skill=None 列出全部。"""
    if skill is None:
        out: list[SkillAction] = []
        for actions in _ACTIONS.values():
            out.extend(actions.values())
        return out
    return list(_ACTIONS.get(skill, {}).values())


def get_action(skill: str, name: str) -> SkillAction | None:
    """获取已注册的 action。"""
    return _ACTIONS.get(skill, {}).get(name)


def _ensure_skill_scripts_loaded() -> None:
    """首次调用时懒加载 3 个 skill 的 scripts/<platform>.py。

    约定：每个 skill 在 `skills/<skill>/scripts/<platform>.py` 下有 `register(register_action)`
    函数；本函数动态按文件路径加载（skill 目录名含短横线）。
    """
    for skill in ("disk-cleanup", "log-analysis", "process-management"):
        if skill in _ACTIONS:
            continue
        plat = current_platform()
        # 定位脚本文件：相对 cwd 的 skills/<skill>/scripts/<plat>.py
        script_path = Path("skills") / skill / "scripts" / f"{plat}.py"
        if not script_path.exists():
            logger.warning(
                "skill_script_missing | skill=%s | platform=%s | path=%s",
                skill, plat, script_path,
            )
            _ACTIONS[skill] = {}
            continue

        module_name = f"skills_{skill.replace('-', '_')}_scripts_{plat}"
        try:
            spec = importlib.util.spec_from_file_location(module_name, script_path)
            if spec is None or spec.loader is None:
                logger.warning(
                    "skill_script_spec_failed | skill=%s | platform=%s",
                    skill, plat,
                )
                _ACTIONS[skill] = {}
                continue
            module = importlib.util.module_from_spec(spec)
            # 注册到 sys.modules 避免后续 import 重复加载
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
        except Exception as e:
            logger.warning(
                "skill_script_import_error | skill=%s | platform=%s | err=%s",
                skill, plat, e,
            )
            _ACTIONS[skill] = {}
            continue

        register_fn = getattr(module, "register", None)
        if register_fn is None:
            logger.warning(
                "skill_script_no_register | skill=%s | platform=%s",
                skill, plat,
            )
            _ACTIONS[skill] = {}
            continue
        try:
            register_fn(register_action)
        except Exception as e:
            logger.error(
                "skill_script_register_error | skill=%s | platform=%s | err=%s",
                skill, plat, e,
            )
            _ACTIONS[skill] = {}


# ---------------------------------------------------------------------------
# 风险等级
# ---------------------------------------------------------------------------

_RISK_LEVELS = frozenset({"LOW", "MEDIUM", "HIGH", "CRITICAL"})


def _normalize_risk(risk: str) -> str:
    """规范化风险等级字符串。"""
    r = (risk or "LOW").upper()
    return r if r in _RISK_LEVELS else "LOW"


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

async def run_skill_action(
    skill: str,
    action: str,
    arguments: Mapping[str, Any] | None = None,
    ctx: Any = None,
) -> ToolResult:
    """统一 skill action 入口。

    Args:
        skill: skill 目录名（如 "disk-cleanup"）
        action: action 短名（如 "disk_usage"）；也接受完整名 "disk-cleanup.disk_usage"
        arguments: 传给 handler 的参数
        ctx: ToolUseContext 或 None（无 ctx 时不写 audit）

    Returns:
        ToolResult(success, output, error, ...)

    行为约定：
        1. skill / action 校验失败 → success=False + 友好 error
        2. 平台不支持 → success=False + "动作 X 在 <platform> 不支持"
        3. handler 抛异常 → success=False + 异常 message（不传播）
        4. 写动作 → 触发 audit phase 'execute'；如 ctx 含 permission_mgr 且为 HIGH/CRITICAL 则记录建议 confirm
        5. 读动作 → 触发 audit phase 'receive'
    """
    t0 = time.monotonic()
    tool_call_id = str(uuid.uuid4())[:8]
    arguments = dict(arguments or {})

    # 解析完整名
    if "." in action and action.startswith(f"{skill}."):
        action = action[len(skill) + 1:]

    _ensure_skill_scripts_loaded()

    act = get_action(skill, action)
    if act is None:
        return ToolResult(
            tool_call_id=tool_call_id,
            tool_name="run_skill_action",
            success=False,
            output="",
            error=f"skill action 不存在: {skill}.{action}",
            elapsed_ms=(time.monotonic() - t0) * 1000,
        )

    # 平台支持检测
    plat = current_platform()
    if plat not in act.platforms:
        return ToolResult(
            tool_call_id=tool_call_id,
            tool_name="run_skill_action",
            success=False,
            output="",
            error=(
                f"动作 {act.full_name} 在 {plat} 不支持"
                f"（支持: {', '.join(act.platforms)}）"
            ),
            elapsed_ms=(time.monotonic() - t0) * 1000,
        )

    # 审计：读 receive / 写 execute
    _audit(ctx, "receive" if act.action_type == "read" else "execute",
           tool_call_id, act, arguments)

    # 执行 handler
    try:
        result = await act.handler(**arguments)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logger.exception("skill_action_handler_error | %s", act.full_name)
        return ToolResult(
            tool_call_id=tool_call_id,
            tool_name="run_skill_action",
            success=False,
            output="",
            error=f"handler 异常: {type(e).__name__}: {e}",
            elapsed_ms=(time.monotonic() - t0) * 1000,
        )

    # 包成 ToolResult
    if not isinstance(result, ActionResult):
        # handler 返回字符串：视为 output
        result = ActionResult(success=True, output=str(result))

    risk = _normalize_risk(act.risk)

    # 写动作 + HIGH/CRITICAL：建议走 PermissionManager；runner 不阻断，仅标注
    if act.action_type == "write" and risk in ("HIGH", "CRITICAL"):
        if ctx is not None and getattr(ctx, "permission_mgr", None) is not None:
            try:
                # 建议（不强制）：把 action 风险传给 permission_mgr，但不冒充 exec_bash
                logger.info(
                    "skill_action_write | %s | risk=%s | recommend_permission_check",
                    act.full_name, risk,
                )
            except Exception:
                pass

    _audit(ctx, "complete", tool_call_id, act, arguments, success=result.success)

    return ToolResult(
        tool_call_id=tool_call_id,
        tool_name="run_skill_action",
        success=result.success,
        output=result.output,
        error=result.error,
        elapsed_ms=(time.monotonic() - t0) * 1000,
    )


def _audit(ctx: Any, phase: str, tool_call_id: str,
           act: SkillAction, args: dict, *, success: bool = True) -> None:
    """触发 audit 记录（无 ctx 时静默跳过）。"""
    if ctx is None:
        return
    auditor = getattr(ctx, "auditor", None)
    if auditor is None:
        return
    log_fn = getattr(auditor, "log", None)
    if not callable(log_fn):
        return
    try:
        log_fn(
            phase=phase,
            outcome="success" if success else "fail",
            turn_id=getattr(ctx, "turn_id", 0),
            source="skill_runner",
            initiator="skill",
            detail={
                "tool_call_id": tool_call_id,
                "skill": act.skill,
                "action": act.full_name,
                "action_type": act.action_type,
                "risk": act.risk,
                "platform": current_platform(),
                "args_keys": sorted(args.keys()) if args else [],
            },
        )
    except Exception as e:
        logger.debug("skill_runner_audit_failed | %s | %s", phase, e)