"""
skills/process-management/scripts/windows.py — Windows 上的 process-management 可执行动作

注册的 action：
  - top_cpu           (read, LOW)
  - top_memory        (read, LOW)
  - zombie_processes  (read, LOW) — Windows 不适用，SKIP
  - failed_services   (read, LOW)
  - kill_process      (write, HIGH)
"""
from __future__ import annotations

import asyncio

from tools.skill_runner import ActionResult, SkillAction, register_action


async def _run_ps(script: str, timeout: float = 15.0) -> tuple[bool, str]:
    cmd = ["powershell.exe", "-NoProfile", "-NonInteractive",
           "-OutputFormat", "Text", "-Command", script]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            code = proc.returncode or 0
        except asyncio.TimeoutError:
            proc.kill()
            return False, "powershell timeout"
        out = stdout.decode("utf-8", errors="replace").strip()
        err = stderr.decode("utf-8", errors="replace").strip()
        if code == 0:
            return True, out
        return False, err or out or f"exit={code}"
    except FileNotFoundError:
        return False, "powershell.exe 不可用"
    except Exception as e:
        return False, str(e)


async def top_cpu(n: int = 10) -> ActionResult:
    """CPU 占用 Top N。"""
    if n < 1 or n > 100:
        return ActionResult(success=False, error="n 必须在 1..100")
    script = f"""
Get-Process | Sort-Object CPU -Descending | Select-Object -First {n} Name, Id, CPU,
    @{{N='WS_MB';E={{[math]::Round($_.WorkingSet/1MB,1)}}}} |
Format-Table -AutoSize | Out-String
"""
    ok, out = await _run_ps(script)
    if not ok:
        return ActionResult(success=False, output=out, error="Get-Process 失败")
    return ActionResult(
        success=True,
        output=out or "（无进程）",
        data={"sort": "cpu", "n": n, "platform": "windows"},
    )


async def top_memory(n: int = 10) -> ActionResult:
    """内存占用 Top N。"""
    if n < 1 or n > 100:
        return ActionResult(success=False, error="n 必须在 1..100")
    script = f"""
Get-Process | Sort-Object WorkingSet -Descending | Select-Object -First {n} Name, Id,
    @{{N='WS_MB';E={{[math]::Round($_.WorkingSet/1MB,1)}}}},
    @{{N='CPU_s';E={{[math]::Round($_.CPU,1)}}}} |
Format-Table -AutoSize | Out-String
"""
    ok, out = await _run_ps(script)
    if not ok:
        return ActionResult(success=False, output=out, error="Get-Process 失败")
    return ActionResult(
        success=True,
        output=out or "（无进程）",
        data={"sort": "memory", "n": n, "platform": "windows"},
    )


async def zombie_processes() -> ActionResult:
    """Windows 无僵尸进程概念；返回 SKIP 提示。"""
    return ActionResult(
        success=False,
        output="",
        error="Windows 不适用（无 zombie 状态等价；可用 Get-Process 检查 Suspended/Stopped）",
        data={"platform": "windows", "skip": True},
    )


async def failed_services() -> ActionResult:
    """查询非 Running 的服务。"""
    script = """
Get-Service | Where-Object { $_.Status -ne 'Running' } |
Select-Object Name, DisplayName, Status | Format-Table -AutoSize | Out-String
"""
    ok, out = await _run_ps(script, timeout=20.0)
    if not ok:
        return ActionResult(success=False, output=out, error="Get-Service 失败")
    return ActionResult(
        success=True,
        output=out or "（所有服务 Running）",
        data={"platform": "windows"},
    )


async def kill_process(pid: int, signal: int = 15) -> ActionResult:
    """终止进程（write 操作；不直接执行）。"""
    if pid < 1 or pid > 2_000_000:
        return ActionResult(success=False, error="pid 非法")
    if signal not in (15, 9):
        return ActionResult(success=False, error="signal 仅支持 15 (SIGTERM) 或 9 (SIGKILL)")
    # Windows 用 Stop-Process；-Force 相当于 SIGKILL
    force_flag = "-Force" if signal == 9 else ""
    return ActionResult(
        success=True,
        output=f"【写操作建议】请通过 exec_bash 执行: Stop-Process -Id {pid} {force_flag}".strip(),
        data={"pid": pid, "signal": signal, "platform": "windows",
              "recommend_exec_bash": True,
              "cmd": f"powershell -Command \"Stop-Process -Id {pid} {force_flag}\"".strip()},
    )


def register(reg_fn) -> None:
    reg_fn(SkillAction(
        skill="process-management",
        name="top_cpu",
        full_name="process-management.top_cpu",
        risk="LOW",
        platforms=("windows",),
        action_type="read",
        handler=top_cpu,
        description="CPU 占用 Top N（Get-Process sort CPU）。",
    ))
    reg_fn(SkillAction(
        skill="process-management",
        name="top_memory",
        full_name="process-management.top_memory",
        risk="LOW",
        platforms=("windows",),
        action_type="read",
        handler=top_memory,
        description="内存占用 Top N（Get-Process sort WorkingSet）。",
    ))
    reg_fn(SkillAction(
        skill="process-management",
        name="zombie_processes",
        full_name="process-management.zombie_processes",
        risk="LOW",
        platforms=("windows",),
        action_type="read",
        handler=zombie_processes,
        description="Windows 不适用；返回 SKIP 提示。",
    ))
    reg_fn(SkillAction(
        skill="process-management",
        name="failed_services",
        full_name="process-management.failed_services",
        risk="LOW",
        platforms=("windows",),
        action_type="read",
        handler=failed_services,
        description="查询非 Running 服务（Get-Service）。",
    ))
    reg_fn(SkillAction(
        skill="process-management",
        name="kill_process",
        full_name="process-management.kill_process",
        risk="HIGH",
        platforms=("windows",),
        action_type="write",
        handler=kill_process,
        description="终止进程（write 操作；建议走 exec_bash Stop-Process）。",
    ))