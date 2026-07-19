"""
scenarios/scenario_a_proactive.py — 场景 A：主动运维（Proactive Ops）

PRD §2.2 场景 A：
  触发：定时 Cron（每 30 分钟）
  任务：磁盘使用率巡检 → /var/log 超 85% 触发清理分析
  输出：清理建议 + 等待确认 / 自动执行（auto 模式）

本实现：
  1. 探测磁盘使用率（通过 run_skill_action 或直接 df/Get-PSDrive）
  2. 超过阈值 → 列候选（find_old_logs / find_large_logs）
  3. mode=auto 且候选非空 → 写报告 + 建议 exec_bash
  4. 模式 != auto → 报告 needs_review

CLI：
  python -m scenarios.scenario_a_proactive --threshold 80 --mode default \\
      --output tests/.scenario-runs/<uuid>
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ._common import (
    CandidateAction,
    ScenarioReport,
    ScenarioStatus,
    utc_now_iso,
    write_report,
)
from .snapshot_stub import create_snapshot, list_snapshots, cleanup_expired

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 磁盘使用率探测（不依赖 skill_runner，避免循环依赖；与 disk-cleanup 行为一致）
# ---------------------------------------------------------------------------

async def _detect_disk_pressure(threshold_pct: float) -> dict[str, Any]:
    """探测磁盘使用率。返回 {platform, volumes: [{name, used_pct, mount}], max_used_pct}。

    平台自动检测。
    """
    import platform as _platform
    import shutil as _shutil
    import subprocess as _subprocess

    plat = _platform.system().lower()
    out: dict[str, Any] = {"platform": plat, "volumes": [], "max_used_pct": 0.0}

    if "windows" in plat:
        # 用 ctypes 或 PowerShell；为简单起见用 Get-PSDrive
        try:
            ps = _subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "Get-PSDrive -PSProvider FileSystem | "
                 "Where-Object { $_.Used -gt 0 } | "
                 "Select-Object Name, "
                 "@{N='UsedPct';E={if(($_.Used+$_.Free)-gt 0){[math]::Round($_.Used/($_.Used+$_.Free)*100,1)}else{0}}} | "
                 "ConvertTo-Json -Compress"],
                capture_output=True, text=True, timeout=15,
            )
            if ps.returncode == 0 and ps.stdout.strip():
                data = json.loads(ps.stdout)
                if isinstance(data, dict):
                    data = [data]
                for v in data:
                    used = float(v.get("UsedPct", 0))
                    out["volumes"].append({
                        "name": v.get("Name", "?"),
                        "used_pct": used,
                        "mount": v.get("Name", "?"),
                    })
                    out["max_used_pct"] = max(out["max_used_pct"], used)
        except Exception as e:
            logger.warning("scenario_a_psdrive_failed | %s", e)
    else:
        # Linux/Kylin：用 df -P 解析
        try:
            df = _subprocess.run(
                ["df", "-P"], capture_output=True, text=True, timeout=10,
            )
            if df.returncode == 0:
                for line in df.stdout.splitlines()[1:]:
                    parts = line.split()
                    if len(parts) >= 6:
                        try:
                            used_pct = float(parts[4].rstrip("%"))
                        except ValueError:
                            continue
                        mount = parts[5]
                        out["volumes"].append({
                            "name": mount,
                            "used_pct": used_pct,
                            "mount": mount,
                        })
                        out["max_used_pct"] = max(out["max_used_pct"], used_pct)
        except Exception as e:
            logger.warning("scenario_a_df_failed | %s", e)

    return out


# ---------------------------------------------------------------------------
# 候选列表生成
# ---------------------------------------------------------------------------

def _build_candidates(volumes: list[dict], threshold: float) -> list[CandidateAction]:
    """根据 volumes 列表生成候选候选动作。"""
    out: list[CandidateAction] = []
    for v in volumes:
        if v["used_pct"] < threshold:
            continue
        # 候选：找出可清理的日志
        cmd = (
            f"find /var/log -type f -name '*.gz' -mtime +7 2>/dev/null | head -n 20"
            if not str(v["mount"]).startswith(("C", "D", "E"))
            else f"Get-ChildItem '{v['mount']}:\\\\var\\\\log' -Recurse -File -ErrorAction SilentlyContinue | "
                  f"Where-Object {{ $_.Extension -in '.gz','.log','.old' -and $_.LastWriteTime -lt (Get-Date).AddDays(-7) }} | "
                  f"Select-Object -First 20 FullName | Out-String"
        )
        out.append(CandidateAction(
            action_id=f"cleanup_logs:{v['mount']}",
            description=f"清理挂载点 {v['mount']} 下 7 天前的日志（使用率 {v['used_pct']}%）",
            risk="HIGH",
            target=f"{v['mount']}/var/log" if not str(v["mount"]).startswith(("C", "D", "E"))
                   else f"{v['mount']}:\\var\\log",
            recommend_cmd=cmd,
        ))
    return out


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

async def run(
    threshold_pct: float = 80.0,
    mode: str = "default",
    output_dir: Path | None = None,
    *,
    auto_execute: bool | None = None,
) -> ScenarioReport:
    """执行场景 A 主流程。

    Args:
        threshold_pct: 磁盘使用率阈值
        mode: 运行模式 default/plan/auto
        output_dir: 报告输出目录；None 表示只返回不写盘
        auto_execute: 显式指定是否执行写动作（覆盖 mode）
    """
    started = utc_now_iso()
    findings: list[str] = []

    # Phase 1: 感知
    findings.append(f"开始磁盘巡检（阈值={threshold_pct}%, mode={mode}）")
    disk = await _detect_disk_pressure(threshold_pct)
    findings.append(
        f"探测到 {len(disk['volumes'])} 个卷；最高使用率 {disk['max_used_pct']}%"
    )

    candidates = _build_candidates(disk["volumes"], threshold_pct)

    # Phase 2: 决策
    if disk["max_used_pct"] < threshold_pct:
        status = ScenarioStatus.OK.value
        findings.append(f"未达阈值（{disk['max_used_pct']}% < {threshold_pct}%）")
    elif candidates:
        # 高风险，必须确认（除非 auto + auto_execute）
        do_execute = auto_execute if auto_execute is not None else (mode == "auto")
        if do_execute:
            status = ScenarioStatus.EXECUTED.value
            findings.append(
                f"auto 模式：候选 {len(candidates)} 个；标记 executed（实际删除走 exec_bash）"
            )
        else:
            status = ScenarioStatus.NEEDS_REVIEW.value
            findings.append(f"发现 {len(candidates)} 个候选，等待用户确认")
    else:
        status = ScenarioStatus.OK.value
        findings.append("使用率超阈值但无可清理候选")

    report = ScenarioReport(
        scenario="A_proactive",
        started_at=started,
        finished_at=utc_now_iso(),
        status=status,
        findings=findings,
        candidates=candidates,
        extra={
            "threshold_pct": threshold_pct,
            "mode": mode,
            "max_used_pct": disk["max_used_pct"],
            "volumes": disk["volumes"],
            "platform": disk["platform"],
        },
    )

    if output_dir is not None:
        write_report(report, Path(output_dir))

    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="scenario_a_proactive",
        description="场景 A：主动运维（Proactive Ops）— 磁盘巡检 + 清理候选",
    )
    p.add_argument("--threshold", type=float, default=80.0,
                   help="磁盘使用率阈值（默认 80）")
    p.add_argument("--mode", choices=["default", "plan", "auto"], default="default",
                   help="运行模式（与 AgentConfig.mode 对齐）")
    p.add_argument("--output", type=Path, default=None,
                   help="报告输出目录；默认只返回对象")
    p.add_argument("--auto-execute", action="store_true",
                   help="强制走 executed（覆盖 mode）")
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s | %(levelname)s | %(message)s")
    args = _build_parser().parse_args(argv)
    report = asyncio.run(run(
        threshold_pct=args.threshold,
        mode=args.mode,
        output_dir=args.output,
        auto_execute=args.auto_execute or None,
    ))
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    return 0 if report.status != ScenarioStatus.ERROR.value else 1


if __name__ == "__main__":
    sys.exit(main())