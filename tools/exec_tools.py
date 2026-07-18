"""M0 fail-closed compatibility entry for command execution."""

import uuid
from core.agent_loop import ToolResult

EXECUTION_DISABLED = "EXECUTION_DISABLED_UNTIL_SANDBOX"


async def exec_bash(
    cmd: str, timeout: float | None = None, cmd_type: str = "read"
) -> ToolResult:
    """Reject host execution until the read-only SandboxGateway exists."""
    del cmd, timeout, cmd_type
    return ToolResult(
        tool_call_id=str(uuid.uuid4())[:8],
        tool_name="exec_bash",
        success=False,
        output="",
        error=EXECUTION_DISABLED,
        exit_code=78,
    )
