#!/usr/bin/env python3
"""Run DOC-21 M1-P2 probe and persist a private, reviewable evidence bundle."""

from __future__ import annotations

import argparse
import json
import os
import stat
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sandbox.probe import CapabilityReport, probe_capabilities

EXIT_PASS = 0
EXIT_BLOCKED = 2
EXIT_INTERNAL = 3
DEFAULT_OUTPUT_DIR = Path(".task_outputs/doc21-m1-p2-evidence")


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def _reject_symlink_components(path: Path) -> None:
    current = Path(path.anchor) if path.is_absolute() else Path.cwd()
    parts = path.parts[1:] if path.is_absolute() else path.parts
    for part in parts:
        current /= part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(mode):
            raise ValueError(f"symlink path component rejected: {current}")


def _prepare_root(path: Path) -> Path:
    candidate = path.absolute()
    _reject_symlink_components(candidate)
    candidate.mkdir(mode=0o700, parents=True, exist_ok=True)
    _reject_symlink_components(candidate)
    if not candidate.is_dir():
        raise ValueError("output path is not a directory")
    return candidate


def _atomic_write(path: Path, payload: bytes) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb", closefd=True) as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path, follow_symlinks=False)
        temporary.unlink()
        os.chmod(path, 0o600)
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except BaseException:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        raise


def _split_checks(report: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    p4_names = set(report.get("p4_stop_points", {}))
    failures: list[dict[str, Any]] = []
    deferred: list[dict[str, Any]] = []
    for check in report.get("checks", []):
        item = {
            "name": check.get("name"),
            "evidence_code": check.get("evidence_code"),
            "observed": check.get("observed"),
        }
        if check.get("name") in p4_names:
            deferred.append(item)
        elif not check.get("passed", False):
            failures.append(item)
    return failures, deferred


def _summary(status: str, failures: list[dict[str, Any]], deferred: list[dict[str, Any]]) -> str:
    lines = [f"M1-P2 status: {status}", f"P2 failure count: {len(failures)}"]
    for item in failures:
        lines.append(f"- {item['name']}: {item['evidence_code']}; observed={json.dumps(item['observed'], sort_keys=True)}")
    lines.append(f"P4 deferred count: {len(deferred)}")
    for item in deferred:
        lines.append(f"- {item['name']}: {item['evidence_code']}")
    return "\n".join(lines) + "\n"


def run_evidence(
    output_dir: Path,
    *,
    e2e: bool,
    probe_fn: Callable[..., CapabilityReport] = probe_capabilities,
) -> tuple[int, Path]:
    old_umask = os.umask(0o077)
    try:
        root = _prepare_root(output_dir)
        run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=root))
        os.chmod(run_dir, 0o700)
        try:
            report = probe_fn(None, e2e=e2e).to_dict()
            failures, deferred = _split_checks(report)
            status = "PASS" if report.get("ready") is True else "BLOCKED"
            exit_code = EXIT_PASS if status == "PASS" else EXIT_BLOCKED
            failure_payload: dict[str, Any] = {
                "status": status,
                "p2_failures": failures,
                "p4_deferred": deferred,
            }
        except Exception as exc:
            status, exit_code = "INTERNAL_ERROR", EXIT_INTERNAL
            report = {"status": status, "error_type": type(exc).__name__}
            failures = [{"name": "probe.internal", "evidence_code": "INTERNAL_ERROR", "observed": type(exc).__name__}]
            deferred = []
            failure_payload = {"status": status, "p2_failures": failures, "p4_deferred": deferred}
        _atomic_write(run_dir / "report.json", _canonical(report))
        _atomic_write(run_dir / "failures.json", _canonical(failure_payload))
        _atomic_write(run_dir / "summary.txt", _summary(status, failures, deferred).encode())
        return exit_code, run_dir
    finally:
        os.umask(old_umask)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--e2e", action="store_true", help="remains fail-closed during M1-P2")
    args = parser.parse_args()
    try:
        exit_code, run_dir = run_evidence(args.output_dir, e2e=args.e2e)
    except Exception as exc:
        print(f"evidence setup failed: {type(exc).__name__}")
        return EXIT_INTERNAL
    print(run_dir)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
