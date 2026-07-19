# SDD Spec: Web 系统设置 Milestone 2

> Spec Type: Feature Spec
> Parent: `mydocs/specs/2026-07-19-web-operations-control-plane-design.md`
> Date: 2026-07-19
> Workflow: `sdd-riper-one` single-project
> Phase: Plan
> Approval: Parent product scope approved; M2 child execute checkpoint pending
> Execute: Not started
> Required approval phrase: `Plan Approved: Milestone 2 Execute`

## 0. Open Questions

以下决策在本子 Spec 中冻结，并在批准 M2 时一并接受。

- [x] **M2 页面范围**：只实现模型连接配置和 MCP 只读状态；权限策略、基础运维动作管理和定时任务不进入页面。
- [x] **模型字段**：`base_url`、`model_id`、`api_key` 可编辑；Key 永不回显，空 Key 表示保留当前有效 Key。
- [x] **保存门槛**：必须先对同一组地址、模型和 Key 版本完成成功连通性测试；服务端签发 5 分钟有效的一次性 `validation_id`，保存时校验，不依赖前端自述。
- [x] **应用范围**：新配置只绑定到新建会话；已经创建或正在运行的会话继续使用其创建时配置，避免静默换模。
- [x] **管理认证**：测试和保存要求 `OPS_WEB_ADMIN_TOKEN`，Origin 存在时必须命中 allowlist；前端只在 React 内存中持有 token。
- [x] **秘密存储**：默认写入 gitignored 的 `.ops-agent-secrets/model.json`；生产部署必须通过 `OPS_SETTINGS_FILE=/etc/ops-agent/settings.json` 覆盖。
- [x] **MCP 行为**：GET 只读取当前进程已知状态和预登记配置，不因页面读取而启动、重连或执行 MCP server。
- [x] **零 Rust 前置门**：M2 代码开始前先收敛已发现的 OpenAI SDK、Pydantic v2 API、官方 MCP SDK和依赖入口冲突；否则 Key 保存成功也不能保证 LoongArch Web/TUI 启动。

## 1. Requirements (Context)

- **Goal**: 提供真实、安全、可审计的 Web 系统设置页，使用户能填写 OpenAI-compatible 请求地址、模型名称和 API Key，测试连通性后保存并应用到新会话，同时只读查看预登记 MCP 的真实状态。
- **In-Scope**:
  - 新增 `系统设置` 主导航，仅在后端能力完成后显示。
  - 模型连接的读取、连通性测试、保存和新会话应用。
  - 原子 secrets 文件、POSIX `0600`、Windows 权限降级标记和秘密脱敏。
  - 管理 token、Origin 校验、测试/保存限流和追加式审计。
  - MCP server 配置与已知连接状态的只读、脱敏 DTO。
  - M2 所依赖的零 Rust Web/TUI/MCP 导入链收敛。
  - Pydantic 1 与 Pydantic 2 兼容测试；LoongArch 默认路径仍不安装 Rust 包。
- **Out-of-Scope**:
  - 不新增、编辑、启停、测试或重连 MCP server。
  - 不向前端返回 MCP `command`、`args`、`env`、工作目录或配置文件绝对路径。
  - 不提供 Key reveal、复制、导出或“显示尾号”；首版不提供清除 Key。
  - 不修改权限模式、绝对黑名单、工具 allowlist 或运维动作风险。
  - 不实现用户系统、RBAC、TLS、公网发布或多租户秘密管理。
  - 不实现定时任务或调度器。
  - 不把测试连接当成普通聊天，不保存测试响应正文。
  - 不允许未测试配置覆盖当前可用配置。
  - 不承诺多 worker 对同一 settings 文件并发写；首版仍为单进程/单 worker。

## 1.1 Context Sources

- Requirement Source: 2026-07-19 用户要求先完成 M2，以便通过 Web 导入 Key 测试，并要求审计当前零 Rust 版本。
- Parent Spec: `mydocs/specs/2026-07-19-web-operations-control-plane-design.md` §0、§3.3、§4、§5.2。
- Preceding Milestone: `mydocs/specs/2026-07-19-web-operations-dashboard-m1-design.md`。
- Zero-Rust Spec: `mydocs/specs/2026-07-19-loongarch-zero-rust-adoption.md`。
- Deployment Refs:
  - `mydocs/specs/2026-07-19-loongarch-deployment-guide.md`
  - `mydocs/specs/2026-07-19-kylin-deployment-guide.md`
- Source Evidence:
  - `config.py`, `core/agent_loop.py`, `core/agent_service.py`, `core/llm_client.py`, `core/compat.py`
  - `api/app.py`, `api/runtime.py`, `api/operations.py`, `api/models.py`
  - `tools/mcp_client.py`, `tools/mcp_server.py`, `tools/mcp_stdio_native.py`, `tools/registry.py`
  - `requirements.txt`, `requirements/*.txt`, `pyproject.toml`
  - `scripts/install-loongarch.sh`, `scripts/ops-agent.sh`
  - `web/src/App.tsx`, `web/src/api.ts`, `web/src/styles.css`
- External primary references:
  - FastAPI Pydantic v1 migration note: https://fastapi.tiangolo.com/how-to/migrate-from-pydantic-v1-to-pydantic-v2/
  - FastAPI package dependencies: https://pypi.org/project/fastapi/
  - HTTPX package extras/dependencies: https://pypi.org/project/httpx/
  - httpx-sse is a separate package: https://pypi.org/project/httpx-sse/

## 1.5 Codemap Used (Feature/Project Index)

- Codemap Mode: `project + feature drill-down`
- Codemap File: `mydocs/codemap/2026-07-05_19-43_ops-agent项目总图.md`
- Key Index:
  - Config entry: `AgentConfig` -> `AgentLoop` / `AgentService` / `OperationsService`
  - Web entry: `create_app` -> `WebRuntime` -> routers -> React API
  - Secret persistence: new `SettingsStore` under managers
  - MCP evidence: `mcp_servers.json` -> `MCPClientManager` -> `ToolRegistry`
  - Audit: `AuditLogger` 8-phase JSONL
- Freshness: project codemap predates zero Rust and M1; this child Spec uses current source reads as authoritative evidence.

## 1.6 Context Bundle Snapshot

- Bundle Level: Standard-in-spec; no separate context file.
- Key Facts:
  - Current Web public config is derived from static `MODEL_PROFILES` and environment variables.
  - Agent loops persist per Web session, so configuration can be snapshotted at session creation to satisfy “new sessions only”.
  - Current Operations interpretation and current local environment still use the OpenAI SDK path.
  - Current MCP manager imports the official SDK at module import time.
  - Current M1 React page already owns an in-memory admin token for AI interpretation; M2 should centralize it instead of storing a second token.
  - Current repository contains a zero Rust requirements split, but old root requirements and old deployment instructions still install Rust-backed packages.

## 1.7 Minimum Chaos Unit Assessment

- Final Goal: Web 控制平面具备配置、态势和自动化三类真实能力。
- Current Task Unit: 模型连接设置 + MCP 只读状态 + 直接阻塞它们的零 Rust 收敛。
- Why small enough: 不开放 MCP 写配置、不修改权限策略、不实现调度；Phase 0 只修复 M2 必经的导入/依赖链。
- In-Scope Boundary: zero-rust gates, settings store/resolver, settings/MCP API, settings page, focused tests and deployment validation.
- Out-of-Scope Boundary: arbitrary MCP lifecycle controls, RBAC/TLS, scheduler, command execution.
- Verification Evidence: fresh venv dependency gate, Pydantic 1/2 test matrix, API negative tests, atomic-write fault injection, browser desktop/mobile and Kylin import/start evidence.
- Failure / Rework Plan: Phase 0 任一导入门失败则不进入 UI；保存故障保留旧文件；连接测试故障不签发 validation id；MCP 信息不足显示 configured/unavailable，不伪造 connected。
- Model Autonomy Space: 可按现有代码风格调整类拆分；不得放宽秘密、Origin、admin token、测试先于保存或零 Rust约束。
- User Decision: Pending explicit M2 execute approval.

## 2. Research Findings

### 2.1 Current Model Configuration Path

| Area | Current reality | M2 requirement |
|---|---|---|
| Profile | `MODEL_PROFILES` 静态字典 | 保存的 base_url/model 覆盖主模型配置 |
| Key | 环境变量读取 | 候选 Key 测试，成功后原子持久化 |
| Agent session | 每会话持久化 AgentLoop | 创建会话时冻结 resolved config |
| Operations AI | 独立构造模型 client | 与会话共用 resolver 和零 Rust client |
| Public config | 返回 profile/base_url/model | 返回 sanitized effective settings + source/revision |
| Admin auth | Operations 内部私有 helper | 提取共享认证组件，供 M2 写 API 复用 |

### 2.2 Zero-Rust Audit Verdict

**结论：架构方向合理，但当前实现不是端到端可用的零 Rust版本，执行 M2 前为 NO-GO。**

| Severity | Finding | Evidence | Required correction |
|---|---|---|---|
| BLOCKER | M1 Web 硬导入 OpenAI SDK | `api/operations.py:14` | 统一使用 `core.llm_client.AsyncLLMClient` |
| BLOCKER | M1 使用 Pydantic 2 专属 `model_validate` | `api/operations.py` | 通过 `core.compat` 提供 v1/v2 validate helper |
| BLOCKER | TUI MCP client 硬导入官方 `mcp` | `tools/mcp_client.py` + `main.py` | lazy optional backend 或 stdlib native client |
| BLOCKER | `ops mcp` 仍启动 FastMCP | `ops_agent_cli.py` -> `tools/mcp_server.py` | 默认切到 `tools.mcp_stdio_native`；SDK 仅可选 |
| BLOCKER | 旧安装入口重新引入 Rust | 根 `requirements.txt` 含 openai/Pydantic2/mcp；旧 Kylin guide 要求安装它 | 统一入口并废止旧命令 |
| HIGH | `fastapi<1.0` 上限过宽 | FastAPI 0.126 起移除 Pydantic v1 支持 | 零 Rust线固定 `fastapi>=0.119,<0.126` |
| HIGH | `httpx[sse]` 是不存在的 extra | HTTPX 发布元数据无 `sse` extra | 使用 `httpx`；仅真需要 SSE client 时单独加 `httpx-sse` |
| HIGH | Web install 使用 `--no-deps` | fresh venv 会漏 Starlette、h11、click 等运行依赖 | 用审计过的约束文件正常解析纯 Python传递依赖 |
| HIGH | 当前测试环境不能证明零 Rust | 本机安装了 openai/mcp/jiter/pydantic-core | 增加 fresh no-SDK venv 和 import blocker gate |
| MEDIUM | 自写 client 的 `max_retries` 未实现 | `core/llm_client.py` 只保存字段 | 实现有界重试或移除虚假参数 |
| MEDIUM | httpx client 生命周期未完整关闭 | AgentService 关闭时未关闭每个 AgentLoop client | 增加 loop/service close 链 |
| MEDIUM | 零 Rust Spec 对 MCP client 的描述与源码不符 | Spec 称现有 client 零依赖，源码硬导入 SDK | 回写执行偏差，不继续传播错误事实 |
| MEDIUM | Web 构建产物被部署包排除 | `build_kylin_package.py` 排除 `web/dist` | 生产包必须先构建并包含 dist |

### 2.3 Evidence Already Collected

- Current environment focused tests:
  - `tests/test_llm_client.py`
  - `tests/test_mcp_stdio_native.py`
  - `tests/test_operations_api.py`
  - `tests/test_web_api.py`
  - Result: **37 passed**.
- Import blocker simulation with `openai` and `mcp` unavailable:
  - `core.agent_loop`: imports successfully through httpx fallback.
  - `api.app`: fails because `api.operations` imports `openai`.
- Current environment contains `openai`, `mcp`, `jiter` and `pydantic-core`; therefore 37 passing tests are functional evidence, not zero Rust deployment evidence.

### 2.4 Adversarial Product Decisions

1. **保存成功不等于模型可用。** 服务端只允许保存刚刚成功测试过的同一配置版本。
2. **Key 留空有上下文。** 有已保存/环境 Key 时表示保留；首次配置且无有效 Key 时测试和保存均拒绝。
3. **错误正文可能泄密。** Provider 错误只返回分类、HTTP 状态和限长脱敏摘要；不返回响应正文、请求 header 或完整 query。
4. **base_url 是 SSRF 面。** 仅允许 http/https，拒绝 userinfo、query、fragment、超长 URL、unspecified/multicast/link-local 和云 metadata 地址；禁用自动 redirect。
5. **内网模型仍需支持。** loopback/private 地址可由持有 admin token 的本地管理员配置，但 UI 明示 HTTP/内网风险；该能力不适用于公网无认证部署。
6. **GET 不产生进程副作用。** MCP 状态页不得因为查看而启动 server。
7. **配置切换不污染会话。** 保存后只影响新会话；页面明确提示“新会话生效”。
8. **没有真实状态就显示未知。** MCP 不能把“配置存在”渲染成“已连接”。
9. **秘密不进入 React 持久层。** Key 和 admin token 不写 localStorage/sessionStorage/cookie/URL。
10. **单 worker 是真实约束。** 首版不伪装跨 worker 热更新和文件锁一致性。

## 3. Product And Data Contract

### 3.1 Navigation

M2 完成后主导航为：

`会话 / 运维态势 / 系统设置`

- `定时任务` 继续隐藏到 M3 完成。
- 系统设置位于桌面侧栏底部、移动端底部导航末项。
- 会话页面的消息、SSE、输入框和上下文抽屉保持不变。

### 3.2 Settings Page Layout

页面使用紧凑、安静的全宽设置布局，不做营销 hero，不使用卡片套卡片。

#### Model Connection

- 预设选择：可选，用于填充现有 `MODEL_PROFILES` 的地址和模型；用户可继续手工修改。
- `base_url`: URL input，最大 2048 字符。
- `model_id`: text input，1-200 字符。
- `api_key`: password input，不提供 reveal；保存后立即清空。
- 状态信息：
  - Key 已配置/未配置。
  - 当前来源：saved/environment/profile。
  - 当前 revision 与更新时间。
  - 新配置只对新会话生效。
  - POSIX 权限是否已加固。
- 命令：
  - “测试连通性”：真实后端调用。
  - “保存并应用”：仅在 validation id 有效且字段未变化时可用。
- 测试结果：
  - provider host、model id、成功/失败、耗时、错误分类。
  - 不显示模型回复内容、不显示完整 URL query、不显示 Key。

#### MCP Status

- 列表字段：
  - server name
  - transport family
  - configured / connected / error / unavailable
  - discovered tool count
  - tool names
  - last checked time
  - sanitized last error
- 不显示或提供：
  - command、args、env、cwd
  - 新增、编辑、启停、测试、重连按钮
- 若当前 Web 进程没有连接管理器，只显示“已配置，当前进程未连接”，不得显示绿色 connected。

### 3.3 Empty, Loading And Error States

- Settings GET 失败：保留表单内用户未提交内容，显示可重试错误。
- Connection test 失败：保存继续禁用，旧配置保持生效。
- Save 401：清除内存 admin token，重新弹出解锁 dialog。
- Save 409：revision 冲突，重新加载 public settings，不覆盖服务器新值。
- Save 422：字段或 validation id 不匹配。
- Save 500：显示“旧配置仍生效”；不得乐观更新。
- MCP 配置不存在：显示“未预登记 MCP server”，不显示占位 server。
- 权限无法加固：Windows 本地允许保存并显示 degraded；POSIX chmod/ownership 失败则保存失败。

## 4. Storage And Resolution Contract

### 4.1 Stored File

Schema version 1:

```json
{
  "schema_version": 1,
  "revision": 3,
  "base_url": "https://api.example.com/v1",
  "model_id": "example-model",
  "api_key": "<secret>",
  "updated_at": "UTC ISO-8601"
}
```

- API 永不直接序列化此对象。
- 最大文件 64 KiB。
- UTF-8 JSON，不允许重复 key。
- 默认路径 `.ops-agent-secrets/model.json`，新增整个目录到 `.gitignore` 和部署包排除。
- 生产路径由 `OPS_SETTINGS_FILE` 指定；LoongArch 推荐 `/etc/ops-agent/settings.json`。
- 不创建含秘密的备份文件。

### 4.2 Atomic Write

1. 验证目标父目录。
2. 拒绝目标或临时路径为 symlink。
3. 在同目录创建不可预测临时文件。
4. POSIX 以 `0600` 创建，写入后 flush + fsync。
5. `os.replace` 原子替换。
6. fsync 父目录。
7. 任一步失败删除临时文件，旧配置保持原样。
8. Windows 采用原子 replace，并返回 `permission_hardened=false`；不谎称 ACL 等价于 `0600`。

### 4.3 Effective Configuration Precedence

`saved settings > current MODEL_PROFILE/environment > static profile default`

- 保存配置必须包含 Key。
- 首次保存时空 Key不能从“未配置”变成有效配置。
- 若 saved 文件不存在，继续兼容现有环境变量。
- 若 saved 文件损坏或权限不安全：
  - public settings 返回明确 error/degraded。
  - 不静默把损坏文件当作未配置。
  - Agent 新会话拒绝启动并给出安全错误；旧会话不受影响。
- security reviewer profile 继续使用独立静态/环境配置，本 M2 不随主模型设置变化。

### 4.4 Session Binding

- `WebRuntime.create_session()` 时解析一次 effective model config，并保存 revision 到 session context。
- `AgentService._ensure_loop()` 使用 session-bound config。
- 保存设置不重建或关闭现有 AgentLoop。
- 新会话使用最新 revision。
- TUI 每次 `ops agent` 启动时解析一次 saved settings。
- Operations AI 每次新 interpretation 创建 client 时读取最新 effective settings。
- 所有 client 在 service/loop close 时显式 `aclose`。

## 5. API And Security Contract

### 5.1 Public Read APIs

#### `GET /api/settings`

Response:

```json
{
  "model": {
    "base_url": "https://api.example.com/v1",
    "model_id": "example-model",
    "api_key_configured": true,
    "source": "saved",
    "revision": 3,
    "updated_at": "2026-07-19T00:00:00Z"
  },
  "storage": {
    "configured": true,
    "permission_hardened": true,
    "error_code": null
  },
  "presets": [
    {"id": "deepseek-r1", "base_url": "...", "model_id": "..."}
  ]
}
```

- 不返回 Key、Key 前后缀、Key 长度、环境变量名或 settings 绝对路径。
- `base_url` 返回规范化后的 scheme/host/port/path，不包含 userinfo/query/fragment。

#### `GET /api/mcp/servers`

Response item:

```json
{
  "name": "filesystem",
  "transport": "stdio",
  "status": "configured",
  "tool_count": 0,
  "tools": [],
  "checked_at": null,
  "error": {
    "code": "not_connected_in_web_process",
    "message": "当前 Web 进程未连接"
  }
}
```

- GET 不启动 server、不执行 command、不写审计。
- server name 和 tool name 需限制长度并按纯文本渲染。

### 5.2 Mutating APIs

#### `POST /api/settings/model/test`

Request:

```json
{
  "base_url": "https://api.example.com/v1",
  "model_id": "example-model",
  "api_key": "optional candidate; blank retains effective key",
  "expected_revision": 3
}
```

Success:

```json
{
  "ok": true,
  "provider_host": "api.example.com",
  "model_id": "example-model",
  "elapsed_ms": 418,
  "validation_id": "opaque random id",
  "expires_at": "UTC ISO-8601"
}
```

- Admin token + Origin required.
- Per token/process: one active test; minimum interval 3 seconds.
- Connect timeout 5 秒，总超时 15 秒。
- 使用 `POST /chat/completions`、固定无敏感 prompt、`max_tokens=1`，不注册 tools。
- 不保存候选 Key，不缓存 provider 响应。
- `validation_id` 绑定规范化 base_url、model_id、candidate/effective key 的服务端 HMAC 指纹和 expected revision；HMAC key 为进程启动时生成的 256-bit 随机值，只存在内存，服务重启后所有 validation id 自动失效。
- validation 记录只存在内存，最多 100 项，按过期时间清理；不保存候选 Key、Key 明文或可离线比对的无盐哈希。
- redirect disabled。

#### `PUT /api/settings/model`

Request:

```json
{
  "base_url": "https://api.example.com/v1",
  "model_id": "example-model",
  "api_key": "optional candidate; blank retains effective key",
  "expected_revision": 3,
  "validation_id": "opaque id from test"
}
```

- Admin token + Origin required。
- validation id 必须与当前字段、Key 指纹和 revision 完全一致。
- revision 不一致返回 409。
- 原子保存成功后 validation id 失效。
- 返回与 GET 相同的 sanitized model/storage 结构。
- 不通过 SSE 广播 Key 或请求体。

### 5.3 Shared Admin Authentication

提取 `api/admin_auth.py`：

- `verify_admin_request(request, candidate_token)`
- constant-time compare。
- Origin allowlist。
- token 缺失/错误 401；服务端未配置 503；Origin 不允许 403。
- CLI/API 无 Origin 请求仍需 token。
- React `AdminTokenProvider` 只存内存，Operations AI 与 Settings 共用。
- 页面刷新或 401 后 token 消失。

### 5.4 URL Validation And SSRF Controls

- 只允许 `http` / `https`。
- host 必须存在。
- 禁止 username/password、query、fragment。
- base path 规范化为无尾部 slash；client 追加 `/chat/completions`。
- 拒绝 unspecified、multicast、link-local、`169.254.169.254` 和已知 metadata host。
- DNS 解析结果若包含禁用地址则拒绝。
- loopback/private 地址允许，但仅面向可信管理员部署。
- redirect disabled；TLS 校验默认开启且首版不可关闭。
- 审计只记录 scheme、规范化 host、port、model、结果、耗时、错误类别。

### 5.5 Audit Contract

- Connection test:
  - phase: `validate`
  - source: `web-settings`
  - detail: host/model/outcome/elapsed/error_type
- Save:
  - phase: `execute` + `confirm`
  - source: `web-settings`
  - detail: old_revision/new_revision/host/model/outcome
- 禁止记录：Key、admin token、validation id、请求 body、provider response、完整 URL query。
- 审计失败时：
  - test 可返回结果但标记 audit degraded。
  - save 属于管理写操作，审计无法追加则保存失败，旧配置保持。

## 6. MCP Status Contract

### 6.1 Status Sources

1. 解析预登记 `mcp_servers.json`，仅保留 server name 和 transport family。
2. 如果当前进程存在 `MCPClientManager`，合并真实 session/tool/error snapshot。
3. 如果当前进程未启动 manager，状态为 `configured`，不是 connected。
4. 配置解析失败生成一个全局 sanitized error，不回传原始 JSON、命令或路径。

### 6.2 Native Client Requirement

为满足默认零 Rust路径：

- `tools/mcp_client.py` 不得在模块 import 时要求官方 SDK。
- 默认 stdio client 使用 stdlib asyncio + JSON-RPC，至少支持 initialize/tools/list/tools/call/ping。
- 官方 SDK backend 只能在 `mcp-extra` 安装且显式启用时 lazy import。
- `ops mcp` 默认启动 `tools.mcp_stdio_native`。
- Status snapshot 必须线程/协程安全，并且只包含脱敏字段。
- Web readonly Agent 不因 M2 自动获得 MCP 工具；工具接入仍走独立 allowlist 和 PermissionManager。

## 7. Zero-Rust Compatibility Contract

### 7.1 Dependency Truth

- `requirements/loongarch.txt` 为目标平台真相源。
- 根 `requirements.txt` 不得再包含 `openai`、`mcp`、Pydantic 2 或 Rust-backed package；它只能组合已审计的 runtime/web/dev 集合。
- `pyproject.toml` 与 requirements 分组版本范围必须一致。
- Pydantic v1 路径固定 Python 3.11-3.13。
- FastAPI 固定 `>=0.119,<0.126`，避免 0.126+ 移除 Pydantic v1。
- 使用 `httpx`，不使用不存在的 `httpx[sse]` extra。
- 不使用 `uvicorn[standard]`。
- fresh install 正常解析 Starlette、h11、click 等纯 Python传递依赖，不用会漏依赖的全局 `--no-deps`。
- `pip install --no-deps -e .` 仅用于项目本体，依赖必须先由受控 requirements 安装。

### 7.2 Pydantic Compatibility

在 `core.compat` 增加：

- `model_validate(model_type, payload)`
- `model_dump(model)`
- `BaseModel`, `Field`
- Pydantic 1/2 共同行为测试。

所有 Web DTO 通过 compat 入口，业务代码不得直接调用 v2-only API。

### 7.3 LLM Client

- Runtime/Operations/Settings test 统一使用 `core.llm_client.AsyncLLMClient`。
- 不再“若 openai 已安装则优先 SDK”，保证行为可重复。
- `max_retries` 必须实现限定的网络/429/5xx退避，或从构造函数移除；不得保留无效开关。
- 错误日志不记录响应正文；仅记录状态、请求 id、错误分类和限长安全摘要。
- 所有 client 显式 close。

### 7.4 Fresh Environment Gate

目标 venv 中以下 distribution 必须不存在：

- `openai`
- `mcp`
- `jiter`
- `pydantic-core`
- `orjson`
- `cryptography`
- `uvloop`
- `httptools`

必须能导入：

- `api.app`
- `core.agent_loop`
- `core.llm_client`
- `tools.mcp_client`
- `tools.mcp_stdio_native`
- `managers.settings_store`

## 8. Plan (Contract)

### 8.1 File Changes

#### Phase 0: Zero-Rust Convergence

- `requirements.txt`: 改为组合已审计的依赖集合，不再装 SDK/Pydantic2。
- `requirements/runtime.txt`: 保持纯 Python runtime并修正文案。
- `requirements/web.txt`: pin FastAPI Pydantic1 兼容范围，移除 `httpx[sse]`。
- `pyproject.toml`: 与 requirements 一致。
- `core/compat.py`: 补 validate/dump helpers和缺失类型导入。
- `core/agent_loop.py`: 确定性使用 httpx LLM client并支持显式 close。
- `core/agent_service.py`: session config snapshot和 client close生命周期。
- `api/operations.py`: 移除 OpenAI SDK和 v2-only API。
- `tools/mcp_client.py`: 默认 native stdio client，官方 SDK lazy optional。
- `ops_agent_cli.py`: `ops mcp` 默认 native server。
- `main.py`: 无官方 MCP SDK 时 TUI 可启动。
- `scripts/install-loongarch.sh`: 正常安装审计过的纯 Python传递依赖。
- `mydocs/specs/2026-07-19-kylin-deployment-guide.md`: 废止旧 root requirements 命令。
- `tools/build_kylin_package.py`: 构建并包含 `web/dist`，排除 secrets。

#### Phase 1: Settings Backend

- `managers/settings_store.py`: 原子 secrets store、revision、resolver、permissions。
- `config.py`: 主模型 override snapshot，不在 repr/log 中暴露 Key。
- `api/admin_auth.py`: 共享管理认证和 Origin 校验。
- `api/settings.py`: public settings、test、save、validation id、audit。
- `api/models.py`: settings DTO，使用 compat。
- `api/runtime.py`: SettingsService生命周期和 session config provider。
- `api/app.py`: 注册 settings router。
- `.gitignore`: 忽略 `.ops-agent-secrets/`。

#### Phase 2: MCP Read-Only API

- `api/mcp.py`: sanitized MCP status router。
- `tools/mcp_client.py`: 暴露只读 status snapshot。
- `tools/registry.py`: 批量读取 source=mcp 工具元数据，不返回 handler/schema内部值。
- `api/runtime.py`: 注入当前进程已知 MCP status source，不因 GET 启动 server。

#### Phase 3: React

- `web/src/adminAuth.tsx`: 共享内存 admin token context。
- `web/src/pages/SettingsPage.tsx`: 模型连接和 MCP 状态页面。
- `web/src/api.ts`: settings/MCP DTO和请求。
- `web/src/App.tsx`: 后端完成后加入系统设置导航；会话和运维态势不回归。
- `web/src/pages/OperationsPage.tsx`: 复用共享 admin token。
- `web/src/styles.css`: 紧凑设置布局和响应式规则。

#### Tests

- `tests/test_settings_store.py`: 原子写、权限、revision、故障回滚、symlink、secret redaction。
- `tests/test_web_settings.py`: auth/origin/URL/test/save/validation/audit。
- `tests/test_mcp_status_api.py`: redaction、status semantics、GET无副作用。
- `tests/test_zero_rust_imports.py`: import blocker和依赖 denylist。
- `tests/test_pydantic_compat.py`: v1/v2 helper合同。
- 现有 `tests/test_operations_api.py`, `tests/test_web_api.py`, `tests/test_llm_client.py`, `tests/test_mcp_stdio_native.py`: 回归扩展。

### 8.2 Directional Signatures

```python
@dataclass(frozen=True)
class ResolvedModelConfig:
    base_url: str
    model_id: str
    api_key: str = field(repr=False)
    source: Literal["saved", "environment"]
    revision: int

class SettingsStore:
    def load(self) -> StoredModelSettings | None: ...
    def save(self, settings: StoredModelSettings, expected_revision: int) -> StoredModelSettings: ...
    def public_state(self) -> PublicSettings: ...

class SettingsService:
    def resolve_model(self) -> ResolvedModelConfig: ...
    async def test_model(self, request: ModelTestRequest) -> ModelTestResult: ...
    def save_model(self, request: ModelSettingsUpdate) -> PublicSettings: ...

def verify_admin_request(request: Request, candidate: str | None) -> None: ...
def validate_base_url(value: str) -> NormalizedBaseURL: ...
def list_mcp_status() -> list[MCPServerStatus]: ...
```

Frontend:

```typescript
function SettingsPage(props: SettingsPageProps): JSX.Element
function AdminTokenProvider(props: PropsWithChildren): JSX.Element
function useAdminToken(): AdminTokenState
```

### 8.3 Implementation Checklist

- [ ] 1. 增加 zero-rust import/denylist/Pydantic compatibility failing tests。
- [ ] 2. 修复 Operations、AgentLoop、MCP client/CLI 的 SDK 和 v2-only blocker。
- [ ] 3. 统一 requirements/pyproject/install guide，完成 fresh venv Web import gate。
- [ ] 4. 实现 LLM client retry/close合同和 AgentService session config snapshot。
- [ ] 5. 实现 SettingsStore原子写、权限、revision和 effective resolver。
- [ ] 6. 提取共享 admin auth和 URL/SSRF校验。
- [ ] 7. 实现 settings GET/test/save、validation id和脱敏审计。
- [ ] 8. 实现 MCP只读 status DTO/API，证明 GET 无启动/重连副作用。
- [ ] 9. 实现共享内存 admin token和 SettingsPage。
- [ ] 10. 导航加入系统设置；未实现的定时任务继续隐藏。
- [ ] 11. 运行 focused、完整回归、Pydantic1/2和前端构建。
- [ ] 12. 浏览器验证测试失败、成功、保存、新旧会话 revision和 MCP状态。
- [ ] 13. 构建包含 `web/dist` 的零 Rust部署包，在麒麟验证安装/import/Web/真实Key连接。
- [ ] 14. 回写本 Spec和母 Spec，不提前声明 M3。

### 8.4 Acceptance Criteria

- [ ] fresh LoongArch venv 不安装 denylist distribution，且 `api.app`、TUI、native MCP均可导入/启动。
- [ ] Pydantic1和Pydantic2测试矩阵都能通过 settings/M1 API合同。
- [ ] 无 admin token或错误 Origin无法测试/保存模型配置。
- [ ] GET settings、HTTP错误、审计、DOM、console和SSE中均无原始Key。
- [ ] Key留空会保留有效旧Key；首次无Key时不能测试或保存。
- [ ] 未通过连接测试、validation过期/复用/字段变化/revision冲突均不能保存。
- [ ] 保存中任意故障不损坏或覆盖旧配置。
- [ ] POSIX文件模式为0600；Windows明确显示permission degraded。
- [ ] 保存只影响新会话；现有会话继续使用旧revision。
- [ ] Operations AI与新会话使用同一effective settings resolver。
- [ ] MCP API不返回 command/args/env/cwd/path，不提供写控件，GET不启动进程。
- [ ] 设置页面只显示真实测试/保存/状态结果，无占位按钮。
- [ ] 1280x800、1440x900、440x900、390x844无横向溢出、遮挡或不可达操作。
- [ ] 麒麟服务器可从Web填入Key、测试成功、保存后新会话真实对话；重启后配置仍生效。

### 8.5 Validation Matrix

| Layer | Command / Evidence | Target |
|---|---|---|
| Zero Rust deps | fresh venv + distribution denylist | 无SDK/Rust包 |
| Import blocker | block openai/mcp then import app/TUI/MCP | 全部成功 |
| Pydantic matrix | isolated v1 and v2 test jobs | DTO/API一致 |
| Store | fault injection + POSIX mode + symlink | 原子/0600/旧值保留 |
| API security | auth/origin/SSRF/revision/validation negative tests | 全拒绝正确 |
| Secret canary | response/audit/log/DOM scan | 零回显 |
| LLM | MockTransport + one real user-triggered test | 真实可解释 |
| MCP | fake config/manager + process spawn spy | 脱敏且GET无副作用 |
| Existing backend | M1/会话/SSE/task/audit focused regression | 不回归 |
| Frontend | TypeScript/Vite build | 通过 |
| Browser | desktop/mobile interaction and console | 无错误/溢出 |
| Kylin | install, imports, web start, save/restart/new chat | 目标平台通过 |

### 8.6 Spec Review Notes (Pre-Execute)

| Check | Verdict | Evidence |
|---|---|---|
| Requirement clarity & acceptance | PASS | Parent decisions + M2 fields/auth/MCP boundaries fixed |
| Plan executability | PASS | Existing config/runtime/router/React extension points identified |
| Secret safety | PASS | no reveal, atomic 0600, admin auth, audit redaction, validation id |
| Zero Rust readiness | NO-GO before Phase 0 | current Web/MCP/import/dependency blockers reproduced |
| No-placeholder rule | PASS | navigation appears only after backend; MCP unknown shown honestly |
| Rollback readiness | PASS | old config retained on test/save/audit failure; new sessions only |

- Readiness Verdict: **GO for M2 execution only if Phase 0 is executed first; NO-GO for declaring the current branch zero Rust ready.**
- Required approval phrase: `Plan Approved: Milestone 2 Execute`.
- Highest risks:
  - accidental Key exposure through exceptions/audit;
  - Pydantic1/FastAPI version drift;
  - native MCP client wire compatibility;
  - SSRF through model base URL;
  - stale dependency/documentation entry points.
- Phase Reminder: 实施后必须用“没有 openai/mcp/pydantic-core 的新 venv”验证，不能只在当前 Windows环境跑绿。

### 8.7 Route Alignment

- Original parent assumption: M2 only adds settings store/API/UI。
- Current route: 在 M2 Phase 0 先修复直接阻断 settings、Web和 MCP展示的零 Rust断链，再进入原 M2功能。
- Why it fits terrain: Key测试和Operations AI必须共用 LLM client；MCP只读状态必须能在无官方SDK环境导入；Pydantic1是目标部署的DTO基础。
- Scope impact: Expanded only by direct prerequisites; no M3, permission or arbitrary MCP management added.
- User Decision: Pending M2 approval.

## 9. Execute Log

- [ ] Not started. No Python/React/dependency changes authorized by this child Spec.

## 10. Review Verdict

| Axis | Key Checks | Verdict | Evidence |
|---|---|---|---|
| Spec Quality & Requirement Completion | M2 goal/scope/security/acceptance | PASS | Sections 0-8 |
| Spec-Code Fidelity | Plan vs implementation | PENDING | Execute not started |
| Code Intrinsic Quality | secrets/zero-rust/MCP/tests | PENDING | Execute not started |

- Overall Verdict: PENDING
- Blocking Issues: M2 execute approval; Phase 0 blockers.
- Regression risk: High if settings UI is added before Phase 0; Medium when checklist order is followed.

## 11. Plan-Execution Diff

- None. Execute not started.

## 12. Project Sync Candidates

- Stable candidates after validation:
  - saved model settings override environment only for new sessions;
  - Web settings use server-side validation ids and in-memory admin token;
  - MCP status GET has no process side effects;
  - LoongArch default runtime deterministically uses httpx/native MCP/Pydantic1.
- Suggested destinations after Kylin validation:
  - `PROJECT_KNOWLEDGE.md`: zero Rust truth and M2 module status.
  - `README.md`: settings behavior and Key safety.
  - `docs/DESIGN.md`: settings resolver, MCP status and dependency map.
  - Parent Web control-plane Spec: M2 execute/review state.
- Sync decision: Not synced.
- Reason: implementation and target-platform evidence pending.
