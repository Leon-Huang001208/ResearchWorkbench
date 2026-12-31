import { useCallback, useState } from 'react';
import { Badge, Button, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import '../styles/wave5-collab-ux.css';

export interface LocalLakeReadiness {
  ready: boolean;
  statusLabel?: string;
  summary?: string;
  coverageCount?: number;
  latestTradeDate?: string;
  degradedReason?: string;
}

export interface OnboardingStarterAction {
  id: string;
  title: string;
  description: string;
  prompt?: string;
  route?: string;
  icon: string;
  badge?: string;
  durationHint?: string;
}

export const DEFAULT_ONBOARDING_STARTERS: readonly OnboardingStarterAction[] = [
  {
    id: 'csi-dividend-timing',
    title: '中证红利全收益择时',
    description: '基于本地 PIT 湖运行红利全收益估值分位与趋势择时检查。',
    prompt: '运行中证红利全收益择时信号复核与当前分位诊断',
    route: '#/simulation/macro',
    icon: 'trendingUp',
    badge: '择时',
    durationHint: '~10s',
  },
  {
    id: 'stock-f9-diagnosis',
    title: '个股 F9 诊断',
    description: '一键展开核心财务指标、估值分位与近期公告事件全景档案。',
    prompt: '打开贵州茅台 600519.SH 个股 F9 深度诊断',
    route: '#/assets',
    icon: 'candles',
    badge: 'F9',
    durationHint: '~10s',
  },
  {
    id: 'industry-deep-report',
    title: '行业深度研报',
    description: '按投研模板生成附带证据链与口径校验的行业深度研究框架。',
    prompt: '创建一份附证据链的行业深度研报草稿',
    route: '#/reports',
    icon: 'document',
    badge: '研报',
    durationHint: '~10s',
  },
];

export interface OnboardingGuideCardProps {
  readiness: LocalLakeReadiness;
  starters?: readonly OnboardingStarterAction[];
  onSelectStarter: (starter: OnboardingStarterAction) => void;
  dismissed?: boolean;
  onDismiss?: () => void;
  storageKey?: string;
  onOpenDataHub?: () => void;
  className?: string;
}

export const DEFAULT_ONBOARDING_STORAGE_KEY = 'rwb.wave6.onboarding.dismissed.v1';

export function readOnboardingDismissed(storageKey?: string): boolean {
  if (!storageKey || typeof window === 'undefined') return false;
  try {
    return window.localStorage?.getItem(storageKey) === '1';
  } catch {
    return false;
  }
}

export function resetOnboardingDismissed(
  storageKey: string = DEFAULT_ONBOARDING_STORAGE_KEY,
): void {
  if (!storageKey || typeof window === 'undefined') return;
  try {
    window.localStorage?.removeItem(storageKey);
  } catch {
    /* ignore storage errors */
  }
}

export function OnboardingGuideCard({
  readiness,
  starters = DEFAULT_ONBOARDING_STARTERS,
  onSelectStarter,
  dismissed: controlledDismissed,
  onDismiss,
  storageKey,
  onOpenDataHub,
  className,
}: OnboardingGuideCardProps) {
  const [internalDismissed, setInternalDismissed] = useState<boolean>(() =>
    readOnboardingDismissed(storageKey),
  );
  const isDismissed = controlledDismissed !== undefined ? controlledDismissed : internalDismissed;

  const handleDismiss = useCallback(() => {
    if (controlledDismissed === undefined) {
      setInternalDismissed(true);
    }
    if (storageKey && typeof window !== 'undefined') {
      try {
        window.localStorage?.setItem(storageKey, '1');
      } catch {
        // Ignore storage quota or private-mode restrictions.
      }
    }
    onDismiss?.();
  }, [controlledDismissed, onDismiss, storageKey]);

  if (isDismissed) return null;

  const statusText =
    readiness.statusLabel || (readiness.ready ? '本地湖已就绪' : '本地湖待同步');

  return (
    <section
      className={['rwb-onboarding-card', className].filter(Boolean).join(' ')}
      aria-label="30 秒快速上手引导"
      data-onboarding-guide="true"
      data-lake-ready={readiness.ready ? 'true' : 'false'}
    >
      <header className="rwb-onboarding-header">
        <div className="rwb-onboarding-heading">
          <div className="rwb-onboarding-title-row">
            <h2 className="rwb-onboarding-title">
              <ShellIcon name="spark" className="ui-icon" />
              <span>30 秒快速上手</span>
            </h2>
            <Badge tone={readiness.ready ? 'success' : 'warning'} size="sm">
              {statusText}
            </Badge>
          </div>
          <div className="rwb-onboarding-meta">
            <span>
              {readiness.summary ||
                '选择下方任意投研起始场景，直接基于本地研究湖完成首轮分析。'}
            </span>
            {typeof readiness.coverageCount === 'number' ? (
              <span>
                已覆盖 <strong className="rwb-onboarding-num">{readiness.coverageCount}</strong> 标的
              </span>
            ) : null}
            {readiness.latestTradeDate ? (
              <span>
                最新交易日{' '}
                <strong className="rwb-onboarding-num">{readiness.latestTradeDate}</strong>
              </span>
            ) : null}
          </div>
        </div>
        <Button
          variant="ghost"
          size="sm"
          aria-label="收起新手引导"
          data-tooltip="收起新手引导"
          data-onboarding-dismiss="true"
          onClick={handleDismiss}
        >
          <ShellIcon name="close" className="ui-icon" />
        </Button>
      </header>

      {!readiness.ready ? (
        <StatusBanner
          tone="warning"
          title="本地研究湖尚未就绪"
          actions={
            onOpenDataHub ? (
              <Button variant="primary" size="sm" onClick={onOpenDataHub}>
                检查数据中心
              </Button>
            ) : undefined
          }
        >
          {readiness.degradedReason ||
            '本地湖数据仍待同步或配置，部分回测与 F9 历史指标将按当前可用数据源展示。'}
        </StatusBanner>
      ) : null}

      <div className="rwb-onboarding-actions-grid" role="list" aria-label="一键起始操作">
        {starters.map((starter) => (
          <button
            key={starter.id}
            type="button"
            role="listitem"
            className="rwb-onboarding-starter"
            data-starter-id={starter.id}
            onClick={() => onSelectStarter(starter)}
          >
            <span className="rwb-onboarding-starter-top">
              <span className="rwb-onboarding-starter-icon" aria-hidden="true">
                <ShellIcon name={starter.icon} className="ui-icon" />
              </span>
              {starter.badge ? (
                <Badge tone="neutral" size="sm">
                  {starter.badge}
                </Badge>
              ) : null}
            </span>
            <span className="rwb-onboarding-starter-title" data-tooltip={starter.title}>
              {starter.title}
            </span>
            <p className="rwb-onboarding-starter-desc">{starter.description}</p>
            <span className="rwb-onboarding-starter-foot">
              <span className="rwb-onboarding-num">{starter.durationHint || '~10s'}</span>
              <ShellIcon name="arrowRight" className="ui-icon" />
            </span>
          </button>
        ))}
      </div>
    </section>
  );
}
