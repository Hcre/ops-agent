# SDD Spec: Web Console + Kylin Deployment + `ops agent` CLI

> 项目：`ops-agent`
> spec 落点：`ops-agent/mydocs/specs/`
> 模式：单项目模板
> 日期：2026-07-07
> 阶段：Research -> Plan -> (待用户批准 Execute) -> Review
> 关联：`docs/PRD.md` B/S 架构约束、`docs/research/LOONGARCH_COMPAT.md`、`README.md` 当前 CLI 入口

---

## 0. Open Questions

- [x] 用户目标已确认：需要补 Web 前后端、麒麟服务器部署适配、自然语言终端入口。
- [ ] Execute 许可：本 spec 批准前不修改代码。
- [ ] 前端包管理器选择：默认 `npm` + Vite；若目标机无 Node，可前端构建后只上传静态产物。
- [ ] 部署产物选择：默认先做 `tar.gz + install.sh + systemd service`，RPM 作为后续增强。

---

## 1. 用户要求复述与补充说明

你的要求可以补充成四个可验收目标：

1. **React + FastAPI 前后端设计与实现**
   - 做一个浏览器可打开的 OpsAgent Web Console。
   - 后端用 FastAPI，负责会话、消息、工具事件、审批、任务状态、审计日志 API。
   - 前端用 React，负责自然语言输入、回答展示、工具调用过程、风险审批弹窗、任务/审计侧栏。

2. **适配上传到麒麟服务器运行**
   - 目标环境：LoongArch64 + 银河麒麟高级服务器版 V11，符合 PRD 的 B/S 架构要求。
   - 需要有部署包、安装脚本、环境检查、systemd 服务、启动/停止/查看日志说明。
   - 前端应构建成静态文件，由 FastAPI 挂载或同机 Nginx 托管；优先减少目标机依赖。

3. **终端入口改为 `ops agent`**
   - 不希望用户记 `python main.py`。
   - 安装后应能直接输入：
     ```bash
     ops agent
     ```
     进入自然语言交互。
   - 同时建议支持：
     ```bash
     ops mcp
     ops web
     ops status
     ```
   - 技术上通过 Python console script 暴露 `ops` 命令，`agent` 是子命令；可额外提供 `ops-agent` 兼容别名。

4. **一个个实现，而不是一次性大爆炸**
   - 先设计总路线。
   - 再按 CLI -> 后端 API -> 前端 UI -> 麒麟部署 -> 集成验收逐步实现。
   - 每一步都有独立测试/启动证据。

---

## 2. Research Findings

### 2.1 当前仓库事实

- 当前入口：`python main.py` 和 `python main.py --mcp`。
- 当前没有 HTTP API 服务：项目级 codemap 明确写过 `APIs / controllers: 无（不是 Web 服务）`。
- 当前没有前端工程：仓库没有 `package.json`、Vite/React 配置、前端目录。
- 当前 `requirements.txt` 没有 FastAPI / uvicorn。
- 当前 Agent 主循环强绑定 CLI UI：`AgentLoop.run()` 通过终端 prompt 读输入，权限确认也走 CLI。
- 当前已有可复用能力：安全管道、工具注册、审计 JSONL、TaskManager/StateStore、runtime skills。

### 2.2 文档事实

- `docs/PRD.md` §五明确要求：采用 B/S 架构，部署在 LoongArch + 麒麟高级服务器版 V11。
- `docs/research/LOONGARCH_COMPAT.md` 结论：项目核心 Python 代码对 LoongArch 兼容性较好，主要风险是 Python 版本、pydantic v2/Rust 扩展、PyYAML C 扩展、系统工具路径。
- `README.md` 当前仍以 `python main.py` 作为运行方式，需要在 CLI 改造后同步更新。

### 2.3 关键设计判断

1. **Web 后端不应绕过 Agent 安全链路**
   - Web API 只是新的交互界面。
   - `exec_bash`、PermissionManager、IntentClassifier、AuditLogger 仍是唯一执行管道。

2. **FastAPI 需要一个 Agent 服务层，而不是直接调用 REPL**
   - 不能让 HTTP 请求调用 `AgentLoop.run()`，因为它是无限 REPL。
   - 需要抽出 `AgentService` / `SessionService`：接收一条自然语言消息，返回或流式推送 Agent 事件。

3. **审批机制需要从阻塞 CLI 变成可恢复 Web 审批**
   - 第一阶段可以保守：Web 只跑 `plan` 或只读模式，危险命令返回“需要在终端确认”。
   - 第二阶段再做真正的 Web approval：后端挂起操作，前端弹窗 approve/deny。

4. **麒麟部署先走源码包/离线包，不先做 RPM**
   - RPM 适合最终交付，但一开始成本高。
   - 先做 `dist/ops-agent-kylin.tar.gz` + `scripts/install_kylin.sh` + `systemd/ops-agent.service`，更快形成可测试闭环。

5. **`ops agent` 入口应该先做**
   - 这是低风险、用户体验收益高的改造。
   - 后续 `ops web` 可以复用同一个 CLI 框架启动 FastAPI。

---

## 3. Target Architecture

```text
Browser (React)
  ├─ Chat panel: natural language input/output
  ├─ Event timeline: perceive/reason/validate/execute/complete
  ├─ Approval modal: HIGH/CRITICAL operation confirmation
  ├─ Tasks panel: TaskManager persisted task status
  └─ Audit panel: JSONL audit viewer

FastAPI backend
  ├─ REST: health/session/tasks/audit/config
  ├─ WebSocket or SSE: streaming agent events
  ├─ AgentService: one-message AgentLoop facade
  ├─ ApprovalStore: pending approvals
  └─ StaticFiles: serves built React frontend

Existing runtime
  ├─ core/agent_loop.py
  ├─ tools/registry.py
  ├─ security/*
  ├─ managers/audit_logger.py
  ├─ managers/task_manager.py / state_store.py
  └─ skills/* runtime manuals
```

---

## 4. Scope

### In-Scope

- Add installable CLI command `ops` with subcommands:
  - `ops agent` -> REPL natural language interaction
  - `ops mcp` -> MCP stdio server
  - `ops web` -> FastAPI web server
- Add FastAPI backend skeleton and first usable APIs.
- Add React + TypeScript frontend skeleton.
- Add Web Console MVP pages:
  - Chat
  - Task status
  - Audit log list/detail
  - Tool/event timeline
- Add Kylin deployment assets:
  - environment check script
  - install script
  - systemd service template
  - deployment README
- Update README / PROJECT_KNOWLEDGE after validated milestones.

### Out-of-Scope

- No login/multi-user RBAC in MVP.
- No Kubernetes/Docker deployment as first target.
- No full async Web approval in the first backend skeleton unless explicitly selected.
- No RPM packaging in first iteration.
- No replacement of existing CLI REPL; `python main.py` can remain as compatibility path until `ops agent` is validated.

---

## 5. Implementation Plan

### Phase 1: Claude Code Style OpsAgent Shell (`ops agent`)

Product shape:

```bash
ops agent
```

After entering the shell, natural language is the default path and slash commands control runtime features:

```text
> check why disk is full
> /help
> /mode plan
> /status
> /skills
> /tasks
> /audit
> /config
> /web status
> /mcp status
> /exit
```

Files likely changed/added:

- `pyproject.toml` or packaging config
- `ops_agent_cli.py` or `ops_agent/cli.py`
- `core/agent_loop.py` slash command registry
- `README.md`
- tests or compile checks for CLI parser and command registry

Done evidence:

```bash
python ops_agent_cli.py --help
python ops_agent_cli.py agent --help
ops agent   # after editable install/package install
```

Phase 1 scope:

- Implement `ops agent` as the main outer entry.
- Keep external subcommands minimal (`--version`, optional `doctor` later).
- Add slash commands inside the shell: `/help`, `/mode`, `/status`, `/skills`, `/tasks`, `/audit`, `/config`, `/web`, `/mcp`, `/exit`.
- `/web` and `/mcp` inside the shell may start as status/placeholders until later phases implement managed services.

### Phase 2: FastAPI Backend Skeleton

Files likely added:

- `api/app.py`
- `api/schemas.py`
- `api/session_service.py`
- `api/routes/health.py`
- `api/routes/sessions.py`
- `api/routes/tasks.py`
- `api/routes/audit.py`

Initial endpoints:

```text
GET  /api/health
POST /api/sessions
POST /api/sessions/{session_id}/messages
GET  /api/tasks
GET  /api/audit
GET  /api/audit/{session_id}
WS   /api/sessions/{session_id}/events   (or SSE in MVP)
```

Done evidence:

```bash
ops web --host 127.0.0.1 --port 8000
curl http://127.0.0.1:8000/api/health
```

### Phase 3: React Frontend MVP

Files likely added:

- `web/package.json`
- `web/vite.config.ts`
- `web/src/App.tsx`
- `web/src/api/client.ts`
- `web/src/components/*`
- `web/src/styles.css`

MVP screens:

- Main chat workspace
- Right-side task/audit panel
- Event timeline for tool calls and audit phases
- Approval modal placeholder

Done evidence:

```bash
cd web
npm install
npm run dev
npm run build
```

### Phase 4: FastAPI Serves Built Frontend

Files likely changed:

- `api/app.py`
- `web/dist` build output excluded from source unless chosen
- `README.md`

Behavior:

- `ops web` serves `/api/*` plus React SPA.
- Browser opens `http://127.0.0.1:8000/`.

### Phase 5: Kylin / LoongArch Deployment Adaptation

Files likely added:

- `scripts/check_kylin_env.sh`
- `scripts/install_kylin.sh`
- `scripts/build_release.sh`
- `deploy/systemd/ops-agent.service`
- `deploy/README-kylin.md`
- optional `requirements-kylin.txt`

Deployment strategy:

1. Build frontend on dev machine.
2. Package Python source + built frontend + scripts.
3. Upload tarball to Kylin server.
4. Run env check.
5. Create venv, install dependencies.
6. Configure `.env`.
7. Install systemd service.
8. Start service and verify browser access.

Done evidence on Kylin:

```bash
ops agent --version
ops web --host 0.0.0.0 --port 8000
systemctl status ops-agent
curl http://127.0.0.1:8000/api/health
```

---

## 6. Dependency Plan

### Python

Add only when backend implementation starts:

```text
fastapi
uvicorn[standard]
```

Kylin caution:

- Avoid new Rust/C-heavy dependencies.
- Keep FastAPI/Pydantic compatibility under review because LoongArch may compile `pydantic-core`.
- If Kylin dependency build is painful, pin a compatible stack or use prebuilt/offline wheelhouse.

### Frontend

Default:

```text
React + TypeScript + Vite
```

Kylin server does not need Node if we upload built static files.

---

## 7. Validation Plan

### Local Windows/dev validation

- CLI parser tests.
- FastAPI route tests via `TestClient`.
- Frontend typecheck/build.
- Browser smoke: open Web Console and send a harmless message.

### Linux/Kylin validation

- `scripts/check_kylin_env.sh`
- Python import smoke.
- SQLite write smoke.
- System command availability: `df`, `du`, `ps`, `ss`, `journalctl`.
- `ops agent` REPL smoke.
- `ops web` health endpoint.
- Systemd service start/stop.

---

## 8. Risk Matrix

| Risk | Impact | Mitigation |
|---|---|---|
| AgentLoop tied to CLI input | Web cannot safely reuse REPL | Introduce AgentService facade; keep CLI compatibility |
| Blocking approval model | Web request may hang | MVP starts read-only/plan mode; later add pending approval store |
| LoongArch dependency builds | Deploy failure | Minimize dependencies, prebuild frontend, document wheelhouse path |
| Browser can trigger dangerous ops | Safety regression | Web backend must reuse PermissionManager and AuditLogger; no direct shell API |
| Frontend scope creep | Delayed delivery | MVP only chat/task/audit/approval placeholder |
| `ops agent` name conflict | Existing system may have `ops` command | Support `ops-agent` alias if needed |

---

## 9. Proposed Execution Order

Recommended order:

1. **Phase 1: CLI Entry** (`ops agent`) — smallest, immediately improves UX.
2. **Phase 2: FastAPI Backend Skeleton** — create B/S backend without frontend complexity.
3. **Phase 3: React Frontend MVP** — browser-visible demo.
4. **Phase 4: Serve frontend through FastAPI** — one-command local demo.
5. **Phase 5: Kylin deployment package** — upload/install/service scripts.
6. **Phase 6: Web approval + streaming polish** — after MVP works.

---

## 10. Checkpoint Before Execute

1. Files to change first:
   - `pyproject.toml` or equivalent packaging file
   - CLI wrapper module
   - `README.md`
   - CLI tests
2. Why first:
   - `ops agent` is low-risk and becomes the unified entry for REPL/MCP/Web.
3. Minimal implementation plan:
   - Add `ops` command with `agent`, `mcp`, `web` placeholders.
   - Wire `agent` to existing REPL and `mcp` to existing MCP path.
   - Keep `web` as a clear “not implemented yet” until Phase 2.
4. Explicit non-goals for Phase 1:
   - No React/FastAPI code yet.
   - No deployment scripts yet.
5. Validation:
   - CLI parser/unit test.
   - `python -m ... --help` or editable install smoke.

---

## 11. User Decision Needed

请确认是否按这个顺序执行：

1. 先实现 `ops agent` / `ops mcp` CLI 入口；
2. 再实现 FastAPI 后端；
3. 再实现 React 前端；
4. 最后做 Kylin 上传部署包。

如果你坚持先做浏览器 MVP，也可以把 Phase 2/3 提到 Phase 1 前面，但我不推荐：没有统一 CLI 启动入口，后面本地/服务器启动方式会更散。

---

## 12. Project Sync Candidates

如果本路线获批，应同步：

- `PROJECT_KNOWLEDGE.md`：新增 Web Console / Kylin deployment / CLI entry 的规划状态。
- `README.md`：CLI 入口从 `python main.py` 更新为 `ops agent`，保留兼容说明。
- `docs/` 或 `deploy/README-kylin.md`：长期部署说明。

---

## 13. Execute Log: Phase 1 OpsAgent Shell

User clarified the intended product shape: `ops agent` should enter a Claude Code style interactive shell. Natural language is the default input path; slash commands configure and inspect runtime capabilities inside the shell.

Implemented in Phase 1:

- Added `ops_agent_cli.py` as the thin outer CLI.
- Added `pyproject.toml` with console scripts:
  - `ops = ops_agent_cli:main`
  - `ops-agent = ops_agent_cli:main`
- Updated `core/agent_loop.py`:
  - slash command registry extracted to `_build_repl_commands()`.
  - added `/help`, `/tasks`, `/skills`, `/load-skill`, `/audit`, `/config`, `/web`, `/mcp`, `/exit`, `/quit`.
  - unknown `/command` now reports control-plane error instead of being sent to the LLM.
  - `exit`, `quit`, `/exit`, `/quit` all leave the shell.
- Updated `README.md` to recommend `ops agent` / `python ops_agent_cli.py agent` and document shell commands.
- Updated `PROJECT_KNOWLEDGE.md` quick reference entry to mark `ops agent` as preferred shell entry.

Validation:

```text
compile(core/agent_loop.py, ops_agent_cli.py) -> PASS
python ops_agent_cli.py --help -> PASS
python ops_agent_cli.py agent --help -> PASS
python ops_agent_cli.py web -> PASS placeholder message
_build_repl_commands required command inspection -> PASS
```

Not executed:

- Did not start `ops agent`, because that would enter an interactive LLM/API session.
- Did not implement FastAPI/React yet; `/web` is intentionally a Phase 2/3 placeholder.
- Did not implement managed in-shell MCP process lifecycle; `/mcp status` points to `ops mcp` / `python main.py --mcp`.

---

## 14. Review Verdict: Phase 1

| Axis | Verdict | Evidence |
|---|---|---|
| Requirement fit | PASS | Product shape now matches Claude Code style shell: one outer `ops agent`, slash commands inside. |
| Scope control | PASS | No FastAPI/React/deploy code added in Phase 1. |
| Code quality | PASS | Outer CLI is thin; shell command registry is centralized in `AgentLoop`. |
| Validation | PASS | Help, parser, placeholder, command registry, and syntax checks passed. |

Remaining work:

1. Phase 2: FastAPI backend skeleton.
2. Phase 3: React frontend MVP.
3. Phase 4: `/web start|stop|status` managed lifecycle.
4. Phase 5: Kylin upload/deploy package.


---

## 15. Execute Log: Phase 2 FastAPI Backend Skeleton

Implemented:

- Added the `api/` FastAPI control plane.
- Replaced the `ops web` placeholder with a real Uvicorn server.
- Added health, public config, session/message, task, and audit endpoints.
- Kept Web message execution disabled until approval handling is moved out of the CLI UI.
- Added focused API tests and public README startup instructions.

Frontend reference decision:

- Primary interaction reference: Open WebUI Computer for chat, tool activity, task state, and inline approval.
- Secondary operations reference: Cockpit for glanceable Linux host status, logs, services, and terminal density.
- OpsAgent will use a chat-first three-region layout: navigation, conversation/tool timeline, and contextual task/audit panel.

Validation:

```text
python -m pytest tests/test_web_api.py tests/test_task_state_activation.py -q -p no:cacheprovider -> 9 passed
python ops_agent_cli.py web --help -> PASS
GET /api/health -> 200
GET /docs -> 200
compile selected Python files -> PASS
git diff --check -> PASS
```

Remaining:

1. Phase 3 React frontend MVP.
2. Web-safe AgentService and pending approval state.
3. FastAPI static frontend serving.
4. Kylin/LoongArch release package and systemd deployment.
5. Resolve the Pydantic v2 LoongArch build risk before Phase 5.
