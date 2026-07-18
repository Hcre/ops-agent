from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


RunMode = Literal["default", "plan", "auto"]


class SessionCreateRequest(BaseModel):
    mode: RunMode = "plan"


class SessionMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=20_000)
