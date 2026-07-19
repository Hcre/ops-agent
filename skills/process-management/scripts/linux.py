"""
skills/process-management/scripts/linux.py — Linux/Kylin 上的 process-management 可执行动作

注册的 action：
  - top_cpu           (read, LOW)
  - top_memory        (read, LOW)
  - zombie_processes  (read, LOW)
  - failed_services   (read, LOW)
  - kill_process      (write, HIGH) — 必须经 exec_bash
"""
from __future__ import annotations

import asyncio
import shlex

from tools.skill_runner import ActionResult, SkillAction, register_action


async def _run(cmd: str, timeout: float = 10.0) -> tuple[bool, str]:
    try:
        proc = await asyncio.create_subprocess_shell(
            cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            code = proc.returncode or 0
        except asyncio.TimeoutError:
            proc.kill()
            return False, "command timeout"
        out = stdout.decode("utf-8", errors="replace").strip()
        err = stderr.decode("utf-8", errors="replace").strip()
        if code == 0:
            return True, out
        return False, err or out or f"exit={code}"
    except Exception as e:
        return False, str(e)


async def top_cpu(n: int = 10) -> ActionResult:
    """CPU 占用 Top N。"""
    if n < 1 or n > 100:
        return ActionResult(success=False, error="n 必须在 1..100")
    cmd = (
        f"ps aux --sort=-%cpu --no-headers | head -n {n}"
        f" | awk '{{printf \"%-10s %5s %5s  %s\\n\", $1, $2, $3, $11}}'"
    )
    ok, out = await _run(cmd, timeout=10.0)
    if not ok:
        return ActionResult(success=False, output=out, error="ps aux 失败")
    return ActionResult(
        success=True,
        output=out or "（无进程）",
        data={"sort": "cpu", "n": n},
    )


async def top_memory(n: int = 10) -> ActionResult:
    """内存占用 Top N。"""
    if n < 1 or n > 100:
        return ActionResult(success=False, error="n 必须在 1..100")
    cmd = (
        f"ps aux --sort=-%mem --no-headers | head -n {n}"
        f" | awk '{{printf \"%-10s %5s %5s  %s\\n\", $1, $2, $4, $11}}'"
    )
    ok, out = await _run(cmd, timeout=10.0)
    if not ok:
        return ActionResult(success=False, output=out, error="ps aux 失败")
    return ActionResult(
        success=True,
        output=out or "（无进程）",
        data={"sort": "memory", "n": n},
    )


async def zombie_processes() -> ActionResult:
    """查找僵尸进程。"""
    cmd = "ps aux | awk '$8 ~ /^Z/ {printf \"%-10s %5s %s\\n\", $1, $2, $11}'"
    ok, out = await _run(cmd, timeout=10.0)
    if not ok:
        return ActionResult(success=False, output=out, error="ps 失败")
    return ActionResult(
        success=True,
        output=out or "（无僵尸进程）",
        data={"zombie_count": len(out.splitlines()) if out else 0},
    )


async def failed_services() -> ActionResult:
    """查询失败的 systemd 服务。"""
    cmd = "systemctl list-units --failed --no-pager --no-legend 2>/dev/null | head -n 50"
    ok, out = await _run(cmd, timeout=10.0)
    if not ok:
        return ActionResult(
            success=False, output=out,
            error="systemctl 不可用（非 systemd 系统）",
        )
    return ActionResult(
        success=True,
        output=out or "（无失败服务）",
        data={"failed_count": len(out.splitlines()) if out else 0},
    )


async def kill_process(pid: int, signal: int = 15) -> ActionResult:
    """终止进程（write 操作；dry_run 默认 True）。"""
    if pid < 1 or pid > 2_000_000:
        return ActionResult(success=False, error="pid 非法")
    if signal not in (15, 9):
        return ActionResult(success=False, error="signal 仅支持 15 (SIGTERM) 或 9 (SIGKILL)")
    return ActionResult(
        success=True,
        output=f"【写操作建议】请通过 exec_bash 执行: kill -{signal} {pid}",
        data={"pid": pid, "signal": signal, "recommend_exec_bash": True,
              "cmd": f"kill -{signal} {pid}"},
    )


def register(reg_fn) -> None:
    reg_fn(SkillAction(
        skill="process-management",
        name="top_cpu",
        full_name="process-management.top_cpu",
        risk="LOW",
        platforms=("linux",),
        action_type="read",
        handler=top_cpu,
        description="CPU 占用 Top N（ps aux --sort=-%cpu）。",
    ))
    reg_fn(SkillAction(
        skill="process-management",
        name="top_memory",
        full_name="process-management.top_memory",
        risk="LOW",
        platforms=("linux",),
        action_type="read",
        handler=top_memory,
        description="内存占用 Top N（ps aux --sort=-%mem）。",
    ))
    reg_fn(SkillAction(
        skill="process-management",
        name="zombie_processes",
        full_name="process-management.zombie_processes",
        risk="LOW",
        platforms=("linux",),
        action_type="read",
        handler=zombie_processes,
        description="查找僵尸进程（ps aux + Z 状态）。",
    ))
    reg_fn(SkillAction(
        skill="process-management",
        name="failed_services",
        full_name="process-management.failed_services",
        risk="LOW",
        platforms=("linux",),
        action_type="read",
        handler=failed_services,
        description="查询失败的 systemd 服务（systemctl list-units --failed）。",
    ))
    reg_fn(SkillAction(
        skill="process-management",
        name="kill_process",
        full_name="process-management.kill_process",
        risk="HIGH",
        platforms=("linux",),
        action_type="write",
        handler=kill_process,
        description="终止进程（write 操作；建议走 exec_bash）。",
    ))