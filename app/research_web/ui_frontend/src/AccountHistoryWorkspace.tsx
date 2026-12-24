import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Badge,
  Button,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  notifyToast,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import type {
  AccountHistoryWorkspaceProps,
  HarnessClientKind,
  MCPTokensListResponse,
  WorkspaceNoticeTone,
} from './workspace-types';
import './styles/phase3-ops-overlays.css';

function noticeTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

function historyStatusTone(status: string): Tone {
  if (['running', 'queued', 'pending', 'busy'].includes(status)) return 'info';
  if (['failed', 'error'].includes(status)) return 'danger';
  if (['waiting_approval', 'awaiting_approval', 'waiting_input'].includes(status)) return 'warning';
  if (status === 'completed') return 'success';
  return 'neutral';
}

function HistorySection({ props }: { props: AccountHistoryWorkspaceProps }) {
  const history = props.history;
  const view = history?.view || 'active';
  const mode = history?.mode || 'all';
  const filter = history?.filter || '';
  const sessions = history?.sessions || [];
  const busy = Boolean(history?.busy);

  const modeQuery = mode !== 'all' ? `mode=${mode}` : '';
  const activeHref = sanitizeHref(`#/history${modeQuery ? `?${modeQuery}` : ''}`);
  const deletedHref = sanitizeHref(`#/history?${modeQuery ? `${modeQuery}&` : ''}view=deleted`);
  const modeLabel = mode === 'claw' ? 'Claw' : mode === 'fingpt' ? 'FinGPT' : '';

  return (
    <div className="rwb-ops-stack" data-history-workspace="">
      <div className="rwb-sticky-page-head">
        <header className="page-header rwb-ops-header">
          <div>
            <span className="eyebrow">YOUR RESEARCH</span>
            <h1>{modeLabel ? `${modeLabel} 研究历史` : '研究历史'}</h1>
            <p className="muted">
              {view === 'deleted'
                ? '删除的会话保留 30 天，可恢复或立即永久删除。'
                : modeLabel
                  ? `所有 ${modeLabel} 会话，随时回来继续。`
                  : '所有 FinGPT 与 Claw 会话，随时回来继续。'}
            </p>
          </div>
          <RefreshButton
            size="sm"
            label="刷新"
            loading={Boolean(busy)}
            disabled={busy}
            data-refresh=""
            onClick={() => props.onAccountAction?.('refresh-history')}
          />
        </header>
      </div>

      {props.notices?.map((n, idx) => (
        <StatusBanner key={n.id || `history-notice-${idx}`} tone={noticeTone(n.tone)}>
          {n.text}
        </StatusBanner>
      ))}
      {history?.error ? <StatusBanner tone="danger">{history.error}</StatusBanner> : null}

      <nav className="history-tabs rwb-history-tabs" role="tablist" aria-label="研究历史视图">
        <a
          role="tab"
          href={activeHref}
          className={view === 'active' ? 'active' : undefined}
          aria-selected={view === 'active'}
          aria-current={view === 'active' ? 'page' : undefined}
          onClick={(e) => {
            if (props.onHistoryViewChange) {
              e.preventDefault();
              props.onHistoryViewChange('active');
            }
          }}
        >
          研究
        </a>
        <a
          role="tab"
          href={deletedHref}
          className={view === 'deleted' ? 'active' : undefined}
          aria-selected={view === 'deleted'}
          aria-current={view === 'deleted' ? 'page' : undefined}
          onClick={(e) => {
            if (props.onHistoryViewChange) {
              e.preventDefault();
              props.onHistoryViewChange('deleted');
            }
          }}
        >
          已删除
        </a>
      </nav>

      <div className="rwb-history-controls">
        <label className="search-box rwb-history-search">
          <ShellIcon name="search" />
          <input
            id="history-search"
            type="search"
            data-history-filter=""
            placeholder="搜索会话标题…"
            value={filter}
            aria-label={`搜索${modeLabel ? ` ${modeLabel}` : ''}研究历史`}
            onChange={(e) => props.onHistoryFilterChange?.(e.currentTarget.value)}
          />
          {filter ? (
            <button
              type="button"
              className="rwb-search-clear-btn"
              data-history-filter-clear=""
              aria-label="清空搜索"
              title="清空搜索"
              onClick={() => props.onHistoryFilterChange?.('')}
            >
              <span aria-hidden="true">×</span>
            </button>
          ) : null}
        </label>

        <Select
          aria-label="筛选研究模式"
          value={mode}
          onChange={(e) => {
            const nextMode = e.currentTarget.value as 'all' | 'fingpt' | 'claw';
            props.onHistoryModeChange?.(nextMode);
          }}
        >
          <option value="all">全部模式</option>
          {view === 'deleted' && <option value="fingpt">FinGPT</option>}
          <option value="claw">Claw</option>
        </Select>
      </div>

      <div id="history-results">
        {!sessions.length ? (
          <StateView
            variant="empty"
            title={
              filter
                ? '没有匹配的会话'
                : view === 'deleted'
                  ? '“已删除”中没有会话'
                  : `还没有${modeLabel ? ` ${modeLabel}` : ''}研究会话`
            }
            action={
              filter ? (
                <Button
                  size="sm"
                  data-history-clear-empty=""
                  onClick={() => props.onHistoryFilterChange?.('')}
                >
                  清空搜索
                </Button>
              ) : undefined
            }
          >
            <p>
              {filter
                ? '试试不同的关键词。'
                : view === 'deleted'
                  ? '删除的会话会在这里保留 30 天。'
                  : modeLabel
                    ? `从 ${modeLabel} 开始研究后，会话会自动保留。`
                    : '从 FinGPT 或 Claw 开始，研究历史会自动保留。'}
            </p>
          </StateView>
        ) : (
          <div className={`history-list${view === 'deleted' ? ' deleted-history' : ''}`}>
            {sessions.map((session) => {
              const safeSessionHref = sanitizeHref(session.href);
              const modeMark = session.mode === 'claw' ? 'C' : 'F';
              const modeSubtitle =
                session.mode === 'claw' ? 'Claw · 多 Agent' : 'FinGPT · 即时研究';
              if (view === 'deleted') {
                return (
                  <article key={session.id} className="history-row deleted-row">
                    <div className="rwb-history-deleted-info">
                      <span className={`session-mark ${session.mode === 'claw' ? 'claw' : ''}`}>
                        {modeMark}
                      </span>
                      <div>
                        <strong>{session.title}</strong>
                        <span className="muted small">
                          {modeSubtitle}
                          {session.retentionLabel ? ` · ${session.retentionLabel}` : ''}
                        </span>
                      </div>
                      {session.deletedAtLabel ? (
                        <time className="muted small">{session.deletedAtLabel}</time>
                      ) : null}
                    </div>
                    <div className="history-actions">
                      <Button
                        size="sm"
                        data-restore-session={session.id}
                        disabled={busy}
                        onClick={() => props.onRestoreSession?.(session.id)}
                      >
                        恢复
                      </Button>
                      <Button
                        size="sm"
                        variant="danger"
                        data-purge-session={session.id}
                        disabled={busy}
                        onClick={() => props.onPurgeSession?.(session.id)}
                      >
                        永久删除
                      </Button>
                    </div>
                  </article>
                );
              }
              return (
                <article key={session.id} className="history-row">
                  {safeSessionHref ? (
                    <a className="history-link" href={safeSessionHref}>
                      <span className={`session-mark ${session.mode === 'claw' ? 'claw' : ''}`}>
                        {modeMark}
                      </span>
                      <div>
                        <strong>{session.title}</strong>
                        <span className="muted small">
                          {modeSubtitle}
                          {session.model ? ` · ${session.model}` : ''}
                        </span>
                        {session.historyWarning ? (
                          <span className="session-history-warning small" role="status">
                            历史受限：{session.historyWarning}
                          </span>
                        ) : null}
                      </div>
                      <Badge tone={historyStatusTone(session.status)}>{session.statusLabel}</Badge>
                      <time>{session.updatedAtLabel || '时间未知'}</time>
                      <span aria-hidden="true">↗</span>
                    </a>
                  ) : (
                    <div className="history-link">
                      <span className={`session-mark ${session.mode === 'claw' ? 'claw' : ''}`}>
                        {modeMark}
                      </span>
                      <div>
                        <strong>{session.title}</strong>
                        <span className="muted small">{modeSubtitle}</span>
                      </div>
                      <Badge tone={historyStatusTone(session.status)}>{session.statusLabel}</Badge>
                      <time>{session.updatedAtLabel || '时间未知'}</time>
                      <span aria-hidden="true">·</span>
                    </div>
                  )}
                  <div className="history-actions">
                    <Button
                      size="sm"
                      data-rename-history={session.id}
                      title="重命名"
                      disabled={busy}
                      onClick={() => props.onRenameSession?.(session.id)}
                    >
                      重命名
                    </Button>
                    <Button
                      size="sm"
                      variant="danger"
                      data-delete-history={session.id}
                      title="移至已删除"
                      disabled={busy}
                      onClick={() => props.onDeleteSession?.(session.id)}
                    >
                      删除
                    </Button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

export function readBasePath(): string {
  const fromGlobal = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__;
  if (typeof fromGlobal === 'string' && /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(fromGlobal)) {
    return fromGlobal;
  }
  const meta =
    typeof document !== 'undefined' && typeof document.querySelector === 'function'
      ? document.querySelector('meta[name="rwb-base-path"]')?.getAttribute('content') || ''
      : '';
  return /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(meta) ? meta : '';
}

export function withBase(path: string): string {
  const base = readBasePath();
  if (!base || !path.startsWith('/') || path.startsWith('//')) return path;
  if (path === base || path.startsWith(`${base}/`)) return path;
  return `${base}${path}`;
}

interface BridgeCacheStats {
  entries?: number;
  bytes?: number;
  hits?: number;
  misses?: number;
  max_bytes?: number;
}

export interface BridgeDeviceItem {
  connected: boolean;
  client_id?: string | null;
  device_name?: string | null;
  device_role?: 'primary' | 'data' | 'compute' | string | null;
  client_version?: string | null;
  latest_version?: string | null;
  update_available?: boolean;
  host_platform?: string | null;
  mode?: string | null;
  sources: string[];
  cache_stats?: BridgeCacheStats | null;
  reports_mounted?: boolean;
  reports_root_name?: string | null;
  disk_free_bytes?: number | null;
  last_seen_at?: number | null;
  pending_jobs?: number;
}

export interface BridgeStatusData {
  connected: boolean;
  device_count?: number;
  primary_client_id?: string | null;
  client_id?: string | null;
  device_name?: string | null;
  device_role?: string | null;
  client_version?: string | null;
  latest_version?: string | null;
  update_available?: boolean;
  host_platform?: string | null;
  mode?: string | null;
  sources: string[];
  cache_stats?: BridgeCacheStats | null;
  reports_mounted?: boolean;
  reports_root_name?: string | null;
  disk_free_bytes?: number | null;
  last_seen_at?: number | null;
  devices?: BridgeDeviceItem[];
}

interface AccessTerminalItem {
  session_id: string;
  device_label: string;
  device_type: 'mobile' | 'tablet' | 'desktop' | 'unknown' | string;
  created_at: number;
  last_seen_at: number;
  expires_at: number;
  is_current: boolean;
}

interface BridgeSourceDiagItem {
  ready: boolean;
  code: string;
  detail: string;
}

export interface BridgeDiagnoseData {
  client_version?: string;
  device_name?: string;
  device_role?: string;
  executed_by?: {
    client_id?: string;
    device_name?: string;
    device_role?: string;
    host_platform?: string;
  };
  sources?: string[];
  diagnostics?: Record<string, BridgeSourceDiagItem>;
  cache_stats?: BridgeCacheStats | null;
  reports?: { mounted?: boolean; root_name?: string | null; detail?: string };
}

interface MCPTokenItem {
  id: string;
  label: string;
  token_prefix: string;
  created_at: number | string;
  expires_at?: number | string | null;
  last_used_at?: number | string | null;
  revoked: boolean;
}

function parseTimestampSec(ts?: number | string | null): number | null {
  if (ts === null || ts === undefined || ts === '') return null;
  if (typeof ts === 'number') {
    if (!Number.isFinite(ts) || ts <= 0) return null;
    return ts > 1e12 ? ts / 1000 : ts;
  }
  const numeric = Number(ts);
  if (Number.isFinite(numeric) && numeric > 0) {
    return numeric > 1e12 ? numeric / 1000 : numeric;
  }
  const parsed = Date.parse(String(ts));
  return Number.isFinite(parsed) && parsed > 0 ? parsed / 1000 : null;
}

function formatRelativeTime(ts?: number | string | null): string {
  const sec = parseTimestampSec(ts);
  if (sec === null) return '未使用';
  const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - sec));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)} 小时前`;
  if (diffSec < 86400 * 30) return `${Math.floor(diffSec / 86400)} 天前`;
  try {
    const d = new Date(sec * 1000);
    if (Number.isNaN(d.getTime())) return '—';
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${m}-${day}`;
  } catch {
    return '—';
  }
}

function formatFullTime(ts?: number | string | null): string {
  const sec = parseTimestampSec(ts);
  if (sec === null) return '尚未使用';
  try {
    const d = new Date(sec * 1000);
    return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString();
  } catch {
    return '—';
  }
}

function formatBridgeBytes(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function detectClientOs(): 'macos' | 'windows' {
  if (typeof navigator === 'undefined') return 'macos';
  const ua = `${navigator.platform || ''} ${navigator.userAgent || ''}`.toLowerCase();
  return ua.includes('win') ? 'windows' : 'macos';
}

export function buildOneLineInstallCommand(
  os: 'macos' | 'windows',
  publicOrigin: string,
  token: string,
  deviceName = '',
  deviceRole: 'primary' | 'data' | 'compute' = 'data',
  installDir = '',
): string {
  const safeName = deviceName.replace(/[^A-Za-z0-9._\u4e00-\u9fa5 -]/g, '').trim().slice(0, 48);
  const safeRole = ['primary', 'data', 'compute'].includes(deviceRole) ? deviceRole : 'data';
  const pickInstallDir = installDir === '__PICK__';
  const safeDir = pickInstallDir
    ? ''
    : installDir.replace(/[\r\n\x00"'`$&|<>%!]/g, '').trim().slice(0, 120);
  if (os === 'windows') {
    const psQuote = (value: string) => `'${value.replace(/'/g, "''")}'`;
    const psParts = [
      `$env:RWB_URL=${psQuote(publicOrigin)}`,
      `$env:RWB_TOKEN=${psQuote(token)}`,
    ];
    if (pickInstallDir) psParts.push(`$env:RWB_HOME_PICK='1'`);
    else if (safeDir) psParts.push(`$env:RWB_HOME=${psQuote(safeDir)}`);
    if (safeName) psParts.push(`$env:RWB_BRIDGE_DEVICE_NAME=${psQuote(safeName)}`);
    if (safeRole !== 'data') psParts.push(`$env:RWB_BRIDGE_DEVICE_ROLE=${psQuote(safeRole)}`);
    const scriptUrl = `${publicOrigin}/api/server/data-bridge/install.ps1`;
    psParts.push(`irm -Headers @{Authorization="Bearer $env:RWB_TOKEN"} ${psQuote(scriptUrl)} | iex`);
    return psParts.join('; ');
  }
  const shQuote = (value: string) => `'${value.replace(/'/g, "'\\''")}'`;
  const shParts = [
    `export RWB_URL=${shQuote(publicOrigin)}`,
    `export RWB_TOKEN=${shQuote(token)}`,
  ];
  if (pickInstallDir) shParts.push(`export RWB_HOME_PICK='1'`);
  else if (safeDir) shParts.push(`export RWB_HOME=${shQuote(safeDir)}`);
  if (safeName) shParts.push(`export RWB_BRIDGE_DEVICE_NAME=${shQuote(safeName)}`);
  if (safeRole !== 'data') shParts.push(`export RWB_BRIDGE_DEVICE_ROLE=${shQuote(safeRole)}`);
  const scriptUrl = `${publicOrigin}/api/server/data-bridge/install.sh`;
  shParts.push(`curl -fsSL -H "Authorization: Bearer $RWB_TOKEN" ${shQuote(scriptUrl)} | bash`);
  return `(${shParts.join('; ')})`;
}

function formatDeviceRole(role?: string | null): string {
  const low = (role || '').toLowerCase();
  if (low === 'primary') return '主节点';
  if (low === 'compute') return '计算节点';
  return '数据节点';
}

function formatDeviceType(type?: string | null): string {
  const low = (type || '').toLowerCase();
  if (low === 'mobile') return '手机';
  if (low === 'tablet') return '平板';
  if (low === 'desktop') return '电脑';
  return '终端';
}

export function resolveBridgeDevices(bridge: BridgeStatusData | null): BridgeDeviceItem[] {
  if (!bridge) return [];
  if (Array.isArray(bridge.devices) && bridge.devices.length > 0) {
    return bridge.devices;
  }
  if (bridge.connected && bridge.client_id) {
    return [
      {
        connected: true,
        client_id: bridge.client_id,
        device_name: bridge.device_name || bridge.client_id,
        device_role: bridge.device_role || 'data',
        client_version: bridge.client_version,
        latest_version: bridge.latest_version,
        update_available: bridge.update_available,
        host_platform: bridge.host_platform,
        mode: bridge.mode,
        sources: Array.isArray(bridge.sources) ? bridge.sources : [],
        cache_stats: bridge.cache_stats,
        reports_mounted: bridge.reports_mounted,
        reports_root_name: bridge.reports_root_name,
        last_seen_at: bridge.last_seen_at,
      },
    ];
  }
  return [];
}

const LOCAL_BRIDGE_SOURCE_CATALOG: ReadonlyArray<{
  id: string;
  name: string;
  hint: string;
}> = [
  { id: 'wind', name: 'Wind 万得', hint: '在本机打开并登录个人 Wind 终端（Windows / macOS）后自动识别' },
  { id: 'tinysoft', name: 'TinySoft 天软', hint: '启动包已内置 cjpy，在本机 ~/.rwb-bridge.env 添加 CJ_KEY 后重启即可' },
  { id: 'akshare', name: 'AKShare 公开行情', hint: '启动包首次运行自动通过国内镜像安装' },
  { id: 'baostock', name: 'BaoStock 历史数据', hint: '启动包首次运行自动通过国内镜像安装' },
  { id: 'eastmoney_fund', name: '东方财富基金', hint: '无需额外依赖，通过你本机网络直连' },
  { id: 'cls', name: '财联社快讯', hint: '无需额外依赖，通过你本机网络直连' },
  { id: 'tushare', name: 'Tushare Pro', hint: '按需在 ~/.rwb-bridge.env 添加 TUSHARE_TOKEN 后启用' },
];

export function formatPlatform(platform?: string | null): string {
  if (!platform) return '';
  const low = platform.toLowerCase();
  if (low === 'windows' || low === 'win32') return 'Windows';
  if (low === 'darwin' || low === 'macos') return 'macOS';
  if (low === 'linux') return 'Linux';
  return platform;
}

function showToast(message: string, tone: 'info' | 'success' | 'warning' | 'error' = 'info'): boolean {
  const api = (
    globalThis as {
      __RWB_TOAST__?: { show?: (msg: string, opts?: { tone?: string }) => void };
    }
  ).__RWB_TOAST__;
  if (api && typeof api.show === 'function') {
    api.show(message, { tone });
    return true;
  }
  return false;
}

export function AccessTerminalsPanel({
  refreshTick = 0,
  onCountChange,
}: {
  refreshTick?: number;
  onCountChange?: (count: number) => void;
}) {
  const [sessions, setSessions] = useState<AccessTerminalItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ tone: Tone; text: string } | null>(null);
  const onCountChangeRef = useRef(onCountChange);
  onCountChangeRef.current = onCountChange;
  const abortRef = useRef<AbortController | null>(null);
  const reqGenRef = useRef(0);

  const loadSessions = useCallback(async () => {
    if (typeof fetch !== 'function') return;
    abortRef.current?.abort();
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    abortRef.current = controller;
    const reqGen = ++reqGenRef.current;
    setLoading(true);
    try {
      const res = await fetch(withBase('/api/server/me/sessions'), {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(controller ? { signal: controller.signal } : {}),
      });
      if (reqGen !== reqGenRef.current || controller?.signal.aborted) return;
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: '读取在线访问终端失败，请稍后重试。' });
        return;
      }
      const data = (await res.json()) as { items?: AccessTerminalItem[]; active_sessions?: number };
      if (reqGen !== reqGenRef.current || controller?.signal.aborted) return;
      const list = Array.isArray(data.items) ? data.items : [];
      setSessions(list);
      onCountChangeRef.current?.(
        typeof data.active_sessions === 'number' ? data.active_sessions : list.length,
      );
    } catch (err) {
      if (
        reqGen !== reqGenRef.current ||
        controller?.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      setFeedback({ tone: 'danger', text: '读取在线访问终端失败，请稍后重试。' });
    } finally {
      if (reqGen === reqGenRef.current) {
        abortRef.current = null;
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadSessions();
    return () => {
      abortRef.current?.abort();
      abortRef.current = null;
      reqGenRef.current += 1;
    };
  }, [loadSessions, refreshTick]);

  const handleRevokeOne = async (sessionId: string) => {
    if (revokingId) return;
    setRevokingId(sessionId);
    setFeedback(null);
    try {
      const res = await fetch(withBase(`/api/server/me/sessions/${encodeURIComponent(sessionId)}`), {
        method: 'DELETE',
        credentials: 'same-origin',
      });
      const body = (await res.json().catch(() => ({}))) as {
        active_sessions?: number;
        error?: { message?: string };
      };
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: body.error?.message || '下线该终端失败，请重试。' });
        return;
      }
      if (!showToast('已下线指定终端会话', 'info')) {
        setFeedback({ tone: 'info', text: '已下线指定终端会话。' });
      }
      await loadSessions();
    } catch {
      setFeedback({ tone: 'danger', text: '下线该终端失败，请检查网络连接。' });
    } finally {
      setRevokingId(null);
    }
  };

  return (
    <section
      className="rwb-acct-group"
      aria-label="访问终端（已登录浏览器）"
      data-account-access-terminals=""
    >
      <div className="rwb-acct-group-head">
        <div className="rwb-terminal-head-left">
          <h2 className="rwb-acct-group-title">访问终端（已登录浏览器）</h2>
          {sessions.length > 0 ? (
            <span className="rwb-terminal-count">{sessions.length} 台</span>
          ) : null}
        </div>
        <RefreshButton loading={loading} onClick={() => void loadSessions()} />
      </div>
      {feedback ? (
        <StatusBanner tone={feedback.tone} onDismiss={() => setFeedback(null)}>
          {feedback.text}
        </StatusBanner>
      ) : null}
      <div className="rwb-acct-card rwb-device-list rwb-terminal-list">
        {sessions.length === 0 ? (
          loading ? (
            <StateView variant="loading" title="正在读取在线访问终端…" />
          ) : (
            <div className="rwb-acct-row">
              <div className="rwb-acct-meta">暂无其他活跃终端记录。</div>
            </div>
          )
        ) : (
          sessions.map((item) => (
            <div
              key={item.session_id}
              className={`rwb-acct-row rwb-device-item rwb-terminal-item${item.is_current ? ' is-current' : ''}`}
              data-terminal-session={item.session_id}
            >
              <div className="rwb-acct-row-main rwb-terminal-main">
                <div className="rwb-acct-row-title rwb-terminal-title">
                  <span className="rwb-terminal-name">{item.device_label}</span>
                  <Badge size="sm" tone={item.is_current ? 'success' : 'neutral'}>
                    {item.is_current ? '当前设备' : formatDeviceType(item.device_type)}
                  </Badge>
                </div>
                <div
                  className="rwb-acct-meta rwb-terminal-meta"
                  data-tooltip={`登录：${formatFullTime(item.created_at)} · 最近活跃：${formatFullTime(item.last_seen_at)}`}
                >
                  最近活跃 {formatRelativeTime(item.last_seen_at)} · 登录于{' '}
                  {formatRelativeTime(item.created_at)}
                </div>
              </div>
              <div className="rwb-acct-row-right rwb-terminal-actions">
                {item.is_current ? (
                  <span className="rwb-terminal-current-note">本机当前</span>
                ) : (
                  <button
                    type="button"
                    className="rwb-acct-revoke"
                    data-revoke-terminal={item.session_id}
                    disabled={revokingId === item.session_id}
                    onClick={() => void handleRevokeOne(item.session_id)}
                  >
                    {revokingId === item.session_id ? '下线中…' : '下线'}
                  </button>
                )}
              </div>
            </div>
          ))
        )}
      </div>
      {sessions.some((s) => s.device_type === 'unknown') ? (
        <p className="rwb-acct-meta rwb-terminal-hint">
          早于升级前登录的会话在对应设备刷新一次页面后将自动补全设备与浏览器名称。
        </p>
      ) : null}
    </section>
  );
}

export function TenantLocalDataSourcesPanel({ mcpEnabled }: { mcpEnabled: boolean }) {
  const [bridge, setBridge] = useState<BridgeStatusData | null>(null);
  const [loading, setLoading] = useState(false);
  const [osTab, setOsTab] = useState<'macos' | 'windows'>(() => detectClientOs());
  const [deviceNameInput, setDeviceNameInput] = useState('');
  const [deviceRoleInput, setDeviceRoleInput] = useState<'primary' | 'data' | 'compute'>('data');
  const [generatingCmd, setGeneratingCmd] = useState(false);
  const [installCmd, setInstallCmd] = useState<string | null>(null);
  const [clearingDeviceId, setClearingDeviceId] = useState<string | null>(null);
  const [diagnosingDeviceId, setDiagnosingDeviceId] = useState<string | null>(null);
  const [disconnectingDeviceId, setDisconnectingDeviceId] = useState<string | null>(null);
  const [diagnosis, setDiagnosis] = useState<BridgeDiagnoseData | null>(null);
  const [feedback, setFeedback] = useState<{ tone: Tone; text: string } | null>(null);
  const statusAbortRef = useRef<AbortController | null>(null);
  const statusReqGenRef = useRef(0);

  const loadStatus = useCallback(async () => {
    if (typeof fetch !== 'function') return;
    statusAbortRef.current?.abort();
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    statusAbortRef.current = controller;
    const reqGen = ++statusReqGenRef.current;
    setLoading(true);
    try {
      const res = await fetch(withBase('/api/server/data-bridge/status'), {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(controller ? { signal: controller.signal } : {}),
      });
      if (reqGen !== statusReqGenRef.current || controller?.signal.aborted) return;
      if (res.ok) {
        const data = (await res.json()) as BridgeStatusData;
        if (reqGen !== statusReqGenRef.current || controller?.signal.aborted) return;
        setBridge(data);
      }
    } catch (err) {
      if (
        reqGen !== statusReqGenRef.current ||
        controller?.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      setFeedback({ tone: 'danger', text: '读取本机数据源状态失败，请稍后重试。' });
    } finally {
      if (reqGen === statusReqGenRef.current) {
        statusAbortRef.current = null;
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadStatus();
    return () => {
      statusAbortRef.current?.abort();
      statusAbortRef.current = null;
      statusReqGenRef.current += 1;
    };
  }, [loadStatus]);

  const publicOrigin =
    typeof window !== 'undefined' && window.location?.origin
      ? `${window.location.origin}${readBasePath()}`
      : '';
  const bundleHref = sanitizeHref(withBase('/api/server/data-bridge/client-bundle'));
  const devices = resolveBridgeDevices(bridge);
  const connected = Boolean(bridge?.connected) && devices.length > 0;
  const sources = Array.isArray(bridge?.sources) ? bridge.sources : [];
  const sourceSet = new Set(sources);
  const platformLabel = formatPlatform(bridge?.host_platform);
  const cacheStats = bridge?.cache_stats || null;
  const clearingCache = clearingDeviceId !== null;
  const diagnosing = diagnosingDeviceId !== null;

  const handleGenerateAndCopyCmd = async () => {
    if (!mcpEnabled || generatingCmd || !publicOrigin) return;
    setGeneratingCmd(true);
    setFeedback(null);
    try {
      const cleanName = deviceNameInput.trim();
      const res = await fetch(withBase('/api/server/me/mcp-tokens'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          label:
            cleanName ||
            (osTab === 'windows' ? 'Windows 本机数据源' : 'macOS 本机数据源'),
        }),
      });
      const body = (await res.json()) as { token?: string; error?: { message?: string } };
      if (!res.ok || !body.token) {
        setFeedback({ tone: 'danger', text: body.error?.message || '生成一键安装命令失败，请重试。' });
        return;
      }
      const cmd = buildOneLineInstallCommand(
        osTab,
        publicOrigin,
        body.token,
        cleanName,
        deviceRoleInput,
      );
      setInstallCmd(cmd);
      try {
        await navigator.clipboard.writeText(cmd);
        if (!showToast('一键安装命令已复制，请粘贴到终端回车执行。', 'success')) {
          setFeedback({ tone: 'success', text: '一键安装命令已复制，请粘贴到终端回车执行。' });
        }
      } catch {
        setFeedback({ tone: 'info', text: '已生成一键安装命令，请点击下方命令框手动复制。' });
      }
    } catch {
      setFeedback({ tone: 'danger', text: '生成一键安装命令失败，请检查网络。' });
    } finally {
      setGeneratingCmd(false);
    }
  };

  const handleClearLocalCache = async (targetClientId?: string | null) => {
    if (!connected || clearingCache) return;
    const key = targetClientId || '__default__';
    setClearingDeviceId(key);
    setFeedback(null);
    try {
      const qs = targetClientId ? `?client_id=${encodeURIComponent(targetClientId)}` : '';
      const res = await fetch(withBase(`/api/server/data-bridge/clear-cache${qs}`), {
        method: 'POST',
        credentials: 'same-origin',
      });
      const body = (await res.json().catch(() => ({}))) as {
        cleared?: number;
        cache_stats?: BridgeCacheStats | null;
        executed_by?: { device_name?: string };
        error?: { message?: string };
      };
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: body.error?.message || '清空本机缓存失败，请确认设备在线。' });
        return;
      }
      void loadStatus();
      const targetLabel = body.executed_by?.device_name ? `（${body.executed_by.device_name}）` : '';
      const msg = `已清空本机缓存${targetLabel}（共清除 ${body.cleared ?? 0} 条）。`;
      if (!showToast(msg, 'success')) {
        setFeedback({ tone: 'success', text: msg });
      }
    } catch {
      setFeedback({ tone: 'danger', text: '清空本机缓存失败，请检查网络连接。' });
    } finally {
      setClearingDeviceId(null);
    }
  };

  const handleDiagnoseSources = async (targetClientId?: string | null) => {
    if (!connected || diagnosing) return;
    const key = targetClientId || '__default__';
    setDiagnosingDeviceId(key);
    setFeedback(null);
    try {
      const qs = targetClientId ? `?client_id=${encodeURIComponent(targetClientId)}` : '';
      const res = await fetch(withBase(`/api/server/data-bridge/diagnose${qs}`), {
        method: 'POST',
        credentials: 'same-origin',
      });
      const body = (await res.json().catch(() => ({}))) as BridgeDiagnoseData & {
        error?: { message?: string };
      };
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: body.error?.message || '本机测源失败，请确认设备在线。' });
        return;
      }
      setDiagnosis(body);
      void loadStatus();
      const readyCount = Array.isArray(body.sources) ? body.sources.length : sources.length;
      const devLabel = body.executed_by?.device_name ? `（${body.executed_by.device_name}）` : '';
      const msg = `已完成设备测源${devLabel}：${readyCount} 个数据源就绪。`;
      if (!showToast(msg, 'success')) {
        setFeedback({ tone: 'success', text: msg });
      }
    } catch {
      setFeedback({ tone: 'danger', text: '本机测源失败，请检查网络连接。' });
    } finally {
      setDiagnosingDeviceId(null);
    }
  };

  const handleDisconnectDevice = async (clientId: string, deviceLabel: string) => {
    if (!clientId || disconnectingDeviceId) return;
    setDisconnectingDeviceId(clientId);
    setFeedback(null);
    try {
      const res = await fetch(
        withBase(`/api/server/data-bridge/devices/${encodeURIComponent(clientId)}/disconnect`),
        {
          method: 'POST',
          credentials: 'same-origin',
        },
      );
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: `断开 ${deviceLabel} 失败，请稍后重试。` });
        return;
      }
      const msg = `已断开设备「${deviceLabel}」连接。`;
      if (!showToast(msg, 'info')) {
        setFeedback({ tone: 'info', text: msg });
      }
      await loadStatus();
    } catch {
      setFeedback({ tone: 'danger', text: '断开设备失败，请检查网络连接。' });
    } finally {
      setDisconnectingDeviceId(null);
    }
  };

  const extraSources = sources.filter(
    (id) => !LOCAL_BRIDGE_SOURCE_CATALOG.some((item) => item.id === id),
  );

  return (
    <div className="rwb-settings-stack" data-tenant-local-data-sources="true">
      {feedback ? (
        <StatusBanner tone={feedback.tone} onDismiss={() => setFeedback(null)}>
          {feedback.text}
        </StatusBanner>
      ) : null}

      {connected && bridge?.update_available ? (
        <StatusBanner
          tone="info"
          title="发现新版启动包"
          actions={
            bundleHref ? (
              <a
                className="rwb-acct-accent-btn"
                href={bundleHref}
                download="rwb-local-data-bridge.zip"
              >
                下载 v{bridge.latest_version}
              </a>
            ) : null
          }
        >
          当前本机桥接为 {bridge.client_version ? `v${bridge.client_version}` : '旧版本'}，服务端最新 v
          {bridge.latest_version}（支持开机自启与远程测源/清缓存）。
        </StatusBanner>
      ) : null}

      <section className="rwb-acct-group" aria-label="本机数据源与多设备连接" data-account-data-bridge="">
        <div className="rwb-acct-group-head">
          <h2 className="rwb-acct-group-title">本机数据源与多设备协同</h2>
          <RefreshButton loading={loading} onClick={() => void loadStatus()} />
        </div>
        <div className="rwb-acct-card">
          <div className="rwb-acct-row">
            <div className="rwb-acct-row-main">
              <div className="rwb-acct-row-title">
                <Badge tone={connected ? 'success' : 'warning'}>
                  {connected ? `已连接 · ${devices.length} 台设备` : '未连接'}
                </Badge>
                {connected ? (
                  <span className="rwb-acct-meta rwb-acct-mono">
                    {platformLabel ? `${platformLabel} · ` : ''}
                    {sources.length} 源就绪
                    {bridge?.client_version ? ` · v${bridge.client_version}` : ''}
                  </span>
                ) : null}
              </div>
              <div className="rwb-acct-meta">
                {connected
                  ? cacheStats
                    ? `网站入口在线 · 主节点缓存：${cacheStats.entries ?? 0} 条 · ${formatBridgeBytes(cacheStats.bytes)}（命中 ${cacheStats.hits ?? 0} 次，多设备按能力自动路由且互不干扰）`
                    : '网站入口在线 · 多台本人设备可同时在线并按数据源/研报挂载能力路由，不与其他账号共享。'
                  : '网站入口在线 · 暂无个人设备节点连接（当前仅可浏览获准共享存量，绝不会代用管理员账号）。'}
              </div>
            </div>
            <div className="rwb-acct-row-right">
              {connected ? (
                <>
                  <button
                    type="button"
                    className="rwb-sp-btn"
                    disabled={diagnosing}
                    onClick={() => void handleDiagnoseSources()}
                    data-bridge-diagnose=""
                  >
                    {diagnosing ? '测源中…' : '一键测源'}
                  </button>
                  <button
                    type="button"
                    className="rwb-sp-btn"
                    disabled={clearingCache}
                    onClick={() => void handleClearLocalCache()}
                    data-bridge-clear-cache=""
                  >
                    {clearingCache ? '清空中…' : '清本机缓存'}
                  </button>
                </>
              ) : null}
              {bundleHref ? (
                <a
                  className={connected ? 'rwb-sp-btn' : 'rwb-acct-accent-btn'}
                  href={bundleHref}
                  download="rwb-local-data-bridge.zip"
                  data-bridge-download=""
                >
                  下载启动包
                </a>
              ) : null}
            </div>
          </div>

          {devices.length > 0 ? (
            <div className="rwb-device-list" data-bridge-device-list="">
              {devices.map((dev) => {
                const cid = dev.client_id || '';
                const label = dev.device_name || cid;
                const devSources = Array.isArray(dev.sources) ? dev.sources : [];
                const devPlat = formatPlatform(dev.host_platform);
                return (
                  <div key={cid} className="rwb-acct-row rwb-device-item" data-bridge-device={cid}>
                    <div className="rwb-acct-row-main">
                      <div className="rwb-acct-row-title">
                        <span>{label}</span>
                        <Badge tone={dev.device_role === 'primary' ? 'success' : 'neutral'}>
                          {formatDeviceRole(dev.device_role)}
                        </Badge>
                        {dev.reports_mounted ? (
                          <Badge tone="info">
                            研报：{dev.reports_root_name || '已挂载'}
                          </Badge>
                        ) : null}
                      </div>
                      <div
                        className="rwb-acct-meta rwb-acct-mono"
                        data-tooltip={`${cid} · ${devSources.join(', ')}`}
                      >
                        {devPlat ? `${devPlat} · ` : ''}
                        {devSources.length} 源
                        {dev.client_version ? ` · v${dev.client_version}` : ''}
                        {dev.last_seen_at ? ` · 心跳 ${formatRelativeTime(dev.last_seen_at)}` : ''}
                        {dev.cache_stats
                          ? ` · 缓存 ${dev.cache_stats.entries ?? 0} 条/${formatBridgeBytes(dev.cache_stats.bytes)}`
                          : ''}
                      </div>
                    </div>
                    <div className="rwb-acct-row-right">
                      <button
                        type="button"
                        className="rwb-sp-btn"
                        disabled={diagnosing}
                        onClick={() => void handleDiagnoseSources(cid)}
                        data-bridge-device-diagnose={cid}
                      >
                        {diagnosingDeviceId === cid ? '测源中…' : '测源'}
                      </button>
                      <button
                        type="button"
                        className="rwb-sp-btn"
                        disabled={clearingCache}
                        onClick={() => void handleClearLocalCache(cid)}
                        data-bridge-device-clear={cid}
                      >
                        {clearingDeviceId === cid ? '清空中…' : '清缓存'}
                      </button>
                      <button
                        type="button"
                        className="rwb-acct-revoke"
                        disabled={disconnectingDeviceId === cid}
                        onClick={() => void handleDisconnectDevice(cid, label)}
                        data-bridge-device-disconnect={cid}
                      >
                        {disconnectingDeviceId === cid ? '断开中…' : '断开'}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : null}

          <div className="rwb-acct-row">
            <div className="rwb-acct-row-main">
              <div className="rwb-acct-row-title">
                <span>接入新设备（一键终端命令）</span>
                <div className="rwb-acct-os-tabs" role="tablist" aria-label="选择系统">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={osTab === 'macos'}
                    className={`rwb-acct-os-tab${osTab === 'macos' ? ' is-active' : ''}`}
                    onClick={() => {
                      setOsTab('macos');
                      setInstallCmd(null);
                    }}
                  >
                    macOS
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={osTab === 'windows'}
                    className={`rwb-acct-os-tab${osTab === 'windows' ? ' is-active' : ''}`}
                    onClick={() => {
                      setOsTab('windows');
                      setInstallCmd(null);
                    }}
                  >
                    Windows
                  </button>
                </div>
              </div>
              <div className="rwb-device-inputs">
                <input
                  type="text"
                  className="rwb-acct-input"
                  value={deviceNameInput}
                  maxLength={48}
                  placeholder="可选设备名（如：MacBook-Pro / Mac-mini）"
                  aria-label="设备名称"
                  onChange={(e) => {
                    setDeviceNameInput(e.currentTarget.value);
                    setInstallCmd(null);
                  }}
                />
                <Select
                  aria-label="设备角色"
                  value={deviceRoleInput}
                  onChange={(e) => {
                    setDeviceRoleInput(e.currentTarget.value as 'primary' | 'data' | 'compute');
                    setInstallCmd(null);
                  }}
                >
                  <option value="data">数据节点</option>
                  <option value="primary">主节点</option>
                  <option value="compute">计算节点</option>
                </Select>
              </div>
              <div className="rwb-acct-meta">
                {osTab === 'macos'
                  ? '支持多台 Mac 同时在线不互踢：打开「终端」粘贴回车即可后台常驻。'
                  : '打开 Windows PowerShell 粘贴回车即可，自动创建虚拟环境并后台常驻。'}
              </div>
            </div>
            <div className="rwb-acct-row-right">
              <button
                type="button"
                className="rwb-acct-accent-btn"
                disabled={!mcpEnabled || generatingCmd}
                onClick={() => void handleGenerateAndCopyCmd()}
                data-bridge-copy-cmd=""
              >
                {generatingCmd ? '生成中…' : `复制 ${osTab === 'macos' ? 'macOS' : 'Windows'} 一键命令`}
              </button>
            </div>
          </div>

          {installCmd ? (
            <div className="rwb-acct-create">
              <code className="rwb-acct-cmd-box">{installCmd}</code>
              <div className="rwb-acct-meta">
                已为你签发一条永久个人令牌并嵌入上述命令（可在「设置 → 账号 → 个人令牌」随时吊销）。
              </div>
            </div>
          ) : null}
        </div>
      </section>

      <section className="rwb-acct-group" aria-label="本机数据源清单">
        <div className="rwb-acct-group-head">
          <h2 className="rwb-acct-group-title">本机数据源清单（每账号完全隔离）</h2>
        </div>
        <div className="rwb-acct-card">
          {LOCAL_BRIDGE_SOURCE_CATALOG.map((item) => {
            const diag = diagnosis?.diagnostics?.[item.id];
            const ready = diag ? Boolean(diag.ready) : connected && sourceSet.has(item.id);
            const detailText = diag?.detail || item.hint;
            return (
              <div key={item.id} className="rwb-acct-row">
                <div className="rwb-acct-row-main">
                  <div className="rwb-acct-row-title">
                    <span>{item.name}</span>
                    <span className="rwb-acct-meta rwb-acct-mono">{item.id}</span>
                  </div>
                  <div className="rwb-acct-meta" data-tooltip={detailText}>
                    {detailText}
                  </div>
                </div>
                <div className="rwb-acct-row-right">
                  <span className={`rwb-acct-source-pill${ready ? ' is-ready' : ''}`}>
                    <span className={`rwb-acct-dot${ready ? ' is-online' : ''}`} aria-hidden="true" />
                    {ready ? '已就绪' : connected ? '未检测到' : '待连接'}
                  </span>
                </div>
              </div>
            );
          })}
          {extraSources.map((sourceId) => (
            <div key={sourceId} className="rwb-acct-row">
              <div className="rwb-acct-row-main">
                <div className="rwb-acct-row-title">
                  <span className="rwb-acct-mono">{sourceId}</span>
                </div>
                <div className="rwb-acct-meta">由本机桥接上报的自定义数据源</div>
              </div>
              <div className="rwb-acct-row-right">
                <span className="rwb-acct-source-pill is-ready">
                  <span className="rwb-acct-dot is-online" aria-hidden="true" />
                  已就绪
                </span>
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

export function formatCompactRelative(ts?: number | string | null): string {
  const sec = parseTimestampSec(ts);
  if (sec === null) return '';
  const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - sec));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m 前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h 前`;
  return `${Math.floor(diffSec / 86400)}d 前`;
}

export function buildHarnessSnippet(
  client: HarnessClientKind,
  endpointUrl: string,
  token: string,
): string {
  const resolvedUrl = endpointUrl || '/mcp/harness';
  const resolvedToken = token || '<YOUR_RWB_MCP_TOKEN>';
  if (client === 'codex') {
    return `codex mcp add rwb --url ${resolvedUrl} --bearer-token ${resolvedToken}`;
  }
  if (client === 'cursor') {
    return JSON.stringify(
      {
        mcpServers: {
          rwb: {
            url: resolvedUrl,
            headers: {
              Authorization: `Bearer ${resolvedToken}`,
            },
          },
        },
      },
      null,
      2,
    );
  }
  return `claude mcp add --transport http rwb ${resolvedUrl} --header "Authorization: Bearer ${resolvedToken}"`;
}

const HARNESS_CLIENT_OPTIONS: ReadonlyArray<{ value: HarnessClientKind; label: string }> = [
  { value: 'claude', label: 'Claude Code' },
  { value: 'codex', label: 'Codex' },
  { value: 'cursor', label: 'Cursor' },
];

export function HarnessOnboardingPanel({
  allowed = true,
  endpointUrl,
  lastConnectedAt,
  lastClientHint,
  tokenInMemory,
  onCreateTokenClick,
  showTokenLink = false,
}: {
  allowed?: boolean;
  endpointUrl: string;
  lastConnectedAt?: number | null;
  lastClientHint?: string | null;
  tokenInMemory?: string | null;
  onCreateTokenClick?: () => void;
  showTokenLink?: boolean;
}) {
  const [client, setClient] = useState<HarnessClientKind>('claude');
  const [copied, setCopied] = useState(false);

  if (allowed === false) {
    return (
      <StatusBanner tone="warning">
        管理员已关闭外部 Harness / MCP 接入（仅本机数据源 PAT 仍可用）
      </StatusBanner>
    );
  }

  const relTime = formatCompactRelative(lastConnectedAt);
  const connected = Boolean(relTime);
  const connLabel = connected
    ? `已接入 · 最近 ${relTime}${lastClientHint ? ` · ${lastClientHint}` : ''}`
    : '未检测到调用';
  const snippet = buildHarnessSnippet(client, endpointUrl, tokenInMemory || '<YOUR_RWB_MCP_TOKEN>');

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(snippet);
      setCopied(true);
      globalThis.setTimeout(() => setCopied(false), 1600);
      notifyToast('接入命令已复制', { tone: 'success', duration: 2200, dedupeKey: 'harness-copy' });
    } catch {
      notifyToast('剪贴板不可用，请手动复制', { tone: 'warning' });
    }
  };

  return (
    <div className="rwb-harness-panel" data-harness-onboarding-panel="">
      <div className="rwb-harness-top">
        <SegmentedControl
          label="选择外部 Agent"
          hideLegend
          gliding
          size="sm"
          value={client}
          options={HARNESS_CLIENT_OPTIONS}
          onChange={(next) => setClient(next as HarnessClientKind)}
        />
        <span
          className={`rwb-harness-conn-pill${connected ? ' is-connected' : ''}`}
          data-harness-connection={connected ? 'connected' : 'idle'}
          role="status"
        >
          <span className={`rwb-acct-dot${connected ? ' is-online' : ''}`} aria-hidden="true" />
          <span>{connLabel}</span>
        </span>
      </div>

      <pre className="rwb-harness-code">
        <code>{snippet}</code>
      </pre>

      <div className="rwb-harness-actions">
        <span className="rwb-acct-meta">
          {tokenInMemory
            ? '已自动填入当前新建令牌（仅本次展示，不会保存本地）'
            : client === 'cursor'
              ? '写入 .cursor/mcp.json 并替换 <YOUR_RWB_MCP_TOKEN>'
              : '运行前将 <YOUR_RWB_MCP_TOKEN> 替换为个人令牌'}
        </span>
        <div className="rwb-acct-row-right">
          {!tokenInMemory && onCreateTokenClick ? (
            <Button size="sm" variant="secondary" onClick={onCreateTokenClick}>
              生成令牌
            </Button>
          ) : null}
          {!tokenInMemory && showTokenLink ? (
            <a
              className="rwb-button"
              data-size="sm"
              data-variant="secondary"
              href={sanitizeHref('#/account')}
            >
              前往生成令牌
            </a>
          ) : null}
          <Button
            size="sm"
            variant="primary"
            data-harness-copy-cmd=""
            onClick={() => void handleCopy()}
          >
            <ShellIcon name={copied ? 'check' : 'copy'} />
            <span>{copied ? '已复制' : '复制命令'}</span>
          </Button>
        </div>
      </div>
    </div>
  );
}

export function LocalDataBridgeSection({
  mcpEnabled,
  allowMcpHarness,
  refreshTick,
  onBusyChange,
  showRefreshButton = false,
  compactBridgeLink = false,
}: {
  mcpEnabled: boolean;
  allowMcpHarness?: boolean;
  refreshTick: number;
  onBusyChange?: (busy: boolean) => void;
  showRefreshButton?: boolean;
  compactBridgeLink?: boolean;
}) {
  const globalAllowMcp = (
    globalThis as {
      __RWB_ACCOUNT__?: { permissions?: { allow_mcp_harness?: boolean } };
    }
  ).__RWB_ACCOUNT__?.permissions?.allow_mcp_harness;
  const initialAllowMcp = allowMcpHarness ?? globalAllowMcp ?? true;
  const [harnessAllowed, setHarnessAllowed] = useState<boolean>(initialAllowMcp);
  const [bridge, setBridge] = useState<BridgeStatusData | null>(null);
  const [tokens, setTokens] = useState<MCPTokenItem[]>([]);
  const [endpointUrl, setEndpointUrl] = useState('');
  const [lastConnectedAt, setLastConnectedAt] = useState<number | null>(null);
  const [lastClientHint, setLastClientHint] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [creatingOpen, setCreatingOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [disconnectingId, setDisconnectingId] = useState<string | null>(null);
  const [label, setLabel] = useState('');
  const [createdToken, setCreatedToken] = useState<string | null>(null);
  const [readinessDismissed, setReadinessDismissed] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: Tone; text: string } | null>(null);
  const loadAllAbortRef = useRef<AbortController | null>(null);
  const loadAllReqGenRef = useRef(0);

  useEffect(() => {
    setHarnessAllowed(initialAllowMcp);
  }, [initialAllowMcp]);

  const loadAll = useCallback(async () => {
    if (typeof fetch !== 'function') return;
    loadAllAbortRef.current?.abort();
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    loadAllAbortRef.current = controller;
    const reqGen = ++loadAllReqGenRef.current;
    setLoading(true);
    onBusyChange?.(true);
    try {
      const fetchInit: RequestInit = {
        credentials: 'same-origin',
        ...(controller ? { signal: controller.signal } : {}),
      };
      const [statusRes, tokensRes] = await Promise.all([
        fetch(withBase('/api/server/data-bridge/status'), fetchInit),
        mcpEnabled
          ? fetch(withBase('/api/server/me/mcp-tokens'), fetchInit)
          : Promise.resolve(null),
      ]);
      if (reqGen !== loadAllReqGenRef.current || controller?.signal.aborted) return;
      if (statusRes.ok) {
        const data = (await statusRes.json()) as BridgeStatusData;
        if (reqGen !== loadAllReqGenRef.current || controller?.signal.aborted) return;
        setBridge(data);
      }
      if (tokensRes && tokensRes.ok) {
        const data = (await tokensRes.json()) as MCPTokensListResponse;
        if (reqGen !== loadAllReqGenRef.current || controller?.signal.aborted) return;
        setTokens(Array.isArray(data.items) ? data.items.filter((item) => !item.revoked) : []);
        if (typeof data.allowed === 'boolean') {
          setHarnessAllowed(data.allowed);
        }
        setEndpointUrl(typeof data.endpoint_url === 'string' ? data.endpoint_url : '');
        setLastConnectedAt(
          typeof data.last_connected_at === 'number' && Number.isFinite(data.last_connected_at)
            ? data.last_connected_at
            : null,
        );
        setLastClientHint(
          typeof data.last_client_hint === 'string' && data.last_client_hint.trim()
            ? data.last_client_hint.trim()
            : null,
        );
      }
    } catch (err) {
      if (
        reqGen !== loadAllReqGenRef.current ||
        controller?.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      setFeedback({ tone: 'danger', text: '读取桥接状态或令牌失败，请稍后重试。' });
    } finally {
      if (reqGen === loadAllReqGenRef.current) {
        loadAllAbortRef.current = null;
        setLoading(false);
        onBusyChange?.(false);
      }
    }
  }, [mcpEnabled, onBusyChange]);

  useEffect(() => {
    void loadAll();
    return () => {
      loadAllAbortRef.current?.abort();
      loadAllAbortRef.current = null;
      loadAllReqGenRef.current += 1;
    };
  }, [loadAll, refreshTick]);

  const copyText = async (text: string, okMsg: string) => {
    try {
      await navigator.clipboard.writeText(text);
      if (!showToast(okMsg, 'success')) {
        setFeedback({ tone: 'success', text: okMsg });
      }
    } catch {
      setFeedback({ tone: 'warning', text: '浏览器限制了自动复制，请手动选中复制。' });
    }
  };

  const handleCreateToken = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!mcpEnabled || creating) return;
    setCreating(true);
    setFeedback(null);
    try {
      const res = await fetch(withBase('/api/server/me/mcp-tokens'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ label: label.trim() || '办公电脑' }),
      });
      const body = (await res.json()) as { token?: string; error?: { message?: string } };
      if (!res.ok || !body.token) {
        setFeedback({ tone: 'danger', text: body.error?.message || '生成令牌失败，请重试。' });
        return;
      }
      setCreatedToken(body.token);
      setLabel('');
      await loadAll();
    } catch {
      setFeedback({ tone: 'danger', text: '生成令牌失败，请检查网络。' });
    } finally {
      setCreating(false);
    }
  };

  const handleRevoke = async (tokenId: string) => {
    if (revokingId) return;
    setRevokingId(tokenId);
    setFeedback(null);
    try {
      const res = await fetch(withBase(`/api/server/me/mcp-tokens/${encodeURIComponent(tokenId)}`), {
        method: 'DELETE',
        credentials: 'same-origin',
      });
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: '吊销令牌失败，请重试。' });
        return;
      }
      if (!showToast('令牌已吊销', 'info')) {
        setFeedback({ tone: 'info', text: '令牌已吊销。' });
      }
      await loadAll();
    } catch {
      setFeedback({ tone: 'danger', text: '吊销令牌失败，请检查网络。' });
    } finally {
      setRevokingId(null);
    }
  };

  const handleDisconnectBridgeDevice = async (clientId: string, deviceName: string) => {
    if (!clientId || disconnectingId) return;
    setDisconnectingId(clientId);
    setFeedback(null);
    try {
      const res = await fetch(
        withBase(`/api/server/data-bridge/devices/${encodeURIComponent(clientId)}/disconnect`),
        {
          method: 'POST',
          credentials: 'same-origin',
        },
      );
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: `断开设备「${deviceName}」失败，请稍后重试。` });
        return;
      }
      if (!showToast(`已断开设备「${deviceName}」`, 'info')) {
        setFeedback({ tone: 'info', text: `已断开设备「${deviceName}」。` });
      }
      await loadAll();
    } catch {
      setFeedback({ tone: 'danger', text: '断开设备失败，请检查网络连接。' });
    } finally {
      setDisconnectingId(null);
    }
  };

  const closeCreatePanel = () => {
    setCreatingOpen(false);
    setCreatedToken(null);
    setLabel('');
  };

  const publicOrigin =
    typeof window !== 'undefined' && window.location?.origin
      ? `${window.location.origin}${readBasePath()}`
      : '';
  const mcpUrl = `${publicOrigin}/mcp/harness`;
  const bundleHref = sanitizeHref(withBase('/api/server/data-bridge/client-bundle'));
  const devices = resolveBridgeDevices(bridge);
  const connected = Boolean(bridge?.connected) && devices.length > 0;
  const sources = Array.isArray(bridge?.sources) ? bridge.sources : [];
  const platformLabel = formatPlatform(bridge?.host_platform);
  const sourcesSummary = sources.join(' · ');
  const harnessReady = harnessAllowed === false || Boolean(formatCompactRelative(lastConnectedAt));
  const showReadinessStrip =
    mcpEnabled && !readinessDismissed && (!connected || !harnessReady);

  return (
    <>
      {feedback ? (
        <StatusBanner tone={feedback.tone} onDismiss={() => setFeedback(null)}>
          {feedback.text}
        </StatusBanner>
      ) : null}

      {showReadinessStrip ? (
        <section
          className="rwb-acct-group"
          aria-label="新成员就绪清单"
          data-onboarding-readiness=""
        >
          <div className="rwb-acct-group-head">
            <h2 className="rwb-acct-group-title">新成员就绪清单</h2>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setReadinessDismissed(true)}
            >
              先收起
            </Button>
          </div>
          <div className="rwb-acct-card">
            <div className="rwb-acct-row">
              <div className="rwb-acct-row-main">
                <div className="rwb-acct-row-title">
                  <span className="rwb-acct-dot is-online" aria-hidden="true" />
                  <span>1. 账号登录就绪</span>
                  <span className="rwb-acct-meta">·</span>
                  <span
                    className={`rwb-acct-dot${connected ? ' is-online' : ''}`}
                    aria-hidden="true"
                  />
                  <span>2. {connected ? '本机数据源已连' : '待连接本机数据源'}</span>
                  {harnessAllowed !== false ? (
                    <>
                      <span className="rwb-acct-meta">·</span>
                      <span
                        className={`rwb-acct-dot${harnessReady ? ' is-online' : ''}`}
                        aria-hidden="true"
                      />
                      <span>3. {harnessReady ? 'Harness 已接入' : '待接入 Harness Agent'}</span>
                    </>
                  ) : null}
                </div>
                <div className="rwb-acct-meta">
                  全部绿灯后本清单自动隐藏；请先在下方连接本机数据源并复制外部 Agent 接入命令。
                </div>
              </div>
            </div>
          </div>
        </section>
      ) : null}

      <section className="rwb-acct-group" aria-label="本机数据源与多设备" data-account-data-bridge="">
        <div className="rwb-acct-group-head">
          <h2 className="rwb-acct-group-title">本机数据源与设备节点</h2>
          {showRefreshButton ? (
            <RefreshButton loading={loading} onClick={() => void loadAll()} />
          ) : null}
        </div>
        <div className="rwb-acct-card">
          <div className="rwb-acct-row">
            <div className="rwb-acct-row-main">
              <div className="rwb-acct-row-title">
                <Badge tone={connected ? 'success' : 'warning'}>
                  {connected ? `已连接 · ${devices.length} 台` : '未连接'}
                </Badge>
                {connected ? (
                  <span className="rwb-acct-meta rwb-acct-mono">
                    {platformLabel ? `${platformLabel} · ` : ''}
                    {sources.length} 源
                  </span>
                ) : null}
              </div>
              {connected && sources.length ? (
                <div
                  className="rwb-acct-meta rwb-acct-mono"
                  data-tooltip={sourcesSummary}
                >
                  {sourcesSummary}
                </div>
              ) : (
                <div className="rwb-acct-meta">
                  支持多台本人电脑同时接入（Mac mini / MacBook Pro / Windows），互不踢下线
                </div>
              )}
            </div>
            <div className="rwb-acct-row-right">
              {compactBridgeLink ? (
                <a className={connected ? 'rwb-sp-btn' : 'rwb-acct-accent-btn'} href="#/settings/data">
                  {connected ? '管理设备与源' : '前往配置'}
                </a>
              ) : bundleHref ? (
                <a
                  className={connected ? 'rwb-sp-btn' : 'rwb-acct-accent-btn'}
                  href={bundleHref}
                  download="rwb-local-data-bridge.zip"
                  data-bridge-download=""
                >
                  下载启动包
                </a>
              ) : null}
            </div>
          </div>

          {devices.length > 0 ? (
            <div className="rwb-device-list" data-account-bridge-devices="">
              {devices.map((dev) => {
                const cid = dev.client_id || '';
                const name = dev.device_name || cid;
                const devSources = Array.isArray(dev.sources) ? dev.sources : [];
                return (
                  <div key={cid} className="rwb-acct-row rwb-device-item" data-bridge-device-row={cid}>
                    <div className="rwb-acct-row-main">
                      <div className="rwb-acct-row-title">
                        <span>{name}</span>
                        <Badge tone={dev.device_role === 'primary' ? 'success' : 'neutral'}>
                          {formatDeviceRole(dev.device_role)}
                        </Badge>
                        {dev.reports_mounted ? (
                          <Badge tone="info">研报：{dev.reports_root_name || '已挂载'}</Badge>
                        ) : null}
                      </div>
                      <div className="rwb-acct-meta rwb-acct-mono" data-tooltip={devSources.join(' · ')}>
                        {formatPlatform(dev.host_platform)} · {devSources.length} 源
                        {dev.last_seen_at ? ` · 心跳 ${formatRelativeTime(dev.last_seen_at)}` : ''}
                      </div>
                    </div>
                    <div className="rwb-acct-row-right">
                      <button
                        type="button"
                        className="rwb-acct-revoke"
                        disabled={disconnectingId === cid}
                        onClick={() => void handleDisconnectBridgeDevice(cid, name)}
                      >
                        {disconnectingId === cid ? '断开中…' : '断开'}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : null}
        </div>
      </section>

      <section className="rwb-acct-group" aria-label="个人令牌" data-account-pat-manager="">
        <div className="rwb-acct-group-head">
          <h2 className="rwb-acct-group-title">个人令牌</h2>
          {mcpEnabled && !creatingOpen && !createdToken ? (
            <Button size="sm" variant="secondary" onClick={() => setCreatingOpen(true)}>
              + 新建令牌
            </Button>
          ) : null}
        </div>
        {harnessAllowed === false ? (
          <StatusBanner tone="warning">
            管理员已关闭外部 Harness / MCP 接入（仅本机数据源 PAT 仍可用）
          </StatusBanner>
        ) : null}
        <div className="rwb-acct-card">
          {mcpEnabled && (creatingOpen || createdToken) ? (
            <div className="rwb-acct-create">
              {createdToken ? (
                <>
                  <div className="rwb-acct-secret-row">
                    <code className="rwb-acct-secret-code" data-tooltip={createdToken}>
                      {createdToken}
                    </code>
                    <div className="rwb-acct-row-right">
                      <Button
                        size="sm"
                        variant="primary"
                        onClick={() => void copyText(createdToken, '个人令牌已复制。')}
                      >
                        复制令牌
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => void copyText(mcpUrl, 'MCP 地址已复制。')}
                      >
                        复制 MCP 地址
                      </Button>
                      <Button size="sm" variant="ghost" onClick={closeCreatePanel}>
                        完成
                      </Button>
                    </div>
                  </div>
                  <div className="rwb-acct-meta">
                    仅展示这一次，请立即保存（永久有效，改密自动失效）。
                  </div>
                </>
              ) : (
                <form className="rwb-acct-create-form" onSubmit={(e) => void handleCreateToken(e)}>
                  <input
                    className="rwb-acct-input"
                    type="text"
                    value={label}
                    onChange={(e) => setLabel(e.target.value)}
                    maxLength={64}
                    placeholder="备注名称（如：办公电脑）"
                    aria-label="令牌备注名称"
                    autoFocus
                  />
                  <Button type="submit" variant="primary" size="sm" pending={creating}>
                    生成
                  </Button>
                  <Button type="button" variant="ghost" size="sm" onClick={closeCreatePanel}>
                    取消
                  </Button>
                </form>
              )}
            </div>
          ) : null}

          {!mcpEnabled ? (
            <div className="rwb-acct-row">
              <div className="rwb-acct-meta">当前服务器未启用个人令牌。</div>
            </div>
          ) : tokens.length === 0 ? (
            <div className="rwb-acct-row">
              <div className="rwb-acct-meta">
                暂无令牌，点击右上角「+ 新建令牌」生成。
              </div>
            </div>
          ) : (
            tokens.map((item) => {
              const ts = item.last_used_at || item.created_at;
              return (
                <div key={item.id} className="rwb-acct-row">
                  <div className="rwb-acct-row-main">
                    <div className="rwb-acct-row-title">
                      <span>{item.label}</span>
                      <span className="rwb-acct-meta rwb-acct-mono">{item.token_prefix}</span>
                    </div>
                  </div>
                  <div className="rwb-acct-row-right">
                    <span
                      className="rwb-acct-meta rwb-acct-mono"
                      data-tooltip={
                        item.last_used_at
                          ? `最近使用：${formatFullTime(item.last_used_at)}`
                          : `创建于：${formatFullTime(item.created_at)}`
                      }
                    >
                      {formatRelativeTime(ts)}
                    </span>
                    <button
                      type="button"
                      className="rwb-acct-revoke"
                      disabled={revokingId === item.id}
                      onClick={() => void handleRevoke(item.id)}
                    >
                      {revokingId === item.id ? '吊销中…' : '吊销'}
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </section>

      {mcpEnabled && harnessAllowed !== false ? (
        <section className="rwb-acct-group" aria-label="外部 Agent 一键接入" data-harness-onboarding="">
          <div className="rwb-acct-group-head">
            <h2 className="rwb-acct-group-title">外部 Agent 一键接入</h2>
          </div>
          <div className="rwb-acct-card rwb-harness-card">
            <HarnessOnboardingPanel
              allowed={harnessAllowed}
              endpointUrl={endpointUrl || mcpUrl}
              lastConnectedAt={lastConnectedAt}
              lastClientHint={lastClientHint}
              tokenInMemory={createdToken}
              onCreateTokenClick={() => setCreatingOpen(true)}
            />
          </div>
        </section>
      ) : null}
    </>
  );
}

function AccountSection({ props }: { props: AccountHistoryWorkspaceProps }) {
  const user = props.account?.user || null;
  const userEmail = (user as { email?: string | null } | null)?.email || null;
  const initial = user?.username
    ? Array.from(String(user.username))[0]?.toLocaleUpperCase() || '账'
    : '账';
  const historyHref = sanitizeHref('#/history');
  const [refreshTick, setRefreshTick] = useState(0);
  const [bridgeBusy, setBridgeBusy] = useState(false);

  const handleRefreshAll = () => {
    props.onAccountAction?.('refresh');
    setRefreshTick((n) => n + 1);
  };

  return (
    <div className="rwb-ops-stack">
      {!user ? (
        <section className="account-profile" aria-label="账号资料" data-account-profile="">
          {props.notices?.map((n, idx) => (
            <StatusBanner key={n.id || `account-notice-${idx}`} tone={noticeTone(n.tone)}>
              {n.text}
            </StatusBanner>
          ))}
          <StateView
            variant="empty"
            title="未处于已登录账号模式"
            action={
              historyHref ? (
                <a className="rwb-button" href={historyHref}>
                  查看研究历史
                </a>
              ) : null
            }
          >
            <p>账号资料仅在已登录的服务器模式中提供。</p>
          </StateView>
        </section>
      ) : (
        <section className="account-profile" aria-label="账号资料" data-account-profile="">
          <div className="rwb-sticky-page-head">
            <header className="rwb-acct-head">
              <div className="rwb-acct-id">
                <span className="rwb-acct-avatar" aria-hidden="true">
                  {initial}
                </span>
                <div className="rwb-acct-identity-copy">
                  <div className="rwb-acct-name-row">
                    <h1>{user.username}</h1>
                    <span className="rwb-acct-role">
                      {user.role === 'admin' ? '管理员' : '用户'}
                    </span>
                  </div>
                  {userEmail ? <div className="rwb-acct-sub">{userEmail}</div> : null}
                </div>
              </div>
              <RefreshButton
                size="sm"
                label="刷新"
                loading={bridgeBusy}
                data-account-action="refresh"
                onClick={handleRefreshAll}
              />
            </header>
          </div>

          {props.notices?.map((n, idx) => (
            <StatusBanner key={n.id || `account-notice-${idx}`} tone={noticeTone(n.tone)}>
              {n.text}
            </StatusBanner>
          ))}

          <LocalDataBridgeSection
            mcpEnabled={user.mcp_readonly_enabled === true}
            allowMcpHarness={user.permissions?.allow_mcp_harness}
            refreshTick={refreshTick}
            onBusyChange={setBridgeBusy}
          />

          <AccessTerminalsPanel refreshTick={refreshTick} />

          <p className="rwb-acct-foot">
            会话与附件保存于服务器个人空间 · 退出登录不中断后台研究
          </p>
        </section>
      )}
    </div>
  );
}

export function AccountHistoryWorkspace(props: AccountHistoryWorkspaceProps) {
  return (
    <section
      className="rwb-account-history-workspace"
      data-rwb-react-account-history="true"
      data-account-history-section={props.section}
    >
      {props.section === 'account' ? (
        <AccountSection props={props} />
      ) : (
        <HistorySection props={props} />
      )}
    </section>
  );
}
