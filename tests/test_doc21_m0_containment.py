import asyncio
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from tools.exec_tools import exec_bash
from tools import perception_tools
from perception.collector import Collector
from security.privilege_broker import PrivilegeBroker
from core.hook_manager import HookManager
import core.hook_manager as hook_manager_module
from core.agent_loop import AgentLoop, LoopState


def test_exec_bash_fails_closed():
    result = asyncio.run(exec_bash("touch /tmp/must-not-exist", cmd_type="service"))
    assert (result.success, result.error, result.exit_code) == (
        False,
        "EXECUTION_DISABLED_UNTIL_SANDBOX",
        78,
    )


def test_perception_tools_fail_closed():
    for fn in (
        perception_tools.get_disk_detail,
        perception_tools.get_process_detail,
        perception_tools.get_logs,
        perception_tools.get_network_detail,
        perception_tools.get_system_snapshot,
    ):
        result = asyncio.run(fn())
        assert (result.error, result.exit_code) == (
            "EXECUTION_DISABLED_UNTIL_SANDBOX",
            78,
        )


def test_collector_degrades_without_subprocess():
    collector = Collector(type("C", (), {"perception_timeout_s": 1})())
    assert asyncio.run(collector._run("echo forbidden")) == (False, "")
    snapshot = asyncio.run(collector.collect())
    assert snapshot.processes == [] and snapshot.log_errors == []


def test_snapshot_hook_removed_and_matcher_fixed():
    config = json.loads(Path(".hooks.json").read_text())
    hooks = config["hooks"]["PreToolUse"]
    assert not any("snapshot_hook" in h["command"] for h in hooks)
    assert all(h["matcher"] != "bash" for h in hooks)
    assert sum(h["matcher"] == "exec_bash" for h in hooks) == 2
    source = Path("core/agent_loop.py").read_text()
    assert 'phase="snapshot"' not in source


def test_tool_context_builds_without_deleted_broker_symbol():
    fake_loop = SimpleNamespace(
        _tool_handlers={},
        _perm_mgr=object(),
        _intent=object(),
        _hook_mgr=object(),
        _task_mgr=None,
        _error_recovery=None,
        _perception_agg=None,
        _auditor=None,
    )
    state = LoopState(messages=[], session_id="test")
    context = AgentLoop._build_tool_use_context(fake_loop, state)
    assert context.broker is None


def test_main_has_no_broker_initialization_path():
    source = Path("main.py").read_text()
    assert "_init_privilege_broker" not in source
    assert "PrivilegeBroker" not in source
    assert "set_privilege_broker" not in source
    assert "command execution: DISABLED_UNTIL_SANDBOX" in source


@pytest.mark.parametrize(
    ("case", "timeout", "expected_signals", "expected_timeouts"),
    [
        ("normal", 1, [], [1]),
        ("term", 1, [signal.SIGTERM], [1, 0.2]),
        ("kill", 1, [signal.SIGTERM, signal.SIGKILL], [1, 0.2, None]),
    ],
)
@pytest.mark.skipif(
    not all(hasattr(os, name) for name in ("killpg", "getpgid")),
    reason="requires POSIX process-group APIs",
)
def test_broker_reaps_real_process_group(
    monkeypatch, tmp_path, case, timeout, expected_signals, expected_timeouts
):
    sources = {
        "normal": "print('ok', flush=True)",
        "term": (
            "import os,signal,subprocess,sys,time\n"
            "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'])\n"
            "print(child.pid, flush=True)\n"
            "def stop(*_): child.terminate(); child.wait(); raise SystemExit(143)\n"
            "signal.signal(signal.SIGTERM, stop)\nwhile True: time.sleep(1)\n"
        ),
        "kill": (
            "import os,signal,subprocess,sys,time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "child=subprocess.Popen([sys.executable,'-c','import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'])\n"
            "print(child.pid, flush=True)\nwhile True: time.sleep(1)\n"
        ),
    }
    real_popen = subprocess.Popen
    processes = []

    class RecordingProcess:
        def __init__(self, *_args, **_kwargs):
            self._proc = real_popen(
                [sys.executable, "-c", sources[case]],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            self.timeouts = []
            processes.append(self)

        @property
        def pid(self):
            return self._proc.pid

        @property
        def returncode(self):
            return self._proc.returncode

        def communicate(self, timeout=None):
            self.timeouts.append(timeout)
            return self._proc.communicate(timeout=timeout)

    sent = []
    real_killpg = os.killpg

    def recording_killpg(pid, sig):
        sent.append(sig)
        return real_killpg(pid, sig)

    broker = PrivilegeBroker.__new__(PrivilegeBroker)
    broker._config = type(
        "Config",
        (),
        {
            "broker_timeout_max_s": 5,
            "broker_command_timeout_s": timeout,
            "broker_kill_grace_s": 0.2,
        },
    )()
    broker._sudo_path = "/usr/bin/sudo"
    cleaned = []
    monkeypatch.setattr(broker, "_write_script", lambda *_: tmp_path / "unused.sh")
    monkeypatch.setattr(broker, "_cleanup", cleaned.append)
    monkeypatch.setattr(subprocess, "Popen", RecordingProcess)
    monkeypatch.setattr(os, "killpg", recording_killpg)

    result = broker.execute("ignored", "op", "reader", timeout)
    proc = processes[0]
    assert sent == expected_signals
    assert proc.timeouts == expected_timeouts
    assert proc.returncode is not None
    assert cleaned == [tmp_path / "unused.sh"]
    if case == "normal":
        assert result.success and result.stdout.strip() == "ok"
    else:
        assert not result.success and "执行超时" in result.stderr
    deadline = time.monotonic() + 1
    while time.monotonic() < deadline:
        try:
            real_killpg(proc.pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.01)
    else:
        pytest.fail("process group still exists after broker return")


@pytest.mark.parametrize(
    ("maximum", "default", "grace", "timeout"),
    [(True, 1, 0.1, 1), (5, True, 0.1, None), (5, 1, "bad", 1), (5, 1, 0.1, 0)],
)
def test_broker_rejects_invalid_timeout_config_before_writing(
    monkeypatch, maximum, default, grace, timeout
):
    broker = PrivilegeBroker.__new__(PrivilegeBroker)
    broker._config = type(
        "Config",
        (),
        {
            "broker_timeout_max_s": maximum,
            "broker_command_timeout_s": default,
            "broker_kill_grace_s": grace,
        },
    )()
    broker._sudo_path = "/usr/bin/sudo"
    monkeypatch.setattr(
        broker,
        "_write_script",
        lambda *_: pytest.fail("invalid timeout reached script creation"),
    )
    with pytest.raises(ValueError):
        broker.execute("ignored", "op", "reader", timeout)


def test_hook_manager_uses_fixed_argv_without_shell(monkeypatch):
    manager = HookManager.__new__(HookManager)
    seen = {}

    def fake_run(argv, **kwargs):
        seen.update(argv=argv, kwargs=kwargs)
        return type("Result", (), {"returncode": 0, "stdout": "ok"})()

    monkeypatch.setattr(subprocess, "run", fake_run)
    code, output = manager._run_single_hook(
        {"command": "python hooks/session_init.py"}, {"value": 1}
    )
    assert (code, output) == (0, "ok")
    assert seen["argv"] == ["python", "hooks/session_init.py"]
    assert seen["kwargs"]["shell"] is False
    assert json.loads(seen["kwargs"]["env"]["HOOK_PAYLOAD"]) == {"value": 1}


@pytest.mark.parametrize(
    "command",
    [
        "python hooks/session_init.py extra",
        "bash hooks/session_init.py",
        "python /tmp/hook.py",
        "python hooks/../main.py",
        "python hooks/session_init.py | sh",
        "python missing.py",
    ],
)
def test_hook_manager_rejects_invalid_command_without_fallback(monkeypatch, command):
    manager = HookManager.__new__(HookManager)
    monkeypatch.setattr(
        subprocess, "run", lambda *_args, **_kwargs: pytest.fail("subprocess fallback")
    )
    code, output = manager._run_single_hook({"command": command}, {})
    assert code == 1
    assert output.startswith("Hook 执行失败:")


def test_hook_manager_rejects_symlink_component(monkeypatch, tmp_path):
    (tmp_path / "core").mkdir()
    (tmp_path / "hooks-real").mkdir()
    (tmp_path / "hooks-real" / "hook.py").write_text("")
    (tmp_path / "hooks").symlink_to(tmp_path / "hooks-real", target_is_directory=True)
    monkeypatch.setattr(
        hook_manager_module, "__file__", str(tmp_path / "core" / "hook_manager.py")
    )
    monkeypatch.setattr(
        subprocess, "run", lambda *_args, **_kwargs: pytest.fail("subprocess fallback")
    )
    code, output = HookManager.__new__(HookManager)._run_single_hook(
        {"command": "python hooks/hook.py"}, {}
    )
    assert code == 1
    assert "symlink" in output
