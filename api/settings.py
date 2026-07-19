"""
api/settings.py — 模型设置 + MCP 只读 API（最小 M2）

按 mydocs/specs/2026-07-19-web-system-settings-m2-design.md §5.1：
  - GET  /api/settings       — 脱敏读
  - GET  /api/mcp/servers    — MCP 只读

写操作（test/save）暂未实现；M2 spec 要求 Admin token + Origin allowlist +
HMAC validation_id，超出 "基本完整 web" 范围，留作后续 spec。
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from managers.settings_store import (
    SettingsStore,
    SettingsSnapshot,
    get_settings_store,
)

logger = logging.getLogger(__name__)


def create_settings_router() -> APIRouter:
    router = APIRouter(prefix="/api/settings", tags=["settings"])

    @router.get("", response_model=SettingsSnapshot)
    def get_settings() -> SettingsSnapshot:
        """返回脱敏的模型设置。

        永远不返回 api_key / api_key 前缀 / 路径。
        """
        store = get_settings_store()
        return store.load()

    return router


def create_mcp_status_router() -> APIRouter:
    """MCP 只读状态（GET 不启动 server）。"""
    router = APIRouter(prefix="/api/mcp", tags=["mcp"])

    @router.get("/servers")
    def list_servers() -> list[dict]:
        """返回当前 Web 进程已知的 MCP server 配置 + 状态。

        不启动 / 重连 / 执行任何 server。
        """
        return _collect_mcp_servers()

    return router


def _collect_mcp_servers() -> list[dict]:
    """从 MCPClientManager 收集只读信息。"""
    from pathlib import Path
    import json

    out: list[dict] = []
    config_path = Path("mcp_servers.json")

    # 静态：从 mcp_servers.json 读取配置
    configured = []
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
            for srv in data.get("servers", []):
                configured.append({
                    "name": srv.get("name", "unknown"),
                    "transport": srv.get("transport", "stdio"),
                    "status": "configured",
                    "tool_count": 0,
                    "tools": [],
                    "checked_at": None,
                    "error": None,
                })
        except (json.JSONDecodeError, OSError):
            pass

    # 动态：从 registry 看实际可用的 mcp_ 工具
    mcp_tools = []
    try:
        from tools.registry import ToolRegistry
        reg = ToolRegistry()
        for schema in reg.get_schemas():
            name = schema.get("function", {}).get("name", "")
            if name.startswith("mcp__"):
                # 格式：mcp__<server>__<tool>
                parts = name.split("__")
                if len(parts) >= 3:
                    server = parts[1]
                    tool_name = "__".join(parts[2:])
                    mcp_tools.append({"server": server, "tool": tool_name})
    except Exception as e:
        logger.warning("mcp_registry_query_failed | err=%s", e)

    # 合并：configured + 当前进程 known tools
    by_name = {s["name"]: s for s in configured}
    for t in mcp_tools:
        srv = by_name.get(t["server"])
        if srv:
            srv["tools"].append(t["tool"])
            srv["tool_count"] = len(srv["tools"])
            srv["status"] = "configured"  # 当前 Web 进程未连接 → 不标 connected

    # 加上仅动态发现的 server
    for t in mcp_tools:
        if t["server"] not in by_name:
            by_name[t["server"]] = {
                "name": t["server"],
                "transport": "stdio",
                "status": "configured",
                "tool_count": 1,
                "tools": [t["tool"]],
                "checked_at": None,
                "error": None,
            }

    return list(by_name.values())