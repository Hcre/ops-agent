from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from sandbox import probe


def test_cgroup_v1_requires_actual_unambiguous_writable_mounts(tmp_path) -> None:
    proc = tmp_path / "cgroups"
    mounts = tmp_path / "mountinfo"
    v2 = tmp_path / "no-v2"
    self_cgroup = tmp_path / "self-cgroup"
    proc.write_text(
        "#subsys_name hierarchy num_cgroups enabled\n"
        "cpu 2 1 1\ncpuacct 2 1 1\nmemory 3 1 1\npids 4 1 1\n"
        "freezer 5 1 1\ndevices 6 1 1\n"
    )
    mounts.write_text(
        "20 1 0:20 / /sys/fs/cgroup/cpu rw - cgroup cgroup rw,cpu,cpuacct\n"
        "21 1 0:21 / /sys/fs/cgroup/memory rw - cgroup cgroup rw,memory\n"
        "22 1 0:22 / /sys/fs/cgroup/pids rw - cgroup cgroup rw,pids\n"
        "23 1 0:23 / /sys/fs/cgroup/freezer rw - cgroup cgroup rw,freezer\n"
        "24 1 0:24 / /sys/fs/cgroup/devices ro - cgroup cgroup rw,devices\n"
    )
    self_cgroup.write_text(
        "2:cpu,cpuacct:/\n3:memory:/\n4:pids:/\n5:freezer:/\n6:devices:/\n"
    )

    mode, controllers, evidence = probe._cgroup_inventory(proc, mounts, v2, self_cgroup)

    assert mode == "v1"
    assert set(probe.REQUIRED_CONTROLLERS).issubset(controllers)
    assert evidence["cpu"]["hierarchy_id"] == 2
    assert evidence["cpu"]["mounts"][0]["mountpoint"] == "/sys/fs/cgroup/cpu"
    assert evidence["devices"]["unambiguous_writable_mount"] is False


def test_cgroup_duplicate_controller_mount_is_ambiguous(tmp_path) -> None:
    proc = tmp_path / "cgroups"
    mounts = tmp_path / "mountinfo"
    self_cgroup = tmp_path / "self-cgroup"
    proc.write_text("cpu 2 1 1\n")
    mounts.write_text(
        "20 1 0:20 / /a rw - cgroup cgroup rw,cpu\n"
        "21 1 0:21 / /b rw - cgroup cgroup rw,cpu\n"
    )
    self_cgroup.write_text("2:cpu:/\n")
    _, _, evidence = probe._cgroup_inventory(
        proc, mounts, tmp_path / "v2", self_cgroup
    )
    assert evidence["cpu"]["unambiguous_writable_mount"] is False
    assert len(evidence["cpu"]["mounts"]) == 2


def test_import_smoke_reports_real_import_failure(monkeypatch) -> None:
    def import_module(name: str):
        if name == "jiter":
            raise ImportError("link failure")
        return SimpleNamespace(__version__="1")

    monkeypatch.setattr(probe.importlib, "import_module", import_module)
    evidence, passed = probe._import_smoke()
    assert passed is False
    assert evidence["jiter"] == {"passed": False, "error_type": "ImportError"}


def test_syscall_probe_refuses_non_xfs_fixed_parent(monkeypatch) -> None:
    monkeypatch.setattr(probe.Path, "is_file", lambda _self: True)
    monkeypatch.setattr(probe, "_filesystem_for_path", lambda _path: "tmpfs")
    evidence, passed = probe._syscall_probe()
    assert passed is False
    assert evidence["probe_status"] == "FIXED_PARENT_NOT_XFS"


def test_fragmented_subid_capacity_cannot_false_pass() -> None:
    fragmented = ((100000, 40000), (200000, 40000), (300000, 52000))
    overlapping = ((100000, 65536), (120000, 65536))
    valid = ((100000, 65536), (200000, 65536))
    assert probe._has_two_nonoverlapping_blocks(fragmented) is False
    assert probe._has_two_nonoverlapping_blocks(overlapping) is False
    assert probe._has_two_nonoverlapping_blocks(valid) is True


def test_identity_dry_run_missing_account_never_creates(monkeypatch) -> None:
    def missing(_name: str):
        raise KeyError

    monkeypatch.setattr(probe.pwd, "getpwnam", missing)
    identity, checks = probe._identity_dry_run("opsagent")
    assert identity["dry_run"] == "BLOCKED_ACCOUNT_MISSING_NO_CREATE_ATTEMPTED"
    assert checks[0].evidence_code == "OPSAGENT_ACCOUNT_MISSING_NO_CREATE"


def _mock_p2_success(monkeypatch) -> None:
    hierarchy = {
        name: {
            "hierarchy_id": index + 1,
            "enabled": True,
            "mounts": [{"read_only": False}],
            "unambiguous_writable_mount": True,
        }
        for index, name in enumerate(probe.REQUIRED_CONTROLLERS)
    }
    monkeypatch.setattr(probe.platform, "machine", lambda: probe.EXPECTED_ARCH)
    monkeypatch.setattr(probe.platform, "release", lambda: probe.EXPECTED_KERNEL)
    monkeypatch.setattr(probe, "_read_key_values", lambda _path: {"ID": "kylin", "VERSION_ID": "V11"})
    monkeypatch.setattr(probe, "_root_filesystem", lambda: "xfs")
    monkeypatch.setattr(probe, "_glibc_version", lambda: probe.EXPECTED_GLIBC)
    monkeypatch.setattr(probe, "_package_identity", lambda _name: probe.EXPECTED_KYLIN_PACKAGE)
    monkeypatch.setattr(probe, "_runc_inventory", lambda: (probe.RUNC_PATH, probe.EXPECTED_RUNC_VERSION, probe.EXPECTED_RUNC_PACKAGE))
    monkeypatch.setattr(probe, "_cgroup_inventory", lambda: ("v1", probe.REQUIRED_CONTROLLERS, hierarchy))
    monkeypatch.setattr(probe, "_import_smoke", lambda: ({name: {"passed": True} for name in probe.REQUIRED_IMPORTS}, True))
    monkeypatch.setattr(
        probe,
        "_syscall_probe",
        lambda: (
            {
                "openat2": "PASS",
                "statx_mnt_id": "PASS",
                "renameat2_noreplace": "PASS",
                "renameat2_exchange": "PASS",
                "probe_status": "PASS",
            },
            True,
        ),
    )
    monkeypatch.setattr(probe, "REQUIRED_NAMESPACES", ())
    monkeypatch.setattr(
        probe,
        "_identity_dry_run",
        lambda _name: ({"exists": True}, [probe.CapabilityCheck("identity", True, "OK")]),
    )



def test_all_p2_checks_pass_is_reachable_while_p4_remains_deferred(monkeypatch) -> None:
    _mock_p2_success(monkeypatch)
    report = probe.probe_capabilities(e2e=False)
    checks = {check.name: check for check in report.checks}
    assert report.p2_ready is True
    assert report.ready is True
    assert report.verdict == "PASS"
    assert checks["filesystem.syscalls"].evidence_code == "SYSCALL_PROBE_PASS"
    assert checks["runtime.seccomp"].evidence_code == "VENDOR_RUNC_SECCOMP_DEFERRED_TO_M1_P4"
    assert report.p4_stop_points["runtime.e2e"] == "DEFERRED_TO_M1_P4"
    assert json.loads(json.dumps(report.to_dict()))["schema_version"] == 1


def test_e2e_request_at_p2_remains_fail_closed(monkeypatch) -> None:
    _mock_p2_success(monkeypatch)
    report = probe.probe_capabilities(e2e=True)
    assert report.p2_ready is True
    assert report.ready is False
    assert report.verdict == "BLOCKED"
    assert report.p4_stop_points["runtime.e2e"] == "NOT_IMPLEMENTED_AT_M1_P2"


@pytest.mark.parametrize(
    "failed_name",
    ("openat2", "statx_mnt_id", "renameat2_noreplace", "renameat2_exchange"),
)
def test_each_syscall_failure_blocks_p2(monkeypatch, failed_name: str) -> None:
    _mock_p2_success(monkeypatch)
    evidence = {
        "openat2": "PASS",
        "statx_mnt_id": "PASS",
        "renameat2_noreplace": "PASS",
        "renameat2_exchange": "PASS",
        "probe_status": "FAILED",
    }
    evidence[failed_name] = "FAIL"
    monkeypatch.setattr(probe, "_syscall_probe", lambda: (evidence, False))
    report = probe.probe_capabilities()
    assert report.p2_ready is False
    assert report.ready is False


@pytest.mark.parametrize("failed_component", ("imports", "identity", "cgroup"))
def test_key_p2_failure_cannot_false_pass(monkeypatch, failed_component: str) -> None:
    _mock_p2_success(monkeypatch)
    if failed_component == "imports":
        monkeypatch.setattr(probe, "_import_smoke", lambda: ({"jiter": {"passed": False}}, False))
    elif failed_component == "identity":
        monkeypatch.setattr(
            probe,
            "_identity_dry_run",
            lambda _name: ({"exists": False}, [probe.CapabilityCheck("identity", False, "MISSING")]),
        )
    else:
        monkeypatch.setattr(probe, "_cgroup_inventory", lambda: ("v1", (), {}))
    report = probe.probe_capabilities()
    assert report.p2_ready is False
    assert report.ready is False


def test_runc_inventory_never_uses_path_lookup(monkeypatch) -> None:
    calls: list[list[str]] = []

    def fixed(argv: list[str]):
        calls.append(argv)
        if argv == [probe.RUNC_PATH, "--version"]:
            return 0, "runc version 1.1.12"
        return 0, probe.EXPECTED_RUNC_PACKAGE

    monkeypatch.setattr(probe, "_fixed_command", fixed)
    monkeypatch.setattr(probe.Path, "is_file", lambda _self: True)
    assert probe._runc_inventory() == (
        probe.RUNC_PATH,
        probe.EXPECTED_RUNC_VERSION,
        probe.EXPECTED_RUNC_PACKAGE,
    )
    assert calls[0] == ["/usr/bin/runc", "--version"]
