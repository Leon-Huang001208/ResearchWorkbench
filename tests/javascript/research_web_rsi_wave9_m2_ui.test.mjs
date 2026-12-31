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

const EVIDENCE_WB_TSX = path.join(UI_SRC, 'rsi/RsiEvidenceWorkbench.tsx');
const COVERAGE_MATRIX_TSX = path.join(UI_SRC, 'rsi/RsiCoverageMatrix.tsx');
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

test('Wave 9 M2: rsi-evidence-polish.css obeys V3 editorial, zero-pill, token & dual reduced-motion standards', () => {
  const raw = fs.readFileSync(POLISH_CSS, 'utf8');
  const clean = raw.replace(/\/\*[\s\S]*?\*\//g, '');
  const allowedPx = new Set(['0px', '1px', '2px', '3px']);

  assert.doesNotMatch(clean, /#[0-9a-fA-F]{3,8}\b/, 'must not contain bare hex colors');
  assert.doesNotMatch(clean, /\brgba?\s*\(/i, 'must not contain bare rgb()/rgba() colors');
  assert.doesNotMatch(clean, /border-radius\s*:\s*50%/, 'must not define circular decorative dots');
  assert.doesNotMatch(clean, /var\(--radius-pill\)/, 'must not add pill/capsule radii');

  for (const match of clean.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(allowedPx.has(match[0]), `disallowed bare pixel value: ${match[0]}`);
  }

  // Left-accent subtle active card focus (non-pill, zero bottom inset shadow)
  assert.match(clean, /\.rwb-rsi\s+\.rsi-evidence-card-compact\s*\{[^}]*border-inline-start:\s*2px solid transparent;/);
  assert.match(
    clean,
    /\.rwb-rsi\s+\.rsi-evidence-card-compact\[data-active='true'\]\s*\{[^}]*border-inline-start-color:\s*var\(--accent\);/,
  );

  // Quiet hairline search, pure-text toggle, shortcut hint & borderless template readiness strip
  assert.match(clean, /\.rwb-rsi\s+\.rsi-triage-bar\s*\{/);
  assert.match(clean, /\.rwb-rsi\s+\.rsi-triage-search\s*\{[^}]*border-block-end:\s*1px solid var\(--line\);[^}]*background:\s*transparent;/);
  assert.match(clean, /\.rwb-rsi\s+\.rsi-triage-page-toggle\s*\{[^}]*border-radius:\s*0;[^}]*background:\s*transparent;/);
  assert.match(clean, /\.rwb-rsi\s+\.rsi-shortcut-hint\s*\{/);
  assert.match(
    clean,
    /\.rwb-rsi\s+\.rsi-template-readiness-strip\s*\{[^}]*border:\s*0;[^}]*border-radius:\s*0;[^}]*background:\s*transparent;/,
  );
  assert.match(clean, /\.rsi-template-readiness-item\[data-tone='success'\]\s+strong/);
  assert.match(clean, /\.rsi-template-readiness-item\[data-tone='warning'\]\s+strong/);
  assert.match(clean, /\.rsi-template-readiness-item\[data-tone='danger'\]\s+strong/);

  // Dual reduced-motion covers new triage interactive elements
  assert.match(clean, /@media\s*\(prefers-reduced-motion:\s*reduce\)[\s\S]*\.rsi-triage-page-toggle/);
  assert.match(clean, /:root\[data-motion='reduced'\][\s\S]*\.rsi-triage-page-toggle/);
});

test('Wave 9 M2: TSX components obey security guardrails, valid ShellIcon names & Rules of Hooks', () => {
  const iconsSrc = fs.readFileSync(ICONS_TSX, 'utf8');

  for (const [file, componentName] of [
    [EVIDENCE_WB_TSX, 'RsiEvidenceWorkbench'],
    [COVERAGE_MATRIX_TSX, 'RsiCoverageMatrix'],
  ]) {
    const src = fs.readFileSync(file, 'utf8');
    const name = path.basename(file);
    assert.doesNotMatch(src, /<svg\b/i, `${name} must not render inline <svg>`);
    assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${name} must not use dangerouslySetInnerHTML`);
    assert.doesNotMatch(src, /\bwindow\.(?:confirm|alert|prompt)\b/, `${name} must not call native dialogs`);

    for (const match of src.matchAll(/<ShellIcon\s+name="([^"]+)"/g)) {
      const iconName = match[1];
      assert.match(
        iconsSrc,
        new RegExp(`\\b${iconName}\\s*:`),
        `${name} references unregistered ShellIcon "${iconName}"`,
      );
    }

    // Verify all React hooks inside component appear before any early `return`
    const startIdx = src.indexOf(`export function ${componentName}(`);
    assert.ok(startIdx > 0, `Could not locate ${componentName}`);
    const body = src.slice(startIdx);
    const firstReturnMatch = body.match(/\n  (?:if \([^)]+\) \{\s*\n\s*)?return[\s(]/);
    assert.ok(firstReturnMatch, `Could not locate first return in ${componentName}`);
    const afterFirstReturn = body.slice(firstReturnMatch.index + firstReturnMatch[0].length);
    const hookAfterReturn = afterFirstReturn.match(/\buse(?:State|Effect|Memo|Callback|Ref|Reducer)\s*(?:<[^>]+>)?\s*\(/);
    assert.equal(hookAfterReturn, null, `${componentName} must declare all hooks before any early return`);
  }
});

test('Wave 9 M2-A: filterEvidenceItems handles tab, case-insensitive keyword, page queries & onlyCurrentPage', async () => {
  const { filterEvidenceItems } = await loadPureHelpers(EVIDENCE_WB_TSX, 'RsiEvidenceWorkbench');

  const items = [
    {
      id: 'i1',
      page: 1,
      locator: '规则1 · 估值维度',
      quote: 'PB(LF) 过去60个月分位 >= 80% 时减仓',
      kind: 'rule',
      key: true,
      rule: '高估值区间降低红利仓位',
      verification: { decision: 'pending' },
    },
    {
      id: 'i2',
      page: 12,
      locator: '公式3 · MFI(14)',
      quote: 'Money Flow Index 低于 20 触发防守信号',
      kind: 'formula',
      key: true,
      rule: '量价资金流指标计算方式',
      verification: { decision: 'confirmed' },
    },
    {
      id: 'i3',
      page: 12,
      locator: '表4 · 历史回测',
      quote: '年化收益 12.4%，最大回撤 -8.1%',
      kind: 'table',
      key: false,
      rule: '2019-2024 样本回测表现',
      verification: { decision: 'uncertain' },
    },
    {
      id: 'i4',
      page: 21,
      locator: '表注2',
      quote: '数据来源：Wind 终端',
      kind: 'footnote',
      key: false,
      rule: '基准指数数据口径说明',
      verification: { decision: 'rejected' },
    },
  ];

  // Backward-compatible string status filter
  assert.equal(filterEvidenceItems(items, 'all').length, 4);
  assert.deepEqual(filterEvidenceItems(items, 'pending').map((x) => x.id), ['i1']);
  assert.deepEqual(filterEvidenceItems(items, 'confirmed').map((x) => x.id), ['i2']);
  assert.deepEqual(filterEvidenceItems(items, 'uncertain').map((x) => x.id), ['i3']);
  assert.deepEqual(filterEvidenceItems(items, 'rejected').map((x) => x.id), ['i4']);

  // Tab filtering via object options
  assert.deepEqual(filterEvidenceItems(items, { tab: 'key' }).map((x) => x.id), ['i1', 'i2']);
  assert.deepEqual(filterEvidenceItems(items, { tab: 'flagged' }).map((x) => x.id), ['i3', 'i4']);

  // Case-insensitive substring matching across locator, rule, quote, kind
  assert.deepEqual(filterEvidenceItems(items, { tab: 'all', keyword: 'mfi(14)' }).map((x) => x.id), ['i2']);
  assert.deepEqual(filterEvidenceItems(items, { tab: 'all', keyword: 'WIND' }).map((x) => x.id), ['i4']);
  assert.deepEqual(filterEvidenceItems(items, { tab: 'all', keyword: 'FORMULA' }).map((x) => x.id), ['i2']);
  assert.deepEqual(filterEvidenceItems(items, { tab: 'all', keyword: '降低红利仓位' }).map((x) => x.id), ['i1']);

  // Page matching: 第N页 / 第 N 页 / P.N / N (without falsely matching page 12 or 21 on "1")
  assert.deepEqual(filterEvidenceItems(items, { tab: 'all', keyword: '第12页' }).map((x) => x.id), ['i2', 'i3']);
  assert.deepEqual(filterEvidenceItems(items, { tab: 'all', keyword: '第 12 页' }).map((x) => x.id), ['i2', 'i3']);
  assert.deepEqual(filterEvidenceItems(items, { tab: 'all', keyword: 'p.12' }).map((x) => x.id), ['i2', 'i3']);
  assert.deepEqual(filterEvidenceItems(items, { tab: 'all', keyword: '21' }).map((x) => x.id), ['i4']);
  assert.deepEqual(filterEvidenceItems(items, { tab: 'all', keyword: '第1页' }).map((x) => x.id), ['i1']);

  // Current-page-only toggle + combined tab/keyword
  assert.deepEqual(
    filterEvidenceItems(items, { tab: 'all', onlyCurrentPage: true, currentPage: 12 }).map((x) => x.id),
    ['i2', 'i3'],
  );
  assert.deepEqual(
    filterEvidenceItems(items, { tab: 'key', onlyCurrentPage: true, currentPage: 12 }).map((x) => x.id),
    ['i2'],
  );
  assert.deepEqual(
    filterEvidenceItems(items, { tab: 'all', keyword: '回测', onlyCurrentPage: true, currentPage: 12 }).map((x) => x.id),
    ['i3'],
  );
  assert.deepEqual(
    filterEvidenceItems(items, { tab: 'all', keyword: '回测', onlyCurrentPage: true, currentPage: 1 }),
    [],
  );
});

test('Wave 9 M2-A: resolveEvidenceShortcutAction maps keys accurately and ignores inputs & modifiers', async () => {
  const { resolveEvidenceShortcutAction } = await loadPureHelpers(EVIDENCE_WB_TSX, 'RsiEvidenceWorkbench');

  // Core triage mappings
  assert.equal(resolveEvidenceShortcutAction('j', {}), 'next_item');
  assert.equal(resolveEvidenceShortcutAction('J', {}), 'next_item');
  assert.equal(resolveEvidenceShortcutAction('ArrowDown', {}), 'next_item');
  assert.equal(resolveEvidenceShortcutAction('k', {}), 'prev_item');
  assert.equal(resolveEvidenceShortcutAction('K', {}), 'prev_item');
  assert.equal(resolveEvidenceShortcutAction('ArrowUp', {}), 'prev_item');
  assert.equal(resolveEvidenceShortcutAction('c', {}), 'confirm_active');
  assert.equal(resolveEvidenceShortcutAction('C', {}), 'confirm_active');
  assert.equal(resolveEvidenceShortcutAction('[', {}), 'prev_page');
  assert.equal(resolveEvidenceShortcutAction(']', {}), 'next_page');
  assert.equal(resolveEvidenceShortcutAction('Escape', {}), 'clear_focus');

  // Unmapped keys return null
  assert.equal(resolveEvidenceShortcutAction('x', {}), null);
  assert.equal(resolveEvidenceShortcutAction('Enter', {}), null);
  assert.equal(resolveEvidenceShortcutAction('', {}), null);

  // Ignored inside INPUT / TEXTAREA / SELECT or contentEditable
  for (const tag of ['INPUT', 'TEXTAREA', 'SELECT', 'input', 'textarea', 'select']) {
    assert.equal(resolveEvidenceShortcutAction('j', { targetTagName: tag }), null);
    assert.equal(resolveEvidenceShortcutAction('c', { tagName: tag }), null);
    assert.equal(resolveEvidenceShortcutAction('[', { target: { tagName: tag } }), null);
    assert.equal(resolveEvidenceShortcutAction('Escape', { targetTagName: tag }), null);
  }
  assert.equal(resolveEvidenceShortcutAction('j', { isContentEditable: true }), null);
  assert.equal(resolveEvidenceShortcutAction('j', { target: { tagName: 'DIV', isContentEditable: true } }), null);

  // Ignored when modifier keys or IME composition / disabled are active
  assert.equal(resolveEvidenceShortcutAction('c', { metaKey: true }), null);
  assert.equal(resolveEvidenceShortcutAction('c', { ctrlKey: true }), null);
  assert.equal(resolveEvidenceShortcutAction('j', { altKey: true }), null);
  assert.equal(resolveEvidenceShortcutAction('j', { isComposing: true }), null);
  assert.equal(resolveEvidenceShortcutAction('j', { disabled: true }), null);

  // Normal non-input targets still resolve
  assert.equal(resolveEvidenceShortcutAction('j', { targetTagName: 'DIV' }), 'next_item');
  assert.equal(resolveEvidenceShortcutAction('c', { targetTagName: 'BODY' }), 'confirm_active');
});

test('Wave 9 M2-A: RsiEvidenceWorkbench wires triage toolbar, sequential page batch confirm & keyboard shortcuts', () => {
  const src = fs.readFileSync(EVIDENCE_WB_TSX, 'utf8');

  // Hairline search + pure-text toggle + shortcut hint
  assert.match(src, /placeholder="检索页码、规则或原文…"/);
  assert.match(src, /data-rsi-evidence-search=""/);
  assert.match(src, /data-rsi-only-current-page=""/);
  assert.match(src, /仅看本页 \(/);
  assert.match(src, /data-rsi-shortcut-hint=""/);
  assert.match(src, /J\/K 切换 · C 确认 · \[\/\] 翻页/);

  // Sequential current-page batch confirm contract
  assert.match(src, /const BATCH_CONFIRM_REASON = '已对照原页批量核验确认';/);
  assert.match(src, /data-rsi-batch-confirm-page=""/);
  assert.match(src, /批量确认本页待核验 \(\$\{currentPagePendingItems\.length\}\)/);
  assert.match(src, /核验中 \$\{batchConfirmState\.done\}\/\$\{batchConfirmState\.total\}…/);
  assert.match(src, /await onQuickVerify\(item\.id, 'confirmed', BATCH_CONFIRM_REASON\)/);
  assert.match(src, /if \(!mountedRef\.current \|\| !current\(\)\) break;/);
  assert.match(src, /if \(status === 401 \|\| status === 403\)/);
  assert.match(src, /本页批量核验部分失败/);

  // Keyboard listener wired cleanly with open-dialog guard
  assert.match(src, /document\.querySelector\('dialog\[open\]'\)/);
  assert.match(src, /window\.addEventListener\('keydown', listener\)/);
  assert.match(src, /window\.removeEventListener\('keydown', listener\)/);
});

test('Wave 9 M2-B: RsiCoverageMatrix adds technical indicator labels, exports summarizeTemplateReadiness & renders quiet strip', async () => {
  const src = fs.readFileSync(COVERAGE_MATRIX_TSX, 'utf8');

  // Renders quiet borderless inline strip inside readiness header
  assert.match(src, /data-rsi-template-readiness=""/);
  assert.match(src, /模板适配：/);
  assert.match(src, /data-template-id=\{tpl\.id\}/);
  const readinessIdx = src.indexOf('data-rsi-coverage-readiness=""');
  const stripIdx = src.indexOf('data-rsi-template-readiness=""');
  const kpiIdx = src.indexOf('className="rsi-kpi-strip"');
  assert.ok(readinessIdx > 0 && stripIdx > readinessIdx && kpiIdx > stripIdx);

  const {
    formatCoverageFieldLabel,
    summarizeTemplateReadiness,
  } = await loadPureHelpers(COVERAGE_MATRIX_TSX, 'RsiCoverageMatrix');

  // New technical indicator metadata + preserved existing mfi_14
  assert.deepEqual(formatCoverageFieldLabel('rsi_14'), { label: 'RSI(14) 相对强弱', group: '技术指标' });
  assert.deepEqual(formatCoverageFieldLabel('macd_hist'), { label: 'MACD 柱状线', group: '技术指标' });
  assert.deepEqual(formatCoverageFieldLabel('ma_spread'), { label: '均线偏离 MA20/60', group: '技术指标' });
  assert.deepEqual(formatCoverageFieldLabel('mfi_14'), { label: 'MFI(14) 资金流量', group: '价量' });

  const readyField = (field) => ({ field, expected: 60, available: 60, missing: 0, points: [] });
  const partialField = (field, available = 48, missing = 12) => ({
    field,
    expected: available + missing,
    available,
    missing,
    points: [],
  });

  // 1. Full readiness across all 3 groups
  const full = summarizeTemplateReadiness([
    readyField('cpi_yoy'),
    readyField('cgb_1y_ytm'),
    readyField('pb'),
    readyField('dividend_fund_aum'),
    readyField('dividend_fund_share'),
    readyField('volatility'),
    readyField('market_return'),
    readyField('mfi_14'),
    readyField('rsi_14'),
    readyField('macd_hist'),
    readyField('ma_spread'),
    readyField('index_return'),
  ]);
  assert.equal(full.gfFiveDim.readyCount, 8);
  assert.equal(full.gfFiveDim.totalCount, 8);
  assert.equal(full.gfFiveDim.ready, true);
  assert.equal(full.gfFiveDim.tone, 'success');
  assert.equal(full.gfFiveDim.statusText, '8/8');

  assert.equal(full.technicalIndicators.readyCount, 4);
  assert.equal(full.technicalIndicators.totalCount, 4);
  assert.equal(full.technicalIndicators.ready, true);
  assert.equal(full.technicalIndicators.tone, 'success');
  assert.equal(full.technicalIndicators.statusText, '4/4');

  assert.equal(full.benchmarkReturn.ready, true);
  assert.equal(full.benchmarkReturn.tone, 'success');
  assert.equal(full.benchmarkReturn.statusText, '已入库');
  assert.equal(full.inlineText, '模板适配：广发五维度 8/8 · 技术指标 4/4 · 基准收益 已入库');

  // 2. Partial coverage & gaps (partial fields must NOT count as ready)
  const partial = summarizeTemplateReadiness([
    readyField('pb_lf'), // canonical alias for pb
    readyField('volatility'),
    readyField('mfi_signal'), // canonical alias for mfi_14
    partialField('rsi_14', 40, 20),
    partialField('index_return', 55, 5),
  ]);
  assert.equal(partial.gfFiveDim.readyCount, 3);
  assert.equal(partial.gfFiveDim.statusText, '3/8');
  assert.equal(partial.gfFiveDim.tone, 'warning');
  assert.equal(partial.technicalIndicators.readyCount, 1);
  assert.equal(partial.technicalIndicators.statusText, '1/4');
  assert.equal(partial.technicalIndicators.tone, 'warning');
  assert.equal(partial.benchmarkReturn.ready, false);
  assert.equal(partial.benchmarkReturn.statusText, '有缺口');
  assert.equal(partial.benchmarkReturn.tone, 'danger');

  // 3. Empty snapshot stays calm neutral
  const empty = summarizeTemplateReadiness([]);
  assert.equal(empty.gfFiveDim.statusText, '0/8');
  assert.equal(empty.gfFiveDim.tone, 'neutral');
  assert.equal(empty.technicalIndicators.statusText, '0/4');
  assert.equal(empty.technicalIndicators.tone, 'neutral');
  assert.equal(empty.benchmarkReturn.statusText, '未入库');
  assert.equal(empty.benchmarkReturn.tone, 'neutral');
});
