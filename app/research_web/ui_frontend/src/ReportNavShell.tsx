import { useState, type ReactNode } from 'react';
import { notifyToast } from './components';
import { ShellIcon } from './icons';
import type { ReportProjectSummary } from './workspace-types';
import type { Period } from './report-editor-api';

export type ReportNavKey =
  | 'all'
  | 'todo'
  | 'knowledge'
  | 'local'
  | 'team'
  | 'templates_smart'
  | 'templates_rules'
  | 'templates_team'
  | `series:${string}`;

interface ReportNavShellProps {
  activeKey: ReportNavKey;
  projects: ReportProjectSummary[];
  allCount?: number;
  todoCount?: number;
  allowed?: boolean;
  base: string;
  onSelectNav: (key: ReportNavKey) => void;
  onOpenCreate: () => void;
  onQuickCreateSeries?: (name: string) => Promise<void> | void;
  children: ReactNode;
}

interface SeriesNavHint {
  text: string;
  tone?: 'warning' | 'danger';
  kind?: 'invalidated' | 'correction_review';
}

function seriesStatusHint(item: ReportProjectSummary): SeriesNavHint | null {
  const latest = item.latestRun;
  const st = String(latest?.status || '').toLowerCase();
  const fin = String(latest?.finalizationStatus || '').toLowerCase();
  if (fin === 'invalidated' || st === 'citation_invalid') {
    return { text: '引用失效', tone: 'danger', kind: 'invalidated' };
  }
  if (
    st === 'correction_review' ||
    st === 'whole_report_review_required' ||
    st === 'correction_pending'
  ) {
    return { text: '更正待复核', tone: 'warning', kind: 'correction_review' };
  }
  if (st === 'awaiting_review') return { text: '待审' };
  if (st === 'running' || st === 'dispatched' || st === 'preparing_data') return { text: '进行中' };
  if (st === 'failed' || st === 'blocked_data') return { text: '待处理' };
  if (!item.currentVersion) return { text: '草稿' };
  return null;
}

export function ReportNavShell({
  activeKey,
  projects,
  allCount,
  todoCount,
  allowed = true,
  onSelectNav,
  onOpenCreate,
  onQuickCreateSeries,
  children,
}: ReportNavShellProps) {
  const [collapsed, setCollapsed] = useState(false);
  const [addingSeries, setAddingSeries] = useState(false);
  const [seriesName, setSeriesName] = useState('');
  const [creatingSeries, setCreatingSeries] = useState(false);

  async function submitNewSeries() {
    const trimmed = seriesName.trim();
    if (!trimmed || !onQuickCreateSeries || creatingSeries) return;
    setCreatingSeries(true);
    try {
      await onQuickCreateSeries(trimmed);
      setSeriesName('');
      setAddingSeries(false);
    } catch (err) {
      notifyToast((err as Error).message || '创建定期系列失败', { tone: 'error' });
    } finally {
      setCreatingSeries(false);
    }
  }

  return (
    <div className={`rwb-rn-shell${collapsed ? ' is-collapsed' : ''}`} data-report-nav-shell="">
      <aside className="rwb-rn-sidebar" aria-label="报告导航" aria-hidden={collapsed}>
        {!collapsed && (
          <>
            <div className="rwb-rn-top">
              {allowed && (
                <button
                  type="button"
                  className="rwb-rn-new-btn"
                  data-report-nav-create=""
                  data-report-unified-create=""
                  onClick={onOpenCreate}
                >
                  <ShellIcon name="plus" />
                  <span>新建报告</span>
                </button>
              )}
            </div>

            <nav className="rwb-rn-scroll" aria-label="报告目录">
              <div className="rwb-rn-group">
                <button
                  type="button"
                  className={`rwb-rn-item${activeKey === 'all' ? ' is-active' : ''}`}
                  aria-current={activeKey === 'all' ? 'page' : undefined}
                  onClick={() => onSelectNav('all')}
                >
                  <ShellIcon name="document" />
                  <span className="rwb-rn-label">全部报告</span>
                  {typeof allCount === 'number' && (
                    <span className="rwb-rn-count">{allCount}</span>
                  )}
                </button>
                {allowed && (
                  <button
                    type="button"
                    className={`rwb-rn-item${activeKey === 'todo' ? ' is-active' : ''}`}
                    aria-current={activeKey === 'todo' ? 'page' : undefined}
                    onClick={() => onSelectNav('todo')}
                  >
                    <ShellIcon name="clock" />
                    <span className="rwb-rn-label">待处理</span>
                    {typeof todoCount === 'number' && todoCount > 0 && (
                      <span className="rwb-rn-count">{todoCount}</span>
                    )}
                  </button>
                )}
              </div>

              {allowed && (
                <div className="rwb-rn-group">
                  <div className="rwb-rn-group-head">
                    <span>定期系列</span>
                    {onQuickCreateSeries && (
                      <button
                        type="button"
                        className="rwb-rn-head-add"
                        data-create-report-workflow=""
                        aria-label="新建定期系列"
                        data-tooltip="新建固定报告系列"
                        onClick={() => setAddingSeries((v) => !v)}
                      >
                        <ShellIcon name={addingSeries ? 'close' : 'plus'} />
                      </button>
                    )}
                  </div>

                  {addingSeries && (
                    <form
                      className="rwb-rn-inline-add"
                      onSubmit={(e) => {
                        e.preventDefault();
                        void submitNewSeries();
                      }}
                    >
                      <input
                        type="text"
                        autoFocus
                        placeholder="系列名称，回车创建"
                        value={seriesName}
                        disabled={creatingSeries}
                        onChange={(e) => setSeriesName(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Escape') {
                            setAddingSeries(false);
                            setSeriesName('');
                          }
                        }}
                      />
                    </form>
                  )}

                  {projects.map((item) => {
                    const key: ReportNavKey = `series:${item.id}`;
                    const active = activeKey === key;
                    const hint = seriesStatusHint(item);
                    return (
                      <button
                        key={item.id}
                        type="button"
                        className={`rwb-rn-item${active ? ' is-active' : ''}`}
                        aria-current={active ? 'page' : undefined}
                        onClick={() => onSelectNav(key)}
                      >
                        <ShellIcon name="calendar" />
                        <span className="rwb-rn-label" data-tooltip={item.name}>
                          {item.name}
                        </span>
                        {hint && (
                          <span
                            className={`rwb-rn-hint${hint.tone ? ` is-${hint.tone}` : ''}`}
                            data-report-correction-hint={hint.kind}
                          >
                            {hint.text}
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              )}

              <div className="rwb-rn-group">
                <div className="rwb-rn-group-head">
                  <span>研报库</span>
                </div>
                {allowed && (
                  <button
                    type="button"
                    className={`rwb-rn-item${activeKey === 'knowledge' ? ' is-active' : ''}`}
                    aria-current={activeKey === 'knowledge' ? 'page' : undefined}
                    onClick={() => onSelectNav('knowledge')}
                  >
                    <ShellIcon name="search" />
                    <span className="rwb-rn-label">知识与观点</span>
                  </button>
                )}
                <button
                  type="button"
                  className={`rwb-rn-item${activeKey === 'local' ? ' is-active' : ''}`}
                  aria-current={activeKey === 'local' ? 'page' : undefined}
                  onClick={() => onSelectNav('local')}
                >
                  <ShellIcon name="folder" />
                  <span className="rwb-rn-label">本机研报</span>
                </button>
                <button
                  type="button"
                  className={`rwb-rn-item${activeKey === 'team' ? ' is-active' : ''}`}
                  aria-current={activeKey === 'team' ? 'page' : undefined}
                  onClick={() => onSelectNav('team')}
                >
                  <ShellIcon name="globe" />
                  <span className="rwb-rn-label">团队研报</span>
                </button>
              </div>

              <div className="rwb-rn-group">
                <div className="rwb-rn-group-head">
                  <span>模板与规则</span>
                </div>
                {allowed && (
                  <>
                    <button
                      type="button"
                      className={`rwb-rn-item${activeKey === 'templates_smart' ? ' is-active' : ''}`}
                      aria-current={activeKey === 'templates_smart' ? 'page' : undefined}
                      onClick={() => onSelectNav('templates_smart')}
                    >
                      <ShellIcon name="layers" />
                      <span className="rwb-rn-label">智能模板</span>
                    </button>
                    <button
                      type="button"
                      className={`rwb-rn-item${activeKey === 'templates_rules' ? ' is-active' : ''}`}
                      aria-current={activeKey === 'templates_rules' ? 'page' : undefined}
                      onClick={() => onSelectNav('templates_rules')}
                    >
                      <ShellIcon name="listChecks" />
                      <span className="rwb-rn-label">写作规则</span>
                    </button>
                  </>
                )}
                <button
                  type="button"
                  className={`rwb-rn-item${activeKey === 'templates_team' ? ' is-active' : ''}`}
                  aria-current={activeKey === 'templates_team' ? 'page' : undefined}
                  onClick={() => onSelectNav('templates_team')}
                >
                  <ShellIcon name="book" />
                  <span className="rwb-rn-label">团队模板</span>
                </button>
              </div>
            </nav>

            {allowed && (
              <div className="rwb-rn-foot">
                <a
                  className="rwb-rn-item rwb-rn-settings-link"
                  href="#/settings/agents"
                  data-report-harness-settings=""
                  data-tooltip="前往「设置 → 外置 Harness」统一配置"
                >
                  <ShellIcon name="sliders" />
                  <span className="rwb-rn-label">设置 · 外置 Harness</span>
                </a>
              </div>
            )}
          </>
        )}
      </aside>

      <div className="rwb-rn-divider">
        <button
          type="button"
          className="rwb-edge-handle"
          aria-expanded={!collapsed}
          aria-label={collapsed ? '展开报告导航' : '收起报告导航'}
          data-tooltip={collapsed ? '展开导航' : '收起导航'}
          onClick={() => setCollapsed((v) => !v)}
        >
          <span className="rwb-edge-handle-core" aria-hidden="true">
            <span className="rwb-edge-handle-seg rwb-edge-handle-seg--top" />
            <span className="rwb-edge-handle-seg rwb-edge-handle-seg--bottom" />
          </span>
        </button>
      </div>

      <div className="rwb-rn-main">{children}</div>

    </div>
  );
}

export type { Period };
