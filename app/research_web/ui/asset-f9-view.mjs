/**
 * Wind-style F5 (K-line watch) <-> F9 (Deep Research / Overview) view controller.
 * Renders a frameless full-main F9 workspace powered strictly by real DataHub state,
 * with 4 focused FinGPT quick-research launches via `rwb:harness-open`.
 */

import { assetHref, assetModalBlocksKey } from './asset-navigation.mjs';
import { safeLog } from './core.mjs';
import { quoteBarContext, formatAssetPrice, hasFinancialPair, overseasMarket, overseasQuoteInfo, reportCurrency } from './asset-format.mjs';
import { cleanSecurityName, hsiPriceSymbol, indexAnnualHistory } from './asset-datahub.mjs';

const SAFE_HTTP_RE = /^https?:\/\//i;

const F9_TABS = [
  { id: 'overview', label: '速览' },
  { id: 'financials', label: '财务' },
  { id: 'capital', label: '资金' },
  { id: 'holders', label: '股东' },
  { id: 'news', label: '资讯' },
  { id: 'announcements', label: '公告' },
  { id: 'materials', label: '资料' },
  { id: 'research', label: '研报' },
  { id: 'pit', label: 'PIT实证' },
];

const RESONANCE_DIMS = [
  { index: '01', id: 'fundamental', title: '基本面与经营', tag: '公司阿尔法', factors: '营收/利润增速、ROE、毛利率与估值水位' },
  { index: '02', id: 'prosperity', title: '行业景气度', tag: '中观贝塔', factors: '机构研报覆盖、毛利率水平与中期趋势' },
  { index: '03', id: 'capital', title: '资金与筹码', tag: '资金博弈', factors: '主力净流向、融资余额变动与量能重心' },
  { index: '04', id: 'policy', title: '政策与事件', tag: '事件窗口', factors: '近30日财报/分红/回购/增减持公告与资讯催化' },
  { index: '05', id: 'sentiment', title: '情绪与题材', tag: '主线情绪', factors: '5/20日动量强弱、换手活跃度与60日分位' },
  { index: '06', id: 'technical', title: '量价与技术', tag: '量价择时', factors: 'MA5/MA20/MA60 均线结构、箱体位置与量价配合' },
  { index: '07', id: 'macro_risk', title: '系统性风险', tag: '风险底线', factors: '60日最大回撤、20日年化波动与高位风险约束' },
];

const clampScore = (val) => Math.max(5, Math.min(98, Math.round(val)));

function scoreToneAndLabel(score) {
  if (score === null || score === undefined) return { tone: 'muted', label: '待取得' };
  if (score >= 75) return { tone: 'up', label: '强共振' };
  if (score >= 60) return { tone: 'mid', label: '偏强' };
  if (score >= 45) return { tone: 'flat', label: '中性' };
  return { tone: 'down', label: '偏弱' };
}

/**
 * Compute transparent, traceable 7-dimension resonance scores strictly from
 * real DataHub snapshot fields. Missing dimensions remain `score: null`.
 */
export function computeSevenDimensionResonance(dh = {}) {
  const quote = dh?.quote || {};
  const bars = Array.isArray(dh?.klineRows) ? dh.klineRows.filter((b) => toNum(b?.close) !== null) : [];
  const financials = Array.isArray(dh?.financials) ? dh.financials : [];
  const fundFlow = Array.isArray(dh?.fundFlow) ? dh.fundFlow : [];
  const margin = Array.isArray(dh?.margin) ? dh.margin : [];
  const announcements = Array.isArray(dh?.announcements) ? dh.announcements : [];
  const news = Array.isArray(dh?.news) ? dh.news : [];
  const research = Array.isArray(dh?.research) ? dh.research : [];

  const closes = bars.map((b) => toNum(b.close));
  const latestClose = toNum(quote.close ?? quote.price ?? quote['收盘']) ?? closes.at(-1) ?? null;
  const avgSlice = (arr, n) => {
    if (arr.length < n) return null;
    let sum = 0;
    for (let i = arr.length - n; i < arr.length; i += 1) sum += arr[i];
    return sum / n;
  };
  const retOver = (n) => {
    if (closes.length <= n || latestClose === null) return null;
    const base = closes[closes.length - 1 - n];
    return base > 0 ? ((latestClose - base) / base) * 100 : null;
  };

  // 01 基本面与经营
  const fin0 = financials[0] || {};
  const revYoy = toNum(fin0.TOTALOPERATEREVETZ ?? fin0.REVENUE_YOY ?? fin0.YSTZ ?? fin0['营业总收入同比增长']);
  const npYoy = toNum(fin0.PARENTNETPROFITTZ ?? fin0.NETPROFIT_YOY ?? fin0.SJLTZ ?? fin0['归属净利润同比增长']);
  const roe = toNum(fin0.ROEJQ ?? fin0.ROE_DILUTED ?? fin0.ROE ?? fin0['净资产收益率']);
  const grossMargin = toNum(fin0.XSMLL ?? fin0.GROSS_PROFIT_RATIO ?? fin0['销售毛利率']);
  const pe = toNum(quote.pe_ttm ?? quote.pe ?? quote['市盈率(动)'] ?? quote['市盈率']);
  const pb = toNum(quote.pb ?? quote['市净率']);
  let dim01 = { score: null, evidence: '待加载财务与估值指标' };
  if (revYoy !== null || npYoy !== null || roe !== null || pe !== null) {
    let s = 54;
    const notes = [];
    if (revYoy !== null) {
      s += revYoy >= 20 ? 15 : revYoy >= 5 ? 8 : revYoy < -10 ? -14 : revYoy < 0 ? -6 : 2;
      notes.push(`营收同比 ${revYoy >= 0 ? '+' : ''}${revYoy.toFixed(1)}%`);
    }
    if (npYoy !== null) {
      s += npYoy >= 20 ? 16 : npYoy >= 5 ? 9 : npYoy < -15 ? -16 : npYoy < 0 ? -7 : 2;
      notes.push(`净利同比 ${npYoy >= 0 ? '+' : ''}${npYoy.toFixed(1)}%`);
    }
    if (roe !== null) {
      s += roe >= 15 ? 11 : roe >= 8 ? 5 : roe < 0 ? -12 : -2;
      notes.push(`ROE ${roe.toFixed(1)}%`);
    }
    if (pe !== null && pe > 0) {
      s += pe <= 22 ? 6 : pe >= 80 ? -8 : 0;
      notes.push(`PE ${pe.toFixed(1)}`);
    } else if (pb !== null && pb > 0) {
      notes.push(`PB ${pb.toFixed(2)}`);
    }
    dim01 = { score: clampScore(s), evidence: notes.join(' · ') };
  }

  // 02 行业景气度（基于研报热度 + 毛利率水平 + 60日中期趋势）
  const ret60 = retOver(60);
  let dim02 = { score: null, evidence: '缺少研报/毛利率及中期数据，暂无景气度判断' };
  if (research.length > 0 || grossMargin !== null || ret60 !== null) {
    let s = 52;
    const notes = [];
    if (research.length > 0) {
      s += research.length >= 10 ? 14 : research.length >= 4 ? 8 : 3;
      notes.push(`近期机构研报 ${research.length} 篇`);
    }
    if (grossMargin !== null) {
      s += grossMargin >= 40 ? 12 : grossMargin >= 20 ? 5 : grossMargin < 10 ? -8 : 0;
      notes.push(`毛利率 ${grossMargin.toFixed(1)}%`);
    }
    if (ret60 !== null) {
      s += ret60 >= 15 ? 14 : ret60 >= 3 ? 7 : ret60 <= -15 ? -14 : ret60 < 0 ? -5 : 0;
      notes.push(`60日趋势 ${ret60 >= 0 ? '+' : ''}${ret60.toFixed(1)}%`);
    }
    dim02 = { score: clampScore(s), evidence: notes.join(' · ') };
  }

  // 03 资金与筹码
  const recentFlows = fundFlow.slice(-5).map((r) => toNum(r.main_net_inflow ?? r.net_inflow ?? r['主力净流入'])).filter((v) => v !== null);
  const flowSum = recentFlows.length ? recentFlows.reduce((a, b) => a + b, 0) : null;
  const marginBalances = margin.slice(-6).map((r) => toNum(r.rzye ?? r.financing_balance ?? r['融资余额'])).filter((v) => v !== null);
  const marginChgPct =
    marginBalances.length >= 2 && marginBalances[0] > 0
      ? ((marginBalances.at(-1) - marginBalances[0]) / marginBalances[0]) * 100
      : null;
  const vols = bars.map((b) => toNum(b.volume)).filter((v) => v !== null && v >= 0);
  const avgV5 = avgSlice(vols, 5);
  const avgV20 = avgSlice(vols, 20);
  const volRatio5 = avgV5 !== null && avgV20 > 0 ? avgV5 / avgV20 : null;
  const vwap60 = avgSlice(closes, Math.min(60, closes.length));
  let dim03 = { score: null, evidence: '主力资金与筹码量能数据未就绪' };
  if (flowSum !== null || marginChgPct !== null || (volRatio5 !== null && vwap60 !== null && latestClose !== null)) {
    let s = 52;
    const notes = [];
    if (flowSum !== null) {
      s += flowSum > 0 ? 15 : flowSum < 0 ? -13 : 0;
      const yi = flowSum / 1e8;
      notes.push(`近${recentFlows.length}日主力 ${yi >= 0 ? '+' : ''}${Math.abs(yi) >= 0.1 ? `${yi.toFixed(2)}亿` : `${(flowSum / 1e4).toFixed(0)}万`}`);
    }
    if (marginChgPct !== null) {
      s += marginChgPct > 1.5 ? 10 : marginChgPct < -1.5 ? -8 : 0;
      notes.push(`融资余额 ${marginChgPct >= 0 ? '+' : ''}${marginChgPct.toFixed(2)}%`);
    }
    if (vwap60 !== null && vwap60 > 0 && latestClose !== null) {
      const dev = ((latestClose - vwap60) / vwap60) * 100;
      s += dev > 2 && dev < 20 ? 10 : dev < -8 ? -10 : 0;
      notes.push(`相对60日均成本 ${dev >= 0 ? '+' : ''}${dev.toFixed(1)}%`);
    }
    if (volRatio5 !== null) {
      s += volRatio5 >= 1.25 ? 6 : volRatio5 <= 0.7 ? -5 : 0;
      notes.push(`5/20日量比 ${volRatio5.toFixed(2)}x`);
    }
    dim03 = { score: clampScore(s), evidence: notes.join(' · ') };
  }

  // 04 政策与事件
  let dim04 = { score: null, evidence: '公告与资讯尚未加载，请稍候自动同步' };
  const eventPool = [...announcements.slice(0, 20), ...news.slice(0, 15)];
  if (eventPool.length > 0) {
    const posRe = /回购|增持|分红|派息|预增|中标|签约|获批|突破|新高|盈利|超预期|股权激励/;
    const negRe = /减持|质押|诉讼|问询|警示|预亏|亏损|违规|处罚|退市|立案|下滑/;
    let pos = 0;
    let neg = 0;
    for (const item of eventPool) {
      const t = String(item?.title || '');
      if (posRe.test(t)) pos += 1;
      if (negRe.test(t)) neg += 1;
    }
    const s = clampScore(56 + pos * 8 - neg * 11);
    dim04 = {
      score: s,
      evidence: `近期公告 ${announcements.length} 条 · 资讯 ${news.length} 条 · 催化 ${pos} / 风险 ${neg}`,
    };
  }

  // 05 情绪与题材
  const ret5 = retOver(5);
  const ret20 = retOver(20);
  const recent60 = bars.slice(-60);
  const hi60 = recent60.length >= 2 ? Math.max(...recent60.map((b) => toNum(b.high) ?? toNum(b.close) ?? -Infinity)) : null;
  const lo60 = recent60.length >= 2 ? Math.min(...recent60.map((b) => toNum(b.low) ?? toNum(b.close) ?? Infinity)) : null;
  const pct60 =
    hi60 !== null && lo60 !== null && hi60 > lo60 && latestClose !== null
      ? Math.max(0, Math.min(100, Math.round(((latestClose - lo60) / (hi60 - lo60)) * 100)))
      : null;
  let dim05 = { score: null, evidence: '缺少近期日线序列' };
  if (ret5 !== null || ret20 !== null || pct60 !== null) {
    let s = 52;
    const notes = [];
    if (ret5 !== null) {
      s += ret5 >= 4 ? 12 : ret5 >= 0 ? 4 : ret5 <= -6 ? -12 : -4;
      notes.push(`5日 ${ret5 >= 0 ? '+' : ''}${ret5.toFixed(1)}%`);
    }
    if (ret20 !== null) {
      s += ret20 >= 10 ? 14 : ret20 >= 2 ? 7 : ret20 <= -10 ? -14 : ret20 < 0 ? -5 : 0;
      notes.push(`20日 ${ret20 >= 0 ? '+' : ''}${ret20.toFixed(1)}%`);
    }
    if (pct60 !== null) {
      s += pct60 >= 40 && pct60 <= 85 ? 8 : pct60 > 95 ? -4 : pct60 < 20 ? -8 : 0;
      notes.push(`60日分位 ${pct60}%`);
    }
    dim05 = { score: clampScore(s), evidence: notes.join(' · ') };
  }

  // 06 量价与技术
  const ma5 = avgSlice(closes, 5);
  const ma20 = avgSlice(closes, 20);
  const ma60 = avgSlice(closes, 60);
  let dim06 = { score: null, evidence: '需要至少 20 个交易日 K 线' };
  if (latestClose !== null && ma5 !== null && ma20 !== null) {
    let s = 50;
    const notes = [];
    if (latestClose > ma5 && ma5 > ma20 && (ma60 === null || ma20 > ma60)) {
      s += 26;
      notes.push('均线多头排列');
    } else if (latestClose > ma20) {
      s += 12;
      notes.push('站上 MA20');
    } else if (latestClose < ma5 && ma5 < ma20 && (ma60 === null || ma20 < ma60)) {
      s -= 22;
      notes.push('均线空头排列');
    } else {
      s -= 8;
      notes.push('位于 MA20 下方');
    }
    notes.push(`MA20 ${ma20.toFixed(2)}`);
    if (ma60 !== null) notes.push(`MA60 ${ma60.toFixed(2)}`);
    const last10 = bars.slice(-10);
    let upVol = 0;
    let downVol = 0;
    for (const b of last10) {
      const v = toNum(b.volume) || 0;
      if (toNum(b.close) >= toNum(b.open)) upVol += v;
      else downVol += v;
    }
    if (upVol + downVol > 0) {
      const ratio = upVol / (upVol + downVol);
      s += ratio >= 0.6 ? 12 : ratio <= 0.4 ? -10 : 0;
      notes.push(`近10日阳量占比 ${Math.round(ratio * 100)}%`);
    }
    dim06 = { score: clampScore(s), evidence: notes.join(' · ') };
  }

  // 07 系统性风险（60日最大回撤 + 20日年化波动率）
  let dim07 = { score: null, evidence: '缺少波动与回撤区间样本' };
  if (recent60.length >= 15) {
    let peak = -Infinity;
    let maxDD = 0;
    for (const b of recent60) {
      const c = toNum(b.close);
      if (c === null || c <= 0) continue;
      if (c > peak) peak = c;
      const dd = ((c - peak) / peak) * 100;
      if (dd < maxDD) maxDD = dd;
    }
    const r20 = [];
    const slice21 = closes.slice(-21);
    for (let i = 1; i < slice21.length; i += 1) {
      if (slice21[i - 1] > 0) r20.push(Math.log(slice21[i] / slice21[i - 1]));
    }
    let annVol = null;
    if (r20.length >= 10) {
      const mean = r20.reduce((a, b) => a + b, 0) / r20.length;
      const variance = r20.reduce((a, b) => a + (b - mean) ** 2, 0) / (r20.length - 1);
      annVol = Math.sqrt(variance) * Math.sqrt(252) * 100;
    }
    let s = 74;
    s += maxDD >= -8 ? 14 : maxDD >= -15 ? 4 : maxDD <= -28 ? -28 : -12;
    if (annVol !== null) {
      s += annVol <= 25 ? 8 : annVol >= 55 ? -18 : annVol >= 40 ? -8 : 0;
    }
    dim07 = {
      score: clampScore(s),
      evidence: `60日最大回撤 ${maxDD.toFixed(1)}%${annVol !== null ? ` · 20日年化波动 ${annVol.toFixed(1)}%` : ''}`,
    };
  }

  const byId = {
    fundamental: dim01,
    prosperity: dim02,
    capital: dim03,
    policy: dim04,
    sentiment: dim05,
    technical: dim06,
    macro_risk: dim07,
  };
  const pitInsights =
    dh?.pitInsights && dh.pitInsights.available && dh.pitInsights.found ? dh.pitInsights : null;
  const pitDims = pitInsights?.seven_dim_resonance?.dimensions || null;
  let pitBackfilledCount = 0;

  const dims = RESONANCE_DIMS.map((def) => {
    const calc = byId[def.id] || { score: null, evidence: '' };
    const pitDim = pitDims && typeof pitDims === 'object' ? pitDims[def.id] || null : null;
    const pitScore = toNum(pitDim?.score);
    let score = calc.score;
    let evidence = calc.evidence || def.factors;
    let source = score !== null ? 'live' : 'pending';
    if (score === null && pitScore !== null) {
      score = clampScore(pitScore);
      evidence = String(pitDim?.evidence || '').trim() || evidence;
      source = 'pit';
      pitBackfilledCount += 1;
    } else if (score !== null && pitScore !== null) {
      source = 'live+pit';
      const pitNote = String(pitDim?.evidence || '').trim();
      if (pitNote) {
        evidence = `${evidence} · PIT(${clampScore(pitScore)}): ${pitNote}`;
      }
    }
    const meta = scoreToneAndLabel(score);
    return {
      ...def,
      score,
      pitScore: pitScore !== null ? clampScore(pitScore) : null,
      source,
      tone: meta.tone,
      status: meta.label,
      evidence,
    };
  });
  const scored = dims.filter((d) => d.score !== null);
  const composite = scored.length
    ? Math.round(scored.reduce((acc, d) => acc + d.score, 0) / scored.length)
    : null;
  const compMeta = scoreToneAndLabel(composite);
  return {
    dims,
    composite,
    scoredCount: scored.length,
    totalCount: dims.length,
    tone: compMeta.tone,
    label: compMeta.label,
    pitBackfilledCount,
    pitAsOfDate: pitInsights?.as_of_date || null,
    wikiEraSlot: pitInsights?.wiki_era_slot || null,
    specialistCommittee: pitInsights?.specialist_committee || null,
  };
}

function renderResonanceCardsHtml(res) {
  const dimCards = res.dims
    .map((dim) => {
      const scoreText = dim.score === null ? '--' : String(dim.score);
      const sourceLabel =
        dim.source === 'pit' ? 'PIT仓' : dim.source === 'live+pit' ? '实时+PIT' : dim.tag;
      const barHtml = dim.score === null
        ? '<div class="rwb-f9-res-bar is-pending"><i></i></div>'
        : `<div class="rwb-f9-res-bar"><i class="tone-${dim.tone}" style="width:${dim.score}%"></i></div>`;
      return `<div class="rwb-f9-res-card${dim.score === null ? ' is-pending' : ''}" data-f9-res-dim="${dim.id}" data-f9-res-source="${escapeHtml(dim.source || 'pending')}"><div class="rwb-f9-res-head"><span class="rwb-f9-res-idx">${dim.index}</span><strong>${escapeHtml(dim.title)}</strong><span class="rwb-f9-res-tag">${escapeHtml(sourceLabel)}</span></div><div class="rwb-f9-res-score-row"><span class="rwb-f9-res-score tone-${dim.tone}">${scoreText}</span><span class="rwb-f9-res-status tone-${dim.tone}">${escapeHtml(dim.status)}</span></div>${barHtml}<p class="rwb-f9-res-factors" data-tooltip="${escapeHtml(dim.evidence)}">${escapeHtml(dim.evidence)}</p></div>`;
    })
    .join('');

  const scored = res.dims.filter((d) => d.score !== null);
  const missing = res.dims.filter((d) => d.score === null);
  const sortedByScore = [...scored].sort((a, b) => b.score - a.score);
  const strongest = sortedByScore[0] || null;
  const weakest = sortedByScore.length > 1 ? sortedByScore.at(-1) : null;
  const strongCount = scored.filter((d) => d.score >= 70).length;
  const spectrumHtml = res.dims
    .map((d) => {
      const h = d.score === null ? 10 : Math.max(14, Math.min(100, d.score));
      const tip = `${d.index} ${d.title}：${d.score === null ? '待取得' : `${d.score} 分（${d.status}）`}`;
      return `<div class="rwb-f9-res-spec-col" data-tooltip="${escapeHtml(tip)}"><span class="rwb-f9-res-spec-val">${d.score === null ? '—' : d.score}</span><div class="rwb-f9-res-spec-track"><i class="tone-${d.tone}${d.score === null ? ' is-pending' : ''}" style="height:${h}%"></i></div><span class="rwb-f9-res-spec-idx">${d.index}</span></div>`;
    })
    .join('');
  const jumpTab = missing.some((d) => d.id === 'fundamental')
    ? { tab: 'financials', label: '补齐财务数据 →' }
    : res.pitAsOfDate
      ? { tab: 'pit', label: '查看 PIT 实证 →' }
      : { tab: 'overview', label: '查看 F9 资料 →' };
  const eraSlot = res.wikiEraSlot;
  const eraText = eraSlot
    ? (eraSlot.summary
        ? String(eraSlot.summary)
        : `${eraSlot.era_id ? `Era ${eraSlot.era_id} · ` : ''}右脑 research-wiki 逻辑插槽（待挂载）`)
    : '';
  const eraRowHtml = eraText
    ? `<div class="rwb-f9-res-insight-row" data-f9-wiki-era-slot="1"><span>右脑逻辑</span><strong data-tooltip="${escapeHtml(eraSlot?.note || eraText)}">${escapeHtml(eraText)}</strong></div>`
    : '';
  const overviewTag = res.pitAsOfDate
    ? `${res.scoredCount}/${res.totalCount} 维 · PIT ${res.pitAsOfDate}`
    : `${res.scoredCount}/${res.totalCount} 维已量化`;
  const summaryCard = `<div class="rwb-f9-res-card rwb-f9-res-overview-card" data-f9-res-overview="1"><div class="rwb-f9-res-head"><span class="rwb-f9-res-idx">Σ</span><strong>共振结构总览</strong><span class="rwb-f9-res-tag">${escapeHtml(overviewTag)}</span></div><div class="rwb-f9-res-overview-body"><div class="rwb-f9-res-spectrum" role="img" aria-label="七维共振分值谱图">${spectrumHtml}</div><div class="rwb-f9-res-insights"><div class="rwb-f9-res-insight-row"><span>强共振维</span><strong>${strongCount} / ${scored.length || res.totalCount} 项</strong></div>${strongest ? `<div class="rwb-f9-res-insight-row"><span>最强催化</span><strong class="tone-${strongest.tone}">${escapeHtml(strongest.title)} · ${strongest.score}</strong></div>` : ''}${weakest ? `<div class="rwb-f9-res-insight-row"><span>相对偏弱</span><strong class="tone-${weakest.tone}">${escapeHtml(weakest.title)} · ${weakest.score}</strong></div>` : ''}${missing.length ? `<div class="rwb-f9-res-insight-row"><span>待补维度</span><strong>${escapeHtml(missing.map((d) => d.title).join('、'))}</strong></div>` : ''}${eraRowHtml}<div class="rwb-f9-res-overview-foot"><button type="button" class="rwb-f9-link" data-f9-res-jump-tab="${jumpTab.tab}">${jumpTab.label}</button></div></div></div></div>`;
  return `${dimCards}${summaryCard}`;
}

function escapeHtml(raw) {
  return String(raw ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function toNum(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function safeHref(raw) {
  const s = String(raw || '').trim();
  return SAFE_HTTP_RE.test(s) ? s : '';
}

function fmtPrice(v) {
  const n = toNum(v);
  return n === null ? '--' : n.toFixed(2);
}

function fmtSigned(v, suffix = '') {
  const n = toNum(v);
  if (n === null) return '';
  return `${n > 0 ? '+' : ''}${n.toFixed(2)}${suffix}`;
}

function fmtAmount(v, signed = false) {
  const n = toNum(v);
  if (n === null) return '--';
  const sign = signed && n > 0 ? '+' : n < 0 ? '-' : '';
  const abs = Math.abs(n);
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(2)}亿`;
  if (abs >= 1e4) return `${sign}${(abs / 1e4).toFixed(2)}万`;
  return `${sign}${abs.toFixed(2)}`;
}

function fmtShares(v) {
  const n = toNum(v);
  if (n === null) return '--';
  const abs = Math.abs(n);
  if (abs >= 1e8) return `${(n / 1e8).toFixed(2)}亿股`;
  if (abs >= 1e4) return `${(n / 1e4).toFixed(2)}万股`;
  return `${Math.round(n).toLocaleString('zh-CN')}股`;
}

function fmtPct(v) {
  const n = toNum(v);
  return n === null ? '--' : `${n.toFixed(2)}%`;
}

function fmtDate(raw) {
  const s = String(raw || '').trim();
  const m = /(\d{4})-(\d{2})-(\d{2})/.exec(s);
  return m ? `${m[1]}-${m[2]}-${m[3]}` : s.slice(0, 10) || '--';
}

function fmtShortDate(raw) {
  const d = fmtDate(raw);
  return /^\d{4}-\d{2}-\d{2}$/.test(d) ? d.slice(5) : d;
}

function shortPeriodLabel(raw) {
  const d = fmtDate(raw);
  const m = /^(\d{4})-(\d{2})/.exec(d);
  if (!m) return d;
  const yy = m[1].slice(2);
  if (m[2] === '12') return `${yy}年`;
  if (m[2] === '09') return `${yy}Q3`;
  if (m[2] === '06') return `${yy}H1`;
  if (m[2] === '03') return `${yy}Q1`;
  return d.slice(2, 7);
}

function fmtPeriodLabel(raw) {
  const d = fmtDate(raw);
  const m = /^(\d{4})-(\d{2})/.exec(d);
  if (!m) return d;
  const yy = m[1].slice(2);
  if (m[2] === '03') return `${yy}Q1`;
  if (m[2] === '06') return `${yy}H1`;
  if (m[2] === '09') return `${yy}Q3`;
  if (m[2] === '12') return `${yy}年`;
  return `${yy}-${m[2]}`;
}

const F9_TABS_BY_TYPE = Object.freeze({
  stock: F9_TABS,
  etf: [
    { id: 'overview', label: '速览' },
    { id: 'holdings', label: '重仓股' },
    { id: 'distributions', label: '分红' },
    { id: 'materials', label: '资料' },
  ],
  fund: [
    { id: 'overview', label: '速览' },
    { id: 'holdings', label: '重仓股' },
    { id: 'distributions', label: '分红' },
    { id: 'materials', label: '资料' },
  ],
  index: [
    { id: 'overview', label: '速览' },
    { id: 'materials', label: '资料' },
  ],
  bond: [
    { id: 'overview', label: '速览' },
    { id: 'materials', label: '资料' },
  ],
  futures: [
    { id: 'overview', label: '速览' },
    { id: 'materials', label: '资料' },
  ],
  commodity: [
    { id: 'overview', label: '速览' },
    { id: 'materials', label: '资料' },
  ],
});

const ASSET_TYPE_BADGES = Object.freeze({
  index: '指数',
  etf: 'ETF',
  fund: '基金',
  bond: '债券',
  futures: '期货',
  commodity: '商品',
});

export function tabsForAssetType(assetType = 'stock', symbol = '') {
  if (assetType === 'stock' && overseasMarket(symbol)) {
    return F9_TABS.filter(tab => ['overview', 'financials', 'materials'].includes(tab.id));
  }
  return F9_TABS_BY_TYPE[String(assetType || 'stock').toLowerCase()] || F9_TABS;
}

function normalizeHoldingStockHref(rawCode) {
  const digits = String(rawCode || '').trim().replace(/\D/g, '');
  if (digits.length !== 6) return '';
  const market = digits.startsWith('6') ? 'SH' : (digits.startsWith('8') || digits.startsWith('4') || digits.startsWith('92')) ? 'BJ' : 'SZ';
  return `#/assets?view=overview&asset=${encodeURIComponent(`${digits}.${market}`)}&asset_type=stock`;
}

function pickHoldingField(row, candidates) {
  if (!row || typeof row !== 'object') return '';
  for (const key of candidates) {
    if (row[key] !== undefined && row[key] !== null && String(row[key]).trim() !== '') {
      return String(row[key]).trim();
    }
  }
  const normalizedKeys = Object.keys(row);
  for (const want of candidates) {
    const compactWant = want.replace(/\s+/g, '');
    const hit = normalizedKeys.find((k) => k.replace(/\s+/g, '') === compactWant);
    if (hit && row[hit] !== undefined && row[hit] !== null && String(row[hit]).trim() !== '') {
      return String(row[hit]).trim();
    }
  }
  return '';
}

function marketStampFor(symbol, assetType = 'stock') {
  const upper = String(symbol || '').toUpperCase();
  if (assetType === 'index') {
    if (['HSI', 'HSTECH', 'HSCEI'].includes(upper)) return 'HKEX HKD';
    if (['DJI', 'NASDAQ', 'SP500'].includes(upper)) return 'US USD';
    if (upper.endsWith('.SH') || upper === 'SSE' || upper === 'CSI300') return 'SSE INDEX';
    if (upper.endsWith('.SZ') || upper === 'CHINEXT') return 'SZSE INDEX';
    if (upper.endsWith('.BJ')) return 'BSE INDEX';
    return 'INDEX';
  }
  if (assetType === 'etf') return upper.endsWith('.SZ') ? 'SZSE ETF' : 'SSE ETF';
  if (assetType === 'fund') return '公募基金 CNY';
  if (assetType === 'bond') return upper.endsWith('.SZ') ? 'SZSE BOND' : upper.endsWith('.IB') ? 'CFETS BOND' : 'SSE BOND';
  if (assetType === 'futures') return '期货合约';
  if (assetType === 'commodity') return '商品现货';
  if (upper.endsWith('.SH')) return 'SSE CNY';
  if (upper.endsWith('.SZ')) return 'SZSE CNY';
  if (upper.endsWith('.BJ')) return 'BSE CNY';
  if (upper.endsWith('.HK')) return 'HKEX HKD';
  if (upper.endsWith('.US')) return 'US USD';
  return '';
}

function isEditableTarget(target) {
  if (!target || typeof target !== 'object') return false;
  const tag = String(target.tagName || '').toUpperCase();
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return Boolean(target.isContentEditable);
}

/** Build a pure F9 overview view model strictly from live assetDataHub snapshot fields. */
export function buildF9ViewModel(dh = {}, symbolFallback = '') {
  const rawSymbol = String(dh?.symbol || symbolFallback || '').trim();
  const symbol = hsiPriceSymbol(rawSymbol) || rawSymbol;
  const assetType = String(dh?.assetType || 'stock').toLowerCase();
  const market = overseasQuoteInfo({ ...dh, symbol });
  const isFundLike = assetType === 'fund' || assetType === 'etf';
  const quote = dh?.quote && typeof dh.quote === 'object' ? dh.quote : null;
  const profile = dh?.profile && typeof dh.profile === 'object' ? dh.profile : null;
  const financials = Array.isArray(dh?.financials) ? dh.financials : [];
  const klineRows = Array.isArray(dh?.klineRows) ? dh.klineRows : [];
  const news = Array.isArray(dh?.news) ? dh.news : [];
  const announcements = Array.isArray(dh?.announcements) ? dh.announcements : [];
  const research = Array.isArray(dh?.research) ? dh.research : [];
  const holdersSummary = dh?.holdersSummary && typeof dh.holdersSummary === 'object' ? dh.holdersSummary : null;
  const holdersDetails = Array.isArray(dh?.holdersDetails) ? dh.holdersDetails : [];
  const fundProfile = Array.isArray(dh?.fundProfile) ? dh.fundProfile : [];
  const fundHoldings = Array.isArray(dh?.fundHoldings) ? dh.fundHoldings : [];
  const fundDistributions = Array.isArray(dh?.fundDistributions) ? dh.fundDistributions : [];

  const { latestBar, priorClose, sessionDate, reportedChange, reportedPct } = quoteBarContext(symbol, assetType, quote, klineRows);
  const closeNum = toNum(quote?.['最新价'] ?? quote?.close ?? quote?.price ?? latestBar?.close);
  const ycloseNum = toNum(quote?.['昨收'] ?? quote?.yclose ?? quote?.prev_close ?? quote?.previous_close ?? priorClose);
  const openNum = toNum(quote?.['今开'] ?? quote?.open ?? latestBar?.open);
  const amountNum = toNum(quote?.['成交额'] ?? quote?.amount ?? latestBar?.amount);
  const changeNum = reportedChange ?? (closeNum !== null && ycloseNum !== null ? closeNum - ycloseNum : sessionDate != null ? null : toNum(quote?.['涨跌额'] ?? quote?.change));
  const changePctNum = reportedPct ?? (
    isFundLike && toNum(quote?.change_pct ?? latestBar?.daily_change_pct) !== null
      ? toNum(quote?.change_pct ?? latestBar?.daily_change_pct)
      : closeNum !== null && ycloseNum !== null && ycloseNum > 0
        ? ((closeNum - ycloseNum) / ycloseNum) * 100
        : sessionDate != null ? null : toNum(quote?.['涨跌幅'] ?? quote?.change_pct ?? quote?.pct_chg));

  const name = cleanSecurityName(
    quote?.['简称'] || quote?.name || profile?.SECURITY_NAME_ABBR || profile?.ORG_NAME || profile?.name || profile?.company_name || symbol || (ASSET_TYPE_BADGES[assetType] || '个股'),
  );
  const quoteDate = market ? market.date : fmtDate(quote?.['时间'] || quote?.date || dh?.quoteMeta?.asOf || latestBar?.date);
  const tone = changePctNum === null ? 'flat' : changePctNum > 0 ? 'up' : changePctNum < 0 ? 'down' : 'flat';
  const priceDecimals = isFundLike && closeNum !== null && Math.abs(closeNum) < 20 ? 4 : 2;
  const fmtAssetPrice = (v) => {
    const n = toNum(v);
    return n === null ? '--' : formatAssetPrice(n, `${assetType}:${symbol}`, value => value.toFixed(priceDecimals));
  };

  let high52 = null;
  let low52 = null;
  let maxDdPct = null;
  let peakClose = null;
  const annual = assetType === 'index' ? indexAnnualHistory(klineRows, quoteDate, quote) : null;
  const tailYear = annual?.year ?? klineRows.slice(-252);
  for (const bar of annual?.weeks52 ?? tailYear) {
    const h = toNum(bar?.high ?? bar?.close);
    const l = toNum(bar?.low ?? bar?.close);
    if (h !== null && (high52 === null || h > high52)) high52 = h;
    if (l !== null && (low52 === null || l < low52)) low52 = l;
  }
  for (const bar of tailYear) {
    const c = toNum(bar?.close);
    if (c !== null && c > 0) {
      if (peakClose === null || c > peakClose) peakClose = c;
      const dd = ((c - peakClose) / peakClose) * 100;
      if (maxDdPct === null || dd < maxDdPct) maxDdPct = dd;
    }
  }

  let ytdPct = null;
  if (closeNum !== null && klineRows.length > 1) {
    const year = (quoteDate !== '--' ? quoteDate : fmtDate(latestBar?.date)).slice(0, 4);
    if (/^\d{4}$/.test(year)) {
      const prevYearBar = [...klineRows].reverse().find((b) => String(b?.date || '').slice(0, 4) < year);
      const base = toNum(annual ? annual.previousClose : prevYearBar?.close);
      if (base !== null && base > 0) ytdPct = ((closeNum - base) / base) * 100;
    }
  }

  const latestFin = financials[0] || null;
  const currency = reportCurrency(latestFin, dh?.financialsMeta);
  const periodLabel = market ? fmtDate : fmtPeriodLabel;
  const latestFinPeriod = latestFin
    ? [periodLabel(latestFin.REPORTDATE || latestFin.report_date), market && (currency || '财报币种未提供')].filter(Boolean).join(' · ')
    : '';

  const keyStats = [];
  const pushStat = (label, value, statTone = 'flat') => {
    if (value && value !== '--') keyStats.push({ label, value, tone: statTone });
  };
  if (isFundLike) {
    pushStat('单位净值', fmtAssetPrice(closeNum));
    const cumNav = toNum(quote?.cumulative_nav ?? latestBar?.cumulative_nav);
    if (cumNav !== null) pushStat('累计净值', fmtAssetPrice(cumNav));
    if (changePctNum !== null) pushStat('日涨跌幅', fmtSigned(changePctNum, '%'), tone);
    if (ytdPct !== null) pushStat('今年以来', fmtSigned(ytdPct, '%'), ytdPct > 0 ? 'up' : ytdPct < 0 ? 'down' : 'flat');
    if (maxDdPct !== null) pushStat('近1年最大回撤', `${maxDdPct.toFixed(2)}%`, maxDdPct < 0 ? 'down' : 'flat');
    if (high52 !== null) pushStat('52周高', fmtAssetPrice(high52));
    if (low52 !== null) pushStat('52周低', fmtAssetPrice(low52));
    if (profile?.['资产规模']) pushStat('资产规模', String(profile['资产规模']));
    if (profile?.['跟踪标的'] && !/无跟踪标的/.test(String(profile['跟踪标的']))) {
      pushStat('跟踪标的', String(profile['跟踪标的']));
    }
  } else if (assetType === 'stock') {
    if (latestFin) {
      pushStat('营业总收入', fmtAmount(latestFin.TOTAL_OPERATE_INCOME ?? latestFin.revenue));
      pushStat(market ? '净利润' : '归母净利润', fmtAmount(latestFin.PARENT_NETPROFIT ?? latestFin.net_profit));
      pushStat(market ? 'ROE' : '加权 ROE', fmtPct(latestFin.WEIGHTAVG_ROE ?? latestFin.roe));
      if (toNum(latestFin.GROSS_PROFIT_MARGIN ?? latestFin.gross_margin) !== null) {
        pushStat('毛利率', fmtPct(latestFin.GROSS_PROFIT_MARGIN ?? latestFin.gross_margin));
      }
    }
    if (toNum(quote?.['总市值'] ?? quote?.market_cap) !== null) {
      pushStat('总市值', fmtAmount(quote['总市值'] ?? quote.market_cap));
    }
    if (toNum(quote?.['市盈率'] ?? quote?.pe_ttm) !== null) {
      pushStat('PE(TTM)', fmtPrice(quote['市盈率'] ?? quote.pe_ttm));
    }
    if (toNum(quote?.['市净率'] ?? quote?.pb) !== null) {
      pushStat('PB', fmtPrice(quote['市净率'] ?? quote.pb));
    }
    pushStat('今开', fmtAssetPrice(openNum));
    pushStat('昨收', fmtAssetPrice(ycloseNum));
    pushStat('成交额', fmtAmount(amountNum));
    if (ytdPct !== null) pushStat('今年以来', fmtSigned(ytdPct, '%'), ytdPct > 0 ? 'up' : ytdPct < 0 ? 'down' : 'flat');
    if (high52 !== null) pushStat('52周高', fmtAssetPrice(high52));
    if (low52 !== null) pushStat('52周低', fmtAssetPrice(low52));
    if (holdersSummary?.top10_pct != null) pushStat('前十持股', fmtPct(holdersSummary.top10_pct));
  } else {
    const priceLabel = market?.retired ? '历史点位' : assetType === 'index' ? '最新点位' : '最新价';
    pushStat(priceLabel, fmtAssetPrice(closeNum), tone);
    if (changePctNum !== null) pushStat('涨跌幅', fmtSigned(changePctNum, '%'), tone);
    pushStat(market?.retired ? '当日开盘' : '今开', fmtAssetPrice(openNum));
    pushStat(market?.retired ? '前收' : '昨收', fmtAssetPrice(ycloseNum));
    if (amountNum !== null && amountNum > 0) pushStat('成交额', fmtAmount(amountNum));
    if (!market?.retired && ytdPct !== null) pushStat('今年以来', fmtSigned(ytdPct, '%'), ytdPct > 0 ? 'up' : ytdPct < 0 ? 'down' : 'flat');
    if (maxDdPct !== null) pushStat('近1年最大回撤', `${maxDdPct.toFixed(2)}%`, maxDdPct < 0 ? 'down' : 'flat');
    if (high52 !== null) pushStat('52周高', fmtAssetPrice(high52));
    if (low52 !== null) pushStat('52周低', fmtAssetPrice(low52));
  }

  const miniSource = financials.slice(0, 5).filter(row => hasFinancialPair(row)
    && (!market || (currency && reportCurrency(row, dh?.financialsMeta) === currency))).reverse();
  const maxRev = Math.max(
    1,
    ...miniSource.map((r) => Math.abs(toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue) || 0)),
  );
  const miniBars = miniSource.map((r) => {
    const rev = toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue) || 0;
    const np = toNum(r?.PARENT_NETPROFIT ?? r?.net_profit) || 0;
    return {
      label: periodLabel(r?.REPORTDATE || r?.report_date),
      revPct: Math.max(8, Math.round((Math.abs(rev) / maxRev) * 100)),
      npPct: Math.max(6, Math.round((Math.abs(np) / maxRev) * 100)),
      revText: fmtAmount(rev),
      npText: fmtAmount(np),
    };
  });

  const profileRows = [];
  if (market) {
    if (assetType === 'stock') {
      profileRows.push({ label: '交易币种', value: market.currency }, { label: '财报币种', value: currency || '未提供' });
      if (profile?.company_name) profileRows.push({ label: '公司名称', value: profile.company_name });
      if (profile?.industry) profileRows.push({ label: '行业', value: profile.industry });
      if (dh?.financialsMeta?.provider) profileRows.push({ label: '财报来源', value: dh.financialsMeta.provider });
    }
    if (market.provider) profileRows.push({ label: '行情来源', value: profile?.directoryDetails && market.provider === 'ext_gjresearch' ? '国金研究' : market.provider });
    if (market.date) profileRows.push({ label: '行情日期', value: `${market.date} · ${market.zone}` });
  }
  if (isFundLike) {
    const wanted = ['基金类型', '基金管理人', '基金经理人', '基金经理', '成立日期/规模', '资产规模', '管理费率', '托管费率', '跟踪标的'];
    const seenLabels = new Set();
    for (const row of fundProfile) {
      const k = String(row?.field || '').trim();
      const v = String(row?.value ?? row?.original_value ?? '').trim();
      if (k && v && wanted.includes(k) && !seenLabels.has(k)) {
        seenLabels.add(k);
        profileRows.push({ label: k, value: v });
      }
    }
  } else if (assetType === 'index') {
    if (profile?.directoryLabel) profileRows.push({ label: '恒生目录', value: String(profile.directoryLabel) });
    if (quote?.market) profileRows.push({ label: '所属市场', value: String(quote.market) });
    if (quote?.currency) profileRows.push({ label: '计价币种', value: String(quote.currency) });
    if (quote?.publisher) profileRows.push({ label: '发布机构', value: String(quote.publisher) });
    for (const [key, label] of [['publisher', '发布机构'], ['base_date', '基日'], ['base_point', '基点'], ['methodology', '编制方法'], ['end_date', '截止日期']]) {
      const value = profile?.[key];
      if (value != null && value !== '' && !(key === 'publisher' && quote?.publisher)) profileRows.push({ label, value: String(value) });
    }
    if (!market && dh?.klineMeta?.provider) profileRows.push({ label: '行情来源', value: String(dh.klineMeta.provider) });
    if (klineRows.length) profileRows.push({ label: '已加载区间', value: `${klineRows[0].date} ~ ${klineRows.at(-1).date}（${klineRows.length} 交易日）` });
  } else if (assetType === 'stock') {
    if (profile?.EM2016) profileRows.push({ label: '所属行业', value: String(profile.EM2016) });
    if (profile?.TRADE_MARKET) profileRows.push({ label: '上市板块', value: String(profile.TRADE_MARKET) });
    if (profile?.CHAIRMAN) profileRows.push({ label: '董事长', value: String(profile.CHAIRMAN) });
    if (profile?.EMP_NUM != null) {
      const emp = toNum(profile.EMP_NUM);
      profileRows.push({ label: '员工人数', value: emp !== null ? `${emp.toLocaleString('zh-CN')}人` : String(profile.EMP_NUM) });
    }
    if (!market && profile?.REG_CAPITAL != null) {
      const cap = toNum(profile.REG_CAPITAL);
      profileRows.push({ label: '注册资本', value: cap !== null ? fmtAmount(cap * 1e4) : String(profile.REG_CAPITAL) });
    }
    if (holdersDetails[0]?.shareholder_name) {
      const top1 = holdersDetails[0];
      const ratio = top1.share_ratio != null ? ` (${fmtPct(top1.share_ratio)})` : '';
      profileRows.push({ label: '第一大股东', value: `${top1.shareholder_name}${ratio}` });
    }
  }

  const latestHoldingPeriod = fundHoldings[0]?.report_period ? String(fundHoldings[0].report_period) : '';
  const fundTopHoldings = (latestHoldingPeriod
    ? fundHoldings.filter((r) => String(r?.report_period || '') === latestHoldingPeriod)
    : fundHoldings
  )
    .slice(0, 8)
    .map((r) => {
      const code = pickHoldingField(r, ['股票代码', 'code']);
      return {
        code,
        name: pickHoldingField(r, ['股票名称', 'name']) || code || '--',
        weight: pickHoldingField(r, ['占净值比例', '占净值 比例', 'weight']) || '--',
        href: normalizeHoldingStockHref(code),
      };
    });

  const indexGap = assetType === 'index' && !klineRows.length ? dh?.errors?.kline : '';
  const introRaw = isFundLike
    ? [profile?.ORG_NAME, profile?.['业绩比较基准'] ? `业绩比较基准：${profile['业绩比较基准']}` : ''].filter(Boolean).join(' · ')
    : assetType === 'index'
      ? `${name}（${symbol}） · ${indexGap || dh?.klineMeta?.historyNotice || (klineRows.length ? '可查看历史走势和区间回撤。' : '暂无已核验的历史行情。')}`
      : String(profile?.ORG_PROFILE || profile?.description || '').replace(/\s+/g, ' ').trim();
  const intro = introRaw.length > 260 ? `${introRaw.slice(0, 260).trimEnd()}…` : introRaw;

  const recentNews = news.slice(0, 6).map((row, idx) => ({
    id: String(row?.id || `f9-news-${idx}`),
    date: fmtShortDate(row?.published_at || row?.date),
    title: String(row?.title || row?.summary || '相关资讯').trim(),
    source: String(row?.publisher || row?.source || '').trim(),
    href: safeHref(row?.url || row?.href || row?.source_url),
  }));

  const recentAnnouncements = announcements.slice(0, 6).map((row, idx) => ({
    id: String(row?.id || `f9-ann-${idx}`),
    date: fmtShortDate(row?.document_date || row?.published_at || row?.date),
    title: String(row?.title || '公司公告').trim(),
    source: String(row?.publisher || '公告').trim(),
    href: safeHref(row?.url || row?.href),
  }));

  const labelTarget = name && symbol && name !== symbol ? `${name}（${symbol}）` : symbol || name;
  const aiPrompts = isFundLike
    ? [
        {
          id: 'fund_holdings',
          title: '持仓与风格拆解',
          desc: '分析重仓股集中度、行业暴露与风格漂移',
          prompt: `请分析 ${labelTarget} 的最新重仓持仓结构、核心行业暴露与投资风格特征。`,
        },
        {
          id: 'fund_perf',
          title: '业绩与回撤评估',
          desc: '评估风险调整收益、最大回撤与牛熊适应性',
          prompt: `请评估 ${labelTarget} 的历史净值表现、回撤控制能力与当前阶段配置性价比。`,
        },
        {
          id: 'fund_benchmark',
          title: '跟踪标的景气度',
          desc: '结合所跟踪指数/赛道当前估值与景气周期',
          prompt: `请结合 ${labelTarget} 所跟踪标的或投资赛道的估值分位与景气度，给出配置建议。`,
        },
        {
          id: 'fund_peers',
          title: '同类产品与费率对比',
          desc: '对比同类 ETF/基金规模、费率与跟踪误差',
          prompt: `请将 ${labelTarget} 与同赛道主流 ETF/公募基金在费率、流动性与收益弹性上做横向对比。`,
        },
      ]
    : assetType === 'index'
      ? [
          {
            id: 'idx_valuation',
            title: '宏观与估值分位',
            desc: '拆解当前 ERP、PE/PB 分位与盈利预期',
            prompt: `请分析 ${labelTarget} 当前的估值分位、宏观流动性环境与盈利周期位置。`,
          },
          {
            id: 'idx_structure',
            title: '成分股与行业权重',
            desc: '梳理前十大权重股与核心行业驱动力',
            prompt: `请梳理 ${labelTarget} 的核心行业权重分布、龙头成分股盈利趋势与结构性驱动因素。`,
          },
          {
            id: 'idx_technical',
            title: '量价与趋势结构',
            desc: '结合 K 线趋势、均线排列与关键支撑阻力',
            prompt: `请结合近期量价走势分析 ${labelTarget} 的技术趋势、关键支撑阻力位与市场情绪。`,
          },
          {
            id: 'idx_global',
            title: '全球大类资产对比',
            desc: '与中美港核心指数及利率/商品联动对照',
            prompt: `请将 ${labelTarget} 与全球主要股指、美债利率及大宗商品做跨资产相对强弱对比。`,
          },
        ]
      : [
          {
            id: 'thesis',
            title: '投资逻辑拆解',
            desc: '梳理主业护城河、增长驱动与核心预期差',
            prompt: `请针对 ${labelTarget} 展开核心投资逻辑拆解：主营业务壁垒、行业景气与当前核心预期差是什么？`,
          },
          {
            id: 'earnings',
            title: '最新财报解读',
            desc: latestFinPeriod ? `拆解 ${latestFinPeriod} 营收、利润质量与 ROE 变化` : '拆解最新定期报告营收、利润质量与现金流',
            prompt: `请结合最新财务数据解读 ${labelTarget} 的财报质量：营收与归母净利趋势、盈利能力与潜在风险点。`,
          },
          {
            id: 'capital',
            title: '筹码与资金面',
            desc: '结合 K 线筹码分布、融资融券与资金流向',
            prompt: `请分析 ${labelTarget} 近期量价结构、筹码分布重心、融资融券及资金面变化。`,
          },
          {
            id: 'catalyst',
            title: '公告与研报汇总',
            desc: '聚合近期重要公告、事件催化与机构分歧',
            prompt: `请汇总 ${labelTarget} 近期重要公司公告、市场资讯与机构研报观点，提炼关键催化与风险。`,
          },
        ];

  const rawOperations = Array.isArray(dh?.operations) ? dh.operations : [];
  const operationsHighlights = [...rawOperations]
    .filter((r) => r && (r.MAINPOINT_CONTENT || r.KEYWORD || r.KEY_CLASSIF))
    .sort((a, b) => Number(String(b?.IS_POINT || '0') === '1') - Number(String(a?.IS_POINT || '0') === '1'))
    .slice(0, 4)
    .map((r) => {
      const content = String(r.MAINPOINT_CONTENT || '').replace(/\s+/g, ' ').trim();
      return {
        category: String(r.KEY_CLASSIF || '经营要点').trim(),
        keyword: String(r.KEYWORD || '').trim(),
        isPoint: String(r.IS_POINT || '0') === '1',
        snippet: content.length > 96 ? `${content.slice(0, 96).trimEnd()}…` : content,
      };
    });

  return {
    symbol,
    assetType,
    assetTypeBadge: ASSET_TYPE_BADGES[assetType] || '',
    name,
    price: fmtAssetPrice(closeNum),
    change: changeNum !== null ? `${changeNum > 0 ? '+' : ''}${fmtAssetPrice(changeNum)}` : '',
    changePct: fmtSigned(changePctNum, '%'),
    tone,
    marketStamp: market ? `${market.market === 'HK' ? 'HKEX' : 'US'} ${market.currency} · ${market.status}` : marketStampFor(symbol, assetType),
    quoteDate: quoteDate !== '--' ? quoteDate : '',
    intro,
    operationsHighlights,
    latestFinPeriod,
    latestHoldingPeriod,
    fundTopHoldings,
    keyStats: keyStats.slice(0, 10),
    miniBars,
    profileRows,
    recentNews,
    recentAnnouncements,
    badges: {
      news: news.length || null,
      announcements: announcements.length || null,
      research: research.length || null,
      holdings: fundTopHoldings.length || null,
      distributions: fundDistributions.length || null,
    },
    aiPrompts: indexGap ? [] : aiPrompts,
  };
}

function renderF9OverviewStatsHtml(model) {
  return model.keyStats.length
    ? model.keyStats
        .map(
          (row) =>
            `<div class="rwb-f9-kv-row"><span class="rwb-f9-kv-k">${escapeHtml(row.label)}</span><strong class="rwb-f9-kv-v${row.tone && row.tone !== 'flat' ? ` tone-${row.tone}` : ''}">${escapeHtml(row.value)}</strong></div>`,
        )
        .join('')
    : '<div class="rwb-f9-empty">暂无关键统计快照</div>';
}

export function renderF9OverviewMarkup(model, { feedTab = 'news', loadingNews = false, loadingAnn = false } = {}) {
  const isStock = !model.assetType || model.assetType === 'stock';
  const isFundLike = model.assetType === 'fund' || model.assetType === 'etf';
  const aiHtml = model.aiPrompts
    .map(
      (item) =>
        `<button type="button" class="rwb-f9-ai-tile" data-f9-ai="${escapeHtml(item.id)}"><strong><span>${escapeHtml(item.title)}</span><em aria-hidden="true">↗</em></strong><small>${escapeHtml(item.desc)}</small></button>`,
    )
    .join('');

  const statsHtml = renderF9OverviewStatsHtml(model);

  const profileHtml = model.profileRows.length
    ? `<div class="rwb-f9-profile-list">${model.profileRows
        .map(
          (r) =>
            `<div class="rwb-f9-profile-row"><span class="rwb-f9-kv-k">${escapeHtml(r.label)}</span><span class="rwb-f9-profile-v" data-tooltip="${escapeHtml(r.value)}">${escapeHtml(r.value)}</span></div>`,
        )
        .join('')}</div>`
    : '';

  if (!isStock) {
    const holdingsPreviewHtml = isFundLike
      ? `<section class="rwb-f9-sec">
          <div class="rwb-f9-sec-head">
            <h3>前十大重仓股${model.latestHoldingPeriod ? ` <span class="rwb-f9-sec-meta">${escapeHtml(model.latestHoldingPeriod)}</span>` : ''}</h3>
            <button type="button" class="rwb-f9-link" data-f9-tab="holdings">完整持仓 →</button>
          </div>
          ${
            model.fundTopHoldings?.length
              ? (() => {
                  const parsedWeights = model.fundTopHoldings.map((h) => {
                    const n = parseFloat(String(h.weight || '').replace(/[^\d.-]/g, ''));
                    return Number.isFinite(n) && n > 0 ? n : 0;
                  });
                  const maxW = Math.max(...parsedWeights, 0.01);
                  return `<div class="rwb-f9-feed-list rwb-f9-holdings-list">${model.fundTopHoldings
                    .map((h, idx) => {
                      const pct = Math.min(100, Math.max(4, Math.round((parsedWeights[idx] / maxW) * 100)));
                      const nameNode = h.href
                        ? `<a class="rwb-f9-feed-title rwb-f9-holding-link" href="${escapeHtml(h.href)}"><span>${escapeHtml(h.name)}</span>${h.code ? `<span class="rwb-f9-holding-code">${escapeHtml(h.code)}</span>` : ''}</a>`
                        : `<span class="rwb-f9-feed-title"><span>${escapeHtml(h.name)}</span>${h.code ? `<span class="rwb-f9-holding-code">${escapeHtml(h.code)}</span>` : ''}</span>`;
                      return `<div class="rwb-f9-feed-row is-holding"><span class="rwb-f9-holding-rank${idx < 3 ? ' is-top' : ''}">${idx + 1}</span>${nameNode}<span class="rwb-f9-holding-bar" aria-hidden="true"><i style="width:${pct}%"></i></span><strong class="rwb-f9-kv-v">${escapeHtml(h.weight)}</strong></div>`;
                    })
                    .join('')}</div>`;
                })()
              : '<div class="rwb-f9-empty">正在读取基金重仓股或暂无公开股票持仓</div>'
          }
        </section>`
      : '';
    const introHeading = isFundLike ? '基金概览' : model.assetType === 'index' ? '指数概览' : '品种概览';
    return `
      <div class="rwb-f9-grid">
        <div class="rwb-f9-left">
          <section class="rwb-f9-sec">
            <div class="rwb-f9-sec-head">
              <h3>${introHeading}</h3>
              <button type="button" class="rwb-f9-link" data-f9-tab="materials">完整档案 →</button>
            </div>
            <p class="rwb-f9-intro">${escapeHtml(model.intro || '暂无详细说明，可点击「完整档案」或刷新获取。')}</p>
            <div class="rwb-f9-ai-grid" aria-label="AI 投研速览入口">${aiHtml}</div>
          </section>
          ${holdingsPreviewHtml}
        </div>
        <div class="rwb-f9-right">
          <section class="rwb-f9-sec">
            <div class="rwb-f9-sec-head">
              <h3>${isFundLike ? '净值与收益统计' : '行情与区间统计'}</h3>
              ${model.quoteDate ? `<span class="rwb-f9-sec-meta">${escapeHtml(model.quoteDate)}</span>` : ''}
            </div>
            <div class="rwb-f9-kv-grid" data-f9-kv-grid="1">${statsHtml}</div>
          </section>
          ${
            profileHtml
              ? `<section class="rwb-f9-sec">
                  <div class="rwb-f9-sec-head">
                    <h3>核心档案</h3>
                    <button type="button" class="rwb-f9-link" data-f9-tab="materials">全部字段 →</button>
                  </div>
                  ${profileHtml}
                </section>`
              : ''
          }
        </div>
      </div>
    `;
  }

  const feedItems = feedTab === 'announcements' ? model.recentAnnouncements : model.recentNews;
  const feedAvailable = !overseasMarket(model.symbol);
  const isFeedLoading = feedAvailable && (feedTab === 'announcements' ? loadingAnn : loadingNews);
  const feedHtml = feedItems.length
    ? feedItems
        .map((item) => {
          const titleNode = item.href
            ? `<a class="rwb-f9-feed-title" href="${escapeHtml(item.href)}" target="_blank" rel="noopener noreferrer" data-tooltip="${escapeHtml(item.title)}">${escapeHtml(item.title)}</a>`
            : `<span class="rwb-f9-feed-title" data-tooltip="${escapeHtml(item.title)}">${escapeHtml(item.title)}</span>`;
          return `<div class="rwb-f9-feed-row"><span class="rwb-f9-feed-date">${escapeHtml(item.date)}</span>${titleNode}<span class="rwb-f9-feed-src">${escapeHtml(item.source)}</span></div>`;
        })
        .join('')
    : isFeedLoading
      ? '<div class="rwb-inline-skel-rows" role="status" aria-label="正在同步实时动态"><span class="rwb-skel-bar" style="width:92%"></span><span class="rwb-skel-bar" style="width:78%"></span><span class="rwb-skel-bar" style="width:85%"></span><span class="rwb-skel-bar" style="width:68%"></span></div>'
      : `<div class="rwb-f9-empty">${!feedAvailable ? '该市场暂未接入此专题' : feedTab === 'announcements' ? '近 30 日暂无公司公告' : '暂无相关个股资讯'}</div>`;

  const barsHtml = model.miniBars.length
    ? `<div class="rwb-f9-mini-legend" aria-hidden="true"><span><i class="is-rev"></i>营业总收入</span><span><i class="is-np"></i>${overseasMarket(model.symbol) ? '净利润' : '归母净利润'}</span></div><div class="rwb-f9-mini-chart" role="img" aria-label="营收与归母净利润趋势">${model.miniBars
        .map(
          (b) =>
            `<div class="rwb-f9-bar-col" data-tooltip="${escapeHtml(`${b.label}｜营收 ${b.revText}｜归母净利 ${b.npText}`)}"><div class="rwb-f9-bar-pair"><span class="rwb-f9-bar-rev" style="height:${b.revPct}%"></span><span class="rwb-f9-bar-np" style="height:${b.npPct}%"></span></div><span class="rwb-f9-bar-lbl">${escapeHtml(b.label)}</span></div>`,
        )
        .join('')}</div>`
    : '';

  const opsPreviewHtml =
    Array.isArray(model.operationsHighlights) && model.operationsHighlights.length
      ? `<div class="rwb-f9-ops-preview" aria-label="核心经营要点">${model.operationsHighlights
          .map(
            (op) =>
              `<div class="rwb-f9-ops-item${op.isPoint ? ' is-key' : ''}"><div class="rwb-f9-ops-head"><span class="rwb-f9-ops-cat">${escapeHtml(op.category)}</span>${op.keyword && op.keyword !== op.category ? `<strong class="rwb-f9-ops-kw">${escapeHtml(op.keyword)}</strong>` : ''}${op.isPoint ? '<span class="rwb-f9-ops-flag">重点</span>' : ''}</div><p class="rwb-f9-ops-txt">${escapeHtml(op.snippet)}</p></div>`,
          )
          .join('')}</div>`
      : '';

  return `
    <div class="rwb-f9-grid">
      <div class="rwb-f9-left">
        <section class="rwb-f9-sec">
          <div class="rwb-f9-sec-head">
            <h3>公司简介</h3>
            <button type="button" class="rwb-f9-link" data-f9-tab="materials">完整档案 →</button>
          </div>
          <p class="rwb-f9-intro">${escapeHtml(model.intro || '暂无公司简介，可点击「完整档案」或刷新获取。')}</p>
          ${opsPreviewHtml}
          <div class="rwb-f9-ai-block">
            <div class="rwb-f9-ai-head"><span>AI 专题深研</span></div>
            <div class="rwb-f9-ai-grid" aria-label="AI 投研速览入口">${aiHtml}</div>
          </div>
        </section>
        <section class="rwb-f9-sec">
          <div class="rwb-f9-sec-head">
            <div class="rwb-f9-feed-tabs" role="tablist" aria-label="速览动态切换">
              <button type="button" class="rwb-f9-feed-tab${feedTab === 'news' ? ' is-active' : ''}" data-f9-feed="news">最新资讯</button>
              <span class="rwb-f9-sep" aria-hidden="true">·</span>
              <button type="button" class="rwb-f9-feed-tab${feedTab === 'announcements' ? ' is-active' : ''}" data-f9-feed="announcements">重要公告</button>
            </div>
            ${feedAvailable ? `<button type="button" class="rwb-f9-link" data-f9-tab="${feedTab === 'announcements' ? 'announcements' : 'news'}">更多 →</button>` : ''}
          </div>
          <div class="rwb-f9-feed-list">${feedHtml}</div>
        </section>
      </div>
      <div class="rwb-f9-right">
        <section class="rwb-f9-sec">
          <div class="rwb-f9-sec-head">
            <h3>关键统计</h3>
            ${model.latestFinPeriod ? `<span class="rwb-f9-sec-meta">${escapeHtml(model.latestFinPeriod)}</span>` : ''}
          </div>
          <div class="rwb-f9-kv-grid" data-f9-kv-grid="1">${statsHtml}</div>
        </section>
        <section class="rwb-f9-sec">
          <div class="rwb-f9-sec-head">
            <h3>营收与净利趋势</h3>
            <button type="button" class="rwb-f9-link" data-f9-tab="financials">财务明细 →</button>
          </div>
          ${barsHtml}
          ${profileHtml}
        </section>
      </div>
    </div>
  `;
}

function renderSubTable(columns, rows, emptyText) {
  if (!rows.length) return `<div class="rwb-f9-empty">${escapeHtml(emptyText)}</div>`;
  const thead = columns
    .map((c) => `<th scope="col"${c.align === 'right' ? ' class="is-num"' : ''}>${escapeHtml(c.label)}</th>`)
    .join('');
  const tbody = rows
    .map(
      (r) =>
        `<tr>${columns
          .map((c) => `<td${c.align === 'right' ? ' class="is-num"' : ''}>${escapeHtml(r[c.key] ?? '--')}</td>`)
          .join('')}</tr>`,
    )
    .join('');
  return `<div class="rwb-f9-table-wrap"><table class="rwb-f9-table"><thead><tr>${thead}</tr></thead><tbody>${tbody}</tbody></table></div>`;
}

function renderSubItems(items, emptyText) {
  if (!items.length) return `<div class="rwb-f9-empty">${escapeHtml(emptyText)}</div>`;
  return `<div class="rwb-f9-article-list">${items
    .map((item) => {
      const titleNode = item.href
        ? `<a href="${escapeHtml(item.href)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.title)}</a>`
        : `<strong>${escapeHtml(item.title)}</strong>`;
      return `<article class="rwb-f9-article"><div class="rwb-f9-article-head">${titleNode}${item.meta ? `<span>${escapeHtml(item.meta)}</span>` : ''}</div>${item.summary ? `<p>${escapeHtml(item.summary)}</p>` : ''}</article>`;
    })
    .join('')}</div>`;
}

const FIN_PERIOD_FILTERS = Object.freeze([
  { id: 'all', label: '全部', suffix: '' },
  { id: 'fy', label: '年报', suffix: '-12-31' },
  { id: 'q3', label: '三季报', suffix: '-09-30' },
  { id: 'h1', label: '中报', suffix: '-06-30' },
  { id: 'q1', label: '一季报', suffix: '-03-31' },
]);

function filterFinancialRows(rawRows = [], periodFilter = 'all') {
  const suffix = FIN_PERIOD_FILTERS.find((f) => f.id === periodFilter)?.suffix || '';
  const list = Array.isArray(rawRows) ? rawRows : [];
  if (!suffix) return list;
  return list.filter((r) => String(r?.REPORTDATE || r?.report_date || '').slice(0, 10).endsWith(suffix));
}

function readF9Palette(win, host) {
  const fallback = { text: '#d1d5db', muted: '#9ca3af', line: 'rgba(148,163,184,0.18)', surface: '#18141a', accent: '#f472b6', up: '#ff4d4f', down: '#00c896', cyan: '#22d3ee' };
  try {
    const styles = win?.getComputedStyle?.(host || win?.document?.documentElement);
    if (!styles) return fallback;
    const pick = (k, fb) => styles.getPropertyValue(k).trim() || fb;
    return {
      text: pick('--text', fallback.text),
      muted: pick('--muted', fallback.muted),
      line: pick('--line', fallback.line),
      surface: pick('--surface', fallback.surface),
      accent: pick('--accent', fallback.accent),
      up: pick('--market-up', pick('--color-up', pick('--danger', fallback.up))),
      down: pick('--market-down', pick('--color-down', pick('--green', fallback.down))),
      cyan: fallback.cyan,
    };
  } catch {
    return fallback;
  }
}

export function buildF9MarginChartOption(rawRows = [], palette = {}) {
  const p = { text: '#d1d5db', muted: '#9ca3af', line: 'rgba(148,163,184,0.18)', surface: '#18141a', up: '#ff4d4f', down: '#00c896', ...palette };
  const sorted = [...(Array.isArray(rawRows) ? rawRows : [])]
    .filter((r) => r && r.date)
    .sort((a, b) => String(a.date).localeCompare(String(b.date)));
  const dates = sorted.map((r) => String(r.date).slice(0, 10));
  const balances = sorted.map((r) => toNum(r.financing_balance));
  const hasLendingBal = sorted.some((r) => toNum(r.securities_lending_balance) !== null);
  const lendings = sorted.map((r) => (hasLendingBal ? toNum(r.securities_lending_balance) : toNum(r.securities_lending_volume)));
  const maxBal = Math.max(0, ...balances.filter((v) => v !== null));
  const useYi = maxBal >= 1e8;
  const balDiv = useYi ? 1e8 : 1e4;
  const balUnit = useYi ? '亿元' : '万元';
  const lendDiv = 1e4;
  const lendUnit = hasLendingBal ? '万元' : '万股';
  const lendName = hasLendingBal ? '融券余额' : '融券余量';

  return {
    backgroundColor: 'transparent',
    animation: false,
    grid: { left: 58, right: 64, top: 14, bottom: 26 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: p.surface,
      borderColor: p.line,
      textStyle: { color: p.text, fontSize: 12 },
      formatter: (params) => {
        const idx = params?.[0]?.dataIndex;
        const row = idx !== undefined ? sorted[idx] : null;
        if (!row) return '';
        const buy = toNum(row.financing_buy);
        const repay = toNum(row.financing_repay);
        const net = buy !== null && repay !== null ? buy - repay : null;
        return [
          `<strong>${escapeHtml(String(row.date).slice(0, 10))}</strong>`,
          `<span style="color:${p.up}">●</span> 融资余额：${escapeHtml(fmtAmount(row.financing_balance))}`,
          net !== null ? `融资净买入：${escapeHtml(fmtAmount(net, true))}` : '',
          `<span style="color:${p.down}">●</span> ${lendName}：${escapeHtml(hasLendingBal ? fmtAmount(row.securities_lending_balance) : fmtShares(row.securities_lending_volume))}`,
        ].filter(Boolean).join('<br>');
      },
    },
    xAxis: {
      type: 'category',
      data: dates,
      boundaryGap: false,
      axisLine: { lineStyle: { color: p.line } },
      axisTick: { show: false },
      axisLabel: { color: p.muted, fontSize: 11, hideOverlap: true },
    },
    yAxis: [
      {
        type: 'value',
        name: lendUnit,
        nameTextStyle: { color: p.muted, fontSize: 10, padding: [0, 0, 0, 6] },
        position: 'left',
        scale: true,
        splitNumber: 3,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: p.muted, fontSize: 11, formatter: (v) => Number(v).toFixed(Math.abs(v) >= 100 ? 0 : 1) },
        splitLine: { lineStyle: { color: p.line } },
      },
      {
        type: 'value',
        name: balUnit,
        nameTextStyle: { color: p.muted, fontSize: 10, padding: [0, 6, 0, 0] },
        position: 'right',
        scale: true,
        splitNumber: 3,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: p.muted, fontSize: 11, formatter: (v) => Number(v).toFixed(useYi ? 2 : 0) },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: `${lendName}(左轴)`,
        type: 'line',
        yAxisIndex: 0,
        showSymbol: false,
        smooth: false,
        lineStyle: { width: 1.6, color: p.down },
        itemStyle: { color: p.down },
        data: lendings.map((v) => (v !== null ? Number((v / lendDiv).toFixed(3)) : null)),
      },
      {
        name: '融资余额(右轴)',
        type: 'line',
        yAxisIndex: 1,
        showSymbol: false,
        smooth: false,
        lineStyle: { width: 1.8, color: p.up },
        itemStyle: { color: p.up },
        data: balances.map((v) => (v !== null ? Number((v / balDiv).toFixed(4)) : null)),
      },
    ],
  };
}

export function buildF9FinancialsChartOption(rawRows = [], palette = {}, periodFilter = 'all') {
  const p = { text: '#d1d5db', muted: '#9ca3af', line: 'rgba(148,163,184,0.18)', surface: '#18141a', accent: '#f472b6', up: '#ff4d4f', cyan: '#22d3ee', ...palette };
  const filtered = filterFinancialRows(rawRows, periodFilter).slice(0, 20);
  const sorted = [...filtered].reverse();
  const currencies = new Set(sorted.map(row => reportCurrency(row)));
  const currency = reportCurrency(sorted[0]);
  const labels = sorted.map((r) => (currency ? fmtDate : shortPeriodLabel)(r?.REPORTDATE || r?.report_date));
  const revs = sorted.map((r) => toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue));
  const nps = sorted.map((r) => toNum(r?.PARENT_NETPROFIT ?? r?.net_profit));
  const roes = sorted.map((r) => toNum(r?.WEIGHTAVG_ROE ?? r?.roe));
  const maxMoney = Math.max(0, ...revs.map((v) => Math.abs(v || 0)), ...nps.map((v) => Math.abs(v || 0)));
  const useYi = maxMoney >= 1e8;
  const div = useYi ? 1e8 : 1e4;
  const unit = currencies.size > 1 ? '币种不一致' : `${useYi ? '亿' : '万'}${currency || '元'}`;
  const moneyData = values => values.map(value => currencies.size === 1 && value !== null ? Number((value / div).toFixed(2)) : null);

  return {
    backgroundColor: 'transparent',
    animation: false,
    grid: { left: 54, right: 48, top: 24, bottom: 26 },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: p.surface,
      borderColor: p.line,
      textStyle: { color: p.text, fontSize: 12 },
      formatter: (params) => {
        const idx = params?.[0]?.dataIndex;
        const row = idx !== undefined ? sorted[idx] : null;
        if (!row) return '';
        const rev = toNum(row?.TOTAL_OPERATE_INCOME ?? row?.revenue);
        const np = toNum(row?.PARENT_NETPROFIT ?? row?.net_profit);
        const roe = toNum(row?.WEIGHTAVG_ROE ?? row?.roe);
        const margin = rev && np !== null ? `${((np / rev) * 100).toFixed(2)}%` : '--';
        return [
          `<strong>${escapeHtml([fmtDate(row?.REPORTDATE || row?.report_date), reportCurrency(row)].filter(Boolean).join(' · '))}</strong>`,
          `<span style="color:${p.accent}">■</span> 营业总收入：${escapeHtml(fmtAmount(rev))}`,
          `<span style="color:${p.up}">■</span> ${currency ? '净利润' : '归母净利润'}：${escapeHtml(fmtAmount(np))}`,
          `净利率：${margin}`,
          `<span style="color:${p.cyan}">●</span> ${currency ? 'ROE' : '加权 ROE'}：${escapeHtml(fmtPct(roe))}`,
        ].join('<br>');
      },
    },
    xAxis: {
      type: 'category',
      data: labels,
      axisLine: { lineStyle: { color: p.line } },
      axisTick: { show: false },
      axisLabel: { color: p.muted, fontSize: 11, hideOverlap: true },
    },
    yAxis: [
      {
        type: 'value',
        name: unit,
        nameTextStyle: { color: p.muted, fontSize: 10 },
        position: 'left',
        splitNumber: 3,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: p.muted, fontSize: 11, formatter: (v) => Number(v).toFixed(Math.abs(v) >= 100 ? 0 : 1) },
        splitLine: { lineStyle: { color: p.line } },
      },
      {
        type: 'value',
        name: 'ROE%',
        nameTextStyle: { color: p.muted, fontSize: 10 },
        position: 'right',
        splitNumber: 3,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: p.muted, fontSize: 11, formatter: (v) => `${Number(v).toFixed(0)}%` },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: '营业总收入',
        type: 'bar',
        yAxisIndex: 0,
        barMaxWidth: 16,
        itemStyle: { color: p.accent, borderRadius: [2, 2, 0, 0] },
        data: moneyData(revs),
      },
      {
        name: currency ? '净利润' : '归母净利润',
        type: 'bar',
        yAxisIndex: 0,
        barMaxWidth: 16,
        itemStyle: { color: p.up, borderRadius: [2, 2, 0, 0] },
        data: moneyData(nps),
      },
      {
        name: currency ? 'ROE' : '加权 ROE',
        type: 'line',
        yAxisIndex: 1,
        smooth: false,
        symbol: 'circle',
        symbolSize: 5,
        lineStyle: { width: 1.8, color: p.cyan },
        itemStyle: { color: p.cyan },
        data: roes.map((v) => (v !== null ? Number(v.toFixed(2)) : null)),
      },
    ],
  };
}

export function renderF9SubTabMarkup(tabId, dh = {}, { finPeriod = 'all' } = {}) {
  const errors = dh?.errors || {};
  const loading = Boolean(dh?.loadingTopic === tabId);
  if (loading) {
    return '<div class="rwb-f9-sub"><div class="rwb-inline-skel-rows" role="status" aria-label="正在加载专题数据"><span class="rwb-skel-bar" style="width:42%"></span><span class="rwb-skel-bar" style="width:96%"></span><span class="rwb-skel-bar" style="width:88%"></span><span class="rwb-skel-bar" style="width:92%"></span><span class="rwb-skel-bar" style="width:76%"></span></div></div>';
  }

  if (tabId === 'financials') {
    const overseas = overseasMarket(dh.symbol);
    const fmtFinVal = (val) => {
      if (!overseas) return fmtAmount(val);
      const num = toNum(val);
      return num === null ? '--' : num.toLocaleString('zh-CN', { maximumSignificantDigits: 15 });
    };
    const filtered = filterFinancialRows(dh?.financials, overseas ? 'all' : finPeriod).slice(0, 20);
    const rows = filtered.map((r) => {
      const rev = toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue);
      const np = toNum(r?.PARENT_NETPROFIT ?? r?.net_profit);
      const npm = rev && np !== null ? `${((np / rev) * 100).toFixed(2)}%` : '--';
      return {
        reportDate: fmtDate(r?.REPORTDATE || r?.report_date),
        currency: reportCurrency(r, dh.financialsMeta) || '--',
        assets: fmtFinVal(r?.total_assets),
        liabilities: fmtFinVal(r?.total_liabilities),
        cashflow: fmtFinVal(r?.operating_cash_flow ?? r?.operating_cashflow),
        revenue: fmtFinVal(rev),
        netProfit: fmtFinVal(np),
        netMargin: npm,
        roe: fmtPct(r?.WEIGHTAVG_ROE ?? r?.roe),
      };
    });
    const filterHtml = overseas ? '' : `<div class="rwb-f9-pill-group" role="group" aria-label="财务报告期筛选">${FIN_PERIOD_FILTERS.map(
      (f) => `<button type="button" class="rwb-f9-pill-btn${finPeriod === f.id ? ' is-active' : ''}" data-f9-fin-period="${f.id}" aria-pressed="${finPeriod === f.id}">${f.label}</button>`,
    ).join('')}</div>`;
    const chartHtml = filtered.length
      ? `<div class="rwb-f9-chart-legend"><span><i class="is-rev"></i>营业总收入(左轴)</span><span><i class="is-np"></i>${overseas ? '净利润' : '归母净利润'}(左轴)</span><span><i class="is-roe"></i>${overseas ? 'ROE' : '加权 ROE'}(右轴)</span></div><div class="rwb-f9-chart" data-f9-chart="financials" role="img" aria-label="核心财务指标趋势图"></div>`
      : '';
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>核心财务指标${overseas ? ' · 来源原值，金额单位待核' : ''}</h3>${filterHtml}</div>${chartHtml}${renderSubTable(
      [
        { key: 'reportDate', label: '报告期' },
        ...(overseas ? [{ key: 'currency', label: '财报币种' }] : []),
        { key: 'revenue', label: '营业总收入', align: 'right' },
        { key: 'netProfit', label: overseas ? '净利润' : '归母净利润', align: 'right' },
        { key: 'netMargin', label: '净利率', align: 'right' },
        { key: 'roe', label: overseas ? 'ROE' : '加权 ROE', align: 'right' },
        ...(overseas ? [
          { key: 'assets', label: '总资产', align: 'right' },
          { key: 'liabilities', label: '总负债', align: 'right' },
          { key: 'cashflow', label: '经营现金流', align: 'right' },
        ] : []),
      ],
      rows,
      errors.financials || '暂无财务指标数据',
    )}</section>`;
  }

  if (tabId === 'capital') {
    const rawMargin = Array.isArray(dh?.margin) ? dh.margin : [];
    const marginRows = [...rawMargin]
      .reverse()
      .slice(0, 60)
      .map((r) => {
        const buy = toNum(r?.financing_buy);
        const repay = toNum(r?.financing_repay);
        const net = buy !== null && repay !== null ? buy - repay : null;
        return {
          date: fmtDate(r?.date),
          balance: fmtAmount(r?.financing_balance),
          net: net !== null ? fmtAmount(net, true) : '--',
          buy: fmtAmount(buy),
          repay: fmtAmount(repay),
          lending: fmtShares(r?.securities_lending_volume),
        };
      });
    const loadingMoreMargin = Boolean(dh?.marginLoadingMore);
    const canLoadMoreMargin = rawMargin.length > 0 && (dh?.marginDaysLoaded || 58) < 365;
    const moreMarginBtn = canLoadMoreMargin
      ? `<button type="button" class="rwb-f9-more-btn" data-f9-more="margin"${loadingMoreMargin ? ' disabled' : ''}>${loadingMoreMargin ? '正在加载更早两融…' : '加载更早 60 日'}</button>`
      : '';
    const marginChartHtml = rawMargin.length
      ? `<div class="rwb-f9-chart-legend"><span><i class="is-lend"></i>融券余量(左轴)</span><span><i class="is-fin"></i>融资余额(右轴)</span><span class="rwb-f9-sec-meta">共 ${rawMargin.length} 个交易日</span></div><div class="rwb-f9-chart" data-f9-chart="margin" role="img" aria-label="融资融券趋势图"></div>`
      : '';
    const flowRows = (Array.isArray(dh?.fundFlow) ? dh.fundFlow : []).slice(0, 20);
    const flowKeys = flowRows.length ? Object.keys(flowRows[0]).filter((k) => k !== 'asset').slice(0, 6) : [];
    const flowLabels = {
      date: '交易日',
      main_force_inflow: '主力净流入',
      main_net_inflow: '主力净流入',
      super_large_inflow: '超大单净流入',
      large_inflow: '大单净流入',
      medium_inflow: '中单净流入',
      small_inflow: '小单净流入',
    };
    const flowTable = flowKeys.length
      ? renderSubTable(
          flowKeys.map((k) => ({ key: k, label: flowLabels[k] || k, align: k === 'date' ? undefined : 'right' })),
          flowRows.map((r) =>
            Object.fromEntries(
              flowKeys.map((k) => [
                k,
                k === 'date' ? fmtDate(r?.[k]) : toNum(r?.[k]) !== null ? fmtAmount(r?.[k], true) : String(r?.[k] ?? '--'),
              ]),
            ),
          ),
          '',
        )
      : `<div class="rwb-f9-empty">${escapeHtml(errors.fundFlow || '上游主力资金流向暂不可用')}</div>`;
    const billboardRows = (Array.isArray(dh?.billboard) ? dh.billboard : []).slice(0, 20).map((r) => ({
      date: fmtDate(r?.TRADE_DATE || r?.trade_date || r?.date),
      chg: toNum(r?.CHANGE_RATE ?? r?.change_pct) !== null ? fmtSigned(toNum(r?.CHANGE_RATE ?? r?.change_pct), '%') : '--',
      net: toNum(r?.BILLBOARD_NET_AMT ?? r?.net_amt) !== null ? fmtAmount(toNum(r?.BILLBOARD_NET_AMT ?? r?.net_amt), true) : '--',
      reason: String(r?.EXPLANATION || r?.reason || '--'),
      freeMv: toNum(r?.FREE_MARKET_CAP) !== null ? fmtAmount(toNum(r?.FREE_MARKET_CAP)) : '--',
    }));
    const billboardSection = `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>历史龙虎榜异动${billboardRows.length ? ` <span class="rwb-f9-sec-meta">近 ${billboardRows.length} 次上榜 · 东财</span>` : ''}</h3></div>${renderSubTable(
      [
        { key: 'date', label: '上榜日期' },
        { key: 'chg', label: '当日涨跌幅', align: 'right' },
        { key: 'net', label: '龙虎榜净买额', align: 'right' },
        { key: 'freeMv', label: '流通市值', align: 'right' },
        { key: 'reason', label: '上榜原因' },
      ],
      billboardRows,
      errors.billboard || '近期无龙虎榜上榜记录',
    )}</section>`;
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>融资融券走势与明细</h3>${moreMarginBtn}</div>${marginChartHtml}${renderSubTable(
      [
        { key: 'date', label: '交易日' },
        { key: 'balance', label: '融资余额', align: 'right' },
        { key: 'net', label: '融资净买入', align: 'right' },
        { key: 'buy', label: '当日融资买入', align: 'right' },
        { key: 'repay', label: '融资偿还', align: 'right' },
        { key: 'lending', label: '融券余量', align: 'right' },
      ],
      marginRows,
      errors.margin || '暂无融资融券数据',
    )}</section>${billboardSection}<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>主力资金流向</h3></div>${flowTable}</section>`;
  }

  if (tabId === 'holders') {
    const details = (Array.isArray(dh?.holdersDetails) ? dh.holdersDetails : []).slice(0, 20).map((r, i) => ({
      rank: String(r?.rank ?? i + 1),
      name: String(r?.shareholder_name || '--'),
      ratio: fmtPct(r?.share_ratio),
      qty: fmtShares(r?.holding_quantity),
      chg: r?.change_ratio != null ? fmtSigned(r.change_ratio, '%') : '--',
      cat: String(r?.holder_category || (r?.is_state_owned ? '国有法人' : '--')),
    }));
    const reportPeriod = dh?.holdersDetails?.[0]?.report_period || dh?.holdersSummary?.report_period || '';
    const retryBtn = !details.length
      ? '<button type="button" class="rwb-f9-more-btn" data-f9-reload="holders">重新获取</button>'
      : '';
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>前十大股东明细${reportPeriod ? ` <span class="rwb-f9-sec-meta">${escapeHtml(String(reportPeriod).slice(0, 10))}</span>` : ''}</h3>${retryBtn}</div>${renderSubTable(
      [
        { key: 'rank', label: '排名' },
        { key: 'name', label: '股东名称' },
        { key: 'ratio', label: '持股比例', align: 'right' },
        { key: 'qty', label: '持股数量', align: 'right' },
        { key: 'chg', label: '较上期变动', align: 'right' },
        { key: 'cat', label: '性质' },
      ],
      details,
      errors.holdersDetails || '暂无十大股东明细',
    )}</section>`;
  }

  if (tabId === 'news') {
    const items = (Array.isArray(dh?.news) ? dh.news : []).slice(0, 50).map((r) => ({
      title: String(r?.title || '个股资讯'),
      meta: [r?.publisher || r?.source, fmtDate(r?.published_at)].filter((x) => x && x !== '--').join(' · '),
      summary: String(r?.summary || ''),
      href: safeHref(r?.url || r?.href || r?.source_url),
    }));
    const foot = items.length
      ? `<div class="rwb-f9-list-foot">已展示上游关联资讯快照全部 ${items.length} 条（当前数据源单股上限）</div>`
      : '';
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>个股相关资讯</h3><button type="button" class="rwb-f9-more-btn" data-f9-reload="news">刷新资讯</button></div>${renderSubItems(
      items,
      errors.news || '暂无相关个股资讯',
    )}${foot}</section>`;
  }

  if (tabId === 'announcements') {
    const rawAnn = Array.isArray(dh?.announcements) ? dh.announcements : [];
    const items = rawAnn.map((r) => ({
      title: String(r?.title || '公司公告'),
      meta: [r?.publisher, fmtDate(r?.document_date || r?.notice_date || r?.published_at)].filter((x) => x && x !== '--').join(' · '),
      summary: String(r?.summary || ''),
      href: safeHref(r?.url || r?.href),
    }));
    const loadingMore = Boolean(dh?.announcementsLoadingMore);
    const hasMore = Boolean(dh?.announcementsHasMore);
    const moreBar = items.length
      ? `<div class="rwb-f9-list-foot">${
          hasMore
            ? `<button type="button" class="rwb-f9-more-btn" data-f9-more="announcements"${loadingMore ? ' disabled' : ''}>${loadingMore ? '正在加载更多公告…' : `已加载 ${items.length} 条 · 加载更多公告`}</button>`
            : `已加载全部 ${items.length} 条可用公告`
        }</div>`
      : '';
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>交易所公司公告</h3><span class="rwb-f9-sec-meta">共 ${items.length} 条</span></div>${renderSubItems(
      items,
      errors.announcements || '暂无公司公告',
    )}${moreBar}</section>`;
  }

  if (tabId === 'holdings') {
    const raw = Array.isArray(dh?.fundHoldings) ? dh.fundHoldings : [];
    const byPeriod = new Map();
    for (const row of raw) {
      const p = String(row?.report_period || '最新报告期');
      if (!byPeriod.has(p)) byPeriod.set(p, []);
      byPeriod.get(p).push(row);
    }
    const periods = [...byPeriod.keys()].slice(0, 2);
    if (!periods.length) {
      return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>基金季度重仓股明细</h3><button type="button" class="rwb-f9-more-btn" data-f9-reload="holdings">重新获取</button></div><div class="rwb-f9-empty">${escapeHtml(errors.fundHoldings || '暂无公开重仓股数据')}</div></section>`;
    }
    return periods
      .map((period) => {
        const rows = (byPeriod.get(period) || []).slice(0, 20);
        const bodyRows = rows
          .map((r, idx) => {
            const code = pickHoldingField(r, ['股票代码', 'code']);
            const name = pickHoldingField(r, ['股票名称', 'name']) || '--';
            const weight = pickHoldingField(r, ['占净值比例', '占净值 比例', 'weight']) || '--';
            const shares = pickHoldingField(r, ['持股数 （万股）', '持股数（万股）', '持股数']) || '--';
            const mv = pickHoldingField(r, ['持仓市值 （万元）', '持仓市值 （万元人民币）', '持仓市值（万元）', '持仓市值']) || '--';
            const href = normalizeHoldingStockHref(code);
            const nameCell = href
              ? `<a class="rwb-f9-holding-link" href="${escapeHtml(href)}">${escapeHtml(name)}</a>`
              : escapeHtml(name);
            return `<tr><td>${idx + 1}</td><td>${escapeHtml(code || '--')}</td><td>${nameCell}</td><td class="is-num">${escapeHtml(weight)}</td><td class="is-num">${escapeHtml(shares)}</td><td class="is-num">${escapeHtml(mv)}</td></tr>`;
          })
          .join('');
        return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>季度股票重仓明细 <span class="rwb-f9-sec-meta">${escapeHtml(period)} · 点击股票名称直达看盘</span></h3></div><div class="rwb-f9-table-wrap"><table class="rwb-f9-table"><thead><tr><th>序号</th><th>股票代码</th><th>股票名称</th><th class="is-num">占净值比例</th><th class="is-num">持股数（万股）</th><th class="is-num">持仓市值（万元）</th></tr></thead><tbody>${bodyRows}</tbody></table></div></section>`;
      })
      .join('');
  }

  if (tabId === 'distributions') {
    const raw = Array.isArray(dh?.fundDistributions) ? dh.fundDistributions : [];
    const rows = raw.slice(0, 30).map((r) => ({
      year: String(r?.['年份'] || '--'),
      regDate: String(r?.['权益登记日'] || '--'),
      exDate: String(r?.['除息日'] || '--'),
      amount: String(r?.['每10份分红'] || r?.distribution || '--'),
      payDate: String(r?.['分红发放日'] || '--'),
    }));
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>历年分红记录 <span class="rwb-f9-sec-meta">共 ${rows.length} 次</span></h3></div>${renderSubTable(
      [
        { key: 'year', label: '年份' },
        { key: 'regDate', label: '权益登记日' },
        { key: 'exDate', label: '除息日' },
        { key: 'amount', label: '分红方案' },
        { key: 'payDate', label: '发放日' },
      ],
      rows,
      errors.fundDistributions || '暂无历年分红记录',
    )}</section>`;
  }

  if (tabId === 'materials') {
    const assetType = String(dh?.assetType || 'stock').toLowerCase();
    if (assetType === 'fund' || assetType === 'etf') {
      const fRows = (Array.isArray(dh?.fundProfile) ? dh.fundProfile : [])
        .map((r) => ({ label: String(r?.field || '').trim(), value: String(r?.value ?? r?.original_value ?? '').trim() }))
        .filter((r) => r.label && r.value);
      const kvHtml = fRows.length
        ? `<div class="rwb-f9-kv-grid is-materials">${fRows
            .map((r) => `<div class="rwb-f9-kv-row"><span class="rwb-f9-kv-k">${escapeHtml(r.label)}</span><strong class="rwb-f9-kv-v">${escapeHtml(r.value)}</strong></div>`)
            .join('')}</div>`
        : `<div class="rwb-f9-empty">${escapeHtml(errors.profile || '暂无基金档案')}</div>`;
      return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>基金完整档案</h3></div>${kvHtml}</section>`;
    }
    if (assetType === 'index' && overseasMarket(dh.symbol)) {
      const model = buildF9ViewModel(dh);
      const details = renderSubTable([{ key: 'label', label: '项目' }, { key: 'value', label: '资料' }], [
        { label: '指数代码', value: model.symbol }, { label: '指数名称', value: model.name }, ...model.profileRows,
      ], '暂无指数资料');
      const members = dh.indexMembers ?? dh.profile?.members;
      const items = (Array.isArray(members) ? members : []).map(row => {
        const code = String(row?.asset || row?.symbol || '').toUpperCase();
        const stock = /^(?:\d{5}\.HK|[A-Z][A-Z0-9.-]*\.US)$/.test(code);
        return {
          title: [code, row?.name].filter(Boolean).join(' ') || '--',
          href: stock ? assetHref(code, 'stock') : '',
          meta: [row?.date, row?.provider, row?.weight_pct != null && `权重 ${fmtPct(row.weight_pct)}`].filter(Boolean).join(' · '),
        };
      });
      return `<section class="rwb-f9-sub"><h3>指数资料</h3>${details}<h3>指数成分与权重</h3>${renderSubItems(items, errors.indexMembers || errors.profile || '暂无指数成分与权重资料')}</section>`;
    }
    if (assetType !== 'stock') {
      const q = dh?.quote || {};
      const b = assetType === 'index' && (dh?.profile?.directoryDetails || dh?.symbol?.endsWith('.HSID'))
        ? dh.profile?.directoryDetails || {}
        : dh?.bondInfo || dh?.profile || {};
      const rows = [
        { label: '标的代码', value: dh?.symbol || '--' },
        { label: '资产类别', value: ASSET_TYPE_BADGES[assetType] || assetType },
        q.name && { label: '标的简称', value: q.name },
        q.market && { label: '所属市场', value: q.market },
        q.currency && { label: '计价币种', value: q.currency },
        q.publisher && { label: '发布机构', value: q.publisher },
        dh?.klineMeta?.provider && { label: '行情来源', value: dh.klineMeta.provider },
        dh?.klineRows?.length && { label: '历史覆盖', value: `${dh.klineRows[0].date} ~ ${dh.klineRows.at(-1).date}（${dh.klineRows.length} 条）` },
        ...Object.entries(b)
          .filter(([k, v]) => v != null && String(v).trim() && !['SECURITY_NAME_ABBR'].includes(k))
          .slice(0, 12)
          .map(([k, v]) => ({ label: k === 'official_code' ? '官方代码' : k === 'TRADE_MARKET' ? '所属市场' : k, value: String(v) })),
      ].filter(Boolean);
      const kvHtml = rows.length
        ? `<div class="rwb-f9-kv-grid is-materials">${rows
            .map((r) => `<div class="rwb-f9-kv-row"><span class="rwb-f9-kv-k">${escapeHtml(r.label)}</span><strong class="rwb-f9-kv-v">${escapeHtml(r.value)}</strong></div>`)
            .join('')}</div>`
        : `<div class="rwb-f9-empty">${escapeHtml(errors.profile || errors.kline || '暂无品种档案')}</div>`;
      return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>品种基础档案</h3></div>${kvHtml}</section>`;
    }
    const p = dh?.profile || {};
    if (overseasMarket(dh.symbol)) {
      const model = buildF9ViewModel(dh);
      const rows = [{ label: '证券代码', value: model.symbol }, { label: '名称', value: model.name }, ...model.profileRows];
      return `<section class="rwb-f9-sub"><h3>公司档案</h3>${renderSubTable([{ key: 'label', label: '项目' }, { key: 'value', label: '资料' }], rows, '')}<p class="rwb-f9-intro">${escapeHtml(model.intro || errors.profile || '暂无公司介绍')}</p></section>`;
    }
    const rows = [
      p.ORG_NAME && { label: '公司全称', value: p.ORG_NAME },
      (p.SECUCODE || dh?.symbol) && { label: '证券代码', value: p.SECUCODE || dh.symbol },
      p.TRADE_MARKET && { label: '上市板块', value: p.TRADE_MARKET },
      p.EM2016 && { label: '东财行业', value: p.EM2016 },
      p.INDUSTRYCSRC1 && { label: '证监会行业', value: p.INDUSTRYCSRC1 },
      p.CHAIRMAN && { label: '董事长', value: p.CHAIRMAN },
      p.PRESIDENT && { label: '总经理', value: p.PRESIDENT },
      p.SECRETARY && { label: '董事会秘书', value: p.SECRETARY },
      p.EMP_NUM != null && { label: '员工人数', value: `${Number(p.EMP_NUM).toLocaleString('zh-CN')}人` },
      p.REG_CAPITAL != null && { label: '注册资本', value: fmtAmount(Number(p.REG_CAPITAL) * 1e4) },
      p.ORG_WEB && { label: '公司官网', value: p.ORG_WEB },
      p.ADDRESS && { label: '办公地址', value: p.ADDRESS },
    ].filter(Boolean);
    const kvHtml = rows.length
      ? `<div class="rwb-f9-kv-grid is-materials">${rows
          .map((r) => `<div class="rwb-f9-kv-row"><span class="rwb-f9-kv-k">${escapeHtml(r.label)}</span><strong class="rwb-f9-kv-v">${escapeHtml(r.value)}</strong></div>`)
          .join('')}</div>`
      : `<div class="rwb-f9-empty">${escapeHtml(errors.profile || '暂无公司档案')}</div>`;
    const introHtml = p.ORG_PROFILE
      ? `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>主营与公司介绍</h3></div><p class="rwb-f9-intro">${escapeHtml(p.ORG_PROFILE)}</p></section>`
      : '';
    const rawOps = Array.isArray(dh?.operations) ? dh.operations : [];
    const opsHtml = rawOps.length
      ? `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>经营要点与核心竞争力 <span class="rwb-f9-sec-meta">东财 F10 · 共 ${rawOps.length} 项</span></h3></div><div class="rwb-f9-ops-list">${rawOps
          .map((op) => {
            const cat = String(op?.KEY_CLASSIF || '经营要点').trim();
            const kw = String(op?.KEYWORD || '').trim();
            const isPoint = String(op?.IS_POINT || '0') === '1';
            const content = String(op?.MAINPOINT_CONTENT || '').trim();
            return `<article class="rwb-f9-ops-card${isPoint ? ' is-key' : ''}"><header class="rwb-f9-ops-head"><span class="rwb-f9-ops-cat">${escapeHtml(cat)}</span>${kw && kw !== cat ? `<strong class="rwb-f9-ops-kw">${escapeHtml(kw)}</strong>` : ''}${isPoint ? '<span class="rwb-f9-ops-flag">核心亮点</span>' : ''}</header><p class="rwb-f9-ops-body">${escapeHtml(content)}</p></article>`;
          })
          .join('')}</div></section>`
      : '';
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>公司完整档案</h3></div>${kvHtml}</section>${introHtml}${opsHtml}`;
  }

  if (tabId === 'research') {
    const exp = dh?.consensusExpect && typeof dh.consensusExpect === 'object' ? dh.consensusExpect : null;
    const quiet = Boolean(dh?.consensusQuietHours);
    const livePx = toNum(dh?.quote?.close ?? dh?.quote?.price ?? dh?.klineRows?.at(-1)?.close ?? exp?.price);
    const ratingCodeMap = { 1: '买入', 2: '增持', 3: '中性', 4: '减持', 5: '卖出' };
    let consensusHtml = '';
    if (exp) {
      const epsMap = exp.eps_consensus && typeof exp.eps_consensus === 'object' ? exp.eps_consensus : {};
      const profMap = exp.profit_consensus && typeof exp.profit_consensus === 'object' ? exp.profit_consensus : {};
      const years = [...new Set([...Object.keys(epsMap), ...Object.keys(profMap)])]
        .filter((y) => /^\d{4}$/.test(y))
        .sort()
        .slice(-4);
      const curYear = new Date().getFullYear();
      const targetPx = toNum(exp.target_price);
      const upside = toNum(exp.target_upside_pct);
      const rCode = toNum(exp.rating_code);
      const rScore = toNum(exp.rating_score);
      const fmtConsProfit = (v) => {
        const n = toNum(v);
        if (n === null) return '--';
        return Math.abs(n) < 1e5 ? `${Math.abs(n) >= 100 ? n.toFixed(1) : n.toFixed(2)}亿` : fmtAmount(n);
      };
      const kpis = [
        { k: '一致目标价', v: targetPx !== null ? targetPx.toFixed(2) : '--' },
        {
          k: '目标空间',
          v: upside !== null ? `${upside > 0 ? '+' : ''}${upside.toFixed(2)}%` : '--',
          tone: upside !== null ? (upside > 0 ? 'up' : upside < 0 ? 'down' : 'flat') : 'flat',
        },
        {
          k: '综合评级',
          v: (rCode !== null && ratingCodeMap[rCode]) || (rScore !== null ? `${rScore.toFixed(2)}分` : '--'),
        },
        { k: '统计日期', v: String(exp.calc_date || '--').slice(0, 10) },
      ];
      const kpiHtml = `<div class="rwb-f9-cons-kpis">${kpis
        .map(
          (item) =>
            `<div class="rwb-f9-cons-kpi"><span class="rwb-f9-kv-k">${escapeHtml(item.k)}</span><strong class="rwb-f9-kv-v${item.tone && item.tone !== 'flat' ? ` tone-${item.tone}` : ''}">${escapeHtml(item.v)}</strong></div>`,
        )
        .join('')}</div>`;
      const forecastRows = years.map((y) => {
        const eps = toNum(epsMap[y]);
        const pe = livePx !== null && eps !== null && eps > 0 ? `${(livePx / eps).toFixed(2)}x` : '--';
        return {
          year: Number(y) >= curYear ? `${y}E` : y,
          eps: eps !== null ? eps.toFixed(2) : '--',
          profit: fmtConsProfit(profMap[y]),
          pe,
        };
      });
      const tableHtml = forecastRows.length
        ? renderSubTable(
            [
              { key: 'year', label: '预测年度' },
              { key: 'eps', label: '一致预测 EPS（元）', num: true },
              { key: 'profit', label: '一致预测归母净利', num: true },
              { key: 'pe', label: '隐含预测 PE', num: true },
            ],
            forecastRows,
            '暂无分年度盈利预测',
          )
        : '';
      consensusHtml = `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>卖方一致预期与盈利预测 <span class="rwb-f9-sec-meta">知丘一致预期</span></h3></div>${kpiHtml}${tableHtml}</section>`;
    } else if (quiet) {
      consensusHtml = `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>卖方一致预期与机构调研 <span class="rwb-f9-sec-meta">知丘数据源</span></h3></div><div class="rwb-f9-cons-note">知丘数据源当前处于夜间静默时段（quiet_hours），白天交易与研究时段将自动同步一致预期、券商评级、机构调研纪要与互动易问答；下方机构研报已自动切换兜底源展示。</div></section>`;
    }

    const rawRatings = Array.isArray(dh?.consensusRating) ? dh.consensusRating : [];
    const ratingRows = rawRatings.slice(0, 12).map((r) => ({
      date: fmtDate(r?.published_at),
      org: String(r?.org || '--'),
      rating: String(r?.rating || '--'),
      target: toNum(r?.target_price) !== null ? Number(r.target_price).toFixed(2) : '--',
      title: String(r?.title || '--'),
    }));
    const ratingHtml = ratingRows.length
      ? `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>券商评级与目标价 <span class="rwb-f9-sec-meta">近 ${ratingRows.length} 条</span></h3></div>${renderSubTable(
          [
            { key: 'date', label: '日期' },
            { key: 'org', label: '机构' },
            { key: 'rating', label: '评级' },
            { key: 'target', label: '目标价', num: true },
            { key: 'title', label: '报告标题' },
          ],
          ratingRows,
          '暂无评级变动记录',
        )}</section>`
      : '';

    const rawRep = Array.isArray(dh?.research) ? dh.research : [];
    const items = rawRep.map((r) => ({
      title: String(r?.title || '机构研报'),
      meta: [r?.org_name || r?.institution || r?.publisher || r?.org, r?.rating, fmtDate(r?.published_at || r?.publish_date || r?.document_date)]
        .filter((x) => x && x !== '--')
        .join(' · '),
      summary: String(r?.summary || r?.abstract || ''),
      href: safeHref(r?.url || r?.href || r?.pdf_url),
    }));
    const daysLoaded = dh?.researchDaysLoaded || 60;
    const loadingMore = Boolean(dh?.researchLoadingMore);
    const canLoadMore = daysLoaded < 360;
    const moreBtn = canLoadMore
      ? `<button type="button" class="rwb-f9-more-btn" data-f9-more="research"${loadingMore ? ' disabled' : ''}>${loadingMore ? '正在加载更早研报…' : '加载更早 30 日研报'}</button>`
      : '';
    const footBar = `<div class="rwb-f9-list-foot">${
      canLoadMore
        ? `<button type="button" class="rwb-f9-more-btn" data-f9-more="research"${loadingMore ? ' disabled' : ''}>${loadingMore ? '正在加载更早研报…' : `已查近 ${daysLoaded} 日共 ${items.length} 篇 · 加载更早 30 日研报`}</button>`
        : `已查近 ${daysLoaded} 日全部 ${items.length} 篇研报`
    }</div>`;
    const reportsHtml = `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>机构研报汇总 <span class="rwb-f9-sec-meta">近 ${daysLoaded} 日 · 共 ${items.length} 篇</span></h3>${moreBtn}</div>${renderSubItems(
      items,
      errors.research || `近 ${daysLoaded} 日暂无机构研报记录`,
    )}${footBar}</section>`;

    const rawInvestor = Array.isArray(dh?.consensusInvestor) ? dh.consensusInvestor : [];
    const investorItems = rawInvestor.slice(0, 8).map((r) => ({
      title: String(r?.title || '机构调研纪要'),
      meta: [r?.org || r?.authors, fmtDate(r?.published_at)].filter((x) => x && x !== '--').join(' · '),
      summary: String(r?.summary || ''),
      href: safeHref(r?.url),
    }));
    const rawInteraction = Array.isArray(dh?.consensusInteraction) ? dh.consensusInteraction : [];
    const interItems = rawInteraction.slice(0, 8).map((r) => ({
      title: String(r?.title || '投资者互动问答'),
      meta: [r?.org, fmtDate(r?.published_at)].filter((x) => x && x !== '--').join(' · '),
      summary: String(r?.summary || ''),
      href: safeHref(r?.url),
    }));
    const engagementHtml =
      investorItems.length || interItems.length
        ? `<div class="rwb-f9-cons-split"><section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>机构调研纪要 <span class="rwb-f9-sec-meta">${investorItems.length} 条</span></h3></div>${renderSubItems(investorItems, '暂无机构调研纪要')}</section><section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>互动易问答 <span class="rwb-f9-sec-meta">${interItems.length} 条</span></h3></div>${renderSubItems(interItems, '暂无互动易问答')}</section></div>`
        : '';

    return `${consensusHtml}${ratingHtml}${reportsHtml}${engagementHtml}`;
  }

  if (tabId === 'resonance') {
    const res = computeSevenDimensionResonance(dh);
    const pillText = res.composite !== null
      ? `综合分 ${res.composite} · ${res.label}（已量化 ${res.scoredCount}/${res.totalCount} 维）`
      : `数据同步中 · 综合分 --`;
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><div class="rwb-f9-res-summary"><h3>七维共振量化评分</h3><span class="rwb-f9-res-pill tone-${res.tone}">${escapeHtml(pillText)}</span></div><button type="button" class="rwb-f9-deep-btn" data-f9-ai="resonance">AI 七维深研 ↗</button></div><div class="rwb-f9-res-grid">${renderResonanceCardsHtml(res)}</div></section>`;
  }

  if (tabId === 'pit') {
    return renderF9PitInsightsMarkup(dh?.pitInsights || null, {
      loading: Boolean(dh?.pitLoading),
      error: dh?.pitError || '',
      symbol: dh?.symbol || '',
    });
  }

  return '';
}

function fmtPitPct(val, { signed = false, digits = 1 } = {}) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return '—';
  const n = Number(val);
  const sign = signed && n > 0 ? '+' : '';
  return `${sign}${n.toFixed(digits)}%`;
}

function fmtPitNum(val, digits = 2) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return '—';
  return Number(val).toFixed(digits);
}

export function renderF9PitInsightsMarkup(pitData, { loading = false, error = '', symbol = '' } = {}) {
  if (loading && !pitData) {
    return '<div class="rwb-f9-sub"><div class="rwb-inline-skel-rows" role="status" aria-label="正在加载严格 PIT 实证诊断与波段归因"><span class="rwb-skel-bar" style="width:42%"></span><span class="rwb-skel-bar" style="width:94%"></span><span class="rwb-skel-bar" style="width:88%"></span><span class="rwb-skel-bar" style="width:92%"></span><span class="rwb-skel-bar" style="width:74%"></span></div></div>';
  }
  if (error && !pitData) {
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>严格 PIT 实证诊断与波段归因</h3><button type="button" class="rwb-f9-more-btn" data-f9-pit-reload="1">重试</button></div><p class="rwb-f9-pit-note" role="alert">${escapeHtml(error)}</p></section>`;
  }
  if (!pitData || pitData.available === false) {
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>严格 PIT 实证诊断与波段归因</h3><button type="button" class="rwb-f9-more-btn" data-f9-pit-reload="1">刷新</button></div><p class="rwb-f9-pit-note">未检测到本地外置盘 PIT 分析仓（可通过 RWB_PIT_LAKE_ROOT 指定路径后刷新查看）。</p></section>`;
  }
  if (pitData.found === false) {
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>严格 PIT 实证诊断 · ${escapeHtml(symbol || pitData.symbol || '')}</h3></div><p class="rwb-f9-pit-note">当前标的尚未完成全历史同步（可运行 sync_batch 扩容后自动呈现波段归因与形态概率）。</p></section>`;
  }

  const m = pitData.key_pit_metrics || {};
  const v = pitData.three_horizon_verdict || {};
  const plan = pitData.action_and_risk_plan || {};
  const ctx = pitData.market_context || {};
  const pats = Array.isArray(pitData.recent_patterns) ? pitData.recent_patterns : [];
  const trendWaves = Array.isArray(pitData.waves?.trend_waves) ? pitData.waves.trend_waves : [];
  const shortWaves = Array.isArray(pitData.waves?.short_impulse_waves) ? pitData.waves.short_impulse_waves : [];
  const valHist = Array.isArray(pitData.valuation_history) ? pitData.valuation_history.slice(-12).reverse() : [];
  const hldHist = Array.isArray(pitData.holder_history) ? pitData.holder_history.slice(0, 8) : [];

  const toneClass = pitData.headline_tone === 'success' ? 'is-up' : pitData.headline_tone === 'danger' ? 'is-down' : pitData.headline_tone === 'warning' ? 'is-warn' : 'is-neutral';
  const kpiItems = [
    ['获利筹码', fmtPitPct(m.chip_profit_pct)],
    ['上方套牢压制', fmtPitPct(m.chip_overhead_pressure_pct)],
    ['90% 筹码集中度', fmtPitPct(m.chip_conc90_pct)],
    ['近 30 日龙虎榜', m.recent_30d_lhb_hits !== undefined ? `${m.recent_30d_lhb_hits} 次` : '—'],
    ['PIT 净利同比', fmtPitPct(m.latest_pit_yoy_ni_pct, { signed: true })],
    ['PIT ROE', fmtPitPct(m.latest_pit_roe_pct)],
    ['PE-TTM / PB', `${fmtPitNum(m.pe_ttm, 1)} / ${fmtPitNum(m.pb_mrq, 2)}`],
    ['MA20 / MA60', `${fmtPitNum(m.ma20, 2)} / ${fmtPitNum(m.ma60, 2)}`],
  ];

  const patHtml = pats.length
    ? `<div class="rwb-f9-pit-chips">${pats.map((p) => {
        const cls = p.direction === 'warning' ? 'is-warn' : 'is-up';
        const tip = `${p.name} (${p.trade_date}) · 历史样本 ${p.sample_count} · 60日胜率 ${fmtPitPct(p.hist_60d_win_pct)} · 触及成功 ${fmtPitPct(p.barrier_success_pct)} / 失败 ${fmtPitPct(p.barrier_fail_pct)}`;
        return `<div class="rwb-f9-pit-pat ${cls}" data-tooltip="${escapeHtml(tip)}"><div class="rwb-f9-pit-pat-name">${escapeHtml(p.name)}</div><div class="rwb-f9-pit-pat-meta"><span class="is-num">60日胜率 ${escapeHtml(fmtPitPct(p.hist_60d_win_pct))}</span><span class="is-num">触及成功 ${escapeHtml(fmtPitPct(p.barrier_success_pct))}</span><span class="is-num">N=${escapeHtml(String(p.sample_count || 0))}</span></div></div>`;
      }).join('')}</div>`
    : '<p class="rwb-f9-pit-note">近 10 个交易日未触发高显著技术形态信号。</p>';

  const renderWaveRows = (waves) => waves.map((w) => {
    const retCls = (w.ret_total_pct ?? 0) > 0 ? 'tone-up' : (w.ret_total_pct ?? 0) < 0 ? 'tone-down' : '';
    const alphaCls = (w.ret_alpha_pct ?? 0) > 0 ? 'tone-up' : (w.ret_alpha_pct ?? 0) < 0 ? 'tone-down' : '';
    const driversText = Array.isArray(w.drivers) ? w.drivers.join(' · ') : '—';
    return `<tr><td>${escapeHtml(w.t_start)} → ${escapeHtml(w.t_end)}</td><td class="is-num">${escapeHtml(String(w.trading_days || '—'))}日</td><td class="is-num ${retCls}">${escapeHtml(fmtPitPct(w.ret_total_pct, { signed: true }))}</td><td class="is-num ${alphaCls}">${escapeHtml(fmtPitPct(w.ret_alpha_pct, { signed: true }))}</td><td>${escapeHtml(w.capital_type || '—')}</td><td class="rwb-f9-pit-driver" data-tooltip="${escapeHtml(driversText)}">${escapeHtml(driversText)}</td></tr>`;
  }).join('');

  const allWaves = [...trendWaves.slice(0, 8), ...shortWaves.slice(0, 6)];
  const wavesTableHtml = allWaves.length
    ? `<div class="rwb-f9-table-wrap"><table class="rwb-f9-table"><thead><tr><th>波段区间</th><th class="is-num">天数</th><th class="is-num">总涨跌</th><th class="is-num">剥离β超额</th><th>主导资金</th><th>严格 PIT 归因驱动</th></tr></thead><tbody>${renderWaveRows(allWaves)}</tbody></table></div>`
    : '<p class="rwb-f9-pit-note">当前标的暂无已切分的波段记录。</p>';

  const valTableHtml = valHist.length
    ? `<div class="rwb-f9-table-wrap"><table class="rwb-f9-table"><thead><tr><th>截面日期</th><th class="is-num">收盘价</th><th class="is-num">PE-TTM</th><th class="is-num">PB-MRQ</th><th class="is-num">PS-TTM</th></tr></thead><tbody>${valHist.map((row) => `<tr><td>${escapeHtml(row.trade_date)}</td><td class="is-num">${escapeHtml(fmtPitNum(row.close, 2))}</td><td class="is-num">${escapeHtml(fmtPitNum(row.pe_ttm, 1))}</td><td class="is-num">${escapeHtml(fmtPitNum(row.pb_mrq, 2))}</td><td class="is-num">${escapeHtml(fmtPitNum(row.ps_ttm, 2))}</td></tr>`).join('')}</tbody></table></div>`
    : '<p class="rwb-f9-pit-note">暂无历史估值序列。</p>';

  const hldTableHtml = hldHist.length
    ? `<div class="rwb-f9-table-wrap"><table class="rwb-f9-table"><thead><tr><th>统计截止日</th><th>公告日(PIT)</th><th class="is-num">股东户数</th><th class="is-num">较上期变动</th></tr></thead><tbody>${hldHist.map((row) => {
        const cCls = (row.holder_chg_pct ?? 0) < 0 ? 'tone-up' : (row.holder_chg_pct ?? 0) > 0 ? 'tone-down' : '';
        return `<tr><td>${escapeHtml(row.stat_date)}</td><td>${escapeHtml(row.available_at)}</td><td class="is-num">${escapeHtml(row.holder_count != null ? Number(row.holder_count).toLocaleString('zh-CN') : '—')}</td><td class="is-num ${cCls}">${escapeHtml(fmtPitPct(row.holder_chg_pct, { signed: true, digits: 2 }))}</td></tr>`;
      }).join('')}</tbody></table></div>`
    : '<p class="rwb-f9-pit-note">暂无股东户数历史序列。</p>';

  return `
    <section class="rwb-f9-sub">
      <div class="rwb-f9-sec-head">
        <div class="rwb-f9-pit-head-main">
          <h3>严格 PIT 实证诊断 <span class="rwb-f9-sec-meta">截至 ${escapeHtml(pitData.as_of_date || '—')} · 大盘 ${escapeHtml(ctx.regime || '—')} · 电风扇 ${escapeHtml(fmtPitNum(ctx.fan_rotation_speed, 1))}</span></h3>
          <span class="rwb-f9-pit-badge ${toneClass}">${escapeHtml(pitData.headline_status || '—')}</span>
        </div>
        <div class="rwb-f9-pit-actions">
          <button type="button" class="rwb-f9-more-btn" data-f9-pit-reload="1"${loading ? ' disabled aria-busy="true"' : ''}>${loading ? '刷新中…' : '刷新'}</button>
          <button type="button" class="rwb-f9-deep-btn" data-f9-ai="pit">AI 结合实证深研 ↗</button>
        </div>
      </div>
      <div class="rwb-f9-pit-horizons">
        <div class="rwb-f9-pit-card"><div class="rwb-f9-pit-k">短期（1–15日 · 量价情绪）</div><div class="rwb-f9-pit-v">${escapeHtml(v.short_term_1_15d || '—')}</div></div>
        <div class="rwb-f9-pit-card"><div class="rwb-f9-pit-k">中期（1–6月 · 趋势筹码）</div><div class="rwb-f9-pit-v">${escapeHtml(v.medium_term_1_6m || '—')}</div></div>
        <div class="rwb-f9-pit-card"><div class="rwb-f9-pit-k">长期（6月–2年 · 基本面估值）</div><div class="rwb-f9-pit-v">${escapeHtml(v.long_term_6m_2y || '—')}</div></div>
      </div>
      <div class="rwb-f9-pit-plan">
        <div><strong>操作与风控建议：</strong>${escapeHtml(plan.suggested_action || '—')}</div>
        <span class="rwb-f9-pit-cap">仓位建议：${escapeHtml(plan.position_cap || '—')}</span>
      </div>
      <div class="rwb-f9-pit-kpis">${kpiItems.map(([k, val]) => `<div class="rwb-f9-pit-kpi"><span>${escapeHtml(k)}</span><strong class="is-num">${escapeHtml(val)}</strong></div>`).join('')}</div>
    </section>
    <section class="rwb-f9-sub">
      <div class="rwb-f9-sec-head"><h3>近 10 日触发技术形态与全历史概率</h3></div>
      ${patHtml}
    </section>
    <section class="rwb-f9-sub">
      <div class="rwb-f9-sec-head"><h3>全历史双级别波段归因 <span class="rwb-f9-sec-meta">共 ${escapeHtml(String(pitData.waves?.total_waves || 0))} 段（展示近期主干与短线）</span></h3></div>
      ${wavesTableHtml}
    </section>
    <section class="rwb-f9-sub">
      <div class="rwb-f9-pit-split">
        <div><div class="rwb-f9-sec-head"><h3>历史 PIT 估值截面（PE / PB / PS）</h3></div>${valTableHtml}</div>
        <div><div class="rwb-f9-sec-head"><h3>股东户数 PIT 筹码集中轨迹</h3></div>${hldTableHtml}</div>
      </div>
      <p class="rwb-f9-pit-note">${escapeHtml(pitData.disclaimer || '')}</p>
    </section>
  `;
}

export function createAssetF9Controller({
  getSnapshot = () => null,
  getRoute = () => ({}),
  isAssetDetail = () => false,
  getMainEl = () => globalThis.document?.getElementById?.('main') || null,
  getWatchlists = () => [],
  onToggleWatchlist = async () => false,
  onCreateWatchlist = async () => false,
  onRefresh = async () => {},
  onLoadTopic = () => {},
  onLoadMore = async () => false,
  onCloseRestore = () => {},
  doc = globalThis.document,
  win = globalThis.window,
} = {}) {
  const BAR_HEIGHT = 38;
  let mode = 'f5';
  let activeTab = 'overview';
  let feedTab = 'news';
  let finPeriod = 'all';
  let starMenuOpen = false;
  let resonanceOpen = false;
  let starBusyId = '';
  let refreshing = false;
  let barEl = null;
  let layer = null;
  let tabsNavEl = null;
  let bodyEl = null;
  let resModalEl = null;
  let f9Chart = null;
  let resizeObserver = null;
  let disposed = false;
  let lastPrefetchSymbol = '';
  let lastBarHtml = '';
  let lastBarStructureKey = '';
  let lastResModalHtml = '';
  let lastResModalSymbol = '';
  let lastTabsHtml = '';
  let lastBodyHtml = '';
  let lastBodyViewKey = '';
  let lastOverviewStaticHtml = '';
  let lastOverviewStatsHtml = '';
  let lastLayerFallbackHtml = '';
  let lastChartKey = '';
  let pitCacheSymbol = '';
  let pitCacheData = null;
  let pitLoading = false;
  let pitError = '';
  let pitRequestSeq = 0;
  let pitAbortController = null;

  const cancelPitRequest = () => {
    pitRequestSeq += 1;
    if (pitAbortController) {
      try { pitAbortController.abort(); } catch { /* ignore */ }
      pitAbortController = null;
    }
    pitLoading = false;
  };

  const loadPitInsights = (symbol, { force = false } = {}) => {
    const sym = String(symbol || '').trim();
    if (!sym || typeof win?.fetch !== 'function') return;
    const changedSymbol = pitCacheSymbol !== sym;
    if (!force && !changedSymbol && (pitCacheData || pitLoading)) return;
    if (pitAbortController) {
      try { pitAbortController.abort(); } catch { /* ignore */ }
      pitAbortController = null;
    }
    pitCacheSymbol = sym;
    if (changedSymbol) pitCacheData = null;
    pitRequestSeq += 1;
    const seq = pitRequestSeq;
    const controller = typeof win?.AbortController === 'function'
      ? new win.AbortController()
      : typeof globalThis.AbortController === 'function'
        ? new globalThis.AbortController()
        : null;
    pitAbortController = controller;
    pitLoading = true;
    pitError = '';
    renderUI();
    void win
      .fetch(`/api/research/assets/pit-insights?asset=${encodeURIComponent(sym)}`, {
        headers: { Accept: 'application/json' },
        ...(controller ? { signal: controller.signal } : {}),
      })
      .then((resp) => (resp.ok ? resp.json() : Promise.reject(new Error(`HTTP ${resp.status}`))))
      .then((data) => {
        if (disposed || seq !== pitRequestSeq || pitCacheSymbol !== sym) return;
        pitCacheData = data;
        pitError = '';
      })
      .catch((err) => {
        if (disposed || seq !== pitRequestSeq || pitCacheSymbol !== sym) return;
        if (err?.name === 'AbortError') return;
        pitError = err?.message || 'PIT 实证接口暂不可用';
        safeLog('asset_f9_pit_load_failed', { symbol: sym, status: err?.name || 'failed' });
      })
      .finally(() => {
        if (disposed || seq !== pitRequestSeq) return;
        if (pitAbortController === controller) pitAbortController = null;
        pitLoading = false;
        renderUI();
      });
  };

  const resetLayerCache = () => {
    tabsNavEl = null;
    bodyEl = null;
    lastTabsHtml = '';
    lastBodyHtml = '';
    lastBodyViewKey = '';
    lastOverviewStaticHtml = '';
    lastOverviewStatsHtml = '';
    lastLayerFallbackHtml = '';
    lastChartKey = '';
  };

  const disposeF9Chart = () => {
    if (!f9Chart) return;
    try { f9Chart.dispose?.(); } catch { /* ignore */ }
    f9Chart = null;
    lastChartKey = '';
  };

  const computeChartDataSig = (kind, dh) => {
    if (kind === 'margin') {
      const rows = Array.isArray(dh?.margin) ? dh.margin : [];
      const first = rows[0] || {};
      const last = rows.at(-1) || {};
      return `m:${rows.length}:${first.date || first.TRADE_DATE || ''}:${last.date || last.TRADE_DATE || ''}:${last.rzye ?? last.financing_balance ?? ''}:${last.rqye ?? ''}`;
    }
    if (kind === 'financials') {
      const rows = Array.isArray(dh?.financials) ? dh.financials : [];
      const first = rows[0] || {};
      const last = rows.at(-1) || {};
      return `f:${finPeriod}:${rows.length}:${first.REPORTDATE || first.REPORT_DATE || first.date || ''}:${last.REPORTDATE || last.REPORT_DATE || last.date || ''}:${first.TOTAL_OPERATE_INCOME ?? first.TOTALOPERATEREVE ?? ''}:${first.PARENT_NETPROFIT ?? first.PARENTNETPROFIT ?? ''}`;
    }
    return '';
  };

  const mountF9Chart = (tabId, dh, { bodyReplaced = true } = {}) => {
    if (!layer || mode !== 'f9') {
      disposeF9Chart();
      return;
    }
    const echartsLib = win?.echarts || globalThis.echarts;
    if (!echartsLib?.init) {
      disposeF9Chart();
      return;
    }
    const target = layer.querySelector?.('[data-f9-chart]');
    if (!target) {
      disposeF9Chart();
      return;
    }
    const kind = target.getAttribute('data-f9-chart');
    const palette = readF9Palette(win, layer);
    const chartKey = `${dh?.symbol || ''}|${tabId}|${kind}|${computeChartDataSig(kind, dh)}|${JSON.stringify(palette)}`;
    if (!bodyReplaced && f9Chart && chartKey === lastChartKey) {
      return;
    }
    const option = kind === 'margin'
      ? buildF9MarginChartOption(dh?.margin, palette)
      : kind === 'financials'
        ? buildF9FinancialsChartOption(dh?.financials, palette, finPeriod)
        : null;
    if (!option) {
      disposeF9Chart();
      return;
    }
    if (!bodyReplaced && f9Chart) {
      try {
        f9Chart.setOption(option, true);
        lastChartKey = chartKey;
        return;
      } catch {
        // Fallback to clean re-init below
      }
    }
    disposeF9Chart();
    try {
      f9Chart = echartsLib.init(target, null, { devicePixelRatio: win?.devicePixelRatio || 1 });
      f9Chart.setOption(option, true);
      lastChartKey = chartKey;
    } catch (err) {
      disposeF9Chart();
      safeLog('asset_f9_chart_failed', { kind, status: err?.name || 'failed' });
    }
  };

  const setPinnedBodyClass = (on) => {
    doc?.body?.classList?.toggle?.('rwb-asset-pinned-on', Boolean(on));
    if (!on) {
      doc?.body?.classList?.remove?.('rwb-asset-bar-inline');
      doc?.documentElement?.style?.removeProperty?.('--rwb-asset-pinned-h');
    }
  };

  const setF9BodyClass = (on) => {
    doc?.body?.classList?.toggle?.('rwb-asset-f9-open', Boolean(on));
  };

  const syncBarPlacement = () => {
    if (!barEl) return false;
    const main = getMainEl?.();
    const page = mode !== 'f9' ? main?.querySelector?.('.asset-observation-page') : null;
    if (page && typeof page.prepend === 'function') {
      if (barEl.parentNode !== page || page.firstElementChild !== barEl) {
        page.prepend(barEl);
      }
      barEl.classList?.add?.('is-inline-flow');
      if (barEl.style) {
        barEl.style.top = '';
        barEl.style.left = '';
        barEl.style.width = '';
      }
      doc?.body?.classList?.add?.('rwb-asset-bar-inline');
      doc?.documentElement?.style?.removeProperty?.('--rwb-asset-pinned-h');
      return true;
    }
    if (doc?.body && barEl.parentNode !== doc.body) {
      doc.body.appendChild(barEl);
    }
    barEl.classList?.remove?.('is-inline-flow');
    doc?.body?.classList?.remove?.('rwb-asset-bar-inline');
    return false;
  };

  const positionElements = () => {
    const inlineFlow = syncBarPlacement();
    const main = getMainEl?.();
    if (!main || typeof main.getBoundingClientRect !== 'function') return;
    const rect = main.getBoundingClientRect();
    const top = Math.max(0, Math.round(rect.top));
    const left = Math.max(0, Math.round(rect.left));
    const width = Math.max(0, Math.round(rect.width));
    const height = Math.max(0, Math.round(rect.height));
    const barH = Math.round(barEl?.getBoundingClientRect?.().height || BAR_HEIGHT);
    if (!inlineFlow && barEl && !barEl.hidden) {
      barEl.style.top = `${top}px`;
      barEl.style.left = `${left}px`;
      barEl.style.width = `${width}px`;
      if (barH > 0) doc?.documentElement?.style?.setProperty?.('--rwb-asset-pinned-h', `${barH}px`);
    }
    if (layer && mode === 'f9') {
      layer.style.top = `${top + barH}px`;
      layer.style.left = `${left}px`;
      layer.style.width = `${width}px`;
      layer.style.height = `${Math.max(0, height - barH)}px`;
      try { f9Chart?.resize?.(); } catch { /* ignore */ }
    }
  };

  const ensureObserver = () => {
    if (typeof win?.ResizeObserver !== 'function') return;
    if (!resizeObserver) {
      resizeObserver = new win.ResizeObserver(positionElements);
      const main = getMainEl?.();
      if (main) resizeObserver.observe(main);
    }
    if (barEl) resizeObserver.observe(barEl);
  };

  const ensureBar = () => {
    if (barEl || !doc?.body || typeof doc.createElement !== 'function') return barEl;
    const existing = doc.getElementById('rwb-asset-pinned-bar');
    if (existing) existing.remove();
    barEl = doc.createElement('header');
    barEl.id = 'rwb-asset-pinned-bar';
    barEl.className = 'rwb-f9-topbar rwb-asset-pinned-bar';
    barEl.setAttribute('aria-label', '标的固定信息与视图切换栏');
    barEl.hidden = true;
    barEl.addEventListener('click', onControlClick);
    barEl.addEventListener('submit', onBarSubmit);
    doc.body.appendChild(barEl);
    ensureObserver();
    return barEl;
  };

  const ensureLayer = () => {
    if (layer || !doc?.body || typeof doc.createElement !== 'function') return layer;
    const existing = doc.getElementById('rwb-asset-f9-layer');
    if (existing) existing.remove();
    layer = doc.createElement('section');
    layer.id = 'rwb-asset-f9-layer';
    layer.className = 'rwb-f9-layer';
    layer.setAttribute('aria-label', 'F9 深度资料工作台');
    layer.hidden = true;
    layer.addEventListener('click', onControlClick);
    doc.body.appendChild(layer);
    ensureObserver();
    return layer;
  };

  const dispatchFinGPT = (prompt, statusMessage) => {
    try {
      win?.dispatchEvent?.(
        new CustomEvent('rwb:harness-open', {
          detail: { groupId: 'strategy', prompt, statusMessage },
        }),
      );
    } catch (err) {
      safeLog('asset_f9_handoff_failed', { status: err?.name || 'failed' });
    }
  };

  const safeLoadTopic = (topic, options) => {
    if (typeof onLoadTopic !== 'function') return;
    try {
      const pending = options ? onLoadTopic(topic, options) : onLoadTopic(topic);
      if (pending && typeof pending.catch === 'function') {
        pending.catch((err) => {
          safeLog('asset_f9_topic_load_failed', { topic, status: err?.code || err?.name || 'failed' });
        });
      }
    } catch (err) {
      safeLog('asset_f9_topic_load_failed', { topic, status: err?.code || err?.name || 'failed' });
    }
  };

  const triggerTabData = (tabId, dh) => {
    if (!dh?.symbol || tabId === 'resonance') return;
    const type = String(dh?.assetType || 'stock').toLowerCase();
    if (type === 'fund' || type === 'etf') {
      if (tabId === 'overview' && !dh.loadedTopics?.holdings) {
        safeLoadTopic('holdings');
        return;
      }
      if ((tabId === 'holdings' || tabId === 'distributions') && !dh.loadedTopics?.[tabId]) {
        safeLoadTopic(tabId);
      }
      return;
    }
    if (type !== 'stock') return;
    if (overseasMarket(dh.symbol)) {
      const topic = tabId === 'overview' ? 'financials' : tabId;
      if (topic === 'financials' && dh.financials?.length) return;
      if (tabsForAssetType(type, dh.symbol).some(t => t.id === topic) && !dh.loadedTopics?.[topic]) safeLoadTopic(topic);
      return;
    }
    if (tabId === 'overview') {
      if (lastPrefetchSymbol !== dh.symbol) {
        lastPrefetchSymbol = dh.symbol;
        if (!dh.loadedTopics?.news) safeLoadTopic('news');
        if (!dh.loadedTopics?.announcements) safeLoadTopic('announcements');
        if (!dh.loadedTopics?.holders) safeLoadTopic('holders');
      }
      return;
    }
    if (tabId === 'pit') {
      loadPitInsights(dh.symbol, { force: false });
      return;
    }
    if (!dh.loadedTopics?.[tabId]) {
      safeLoadTopic(tabId);
    }
  };

  const ensureResModal = () => {
    if (resModalEl || !doc?.body || typeof doc.createElement !== 'function') return resModalEl;
    const existing = doc.getElementById('rwb-asset-resonance-modal');
    if (existing) existing.remove();
    resModalEl = doc.createElement('div');
    resModalEl.id = 'rwb-asset-resonance-modal';
    resModalEl.className = 'rwb-f9-res-backdrop';
    resModalEl.setAttribute('role', 'dialog');
    resModalEl.setAttribute('aria-modal', 'true');
    resModalEl.setAttribute('aria-label', '七维共振量化评分');
    resModalEl.setAttribute('data-f9-resonance-backdrop', '1');
    resModalEl.hidden = true;
    resModalEl.addEventListener('click', onControlClick);
    doc.body.appendChild(resModalEl);
    return resModalEl;
  };

  const ensureLayerShell = (host) => {
    if (!host || typeof host.appendChild !== 'function' || typeof doc?.createElement !== 'function') {
      return null;
    }
    if (tabsNavEl && bodyEl && tabsNavEl.parentNode === host && bodyEl.parentNode === host) {
      return { tabsNavEl, bodyEl };
    }
    host.innerHTML = '';
    tabsNavEl = doc.createElement('nav');
    tabsNavEl.className = 'rwb-f9-tabs';
    tabsNavEl.setAttribute('role', 'tablist');
    tabsNavEl.setAttribute('aria-label', 'F9 深度资料专题');
    bodyEl = doc.createElement('div');
    bodyEl.className = 'rwb-f9-body';
    host.appendChild(tabsNavEl);
    host.appendChild(bodyEl);
    lastTabsHtml = '';
    lastBodyHtml = '';
    lastBodyViewKey = '';
    lastOverviewStaticHtml = '';
    lastOverviewStatsHtml = '';
    return { tabsNavEl, bodyEl };
  };

  const patchOverviewStatsInPlace = (container, keyStats, statsHtml) => {
    const kvGrid = container?.querySelector?.('[data-f9-kv-grid]');
    if (!kvGrid) return false;
    if (!keyStats.length) {
      kvGrid.innerHTML = statsHtml;
      return true;
    }
    const rows = kvGrid.querySelectorAll?.('.rwb-f9-kv-row');
    if (rows && rows.length === keyStats.length) {
      let labelsMatch = true;
      for (let i = 0; i < keyStats.length; i += 1) {
        const kEl = rows[i]?.querySelector?.('.rwb-f9-kv-k');
        if (!kEl || kEl.textContent !== keyStats[i].label) {
          labelsMatch = false;
          break;
        }
      }
      if (labelsMatch) {
        for (let i = 0; i < keyStats.length; i += 1) {
          const vEl = rows[i]?.querySelector?.('.rwb-f9-kv-v');
          if (!vEl) continue;
          const nextClass = `rwb-f9-kv-v${keyStats[i].tone && keyStats[i].tone !== 'flat' ? ` tone-${keyStats[i].tone}` : ''}`;
          if (vEl.className !== nextClass) vEl.className = nextClass;
          if (vEl.textContent !== keyStats[i].value) vEl.textContent = keyStats[i].value;
        }
        return true;
      }
    }
    kvGrid.innerHTML = statsHtml;
    return true;
  };

  const renderResonanceModal = (model) => {
    if (!resonanceOpen) {
      lastResModalHtml = '';
      lastResModalSymbol = '';
      if (resModalEl) {
        resModalEl.hidden = true;
        resModalEl.classList?.remove?.('is-f9-live-update');
        resModalEl.innerHTML = '';
      }
      return;
    }
    const modal = ensureResModal();
    if (!modal) return;
    const dh = getSnapshot() || {};
    if (model.symbol && pitCacheSymbol !== model.symbol) {
      loadPitInsights(model.symbol, { force: false });
    }
    const dhWithPit = {
      ...dh,
      pitInsights: pitCacheSymbol === model.symbol ? pitCacheData : (dh?.pitInsights || null),
    };
    const res = computeSevenDimensionResonance(dhWithPit);
    const pillText = res.composite !== null
      ? `综合分 ${res.composite} · ${res.label}（已量化 ${res.scoredCount}/${res.totalCount} 维）`
      : '数据同步中 · 综合分 --';
    const nextModalHtml = `
      <div class="rwb-f9-res-dialog">
        <header class="rwb-f9-res-modal-head">
          <div class="rwb-f9-res-summary">
            <h3>七维共振量化评分</h3>
            <span class="rwb-f9-code">${escapeHtml(model.name)} ${escapeHtml(model.symbol)}</span>
            <span class="rwb-f9-res-pill tone-${res.tone}">${escapeHtml(pillText)}</span>
          </div>
          <div class="rwb-f9-res-modal-actions">
            <button type="button" class="rwb-f9-deep-btn" data-f9-ai="resonance">AI 七维深研 ↗</button>
            <button type="button" class="rwb-f9-refresh-btn" data-f9-resonance-close aria-label="关闭七维共振弹窗" title="关闭">×</button>
          </div>
        </header>
        <div class="rwb-f9-res-grid">${renderResonanceCardsHtml(res)}</div>
      </div>
    `;
    if (!modal.hidden && nextModalHtml === lastResModalHtml) return;
    const wasOpenSameSymbol = !modal.hidden && lastResModalSymbol === model.symbol;
    const prevDialogScroll = modal.querySelector?.('.rwb-f9-res-dialog')?.scrollTop || 0;
    modal.classList?.toggle?.('is-f9-live-update', wasOpenSameSymbol);
    modal.innerHTML = nextModalHtml;
    modal.hidden = false;
    if (wasOpenSameSymbol && prevDialogScroll > 0) {
      const nextDialog = modal.querySelector?.('.rwb-f9-res-dialog');
      if (nextDialog) nextDialog.scrollTop = prevDialogScroll;
    }
    lastResModalHtml = nextModalHtml;
    lastResModalSymbol = model.symbol;
  };

  const renderBar = (model) => {
    const bar = ensureBar();
    if (!bar) return;
    const isF5 = mode === 'f5';
    const watchlists = Array.isArray(getWatchlists?.()) ? getWatchlists() : [];
    const symUpper = String(model.symbol || '').trim().toUpperCase();
    const starredIds = new Set();
    for (const wl of watchlists) {
      const items = Array.isArray(wl?.items) ? wl.items : [];
      if (items.some((it) => {
        const type = it?.asset_type || it?.assetType;
        return (!type || type === model.assetType) && String(it?.asset || it?.symbol || '').trim().toUpperCase() === symUpper;
      })) {
        if (wl?.id) starredIds.add(String(wl.id));
      }
    }
    const isStarred = starredIds.size > 0;
    const starPopoverHtml = starMenuOpen
      ? `<div class="rwb-f9-star-pop" role="menu" aria-label="选择自选板块">
          <div class="rwb-f9-star-pop-head">加入自选板块</div>
          <div class="rwb-f9-star-pop-list">${
            watchlists.length
              ? watchlists
                  .map((wl) => {
                    const id = String(wl?.id || '');
                    const checked = starredIds.has(id);
                    const count = Array.isArray(wl?.items) ? wl.items.length : 0;
                    const busy = starBusyId === id;
                    return `<button type="button" role="menuitemcheckbox" aria-checked="${checked}" class="rwb-f9-star-item${checked ? ' is-checked' : ''}" data-f9-wl-id="${escapeHtml(id)}" data-f9-wl-checked="${checked ? '1' : '0'}"${busy ? ' disabled' : ''}><span class="rwb-f9-star-chk">${checked ? '✓' : ''}</span><span class="rwb-f9-star-name">${escapeHtml(wl?.name || '自选板块')}</span><span class="rwb-f9-star-cnt">${count}</span></button>`;
                  })
                  .join('')
              : '<div class="rwb-f9-empty">暂无板块，下方输入名称新建</div>'
          }</div>
          <form class="rwb-f9-star-create" data-f9-wl-create>
            <input type="text" name="watchlist_name" maxlength="80" placeholder="+ 新建板块并加入，回车确认" aria-label="新建板块并加入当前股票" autocomplete="off"${starBusyId ? ' disabled' : ''} />
          </form>
        </div>`
      : '';

    const typeBadgeHtml = model.assetTypeBadge
      ? `<span class="rwb-f9-type-pill">${escapeHtml(model.assetTypeBadge)}</span>`
      : '';
    const resonanceBtnHtml = !overseasMarket(model.symbol) && (!model.assetType || model.assetType === 'stock')
      ? `<button type="button" class="rwb-f9-star-btn${resonanceOpen ? ' is-res-active' : ''}" data-f9-resonance-open aria-expanded="${resonanceOpen}" aria-haspopup="dialog" title="查看七维共振量化评估">七维共振</button>`
      : '';
    const hasDelta = Boolean(model.change || model.changePct);
    const deltaText = hasDelta ? `${model.change} ${model.changePct}` : '';
    const stampText = [model.marketStamp, model.quoteDate].filter(Boolean).join(' · ');
    const wlSig = watchlists
      .map((wl) => `${wl?.id || ''}:${wl?.name || ''}:${Array.isArray(wl?.items) ? wl.items.length : 0}:${starredIds.has(String(wl?.id || '')) ? 1 : 0}`)
      .join(',');
    const barStructureKey = [
      model.symbol,
      model.assetTypeBadge,
      model.name,
      isF5 ? 'f5' : 'f9',
      resonanceOpen ? '1' : '0',
      isStarred ? '1' : '0',
      starMenuOpen ? '1' : '0',
      starBusyId,
      refreshing ? '1' : '0',
      hasDelta ? '1' : '0',
      stampText ? '1' : '0',
      wlSig,
    ].join('|');

    const nextBarHtml = `
      <div class="rwb-f9-identity">
        ${typeBadgeHtml}
        <strong class="rwb-f9-name">${escapeHtml(model.name)}</strong>
        <span class="rwb-f9-code">${escapeHtml(model.symbol)}</span>
        <strong class="rwb-f9-price${model.tone !== 'flat' ? ` tone-${model.tone}` : ''}">${escapeHtml(model.price)}</strong>
        ${hasDelta ? `<span class="rwb-f9-delta${model.tone !== 'flat' ? ` tone-${model.tone}` : ''}">${escapeHtml(model.change)} ${escapeHtml(model.changePct)}</span>` : ''}
        ${stampText ? `<span class="rwb-f9-stamp">${escapeHtml(stampText)}</span>` : ''}
      </div>
      <div class="rwb-f9-actions">
        <div class="rwb-f9-mode-switch" role="group" aria-label="看盘与深度资料切换">
          <button type="button" class="rwb-f9-mode-btn${isF5 ? ' is-active' : ''}" data-f9-mode="f5" aria-pressed="${isF5}" title="F5 看盘模式（快捷键 F5）">F5 看盘</button>
          <button type="button" class="rwb-f9-mode-btn${!isF5 ? ' is-active' : ''}" data-f9-mode="f9" aria-pressed="${!isF5}" title="F9 深度资料（快捷键 F9）">F9 资料</button>
        </div>
        ${resonanceBtnHtml}
        <div class="rwb-f9-star-wrap">
          <button type="button" class="rwb-f9-star-btn${isStarred ? ' is-starred' : ''}" data-f9-star-toggle aria-expanded="${starMenuOpen}" aria-haspopup="menu" title="${isStarred ? '管理所在自选板块' : '加入自选板块'}"${!model.symbol ? ' disabled' : ''}>${isStarred ? '★ 已自选' : '☆ 加自选'}</button>
          ${starPopoverHtml}
        </div>
        <button type="button" class="rwb-f9-deep-btn" data-f9-deep>发起深研</button>
        <button type="button" class="rwb-refresh-btn rwb-f9-refresh-btn${refreshing ? ' is-spinning' : ''}" data-size="sm" data-icon-only="true"${refreshing ? ' data-loading="true" aria-busy="true"' : ''} data-f9-refresh title="刷新标的实时数据" aria-label="刷新标的实时数据"${!model.symbol ? ' disabled' : ''}><span class="rwb-refresh-icon" aria-hidden="true"><svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/></svg></span></button>
      </div>
    `;

    if (!bar.hidden && nextBarHtml === lastBarHtml) {
      setPinnedBodyClass(true);
      return;
    }

    if (!bar.hidden && barStructureKey === lastBarStructureKey && typeof bar.querySelector === 'function') {
      const priceEl = bar.querySelector('.rwb-f9-price');
      if (priceEl) {
        const toneSuffix = model.tone !== 'flat' ? ` tone-${model.tone}` : '';
        const nextPriceClass = `rwb-f9-price${toneSuffix}`;
        if (priceEl.className !== nextPriceClass) priceEl.className = nextPriceClass;
        if (priceEl.textContent !== model.price) priceEl.textContent = model.price;
        if (hasDelta) {
          const deltaEl = bar.querySelector('.rwb-f9-delta');
          if (deltaEl) {
            const nextDeltaClass = `rwb-f9-delta${toneSuffix}`;
            if (deltaEl.className !== nextDeltaClass) deltaEl.className = nextDeltaClass;
            if (deltaEl.textContent !== deltaText) deltaEl.textContent = deltaText;
          }
        }
        if (stampText) {
          const stampEl = bar.querySelector('.rwb-f9-stamp');
          if (stampEl && stampEl.textContent !== stampText) stampEl.textContent = stampText;
        }
        lastBarHtml = nextBarHtml;
        setPinnedBodyClass(true);
        return;
      }
    }

    bar.innerHTML = nextBarHtml;
    lastBarHtml = nextBarHtml;
    lastBarStructureKey = barStructureKey;
    bar.hidden = false;
    setPinnedBodyClass(true);
  };

  const hideAll = () => {
    mode = 'f5';
    starMenuOpen = false;
    resonanceOpen = false;
    cancelPitRequest();
    lastBarHtml = '';
    lastBarStructureKey = '';
    lastResModalHtml = '';
    lastResModalSymbol = '';
    resetLayerCache();
    disposeF9Chart();
    setPinnedBodyClass(false);
    setF9BodyClass(false);
    if (barEl) {
      barEl.hidden = true;
      barEl.innerHTML = '';
    }
    if (layer) {
      layer.hidden = true;
      layer.innerHTML = '';
    }
    if (resModalEl) {
      resModalEl.hidden = true;
      resModalEl.classList?.remove?.('is-f9-live-update');
      resModalEl.innerHTML = '';
    }
  };

  const hasReactF9 = () => Boolean(doc?.querySelector?.('[data-rwb-react-f9="true"]'));

  const renderUI = () => {
    if (disposed) return;
    if (hasReactF9()) {
      disposeF9Chart();
      if (barEl) {
        barEl.removeEventListener?.('click', onControlClick);
        barEl.removeEventListener?.('submit', onBarSubmit);
        barEl.remove?.();
        barEl = null;
      }
      if (layer) {
        layer.removeEventListener?.('click', onControlClick);
        layer.remove?.();
        layer = null;
      }
      if (resModalEl) {
        resModalEl.removeEventListener?.('click', onControlClick);
        resModalEl.remove?.();
        resModalEl = null;
      }
      return;
    }
    if (!isAssetDetail()) {
      hideAll();
      return;
    }
    const dh = getSnapshot() || {};
    const route = getRoute() || {};
    const model = buildF9ViewModel(dh, route.asset || '');
    renderBar(model);
    if (overseasMarket(model.symbol)) resonanceOpen = false;
    renderResonanceModal(model);

    if (mode !== 'f9') {
      disposeF9Chart();
      resetLayerCache();
      setF9BodyClass(false);
      if (layer) {
        layer.hidden = true;
        layer.innerHTML = '';
      }
      positionElements();
      win?.requestAnimationFrame?.(positionElements);
      return;
    }

    setF9BodyClass(true);
    const host = ensureLayer();
    if (!host) return;

    const activeTabs = tabsForAssetType(model.assetType, model.symbol);
    if (!activeTabs.some((t) => t.id === activeTab)) {
      activeTab = 'overview';
    }
    const tabsHtml = activeTabs.map((t) => {
      const badge = model.badges[t.id];
      return `<button type="button" role="tab" class="rwb-f9-tab${activeTab === t.id ? ' is-active' : ''}" data-f9-tab="${t.id}" aria-selected="${activeTab === t.id}"><span>${escapeHtml(t.label)}</span>${badge ? `<em class="rwb-f9-badge">${badge}</em>` : ''}</button>`;
    }).join('');

    const dhForSubTab =
      activeTab === 'pit' || activeTab === 'resonance'
        ? {
            ...dh,
            pitInsights: pitCacheSymbol === model.symbol ? pitCacheData : (dh?.pitInsights || null),
            pitLoading: pitCacheSymbol === model.symbol ? pitLoading : false,
            pitError: pitCacheSymbol === model.symbol ? pitError : '',
          }
        : dh;
    const bodyHtml =
      activeTab === 'overview'
        ? renderF9OverviewMarkup(model, {
            feedTab,
            loadingNews: !dh?.loadedTopics?.news && !model.recentNews.length,
            loadingAnn: !dh?.loadedTopics?.announcements && !model.recentAnnouncements.length,
          })
        : renderF9SubTabMarkup(activeTab, dhForSubTab, { finPeriod });

    const viewKey = `${model.symbol}|${activeTab}|${feedTab}|${finPeriod}`;
    const wasHidden = Boolean(host.hidden);
    const shell = ensureLayerShell(host);
    let bodyReplaced = false;

    if (shell) {
      if (tabsHtml !== lastTabsHtml) {
        shell.tabsNavEl.innerHTML = tabsHtml;
        lastTabsHtml = tabsHtml;
      }

      const sameView = !wasHidden && viewKey === lastBodyViewKey && lastBodyHtml !== '';
      const overviewStatsHtml = activeTab === 'overview' ? renderF9OverviewStatsHtml(model) : '';
      const overviewStatsBlock = activeTab === 'overview'
        ? `<div class="rwb-f9-kv-grid" data-f9-kv-grid="1">${overviewStatsHtml}</div>`
        : '';
      const overviewStaticHtml = activeTab === 'overview' && overviewStatsBlock
        ? bodyHtml.replace(overviewStatsBlock, '<div class="rwb-f9-kv-grid" data-f9-kv-grid="1">__F9_STATS__</div>')
        : '';

      if (sameView && bodyHtml === lastBodyHtml) {
        bodyReplaced = false;
      } else if (
        sameView &&
        activeTab === 'overview' &&
        overviewStaticHtml &&
        overviewStaticHtml === lastOverviewStaticHtml &&
        patchOverviewStatsInPlace(shell.bodyEl, model.keyStats, overviewStatsHtml)
      ) {
        lastBodyHtml = bodyHtml;
        lastOverviewStatsHtml = overviewStatsHtml;
        bodyReplaced = false;
      } else {
        const prevScrollTop = sameView ? Number(shell.bodyEl.scrollTop) || 0 : 0;
        shell.bodyEl.classList?.toggle?.('is-f9-live-update', sameView);
        disposeF9Chart();
        shell.bodyEl.innerHTML = bodyHtml;
        if (sameView) {
          if (prevScrollTop > 0) shell.bodyEl.scrollTop = prevScrollTop;
        } else {
          shell.bodyEl.scrollTop = 0;
        }
        lastBodyHtml = bodyHtml;
        lastBodyViewKey = viewKey;
        lastOverviewStaticHtml = overviewStaticHtml;
        lastOverviewStatsHtml = overviewStatsHtml;
        bodyReplaced = true;
      }
      host.hidden = false;
    } else {
      const nextLayerHtml = `
      <nav class="rwb-f9-tabs" role="tablist" aria-label="F9 深度资料专题">${tabsHtml}</nav>
      <div class="rwb-f9-body">${bodyHtml}</div>
    `;
      if (wasHidden || nextLayerHtml !== lastLayerFallbackHtml) {
        disposeF9Chart();
        host.innerHTML = nextLayerHtml;
        lastLayerFallbackHtml = nextLayerHtml;
        lastBodyHtml = bodyHtml;
        lastBodyViewKey = viewKey;
        bodyReplaced = true;
      }
      host.hidden = false;
    }

    if (wasHidden || bodyReplaced) {
      positionElements();
    }
    mountF9Chart(activeTab, dh, { bodyReplaced });
    triggerTabData(activeTab, dh);
  };

  const open = (tabId = 'overview') => {
    if (disposed || !isAssetDetail()) return false;
    mode = 'f9';
    const dh = getSnapshot() || {};
    const validTabs = tabsForAssetType(dh?.assetType || getRoute()?.assetType || 'stock', dh.symbol || getRoute()?.asset);
    if (validTabs.some((t) => t.id === tabId)) activeTab = tabId;
    else activeTab = 'overview';
    renderUI();
    return true;
  };

  const close = (restoreChart = true) => {
    if (mode === 'f5') {
      if (!isAssetDetail()) hideAll();
      return false;
    }
    mode = 'f5';
    renderUI();
    if (restoreChart) onCloseRestore();
    return true;
  };

  const toggle = () => (mode === 'f9' ? close(true) : open(activeTab));

  const onBarSubmit = (event) => {
    const form = event.target?.closest?.('[data-f9-wl-create]');
    if (!form) return;
    event.preventDefault();
    const input = form.querySelector('input[name="watchlist_name"]');
    const groupName = String(input?.value || '').trim();
    if (!groupName || starBusyId) return;
    const dh = getSnapshot() || {};
    const model = buildF9ViewModel(dh, getRoute()?.asset || '');
    if (!model.symbol) return;
    starBusyId = '__create__';
    renderUI();
    void Promise.resolve(onCreateWatchlist({ groupName, asset: model.symbol, name: model.name })).finally(() => {
      starBusyId = '';
      if (!disposed) renderUI();
    });
  };

  const onDocMouseDown = (event) => {
    if (!starMenuOpen || disposed) return;
    if (barEl?.contains?.(event.target)) return;
    starMenuOpen = false;
    renderUI();
  };

  const onControlClick = (event) => {
    if (event.target?.closest?.('[data-f9-resonance-open]')) {
      resonanceOpen = !resonanceOpen;
      starMenuOpen = false;
      if (resonanceOpen) {
        const dh = getSnapshot() || {};
        for (const topic of ['financials', 'capital', 'announcements', 'news', 'research']) {
          if (!dh.loadedTopics?.[topic]) safeLoadTopic(topic);
        }
      }
      renderUI();
      return;
    }
    if (event.target?.closest?.('[data-f9-resonance-close]') || event.target === resModalEl) {
      if (resonanceOpen) {
        resonanceOpen = false;
        renderUI();
      }
      return;
    }
    const resJumpBtn = event.target?.closest?.('[data-f9-res-jump-tab]');
    if (resJumpBtn) {
      const targetTab = resJumpBtn.getAttribute('data-f9-res-jump-tab') || 'overview';
      resonanceOpen = false;
      open(targetTab);
      return;
    }
    if (event.target?.closest?.('[data-f9-star-toggle]')) {
      const dh = getSnapshot() || {};
      const model = buildF9ViewModel(dh, getRoute()?.asset || '');
      if (!model.symbol) return;
      const watchlists = Array.isArray(getWatchlists?.()) ? getWatchlists() : [];
      if (!watchlists.length) {
        starBusyId = '__quick__';
        renderUI();
        void Promise.resolve(onToggleWatchlist({ watchlistId: '', asset: model.symbol, name: model.name, remove: false })).finally(() => {
          starBusyId = '';
          if (!disposed) renderUI();
        });
        return;
      }
      starMenuOpen = !starMenuOpen;
      renderUI();
      return;
    }
    const wlBtn = event.target?.closest?.('[data-f9-wl-id]');
    if (wlBtn && !starBusyId) {
      const watchlistId = wlBtn.getAttribute('data-f9-wl-id') || '';
      const remove = wlBtn.getAttribute('data-f9-wl-checked') === '1';
      const dh = getSnapshot() || {};
      const model = buildF9ViewModel(dh, getRoute()?.asset || '');
      if (!model.symbol || !watchlistId) return;
      starBusyId = watchlistId;
      renderUI();
      void Promise.resolve(onToggleWatchlist({ watchlistId, asset: model.symbol, name: model.name, remove })).finally(() => {
        starBusyId = '';
        if (!disposed) renderUI();
      });
      return;
    }
    if (event.target?.closest?.('[data-f9-refresh]')) {
      if (refreshing) return;
      refreshing = true;
      renderUI();
      void Promise.resolve(onRefresh()).finally(() => {
        refreshing = false;
        if (!disposed) renderUI();
      });
      return;
    }
    const modeBtn = event.target?.closest?.('[data-f9-mode]');
    if (modeBtn) {
      const targetMode = modeBtn.getAttribute('data-f9-mode');
      if (targetMode === 'f9') open(activeTab);
      else if (targetMode === 'f5') close(true);
      return;
    }
    const closeBtn = event.target?.closest?.('[data-f9-close]');
    if (closeBtn) {
      close(true);
      return;
    }
    const finPeriodBtn = event.target?.closest?.('[data-f9-fin-period]');
    if (finPeriodBtn) {
      const nextPeriod = finPeriodBtn.getAttribute('data-f9-fin-period') || 'all';
      if (FIN_PERIOD_FILTERS.some((f) => f.id === nextPeriod) && finPeriod !== nextPeriod) {
        finPeriod = nextPeriod;
        renderUI();
      }
      return;
    }
    const moreBtn = event.target?.closest?.('[data-f9-more]');
    if (moreBtn) {
      const topic = moreBtn.getAttribute('data-f9-more') || '';
      if (topic && typeof onLoadMore === 'function') {
        void Promise.resolve(onLoadMore(topic)).catch((err) => {
          safeLog('asset_f9_load_more_failed', { topic, status: err?.code || err?.name || 'failed' });
        });
      }
      return;
    }
    const reloadBtn = event.target?.closest?.('[data-f9-reload]');
    if (reloadBtn) {
      const topic = reloadBtn.getAttribute('data-f9-reload') || '';
      if (topic) safeLoadTopic(topic, { refresh: true });
      return;
    }
    if (event.target?.closest?.('[data-f9-pit-reload]')) {
      const dh = getSnapshot() || {};
      const sym = dh?.symbol || getRoute()?.asset || '';
      if (sym) loadPitInsights(sym, { force: true });
      return;
    }
    const tabBtn = event.target?.closest?.('[data-f9-tab]');
    if (tabBtn) {
      const next = tabBtn.getAttribute('data-f9-tab');
      const dh = getSnapshot() || {};
      const validTabs = tabsForAssetType(dh?.assetType || getRoute()?.assetType || 'stock', dh.symbol || getRoute()?.asset);
      if (validTabs.some((t) => t.id === next)) {
        activeTab = next;
        renderUI();
      }
      return;
    }
    const feedBtn = event.target?.closest?.('[data-f9-feed]');
    if (feedBtn) {
      const nextFeed = feedBtn.getAttribute('data-f9-feed');
      if (nextFeed === 'news' || nextFeed === 'announcements') {
        feedTab = nextFeed;
        renderUI();
      }
      return;
    }
    const aiBtn = event.target?.closest?.('[data-f9-ai]');
    if (aiBtn) {
      const id = aiBtn.getAttribute('data-f9-ai');
      const dh = getSnapshot() || {};
      const model = buildF9ViewModel(dh, getRoute()?.asset || '');
      if (id === 'resonance') {
        resonanceOpen = false;
        renderUI();
        dispatchFinGPT(
          `请从基本面与经营、行业景气度、资金与筹码、政策与事件、情绪与题材、量价与技术、系统性风险七个维度，结合真实行情与财报数据对 ${model.name}（${model.symbol}）做结构化共振评估：`,
          `已带入标的：${model.name} (${model.symbol}) · 七维共振预研`,
        );
        return;
      }
      if (id === 'pit') {
        dispatchFinGPT(
          `请结合本地严格 PIT 实证仓的形态胜率、上方套牢筹码压制、双级别波段归因与当前大盘电风扇状态，对 ${model.name}（${model.symbol}）输出短/中/长三周期综合研判与仓位/止损计划：`,
          `已带入标的：${model.name} (${model.symbol}) · PIT 实证联合深研`,
        );
        return;
      }
      const hit = model.aiPrompts.find((p) => p.id === id);
      if (hit) {
        dispatchFinGPT(hit.prompt, `已带入标的：${model.name} (${model.symbol}) · ${hit.title}`);
      }
      return;
    }
    if (event.target?.closest?.('[data-f9-deep]')) {
      const dh = getSnapshot() || {};
      const model = buildF9ViewModel(dh, getRoute()?.asset || '');
      dispatchFinGPT(
        `请针对标的「${model.name}（${model.symbol}）」展开基本面、估值、资金流与风险深度研究：`,
        `已带入标的：${model.name} (${model.symbol})`,
      );
    }
  };

  const onKeyDown = (event) => {
    if (disposed || event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
    if (hasReactF9()) return;
    if (doc?.querySelector?.('.rwb-settings-modal')) return;
    if (!isAssetDetail()) return;
    if (isEditableTarget(event.target)) return;
    if (event.key === 'Escape' && resonanceOpen) {
      event.preventDefault();
      resonanceOpen = false;
      renderUI();
      return;
    }
    if (assetModalBlocksKey(doc, event.key)) return;
    if (event.key === 'F9' && (event.shiftKey || event.isComposing || doc?.querySelector?.('.rwb-gqs-popup:not([hidden])'))) return;
    if (event.key === 'Escape' && starMenuOpen) {
      event.preventDefault();
      starMenuOpen = false;
      renderUI();
      return;
    }
    if (event.key === 'F9') {
      event.preventDefault();
      toggle();
    } else if (event.key === 'F5' && mode === 'f9') {
      event.preventDefault();
      close(true);
    } else if (event.key === 'Escape' && mode === 'f9') {
      event.preventDefault();
      close(true);
    }
  };

  const onWinResize = () => positionElements();
  const onWinScroll = () => positionElements();
  win?.addEventListener?.('keydown', onKeyDown);
  win?.addEventListener?.('resize', onWinResize);
  win?.addEventListener?.('scroll', onWinScroll, { passive: true, capture: true });
  doc?.addEventListener?.('mousedown', onDocMouseDown);

  return {
    getMode: () => mode,
    getActiveTab: () => activeTab,
    open,
    close,
    toggle,
    hide: hideAll,
    sync() {
      if (disposed) return;
      renderUI();
    },
    dispose() {
      disposed = true;
      mode = 'f5';
      cancelPitRequest();
      setPinnedBodyClass(false);
      resizeObserver?.disconnect?.();
      resizeObserver = null;
      win?.removeEventListener?.('keydown', onKeyDown);
      win?.removeEventListener?.('resize', onWinResize);
      win?.removeEventListener?.('scroll', onWinScroll, true);
      doc?.removeEventListener?.('mousedown', onDocMouseDown);
      barEl?.removeEventListener?.('click', onControlClick);
      barEl?.removeEventListener?.('submit', onBarSubmit);
      barEl?.remove?.();
      barEl = null;
      lastBarHtml = '';
      lastBarStructureKey = '';
      lastResModalHtml = '';
      lastResModalSymbol = '';
      resetLayerCache();
      disposeF9Chart();
      setF9BodyClass(false);
      layer?.removeEventListener?.('click', onControlClick);
      layer?.remove?.();
      layer = null;
      resModalEl?.removeEventListener?.('click', onControlClick);
      resModalEl?.remove?.();
      resModalEl = null;
    },
  };
}
