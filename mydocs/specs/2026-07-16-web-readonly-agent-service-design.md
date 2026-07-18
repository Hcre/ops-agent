# SDD Spec: Web Read-only AgentService + SSE

> Spec type: `Feature Spec`
> Project: `ops-agent`
> Date: 2026-07-16
> Parent roadmap: `mydocs/specs/2026-07-07-web-console-kylin-cli-design.md`
> Current phase: `Review`
> Approval status: `Plan Approved` (2026-07-18)
> Implementation status: `Implemented and validated`

本 spec 是 Web Console 第一次接入真实 Agent 的任务真相源。它不替代 Web/Kylin 总路线，只把其中的 Web Agent 阶段裁剪成一个安全、可独立验收的最小单元。

## 0. Open Questions

- [x] 事件传输采用 SSE；消息提交继续使用 REST。
- [x] Web 仅暴露显式内置只读工具白名单。
- [x] 每个 session 同一时间只运行一个请求；重叠请求返回 HTTP 409。
- [x] 浏览器不接收原始 `reasoning_content` 或思维链。
- [x] 本阶段 Web 会话和事件保存在内存中，服务重启后可以丢失。
- [x] Execute 许可：用户已发送 `plan approved`，按语义等价批准进入实施。

## 1. Requirements (Context)

- **Goal**: 将现有 Web Console 从“记录消息的控制台外壳”升级为真实、安全的 Agent 入口。浏览器消息进入既有 Agent 推理链，只能调用获批只读工具，并通过 SSE 返回真实回答和可观察的阶段事件。
- **In-Scope**:
  - 在 `AgentLoop` 之上增加单消息 `AgentService`。
  - 每个 Web session 独立维护 `LoopState`，并串行处理 turn。
  - 提供 Web 专用只读工具白名单和二次拒绝保护。
  - 提供阶段、回答、工具、完成和错误 SSE 事件。
  - React Chat/Timeline 接入真实结果。
  - 复用注入检测、PermissionManager、TaskManager、AuditLogger、Hook、上下文压缩及现有审计阶段。
  - 保持 CLI 原有行为兼容。
  - 增加聚焦的单元、API、前端构建和浏览器冒烟验证。
- **Out-of-Scope**:
  - 不从 Web 执行 `exec_bash`、文件写入、服务重启、软件安装或其他写操作。
  - 不实现 Web approve/deny、挂起审批或危险操作恢复。
  - 不实现 SnapshotManager/rollback。
  - 不向 Web 暴露任意 MCP 工具、`read_file` 或 `list_dir`。
  - 不实现登录、RBAC、TLS、多用户隔离或公网加固。
  - 不实现麒麟部署包、RPM、systemd 或 CI。
  - 不实现服务重启后的 Web 会话恢复。

### 1.1 User-visible behavior

1. 浏览器创建会话并建立该会话的 SSE 连接。
2. 用户提交自然语言运维问题，REST 立即返回 `request_id`。
3. 时间线显示真实但粗粒度的 Agent 阶段和安全工具活动。
4. 最终回答文本流式进入 assistant message。
5. 完成后刷新任务和审计面板。
6. 需要命令执行的请求只能得到安全解释，不执行命令，也不弹出 CLI 确认。

### 1.2 Security invariants

以下是硬性验收条件：

1. Web Agent 发给 LLM 的 schemas 和可调用 handlers 中都不存在 `exec_bash`。
2. Web 使用正向白名单；未来新增工具不得自动获得 Web 权限。
3. 即使模型构造出异常 tool call，unknown、MCP、file、service、`exec_bash` 也必须在 handler 前被二次拒绝。
4. Web 路径不得调用 `input()`、`async_prompt()`、`confirm()` 或 `confirm_tool_execution()`。
5. 原始模型推理仅留在服务端；Web 只接收阶段、耗时、工具名、脱敏参数、最终回答和脱敏错误。
6. SSE 中的工具参数和输出必须脱敏并限制长度；完整记录仍以 JSONL 审计/既有输出存储为准。
7. 输入注入检测和工具输出间接注入检测必须保持启用。
8. Web Agent 默认关闭；只有 `OPS_WEB_AGENT_MODE=readonly` 才启用。
9. 本阶段不批准面向不可信公网部署；远程使用需要后续身份认证或可信反向代理/网络边界。

### 1.3 Context Sources

- Requirement source: 当前用户对 Claude Code 风格交互、Web 前后端和分阶段实施的要求。
- Parent design: `mydocs/specs/2026-07-07-web-console-kylin-cli-design.md`。
- Project truth: `PROJECT_KNOWLEDGE.md`、`AGENTS.md`、`CLAUDE.md`。
- Architecture map: `mydocs/codemap/2026-07-05_19-43_ops-agent项目总图.md`。
- Runtime refs: `core/agent_loop.py`、`core/ui_interface.py`、`tools/registry.py`、`api/runtime.py`、`api/app.py`、`api/models.py`。
- Frontend refs: `web/src/api.ts`、`web/src/App.tsx`。
- Existing validation: `tests/test_web_api.py`、`tests/test_task_state_activation.py`。

### 1.4 Current Baseline

- `ops web` 已能由 FastAPI 提供 React SPA。
- REST 已提供 health/config/session/message/tasks/audit。
- 消息接口目前只记录用户消息并返回 `execution_enabled=false`。
- `AgentLoop.run()` 包含终端 REPL；`_handle_message()` 已包含可复用的单消息流程。
- `AgentLoop` 直接依赖 `core.ui`，Web 复用时存在终端输出和阻塞确认风险。
- `ToolRegistry` 已有 category/source 元数据，但当前 Agent 会拿到全部 schema/handler。
- TaskManager/StateStore/AuditLogger 已接入运行时。

### 1.5 Codemap Used

- Codemap mode: `project`，并基于当前源码做 feature drill-down。
- Codemap file: `mydocs/codemap/2026-07-05_19-43_ops-agent项目总图.md`。
- Key flow: React -> FastAPI -> WebRuntime -> AgentService -> AgentLoop -> security/tool pipeline -> Task/Audit -> SSE -> React。
- Security boundary: `tools/registry.py`、`security/*`、`core/hook_manager.py`、`managers/audit_logger.py`。

### 1.6 Context Bundle Snapshot

- Bundle level: `Standard`，关键事实直接写入本 spec，不额外创建重复 context 文件。
- Key facts:
  - 真正阻塞点是把单 turn Agent 从终端 REPL/UI 中分离，而不是 FastAPI/React 本身。
  - 只读限制必须同时过滤 schema 和 handler。
  - SSE 足够支撑单向事件流，部署复杂度低于 WebSocket。
  - Web 不得显示 DeepSeek 风格原始 `reasoning_content`。
  - Windows 缺少 Unix `pwd`，相关测试应沿用平台 skip；最终 Linux/麒麟仍需实机证据。
- Open questions: 无阻塞项。

### 1.7 Minimum Chaos Unit Assessment

- **Final Goal**: 浏览器中的企业运维 Agent，最终能在麒麟/LoongArch 上完成可审批、可审计、可回滚的运维操作。
- **Current Task Unit**: REST + SSE 上的真实 Agent 推理和获批只读工具。
- **Why small enough**: 先验证 Web-to-Agent 架构，不同时引入危险执行、异步审批、回滚、部署和认证。
- **Verification Evidence**: fake LLM/工具测试、拒绝越权工具测试、API/SSE 测试、React build 和浏览器冒烟。
- **Failure/Rework Plan**: 保留 `OPS_WEB_AGENT_MODE=off` 下现有“只记录消息”路径；新功能未通过 Review 时可关闭。
- **Model Autonomy Space**: 可调整内部类名和事件 broker 组织，但不得弱化白名单、暴露推理、加入写执行或擅自改变 API 契约。
- **User Decision**: 已批准写 spec；实现等待 `Plan Approved`。

## 2. Research Findings

### 2.1 Runtime separation

`AgentLoop.run()` 混合了初始化、终端输入、slash command、单消息处理和终端渲染。实现应公开受支持的 `initialize()` / `handle_message()`，不能让 FastAPI 调用 REPL 或长期依赖私有方法。CLI 也应复用同一个单消息入口，避免出现两套安全链。

### 2.2 UI abstraction

`core/ui_interface.py` 已描述未来 UI 边界，但 AgentLoop 仍直接导入 `core.ui`，且实际调用的方法与接口不完全一致。最小改造是向 AgentLoop 注入 UI，默认仍使用终端模块；Web adapter 只发布结构化事件，并在任何确认调用发生时立即报错。

### 2.3 Capability filtering

仅设置 `permission_mode=plan` 不足以构成只读边界，因为模型仍可能看到 `exec_bash`。Web 必须获得过滤后的 registry，并在 handler 查找前再次校验。

初始白名单：

```text
get_system_snapshot
get_disk_detail
get_process_detail
get_network_detail
get_logs
load_skill
```

显式排除：

```text
exec_bash
read_file
list_dir
all MCP tools
all future tools until separately approved
```

### 2.4 SSE and audit

- REST 提交消息，SSE 单向传递事件，是当前最小可用传输。
- 每个 session 使用有界事件历史和递增 `sequence`；`Last-Event-ID` 可重放仍在缓冲中的事件。
- Agent 后台任务生命周期独立于 SSE 连接，浏览器断开不能取消任务和审计收尾。
- JSONL 是持久审计真相源；SSE 只是瞬时展示，不成为第二审计源。
- 只读请求不一定产生全部八阶段。例如没有命令时不伪造 `snapshot`/`confirm`。

### 2.5 Risk Matrix

| Risk | Impact | Required control |
|---|---|---|
| HTTP 路径进入终端确认 | 请求永久挂起 | Web UI adapter 禁止确认，测试断言从未调用 |
| 只移除 schema、未移除 handler | 构造调用可越权 | 两者同时过滤，并加执行前二次拒绝 |
| 新工具自动获得 Web 权限 | 权限静默扩大 | 正向常量白名单和回归测试 |
| 原始推理进入浏览器 | 隐私/安全泄露 | 丢弃 reasoning chunk，只发阶段状态 |
| 同 session 并发修改 LoopState | 历史和任务状态损坏 | session lock；busy 时 HTTP 409 |
| SSE 断线取消 Agent | task/audit 不完整 | 后台任务与订阅者解耦 |
| 未认证远程读取运维数据 | 敏感信息泄露 | 默认关闭；本阶段仅本地/可信网络测试 |
| 测试依赖真实 LLM | 不稳定且昂贵 | fake streaming client 和 fake handler |

## 2.1 Next Actions

1. 审核本 Plan 与安全不变量。
2. 等待精确批准文本 `Plan Approved`。
3. 按 core -> API -> frontend -> validation 顺序实施。
4. 将实际签名、偏差、验证证据和剩余风险反向同步到本 spec。

## 3. Innovate (Options & Decision)

### Option A: FastAPI 直接调用 `_handle_message()`

- Pros: 初始代码最少。
- Cons: 依赖私有方法，仍受终端 UI/初始化约束，状态和并发边界不稳定。

### Option B: AgentService + UI/event dependency injection

- Pros: CLI/Web 共用安全链，可测试，并为未来审批恢复提供稳定边界。
- Cons: 需要对 core/API/frontend 做聚焦的跨模块改造。

### Option C: 单独实现 Web Agent loop

- Pros: Web 可独立开发。
- Cons: 重复安全、审计、工具、任务、压缩和模型逻辑，长期漂移风险不可接受。

### Decision

- Selected: **Option B**。
- Why: 这是不复制 Agent、不把 HTTP 绑到终端 REPL 的最小正确路线。

## 4. Plan (Contract)

### 4.1 Architecture

```text
React Web Console
  | POST message                     | GET SSE events
  v                                  ^
FastAPI routes -> WebRuntime -> AgentService -> SessionContext
                                      |  LoopState + asyncio.Lock
                                      |  bounded event buffer
                                      v
                                  AgentLoop
                                  | filtered schemas + handlers
                                  | security / tasks / audit
                                      v
                          approved built-in read-only tools
```

### 4.2 Placeholder UI Cleanup

在接入真实 Agent 的同一变更中删除当前会误导用户的占位内容：

- 删除 `计划 / 默认 / 自动` 模式切换控件。本阶段后端只提供 `readonly` capability，不展示不能兑现的模式。
- 删除右侧固定为 0 的“审批队列”区块；待后续 approval spec 实现真实队列时再恢复。
- 删除欢迎卡片中的“命令执行等待 Web 审批状态机”假能力行。
- 删除 composer 的“写操作需要审批”文案，改为真实状态“只读工具白名单”；不承诺尚未实现的审批。
- 将“Agent 执行”能力拆成真实的“只读 Agent 对话”和 `command_execution=false`，不显示“待接入审批”假进度。
- 将固定回执消息和“正在写入会话”替换为真实 Agent 状态/回答。
- 保留已有真实功能：Overview、Tasks、Audit、刷新、新建会话、侧栏切换和连接状态。
- 不为未来功能保留空按钮、空弹窗、0 数量面板或可点击但只改变本地状态的控件。

### 4.3 Public API Contract

`POST /api/sessions` response additions:

```json
{
  "id": "...",
  "mode": "plan",
  "capability_mode": "readonly",
  "event_url": "/api/sessions/.../events",
  "busy": false,
  "messages": []
}
```

`POST /api/sessions/{session_id}/messages` accepted response:

```json
{
  "session_id": "...",
  "request_id": "...",
  "status": "accepted",
  "agent_enabled": true,
  "command_execution_enabled": false
}
```

Errors:

- `404`: session 不存在。
- `409`: 同一 session 已有运行中的请求。
- `422`: 消息为空或格式无效。
- `503`: `OPS_WEB_AGENT_MODE` 不是 `readonly`，或 Agent 初始化失败。

SSE endpoint:

```http
GET /api/sessions/{session_id}/events
Accept: text/event-stream
```

Required headers: `Cache-Control: no-cache`、`Connection: keep-alive`、`X-Accel-Buffering: no`。

```text
id: 17
event: assistant.delta
data: {"session_id":"...","request_id":"...","sequence":17,"payload":{"text":"..."}}
```

| Event | Purpose | Required payload |
|---|---|---|
| `session.ready` | stream 已连接 | `capability_mode` |
| `message.accepted` | turn 已接收 | `message_id` |
| `phase.changed` | 粗粒度 Agent 进度 | `phase`, `outcome` |
| `tool.started` | 获批只读工具开始 | `tool_name`, 脱敏 `arguments` |
| `tool.completed` | 只读工具结束 | `tool_name`, `success`, `elapsed_ms`, 有界 preview/error |
| `assistant.delta` | 最终回答文本片段 | `text` |
| `assistant.completed` | turn 完成 | `message_id`, `answer_chars` |
| `request.failed` | turn 失败 | 稳定 `code`, 脱敏 `message` |
| `heartbeat` | 保持连接 | timestamp |

事件不得包含 `reasoning_content`、API key、环境 secret、无限制工具输出或未脱敏 audit detail。

### 4.4 Core Signatures

```python
class AgentLoop:
    def __init__(
        self,
        config: AgentConfig,
        registry=None,
        auditor: AuditLogger | None = None,
        session_id: str | None = None,
        ui=None,
        event_sink: AgentEventSink | None = None,
    ) -> None: ...

    async def initialize(self) -> None: ...
    async def handle_message(self, user_input: str, state: LoopState) -> str: ...

class AgentEventSink(Protocol):
    def emit(self, event_type: str, payload: dict) -> None: ...

class AgentService:
    async def create_session(self, session_id: str, mode: str) -> None: ...
    async def submit_message(self, session_id: str, content: str) -> str: ...
    def get_session(self, session_id: str) -> AgentSessionContext | None: ...
    async def close(self) -> None: ...
```

Required behavior:

- `AgentLoop.run()` 只负责编排 terminal input/slash commands，并复用公开 `handle_message()`。
- 初始化对同一 loop/session 幂等。
- Agent 后台任务独立于 SSE 订阅连接。
- 每个 session 独享 AgentLoop、LoopState、sequence 和 lock。
- CLI 默认 terminal UI，原有 slash commands 不变。
- `assistant.delta` 只能来自正式回答 `content`，不能来自 `reasoning_content`。

### 4.5 Tool Capability Contract

新增正向过滤 registry/view，同时过滤 `get_schemas()`、`handlers`、`get_handler()` 和直接 call 路径。

```python
class FilteredToolRegistry:
    def __init__(self, source: ToolRegistry, allowed_names: frozenset[str]) -> None: ...
```

AgentService 还必须在 handler 查找前进行二次检查：

```python
if tool_name not in WEB_READONLY_TOOL_NAMES:
    deny_without_handler_call(...)
```

PermissionManager 对白名单内工具继续生效，但不能替代 Web capability boundary。

### 4.6 File Changes

- `core/agent_loop.py`: 注入 UI/event sink；公开初始化和单消息入口；发布安全事件；保持 CLI 兼容。
- `core/ui_interface.py`: 与实际 UI 调用对齐，并规定 Web adapter 禁止确认。
- `core/agent_service.py` (new): 管理每 session 的 AgentLoop、LoopState、锁、active request 和关闭生命周期。
- `tools/registry.py`: 增加 filtered registry/view，保持 CLI/MCP 默认行为不变。
- `api/runtime.py`: 连接 AgentService；管理有界 SSE 历史/订阅；feature off 时保留 record-only。
- `api/app.py`: 异步接受消息；增加 SSE route、shutdown cleanup 和 capability flags。
- `api/models.py`: 增加 typed receipt/session/event-facing models。
- `web/src/api.ts`: 更新类型并增加 EventSource 客户端。
- `web/src/App.tsx`: 删除占位 UI，接入真实回答、事件、busy/error/reconnect 和 panel refresh。
- `web/src/styles.css`: 删除占位样式，增加真实 streaming/disconnected/busy/failed 状态样式。
- `tests/test_agent_service.py` (new): 覆盖状态、串行化、过滤、禁止确认、事件隐私、完成和失败。
- `tests/test_web_api.py`: 覆盖 receipt、feature-off、409、SSE framing/replay 和 capability flags。
- `README.md`: 验证后记录本地 readonly 开启方式和安全边界。
- 本 spec: 反向同步实际签名、证据、偏差和剩余风险。

### 4.7 Implementation Checklist

- [x] 1. 添加 deterministic fake UI/event sink/LLM stream/read tool 测试夹具。
- [x] 2. 实现 filtered registry，证明被禁工具同时不在 schemas 和 handlers。
- [x] 3. 重构 AgentLoop 初始化和单消息入口，保持 CLI 兼容。
- [x] 4. 实现安全 phase/tool/answer/completion/failure 事件。
- [x] 5. 实现 AgentService 的 session state、lock、后台任务和 cleanup。
- [x] 6. 扩展 WebRuntime 的有界事件历史和订阅。
- [x] 7. 实现 REST receipt、SSE、heartbeat、replay 和 shutdown。
- [x] 8. 删除无后端行为的占位 UI，并接入 EventSource、真实回答和 panel refresh。
- [x] 9. 完成后端和前端测试。
- [x] 10. 运行聚焦测试、lint、frontend build 和浏览器冒烟。
- [x] 11. 证据通过后更新 README，并反向同步本 spec。

### 4.8 Done Contract

只有以下条件都有证据，本阶段才算完成：

1. 浏览器消息进入真实 Agent pipeline，并返回真实模型回答。
2. 至少一个获批只读工具能通过 Web path 在受控测试中完成。
3. `exec_bash`、`read_file`、`list_dir`、MCP 和 unknown tool 在 crafted tool-call 测试中也无法调用。
4. Web 请求不调用任何 terminal input/confirmation 方法。
5. SSE 按序提供 accepted、phase、answer、completion/error 事件。
6. SSE 重连可重放缓冲事件，断线不取消 Agent turn。
7. SSE 测试载荷不含原始 `reasoning_content`、secret 或无界输出。
8. Task 正确进入 `success`、`failed` 或 `blocked`，Audit 仍为有效 JSONL。
9. CLI parser 和既有 AgentLoop 相关测试无回归。
10. React build 成功，浏览器无 console error、无控件重叠。
11. 页面不存在审批队列、Default/Auto 开关、固定假回执等无真实行为的占位 UI。

### 4.9 Validation

Smallest meaningful checks:

```powershell
python -m pytest tests/test_agent_service.py -q -p no:cacheprovider
python -m pytest tests/test_web_api.py tests/test_task_state_activation.py -q -p no:cacheprovider
python -m ruff check core api tools tests
npm --prefix web run build
git diff --check
```

Broader check when platform permits:

```powershell
python -m pytest tests -q -p no:cacheprovider
```

Windows 缺少 Unix `pwd`；无关测试可以沿用明确的 platform skip，但 skip 不能替代 Linux/麒麟证据。

Manual local smoke:

```powershell
$env:OPS_WEB_AGENT_MODE='readonly'
ops web --host 127.0.0.1 --port 8000
```

Browser evidence:

- session 显示 `readonly` 并建立 SSE。
- 无害系统状态问题流式返回真实回答。
- timeline 显示真实 phase/tool 事件。
- 要求执行命令时给出不能执行的解释，系统没有运行命令。
- tasks/audit 完成后刷新。
- 页面无占位控件，browser console error count 为 0。

### 4.10 Spec Review Notes (Pre-Execute)

| Check | Verdict | Evidence |
|---|---|---|
| Requirement clarity & acceptance | PASS | Goal、scope、安全不变量、UI cleanup、Done Contract 明确 |
| Plan executability | PASS | 当前源码边界、接口、文件和 checklist 已确定 |
| Risk / rollback readiness | PASS | feature-off 保留当前 record-only 行为，无数据迁移 |
| Public contract completeness | PASS | REST、SSE、事件、错误、capability 和隐私规则完整 |

- Readiness verdict: `GO` (advisory)，等待用户批准。
- Approval gate: 必须收到精确文本 `Plan Approved` 才能修改业务代码。
- Main residual risk: 无认证的 Web 只读访问仍不适合不可信公网。

### 4.11 Route Alignment

- Original assumption: FastAPI 需要 AgentService，不能调用 CLI REPL。
- Current route: 抽取公开单消息入口，注入 UI/events，使用过滤后的 Web registry。
- Why it fits: `_handle_message()` 已有完整 turn lifecycle；ToolRegistry 已有元数据；FastAPI 已管理 session；React 已有 chat/timeline。
- Scope impact: 增加了用户明确要求的 placeholder UI cleanup，未增加危险执行。
- User decision: 用户已批准 Plan 并要求继续实施。

## 5. Execute Log

- [x] Step 1: 实现 filtered registry、AgentLoop UI/event 注入和公开单 turn 入口。
- [x] Step 2: 实现 AgentService、WebRuntime 事件 broker、REST receipt 和 SSE。
- [x] Step 3: React 删除模式切换、审批队列和固定回执，占位能力全部移除。
- [x] Step 4: 修复 Windows 的 `pwd/getuid`、UTF-8 规则加载和 Hook UI 注入问题。
- [x] Step 5: README、测试、前端构建和浏览器真实模型验证完成。

## 6. Review Verdict

| Axis | Key Checks | Verdict | Evidence |
|---|---|---|---|
| Spec Quality & Requirement Completion | Goal、scope、UI cleanup、acceptance | PASS | 所有 checklist 项已实施 |
| Spec-Code Fidelity | 文件、签名、checklist、行为 | PASS | REST/SSE、session lock、正向白名单与 feature-off 均落地 |
| Code Intrinsic Quality | 正确性、鲁棒性、测试、安全 | PASS | 87 passed、2 platform skips；ruff/build/browser 通过 |

- Overall verdict: `PASS`。
- Blocking issue: none。
- Regression risk: Low-Medium；CLI 继续使用 terminal UI，Web 明确注入无交互 UI。
- Evidence: DeepSeek 真实回答经 FastAPI + AgentService + SSE 显示；浏览器 console error count 为 0。
- Residual risk: 尚未在麒麟/LoongArch 实机验证；Web 仍无认证，不适合不可信公网。

## 7. Plan-Execution Diff

- Any deviation from plan: 增加了必要的 Windows 身份采集、UTF-8 规则读取和 Hook UI 注入兼容修复。
- Why: 真实浏览器测试依次暴露 `pwd`、GBK 解码和 `prompt_toolkit` 后台控制台依赖；修复保持 Linux/麒麟 POSIX 路径不变。

## 8. Archive Record

- Archive mode: `snapshot`。
- Audience: `both`。
- Source target: 本 spec；必要时增加 feature codemap。
- Archive output: README 使用说明和本 spec 的实现/验证记录。
- Key distilled knowledge: Web 只读 capability 由正向工具白名单、无交互 UI 和 SSE 事件边界共同保证。

## 9. Project Sync Candidates

- Stable candidates:
  - Web 与 CLI 共用单消息 Agent service boundary。
  - Web capability 必须使用独立于 permission mode 的正向工具过滤。
  - SSE 是瞬时展示，不能取代 JSONL 审计真相源。
  - 原始模型推理不得通过 Web events 暴露。
  - 未实现功能不应以可交互占位控件出现在产品界面。
- Suggested destination after validated implementation:
  - `PROJECT_KNOWLEDGE.md`：稳定模块/能力状态。
  - Parent Web/Kylin spec：路线阶段状态。
  - `README.md`：本地用法和限制。
- Sync decision: `Partially synced`。
- Reason: README 与 feature spec 已同步；麒麟实机结论和公网认证方案仍需后续 spec 证据。
