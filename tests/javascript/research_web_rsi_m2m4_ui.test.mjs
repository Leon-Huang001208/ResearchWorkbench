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

const RESEARCH_DRAFTS_TSX = path.join(UI_SRC, 'ResearchDrafts.tsx');
const LOCAL_PICKER_TSX = path.join(UI_SRC, 'rsi/LocalReportPickerModal.tsx');
const EVIDENCE_WB_TSX = path.join(UI_SRC, 'rsi/RsiEvidenceWorkbench.tsx');
const COVERAGE_MATRIX_TSX = path.join(UI_SRC, 'rsi/RsiCoverageMatrix.tsx');
const REPRO_COMPARE_TSX = path.join(UI_SRC, 'rsi/RsiReproductionCompare.tsx');
const M2M4_CSS = path.join(UI_SRC, 'styles/rsi-workbench-m2m4.css');

/**
 * Load pure TypeScript helper functions declared above the main React component
 * in a TSX file using Node's built-in stripTypeScriptTypes (zero external deps).
 */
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

test('RSI M2-M4 UI: CSS and TSX files strictly obey UI_STANDARDS.md token and security guardrails', () => {
  const css = fs.readFileSync(M2M4_CSS, 'utf8');
  const withoutComments = css.replace(/\/\*[\s\S]*?\*\//g, '');

  // Zero bare hex colors
  assert.doesNotMatch(withoutComments, /#[0-9a-fA-F]{3,8}\b/, 'rsi-workbench-m2m4.css must not contain bare hex colors');
  // Zero bare rgb()/rgba() colors
  assert.doesNotMatch(withoutComments, /\brgba?\s*\(/i, 'rsi-workbench-m2m4.css must not contain rgb()/rgba() literals');
  // Zero disallowed bare px (> 3px or fractional px)
  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  for (const match of withoutComments.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(allowedPx.has(match[0]), `rsi-workbench-m2m4.css contains disallowed bare pixel value: ${match[0]}`);
  }
  // Zero decorative circular status dots
  assert.doesNotMatch(withoutComments, /border-radius\s*:\s*50%/, 'must not define circular decorative dots');
  // Must consume semantic tokens & tabular-nums financial font
  assert.match(withoutComments, /var\(--color-success-bg\)/);
  assert.match(withoutComments, /var\(--color-warning-bg\)/);
  assert.match(withoutComments, /var\(--color-danger-bg\)/);
  assert.match(withoutComments, /var\(--font-num\)/);
  assert.match(withoutComments, /font-variant-numeric:\s*tabular-nums/);
  // KPI strip must not use vertical dividers
  const kpiBlock = withoutComments.match(/\.rsi-kpi-item\s*\{[^}]*\}/)?.[0] ?? '';
  assert.doesNotMatch(kpiBlock, /border-inline|border-left|border-right/, 'KPI strip items must not have vertical dividers');

  // TSX guardrails across all 4 new components
  for (const file of [LOCAL_PICKER_TSX, EVIDENCE_WB_TSX, COVERAGE_MATRIX_TSX, REPRO_COMPARE_TSX]) {
    const src = fs.readFileSync(file, 'utf8');
    assert.doesNotMatch(src, /<svg\b/i, `${path.basename(file)} must not contain inline <svg>; use ShellIcon`);
    assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${path.basename(file)} must never use dangerouslySetInnerHTML`);
    assert.doesNotMatch(src, /\bwindow\.(?:confirm|alert|prompt)\b/, `${path.basename(file)} must not call native dialogs`);
  }
});

test('RSI M1 UI: LocalReportPickerModal & ResearchDrafts wiring, API paths, and error classification', async () => {
  const draftsSrc = fs.readFileSync(RESEARCH_DRAFTS_TSX, 'utf8');
  const pickerSrc = fs.readFileSync(LOCAL_PICKER_TSX, 'utf8');

  // ResearchDrafts mounts LocalReportImportControl alongside PdfUploadControl and refreshes sources
  assert.match(draftsSrc, /export \{ LocalReportImportControl, LocalReportPickerModal \}/);
  assert.match(draftsSrc, /<LocalReportImportControl current=\{current\} onImported=\{handleLocalImported\} \/>/);
  assert.match(draftsSrc, /const handleLocalImported = \(imported: Source\) =>/);
  assert.match(draftsSrc, /void listSources\(true\)/);

  // LocalReportPickerModal contract
  assert.match(pickerSrc, /<GlassModal[\s\S]*size="lg"/);
  assert.match(pickerSrc, /'\/local-catalog\/import'/);
  assert.match(pickerSrc, /\{ rel_path: item\.rel_path \}/);
  assert.match(pickerSrc, /从本地研报库导入/);
  assert.match(pickerSrc, /导入到草稿源/);
  assert.match(pickerSrc, /已导入/);
  assert.match(pickerSrc, /data-local-catalog-unavailable=""/);
  assert.match(pickerSrc, /data-local-catalog-permission=""/);
  assert.match(pickerSrc, /data-tooltip=\{item\.filename\}/);

  // Execute pure helpers
  const {
    formatCatalogFileSize,
    buildLocalCatalogPath,
    classifyLocalCatalogError,
  } = await loadPureHelpers(LOCAL_PICKER_TSX, 'LocalReportPickerModal');

  assert.equal(formatCatalogFileSize(null), '--');
  assert.equal(formatCatalogFileSize(-5), '--');
  assert.equal(formatCatalogFileSize(512), '512 B');
  assert.equal(formatCatalogFileSize(1536), '1.5 KB');
  assert.equal(formatCatalogFileSize(2 * 1024 * 1024), '2.00 MB');

  assert.equal(
    buildLocalCatalogPath(' 红利 ', '广发证券', 50),
    '/local-catalog?q=%E7%BA%A2%E5%88%A9&broker=%E5%B9%BF%E5%8F%91%E8%AF%81%E5%88%B8&limit=50',
  );
  assert.equal(buildLocalCatalogPath('', '', 500), '/local-catalog?q=&broker=&limit=200');

  assert.equal(classifyLocalCatalogError({ status: 403, code: 'upload_identity_required' }).kind, 'permission');
  assert.equal(classifyLocalCatalogError({ status: 401 }).kind, 'permission');
  assert.equal(classifyLocalCatalogError({ status: 503, code: 'workdisk_unmounted' }).kind, 'unavailable');
  assert.equal(classifyLocalCatalogError({ status: 500, message: 'boom' }).kind, 'error');
  assert.equal(classifyLocalCatalogError({ status: 500, message: 'boom' }).message, 'boom');
});

test('RSI M2-A UI: RsiEvidenceWorkbench ratio honesty, filtering, quote highlighting, and contracts', async () => {
  const src = fs.readFileSync(EVIDENCE_WB_TSX, 'utf8');

  // Contract checks: left/right panes, page fetch, highlight mark, safe link, SegmentedControl, quick-verify
  assert.match(src, /`\$\{basePath\}\/pages\/\$\{targetPage\}`/);
  assert.match(src, /<mark[\s\S]*data-rsi-quote-mark=""/);
  assert.match(src, /sanitizeHref\(rawPdfHref\)/);
  assert.match(src, /原文覆盖率/);
  assert.match(src, /关键项人工核验率/);
  assert.match(src, /<SegmentedControl[\s\S]*hideLegend/);
  assert.match(src, /data-rsi-locate-item=\{item\.id\}/);
  assert.match(src, /onQuickVerify\(verifyTarget\.itemId, verifyTarget\.decision, trimmed\)/);
  assert.match(src, /disabled=\{quoteMissing \|\| verifyPending\}/);
  assert.match(src, /data-rsi-page-permission-error=""/);
  assert.match(src, /data-tooltip=\{item\.locator\}/);

  // Execute pure helpers
  const {
    normalizeVerificationStatus,
    evidenceKindMeta,
    computeRatioDisplay,
    filterEvidenceItems,
    splitQuoteHighlight,
  } = await loadPureHelpers(EVIDENCE_WB_TSX, 'RsiEvidenceWorkbench');

  // Honest unknown denominator handling
  const unknownRatio = computeRatioDisplay({ numerator: 320, denominator: null, unit: '非空白字符' });
  assert.equal(unknownRatio.unknownDenominator, true);
  assert.equal(unknownRatio.percent, null);
  assert.equal(unknownRatio.label, '分母未知');
  assert.match(unknownRatio.fraction, /分母未知/);

  const zeroDenom = computeRatioDisplay({ numerator: 0, denominator: 0 });
  assert.equal(zeroDenom.unknownDenominator, true);
  assert.equal(zeroDenom.label, '分母未知');

  const validRatio = computeRatioDisplay({ numerator: 3, denominator: 4 }, '关键项');
  assert.equal(validRatio.unknownDenominator, false);
  assert.equal(validRatio.percent, 75);
  assert.equal(validRatio.label, '75.0%');
  assert.equal(validRatio.fraction, '3 / 4 关键项');

  // Status normalization & filtering
  assert.equal(normalizeVerificationStatus('confirmed'), 'confirmed');
  assert.equal(normalizeVerificationStatus('uncertain'), 'uncertain');
  assert.equal(normalizeVerificationStatus('rejected'), 'rejected');
  assert.equal(normalizeVerificationStatus(undefined), 'pending');
  assert.equal(normalizeVerificationStatus('weird'), 'pending');

  const sampleItems = [
    { id: '1', page: 1, locator: '公式1', quote: 'PB分位', kind: 'formula', key: true, rule: 'r1', verification: { decision: 'confirmed' } },
    { id: '2', page: 2, locator: '表1', quote: '回测表', kind: 'table', key: false, rule: 'r2', verification: { decision: 'pending' } },
    { id: '3', page: 3, locator: '表注', quote: '注释', kind: 'footnote', key: true, rule: 'r3', verification: { decision: 'uncertain' } },
    { id: '4', page: 4, locator: '引文', quote: '来源', kind: 'citation', key: false, rule: 'r4', verification: { decision: 'rejected' } },
  ];
  assert.equal(filterEvidenceItems(sampleItems, 'all').length, 4);
  assert.deepEqual(filterEvidenceItems(sampleItems, 'confirmed').map((i) => i.id), ['1']);
  assert.deepEqual(filterEvidenceItems(sampleItems, 'pending').map((i) => i.id), ['2']);
  assert.deepEqual(filterEvidenceItems(sampleItems, 'uncertain').map((i) => i.id), ['3']);
  assert.deepEqual(filterEvidenceItems(sampleItems, 'rejected').map((i) => i.id), ['4']);

  // Kind meta
  assert.equal(evidenceKindMeta('formula').label, '公式');
  assert.equal(evidenceKindMeta('table').label, '表格');
  assert.equal(evidenceKindMeta('footnote').label, '表注');
  assert.equal(evidenceKindMeta('citation').label, '引文');

  // Exact quote highlighting
  const hit = splitQuoteHighlight('前文 PB(LF)分位>=80%减仓 后文', 'PB(LF)分位>=80%减仓');
  assert.equal(hit.found, true);
  assert.equal(hit.before, '前文 ');
  assert.equal(hit.match, 'PB(LF)分位>=80%减仓');
  assert.equal(hit.after, ' 后文');

  const miss = splitQuoteHighlight('本页无此句', '不存在的引文');
  assert.equal(miss.found, false);
});

test('RSI M2-B UI: RsiCoverageMatrix provenance badges, 60-month grid, cell tones, and tooltips', async () => {
  const src = fs.readFileSync(COVERAGE_MATRIX_TSX, 'utf8');

  assert.match(src, /data-rsi-coverage-matrix=""/);
  assert.match(src, /data-coverage-kpi=\{fieldItem\.field\}/);
  assert.match(src, /data-provenance=\{prov\.key\}/);
  assert.match(src, /data-coverage-cell=\{periodKey\}/);
  assert.match(src, /data-tooltip=\{tooltip\}/);
  assert.match(src, /post_hoc_export_unverified/);

  const {
    classifyFieldProvenance,
    classifyCoverageCellTone,
    buildCoverageTooltip,
    buildYearMonthGrid,
    formatCoverageReason,
  } = await loadPureHelpers(COVERAGE_MATRIX_TSX, 'RsiCoverageMatrix');

  // Provenance classification
  assert.equal(
    classifyFieldProvenance([
      { period: '2024-01', status: 'ready', provenance_mode: 'realtime_captured' },
    ]).key,
    'realtime_captured',
  );
  assert.equal(
    classifyFieldProvenance([
      { period: '2024-01', status: 'ready', provenance_mode: 'historical_vintage' },
    ]).key,
    'historical_vintage',
  );
  assert.equal(
    classifyFieldProvenance([
      { period: '2024-01', status: 'blocked', provenance_mode: 'historical_vintage', post_hoc_export_unverified: true },
    ]).key,
    'post_hoc_export_unverified',
  );
  // Acknowledged post-hoc export falls back to historical_vintage cleanly
  assert.equal(
    classifyFieldProvenance([
      {
        period: '2024-01',
        status: 'ready',
        provenance_mode: 'historical_vintage',
        post_hoc_export_unverified: true,
        post_hoc_acknowledged: true,
      },
    ]).key,
    'historical_vintage',
  );

  // Cell tone classification
  assert.equal(classifyCoverageCellTone({ period: '2024-01', status: 'ready', value: 1.12 }), 'ready');
  assert.equal(classifyCoverageCellTone({ period: '2024-02', status: 'pending', reason: 'incomplete_period' }), 'warning');
  assert.equal(
    classifyCoverageCellTone({ period: '2024-03', status: 'blocked', reason: 'post_hoc_export_unverified', post_hoc_export_unverified: true }),
    'warning',
  );
  assert.equal(classifyCoverageCellTone({ period: '2024-04', status: 'blocked', reason: 'missing_binding' }), 'danger');
  assert.equal(classifyCoverageCellTone(undefined), 'empty');

  // Tooltip contains period, observed_trading_date, available_at, and gap reason
  const tip = buildCoverageTooltip('pb', {
    period: '2024-06',
    status: 'blocked',
    reason: 'after_cutoff',
    observed_trading_date: '2024-06-28',
    available_at: '2024-07-02T09:00:00Z',
  });
  assert.match(tip, /pb · 2024-06/);
  assert.match(tip, /2024-06-28/);
  assert.match(tip, /2024-07-02T09:00:00Z/);
  assert.match(tip, /可见时间晚于月末截止点/);
  assert.equal(formatCoverageReason('realtime_capture_required'), '前向期必须实时采集');

  // Build 60-month grid across 5 years (2020-01 .. 2024-12)
  const sixtyPoints = [];
  for (let y = 2020; y <= 2024; y += 1) {
    for (let m = 1; m <= 12; m += 1) {
      sixtyPoints.push({
        period: `${y}-${String(m).padStart(2, '0')}`,
        status: y === 2020 && m <= 2 ? 'pending' : 'ready',
        value: 1 + m / 100,
      });
    }
  }
  const grid = buildYearMonthGrid(sixtyPoints);
  assert.deepEqual(grid.years, ['2020', '2021', '2022', '2023', '2024']);
  assert.equal(Object.keys(grid.cellsByYear['2024']).length, 12);
  assert.equal(grid.cellsByYear['2020'][1].status, 'pending');
  assert.equal(grid.cellsByYear['2024'][12].period, '2024-12');
});

test('RSI M3 UI: RsiReproductionCompare 3-version diffs, first divergence, and tabular formatting', async () => {
  const src = fs.readFileSync(REPRO_COMPARE_TSX, 'utf8');

  assert.match(src, /data-rsi-reproduction-compare=""/);
  assert.match(src, /data-rsi-divergence-banner=/);
  assert.match(src, /data-first-divergence=\{row\.isFirstDivergence \? 'true' : undefined\}/);
  assert.match(src, /<SegmentedControl[\s\S]*hideLegend/);
  assert.match(src, /H00922\.CSI 原版/);
  assert.match(src, /HSSCSOY 迁移/);

  const {
    variantDisplayMeta,
    formatTargetPct,
    formatSignedDeltaPct,
    computeVersionComparisonModel,
  } = await loadPureHelpers(REPRO_COMPARE_TSX, 'RsiReproductionCompare');

  // Financial formatting rules: + prefix on positive delta, -- on missing
  assert.equal(formatTargetPct(1), '100.0%');
  assert.equal(formatTargetPct(0.8), '80.0%');
  assert.equal(formatTargetPct(null), '--');
  assert.equal(formatSignedDeltaPct(0.2), '+20.0%');
  assert.equal(formatSignedDeltaPct(-0.2), '-20.0%');
  assert.equal(formatSignedDeltaPct(0), '0.0%');
  assert.equal(formatSignedDeltaPct(undefined), '--');

  assert.equal(variantDisplayMeta({ variant: 'original', parameters: { market: 'H00922.CSI' } }).title, 'H00922.CSI 原版');
  assert.equal(variantDisplayMeta({ variant: 'migration', target_market: 'HSSCSOY' }).title, 'HSSCSOY 迁移');
  assert.equal(variantDisplayMeta({ variant: 'innovation' }).title, '创新版');

  // 3-version model with backend comparison
  const runs = [
    {
      id: 'run-innov',
      variant: 'innovation',
      status: 'complete',
      parameters: { market: 'H00922.CSI', threshold: 0.75, window: 60, reduction: 0.2 },
      periods: [
        { period: '2024-11', pb: 1.05, percentile: 0.76, triggered: true, target: 0.8 },
        { period: '2024-12', pb: 1.12, percentile: 0.85, triggered: true, target: 0.8 },
      ],
    },
    {
      id: 'run-mig',
      variant: 'migration',
      status: 'complete',
      target_market: 'HSSCSOY',
      parameters: { market: 'HSSCSOY', threshold: 0.8, window: 60, reduction: 0.2 },
      periods: [
        { period: '2024-11', pb: 0.65, percentile: 0.4, triggered: false, target: 1.0 },
        { period: '2024-12', pb: 0.7, percentile: 0.5, triggered: false, target: 1.0 },
      ],
    },
    {
      id: 'run-orig',
      variant: 'original',
      status: 'complete',
      parameters: { market: 'H00922.CSI', threshold: 0.8, window: 60, reduction: 0.2 },
      periods: [
        { period: '2024-11', pb: 1.05, percentile: 0.76, triggered: false, target: 1.0 },
        { period: '2024-12', pb: 1.12, percentile: 0.85, triggered: true, target: 0.8 },
      ],
    },
  ];

  const comparison = {
    status: 'complete',
    run_ids: ['run-orig', 'run-mig', 'run-innov'],
    first_difference: '2024-11',
    reason: 'triggered、target',
    parameter_differences: [
      { run_id: 'run-mig', changes: { market: ['H00922.CSI', 'HSSCSOY'] } },
      { run_id: 'run-innov', changes: { threshold: [0.8, 0.75] } },
    ],
    impact: [
      {
        period: '2024-11',
        run_id: 'run-innov',
        fields: ['triggered', 'target'],
        values: { triggered: [false, true], target: [1.0, 0.8] },
        action_changed: true,
      },
      {
        period: '2024-12',
        run_id: 'run-mig',
        fields: ['pb', 'percentile', 'triggered', 'target'],
        values: { target: [0.8, 1.0] },
        action_changed: true,
      },
    ],
  };

  const model = computeVersionComparisonModel(runs, comparison);
  assert.deepEqual(model.orderedRuns.map((r) => r.variant), ['original', 'migration', 'innovation']);
  assert.equal(model.baselineRun.id, 'run-orig');
  assert.equal(model.firstDivergencePeriod, '2024-11');
  assert.equal(model.firstDivergenceCause, '触发状态、目标仓位');
  assert.equal(model.divergentCount, 2);
  assert.equal(model.actionChangedCount, 2);
  assert.equal(model.paramDiffsByRunId['run-mig'][0].after, 'HSSCSOY');
  assert.equal(model.paramDiffsByRunId['run-innov'][0].after, '75%');
  assert.equal(model.rows[0].isFirstDivergence, true);
  assert.equal(model.rows[0].deltasByRunId['run-innov'], -0.2);
  assert.equal(model.rows[1].deltasByRunId['run-mig'], 0.2);

  // Derived fallback without explicit comparison payload also finds divergence cleanly
  const derivedModel = computeVersionComparisonModel(runs, null);
  assert.equal(derivedModel.firstDivergencePeriod, '2024-11');
  assert.equal(derivedModel.divergentCount, 2);

  // Aligned runs report zero divergence cleanly
  const alignedRuns = [
    {
      id: 'r1',
      variant: 'original',
      status: 'complete',
      parameters: { market: 'H00922.CSI', threshold: 0.8, window: 60, reduction: 0.2 },
      periods: [{ period: '2024-12', pb: 1.0, percentile: 0.5, triggered: false, target: 1.0 }],
    },
    {
      id: 'r2',
      variant: 'migration',
      status: 'complete',
      parameters: { market: 'HSSCSOY', threshold: 0.8, window: 60, reduction: 0.2 },
      periods: [{ period: '2024-12', pb: 1.0, percentile: 0.5, triggered: false, target: 1.0 }],
    },
  ];
  const alignedModel = computeVersionComparisonModel(alignedRuns, null);
  assert.equal(alignedModel.firstDivergencePeriod, null);
  assert.equal(alignedModel.divergentCount, 0);
  assert.equal(alignedModel.firstDivergenceCause, '冻结容差内一致');
});

test('RSI M2-M4 UI: built shell-dist bundles LocalReportPickerModal and M2-M4 styles', (t) => {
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

  assert.match(bundleJs, /从本地研报库导入/);
  assert.match(bundleJs, /\/local-catalog\/import/);
  assert.match(bundleJs, /data-rsi-local-catalog-btn/);
  assert.match(bundleJs, /data-local-report-picker/);
  assert.match(bundleCss, /\.rsi-local-picker/);
  assert.match(bundleCss, /\.rsi-evidence-split/);
  assert.match(bundleCss, /\.rsi-matrix-cell/);
  assert.match(bundleCss, /\.rsi-compare-table/);
});
