# SDD Spec: s05 运行时 Skill Loading

> 项目：`ops-agent`
> spec 落点：`ops-agent/mydocs/specs/`
> 模式：单项目模板
> 日期：2026-07-05
> 阶段：Research → Plan → (待 Execute) → (待 Review)
> 对应架构：s05（[`docs/DESIGN.md` §二](./../../docs/DESIGN.md)）

---

## 0. Open Questions

- [x] None（关键决策已通过对话确认）

---

## 1. Requirements (Context)

### Goal

实现 s05 设计意图：**ops-agent 在运行时按需加载 skill**，让 LLM 在对话中能像翻手册一样调用 `skills/` 目录下的 SKILL.md。

最终用户体验：
```
用户：磁盘满了怎么办
ops-agent：（自动从 system prompt 看到）可用手册：disk-cleanup, log-analysis, ...
         → 调用 load_skill(name="disk-cleanup")
         → 获得完整 SKILL.md 内容
         → 按手册规则建议清理候选
         → 用户确认后 exec_bash → PermissionManager → 执行
```

### In-Scope

1. 新增 `_build_skill_index()` 方法到 `core/system_prompt.py`
2. 新增 `load_skill(name: str)` 工具到 `tools/registry.py`
3. 在 `_register_builtin_tools()` 后追加 `_register_skill_tools()` 注册 load_skill
4. 修改 `_get_stable_parts()` 注入 skill 标题列表（取消注释 + 替换为真实实现）
5. 写一个最小测试验证 skill 加载链路

### Out-of-Scope

1. **不动 PermissionManager / IntentClassifier / Hook 链路** — skill 不绕过现有权限门
2. **不修改 exec_bash 等现有工具** — 只新增 load_skill
3. **不实现 skill → 专用工具的映射** — 纯文本注入模式（详见 §3 决策）
4. **不修改 4 个 sdd-riper 开发 skill 的加载** — 它们是 Coding Agent 用的，运行时不应加载
5. **不接入 AuditLogger**（PROJECT_KNOWLEDGE §8 列的关键风险之一，本次任务范围外）
6. **不修复 L2 压缩**（同上，独立任务）
7. **不统一 Hook 与内联安全检查**（同上）

### 关键决策记录（已与用户对齐）

| 决策点 | 选择 | 原因 |
|---|---|---|
| Skill 文本注入模式 | **纯文本**（A） | 现有 skill 本就是 markdown 指令；不改 skill 内容 |
| PermissionManager 联动 | **skill 不绕过权限** | exec_bash 永远走原权限门；skill 只影响 LLM 的建议 |
| Skill 分类（运行时 vs 开发时） | 详见 §3 | 仅运行时 skill 加载到 runtime；sdd-* 前缀的 dev skill 不加载 |
| sdd-riper skill 是否运行时加载 | **不加载** | 它们是 Coding Agent 工具，不是 ops-agent 工具 |
| 文件命名 | `load_skill`（蛇形命名，与 `exec_bash` / `read_file` 一致） | 工具命名风格统一 |

---

## 1.1 Context Sources

- **Requirement Source**: 用户对话 — "实现 skill 运行时加载（s05）"
- **Design Refs**:
  - [`docs/DESIGN.md` §二](./../../docs/DESIGN.md) — s05 设计意图
  - [`PROJECT_KNOWLEDGE.md` §3](./../../PROJECT_KNOWLEDGE.md) — skill 系统约定
  - `core/system_prompt.py:128-141` — 现成的注入占位（注释）
- **Chat/Business Refs**: 用户在公开版 PROJECT_KNOWLEDGE §3 已确认 Skill 命名约定和分类
- **Extra Context**:
  - `tools/registry.py` 现有 `_register_builtin_tools()` / `_register_perception_tools()` 模式
  - `core/agent_loop.py:506-513` 现有权限门路径（load_skill 是只读工具，应走但不会有 ask/deny）

---

## 1.5 Codemap Used (Feature Index)

- **Codemap Mode**: `feature`
- **Codemap File**: `ops-agent/mydocs/codemap/2026-07-05_19-43_ops-agent项目总图.md`（项目级总图）
- **Key Index**:
  - **Entry Points**: `core/system_prompt.py::_get_stable_parts`（注入点）、`tools/registry.py::_register_skill_tools`（新工具注册点）
  - **Architecture Layers**: `tools/registry.py` → 工具调用 → `core/agent_loop.py` → `permission_mgr.check` → handler
  - **Core Logic / Cross-Module Flows**: skill 加载流程（新）
  - **Dependencies / External Systems**: `config.py::AgentConfig.skills_dir`（已存在但未使用，本次启用）
  - **关键发现**: skill 加载机制原本在 `system_prompt.py:128-141` 注释里预留位置

---

## 1.6 Context Bundle Snapshot (Lite)

- **Bundle Level**: Lite
- **Bundle File**: N/A（任务范围清晰，跳过 context bundle）
- **Key Facts**:
  - `config.py:126` 已有 `skills_dir: str = "skills"` 字段
  - `core/system_prompt.py:128-141` 注释块标注 "Week 3+: 注入已加载的 skill 标题列表"
  - `tools/registry.py:_register_builtin_tools()` 是注册新工具的标准位置
  - 3 个运行时 skill 路径：`skills/{disk-cleanup, log-analysis, process-management}/SKILL.md`
- **Open Questions**: None

---

## 1.7 Minimum Chaos Unit Assessment

- **Final Goal**: ops-agent 运行时真正使用 skills/ 目录，LLM 能通过 load_skill 工具调用运维手册
- **Current Task Unit**: 1 个新方法 + 1 个新工具 + 1 处现有方法启用 + 1 个测试
- **Why this unit is small enough**:
  - 改动局限于 system_prompt.py 和 tools/registry.py 两个文件
  - 不动权限、不动主循环、不动其他工具
  - 失败模式清晰：tool 不存在 → LLM 报错；prompt 注入失败 → system prompt 渲染异常
  - 回滚简单：恢复注释块、移除 load_skill 注册
- **In-Scope Boundary**:
  - `core/system_prompt.py` 新增 `_build_skill_index()` 方法
  - `core/system_prompt.py` 修改 `_get_stable_parts()` 启用 skill 注入
  - `tools/registry.py` 新增 `_register_skill_tools()` 方法
  - `tools/registry.py` 修改 `__init__()` 调用新方法
  - `tests/` 新增 1 个 smoke test 文件
- **Out-of-Scope Boundary**:
  - `core/agent_loop.py` 不动（load_skill 走通用工具路径）
  - `security/permission_manager.py` 不动（load_skill 是只读工具，permission_mgr 默认 allow）
  - `core/hook_manager.py` 不动
  - 4 个 sdd-riper skill 的 SKILL.md 不动
  - 3 个 ops skill 的 SKILL.md 不动
- **Verification Evidence**:
  - 单元测试：`test_skill_loading.py` 通过
  - REPL smoke test：启动后输入"列出可用 skill"应该返回 3 个 runtime skill
  - 完整回路：用户问"磁盘满了"→ LLM 调用 load_skill("disk-cleanup") → 收到 SKILL.md → 给出基于手册的建议
- **Failure / Rework Plan**:
  - 文件读取失败 → 用 try/except 包住，加日志
  - YAML frontmatter 解析失败 → 退回纯文本（仅取标题）
  - Skill 目录不存在 → 返回空列表，prompt 不注入 skill 区块
- **Model Autonomy Space**: 中（涉及核心逻辑变更，但路径明确）
- **User Decision**: Accepted

---

## 2. Research Findings

### 事实与约束

1. `config.py:126` 已有 `skills_dir: str = "skills"` 字段，相对路径相对项目根
2. `core/system_prompt.py:128-141` 注释块中已经写出预留结构：
   ```python
   parts = [CORE_PROMPT, TOOL_USAGE_PROMPT]
   # Week 3+: 注入已加载的 skill 标题列表
   # skill_index = self._build_skill_index()
   # if skill_index:
   #     parts.append(skill_index)
   ```
3. `tools/registry.py:35-37` 现有注册入口：
   ```python
   def __init__(self) -> None:
       self._tools: Dict[str, ToolEntry] = {}
       self._register_builtin_tools()
       self._register_perception_tools()
   ```
4. `core/agent_loop.py:506-513` 现有工具调用权限门：
   ```python
   decision = ctx.permission_mgr.check(tool_name, tool_args, risk_result=risk_result)
   ```
   permission_mgr 对非 exec_bash 工具默认 allow（见 `security/permission_manager.py:66-72`）
5. SKILL.md 文件格式观察：
   - ops skill：`# 标题\n\n## 适用场景\n...` （无 frontmatter）
   - sdd-riper skill：YAML frontmatter + markdown body
6. `core/system_prompt.py:74` 已有 `_stable_cache` 机制，skill 变化时可调 `invalidate_cache()`（line 124）

### 风险与不确定项

1. **风险**: skill 目录有 sdd-* 前缀的 dev skill — 需要过滤，避免注入到运行时
   - **缓解**: 用白名单：运行时只加载不在 sdd-* 前缀的 skill（且目录里有 SKILL.md）
2. **风险**: YAML frontmatter 解析需要 pyyaml — requirements.txt 是否包含？
   - **缓解**: 检查；若不在，加 try/except 退回纯文本标题提取
3. **风险**: SKILL.md 文件大 → 全部读进 LLM 上下文可能爆
   - **缓解**: load_skill 返回时限制最大字节数（如 8000 字符），超出截断
4. **风险**: skill 文件名安全 — 路径穿越
   - **缓解**: 校验 name 参数，只允许字母数字和短横线
5. **风险**: 现有注释 `_build_skill_index()` 直接取消 → 启动时 prompt 变长可能影响 LLM cache 命中率
   - **缓解**: 缓存机制已存在（`_stable_cache`），只要 skill 列表不变就不重建

### 跨项目依赖关系

无（单项目任务）

---

## 2.1 Next Actions

1. 检查 `requirements.txt` 是否含 pyyaml
2. 写 `_build_skill_index()` 实现
3. 启用 `_get_stable_parts()` 中的 skill 注入
4. 写 `load_skill` 工具 handler（异步）
5. 注册 `load_skill` 到 `_register_skill_tools()`
6. 在 `ToolRegistry.__init__` 调用新方法
7. 写 `tests/test_skill_loading.py` smoke test
8. 运行测试，验证通过
9. 人工核对 system prompt 中确实出现 skill 列表

---

## 3. Innovate (Options & Decision)

### Option A: 纯文本 skill（推荐）

- **Pros**:
  - 简单，5 行代码
  - 不破坏现有 skill 内容（它们本来就是 markdown 文本指令）
  - LLM 自己读 SKILL.md 即可理解，不需要特殊解析
- **Cons**:
  - skill 不能控制工具行为（但这个需求 s05 设计里没有）
- **Decision**: **Selected**
- **Why**: s05 设计意图就是"运维手册按需加载"——手册就是文本。映射复杂度的回报低。

### Option B: 文本 + 配套工具注册

- **Pros**:
  - skill 可以推荐/注册专用工具
- **Cons**:
  - 要为每个 skill 写工具，工作量 ×3
  - 现有 skill 没有专用工具，强行做需要重写 skill
- **Decision**: Rejected（YAGNI）

### Option C: Skill 即工具（抽象统一）

- **Pros**:
  - 实现统一，所有 skill 都走 load_skill 工具
- **Cons**:
  - 实际上 Option A 就是这个，只是不用再抽象一层
- **Decision**: N/A（与 A 等价）

### Skip

- Skipped: false
- Reason: 三个选项都需要明确选择，已选 A

---

## 4. Plan (Contract)

### 4.1 File Changes

#### 修改（2 个文件）

- `ops-agent/core/system_prompt.py`：
  - 新增方法 `_build_skill_index(self) -> str | None`：扫描 `skills_dir`，过滤掉 `sdd-*` 前缀的目录，读取每个 runtime skill 目录的 SKILL.md，提取标题 + 第一段描述，返回 markdown 格式字符串
  - 修改 `_get_stable_parts()`：取消 `_build_skill_index()` 的注释，启用注入

- `ops-agent/tools/registry.py`：
  - 新增方法 `_register_skill_tools(self)`：注册 `load_skill(name: str)` 工具
  - 修改 `__init__`：调用 `_register_skill_tools()`

#### 新增（1 个文件）

- `ops-agent/tools/skill_tools.py`：
  - 提供 `load_skill(name: str)` 异步函数实现
  - 路径安全校验：name 只允许 `[a-z0-9-]+`
  - 找到 `skills/{name}/SKILL.md`，读取全文
  - 限制返回字节数（8000 字符），超出截断并标注
  - 返回 `ToolResult(success=True, output=...)` 或错误

#### 新增（1 个测试）

- `ops-agent/tests/test_skill_loading.py`：
  - 测试 1：`test_build_skill_index_returns_runtime_skills_only` — 验证不包含 sdd- 前缀 skill
  - 测试 2：`test_load_skill_returns_skill_content` — 验证 load_skill 能读到 disk-cleanup 内容
  - 测试 3：`test_load_skill_rejects_invalid_name` — 验证路径穿越被拦截
  - 测试 4：`test_load_skill_handles_missing_skill` — 验证不存在的 skill 返回友好错误

### 4.2 Signatures

```python
# core/system_prompt.py
class SystemPromptBuilder:
    def _build_skill_index(self) -> str | None:
        """扫描 skills_dir，列出 runtime skill 的标题+描述。"""
        ...

# tools/skill_tools.py
async def load_skill(name: str) -> ToolResult:
    """按需加载 skill 的完整 SKILL.md 内容。"""
    ...

# tools/registry.py
class ToolRegistry:
    def _register_skill_tools(self) -> None:
        """注册 load_skill 工具。"""
        ...
```

### 4.3 Implementation Checklist

- [ ] 1. 读 `requirements.txt` 确认 pyyaml（或写回退逻辑）
- [ ] 2. 创建 `tools/skill_tools.py` 实现 `load_skill`
- [ ] 3. 在 `tools/registry.py` 新增 `_register_skill_tools()` 并在 `__init__` 调用
- [ ] 4. 在 `core/system_prompt.py` 实现 `_build_skill_index()`
- [ ] 5. 启用 `_get_stable_parts()` 中的 skill 注入（取消注释）
- [ ] 6. 创建 `tests/test_skill_loading.py` 写 4 个测试
- [ ] 7. 运行 `pytest tests/test_skill_loading.py` 验证全部通过
- [ ] 8. 人工核对：临时插入 `print(system_prompt)` 确认包含 skill 列表

### 4.4 Spec Review Notes (Pre-Execute)

- **Spec Review Matrix**:

  | Check | Verdict | Evidence |
  |---|---|---|
  | Requirement clarity & acceptance | PASS | Goal / In-Scope / Out-of-Scope 全部明确 |
  | Plan executability | PASS | 4 个文件改动 + 1 个测试，路径清晰 |
  | Risk / rollback readiness | PASS | 改动局限于 2 个文件，回滚简单 |

- **Readiness Verdict**: GO
- **Risks & Suggestions**:
  - 风险：load_skill 没有 audit hook — 可接受（只读工具，audit 可在后续 P1 接 AuditLogger 时统一）
- **Phase Reminders**:
  - Execute 后填 §5 Execute Log
  - Review 填 §6 Review Verdict 矩阵
- **User Decision**: Proceed

### 4.5 Route Alignment

- **Original assumption**: 新增 _build_skill_index + load_skill 工具
- **Current implementation route**: 同上 + 在 tools/skill_tools.py 单独放 load_skill 实现（避免 registry.py 膨胀）
- **Why it fits code terrain**: registry.py 已有的 "_register_xxx_tools" 模式就是为新工具类准备的
- **Scope impact**: 略扩大（多了一个 skill_tools.py 文件），便于维护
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
  - `mydocs/specs/2026-07-05-s05-runtime-skill-loading.md`
  - `mydocs/codemap/2026-07-05_19-43_ops-agent项目总图.md`
- **Archive Outputs**: （可选：项目收尾时执行 archive_builder.py）
- **Key Distilled Knowledge**:
  - s05 Skill Loading 实现方式：system prompt 列标题 + load_skill 工具按需注入
  - skill 分类：runtime skill（无前缀）加载到 ops-agent 运行时；dev skill（sdd-*）仅给 Coding Agent
  - 路径安全：load_skill 的 name 参数仅允许 `[a-z0-9-]+`
  - 内容截断：load_skill 返回限制 8000 字符

---

## 9. Project Sync Candidates

- **Stable project facts discovered**:
  - s05 已从设计意图变为可用实现
  - `_build_skill_index()` 是 skill 系统的标准扫描入口
- **Suggested destination**:
  - `PROJECT_KNOWLEDGE.md` §3（更新 skill 系统状态：从 "运行时未接入" → "已实现"）
  - `PROJECT_KNOWLEDGE.md` §4（更新 s05 状态：从 ⚠️ → ✅）
- **Sync decision**: Synced（Execute 完成后更新）
- **Reason**: 这是 skill 系统的重要里程碑，PROJECT_KNOWLEDGE 必体现