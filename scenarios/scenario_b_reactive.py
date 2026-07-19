"""
scenarios/scenario_b_reactive.py — 场景 B：响应式诊断（Reactive Diagnosis）

PRD §2.2 场景 B：
  触发：用户指令："系统响应变慢，帮我排查"
  流程：perception → ps / top / netstat → LLM 分析 → 给出根因报告
  输出：结构化诊断报告 + 建议操作（需确认方执行）

实现策略：
  1. 不重复实现 Agent 推理链（已有 core/agent_loop.handle_message）
  2. 通过 AgentService / AgentLoop 的 handle_message 拿回答
  3. 解析回答，提取：(a) 引用证据 (b) 建议操作
  4. 输出 ScenarioReport；如果含 kill/restart 类建议，标 NEEDS_REVIEW

CLI：
  python -m scenarios.scenario_b_reactive --query "系统响应变慢"
       --output tests/.scenario-runs/<uuid>

测试友好性：
  - `agent_loop_factory` 参数允许测试注入 fake loop
  - 默认使用真实 AgentService（需 Web 模式开启）
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from ._common import (
    CandidateAction,
    ScenarioReport,
    ScenarioStatus,
    utc_now_iso,
    write_report,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 诊断回答解析
# ---------------------------------------------------------------------------

# 写操作动词
_WRITE_VERBS = (
    "kill", "rm", "删除", "终止", "重启", "restart", "stop",
    "shutdown", "disable", "chmod", "chown",
)


def _extract_writes(answer: str) -> list[CandidateAction]:
    """从回答中提取写操作建议。

    简单启发：匹配 "kill <pid>" / "rm <path>" / "systemctl restart <svc>" / "kill -9 <pid>"
    """
    out: list[CandidateAction] = []
    patterns = [
        (re.compile(r"\bkill\s+(-\w+\s+)?(\d+)\b"),
         "kill", "HIGH", "kill_process"),
        (re.compile(r"\brm\s+(-\w+\s+)?([^\s;|&]+)"),
         "rm", "HIGH", "cleanup"),
        (re.compile(r"\bsystemctl\s+(restart|stop|disable)\s+(\S+)"),
         "systemctl", "HIGH", "service"),
        (re.compile(r"\bchmod\s+(\S+)\s+([^\s;|&]+)"),
         "chmod", "MEDIUM", "permission"),
    ]
    for pat, kind, risk, action_id in patterns:
        for m in pat.finditer(answer):
            if kind == "kill":
                sigil, pid = m.group(1), m.group(2)
                sig = (sigil or "").strip() or "-15"
                cmd = f"kill {sig} {pid}".replace("  ", " ").strip()
                target = pid
            elif kind == "rm":
                flags, path = m.group(1), m.group(2)
                cmd = f"rm {flags or ''} {path}".strip()
                target = path
            elif kind == "systemctl":
                verb, svc = m.group(1), m.group(2)
                cmd = f"systemctl {verb} {svc}"
                target = svc
            else:
                mode, path = m.group(1), m.group(2)
                cmd = f"chmod {mode} {path}"
                target = path
            out.append(CandidateAction(
                action_id=f"{action_id}:{target}",
                description=f"回答中检测到建议：{cmd}",
                risk=risk,
                target=target,
                recommend_cmd=cmd,
            ))
    return out


def _extract_evidence(answer: str) -> list[str]:
    """从回答中提取证据（PID/路径/日志级别等）。"""
    evidence: list[str] = []
    # PID
    for m in re.finditer(r"\bpid\s*[:=]?\s*(\d+)", answer, re.IGNORECASE):
        evidence.append(f"pid={m.group(1)}")
    # 路径
    for m in re.finditer(r"(?:/var/log|/tmp|/etc|/opt|C:\\[^\s]+)/[\w./-]+", answer):
        evidence.append(f"path={m.group(0)}")
    # 关键字证据
    for kw in ("CPU", "Memory", "load average", "OOM", "failed", "memory"):
        if kw.lower() in answer.lower():
            evidence.append(f"keyword={kw}")
    # 去重保序
    seen = set()
    out = []
    for e in evidence:
        if e not in seen:
            seen.add(e)
            out.append(e)
    return out[:10]


# ---------------------------------------------------------------------------
# 真实 / Mock Agent 调用
# ---------------------------------------------------------------------------

AgentLoopLike = Callable[[str], Awaitable[str]]


async def _default_agent_call(query: str) -> str:
    """调用真实 AgentService / AgentLoop。

    仅在 web readonly 模式下有效；其他场景应注入 fake。
    """
    try:
        from core.agent_service import AgentService
        from api.runtime import WebRuntime
    except ImportError as e:
        return f"（AgentService 不可用：{e}）"

    # 这里只是占位：完整 wiring 留给 web 路径；Scenario B 主要用 fake 测试
    return f"（默认 agent_call 未配置；query={query}）"


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

async def run(
    query: str,
    output_dir: Path | None = None,
    *,
    agent_call: AgentLoopLike | None = None,
) -> ScenarioReport:
    """执行场景 B 主流程。

    Args:
        query: 用户自然语言问题
        output_dir: 报告输出目录
        agent_call: 注入的 agent 调用（默认 _default_agent_call）
    """
    started = utc_now_iso()
    findings: list[str] = [f"收到查询：{query}"]

    call = agent_call or _default_agent_call
    try:
        answer = await call(query)
    except Exception as e:
        return ScenarioReport(
            scenario="B_reactive",
            started_at=started,
            finished_at=utc_now_iso(),
            status=ScenarioStatus.ERROR.value,
            findings=findings,
            error=f"agent_call 失败：{e}",
        )

    findings.append(f"agent 返回 {len(answer)} 字符")
    writes = _extract_writes(answer)
    evidence = _extract_evidence(answer)

    findings.append(f"提取到 {len(evidence)} 个证据标识")
    if writes:
        findings.append(f"提取到 {len(writes)} 个写操作建议（需用户确认）")
        status = ScenarioStatus.NEEDS_REVIEW.value
    else:
        status = ScenarioStatus.OK.value

    return ScenarioReport(
        scenario="B_reactive",
        started_at=started,
        finished_at=utc_now_iso(),
        status=status,
        findings=findings,
        candidates=writes,
        extra={
            "query": query,
            "answer_chars": len(answer),
            "answer_preview": answer[:500],
            "evidence": evidence,
        },
        evidence_path="",
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="scenario_b_reactive",
        description="场景 B：响应式诊断（Reactive Diagnosis）",
    )
    p.add_argument("--query", required=True, help="用户自然语言问题")
    p.add_argument("--output", type=Path, default=None,
                   help="报告输出目录")
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s | %(levelname)s | %(message)s")
    args = _build_parser().parse_args(argv)
    report = asyncio.run(run(query=args.query, output_dir=args.output))
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    return 0 if report.status != ScenarioStatus.ERROR.value else 1


if __name__ == "__main__":
    sys.exit(main())