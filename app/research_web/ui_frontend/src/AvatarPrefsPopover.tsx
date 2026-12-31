/**
 * R30.2B Personal Preferences vs Shared/System Configuration Split.
 *
 * Mounted in Topbar (avatar/profile menu). Houses reversible personal preferences
 * (theme/appearance, chart style, font scale/density, startup view choice) clearly
 * badged as "仅当前个人账号生效" and applied immediately (R30.7C).
 * Team / system / channel configurations remain in canonical Management routes.
 */

import { useEffect, useRef, useState } from 'react';
import { Badge, SegmentedControl, Select } from './components';
import { ShellIcon } from './icons';
import {
  DEFAULT_HOME_CHOICES,
  PREFS_CHANGE_EVENT,
  readAccountPreferences,
  resolveCurrentAccountId,
  saveAccountPreferences,
  type AccountPreferences,
  type StartupMode,
} from './device-prefs';
import type { RailAccountSummary } from './PrimaryRail';

export interface AvatarPrefsPopoverProps {
  account?: RailAccountSummary | null;
  onNavigate?: (href: string) => void;
}

interface ThemeBridgeWindow {
  ResearchWebTheme?: {
    controller?: { setPreference: (value: string) => void };
    appearance?: { set: (name: string, value: string) => void };
  };
}

function applyPersonalThemeImmediately(next: AccountPreferences['personalPrefs']): void {
  try {
    const win = globalThis as unknown as ThemeBridgeWindow;
    win.ResearchWebTheme?.controller?.setPreference?.(next.themePreference);
    win.ResearchWebTheme?.appearance?.set?.('fontScale', next.fontScale);
    win.ResearchWebTheme?.appearance?.set?.('density', next.density);
    if (typeof window !== 'undefined' && window.localStorage) {
      window.localStorage.setItem('research-web.appearance.v1', next.themePreference);
      window.localStorage.setItem('rwb_market_color', next.chartStyle);
      window.localStorage.setItem('rwb.appearance.fontScale.v1', next.fontScale);
      window.localStorage.setItem('rwb.appearance.density.v1', next.density);
    }
    if (typeof document !== 'undefined' && document.documentElement) {
      document.documentElement.dataset.marketColor = next.chartStyle;
      document.documentElement.dataset.fontScale = next.fontScale;
      document.documentElement.dataset.density = next.density;
    }
    if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
      window.dispatchEvent(new CustomEvent('rwb-appearance-change', { detail: { type: 'personal-popover', ...next } }));
    }
  } catch {
    /* ignore in non-DOM environments */
  }
}

export function AvatarPrefsPopover({ account = null, onNavigate }: AvatarPrefsPopoverProps) {
  const [open, setOpen] = useState(false);
  const accountId = resolveCurrentAccountId(account?.username || undefined);
  const [prefs, setPrefs] = useState<AccountPreferences>(() => readAccountPreferences(accountId));
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setPrefs(readAccountPreferences(accountId));
  }, [accountId]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const sync = () => setPrefs(readAccountPreferences(accountId));
    window.addEventListener(PREFS_CHANGE_EVENT, sync);
    return () => window.removeEventListener(PREFS_CHANGE_EVENT, sync);
  }, [accountId]);

  useEffect(() => {
    if (!open || typeof window === 'undefined') return;
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (popoverRef.current?.contains(target) || triggerRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        setOpen(false);
        triggerRef.current?.focus({ preventScroll: true });
      }
    };
    window.addEventListener('mousedown', onPointerDown);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('mousedown', onPointerDown);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const updatePersonalPrefs = (patch: Partial<AccountPreferences['personalPrefs']>) => {
    const nextPersonal = { ...prefs.personalPrefs, ...patch };
    const saved = saveAccountPreferences({
      ...prefs,
      personalPrefs: nextPersonal,
    });
    setPrefs(saved);
    applyPersonalThemeImmediately(nextPersonal);
  };

  const updateStartup = (patch: Partial<AccountPreferences['startup']>) => {
    const nextStartup = { ...prefs.startup, ...patch };
    if (patch.mode === 'restore_last') {
      nextStartup.restoreLastView = true;
    } else if (patch.mode === 'default' || patch.mode === 'today') {
      nextStartup.restoreLastView = false;
    }
    if (patch.mode === 'today') {
      nextStartup.defaultHome = '#/today';
    } else if (patch.mode === 'default' && nextStartup.defaultHome === '#/today') {
      nextStartup.defaultHome = '#/market';
    }
    const saved = saveAccountPreferences({
      ...prefs,
      startup: nextStartup,
    });
    setPrefs(saved);
  };

  const displayName = account?.username?.trim() || '当前账号';
  const avatarInitial = displayName.slice(0, 1).toUpperCase();
  const isAdmin = account?.role === 'admin';

  const handleLinkClick = (href: string) => {
    setOpen(false);
    if (onNavigate) onNavigate(href);
  };

  return (
    <div className="rwb-avatar-prefs-wrap" data-avatar-prefs-host="">
      <button
        ref={triggerRef}
        type="button"
        className={`rwb-topbar-nav-btn rwb-avatar-prefs-trigger${open ? ' is-active' : ''}`}
        data-avatar-prefs-trigger=""
        aria-label="个人偏好与账号菜单"
        aria-haspopup="dialog"
        aria-expanded={open}
        data-tooltip="个人偏好"
        title="个人偏好"
        onClick={() => setOpen((prev) => !prev)}
      >
        {account?.username ? (
          <span className="rwb-avatar-prefs-initial" aria-hidden="true">{avatarInitial}</span>
        ) : (
          <ShellIcon name="user" />
        )}
      </button>

      {open ? (
        <div
          ref={popoverRef}
          className="rwb-avatar-prefs-popover"
          role="dialog"
          aria-label="个人偏好设置"
          data-avatar-prefs-popover=""
        >
          <header className="rwb-avatar-prefs-head">
            <div className="rwb-avatar-prefs-user">
              <strong className="rwb-avatar-prefs-name">{displayName}</strong>
              <span className="rwb-avatar-prefs-role">{isAdmin ? '管理员' : '研究员'}</span>
            </div>
            <Badge tone="neutral" data-personal-scope-badge="">
              仅当前个人账号生效
            </Badge>
          </header>

          <p className="rwb-avatar-prefs-note">
            个人可逆偏好即时生效；团队模板、数据源与通知渠道归属管理中心。
          </p>

          <div className="rwb-avatar-prefs-section">
            <div className="rwb-avatar-prefs-row">
              <span className="rwb-avatar-prefs-label">主题外观</span>
              <SegmentedControl
                label="主题外观"
                hideLegend
                value={prefs.personalPrefs.themePreference}
                options={[
                  { value: 'system', label: '跟随' },
                  { value: 'light', label: '浅色' },
                  { value: 'dark', label: '深色' },
                ]}
                onChange={(value) =>
                  updatePersonalPrefs({ themePreference: value as AccountPreferences['personalPrefs']['themePreference'] })
                }
              />
            </div>

            <div className="rwb-avatar-prefs-row">
              <span className="rwb-avatar-prefs-label">图表涨跌色</span>
              <SegmentedControl
                label="图表涨跌色"
                hideLegend
                value={prefs.personalPrefs.chartStyle}
                options={[
                  { value: 'cn', label: '红涨绿跌' },
                  { value: 'intl', label: '绿涨红跌' },
                ]}
                onChange={(value) =>
                  updatePersonalPrefs({ chartStyle: value === 'intl' ? 'intl' : 'cn' })
                }
              />
            </div>

            <div className="rwb-avatar-prefs-row">
              <span className="rwb-avatar-prefs-label">字号密度</span>
              <SegmentedControl
                label="字号密度"
                hideLegend
                value={prefs.personalPrefs.fontScale}
                options={[
                  { value: 'compact', label: '紧凑' },
                  { value: 'default', label: '标准' },
                  { value: 'large', label: '舒适' },
                ]}
                onChange={(value) =>
                  updatePersonalPrefs({
                    fontScale: value as AccountPreferences['personalPrefs']['fontScale'],
                    density: value === 'compact' ? 'compact' : 'comfortable',
                  })
                }
              />
            </div>

            <div className="rwb-avatar-prefs-row">
              <span className="rwb-avatar-prefs-label">启动视图</span>
              <SegmentedControl
                label="启动视图"
                hideLegend
                value={prefs.startup.mode}
                options={[
                  { value: 'default', label: '默认页' },
                  { value: 'restore_last', label: '恢复上次' },
                  { value: 'today', label: '今日页' },
                ]}
                onChange={(value) => updateStartup({ mode: value as StartupMode })}
              />
            </div>

            {prefs.startup.mode !== 'today' ? (
              <div className="rwb-avatar-prefs-row">
                <label className="rwb-avatar-prefs-label" htmlFor="avatar-default-home-select">
                  默认首页
                </label>
                <Select
                  id="avatar-default-home-select"
                  className="rwb-avatar-prefs-select"
                  value={prefs.startup.defaultHome}
                  onChange={(e) => updateStartup({ defaultHome: e.currentTarget.value })}
                >
                  {DEFAULT_HOME_CHOICES.map((opt) => (
                    <option key={opt.href} value={opt.href}>
                      {opt.label}
                    </option>
                  ))}
                </Select>
              </div>
            ) : null}
          </div>

          <div className="rwb-avatar-prefs-links" aria-label="快捷入口与管理中心">
            <div className="rwb-avatar-prefs-links-title">团队与系统配置（管理中心）</div>
            <div className="rwb-avatar-prefs-link-grid">
              <a
                href="#/overview"
                className="rwb-avatar-prefs-link"
                onClick={() => handleLinkClick('#/overview')}
              >
                <ShellIcon name="calendar" />
                <span>总览</span>
              </a>
              <a
                href="#/settings/general"
                className="rwb-avatar-prefs-link"
                onClick={() => handleLinkClick('#/settings/general')}
              >
                <ShellIcon name="settings" />
                <span>管理中心</span>
              </a>
              <a
                href="#/settings/data"
                className="rwb-avatar-prefs-link"
                onClick={() => handleLinkClick('#/settings/data')}
              >
                <ShellIcon name="database" />
                <span>数据源配置</span>
              </a>
              <a
                href="#/settings/channels"
                className="rwb-avatar-prefs-link"
                onClick={() => handleLinkClick('#/settings/channels')}
              >
                <ShellIcon name="send" />
                <span>通知渠道</span>
              </a>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
