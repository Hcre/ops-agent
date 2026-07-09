# OpsAgent

> 本文件是 ops-agent **产品入口**文档：介绍 ops-agent 是什么、怎么运行、怎么配置。
>
> 项目的**开发协议**（RIPER 工作流、spec 流程、skill 路由、Reverse Sync）见 [`AGENTS.md`](./AGENTS.md)。开发本项目时遵循 AGENTS.md，使用本产品时遵循本文件。

##第一性原则
不要谄媚。不要夸我想法好，不要说[这是一个很好的问题]、不要开头加[当然可以]。给我真实判断--方案有问题第一时间指出

面向 Linux 企业运维的安全 AI Agent，基于 s01-s19 架构哲学。  


## 目录速查

| 目录 | 职责 | 对应 s 编号 |
|------|------|------------|
| `core/` | 主循环 / 上下文压缩 / Hook / 记忆 / 调度 / 错误恢复 | s01,s06,s08-s14,s17,s18 |
| `hooks/` | PreToolUse / PostToolUse 外置安全脚本 | s08 |
| `security/` | PermissionManager / IntentClassifier / PrivilegeBroker | s07 + OpsAgent |
| `perception/` | 磁盘 / 进程 / 网络 / 日志 OS 感知 | s01 感知端 |
| `tools/` | 工具注册 + MCP 接入（ToolUseContext 总线）| s02, s02a, s19 |
| `managers/` | SQLite 持久化 / TaskRecord（工作图）/ 审计日志 / 上下文压缩 | s03, s12, s13, s06 |
| `rollback/` | 快照 / 补偿注册表 / 恢复策略 | OpsAgent |
| `teams/` | Analyst / Executor / Auditor 多角色协作 | s15, s16 |
| `skills/` | 按需加载的运维手册（SKILL.md）— 含 3 个 ops 运行时 skill + 4 个开发时 skill（sdd-riper 框架）| s05 |
| `docs/` | 全局设计（根目录）/ 模块设计（designs/）/ 调研（research/）/ 归档（archive/） | — |

## 关键约束（从代码看不出来的）
- `deepseek-reasoner`（R1 思维链）**不支持 function calling**，工具调用必须用 `deepseek-chat`
- `LoopState.transition_reason` 必须显式赋值，不能只写 `continue`（见 `s00c`）
- `TaskRecord`（工作图目标）≠ `RuntimeTaskState`（执行槽位），不能混用（见 `s13a`）
- 工具执行通过 `ToolUseContext` 总线传递共享环境，不直接访问全局变量（见 `s02a`）

## 参考资料
遇到设计问题先查 `docs/`（本项目设计文档），再查 learn-claude-code（路径：`../learn-claude-code/docs/zh/`）。

文档索引：[docs/README.md](docs/README.md)

### 本项目模块设计

| 文件 | 何时查 |
|------|--------|
| `docs/designs/DOC-4-main-loop.md` | 主循环完整生命周期 + 时序图 |
| `docs/designs/DOC-1-security-layer.md` | 安全护栏（IntentClassifier/PermissionManager/HookManager） |
| `docs/designs/DOC-5-perception-layer.md` | 感知层（Collector/Filter/Aggregator） |
| `docs/designs/DOC-6-privilege-broker.md` | 最小权限执行（PrivilegeBroker） |
| `docs/designs/DOC-7-intent-policy-engine.md` | 意图审查 + 分层权限策略 |
| `docs/designs/DOC-10-audit-log-design.md` | 审计日志字段定义 / 存储格式 |
| `docs/designs/DOC-12-context-compression.md` | 上下文压缩 L1a/L1b/L2 设计 |
| `docs/designs/DOC-14-multi-agent-architecture.md` | 多 Agent 扩展时机 / 架构选择 |
| `docs/designs/04_Task_Engine设计.md` | Coordinator+黑板+FSM+Guard 原始设计 |
| `docs/IMPLEMENTATION_PLAN.md` | 8周计划 + 审查状态对照（绿/黄/红） |
| `docs/DESIGN.md` | 架构设计总览 v2.1 |
| `docs/HIGHLIGHTS.md` | 亮点创新方向（答辩参考） |

### 调研参考

| 文件 | 何时查 |
|------|--------|
| `docs/research/DOC-20-integration-roadmap.md` | **总纲**：开发路线图 + 能力模型 + ADR + 风险矩阵 |
| `docs/research/DOC-17-agent-frameworks-ecosystem.md` | 选框架/组件时：18 框架对比 + Build vs Buy 决策 |
| `docs/research/DOC-18-agent-patterns-integration.md` | 集成方案：ReAct vs Plan-Execute + 记忆/压缩/多 Agent |
| `docs/research/DOC-19-opsagent-deep-audit.md` | 了解当前问题：模块审计 + 安全管道验证 + 问题优先级 |
| `docs/research/DOC-15-research-report-harness-design.md` | Harness 设施设计调研（论文+项目） |
| `docs/research/DOC-16-enterprise-aiops-platforms-ui-research.md` | 竞品平台 UI 设计调研 |
| `docs/research/ops-agent-vs-keep-analysis.md` | OpsAgent vs Keep 对比分析 |
| `docs/research/opsagent-competition-requirements.md` | 竞赛赛题需求 |

### learn-claude-code 参考

| 文件 | 何时查 |
|------|--------|
| `s00-architecture-overview.md` | 整体架构迷失时 |
| `s00a-query-control-plane.md` | 理解 LoopState / QueryState 设计时 |
| `s00c-query-transition-model.md` | 修改主循环 / transition_reason 时 |
| `s02a-tool-control-plane.md` | 修改工具执行层 / ToolUseContext 时 |
| `s10a-message-prompt-pipeline.md` | 修改 SystemPromptBuilder 时 |
| `s13a-runtime-task-model.md` | 修改 task_manager / 后台任务时 |
| `s19a-mcp-capability-layers.md` | 扩展 MCP 接入层时 |
| `data-structures.md` | 新增任何 dataclass 前先对照标准形状 |
| `entity-map.md` | 概念边界混淆时（Todo/Task/RuntimeTask/Subagent）|
# CLAUDE.md
Behavioral guidelines to reduce common LLM coding mistakes. Merge with project-specific instructions as needed.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested,Ask when necessary.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.
