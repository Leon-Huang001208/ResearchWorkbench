import React from 'react';
import {
  Button,
  StateView,
  StatusBanner,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import type { ProgressWorkspaceProps, WorkspaceNoticeTone } from './workspace-types';
import './styles/phase3-ops-overlays.css';

const PROGRESS_STATUSES: ReadonlyArray<readonly [string, string]> = [
  ['planned', '计划中'],
  ['developing', '开发中'],
  ['validating', '待验收'],
  ['delivered', '已交付'],
  ['paused', '已暂停'],
  ['cancelled', '已取消'],
];

const PROGRESS_KINDS: ReadonlyArray<readonly [string, string]> = [
  ['new', '新增'],
  ['improvement', '优化'],
  ['fix', '修复'],
  ['removal', '下线'],
  ['announcement', '公告'],
];

const CHANGELOG_DOC_URL =
  'https://github.com/Leon-Huang001208/ResearchWorkbench/blob/master/docs/CHANGELOG.md';

function noticeTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

function progressPillClass(statusOrKind: string): { pill: string; dot: string } {
  if (statusOrKind === 'delivered' || statusOrKind === 'fix') {
    return { pill: 'is-live', dot: 'is-live' };
  }
  if (statusOrKind === 'developing' || statusOrKind === 'new') {
    return { pill: 'is-configured', dot: 'is-configured' };
  }
  if (statusOrKind === 'validating' || statusOrKind === 'announcement') {
    return { pill: '', dot: 'is-warning' };
  }
  if (statusOrKind === 'cancelled' || statusOrKind === 'removal') {
    return { pill: 'is-danger', dot: 'is-danger' };
  }
  return { pill: '', dot: '' };
}

export function ProgressWorkspace(props: ProgressWorkspaceProps) {
  const changes = props.tab === 'changelog';
  const filterOptions = changes ? PROGRESS_KINDS : PROGRESS_STATUSES;
  const activeFilterValue = changes ? props.filters.kind : props.filters.status;
  const activeMonth = props.filters.month || '';
  const visibleEntries = activeMonth
    ? props.entries.filter((entry) => entry.date.startsWith(activeMonth))
    : props.entries;
  const uniqueDates = [...new Set(visibleEntries.map((entry) => entry.date))];
  const overviewHref = sanitizeHref('#/progress');
  const changelogHref = sanitizeHref('#/progress/changelog');
  const changelogDocHref = sanitizeHref(CHANGELOG_DOC_URL);

  return (
    <section
      className="rwb-settings-stack rwb-progress-workspace"
      aria-label="研发进展"
      data-rwb-react-progress="true"
      data-progress-workspace=""
    >
      <div className="rwb-sticky-page-head">
        <div className="rwb-sp-prog-bar">
          <nav className="rwb-sp-seg-group" role="tablist" aria-label="研发进展视图">
            <a
              role="tab"
              href={overviewHref}
              className={`rwb-sp-seg-btn${props.tab === 'overview' ? ' is-active' : ''}`}
              data-progress-tab="overview"
              aria-selected={props.tab === 'overview'}
              aria-current={props.tab === 'overview' ? 'page' : undefined}
              onClick={(e) => {
                if (props.onTabChange) {
                  e.preventDefault();
                  props.onTabChange('overview');
                }
              }}
            >
              进展概览
            </a>
            <a
              role="tab"
              href={changelogHref}
              className={`rwb-sp-seg-btn${props.tab === 'changelog' ? ' is-active' : ''}`}
              data-progress-tab="changelog"
              aria-selected={props.tab === 'changelog'}
              aria-current={props.tab === 'changelog' ? 'page' : undefined}
              onClick={(e) => {
                if (props.onTabChange) {
                  e.preventDefault();
                  props.onTabChange('changelog');
                }
              }}
            >
              更新日志
            </a>
          </nav>

          <form
            className="rwb-sp-prog-filters"
            data-progress-filters=""
            onSubmit={(e) => e.preventDefault()}
          >
            <select
              className="rwb-sp-prog-select"
              aria-label={changes ? '筛选类型' : '筛选状态'}
              name={changes ? 'kind' : 'status'}
              data-progress-filter={changes ? 'kind' : 'status'}
              value={activeFilterValue || 'all'}
              onChange={(e) => {
                const val = e.currentTarget.value;
                props.onFilterChange?.(
                  changes ? { kind: val, item: '', month: '' } : { status: val, item: '', month: '' },
                );
              }}
            >
              <option value="all">{changes ? '全部类型' : '全部状态'}</option>
              {filterOptions.map(([val, label]) => (
                <option key={val} value={val}>
                  {label}
                </option>
              ))}
            </select>

            <select
              className="rwb-sp-prog-select"
              aria-label="筛选模块"
              name="module"
              data-progress-filter="module"
              value={props.filters.module || ''}
              onChange={(e) => {
                props.onFilterChange?.({
                  module: e.currentTarget.value,
                  item: '',
                  month: '',
                });
              }}
            >
              <option value="">全部模块</option>
              {props.modules.map((mod) => (
                <option key={mod} value={mod}>
                  {mod}
                </option>
              ))}
            </select>
          </form>
        </div>
        {props.months.length > 1 ? (
          <nav className="rwb-sp-prog-months" aria-label="按月份">
            <button
              type="button"
              className={`rwb-sp-prog-month-pill${!activeMonth ? ' is-active' : ''}`}
              onClick={() => props.onFilterChange?.({ month: '', item: '' })}
            >
              <span>全部</span>
              <span className="rwb-sp-prog-month-count">{props.entries.length}</span>
            </button>
            {props.months.map((m) => {
              const mHref = sanitizeHref(m.href);
              const isSelected = activeMonth === m.month;
              return mHref ? (
                <a
                  key={m.month}
                  className={`rwb-sp-prog-month-pill${isSelected ? ' is-active' : ''}`}
                  data-progress-target={m.month}
                  href={mHref}
                  aria-current={isSelected ? 'date' : undefined}
                  onClick={(e) => {
                    if (props.onFilterChange) {
                      e.preventDefault();
                      props.onFilterChange({ month: isSelected ? '' : m.month, item: '' });
                    }
                  }}
                >
                  <span>{m.label}</span>
                  <span className="rwb-sp-prog-month-count">{m.count}</span>
                </a>
              ) : null;
            })}
          </nav>
        ) : null}
      </div>

      {props.notices?.map((n, idx) => (
        <StatusBanner key={n.id || `progress-notice-${idx}`} tone={noticeTone(n.tone)}>
          {n.text}
        </StatusBanner>
      ))}

      {props.invalid ? (
        <StatusBanner tone="danger">进展地址无效，请从进展概览重新打开。</StatusBanner>
      ) : props.loading ? (
        <StateView variant="loading" layout="feed" title="正在读取版本内的进展记录…">
          <p>正在校验随本版本提供的研发进展数据。</p>
        </StateView>
      ) : props.error ? (
        <StateView
          variant="error"
          title={
            props.error === 'invalid_content'
              ? '进展内容未通过完整性检查，暂不能展示。'
              : '暂时无法读取进展记录，请重试。'
          }
          action={
            <Button data-progress-retry="" onClick={() => props.onRetry?.()}>
              重新读取
            </Button>
          }
        />
      ) : (
        <>
          {props.missingTarget ? (
            <StatusBanner tone="info">该条目不存在或不符合当前筛选。</StatusBanner>
          ) : null}

          {!uniqueDates.length ? (
            <StateView title="暂无符合筛选条件的进展记录">
              <p>请调整状态、类型或模块筛选条件。</p>
            </StateView>
          ) : (
            <div className="rwb-sp-prog-timeline">
              {uniqueDates.map((day) => {
                const dayEntries = visibleEntries.filter((entry) => entry.date === day);
                const firstEntry = dayEntries[0];
                return (
                  <section key={day} id={`progress-day-${day}`} className="rwb-sp-prog-day">
                    <header className="rwb-sp-prog-day-head">
                      <h2 className="rwb-sp-prog-day-title">
                        <time dateTime={day}>{firstEntry?.dateLabel || day}</time>
                        <span className="rwb-sp-prog-year">{firstEntry?.year || day.slice(0, 4)}</span>
                        <span className="rwb-sp-prog-day-count">· {dayEntries.length} 条</span>
                      </h2>
                    </header>
                    <div className="rwb-sp-prog-list">
                      {dayEntries.map((entry) => {
                        const itemHref = sanitizeHref(entry.href);
                        const sourceHref = sanitizeHref(entry.sourceUrl);
                        const badgeStyle = progressPillClass(entry.statusOrKind);
                        return (
                          <article
                            key={entry.id}
                            className="rwb-sp-prog-entry"
                            id={`progress-item-${entry.id}`}
                          >
                            <div className="rwb-sp-prog-head">
                              <h3 className="rwb-sp-prog-title">
                                {itemHref ? (
                                  <a
                                    data-progress-target={entry.id}
                                    href={itemHref}
                                    onClick={(e) => {
                                      if (props.onSelectTarget) {
                                        e.preventDefault();
                                        props.onSelectTarget(entry.id);
                                      }
                                    }}
                                  >
                                    {entry.title}
                                  </a>
                                ) : (
                                  <span>{entry.title}</span>
                                )}
                              </h3>
                              <span className={`rwb-sp-status-pill ${badgeStyle.pill}`.trim()}>
                                <span
                                  className={`rwb-sp-dot ${badgeStyle.dot}`.trim()}
                                  aria-hidden="true"
                                />
                                <span>{entry.statusOrKindLabel}</span>
                              </span>
                            </div>
                            <p className="rwb-sp-prog-summary">{entry.summary}</p>
                            <div className="rwb-sp-prog-meta">
                              <span className="rwb-sp-prog-module">{entry.module}</span>
                              {entry.blocked ? (
                                <span className="rwb-sp-status-pill is-danger">
                                  <span className="rwb-sp-dot is-danger" aria-hidden="true" />
                                  <span>存在阻塞</span>
                                </span>
                              ) : null}
                            </div>
                            <details
                              className="rwb-sp-prog-details"
                              data-disclosure-key={`progress:${entry.id}`}
                              open={Boolean(entry.open)}
                            >
                              <summary>
                                <span>查看详情与依据</span>
                                <ShellIcon name="chevronDown" className="ui-icon rwb-sp-prog-chevron" />
                              </summary>
                              <div className="rwb-sp-prog-detail-body">
                                <dl className="rwb-sp-prog-kv-list">
                                  <div className="rwb-sp-prog-kv">
                                    <dt>功能范围</dt>
                                    <dd>{entry.scope}</dd>
                                  </div>
                                  <div className="rwb-sp-prog-kv">
                                    <dt>负责人</dt>
                                    <dd>{entry.owner}</dd>
                                  </div>
                                  <div className="rwb-sp-prog-kv">
                                    <dt>本版本包含</dt>
                                    <dd>{entry.included ? '是' : '否'}</dd>
                                  </div>
                                  <div className="rwb-sp-prog-kv">
                                    <dt>适用平台</dt>
                                    <dd>{entry.platformsLabel}</dd>
                                  </div>
                                  <div className="rwb-sp-prog-kv">
                                    <dt>启用情况</dt>
                                    <dd>{entry.activationLabel}</dd>
                                  </div>
                                  <div className="rwb-sp-prog-kv">
                                    <dt>下一步</dt>
                                    <dd>{entry.next}</dd>
                                  </div>
                                </dl>
                                {entry.limitations ? (
                                  <p className="rwb-sp-prog-note">验证与限制：{entry.limitations}</p>
                                ) : null}
                                {entry.blocked ? (
                                  <p className="rwb-sp-prog-note is-danger">
                                    阻塞原因：{entry.blocked.reason}；下一步：{entry.blocked.next}
                                  </p>
                                ) : null}
                                {sourceHref || entry.evidence.length > 0 ? (
                                  <div className="rwb-sp-prog-evidence">
                                    {sourceHref ? (
                                      <a
                                        href={sourceHref}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        className="rwb-sp-prog-link"
                                      >
                                        功能来源与目标 ↗
                                      </a>
                                    ) : null}
                                    {entry.evidence.map((ev, eIdx) => {
                                      const evHref = sanitizeHref(ev.url);
                                      return evHref ? (
                                        <a
                                          key={`${entry.id}-ev-${eIdx}`}
                                          href={evHref}
                                          target="_blank"
                                          rel="noopener noreferrer"
                                          className="rwb-sp-prog-link"
                                        >
                                          {ev.label} ↗
                                        </a>
                                      ) : null;
                                    })}
                                  </div>
                                ) : null}
                              </div>
                            </details>
                          </article>
                        );
                      })}
                    </div>
                  </section>
                );
              })}
            </div>
          )}
        </>
      )}

      <p className="rwb-sp-prog-footnote">
        「已交付」表示已合并并通过必需验收
        {props.asOf ? (
          <>
            ；本页为截至 <time dateTime={props.asOf}>{props.asOf}</time> 的版本内快照
          </>
        ) : (
          '；本页为版本内快照，不实时追踪开发状态'
        )}
        {changelogDocHref ? (
          <>
            {' · '}
            <a href={changelogDocHref} target="_blank" rel="noopener noreferrer">
              历史文档 ↗
            </a>
          </>
        ) : null}
        。
      </p>
    </section>
  );
}
