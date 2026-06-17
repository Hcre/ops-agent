# 四、Task Engine 设计

> Task Engine 是 Orchestrator 编排层的核心子模块，负责任务状态机、DAG 执行、人工介入、并发控制，是 AgentHub「Harness 拿决定」的工程实现。

---

## 4.1 设计目标

对照生产级多 Agent 系统的五项硬性要求：

| # | 要求 | Task Engine 中的实现 |
|---|------|-------------------|
| 1 | 状态强一致性与持久化 | PostgreSQL 事件日志 + 幂等键，崩溃后从最后成功步骤精确恢复 |
| 2 | 依赖关系精确控制 | Celery Canvas 原语映射 DAG，环检测，动态调整 |
| 3 | 确定性生命周期管理 | 代码控制的 FSM 状态机，Guard Functions 校验每次转换 |
| 4 | 人工介入一等公民 | `AWAITING_APPROVAL` / `PAUSED` 作为 FSM 一等状态，APPROVE/REJECT/EDIT/RESPOND |
| 5 | 多 Agent 并发与资源协调 | 按 Agent 类型独立队列 + 并发度上限 + 优先级通道 + 故障隔离 |

---

## 4.2 Coordinator: Agent-Harness 分离

> 核心原则：Agent 出主意，Harness 拿决定。Agent 是 LLM，Harness 是确定性代码。

### 4.2.1 为什么分离

现有方案 A/B 的 Orchestrator 是 LLM 和代码的混合体——Orchestrator 既调用 LLM 做决策，又执行代码逻辑做调度。边界模糊导致两个问题：

1. **不可测试**：LLM 的决策和代码的调度混在一个流程中，无法对调度逻辑做单元测试
2. **不可审计**：无法区分「这个路由决定是 LLM 做出的还是规则引擎做出的」

分离后的职责边界：

```
Coordinator Agent (LLM)              Harness (纯 Python 代码)
═══════════════════════              ════════════════════════
· 任务分解方案                       · 状态机流转 (FSM + Guard)
· 异常原因分析                       · DAG 编译 + 环检测
· 审批建议                           · 预算管控 (四道硬闸)
· Agent 推荐（按能力匹配）            · Worker 池管理 (并发/限流)
· 重试/降级/跳过建议                  · 失败处理策略执行
                                     · 人工决策的实际执行
```

Harness **永远不含 LLM 调用**。所有 LLM 调用都在 Agent 侧。

### 4.2.2 接口契约

Coordinator Agent 的输出是结构化 JSON，Harness 接收后校验并执行：

```python
# === Coordinator Agent 输出（LLM 生成，结构化） ===

# 示例 1：任务分解
{
  "action": "decompose_and_dispatch",
  "plan": {
    "tasks": [
      {"id": "task-1", "intent": "research", "suggested_worker": "researcher", "dependencies": []},
      {"id": "task-2", "intent": "code", "suggested_worker": "frontend_agent", "dependencies": ["task-1"]},
    ]
  }
}

# 示例 2：失败处理建议
{
  "action": "handle_failure",
  "task_id": "task-3",
  "diagnosis": "API rate limit exceeded, not a code error",
  "suggestion": "retry",
  "suggested_delay_seconds": 30,
  "suggested_worker": "backend_agent"  # 可换 Worker
}

# 示例 3：审批建议
{
  "action": "request_approval",
  "task_id": "task-2",
  "reason": "生成的代码涉及数据库 schema 变更，需人工确认",
  "checkpoint": { ... }
}


# === Harness 接收后校验执行（Python 代码，确定性） ===

def handle_agent_decision(decision: dict) -> None:
    match decision["action"]:
        case "decompose_and_dispatch":
            plan = TaskPlan(**decision["plan"])  # Pydantic 校验
            if detect_cycle(plan):
                raise RejectDecision("环检测失败，拒绝执行")
            for task in plan.tasks:
                # Harness 最终路由（可能覆盖 Agent 建议）
                actual_worker = route_worker(
                    suggested=task.suggested_worker,
                    workload=blackboard.get_worker_load(),
                    quality=blackboard.get_worker_quality(task.intent),
                )
                task.assigned_worker = actual_worker
                enqueue_task(task)
            canvas = compile_to_canvas(plan)
            canvas.apply_async()

        case "handle_failure":
            task = blackboard.get_task(decision["task_id"])
            # Harness 可能否决 Agent 建议
            if task.retry_count >= 3:
                escalate_to_human(task)  # 强制人工介入
                return
            if decision["suggestion"] == "retry":
                enqueue_retry(task, decision["suggested_delay_seconds"],
                             decision.get("suggested_worker"))

        case "request_approval":
            # Harness 执行暂停流程（不需要 LLM 参与）
            transition_state(decision["task_id"], TaskState.AWAITING_APPROVAL)
            ws_broadcast(decision["task_id"], decision["checkpoint"])
```

### 4.2.3 Coordinator Agent 的工具集

```python
COORDINATOR_TOOLS = [
    # 黑板读写
    Tool(name="create_task",       description="在黑板创建新任务"),
    Tool(name="query_blackboard",  description="查询黑板：任务列表、Agent 状态、进度"),
    Tool(name="assign_worker",     description="建议将任务分配给某个 Worker"),

    # 制品管理
    Tool(name="write_artifact",    description="写入共享制品（如接口契约）到黑板"),
    Tool(name="read_artifact",     description="读取黑板中的共享制品"),

    # 控制操作
    Tool(name="cancel_task",       description="取消任务"),
    Tool(name="request_approval",  description="暂停任务，请求人工审批"),

    # 知识查询
    Tool(name="query_agent_registry", description="查询 Agent 能力/状态/历史质量"),
]
```

---

## 4.3 Task State Machine

### 4.2.1 状态定义

```
                 ┌──────────┐
                 │  PENDING │  任务已创建，等待入队
                 └────┬─────┘
                      │ Orchestrator 入队
                      ▼
                 ┌──────────┐
                 │  QUEUED  │  已入队，等待 Worker 领取
                 └────┬─────┘
                      │ Worker 领取并开始执行
                      ▼
                 ┌──────────┐        ┌──────────────────┐
                 │ RUNNING  │───────▶│ AWAITING_APPROVAL │  人工介入
                 └────┬─────┘        └────────┬─────────┘
                      │                       │ 人审批通过
                      │              ┌────────┘
                      │              ▼
                      │         ┌──────────┐
                      ├────────▶│ COMPLETED│  成功完成
                      │         └──────────┘
                      │
                      ├────────▶┌──────────┐
                      │         │  FAILED  │──────▶ QUEUED（重试）
                      │         └──────────┘
                      │
                      ├────────▶┌──────────┐
                      │         │ PAUSED   │──────▶ RUNNING（恢复）
                      │         └──────────┘
                      │
                      └────────▶┌───────────┐
                                │ CANCELLED │  终止
                                └───────────┘
```

### 4.2.2 状态转换表

```python
from enum import StrEnum

class TaskState(StrEnum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

# 合法转换规则（唯一代码权威）
VALID_TRANSITIONS: dict[TaskState, set[TaskState]] = {
    TaskState.PENDING:             {TaskState.QUEUED, TaskState.CANCELLED},
    TaskState.QUEUED:              {TaskState.RUNNING, TaskState.CANCELLED},
    TaskState.RUNNING:             {TaskState.COMPLETED, TaskState.FAILED,
                                   TaskState.AWAITING_APPROVAL, TaskState.PAUSED,
                                   TaskState.CANCELLED},
    TaskState.AWAITING_APPROVAL:   {TaskState.RUNNING, TaskState.CANCELLED},
    TaskState.PAUSED:              {TaskState.RUNNING, TaskState.CANCELLED},
    TaskState.FAILED:              {TaskState.QUEUED, TaskState.CANCELLED},
    TaskState.COMPLETED:           set(),       # 终态
    TaskState.CANCELLED:           set(),       # 终态
}
```

### 4.2.3 Guard Functions

每次状态转换前执行前置/后置检查，杜绝 LLM 的概率性输出直接影响任务状态：

```python
@dataclass
class GuardResult:
    allowed: bool          # True = 允许转换
    reason: str | None     # 拒绝原因
    action: Literal["proceed", "retry", "fail", "escalate"]

def guard_transition(task: Task, from_state: TaskState, to_state: TaskState) -> GuardResult:
    """确定性 Guard：不依赖 LLM，纯代码逻辑"""
    # 1. 合法性检查
    if to_state not in VALID_TRANSITIONS.get(from_state, set()):
        return GuardResult(False, f"非法转换: {from_state} → {to_state}", "fail")

    # 2. 前置条件
    if to_state == TaskState.RUNNING and not task.assigned_worker:
        return GuardResult(False, "Worker 未分配", "retry")

    # 3. 硬闸门检查
    if to_state == TaskState.COMPLETED and not task.gates_passed:
        return GuardResult(False, "验证门控未通过", "escalate")

    # 4. 预算检查
    if task.tokens_used > task.budget_max_tokens:
        return GuardResult(False, "Token 预算超限", "fail")

    if task.steps >= task.budget_max_steps:
        return GuardResult(False, "步骤数超限", "fail")

    return GuardResult(True, None, "proceed")
```

---

## 4.4 持久化 Schema

### 4.3.1 核心表结构

```sql
-- 任务主表（读模型，从 task_events 投影更新）
CREATE TABLE tasks (
    id BIGSERIAL PRIMARY KEY,
    session_id BIGINT NOT NULL,          -- 所属 IM 会话
    parent_task_id BIGINT,               -- 父任务（DAG 依赖）
    state TEXT NOT NULL DEFAULT 'pending',
    worker_type TEXT,                    -- 'code_generator' | 'code_reviewer' | 'researcher' | 'file_ops'
    priority SMALLINT NOT NULL DEFAULT 2,  -- 0=system 1=interactive 2=batch 3=background
    assigned_worker TEXT,
    tokens_used BIGINT DEFAULT 0,
    budget_max_tokens BIGINT,
    budget_max_steps INT DEFAULT 10,
    budget_max_duration_secs INT DEFAULT 600,
    steps INT DEFAULT 0,
    gates_passed BOOLEAN DEFAULT FALSE,
    error_message TEXT,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- 任务事件日志（只追加，不可变 —— 事件溯源核心）
CREATE TABLE task_events (
    id BIGSERIAL PRIMARY KEY,
    task_id BIGINT NOT NULL REFERENCES tasks(id),
    event_type TEXT NOT NULL,            -- task_created | step_started | step_completed | state_changed
                                         -- human_approved | human_rejected | task_failed | task_completed
    event_data JSONB NOT NULL,           -- 事件负载
    actor TEXT,                          -- 触发者: agent_name | 'user' | 'system'
    causation_id BIGINT,                 -- 前驱事件 ID（Saga 追溯链）
    idempotency_key TEXT UNIQUE,         -- 幂等键
    created_at TIMESTAMPTZ DEFAULT now()
);

-- 任务步骤产物（Anthropic 式结构化进度追踪）
CREATE TABLE task_artifacts (
    id BIGSERIAL PRIMARY KEY,
    task_id BIGINT NOT NULL REFERENCES tasks(id),
    step_name TEXT NOT NULL,             -- 'analyze_request' | 'generate_code' | 'run_tests'
    status TEXT NOT NULL DEFAULT 'pending',
    input JSONB,
    output JSONB,
    error JSONB,
    tokens_used BIGINT DEFAULT 0,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- 索引
CREATE INDEX ON tasks (state, priority, created_at) WHERE state = 'queued';
CREATE INDEX ON tasks (worker_type, priority DESC, created_at) WHERE state = 'queued';
CREATE INDEX ON tasks (session_id);
CREATE INDEX ON task_events (task_id, id);
CREATE INDEX ON task_events (idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX ON task_artifacts (task_id, step_name);
```

### 4.3.2 事件日志与状态重建

`tasks.state` 是读优化投影（同步更新），底层`task_events` 是真实数据源。崩溃恢复流程：

```python
async def recover_task(task_id: int) -> Task:
    """从事件日志重建任务状态（确定性重放）"""
    events = await db.fetch_all(
        "SELECT * FROM task_events WHERE task_id = $1 ORDER BY id", task_id
    )
    task = Task(id=task_id, state=TaskState.PENDING)
    for event in events:
        apply_event(task, event)  # 确定性折叠：同一事件序列 → 同一最终状态
    return task

def apply_event(task: Task, event: dict) -> None:
    """纯函数：给定状态+事件 → 新状态"""
    match event["event_type"]:
        case "state_changed":
            task.state = event["event_data"]["new_state"]
        case "step_completed":
            task.steps += 1
            task.tokens_used += event["event_data"].get("tokens_used", 0)
        # ... 其他事件类型
```

### 4.3.3 幂等性

双层保障防止重复执行：

```python
# 层 1: PostgreSQL 唯一约束（数据库级兜底）
# CREATE UNIQUE INDEX ON task_events (idempotency_key) WHERE idempotency_key IS NOT NULL;

# 层 2: Redis Claim Check（分布式竞争时只有首个 Worker 获得执行权）
async def claim_execution(task_id: int, idempotency_key: str, worker_id: str) -> bool:
    acquired = await redis.set(
        f"claim:{idempotency_key}", worker_id, nx=True, ex=300
    )
    return acquired
```

---

## 4.5 DAG 执行模型

### 4.4.1 Planner 声明式输出 → Celery Canvas 映射

Planner Agent 产出声明式 JSON（不直接调用）：

```json
{
  "tasks": [
    {
      "id": "task-1",
      "intent": "research",
      "agent": "researcher",
      "dependencies": [],
      "input": {"query": "React 18 登录页面最佳实践"}
    },
    {
      "id": "task-2",
      "intent": "code",
      "agent": "frontend_agent",
      "dependencies": ["task-1"],
      "input": {"spec": "登录页面 UI"}
    },
    {
      "id": "task-3",
      "intent": "code",
      "agent": "backend_agent",
      "dependencies": ["task-1"],
      "input": {"spec": "登录 API"}
    },
    {
      "id": "task-4",
      "intent": "review",
      "agent": "reviewer",
      "dependencies": ["task-2", "task-3"],
      "input": {}
    }
  ]
}
```

Orchestrator 将声明式计划编译为 Celery Canvas：

```python
def compile_to_canvas(plan: TaskPlan) -> celery.Signature:
    """声明式计划 → Celery Canvas 图"""
    task_map: dict[str, celery.Signature] = {}
    for t in plan.tasks:
        sig = worker_execute.s(t.id)  # 每个节点是一个 Celery signature
        task_map[t.id] = sig

    # 拓扑排序 + Canvas 编译
    for t in plan.tasks:
        if not t.dependencies:
            continue
        if len(t.dependencies) == 1:
            # 串行: A → B
            task_map[t.dependencies[0]] |= task_map[t.id]
        else:
            # 并行收敛: [A, B] → C  即 chord([A, B], C)
            upstreams = [task_map[dep] for dep in t.dependencies]
            task_map[t.dependencies[0]] = chord(upstreams, task_map[t.id])

    # 找到根节点（无依赖者）作为入口
    roots = [task_map[t.id] for t in plan.tasks if not t.dependencies]
    if len(roots) == 1:
        return roots[0]
    return group(roots)  # 多个无依赖根 → 并行启动
```

### 4.4.2 环检测（入队前执行）

```python
async def detect_cycle(plan: TaskPlan) -> bool:
    """Kahn 算法拓扑排序，无法完全排序则存在环"""
    in_degree = {t.id: len(t.dependencies) for t in plan.tasks}
    graph: dict[str, list[str]] = {t.id: [] for t in plan.tasks}
    for t in plan.tasks:
        for dep in t.dependencies:
            graph.setdefault(dep, []).append(t.id)

    queue = [nid for nid, deg in in_degree.items() if deg == 0]
    sorted_count = 0
    while queue:
        node = queue.pop(0)
        sorted_count += 1
        for neighbor in graph.get(node, []):
            in_degree[neighbor] -= 1
            if in_degree[neighbor] == 0:
                queue.append(neighbor)

    return sorted_count != len(plan.tasks)  # True = 有环，拒绝执行
```

### 4.4.3 硬终止条件（四道闸）

```python
class BudgetController:
    max_steps: int = 10          # 最大步骤数
    max_tokens: int = 100_000    # 最大 Token
    max_duration: int = 600      # 最大执行时长（秒）
    max_tool_calls: int = 50     # 最大工具调用次数

    def check(self, task: Task) -> bool:
        """任一条件超限即硬终止，不由 Agent 自判"""
        return all([
            task.steps < self.max_steps,
            task.tokens_used < self.max_tokens,
            task.elapsed_seconds < self.max_duration,
            task.tool_calls < self.max_tool_calls,
        ])
```

---

## 4.6 Human-in-the-Loop

### 4.5.1 人类作为一等参与者

人类在系统中被建模为特殊 Agent，`AWAITING_APPROVAL` 是 FSM 中的一个正式状态节点：

```
RUNNING → AWAITING_APPROVAL → RUNNING  (审批通过)
                            → CANCELLED (拒绝)
                            → RUNNING  (人类编辑后继续)
                            → RUNNING  (人类补充信息后继续)
```

### 4.5.2 决策类型

```python
class HumanDecision(str, Enum):
    APPROVE = "approve"    # 通过，继续执行
    REJECT  = "reject"     # 拒绝，任务取消
    EDIT    = "edit"       # 修改 Agent 输出后继续
    RESPOND = "respond"    # 提供补充信息，Agent 重新处理
```

### 4.5.3 暂停/恢复流程

```python
async def request_human_approval(task: Task, checkpoint: dict) -> None:
    """Agent 到达决策点 → 暂停 + 序列化 + 通知"""
    # 1. 状态转换
    guard = guard_transition(task, TaskState.RUNNING, TaskState.AWAITING_APPROVAL)
    if not guard.allowed:
        raise InvalidTransitionError(guard.reason)

    # 2. 保存执行上下文（任何 Worker 可在恢复时接续）
    await db.execute(
        "INSERT INTO task_events (task_id, event_type, event_data, actor) "
        "VALUES ($1, 'state_changed', $2, 'system')",
        task.id, json.dumps({"new_state": "awaiting_approval", "checkpoint": checkpoint})
    )

    # 3. 通知 IM 客户端
    await ws_broadcast(task.session_id, {
        "type": "approval_required",
        "task_id": task.id,
        "message": f"Agent {task.assigned_worker} 请求审批",
        "checkpoint": checkpoint,   # 前端可展示审批上下文
    })


async def handle_human_decision(task_id: int, decision: HumanDecision, payload: dict):
    """人类决策 → 状态流转"""
    event = await db.fetch_one(
        "SELECT event_data FROM task_events "
        "WHERE task_id = $1 AND event_type = 'state_changed' "
        "AND event_data->>'new_state' = 'awaiting_approval' "
        "ORDER BY id DESC LIMIT 1", task_id
    )
    checkpoint = event["event_data"]["checkpoint"]

    match decision:
        case HumanDecision.APPROVE:
            await transition_state(task_id, TaskState.RUNNING, checkpoint)
        case HumanDecision.REJECT:
            await transition_state(task_id, TaskState.CANCELLED)
        case HumanDecision.EDIT:
            # 合并人类修改到 checkpoint，Agent 在此基础上继续
            checkpoint.update(payload.get("edits", {}))
            await transition_state(task_id, TaskState.RUNNING, checkpoint)
        case HumanDecision.RESPOND:
            # 人类补充信息作为新上下文注入
            checkpoint["human_input"] = payload.get("response", "")
            await transition_state(task_id, TaskState.RUNNING, checkpoint)
```

---

## 4.7 Worker Pool 与并发控制

### 4.6.1 按 Agent 类型隔离

不同 Agent 类型有截然不同的资源特征，隔离队列防止相互干扰：

```python
WORKER_POOLS = {
    "code_generator": {"concurrency": 3, "rate_limit_rpm": 50},     # Claude 限流敏感
    "code_reviewer":  {"concurrency": 2, "rate_limit_rpm": 80},     # 便宜模型可更高
    "researcher":      {"concurrency": 1, "rate_limit_rpm": 30},     # 耗时最长
    "file_ops":        {"concurrency": 5, "rate_limit_rpm": None},   # 非 LLM 无限制
    "test_runner":     {"concurrency": 3, "rate_limit_rpm": None},   # 本地执行
}
```

### 4.6.2 优先级通道

```python
class TaskPriority:
    SYSTEM = 0        # 健康检查、故障恢复
    INTERACTIVE = 1   # 用户 @AgentName 触发
    BATCH = 2         # 定时/批量操作
    BACKGROUND = 3    # 清理、索引

# Worker 领取任务时按优先级排序
async def dequeue_task(worker_type: str) -> Task | None:
    return await db.fetch_one(
        "SELECT * FROM tasks "
        "WHERE state = 'queued' AND worker_type = $1 "
        "ORDER BY priority ASC, created_at ASC "
        "LIMIT 1 "
        "FOR UPDATE SKIP LOCKED",  # 无锁并发领取
        worker_type
    )
```

### 4.6.3 限流与故障隔离

```python
async def check_rate_limit(worker_type: str) -> bool:
    """Redis 令牌桶，按 Agent 类型独立限流"""
    pool = WORKER_POOLS[worker_type]
    if pool["rate_limit_rpm"] is None:
        return True
    key = f"ratelimit:{worker_type}"
    current = await redis.get(key) or 0
    return int(current) < pool["rate_limit_rpm"]

async def handle_worker_failure(task: Task, error: Exception):
    """同一 Worker 连续失败 3 次 → 隔离该 Worker，任务重新入队"""
    worker_key = f"failures:{task.assigned_worker}"
    failures = await redis.incr(worker_key)
    await redis.expire(worker_key, 300)  # 5 分钟滑动窗口

    if failures >= 3:
        await redis.set(f"quarantine:{task.assigned_worker}", "1", ex=600)
        logger.warning(f"Worker {task.assigned_worker} 被隔离 10 分钟")
        # 任务重新入队，由其他 Worker 接管
        await transition_state(task.id, TaskState.QUEUED)
    else:
        # 指数退避重试
        delay = 2 ** (task.retry_count - 1)
        await schedule_retry(task.id, delay)
```

---

## 4.8 四阶段演进路线

```
Phase 1 (MVP):       基础 Task Engine
                      ├── 5 态 FSM (PENDING→QUEUED→RUNNING→COMPLETED/FAILED)
                      ├── task_artifacts 表（步骤级进度追踪）
                      ├── Celery 单队列 + Canvas 基础 DAG
                      ├── 硬终止四道闸
                      └── ~300 行后端代码

Phase 2:             可靠性增强
                      ├── task_events 事件日志（只追加不可变）
                      ├── 幂等键双层保障（PG 约束 + Redis Claim Check）
                      ├── Worker 按类型路由（worker_type 列 + 部分索引）
                      ├── 启动时崩溃恢复（从事件日志重建状态）
                      └── ~600 行增量

Phase 3:             生产化
                      ├── DBOS Transact 持久化执行（替换 Celery）
                      ├── 富 HITL（APPROVE/REJECT/EDIT/RESPOND）
                      ├── 4 级优先级通道
                      ├── 按 Agent 类型的 Redis 令牌桶限流
                      ├── Worker 故障自动隔离+重分配
                      └── ~1200 行增量

Phase 4:             规模化（按需）
                      ├── Saga 补偿事务（不可逆外部操作）
                      ├── CQRS 异步投影（Redis pub/sub 或 PG LISTEN/NOTIFY）
                      ├── Agent 级独立上下文窗口（借鉴 Claude SDK 子 Agent 模式）
                      └── 可选 Kafka 替换 PG 队列（吞吐 >10k jobs/min 时）
```

### 技术选型理由

| 阶段 | 队列/执行引擎 | 为何不用更重的方案 |
|------|-------------|------------------|
| Phase 1 | Celery | 零额外服务，Canvas 原语直接映射 DAG，最快让 IM 聊天跑起来 |
| Phase 2 | Celery + PG 事件日志 | 自建事件日志成本 ~50 行，DBOS 此时引入增加依赖而非减轻负担 |
| Phase 3 | DBOS Transact | `pip install` + 装饰器，纯 PG 持久化，无需 Temporal 的独立服务器 |
| Phase 4 | 可选 Temporal | 仅跨语言 SDK 或组织需要时引入，否则 DBOS 足够 |

### Phase 1 关键路径代码骨架

```python
# ---- task_state.py ----
class TaskState(StrEnum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"

VALID_TRANSITIONS = { ... }  # 见 4.2.2

def can_transition(from_state: TaskState, to_state: TaskState) -> bool:
    return to_state in VALID_TRANSITIONS.get(from_state, set())


# ---- task_service.py ----
async def submit_task(session_id: int, plan: TaskPlan):
    async with db.transaction():
        for t in plan.tasks:
            await db.execute(
                "INSERT INTO tasks (session_id, state, worker_type, priority) "
                "VALUES ($1, 'queued', $2, $3)",
                session_id, t.agent, TaskPriority.INTERACTIVE
            )
            await db.execute(
                "INSERT INTO task_events (task_id, event_type, event_data, actor) "
                "VALUES ($1, 'task_created', $2, 'system')",
                t.id, json.dumps({"intent": t.intent, "dependencies": t.dependencies})
            )

    # 编译 DAG → Celery Canvas
    canvas = compile_to_canvas(plan)
    canvas.apply_async()


# ---- worker.py ----
@celery_app.task(bind=True, acks_late=True, reject_on_worker_lost=True)
def worker_execute(self, task_id: int):
    task = db.fetch_one("SELECT * FROM tasks WHERE id = $1", task_id)

    # Guard: 状态合法性
    if not can_transition(task.state, TaskState.RUNNING):
        return {"status": "skipped", "reason": f"无法从 {task.state} 启动"}

    # Guard: 预算
    budget = BudgetController()
    if not budget.check(task):
        return {"status": "rejected", "reason": "预算超限"}

    db.execute(
        "UPDATE tasks SET state = 'running', assigned_worker = $1 WHERE id = $2",
        self.request.hostname, task_id
    )

    try:
        result = agent_execute(task)  # Agent 执行（幂等键保护）
        db.execute(
            "UPDATE tasks SET state = 'completed', gates_passed = TRUE WHERE id = $1",
            task_id
        )
        return {"status": "completed", "result": result}
    except Exception as e:
        db.execute(
            "UPDATE tasks SET state = 'failed', error_message = $1 WHERE id = $2",
            str(e), task_id
        )
        raise self.retry(exc=e, countdown=2 ** self.request.retries)
```

---

---

## 4.9 Agent Context Model（上下文模型）

> 多 Agent 的核心原则：各自独立上下文，防止上下文污染。Worker 之间不直接通信，通过黑板共享制品 + Coordinator 裁决。

### 4.9.1 双层上下文结构

每个 Worker Agent 的上下文由两层组成：

```
┌── Worker Agent 上下文 ──────────────────────────┐
│                                                  │
│  全局上下文 (Global Context)                      │
│  ┌────────────────────────────────────────────┐  │
│  │ · task_definition: 当前分配的任务定义        │  │
│  │ · shared_artifacts: 与本任务相关的共享制品   │  │
│  │   (接口契约、设计文档、代码规范等)           │  │
│  │ · conversation_summary: 用户原始需求摘要     │  │
│  │                                              │  │
│  │  来源：Coordinator Agent 在分发任务时注入    │  │
│  │  权限：只读                                   │  │
│  └────────────────────────────────────────────┘  │
│                                                  │
│  私有上下文 (Private Context)                     │
│  ┌────────────────────────────────────────────┐  │
│  │ · tool_results: 本 Agent 的工具调用历史      │  │
│  │ · intermediate_artifacts: 中间产物（草稿）   │  │
│  │ · agent_memory: Agent 专有的工作记忆         │  │
│  │ · step_progress: 当前执行步骤的进度          │  │
│  │                                              │  │
│  │  来源：Agent 自身执行过程中产生              │  │
│  │  权限：独占读写                               │  │
│  └────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────┘
```

### 4.9.2 数据类定义

```python
@dataclass
class GlobalContext:
    """Coordinator 注入，所有 Worker 只读"""
    task_id: str
    task_description: str              # 自然语言任务描述
    task_input: dict                    # 结构化输入
    shared_artifacts: list[ArtifactRef] # 相关共享制品引用（不是完整内容）
    conversation_summary: str           # 用户原始需求的压缩摘要（<500 tokens）
    output_schema: dict | None          # 期望的输出格式

@dataclass
class PrivateContext:
    """Agent 独占，不与其他 Agent 共享"""
    tool_results: list[dict]            # 工具调用历史
    intermediate_files: list[str]       # 工作目录中的中间文件路径
    scratchpad: dict                    # Agent 的临时草稿
    agent_memory: dict                  # 跨步骤的 Agent 私有记忆

@dataclass
class AgentContext:
    global_ctx: GlobalContext
    private_ctx: PrivateContext

    def to_prompt(self) -> str:
        """编译为 Agent 的 system prompt 注入"""
        return f"""
## 当前任务
{self.global_ctx.task_description}

## 用户需求背景
{self.global_ctx.conversation_summary}

## 共享制品引用
{self._format_artifacts(self.global_ctx.shared_artifacts)}

## 你的工作记忆
{self._format_memory(self.private_ctx.agent_memory)}

注意：共享制品的内容可通过 read_artifact 工具获取。
"""
```

### 4.9.3 共享制品模式：以「接口契约」为例

场景：用户 `@FrontendAgent @BackendAgent "做一个登录页面"`。前后端需要一致的接口定义。

**错误做法：Agent 间直接通信**

```
FrontendAgent ──"API 是什么？"──▶ BackendAgent  ← 消耗双方上下文
              ◀──"POST /login"──                 ← 大模型可能理解不一致
```

**错误做法：全部注入为全局上下文**

```
Coordinator 把完整 API 文档注入双方 prompt
→ 占用大量 token
→ 任一方修改了上下文中的接口定义，对方不知道
→ Coordinator 无法追踪版本
```

**正确做法：共享制品只读模式**

```
Coordinator Agent (LLM)  判断需要接口契约
  │
  │ write_artifact(api_contract)  ← 唯一写入者
  ▼
Blackboard artifacts 表
  │
  │ read_artifact("api_contract")  ← 双方只读
  ▼          ▼
Frontend    Backend
Agent       Agent

当需要修改时：
  Frontend Agent → propose_artifact_change(变更提案)
    → Coordinator 审查 → 更新正式制品 → 通知 Backend
```

```python
# 共享制品的数据模型
@dataclass
class SharedArtifact:
    id: str
    artifact_type: str          # 'api_contract' | 'design_doc' | 'code_spec' | 'schema'
    task_id: str
    version: int                # 版本号，每次更新递增
    content: dict               # 结构化内容
    proposed_by: str            # 提案者 agent_name
    accepted_by: list[str]      # 确认者列表
    status: str                 # 'draft' | 'proposed' | 'accepted' | 'superseded'
    created_at: datetime
    updated_at: datetime

# 变更提案
@dataclass
class ArtifactChangeProposal:
    artifact_id: str
    proposed_by: str            # 提案者
    proposed_changes: dict      # 变更内容（JSON Patch）
    reason: str                 # 变更原因
    status: str                 # 'pending' | 'approved' | 'rejected'

# Coordinator Agent 的变更裁决逻辑
async def handle_artifact_proposal(proposal: ArtifactChangeProposal):
    artifact = blackboard.get_artifact(proposal.artifact_id)

    if artifact.artifact_type == "api_contract":
        # 接口契约变更需要另一方 Agent 确认
        affected_workers = [w for w in artifact.accepted_by
                           if w != proposal.proposed_by]
        if not affected_workers:
            # 只有一个 Agent 使用，Coordinator 直接裁决
            blackboard.update_artifact(proposal)
        else:
            # 通知另一方评审
            for worker in affected_workers:
                await notify_worker(worker, {
                    "type": "artifact_change_proposed",
                    "artifact_id": proposal.artifact_id,
                    "proposed_by": proposal.proposed_by,
                    "changes": proposal.proposed_changes,
                    "action": "please review"
                })
            # 等待确认或超时
```

### 4.9.4 上下文注入策略

Coordinator Agent 在分发任务给 Worker 时，按以下策略构建 GlobalContext：

```python
async def build_global_context(task: Task) -> GlobalContext:
    # 1. 获取与本任务相关的共享制品（只取引用，不取完整内容）
    related_artifacts = await blackboard.get_related_artifacts(
        task_id=task.id,
        artifact_types=["api_contract", "design_doc", "schema"],
        status="accepted"
    )

    # 2. 压缩用户原始需求（<500 tokens）
    conversation_summary = await summarize_conversation(
        task.session_id,
        max_tokens=500
    )

    # 3. 只取最新版本的制品引用
    latest_artifacts = deduplicate_by_type(related_artifacts)

    return GlobalContext(
        task_id=task.id,
        task_description=task.description,
        task_input=task.input_data,
        shared_artifacts=[ArtifactRef(id=a.id, type=a.artifact_type, version=a.version)
                         for a in latest_artifacts],
        conversation_summary=conversation_summary,
        output_schema=task.output_schema,
    )
```

### 4.9.5 上下文隔离的硬约束

```python
# Harness 在启动 Worker 时强制执行上下文隔离
async def launch_worker(task: Task, worker_type: str):
    ctx = await build_agent_context(task)

    # 硬约束 1：Worker 只能读自己任务的制品
    # 通过 read_artifact 工具强制执行权限检查
    def read_artifact(artifact_id: str, caller_ctx: AgentContext):
        artifact = blackboard.get_artifact(artifact_id)
        if artifact.task_id != caller_ctx.global_ctx.task_id:
            # 检查是否是共享给此 Worker 的
            if caller_ctx.global_ctx.task_id not in artifact.visible_to_tasks:
                raise PermissionError(f"Agent 无权读取制品 {artifact_id}")
        return artifact

    # 硬约束 2：Worker 不能直接修改共享制品
    # 只能通过 propose_artifact_change 提案
    def write_artifact(*args, **kwargs):
        raise PermissionError("Worker 不能直接写入共享制品，请使用 propose_artifact_change")

    worker = WorkerAgent(
        context=ctx,
        tools=[read_artifact, propose_artifact_change, ...worker_specific_tools],
    )
    return await worker.execute(task)
```

---

## 4.10 与其他模块的接口

```
IM 交互层
  │ @AgentName 触发
  ▼
消息路由层 (Layer 1: GateAgent)
  │ 意图识别 + Orchestrator 路由
  ▼
┌── Layer 2: Orchestrator (统一协调者 + 黑板) ──┐
│                                                │
│  Coordinator Agent (LLM)                       │
│    ├── 任务分解 / 异常判断 / 审批建议            │
│    ├── Tools: create_task / query_blackboard    │
│    │          assign_worker / write_artifact    │
│    │                                            │
│    │  结构化 JSON 决策                           │
│    ▼                                            │
│  Harness (纯代码，不含 LLM)                      │
│    ├── TaskPlan 入队                            │
│    │   ├── 环检测                               │
│    │   ├── compile_to_canvas()                  │
│    │   ├── apply_async()  →  Celery             │
│    ├── Worker 执行循环                          │
│    │   ├── guard_transition()  ←  TaskState    │
│    │   ├── BudgetController.check()            │
│    │   ├── build_agent_context()  ← 4.9        │
│    │   ├── worker_execute()  →  统一适配器层    │
│    │   ├── AWAITING_APPROVAL  →  IM 推送        │
│    │   └── 写入 task_events / task_artifacts    │
│    ├── 崩溃恢复: recover_task() ← task_events   │
│    └── Agent 决策校验（可否决 Agent 建议）       │
│                                                │
│  黑板 Blackboard (PostgreSQL)                   │
│    ├── tasks 表: 任务状态/DAG/优先级             │
│    ├── agents 表: 能力/状态/负载/质量            │
│    ├── artifacts 表: 共享制品（接口契约等）       │
│    └── task_events 表: 事件日志                 │
│                                                │
│  Worker Agents (独立上下文窗口)                  │
│    ├── 全局上下文: 任务定义 + 共享制品引用(只读)  │
│    └── 私有上下文: 工具历史 + 中间产物            │
└────────────────────────────────────────────────┘
  │
  ▼
Layer 3: Event Bus (Redis Pub/Sub)
  · Worker 间异步通信
  · 黑板变更通知
  · WebSocket 桥接 → IM 实时推送
```
