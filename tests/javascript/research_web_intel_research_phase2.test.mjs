import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const REPO_ROOT = process.cwd();

function read(relPath) {
  return fs.readFileSync(path.join(REPO_ROOT, relPath), 'utf8');
}

function readIntelResearchBundle() {
  const parts = [read('app/research_web/ui_frontend/src/IntelResearchWorkspace.tsx')];
  const dir = path.join(REPO_ROOT, 'app/research_web/ui_frontend/src/intel/research');
  if (fs.existsSync(dir)) {
    for (const name of fs.readdirSync(dir).sort()) {
      if (name.endsWith('.ts') || name.endsWith('.tsx')) {
        parts.push(fs.readFileSync(path.join(dir, name), 'utf8'));
      }
    }
  }
  return parts.join('\n');
}

test('IntelResearchWorkspace Phase 2 v2 uses 3-group left rail, 1-row 3-control topbar, and filter popover', () => {
  const tsx = readIntelResearchBundle();

  assert.ok(tsx.includes("import './styles/intel-research.css';"), 'Must import dedicated intel-research.css');
  assert.ok(tsx.includes('data-res-rail="true"'), 'Must render lightweight left navigation rail');
  assert.equal(tsx.includes('role="tablist"'), false, 'Must replace crowded 10-tab horizontal tablist with left rail');
  assert.equal(tsx.includes('rwb-res-compact-bar'), false, 'Must remove permanent 2nd horizontal shortcut bar');
  assert.equal(tsx.includes('NVDA 纪要'), false, 'Must remove hardcoded NVDA 纪要 shortcut chip');

  for (const group of ["group: '快捷'", "group: '核心文档'", "group: '专题资料'"]) {
    assert.ok(tsx.includes(group), `Left rail must define ${group}`);
  }
  for (const tabKey of [
    "key: 'all'",
    "key: 'watchlist'",
    "key: 'report'",
    "key: 'transcript'",
    "key: 'announcement'",
    "key: 'charts'",
    "key: 'wechat'",
    "key: 'quant'",
    "key: 'overseas'",
    "key: 'local'",
  ]) {
    assert.ok(tsx.includes(tabKey), `Left rail must include ${tabKey}`);
  }

  assert.ok(tsx.includes('持仓与自选'), 'Quick group must label portfolio view as 持仓与自选');
  assert.ok(tsx.includes('投研公众号'), 'Core docs group must include 投研公众号 (wechat)');
  assert.ok(tsx.includes('rwb-res-topbar-row'), 'Topbar must use clean single-row 3-control layout');
  assert.ok(tsx.includes('data-res-filter-toggle="true"'), 'Topbar must provide compact 筛选 popover toggle');
  assert.ok(tsx.includes('data-res-filter-popover="true"'), 'Filter toggle must open lightweight popover');
  assert.ok(tsx.includes('data-res-report-subfilter='), '卖方研报 sub-filter must live inside filter popover');
  assert.ok(tsx.includes("key: 'brief', label: '晨会'"), '晨会 must live under 卖方研报 sub-filter while keeping key: brief');
  assert.ok(tsx.includes('只看负面'), 'Filter popover must include 只看负面 toggle');
  assert.ok(tsx.includes("qs.set('negative_only', 'true')"), '只看负面 must pass negative_only=true to backend');

  // Hide misleading 0 on lazy-loaded specialty tabs & keep sibling counts stable across tab switches
  assert.ok(tsx.includes('const [stableCounts, setStableCounts] ='), 'Must retain sticky stableCounts across sub-tab switches');
  assert.ok(tsx.includes('const quantVisibleCount ='), 'Quant rail count must suppress unhydrated 0');
  assert.ok(tsx.includes('const overseasVisibleCount ='), 'Overseas rail count must suppress unhydrated 0');
  assert.ok(tsx.includes('const localVisibleCount ='), 'Local rail count must suppress 0');
  assert.ok(tsx.includes('const chartsVisibleCount ='), 'Charts rail count must suppress unhydrated 0');

  // Pure Chinese 重点精选 heading (no English RESEARCH BRIEFING eyebrow) + compact 2-line cards
  assert.equal(tsx.includes('RESEARCH BRIEFING'), false, 'Must remove English RESEARCH BRIEFING eyebrow above 重点精选');
  assert.ok(tsx.includes('rwb-res-card-compact'), 'List cards must use compact 2-zone layout');
  assert.ok(tsx.includes('rwb-res-card-head-row'), 'List cards must collapse type/source/time into one clean meta row');
});

test('IntelResearchWorkspace Phase 2 v2 slims reader action bar to 1 neutral row with unified AI 解读 and 入逻辑库', () => {
  const tsx = readIntelResearchBundle();

  assert.ok(tsx.includes('rwb-res-reader-toolbar-slim'), 'Reader toolbar must use slim single-row layout');
  assert.ok(tsx.includes('data-res-reader-ai="true"'), 'Reader toolbar must expose unified AI 解读 button');
  assert.ok(tsx.includes('<span>AI 解读</span>'), 'Reader toolbar must label unified FinGPT action as AI 解读');
  assert.equal(tsx.includes('AI 提炼要点'), false, 'Must merge AI 提炼要点 into unified AI 解读');
  assert.equal(tsx.includes('深度研读'), false, 'Must merge 深度研读 into unified AI 解读');
  assert.ok(tsx.includes('<span>入逻辑库</span>'), 'Reader toolbar must use unified 入逻辑库 label');
  assert.ok(tsx.includes('data-logic-intake-handoff='), 'Reader toolbar must preserve Logic OS handoff attribute');
  assert.equal(tsx.includes('加入对比'), false, 'Must remove redundant + 加入对比 button from reader toolbar');
  assert.ok(tsx.includes('rwb-res-copy-icon-btn'), 'Copy action must be tucked into a subtle icon button');
});

test('IntelResearchWorkspace Phase 2 prioritizes holdings, supports wechat detail, and hydrates URL hash params', () => {
  const tsx = readIntelResearchBundle();

  assert.ok(tsx.includes('is_holding?: boolean'), 'ResearchDocItem must type is_holding');
  assert.ok(tsx.includes('holding_assets?: Array'), 'ResearchDocsPayload must type holding_assets');
  assert.ok(tsx.includes('data-res-holding-badge="true"'), 'Must render 持仓 priority badge on holding docs');
  assert.ok(tsx.includes('is-holding-hit'), 'Holding cards must receive subtle holding highlight class');
  assert.ok(
    tsx.includes('Number(Boolean(b.is_holding)) - Number(Boolean(a.is_holding))'),
    '持仓与自选 view must sort is_holding documents first',
  );
  assert.ok(tsx.includes("qs.set('tab', 'portfolio')"), '持仓与自选 view must request tab=portfolio from backend');
  assert.ok(tsx.includes("targetTab === 'wechat'"), '投研公众号 tab must request tab=wechat from backend');
  assert.ok(tsx.includes('activeDetail?.author'), 'WeChat detail reader must render author metadata');
  assert.ok(tsx.includes('function parseResearchHashParams('), 'Must parse #/intel/search?q=...&asset=... hash params');
  assert.ok(tsx.includes('window.location?.hash'), 'Must guard window.location?.hash for SSR/mock DOM safety');
  assert.ok(tsx.includes("window.addEventListener('hashchange', applyHashParams)"), 'Must listen to hashchange for deep links from Calendar');
});

test('IntelResearchWorkspace Phase 2 routes all AI actions and 1-5 doc cross-tab basket through handoffToFinGPT', () => {
  const tsx = readIntelResearchBundle();

  assert.equal(tsx.includes('rwb:harness-open'), false, 'Must eliminate all legacy rwb:harness-open dispatches');
  assert.ok(tsx.includes('handoffToFinGPT'), 'Must import and call unified handoffToFinGPT');
  assert.ok(tsx.includes('basketDocs'), 'Must retain selected basket docs across tab switches');
  assert.ok(tsx.includes('data-res-basket-bar="true"'), 'Must render floating 1-5 doc research basket bar');
  assert.ok(tsx.includes('data-res-basket-handoff="true"'), 'Must expose FinGPT multi-doc handoff action');
  assert.ok(tsx.includes('带入 FinGPT 联合深研'), 'Basket CTA must clearly label FinGPT multi-doc handoff');
  assert.ok(tsx.includes('doc_id=${d.id}'), 'Basket prompt must pack doc_id');
  assert.ok(tsx.includes('detail_id=${d.detail_id}'), 'Basket prompt must pack detail_id');
  assert.ok(tsx.includes('attach_id=${d.attach_obj_id}'), 'Basket prompt must pack attach_obj_id when present');
  assert.ok(tsx.includes('handoffToLogicIntake'), 'Must preserve Logic OS intake handoff with target_symbol');
});

test('IntelResearchWorkspace preserves zero native title attrs, hover-reveal checkboxes, and clean intel-research.css tokens', () => {
  const tsx = readIntelResearchBundle();
  assert.equal(
    /<(?:a|article|aside|button|div|h[1-6]|input|label|li|p|section|span)\b[^>]*\btitle=/.test(tsx),
    false,
    'Must use data-tooltip instead of native HTML title attributes',
  );
  assert.equal(tsx.includes('dangerouslySetInnerHTML'), false, 'Must never use dangerouslySetInnerHTML');
  assert.equal(tsx.includes('<i aria-hidden="true" />'), false, 'Must not render decorative pulsing status dots');

  const cssRaw = read('app/research_web/ui_frontend/src/styles/intel-research.css');
  const css = cssRaw.replace(/\/\*[\s\S]*?\*\//g, '');
  const barePx = [...css.matchAll(/(?<![-\w.#])(\d+(?:\.\d+)?)px\b/g)]
    .map((m) => Number(m[1]))
    .filter((v) => v > 3);
  assert.deepEqual(barePx, [], `intel-research.css has bare px > 3: ${barePx.join(', ')}`);

  const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `intel-research.css has bare #hex colors: ${bareHex.join(', ')}`);
  assert.equal(/border-left\s*:/.test(css), false, 'intel-research.css must not use colored left accent borders');
  assert.match(css, /\.rwb-res-card\s+\.rwb-res-check\s*\{[^}]*opacity:\s*0;/);
  assert.match(css, /\.rwb-res-card-compact\s+\.rwb-res-card-title\s*\{[^}]*font-weight:\s*var\(--weight-semibold\)/);
  assert.match(css, /font-family:\s*inherit/);
  assert.match(css, /font-family:\s*var\(--font-num\)/);
  assert.match(css, /font-variant-numeric:\s*tabular-nums/);
  assert.match(css, /@media\s*\(hover:\s*none\)/);
  assert.match(css, /@media\s*\(pointer:\s*coarse\)/);
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /:root\[data-motion='reduced'\]/);
});
