# OpsAgent 文档索引

## 全局设计

| 文件 | 说明 | 状态 |
|------|------|------|
| [DESIGN.md](DESIGN.md) | 架构设计总览 v2.1（s01-s19 体系） | 维护中 |
| [PRD.md](PRD.md) | 产品需求文档 v2.0 | 基准文档 |
| [HIGHLIGHTS.md](HIGHLIGHTS.md) | 亮点与创新方向（答辩参考） | 维护中 |
| [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) | 8 周实现计划 + 审查状态对照表 | 定期更新 |

## 模块设计文档 → [designs/](designs/)

| 文档 | 模块 | 实现状态 |
|------|------|---------|
| [DOC-1](designs/DOC-1-security-layer.md) | 安全护栏层（IntentClassifier/PermissionManager/HookManager） | ✅ 已接入 |
| [DOC-2](designs/DOC-2-state-resilience.md) | 状态管理与韧性层（StateStore/TaskManager/CircuitBreaker） | ⚠️ 已写未接入 |
| [DOC-3](designs/DOC-3-rollback-audit.md) | 回滚补偿与审计溯源（Snapshot/Compensations/AuditLogger） | ❌ 未实现 |
| [DOC-4](designs/DOC-4-main-loop.md) | 主循环编排层（agent_loop.py + 完整生命周期时序图） | ✅ 已接入 |
| [DOC-5](designs/DOC-5-perception-layer.md) | 感知层（Collector/Filter/Aggregator/PerceptionTools） | ✅ 已接入 |
| [DOC-6](designs/DOC-6-privilege-broker.md) | 最小权限执行层（PrivilegeBroker） | ✅ 已接入 |
| [DOC-7](designs/DOC-7-intent-policy-engine.md) | 意图审查与分层权限策略（PolicyEngine） | ✅ 已接入 |
| [DOC-8](designs/DOC-8-task-permission-system.md) | 任务权限系统（JIT 授权/令牌生命周期） | ⚠️ 已写未接入 |
| [DOC-9](designs/DOC-9-sandbox-design.md) | 沙箱与回滚（纵深防御第三层） | ❌ 未实现 |
| [DOC-10](designs/DOC-10-audit-log-design.md) | 审计日志设计（8-phase JSONL） | ⚠️ 已写未接入 |

## 架构演进方案 → [designs/](designs/)

| 文档 | 说明 | 状态 |
|------|------|------|
| [DOC-11](designs/DOC-11-agent-loop-evolution.md) | Agent Loop 架构演进（解耦安全/审计） | 设计阶段 |
| [DOC-12](designs/DOC-12-context-compression.md) | 上下文压缩方案（L1a/L1b/L2 三级） | 部分实现 |
| [DOC-13](designs/DOC-13-hook-eventbus-architecture.md) | Hook 系统与 EventBus 架构演进 | 设计阶段 |
| [DOC-14](designs/DOC-14-multi-agent-architecture.md) | 多 Agent 架构设计（Coordinator+黑板） | 设计阶段 |
| [04_Task_Engine设计](designs/04_Task_Engine设计.md) | Task Engine 详细设计（Coordinator+黑板+FSM+Guard） | 参考裁剪 |

## 调研与参考 → [research/](research/)

### 基础设施调研（2026-05）

| 文件 | 说明 |
|------|------|
| [DOC-15](research/DOC-15-research-report-harness-design.md) | AI Agent Harness 基础设施调研（论文 30+ 篇 + GitHub 30+ 项目） |
| [DOC-16](research/DOC-16-enterprise-aiops-platforms-ui-research.md) | 企业 AIOps 平台 UI 设计调研（国内 5 家 + 国际 8 家 + 专业厂商 6 家） |

### 深度补充调研（2026-06-13）

| 文件 | 说明 |
|------|------|
| [DOC-17](research/DOC-17-agent-frameworks-ecosystem.md) | **Agent 引擎/框架与组件生态调研** — 18 框架深度对比 + Build vs Buy 决策矩阵 + 集成方案（1635 行） |
| [DOC-18](research/DOC-18-agent-patterns-integration.md) | **编排模式与核心组件集成调研** — ReAct vs Plan-Execute + 10 记忆方案 + 6 压缩方案 + 5 多 Agent 模式（1071 行） |
| [DOC-19](research/DOC-19-opsagent-deep-audit.md) | **OpsAgent 深度审计** — 30+ 源文件逐模块审计 + 安全管道验证 + 行业对标 + 问题优先级（763 行） |
| [DOC-20](research/DOC-20-integration-roadmap.md) | **整合路线图（总纲）** — 能力模型 + 组件选型 ADR + 短/中/长期路线图 + 风险矩阵（546 行） |

### 竞品与专项分析

| 文件 | 说明 |
|------|------|
| [ops-agent-vs-keep-analysis](research/ops-agent-vs-keep-analysis.md) | OpsAgent vs Keep 深度对比分析 |
| [opsagent-competition-requirements](research/opsagent-competition-requirements.md) | 竞赛赛题需求文档 |
| [LOONGARCH_COMPAT](research/LOONGARCH_COMPAT.md) | LoongArch 适配分析 |

## 归档 → [archive/](archive/)

| 文件 | 归档原因 |
|------|---------|
| 感知层与工具设计方案.md | 被 DOC-5 覆盖 |
| 最小权限隔离.md | 被 DOC-6/DOC-7 覆盖 |
| 12、空壳的最小权限隔离.md | 被 DOC-6 覆盖 |
| 14、审计日志.md | 被 DOC-10 覆盖 |
| REFACTOR-PLAN.md | 旧重构计划，已过时 |
