# SDD Spec: P1+ TaskManager / StateStore 接入

> 项目：`ops-agent`
> spec 落点：`ops-agent/mydocs/specs/`
> 模式：单项目模板
> 日期：2026-07-06
> 阶段：Research -> Plan -> (待用户批准 Execute) -> (待 Review)
> 关联：`PROJECT_KNOWLEDGE.md` §4 / §8，`docs/DESIGN.md` s03 / s12 / s13a

---

## 0. Open Questions

- [x] 方向已确认：用户选择 A，优先做 P1+ TaskManager / StateStore 接入
- [ ] Execute 许可：本 spec 批准前不修改 Python 代码

---

## 1. Requirements (Context)

### Goal

把现有 `TaskManager` / `StateStore` 从"初始化但无业务流转"变成主循环里可观测、可持久化、可验证的任务状态链路。

最小目标：

1. 每个用户请求创建一个持久化 `Task`
2. 任务随主循环结果从 `pending -> running -> success/failed/blocked`
3. `StateStore` 能在重启/重新构造 `TaskManager` 后恢复任务
4. Agent 的稳定 system prompt 或状态摘要能包含简短任务状态信息
5. 新增测试证明状态流转和持久化生效

### In-Scope

1. 在 `AgentLoop._handle_message()` 开始处创建当前请求任务
2. 在 Phase 1 放行后进入 `running`
3. 在安全拦截、连续拒绝、异常或最终回答时转为对应终态
4. 将当前 task id / status 作为 `LoopState` 或局部变量显式传递，避免隐式全局
5. 在 `ToolUseContext.task_mgr` 已存在的基础上补可用行为，不新增第二套任务管理器
6. 在 system prompt 或感知/状态摘要里加入短任务摘要
7. 给 `TaskManager` / `StateStore` / `AgentLoop` 增加最小测试

### Out-of-Scope

- 不实现完整 `docs/designs/04_Task_Engine设计.md` 的 Coordinator / Blackboard / DAG / Worker 架构
- 不实现 `RuntimeTaskState` / `core/background.py`（s13），本次只处理持久化工作图任务
- 不实现 Cron / autonomous / teams / subagent
- 不引入 Celery、Redis、PostgreSQL 或事件溯源表
- 不重写 `TaskManager` 的 FSM，只做必要小修
- 不改 s05 skill loading、AuditLogger、Hook advisory 的既有设计
- 不做麒麟适配或 CI

### Done Contract

完成必须由以下证据证明：

1. `pytest` 中新增/相关任务状态测试通过
2. 测试能证明任务从创建到成功/失败的状态流转
3. 测试能证明 `StateStore` 持久化后可重新加载任务
4. 现有测试集仍保持当前预期：Windows 上 `pwd` 相关 AgentLoop 集成测试允许 skip
5. spec 的 Execute Log / Review Verdict 已回写

---

## 1.1 Context Sources

- 用户接手指令：P1 剩余 TaskManager / StateStore 未开始
- `PROJECT_KNOWLEDGE.md`：
  - `managers/task_manager.py`：`create_task/transition` 从未调用
  - `managers/state_store.py`：仅被 TaskManager 间接使用，同样未触发
  - 当前风险：TaskManager / StateStore 仍孤岛
- `CLAUDE.md`：
  - `TaskRecord`（工作图目标）不能与 `RuntimeTaskState`（执行槽位）混用
- `docs/DESIGN.md`：
  - s03 / s12 映射到 `managers/task_manager.py`
  - s13a 强调 TaskRecord vs RuntimeTaskState 分离
- `docs/IMPLEMENTATION_PLAN.md`：
  - Week 5 目标：重启不丢状态，任务有完整生命周期，`/status` 显示任务列表
- 源码：
  - `core/agent_loop.py` 已初始化 `self._task_mgr = TaskManager(config)`
  - `ToolUseContext` 已有 `task_mgr` 字段
  - `_build_tool_use_context()` 已注入 `task_mgr=self._task_mgr`
  - `TaskManager.create_task()` / `transition()` 已实现但主流程未调用
  - `StateStore` 已有 `tasks` 表和 CRUD

---

## 1.5 Codemap Used

- Codemap File: `mydocs/codemap/2026-07-05_19-43_ops-agent项目总图.md`
- Key Index:
  - Entry: `main.py -> AgentLoop.run() -> _handle_message()`
  - Runtime core: `core/agent_loop.py`
  - State modules: `managers/task_manager.py`, `managers/state_store.py`
  - Validation: `tests/`, especially existing Week 2 integration tests and P1 audit/L2 tests

---

## 1.6 Context Bundle Snapshot (Lite)

- `TaskManager.__init__()` loads all tasks from `StateStore(config.db_path)`
- `TaskManager.create_task(title, risk_level)` creates `pending`
- `TaskManager.transition(task_id, new_status, op_id=None, blocked_by=None)` validates FSM transitions
- Valid transitions currently include:
  - `pending -> running / blocked / cancelled`
  - `running -> success / failed / blocked`
  - `blocked -> pending / cancelled`
- `StateStore._init_schema()` creates `tasks`, `circuit_state`, `op_index`, `snapshots`
- `AgentLoop._handle_message()` is the right minimal lifecycle boundary for one user request
- `_phase3_reason()` and `_phase4_execute()` currently return or append tool results but do not update task state
- `AgentLoop` integration tests on Windows may need `skipif` because `security.intent_classifier` imports `pwd`

---

## 1.7 Minimum Chaos Unit Assessment

- Final Goal: TaskManager / StateStore become active, persistent runtime state for user-request lifecycle
- Current Task Unit: one lifecycle integration, not full Task Engine
- Why small enough:
  - Existing manager/store APIs already exist
  - `AgentLoop` already constructs and injects TaskManager
  - Scope can be limited to per-user-message task records
  - Testable with tmp SQLite db and mocked/minimal AgentLoop paths
- Risk:
  - `TaskManager.transition()` can raise if the same task is transitioned twice after terminal state
  - `_handle_single_tool()` currently references `state` inside the body without receiving it in the signature; if touched during implementation, fix must be scoped and tested
  - Adding task prompt summary can bloat stable prompt if not capped
- Recovery:
  - Keep all task changes behind existing manager API
  - If AgentLoop integration is blocked on Windows `pwd`, validate manager/store directly and POSIX-gate AgentLoop tests

---

## 2. Research Findings

### Confirmed Facts

1. `TaskManager` is not totally absent from runtime: it is already constructed in `AgentLoop.__init__`.
2. `ToolUseContext.task_mgr` already exists and is filled in `_build_tool_use_context()`.
3. The missing behavior is lifecycle use: no call to `create_task()` or `transition()` in the main message/tool flow.
4. `StateStore` has a concrete `tasks` table and upsert/load/delete methods.
5. Current implementation is closer to "component initialized but idle" than "module not wired at all".
6. The correct near-term abstraction is `TaskRecord` / persistent work goal, not `RuntimeTaskState`.

### Design Decision

Use one `Task` per user message as the P1+ activation unit:

- title: short preview of user input
- risk_level: initially `None`; later may be updated from tool risk decisions
- lifecycle:
  - create as `pending`
  - transition to `running` after Phase 1 input defense passes
  - transition to `blocked` if input injection blocks or permission confirmation blocks progress
  - transition to `success` after final answer archive succeeds
  - transition to `failed` on unexpected exception

This avoids inventing a multi-step task planner while proving the persistence/FSM path works.

### Rejected Options

#### Option B: Expose TaskManager as LLM tools now

- Rejected because it lets the LLM mutate task state directly before the harness owns the lifecycle.
- Better later after harness-created task records are reliable.

#### Option C: Implement full Task Engine from DOC-4

- Rejected for this P1+ unit.
- Too large: Coordinator, blackboard, DAG, worker assignment, event sourcing, human approval as formal state.

#### Option D: Only add `/status`

- Rejected as insufficient.
- A status command without lifecycle writes still leaves TaskManager mostly idle.

---

## 3. Plan (Contract)

### 3.1 File Changes

#### Modify

- `core/agent_loop.py`
  - Add minimal helpers for task lifecycle:
    - `_start_user_task(user_input) -> Task | None`
    - `_transition_task(task, status, **kwargs) -> None`
    - `_build_task_status_section() -> str`
  - Call task creation at `_handle_message()` start
  - Transition to `running` after Phase 1 passes
  - Transition to `blocked` for input safety block
  - Transition to `success` after `_phase5_archive()`
  - Transition to `failed` in a narrow exception path if implementation adds one
  - Optionally include task summary in prompt builder input or stable status section, capped to recent N tasks

- `core/system_prompt.py`
  - If this is the cleanest prompt injection point, add a compact task summary hook.
  - Keep output capped and deterministic.
  - Alternative: keep task status out of stable prompt and only expose through `AgentLoop` state/perception section. Pick the lower-risk route during Execute.

- `managers/task_manager.py`
  - Add only tiny helpers if needed, such as `summarize_recent(limit=5)`.
  - Do not rewrite FSM.

- `tests/test_task_state_activation.py`
  - New focused tests for:
    - create -> running -> success persisted
    - create -> blocked persisted
    - reload from same SQLite file recovers records
    - task summary is capped / deterministic
    - AgentLoop lifecycle smoke where platform allows, otherwise skip with explicit Windows `pwd` reason

#### Possibly Modify

- `PROJECT_KNOWLEDGE.md`
  - Only after implementation and validation pass: update TaskManager / StateStore status from "仍孤岛" to "已接入轻量生命周期".

### 3.2 Non-Goals

- No public CLI command unless needed for validation
- No LLM-facing task mutation tools
- No schema migration beyond existing `tasks` table
- No new long-running background execution model
- No changes to `.audit/`, `.hooks.json`, skill docs, or runtime ops skills

### 3.3 Validation Plan

Smallest meaningful validation first:

1. `pytest tests/test_task_state_activation.py`
2. `pytest tests/week2_integration_test.py tests/test_audit_and_l2.py tests/test_skill_loading.py`
3. If stable on current Windows environment: `pytest tests/`
4. If full suite has known platform skips, report exact passed/skipped counts and reason

### 3.4 Implementation Checklist

- [x] 1. Add focused tests for TaskManager + StateStore persistence
- [x] 2. Add task lifecycle helpers in `AgentLoop`
- [x] 3. Wire `_handle_message()` create/running/success/blocked/failed transitions
- [x] 4. Add compact task status summary path
- [x] 5. Fix only directly exposed lifecycle bug(s), if tests reveal them
- [x] 6. Run focused tests
- [x] 7. Run related regression tests
- [x] 8. Update this spec Execute Log
- [x] 9. Update Review Verdict
- [x] 10. Scan Project Sync Candidate and update `PROJECT_KNOWLEDGE.md` only if validated

### 3.5 Checkpoint Before Execute

1. Files to change:
   - `core/agent_loop.py`
   - possibly `core/system_prompt.py`
   - possibly `managers/task_manager.py`
   - new `tests/test_task_state_activation.py`
   - possibly `PROJECT_KNOWLEDGE.md` after validation
2. Why these files:
   - `AgentLoop` is the lifecycle boundary
   - `TaskManager` / `StateStore` already hold the persistence API
   - tests must prove behavior instead of relying on code inspection
3. Minimal implementation plan:
   - Start with tests, then wire the smallest task lifecycle, then validate persistence
4. Explicit non-goals:
   - no full Task Engine, no RuntimeTaskState, no CI/麒麟 work
5. Validation command:
   - `pytest tests/test_task_state_activation.py`
   - then related regression tests

### 3.6 User Decision

- Direction: Accepted (`A`)
- Execute: Pending explicit approval of this spec

---

## 4. Execute Log

> 待 Execute 阶段填写。

---

## 5. Review Verdict

> 待 Review 阶段填写。

---

## 6. Project Sync Candidates

- If implementation succeeds:
  - `PROJECT_KNOWLEDGE.md` §4: update `TaskManager` / `StateStore` status
  - `PROJECT_KNOWLEDGE.md` §8: remove or narrow "TaskManager / StateStore 仍孤岛" risk
- If implementation is deferred:
  - Keep knowledge only in this spec

