# ops-agent LoongArch 部署手册（零 Rust 路径）

> Date: 2026-07-19
> Spec: `mydocs/specs/2026-07-19-loongarch-zero-rust-adoption.md`
> Package: `ops-agent-kylin-20260719-p1-loongarch.zip`（构建中）
> 目标：LoongArch64 / Kylin V10/V11 / UOS / Loongnix Old World

---

## 1. 核心承诺

**零 Rust、零 Cython、零编译**。`pip install -r requirements/loongarch.txt` 在 LoongArch Old World 上**秒装**。

具体不装：

| 包 | 原因 | 替代 |
|---|---|---|
| `openai` | 依赖 `jiter`（Rust） | `core/llm_client.py`（httpx 自写） |
| `mcp` SDK | 拉 `pydantic-core`（Rust） | `tools/mcp_stdio_native.py`（纯 stdlib） |
| `pydantic-core` / `pydantic v2` | Rust | `pydantic>=1.10.13,<2`（纯 Python） |
| `orjson` | Rust | Python 内置 `json` |
| `cryptography` | C/Rust 混合 | 用 `httpx` + `pyyaml` 替代加密场景 |
| `uvicorn[standard]` | 拉 `uvloop`（Rust） | `uvicorn` 标准版 |
| `ruff` / `black` / `isort` | Rust | 仅开发机装 |

---

## 2. 部署布局

```
/opt/ops-agent              ← 安装目录（生产）
/etc/ops-agent/env          ← 启动环境（含 DEEPSEEK_API_KEY）
/var/lib/ops-agent          ← SQLite（audit / plans / tasks）
/var/log/ops-agent          ← JSONL 审计
opsagent (uid 9100)         ← 受限账户
```

**禁止** 把 ops-agent 装到 `/home/<user>/ops-agent` 然后 `sudo -u opsagent` 启动——会触发文件权限问题。

---

## 3. 一键部署

```bash
# 1. 把源码放到 /opt/ops-agent
sudo install -d -m 0755 /opt/ops-agent
sudo rsync -a --delete ./ /opt/ops-agent/
cd /opt/ops-agent

# 2. Dry-run（先看会跑什么）
sudo bash scripts/install-loongarch.sh --dry-run --yes

# 3. 正式安装
sudo bash scripts/install-loongarch.sh --yes

# 4. 装 Web 额外依赖（可选）
sudo bash scripts/install-loongarch.sh --yes --with-web

# 5. 装开发工具（仅调试用）
sudo bash scripts/install-loongarch.sh --yes --with-dev
```

`--yes` 选项：

| 选项 | 作用 |
|---|---|
| `--yes` | 非交互执行 |
| `--dry-run` | 只打印命令不执行 |
| `--prefix PATH` | 自定义安装目录（默认当前） |
| `--user USER` | 受限账户名（默认 opsagent） |
| `--python PATH` | Python 解释器（默认 python3.11） |
| `--with-web` | 装 FastAPI + uvicorn |
| `--with-dev` | 装 pytest / pytest-asyncio |
| `--skip-system-packages` | 跳过 `dnf install` |
| `--skip-sudoers` | 跳过账户/审计目录创建 |
| `--deepseek-key-file FILE` | 从文件读 DEEPSEEK_API_KEY |
| `--service-allowlist LIST` | sudoers systemctl 白名单 service 名 |

---

## 4. 启动

### 4.1 Web 控制台

```bash
sudo -u opsagent bash /opt/ops-agent/scripts/ops-agent.sh web \
    --env-file /etc/ops-agent/env

# 默认监听 127.0.0.1:8000；可改：
sudo -u opsagent bash -c '
    export OPS_WEB_HOST=0.0.0.0
    export OPS_WEB_PORT=8000
    /opt/ops-agent/.venv/bin/uvicorn api.app:create_app --factory \
        --host 0.0.0.0 --port 8000
'
```

浏览器 `http://<kylin-ip>:8000/`。

### 4.2 TUI（prompt_toolkit + rich）

```bash
sudo -u opsagent bash -c 'set -a; source /etc/ops-agent/env; set +a; \
    /opt/ops-agent/.venv/bin/ops-agent agent'
```

输入 `/help` 看命令；`/tools list` 列出可用工具；`/load-skill disk-cleanup` 加载 skill。

### 4.3 MCP stdio server（自建，零依赖）

```bash
# 给 Claude Desktop / 其他 MCP 客户端配：
{
  "mcpServers": {
    "ops-agent": {
      "command": "/opt/ops-agent/.venv/bin/python",
      "args": ["-m", "tools.mcp_stdio_native"]
    }
  }
}
```

或本地直接跑：
```bash
echo '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26"}}' \
    | /opt/ops-agent/.venv/bin/python -m tools.mcp_stdio_native
```

### 4.4 工具与安全检查

```bash
# 列出已注册工具
sudo -u opsagent bash -c 'set -a; source /etc/ops-agent/env; set +a; \
    /opt/ops-agent/scripts/ops-agent.sh tools list'

# 测试安全管道
sudo -u opsagent bash -c 'set -a; source /etc/ops-agent/env; set +a; \
    /opt/ops-agent/scripts/ops-agent.sh safety test "rm -rf /"'
# 应输出 BashSecurityValidator / IntentClassifier / PermissionManager 三层判定
```

---

## 5. 手工部署（脚本失败的兜底）

```bash
sudo dnf install -y python3 python3-pip python3-devel git gcc gcc-c++ make \
    openssl-devel libffi-devel sudo lsof iproute iputils systemd

cd /opt/ops-agent
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade "pip>=23" setuptools wheel

# 关键：避开 Rust / Cython
SKIP_CYTHON=1 python -m pip install --no-binary PyYAML,pydantic -r requirements/loongarch.txt
python -m pip install --no-deps -e .

# Web 可选
SKIP_CYTHON=1 python -m pip install --no-binary PyYAML,pydantic -r requirements/web.txt
python -m pip install --no-deps -e '.[web]'
```

---

## 6. 验收命令

```bash
# 1. import 自检
cd /opt/ops-agent
sudo -u opsagent /opt/ops-agent/.venv/bin/python -c "
from core.llm_client import AsyncLLMClient
from core.compat import BaseModel
from tools.mcp_stdio_native import MCPServer
print('all OK')
"

# 2. 测试（需要 --with-dev）
sudo -u opsagent /opt/ops-agent/.venv/bin/pytest tests/test_skill_runner.py \
    tests/test_scenarios.py tests/test_llm_client.py tests/test_mcp_stdio_native.py \
    -q -p no:cacheprovider

# 3. 受限账户自检
sudo -u opsagent test -r /var/lib/ops-agent
sudo -l -U opsagent | head    # 应只看到 systemctl status/restart 白名单

# 4. 端到端（需要 DEEPSEEK_API_KEY）
export DEEPSEEK_API_KEY=sk-xxxx
python -m scenarios.scenario_a_proactive --threshold 80 \
    --output /var/log/ops-agent/scenarios/a1
python -m scenarios.scenario_b_reactive --query "check disk usage" \
    --output /var/log/ops-agent/scenarios/b1
```

---

## 7. 故障排查

| 现象 | 原因 | 处理 |
|---|---|---|
| `pip install` 装上 jiter / pydantic-core | 用了错误的 requirements 文件 | 检查是否 `-r requirements/loongarch.txt`；不要直接 `pip install openai` |
| `openai` 找不到 | 没装或 import 路径错 | 我们的 `core/llm_client.py` 自写 httpx 客户端；不要装 openai |
| mcp SDK 报错 | 误装 `.[mcp-extra]` | LoongArch 不要装 `mcp`；用 `tools/mcp_stdio_native.py` |
| Web 起不来 / 报 uvicorn 错 | 没装 `--with-web` | 重跑 `install-loongarch.sh --yes --with-web` |
| `opsagent` 账户找不到 | 用了 `--skip-sudoers` | 不跳过；或手动 `useradd opsagent` |
| `Permission denied` on /var/lib/ops-agent | 目录权限错 | `chown -R opsagent:opsagent /var/lib/ops-agent` |
| LLM 调用 401 | DEEPSEEK_API_KEY 没设 | 编辑 `/etc/ops-agent/env`；或重跑 `--deepseek-key-file` |
| 旧 env 文件 key 错 | 之前误传 | 重跑 `prod-env` 或手动编辑 `/etc/ops-agent/env` |

---

## 8. 与 long-agent 的关系

本 spec 直接借鉴 long-agent 的 `install-loongarch.sh` 架构：

| 项 | long-agent | ops-agent |
|---|---|---|
| 默认路径 | `requirements-loongarch.txt` | `requirements/loongarch.txt` |
| Pydantic | `>=1.10.13,<2` | `>=1.10.13,<2` |
| PyYAML | `--no-binary PyYAML,pydantic` | `--no-binary PyYAML,pydantic` |
| 跳过 | `openai / anthropic / mcp / jiter / pydantic-core` | `openai / mcp / jiter / pydantic-core / orjson` |
| LLM 客户端 | `deepseek_httpx` | `core/llm_client.py` |
| 受限账户 | `kyagent` | `opsagent` |
| 部署目录 | `/opt/kyagent` | `/opt/ops-agent` |
| 配置目录 | `/etc/kyagent/env` | `/etc/ops-agent/env` |
| 审计目录 | `/var/{lib,log}/kyagent` | `/var/{lib,log}/ops-agent` |

---

**部署手册结束。**