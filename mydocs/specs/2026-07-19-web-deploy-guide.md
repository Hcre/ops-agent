# Web 部署指南（feature/web-deploy）

> Branch: `feature/web-deploy`（从 master 拉出）
> Commits: `2ff1e4c` (M2 设置) + `85426ef` (M1 运维态势) + `a93212e` (web readonly agent base)
> 前端构建: 需在部署服务器上 `npm ci && npm run build`

---

## 1. 服务器前置条件

| 项 | 要求 |
|---|---|
| OS | Linux（Ubuntu 22.04+ / Kylin V11 / RHEL 8+） |
| Python | 3.11+ |
| Node.js | 18+（前端构建用） |
| 内存 | ≥ 1 GB |
| 端口 | 8000（默认，可改） |

## 2. 服务器上拉代码

```bash
cd /opt/ops-agent
git fetch origin
git checkout feature/web-deploy
git pull origin feature/web-deploy

# 看是否有未追踪的新提交
git log --oneline -5
# 应看到 2ff1e4c (M2 设置) + 85426ef (M1 运维态势) + a93212e (基线)
```

## 3. 装 Python 依赖

```bash
# 推荐 venv
python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip -i https://mirrors.aliyun.com/pypi/simple/
pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/
```

`requirements.txt` 当前包含：
- `openai>=1.30` (LLM 调用)
- `mcp>=1.0` (MCP server)
- `fastapi / uvicorn / pydantic / pyyaml / ...`

**注意**：这份 requirements.txt 走的是 openai SDK 路径（含 jiter Rust 依赖）。如果服务器是 LoongArch64 且编译失败，请切换到 `feature/loongarch-zero-rust-adoption` 分支（已 commit）。

## 4. 构建前端

```bash
# 仅 Linux
which node npm || sudo dnf install -y nodejs npm

# 构建
npm --prefix web ci
npm --prefix web run build

# 验证产物
ls web/dist/
# 应有 index.html + assets/
```

构建产物 `web/dist/` **不入 git**（在 .gitignore），每次部署必须重 build。

## 5. 配置环境

```bash
# .env 文件（gitignored）
cat > /opt/ops-agent/.env <<'EOF'
DEEPSEEK_API_KEY=sk-your-real-key
MODEL_PROFILE=deepseek-r1
OPS_WEB_AGENT_MODE=readonly
OPS_WEB_HOST=0.0.0.0
OPS_WEB_PORT=8000
# 可选：自定义模型 base_url
# OPSAGENT_BASE_URL=https://api.deepseek.com/v1
# OPSAGENT_MODEL_ID=deepseek-chat
EOF
chmod 600 /opt/ops-agent/.env
```

## 6. systemd 服务（推荐）

```bash
sudo tee /etc/systemd/system/ops-agent-web.service > /dev/null <<'EOF'
[Unit]
Description=OpsAgent Web Console
After=network.target

[Service]
Type=simple
User=opsagent
WorkingDirectory=/opt/ops-agent
EnvironmentFile=/opt/ops-agent/.env
ExecStart=/opt/ops-agent/.venv/bin/python -m uvicorn api.app:create_app --factory --host 0.0.0.0 --port 8000
Restart=on-failure
RestartSec=5
StandardOutput=append:/var/log/ops-agent/web.log
StandardError=append:/var/log/ops-agent/web.log

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now ops-agent-web
sudo systemctl status ops-agent-web
```

## 7. 验收命令

```bash
# 1. 健康检查
curl -s http://127.0.0.1:8000/api/health | head -c 200
# 预期：{"status":"ok","service":"ops-agent-web","version":"0.1.0",...}

# 2. 配置
curl -s http://127.0.0.1:8000/api/config | head -c 300

# 3. M1 运维态势
curl -s http://127.0.0.1:8000/api/operations/snapshot | head -c 400
# 应有 snapshot_id + sampled_at + host/cpu/memory/disks

# 4. M2 设置（GET only）
curl -s http://127.0.0.1:8000/api/settings | python -m json.tool
# 应有 model + storage + presets

# 5. MCP 状态（GET only）
curl -s http://127.0.0.1:8000/api/mcp/servers
# 应有 list（可能为空）

# 6. Web UI
curl -s -o /dev/null -w "/ → %{http_code}\n" http://127.0.0.1:8000/
curl -s -o /dev/null -w "/operations → %{http_code}\n" http://127.0.0.1:8000/operations
curl -s -o /dev/null -w "/settings → %{http_code}\n" http://127.0.0.1:8000/settings

# 7. 浏览器访问
# http://<server-ip>:8000/  → 完整 Web UI
```

## 8. 浏览器看什么

| 页面 | URL | 内容 |
|---|---|---|
| 会话 | `/` | 真实只读 Agent 对话（SSE） |
| 运维态势 | `/operations` | M1 Dashboard：主机/CPU/内存/磁盘/进程/网络/日志/服务 |
| 系统设置 | `/settings` | M2 设置页（只读）：模型连接、存储状态、MCP |

## 9. 故障排查

| 现象 | 排查 |
|---|---|
| `ModuleNotFoundError: openai` | venv 没激活：`source .venv/bin/activate` |
| 502 Bad Gateway | key 错或未设：`echo $DEEPSEEK_API_KEY` |
| /settings 返回 404 | 路由没注册；检查 `api/app.py` 是否含 `create_settings_router()` |
| /operations 返回 404 | 检查 `api/app.py` 是否含 `create_operations_router()` |
| 前端空白 | 没 build：`npm --prefix web run build` |
| SSE 断流 | 检查反向代理是否缓冲（要 `X-Accel-Buffering: no`） |

## 10. 已实现的 API 总览

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | /api/health | 健康检查 |
| GET | /api/config | 公开配置（脱敏） |
| GET | /api/operations/snapshot | M1 运维态势快照 |
| GET | /api/operations/capabilities | M1 capabilities |
| POST | /api/operations/snapshot/interpret | M1 AI 解读（需 admin token） |
| GET | /api/operations/interpretations/{id} | 读解读缓存 |
| **GET** | **/api/settings** | **M2 设置（只读，新增）** |
| **GET** | **/api/mcp/servers** | **M2 MCP 状态（只读，新增）** |
| POST | /api/sessions | 创建会话 |
| POST | /api/sessions/{id}/messages | 发消息 |
| GET | /api/sessions/{id}/events | SSE 事件流 |
| GET | /api/tasks | 任务列表 |
| GET | /api/audit | 审计日志 |

**未实现的 API**（后续 spec 批准后再加）：
- `POST /api/settings/model/test` — 连通性测试（需 admin token）
- `PUT /api/settings/model` — 保存设置（需 HMAC validation_id）

---

## 11. 与 master / loongarch-zero-rust 分支关系

```
master (a93212e)
└── feature/web-deploy (2ff1e4c + 85426ef + a93212e)
    ├── M1 Operations Dashboard ✅ 已实现 + 已验证（partner 本地）
    ├── M2 系统设置 ⏳ 部分实现（只读 + 存储层）
    └── 零 Rust 适配 ❌ 走 openai SDK；LoongArch 上需编译

master (a93212e)
└── feature/loongarch-zero-rust-adoption (51d4403 + a93212e)
    ├── 零 Rust 路径 ✅ 自写 httpx LLM client + pydantic v1 + 自建 MCP stdio
    ├── 3 个 skill 可执行化 ✅ disk-cleanup / log-analysis / process-management
    ├── Scenarios A/B/C ✅
    └── 一键部署脚本 ✅ install-loongarch.sh
```

---

**部署完毕即可在浏览器看到完整 Web UI。会话 + 运维态势 + 系统设置。**