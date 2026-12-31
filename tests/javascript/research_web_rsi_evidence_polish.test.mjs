import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { stripTypeScriptTypes } from 'node:module';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');
const UI_SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');
const SHELL_DIST_JS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');
const SHELL_DIST_CSS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.css');

const RESEARCH_RSI_TSX = path.join(UI_SRC, 'ResearchRsi.tsx');
const EVIDENCE_WB_TSX = path.join(UI_SRC, 'rsi/RsiEvidenceWorkbench.tsx');
const RESEARCH_RSI_CSS = path.join(UI_SRC, 'styles/research-rsi.css');
const POLISH_CSS = path.join(UI_SRC, 'styles/rsi-evidence-polish.css');
const ICONS_TSX = path.join(UI_SRC, 'icons.tsx');

async function loadPureHelpers(tsxPath, componentName) {
  const raw = fs.readFileSync(tsxPath, 'utf8');
  const marker = `export function ${componentName}(`;
  const idx = raw.indexOf(marker);
  assert.ok(idx > 0, `Could not find ${marker} in ${tsxPath}`);
  const headerSlice = raw
    .slice(0, idx)
    .replace(/^import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerSlice);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf8').toString('base64')}`;
  return import(url);
}

test('M2 Evidence V2: CSS stylesheets strictly satisfy UI_STANDARDS token, hairline, paper-canvas & single-row stepper rules', () => {
  const allowedPx = new Set(['0px', '1px', '2px', '3px']);

  for (const cssPath of [RESEARCH_RSI_CSS, POLISH_CSS]) {
    const name = path.basename(cssPath);
    const raw = fs.readFileSync(cssPath, 'utf8');
    const clean = raw.replace(/\/\*[\s\S]*?\*\//g, '');

    assert.doesNotMatch(clean, /#[0-9a-fA-F]{3,8}\b/, `${name} must not contain bare hex colors`);
    assert.doesNotMatch(clean, /\brgba?\s*\(/i, `${name} must not contain bare rgb()/rgba() colors`);
    assert.doesNotMatch(clean, /border-radius\s*:\s*50%/, `${name} must not define circular decorative dots`);

    for (const match of clean.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
      assert.ok(allowedPx.has(match[0]), `${name} contains disallowed bare pixel value: ${match[0]}`);
    }

    assert.match(clean, /@media\s*\(prefers-reduced-motion:\s*reduce\)/, `${name} must honor prefers-reduced-motion`);
    assert.match(clean, /:root\[data-motion='reduced'\]/, `${name} must honor data-motion='reduced'`);
  }

  // research-rsi.css scopes full-width form controls to forms & hides collapsed FinGPT sidebar bleed
  const rsiCss = fs.readFileSync(RESEARCH_RSI_CSS, 'utf8');
  assert.match(rsiCss, /\.rwb-rsi\s+form\s+:is\(input,\s*select,\s*textarea\)/);
  assert.match(rsiCss, /\.rwb-rsi\s+form\s+fieldset/);
  assert.match(rsiCss, /rwb-single-sidebar-shell:not\(\.navigation-open\):has\(:is\(\.rwb-rsi,\s*\[data-claw-projects\]\)\)/);
  assert.match(rsiCss, /\.rsi-workflow-stepper/);
  assert.match(rsiCss, /\.rwb-rsi\s+\.rsi-project-source\s*\{[^}]*flex:\s*0\s+1\s+auto;[^}]*max-inline-size:\s*28rem;/);
  assert.match(rsiCss, /\.rwb-rsi\s+\.rsi-project-title\s*\{[^}]*flex:\s*0\s+1\s+auto;/);
  assert.doesNotMatch(rsiCss, /^\.rwb-rsi\s+:is\(input,\s*select,\s*textarea\)/m);

  // rsi-evidence-polish.css defines single-row stepper, full-width paper PDF canvas, and compact checklist
  const polishCss = fs.readFileSync(POLISH_CSS, 'utf8');
  assert.match(polishCss, /\.rwb-rsi\s+\.rsi-page-stepper\s*\{[^}]*flex-wrap:\s*nowrap/);
  assert.match(polishCss, /\.rwb-rsi\s+\.rsi-page-select\s*\{[^}]*width:\s*auto/);
  assert.match(polishCss, /\.rwb-rsi\s+\.rsi-pdf-canvas\s*\{/);
  assert.match(polishCss, /\.rwb-rsi\s+\.rsi-pdf-page-image\s*\{/);
  assert.match(polishCss, /\.rwb-rsi\s+\.rsi-evidence-list\s*\{[^}]*padding-block-end:\s*var\(--space-12\)/);
  assert.match(polishCss, /\.rwb-rsi\s+\.rsi-evidence-card-compact\s*\{/);
  assert.match(polishCss, /font-family:\s*var\(--font-num\)/);
  assert.match(polishCss, /font-variant-numeric:\s*tabular-nums/);
});

test('M2 Evidence V2: TSX components enforce zero inline svg, valid ShellIcon names, and security guardrails', () => {
  const iconsSrc = fs.readFileSync(ICONS_TSX, 'utf8');

  for (const file of [RESEARCH_RSI_TSX, EVIDENCE_WB_TSX]) {
    const src = fs.readFileSync(file, 'utf8');
    const name = path.basename(file);
    assert.doesNotMatch(src, /<svg\b/i, `${name} must not render inline <svg>; use ShellIcon`);
    assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${name} must never use dangerouslySetInnerHTML`);
    assert.doesNotMatch(src, /\bwindow\.(?:confirm|alert|prompt)\b/, `${name} must not call native dialogs`);

    for (const match of src.matchAll(/<ShellIcon\s+name="([^"]+)"/g)) {
      const iconName = match[1];
      assert.match(
        iconsSrc,
        new RegExp(`\\b${iconName}\\s*:`),
        `${name} references unregistered ShellIcon "${iconName}"`,
      );
    }
  }
});

test('M2 Evidence V2: ResearchRsi compresses chrome into 2-row workflow header with stepper, primary CTAs & inline extract drawer', () => {
  const src = fs.readFileSync(RESEARCH_RSI_TSX, 'utf8');

  // Fetches draft metadata for all non-reviewer stages
  assert.match(src, /const draftIdForSource = data && !\('reason' in data\) && !reviewer \? data\.draft_id : ''/);
  assert.match(src, /title:\s*draft\.source\?\.title \|\| undefined/);
  assert.match(src, /href:\s*draft\.source\?\.href \|\| undefined/);

  // Compact 2-row header with RSI workflow stepper & primary CTAs
  assert.match(src, /data-rsi-project-header=""/);
  assert.match(src, /data-draft-id=\{data\.draft_id\}/);
  assert.match(src, /data-rsi-workflow-stepper=""/);
  assert.match(src, /label:\s*'研报解读'/);
  assert.match(src, /label:\s*'数据核验'/);
  assert.match(src, /label:\s*'持续改进'/);
  assert.match(src, /data-rsi-more-menu=""/);
  assert.match(src, /data-rsi-primary-cta="extract"/);
  assert.match(src, /data-rsi-primary-cta="batch-confirm"/);
  assert.match(src, /data-rsi-primary-cta="next-coverage"/);
  assert.match(src, /data-rsi-inline-extract=""/);
  assert.match(src, /cleanReportDisplayTitle\(sourceTitle\)/);

  // Hides redundant outer stage header when viewing a concrete project
  assert.match(src, /\{!hasProject \? \(/);

  // Utility disclosures appear AFTER RsiEvidenceWorkbench
  const wbIdx = src.indexOf('<RsiEvidenceWorkbench');
  const footerIdx = src.indexOf('data-rsi-utility-footer=""');
  const stopIdx = src.indexOf('项目停止与恢复');
  assert.ok(wbIdx > 0 && footerIdx > wbIdx, 'Utility footer must appear below RsiEvidenceWorkbench');
  assert.ok(stopIdx > wbIdx, '项目停止与恢复 must appear below RsiEvidenceWorkbench');
});

test('M2 Evidence V2: pure helpers cleanReportDisplayTitle, clampPdfZoom, buildPdfPageImageSrc, formatPageRanges, filterEvidenceByTab & sortEvidenceForResearcher', async () => {
  const iconsSrc = fs.readFileSync(ICONS_TSX, 'utf8');
  const {
    cleanReportDisplayTitle,
    clampPdfZoom,
    buildPdfPageImageSrc,
    formatPageRanges,
    evidenceKindMeta,
    sortEvidenceForResearcher,
    isLowPriorityNoiseItem,
    buildPdfPageSrc,
    filterEvidenceByTab,
  } = await loadPureHelpers(EVIDENCE_WB_TSX, 'RsiEvidenceWorkbench');

  // 1. cleanReportDisplayTitle
  assert.equal(
    cleanReportDisplayTitle('20261106_广发证券_红利指数择时研究框架探索-五维度绝对收益仓位管理.pdf'),
    '广发证券 · 红利指数择时研究框架探索-五维度绝对收益仓位管理',
  );
  assert.equal(cleanReportDisplayTitle('2026-07-28_国泰海通_行业轮动.PDF'), '国泰海通 · 行业轮动');
  assert.equal(cleanReportDisplayTitle('plain_report.pdf'), 'plain · report');
  assert.equal(cleanReportDisplayTitle(''), '');

  // 2. clampPdfZoom & buildPdfPageImageSrc
  assert.equal(clampPdfZoom(60), 80);
  assert.equal(clampPdfZoom(100), 100);
  assert.equal(clampPdfZoom(125), 120);
  assert.equal(clampPdfZoom(260), 200);
  assert.equal(clampPdfZoom(Number.NaN), 100);
  assert.equal(
    buildPdfPageImageSrc('/abc123/rsi', 10),
    '/api/research/research-drafts/abc123/rsi/pages/10/image',
  );
  assert.equal(
    buildPdfPageImageSrc('/abc123/rsi', 0),
    '/api/research/research-drafts/abc123/rsi/pages/1/image',
  );

  // 3. formatPageRanges
  assert.equal(formatPageRanges([]), '');
  assert.equal(formatPageRanges([7]), '第 7 页');
  assert.equal(
    formatPageRanges([1, 2, 3, 4, 5, 6, 7, 8, 9, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25]),
    '第 1–9、13–25 页（共 22 页）',
  );

  // 4. Complete Chinese evidenceKindMeta
  const expectedDisplayLabels = {
    rule: '策略规则',
    formula: '计算公式',
    table: '数据表',
    chart: '图表结论',
    clause: '口径条款',
    citation: '来源引用',
    reference: '来源引用',
    footnote: '表注说明',
    text: '正文要点',
    assumption: '前提假设',
    parameter: '策略参数',
    definition: '指标定义',
    metric: '指标定义',
  };
  for (const [kind, expectedDisplay] of Object.entries(expectedDisplayLabels)) {
    const meta = evidenceKindMeta(kind);
    assert.equal(meta.displayLabel, expectedDisplay);
    assert.doesNotMatch(meta.displayLabel, /[A-Za-z]/);
    assert.match(iconsSrc, new RegExp(`\\b${meta.icon}\\s*:`));
  }
  assert.equal(evidenceKindMeta('mystery_english_kind').displayLabel, '原文要点');

  // 5. sortEvidenceForResearcher & filterEvidenceByTab
  const rawItems = [
    { id: 'fn-nonkey', page: 1, locator: '表注1', quote: '数据来源Wind', kind: 'footnote', key: false, rule: '数据来源说明', verification: { decision: 'confirmed' } },
    { id: 'noise', page: 2, locator: '金[T融a工bl程e_PageText]', quote: 'Table_PageText', kind: 'text', key: false, rule: '页眉' },
    { id: 'table-key-p10', page: 10, locator: '表2', quote: '回测收益', kind: 'table', key: true, rule: '择时胜率提升', verification: { decision: 'uncertain' } },
    { id: 'rule-key-p12', page: 12, locator: '规则1', quote: '仓位阈值', kind: 'rule', key: true, rule: '超过80%减仓', verification: { decision: 'rejected' } },
    { id: 'rule-key-p4', page: 4, locator: '规则0', quote: '月度调仓', kind: 'rule', key: true, rule: '月末调仓' },
    { id: 'formula-nonkey', page: 3, locator: '公式1', quote: 'Z-score', kind: 'formula', key: false, rule: '标准化计算' },
  ];
  assert.equal(isLowPriorityNoiseItem(rawItems[1]), true);
  assert.equal(isLowPriorityNoiseItem(rawItems[3]), false);

  const sorted = sortEvidenceForResearcher(rawItems);
  assert.deepEqual(
    sorted.map((item) => item.id),
    ['rule-key-p4', 'rule-key-p12', 'table-key-p10', 'formula-nonkey', 'fn-nonkey', 'noise'],
  );
  assert.deepEqual(filterEvidenceByTab(sorted, 'key').map((i) => i.id), ['rule-key-p4', 'rule-key-p12', 'table-key-p10']);
  assert.deepEqual(filterEvidenceByTab(sorted, 'flagged').map((i) => i.id), ['rule-key-p12', 'table-key-p10']);
  assert.deepEqual(filterEvidenceByTab(sorted, 'confirmed').map((i) => i.id), ['fn-nonkey']);
  assert.equal(filterEvidenceByTab(sorted, 'all').length, 6);

  // 6. buildPdfPageSrc
  assert.equal(buildPdfPageSrc('/api/research/uploads/report.pdf', 10), '/api/research/uploads/report.pdf#page=10&view=FitH');
});

test('M2 Evidence V2: RsiEvidenceWorkbench uses full-width PNG paper viewer, zoom, single filter bar, collapsed quotes & 1-click instant confirm', () => {
  const src = fs.readFileSync(EVIDENCE_WB_TSX, 'utf8');

  // Crisp PNG paper PDF viewer (NO ugly dark-frame iframe!) + zoom controls + text fallback
  assert.match(src, /data-rsi-pdf-canvas=""/);
  assert.match(src, /data-rsi-pdf-page-img=""/);
  assert.doesNotMatch(src, /<iframe\b/, 'V2 must render crisp PNG page image instead of dark-frame PDF iframe');
  assert.match(src, /data-rsi-pdf-zoom=""/);
  assert.match(src, /data-rsi-zoom-out=""/);
  assert.match(src, /data-rsi-zoom-in=""/);
  assert.match(src, /data-rsi-zoom-reset=""/);
  assert.match(src, /label:\s*'原页'/);
  assert.match(src, /label:\s*'文本'/);
  assert.match(src, /data-rsi-raw-pdf-link=""/);
  assert.match(src, /data-rsi-card-more=\{item\.id\}/);

  // Compact 2-line researcher header + single filter bar (no giant 1.3% progress bars)
  assert.match(src, /data-rsi-progress="coverage"/);
  assert.match(src, /data-rsi-progress="key_verification"/);
  assert.match(src, /data-rsi-checklist-filter=""/);
  assert.doesNotMatch(src, /rsi-progress-track/, 'V2 replaces giant progress bar tracks with crisp 1-line reading summary');

  // High-density cards: conclusion-first, quote collapsed by default, 1-click instant confirm
  const ruleIdx = src.indexOf('className="rsi-evidence-rule"');
  const quoteIdx = src.indexOf('className="rsi-evidence-quote"');
  assert.ok(ruleIdx > 0 && quoteIdx > ruleIdx, 'Takeaway (rsi-evidence-rule) must render BEFORE verbatim quote');
  assert.match(src, /quoteText && isQuoteExpanded/);
  assert.match(src, /handleInstantConfirm\(item\.id\)/);
  assert.match(src, /已对照原页核验确认/);
  assert.match(src, /data-rsi-locate-item=\{item\.id\}/);
});

test('M2 Evidence V2: built shell-dist bundles paper PDF viewer, workflow stepper & compact checklist styles', (t) => {
  if (!fs.existsSync(SHELL_DIST_JS) || !fs.existsSync(SHELL_DIST_CSS)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_JS}`);
    }
    t.skip('shell-dist not built in pre-build unit lane');
    return;
  }

  let bundleJs = fs.readFileSync(SHELL_DIST_JS, 'utf8');
  const chunksDir = path.join(path.dirname(SHELL_DIST_JS), 'chunks');
  if (fs.existsSync(chunksDir)) {
    for (const file of fs.readdirSync(chunksDir).sort()) {
      if (file.endsWith('.js')) bundleJs += '\n' + fs.readFileSync(path.join(chunksDir, file), 'utf8');
    }
  }
  const bundleCss = fs.readFileSync(SHELL_DIST_CSS, 'utf8');

  assert.match(bundleJs, /原页/);
  assert.match(bundleJs, /一键确认核心要点/);
  assert.match(bundleJs, /研报解读/);
  assert.match(bundleJs, /data-rsi-pdf-page-img/);
  assert.match(bundleJs, /data-rsi-workflow-stepper/);
  assert.match(bundleJs, /data-rsi-more-menu/);
  assert.match(bundleJs, /data-rsi-card-more/);
  assert.match(bundleCss, /\.rsi-pdf-canvas/);
  assert.match(bundleCss, /\.rsi-pdf-page-image/);
  assert.match(bundleCss, /\.rsi-evidence-card-compact/);
  assert.match(bundleCss, /\.rsi-workflow-stepper/);
});
