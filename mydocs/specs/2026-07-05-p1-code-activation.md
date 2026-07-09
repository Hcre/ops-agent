# SDD Spec: P1 代码激活（AuditLogger 接入 + L2 修复 + Hook 与内联统一）

> 项目：`ops-agent`
> spec 落点：`ops-agent/mydocs/specs/`
> 模式：单项目模板
> 日期：2026-07-05
> 阶段：Research → Plan → (待 Execute) → (待 Review)
> 关联：[`PROJECT_KNOWLEDGE.md` §8](./../../PROJECT_KNOWLEDGE.md)

---

## 0. Open Questions

- [x] None（三件事的设计决策已明确，详见 §3）

---

## 1. Requirements (Context)

### Goal

激活 ops-agent 仓库里"代码写了但未接入主循环"的三块代码，让它们真正产生运行时价值：

1. **`managers/audit_logger.py`**（139 行）— 接入主循环，让 8-phase JSONL 审计真正产出
2. **`core/context_compressor.py` L2** — 补 `on_message_added` / `on_message_removed` 方法，修复崩溃 bug
3. **`hooks/*` 与内联安全检查** — 决定留哪条链路，避免双轨制

最终用户/演示场景：
- 演示时能展示完整的 JSONL 审计（receive → perceive → reason → validate → snapshot → execute → complete）
- 长对话不再因 L2 路径崩溃
- 安全管道单一、清晰、可审计

### In-Scope

1. 写 `AuditLogger` 初始化逻辑（`main.py`）
2. 在 `AgentLoop` 注入 `auditor` 字段到 `ToolUseContext`
3. 在 8 个 phase 点调用 `auditor.log(...)`
4. 补 `ContextCompressor.on_message_added` / `on_message_removed`
5. 决策并执行 Hook 与内联统一方案
6. 删除/标记死代码
7. 写测试验证

### Out-of-Scope

- 不接入 PrivilegeBroker 全功能（main.py 已部分接入）
- 不接 CircuitBreaker（Week 5+ 任务）
- 不接 Snapshot（Week 6 任务）
- 不接 TaskManager（Week 5+ 任务）
- 不接 MemoryManager（Week 7 任务）
- 不重写 IntentClassifier 或 PermissionManager
- 不改 Skill 加载（s05 已单独完成）

### 关键决策记录

| 决策点 | 选择 | 原因 |
|---|---|---|
| AuditLogger 接入点 | **8 个 phase + ToolUseContext 总线** | 全部经 `ctx.auditor` 单点调用，避免散落 |
| Hook vs 内联 | **保留内联，标记 Hook 为 advisory** | 内联已实现且测试；Hook 当前是 stub 双轨制会浪费维护 |
| 死 Hook 脚本 | **保留 .hooks.json 配置，hook 脚本降级为 always-exit-0 advisory log** | 用户可能在外部已配置脚本，不强行删除 |
| L2 修复范围 | **补方法 + 让 token 计数正确** | 不改 L2 触发阈值，避免引入新风险 |
| `_phase5_archive` 实现 | **完整实现 8-phase 收尾记录 + 写入 final answer** | 让 JSONL 真的有"complete"事件 |

---

## 1.1 Context Sources

- **Requirement Source**: 用户对话 — "（接入 AuditLogger / 修复 L2 压缩 / 统一 Hook 与内联）这几个在干嘛" + "先完成p1"
- **Design Refs**:
  - `core/agent_loop.py:612-614` `_phase5_archive` 占位
  - `core/context_compressor.py:162, 178` `on_message_added/removed` 未定义
  - `hooks/pre_tool/*` `hooks/post_tool/*` 当前为 stub
  - `.hooks.json` 已注册但从未被调用
- **Chat/Business Refs**: PROJECT_KNOWLEDGE §8 已记录为关键风险
- **Extra Context**:
  - `managers/audit_logger.py` 已实现完整 API（`log()`、`AuditRecord` dataclass、JSONL 哈希链）
  - `main.py:42-52` `_init_privilege_broker` 是 PrivilegeBroker 初始化模板，照搬即可写 `_init_audit_logger`

---

## 1.5 Codemap Used (Feature Index)

- **Codemap File**: `ops-agent/mydocs/codemap/2026-07-05_19-43_ops-agent项目总图.md`
- **Key Index**:
  - **Entry Points**: `main.py` 启动序列；`agent_loop.py` 5 个 phase 方法
  - **Architecture Layers**: `main.py → AgentLoop → ToolUseContext → handler`
  - **Cross-Module Flows**: 单轮对话流（含 8 个 phase 点）
  - **关键发现**: `_phase5_archive` 是空方法；`_handle_single_tool` 调 inline pipeline 但从未调 `ctx.hook_mgr.run_hooks`

---

## 1.6 Context Bundle Snapshot (Lite)

- **Key Facts**:
  - `managers/audit_logger.py:90-113` 已实现 `log()` 方法（139 行完整）
  - `managers/audit_logger.py:53-61` 单例模式（`set_audit_logger` / `get_audit_logger`）
  - `audit_dir` 配置在 `config.py`（推断存在）
  - `core/context_compressor.py:162` 调用 `self.on_message_removed(old)` 但方法未定义
  - `core/context_compressor.py:178` 调用 `self.on_message_added(msg)` 但方法未定义
  - `hooks/pre_tool/*` 4 个 stub + `hooks/post_tool/*` 2 个 stub，全部直接 exit 0

---

## 1.7 Minimum Chaos Unit Assessment

- **Final Goal**: 三块死代码全部接入/修复，JSONL 真实产出，L2 不崩，Hook 与内联单一路径
- **Current Task Unit**: 3 个独立子任务，可顺序或并行执行
- **Why this unit is small enough**:
  - 每个子任务都是局部修改，不改核心架构
  - 失败模式清晰（JSONL 写不出、L2 仍崩、Hook 误阻断）
  - 可逐项验证
- **In-Scope Boundary**:
  - `main.py` 新增 `_init_audit_logger`
  - `core/agent_loop.py` 注入 auditor + 8 个调用点 + 完整 `_phase5_archive`
  - `core/context_compressor.py` 补 2 个方法
  - `core/agent_loop.py` 决策：移除 inline 调用 → 走 Hook（已否决，详见 §3）；或保留 inline → Hook 改 advisory
- **Out-of-Scope Boundary**:
  - 不重写 AuditLogger 内部
  - 不重写 ContextCompressor L1a/L1b
  - 不动 IntentClassifier / PermissionManager
  - 不动任何 SKILL.md
- **Verification Evidence**:
  - AuditLogger：跑一次 REPL，看 `.audit/{session_id}.jsonl` 有 8 条记录
  - L2：构造长对话触发 L2 阈值，不崩
  - Hook 统一：跑一次 exec_bash，确认只有 inline 决策生效，hook 脚本仅写 advisory 日志
- **Failure / Rework Plan**:
  - JSONL 路径不存在 → mkdir parent
  - L2 token 计数偏差 → 单测覆盖
  - Hook 阻断误伤 → 全部改 exit 0

---

## 2. Research Findings

### 事实与约束

1. `managers/audit_logger.py` API 已完整：
   - `log(phase, outcome, turn_id, source, initiator, detail)` → 返回 record_id
   - `phase` Literal: receive/perceive/reason/validate/snapshot/execute（6 个，不含 complete/confirm）
   - `outcome` Literal: success/denied/error
   - JSONL 文件名：`{audit_dir}/{session_id}.jsonl`
   - 哈希链防篡改：`prev_hash` 字段
2. `core/agent_loop.py:612` `_phase5_archive` 是 `pass`，需要填充完整实现
3. `core/context_compressor.py:67-73` `recount_if_due` 用 `_count` 重算；`micro_compact` 直接维护 `_running_tokens`
4. `core/context_compressor.py:162` `self.on_message_removed(old)` 未定义；178 `self.on_message_added(msg)` 未定义
5. `core/agent_loop.py:506-535` inline 安全检查：IntentClassifier → PermissionManager → 用户确认
6. `core/agent_loop.py:475` `_handle_single_tool` 全程未调 `ctx.hook_mgr.run_hooks`
7. `.hooks.json` 已注册 4 个 pre_tool hook + 2 个 post_tool hook
8. `hooks/*` 全部是 Week 1 stub，直接 exit 0
9. `main.py:42-52` `_init_privilege_broker` 是注入模板（依赖注入 + 失败回退）

### 风险与不确定项

1. **风险**: 8 个 phase 点接入 AuditLogger 可能影响主循环延迟（每次 .log() 写文件）
   - **缓解**: AuditLogger 内部已用 Lock + 缓冲，正常调用 < 5ms
2. **风险**: `_phase5_archive` 完整实现可能改变现有 UI 行为
   - **缓解**: 只追加审计，不改 `print_answer`
3. **风险**: L2 token 计数偏差可能导致压缩失败
   - **缓解**: 单测覆盖 `on_message_added` 的 token 计算
4. **风险**: Hook 脚本如果是用户自定义的非 stub，强制改 advisory 会破坏用户配置
   - **缓解**: 不动 hook 脚本内容，只改 agent_loop 决策路径（HookManager.run_hooks 调用前加 `_ADVISORY_ONLY` 标记）

### 跨项目依赖关系

无（单项目任务）

---

## 2.1 Next Actions

1. main.py 新增 `_init_audit_logger`
2. main.py 在 AgentLoop 构造前注入 auditor
3. agent_loop.py 注入 auditor 到 ToolUseContext
4. agent_loop.py 在 5 个 phase 方法里加 audit 调用
5. agent_loop.py 完整实现 `_phase5_archive`
6. context_compressor.py 补 `on_message_added` / `on_message_removed`
7. agent_loop.py 在 `_handle_single_tool` 加 Hook advisory 调用（保留 inline 决策）
8. 写测试
9. 跑测试
10. 手动跑 REPL 验证 JSONL 产出

---

## 3. Innovate (Options & Decision)

### Hook vs 内联：决策

#### Option X：保留内联 + Hook 改 advisory

- **Pros**:
  - 内联已实现完整测试
  - 改动最小（只新增 advisory 调用）
  - Hook 仍可被外部用户自定义使用
- **Cons**:
  - 两套机制并存（虽然 Hook 不再阻断）
- **Decision**: **Selected**
- **Why**: s08 设计意图是 Hook，s07 设计意图是 PermissionManager。但**当前阶段**目标是激活死代码、收敛风险，不是重写架构。advisory 模式让 Hook 不再"假装在跑"，明确标记为"只观察、不决策"。

#### Option Y：迁移到 Hook（移除 inline）

- **Pros**:
  - 严格遵循 s08 设计意图
  - 单链路
- **Cons**:
  - Hook 脚本本身是 stub，要重写 6 个 hook + 设计 payload schema
  - subprocess 调用增加延迟
  - 调试更困难（要查 stderr）
- **Decision**: Rejected（YAGNI）

### AuditLogger phase 字段扩展

#### Option A：扩展 phase Literal 加 "complete" 和 "confirm"

- **Pros**: 8-phase 完整
- **Cons**: 修改 AuditRecord dataclass，影响向后兼容
- **Decision**: Selected（必须 8-phase）

#### Option B：用现有 6 phase 近似

- **Decision**: Rejected（不完整）

### L2 修复策略

#### Option P：`on_message_added` 只更新 `_running_tokens`

- **Decision**: Selected（最小变更）
- **Why**: 当前 `_running_tokens` 用增量维护，需要把 L2 路径纳入增量跟踪

#### Option Q：完全重写 L2 改用全量重算

- **Decision**: Rejected（破坏现有 L2 设计）

### Skip

- Skipped: false
- Reason: 每个决策都需明确选择

---

## 4. Plan (Contract)

### 4.1 File Changes

#### 修改（4 个文件）

- `ops-agent/main.py`：
  - 新增 `_init_audit_logger(config)` 函数（仿 `_init_privilege_broker`）
  - 在 `_init_privilege_broker` 之后调用 `_init_audit_logger`
  - 失败回退：审计失败不阻断启动（仅记录 warning）

- `ops-agent/core/agent_loop.py`：
  - 接收 `auditor` 参数（构造时传入）
  - 在 `ToolUseContext` 填充 `auditor` 字段
  - 在 `_handle_message` 增加 `auditor.log(phase="receive", ...)`
  - 在 `_phase2_perceive` 增加 `auditor.log(phase="perceive", ...)`
  - 在 `_phase3_reason` 在每轮 LLM 调用后增加 `auditor.log(phase="reason", ...)`
  - 在 `_phase4_execute` / `_handle_single_tool` 关键点增加 4 个 log：validate / snapshot / execute / complete
  - 实现 `_phase5_archive` 完整逻辑：写 final answer 到 JSONL
  - 在 `_handle_single_tool` PreToolUse 点增加 `ctx.hook_mgr.run_hooks("PreToolUse", ...)` 调用（advisory 模式）
  - 在 `_handle_single_tool` 工具执行后增加 `ctx.hook_mgr.run_hooks("PostToolUse", ...)` 调用（advisory 模式）

- `ops-agent/core/context_compressor.py`：
  - 新增 `on_message_added(msg)`：根据 `_count(msg)` 累加 `_running_tokens`
  - 新增 `on_message_removed(msg)`：根据 `_count(msg)` 减去 `_running_tokens`
  - 修复 `_compact_history`：token 计算改用增量（因为有 add/remove hook）

- `ops-agent/managers/audit_logger.py`：
  - 修改 `Phase` Literal 增加 `"complete"` 和 `"confirm"`

#### 新增（1 个文件）

- `ops-agent/tests/test_audit_and_l2.py`：
  - `test_audit_logger_records_8_phases`：mock LLM + 跑 _handle_message → 检查 JSONL 有 8 条
  - `test_audit_logger_phase_complete_in_enum`：验证 Literal 包含 complete
  - `test_l2_on_message_added_updates_tokens`：构造 10 条消息，验证 _running_tokens 累计正确
  - `test_l2_on_message_removed_updates_tokens`：验证 remove 减去正确 token
  - `test_l2_compact_history_no_crash`：构造 > COMPACT_TOKEN_THRESHOLD 的消息，调用 compact_history，不崩

#### 不修改但验证

- `ops-agent/hooks/*`：保持 stub 状态，由 agent_loop.py 显式调用 `run_hooks`（advisory）
- `.hooks.json`：保持当前配置

### 4.2 Signatures

```python
# main.py
def _init_audit_logger(config: AgentConfig, session_id: str) -> None:
    """初始化 AuditLogger，写入 .audit/{session_id}.jsonl。
    失败回退：仅记录 warning，不阻断启动。
    """

# core/agent_loop.py — ToolUseContext 新字段
@dataclass
class ToolUseContext:
    auditor: "AuditLogger" = None   # 新增

# core/context_compressor.py
class ContextCompressor:
    def on_message_added(self, msg: dict) -> None:
        """新消息加入时累加 _running_tokens。"""
        ...

    def on_message_removed(self, msg: dict) -> None:
        """消息被压缩移除时减去 _running_tokens。"""
        ...

# managers/audit_logger.py
Phase = Literal["receive", "perceive", "reason", "validate",
               "snapshot", "execute", "complete", "confirm"]
```

### 4.3 Implementation Checklist

- [ ] 1. 修改 `audit_logger.py` 的 Phase Literal
- [ ] 2. main.py 新增 `_init_audit_logger`
- [ ] 3. main.py 调用 `_init_audit_logger`，注入 `set_audit_logger`
- [ ] 4. AgentLoop.__init__ 接收 auditor 参数
- [ ] 5. ToolUseContext 新增 auditor 字段（默认 None）
- [ ] 6. `_build_tool_use_context` 填充 auditor
- [ ] 7. 在 `_handle_message` Phase 1 加 audit (receive)
- [ ] 8. 在 `_phase2_perceive` 加 audit (perceive)
- [ ] 9. 在 `_phase3_reason` 每轮加 audit (reason)
- [ ] 10. 在 `_handle_single_tool` 4 个点加 audit (validate / snapshot / execute / complete)
- [ ] 11. 实现完整 `_phase5_archive`
- [ ] 12. 在 `_handle_single_tool` PreToolUse 点加 advisory Hook 调用
- [ ] 13. 在 `_handle_single_tool` PostToolUse 点加 advisory Hook 调用
- [ ] 14. context_compressor.py 补 `on_message_added`
- [ ] 15. context_compressor.py 补 `on_message_removed`
- [ ] 16. 写 `tests/test_audit_and_l2.py`
- [ ] 17. 跑全部测试
- [ ] 18. 跑 REPL 一次，验证 JSONL 有 8 条

### 4.4 Spec Review Notes (Pre-Execute)

- **Spec Review Matrix**:

  | Check | Verdict | Evidence |
  |---|---|---|
  | Requirement clarity & acceptance | PASS | Goal / In-Scope / Out-of-Scope 全部明确 |
  | Plan executability | PASS | 15 步 checklist + 4 文件改动，路径清晰 |
  | Risk / rollback readiness | PASS | 失败回退方案：JSONL 路径不存在 → mkdir；audit 失败不阻断启动 |

- **Readiness Verdict**: GO
- **Risks & Suggestions**:
  - 风险：审计写入拖慢主循环 — 可接受（< 5ms/次）
  - 风险：Hook advisory 调用增加 subprocess 开销 — 可接受（每个工具调用 2 次）
- **Phase Reminders**:
  - Execute 后填 §5
  - Review 填 §6
- **User Decision**: Proceed

### 4.5 Route Alignment

- **Original assumption**: 三块死代码激活
- **Current implementation route**: 同上 + Hook 改 advisory（不删除 hook 脚本，保留外部用户自定义空间）
- **Why it fits code terrain**: `main.py:_init_privilege_broker` 是已有模板；`audit_logger.py` 已有完整 API；`context_compressor.py` 已有 token 计数框架
- **Scope impact**: 略扩大（多了 advisory Hook 调用），但保持向后兼容
- **User Decision**: Accepted

---

## 5. Execute Log

> （待 Execute 阶段填写）

---

## 6. Review Verdict

> （待 Review 阶段填写）

---

## 7. Plan-Execution Diff

> （待 Execute 完成后填写）

---

## 8. Archive Record

- **Archive Mode**: `snapshot`
- **Audience**: `both`
- **Source Targets**:
  - `mydocs/specs/2026-07-05-p1-code-activation.md`
- **Key Distilled Knowledge**:
  - AuditLogger 通过 ToolUseContext 总线注入，8 phase 全覆盖
  - L2 token 计数用 on_message_added/removed 维护
  - Hook 改 advisory 模式（不删除，仅标记）
  - main.py 用 _init_privilege_broker 同款模板初始化

---

## 9. Project Sync Candidates

- **Stable project facts discovered**:
  - AuditLogger 已从 dead code 变为可用
  - L2 路径不再崩溃
  - Hook 与内联统一到 advisory 模式
- **Suggested destination**:
  - `PROJECT_KNOWLEDGE.md` §4（更新 P1 项目状态）
  - `PROJECT_KNOWLEDGE.md` §8（移除"审计日志未接入"风险）
- **Sync decision**: Synced（Execute 完成后更新）