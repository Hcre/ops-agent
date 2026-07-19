"""
perception/aggregator.py — 上下文工程层（ContextBuilder）

职责：把 PerceptionResult 转成注入 LLM system prompt 的文本。
控制 token 预算，按 context 使用率决定注入多少。
"""
from __future__ import annotations

import time
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from .collector import Collector, RawSnapshot
from .filter import PerceptionFilter, PerceptionResult, PerceptionAlert

if TYPE_CHECKING:
    from config import AgentConfig


class ContextBuilder:
    """将 PerceptionResult 转成 system prompt 文本片段"""

    MAX_TOKENS = 800   # 感知摘要最大 token 预算（粗估：字符数 / 3）

    def build_prompt_section(
        self,
        result: PerceptionResult,
        context_usage_ratio: float = 0.0,
    ) -> str:
        """
        生成注入 system prompt 的感知摘要文本。

        context_usage_ratio: 当前 context 使用率（0.0~1.0）
          < 0.70 → 注入所有告警
          0.70~0.80 → 只注入 CRITICAL + HIGH
          0.80~0.85 → 只注入 CRITICAL
          > 0.85 → 停止注入，只保留工具提示
        """
        if not result.alerts:
            return ""

        ts = time.strftime("%H:%M:%S", time.localtime(result.timestamp))

        if context_usage_ratio > 0.85:
            return (
                f"## 系统状态 [{ts}]\n"
                "（context 紧张，感知摘要已省略，请调用 get_system_snapshot 获取当前状态）"
            )

        if context_usage_ratio > 0.80:
            alerts = [a for a in result.alerts if a.level == "CRITICAL"]
        elif context_usage_ratio > 0.70:
            alerts = [a for a in result.alerts if a.level in ("CRITICAL", "HIGH")]
        else:
            alerts = result.alerts

        if not alerts:
            return ""

        lines = [f"## 系统状态 [{ts}]", ""]
        for alert in alerts:
            prefix = {"CRITICAL": "🔴", "HIGH": "🟡", "INFO": "🔵"}[alert.level]
            lines.append(f"{prefix} [{alert.level}] {alert.message}")

        # 汇总推荐工具（去重保序）
        all_tools: list[str] = []
        seen: set[str] = set()
        for a in alerts:
            for t in a.suggested_tools:
                if t not in seen:
                    seen.add(t)
                    all_tools.append(t)

        if all_tools:
            lines.append("")
            lines.append("如需详情，可调用：" + "、".join(f"`{t}`" for t in all_tools))

        text = "\n".join(lines)

        # token 预算截断：只保留 CRITICAL
        if self._estimate_tokens(text) > self.MAX_TOKENS:
            lines = [f"## 系统状态 [{ts}]（已截断，仅显示 CRITICAL）", ""]
            for alert in [a for a in alerts if a.level == "CRITICAL"]:
                lines.append(f"🔴 [CRITICAL] {alert.message}")
            text = "\n".join(lines)

        return text

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        return len(text) // 3


# ---------------------------------------------------------------------------
# PerceptionAggregator — 对外统一入口
# ---------------------------------------------------------------------------

class PerceptionAggregator:
    """
    对外统一入口，组合 Collector + PerceptionFilter + ContextBuilder。
    agent_loop 只需调用此类，不直接接触内部三层。
    """

    def __init__(self, config: "AgentConfig") -> None:
        self._collector = Collector(config)
        self._filter = PerceptionFilter()
        self._builder = ContextBuilder()
        self._last_snapshot: RawSnapshot | None = None

    async def snapshot(self) -> PerceptionResult:
        """采集 + 过滤，返回 PerceptionResult"""
        raw = await self._collector.collect()
        self._last_snapshot = raw
        return self._filter.process(raw)

    def build_prompt_section(
        self,
        result: PerceptionResult,
        context_usage_ratio: float = 0.0,
    ) -> str:
        """生成注入 system prompt 的文本"""
        return self._builder.build_prompt_section(result, context_usage_ratio)

    def reset_baseline(self) -> None:
        """工具执行后重置基线"""
        self._filter.reset_baseline()

    def get_last_snapshot(self) -> RawSnapshot | None:
        """供感知工具按需查询原始数据"""
        return self._last_snapshot

    # 保留旧接口兼容
    def to_dict(self, result: PerceptionResult) -> dict:
        return {
            "timestamp":   result.timestamp,
            "has_change":  result.has_change,
            "alerts": [
                {
                    "level":           a.level,
                    "category":        a.category,
                    "message":         a.message,
                    "fingerprint":     a.fingerprint,
                    "suggested_tools": a.suggested_tools,
                }
                for a in result.alerts
            ],
            "all_alerts_count": len(result.all_alerts),
        }


def build_operations_snapshot(
    raw: RawSnapshot,
    result: PerceptionResult,
    previous: RawSnapshot | None = None,
) -> dict:
    """Serialize a raw snapshot for the Web operations surface."""

    def ratio(used: int, total: int) -> float | None:
        if total <= 0:
            return None
        return round(used / total * 100, 2)

    host = asdict(raw.host) if raw.host is not None else {
        "hostname": "unknown",
        "os_name": "unknown",
        "os_version": "",
        "kernel": "",
        "architecture": "",
        "uptime_seconds": None,
        "cpu_count": 0,
    }
    memory_used = max(0, raw.mem_total_b - raw.mem_avail_b)
    previous_networks = {
        item.interface: item for item in (previous.networks if previous else [])
    }
    interval = raw.timestamp - previous.timestamp if previous else 0.0
    interfaces = []
    for item in raw.networks:
        prior = previous_networks.get(item.interface)
        rx_rate = tx_rate = None
        if prior is not None and interval > 0:
            rx_rate = round(max(0, item.rx_bytes - prior.rx_bytes) / interval, 2)
            tx_rate = round(max(0, item.tx_bytes - prior.tx_bytes) / interval, 2)
        interfaces.append({
            "name": item.interface,
            "state": item.status,
            "rx_bytes": item.rx_bytes,
            "tx_bytes": item.tx_bytes,
            "rx_bytes_per_second": rx_rate,
            "tx_bytes_per_second": tx_rate,
            "errors": item.rx_errors + item.tx_errors,
            "drops": item.rx_drops + item.tx_drops,
        })

    alerts = [
        {
            "level": alert.level,
            "category": alert.category,
            "message": alert.message,
            "fingerprint": alert.fingerprint,
            "evidence": alert.detail,
        }
        for alert in result.all_alerts
    ]
    if raw.failed_services:
        alerts.append({
            "level": "HIGH",
            "category": "service",
            "message": f"{len(raw.failed_services)} failed systemd service(s)",
            "fingerprint": "failed-services",
            "evidence": {"units": [item.unit for item in raw.failed_services[:10]]},
        })

    levels = {item["level"] for item in alerts}
    section_values = [asdict(state) for state in raw.sections.values()]
    if "CRITICAL" in levels:
        overall_status = "critical"
    elif "HIGH" in levels:
        overall_status = "warning"
    elif any(item["status"] != "ok" for item in section_values):
        overall_status = "partial"
    else:
        overall_status = "healthy"

    return {
        "snapshot_id": str(uuid.uuid4()),
        "sampled_at": datetime.fromtimestamp(
            raw.timestamp, tz=timezone.utc
        ).isoformat(),
        "age_seconds": 0.0,
        "stale": False,
        "overall_status": overall_status,
        "host": host,
        "cpu": {
            "usage_pct": raw.cpu_usage_pct,
            "load_1m": raw.load_avg[0],
            "load_5m": raw.load_avg[1],
            "load_15m": raw.load_avg[2],
            "cpu_count": host["cpu_count"],
        },
        "memory": {
            "total_bytes": raw.mem_total_b,
            "available_bytes": raw.mem_avail_b,
            "used_bytes": memory_used,
            "used_pct": ratio(memory_used, raw.mem_total_b),
            "swap_total_bytes": raw.swap_total_b,
            "swap_used_bytes": raw.swap_used_b,
            "swap_used_pct": ratio(raw.swap_used_b, raw.swap_total_b),
        },
        "disks": [
            {
                "mount": item.mount,
                "total_bytes": item.total_b,
                "used_bytes": item.used_b,
                "available_bytes": item.avail_b,
                "used_pct": ratio(item.used_b, item.total_b),
                "inode_total": item.inodes_total,
                "inode_used": item.inodes_used,
                "inode_used_pct": ratio(item.inodes_used, item.inodes_total),
            }
            for item in raw.disks
        ],
        "processes": [
            {
                "pid": item.pid,
                "user": item.user,
                "name": item.name,
                "cpu_pct": item.cpu_pct,
                "mem_pct": item.mem_pct,
                "rss_bytes": item.mem_rss_kb * 1024,
                "status": item.status,
                "elapsed_seconds": item.elapsed_seconds,
            }
            for item in raw.processes
        ],
        "interfaces": interfaces,
        "listeners": [asdict(item) for item in raw.listeners],
        "logs": [
            {"timestamp": None, "priority": "warning", "message": line, "source": "journalctl"}
            for line in raw.log_errors
        ],
        "failed_services": [asdict(item) for item in raw.failed_services],
        "alerts": alerts,
        "sections": {name: asdict(state) for name, state in raw.sections.items()},
        "collection_errors": [
            {
                "section": name,
                "code": state.error_code or state.status,
                "sanitized_message": state.message,
            }
            for name, state in raw.sections.items()
            if state.status != "ok"
        ],
    }
