"""
managers/settings_store.py — 模型 settings 持久化（原子写入、POSIX 0600）

设计依据（mydocs/specs/2026-07-19-web-system-settings-m2-design.md §3）：
  - 默认写 ~/.ops-agent-secrets/model.json（gitignored）
  - 生产通过 OPS_SETTINGS_FILE=/etc/ops-agent/settings.json 覆盖
  - 原子写入：tmp → rename，避免半截文件
  - POSIX 0600，Windows 降级标记
  - 不返回 Key / Key 前后缀 / 路径

文件格式：
    {
        "model": {
            "base_url": "https://api.deepseek.com/v1",
            "model_id": "deepseek-chat",
            "api_key": "sk-...",   # 仅服务端存；API 永远不返回
            "revision": 3,
            "updated_at": "2026-07-19T00:00:00Z",
        },
        "storage": {
            "configured": true,
            "permission_hardened": true,
            "error_code": null,
        }
    }

使用：
    from managers.settings_store import SettingsStore
    store = SettingsStore()
    settings = store.load()
    if settings.has_key:
        ...  # 内部使用
    store.save(model_dict, expected_revision=3)  # 原子写
"""
from __future__ import annotations

import json
import logging
import os
import platform
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


DEFAULT_SECRET_PATH = ".ops-agent-secrets/model.json"
PRODUCTION_SECRET_PATH = "/etc/ops-agent/settings.json"


def _default_secret_path() -> Path:
    """获取默认 settings 文件路径。"""
    env = os.getenv("OPS_SETTINGS_FILE")
    if env:
        return Path(env)
    # 生产环境
    if Path("/etc/ops-agent").exists():
        return Path(PRODUCTION_SECRET_PATH)
    # 开发环境：项目根 .ops-agent-secrets/
    return Path(DEFAULT_SECRET_PATH)


def _is_posix() -> bool:
    return platform.system() != "Windows"


@dataclass
class ModelSettings:
    """API 返回脱敏结构（不含 api_key 明文）。"""
    base_url: str = ""
    model_id: str = ""
    api_key_configured: bool = False
    source: str = "default"  # default / environment / saved
    revision: int = 0
    updated_at: str = ""


@dataclass
class StorageInfo:
    configured: bool = False
    permission_hardened: bool = False
    error_code: str | None = None
    path: str = ""  # 仅返回默认占位；不返回绝对路径


@dataclass
class SettingsSnapshot:
    """对外 GET /api/settings 的脱敏结构。"""
    model: ModelSettings
    storage: StorageInfo
    presets: list[dict[str, str]] = field(default_factory=list)


@dataclass
class _StoredModel:
    """内部存盘结构（含 api_key，仅文件层）。"""
    base_url: str = ""
    model_id: str = ""
    api_key: str = ""
    revision: int = 0
    updated_at: str = ""


class SettingsStore:
    """原子 settings 持久化。"""

    def __init__(self, path: Path | None = None) -> None:
        self._path: Path = path or _default_secret_path()

    @property
    def path(self) -> Path:
        return self._path

    # ---------- public API ----------

    def exists(self) -> bool:
        return self._path.exists()

    def load(self) -> SettingsSnapshot:
        """读取 settings；脱敏返回。

        不存在 → 空 settings (source=default, api_key_configured=False)
        存在 → 读文件 + 检查环境变量优先级
        """
        stored = self._read_file()
        env_key = os.getenv("DEEPSEEK_API_KEY", "")

        # 优先级：环境变量 > 文件
        if env_key:
            model = ModelSettings(
                base_url=os.getenv("OPSAGENT_BASE_URL", "https://api.deepseek.com/v1"),
                model_id=os.getenv("OPSAGENT_MODEL_ID", "deepseek-chat"),
                api_key_configured=True,
                source="environment",
                revision=0,
                updated_at="",
            )
        elif stored:
            model = ModelSettings(
                base_url=stored.base_url,
                model_id=stored.model_id,
                api_key_configured=bool(stored.api_key),
                source="saved",
                revision=stored.revision,
                updated_at=stored.updated_at,
            )
        else:
            # 无文件 + 无环境 → 默认 profile
            from config import AgentConfig, MODEL_PROFILES
            cfg = AgentConfig()
            profile = cfg.get_model_profile()
            model = ModelSettings(
                base_url=os.getenv("OPSAGENT_BASE_URL", ""),
                model_id=profile.get("model_id", ""),
                api_key_configured=False,
                source="default",
                revision=0,
                updated_at="",
            )

        # 存储信息（脱敏：path 只显示 .ops-agent-secrets/model.json 占位，
        # 不返回实际绝对路径）
        storage = StorageInfo(
            configured=bool(stored),
            permission_hardened=self._check_hardened(),
            error_code=None,
            path=DEFAULT_SECRET_PATH if not _is_posix() and not Path(PRODUCTION_SECRET_PATH).exists() else DEFAULT_SECRET_PATH,
        )

        # 预设（来自 MODEL_PROFILES）
        presets = self._build_presets()

        return SettingsSnapshot(model=model, storage=storage, presets=presets)

    def save(
        self,
        base_url: str,
        model_id: str,
        api_key: str = "",
        expected_revision: int = 0,
    ) -> SettingsSnapshot:
        """原子保存 settings。

        Args:
            base_url: 规范化后的 base URL
            model_id: 模型 ID
            api_key: 候选 key；空字符串表示保留当前（不允许清除）
            expected_revision: 客户端期望的 revision；不一致抛 RevisionConflict

        Returns:
            新的 SettingsSnapshot（脱敏）

        Raises:
            RevisionConflict: revision 不匹配
            ValueError: 参数非法
            OSError: 写入失败
        """
        # 1. 校验参数
        if not base_url or not base_url.startswith(("http://", "https://")):
            raise ValueError("base_url 必须以 http:// 或 https:// 开头")
        if not model_id or len(model_id) > 200:
            raise ValueError("model_id 必填且 ≤200 字符")

        # 2. 读现有 + 校验 revision
        current = self._read_file()
        if current and current.revision != expected_revision:
            raise RevisionConflict(
                f"revision mismatch: expected={expected_revision}, current={current.revision}"
            )

        # 3. 决定 api_key
        final_key = api_key or (current.api_key if current else "")
        if not final_key:
            raise ValueError("首次保存必须提供 api_key")

        # 4. 构造新值
        new_revision = (current.revision if current else 0) + 1
        new_stored = _StoredModel(
            base_url=base_url,
            model_id=model_id,
            api_key=final_key,
            revision=new_revision,
            updated_at=datetime.now(timezone.utc).isoformat(),
        )

        # 5. 原子写
        self._atomic_write(asdict(new_stored))

        # 6. 返回新 snapshot
        return self.load()

    # ---------- internal ----------

    def _read_file(self) -> _StoredModel | None:
        if not self._path.exists():
            return None
        try:
            raw = self._path.read_text(encoding="utf-8")
        except OSError as e:
            logger.warning("settings_read_failed | path=%s | err=%s", self._path, e)
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            logger.warning("settings_invalid_json | path=%s | err=%s", self._path, e)
            return None
        if "model" not in data or not isinstance(data["model"], dict):
            return None
        m = data["model"]
        return _StoredModel(
            base_url=m.get("base_url", ""),
            model_id=m.get("model_id", ""),
            api_key=m.get("api_key", ""),
            revision=m.get("revision", 0),
            updated_at=m.get("updated_at", ""),
        )

    def _atomic_write(self, data: dict[str, Any]) -> None:
        """原子写：写到临时文件 → rename。"""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        content = json.dumps(
            {"model": data, "storage": {"version": 1}},
            ensure_ascii=False, indent=2,
        )

        # 用 tempfile.NamedTemporaryFile 在同目录写，再 rename
        tmp_fd, tmp_path = tempfile.mkstemp(
            dir=str(self._path.parent),
            prefix=".settings_",
            suffix=".tmp",
        )
        try:
            with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
                f.write(content)
            # Windows 上 os.rename 不能覆盖已存在文件；用 os.replace
            os.replace(tmp_path, self._path)
        except Exception:
            # 失败清理临时文件
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

        # POSIX 上尝试设 0600
        if _is_posix():
            try:
                os.chmod(self._path, 0o600)
            except OSError as e:
                logger.warning("settings_chmod_failed | path=%s | err=%s", self._path, e)

    def _check_hardened(self) -> bool:
        """检查文件权限是否加固。"""
        if not self._path.exists():
            return False
        if not _is_posix():
            # Windows 上无法可靠检查；标记为未加固
            return False
        try:
            import stat
            mode = self._path.stat().st_mode
            # 0o600 = stat.S_IRUSR | stat.S_IWUSR
            return (mode & 0o077) == 0
        except OSError:
            return False

    def _build_presets(self) -> list[dict[str, str]]:
        """从 MODEL_PROFILES 构造预设列表（脱敏）。"""
        from config import MODEL_PROFILES
        out = []
        for profile_id, profile in MODEL_PROFILES.items():
            out.append({
                "id": profile_id,
                "model_id": profile.get("model_id", ""),
            })
        return out


class RevisionConflict(ValueError):
    """保存时 revision 不匹配（并发冲突）。"""
    pass


# ---------- 单例 ----------

_default_store: SettingsStore | None = None


def get_settings_store() -> SettingsStore:
    """获取默认 SettingsStore（按 OPS_SETTINGS_FILE / 平台默认）。"""
    global _default_store
    if _default_store is None:
        _default_store = SettingsStore()
    return _default_store


def reset_settings_store() -> None:
    """测试用：重置单例。"""
    global _default_store
    _default_store = None