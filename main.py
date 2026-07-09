"""
main.py — OpsAgent REPL 入口

启动顺序：
1. 加载 .env，校验 API Key
2. 检查 ops-reader(uid=9001) / ops-writer(uid=9002) 系统账号（Week 4 启用）
3. 初始化 AgentLoop
4. 进入主 REPL 循环

MCP 模式：python main.py --mcp
  以 stdio 模式启动 MCP Server，供外部 MCP 客户端调用。
"""
from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path


def _check_env() -> None:
    """校验必要的环境变量。"""
    from config import AgentConfig
    try:
        config = AgentConfig()
        config.get_api_key()
    except RuntimeError as e:
        print(f"[启动失败] {e}")
        sys.exit(1)
    except ValueError as e:
        print(f"[配置错误] {e}")
        sys.exit(1)


def _check_privilege_users() -> None:
    """检查最小权限账号是否存在（Week 4 启用）。

    Week 1 stub: 跳过检查，打印提示。
    Week 4: 真实检查 ops-reader(9001) / ops-writer(9002)。
    """
    # TODO Week 4: 启用真实检查
    # import pwd
    # for name, uid in [("ops-reader", 9001), ("ops-writer", 9002)]:
    #     try:
    #         pw = pwd.getpwnam(name)
    #         if pw.pw_uid != uid:
    #             print(f"[警告] {name} uid={pw.pw_uid}，期望 {uid}")
    #     except KeyError:
    #         print(f"[启动失败] 系统账号 {name}(uid={uid}) 不存在")
    #         print(f"  创建命令: sudo useradd -u {uid} -r -s /sbin/nologin {name}")
    #         sys.exit(1)
    pass


def _init_privilege_broker(config: object) -> None:
    """初始化 PrivilegeBroker 并注入到 exec_tools。

    sudo 环境未就绪时打印警告并继续（开发环境回退到直接执行）。
    """
    from security.privilege_broker import PrivilegeBroker
    from tools.exec_tools import set_privilege_broker
    try:
        broker = PrivilegeBroker(config)
        set_privilege_broker(broker)
        print("[安全] PrivilegeBroker 初始化成功，最小权限执行已启用")
    except RuntimeError as e:
        print(f"[警告] PrivilegeBroker 初始化失败，回退到直接执行（仅限开发环境）:\n{e}")


def _init_audit_logger(config: object, session_id: str) -> None:
    """初始化 AuditLogger 并注册到全局单例。

    审计失败不阻断启动（仅记录 warning），确保主流程可用。
    """
    from managers.audit_logger import AuditLogger, set_audit_logger
    audit_dir = getattr(config, "audit_dir", None) or ".audit"
    try:
        auditor = AuditLogger(audit_dir=Path(audit_dir), session_id=session_id)
        set_audit_logger(auditor)
        print(f"[审计] AuditLogger 初始化成功，日志路径: {audit_dir}/{session_id}.jsonl")
    except Exception as e:
        print(f"[警告] AuditLogger 初始化失败，审计功能不可用:\n{e}")


async def main() -> None:
    _check_env()
    _check_privilege_users()

    from config import AgentConfig
    from core.agent_loop import AgentLoop
    from tools.registry import ToolRegistry
    from tools.mcp_client import MCPClientManager

    config = AgentConfig()
    _init_privilege_broker(config)

    # 初始化 AuditLogger（必须在 AgentLoop 之前，因为 AgentLoop 启动时会调用 _phase0_init）
    session_id = str(uuid.uuid4())
    _init_audit_logger(config, session_id)
    # 重新生成 session_id 与 AgentLoop 保持一致
    from managers.audit_logger import get_audit_logger
    auditor = None
    try:
        auditor = get_audit_logger()
    except RuntimeError:
        pass

    # 初始化 MCP Client，连接外部 Server 并注册工具
    registry = ToolRegistry()
    mcp_client = MCPClientManager(registry)
    await mcp_client.start()

    loop = AgentLoop(config, registry=registry, auditor=auditor, session_id=session_id)
    try:
        await loop.run()
    finally:
        await mcp_client.stop()


if __name__ == "__main__":
    if "--mcp" in sys.argv:
        # MCP Server 模式：stdio 传输，供外部 MCP 客户端调用
        from tools.mcp_server import mcp
        mcp.run(transport="stdio")
    else:
        asyncio.run(main())
