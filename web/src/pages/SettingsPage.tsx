import { useCallback, useEffect, useState } from "react";
import { KeyRound, ServerCog, ShieldCheck, AlertTriangle } from "lucide-react";
import { api } from "../api";

interface ModelInfo {
  base_url: string;
  model_id: string;
  api_key_configured: boolean;
  source: "default" | "environment" | "saved";
  revision: number;
  updated_at: string;
}

interface StorageInfo {
  configured: boolean;
  permission_hardened: boolean;
  error_code: string | null;
  path: string;
}

interface Preset {
  id: string;
  model_id: string;
}

interface SettingsResponse {
  model: ModelInfo;
  storage: StorageInfo;
  presets: Preset[];
}

interface McpServer {
  name: string;
  transport: string;
  status: "configured" | "connected" | "unavailable" | "error";
  tool_count: number;
  tools: string[];
  checked_at: string | null;
  error: { code: string; message: string } | null;
}

const SOURCE_LABEL: Record<ModelInfo["source"], string> = {
  default: "默认",
  environment: "环境变量",
  saved: "已保存",
};

export function SettingsPage() {
  const [settings, setSettings] = useState<SettingsResponse | null>(null);
  const [mcpServers, setMcpServers] = useState<McpServer[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, m] = await Promise.all([
        api.get<SettingsResponse>("/api/settings"),
        api.get<McpServer[]>("/api/mcp/servers"),
      ]);
      setSettings(s);
      setMcpServers(m);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) {
    return (
      <div className="settings-page">
        <h2>系统设置</h2>
        <p className="empty">加载中…</p>
      </div>
    );
  }

  if (error || !settings) {
    return (
      <div className="settings-page">
        <h2>系统设置</h2>
        <div className="settings-error">
          <AlertTriangle size={17} />
          <span>无法加载设置：{error ?? "未知错误"}</span>
          <button type="button" onClick={load}>重试</button>
        </div>
      </div>
    );
  }

  const { model, storage, presets } = settings;

  return (
    <div className="settings-page">
      <header className="settings-header">
        <h2>系统设置</h2>
        <button type="button" className="settings-refresh" onClick={load}>刷新</button>
      </header>

      {/* Model Connection Section */}
      <section className="settings-section">
        <header>
          <h3><ServerCog size={18} /> 模型连接</h3>
          <p className="settings-hint">
            当前生效配置由环境变量或本地 settings 文件决定；本页面只读，
            写操作将在后续 M2 阶段启用（需 admin token + 验证）。
          </p>
        </header>

        <dl className="settings-list">
          <dt>预设</dt>
          <dd>
            {presets.length === 0 ? (
              <span className="muted">无</span>
            ) : (
              <ul className="settings-presets">
                {presets.map((p) => (
                  <li key={p.id} title={`${p.model_id}`}>
                    <code>{p.id}</code>
                  </li>
                ))}
              </ul>
            )}
          </dd>

          <dt>请求地址 (base_url)</dt>
          <dd><code>{model.base_url || <span className="muted">未配置</span>}</code></dd>

          <dt>模型名称 (model_id)</dt>
          <dd><code>{model.model_id || <span className="muted">未配置</span>}</code></dd>

          <dt>API Key</dt>
          <dd>
            {model.api_key_configured ? (
              <span className="key-configured">
                <KeyRound size={14} /> 已配置
              </span>
            ) : (
              <span className="key-missing">未配置</span>
            )}
          </dd>

          <dt>当前来源</dt>
          <dd>
            <span className={`source-badge source-${model.source}`}>
              {SOURCE_LABEL[model.source]}
            </span>
          </dd>

          <dt>修订版本</dt>
          <dd><code>{model.revision}</code></dd>

          {model.updated_at && (
            <>
              <dt>更新时间</dt>
              <dd><code>{model.updated_at}</code></dd>
            </>
          )}
        </dl>

        <div className="settings-disabled-note">
          <ShieldCheck size={14} />
          <span>
            配置修改 + 连通性测试在 M2 阶段开放。本页面当前只读。
          </span>
        </div>
      </section>

      {/* Storage Section */}
      <section className="settings-section">
        <header>
          <h3><ShieldCheck size={18} /> 秘密存储</h3>
        </header>
        <dl className="settings-list">
          <dt>持久化文件</dt>
          <dd>
            <code>{storage.path}</code>
            {storage.configured ? (
              <span className="status-ok">已存在</span>
            ) : (
              <span className="status-muted">未创建</span>
            )}
          </dd>

          <dt>POSIX 权限加固</dt>
          <dd>
            {storage.permission_hardened ? (
              <span className="status-ok">0600</span>
            ) : (
              <span className="status-warn">未加固（Windows 或权限错误）</span>
            )}
          </dd>
        </dl>
      </section>

      {/* MCP Status Section */}
      <section className="settings-section">
        <header>
          <h3><ServerCog size={18} /> MCP 状态</h3>
          <p className="settings-hint">
            只读视图。点击此处不会启动、重连或执行 MCP server。
          </p>
        </header>

        {mcpServers === null || mcpServers.length === 0 ? (
          <p className="empty">当前未配置或未发现 MCP server。</p>
        ) : (
          <table className="mcp-table">
            <thead>
              <tr>
                <th>名称</th>
                <th>传输</th>
                <th>状态</th>
                <th>工具数</th>
                <th>工具</th>
              </tr>
            </thead>
            <tbody>
              {mcpServers.map((s) => (
                <tr key={s.name}>
                  <td><code>{s.name}</code></td>
                  <td>{s.transport}</td>
                  <td>
                    <span className={`mcp-status mcp-status-${s.status}`}>
                      {s.status}
                    </span>
                  </td>
                  <td>{s.tool_count}</td>
                  <td className="mcp-tools">
                    {s.tools.length === 0
                      ? <span className="muted">—</span>
                      : s.tools.map((t) => <code key={t}>{t}</code>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}

export default SettingsPage;