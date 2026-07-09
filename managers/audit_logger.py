"""
managers/audit_logger.py — 追加式 JSONL 审计日志，带哈希链防篡改

参考：IETF draft-sharif-agent-audit-trail
"""

import hashlib
import json
import logging
import os
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

logger = logging.getLogger(__name__)

Phase = Literal[
    "receive", "perceive", "reason",
    "validate", "snapshot", "execute",
    "complete", "confirm",
]
Source = Literal["core", "perception", "classifier", "permission", "broker", "compressor", "hook"]
Outcome = Literal["success", "denied", "error", "advisory"]


@dataclass
class AuditRecord:
    record_id: str
    timestamp: str
    source: Source
    session_id: str
    turn_id: int
    phase: Phase
    outcome: Outcome
    initiator: str
    detail: dict


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 单例 — 由 main.py 在初始化时调用 set_audit_logger()
# ---------------------------------------------------------------------------

_audit_logger: "AuditLogger | None" = None


def set_audit_logger(logger_instance: "AuditLogger") -> None:
    global _audit_logger
    _audit_logger = logger_instance


def get_audit_logger() -> "AuditLogger":
    if _audit_logger is None:
        raise RuntimeError("AuditLogger 未初始化，请先调用 set_audit_logger()")
    return _audit_logger


# ---------------------------------------------------------------------------
# AuditLogger
# ---------------------------------------------------------------------------


class AuditLogger:
    """追加式 JSONL 审计日志 + SHA-256 哈希链。

    每条记录先落盘再返回，确保崩溃时不丢数据。
    线程安全：内部使用 Lock 串行化写入。
    """

    def __init__(self, audit_dir: Path, session_id: str) -> None:
        self._dir = Path(audit_dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._file = self._dir / f"{session_id}.jsonl"
        self._session_id = session_id
        self._lock = threading.Lock()
        self._last_raw: str | None = None

        logger.debug("audit: init | file=%s", self._file)

    # ------------------------------------------------------------------
    # 公开 API
    # ------------------------------------------------------------------

    def log(
        self,
        *,
        phase: Phase,
        outcome: Outcome,
        turn_id: int,
        source: Source,
        initiator: str,
        detail: dict,
    ) -> str:
        """追加一条审计记录。返回 record_id。"""
        record = AuditRecord(
            record_id=str(uuid.uuid4()),
            timestamp=_now_iso(),
            source=source,
            session_id=self._session_id,
            turn_id=turn_id,
            phase=phase,
            outcome=outcome,
            initiator=initiator,
            detail=detail,
        )
        self._append(record)
        return record.record_id

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _append(self, record: AuditRecord) -> None:
        d = {
            "record_id": record.record_id,
            "timestamp": record.timestamp,
            "source": record.source,
            "session_id": record.session_id,
            "turn_id": record.turn_id,
            "phase": record.phase,
            "outcome": record.outcome,
            "initiator": record.initiator,
            "prev_hash": _sha256(self._last_raw) if self._last_raw is not None else None,
            "detail": record.detail,
        }
        line = json.dumps(d, ensure_ascii=False, sort_keys=True)

        with self._lock:
            with open(self._file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
            self._last_raw = line
        logger.debug("audit: %s | %s | %s | %s → %s", record.phase, record.source,
                    record.outcome, record.record_id[:8], self._file)
