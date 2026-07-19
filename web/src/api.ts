export type RunMode = "plan";

export interface Health {
  status: string;
  service: string;
  version: string;
  mode: RunMode;
  platform: string;
  architecture: string;
  python_version: string;
  features: Record<string, boolean>;
}

export interface PublicConfig {
  model_profile: string;
  model_id: string;
  security_reviewer_model: string;
  mode: RunMode;
  capability_mode: "off" | "readonly";
  max_turns: number;
  paths: {
    db: string;
    audit: string;
    skills: string;
  };
}

export interface Task {
  id: string;
  title: string;
  status: "pending" | "running" | "success" | "failed" | "blocked" | "cancelled";
  risk_level: string | null;
  op_id: string | null;
  blocked_by: string[] | null;
  created_at: number | null;
  updated_at: number | null;
}

export interface AuditRecord {
  record_id?: string;
  timestamp?: string;
  source?: string;
  session_id?: string;
  turn_id?: number;
  phase?: string;
  outcome?: string;
  initiator?: string;
  detail?: Record<string, unknown>;
}

export interface AuditResponse {
  session_id: string | null;
  available_sessions: string[];
  records: AuditRecord[];
}

export interface Session {
  id: string;
  mode: RunMode;
  capability_mode: "off" | "readonly";
  event_url: string;
  busy: boolean;
  created_at: string;
  messages: Array<{
    id: string;
    role: string;
    content: string;
    created_at: string;
  }>;
}

export interface OperationsSection {
  status: "ok" | "unavailable" | "error";
  source: string;
  error_code: string | null;
  message: string | null;
}

export interface OperationsSnapshot {
  snapshot_id: string;
  sampled_at: string;
  age_seconds: number;
  stale: boolean;
  overall_status: "critical" | "warning" | "partial" | "healthy";
  host: {
    hostname: string;
    os_name: string;
    os_version: string;
    kernel: string;
    architecture: string;
    uptime_seconds: number | null;
    cpu_count: number;
  };
  cpu: {
    usage_pct: number | null;
    load_1m: number;
    load_5m: number;
    load_15m: number;
    cpu_count: number;
  };
  memory: {
    total_bytes: number;
    available_bytes: number;
    used_bytes: number;
    used_pct: number | null;
    swap_total_bytes: number;
    swap_used_bytes: number;
    swap_used_pct: number | null;
  };
  disks: Array<{
    mount: string;
    total_bytes: number;
    used_bytes: number;
    available_bytes: number;
    used_pct: number | null;
    inode_total: number;
    inode_used: number;
    inode_used_pct: number | null;
  }>;
  processes: Array<{
    pid: number;
    user: string;
    name: string;
    cpu_pct: number;
    mem_pct: number;
    rss_bytes: number;
    status: string;
    elapsed_seconds: number | null;
  }>;
  interfaces: Array<{
    name: string;
    state: string;
    rx_bytes: number;
    tx_bytes: number;
    rx_bytes_per_second: number | null;
    tx_bytes_per_second: number | null;
    errors: number;
    drops: number;
  }>;
  listeners: Array<{
    protocol: string;
    local_address: string;
    port: number | null;
    process_name: string | null;
    pid: number | null;
    source: string;
  }>;
  logs: Array<{
    timestamp: string | null;
    priority: string;
    message: string;
    source: string;
  }>;
  failed_services: Array<{
    unit: string;
    load: string;
    active: string;
    sub: string;
    description: string;
  }>;
  alerts: Array<{
    level: string;
    category: string;
    message: string;
    fingerprint: string;
    evidence: Record<string, unknown>;
  }>;
  sections: Record<string, OperationsSection>;
  collection_errors: Array<{
    section: string;
    code: string;
    sanitized_message: string | null;
  }>;
}

export interface OperationsCapabilities {
  snapshot: boolean;
  interpretation: boolean;
  refresh_interval_seconds: number;
  fresh_ttl_seconds: number;
  sections: Record<string, OperationsSection>;
  listener_fallback: string[];
}

export interface SnapshotInterpretation {
  snapshot_id: string;
  generated_at: string;
  model_id: string;
  markdown: string;
  cached: boolean;
}

export interface MessageReceipt {
  session_id: string;
  request_id?: string;
  status: string;
  agent_enabled: boolean;
  command_execution_enabled: boolean;
  execution_enabled: boolean;
  notice?: string;
}

export interface AgentEvent {
  session_id: string;
  request_id: string | null;
  sequence: number;
  event: string;
  timestamp: string;
  payload: Record<string, unknown>;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
    ...init,
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || "HTTP " + response.status);
  }
  return response.json() as Promise<T>;
}

export const agentEventNames = [
  "session.ready",
  "message.accepted",
  "phase.changed",
  "tool.started",
  "tool.completed",
  "assistant.delta",
  "assistant.completed",
  "request.failed",
  "heartbeat",
] as const;

export const api = {
  health: () => request<Health>("/api/health"),
  config: () => request<PublicConfig>("/api/config"),
  get: <T,>(path: string) => request<T>(path),
  tasks: () => request<{ items: Task[] }>("/api/tasks"),
  audit: () => request<AuditResponse>("/api/audit?limit=80"),
  operationsSnapshot: (force = false) =>
    request<OperationsSnapshot>(
      "/api/operations/snapshot" + (force ? "?force=true" : ""),
    ),
  operationsCapabilities: () =>
    request<OperationsCapabilities>("/api/operations/capabilities"),
  interpretSnapshot: (snapshotId: string, adminToken: string) =>
    request<SnapshotInterpretation>("/api/operations/snapshot/interpret", {
      method: "POST",
      headers: { "X-Ops-Admin-Token": adminToken },
      body: JSON.stringify({ snapshot_id: snapshotId }),
    }),
  createSession: () =>
    request<Session>("/api/sessions", {
      method: "POST",
      body: JSON.stringify({ mode: "plan" }),
    }),
  sendMessage: (sessionId: string, content: string) =>
    request<MessageReceipt>("/api/sessions/" + sessionId + "/messages", {
      method: "POST",
      body: JSON.stringify({ content }),
    }),
  openEvents: (sessionId: string) =>
    new EventSource("/api/sessions/" + sessionId + "/events"),
};
