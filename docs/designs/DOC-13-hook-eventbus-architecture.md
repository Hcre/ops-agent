# DOC-12：Hook 系统与 EventBus 架构演进方案

> 讨论时间：2026-04-30 / 2026-05-01  
> 背景：agent_loop 安全/审计逻辑硬编码，随功能增加主循环持续膨胀；同时需要为 Plan-Execute 模型和多 Agent 场景预留扩展点

---

## 一、三种参照系对比

| 维度 | s08（教学文档） | Claude Code（生产） | 你们现有骨架 |
|------|--------------|-------------------|------------|
| 事件数量 | 3（SessionStart/PreToolUse/PostToolUse） | 27 种，覆盖完整生命周期 | 3（同 s08） |
| Hook 类型 | subprocess only | 6 种（command/prompt/agent/http/callback/function） | subprocess only |
| 输出协议 | exit 0/1/2 | 结构化 JSON schema（updatedInput/permissionDecision/additionalContext） | exit 0/1/2 |
| 注册方式 | 配置文件 | 配置文件 + SDK 注册 + 运行时注册 | 配置文件（但骨架脚本未注册） |
| 核心架构 | `run_hooks(event)` → subprocess | `getMatchingHooks(event)` → execCommandHook | `run_hooks(event)` → subprocess（已实现，未接入主循环） |

**现有骨架的两个结构性问题：**

1. 骨架脚本（`hooks/pre_tool/`、`hooks/post_tool/`）未注册到配置文件，`HookManager` 实际上没有接入主循环
2. 内部逻辑（注入检测、审计日志）走 subprocess，每次工具调用都要 fork 进程，开销不必要

---

## 二、事件命名规范

采用 `对象.动作` 或 `对象.动作.状态` 的分层命名，参考 Claude Code 的 27 种事件按需取子集：

### 当前阶段（Week 4）
```
session.start              ← 会话启动
session.end                ← 会话结束
tool.before                ← 工具调用前（对应 PreToolUse）
tool.after                 ← 工具调用后成功（对应 PostToolUse）
tool.failed                ← 工具调用后失败（对应 PostToolUseFailure）
```

### Week 5（任务系统）
```
task.created               ← 任务创建
task.status.changed        ← 任务状态变更（含 success/failed/cancelled）
task.completed             ← 任务完成（终态）
```

### Week 7+（多 Agent）
```
agent.spawned              ← 子 Agent 启动
agent.idle                 ← Agent 空闲
agent.stopped              ← Agent 停止
compact.before             ← 上下文压缩前
compact.after              ← 上下文压缩后
```

---

## 三、两层分离架构

Hook 系统和 EventBus 解决不同问题，不互斥：

```
┌─────────────────────────────────────────────────────────┐
│                     agent_loop                          │
│   emit("tool.before", ...)  emit("tool.after", ...)     │
└──────────────────┬──────────────────────────────────────┘
                   │
        ┌──────────▼──────────┐
        │     EventBus        │  ← 统一分发层
        │  on(pattern, handler)│
        └──┬──────────────────┘
           │
    ┌──────┴──────────────────────────────┐
    │                                     │
    ▼                                     ▼
内部 Handler（Python 函数）         外置脚本（subprocess）
  permission_manager.check()          hooks/pre_tool/01_injection_check.py
  audit_logger.record()               hooks/post_tool/01_audit_logger.py
  injection_detector.check()          用户自定义脚本
```

**关键区别：**
- **Hook（能阻断）**：`tool.before` 返回 blocked=True 可以阻止工具执行，用于安全检查
- **EventBus（不能阻断）**：`task.completed` 通知下游，fire-and-forget，用于状态同步

两者用同一套事件名，但语义不同：能阻断的走 Hook 协议（exit 0/1/2），不能阻断的走 EventBus（纯通知）。

---

## 四、实现方案

### 方案 A：最小改动（推荐现在做）

**不新建任何类，只做两件事：**

1. 把骨架脚本注册到 `hooks_config.json`
2. 在 `agent_loop._handle_single_tool()` 里补上 `run_hooks` 调用点

```python
# agent_loop._handle_single_tool() 改动示意
async def _handle_single_tool(self, tool_call, ctx):
    # 现有：直接调用 permission_manager
    # 改后：先跑 PreToolUse hooks
    hook_result = await ctx.hook_mgr.run_hooks("tool.before", {
        "tool_name": tool_name,
        "tool_args": tool_args,
    })
    if hook_result.blocked:
        return ToolResult(success=False, error=hook_result.block_reason)
    
    # ... 现有逻辑不变 ...
    
    # 执行后跑 PostToolUse hooks
    await ctx.hook_mgr.run_hooks("tool.after", {
        "tool_name": tool_name,
        "result": result,
    })
```

**收益**：主循环解耦，骨架脚本真正生效，改动 < 30 行

### 方案 B：加 Python 函数注册（方案 A 之后）

在现有 `HookManager` 上加一种注册方式，内部逻辑不走 subprocess：

```python
class HookManager:
    def register(self, event: str, handler: Callable) -> None:
        """注册 Python 函数 handler，不走 subprocess。"""
        self._python_hooks.setdefault(event, []).append(handler)

    async def run_hooks(self, event: str, payload: dict) -> HookResult:
        # 先跑 Python 函数 handler（内部逻辑）
        for handler in self._python_hooks.get(event, []):
            result = await handler(payload)
            if result.blocked:
                return result
        # 再跑 subprocess handler（外置脚本）
        return await self._run_subprocess_hooks(event, payload)
```

**收益**：注入检测、审计日志不再 fork 进程，性能提升

### 方案 C：EventBus（Week 5 任务系统后）

任务系统建立后，`TaskManager.transition()` 只发事件，不直接调用下游：

```python
# TaskManager.transition() 改动示意
def transition(self, task_id, new_status):
    self._db.execute(...)
    event_bus.emit("task.status.changed", task_id=task_id, status=new_status)

# 各模块各自订阅
event_bus.on("task.status.changed", token_manager.on_task_status_changed)
event_bus.on("task.status.changed", dep_resolver.on_task_status_changed)
event_bus.on("task.*", audit_logger.on_any_task_event)
```

**收益**：TaskManager 不再是上帝类，加新订阅者不改 TaskManager

### 方案 D：状态机重构（Week 7+ 多 Agent 后）

agent_loop 生命周期建模为状态图，状态迁移时 emit 事件：

```
idle → receiving → perceiving → reasoning → validating → executing → idle
                                                ↓
                                        非法迁移自动拒绝
```

**前提**：任务系统 API 稳定 + 多 Agent 场景明确后再做，否则是在流沙上建楼

---

## 五、实施路线

| 阶段 | 方案 | 前提 | 预计改动量 |
|------|------|------|-----------|
| 现在（Week 4） | 方案 A：接入主循环 | 无 | < 30 行 |
| Week 4 末 | 方案 B：Python 函数注册 | 方案 A 完成 | ~60 行 |
| Week 5 | 方案 C：EventBus | 任务系统建立 | ~50 行 |
| Week 7+ | 方案 D：状态机 | 多 Agent 场景明确 | 重构级别 |

---

## 六、关键设计决策

**1. Hook 和 EventBus 不合并**

Hook 有阻断语义（exit 1 = 拒绝执行），EventBus 是 fire-and-forget。合并会让阻断语义变模糊——`task.completed` 不应该被某个订阅者"阻断"。

**2. 事件命名用 `object.action`，不用文件夹**

文件夹是脚本的物理组织，不是逻辑分类。`HookManager` 只看配置文件里的事件名，加新事件只改配置，不改代码。

**3. 内部逻辑和外置脚本用同一套注册接口**

参考 Claude Code 的 callback/function 类型——内部函数和外置脚本对 `agent_loop` 透明，主循环只 `emit` 事件，不知道谁在处理。

**4. EventBus 在 Week 5 才有真实订阅者**

现在没有任务系统，`task.created`/`task.completed` 不存在，提前实现 EventBus 是为不存在的需求写基础设施。

**5. 状态机是最后一步**

状态机需要任务系统 API 稳定后才能设计接口，过早重构会在功能未稳定时引入大量返工。

---

## 八、EventBus 深度解析

### 8.1 EventBus 是什么

一个发布-订阅的消息中心。本质是一个共享字典，key 是事件名，value 是回调函数列表：

```python
class EventBus:
    def __init__(self):
        self._listeners = {}   # {"task.completed": [fn1, fn2], "tool.after": [fn3]}

    def on(self, event_pattern, callback):
        self._listeners.setdefault(event_pattern, []).append(callback)

    def emit(self, event_name, **kwargs):
        for pattern, callbacks in self._listeners.items():
            if self._match(pattern, event_name):   # 支持通配符 task.*
                for cb in callbacks:
                    cb(event_name, **kwargs)
```

`emit` 就是遍历列表逐个调用，没有魔法。

### 8.2 模块间解耦是怎么做到的

关键是所有模块拿到的是**同一个 EventBus 实例**：

```python
# 启动时创建一个共享实例
event_bus = EventBus()

# TaskManager 只管发，不知道谁在听
class TaskManager:
    def __init__(self, event_bus):
        self._bus = event_bus

    def transition(self, task_id, new_status):
        self._db.execute(...)
        self._bus.emit("task.completed", task_id=task_id)

# TokenManager 只管订阅，不知道谁在发
class TokenManager:
    def __init__(self, event_bus):
        event_bus.on("task.completed", self.invalidate)

    def invalidate(self, event_name, task_id):
        ...
```

`TaskManager` 和 `TokenManager` 之间没有任何直接引用，只通过 `event_bus` 间接联系。

### 8.3 不用 EventBus 会怎样

**不用 EventBus 的写法**（直接调用）：

```python
class TaskManager:
    def __init__(self, token_mgr, dep_resolver, audit_logger):
        self._token_mgr = token_mgr
        self._dep_resolver = dep_resolver
        self._audit_logger = audit_logger

    def transition(self, task_id, new_status):
        self._db.execute(...)
        if new_status in TERMINAL_STATES:
            self._token_mgr.invalidate(task_id)    # 直接调用
            self._dep_resolver.unblock(task_id)    # 直接调用
            self._audit_logger.record(task_id)     # 直接调用
```

Week 7 加多 Agent，任务完成时还要通知父 Agent：

```python
def __init__(self, token_mgr, dep_resolver, audit_logger, agent_scheduler):
    ...
    self._agent_scheduler = agent_scheduler   # 又加一个依赖

def transition(self, ...):
    ...
    self._agent_scheduler.on_task_done(task_id)   # 又加一行
```

每加一个下游，`TaskManager` 的构造函数就多一个参数，`transition()` 就多一行调用。`TaskManager` 变成了知道所有人的上帝类，测试时需要 mock 所有下游。

**用 EventBus 之后**：`transition()` 永远只有一行 `emit`，加新下游只需要在启动时注册一行，`TaskManager` 本身不需要改。

### 8.4 Hook 和 EventBus 的本质区别

```
Hook（能阻断）：
  tool.before 的 handler 返回 blocked=True → 工具不执行
  适合：安全检查、权限验证、黑名单拦截

EventBus（不能阻断）：
  fire-and-forget，发出去就不管了，订阅者返回值被忽略
  适合：状态变更通知、跨模块同步、审计记录
```

两者用同一套事件名规范，但语义不同。不要用 EventBus 做安全拦截，不要用 Hook 做跨模块通知。

### 8.5 写 EventBus 的必要性

**现阶段：不大。**

EventBus 解决的问题是 `TaskManager.transition()` 需要通知多个下游模块。但这个问题现在不存在：

- 任务系统 Week 5 才做，现在 `transition()` 里没有多个下游
- 现有 `task_manager.py` 的 `transition()` 只操作数据库，没有任何下游调用

**等 Week 5 任务系统建起来，`transition()` 开始需要通知 2-3 个下游时，再加 EventBus，50 行以内，一天内完成。**

现在加是为不存在的需求写基础设施，是过度设计。

---

## 九、审查发现（2026-05-21）

### 9.0 方案 A 未落地，Hook 系统存在双轨制

审查确认：

- `.hooks.json` 配置了 6 个脚本（4 个 PreToolUse + 2 个 PostToolUse）
- `HookManager` 已实例化并传入 `ToolUseContext`
- **但 `run_hooks()` 在主循环 `_handle_single_tool()` 中从未被调用**
- 安全检查全部走内联调用（IntentClassifier → PermissionManager → prompt_injection）
- hooks 目录下所有脚本 = 死代码

**双轨并存**：内联安全管线（真正生效）+ Hook 脚本（写了但未接入）。两套实现做同一件事，维护成本翻倍。

### 9.1 后续影响

- DOC-11 的四级渐进路线（Hook→EventBus→状态机）地基不存在
- Hook 那套要么真接入主循环，要么删掉别留双轨
- 多 Agent 场景下，直接做 Guard-based 轻量状态机（取 04 的 FSM+Guard），跳过 EventBus
- EventBus 对单机 Agent 是过度设计，不需要

---

## 十、与 Plan-Execute 和多 Agent 的关系

### 9.1 Plan-Execute 需要什么

Plan-Execute 是 Agent 的工作模式：先全局规划，再分步执行，可选重新规划。

```
Planning（全局规划）→ Execution（分步执行）
  ├─ 子任务 1: 采集指标
  ├─ 子任务 2: 定位瓶颈
  └─ 子任务 3: 验证根因
→ 可选 Replanning（重新规划）
```

这需要在 agent_loop 层面加两个新阶段：

```
现在（ReAct）：
  Phase 3（推理）→ Phase 4（执行）→ Phase 3（推理）→ ...
  LLM 每轮边想边做，没有全局视图

Plan-Execute：
  Phase 3a（规划）：LLM 生成子任务列表，存入 TaskManager
  Phase 3b（执行循环）：按子任务逐个执行，每个子任务内部还是 ReAct
  Phase 3c（Replan 判断）：执行结果不符合预期时重新规划
```

Plan-Execute 的前提是 **Week 5 的 TaskManager**——规划阶段生成的子任务要存进 TaskManager，执行阶段按 task_id 逐个取出执行。

### 9.2 多 Agent 需要什么

多 Agent 的核心问题：子 Agent 执行完工具，父 Agent 需要知道结果；子 Agent 启动时需要继承父 Agent 的上下文（权限令牌、当前任务 ID）。

这需要：
- 子 Agent 启动时：把父 Agent 的 `active_task_id`、`session_trust` 传给子 Agent
- 工具执行后：结果通知父 Agent（或任务系统）
- 子 Agent 结束时：清理资源，更新父任务状态

### 9.3 Hook 重构和这两个场景的关系

**不做 Hook 重构**：每个功能都要改 `_handle_single_tool`，加 if/else：

```python
async def _handle_single_tool(self, tool_call, ctx):
    # 现有逻辑
    classify_command()
    permission_mgr.check()
    
    # Week 6 加进来
    if ctx.mode == "execute" and ctx.active_plan:
        plan_validator.check(...)
    
    result = await handler(**tool_args)
    
    # Week 6 加进来
    if is_write_op(tool_name):
        snapshot_mgr.take(...)
    
    # Week 7 加进来
    if ctx.parent_agent:
        parent_bus.notify(tool_name, result)
    
    injection.check_tool_output(result)
    audit_logger.record(...)   # Week 4 加进来
```

到 Week 7 时这个函数会有 100+ 行。

**做了 Hook 重构**：每个 Week 的新功能只注册 handler，主循环不变：

```python
# Week 4：审计日志接入
hook_mgr.register("tool.after", audit_logger.record)

# Week 6：Plan-Execute 验证
hook_mgr.register("tool.before", plan_validator.check)
hook_mgr.register("tool.after", snapshot_mgr.take_if_write)

# Week 7：多 Agent 结果同步
hook_mgr.register("tool.after", parent_bus.notify)
hook_mgr.register("agent.spawned", context_sync.inherit_from_parent)
```

`_handle_single_tool` 本身永远不变，各功能互相隔离，可以独立测试。

### 9.4 实施路线

```
现在（Week 4）：
  方案 A：把 HookManager 接入 _handle_single_tool（< 50 行）
  收益：audit_logger 真正落地，主循环开始解耦

Week 5（任务系统）：
  TaskManager 建立，transition() 开始有多个下游
  这时候加 EventBus（50 行），才有真实订阅者

Week 6（Plan-Execute）：
  注册 plan_validator 和 snapshot_mgr 为 tool.before/tool.after handler
  主循环不变

Week 7+（多 Agent）：
  注册 context_sync 和 parent_bus 为 agent.spawned/tool.after handler
  这时候考虑状态机重构
```

---

- [s08-hook-system.md](../../learn-claude-code/docs/zh/s08-hook-system.md) — Hook 系统教学
- [claude-code/docs/extensibility/hooks.mdx](../../claude-code/docs/extensibility/hooks.mdx) — Claude Code 27 种事件 + 6 种类型
- [DOC-8-task-permission-system.md](./DOC-8-task-permission-system.md) — 任务权限系统（含 EventBus 场景）
- [DOC-11-agent-loop-evolution.md](./DOC-11-agent-loop-evolution.md) — 四种方案对比（直接调用/Hook/EventBus/状态机）
