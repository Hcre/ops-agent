from __future__ import annotations

from perception.aggregator import build_operations_snapshot
from perception.collector import (
    DiskRaw,
    HostRaw,
    NetworkRaw,
    RawSnapshot,
    SectionState,
    _cpu_usage,
    _parse_listeners,
)
from perception.filter import PerceptionFilter


def _raw(*, timestamp: float = 1000.0, disk_pct: int = 90) -> RawSnapshot:
    return RawSnapshot(
        timestamp=timestamp,
        load_avg=(0.3, 0.2, 0.1),
        mem_total_b=1000,
        mem_avail_b=400,
        swap_total_b=100,
        swap_used_b=20,
        disks=[
            DiskRaw(
                mount="/",
                total_b=100,
                used_b=disk_pct,
                avail_b=100 - disk_pct,
                inodes_total=100,
                inodes_used=25,
            )
        ],
        processes=[],
        networks=[
            NetworkRaw(
                interface="eth0",
                status="UP",
                rx_bytes=1000,
                tx_bytes=2000,
                rx_errors=0,
                tx_errors=0,
                rx_drops=0,
                tx_drops=0,
            )
        ],
        log_errors=[],
        errors={},
        host=HostRaw(
            hostname="kylin-test",
            os_name="Kylin",
            os_version="V11",
            kernel="6.6",
            architecture="loongarch64",
            uptime_seconds=3600,
            cpu_count=8,
        ),
        cpu_usage_pct=12.5,
        sections={
            "host": SectionState(source="python-platform"),
            "cpu_memory": SectionState(source="/proc"),
            "disks": SectionState(source="df"),
            "processes": SectionState(
                "unavailable", "ps", "tool_unavailable", "ps is not installed"
            ),
        },
    )


def test_first_snapshot_reports_absolute_threshold_alerts() -> None:
    result = PerceptionFilter().process(_raw(disk_pct=90))

    assert result.has_change is True
    assert any(alert.category == "disk" for alert in result.all_alerts)


def test_operations_serializer_keeps_unavailable_distinct_from_empty() -> None:
    raw = _raw()
    result = PerceptionFilter().process(raw)
    payload = build_operations_snapshot(raw, result)

    assert payload["host"]["architecture"] == "loongarch64"
    assert payload["sections"]["processes"]["status"] == "unavailable"
    assert payload["processes"] == []
    assert payload["overall_status"] == "warning"
    assert payload["collection_errors"][0]["section"] == "processes"


def test_network_rate_requires_previous_snapshot() -> None:
    previous = _raw(timestamp=1000.0)
    current = _raw(timestamp=1002.0)
    current.networks[0].rx_bytes = 1400
    current.networks[0].tx_bytes = 2600

    payload = build_operations_snapshot(
        current, PerceptionFilter().process(current), previous
    )

    assert payload["interfaces"][0]["rx_bytes_per_second"] == 200
    assert payload["interfaces"][0]["tx_bytes_per_second"] == 300


def test_cpu_usage_and_listener_parsers() -> None:
    before = "cpu  100 0 100 800 0 0 0 0 0 0\n"
    after = "cpu  150 0 150 900 0 0 0 0 0 0\n"
    assert _cpu_usage(before, after) == 50.0

    listeners = _parse_listeners(
        'tcp LISTEN 0 4096 127.0.0.1:8000 0.0.0.0:* '
        'users:(("python",pid=123,fd=7))',
        "ss",
    )
    assert listeners[0].port == 8000
    assert listeners[0].process_name == "python"
    assert listeners[0].pid == 123
