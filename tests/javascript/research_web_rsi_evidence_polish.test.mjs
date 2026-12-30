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

test('M2 Evidence Polish: CSS stylesheets strictly satisfy UI_STANDARDS token, hairline & single-row stepper rules', () => {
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

  // research-rsi.css must scope full-width form controls to forms (never breaking workbench page-select or SegmentedControl)
  const rsiCss = fs.readFileSync(RESEARCH_RSI_CSS, 'utf8');
  assert.match(rsiCss, /\.rwb-rsi\s+form\s+:is\(input,\s*select,\s*textarea\)/);
  assert.match(rsiCss, /\.rwb-rsi\s+form\s+fieldset/);
  assert.doesNotMatch(rsiCss, /^\.rwb-rsi\s+:is\(input,\s*select,\s*textarea\)/m);

  // rsi-evidence-polish.css must lock horizontal single-row page stepper & embedded PDF frame
  const polishCss = fs.readFileSync(POLISH_CSS, 'utf8');
  assert.match(polishCss, /\.rwb-rsi\s+\.rsi-page-stepper\s*\{[^}]*flex-wrap:\s*nowrap/);
  assert.match(polishCss, /\.rwb-rsi\s+\.rsi-page-select\s*\{[^}]*width:\s*auto/);
  assert.match(polishCss, /\.rwb-rsi\s+\.rsi-pdf-embed\s*\{/);
  assert.match(polishCss, /font-family:\s*var\(--font-num\)/);
  assert.match(polishCss, /font-variant-numeric:\s*tabular-nums/);
});

test('M2 Evidence Polish: TSX components enforce zero inline svg, valid ShellIcon names, and security guardrails', () => {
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

test('M2 Evidence Polish: ResearchRsi header hides raw draft hash, fetches sourceTitle for all stages, and moves utility disclosures below workbench', () => {
  const src = fs.readFileSync(RESEARCH_RSI_TSX, 'utf8');

  // Fetches draft metadata for all non-reviewer stages (not gated by stage === 'evidence')
  assert.match(src, /const draftIdForSource = data && !\('reason' in data\) && !reviewer \? data\.draft_id : ''/);
  assert.match(src, /title:\s*draft\.source\?\.title \|\| undefined/);
  assert.match(src, /href:\s*draft\.source\?\.href \|\| undefined/);

  // Quiet header bar with data-draft-id and tooltip-only hash
  assert.match(src, /data-rsi-project-header=""/);
  assert.match(src, /data-draft-id=\{data\.draft_id\}/);
  assert.match(src, /data-tooltip=\{`项目编号 \$\{data\.draft_id\}`\}/);
  assert.match(src, /修订 v\{data\.revision\}/);
  assert.doesNotMatch(src, /<Badge>\{modeName\(data\.mode\)\}<\/Badge>\s*\{data\.draft_id\}/);

  // Passes clean sourceTitle to RsiEvidenceWorkbench
  assert.match(src, /<RsiEvidenceWorkbench[\s\S]*sourceTitle=\{sourceTitle\}/);

  // Utility disclosures (controls/history) appear AFTER RsiEvidenceWorkbench in JSX
  const wbIdx = src.indexOf('<RsiEvidenceWorkbench');
  const footerIdx = src.indexOf('data-rsi-utility-footer=""');
  const stopIdx = src.indexOf('项目停止与恢复');
  assert.ok(wbIdx > 0 && footerIdx > wbIdx, 'Utility footer must appear below RsiEvidenceWorkbench');
  assert.ok(stopIdx > wbIdx, '项目停止与恢复 must appear below RsiEvidenceWorkbench, not in the top header');
});

test('M2 Evidence Polish: pure helpers formatPageRanges, evidenceKindMeta, sortEvidenceForResearcher, buildPdfPageSrc', async () => {
  const iconsSrc = fs.readFileSync(ICONS_TSX, 'utf8');
  const {
    formatPageRanges,
    evidenceKindMeta,
    sortEvidenceForResearcher,
    isLowPriorityNoiseItem,
    buildPdfPageSrc,
  } = await loadPureHelpers(EVIDENCE_WB_TSX, 'RsiEvidenceWorkbench');

  // 1. formatPageRanges
  assert.equal(formatPageRanges([]), '');
  assert.equal(formatPageRanges([0, -1, Number.NaN, 1.5]), '');
  assert.equal(formatPageRanges([7]), '第 7 页');
  assert.equal(formatPageRanges([3, 1, 2, 2]), '第 1–3 页（共 3 页）');
  assert.equal(
    formatPageRanges([1, 2, 3, 4, 5, 6, 7, 8, 9, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25]),
    '第 1–9、13–25 页（共 22 页）',
  );
  assert.equal(formatPageRanges([2, 5, 6, 10]), '第 2、5–6、10 页（共 4 页）');

  // 2. Complete Chinese evidenceKindMeta (zero English leaks) & registered icons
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
    assert.equal(meta.displayLabel, expectedDisplay, `kind "${kind}" displayLabel mismatch`);
    assert.doesNotMatch(meta.displayLabel, /[A-Za-z]/, `kind "${kind}" displayLabel must be Chinese`);
    assert.doesNotMatch(meta.label, /[A-Za-z]/, `kind "${kind}" label must be Chinese`);
    assert.match(iconsSrc, new RegExp(`\\b${meta.icon}\\s*:`), `kind "${kind}" icon "${meta.icon}" must exist in icons.tsx`);
  }
  // Unknown English kind never leaks raw string
  const unknownMeta = evidenceKindMeta('mystery_english_kind');
  assert.equal(unknownMeta.label, '原文要点');
  assert.equal(unknownMeta.displayLabel, '原文要点');
  assert.doesNotMatch(unknownMeta.label, /[A-Za-z]/);

  // 3. sortEvidenceForResearcher: key first, garbled noise last, substantive kinds before footnotes, page ascending
  const rawItems = [
    { id: 'fn-nonkey', page: 1, locator: '表注1', quote: '数据来源Wind', kind: 'footnote', key: false, rule: '数据来源说明' },
    { id: 'noise', page: 2, locator: '金[T融a工bl程e_PageText]', quote: 'Table_PageText', kind: 'text', key: false, rule: '页眉' },
    { id: 'table-key-p10', page: 10, locator: '表2', quote: '回测收益', kind: 'table', key: true, rule: '择时胜率提升' },
    { id: 'rule-key-p12', page: 12, locator: '规则1', quote: '仓位阈值', kind: 'rule', key: true, rule: '超过80%减仓' },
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

  // 4. buildPdfPageSrc
  assert.equal(
    buildPdfPageSrc('/api/research/uploads/report.pdf', 10),
    '/api/research/uploads/report.pdf#page=10&view=FitH',
  );
  assert.equal(
    buildPdfPageSrc('/api/research/uploads/report.pdf#page=2', 5),
    '/api/research/uploads/report.pdf#page=5&view=FitH',
  );
  assert.equal(
    buildPdfPageSrc('/api/research/uploads/report.pdf', 0),
    '/api/research/uploads/report.pdf#page=1&view=FitH',
  );
});

test('M2 Evidence Polish: RsiEvidenceWorkbench embedded PDF default, clean meta, key-first focus & conclusion-first card layout', () => {
  const src = fs.readFileSync(EVIDENCE_WB_TSX, 'utf8');

  // Imports dedicated polish CSS
  assert.match(src, /import '\.\.\/styles\/rsi-evidence-polish\.css';/);

  // Embedded PDF viewer default + SegmentedControl switcher + locate banner
  assert.match(src, /label:\s*'PDF 原页'/);
  assert.match(src, /label:\s*'纯文本核对'/);
  assert.match(src, /data-rsi-pdf-frame=""/);
  assert.match(src, /data-rsi-pdf-locate-bar=""/);
  assert.match(src, /查看纯文本逐字高亮/);
  assert.match(src, /data-rsi-raw-pdf-link=""/);

  // Clean source title meta (no raw upload:id splashed directly in visible text)
  assert.match(src, /sourceTitle\?: string;/);
  assert.match(src, /displaySourceTitle = sourceTitle\?\.trim\(\) \|\| '研报原件'/);
  assert.doesNotMatch(src, /`\$\{pageData\.source_id\} · 版本 \$\{pageData\.version\.slice\(0, 12\)\}`/);

  // Clear human progress summary & compact page ranges
  assert.match(src, /已提取覆盖/);
  assert.match(src, /关键规则核验/);
  assert.match(src, /formatPageRanges\(coverage\.missing\)/);

  // Key-first filter control
  assert.match(src, /data-rsi-key-filter=""/);
  assert.match(src, /label:\s*'关键要点'/);
  assert.match(src, /label:\s*'全部条目'/);

  // Conclusion-first card layout: <p className="rsi-evidence-rule"> precedes <blockquote className="rsi-evidence-quote">
  const ruleIdx = src.indexOf('className="rsi-evidence-rule"');
  const quoteIdx = src.indexOf('className="rsi-evidence-quote"');
  assert.ok(ruleIdx > 0 && quoteIdx > ruleIdx, 'Takeaway (rsi-evidence-rule) must render BEFORE verbatim quote (rsi-evidence-quote)');
  assert.match(src, /data-rsi-quote-toggle=\{item\.id\}/);
  assert.match(src, /原文摘录/);
  assert.match(src, /展开原文/);
  assert.match(src, /收起原文/);
});

test('M2 Evidence Polish: built shell-dist bundles polish styles and embedded PDF evidence UI', (t) => {
  if (!fs.existsSync(SHELL_DIST_JS) || !fs.existsSync(SHELL_DIST_CSS)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_JS}`);
    }
    t.skip('shell-dist not built in pre-build unit lane');
    return;
  }

  const bundleJs = fs.readFileSync(SHELL_DIST_JS, 'utf8');
  const bundleCss = fs.readFileSync(SHELL_DIST_CSS, 'utf8');

  assert.match(bundleJs, /PDF 原页/);
  assert.match(bundleJs, /纯文本核对/);
  assert.match(bundleJs, /查看纯文本逐字高亮/);
  assert.match(bundleJs, /已提取覆盖/);
  assert.match(bundleJs, /关键规则核验/);
  assert.match(bundleJs, /关键要点/);
  assert.match(bundleJs, /data-rsi-pdf-frame/);
  assert.match(bundleJs, /data-rsi-project-header/);
  assert.match(bundleCss, /\.rsi-pdf-embed/);
  assert.match(bundleCss, /\.rsi-project-header/);
  assert.match(bundleCss, /\.rsi-utility-details/);
  assert.match(bundleCss, /\.rsi-evidence-quote-block/);
});
