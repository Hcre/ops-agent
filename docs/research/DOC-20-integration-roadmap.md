# 安全运维 Agent 开发整合路线图

> 日期：2026-06-13
> 基于：DOC-15（基础设施调研）、DOC-17（框架生态）、DOC-18（模式集成）、DOC-19（现状审计）
> 性质：面向行动的综合路线图，非纯调研

---

## 一、核心结论（Executive Summary）

### 1.1 怎么开发：自研核心 + 复用生态 + 借鉴设计

**不要从头搭建 Agent 框架。** 安全运维 Agent 的正确策略是：

- **自研 Agent Loop（核心差异化）** — Loop 决定了安全插入点的位置，必须完全可控
- **集成现成组件（记忆/工具/编排）** — MCP 生态 17,500+ 现成工具，Mem0 成熟语义记忆
- **借鉴设计（权限/审计/沙箱）** — CaMeL 双 LLM 架构、agentsh/nono 内核级隔离、OpenPort 安全不变量
- **三层安全护栏完全自研** — 这是 OpsAgent 的核心壁垒，无现成框架能满足运维场景需求

**来源**：DOC-17 第 1 节核心结论、DOC-15 第 4.4 节 Claude SDK 不适用判断

### 1.2 主力开发什么

| 优先级 | 内容 | 理由 |
|--------|------|------|
| **P0 必须自研** | 安全护栏（IntentClassifier/PermissionManager/PrivilegeBroker）、OS 感知管道、审计完整性、事务性回滚 | 核心竞争力，框架无法提供 |
| **P1 借壳自研** | Agent Loop 检查点持久化、任务分解 DAG、结构化回滚 | 参考 LangGraph/LangChain 设计，自实现 ~200 行 |
| **P2 直接复用** | Mem0 语义记忆、E2B/Docker 沙箱、OpenTelemetry 可观测 | 成熟方案，接入即可 |
| **P3 按需裁剪** | 多 Agent 高级编排（Flock 黑板模式）、可视化工作流 | 非演示必需，后续增强 |

**来源**：DOC-17 第 4 节 Build vs Buy 决策矩阵、DOC-15 第 7 节优先级建议

### 1.3 架构蓝图

```
┌─────────────────────────────────────────────────────────────────────┐
│                        OpsAgent 架构总览                              │
│                                                                      │
│  ┌──────────────┐    ┌──────────────────┐    ┌──────────────────┐   │
│  │  用户/告警    │───▶│  Plan+ReAct      │───▶│  AuditLogger      │   │
│  │  (REPL/API)  │    │  Hybrid Loop     │    │  (SHA-256 哈希链) │   │
│  └──────────────┘    │  ┌────────────┐  │    └──────────────────┘   │
│                       │  │ Plan Phase │  │                           │
│                       │  │ (任务分解)  │  │    ┌──────────────────┐   │
│                       │  └─────┬──────┘  │    │  CheckpointManager│   │
│                       │        ▼          │    │  (SQLite 持久化)  │   │
│                       │  ┌────────────┐  │    └──────────────────┘   │
│                       │  │ ReAct Loop │  │                           │
│                       │  │ T→A→O 循环 │  │    ┌──────────────────┐   │
│                       │  └─────┬──────┘  │    │  ContextCompressor│   │
│                       └────────┼─────────┘    │  (L1a/L1b/L2+AFM) │   │
│                                │              └──────────────────┘   │
│              ┌─────────────────┼──────────────────┐                  │
│              ▼                 ▼                   ▼                  │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────┐       │
│  │ 安全护栏(自研) │  │ 工具层(MCP)  │  │ 记忆系统              │       │
│  │              │  │              │  │                      │       │
│  │ L1 绝对黑名单 │  │ ToolRegistry │  │ Working Memory       │       │
│  │ L2 YAML规则  │  │ MCPRouter    │  │   (messages缓冲)     │       │
│  │ L3 LLM审查   │  │ exec/read/   │  │ Episodic Memory      │       │
│  │ Permission   │  │ perception   │  │   (ContextCompressor) │       │
│  │ Manager      │  │ 工具集       │  │ Semantic Memory      │       │
│  │ Privilege    │  │              │  │   (Mem0 集成)         │       │
│  │ Broker       │  │ MCP生态      │  │ Procedural Memory    │       │
│  │ PromptInj    │  │ 17,500+工具  │  │   (skills/ SKILL.md) │       │
│  │ Detector     │  │              │  │ Context Memory       │       │
│  └──────┬───────┘  └──────┬───────┘  │   (PerceptionAgg.)   │       │
│         │                 │          └──────────────────────┘       │
│         ▼                 ▼                                          │
│  ┌──────────────────────────────────────────────┐                   │
│  │           执行层                              │                   │
│  │                                              │                   │
│  │  PrivilegeBroker(sudo 三账号)                 │                   │
│  │  SandboxExecutor(E2B/Docker, 高风险命令隔离)   │                   │
│  │  SnapshotManager(执行前快照 + 回滚)            │                   │
│  └──────────────────────────────────────────────┘                   │
│                                                                      │
│  ┌──────────────────────────────────────────────┐                   │
│  │           感知层 (自研, 差异化优势)             │                   │
│  │                                              │                   │
│  │  DiskCollector  ProcessCollector             │                   │
│  │  NetworkCollector  LogCollector              │                   │
│  │  PerceptionFilter(基线对比+冷却过滤)           │                   │
│  │  PerceptionAggregator(上下文自适应注入)        │                   │
│  └──────────────────────────────────────────────┘                   │
│                                                                      │
│  ┌──────────────────────────────────────────────┐                   │
│  │  多 Agent 协作 (P3, 按需)                      │                   │
│  │                                              │                   │
│  │  Analyst ──▶ Executor ──▶ Auditor            │                   │
│  │  (只读诊断)    (安全执行)    (结果审计)         │                   │
│  │  黑板模式(Flock风格, 类型订阅)                 │                   │
│  └──────────────────────────────────────────────┘                   │
└─────────────────────────────────────────────────────────────────────┘

图例：
  实线框 = 已实现/可立即使用
  虚线框 = 待实现/待接入
  粗边框 = 核心竞争力（自研）
  细边框 = 复用/借鉴组件
```

**来源**：DOC-17 第 1 节推荐技术栈、DOC-18 第 1.1 节推荐模式选择、DOC-19 第 3 节架构对齐审计

---

## 二、安全运维 Agent 能力模型

### 2.1 六大能力维度

| 能力维度 | 定义 | 当前 OpsAgent 覆盖度 | 行业对标 | 提升路径 |
|---------|------|---------------------|---------|---------|
| **感知能力** | OS 状态采集、异常检测基线 | **75%** — PerceptionCollector 已覆盖磁盘/进程/网络/日志，Filter 基线对比+冷却过滤已实现 | SentinelCloud 5 Agent 闭环观察层 | 接入 Prometheus 指标采集、增加 eBPF 实时事件流（RAVN <10ms 推理） |
| **诊断能力** | 根因分析、关联推理、证据链构建 | **40%** — 仅有 ReAct 推理，无结构化诊断模板、无多假设对比、无置信度评分 | OpenSRE 结构化事件调查+关联根因分析 | 实现 Analyst 角色（结构化诊断报告 + confidence score）、接入多数据源交叉验证 |
| **行动能力** | 安全执行、事务性回滚、爆炸半径控制 | **50%** — PrivilegeBroker 降权执行优秀，但回滚完全缺失，无快照机制 | agentsh FUSE+seccomp 内核级执行+ACID 回滚 | 实现 SnapshotManager（L1 文件级快照+恢复）、参考学术事务性工具调用论文 |
| **学习能力** | 语义记忆、经验积累、知识复用 | **15%** — 仅 ContextCompressor 情节摘要，无语义记忆，无跨会话学习 | Mem0 91% 延迟降低、Letta 自主记忆管理 | 集成 Mem0 语义记忆、实现 session_digest 自动加载、AFM 重要性评分 |
| **协作能力** | 多 Agent 分工、人机协同、审批流转 | **10%** — HITL 同步阻塞、teams/ 空目录、多 Agent 未开始 | SentinelCloud 5 Agent 闭环、OpenDerisk 3000+ DAU | 实现 Analyst/Executor/Auditor 三元组、异步 HITL（借鉴 LangGraph interrupt） |
| **安全能力** | 纵深防御、审计追踪、注入防护 | **85%** — 三层防御(L1/L2/L3)行业领先，注入检测完善，但审计未接入、熔断缺失 | CaMeL 双 LLM 可证明安全、STAC 全序列审查 | 接入 AuditLogger SHA-256 哈希链、实现 CircuitBreaker、补全事后响应层 |

### 2.2 综合能力雷达图

```
               感知能力 (75%)
                   ▲
                  /|\
                 / | \
                /  |  \
    安全能力    /   |   \    诊断能力
    (85%)     /    |    \    (40%)
             /     |     \
            /      |      \
           /       |       \
          /        |        \
         /         |         \
        ───────────┼───────────
    协作能力       |       行动能力
    (10%)          |       (50%)
                   |
              学习能力 (15%)
```

**当前综合覆盖度：约 46%（加权平均）**
**12 个月目标覆盖度：约 78%**

**来源**：DOC-19 第 8 节行业对标、DOC-15 第 6 节差距分析、DOC-18 第 5 节多 Agent 编排

---

## 三、组件选型决策

### 3.1 编排模式：Plan + ReAct 混合模式

| 模式 | 优势 | 劣势 | 安全运维适用性 |
|------|------|------|-------------|
| 纯 ReAct | 灵活、交互式、适合未知场景 | 无全局计划、容易短视、token 消耗高 | 故障诊断、安全事件响应 |
| 纯 Plan-Execute | 可审查计划、可并行执行、token 效率高 | 僵化、无法适应环境变化 | 定期巡检、批量部署 |
| **Plan + ReAct 混合** | 兼具两者优势，根据任务复杂度动态切换 | 实现复杂度中等 | **推荐** — 覆盖全部运维场景 |

**推荐理由**：
1. GAIA benchmark 实验：scaffold 选择对准确率影响高达 28pp，Plan-then-Execute 在 Level 2 最准确最便宜 (arXiv 2606.08529)
2. 安全运维场景中，安全事件响应需要 ReAct 灵活，定期巡检需要 Plan-Execute 合规
3. Plan 阶段可以对整个执行计划做安全审查，提供纯 ReAct 不具备的结构性防御力

**来源**：DOC-18 第 1.1 节推荐模式、DOC-18 第 2 节深度对比

### 3.2 记忆方案：Mem0 + 现有 ContextCompressor

| 方案 | 架构 | 集成难度 | 自主管理 | 运维场景匹配 | 推荐度 |
|------|------|---------|---------|------------|--------|
| **Mem0** | LLM 驱动事实提取 + 向量 DB | **低**（独立库） | ADD/UPDATE/DELETE/NOOP | **高**（历史任务结果索引） | **首选** |
| Letta | OS 虚拟内存类比，全栈 Agent Runtime | **高**（需替换整个 Loop） | 完全自主 | 中（memory 管理控制权交给 LLM 不可接受） | 备用 |
| 完全自研 | sqlite-vec + 自定义逻辑 | **中** | 完全可控 | 高 | 评估中 |

**推荐理由**：
1. Mem0 是**可插拔的记忆层**（library），不替换 Agent Loop
2. Letta 要求 Agent 在 Letta Runtime 内运行，意味着放弃三层安全护栏——安全运维场景不可接受
3. ENGRAM 论文核心结论：**谨慎的类型化 + 简单检索 > 复杂架构** — Mem0 的简洁设计符合这一原则
4. 91% 延迟降低、90%+ token 节省、26% 准确性提升 vs OpenAI Memory

**记忆分层架构**：
```
会话内短期记忆   → 自研（messages + ContextCompressor）
跨会话情节记忆   → 自研（session_digest 自动加载）
跨会话语义记忆   → Mem0（历史任务结果索引）
程序性记忆       → 自研（skills/ SKILL.md 渐进式加载）
感知记忆         → 自研（PerceptionAggregator OS 快照）
```

**来源**：DOC-17 第 3.2 节记忆系统对比、DOC-18 第 3 节记忆集成方案、DOC-15 第 5.2 节记忆系统

### 3.3 上下文压缩：现有方案 + AFM 增强

| 方案 | 压缩率 | 安全信息保留 | 集成难度 | 推荐度 |
|------|--------|------------|---------|--------|
| 现有 OpsAgent L1a/L1b/L2 | 中等 | 中等（模板缺乏重要性评分） | N/A（已实现） | 基础方案 |
| **现有 + AFM 三档保真度** | **66% token 减少** | **高**（CRITICAL 强制 FULL） | **低**（叠加到现有压缩器） | **推荐** |
| LLMLingua-2 | 2-5x | **差**（token 级删除，丢失运维数据） | 中 | 不推荐 |

**核心改进点**：
1. 双层自动触发（50% + 75%）— 借鉴 Hermes Agent（来源：DOC-17 第 5.3 节）
2. AFM 重要性评分（FULL/COMPRESSED/PLACEHOLDER）— 安全信号强制 FULL（来源：DOC-18 第 4 节）
3. 滑动窗口（最近 3 turn 完整保留）— 借鉴 SWE-AGILE（来源：DOC-18 第 4.3 节）
4. 结构化摘要模板增强 — Factory AI 评测结构化摘要得分最高 3.70/5.0（来源：DOC-15 第 5.5 节）

**来源**：DOC-18 第 4 节上下文压缩方案、DOC-15 第 5.5 节

### 3.4 多 Agent 编排：黑板模式（Flock 风格）

| 模式 | 适用规模 | 上下文隔离 | 可扩展性 | 安全运维适用性 |
|------|---------|-----------|---------|-------------|
| 层级式 (Manager-Worker) | 3-10 Agent | Manager 控制 | 中 | 高 — 三元组基础 |
| **黑板模式 (Blackboard)** | **3-20 Agent** | **Agent 只订阅相关类型** | **高（O(n) 复杂度）** | **最高 — 推荐** |
| Swarm (Handoff) | 2-10 Agent | 每次交接重置 | 低 | 低 — 循环支持弱 |

**推荐理由**：
1. 松耦合 — Agent 只依赖数据类型，不依赖其他 Agent 存在
2. 可观测 — 黑板上所有中间产物可见、可审计（安全运维核心需求）
3. 可扩展 — 后续增加 Specialist Agent 只需订阅新数据类型
4. 容错 — 一个 Agent 失败不影响其他 Agent
5. 上下文隔离 — 每个 Agent 只看到自己订阅的类型，不加载完整历史（节省 39% token）

**三元组通信流**：
```
Task ──▶ Analyst(订阅 Task) ──▶ Diagnosis(发布到黑板)
                                       │
                                       ▼
                               Executor(订阅 Diagnosis)
                                       │
                                       ▼
                               ExecutionResult(发布到黑板)
                                       │
                                       ▼
                               Auditor(订阅 ExecutionResult)
                                       │
                                       ▼
                               AuditReport(发布到黑板)
```

**来源**：DOC-18 第 5 节多 Agent 编排模式、DOC-15 第 1.4 节多 Agent 协作论文

### 3.5 工具协议：MCP（事实标准）

**决策**：直接采用 MCP，不自研工具协议。

**证据**：
- 2025-12 Anthropic 捐赠 MCP 给 Linux Foundation
- 2026-03 SDK 月下载 97M，公开 MCP 服务器 17,500+
- 所有主流框架已原生支持 MCP（CrewAI、LangGraph、Agno、OpenAI SDK）
- OpsAgent 已有 MCPRouter（s19）集成基础

**来源**：DOC-17 第 3.4 节工具系统、DOC-15 第 3.4 节 MCP 共识

### 3.6 LLM 模型选择：DeepSeek 为主，Qwen 备用

**决策**：主模型 deepseek-chat（支持 function calling），备用 qwen3-235b。

**风险提示**：deepseek-reasoner (R1) **不支持 function calling**，绝对不能用于工具调用场景。

**来源**：DOC-19 第 2.1 节流式处理、CLAUDE.md 关键约束

---

## 四、自研 vs 复用边界

### 4.1 P0 — 必须自研（核心壁垒，无替代方案）

| 组件 | 文件位置 | 当前状态 | 为什么必须自研 |
|------|---------|---------|-------------|
| **IntentClassifier** | `security/intent_classifier.py` (690行) | ✅ 完成，质量极高 | 通用框架不理解 `rm -rf /` 和 `rm /tmp/cache` 的区别 |
| **PermissionManager** | `security/permission_manager.py` (143行) | ✅ 完成 | 框架只有 allow/deny/ask 三态，OpsAgent 需要 4 种权限模式 + 爆炸半径 |
| **PrivilegeBroker** | `security/privilege_broker.py` (320行) | ✅ 完成 | 无框架提供最小权限的临时凭证颁发 |
| **PromptInjectionDetector** | `security/prompt_injection.py` (164行) | ✅ 完成 | 通用框架没有运维场景的注入检测 |
| **OS 感知管道** | `perception/collector.py` + `filter.py` + `aggregator.py` (815行) | ✅ 完成 | 运维专用的差异化能力，无框架提供 |
| **审计完整性** | `managers/audit_logger.py` (139行) | ⚠ 完成但**未接入** | SHA-256 链式审计是合规基础，框架不提供 |
| **事务性回滚** | `rollback/` 目录 | ❌ 空壳 | ACID 快照/回滚是核心差异化，无框架提供 |

**来源**：DOC-19 第 2 节模块审计、DOC-17 第 4.2 节必须自研

### 4.2 P1 — 借壳自研（参考开源设计，自研实现）

| 组件 | 参考设计 | 自研位置 | 预估代码量 | 理由 |
|------|---------|---------|-----------|------|
| **CheckpointManager** | LangGraph SqliteSaver | `managers/checkpoint_manager.py` | ~200 行 | Loop 决定了安全插入点的存储格式，必须自控 |
| **TaskDecomposer** | LangChain Plan-and-Execute | `core/task_decomposer.py` | ~300 行 | 任务分解需要理解安全运维语义 |
| **SnapshotManager** | 学术事务性工具调用论文 | `rollback/snapshot.py` | ~150 行 | 回滚与安全护栏深度耦合 |
| **TeamOrchestrator** | CrewAI 角色模型 + Flock 黑板 | `teams/orchestrator.py` | ~400 行 | 角色权限边界需要与 PermissionManager 联动 |

**来源**：DOC-17 第 4.2 节可以包装、DOC-15 第 5.1/5.4 节

### 4.3 P2 — 直接复用（成熟方案，接入即可）

| 组件 | 方案 | 接入方式 | 风险 |
|------|------|---------|------|
| **语义记忆** | Mem0 (`pip install mem0ai`) | `managers/semantic_memory.py` 封装 | 低。REST API/Python SDK，松耦合 |
| **代码执行沙箱** | E2B / Docker SDK | `security/sandbox_executor.py` | 中。E2B 需网络；Docker 备选 |
| **可观测性** | OpenTelemetry | 为 Agent Loop 和工具调用添加 Span | 低。行业标准 |
| **MCP 工具生态** | MCP 协议 | 现有 MCPRouter 扩展 | 低。17,500+ 现成工具 |
| **向量检索** | Qdrant / Chroma | Mem0 内置支持 | 低。可自托管 |

**来源**：DOC-17 第 1 节可以直接用的、DOC-17 第 5.1/5.2 节集成示例

### 4.4 P3 — 可裁剪（按需扩展，非演示必需）

| 组件 | 方案 | 触发条件 |
|------|------|---------|
| **多 Agent 高级编排** | Flock 黑板模式 | 任务复杂度超出单 Agent 能力 |
| **可视化工作流** | 参考 Dify 画布设计 | 需要非技术用户操作 |
| **容器级沙箱** | gVisor / Kata Containers | 需要跨机器部署 |
| **Cron 调度器** | 自研 CronScheduler | 需要定时巡检 |
| **Plugin 系统** | 渐进式加载 | 工具数量超过 50+ |

**来源**：DOC-15 第 7 节 Tier 4、DOC-17 第 4.2 节可以借鉴设计

---

## 五、开发路线图

### 5.1 短期（1-2 周，修复致命问题，让系统跑通完整链路）

| # | 任务 | 具体改动 | 预估工时 | 验证标准 | 来源 |
|---|------|---------|---------|---------|------|
| **S1** | **接入 AuditLogger** | `core/agent_loop.py`: 在 `_phase0_init` 初始化 AuditLogger；在 `_handle_single_tool` 的工具执行前后调用 `log()`；在 `_phase5_archive` 写入审计结束标记 | 2h | 运行一次完整任务，检查审计 JSONL 文件包含完整操作链和 SHA-256 哈希链 | DOC-19 P0-1 |
| **S2** | **接入 TaskManager** | `core/agent_loop.py`: 在 `_handle_message` 开始时调用 `create_task()`；在 `_phase3_reason` 设置 `active_task_id`；在 `_phase4_execute` 更新任务状态；在 `_phase5_archive` 标记任务完成 | 2h | 运行一次完整任务，检查 SQLite tasks 表记录了完整的状态转移链 | DOC-19 P0-2 |
| **S3** | **修复 L2 压缩崩溃 bug** | `core/context_compressor.py`: 在 `ContextCompressor` 基类中添加 `on_message_added(msg)` 和 `on_message_removed(msg)` 方法，从 `_count` 更新 `_running_tokens`；或将调用点改为直接 recount | 1h | 构造长会话（>50轮），触发 L2 压缩，确认不抛出 AttributeError | DOC-19 P0-3 |
| **S4** | **解决 Hook 双轨制** | 删除 `hooks/` 目录（6个Hook脚本+1个session_init），保留 `hook_manager.py` 的合约定义作为未来扩展点；当前内联安全逻辑质量已足够高 | 4h | Hook 脚本和相关导入移除后，`pytest tests/` 全部通过 | DOC-19 P1-1 |
| **S5** | **创建 CircuitBreaker** | `core/circuit_breaker.py`: 实现 CLOSED→OPEN→HALF_OPEN 三态状态机；基于 `StateStore.circuit_state` 表持久化；在 `_handle_message` 入口处检查熔断状态 | 3h | 连续 3 次同类型高危操作被拒绝后，状态进入 OPEN，后续请求直接返回拒绝 | DOC-19 P1-2 |
| **S6** | **加载 Skills** | `core/system_prompt.py`: 扫描 `skills/` 目录，提取 SKILL.md 标题列表注入 system prompt；实现使用时按需加载完整内容 | 1h | LLM 在 system prompt 中看到可用技能列表，能在相关场景引用 | DOC-19 P1-3 |
| **S7** | **修复依赖缺失** | 安装 `rich`；移除 `requirements.txt` 中未使用的 `pydantic` 和 `croniter` | 0.5h | `pip install -r requirements.txt` 无报错，`python main.py` 正常启动 | DOC-19 1.3 节 |

**短期总工时：约 13.5 小时（2 个工作日）**
**完成后系统集成度从 D(55%) → B(75%)**

### 5.2 中期（2-4 周，接入外部组件，提升智能水平）

| # | 任务 | 具体改动 | 预估工时 | 验证标准 | 来源 |
|---|------|---------|---------|---------|------|
| **M1** | **Mem0 语义记忆集成** | 新增 `managers/semantic_memory.py`（参阅 DOC-17 第 5.1 节完整代码）；在 `AgentLoop._handle_message` 中 LLM 调用前检索记忆，任务完成后存储记忆；扩展 `SystemPromptBuilder` 注入记忆上下文 | 8h | 第二次询问相同类型问题时，Agent 能引用上次的解决经验 | DOC-17 第 5.1 节 |
| **M2** | **Agent Loop 检查点持久化** | 新增 `managers/checkpoint_manager.py`（参阅 DOC-17 第 5.4 节完整代码）；每个 turn 结束后自动写入检查点；启动时检测未完成会话并提示恢复 | 4h | 会话中途 Ctrl+C 退出，重新启动后能恢复到最后一个检查点 | DOC-17 第 5.4 节 |
| **M3** | **上下文压缩 AFM 增强** | `core/context_compressor.py`: 新增 `afm_score_messages()` 方法（参阅 DOC-18 第 4.3 节代码）；双层自动触发（50%/75%）；结构化摘要模板增强为 6 字段格式；大输出预压缩（>5KB 工具输出立即摘要） | 6h | 100 轮长会话不崩溃，压缩后仍保留安全关键信息（PID/错误码/操作决策） | DOC-18 第 4.3 节 |
| **M4** | **SnapshotManager 基础实现** | `rollback/snapshot.py`: 实现 L1 文件级快照（高危命令执行前 `cp -a` 关键文件到快照目录）；`rollback/recovery.py`: 实现基础恢复（`cp` 快照回原位）；与 PermissionManager 联动（CRITICAL 操作强制快照） | 4h | 执行 `rm /tmp/test.txt` 后，能从快照恢复该文件 | DOC-15 第 7 节 Tier 2 |
| **M5** | **异步 HITL 改造** | `core/agent_loop.py`: 将同步阻塞的 `input()` 改造为异步 `interrupt()` 模式（参考 LangGraph）；审批回调通过 CLI 命令 `/approve <id>` 或 `/deny <id>` 恢复执行 | 4h | 审批等待期间 Agent 不阻塞，可通过独立命令处理审批 | DOC-17 第 3.1 节 |
| **M6** | **补充核心测试** | `tests/test_agent_loop.py`: AgentLoop 集成测试（mock LLM）；`tests/test_privilege_broker.py`: PrivilegeBroker 单元测试；`tests/test_context_compressor.py`: L2 压缩回归测试 | 8h | 测试覆盖率从 35% 提升到 60%+ | DOC-19 第 7 节 |

**中期总工时：约 34 小时（1 周全职）**
**完成后核心能力覆盖度从 46% → 60%**

### 5.3 长期（1-3 月，架构增强，达到生产级）

| # | 任务 | 具体改动 | 预估工时 | 验证标准 | 来源 |
|---|------|---------|---------|---------|------|
| **L1** | **Plan + ReAct 混合模式** | `core/task_decomposer.py`: LLM 驱动任务复杂度判断 + DAG 分解；`core/agent_loop.py`: 在 `_handle_message` 入口添加复杂度路由（简单→ReAct，复杂→Plan+ReAct）；Plan 阶段全步骤安全审查 | 16h | 输入"检查 3 台机器的磁盘、内存、网络状态并生成报告"时，自动分解为并行子任务执行 | DOC-18 第 2.4 节 |
| **L2** | **Analyst/Executor/Auditor 三元组** | `teams/analyst.py`: Analyst Agent（只读工具，结构化诊断报告）；`teams/executor.py`: Executor Agent（基于诊断执行，权限受限）；`teams/auditor.py`: Auditor Agent（验证执行结果，决定回滚）；`teams/orchestrator.py`: 黑板模式编排器（参考 Flock） | 24h | 诊断场景：Analyst 诊断 → Executor 修复 → Auditor 验证，形成闭环 | DOC-18 第 5.3 节 |
| **L3** | **MCP 生态接入** | 接入运维 MCP Server（Kubernetes/Docker/SSH）；MCP 工具描述净化（PromptInjectionDetector）；MCP 工具信任等级标记（内置 > 知名社区 > 未知） | 8h | 通过 MCP 协议调用远程主机的 kubectl 命令，走同一安全管道 | DOC-17 第 3.4/6.5 节 |
| **L4** | **Cron 调度器** | `core/cron_scheduler.py`: 定时任务注册和执行；与 TaskManager 集成（cron 触发创建 TaskRecord） | 8h | 配置"每小时检查磁盘使用率"，Agent 按时自动执行并报告 | DOC-15 第 5.9 节 |
| **L5** | **生产环境加固** | 资源限制（命令超时/内存限制）；速率限制（LLM API 调用 + 工具执行）；配置版本化 + 热重载；结构化 JSONL 审计对齐 OTEL 语义约定 | 16h | 生产环境部署 checklist 全部通过 | DOC-15 第 5.7/5.9 节 |
| **L6** | **CI/CD + 覆盖率达标** | `.github/workflows/test.yml`: pytest + coverage + bandit；覆盖率阈值 80%；pre-commit hooks（black + isort + ruff） | 4h | 每次 push 自动运行测试，覆盖率不达标阻断合并 | DOC-19 第 7.4 节 |

**长期总工时：约 76 小时（3-4 周全职）**
**完成后核心能力覆盖度从 60% → 78%**

---

## 六、风险矩阵

### 6.1 已知风险（DOC-19 审计发现）

| 风险 | 概率 | 影响 | 缓解措施 | 来源 |
|------|------|------|---------|------|
| **L2 压缩崩溃** — 长会话必崩 | **确定** | 高 | **短期 S3 修复**：添加 `on_message_added`/`on_message_removed` 方法 | DOC-19 2.2节 |
| **审计日志缺失** — 演示跑不通完整链路 | **确定** | **致命** | **短期 S1 接入**：3 个调用点接入 AuditLogger | DOC-19 P0-1 |
| **TaskManager 未接入** — 无任务状态跟踪 | **确定** | 高 | **短期 S2 接入**：在主循环埋点 TaskManager | DOC-19 P0-2 |
| **Hook 双轨制** — 维护成本翻倍 | 中 | 中 | **短期 S4 删除 hooks/**：内联安全逻辑已足够 | DOC-19 P1-1 |
| **CircuitBreaker 不存在** — 连续失败无保护 | 低(演示) | **致命**(生产) | **短期 S5 创建**：三态状态机 + SQLite 持久化 | DOC-19 P1-2 |
| **依赖缺失** — rich 未安装，启动失败 | 中 | 中 | **短期 S7 修复**：补全依赖，清理冗余 | DOC-19 1.3节 |

### 6.2 集成风险（DOC-17/18 外部依赖）

| 风险 | 概率 | 影响 | 缓解措施 | 来源 |
|------|------|------|---------|------|
| **Mem0 LLM 成本** — 事实提取需额外 token | 中 | 低 | 仅存储关键任务结果，不存储每次对话；使用低成本模型做事实提取 | DOC-17 第 5.1 节 |
| **Mem0 检索质量** — 运维术语匹配差 | 中 | 中 | 添加运维领域同义词映射；手动构建种子记忆库 | DOC-17 第 5.1 节 |
| **E2B 网络依赖** — 离线环境不可用 | 低 | 高 | Docker SDK 作为本地备选方案（DOC-17 第 5.2 节已实现） | DOC-17 第 5.2 节 |
| **MCP Tool Poisoning** — 恶意 Server 注入指令 | 中 | **致命** | MCP 工具描述走 PromptInjectionDetector 净化；工具分信任等级 | DOC-18 第 6.3 节 |
| **MCP 协议变更** — 2026-07 RC 废弃部分特性 | 低 | 中 | 关注 SEP-2575（无状态架构），现有实现兼容性影响小 | DOC-18 第 6.2 节 |

### 6.3 架构风险

| 风险 | 概率 | 影响 | 缓解措施 | 来源 |
|------|------|------|---------|------|
| **过度工程化** — 实现不需要的高级特性 | 中 | 中 | 严格按 P0→P1→P2→P3 优先级推进；每个阶段有明确的验证标准和停止条件 | DOC-15 第 7 节 |
| **欠工程化** — 安全护栏有缺口 | 低 | **致命** | 安全模块全部走三层防御，不跳过任何一层；引入新工具必须先过权限门 | DOC-15 第 5.6 节 |
| **架构腐化** — 不断打补丁导致设计退化 | 中 | 中 | 每次改动必须更新 DESIGN.md 对应章节；ADR 记录关键决策 | DOC-19 第 3 节 |
| **测试债** — 覆盖率持续低迷 | 高 | 中 | 中期 M6 补充核心测试；长期 L6 CI 强制覆盖率阈值 | DOC-19 第 7 节 |

### 6.4 模型风险

| 风险 | 概率 | 影响 | 缓解措施 | 来源 |
|------|------|------|---------|------|
| **DeepSeek R1 不支持 function calling** | **确定** | **致命** | 工具调用场景强制使用 `deepseek-chat`；R1 仅用于纯推理场景（Plan 生成/诊断分析） | CLAUDE.md 关键约束 |
| **DeepSeek API 不稳定** — 限流/降级 | 中 | 高 | L3 LLM 审查在 API 不可用时降级为 MEDIUM + needs_human（已实现）；考虑 Qwen3 作为完全备选 | DOC-19 第 5.2 节 |
| **DeepSeek reasoning_content 膨胀** | 中 | 中 | 每轮结束后清理 reasoning_content（已实现） | DOC-19 第 4.4 节 |
| **Qwen3-235b 128K 上下文压缩阈值** | 中 | 中 | `COMPACT_TOKEN_THRESHOLD` 按模型动态设置，不硬编码 150000 | DOC-19 第 2.2 节 |

---

## 七、决策记录（ADR 格式）

### ADR-001: 编排模式 — Plan + ReAct 混合模式

- **状态**：已决策
- **背景**：OpsAgent 当前是纯 ReAct 模式（`agent_loop.py` while True 循环），但安全运维场景同时需要灵活响应（ReAct）和可审查计划（Plan-Execute）
- **决策**：采用 Plan + ReAct 混合模式。高层（任务分解）用 Plan-Execute，低层（子任务执行）用 ReAct，Plan 失效时降级为纯 ReAct
- **依据**：(1) GAIA benchmark 显示 scaffold 选择影响准确率高达 28pp (arXiv 2606.08529)；(2) AAAI 2026 论文证明 DAG-based planning 解决 ReAct 局部最优陷阱；(3) Plan 阶段可全步骤安全审查，增强结构性防御（STAC 论文结论）
- **替代方案**：纯 ReAct（灵活但无全局计划）、纯 Plan-Execute（可审查但僵化）
- **后果**：需要在 agent_loop.py 中添加复杂度判断和 Plan 阶段，工作量约 16h（长期 L1）

### ADR-002: 记忆方案 — Mem0 + 自研压缩

- **状态**：已决策
- **背景**：OpsAgent 当前无语义记忆（跨会话学习），Letta 提供完整的自管理记忆但需替换 Agent Loop
- **决策**：采用 Mem0（语义记忆）+ 现有 ContextCompressor（会话压缩）+ skills/ 目录（程序性记忆）的分层方案。不使用 Letta
- **依据**：(1) Mem0 是独立 library 不替换 Loop；(2) ENGRAM 论文结论"类型化+简单检索>复杂架构"；(3) Letta 要求 Agent 在 Runtime 内运行，放弃安全护栏不可接受；(4) 91% 延迟降低
- **替代方案**：Letta（全栈 Runtime，集成代价高）、完全自研（工作量大且不如 Mem0 成熟）
- **后果**：需要引入 Mem0 依赖，事实提取有额外 LLM 调用成本

### ADR-003: 上下文压缩 — 现有方案 + AFM 增强

- **状态**：已决策
- **背景**：OpsAgent 已有 L1a/L1b/L2 三级压缩，但存在致命 bug（`on_message_added` 未定义）、阈值硬编码、缺乏重要性评分
- **决策**：修复 L2 压缩 bug + 集成 AFM 三档保真度（FULL/COMPRESSED/PLACEHOLDER）+ 双层自动触发 + 滑动窗口。不使用 LLMLingua-2
- **依据**：(1) Factory AI 评测：结构化摘要得分最高 3.70/5.0；(2) AFM 66% token 减少且保留安全关键事实（CRITICAL 强制 FULL）；(3) LLMLingua-2 是 token 级删除，会丢失运维关键数据（PID/错误码）
- **替代方案**：LLMLingua-2（丢失语义信息）、完全重构（打破现有良好设计）
- **后果**：修复 bug 为短期 S3（1h），AFM 增强为中期 M3（6h）

### ADR-004: 多 Agent 编排 — 黑板模式

- **状态**：已决策，远期实现
- **背景**：OpsAgent 的 teams/ 目录为空，需要实现 Analyst/Executor/Auditor 三元组
- **决策**：采用黑板模式（Flock 风格）实现三元组协作。不使用层级式（Manager-Worker）或 Swarm 模式
- **依据**：(1) 松耦合 — Agent 只依赖数据类型；(2) 可观测 — 黑板中间产物可审计；(3) 可扩展 — O(n) 复杂度而非 O(n^2)；(4) 上下文隔离 — 节省 39% token
- **替代方案**：层级式（Manager 是单点故障）、Swarm（循环支持弱）
- **后果**：长期 L2 实现（24h），非演示必需

### ADR-005: 基础框架 — 不自研，借用设计

- **状态**：已决策
- **背景**：是否需要将 Agent Loop 迁移到 LangGraph 或其他框架
- **决策**：维持自研 LoopState + TRANSITIONS 骨架，借鉴 LangGraph 检查点/中断设计，但不整体迁移到任何框架
- **依据**：(1) 所有 17 个框架在安全维度都不满足 OpsAgent 需求（DOC-17 第 2.19 节总结表）；(2) LangGraph 集成代价高（~3000 行迁移），与精简哲学冲突；(3) 自研 Loop 允许在任意点插入安全检查和审计埋点；(4) Claude Agent SDK 不适合（模型锁定、Loop 不可插入 — DOC-15 第 4.4 节）
- **替代方案**：迁移到 LangGraph（安全插入点难以控制）、迁移到 CrewAI（无安全机制）
- **后果**：需自研检查点持久化（中期 M2，4h），但保持了完全的控制权

---

## 八、下一步行动

### 8.1 本周可立即开始（按顺序）

```
Day 1 (8h):
  ├── S3 修复 L2 压缩 bug (1h)
  │   └── 文件: core/context_compressor.py:162,178
  │   └── 操作: 在 ContextCompressor 中添加 on_message_added/on_message_removed 方法
  │
  ├── S7 修复依赖缺失 (0.5h)
  │   └── 文件: requirements.txt
  │   └── 操作: pip install rich; 移除 pydantic/croniter
  │
  ├── S1 接入 AuditLogger (2h)
  │   └── 文件: core/agent_loop.py
  │   └── 操作: _phase0_init 中 set_audit_logger(); _handle_single_tool 中添加 log() 调用
  │
  ├── S2 接入 TaskManager (2h)
  │   └── 文件: core/agent_loop.py
  │   └── 操作: _handle_message 中 create_task(); _phase4/5 中 transition()
  │
  └── S5 创建 CircuitBreaker (2.5h)
      └── 文件: core/circuit_breaker.py (新建)
      └── 操作: CLOSED→OPEN→HALF_OPEN 三态 + StateStore 持久化

Day 2 (5.5h):
  ├── S4 解决 Hook 双轨制 (4h)
  │   └── 操作: 删除 hooks/ 目录, 清理相关导入, 保留 hook_manager.py 合约
  │
  └── S6 加载 Skills (1.5h)
      └── 文件: core/system_prompt.py
      └── 操作: 取消注释 skills 加载代码, 实现按需加载
```

### 8.2 验证 check list（短期完成后）

- [ ] `python main.py` 正常启动，无 import error
- [ ] `pytest tests/ -v` 全部通过（含新增测试）
- [ ] 执行一次完整运维任务（如"检查磁盘使用率"），确认：
  - [ ] 审计 JSONL 文件记录了完整操作链
  - [ ] SHA-256 哈希链可验证
  - [ ] SQLite tasks 表有完整状态转移记录
  - [ ] 熔断器在连续拒绝 3 次后进入 OPEN 状态
  - [ ] Skills 在 system prompt 中可见
- [ ] 构造长会话（>80 轮），确认：
  - [ ] L2 压缩正确触发
  - [ ] 压缩后保留安全关键信息
  - [ ] 无 AttributeError 崩溃

### 8.3 不要做的事（反模式）

1. **不要迁移到 LangGraph** — 自研 LoopState + TRANSITIONS 已足够好，迁移代价 ~3000 行且失去安全插入点控制
2. **不要集成 Letta** — 替换 Agent Loop 意味着放弃三层安全护栏
3. **不要现在就做多 Agent** — Analyst/Executor/Auditor 在演示阶段非必需，先跑通单 Agent 完整链路
4. **不要引入向量数据库** — 先用 SQLite FTS5 + Mem0 内置 Chroma，Letta benchmark 证明"简单 filesystem > 复杂向量图"
5. **不要删除内联安全逻辑** — 内联 IntentClassifier + PermissionManager 是经过验证的核心价值，即使未来启用 Hook 也应该保留作为兜底
6. **不要过度设计回滚** — 先实现 L1 文件级快照（50 行），ACID 完整事务模型是长期目标

### 8.4 关键参考文件速查

| 需求 | 参考文件 |
|------|---------|
| 要改主循环 | `docs/designs/DOC-4-main-loop.md` + `s00c-query-transition-model.md` |
| 要改安全层 | `docs/designs/DOC-1-security-layer.md` |
| 要改压缩器 | `docs/designs/DOC-12-context-compression.md` |
| 要加新 dataclass | `data-structures.md`（标准形状） |
| Mem0 集成完整代码 | DOC-17 第 5.1 节 |
| AFM 评分完整代码 | DOC-18 第 4.3 节 |
| CheckpointManager 完整代码 | DOC-17 第 5.4 节 |
| 多 Agent 角色定义 | DOC-17 第 5.5 节 |
| 审计日志字段定义 | DOC-19 第 2.22 节 + `docs/designs/DOC-10-audit-log-design.md` |

---

## 附录：来源映射表

| 本文章节 | 主要来源 | 辅助来源 |
|---------|---------|---------|
| 一、核心结论 | DOC-17 第 1 节、DOC-15 第 4.4 节 | DOC-18 第 1.1 节 |
| 二、能力模型 | DOC-19 第 8 节行业对标 | DOC-15 第 6 节差距分析 |
| 三、组件选型 | DOC-17 第 3 节组件对比、DOC-18 第 2-6 节 | DOC-15 第 5 节设计模式 |
| 四、自研 vs 复用 | DOC-17 第 4 节决策矩阵 | DOC-15 第 7 节优先级 |
| 五、开发路线图 | DOC-19 第 9 节问题优先级 | DOC-17 第 5 节集成示例 |
| 六、风险矩阵 | DOC-19 第 1.3/5/6 节 | DOC-17 第 5 节风险标注、DOC-18 第 6.3 节 |
| 七、决策记录 | DOC-18 第 1.1/2-5 节 | DOC-15 第 4.4 节、DOC-17 第 4.2 节 |

---

> **文档版本**: v1.0
> **下次更新**: 短期任务完成后，根据实际执行情况更新路线图
> **维护者**: OpsAgent 架构组
