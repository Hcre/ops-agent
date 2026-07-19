"""
scenarios/snapshot_stub.py — 最小 L1 快照实现（stub）

为场景 C 提供快照能力。本模块是 *临时* 实现：
- 仅 L1（文件级别），不做 L2/L3
- 仅支持单目录或单文件，不递归跨设备
- 24 小时保留（与 config.AgentConfig.snapshot_retention_hours 一致）

真正的三级快照补偿属于 rollback/ 模块（planned，Week 6）。本 stub 仅满足
Scenario C 的端到端测试和评审要求；不替代生产实现。

API：
    create_snapshot(paths: list[Path]) -> SnapshotRecord
    list_snapshots() -> list[SnapshotRecord]
    restore_snapshot(snapshot_id: str, target: Path | None = None) -> bool
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from ._common import utc_now_iso


@dataclass
class SnapshotRecord:
    snapshot_id: str
    created_at: str
    paths: list[str]
    backup_root: str
    file_count: int
    total_bytes: int
    expires_at: str
    metadata: dict = field(default_factory=dict)


_DEFAULT_RETENTION_HOURS = 24
_SNAPSHOT_ROOT = Path(".snapshots")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(64 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _ensure_root() -> Path:
    root = _SNAPSHOT_ROOT
    root.mkdir(parents=True, exist_ok=True)
    return root


def create_snapshot(paths: Iterable[Path], *,
                    retention_hours: int = _DEFAULT_RETENTION_HOURS,
                    metadata: dict | None = None) -> SnapshotRecord:
    """为 paths 创建 L1 快照。

    Args:
        paths: 要快照的文件或目录路径
        retention_hours: 保留小时数
        metadata: 额外元数据

    Returns:
        SnapshotRecord；失败抛 OSError
    """
    root = _ensure_root()
    snap_id = str(uuid.uuid4())[:12]
    backup_root = root / snap_id
    backup_root.mkdir(parents=True)

    paths_list: list[Path] = []
    file_count = 0
    total_bytes = 0
    manifest: list[dict] = []

    for p in paths:
        p = Path(p)
        if not p.exists():
            continue
        if p.is_file():
            rel = p.name
            dest = backup_root / rel
            shutil.copy2(p, dest)
            file_count += 1
            total_bytes += dest.stat().st_size
            manifest.append({
                "src": str(p), "dst": str(dest),
                "sha256": _sha256_file(p), "size": dest.stat().st_size,
                "kind": "file",
            })
        elif p.is_dir():
            rel = p.name
            dest = backup_root / rel
            shutil.copytree(p, dest)
            count = sum(1 for _ in dest.rglob("*") if _.is_file())
            size = sum(_.stat().st_size for _ in dest.rglob("*") if _.is_file())
            file_count += count
            total_bytes += size
            manifest.append({
                "src": str(p), "dst": str(dest),
                "kind": "dir", "file_count": count, "size": size,
            })
        paths_list.append(p)

    manifest_path = backup_root / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    expires = datetime.now(timezone.utc) + timedelta(hours=retention_hours)
    rec = SnapshotRecord(
        snapshot_id=snap_id,
        created_at=_now_iso(),
        paths=[str(p) for p in paths_list],
        backup_root=str(backup_root),
        file_count=file_count,
        total_bytes=total_bytes,
        expires_at=expires.isoformat(),
        metadata=metadata or {},
    )
    # 写 manifest 元数据
    (backup_root / "snapshot.json").write_text(
        json.dumps(asdict(rec), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return rec


def list_snapshots() -> list[SnapshotRecord]:
    """列出当前所有未过期快照。"""
    root = _ensure_root()
    out: list[SnapshotRecord] = []
    now = datetime.now(timezone.utc)
    for d in root.iterdir():
        if not d.is_dir():
            continue
        meta = d / "snapshot.json"
        if not meta.exists():
            continue
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
            rec = SnapshotRecord(**data)
            if datetime.fromisoformat(rec.expires_at) > now:
                out.append(rec)
        except (json.JSONDecodeError, TypeError, ValueError):
            continue
    return out


def restore_snapshot(snapshot_id: str,
                     target_overrides: dict[str, str] | None = None) -> bool:
    """从快照还原文件到原路径（或 target_overrides 中的新路径）。

    Args:
        snapshot_id: create_snapshot 返回的 id
        target_overrides: {原路径: 新路径} 可选映射

    Returns:
        True 表示成功
    """
    root = _ensure_root() / snapshot_id
    manifest_path = root / "manifest.json"
    if not manifest_path.exists():
        return False
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    overrides = target_overrides or {}

    for entry in manifest:
        src = Path(entry["dst"])
        original = overrides.get(entry["src"], entry["src"])
        target = Path(original)
        target.parent.mkdir(parents=True, exist_ok=True)
        if entry.get("kind") == "file":
            shutil.copy2(src, target)
        elif entry.get("kind") == "dir":
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(src, target)
    return True


def cleanup_expired() -> int:
    """清理过期快照。返回清理数量。"""
    root = _ensure_root()
    n = 0
    now = datetime.now(timezone.utc)
    for d in list(root.iterdir()):
        if not d.is_dir():
            continue
        meta = d / "snapshot.json"
        if not meta.exists():
            continue
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
            exp = datetime.fromisoformat(data["expires_at"])
            if exp < now:
                shutil.rmtree(d)
                n += 1
        except (json.JSONDecodeError, TypeError, ValueError):
            continue
    return n