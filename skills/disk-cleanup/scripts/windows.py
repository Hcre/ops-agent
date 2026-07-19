"""
skills/disk-cleanup/scripts/windows.py — Windows 上的 disk-cleanup 可执行动作

用 PowerShell cmdlet 实现 Linux 版本的等价能力：
  - Get-PSDrive / Get-Volume
  - Get-ChildItem -Recurse
  - Get-ChildItem -Filter *.log | Where LastWriteTime

注册的 action：
  - disk_usage          (read, LOW)
  - find_large_logs     (read, LOW)
  - find_old_logs       (read, LOW)
  - cleanup_old_logs    (write, HIGH)
"""
from __future__ import annotations

import asyncio
import shlex
from pathlib import Path

from tools.skill_runner import ActionResult, SkillAction, register_action


async def _run_ps(script: str, timeout: float = 15.0) -> tuple[bool, str]:
    """运行 PowerShell 脚本（utf-8 输出）。"""
    # 用 -NoProfile -NonInteractive 加速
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


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

_DISK_USAGE_PS = r"""
Get-PSDrive -PSProvider FileSystem |
Where-Object { $_.Used -gt 0 } |
Select-Object Name,
    @{N='UsedGB';E={[math]::Round($_.Used/1GB,2)}},
    @{N='FreeGB';E={[math]::Round($_.Free/1GB,2)}},
    @{N='TotalGB';E={[math]::Round(($_.Used+$_.Free)/1GB,2)}},
    @{N='UsedPct';E={if(($_.Used+$_.Free)-gt 0){[math]::Round($_.Used/($_.Used+$_.Free)*100,1)} else {0}}} |
Format-Table -AutoSize | Out-String
"""


async def disk_usage(path: str = "C:\\", mode: str = "summary") -> ActionResult:
    """查询磁盘使用率。"""
    ok, out = await _run_ps(_DISK_USAGE_PS)
    if not ok:
        return ActionResult(success=False, output=out, error="Get-PSDrive 失败")
    return ActionResult(
        success=True,
        output=out or "（无可用卷）",
        data={"path": path, "mode": mode, "platform": "windows"},
    )


_FIND_LARGE_LOGS_PS_TEMPLATE = """
$ErrorActionPreference = 'SilentlyContinue'
$dir = '{dir}'
if (-not (Test-Path $dir)) {{ '（路径不存在: {dir}）'; exit 0 }}
Get-ChildItem -Path $dir -Recurse -File -ErrorAction SilentlyContinue |
Where-Object {{ $_.Name -like '*.log*' -and $_.Length -gt 10MB }} |
Sort-Object Length -Descending |
Select-Object -First {top} FullName,
    @{{N='SizeMB';E={{[math]::Round($_.Length/1MB,2)}}}},
    LastWriteTime |
Format-Table -AutoSize | Out-String
"""


async def find_large_logs(log_dir: str = r"C:\var\log", top: int = 10) -> ActionResult:
    """查找大日志文件。"""
    if top < 1 or top > 100:
        return ActionResult(success=False, error="top 必须在 1..100")
    # 转义单引号（PowerShell 字符串字面量）
    safe_dir = log_dir.replace("'", "''")
    script = _FIND_LARGE_LOGS_PS_TEMPLATE.format(dir=safe_dir, top=top)
    ok, out = await _run_ps(script, timeout=20.0)
    if not ok:
        return ActionResult(success=False, output=out, error="find_large_logs 失败")
    return ActionResult(
        success=True,
        output=out or "（无大于 10MB 的日志文件）",
        data={"log_dir": log_dir, "count": 0 if "无" in out else len(out.splitlines())},
    )


_FIND_OLD_LOGS_PS_TEMPLATE = """
$ErrorActionPreference = 'SilentlyContinue'
$dir = '{dir}'
if (-not (Test-Path $dir)) {{ '（路径不存在: {dir}）'; exit 0 }}
$cutoff = (Get-Date).AddDays(-{days})
Get-ChildItem -Path $dir -Recurse -File -ErrorAction SilentlyContinue |
Where-Object {{ $_.Extension -in '.gz','.log','.old' -and $_.LastWriteTime -lt $cutoff }} |
Sort-Object LastWriteTime |
Select-Object -First {top} FullName,
    @{{N='AgeDays';E={{[math]::Round((New-TimeSpan -Start $_.LastWriteTime -End (Get-Date)).TotalDays,1)}}}},
    LastWriteTime |
Format-Table -AutoSize | Out-String
"""


async def find_old_logs(log_dir: str = r"C:\var\log", days: int = 7,
                        top: int = 20) -> ActionResult:
    """查找 N 天前的旧日志。"""
    if days < 1 or days > 365:
        return ActionResult(success=False, error="days 必须在 1..365")
    safe_dir = log_dir.replace("'", "''")
    script = _FIND_OLD_LOGS_PS_TEMPLATE.format(dir=safe_dir, days=days, top=top)
    ok, out = await _run_ps(script, timeout=20.0)
    if not ok:
        return ActionResult(success=False, output=out, error="find_old_logs 失败")
    return ActionResult(
        success=True,
        output=out or f"（无 {days}+ 天前的日志文件）",
        data={"log_dir": log_dir, "days": days, "platform": "windows"},
    )


async def cleanup_old_logs(log_dir: str = r"C:\var\log", days: int = 7,
                           dry_run: bool = True) -> ActionResult:
    """清理旧日志（write 操作；dry_run 默认 True）。"""
    # 用 find_old_logs 的等价查询
    safe_dir = log_dir.replace("'", "''")
    cutoff = ""
    # 这里复用 find_old_logs 的 script 拿候选列表
    res = await find_old_logs(log_dir=log_dir, days=days, top=100)
    if not res.success:
        return res
    files: list[str] = []
    # 解析 Find-Old-Logs 输出中 FullName 列
    for line in res.output.splitlines():
        line = line.strip()
        if line and not line.startswith(("FullName", "---", "（")):
            # 第一个空白分隔前的路径
            parts = line.split(None, 1)
            if parts and ("\\" in parts[0] or "/" in parts[0]):
                files.append(parts[0])

    if dry_run:
        return ActionResult(
            success=True,
            output="\n".join(files) or "（无可清理文件）",
            data={
                "log_dir": log_dir, "days": days, "dry_run": True,
                "candidates": files, "platform": "windows",
            },
        )
    # 非 dry-run：建议走 exec_bash
    return ActionResult(
        success=True,
        output=(
            "【写操作建议】请通过 exec_bash 删除以下文件以走 PermissionManager：\n"
            + "\n".join(files)
        ),
        data={"log_dir": log_dir, "days": days, "dry_run": False,
              "candidates": files, "recommend_exec_bash": True,
              "platform": "windows"},
    )


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------

def register(reg_fn) -> None:
    reg_fn(SkillAction(
        skill="disk-cleanup",
        name="disk_usage",
        full_name="disk-cleanup.disk_usage",
        risk="LOW",
        platforms=("windows",),
        action_type="read",
        handler=disk_usage,
        description="查询卷使用率（PowerShell Get-PSDrive）。",
    ))
    reg_fn(SkillAction(
        skill="disk-cleanup",
        name="find_large_logs",
        full_name="disk-cleanup.find_large_logs",
        risk="LOW",
        platforms=("windows",),
        action_type="read",
        handler=find_large_logs,
        description="查找大日志文件（Get-ChildItem -Recurse）。",
    ))
    reg_fn(SkillAction(
        skill="disk-cleanup",
        name="find_old_logs",
        full_name="disk-cleanup.find_old_logs",
        risk="LOW",
        platforms=("windows",),
        action_type="read",
        handler=find_old_logs,
        description="查找 N 天前的旧日志。",
    ))
    reg_fn(SkillAction(
        skill="disk-cleanup",
        name="cleanup_old_logs",
        full_name="disk-cleanup.cleanup_old_logs",
        risk="HIGH",
        platforms=("windows",),
        action_type="write",
        handler=cleanup_old_logs,
        description="清理 N+ 天前的旧日志（write 操作）。",
    ))