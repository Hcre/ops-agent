"""
skills/log-analysis/scripts/linux.py — Linux/Kylin 上的 log-analysis 可执行动作

注册的 action：
  - system_errors    (read, LOW)
  - search_logs      (read, LOW)
  - recent_logs      (read, LOW)
"""
from __future__ import annotations

import asyncio
import shlex

from tools.skill_runner import ActionResult, SkillAction, register_action


async def _run(cmd: str, timeout: float = 15.0) -> tuple[bool, str]:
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


_LEVEL_MAP = {
    "err":     "err",
    "error":   "err",
    "warning": "warning",
    "warn":    "warning",
    "info":    "info",
    "debug":   "debug",
    "crit":    "crit",
    "critical":"crit",
}


async def system_errors(level: str = "err", n: int = 50,
                        since: str = "1 hour ago",
                        unit: str | None = None) -> ActionResult:
    """查询系统错误日志。"""
    pri = _LEVEL_MAP.get((level or "err").lower(), "err")
    if n < 1 or n > 1000:
        return ActionResult(success=False, error="n 必须在 1..1000")
    safe_since = shlex.quote(since)
    cmd = f"journalctl -p {pri} -n {n} --since {safe_since} --no-pager 2>&1 | head -n {n + 5}"
    if unit:
        safe_unit = shlex.quote(unit)
        cmd = f"journalctl -p {pri} -u {safe_unit} -n {n} --since {safe_since} --no-pager 2>&1 | head -n {n + 5}"
    ok, out = await _run(cmd, timeout=15.0)
    if not ok:
        return ActionResult(
            success=False, output=out,
            error="journalctl 失败（可能 systemd 不在容器中）",
        )
    return ActionResult(
        success=True,
        output=out or f"（{since} 内无 {level} 级别日志）",
        data={"level": level, "n": n, "since": since, "unit": unit},
    )


async def search_logs(keyword: str, file: str = "/var/log/syslog",
                      n: int = 50) -> ActionResult:
    """在日志文件中按关键字搜索。"""
    if not keyword or len(keyword) > 256:
        return ActionResult(success=False, error="keyword 必填且 ≤256 字符")
    if n < 1 or n > 1000:
        return ActionResult(success=False, error="n 必须在 1..1000")
    safe_kw = shlex.quote(keyword)
    safe_file = shlex.quote(file)
    cmd = (
        f"grep -i {safe_kw} {safe_file} 2>/dev/null | tail -n {n}"
    )
    ok, out = await _run(cmd, timeout=15.0)
    if not ok:
        return ActionResult(success=False, output=out, error="grep 失败")
    return ActionResult(
        success=True,
        output=out or f"（{file} 中未找到 {keyword}）",
        data={"keyword": keyword, "file": file, "n": n},
    )


async def recent_logs(unit: str | None = None, n: int = 50,
                      since: str = "10 minutes ago") -> ActionResult:
    """最近 N 条日志（按时间倒序）。"""
    if n < 1 or n > 1000:
        return ActionResult(success=False, error="n 必须在 1..1000")
    safe_since = shlex.quote(since)
    if unit:
        safe_unit = shlex.quote(unit)
        cmd = f"journalctl -u {safe_unit} -n {n} --since {safe_since} --no-pager 2>&1 | head -n {n + 5}"
    else:
        cmd = f"journalctl -n {n} --since {safe_since} --no-pager 2>&1 | head -n {n + 5}"
    ok, out = await _run(cmd, timeout=15.0)
    if not ok:
        return ActionResult(success=False, output=out, error="journalctl 失败")
    return ActionResult(
        success=True,
        output=out or f"（{since} 内无日志）",
        data={"unit": unit, "n": n, "since": since},
    )


def register(reg_fn) -> None:
    reg_fn(SkillAction(
        skill="log-analysis",
        name="system_errors",
        full_name="log-analysis.system_errors",
        risk="LOW",
        platforms=("linux",),
        action_type="read",
        handler=system_errors,
        description="查询系统错误日志（journalctl -p）。",
    ))
    reg_fn(SkillAction(
        skill="log-analysis",
        name="search_logs",
        full_name="log-analysis.search_logs",
        risk="LOW",
        platforms=("linux",),
        action_type="read",
        handler=search_logs,
        description="在指定日志文件中按关键字搜索。",
    ))
    reg_fn(SkillAction(
        skill="log-analysis",
        name="recent_logs",
        full_name="log-analysis.recent_logs",
        risk="LOW",
        platforms=("linux",),
        action_type="read",
        handler=recent_logs,
        description="最近 N 条日志（按时间倒序）。",
    ))