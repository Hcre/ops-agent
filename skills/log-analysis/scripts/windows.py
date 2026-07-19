"""
skills/log-analysis/scripts/windows.py — Windows 上的 log-analysis 可执行动作

用 PowerShell + Get-WinEvent 实现 Linux journalctl 的等价能力。

注册的 action：
  - system_errors    (read, LOW)
  - search_logs      (read, LOW)
  - recent_logs      (read, LOW)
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


_LEVEL_TO_WIN = {
    "err": "2,3",        # Error, Critical
    "error": "2,3",
    "warning": "4",      # Warning
    "warn": "4",
    "info": "0,1,4",     # Information
    "debug": "0,1,2,3,4,5",
    "crit": "1,2,3",
    "critical": "1",
}

_LEVEL_TO_DISPLAY = {
    "err": "Error", "error": "Error",
    "warning": "Warning", "warn": "Warning",
    "info": "Information",
    "debug": "Verbose",
    "crit": "Critical", "critical": "Critical",
}

_SYSTEM_ERRORS_PS_TEMPLATE = """
$ErrorActionPreference = 'SilentlyContinue'
$levels = @({levels})
$xpath = 'System[(' + (($levels | ForEach-Object { "Level=$_" }) -join ' or ') + ')]'
Get-WinEvent -LogName System -MaxEvents {n} -FilterXPath $xpath -ErrorAction SilentlyContinue |
Select-Object -First {n} TimeCreated, LevelDisplayName, ProviderName, Id, Message |
Format-Table -AutoSize -Wrap | Out-String
"""


async def system_errors(level: str = "err", n: int = 50,
                        since: str = "1 hour ago",
                        unit: str | None = None) -> ActionResult:
    """查询 Windows 系统日志中的错误/警告。"""
    if n < 1 or n > 1000:
        return ActionResult(success=False, error="n 必须在 1..1000")
    levels_str = _LEVEL_TO_WIN.get((level or "err").lower(), "2,3")
    log_name = unit if unit else "System"
    script = f"""
$ErrorActionPreference = 'SilentlyContinue'
$levels = @({levels_str})
$xpath = 'System[(' + (($levels | ForEach-Object {{ "Level=$_" }}) -join ' or ') + ')]'
Get-WinEvent -LogName {log_name} -MaxEvents {n} -FilterXPath $xpath -ErrorAction SilentlyContinue |
Select-Object -First {n} TimeCreated, LevelDisplayName, ProviderName, Id, @{{N='Msg';E={{$_.Message.Substring(0,[Math]::Min(200,$_.Message.Length))}}}} |
Format-Table -AutoSize -Wrap | Out-String
"""
    ok, out = await _run_ps(script, timeout=20.0)
    if not ok:
        return ActionResult(success=False, output=out, error="Get-WinEvent 失败")
    return ActionResult(
        success=True,
        output=out or f"（{level} 级别无日志）",
        data={"level": level, "n": n, "log": log_name, "platform": "windows"},
    )


_SEARCH_LOGS_PS_TEMPLATE = """
$ErrorActionPreference = 'SilentlyContinue'
$path = '{path}'
if (-not (Test-Path $path)) {{ '（文件不存在: {path}）'; exit 0 }}
Select-String -Path $path -Pattern '{kw}' -CaseSensitive:$false |
Select-Object -Last {n} LineNumber, Path, Line |
Format-Table -AutoSize -Wrap | Out-String
"""


async def search_logs(keyword: str, file: str = r"C:\Windows\System32\winevt\Logs\System.evtx",
                      n: int = 50) -> ActionResult:
    """在指定文件中按关键字搜索。"""
    if not keyword or len(keyword) > 256:
        return ActionResult(success=False, error="keyword 必填且 ≤256 字符")
    if n < 1 or n > 1000:
        return ActionResult(success=False, error="n 必须在 1..1000")
    safe_kw = keyword.replace("'", "''")
    safe_path = file.replace("'", "''")
    script = _SEARCH_LOGS_PS_TEMPLATE.format(path=safe_path, kw=safe_kw, n=n)
    ok, out = await _run_ps(script, timeout=20.0)
    if not ok:
        return ActionResult(success=False, output=out, error="Select-String 失败")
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
    log_name = unit if unit else "System"
    script = f"""
$ErrorActionPreference = 'SilentlyContinue'
Get-WinEvent -LogName {log_name} -MaxEvents {n} -ErrorAction SilentlyContinue |
Select-Object -First {n} TimeCreated, LevelDisplayName, ProviderName, Id,
    @{{N='Msg';E={{$_.Message.Substring(0,[Math]::Min(150,$_.Message.Length))}}}} |
Format-Table -AutoSize -Wrap | Out-String
"""
    ok, out = await _run_ps(script, timeout=20.0)
    if not ok:
        return ActionResult(success=False, output=out, error="Get-WinEvent 失败")
    return ActionResult(
        success=True,
        output=out or "（无日志）",
        data={"unit": unit, "n": n, "log": log_name, "platform": "windows"},
    )


def register(reg_fn) -> None:
    reg_fn(SkillAction(
        skill="log-analysis",
        name="system_errors",
        full_name="log-analysis.system_errors",
        risk="LOW",
        platforms=("windows",),
        action_type="read",
        handler=system_errors,
        description="查询 Windows 系统错误日志（Get-WinEvent System log）。",
    ))
    reg_fn(SkillAction(
        skill="log-analysis",
        name="search_logs",
        full_name="log-analysis.search_logs",
        risk="LOW",
        platforms=("windows",),
        action_type="read",
        handler=search_logs,
        description="在指定文本文件中按关键字搜索（Select-String）。",
    ))
    reg_fn(SkillAction(
        skill="log-analysis",
        name="recent_logs",
        full_name="log-analysis.recent_logs",
        risk="LOW",
        platforms=("windows",),
        action_type="read",
        handler=recent_logs,
        description="最近 N 条日志（Get-WinEvent -MaxEvents）。",
    ))