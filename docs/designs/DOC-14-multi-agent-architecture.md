# DOC-14：多 Agent 架构设计

> 讨论时间：2026-05-21  
> 背景：ops-agent 需要从单 Agent 扩展到多 Agent 架构，采用 Coordinator+黑板模式（参考 04_Task_Engine 设计），针对运维安全 Agent 场景裁剪

---

## 一、扩展时机

### 1.1 前置条件（单 Agent 闭环必须先跑通）

审查（2026-05-21）确认以下组件**代码已写但未接入主循环**：

| 组件 | 代码行数 | 接入状态 |
|------|---------|---------|
| 审计日志 (8-phase JSONL) | 139行 | 未调用 `.record()` |
| 任务状态机 (6态 FSM) | 232行 | `create_task`/`transition` 从未调用 |
| Hook 脚本 (6个) | ~200行 | `run_hooks` 从未调用，死代码 |
| 上下文压缩 L2 | 270行 | `on_message_added` 未定义，触发必崩 |

### 1.2 扩展时机判断

```
现在 ──▶ 修压缩层 bug + 接审计日志 + 清 Hook 双轨
       ▶ 任务状态机真接入主循环，单 Agent 闭环可演示
       ▶ 审计 JSONL 在真实对话中产生记录
       ▶ 【此时才具备扩展条件】
       ▶ 开始多 Agent 改造
```

**底线**：至少等单 Agent 的 8-phase 审计能在真实对话中产生 JSONL 之后。否则多 Agent 的溯源是空谈。

---

## 二、架构选择：Coordinator + 黑板（裁剪版）

### 2.1 参考来源

- `04_Task_Engine设计.md`（IM-agents 多 Agent 编排设计）
- `DOC-8-task-permission-system.md`（任务-令牌-命令三层分离 + JIT 授权）
- Claude Code 多 Agent 实践（子 Agent 上下文隔离 + 结构化进度追踪）

### 2.2 核心原则：Agent 出主意，Harness 拿决定

```
Coordinator Agent (LLM)              Harness (纯 Python 代码)
═══════════════════════              ════════════════════════
· 任务分解方案                       · 状态机流转 (FSM + Guard)
· 异常原因分析                       · 环检测
· 审批建议                           · 预算管控 (四道硬闸)
· Worker 推荐（按能力匹配）           · Worker 调度 (队列/优先级)
· 重试/降级/跳过建议                  · 失败处理策略执行
                                     · 人工决策的实际执行
```

Harness **永远不含 LLM 调用**。所有 LLM 调用都在 Agent 侧。

### 2.3 保留的理念（从 04 提取）

| 理念 | 原因 |
|------|------|
| Coordinator-Harness 分离 | 和安全 Agent 的确定性诉求天然一致 |
| Guard Functions | 状态转换确定性校验，防 LLM 概率输出直接改任务状态 |
| 四道预算闸 | steps/tokens/duration/tool_calls，防运维误删循环失控 |
| 事件溯源（只追加 task_events） | 和已有 8-phase 审计 JSONL 同一理念，合并复用 |
| HITL 一等状态（AWAITING_APPROVAL） | 和 DOC-8 的 awaiting_approval 一致 |
| 黑板共享状态 | 多 Agent 协作需要共享状态，SQLite 落地 |
| 子 Agent 独立上下文窗口 | 防止上下文污染，Worker 之间不直接通信 |

### 2.4 砍掉的（IM-agents 专属，ops-agent 不需要）

| 04 的选型 | 砍掉原因 |
|-----------|---------|
| PostgreSQL | 已有 SQLite WAL，单机够用 |
| Celery + Canvas DAG | 运维任务是串行诊断链，不是并行代码生成。DAG 对"查磁盘→查进程→定位根因→修复"线性链过度 |
| Redis (Claim Check/令牌桶/quarantine) | 单进程，无分布式竞争 |
| Worker Pool 按 code_generator/researcher 分 | ops-agent 的 Worker 是 Analyst/Executor/Auditor |
| 共享制品 api_contract | 运维场景没有"前后端接口契约"，换成"诊断上下文" |
| DBOS/Temporal/Kafka | 单机运维永远到不了这量级 |

### 2.5 需要新增的（04 和 DOC-8 都没覆盖）

| ops-agent 特有需求 | 说明 |
|-------------------|------|
| Worker 间安全令牌传递 | Coordinator 分任务时，令牌跟任务走。DOC-8 的 TempRule 从单 Agent 扩展为"令牌绑定 Worker" |
| 审计链跨 Worker 串联 | 一次运维操作：Analyst 查→Executor 执行→Auditor 验证。三条 JSONL 需要共同 `op_id` 串联 |
| Worker 权限隔离 | Executor 能写不能读敏感路径，Analyst 能读不能写。比 04 的 Worker Pool 粒度更细 |

---

## 三、技术栈决策

| 组件 | 选择 | 原因 |
|------|------|------|
| 状态机 | Python `StrEnum` + Guard Functions | 无框架依赖，确定性可测试 |
| 持久化 | SQLite WAL（单文件） | 已有实现，单机够用，零运维 |
| 黑板 | SQLite 三表（tasks / task_events / artifacts） | 复用现有 `managers/state_store.py` |
| Worker 调度 | `asyncio` 协程 + 优先级队列 | 单进程内调度，不引入 Celery |
| 审计 | 现有 8-phase JSONL + `op_id` 跨 Worker 串联 | 已有 `managers/audit_logger.py` |
| 权限 | DOC-8 TempRule + SessionTrust | 已有实现，扩展为 Worker 级令牌 |
| 上下文隔离 | 每个 Worker 独立 messages 列表 | 当前 LoopState 改造为 Worker 级 |

---

## 四、agent_loop 改造方案

### 4.1 当前状态：单体 ReAct 循环

```
handle_message → Phase1(防御) → Phase2(感知) → Phase3(推理) → Phase4(执行) → Phase5(归档)
                                                                    ↑__________________↓ (ReAct 循环)
```

所有逻辑在一个循环里，`LoopState` 是单 Agent 状态容器。

### 4.2 目标架构：Coordinator Loop + Worker Loop

```
Coordinator Loop（替代 handle_message）
  ├── Phase1: 防御（注入检测，保留）
  ├── Phase2: 感知（保留，注入给 Coordinator 做全局视图）
  ├── Phase3: 任务分解 → 输出结构化 TaskPlan
  │     Harness 校验：Guard + 环检测 + 预算
  ├── Phase4: 分发到 Worker
  │     每个 Worker 独立 ReAct 循环
  │     Worker 继承 Coordinator 签发的 TempRule
  └── Phase5: 结果聚合 + 归档

Worker Loop（替代 _handle_single_tool 内部循环）
  ├── 继承 TempRule（令牌跟任务走）
  ├── 独立 ReAct（推理→工具调用→结果）
  ├── 工具调用走完整安全管线（PermissionManager + 审计）
  └── 结果写入黑板
```

### 4.3 文件拆分

```
core/
├── coordinator_loop.py    ← 新增：Coordinator 主循环（任务分解+分发+聚合）
├── worker_loop.py         ← 新增：Worker ReAct 循环（当前 agent_loop 核心迁移至此）
├── agent_loop.py          ← 保留但瘦身：单 Agent 模式兼容（Worker 循环实例化）
├── blackboard.py          ← 新增：SQLite 黑板（tasks/artifacts/events 三表）
├── guard.py               ← 新增：Guard Functions + 预算闸
├── context_compressor.py  ← 保留，修 bug
├── system_prompt.py       ← 扩展：Coordinator prompt + Worker prompt 两套
└── ...
```

### 4.4 数据结构变更

| 当前 | 改造后 |
|------|--------|
| `LoopState`（单 Agent 状态） | `CoordinatorState` + N 个 `WorkerState`（每个 Worker 独立） |
| `ToolUseContext`（全局共享） | 按 Worker 实例化，每个 Worker 有自己的权限上下文 |
| `self._tool_handlers`（全部工具） | Coordinator 工具集 + 各 Worker 工具集（按角色裁剪） |

### 4.5 Worker 角色定义

| Worker | 职责 | 工具权限 | 权限模板 |
|--------|------|---------|---------|
| Analyst | 信息收集、根因分析 | read_tools + perception | read_allowed=true, max_risk=LOW |
| Executor | 执行修复操作 | exec_tools + write_tools | write_paths=[白名单], max_risk=MEDIUM |
| Auditor | 操作后验证 | read_tools + perception | read_allowed=true, max_risk=LOW |

---

## 五、和现有模块的关系

```
PermissionManager.check(tool_name, tool_args)
  → SessionTrust 令牌检查（扩展：按 Worker ID 查令牌）
  → IntentClassifier 命令分类
  → 决策：allow / ask / deny

TaskManager（黑板核心）
  → tasks 表：任务状态/DAG/优先级
  → task_events 表：事件日志（合并 8-phase 审计理念）
  → artifacts 表：Worker 间共享上下文
  → transition() + Guard 校验

AuditLogger（跨 Worker 串联）
  → 接收参数新增 worker_id + parent_op_id
  → 同一运维操作的多个 Worker 通过 parent_op_id 串联
```

---

## 六、实施路线

| 阶段 | 内容 | 依赖 |
|------|------|------|
| 1 | 单 Agent 闭环：修压缩 bug + 接审计 + 清 Hook 双轨 | 无 |
| 2 | 任务状态机接入主循环 + Guard Functions | 阶段 1 |
| 3 | 黑板（SQLite tasks/task_events/artifacts） | 阶段 2 |
| 4 | Worker Loop 提取 + Coordinator Loop 新建 | 阶段 3 |
| 5 | 多 Worker 并发调度（asyncio 队列 + 优先级） | 阶段 4 |
| 6 | Worker 间令牌传递 + 跨 Worker 审计串联 | 阶段 5 |

---

## 七、参考

- [04_Task_Engine设计.md](./04_Task_Engine设计.md) — Coordinator+黑板+FSM+Guard 原始设计
- [DOC-8-task-permission-system.md](./DOC-8-task-permission-system.md) — 任务-令牌-命令三层分离
- [DOC-11-agent-loop-evolution.md](./DOC-11-agent-loop-evolution.md) — 四种方案对比
- [DOC-13-hook-eventbus-architecture.md](./DOC-13-hook-eventbus-architecture.md) — Hook/EventBus 审查结论
