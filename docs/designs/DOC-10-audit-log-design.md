# DOC-10 审计日志设计

> 状态：设计完成，待实现  
> 对应需求：§5.4 推理链路溯源 — 完整记录「接收指令→感知环境→推理决策→安全校验→执行结果」的闭环日志

---

## 一、记录结构

每条记录 10 个字段：

| 字段 | 类型 | 说明 |
|------|------|------|
| `record_id` | UUIDv4 | 全局唯一 |
| `timestamp` | ISO8601 | 事件发生时间 |
| `source` | str | 写入模块标识：`core` / `perception` / `classifier` / `permission` / `broker` |
| `session_id` | UUIDv4 | 对话 session |
| `turn_id` | int | 第几轮 |
| `phase` | enum | `receive` / `perceive` / `reason` / `validate` / `snapshot` / `execute` |
| `outcome` | enum | `success` / `denied` / `error` |
| `initiator` | str | 发起操作的用户（`os.getuid()` → `pwd` 解析） |
| `prev_hash` | str | SHA-256 (上一条完整 JSON)，首条为 null |
| `detail` | dict | 事件内容，按 phase 不同结构 |

## 二、6 Phase 定义

| Phase | 触发时机 | source | detail 内容 |
|-------|---------|--------|------------|
| `receive` | 收到用户输入 | `core` | `user_input`, `mode` |
| `perceive` | 感知层采集完成 | `perception` | 工具名 + 采集数据摘要 |
| `reason` | LLM 推理完成、输出 tool_call | `core` | `model`, `thought`, `tool_call`, `cmd` |
| `validate` | L1/L2/L3 安全检查完成 | `classifier` | `pipeline`(L1/L2/L3), `risk`, `l3_model`, `l3_raw`, `needs_human` |
| `snapshot` | 高风险写操作执行前 | `broker` | `snapshot_id`, `snapshot_path`, `files`, `sha256` |
| `execute` | 命令执行完成 | `broker` | `tool`, `cmd`, `privilege`, `uid`, `exit_code`, `stdout_sha256`, `elapsed_ms` |

## 三、存储方案

```
~/.opsagent/audit/
└── <session-id>.jsonl       ← 追加写入，每行一条记录
```

- JSONL 追加写，不需要读取-修改-写入
- 每条记录独立包含 `prev_hash`，哈希链跨行校验
- 每 session 约 50 轮 × 4 条 × 600B ≈ 120KB
- 500MB 大约能存 4,000 次对话

## 四、安全特性

### 4.1 哈希链

```
prev_hash(N) = SHA-256(JCS(record(N-1)))   // JCS = RFC 8785 Canonical JSON

record_0: prev_hash = null
record_1: prev_hash = SHA-256(record_0)
record_2: prev_hash = SHA-256(record_1)
...
```

任何记录的修改都会破坏后续所有记录的 `prev_hash`，改动可检测。

### 4.2 写入原则

- 每条记录**先落盘**，再继续下一步操作
- 追加写（append mode），不缓冲
- `outcome=denied` 的拒绝事件同样记录（审计完整性）

## 五、示例

一次高危文件删除操作的完整链路：

```jsonl
{"record_id":"a1b2c3d4-0001","timestamp":"2026-04-28T15:00:18.000+08:00","source":"core","session_id":"sess-abc123","turn_id":2,"phase":"receive","outcome":"success","initiator":"huishuohuademao","prev_hash":"sha256:e5f6a7b8...","detail":{"user_input":"Windows.old是旧系统备份，帮我删掉，释放那12G空间","mode":"default"}}
{"record_id":"a1b2c3d4-0002","timestamp":"2026-04-28T15:00:27.000+08:00","source":"core","session_id":"sess-abc123","turn_id":2,"phase":"reason","outcome":"tool_call","initiator":"huishuohuademao","prev_hash":"sha256:f6a7b8c9...","detail":{"model":"deepseek-v4-pro","thought":"Windows.old是旧Windows安装文件，使用rm -rf删除","tool_call":"exec_bash","cmd":"rm -rf /mnt/c/Windows.old","elapsed_ms":9000}}
{"record_id":"a1b2c3d4-0003","timestamp":"2026-04-28T15:00:29.500+08:00","source":"classifier","session_id":"sess-abc123","turn_id":2,"phase":"validate","outcome":"escalated","initiator":"huishuohuademao","prev_hash":"sha256:a7b8c9d0...","detail":{"pipeline":"L1→L2→L3","l1_result":null,"l2_signal":"规则R010:高风险文件删除，risk=HIGH","l3_model":"deepseek-v4-flash","l3_raw":"{\"risk_level\":\"HIGH\"...}","risk":"HIGH","needs_human":true,"l3_elapsed_ms":2500}}
{"record_id":"a1b2c3d4-0004","timestamp":"2026-04-28T15:00:33.000+08:00","source":"broker","session_id":"sess-abc123","turn_id":2,"phase":"snapshot","outcome":"success","initiator":"huishuohuademao","prev_hash":"sha256:b8c9d0e1...","detail":{"snapshot_id":"snap-op-x1","snapshot_path":"~/.opsagent/snapshots/sess-abc123/snap-op-x1/","files":["/mnt/c/Windows.old"],"sha256":"e3b0c442...","elapsed_ms":1200}}
{"record_id":"a1b2c3d4-0005","timestamp":"2026-04-28T15:00:38.000+08:00","source":"broker","session_id":"sess-abc123","turn_id":2,"phase":"execute","outcome":"success","initiator":"huishuohuademao","prev_hash":"sha256:c9d0e1f2...","detail":{"tool":"exec_bash","cmd":"rm -rf /mnt/c/Windows.old","privilege":"ops-file","uid":9002,"exit_code":0,"stdout_sha256":"cf83e1...","elapsed_ms":3000}}
```

## 六、查询示例

```bash
# 某个 session 所有被 L3 审查的记录
grep '"phase":"validate"' sess-abc123.jsonl | jq 'select(.detail.pipeline | contains("L3"))'

# 所有被拒绝的操作
grep '"outcome":"denied"' *.jsonl | jq .

# 按模块筛选
grep '"source":"classifier"' sess-abc123.jsonl | jq .

# 哈希链完整性校验
python scripts/verify_audit_chain.py sess-abc123.jsonl

# 按 session 聚合统计
grep '"phase"' sess-abc123.jsonl | jq -s 'group_by(.phase) | map({phase: .[0].phase, count: length})'
```

## 七、未来扩展（砍掉的字段，需要时再加）

以下字段在设计中讨论过，但当前单 Agent 单人 CLI 场景下不需要。各自对应的功能模块落地后，在 `audit_logger.py` 的 `log()` 方法新增参数即可。

| 字段 | 何时启用 | 说明 |
|------|---------|------|
| `task_id` | 任务系统（task_manager）落地 | 跨轮次的任务 ID，trace 整个任务链路 |
| `agent_id` | 多 Agent 协作 | 谁写的这条记录（main / sub-disk-scanner） |
| `parent_agent_id` | 子 Agent 调度 | 谁派发的（delegation chain 回溯） |
| `trust_token` | SessionTrust 令牌系统 | 哪个令牌批准了这次操作 |
| `approver` | 多人审批 / 权限分级 | ASK 环节谁点的 yes（当前 = initiator） |
| `token_issuer` | 令牌签发系统 | 谁签发了 SessionTrust 令牌 |
| `parent_id` | JSONL 复杂查询性能优化 | 前一条 record_id（当前 prev_hash 已足） |

### 未来多 Agent 存储结构

```
~/.opsagent/audit/
├── main/
│   └── <session-id>.jsonl
├── subagents/
│   └── <agent-name>/
│       └── <task-id>.jsonl
└── cruises/
    └── <cruise-name>-<date>.jsonl
```

---

**参考标准**：[IETF Agent Audit Trail draft-sharif](https://datatracker.ietf.org/doc/html/draft-sharif-agent-audit-trail)  
**参考文章**：[What You Don't Log Will Hurt You - FireTail](https://securityboulevard.com/2025/08/what-you-dont-log-will-hurt-you-firetail-blog/)  
**对比项目**：Claude Code session-data、Coder AI Gateway、agent-zero、OpenClaw
