"""Read-only, fail-closed DOC-21 M1-P2 target capability report."""

from __future__ import annotations

import grp
import hashlib
import importlib
import json
import platform
import pwd
import re
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
EXPECTED_ARCH = "loongarch64"
EXPECTED_OS_ID = "kylin"
EXPECTED_OS_VERSION = "V11"
EXPECTED_KERNEL = "6.6.0-32.7.v2505.ky11.loongarch64"
EXPECTED_GLIBC = "2.38"
EXPECTED_KYLIN_PACKAGE = "kylin-release-11-01.6.p246.ky11.loongarch64"
EXPECTED_RUNC_PACKAGE = "runc-1.1.12-1.p03.ky11.loongarch64"
EXPECTED_RUNC_VERSION = "1.1.12"
RUNC_PATH = "/usr/bin/runc"
RPM_PATH = "/usr/bin/rpm"
GETCONF_PATH = "/usr/bin/getconf"
CC_PATH = "/usr/bin/cc"
SYSCALL_PROBE_PARENT = Path("/var/tmp")
REQUIRED_CONTROLLERS = ("cpu", "cpuacct", "memory", "pids", "freezer", "devices")
REQUIRED_IMPORTS = ("pydantic_core", "jiter", "yaml")
REQUIRED_NAMESPACES = ("ipc", "mnt", "net", "pid", "user", "uts")
FORBIDDEN_GROUPS = frozenset({"wheel", "docker", "containerd"})


@dataclass(frozen=True)
class CapabilityCheck:
    name: str
    passed: bool
    evidence_code: str
    observed: Any = None


@dataclass(frozen=True)
class CapabilityReport:
    schema_version: int
    target_fingerprint: str
    target: dict[str, Any]
    runc_version: str
    cgroup_mode: str
    controllers: tuple[str, ...]
    cgroup_hierarchies: dict[str, Any]
    identity: dict[str, Any]
    import_smoke: dict[str, Any]
    checks: tuple[CapabilityCheck, ...]
    ready: bool
    verdict: str
    p2_ready: bool
    p4_stop_points: dict[str, str]
    e2e_requested: bool
    e2e_status: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read_key_values(path: Path) -> dict[str, str]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    result: dict[str, str] = {}
    for line in lines:
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            result[key] = value.strip().strip('"')
    return result


def _fixed_command(argv: list[str]) -> tuple[int | None, str]:
    if not argv[0].startswith("/") or not Path(argv[0]).is_file():
        return None, ""
    try:
        result = subprocess.run(
            argv,
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
            shell=False,
            env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "LC_ALL": "C"},
        )
    except (OSError, subprocess.SubprocessError):
        return None, ""
    return result.returncode, f"{result.stdout}\n{result.stderr}".strip()


def _package_identity(name: str) -> str:
    rc, output = _fixed_command([RPM_PATH, "-q", name])
    return output.splitlines()[0].strip() if rc == 0 and output else ""


def _glibc_version() -> str:
    rc, output = _fixed_command([GETCONF_PATH, "GNU_LIBC_VERSION"])
    match = re.fullmatch(r"glibc\s+([0-9]+\.[0-9]+)", output) if rc == 0 else None
    return match.group(1) if match else ""


def _runc_inventory() -> tuple[str, str, str]:
    rc, output = _fixed_command([RUNC_PATH, "--version"])
    match = re.search(r"\brunc version\s+v?([0-9]+(?:\.[0-9]+){2})\b", output)
    version = match.group(1) if rc == 0 and match else ""
    return RUNC_PATH if Path(RUNC_PATH).is_file() else "", version, _package_identity("runc")


_SYSCALL_PROBE_SOURCE = r"""
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/openat2.h>
#include <linux/stat.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

#if !defined(SYS_openat2) || !defined(SYS_statx) || !defined(SYS_renameat2)
#error required syscall constants are unavailable for this target ABI
#endif

static int put(int d, const char *name, const char *data) {
    int f = openat(d, name, O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0600);
    if (f < 0) return -1;
    ssize_t n = write(f, data, strlen(data));
    int saved = errno;
    close(f);
    errno = saved;
    return n == (ssize_t)strlen(data) ? 0 : -1;
}

static int first(int d, const char *name) {
    char c = 0;
    int f = openat(d, name, O_RDONLY | O_CLOEXEC);
    if (f < 0) return -1;
    ssize_t n = read(f, &c, 1);
    close(f);
    return n == 1 ? (unsigned char)c : -1;
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    int d = open(argv[1], O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (d < 0 || put(d, "input", "I") != 0) return 2;
    int failed = 0;
    struct open_how how = {
        .flags = O_RDONLY | O_CLOEXEC,
        .resolve = RESOLVE_BENEATH | RESOLVE_NO_MAGICLINKS |
                   RESOLVE_NO_SYMLINKS | RESOLVE_NO_XDEV,
    };
    int f = syscall(SYS_openat2, d, "input", &how, sizeof(how));
    printf("openat2=%s\n", f >= 0 ? "PASS" : "FAIL");
    if (f >= 0) close(f); else failed++;

    struct statx sx;
    memset(&sx, 0, sizeof(sx));
    int sr = syscall(SYS_statx, d, "input", AT_SYMLINK_NOFOLLOW,
                     STATX_BASIC_STATS | STATX_MNT_ID, &sx);
    int stat_ok = sr == 0 && (sx.stx_mask & STATX_MNT_ID) && sx.stx_mnt_id > 0;
    printf("statx_mnt_id=%s\n", stat_ok ? "PASS" : "FAIL");
    if (!stat_ok) failed++;

    if (put(d, "nr-source", "S") != 0 || put(d, "nr-target", "T") != 0) return 2;
    errno = 0;
    int nr = syscall(SYS_renameat2, d, "nr-source", d, "nr-target", RENAME_NOREPLACE);
    int nr_ok = nr == -1 && errno == EEXIST && first(d, "nr-source") == 'S' &&
                first(d, "nr-target") == 'T';
    printf("renameat2_noreplace=%s\n", nr_ok ? "PASS" : "FAIL");
    if (!nr_ok) failed++;

    if (put(d, "ex-a", "A") != 0 || put(d, "ex-b", "B") != 0) return 2;
    int ex = syscall(SYS_renameat2, d, "ex-a", d, "ex-b", RENAME_EXCHANGE);
    int ex_ok = ex == 0 && first(d, "ex-a") == 'B' && first(d, "ex-b") == 'A';
    printf("renameat2_exchange=%s\n", ex_ok ? "PASS" : "FAIL");
    if (!ex_ok) failed++;
    close(d);
    return failed ? 1 : 0;
}
"""


def _syscall_probe() -> tuple[dict[str, str], bool]:
    names = ("openat2", "statx_mnt_id", "renameat2_noreplace", "renameat2_exchange")
    evidence = {name: "NOT_RUN" for name in names}
    if not Path(CC_PATH).is_file():
        return {**evidence, "probe_status": "COMPILER_MISSING"}, False
    try:
        parent = SYSCALL_PROBE_PARENT
        if parent.resolve(strict=True) != parent or not parent.is_dir():
            return {**evidence, "probe_status": "FIXED_PARENT_INVALID"}, False
        if _filesystem_for_path(parent) != "xfs":
            return {**evidence, "probe_status": "FIXED_PARENT_NOT_XFS"}, False
    except OSError:
        return {**evidence, "probe_status": "FIXED_PARENT_UNAVAILABLE"}, False
    try:
        with tempfile.TemporaryDirectory(
            prefix="opsagent-doc21-p2-", dir=parent
        ) as temporary:
            root = Path(temporary)
            source, binary = root / "probe.c", root / "probe"
            source.write_text(_SYSCALL_PROBE_SOURCE, encoding="utf-8")
            compile_rc, compile_output = _fixed_command(
                [CC_PATH, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(binary)]
            )
            if compile_rc != 0:
                return {**evidence, "probe_status": "COMPILE_FAILED", "compiler_output": compile_output[-512:]}, False
            run_rc, output = _fixed_command([str(binary), str(root)])
            for line in output.splitlines():
                key, separator, value = line.partition("=")
                if separator and key in evidence and value in {"PASS", "FAIL"}:
                    evidence[key] = value
            passed = run_rc == 0 and all(evidence[name] == "PASS" for name in names)
            evidence["probe_status"] = "PASS" if passed else "FAILED"
            return evidence, passed
    except OSError as exc:
        return {**evidence, "probe_status": f"OS_ERROR_{type(exc).__name__}"}, False


def _filesystem_for_path(path: Path) -> str:
    try:
        lines = Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    resolved = str(path.resolve())
    candidates: list[tuple[int, str]] = []
    for line in lines:
        left, separator, right = line.partition(" - ")
        left_fields, right_fields = left.split(), right.split()
        if not separator or len(left_fields) < 5 or not right_fields:
            continue
        mountpoint = left_fields[4].replace("\\040", " ")
        if resolved == mountpoint or resolved.startswith(mountpoint.rstrip("/") + "/"):
            candidates.append((len(mountpoint), right_fields[0]))
    return max(candidates, default=(0, ""))[1]


def _root_filesystem() -> str:
    return _filesystem_for_path(Path("/"))


def _cgroup_inventory(
    proc_cgroups: Path = Path("/proc/cgroups"),
    mountinfo: Path = Path("/proc/self/mountinfo"),
    v2_controllers: Path = Path("/sys/fs/cgroup/cgroup.controllers"),
    self_cgroup: Path = Path("/proc/self/cgroup"),
) -> tuple[str, tuple[str, ...], dict[str, Any]]:
    if v2_controllers.is_file():
        controllers = tuple(sorted(v2_controllers.read_text().split()))
        return "v2", controllers, {}
    try:
        cgroup_lines = proc_cgroups.read_text(encoding="ascii").splitlines()
        mount_lines = mountinfo.read_text(encoding="utf-8").splitlines()
        self_lines = self_cgroup.read_text(encoding="utf-8").splitlines()
    except OSError:
        return "unknown", (), {}

    proc: dict[str, dict[str, Any]] = {}
    for line in cgroup_lines:
        fields = line.split()
        if len(fields) == 4 and not line.startswith("#"):
            proc[fields[0]] = {"hierarchy_id": int(fields[1]), "enabled": fields[3] == "1"}

    mounts: list[dict[str, Any]] = []
    for line in mount_lines:
        left, separator, right = line.partition(" - ")
        left_fields, right_fields = left.split(), right.split()
        if not separator or len(left_fields) < 6 or len(right_fields) < 3 or right_fields[0] != "cgroup":
            continue
        mount_options = set(left_fields[5].split(","))
        super_options = set(right_fields[2].split(","))
        mounts.append(
            {
                "mount_id": int(left_fields[0]),
                "mountpoint": left_fields[4].replace("\\040", " "),
                "read_only": "rw" not in mount_options or "rw" not in super_options,
                "controllers": sorted(set(proc).intersection(super_options)),
            }
        )

    memberships: dict[str, list[dict[str, Any]]] = {}
    for line in self_lines:
        fields = line.split(":", 2)
        if len(fields) != 3 or not fields[0].isdigit():
            continue
        for controller in fields[1].split(","):
            memberships.setdefault(controller, []).append(
                {"hierarchy_id": int(fields[0]), "path": fields[2]}
            )

    evidence: dict[str, Any] = {}
    for controller in REQUIRED_CONTROLLERS:
        matching = [mount for mount in mounts if controller in mount["controllers"]]
        entry = proc.get(controller, {"hierarchy_id": 0, "enabled": False})
        evidence[controller] = {
            **entry,
            "mounts": matching,
            "self_membership": memberships.get(controller, []),
            "unambiguous_writable_mount": (
                len(matching) == 1
                and not matching[0]["read_only"]
                and len(memberships.get(controller, [])) == 1
                and memberships[controller][0]["hierarchy_id"] == entry["hierarchy_id"]
            ),
        }
    return "v1", tuple(sorted(name for name, item in proc.items() if item["enabled"])), evidence


def _parse_subid_blocks(path: Path, name: str) -> tuple[tuple[int, int], ...]:
    try:
        lines = path.read_text(encoding="ascii").splitlines()
    except OSError:
        return ()
    blocks: list[tuple[int, int]] = []
    for line in lines:
        fields = line.split(":")
        if len(fields) != 3 or fields[0] != name:
            continue
        try:
            start, count = int(fields[1]), int(fields[2])
        except ValueError:
            return ()
        if start < 0 or count <= 0:
            return ()
        blocks.append((start, count))
    return tuple(sorted(blocks))


def _has_two_nonoverlapping_blocks(blocks: tuple[tuple[int, int], ...]) -> bool:
    eligible = [(start, count) for start, count in blocks if count >= 65536]
    return any(
        first_start + first_count <= second_start or second_start + second_count <= first_start
        for index, (first_start, first_count) in enumerate(eligible)
        for second_start, second_count in eligible[index + 1 :]
    )


def _identity_dry_run(name: str) -> tuple[dict[str, Any], list[CapabilityCheck]]:
    try:
        account = pwd.getpwnam(name)
    except KeyError:
        identity = {
            "name": name,
            "exists": False,
            "uid": None,
            "gid": None,
            "groups": [],
            "dry_run": "BLOCKED_ACCOUNT_MISSING_NO_CREATE_ATTEMPTED",
        }
        return identity, [CapabilityCheck("identity.exists", False, "OPSAGENT_ACCOUNT_MISSING_NO_CREATE")]

    group_names = sorted(
        item.gr_name for item in grp.getgrall()
        if account.pw_name in item.gr_mem or item.gr_gid == account.pw_gid
    )
    forbidden = sorted(FORBIDDEN_GROUPS.intersection(group_names))
    subuid_blocks = _parse_subid_blocks(Path("/etc/subuid"), name)
    subgid_blocks = _parse_subid_blocks(Path("/etc/subgid"), name)
    uid_blocks_ok = _has_two_nonoverlapping_blocks(subuid_blocks)
    gid_blocks_ok = _has_two_nonoverlapping_blocks(subgid_blocks)
    identity = {
        "name": account.pw_name,
        "exists": True,
        "uid": account.pw_uid,
        "gid": account.pw_gid,
        "home": account.pw_dir,
        "shell": account.pw_shell,
        "groups": group_names,
        "forbidden_groups": forbidden,
        "subuid_blocks": subuid_blocks,
        "subgid_blocks": subgid_blocks,
        "dry_run": "PASS" if uid_blocks_ok and gid_blocks_ok and not forbidden else "BLOCKED",
    }
    checks = [
        CapabilityCheck("identity.exists", True, "OPSAGENT_ACCOUNT_FOUND", account.pw_uid),
        CapabilityCheck("identity.non_root", account.pw_uid != 0 and account.pw_gid != 0, "IDENTITY_NON_ROOT" if account.pw_uid != 0 and account.pw_gid != 0 else "IDENTITY_IS_ROOT"),
        CapabilityCheck("identity.forbidden_groups", not forbidden, "NO_FORBIDDEN_GROUPS" if not forbidden else "FORBIDDEN_GROUP_MEMBERSHIP", forbidden),
        CapabilityCheck("identity.subuid_blocks", uid_blocks_ok, "TWO_SUBUID_BLOCKS_OK" if uid_blocks_ok else "SUBUID_BLOCKS_INSUFFICIENT_OR_OVERLAP", subuid_blocks),
        CapabilityCheck("identity.subgid_blocks", gid_blocks_ok, "TWO_SUBGID_BLOCKS_OK" if gid_blocks_ok else "SUBGID_BLOCKS_INSUFFICIENT_OR_OVERLAP", subgid_blocks),
    ]
    return identity, checks


def _import_smoke() -> tuple[dict[str, Any], bool]:
    evidence: dict[str, Any] = {}
    passed = True
    for name in REQUIRED_IMPORTS:
        try:
            module = importlib.import_module(name)
        except Exception as exc:  # report target import/linker failures without hiding type
            evidence[name] = {"passed": False, "error_type": type(exc).__name__}
            passed = False
        else:
            evidence[name] = {"passed": True, "version": str(getattr(module, "__version__", ""))}
    return evidence, passed


def _fingerprint(target: dict[str, Any], cgroup: dict[str, Any]) -> str:
    payload = json.dumps({"target": target, "cgroup": cgroup}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def probe_capabilities(config: object | None = None, *, e2e: bool = False) -> CapabilityReport:
    """Collect P2 evidence without changing accounts, mounts, cgroups, or runtime state."""
    del config
    release = _read_key_values(Path("/etc/os-release"))
    arch, kernel = platform.machine(), platform.release()
    root_filesystem = _root_filesystem()
    glibc_version = _glibc_version()
    kylin_package = _package_identity("kylin-release")
    runc_path, runc_version, runc_package = _runc_inventory()
    cgroup_mode, controllers, hierarchies = _cgroup_inventory()
    identity, identity_checks = _identity_dry_run("opsagent")
    import_smoke, imports_ok = _import_smoke()
    syscall_evidence, syscalls_ok = _syscall_probe()
    target = {
        "arch": arch,
        "kernel": kernel,
        "os_id": release.get("ID", ""),
        "os_version_id": release.get("VERSION_ID", ""),
        "root_filesystem": root_filesystem,
        "glibc_version": glibc_version,
        "kylin_release_package": kylin_package,
        "runc_path": runc_path,
        "runc_package": runc_package,
    }
    cgroup_ok = cgroup_mode == "v1" and all(
        controller in controllers
        and hierarchies.get(controller, {}).get("enabled")
        and hierarchies.get(controller, {}).get("hierarchy_id", 0) > 0
        and hierarchies.get(controller, {}).get("unambiguous_writable_mount")
        for controller in REQUIRED_CONTROLLERS
    )
    namespaces_missing = [name for name in REQUIRED_NAMESPACES if not Path("/proc/self/ns", name).exists()]
    p2_checks = [
        CapabilityCheck("target.arch", arch == EXPECTED_ARCH, "ARCH_MATCH" if arch == EXPECTED_ARCH else "ARCH_MISMATCH", arch),
        CapabilityCheck("target.os", release.get("ID") == EXPECTED_OS_ID and release.get("VERSION_ID") == EXPECTED_OS_VERSION, "OS_RELEASE_MATCH" if release.get("ID") == EXPECTED_OS_ID and release.get("VERSION_ID") == EXPECTED_OS_VERSION else "OS_RELEASE_MISMATCH", release),
        CapabilityCheck("target.kylin_package", kylin_package == EXPECTED_KYLIN_PACKAGE, "KYLIN_PACKAGE_MATCH" if kylin_package == EXPECTED_KYLIN_PACKAGE else "KYLIN_PACKAGE_MISMATCH", kylin_package),
        CapabilityCheck("target.kernel", kernel == EXPECTED_KERNEL, "KERNEL_MATCH" if kernel == EXPECTED_KERNEL else "KERNEL_MISMATCH", kernel),
        CapabilityCheck("target.glibc", glibc_version == EXPECTED_GLIBC, "GLIBC_MATCH" if glibc_version == EXPECTED_GLIBC else "GLIBC_MISMATCH", glibc_version),
        CapabilityCheck("target.root_filesystem", root_filesystem == "xfs", "ROOT_XFS" if root_filesystem == "xfs" else "ROOT_FILESYSTEM_MISMATCH", root_filesystem),
        CapabilityCheck("python.version", sys.version_info >= (3, 11), "PYTHON_VERSION_OK" if sys.version_info >= (3, 11) else "PYTHON_VERSION_TOO_OLD", platform.python_version()),
        CapabilityCheck("python.native_imports", imports_ok, "REQUIRED_IMPORTS_OK" if imports_ok else "REQUIRED_IMPORTS_FAILED", import_smoke),
        CapabilityCheck("runtime.runc_path", runc_path == RUNC_PATH, "RUNC_PATH_MATCH" if runc_path == RUNC_PATH else "RUNC_PATH_MISSING", runc_path),
        CapabilityCheck("runtime.runc_version", runc_version == EXPECTED_RUNC_VERSION, "RUNC_VERSION_MATCH" if runc_version == EXPECTED_RUNC_VERSION else "RUNC_VERSION_MISMATCH", runc_version),
        CapabilityCheck("runtime.runc_package", runc_package == EXPECTED_RUNC_PACKAGE, "RUNC_PACKAGE_MATCH" if runc_package == EXPECTED_RUNC_PACKAGE else "RUNC_PACKAGE_MISMATCH", runc_package),
        CapabilityCheck("cgroup.v1_hierarchies", cgroup_ok, "CGROUP_V1_HIERARCHIES_READY" if cgroup_ok else "CGROUP_V1_HIERARCHIES_INVALID", hierarchies),
        CapabilityCheck("kernel.namespaces", not namespaces_missing, "NAMESPACES_PRESENT" if not namespaces_missing else "NAMESPACES_MISSING", namespaces_missing),
        CapabilityCheck("filesystem.syscalls", syscalls_ok, "SYSCALL_PROBE_PASS" if syscalls_ok else "SYSCALL_PROBE_FAILED", syscall_evidence),
        *identity_checks,
    ]
    p4_checks = [
        CapabilityCheck("runtime.seccomp", False, "VENDOR_RUNC_SECCOMP_DEFERRED_TO_M1_P4"),
        CapabilityCheck("runtime.e2e", False, "DEFERRED_TO_M1_P4" if not e2e else "NOT_IMPLEMENTED_AT_M1_P2"),
    ]
    p2_ready = all(check.passed for check in p2_checks)
    ready = p2_ready and not e2e
    return CapabilityReport(
        schema_version=SCHEMA_VERSION,
        target_fingerprint=_fingerprint(target, hierarchies),
        target=target,
        runc_version=runc_version,
        cgroup_mode=cgroup_mode,
        controllers=controllers,
        cgroup_hierarchies=hierarchies,
        identity=identity,
        import_smoke=import_smoke,
        checks=tuple((*p2_checks, *p4_checks)),
        ready=ready,
        verdict="PASS" if ready else "BLOCKED",
        p2_ready=p2_ready,
        p4_stop_points={check.name: check.evidence_code for check in p4_checks},
        e2e_requested=e2e,
        e2e_status="NOT_IMPLEMENTED_AT_M1_P2" if e2e else "DEFERRED_TO_M1_P4",
    )
