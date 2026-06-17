# DOC-12 上下文压缩方案

> 参考：Claude Code Compaction 三层策略 | learn-claude-code s06  
> 状态：设计完成，待实现

---

## 一、现状分析

### 1.1 当前上下文清理

只有一处：`_clear_reasoning_history()` 清掉所有消息的 `reasoning_content`。

### 1.2 已定义但未激活的配置

| 配置项 | 值 | 状态 |
|--------|-----|------|
| `context_large_output_threshold` | 10000 chars | 定义了，没用 |
| `context_micro_compact_threshold` | 0.7 | 定义了，没用 |
| `LoopState.has_attempted_compact` | False | 定义了，没用 |
| `self._context_limit` | 从 profile 读 | 存了，没检查 |

### 1.3 膨胀来源

| 来源 | 大小 | 频率 | 处理 |
|------|------|------|------|
| 工具输出（du、ps、journalctl）| 5-50KB/条 | 每对话 1-5 次 | **无** |
| reasoning_content | 1-5KB/轮 | 每轮 1 次 | 每对话清 ✓ |
| assistant 文本 | 0.5-2KB/轮 | 每轮 1 次 | 无 |

**核心问题**：工具输出堆积。`du -sh /*` 输出 20KB+，5 个对话就是 100KB。

---

## 二、OpsAgent 特殊约束

1. **工具输出是最大膨胀源**（不是代码分析），运维命令输出天然大
2. **感知层数据每对话在变**（磁盘、内存），压缩后必须重新注入
3. **安全管线在 messages 之外**（审计日志是 JSONL、权限决策在内存），压缩不破坏审计链
4. **DeepSeek 1M 窗口**，压缩目的不是防溢出，是保持注意力聚焦

---

## 三、模块职责边界

压缩模块只做一件事：**把长上下文变短之后模型还能继续干活**。

不做的：
- **不识别任务边界** — 这是主 LLM 的事。压缩器比主模型弱，不应该替它做语义判断
- **不划分旧任务新任务** — 摘要交给主 LLM，主 LLM 自己判断「现在在哪个任务里」
- **不替代审计日志** — 压缩删掉的内容在 JSONL 里不受影响

---

## 四、压缩设计（3 层）

### L1a：大输出截断（纯本地）

```
触发: 工具输出 > 按工具声明的阈值
阈值: exec_bash=3000, get_logs=2000, get_disk_detail=1000, read_file=5000
方式: 按行截断（保留前 50 行），不按字符——不会把一行切两半
存储: .task_outputs/<session>/<op_id>.txt（原子写: .tmp → rename）
标记: <persisted-output> 完整路径 + 前 50 行预览 + 总行数/字符数
       LLM 先看到预览标记，不够时 cat 完整文件
防循环: cat .task_outputs/* → _is_readback 检测 → 跳过落盘，原文返回
```

### L1b：旧工具结果替换（纯本地，仿 Claude Code MicroCompact）

```
触发: _handle_message 入口（每次用户新问题，不是每 LLM turn）
规则: 保留最近 5 条 tool 结果完整，其余替换为 [旧工具结果已压缩]
      无内容分类（不像初版区分纯数据/元数据）——规则只有一条
```

### L2：滚动增量摘要（调 LLM，qwen3-8b）

```
触发: _running_tokens > 40000（固定阈值，不依赖窗口大小）
      _handle_message 入口，L1 之后，LLM 推理之前
模型: qwen3-8b（便宜，不影响主 LLM 预算）

模式: 滚动增量——只压上次压缩至今的新增消息
      compact_N: 前次摘要 + LLM(上次压缩至今的新增)
      不复压旧历史，一次 API 调用

保留: 2 轮完整对话（以 role=user 为边界）
      加固: 如果这 2 轮有 HIGH/CRITICAL → 多保留 1 轮

重建: [system_reminder] + [摘要] + [保留的 2 轮对话]
重注: 感知快照
```

---

## 五、结构化摘要模板

```markdown
- **已完成**: [关键动作]
- **进行中**: [被压缩中断时的未完成任务状态，无则填「无」]
- **已操作文件/路径**: [列表]
- **关键发现**: [PID/错误信息/版本号，无则填「无」]
- **安全事件**: [L3审查结果/用户确认/拒绝记录]

完整历史归档: .memory/summaries/compact_N.md
```

强约束：**禁止虚构，缺失项填「无」**。不截断消息内容（保留 2 轮后摘要消息量可控）。

无「下一步」——压缩器不指挥主 LLM 做什么。

---

## 六、用户回顾历史：分层检索 + 归档

```
用户问 "nginx 那次改了什么参数"

L1: .memory/session_digest.md（永远 ≤1 页）
  → 快速定位压缩编号（1 次 read_file）
L2: .memory/summaries/compact_N.md（完整结构化摘要）
  → 查看具体操作和文件路径（1 次 read_file）
L3: .audit/<session>.jsonl（原始审计日志）
  → grep execute phase → 精确命令（1 次 exec_bash grep）

不需要压缩模块标记"锚点"——主 LLM 凭摘要自己判断。

---

## 七、性能优化

- **Token 增量计数**：不重算全部 messages，O(1) 读写 `_running_tokens`
- **Hook 解耦**：agent_loop 通过 `HookManager.emit("message.*")` 发信号，压缩器注册回调
- **L1a 序判**：输出在 `append` 之前判断大小，超大不进 messages

---

## 八、具体改动

### 改动文件（4 个）

| 文件 | 操作 | 内容 |
|------|------|------|
| `core/context_compressor.py` | 重写 | L1a + L1b + L2 滚动增量 + 增量计数 |
| `core/hook_manager.py` | 修改 | 新增 `on(event, cb)` + `emit(event, **data)` |
| `core/agent_loop.py` | 修改 | 5 处：初始化 Hook、emit 信号、L1b 入口、L2 触发、`/compact` |
| `core/system_prompt.py` | 修改 | 1 行：翻阅指令 |

### 关键参数（最终版）

| 参数 | 值 | 说明 |
|------|-----|------|
| `PER_TOOL_MAX_OUTPUT` | exec_bash=3000 等 | L1a 按工具声明 |
| `PREVIEW_LINES` | 50 | 预览行数 |
| `MICRO_COMPACT_KEEP` | 5 | L1b 保留最近 N 条 |
| `COMPACT_TOKEN_THRESHOLD` | 40000 | L2 触发（固定值） |
| `TOKEN_RATIO` | 3.0 | chars/3 |

---

## 九、设计决策记录

| 决策 | 结论 | 原因 |
|------|------|------|
| 要不要锚点策略 | **不要** | 任务边界识别是主 LLM 的事，压缩器不该越位 |
| L1 截断方式 | **按行（50 行）** | 不把一行切两半，比按字符截断更可靠 |
| L1 阈值 | **按工具声明** | exec_bash=3000, get_logs=2000 等；不同工具输出大小差异大 |
| L1b 规则 | **保留最近 5 条，其余占位** | 仿 Claude Code MicroCompact，不区分内容类型 |
| L2 阈值 | **固定 40000 tokens** | 不依赖窗口大小，切换模型后行为一致 |
| L2 模式 | **滚动增量** | 只压新增，不重压旧历史 |
| L2 保留 | **2 轮完整对话 + 安全兜底** | 以 user 消息为边界，HIGH/CRITICAL 多留 1 轮 |
| Token 估算 | `chars/3` | 运维输出 token 密度高，`chars/4` 低估 20-30% |
| 摘要「下一步」 | **砍掉** | 压缩器不指挥主 LLM |
| 摘要「进行中」 | **保留** | 描述压缩中断时的状态，主 LLM 自己判断怎么继续 |
| 历史检索 | 三层梯度（digest→summary→JSONL） | LLM 从粗到细按需查询 |

---

## 十、审查发现（2026-05-21）

### 10.1 实锤 Bug：L2 触发必崩

`compact_history()` 在 L162/L178 调用 `self.on_message_removed()` / `self.on_message_added()`，但这两个方法**只在 `context_compressor_debug.py` 中存在，生产版 `context_compressor.py` 未定义**。

```
context_compressor.py:162  self.on_message_removed(old)   ← AttributeError
context_compressor.py:178  self.on_message_added(msg)     ← AttributeError
```

测试 `demo_l2_compression.py` 用的是 debug 版包装类，**测试绿、生产炸**。

### 10.2 为什么至今没暴露

`COMPACT_TOKEN_THRESHOLD = 150000`（≈45 万字符）。运维对话被 L1a 截断后几乎堆不到这个量，L2 实际从未触发，掩盖了崩溃。

### 10.3 设计/代码/文档三方打架

| 项 | DOC-12 设计 | 代码实际 | 代码注释 |
|----|------------|---------|---------|
| L2 阈值 | 40000 | **150000** | — |
| L2 模式 | 滚动增量（只压新增+拼前次摘要，不复压） | **全量重摘要** | "全量摘要压缩" |

全量重摘要的问题：旧摘要被反复重新摘要 → **摘要套娃，早期信息逐次衰减**。审计溯源在 JSONL 不受影响，但 messages 里的历史会失真。

### 10.4 修复项

1. 补上 `on_message_added`/`on_message_removed` 或删掉调用改为直接 recount
2. `COMPACT_TOKEN_THRESHOLD` 降到 40000（对齐设计文档）
3. 文档与代码双向对齐（要么改文档承认全量模式，要么改代码做滚动增量）

---

## 十一、实施顺序

| 步骤 | 内容 | 验证 |
|------|------|------|
| 1 | `context_compressor.py` L1 + 增量计数 | 单测 |
| 2 | agent_loop 集成 L1 | 跑对话，检查 `.task_outputs/` 和 token 计数 |
| 3 | `context_compressor.py` L2 + 摘要 prompt | mock messages 验证摘要格式 |
| 4 | agent_loop 集成 L2 + `/compact` | 完整对话，触发压缩，验证摘要 |
| 5 | `.memory/` 分层检索（digest + summaries） | `read_file` 验证 |

---

## 十一、参考

- [s06-context-compact.md](../learn-claude-code/docs/zh/s06-context-compact.md)
- Claude Code Compaction：MicroCompact / Session Memory Compact / API Summary
