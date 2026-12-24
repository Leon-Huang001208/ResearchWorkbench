import { queuePrompt } from './terminal-handoff';
import {
  type AnyRow,
  type TurnoverComparison,
  CROSS_ASSET_ETFS,
  PERIOD_LABELS,
  beijingTodayYmd,
  cleanSecurityName,
  computeSentimentSummary,
  fmtMoney,
  fmtPrice,
  fmtSignedNum,
  fmtSignedPct,
  matchSymbolRecord,
  normalizeSymbol,
  toNum,
} from './market-metrics';

export const LOGIC_INTAKE_HANDOFF_KEY = 'rwb.logic.intake_handoff.v1';
export const MARKET_FINGPT_HANDOFF_EVENT = 'rwb:market-fingpt-handoff';

export interface StockAnomalyExtra {
  veto?: AnyRow | null;
  themes?: AnyRow[];
  isHolding?: boolean;
  limitUpRow?: AnyRow | null;
}

export interface MarketLogicIntakePayload {
  title: string;
  text: string;
  target_symbol?: string;
  source_label?: string;
  origin_href?: string;
  evidence_tier?: 'L0' | 'L1' | 'L2';
  doc_date?: string;
  target_theme_slug?: string;
}

/**
 * Queue a pre-filled prompt for FinGPT Ask and navigate to `#/fingpt?view=ask`.
 * Pre-fill ONLY — never auto-sends.
 */
export function handoffPromptToFinGPT(accountNamespace: string, prompt: string): void {
  const cleanPrompt = String(prompt || '').trim();
  if (!cleanPrompt) return;
  const owner = String(accountNamespace || 'single-user').trim() || 'single-user';
  queuePrompt(owner, cleanPrompt);
  if (typeof window === 'undefined') return;
  if (window.location.hash === '#/fingpt?view=ask') {
    window.dispatchEvent(new CustomEvent('rwb:fingpt-prefill'));
  } else {
    window.location.hash = '#/fingpt?view=ask';
  }
}

function formatCrossAssetLine(item: AnyRow): string | null {
  const px = toNum(item?.price);
  if (px === null) return null;
  const label = cleanSecurityName(item.label || item.name || item.code || item.id);
  const digits = typeof item.digits === 'number' ? item.digits : item.id === 'USDCNH' ? 4 : 2;
  const unit = item.unit === '%' ? '%' : '';
  const valStr = `${fmtPrice(px, digits)}${unit}`;
  const bp = toNum(item.change_bp);
  const pct = toNum(item.change_pct);
  const chgStr =
    bp !== null ? `${fmtSignedNum(bp, 1)}bp` : pct !== null ? fmtSignedPct(pct) : '';
  const asOf = item.as_of ? ` (${String(item.as_of).slice(0, 10)})` : '';
  return `- ${label}: ${valStr}${chgStr ? ` ${chgStr}` : ''}${asOf}`;
}

/**
 * Build 6-section structured buyer market recap prompt.
 * Strictly strips absolute holding monetary amounts & secrets (emits ONLY symbol/name/change_pct).
 */
export function buildMarketRecapPrompt(
  state: AnyRow = {},
  breadth: AnyRow | null = null,
  turnoverComparison: TurnoverComparison | null = null,
): string {
  const lines: string[] = [
    '请基于以下当前实盘市场快照，撰写一份结构化的买方盘后复盘简报（覆盖：全球与跨资产锚定、大盘广度与量能结构、短线情绪与资金主线、PIT 市场土壤定性、持仓异动核查与明日跟踪重点）：',
    '',
  ];

  // 1. Global indices + cross-asset real-time anchors
  const indices = Array.isArray(state.globalIndices) ? state.globalIndices : [];
  const crossItems = Array.isArray(state.crossAssetItems) ? state.crossAssetItems : [];
  const crossLines: string[] = [];
  if (crossItems.length) {
    for (const item of crossItems) {
      const line = formatCrossAssetLine(item);
      if (line) crossLines.push(line);
    }
  } else if (state.crossAssetByCode && typeof state.crossAssetByCode === 'object') {
    for (const etf of CROSS_ASSET_ETFS) {
      const row = state.crossAssetByCode[etf.code];
      const nav = toNum(row?.unit_nav ?? row?.price ?? row?.close);
      if (nav !== null) {
        const pct = toNum(row?.daily_change_pct ?? row?.change_pct);
        crossLines.push(`- ${etf.label} (${etf.code}): ${fmtPrice(nav, 3)}${pct !== null ? ` (${fmtSignedPct(pct)})` : ''}`);
      }
    }
  }
  if (indices.length || crossLines.length) {
    lines.push('【1. 全球核心指数与跨资产锚点】');
    for (const idx of indices) {
      if (toNum(idx?.price) === null) continue;
      lines.push(
        `- ${cleanSecurityName(idx.name || idx.index_id)} (${idx.code || idx.index_id}): ${fmtPrice(idx.price)} (${fmtSignedPct(idx.change_pct)})`,
      );
    }
    for (const cl of crossLines) {
      lines.push(cl);
    }
    lines.push('');
  }

  // 2. A-share breadth + turnover delta / intraday estimate
  if (breadth && breadth.totalValid) {
    const sessionTag =
      state.quotesPreviousSession && state.quotesTradeDate ? `（前一交易日 ${state.quotesTradeDate}）` : '';
    lines.push(`【2. A 股广度与放缩量${sessionTag}】`);
    lines.push(
      `- 上涨 ${breadth.up} / 下跌 ${breadth.down} / 平盘 ${breadth.flat}，涨跌幅中位数 ${fmtSignedPct(breadth.medianPct)}`,
    );
    const turnoverParts = [`全市场成交额 ${fmtMoney(breadth.totalAmount)}`];
    if (turnoverComparison?.deltaAmount !== null && turnoverComparison?.deltaAmount !== undefined) {
      const pctPart =
        turnoverComparison.deltaPct !== null && turnoverComparison.deltaPct !== undefined
          ? ` / ${fmtSignedPct(turnoverComparison.deltaPct, 1)}`
          : '';
      turnoverParts.push(`较前日 ${fmtMoney(turnoverComparison.deltaAmount, { signed: true })}${pctPart}`);
    }
    if (
      turnoverComparison?.isIntradayEstimate &&
      turnoverComparison.estimatedFullDayAmount !== null &&
      turnoverComparison.estimatedFullDayAmount !== undefined
    ) {
      turnoverParts.push(`盘中预估全天 ≈ ${fmtMoney(turnoverComparison.estimatedFullDayAmount)}`);
    }
    lines.push(`- ${turnoverParts.join(' · ')}`);
    const sbNet = toNum(state.southboundAnchor?.net_buy);
    const mgBal = toNum(state.marginAnchor?.balance);
    const mgChg = toNum(state.marginAnchor?.change);
    const flowAnchorParts: string[] = [];
    if (sbNet !== null) {
      const sbUnit = state.southboundAnchor?.unit || '亿元';
      const sbDate = state.southboundAnchor?.date ? ` (${state.southboundAnchor.date})` : '';
      flowAnchorParts.push(`南向资金净买入 ${fmtSignedNum(sbNet, 2)}${sbUnit}${sbDate}`);
    }
    if (mgBal !== null) {
      const mgUnit = state.marginAnchor?.unit || '亿元';
      const mgChgStr = mgChg !== null ? ` (${fmtSignedNum(mgChg, 2)}${mgUnit})` : '';
      const mgDate = state.marginAnchor?.date ? ` (${state.marginAnchor.date})` : '';
      flowAnchorParts.push(`全市场两融余额 ${fmtPrice(mgBal, 2)}${mgUnit}${mgChgStr}${mgDate}`);
    }
    if (flowAnchorParts.length) {
      lines.push(`- 资金面锚点：${flowAnchorParts.join(' · ')}`);
    }
    lines.push('');
  }

  // 3. Short-term sentiment (limit-up / broken / limit-down / prev limit-up premium / promotion rates)
  const lu = Array.isArray(state.limitUpRows) ? state.limitUpRows : [];
  const broken = Array.isArray(state.brokenLimitRows) ? state.brokenLimitRows : [];
  const ldRows = Array.isArray(state.limitDownRows) ? state.limitDownRows : [];
  const prevLu = Array.isArray(state.prevLimitUpRows) ? state.prevLimitUpRows : [];
  if (lu.length || broken.length || ldRows.length || prevLu.length || (breadth && (breadth.limitUp || breadth.limitDown))) {
    const summary = computeSentimentSummary(lu, broken, ldRows, prevLu);
    const luCount = summary.limitUpCount || breadth?.limitUp || 0;
    const ldCount = summary.limitDownCount || breadth?.limitDown || 0;
    const maxStreak = summary.maxStreak;
    const sealPart =
      summary.trueSealRatePct !== null
        ? ` · ${summary.trueSealRateExact ? '真封板率' : '封板率'} ${summary.trueSealRatePct}%`
        : '';
    const brokenPart = summary.brokenCount > 0 ? ` · 炸板 ${summary.brokenCount}` : '';
    lines.push(
      `【3. 短线情绪（涨停 ${luCount} / 跌停 ${ldCount}${brokenPart}${sealPart}${maxStreak >= 2 ? ` · 最高 ${maxStreak} 连板` : ''}）】`,
    );
    if (summary.prevLimitUpAvgPct !== null) {
      const winPart = summary.prevLimitUpWinPct !== null ? ` · 红盘率 ${summary.prevLimitUpWinPct}%` : '';
      lines.push(`- 昨日涨停今日表现：均涨跌 ${fmtSignedPct(summary.prevLimitUpAvgPct)}${winPart}`);
    }
    const promoText = summary.promotionRates
      .filter((p) => p.prevTotal > 0 && p.ratePct !== null)
      .map((p) => `${p.label} ${p.promoted}/${p.prevTotal}(${p.ratePct}%)`)
      .join(' · ');
    if (promoText) {
      lines.push(`- 连板晋级率：${promoText}`);
    }
    for (const r of lu.slice(0, 6)) {
      lines.push(
        `- ${cleanSecurityName(r.name || r.symbol)} (${r.symbol}): ${r.streak || 1}连板，${r.industry || '其他'}，封单 ${fmtMoney(r.sealFund)}`,
      );
    }
    lines.push('');
  }

  // 4. Sector fund flows top 6
  const flows = [...(Array.isArray(state.industryFlows) ? state.industryFlows : [])]
    .filter((r) => toNum(r?.main_net) !== null)
    .sort((a, b) => (toNum(b.main_net) ?? -Infinity) - (toNum(a.main_net) ?? -Infinity))
    .slice(0, 6);
  if (flows.length) {
    lines.push('【4. 行业主力净流入 Top 6】');
    for (const f of flows) {
      lines.push(`- ${f.name}: 涨跌 ${fmtSignedPct(f.change_pct)}，主力净流入 ${fmtMoney(f.main_net, { signed: true })}`);
    }
    lines.push('');
  }

  // 5. PIT 5-state soil
  const pit = state.pitOverview;
  if (pit?.available && pit?.market_state) {
    const ms = pit.market_state;
    const headline = pit.allocation?.regime_headline ? `；配置提示：${pit.allocation.regime_headline}` : '';
    const dt = ms.as_of_date ? ` (${ms.as_of_date})` : '';
    lines.push('【5. PIT 五态市场土壤】');
    lines.push(
      `- 当前土壤态：${ms.regime_label || '—'}${dt}${ms.sentiment_phase ? ` · 情绪阶段 ${ms.sentiment_phase}` : ''}${headline}`,
    );
    lines.push('');
  }

  // 6. Active holdings daily move (sanitized: ONLY symbol, name, change_pct — NEVER amounts or secrets)
  const holdingsMap = state.holdingsBySymbol && typeof state.holdingsBySymbol === 'object' ? state.holdingsBySymbol : null;
  const holdingsList: AnyRow[] = holdingsMap
    ? Object.values(holdingsMap).filter((h): h is AnyRow => Boolean(h && typeof h === 'object'))
    : [];
  if (holdingsList.length) {
    const quoteBySym: Record<string, AnyRow> = {};
    for (const q of Array.isArray(state.allQuotes) ? state.allQuotes : []) {
      const sym = normalizeSymbol(q);
      if (sym) quoteBySym[sym] = q;
    }
    lines.push('【6. 活跃持仓当日涨跌概览（仅涨跌幅，已脱敏）】');
    for (const h of holdingsList.slice(0, 20)) {
      const sym = normalizeSymbol(h);
      if (!sym) continue;
      const q = matchSymbolRecord(quoteBySym, sym);
      const name = cleanSecurityName(q?.name || h.name || sym);
      const pct = toNum(q?.change_pct);
      lines.push(`- ${name} (${sym}): ${pct !== null ? fmtSignedPct(pct) : '—'}`);
    }
  }

  return lines.join('\n').trim();
}

/** Build structured buyer anomaly inquiry prompt for a single security. */
export function buildStockAnomalyPrompt(quoteOrItem: AnyRow, extra: StockAnomalyExtra = {}): string {
  const sym = normalizeSymbol(quoteOrItem) || String(quoteOrItem?.symbol || quoteOrItem?.code || '').trim().toUpperCase();
  const name = cleanSecurityName(quoteOrItem?.name || sym || '该标的');
  const price = toNum(quoteOrItem?.price);
  const pct = toNum(quoteOrItem?.change_pct ?? quoteOrItem?.changePct);
  const pct5m = toNum(quoteOrItem?.change_5m_pct ?? quoteOrItem?.change5mPct);
  const turnover = toNum(quoteOrItem?.turnover_rate_pct ?? quoteOrItem?.turnoverPct);
  const volRatio = toNum(quoteOrItem?.volume_ratio ?? quoteOrItem?.volumeRatio);
  const amount = toNum(quoteOrItem?.amount);
  const amplitude = toNum(quoteOrItem?.amplitude_pct ?? quoteOrItem?.amplitudePct);

  const lines: string[] = [
    `请以买方投研视角分析 ${name} (${sym}) 的盘面异动（核心催化与增量事实、基本面/主线共振度、潜在风险与证伪点、后续跟踪指标）：`,
    '',
    '【盘面快照】',
    `- 标的：${name} (${sym})${extra.isHolding ? ' [当前活跃持仓]' : ''}`,
    `- 现价 / 涨跌幅：${fmtPrice(price)} (${fmtSignedPct(pct)})${pct5m !== null ? ` · 5分钟 ${fmtSignedPct(pct5m)}` : ''}`,
    `- 成交与筹码：成交额 ${fmtMoney(amount)} · 换手率 ${turnover !== null ? `${turnover.toFixed(2)}%` : '—'} · 量比 ${volRatio !== null ? volRatio.toFixed(2) : '—'}${amplitude !== null ? ` · 振幅 ${amplitude.toFixed(2)}%` : ''}`,
  ];

  if (extra.limitUpRow) {
    const lu = extra.limitUpRow;
    lines.push(
      `- 涨停板特征：${lu.streak || 1}连板 · 行业 ${lu.industry || '其他'} · 首封 ${lu.firstSeal || '—'} · 炸板 ${lu.brokenCount ?? 0} 次 · 封单 ${fmtMoney(lu.sealFund)}`,
    );
  }

  if (extra.veto && Array.isArray(extra.veto.reasons) && extra.veto.reasons.length) {
    lines.push(`- PIT 排雷红线警示：${extra.veto.reasons.join('、')}`);
  }

  if (Array.isArray(extra.themes) && extra.themes.length) {
    const themeLabels = extra.themes
      .map((t) => cleanSecurityName(t?.name || t?.slug))
      .filter(Boolean)
      .slice(0, 5);
    if (themeLabels.length) {
      lines.push(`- 关联 Logic OS 活跃主线：${themeLabels.join('、')}`);
    }
  }

  return lines.join('\n').trim();
}

/**
 * Build structured buyer sector/board inquiry prompt for 1-click "FinGPT 问板块" handoff.
 * Pre-fill ONLY — never auto-sends.
 */
export function buildBoardAnalysisPrompt(
  board: AnyRow = {},
  members: AnyRow[] = [],
  limitUps: AnyRow[] = [],
): string {
  const boardName = cleanSecurityName(board?.name || board?.board_name || board?.boardId || '该板块');
  const rawPeriod = String(board?.period || 'today');
  const periodLabel = PERIOD_LABELS[rawPeriod] || rawPeriod;
  const changePct = toNum(board?.change_pct ?? board?.changePct ?? board?.ret_20d_pct);
  const mainNet = toNum(board?.main_net ?? board?.mainNet);
  const mainRatio = toNum(board?.main_ratio_pct ?? board?.mainRatioPct);

  const lines: string[] = [
    `请以买方投研视角拆解「${boardName}」板块当前的景气与资金结构（核心催化与产业逻辑、领涨龙头与梯队共振、资金持续性与拥挤度风险、核心证伪点及后续跟踪指标）：`,
    '',
    '【板块快照】',
    `- 板块：${boardName}（统计周期：${periodLabel}）`,
  ];

  const metricParts: string[] = [];
  if (changePct !== null) metricParts.push(`涨跌幅 ${fmtSignedPct(changePct)}`);
  if (mainNet !== null) metricParts.push(`主力净流入 ${fmtMoney(mainNet, { signed: true })}`);
  if (mainRatio !== null) metricParts.push(`净占比 ${fmtSignedPct(mainRatio)}`);
  if (toNum(board?.crowding_score) !== null) metricParts.push(`拥挤度分位 ${fmtPrice(board.crowding_score, 1)}`);
  if (toNum(board?.trend_score) !== null) metricParts.push(`趋势分 ${fmtPrice(board.trend_score, 1)}`);
  if (board?.quadrant) metricParts.push(`周期象限 ${String(board.quadrant)}`);
  if (metricParts.length) {
    lines.push(`- 资金与表现：${metricParts.join(' · ')}`);
  }

  // Sector limit-up stocks
  const cleanLu = (Array.isArray(limitUps) ? limitUps : []).filter((r) => r && typeof r === 'object');
  if (cleanLu.length) {
    lines.push(`- 板块涨停梯队（${cleanLu.length} 只）：`);
    for (const r of cleanLu.slice(0, 8)) {
      const sym = normalizeSymbol(r);
      const name = cleanSecurityName(r.name || sym);
      lines.push(
        `  · ${name} (${sym}): ${r.streak || 1}连板，涨幅 ${fmtSignedPct(r.changePct ?? r.change_pct)}，封单 ${fmtMoney(r.sealFund ?? r.seal_fund)}`,
      );
    }
  }

  // Top 8 leading member stocks
  const sortedMembers = [...(Array.isArray(members) ? members : [])]
    .filter((m) => m && typeof m === 'object' && normalizeSymbol(m))
    .sort((a, b) => (toNum(b.changePct ?? b.change_pct) ?? -999) - (toNum(a.changePct ?? a.change_pct) ?? -999))
    .slice(0, 8);
  if (sortedMembers.length) {
    lines.push('- 领涨成分股 Top 8：');
    for (const m of sortedMembers) {
      const sym = normalizeSymbol(m);
      const name = cleanSecurityName(m.name || sym);
      const pct = toNum(m.changePct ?? m.change_pct);
      const amt = toNum(m.amount);
      const tr = toNum(m.turnoverPct ?? m.turnover_rate_pct);
      lines.push(
        `  · ${name} (${sym}): ${fmtSignedPct(pct)} · 成交额 ${fmtMoney(amt)}${tr !== null ? ` · 换手 ${tr.toFixed(2)}%` : ''}`,
      );
    }
  }

  return lines.join('\n').trim();
}

function normalizeLogicIntakeDate(raw?: string | null): string {
  const s = String(raw || '').trim();
  const matched = s.match(/(\d{4}-\d{2}-\d{2})/);
  return matched ? matched[1] : beijingTodayYmd();
}

/**
 * Write Logic OS intake handoff payload to sessionStorage matching IntelWorkspace.tsx's exact JSON shape,
 * then navigate to `#/frameworks?intake=1`.
 */
export function handoffToLogicIntake(payload: MarketLogicIntakePayload): void {
  if (typeof window === 'undefined') return;
  const title = String(payload.title || '').trim();
  const text = String(payload.text || title || '').trim();
  const record = {
    title,
    text,
    source_label: String(payload.source_label || '市场终端').trim() || undefined,
    evidence_tier: payload.evidence_tier || 'L2',
    doc_date: normalizeLogicIntakeDate(payload.doc_date),
    target_symbol: String(payload.target_symbol || '').trim() || undefined,
    ...(payload.target_theme_slug ? { target_theme_slug: payload.target_theme_slug } : {}),
    origin_href: String(payload.origin_href || window.location.hash || '#/market'),
  };
  try {
    window.sessionStorage?.setItem(LOGIC_INTAKE_HANDOFF_KEY, JSON.stringify(record));
  } catch {
    // Ignore storage quota or private-mode restrictions.
  }
  window.location.hash = '#/frameworks?intake=1';
}

// Singleton bridge allowing plain-ESM market-hub.mjs to invoke queuePrompt inside the Vite bundle cleanly.
if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
  const win = window as unknown as Record<string, unknown>;
  if (!win.__RWB_MARKET_FINGPT_HANDOFF_BOUND__) {
    win.__RWB_MARKET_FINGPT_HANDOFF_BOUND__ = true;
    window.addEventListener(MARKET_FINGPT_HANDOFF_EVENT, (ev: Event) => {
      const custom = ev as CustomEvent<{ accountNamespace?: string; prompt?: string }>;
      const prompt = String(custom?.detail?.prompt || '').trim();
      if (!prompt) return;
      ev.preventDefault();
      handoffPromptToFinGPT(String(custom?.detail?.accountNamespace || 'single-user'), prompt);
    });
  }
}
