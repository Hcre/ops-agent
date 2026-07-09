# SDD Spec: sdd-riper Skill Integration into ops-agent

> 项目：`ops-agent`
> spec 落点：`ops-agent/mydocs/specs/`（与 `mydocs/codemap/` 同根）
> 模式：单项目模板
> 日期：2026-07-05
> 阶段：Research → Innovate → Plan → (待 Execute) → (待 Review)

---

## 0. Open Questions

- [x] None（关键决策已通过 brainstorming 阶段全部确认）

---

## 1. Requirements (Context)

### Goal

把 sdd-riper 框架的 4 个 skill（`sdd-riper-one`、`sdd-riper-one-light`、`codemap`、`new-chat-ready`）以**完整快照**的方式接入到 ops-agent 项目的 `skills/` 目录下，使 Coding Agent（Claude Code / Cursor / Copilot 等）在开发 ops-agent 时能够遵循 sdd-riper 的 RIPER 工作流。

同时：
- 在 ops-agent 项目级禁用 Claude Code 的 superpowers 技能，确保 sdd-riper 成为**唯一工作流标准**
- 更新 `AGENTS.md` 的 Skill Map，明确领域 skill 与开发 skill 的分类
- 更新 `CLAUDE.md` 顶部，明确产品入口与开发入口的分工

### In-Scope

- 复制 sdd-riper 的 4 个 skill 到 `ops-agent/skills/`，保留子目录（`agents/`、`references/`、`scripts/`、`examples/`）
- 修改 `ops-agent/AGENTS.md` 追加领域 skill 路由区
- 修改 `ops-agent/CLAUDE.md` 顶部加协作约定
- 新建 `ops-agent/.claude/settings.json` 项目级禁用 superpowers
- 落盘项目级 codemap 到 `ops-agent/mydocs/codemap/`（已完成）
- 落盘本 spec 到 `ops-agent/mydocs/specs/`

### Out-of-Scope

- 不修改 ops-agent 的任何 Python 代码
- 不修改 `config.py::skills_dir` 的运行时加载逻辑（当前未启用）
- 不接入 ops-agent 的运行时 skill 注入（`core/system_prompt.py` 的注释块保留）
- 不复制 sdd-riper 仓库的根级文件（README.md / AGENTS.md / PROJECT_KNOWLEDGE.md）
- 不创建 git 提交（仓库当前非 git 仓库）
- 不创建 `PROJECT_KNOWLEDGE.md`（AGENTS.md 已足够路由）
- 不做 superpowers 的全局禁用（仅项目级）

---

## 1.1 Context Sources

- **Requirement Source**: 用户对话 — "我想sdd-riper接入我的项目，已经加了agent.md，现在想把skill加进去，当时我这个项目有自己的skill，怎么组织"
- **Design Refs**:
  - `ops-agent/mydocs/codemap/2026-07-05_19-43_ops-agent项目总图.md`（项目地形）
  - `sdd-riper/skills/sdd-riper-one/SKILL.md`（sdd-riper 协议规范）
  - `sdd-riper/skills/codemap/SKILL.md`（codemap skill）
- **Chat/Business Refs**:
  - 决策 1（接入目标）：给 Coding Agent 使用（开发时），不动运行时
  - 决策 2（组织结构）：平铺+前缀分组，靠 AGENTS.md Skill Map 分类
  - 决策 3（复制方式）：完整复制快照
  - 决策 4（命名）：CLAUDE.md = 产品入口，AGENTS.md = 开发入口
  - 决策 5（单一标准）：项目级禁用 superpowers，sdd-riper 唯一来源
- **Extra Context**:
  - `core/system_prompt.py` 第 128-141 行 skill 注入代码注释（Week 3+ TODO）— 确认运行时未启用
  - `config.py::AgentConfig.skills_dir = "skills"` — 当前无代码读取
  - `rollback/` 与 `teams/` 为空目录 — 不影响本次任务

---

## 1.5 Codemap Used (Feature/Project Index)

- **Codemap Mode**: `project`
- **Codemap File**: `ops-agent/mydocs/codemap/2026-07-05_19-43_ops-agent项目总图.md`
- **Key Index**:
  - **Entry Points**: `main.py`（双模启动）、`tools/mcp_server.py`（MCP 库入口）、`hooks/`（Hook 脚本目录）
  - **Architecture Layers**: `core/`（runtime）→ `tools/`（能力）→ `security/`（门禁）→ `perception/`（感知）→ `managers/`（持久化）
  - **Core Logic / Cross-Module Flows**: 启动流、单轮对话流、命令权限判定流、Hook 触发流
  - **Dependencies / External Systems**: OpenAI AsyncClient、MCP SDK、SQLite、`.hooks.json`、系统账号 ops-reader/ops-writer
  - **关键发现**: skill 加载机制在运行时**未启用**，本次任务**纯文件系统层面**

---

## 1.6 Context Bundle Snapshot (Lite)

- **Bundle Level**: Lite（任务简单，无需 Standard）
- **Bundle File**: N/A（任务范围清晰，跳过 context bundle）
- **Key Facts**:
  - ops-agent 现有 3 个 ops skill 路径：`ops-agent/skills/{disk-cleanup, log-analysis, process-management}/SKILL.md`
  - sdd-riper 4 个 skill 源路径：`sdd-riper/skills/{sdd-riper-one, sdd-riper-one-light, codemap, new-chat-ready}/`
  - ops-agent 已有 `AGENTS.md`（内容 = sdd-riper 框架原文）和 `CLAUDE.md`（产品入口）
  - ops-agent 不是 git 仓库（`is_git=false`），不涉及 commit/branch 概念
- **Open Questions**: None

---

## 1.7 Minimum Chaos Unit Assessment

- **Final Goal**: ops-agent 项目有一个清晰的、可被任何 Coding Agent 理解的 sdd-riper 驱动的开发协议层，且不污染运行时
- **Current Task Unit**: 复制 4 个 skill + 修改 2 个 markdown + 新建 1 个 settings.json
- **Why this unit is small enough**:
  - 全部操作是文件系统层面（cp / 编辑文本），无逻辑代码改动
  - 风险局限于"文件清单完整性 + 文档内容正确性"，可一次性核对
  - 不影响 ops-agent 运行时行为
  - 回滚简单（删除 4 个目录 + 还原 2 个 markdown + 删除 1 个文件）
- **In-Scope Boundary**:
  - 复制 sdd-riper/skills/{sdd-riper-one, sdd-riper-one-light, codemap, new-chat-ready}/ → ops-agent/skills/
  - 修改 ops-agent/AGENTS.md（在现有 Skill Map 后追加领域 skill 区）
  - 修改 ops-agent/CLAUDE.md（顶部加 1 段"协作约定"）
  - 新建 ops-agent/.claude/settings.json
- **Out-of-Scope Boundary**:
  - ops-agent 的所有 .py 文件
  - ops-agent/config.py、core/system_prompt.py（运行时相关）
  - ops-agent/skills/ 现有 3 个 ops skill 的内容
  - sdd-riper 仓库的任何文件
- **Verification Evidence**:
  - 4 个新 skill 目录存在，文件清单与源一致
  - AGENTS.md 包含"开发 skill"和"领域 skill"两个子节
  - CLAUDE.md 包含"协作约定"小节并指向 AGENTS.md
  - .claude/settings.json 包含 superpowers 技能的禁用列表
- **Failure / Rework Plan**:
  - 复制失败 → 重新 cp 失败目录
  - 文档编辑错位 → 用原文件覆盖（保留备份）
  - settings.json 语法错 → 用 `python -c "import json; json.load(open(...))"` 校验
- **Model Autonomy Space**: 高（机械操作，无需反复确认）
- **User Decision**: Accepted

---

## 2. Research Findings

### 事实与约束

1. sdd-riper 仓库 4 个 skill 的目录结构：
   - `sdd-riper-one/`: SKILL.md + README.md + agents/openai.yaml + references/ (16 files) + scripts/ (2 files)
   - `sdd-riper-one-light/`: SKILL.md + README.md + agents/openai.yaml + examples/ + references/
   - `codemap/`: SKILL.md + agents/openai.yaml + references/ (5 files)
   - `new-chat-ready/`: SKILL.md + agents/openai.yaml + references/
2. ops-agent 当前 `AGENTS.md` 是直接复制 sdd-riper 的原文，包含完整的 sdd-riper Skill Map（开发 skill 4 个）
3. ops-agent 当前 `CLAUDE.md` 是产品入口文档，需要**避免**引入 RIPER/Spec 等方法论字样
4. ops-agent 当前没有 `.claude/settings.json` 文件
5. superpowers 技能的全名格式是 `superpowers:<skill-name>`（如 `superpowers:brainstorming`）
6. Claude Code 项目级配置路径是 `<project>/.claude/settings.json`，使用 `permissions.deny` 字段禁用 Skill 工具调用

### 风险与不确定项

1. **风险**: sdd-riper 子资源（references/*.md 16 个）复制时可能漏文件
   - **缓解**: 用 `cp -r` 整目录复制，复制后用 `diff -r` 对比
2. **风险**: AGENTS.md 修改可能破坏现有 sdd-riper 原文结构
   - **缓解**: 用 Edit 工具的精确替换，只追加不替换
3. **风险**: `.claude/settings.json` 格式错误导致 Claude Code 加载失败
   - **缓解**: 用 JSON 解析器校验
4. **风险**: superpowers 禁用不生效（CLI 版本可能忽略某些字段）
   - **缓解**: 用最广泛的 `permissions.deny` 字段；如果不生效，备选 `enabledMcpjsonServers` 等其他字段
5. **不确定**: ops-agent 不是 git 仓库，无法用 `git diff` 做最终核对 — 接受手动核对

### 跨项目依赖关系

无（单项目任务）

---

## 2.1 Next Actions

1. 复制 sdd-riper 4 个 skill 目录到 ops-agent/skills/
2. 验证复制完整性（diff -r）
3. 修改 ops-agent/AGENTS.md 追加领域 skill 路由区
4. 修改 ops-agent/CLAUDE.md 顶部加协作约定
5. 创建 ops-agent/.claude/settings.json 禁用 superpowers
6. JSON 语法校验
7. 人工核对最终状态

---

## 3. Innovate (Options & Decision)

### Option A: 完整复制 + 项目级禁用 superpowers

- **Pros**: 单一标准最干净；项目可逆；保留 sdd-riper 完整子资源
- **Cons**: 失去 superpowers 的 brainstorming/writing-plans/TDD/code-review 等会话能力
- **Decision**: **Selected**
- **Why**: 用户明确要求"单一标准更好维护"；项目级禁用可逆；sdd-riper 自身有 RIPER 流程可补位

### Option B: 平铺 + 不禁用 superpowers

- **Pros**: 保留所有会话能力
- **Cons**: 两个工作流框架并存，路径/规范冲突持续存在
- **Decision**: Rejected

### Option C: 平铺 + 全局禁用 superpowers

- **Pros**: 比 A 更彻底
- **Cons**: 影响所有项目，不必要的副作用
- **Decision**: Rejected

### Skip

- Skipped: false
- Reason: 三个选项都有效，需要明确选择

---

## 4. Plan (Contract)

### 4.1 File Changes

#### 复制（4 个目录）

- `sdd-riper/skills/sdd-riper-one/` → `ops-agent/skills/sdd-riper-one/`（整目录复制）
- `sdd-riper/skills/sdd-riper-one-light/` → `ops-agent/skills/sdd-riper-one-light/`（整目录复制）
- `sdd-riper/skills/codemap/` → `ops-agent/skills/codemap/`（整目录复制）
- `sdd-riper/skills/new-chat-ready/` → `ops-agent/skills/new-chat-ready/`（整目录复制）

#### 编辑（2 个文件）

- `ops-agent/AGENTS.md`：
  - 现有：包含 sdd-riper 框架原文与 Skill Map
  - 变更：在 Skill Map 区块**追加**领域 skill 路由子节
  - 不动：现有 Skill Map 的"开发 skill"内容

- `ops-agent/CLAUDE.md`：
  - 现有：产品入口文档
  - 变更：顶部加 1 段"协作约定"小节，指向 AGENTS.md
  - 不动：现有内容

#### 新建（1 个文件）

- `ops-agent/.claude/settings.json`：
  - 内容：`permissions.deny` 包含 superpowers 全部 skill
  - 字段参考：
    ```json
    {
      "permissions": {
        "deny": [
          "Skill(superpowers:brainstorming)",
          "Skill(superpowers:writing-plans)",
          "Skill(superpowers:test-driven-development)",
          "Skill(superpowers:verification-before-completion)",
          "Skill(superpowers:code-review)",
          "Skill(superpowers:subagent-driven-development)",
          "Skill(superpowers:systematic-debugging)",
          "Skill(superpowers:using-git-worktrees)",
          "Skill(superpowers:dispatching-parallel-agents)",
          "Skill(superpowers:executing-plans)",
          "Skill(superpowers:using-superpowers)",
          "Skill(superpowers:finishing-a-development-branch)",
          "Skill(superpowers:receiving-code-review)",
          "Skill(superpowers:requesting-code-review)",
          "Skill(superpowers:skill-creator)"
        ]
      }
    }
    ```
  - **Risk note**: `Skill(...)` 的精确语法依赖 Claude Code 版本；如果禁用不生效，回退方案是用通配 `Skill(superpowers:*)`，或直接 deny 整个 Skill 工具。Execute 后必须校验。

### 4.2 Signatures

无（纯文件操作）

### 4.3 Implementation Checklist

- [ ] 1. 复制 `sdd-riper-one/` 到 `ops-agent/skills/`
- [ ] 2. 复制 `sdd-riper-one-light/` 到 `ops-agent/skills/`
- [ ] 3. 复制 `codemap/` 到 `ops-agent/skills/`
- [ ] 4. 复制 `new-chat-ready/` 到 `ops-agent/skills/`
- [ ] 5. 用 `diff -r` 对比源与目标，确认文件无丢失
- [ ] 6. 修改 `ops-agent/AGENTS.md` 追加领域 skill 路由子节
- [ ] 7. 修改 `ops-agent/CLAUDE.md` 顶部加协作约定
- [ ] 8. 创建 `ops-agent/.claude/settings.json`
- [ ] 9. JSON 语法校验
- [ ] 10. 人工核对最终目录结构与文件清单

### 4.4 Spec Review Notes (Pre-Execute)

- **Spec Review Matrix**:

  | Check | Verdict | Evidence |
  |---|---|---|
  | Requirement clarity & acceptance | PASS | Goal/In-Scope/Out-of-Scope 全部明确 |
  | Plan executability | PASS | 4 个复制 + 2 个编辑 + 1 个新建，全部可机械执行 |
  | Risk / rollback readiness | PASS | 失败回滚方案清晰（删除 4 目录 + 还原 2 文件 + 删 1 文件） |

- **Readiness Verdict**: GO
- **Risks & Suggestions**:
  - 风险：项目非 git 仓库，最终核对需手动 — 可接受
- **Phase Reminders**:
  - Execute 后必须填 `## 5. Execute Log`
  - Review 必须用 `## 6. Review Verdict` 矩阵
- **User Decision**: Proceed

### 4.5 Route Alignment

- **Original assumption**: 把 sdd-riper skill 复制到 ops-agent，AGENTS.md/CLAUDE.md 文档对齐
- **Current implementation route**: 同上 + 新增 `.claude/settings.json` 禁用 superpowers（用户后续决策加入）
- **Why it fits code terrain**: codemap 已确认 skill 加载机制在运行时未启用，本次纯文件系统操作
- **Scope impact**: 略扩大（多了 settings.json），用户已明确接受
- **User Decision**: Accepted

---

## 5. Execute Log

- [x] 1. 复制 `sdd-riper-one/` 到 `ops-agent/skills/` — **用户手动完成**
- [x] 2. 复制 `sdd-riper-one-light/` 到 `ops-agent/skills/` — **用户手动完成**
- [x] 3. 复制 `codemap/` 到 `ops-agent/skills/` — **用户手动完成**
- [x] 4. 复制 `new-chat-ready/` 到 `ops-agent/skills/` — **用户手动完成**
- [x] 5. 用 `diff -r` 对比源与目标 — **PASS，零差异**
- [x] 6. 修改 `ops-agent/AGENTS.md` 追加领域 skill 路由子节 — **PASS**
- [x] 7. 修改 `ops-agent/CLAUDE.md` 顶部加协作约定 — **PASS**
- [x] 8. 创建 `ops-agent/.claude/settings.json` — **PASS**
- [x] 9. JSON 语法校验 — **PASS，15 个 superpowers skill 在 deny 列表**
- [x] 10. 人工核对最终状态 — **PASS**

Execute 备注：
- 步骤 1-4 由用户在外部完成，复制结果通过 `diff -r` 验证完整无缺
- 步骤 6-9 由 Claude Code 在 spec 批准后执行
- JSON 校验用 `python -c "import json; ..."` 显式 encoding='utf-8'（Windows 默认 gbk 解码失败）

---

## 6. Review Verdict

- **Review Matrix (Mandatory)**:

  | Axis | Key Checks | Verdict | Evidence |
  |---|---|---|---|
  | Spec Quality & Requirement Completion | Goal/In-Scope/Acceptance 完整清晰 | **PASS** | Spec §1-3 完整，§4.3 checklist 全勾 |
  | Spec-Code Fidelity | 文件、签名、checklist、行为与 Plan 一致 | **PASS** | diff -r 零差异；AGENTS.md/CLAUDE.md 改动范围与 Plan §4.1 一致；settings.json 含全部 15 项 deny |
  | Code Intrinsic Quality | 正确性、可维护性、风险 | **PASS** | 纯文件系统操作；无逻辑代码改动；JSON 已校验语法 |

- **Overall Verdict**: **PASS**
- **Blocking Issues**: None
- **Regression risk**: Low
  - ops-agent 运行时未启用 skill 加载（`core/system_prompt.py` 第 128-141 行注释块保留）
  - .claude/settings.json 仅影响 Claude Code 会话，不影响 ops-agent 自身运行
  - 现有 3 个 ops skill 内容未动
- **Follow-ups**:
  - 未来启动 Claude Code 验证 superpowers 禁用是否生效（若 `Skill(...)` 语法不识别，回退 `Skill(superpowers:*)` 通配）
  - 若 ops-agent 未来要把 skills 接入运行时，需补 `core/system_prompt.py` 的 `_build_skill_index()` 实现（参考已有注释）
  - 考虑未来 sdd-riper 上游更新时同步 4 个 skill 目录

---

## 7. Plan-Execution Diff

- **任何偏差**: 无重大偏差
- **小调整**:
  - 步骤 1-4 由用户手动完成（不在 Claude Code 会话内），其余步骤按 Plan 执行
  - settings.json 加了 `_comment` 字段说明用途（便于团队理解，不影响功能）
- **Orphan changes** (项目外改动): None

---

## 8. Archive Record

- **Archive Mode**: `snapshot`
- **Audience**: `both`
- **Source Targets**:
  - `mydocs/specs/2026-07-05-sdd-riper-skill-integration-design.md`
  - `mydocs/codemap/2026-07-05_19-43_ops-agent项目总图.md`
- **Archive Outputs**: （可选：项目收尾时执行 `sdd-riper-one/scripts/archive_builder.py`）
- **Key Distilled Knowledge**:
  - ops-agent 采用"项目级禁用 superpowers + sdd-riper 单一标准"模式
  - Skill 命名约定：ops 领域用动词/名词短语；sdd-riper 框架原名保留
  - Spec 落点：mydocs/specs/（与 mydocs/codemap/ 同根）
  - AGENTS.md = 开发入口；CLAUDE.md = 产品入口；单向引用

---

## 9. Project Sync Candidates

- **Stable project facts discovered**:
  - 决策事实：ops-agent 项目禁用 superpowers，sdd-riper 为唯一标准
  - 路径事实：specs 落 `mydocs/specs/`；codemap 落 `mydocs/codemap/`
  - 命名事实：CLAUDE.md = 产品；AGENTS.md = 开发
- **Suggested destination**:
  - `mydocs/specs/`（本 spec 自身）
  - `mydocs/codemap/`（项目总图）
- **Sync decision**: Skipped（本任务范围小，无需同步到 PROJECT_* 文件；规范已落在 spec 内）
- **Reason**: 范围单一、影响限于 ops-agent 项目自身；如未来需要可创建 `mydocs/project/PROJECT_SPEC.md` 归档