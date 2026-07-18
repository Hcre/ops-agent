from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from sandbox.probe import CapabilityCheck, CapabilityReport
from scripts import run_doc21_m1_p2_evidence as evidence


def _report(*, ready: bool, e2e: bool = False) -> CapabilityReport:
    p2 = CapabilityCheck("target.arch", ready, "ARCH_MATCH" if ready else "ARCH_MISMATCH", "loongarch64" if ready else "x86_64")
    p4 = CapabilityCheck("runtime.seccomp", False, "VENDOR_RUNC_SECCOMP_DEFERRED_TO_M1_P4")
    return CapabilityReport(
        schema_version=1,
        target_fingerprint="a" * 64,
        target={},
        runc_version="1.1.12",
        cgroup_mode="v1",
        controllers=(),
        cgroup_hierarchies={},
        identity={},
        import_smoke={},
        checks=(p2, p4),
        ready=ready and not e2e,
        verdict="PASS" if ready and not e2e else "BLOCKED",
        p2_ready=ready,
        p4_stop_points={"runtime.seccomp": p4.evidence_code},
        e2e_requested=e2e,
        e2e_status="NOT_IMPLEMENTED_AT_M1_P2" if e2e else "DEFERRED_TO_M1_P4",
    )


def _load(run_dir: Path, name: str):
    return json.loads((run_dir / name).read_text())


def test_pass_bundle_separates_p4_deferred(tmp_path) -> None:
    code, run_dir = evidence.run_evidence(tmp_path / "evidence", e2e=False, probe_fn=lambda *_args, **_kwargs: _report(ready=True))
    failures = _load(run_dir, "failures.json")
    assert code == evidence.EXIT_PASS
    assert failures["p2_failures"] == []
    assert failures["p4_deferred"][0]["name"] == "runtime.seccomp"


def test_blocked_bundle_lists_name_code_and_observed(tmp_path) -> None:
    code, run_dir = evidence.run_evidence(tmp_path / "evidence", e2e=False, probe_fn=lambda *_args, **_kwargs: _report(ready=False))
    failure = _load(run_dir, "failures.json")["p2_failures"][0]
    assert code == evidence.EXIT_BLOCKED
    assert failure == {"name": "target.arch", "evidence_code": "ARCH_MISMATCH", "observed": "x86_64"}


def test_internal_error_has_distinct_exit_and_redacted_type(tmp_path) -> None:
    def broken(*_args, **_kwargs):
        raise RuntimeError("secret command output")

    code, run_dir = evidence.run_evidence(tmp_path / "evidence", e2e=False, probe_fn=broken)
    assert code == evidence.EXIT_INTERNAL
    assert _load(run_dir, "report.json") == {"status": "INTERNAL_ERROR", "error_type": "RuntimeError"}
    assert "secret command output" not in (run_dir / "summary.txt").read_text()


def test_e2e_is_blocked_even_when_p2_is_ready(tmp_path) -> None:
    def probe_fn(*_args, **kwargs):
        assert kwargs["e2e"] is True
        return _report(ready=True, e2e=True)

    code, _ = evidence.run_evidence(tmp_path / "evidence", e2e=True, probe_fn=probe_fn)
    assert code == evidence.EXIT_BLOCKED


def test_run_is_unique_does_not_overwrite_and_files_are_private(tmp_path) -> None:
    root = tmp_path / "evidence"
    first_code, first = evidence.run_evidence(root, e2e=False, probe_fn=lambda *_a, **_k: _report(ready=True))
    second_code, second = evidence.run_evidence(root, e2e=False, probe_fn=lambda *_a, **_k: _report(ready=True))
    assert first_code == second_code == 0
    assert first != second
    assert stat.S_IMODE(first.stat().st_mode) == 0o700
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in first.iterdir())


def test_symlink_output_is_rejected(tmp_path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        evidence.run_evidence(link, e2e=False, probe_fn=lambda *_a, **_k: _report(ready=True))


def test_atomic_write_refuses_existing_destination(tmp_path) -> None:
    destination = tmp_path / "report.json"
    destination.write_text("original")
    with pytest.raises(FileExistsError):
        evidence._atomic_write(destination, b"replacement")
    assert destination.read_text() == "original"
