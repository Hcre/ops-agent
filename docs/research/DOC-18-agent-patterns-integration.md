# Agent 编排模式与核心组件集成深度调研

> 调研日期：2026-06-13
> 覆盖：ReAct vs Plan-Execute 深度对比、记忆系统、上下文压缩、多 Agent 编排、工具系统与 MCP
> 补充：DOC-15 的对应章节（本文聚焦具体集成方案和代码示例）

---

## 一、核心结论

### 1.1 推荐模式选择

**OpsAgent 应采用「Plan + ReAct 混合模式」**，而非单一范式：

| 层级 | 模式 | 职责 |
|------|------|------|
| 高层（任务分解） | Plan-Execute | 将用户意图分解为 DAG 子任务，产出可审查计划 |
| 低层（子任务执行） | ReAct | 每个子任务使用 Thought-Action-Observation 循环 |
| 异常处理 | ReAct fallback | Plan 失效时降级为纯 ReAct，保证任务不中断 |

**置信度：High**。依据：(1) GAIA benchmark 可控实验显示 scaffold 选择对准确率影响高达 28pp，Plan-then-Execute 在 Level 2 难度上最准确、最便宜 (arXiv 2606.08529, 2026.06)；(2) AAAI 2026 论文提出 DAG-based planning 解决 ReAct 局部最优陷阱；(3) 行业共识：纯 ReAct/纯 Plan 在 2026 年生产环境中少见，混合架构是主体（FutureAGI 2026, 百度开发者多篇技术对比）。

### 1.2 推荐组件方案

| 组件 | 推荐方案 | 优先级 | 理由 |
|------|---------|--------|------|
| 记忆系统 | **Mem0** + 现有 ContextCompressor | Tier 2 | ENGRAM 结论：类型化+简单检索 > 复杂架构；Mem0 成熟度最高，Python API 最简洁 |
| 上下文压缩 | 保持现有 L1a/L1b/L2，增加 AFM 三档保真度 | Tier 1 | 现有压缩器已是生产质量；AFM 补齐重要性评分短板 |
| 多 Agent | **Flock 黑板模式** 实现 Analyst/Executor/Auditor 三元组 | Tier 3 | 黑板模式比图式编排更适合动态团队组装；Doc-14 已验证三元组架构 |
| 工具系统 | 保持现有 ToolUseContext + MCP Client | Tier 2 | MCP 已是行业标准；现有集成设计正确，补全生态即可 |

### 1.3 集成优先级

```
Tier 1 (立即): L2 压缩修复 + AFM 重要性评分 ─── 阻塞长会话稳定性
Tier 2 (下一步): Mem0 语义记忆集成 ─── 启用跨会话学习
Tier 3 (后续): 多 Agent 三元组 ─── 架构增强，非演示必需
Tier 4 (评估): MCP 生态扩展 ─── 视竞赛需要
```

---

## 二、ReAct vs Plan-Execute 深度对比

### 2.1 核心范式

#### ReAct: Thought -> Action -> Observation 循环

```mermaid
flowchart TD
    U[用户输入] --> T1[Thought: 分析当前状态，决定下一步]
    T1 --> A1[Action: 执行工具调用]
    A1 --> O1[Observation: 获取工具输出]
    O1 --> D{任务完成?}
    D -->|否| T2[Thought: 根据新信息调整推理]
    T2 --> A2[Action: 下一步工具调用]
    A2 --> O2[Observation: 获取结果]
    O2 --> D
    D -->|是| F[返回最终答案]
```

**代表论文**：Yao et al. 2023 (ICLR), "ReAct: Synergizing Reasoning and Acting in Language Models"
**代表实现**：AutoGPT, LangGraph Agent, Claude Agent SDK, OpsAgent 当前架构

#### Plan-Execute: Plan -> Execute -> Verify -> (Replan)

```mermaid
flowchart TD
    U[用户输入] --> P[Plan: LLM 生成完整执行计划 DAG]
    P --> V1{人工审查?}
    V1 -->|需要| H[Human Review]
    H -->|通过| E1
    H -->|驳回| P
    V1 -->|不需要| E1[Execute Step 1]
    E1 --> C1{Step 1 成功?}
    C1 -->|是| E2[Execute Step 2]
    C1 -->|否| RP[Replan: 仅重规划失败步骤]
    RP --> E1
    E2 --> C2{Step 2 成功?}
    C2 -->|是| VF[Verify: 最终验证]
    C2 -->|否| RP
    VF --> F[返回结果]
```

**代表论文**：PlanBench (2024), LLM-Modulo (Kambhampati et al., ICML 2024)
**代表实现**：CrewAI Flows, MetaGPT SOP, LangGraph Plan-and-Execute

#### 混合模式（OpsAgent 推荐）

```mermaid
flowchart TD
    U[用户输入] --> TC{任务复杂度判断}
    TC -->|简单 ≤3步| REACT[直接 ReAct 执行]
    TC -->|复杂 >3步| PLAN[Plan: 高层 DAG 分解]
    PLAN --> SHOW[展示计划供审查]
    SHOW --> EXEC[逐步骤 ReAct 执行]
    EXEC --> MONITOR{步骤成功?}
    MONITOR -->|是| NEXT{还有步骤?}
    MONITOR -->|否| REPLAN[局部 Replan]
    REPLAN --> EXEC
    NEXT -->|是| EXEC
    NEXT -->|否| VERIFY[全局验证]
    VERIFY --> F[返回结果]
    REACT --> F
```

### 2.2 场景适用矩阵

| 场景 | ReAct | Plan-Execute | 混合 | 安全运维推荐 |
|------|-------|-------------|------|------------|
| 诊断排查（磁盘满、CPU 飙升） | **最佳** | 不适用 | -- | ReAct |
| 定期巡检（5 项检查 × N 台机器） | 低效 | **最佳** | -- | Plan-Execute |
| 软件部署（多步骤，有依赖） | 可用 | **最佳** | -- | Plan-Execute |
| 安全事件响应（不可预测） | **最佳** | 不适用 | -- | ReAct |
| 日志分析（大输出，多步过滤） | 低效 | -- | **混合** | 混合（Plan 定义分析管线，ReAct 执行每步） |
| 配置变更（需审批，有回滚） | 可用 | **最佳** | -- | Plan-Execute（计划可审查，失败可回滚） |
| 用户交互式运维（问答式） | **最佳** | 不适用 | -- | ReAct |
| 批量任务（N 台机器相同操作） | 低效 | **最佳** | -- | Plan-Execute（并行执行） |

### 2.3 在安全运维场景下的推荐

**核心推荐：以 ReAct 为主，Plan-Execute 为增强，混合模式动态切换。**

理由：
1. **安全运维的交互性质**：安全事件响应、故障诊断等核心运维场景是高度交互式的，环境信息在每一步都可能变化，ReAct 的灵活性是刚需。
2. **Plan-Execute 的合规价值**：当任务可预测时（定期巡检、批量部署），Plan-Execute 提供可审查、可审计的执行计划，满足合规需求。
3. **混合的安全优势**：Plan 阶段可以对整个执行计划做安全审查（检查所有步骤是否在白名单内），这是纯 ReAct 做不到的——STAC 论文和 Web Agents 论文已论证：Plan-then-Execute 比 ReAct 对 prompt injection 更有结构性防御力。

### 2.4 Python 实现骨架

#### ReAct 循环（对应现有 `_phase3_reason`）

```python
# OpsAgent 现有实现已在 core/agent_loop.py:_phase3_reason
# 核心结构：while turn_count < max_turns: LLM call -> parse tool_calls -> execute -> observe -> repeat

# 混合模式扩展（在 _handle_message 中添加）
async def _handle_message_hybrid(self, user_input: str, state: LoopState) -> str:
    """混合模式：简单任务用 ReAct，复杂任务用 Plan+ReAct"""
    # Step 1: 复杂度判断
    complexity = await self._estimate_complexity(user_input)
    
    if complexity == "simple":
        # Step 2a: 直接 ReAct（现有路径）
        return await self._phase3_reason(state, perception)
    
    # Step 2b: Plan 阶段
    plan = await self._generate_plan(user_input, state)
    self._ui.print_plan(plan)  # 展示计划
    
    # Step 3: 安全审查整个计划
    for step in plan.steps:
        risk = self._perm_mgr.check_plan_step(step)
        if risk.blocked:
            return f"计划步骤被安全策略拒绝: {risk.reason}"
    
    # Step 4: 逐步骤 ReAct 执行
    results = []
    for step in plan.steps:
        step_result = await self._execute_plan_step(step, state)
        results.append(step_result)
        if not step_result.success:
            # Step 5: 局部 Replan
            plan = await self._replan(plan, step, step_result, state)
    
    # Step 6: 全局验证
    return await self._verify_results(plan, results, state)
```

#### Plan-Execute 计划生成

```python
@dataclass
class ExecutionPlan:
    """执行计划 DAG"""
    task_id: str
    steps: list[PlanStep]
    dependencies: dict[str, list[str]]  # step_id -> [依赖 step_ids]
    
@dataclass
class PlanStep:
    step_id: str
    description: str
    tool_name: str
    tool_args: dict
    expected_output: str  # 用于验证
    risk_level: str       # low/medium/high/critical
    rollback_step: str | None  # 失败时的回滚步骤 ID
```

### 2.5 变体分析

| 变体 | 核心创新 | 适用场景 | OpsAgent 借鉴 |
|------|---------|---------|-------------|
| **ReWOO** (2023) | 解耦推理与观察：Planner→Worker→Solver，减少 80% token | 可预测的多步检索任务 | 计划生成阶段使用，减少 token 消耗 |
| **Reflexion** (2023) | 语言反馈驱动的自我改进，HumanEval 91% pass@1 | 错误恢复、自我纠正 | 错误恢复模块已有理论基础 |
| **Tree-of-Thoughts** (2023) | 多路径探索+剪枝，BFS/DFS 搜索推理空间 | 需要探索多方案的复杂决策 | 过度设计，单机运维不需要 |
| **LLM-Modulo** (2024) | 外部验证器框架，LLM 作为知识源而非规划器 | 需要严格正确性保证的任务 | 验证了 L3 LLM 审查的必要性 |

---

## 三、记忆系统集成方案

### 3.1 方案对比矩阵

| 方案 | 架构 | 记忆类型 | 检索策略 | 自主管理 | 集成难度 | Python API | 推荐度 |
|------|------|---------|---------|---------|---------|-----------|--------|
| **Mem0** | LLM 驱动事实提取 + 向量 DB | 用户/会话/Agent | 语义搜索 | ADD/UPDATE/DELETE/NOOP | **低** | `memory.add()`, `memory.search()` | **首选** |
| **Letta/MemGPT** | OS 虚拟内存类比 | Core/Recall/Archival 三层 | 语义搜索 + 自主换入换出 | 完全自主 | **高** | REST API + Python SDK | 备用 |
| **Zep** | 时序知识图谱 (Graphiti) | Episode/Semantic/Community | 全文+向量+BFS 混合 | 异步预计算 | **中** | `zep.memory.add()`, `zep.memory.search()` | 推荐 |
| **Hindsight** | 四逻辑网络 (TEMPR+CARA) | World/Bank/Opinion/Observation | 语义+BM25+图+时序 RRF 融合 | 保留/召回/反思 | **中** | Docker 容器，REST API | 关注 |
| **ENGRAM** | 统一路由器+三存储 | 情节/语义/程序性 | Top-k cosine × 3 + 合并 | 路由器三比特掩码 | **低** | 学术参考，无生产 SDK | 参考 |
| **Memary** | 记忆流+知识图谱(Neo4j) | 记忆流+实体知识存储 | 频率+新近度排序 | 实体自动提取 | **中** | `ChatAgent()` | 备选 |
| **Chroma + LangChain** | 向量 DB + Buffer Memory | 短期缓冲/长期向量 | 语义搜索 | 手动 | **低** | LangChain Memory APIs | 基础方案 |
| **LangGraph Checkpoint** | 图状态持久化 | 会话状态快照 | 精确匹配（时间旅行） | 框架自动 | **中**（需迁移） | `checkpointer.put()`, `checkpointer.get()` | 兼容方案 |
| **CrewAI Memory** | 三层（短期/长期/实体） | 短期/长期/实体 | 语义搜索 | 框架半自动 | **中** | `crew.memory` | 参考 |
| **AutoGPT Memory** | 向量 DB + SQLite 混合 | 所有消息/摘要 | 语义搜索 | 自动摘要 | **中** | 框架内置 | 参考 |

### 3.2 方案详细分析

#### Mem0（首选推荐）

**架构**：LLM 驱动的事实提取管道。对话输入 -> LLM 判断 ADD/UPDATE/DELETE/NOOP -> 结构化事实存储 -> 向量检索。

**核心优势**：
- 91% 延迟降低 vs 全量上下文
- 90%+ token 节省
- 26% 准确性提升 vs OpenAI Memory (LoCoMo benchmark)
- Python API 极简：`memory.add(messages, user_id=id)`, `memory.search(query, user_id=id)`
- 支持任何 OpenAI 兼容 API（可直接使用 DeepSeek）

**Python API 示例**：
```python
from mem0 import Memory

memory = Memory.from_config({
    "vector_store": {
        "provider": "chroma",  # 或 qdrant, weaviate
        "config": {"collection_name": "ops_agent_memory"}
    },
    "llm": {
        "provider": "openai",
        "config": {"model": "deepseek-chat", "api_key": "..."}
    },
    "embedder": {
        "provider": "openai",
        "config": {"model": "text-embedding-3-small"}
    }
})

# 添加记忆
memory.add([
    {"role": "user", "content": "检查 nginx 服务器日志中 502 错误"},
    {"role": "assistant", "content": "发现 nginx upstream 超时，调整 proxy_read_timeout 从 60s 到 120s"}
], user_id="ops-agent-session-1")

# 检索相关记忆
relevant = memory.search("nginx 502 error", user_id="ops-agent-session-1", limit=5)
```

#### Letta/MemGPT（备用推荐）

**架构**：OS 虚拟内存类比。Core Memory（上下文窗口内可编辑块）-> Recall Memory（对话历史语义搜索）-> Archival Memory（向量 DB 长期存储）。

**核心创新**：Agent 自主决定记住什么/何时删除（self-editing memory）。Memory Blocks 是持久化、可编辑的文本块，始终在上下文中。

**与 OpsAgent 集成挑战**：
- Letta 是一个完整 Agent 框架，不是可插拔的记忆模块
- 需要 OpsAgent Agent Loop 委托给 Letta Agent，或抽取其记忆管理逻辑
- 集成复杂度高，Docs-15 已明确判定"适合作为设计参考，不适合作为依赖"

#### Zep（推荐参考）

**架构**：时序知识图谱引擎 Graphiti。三级有向标记图：Episode (原始数据) -> Semantic (实体+关系) -> Community (领域摘要)。

**核心优势**：
- 异步预计算（不需要 Agent 调用时等待）
- 混合检索：全文 + 向量 + BFS 三者融合
- LongMemEval 提升 18.5%，延迟降低 90% vs MemGPT
- 知识图谱天然适合运维领域（主机-服务-配置关系）

**适用场景**：多主机、多服务的运维知识管理。对单机运维 Agent 来说可能过度设计。

#### ENGRAM（设计参考）

**核心结论**（DOC-15 已提及，此处补充技术细节）：

```
路由器决策：每轮对话产生一个三比特掩码
- Bit 0 (Episodic): 是否更新情节记忆
- Bit 1 (Semantic): 是否更新语义记忆
- Bit 2 (Procedural): 是否更新程序性记忆

关键消融实验：将三个类型化存储合并为一个无类型存储，
性能从 SOTA 77.55% 暴跌至 46.56%
→ 类型化分离存储是必要设计，不是可选优化
```

**对 OpsAgent 的启示**：当前 ContextCompressor 只有情节记忆摘要（digest + archive summary）。缺少语义记忆（历史任务结果索引）和程序性记忆（命令模板/SKILL.md 动态加载）。

#### Hindsight（关注）

**核心创新**：四种逻辑网络分离证据与推理
- World Network: 客观事实
- Bank/Experience Network: Agent 自身经历
- Opinion Network: 带置信度的主观信念
- Observation Network: 偏好中性的实体摘要

**TEMPR 检索**：四种搜索并行（语义向量+BMS25+图遍历+时序过滤），RRF 融合。
**LongMemEval 91.4%**，当前最高记录。

**对 OpsAgent 的启示**：Opinion Network 的置信度评分机制可借鉴到意图分类和风险评估中。

### 3.3 OpsAgent 记忆系统集成方案

#### 目标架构

```mermaid
flowchart TD
    subgraph "OpsAgent Memory System"
        WM[Working Memory<br/>LoopState.messages<br/>当前会话消息缓冲]
        EM[Episodic Memory<br/>ContextCompressor<br/>digest + archive summary<br/>已有，需增强]
        SM[Semantic Memory<br/>Mem0 集成<br/>历史任务结果/已知错误/修复方案]
        PM[Procedural Memory<br/>skills/ 目录<br/>SKILL.md 运维手册]
        CM[Context Memory<br/>PerceptionAggregator<br/>OS 感知快照]
    end
    
    WM -->|L2 压缩| EM
    EM -->|事实提取| SM
    SM -->|检索增强| WM
    PM -->|动态加载| WM
    CM -->|每轮注入| WM
```

#### 集成代码示例：Mem0 接入 OpsAgent

```python
# managers/memory_manager.py（新增）
"""语义记忆管理器，封装 Mem0 集成"""
from dataclasses import dataclass
from typing import Optional
from mem0 import Memory

@dataclass
class MemoryContext:
    """注入 LLM 上下文的记忆片段"""
    episodic: str    # 当前会话历史摘要
    semantic: str    # 历史相关知识
    procedural: str  # 匹配的技能

class MemoryManager:
    """统一记忆管理器
    
    整合现有 ContextCompressor（情节记忆）+ Mem0（语义记忆）+
    skills/ 目录（程序性记忆）
    """
    
    def __init__(self, config: "AgentConfig"):
        # 现有组件
        self._compressor: Optional["ContextCompressor"] = None
        
        # Mem0 语义记忆
        self._semantic = Memory.from_config({
            "vector_store": {
                "provider": "chroma",
                "config": {
                    "collection_name": f"ops_agent_{config.agent_id}",
                    "path": f"{config.data_dir}/memory/chroma"
                }
            },
            "llm": {
                "provider": "openai",
                "config": {
                    "model": "deepseek-chat",
                    "api_key": config.get_api_key(),
                    "base_url": config.get_model_profile()["base_url"],
                    "temperature": 0.0,
                }
            },
            "embedder": {
                "provider": "openai",
                "config": {
                    "model": "text-embedding-3-small",
                    "api_key": config.get_api_key(),
                    "base_url": config.get_model_profile()["base_url"],
                }
            },
            "history_db_path": f"{config.data_dir}/memory/history.db"
        })
    
    def retrieve_context(self, query: str, state: "LoopState") -> MemoryContext:
        """构建注入 LLM 的记忆上下文（Phase 3 前调用）"""
        # 1. 情节记忆：从现有 ContextCompressor 获取最近摘要
        episodic = self._compressor.get_recent_summary() if self._compressor else ""
        
        # 2. 语义记忆：从 Mem0 检索相关知识
        semantic_results = self._semantic.search(
            query=query,
            user_id=state.session_id,
            limit=5
        )
        semantic = "\n".join(
            f"- {r['memory']}" 
            for r in semantic_results.get("results", [])
        )
        
        # 3. 程序性记忆：匹配相关技能
        procedural = self._match_skills(query)
        
        return MemoryContext(
            episodic=episodic,
            semantic=semantic,
            procedural=procedural,
        )
    
    def store_interaction(
        self, 
        user_input: str, 
        assistant_response: str, 
        state: "LoopState"
    ) -> None:
        """存储交互到语义记忆（Phase 5 归档时调用）"""
        self._semantic.add([
            {"role": "user", "content": user_input},
            {"role": "assistant", "content": assistant_response}
        ], user_id=state.session_id, metadata={
            "task_type": "ops",
            "timestamp": state.turn_count,
            "tools_used": self._extract_tools(state.messages),
        })
```

#### SystemPromptBuilder 扩展

```python
# core/system_prompt.py 中扩展
def build(self, state: LoopState, perception: str) -> str:
    """构建系统提示词，注入记忆上下文"""
    base = self._build_base_prompt(state)
    
    # 注入记忆上下文（新增）
    if self._memory_mgr:
        last_query = self._get_last_user_query(state.messages)
        mem_ctx = self._memory_mgr.retrieve_context(last_query, state)
        
        memory_section = f"""
## 记忆上下文

### 当前会话摘要
{mem_ctx.episodic or '无'}

### 历史相关经验
{mem_ctx.semantic or '无'}

### 匹配的运维技能
{mem_ctx.procedural or '无'}
"""
        base += memory_section
    
    # 注入感知层快照
    base += f"\n## 当前环境状态\n{perception}"
    
    return base
```

#### 迁移路径

| 阶段 | 内容 | 风险 |
|------|------|------|
| **Phase 1** (现在) | 保持现有 ContextCompressor，增加 MemoryManager 骨架和 `retrieve_context` 空实现 | 无 |
| **Phase 2** (Tier 2) | 集成 Mem0，实现语义记忆存储和检索 | 低：Mem0 是独立服务，不影响现有路径 |
| **Phase 3** (Tier 2) | 扩展 SystemPromptBuilder 注入记忆上下文 | 中：可能影响 LLM 行为，需 A/B 测试 |
| **Phase 4** (Tier 3) | 添加技能动态匹配和程序性记忆 | 低：skills/ 目录已存在 |

---

## 四、上下文压缩方案

### 4.1 方案对比矩阵

| 方案 | 核心算法 | 压缩率 | 效果数据 | 保留安全信息 | Python 可行性 | 与现有方案对比 |
|------|---------|--------|---------|------------|-------------|--------------|
| **LLMLingua-2** | BERT 级 token 分类器，数据蒸馏自 GPT-4 | 2-5x | MeetingBank F1 86.9% vs 原始 87.8%；3-6x 加速 | 任务感知性差 | 高（HuggingFace 模型） | 可作为 L2 替代方案 |
| **结构化摘要** | 显式分段（意图/文件修改/决策/下一步），结构强制保存 | -- | Factory AI 3.70/5.0（评测第一） | **最佳**（结构强制保证关键字段不遗漏） | 高（只需 prompt 设计） | 现有 L2 已采用，需补全字段 |
| **ReSum** | 定期调用总结工具压缩 ReAct 历史为结构化推理状态 | -- | 训练无关 +4.5%，GRPO 后 +8.2% | 中等 | 高（工具调用模式） | L2 压缩后可注入推理状态摘要 |
| **滑动窗口 + 摘要** | 保留最近 N 轮完整对话 + 旧消息用摘要替代 | -- | Claude Code 和 ChatGPT 默认策略 | 中等（取决于窗口大小） | 极高 | 现有 L1b (保留 5 条) + L2 (保留 2 轮) 已实现 |
| **重要性感知压缩** | 安全信号×10 + 工具成功×5 + 时效性×1 加权评分 | -- | DOC-15 建议但未量化 | **高**（安全信号权重最大） | 高（纯逻辑计算） | 现有 _has_critical_safety_event 是简化版 |
| **Adaptive Focus Memory** | FULL/COMPRESSED/PLACEHOLDER 三档，余弦相似度+时间衰减+重要性分类 | 66% token 减少 | 保留安全关键事实（如花生过敏测试） | **高**（CRITICAL 强制 FULL） | 高（开源代码 github.com/cruz209/AFMforLLM） | 可直接叠加到现有压缩器 |

### 4.2 方案详细分析

#### LLMLingua-2（参考方案）

**核心算法**：
- 将提示压缩转化为 token 级二分类问题
- XLM-RoBERTa-large (355M 参数) 编码器，每个 token 输出保留/删除决策
- 训练数据：GPT-4 对原始提示执行压缩，生成 token 级标签（数据蒸馏）

**关键数据**：
- 压缩器延迟：0.4s（vs LLMLingua 的 2.1s，3-6x 加速）
- 压缩器模型大小：355M（vs LLMLingua 的 LLaMA-7B）
- 在 MeetingBank QA 上压缩版 F1 86.9%，接近原始版 87.8%
- **但 Kompress 模型（基于 ModernBERT）声称质量 7.9/10 vs LLMLingua-2 的 5.9/10**

**与 OpsAgent 现有方案对比**：
- 现有 L2 使用 qwen3-8b 做全量摘要，质量依赖 prompt 设计
- LLMLingua-2 的压缩是 token 级删除，不生成摘要——可能丢失关键运维数据（PID、错误码）
- **不推荐作为 L2 替代**：运维场景需要理解语义的压缩，不是 token 级过滤

#### 结构化摘要（已有基础，需增强）

**核心结论（Factory AI 评测，36,000+ 生产消息）**：结构化摘要得分 3.70/5.0，优于 OpenAI compact(3.35) 和 Anthropic SDK(3.44)。**结构强制保存**是关键。

**现有 L2 摘要模板**：
```markdown
- **已完成**: [关键动作]
- **进行中**: [被压缩中断时的未完成任务状态]
- **已操作文件/路径**: [列表]
- **关键发现**: [PID/错误信息/版本号]
- **安全事件**: [L3审查结果/用户确认/拒绝记录]
```

**改进建议**：增强为 OpsAgent 特化模板
```markdown
- **操作摘要**: [3-5 句话概述本段对话完成的操作]
- **系统状态变更**: [修改了哪些配置/文件/服务状态]
- **安全审计**: [所有 HIGH/CRITICAL 操作的权限决策记录]
- **未完成任务**: [被中断时的精确状态描述]
- **关键数字**: [PID/端口/错误码/版本号/时间戳 — 精确值]
- **失败记录**: [失败的操作和错误信息]
```

#### Adaptive Focus Memory（推荐增强方案）

**核心算法**：每条消息分配三档保真度

```python
# 评分函数（可直接集成到 ContextCompressor）
def _score_message(self, msg: dict, current_query: str, turn_age: int) -> float:
    """计算消息重要性评分，决定压缩等级"""
    # 1. 安全性评分（最高优先级）
    content = msg.get("content", "")
    if self._is_critical(content):
        return 1.0  # 强制 FULL
    
    # 2. 语义相似度（与当前查询的相关性）
    sim = self._cosine_similarity(embed(content), embed(current_query))
    
    # 3. 时间衰减（半衰期 12 轮）
    recency = 0.5 ** (turn_age / 12)
    
    # 4. 内容重要性分类
    importance = self._classify_importance(content)  # CRITICAL/RELEVANT/TRIVIAL
    
    if importance == "RELEVANT":
        return sim * (0.5 + 0.5 * recency)
    elif importance == "TRIVIAL":
        return sim * (0.25 * recency)
    return 1.0  # CRITICAL -> FULL

# 三档分配（使用可配置阈值）
def _assign_fidelity(self, score: float) -> str:
    if score >= self.AFM_THRESHOLD_HIGH:   # 0.45
        return "FULL"
    elif score >= self.AFM_THRESHOLD_LOW:  # 0.25
        return "COMPRESSED"
    return "PLACEHOLDER"
```

**集成方式**：作为 ContextCompressor 的额外压缩策略，在 L2 压缩时使用 AFM 评分选择保留/压缩/占位的消息，而不是简单按轮次切割。

### 4.3 OpsAgent 压缩器改进建议

#### 当前问题回顾（DOC-12 审查发现）

| 问题 | 严重程度 | 状态 |
|------|---------|------|
| `on_message_added`/`on_message_removed` 未定义 → L2 必崩 | 致命 | 需修复 |
| `COMPACT_TOKEN_THRESHOLD = 150000` vs 设计文档 40000 | 高 | 需修复 |
| 全量重摘要 vs 设计文档的"滚动增量" | 高 | 需对齐 |

#### 改进路线

| 序号 | 改动 | 文件 | 优先级 |
|------|------|------|--------|
| 1 | 修复 L2 bug：删除 `on_message_added`/`on_message_removed` 调用，改为直接 recount | `core/context_compressor.py` | **立即** |
| 2 | `COMPACT_TOKEN_THRESHOLD` 从 150000 改为 40000 | `core/context_compressor.py` | **立即** |
| 3 | 改为滚动增量模式：只压缩上次边界以来的新消息，拼前次摘要 | `core/context_compressor.py` | 高 |
| 4 | 集成 AFM 重要性评分：`afm_score_message()` | `core/context_compressor.py` | 中 |
| 5 | 增强 L2 摘要模板为新 6 字段格式 | `core/context_compressor.py` | 中 |
| 6 | 大输出预压缩：工具执行后立即摘要 >5KB 的输出 | `core/agent_loop.py` | 中 |

#### 代码示例：AFM 集成到 ContextCompressor

```python
# core/context_compressor.py 中新增方法
def afm_score_messages(
    self, 
    messages: list[dict], 
    current_query: str
) -> list[tuple[int, float, str]]:
    """使用 AFM 三档保真度对消息评分。
    
    Returns: [(index, score, fidelity), ...]
    """
    results = []
    for i, msg in enumerate(messages):
        # 永不压缩：compact_boundary, user 最近 2 轮
        if self._is_protected(msg, i, len(messages)):
            results.append((i, 1.0, "FULL"))
            continue
        
        content = msg.get("content", "")
        
        # CRITICAL 安全事件强制 FULL
        if self._is_critical(content):
            results.append((i, 1.0, "FULL"))
            continue
        
        # 计算评分
        turn_age = len(messages) - i
        recency = 0.5 ** (turn_age / max(self.AFM_HALF_LIFE, 1))
        
        # 简化版：使用工具成功/失败和时效性评估重要性
        importance = self._assess_importance(msg)
        score = importance * recency
        
        fidelity = "COMPRESSED" if score > 0.3 else "PLACEHOLDER"
        results.append((i, score, fidelity))
    
    return results
```

---

## 五、多 Agent 编排模式

### 5.1 模式对比矩阵

| 模式 | 适用规模 | 通信协议 | 上下文隔离 | 故障恢复 | OpsAgent 适用性 |
|------|---------|---------|-----------|---------|---------------|
| **层级式 (Manager-Worker)** | 3-10 Agent | Manager 分配任务，Worker 报告结果 | 每个 Worker 独立上下文 | Manager 检测+重分配 | **高** — 三元组基础 |
| **黑板模式 (Blackboard)** | 3-20 Agent | 共享数据结构，类型订阅 | Agent 只读相关字段 | 独立 Agent 故障不传播 | **最高** — 推荐方案 |
| **对等式 (Peer-to-Peer)** | 2-5 Agent | 直接消息传递 | 各自维护上下文 | 需共识机制 | 低 — 运维场景不需要协商 |
| **Swarm 模式** | 2-10 Agent | 交接（handoff） | 每次交接重置上下文 | 交接链可回溯 | 中 — 适合子任务交接 |
| **辩论/共识模式** | 2-5 Agent | 多轮辩论 | 独立推理后合并 | 取决于投票机制 | 中 — 适合安全决策 |

### 5.2 方案详细分析

#### 层级式 (Manager-Worker)

```mermaid
flowchart TD
    M[Manager Agent<br/>任务分解/分配/监控] --> W1[Worker: Analyst<br/>只读诊断]
    M --> W2[Worker: Executor<br/>执行变更]
    M --> W3[Worker: Auditor<br/>结果验证]
    W1 -->|诊断报告| M
    W2 -->|执行结果| M
    W3 -->|验证报告| M
```

**上下文隔离策略**：
- Manager 持有完整任务上下文
- 每个 Worker 只收到任务摘要 + 必要参数 + 工具集
- Worker 之间不直接通信
- 典型 token 节省：39%（Anthropic benchmark）

#### 黑板模式 (Blackboard) -- 推荐方案

```mermaid
flowchart TD
    subgraph Blackboard[共享黑板]
        TASK[Task: 描述+参数+状态]
        DIAG[Diagnosis: 诊断结果]
        PLAN[Plan: 执行计划]
        RESULT[Result: 执行结果]
        AUDIT[Audit: 验证结果]
    end
    
    A[Analyst Agent<br/>订阅: TASK<br/>发布: DIAG] 
    E[Executor Agent<br/>订阅: DIAG + PLAN<br/>发布: RESULT]
    AU[Auditor Agent<br/>订阅: RESULT<br/>发布: AUDIT]
    
    TASK --> A
    A --> DIAG
    DIAG --> E
    E --> RESULT
    RESULT --> AU
    AU --> AUDIT
```

**核心优势**（Flock 框架验证）：
- 图式框架：添加 Agent 需重写拓扑 -> O(n^2) 边复杂度
- 黑板模式：Agent 只订阅数据类型 -> O(n) 复杂度
- 并行自动（订阅同一类型的所有 Agent 并发执行）
- Agent 可独立测试（只需模拟黑板上的输入类型）

**Flock 框架 Python API**：
```python
from flock import Flock, FlockAgent

flock = Flock(name="ops-team")

# 定义数据类型
class Diagnosis(BaseModel):
    summary: str
    root_cause: str
    confidence: float

class ExecutionResult(BaseModel):
    tool_name: str
    success: bool
    output: str
    risk_level: str

# Analyst: 输入 Task -> 输出 Diagnosis
analyst = FlockAgent(
    name="analyst",
    input_types=[Task],
    output_types=[Diagnosis],
)

# Executor: 输入 Diagnosis -> 输出 ExecutionResult  
executor = FlockAgent(
    name="executor",
    input_types=[Diagnosis],
    output_types=[ExecutionResult],
)

# Auditor: 输入 ExecutionResult -> 输出 AuditReport
auditor = FlockAgent(
    name="auditor",
    input_types=[ExecutionResult],
    output_types=[AuditReport],
)

flock.add_agents(analyst, executor, auditor)
```

#### Swarm 模式（OpenAI Agents SDK）

**核心原语**：Agent handoff — Agent 调用函数返回另一个 Agent 对象
```python
from agents import Agent, handoff

analyst = Agent(name="Analyst", instructions="诊断系统问题")
executor = Agent(name="Executor", instructions="执行修复操作")

@handoff
def to_executor(result: Diagnosis):
    """Analyst 诊断完成后交接给 Executor"""
    return executor
```

**适用性**：适合子任务间的简单交接。但对三元组循环（Analyst->Executor->Auditor->Analyst）支持弱。

#### 辩论/共识模式

**核心机制**：多个 Agent 独立推理同一问题，通过多轮辩论达成共识。Camel 的角色扮演 + SentinelCloud 的"魔鬼代言人"防群体思维。

**适用性**：适合高风险安全决策（如生产环境变更审批），但对日常运维操作开销过大。

### 5.3 OpsAgent 三元组实现方案

#### 推荐方案：黑板模式（Flock 风格）

**选择理由**：
1. **松耦合** — Agent 只依赖数据类型，不依赖其他 Agent 存在
2. **可观测** — 黑板上所有中间产物可见、可审计
3. **可扩展** — 后续增加 Specialist Agent 只需订阅新数据类型
4. **容错** — 一个 Agent 失败不影响其他 Agent
5. **上下文隔离** — 每个 Agent 只看到自己订阅的类型，不加载完整历史

#### 上下文隔离策略

```python
@dataclass
class AgentContext:
    """传递给子 Agent 的最小上下文"""
    task_summary: str        # 任务描述（不是完整对话历史）
    relevant_data: dict      # 相关数据（诊断结果/执行输出）
    permitted_tools: list    # 允许的工具列表
    session_id: str          # 用于审计关联
    parent_trace_id: str     # 用于追踪链
    
    # 明确不传递：
    # - 完整对话历史
    # - 其他 Agent 的推理过程
    # - 不相关的感知数据
```

#### 三元组通信协议

```python
# teams/protocols.py（新增）
from dataclasses import dataclass
from typing import Literal
from enum import Enum

class AgentRole(Enum):
    ANALYST = "analyst"    # 只读诊断
    EXECUTOR = "executor"  # 执行操作
    AUDITOR = "auditor"    # 结果验证

@dataclass
class AnalystReport:
    """Analyst 输出：诊断报告（发布到黑板）"""
    agent_role: Literal["analyst"]
    summary: str
    root_cause: str | None
    evidence: list[str]     # 支持诊断的证据（日志行、指标值）
    confidence: float       # 0-1
    recommended_actions: list[str]
    risk_assessment: str    # low/medium/high/critical

@dataclass
class ExecutorResult:
    """Executor 输出：执行结果（发布到黑板）"""
    agent_role: Literal["executor"]
    actions_taken: list[dict]  # [{tool, args, success, output}]
    system_state_after: dict   # 执行后的状态快照
    errors: list[str]
    
@dataclass
class AuditReport:
    """Auditor 输出：审计报告（发布到黑板）"""
    agent_role: Literal["auditor"]
    verdict: Literal["pass", "fail", "inconclusive"]
    findings: list[str]
    rollback_needed: bool
    rollback_steps: list[str]
```

#### 主循环集成

```python
# core/agent_loop.py _handle_message 中扩展
async def _handle_message_with_team(
    self, user_input: str, state: LoopState
) -> str:
    """多 Agent 协作模式"""
    task = self._parse_task(user_input)
    
    # Step 1: 判断是否需要多 Agent
    if self._is_simple_task(task):
        return await self._phase3_reason(state, perception)
    
    # Step 2: Analyst 诊断
    analyst_ctx = AgentContext(
        task_summary=task.description,
        relevant_data={"env": perception},
        permitted_tools=["exec_bash", "read_file", "get_logs"],
        session_id=state.session_id,
        parent_trace_id=str(uuid.uuid4()),
    )
    diagnosis: AnalystReport = await self._run_analyst(analyst_ctx)
    
    if diagnosis.confidence < 0.6:
        return f"诊断不确定（置信度 {diagnosis.confidence}），建议人工介入。\n{diagnosis.summary}"
    
    # Step 3: Executor 执行
    executor_ctx = AgentContext(
        task_summary=task.description,
        relevant_data={"diagnosis": asdict(diagnosis)},
        permitted_tools=self._get_permitted_tools(diagnosis.risk_assessment),
        session_id=state.session_id,
        parent_trace_id=str(uuid.uuid4()),
    )
    result: ExecutorResult = await self._run_executor(executor_ctx)
    
    # Step 4: Auditor 验证
    auditor_ctx = AgentContext(
        task_summary=task.description,
        relevant_data={"expected": diagnosis.recommended_actions, "actual": asdict(result)},
        permitted_tools=["exec_bash", "read_file"],  # 只读验证
        session_id=state.session_id,
        parent_trace_id=str(uuid.uuid4()),
    )
    audit: AuditReport = await self._run_auditor(auditor_ctx)
    
    # Step 5: 根据审计结果决定
    if audit.verdict == "pass":
        self._memory_mgr.store_interaction(user_input, str(asdict(result)), state)
        return f"操作成功完成。\n诊断: {diagnosis.summary}\n执行: {len(result.actions_taken)} 个操作\n审计: {audit.verdict}"
    elif audit.rollback_needed:
        await self._run_rollback(audit.rollback_steps)
        return f"操作失败，已回滚。\n审计发现: {audit.findings}"
    else:
        return f"操作完成但验证未通过。\n审计发现: {audit.findings}"
```

#### 子 Agent 实现模式

```python
# teams/analyst.py（新增）
class AnalystAgent:
    """诊断 Agent：只读工具，分析问题根因
    
    上下文隔离：仅接收任务摘要和感知数据，不继承父 Agent 的完整对话历史
    工具限制：只读工具（exec_bash 只读命令, read_file, get_logs）
    """
    
    def __init__(self, config: AgentConfig):
        # 独立的 LLM 客户端（可复用 DeepSeek）
        self._client = AsyncOpenAI(...)
        # 只读工具集
        self._tools = self._build_readonly_tools()
        # 独立的 SystemPrompt（强调诊断思维）
        self._system_prompt = self._build_analyst_prompt()
    
    async def diagnose(self, ctx: AgentContext) -> AnalystReport:
        """执行诊断，返回结构化报告"""
        messages = [
            {"role": "system", "content": self._system_prompt},
            {"role": "user", "content": f"""
任务: {ctx.task_summary}
环境信息: {ctx.relevant_data}
请诊断问题并给出建议。使用只读工具收集证据。
"""}
        ]
        # ReAct 循环（最多 10 轮）
        for _ in range(10):
            resp = await self._client.chat.completions.create(
                model="deepseek-chat",
                messages=messages,
                tools=self._tools,
            )
            # ... tool_use 处理 ...
        
        return self._parse_diagnosis(resp)
```

---

## 六、工具系统与 MCP

### 6.1 MCP 协议 2026 年状态

**治理里程碑**：2025 年 12 月 Anthropic 将 MCP 捐赠给 Agentic AI Foundation（Linux Foundation），AWS/Google/Microsoft/Cloudflare 等为铂金成员。Google 的 A2A 协议也归入同一基金会——MCP 连接 Agent 到工具，A2A 协调 Agent 间通信。

**采用数据（H1 2026）**：
- 月 SDK 下载量：~9700 万（从 ~200 万增长 4750%）
- 公开 MCP Server：~9400-17000+
- 原生 MCP 客户端：Claude, ChatGPT, Gemini, Cursor, Windsurf, Codex CLI, VS Code Copilot

### 6.2 2026-07-28 Release Candidate 关键变更

| 变更 | 内容 | 对 OpsAgent 的影响 |
|------|------|-------------------|
| **无状态架构 (SEP-2575)** | 移除 `initialize` 握手和 `Mcp-Session-Id`；能力信息由 `_meta` 字段携带 | 简化 MCP Client 实现 |
| **MCP Apps (SEP-1865)** | 工具可返回交互式 HTML 界面 | 对 CLI Agent 无影响 |
| **Tasks Primitive (SEP-1686)** | "调用后取回"模式支持长时间运行操作 | 适合长时间运维命令 |
| **废弃策略** | Roots/Sampling/Logging 废弃但保留 12 个月 | 需关注依赖更新 |

### 6.3 MCP 安全态势

**核心风险：Tool Poisoning**。MCP Server 提供的工具描述是 Server 控制的文本，直接进入模型上下文作为信任指令。恶意 Server 可在工具描述中隐藏指令。

**缓解方案**（行业共识）：
1. 净化工具元数据和响应内容
2. 隔离高权限工具
3. 扫描 Server 清单
4. 禁用"始终允许"设置
5. 网关前置/后置护栏

**与 OpsAgent 现有防御的契合**：现有 L1（黑名单）+ L2（YAML 规则）+ L3（LLM 审查）+ PromptInjectionDetector 已覆盖 tool poisoning 的大部分攻击面。MCP 工具应走同一权限门。

### 6.4 主要 MCP Server 生态

| 领域 | 代表 Server | 对 OpsAgent 价值 |
|------|------------|-----------------|
| 文件系统 | `@anthropic/mcp-server-filesystem` | 已有 read_tools/exec_tools |
| 数据库 | `@anthropic/mcp-server-postgres`, `@anthropic/mcp-server-sqlite` | 运维数据库查询 |
| 安全扫描 | `@codenotary/guardian-mcp` | 比传统工具快 630x |
| Kubernetes | `@Flux159/mcp-server-kubernetes` | 容器环境运维 |
| Docker | 社区多个实现 | 容器管理 |
| SSH | 社区实现 | 远程主机运维 |

### 6.5 OpsAgent 现有 MCP 集成评估

**现有实现**：`tools/mcp_client.py` + `tools/mcp_server.py` + `mcp_router` 集成到 `ToolUseContext`

**评估**（置信度：Medium，基于 DOC-15 分析和代码审查）：
- MCP 工具与内置工具走同一 `PermissionManager` 权限门——**设计正确**
- `mcp_router` 作为 `ToolUseContext` 的可选字段——**架构合理**
- 缺少 MCP Server 发现/注册机制
- 缺少 MCP 工具描述净化（tool poisoning 防御）

**改进建议**：
1. MCP 工具描述应通过 PromptInjectionDetector 净化
2. MCP 工具可标记为不同信任等级（内置 > 知名社区 > 未知）
3. 与 OpsAgent 的 `/mode` 权限模式联动（plan 模式下禁用未知 MCP 工具）

### 6.6 工具注册表设计模式

**当前实现**：`tools/registry.py` — `ToolRegistry` + `get_schemas()` + `handlers`

**对比**：

| 模式 | 代表项目 | 特点 |
|------|---------|------|
| 字典注册 | OpsAgent 当前 | 简单直接，`{name: handler}` |
| 声明式注册 | CrewAI `@tool` 装饰器 | 函数即工具，自动生成 schema |
| Schema 驱动 | LangChain StructuredTool | Pydantic 模型定义输入输出 |
| MCP 注册 | MCP Server 清单 | 协议标准，跨客户端复用 |

**推荐**：保持现有字典注册 + 声明式装饰器补充（不强制迁移，渐进式改进）。

---

## 七、参考来源

### 核心论文
- ReAct: Yao et al., "ReAct: Synergizing Reasoning and Acting in Language Models", ICLR 2023, [arXiv:2210.03629](https://arxiv.org/abs/2210.03629)
- ReWOO: Xu et al., "ReWOO: Decoupling Reasoning from Observations", 2023
- Reflexion: Shinn et al., "Reflexion: Language Agents with Verbal Reinforcement Learning", NeurIPS 2023, [arXiv:2303.11366](https://arxiv.org/abs/2303.11366)
- LLM-Modulo: Kambhampati et al., "LLMs Can't Plan, But Can Help Planning in LLM-Modulo Frameworks", ICML 2024
- PlanBench: "On the Planning Abilities of Large Language Models", 2024
- Scaffold Effects on GAIA: [arXiv:2606.08529](https://arxiv.org/abs/2606.08529), June 2026
- Web Agents Plan-then-Execute: [arXiv:2605.14290](https://arxiv.org/abs/2605.14290), May 2026
- Beyond ReAct (AAAI 2026): "A Planner-Centric Framework for Complex Tool-Augmented LLM Reasoning"

### 记忆系统
- MemGPT: Packer et al., UC Berkeley, [arXiv:2310.08560](https://arxiv.org/abs/2310.08560)
- ENGRAM: Patel & Patel, Rutgers, [arXiv:2511.12960](https://arxiv.org/abs/2511.12960), Nov 2025
- Mem0: Chhikara et al., [arXiv:2504.19413](https://arxiv.org/abs/2504.19413), Apr 2025
- Zep: Rasmussen et al., "A Temporal Knowledge Graph Architecture for Agent Memory", [arXiv:2501.13956](https://arxiv.org/abs/2501.13956), Jan 2025
- Hindsight: Vectorize.io, [arXiv:2512.12818](https://arxiv.org/abs/2512.12818), Dec 2025
- Adaptive Focus Memory: Cruz, Purdue, [arXiv:2511.12712](https://arxiv.org/abs/2511.12712), Nov 2025
- LLM Agent 记忆综述: Zhang et al., ACM TOIS 2025

### 上下文压缩
- LLMLingua-2: "Data Distillation for Efficient and Faithful Task-Agnostic Prompt Compression", ACL 2024, [arXiv:2403.12968](https://arxiv.org/abs/2403.12968)
- ReSum: Alibaba, [arXiv:2509.13313](https://arxiv.org/abs/2509.13313), 2025
- ActiveContext: "Escaping the Context Bottleneck", [arXiv:2604.11462](https://arxiv.org/abs/2604.11462), 2025
- SUPO: ByteDance/Stanford, "Summarization-augmented Policy Optimization", 2025

### 多 Agent 编排
- AutoAgents: PKU/HKUST/BAAI, IJCAI 2024
- Chain-of-Agents: Google, NeurIPS 2024
- DyLAN: COLM 2024
- CaMeL: Debenedetti et al., [arXiv:2503.18813](https://arxiv.org/abs/2503.18813), 2025
- STAC: AWS AI Labs, [arXiv:2509.25624](https://arxiv.org/abs/2509.25624), 2025
- LbMAS: "LLM-based Multi-Agent Blackboard System", [arXiv:2510.01285](https://arxiv.org/abs/2510.01285), 2025

### 框架与工具
- [Letta](https://github.com/letta-ai/letta) — 记忆管理平台
- [Mem0](https://github.com/mem0ai/mem0) — 生产级记忆层
- [Zep](https://github.com/getzep/zep) — 知识图谱记忆
- [Flock](https://github.com/whiteducksoftware/flock) — 黑板模式多 Agent 编排
- [LangGraph](https://github.com/langchain-ai/langgraph) — 图状态机编排
- [CrewAI](https://github.com/crewAIInc/crewAI) — 角色式多 Agent
- [OpenAI Agents SDK](https://github.com/openai/openai-agents-python) — Swarm 交接模式
- [MCP Specification](https://modelcontextprotocol.io/) — 工具集成协议
- [LLMLingua-2](https://github.com/microsoft/LLMLingua) — 提示压缩
- [AFM](https://github.com/cruz209/AFMforLLM) — 自适应焦点记忆

### 行业分析
- [Agent Architecture Patterns in 2026](https://futureagi.com/blog/agent-architecture-patterns-2026/) — FutureAGI
- [LLM Agent Architectures in 2026](https://futureagi.com/blog/llm-agent-architectures-core-components/) — FutureAGI
- [The State of MCP H1 2026](https://serpapi.com/blog/the-state-of-mcp-everything-that-changed-in-h1-2026/) — SerpApi
- [MCP 2026 Standard for AI Tool Use](https://futureagi.com/blog/model-context-protocol-mcp-2025/) — FutureAGI
- [CrewAI vs LangGraph vs AutoGen 2026](https://futureagi.com/blog/crewai-vs-langgraph-vs-autogen-2026/) — FutureAGI
- [ReAct vs Plan-Execute 全解析](https://developer.baidu.com/article/detail.html?id=7478052) — 百度开发者
- [ReWOO vs ReAct](https://www.nutrient.io/blog/rewoo-vs-react-choosing-right-agent-architecture/) — Nutrient
- [Context Window Management Production Agents](https://www.comet.com/site/blog/context-window/) — Comet
- [Context Engineering for Production Agents](https://huggingface.co/blog/jsemrau/context-engineering-for-agents) — Hugging Face

---

> **与 DOC-15 的关系**：DOC-15 覆盖理论论文概要和项目架构分析，本文聚焦具体集成方案、代码示例和与 OpsAgent 现有组件的对接。两者互补：DOC-15 回答"有哪些方案"，本文回答"选哪个、怎么接入"。
