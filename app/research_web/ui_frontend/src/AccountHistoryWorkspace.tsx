import React, { useCallback, useEffect, useState } from 'react';
import {
  Badge,
  Button,
  RefreshButton,
  Select,
  StateView,
  StatusBanner,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import type { AccountHistoryWorkspaceProps, WorkspaceNoticeTone } from './workspace-types';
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
          <option value="fingpt">FinGPT</option>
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

function readBasePath(): string {
  const fromGlobal = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__;
  if (typeof fromGlobal === 'string' && /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(fromGlobal)) {
    return fromGlobal;
  }
  const meta =
    typeof document !== 'undefined'
      ? document.querySelector('meta[name="rwb-base-path"]')?.getAttribute('content') || ''
      : '';
  return /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(meta) ? meta : '';
}

function withBase(path: string): string {
  const base = readBasePath();
  if (!base || !path.startsWith('/') || path.startsWith('//')) return path;
  if (path === base || path.startsWith(`${base}/`)) return path;
  return `${base}${path}`;
}

interface BridgeStatusData {
  connected: boolean;
  client_id?: string | null;
  host_platform?: string | null;
  mode?: string | null;
  sources: string[];
  last_seen_at?: number | null;
}

interface MCPTokenItem {
  id: string;
  label: string;
  token_prefix: string;
  created_at: number;
  expires_at?: number | null;
  last_used_at?: number | null;
  revoked: boolean;
}

function formatRelativeTime(ts?: number | null): string {
  if (!ts) return '未使用';
  const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)} 小时前`;
  if (diffSec < 86400 * 30) return `${Math.floor(diffSec / 86400)} 天前`;
  try {
    const d = new Date(ts * 1000);
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${m}-${day}`;
  } catch {
    return '—';
  }
}

function formatFullTime(ts?: number | null): string {
  if (!ts) return '尚未使用';
  try {
    return new Date(ts * 1000).toLocaleString();
  } catch {
    return '—';
  }
}

function formatPlatform(platform?: string | null): string {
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

export function LocalDataBridgeSection({
  mcpEnabled,
  refreshTick,
  onBusyChange,
  showRefreshButton = false,
}: {
  mcpEnabled: boolean;
  refreshTick: number;
  onBusyChange?: (busy: boolean) => void;
  showRefreshButton?: boolean;
}) {
  const [bridge, setBridge] = useState<BridgeStatusData | null>(null);
  const [tokens, setTokens] = useState<MCPTokenItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [creatingOpen, setCreatingOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [label, setLabel] = useState('');
  const [createdToken, setCreatedToken] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ tone: Tone; text: string } | null>(null);

  const loadAll = useCallback(async () => {
    if (typeof fetch !== 'function') return;
    setLoading(true);
    onBusyChange?.(true);
    try {
      const [statusRes, tokensRes] = await Promise.all([
        fetch(withBase('/api/server/data-bridge/status'), { credentials: 'same-origin' }),
        mcpEnabled
          ? fetch(withBase('/api/server/me/mcp-tokens'), { credentials: 'same-origin' })
          : Promise.resolve(null),
      ]);
      if (statusRes.ok) {
        const data = (await statusRes.json()) as BridgeStatusData;
        setBridge(data);
      }
      if (tokensRes && tokensRes.ok) {
        const data = (await tokensRes.json()) as { items?: MCPTokenItem[] };
        setTokens(Array.isArray(data.items) ? data.items.filter((item) => !item.revoked) : []);
      }
    } catch {
      setFeedback({ tone: 'danger', text: '读取桥接状态或令牌失败，请稍后重试。' });
    } finally {
      setLoading(false);
      onBusyChange?.(false);
    }
  }, [mcpEnabled, onBusyChange]);

  useEffect(() => {
    void loadAll();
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
  const connected = Boolean(bridge?.connected);
  const sources = Array.isArray(bridge?.sources) ? bridge.sources : [];
  const platformLabel = formatPlatform(bridge?.host_platform);
  const sourcesSummary = sources.join(' · ');

  return (
    <>
      {feedback ? (
        <StatusBanner tone={feedback.tone} onDismiss={() => setFeedback(null)}>
          {feedback.text}
        </StatusBanner>
      ) : null}

      <section className="rwb-acct-group" aria-label="本机数据源" data-account-data-bridge="">
        <div className="rwb-acct-group-head">
          <h2 className="rwb-acct-group-title">本机数据源</h2>
          {showRefreshButton ? (
            <RefreshButton loading={loading} onClick={() => void loadAll()} />
          ) : null}
        </div>
        <div className="rwb-acct-card">
          <div className="rwb-acct-row">
            <div className="rwb-acct-row-main">
              <div className="rwb-acct-row-title">
                <span
                  className={`rwb-acct-dot${connected ? ' is-online' : ''}`}
                  aria-hidden="true"
                />
                <span>{connected ? '已连接' : '未连接'}</span>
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
                  解压运行启动包（内置 cjpy，自动识别 WindPy）
                </div>
              )}
            </div>
            <div className="rwb-acct-row-right">
              {bundleHref ? (
                <a
                  className="rwb-button"
                  data-variant={connected ? 'secondary' : 'primary'}
                  data-size="sm"
                  href={bundleHref}
                  download="rwb-local-data-bridge.zip"
                  data-bridge-download=""
                >
                  下载启动包
                </a>
              ) : null}
            </div>
          </div>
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
            refreshTick={refreshTick}
            onBusyChange={setBridgeBusy}
          />

          <p className="rwb-acct-foot">
            会话与附件保存于服务器个人空间 · 退出登录不中断后台研究
          </p>
        </section>
      )}

      {/* Controlled empty leaf slot for any native account extension */}
      <div className="rwb-account-native-slot" data-account-native-slot="" />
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
