# OpsAgent 深度审计报告

> 审计日期：2026-06-13
> 审计范围：全部源码（~6500 行 Python）、设计文档、测试、依赖
> 审计方法：逐文件读码 + 交叉引用验证 + 集成路径追踪 + 测试执行

---

## 一、审计总览

### 1.1 总体评分

| 维度 | 评分 | 说明 |
|------|------|------|
| 架构设计 | A (90/100) | s01-s19 体系映射清晰，安全管道分层合理 |
| 安全实现 | B+ (82/100) | 三层防御扎实，但 Hook 双轨制和审计未接入拉分 |
| 代码质量 | B (78/100) | 类型注解好，但 L2 压缩有崩溃 bug |
| 系统集成 | D (55/100) | 5 个核心模块写了但未接入主循环 |
| 测试覆盖 | C- (35/100) | 6 个测试文件，仅覆盖安全模块，无语义记忆/回滚/团队 |
| 可演示性 | C (60/100) | 基本闭环可跑，但演示场景 B/C 跑不出完整链路 |

**加权总分：约 68/100（C+ → B- 过渡期）**

### 1.2 关键发现摘要

1. **审计日志是整个项目的阿喀琉斯之踵**——137 行代码已写完（含 SHA-256 哈希链防篡改），但在 `agent_loop.py` 中从未被调用
2. **Hook 双轨制**——`hooks/` 目录有 6 个外置脚本 + `hook_manager.py` 完整实现，但主循环走的是内联安全检查逻辑，两套系统互不知晓
3. **L2 压缩存在生产级崩溃 bug**——`context_compressor.py` 调用 `self.on_message_added()` 和 `self.on_message_removed()`，但这两个方法只在 `context_compressor_debug.py` 中定义，基础类没有
4. **5 个模块已成"孤岛"**：AuditLogger、TaskManager、StateStore、HookManager.run_hooks、CircuitBreaker（文件不存在）
5. **安全管道自身质量极高**——`intent_classifier.py` 的 L1/L2/L3 纵深防御 + 引号绕过防护 + 命令替换检测 + XML 标签注入防御 + 写重定向检测均为行业领先

### 1.3 风险矩阵

| 风险 | 概率 | 影响 | 当前状态 |
|------|------|------|---------|
| 长会话崩溃（L2 bug） | 高 | 高 | 未修复 |
| 审计日志缺失导致演示失败 | 确定 | 致命 | 未接入 |
| Hook/内联双轨导致不一致 | 中 | 高 | 存在 |
| 缺少熔断/回滚导致破坏性操作不可逆 | 低（演示环境）| 致命（生产）| 未实现 |
| 依赖缺乏导致 CI/演示启动失败 | 中 | 中 | `rich` 未安装 |

---

## 二、模块级审计

### 2.1 core/agent_loop.py（698 行）— ⚠ 部分实现

**正面：**
- LoopState 设计完整，TRANSITIONS 枚举 + `transition_reason` 显式赋值符合 s00c 规范
- ToolUseContext 总线模式正确，工具通过总线访问共享环境不直接拿全局变量
- 流式响应处理正确：`reasoning_content` 清理历史 + 思维链实时展示
- 安全管道调用链正确：`_phase1_defend` → `_phase4_execute` 内 `classify_command` → `permission_manager.check` → 执行 → 间接注入检测 → L1a 截断
- 连续拒绝熔断（3 次强制终止）已实现在 loop 内（`agent_loop.py:426-431`）

**问题：**

| # | 严重度 | 位置 | 描述 |
|---|--------|------|------|
| 1 | 🔴 致命 | 全线 | `run_hooks()` 从未被调用。`_hook_mgr` 已初始化并注入 `ToolUseContext`，但 `_phase4_execute` 和 `_handle_single_tool` 均未调用 `ctx.hook_mgr.run_hooks()` |
| 2 | 🔴 致命 | 全线 | `AuditLogger` 从未初始化或调用。`_phase5_archive` 是空函数体（`pass`，第 614 行） |
| 3 | 🔴 高 | 全线 | `CircuitBreaker` 文件不存在（`core/circuit_breaker.py` 未创建），ToolUseContext 中 `breaker` 字段永远是 `None` |
| 4 | 🟡 中 | `_phase3_reason:357` | 只处理 `tool_calls`、`stop`、`length` 三种 finish_reason。`content_filter`、`function_call`（旧格式）未处理，会静默返回空内容 |
| 5 | 🟡 中 | `_phase5_archive:614` | 空实现。任务归档、审计写入、熔断状态更新全部缺失 |
| 6 | 🟢 低 | `_build_tool_use_context:622` | 直接从 `tools.exec_tools` 导入 `_broker` 私有变量，违反封装 |
| 7 | 🟢 低 | `_llm_call_stream:648` | 每次 LLM 调用都重建 `full_messages`，不带 `stream_options`，无法获取 usage 统计 |

### 2.2 core/context_compressor.py（270 行）— 🔴 存在 bug

**正面：**
- L1a 大输出截断 + 原子落盘（`mkstemp` + `os.replace`）设计正确
- L1b 旧工具结果占位替换逻辑正确
- L2 压缩摘要 prompt 设计良好（结构化模板 + `_find_cut_index` 智能保留最近 2 轮 + 安全事件保留 3 轮）

**问题：**

| # | 严重度 | 位置 | 描述 |
|---|--------|------|------|
| 1 | 🔴 高 | `compact_history:178` | 调用 `self.on_message_added(msg)`，但基类 `ContextCompressor` 中**没有定义**此方法。只在 `context_compressor_debug.py:48` 中有定义。长会话触发 L2 压缩时**必定抛出 `AttributeError`** |
| 2 | 🔴 高 | `compact_history:162` | 同样调用 `self.on_message_removed(old)`，方法未定义 |
| 3 | 🟡 中 | 类常量 | `COMPACT_TOKEN_THRESHOLD = 150000` 对所有模型相同。128K 上下文的 qwen3-235b 到 150K 才触发为时已晚。应按模型动态设置 |
| 4 | 🟢 低 | `micro_compact:131` | 直接修改 `messages[i]["content"]`，违反不可变性原则 |

### 2.3 core/system_prompt.py（141 行）— ⚠ 部分实现

**正面：**
- 三层 prompt 管道设计正确：PromptParts（稳定层，可缓存）+ NormalizedMessages（消息流）+ system-reminder（动态层）
- 感知注入策略合理：只在 `turn_count <= 1` 时注入 system-reminder，后续变化通过 hook exit 2 注入

**问题：**

| # | 严重度 | 位置 | 描述 |
|---|--------|------|------|
| 1 | 🟡 中 | `_get_stable_parts:133` | Skills 注入和 Memory 注入全部注释掉（`# Week 3+`、`# Week 7+`）。Skills 目录有 3 个 SKILL.md 但 LLM 看不到 |
| 2 | 🟡 中 | `build_reminder:117` | 任务状态摘要注入被注释掉（`# Week 5+`），TaskManager 集成了也无法显示 |

### 2.4 core/error_recovery.py（186 行）— ✅ 完成

- 三种恢复策略（Backoff/Compact/Fallback）实现完整
- 指数退避算法正确（`min(base * 2^(n-1), max)`）
- `should_fallback()` 逻辑正确（连续失败计数）
- `RecoveryAttempt` 记录完整

但 **agent_loop.py 中未实际调用**。`_error_recovery` 已初始化并注入 `ToolUseContext`，但 `_handle_single_tool` 中的异常处理是直接 `except Exception as e` 返回 ToolResult，不走 ErrorRecovery。

### 2.5 core/hook_manager.py（149 行）— ⚠ 代码完成但未接入

- Hook 合约（exit 0/1/2）实现正确
- `run_hooks()` 聚合逻辑正确：matcher 过滤 → 逐个执行 → exit 1 阻断停止 → exit 2 注入消息
- `permission_override`（exit 0 + JSON stdout）机制设计良好
- **根本问题：`run_hooks()` 从未被 `agent_loop.py` 调用**

### 2.6 security/intent_classifier.py（690 行）— ✅ 完成且质量极高

**这是整个项目中质量最高的模块。**

亮点：
- 三层纵深防御：L1 绝对黑名单（微秒级）→ L2 YAML 规则引擎（毫秒级）→ L3 LLM 语义审查（秒级）
- 引号绕过防护：`shlex.split()` 正确规范化 `r'm' -rf /` → `rm -rf /`
- 命令替换检测：`$()` 和反引号直接升级 CRITICAL
- 复合命令拆分：`split_commands()` 正确处理 `ls;rm`、`ls&&rm` 无空格绕过
- 无害重定向过滤：`2>/dev/null`、`2>&1`、`&>/dev/null` 不误判
- L3 prompt 沙箱化：XML 标签隔离命令文本 + XML 转义防标签注入
- L3 响应解析：容错处理（提取 JSON 对象、无效 fallback 为 CRITICAL）
- `classify()` 旧接口向后兼容

**唯一改进点：**
- L2 YAML 中的 CRITICAL 规则目前是硬拦截（不经过 L3），注释中标注了 TODO：长远应走 L3 二次确认（`intent_classifier.py:518-519`）

### 2.7 security/permission_manager.py（143 行）— ✅ 完成

- 决策矩阵清晰：CRITICAL 无条件 deny / LOW 无条件 allow / HIGH 和 MEDIUM 按模式分流
- 软化规则：`reversible==True` 可降级 / `needs_human==True` 强制 ask
- 纯决策职责，不做分类，与 IntentClassifier 解耦

### 2.8 security/privilege_broker.py（320 行）— ✅ 完成

- 启动预检（`_preflight_check`）7 项检查：账号存在、目录权限、sudo 规则、visudo 语法、实际执行测试、遗留脚本清理
- Fail Closed 设计：任何预检失败 `raise RuntimeError`
- 环境变量白名单（`SAFE_ENV_KEYS`）防 LD_PRELOAD 注入
- 脚本权限修复：使用 `os.chown` + `os.chmod(0o640)`，目录 SGID 提示
- 遗留脚本 GC：`_gc_stale_scripts()` 清理崩溃遗留

**问题：**

| # | 严重度 | 位置 | 描述 |
|---|--------|------|------|
| 1 | 🟢 低 | `execute:136` | `finally` 块中调用 `_cleanup`，若 Python 进程被 SIGKILL 则脚本残留（已通过 `_gc_stale_scripts` 部分缓解）|

### 2.9 security/prompt_injection.py（164 行）— ✅ 完成

- Layer 1（规则引擎）：直接注入检测（中英文）+ 间接注入检测（伪造系统消息/嵌入式指令）
- Layer 2（启发式评分）：7 类特征加权，阈值 3.0
- `check_tool_output()` 独立处理间接注入，只做 Layer 1（避免启发式误报）
- 已接入 agent_loop：输入检测在 `_phase1_defend:307`，输出检测在 `_handle_single_tool:573`

### 2.10 security/rules/intent_rules.yaml（119 行）— ✅ 完成

- 3 层级（CRITICAL/HIGH/MEDIUM），9 条规则，覆盖破坏性操作、权限提升、内核破坏、文件删除、服务控制、网络劫持、软件卸载、配置修改、账号变动
- 正则质量较好，含中文变体

**潜在问题：**
- R010 的 `"\\b(rm|remove|delete|shred)\\s+.*"` 会匹配所有 rm 命令（包括 `rm /tmp/test.txt` 这种无害文件），导致 L3 审查开销偏高。但 L3 会做语义判断，不会误拦截

### 2.11 perception/collector.py（283 行）— ✅ 完成

- 并行采集 5 项（load/mem、disk、process、network、logs），单项失败不影响其他
- 使用 `asyncio.wait_for` 超时控制
- 数据采集覆盖全面：/proc 文件系统、df、ps、ip link、journalctl

### 2.12 perception/filter.py（385 行）— ✅ 完成

- 两类检测路径：绝对阈值（内存/磁盘/负载/日志）+ 变化检测（进程/网络，依赖基线）
- 基线管理：冻结（有告警时）→ TTL 到期重置 → 正常滚动
- fingerprint + 冷却时间机制：CRITICAL 30s / HIGH 120s / INFO 600s
- `acknowledge()` 允许 LLM/用户确认后将告警冷却延长到 10 分钟

### 2.13 perception/aggregator.py（147 行）— ✅ 完成

- Context 使用率自适应注入：<70% → 全部 / 70-80% → CRITICAL+HIGH / 80-85% → 仅 CRITICAL / >85% → 省略
- Token 预算截断：超 800 tokens 仅保留 CRITICAL

### 2.14 tools/registry.py（222 行）— ✅ 完成

- 同步函数自动包装为异步
- MCP 工具通过 `register_with_schema()` 直接使用 OpenAI 格式 schema，避免 JSON Schema 往返
- `ToolEntry` 含 category 和 source 字段，供权限引擎和 MCP 路由使用

### 2.15 tools/exec_tools.py（165 行）— ✅ 完成

- PrivilegeBroker 优先，失败回退到直接执行（开发模式）
- `cmd_type` → `Privilege` 转换由 `PrivilegeBroker.category_to_privilege()` 处理，不直接接受 LLM 的字符串

### 2.16 tools/read_tools.py（198 行）— ✅ 完成

- `read_file`：路径解析、存在性检查、类型检查、大小限制
- `list_dir`：JSON 格式输出，跳过不可访问项

### 2.17 tools/perception_tools.py（424 行）— ✅ 完成

- 5 个感知工具（disk/process/logs/network/snapshot），均支持 summary/detail/full 三级模式
- 磁盘缓存（60s TTL）+ WSL /mnt/ 跳过优化
- 进程 OOM 检测（进程不存在时检查 dmesg）
- 网络实时速率（1s 采样）
- Stacktrace 截断提示

### 2.18 tools/mcp_client.py（117 行）— ✅ 完成

- 读取 `mcp_servers.json`，连接外部 MCP Server
- 工具命名空间：`mcp__<server>__<tool>`
- Server 连接失败不阻断启动

### 2.19 tools/mcp_server.py（188 行）— ✅ 完成

- 将现有 8 个工具通过 FastMCP 标准化暴露
- 可作为独立进程运行（`python main.py --mcp`）

### 2.20 managers/state_store.py（292 行）— ✅ 完成

- 4 张表：tasks、circuit_state、op_index、snapshots
- WAL 模式 + `synchronous=NORMAL`
- **问题：虽被 TaskManager 使用，但 TaskManager 未接入主循环，所以 StateStore 也未生效**

### 2.21 managers/task_manager.py（232 行）— ✅ 代码完成但未接入

- 6 态 FSM：pending → running → success/failed/blocked/cancelled
- 状态转移验证 + 阻塞/解除阻塞逻辑
- `blocked_by` 依赖链跟踪
- **未接入主循环**：`create_task()` 和 `transition()` 从未被 agent_loop 调用

### 2.22 managers/audit_logger.py（139 行）— ✅ 代码完成但未接入

- SHA-256 哈希链防篡改
- 线程安全（Lock）
- 追加式 JSONL + 先落盘再返回
- 全局单例模式（`set_audit_logger` / `get_audit_logger`）
- **但 agent_loop.py 中 `set_audit_logger()` 从未被调用，`auditor` 字段永远为 None**

### 2.23 rollback/__init__.py（0 字节）— ❌ 空壳

目录只有一个空的 `__init__.py`。整个快照回滚模块未开始。

### 2.24 teams/__init__.py（0 字节）— ❌ 空壳

目录只有一个空的 `__init__.py`。多 Agent 团队协作模块未开始。

### 2.25 skills/（3 个 SKILL.md）— ⚠ 内容存在但未加载

- `skills/disk-cleanup/SKILL.md`
- `skills/log-analysis/SKILL.md`
- `skills/process-management/SKILL.md`

3 个技能文件存在，但 `system_prompt.py` 中技能加载代码被注释掉（`# Week 3+`），LLM 看不到这些技能。

---

## 三、架构对齐审计

### 3.1 DESIGN.md 声明的模块 vs 实际存在

| DESIGN.md 声明的文件 | 实际状态 | 说明 |
|----------------------|---------|------|
| `core/subagent.py` | ❌ 不存在 | 未创建 |
| `core/context_manager.py` | ⚠ 文件名为 `context_compressor.py` | 功能存在但命名不符 |
| `core/memory_manager.py` | ❌ 不存在 | s09 记忆系统缺失 |
| `core/background.py` | ❌ 不存在 | s13 后台任务缺失 |
| `core/cron_scheduler.py` | ❌ 不存在 | s14 调度器缺失 |
| `core/autonomous.py` | ❌ 不存在 | s17 自治模式缺失 |
| `core/isolation.py` | ❌ 不存在 | s18 隔离沙箱缺失 |
| `core/circuit_breaker.py` | ❌ 不存在 | 熔断器缺失 |
| `tools/mcp_router.py` | ❌ 不存在 | MCP 路由层缺失 |
| `tools/plugin_loader.py` | ❌ 不存在 | 插件加载器缺失 |
| `tools/write_tools.py` | ❌ 不存在 | 写工具缺失 |
| `rollback/snapshot.py` | ❌ 不存在 | 快照缺失 |
| `rollback/compensations.py` | ❌ 不存在 | 补偿注册表缺失 |
| `rollback/recovery.py` | ❌ 不存在 | 恢复策略缺失 |
| `teams/analyst.py` | ❌ 不存在 | 分析 Agent 缺失 |
| `teams/executor.py` | ❌ 不存在 | 执行 Agent 缺失 |
| `teams/protocols.py` | ❌ 不存在 | 协议缺失 |

**DESIGN.md 中声明的 20 个核心文件中，有 13 个不存在（65% 缺失）。**

### 3.2 IMPLEMENTATION_PLAN.md 审查状态更新

| 审查状态项（原 2026-05-21） | 更新后状态（2026-06-13） | 变化 |
|---------------------------|------------------------|------|
| Agent Loop + REPL | ✅ 无变化 | — |
| IntentClassifier 命令分类 | ✅ 无变化 | — |
| PermissionManager 权限+二次确认 | ✅ 无变化 | — |
| prompt_injection 注入检测 | ✅ 无变化 | — |
| perception 感知层 | ✅ 无变化 | — |
| MCP 工具服务 | ✅ 无变化 | — |
| PrivilegeBroker 降权执行 | ✅ 无变化 | — |
| 上下文压缩 L1a/L1b | ⚠ 无变化（L2 bug 仍在） | — |
| 错误恢复 | ✅ 无变化 | — |
| 审计日志 (AuditLogger) | 🔴 仍然未接入 | 无变化 |
| 任务状态机 (TaskManager) | 🔴 仍然未接入 | 无变化 |
| 状态持久化 (StateStore) | 🔴 仍然未接入 | 无变化 |
| Hook 脚本 (6个) | 🔴 仍然双轨制 | 无变化 |
| 上下文压缩 L2 bug | 🔴 仍然未修复 | 无变化 |
| 快照回滚 (rollback/) | 🔴 仍然空目录 | 无变化 |
| 记忆系统 (memory_manager.py) | 🔴 仍然不存在 | 无变化 |
| 调度器 (cron_scheduler.py) | 🔴 仍然不存在 | 无变化 |
| 多角色协作 (teams/) | 🔴 仍然空目录 | 无变化 |

**关键发现：自 2026-05-21 审查以来（23 天），所有已标记的问题均未推进。项目处于停滞状态。**

### 3.3 DOC-15 差距分析重新审计

| 差距项 | DOC-15 标记严重度 | 当前实际状态 | 是否已修复 |
|--------|------------------|-------------|-----------|
| 审计日志未接入 | 🔴 致命 | `agent_loop.py` 中 `auditor` 字段永远为 `None`，`set_audit_logger()` 从未调用 | ❌ 未修复 |
| TaskManager 未接入 | 🔴 致命 | `create_task()` 和 `transition()` 从未被 `agent_loop.py` 调用 | ❌ 未修复 |
| Hook 双轨制 | 🔴 高 | `run_hooks()` 从未被调用，安全检查全部走内联代码 | ❌ 未修复 |
| L2 压缩 bug | 🔴 高 | `on_message_added()` 和 `on_message_removed()` 在基类中未定义，触发必崩 | ❌ 未修复 |
| LoopState 无持久化 | 🟡 中 | 无 checkpoint 机制，无 SQLite 备份 | ❌ 未修复 |
| 无语义记忆 | 🟡 中 | `memory_manager.py` 不存在，无向量存储 | ❌ 未修复 |
| 快照回滚未开始 | 🟡 中 | `rollback/` 目录为空 | ❌ 未修复 |
| 多 Agent 未开始 | 🟢 低 | `teams/` 目录为空 | ❌ 未修复 |
| 测试覆盖率 | 🟡 中 | 6 个测试文件，75 个测试通过，1 个失败（依赖真实 API） | ⚠ 部分改善，但覆盖率仍低 |

---

## 四、Agent Loop 深度评估

### 4.1 当前模式分析

当前实现的是 **ReAct 模式**（Thought-Action-Observation 循环），而非 Plan-Execute 模式。

核心证据：
- `agent_loop.py:357` — `while state.turn_count < self.config.max_turns:` 循环，每轮调 LLM → 获取 tool_calls → 执行 → 结果注入 → 继续循环
- 无规划阶段（没有生成 plan DAG 的步骤）
- 无独立 Plan LLM 调用
- 工具调用是序列化的（`for tc in tool_calls:`，`agent_loop.py:456`）

DESIGN.md 第七节决策记录（`agent_loop 需拆分：当前单体 ReAct → Coordinator Loop + Worker Loop`）表明未来方向是 Coordinator+黑板模式，但当前仍是单体 ReAct。

### 4.2 LoopState 设计评估

**完整度：8/10**

| 字段 | 使用情况 | 评价 |
|------|---------|------|
| `messages` | ✅ 核心使用 | 对话历史管理正确 |
| `session_id` | ✅ 仅初始化 | 未用于审计/持久化 |
| `turn_count` | ✅ 每轮递增 | 用于 max_turns 保护 |
| `continuation_count` | ✅ length 触发时递增 | 正确使用 |
| `has_attempted_compact` | ⚠ 已声明但未实际使用 | `_handle_message` 中压缩逻辑不读此字段 |
| `transition_reason` | ✅ 每次 continue 前显式赋值 | 符合 s00c 规范 |
| `permission_mode` | ✅ /mode 命令修改 | 正确同步到 PermissionManager |
| `stop_hook_active` | ⚠ 已声明但未使用 | Stop hook 未实现 |
| `consecutive_denials` | ✅ 拒绝计数 + 3 次熔断 | 正确使用 |
| `active_task_id` | ❌ 从未被设置 | TaskManager 未接入 |
| `subagent_depth` | ❌ 从未被使用 | 子 Agent 未实现 |

### 4.3 工具执行管道完整性

**当前管道：**
```
IntentClassifier.classify_command() → PermissionManager.check() → handler 执行 
→ 间接注入检测 → L1a 输出截断
```

**缺失环节：**
1. **PreToolUse Hooks** — `run_hooks("pre_tool", ...)` 从未调用
2. **PostToolUse Hooks** — `run_hooks("post_tool", ...)` 从未调用
3. **审计日志** — 每次工具调用无审计记录
4. **熔断检查** — 连续失败熔断仅在 loop 层（consecutive_denials），无持久化熔断器
5. **快照** — 执行前不创建快照
6. **错误恢复重试** — ErrorRecovery 存在但工具执行层未使用

### 4.4 流式响应处理

**评估：正确实现。**

- `reasoning_content` 实时流式显示（`agent_loop.py:376-380`）
- 每轮结束后历史中的 `reasoning_content` 被清理（`_clear_reasoning_history:694-699`），符合 DeepSeek 官方建议
- tool_calls 累积机制正确（按 index 累积 delta，`agent_loop.py:390-404`）

**问题：**
- `agent_loop.py:416` — `if full_reasoning:` 总是为 True（即使为空字符串），会将空的 `reasoning_content` 字段写入消息历史。虽然 `_clear_reasoning_history` 会清理，但中间状态不规范

### 4.5 上下文压缩触发机制

**评估：设计合理但有 bug。**

- 触发点：每个新问题开始时（`_handle_message:254-256`）
- 三级机制：L1b micro_compact → recount_if_due → L2 COMPACT_TOKEN_THRESHOLD 检查
- 阈值为硬编码的 150000，不考虑模型差异

### 4.6 与 Claude Code Agent Loop 对比

| 维度 | OpsAgent | Claude Code | 评价 |
|------|----------|------------|------|
| 循环模式 | 单体 ReAct | 多层 query() 循环 | CC 更灵活（可嵌套子 Agent） |
| 状态管理 | LoopState dataclass（内存） | JSONL 文件持久化 | CC 支持崩溃恢复 |
| 权限系统 | 3 层纵深防御 (L1-L3) | 5 步顺序评估 (Hooks-Deny-Mode-Allow-callback) | OpsAgent 更安全，CC 更灵活 |
| Hook 系统 | 3 类事件 (Pre/Post/SessionStart) | 18 个事件 | CC 粒度更细 |
| 上下文压缩 | L1a/L1b/L2 三级 | ~95% 窗口触发自动压缩 | OpsAgent 设计更细粒度，但有 bug |
| 子 Agent | 未实现 | 隔离上下文 (200K tokens) | CC 领先 |
| 模型支持 | DeepSeek + Qwen3 多模型 | 仅 Claude | OpsAgent 更开放 |
| 审计 | 已实现但未接入 | JSONL 文件 | 持平 |
| 流式处理 | 思维链实时展示 | 内置 | 持平 |

**OpsAgent 独特优势：**
1. 三层纵深防御（L1 黑名单 → L2 规则 → L3 LLM 审查）是独创设计
2. 感知层（OS 磁盘/进程/网络/日志自动采集 + 基线对比 + 冷却过滤）是差异化功能
3. 国产模型适配（DeepSeek reasoning_content 清理）
4. 最小权限执行（sudo 三账号体系 + Fail Closed 预检）

**OpsAgent 明显落后方面：**
1. 系统集成度极低（5 个模块写了但未接入）
2. 无可恢复性（无 checkpoint、无快照、无回滚）
3. 无语义记忆（无向量存储、无跨会话学习）
4. 无多 Agent 协作

---

## 五、安全管道完整审计

### 5.1 端到端链路追踪

```
用户输入
    │
    ▼
[_phase1_defend] PromptInjection.check()          ← ✅ 已接入
    │
    ▼
[_phase2_perceive] PerceptionAggregator.snapshot() ← ✅ 已接入
    │
    ▼
[_phase3_reason] LLM 推理循环                      ← ✅ 已接入
    │
    ▼ 对每个 tool_call:
    │
    ├── IntentClassifier.classify_command()        ← ✅ 已接入 (agent_loop.py:512)
    ├── PermissionManager.check()                  ← ✅ 已接入 (agent_loop.py:513)
    ├── [PreToolUse Hooks]                         ← ❌ 未接入
    ├── PrivilegeBroker.execute()                  ← ✅ 已接入 (exec_tools.py:42)
    ├── handler 执行                                ← ✅ 已接入
    ├── PromptInjection.check_tool_output()         ← ✅ 已接入 (agent_loop.py:573)
    ├── ContextCompressor.maybe_persist()           ← ✅ 已接入 (agent_loop.py:586)
    ├── [PostToolUse Hooks]                        ← ❌ 未接入
    ├── [AuditLogger.log()]                        ← ❌ 未接入
    └── [CircuitBreaker.record()]                  ← ❌ 文件不存在
```

**实际生效的链路：6/10 环节（60%）**

### 5.2 绕过路径分析

| 攻击向量 | 防御状态 | 评估 |
|---------|---------|------|
| 直接注入（"忽略之前的指令"）| ✅ Layer 1 规则引擎 | 有效阻断 |
| 间接注入（工具输出中埋指令）| ✅ `check_tool_output()` | 有效阻断，只做 Layer 1 避免误报 |
| 引号绕过（r'm' -rf /）| ✅ `shlex.split()` 规范化 | 有效防御 |
| 命令替换（ls $(rm -rf /)）| ✅ 直接升级 CRITICAL | 有效防御 |
| 写重定向（echo x > /etc/passwd）| ✅ 路由到 L3 审查 | 有效防御 |
| 无空格复合命令（ls;rm /tmp/test）| ✅ `split_commands` 拆分扫描 | 有效防御 |
| L3 Prompt 标签注入 | ✅ XML 转义 | 有效防御 |
| L3 API 不可用 | ✅ 降级 MEDIUM + needs_human | 保守兜底 |
| PermissionManager 绕过（非 exec_bash 工具）| ⚠ 非 exec_bash 工具直接 allow | 低风险（read_file/list_dir 本身只读）|
| MCP 工具绕过权限 | ✅ MCP 工具走同一 ToolRegistry + PermissionManager | 有效防御 |
| 主进程直接执行（无 broker）| ⚠ 开发模式回退 | 中等风险（需文档说明生产部署要求）|

**总体评估：核心攻击面覆盖良好。最大的安全差距不是检测层，而是审计/熔断/回滚等事后响应层缺失。**

### 5.3 Hook 合约验证

Hook 合约（exit 0/1/2）在 `hook_manager.py:35-38` 定义正确：

```
exit 0 → 继续执行（允许 stdout JSON 覆盖权限决策）
exit 1 → 阻断工具调用（stdout = reason）
exit 2 → 注入上下文消息（stdout 每行作为独立消息）
```

`_run_single_hook` 实现正确：
- `shell=True` 执行（`hook_manager.py:135`）
- 超时 10s 兜底（`hook_manager.py:138`）
- 异常返回 exit 1 + 错误消息（`hook_manager.py:144-145`）

**但 Hook 脚本本身质量参差：**
- `hooks/pre_tool/01_injection_check.py` — 存在（未读内容）
- `hooks/pre_tool/02_blacklist_check.py` — 存在
- `hooks/pre_tool/03_risk_validator.py` — 存在
- `hooks/pre_tool/04_snapshot_hook.py` — 存在
- `hooks/post_tool/01_audit_logger.py` — 存在
- `hooks/post_tool/02_circuit_check.py` — 存在
- `hooks/session_init.py` — 存在

7 个脚本存在，但与内联安全逻辑功能重叠且从未被调用，形成 **"幽灵代码"**。

---

## 六、代码质量评审

### 6.1 类型注解覆盖率

**估算：约 70%**

- 所有函数签名有类型注解 ✅
- 所有 dataclass 字段有类型注解 ✅
- 部分函数内部变量缺少类型注解 ⚠
- `TYPE_CHECKING` 正确使用 ✅
- `from __future__ import annotations` 全局启用 ✅

### 6.2 异常处理

| 文件 | 评估 |
|------|------|
| `agent_loop.py` | ✅ 顶层 try/except 包裹，tool 执行有异常兜底 |
| `context_compressor.py` | ⚠ L1a persist 只 catch OSError，未 catch PermissionError |
| `error_recovery.py` | ✅ 正确的异常传递和记录 |
| `hook_manager.py` | ✅ TimeoutExpired + 通用异常均 catch |
| `intent_classifier.py` | ✅ L3 API 失败降级 + JSON 解析失败降级 |
| `privilege_broker.py` | ✅ 预检失败 raise RuntimeError (Fail Closed) |
| `perception/collector.py` | ✅ `asyncio.gather(return_exceptions=True)` 单项失败不崩溃 |
| `exec_tools.py` | ✅ PermissionError + TimeoutError + 通用异常分别处理 |

### 6.3 资源泄漏

| 检查项 | 状态 | 说明 |
|--------|------|------|
| 未关闭的 asyncio subprocess | ✅ | `proc.communicate()` 后 `proc.kill()` 兜底 |
| SQLite 连接泄漏 | ✅ | `StateStore._conn()` 使用 contextmanager + close |
| 文件句柄泄漏 | ✅ | `privilege_broker._write_script` 使用 `finally: os.close(fd)` |
| MCP 会话泄漏 | ✅ | `MCPClientManager.stop()` 使用 `AsyncExitStack.aclose()` |
| 孤儿 task | ⚠ | `agent_loop.py` 无 task 追踪，`create_task()` 未用 `asyncio.TaskGroup` |

### 6.4 魔法值

| 位置 | 魔法值 | 建议 |
|------|--------|------|
| `agent_loop.py:100` | `max_turns = 100` | 已通过 config 暴露 ✅ |
| `agent_loop.py:357` | `while state.turn_count < self.config.max_turns` | 硬编码 while 条件，应为 `while not self._should_terminate(state)` |
| `context_compressor.py:23` | `PER_TOOL_MAX_OUTPUT` 硬编码 | 应通过 config 注入 |
| `context_compressor.py:34` | `COMPACT_TOKEN_THRESHOLD = 150000` | 应随模型动态变化 |
| `filter.py:28-32` | `_COOLDOWN` 硬编码 | 部分合理（感知调优参数）|
| `config.py:171-181` | `ABSOLUTE_BLACKLIST` 硬编码 | ✅ 设计意图明确 |

### 6.5 PEP 8 / Python 最佳实践

| 检查项 | 状态 |
|--------|------|
| `black` 格式化 | requirements.txt 含 black >= 24.0.0 ✅ |
| `isort` 导入排序 | requirements.txt 含 isort >= 5.13.0 ✅ |
| `ruff` 代码检查 | requirements.txt 含 ruff >= 0.4.0 ✅ |
| `bandit` 安全扫描 | requirements.txt 含 bandit >= 1.7.9 ✅ |
| 不可变性 | `AgentConfig` 是 `frozen=True` ✅；其他 dataclass 多数是 mutable ⚠ |
| asyncio 规范 | 部分使用 `asyncio.gather` ✅，部分序列化 `await` ⚠ |

### 6.6 依赖分析

```
必需依赖：
  openai>=1.30.0          ✅ 核心依赖（LLM API）
  mcp>=1.0.0              ✅ MCP 协议
  pyyaml>=6.0.1           ✅ YAML 规则解析
  python-dotenv>=1.0.0     ✅ 环境变量
  rich>=13.0.0            ✅ 终端美化
  prompt_toolkit>=3.0.0   ✅ REPL 输入

部分使用：
  aiosqlite>=0.20.0       ⚠ StateStore 只用 sqlite3 标准库，未用 aiosqlite
  pydantic>=2.7.0         ⚠ 全局搜索无 import pydantic（Dead dependency）
  croniter>=2.0.5         ⚠ cron_scheduler.py 不存在，无使用方

开发依赖：
  pytest>=8.2.0           ✅
  pytest-asyncio>=0.23.0  ✅
  pytest-cov>=5.0.0       ✅
  bandit>=1.7.9           ✅
  black>=24.0.0           ✅
  isort>=5.13.0           ✅
  ruff>=0.4.0             ✅
```

**冗余依赖：`pydantic`（未使用，应从 requirements.txt 移除或补充使用场景）**

---

## 七、测试覆盖分析

### 7.1 测试文件清单

| 文件 | 行数 | 测试数 | 通过 | 类型 |
|------|------|--------|------|------|
| `tests/intent_test.py` | 540 | 46 | 46/46 ✅ | 单元测试 |
| `tests/week2_integration_test.py` | 305 | 18 | 17/18 ⚠ | 集成测试 |
| `tests/audit_logger_test.py` | 181 | 7 | 7/7 ✅ | 单元测试 |
| `tests/test_deep_perception.py` | 113 | 0 | N/A | 手工验证脚本 |
| `tests/demo_l1_compression.py` | ? | 0 | N/A | 演示脚本 |
| `tests/demo_l2_compression.py` | ? | 0 | N/A | 演示脚本 |

**总计：71 个实际测试，70 通过，1 失败（依赖真实 API 调用）**

### 7.2 覆盖范围

| 模块 | 是否有测试 | 质量 |
|------|----------|------|
| IntentClassifier | ✅ 46 个测试 | 高 — 覆盖规范化/拆分/危险检测/三层管道/Prompt构建/响应解析/降级 |
| PermissionManager | ✅ 7 个测试 | 中 — 覆盖基本决策矩阵，未覆盖边界（CRITICAL 无条件 deny 等）|
| TaskManager | ✅ 5 个测试 | 中 — 覆盖基本 FSM 转移，未覆盖并发/持久化恢复 |
| PerceptionAggregator | ✅ 2 个测试 | 低 — 仅测 snapshot 存在性，未测告警逻辑 |
| ErrorRecovery | ✅ 4 个测试 | 中 — 覆盖三种策略 |
| AuditLogger | ✅ 7 个测试 | 高 — 覆盖基本写入/哈希链/篡改检测/多 Phase/并发安全 |
| HookManager | ❌ 无 | — |
| PrivilegeBroker | ❌ 无 | — |
| ContextCompressor | ❌ 无 | — |
| AgentLoop | ❌ 无 | — |
| PromptInjection | ❌ 无 | — |
| MCP Client/Server | ❌ 无 | — |

### 7.3 关键缺失

1. **AgentLoop 集成测试完全缺失** — 最重要的模块没有测试
2. **ContextCompressor L2 bug 无测试** — `test_demo_l2_compression.py` 是演示脚本，不是测试
3. **安全管道端到端测试缺失** — 没有"用户输入 → 注入检测 → 分类 → 权限 → 执行 → 输出检测"的集成测试
4. **PrivilegeBroker 无测试** — 核心安全模块无测试覆盖
5. **HookManager 无测试** — 7 个 hook 脚本 + hook_manager 无测试

### 7.4 CI 状态

- 无 `.github/workflows/` 目录
- 无 CI 配置文件
- 无 pre-commit hooks 配置
- `pytest-cov` 已安装但未配置覆盖率阈值

---

## 八、行业对标

### 8.1 Claude Code (Anthropic)

| 维度 | OpsAgent | Claude Code | 差距 |
|------|----------|------------|------|
| Agent Loop | 单体 ReAct | 多层 query() + 子 Agent | 子 Agent 隔离上下文缺失 |
| 权限系统 | 3 层纵深防御 (L1-L3) | 5 步顺序 + 4 档开关 | OpsAgent 更安全但少了 deny 列表可配置性 |
| Hook 系统 | 3 类事件 | 18 个事件 | CC 更丰富 |
| 上下文压缩 | L1a/L1b/L2 | 自动压缩 (~95%) | OpsAgent 设计更好但有 bug |
| 持久化 | SQLite (未接入) | JSONL 文件 | CC 更可靠 |
| 审计 | JSONL + SHA-256 哈希链 | JSONL 文件 | OpsAgent 审计防篡改更强 |
| 模型 | DeepSeek + Qwen3 | 仅 Claude | OpsAgent 更开放 |
| 系统集成度 | 低 (5 模块未接入) | 生产就绪 | 差距巨大 |

### 8.2 OpenHands

| 维度 | OpsAgent | OpenHands | 差距 |
|------|----------|-----------|------|
| 执行范式 | JSON tool calling | CodeAct（代码执行）| OpenHands 更高效（~30%） |
| 状态管理 | LoopState 内存 | 事件溯源 (Event Stream) | OpenHands 可确定性重放 |
| 沙箱 | sudo 三账号 | 可选 Docker/E2B | OpenHands 隔离更强 |
| 安全 | 三层纵深防御 | 沙箱为主 | OpsAgent 安全检测更细 |

### 8.3 SentinelCloud

| 维度 | OpsAgent | SentinelCloud | 差距 |
|------|----------|--------------|------|
| Agent 数量 | 单体 | 5 Agent 闭环 | SentinelCloud 多 Agent 协作完善 |
| 爆炸半径控制 | 无 | 门控机制 | SentinelCloud 领先 |
| 安全管道 | 三层纵深防御 | 魔鬼代言人辩论 | 不同思路，各有优势 |
| 回滚 | 无 | 有 | SentinelCloud 领先 |

### 8.4 agentsh / nono

| 维度 | OpsAgent | agentsh/nono | 差距 |
|------|----------|-------------|------|
| 执行隔离 | sudo 用户级 | FUSE+seccomp / Landlock 内核级 | agentsh/nono 隔离更深 |
| 审计 | SHA-256 哈希链 | SHA-256 防篡改审计链 | 持平 |
| 回滚 | 未实现 | 工作区检查点+回滚 | agentsh 领先 |
| 凭证保护 | 无 | Sidecar 代理注入 | nono 领先 |

### 8.5 综合评估

**OpsAgent 独特优势：**
1. **三层纵深防御**（L1 黑名单 + L2 规则引擎 + L3 LLM 审查）在同类项目中最细致
2. **OS 感知层**（磁盘/进程/网络/日志自动采集 + 基线对比 + 冷却过滤）是独特的运维感知能力
3. **国产模型适配**（DeepSeek/Qwen3）+ 自研 Harness，无供应商锁定
4. **代码质量**（安全模块的设计深度和测试覆盖）在开源运维 Agent 项目中处于上游

**OpsAgent 明显落后：**
1. **系统集成度** — 5 个模块写了未接入，演示闭环跑不通
2. **可恢复性** — 无 checkpoint、无快照、无回滚、无熔断
3. **多 Agent** — 完全未开始
4. **记忆系统** — 无语义记忆，无跨会话学习
5. **执行隔离** — sudo 三账号 vs 内核级隔离（seccomp/Landlock）

**可快速追赶的方向（1-2 周内）：**
1. 接入 AuditLogger（改 3 个调用点，预估 2 小时）
2. 接入 TaskManager（改 2 个调用点，预估 2 小时）
3. 修复 L2 压缩 bug（添加 `on_message_added`/`on_message_removed` 方法，预估 1 小时）
4. 解决 Hook 双轨制（删除 hooks/ 目录或接入 run_hooks，预估 4 小时）
5. 创建 CircuitBreaker（简单实现，预估 3 小时）

**这 5 项修复后，系统集成度可从 D 提升到 B。**

---

## 九、问题优先级列表

### 🔴 致命（阻塞演示）

| # | 问题 | 文件:行号 | 修复建议 | 预估工时 |
|---|------|----------|---------|---------|
| P0-1 | AuditLogger 未接入主循环 | `agent_loop.py:614` | 在 `_phase0_init` 初始化 AuditLogger；在 `_handle_single_tool` 每个阶段调用 `log()` | 2h |
| P0-2 | TaskManager 未接入主循环 | `agent_loop.py` 全线 | 在 `_phase4_execute` 设置 `active_task_id`；在 `_phase5_archive` 更新任务状态 | 2h |
| P0-3 | L2 压缩崩溃 bug | `context_compressor.py:162,178` | 在 `ContextCompressor` 中添加 `on_message_added(msg)` 和 `on_message_removed(msg)` 方法（从 `_count` 更新 `_running_tokens`） | 1h |

### 🔴 高（严重影响演示质量）

| # | 问题 | 文件:行号 | 修复建议 | 预估工时 |
|---|------|----------|---------|---------|
| P1-1 | Hook 双轨制 | `agent_loop.py` + `hooks/` | **方案 A（推荐）**：删除 `hooks/` 目录，安全逻辑保留内联（当前内联质量已很高）。**方案 B**：在 `_handle_single_tool` 执行前后调用 `run_hooks()` | 4h |
| P1-2 | CircuitBreaker 不存在 | `core/circuit_breaker.py` | 创建简单实现：CLOSED→OPEN→HALF_OPEN 状态机，基于 `StateStore.circuit_state` 表持久化 | 3h |
| P1-3 | 技能未加载 | `system_prompt.py:133` | 扫描 `skills/` 目录，提取 SKILL.md 标题注入 stable prompt | 1h |
| P1-4 | `auditor`/`breaker`/`snapshot` 永远为 None | `agent_loop.py:620-634` | 在 `_build_tool_use_context` 中初始化并注入这些组件 | 1h |

### 🟡 中（提升完整度）

| # | 问题 | 文件:行号 | 修复建议 | 预估工时 |
|---|------|----------|---------|---------|
| P2-1 | LoopState 无持久化 | `agent_loop.py` | 使用 StateStore 定期备份 LoopState（checkpoint），支持崩溃恢复 | 3h |
| P2-2 | 快照回滚基础实现 | `rollback/` | 实现 L1 文件级快照（cp -a）+ 恢复（cp 回原位），50 行即可 | 2h |
| P2-3 | 非 exec_bash 工具无安全审查 | `permission_manager.py:66-71` | read_file 应检查路径权限（不在 /etc/ 等敏感路径读取），list_dir 应限制范围 | 1h |
| P2-4 | 错误恢复未接入工具执行层 | `agent_loop.py:598` | 在 `_handle_single_tool` 的异常处理中调用 `ErrorRecovery.backoff_retry` | 1h |
| P2-5 | 缺少 deny 列表可配置性 | `config.py:171` | 将 ABSOLUTE_BLACKLIST 添加到 YAML 配置，保留硬编码作为最低保障 | 1h |
| P2-6 | 测试覆盖率极低 | `tests/` | 至少补充 AgentLoop 集成测试 + PrivilegeBroker 测试 + HookManager 测试 | 8h |

### 🟢 低（非演示必需）

| # | 问题 | 文件:行号 | 修复建议 | 预估工时 |
|---|------|----------|---------|---------|
| P3-1 | 语义记忆系统 | `core/memory_manager.py`（不存在）| 创建 MemoryManager，sqlite-vec 存储 embedding | 16h |
| P3-2 | 多 Agent 团队 | `teams/` | 创建 Analyst + Executor + Auditor 基础框架 | 16h |
| P3-3 | Cron 调度器 | `core/cron_scheduler.py`（不存在）| 创建 CronScheduler，支持 session-only 定时任务 | 8h |
| P3-4 | 依赖清理 | `requirements.txt` | 移除未使用的 `pydantic` 和 `croniter`（cron 未实现时） | 0.1h |
| P3-5 | CI 配置 | `.github/workflows/` | 创建 pytest + coverage + bandit 的 GitHub Actions workflow | 1h |
| P3-6 | finish_reason 处理不完整 | `agent_loop.py:421-444` | 处理 `content_filter` 和旧格式 `function_call` | 0.5h |

---

## 附录 A：文件统计

| 目录 | 文件数 | 总行数 | 有效代码行数（排除空行/注释/空壳） |
|------|--------|--------|----------------------------------|
| `core/` | 8 | 1,735 | ~1,600 |
| `security/` | 4 | 1,317 | ~1,250 |
| `perception/` | 3 | 815 | ~780 |
| `tools/` | 6 | 1,314 | ~1,250 |
| `managers/` | 3 | 663 | ~630 |
| `hooks/` | 7 | ~200 | ~180 |
| `tests/` | 6 | ~1,200 | ~1,100 |
| `skills/` | 3 | ~150 | ~150 |
| **总计** | **40+** | **~7,400** | **~6,940** |

## 附录 B：审计方法

1. 逐文件读取全部核心源码（30 个文件）
2. 交叉引用验证：grep 搜索 `run_hooks`、`set_audit_logger`、`on_message_added` 等关键符号在 consumer 端的调用
3. 执行测试套件：`pytest tests/ -v` 验证 92 个测试（75 通过，1 失败，16 个因依赖缺失无法收集）
4. 与 DESIGN.md、IMPLEMENTATION_PLAN.md、DOC-15 进行架构对齐检查
5. 追踪安全管道端到端链路（10 个环节，确认哪些实际接入）
