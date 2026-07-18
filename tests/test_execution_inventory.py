from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml
import pytest

from scripts.check_execution_inventory import scan_execution_entries, validate_inventory


def test_inventory_matches_scan():
    root = Path(__file__).resolve().parents[1]
    assert scan_execution_entries(root)
    assert validate_inventory(root, root / "security/execution_inventory.yaml") == []


def _repo(tmp_path: Path, source: str, hooks: str = '{"hooks": {}}') -> Path:
    (tmp_path / "tools").mkdir()
    (tmp_path / "hooks").mkdir()
    (tmp_path / "tools" / "sample.py").write_text(source)
    (tmp_path / ".hooks.json").write_text(hooks)
    (tmp_path / "pyproject.toml").write_text("[project.scripts]\n")
    return tmp_path


def _row(entry_id: str, *, expires_at: str = "9999-12-31T23:59:59Z") -> dict:
    module, symbol, kind = entry_id.split(":")
    return {
        "entry_id": entry_id,
        "module": module,
        "symbol": symbol,
        "kind": kind,
        "owner": "test",
        "classification": "trusted_control_plane",
        "argument_construction": "test",
        "shell": False,
        "timeout": "bounded",
        "credential_access": "none",
        "reviewer": "test",
        "expires_at": expires_at,
    }


def _inventory(repo: Path, rows: list[dict]) -> Path:
    path = repo / "inventory.yaml"
    path.write_text(yaml.safe_dump({"entries": rows}))
    return path


def test_alias_from_import_and_multiline_are_resolved(tmp_path):
    repo = _repo(
        tmp_path,
        "import subprocess as sp\nfrom asyncio import create_subprocess_exec as cse\n\ndef a():\n return sp.Popen(\n  ['x'], shell=False)\nasync def b():\n return await cse('x')\n",
    )
    entries = scan_execution_entries(repo)
    assert {(e.entry_id, e.api) for e in entries} == {
        ("tools/sample.py:a:process_exec", "subprocess.Popen"),
        ("tools/sample.py:b:process_exec", "asyncio.create_subprocess_exec"),
    }


def test_denylist_rejects_shell_api(tmp_path):
    repo = _repo(
        tmp_path,
        "from asyncio import create_subprocess_shell as shell\nasync def bad():\n return await shell('id')\n",
    )
    rows = [_row(e.entry_id) for e in scan_execution_entries(repo)]
    errors = validate_inventory(repo, _inventory(repo, rows))
    assert any("denylisted host API" in error for error in errors)


def test_dynamic_registration_cannot_be_sandboxed(tmp_path):
    repo = _repo(
        tmp_path, "def load(registry, name, fn):\n registry.register(name, fn)\n"
    )
    rows = [_row(e.entry_id) for e in scan_execution_entries(repo)]
    rows[0]["classification"] = "sandboxed_untrusted_action"
    errors = validate_inventory(repo, _inventory(repo, rows))
    assert any("unsafe dynamic registration" in error for error in errors)


def test_expired_duplicate_and_stale_inventory_fail(tmp_path):
    repo = _repo(tmp_path, "")
    expired = (datetime.now(timezone.utc) - timedelta(days=1)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    row = _row("tools/ghost.py:x:process_exec", expires_at=expired)
    errors = validate_inventory(repo, _inventory(repo, [row, row.copy()]))
    assert any("expired" in error for error in errors)
    assert "duplicate entry_id" in errors
    assert any("stale inventory" in error for error in errors)


def test_hook_metacharacters_fail_closed(tmp_path):
    hooks = '{"hooks":{"PreToolUse":[{"command":"python hooks/a.py | sh"}]}}'
    repo = _repo(tmp_path, "", hooks)
    (repo / "hooks" / "a.py").write_text("")
    errors = validate_inventory(repo, _inventory(repo, []))
    assert any("unsafe hook command" in error for error in errors)


def test_one_sided_tool_registration_fails(tmp_path):
    repo = _repo(
        tmp_path, "def add(registry):\n registry.register('only_registry', object())\n"
    )
    (repo / "tools" / "sample.py").rename(repo / "tools" / "registry.py")
    rows = [_row(e.entry_id) for e in scan_execution_entries(repo)]
    errors = validate_inventory(repo, _inventory(repo, rows))
    assert "ToolRegistry-only registration: only_registry" in errors


@pytest.mark.parametrize(
    ("shell_expr", "inventory_shell", "expected_error"),
    [
        ("False", False, None),
        ("True", True, None),
        (None, False, "explicit literal shell required"),
        ("flag", False, "explicit literal shell required"),
        ("False", True, "inventory shell mismatch"),
    ],
)
def test_subprocess_shell_contract(
    tmp_path, shell_expr, inventory_shell, expected_error
):
    keyword = "" if shell_expr is None else f", shell={shell_expr}"
    source = f"import subprocess\ndef execute(flag=False):\n return subprocess.run(['x']{keyword})\n"
    repo = _repo(tmp_path, source)
    entries = scan_execution_entries(repo)
    assert entries[0].shell == (
        None
        if shell_expr is None
        else shell_expr == "True"
        if shell_expr in {"True", "False"}
        else "dynamic"
    )
    row = _row(entries[0].entry_id)
    row["shell"] = inventory_shell
    errors = validate_inventory(repo, _inventory(repo, [row]))
    if expected_error:
        assert any(expected_error in error for error in errors)
    else:
        assert not any("shell" in error for error in errors)


def test_subprocess_kwargs_shell_is_dynamic(tmp_path):
    repo = _repo(
        tmp_path,
        "import subprocess\ndef execute(**kwargs):\n return subprocess.Popen(['x'], **kwargs)\n",
    )
    entry = scan_execution_entries(repo)[0]
    assert entry.shell == "dynamic"
    errors = validate_inventory(repo, _inventory(repo, [_row(entry.entry_id)]))
    assert any("explicit literal shell required" in error for error in errors)
