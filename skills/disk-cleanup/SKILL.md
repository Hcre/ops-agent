# 磁盘清理技能

## 适用场景
磁盘使用率 > 80%，需要释放空间。

## 操作步骤

### 1. 诊断阶段（只读，无需确认）
```bash
df -h                          # 查看各分区使用率
du -sh /var/log/*              # 日志目录大小
du -sh /tmp/*                  # 临时文件大小
find /var/log -name "*.gz" -mtime +7  # 7天前的压缩日志
```

### 2. 清理候选（需要确认）
- `/var/log/*.gz` — 压缩日志（超过 7 天）
- `/tmp/*` — 临时文件（超过 3 天）
- `journalctl --vacuum-size=500M` — 限制 journal 大小

### 3. 风险评估
- HIGH: 删除数据库日志（需确认）
- MEDIUM: 删除应用日志（需确认）
- LOW: 删除系统临时文件

## 注意事项
- 删除前必须创建快照
- 数据库相关日志（mysql/postgres）需要 DBA 确认
- 不要删除 /var/log/auth.log（安全审计）

## 动作清单（runtime，2026-07-19）

可执行动作通过 `run_skill_action(skill="disk-cleanup", action=...)` 调用；底层实现在 `scripts/<platform>.py`。

| 动作 | 风险 | 类型 | 平台 | 说明 |
|---|---|---|---|---|
| `disk_usage` | LOW | read | linux/windows | 查询挂载点/卷使用率 |
| `find_large_logs` | LOW | read | linux/windows | 查找大日志文件（默认 >10MB） |
| `find_old_logs` | LOW | read | linux/windows | 查找 N 天前的旧日志 |
| `cleanup_old_logs` | HIGH | write | linux/windows | 清理候选（dry_run 默认 True；真实删除走 exec_bash） |

**重要**：所有 write 动作的 handler 默认返回候选列表，真实删除由调用方通过 `exec_bash` 触发，走 `PermissionManager` 二次确认与 `AuditLogger` 8-phase 记录。
