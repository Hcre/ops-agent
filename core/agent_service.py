from __future__ import annotations

import asyncio
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from config import AgentConfig
from core.agent_loop import AgentLoop, LoopState
from managers.audit_logger import AuditLogger
from tools.registry import ToolRegistry

WEB_READONLY_TOOL_NAMES = frozenset(
    {
        "get_system_snapshot",
        "get_disk_detail",
        "get_process_detail",
        "get_network_detail",
        "get_logs",
        "load_skill",
    }
)


class AgentSessionNotFound(KeyError):
    pass


class AgentSessionBusy(RuntimeError):
    pass


class _NullTracker:
    def set_result(self, result) -> None:
        return None


class WebReadOnlyUI:
    """Non-blocking UI adapter for HTTP-driven read-only Agent turns."""

    def print_banner(self, *args, **kwargs) -> None:
        return None

    def print_answer(self, *args, **kwargs) -> None:
        return None

    def print_error(self, *args, **kwargs) -> None:
        return None

    def print_info(self, *args, **kwargs) -> None:
        return None

    def print_mode_change(self, *args, **kwargs) -> None:
        return None

    def print_injection_result(self, *args, **kwargs) -> None:
        return None

    def print_intent_result(self, *args, **kwargs) -> None:
        return None

    def print_permission_decision(self, *args, **kwargs) -> None:
        return None

    def print_loop_state(self, *args, **kwargs) -> None:
        return None

    def print_hook_start(self, *args, **kwargs) -> None:
        return None

    def print_hook_result(self, *args, **kwargs) -> None:
        return None

    def print_confirm_request(self, *args, **kwargs) -> None:
        raise RuntimeError("Web read-only mode cannot request terminal confirmation")

    def start_thought(self) -> None:
        return None

    def update_thought(self, chunk: str) -> None:
        return None

    def stop_thought(self) -> None:
        return None

    @contextmanager
    def tool_execution_tracker(self, *args, **kwargs):
        yield _NullTracker()

    async def async_prompt(self) -> str:
        raise RuntimeError("Web Agent cannot read terminal input")

    async def confirm(self, prompt: str) -> bool:
        raise RuntimeError("Web read-only mode cannot confirm operations")

    async def confirm_tool_execution(self, *args, **kwargs) -> bool:
        raise RuntimeError("Web read-only mode cannot confirm tool execution")


class SessionEventSink:
    def __init__(
        self,
        session_id: str,
        publisher: Callable[[str, str | None, str, dict], None],
    ) -> None:
        self.session_id = session_id
        self.request_id: str | None = None
        self._publisher = publisher

    def emit(self, event_type: str, payload: dict) -> None:
        self._publisher(self.session_id, self.request_id, event_type, payload)


@dataclass
class AgentSessionContext:
    session_id: str
    state: LoopState
    sink: SessionEventSink
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    loop: AgentLoop | None = None
    active_task: asyncio.Task | None = None


class AgentService:
    """Owns serialized, read-only Agent turns for Web sessions."""

    def __init__(
        self,
        config: AgentConfig,
        *,
        publisher: Callable[[str, str | None, str, dict], None],
        result_callback: Callable[[str, str, str | None, str | None], None],
        registry: ToolRegistry | None = None,
        loop_factory=AgentLoop,
    ) -> None:
        self.config = config
        self._publisher = publisher
        self._result_callback = result_callback
        self._registry = (registry or ToolRegistry()).filtered(
            WEB_READONLY_TOOL_NAMES
        )
        self._loop_factory = loop_factory
        self._sessions: dict[str, AgentSessionContext] = {}

    def create_session(self, session_id: str) -> None:
        if session_id in self._sessions:
            return
        sink = SessionEventSink(session_id, self._publisher)
        self._sessions[session_id] = AgentSessionContext(
            session_id=session_id,
            state=LoopState(
                messages=[],
                session_id=session_id,
                permission_mode="plan",
            ),
            sink=sink,
        )

    def get_session(self, session_id: str) -> AgentSessionContext | None:
        return self._sessions.get(session_id)

    def submit_message(self, session_id: str, content: str) -> str:
        context = self._sessions.get(session_id)
        if context is None:
            raise AgentSessionNotFound(session_id)
        if context.active_task is not None and not context.active_task.done():
            raise AgentSessionBusy(session_id)

        request_id = str(uuid.uuid4())
        context.sink.request_id = request_id
        context.active_task = asyncio.create_task(
            self._run_turn(context, request_id, content)
        )
        return request_id

    async def _ensure_loop(self, context: AgentSessionContext) -> AgentLoop:
        if context.loop is None:
            auditor = AuditLogger(Path(self.config.audit_dir), context.session_id)
            context.loop = self._loop_factory(
                self.config,
                registry=self._registry,
                auditor=auditor,
                session_id=context.session_id,
                ui=WebReadOnlyUI(),
                event_sink=context.sink,
                allowed_tool_names=WEB_READONLY_TOOL_NAMES,
            )
            await context.loop.initialize()
        return context.loop

    async def _run_turn(
        self,
        context: AgentSessionContext,
        request_id: str,
        content: str,
    ) -> None:
        async with context.lock:
            context.sink.request_id = request_id
            context.sink.emit(
                "message.accepted",
                {"message_id": request_id},
            )
            try:
                loop = await self._ensure_loop(context)
                answer = await loop.handle_message(content, context.state)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                message = str(exc)[:500] or exc.__class__.__name__
                context.sink.emit(
                    "request.failed",
                    {"code": "agent_error", "message": message},
                )
                self._result_callback(
                    context.session_id,
                    request_id,
                    None,
                    message,
                )
            else:
                context.sink.emit(
                    "assistant.completed",
                    {
                        "message_id": request_id,
                        "answer_chars": len(answer),
                    },
                )
                self._result_callback(
                    context.session_id,
                    request_id,
                    answer,
                    None,
                )
            finally:
                context.active_task = None

    async def close(self) -> None:
        tasks = [
            context.active_task
            for context in self._sessions.values()
            if context.active_task is not None and not context.active_task.done()
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
