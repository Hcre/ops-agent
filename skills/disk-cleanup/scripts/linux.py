"""
skills/disk-cleanup/scripts/linux.py — Linux/Kylin 上的 disk-cleanup 可执行动作

注册的 action：
  - disk_usage          (read, LOW)
  - find_large_logs     (read, LOW)
  - find_old_logs       (read, LOW)
  - cleanup_old_logs    (write, HIGH)  # 必须经 exec_bash + PermissionManager
"""
from __future__ import annotations

import asyncio
import shlex
from pathlib import Path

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


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

async def disk_usage(path: str = "/", mode: str = "summary") -> ActionResult:
    """查看挂载点使用率。"""
    safe_path = shlex.quote(path)
    if mode == "summary":
        ok, out = await _run(f"df -h {safe_path} 2>&1 | head -20")
    else:
        ok, out = await _run(
            f"df -h {safe_path} && echo '---' && df -i {safe_path} 2>&1 | head -20"
        )
    if not ok:
        return ActionResult(success=False, output=out, error="df 失败")
    return ActionResult(success=True, output=out, data={"path": path, "mode": mode})


async def find_large_logs(log_dir: str = "/var/log", top: int = 10) -> ActionResult:
    """查找大日志文件。"""
    if top < 1 or top > 100:
        return ActionResult(success=False, error="top 必须在 1..100")
    safe_dir = shlex.quote(log_dir)
    cmd = (
        f"find {safe_dir} -type f -name '*.log*' -size +10M 2>/dev/null"
        f" | xargs -r ls -lhS 2>/dev/null | head -n {top}"
    )
    ok, out = await _run(cmd, timeout=15.0)
    if not ok:
        return ActionResult(success=False, output=out, error="find_large_logs 失败")
    return ActionResult(
        success=True,
        output=out or "（无大于 10MB 的日志文件）",
        data={"log_dir": log_dir, "count": len(out.splitlines()) if out else 0},
    )


async def find_old_logs(log_dir: str = "/var/log", days: int = 7,
                        top: int = 20) -> ActionResult:
    """查找 N 天前的日志。"""
    if days < 1 or days > 365:
        return ActionResult(success=False, error="days 必须在 1..365")
    safe_dir = shlex.quote(log_dir)
    cmd = (
        f"find {safe_dir} -type f -name '*.gz' -mtime +{days} 2>/dev/null"
        f" | head -n {top}"
    )
    ok, out = await _run(cmd, timeout=15.0)
    if not ok:
        return ActionResult(success=False, output=out, error="find_old_logs 失败")
    return ActionResult(
        success=True,
        output=out or f"（无 {days}+ 天前的 .gz 压缩日志）",
        data={"log_dir": log_dir, "days": days},
    )


async def cleanup_old_logs(log_dir: str = "/var/log", days: int = 7,
                           dry_run: bool = True) -> ActionResult:
    """清理 N+ 天前的旧日志。

    write 操作：handler 仅做 dry-run 列表；真实删除由调用方通过 exec_bash 完成。
    这是为了确保 PermissionManager 强制走审计 + 二次确认。
    """
    safe_dir = shlex.quote(log_dir)
    cmd = f"find {safe_dir} -type f -name '*.gz' -mtime +{days} 2>/dev/null | head -n 100"
    ok, out = await _run(cmd, timeout=15.0)
    if not ok:
        return ActionResult(success=False, output=out, error="scan 失败")
    files = [f for f in out.splitlines() if f.strip()]
    if dry_run:
        return ActionResult(
            success=True,
            output="\n".join(files) or "（无可清理文件）",
            data={
                "log_dir": log_dir, "days": days, "dry_run": True,
                "candidates": files,
            },
        )
    # 非 dry-run：不直接执行删除；返回建议调用方走 exec_bash
    return ActionResult(
        success=True,
        output=(
            "【写操作建议】请通过 exec_bash 删除以下文件以走 PermissionManager：\n"
            + "\n".join(files)
        ),
        data={"log_dir": log_dir, "days": days, "dry_run": False,
              "candidates": files, "recommend_exec_bash": True},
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
        platforms=("linux",),
        action_type="read",
        handler=disk_usage,
        description="查询磁盘使用率（df -h）。",
    ))
    reg_fn(SkillAction(
        skill="disk-cleanup",
        name="find_large_logs",
        full_name="disk-cleanup.find_large_logs",
        risk="LOW",
        platforms=("linux",),
        action_type="read",
        handler=find_large_logs,
        description="查找大日志文件（默认 >10MB）。",
    ))
    reg_fn(SkillAction(
        skill="disk-cleanup",
        name="find_old_logs",
        full_name="disk-cleanup.find_old_logs",
        risk="LOW",
        platforms=("linux",),
        action_type="read",
        handler=find_old_logs,
        description="查找 N 天前的旧日志（默认 .gz + 7 天）。",
    ))
    reg_fn(SkillAction(
        skill="disk-cleanup",
        name="cleanup_old_logs",
        full_name="disk-cleanup.cleanup_old_logs",
        risk="HIGH",
        platforms=("linux",),
        action_type="write",
        handler=cleanup_old_logs,
        description="清理 N+ 天前的旧日志（write 操作，走 PermissionManager）。",
    ))