# SDD Spec: ops-agent LoongArch 零 Rust 路径改造

> Spec type: `Feature Spec`
> Project: `ops-agent`
> Date: 2026-07-19
> Branch: `feature/loongarch-zero-rust-adoption`（从 `feature/windows-ops-p1` 拉出）
> Depends on: `mydocs/specs/2026-07-19-windows-ops-p1-design.md`
> Reference: https://github.com/chuali-zi/long-agent/blob/main/docs/deployment/loongarch.md
> Current phase: `Research → Plan`
> Approval status: 由 Goal 任务批准（`/goal` 2026-07-19）

本 spec 把 ops-agent 改造为 long-agent 风格的「**零 Rust / LoongArch Old World 友好**」架构，解决 `jiter / pydantic-core / orjson / openai / mcp` 在 LoongArch64 上缺 wheel / 编不过的问题。

---

## 0. Open Questions

- [x] 不引入 `openai` 包：用 httpx 直调 DeepSeek OpenAI-compatible API（`deepseek_httpx` 模式）。
- [x] 不引入 `pydantic-core`（即 pydantic v2）：用 `pydantic>=1.10.13,<2` 纯 Python 路径。
- [x] 不引入 `PyYAML` C 扩展：用 `--no-binary PyYAML,pydantic` + `SKIP_CYTHON=1`。
- [x] 不引入官方 `mcp` SDK：自建 MCP stdio server（JSON-RPC over stdio），wire 协议不变。
- [x] 不引入 `jiter` / `orjson`：用 Python 内置 `json` + 自写兼容层。
- [x] 部署布局改 `/opt/ops-agent` + `/etc/ops-agent/env` + `/var/{lib,log}/ops-agent`，受限用户 `opsagent`。
- [x] MCP 客户端依然能调外部 MCP server（stdio 或 SSE），不破坏现有 `tools/mcp_client.py`。

---

## 1. Requirements (Context)

### Goal

让 ops-agent 在 LoongArch Old World + Kylin V10/V11 上**零编译秒装**，同时保留 Web 控制台、TUI、Agent Loop、安全管道、MCP 接入、Skill 系统、Scenarios A/B/C 等所有能力。

### In-Scope

1. **httpx LLM 客户端**（`core/llm_client.py`）：替代 `openai.AsyncOpenAI`，覆盖 chat completions + tools + 流式 + DeepSeek-compatible 协议。
2. **pydantic v1 兼容层**（`core/compat.py`）：用 `pydantic>=1.10.13,<2`，不依赖 `pydantic-core`。
3. **需求拆分**：
   - `requirements/runtime.txt` — 最小运行时（httpx + pydantic v1 + pyyaml + aiosqlite + croniter + python-dotenv + rich + prompt_toolkit + anyio）
   - `requirements/web.txt` — Web 控制台（fastapi + uvicorn + httpx[sse] + jinja2）
   - `requirements/dev.txt` — 开发工具（pytest + pytest-asyncio + ruff + black + isort）
   - `requirements/loongarch.txt` — LoongArch 默认路径，**不包含** Rust 包
4. **MCP 自建 stdio server**（`tools/mcp_stdio_native.py`）：JSON-RPC over stdio，wire 协议兼容官方 SDK，零依赖。
5. **MCP 客户端保留**：现有 `tools/mcp_client.py` 用 httpx-SSE 模式继续工作（与自建 server 兼容）。
6. **安装脚本**：`scripts/install-loongarch.sh`，照搬 long-agent 风格：
   - 检查 uname/Python/venv
   - 装系统包（python3-venv / gcc / lsof / iproute）
   - 装 venv
   - 装 `requirements/loongarch.txt`
   - `pip install --no-deps -e .`
   - 创建 `opsagent` 受限账户 + sudoers
   - 写 `/etc/ops-agent/env`
   - 创建 `/var/{lib,log}/ops-agent` 审计目录
   - 跑 import / tools / safety 自检
7. **生产启动脚本**：`scripts/ops-agent.sh`，从 `/etc/ops-agent/env` 读 key，启动 Web 或 TUI。
8. **保持现有能力**：
   - Skill 系统（disk-cleanup / log-analysis / process-management）
   - Scenario A/B/C 编排
   - Web readonly Agent（per 2026-07-16 spec）
   - AuditLogger / PermissionManager / IntentClassifier
   - CircuitBreaker / ErrorRecovery

### Out-of-Scope

- 不改 Web 前端（React + Vite 已在 `feature/windows-ops-p1` 验证过）
- 不改 audit / task_manager / state_store
- 不实现 F-07 L2/L3 快照（仍 planned）
- 不实现 F-11 Cron 调度器（仍 planned）
- 不改 DOC-21 方向（`codex-doc21-m1-execute-20260718` 仍独立）

### 1.1 User-visible behavior

```bash
# 一键 LoongArch 部署（与 long-agent 同风格）
cd /opt/ops-agent
sudo bash scripts/install-loongarch.sh --yes

# 启动 Web
sudo -u opsagent bash /opt/ops-agent/scripts/ops-agent.sh web \
    --env-file /etc/ops-agent/env

# 启动 TUI
sudo -u opsagent bash -c 'set -a; source /etc/ops-agent/env; set +a; \
    /opt/ops-agent/.venv/bin/ops-agent tui'

# 跑测试（纯 Python 包，秒装）
sudo -u opsagent /opt/ops-agent/.venv/bin/pytest tests/ -v
```

### 1.2 Hard safety gates

1. **不引入 Rust 依赖**：所有 `requirements/*.txt` 不得包含 `jiter / pydantic-core / orjson / cryptography` 等含 Rust/C 扩展的包，除非明确标 `[optional]` 且默认不装。
2. **HTTP API key 只来自环境变量**：不得从 YAML / 项目文件读取 `DEEPSEEK_API_KEY`。
3. **受限账户**：`opsagent` 默认不能 `sudo` 任意命令，只能用 sudoers 白名单内的 `systemctl restart` 等。
4. **审计日志路径必须可写**：否则启动失败而非静默运行。
5. **自检**：`install-loongarch.sh` 完成后必须跑 import / tools / safety / 受限账户测试，全部通过。

### 1.3 Context Sources

- **Reference**: https://github.com/chuali-zi/long-agent/blob/main/docs/deployment/loongarch.md（核心思路来源）
- **Current code**: `core/agent_loop.py`（用 `AsyncOpenAI`）、`tools/registry.py`、`tools/mcp_client.py`
- **Existing specs**: `mydocs/specs/2026-07-19-windows-ops-p1-design.md` + `2026-07-16-web-readonly-agent-service-design.md`
- **Pain point**: 当前 `openai>=1.30` 依赖 `jiter>=0.10`（Rust）；LoongArch64 无预编译 wheel
- **PROJECT_KNOWLEDGE.md**: 现有模块状态 + s01-s19 映射

### 1.4 Codemap Used

- Codemap mode: `feature drill-down`
- Codemap ref: `mydocs/codemap/2026-07-05_19-43_ops-agent项目总图.md`
- 新增节点：
  - `core/llm_client.py` → 替代 `openai.AsyncOpenAI`
  - `core/compat.py` → pydantic v1 兼容层
  - `tools/mcp_stdio_native.py` → 自建 MCP stdio server
  - `scripts/install-loongarch.sh` → 一键部署
  - `scripts/ops-agent.sh` → 生产启动
  - `requirements/{runtime,web,dev,loongarch}.txt`
- 改动节点：
  - `core/agent_loop.py` → 1 行 import 替换
  - `pyproject.toml` → 依赖分组 + optional extras
  - `ops_agent_cli.py` → env 加载 + `opsagent` 用户路径

### 1.5 Minimum Chaos Unit Assessment

- **Final Goal**: 在 LoongArch Old World / New World 都能秒装的 ops-agent
- **Current Task Unit**: 零 Rust 路径改造（httpx LLM + pydantic v1 + 自建 MCP）
- **Why small enough**: 改动集中在 core/ + requirements/ + scripts/，业务代码不动；现有 64 测试 + 87 既有测试需保持全绿
- **Verification Evidence**: install-loongarch.sh dry-run + 真机跑通；LoongArch Old World 模拟环境跑测试
- **Failure / Rework Plan**: pydantic v1 不支持某些 v2 特性 → 写 compat 层；MCP wire 协议不兼容 → 单元测试覆盖
- **Model Autonomy Space**: 可调整实现细节，但不得引入 Rust 依赖、不得破坏 Web readonly agent、不得跳 AuditLogger

---

## 2. Research Findings

### 2.1 long-agent 的核心做法

从 `requirements-loongarch.txt`（5 个包）+ `install-loongarch.sh` 总结：

```text
pydantic>=1.10.13,<2          ← 避开 pydantic-core（Rust）
PyYAML>=6.0.1,<7              ← 用 --no-binary 装纯 Python
typer>=0.12
rich>=13.7
prompt_toolkit>=3.0,<4
httpx>=0.23.0,<0.28           ← 直调 DeepSeek，不装 openai
```

安装参数：

```bash
SKIP_CYTHON=1 pip install --no-binary PyYAML,pydantic -r requirements-loongarch.txt
pip install --no-deps -e .    ← 项目本身不重新解析依赖
```

显式排除：`openai / anthropic / mcp / jiter / pydantic-core / uvicorn[standard]`。

### 2.2 MCP 兼容策略

long-agent 自建 MCP stdio server，wire 协议仍按 MCP 规范（JSON-RPC 2.0 + initialize / tools/list / tools/call），不依赖官方 `mcp` Python 包。

**对 ops-agent 的影响**：
- ✅ 现有 `tools/mcp_server.py` 用 FastMCP（mcp SDK），**需要重写**或保留为可选依赖
- ✅ 现有 `tools/mcp_client.py` 走 stdio subprocess + JSON-RPC，**不需要改**
- ✅ Web 控制台可通过 SSE + JSON-RPC 接 MCP server（MCP 2025-03-26 spec 兼容）

### 2.3 部署布局

long-agent：
```
/opt/kyagent           ← 安装目录
/etc/kyagent/env       ← 启动环境（含 API key）
/var/lib/kyagent       ← SQLite 审计 DB
/var/log/kyagent       ← JSONL 审计日志
kyagent                ← 受限账户（uid 固定）
```

ops-agent 应改为：
```
/opt/ops-agent         ← 安装目录
/etc/ops-agent/env     ← 启动环境
/var/lib/ops-agent     ← SQLite 审计 DB / TaskManager
/var/log/ops-agent     ← JSONL 审计日志
opsagent               ← 受限账户（替代 ops-reader/ops-writer）
```

### 2.4 关键决策矩阵

| 当前 | 改为 | 原因 |
|---|---|---|
| `openai >= 1.30` | 移除；自写 httpx 客户端 | 依赖 jiter (Rust) |
| `pydantic-core`（v2） | `pydantic v1` 纯 Python | pydantic-core 是 Rust |
| `PyYAML` C 扩展 | `--no-binary PyYAML` | libyaml 在 LoongArch 缺 |
| `mcp` SDK | 自建 stdio server（无依赖） | mcp SDK 拉一堆 C/Rust |
| `tools/mcp_server.py`（FastMCP） | `tools/mcp_stdio_native.py`（纯 stdlib） | 不依赖 mcp 包 |
| `/home/user/ops-agent` | `/opt/ops-agent` + sudo | 部署规范 |
| 启动配置内嵌 | `/etc/ops-agent/env` 外部化 | 运维标准 |
| `ops-reader/writer` 双用户 | 单 `opsagent` 受限账户 | 简化 + sudoers 白名单 |

### 2.5 风险矩阵

| Risk | Impact | Control |
|---|---|---|
| pydantic v1 缺某些 v2 特性 | 中 | compat 层补齐（BaseModel 行为一致） |
| httpx 与 openai SDK 语义差 | 中 | 单元测试覆盖；CRUD 字段对齐 |
| MCP wire 协议细微差异 | 高 | 单元测试覆盖 initialize/tools/list/tools/call |
| /opt 写入权限 | 中 | install 脚本要求 root |
| opsagent 账户 ID 冲突 | 低 | 选 9100（避开 kyagent 的 9001/9002 模式） |
| SKIP_CYTHON 影响其它包 | 低 | 仅 PyYAML/pydantic 受影响；测试覆盖 |

---

## 3. Innovate (Options & Decision)

### Option A：保留 openai SDK，让 pip 编译 jiter

- Pros：代码 0 改动
- Cons：LoongArch64 编不过（用户的真实问题）

### Option B：httpx 自写客户端 + 移除 openai

- Pros：零 Rust；功能等价；现有测试无须改协议
- Cons：约 200 行新代码；pydantic v1 兼容层要写

### Option C：用 SDK 但跳过 jiter（`--no-deps`）

- Pros：少量代码
- Cons：openai 库内部很多地方 `import jiter`，fallback 路径不全；测试时容易踩坑

**Decision: Option B**。这是 long-agent 已验证的方案，风险可控，单元测试覆盖到位。

### MCP 选项

### Option A：保留 FastMCP（mcp SDK）

- Pros：现有代码 0 改动
- Cons：mcp SDK 拉一堆包（含 Rust）

### Option B：自建 stdio MCP server

- Pros：零依赖；wire 协议兼容
- Cons：约 150 行代码；需要 MCP 协议规范知识

**Decision: Option B**（与 long-agent 一致）。

---

## 4. Plan (Contract)

### 4.1 File Changes

| 文件 | 类型 | 作用 |
|---|---|---|
| `requirements/runtime.txt` | new | 最小运行时依赖（无 Rust） |
| `requirements/web.txt` | new | Web 控制台依赖 |
| `requirements/dev.txt` | new | 开发工具 |
| `requirements/loongarch.txt` | new | LoongArch 默认路径（继承 runtime） |
| `core/llm_client.py` | new | httpx-based LLM 客户端 |
| `core/compat.py` | new | pydantic v1 / v2 兼容层 |
| `tools/mcp_stdio_native.py` | new | 自建 MCP stdio server |
| `core/agent_loop.py` | modify | 1 行 import 替换 |
| `tools/mcp_server.py` | modify | 保留 FastMCP 实现但包为可选 |
| `pyproject.toml` | modify | 依赖分组 + extras |
| `scripts/install-loongarch.sh` | new | 一键部署（仿 long-agent） |
| `scripts/ops-agent.sh` | new | 生产启动 |
| `mydocs/specs/2026-07-19-loongarch-deployment-guide.md` | new | LoongArch 部署文档 |
| `tools/build_kylin_package.py` | modify | 排除 `requirements/loongarch.txt` 中的开发工具 |
| `mydocs/specs/2026-07-19-windows-ops-p1-design.md` | modify | 反向同步到本 spec |

### 4.2 LLM 客户端签名

```python
# core/llm_client.py
from typing import Any, AsyncIterator, Optional

class AsyncLLMClient:
    """httpx-based replacement for openai.AsyncOpenAI.

    DeepSeek / Qwen3 / 任何 OpenAI-compatible API 都可用。
    """
    def __init__(self, *, api_key: str, base_url: str,
                 timeout: float = 60.0) -> None: ...

    @property
    def chat(self) -> "ChatCompletions": ...

    async def close(self) -> None: ...


class ChatCompletions:
    async def create(
        self,
        *,
        model: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        tool_choice: Any | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        stream: bool = False,
    ) -> "_CompletionResponse | AsyncIterator[_Chunk]": ...


class _CompletionResponse:
    id: str
    model: str
    choices: list[_Choice]
    usage: dict | None


class _Choice:
    index: int
    message: _Message
    finish_reason: str | None


class _Message:
    role: str
    content: str
    tool_calls: list[_ToolCall] | None
```

业务代码改 1 行：

```python
# core/agent_loop.py
try:
    from openai import AsyncOpenAI  # noqa: F401
    # 优先 openai SDK
except ImportError:
    from core.llm_client import AsyncOpenAI  # 兜底：httpx 自写
```

### 4.3 MCP stdio 自建 server 签名

```python
# tools/mcp_stdio_native.py
class MCPServer:
    """JSON-RPC 2.0 over stdio, MCP wire 协议兼容。"""

    def __init__(self, name: str, version: str,
                 tools: list[dict]) -> None: ...

    async def run_stdio(self) -> None: ...

    async def handle_request(self, req: dict) -> dict: ...

    def _tool_list(self) -> list[dict]: ...
    def _tool_call(self, name: str, args: dict) -> dict: ...
```

支持的 MCP method：
- `initialize`
- `tools/list`
- `tools/call`
- `notifications/initialized`
- `ping`

### 4.4 requirements 拆分

```text
# requirements/runtime.txt
pydantic>=1.10.13,<2
PyYAML>=6.0.1,<7
httpx>=0.23.0,<0.28
aiosqlite>=0.20
croniter>=2.0
python-dotenv>=1.0
rich>=13.7
prompt_toolkit>=3.0,<4
anyio>=4.0

# requirements/web.txt
fastapi>=0.110
uvicorn>=0.27
httpx[sse]>=0.27
jinja2>=3.1
python-multipart>=0.0.7

# requirements/dev.txt
pytest>=8.0
pytest-asyncio>=0.23
pytest-cov>=4.1
httpx>=0.27
ruff>=0.4
black>=24
isort>=5.13

# requirements/loongarch.txt
-r runtime.txt
# 注：LoongArch 不强制 -r web.txt，按需加
```

### 4.5 安装脚本骨架（仿 long-agent）

```bash
#!/usr/bin/env bash
# scripts/install-loongarch.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PREFIX="${KYAGENT_INSTALL_PREFIX:-$ROOT}"
OPSAGENT_USER="${OPSAGENT_USER:-opsagent}"
PYTHON_BIN="${PYTHON_BIN:-python3.11}"

ASSUME_YES=0
DRY_RUN=0
WITH_WEB=0
DEEPSEEK_KEY_FILE=""
AUDIT_HMAC_KEY_FILE="${OPSAGENT_AUDIT_HMAC_KEY_FILE:-/etc/ops-agent/audit-hmac.key}"

usage() { ... }

log() { printf '[ops-agent-loongarch] %s\n' "$*"; }
die() { printf '[ops-agent-loongarch][ERROR] %s\n' "$*" >&2; exit 1; }

# 1. 架构探测
ARCH=$(uname -m)
log "Detected arch: $ARCH"

# 2. 系统包
sudo dnf install -y python3 python3-pip python3-devel git gcc gcc-c++ make \
    openssl-devel libffi-devel sudo lsof iproute iputils systemd || true

# 3. 检查 Python + venv
$PYTHON_BIN -m venv .venv
source .venv/bin/activate
pip install --upgrade "pip>=23" setuptools wheel

# 4. 装依赖（关键：避免 Rust / Cython）
SKIP_CYTHON=1 pip install --no-binary PyYAML,pydantic -r requirements/loongarch.txt
pip install --no-deps -e .

# 5. Web extra（可选）
if [[ "$WITH_WEB" == "1" ]]; then
    SKIP_CYTHON=1 pip install --no-binary PyYAML,pydantic -r requirements/web.txt
    pip install --no-deps -e '.[web]'
fi

# 6. 受限账户 + sudoers
if ! id opsagent &>/dev/null; then
    sudo useradd -r -m -d /var/lib/opsagent -s /bin/bash opsagent
fi
sudo mkdir -p /var/{lib,log}/ops-agent /etc/ops-agent
sudo chown -R opsagent:opsagent /var/{lib,log}/ops-agent /etc/ops-agent

# 7. /etc/ops-agent/env
cat | sudo tee /etc/ops-agent/env <<'EOF'
OPSAGENT_CONFIG=/opt/ops-agent/configs/deepseek.yaml
OPSAGENT_DEEPSEEK_TRANSPORT=opsagent_httpx
OPSAGENT_EXECUTOR_ACCOUNT=opsagent
OPSAGENT_AUDIT_DB=/var/lib/ops-agent/audit.db
OPSAGENT_AUDIT_JSONL=/var/log/ops-agent/audit.jsonl
OPSAGENT_PLAN_DB=/var/lib/ops-agent/plans.db
EOF

# 8. 自检
.venv/bin/python -c "from core.llm_client import AsyncLLMClient; print('LLM OK')"
.venv/bin/python -c "from tools.mcp_stdio_native import MCPServer; print('MCP OK')"
.venv/bin/python -m pytest tests/test_skill_runner.py tests/test_scenarios.py -q
```

### 4.6 Implementation Checklist

- [ ] 1. 拆分 `requirements/*.txt`（runtime / web / dev / loongarch）
- [ ] 2. 改 `pyproject.toml` 把可选依赖分组
- [ ] 3. 写 `core/llm_client.py`（httpx 客户端，覆盖 chat + tools + stream）
- [ ] 4. 写 `core/compat.py`（pydantic v1 兼容层）
- [ ] 5. 改 `core/agent_loop.py` 1 行 import 替换
- [ ] 6. 写 `tools/mcp_stdio_native.py`（自建 MCP stdio server）
- [ ] 7. 把 `tools/mcp_server.py`（FastMCP）改为可选依赖
- [ ] 8. 写 `scripts/install-loongarch.sh`
- [ ] 9. 写 `scripts/ops-agent.sh`（生产启动）
- [ ] 10. 写 `mydocs/specs/2026-07-19-loongarch-deployment-guide.md`
- [ ] 11. 跑测试（保留 64 + 87 全绿）
- [ ] 12. 改 `tools/build_kylin_package.py` 反映新结构
- [ ] 13. 重打包 `ops-agent-kylin-20260719-p1-loongarch.zip`
- [ ] 14. 反向同步本 spec（Review Verdict + Change Log）

### 4.7 Done Contract

1. `pip install -r requirements/loongarch.txt` **不引入** jiter / pydantic-core / orjson / mcp / openai。
2. `core/llm_client.py` 在无 `openai` 包环境下能被 `import`，且能调 DeepSeek 真实 API 返回正确结构。
3. `tools/mcp_stdio_native.py` 实现 initialize / tools/list / tools/call / ping 四种 method。
4. `core/agent_loop.py` 跑现有 87 既有测试 + 64 新测试 + MCP stdio 新测试，**全部 PASS**。
5. `scripts/install-loongarch.sh --dry-run --yes` 在 Linux x86_64 + LoongArch64 上 dry-run 通过。
6. `scripts/install-loongarch.sh --yes` 在 x86_64 VM 真机跑通：装包 + 创建账户 + 写 env + 自检全过。
7. `scripts/ops-agent.sh web --env-file /etc/ops-agent/env` 能启动 Web 控制台。
8. `scripts/ops-agent.sh tui` 能进入 TUI。
9. 受限账户 `opsagent` 不能 sudo 任意命令（白名单验证）。
10. `requirements/loongarch.txt` 显式列出每个包的"为什么需要"注释。
11. README 增加"零 Rust 部署"章节。
12. 重打包的 zip 在 x86_64 Linux 上 `pip install -r requirements.txt` 秒装（实测 < 30s）。

### 4.8 Validation

```bash
# 1. 验证无 Rust 包
grep -E "jiter|pydantic-core|orjson|openai|mcp|cryptography" requirements/*.txt
# 应为空（或仅在 web.txt 的 [sse] extra 中）

# 2. 验证 import
python -c "
from core.llm_client import AsyncLLMClient
from core.compat import BaseModel
from tools.mcp_stdio_native import MCPServer
print('all imports OK')
"

# 3. 单元测试
pytest tests/test_skill_runner.py tests/test_scenarios.py -q

# 4. 集成测试（需要 API key）
pytest tests/test_agent_service.py tests/test_web_api.py -q

# 5. 端到端：场景 + LLM
export DEEPSEEK_API_KEY=sk-xxxx
python -m scenarios.scenario_b_reactive --query "test" --output /tmp/b1

# 6. 安装脚本 dry-run
bash scripts/install-loongarch.sh --dry-run --yes

# 7. 打包
python tools/build_kylin_package.py --output ops-agent-kylin-20260719-p1-loongarch.zip
```

### 4.9 Approval Gate

- 本 spec 由 `/goal` 任务批准（2026-07-19）
- 无需二次 "Plan Approved"

---

## 5. Execute Log

- [ ] Step 1: Not started

---

## 6. Review Verdict

| Axis | Key Checks | Verdict | Evidence |
|---|---|---|---|
| Spec Quality | Goal、scope、hard gates、done contract | PENDING | Execute not started |
| Spec-Code Fidelity | 文件、签名、checklist | PENDING | Execute not started |
| Code Intrinsic Quality | 零 Rust、httpx 兼容、MCP wire、测试 | PENDING | Execute not started |

---

## 7. Plan-Execution Diff

- TBD after execute

---

## 8. Kylin 隔离策略

不变：本 spec 不引入 Kylin 专属逻辑；改造完成后通过 `ops-agent-kylin-*-loongarch.zip` 独立打包，麒麟服务器单独验证。

---

## 9. 关于 MCP 的明确回答

**问：改成零 Rust 架构后 MCP 还能用吗？**

**答：能。** MCP 的 wire 协议是 JSON-RPC 2.0 + 三个 method（initialize / tools/list / tools/call）。不依赖任何特定 Python 包。

- **MCP 客户端**（`tools/mcp_client.py`）：我们现有的实现走 stdio subprocess + JSON-RPC，**零额外依赖**，保留可用。
- **MCP 服务器**（`tools/mcp_stdio_native.py`）：自建 stdio server，约 150 行纯 stdlib 代码。
- **Web SSE + MCP**：MCP 2025-03-26 spec 支持 SSE 传输，与现有 `api/runtime.py` 的 SSE broker 兼容。

唯一变化：**不再使用 FastMCP**（mcp SDK 的高级封装），改为手写 JSON-RPC handler。功能等价。

---

## 10. Project Sync Candidates

- Stable candidates:
  - 零 Rust 路径是 LoongArch64 部署的事实标准（参考 long-agent）
  - MCP wire 协议与 SDK 解耦；可自建实现
  - httpx 是 openai SDK 的纯 Python 等价替代
  - pydantic v1 + SKIP_CYTHON 是避开 pydantic-core 的成熟方案
- Suggested destination after validated:
  - `PROJECT_KNOWLEDGE.md`: 新增"零 Rust 部署"章节；更新 s19 MCP 状态
  - `README.md`: 增加 LoongArch 部署章节
  - `docs/DESIGN.md`: 更新依赖策略
- Sync decision: Not synced；待 execute + review 通过后回写

---

**Spec 结束。等待 Execute 批准。**