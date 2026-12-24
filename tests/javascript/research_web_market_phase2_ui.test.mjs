import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

const rootDir = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../..');
const srcDir = path.join(rootDir, 'app/research_web/ui_frontend/src');
const uiFrontendDir = path.join(rootDir, 'app/research_web/ui_frontend');
const esbuildEntry = path.join(uiFrontendDir, 'node_modules/esbuild/lib/main.js');
const read = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');

const PHASE2_UI_FILES = [
  'app/research_web/ui_frontend/src/MarketWorkspace.tsx',
  'app/research_web/ui_frontend/src/MarketDashboardView.tsx',
  'app/research_web/ui_frontend/src/MarketRankingView.tsx',
  'app/research_web/ui_frontend/src/MarketSectorsView.tsx',
];

function countBarePx(css) {
  const allowed = new Set(['0px', '1px', '2px', '3px']);
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const hits = [];
  for (const m of stripped.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    if (!allowed.has(m[0])) hits.push(m[0]);
  }
  return hits;
}

function countBareColors(css) {
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const hits = [];
  for (const block of stripped.matchAll(/\{([^{}]*)\}/g)) {
    for (const decl of block[1].split(';')) {
      if (/^\s*--[a-z0-9-]+\s*:/.test(decl)) continue;
      if (/var\(/.test(decl)) continue;
      const found = decl.match(/#[0-9a-fA-F]{3,8}\b/g);
      if (found) hits.push(...found);
    }
  }
  return hits;
}

test('Phase 2 UI_STANDARDS compliance: 0 bare px > 3, 0 bare #hex, 0 raw <select>, and left-aligned sort icons', () => {
  const css = read('app/research_web/ui/market-dashboard.css');
  assert.deepEqual(countBarePx(css), [], 'market-dashboard.css must have 0 bare px > 3');
  assert.deepEqual(countBareColors(css), [], 'market-dashboard.css must have 0 bare #hex colors');

  // Verify T2 pool tabs have zero static fog wash and 0.09375rem --accent underline
  assert.ok(css.includes('.rwb-mkt-pool-bar .rwb-mkt-mini-tab.is-active'));
  assert.ok(css.includes('height: 0.09375rem;'));
  assert.ok(css.includes('.rwb-mkt-kpi-row.is-sentiment-5'));
  assert.ok(css.includes('.rwb-mkt-capital-footer'));
  assert.ok(css.includes('.rwb-mkt-row-actions'));
  assert.ok(css.includes('@media (hover: none)'));

  // Zero raw <select> elements in all Phase 2 Market TSX files (must use TightSelect)
  for (const rel of PHASE2_UI_FILES) {
    const src = read(rel);
    assert.equal(/<select[\s>]/i.test(src), false, `${rel} must use TightSelect instead of raw <select>`);
  }

  // Right-aligned numeric sortable headers put ShellIcon BEFORE label text
  const sectorsSrc = read('app/research_web/ui_frontend/src/MarketSectorsView.tsx');
  assert.match(
    sectorsSrc,
    /isNum\s*\?\s*\(\s*<>\s*<ShellIcon[^>]+className="rwb-mkt-sort-icon"[^>]*\/>\s*<span>\{label\}<\/span>/s,
    'Right-aligned numeric sortable headers must render sort icon on the LEFT of label',
  );

  // MarketWorkspace stays lean (<250 lines)
  const rootLines = read('app/research_web/ui_frontend/src/MarketWorkspace.tsx').split('\n').length;
  assert.ok(rootLines < 250, `MarketWorkspace.tsx must stay <250 lines, got ${rootLines}`);
});

test('MarketSectorsView implements 5-KPI sentiment desk, 5 multi-pool T2 tabs, SW1 31-industry view, Logic themes & drill-down actions', () => {
  const src = read('app/research_web/ui_frontend/src/MarketSectorsView.tsx');
  for (const hook of [
    'data-mkt-sentiment-kpis=""',
    '真封板率',
    '昨涨停溢价',
    '连板高度 &amp; 晋级率',
    'data-mkt-promo-pills=""',
    'data-mkt-sentiment-pool=',
    "'limit_up'",
    "'broken'",
    "'limit_down'",
    "'prev_limit_up'",
    "'billboard'",
    '炸板池',
    '跌停池',
    '昨日涨停',
    '当日龙虎榜',
    'data-mkt-sector-class="industry"',
    'data-mkt-sector-class="concept"',
    'data-mkt-sector-class="sw1"',
    '申万一级 (31行业)',
    'matchLogicThemesForSector',
    'data-mkt-sector-theme-badge=""',
    '#/frameworks/themes',
    '#/simulation/cockpit',
    'data-mkt-sector-leader=',
    'data-mkt-action="ask-board-fingpt"',
    'FinGPT 问板块',
    'data-mkt-action="board-logic-intake"',
    '送入逻辑拆解',
    'computeSentimentSummary',
  ]) {
    assert.ok(src.includes(hook), `MarketSectorsView.tsx missing expected hook/feature: ${hook}`);
  }
});

test('MarketRankingView implements HK/US featured scopes, instant search dropdown, filters with TightSelect, sortable Top 50, and overseas view', () => {
  const src = read('app/research_web/ui_frontend/src/MarketRankingView.tsx');
  for (const hook of [
    'data-mkt-ranking-scope="hk"',
    'data-mkt-ranking-scope="us"',
    '港股精选',
    '美股精选',
    'data-mkt-ranking-search=""',
    'data-mkt-ranking-search-results=""',
    'data-mkt-ranking-nost=""',
    'data-mkt-ranking-nonew=""',
    'data-mkt-ranking-focus=""',
    '<TightSelect',
    'data-mkt-ranking-min-amount',
    '≥1亿',
    '≥5亿',
    'filterRankingQuotes',
    'HK_FEATURED_POOL',
    'US_FEATURED_POOL',
    'onLoadOverseasFeatured',
    'data-mkt-overseas-mode="heatmap"',
    'data-mkt-overseas-mode="table"',
    'data-mkt-overseas-sector=',
    'SortableTh',
    'is-watched',
    'is-holding',
  ]) {
    assert.ok(src.includes(hook), `MarketRankingView.tsx missing expected hook/feature: ${hook}`);
  }
});

test('MarketDashboardView adds minimal southbound/margin footer inside BreadthCard while preserving Plan B layout', () => {
  const src = read('app/research_web/ui_frontend/src/MarketDashboardView.tsx');
  assert.ok(src.includes('data-mkt-capital-anchors=""'));
  assert.ok(src.includes('data-mkt-anchor="southbound"'));
  assert.ok(src.includes('data-mkt-anchor="margin"'));
  assert.ok(src.includes('南向净流'));
  assert.ok(src.includes('融资余额'));
  // Plan B invariants preserved
  assert.ok(src.includes('data-mkt-left-tab="breadth"'));
  assert.ok(src.includes('data-mkt-left-tab="scale"'));
  assert.ok(src.includes('<TightSelect'));
});

test('Market Phase 2 React SSR runtime smoke: renders sentiment KPIs, multi-pool tabs, sector leader/theme badges, drill-down, ranking controls & capital footer', async (t) => {
  if (!fs.existsSync(esbuildEntry)) {
    t.skip('esbuild is not installed under ui_frontend/node_modules');
    return;
  }

  const esbuild = await import(pathToFileURL(esbuildEntry).href);
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-mkt-phase2-'));
  const outfile = path.join(tmpDir, 'market-p2.cjs');
  try {
    await esbuild.build({
      stdin: {
        contents: `
          import React from 'react';
          import ReactDOMServer from 'react-dom/server';
          import { MarketWorkspace } from './MarketWorkspace';
          export function renderWorkspace(props) {
            return ReactDOMServer.renderToStaticMarkup(React.createElement(MarketWorkspace, props));
          }
        `,
        resolveDir: srcDir,
        loader: 'tsx',
      },
      bundle: true,
      format: 'cjs',
      platform: 'node',
      outfile,
    });
    const mod = await import(pathToFileURL(outfile).href);
    const renderWorkspace = mod.renderWorkspace || mod.default?.renderWorkspace;

    // 1. Sectors view SSR smoke
    const sectorsHtml = renderWorkspace({
        activeView: 'sectors',
        sentimentDate: '2026-12-24',
        limitUpRows: [
          {
            symbol: '688041.SH',
            name: '海光信息',
            industry: '半导体',
            price: 120.5,
            changePct: 20.0,
            streak: 3,
            firstSeal: '09:35',
            brokenCount: 0,
            sealFund: 4.5e8,
            sealRatioPct: 5.2,
            amount: 2.1e9,
            turnoverPct: 8.4,
            isOneWord: false,
            isSt: false,
          },
          {
            symbol: '002371.SZ',
            name: '北方华创',
            industry: '半导体',
            price: 380.0,
            changePct: 10.0,
            streak: 1,
            firstSeal: '10:12',
            brokenCount: 1,
            sealFund: 1.8e8,
            sealRatioPct: 2.1,
            amount: 1.5e9,
            turnoverPct: 4.2,
            isOneWord: false,
            isSt: false,
          },
        ],
        brokenLimitRows: [
          {
            symbol: '300308.SZ',
            name: '中际旭创',
            industry: '通信设备',
            price: 145.0,
            changePct: 6.5,
            highPct: 20.0,
            brokenCount: 2,
            firstSeal: '10:05',
            amount: 3.2e9,
            turnoverPct: 7.1,
            isSt: false,
          },
        ],
        limitDownRows: [
          {
            symbol: '000001.SZ',
            name: '测试跌停',
            industry: '房地产',
            price: 5.1,
            changePct: -10.0,
            streak: 2,
            openCount: 0,
            sealFund: 8.5e7,
            amount: 1.2e8,
            turnoverPct: 3.1,
            isSt: false,
          },
        ],
        prevLimitUpRows: [
          {
            symbol: '688041.SH',
            name: '海光信息',
            industry: '半导体',
            price: 120.5,
            changePct: 20.0,
            openPct: 6.2,
            prevStreak: 2,
            isPromoted: true,
            amount: 2.1e9,
            turnoverPct: 8.4,
          },
          {
            symbol: '000977.SZ',
            name: '浪潮信息',
            industry: '计算机',
            price: 45.0,
            changePct: -2.0,
            openPct: 1.1,
            prevStreak: 1,
            isPromoted: false,
            amount: 1.9e9,
            turnoverPct: 6.5,
          },
        ],
        dailyBillboardRows: [
          {
            symbol: '688041.SH',
            name: '海光信息',
            tradeDate: '2026-12-24',
            close: 120.5,
            changePct: 20.0,
            reason: '日涨幅偏离值达7%',
            netBuy: 3.1e8,
            buyAmount: 5.4e8,
            sellAmount: 2.3e8,
            turnoverPct: 8.4,
            instNetBuy: 1.6e8,
          },
        ],
        industryFlows: [
          {
            board_id: 'BK1036',
            name: '半导体',
            change_pct: 4.85,
            main_net: 4.2e9,
            main_ratio_pct: 6.4,
            super_net: 2.8e9,
            large_net: 1.4e9,
          },
        ],
        selectedBoardId: 'BK1036',
        selectedBoardName: '半导体',
        boardMembersById: {
          BK1036: [
            { symbol: '688041.SH', name: '海光信息' },
            { symbol: '002371.SZ', name: '北方华创' },
          ],
        },
        allQuotes: [
          { symbol: '688041.SH', name: '海光信息', price: 120.5, change_pct: 20.0, change_5m_pct: 0.4, amount: 2.1e9, turnover_rate_pct: 8.4, total_market_cap: 2.8e11 },
          { symbol: '002371.SZ', name: '北方华创', price: 380.0, change_pct: 10.0, change_5m_pct: 0.2, amount: 1.5e9, turnover_rate_pct: 4.2, total_market_cap: 2.0e11 },
        ],
        holdingsBySymbol: { '002371.SZ': { symbol: '002371.SZ', name: '北方华创' } },
        logicThemes: [{ slug: 'ai-compute-semi', name: '国产算力与半导体', keywords: ['半导体', '算力'], symbols: ['688041.SH'] }],
        swIndustries: {
          available: true,
          as_of_date: '2026-12-24',
          industries: [
            { symbol: '801080.SI', name: '电子', trade_date: '2026-12-24', ret_5d_pct: 3.1, ret_20d_pct: 8.4, ret_60d_pct: 15.2, max_dd_60d_pct: -6.1, crowding_score: 72.5, trend_score: 85.0, composite_score: 79.2, quadrant: '主升强势' },
          ],
        },
      });

    assert.ok(sectorsHtml.includes('data-mkt-sentiment-kpis=""'));
    assert.ok(sectorsHtml.includes('真封板率'));
    assert.ok(sectorsHtml.includes('67%'), 'True seal rate = 2/(2+1) = 67%');
    assert.ok(sectorsHtml.includes('+9.00%'), 'Prev limit-up avg = (20 - 2)/2 = +9.00%');
    assert.ok(sectorsHtml.includes('50%'), 'Prev limit-up win rate = 1/2 = 50%');
    assert.ok(sectorsHtml.includes('data-mkt-sentiment-pool="broken"'));
    assert.ok(sectorsHtml.includes('data-mkt-sentiment-pool="limit_down"'));
    assert.ok(sectorsHtml.includes('data-mkt-sentiment-pool="prev_limit_up"'));
    assert.ok(sectorsHtml.includes('data-mkt-sentiment-pool="billboard"'));
    assert.ok(sectorsHtml.includes('data-mkt-sector-class="sw1"'));
    assert.ok(sectorsHtml.includes('data-mkt-sector-leader="688041.SH"'));
    assert.ok(sectorsHtml.includes('data-mkt-sector-theme-badge=""'));
    assert.ok(sectorsHtml.includes('data-mkt-action="ask-board-fingpt"'));
    assert.ok(sectorsHtml.includes('data-mkt-action="board-logic-intake"'));
    // Holding pinned ahead of non-holding in drill-down table (002371.SZ pinned before 688041.SH despite lower changePct)
    const drillSlice = sectorsHtml.slice(sectorsHtml.indexOf('data-mkt-board-drill="BK1036"'));
    assert.ok(
      drillSlice.indexOf('北方华创') < drillSlice.indexOf('海光信息'),
      'Active holding must be pinned above non-holding in member drill-down table',
    );

    // 2. Ranking view SSR smoke
    const rankingHtml = renderWorkspace({
      activeView: 'ranking',
      allQuotes: [
        { symbol: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 2.1, change_5m_pct: 0.3, amount: 8.5e9, turnover_rate_pct: 0.45, total_market_cap: 1.9e12 },
        { symbol: '000858.SZ', name: '五粮液', price: 135, change_pct: -1.2, change_5m_pct: -0.1, amount: 4.2e9, turnover_rate_pct: 0.65, total_market_cap: 5.2e11 },
      ],
      holdingsBySymbol: { '600519.SH': { symbol: '600519.SH', name: '贵州茅台' } },
      watchedSet: new Set(['000858.SZ']),
    });

    assert.ok(rankingHtml.includes('data-mkt-ranking-scope="hk"'));
    assert.ok(rankingHtml.includes('data-mkt-ranking-scope="us"'));
    assert.ok(rankingHtml.includes('港股精选'));
    assert.ok(rankingHtml.includes('美股精选'));
    assert.ok(rankingHtml.includes('data-mkt-ranking-search=""'));
    assert.ok(rankingHtml.includes('data-mkt-ranking-nonew=""'));
    assert.ok(rankingHtml.includes('data-mkt-ranking-focus=""'));
    assert.ok(rankingHtml.includes('data-mkt-ranking-min-amount="0"'));

    // 3. Dashboard BreadthCard southbound/margin footer (populated vs omitted)
    const dashWithCapital = renderWorkspace({
      activeView: 'dashboard',
      allQuotes: [{ symbol: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 2.1, amount: 8.5e9 }],
      southboundAnchor: { net_buy: 48.2, date: '2026-12-24', unit: '亿元' },
      marginAnchor: { balance: 18520, change: 64.5, date: '2026-12-24', unit: '亿元' },
    });
    assert.ok(dashWithCapital.includes('data-mkt-capital-anchors=""'));
    assert.ok(dashWithCapital.includes('南向净流'));
    assert.ok(dashWithCapital.includes('+48.20亿'));
    assert.ok(dashWithCapital.includes('融资余额'));
    assert.ok(dashWithCapital.includes('1.85万亿'));
    assert.ok(dashWithCapital.includes('+64.50亿'));

    const dashWithoutCapital = renderWorkspace({
      activeView: 'dashboard',
      allQuotes: [{ symbol: '600519.SH', name: '贵州茅台', price: 1520, change_pct: 2.1, amount: 8.5e9 }],
      southboundAnchor: null,
      marginAnchor: null,
    });
    assert.equal(
      dashWithoutCapital.includes('data-mkt-capital-anchors'),
      false,
      'Capital footer must be silently omitted when southbound & margin anchors are unavailable',
    );
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
