#!/usr/bin/env bash
# scripts/install-loongarch.sh — ops-agent 一键 LoongArch / Kylin 部署
#
# 设计目标（仿 long-agent install-loongarch.sh）：
#   - 零 Rust / 零 Cython（避开 LoongArch Old World 编译坑）
#   - 不引入 openai / mcp SDK / jiter / pydantic-core
#   - 生产布局：/opt/ops-agent + /etc/ops-agent/env + /var/{lib,log}/ops-agent
#   - 受限账户 opsagent + sudoers 白名单
#
# 用法：
#   bash scripts/install-loongarch.sh --yes
#   bash scripts/install-loongarch.sh --dry-run --yes
#   bash scripts/install-loongarch.sh --yes --with-web
#   bash scripts/install-loongarch.sh --yes --deepseek-key-file /root/ds.key

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PREFIX="${OPSAGENT_INSTALL_PREFIX:-$ROOT}"
OPSAGENT_USER="${OPSAGENT_USER:-opsagent}"
PYTHON_BIN="${PYTHON_BIN:-python3.11}"

ASSUME_YES=0
DRY_RUN=0
WITH_WEB=0
WITH_DEV=0
SKIP_SYSTEM_PACKAGES=0
SKIP_SUDOERS=0
DEEPSEEK_KEY_FILE=""
DEEPSEEK_KEY=""
SERVICE_ALLOWLIST="${OPSAGENT_SERVICE_ALLOWLIST:-}"
AUDIT_HMAC_KEY_FILE="${OPSAGENT_AUDIT_HMAC_KEY_FILE:-/etc/ops-agent/audit-hmac.key}"

# ---------- helpers ----------

log()  { printf '[ops-agent-loongarch] %s\n' "$*"; }
warn() { printf '[ops-agent-loongarch][WARN] %s\n' "$*" >&2; }
die()  { printf '[ops-agent-loongarch][ERROR] %s\n' "$*" >&2; exit 1; }

run() {
    if [[ "$DRY_RUN" == "1" ]]; then
        printf '+ %q' "$1"; shift || true
        for a in "$@"; do printf ' %q' "$a"; done
        printf '\n'
        return 0
    fi
    "$@"
}

require_root() {
    if [[ $EUID -ne 0 ]]; then
        die "请用 root 或 sudo 运行：sudo bash $0 $*"
    fi
}

usage() {
    cat <<'EOF'
Usage: bash scripts/install-loongarch.sh [options]

Options:
  --yes                          非交互执行
  --dry-run                      只打印命令不执行
  --prefix PATH                  安装目录（默认当前仓库根）
  --user USER                    受限账户（默认 opsagent）
  --python PATH                  Python 解释器（默认 python3.11）
  --with-web                     装 Web 控制台额外依赖
  --with-dev                     装开发工具（pytest 等）
  --skip-system-packages         跳过 dnf install 系统包
  --skip-sudoers                 跳过创建账户 / sudoers / 审计目录
  --deepseek-key-file FILE       从文件读 DEEPSEEK_API_KEY
  --deepseek-key KEY             直接传入（不推荐，ps 可见）
  --service-allowlist LIST       sudoers systemctl 白名单 service 名（逗号分隔）
  --help                         显示此帮助

默认 LoongArch 路径：
  SKIP_CYTHON=1 pip install --no-binary PyYAML,pydantic -r requirements/loongarch.txt
  pip install --no-deps -e .
EOF
}

# ---------- arg parse ----------

while [[ $# -gt 0 ]]; do
    case "$1" in
        --yes) ASSUME_YES=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        --prefix) PREFIX="$2"; shift 2 ;;
        --user) OPSAGENT_USER="$2"; shift 2 ;;
        --python) PYTHON_BIN="$2"; shift 2 ;;
        --with-web) WITH_WEB=1; shift ;;
        --with-dev) WITH_DEV=1; shift ;;
        --skip-system-packages) SKIP_SYSTEM_PACKAGES=1; shift ;;
        --skip-sudoers) SKIP_SUDOERS=1; shift ;;
        --deepseek-key-file) DEEPSEEK_KEY_FILE="$2"; shift 2 ;;
        --deepseek-key) DEEPSEEK_KEY="$2"; shift 2 ;;
        --service-allowlist) SERVICE_ALLOWLIST="$2"; shift 2 ;;
        --help|-h) usage; exit 0 ;;
        *) die "未知参数: $1（--help 看帮助）" ;;
    esac
done

# ---------- 1. 探测 ----------

log "ROOT: $ROOT"
log "PREFIX: $PREFIX"
log "USER: $OPSAGENT_USER"
log "PYTHON: $PYTHON_BIN"
log "WITH_WEB: $WITH_WEB | WITH_DEV: $WITH_DEV"
log "DRY_RUN: $DRY_RUN"

ARCH=$(uname -m)
log "Detected arch: $ARCH"

if [[ "$ASSUME_YES" != "1" && "$DRY_RUN" != "1" ]]; then
    echo "继续？（输入 yes）"
    read -r ans
    [[ "$ans" == "yes" ]] || die "用户取消"
fi

# ---------- 2. 系统包（可选） ----------

if [[ "$SKIP_SYSTEM_PACKAGES" != "1" ]]; then
    log "[2/9] 装系统包..."
    run dnf install -y python3 python3-pip python3-devel git gcc gcc-c++ make \
        openssl-devel libffi-devel sudo lsof iproute iputils systemd || \
        warn "部分系统包安装失败（可能不是 dnf 系统）；可重跑加 --skip-system-packages"
fi

# ---------- 3. 检查 Python + venv ----------

log "[3/9] 检查 Python..."
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    if command -v python3 >/dev/null 2>&1; then
        PYTHON_BIN=python3
        log "fallback 到 python3"
    else
        die "找不到 python3.11 / python3，请先装 Python 或指定 --python"
    fi
fi

PY_VER=$($PYTHON_BIN -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
log "Python version: $PY_VER"

# ---------- 4. 创建 venv ----------

log "[4/9] 创建 venv..."
cd "$PREFIX"
run $PYTHON_BIN -m venv .venv
if [[ "$DRY_RUN" != "1" ]]; then
    # shellcheck disable=SC1091
    source .venv/bin/activate
    run python -m pip install --upgrade "pip>=23" setuptools wheel
fi

# ---------- 5. 装依赖（关键：零 Rust / 零 Cython） ----------

log "[5/9] 装 LoongArch 路径依赖..."
if [[ "$DRY_RUN" == "1" ]]; then
    log "  SKIP_CYTHON=1 python -m pip install --no-binary PyYAML,pydantic -r requirements/loongarch.txt"
else
    SKIP_CYTHON=1 python -m pip install --no-binary PyYAML,pydantic \
        -r requirements/loongarch.txt \
        -i https://mirrors.aliyun.com/pypi/simple/ \
        --trusted-host mirrors.aliyun.com
fi

# 项目本身（不重新解析未审计依赖）
log "  安装 ops-agent 自身（--no-deps）..."
if [[ "$DRY_RUN" != "1" ]]; then
    run python -m pip install --no-deps -e .
fi

# ---------- 6. 可选：Web / Dev ----------

if [[ "$WITH_WEB" == "1" ]]; then
    log "[6/9] 装 Web 额外依赖..."
    if [[ "$DRY_RUN" != "1" ]]; then
        # --no-deps 防止 fastapi / uvicorn 把 pydantic-core (Rust) 拉进来
        SKIP_CYTHON=1 python -m pip install --no-deps --no-binary PyYAML,pydantic \
            -r requirements/web.txt \
            -i https://mirrors.aliyun.com/pypi/simple/ \
            --trusted-host mirrors.aliyun.com
        # 然后只装 fastapi / uvicorn 本身（其依赖已在 runtime.txt）
        SKIP_CYTHON=1 python -m pip install --no-deps \
            fastapi uvicorn httpx[sse] jinja2 python-multipart \
            -i https://mirrors.aliyun.com/pypi/simple/ \
            --trusted-host mirrors.aliyun.com
    fi
fi

if [[ "$WITH_DEV" == "1" ]]; then
    log "[6/9] 装开发工具..."
    if [[ "$DRY_RUN" != "1" ]]; then
        SKIP_CYTHON=1 python -m pip install --no-deps --no-binary PyYAML,pydantic \
            -r requirements/dev.txt \
            -i https://mirrors.aliyun.com/pypi/simple/ \
            --trusted-host mirrors.aliyun.com
    fi
fi

# ---------- 7. 受限账户 + sudoers + 审计目录 ----------

if [[ "$SKIP_SUDOERS" != "1" ]]; then
    log "[7/9] 创建受限账户 / 审计目录..."

    if ! id "$OPSAGENT_USER" >/dev/null 2>&1; then
        run useradd -r -m -d "/var/lib/$OPSAGENT_USER" -s /bin/bash "$OPSAGENT_USER"
    fi

    run mkdir -p /var/lib/ops-agent /var/log/ops-agent /etc/ops-agent
    run chown -R "$OPSAGENT_USER:$OPSAGENT_USER" /var/lib/ops-agent /var/log/ops-agent /etc/ops-agent
    run chmod 0750 /var/lib/ops-agent /var/log/ops-agent /etc/ops-agent

    # sudoers 白名单（仅 systemctl restart 特定服务）
    # 默认空 = 不允许 restart；必须显式 --service-allowlist 才能用
    ALLOW=""
    if [[ -n "$SERVICE_ALLOWLIST" ]]; then
        # 转义逗号 → 空格，并去掉前导/尾随空白
        ALLOW=$(echo "$SERVICE_ALLOWLIST" | tr ',' ' ' | xargs)
    fi

    SUDOERS_FILE="/etc/sudoers.d/$OPSAGENT_USER"
    SUDOERS_TMP=$(mktemp)
    # 注意：systemctl restart 后留空格，匹配空字符串时 sudoers 不允许
    cat > "$SUDOERS_TMP" <<EOF
# ops-agent 受限账户 sudoers 白名单（自动生成 by install-loongarch.sh）
Defaults:$OPSAGENT_USER !requiretty
$OPSAGENT_USER ALL=(root) NOPASSWD: /usr/bin/systemctl status *
$OPSAGENT_USER ALL=(root) NOPASSWD: /usr/bin/systemctl restart ${ALLOW:-__none__}
$OPSAGENT_USER ALL=(root) NOPASSWD: /usr/bin/journalctl *
EOF
    run chmod 0440 "$SUDOERS_TMP"
    run mv "$SUDOERS_TMP" "$SUDOERS_FILE"
    log "  sudoers 已写入: $SUDOERS_FILE（白名单 service: $ALLOW）"

    # 写 env 模板
    ENV_FILE="/etc/ops-agent/env"
    ENV_TMP=$(mktemp)
    cat > "$ENV_TMP" <<EOF
# ops-agent 生产启动环境（自动生成）
OPSAGENT_CONFIG=$PREFIX/configs/deepseek.yaml
OPSAGENT_DEEPSEEK_TRANSPORT=opsagent_httpx
OPSAGENT_EXECUTOR_ACCOUNT=$OPSAGENT_USER
OPSAGENT_AUDIT_DB=/var/lib/ops-agent/audit.db
OPSAGENT_AUDIT_JSONL=/var/log/ops-agent/audit.jsonl
OPSAGENT_PLAN_DB=/var/lib/ops-agent/plans.db
DEEPSEEK_API_KEY=
EOF
    run chmod 0640 "$ENV_TMP"
    run chown "$OPSAGENT_USER:$OPSAGENT_USER" "$ENV_TMP"
    run mv "$ENV_TMP" "$ENV_FILE"

    # 写 DeepSeek key（如果提供）
    if [[ -n "$DEEPSEEK_KEY_FILE" && -f "$DEEPSEEK_KEY_FILE" ]]; then
        KEY=$(cat "$DEEPSEEK_KEY_FILE")
        if [[ -n "$KEY" ]]; then
            sed -i "s|^DEEPSEEK_API_KEY=.*|DEEPSEEK_API_KEY=$KEY|" "$ENV_FILE"
            log "  DeepSeek key 已写入 $ENV_FILE"
        fi
    elif [[ -n "$DEEPSEEK_KEY" ]]; then
        sed -i "s|^DEEPSEEK_API_KEY=.*|DEEPSEEK_API_KEY=$DEEPSEEK_KEY|" "$ENV_FILE"
        warn "DEEPSEEK_KEY 明文传入，可能在 shell history 中可见"
    fi

    # 审计 HMAC key
    if [[ ! -f "$AUDIT_HMAC_KEY_FILE" ]]; then
        HMAC_TMP=$(mktemp)
        head -c 32 /dev/urandom | base64 > "$HMAC_TMP"
        run chmod 0640 "$HMAC_TMP"
        run chown "$OPSAGENT_USER:$OPSAGENT_USER" "$HMAC_TMP"
        run mv "$HMAC_TMP" "$AUDIT_HMAC_KEY_FILE"
        log "  审计 HMAC key 已生成: $AUDIT_HMAC_KEY_FILE"
    fi
fi

# ---------- 8. 自检 ----------

log "[8/9] 跑自检..."
if [[ "$DRY_RUN" != "1" ]]; then
    source .venv/bin/activate

    # import 自检
    python -c "from core.llm_client import AsyncLLMClient; print('  [OK] core.llm_client')" || die "llm_client import 失败"
    python -c "from core.compat import BaseModel; print('  [OK] core.compat')" || die "compat import 失败"
    python -c "from tools.mcp_stdio_native import MCPServer; print('  [OK] mcp_stdio_native')" || die "mcp_stdio_native import 失败"

    # 单元测试
    if [[ "$WITH_DEV" == "1" ]]; then
        run python -m pytest tests/test_skill_runner.py tests/test_scenarios.py -q -p no:cacheprovider || warn "部分测试失败"
    fi

    # 受限账户自检
    if [[ "$SKIP_SUDOERS" != "1" ]]; then
        sudo -u "$OPSAGENT_USER" test -r /var/lib/ops-agent && log "  [OK] 受限账户可读审计目录" || warn "受限账户读权限有问题"
    fi
fi

# ---------- 9. 完成 ----------

log "[9/9] 安装完成 ✅"
log ""
log "启动 Web："
log "  sudo -u $OPSAGENT_USER bash $PREFIX/scripts/ops-agent.sh web --env-file /etc/ops-agent/env"
log ""
log "启动 TUI："
log "  sudo -u $OPSAGENT_USER bash -c 'set -a; source /etc/ops-agent/env; set +a; \\"
log "      $PREFIX/.venv/bin/ops-agent tui'"
log ""
log "跑测试（仅在 --with-dev 模式下可用）："
log "  $PREFIX/.venv/bin/pytest tests/ -v"