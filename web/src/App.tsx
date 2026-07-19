import {
  Activity,
  Bot,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  CircleDot,
  Command,
  Database,
  FileClock,
  Gauge,
  History,
  LayoutDashboard,
  ListChecks,
  LockKeyhole,
  MessageSquare,
  PanelRight,
  RefreshCw,
  Send,
  Server,
  Settings as SettingsIcon,
  ShieldCheck,
  Terminal,
  X,
  Zap,
} from "lucide-react";
import type { FormEvent, KeyboardEvent, ReactNode } from "react";
import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { agentEventNames, api } from "./api";
import { OperationsPage } from "./pages/OperationsPage";
import { SettingsPage } from "./pages/SettingsPage";
import type {
  AgentEvent,
  AuditRecord,
  AuditResponse,
  Health,
  PublicConfig,
  Session,
  Task,
} from "./api";

type ViewId = "chat" | "operations" | "settings";
type ContextTab = "tasks" | "audit";

interface ChatMessage {
  id: string;
  role: "assistant" | "user";
  content: string;
  time: string;
  state?: "ready" | "received" | "streaming" | "complete" | "error";
}

const navItems: Array<{
  id: ViewId;
  label: string;
  icon: typeof MessageSquare;
}> = [
  { id: "chat", label: "会话", icon: MessageSquare },
  { id: "operations", label: "运维态势", icon: LayoutDashboard },
  { id: "settings", label: "系统设置", icon: SettingsIcon },
];

const phaseLabels: Record<string, string> = {
  receive: "接收",
  perceive: "感知",
  reason: "推理",
  validate: "校验",
  snapshot: "快照",
  execute: "执行",
  confirm: "确认",
  complete: "完成",
};

const initialMessages: ChatMessage[] = [
  {
    id: "welcome",
    role: "assistant",
    content:
      "只读 Agent 已就绪。输入运维目标后，我会分析系统状态并展示真实任务与审计事件。",
    time: "现在",
    state: "ready",
  },
];

function formatClock(value?: string): string {
  if (!value) return "--:--";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "--:--";
  return date.toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatTaskTime(value: number | null): string {
  if (!value) return "时间未知";
  return new Date(value * 1000).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function taskStatus(task: Task): { label: string; tone: string } {
  const statusMap: Record<Task["status"], { label: string; tone: string }> = {
    pending: { label: "待处理", tone: "neutral" },
    running: { label: "执行中", tone: "blue" },
    success: { label: "已完成", tone: "green" },
    failed: { label: "失败", tone: "red" },
    blocked: { label: "已阻塞", tone: "amber" },
    cancelled: { label: "已取消", tone: "neutral" },
  };
  return statusMap[task.status];
}

function detailSummary(record: AuditRecord): string {
  const detail = record.detail;
  if (!detail) return "无附加信息";
  for (const key of ["message", "command", "tool_name", "reason", "error"]) {
    const value = detail[key];
    if (typeof value === "string" && value.trim()) {
      return value.length > 96 ? value.slice(0, 96) + "..." : value;
    }
  }
  const raw = JSON.stringify(detail);
  return raw.length > 96 ? raw.slice(0, 96) + "..." : raw;
}

function EmptyState({
  icon,
  title,
  detail,
}: {
  icon: ReactNode;
  title: string;
  detail: string;
}) {
  return (
    <div className="empty-state">
      <span className="empty-icon">{icon}</span>
      <strong>{title}</strong>
      <span>{detail}</span>
    </div>
  );
}

function App() {
  const [activeView, setActiveView] = useState<ViewId>("chat");
  const [contextTab, setContextTab] = useState<ContextTab>("tasks");
  const [contextOpen, setContextOpen] = useState(false);
  const [health, setHealth] = useState<Health | null>(null);
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [audit, setAudit] = useState<AuditResponse>({
    session_id: null,
    available_sessions: [],
    records: [],
  });
  const [messages, setMessages] = useState<ChatMessage[]>(initialMessages);
  const [session, setSession] = useState<Session | null>(null);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [liveStatus, setLiveStatus] = useState("只读 Agent 就绪");
  const [loading, setLoading] = useState(true);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const messageEndRef = useRef<HTMLDivElement>(null);

  const eventSourceRef = useRef<EventSource | null>(null);
  async function refreshData() {
    try {
      const [nextHealth, nextConfig, nextTasks, nextAudit] = await Promise.all([
        api.health(),
        api.config(),
        api.tasks(),
        api.audit(),
      ]);
      setHealth(nextHealth);
      setConfig(nextConfig);
      setTasks(nextTasks.items);
      setAudit(nextAudit);
      setConnectionError(null);
    } catch (error) {
      setConnectionError(error instanceof Error ? error.message : "后端连接失败");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refreshData();
    const timer = window.setInterval(() => void refreshData(), 15000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    messageEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  useEffect(() => {
    return () => eventSourceRef.current?.close();
  }, []);

  function handleAgentEvent(agentEvent: AgentEvent) {
    const requestId = agentEvent.request_id ?? "unknown";
    const assistantId = "assistant-" + requestId;

    if (agentEvent.event === "phase.changed") {
      const phase = String(agentEvent.payload.phase ?? "");
      setLiveStatus(phaseLabels[phase] ?? "处理中");
      return;
    }
    if (agentEvent.event === "tool.started") {
      setLiveStatus("读取 " + String(agentEvent.payload.tool_name ?? "系统状态"));
      return;
    }
    if (agentEvent.event === "tool.completed") {
      setLiveStatus(
        agentEvent.payload.success === false ? "只读工具返回错误" : "只读工具完成",
      );
      return;
    }
    if (agentEvent.event === "message.accepted") {
      setLiveStatus("请求已接收");
      return;
    }
    if (agentEvent.event === "assistant.delta") {
      const text = String(agentEvent.payload.text ?? "");
      if (!text) return;
      setLiveStatus("正在生成回答");
      setMessages((current) => {
        const index = current.findIndex((message) => message.id === assistantId);
        if (index === -1) {
          return [
            ...current,
            {
              id: assistantId,
              role: "assistant",
              content: text,
              time: "现在",
              state: "streaming",
            },
          ];
        }
        return current.map((message, messageIndex) =>
          messageIndex === index
            ? { ...message, content: message.content + text, state: "streaming" }
            : message,
        );
      });
      return;
    }
    if (agentEvent.event === "assistant.completed") {
      setMessages((current) =>
        current.map((message) =>
          message.id === assistantId ? { ...message, state: "complete" } : message,
        ),
      );
      setSending(false);
      setLiveStatus("只读 Agent 就绪");
      void refreshData();
      return;
    }
    if (agentEvent.event === "request.failed") {
      const failure = String(agentEvent.payload.message ?? "Agent 请求失败");
      setMessages((current) => {
        const existing = current.some((message) => message.id === assistantId);
        if (existing) {
          return current.map((message) =>
            message.id === assistantId
              ? { ...message, content: failure, state: "error" }
              : message,
          );
        }
        return [
          ...current,
          {
            id: assistantId,
            role: "assistant",
            content: failure,
            time: "现在",
            state: "error",
          },
        ];
      });
      setSending(false);
      setLiveStatus("请求失败");
      void refreshData();
    }
  }

  function connectEvents(activeSession: Session) {
    eventSourceRef.current?.close();
    const source = api.openEvents(activeSession.id);
    eventSourceRef.current = source;
    for (const eventName of agentEventNames) {
      source.addEventListener(eventName, (rawEvent) => {
        try {
          handleAgentEvent(JSON.parse((rawEvent as MessageEvent).data) as AgentEvent);
        } catch {
          setLiveStatus("事件格式错误");
        }
      });
    }
    source.onopen = () => setLiveStatus("只读 Agent 就绪");
    source.onerror = () => setLiveStatus("事件流重连中");
  }

  async function submitMessage(event?: FormEvent) {
    event?.preventDefault();
    const content = draft.trim();
    if (!content || sending || !health?.features.agent_execution) return;

    const userMessage: ChatMessage = {
      id: crypto.randomUUID(),
      role: "user",
      content,
      time: "现在",
      state: "received",
    };
    setMessages((current) => [...current, userMessage]);
    setDraft("");
    setSending(true);
    setLiveStatus("正在提交");

    try {
      const activeSession = session ?? (await api.createSession());
      if (!session) {
        setSession(activeSession);
        connectEvents(activeSession);
      }
      const receipt = await api.sendMessage(activeSession.id, content);
      if (!receipt.agent_enabled) {
        setMessages((current) => [
          ...current,
          {
            id: crypto.randomUUID(),
            role: "assistant",
            content: receipt.notice ?? "只读 Agent 未启用。",
            time: "现在",
            state: "error",
          },
        ]);
        setSending(false);
        setLiveStatus("只读 Agent 未启用");
      }
    } catch (error) {
      setMessages((current) => [
        ...current,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          content:
            "请求未能送达控制面：" +
            (error instanceof Error ? error.message : "未知错误"),
          time: "现在",
          state: "error",
        },
      ]);
      setSending(false);
      setLiveStatus("请求失败");
    }
  }

  function handleComposerKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submitMessage();
    }
  }

  return (
    <div className="app-shell">
      <aside className="primary-sidebar">
        <div className="brand-block">
          <div className="brand-mark" aria-hidden="true">
            <Terminal size={19} strokeWidth={2.2} />
          </div>
          <div className="brand-copy">
            <strong>OpsAgent</strong>
            <span>安全运维控制台</span>
          </div>
        </div>

        <nav className="primary-nav" aria-label="主导航">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                type="button"
                className={activeView === item.id ? "nav-item active" : "nav-item"}
                onClick={() => setActiveView(item.id)}
                title={item.label}
              >
                <Icon size={18} />
                <span>{item.label}</span>
                {activeView === item.id && <ChevronRight size={15} />}
              </button>
            );
          })}
        </nav>

        <div className="session-section">
          <div className="section-caption">
            <span>当前会话</span>
            <button type="button" title="新建会话" onClick={() => {
                setSession(null);
                eventSourceRef.current?.close();
                setSending(false);
                setLiveStatus("只读 Agent 就绪");
                setMessages(initialMessages);
              }}>
              <RefreshCw size={14} />
            </button>
          </div>
          <button
            type="button"
            className="session-row selected"
            onClick={() => setActiveView("chat")}
          >
            <MessageSquare size={15} />
            <span>
              <strong>{session ? "运维会话" : "新会话"}</strong>
              <small>{session ? session.id.slice(0, 8) : "等待输入"}</small>
            </span>
          </button>
        </div>

        <div className="host-block">
          <div className={connectionError ? "host-icon error" : "host-icon"}>
            <Server size={17} />
          </div>
          <div>
            <strong>{health?.platform ?? "本地控制面"}</strong>
            <span>
              {connectionError
                ? "连接中断"
                : health
                  ? health.architecture + " · 已连接"
                  : "正在连接"}
            </span>
          </div>
          <CircleDot
            size={15}
            className={connectionError ? "status-offline" : "status-online"}
          />
        </div>
      </aside>

      <main className="workspace">
        <header className="topbar">
          <div className="topbar-title">

            <div>
              <span className="eyebrow">
                {activeView === "chat"
                  ? "会话工作区"
                  : activeView === "settings"
                    ? "配置与状态"
                    : "OpsAgent 控制面"}
              </span>
              <h1>{navItems.find((item) => item.id === activeView)?.label}</h1>
            </div>
          </div>

          <div className="topbar-actions">
            <button
              type="button"
              className="icon-button"
              title="刷新状态"
              onClick={() => void refreshData()}
            >
              <RefreshCw size={17} className={loading ? "spin" : ""} />
            </button>
            <button
              type="button"
              className="icon-button context-toggle"
              title="打开任务与审计"
              onClick={() => setContextOpen(true)}
            >
              <PanelRight size={18} />
            </button>
          </div>
        </header>

        {connectionError && (
          <div className="connection-banner">
            <CircleAlert size={16} />
            <span>无法连接 FastAPI 控制面</span>
            <button type="button" onClick={() => void refreshData()}>
              重试
            </button>
          </div>
        )}

        <div className="workspace-content">
          {activeView === "chat" && (
            <ChatWorkspace
              messages={messages}
              draft={draft}
              sending={sending}
              liveStatus={liveStatus}
              health={health}
              tasks={tasks}
              audit={audit}
              onDraftChange={setDraft}
              onSubmit={submitMessage}
              onComposerKey={handleComposerKey}
              messageEndRef={messageEndRef}
            />
          )}
          {activeView === "operations" && (
            <OperationsPage tasks={tasks} audit={audit} />
          )}
          {activeView === "settings" && (
            <SettingsPage />
          )}
        </div>
      </main>

      <ContextPanel
        open={contextOpen}
        tab={contextTab}
        tasks={tasks}
        audit={audit}
        onTabChange={setContextTab}
        onClose={() => setContextOpen(false)}
      />
    </div>
  );
}

function ChatWorkspace({
  messages,
  draft,
  sending,
  liveStatus,
  health,
  tasks,
  audit,
  onDraftChange,
  onSubmit,
  onComposerKey,
  messageEndRef,
}: {
  messages: ChatMessage[];
  draft: string;
  sending: boolean;
  liveStatus: string;
  health: Health | null;
  tasks: Task[];
  audit: AuditResponse;
  onDraftChange: (value: string) => void;
  onSubmit: (event?: FormEvent) => Promise<void>;
  onComposerKey: (event: KeyboardEvent<HTMLTextAreaElement>) => void;
  messageEndRef: React.RefObject<HTMLDivElement | null>;
}) {
  const agentEnabled = Boolean(health?.features.agent_execution);

  return (
    <section className="chat-workspace">
      <div className="chat-scroll">
        <div className="chat-column">
          <div className="conversation-meta">
            <div className="agent-avatar">
              <Bot size={18} />
            </div>
            <div>
              <strong>OpsAgent</strong>
              <span>安全管道 · {health?.version ?? "连接中"}</span>
            </div>
            <span className="plan-chip">
              <ShieldCheck size={13} />
              {agentEnabled ? "只读 Agent" : "未启用"}
            </span>
          </div>

          {messages.map((message) => (
            <article key={message.id} className={"message " + message.role}>
              <div className="message-header">
                <strong>{message.role === "assistant" ? "OpsAgent" : "你"}</strong>
                <span>{message.time}</span>
              </div>
              <div
                className={
                  message.role === "assistant"
                    ? "message-body markdown-body"
                    : "message-body"
                }
              >
                {message.role === "assistant" ? (
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>
                    {message.content}
                  </ReactMarkdown>
                ) : (
                  message.content
                )}
              </div>
              {message.role === "assistant" && message.state === "ready" && (
                <SystemReadiness
                  connected={Boolean(health)}
                  taskCount={tasks.length}
                  auditCount={audit.records.length}
                  agentEnabled={agentEnabled}
                />
              )}
              {message.state === "error" && (
                <div className="message-state error">
                  <CircleAlert size={14} />
                  请求失败
                </div>
              )}
            </article>
          ))}

          {sending && (
            <div className="thinking-row">
              <span />
              <span />
              <span />
              <small>{liveStatus}</small>
            </div>
          )}
          <div ref={messageEndRef} />
        </div>
      </div>

      <form className="composer-wrap" onSubmit={onSubmit}>
        <div className="composer">
          <textarea
            value={draft}
            onChange={(event) => onDraftChange(event.target.value)}
            onKeyDown={onComposerKey}
            placeholder={
              agentEnabled
                ? "输入运维目标，例如：检查磁盘占用并给出安全清理计划"
                : "只读 Agent 未启用"
            }
            rows={1}
            aria-label="运维目标"
            disabled={!agentEnabled}
          />
          <button
            type="submit"
            className="send-button"
            title="发送"
            disabled={!draft.trim() || sending || !agentEnabled}
          >
            <Send size={17} />
          </button>
        </div>
        <div className="composer-status">
          <span>
            <LockKeyhole size={12} />
            只读工具白名单
          </span>
          <span>{liveStatus}</span>
        </div>
      </form>
    </section>
  );
}

function SystemReadiness({
  connected,
  taskCount,
  auditCount,
  agentEnabled,
}: {
  connected: boolean;
  taskCount: number;
  auditCount: number;
  agentEnabled: boolean;
}) {
  const rows = [
    {
      label: "控制面连接",
      detail: connected ? "FastAPI 响应正常" : "等待后端",
      ready: connected,
      icon: Server,
    },
    {
      label: "持久化状态",
      detail: taskCount + " 个任务 · " + auditCount + " 条近期审计",
      ready: true,
      icon: Database,
    },
    {
      label: "只读 Agent",
      detail: agentEnabled ? "真实对话与 SSE 已启用" : "服务端未启用",
      ready: agentEnabled,
      icon: Bot,
    },
  ];

  return (
    <div className="readiness-list">
      {rows.map((row) => {
        const Icon = row.icon;
        return (
          <div key={row.label} className="readiness-row">
            <span className={row.ready ? "readiness-icon ready" : "readiness-icon locked"}>
              <Icon size={14} />
            </span>
            <span>
              <strong>{row.label}</strong>
              <small>{row.detail}</small>
            </span>
            {row.ready ? <CheckCircle2 size={15} /> : <LockKeyhole size={14} />}
          </div>
        );
      })}
    </div>
  );
}
function Overview({
  health,
  config,
  audit,
}: {
  health: Health | null;
  config: PublicConfig | null;
  audit: AuditResponse;
}) {
  const phases = [
    "receive",
    "perceive",
    "reason",
    "validate",
    "snapshot",
    "execute",
    "confirm",
    "complete",
  ];

  return (
    <section className="page-view">
      <div className="page-heading">
        <div>
          <span className="eyebrow">Runtime</span>
          <h2>运行态概览</h2>
          <p>当前 Web 控制面与安全执行链路状态。</p>
        </div>
        <span className={health ? "large-status online" : "large-status"}>
          <CircleDot size={15} />
          {health ? "控制面在线" : "等待连接"}
        </span>
      </div>

      <div className="metric-band">
        <Metric
          icon={<Server size={18} />}
          label="主机平台"
          value={health ? health.platform : "--"}
          detail={health?.architecture ?? "等待连接"}
        />
        <Metric
          icon={<Terminal size={18} />}
          label="Python"
          value={health?.python_version ?? "--"}
          detail="Agent runtime"
        />
        <Metric
          icon={<Bot size={18} />}
          label="模型"
          value={config?.model_profile ?? "--"}
          detail={config?.model_id ?? "等待配置"}
        />
        <Metric
          icon={<FileClock size={18} />}
          label="审计会话"
          value={String(audit.available_sessions.length)}
          detail="JSONL 哈希链"
        />
      </div>

      <div className="overview-grid">
        <section className="overview-section pipeline-section">
          <div className="section-title-row">
            <div>
              <span className="eyebrow">Safety pipeline</span>
              <h3>八阶段安全管道</h3>
            </div>
            <ShieldCheck size={20} />
          </div>
          <div className="phase-track">
            {phases.map((phase, index) => (
              <div className="phase-node" key={phase}>
                <span>{String(index + 1).padStart(2, "0")}</span>
                <strong>{phaseLabels[phase]}</strong>
                <small>{phase}</small>
              </div>
            ))}
          </div>
        </section>

        <section className="overview-section capability-section">
          <div className="section-title-row">
            <div>
              <span className="eyebrow">Capabilities</span>
              <h3>控制面能力</h3>
            </div>
            <Gauge size={20} />
          </div>
          <div className="capability-list">
            <Capability label="会话与消息" enabled={health?.features.sessions} />
            <Capability label="任务持久化" enabled={health?.features.tasks} />
            <Capability label="审计读取" enabled={health?.features.audit} />
            <Capability label="只读 Agent 对话" enabled={health?.features.agent_execution} />
          </div>
        </section>
      </div>
    </section>
  );
}

function Metric({
  icon,
  label,
  value,
  detail,
}: {
  icon: ReactNode;
  label: string;
  value: string;
  detail: string;
}) {
  return (
    <div className="metric-item">
      <span className="metric-icon">{icon}</span>
      <span>
        <small>{label}</small>
        <strong>{value}</strong>
        <em>{detail}</em>
      </span>
    </div>
  );
}

function Capability({
  label,
  enabled,
  pendingLabel = "未启用",
}: {
  label: string;
  enabled?: boolean;
  pendingLabel?: string;
}) {
  return (
    <div className="capability-row">
      <span className={enabled ? "capability-dot enabled" : "capability-dot"} />
      <strong>{label}</strong>
      <span>{enabled ? "已启用" : pendingLabel}</span>
    </div>
  );
}

function TasksPage({ tasks }: { tasks: Task[] }) {
  return (
    <section className="page-view">
      <div className="page-heading">
        <div>
          <span className="eyebrow">Task manager</span>
          <h2>任务</h2>
          <p>由 AgentLoop 写入 SQLite 的任务生命周期。</p>
        </div>
        <span className="count-label">{tasks.length} 项</span>
      </div>
      {tasks.length ? (
        <div className="task-table">
          <div className="table-head">
            <span>任务</span>
            <span>风险</span>
            <span>状态</span>
            <span>更新时间</span>
          </div>
          {tasks.map((task) => {
            const status = taskStatus(task);
            return (
              <div className="table-row" key={task.id}>
                <span className="task-title-cell">
                  <span className={"task-symbol " + status.tone}>
                    <Command size={14} />
                  </span>
                  <span>
                    <strong>{task.title}</strong>
                    <small>{task.id}</small>
                  </span>
                </span>
                <span>{task.risk_level ?? "未分类"}</span>
                <span>
                  <span className={"status-chip " + status.tone}>{status.label}</span>
                </span>
                <span>{formatTaskTime(task.updated_at)}</span>
              </div>
            );
          })}
        </div>
      ) : (
        <EmptyState
          icon={<ListChecks size={22} />}
          title="暂无任务"
          detail="新请求进入 AgentLoop 后会在这里显示。"
        />
      )}
    </section>
  );
}

function AuditPage({ audit }: { audit: AuditResponse }) {
  return (
    <section className="page-view">
      <div className="page-heading">
        <div>
          <span className="eyebrow">Audit trail</span>
          <h2>审计</h2>
          <p>接收、感知、推理、校验到完成的追加式记录。</p>
        </div>
        <span className="count-label">{audit.records.length} 条</span>
      </div>
      {audit.records.length ? (
        <div className="audit-table">
          <div className="table-head audit-head">
            <span>时间</span>
            <span>阶段</span>
            <span>来源</span>
            <span>结果</span>
            <span>详情</span>
          </div>
          {[...audit.records].reverse().map((record, index) => (
            <div
              className="table-row audit-row"
              key={record.record_id ?? String(index)}
            >
              <span>{formatClock(record.timestamp)}</span>
              <span className="phase-name">
                <Zap size={13} />
                {phaseLabels[record.phase ?? ""] ?? record.phase ?? "未知"}
              </span>
              <span>{record.source ?? "--"}</span>
              <span>
                <span
                  className={
                    record.outcome === "success"
                      ? "status-chip green"
                      : record.outcome === "error" || record.outcome === "denied"
                        ? "status-chip red"
                        : "status-chip neutral"
                  }
                >
                  {record.outcome ?? "unknown"}
                </span>
              </span>
              <span className="audit-detail">{detailSummary(record)}</span>
            </div>
          ))}
        </div>
      ) : (
        <EmptyState
          icon={<History size={22} />}
          title="暂无审计记录"
          detail="安全管道产生事件后会按时间显示。"
        />
      )}
    </section>
  );
}

function ContextPanel({
  open,
  tab,
  tasks,
  audit,
  onTabChange,
  onClose,
}: {
  open: boolean;
  tab: ContextTab;
  tasks: Task[];
  audit: AuditResponse;
  onTabChange: (tab: ContextTab) => void;
  onClose: () => void;
}) {
  return (
    <>
      {open && <button className="panel-backdrop" onClick={onClose} aria-label="关闭面板" />}
      <aside className={open ? "context-panel open" : "context-panel"}>
        <div className="context-header">
          <div className="context-tabs">
            <button
              type="button"
              className={tab === "tasks" ? "active" : ""}
              onClick={() => onTabChange("tasks")}
            >
              任务
            </button>
            <button
              type="button"
              className={tab === "audit" ? "active" : ""}
              onClick={() => onTabChange("audit")}
            >
              审计
            </button>
          </div>
          <button type="button" className="panel-close" title="关闭" onClick={onClose}>
            <X size={17} />
          </button>
        </div>

        <div className="context-body">
          {tab === "tasks" ? (
            <>
              <div className="context-summary">
                <span>
                  <ListChecks size={16} />
                  最近任务
                </span>
                <strong>{tasks.length}</strong>
              </div>
              <div className="context-list">
                {tasks.length ? (
                  tasks.slice(0, 6).map((task) => {
                    const status = taskStatus(task);
                    return (
                      <div className="context-task" key={task.id}>
                        <span className={"task-symbol " + status.tone}>
                          <Command size={13} />
                        </span>
                        <span>
                          <strong>{task.title}</strong>
                          <small>
                            {status.label} · {task.risk_level ?? "未分类"}
                          </small>
                        </span>
                      </div>
                    );
                  })
                ) : (
                  <EmptyState
                    icon={<ListChecks size={20} />}
                    title="暂无任务"
                    detail="等待新的运维请求。"
                  />
                )}
              </div>

            </>
          ) : (
            <>
              <div className="context-summary">
                <span>
                  <Activity size={16} />
                  近期事件
                </span>
                <strong>{audit.records.length}</strong>
              </div>
              <div className="timeline">
                {[...audit.records]
                  .reverse()
                  .slice(0, 10)
                  .map((record, index) => (
                    <div className="timeline-item" key={record.record_id ?? String(index)}>
                      <span
                        className={
                          record.outcome === "success"
                            ? "timeline-dot success"
                            : "timeline-dot"
                        }
                      />
                      <div>
                        <span>
                          <strong>
                            {phaseLabels[record.phase ?? ""] ?? record.phase ?? "事件"}
                          </strong>
                          <time>{formatClock(record.timestamp)}</time>
                        </span>
                        <p>{detailSummary(record)}</p>
                      </div>
                    </div>
                  ))}
                {!audit.records.length && (
                  <EmptyState
                    icon={<FileClock size={20} />}
                    title="暂无事件"
                    detail="审计事件会实时显示。"
                  />
                )}
              </div>
            </>
          )}
        </div>


      </aside>
    </>
  );
}

export default App;
