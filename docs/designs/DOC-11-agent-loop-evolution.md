# DOC-11 Agent Loop 架构演进方案

> 讨论时间：2026-04-30  
> 背景：agent_loop 中安全、权限、审计直接硬编码，每加一个功能都要改主循环

---

## 一、四种方案对比

### 方案 A：直接调用（现状）

当前 agent_loop 中每个关注点通过 `self._xxx.method()` 硬编码。

```
_handle_single_tool()
  ├── self._intent.classify_command(cmd)     ← 安全分类
  ├── self._perm_mgr.check(...)              ← 权限决策
  ├── self._audit.log(...)                   ← 审计记录
  ├── self._ui.print_permission_decision()   ← UI 输出
  └── handler(**tool_args)                   ← 执行
```

| 维度 | 评价 |
|------|------|
| 实现难度 | ★☆☆☆☆ 最简单 |
| 可扩展性 | ★☆☆☆☆ 每次加功能都要改 agent_loop |
| 耦合度 | ★★★★★ 完全耦合 |
| 适合阶段 | 3 个关注点以内 |

### 方案 B：Hook 系统（s08 模型）

主循环只暴露固定时机，调用统一接口，不关心谁在订阅。

```python
result = run_hooks("PreToolUse", {"tool_name": name, "input": args})
if result.exit_code == 1:
    return blocked(result.message)    # 阻断
if result.exit_code == 2:
    messages.append(result.message)   # 注入
# exit_code == 0 → 继续
```

| 维度 | 评价 |
|------|------|
| 实现难度 | ★★☆☆☆ 新建 HookManager，60 行 |
| 可扩展性 | ★★★☆☆ 新需求加 hook 注册即可 |
| 耦合度 | ★★☆☆☆ 主循环只知事件名 |
| 适合阶段 | 5-10 个关注点，安全/审计/确认需要阻断能力时 |

### 方案 C：Event Bus（发布-订阅）

任意模块 emit 事件，订阅者通过通配符匹配。

```python
event_bus.emit("tool.call.before", cmd=cmd)
# 审计订阅 "tool.*"
# 通知订阅 "task.status.changed"
```

| 维度 | 评价 |
|------|------|
| 实现难度 | ★★☆☆☆ 新建 EventManager，50 行 |
| 可扩展性 | ★★★★★ 无限订阅者，完全解耦 |
| 耦合度 | ★☆☆☆☆ 模块互不知晓 |
| 适合阶段 | 10+ 关注点，跨模块通知（日志、任务、多 Agent） |

### 方案 D：状态机

agent 生命周期建模为状态图，操作是状态迁移，动作是状态的投影。

```python
idle → receiving → perceiving → reasoning → validating → executing → idle
                         ↓ 非法迁移（如 idle→executing）→ 自动拒绝
```

| 维度 | 评价 |
|------|------|
| 实现难度 | ★★★★★ 需重写 agent_loop 核心 |
| 可扩展性 | ★★★★☆ 加状态节点、迁移规则 |
| 耦合度 | ★★☆☆☆ 状态是唯一真相源 |
| 适合阶段 | Plan-Execute / 断点续跑 / 多 Agent 协作 |

---

## 二、关键区别

```
直接调用：agent_loop → 知道每个模块（耦合最强）
Hook：     agent_loop → 知道"时机名" → runner → 不知道谁在订阅
Event Bus：任意模块 ↛ 任意模块（完全无向，但不能阻断流程）
状态机：   状态是唯一真相源，动作是状态变更的投影
```

---

## 三、关系（非互斥）

四种方案是递进关系，不是替代关系：

```
Hook（s08）
  解决了"固定时机如何扩展"
  └── handler 可以是 Python 函数（内部）
  └── handler 也可以是 subprocess（用户脚本）
  └── exit_code 0/1/2 统一了"观察/拦截/补充"三种语义

Event Bus
  解决了"跨模块通知如何解耦"
  └── fire-and-forget，不等结果
  └── 通配符订阅（task.* 匹配 task.created / task.completed）
  └── Hook 和 Event Bus 不冲突——Hook 管能阻断的，Event Bus 管不能阻断的

状态机
  解决了"agent 自己的生命周期如何管理"
  └── 状态迁移时 emit 事件（发射方）
  └── 事件被 Hook/Event Bus 分发给订阅者（接收方不变）
```

---

## 四、抉择建议

### 优先做 Hook（现在）

理由：
- 当前 agent_loop 里安全、权限、审计三件事已经让代码臃肿
- Hook 的 exit_code 0/1/2 协议天然匹配安全拦截需求
- 实现代价小（60 行 HookManager），收益立竿见影

### Event Bus 在任务系统启动后加入（近期）

理由：
- 任务状态变更通知（task.created / task.completed）是多模块订阅的
- 多 Agent 的 agent.idle / agent.spawned 是天然的 Event Bus 场景
- Event Bus 可以做在 Hook 之上（Hook handler 内部 emit 事件）

### 状态机在 Plan-Execute 验证后引入（远期）

理由：
- 需要任务系统的 API 先稳定
- 状态机的接口设计依赖任务系统的实际使用模式
- 先做 Hook + Event Bus 可以保护状态机重构时的外部接口

---

## 五、参考

- [s08-hook-system.md](../learn-claude-code/docs/zh/s08-hook-system.md) — Hook 系统设计
- [DOC-8-task-permission-system.md](./DOC-8-task-permission-system.md) — 任务权限系统（含状态机）
- [s03-todo-write.md](../learn-claude-code/docs/zh/s03-todo-write.md) — 会话内规划
- [s04-subagent.md](../learn-claude-code/docs/zh/s04-subagent.md) — 子 Agent 上下文隔离
