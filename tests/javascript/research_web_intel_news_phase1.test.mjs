import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const root = new URL('../../', import.meta.url);
const read = (relPath) => fs.readFileSync(new URL(relPath, root), 'utf8');
const readTsTree = (relDir) => {
  const dirPath = new URL(relDir, root);
  if (!fs.existsSync(dirPath)) return '';
  return fs
    .readdirSync(dirPath, { withFileTypes: true })
    .filter((entry) => entry.isFile() && /\.(?:ts|tsx)$/.test(entry.name))
    .sort((a, b) => a.name.localeCompare(b.name))
    .map((entry) => fs.readFileSync(path.join(dirPath.pathname, entry.name), 'utf8'))
    .join('\n');
};

const newsCenterTsx = () => read('app/research_web/ui_frontend/src/AlphaDeskNewsCenter.tsx');
const newsWorkspaceTsx = () =>
  [
    read('app/research_web/ui_frontend/src/IntelNewsWorkspace.tsx'),
    readTsTree('app/research_web/ui_frontend/src/intel/news'),
  ].join('\n');
const newsCenterCss = () => read('app/research_web/ui_frontend/src/styles/news-center.css');
const intelHandoffsTs = () => read('app/research_web/ui_frontend/src/intel/intel-handoffs.ts');

test('Ultra-clean top bar: ONLY [实时快讯 | AI 资讯] on left and [IntelSearchBox + RefreshButton] on right', () => {
  const ws = newsWorkspaceTsx();
  assert.match(ws, /className="rwb-wl-subnav rwb-news-topstrip" data-news-unified-toolbar="true"/);
  assert.match(ws, /className="rwb-intel-mode-switch"/);
  assert.match(ws, /data-news-mode-btn="flash"[\s\S]*?实时快讯/);
  assert.match(ws, /data-news-mode-btn="aihot"[\s\S]*?AI 资讯/);
  assert.match(ws, /<IntelSearchBox[\s\S]*?scope="discovery"[\s\S]*?dataDiscoveryQuery/);
  assert.match(ws, /<RefreshButton[\s\S]*?loading=\{activeRefreshing\}/);

  // Removed from Realtime News topbar: 机构观点, AI 日报 old label, redundant 只看重点 toggle
  assert.equal(ws.includes('机构观点'), false, '机构观点 must be removed from Realtime News top bar');
  assert.equal(ws.includes('AI 日报'), false, 'AI 日报 must be renamed to AI 资讯');
  assert.equal(ws.includes('只看重点'), false, 'Redundant 只看重点 topbar toggle must be removed');
});

test('Zero source-online KPI/capsule, zero 4-KPI banner, zero Top-10 grid, zero 25-source table, and zero redundant 全文 card buttons', () => {
  const nc = newsCenterTsx();
  const ws = newsWorkspaceTsx();
  const css = newsCenterCss();
  const combinedTsx = `${nc}\n${ws}`;

  for (const forbidden of [
    '信源在线',
    '信源状态',
    'DataHub 已注册',
    'rwb-nc-kpis',
    'rwb-nc-hot-grid',
    'rwb-nc-sources-list',
    'rwb-nc-source-row',
    'rwb-nc-catnav',
    'data-nc-action="fulltext"',
    'okSources',
  ]) {
    assert.equal(
      combinedTsx.includes(forbidden),
      false,
      `Phase 1 UI must completely remove "${forbidden}"`,
    );
  }
  for (const forbiddenCss of ['.rwb-nc-kpis', '.rwb-nc-hot-grid', '.rwb-nc-sources-list', '.rwb-nc-catnav']) {
    assert.equal(css.includes(forbiddenCss), false, `news-center.css must not keep "${forbiddenCss}"`);
  }

  // Only show lightweight StatusBanner on feed failure or all-source stale fallback
  assert.match(nc, /<StatusBanner\s+tone="warning">/);
  assert.match(nc, /allSourcesFailed/);
});

test('Lightweight 13-category Institute left rail (总量/产业/全球, no 加密/公众号) + rwb-news-card with ONLY 2 hover actions', () => {
  const nc = newsCenterTsx();
  assert.match(nc, /data-nc-layout="institute-rail"/);
  assert.match(nc, /data-nc-institute-rail="true"/);
  assert.match(nc, /data-nc-cat="portfolio"[\s\S]*?持仓与自选/);
  assert.match(nc, /data-nc-cat="priority"[\s\S]*?重点/);
  assert.match(nc, /label:\s*'总量'/);
  assert.match(nc, /label:\s*'产业'/);
  assert.match(nc, /label:\s*'全球'/);
  assert.match(nc, /className="rwb-news-main"/);
  assert.match(nc, /className="rwb-news-card/);
  assert.match(nc, /className="rwb-nc-card-actions rwb-opinion-actions rwb-hover-actions"/);

  // Chipless cards hoist the 2 quiet actions onto the top meta row (no empty bottom footer)
  assert.match(nc, /function hasEventEntityChips\(/);
  assert.match(nc, /\{!hasChips \? actionsEl : null\}/);
  assert.match(nc, /\{hasChips \? \(\s*<div className="rwb-news-card-foot">/);
  assert.match(nc, /matched_asset_names\?:/);
  assert.match(nc, /function resolveExplicitAssetName\(/);

  // Card hover actions: ONLY 入逻辑库 and AI 解读
  const cardActionsBlock = nc.match(/className="rwb-nc-card-actions rwb-opinion-actions rwb-hover-actions"[\s\S]*?<\/div>/)?.[0] || '';
  const cardButtons = [...cardActionsBlock.matchAll(/<button\b/g)];
  assert.equal(cardButtons.length, 2, 'Flash card hover actions must have strictly 2 buttons (入逻辑库 + AI 解读)');
  assert.ok(cardActionsBlock.includes('入逻辑库'));
  assert.ok(cardActionsBlock.includes('AI 解读'));

  for (const bucket of ['宏观', '地缘政策', '策略市场', '大科技', '制造新能源', '医药', '能源基建', '大消费', '金融地产', '海外']) {
    assert.ok(nc.includes(`'${bucket}'`), `Institute buckets must include "${bucket}"`);
  }
  assert.equal(nc.includes("'加密'"), false, 'Must not include 加密');
  assert.equal(nc.includes("'公众号'"), false, 'Must not include 公众号');
});

test('Holding, Watchlist, Explicit Asset, and Logic OS active theme chips contract', () => {
  const nc = newsCenterTsx();
  const ws = newsWorkspaceTsx();

  const holdingIdx = nc.indexOf('data-nc-chip="holding"');
  const watchlistIdx = nc.indexOf('data-nc-chip="watchlist"');
  const assetIdx = nc.indexOf('data-nc-chip="asset"');
  const themeIdx = nc.indexOf('data-nc-chip="logic-theme"');
  assert.ok(holdingIdx > 0 && watchlistIdx > holdingIdx, 'Holding chips must render before watchlist chips');
  assert.ok(assetIdx > watchlistIdx && themeIdx > assetIdx, 'Asset and Logic OS theme chips must follow');

  assert.match(nc, /持仓 · \{h\.name\}/);
  assert.match(nc, /自选 · \{w\.name\}/);
  assert.match(nc, /主线 · \{t\.name\}/);
  assert.match(nc, /buildDiscoveryAssetHref\(h\.symbol/);
  assert.match(nc, /href=\{`#\/frameworks\/themes\?theme=\$\{encodeURIComponent\(t\.slug\)\}`\}/);

  assert.equal(nc.includes('#/intel/hot?theme='), false);
  assert.equal(ws.includes('#/intel/hot?theme='), false);
});

test('Sleek right sidebar (rwb-news-sidebar) with 3 clean cards: 2-tab Hot Top 8/Digest, Holdings+Watchlist, and 24H Hot Words', () => {
  const nc = newsCenterTsx();
  const cards = [...nc.matchAll(/data-nc-card="([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(cards, ['hot-digest', 'portfolio', 'words']);

  assert.match(nc, /className="rwb-news-rank-list"/);
  assert.match(nc, /rwb-nc-rank-single/);
  assert.match(nc, /重点高热 Top 8/);
  assert.match(nc, /今日要闻/);
  assert.match(nc, /feed\.hot\.slice\(0,\s*8\)/);

  const holdLoopIdx = nc.indexOf('holdingsStats.map(');
  const wlLoopIdx = nc.indexOf('watchlistStats.slice(0, 8).map(');
  assert.ok(holdLoopIdx > 0 && wlLoopIdx > holdLoopIdx, 'Holdings must be pinned above watchlist in right sidebar');
  assert.match(nc, /className="rwb-news-watch-list"/);
  assert.match(nc, /data-nc-filter-asset=\{h\.symbol\}/);
  assert.match(nc, /24H 热词/);
});

test('AI 资讯 uses same 3-pane rwb-nc-shell with period/section left rail, lead dedup, bare-URL title sanitization, and 2 hover actions', () => {
  const ws = newsWorkspaceTsx();
  assert.match(ws, /data-discovery-aihot="true"/);
  assert.match(ws, /data-aihot-rail="true"/);
  assert.match(ws, /data-aihot-period=\{k\}/);
  assert.match(ws, /data-aihot-hero="true"/);
  assert.match(ws, /\/api\/research\/hot\/aihot\/summary\?refresh=/);
  assert.match(ws, /\/api\/research\/hot\/aihot\/digest\?kind=/);
  assert.match(ws, /\/api\/research\/hot\/aihot\/story\/\$\{encodeURIComponent\(storyId\)\}/);
  assert.match(ws, /AI 热点 Top 10/);

  // Deduplication, hot-topic enrichment, compact 1-line bare-URL row (zero duplicate author), Logic OS/portfolio matching
  assert.match(ws, /function sanitizeAihotItemDisplay\(/);
  assert.match(ws, /function formatAihotSource\(/);
  assert.match(ws, /function deriveCompactUrlHint\(/);
  assert.match(ws, /function matchAihotEntities\(/);
  assert.match(ws, /\/api\/research\/logic\/themes/);
  assert.match(ws, /\{!hasChips \? aiActionsEl : null\}/);
  assert.match(ws, /const BARE_URL_RE = \/\^https\?:\\\/\\\/\\S\+\$\/i/);
  assert.match(ws, /seenTitleKeys\.add\(aihotLead\.rawTitleKey\)/);
  assert.match(ws, /className="rwb-aihot-compact-row"/);
  assert.match(ws, /data-aihot-compact="true"/);
  assert.match(ws, /className="rwb-aihot-section-head"/);
  assert.match(ws, /className="rwb-aihot-ext-link"/);

  // AI 资讯 card hover actions: ONLY 2 buttons (入逻辑库 + AI 解读)
  const aiActionsBlock = ws.match(/className="rwb-nc-card-actions rwb-opinion-actions rwb-hover-actions"[\s\S]*?<\/div>/)?.[0] || '';
  const aiButtons = [...aiActionsBlock.matchAll(/<button\b/g)];
  assert.equal(aiButtons.length, 2, 'AI 资讯 card hover actions must have strictly 2 buttons (入逻辑库 + AI 解读)');
  assert.ok(aiActionsBlock.includes('入逻辑库'));
  assert.ok(aiActionsBlock.includes('AI 解读'));
});

test('Overseas English translation fallback and on-demand reader drawer translation contract', () => {
  const nc = newsCenterTsx();
  assert.match(nc, /data-tooltip=\{event\.titleEn \|\| undefined\}/);
  assert.match(nc, /data-nc-title-en="true"/);
  assert.match(nc, /data-nc-action="translate"/);
  assert.match(nc, /\/api\/research\/discovery\/news-center\/translate/);
  assert.match(nc, /'X-Research-User-Action':\s*'\?1'/);
  assert.match(nc, /status === 'unconfigured'/);
  assert.match(nc, /status === 'rate_limited'/);
  assert.match(nc, /当前保留英文原文/);
});

test('Reader drawer keyboard navigation, Logic OS target_symbol auto-fill, and unified FinGPT handoff (zero rwb:harness-open)', () => {
  const nc = newsCenterTsx();
  const ws = newsWorkspaceTsx();
  const handoffs = intelHandoffsTs();

  assert.match(nc, /event\.key === 'ArrowUp'/);
  assert.match(nc, /event\.key === 'ArrowDown'/);
  assert.match(nc, /event\.key === 'Escape'/);

  assert.match(nc, /function primaryTargetSymbol\(ev: NewsCenterEvent\)/);
  assert.match(nc, /ev\.matched_holdings\?\.\[0\]\?\.symbol \|\|[\s\S]*?ev\.matched_watchlist\?\.\[0\]\?\.symbol \|\|[\s\S]*?ev\.matched_assets\?\.\[0\]/);
  assert.match(nc, /target_symbol:\s*primaryTargetSymbol\(ev\)/);

  assert.match(nc, /import \{ handoffToFinGPT \} from '\.\/intel\/intel-handoffs'/);
  assert.match(nc, /handoffToFinGPT\(\{/);
  assert.match(ws, /handoffToFinGPT\(\{/);
  assert.match(handoffs, /window\.location\.hash = '#\/fingpt\?view=ask'/);
  assert.match(handoffs, /未自动发送/);
  assert.equal(nc.includes('rwb:harness-open'), false, 'AlphaDeskNewsCenter must not dispatch legacy rwb:harness-open');
  assert.equal(ws.includes('rwb:harness-open'), false, 'IntelNewsWorkspace must not dispatch legacy rwb:harness-open');
});

test('news-center.css strictly obeys UI_STANDARDS.md token and visual rules', () => {
  const css = newsCenterCss();
  const withoutComments = css.replace(/\/\*[\s\S]*?\*\//g, '');

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  const barePx = [...withoutComments.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)]
    .map((m) => m[0])
    .filter((v) => !allowedPx.has(v));
  assert.deepEqual(barePx, [], `news-center.css must have zero bare px > 3, found: ${barePx.join(', ')}`);

  const hexColors = [...withoutComments.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(hexColors, [], `news-center.css must have zero bare #hex colors, found: ${hexColors.join(', ')}`);

  // 今日聚焦 must be borderless & flush (no boxed card, no rounded border, no background slab)
  const leadBlock = css.match(/\.rwb-aihot-lead-card\s*\{([\s\S]*?)\}/)?.[1] || '';
  assert.match(leadBlock, /border:\s*0;/);
  assert.match(leadBlock, /border-radius:\s*0;/);
  assert.match(leadBlock, /background:\s*transparent;/);
  assert.match(leadBlock, /border-bottom:\s*1px solid var\(--line\);/);

  assert.match(css, /font-family:\s*inherit;/);
  assert.match(css, /font-family:\s*var\(--font-num\);/);
  assert.match(css, /font-weight:\s*var\(--weight-semibold\);/);
  assert.match(css, /letter-spacing:\s*-0\.01em;/);
  assert.match(css, /font-variant-numeric:\s*tabular-nums;/);
  assert.match(css, /align-items:\s*baseline;/);
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/);
  assert.match(css, /:root\[data-motion='reduced'\]/);
  assert.match(css, /@media \(hover: none\)/);
  assert.match(css, /@media \(pointer: coarse\)/);

  assert.equal(
    /border-(?:left|inline-start)\s*:\s*[2-9]px\s+solid\s+var\(--(?:accent|blue|color-(?:up|down|info|warning|danger))\)/.test(
      css,
    ),
    false,
    'news-center.css must not use colored left accent borders',
  );
});
