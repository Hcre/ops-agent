from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from api.models import SessionCreateRequest, SessionMessageRequest
from api.operations import create_operations_router
from api.runtime import WebRuntime
from api.settings import create_mcp_status_router, create_settings_router
from config import AgentConfig
from core.agent_service import AgentService, AgentSessionBusy

TASK_STATUSES = {"pending", "running", "success", "failed", "blocked", "cancelled"}
WEB_DIST = Path(__file__).resolve().parents[1] / "web" / "dist"


def _format_sse(event: dict) -> str:
    payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    return (
        f"id: {event['sequence']}\n"
        f"event: {event['event']}\n"
        f"data: {payload}\n\n"
    )


def create_app(
    config: AgentConfig | None = None,
    agent_service_factory=AgentService,
) -> FastAPI:
    runtime = WebRuntime(
        config or AgentConfig(),
        agent_service_factory=agent_service_factory,
    )
    web_dist = WEB_DIST
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await runtime.close()


    app = FastAPI(
        title="OpsAgent Web API",
        version="0.1.0",
        description="Read-only Agent API for the OpsAgent Web Console.",
        lifespan=lifespan,
    )
    app.state.runtime = runtime
    app.include_router(create_operations_router())
    app.include_router(create_settings_router())
    app.include_router(create_mcp_status_router())

    origins = os.getenv(
        "OPS_WEB_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[origin.strip() for origin in origins if origin.strip()],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )


    @app.get("/", include_in_schema=False, response_model=None)
    def root():
        index = web_dist / "index.html"
        if index.is_file():
            return FileResponse(index)
        return {"service": "ops-agent-web", "docs": "/docs", "health": "/api/health"}

    @app.get("/api/health")
    def health() -> dict:
        return runtime.health()

    @app.get("/api/config")
    def public_config() -> dict:
        return runtime.public_config()

    @app.post("/api/sessions", status_code=status.HTTP_201_CREATED)
    def create_session(request: SessionCreateRequest) -> dict:
        try:
            return runtime.create_session(request.mode)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/sessions/{session_id}")
    def get_session(session_id: str) -> dict:
        session = runtime.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="session not found")
        return session

    @app.post(
        "/api/sessions/{session_id}/messages",
        status_code=status.HTTP_202_ACCEPTED,
    )
    async def add_message(session_id: str, request: SessionMessageRequest) -> dict:
        content = request.content.strip()
        if not content:
            raise HTTPException(status_code=422, detail="message content must not be blank")
        try:
            result = runtime.add_message(session_id, content)
        except AgentSessionBusy as exc:
            raise HTTPException(status_code=409, detail="session is busy") from exc
        if result is None:
            raise HTTPException(status_code=404, detail="session not found")
        return result

    @app.get("/api/sessions/{session_id}/events")
    async def stream_events(
        session_id: str,
        request: Request,
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    ):
        if runtime.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            last_sequence = max(int(last_event_id or "0"), 0)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="invalid Last-Event-ID") from exc

        async def event_stream():
            async for event in runtime.iter_events(session_id, last_sequence):
                if await request.is_disconnected():
                    break
                yield _format_sse(event)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/tasks")
    def list_tasks(task_status: str | None = Query(default=None, alias="status")) -> dict:
        if task_status is not None and task_status not in TASK_STATUSES:
            raise HTTPException(status_code=400, detail="invalid task status")
        return {"items": runtime.list_tasks(task_status)}

    @app.get("/api/audit")
    def read_audit(
        session_id: str | None = None,
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict:
        try:
            return runtime.read_audit(session_id, limit)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    assets_dir = web_dist / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="web-assets")

    if web_dist.is_dir():

        @app.get("/{full_path:path}", include_in_schema=False, response_model=None)
        def spa_fallback(full_path: str):
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API route not found")

            candidate = (web_dist / full_path).resolve()
            try:
                candidate.relative_to(web_dist.resolve())
            except ValueError as exc:
                raise HTTPException(status_code=404, detail="file not found") from exc

            if candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(web_dist / "index.html")

    return app
