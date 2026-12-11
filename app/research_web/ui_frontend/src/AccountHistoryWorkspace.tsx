import React from 'react';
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
                <a className="rwb-button" data-variant="secondary" href="/mcp/applications">
                  管理已授权应用 ↗
                </a>
              ) : (
                <span className="muted small">
                  当前未开启入站只读 MCP；开启后可在此管理并撤销已授权应用。
                </span>
              )}
            </div>
          </GlassCard>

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
