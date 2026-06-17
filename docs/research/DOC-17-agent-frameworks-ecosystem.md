# Agent 开发框架与组件生态深度调研

> 调研日期：2026-06-13
> 调研范围：15+ Agent 开发框架，组件级对比
> 补充：DOC-15 的框架对比部分（本文聚焦「能否直接用」和「怎么集成」）

---

## 目录

1. [核心结论（TL;DR）](#一核心结论tldr)
2. [框架深度分析](#二框架深度分析)
3. [组件级对比矩阵](#三组件级对比矩阵)
4. [Build vs Buy 决策矩阵](#四build-vs-buy-决策矩阵)
5. [集成方案与代码示例](#五集成方案与代码示例)
6. [参考来源](#六参考来源)

---

## 一、核心结论（TL;DR）

### 一句话总结

**不要从头搭建 Agent 框架。** 现代 Agent 开发的每个组件几乎都有成熟的开源方案。安全运维 Agent 的正确策略是：**自研 Agent Loop（核心差异化）+ 集成现成组件（记忆/工具/编排）+ 借鉴设计（权限/审计）**。

### 可以直接用的（高置信度）

| 组件 | 推荐方案 | 理由 |
|------|---------|------|
| **MCP 工具协议** | MCP (Anthropic/Linux Foundation) | 事实标准，10,000+ 服务器，所有主流框架支持 |
| **记忆存储** | Mem0（48K stars） | 生产级记忆中心，LLM 驱动事实提取，91% 延迟降低 |
| **代码执行沙箱** | E2B / Docker SDK | 安全执行 LLM 生成的代码，生产级隔离 |
| **向量检索** | Qdrant / Weaviate / Chroma | 语义记忆的存储后端，各有所长 |
| **可观测性** | LangSmith / OpenTelemetry | Trace 标准，与 LangGraph 深度集成 |

### 可以包装的（基于现有方案二次开发）

| 组件 | 基础方案 | 需要包装的原因 |
|------|---------|-------------|
| **Agent Loop** | LangGraph（31K stars） | 图状态机太通用，需要包装为安全运维专用语义（危险命令拦截、爆炸半径控制） |
| **多 Agent 编排** | CrewAI 角色模型 / LangGraph 子图 | 需要包装为 Analyst/Executor/Auditor 三角色，加权限隔离 |
| **上下文压缩** | 借鉴 Hermes Agent + LangChain Deep Agents | OpsAgent 已有 ContextCompressor，需要补充结构化摘要模板 |

### 必须自研的（框架无法满足）

| 组件 | 原因 |
|------|------|
| **三层安全护栏** | 没有任何框架提供 OpsAgent 需要的 IntentClassifier + PermissionManager + PrivilegeBroker 三层防御 |
| **事务性回滚** | ACID 风格快照/回滚是 OpsAgent 核心竞争力，框架不提供 |
| **运维专用感知** | 磁盘/进程/网络/日志的 OS 感知管道，通用框架无法提供 |
| **审计完整性** | SHA-256 防篡改审计链，是安全运维 Agent 的合规基础 |

### 推荐技术栈

```
OpsAgent 核心（自研）
├── Agent Loop: LangGraph 图状态机（包装）
├── 记忆系统: Mem0（集成，用于跨会话语义记忆）
│               + ContextCompressor（自研，用于会话内压缩）
├── 工具协议: MCP（集成，事实标准）
├── 多 Agent: CrewAI 角色模型（借鉴设计，自研实现）
├── 沙箱: E2B / Docker（集成，用于代码执行和危险命令隔离）
├── 可观测: LangSmith / OpenTelemetry（集成）
└── 安全/审计/回滚: 完全自研（核心竞争力）
```

---

## 二、框架深度分析

### 评分标准

| 维度 | 权重 | 说明 |
|------|------|------|
| 架构匹配度 | ★★★★★ | 与 OpsAgent 安全运维场景的契合度 |
| 组件丰富度 | ★★★★ | 记忆/工具/编排/安全的内置支持 |
| 成熟度 | ★★★★ | GitHub 活跃度、文档质量、生产案例 |
| 集成难度 | ★★★ | 与现有 OpsAgent 代码的集成成本 |
| 模型自由 | ★★★ | 对 DeepSeek/Qwen 等非 OpenAI 模型的支持 |
| 许可证 | ★★ | 商用限制和合规风险 |

### 2.1 LangGraph (LangChain)

```
GitHub: ★31K | 许可证: MIT | 语言: Python + TypeScript | 最新稳定版: 0.3.x (2026)
```

**核心架构**：图状态机 + 检查点持久化。将 Agent 工作流建模为有向图（节点=处理步骤，边=条件路由），支持循环、分支、并行。每次状态变更自动写入检查点，支持暂停/恢复和时间旅行调试。

```
┌─────────────────────────────────────────────────────┐
│                  LangGraph 架构                       │
│                                                      │
│  StateGraph<T> ──→ 节点(LLM调用/工具执行)             │
│       │              ├─ conditional_edges（分支路由）  │
│       │              ├─ checkpoint（每个 super-step）  │
│       │              ├─ interrupt（人机协同断点）       │
│       │              └─ Send API（动态 fan-out）       │
│       │                                              │
│  Checkpointer ──→ MemorySaver / SqliteSaver / Postgres│
│                                                      │
│  LangSmith ──→ 全链路 Trace / 评估 / 监控             │
└─────────────────────────────────────────────────────┘
```

**组件清单**：

| 组件 | 内置 | 说明 |
|------|------|------|
| Agent Loop | 需自己用 StateGraph 构建 | 提供图执行引擎，Loop 模式需要自己定义 |
| 记忆系统 | 无内置 | 依赖 LangChain 的 Memory 模块或外部方案 |
| 上下文管理 | 无内置压缩 | 依赖 LangChain 的 trim_messages + 自定义压缩 |
| 工具系统 | LangChain 工具生态 + MCP 适配器 | 400+ 预构建工具 |
| 多 Agent | 子图 + Send API | 动态 fan-out，支持并行执行 |
| 人机协同 | interrupt() + Command(resume=) | 异步断点，非阻塞 |
| 检查点/恢复 | 内置（MemorySaver/SqliteSaver/PostgresSaver） | 生产级持久化 |
| 审计 | 无内置 | 依赖 LangSmith trace |

**集成评估**：

- **匹配度**：中高。图状态机适合 OpsAgent 的多阶段运维流程，但需要大量包装才能适配安全运维语义
- **集成难度**：高。LangGraph/LangChain 生态系统重，依赖较多。但可以只用 `langgraph` 核心（不含 LangChain）
- **模型自由**：高。通过 LangChain 的 ChatModel 抽象支持所有主流模型
- **DOC-15 补充**：DOC-15 已覆盖基础架构。补充发现：
  - v0.3+ 引入 `Command` API 支持外部事件驱动的状态更新（如权限审批回调）
  - `interrupt()` 是异步非阻塞的，比 OpsAgent 当前的同步 HITL 更优雅
  - 检查点支持自定义序列化，可以只持久化关键字段（避免全量 messages 写入）

**生产案例**：
- Elastic Security 使用 LangGraph 构建安全分析 Agent（2025）[置信度: Medium]
- Replit Agent 基于 LangGraph（引发著名的"删库"事件，反面教材）[置信度: High]

**对 OpsAgent 的结论**：**LangGraph 的检查点和中断机制值得借鉴，但不建议整个 Agent Loop 迁移到 LangGraph**。（1）引入依赖太重，与 OpsAgent 的精简哲学冲突；（2）自研 LoopState + TRANSITIONS 已经足够好；（3）可以借鉴 `interrupt()` 的异步模式改进 HITL。

---

### 2.2 CrewAI

```
GitHub: ★51K | 许可证: MIT | 语言: Python | 月下载: 5.2M+
```

**核心架构**：角色式多 Agent 协同。核心抽象：`Agent(Role/Goal/Backstory)` → `Task` → `Crew`（编排执行）。v2 引入 `Flows`（事件驱动工作流），支持结构化 Pipeline。原生支持 MCP 和 A2A 协议。

**组件清单**：

| 组件 | 内置 | 说明 |
|------|------|------|
| Agent Loop | 内置（Crew 执行引擎） | 顺序/层级两种模式 |
| 记忆系统 | 支持（短期/长期/实体/用户） | 可配置，需外部存储 |
| 上下文管理 | 无内置压缩 | Token 超限时可能失败 |
| 工具系统 | 原生 MCP + A2A | 工具注册通过装饰器 |
| 多 Agent | 核心特性 | Role/Goal/Backstory 角色模型 |
| 权限/安全 | 无 | 无内置安全机制 |
| 审计 | 无 | 依赖外部日志 |

**集成评估**：

- **匹配度**：中。角色模型（Analyst/Executor/Auditor）天然契合 OpsAgent 的 teams/ 设计
- **集成难度**：低。API 简洁，50 行代码可运行
- **模型自由**：高。支持 100+ 模型提供商
- **不适合直接用的原因**：
  1. 角色扮演增加 LLM 开销（Agent 需"维持人设"），对 token 敏感的安全运维场景不友好
  2. 无安全检查点——Agent 可能执行危险操作而 CrewAI 不拦截
  3. 调试困难——多 Agent 对话是不透明的黑盒

**对 OpsAgent 的结论**：**借鉴角色模型设计，不自研时用 CrewAI 做原型验证**。OpsAgent 的 Analyst/Executor/Auditor 三角色可以参考 CrewAI 的 Role/Goal/Backstory 模板化设计。

---

### 2.3 AutoGPT (v2 架构)

```
GitHub: ★176K | 许可证: MIT | 语言: Python | 状态: Forge 重写导致社区分化
```

**核心架构**：经典 ReAct 循环 + 混合记忆（向量DB + SQLite）+ 插件系统。v2 重构分离 app/library 代码，引入 Block 系统（可组合的 Agent 构建块）。

**DOC-15 已有内容**：DOC-15 第 2.1 节已覆盖基础架构和记忆分类。

**补充发现（2026）**：

- AutoGPT 社区在 Forge 重写后分化严重，v2 稳定性问题未完全解决
- 曾经的开源标杆现在主要用于研究和原型，生产部署比例低
- 核心洞见仍然有效：混合记忆（向量 + 结构化 SQLite）是 Agent 记忆的有效模式

**对 OpsAgent 的结论**：**不推荐作为基础框架**。但其记忆分类设计（短期/长期/外部）和插件注册机制值得参考。DOC-15 已有详细分析，此处不再展开。

---

### 2.4 Agno

```
GitHub: ★40K | 许可证: Apache 2.0 | 语言: Python | 最新: v2.6.5 (2026-05)
```

**核心架构**：三层平台——Framework（构建 Agent/Team/Workflow）+ AgentOS Runtime（FastAPI 后端，会话级服务）+ AgentOS Control Plane（UI 测试/监控/管理）。

**关键性能指标（vs 竞品）**：

| 指标 | Agno | LangGraph | CrewAI |
|------|------|-----------|--------|
| Agent 实例化 | **3us** | 1,587us (529x) | 210us |
| 内存占用 | **6.6 KiB** | 161 KiB (24x) | 66 KiB |

**组件清单**：

| 组件 | 内置 | 说明 |
|------|------|------|
| Agent Loop | 内置 | ~3us 初始化，无状态设计 |
| 记忆系统 | 内置（Memory 类） | 用户记忆 + 会话记忆 + 知识库 |
| 上下文管理 | 内置压缩 | session_summary + 历史截断 |
| 工具系统 | 100+ 内置集成 + MCP | 工具函数 + ToolKit |
| 多 Agent | Team（4 种模式：coordinate/route/broadcast/tasks） | 动态团队生成 |
| 安全 | Guardrails（输入/输出验证） | 非内核级安全 |
| 调度 | 内置 cron | 无需 Airflow/DAGs |
| 可观测 | AgentOS UI + OpenTelemetry | 全链路监控 |
| 审计 | AgentOS audit log | 生产级日志 |

**v2.6 重大更新（2026-04）**：AgentOS 现在可以运行非 Agno 构建的 Agent（Claude Agent SDK、LangGraph、DSPy）——通过统一的 `AgentProtocol` 接口，成为框架无关的 Agent 运行时。

**集成评估**：

- **匹配度**：中。轻量化、高性能对于 OpsAgent 的实时运维场景有吸引力
- **集成难度**：低。SDK 简洁，但 AgentOS Runtime 引入了部署复杂度
- **模型自由**：高。支持 100+ 模型提供商

**对 OpsAgent 的结论**：**AgentOS 作为框架无关运行时的设计值得关注，但目前不推荐集成**。OpsAgent 是单机运维 Agent，不需要 AgentOS 的多租户/调度/UI 层。但可以借鉴其 Team 模式的 coordinate/route/broadcast/tasks 四种编排策略。

---

### 2.5 Smolagents (HuggingFace)

```
GitHub: ★27K | 许可证: Apache 2.0 | 语言: Python | 核心代码: ~1,000 行
```

**核心架构**：Code-First 执行范式。`CodeAgent` 写 Python 代码片段作为 Action（而非 JSON 工具调用），由 `PythonExecutor` 执行。比 JSON 工具调用效率高约 30%。

**DOC-15 已有内容**：DOC-15 第 2.1 节已覆盖 Code-First 范式和性能数据。

**补充发现（2026）**：

- v1.26.0 支持 MCP 工具（`ToolCollection.from_mcp()`）
- 多层安全架构：AST 解释器 → Import 白名单 → 操作限制 → 超时 → 远程沙箱（E2B/Docker）
- `ManagedAgent` 支持层级式多 Agent 编排
- 社区建立 5 层 Code-as-Action 评估栈：代码正确性 → 沙箱安全 → 执行成功 → 结果解释 → 轨迹恢复

**对 OpsAgent 的结论**：**Smolagents 的 Code-First 范式和轻量化设计是优秀参考，但安全运维 Agent 不应让 LLM 直接写代码执行**。可以考虑：
- 借鉴其 Code-as-Action 评估栈来评估 Agent 的工具使用质量
- 借鉴其 ManagedAgent 的层级多 Agent 模式
- 不直接使用其 CodeAgent（安全风险：LLM 生成代码执行不可控）

---

### 2.6 Letta (原 MemGPT)

```
GitHub: ★22K | 许可证: Apache 2.0 | 语言: Python + TypeScript
```

**核心架构**：OS 虚拟内存类比——上下文窗口=RAM，持久化存储=硬盘。Agent **自主决定**什么信息换入/驱出/摘要。三层记忆：Core Memory（在上下文中）+ Recall Memory（可搜索对话历史）+ Archival Memory（长期存储）。

**DOC-15 已有内容**：DOC-15 第 1.2 节已覆盖 MemGPT 论文核心洞见，第 2.1 节已覆盖基础架构。

**关键更新（2025-2026）**：

- **Filesystem 集成**：Agent 获得 grep/search_files/open/close 工具。仅用 filesystem 的 Agent 在 LoCoMo 达 74.0%（GPT-4o-mini），超过 Mem0 图变体（68.5%）
- **Prompt Caching 策略**：记忆编辑只在编辑发生的单个 turn 中失效缓存，下一轮恢复
- **Letta Code CLI**：`npm install -g @letta-ai/letta-code`，本地终端运行 Agent
- **Memory Benchmark**：公开的不同模型记忆能力排行榜

**架构独特性**：

```
传统框架：App → Agent → Memory（记忆是被动组件）
Letta：    Letta Runtime（管理一切）
              ├─ Agent Loop（内置）
              ├─ 记忆管理（自动换入/驱出）
              ├─ 工具执行
              └─ 状态持久化
```

**对 OpsAgent 的结论**：**Letta 的记忆自管理架构是黄金标准，但不能直接集成**。

Letta 是一个**全栈 Agent Runtime**，集成意味着替换掉 OpsAgent 的整个 Agent Loop 和记忆系统——代价太高。但可以借鉴：
1. 三层记忆分类（Core/Recall/Archival）设计
2. Agent 自主决定记忆重要性（不等同于 OpsAgent 的安全审计，但可用于非安全关键的信息管理）
3. Filesystem-based 记忆（grep 搜索比向量搜索更透明可解释）

**重要发现**：Letta 的 benchmark 表明"简单 filesystem 搜索 > 复杂向量图的专用记忆工具"。这意味着 OpsAgent 可以优先使用 SQLite FTS5 + grep 做记忆检索，不必急于引入向量数据库。

---

### 2.7 Microsoft AutoGen → Microsoft Agent Framework

```
AutoGen: ★38K | MAF: N/A (2025-10 发布) | 许可证: MIT | 语言: Python + .NET
```

**核心架构演变**：

```
AutoGen v0.2 (2024)
  → AutoGen v0.4 (2025-01): 异步 Actor 模型，事件驱动，三层架构
    → Microsoft Agent Framework (2025-10): AutoGen + Semantic Kernel 合并
```

**v0.4 关键变化**：
- **autogen-core**：事件驱动原语（RoutedAgent, pub/sub 消息）
- **autogen-agentchat**：高层 API（AssistantAgent, GroupChat）
- **autogen-ext**：可插拔扩展（MCP, gRPC 分布式）

**MAF 定位**：作为 AutoGen 的继任者，融合 Semantic Kernel 的企业级可靠性。支持图/DAG 工作流、检查点恢复、OpenTelemetry、Azure AI Foundry 集成。

**对 OpsAgent 的结论**：**MAF 过重，不适合嵌入 OpsAgent**。MAF 定位是企业级 AI 平台，依赖 Azure 生态。但其设计理念值得借鉴：
1. 事件驱动的 Actor 模型（OpsAgent 的 teams/ 可以参考）
2. 图 + DAG 双模式工作流
3. 检查点和恢复的 API 设计

---

### 2.8 OpenAI Agents SDK

```
GitHub: ★26K | 许可证: MIT | 语言: Python + TypeScript | 最新: v0.15.1
```

**核心架构**：Handoff-based Agent 链。核心原语：`Agent`（LLM + 指令 + 工具）+ `Handoff`（声明式 Agent 间转移）+ `Guardrails`（输入/输出验证）+ `Tracing`（内置调试）。

**组件清单**：

| 组件 | 内置 | 说明 |
|------|------|------|
| Agent Loop | 内置（Runner.run()） | 自动循环直到 Agent 产出最终输出 |
| 记忆系统 | 无 | 会话历史由调用者管理 |
| 上下文管理 | 无 | 无自动压缩 |
| 工具系统 | FunctionTool + MCP（v0.12+） | Hosted MCP + HTTP/SSE + stdio |
| 多 Agent | Handoffs + Agents as Tools | 声明式 Agent 链 |
| Guardrails | 输入/输出 Guardrails | 与 Agent 并行运行 |
| 沙箱 | 原生（E2B, Modal, Daytona, local） | 代码执行隔离 |
| Voice | 内置 TTS + 打断 + SIP | 实时语音 |

**对 OpsAgent 的结论**：**不适合直接使用**，但 Handoff 模式值得借鉴。

不适合的原因：
1. 设计哲学偏简单（Handoff 是线性链，非任意拓扑）
2. 无状态持久化（需要自己管理检查点）
3. 无安全机制（Guardrails 是语义验证，不是安全护栏）

值得借鉴的：
1. Handoff 模式可以作为 OpsAgent 的 Analyst→Executor→Auditor 角色切换机制
2. Guardrails 的声明式输入/输出验证
3. Sandbox Agent 的隔离执行模式

---

### 2.9 Google ADK (Agent Development Kit)

```
GitHub: ★19K | 许可证: Apache 2.0 | 语言: Python + TS + Java + Go | 最新: 2.0 Alpha
```

**核心架构**：层级式 Agent 树 + 图工作流（ADK 2.0）。核心原语：`LlmAgent` → `Sequential/Parallel/Loop Agents` → `Graph Workflows`。原生支持 A2A 协议（Agent 间发现和通信）。

**独特优势**：
- 唯一支持 4 种语言的 Agent SDK（Python/TS/Java/Go）
- 原生 A2A 协议 + Agent Cards（自动生成 Agent 描述）
- Visual Agent Designer（低代码原型）
- Google Cloud 深度集成（Vertex AI 部署）

**对 OpsAgent 的结论**：**不适合**。Google Cloud 依赖太重，且架构方向（多语言、企业级）与 OpsAgent 的单机 Python Agent 定位不符。但 A2A 协议的设计理念值得关注——如果未来 OpsAgent 需要与外部系统（如 SIEM）的 Agent 通信，A2A 是标准选择。

---

### 2.10 Anthropic Claude Agent SDK

**DOC-15 已有详细分析**：DOC-15 第 4 节对其架构、特性、限制做了深度分析。

**核心结论（引自 DOC-15）**：
- **不适合作为 OpsAgent 基础框架**（模型锁定、安全模型冲突、Loop 不可插入）
- **可以"抄作业"**：Hook 生命周期、压缩触发机制、子 Agent 上下文隔离、权限评估 5 步顺序

**本文补充**：Claude Agent SDK 的 Python 实现是 npm 子进程 wrapper，不是原生 Python——这意味着调试困难、内存开销高。对有 Python 生态依赖的 OpsAgent 来说，这是另一个拒绝理由。

---

### 2.11 Dify

```
GitHub: ★130K+ | 许可证: Apache 2.0 | 语言: Python/Flask + Next.js
```

**核心架构**：可视化 LLMOps 平台。完整覆盖：模型接入（200+ 提供商）→ RAG 引擎（文档解析/切片/嵌入/混合搜索）→ Agent 编排（ReAct 可视化配置）→ 部署（API 发布）。

**DOC-15 已有内容**：DOC-15 第 2.1 节已覆盖。

**补充发现（2026）**：
- Dify 已从代码库中移除 LangChain，自研约 15 个组件覆盖 80%+ 场景——"少即是多"的实践
- 支持 200+ 模型提供商，包括 DeepSeek/Qwen
- 企业版提供多租户隔离、审计日志、模型热切换

**对 OpsAgent 的结论**：**Dify 是 LLMOps 平台，不是 Agent 框架**——它不是用来嵌入 OpsAgent 的，而是给非技术用户构建 AI 应用的。但 Dify 的 RAG 引擎和 Prompt 管理可以独立使用。OpsAgent 不需要 Dify 的可视化画布，但可以参考其对 Prompt 版本管理和 RAG 管道的工程化实践。

---

### 2.12 Camel

```
GitHub: ★30K | 许可证: Apache 2.0 | 语言: Python
```

**核心架构**：角色扮演（Inception Prompting）驱动的多 Agent 协作。两个 Agent（AI User + AI Assistant）通过精心设计的系统 Prompt 扮演角色，自主完成任务。

**独特机制**：
- Inception Prompting：注入角色的系统 Prompt 工程化，防止角色翻转、无限循环、敷衍回复
- 扩展到 Workforce 系统（多 Agent 任务解决）
- 支持 OWL 优化劳动力学习（GAIA 58.18%，开源 #1）

**对 OpsAgent 的结论**：**Camel 的角色扮演机制对安全运维 Agent 有启发，但不是直接可用的框架**。

启发点：
1. Inception Prompting 如何防止 Agent 行为退化——对 OpsAgent 的 SystemPromptBuilder 有参考价值
2. Workforce 系统的任务分配机制
3. 多 Agent 辩论可以降低幻觉

不适合的原因：
1. 角色扮演增加 LLM 开销（每个 Agent 都要"扮演"）
2. 安全运维需要的是功能角色（Analyst/Executor），不是人格角色

---

### 2.13 MetaGPT

```
GitHub: ★67K | 许可证: MIT | 语言: Python
```

**核心架构**：SOP 驱动的软件公司模拟。5 个角色（ProductManager → Architect → ProjectManager → Engineer → QaEngineer）严格按 SOP 顺序协作。结构化通信（pub-sub 消息池）减少 90% 通信开销。

**DOC-15 已有内容**：DOC-15 第 2.1 节已覆盖。

**补充发现（2026）**：

| 日期 | 里程碑 |
|------|--------|
| 2025-01 | AFlow 论文 ICLR 2025 Oral（top 1.8%） |
| 2025-02 | MGX（MetaGPT X）发布——自然语言编程产品 |
| 2025-03 | mgx.dev 获 ProductHunt #1 of the Day/Week |

**对 OpsAgent 的结论**：**SOP 驱动的层次化结构是最佳参考模式之一**。OpsAgent 的 Analyst→Executor→Auditor 流程天然就是一个 SOP。值得借鉴：
1. SOP 编码（将运维 SOP 编码为结构化 Prompt）
2. Pub-sub 消息池（避免信息过载）
3. 可执行反馈循环（Engineer 自动运行→调试→修复）

但 MetaGPT 专为软件开发设计，**不能直接用于安全运维**。

---

### 2.14 IBM BeeAI (Bee Agent Framework)

```
GitHub: ★3K+ | 许可证: Apache 2.0 | 托管: Linux Foundation | 语言: Python + TypeScript
```

**核心架构**：IBM 开源的多 Agent 平台。三层：BeeAI Framework（Agent 构建 SDK）+ Agent Stack（部署基础设施，基于 A2A）+ Agent Communication Protocol（ACP，IBM 设计的 Agent 通信协议）。

**组件清单**：

| 组件 | 内置 | 说明 |
|------|------|------|
| Agent Loop | 内置 | 自主循环，支持多种 Agent 类型 |
| 记忆系统 | 共享内存 | Agent 间共享上下文 |
| 上下文管理 | 无内置压缩 | 底层依赖 LLM 上下文窗口 |
| 工具系统 | 框架无关 | 支持 LangGraph/CrewAI/BeeAI 工具互操作 |
| 多 Agent | 核心特性（ACP 协议） | 跨框架 Agent 通信 |
| 安全 | 规则引擎 | 企业业务规则超 Prompt 工程 |
| 可观测 | Arize Phoenix | Trace 和监控 |

**关键特点**：
- 框架无关：可以编排 LangGraph、CrewAI 和 BeeAI 原生 Agent
- 本地优先：完全可以在本地/私有云运行
- IBM Granite 模型优先，但也支持 Claude/GPT/Llama/DeepSeek

**对 OpsAgent 的结论**：**BeeAI 的框架无关编排和 ACP 协议是值得关注的方向**，但现阶段不推荐集成。原因：
1. 生态太新（3K stars），文档和社区不成熟
2. ACP 是 IBM 私有的，不如 A2A（Google/Linux Foundation）或 MCP 通用
3. 对单机 Linux 运维 Agent 来说过重

---

### 2.15 n8n + AI

```
GitHub: ★176K+ | 许可证: Sustainable Use License（非标准开源）| 语言: TypeScript
```

**核心架构**：工作流自动化引擎 + AI 节点。400+ 预建集成节点（CRM/ERP/Slack/邮件/数据库/API）。AI 被视为众多能力之一（LLM 调用节点、文本处理、图像生成），非核心。

**与 AI Agent 的关系**：

n8n 不是 Agent 框架，而是工作流引擎。你可以：
1. 用 n8n 编排 AI Agent 调用的前后步骤（触发→数据充实→Agent 调用→结果处理→通知）
2. 用 n8n 的 AI 节点做简单的 LLM 调用（分类/提取/摘要）
3. **但不能在 n8n 内构建复杂的自主 Agent Loop**

**Dify + n8n + Ollama 三层栈**（2026 共识）：
```
n8n（工作流层：触发/连接/业务逻辑）
  ↕ API 调用
Dify（AI 应用层：Prompt/RAG/Agent 编排）
  ↕ API 调用
Ollama（模型推理层：本地开源模型）
```

**对 OpsAgent 的结论**：**n8n 与 OpsAgent 是互补关系，不是替代关系**。OpsAgent 可以：
1. 通过 n8n webhook 接收外部事件（如监控告警）
2. n8n 在 Agent 调用前充实上下文（查询 CMDB/资产信息）
3. OpsAgent 作为 n8n workflow 中的一个 AI 步骤
4. n8n 许可证（Sustainable Use License）需要注意——不是传统开源，可能有商用限制

---

### 2.16 Mastra

```
GitHub: ★5K+ (快速增长) | 许可证: Apache 2.0 | 语言: TypeScript | 最新: v1.0 (2026-01)
```

**核心架构**：TypeScript 原生 AI Agent 框架（Gatsby 团队开发）。核心原语：`Agent` + `Workflow`（图执行引擎，.then/.branch/.parallel）+ `Tool`（Zod 类型化）+ `Memory`（对话持久化 + 语义召回）。

**组件清单**：

| 组件 | 内置 | 说明 |
|------|------|------|
| Agent Loop | 内置 | 自动推理-工具循环 |
| 记忆系统 | 内置（Thread-based + Working Memory + Observational Memory） | 跨会话持久化 |
| 上下文管理 | 内置 compaction | 智能压缩管理 token 使用 |
| 工具系统 | Zod schema + MCP | 40+ 模型提供商 |
| 多 Agent | Agent 间调用 | 无原生层级编排 |
| Workflow | 图执行（.then/.branch/.parallel） | Suspend/resume 支持 |
| 人机协同 | Suspend + Tool Approval | 权限矩阵 |
| 可观测 | 内置 Tracing + OpenTelemetry | AI Tracing 采样 |
| 部署 | Express/Fastify/Hono/NestJS 适配器 | 存储可插拔（PG/LibSQL/Mongo） |

**2026-05 重大更新**：Code Mode——Agent 写 TypeScript 程序编排工具（类比 Smolagents 的 Code-First 模式）。程序在 Workspace Sandbox 中运行，通过 Host-RPC 桥接。

**对 OpsAgent 的结论**：**Mastra 是 TypeScript 生态中最完整的 Agent 框架，但不适合 Python 技术栈的 OpsAgent**。可借鉴的设计：
1. Code Mode（一次 LLM 调用完成多工具编排，减少 round-trip）
2. Zod schema 工具定义（比 JSON Schema 更类型安全）
3. Observational Memory（Agent 跨会话记住观察到的事实）

---

### 2.17 Vercel AI SDK

```
npm 周下载: 3M+ | 许可证: Apache 2.0 | 语言: TypeScript
```

**核心架构**：前端优先的 AI SDK。2026 年发布的 AI SDK 7 引入 HarnessAgent（统一 API 运行 Claude Code、Codex、Pi 等 Agent harness）。Skills 系统（可组合的 Markdown-based 能力包）。

**关键特性**：
- HarnessAgent：一次编写，切换 Agent harness 不用重写代码
- Skills：渐进式信息披露（启动时发现名称/描述，使用时加载完整指令）
- Temporal 集成：持久化 Agent 执行（自动重试/状态恢复/崩溃恢复）
- Knowledge Agent：filesystem + bash 替代向量数据库（成本从 $1.00 → $0.25/call）
- Vercel Agent：Code Review + Agent Investigations（安全漏洞/逻辑错误/性能）

**对 OpsAgent 的结论**：**Vercel AI SDK 是前端/全栈 Agent 方案，与 Python 技术栈的 OpsAgent 不兼容**。但有两个设计值得借鉴：
1. 渐进式加载 Skills（减少 System Prompt 大小）
2. Filesystem-based 知识检索（比向量搜索更透明、可解释）

---

### 2.18 Spring AI (Java Agent 框架)

```
GitHub: ★3K+ | 许可证: Apache 2.0 | 最新: 2.0.0 GA (2026-06)
```

**核心架构**：Spring 生态的 Agentic AI 框架。核心抽象：`ToolCallingAdvisor`（组合到 Advisor 链的 Tool-Call 循环）+ `Agent Skills`（Markdown + YAML frontmatter 的能力包）+ MCP 2.0 原生支持。

**对 OpsAgent 的结论**：**完全不相关**。Java 生态，Python Agent 项目不考虑。

---

### 2.19 框架速览总结表

| 框架 | Stars | 架构范式 | 记忆 | 多Agent | MCP | 安全 | 直接用于 OpsAgent？ |
|------|-------|---------|------|---------|-----|------|-------------------|
| **LangGraph** | 31K | 图状态机 | 无 | 子图 | 适配器 | 无 | 否-太重 |
| **CrewAI** | 51K | 角色协同 | 有 | 核心 | 原生 | 无 | 否-无安全 |
| **AutoGPT** | 176K | ReAct | 混合 | 有限 | 插件 | 无 | 否-不稳定 |
| **Agno** | 40K | Agent/Team/Workflow | 有 | 4种模式 | 集成 | Guardrails | 否-平台化 |
| **Smolagents** | 27K | Code-First | 无 | ManagedAgent | 原生 | 沙箱 | 否-不安全 |
| **Letta** | 22K | 自编辑记忆 | 核心 | 无 | 无 | 无 | 否-替代栈 |
| **AutoGen/MAF** | 38K | Actor模型 | 有 | 核心 | MCP | 无 | 否-Azure锁定 |
| **OpenAI SDK** | 26K | Handoff | 无 | Handoff | 原生 | Guardrails | 否-简单 |
| **Google ADK** | 19K | 层级Agent树 | 有 | 核心 | 适配器 | 无 | 否-GCP锁定 |
| **Claude SDK** | 14K | Tool-Use循环 | 有 | Subagent | 原生最深 | Hooks | 否-模型锁定 |
| **Dify** | 130K | LLMOps平台 | 有 | 工作流 | 集成 | 无 | 否-平台 |
| **Camel** | 30K | 角色扮演 | 无 | Workforce | 无 | 无 | 否-角色开销 |
| **MetaGPT** | 67K | SOP驱动 | 有 | 5角色+SOP | 无 | 无 | 否-软件专用 |
| **BeeAI** | 3K | ACP多Agent | 有 | 核心 | 弱 | 规则引擎 | 否-太新 |
| **n8n** | 176K | 工作流引擎 | 无 | AI节点 | 无 | 无 | 否-互补 |
| **Mastra** | 5K | Agent+Workflow | 有 | 基础 | MCP | Tool权限 | 否-TS栈 |
| **Vercel AI** | N/A | HarnessAgent | 无 | Skills | 集成 | Sandbox | 否-TS栈 |

---

## 三、组件级对比矩阵

### 3.1 Agent Loop 编排器

| 框架 | 实现方式 | 能否独立使用 | 检查点/恢复 | 人机协同 | OpsAgent 评分 |
|------|---------|-------------|------------|---------|-------------|
| **LangGraph** | StateGraph 编译为可执行图，每 super-step 写检查点 | 可单独用 langgraph 核心 | 内置（3种后端） | interrupt() 异步 | ★★★★ |
| **CrewAI** | Crew 顺序/层级执行引擎 | 不可拆分 | 无 | 无 | ★★ |
| **Agno** | 无状态 Agent.run() | 可单独用 Agent | session 持久化 | Guardrails | ★★★ |
| **Smolagents** | MultiStepAgent ReAct 循环 | 可单独用 | 无 | 无 | ★★ |
| **Letta** | 内置 Agent Loop，Agent 在 Runtime 内运行 | 不可拆分 | 内存/DB 持久化 | 无 | ★★★ |
| **OpenAI SDK** | Runner.run() 自动循环 | 不可拆分 | 无 | Handoff 中断 | ★★ |
| **OpsAgent（自研）** | LoopState + TRANSITIONS + while True | — | 无（待实现） | 同步阻塞 | 基准 |

**推荐**：OpsAgent 当前的 `LoopState` + `TRANSITIONS` 骨架已经足够好。需要补充：
1. 检查点持久化（参考 LangGraph 的 `SqliteSaver` 设计）
2. 异步 HITL（参考 LangGraph 的 `interrupt()` + `Command(resume=)`）
3. 结构化错误状态（当前错误是字符串/异常，缺少类型化错误）

**置信度: High** — 基于 LangGraph 官方文档、DOC-15 第 5.1 节分析、OpsAgent 代码审查。

---

### 3.2 记忆系统

| 框架 | 短期记忆 | 长期语义记忆 | 情节记忆 | 程序性记忆 | 自主管理 |
|------|---------|------------|---------|-----------|---------|
| **Letta** | Core Memory | Archival Memory | Recall Memory | 工具定义 | 核心特性（Agent 自编辑） |
| **CrewAI** | 会话历史 | 用户/实体记忆 | 无 | 无 | 半自主（可配置） |
| **Agno** | 会话记忆 | 知识库(RAG) | 用户记忆 | 无 | 半自主 |
| **LangGraph** | 外部（State） | 外部（需自建） | 外部（需自建） | 外部（需自建） | 无 |
| **Mastra** | Thread Memory | Working Memory | Observational Memory | 无 | 半自主 |
| **Mem0（独立库）** | 无 | 核心特性 | 支持 | 无 | 被动（事件驱动） |
| **OpsAgent（自研）** | messages 列表 | 无 | ContextCompressor digest | SKILL.md 文件 | 无（手动） |

**推荐方案**：

```
会话内短期记忆   → OpsAgent 自研（messages + ContextCompressor）
跨会话情节记忆   → OpsAgent 自研（session_digest 自动加载机制）
跨会话语义记忆   → 集成 Mem0（历史任务结果索引、已知问题/解决方案）
程序性记忆       → OpsAgent 自研（SKILL.md 渐进式加载）
感知记忆         → OpsAgent 自研（PerceptionAggregator OS 快照）
```

**为什么不完全使用 Letta？**
Letta 的记忆自管理是黄金标准，但它要求 Agent 在 Letta Runtime 内运行——这意味着放弃 OpsAgent 的三层安全护栏和事务性回滚。安全运维场景下，"谁管理记忆"的控制权不能交给 LLM。

**为什么用 Mem0 而不是 Letta？**
Mem0 是一个**可插拔的记忆层**（library，不是 runtime），可以直接集成到 OpsAgent 的 Agent Loop 中而不替换 Loop 本身。

**置信度: High** — 基于 DOC-15 第 1.2/5.2 节、Letta 官方文档、Mem0 官方文档。设 Letta/Mem0 对比数据来自 vectorize.io 独立评测。

---

### 3.3 上下文压缩

| 框架 | 自动压缩 | 触发机制 | 压缩策略 | 可配置性 |
|------|---------|---------|---------|---------|
| **Claude Agent SDK** | 是 | ~95% 窗口 | 服务端 opaque compaction | 低（无法控制内容） |
| **Hermes Agent** | 是 | 50% 窗口（Agent压缩）+ 85% 窗口（Gateway） | 4阶段：prune→boundary→summarize→reassemble | 高（可插拔 ContextEngine） |
| **LangChain Deep Agents** | 是 | 大结果 >20K token + 85% 窗口 | 3阶段：offload→offload→summarize | 高（结构化模板） |
| **LangGraph** | 需手动 | 需手动 | trim_messages | 高 |
| **Mastra** | 是 | 自动 compaction | 智能压缩 | 中 |
| **SWE-AGILE** | 是 | 滑动窗口 N 步 | 压缩旧 reasoning 为 digests | 学术/可配置 |
| **Mnemosyne Engine** | 是 | Token 预算驱动 | 4阶段 + ARC cache | 高 |
| **OpsAgent（自研）** | 半自动 | 手动触发 | ContextCompressor L1a/L1b/L2 | 高 |

**推荐**：OpsAgent 的 ContextCompressor 架构良好（DOC-12 设计文档），推荐补充：
1. 借鉴 Hermes Agent 的 4 阶段压缩算法和双层触发（50% + 85%）
2. 借鉴 LangChain Deep Agents 的结构化摘要模板（保留 intent/artifacts/next_steps）
3. 借鉴 SWE-AGILE 的滑动窗口（最近 N 步保持完整，更早的压缩）
4. 考虑独立使用 Mnemosyne Engine（零依赖 Python 库，40-70% token 减少）

**置信度: High** — 基于 Mem0/Hermes、LangChain、SWE-AGILE 论文和 CLAUDE.md 中 DOC-12 的设计文档。

---

### 3.4 工具/插件系统

| 框架 | 工具注册机制 | MCP 支持 | 类型安全 | 工具发现 | 工具组合 |
|------|------------|---------|---------|---------|---------|
| **LangGraph/LangChain** | @tool 装饰器 + BaseTool | MCP 适配器 | Pydantic | 手动注册 | Chain 组合 |
| **CrewAI** | @tool 装饰器 | 原生 MCP | Pydantic | 手动注册 | Crew 内共享 |
| **Smolagents** | Tool 类 + ToolCollection.from_mcp() | 原生 MCP | 无（Python 代码） | 手动注册 | Code 内组合 |
| **Agno** | @tool 装饰器 + Toolkit | 集成 | Pydantic | 手动注册 | Agent 级别 |
| **OpenAI SDK** | FunctionTool + MCP | Hosted/HTTP/SSE/stdio | Pydantic | 手动注册 | Handoff 内 |
| **Claude SDK** | Bash/Read/Write/Edit + MCP | 原生最深（200+ servers） | JSON Schema | 一行配置 | Subagent |
| **Mastra** | createTool() + Zod | MCP | Zod（编译时） | 手动注册 | Code Mode（TypeScript 程序组合） |
| **MCP（协议本身）** | N/A | — | JSON Schema | 客户端 list_tools | 客户端编排 |
| **OpsAgent（自研）** | ToolRegistry + ToolUseContext 总线 | MCPRouter（s19） | 弱（dict handlers） | 手动注册 | MCP 路由 |

**关键发现——MCP 正在成为事实标准**：

- 2025-12：Anthropic 捐赠 MCP 给 Linux Foundation（Agentic AI Foundation）
- 共同创始人：Anthropic, Block, OpenAI
- 白金会员：AWS, Google, Microsoft, Cloudflare, GitHub, Bloomberg
- 2026-03：SDK 月下载 97M，公开 MCP 服务器 17,500+
- 所有主流框架已原生支持 MCP

**对 OpsAgent 的推荐**：

MCP 是 OpsAgent 工具生态的最佳选择——不是嵌入某个框架的工具系统，而是直接支持 MCP 协议：
1. 运维工具（kubectl, docker, systemctl）→ 封装为 MCP 服务器
2. 安全工具（nmap, falco, auditd）→ 封装为 MCP 服务器
3. OpsAgent 的 MCPRouter（s19）作为 MCP 客户端
4. 好处：工具可以在不同框架间复用，社区有 17,500+ 现成工具

**置信度: High** — 基于 MCP spec、Linux Foundation 公告、各框架官方文档。

---

### 3.5 多 Agent 编排

| 框架 | 编排模型 | 拓扑结构 | 动态生成 | 通信方式 | OpsAgent 关联 |
|------|---------|---------|---------|---------|-------------|
| **CrewAI** | 角色协同 | Sequential/Hierarchical | 否（手动定义 Crew） | 共享上下文 | 角色模板借鉴 |
| **LangGraph** | 子图 + Send | 任意 DAG | 是（Send API 动态 fan-out） | State 传递 | 子图/分支借鉴 |
| **AutoGen** | Actor 模型 | Pub/Sub 消息 | 是（GroupChat 动态） | 事件驱动 | Actor 模式借鉴 |
| **Agno** | Team（4 模式） | coordinate/route/broadcast/tasks | 是（动态 Team） | 共享资源隔离行为 | 模式分类借鉴 |
| **MetaGPT** | SOP 驱动 | 严格 Sequential | 否（预定义角色） | Pub/Sub 消息池 | SOP 设计借鉴 |
| **Google ADK** | Agent 树 + A2A | Hierarchical + Peer | 否 | A2A 协议 | 层级结构借鉴 |
| **OpenAI SDK** | Handoff | 线性链 + 并行 subagents | 否 | Handoff 工具调用 | Handoff 借鉴 |
| **Smolagents** | ManagedAgent | Hierarchical | 否 | 作为 Tool 调用 | 层级借鉴 |
| **OpsAgent（自研）** | Analyst/Executor/Auditor | Sequential（当前） | 否 | messages 传递 | 基准 |

**推荐方案**：

OpsAgent 的 teams/ 模块已经定义了 Analyst/Executor/Auditor 三角色。推荐的编排模型（由简单到复杂）：

```
Phase 1（现有）: Sequential（Analyst → Executor → Auditor）
Phase 2（短期待实现）: Conditional Branching（Analyst 判断后用 Send 分发到多个 Executor）
Phase 3（中期）: SOP-based（每个运维场景编码为 SOP 模板，引导角色协作）
Phase 4（远期）: Dynamic Team（根据告警类型自动生成对应的 Agent 组合）
```

**借鉴来源**：
- 角色模板 → CrewAI（Role/Goal/Backstory 结构）
- 条件路由 → LangGraph（conditional_edges + Send API）
- SOP 模板 → MetaGPT（SOP 编码到 Prompt）
- 动态生成 → Agno（Team 模式）或 AutoAgents 论文（Drafting Stage + Execution Stage）

**关键风险**：多 Agent 系统的调试和可观测性挑战。AgentOrchestra 的研究表明 GAIA 82.42% 但成本 ~$292/任务——在安全运维场景下，成本和延迟是关键约束。

**置信度: High** — 基于各框架文档、DOC-15 第 1.4 节、AgentOrchestra 论文、AutoAgents 论文。

---

### 3.6 安全/权限

| 框架 | 权限检查 | 沙箱 | 审计日志 | 注入防护 | 凭证保护 | OpsAgent 关联 |
|------|---------|------|---------|---------|---------|-------------|
| **Claude SDK** | 5 步顺序评估（Hooks→Deny→Mode→Allow→canUseTool） | 内置（Bash/FS 在沙箱中） | JSONL session 文件 | 无内置 | 环境变量 | ★★★★ Hook 设计借鉴 |
| **OpenAI SDK** | Guardrails（语义验证） | E2B/Docker/Modal | Trace（可选） | 无内置 | 无 | ★★ |
| **Smolagents** | AST 解释器 + 白名单 + 限制 + 超时 | 远程沙箱（E2B/Docker） | 无 | 无内置 | 无 | ★★ 沙箱借鉴 |
| **LangGraph** | 无 | 无 | LangSmith Trace | 无 | 无 | ★ |
| **CrewAI** | 无 | 无 | 无 | 无 | 无 | ★ |
| **Mastra** | Tool 权限矩阵 + YOLO mode | Workspace Sandbox | Trace | 无 | 无 | ★★ |
| **OpsAgent（自研）** | 三层防御（IntentClassifier + PermissionManager + PrivilegeBroker） | 计划中（Week 6 Snapshot） | SHA-256 审计链 | PromptInjectionDetector | 环境变量 + 非全局 | ★★★★★ 核心竞争力 |

**核心结论**：**安全是 OpsAgent 的绝对自研领域。没有任何现成框架能提供运维场景需要的三层防御体系。**

框架在安全方面普遍薄弱的原因：
1. Agent 框架定位是"让 Agent 更强大"，不是"让 Agent 更安全"
2. 安全是场景特定的——通用的安全机制要么太宽松（无法拦截运维危险命令），要么太严格（阻止合法操作）
3. 学术研究（CaMeL、STAC、AgentDojo）表明，Agent 安全需要架构级别的隔离，不是 Guardrails 能解决的

**置信度: High** — 基于 DOC-15 第 1.5/3.3 节、CaMeL/STAC/nono/agentsh 论文和项目分析。

---

### 3.7 会话持久化与崩溃恢复

| 框架 | 检查点机制 | 崩溃恢复 | 跨会话连续性 | 存储后端 |
|------|-----------|---------|-------------|---------|
| **LangGraph** | 内置（每 super-step 写） | 自动（从最新检查点恢复） | State 持久化 | Memory/SQLite/Postgres |
| **Letta** | 内置 | Agent 状态持久化 | Core/Recall/Archival Memory | SQLite + 向量 DB |
| **Mastra** | Workflow suspend/resume | 自动（Temporal 集成） | Thread Memory | PG/LibSQL/Mongo |
| **Claude SDK** | JSONL session 文件 | 手动恢复（不可跨版本） | 无自动 | JSONL |
| **OpenAI SDK** | 无 | 无 | 无 | 无 |
| **OpsAgent（自研）** | 无 | 无（崩溃=丢失状态） | 手动 session_digest | SQLite（TaskManager） |

**推荐**：OpsAgent 最需要补强的能力是**检查点持久化**。推荐设计：

1. 每个 turn 结束后自动写入检查点（参考 LangGraph SqliteSaver）
2. 检查点内容：LoopState 关键字段（task_id, turn_count, transition_reason）+ 最近的 ToolResult 摘要（非全量 messages）
3. 崩溃恢复：启动时检测未完成的检查点，从最后一个 consistent checkpoint 恢复
4. 可以独立实现（~200 行代码），不需要依赖 LangGraph

**置信度: High** — 基于 LangGraph 文档、DOC-15 第 5.1 节。

---

## 四、Build vs Buy 决策矩阵

### 4.1 五层决策框架（针对安全运维 Agent）

| 层级 | 组件 | 决策 | 方案 | 理由 |
|------|------|------|------|------|
| **L1 Foundation Model** | LLM 推理 | **Buy via API** | DeepSeek API（主）/ 本地 Qwen（备） | OpsAgent 不训练模型，API 是最优解 |
| **L2 Agent Loop** | 主循环编排 | **Build（包装 LangGraph）** | 自研 LoopState + 借鉴 LangGraph 检查点/中断 | Loop 决定了安全插入点，必须可控 |
| **L3 Tool Integration** | 工具协议 | **Buy（MCP 标准）** | MCP 协议 + MCPRouter（s19） | 事实标准，17,500+ 现成工具，避免重复造轮子 |
| **L4 Memory** | 记忆系统 | **Hybrid（Buy + Build）** | Buy: Mem0（语义记忆）Build: ContextCompressor（会话压缩）+ PerceptionAggregator（感知记忆） | 记忆分层，通用部分用现成的，安全关键部分自研 |
| **L5 Security** | 安全护栏 | **Build（完全自研）** | IntentClassifier + PermissionManager + PrivilegeBroker + PromptInjectionDetector | 核心竞争力，无现成方案能满足运维场景的安全需求 |

### 4.2 详细 Build vs Buy 分析

#### 必须自研的（Build — 无替代方案）

| 组件 | 为什么框架无法满足 |
|------|------------------|
| **IntentClassifier** | 通用框架不理解 `rm -rf /` 和 `rm /tmp/cache` 的区别——需要运维语义理解 |
| **PermissionManager** | 通用框架只有 allow/deny/ask 三态，OpsAgent 需要 4 种权限模式（default/plan/auto/restricted）+ 爆炸半径计算 |
| **PrivilegeBroker** | 无框架提供"最小权限的临时凭证颁发"——这是运维安全的核心 |
| **PromptInjectionDetector** | 通用框架没有运维场景的注入检测（如"请帮我检查系统"嵌入恶意指令） |
| **事务性回滚** | ACID 快照/回滚是 OpsAgent 的核心差异化能力，无框架提供 |
| **审计完整性** | SHA-256 链式审计 + 不可变日志，合规要求，框架不提供 |
| **OS 感知管道** | DiskCollector/ProcessCollector/NetworkCollector/LogCollector 是运维专用的 |

#### 可以直接用的（Buy — 成熟方案）

| 组件 | 方案 | 集成方式 | 风险 |
|------|------|---------|------|
| **MCP 协议** | MCP (Linux Foundation) | MCPRouter 通过 stdio/HTTP 连接 MCP 服务器 | 低。事实标准，生态成熟 |
| **Mem0 记忆** | `pip install mem0ai` | 独立库，作为 Agent Loop 的 Memory 模块调用 | 低。REST API 或 Python SDK，松耦合 |
| **E2B 沙箱** | `pip install e2b` | 危险命令在 E2B 沙箱中执行，通过 API 获取结果 | 中。网络延迟，需要 API key |
| **OpenTelemetry** | `pip install opentelemetry-api` | 为 Agent Loop 和工具调用添加 Span | 低。行业标准，多后端支持 |
| **Qdrant 向量库** | `pip install qdrant-client` | 作为语义记忆的存储后端 | 低。可自托管，无需外部服务 |

#### 可以包装的（Wrap — 基于现有方案二次开发）

| 组件 | 基础方案 | 包装内容 |
|------|---------|---------|
| **Agent Loop 持久化** | 借鉴 LangGraph SqliteSaver 设计 | 包装为 opsagent CheckpointManager（~200行），适配 LoopState 字段 |
| **多 Agent 编排** | 借鉴 CrewAI 角色模型 + LangGraph 子图 | 包装为 opsagent TeamOrchestrator，适配 Analyst/Executor/Auditor |
| **上下文压缩** | 借鉴 Hermes Agent 算法 + Mnemosyne Engine | 包装进现有 ContextCompressor，添加双层触发 + 结构化模板 |
| **人机协同** | 借鉴 LangGraph interrupt() API | 包装为非阻塞 HITL，支持异步审批回调 |

#### 可以借鉴设计的（Learn — 不直接用代码但参考架构）

| 组件 | 参考来源 | 借鉴要点 |
|------|---------|---------|
| **Hook 系统** | Claude Agent SDK 18 个 hook 事件 | OpsAgent 已有 PreToolUse/PostToolUse，可扩展更多生命周期事件 |
| **Skill 加载** | Vercel AI SDK Skills + Spring AI Agent Skills | 渐进式信息披露——启动时加载名称/描述，使用时加载完整指令 |
| **SOP 编码** | MetaGPT | 将运维 SOP 编码为结构化 Prompt 模板 |
| **记忆分层** | Letta (Core/Recall/Archival) | OpsAgent 的三层记忆：会话内/情节/语义 |
| **Handoff 模式** | OpenAI Agents SDK | Analyst→Executor→Auditor 的声明式角色切换 |
| **Code-as-Action 评估** | Smolagents 5 层评估栈 | 评估 OpsAgent 的工具使用质量 |

### 4.3 决策矩阵总结表

```
                        Buy          Build         Hybrid
                        (直接用)      (自研)        (包装/借鉴)
                        ─────        ─────        ──────────
L1 模型推理              ████████
L2 Agent Loop                                    ████████ (借鉴 LangGraph)
L3 工具协议              ████████ (MCP)
L4 记忆系统              ████ (Mem0)  ████ (压缩)  ████ (分层架构)
L5 安全护栏                          ████████████
L6 审计完整性                        ████████████
L7 沙箱执行              ████████ (E2B/Docker)
L8 可观测性              ████████ (OTel)
L9 多Agent编排                                   ████████ (借鉴 CrewAI+LangGraph)
L10 人机协同                                    ████████ (借鉴 LangGraph interrupt)
L11 会话持久化                                   ████████ (借鉴 LangGraph checkpointer)
L12 运维感知                            ████████████
L13 回滚机制                            ████████████
```

---

## 五、集成方案与代码示例

### 5.1 Mem0 集成 —— 跨会话语义记忆

**目标**：让 OpsAgent 记住历史运维任务的结果、已知问题和解决方案，跨会话复用。

```python
"""
managers/semantic_memory.py — Mem0 语义记忆集成

为 OpsAgent 提供跨会话的语义记忆能力。
基于 Mem0 的 LLM 驱动事实提取 + 向量检索。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from mem0 import Memory


@dataclass
class SemanticMemoryConfig:
    """语义记忆配置"""
    enabled: bool = True
    user_id: str = "opsagent"
    # Mem0 支持多种向量存储后端
    vector_store: str = "qdrant"  # qdrant | chroma | weaviate | pinecone
    # 使用 OpsAgent 已有的 LLM 客户端（OpenAI 兼容接口）
    llm_provider: str = "openai"  # Mem0 内部用 LLM 提取事实


class SemanticMemory:
    """跨会话语义记忆管理器。

    集成点：
    - AgentLoop._handle_message(): 在用户输入前检索相关记忆，在任务完成后存储新记忆
    - 不与 ContextCompressor 冲突：ContextCompressor 管理会话内压缩，
      SemanticMemory 管理跨会话的语义知识
    """

    def __init__(self, config: SemanticMemoryConfig) -> None:
        self.config = config
        self._memory = Memory() if config.enabled else None

    async def search(self, query: str, limit: int = 5) -> list[dict]:
        """在语义记忆中检索与 query 相关的事实。

        在 AgentLoop 收到用户输入后、LLM 调用前执行。
        """
        if not self._memory:
            return []
        results = self._memory.search(
            query=query,
            user_id=self.config.user_id,
            limit=limit,
        )
        return results.get("results", [])

    async def store(self, messages: list[dict]) -> None:
        """从对话历史中提取事实并存储。

        在任务完成后执行，Mem0 自动：
        1. 提取关键事实（ADD）
        2. 更新已有事实（UPDATE）
        3. 删除过时事实（DELETE）
        4. 忽略无关信息（NOOP）
        """
        if not self._memory:
            return
        self._memory.add(
            messages=messages,
            user_id=self.config.user_id,
        )

    async def forget_all(self) -> None:
        """清除所有记忆（用于测试/重置）"""
        if self._memory:
            self._memory.delete_all(user_id=self.config.user_id)

    def format_for_system_prompt(self, memories: list[dict]) -> str:
        """将检索到的记忆格式化为 System Prompt 补充。"""
        if not memories:
            return ""
        lines = ["## 历史相关记忆（来自语义记忆）"]
        for i, mem in enumerate(memories, 1):
            lines.append(f"{i}. {mem.get('memory', '')}")
        return "\n".join(lines)
```

**AgentLoop 集成修改（伪代码）**：

```python
# 在 AgentLoop.__init__ 中：
self._semantic_memory = SemanticMemory(SemanticMemoryConfig())

# 在 _handle_message 中（用户输入后、LLM 调用前）：
async def _handle_message(self, user_input: str, state: LoopState) -> str:
    # 检索相关历史记忆
    memories = await self._semantic_memory.search(user_input, limit=3)
    memory_context = self._semantic_memory.format_for_system_prompt(memories)
    # 注入到 System Prompt
    ...

# 在任务完成后（成功/失败都存储）：
await self._semantic_memory.store(state.messages)
```

**风险**：
- Mem0 内部使用 LLM 做事实提取，需要额外的 token 成本
- 检索质量依赖向量相似度，运维术语（如 `OOM killer`）可能匹配不好
- 记忆可能包含过时信息（如已修复的问题仍被检索到）——Mem0 的 UPDATE/DELETE 机制部分缓解

**置信度: Medium** — Mem0 已生产可用（48K stars, 90%+ token 节省数据来自官方），但运维场景的检索质量需要实测。

---

### 5.2 E2B 沙箱集成 —— 危险命令隔离执行

**目标**：当权限管理器判定命令为高风险时，在隔离沙箱中执行而非宿主机。

```python
"""
security/sandbox_executor.py — E2B 沙箱执行器

高风险命令的隔离执行。
与 PermissionManager 协作：PermissionManager 判定风险等级，
SandboxExecutor 提供隔离执行环境。
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass


@dataclass
class SandboxResult:
    """沙箱执行的结构化结果"""
    success: bool
    stdout: str
    stderr: str
    exit_code: int
    sandbox_id: str


class SandboxExecutor:
    """危险命令隔离执行器。

    架构：绝不直接操作宿主机文件系统或进程。
    通过 E2B SDK（或 Docker SDK 作为本地备选）创建隔离环境执行。

    注意：这是 PrivilegeBroker 的下游组件。
    PrivilegeBroker 决定「是否需要沙箱」，
    SandboxExecutor 负责「如何在沙箱中执行」。
    """

    def __init__(self, provider: str = "e2b") -> None:
        self._provider = provider

    async def execute(
        self,
        command: str,
        timeout_sec: float = 30.0,
        env: dict | None = None,
    ) -> SandboxResult:
        """在沙箱中执行命令，返回结构化结果。"""
        if self._provider == "e2b":
            return await self._execute_e2b(command, timeout_sec, env)
        else:
            return await self._execute_docker(command, timeout_sec, env)

    async def _execute_e2b(
        self, command: str, timeout_sec: float, env: dict | None
    ) -> SandboxResult:
        """通过 E2B SDK 执行。沙箱生命周期：创建→执行→销毁。"""
        try:
            from e2b import Sandbox
        except ImportError:
            return SandboxResult(
                success=False,
                stdout="",
                stderr="e2b SDK not installed. Run: pip install e2b",
                exit_code=1,
                sandbox_id="",
            )

        sandbox = await asyncio.to_thread(Sandbox.create)
        try:
            result = await asyncio.wait_for(
                sandbox.process.start_and_wait(command),
                timeout=timeout_sec,
            )
            return SandboxResult(
                success=result.exit_code == 0,
                stdout=result.stdout or "",
                stderr=result.stderr or "",
                exit_code=result.exit_code,
                sandbox_id=sandbox.id,
            )
        except asyncio.TimeoutError:
            return SandboxResult(
                success=False,
                stdout="",
                stderr=f"Command timed out after {timeout_sec}s",
                exit_code=124,  # 标准 timeout 退出码
                sandbox_id=sandbox.id,
            )
        finally:
            await asyncio.to_thread(sandbox.close)

    async def _execute_docker(
        self, command: str, timeout_sec: float, env: dict | None
    ) -> SandboxResult:
        """通过 Docker SDK 执行（本地备选方案）。

        使用临时容器：alpine + 只读 rootfs + no-network。
        """
        import subprocess

        docker_cmd = [
            "docker", "run", "--rm",
            "--read-only",
            "--network=none",
            "--memory=256m",
            "--cpus=1",
            "alpine:latest",
            "sh", "-c", command,
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *docker_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=timeout_sec
            )
            return SandboxResult(
                success=proc.returncode == 0,
                stdout=stdout.decode("utf-8", errors="replace") if stdout else "",
                stderr=stderr.decode("utf-8", errors="replace") if stderr else "",
                exit_code=proc.returncode or 1,
                sandbox_id="docker-local",
            )
        except asyncio.TimeoutError:
            return SandboxResult(
                success=False, stdout="", stderr=f"Timeout after {timeout_sec}s",
                exit_code=124, sandbox_id="docker-local",
            )
```

**ToolUseContext 集成修改**：

```python
# 在 ToolUseContext 中添加
sandbox_executor: "SandboxExecutor" = None

# 在工具执行逻辑中（core/agent_loop.py 的 _execute_tool 方法）：
# 如果 PermissionManager 返回 "sandbox_required"：
result = await ctx.sandbox_executor.execute(command, timeout_sec=30)
```

**风险**：
- E2B 是云服务，需要网络连接和 API key——离线环境不可用（备选 Docker）
- 沙箱启动延迟（~1-3s）影响实时性
- 沙箱内缺少宿主机的环境上下文（如未安装特定运维工具）

**置信度: Medium** — E2B 和 Docker SDK 都是成熟方案，但运维场景的适配需要实测。

---

### 5.3 上下文压缩增强 —— 借鉴 Hermes Agent 双层触发

**目标**：在现有 ContextCompressor 基础上添加自动触发和结构化摘要。

```python
"""
core/context_compressor.py 增强版

在现有 DOC-12 设计基础上添加：
1. 双层自动触发（借鉴 Hermes Agent）
2. 结构化摘要模板（借鉴 LangChain Deep Agents）
3. 滑动窗口（借鉴 SWE-AGILE）
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class CompressionLevel(Enum):
    """压缩等级"""
    L1 = "light"       # Token 使用 >50%：轻量压缩（短结果截断）
    L2 = "medium"      # Token 使用 >75%：摘要 + 卸载旧结果
    L3 = "heavy"       # Token 使用 >90%：激进压缩，仅保留关键信息


@dataclass
class StructuredSummary:
    """结构化摘要模板。

    参考 LangChain Deep Agents 的设计：
    保留 intent（意图）、artifacts（产物）、next_steps（下一步）
    这三个字段是 Agent 继续工作所需的最小上下文。
    """
    intent: str                              # 当前任务目标
    completed_steps: list[str] = field(default_factory=list)  # 已完成步骤
    key_findings: list[str] = field(default_factory=list)     # 关键发现
    artifacts: list[str] = field(default_factory=list)        # 产物（文件路径/命令输出摘要）
    errors: list[str] = field(default_factory=list)           # 错误记录
    next_steps: list[str] = field(default_factory=list)       # 下一步计划
    pending_approvals: list[str] = field(default_factory=list) # 等待审批的操作
    safety_notes: list[str] = field(default_factory=list)     # 安全注意事项


class ContextCompressorV2:
    """增强版上下文压缩器。

    触发策略（双层）：
    1. Soft trigger (50%): Level 1 压缩——截断旧工具输出的详细内容
    2. Hard trigger (75%): Level 2 压缩——生成结构化摘要，替换历史 messages
    3. Emergency trigger (90%): Level 3 压缩——激进摘要 + 保留最近 N 轮完整

    滑动窗口：
    最近 3 个 turn 保持完整（确保 Agent 有足够上下文理解当前状态），
    更早的 turn 压缩为结构化摘要。
    """

    SOFT_TRIGGER_RATIO = 0.50
    HARD_TRIGGER_RATIO = 0.75
    EMERGENCY_TRIGGER_RATIO = 0.90
    SLIDING_WINDOW_TURNS = 3

    def __init__(self, context_limit: int, model_id: str) -> None:
        self._context_limit = context_limit
        self._model_id = model_id

    def should_compress(self, estimated_tokens: int) -> CompressionLevel | None:
        """根据 token 估算返回需要的压缩等级。"""
        ratio = estimated_tokens / self._context_limit
        if ratio >= self.EMERGENCY_TRIGGER_RATIO:
            return CompressionLevel.L3
        if ratio >= self.HARD_TRIGGER_RATIO:
            return CompressionLevel.L2
        if ratio >= self.SOFT_TRIGGER_RATIO:
            return CompressionLevel.L1
        return None

    def compress(
        self,
        messages: list[dict],
        level: CompressionLevel,
    ) -> list[dict]:
        """执行压缩，返回压缩后的 messages 列表。

        原则：
        - 保留 System Prompt（index 0）
        - 保留最近 N 个完整 turn（滑动窗口）
        - 对更早的 turn 按等级压缩
        - 破坏性操作警告绝不压缩（安全检查需要完整上下文）
        """
        # 当前 Compressor 已有 L1a/L1b/L2 实现，此处展示增强逻辑
        # 实际实现需要与现有代码合并，不做 Breaking Change
        raise NotImplementedError("在实际实现中与现有 ContextCompressor 合并")
```

**集成策略**：

不替换现有 ContextCompressor，而是增强：
1. 在 AgentLoop 的 LLM 调用前，估算当前 messages 的 token 数
2. 如果触发压缩阈值，调用 `ContextCompressorV2.compress()`
3. 压缩后的 messages 替换旧 messages，继续 LLM 调用

**风险**：
- Token 估算不准（不同模型的 tokenizer 不同）——使用 `tiktoken` 或模型 API 的 token_count
- 过度压缩丢失关键信息——`safety_notes` 字段专门保留安全关键信息
- 压缩本身消耗 token（生成摘要需要 LLM 调用）——净收益需要实测

**置信度: Medium** — 基于 Hermes Agent、LangChain Deep Agents、SWE-AGILE 的设计，但具体参数需要 OpsAgent 实测调优。

---

### 5.4 Agent Loop 检查点持久化 —— 借鉴 LangGraph SqliteSaver

**目标**：每个 turn 结束后自动写入检查点，支持崩溃恢复。

```python
"""
managers/checkpoint_manager.py — Agent Loop 检查点持久化

参考 LangGraph 的 SqliteSaver 设计，
为 OpsAgent 的 LoopState 提供持久化和恢复能力。
"""
from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class Checkpoint:
    """单次检查点"""
    session_id: str
    turn_count: int
    transition_reason: str
    active_task_id: str | None
    tool_result_summary: dict[str, Any]  # {tool_name: success/failure/output_摘要}
    timestamp: float


class CheckpointManager:
    """检查点管理器。

    存储：SQLite（与 TaskManager 共享连接）
    频率：每个 turn 结束后自动写入
    恢复：启动时检测未完成的检查点，从最后一个 consistent checkpoint 恢复
    """

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)
        self._conn: sqlite3.Connection | None = None

    async def init(self) -> None:
        """初始化数据库表"""
        import aiosqlite
        self._conn = await aiosqlite.connect(str(self._db_path))
        await self._conn.execute("""
            CREATE TABLE IF NOT EXISTS checkpoints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                turn_count INTEGER NOT NULL,
                transition_reason TEXT NOT NULL DEFAULT '',
                active_task_id TEXT,
                tool_result_summary TEXT NOT NULL DEFAULT '{}',
                timestamp REAL NOT NULL,
                CONSTRAINT uq_session_turn UNIQUE (session_id, turn_count)
            )
        """)
        await self._conn.commit()

    async def save(self, cp: Checkpoint) -> None:
        """写入检查点。每个 (session_id, turn_count) 唯一。"""
        if not self._conn:
            return
        await self._conn.execute(
            """INSERT OR REPLACE INTO checkpoints
               (session_id, turn_count, transition_reason, active_task_id,
                tool_result_summary, timestamp)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                cp.session_id, cp.turn_count, cp.transition_reason,
                cp.active_task_id,
                json.dumps(cp.tool_result_summary, ensure_ascii=False),
                cp.timestamp,
            ),
        )
        await self._conn.commit()

    async def load_latest(self, session_id: str) -> Checkpoint | None:
        """加载指定 session 的最新检查点"""
        if not self._conn:
            return None
        cursor = await self._conn.execute(
            """SELECT turn_count, transition_reason, active_task_id,
                      tool_result_summary, timestamp
               FROM checkpoints
               WHERE session_id = ?
               ORDER BY turn_count DESC LIMIT 1""",
            (session_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return Checkpoint(
            session_id=session_id,
            turn_count=row[0],
            transition_reason=row[1],
            active_task_id=row[2],
            tool_result_summary=json.loads(row[3]),
            timestamp=row[4],
        )

    async def list_incomplete_sessions(self) -> list[str]:
        """查找所有有检查点但没有标记为 complete 的 session"""
        if not self._conn:
            return []
        # OpsAgent 可以在正常退出时写入 turn_count=-1 标记完成
        # 所有没有 -1 检查点的 session 都是未完成的
        cursor = await self._conn.execute("""
            SELECT DISTINCT session_id FROM checkpoints
            WHERE session_id NOT IN (
                SELECT session_id FROM checkpoints WHERE turn_count = -1
            )
        """)
        rows = await cursor.fetchall()
        return [r[0] for r in rows]

    async def mark_complete(self, session_id: str) -> None:
        """标记 session 为完成"""
        if not self._conn:
            return
        await self._conn.execute(
            """INSERT OR REPLACE INTO checkpoints
               (session_id, turn_count, transition_reason,
                tool_result_summary, timestamp)
               VALUES (?, -1, 'session_complete', '{}', ?)""",
            (session_id, time.time()),
        )
        await self._conn.commit()
```

**AgentLoop 集成修改**：

```python
# 在 AgentLoop.__init__ 中：
self._checkpoint_mgr = CheckpointManager(config.db_path)
await self._checkpoint_mgr.init()

# 崩溃恢复（AgentLoop.run() 启动时）：
incomplete = await self._checkpoint_mgr.list_incomplete_sessions()
if incomplete:
    # 有未完成的 session —— 尝试恢复或提示用户
    self._ui.print_warning(f"发现 {len(incomplete)} 个未完成的会话")

# 每个 turn 结束后：
cp = Checkpoint(
    session_id=state.session_id,
    turn_count=state.turn_count,
    transition_reason=state.transition_reason or "",
    active_task_id=state.active_task_id,
    tool_result_summary={...},  # 最近一次 tool 执行结果的摘要
    timestamp=time.time(),
)
await self._checkpoint_mgr.save(cp)

# 正常退出时：
await self._checkpoint_mgr.mark_complete(state.session_id)
```

**风险**：
- 检查点内容选择——存全量 messages 太大（20KB+ per turn），只存摘要可能丢失关键信息
- 并发写入——当前 OpsAgent 是单 Agent，暂不需要考虑

**置信度: High** — LangGraph SqliteSaver 是生产验证的设计，OpsAgent 可以用更轻量的实现。

---

### 5.5 多 Agent 编排增强 —— 借鉴 CrewAI 角色模型

**目标**：为 OpsAgent 的 Analyst/Executor/Auditor 三角色建立结构化的角色定义和工作流。

参考 CrewAI 的 Agent 定义模式：

```python
"""
teams/role_definitions.py — 基于 CrewAI 模式的角色定义

借鉴 CrewAI 的 Role/Goal/Backstory 模板化设计，
适配 OpsAgent 的安全运维场景。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class AgentRole:
    """结构化 Agent 角色定义。

    借鉴 CrewAI 的 Role/Goal/Backstory 三要素，
    增加 OpsAgent 特有的：
    - allowed_tools: 角色允许使用的工具列表（权限边界）
    - forbidden_operations: 该角色绝对禁止的操作
    - escalation_policy: 什么时候上报给父 Agent
    """
    name: str
    goal: str
    backstory: str
    allowed_tools: list[str] = field(default_factory=list)
    forbidden_operations: list[str] = field(default_factory=list)
    escalation_policy: str = ""
    system_prompt_template: str = ""


# 预定义角色（与现有 teams/ 模块对齐）
ANALYST_ROLE = AgentRole(
    name="Analyst",
    goal="分析告警/问题，确定根因和影响范围，生成诊断报告",
    backstory="资深 Linux 运维分析师，擅长从系统日志、指标、网络状态中诊断问题",
    allowed_tools=["read_file", "grep", "systemctl_status", "journalctl", "query_prometheus"],
    forbidden_operations=["systemctl_restart", "kill", "rm", "iptables_modify"],
    escalation_policy="当需要执行变更操作时，将诊断结果交给 Executor",
)

EXECUTOR_ROLE = AgentRole(
    name="Executor",
    goal="根据 Analyst 的诊断报告，安全地执行修复操作",
    backstory="谨慎的操作执行者，在执行前会二次确认操作的安全性和影响范围",
    allowed_tools=["systemctl_restart", "docker_restart", "config_update"],
    forbidden_operations=["rm -rf", "dd", "mkfs", "fdisk_modify"],
    escalation_policy="当操作可能影响多个服务或需要人工判断时，请求审批",
)

AUDITOR_ROLE = AgentRole(
    name="Auditor",
    goal="审计所有操作的安全性和合规性，记录完整的操作链",
    backstory="安全合规审计官，确保每步操作都有记录、可回滚、可追溯",
    allowed_tools=["verify_integrity", "audit_log", "check_compliance"],
    forbidden_operations=[],  # Auditor 从不执行运维操作，只审计
    escalation_policy="发现违规操作时立即阻断并告警",
)
```

**编排流程（与现有 teams/ 模块对齐）**：

```python
"""
teams/orchestrator.py — 基于 SOP 的角色编排器

参考 MetaGPT 的 SOP 驱动和 CrewAI 的 Sequential Process。
Analyst → Executor → Auditor
  ↑                      │
  └──────────────────────┘ (如果 Auditor 发现问题，回到 Analyst)
"""
from enum import Enum


class TeamProcess(Enum):
    SEQUENTIAL = "sequential"       # A → E → A → 结束
    CONDITIONAL = "conditional"     # A 判断 → 路由到 E1 或 E2
    LOOP = "loop"                   # A → E → Audit → 发现问题 → A → ...


class TeamOrchestrator:
    """简易多角色编排器。

    不在 OpsAgent 中引入 CrewAI 依赖，而是借鉴其设计自实现。
    当前 teams/ 模块已有 Analyst/Executor/Auditor，本编排器为其提供流程控制。
    """

    def __init__(self, roles: list[AgentRole]) -> None:
        self._roles = {r.name: r for r in roles}

    async def run(self, task: str, process: TeamProcess = TeamProcess.SEQUENTIAL):
        """编排角色执行任务"""
        # 实际实现与 teams/ 现有代码合并
        raise NotImplementedError(
            "在实际实现中与 teams/ 模块合并。参考 CrewAI Sequential Process 和 "
            "MetaGPT SOP 的设计模式。"
        )
```

**风险**：
- 多角色编排的 token 开销——每个角色一个 LLM 调用，成本 3 倍
- 角色间的上下文传递——传递全量对话历史导致 token 膨胀
- 误判扩散——如果 Analyst 诊断错误，Executor 会基于错误诊断操作

**置信度: Medium** — 基于 CrewAI 和 MetaGPT 的设计模式，但运维场景下多 Agent 的实际效果需要实测。

---

## 六、参考来源

### 框架官方资源

| 框架 | 官方仓库 | 文档 |
|------|---------|------|
| LangGraph | https://github.com/langchain-ai/langgraph | https://langchain-ai.github.io/langgraph/ |
| CrewAI | https://github.com/crewAIInc/crewAI | https://docs.crewai.com/ |
| AutoGPT | https://github.com/Significant-Gravitas/AutoGPT | https://docs.agpt.co/ |
| Agno | https://github.com/agno-agi/agno | https://docs.agno.com/ |
| Smolagents | https://github.com/huggingface/smolagents | https://huggingface.co/docs/smolagents/ |
| Letta | https://github.com/letta-ai/letta | https://docs.letta.com/ |
| AutoGen | https://github.com/microsoft/autogen | https://microsoft.github.io/autogen/ |
| OpenAI Agents SDK | https://github.com/openai/openai-agents-python | https://platform.openai.com/docs/guides/agents |
| Google ADK | https://github.com/google/adk-python | https://google.github.io/adk-docs/ |
| Claude Agent SDK | https://github.com/anthropics/claude-agent-sdk | https://docs.anthropic.com/en/docs/claude-code/agent-sdk |
| Dify | https://github.com/langgenius/dify | https://docs.dify.ai/ |
| Camel | https://github.com/camel-ai/camel | https://docs.camel-ai.org/ |
| MetaGPT | https://github.com/FoundationAgents/MetaGPT | https://docs.deepwisdom.ai/ |
| BeeAI | https://github.com/i-am-bee/beeai | https://beeai.dev/ |
| n8n | https://github.com/n8n-io/n8n | https://docs.n8n.io/ |
| Mastra | https://github.com/mastra-ai/mastra | https://mastra.ai/docs |
| Vercel AI SDK | https://github.com/vercel/ai | https://sdk.vercel.ai/docs |
| Spring AI | https://github.com/spring-projects/spring-ai | https://docs.spring.io/spring-ai/reference/ |

### 独立组件

| 组件 | 仓库 | 说明 |
|------|------|------|
| MCP | https://github.com/modelcontextprotocol | Linux Foundation 托管 |
| Mem0 | https://github.com/mem0ai/mem0 | 生产级记忆中心 |
| E2B | https://github.com/e2b-dev/e2b | 代码执行沙箱 |
| Qdrant | https://github.com/qdrant/qdrant | 向量数据库 |
| Mnemosyne | https://github.com/souzatharsis/mnemosyne-engine | 零依赖上下文压缩 |
| OpenTelemetry | https://github.com/open-telemetry | 可观测标准 |

### 对比评测来源

1. [AI Agent Frameworks Comparison 2026](https://gist.github.com/manduks/bb0a93c1e0eb21bc718a78ffdcefdc95) — 多框架综合对比
2. [Morphllm: 8 AI Agent Frameworks Comparison (2026)](https://www.morphllm.com/ai-agent-framework) — SDK 级对比
3. [Composio: Claude vs OpenAI vs Google ADK (2026)](https://composio.dev/content/claude-agents-sdk-vs-openai-agents-sdk-vs-google-adk) — 三大官方 SDK 对比
4. [FutureAGI: OSS Agent Frameworks 2026](https://futureagi.com/blog/oss-agent-frameworks-2026/) — 开源框架对比
5. [Vectorize: Mem0 vs Letta (2026)](https://vectorize.io/articles/mem0-vs-letta) — 记忆方案对比
6. [Vectorize: Hindsight vs Letta (2026)](https://vectorize.io/articles/hindsight-vs-letta) — 记忆方案对比
7. [Letta: Benchmarking AI Agent Memory](https://www.letta.com/blog/benchmarking-ai-agent-memory) — 记忆性能基准
8. [Mem0: Hermes vs Claude Code Context Compression](https://mem0.ai/blog/how-hermes-and-claude-handle-context-compression-in-real-production-agents) — 压缩方案对比
9. [LangChain: Context Management for Deep Agents](https://www.langchain.com/blog/context-management-for-deepagents) — 上下文管理最佳实践
10. [Morphllm: No-Code AI Agents Comparison (2026)](https://www.morphllm.com/no-code-ai-agent) — 低代码平台对比

### 趋势和标准

11. [FutureAGI: MCP in 2026](https://futureagi.com/blog/model-context-protocol-mcp-2025/) — MCP 生态现状
12. [FutureAGI: MCP vs A2A (2026)](https://futureagi.com/blog/mcp-vs-a2a-2025/) — 两大协议对比
13. [Avaya: How MCP became the standard](https://www.avaya.com/en/blogs/mcp-standard-for-agentic-ai-integration/) — MCP 标准化历程
14. [Kellton: Build vs Buy AI Agents (2026)](https://www.kellton.com/kellton-tech-blog/build-vs-buy-ai-agents-hybrid-framework) — Build vs Buy 决策框架
15. [Composio: Build vs Buy AI Agent Integrations (2026)](https://composio.dev/content/build-vs-buy-ai-agent-integrations) — 集成决策
16. [ARMO: CISO AI Agent Production Checklist](https://www.armosec.io/blog/ciso-guide-safely-deploying-ai-agents/) — 安全生产清单
17. [Moai-Team: Agentic Product Standard](https://github.com/Moai-Team-LLC/agentic-product-standard) — Agent 产品标准
18. [AutoGen 架构演进](https://zhuanlan.zhihu.com/p/2013728518073247564) — AutoGen → MAF 演变
19. [Agno v2.5: The Agent Stack is Finally Complete](https://www.agno.com/blog/the-agent-stack-is-finally-complete) — Agno 平台演进
20. [Mastra v1.0 Launch](https://mastra.ai/) — Mastra 框架发布

### 学术论文（已在 DOC-15 中引用）

参见 DOC-15 第 1 节的完整论文列表，包括：
- MemGPT (Packer et al., UC Berkeley)
- ENGRAM (2025)
- CaMeL (Debenedetti et al., 2025)
- STAC (AWS AI Labs, 2025)
- SWE-AGILE (ACL 2026 Findings)
- ReSum (阿里通义, 2025)

### OpsAgent 内部文档

- DOC-15: Harness 设施设计调研
- DOC-12: 上下文压缩设计
- DOC-14: 多 Agent 架构设计
- DOC-1: 安全层设计
- DOC-4: 主循环设计
- DOC-10: 审计日志设计

---

> **文档版本**: v1.0
> **下次更新**: 当有新框架发布重大版本或 OpsAgent 集成验证完成后
> **维护者**: OpsAgent 架构组
