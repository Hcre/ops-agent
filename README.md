# OpsAgent

面向 Linux 企业运维的安全增强型 AI Agent。以 LLM（DeepSeek-R1 / Qwen3）为推理核心，每个系统命令在可审计、可回滚、最小权限的安全管道中执行。

## 核心能力

| 能力 | 说明 |
|------|------|
| OS 环境感知 | 实时采集磁盘、进程、网络、日志状态，生成结构化快照 |
| 安全意图校验 | 规则引擎 + LLM 二次审查，对 LLM 生成的指令做"二次过滤" |
| 最小权限代理执行 | `ops-reader`(uid=9001) / `ops-writer`(uid=9002) 降权执行，非必要不用 root |
| 推理链路审计 | 8-phase JSONL 审计日志，覆盖输入→推理→执行→结果全链路 |
| 三级快照补偿 | L1 文件 / L2 配置 / L3 服务状态快照，24h 内可回滚 |
| 熔断保护 | 连续失败 ≥3 次自动熔断，防止级联故障 |
| 上下文压缩 | L1 大输出截断 + L2 历史摘要压缩，控制 token 消耗 |
| MCP 插件化 | 通过 MCP 协议接入外部工具，所有工具走同一权限门 |

## 架构概览

```
用户输入 → PromptInjection检测 → OS环境感知 → LLM推理(DeepSeek/Qwen3)
                                                    ↓
审计日志 ← PostToolUse Hooks ← 降权执行 ← PermissionManager ← PreToolUse Hooks
                                                    ↓
                                          IntentClassifier(规则+LLM)
```

### 安全管道（每条命令必经）

```
Step 0: BashSecurityValidator（严重命令模式匹配）
Step 1: deny_rules（绝对黑名单，硬编码不可绕过）
Step 2: mode_check（plan 模式锁只读 / auto 模式自动放行）
Step 3: allow_rules（白名单自动放行）
Step 4: ask_user（CLI 二次确认 HIGH/CRITICAL 风险操作）
```

### Hook 管道

| 阶段 | Hook | 作用 |
|------|------|------|
| PreToolUse | 01_injection_check | 检测提示词注入 |
| PreToolUse | 02_blacklist_check | 绝对黑名单拦截 |
| PreToolUse | 03_risk_validator | 危险参数校验 |
| PreToolUse | 04_snapshot_hook | 执行前自动快照 |
| PostToolUse | 01_audit_logger | 写入审计日志 |
| PostToolUse | 02_circuit_check | 熔断器状态更新 |

## 快速开始

### 环境要求

- Python 3.11+
- Linux（Ubuntu 22.04+ / RHEL 8+ / 麒麟 V11 / LoongArch）
- DeepSeek 或 Qwen3 API Key

### 安装

```bash
git clone <repo-url> && cd ops-agent
pip install -r requirements.txt
npm --prefix web ci
npm --prefix web run build
```

前端构建产物位于 `web/dist/`，不提交到 Git；源码安装或打包时需要先完成上述构建。API Key 通过进程环境变量提供，不写入仓库。

### 运行

推荐使用 Claude Code 风格的 OpsAgent Shell：

```bash
# 源码运行
python ops_agent_cli.py agent

# 安装后运行
ops agent
```

启动只读 Web Agent（默认关闭）：

```powershell
$env:OPS_WEB_AGENT_MODE = "readonly"
ops web --host 127.0.0.1 --port 8000
```

Linux / 麒麟：

```bash
export OPS_WEB_AGENT_MODE=readonly
ops web --host 127.0.0.1 --port 8000
```

源码运行时可将 `ops web` 替换为：

```bash
python ops_agent_cli.py web --host 127.0.0.1 --port 8000
```

打开 http://127.0.0.1:8000/ 使用 Web Console，API 文档位于
http://127.0.0.1:8000/docs。模型对应的 API Key（默认
`DEEPSEEK_API_KEY`）必须已在环境变量或本地 `.env` 中配置。

> Web 当前提供真实只读 Agent 对话和 SSE 事件，只允许系统快照、磁盘、进程、网络、日志和 runtime skill 六类内置工具。命令执行、文件读写、MCP 和 Web 审批尚未开放。当前版本仅用于本机或可信网络，不应直接暴露到公网。

进入 Shell 后，直接输入自然语言即可交互；以 `/` 开头的是控制命令。

兼容入口仍保留：

```bash
# 旧 REPL 入口
python main.py

# MCP Server 模式（供外部 MCP 客户端调用）
python main.py --mcp
# 或安装后
ops mcp
```

### OpsAgent Shell 命令

| 命令 | 作用 |
|------|------|
| `/help` | 查看 Shell 命令 |
| `/mode <default\|plan\|auto>` | 切换运行模式 |
| `/status` | 查看当前循环状态 |
| `/tasks` | 查看最近任务状态 |
| `/skills` | 查看运行时运维 skill |
| `/load-skill <name>` | 加载指定 skill 手册 |
| `/audit [latest\|session_id]` | 查看审计日志列表或尾部记录 |
| `/config` | 查看当前模型、路径和权限配置 |
| `/web status` | 查看 Web Console 状态（FastAPI/React 阶段实现） |
| `/mcp status` | 查看 MCP 入口提示 |
| `/exit` / `exit` | 退出 |

### Skill 执行与场景（2026-07-19 P1）

3 个 runtime skill（disk-cleanup / log-analysis / process-management）已从"文档手册"升级为"可执行"：

- 通过工具 `run_skill_action(skill, action, arguments, ctx)` 调用
- 每个 skill 在 `skills/<name>/scripts/{linux,windows}.py` 提供实现
- 平台自动检测（`platform.system()`）；不支持时显式 SKIP
- 写动作（cleanup / kill）触发 AuditLogger 8-phase 记录

3 个运维场景入口（PRD §2.2）：

```bash
# 场景 A：主动运维（Proactive Ops，Cron 触发）
python -m scenarios.scenario_a_proactive --threshold 80 --output tests/.scenario-runs/a1

# 场景 B：响应式诊断（Reactive Diagnosis）
python -m scenarios.scenario_b_reactive --query "check disk usage" --output tests/.scenario-runs/b1

# 场景 C：计划清理（Planned Cleanup，强制快照）
python -m scenarios.scenario_c_planned --path tests/.scenario-runs/c1/fake-logs \
    --older-than-days 30 --output tests/.scenario-runs/c1 --yes
```

设计文档：`mydocs/specs/2026-07-19-windows-ops-p1-design.md`
测试文档：`mydocs/specs/2026-07-19-windows-ops-p1-test-plan.md`
测试报告：`mydocs/reports/2026-07-19-windows-ops-p1-test-report.md`

> Kylin / LoongArch 端独立保留：`ops-agent-kylin-20260719-a93212e.tar.gz`
> 与 `mydocs/specs/2026-07-19-kylin-readonly-scenario-harness-design.md`。

## 项目结构

```
ops-agent/
├── main.py                 # REPL 入口
├── config.py               # 模型配置 + 安全规则
├── core/                   # 主循环、Hook管理、上下文压缩、记忆、错误恢复
├── security/               # 权限管道、意图分类、注入检测、最小权限代理
├── hooks/                  # PreToolUse / PostToolUse 外置安全脚本
├── perception/             # 磁盘/进程/网络/日志 OS 感知层
├── tools/                  # 工具注册 + MCP 接入
├── managers/               # SQLite 持久化、任务管理、审计日志
├── rollback/               # 快照、补偿注册表、恢复策略
├── teams/                  # Analyst/Executor/Auditor 多角色协作
├── skills/                 # 按需加载的运维手册
├── docs/                   # 设计文档（PRD/ARCHITECTURE/DOC-1~13）
└── tests/                  # 测试用例
```

## 支持的模型

| Profile | 模型 | 特点 |
|---------|------|------|
| `deepseek-r1` | deepseek-chat | 默认，支持 function calling |
| `deepseek-reasoner` | deepseek-reasoner | 思维链模式，仅用于分析类任务 |
| `qwen3-235b` | qwen3-235b-a22b | 128K 上下文，支持 thinking |
| `qwen3-8b` | qwen3-8b | 轻量，用于安全审查 |

通过环境变量 `MODEL_PROFILE` 切换。

## 运行模式

| 模式 | 读操作 | 写操作（非高危） | 高危写操作 |
|------|--------|-----------------|-----------|
| `default` | 自动放行 | 询问确认 | 询问确认 |
| `plan` | 自动放行 | 拒绝 | 拒绝 |
| `auto` | 自动放行 | 自动放行 | 询问确认 |

## 安全特性

- **绝对黑名单**：`rm -rf /`、`dd` 写盘、fork bomb 等在 Step 0/1 被硬编码拦截，不可通过配置绕过
- **提示词注入防护**：用户输入和工具输出双重检测
- **最小权限**：写操作降权到 `ops-writer`（uid=9002），读操作降权到 `ops-reader`（uid=9001）
- **审计不可篡改**：JSONL append-only，8 phase 完整记录
- **连续拒绝熔断**：同一轮 ≥3 次权限拒绝则强制终止，防止 LLM 死循环尝试绕过

## 文档索引

| 文档 | 内容 |
|------|------|
| [PRD.md](docs/PRD.md) | 产品需求文档 |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | 架构图集（Mermaid） |
| [DESIGN.md](docs/DESIGN.md) | 架构设计文档 |
| [IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) | 实现计划 |
| [DOC-1~13](docs/) | 各模块详细设计 |
