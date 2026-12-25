import { useMemo, useState } from 'react';
import { Badge, StateView, StatusBanner } from '../../components';
import type { AuditLogEntry } from '../types';

export interface AuditLogModuleProps {
  entries: AuditLogEntry[];
}

type CategoryFilter = 'all' | AuditLogEntry['category'];

const CATEGORY_TABS: ReadonlyArray<{ id: CategoryFilter; label: string }> = [
  { id: 'all', label: '全部事件' },
  { id: 'source_change', label: '来源变更' },
  { id: 'routing_update', label: '路由更新' },
  { id: 'access_denied', label: '访问拒绝' },
  { id: 'correction_event', label: '更正事件' },
  { id: 'sync_action', label: '同步操作' },
];

const CATEGORY_LABELS: Record<AuditLogEntry['category'], string> = {
  source_change: '来源变更',
  routing_update: '路由更新',
  access_denied: '访问拒绝',
  correction_event: '更正事件',
  sync_action: '同步操作',
};

const CHANNEL_LABELS: Record<AuditLogEntry['channel'], string> = {
  ui: '管理中心 UI',
  nl_fingpt: 'FinGPT 自然语言',
  scheduler: '定时调度',
  system: '系统核验',
};

export function AuditLogModule({ entries }: AuditLogModuleProps) {
  const [category, setCategory] = useState<CategoryFilter>('all');

  const sorted = useMemo(
    () => [...entries].sort((a, b) => (b.timestamp || '').localeCompare(a.timestamp || '')),
    [entries],
  );

  const filtered = useMemo(() => {
    if (category === 'all') return sorted;
    return sorted.filter((entry) => entry.category === category);
  }, [sorted, category]);

  return (
    <div className="rwb-dhc-section" data-datahub-module="audit" data-audit-readonly="true">
      <StatusBanner
        tone="neutral"
        title="只读时间线审计日志"
        actions={
          <a className="rwb-dhc-link" href="#/settings/security">
            安全与审计总览
          </a>
        }
      >
        <span>
          按时间倒序只读记录数据源连接变更、共享路由更新、权限拒绝（access_denied）与更正登记事件；UI 与 FinGPT 自然语言入口共用同一审计口径且绝不写入密钥明文。
        </span>
      </StatusBanner>

      <div className="rwb-dhc-triage-chips" role="group" aria-label="审计事件分类筛选">
        {CATEGORY_TABS.map((tab) => {
          const count =
            tab.id === 'all'
              ? sorted.length
              : sorted.filter((e) => e.category === tab.id).length;
          return (
            <button
              key={tab.id}
              type="button"
              className={`rwb-dhc-chip${category === tab.id ? ' is-active' : ''}`}
              aria-pressed={category === tab.id}
              data-audit-filter={tab.id}
              onClick={() => setCategory(tab.id)}
            >
              <span>{tab.label}</span>
              <span className="rwb-dhc-chip-count">{count}</span>
            </button>
          );
        })}
      </div>

      {filtered.length === 0 ? (
        <StateView variant="empty" title="当前筛选下暂无审计记录">
          当发生数据源配置变更、路由保存、权限拦截或更正登记核验时，将自动按时间顺序记录在此。
        </StateView>
      ) : (
        <div className="rwb-dhc-table-scroll">
          <table className="rwb-dhc-table" data-audit-log-table="">
            <thead>
              <tr>
                <th>时间</th>
                <th>类别</th>
                <th>入口 / 执行者</th>
                <th>目标</th>
                <th>结果</th>
                <th>详情（已脱敏）</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((entry) => (
                <tr key={entry.id} data-audit-entry={entry.id} data-audit-category={entry.category}>
                  <td className="rwb-dhc-num">{entry.timestamp.slice(0, 19)}</td>
                  <td>
                    <Badge
                      tone={entry.category === 'access_denied' ? 'danger' : 'neutral'}
                      size="sm"
                    >
                      {CATEGORY_LABELS[entry.category]}
                    </Badge>
                  </td>
                  <td>
                    <div>{CHANNEL_LABELS[entry.channel]}</div>
                    <div className="rwb-dhc-subtitle">{entry.actor}</div>
                  </td>
                  <td className="rwb-dhc-mono">{entry.target}</td>
                  <td>
                    <Badge
                      tone={
                        entry.outcome === 'denied' || entry.outcome === 'failed'
                          ? 'danger'
                          : entry.outcome === 'allowed'
                            ? 'success'
                            : 'info'
                      }
                      size="sm"
                    >
                      {entry.outcome}
                    </Badge>
                  </td>
                  <td className="rwb-dhc-list-desc">{entry.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
