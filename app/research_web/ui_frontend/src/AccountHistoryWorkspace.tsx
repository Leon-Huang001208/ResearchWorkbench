import React, { useCallback, useEffect, useState } from 'react';
import {
  Badge,
  Button,
  GlassCard,
  RefreshButton,
  Select,
  StateView,
  StatusBanner,
  type Tone,
} from './components';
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
          <span aria-hidden="true">⌕</span>
          <input
            id="history-search"
            type="search"
            data-history-filter=""
            placeholder="搜索会话标题…"
            value={filter}
            aria-label={`搜索${modeLabel ? ` ${modeLabel}` : ''}研究历史`}
            onChange={(e) => props.onHistoryFilterChange?.(e.currentTarget.value)}
          />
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

function formatEpoch(ts?: number | null): string {
  if (!ts) return '—';
  try {
    return new Date(ts * 1000).toLocaleString();
  } catch {
    return '—';
  }
}

function LocalDataBridgeCard({ mcpEnabled }: { mcpEnabled: boolean }) {
  const [bridge, setBridge] = useState<BridgeStatusData | null>(null);
  const [tokens, setTokens] = useState<MCPTokenItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [label, setLabel] = useState('my-workstation');
  const [createdToken, setCreatedToken] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ tone: Tone; text: string } | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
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
    }
  }, [mcpEnabled]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const copyText = async (text: string, okMsg: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setFeedback({ tone: 'success', text: okMsg });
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
        body: JSON.stringify({ label: label.trim() || 'my-workstation', ttl_days: 90 }),
      });
      const body = (await res.json()) as { token?: string; error?: { message?: string } };
      if (!res.ok || !body.token) {
        setFeedback({ tone: 'danger', text: body.error?.message || '生成令牌失败，请重试。' });
        return;
      }
      setCreatedToken(body.token);
      setFeedback({ tone: 'success', text: '新令牌已生成（仅展示这一次，请立即复制保存）。' });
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
      setFeedback({ tone: 'info', text: '令牌已吊销，原桥接或 Agent 客户端将立即失效。' });
      await loadAll();
    } catch {
      setFeedback({ tone: 'danger', text: '吊销令牌失败，请检查网络。' });
    } finally {
      setRevokingId(null);
    }
  };

  const publicOrigin =
    typeof window !== 'undefined' ? `${window.location.origin}${readBasePath()}` : '';
  const mcpUrl = `${publicOrigin}/mcp/harness`;
  const bundleHref = sanitizeHref(withBase('/api/server/data-bridge/client-bundle'));

  return (
    <GlassCard
      title="本机数据源桥接与个人令牌"
      subtitle="所有商业与公开数据源均在你本人电脑执行并返回；同一枚个人令牌同时用于本机桥接与外部 Agent MCP 接入。"
      actions={
        <RefreshButton
          size="sm"
          label="刷新桥接状态"
          loading={loading}
          onClick={() => void loadAll()}
        />
      }
      data-account-data-bridge=""
    >
      <div className="rwb-ops-stack">
        <div className="button-row">
          <Badge tone={bridge?.connected ? 'success' : 'neutral'}>
            {bridge?.connected
              ? `本机桥接已连接 · ${bridge.host_platform || 'unknown'} (${bridge.mode || 'standalone'})`
              : '本机桥接未连接'}
          </Badge>
          {bridge?.connected && bridge.sources?.length ? (
            <Badge tone="info">可用数据源：{bridge.sources.length} 个</Badge>
          ) : null}
          {bundleHref ? (
            <a
              className="rwb-button"
              data-variant="primary"
              data-size="sm"
              href={bundleHref}
              download="rwb-local-data-bridge.zip"
              data-bridge-download=""
            >
              下载本机桥接启动包 (.zip)
            </a>
          ) : null}
        </div>

        {bridge?.connected && bridge.sources?.length ? (
          <div className="button-row" aria-label="本机可用数据源列表">
            {bridge.sources.slice(0, 16).map((sid) => (
              <Badge key={sid} tone="neutral" size="sm">
                {sid}
              </Badge>
            ))}
            {bridge.sources.length > 16 ? (
              <Badge tone="neutral" size="sm">
                +{bridge.sources.length - 16} 更多
              </Badge>
            ) : null}
          </div>
        ) : (
          <p className="muted small">
            下载并解压启动包后，Windows 双击 <code>start-windows.bat</code>、macOS 双击{' '}
            <code>start-macos.command</code>（随包内置天软 <code>cjpy</code> 并自动识别本机 WindPy）。
          </p>
        )}

        {feedback ? (
          <StatusBanner tone={feedback.tone} onDismiss={() => setFeedback(null)}>
            {feedback.text}
          </StatusBanner>
        ) : null}

        {createdToken ? (
          <StatusBanner tone="warning" title="一次性个人令牌（关闭后不再显示）">
            <p>
              <code>{createdToken}</code>
            </p>
            <div className="button-row">
              <Button
                size="sm"
                variant="primary"
                onClick={() => void copyText(createdToken, '个人令牌已复制到剪贴板。')}
              >
                复制令牌
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() =>
                  void copyText(
                    `claude mcp add --transport http rwb-harness ${mcpUrl} --header "Authorization: Bearer ${createdToken}"`,
                    'Claude Code MCP 命令已复制。'
                  )
                }
              >
                复制 Claude Code 命令
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setCreatedToken(null)}
              >
                我已保存，隐藏
              </Button>
            </div>
          </StatusBanner>
        ) : null}

        {mcpEnabled ? (
          <>
            <form className="button-row" onSubmit={(e) => void handleCreateToken(e)}>
              <input
                type="text"
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                maxLength={64}
                placeholder="令牌名称（例如 my-workstation）"
                aria-label="新个人令牌名称"
              />
              <Button type="submit" variant="secondary" size="sm" pending={creating}>
                生成新令牌
              </Button>
            </form>

            {tokens.length ? (
              <div className="rwb-ops-stack" aria-label="已签发的个人令牌">
                {tokens.map((item) => (
                  <div key={item.id} className="button-row">
                    <span>
                      <strong>{item.label}</strong> <code>{item.token_prefix}…</code>{' '}
                      <span className="muted small">
                        创建于 {formatEpoch(item.created_at)}
                        {item.last_used_at ? ` · 最近使用 ${formatEpoch(item.last_used_at)}` : ''}
                      </span>
                    </span>
                    <Button
                      size="sm"
                      variant="danger"
                      pending={revokingId === item.id}
                      onClick={() => void handleRevoke(item.id)}
                    >
                      吊销
                    </Button>
                  </div>
                ))}
              </div>
            ) : (
              <p className="muted small">尚未签发个人令牌；点击「生成新令牌」后即可配置本机桥接与 MCP。</p>
            )}
          </>
        ) : (
          <p className="muted small">当前服务器未启用 MCP/个人令牌功能。</p>
        )}
      </div>
    </GlassCard>
  );
}

function AccountSection({ props }: { props: AccountHistoryWorkspaceProps }) {
  const user = props.account?.user || null;
  const initial = user?.username
    ? Array.from(String(user.username))[0]?.toLocaleUpperCase() || '账'
    : '账';
  const historyHref = sanitizeHref('#/history');
  const settingsHref = sanitizeHref('#/settings');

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
            <header className="account-profile-heading rwb-account-heading">
              <span className="account-avatar rwb-account-avatar" aria-hidden="true">
                {initial}
              </span>
              <div>
                <h1>{user.username}</h1>
                <Badge tone={user.role === 'admin' ? 'info' : 'neutral'}>
                  {user.role === 'admin' ? '管理员' : '用户'}
                </Badge>
              </div>
              <div className="button-row rwb-account-actions">
                <RefreshButton
                  size="sm"
                  label="刷新状态"
                  data-account-action="refresh"
                  onClick={() => props.onAccountAction?.('refresh')}
                />
                {historyHref ? (
                  <a className="rwb-button" data-size="sm" data-account-action="history" href={historyHref}>
                    研究历史
                  </a>
                ) : null}
                {settingsHref ? (
                  <a className="rwb-button" data-size="sm" data-account-action="settings" href={settingsHref}>
                    系统设置
                  </a>
                ) : null}
              </div>
            </header>
          </div>

          {props.notices?.map((n, idx) => (
            <StatusBanner key={n.id || `account-notice-${idx}`} tone={noticeTone(n.tone)}>
              {n.text}
            </StatusBanner>
          ))}

          <GlassCard title="个人空间">
            <p>会话、附件和报告保存在服务器的个人空间中。</p>
            <p className="muted">退出登录不会停止正在运行的研究。</p>
          </GlassCard>

          <GlassCard title="已授权应用" data-account-authorized-apps="">
            <p>
              管理已授予当前账号只读 MCP 或 DataHub 访问权限的外部客户端，支持随时撤销单个授权。
            </p>
            <div className="button-row">
              {user.mcp_readonly_enabled === true ? (
                <a className="rwb-button" data-variant="secondary" href={withBase('/mcp/applications')}>
                  管理已授权应用 ↗
                </a>
              ) : (
                <span className="muted small">
                  当前未开启入站只读 MCP；开启后可在此管理并撤销已授权应用。
                </span>
              )}
            </div>
          </GlassCard>

          <LocalDataBridgeCard mcpEnabled={user.mcp_readonly_enabled === true} />

          <p className="account-help muted small">
            账号由管理员创建。如需修改账号或重置密码，请联系管理员。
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
