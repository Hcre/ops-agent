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
  tasks: () => request<{ items: Task[] }>("/api/tasks"),
  audit: () => request<AuditResponse>("/api/audit?limit=80"),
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
