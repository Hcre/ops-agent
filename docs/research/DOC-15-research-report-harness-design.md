# AI Agent Harness 基础设施调研报告

> 调研日期：2026-05-24
> 覆盖范围：学术论文 30+ 篇、GitHub 高星项目 30+ 个、同类运维/安全 Agent 项目 29+ 个
> 调研目标：为 OpsAgent 的 harness 设施设计提供可信参考资料

---

## 目录

1. [核心学术论文速览](#1-核心学术论文速览)
2. [高星 GitHub 项目架构分析](#2-高星-github-项目架构分析)
3. [同类运维/安全 Agent 项目](#3-同类运维安全-agent-项目)
4. [Claude Agent SDK 深度分析](#4-claude-agent-sdk-深度分析)
5. [Harness 各组件设计模式](#5-harness-各组件设计模式)
6. [OpsAgent 当前状态与差距分析](#6-opsagent-当前状态与差距分析)
7. [优先级建议](#7-优先级建议)

---

## 1. 核心学术论文速览

### 1.1 Agent 架构基础

| 论文 | 年份/会议 | 核心洞见 | 与 OpsAgent 关联 |
|------|----------|---------|-----------------|
| **CoALA** (Sumers et al.) | 2024, TMLR | 认知科学启发的统一 Agent 架构：模块化记忆 + 结构化动作空间 + 泛化决策过程。奠基性论文。 | 整个架构设计的理论框架 |
| **ReAct** (Yao et al.) | 2023, ICLR | Thought→Action→Observation 交替循环。建立了 Agent Loop 标准范式。 | `agent_loop.py` 的核心范式 |
| **Reflexion** (Shinn et al.) | 2023, NeurIPS | 语言反馈驱动的自我改进——Agent 反思失败经验存入情节记忆。HumanEval 91% pass@1。 | 错误恢复模块的理论基础 |
| **Building Effective Agents** (Anthropic) | 2024 | "简洁优先"：区分 Workflow 与 Agent，提出 5 种工作流模式。SWE-Bench 49%。 | 架构决策的指导原则 |
| **LLM-Modulo** (Kambhampati et al.) | 2024, ICML | LLM **不能自主规划**，但可作为通用知识源在外部验证器框架中工作。GPT-4 提升 4.6x。 | 验证了安全层（L3 LLM 审查）的必要性 |

### 1.2 记忆系统

| 论文 | 核心洞见 |
|------|---------|
| **MemGPT** (Packer et al., UC Berkeley) | OS 虚拟内存类比：上下文窗口=RAM，持久化存储=硬盘。Agent 自主决定数据换入/驱出/摘要。LoCoMo 74%准确率。已商业化为 **Letta**。 |
| **ENGRAM** (2025) | 三种类型化记忆（情节/语义/程序性）+ 统一路由器。仅用 1% token 超过全量上下文 15 分。**主张：谨慎的类型化 + 简单检索 > 复杂架构。** |
| **Mem0** (2025) | 生产级记忆中心。LLM 驱动事实提取→ADD/UPDATE/DELETE/NOOP。记忆图变体支持有向标记图。91% 延迟降低，90%+ token 节省。 |
| **LLM Agent 记忆机制综述** (Zhang et al., ACM TOIS 2025) | 首个专门综述。三维度分类：来源（单次试验内/跨试验/外部知识）× 形式（文本/参数）× 操作（写入/管理/读取）。 |
| **Hindsight** (2025) | 四个逻辑网络：世界事实+Agent 经历+实体摘要+演化信念。LongMemEval 91.4%。 |

### 1.3 上下文管理

| 论文 | 核心洞见 |
|------|---------|
| **LLMLingua** (Li et al., 剑桥 2024) | 提示压缩全面综述。硬方法（token 过滤/改写）vs 软方法（学习向量表示）。LLMLingua-2 用 BERT 级分类器实现 3-6x 加速。 |
| **Chain-of-Agents** (Google, NeurIPS 2024) | 多 Agent 协作处理长上下文。Worker Agent 顺序处理片段，Manager Agent 综合。O(n²)→O(n*k)。400K+ token 时性能增益 ~100%。 |
| **ReSum** (阿里通义, 2025) | 定期调用总结工具将 ReAct 历史压缩为结构化推理状态。训练无关方式提升 4.5%，GRPO 训练后提升 8.2%。 |
| **Adaptive Focus Memory** (2025) | 三档保真度（FULL/COMPRESSED/PLACEHOLDER），66% token 减少同时保留安全关键事实。 |
| **Factory AI 评测** (36,000+ 生产消息) | 结构化摘要得分 3.70/5.0，优于 OpenAI compact(3.35) 和 Anthropic SDK(3.44)。**结构强制保存**是核心结论。 |

### 1.4 多 Agent 协作

| 论文 | 核心洞见 |
|------|---------|
| **AutoAgents** (北大/港科大/BAAI, IJCAI 2024) | 动态生成 Agent 团队。Drafting Stage（三个观察者 Agent 迭代设计团队）→ Execution Stage（Action Observer 管理分配）。无需人工预定义 Agent。 |
| **DyLAN** (COLM 2024) | Agent Importance Score 无监督评估每个 Agent 贡献度。自动选择最佳团队。MMLU 提升 25%。 |
| **AgentOrchestra** | 两级 conductor-specialist。闭圈错误恢复（插入修复子目标）。GAIA 82.42%，但成本 ~$292/任务。 |
| **Agent Transformer 抽象** (Xu, 2025) | 策略核心+记忆+工具+验证器+环境循环。多 Agent 协调 5 维度框架。覆盖 329 篇论文的综述。 |

### 1.5 安全与权限

| 论文 | 核心洞见 |
|------|---------|
| **CaMeL** (Debenedetti et al., 2025) | **双 LLM 架构**：Privileged LLM（规划）+ Quarantined LLM（处理不受信任数据，无工具能力）。67% 任务以**可证明安全性**解决。 |
| **STAC** (AWS AI Labs, 2025) | 新威胁向量：无害工具链串联造成累积危害。对 GPT-4.1/Llama/Qwen 攻击成功率 >90%。**全序列审查**防御降低 ASR 28.8%。 |
| **AgentDojo** (NeurIPS 2024) | 首个动态 Agent 安全基准。作为 CaMeL、IPIGuard 的评估标准。 |
| **OpenPort Protocol** (2025) | 10 条安全不变量：默认拒绝授权/授权依赖发现/草稿优先写入/幂等键/签名能力令牌/审计日志。 |
| **TBAC with LLM Judge** (Fleming et al., 2025) | LLM 作为风险感知判断者：综合风险评分 + 模型不确定性。高风险 OR 高不确定性→升级人工审批。 |
| **NVIDIA AI Red Team** (Black Hat 2025) | 展示了通过 GitHub issues 对编程 Agent 实施间接提示注入的实际攻击。缓解：禁用自动运行、命令白名单、隔离 VM。 |

---

## 2. 高星 GitHub 项目架构分析

### 2.1 项目概览表

| 项目 | 星标 | 核心架构 | 亮点 | OpsAgent 可借鉴 |
|------|------|---------|------|----------------|
| **AutoGPT** | ~176K | ReAct 循环 + 混合记忆(向量DB+SQLite) + 插件系统 | v2 架构：分离 app/library 代码，支持多 Agent | 记忆分类、工具注册表 |
| **LangGraph** | ~31K | 图状态机 + 检查点 + 中断/恢复 | 生产级状态管理、时间旅行调试、人机协同 | Agent Loop 持久化、中断模式 |
| **CrewAI** | ~51K | 角色协同(Role/Goal/Backstory) + Crews + Flows | 最快原型速度(1小时)，YAML 友好 | 多 Agent 角色定义 |
| **Letta/MemGPT** | ~22K | OS 虚拟内存类比 + 三层记忆(Core/Recall/Archival) | **Agent 自主决定记住什么/何时删除**；Context Repositories(Git-based 文件系统记忆) | 记忆系统的黄金标准 |
| **OpenHands** | ~72K | CodeAct 动作空间 + 事件溯源(Event Stream) + 可选沙箱 | 附录式不可变事件日志、确定性重放；SWE-Bench 72% | 事件溯源模式、沙箱可选化 |
| **Smolagents** | ~26K | Code-First 设计(~1000行核心) | **代码执行比 JSON 工具调用效率高 ~30%** | 工具执行范式参考 |
| **Agno** | ~40K | 无状态 Agent/Team/Workflow + AgentOS | ~2-3us 初始化(~LangGraph 的 10000x)，~3.75KB 内存/Agent | 轻量化设计思路 |
| **Dify** | ~112K | Python/Flask + Next.js + 可视化画布 | 完整 LLMOps 平台，100+ 模型支持 | 可视化工作流思路 |
| **Camel** | ~30K | 角色扮演(Inception Prompting) + OWL 优化劳动力学习 | Agent 像真人团队一样辩论，减少幻觉。GAIA 58.18(#1 开源) | 多 Agent 辩论机制 |
| **MetaGPT** | ~67K | SOP 驱动 + 软件公司层次结构 | 一键生成完整项目输出(PRD/API文档/代码/部署文档) | 层次化 Agent 结构 |
| **Aider** | ~30K | 深度 Git 集成 + map-reduce 文件编辑 | 仓库地图让 LLM 理解代码结构而不加载所有文件 | 上下文管理技巧 |
| **Claude Agent SDK** | ~2K+ | 流式查询循环 + Hook + MCP + Skills | 权限钩子、自动压缩、子 Agent 隔离上下文 | Hook 系统设计、压缩触发机制 |

### 2.2 关键架构模式总结

| 模式 | 代表项目 | 说明 |
|------|---------|------|
| **ReAct 循环** | AutoGPT, LangGraph, Smolagents | 推理-行动-观察循环，事实标准 |
| **图/FSM 执行** | LangGraph, n8n, ChatDev | 将工作流建模为有向图，条件分支 |
| **角色式多 Agent** | CrewAI, MetaGPT, ChatDev | Agent 分配角色(CEO/工程师)，定义通信流 |
| **自编辑记忆** | Letta | Agent 决定记住什么、放在哪、何时删除 |
| **事件溯源** | OpenHands | 附录不可变事件日志，确定性重放和恢复 |
| **Code-First 执行** | Smolagents, OpenHands | LLM 生成代码执行而非 JSON 工具调用(~30% 更高效) |
| **可选沙箱** | OpenHands, Smolagents | 默认进程内，可选 Docker/E2B 隔离 |
| **权限钩子** | Claude Agent SDK | PreToolUse/PostToolUse 在工具边界拦截 |

---

## 3. 同类运维/安全 Agent 项目

### 3.1 运维 Agent 项目

| 项目 | 关键设计 |
|------|---------|
| **ClaudeOps** | Claude Code 作为自主系统管理员；Markdown 日志作为"记忆"；SSH+Git 集成；已在生产环境运行 |
| **OpenSRE** (Tracer Cloud) | 60+ 系统集成；结构化事件调查+关联根因分析；Runbook 感知推理；完整 LLM 灵活性 |
| **OpenDerisk** (蚂蚁集团) | 工业级多 Agent SRE 框架；3000+ 日活用户生产环境运行；MCP 基于的 Agent 协作 |
| **SentinelCloud** | 5 Agent 闭环(观察→诊断→辩论→决策→行动→验证→学习)；"魔鬼代言人"防群体思维；**爆炸半径门控** |
| **Siclaw** | 开源只读 AI SRE Agent；**刻意设计为只读**；MCP 可扩展；4 阶段工作流 |
| **LinOps** | AI 驱动 Linux 运维；安全 Runbook 执行；**执行前拒绝危险命令** |
| **Kagent/HolmesGPT/K8sGPT** | Kubernetes 自主故障排查；迭代式 AIOps 调查；只读诊断模式 |

### 3.2 安全 Agent 项目

| 项目 | 关键设计 |
|------|---------|
| **Argusee** (DARKNAVY) | 多 Agent 模拟人类审计团队(Manager/Auditor/Checker)；发现 CVE-2025-37891；META CyberSecEval2 检出率 **100%** |
| **ImmuneSOC** | 并行 LLM 分析；Docker-in-Docker 隔离沙箱；基于共识的决策+置信度评分 |
| **AIcyberShield** | 6 个专用 Agent(策略师/审查员/执行员/错误处理员/监控员/报告员)；自主运行 Kali 工具 |
| **RAVN** | eBPF 技术+AI 的运行时安全 Agent；<10ms 推理时间 |
| **Codenotary Guardian** | MCP 基于的安全扫描；比传统工具快 **630 倍**；自主自愈 |

### 3.3 安全执行框架（与 OpsAgent 最直接相关）

| 项目 | 核心机制 | OpsAgent 对标 |
|------|---------|-------------|
| **agentsh** | FUSE+seccomp 内核级执行；allow/deny/approve/redirect；SHA-256 防篡改审计链；工作区检查点+回滚 | 权限模型+审计+回滚 |
| **nono** | Landlock+seccomp 内核隔离；基于能力的白名单；Sidecar 代理注入凭证(API 密钥从不进入 Agent 进程) | 隔离沙箱+凭证保护 |
| **Ithilien** | Docker 封装+可配置护栏；SHA-256+Ed25519 防篡改完整性；**手机端扫码远程审批** | 命令封装+审计完整性 |
| **AgentGuard** | 四层防御(文件系统 Jail/网络代理/PATH Shim/策略引擎)；交互式 TUI + 无头模式 | 多层防御架构 |
| **Locki** | Incus 容器完整 OS 隔离；基于 Git 的回滚；Agent 无法修改主分支 | 隔离+回滚 |
| **学术：事务性工具调用** | ACID 事务：快照→执行→提交或回滚；高危命令拦截率 100%，回滚成功率 100%；开销 ~14.5% | rollback/ 模块设计 |

### 3.4 新兴行业共识

1. **MCP 正在成为 Agent 工具集成的事实标准** —— SUSE、Codenotary、OpenDerisk、Siclaw、SailPoint 均已采用
2. **"默认拒绝 + 显式白名单"是所有安全框架的共识**
3. **"先只读，后逐步开放"是建立信任的常见策略**
4. **事务性执行（ACID 风格快照/回滚）从学术走向实用**
5. **内核级执行**（Landlock、seccomp、FUSE）正在兴起

---

## 4. Claude Agent SDK 深度分析

### 4.1 架构真相

**Python SDK 不是原生实现**——它生成 `@anthropic-ai/claude-agent-sdk` npm 包作为子进程，通过 JSON+换行分隔的 stdio 通信。所有核心逻辑（Agent 循环、工具执行、提示词处理、上下文压缩）位于该 npm 包内部，**闭源**但商业许可。

### 4.2 关键特性

| 特性 | 状态 | 说明 |
|------|------|------|
| Agent Loop | 内置 | 收集上下文→执行操作→验证结果→迭代。`query()` 内完全自动化 |
| Hooks | 18 个事件 | PreToolUse/PostToolUse/Stop/SessionStart/PreCompact/SubagentStart 等 |
| 权限系统 | 5 步顺序评估 | Hooks→Deny规则→权限模式→Allow规则→canUseTool回调 |
| 上下文压缩 | 自动触发 | ~95% 窗口占用时触发；PreCompact 钩子**无法影响压缩内容**(已知限制) |
| 子 Agent | 隔离上下文 | 每个子 Agent 独立上下文窗口(200K tokens)；不继承父 Agent 的对话历史 |
| 会话持久化 | JSONL 文件 | `~/.claude/projects/{cwd}/{session-id}.jsonl`；支持 SessionStore 接口镜像到外部 |
| 模型支持 | **仅 Claude** | 无法使用 DeepSeek/OpenAI 等第三方模型 |

### 4.3 已知限制与陷阱

1. **子进程式 Python SDK**：内存占用高，`is_ready()` 无法检测挂起/僵尸状态
2. **无生产级基础设施**：无持久状态、无断路器、无成本上限、无可观察性——这些都需要自己构建
3. **压缩内容无法控制**：PreCompact 钩子纯粹用于副作用，无法影响摘要内容
4. **会话不可跨版本移植**：跨 SDK 版本恢复会话会中断
5. **子 Agent 权限继承风险**：父级使用 `bypassPermissions` 时，所有子 Agent 继承且无法覆盖
6. **供应商锁定**：仅支持 Claude 模型；2026-06-15 定价变更使部分用户成本增加 ~10x
7. **面向编码优化**：默认行为和工具集针对文件编辑优化，非基础设施管理

### 4.4 对 OpsAgent 的结论

**Claude Agent SDK 不适合作为 OpsAgent 的基础框架**。核心原因：
- 模型锁定（仅 Claude vs OpsAgent 用 DeepSeek）
- 安全模型冲突（四档开关 vs OpsAgent 的三层防御）
- Loop 不可插入（无法在中间埋安全检查和审计埋点）

**但可以从中"抄作业"**：
- Hook 生命周期设计（参考其 18 个 hook 事件的设计）
- 上下文压缩触发机制（~95% 窗口触发 + 结构化摘要）
- 子 Agent 上下文隔离模式
- 权限评估的 5 步顺序

---

## 5. Harness 各组件设计模式

### 5.1 Agent Loop 编排器

**行业最佳实践：三层分离**
1. **Decision Policy**（LLM + Prompts）——决定下一步做什么
2. **State Machine / Workflow Engine**——跟踪当前状态、管控允许的转换
3. **Tooling Layer**——在现实世界中执行操作

**关键原则：LLM 是确定性外壳内的决策组件，不是外壳本身。**

**OpsAgent 现状**：`LoopState` + `TRANSITIONS` 已经是轻量级外部化状态机，5 阶段管道设计良好。

**差距**：
- 缺少检查点持久化（崩溃=丢失会话状态）
- 缺少外部中断能力（REPL 循环是单体 `while True`）
- 缺少结构化错误状态（错误是字符串或异常）
- HITL 是同步阻塞的（LangGraph 的异步 `interrupt()`+`Command(resume=...)` 更好）

### 5.2 记忆系统

**行业最佳实践：多层记忆分类法**

| 记忆类型 | 认知类比 | 实现方式 |
|---------|---------|---------|
| Working Memory | 短期记忆 | 会话内消息缓冲区 |
| Episodic Memory | 事件记忆 | 叙事性摘要、时间戳事件存储 |
| Semantic Memory | 事实知识 | 知识图谱、向量数据库 |
| Procedural Memory | 技能/how-to | SKILL.md 文件、工具定义 |
| Sensory/Context | 情境感知 | OS 感知快照（磁盘/进程/网络） |

**关键设计决策**：
- Letta 的"Agent 自主管理记忆"架构是黄金标准
- ENGRAM 的核心结论：**谨慎的类型化 + 简单检索 > 复杂架构**
- 检索策略：混合评分 = α×时效性 + β×相关性 + γ×重要性

**OpsAgent 现状**：`ContextCompressor` 已实现情节记忆基础（digest + archive summary），`PerceptionAggregator` 提供感知记忆。

**差距**：
- 无语义记忆（历史任务结果未索引）
- 无重要性评分（仅二元安全检查）
- 技能未动态加载到工作记忆
- 跨会话连续性手动（session_digest 未被自动加载）

### 5.3 任务/Job 管理

**行业最佳实践：DAG 式任务分解**
- 将自然语言请求转换为有向无环图，节点=子任务，边=数据依赖
- 拓扑排序决定执行顺序；独立分支并行执行
- 任务状态机：pending→running→awaiting_approval→completed；含 retry 和 cancelled

**参考实现**：Agent-S（Manager-Worker + LLM 规划管道 NL→DAG→拓扑排序行动队列）、LangGraph Send API（动态 fan-out 并行执行）

**OpsAgent 现状**：6 态 FSM + `blocked_by` 依赖跟踪设计良好，但未集成到 Agent Loop（`active_task_id` 未被设置）。

**差距**：
- 无 LLM 驱动的任务分解
- 多个独立工具调用串行执行
- 无后台 cron 调度
- 任务进度不可见

### 5.4 多 Agent 协作

**行业最佳实践：层级编排（Captain-Worker）**
- 中央规划者分解任务，动态组建专业 Worker 团队
- **+21.94% 平均改善**（vs 扁平/单体 Agent）
- 子 Agent 生成策略：何时生成(任务复杂度超单 Agent 能力)、多少(2-3 开始)、上下文传递(最小必要)、深度限制(3 级上限)

**OpsAgent 现状**：teams/ 目录为空，`subagent_depth` 字段存在但未使用。

**建议**：
- 从 Analyst/Executor/Auditor 三元组开始
- 上下文隔离：仅传递任务摘要，不传递完整对话历史
- **不要实现**：联邦/VCV 路由、动态团队组装、共识机制（对单机 Linux Ops Agent 过度设计）

### 5.5 上下文压缩

**行业最佳实践：多保真度记忆（Adaptive Focus Memory）**
- 每条消息分配三档保真度：FULL（保留）、COMPRESSED（结构化摘要）、PLACEHOLDER（占位符）
- 66% token 减少，同时保留安全关键事实
- Factory AI 的 36,000+ 生产消息评测：**结构化摘要得分最高(3.70/5.0)**

**关键洞察：结构强制保存。** 显式分段（意图/文件修改/决策/下一步）防止关键细节消失。

**OpsAgent 现状**：三级压缩(L1a/L1b/L2)已经是生产质量。L2 的 150K 阈值对 128K 上下文模型来说为时已晚。

**差距**：
- 应前摄触发（75% 窗口占用 ~96K）
- 重要性感知压缩（安全信号×10 + 工具成功×5 + 时效性×1）
- 工具执行期间的大输出应在进入历史前立即摘要
- 上次压缩摘要应在下次压缩时重新注入

### 5.6 权限与安全

**行业最佳实践：意图绑定授权 + 不确定性感知**
- 传统 IAM 假设确定性客户端；Agent 产生**概率性权限解释**
- TBAC with LLM Judge：综合风险评分 + 模型不确定性评分
- OpenPort Protocol 的 10 条安全不变量
- CaMeL 的双 LLM 架构（特权 LLM 规划，隔离 LLM 处理不可信数据）

**OpsAgent 现状**：三层防御(L1 黑名单/L2 YAML 规则/L3 LLM 审查)+ PermissionManager 决策矩阵 + PrivilegeBroker sudo 隔离。**已经是业界最强实现之一。**

**改进方向**：
- L3 增加模型不确定性评分
- 执行前影响哈希（高危命令前后文件系统状态对比）
- 策略版本化
- "草稿优先写入"显式化

### 5.7 沙箱与执行环境

**隔离谱系**：
```
gVisor(syscall代理) → Kata Containers(轻量VM) → Full VM
   更快启动              均衡安全性             最强隔离
```

**OpsAgent 现状**：sudo 基于的 PrivilegeBroker + 三个隔离账户，**轻量且有效**。

**差距**：
- 缺少资源限制（CPU/内存/超时）
- 缺少文件系统隔离（高危命令应考虑 overlay 或 chroot/unshare）
- 网络出口无限制
- 生成脚本执行前缺少静态分析

### 5.8 审计与可观测性

**行业最佳实践：Wide Events 作为基础数据模型**
- 每个 Agent 动作发出单个任意宽度的结构化事件（50-200+ 字段）
- 从中派生指标/日志/追踪，而非分别存储
- OpenTelemetry GenAI 语义约定标准化

**典型 Agent Wide Event**：trace_id, session_id, event_type, tool_name, risk_level, permission_decision, input_tokens, output_tokens, elapsed_ms, exit_code, op_id

**OpsAgent 现状**：Hook 基于的审计日志结构良好，ToolResult 携带结构化元数据。

**差距**：
- 应转为结构化 JSONL（每行一致 schema）
- 缺少追踪 ID（每个请求→trace_id，每个工具调用→parent_trace_id）
- 状态转换未记录
- 无 token 成本追踪
- 对单机 Agent 来说，完整 OpenTelemetry 过度设计

### 5.9 其他组件

**技能/插件系统**：渐进式公开——仅加载当前任务相关的工具/提示词/指令。Anthropic Skills 框架（开源）是参考标准。

**模型路由**：三级模型选择（Fast/Routine、Reasoning/Complex、Small/Summarization）。当前 L3 已分离安全审查模型，是正确的模式。

**配置管理**：需要运行时可安全更改 vs 需重启的配置分离。配置版本化与审计日志关联。

**速率限制**：当前未实现。生产环境需 LLM API 调用速率限制（会话级）和工具执行速率限制（会话级）。

---

## 6. OpsAgent 当前状态与差距分析

### 6.1 已有优势（保持并深化）

| 模块 | 状态 | 行业对标 |
|------|------|---------|
| 三层安全防御(L1/L2/L3) | ✅ 行业领先 | 与 CaMeL 双 LLM + STAC 全序列审查理念一致 |
| sudo 基于的 PrivilegeBroker | ✅ 巧妙设计 | 在单机场景优于 Docker 方案 |
| 三级上下文压缩 | ✅ 生产质量 | Claude Code 同级设计 |
| Hook 系统架构 | ✅ 设计良好 | Claude Agent SDK 同级 |
| 5 阶段管道 | ✅ 结构清晰 | 超越多数开源项目 |
| 感知层(磁盘/进程/网络/日志) | ✅ 差异化优势 | 无直接对标，独特的运维感知能力 |

### 6.2 关键差距（按严重程度）

| 差距 | 严重程度 | 影响 |
|------|---------|------|
| **审计日志未接入** | 🔴 致命 | 全部演示场景跑不通完整链路 |
| **TaskManager 未接入** | 🔴 致命 | 无任务状态跟踪，演示单薄 |
| **Hook 双轨制** | 🔴 高 | 维护成本翻倍，存在不一致风险 |
| **L2 压缩 bug** | 🔴 高 | 长会话必崩 |
| **LoopState 无持久化** | 🟡 中 | 崩溃丢失状态，无法暂停/恢复 |
| **无语义记忆** | 🟡 中 | 无法从历史任务中学习 |
| **快照回滚未开始** | 🟡 中 | 安全闭环缺最后一环 |
| **多 Agent 未开始** | 🟢 低 | 可裁剪 |
| **测试几乎为零** | 🟡 中 | 竞赛前必须补 |

---

## 7. 优先级建议

### Tier 1 — 立即（演示必备，阻塞完整链路）

1. **接入审计日志** — 将 `managers/audit_logger.py` 接入 `agent_loop.py`，采用结构化 JSONL 格式，每条含 trace_id/session_id/event_type/risk_level/permission_decision/op_id
2. **接入 TaskManager** — 设置 `LoopState.active_task_id`，在 Phase 2/3/4 埋点任务状态转换
3. **修复 L2 压缩 bug** — 确保 `on_message_added` 存在，或改为等效触发机制
4. **解决 Hook 双轨制** — 二选一：删除 hooks/ 用内联，或将内联安全检查迁移到 hooks

### Tier 2 — 下一步（演示增强，提升完整度）

5. **LoopState 检查点持久化** — SQLite 备份，崩溃后恢复
6. **快照回滚基础实现** — 参考学术"事务性工具调用"论文（ACID 风格）
7. **JSONL 结构化审计** — 统一 schema，支持 `jq` 查询
8. **资源限制** — 命令执行超时、内存限制

### Tier 3 — 后续规划（非演示必需但架构增强）

9. **语义记忆** — sqlite-vec 或 Chroma 轻量嵌入存储
10. **Analyst/Executor/Auditor 三元组** — 多 Agent 协作
11. **LLM 驱动任务分解** — DAG 式子任务规划
12. **动态技能加载** — 基于任务上下文匹配 SKILL.md

### Tier 4 — 评估必要性

13. **容器级沙箱** — 仅在需要跨机器部署时
14. **OpenTelemetry** — 对单机 Agent 过度设计
15. **完整 LangGraph 迁移** — 当前 LoopState+TRANSITIONS 足够

---

## 参考来源

### 学术论文
- CoALA: [TMLR 2024](https://www.researchwithnj.com/en/publications/cognitive-architectures-for-language-agents/)
- ReAct: [arXiv:2210.03629](https://arxiv.org/abs/2210.03629)
- Reflexion: [arXiv:2303.11366](https://arxiv.org/abs/2303.11366)
- MemGPT: [arXiv:2310.08560](https://arxiv.org/abs/2310.08560)
- CaMeL: [arXiv:2503.18813](https://arxiv.org/abs/2503.18813)
- STAC: [arXiv:2509.25624](https://arxiv.org/html/2509.25624v1)
- ENGRAM: [arXiv:2511.12960](https://arxiv.org/html/2511.12960v1)
- Mem0: [arXiv:2504.19413](https://arxiv.org/abs/2504.19413)
- ReSum: [arXiv:2509.13313](https://arxiv.org/abs/2509.13313)
- Adaptive Focus Memory: [arXiv:2511.12712](https://arxiv.org/html/2511.12712v1)
- Hindsight: [arXiv:2512.12818](https://arxiv.org/abs/2512.12818v1)
- AgentOrchestra / AutoAgents / DyLAN / LLM-Modulo / Tree of Thoughts / Graph of Thoughts

### 关键 GitHub 项目
- [Letta](https://github.com/letta-ai/letta) — 记忆管理黄金标准
- [OpenHands](https://github.com/All-Hands-AI/OpenHands) — 事件溯源模式
- [LangGraph](https://github.com/langchain-ai/langgraph) — 图状态机编排
- [Smolagents](https://github.com/huggingface/smolagents) — Code-First 执行范式
- [Agno](https://github.com/agno-agi/agno) — 轻量化 Agent 框架
- [agentsh](https://github.com/canyonroad/agentsh) — Agent 安全网关
- [SentinelCloud](https://github.com/Code-with-ME-Rohit/sentinelcloud) — 多 Agent 运维闭环
- [Siclaw](https://github.com/scitix/siclaw) — 只读 SRE Agent
- [GPT Researcher](https://github.com/assafelovic/gpt-researcher) — 深度研究 Agent

### 安全框架
- Anthropic Trustworthy Agents 框架
- OpenPort Protocol 10 条安全不变量
- NVIDIA NeMo Guardrails
- IBM Guardium AI Security
- Microsoft Agent Framework 三道防线
