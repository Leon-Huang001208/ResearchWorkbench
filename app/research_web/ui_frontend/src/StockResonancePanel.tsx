import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, GlassCard } from './components';
import './styles/batch4-research-depth.css';

export type ChartOverlayId =
  | 'volume_anomaly'
  | 'platform_breakout'
  | 'chanlun_stroke'
  | 'event_markers';

const CHART_OVERLAY_DEFS: ReadonlyArray<{
  id: ChartOverlayId;
  label: string;
  hint: string;
}> = [
  { id: 'volume_anomaly', label: '量能异动', hint: '识别高位放量滞涨与缩量回踩支撑（待接入图表渲染）' },
  { id: 'platform_breakout', label: '平台突破', hint: '标注箱体上沿、前高压力与突破有效性（待接入图表渲染）' },
  { id: 'chanlun_stroke', label: '缠论笔', hint: '辅助判别顶底分型、中枢震荡与背驰点（待接入图表渲染）' },
  { id: 'event_markers', label: '事件节点', hint: '对照公告、业绩预告与政策催化时间窗（待接入图表渲染）' },
];

export type ResonanceStance = 'bullish' | 'neutral' | 'bearish' | 'unknown';

export type ResonanceDimensionId =
  | 'fundamental'
  | 'prosperity'
  | 'capital'
  | 'policy'
  | 'sentiment'
  | 'technical'
  | 'macro_risk';

interface ResonanceDimensionDef {
  id: ResonanceDimensionId;
  index: string;
  title: string;
  tag: string;
  placeholder: string;
}

const RESONANCE_DIMENSIONS: ReadonlyArray<ResonanceDimensionDef> = [
  {
    id: 'fundamental',
    index: '01',
    title: '基本面与经营',
    tag: '公司阿尔法',
    placeholder: '营收/利润增速、毛利率、订单拐点与估值分位…',
  },
  {
    id: 'prosperity',
    index: '02',
    title: '行业景气度',
    tag: '中观贝塔',
    placeholder: '高频量价、库存周期、CapEx 斜率与同业验证…',
  },
  {
    id: 'capital',
    index: '03',
    title: '资金与筹码',
    tag: '资金博弈',
    placeholder: '主力净流向、机构/北向持仓、两融与套牢盘…',
  },
  {
    id: 'policy',
    index: '04',
    title: '政策与事件',
    tag: '事件窗口',
    placeholder: '产业政策、监管定调、财报/回购/解禁窗口…',
  },
  {
    id: 'sentiment',
    index: '05',
    title: '情绪与题材',
    tag: '主线情绪',
    placeholder: '主线共振度、接力阶段、拥挤度与预期差…',
  },
  {
    id: 'technical',
    index: '06',
    title: '量价与技术',
    tag: '量价择时',
    placeholder: '均线趋势、平台突破/缠论结构与相对动量…',
  },
  {
    id: 'macro_risk',
    index: '07',
    title: '系统性风险',
    tag: '风险底线',
    placeholder: '大盘 ERP/市场宽度、宏观流动性与板块联动回撤…',
  },
];

const STANCE_META: Record<
  ResonanceStance,
  { label: string; shortLabel: string; tone: 'success' | 'neutral' | 'danger' | 'warning' }
> = {
  bullish: { label: '正向', shortLabel: '正向', tone: 'success' },
  neutral: { label: '中性', shortLabel: '中性', tone: 'neutral' },
  bearish: { label: '负向/警惕', shortLabel: '警惕', tone: 'danger' },
  unknown: { label: '待核验', shortLabel: '待验', tone: 'warning' },
};

interface DimensionEntry {
  stance: ResonanceStance;
  note: string;
}

type ResonanceState = Record<ResonanceDimensionId, DimensionEntry>;

function createEmptyResonance(): ResonanceState {
  return {
    fundamental: { stance: 'unknown', note: '' },
    prosperity: { stance: 'unknown', note: '' },
    capital: { stance: 'unknown', note: '' },
    policy: { stance: 'unknown', note: '' },
    sentiment: { stance: 'unknown', note: '' },
    technical: { stance: 'unknown', note: '' },
    macro_risk: { stance: 'unknown', note: '' },
  };
}

const VALID_STANCES = new Set<ResonanceStance>(['bullish', 'neutral', 'bearish', 'unknown']);

function normalizeDimensionEntry(raw: unknown): DimensionEntry {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return { stance: 'unknown', note: '' };
  }
  const obj = raw as { stance?: unknown; note?: unknown };
  const stance: ResonanceStance =
    typeof obj.stance === 'string' && VALID_STANCES.has(obj.stance as ResonanceStance)
      ? (obj.stance as ResonanceStance)
      : 'unknown';
  const note = typeof obj.note === 'string' ? obj.note : '';
  return { stance, note };
}

function loadResonanceState(storageKey: string): ResonanceState {
  const empty = createEmptyResonance();
  const parsed = readJsonStorage<unknown>(storageKey, null);
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return empty;
  }
  const record = parsed as Record<string, unknown>;
  for (const def of RESONANCE_DIMENSIONS) {
    empty[def.id] = normalizeDimensionEntry(record[def.id]);
  }
  return empty;
}

function readJsonStorage<T>(key: string, fallback: T): T {
  try {
    const raw = globalThis.localStorage?.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function writeJsonStorage(key: string, value: unknown): void {
  try {
    globalThis.localStorage?.setItem(key, JSON.stringify(value));
  } catch {
    // Ignore storage quota or private-mode errors.
  }
}

const VALID_OVERLAY_IDS = new Set<string>(CHART_OVERLAY_DEFS.map((item) => item.id));

function readActiveOverlays(storageKey: string): ChartOverlayId[] {
  const saved = readJsonStorage<string[]>(storageKey, []);
  return Array.isArray(saved)
    ? saved.filter((id): id is ChartOverlayId => VALID_OVERLAY_IDS.has(id))
    : [];
}

export function KlineOverlayToolbar({
  symbol,
}: {
  symbol: string;
}) {
  const storageKey = `rwb.kline.overlays:${symbol || 'default'}`;
  const [activeOverlays, setActiveOverlays] = useState<ChartOverlayId[]>(() =>
    readActiveOverlays(storageKey),
  );

  useEffect(() => {
    setActiveOverlays(readActiveOverlays(storageKey));
  }, [storageKey]);

  useEffect(() => {
    writeJsonStorage(storageKey, activeOverlays);
    try {
      globalThis.dispatchEvent?.(
        new CustomEvent('rwb:chart-overlays', {
          detail: { symbol, overlays: activeOverlays },
        }),
      );
    } catch {
      // Ignore non-browser environments.
    }
  }, [activeOverlays, storageKey, symbol]);

  const toggleOverlay = (id: ChartOverlayId) => {
    setActiveOverlays((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  };

  return (
    <div className="rwb-kline-overlay-bar" data-kline-overlay-bar="">
      <div className="rwb-kline-overlay-head">
        <span className="rwb-kline-overlay-title">形态图层</span>
        <div className="rwb-kline-overlay-chips" role="group" aria-label="K 线形态叠加开关">
          {CHART_OVERLAY_DEFS.map((item) => {
            const active = activeOverlays.includes(item.id);
            return (
              <button
                key={item.id}
                type="button"
                className={`rwb-overlay-chip${active ? ' is-active' : ''}`}
                aria-pressed={active}
                data-kline-overlay={item.id}
                title={item.hint}
                onClick={() => toggleOverlay(item.id)}
              >
                {item.label}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}

export function StockResonancePanel({
  symbol,
  assetName,
}: {
  symbol: string;
  assetName?: string;
}) {
  const storageKey = `rwb.stock.resonance:${symbol || 'default'}`;
  const [entries, setEntries] = useState<ResonanceState>(() => loadResonanceState(storageKey));
  const [copied, setCopied] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);
  const [undoSnapshot, setUndoSnapshot] = useState<ResonanceState | null>(null);
  const [justSaved, setJustSaved] = useState(false);
  const undoTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const savedTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const markAutoSaved = () => {
    setJustSaved(true);
    if (savedTimerRef.current) globalThis.clearTimeout?.(savedTimerRef.current);
    savedTimerRef.current = globalThis.setTimeout?.(() => {
      setJustSaved(false);
    }, 2000) ?? null;
  };

  useEffect(() => {
    setEntries(loadResonanceState(storageKey));
    setCopied(false);
    setConfirmReset(false);
    setUndoSnapshot(null);
    setJustSaved(false);
  }, [storageKey]);

  useEffect(() => {
    return () => {
      if (undoTimerRef.current) globalThis.clearTimeout?.(undoTimerRef.current);
      if (savedTimerRef.current) globalThis.clearTimeout?.(savedTimerRef.current);
    };
  }, []);

  const updateDimension = (
    id: ResonanceDimensionId,
    patch: Partial<DimensionEntry>,
  ) => {
    setConfirmReset(false);
    setUndoSnapshot(null);
    setEntries((prev) => {
      const next: ResonanceState = {
        ...prev,
        [id]: { ...normalizeDimensionEntry(prev[id]), ...patch },
      };
      writeJsonStorage(storageKey, next);
      return next;
    });
    markAutoSaved();
  };

  const summary = useMemo(() => {
    let bullish = 0;
    let bearish = 0;
    let neutral = 0;
    let unknown = 0;
    for (const def of RESONANCE_DIMENSIONS) {
      const stance = entries[def.id].stance;
      if (stance === 'bullish') bullish += 1;
      else if (stance === 'bearish') bearish += 1;
      else if (stance === 'neutral') neutral += 1;
      else unknown += 1;
    }

    let label = '待补充核验';
    let tone: 'success' | 'neutral' | 'danger' | 'warning' = 'warning';
    if (entries.macro_risk.stance === 'bearish' && bullish >= 2) {
      label = '系统性风险制约·谨慎控制仓位';
      tone = 'danger';
    } else if (bullish >= 4 && bearish === 0) {
      label = '多维共振偏多';
      tone = 'success';
    } else if (
      (entries.capital.stance === 'bullish' || entries.sentiment.stance === 'bullish') &&
      entries.fundamental.stance !== 'bullish'
    ) {
      label = '资金/情绪驱动·基本面待验';
      tone = 'warning';
    } else if (bearish >= 3) {
      label = '多维承压偏空';
      tone = 'danger';
    } else if (bullish > 0 || bearish > 0 || neutral > 0) {
      label = '多空分歧·继续跟踪';
      tone = 'neutral';
    }
    return { bullish, bearish, neutral, unknown, label, tone };
  }, [entries]);

  const buildBriefMarkdown = () => {
    const title = assetName ? `${assetName} (${symbol})` : symbol || '当前标的';
    const lines = [
      `# 个股七维共振研判清单 — ${title}`,
      `- 汇总判别：${summary.label}（正向 ${summary.bullish} / 中性 ${summary.neutral} / 负向 ${summary.bearish} / 待核验 ${summary.unknown}）`,
      `- 推荐调用技能：\`stock-resonance-analysis\``,
      '',
      '| 维度 | 方向 | 关键事实/反证 |',
      '| --- | --- | --- |',
      ...RESONANCE_DIMENSIONS.map((def) => {
        const entry = entries[def.id];
        const note = entry.note.trim().replace(/\|/g, '\\|') || '（待补充可核验证据）';
        return `| ${def.title} | ${STANCE_META[entry.stance].label} | ${note} |`;
      }),
    ];
    return lines.join('\n');
  };

  const handleCopyBrief = async () => {
    const md = buildBriefMarkdown();
    try {
      await globalThis.navigator?.clipboard?.writeText(md);
      setCopied(true);
      globalThis.setTimeout?.(() => setCopied(false), 2200);
    } catch {
      setCopied(false);
    }
  };

  const hasModified = RESONANCE_DIMENSIONS.some(
    (def) => entries[def.id].stance !== 'unknown' || entries[def.id].note.trim() !== '',
  );

  const confirmAndReset = () => {
    const previous = entries;
    const fresh = createEmptyResonance();
    setEntries(fresh);
    writeJsonStorage(storageKey, fresh);
    setConfirmReset(false);
    setUndoSnapshot(previous);
    markAutoSaved();
    if (undoTimerRef.current) globalThis.clearTimeout?.(undoTimerRef.current);
    undoTimerRef.current = globalThis.setTimeout?.(() => {
      setUndoSnapshot(null);
    }, 6000) ?? null;
  };

  const handleUndoReset = () => {
    if (!undoSnapshot) return;
    const restored = undoSnapshot;
    setUndoSnapshot(null);
    if (undoTimerRef.current) globalThis.clearTimeout?.(undoTimerRef.current);
    setEntries(restored);
    writeJsonStorage(storageKey, restored);
    markAutoSaved();
  };

  return (
    <GlassCard
      title="七维共振研判"
      className="rwb-resonance-card"
      data-stock-resonance-panel=""
      actions={
        <div className="rwb-resonance-actions">
          <span className={`rwb-resonance-autosave${justSaved ? ' is-saved' : ''}`} data-resonance-autosave="" role="status">
            {justSaved ? '已自动保存至本机 · 刚刚' : '已自动保存至本机'}
          </span>
          <div className="rwb-resonance-tally" aria-label="七维方向分布">
            <span className="is-bullish">多 <strong>{summary.bullish}</strong></span>
            <span className="is-neutral">中 <strong>{summary.neutral}</strong></span>
            <span className="is-bearish">空 <strong>{summary.bearish}</strong></span>
            <span className="is-unknown">待 <strong>{summary.unknown}</strong></span>
          </div>
          <Badge tone={summary.tone}>{summary.label}</Badge>
          {confirmReset ? (
            <span
              className="rwb-resonance-confirm"
              role="group"
              aria-label="确认重置共振研判"
              onKeyDown={(e) => {
                if (e.key === 'Escape') {
                  e.stopPropagation();
                  setConfirmReset(false);
                }
              }}
            >
              <Button
                type="button"
                variant="danger"
                size="sm"
                data-resonance-reset-confirm=""
                onClick={confirmAndReset}
              >
                确认重置
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                data-resonance-reset-cancel=""
                onClick={() => setConfirmReset(false)}
              >
                取消
              </Button>
            </span>
          ) : undoSnapshot ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              data-resonance-undo=""
              onClick={handleUndoReset}
            >
              已重置 · 撤销
            </Button>
          ) : (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              data-resonance-reset=""
              disabled={!hasModified}
              onClick={() => setConfirmReset(true)}
            >
              重置
            </Button>
          )}
          <Button type="button" variant="secondary" size="sm" onClick={handleCopyBrief}>
            {copied ? '已复制' : '复制简报'}
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-expanded={!collapsed}
            onClick={() => setCollapsed((prev) => !prev)}
          >
            {collapsed ? '展开' : '收起'}
          </Button>
        </div>
      }
    >
      {collapsed ? null : (
        <div className="rwb-resonance-grid">
          {RESONANCE_DIMENSIONS.map((def) => {
            const entry = entries[def.id];
            return (
              <div
                key={def.id}
                className={`rwb-resonance-item is-${entry.stance}`}
                data-resonance-dim={def.id}
              >
                <div className="rwb-resonance-item-head">
                  <div className="rwb-resonance-title-wrap">
                    <span className="rwb-resonance-idx">{def.index}</span>
                    <strong>{def.title}</strong>
                  </div>
                  <span className="rwb-resonance-tag">{def.tag}</span>
                </div>

                <div className="rwb-stance-group" role="group" aria-label={`${def.title}方向选择`}>
                  {(['bullish', 'neutral', 'bearish', 'unknown'] as const).map((stance) => (
                    <button
                      key={stance}
                      type="button"
                      data-stance={stance}
                      aria-pressed={entry.stance === stance}
                      className={`rwb-stance-btn${entry.stance === stance ? ' is-selected' : ''}`}
                      onClick={() => updateDimension(def.id, { stance })}
                    >
                      {STANCE_META[stance].shortLabel}
                    </button>
                  ))}
                </div>

                <input
                  type="text"
                  className="rwb-input rwb-resonance-note"
                  value={entry.note}
                  placeholder={def.placeholder}
                  aria-label={`${def.title}事实备注`}
                  onChange={(e) => updateDimension(def.id, { note: e.target.value })}
                />
              </div>
            );
          })}
        </div>
      )}
    </GlassCard>
  );
}
