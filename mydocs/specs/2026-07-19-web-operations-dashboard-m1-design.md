# SDD Spec: Web 运维态势 Milestone 1

> Spec Type: Feature Spec
> Parent: `mydocs/specs/2026-07-19-web-operations-control-plane-design.md`
> Date: 2026-07-19
> Workflow: `sdd-riper-one` single-project
> Phase: Review
> Approval: `Plan Approved: Milestone 1 Execute` received 2026-07-19
> Execute: Implemented and locally validated; Kylin/LoongArch acceptance pending

## 0. Open Questions

- [x] None。导航、AI 触发、安全边界和实施顺序均继承母 Spec 已批准决策。

## 1. Requirements (Context)

- **Goal**: 把现有“运行概览”升级为真实的 Linux 运维态势页，结构化展示主机、CPU/load、内存、磁盘、进程、网络、日志、服务、任务和审计，并提供基于当前快照的 AI 通俗化解读。
- **In-Scope**:
  - 新增真实的结构化运维快照 API，不依赖模型 Key。
  - 扩展现有 perception 采集数据，支持主机身份、CPU、监听端口和 failed services。
  - 每个分区返回采样时间、数据来源及 `ok/unavailable/error` 状态。
  - Web 导航在本里程碑只显示“会话 / 运维态势”；任务和审计迁入运维态势页内，并保留右侧上下文抽屉。
  - 页面可见时每 15 秒刷新；手动刷新可强制采样；页面隐藏时停止轮询。
  - AI 解读绑定 `snapshot_id`，输出 Markdown 三段式证据化说明。
  - Windows 本地开发允许 Linux 工具缺失并显示明确降级；麒麟/LoongArch 做实机验收。
- **Out-of-Scope**:
  - 不实现系统设置、模型配置写入、MCP 管理或定时任务。
  - 不改变会话组件的消息、SSE、输入框和只读 Agent 行为。
  - 不执行 kill/restart/cleanup，不接受来自 API 或 UI 的 shell/命令字符串。
  - 不实现历史时序库、趋势图、告警通知、主机集群或 Prometheus 替代品。
  - 不展示无真实后端能力的导航项、按钮、趋势和指标。
  - 不把 AI 推断当作事实，也不允许 AI 为缺失指标补值。

## 1.1 Context Sources

- Requirement Source: 2026-07-19 用户确认的 Web 信息架构与 `Product Approved, Plan Approved: Milestone 1`。
- Parent Spec: `mydocs/specs/2026-07-19-web-operations-control-plane-design.md`。
- Project Truth: `PROJECT_KNOWLEDGE.md`, `AGENTS.md`, `CLAUDE.md`。
- Design Refs: `docs/DESIGN.md`, `docs/designs/DOC-5-perception-layer.md`, `docs/designs/DOC-10-audit-log-design.md`。
- Source Evidence:
  - `perception/collector.py`, `perception/filter.py`, `perception/aggregator.py`
  - `api/app.py`, `api/runtime.py`, `api/models.py`
  - `web/src/App.tsx`, `web/src/api.ts`, `web/src/styles.css`
  - `tests/test_web_api.py`, `tests/week2_integration_test.py`

## 1.5 Codemap Used (Feature/Project Index)

- Codemap Mode: `project`
- Codemap File: `mydocs/codemap/2026-07-05_19-43_ops-agent项目总图.md`
- Key Index:
  - Entry: `api/app.py` -> `WebRuntime`
  - Perception: `Collector` -> `PerceptionFilter` -> `PerceptionAggregator`
  - Web: `web/src/App.tsx` -> `web/src/api.ts`
  - Evidence: `TaskManager` + 8 phase JSONL audit
- Freshness: codemap 早于当前 FastAPI/React；具体契约以本次源码读取为准。

## 1.6 Context Bundle Snapshot

- Bundle Level: Lite（直接索引母 Spec、当前源码和本子 Spec，不新增重复 context 文件）。
- Key Facts:
  - 现有 Collector 已并行采集 load/memory/disk/process/network/journal，但命令失败通常降级为空列表，UI 无法区分“确实为空”和“工具不可用”。
  - 现有 Web 只有 health/config/session/task/audit API；“运行概览”不包含主机深度数据。
  - 当前 `App.tsx` 同时包含聊天、概览、任务、审计和抽屉，适合把态势页拆到独立页面模块。
  - Web Agent 的 `off/readonly` 模式不应影响只读快照 API。
  - AI 解读可复用当前 OpenAI-compatible profile，但必须关闭 tools，且模型失败不能影响原始快照。

## 1.7 Minimum Chaos Unit Assessment

- Final Goal: Web 控制平面具备配置、态势和自动化三类真实能力。
- Current Task Unit: 只交付单主机、只读、当前快照型的“运维态势”。
- Why small enough: 不引入调度表或设置存储，不开放写命令；API、采集和单页 UI 可独立验证回滚。
- In-Scope Boundary: snapshot/capabilities/interpretation API + 运维态势页面 + focused tests。
- Out-of-Scope Boundary: 母 Spec Milestone 2/3 和会话执行权限。
- Verification Evidence: pytest、前端 build、桌面/移动浏览器截图、麒麟实机快照。
- Failure / Rework Plan: 任一采集器失败只降级该分区；AI 失败回退到原始快照；前端可回退到原 Overview。
- Model Autonomy Space: 可按现有风格微调组件拆分；不得减少来源/新鲜度/错误字段，不得增加命令输入。
- User Decision: Parent scope and child execution approved; implementation completed locally, target-platform acceptance pending。

## 2. Research Findings

### 2.1 Existing Reality And Gaps

| Area | Existing | Required change |
|---|---|---|
| Host | `/api/health` 仅 platform/architecture/Python | hostname、发行版、版本、kernel、uptime、CPU 数 |
| CPU | 仅 load average | 增加 `/proc/stat` 短采样 CPU usage；不可用时保留 load |
| Memory/disk | 已有原始字节和 inode | 结构化百分比、分区状态和来源 |
| Process | top 15 memory，字段较少 | 增加 user/elapsed，保留排序；不返回完整 argv |
| Network | 接口累计量 | 增加相邻快照速率、监听端口、来源与降级链 |
| Logs/services | journal warning 文本 | 增加 failed systemd services；限制条数和单行长度 |
| Errors | 命令失败常表现为空值 | 明确 `ok/unavailable/error`，错误消息脱敏 |
| Web | Overview + 独立 Task/Audit 页面 | 合并为 Operations tabs，保留抽屉 |
| AI | 会话 Agent 可调用模型 | 新建无工具的 snapshot interpretation 路径和缓存 |

### 2.2 Adversarial Decisions

1. **快照不是监控系统。** 单快照不画趋势；网络速率只有获得前一快照后才显示，否则为 `null`。
2. **空数据不等于健康。** 工具缺失、权限拒绝、超时和解析失败必须分别映射到 section status。
3. **进程参数可能含秘密。** API 只返回 PID、user、comm/name、状态、CPU/内存、RSS 和 elapsed，不返回完整 argv/env。
4. **日志有敏感面。** UI 最多展示 30 条、每条最多 500 字符；送入模型最多 10 条且总 payload 有硬上限。
5. **刷新可能形成命令风暴。** 服务端默认缓存 5 秒，同一时刻只允许一个采集任务；其他请求复用结果。
6. **AI 解读有成本和注入面。** 只接收服务端已保存的 snapshot id，不接收用户自带 snapshot 文本；模型调用禁用 tools。
7. **未实现页面不进入导航。** 本里程碑不提前显示“定时任务/系统设置”。

## 3. Product And Data Contract

### 3.1 Navigation And Layout

- 主导航：`会话 / 运维态势`。
- 运维态势页使用紧凑全宽布局，不做营销式 hero，不用卡片套卡片。
- 页面顶部：host、OS、kernel、architecture、uptime、健康状态、采样时间、数据年龄、刷新按钮、可用时显示 AI 解读按钮。
- 页内 tabs：`总览 / 进程 / 网络 / 日志与服务 / 任务与审计`。
- 任务与审计 tab 复用现有真实数据；全局右侧抽屉继续可从任意页面打开。
- 页面在 1280x800、1440x900、390x844 下无横向溢出、文本遮挡和不可达操作。

### 3.2 Snapshot Semantics

- `snapshot_id`: 每次真实采样生成不可预测 id；缓存命中返回同一 id。
- `sampled_at`: UTC ISO 8601。
- `age_seconds`: 响应时动态计算，不能固化在缓存对象中。
- `stale`: `age_seconds > 30`。
- `overall_status`: `critical | warning | partial | healthy`，优先级依次降低。
- `sections`: 每个分区包含 `status`, `source`, `error_code`, `message`；错误不得包含命令全文、环境变量或 traceback。
- 缓存：5 秒 fresh TTL；最多保留最近 20 个 snapshot 供 AI 解读，单项最长保留 10 分钟。
- 并发：采集中请求 coalesce；`force=true` 只绕过 fresh TTL，不绕过正在运行的采集，并受 2 秒最小强制刷新间隔限制。

### 3.3 Snapshot Payload

- `host`: hostname、os_name、os_version、kernel、architecture、uptime_seconds、cpu_count。
- `cpu`: usage_pct、load_1m/load_5m/load_15m、cpu_count。
- `memory`: total/available/used bytes、used_pct、swap total/used/used_pct。
- `disks[]`: mount、total/used/available bytes、used_pct、inode total/used/used_pct。
- `processes[]`: pid、user、name、cpu_pct、mem_pct、rss_bytes、status、elapsed_seconds；默认最多 15 条。
- `interfaces[]`: name、state、rx/tx bytes、rx/tx bytes_per_second、errors、drops。
- `listeners[]`: protocol、local_address、port、process_name、pid、source；默认最多 100 条。
- `logs[]`: timestamp 可空、priority、message、source；默认最多 30 条。
- `failed_services[]`: unit、load、active、sub、description；默认最多 50 条。
- `alerts[]`: level、category、message、fingerprint、evidence；不只返回冷却后告警。
- `collection_errors[]`: section、code、sanitized_message。

### 3.4 Collection Sources

- Host/CPU/memory/network counters 优先 `/proc`、`/etc/os-release` 和 Python `platform`。
- Disk: `df` 容量和 inode 输出，在 Python 中解析；过滤虚拟挂载的现有规则继续生效。
- Process: 固定 `ps` 参数；不拼接用户输入。
- Listeners: `ss` -> `netstat` -> `lsof`，记录实际成功来源。
- Logs: `journalctl`；无 journal 时为 unavailable。
- Services: `systemctl --failed`；非 systemd 环境为 unavailable。
- 所有外部命令均为代码内静态只读命令，受 `perception_timeout_s` 控制。

### 3.5 AI Interpretation

- `POST /api/operations/snapshot/interpret` 只接受 `snapshot_id`。
- 要求 `X-Ops-Admin-Token` 与 `OPS_WEB_ADMIN_TOKEN` 常量时间比较；Origin 存在时必须位于 `OPS_WEB_ORIGINS`。
- 前端只在 React state 中持有 admin token，不写 cookie、localStorage、sessionStorage、URL 或日志。
- 第一次点击 AI 解读时打开密码输入 dialog；认证失败清除内存 token。
- 用户可手动触发；已解锁且新快照出现 HIGH/CRITICAL 时自动触发一次。
- 相同 snapshot id 返回缓存，不重复调用模型。
- 模型输入是限长、服务端生成的结构化摘要，日志内容作为不可信数据包裹；tools 为空。
- 输出 Markdown 固定标题：`当前事实`、`需要关注`、`建议下一步`；建议必须引用指标或日志摘要。
- 模型 Key 缺失、超时或 provider 错误返回可解释错误；原始快照页面继续工作。

## 4. API And Security Contract

### 4.1 Endpoints

- `GET /api/operations/snapshot?force=false -> OperationsSnapshot`
- `GET /api/operations/capabilities -> OperationsCapabilities`
- `GET /api/operations/interpretations/{snapshot_id} -> SnapshotInterpretation | 404`
- `POST /api/operations/snapshot/interpret {snapshot_id} -> SnapshotInterpretation`

### 4.2 HTTP Behavior

- Snapshot endpoint: 200 代表 API 成功，即使部分 section unavailable；只有服务级不可恢复错误返回 500。
- Interpret: 401 token 缺失/错误；403 Origin 不允许；404 snapshot 不存在/过期；409 同 snapshot 正在生成；503 模型或 admin auth 未配置；504 模型超时。
- GET endpoints 不要求模型 Key或 Web Agent readonly 模式。
- `/api/health.features` 新增 `operations_snapshot` 和 `operations_interpretation`；后者只反映服务端模型/admin 配置是否具备，不泄露具体秘密。
- CORS 继续使用显式 origin allowlist；不放宽为 `*`。

### 4.3 Safety Invariants

- API 请求模型中不存在 `command`, `args`, `env`, `shell` 字段。
- Collector 不把 Web 输入插入命令。
- AI interpretation 不注册工具，不执行命令，不修改 snapshot。
- 普通轮询和强制刷新 GET 均不写审计，避免审计风暴；AI 解读记录脱敏审计事件。
- 审计记录 snapshot id、结果、耗时、错误类型和模型 id，不记录日志全文、prompt、completion、Key 或 admin token。
- 任务、审计和会话原有 API 路径保持兼容。

## 5. Plan (Contract)

### 5.1 File Changes

- `perception/collector.py`: 扩展 RawSnapshot/数据类，采集 host/CPU/listeners/failed services，并返回可区分的分区状态。
- `perception/filter.py`: 复用现有阈值生成当前快照告警；确保首个快照也能暴露绝对阈值告警，同时保持变化告警基线语义。
- `perception/aggregator.py`: 新增面向 UI 的纯序列化/派生逻辑、snapshot id 和相邻网络样本速率计算。
- `api/models.py`: 新增 operation DTO 和 interpretation request/response。
- `api/operations.py`: 新增 OperationsService、缓存、并发合并、APIRouter、受控模型解读与管理认证。
- `api/runtime.py`: 持有 OperationsService 生命周期，扩展 health feature flags。
- `api/app.py`: 注册 operations router，不改变现有 session/task/audit 路由。
- `web/src/api.ts`: 新增 snapshot/capability/interpretation 类型和请求。
- `web/src/pages/OperationsPage.tsx`: 新增态势 tabs、刷新、降级状态、AI dialog/Markdown 解读。
- `web/src/App.tsx`: 导航收敛为会话/运维态势，接入新页面；聊天和上下文抽屉行为保持不变。
- `web/src/styles.css`: 增加紧凑态势布局、表格、进度条、状态和响应式规则。
- `tests/test_operations_api.py`: API、缓存、并发、降级、认证、AI 缓存和脱敏测试。
- `tests/test_perception_collector.py`: 解析器、首快照告警、fallback 和工具缺失测试。
- `tests/test_web_api.py`: health feature 和原 API 兼容性回归。

### 5.2 Directional Signatures

- `async def Collector.collect() -> RawSnapshot`
- `def PerceptionFilter.process(snapshot: RawSnapshot) -> PerceptionResult`
- `def build_operations_snapshot(raw: RawSnapshot, result: PerceptionResult, previous: RawSnapshot | None = None) -> OperationsSnapshot`
- `async def OperationsService.get_snapshot(force: bool = False) -> OperationsSnapshot`
- `async def OperationsService.interpret(snapshot_id: str) -> SnapshotInterpretation`
- `def create_operations_router() -> APIRouter`
- `function OperationsPage(props: OperationsPageProps): JSX.Element`

Exact Pydantic/dataclass field names以 §3 数据合同为准；实现中如需调整签名必须先回写本 Spec。

### 5.3 Implementation Checklist

- [x] 1. 先补纯解析/序列化测试与 API fake collector 测试。
- [x] 2. 扩展 Collector 数据结构和分区状态，保证单项失败不传播。
- [x] 3. 修正首快照绝对告警并构造 OperationsSnapshot。
- [x] 4. 实现 OperationsService 的 5 秒缓存、2 秒强制刷新下限、single-flight 和 20 项快照存储。
- [x] 5. 实现只读 snapshot/capabilities API。
- [x] 6. 实现 admin token/Origin 校验、无工具 AI 解读、缓存和脱敏审计。
- [x] 7. 重组导航并实现 OperationsPage；未实现页面不出现。
- [x] 8. 运行 focused pytest 和现有 Web/API 回归。
- [x] 9. 构建 React，启动本地服务并做桌面/移动浏览器交互及截图验证。
- [ ] 10. 在麒麟/LoongArch 验证 `/proc`, `df`, `ps`, `ss/netstat/lsof`, `journalctl`, `systemctl` 的真实结果与降级状态。
- [x] 11. 将执行证据、偏差和剩余风险回写本 Spec。

### 5.4 Acceptance Criteria

- [x] 无模型 Key 时 `/api/operations/snapshot` 和原聊天页面仍正常。
- [x] 任一 Linux 工具缺失/超时/无权限时仅对应 section 降级，API 不返回整体 500。
- [x] 空数据、unsupported 和 error 在 DTO/UI 中可区分。
- [x] UI 展示 host、CPU/load、memory/swap、disk/inode、process、network/listeners、logs/services、tasks/audit 的真实数据或明确降级。
- [x] 页面可见时 15 秒刷新，隐藏时不轮询；5 秒内并发请求只产生一次真实采样。
- [x] 进程完整 argv、环境变量、API/admin Key、模型 prompt/completion 不出现在 API、DOM、日志或审计。
- [x] 未认证不能调用 AI 解读；相同 snapshot id 不重复请求模型。
- [x] AI 错误不清空、阻塞或伪造原始快照。
- [x] 会话消息、SSE、任务、审计 API 和右侧抽屉无回归。
- [x] 1280x800、1440x900、390x844 无布局溢出和控件遮挡。
- [ ] 麒麟/LoongArch 实机至少一份 snapshot 中 host/memory/disk/process 为 `ok`；目标镜像缺失的工具按实际显示 unavailable。

### 5.5 Validation Matrix

| Layer | Command / evidence | Target |
|---|---|---|
| Focused backend | `pytest -q tests/test_operations_api.py tests/test_perception_collector.py tests/test_web_api.py` | API/采集/回归通过 |
| Full Python | `pytest -q` | 已知 Windows-only skip 之外通过 |
| Frontend | `npm run build` in `web/` | TypeScript + Vite build 通过 |
| Browser | Playwright/in-app browser desktop + mobile screenshots and interactions | 数据真实、无 console error/overflow |
| Pixel sanity | screenshot + nonblank/content bounds check | 页面非空且主要区域不重叠 |
| Security | canary secret scan over API/audit/browser text | 无秘密回显 |
| Kylin | curl snapshot + browser view + tool-source comparison | LoongArch 真实采集证据 |

### 5.6 Spec Review Notes (Pre-Execute)

| Check | Verdict | Evidence |
|---|---|---|
| Requirement clarity & acceptance | PASS | 母 Spec 和用户批准已明确 M1 产品目标 |
| Plan executability | PASS | 现有 Collector/WebRuntime/App 均有清晰扩展点 |
| Risk / rollback readiness | PASS | 分区降级、缓存、模型隔离和页面回退均已定义 |
| No-placeholder rule | PASS | 未实现导航不出现，所有指标要求真实 DTO |
| Secret and command boundary | PASS | 无命令输入、argv/env 隐藏、AI 无 tools |

- Readiness Verdict: **GO after explicit child-spec execute approval**。
- Required phrase: `Plan Approved: Milestone 1 Execute`。
- Highest risks: shared perception behavior regression、Linux command format differences、AI/log data size；均有 focused test 和 Kylin 验收门。

### 5.7 Route Alignment

- Original assumption: 在现有 Overview 上直接填充指标。
- Selected route: 复用/扩展 perception，新增独立 OperationsService 和 OperationsPage。
- Why it fits terrain: 保持 Collector 为唯一系统采集源，Web API 负责缓存与认证，React 页面负责呈现；避免 UI 直接拼命令或复制采集逻辑。
- Scope impact: None。

## 6. Execute Log

- [x] 用户于 2026-07-19 明确批准 `Plan Approved: Milestone 1 Execute`。
- [x] 扩展 perception collector/filter/aggregator，新增主机、CPU、内存、磁盘、进程、网络、监听端口、日志和 failed services 的结构化快照及分区降级语义。
- [x] 新增 OperationsService 与 `/api/operations/*` 路由，包含缓存、single-flight、强制刷新下限、快照 LRU、管理认证、Origin 校验和无工具 AI 解读。
- [x] 新增 React `OperationsPage`，主导航收敛为“会话 / 运维态势”，五个页内视图均使用真实 API 或明确降级数据；未实现的系统设置和定时任务未进入导航。
- [x] 聚焦验证：`python -m pytest -q tests/test_operations_api.py tests/test_perception_collector.py tests/test_web_api.py` -> **15 passed**。
- [x] 前端验证：`npx tsc -b` 和 `npm run build` 均通过；Vite 生产构建生成 `web/dist`。
- [x] 本地运行验证：`OPS_WEB_AGENT_MODE=readonly python -m ops_agent_cli web --host 127.0.0.1 --port 8000`；health 同时报告 `agent_execution=true`、`operations_snapshot=true`。
- [x] 浏览器验证：会话页正常；运维态势五个 tab、手动刷新、任务/审计抽屉均可交互；1280x800、1440x900、440x900、390x844 的 `scrollWidth == clientWidth`，无应用 console error。
- [x] Windows 降级验证：`/proc`、`ps`、`journalctl`、`systemctl` 等 Linux 能力不可用时仍返回 HTTP 200，并逐 section 显示来源和错误；本机 `df` 数据与磁盘告警正常展示。
- [ ] 完整 `pytest -q` 当前结果为 **18 failed, 159 passed, 3 skipped, 22 errors**。失败集中于既有 Windows 临时目录/进程权限、旧六阶段审计断言和历史集成数据状态，不作为 M1 聚焦验证通过证据；需单独清理测试基线。
- [ ] 麒麟 V11 LoongArch 实机命令来源对照尚未执行，因此 M1 不能标记为跨平台最终验收完成。

## 7. Review Verdict

| Axis | Key Checks | Verdict | Evidence |
|---|---|---|---|
| Spec Quality & Requirement Completion | Goal/In/Out/acceptance | PASS | M1 范围已实现；仅目标平台验收项保持未勾选 |
| Spec-Code Fidelity | Files/signatures/checklist | PASS | 实际文件和 API/页面边界与 §5 计划一致 |
| Code Intrinsic Quality | Correctness/security/tests | PARTIAL | 15 项聚焦测试、构建和浏览器验证通过；完整套件与麒麟实机门仍未通过 |

- Overall Verdict: **PARTIAL PASS / READY FOR KYLIN VALIDATION**
- Regression risk: Medium。共享 perception 与 Web 导航已有聚焦覆盖；完整测试基线和 LoongArch 工具输出差异仍是剩余风险。

## 8. Plan-Execution Diff

- 计划要求在麒麟/LoongArch 完成最终实机验收；当前只完成 Windows 降级路径和本地浏览器验收，原因是本会话未获得目标服务器终端控制能力。
- `web/dist` 的生产构建在本地生成，由 FastAPI 同源静态服务直接提供；未引入额外前端开发服务器。
- 实现文件边界、API 路径、安全约束和导航范围无其他偏差。

## 9. Project Sync Candidates

- Stable facts after validated implementation:
  - Web Operations 使用 perception 作为单一采集源。
  - 快照 API 与模型配置解耦，Linux 工具按 section 降级。
  - M1 导航只暴露已实现页面，任务/审计成为态势页证据视图。
- Suggested destination: `PROJECT_KNOWLEDGE.md`, `README.md`, `docs/DESIGN.md`。
- Sync decision: Deferred until Kylin validation。
- Reason: 本地实现事实已形成，但目标平台能力矩阵尚未验收；完成实机验证后再同步项目真相源，避免过早声明跨平台完成。
