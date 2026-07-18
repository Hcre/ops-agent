#!/usr/bin/env python3
"""Validate the frozen DOC-21 M0 execution-entry inventory."""

from __future__ import annotations

import ast
import json
import re
import sys
import tomllib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import yaml

PRODUCTION_DIRS = (
    "core",
    "tools",
    "security",
    "perception",
    "managers",
    "rollback",
    "teams",
)
HOOK_DIR = "hooks"
ROOT_FILES = ("main.py", "ops_agent_cli.py", "config.py")
EXCLUDED_DIRS = {
    ".git",
    ".agents",
    ".codex",
    ".venv",
    "skills",
    "tests",
    "scripts",
    "docs",
    "mydocs",
}
KINDS = {
    "process_exec",
    "tool_registration",
    "cli_entry",
    "hook_command",
    "plugin_discovery",
}
CLASSIFICATIONS = {
    "trusted_control_plane",
    "sandboxed_untrusted_action",
    "forbidden_host_execution",
}
PROCESS_APIS = {
    "subprocess.run",
    "subprocess.call",
    "subprocess.check_call",
    "subprocess.check_output",
    "subprocess.Popen",
    "asyncio.create_subprocess_exec",
    "asyncio.create_subprocess_shell",
    "os.system",
    "os.popen",
    "pty.spawn",
}
DENIED_APIS = {"asyncio.create_subprocess_shell", "os.system", "os.popen", "pty.spawn"}
HOOK_META = re.compile(r";|&&|\|\||\||\$\(|[<>]")


@dataclass(frozen=True)
class ExecutionEntry:
    entry_id: str
    api: str = ""
    tool_names: tuple[str, ...] = ()
    shell: bool | None | str = None


def _symbol(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> str:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return cur.name
    return "<module>"


def _aliases(tree: ast.Module) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for item in node.names:
                aliases[item.asname or item.name.split(".")[0]] = item.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            for item in node.names:
                aliases[item.asname or item.name] = f"{node.module}.{item.name}"
    return aliases


def _qualified(expr: ast.expr, aliases: dict[str, str]) -> str:
    if isinstance(expr, ast.Name):
        return aliases.get(expr.id, expr.id)
    if isinstance(expr, ast.Attribute):
        base = _qualified(expr.value, aliases)
        return f"{base}.{expr.attr}" if base else expr.attr
    return ""


def _python_files(repo_root: Path) -> list[Path]:
    files = [repo_root / name for name in ROOT_FILES]
    for directory in PRODUCTION_DIRS:
        files.extend((repo_root / directory).rglob("*.py"))
    return sorted({p for p in files if p.is_file()})


def _shell_argument(node: ast.Call) -> bool | None | str:
    if any(keyword.arg is None for keyword in node.keywords):
        return "dynamic"
    values = [keyword.value for keyword in node.keywords if keyword.arg == "shell"]
    if not values:
        return None
    value = values[-1]
    if isinstance(value, ast.Constant) and isinstance(value.value, bool):
        return value.value
    return "dynamic"


def scan_execution_entries(repo_root: Path) -> list[ExecutionEntry]:
    found: dict[str, ExecutionEntry] = {}
    for path in _python_files(repo_root):
        if path.is_symlink():
            raise ValueError(f"symlink forbidden: {path}")
        rel = path.relative_to(repo_root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        aliases = _aliases(tree)
        parents = {
            child: parent
            for parent in ast.walk(tree)
            for child in ast.iter_child_nodes(parent)
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == "_exec_direct"
            ):
                raise ValueError(f"denylisted product symbol: {rel}:_exec_direct")
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                api = _qualified(node.func, aliases)
                symbol = _symbol(node, parents)
                kind = (
                    "process_exec"
                    if api in PROCESS_APIS or api.startswith("os.exec")
                    else None
                )
                tool_name = None
                if api.endswith(".register"):
                    kind = "tool_registration"
                    if (
                        node.args
                        and isinstance(node.args[0], ast.Constant)
                        and isinstance(node.args[0].value, str)
                    ):
                        tool_name = node.args[0].value
                    else:
                        tool_name = "<dynamic>"
                elif api.endswith("load_plugins") or api.endswith("discover_plugins"):
                    kind = "plugin_discovery"
                if kind:
                    entry_id = f"{rel}:{symbol}:{kind}"
                    prior = found.get(entry_id)
                    if prior and prior.api != api and kind == "process_exec":
                        raise ValueError(
                            f"multiple execution APIs share entry_id: {entry_id}"
                        )
                    names = set(prior.tool_names if prior else ())
                    if tool_name:
                        names.add(tool_name)
                    shell = (
                        _shell_argument(node)
                        if api in {"subprocess.run", "subprocess.Popen"}
                        else None
                    )
                    if prior and kind == "process_exec" and prior.shell != shell:
                        raise ValueError(
                            f"inconsistent shell arguments share entry_id: {entry_id}"
                        )
                    found[entry_id] = ExecutionEntry(
                        entry_id, api, tuple(sorted(names)), shell
                    )
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for decorator in node.decorator_list:
                    if isinstance(decorator, ast.Call) and _qualified(
                        decorator.func, aliases
                    ).endswith("mcp.tool"):
                        entry_id = f"{rel}:{node.name}:tool_registration"
                        found[entry_id] = ExecutionEntry(
                            entry_id, "mcp.tool", (node.name,)
                        )

    config = json.loads((repo_root / ".hooks.json").read_text(encoding="utf-8"))
    referenced: set[str] = set()
    for group in config.get("hooks", {}).values():
        for item in group:
            command = item.get("command", "")
            if HOOK_META.search(command):
                raise ValueError(f"unsafe hook command: {command}")
            parts = command.split()
            if len(parts) != 2 or parts[0] not in {"python", "python3"}:
                raise ValueError(f"unresolved hook command: {command}")
            target = parts[1]
            target_path = (repo_root / target).resolve()
            if (
                repo_root.resolve() not in target_path.parents
                or not target_path.is_file()
            ):
                raise ValueError(f"missing or escaping hook: {target}")
            referenced.add(target)
            entry_id = f"{target}:<hook>:hook_command"
            found[entry_id] = ExecutionEntry(entry_id, "fixed_python_hook", shell=False)
    for hook in (repo_root / HOOK_DIR).rglob("*"):
        if (
            hook.is_file()
            and hook.suffix in {".py", ".sh"}
            and hook.relative_to(repo_root).as_posix() not in referenced
        ):
            raise ValueError(f"unclassified hook file: {hook.relative_to(repo_root)}")

    pyproject = tomllib.loads(
        (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    )
    for target in pyproject.get("project", {}).get("scripts", {}).values():
        module, symbol = target.split(":", 1)
        path = repo_root / f"{module.replace('.', '/')}.py"
        if not path.is_file():
            raise ValueError(f"unresolved CLI target: {target}")
        entry_id = f"{path.relative_to(repo_root).as_posix()}:{symbol}:cli_entry"
        found[entry_id] = ExecutionEntry(entry_id, "pyproject.script")
    return sorted(found.values(), key=lambda item: item.entry_id)


def validate_inventory(repo_root: Path, inventory_path: Path) -> list[str]:
    errors: list[str] = []
    try:
        data = yaml.safe_load(inventory_path.read_text(encoding="utf-8"))
        scanned = scan_execution_entries(repo_root)
    except Exception as exc:
        return [f"scan/parse failed: {exc}"]
    rows = data.get("entries", []) if isinstance(data, dict) else []
    required = {
        "entry_id",
        "module",
        "symbol",
        "kind",
        "owner",
        "classification",
        "argument_construction",
        "shell",
        "timeout",
        "credential_access",
        "reviewer",
        "expires_at",
    }
    ids: list[str] = []
    for row in rows:
        missing = required - set(row)
        errors.extend(f"{row.get('entry_id')}: missing {field}" for field in missing)
        entry_id = row.get("entry_id")
        ids.append(entry_id)
        if row.get("kind") not in KINDS:
            errors.append(f"invalid kind: {entry_id}")
        if row.get("classification") not in CLASSIFICATIONS:
            errors.append(f"invalid classification: {entry_id}")
        try:
            expiry = datetime.strptime(
                row.get("expires_at", ""), "%Y-%m-%dT%H:%M:%SZ"
            ).replace(tzinfo=timezone.utc)
            if expiry < datetime.now(timezone.utc):
                errors.append(f"expired: {entry_id}")
        except (TypeError, ValueError):
            errors.append(f"invalid expiry: {entry_id}")
    if len(ids) != len(set(ids)):
        errors.append("duplicate entry_id")
    actual = {entry.entry_id for entry in scanned}
    expected = set(ids)
    errors.extend(f"missing inventory: {item}" for item in sorted(actual - expected))
    errors.extend(f"stale inventory: {item}" for item in sorted(expected - actual))

    row_by_id = {row.get("entry_id"): row for row in rows}
    for entry in scanned:
        row = row_by_id.get(entry.entry_id, {})
        if entry.api in DENIED_APIS or entry.api.startswith("os.exec"):
            errors.append(f"denylisted host API: {entry.entry_id} ({entry.api})")
        if entry.api in {"subprocess.run", "subprocess.Popen"}:
            if entry.shell not in {True, False}:
                errors.append(f"explicit literal shell required: {entry.entry_id}")
            elif row.get("shell") is not entry.shell:
                errors.append(f"inventory shell mismatch: {entry.entry_id}")
        if entry.api == "fixed_python_hook" and row.get("shell") is not False:
            errors.append(f"Hook shell field must be false: {entry.entry_id}")
        if (
            "<dynamic>" in entry.tool_names
            and row.get("classification") == "sandboxed_untrusted_action"
        ):
            errors.append(f"unsafe dynamic registration: {entry.entry_id}")

    registry_names = {
        name
        for entry in scanned
        if entry.entry_id.startswith("tools/registry.py:")
        for name in entry.tool_names
        if name != "<dynamic>"
    }
    mcp_names = {
        name
        for entry in scanned
        if entry.entry_id.startswith("tools/mcp_server.py:")
        for name in entry.tool_names
    }
    exceptions = {
        name for row in rows for name in row.get("counterpart_exceptions", [])
    }
    missing_mcp = registry_names - mcp_names
    missing_registry = mcp_names - registry_names
    errors.extend(
        f"ToolRegistry-only registration: {name}"
        for name in sorted(missing_mcp - exceptions)
    )
    errors.extend(
        f"FastMCP-only registration: {name}"
        for name in sorted(missing_registry - exceptions)
    )
    return errors


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    if "--list" in sys.argv:
        print(
            "\n".join(
                f"{x.entry_id}\t{x.api}\t{','.join(x.tool_names)}"
                for x in scan_execution_entries(root)
            )
        )
    else:
        problems = validate_inventory(root, root / "security/execution_inventory.yaml")
        if problems:
            print("\n".join(problems), file=sys.stderr)
            raise SystemExit(1)
