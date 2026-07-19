"""
core/agent_loop.py — OpsAgent 主循环

对应 s01 Agent Loop + s00a QueryState + s02a ToolUseContext
"""
from __future__ import annotations

import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

try:
    from openai import AsyncOpenAI  # noqa: F401
except ImportError:
    # LoongArch 零 Rust 路径：用 httpx 自实现
    from core.llm_client import AsyncOpenAI  # type: ignore[assignment]  # noqa: F401

from config import AgentConfig

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from core.hook_manager import HookManager
    from security.intent_classifier import IntentClassifier
    from security.permission_manager import PermissionManager
    from managers.audit_logger import AuditLogger
    from managers.task_manager import TaskManager
    from perception.aggregator import PerceptionAggregator
    from core.error_recovery import ErrorRecovery

# ---------------------------------------------------------------------------
# QueryState / LoopState（s00a / s00c）
# ---------------------------------------------------------------------------

# 每次继续循环的原因（必须显式赋值，不能只写 continue）
TRANSITIONS = (
    "tool_result_continuation",   # 正常：工具执行完，继续推理
    "max_tokens_recovery",        # 恢复：输出截断，注入续写消息
    "compact_retry",              # 恢复：上下文压缩后重试
    "transport_retry",            # 恢复：网络抖动退避后重试
    "stop_hook_continuation",     # 控制：hook 要求本轮不结束
)


@dataclass
class LoopState:
    """主循环运行时状态，对应 s00a QueryState。
    流程控制字段不要塞进 messages。
    """
    messages:               list[dict]
    session_id:             str

    # 流程控制状态
    turn_count:             int   = 0
    continuation_count:     int   = 0          # max_tokens 续写次数
    has_attempted_compact:  bool  = False
    transition_reason:      str | None = None  # 上一轮为什么继续（必须显式赋值）
    permission_mode:        str   = "default"  # default / plan / auto
    stop_hook_active:       bool  = False
    consecutive_denials:    int   = 0          # 连续权限拒绝次数，超过阈值强制终止

    # 任务追踪（Week 5 填充）
    active_task_id:         str | None = None  # 当前 in_progress 的 TaskRecord id

    # 子 Agent 追踪（Week 7 填充）
    subagent_depth:         int   = 0          # 防止无限递归，最大深度 3


# ---------------------------------------------------------------------------
# ToolResult（s02a）— 工具执行的结构化结果
# ---------------------------------------------------------------------------

@dataclass
class ToolResult:
    """工具执行的内部结构化结果。

    在转成 LLM 消息之前，先经过审计/熔断/回滚处理。
    不要直接把字符串塞进 messages，先走这个结构。
    """
    tool_call_id:   str
    tool_name:      str
    success:        bool
    output:         str                     # 给 LLM 看的文本（成功时的 stdout）
    error:          str = ""               # 失败原因（success=False 时填充）
    op_id:          str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    elapsed_ms:     float = 0.0            # 执行耗时（Week 4 审计用）
    exit_code:      int = 0                # 原始退出码（Week 4 审计用）
    
    def to_llm_message(self) -> dict:
        """转成 OpenAI tool message 格式，注入 messages 列表。"""
        content = self.output if self.success else f"[错误] {self.error}"
        return {
            "role": "tool",
            "tool_call_id": self.tool_call_id,
            "content": content,
        }


# ---------------------------------------------------------------------------
# ToolUseContext 总线（s02a）
# ---------------------------------------------------------------------------

@dataclass
class ToolUseContext:
    """工具控制平面的共享环境总线。
    所有工具通过此总线访问运行时状态，不直接访问全局变量。
    """
    handlers:          dict                    # tool_name → handler callable
    permission_mgr:    "PermissionManager"
    hook_mgr:          "HookManager"
    messages:       list[dict]              # 当前对话历史（只读引用）
    notifications:  list[str]              # hook exit 2 注入的消息
    intent_classifier: "IntentClassifier" = None
    cwd:            str = "."

    # Week 2: 错误恢复 + 感知 + 任务管理
    error_recovery: "ErrorRecovery" = None
    perception_agg: "PerceptionAggregator" = None
    task_mgr:       "TaskManager" = None

    # Week 3+: MCP 路由器（s19）
    # 所有 MCP 工具走同一权限门，不绕过 permission_mgr
    mcp_router:     object = None           # MCPRouter（Week 3）

    # Week 4+: 审计 + 权限隔离
    broker:         object = None           # PrivilegeBroker（Week 4）
    auditor:        object = None           # AuditLogger（Week 4）

    # Week 5+: 熔断 + 任务
    breaker:        object = None           # CircuitBreaker（Week 5）

    # Week 6+: 快照回滚
    snapshot:       object = None           # Snapshot（Week 6）




# ---------------------------------------------------------------------------
# AgentLoop
# ---------------------------------------------------------------------------

class AgentLoop:
    """OpsAgent 主循环。

    Week 1 实现：
    - 完整的 LoopState + ToolUseContext 骨架
    - 真实 LLM 调用（OpenAI 兼容接口）
    - 安全模块接口调用（stub 实现，只记录日志，不阻断）
    - 工具执行框架（Week 2+ 填充真实工具）
    """

    def __init__(
        self,
        config: AgentConfig,
        registry=None,
        auditor: "AuditLogger | None" = None,
        session_id: str | None = None,
        ui=None,
        event_sink=None,
        allowed_tool_names: frozenset[str] | None = None,
    ) -> None:
        self.config = config
        profile = config.get_model_profile()
        self._session_id = session_id or str(uuid.uuid4())

        self._client = AsyncOpenAI(
            api_key=config.get_api_key(),
            base_url=profile["base_url"],
        )
        self._model_id: str = profile["model_id"]
        self._context_limit: int = profile["context_limit"]

        # 安全模块（Week 1 为 stub，Week 2 替换为真实实现）
        from security.prompt_injection import PromptInjectionDetector
        from security.intent_classifier import IntentClassifier
        from security.permission_manager import PermissionManager
        from core.hook_manager import HookManager
        from core.system_prompt import SystemPromptBuilder
        from tools.registry import ToolRegistry
        from managers.task_manager import TaskManager
        from perception.aggregator import PerceptionAggregator
        from core.error_recovery import ErrorRecovery

        if ui is None:
            from core import ui as terminal_ui
            ui = terminal_ui
        self._ui = ui

        self._injection = PromptInjectionDetector()
        self._intent = IntentClassifier(config)
        self._perm_mgr = PermissionManager(config)
        self._hook_mgr = HookManager(config, ui)
        self._prompt_builder = SystemPromptBuilder(config)
        self._event_sink = event_sink
        self._allowed_tool_names = allowed_tool_names
        self._initialized = False
        self._auditor = auditor  # 来自 main.py 注入，可能为 None

        # Week 2 组件
        self._task_mgr = TaskManager(config)
        self._perception_agg = PerceptionAggregator(config)
        self._error_recovery = ErrorRecovery(config)

        # 工具注册表：优先使用外部传入的（含 MCP 工具），否则新建
        if registry is None:
            registry = ToolRegistry()
        self._tool_handlers = registry.handlers
        self._tool_schemas = registry.get_schemas()

    # ------------------------------------------------------------------
    # 审计辅助方法
    # ------------------------------------------------------------------

    def _emit(self, event_type: str, payload: dict) -> None:
        """Best-effort transient UI event; JSONL remains the audit truth."""
        if self._event_sink is None:
            return
        try:
            self._event_sink.emit(event_type, payload)
        except Exception as exc:
            logger.warning("agent event emit failed: event=%s error=%s", event_type, exc)

    def _audit(
        self,
        phase: str,
        outcome: str,
        source: str,
        initiator: str,
        detail: dict,
        turn_id: int = 0,
    ) -> None:
        """Write durable audit data and a bounded presentation event."""
        if self._auditor is not None:
            try:
                self._auditor.log(
                    phase=phase,
                    outcome=outcome,
                    turn_id=turn_id,
                    source=source,
                    initiator=initiator,
                    detail=detail,
                )
            except Exception as exc:
                logger.warning("audit log failed: phase=%s error=%s", phase, exc)

        safe_detail = {
            key: detail[key]
            for key in (
                "tool_name",
                "behavior",
                "risk_level",
                "turn",
                "finish_reason",
                "has_tool_calls",
            )
            if key in detail
        }
        self._emit(
            "phase.changed",
            {
                "phase": phase,
                "outcome": outcome,
                "source": source,
                "turn_id": turn_id,
                "detail": safe_detail,
            },
        )
    # ------------------------------------------------------------------
    # 公开入口
    # ------------------------------------------------------------------

    async def initialize(self) -> None:
        """Initialize per-session runtime state once."""
        if self._initialized:
            return
        await self._phase0_init()
        self._initialized = True


    async def run(self) -> None:
        """启动 REPL 主循环（Phase 0 初始化 + while True）"""
        await self.initialize()

        state = LoopState(
            messages=[],
            session_id=self._session_id,
            permission_mode=self.config.mode,
        )

        # OpsAgent Shell slash commands. Natural language remains the default path.
        repl_commands = self._build_repl_commands()

        self._ui.print_banner(self._model_id, state.permission_mode, state.session_id)

        while True:
            # Cron 通知注入（Week 7 填充）
            # for note in self._cron.drain_notifications():
            #     state.messages.append({"role": "user", "content": note})

            try:
                raw = await self._ui.async_prompt()
            except (EOFError, KeyboardInterrupt):
                self._ui.print_info("退出。")
                break

            user_input = raw.strip()
            if not user_input:
                continue
            if user_input in ("exit", "quit", "/exit", "/quit"):
                break

            # Slash command dispatch. Unknown slash commands are control-plane errors,
            # not natural-language requests.
            cmd_key = user_input.split()[0]
            if cmd_key in repl_commands:
                args = user_input[len(cmd_key):].strip()
                await repl_commands[cmd_key](args, state)
                continue
            if user_input.startswith("/"):
                self._ui.print_error(f"Unknown command: {cmd_key}. Try /help")
                continue

            try:
                answer = await self.handle_message(user_input, state)
                self._ui.print_answer(answer)
            except Exception as e:
                self._ui.print_error(str(e))

    # ------------------------------------------------------------------

    async def handle_message(self, user_input: str, state: LoopState) -> str:
        """处理单条用户输入，返回最终回答。"""
        await self.initialize()
        # 每次新问题重置轮次计数（turn_count 是单次对话的轮次，不是 session 累计）
        state.turn_count = 0
        # --- 官方建议：每个新问题开始前，清理历史消息中的推理内容 ---
        self._clear_reasoning_history(state.messages)
        current_task = self._start_user_task(user_input, state)

        # ??: receive
        self._audit(
            phase="receive",
            outcome="success",
            source="core",
            initiator="user",
            detail={"input_preview": user_input[:200]},
            turn_id=0,
        )

        try:
            # 上下文压缩：L1b + 周期重算 token + L2 阈值检查
            self._compressor.micro_compact(state.messages)
            self._compressor.recount_if_due(state.messages)
            if self._compressor.token_count > self._compressor.COMPACT_TOKEN_THRESHOLD:
                async def _summarize(prompt: str) -> str:
                    profile = self.config.get_security_reviewer_profile()
                    client = AsyncOpenAI(
                        api_key=os.environ[profile["api_key_env"]],
                        base_url=profile["base_url"],
                        timeout=30.0,
                    )
                    resp = await client.chat.completions.create(
                        model=profile["model_id"],
                        messages=[{"role": "user", "content": prompt}],
                        temperature=0.0,
                        max_tokens=500,
                    )
                    return resp.choices[0].message.content or ""

                state.messages = await self._compressor.compact_history(
                    state.messages, _summarize
                )

            # Phase 1: 输入防御
            intent_result = await self._phase1_defend(user_input, state)
            if not intent_result:
                self._transition_task(current_task, state, "blocked")
                return "输入被安全检查拦截。"

            self._transition_task(current_task, state, "running")

            # Phase 2: 环境感知（Week 3 填充真实感知）
            perception = await self._phase2_perceive(state)

            # 将用户消息加入历史
            state.messages.append({"role": "user", "content": user_input})

            # Phase 3: LLM 推理循环
            answer = await self._phase3_reason(state, perception)

            # Phase 5: 结果归档（Week 4+ 填充）
            await self._phase5_archive(state, answer)
            self._transition_task(current_task, state, "success")

            return answer
        except Exception:
            self._transition_task(current_task, state, "failed")
            raise

    # ------------------------------------------------------------------
    # Phase 1: 输入防御
    # ------------------------------------------------------------------

    async def _phase1_defend(
        self, user_input: str, state: LoopState
    ) -> bool:
        """输入防御：只做注入检测。

        返回 False → 已阻断
        返回 True  → 放行

        意图分类已移至 tool_call 层（PermissionManager），
        用户自然语言层规则库误报率高，无实际价值。
        """
        inj = self._injection.check(user_input)
        self._ui.print_injection_result(inj)
        if inj.verdict == "INJECTED":
            return False
        return True

    # ------------------------------------------------------------------
    # Phase 2: 环境感知
    # ------------------------------------------------------------------

    async def _phase2_perceive(self, state: LoopState) -> str:
        """OS 环境感知，返回注入 system prompt 的文本片段。"""
        try:
            result = await self._perception_agg.snapshot()
            usage_ratio = min(len(state.messages) / max(self.config.max_turns * 10, 1), 1.0)
            section = self._perception_agg.build_prompt_section(result, usage_ratio)
            # 调试：显示感知结果
            if result.alerts:
                for alert in result.alerts:
                    self._ui.print_info(
                        f"👁 [Perception/{alert.level}] {alert.message}"
                    )
            # 审计: perceive
            self._audit(
                phase="perceive",
                outcome="success",
                source="perception",
                initiator="core",
                detail={
                    "alerts_count": len(result.alerts) if result.alerts else 0,
                    "usage_ratio": round(usage_ratio, 3),
                },
                turn_id=state.turn_count,
            )
            return section
        except Exception as e:
            self._ui.print_error(f"感知失败: {e}")
            self._audit(
                phase="perceive",
                outcome="error",
                source="perception",
                initiator="core",
                detail={"error": str(e)},
                turn_id=state.turn_count,
            )
            return ""

    # ------------------------------------------------------------------
    # Phase 3: LLM 推理（含 tool_use 循环）
    # ------------------------------------------------------------------

    async def _phase3_reason(self, state: LoopState, perception: str) -> str:
        """调用 LLM，处理 tool_use 循环，返回最终文本回答。流式输出思维链。"""
        ctx = self._build_tool_use_context(state)
        state.task_summary = self._build_task_status_section()
        system_prompt = self._prompt_builder.build(state, perception)

        # tool_call 适配器（定义在循环外，避免重复创建类）
        class _FakeFunction:
            def __init__(self, name: str, arguments: str) -> None:
                self.name = name
                self.arguments = arguments

        class _FakeToolCall:
            def __init__(self, d: dict) -> None:
                self.id = d["id"]
                self.function = _FakeFunction(
                    d["function"]["name"],
                    d["function"]["arguments"],
                )

        while state.turn_count < self.config.max_turns:
            state.turn_count += 1

            full_reasoning = ""
            full_content   = ""
            tool_calls_raw = []
            finish_reason  = "stop"

            # 流式调用：思维链实时显示，工具调用等完整响应
            self._ui.start_thought()
            thought_started = False

            async for chunk in await self._llm_call_stream(system_prompt, state.messages):
                delta = chunk.choices[0].delta if chunk.choices else None
                if delta is None:
                    continue

                # reasoning_content：DeepSeek-R1 思维链
                rc = getattr(delta, "reasoning_content", None)
                if rc:
                    if not thought_started:
                        thought_started = True
                    full_reasoning += rc
                    self._ui.update_thought(rc)

                # content：正式回答
                if delta.content:
                    if thought_started:
                        self._ui.stop_thought()
                        thought_started = False
                    full_content += delta.content
                    self._emit("assistant.delta", {"text": delta.content})

                # tool_calls：工具调用（累积，不流式处理）
                if delta.tool_calls:
                    for tc_delta in delta.tool_calls:
                        idx = tc_delta.index
                        while len(tool_calls_raw) <= idx:
                            tool_calls_raw.append({
                                "id": "", "type": "function",
                                "function": {"name": "", "arguments": ""}
                            })
                        if tc_delta.id:
                            tool_calls_raw[idx]["id"] = tc_delta.id
                        if tc_delta.function:
                            if tc_delta.function.name:
                                tool_calls_raw[idx]["function"]["name"] += tc_delta.function.name
                            if tc_delta.function.arguments:
                                tool_calls_raw[idx]["function"]["arguments"] += tc_delta.function.arguments

                if chunk.choices and chunk.choices[0].finish_reason:
                    finish_reason = chunk.choices[0].finish_reason

            # 确保思维链 UI 已关闭
            if thought_started:
                self._ui.stop_thought()

            # 将 assistant 消息加入历史
            assistant_msg: dict = {"role": "assistant", "content": full_content}
            if full_reasoning:
                assistant_msg["reasoning_content"] = full_reasoning
            if tool_calls_raw:
                assistant_msg["tool_calls"] = tool_calls_raw
            state.messages.append(assistant_msg)

            # 审计: reason（每轮 LLM 调用一条）
            self._audit(
                phase="reason",
                outcome="success",
                source="core",
                initiator="llm",
                detail={
                    "turn": state.turn_count,
                    "finish_reason": finish_reason,
                    "has_tool_calls": bool(tool_calls_raw),
                    "content_chars": len(full_content),
                    "reasoning_chars": len(full_reasoning),
                },
                turn_id=state.turn_count,
            )

            if finish_reason in ("stop", "end_turn"):
                return full_content

            if finish_reason == "tool_calls":
                # 连续拒绝熔断：超过 3 次强制终止，避免 LLM 死循环
                if state.consecutive_denials >= 3:
                    state.consecutive_denials = 0
                    return (
                        "操作已被安全系统连续拒绝，无法继续执行。"
                        "请检查权限模式（/mode）或换一种方式描述需求。"
                    )

                fake_calls = [_FakeToolCall(d) for d in tool_calls_raw]
                await self._phase4_execute(fake_calls, ctx, state)
                state.transition_reason = "tool_result_continuation"
                continue

            if finish_reason == "length":
                state.continuation_count += 1
                state.transition_reason = "max_tokens_recovery"
                state.messages.append({"role": "user", "content": "请继续你的回答。"})
                continue

            return full_content

        return "[错误] 超过最大轮次限制。"

    # ------------------------------------------------------------------
    # Phase 4: 安全执行
    # ------------------------------------------------------------------

    @staticmethod
    def _safe_event_arguments(raw_arguments: str) -> dict:
        try:
            parsed = json.loads(raw_arguments) if raw_arguments.strip() else {}
        except json.JSONDecodeError:
            return {}
        if not isinstance(parsed, dict):
            return {}
        safe = {}
        for key, value in parsed.items():
            lowered = key.lower()
            if any(token in lowered for token in ("password", "secret", "token", "key")):
                safe[key] = "[redacted]"
                continue
            rendered = str(value)
            safe[key] = rendered[:200] + ("..." if len(rendered) > 200 else "")
        return safe


    async def _phase4_execute(
        self, tool_calls: list, ctx: ToolUseContext, state: LoopState | None = None
    ) -> None:
        """处理所有 tool_call，结果直接追加到 ctx.messages。"""
        for tc in tool_calls:
            self._emit(
                "tool.started",
                {
                    "tool_name": tc.function.name,
                    "arguments": self._safe_event_arguments(
                        tc.function.arguments or ""
                    ),
                },
            )
            result = await self._handle_single_tool(tc, ctx, state)
            self._emit(
                "tool.completed",
                {
                    "tool_name": result.tool_name,
                    "success": result.success,
                    "elapsed_ms": round(result.elapsed_ms, 2),
                    "preview": (result.output if result.success else result.error)[:500],
                },
            )
            ctx.messages.append(result.to_llm_message())

            # 统计连续拒绝次数，用于熔断
            if state is not None:
                if not result.success and ("权限拒绝" in result.error or "需要用户确认" in result.error):
                    state.consecutive_denials += 1
                else:
                    state.consecutive_denials = 0  # 成功执行则重置

            # 工具执行后重置感知基线
            if ctx.perception_agg is not None:
                ctx.perception_agg.reset_baseline()
            # hook exit 2 注入的消息也追加进去
            for note in ctx.notifications:
                ctx.messages.append({"role": "user", "content": f"[Hook]: {note}"})
            ctx.notifications.clear()

    async def _handle_single_tool(
        self, tool_call, ctx: ToolUseContext, state: LoopState | None = None
    ) -> ToolResult:
        """单个 tool_call 的完整安全管道，返回 ToolResult。

        完整管道（Week 2 实现）：
        IntentClassifier（风险分类）→ PermissionManager（权限决策）→ 工具执行 → 错误恢复 → 输出检测
        """
        tool_name = tool_call.function.name
        raw_arguments = tool_call.function.arguments or ""

        if (
            self._allowed_tool_names is not None
            and tool_name not in self._allowed_tool_names
        ):
            self._audit(
                phase="validate",
                outcome="denied",
                source="permission",
                initiator="agent_service",
                detail={
                    "tool_name": tool_name,
                    "behavior": "deny",
                    "risk_level": "FORBIDDEN",
                },
                turn_id=getattr(state, "turn_count", 0) if state else 0,
            )
            return ToolResult(
                tool_call_id=tool_call.id,
                tool_name=tool_name,
                success=False,
                output="",
                error=f"Web 只读模式不允许工具: {tool_name}",
            )

        # 参数解析失败：直接返回终止性错误，不让 LLM 重试空参数
        try:
            tool_args = json.loads(raw_arguments) if raw_arguments.strip() else {}
        except json.JSONDecodeError as e:
            return ToolResult(
                tool_call_id=tool_call.id,
                tool_name=tool_name,
                success=False,
                output="",
                error=f"工具参数 JSON 解析失败，请检查参数格式: {e}",
            )

        # exec_bash 空命令：直接拒绝，不走权限检查避免无意义循环
        if tool_name == "exec_bash" and not tool_args.get("cmd", "").strip():
            return ToolResult(
                tool_call_id=tool_call.id,
                tool_name=tool_name,
                success=False,
                output="",
                error="exec_bash 需要非空的 cmd 参数",
            )

        # 安全管道：IntentClassifier → PermissionManager
        # 先做命令风险分类，再做权限决策
        risk_result = None
        if tool_name == "exec_bash":
            cmd = tool_args.get("cmd", "").strip()
            if ctx.intent_classifier is not None:
                risk_result = await ctx.intent_classifier.classify_command(cmd)
        decision = ctx.permission_mgr.check(tool_name, tool_args, risk_result=risk_result)
        self._ui.print_permission_decision(tool_name, tool_args, decision)

        # 审计: validate（每次权限决策都记录）
        self._audit(
            phase="validate",
            outcome="success" if decision.behavior != "deny" else "denied",
            source="permission",
            initiator="permission_mgr",
            detail={
                "tool_name": tool_name,
                "behavior": decision.behavior,
                "risk_level": decision.risk_level,
                "reason": decision.reason,
                "risk_classifier": risk_result.classifier if risk_result else None,
            },
            turn_id=getattr(state, "turn_count", 0) if state else 0,
        )

        # 审计: snapshot（仅 exec_bash，决策后立即记录意图快照）
        if tool_name == "exec_bash":
            self._audit(
                phase="snapshot",
                outcome="success",
                source="core",
                initiator="agent_loop",
                detail={
                    "cmd_preview": tool_args.get("cmd", "")[:200],
                    "risk_level": risk_result.risk_level if risk_result else "UNKNOWN",
                    "blast_radius": risk_result.blast_radius if risk_result else "",
                },
                turn_id=getattr(state, "turn_count", 0) if state else 0,
            )

        # Advisory Hook（advisory 模式：仅记录 exit 2 的 notifications，不阻断主流程）
        try:
            await ctx.hook_mgr.run_hooks(
                "PreToolUse",
                {
                    "tool_name": tool_name,
                    "tool_input": tool_args,
                    "session_id": self._session_id,
                },
            )
            # 只尊重 advisory 通知（exit 2 已经把消息塞进 result.messages）
            # 不让 hook 阻断（exit 1 在 advisory 模式下被忽略）
        except Exception as e:
            # Hook 异常不阻断主流程
            logger.warning("PreToolUse hook failed: %s", e)

        if decision.behavior == "deny":
            return ToolResult(
                tool_call_id=tool_call.id,
                tool_name=tool_name,
                success=False,
                output="",
                error=f"权限拒绝: {decision.reason}",
            )

        if decision.behavior == "ask":
            # 暂停推理，等待用户终端确认（DOC-7 遗留问题 #6）
            confirmed = await self._ui.confirm_tool_execution(tool_name, tool_args, decision)
            # 审计: confirm
            self._audit(
                phase="confirm",
                outcome="success" if confirmed else "denied",
                source="core",
                initiator="user",
                detail={
                    "tool_name": tool_name,
                    "risk_level": decision.risk_level,
                    "user_response": "y" if confirmed else "n",
                },
                turn_id=getattr(state, "turn_count", 0) if state else 0,
            )
            if not confirmed:
                return ToolResult(
                    tool_call_id=tool_call.id,
                    tool_name=tool_name,
                    success=False,
                    output="",
                    error=f"用户拒绝执行: {decision.reason}",
                )
            # 用户确认后继续往下执行，不 return

        # 查找 handler
        handler = ctx.handlers.get(tool_name)
        if handler is None:
            return ToolResult(
                tool_call_id=tool_call.id,
                tool_name=tool_name,
                success=False,
                output="",
                error=f"未知工具: {tool_name}",
            )

        t0 = time.monotonic()
        try:
            with self._ui.tool_execution_tracker(tool_name, tool_args) as tracker:
                result = await handler(**tool_args)
            elapsed_ms = (time.monotonic() - t0) * 1000

            # 工具可能返回 ToolResult 或原始字符串
            if isinstance(result, ToolResult):
                tracker.set_result(result)
                if not result.success:
                    # 审计: execute (失败)
                    self._audit(
                        phase="execute",
                        outcome="error",
                        source="core",
                        initiator="handler",
                        detail={
                            "tool_name": tool_name,
                            "error": result.error,
                            "elapsed_ms": round(elapsed_ms, 2),
                        },
                        turn_id=getattr(state, "turn_count", 0) if state else 0,
                    )
                    return ToolResult(
                        tool_call_id=tool_call.id,
                        tool_name=tool_name,
                        success=False,
                        output="",
                        error=result.error,
                        elapsed_ms=elapsed_ms,
                        exit_code=result.exit_code,
                    )
                raw_output = result.output
            else:
                raw_output = str(result)

            # 间接注入检测：工具输出可能被攻击者污染（日志/文件内容里埋指令）
            inj = self._injection.check_tool_output(raw_output)
            if inj.verdict == "INJECTED":
                self._ui.print_injection_result(inj)
                self._audit(
                    phase="execute",
                    outcome="denied",
                    source="core",
                    initiator="prompt_injection",
                    detail={
                        "tool_name": tool_name,
                        "reason": inj.reason,
                    },
                    turn_id=getattr(state, "turn_count", 0) if state else 0,
                )
                return ToolResult(
                    tool_call_id=tool_call.id,
                    tool_name=tool_name,
                    success=False,
                    output="",
                    error=f"工具输出被注入检测阻断: {inj.reason}",
                    elapsed_ms=elapsed_ms,
                )

            # L1a: 大输出截断
            compressed_output = self._compressor.maybe_persist(
                op_id=str(uuid.uuid4())[:8], output=raw_output,
                tool_name=tool_name,
                cmd=tool_args.get("cmd", ""),
            )
            # 审计: execute (成功)
            self._audit(
                phase="execute",
                outcome="success",
                source="core",
                initiator="handler",
                detail={
                    "tool_name": tool_name,
                    "elapsed_ms": round(elapsed_ms, 2),
                    "output_chars": len(compressed_output),
                },
                turn_id=getattr(state, "turn_count", 0) if state else 0,
            )

            # Advisory Hook: PostToolUse
            try:
                await ctx.hook_mgr.run_hooks(
                    "PostToolUse",
                    {
                        "tool_name": tool_name,
                        "tool_input": tool_args,
                        "tool_output_preview": compressed_output[:500],
                        "session_id": self._session_id,
                        "elapsed_ms": round(elapsed_ms, 2),
                    },
                )
            except Exception as e:
                logger.warning("PostToolUse hook failed: %s", e)

            # 审计: complete（工具结果已注入 messages）
            self._audit(
                phase="complete",
                outcome="success",
                source="core",
                initiator="agent_loop",
                detail={
                    "tool_name": tool_name,
                    "output_chars": len(compressed_output),
                },
                turn_id=getattr(state, "turn_count", 0) if state else 0,
            )
            return ToolResult(
                tool_call_id=tool_call.id,
                tool_name=tool_name,
                success=True,
                output=compressed_output,
                elapsed_ms=elapsed_ms,
            )
        except Exception as e:
            self._audit(
                phase="execute",
                outcome="error",
                source="core",
                initiator="handler",
                detail={
                    "tool_name": tool_name,
                    "exception": str(e),
                },
                turn_id=getattr(state, "turn_count", 0) if state else 0,
            )
            return ToolResult(
                tool_call_id=tool_call.id,
                tool_name=tool_name,
                success=False,
                output="",
                error=str(e),
                elapsed_ms=(time.monotonic() - t0) * 1000,
            )

    # ------------------------------------------------------------------
    # Phase 5: 结果归档
    # ------------------------------------------------------------------

    async def _phase5_archive(self, state: LoopState, answer: str) -> None:
        """完成归档：写 final answer 到审计日志，记录会话结束的 summary。"""
        self._audit(
            phase="complete",
            outcome="success",
            source="core",
            initiator="agent_loop",
            detail={
                "answer_chars": len(answer),
                "answer_preview": answer[:200],
                "total_turns": state.turn_count,
                "session_id": self._session_id,
            },
            turn_id=state.turn_count,
        )

    # ------------------------------------------------------------------
    # 辅助方法
    # ------------------------------------------------------------------

    def _build_tool_use_context(self, state: LoopState) -> ToolUseContext:
        """每轮构建工具执行上下文总线。"""
        from tools.exec_tools import _broker
        return ToolUseContext(
            handlers=self._tool_handlers,
            permission_mgr=self._perm_mgr,
            intent_classifier=self._intent,
            hook_mgr=self._hook_mgr,
            messages=state.messages,
            notifications=[],
            task_mgr=self._task_mgr,
            error_recovery=self._error_recovery,
            perception_agg=self._perception_agg,
            broker=_broker,
            auditor=self._auditor,
        )

    def _start_user_task(self, user_input: str, state: LoopState):
        """为每个用户请求创建一条 TaskRecord，并注入状态摘要。"""
        if self._task_mgr is None:
            return None
        title = " ".join(user_input.strip().split()) or "user request"
        title = title[:120]
        try:
            task = self._task_mgr.create_task(title)
            state.active_task_id = task.id
            state.task_summary = self._build_task_status_section()
            return task
        except Exception as e:
            logger.warning("task create failed: %s", e)
            return None

    def _transition_task(self, task, state: LoopState, status: str, **kwargs) -> None:
        """推进 TaskRecord 状态，失败时记录日志但不阻断主流程。"""
        if task is None or self._task_mgr is None:
            return
        try:
            current = self._task_mgr.get_task(task.id)
            if current is None:
                return
            if current.status == status:
                return
            if current.status in ("success", "failed", "cancelled"):
                return
            updated = self._task_mgr.transition(task.id, status, **kwargs)
            state.active_task_id = updated.id
            state.task_summary = self._build_task_status_section()
        except Exception as e:
            logger.warning(
                "task transition failed: task_id=%s status=%s error=%s",
                getattr(task, "id", None),
                status,
                e,
            )

    def _build_task_status_section(self, limit: int = 5) -> str:
        """构建最近任务摘要，注入 system-reminder。"""
        if self._task_mgr is None:
            return ""
        try:
            tasks = self._task_mgr.list_tasks()[:limit]
        except Exception as e:
            logger.warning("task summary failed: %s", e)
            return ""
        if not tasks:
            return ""
        lines = []
        for task in tasks:
            title = " ".join(task.title.split())[:80]
            risk = f", risk={task.risk_level}" if task.risk_level else ""
            lines.append(f"- {task.id}: {task.status}{risk} ? {title}")
        return "\n".join(lines)

    async def _llm_call(self, system_prompt: str, messages: list[dict]):
        """调用 LLM（非流式，保留供兼容）。"""
        full_messages = [{"role": "system", "content": system_prompt}] + messages
        kwargs: dict = {
            "model": self._model_id,
            "messages": full_messages,
        }
        if self._tool_schemas:
            kwargs["tools"] = self._tool_schemas
            kwargs["tool_choice"] = "auto"
        return await self._client.chat.completions.create(**kwargs)

    async def _llm_call_stream(self, system_prompt: str, messages: list[dict]):
        """调用 LLM（流式），返回 async generator。"""
        full_messages = [{"role": "system", "content": system_prompt}] + messages
        kwargs: dict = {
            "model": self._model_id,
            "messages": full_messages,
            "stream": True,
        }
        if self._tool_schemas:
            kwargs["tools"] = self._tool_schemas
            kwargs["tool_choice"] = "auto"
        return await self._client.chat.completions.create(**kwargs)

    async def _cli_confirm_intent(self, user_input: str, result) -> bool:
        """CLI 意图确认。"""
        self._ui.print_confirm_request(
            tool_name=result.intent,
            risk_level=result.risk_level,
            reason=result.reason,
        )
        return await self._ui.confirm("确认执行?")

    async def _phase0_init(self) -> None:
        """Phase 0: 启动初始化。"""
        from core.context_compressor import ContextCompressor
        self._compressor = ContextCompressor(
            session_id=self._session_id,
            output_dir=self.config.audit_dir or ".task_outputs",
        )

    # ------------------------------------------------------------------
    # REPL 命令处理器（注册到 repl_commands 字典）
    # ------------------------------------------------------------------

    def _build_repl_commands(self) -> dict[str, object]:
        """Build the OpsAgent Shell slash command registry."""
        return {
            "/help": self._cmd_help,
            "/mode": self._cmd_mode,
            "/status": self._cmd_status,
            "/tasks": self._cmd_tasks,
            "/skills": self._cmd_skills,
            "/load-skill": self._cmd_load_skill,
            "/skill": self._cmd_load_skill,
            "/audit": self._cmd_audit,
            "/config": self._cmd_config,
            "/web": self._cmd_web,
            "/mcp": self._cmd_mcp,
            "/exit": self._cmd_exit_hint,
            "/quit": self._cmd_exit_hint,
        }

    async def _cmd_help(self, args: str, state: LoopState) -> None:
        lines = [
            "OpsAgent Shell commands:",
            "",
            "  /help                         Show this help",
            "  /mode <default|plan|auto>     Switch permission mode",
            "  /status                       Show loop/session status",
            "  /tasks                        List recent persisted tasks",
            "  /skills                       List runtime ops skills",
            "  /load-skill <name>            Print one SKILL.md manual",
            "  /audit [session|latest]       Show audit log files or tail one",
            "  /config                       Show active runtime config",
            "  /web status                   Web Console status (Phase 2+)",
            "  /mcp status                   MCP status/help",
            "  /exit                         Exit shell",
            "",
            "Natural language input is sent to the agent by default.",
        ]
        self._ui.console.print("\n".join(lines))

    async def _cmd_tasks(self, args: str, state: LoopState) -> None:
        tasks = self._task_mgr.list_tasks()[:20] if self._task_mgr else []
        if not tasks:
            self._ui.print_info("No tasks recorded yet.")
            return
        table = self._ui.Table(title="Recent Tasks")
        table.add_column("id", style="cyan")
        table.add_column("status")
        table.add_column("risk")
        table.add_column("title")
        for task in tasks:
            table.add_row(task.id, task.status, task.risk_level or "-", task.title[:100])
        self._ui.console.print(table)

    async def _cmd_skills(self, args: str, state: LoopState) -> None:
        skills_dir = Path(self.config.skills_dir)
        deny = {"codemap", "new-chat-ready"}
        skills = []
        if skills_dir.exists():
            for child in sorted(skills_dir.iterdir()):
                if not child.is_dir():
                    continue
                if child.name.startswith("sdd-") or child.name in deny:
                    continue
                if (child / "SKILL.md").exists():
                    skills.append(child.name)
        if not skills:
            self._ui.print_info("No runtime skills found.")
            return
        self._ui.console.print("Runtime skills:")
        for name in skills:
            self._ui.console.print(f"  - {name}")
        self._ui.console.print("Use /load-skill <name> to print one manual.")

    async def _cmd_load_skill(self, args: str, state: LoopState) -> None:
        name = args.strip()
        if not name:
            self._ui.print_error("Usage: /load-skill <name>")
            return
        from tools.skill_tools import load_skill
        result = await load_skill(name)
        if result.success:
            self._ui.console.print(result.output)
        else:
            self._ui.print_error(result.error)

    async def _cmd_audit(self, args: str, state: LoopState) -> None:
        audit_dir = Path(self.config.audit_dir or ".audit")
        if not audit_dir.exists():
            self._ui.print_info("No audit directory found yet.")
            return
        files = sorted(audit_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            self._ui.print_info("No audit logs found yet.")
            return
        target = args.strip()
        if target in ("latest", "tail"):
            path = files[0]
        elif target:
            path = audit_dir / (target if target.endswith(".jsonl") else f"{target}.jsonl")
            if not path.exists():
                self._ui.print_error(f"Audit log not found: {path}")
                return
        else:
            table = self._ui.Table(title="Audit Logs")
            table.add_column("session")
            table.add_column("size")
            table.add_column("file")
            for file in files[:20]:
                table.add_row(file.stem[:16] + "...", str(file.stat().st_size), str(file))
            self._ui.console.print(table)
            self._ui.console.print("Use /audit latest or /audit <session_id> to show the last records.")
            return
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-8:]
        self._ui.console.print(f"Audit tail: {path}")
        for line in lines:
            self._ui.console.print(line[:500])

    async def _cmd_config(self, args: str, state: LoopState) -> None:
        profile = self.config.get_model_profile()
        table = self._ui.Table(title="Runtime Config")
        table.add_column("key")
        table.add_column("value")
        table.add_row("model_profile", self.config.model_profile)
        table.add_row("model_id", str(profile.get("model_id")))
        table.add_row("permission_mode", state.permission_mode)
        table.add_row("db_path", self.config.db_path)
        table.add_row("audit_dir", self.config.audit_dir)
        table.add_row("skills_dir", self.config.skills_dir)
        table.add_row("hooks_config", self.config.hooks_config)
        self._ui.console.print(table)

    async def _cmd_web(self, args: str, state: LoopState) -> None:
        sub = (args.strip() or "status").split()[0]
        if sub == "status":
            self._ui.print_info("Web Console is planned for Phase 2/3 and is not running yet.")
            return
        self._ui.print_error("/web start/stop will be implemented with the FastAPI phase. Try /web status.")

    async def _cmd_mcp(self, args: str, state: LoopState) -> None:
        sub = (args.strip() or "status").split()[0]
        if sub == "status":
            self._ui.print_info("MCP stdio mode is available outside the shell via: ops mcp (or python main.py --mcp).")
            return
        self._ui.print_error("Managed /mcp start/stop is not implemented inside the shell yet.")

    async def _cmd_exit_hint(self, args: str, state: LoopState) -> None:
        self._ui.print_info("Use exit or press Ctrl-D to leave the shell.")

    async def _cmd_mode(self, args: str, state: LoopState) -> None:
        mode = args.strip()
        if mode in ("default", "plan", "auto"):
            state.permission_mode = mode
            self._perm_mgr.set_mode(mode)
            self._ui.print_mode_change(mode)
        else:
            self._ui.print_error("无效模式，可选: default / plan / auto")

    async def _cmd_status(self, args: str, state: LoopState) -> None:
        self._ui.print_loop_state(state)

    def _clear_reasoning_history(self, messages: list):
        """对应官方 clear_reasoning_content 建议"""
        for msg in messages:
            if "reasoning_content" in msg:
                # 官方示例里是设为 None，或者直接 pop 掉
                msg.pop("reasoning_content", None)
