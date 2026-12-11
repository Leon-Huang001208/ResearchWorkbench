/**
 * Watchlist Right-Side Preview Panel Enhancement (`.asset-wl-preview`).
 *
 * Enriches the watchlist live preview sidebar with compact, non-redundant
 * institutional modules without modifying React's compiled shell bundle:
 *  1. Header board/industry pill + lightweight F9 shortcut beside 进入详情
 *  2. Horizontal intraday candle (deduplicating 今开/最高/最低) + 60D chart legend with percentile
 *  3. 6 high-frequency liquidity & valuation KPIs + compact multi-period return strip
 *  4. Expanded 3-in-1 tabbed intel strip (资讯 / 公告 / 资金) with mini net-inflow bars
 */

import { escapeHTML as e } from './markdown.mjs';
import { cleanSecurityName } from './asset-datahub.mjs';
import { assetHref } from './asset-navigation.mjs';

const BOARD_LABELS = {
  main: '主板',
  star: '科创板',
  chinext: '创业板',
  beijing: '北交所',
};

const SAFE_URL_RE = /^https?:\/\//i;

function toFinite(val) {
  if (val === null || val === undefined || val === '') return null;
  const n = Number(val);
  return Number.isFinite(n) ? n : null;
}

function fmtPrice(v) {
  const n = toFinite(v);
  return n === null ? '—' : n.toFixed(2);
}

function fmtRatio(v) {
  const n = toFinite(v);
  return n === null ? '—' : n.toFixed(2);
}

function fmtPct(v, signed = false) {
  const n = toFinite(v);
  if (n === null) return { text: '—', tone: '' };
  const prefix = signed && n > 0 ? '+' : '';
  const tone = signed ? (n > 0 ? 'tone-up' : n < 0 ? 'tone-down' : '') : '';
  return { text: `${prefix}${n.toFixed(2)}%`, tone };
}

function fmtMoney(v) {
  const n = toFinite(v);
  if (n === null) return '—';
  const abs = Math.abs(n);
  if (abs >= 1e8) return `${(n / 1e8).toFixed(abs >= 1e10 ? 0 : 2)}亿`;
  if (abs >= 1e4) return `${(n / 1e4).toFixed(1)}万`;
  return n.toFixed(0);
}

function fmtShortDate(raw) {
  const s = String(raw || '').trim();
  const ymd = s.match(/\d{4}[-/.](\d{1,2})[-/.](\d{1,2})/);
  if (ymd) return `${ymd[1].padStart(2, '0')}-${ymd[2].padStart(2, '0')}`;
  const md = s.match(/(?:^|\D)(\d{1,2})[-/.](\d{1,2})(?:\D|$)/);
  return md ? `${md[1].padStart(2, '0')}-${md[2].padStart(2, '0')}` : s.slice(0, 10);
}

export function computeBarPeriodStats(bars = [], livePrice = null) {
  const closes = (Array.isArray(bars) ? bars : [])
    .map((b) => ({
      close: toFinite(b?.close),
      high: toFinite(b?.high ?? b?.close),
      low: toFinite(b?.low ?? b?.close),
    }))
    .filter((b) => b.close !== null && b.close > 0);
  if (!closes.length) {
    return { ret5d: null, ret20d: null, low60: null, high60: null, pct60: null };
  }
  const latest = toFinite(livePrice) ?? closes.at(-1).close;
  const base5 = closes.length >= 6 ? closes.at(-6).close : closes.length >= 2 ? closes[0].close : null;
  const base20 = closes.length >= 21 ? closes.at(-21).close : closes.length >= 10 ? closes[0].close : null;
  const ret5d = base5 && base5 > 0 ? ((latest - base5) / base5) * 100 : null;
  const ret20d = base20 && base20 > 0 ? ((latest - base20) / base20) * 100 : null;

  const window60 = closes.slice(-60);
  const lows = window60.map((b) => b.low).filter((v) => v !== null);
  const highs = window60.map((b) => b.high).filter((v) => v !== null);
  if (latest !== null) {
    lows.push(latest);
    highs.push(latest);
  }
  const low60 = lows.length ? Math.min(...lows) : null;
  const high60 = highs.length ? Math.max(...highs) : null;
  const pct60 =
    low60 !== null && high60 !== null && high60 > low60 && latest !== null
      ? Math.max(0, Math.min(100, Math.round(((latest - low60) / (high60 - low60)) * 100)))
      : null;

  return { ret5d, ret20d, low60, high60, pct60 };
}

/**
 * Render an intuitive horizontal intraday candlestick:
 *   `低 76.36  ───[━━━●]───  高 77.09`
 * Thin grey wick = full day [low, high]; colored thick body = [open → price]
 * (red `is-up` when price >= open, green `is-down` when price < open).
 */
export function buildHorizontalCandleHTML({ low, high, open, price } = {}) {
  const l = toFinite(low);
  const h = toFinite(high);
  const p = toFinite(price);
  const o = toFinite(open);
  if (l === null || h === null || p === null || h <= l) return '';
  const clamp = (v) => Math.max(0, Math.min(100, v));
  const pricePct = clamp(((p - l) / (h - l)) * 100);
  const openVal = o !== null && o > 0 ? o : p;
  const openPct = clamp(((openVal - l) / (h - l)) * 100);
  const bodyLeft = Math.min(openPct, pricePct);
  const bodyWidth = Math.max(1.5, Math.abs(pricePct - openPct));
  const tone = p > openVal ? 'is-up' : p < openVal ? 'is-down' : 'is-flat';
  const summaryText = o !== null && o > 0 ? `开 ${o.toFixed(2)} → 现 ${p.toFixed(2)}` : `现 ${p.toFixed(2)}`;
  const ariaLabel = `今日波动，最低 ${l.toFixed(2)}，最高 ${h.toFixed(2)}，${summaryText}`;
  return `
    <div class="rwb-wlp-candle" aria-label="${e(ariaLabel)}">
      <div class="rwb-wlp-candle-head">
        <span>今日波动</span>
        <span class="rwb-wlp-candle-flow ${tone}">${e(summaryText)}</span>
      </div>
      <div class="rwb-wlp-candle-row">
        <span class="rwb-wlp-candle-end">低 ${e(l.toFixed(2))}</span>
        <div class="rwb-wlp-candle-track">
          <i class="rwb-wlp-candle-wick" aria-hidden="true"></i>
          <i class="rwb-wlp-candle-body ${tone}" style="left:${bodyLeft.toFixed(1)}%;width:${bodyWidth.toFixed(1)}%" title="${e(summaryText)}"></i>
          ${o !== null && o > 0 ? `<b class="rwb-wlp-candle-open" style="left:${openPct.toFixed(1)}%" title="今开 ${e(o.toFixed(2))}"></b>` : ''}
          <em class="rwb-wlp-candle-dot ${tone}" style="left:${pricePct.toFixed(1)}%" title="现价 ${e(p.toFixed(2))}"></em>
        </div>
        <span class="rwb-wlp-candle-end">高 ${e(h.toFixed(2))}</span>
      </div>
    </div>
  `;
}

/**
 * Render a compact intraday timeshare mini-chart SVG (price + amber VWAP + prevClose dashed line + volume bars)
 * matching the 280×104 footprint of the 60D preview chart.
 */
export function buildMiniTimeshareSVG(timeline, { loading = false } = {}) {
  const points = Array.isArray(timeline?.points) ? timeline.points : [];
  const valid = points.filter((p) => p && toFinite(p.close) !== null);
  if (valid.length < 2) {
    if (loading) {
      return '<div class="rwb-wlp-ts-empty rwb-inline-skel-chart" role="status" aria-label="正在加载当日分时"><span class="rwb-skel-bar rwb-wlp-ts-skel"></span></div>';
    }
    return '<div class="rwb-wlp-ts-empty">暂无当日分时数据</div>';
  }
  const prevClose = toFinite(timeline?.prevClose) ?? toFinite(valid[0].dayPrevClose) ?? toFinite(valid[0].open) ?? valid[0].close;
  const totalSlots = Math.max(241, points.length);
  const prices = valid.map((p) => p.close);
  const avgs = valid.map((p) => toFinite(p.avg)).filter((v) => v !== null);
  const hi = Math.max(...prices, ...avgs, prevClose);
  const lo = Math.min(...prices, ...avgs, prevClose);
  const maxDelta = Math.max(Math.abs(hi - prevClose), Math.abs(prevClose - lo), prevClose * 0.005, 0.01);
  const minYVal = prevClose - maxDelta;
  const maxYVal = prevClose + maxDelta;
  const span = Math.max(maxYVal - minYVal, 1e-6);

  const w = 280;
  const h = 104;
  const padX = 2;
  const padTop = 5;
  const plotH = 66;
  const volTop = 76;
  const volH = 24;
  const stepX = (w - padX * 2) / Math.max(1, totalSlots - 1);
  const yFor = (val) => padTop + plotH - ((val - minYVal) / span) * plotH;

  const pricePts = [];
  const avgPts = [];
  const vols = [];
  for (let i = 0; i < points.length; i += 1) {
    const pt = points[i];
    if (!pt || toFinite(pt.close) === null) continue;
    const x = padX + i * stepX;
    pricePts.push({ x, y: yFor(pt.close), close: pt.close });
    const avg = toFinite(pt.avg);
    if (avg !== null) avgPts.push({ x, y: yFor(avg) });
    vols.push({ x, vol: Math.max(0, toFinite(pt.volume) ?? 0), dir: pt.dir ?? 0 });
  }
  const linePath = pricePts.map((p, idx) => `${idx === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
  const areaPath = `${linePath} L${pricePts.at(-1).x.toFixed(1)},${(padTop + plotH).toFixed(1)} L${pricePts[0].x.toFixed(1)},${(padTop + plotH).toFixed(1)} Z`;
  const avgPath = avgPts.map((p, idx) => `${idx === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
  const prevY = yFor(prevClose);

  const maxVol = Math.max(...vols.map((v) => v.vol), 1);
  const barW = Math.max(0.8, Math.min(2.2, stepX * 0.72));
  const volBars = vols
    .filter((v) => v.vol > 0)
    .map((v) => {
      const bh = Math.max(1, (v.vol / maxVol) * volH);
      const y = volTop + volH - bh;
      return `<rect x="${(v.x - barW / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" class="${v.dir >= 0 ? 'is-up' : 'is-down'}"/>`;
    })
    .join('');

  const lastClose = valid.at(-1).close;
  const toneCls = lastClose > prevClose ? 'tone-up' : lastClose < prevClose ? 'tone-down' : '';
  const hiActual = Math.max(...prices);
  const loActual = Math.min(...prices);
  const lastTime = String(valid.at(-1)?.hhmm || '15:00');

  return `
    <div class="rwb-wlb-minichart rwb-wlp-ts-chart ${toneCls}">
      <div class="rwb-wlb-minichart-meta">
        <span>高 ${e(hiActual.toFixed(2))}</span>
        <span>09:30 ~ ${e(lastTime)} · 昨收 ${e(prevClose.toFixed(2))}</span>
        <span>低 ${e(loActual.toFixed(2))}</span>
      </div>
      <svg class="rwb-wlb-minichart-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-label="当日分时与均价走势图">
        <line class="rwb-wlp-ts-prev" x1="${padX}" y1="${prevY.toFixed(1)}" x2="${w - padX}" y2="${prevY.toFixed(1)}"/>
        <path class="rwb-wlb-area" d="${areaPath}"/>
        ${avgPath ? `<path class="rwb-wlp-ts-avg" d="${avgPath}"/>` : ''}
        <path class="rwb-wlb-line" d="${linePath}"/>
        <g class="rwb-wlb-vols">${volBars}</g>
      </svg>
    </div>
  `;
}

export function createWatchlistPreviewController({
  doc = globalThis.document,
  getQuotes = () => ({}),
  getExtended = () => ({}),
  getPreviewBars = () => ({ symbol: '', bars: [] }),
  getPreviewTimeshare = () => ({ symbol: '', timeline: null, loading: false }),
  getPreviewIntel = () => ({}),
  requestExtended = async () => {},
  requestPreviewKline = async () => {},
  requestPreviewTimeshare = async () => {},
  requestIntel = async () => {},
  onOpenDetail = (sym, topic) => {
    if (globalThis.location) globalThis.location.hash = assetHref(sym, 'stock', topic);
  },
  onAskAI = () => {},
} = {}) {
  let activeTab = 'news'; // 'news' | 'announcements' | 'fundFlow'
  let chartMode = 'kline'; // 'kline' | 'timeshare'
  let lastRoot = null;
  let lastActiveSymbol = '';
  let lastRequestedExtSym = '';
  let lastRequestedKlineSym = '';
  let lastRequestedKlineTs = 0;
  let lastRequestedTsSym = '';
  let lastRequestedIntelKey = '';
  let applying = false;
  const lastPriceBySymbol = new Map();
  const flashTimers = new WeakMap();
  const observedAsides = new WeakSet();
  const observers = new Set();

  function activePreviewHead(aside) {
    const boardPane = aside?.querySelector?.('.rwb-wlp-board-preview');
    if (boardPane && !boardPane.hidden) {
      return boardPane.querySelector?.('.asset-wl-preview-head') || null;
    }
    return aside?.querySelector?.('.asset-wl-preview-head') || null;
  }

  function readActiveSymbol(aside) {
    const head = activePreviewHead(aside);
    const codeEl = head?.querySelector?.('.asset-recent-code');
    const sym = String(codeEl?.textContent || '').trim().toUpperCase();
    return /^[0-9A-Z._-]{4,16}$/.test(sym) ? sym : '';
  }

  function readActiveName(aside) {
    const head = activePreviewHead(aside);
    const nameEl = head?.querySelector?.('strong');
    const cleaned = cleanSecurityName(nameEl?.textContent || '');
    if (nameEl && cleaned && nameEl.textContent !== cleaned) {
      nameEl.textContent = cleaned;
    }
    return cleaned;
  }

  function renderIntelBody(sym, intel) {
    const loading = Boolean(intel?.[`${activeTab}Loading`]);
    const loaded = Boolean(intel?.[`${activeTab}Loaded`]);
    const rows = Array.isArray(intel?.[activeTab]) ? intel[activeTab] : [];

    if (loading && !rows.length) {
      return '<div class="rwb-inline-skel-rows rwb-wlp-skel" role="status" aria-label="正在读取最新数据"><span class="rwb-skel-bar" style="width:94%"></span><span class="rwb-skel-bar" style="width:76%"></span><span class="rwb-skel-bar" style="width:86%"></span></div>';
    }

    if (activeTab === 'fundFlow') {
      const recent = rows
        .map((r) => ({
          date: fmtShortDate(r?.date || r?.trade_date),
          net: toFinite(r?.main_force_inflow ?? r?.main_net_inflow ?? r?.net_inflow ?? r?.main_inflow),
        }))
        .filter((r) => r.net !== null)
        .slice(-5);
      if (!recent.length) {
        return `<div class="rwb-wlp-empty">${loaded ? '暂无主力资金流向数据' : '切换到此页签自动加载'}</div>`;
      }
      const maxAbs = Math.max(...recent.map((r) => Math.abs(r.net)), 1);
      return `<div class="rwb-wlp-flow-list">${recent
        .map((r) => {
          const pct = Math.min(100, Math.max(8, Math.round((Math.abs(r.net) / maxAbs) * 100)));
          const tone = r.net > 0 ? 'tone-up' : r.net < 0 ? 'tone-down' : '';
          const sign = r.net > 0 ? '+' : '';
          return `<div class="rwb-wlp-flow-row"><span class="rwb-wlp-date">${e(r.date)}</span><span class="rwb-wlp-flow-track" aria-hidden="true"><i class="${tone}" style="width:${pct}%"></i></span><strong class="rwb-wlp-flow-val ${tone}">${e(sign + fmtMoney(r.net))}</strong></div>`;
        })
        .join('')}</div>`;
    }

    const items = rows.slice(0, 6);
    if (!items.length) {
      if (!loaded) {
        return `<div class="rwb-inline-skel-rows rwb-wlp-skel" role="status" aria-label="${activeTab === 'news' ? '正在读取个股资讯' : '正在读取公司公告'}"><span class="rwb-skel-bar" style="width:94%"></span><span class="rwb-skel-bar" style="width:78%"></span><span class="rwb-skel-bar" style="width:86%"></span></div>`;
      }
      return `<div class="rwb-wlp-empty">${activeTab === 'news' ? '近期暂无个股资讯' : '近期暂无公司公告'}</div>`;
    }
    return `<div class="rwb-wlp-feed">${items
      .map((item) => {
        const title = String(item?.title || item?.headline || '').trim() || '未命名条目';
        const date = fmtShortDate(item?.date || item?.published_at || item?.publish_time || item?.time);
        const rawHref = String(item?.url || item?.href || '').trim();
        const safeHref = SAFE_URL_RE.test(rawHref) ? rawHref : '';
        const titleHtml = safeHref
          ? `<a class="rwb-wlp-feed-title" href="${e(safeHref)}" target="_blank" rel="noopener noreferrer" data-tooltip="${e(title)}">${e(title)}</a>`
          : `<span class="rwb-wlp-feed-title" data-tooltip="${e(title)}">${e(title)}</span>`;
        return `<div class="rwb-wlp-feed-row"><span class="rwb-wlp-date">${e(date)}</span>${titleHtml}</div>`;
      })
      .join('')}</div>`;
  }

  function renderIntoAside(aside) {
    if (!aside || applying) return false;
    const sym = readActiveSymbol(aside);
    lastActiveSymbol = sym;
    const existingBox = aside.querySelector?.('.rwb-wlp-ext');
    if (!sym) {
      existingBox?.remove?.();
      return false;
    }

    applying = true;
    try {
      const name = readActiveName(aside) || sym;
      const quotes = getQuotes() || {};
      const extended = getExtended() || {};
      const preview = getPreviewBars() || { symbol: '', bars: [] };
      const intelMap = getPreviewIntel() || {};

      const q = quotes[sym] || {};
      const ext = extended[sym] || {};
      const intel = intelMap[sym] || {};
      const livePrice = toFinite(q.close ?? q.price ?? ext.price);

      // Brief subtle tick flash when live price updates on the same symbol
      if (livePrice !== null) {
        const prevPrice = lastPriceBySymbol.get(sym);
        lastPriceBySymbol.set(sym, livePrice);
        if (prevPrice !== undefined && prevPrice !== livePrice) {
          const priceEl = aside.querySelector?.('.rwb-wlp-board-preview:not([hidden]) .asset-rail-price') || aside.querySelector?.('.asset-rail-price');
          if (priceEl?.classList) {
            const cls = livePrice > prevPrice ? 'rwb-tick-up' : 'rwb-tick-down';
            priceEl.classList.remove('rwb-tick-up', 'rwb-tick-down');
            priceEl.classList.add(cls);
            const prevTimer = flashTimers.get(priceEl);
            if (prevTimer) globalThis.clearTimeout?.(prevTimer);
            flashTimers.set(
              priceEl,
              globalThis.setTimeout?.(() => {
                priceEl.classList?.remove?.('rwb-tick-up', 'rwb-tick-down');
                flashTimers.delete(priceEl);
              }, 700),
            );
          }
        }
      }
      const bars = preview.symbol === sym && Array.isArray(preview.bars) && preview.bars.length
        ? preview.bars
        : Array.isArray(ext.sparkline)
          ? ext.sparkline.map((c) => ({ close: c }))
          : [];
      const stats = computeBarPeriodStats(bars, livePrice);

      // 1. Header compact tag (board / industry) + lightweight F9 shortcut beside 进入详情
      const head = activePreviewHead(aside);
      const headGroup = head?.querySelector?.('div') || head?.children?.[0] || null;
      const boardText = BOARD_LABELS[String(ext.board || '').toLowerCase()] || '';
      const industryText = String(ext.industry || '').trim();
      const tagText = [boardText, industryText].filter(Boolean).join(' · ');
      if (headGroup) {
        let tagEl = headGroup.querySelector?.('.rwb-wlp-tag');
        if (tagText) {
          if (!tagEl) {
            tagEl = doc.createElement('span');
            tagEl.className = 'rwb-wlp-tag';
            headGroup.appendChild(tagEl);
          }
          if (tagEl.textContent !== tagText) tagEl.textContent = tagText;
        } else if (tagEl) {
          tagEl.remove();
        }
      }
      if (head) {
        let f9Btn = head.querySelector?.('.rwb-wlp-head-f9');
        if (!f9Btn) {
          f9Btn = doc.createElement('button');
          f9Btn.type = 'button';
          f9Btn.className = 'rwb-wlp-head-f9';
          f9Btn.textContent = 'F9';
          f9Btn.setAttribute?.('data-wlp-topic', 'overview');
          f9Btn.setAttribute?.('title', '进入 F9 深度资料');
          f9Btn.addEventListener?.('click', () => {
            const curSym = readActiveSymbol(aside);
            if (curSym) onOpenDetail(curSym, 'overview');
          });
          const detailLink = head.querySelector?.('.asset-rail-link');
          if (detailLink && head.insertBefore) head.insertBefore(f9Btn, detailLink);
          else head.appendChild?.(f9Btn);
        }
      }

      // 1b. Replace native `.asset-wl-range` with intuitive horizontal intraday candle,
      //     deduplicate repeated 今开/最高/最低 rows in native kv grid, and merge 60D percentile into chart legend.
      const boardPane = aside.querySelector?.('.rwb-wlp-board-preview');
      const isNativePreview = !(boardPane && !boardPane.hidden);
      if (isNativePreview) {
        const rangeBox = aside.querySelector?.('.asset-wl-range');
        const existingCandle = aside.querySelector?.('.rwb-wlp-candle-host');
        let candleActive = false;
        if (rangeBox && !rangeBox.hidden) {
          const candleHtml = buildHorizontalCandleHTML({
            low: q.low,
            high: q.high,
            open: q.open,
            price: livePrice,
          });
          if (candleHtml) {
            candleActive = true;
            rangeBox.classList?.add?.('rwb-candle-replaced');
            let host = existingCandle;
            if (!host) {
              host = doc.createElement('div');
              host.className = 'rwb-wlp-candle-host';
              if (rangeBox.nextSibling && rangeBox.parentNode?.insertBefore) {
                rangeBox.parentNode.insertBefore(host, rangeBox.nextSibling);
              } else {
                rangeBox.parentNode?.appendChild?.(host);
              }
            }
            if (host.innerHTML !== candleHtml) host.innerHTML = candleHtml;
          } else {
            rangeBox.classList?.remove?.('rwb-candle-replaced');
            existingCandle?.remove?.();
          }
        } else {
          existingCandle?.remove?.();
        }
        const nativeKv = aside.querySelector?.('.asset-wl-preview-kv');
        if (nativeKv?.querySelectorAll) {
          for (const kvRow of nativeKv.querySelectorAll('.asset-rail-kv-row')) {
            const label = String(kvRow.querySelector?.('.asset-rail-k')?.textContent || '').trim();
            const dup = candleActive && (label === '今开' || label === '最高' || label === '最低');
            kvRow.classList?.toggle?.('rwb-kv-deduped', dup);
          }
        }
        const chartBox = aside.querySelector?.('.asset-wl-chart-box') || aside.querySelector?.('.asset-wl-chart-empty');
        const chartParent = chartBox?.parentNode || null;
        if (chartBox && chartParent && !chartBox.hidden) {
          let chartLegend = chartParent.querySelector?.(':scope > .rwb-wlp-chart-legend') || aside.querySelector?.('.rwb-wlp-chart-legend');
          if (!chartLegend) {
            chartLegend = doc.createElement('div');
            chartLegend.className = 'rwb-wlp-chart-legend';
            chartLegend.addEventListener?.('click', (event) => {
              const modeBtn = event.target?.closest?.('[data-wlp-chart-mode]');
              if (!modeBtn) return;
              const nextMode = modeBtn.dataset.wlpChartMode;
              if (nextMode && nextMode !== chartMode) {
                chartMode = nextMode;
                lastRequestedTsSym = '';
                renderIntoAside(aside);
              }
            });
          }
          if (chartLegend.nextSibling !== chartBox && chartParent.insertBefore) {
            chartParent.insertBefore(chartLegend, chartBox);
          }
          const supportsTs = /\.(SH|SZ|BJ)$/i.test(sym) && !/^(11|12|13|16|50)/.test(sym);
          const effectiveMode = supportsTs && chartMode === 'timeshare' ? 'timeshare' : 'kline';
          const barCount = bars.length >= 2 ? Math.min(60, bars.length) : 60;
          const pctBadge = stats.pct60 !== null ? ` · 分位 ${stats.pct60}%` : '';
          const modeSwitchHtml = supportsTs
            ? `<span class="rwb-wlp-chart-switch" role="tablist" aria-label="预览图表切换"><button type="button" role="tab" aria-selected="${effectiveMode === 'timeshare'}" data-wlp-chart-mode="timeshare">分时</button><button type="button" role="tab" aria-selected="${effectiveMode === 'kline'}" data-wlp-chart-mode="kline">近${barCount}日${e(pctBadge)}</button></span>`
            : `<span class="rwb-wlp-chart-title">近${barCount}日线${e(pctBadge)}</span>`;
          const keysHtml = effectiveMode === 'timeshare'
            ? `<span class="rwb-wlp-chart-keys"><span class="rwb-wlp-chart-key"><i class="rwb-wlp-leg-avg" aria-hidden="true"></i>均价</span><span class="rwb-wlp-chart-key"><i class="rwb-wlp-leg-vol" aria-hidden="true"></i>成交量</span></span>`
            : `<span class="rwb-wlp-chart-keys"><span class="rwb-wlp-chart-key"><i class="rwb-wlp-leg-ma" aria-hidden="true"></i>MA5</span><span class="rwb-wlp-chart-key"><i class="rwb-wlp-leg-vol" aria-hidden="true"></i>成交量</span></span>`;
          const nextChartHtml = `${modeSwitchHtml}${keysHtml}`;
          if (chartLegend.innerHTML !== nextChartHtml) chartLegend.innerHTML = nextChartHtml;

          let tsHost = chartParent.querySelector?.(':scope > .rwb-wlp-ts-host') || aside.querySelector?.('.rwb-wlp-ts-host');
          if (effectiveMode === 'timeshare') {
            chartBox.classList?.add?.('rwb-ts-replaced');
            const tsState = getPreviewTimeshare() || { symbol: '', timeline: null, loading: false };
            const tsTimeline = tsState.symbol === sym ? tsState.timeline : null;
            const tsLoading = tsState.symbol === sym ? Boolean(tsState.loading) : true;
            if (!tsHost) {
              tsHost = doc.createElement('div');
              tsHost.className = 'rwb-wlp-ts-host';
            }
            if (chartBox.nextSibling !== tsHost && chartParent.insertBefore) {
              chartParent.insertBefore(tsHost, chartBox.nextSibling);
            }
            const tsHtml = buildMiniTimeshareSVG(tsTimeline, { loading: tsLoading });
            if (tsHost.innerHTML !== tsHtml) tsHost.innerHTML = tsHtml;
            if (sym !== lastRequestedTsSym) {
              lastRequestedTsSym = sym;
              void Promise.resolve(requestPreviewTimeshare(sym)).then(() => {
                if (aside.isConnected !== false) renderIntoAside(aside);
              });
            }
          } else {
            chartBox.classList?.remove?.('rwb-ts-replaced');
            tsHost?.remove?.();
            // Self-heal when React shows skeleton because shared previewSymbol drifted (e.g. after visiting a board tab)
            // or a previous kline fetch returned empty.
            const previewMissing =
              preview?.symbol !== sym || !(Array.isArray(preview?.bars) && preview.bars.length >= 2);
            if (previewMissing) {
              const now = Date.now();
              if (sym !== lastRequestedKlineSym || now - lastRequestedKlineTs >= 6000) {
                lastRequestedKlineSym = sym;
                lastRequestedKlineTs = now;
                void Promise.resolve(requestPreviewKline(sym));
              }
            }
            // Unify 60D high/low labels in `.asset-wl-chart-bounds` with high60/low60 so range percentile matches chart extrema.
            const metaSpans = chartBox.querySelector?.('.asset-wl-chart-bounds')?.querySelectorAll?.('span');
            if (metaSpans && metaSpans.length >= 3 && stats.high60 !== null && stats.low60 !== null) {
              const hiTxt = `高 ${stats.high60.toFixed(2)}`;
              const loTxt = `低 ${stats.low60.toFixed(2)}`;
              if (metaSpans[0].textContent !== hiTxt) metaSpans[0].textContent = hiTxt;
              if (metaSpans[2].textContent !== loTxt) metaSpans[2].textContent = loTxt;
            }
          }
        }
      } else {
        aside.querySelector?.('.rwb-wlp-candle-host')?.remove?.();
        aside.querySelector?.(':scope > .rwb-wlp-chart-legend')?.remove?.();
        aside.querySelector?.(':scope > .rwb-wlp-ts-host')?.remove?.();
        const boardChart = aside.querySelector?.('.rwb-wlp-board-preview .rwb-wlb-minichart');
        if (boardChart) {
          const supportsTs = /\.(SH|SZ|BJ)$/i.test(sym) && !/^(11|12|13|16|50)/.test(sym);
          const effectiveMode = supportsTs && chartMode === 'timeshare' ? 'timeshare' : 'kline';
          const legend = boardChart.querySelector?.('.rwb-wlp-chart-legend');
          if (legend && supportsTs) {
            if (!legend.dataset?.tsBound) {
              if (legend.dataset) legend.dataset.tsBound = '1';
              legend.addEventListener?.('click', (event) => {
                const modeBtn = event.target?.closest?.('[data-wlp-chart-mode]');
                if (!modeBtn) return;
                const nextMode = modeBtn.dataset.wlpChartMode;
                if (nextMode && nextMode !== chartMode) {
                  chartMode = nextMode;
                  lastRequestedTsSym = '';
                  renderIntoAside(aside);
                }
              });
            }
            const titleText = legend.dataset?.klineTitle || legend.querySelector?.('.rwb-wlp-chart-title')?.textContent || '近60日线';
            if (legend.dataset && !legend.dataset.klineTitle) legend.dataset.klineTitle = titleText;
            const nextLegendHtml = `<span class="rwb-wlp-chart-switch" role="tablist" aria-label="预览图表切换"><button type="button" role="tab" aria-selected="${effectiveMode === 'timeshare'}" data-wlp-chart-mode="timeshare">分时</button><button type="button" role="tab" aria-selected="${effectiveMode === 'kline'}" data-wlp-chart-mode="kline">${e(titleText.replace(/日线/, '日'))}</button></span><span class="rwb-wlp-chart-keys">${effectiveMode === 'timeshare' ? '<span class="rwb-wlp-chart-key"><i class="rwb-wlp-leg-avg" aria-hidden="true"></i>均价</span>' : '<span class="rwb-wlp-chart-key"><i class="rwb-wlp-leg-ma" aria-hidden="true"></i>MA5</span>'}<span class="rwb-wlp-chart-key"><i class="rwb-wlp-leg-vol" aria-hidden="true"></i>成交量</span></span>`;
            if (legend.innerHTML !== nextLegendHtml) legend.innerHTML = nextLegendHtml;
          }
          let tsHost = boardChart.querySelector?.('.rwb-wlp-ts-host');
          if (effectiveMode === 'timeshare') {
            boardChart.classList?.add?.('rwb-ts-replaced');
            const tsState = getPreviewTimeshare() || { symbol: '', timeline: null, loading: false };
            const tsTimeline = tsState.symbol === sym ? tsState.timeline : null;
            const tsLoading = tsState.symbol === sym ? Boolean(tsState.loading) : true;
            if (!tsHost) {
              tsHost = doc.createElement('div');
              tsHost.className = 'rwb-wlp-ts-host';
              boardChart.appendChild(tsHost);
            }
            const tsHtml = buildMiniTimeshareSVG(tsTimeline, { loading: tsLoading });
            if (tsHost.innerHTML !== tsHtml) tsHost.innerHTML = tsHtml;
            if (sym !== lastRequestedTsSym) {
              lastRequestedTsSym = sym;
              void Promise.resolve(requestPreviewTimeshare(sym)).then(() => {
                if (aside.isConnected !== false) renderIntoAside(aside);
              });
            }
          } else {
            boardChart.classList?.remove?.('rwb-ts-replaced');
            tsHost?.remove?.();
          }
        }
      }

      // Ensure our single container sits cleanly at the end of `.asset-wl-preview`.
      let container = existingBox;
      if (!container) {
        container = doc.createElement('div');
        container.className = 'rwb-wlp-ext';
        container.addEventListener?.('click', (event) => {
          const tabBtn = event.target?.closest?.('[data-wlp-tab]');
          if (tabBtn) {
            const nextTab = tabBtn.dataset.wlpTab;
            if (nextTab && nextTab !== activeTab) {
              activeTab = nextTab;
              lastRequestedIntelKey = '';
              renderIntoAside(aside);
            }
            return;
          }
          const navBtn = event.target?.closest?.('[data-wlp-topic]');
          if (navBtn) {
            const curSym = readActiveSymbol(aside);
            if (curSym) onOpenDetail(curSym, navBtn.dataset.wlpTopic);
            return;
          }
          const aiBtn = event.target?.closest?.('[data-wlp-ai]');
          if (aiBtn) {
            const curSym = readActiveSymbol(aside);
            const curName = readActiveName(aside) || curSym;
            const curQuote = (getQuotes() || {})[curSym] || {};
            const curExt = (getExtended() || {})[curSym] || {};
            const priceTxt = fmtPrice(curQuote.close ?? curQuote.price);
            const peTxt = fmtRatio(curExt.pe_dynamic);
            const pbTxt = fmtRatio(curExt.pb);
            onAskAI({
              symbol: curSym,
              name: curName,
              prompt: `请结合最新行情与基本面，快速诊断 ${curName}（${curSym}）：当前价 ${priceTxt}，PE(动) ${peTxt}，PB ${pbTxt}，从趋势位置、估值性价比与近期催化三方面给出精炼结论。`,
            });
          }
        });
        aside.appendChild(container);
      }

      const ret5 = fmtPct(stats.ret5d, true);
      const ret20 = fmtPct(stats.ret20d, true);
      const ret60 = fmtPct(ext.change_60d_pct, true);
      const retYtd = fmtPct(ext.change_ytd_pct, true);
      const turnover = fmtPct(ext.turnover_rate_pct, false);

      const kvRows = [
        { k: '换手率', v: turnover.text, cls: '' },
        { k: '量比', v: fmtRatio(ext.volume_ratio), cls: '' },
        { k: '总市值', v: fmtMoney(ext.total_market_cap), cls: '' },
        { k: '流通市值', v: fmtMoney(ext.float_market_cap), cls: '' },
        { k: 'PE(动)', v: fmtRatio(ext.pe_dynamic), cls: '' },
        { k: 'PB', v: fmtRatio(ext.pb), cls: '' },
      ];

      const moreTopic = activeTab === 'news' ? 'news' : activeTab === 'announcements' ? 'announcements' : 'capital';
      const nextHtml = `
        <div class="asset-rail-kv rwb-wlp-kv-ext">
          ${kvRows.map((r) => `<div class="asset-rail-kv-row"><span class="asset-rail-k">${r.k}</span><strong class="asset-rail-v${r.cls ? ` ${r.cls}` : ''}">${e(r.v)}</strong></div>`).join('')}
        </div>
        <div class="rwb-wlp-perf-block">
          <div class="rwb-wlp-perf-grid" aria-label="多周期涨跌幅">
            <div class="rwb-wlp-perf-item"><span>5日</span><strong class="${ret5.tone}">${e(ret5.text)}</strong></div>
            <div class="rwb-wlp-perf-item"><span>20日</span><strong class="${ret20.tone}">${e(ret20.text)}</strong></div>
            <div class="rwb-wlp-perf-item"><span>60日</span><strong class="${ret60.tone}">${e(ret60.text)}</strong></div>
            <div class="rwb-wlp-perf-item"><span>年初至今</span><strong class="${retYtd.tone}">${e(retYtd.text)}</strong></div>
          </div>
        </div>
        <div class="rwb-wlp-intel-block">
          <div class="rwb-wlp-intel-head">
            <div class="rwb-wlp-tabs" role="tablist" aria-label="标的快览动态">
              <button type="button" role="tab" aria-selected="${activeTab === 'news'}" data-wlp-tab="news">资讯</button>
              <button type="button" role="tab" aria-selected="${activeTab === 'announcements'}" data-wlp-tab="announcements">公告</button>
              <button type="button" role="tab" aria-selected="${activeTab === 'fundFlow'}" data-wlp-tab="fundFlow">资金</button>
            </div>
            <button type="button" class="rwb-wlp-more" data-wlp-topic="${moreTopic}">更多 →</button>
          </div>
          <div class="rwb-wlp-intel-body">${renderIntelBody(sym, intel)}</div>
        </div>
      `;

      if (container.innerHTML !== nextHtml) {
        container.innerHTML = nextHtml;
      }

      // Lazy fetch extended snapshot/profile & active intel tab for current preview symbol.
      if (sym !== lastRequestedExtSym) {
        lastRequestedExtSym = sym;
        void requestExtended([sym], { needMarketSnapshot: true, needProfile: true });
      }
      const intelKey = `${sym}:${activeTab}`;
      if (intelKey !== lastRequestedIntelKey) {
        lastRequestedIntelKey = intelKey;
        void requestIntel(sym, activeTab);
      }

      return true;
    } finally {
      applying = false;
    }
  }

  function observeAside(aside) {
    if (!aside || observedAsides.has(aside) || typeof globalThis.MutationObserver !== 'function') return;
    observedAsides.add(aside);
    let scheduled = false;
    const mo = new globalThis.MutationObserver(() => {
      if (applying || scheduled || aside.isConnected === false) return;
      scheduled = true;
      const run = () => {
        scheduled = false;
        if (aside.isConnected !== false) renderIntoAside(aside);
      };
      if (typeof globalThis.requestAnimationFrame === 'function') globalThis.requestAnimationFrame(run);
      else Promise.resolve().then(run);
    });
    mo.observe(aside, { childList: true, subtree: true, characterData: true });
    observers.add(mo);
  }

  function scan(root = doc) {
    lastRoot = root;
    if (!root || typeof root.querySelectorAll !== 'function') return 0;
    let count = 0;
    for (const aside of root.querySelectorAll('aside.asset-wl-preview')) {
      observeAside(aside);
      if (renderIntoAside(aside)) count += 1;
    }
    return count;
  }

  function dispose() {
    for (const mo of observers) mo.disconnect();
    observers.clear();
    if (lastRoot?.querySelectorAll) {
      for (const node of lastRoot.querySelectorAll('.rwb-wlp-ext, .rwb-wlp-tag, .rwb-wlp-head-f9')) {
        node.remove?.();
      }
      for (const row of lastRoot.querySelectorAll('.rwb-kv-deduped')) {
        row.classList?.remove?.('rwb-kv-deduped');
      }
    }
  }

  return { scan, getActiveSymbol: () => lastActiveSymbol, dispose };
}
