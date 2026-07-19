import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Cpu,
  Database,
  HardDrive,
  KeyRound,
  MemoryStick,
  Network,
  RefreshCw,
  Server,
  ShieldAlert,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { api } from "../api";
import type {
  AuditResponse,
  OperationsCapabilities,
  OperationsSnapshot,
  SnapshotInterpretation,
  Task,
} from "../api";

type OperationsView = "overview" | "processes" | "network" | "logs" | "evidence";

interface OperationsPageProps {
  tasks: Task[];
  audit: AuditResponse;
}

const views: Array<{ id: OperationsView; label: string }> = [
  { id: "overview", label: "总览" },
  { id: "processes", label: "进程" },
  { id: "network", label: "网络" },
  { id: "logs", label: "日志与服务" },
  { id: "evidence", label: "任务与审计" },
];

const statusText: Record<OperationsSnapshot["overall_status"], string> = {
  healthy: "状态正常",
  partial: "部分数据不可用",
  warning: "需要关注",
  critical: "严重异常",
};

export function OperationsPage({ tasks, audit }: OperationsPageProps) {
  const [view, setView] = useState<OperationsView>("overview");
  const [snapshot, setSnapshot] = useState<OperationsSnapshot | null>(null);
  const [capabilities, setCapabilities] = useState<OperationsCapabilities | null>(null);
  const [interpretation, setInterpretation] = useState<SnapshotInterpretation | null>(null);
  const [loading, setLoading] = useState(true);
  const [interpreting, setInterpreting] = useState(false);
  const [error, setError] = useState("");
  const [interpretError, setInterpretError] = useState("");
  const [adminToken, setAdminToken] = useState("");
  const [tokenDraft, setTokenDraft] = useState("");
  const [tokenOpen, setTokenOpen] = useState(false);

  const loadSnapshot = useCallback(async (force = false) => {
    setLoading(true);
    try {
      setSnapshot(await api.operationsSnapshot(force));
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "快照获取失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void Promise.all([
      loadSnapshot(),
      api.operationsCapabilities().then(setCapabilities).catch(() => null),
    ]);
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void loadSnapshot();
    }, 15_000);
    return () => window.clearInterval(timer);
  }, [loadSnapshot]);

  const requestInterpretation = useCallback(async (token: string) => {
    if (!snapshot || !token) return;
    setInterpreting(true);
    setInterpretError("");
    try {
      const value = await api.interpretSnapshot(snapshot.snapshot_id, token);
      setInterpretation(value);
      setAdminToken(token);
      setTokenDraft("");
      setTokenOpen(false);
    } catch (reason) {
      setAdminToken("");
      setInterpretError(reason instanceof Error ? reason.message : "AI 解读失败");
    } finally {
      setInterpreting(false);
    }
  }, [snapshot]);

  useEffect(() => {
    if (!snapshot || !adminToken || !capabilities?.interpretation ||
        interpretation?.snapshot_id === snapshot.snapshot_id) return;
    if (snapshot.alerts.some((item) => ["HIGH", "CRITICAL"].includes(item.level))) {
      void requestInterpretation(adminToken);
    }
  }, [adminToken, capabilities?.interpretation, interpretation?.snapshot_id,
      requestInterpretation, snapshot]);

  return (
    <section className="operations-page">
      <header className="operations-header">
        <div className="operations-host">
          <span className="operations-host-icon"><Server size={20} /></span>
          <div>
            <span className="eyebrow">{snapshot?.host.hostname ?? "Host"}</span>
            <h2>{snapshot ? `${snapshot.host.os_name} ${snapshot.host.os_version}`.trim() : "等待主机快照"}</h2>
            <p>{snapshot
              ? `${snapshot.host.kernel || "kernel unknown"} · ${snapshot.host.architecture || "unknown"} · 运行 ${formatDuration(snapshot.host.uptime_seconds)}`
              : "正在采集"}</p>
          </div>
        </div>
        <div className="operations-actions">
          {snapshot && (
            <span className={`health-state ${snapshot.overall_status}`}>
              <span />{statusText[snapshot.overall_status]}
            </span>
          )}
          {capabilities?.interpretation && (
            <button type="button" className="command-button"
              onClick={() => adminToken ? void requestInterpretation(adminToken) : setTokenOpen(true)}
              disabled={!snapshot || interpreting}>
              <Bot size={16} />{interpreting ? "解读中" : "AI 解读"}
            </button>
          )}
          <button type="button" className="icon-button" title="刷新快照"
            onClick={() => void loadSnapshot(true)} disabled={loading}>
            <RefreshCw size={17} className={loading ? "spin" : ""} />
          </button>
        </div>
      </header>

      <div className="snapshot-meta">
        <span>采样 {snapshot ? formatDateTime(snapshot.sampled_at) : "--"}</span>
        <span>{snapshot ? `${snapshot.age_seconds.toFixed(1)} 秒前` : "--"}</span>
        <span>{snapshot?.collection_errors.length
          ? `${snapshot.collection_errors.length} 项降级` : "采集完整"}</span>
      </div>

      {error && (
        <div className="operations-error">
          <AlertTriangle size={16} /><span>无法获取运维快照</span>
          <button type="button" onClick={() => void loadSnapshot(true)}>重试</button>
        </div>
      )}

      <div className="operations-tabs" role="tablist" aria-label="运维态势视图">
        {views.map((item) => (
          <button type="button" role="tab" aria-selected={view === item.id}
            className={view === item.id ? "active" : ""} key={item.id}
            onClick={() => setView(item.id)}>{item.label}</button>
        ))}
      </div>

      {!snapshot && !error ? (
        <div className="operations-loading"><RefreshCw size={18} className="spin" />正在读取系统状态</div>
      ) : snapshot && (
        <div className="operations-content">
          {view === "overview" && <Overview snapshot={snapshot} />}
          {view === "processes" && <Processes snapshot={snapshot} />}
          {view === "network" && <NetworkView snapshot={snapshot} />}
          {view === "logs" && <LogsView snapshot={snapshot} />}
          {view === "evidence" && <EvidenceView tasks={tasks} audit={audit} />}
        </div>
      )}

      {(interpretation || interpretError) && (
        <section className="interpretation-band">
          <div className="section-title-row">
            <div><span className="eyebrow">Snapshot interpretation</span><h3>AI 运维解读</h3></div>
            {interpretation && <small>{interpretation.model_id} · {formatDateTime(interpretation.generated_at)}</small>}
          </div>
          {interpretError ? <p className="interpretation-error">{cleanApiError(interpretError)}</p> :
            interpretation && (
              <div className="markdown-body interpretation-markdown">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{interpretation.markdown}</ReactMarkdown>
              </div>
            )}
        </section>
      )}

      {tokenOpen && (
        <div className="dialog-backdrop" role="presentation">
          <form className="admin-dialog" onSubmit={(event) => {
            event.preventDefault(); void requestInterpretation(tokenDraft);
          }}>
            <div className="dialog-heading">
              <span className="dialog-icon"><KeyRound size={18} /></span>
              <div><h3>授权 AI 解读</h3><p>输入 Web 管理令牌</p></div>
              <button type="button" className="icon-button" title="关闭" onClick={() => {
                setTokenOpen(false); setTokenDraft("");
              }}><X size={16} /></button>
            </div>
            <input autoFocus type="password" value={tokenDraft}
              onChange={(event) => setTokenDraft(event.target.value)}
              autoComplete="off" aria-label="Web 管理令牌" />
            {interpretError && <span className="field-error">{cleanApiError(interpretError)}</span>}
            <button type="submit" className="command-button dialog-submit"
              disabled={!tokenDraft || interpreting}>
              <Bot size={16} />{interpreting ? "验证中" : "开始解读"}
            </button>
          </form>
        </div>
      )}
    </section>
  );
}

function Overview({ snapshot }: { snapshot: OperationsSnapshot }) {
  return (
    <>
      {snapshot.alerts.length > 0 && (
        <section className="alert-band">
          <div className="section-title-row">
            <div><span className="eyebrow">Signals</span><h3>当前异常</h3></div>
            <strong>{snapshot.alerts.length}</strong>
          </div>
          <div className="alert-list">
            {snapshot.alerts.map((alert) => (
              <div className={`alert-row ${alert.level.toLowerCase()}`} key={alert.fingerprint}>
                <ShieldAlert size={16} />
                <span><strong>{alert.category}</strong><small>{alert.message}</small></span>
                <em>{alert.level}</em>
              </div>
            ))}
          </div>
        </section>
      )}

      <div className="operations-metrics">
        <Metric icon={<Cpu size={18} />} label="CPU" value={formatPercent(snapshot.cpu.usage_pct)}
          detail={`Load ${snapshot.cpu.load_1m.toFixed(2)} · ${snapshot.cpu.cpu_count} 核`}
          percent={snapshot.cpu.usage_pct} />
        <Metric icon={<MemoryStick size={18} />} label="内存" value={formatPercent(snapshot.memory.used_pct)}
          detail={`${formatBytes(snapshot.memory.used_bytes)} / ${formatBytes(snapshot.memory.total_bytes)}`}
          percent={snapshot.memory.used_pct} />
        <Metric icon={<Database size={18} />} label="Swap"
          value={snapshot.memory.swap_total_bytes ? formatPercent(snapshot.memory.swap_used_pct) : "未启用"}
          detail={`${formatBytes(snapshot.memory.swap_used_bytes)} / ${formatBytes(snapshot.memory.swap_total_bytes)}`}
          percent={snapshot.memory.swap_used_pct} />
        <Metric icon={<HardDrive size={18} />} label="磁盘" value={String(snapshot.disks.length)}
          detail="已采集挂载点" />
      </div>

      <section className="operations-section">
        <Title eyebrow="Storage" title="磁盘与 inode" section={snapshot.sections.disks} />
        {snapshot.disks.length ? (
          <div className="disk-list">
            {snapshot.disks.map((disk) => (
              <div className="disk-row" key={disk.mount}>
                <div className="disk-row-head">
                  <strong>{disk.mount}</strong>
                  <span>{formatBytes(disk.used_bytes)} / {formatBytes(disk.total_bytes)}</span>
                </div>
                <Progress value={disk.used_pct} />
                <div className="disk-row-meta">
                  <span>空间 {formatPercent(disk.used_pct)}</span>
                  <span>inode {formatPercent(disk.inode_used_pct)}</span>
                  <span>可用 {formatBytes(disk.available_bytes)}</span>
                </div>
              </div>
            ))}
          </div>
        ) : <SectionEmpty section={snapshot.sections.disks} label="没有磁盘数据" />}
      </section>

      <section className="operations-section">
        <Title eyebrow="Collection" title="数据来源" />
        <div className="source-grid">
          {Object.entries(snapshot.sections).map(([name, section]) => (
            <div className="source-row" key={name}>
              <span className={`source-state ${section.status}`} title={section.message ?? section.status}>
                {section.status === "ok" ? <CheckCircle2 size={14} /> : <AlertTriangle size={14} />}
              </span>
              <span><strong>{sectionLabel(name)}</strong><small>{section.source || section.message || "unknown"}</small></span>
            </div>
          ))}
        </div>
      </section>
    </>
  );
}

function Processes({ snapshot }: { snapshot: OperationsSnapshot }) {
  const [sortBy, setSortBy] = useState<"memory" | "cpu">("memory");
  const rows = useMemo(() => [...snapshot.processes].sort((a, b) =>
    sortBy === "cpu" ? b.cpu_pct - a.cpu_pct : b.mem_pct - a.mem_pct
  ), [snapshot.processes, sortBy]);

  return (
    <section className="operations-section">
      <div className="section-title-row">
        <div><span className="eyebrow">Processes</span><h3>进程负载</h3></div>
        <div className="segmented-control">
          <button type="button" className={sortBy === "memory" ? "active" : ""} onClick={() => setSortBy("memory")}>内存</button>
          <button type="button" className={sortBy === "cpu" ? "active" : ""} onClick={() => setSortBy("cpu")}>CPU</button>
        </div>
      </div>
      {rows.length ? (
        <div className="ops-table process-table">
          <div className="ops-table-head"><span>进程</span><span>用户</span><span>CPU</span><span>内存</span><span>RSS</span><span>状态</span><span>运行</span></div>
          {rows.map((process) => (
            <div className="ops-table-row" key={process.pid}>
              <span><strong>{process.name}</strong><small>PID {process.pid}</small></span>
              <span>{process.user || "--"}</span><span>{process.cpu_pct.toFixed(1)}%</span>
              <span>{process.mem_pct.toFixed(1)}%</span><span>{formatBytes(process.rss_bytes)}</span>
              <span>{process.status}</span><span>{formatDuration(process.elapsed_seconds)}</span>
            </div>
          ))}
        </div>
      ) : <SectionEmpty section={snapshot.sections.processes} label="没有进程数据" />}
    </section>
  );
}

function NetworkView({ snapshot }: { snapshot: OperationsSnapshot }) {
  return (
    <>
      <section className="operations-section">
        <Title eyebrow="Interfaces" title="网络接口" section={snapshot.sections.network} />
        {snapshot.interfaces.length ? (
          <div className="network-grid">
            {snapshot.interfaces.map((item) => (
              <div className="network-row" key={item.name}>
                <span className={`interface-state ${item.state.toLowerCase()}`}><Network size={16} /></span>
                <span><strong>{item.name}</strong><small>{item.state}</small></span>
                <span><small>接收</small><strong>{formatRate(item.rx_bytes_per_second)}</strong></span>
                <span><small>发送</small><strong>{formatRate(item.tx_bytes_per_second)}</strong></span>
                <span><small>错误 / 丢包</small><strong>{item.errors} / {item.drops}</strong></span>
              </div>
            ))}
          </div>
        ) : <SectionEmpty section={snapshot.sections.network} label="没有网络接口数据" />}
      </section>

      <section className="operations-section">
        <Title eyebrow="Listeners" title="监听端口" section={snapshot.sections.listeners} />
        {snapshot.listeners.length ? (
          <div className="ops-table listener-table">
            <div className="ops-table-head"><span>协议</span><span>地址</span><span>端口</span><span>进程</span><span>PID</span><span>来源</span></div>
            {snapshot.listeners.map((item, index) => (
              <div className="ops-table-row" key={`${item.protocol}-${item.local_address}-${item.port}-${index}`}>
                <span>{item.protocol.toUpperCase()}</span><span>{item.local_address}</span>
                <span>{item.port ?? "--"}</span><span>{item.process_name ?? "--"}</span>
                <span>{item.pid ?? "--"}</span><span>{item.source}</span>
              </div>
            ))}
          </div>
        ) : <SectionEmpty section={snapshot.sections.listeners} label="没有监听端口数据" />}
      </section>
    </>
  );
}

function LogsView({ snapshot }: { snapshot: OperationsSnapshot }) {
  return (
    <div className="logs-layout">
      <section className="operations-section">
        <Title eyebrow="Journal" title="近期 warning+" section={snapshot.sections.logs} />
        {snapshot.logs.length ? (
          <div className="log-list">
            {snapshot.logs.map((item, index) => (
              <div className="log-row" key={`${index}-${item.message}`}>
                <span>{item.priority}</span><p>{item.message}</p>
              </div>
            ))}
          </div>
        ) : <SectionEmpty section={snapshot.sections.logs} label="没有近期 warning 日志" />}
      </section>
      <section className="operations-section">
        <Title eyebrow="Systemd" title="失败服务" section={snapshot.sections.services} />
        {snapshot.failed_services.length ? (
          <div className="service-list">
            {snapshot.failed_services.map((service) => (
              <div className="service-row" key={service.unit}>
                <span className="source-state error"><AlertTriangle size={14} /></span>
                <span><strong>{service.unit}</strong><small>{service.description || service.sub}</small></span>
              </div>
            ))}
          </div>
        ) : <SectionEmpty section={snapshot.sections.services} label="没有失败服务" />}
      </section>
    </div>
  );
}

function EvidenceView({ tasks, audit }: { tasks: Task[]; audit: AuditResponse }) {
  return (
    <div className="evidence-layout">
      <section className="operations-section">
        <Title eyebrow="Task manager" title="近期任务" count={tasks.length} />
        <div className="evidence-list">
          {tasks.length ? tasks.slice(0, 20).map((task) => (
            <div className="evidence-row" key={task.id}>
              <span className={`task-dot ${task.status}`} />
              <span><strong>{task.title}</strong><small>{task.risk_level ?? "未分类"} · {task.status}</small></span>
              <time>{formatUnix(task.updated_at)}</time>
            </div>
          )) : <p className="empty-line">暂无任务</p>}
        </div>
      </section>
      <section className="operations-section">
        <Title eyebrow="Audit trail" title="近期审计" count={audit.records.length} />
        <div className="evidence-list">
          {audit.records.length ? [...audit.records].reverse().slice(0, 20).map((record, index) => (
            <div className="evidence-row" key={record.record_id ?? index}>
              <span className={`audit-dot ${record.outcome ?? ""}`} />
              <span><strong>{record.phase ?? "事件"}</strong><small>{record.source ?? "--"} · {record.outcome ?? "unknown"}</small></span>
              <time>{record.timestamp ? formatDateTime(record.timestamp) : "--"}</time>
            </div>
          )) : <p className="empty-line">暂无审计事件</p>}
        </div>
      </section>
    </div>
  );
}

function Title({ eyebrow, title, section, count }: {
  eyebrow: string; title: string;
  section?: OperationsSnapshot["sections"][string];
  count?: number;
}) {
  return (
    <div className="section-title-row">
      <div><span className="eyebrow">{eyebrow}</span><h3>{title}</h3></div>
      {section ? <span className={`section-source ${section.status}`} title={section.message ?? ""}>
        {section.source || section.status}
      </span> : count != null ? <strong>{count}</strong> : null}
    </div>
  );
}

function Metric({ icon, label, value, detail, percent }: {
  icon: React.ReactNode; label: string; value: string; detail: string; percent?: number | null;
}) {
  return (
    <div className="operations-metric">
      <span className="operations-metric-icon">{icon}</span>
      <span><small>{label}</small><strong>{value}</strong><em>{detail}</em></span>
      {percent != null && <Progress value={percent} compact />}
    </div>
  );
}

function Progress({ value, compact = false }: { value: number | null; compact?: boolean }) {
  const safe = Math.max(0, Math.min(100, value ?? 0));
  const tone = safe >= 95 ? "critical" : safe >= 85 ? "warning" : "";
  return <span className={`ops-progress ${compact ? "compact" : ""} ${tone}`}><span style={{ width: `${safe}%` }} /></span>;
}

function SectionEmpty({ section, label }: {
  section: OperationsSnapshot["sections"][string] | undefined; label: string;
}) {
  const unavailable = section?.status === "unavailable" || section?.status === "error";
  return (
    <div className={`section-empty ${section?.status ?? "ok"}`}>
      {unavailable ? <AlertTriangle size={17} /> : <CheckCircle2 size={17} />}
      <span><strong>{label}</strong>{section?.message && <small>{section.message}</small>}</span>
    </div>
  );
}

function formatBytes(value: number): string {
  if (!Number.isFinite(value) || value <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const index = Math.min(Math.floor(Math.log(value) / Math.log(1024)), 4);
  return `${(value / 1024 ** index).toFixed(index > 2 ? 1 : 0)} ${units[index]}`;
}
function formatRate(value: number | null): string {
  return value == null ? "等待下一次采样" : `${formatBytes(value)}/s`;
}
function formatPercent(value: number | null): string {
  return value == null ? "--" : `${value.toFixed(1)}%`;
}
function formatDuration(value: number | null): string {
  if (value == null) return "--";
  const days = Math.floor(value / 86400);
  const hours = Math.floor((value % 86400) / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  if (days) return `${days}天 ${hours}小时`;
  if (hours) return `${hours}小时 ${minutes}分钟`;
  return `${minutes}分钟`;
}
function formatDateTime(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "--" : date.toLocaleString("zh-CN", { hour12: false });
}
function formatUnix(value: number | null): string {
  if (!value) return "--";
  return formatDateTime(new Date(value > 10_000_000_000 ? value : value * 1000).toISOString());
}
function sectionLabel(name: string): string {
  return ({ host: "主机", cpu_memory: "CPU 与内存", disks: "磁盘", processes: "进程",
    network: "网络", logs: "日志", listeners: "监听端口", services: "系统服务" } as Record<string, string>)[name] ?? name;
}
function cleanApiError(value: string): string {
  try { return (JSON.parse(value) as { detail?: string }).detail ?? value; }
  catch { return value; }
}
