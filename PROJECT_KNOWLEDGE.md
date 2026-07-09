# OpsAgent PROJECT_KNOWLEDGE

> 项目级持久知识入口。任何 Coding Agent 接手本项目前，先读本文件。
>
> **本文件覆盖**：项目身份、架构、skill 系统、模块状态、开发协议、文档地图、开源卫生。
>
> **本文件不覆盖**：feature 级任务进度（见 `mydocs/specs/`）、单模块地形（见 `mydocs/codemap/`）。

---

## 0. 快速参考

| 项 | 值 |
|---|---|
| 项目名 | OpsAgent |
| 项目类型 | 开源 Linux 企业运维 AI Agent |
| 项目阶段 | 独立开发期（原 8 周参赛计划，已审查到 Week 5） |
| 架构基础 | learn-claude-code s01-s19 体系（**非原创**） |
| 模型 | DeepSeek-R1 / Qwen3（OpenAI 兼容接口） |
| Python | 3.x，asyncio |
| 入口 | `ops agent`（推荐交互 Shell）/ `python main.py`（兼容 REPL）/ `ops mcp` 或 `python main.py --mcp`（MCP Server） |
| 数据库 | SQLite（`ops_agent.db`，项目根） |
| Hook 配置 | `.hooks.json` |
| 开发协议 | sdd-riper（**单一标准**，superpowers 已禁用） |

---

## 1. 项目身份

OpsAgent 是面向 **Linux 企业运维工程师（SRE / DevOps）** 的安全增强型 AI 自动化助手。

核心问题：**"AI 能否在运维场景中安全地执行具有破坏性潜力的系统命令？"**

答案：**可以——但前提是每个命令必须通过可审计、可回滚、最小权限的安全管道。**

主要使用场景（来自 `docs/PRD.md`）：
- **场景 A：主动运维**：定时 Cron 触发磁盘巡检，自动清理 / 等待确认
- **场景 B：响应式诊断**：用户提问 → 感知 + 分析 → 高风险命令二次确认 → 降权执行 → 审计
- **场景 C：自主巡检**（planned）：无人值守定时巡检，主动告警

---

## 2. 架构：s01-s19 映射

> 完整映射见 [`docs/DESIGN.md`](./docs/DESIGN.md) §二。下方为速查。

| s 编号 | 原始概念 | OpsAgent 模块 | 实现状态 |
|---|---|---|---|
| **s01** | Agent Loop | `core/agent_loop.py` | ✅ 已接入 |
| **s02** | Tool Use | `tools/registry.py` | ✅ 已接入 |
| **s03** | TodoWrite | `managers/task_manager.py`（与 s12 合并） | ⚠️ 已写未接入 |
| **s04** | Subagent | `core/subagent.py` | ❌ 未实现 |
| **s05** | Skill Loading | `skills/` + `core/system_prompt.py` + `tools/skill_tools.py` + `tools/registry.py` | ✅ 已实现（spec: `mydocs/specs/2026-07-05-s05-runtime-skill-loading.md`） |
| **s06** | Context Compact | `core/context_compressor.py` | ⚠️ L1a OK，L2 有 bug 必崩 |
| **s07** | Permission System | `security/permission_manager.py` | ✅ 已接入 |
| **s08** | Hook System | `core/hook_manager.py` + `hooks/` | ⚠️ Hook 代码已写但 `run_hooks` 未被调用（双轨制） |
| **s09** | Memory System | `core/memory_manager.py` | ❌ 未实现 |
| **s10** | System Prompt | `core/system_prompt.py` | ⚠️ skill 注入整段注释（Week 3+ TODO） |
| **s11** | Error Recovery | `core/error_recovery.py` | ✅ 已接入 |
| **s12** | Task System | `managers/task_manager.py`（与 s03 合并） | ⚠️ 已写未接入 |
| **s13** | Background Tasks | `core/background.py` | ❌ 未实现 |
| **s14** | Cron Scheduler | `core/cron_scheduler.py` | ❌ 未实现 |
| **s15** | Agent Teams | `teams/` | ⚠️ 空目录（planned） |
| **s16** | Team Protocols | `teams/protocols.py` | ⚠️ 空目录（planned） |
| **s17** | Autonomous Agents | `core/autonomous.py` | ❌ 未实现 |
| **s18** | Worktree Isolation | `core/isolation.py` | ❌ 未实现 |
| **s19** | MCP Plugin | `tools/mcp_client.py` + `tools/plugin_loader.py` | ✅ 已接入 |

### OpsAgent 专属第六层：安全护栏

| 模块 | 职责 |
|---|---|
| `security/intent_classifier.py` | 规则引擎 + LLM 审查；混合意图分类 |
| `security/prompt_injection.py` | 提示词注入检测 |
| `security/privilege_broker.py` | 最小权限代理执行（ops-reader uid=9001 / ops-writer uid=9002） |
| `managers/state_store.py` | SQLite 持久化 |
| `core/circuit_breaker.py` | 连续失败熔断 |
| `rollback/` | 三级快照补偿（planned） |

---

## 3. Skill 系统（基于 s05）

> 设计意图（[`docs/DESIGN.md`](./docs/DESIGN.md) §二）："运维手册按需加载；system prompt 只列标题，内容通过工具调用注入"
>
> 当前运行时状态：**未实现**（`core/system_prompt.py:128-141` 整段注释，Week 3+ TODO）
>
> 当前 skill 加载机制：仅供 Coding Agent（Claude Code / Cursor / Copilot）自动发现使用。

### Skill 分类

| 类型 | 用途 | 当前 skill |
|---|---|---|
| **运行时 skill**（运行时加载） | ops-agent 自己加载，辅助运维决策 | `disk-cleanup`, `log-analysis`, `process-management` |
| **开发时 skill**（开发期使用） | Coding Agent 开发 ops-agent 时遵循的工作流 | `sdd-riper-one`, `sdd-riper-one-light`, `codemap`, `new-chat-ready` |

### Skill 命名约定（防止未来冲突）

- **新开发的运行时 skill**：用动词或名词短语（如 `network-diagnosis`, `service-restart`）
- **新开发的开发时 skill**：必须以 `sdd-` 前缀（如 `sdd-my-tool`）
- **例外**：从 sdd-riper 上游复制的 skill（`codemap`, `new-chat-ready`）保留原名，不加 `sdd-` 前缀，以保持与上游同步

### Skill 加载机制（已实现于 2026-07-05）

- system prompt 稳定层注入 skill **标题列表**（`_build_skill_index()`，`core/system_prompt.py`）
- 排除规则：`sdd-*` 前缀 + 显式 denylist（`codemap`, `new-chat-ready`）
- skill 全文通过 `load_skill(name)` 工具按需注入（`tools/skill_tools.py`）
- 工具返回限制 8000 字符，防止爆 LLM 上下文
- `load_skill` 是只读工具，走 `PermissionManager.check` 但默认 allow（不会弹窗确认）
- skill 触发的写命令（如 `disk-cleanup` 建议的 `rm`）仍走 `exec_bash` → `IntentClassifier` → `PermissionManager` 原权限门
- 测试覆盖：`tests/test_skill_loading.py`（15 用例，含路径穿越防护、截断、不存在 skill 友好提示）

---

## 4. 模块状态速查

来自 `docs/IMPLEMENTATION_PLAN.md` 审查状态（2026-05-21）。

### ✅ 已接入生效

- Week 1: Agent Loop + REPL
- Week 2: IntentClassifier / PermissionManager / PromptInjection
- Week 3: Perception 注入 + MCP 工具
- Week 4: PrivilegeBroker 降权（含 stub 回退）
- Week 5: Context Compression L1a（L2 有 bug）
- Error Recovery

### ⚠️ 已写但未接入（孤岛，需要后续修复）

| 模块 | 行数 | 问题 | 状态（2026-07-05 更新） |
|---|---|---|---|
| `managers/audit_logger.py` | 139 | `auditor` 字段永远 None，`.record()` 从未调用 | ✅ **已接入**（spec: `mydocs/specs/2026-07-05-p1-code-activation.md`） |
| `managers/task_manager.py` | 232 | `create_task/transition` 从未调用，system_prompt 注释 | ⚠️ 仍孤岛（Week 5+） |
| `managers/state_store.py` | 292 | 仅被 TaskManager 间接使用（同样未触发） | ⚠️ 仍孤岛（Week 5+） |
| `hooks/pre_tool/*` 等 6 个脚本 | ~200 | `run_hooks` 从未调用，安全检查走内联，形成双轨 | ✅ **改为 advisory 模式**（Hook 仍被调用但不再阻断） |
| `core/context_compressor.py` L2 | 270 | `on_message_added` 未定义，触发必崩 | ✅ **已修复**（补 `on_message_added` / `on_message_removed`） |

### ❌ 未开始

- `rollback/`（Week 6） — 对应 s03/DOC-3 三级快照补偿
- `core/memory_manager.py`（Week 7） — 对应 s09 跨 Session 记忆
- `core/cron_scheduler.py`（Week 7） — 对应 s14 调度器
- `teams/`（Week 7） — 对应 s15-s16 三角色协作
- `core/subagent.py`（s04）— 子 Agent
- `core/background.py`（s13）— 后台任务
- `core/autonomous.py`（s17）— 自主巡检
- `core/isolation.py`（s18）— 工作树隔离
- 测试与 CI（Week 8）
- 演示脚本（Week 8）

### 空目录状态

| 目录 | 状态 | 对应 s 编号 | 备注 |
|---|---|---|---|
| `rollback/` | **planned，未实现** | s03 / DOC-3 | Week 6 |
| `teams/` | **planned，未实现** | s15 / s16 | Week 7+ |

> 这两个目录**不是废弃**，是计划中但未实现的特性。不要删除。

---

## 5. 开发协议

### 单一标准：sdd-riper

本项目使用 sdd-riper 作为唯一开发协议。**Claude Code superpowers 技能已在项目级禁用**（配置见 `.claude/settings.json`）。

- 协议入口：[`AGENTS.md`](./AGENTS.md)
- 产品入口：[`CLAUDE.md`](./CLAUDE.md)

### 产物落点

| 产物 | 路径 |
|---|---|
| Feature Spec（设计契约） | `mydocs/specs/YYYY-MM-DD-<topic>-design.md` |
| 项目/功能 CodeMap（地形索引） | `mydocs/codemap/YYYY-MM-DD_hh-mm_<name>.md` |
| 临时任务输出 | `.task_outputs/` |
| 审计日志 | `.audit/` |

### Spec → Plan → Execute → Review 流程

遵循 sdd-riper 的 RIPER 流程：
1. **Research**：理解需求 + 读相关 doc/design
2. **Innovate**（可选）：方案分叉
3. **Plan**：写 spec 到 `mydocs/specs/`，包含 Goal / In-Scope / Out-of-Scope / File Changes / Checklist
4. **Execute**：按 checklist 执行
5. **Review**：填 spec 的 Review Verdict 矩阵（Spec Quality / Spec-Code Fidelity / Code Quality）

---

## 6. 文档地图

```
ops-agent/
├── README.md                       # 顶层项目介绍
├── CLAUDE.md                       # 产品入口（ops-agent 是什么、怎么用）
├── AGENTS.md                       # 开发入口（sdd-riper 工作流 + Skill Map）
├── PROJECT_KNOWLEDGE.md            # ← 本文件（项目级持久知识）
│
├── docs/
│   ├── PRD.md                      # 产品需求
│   ├── DESIGN.md                   # 架构（s01-s19 完整映射）★
│   ├── HIGHLIGHTS.md               # 演示亮点与 ROI
│   ├── IMPLEMENTATION_PLAN.md      # 实施计划 + 进度审查
│   ├── designs/DOC-1..14.md        # 模块设计文档
│   ├── research/DOC-15..20.md      # 研究报告
│   └── archive/                    # 历史/废弃文档
│
├── mydocs/                         # 本项目文档产出
│   ├── specs/                      # Feature Specs（sdd-riper 产物）
│   └── codemap/                    # CodeMaps（sdd-riper 产物）
│
├── core/                           # 运行时核心（s01/s06/s08/s10/s11）
├── tools/                          # 工具注册与 MCP（s02/s19）
├── security/                       # 安全护栏（s07 + 第六层）
├── perception/                     # 感知层（s05 配套）
├── managers/                       # 任务/状态/审计（s03/s12）
├── hooks/                          # Hook 脚本目录（s08）
├── teams/                          # [planned] Agent 协作（s15/s16）
├── rollback/                       # [planned] 三级快照补偿（s03/DOC-3）
├── skills/                         # Skill 目录（s05）
│   ├── disk-cleanup/               # 运行时
│   ├── log-analysis/               # 运行时
│   ├── process-management/         # 运行时
│   ├── sdd-riper-one/              # 开发时（sdd-riper 框架）
│   ├── sdd-riper-one-light/        # 开发时（sdd-riper 框架）
│   ├── codemap/                    # 开发时（sdd-riper 框架，原名保留）
│   └── new-chat-ready/             # 开发时（sdd-riper 框架，原名保留）
│
└── tests/                          # 测试（Week 8 待补 pytest config + CI）
```

---

## 7. 开源卫生规范

> 来自 `AGENTS.md` "Safety And Hygiene" 段落，原样适用。

### 不提交

- 本地运行时数据、内存存储、向量数据库、凭据、追踪日志
- `.agent-memory/`、`.expcap/`、本地 SQLite 文件（`*.db`）
- Milvus Lite 数据、`.env`、机器特定路径

### 脱敏

示例必须保留**问题形态和推理过程**，移除：
- 私有项目名
- 内部 URL
- 密钥、token
- 真实日志、ID、用户数据

### 编辑原则

- 优先小而可审的改动，避免大范围重写（除非任务明确要求）
- 不 revert 与当前任务无关的用户改动
- 不为风格而重写别人刚合入的代码

---

## 8. 当前关键风险与建议

按 `docs/IMPLEMENTATION_PLAN.md` "关键发现"：

1. ~~**审计日志是竞赛核心卖点（8-phase JSONL），代码写了但没接**~~ — ✅ **已修复**（spec: `mydocs/specs/2026-07-05-p1-code-activation.md`）。8 phase 全覆盖：`receive / perceive / reason / validate / snapshot / execute / confirm / complete`。
2. ~~**Hook 与内联安全检查双轨制**~~ — ✅ **已统一**为 advisory 模式：内联仍主导决策，Hook 被调用但不阻断。
3. ~~**L2 压缩崩溃 bug**~~ — ✅ **已修复**（`on_message_added` / `on_message_removed` 补全）。
4. **git commit 消息与实际进度不一致** — 仍存在，标注"完成"的模块很多是组件级完成但系统级未集成。
5. ~~**TaskManager / StateStore 仍孤岛**~~ — ✅ **已接入轻量生命周期**：每条用户请求创建持久化 TaskRecord，并流转 `pending / running / success / failed / blocked`；完整 Coordinator / Blackboard / RuntimeTaskState 仍属后续范围。

---

## 9. 维护说明

- **何时刷新本文件**：
  - 模块状态变化（接入 / 修复 / 新增）
  - skill 增删（运行时或开发时）
  - s01-s19 映射变化
  - 文档结构调整
- **不需刷新的改动**：
  - 单 skill 内部内容
  - 单 tool 的 schema 微调
  - docs/ 下非架构文档
- **本文件是项目真相源之一**：与 `docs/DESIGN.md` 冲突时，以本文件 + 源码为准；与源码冲突时，以源码为准并回写本文件。

---

**最后更新**：2026-07-07（补充 `ops agent` Shell 入口）
**下一次审查触发**：接入 `AuditLogger` 后 / 接入 `run_hooks` 后 / L2 压缩修复后
