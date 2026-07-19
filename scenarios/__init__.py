"""
scenarios/ — PRD §2.2 场景 A/B/C 编排入口

场景定义见 docs/PRD.md §2.2 与 mydocs/specs/2026-07-19-windows-ops-p1-design.md §1.1。

每个 scenario 提供：
  - `async run(**kwargs) -> ScenarioReport`  — 编程入口
  - `main()`（CLI 入口）                     — 命令行入口
"""
from ._common import (
    CandidateAction,
    ScenarioReport,
    ScenarioStatus,
    write_report,
)

__all__ = [
    "CandidateAction",
    "ScenarioReport",
    "ScenarioStatus",
    "write_report",
]