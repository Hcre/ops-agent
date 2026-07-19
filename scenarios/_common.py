"""
scenarios/_common.py — 场景编排公共类型

包含：
  - ScenarioStatus（ok / needs_review / executed / blocked / error）
  - CandidateAction（候选动作：删文件/kill 进程等）
  - ScenarioReport（结构化报告）
  - write_report（写到 --output 目录）
  - 脱敏工具
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class ScenarioStatus(str, Enum):
    OK = "ok"
    NEEDS_REVIEW = "needs_review"
    EXECUTED = "executed"
    BLOCKED = "blocked"
    ERROR = "error"


@dataclass
class CandidateAction:
    """候选动作（待执行或已执行）。"""
    action_id: str
    description: str
    risk: str                   # LOW / MEDIUM / HIGH / CRITICAL
    target: str                 # 路径 / PID / 服务名
    recommend_cmd: str          # 推荐 exec_bash 命令（写操作）
    executed: bool = False
    error: str = ""


@dataclass
class ScenarioReport:
    scenario: str
    started_at: str
    finished_at: str
    status: str
    findings: list[str] = field(default_factory=list)
    candidates: list[CandidateAction] = field(default_factory=list)
    audit_log_path: str = ""
    evidence_path: str = ""
    error: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["candidates"] = [asdict(c) for c in self.candidates]
        return d


# ---------------------------------------------------------------------------
# 脱敏：移除 API key / token / 邮箱 / IP 中段
# ---------------------------------------------------------------------------

_PATTERNS = [
    (re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[=:]\s*\S+"),
     r"\1=***"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
     "***@***"),
    (re.compile(r"\b(\d{1,3})\.(\d{1,3})\.\d{1,3}\.\d{1,3}\b"),
     r"\1.\2.0.0/16"),
]


def _redact(text: str) -> str:
    if not text:
        return text
    out = text
    for pat, repl in _PATTERNS:
        out = pat.sub(repl, out)
    return out


def redact_report(report: ScenarioReport) -> ScenarioReport:
    """返回脱敏后的 report（深拷贝字段）。"""
    r2 = ScenarioReport(
        scenario=report.scenario,
        started_at=report.started_at,
        finished_at=report.finished_at,
        status=report.status,
        findings=[_redact(f) for f in report.findings],
        candidates=[
            CandidateAction(
                action_id=c.action_id,
                description=_redact(c.description),
                risk=c.risk,
                target=_redact(c.target),
                recommend_cmd=_redact(c.recommend_cmd),
                executed=c.executed,
                error=_redact(c.error),
            )
            for c in report.candidates
        ],
        audit_log_path=report.audit_log_path,
        evidence_path=report.evidence_path,
        error=_redact(report.error),
        extra=report.extra,
    )
    return r2


# ---------------------------------------------------------------------------
# 报告写入
# ---------------------------------------------------------------------------

def write_report(report: ScenarioReport, output_dir: Path,
                 write_audit_copy: bool = False) -> tuple[Path, Path]:
    """把 report 写到 output_dir。

    返回 (json_path, md_path)。
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    safe = redact_report(report)
    scenario_id = re.sub(r"[^a-z0-9\-_]", "_", report.scenario.lower())

    json_path = output_dir / f"{scenario_id}.json"
    md_path = output_dir / f"{scenario_id}.md"

    json_path.write_text(
        json.dumps(safe.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    lines = [
        f"# Scenario Report: {report.scenario}",
        "",
        f"- **Started**: {report.started_at}",
        f"- **Finished**: {report.finished_at}",
        f"- **Status**: `{report.status}`",
        f"- **Findings**: {len(report.findings)}",
        f"- **Candidates**: {len(report.candidates)}",
        "",
        "## Findings",
        "",
    ]
    if report.findings:
        for f in report.findings:
            lines.append(f"- {f}")
    else:
        lines.append("（无）")

    lines += ["", "## Candidates", ""]
    if report.candidates:
        lines.append("| ID | Risk | Target | Executed | Cmd |")
        lines.append("|---|---|---|---|---|")
        for c in report.candidates:
            lines.append(
                f"| {c.action_id} | {c.risk} | `{c.target}` | "
                f"{'✅' if c.executed else '⏸'} | `{c.recommend_cmd}` |"
            )
    else:
        lines.append("（无）")

    if report.error:
        lines += ["", "## Error", "", f"```\n{report.error}\n```"]
    if report.audit_log_path:
        lines += ["", f"**Audit log**: `{report.audit_log_path}`"]
    if report.evidence_path:
        lines += ["", f"**Evidence**: `{report.evidence_path}`"]

    md_path.write_text("\n".join(lines), encoding="utf-8")
    logger.info("scenario_report_written | scenario=%s | status=%s | dir=%s",
                report.scenario, report.status, output_dir)
    return json_path, md_path


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()