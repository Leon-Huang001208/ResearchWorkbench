import { useCallback, useMemo, useState } from 'react';
import { Button, GlassModal } from '../components';
import { ShellIcon } from '../icons';

export const SELECT_TO_ASK_EVENT = 'rwb:select-to-ask' as const;
export const SELECT_TO_ASK_FINGPT_HASH = '#/fingpt?view=ask' as const;

export interface SupportResistanceLevel {
  id: string;
  kind: 'resistance' | 'support';
  label: string;
  price: number;
  band_low?: number | null;
  band_high?: number | null;
  touches?: number | null;
  last_touch_date?: string | null;
  strength_score?: number | null;
}

export interface BosPoint {
  id?: string;
  date: string;
  price: number;
  direction: 'bullish' | 'bearish';
  label: string;
  ref_swing_date?: string | null;
  ref_price?: number | null;
}

export interface FvgZone {
  id: string;
  direction: 'bullish' | 'bearish';
  start_date: string;
  end_date: string;
  low: number;
  high: number;
  filled?: boolean;
  filled_date?: string | null;
  label?: string | null;
}

export interface OrderBlock {
  id: string;
  direction: 'bullish' | 'bearish';
  date: string;
  end_date?: string | null;
  low: number;
  high: number;
  label?: string | null;
}

export interface FactorBreakdownItem {
  category?: string | null;
  name: string;
  value?: number | string | null;
  contrib?: number | null;
  unit?: string | null;
  note?: string | null;
}

export interface DivisionVerdictItem {
  division: string;
  label?: string | null;
  stance: string;
  confidence?: number | null;
  pit_note?: string | null;
}

export interface TimingZone {
  id: string;
  start_date: string;
  end_date: string;
  regime: 'bullish' | 'cautious' | 'risk';
  score?: number | null;
  label: string;
  trigger_reason?: string | null;
  factor_breakdown?: FactorBreakdownItem[];
  division_verdicts?: DivisionVerdictItem[];
}

export interface KlineIndicators {
  rsi14?: number | null;
  weekly_rsi14?: number | null;
  macd?: number | null;
  macd_signal?: number | null;
  macd_hist?: number | null;
  ma20?: number | null;
  ma60?: number | null;
  ma200?: number | null;
  above_ma200?: boolean | null;
  close?: number | null;
}

export interface AccuracyStatBucket {
  trials: number;
  win_rate_pct?: number | null;
  avg_fwd_10d_pct?: number | null;
  avg_fwd_20d_pct?: number | null;
}

export interface AccuracyStats {
  lookback_bars?: number | null;
  support_bounce?: AccuracyStatBucket | null;
  resistance_reject?: AccuracyStatBucket | null;
  bos_bullish?: AccuracyStatBucket | null;
  bos_bearish?: AccuracyStatBucket | null;
  fvg_fill_rate_pct?: number | null;
  honesty_note?: string | null;
}

export interface BarsPreviewPoint {
  date: string;
  close: number;
  high?: number | null;
  low?: number | null;
  ma200?: number | null;
}

export interface KlineAiDrawPayload {
  symbol: string;
  name?: string | null;
  as_of?: string | null;
  lookback?: number | null;
  latest_date?: string | null;
  latest_close?: number | null;
  bars_count?: number | null;
  data_source?: string | null;
  elapsed_ms?: number | null;
  active_layers?: string[] | null;
  prompt?: string | null;
  support_resistance: SupportResistanceLevel[];
  bos_points: BosPoint[];
  fvg_zones: FvgZone[];
  order_blocks: OrderBlock[];
  indicators?: KlineIndicators | null;
  timing_zones: TimingZone[];
  thinking_steps: string[];
  key_levels_summary: string[];
  bars_preview?: BarsPreviewPoint[];
  accuracy_stats?: AccuracyStats | null;
}

export interface KlineSignalDrawerProps {
  open: boolean;
  onClose: () => void;
  symbol: string;
  asOf?: string | null;
  zone: TimingZone | null;
  bosPoint?: BosPoint | null;
  payload: KlineAiDrawPayload | null;
  onAskFinGPT?: (prompt: string) => void;
}

export function formatDrawerPrice(val: number | null | undefined): string {
  if (typeof val !== 'number' || !Number.isFinite(val)) return '--';
  if (Math.abs(val) >= 1000) return val.toFixed(1);
  if (Math.abs(val) >= 10) return val.toFixed(2);
  return val.toFixed(3);
}

export function formatDrawerPct(val: number | null | undefined, signed = true): string {
  if (typeof val !== 'number' || !Number.isFinite(val)) return '--';
  const prefix = signed && val > 0 ? '+' : '';
  return `${prefix}${val.toFixed(2)}%`;
}

export function formatFactorValue(val: number | string | null | undefined, unit?: string | null): string {
  if (val === null || val === undefined || val === '') return '--';
  const suffix = unit ? String(unit) : '';
  if (typeof val === 'number') {
    if (!Number.isFinite(val)) return '--';
    const fixed = Math.abs(val) >= 100 ? val.toFixed(1) : val.toFixed(2);
    return `${fixed}${suffix}`;
  }
  return `${String(val)}${suffix}`;
}

export function drawerRegimeMeta(regime?: string | null): { label: string; toneClass: string } {
  const key = String(regime || '').toLowerCase();
  if (key === 'bullish') return { label: '偏多择时带', toneClass: 'is-bullish' };
  if (key === 'risk') return { label: '防守警示带', toneClass: 'is-risk' };
  return { label: '中性震荡带', toneClass: 'is-cautious' };
}

export function stanceToneClass(stance?: string | null): string {
  const text = String(stance || '').toLowerCase();
  if (/bull|看多|偏多|增配|买|positive|long/.test(text)) return 'is-bullish';
  if (/bear|veto|否决|警示|风险|偏空|减仓|卖|negative|short|risk/.test(text)) return 'is-risk';
  return 'is-cautious';
}

export function divisionDisplayName(item: DivisionVerdictItem): string {
  if (item.label && item.label.trim()) return item.label.trim();
  const key = String(item.division || '').toLowerCase();
  if (key === 'total' || key === 'macro') return '总量研究组';
  if (key === 'industry') return '产业研究组';
  if (key === 'quant') return '金工量化组';
  if (key === 'redteam' || key === 'red_team') return '独立红队';
  if (key === 'ic') return '投委会';
  return item.division || '研究组';
}

export function formatAccuracyBucket(
  bucket: AccuracyStatBucket | null | undefined,
  horizonLabel: '10日' | '20日',
): { primary: string; detail: string; hasTrials: boolean } {
  if (!bucket || typeof bucket.trials !== 'number' || !Number.isFinite(bucket.trials) || bucket.trials <= 0) {
    return { primary: '--', detail: '0 次样本', hasTrials: false };
  }
  const winText =
    typeof bucket.win_rate_pct === 'number' && Number.isFinite(bucket.win_rate_pct)
      ? `${bucket.win_rate_pct.toFixed(1)}%`
      : '--';
  const fwdVal = horizonLabel === '10日' ? bucket.avg_fwd_10d_pct : bucket.avg_fwd_20d_pct;
  const fwdText =
    typeof fwdVal === 'number' && Number.isFinite(fwdVal)
      ? `均${horizonLabel}${formatDrawerPct(fwdVal, true)}`
      : `${bucket.trials}次`;
  return {
    primary: winText,
    detail: `${bucket.trials}次 · ${fwdText}`,
    hasTrials: true,
  };
}

export function buildSignalAskPrompt(
  symbol: string,
  zone: TimingZone | null,
  payload: KlineAiDrawPayload | null,
  bosPoint?: BosPoint | null,
): string {
  const ticker = symbol || payload?.symbol || '--';
  const tickerName = payload?.name ? `${payload.name} (${ticker})` : ticker;
  const asOf = payload?.as_of || payload?.latest_date || '';
  const parts: string[] = [];

  if (zone) {
    const meta = drawerRegimeMeta(zone.regime);
    parts.push(
      `请基于严格 PIT（截至 ${asOf || zone.end_date}）深度复盘 ${tickerName} 在 ${zone.start_date} 至 ${zone.end_date} 的「${zone.label || meta.label}」信号：`,
    );
    if (typeof zone.score === 'number' && Number.isFinite(zone.score)) {
      parts.push(`综合评分=${zone.score.toFixed(1)}，触发原因=${zone.trigger_reason || '见量化因子拆解'}。`);
    } else if (zone.trigger_reason) {
      parts.push(`触发原因=${zone.trigger_reason}。`);
    }
    if (Array.isArray(zone.factor_breakdown) && zone.factor_breakdown.length > 0) {
      const topFactors = zone.factor_breakdown
        .slice(0, 4)
        .map((f) => `${f.name}=${formatFactorValue(f.value, f.unit)}`)
        .join('；');
      parts.push(`核心量化因子：${topFactors}。`);
    }
    if (Array.isArray(zone.division_verdicts) && zone.division_verdicts.length > 0) {
      const verdicts = zone.division_verdicts
        .slice(0, 4)
        .map((d) => `${divisionDisplayName(d)}(${d.stance})`)
        .join('、');
      parts.push(`各大组 PIT 裁决：${verdicts}。`);
    }
  } else if (bosPoint) {
    const dirLabel = bosPoint.direction === 'bullish' ? '向上突破 (BOS+)' : '向下破位 (BOS-)';
    parts.push(
      `请基于严格 PIT（截至 ${asOf || bosPoint.date}）拆解 ${tickerName} 在 ${bosPoint.date} 出现的 ${dirLabel}（价位 ${formatDrawerPrice(bosPoint.price)}，参考拐点 ${bosPoint.ref_swing_date || '--'} @ ${formatDrawerPrice(bosPoint.ref_price)}）。`,
    );
  } else {
    parts.push(`请基于严格 PIT（截至 ${asOf || '最新交易日'}）深度拆解 ${tickerName} 的当前关键支撑阻力结构与反证风险。`);
  }

  const levels = payload?.support_resistance || [];
  if (levels.length > 0) {
    const res = levels
      .filter((l) => l.kind === 'resistance')
      .slice(0, 2)
      .map((l) => `${l.label} ${formatDrawerPrice(l.price)}`)
      .join(' / ');
    const sup = levels
      .filter((l) => l.kind === 'support')
      .slice(0, 2)
      .map((l) => `${l.label} ${formatDrawerPrice(l.price)}`)
      .join(' / ');
    if (res || sup) {
      parts.push(`关键价位参考：阻力[${res || '--'}]，支撑[${sup || '--'}]。`);
    }
  }

  parts.push('请给出该结构成立的前置条件、主要反证点，以及如果跌破关键支撑或放量突破强阻力时的应对剧本。');
  return parts.join(' ');
}

export function KlineSignalDrawer({
  open,
  onClose,
  symbol,
  asOf,
  zone,
  bosPoint = null,
  payload,
  onAskFinGPT,
}: KlineSignalDrawerProps) {
  const [askNotice, setAskNotice] = useState<string>('');

  const factors = useMemo(() => zone?.factor_breakdown ?? [], [zone]);
  const verdicts = useMemo(() => zone?.division_verdicts ?? [], [zone]);
  const levels = useMemo(() => {
    const all = payload?.support_resistance ?? [];
    const resistances = all.filter((item) => item.kind === 'resistance').sort((a, b) => b.price - a.price);
    const supports = all.filter((item) => item.kind === 'support').sort((a, b) => b.price - a.price);
    return [...resistances, ...supports];
  }, [payload]);

  const maxAbsContrib = useMemo(() => {
    let maxVal = 0;
    for (const item of factors) {
      if (typeof item.contrib === 'number' && Number.isFinite(item.contrib)) {
        maxVal = Math.max(maxVal, Math.abs(item.contrib));
      }
    }
    return maxVal > 0 ? maxVal : 1;
  }, [factors]);

  const effectiveAsOf = asOf || payload?.as_of || payload?.latest_date || '';
  const latestClose = payload?.latest_close ?? payload?.indicators?.close ?? null;

  const accuracyItems = useMemo(() => {
    const stats = payload?.accuracy_stats;
    if (!stats) return [];
    return [
      { key: 'sup', label: '支撑反弹', ...formatAccuracyBucket(stats.support_bounce, '10日') },
      { key: 'res', label: '阻力受阻', ...formatAccuracyBucket(stats.resistance_reject, '10日') },
      { key: 'bos-up', label: 'BOS+', ...formatAccuracyBucket(stats.bos_bullish, '20日') },
      { key: 'bos-dn', label: 'BOS-', ...formatAccuracyBucket(stats.bos_bearish, '20日') },
    ];
  }, [payload]);

  const handleAskFinGPT = useCallback(() => {
    const prompt = buildSignalAskPrompt(symbol, zone, payload, bosPoint);
    const dateRange = zone
      ? { start: zone.start_date, end: zone.end_date }
      : bosPoint
        ? { start: bosPoint.ref_swing_date || bosPoint.date, end: bosPoint.date }
        : undefined;
    const detail = {
      payload: {
        sourceModule: 'asset_f9' as const,
        selectionKind: 'chart_range' as const,
        label: zone ? `${symbol} · ${zone.label}` : bosPoint ? `${symbol} · ${bosPoint.label}` : `${symbol} 结构穿透`,
        symbol,
        dateRange,
        asOf: effectiveAsOf || undefined,
        presetIntent: 'counter_evidence' as const,
      },
      prompt,
      emittedAt: Date.now(),
    };

    if (typeof onAskFinGPT === 'function') {
      onAskFinGPT(prompt);
    } else if (typeof window !== 'undefined') {
      if (typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
        window.dispatchEvent(new CustomEvent(SELECT_TO_ASK_EVENT, { detail }));
      }
      if (window.location && window.location.hash !== SELECT_TO_ASK_FINGPT_HASH) {
        window.location.hash = SELECT_TO_ASK_FINGPT_HASH;
      }
    }
    setAskNotice('已携带当前 PIT 上下文发送至 FinGPT 追问');
  }, [symbol, zone, payload, bosPoint, effectiveAsOf, onAskFinGPT]);

  const regimeMeta = zone ? drawerRegimeMeta(zone.regime) : null;
  const drawerTitle = zone
    ? `${zone.label || regimeMeta?.label || '阶段择时穿透'}`
    : bosPoint
      ? `${bosPoint.label || (bosPoint.direction === 'bullish' ? 'BOS+ 向上突破' : 'BOS- 向下破位')}`
      : '白盒结构信号穿透';

  return (
    <GlassModal
      open={open}
      onClose={() => {
        setAskNotice('');
        onClose();
      }}
      drawer
      size="lg"
      className="vibe-kline-drawer"
      title={drawerTitle}
      footer={
        <div className="vibe-kline-drawer-footer">
          <div className="vibe-kline-drawer-footer-note">
            {askNotice ? (
              <span className="vibe-kline-notice" role="status">
                <ShellIcon name="checkCircle" className="vibe-kline-icon" />
                {askNotice}
              </span>
            ) : (
              <span className="vibe-kline-muted-note">
                纯代码确定性 PIT 拆解 · 点击右侧可由 FinGPT 深度追问反证
              </span>
            )}
          </div>
          <div className="vibe-kline-drawer-footer-actions">
            <Button variant="ghost" size="sm" onClick={onClose}>
              关闭
            </Button>
            <Button
              variant="primary"
              size="sm"
              data-kline-drawer-ask=""
              onClick={handleAskFinGPT}
            >
              <ShellIcon name="chat" className="vibe-kline-icon" />
              在 FinGPT 追问
            </Button>
          </div>
        </div>
      }
    >
      <div className="vibe-kline-drawer-body" data-kline-signal-drawer="">
        {/* Header Summary Strip */}
        <section className="vibe-kline-drawer-hero" aria-label="信号概览">
          <div className="vibe-kline-drawer-meta">
            <span className="vibe-kline-mono-code">{symbol}</span>
            {payload?.name ? <span className="vibe-kline-meta-sep">{payload.name}</span> : null}
            {zone ? (
              <>
                <span className={`vibe-kline-tone-tag ${regimeMeta?.toneClass || ''}`}>
                  {regimeMeta?.label}
                </span>
                <span className="vibe-kline-num">
                  {zone.start_date} ~ {zone.end_date}
                </span>
                {typeof zone.score === 'number' && Number.isFinite(zone.score) ? (
                  <span className="vibe-kline-num">
                    择时分 {zone.score.toFixed(1)}
                  </span>
                ) : null}
              </>
            ) : bosPoint ? (
              <>
                <span
                  className={`vibe-kline-tone-tag ${
                    bosPoint.direction === 'bullish' ? 'is-bullish' : 'is-risk'
                  }`}
                >
                  {bosPoint.direction === 'bullish' ? '结构上破' : '结构下破'}
                </span>
                <span className="vibe-kline-num">
                  {bosPoint.date} @ {formatDrawerPrice(bosPoint.price)}
                </span>
                {bosPoint.ref_swing_date ? (
                  <span className="vibe-kline-num">
                    参考拐点 {bosPoint.ref_swing_date} ({formatDrawerPrice(bosPoint.ref_price)})
                  </span>
                ) : null}
              </>
            ) : null}
            {effectiveAsOf ? (
              <span className="vibe-kline-num" data-tooltip="严格 Point-in-Time 截断日，零未来信息泄露">
                PIT 截至 {effectiveAsOf}
              </span>
            ) : null}
          </div>
          {zone?.trigger_reason ? (
            <p className="vibe-kline-drawer-reason">{zone.trigger_reason}</p>
          ) : null}
        </section>

        {/* Optional Historical Accuracy Strip inside Drawer */}
        {accuracyItems.length > 0 ? (
          <section className="vibe-kline-drawer-section" aria-label="历史命中率实证">
            <header className="vibe-kline-section-head">
              <h3 className="vibe-kline-section-title">
                <ShellIcon name="activity" className="vibe-kline-icon" />
                历史命中率实证（纯代码 PIT）
              </h3>
              {payload?.accuracy_stats?.lookback_bars ? (
                <span className="vibe-kline-num vibe-kline-muted">
                  样本窗口 {payload.accuracy_stats.lookback_bars} 根日线
                </span>
              ) : null}
            </header>
            <div className="vibe-kline-accuracy-grid">
              {accuracyItems.map((item) => (
                <div key={item.key} className="vibe-kline-accuracy-cell">
                  <span className="vibe-kline-accuracy-label">{item.label}</span>
                  <span className="vibe-kline-accuracy-val vibe-kline-num">{item.primary}</span>
                  <span className="vibe-kline-accuracy-sub vibe-kline-num">{item.detail}</span>
                </div>
              ))}
            </div>
            {payload?.accuracy_stats?.honesty_note ? (
              <p className="vibe-kline-honesty-note">{payload.accuracy_stats.honesty_note}</p>
            ) : null}
          </section>
        ) : null}

        {/* Module 1: Underlying Quant Factor Breakdown */}
        <section className="vibe-kline-drawer-section" data-kline-drawer-module="factors" aria-label="背后量化因子拆解">
          <header className="vibe-kline-section-head">
            <h3 className="vibe-kline-section-title">
              <ShellIcon name="slidersHorizontal" className="vibe-kline-icon" />
              模块 1 · 背后量化因子拆解
            </h3>
            <span className="vibe-kline-num vibe-kline-muted">{factors.length} 项 PIT 因子</span>
          </header>
          {factors.length > 0 ? (
            <div className="vibe-kline-factor-list" role="table" aria-label="量化因子拆解表">
              <div className="vibe-kline-factor-row is-header" role="row">
                <span role="columnheader">类别</span>
                <span role="columnheader">因子名称</span>
                <span role="columnheader" className="is-num">
                  PIT 读数
                </span>
                <span role="columnheader" className="is-num">
                  贡献度
                </span>
              </div>
              {factors.map((factor, idx) => {
                const contrib = typeof factor.contrib === 'number' && Number.isFinite(factor.contrib) ? factor.contrib : null;
                const pctWidth = contrib !== null ? Math.min(100, Math.max(4, Math.round((Math.abs(contrib) / maxAbsContrib) * 100))) : 0;
                const contribTone = contrib === null || contrib === 0 ? 'is-neutral' : contrib > 0 ? 'is-bullish' : 'is-risk';
                return (
                  <div key={`${factor.name}-${idx}`} className="vibe-kline-factor-row" role="row">
                    <span className="vibe-kline-factor-cat" role="cell">
                      {factor.category || '技术'}
                    </span>
                    <span
                      className="vibe-kline-factor-name rwb-ellipsis"
                      role="cell"
                      data-tooltip={factor.note ? `${factor.name}：${factor.note}` : factor.name}
                    >
                      {factor.name}
                    </span>
                    <span className="vibe-kline-num is-num" role="cell">
                      {formatFactorValue(factor.value, factor.unit)}
                    </span>
                    <span className="vibe-kline-factor-contrib" role="cell">
                      <span className={`vibe-kline-num ${contribTone}`}>
                        {contrib === null ? '--' : `${contrib > 0 ? '+' : ''}${contrib.toFixed(1)}`}
                      </span>
                      <span className="vibe-kline-bar-track" aria-hidden="true">
                        <span
                          className={`vibe-kline-bar-fill ${contribTone}`}
                          style={{ width: `${pctWidth}%` }}
                        />
                      </span>
                    </span>
                  </div>
                );
              })}
            </div>
          ) : (
            <p className="vibe-kline-empty-note">当前选中的结构点暂无关联因子拆解，可点击阶段择时带查看完整多因子贡献。</p>
          )}
        </section>

        {/* Module 2: Strict PIT Division Verdicts Replay */}
        <section className="vibe-kline-drawer-section" data-kline-drawer-module="verdicts" aria-label="各大组严格 PIT 裁决回放">
          <header className="vibe-kline-section-head">
            <h3 className="vibe-kline-section-title">
              <ShellIcon name="shield" className="vibe-kline-icon" />
              模块 2 · 各大组严格 PIT 裁决回放
            </h3>
            <span className="vibe-kline-num vibe-kline-muted">{verdicts.length} 组回放</span>
          </header>
          {verdicts.length > 0 ? (
            <div className="vibe-kline-verdict-list">
              {verdicts.map((item, idx) => {
                const tone = stanceToneClass(item.stance);
                const conf =
                  typeof item.confidence === 'number' && Number.isFinite(item.confidence)
                    ? item.confidence <= 1
                      ? `${Math.round(item.confidence * 100)}%`
                      : `${Math.round(item.confidence)}%`
                    : '--';
                return (
                  <article key={`${item.division}-${idx}`} className="vibe-kline-verdict-item">
                    <div className="vibe-kline-verdict-top">
                      <span className="vibe-kline-verdict-div">{divisionDisplayName(item)}</span>
                      <span className={`vibe-kline-tone-tag ${tone}`}>{item.stance || '中性'}</span>
                      <span className="vibe-kline-num vibe-kline-muted">置信度 {conf}</span>
                    </div>
                    <p className="vibe-kline-verdict-note">
                      {item.pit_note || '该时段按严格 PIT 截断未记录额外增量证据。'}
                    </p>
                  </article>
                );
              })}
            </div>
          ) : (
            <p className="vibe-kline-empty-note">当前时段无多研究组 PIT 裁决记录。</p>
          )}
        </section>

        {/* Module 3: Key Support/Resistance Levels */}
        <section className="vibe-kline-drawer-section" data-kline-drawer-module="levels" aria-label="关键支撑与阻力位清单">
          <header className="vibe-kline-section-head">
            <h3 className="vibe-kline-section-title">
              <ShellIcon name="layers" className="vibe-kline-icon" />
              模块 3 · 关键支撑 / 阻力位清单
            </h3>
            {latestClose !== null ? (
              <span className="vibe-kline-num vibe-kline-muted">
                参考收盘 {formatDrawerPrice(latestClose)}
              </span>
            ) : null}
          </header>
          {levels.length > 0 ? (
            <div className="vibe-kline-levels-table" role="table" aria-label="关键价位清单">
              <div className="vibe-kline-level-row is-header" role="row">
                <span role="columnheader">类型与标签</span>
                <span role="columnheader" className="is-num">
                  中心价
                </span>
                <span role="columnheader" className="is-num">
                  区间带
                </span>
                <span role="columnheader" className="is-num">
                  距现价
                </span>
                <span role="columnheader" className="is-num">
                  触碰 / 最近日
                </span>
              </div>
              {levels.map((lv) => {
                const distPct =
                  typeof latestClose === 'number' && Number.isFinite(latestClose) && latestClose > 0
                    ? ((lv.price - latestClose) / latestClose) * 100
                    : null;
                const isRes = lv.kind === 'resistance';
                const bandText =
                  typeof lv.band_low === 'number' && typeof lv.band_high === 'number'
                    ? `${formatDrawerPrice(lv.band_low)}–${formatDrawerPrice(lv.band_high)}`
                    : '--';
                return (
                  <div key={lv.id} className="vibe-kline-level-row" role="row">
                    <span className="vibe-kline-level-label" role="cell">
                      <span className={`vibe-kline-tone-tag ${isRes ? 'is-risk' : 'is-bullish'}`}>
                        {isRes ? '阻力' : '支撑'}
                      </span>
                      <span className="rwb-ellipsis" data-tooltip={lv.label}>
                        {lv.label}
                      </span>
                    </span>
                    <span className="vibe-kline-num is-num" role="cell">
                      {formatDrawerPrice(lv.price)}
                    </span>
                    <span className="vibe-kline-num is-num vibe-kline-muted" role="cell">
                      {bandText}
                    </span>
                    <span
                      className={`vibe-kline-num is-num ${
                        distPct === null ? 'vibe-kline-muted' : distPct >= 0 ? 'is-up' : 'is-down'
                      }`}
                      role="cell"
                    >
                      {formatDrawerPct(distPct, true)}
                    </span>
                    <span className="vibe-kline-num is-num vibe-kline-muted" role="cell">
                      {lv.touches ?? '--'}次 · {lv.last_touch_date || '--'}
                    </span>
                  </div>
                );
              })}
            </div>
          ) : (
            <p className="vibe-kline-empty-note">当前标的暂无有效聚类的支撑或阻力位。</p>
          )}
        </section>
      </div>
    </GlassModal>
  );
}

export default KlineSignalDrawer;
