"""
scenarios/scenario_c_planned.py — 场景 C：计划性清理（Planned Cleanup）

PRD §2.2 场景 C：
  触发：用户指令："清理 3 个月前的日志"
  流程：快照 → 执行 → 审计
  安全：执行前自动快照，24 小时内可回滚

实现：
  1. 扫描路径下 N 天前的文件
  2. **强制快照**：create_snapshot 失败则 status=BLOCKED，不执行任何删除
  3. 列候选清单，等待 confirm 回调
  4. confirm=True → 标记 executed（实际删除通过 exec_bash 走 PermissionManager）
  5. confirm=False → status=NEEDS_REVIEW
  6. confirm_callback 默认 lambda v: False（CLI 安全默认）

CLI：
  python -m scenarios.scenario_c_planned --path tests/.scenario-runs/<uuid>/fake-logs \\
       --older-than-days 90 --output tests/.scenario-runs/<uuid> \\
       --yes   # 自动 confirm（用于端到端跑）
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Awaitable, Callable

from ._common import (
    CandidateAction,
    ScenarioReport,
    ScenarioStatus,
    utc_now_iso,
    write_report,
)
from .snapshot_stub import (
    SnapshotRecord,
    create_snapshot,
    list_snapshots,
    restore_snapshot,
    cleanup_expired,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 文件扫描
# ---------------------------------------------------------------------------

DEFAULT_LOG_EXTS = {".log", ".gz", ".old", ".1", ".2", ".3"}


def _scan_old_files(path: Path, older_than_days: int,
                    exts: set[str] = DEFAULT_LOG_EXTS) -> list[Path]:
    """扫描 path 下 N 天前的日志文件。"""
    if not path.exists():
        return []
    cutoff = datetime.now(timezone.utc) - timedelta(days=older_than_days)
    out: list[Path] = []
    if path.is_file():
        candidates = [path]
    else:
        candidates = [p for p in path.rglob("*") if p.is_file()]
    for p in candidates:
        if exts and p.suffix.lower() not in exts:
            continue
        try:
            mtime = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
        except OSError:
            continue
        if mtime < cutoff:
            out.append(p)
    return sorted(out)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

ConfirmCallback = Callable[[list[Path]], Awaitable[bool]]


async def _default_confirm(paths: list[Path]) -> bool:
    """默认 confirm：CLI 询问；非交互环境返回 False（安全默认）。"""
    return False


async def run(
    path: Path,
    older_than_days: int = 30,
    output_dir: Path | None = None,
    *,
    confirm: ConfirmCallback | None = None,
    dry_run: bool = True,
) -> ScenarioReport:
    """执行场景 C 主流程。

    Args:
        path: 要清理的目录或文件路径（必须存在）
        older_than_days: N 天前的文件
        output_dir: 报告输出目录
        confirm: 异步确认回调；默认 False（不执行）
        dry_run: True 只列候选不真删；False 才走 exec_bash

    行为：
        1. 扫描文件 → 0 个候选 → status=OK
        2. 候选非空 → 必须先成功创建快照；失败 status=BLOCKED
        3. confirm=False → status=NEEDS_REVIEW
        4. confirm=True → 标记 executed
    """
    started = utc_now_iso()
    findings: list[str] = []
    findings.append(f"扫描 {path} 下 {older_than_days}+ 天前的日志文件")
    candidates_paths = _scan_old_files(Path(path), older_than_days)
    findings.append(f"找到 {len(candidates_paths)} 个候选文件")

    if not candidates_paths:
        report = ScenarioReport(
            scenario="C_planned",
            started_at=started,
            finished_at=utc_now_iso(),
            status=ScenarioStatus.OK.value,
            findings=findings,
        )
        if output_dir is not None:
            write_report(report, Path(output_dir))
        return report

    # Phase 2: 强制快照
    snapshot: SnapshotRecord | None = None
    snapshot_error = ""
    try:
        snapshot = create_snapshot(
            candidates_paths,
            retention_hours=24,
            metadata={
                "scenario": "C_planned",
                "path": str(path),
                "older_than_days": older_than_days,
            },
        )
        findings.append(f"快照成功：{snapshot.snapshot_id} ({snapshot.file_count} files, "
                        f"{snapshot.total_bytes} bytes)")
    except Exception as e:
        snapshot_error = f"{type(e).__name__}: {e}"
        findings.append(f"快照失败：{snapshot_error}")

    if snapshot is None:
        # 快照失败 → BLOCKED，不执行任何写
        report = ScenarioReport(
            scenario="C_planned",
            started_at=started,
            finished_at=utc_now_iso(),
            status=ScenarioStatus.BLOCKED.value,
            findings=findings,
            candidates=[
                CandidateAction(
                    action_id=f"delete:{p}",
                    description=f"删除 {older_than_days}+ 天前的日志",
                    risk="HIGH",
                    target=str(p),
                    recommend_cmd=_build_delete_cmd(p),
                )
                for p in candidates_paths[:20]
            ],
            error=f"snapshot 创建失败：{snapshot_error}",
        )
        if output_dir is not None:
            write_report(report, Path(output_dir))
        return report

    # Phase 3: 候选清单
    candidates = [
        CandidateAction(
            action_id=f"delete:{p.name}:{i}",
            description=f"删除 {older_than_days}+ 天前的日志",
            risk="HIGH",
            target=str(p),
            recommend_cmd=_build_delete_cmd(p),
        )
        for i, p in enumerate(candidates_paths[:20])
    ]

    # Phase 4: confirm
    cb = confirm or _default_confirm
    confirmed = await cb(candidates_paths)
    if not confirmed:
        findings.append("用户未确认；状态 needs_review")
        report = ScenarioReport(
            scenario="C_planned",
            started_at=started,
            finished_at=utc_now_iso(),
            status=ScenarioStatus.NEEDS_REVIEW.value,
            findings=findings,
            candidates=candidates,
            extra={
                "snapshot_id": snapshot.snapshot_id,
                "snapshot_backup_root": snapshot.backup_root,
                "snapshot_expires_at": snapshot.expires_at,
                "candidates_count": len(candidates_paths),
                "older_than_days": older_than_days,
                "dry_run": dry_run,
            },
        )
        if output_dir is not None:
            write_report(report, Path(output_dir))
        return report

    # Phase 5: 标记 executed（实际删除通过 exec_bash 走 PermissionManager）
    findings.append(f"用户已确认；候选 {len(candidates)} 个；执行由 exec_bash 完成")
    report = ScenarioReport(
        scenario="C_planned",
        started_at=started,
        finished_at=utc_now_iso(),
        status=ScenarioStatus.EXECUTED.value,
        findings=findings,
        candidates=candidates,
        extra={
            "snapshot_id": snapshot.snapshot_id,
            "snapshot_backup_root": snapshot.backup_root,
            "snapshot_expires_at": snapshot.expires_at,
            "candidates_count": len(candidates_paths),
            "older_than_days": older_than_days,
            "executed_via": "exec_bash (recommended)",
        },
    )
    if output_dir is not None:
        write_report(report, Path(output_dir))
    return report


def _build_delete_cmd(p: Path) -> str:
    """构造推荐删除命令。

    平台感知：当前运行平台决定命令格式；
    不依赖路径样式（因为 Path 在 Windows 上会把 /var/log 标准化成 \\var\\log）。
    """
    import platform as _platform
    s = str(p)
    if "windows" in _platform.system().lower():
        return f"powershell -Command \"Remove-Item -LiteralPath '{s}' -Force\""
    return f"rm -f '{s}'"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="scenario_c_planned",
        description="场景 C：计划性清理（Planned Cleanup）— 快照 + 候选 + 确认",
    )
    p.add_argument("--path", type=Path, required=True,
                   help="要清理的目录或文件路径")
    p.add_argument("--older-than-days", type=int, default=30,
                   help="N 天前的文件（默认 30）")
    p.add_argument("--output", type=Path, default=None,
                   help="报告输出目录")
    p.add_argument("--yes", action="store_true",
                   help="自动 confirm（用于端到端验证；CLI 慎用）")
    p.add_argument("--no-dry-run", action="store_true",
                   help="标记为非 dry_run（实际删除仍走 exec_bash）")
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s | %(levelname)s | %(message)s")
    args = _build_parser().parse_args(argv)

    async def _yes_confirm(_paths: list[Path]) -> bool:
        return bool(args.yes)

    report = asyncio.run(run(
        path=args.path,
        older_than_days=args.older_than_days,
        output_dir=args.output,
        confirm=_yes_confirm,
        dry_run=not args.no_dry_run,
    ))
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    return 0 if report.status != ScenarioStatus.ERROR.value else 1


if __name__ == "__main__":
    sys.exit(main())