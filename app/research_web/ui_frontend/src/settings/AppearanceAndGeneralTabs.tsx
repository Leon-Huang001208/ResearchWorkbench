import { useEffect, useRef, useState } from 'react';
import {
  Button,
  RefreshButton,
  SegmentedControl,
  ToggleSwitch,
} from '../components';
import { ShellIcon } from '../icons';
import {
  normalizeDefaultHomeValue,
  readAccountPreferences,
  saveAccountPreferences,
} from '../device-prefs';
import {
  FieldResetButton,
  FONT_SCALE_OPTIONS,
  SettingsSelect,
  THEME_OPTIONS,
} from './shared';
import type {
  AppearanceChoice,
  AppearanceSyncState,
  DiscoveryTrackingDiagnostic,
  RuntimeDiagnosticData,
  SettingsWorkbenchProps,
} from './types';

interface AppearanceApiShape {
  controller?: { preference?: string; resolved?: string; setPreference?: (v: string) => string };
  appearance?: {
    get?: (k: string) => string;
    set?: (k: string, v: string) => string;
    reset?: () => Record<string, string>;
    snapshot?: () => Record<string, string>;
  };
  resetDefaults?: () => void;
}

function readAppearanceState() {
  const api = (globalThis as { __RWB_APPEARANCE__?: AppearanceApiShape }).__RWB_APPEARANCE__;
  const ds = typeof document !== 'undefined' ? document.documentElement?.dataset : undefined;
  const snap = api?.appearance?.snapshot?.() || {};
  return {
    themePreference: api?.controller?.preference || ds?.themePreference || 'system',
    glass: snap.glass || ds?.glass || 'frosted',
    motion: snap.motion || ds?.motion || 'system',
    density: snap.density || ds?.density || 'comfortable',
    contrast: snap.contrast || ds?.contrast || 'standard',
    fontScale: snap.fontScale || ds?.fontScale || 'default',
    railMode: snap.railMode || ds?.railMode || 'standard',
  };
}

const THEME_PRESET_OPTIONS = [
  {
    id: 'zinc',
    label: '默认中性',
    lightStops: ['#ffffff', '#eceef5', '#d5d9e8'],
    darkStops: ['#2f3340', '#484d60', '#14161c'],
  },
  {
    id: 'rose',
    label: '玫瑰粉',
    lightStops: ['#f44d98', '#f59fc6', '#fdf2f7'],
    darkStops: ['#4f1632', '#9e1957', '#1a0b14'],
  },
  {
    id: 'grove',
    label: '林间绿',
    lightStops: ['#2f9468', '#a8d5be', '#f2efe2'],
    darkStops: ['#4f5738', '#2f8a5b', '#13281d'],
  },
  {
    id: 'ocean',
    label: '深海蓝',
    lightStops: ['#2b82c9', '#8cc2e0', '#e5f0f4'],
    darkStops: ['#264c5a', '#2e7ba8', '#112230'],
  },
  {
    id: 'ember',
    label: '暖琥珀',
    lightStops: ['#c96f3a', '#e8b38f', '#f6efe4'],
    darkStops: ['#5c3c24', '#a8642d', '#24150c'],
  },
  {
    id: 'iris',
    label: '鸢尾紫',
    lightStops: ['#7c5cd6', '#c1b0ec', '#f3ebf8'],
    darkStops: ['#4d386b', '#6849bd', '#1a132b'],
  },
] as const;

function ThemeOrbSvg({
  id,
  mode,
  stops,
  ring,
}: {
  id: string;
  mode: 'light' | 'dark';
  stops: readonly [string, string, string];
  ring: boolean;
}) {
  const gradId = `rwb-orb-${id}-${mode}`;
  return (
    <svg className="rwb-sp-orb-svg" viewBox="0 0 56 56" aria-hidden="true">
      <defs>
        <linearGradient id={gradId} x1="82%" y1="14%" x2="18%" y2="86%">
          <stop offset="0%" stopColor={stops[0]} />
          <stop offset="52%" stopColor={stops[1]} />
          <stop offset="100%" stopColor={stops[2]} />
        </linearGradient>
      </defs>
      {ring ? (
        <circle cx="28" cy="28" r="26.5" fill="none" stroke="var(--accent)" strokeWidth="2" />
      ) : null}
      <circle cx="28" cy="28" r="22" fill={`url(#${gradId})`} stroke="currentColor" strokeOpacity="0.14" strokeWidth="1" />
    </svg>
  );
}

const UI_FONT_OPTIONS = [
  ['system', '系统默认'],
  ['hiragino', '冬青黑体'],
  ['serif', '衬线研报（宋体）'],
] as const;

const MONO_FONT_OPTIONS = [
  ['sans', '系统无衬线（推荐）'],
  ['din', '金融窄体（DIN）'],
  ['sf-mono', 'SF Mono'],
  ['menlo', 'Menlo'],
] as const;

const UI_FONT_MAP: Record<string, string> = {
  system: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Segoe UI', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif",
  serif: "Georgia, 'Songti SC', 'STSong', 'Noto Serif CJK SC', serif",
  hiragino: "'Hiragino Sans GB', 'Helvetica Neue', 'PingFang SC', sans-serif",
  heiti: "'Helvetica Neue', 'Heiti SC', 'STHeiti', sans-serif",
};

const MONO_FONT_MAP: Record<string, string> = {
  sans: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif",
  din: "'DIN Alternate', 'Helvetica Neue', -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', sans-serif",
  'sf-mono': "'SF Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
  menlo: "Menlo, ui-monospace, monospace",
  monaco: "Monaco, ui-monospace, monospace",
  courier: "'Courier New', Courier, monospace",
};

const MARKET_COLOR_OPTIONS = [
  ['cn', '红涨绿跌（A股）'],
  ['intl', '绿涨红跌（国际）'],
] as const;

function readExtraAppearance() {
  try {
    const legacyPreset = localStorage.getItem('rwb_theme_preset') || 'zinc';
    const lightPreset = localStorage.getItem('rwb_theme_preset_light') || legacyPreset;
    const darkPreset = localStorage.getItem('rwb_theme_preset_dark') || legacyPreset;
    const rawContrastV3 = localStorage.getItem('rwb_contrast_v3');
    let contrastPct = 0;
    if (rawContrastV3 !== null && rawContrastV3 !== '' && Number.isFinite(Number(rawContrastV3))) {
      contrastPct = Math.min(100, Math.max(0, Math.round(Number(rawContrastV3))));
    }
    const rawTransStr = localStorage.getItem('rwb_glass_transparency_v2');
    let glassTransparency = 100;
    if (rawTransStr !== null && rawTransStr !== '' && Number.isFinite(Number(rawTransStr))) {
      glassTransparency = Math.min(100, Math.max(0, Math.round(Number(rawTransStr))));
    }
    const rawUiFont = localStorage.getItem('rwb_ui_font') || 'system';
    const rawNumFont = localStorage.getItem('rwb_num_font') || localStorage.getItem('rwb_mono_font') || 'sans';
    const marketColor = localStorage.getItem('rwb_market_color') === 'intl' ? 'intl' : 'cn';
    const tabularNums = localStorage.getItem('rwb_tabular_nums') !== 'off';
    return {
      lightPreset,
      darkPreset,
      contrastPct: Math.min(100, Math.max(0, contrastPct)),
      glassTransparency,
      uiFont: UI_FONT_MAP[rawUiFont] ? rawUiFont : 'system',
      monoFont: MONO_FONT_MAP[rawNumFont] ? rawNumFont : 'sans',
      marketColor,
      tabularNums,
    };
  } catch {
    return {
      lightPreset: 'zinc',
      darkPreset: 'zinc',
      contrastPct: 0,
      glassTransparency: 100,
      uiFont: 'system',
      monoFont: 'sans',
      marketColor: 'cn' as const,
      tabularNums: true,
    };
  }
}

function applyExtraAppearance(next: {
  lightPreset: string;
  darkPreset: string;
  contrastPct: number;
  glassTransparency: number;
  uiFont: string;
  monoFont: string;
  marketColor: string;
  tabularNums: boolean;
}) {
  const root = document.documentElement;
  const resolvedMode = root.dataset.theme === 'dark' ? 'dark' : 'light';
  const activePreset = resolvedMode === 'dark' ? next.darkPreset : next.lightPreset;
  if (activePreset && activePreset !== 'zinc') root.dataset.themePreset = activePreset;
  else delete root.dataset.themePreset;
  delete root.dataset.accent;
  root.dataset.marketColor = next.marketColor === 'intl' ? 'intl' : 'cn';
  root.dataset.tabularNums = next.tabularNums ? 'on' : 'off';
  const contrastPct = Math.min(100, Math.max(0, Math.round(next.contrastPct)));
  const contrastT = contrastPct / 100;
  root.style.setProperty('--rwb-contrast-pct', `${contrastPct}%`);
  root.style.setProperty('--rwb-line-mix', `${Math.round(12 + contrastT * 18)}%`);
  root.style.setProperty('--rwb-control-line-mix', `${Math.round(20 + contrastT * 24)}%`);
  root.style.setProperty('--rwb-muted-mix', `${Math.round(56 + contrastT * 26)}%`);
  if (contrastPct > 0) root.dataset.contrastCustom = 'on';
  else delete root.dataset.contrastCustom;
  if (contrastPct >= 80) root.dataset.contrastLevel = 'high';
  else if (contrastPct >= 45) root.dataset.contrastLevel = 'medium';
  else delete root.dataset.contrastLevel;
  const transparency = Math.min(100, Math.max(0, Math.round(next.glassTransparency)));
  const t = transparency / 100;
  const glassOpacity = Math.round(100 - t * 88);
  root.style.setProperty('--rwb-glass-opacity', `${glassOpacity}%`);
  root.style.setProperty('--rwb-glass-panel-opacity', `${Math.round(100 - t * 56)}%`);
  root.style.setProperty('--rwb-glass-rail-opacity', `${Math.round(100 - t * 58)}%`);
  root.style.setProperty('--rwb-glass-card-opacity', `${Math.round(100 - t * 64)}%`);
  root.style.setProperty('--rwb-glass-blur', `${Math.round(t * 16)}px`);
  root.style.setProperty('--rwb-glass-sat', `${Math.round(100 + t * 120)}%`);
  root.style.setProperty('--rwb-glass-bright', (1 + t * 0.06).toFixed(3));
  root.dataset.glass = transparency <= 0 ? 'solid' : transparency >= 45 ? 'liquid' : 'frosted';
  const resolvedUiFont = UI_FONT_MAP[next.uiFont] || UI_FONT_MAP.system;
  root.style.fontFamily = resolvedUiFont;
  if (document.body) document.body.style.fontFamily = resolvedUiFont;
  const resolvedNumFont = MONO_FONT_MAP[next.monoFont] || MONO_FONT_MAP.sans;
  root.style.setProperty('--font-num', resolvedNumFont);
  try {
    localStorage.setItem('rwb_theme_preset_light', next.lightPreset);
    localStorage.setItem('rwb_theme_preset_dark', next.darkPreset);
    localStorage.removeItem('rwb_accent_color');
    localStorage.setItem('rwb_contrast_v3', String(contrastPct));
    localStorage.setItem('rwb_glass_transparency_v2', String(transparency));
    localStorage.setItem('rwb_glass_opacity', String(glassOpacity));
    localStorage.setItem('rwb_ui_font', next.uiFont);
    localStorage.setItem('rwb_num_font', next.monoFont);
    localStorage.setItem('rwb_market_color', next.marketColor === 'intl' ? 'intl' : 'cn');
    localStorage.setItem('rwb_tabular_nums', next.tabularNums ? 'on' : 'off');
  } catch {
    // ignore storage errors
  }
}


export function AppearanceSettingsTab({
  appearanceFields,
  appearanceSync,
  onUpdateAppearance,
}: {
  appearanceFields: AppearanceChoice[];
  appearanceSync?: AppearanceSyncState;
  onUpdateAppearance?: SettingsWorkbenchProps['onUpdateAppearance'];
}) {
  const [appearance, setAppearance] = useState(readAppearanceState);
  const [extra, setExtra] = useState(readExtraAppearance);
  const [resetMessage, setResetMessage] = useState('');
  const contrastSyncTimerRef = useRef<number | null>(null);
  const glassSyncTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (contrastSyncTimerRef.current !== null) {
        window.clearTimeout(contrastSyncTimerRef.current);
      }
      if (glassSyncTimerRef.current !== null) {
        window.clearTimeout(glassSyncTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    applyExtraAppearance(extra);
  }, [extra, appearance.themePreference]);

  useEffect(() => {
    const sync = () => setAppearance(readAppearanceState());
    sync();
    window.addEventListener('rwb-appearance-change', sync);
    return () => window.removeEventListener('rwb-appearance-change', sync);
  }, []);

  const api = (globalThis as { __RWB_APPEARANCE__?: AppearanceApiShape }).__RWB_APPEARANCE__;

  const updateTheme = (value: string) => {
    setResetMessage('');
    api?.controller?.setPreference?.(value);
    setAppearance(readAppearanceState());
    void onUpdateAppearance?.({ themePreference: value });
  };

  const updateDimension = (name: string, value: string) => {
    setResetMessage('');
    api?.appearance?.set?.(name, value);
    setAppearance(readAppearanceState());
    void onUpdateAppearance?.({ [name]: value });
  };

  const handleReset = () => {
    if (api?.resetDefaults) {
      api.resetDefaults();
    } else {
      api?.controller?.setPreference?.('system');
      api?.appearance?.reset?.();
    }
    const defaultExtra = {
      lightPreset: 'zinc',
      darkPreset: 'zinc',
      contrastPct: 0,
      glassTransparency: 100,
      uiFont: 'system',
      monoFont: 'sans',
      marketColor: 'cn',
      tabularNums: true,
    };
    setExtra(defaultExtra);
    applyExtraAppearance(defaultExtra);
    setAppearance(readAppearanceState());
    setResetMessage('');
    void onUpdateAppearance?.({ reset: true });
  };

  const updateContrastFromSlider = (pct: number) => {
    setExtra((prev) => ({ ...prev, contrastPct: pct }));
    const nextContrast = pct >= 75 ? 'high' : 'standard';
    if (contrastSyncTimerRef.current !== null) {
      window.clearTimeout(contrastSyncTimerRef.current);
    }
    contrastSyncTimerRef.current = window.setTimeout(() => {
      contrastSyncTimerRef.current = null;
      if (nextContrast !== appearance.contrast) {
        setResetMessage('');
        api?.appearance?.set?.('contrast', nextContrast);
        setAppearance(readAppearanceState());
      }
      void onUpdateAppearance?.({ contrast: nextContrast });
    }, 250);
  };

  const resolveGlassTier = (transparencyPct: number): 'liquid' | 'frosted' | 'solid' =>
    transparencyPct <= 0 ? 'solid' : transparencyPct >= 45 ? 'liquid' : 'frosted';

  const updateGlassFromSlider = (transparencyPct: number) => {
    setExtra((prev) => ({ ...prev, glassTransparency: transparencyPct }));
    const nextGlass = resolveGlassTier(transparencyPct);
    if (glassSyncTimerRef.current !== null) {
      window.clearTimeout(glassSyncTimerRef.current);
    }
    glassSyncTimerRef.current = window.setTimeout(() => {
      glassSyncTimerRef.current = null;
      if (nextGlass !== appearance.glass) {
        setResetMessage('');
        api?.appearance?.set?.('glass', nextGlass);
        setAppearance(readAppearanceState());
      }
      void onUpdateAppearance?.({ glass: nextGlass });
    }, 250);
  };

  const syncLabel =
    appearanceSync?.message ||
    (appearanceSync?.status === 'synced'
      ? '已同步当前账号外观偏好'
      : appearanceSync?.status === 'saving'
        ? '正在同步外观偏好…'
        : '当前仅保存在本机');

  const fieldDescriptions: Record<string, string> = {
    glass: '控制侧栏与浮层材质风格，推荐使用克制通透或纯色表面。',
    motion: '减少界面过渡动画以提升低功耗或专注阅读体验。',
    density: '调整卡片、表格与表单的留白间距。',
  };

  const hasCustomizedAppearance =
    appearance.themePreference !== 'system' ||
    appearance.fontScale !== 'default' ||
    appearance.contrast !== 'standard' ||
    extra.lightPreset !== 'zinc' ||
    extra.darkPreset !== 'zinc' ||
    extra.contrastPct !== 0 ||
    extra.glassTransparency !== 100 ||
    extra.uiFont !== 'system' ||
    extra.monoFont !== 'sans' ||
    extra.marketColor !== 'cn' ||
    !extra.tabularNums;

  const glassField = appearanceFields.find((f) => f.name === 'glass');
  const densityField = appearanceFields.find((f) => f.name === 'density');
  const motionField = appearanceFields.find((f) => f.name === 'motion');

  return (
    <div className="rwb-settings-stack">
      <div className="workbench-appearance rwb-sp-group">
        <div className="rwb-sp-group-header">
          <div className="rwb-sp-title-with-reset">
            <h2 className="rwb-sp-group-title">配色模式</h2>
            <FieldResetButton
              visible={appearance.themePreference !== 'system'}
              label="配色模式"
              onClick={() => updateTheme('system')}
            />
          </div>
          <div className="rwb-card-actions">
            <span
              className="rwb-sr-only rwb-appearance-sync"
              data-appearance-sync-status={appearanceSync?.status || 'local'}
              role="status"
              aria-live="polite"
            >
              {syncLabel}
            </span>
            <button
              type="button"
              className="rwb-sp-reset-all-btn"
              data-appearance-reset=""
              disabled={!hasCustomizedAppearance}
              onClick={handleReset}
            >
              <ShellIcon name="undo" className="rwb-sp-inline-reset-icon" />
              <span>恢复默认外观</span>
            </button>
          </div>
        </div>

        <div className="rwb-sp-mode-grid appearance-settings" role="radiogroup" aria-label="配色模式">
          {THEME_OPTIONS.map(([value, label]) => {
            const active = appearance.themePreference === value;
            return (
              <label
                key={value}
                className={`rwb-sp-mode-card${active ? ' is-active' : ''}`}
              >
                <input
                  type="radio"
                  name="appearance-theme"
                  value={value}
                  data-theme-option=""
                  checked={active}
                  onChange={() => updateTheme(value)}
                />
                <div className={`rwb-sp-mode-preview is-${value}`} aria-hidden="true">
                  <div className="rwb-sp-mode-rail">
                    <span className="rwb-sp-mode-pill" />
                    <span className="rwb-sp-mode-line" />
                    <span className="rwb-sp-mode-line short" />
                  </div>
                  <div className="rwb-sp-mode-canvas">
                    <div className="rwb-sp-mode-top-row">
                      <span className="rwb-sp-mode-tag" />
                      <div className="rwb-sp-mode-mini-card">
                        <span />
                        <span />
                        <span />
                      </div>
                    </div>
                    <div className="rwb-sp-mode-lines">
                      <span />
                      <span className="short" />
                    </div>
                    <div className="rwb-sp-mode-composer">
                      <span className="rwb-sp-mode-composer-line" />
                      <span className="rwb-sp-mode-composer-dot" />
                    </div>
                  </div>
                </div>
                <span className="rwb-sp-mode-label">{label}</span>
              </label>
            );
          })}
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <div className="rwb-sp-title-with-reset">
            <h2 className="rwb-sp-group-title">主题</h2>
            <FieldResetButton
              visible={extra.lightPreset !== 'zinc' || extra.darkPreset !== 'zinc'}
              label="主题"
              onClick={() => setExtra((prev) => ({ ...prev, lightPreset: 'zinc', darkPreset: 'zinc' }))}
            />
          </div>
        </div>
        <div className="rwb-sp-theme-grid" role="group" aria-label="主题">
          {THEME_PRESET_OPTIONS.map((item) => {
            const lightRing = extra.lightPreset === item.id;
            const darkRing = extra.darkPreset === item.id;
            const active = lightRing || darkRing;
            return (
              <div
                key={item.id}
                role="button"
                tabIndex={0}
                className={`rwb-sp-theme-card${active ? ' is-active' : ''}`}
                data-theme-card={item.id}
                onClick={() =>
                  setExtra((prev) => ({ ...prev, lightPreset: item.id, darkPreset: item.id }))
                }
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    setExtra((prev) => ({ ...prev, lightPreset: item.id, darkPreset: item.id }));
                  }
                }}
              >
                <div className="rwb-sp-orb-pair">
                  <button
                    type="button"
                    className={`rwb-sp-orb-wrap${lightRing ? ' is-ring' : ''}`}
                    aria-label={`${item.label} 浅色主题`}
                    aria-pressed={lightRing}
                    title={`浅色模式使用 ${item.label}`}
                    onClick={(event) => {
                      event.stopPropagation();
                      setExtra((prev) => ({ ...prev, lightPreset: item.id }));
                    }}
                  >
                    <ThemeOrbSvg id={item.id} mode="light" stops={item.lightStops} ring={lightRing} />
                    {lightRing ? (
                      <span className="rwb-sp-orb-badge">
                        <ShellIcon name="sun" className="rwb-sp-orb-badge-icon" />
                      </span>
                    ) : null}
                  </button>
                  <button
                    type="button"
                    className={`rwb-sp-orb-wrap${darkRing ? ' is-ring' : ''}`}
                    aria-label={`${item.label} 深色主题`}
                    aria-pressed={darkRing}
                    title={`深色模式使用 ${item.label}`}
                    onClick={(event) => {
                      event.stopPropagation();
                      setExtra((prev) => ({ ...prev, darkPreset: item.id }));
                    }}
                  >
                    <ThemeOrbSvg id={item.id} mode="dark" stops={item.darkStops} ring={darkRing} />
                    {darkRing ? (
                      <span className="rwb-sp-orb-badge">
                        <ShellIcon name="moon" className="rwb-sp-orb-badge-icon" />
                      </span>
                    ) : null}
                  </button>
                </div>
                <div className="rwb-sp-theme-card-footer">
                  <span>{item.label}</span>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">界面</h2>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <label className="rwb-sp-row-title" htmlFor="appearance-contrast-slider">
                  对比度
                </label>
                <FieldResetButton
                  visible={extra.contrastPct !== 0}
                  label="对比度"
                  onClick={() => updateContrastFromSlider(0)}
                />
              </div>
            </div>
            <div className="rwb-sp-row-control rwb-sp-slider-control">
              <span className="rwb-sp-slider-pill">{extra.contrastPct}%</span>
              <input
                id="appearance-contrast-slider"
                type="range"
                min={0}
                max={100}
                step={1}
                className="rwb-sp-slider"
                style={{ '--slider-pct': `${extra.contrastPct}%` } as Record<string, string>}
                value={extra.contrastPct}
                onDoubleClick={() => updateContrastFromSlider(0)}
                onChange={(event) => {
                  updateContrastFromSlider(Number(event.target.value));
                }}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <label className="rwb-sp-row-title" htmlFor="appearance-glass-opacity-slider">
                  透明度
                </label>
                <FieldResetButton
                  visible={extra.glassTransparency !== 100}
                  label="透明度"
                  onClick={() => updateGlassFromSlider(100)}
                />
              </div>
            </div>
            <div className="rwb-sp-row-control rwb-sp-slider-control">
              <span className="rwb-sp-slider-pill">{extra.glassTransparency}%</span>
              <input
                id="appearance-glass-opacity-slider"
                type="range"
                min={0}
                max={100}
                step={1}
                className="rwb-sp-slider"
                style={{ '--slider-pct': `${extra.glassTransparency}%` } as Record<string, string>}
                value={extra.glassTransparency}
                onDoubleClick={() => updateGlassFromSlider(100)}
                onChange={(event) => {
                  updateGlassFromSlider(Number(event.target.value));
                }}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">涨跌配色</span>
                <FieldResetButton
                  visible={extra.marketColor !== 'cn'}
                  label="涨跌配色"
                  onClick={() => setExtra((prev) => ({ ...prev, marketColor: 'cn' }))}
                />
              </div>
            </div>
            <div className="rwb-sp-row-control">
              <SettingsSelect
                id="appearance-marketColor"
                name="marketColor"
                label="涨跌配色"
                value={extra.marketColor}
                options={MARKET_COLOR_OPTIONS}
                onChange={(value) => setExtra((prev) => ({ ...prev, marketColor: value }))}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">等宽数字对齐</span>
                <FieldResetButton
                  visible={!extra.tabularNums}
                  label="等宽数字对齐"
                  onClick={() => setExtra((prev) => ({ ...prev, tabularNums: true }))}
                />
              </div>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                checked={extra.tabularNums}
                label="等宽数字对齐"
                onChange={(event) => setExtra((prev) => ({ ...prev, tabularNums: event.target.checked }))}
              />
            </div>
          </div>

        </div>
        {glassField ? (
          <select
            id={`appearance-${glassField.name}`}
            className="rwb-sr-only"
            tabIndex={-1}
            aria-hidden="true"
            data-appearance-option={glassField.name}
            value={appearance[glassField.name]}
            onChange={(event) => updateDimension(glassField.name, event.target.value)}
          >
            {glassField.choices.map(([value, title]) => (
              <option key={value} value={value}>
                {title}
              </option>
            ))}
          </select>
        ) : null}
        {densityField ? (
          <select
            id={`appearance-${densityField.name}`}
            className="rwb-sr-only"
            tabIndex={-1}
            aria-hidden="true"
            data-appearance-option={densityField.name}
            value={appearance[densityField.name]}
            onChange={(event) => updateDimension(densityField.name, event.target.value)}
          >
            {densityField.choices.map(([value, title]) => (
              <option key={value} value={value}>
                {title}
              </option>
            ))}
          </select>
        ) : null}
        {motionField ? (
          <select
            id={`appearance-${motionField.name}`}
            className="rwb-sr-only"
            tabIndex={-1}
            aria-hidden="true"
            data-appearance-option={motionField.name}
            value={appearance[motionField.name]}
            onChange={(event) => updateDimension(motionField.name, event.target.value)}
          >
            {motionField.choices.map(([value, title]) => (
              <option key={value} value={value}>
                {title}
              </option>
            ))}
          </select>
        ) : null}
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">字体排版</h2>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-row rwb-sp-row-stacked">
            <div className="rwb-sp-row-top">
              <div className="rwb-sp-row-copy">
                <div className="rwb-sp-title-with-reset">
                  <span className="rwb-sp-row-title">界面字体</span>
                  <FieldResetButton
                    visible={extra.uiFont !== 'system' || appearance.fontScale !== 'default'}
                    label="界面字体"
                    onClick={() => {
                      setExtra((prev) => ({ ...prev, uiFont: 'system' }));
                      updateDimension('fontScale', 'default');
                    }}
                  />
                </div>
                <span className="rwb-sp-row-desc">表格数字与代码以外的界面正文与标题字体。</span>
              </div>
              <div className="rwb-sp-row-control">
                <SettingsSelect
                  id="appearance-uiFont"
                  name="uiFont"
                  label="界面字体"
                  value={extra.uiFont}
                  options={UI_FONT_OPTIONS}
                  onChange={(value) => setExtra((prev) => ({ ...prev, uiFont: value }))}
                />
                <SettingsSelect
                  id="appearance-fontScale"
                  name="fontScale"
                  label="字体缩放"
                  value={appearance.fontScale}
                  options={FONT_SCALE_OPTIONS.map((opt) => [opt.value, opt.label] as const)}
                  onChange={(value) => updateDimension('fontScale', value)}
                />
              </div>
            </div>
            <div
              className="rwb-sp-font-preview"
              style={{ fontFamily: UI_FONT_MAP[extra.uiFont] || UI_FONT_MAP.system }}
            >
              结合 DataHub 财务快照与研究框架，持续跟踪核心标的估值分位与资金共振信号。
            </div>
          </div>

          <div className="rwb-sp-row rwb-sp-row-stacked">
            <div className="rwb-sp-row-top">
              <div className="rwb-sp-row-copy">
                <div className="rwb-sp-title-with-reset">
                  <span className="rwb-sp-row-title">数字与行情字体</span>
                  <FieldResetButton
                    visible={extra.monoFont !== 'sans'}
                    label="数字与行情字体"
                    onClick={() => setExtra((prev) => ({ ...prev, monoFont: 'sans' }))}
                  />
                </div>
                <span className="rwb-sp-row-desc">行情报价、代码、财务数字与 KPI（默认无衬线等宽对齐，代码块独立使用 SF Mono）。</span>
              </div>
              <div className="rwb-sp-row-control">
                <SettingsSelect
                  id="appearance-monoFont"
                  name="monoFont"
                  label="数字与行情字体"
                  value={extra.monoFont}
                  options={MONO_FONT_OPTIONS}
                  onChange={(value) => setExtra((prev) => ({ ...prev, monoFont: value }))}
                />
              </div>
            </div>
            <div
              className="rwb-sp-font-preview is-mono"
              style={{ fontFamily: MONO_FONT_MAP[extra.monoFont] || MONO_FONT_MAP.sans }}
            >
              <span>
                600519.SH  1,528.40  <strong className="positive">+1.84%</strong>  PE(TTM) 21.6x
              </span>
              <span>
                000300.SH  3,912.05  <strong className="negative">-0.42%</strong>  VOL 284.5B
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}


const GENERAL_PREFS_DEFAULT = {
  defaultHome: '#/market',
  rememberLastPage: true,
  sidebarDefaultExpanded: true,
  inAppNotice: true,
  confirmDelete: true,
};

function readGeneralPrefs(username?: string) {
  try {
    const { startup, revision } = readAccountPreferences(username);
    return {
      defaultHome: startup.mode === 'today' ? '#/today' : normalizeDefaultHomeValue(startup.defaultHome),
      rememberLastPage: revision || localStorage.getItem('rwb_remember_last_page') !== null
        ? startup.mode === 'restore_last' || startup.restoreLastView
        : GENERAL_PREFS_DEFAULT.rememberLastPage,
      sidebarDefaultExpanded: localStorage.getItem('rwb_sidebar_default_expanded') !== 'off',
      inAppNotice: localStorage.getItem('rwb_in_app_notice') !== 'off',
      confirmDelete: localStorage.getItem('rwb_confirm_delete') !== 'off',
    };
  } catch {
    return { ...GENERAL_PREFS_DEFAULT };
  }
}

export function GeneralSettingsTab({
  account,
  defaultHomeOptions,
}: {
  defaultHomeOptions: ReadonlyArray<readonly [string, string]>;
  account: SettingsWorkbenchProps['account'];
  discoveryTracking: DiscoveryTrackingDiagnostic;
  onRefreshDiscoveryTracking?: () => void;
  onControlDiscoveryTracking?: SettingsWorkbenchProps['onControlDiscoveryTracking'];
  runtime: RuntimeDiagnosticData | null;
  runtimeRefreshedAt?: string;
  runtimeRefreshPending?: boolean;
  runtimeRefreshError?: string;
  runtimeRefreshErrorCode?: string;
  runtimeRefreshErrorStatus?: number | null;
  onRefreshRuntime?: () => void;
}) {
  const [prefs, setPrefs] = useState(() => readGeneralPrefs(account?.username || undefined));
  const [cacheNotice, setCacheNotice] = useState('');

  const persistPrefs = (next: typeof GENERAL_PREFS_DEFAULT, saveStartup: boolean) => {
    try {
      localStorage.setItem('rwb_sidebar_default_expanded', next.sidebarDefaultExpanded ? 'on' : 'off');
      localStorage.setItem('rwb_in_app_notice', next.inAppNotice ? 'on' : 'off');
      localStorage.setItem('rwb_confirm_delete', next.confirmDelete ? 'on' : 'off');
      if (!saveStartup) return;
      const currentAccount = readAccountPreferences(account?.username || undefined);
      saveAccountPreferences({
        ...currentAccount,
        startup: {
          ...currentAccount.startup,
          mode: next.rememberLastPage ? 'restore_last' : next.defaultHome === '#/today' ? 'today' : 'default',
          defaultHome: next.defaultHome,
          restoreLastView: next.rememberLastPage,
        },
      });
    } catch {
      // ignore storage errors
    }
  };

  const updatePref = <K extends keyof typeof GENERAL_PREFS_DEFAULT>(
    key: K,
    value: (typeof GENERAL_PREFS_DEFAULT)[K],
  ) => {
    setPrefs((prev) => {
      const next = { ...prev, [key]: value };
      persistPrefs(next, key === 'defaultHome' || key === 'rememberLastPage');
      return next;
    });
  };

  const isGeneralCustomized =
    prefs.defaultHome !== GENERAL_PREFS_DEFAULT.defaultHome ||
    prefs.rememberLastPage !== GENERAL_PREFS_DEFAULT.rememberLastPage ||
    prefs.sidebarDefaultExpanded !== GENERAL_PREFS_DEFAULT.sidebarDefaultExpanded ||
    prefs.inAppNotice !== GENERAL_PREFS_DEFAULT.inAppNotice ||
    prefs.confirmDelete !== GENERAL_PREFS_DEFAULT.confirmDelete;

  const resetGeneralPrefs = () => {
    const next = { ...GENERAL_PREFS_DEFAULT };
    setPrefs(next);
    persistPrefs(next, true);
  };

  const clearUiCache = () => {
    try {
      const keepPrefixes = [
        'rwb_theme_',
        'rwb_contrast_',
        'rwb_glass_',
        'rwb_ui_font',
        'rwb_mono_font',
        'rwb_market_color',
        'rwb_tabular_nums',
        'rwb.appearance.',
        'research-web.appearance.',
        'rwb_default_home',
        'rwb_remember_last_page',
        'rwb.account_prefs.v1.',
        'rwb_sidebar_default_expanded',
        'rwb_in_app_notice',
        'rwb_confirm_delete',
        'rwb-chart-presets-',
        'rwb.harness.bridge.',
        'rwb.harness_bridge.',
        'rwb.skill_usage.',
      ];
      const keysToRemove: string[] = [];
      for (let i = 0; i < localStorage.length; i += 1) {
        const k = localStorage.key(i);
        if (!k) continue;
        if (!keepPrefixes.some((p) => k.startsWith(p))) {
          keysToRemove.push(k);
        }
      }
      keysToRemove.forEach((k) => localStorage.removeItem(k));
      sessionStorage.clear();
      setCacheNotice(
        keysToRemove.length > 0
          ? `已清理 ${keysToRemove.length} 项本地界面缓存（保留外观、图表方案与所有连接凭据）。`
          : '当前无多余界面缓存，已清空会话临时状态。',
      );
    } catch {
      setCacheNotice('清理本地缓存失败，请检查浏览器存储权限。');
    }
  };

  return (
    <div className="rwb-settings-stack">
      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">工作台</h2>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">默认首页</span>
              <span className="rwb-sp-row-desc">打开工作台时默认进入的一级研究视图。</span>
            </div>
            <div className="rwb-sp-row-control">
              <SettingsSelect
                id="general-default-home"
                name="defaultHome"
                label="默认首页"
                value={prefs.defaultHome}
                options={defaultHomeOptions}
                onChange={(value) => updatePref('defaultHome', value)}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">记住上次访问页面</span>
              <span className="rwb-sp-row-desc">重新打开工作台时自动回到上次离开的视图（优先于默认首页）。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="general-remember-last-page"
                label=""
                checked={prefs.rememberLastPage}
                onChange={(event) => updatePref('rememberLastPage', event.target.checked)}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">默认展开二级侧边栏</span>
              <span className="rwb-sp-row-desc">进入市场、资产、情报等模块时默认保持二级导航展开。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="general-sidebar-expanded"
                label=""
                checked={prefs.sidebarDefaultExpanded}
                onChange={(event) => updatePref('sidebarDefaultExpanded', event.target.checked)}
              />
            </div>
          </div>
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">交互与提示</h2>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">应用内通知</span>
              <span className="rwb-sp-row-desc">数据刷新、研究任务或策略回测完成时在页面内提示。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="general-in-app-notice"
                label=""
                checked={prefs.inAppNotice}
                onChange={(event) => updatePref('inAppNotice', event.target.checked)}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">删除前确认</span>
              <span className="rwb-sp-row-desc">删除观察池标的、研究记录或交付渠道前弹出确认。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="general-confirm-delete"
                label=""
                checked={prefs.confirmDelete}
                onChange={(event) => updatePref('confirmDelete', event.target.checked)}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">常用快捷键</span>
              <span className="rwb-sp-row-desc">在工作台与设置中心内可直接使用的键盘快捷操作。</span>
            </div>
            <div className="rwb-sp-kbd-list" aria-label="常用快捷键">
              <span className="rwb-sp-kbd-chip"><kbd>/</kbd> 搜设置</span>
              <span className="rwb-sp-kbd-chip"><kbd>⌘K</kbd> 全局搜索</span>
              <span className="rwb-sp-kbd-chip"><kbd>Esc</kbd> 关闭弹窗</span>
            </div>
          </div>
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">本地数据与重置</h2>
        </div>
        <div className="rwb-sp-card">
          {cacheNotice ? (
            <div className="rwb-sp-substatus is-live">
              <span className="rwb-sp-dot is-live" aria-hidden="true" />
              <span>{cacheNotice}</span>
            </div>
          ) : null}
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">清理界面缓存</span>
              <span className="rwb-sp-row-desc">清除浏览器内临时筛选与折叠缓存，不影响数据源、模型凭据与历史数据。</span>
            </div>
            <button type="button" className="rwb-sp-btn" onClick={clearUiCache}>
              清理缓存
            </button>
          </div>
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">恢复默认通用设置</span>
              <span className="rwb-sp-row-desc">将默认首页、侧边栏与交互提示还原为出厂默认值。</span>
            </div>
            <button
              type="button"
              className="rwb-sp-btn"
              disabled={!isGeneralCustomized}
              onClick={resetGeneralPrefs}
            >
              恢复默认
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

