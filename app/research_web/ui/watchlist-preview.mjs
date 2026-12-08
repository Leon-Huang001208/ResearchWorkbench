/**
 * Watchlist Right-Side Preview Panel Enhancement (`.asset-wl-preview`).
 *
 * Enriches the empty lower half of the watchlist live preview sidebar with 4
 * real-data institutional modules without modifying React's compiled shell bundle:
 *  1. Header board/industry pill + 8 valuation/turnover snapshot KPIs
 *  2. Multi-period return strip (5D / 20D / 60D / YTD) + 60D price range percentile bar
 *  3. Compact 3-in-1 tabbed intel strip (资讯 / 公告 / 资金) with mini net-inflow bars
 *  4. Quick research action bar (F9 财务 / 资金筹码 / AI 快速诊断)
 */

import { escapeHTML as e } from './markdown.mjs';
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

export function createWatchlistPreviewController({
  doc = globalThis.document,
  getQuotes = () => ({}),
  getExtended = () => ({}),
  getPreviewBars = () => ({ symbol: '', bars: [] }),
  getPreviewIntel = () => ({}),
  requestExtended = async () => {},
  requestIntel = async () => {},
  onOpenDetail = (sym, topic) => {
    if (globalThis.location) globalThis.location.hash = assetHref(sym, 'stock', topic);
  },
  onAskAI = () => {},
} = {}) {
  let activeTab = 'news'; // 'news' | 'announcements' | 'fundFlow'
  let lastRoot = null;
  let lastRequestedExtSym = '';
  let lastRequestedIntelKey = '';
  let applying = false;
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
    return String(nameEl?.textContent || '').trim();
  }

  function renderIntelBody(sym, intel) {
    const loading = Boolean(intel?.[`${activeTab}Loading`]);
    const loaded = Boolean(intel?.[`${activeTab}Loaded`]);
    const rows = Array.isArray(intel?.[activeTab]) ? intel[activeTab] : [];

    if (loading && !rows.length) {
      return '<div class="rwb-wlp-empty">正在读取最新数据…</div>';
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

    const items = rows.slice(0, 4);
    if (!items.length) {
      return `<div class="rwb-wlp-empty">${loaded ? (activeTab === 'news' ? '近期暂无个股资讯' : '近期暂无公司公告') : '正在读取…'}</div>`;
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
      const bars = preview.symbol === sym && Array.isArray(preview.bars) && preview.bars.length
        ? preview.bars
        : Array.isArray(ext.sparkline)
          ? ext.sparkline.map((c) => ({ close: c }))
          : [];
      const stats = computeBarPeriodStats(bars, livePrice);

      // 1. Header compact tag (board / industry)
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
        { k: '涨停价', v: fmtPrice(ext.limit_up_price), cls: toFinite(ext.limit_up_price) !== null ? 'tone-up' : '' },
        { k: '跌停价', v: fmtPrice(ext.limit_down_price), cls: toFinite(ext.limit_down_price) !== null ? 'tone-down' : '' },
      ];

      const range60Html =
        stats.pct60 !== null
          ? `<div class="rwb-wlp-range60">
              <div class="rwb-wlp-range60-head">
                <span>近60日区间</span>
                <span>${e(fmtPrice(stats.low60))} – ${e(fmtPrice(stats.high60))} · 分位 <strong>${stats.pct60}%</strong></span>
              </div>
              <div class="rwb-wlp-range60-track" aria-hidden="true">
                <i class="rwb-wlp-range60-fill" style="width:${stats.pct60}%"></i>
                <em class="rwb-wlp-range60-dot" style="left:${stats.pct60}%"></em>
              </div>
            </div>`
          : '';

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
          ${range60Html}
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
        <div class="rwb-wlp-actions" aria-label="快捷研究入口">
          <button type="button" class="rwb-wlp-act-btn" data-wlp-topic="financials">F9 财务</button>
          <button type="button" class="rwb-wlp-act-btn" data-wlp-topic="capital">资金筹码</button>
          <button type="button" class="rwb-wlp-act-btn is-accent" data-wlp-ai="${e(sym)}" data-tooltip="唤起 AI 助手快速诊断 ${e(name)}">AI 快速诊断 ↗</button>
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
      for (const node of lastRoot.querySelectorAll('.rwb-wlp-ext, .rwb-wlp-tag')) {
        node.remove?.();
      }
    }
  }

  return { scan, dispose };
}
