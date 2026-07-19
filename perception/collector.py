"""Read-only Linux system data collection with per-section degradation."""
from __future__ import annotations

import asyncio
import os
import platform
import re
import socket
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Generic, TypeVar

if TYPE_CHECKING:
    from config import AgentConfig


T = TypeVar("T")


@dataclass
class SectionState:
    status: str = "ok"
    source: str = ""
    error_code: str | None = None
    message: str | None = None


@dataclass
class CollectionResult(Generic[T]):
    value: T
    state: SectionState


@dataclass
class HostRaw:
    hostname: str
    os_name: str
    os_version: str
    kernel: str
    architecture: str
    uptime_seconds: float | None
    cpu_count: int


@dataclass
class DiskRaw:
    mount: str
    total_b: int
    used_b: int
    avail_b: int
    inodes_total: int = 0
    inodes_used: int = 0


@dataclass
class ProcessRaw:
    pid: int
    name: str
    cpu_pct: float
    mem_pct: float
    mem_rss_kb: int
    status: str
    elapsed: str
    user: str = ""
    elapsed_seconds: int | None = None


@dataclass
class NetworkRaw:
    interface: str
    status: str
    rx_bytes: int
    tx_bytes: int
    rx_errors: int
    tx_errors: int
    rx_drops: int
    tx_drops: int


@dataclass
class ListenerRaw:
    protocol: str
    local_address: str
    port: int | None
    process_name: str | None = None
    pid: int | None = None
    source: str = ""


@dataclass
class FailedServiceRaw:
    unit: str
    load: str
    active: str
    sub: str
    description: str


@dataclass
class RawSnapshot:
    """Raw values only. Interpretation belongs to the filter/serializer layers."""

    timestamp: float
    load_avg: tuple[float, float, float]
    mem_total_b: int
    mem_avail_b: int
    swap_total_b: int
    swap_used_b: int
    disks: list[DiskRaw]
    processes: list[ProcessRaw]
    networks: list[NetworkRaw]
    log_errors: list[str]
    errors: dict[str, str]
    host: HostRaw | None = None
    cpu_usage_pct: float | None = None
    listeners: list[ListenerRaw] = field(default_factory=list)
    failed_services: list[FailedServiceRaw] = field(default_factory=list)
    sections: dict[str, SectionState] = field(default_factory=dict)


class Collector:
    """Collect static, read-only Linux diagnostics concurrently."""

    def __init__(self, config: "AgentConfig") -> None:
        self._timeout = getattr(config, "perception_timeout_s", 5)

    async def collect(self) -> RawSnapshot:
        host = await self._collect_host()
        results = await asyncio.gather(
            self._collect_load_mem(),
            self._collect_disks(),
            self._collect_processes(),
            self._collect_networks(),
            self._collect_logs(),
            self._collect_listeners(),
            self._collect_failed_services(),
            return_exceptions=True,
        )
        keys = [
            "cpu_memory",
            "disks",
            "processes",
            "network",
            "logs",
            "listeners",
            "services",
        ]
        defaults = [
            ((0.0, 0.0, 0.0), 0, 0, 0, 0, None),
            [],
            [],
            [],
            [],
            [],
            [],
        ]
        values: list[object] = []
        sections = {"host": host.state}
        errors: dict[str, str] = {}
        for key, result, default in zip(keys, results, defaults):
            if isinstance(result, Exception):
                state = SectionState(
                    "error", key, "collector_error", _safe_error(result)
                )
                value = default
            else:
                state = result.state
                value = result.value
            sections[key] = state
            if state.status != "ok":
                errors[key] = state.message or state.error_code or state.status
            values.append(value)

        load_mem, disks, processes, networks, logs, listeners, services = values
        load, mem_total, mem_avail, swap_total, swap_used, cpu_usage = load_mem
        return RawSnapshot(
            timestamp=time.time(),
            load_avg=load,
            mem_total_b=mem_total,
            mem_avail_b=mem_avail,
            swap_total_b=swap_total,
            swap_used_b=swap_used,
            disks=disks,
            processes=processes,
            networks=networks,
            log_errors=logs,
            errors=errors,
            host=host.value,
            cpu_usage_pct=cpu_usage,
            listeners=listeners,
            failed_services=services,
            sections=sections,
        )

    async def _collect_host(self) -> CollectionResult[HostRaw]:
        os_name = platform.system()
        os_version = platform.release()
        uptime: float | None = None
        sources = ["python-platform"]
        try:
            os_release = await self._read_text(Path("/etc/os-release"))
            parsed = _parse_os_release(os_release)
            os_name = parsed.get("NAME", os_name)
            os_version = parsed.get(
                "VERSION_ID", parsed.get("VERSION", os_version)
            )
            sources.append("/etc/os-release")
        except OSError:
            pass
        try:
            uptime = float(
                (await self._read_text(Path("/proc/uptime"))).split()[0]
            )
            sources.append("/proc/uptime")
        except (OSError, ValueError, IndexError):
            pass
        value = HostRaw(
            hostname=socket.gethostname(),
            os_name=os_name,
            os_version=os_version,
            kernel=platform.release(),
            architecture=platform.machine(),
            uptime_seconds=uptime,
            cpu_count=os.cpu_count() or 1,
        )
        status = "ok" if platform.system() == "Linux" else "unavailable"
        state = SectionState(
            status=status,
            source=" + ".join(sources),
            error_code=None if status == "ok" else "non_linux_host",
            message=(
                None
                if status == "ok"
                else "Linux host details are unavailable on this platform"
            ),
        )
        return CollectionResult(value, state)

    async def _collect_load_mem(self) -> CollectionResult[tuple]:
        try:
            load_text, mem_text, first_cpu = await asyncio.gather(
                self._read_text(Path("/proc/loadavg")),
                self._read_text(Path("/proc/meminfo")),
                self._read_text(Path("/proc/stat")),
            )
            await asyncio.sleep(0.1)
            second_cpu = await self._read_text(Path("/proc/stat"))
            load_parts = load_text.split()
            load = tuple(float(item) for item in load_parts[:3])
            mem = _parse_meminfo(mem_text)
            swap_total = mem.get("SwapTotal", 0)
            value = (
                load,
                mem.get("MemTotal", 0),
                mem.get("MemAvailable", 0),
                swap_total,
                max(0, swap_total - mem.get("SwapFree", 0)),
                _cpu_usage(first_cpu, second_cpu),
            )
            return CollectionResult(value, SectionState(source="/proc"))
        except (OSError, ValueError, IndexError) as exc:
            return CollectionResult(
                ((0.0, 0.0, 0.0), 0, 0, 0, 0, None),
                SectionState(
                    "unavailable",
                    "/proc",
                    "proc_unavailable",
                    _safe_error(exc),
                ),
            )

    async def _collect_disks(self) -> CollectionResult[list[DiskRaw]]:
        ok, output, error = await self._run("df", "-B1", "-P")
        if not ok:
            return CollectionResult([], _unavailable("df", error))
        mounts: dict[str, DiskRaw] = {}
        for line in output.splitlines()[1:]:
            parts = line.split()
            if len(parts) < 6:
                continue
            try:
                mount = parts[-1]
                if any(
                    mount.startswith(prefix)
                    for prefix in ("/proc", "/sys", "/dev", "/run", "/mnt")
                ):
                    continue
                mounts[mount] = DiskRaw(
                    mount, int(parts[1]), int(parts[2]), int(parts[3])
                )
            except (ValueError, IndexError):
                continue
        inode_ok, inode_output, _ = await self._run("df", "-i", "-P")
        if inode_ok:
            for line in inode_output.splitlines()[1:]:
                parts = line.split()
                if len(parts) < 6 or parts[-1] not in mounts:
                    continue
                try:
                    mounts[parts[-1]].inodes_total = int(parts[1])
                    mounts[parts[-1]].inodes_used = int(parts[2])
                except ValueError:
                    continue
        return CollectionResult(
            list(mounts.values()), SectionState(source="df")
        )

    async def _collect_processes(self) -> CollectionResult[list[ProcessRaw]]:
        ok, output, error = await self._run(
            "ps",
            "-eo",
            "pid,user,pcpu,pmem,rss,stat,etimes,comm",
            "--sort=-pmem",
        )
        if not ok:
            return CollectionResult([], _unavailable("ps", error))
        processes: list[ProcessRaw] = []
        for line in output.splitlines()[1:16]:
            parts = line.split(None, 7)
            if len(parts) < 8:
                continue
            try:
                processes.append(
                    ProcessRaw(
                        pid=int(parts[0]),
                        user=parts[1],
                        cpu_pct=float(parts[2]),
                        mem_pct=float(parts[3]),
                        mem_rss_kb=int(parts[4]),
                        status=parts[5],
                        elapsed=parts[6],
                        elapsed_seconds=int(parts[6]),
                        name=parts[7],
                    )
                )
            except ValueError:
                continue
        return CollectionResult(processes, SectionState(source="ps"))

    async def _collect_networks(self) -> CollectionResult[list[NetworkRaw]]:
        try:
            output = await self._read_text(Path("/proc/net/dev"))
        except OSError as exc:
            return CollectionResult(
                [],
                SectionState(
                    "unavailable",
                    "/proc/net/dev",
                    "proc_unavailable",
                    _safe_error(exc),
                ),
            )
        networks: list[NetworkRaw] = []
        for line in output.splitlines()[2:]:
            if ":" not in line:
                continue
            iface, stats = line.split(":", 1)
            iface = iface.strip()
            if iface == "lo":
                continue
            fields = stats.split()
            try:
                operstate = await self._read_text(
                    Path("/sys/class/net") / iface / "operstate"
                )
            except OSError:
                operstate = "unknown"
            try:
                networks.append(
                    NetworkRaw(
                        interface=iface,
                        status=operstate.strip().upper(),
                        rx_bytes=int(fields[0]),
                        tx_bytes=int(fields[8]),
                        rx_errors=int(fields[2]),
                        tx_errors=int(fields[10]),
                        rx_drops=int(fields[3]),
                        tx_drops=int(fields[11]),
                    )
                )
            except (ValueError, IndexError):
                continue
        return CollectionResult(
            networks, SectionState(source="/proc/net/dev + sysfs")
        )

    async def _collect_logs(self) -> CollectionResult[list[str]]:
        ok, output, error = await self._run(
            "journalctl",
            "-p",
            "warning",
            "--since",
            "5 minutes ago",
            "-n",
            "30",
            "--no-pager",
            "--output=short-iso",
        )
        if not ok:
            return CollectionResult([], _unavailable("journalctl", error))
        logs = [
            _limit_text(line, 500)
            for line in output.splitlines()
            if line.strip()
        ][:30]
        return CollectionResult(logs, SectionState(source="journalctl"))

    async def _collect_listeners(self) -> CollectionResult[list[ListenerRaw]]:
        attempts = [
            ("ss", ("ss", "-H", "-lntup")),
            ("netstat", ("netstat", "-lntup")),
            ("lsof", ("lsof", "-nP", "-iTCP", "-sTCP:LISTEN")),
        ]
        last_error = "no listener tool is available"
        for source, argv in attempts:
            ok, output, error = await self._run(*argv)
            if not ok:
                last_error = error
                continue
            return CollectionResult(
                _parse_listeners(output, source)[:100],
                SectionState(source=source),
            )
        return CollectionResult(
            [], _unavailable("ss/netstat/lsof", last_error)
        )

    async def _collect_failed_services(
        self,
    ) -> CollectionResult[list[FailedServiceRaw]]:
        ok, output, error = await self._run(
            "systemctl", "--failed", "--no-legend", "--no-pager", "--plain"
        )
        if not ok:
            return CollectionResult([], _unavailable("systemctl", error))
        services: list[FailedServiceRaw] = []
        for line in output.splitlines()[:50]:
            parts = line.split(None, 4)
            if len(parts) >= 4:
                services.append(
                    FailedServiceRaw(
                        unit=parts[0],
                        load=parts[1],
                        active=parts[2],
                        sub=parts[3],
                        description=parts[4] if len(parts) > 4 else "",
                    )
                )
        return CollectionResult(
            services, SectionState(source="systemctl")
        )

    async def _read_text(self, path: Path) -> str:
        return await asyncio.wait_for(
            asyncio.to_thread(
                path.read_text, encoding="utf-8", errors="replace"
            ),
            timeout=self._timeout,
        )

    async def _run(self, *argv: str) -> tuple[bool, str, str]:
        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                process.communicate(), timeout=self._timeout
            )
            output = stdout.decode("utf-8", errors="replace").strip()
            error = stderr.decode("utf-8", errors="replace").strip()
            return (
                process.returncode == 0,
                output,
                _limit_text(error, 180),
            )
        except FileNotFoundError:
            return False, "", f"{argv[0]} is not installed"
        except TimeoutError:
            return False, "", f"{argv[0]} timed out"
        except OSError as exc:
            return False, "", _safe_error(exc)


def _parse_os_release(raw: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in raw.splitlines():
        if "=" not in line or line.startswith("#"):
            continue
        key, value = line.split("=", 1)
        result[key] = value.strip().strip('"')
    return result


def _parse_meminfo(raw: str) -> dict[str, int]:
    result: dict[str, int] = {}
    for line in raw.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        try:
            result[key] = int(value.strip().split()[0]) * 1024
        except (ValueError, IndexError):
            continue
    return result


def _cpu_usage(first: str, second: str) -> float | None:
    def values(raw: str) -> list[int]:
        line = next(
            (item for item in raw.splitlines() if item.startswith("cpu ")),
            "",
        )
        return [int(item) for item in line.split()[1:]]

    try:
        before, after = values(first), values(second)
        total_delta = sum(after) - sum(before)
        idle_delta = (after[3] + after[4]) - (
            before[3] + before[4]
        )
        if total_delta <= 0:
            return None
        return round(
            max(0.0, min(100.0, (1 - idle_delta / total_delta) * 100)),
            2,
        )
    except (ValueError, IndexError):
        return None


def _parse_endpoint(raw: str) -> tuple[str, int | None]:
    value = raw.strip()
    if value.startswith("[") and "]:" in value:
        host, port = value.rsplit(":", 1)
        return host.strip("[]"), int(port) if port.isdigit() else None
    if ":" in value:
        host, port = value.rsplit(":", 1)
        return host, int(port) if port.isdigit() else None
    return value, None


def _parse_listeners(raw: str, source: str) -> list[ListenerRaw]:
    listeners: list[ListenerRaw] = []
    for line in raw.splitlines():
        parts = line.split()
        if not parts or parts[0].lower() in {
            "proto",
            "command",
            "active",
        }:
            continue
        try:
            if source == "ss" and len(parts) >= 5:
                protocol = parts[0]
                endpoint = parts[4]
                detail = " ".join(parts[6:])
            elif source == "netstat" and len(parts) >= 6:
                protocol = parts[0]
                endpoint = parts[3]
                detail = parts[-1]
            elif source == "lsof" and len(parts) >= 9:
                protocol = "tcp"
                endpoint = parts[8].split("->", 1)[0]
                detail = " ".join(parts[:2])
            else:
                continue
            address, port = _parse_endpoint(endpoint)
            pid_match = re.search(r"(?:pid=|^)(\d+)", detail)
            name_match = re.search(r'\(\("([^"]+)"', detail)
            if source == "netstat" and "/" in detail:
                pid_text, process_name = detail.split("/", 1)
            elif source == "lsof":
                process_name, pid_text = parts[0], parts[1]
            else:
                process_name = (
                    name_match.group(1) if name_match else None
                )
                pid_text = pid_match.group(1) if pid_match else ""
            listeners.append(
                ListenerRaw(
                    protocol=protocol,
                    local_address=address,
                    port=port,
                    process_name=process_name,
                    pid=int(pid_text) if pid_text.isdigit() else None,
                    source=source,
                )
            )
        except (ValueError, IndexError):
            continue
    return listeners


def _limit_text(value: str, limit: int) -> str:
    cleaned = " ".join(value.split())
    return (
        cleaned
        if len(cleaned) <= limit
        else cleaned[: limit - 3] + "..."
    )


def _safe_error(error: BaseException) -> str:
    return _limit_text(f"{type(error).__name__}: {error}", 180)


def _unavailable(source: str, message: str) -> SectionState:
    return SectionState(
        "unavailable",
        source,
        "tool_unavailable",
        message or f"{source} unavailable",
    )
