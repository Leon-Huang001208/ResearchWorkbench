import { useMemo, useState } from 'react';
import { Badge, Button, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import type { DataHubModuleId, DataHubNotificationItem, NotificationSeverity } from './types';

const TRIAGE_LEVELS: ReadonlyArray<{
  id: 'all' | NotificationSeverity;
  label: string;
  tone: 'neutral' | 'danger' | 'warning' | 'info';
}> = [
  { id: 'all', label: '全部通知', tone: 'neutral' },
  { id: 'critical', label: '阻断', tone: 'danger' },
  { id: 'actionable', label: '待处理', tone: 'warning' },
  { id: 'informational', label: '提示', tone: 'info' },
  { id: 'history', label: '归档历史', tone: 'neutral' },
];

const SEVERITY_BADGE: Record<NotificationSeverity, { label: string; tone: 'danger' | 'warning' | 'info' | 'neutral' }> = {
  critical: { label: '阻断', tone: 'danger' },
  actionable: { label: '待处理', tone: 'warning' },
  informational: { label: '提示', tone: 'info' },
  history: { label: '归档历史', tone: 'neutral' },
};

export interface DataHubTriageBannerProps {
  notifications: DataHubNotificationItem[];
  userRole?: string;
  username?: string;
  onJumpModule: (moduleId: DataHubModuleId) => void;
}

export function DataHubTriageBanner({
  notifications,
  userRole,
  username,
  onJumpModule,
}: DataHubTriageBannerProps) {
  const [selectedLevel, setSelectedLevel] = useState<'all' | NotificationSeverity>('all');
  const [expanded, setExpanded] = useState(false);

  const counts = useMemo(() => {
    const map: Record<'all' | NotificationSeverity, number> = {
      all: notifications.length,
      critical: 0,
      actionable: 0,
      informational: 0,
      history: 0,
    };
    for (const item of notifications) {
      map[item.severity] = (map[item.severity] || 0) + 1;
    }
    return map;
  }, [notifications]);

  const filtered = useMemo(() => {
    if (selectedLevel === 'all') return notifications;
    return notifications.filter((item) => item.severity === selectedLevel);
  }, [notifications, selectedLevel]);

  const visibleItems = expanded ? filtered : filtered.slice(0, 3);
  const roleLabel = userRole === 'admin' ? '管理员' : userRole ? '标准成员' : '当前会话角色';

  return (
    <div className="rwb-dhc-triage-wrap" data-datahub-triage-container="">
      <StatusBanner
        tone="neutral"
        title="自然语言 / FinGPT 共用管理权限边界"
        data-datahub-nl-permission-disclosure=""
        actions={
          <a className="rwb-dhc-link" href="#/fingpt?view=ask">
            前往 FinGPT
          </a>
        }
      >
        <span>
          在 FinGPT 通过自然语言查询或管理 DataHub，与本页面共享完全一致的用户角色（
          {username ? `${username} · ${roleLabel}` : roleLabel}
          ）、审批门禁与凭据隔离规则，绝无隐式提权；修改共享路由、正式退役或触发付费写入均须明确确认并写入只读审计日志。
        </span>
      </StatusBanner>

      <div className="rwb-dhc-triage-bar" data-datahub-triage-bar="">
        <div className="rwb-dhc-triage-chips" role="group" aria-label="四级通知分诊筛选">
          {TRIAGE_LEVELS.map((level) => {
            const active = selectedLevel === level.id;
            const count = counts[level.id];
            return (
              <button
                key={level.id}
                type="button"
                className={`rwb-dhc-chip${active ? ' is-active' : ''}`}
                data-triage-chip={level.id}
                data-level={level.id}
                aria-pressed={active}
                onClick={() => setSelectedLevel(level.id)}
              >
                <span>{level.label}</span>
                <span className="rwb-dhc-chip-count">{count}</span>
              </button>
            );
          })}
        </div>
        {filtered.length > 3 ? (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setExpanded((prev) => !prev)}
            data-triage-expand-toggle=""
          >
            {expanded ? '收起' : `展开全部 (${filtered.length})`}
          </Button>
        ) : null}
      </div>

      {visibleItems.length > 0 ? (
        <div className="rwb-dhc-triage-list" data-datahub-triage-list="">
          {visibleItems.map((item) => {
            const badge = SEVERITY_BADGE[item.severity];
            return (
              <div
                key={item.id}
                className="rwb-dhc-triage-row"
                data-triage-item-severity={item.severity}
              >
                <div className="rwb-dhc-triage-row-copy">
                  <div className="rwb-dhc-triage-row-head">
                    <Badge tone={badge.tone} size="sm">
                      {badge.label}
                    </Badge>
                    <span className="rwb-dhc-triage-row-title">{item.title}</span>
                    {item.sourceLabel ? (
                      <span className="rwb-dhc-mono">{item.sourceLabel}</span>
                    ) : null}
                  </div>
                  <span className="rwb-dhc-triage-row-detail">{item.detail}</span>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  data-triage-jump={item.targetModule}
                  onClick={() => onJumpModule(item.targetModule)}
                >
                  <span>{item.actionLabel || '查看'}</span>
                  <ShellIcon name="chevronRight" className="ui-icon" />
                </Button>
              </div>
            );
          })}
        </div>
      ) : (
        <p className="rwb-dhc-subtitle" data-datahub-triage-empty="">
          当前分诊级别下无待展示通知。
        </p>
      )}
    </div>
  );
}
