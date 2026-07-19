# SDD Spec: Web 运维控制平面信息架构与分阶段实现

> Project: `ops-agent`
> Date: 2026-07-19
> Workflow: `sdd-riper-one` single-project
> Status: Plan
> Approval: Product Approved; Plan Approved: Milestone 1
> Execute: Milestone 1 child spec preparation authorized; implementation not started

## 0. Open Questions

以下决策已由用户在 2026-07-19 的 Product Approved checkpoint 接受。

- [x] **导航结构**：采用 `会话 / 运维态势 / 定时任务 / 系统设置` 四项；原“任务”和“审计”不消失，合并进“运维态势”页内视图，并继续保留全局右侧上下文面板。
  - Decision: Accepted by Product Approved on 2026-07-19。
- [x] **实施顺序**：Milestone 1 运维态势 -> Milestone 2 系统设置 -> Milestone 3 定时任务。
  - Decision: Accepted by Product Approved on 2026-07-19。该顺序按现有底座成熟度和安全风险排序，不按导航顺序排序。
- [x] **系统设置首版边界**：请求地址、模型名称和 API Key 可编辑，并支持连通性测试与保存；MCP 只读展示；权限和基础运维动作管理暂不进入首版。
  - Decision: 用户已确认。
- [x] **模型 Key 保存方式**：服务端原子写入 gitignored 的本地 secrets 文件，Linux 权限 `0600`；API 只返回“已配置/未配置”，永不返回 Key 或尾号；Key 输入留空表示保留旧值。
  - Decision: Accepted by Product Approved on 2026-07-19。首版不承诺操作系统级加密；若需要公网或多人访问，必须另开认证/TLS spec。
- [x] **管理写接口认证**：模型测试/保存和定时任务变更要求 `OPS_WEB_ADMIN_TOKEN`；前端仅内存持有，不写 localStorage。
  - Decision: Accepted by Product Approved on 2026-07-19。
- [x] **AI 运维解读触发**：用户按需触发，或新快照出现 HIGH/CRITICAL 异常时触发；相同 snapshot id 复用缓存，不随轮询重复调用模型。
  - Decision: Accepted by Product Approved on 2026-07-19。
- [x] **定时任务首版边界**：仅允许执行已登记的 LOW 风险只读巡检动作；任意 shell、服务重启、文件清理等无人值守写操作不开放。
  - Decision: Accepted by Product Approved on 2026-07-19。
- [x] **默认时区**：服务端系统时区；麒麟演示环境明确显示 `Asia/Shanghai`，创建预览必须显示下一次执行的绝对时间。
  - Decision: Accepted by Product Approved on 2026-07-19。

## 1. Requirements (Context)

- **Goal**: 在保持现有会话界面和只读 Agent 安全边界的前提下，把 Web Console 扩展成真实可用的运维控制平面，覆盖模型连接配置、MCP 状态可见性、Linux 运行态感知和自然语言定时巡检。
- **In-Scope**:
  - 调整会话以外的三个主导航页面和信息架构。
  - 系统设置：OpenAI-compatible 请求地址、模型名称、API Key 编辑与连通性测试，以及预登记 MCP 状态和工具清单展示。
  - 运维态势：OS/CPU/内存/磁盘/进程/网络/日志/任务/审计的结构化快照和 AI 通俗化解读。
  - 定时任务：持久化调度、运行记录、暂停/恢复/删除，以及从会话页用自然语言生成结构化任务提案。
  - 所有管理写操作进入追加式审计，敏感值脱敏。
  - 桌面和移动端响应式验证，目标平台为麒麟/LoongArch。
- **Out-of-Scope**:
  - 不改变现有聊天页面的主要视觉和对话流程；只允许增加“预填创建定时任务意图”的路由参数。
  - 系统设置首版不提供 MCP 新增、编辑、启停、测试或重连。
  - 系统设置首版不提供基础运维动作开关或权限策略修改。
  - 不开放任意 MCP `command / args / env` 在线编辑。
  - 不回显、导出或记录原始 API Key。
  - 不把快照轮询包装成 Prometheus 级实时监控或长期时序数据库。
  - 不允许定时任务执行任意 shell 或无人值守写操作。
  - 不在本 spec 内实现公网发布、完整用户体系、RBAC、TLS、主机集群管理。
  - 不实现尚无回滚保障的 Web 命令执行。
  - 不展示没有真实后端行为的占位按钮、假图表或虚构指标。

## 1.1 Context Sources

- Requirement Source: 2026-07-19 用户关于 Web 三页面重构和对抗性评审的对话。
- Project Truth: `PROJECT_KNOWLEDGE.md`, `AGENTS.md`, `CLAUDE.md`。
- Design Refs:
  - `docs/DESIGN.md`
  - `docs/PRD.md`
  - `docs/designs/DOC-1-security-layer.md`
  - `docs/designs/DOC-5-perception-layer.md`
  - `docs/designs/DOC-8-task-permission-system.md`
  - `docs/designs/DOC-10-audit-log-design.md`
- Existing Web Specs:
  - `mydocs/specs/2026-07-07-web-console-kylin-cli-design.md`
  - `mydocs/specs/2026-07-16-web-readonly-agent-service-design.md`
- Current Source Evidence:
  - `api/app.py`, `api/runtime.py`, `config.py`
  - `perception/collector.py`, `perception/filter.py`, `perception/aggregator.py`
  - `tools/mcp_client.py`, `tools/registry.py`
  - `security/permission_manager.py`
  - `managers/state_store.py`, `managers/task_manager.py`
  - `web/src/App.tsx`, `web/src/api.ts`, `web/src/styles.css`

## 1.5 Codemap Used (Feature/Project Index)

- Codemap Mode: `project`
- Codemap File: `mydocs/codemap/2026-07-05_19-43_ops-agent项目总图.md`
- Key Index:
  - Entry Points: `ops_agent_cli.py`, `api/app.py`, `core/agent_service.py`
  - Perception: `perception/*`
  - Security: `security/permission_manager.py`, `security/intent_classifier.py`
  - Persistence: `managers/state_store.py`
  - MCP: `tools/mcp_client.py`, `tools/registry.py`
- Freshness note: 该 codemap 早于 FastAPI/React 和 P1 激活；本 spec 以当前源码和 `PROJECT_KNOWLEDGE.md` 后续状态为准。

## 1.7 Minimum Chaos Unit Assessment

- Final Goal: 形成配置、态势、自动化三类完整 Web 能力。
- Current Task Unit: 本文件仅冻结产品信息架构、跨模块安全契约和里程碑边界。
- Why this unit is small enough: 不进入代码执行；三个里程碑可以分别验证和回滚。
- In-Scope Boundary: 母 spec + 三个里程碑的接口与验收约束。
- Out-of-Scope Boundary: 本轮不修改 Python/React，不新增数据库表。
- Verification Evidence: spec 与当前源码能力逐项对照；用户明确批准推荐默认值。
- Failure / Rework Plan: 若用户不接受导航、安全门或实施顺序，只修订对应章节，不推翻已有 Web Agent。
- Model Autonomy Space: 允许在子 spec 中按现有代码风格微调文件拆分，不得放宽本 spec 的秘密、权限和调度边界。
- User Decision: Pending。

## 2. Research Findings

### 2.1 Existing Reality

| Area | Current reality | Gap |
|---|---|---|
| Web navigation | 会话、运行概览、任务、审计 | 需要重组，但不能丢失任务和审计 |
| Web backend | 会话、SSE、任务列表、审计读取、公开配置 | 没有设置写入、感知快照、调度 API |
| Web Agent | 仅 `plan/readonly`，命令执行关闭 | 权限设置不能伪装成已开放执行 |
| Model config | 静态 `MODEL_PROFILES` + 环境变量 Key | 没有安全写入、热加载和连接测试 |
| Perception | 已采集 load/memory/disk/process/interface/journal | 缺少面向 UI 的完整结构化 DTO、端口/服务详情和新鲜度契约 |
| MCP client | 从 `mcp_servers.json` 启动 stdio server 并注册工具 | 没有面向 Web 的只读、脱敏状态快照；任意配置等价于代码执行 |
| Permission | `default/plan/auto` 风险矩阵，CRITICAL 硬拒绝 | Web 没有审批状态，不能直接开放写执行 |
| Task persistence | TaskManager 已接入轻量生命周期 | 工作任务不等于 cron job |
| Scheduler | `core/cron_scheduler.py` 尚未实现 | 定时任务页必须先实现真实 s14 底座 |
| Audit | 8 phase JSONL 已接入 | 管理设置和调度变更也必须追加审计 |

### 2.2 Adversarial Product Review

1. **系统设置不是普通表单。**
   - Key 是秘密，MCP command 是代码执行入口，权限模式影响安全边界。
   - 任何“显示完整 Key”“一键自动执行所有动作”“任意填写 MCP 命令”均为拒绝项。

2. **运维态势不能制造监控错觉。**
   - 必须显示 `sampled_at`、`age_seconds`、采集错误和工具可用性。
   - 没有历史数据时不画趋势线；单个快照只用数值、进度条、表格和事件列表。

3. **AI 解读不能取代证据。**
   - 原始结构化指标始终可见。
   - 解读输出分为“事实 / 风险 / 建议”，每条风险引用对应指标或日志摘要。
   - 模型失败不影响快照展示，也不能生成假数据补位。

4. **自然语言不能直接成为 cron。**
   - Agent 先生成结构化提案，显示 cron、时区、下一次运行、动作、风险和参数。
   - 用户明确确认后才持久化。
   - Skill 负责引导和约束模型，不承担调度器职责。

5. **审计不能从主产品路径消失。**
   - “运维态势”包含“任务与审计”视图。
   - 全局上下文面板继续提供最近任务和最近审计。

### 2.3 Recommended Delivery Order

1. **Milestone 1: 运维态势**
   - 复用感知层，风险最低，最适合在麒麟实机验证命令兼容性。
2. **Milestone 2: 系统设置**
   - 在可观测能力稳定后加入管理认证、模型连接配置、秘密保存和 MCP 只读状态。
3. **Milestone 3: 定时任务**
   - 最后实现 s14、持久化、自然语言提案和后台执行。

## 3. Product Information Architecture

### 3.1 Global Navigation

| Nav | Purpose | Primary actions |
|---|---|---|
| 会话 | 保持现有自然语言运维交互 | 发送消息、新建会话、查看工具/SSE 状态 |
| 运维态势 | 当前主机状态、异常、任务与审计证据 | 刷新快照、请求 AI 解读、切换数据视图 |
| 定时任务 | 可审计的周期性只读巡检 | 跳转会话创建、暂停、恢复、删除、看运行记录 |
| 系统设置 | 低频、敏感的模型连接配置与 MCP 状态 | 测试模型、保存请求地址/模型/Key、查看 MCP 状态 |

“系统设置”固定在导航底部或低优先级位置，不与高频运维态势争夺注意力。

### 3.2 运维态势 Page

#### Header band

- 主机名、发行版、内核、架构、运行时间。
- 最后采样时间、数据年龄、整体健康等级。
- “刷新”图标按钮和“AI 解读”命令按钮。

#### Views

1. **总览**
   - CPU/load、内存、swap、磁盘容量、inode、告警数量。
   - 使用进度条和紧凑指标带，不使用无历史依据的折线图。
2. **进程**
   - Top CPU/内存、PID、用户、状态、启动时长、命令摘要。
   - 支持按 CPU/内存排序；首版只读。
3. **网络**
   - 网络接口、收发字节、错误/丢包、监听端口和连接摘要。
   - 工具优先级：`ss` -> `netstat` -> `lsof`，显示实际使用来源。
4. **日志与服务**
   - `journalctl` warning+ 摘要、failed systemd services。
   - 无 journal/systemd 时显示“不支持/不可用”及原因，不显示空白成功态。
5. **任务与审计**
   - 现有 TaskRecord 生命周期和 8 phase 审计事件。
   - 可从任务跳转关联 session/op_id。

#### AI interpretation

- 输入为当前结构化 snapshot + alerts，不允许模型自行重新执行命令。
- 输出 Markdown，固定三段：
  - `当前事实`
  - `需要关注`
  - `建议下一步`
- 每次解读绑定 `snapshot_id`，缓存并显示生成时间。
- 建议动作只能跳转会话并预填目标；态势页不直接执行写命令。

### 3.3 系统设置 Page

采用安静、紧凑的两个分区，不使用卡片套卡片。

#### Model connection（可编辑）

- 提供三个明确字段：
  - `base_url`：OpenAI-compatible 请求地址。
  - `model_id`：实际请求使用的模型名称。
  - `api_key`：密码输入框；保存后清空，永不提供 reveal。
- 可从现有 `MODEL_PROFILES` 选择预设并自动填充地址/模型，也允许手动覆盖地址和模型。
- 流程：填写或修改 -> “测试连通性” -> 显示目标地址、模型、耗时和结果 -> “保存并应用”。
- Key 输入留空表示保留服务端已保存 Key；明确的“清除 Key”必须是独立操作，暂不进入首版。
- `base_url` 只接受 `http/https`：
  - 公网地址推荐 HTTPS。
  - HTTP 仅用于用户明确配置的本地/内网兼容服务。
  - 禁止 `file://`、自定义协议和 URL 内嵌账号密码。
- 测试请求和审计只记录 host、model、结果、耗时和错误类型，不记录 Key、完整 URL query 或模型完整响应。
- 保存采用“测试不自动保存”；测试失败仍可保留旧配置，不覆盖可用配置。
- 新配置只对新会话生效；活跃会话不被静默替换。

#### MCP status（只读）

- 展示服务端预登记 MCP：
  - 服务名
  - configured/connected/error 状态
  - 已发现工具数和工具名称
  - 最近连接错误的脱敏摘要
- 首版不提供新增、编辑、启停、测试或重连控件。
- MCP command、args 和 env 不返回前端。
- 新增或修改 MCP server 继续通过服务器本地部署配置完成。
- 权限策略和基础运维动作管理不在本页面首版出现。

### 3.4 定时任务 Page

#### List

- 字段：名称、状态、自然语言周期、cron、时区、动作、风险、下次运行、上次结果。
- 操作：暂停、恢复、删除、查看最近运行。
- 删除需要二次确认；所有变更写审计。

#### Create flow

1. 用户点击带加号图标的“创建定时任务”。
2. 跳转会话页并预填：
   - `帮我创建一个定时巡检：<描述周期、目标和期望结果>`
3. Agent 按需加载新 runtime skill `scheduled-task-management`。
4. Agent 调用 `propose_schedule`，只生成临时结构化提案。
5. 会话显示提案：周期、cron、时区、下一次执行、动作、参数、风险。
6. 用户点击“确认创建”后，后端再次校验并持久化。

#### First release action catalog

- 只允许 LOW 风险只读动作，例如：
  - 磁盘容量/inode 巡检
  - Top CPU/内存进程
  - failed services
  - journal warning 摘要
  - 网络监听端口摘要
- 不允许任意 prompt、任意 shell、kill、restart、cleanup 等写操作。

#### Runtime

- `core/cron_scheduler.py` 是调度真相源，`croniter` 只负责解析。
- SQLite 持久化 `scheduled_jobs` 和 `scheduled_runs`。
- 单进程/单 worker 运行；多 worker 部署在首版明确不支持。
- 每次运行创建 TaskRecord 和完整审计关联。
- 服务重启后恢复 enabled jobs，并计算下一次执行时间；不补跑错过的历史任务。

## 4. API And Security Contract

### 4.1 Read APIs

- `GET /api/operations/snapshot`
- `GET /api/operations/capabilities`
- `GET /api/operations/interpretations/{snapshot_id}`
- `GET /api/settings` (sanitized)
- `GET /api/mcp/servers`
- `GET /api/schedules`
- `GET /api/schedules/{job_id}/runs`

### 4.2 Mutating APIs

以下接口必须验证 admin token、校验 CSRF/Origin，并追加审计：

- `POST /api/operations/snapshot/interpret`
- `POST /api/settings/model/test`
- `PUT /api/settings/model`
- `POST /api/schedule-proposals/{proposal_id}/approve`
- `POST /api/schedules/{job_id}/pause`
- `POST /api/schedules/{job_id}/resume`
- `DELETE /api/schedules/{job_id}`

### 4.3 Secret Handling

- Key 只在请求处理和 provider client 构造期间存在于内存。
- 响应、异常、审计、SSE、任务标题不得包含 Key。
- Key 字段留空表示保留旧值，不得解释为删除；首版不提供清除 Key API。
- 本地 secrets 文件必须 gitignored，采用临时文件 + fsync + atomic replace。
- Linux 文件权限 `0600`；非 POSIX 平台记录权限降级但不阻断本地开发。
- Key 连通性测试失败后不自动保存。
- `base_url` 必须校验协议、userinfo 和长度；审计只记录脱敏后的 host，不记录 query。

### 4.4 Effective Safety Invariants

- `ABSOLUTE_BLACKLIST` 和 CRITICAL deny 不可配置。
- MCP 工具仍经过 PermissionManager，不因来源是 MCP 而绕过。
- Web Agent 未实现审批前仍保持 readonly positive allowlist。
- 定时任务执行器只接受结构化 action id，不接受 shell 字符串。
- 所有显示的“测试/保存”控件必须有真实后端状态和失败反馈。

## 5. Plan (Contract)

### 5.1 Milestone 1: 运维态势

Likely files:

- `api/operations.py`: APIRouter、snapshot/interpretation endpoints。
- `api/runtime.py`: perception service 生命周期和缓存。
- `api/models.py`: operation DTO。
- `perception/collector.py`: 补 hostname/OS/kernel/uptime/listening ports/failed services，保持静态只读命令。
- `perception/aggregator.py`: UI serializer 和 snapshot id。
- `web/src/pages/OperationsPage.tsx`: 运维态势页面。
- `web/src/api.ts`: operation contracts。
- `web/src/App.tsx`: 导航重组；会话 UI 行为不变。
- `tests/test_operations_api.py`: API、降级和缓存测试。

Acceptance:

- [ ] 麒麟/LoongArch 能返回结构化快照；单个工具缺失不导致整体 500。
- [ ] 每个数据区显示采样时间、来源和错误状态。
- [ ] AI 解读失败不影响原始快照。
- [ ] 任务与审计仍可完整访问。
- [ ] 页面无假趋势、无占位按钮、无移动端溢出。

### 5.2 Milestone 2: 系统设置（模型可编辑 + MCP 只读）

Likely files:

- `managers/settings_store.py`: 请求地址/模型名称和 secrets 原子持久化。
- `api/settings.py`: sanitized settings、模型连通性测试与保存。
- `api/mcp.py`: 预登记 MCP 状态和工具清单只读接口。
- `tools/mcp_client.py`: 暴露只读、脱敏的连接状态快照。
- `config.py`: 从持久化设置构造新会话配置，并兼容现有 profiles。
- `web/src/pages/SettingsPage.tsx`: 模型连接与 MCP 状态两个分区。
- `tests/test_web_settings.py`: 脱敏、认证、URL 校验、原子写、审计、失败回滚。

Acceptance:

- [ ] API 或浏览器 DOM 中不存在原始 Key 回显。
- [ ] 未提供 admin token 的模型测试/保存请求全部拒绝，MCP 只读页面仍可使用。
- [ ] 请求地址、模型名称和新 Key 均可编辑；Key 留空时保留旧值。
- [ ] 模型测试成功/失败可解释，失败不覆盖旧配置。
- [ ] 拒绝非 HTTP(S)、内嵌 userinfo 或超长请求地址。
- [ ] MCP 仅展示状态和工具清单，不返回 command/args/env，也不显示写操作控件。

### 5.3 Milestone 3: 定时任务

Likely files:

- `core/cron_scheduler.py`: durable scheduler。
- `managers/state_store.py`: scheduled jobs/runs schema and CRUD。
- `api/schedules.py`: list/proposal approval/pause/resume/delete/run history。
- `tools/schedule_tools.py`: `propose_schedule` 和只读查询工具。
- `tools/registry.py`: 注册 schedule tools，Web allowlist 仅包含 proposal/query。
- `skills/scheduled-task-management/SKILL.md`: 自然语言调度约束。
- `web/src/pages/SchedulesPage.tsx`: 列表、运行历史和跳转会话。
- `web/src/App.tsx`: 接收预填 draft，不改变聊天布局。
- `tests/test_cron_scheduler.py`, `tests/test_schedules_api.py`: fake clock、恢复、去重、权限和审计测试。

Acceptance:

- [ ] 自然语言仅生成提案，未确认前不存在 durable job。
- [ ] cron、时区、下一次执行时间在确认前可见。
- [ ] 非 allowlist 或非 LOW/read 动作被服务端拒绝。
- [ ] 重启恢复任务且不会重复执行同一 fire time。
- [ ] 每次运行关联 TaskRecord、scheduled run 和审计事件。

### 5.4 Signatures (Directional)

- `async def collect_operations_snapshot(force: bool = False) -> OperationsSnapshot`
- `async def interpret_snapshot(snapshot_id: str) -> SnapshotInterpretation`
- `def get_public_settings() -> PublicSettings`
- `async def test_model_connection(base_url: str, model_id: str, candidate_key: SecretStr | None) -> ConnectionTestResult`
- `def save_model_settings(request: ModelSettingsUpdate) -> PublicSettings`
- `async def list_mcp_status() -> list[MCPServerStatus]`
- `def propose_schedule(spec: ScheduleProposalInput) -> ScheduleProposal`
- `def approve_schedule(proposal_id: str) -> ScheduledJob`
- `async def run_due_jobs(now: datetime) -> list[ScheduledRun]`

Exact signatures must be frozen in each milestone child spec after reading the touched modules.

### 5.5 Implementation Checklist

- [x] Product alignment: section 0 defaults accepted on 2026-07-19.
- [x] Write Milestone 1 child spec; child-spec review/execute checkpoint remains pending.
- [ ] Implement and validate Milestone 1 on Windows + Kylin.
- [ ] Write and approve Milestone 2 child spec.
- [ ] Implement and validate Milestone 2, including secret redaction audit.
- [ ] Write and approve Milestone 3 child spec.
- [ ] Implement and validate Milestone 3 with fake clock and restart recovery.
- [ ] Reverse sync stable module status to `PROJECT_KNOWLEDGE.md` and public behavior to README.

### 5.6 Validation Matrix

| Layer | Evidence |
|---|---|
| Python unit/API | focused pytest per milestone, then full suite |
| Security | secret canary scan, auth negative tests, immutable deny tests |
| Frontend | TypeScript/Vite build, browser desktop/mobile screenshots, no console errors |
| Perception | missing `ss/netstat/lsof/journalctl/systemctl` degradation tests |
| Scheduler | fake clock, timezone, pause/resume, restart recovery, duplicate-fire prevention |
| Kylin | real LoongArch snapshot, service start, Web access, sampled data verification |
| Spec fidelity | milestone checklist vs diff and API schema |

## 6. Done Contract

- 本母 spec 完成：用户明确接受或修订 section 0 的产品决策，并指定第一个实施里程碑。
- 单个里程碑完成：对应页面只展示真实能力，API/安全/浏览器/目标平台证据通过，并回写 execute/review。
- 仍未完成：只有 UI、假数据、占位按钮，或设置/调度行为没有后端安全契约与审计证据。

## 7. Spec Review Notes (Pre-Execute)

| Check | Verdict | Evidence |
|---|---|---|
| Requirement clarity & acceptance | PASS | 用户已批准 section 0 默认值和 Milestone 1 方向 |
| Plan executability | PASS | 三个里程碑均有现有模块入口、接口方向和验收标准 |
| Risk / rollback readiness | PARTIAL | 设置和调度为高风险，必须单独 child spec |
| No-placeholder rule | PASS | 明确禁止假指标和无后端控件 |

- Readiness Verdict: **GO for Milestone 1 child-spec preparation; NO-GO for code until the child-spec execute checkpoint**。
- Approval record:
  - `Product Approved, Plan Approved: Milestone 1` received on 2026-07-19。

## 8. Execute Log

- [ ] Not started. No Python/React implementation is authorized by this spec yet.

## 9. Review Verdict

| Axis | Key Checks | Verdict | Evidence |
|---|---|---|---|
| Spec Quality & Requirement Completion | Goal/scope/acceptance | PASS | Product decisions accepted; Milestone 1 child spec written |
| Spec-Code Fidelity | Plan vs implementation | PENDING | No implementation |
| Code Intrinsic Quality | Correctness/security/tests | PENDING | No implementation |

- Overall Verdict: PENDING
- Regression risk: High if delivered as one batch; Medium/Low when split by milestone.

## 10. Project Sync Candidates

- Stable project facts discovered:
  - Web Console 的长期信息架构可能变为“会话 / 运维态势 / 定时任务 / 系统设置”。
  - 管理写接口需要独立认证边界。
  - 定时任务首版仅允许 LOW/read action catalog。
- Suggested destination after validated implementation:
  - `PROJECT_KNOWLEDGE.md`: 模块和 s14 状态。
  - `README.md`: 用户可见页面、配置和限制。
  - `docs/DESIGN.md`: 调度和 Web 管理控制面映射。
- Sync decision: Not synced。
- Reason: 产品设计已批准但尚未完成实现验证，不应提前写入长期真相源。
