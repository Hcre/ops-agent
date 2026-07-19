"""
tools/mcp_stdio_native.py — 自建 MCP stdio server（零外部依赖）

设计意图（spec §4.3）：
  - MCP wire 协议 = JSON-RPC 2.0 + initialize / tools/list / tools/call / ping
  - 不依赖官方 mcp SDK / FastMCP（其依赖一堆含 Rust 的包）
  - 用 Python 标准库 asyncio + json 实现

支持的 MCP method：
  - initialize
  - notifications/initialized (no response)
  - tools/list
  - tools/call
  - ping

用法：
  server = MCPServer(name="ops-agent", version="0.2.0", tools=[...])
  await server.run_stdio()
  # 或：
  await server.serve(reader, writer)

工具定义格式：
  tools = [
      {
          "name": "get_disk_usage",
          "description": "查询磁盘使用率",
          "inputSchema": {
              "type": "object",
              "properties": {"path": {"type": "string"}},
              "required": [],
          },
          "handler": async def(args: dict) -> dict,
      },
      ...
  ]

handler 返回格式：
  {
      "content": [{"type": "text", "text": "..."}],
      "isError": False,
  }
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

logger = logging.getLogger(__name__)


# MCP 协议版本（MCP 2025-03-26 spec）
MCP_PROTOCOL_VERSION = "2025-03-26"
SERVER_INFO = {
    "name": "ops-agent",
    "version": "0.2.0",
}


# ---------------------------------------------------------------------------
# 工具定义
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MCPTool:
    name: str
    description: str
    input_schema: dict[str, Any] = field(default_factory=dict)
    handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]] | None = None

    def to_spec(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema or {"type": "object", "properties": {}},
        }


# ---------------------------------------------------------------------------
# JSON-RPC 2.0 helpers
# ---------------------------------------------------------------------------


def _make_response(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _make_error(req_id: Any, code: int, message: str,
                data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }
    if data is not None:
        err["error"]["data"] = data
    return err


# JSON-RPC 2.0 标准错误码
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------


class MCPServer:
    def __init__(
        self,
        name: str = SERVER_INFO["name"],
        version: str = SERVER_INFO["version"],
        tools: list[MCPTool] | None = None,
        protocol_version: str = MCP_PROTOCOL_VERSION,
    ) -> None:
        self.name = name
        self.version = version
        self.protocol_version = protocol_version
        self._tools: dict[str, MCPTool] = {}
        if tools:
            for t in tools:
                self.register_tool(t)

    # ------------------------------------------------------------------
    # Tool registry
    # ------------------------------------------------------------------

    def register_tool(self, tool: MCPTool) -> None:
        if tool.name in self._tools:
            logger.warning("mcp_tool_overwrite | name=%s", tool.name)
        self._tools[tool.name] = tool

    def register(
        self,
        name: str,
        description: str = "",
        input_schema: dict[str, Any] | None = None,
    ) -> Callable:
        """装饰器方式注册 tool。"""
        def decorator(fn: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]) -> Callable:
            self.register_tool(MCPTool(
                name=name,
                description=description or fn.__doc__ or "",
                input_schema=input_schema or {"type": "object", "properties": {}},
                handler=fn,
            ))
            return fn
        return decorator

    def list_tools(self) -> list[MCPTool]:
        return list(self._tools.values())

    # ------------------------------------------------------------------
    # Method handlers
    # ------------------------------------------------------------------

    async def _handle_initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        # 协商协议版本：取小版本号（major.minor）
        client_version = params.get("protocolVersion", "")
        # 这里简化为：客户端给什么就回什么（如果有），否则用服务端默认
        negotiated = client_version or self.protocol_version
        return {
            "protocolVersion": negotiated,
            "serverInfo": {"name": self.name, "version": self.version},
            "capabilities": {
                "tools": {"listChanged": False},
            },
        }

    async def _handle_tools_list(self, _params: dict[str, Any]) -> dict[str, Any]:
        return {
            "tools": [t.to_spec() for t in self._tools.values()],
        }

    async def _handle_tools_call(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not name:
            raise ValueError("tools/call 缺少 name 参数")
        if not isinstance(arguments, dict):
            raise ValueError("arguments 必须是 dict")

        tool = self._tools.get(name)
        if tool is None:
            return {
                "content": [{"type": "text", "text": f"未知工具: {name}"}],
                "isError": True,
            }
        if tool.handler is None:
            return {
                "content": [{"type": "text", "text": f"工具 {name} 没有 handler"}],
                "isError": True,
            }

        try:
            result = await tool.handler(arguments)
            # handler 应返回 {"content": [...], "isError": bool}
            if not isinstance(result, dict):
                result = {
                    "content": [{"type": "text", "text": str(result)}],
                    "isError": False,
                }
            return result
        except Exception as e:
            logger.exception("mcp_tool_call_error | tool=%s", name)
            return {
                "content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}],
                "isError": True,
            }

    async def _handle_ping(self, _params: dict[str, Any]) -> dict[str, Any]:
        return {}

    # ------------------------------------------------------------------
    # Request dispatch
    # ------------------------------------------------------------------

    async def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        """处理单个 JSON-RPC 请求；notification 返回 None。"""
        req_id = req.get("id")
        method = req.get("method")
        params = req.get("params") or {}

        if not method or not isinstance(method, str):
            return _make_error(req_id, INVALID_REQUEST, "method 必须是非空字符串")

        # 通知类（无 id）：不返回
        is_notification = "id" not in req
        if is_notification:
            if method == "notifications/initialized":
                logger.info("mcp_client_initialized")
                return None
            if method == "notifications/cancelled":
                logger.info("mcp_request_cancelled | method=%s", method)
                return None
            # 其它通知类型：忽略
            logger.debug("mcp_unknown_notification | method=%s", method)
            return None

        try:
            if method == "initialize":
                result = await self._handle_initialize(params)
            elif method == "tools/list":
                result = await self._handle_tools_list(params)
            elif method == "tools/call":
                result = await self._handle_tools_call(params)
            elif method == "ping":
                result = await self._handle_ping(params)
            else:
                return _make_error(req_id, METHOD_NOT_FOUND, f"未知方法: {method}")
        except ValueError as e:
            return _make_error(req_id, INVALID_PARAMS, str(e))
        except Exception as e:
            logger.exception("mcp_handler_error | method=%s", method)
            return _make_error(req_id, INTERNAL_ERROR, str(e))

        return _make_response(req_id, result)

    # ------------------------------------------------------------------
    # IO loop
    # ------------------------------------------------------------------

    async def serve(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        """从 reader/writer 处理 JSON-RPC 请求（异步循环）。"""
        logger.info("mcp_serve_start | name=%s", self.name)
        try:
            while True:
                line = await reader.readline()
                if not line:
                    logger.info("mcp_client_closed_connection")
                    break
                line = line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    req = json.loads(line)
                except json.JSONDecodeError as e:
                    resp = _make_error(None, PARSE_ERROR, f"JSON 解析失败: {e}")
                    writer.write((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
                    await writer.drain()
                    continue

                resp = await self.handle_request(req)
                if resp is not None:
                    writer.write((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
                    await writer.drain()
        except asyncio.IncompleteReadError:
            logger.info("mcp_connection_closed")
        except Exception:
            logger.exception("mcp_serve_error")
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def run_stdio(self) -> None:
        """从 stdin/stdout 跑 JSON-RPC server（标准 MCP stdio transport）。

        兼容 Python 3.10 / 3.11 / 3.12+：
          - 3.10+：StreamReader() 不再接受 loop 参数
          - 3.12+：asyncio.get_event_loop() 在没有 running loop 时报警告
        """
        loop = asyncio.get_running_loop()

        # 读取端：3.10+ 推荐写法
        reader = asyncio.StreamReader()
        read_protocol = asyncio.StreamReaderProtocol(reader)

        # 3.10+ connect_read_pipe 接受 protocol_factory 参数
        await loop.connect_read_pipe(lambda: read_protocol, sys.stdin)

        # 写入端：用 StreamWriter 直接包装 stdout
        # 3.10+ 用 transport / protocol 显式构造
        write_transport, write_protocol = await loop.connect_write_pipe(
            lambda: asyncio.StreamReaderProtocol(asyncio.StreamReader()),
            sys.stdout,
        )
        writer = asyncio.StreamWriter(write_transport, write_protocol, reader, loop)

        await self.serve(reader, writer)


# ---------------------------------------------------------------------------
# 内置工具：从 ops-agent 的现有感知/工具桥接过来
# ---------------------------------------------------------------------------


def build_default_server() -> MCPServer:
    """构造一个暴露 ops-agent 基础工具的 MCP server。

    这些工具通过 import ops-agent 现有模块实现，避免重复开发。
    真实业务可在启动时再 register_tool 添加。
    """
    server = MCPServer()

    async def get_system_info(args: dict) -> dict:
        import platform
        return {
            "content": [{
                "type": "text",
                "text": json.dumps({
                    "system": platform.system(),
                    "release": platform.release(),
                    "machine": platform.machine(),
                    "python": platform.python_version(),
                }, ensure_ascii=False),
            }],
            "isError": False,
        }

    server.register(
        name="get_system_info",
        description="返回当前系统的基础信息（OS / 架构 / Python 版本）",
        input_schema={"type": "object", "properties": {}},
    )(get_system_info)

    return server


# ---------------------------------------------------------------------------
# CLI 入口：python -m tools.mcp_stdio_native
# ---------------------------------------------------------------------------


async def _main() -> int:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s | %(levelname)s | %(message)s",
                        stream=sys.stderr)  # 日志走 stderr，不污染 stdout 协议流
    server = build_default_server()
    await server.run_stdio()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))