from __future__ import annotations

import asyncio
import json
import os
import platform
import re
import threading
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

from api.operations import OperationsService
from config import AgentConfig
from core.agent_service import AgentService, AgentSessionBusy
from managers.task_manager import TaskManager

_SESSION_ID = re.compile(r"^[A-Za-z0-9-]{1,128}$")
_EVENT_HISTORY_LIMIT = 200
_SUBSCRIBER_QUEUE_LIMIT = 100


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _public_path(value: str) -> str:
    return Path(value).name or "."


@dataclass
class WebSession:
    id: str
    mode: str
    created_at: str
    messages: list[dict] = field(default_factory=list)
    events: deque[dict] = field(
        default_factory=lambda: deque(maxlen=_EVENT_HISTORY_LIMIT)
    )
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    sequence: int = 0
    busy: bool = False
    active_request_id: str | None = None


class WebRuntime:
    """Bridge between FastAPI, persisted control-plane data, and AgentService."""

    def __init__(self, config: AgentConfig, agent_service_factory=AgentService) -> None:
        self.config = config
        self.task_manager = TaskManager(config)
        self.operations = OperationsService(config)
        requested_mode = os.getenv("OPS_WEB_AGENT_MODE", "off").strip().lower()
        self.agent_mode = requested_mode if requested_mode in {"off", "readonly"} else "off"
        self._sessions: dict[str, WebSession] = {}
        self._lock = threading.RLock()
        self.agent_service = agent_service_factory(
            config,
            publisher=self.publish_event,
            result_callback=self.complete_request,
        )

    def health(self) -> dict:
        readonly_enabled = self.agent_mode == "readonly"
        return {
            "status": "ok",
            "service": "ops-agent-web",
            "version": "0.1.0",
            "mode": "plan",
            "platform": platform.system(),
            "architecture": platform.machine(),
            "python_version": platform.python_version(),
            "features": {
                "sessions": True,
                "tasks": True,
                "audit": True,
                "agent_execution": readonly_enabled,
                "event_stream": readonly_enabled,
                "command_execution": False,
                "operations_snapshot": True,
                "operations_interpretation": self.operations.interpretation_configured(),
            },
        }

    def public_config(self) -> dict:
        profile = self.config.get_model_profile()
        return {
            "model_profile": self.config.model_profile,
            "model_id": profile["model_id"],
            "security_reviewer_model": self.config.security_reviewer_model,
            "mode": "plan",
            "capability_mode": (
                "readonly" if self.agent_mode == "readonly" else "off"
            ),
            "max_turns": self.config.max_turns,
            "paths": {
                "db": _public_path(self.config.db_path),
                "audit": _public_path(self.config.audit_dir),
                "skills": _public_path(self.config.skills_dir),
            },
        }

    def create_session(self, mode: str) -> dict:
        if mode != "plan":
            raise ValueError("Web Agent currently supports plan mode only")
        session = WebSession(
            id=str(uuid.uuid4()),
            mode="plan",
            created_at=_now_iso(),
        )
        with self._lock:
            self._sessions[session.id] = session
        self.agent_service.create_session(session.id)
        return self._session_payload(session)

    def get_session(self, session_id: str) -> dict | None:
        with self._lock:
            session = self._sessions.get(session_id)
            return self._session_payload(session) if session else None

    def add_message(self, session_id: str, content: str) -> dict | None:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            if session.busy:
                raise AgentSessionBusy(session_id)

            message = {
                "id": str(uuid.uuid4()),
                "role": "user",
                "content": content,
                "created_at": _now_iso(),
            }
            session.messages.append(message)

            if self.agent_mode != "readonly":
                return {
                    "session_id": session.id,
                    "message": message,
                    "status": "received",
                    "agent_enabled": False,
                    "command_execution_enabled": False,
                    "execution_enabled": False,
                    "notice": (
                        "Set OPS_WEB_AGENT_MODE=readonly to enable the "
                        "read-only Agent."
                    ),
                }

            request_id = self.agent_service.submit_message(session.id, content)
            session.busy = True
            session.active_request_id = request_id
            return {
                "session_id": session.id,
                "message": message,
                "request_id": request_id,
                "status": "accepted",
                "agent_enabled": True,
                "command_execution_enabled": False,
                "execution_enabled": True,
            }

    def publish_event(
        self,
        session_id: str,
        request_id: str | None,
        event_type: str,
        payload: dict,
    ) -> None:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return
            session.sequence += 1
            event = {
                "session_id": session_id,
                "request_id": request_id,
                "sequence": session.sequence,
                "event": event_type,
                "timestamp": _now_iso(),
                "payload": payload,
            }
            session.events.append(event)
            subscribers = list(session.subscribers)

        for queue in subscribers:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(event)

    def complete_request(
        self,
        session_id: str,
        request_id: str,
        answer: str | None,
        error: str | None,
    ) -> None:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return
            session.busy = False
            session.active_request_id = None
            session.messages.append(
                {
                    "id": str(uuid.uuid4()),
                    "role": "assistant",
                    "content": answer if answer is not None else (error or "Agent failed"),
                    "created_at": _now_iso(),
                    "state": "complete" if answer is not None else "error",
                    "request_id": request_id,
                }
            )

    async def iter_events(
        self,
        session_id: str,
        last_sequence: int = 0,
    ) -> AsyncIterator[dict]:
        queue: asyncio.Queue = asyncio.Queue(maxsize=_SUBSCRIBER_QUEUE_LIMIT)
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise KeyError(session_id)
            replay = [
                event for event in session.events
                if event["sequence"] > last_sequence
            ]
            session.subscribers.add(queue)
            ready = {
                "session_id": session_id,
                "request_id": session.active_request_id,
                "sequence": session.sequence,
                "event": "session.ready",
                "timestamp": _now_iso(),
                "payload": {
                    "capability_mode": (
                        "readonly" if self.agent_mode == "readonly" else "off"
                    )
                },
            }

        try:
            yield ready
            for event in replay:
                yield event
            while True:
                try:
                    yield await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    yield {
                        "session_id": session_id,
                        "request_id": None,
                        "sequence": session.sequence,
                        "event": "heartbeat",
                        "timestamp": _now_iso(),
                        "payload": {},
                    }
        finally:
            with self._lock:
                session = self._sessions.get(session_id)
                if session is not None:
                    session.subscribers.discard(queue)

    def list_tasks(self, status: str | None = None) -> list[dict]:
        tasks = self.task_manager.list_tasks(status=status)  # type: ignore[arg-type]
        return [asdict(task) for task in tasks]

    def read_audit(self, session_id: str | None, limit: int) -> dict:
        audit_dir = Path(self.config.audit_dir)
        files = sorted(
            audit_dir.glob("*.jsonl") if audit_dir.exists() else [],
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        available = [path.stem for path in files]

        selected: Path | None = None
        if session_id is not None:
            if not _SESSION_ID.fullmatch(session_id):
                raise ValueError("invalid audit session id")
            selected = next((path for path in files if path.stem == session_id), None)
        elif files:
            selected = files[0]

        records: deque[dict] = deque(maxlen=limit)
        if selected is not None:
            with selected.open("r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        records.append(json.loads(line))
                    except json.JSONDecodeError:
                        records.append(
                            {
                                "outcome": "error",
                                "detail": {"reason": "invalid JSONL record"},
                            }
                        )

        return {
            "session_id": selected.stem if selected else session_id,
            "available_sessions": available,
            "records": list(records),
        }

    async def close(self) -> None:
        await self.agent_service.close()

    def _session_payload(self, session: WebSession) -> dict:
        return {
            "id": session.id,
            "mode": session.mode,
            "capability_mode": (
                "readonly" if self.agent_mode == "readonly" else "off"
            ),
            "event_url": f"/api/sessions/{session.id}/events",
            "busy": session.busy,
            "created_at": session.created_at,
            "messages": list(session.messages),
        }
