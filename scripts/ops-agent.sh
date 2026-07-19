#!/usr/bin/env bash
# scripts/ops-agent.sh — ops-agent 生产启动脚本
#
# 用法：
#   bash scripts/ops-agent.sh web --env-file /etc/ops-agent/env
#   bash scripts/ops-agent.sh tui
#   bash scripts/ops-agent.sh mcp     # 启动 MCP stdio server（自建）
#   bash scripts/ops-agent.sh tools list
#   bash scripts/ops-agent.sh safety test "rm -rf /"

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PY="${ROOT}/.venv/bin/python"
OPSAGENT_BIN="${ROOT}/.venv/bin/ops-agent"

# ---------- env ----------

# 解析命令行参数：--env-file PATH 优先于环境变量 OPSAGENT_ENV_FILE，
# 后者优先于默认值 /etc/ops-agent/env。
ENV_FILE="${OPSAGENT_ENV_FILE:-/etc/ops-agent/env}"
while [[ $# -gt 0 ]]; do
    case "$1" in
        --env-file)
            ENV_FILE="$2"
            shift 2
            ;;
        --env-file=*)
            ENV_FILE="${1#--env-file=}"
            shift
            ;;
        --help|-h)
            CMD="help"
            break
            ;;
        *)
            break
            ;;
    esac
done

CMD="${1:-help}"
shift || true

if [[ -f "$ENV_FILE" ]]; then
    # shellcheck disable=SC1090
    set -a; source "$ENV_FILE"; set +a
fi

# 启动时打印 env 加载状态（不打印 key 本身，仅前缀长度）
if [[ -n "${OPSAGENT_ENV_DEBUG:-}" ]]; then
    echo "[ops-agent] env-file=$ENV_FILE" >&2
    for k in DEEPSEEK_API_KEY DASHSCOPE_API_KEY OPSAGENT_CONFIG OPSAGENT_AUDIT_DB; do
        v="${!k:-}"
        if [[ -n "$v" ]]; then
            echo "[ops-agent]   $k=*** (len=${#v})" >&2
        else
            echo "[ops-agent]   $k=(unset)" >&2
        fi
    done
fi

export PYTHONPATH="${ROOT}:${PYTHONPATH:-}"

# ---------- dispatch ----------

case "$CMD" in
    web)
        log "启动 Web 控制台..."
        export OPS_WEB_AGENT_MODE="${OPS_WEB_AGENT_MODE:-readonly}"
        exec "$VENV_PY" -m uvicorn api.app:create_app --factory \
            --host "${OPS_WEB_HOST:-127.0.0.1}" \
            --port "${OPS_WEB_PORT:-8000}"
        ;;

    tui)
        log "启动 TUI..."
        exec "$OPSAGENT_BIN" agent "$@"
        ;;

    mcp)
        log "启动 MCP stdio server（自建，零依赖）..."
        exec "$VENV_PY" -m tools.mcp_stdio_native "$@"
        ;;

    tools)
        SUBCMD="${1:-list}"
        shift || true
        case "$SUBCMD" in
            list)
                log "已注册工具："
                "$VENV_PY" -c "
from tools.registry import ToolRegistry
reg = ToolRegistry()
for s in sorted(reg.get_schemas(), key=lambda x: x['function']['name']):
    name = s['function']['name']
    desc = s['function']['description'][:60]
    print(f'  {name:30s}  {desc}')
"
                ;;
            *) echo "Unknown tools subcommand: $SUBCMD" >&2; exit 1 ;;
        esac
        ;;

    safety)
        SUBCMD="${1:-test}"
        shift || true
        case "$SUBCMD" in
            test)
                CMD_TO_TEST="${1:-rm -rf /}"
                echo "测试命令: $CMD_TO_TEST"
                "$VENV_PY" -c "
from security.permission_manager import PermissionManager
from security.intent_classifier import IntentClassifier, BashSecurityValidator
from config import AgentConfig

cmd = '''$CMD_TO_TEST'''
config = AgentConfig()
bav = BashSecurityValidator()
allowed, reason = bav.check(cmd)
print(f'  BashSecurityValidator: allowed={allowed}, reason={reason!r}')
if allowed:
    cls = IntentClassifier(config)
    risk = cls.classify(cmd)
    print(f'  IntentClassifier:       risk={risk.risk_level}, reason={risk.reason!r}')
    pm = PermissionManager(config)
    decision = pm.check('exec_bash', {'cmd': cmd}, risk)
    print(f'  PermissionManager:     decision={decision.behavior}, reason={decision.reason!r}')
"
                ;;
            *) echo "Unknown safety subcommand: $SUBCMD" >&2; exit 1 ;;
        esac
        ;;

    prod-env)
        # 重新生成生产启动配置（不重装依赖）
        ENV_FILE="${ENV_FILE}"
        if [[ -n "${DEEPSEEK_API_KEY:-}" ]]; then
            # 用 python 替换，避免 sed 转义问题（key 可能含 / & | 等）
            ENV_FILE="$ENV_FILE" python -c "
import os, sys, pathlib
env_file = pathlib.Path(os.environ['ENV_FILE'])
key = os.environ.get('DEEPSEEK_API_KEY', '')
text = env_file.read_text()
lines = text.splitlines()
new_lines = []
replaced = False
for line in lines:
    if line.startswith('DEEPSEEK_API_KEY='):
        new_lines.append(f'DEEPSEEK_API_KEY={key}')
        replaced = True
    else:
        new_lines.append(line)
if not replaced:
    new_lines.append(f'DEEPSEEK_API_KEY={key}')
env_file.write_text('\n'.join(new_lines) + '\n')
print(f'DEEPSEEK_API_KEY 已写入 {env_file}')
"
        else
            echo "未提供 DEEPSEEK_API_KEY 环境变量；保持原值"
        fi
        ;;

    help|--help|-h|"")
        cat <<'EOF'
Usage: bash scripts/ops-agent.sh <command> [args]

Commands:
  web [--port 8000] [--host 127.0.0.1]
                                    启动 Web 控制台（FastAPI + React）
  tui                               启动交互式 TUI Shell
  mcp                               启动 MCP stdio server（自建，零依赖）
  tools list                        列出已注册工具
  safety test "rm -rf /"            测试安全管道对某条命令的判定
  prod-env                          重写生产启动配置（不改依赖）

Env file: /etc/ops-agent/env (默认；可用 --env-file 或 OPSAGENT_ENV_FILE 覆盖)
EOF
        ;;

    *)
        echo "Unknown command: $CMD" >&2
        echo "跑 'bash scripts/ops-agent.sh help' 看帮助" >&2
        exit 1
        ;;
esac