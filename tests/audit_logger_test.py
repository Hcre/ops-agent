"""
tests/audit_logger_test.py — AuditLogger 测试
"""
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from managers.audit_logger import AuditLogger


class TestAuditLoggerCore:
    """基本写入与哈希链测试"""

    def test_write_single_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(Path(tmp), "sess-test-001")
            record_id = audit.log(
                phase="receive", outcome="success", turn_id=1,
                source="core", initiator="testuser",
                detail={"user_input": "hello"},
            )
            assert record_id
            audit_file = Path(tmp) / "sess-test-001.jsonl"
            assert audit_file.exists()

            lines = audit_file.read_text().strip().split("\n")
            assert len(lines) == 1
            rec = json.loads(lines[0])
            assert rec["source"] == "core"
            assert rec["phase"] == "receive"
            assert rec["initiator"] == "testuser"
            assert rec["prev_hash"] is None
            assert rec["detail"]["user_input"] == "hello"

    def test_hash_chain_linking(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(Path(tmp), "sess-hash")
            id0 = audit.log(phase="receive", outcome="success", turn_id=1,
                            source="core", initiator="test",
                            detail={"user_input": "first"})
            id1 = audit.log(phase="perceive", outcome="success", turn_id=1,
                            source="perception", initiator="test",
                            detail={"alerts": []})

            lines = Path(tmp, "sess-hash.jsonl").read_text().strip().split("\n")
            rec0 = json.loads(lines[0])
            rec1 = json.loads(lines[1])
            assert rec0["prev_hash"] is None
            assert rec1["prev_hash"] is not None
            assert len(rec1["prev_hash"]) == 64  # SHA-256 hex

    def test_hash_chain_tamper_detection(self):
        import hashlib

        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(Path(tmp), "sess-tamper")
            audit.log(phase="receive", outcome="success", turn_id=1,
                      source="core", initiator="test",
                      detail={"user_input": "original"})
            audit.log(phase="reason", outcome="tool_call", turn_id=1,
                      source="core", initiator="test",
                      detail={"tool_call": "ls"})

            # 读原始
            audit_file = Path(tmp) / "sess-tamper.jsonl"
            lines = audit_file.read_text().strip().split("\n")
            rec0_orig = json.loads(lines[0])
            rec1_orig = json.loads(lines[1])

            # 篡改第 0 条
            rec0_mod = dict(rec0_orig)
            rec0_mod["detail"] = {"user_input": "TAMPERED"}
            lines_mod = [json.dumps(rec0_mod, ensure_ascii=False, sort_keys=True),
                         json.dumps(rec1_orig, ensure_ascii=False, sort_keys=True)]
            audit_file.write_text("\n".join(lines_mod) + "\n")

            # 验证：篡改后，记录 1 的 prev_hash 不再匹配记录 0 的真实 hash
            rec0_verify = json.loads(audit_file.read_text().strip().split("\n")[0])
            rec1_verify = json.loads(audit_file.read_text().strip().split("\n")[1])
            computed = hashlib.sha256(
                json.dumps(rec0_verify, ensure_ascii=False, sort_keys=True).encode()
            ).hexdigest()
            assert computed != rec1_verify["prev_hash"]  # 链已断裂

    def test_multi_turn_ordered(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(Path(tmp), "sess-order")
            for turn in range(1, 6):
                audit.log(phase="receive", outcome="success", turn_id=turn,
                          source="core", initiator="test",
                          detail={"user_input": f"turn{turn}"})

            lines = Path(tmp, "sess-order.jsonl").read_text().strip().split("\n")
            assert len(lines) == 5
            for i, line in enumerate(lines):
                rec = json.loads(line)
                assert rec["turn_id"] == i + 1


class TestAuditLoggerAllPhases:
    """6 个 phase 的完整记录测试"""

    def test_all_six_phases_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(Path(tmp), "sess-phases")
            audit.log(phase="receive", outcome="success", turn_id=1,
                      source="core", initiator="ops", detail={"user_input": "hi"})
            audit.log(phase="perceive", outcome="success", turn_id=1,
                      source="perception", initiator="ops", detail={"alerts": []})
            audit.log(phase="reason", outcome="tool_call", turn_id=1,
                      source="core", initiator="ops",
                      detail={"model": "test", "tool_call": "exec_bash", "cmd": "ls"})
            audit.log(phase="validate", outcome="success", turn_id=1,
                      source="classifier", initiator="ops",
                      detail={"risk_level": "LOW", "pipeline": "L1→L2", "reason": "safe"})
            audit.log(phase="snapshot", outcome="success", turn_id=1,
                      source="broker", initiator="ops",
                      detail={"snapshot_id": "snap-1"})
            audit.log(phase="execute", outcome="success", turn_id=1,
                      source="broker", initiator="ops",
                      detail={"cmd": "ls", "exit_code": 0})

            lines = Path(tmp, "sess-phases.jsonl").read_text().strip().split("\n")
            assert len(lines) == 6
            for line in lines:
                rec = json.loads(line)
                assert rec["phase"] in {"receive", "perceive", "reason",
                                        "validate", "snapshot", "execute"}

    def test_denied_outcome_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(Path(tmp), "sess-deny")
            audit.log(phase="validate", outcome="denied", turn_id=1,
                      source="classifier", initiator="ops",
                      detail={"risk_level": "CRITICAL", "reason": "blacklist hit"})

            lines = Path(tmp, "sess-deny.jsonl").read_text().strip().split("\n")
            rec = json.loads(lines[0])
            assert rec["outcome"] == "denied"


class TestAuditLoggerThreadSafety:
    """并发写入安全测试"""

    def test_concurrent_writes(self):
        import threading
        import random

        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(Path(tmp), "sess-concurrent")
            errors = []

            def writer(seed):
                try:
                    for turn in range(10):
                        audit.log(phase="execute", outcome="success",
                                  turn_id=turn, source="broker",
                                  initiator=f"user-{seed}",
                                  detail={"cmd": f"test-{seed}-{turn}"})
                except Exception as e:
                    errors.append(str(e))

            threads = [threading.Thread(target=writer, args=(i,)) for i in range(5)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            assert not errors
            lines = Path(tmp, "sess-concurrent.jsonl").read_text().strip().split("\n")
            assert len(lines) == 50


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
