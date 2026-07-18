"""Command-line entry for OpsAgent.

Primary product shape:
    ops agent

This module intentionally keeps the outer CLI thin. The interactive shell owns
runtime control through slash commands such as /help, /mode, /tasks, and /audit.
"""
from __future__ import annotations

import argparse
import asyncio
import sys

VERSION = "0.1.0"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ops",
        description="OpsAgent command shell. Use `ops agent` to enter natural-language ops mode.",
    )
    parser.add_argument("--version", action="version", version=f"ops-agent {VERSION}")

    subparsers = parser.add_subparsers(dest="command")

    agent = subparsers.add_parser("agent", help="enter the interactive OpsAgent shell")
    agent.set_defaults(func=_run_agent)

    mcp = subparsers.add_parser("mcp", help="run the MCP stdio server")
    mcp.set_defaults(func=_run_mcp)

    web = subparsers.add_parser("web", help="run the OpsAgent Web Console backend")
    web.add_argument(
        "--host",
        default="127.0.0.1",
        help="interface to bind (use 0.0.0.0 for remote access)",
    )
    web.add_argument("--port", type=_port, default=8000, help="TCP port (default: 8000)")
    web.add_argument("--reload", action="store_true", help="reload on source changes (development only)")
    web.set_defaults(func=_run_web)

    return parser


def _run_agent(args: argparse.Namespace) -> int:
    from main import main as run_main

    asyncio.run(run_main())
    return 0


def _run_mcp(args: argparse.Namespace) -> int:
    from tools.mcp_server import mcp

    mcp.run(transport="stdio")
    return 0


def _port(value: str) -> int:
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 1 and 65535")
    return port


def _run_web(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run(
        "api.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
