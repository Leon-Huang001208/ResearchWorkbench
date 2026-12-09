/**
 * Wind-style F5 (K-line watch) <-> F9 (Deep Research / Overview) view controller.
 * Renders a frameless full-main F9 workspace powered strictly by real DataHub state,
 * with 4 focused FinGPT quick-research launches via `rwb:harness-open`.
 */

import { safeLog } from './core.mjs';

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
];

const RESONANCE_DIMS = [
  { index: '01', id: 'fundamental', title: '基本面与经营', tag: '公司阿尔法', factors: '营收/利润增速、ROE、毛利率、现金流与估值分位' },
  { index: '02', id: 'prosperity', title: '行业景气度', tag: '中观贝塔', factors: '高频量价、库存周期、CapEx 斜率与同业验证' },
  { index: '03', id: 'capital', title: '资金与筹码', tag: '资金博弈', factors: '主力净流向、筹码峰重心、融资融券与套牢盘结构' },
  { index: '04', id: 'policy', title: '政策与事件', tag: '事件窗口', factors: '产业政策、财报/分红/回购/解禁与公告催化' },
  { index: '05', id: 'sentiment', title: '情绪与题材', tag: '主线情绪', factors: '板块拥挤度、市场主线共振与预期差变化' },
  { index: '06', id: 'technical', title: '量价与技术', tag: '量价择时', factors: '均线结构、平台突破、缠论笔形态与动量强弱' },
  { index: '07', id: 'macro_risk', title: '系统性风险', tag: '风险底线', factors: '大盘 ERP、市场宽度、宏观流动性与回撤约束' },
];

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

export function tabsForAssetType(assetType = 'stock') {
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
  const symbol = String(dh?.symbol || symbolFallback || '').trim();
  const assetType = String(dh?.assetType || 'stock').toLowerCase();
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

  const latestBar = klineRows.length ? klineRows[klineRows.length - 1] : null;
  const prevBar = klineRows.length > 1 ? klineRows[klineRows.length - 2] : null;
  const closeNum = toNum(quote?.['最新价'] ?? quote?.close ?? quote?.price ?? latestBar?.close);
  const ycloseNum = toNum(quote?.['昨收'] ?? quote?.yclose ?? quote?.prev_close ?? prevBar?.close);
  const openNum = toNum(quote?.['今开'] ?? quote?.open ?? latestBar?.open);
  const amountNum = toNum(quote?.['成交额'] ?? quote?.amount ?? latestBar?.amount);
  const changeNum = closeNum !== null && ycloseNum !== null ? closeNum - ycloseNum : toNum(quote?.['涨跌额'] ?? quote?.change);
  const changePctNum =
    isFundLike && toNum(quote?.change_pct ?? latestBar?.daily_change_pct) !== null
      ? toNum(quote?.change_pct ?? latestBar?.daily_change_pct)
      : closeNum !== null && ycloseNum !== null && ycloseNum > 0
        ? ((closeNum - ycloseNum) / ycloseNum) * 100
        : toNum(quote?.['涨跌幅'] ?? quote?.change_pct);

  const name = String(
    quote?.['简称'] || quote?.name || profile?.SECURITY_NAME_ABBR || profile?.ORG_NAME || symbol || (ASSET_TYPE_BADGES[assetType] || '个股'),
  ).trim();
  const quoteDate = fmtDate(quote?.['时间'] || quote?.date || dh?.quoteMeta?.asOf || latestBar?.date);
  const tone = changePctNum === null ? 'flat' : changePctNum > 0 ? 'up' : changePctNum < 0 ? 'down' : 'flat';
  const priceDecimals = isFundLike && closeNum !== null && Math.abs(closeNum) < 20 ? 4 : 2;
  const fmtAssetPrice = (v) => {
    const n = toNum(v);
    return n === null ? '--' : n.toFixed(priceDecimals);
  };

  let high52 = null;
  let low52 = null;
  let maxDdPct = null;
  let peakClose = null;
  const tailYear = klineRows.slice(-252);
  for (const bar of tailYear) {
    const h = toNum(bar?.high ?? bar?.close);
    const l = toNum(bar?.low ?? bar?.close);
    const c = toNum(bar?.close);
    if (h !== null && (high52 === null || h > high52)) high52 = h;
    if (l !== null && (low52 === null || l < low52)) low52 = l;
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
      const base = toNum(prevYearBar?.close);
      if (base !== null && base > 0) ytdPct = ((closeNum - base) / base) * 100;
    }
  }

  const latestFin = financials[0] || null;
  const latestFinPeriod = latestFin ? fmtPeriodLabel(latestFin.REPORTDATE || latestFin.report_date) : '';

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
      pushStat('归母净利润', fmtAmount(latestFin.PARENT_NETPROFIT ?? latestFin.net_profit));
      pushStat('加权 ROE', fmtPct(latestFin.WEIGHTAVG_ROE ?? latestFin.roe));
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
    pushStat('今开', fmtPrice(openNum));
    pushStat('昨收', fmtPrice(ycloseNum));
    pushStat('成交额', fmtAmount(amountNum));
    if (ytdPct !== null) pushStat('今年以来', fmtSigned(ytdPct, '%'), ytdPct > 0 ? 'up' : ytdPct < 0 ? 'down' : 'flat');
    if (high52 !== null) pushStat('52周高', fmtPrice(high52));
    if (low52 !== null) pushStat('52周低', fmtPrice(low52));
    if (holdersSummary?.top10_pct != null) pushStat('前十持股', fmtPct(holdersSummary.top10_pct));
  } else {
    pushStat(assetType === 'index' ? '最新点位' : '最新价', fmtAssetPrice(closeNum), tone);
    if (changePctNum !== null) pushStat('涨跌幅', fmtSigned(changePctNum, '%'), tone);
    pushStat('今开', fmtAssetPrice(openNum));
    pushStat('昨收', fmtAssetPrice(ycloseNum));
    if (amountNum !== null && amountNum > 0) pushStat('成交额', fmtAmount(amountNum));
    if (ytdPct !== null) pushStat('今年以来', fmtSigned(ytdPct, '%'), ytdPct > 0 ? 'up' : ytdPct < 0 ? 'down' : 'flat');
    if (maxDdPct !== null) pushStat('近1年最大回撤', `${maxDdPct.toFixed(2)}%`, maxDdPct < 0 ? 'down' : 'flat');
    if (high52 !== null) pushStat('52周高', fmtAssetPrice(high52));
    if (low52 !== null) pushStat('52周低', fmtAssetPrice(low52));
  }

  const miniSource = financials.slice(0, 5).reverse();
  const maxRev = Math.max(
    1,
    ...miniSource.map((r) => Math.abs(toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue) || 0)),
  );
  const miniBars = miniSource.map((r) => {
    const rev = toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue) || 0;
    const np = toNum(r?.PARENT_NETPROFIT ?? r?.net_profit) || 0;
    return {
      label: fmtPeriodLabel(r?.REPORTDATE || r?.report_date),
      revPct: Math.max(8, Math.round((Math.abs(rev) / maxRev) * 100)),
      npPct: Math.max(6, Math.round((Math.abs(np) / maxRev) * 100)),
      revText: fmtAmount(rev),
      npText: fmtAmount(np),
    };
  });

  const profileRows = [];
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
    if (quote?.market) profileRows.push({ label: '所属市场', value: String(quote.market) });
    if (quote?.currency) profileRows.push({ label: '计价币种', value: String(quote.currency) });
    if (quote?.publisher) profileRows.push({ label: '发布机构', value: String(quote.publisher) });
    if (dh?.klineMeta?.provider) profileRows.push({ label: '行情来源', value: String(dh.klineMeta.provider) });
    if (klineRows.length) profileRows.push({ label: '已加载区间', value: `${klineRows[0].date} ~ ${klineRows.at(-1).date}（${klineRows.length} 交易日）` });
  } else if (assetType === 'stock') {
    if (profile?.EM2016) profileRows.push({ label: '所属行业', value: String(profile.EM2016) });
    if (profile?.TRADE_MARKET) profileRows.push({ label: '上市板块', value: String(profile.TRADE_MARKET) });
    if (profile?.CHAIRMAN) profileRows.push({ label: '董事长', value: String(profile.CHAIRMAN) });
    if (profile?.EMP_NUM != null) {
      const emp = toNum(profile.EMP_NUM);
      profileRows.push({ label: '员工人数', value: emp !== null ? `${emp.toLocaleString('zh-CN')}人` : String(profile.EMP_NUM) });
    }
    if (profile?.REG_CAPITAL != null) {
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

  const introRaw = isFundLike
    ? [profile?.ORG_NAME, profile?.['业绩比较基准'] ? `业绩比较基准：${profile['业绩比较基准']}` : ''].filter(Boolean).join(' · ')
    : assetType === 'index'
      ? `${name}（${symbol}）核心指数行情驾驶舱：支持 K 线技术分析、区间回撤统计与 AI 宏观/估值深研。`
      : String(profile?.ORG_PROFILE || '').replace(/\s+/g, ' ').trim();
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

  return {
    symbol,
    assetType,
    assetTypeBadge: ASSET_TYPE_BADGES[assetType] || '',
    name,
    price: fmtAssetPrice(closeNum),
    change: changeNum !== null ? `${changeNum > 0 ? '+' : ''}${changeNum.toFixed(priceDecimals)}` : '',
    changePct: fmtSigned(changePctNum, '%'),
    tone,
    marketStamp: marketStampFor(symbol, assetType),
    quoteDate: quoteDate !== '--' ? quoteDate : '',
    intro,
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
    aiPrompts,
  };
}

export function renderF9OverviewMarkup(model, { feedTab = 'news', loadingNews = false, loadingAnn = false } = {}) {
  const isStock = !model.assetType || model.assetType === 'stock';
  const isFundLike = model.assetType === 'fund' || model.assetType === 'etf';
  const aiHtml = model.aiPrompts
    .map(
      (item) =>
        `<button type="button" class="rwb-f9-ai-tile" data-f9-ai="${escapeHtml(item.id)}"><strong><span>${escapeHtml(item.title)}</span><em aria-hidden="true">AI 深研 ↗</em></strong><small>${escapeHtml(item.desc)}</small></button>`,
    )
    .join('');

  const statsHtml = model.keyStats.length
    ? model.keyStats
        .map(
          (row) =>
            `<div class="rwb-f9-kv-row"><span class="rwb-f9-kv-k">${escapeHtml(row.label)}</span><strong class="rwb-f9-kv-v${row.tone && row.tone !== 'flat' ? ` tone-${row.tone}` : ''}">${escapeHtml(row.value)}</strong></div>`,
        )
        .join('')
    : '<div class="rwb-f9-empty">暂无关键统计快照</div>';

  const profileHtml = model.profileRows.length
    ? `<div class="rwb-f9-profile-list">${model.profileRows
        .map(
          (r) =>
            `<div class="rwb-f9-profile-row"><span class="rwb-f9-kv-k">${escapeHtml(r.label)}</span><span class="rwb-f9-profile-v" title="${escapeHtml(r.value)}">${escapeHtml(r.value)}</span></div>`,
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
            <div class="rwb-f9-kv-grid">${statsHtml}</div>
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
  const isFeedLoading = feedTab === 'announcements' ? loadingAnn : loadingNews;
  const feedHtml = feedItems.length
    ? feedItems
        .map((item) => {
          const titleNode = item.href
            ? `<a class="rwb-f9-feed-title" href="${escapeHtml(item.href)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</a>`
            : `<span class="rwb-f9-feed-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</span>`;
          return `<div class="rwb-f9-feed-row"><span class="rwb-f9-feed-date">${escapeHtml(item.date)}</span>${titleNode}<span class="rwb-f9-feed-src">${escapeHtml(item.source)}</span></div>`;
        })
        .join('')
    : `<div class="rwb-f9-empty">${isFeedLoading ? '正在同步实时数据…' : feedTab === 'announcements' ? '近 30 日暂无公司公告' : '暂无相关个股资讯'}</div>`;

  const barsHtml = model.miniBars.length
    ? `<div class="rwb-f9-mini-chart" role="img" aria-label="营收与归母净利润趋势">${model.miniBars
        .map(
          (b) =>
            `<div class="rwb-f9-bar-col" title="${escapeHtml(`${b.label}｜营收 ${b.revText}｜归母净利 ${b.npText}`)}"><div class="rwb-f9-bar-pair"><span class="rwb-f9-bar-rev" style="height:${b.revPct}%"></span><span class="rwb-f9-bar-np" style="height:${b.npPct}%"></span></div><span class="rwb-f9-bar-lbl">${escapeHtml(b.label)}</span></div>`,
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
          <div class="rwb-f9-ai-grid" aria-label="AI 投研速览入口">${aiHtml}</div>
        </section>
        <section class="rwb-f9-sec">
          <div class="rwb-f9-sec-head">
            <div class="rwb-f9-feed-tabs" role="tablist" aria-label="速览动态切换">
              <button type="button" class="rwb-f9-feed-tab${feedTab === 'news' ? ' is-active' : ''}" data-f9-feed="news">最新资讯</button>
              <span class="rwb-f9-sep" aria-hidden="true">·</span>
              <button type="button" class="rwb-f9-feed-tab${feedTab === 'announcements' ? ' is-active' : ''}" data-f9-feed="announcements">重要公告</button>
            </div>
            <button type="button" class="rwb-f9-link" data-f9-tab="${feedTab === 'announcements' ? 'announcements' : 'news'}">更多 →</button>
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
          <div class="rwb-f9-kv-grid">${statsHtml}</div>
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
  { id: 'all', label: '全部报告期', suffix: '' },
  { id: 'fy', label: '仅年报', suffix: '-12-31' },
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
  const labels = sorted.map((r) => shortPeriodLabel(r?.REPORTDATE || r?.report_date));
  const revs = sorted.map((r) => toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue));
  const nps = sorted.map((r) => toNum(r?.PARENT_NETPROFIT ?? r?.net_profit));
  const roes = sorted.map((r) => toNum(r?.WEIGHTAVG_ROE ?? r?.roe));
  const maxMoney = Math.max(0, ...revs.map((v) => Math.abs(v || 0)), ...nps.map((v) => Math.abs(v || 0)));
  const useYi = maxMoney >= 1e8;
  const div = useYi ? 1e8 : 1e4;
  const unit = useYi ? '亿元' : '万元';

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
          `<strong>${escapeHtml(fmtDate(row?.REPORTDATE || row?.report_date))}</strong>`,
          `<span style="color:${p.accent}">■</span> 营业总收入：${escapeHtml(fmtAmount(rev))}`,
          `<span style="color:${p.up}">■</span> 归母净利润：${escapeHtml(fmtAmount(np))}`,
          `净利率：${margin}`,
          `<span style="color:${p.cyan}">●</span> 加权 ROE：${escapeHtml(fmtPct(roe))}`,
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
        data: revs.map((v) => (v !== null ? Number((v / div).toFixed(2)) : null)),
      },
      {
        name: '归母净利润',
        type: 'bar',
        yAxisIndex: 0,
        barMaxWidth: 16,
        itemStyle: { color: p.up, borderRadius: [2, 2, 0, 0] },
        data: nps.map((v) => (v !== null ? Number((v / div).toFixed(2)) : null)),
      },
      {
        name: '加权 ROE',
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
  if (loading) return '<div class="rwb-f9-empty">正在加载专题数据…</div>';

  if (tabId === 'financials') {
    const filtered = filterFinancialRows(dh?.financials, finPeriod).slice(0, 20);
    const rows = filtered.map((r) => {
      const rev = toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue);
      const np = toNum(r?.PARENT_NETPROFIT ?? r?.net_profit);
      const npm = rev && np !== null ? `${((np / rev) * 100).toFixed(2)}%` : '--';
      return {
        reportDate: fmtDate(r?.REPORTDATE || r?.report_date),
        revenue: fmtAmount(rev),
        netProfit: fmtAmount(np),
        netMargin: npm,
        roe: fmtPct(r?.WEIGHTAVG_ROE ?? r?.roe),
      };
    });
    const filterHtml = `<div class="rwb-f9-pill-group" role="group" aria-label="财务报告期筛选">${FIN_PERIOD_FILTERS.map(
      (f) => `<button type="button" class="rwb-f9-pill-btn${finPeriod === f.id ? ' is-active' : ''}" data-f9-fin-period="${f.id}" aria-pressed="${finPeriod === f.id}">${f.label}</button>`,
    ).join('')}</div>`;
    const chartHtml = filtered.length
      ? `<div class="rwb-f9-chart-legend"><span><i class="is-rev"></i>营业总收入(左轴)</span><span><i class="is-np"></i>归母净利润(左轴)</span><span><i class="is-roe"></i>加权 ROE(右轴)</span></div><div class="rwb-f9-chart" data-f9-chart="financials" role="img" aria-label="核心财务指标趋势图"></div>`
      : '';
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>核心财务指标</h3>${filterHtml}</div>${chartHtml}${renderSubTable(
      [
        { key: 'reportDate', label: '报告期' },
        { key: 'revenue', label: '营业总收入', align: 'right' },
        { key: 'netProfit', label: '归母净利润', align: 'right' },
        { key: 'netMargin', label: '净利率', align: 'right' },
        { key: 'roe', label: '加权 ROE', align: 'right' },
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
    )}</section><section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>主力资金流向</h3></div>${flowTable}</section>`;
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
    if (assetType !== 'stock') {
      const q = dh?.quote || {};
      const b = dh?.bondInfo || dh?.profile || {};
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
          .map(([k, v]) => ({ label: k, value: String(v) })),
      ].filter(Boolean);
      const kvHtml = rows.length
        ? `<div class="rwb-f9-kv-grid is-materials">${rows
            .map((r) => `<div class="rwb-f9-kv-row"><span class="rwb-f9-kv-k">${escapeHtml(r.label)}</span><strong class="rwb-f9-kv-v">${escapeHtml(r.value)}</strong></div>`)
            .join('')}</div>`
        : `<div class="rwb-f9-empty">${escapeHtml(errors.profile || errors.kline || '暂无品种档案')}</div>`;
      return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>品种基础档案</h3></div>${kvHtml}</section>`;
    }
    const p = dh?.profile || {};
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
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>公司完整档案</h3></div>${kvHtml}</section>${introHtml}`;
  }

  if (tabId === 'research') {
    const rawRep = Array.isArray(dh?.research) ? dh.research : [];
    const items = rawRep.map((r) => ({
      title: String(r?.title || '机构研报'),
      meta: [r?.org_name || r?.institution || r?.publisher, r?.rating, fmtDate(r?.published_at || r?.publish_date)]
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
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><h3>机构研报汇总 <span class="rwb-f9-sec-meta">近 ${daysLoaded} 日 · 共 ${items.length} 篇</span></h3>${moreBtn}</div>${renderSubItems(
      items,
      errors.research || `近 ${daysLoaded} 日暂无机构研报记录`,
    )}${footBar}</section>`;
  }

  if (tabId === 'resonance') {
    const cards = RESONANCE_DIMS.map(
      (dim) =>
        `<div class="rwb-f9-res-card" data-f9-res-dim="${dim.id}"><div class="rwb-f9-res-head"><span class="rwb-f9-res-idx">${dim.index}</span><strong>${escapeHtml(dim.title)}</strong><span class="rwb-f9-res-tag">${escapeHtml(dim.tag)}</span></div><div class="rwb-f9-res-score-row"><span class="rwb-f9-res-score">--</span><span class="rwb-f9-res-status">量化评分待接入</span></div><p class="rwb-f9-res-factors">${escapeHtml(dim.factors)}</p></div>`,
    ).join('');
    return `<section class="rwb-f9-sub"><div class="rwb-f9-sec-head"><div class="rwb-f9-res-summary"><h3>七维共振量化评分</h3><span class="rwb-f9-res-pill">模型算法待接入 · 综合分 --</span></div><button type="button" class="rwb-f9-deep-btn" data-f9-ai="resonance">发起 AI 七维预研 ↗</button></div><div class="rwb-f9-res-grid">${cards}</div></section>`;
  }

  return '';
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
  let resModalEl = null;
  let f9Chart = null;
  let resizeObserver = null;
  let disposed = false;
  let lastPrefetchSymbol = '';

  const disposeF9Chart = () => {
    if (!f9Chart) return;
    try { f9Chart.dispose?.(); } catch { /* ignore */ }
    f9Chart = null;
  };

  const mountF9Chart = (tabId, dh) => {
    disposeF9Chart();
    if (!layer || mode !== 'f9') return;
    const echartsLib = win?.echarts || globalThis.echarts;
    if (!echartsLib?.init) return;
    const target = layer.querySelector?.('[data-f9-chart]');
    if (!target) return;
    const kind = target.getAttribute('data-f9-chart');
    const palette = readF9Palette(win, layer);
    const option = kind === 'margin'
      ? buildF9MarginChartOption(dh?.margin, palette)
      : kind === 'financials'
        ? buildF9FinancialsChartOption(dh?.financials, palette, finPeriod)
        : null;
    if (!option) return;
    try {
      f9Chart = echartsLib.init(target, null, { devicePixelRatio: win?.devicePixelRatio || 1 });
      f9Chart.setOption(option, true);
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
    if (tabId === 'overview') {
      if (lastPrefetchSymbol !== dh.symbol) {
        lastPrefetchSymbol = dh.symbol;
        if (!dh.loadedTopics?.news) safeLoadTopic('news');
        if (!dh.loadedTopics?.announcements) safeLoadTopic('announcements');
        if (!dh.loadedTopics?.holders) safeLoadTopic('holders');
      }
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

  const renderResonanceModal = (model) => {
    if (!resonanceOpen) {
      if (resModalEl) {
        resModalEl.hidden = true;
        resModalEl.innerHTML = '';
      }
      return;
    }
    const modal = ensureResModal();
    if (!modal) return;
    const cards = RESONANCE_DIMS.map(
      (dim) =>
        `<div class="rwb-f9-res-card" data-f9-res-dim="${dim.id}"><div class="rwb-f9-res-head"><span class="rwb-f9-res-idx">${dim.index}</span><strong>${escapeHtml(dim.title)}</strong><span class="rwb-f9-res-tag">${escapeHtml(dim.tag)}</span></div><div class="rwb-f9-res-score-row"><span class="rwb-f9-res-score">--</span><span class="rwb-f9-res-status">量化评分待接入</span></div><p class="rwb-f9-res-factors">${escapeHtml(dim.factors)}</p></div>`,
    ).join('');
    modal.innerHTML = `
      <div class="rwb-f9-res-dialog">
        <header class="rwb-f9-res-modal-head">
          <div class="rwb-f9-res-summary">
            <h3>七维共振量化评分</h3>
            <span class="rwb-f9-code">${escapeHtml(model.name)} ${escapeHtml(model.symbol)}</span>
            <span class="rwb-f9-res-pill">模型算法待接入 · 综合分 --</span>
          </div>
          <div class="rwb-f9-res-modal-actions">
            <button type="button" class="rwb-f9-deep-btn" data-f9-ai="resonance">发起 AI 七维预研 ↗</button>
            <button type="button" class="rwb-f9-refresh-btn" data-f9-resonance-close aria-label="关闭七维共振弹窗" title="关闭">×</button>
          </div>
        </header>
        <div class="rwb-f9-res-grid">${cards}</div>
      </div>
    `;
    modal.hidden = false;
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
      if (items.some((it) => String(it?.asset || it?.symbol || '').trim().toUpperCase() === symUpper)) {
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
    const resonanceBtnHtml = !model.assetType || model.assetType === 'stock'
      ? `<button type="button" class="rwb-f9-star-btn${resonanceOpen ? ' is-res-active' : ''}" data-f9-resonance-open aria-expanded="${resonanceOpen}" aria-haspopup="dialog" title="查看七维共振量化评估">七维共振</button>`
      : '';

    bar.innerHTML = `
      <div class="rwb-f9-identity">
        ${typeBadgeHtml}
        <strong class="rwb-f9-name">${escapeHtml(model.name)}</strong>
        <span class="rwb-f9-code">${escapeHtml(model.symbol)}</span>
        <strong class="rwb-f9-price${model.tone !== 'flat' ? ` tone-${model.tone}` : ''}">${escapeHtml(model.price)}</strong>
        ${model.change || model.changePct ? `<span class="rwb-f9-delta${model.tone !== 'flat' ? ` tone-${model.tone}` : ''}">${escapeHtml(model.change)} ${escapeHtml(model.changePct)}</span>` : ''}
        ${model.marketStamp || model.quoteDate ? `<span class="rwb-f9-stamp">${escapeHtml([model.marketStamp, model.quoteDate].filter(Boolean).join(' · '))}</span>` : ''}
      </div>
      <div class="rwb-f9-actions">
        <div class="rwb-f9-mode-switch" role="group" aria-label="看盘与深度资料切换">
          <button type="button" class="rwb-f9-mode-btn${isF5 ? ' is-active' : ''}" data-f9-mode="f5" aria-pressed="${isF5}" title="F5 看盘模式（快捷键 F5）">F5 看盘</button>
          <button type="button" class="rwb-f9-mode-btn${!isF5 ? ' is-active' : ''}" data-f9-mode="f9" aria-pressed="${!isF5}" title="F9 深度资料（快捷键 F9）">F9 深度资料</button>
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
    bar.hidden = false;
    setPinnedBodyClass(true);
  };

  const hideAll = () => {
    mode = 'f5';
    starMenuOpen = false;
    resonanceOpen = false;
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
      resModalEl.innerHTML = '';
    }
  };

  const renderUI = () => {
    if (disposed) return;
    if (!isAssetDetail()) {
      hideAll();
      return;
    }
    const dh = getSnapshot() || {};
    const route = getRoute() || {};
    const model = buildF9ViewModel(dh, route.asset || '');
    renderBar(model);
    renderResonanceModal(model);

    if (mode !== 'f9') {
      disposeF9Chart();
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

    const activeTabs = tabsForAssetType(model.assetType);
    if (!activeTabs.some((t) => t.id === activeTab)) {
      activeTab = 'overview';
    }
    const tabsHtml = activeTabs.map((t) => {
      const badge = model.badges[t.id];
      return `<button type="button" role="tab" class="rwb-f9-tab${activeTab === t.id ? ' is-active' : ''}" data-f9-tab="${t.id}" aria-selected="${activeTab === t.id}"><span>${escapeHtml(t.label)}</span>${badge ? `<em class="rwb-f9-badge">${badge}</em>` : ''}</button>`;
    }).join('');

    const bodyHtml =
      activeTab === 'overview'
        ? renderF9OverviewMarkup(model, {
            feedTab,
            loadingNews: !dh?.loadedTopics?.news && !model.recentNews.length,
            loadingAnn: !dh?.loadedTopics?.announcements && !model.recentAnnouncements.length,
          })
        : renderF9SubTabMarkup(activeTab, dh, { finPeriod });

    disposeF9Chart();
    host.innerHTML = `
      <nav class="rwb-f9-tabs" role="tablist" aria-label="F9 深度资料专题">${tabsHtml}</nav>
      <div class="rwb-f9-body">${bodyHtml}</div>
    `;
    host.hidden = false;
    positionElements();
    mountF9Chart(activeTab, dh);
    triggerTabData(activeTab, dh);
  };

  const open = (tabId = 'overview') => {
    if (disposed || !isAssetDetail()) return false;
    mode = 'f9';
    const dh = getSnapshot() || {};
    const validTabs = tabsForAssetType(dh?.assetType || getRoute()?.assetType || 'stock');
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
    const tabBtn = event.target?.closest?.('[data-f9-tab]');
    if (tabBtn) {
      const next = tabBtn.getAttribute('data-f9-tab');
      const dh = getSnapshot() || {};
      const validTabs = tabsForAssetType(dh?.assetType || getRoute()?.assetType || 'stock');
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
    if (!isAssetDetail()) return;
    if (isEditableTarget(event.target)) return;
    if (event.key === 'Escape' && resonanceOpen) {
      event.preventDefault();
      resonanceOpen = false;
      renderUI();
      return;
    }
    if (doc?.querySelector?.('dialog[open], [aria-modal="true"]')) return;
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
