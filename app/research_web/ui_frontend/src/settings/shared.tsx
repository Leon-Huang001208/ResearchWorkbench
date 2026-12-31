import { useEffect, useRef, useState } from 'react';
import { ShellIcon } from '../icons';
import type {
  ChartChipSettings,
  ChartPreferencesData,
  DeliveryChannelItem,
  DeliveryChannelSavePayload,
} from './types';

export const THEME_OPTIONS: ReadonlyArray<readonly [string, string]> = [
  ['system', '跟随系统'],
  ['light', '浅色'],
  ['dark', '深色'],
];

export const FONT_SCALE_OPTIONS = [
  { value: 'compact', label: '紧凑' },
  { value: 'default', label: '标准' },
  { value: 'large', label: '大号' },
] as const;

export const RAIL_MODE_OPTIONS = [
  { value: 'standard', label: '标准导航栏' },
  { value: 'compact', label: '紧凑导航栏' },
] as const;

export const CHANNEL_KIND_OPTIONS: ReadonlyArray<readonly [DeliveryChannelItem['kind'], string]> = [
  ['webhook', '签名 Webhook'],
  ['smtp', 'SMTP 邮件'],
  ['feishu', '飞书机器人'],
  ['feishu_app', '飞书自建应用（单聊）'],
  ['wecom', '企业微信机器人'],
  ['dingtalk', '钉钉机器人'],
];

export const FEISHU_RECEIVE_ID_TYPE_OPTIONS: ReadonlyArray<
  readonly [NonNullable<DeliveryChannelSavePayload['receive_id_type']>, string]
> = [
  ['open_id', '个人 open_id'],
  ['user_id', '用户 user_id'],
  ['chat_id', '群聊 chat_id'],
];

export const INDICATOR_DEFS: ReadonlyArray<{
  id: string;
  name: string;
  fields: ReadonlyArray<{ key: string; label: string; min: number; max: number; step: number; integer: boolean; def: number }>;
}> = [
  { id: 'volume', name: '成交量', fields: [{ key: 'short', label: '短期', min: 1, max: 250, step: 1, integer: true, def: 5 }, { key: 'long', label: '长期', min: 1, max: 250, step: 1, integer: true, def: 10 }] },
  { id: 'macd', name: 'MACD', fields: [{ key: 'fast', label: '快线', min: 1, max: 250, step: 1, integer: true, def: 12 }, { key: 'slow', label: '慢线', min: 2, max: 250, step: 1, integer: true, def: 26 }, { key: 'signal', label: '信号线', min: 1, max: 250, step: 1, integer: true, def: 9 }] },
  { id: 'kdj', name: 'KDJ', fields: [{ key: 'period', label: '周期', min: 1, max: 250, step: 1, integer: true, def: 9 }, { key: 'k', label: 'K', min: 1, max: 250, step: 1, integer: true, def: 3 }, { key: 'd', label: 'D', min: 1, max: 250, step: 1, integer: true, def: 3 }] },
  { id: 'rsi', name: 'RSI', fields: [{ key: 'short', label: '短', min: 1, max: 248, step: 1, integer: true, def: 6 }, { key: 'middle', label: '中', min: 2, max: 249, step: 1, integer: true, def: 12 }, { key: 'long', label: '长', min: 3, max: 250, step: 1, integer: true, def: 24 }] },
  { id: 'boll', name: 'BOLL', fields: [{ key: 'period', label: '周期', min: 2, max: 250, step: 1, integer: true, def: 20 }, { key: 'deviation', label: '倍数', min: 0.1, max: 10, step: 0.1, integer: false, def: 2 }] },
  { id: 'wr', name: 'W&R', fields: [{ key: 'long', label: '长期', min: 2, max: 250, step: 1, integer: true, def: 10 }, { key: 'short', label: '短期', min: 1, max: 249, step: 1, integer: true, def: 6 }] },
  { id: 'sar', name: 'SAR', fields: [{ key: 'step', label: '步长', min: 0.001, max: 1, step: 0.001, integer: false, def: 0.02 }, { key: 'maximum', label: '极值', min: 0.001, max: 1, step: 0.001, integer: false, def: 0.2 }] },
  { id: 'dmi', name: 'DMI', fields: [{ key: 'period', label: '周期', min: 2, max: 250, step: 1, integer: true, def: 14 }, { key: 'adx', label: 'ADX', min: 1, max: 250, step: 1, integer: true, def: 6 }] },
  { id: 'cci', name: 'CCI', fields: [{ key: 'period', label: '周期', min: 2, max: 250, step: 1, integer: true, def: 14 }] },
  { id: 'bias', name: 'BIAS', fields: [{ key: 'short', label: '短', min: 1, max: 248, step: 1, integer: true, def: 6 }, { key: 'middle', label: '中', min: 2, max: 249, step: 1, integer: true, def: 12 }, { key: 'long', label: '长', min: 3, max: 250, step: 1, integer: true, def: 24 }] },
  { id: 'roc', name: 'ROC', fields: [{ key: 'period', label: '周期', min: 1, max: 250, step: 1, integer: true, def: 12 }, { key: 'average', label: '均线', min: 1, max: 250, step: 1, integer: true, def: 6 }] },
  { id: 'obv', name: 'OBV', fields: [{ key: 'average', label: '均线', min: 1, max: 250, step: 1, integer: true, def: 30 }] },
  { id: 'vr', name: 'VR', fields: [{ key: 'period', label: '周期', min: 1, max: 250, step: 1, integer: true, def: 26 }, { key: 'average', label: '均线', min: 1, max: 250, step: 1, integer: true, def: 6 }] },
  { id: 'emv', name: 'EMV', fields: [{ key: 'period', label: '周期', min: 1, max: 250, step: 1, integer: true, def: 14 }, { key: 'average', label: '均线', min: 1, max: 250, step: 1, integer: true, def: 9 }] },
  { id: 'atr', name: 'ATR', fields: [{ key: 'period', label: '周期', min: 1, max: 250, step: 1, integer: true, def: 14 }] },
];

export const DEFAULT_PANELS = ['volume'];
export const DEFAULT_FAVORITES = ['volume', 'macd', 'kdj', 'rsi', 'boll', 'wr', 'sar'];

export const DEFAULT_CHIP_SETTINGS: ChartChipSettings = {
  algorithm: 'triangle',
  decay: 1,
  peakUpperPct: 10,
  peakLowerPct: 10,
  showPeak: true,
  ageShort: 2,
  ageMiddle: 10,
  ageLong: 100,
  visibleAges: ['long', 'middle', 'short', 'ultra'],
  overlayEnabled: false,
  overlayDays: 100,
};

export const CHIP_AGE_LABELS: ReadonlyArray<readonly [string, string]> = [
  ['long', '长线筹码'],
  ['middle', '中线筹码'],
  ['short', '短线筹码'],
  ['ultra', '超短筹码'],
];

export function defaultIndicatorSettingsMap(): Record<string, Record<string, number>> {
  const result: Record<string, Record<string, number>> = {};
  for (const def of INDICATOR_DEFS) {
    const entry: Record<string, number> = {};
    for (const field of def.fields) entry[field.key] = field.def;
    result[def.id] = entry;
  }
  return result;
}

export function normalizeChartPreferencesDraft(input: ChartPreferencesData | null): ChartPreferencesData {
  const defaults = defaultIndicatorSettingsMap();
  const rawIndicators = input?.indicator_settings || {};
  const indicator_settings: Record<string, Record<string, number>> = {};
  for (const def of INDICATOR_DEFS) {
    indicator_settings[def.id] = { ...defaults[def.id], ...(rawIndicators[def.id] || {}) };
  }
  const chip = input?.chip_settings || DEFAULT_CHIP_SETTINGS;
  return {
    panels: Array.isArray(input?.panels) ? [...input.panels] : [...DEFAULT_PANELS],
    favorites: Array.isArray(input?.favorites) ? [...input.favorites] : [...DEFAULT_FAVORITES],
    indicator_settings,
    chip_settings: {
      ...DEFAULT_CHIP_SETTINGS,
      ...chip,
      visibleAges: Array.isArray(chip.visibleAges) ? [...chip.visibleAges] : [...DEFAULT_CHIP_SETTINGS.visibleAges],
    },
  };
}


export function SettingsSelect({
  id,
  name,
  label,
  value,
  options,
  disabled,
  onChange,
}: {
  id: string;
  name: string;
  label: string;
  value: string;
  options: ReadonlyArray<readonly [string, string]>;
  disabled?: boolean;
  onChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const prevValueRef = useRef(value);
  const [rollSeq, setRollSeq] = useState(0);
  const activeIndex = Math.max(0, options.findIndex(([optVal]) => optVal === value));
  const activeOption = options[activeIndex] || options[0];
  const [hoveredIndex, setHoveredIndex] = useState<number | null>(null);
  const gliderIndex = hoveredIndex !== null ? hoveredIndex : activeIndex;

  useEffect(() => {
    if (prevValueRef.current !== value) {
      prevValueRef.current = value;
      setRollSeq((seq) => seq + 1);
    }
  }, [value]);

  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);

  useEffect(() => {
    if (!open) {
      setHoveredIndex(null);
      return;
    }
    const onPointerDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        setOpen(false);
      } else if (event.key === 'ArrowDown') {
        event.preventDefault();
        setHoveredIndex((prev) => ((prev !== null ? prev : activeIndex) + 1) % options.length);
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        setHoveredIndex((prev) => ((prev !== null ? prev : activeIndex) - 1 + options.length) % options.length);
      } else if (event.key === 'Enter' && hoveredIndex !== null && options[hoveredIndex]) {
        event.preventDefault();
        onChange(options[hoveredIndex][0]);
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, [open, activeIndex, hoveredIndex, options, onChange]);

  return (
    <div ref={rootRef} className={`rwb-sp-dropdown${open ? ' is-open' : ''}`}>
      <select
        id={id}
        className="rwb-sr-only"
        tabIndex={-1}
        aria-hidden="true"
        data-appearance-option={name}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      >
        {options.map(([optVal, optLabel]) => (
          <option key={optVal} value={optVal}>
            {optLabel}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="rwb-sp-dropdown-trigger"
        aria-label={label}
        aria-haspopup="listbox"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => {
          if (!disabled) setOpen((prev) => !prev);
        }}
      >
        <span
          key={rollSeq}
          className={rollSeq > 0 ? 'rwb-sp-dropdown-value is-rolling' : 'rwb-sp-dropdown-value'}
        >
          {activeOption?.[1] || value}
        </span>
        <ShellIcon name="chevron" className="rwb-sp-dropdown-chevron" />
      </button>
      <div
        className="rwb-sp-dropdown-menu"
        role="listbox"
        aria-label={label}
        aria-hidden={!open}
        onMouseLeave={() => setHoveredIndex(null)}
      >
        <span
          className="rwb-sp-dropdown-glider"
          aria-hidden="true"
          style={{
            transform: `translateY(calc(${gliderIndex} * (1.75rem + 2px)))`,
          }}
        />
        {options.map(([optVal, optLabel], idx) => {
          const selected = optVal === value;
          return (
            <button
              key={optVal}
              type="button"
              role="option"
              tabIndex={open ? 0 : -1}
              aria-selected={selected}
              className={`rwb-sp-dropdown-option${selected ? ' is-selected' : ''}`}
              onMouseEnter={() => setHoveredIndex(idx)}
              onFocus={() => setHoveredIndex(idx)}
              onClick={() => {
                onChange(optVal);
                setOpen(false);
              }}
            >
              {optLabel}
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function FieldResetButton({
  visible,
  label,
  onClick,
}: {
  visible: boolean;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className={`rwb-sp-inline-reset${visible ? ' is-visible' : ''}`}
      aria-label={`恢复${label}默认`}
      aria-hidden={!visible}
      tabIndex={visible ? 0 : -1}
      title={`恢复${label}默认`}
      onClick={onClick}
    >
      <ShellIcon name="undo" className="rwb-sp-inline-reset-icon" />
    </button>
  );
}

