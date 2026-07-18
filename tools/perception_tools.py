"""Shell-backed perception compatibility tools for DOC-21 M0.

The public protocol remains stable while host command execution is disabled.
M1 may reconnect these names only to the read-only SandboxGateway.
"""

from __future__ import annotations

import uuid
from typing import Literal, Optional

from core.agent_loop import ToolResult

Mode = Literal["summary", "detail", "full"]
_ERROR = "EXECUTION_DISABLED_UNTIL_SANDBOX"


def _disabled(name: str) -> ToolResult:
    return ToolResult(
        tool_call_id=str(uuid.uuid4())[:8],
        tool_name=name,
        success=False,
        output="",
        error=_ERROR,
        elapsed_ms=0.0,
        exit_code=78,
    )


async def get_disk_detail(path: str = "/", mode: Mode = "summary") -> ToolResult:
    """Return M0 disabled status; ``path`` and ``mode`` are compatibility inputs."""
    del path, mode
    return _disabled("get_disk_detail")


async def get_process_detail(
    pid: Optional[int] = None,
    name: Optional[str] = None,
    mode: Mode = "summary",
) -> ToolResult:
    """Return M0 disabled status for process perception."""
    del pid, name, mode
    return _disabled("get_process_detail")


async def get_logs(
    level: str = "err",
    n: int = 50,
    keyword: Optional[str] = None,
    since: str = "10 minutes ago",
    unit: Optional[str] = None,
    mode: Mode = "summary",
) -> ToolResult:
    """Return M0 disabled status for journal perception."""
    del level, n, keyword, since, unit, mode
    return _disabled("get_logs")


async def get_network_detail(
    interface: Optional[str] = None,
    mode: Mode = "summary",
) -> ToolResult:
    """Return M0 disabled status for network perception."""
    del interface, mode
    return _disabled("get_network_detail")


async def get_system_snapshot(mode: Mode = "summary") -> ToolResult:
    """Return M0 disabled status; this is not the perception RawSnapshot API."""
    del mode
    return _disabled("get_system_snapshot")
