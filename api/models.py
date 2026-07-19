from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


RunMode = Literal["default", "plan", "auto"]


class SessionCreateRequest(BaseModel):
    mode: RunMode = "plan"


class SessionMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=20_000)


class OperationsSnapshot(BaseModel):
    snapshot_id: str
    sampled_at: str
    age_seconds: float
    stale: bool
    overall_status: Literal["critical", "warning", "partial", "healthy"]
    host: dict[str, Any]
    cpu: dict[str, Any]
    memory: dict[str, Any]
    disks: list[dict[str, Any]]
    processes: list[dict[str, Any]]
    interfaces: list[dict[str, Any]]
    listeners: list[dict[str, Any]]
    logs: list[dict[str, Any]]
    failed_services: list[dict[str, Any]]
    alerts: list[dict[str, Any]]
    sections: dict[str, dict[str, Any]]
    collection_errors: list[dict[str, Any]]


class SnapshotInterpretRequest(BaseModel):
    snapshot_id: str = Field(min_length=1, max_length=128)


class SnapshotInterpretation(BaseModel):
    snapshot_id: str
    generated_at: str
    model_id: str
    markdown: str
    cached: bool = False
