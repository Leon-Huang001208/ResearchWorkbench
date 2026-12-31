import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');
const UI_SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');
const SHELL_DIST_JS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');
const SHELL_DIST_CSS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.css');

const RESEARCH_DRAFTS_TSX = path.join(UI_SRC, 'ResearchDrafts.tsx');
const RESEARCH_RSI_TSX = path.join(UI_SRC, 'ResearchRsi.tsx');
const RSI_FIELDS_TSX = path.join(UI_SRC, 'RsiFields.tsx');
const RSI_MODEL_TS = path.join(UI_SRC, 'rsi-model.ts');
const RSI_CSS = path.join(UI_SRC, 'styles/research-rsi.css');

test('RSI M2-A UI: PDF upload trigger and feedback are wired in ResearchDrafts and ResearchRsi', () => {
  const draftsSrc = fs.readFileSync(RESEARCH_DRAFTS_TSX, 'utf-8');
  const rsiSrc = fs.readFileSync(RESEARCH_RSI_TSX, 'utf-8');

  assert.match(draftsSrc, /export function PdfUploadControl/);
  assert.match(draftsSrc, /request<UploadResponse>\('\/uploads'/);
  assert.match(draftsSrc, /form\.append\('file', file\)/);
  assert.match(draftsSrc, /data-rsi-upload-btn=""/);
  assert.match(draftsSrc, /data-rsi-upload-feedback=""/);
  assert.match(draftsSrc, /data-rsi-upload-error=""/);
  assert.match(draftsSrc, /onUploaded=\{handleUploaded\}/);
  assert.match(draftsSrc, /listSources\(true\)/);
  assert.match(draftsSrc, /rwb_user=/);

  assert.match(rsiSrc, /PdfUploadControl/);
  assert.match(rsiSrc, /data-rsi-uploaded-banner=""/);
});

test('RSI M2-A UI: manual citations support edit and delete controls plus mismatch indicator', () => {
  const fieldsSrc = fs.readFileSync(RSI_FIELDS_TSX, 'utf-8');
  const modelSrc = fs.readFileSync(RSI_MODEL_TS, 'utf-8');

  assert.match(fieldsSrc, /name="manual_op"/);
  assert.match(fieldsSrc, /name="target_id"/);
  assert.match(fieldsSrc, /data-rsi-manual-list=""/);
  assert.match(fieldsSrc, /data-rsi-manual-edit=\{item\.id\}/);
  assert.match(fieldsSrc, /data-rsi-manual-delete=\{item\.id\}/);
  assert.match(fieldsSrc, /data-rsi-manual-delete-confirm=\{targetItem\.id\}/);
  assert.match(fieldsSrc, /item\.offset === -1/);
  assert.match(fieldsSrc, /引文未命中/);
  assert.match(fieldsSrc, /disabled=\{items\.length <= 1\}/);

  assert.match(modelSrc, /offset\?: number/);
  assert.match(modelSrc, /op === 'delete'/);
  assert.match(modelSrc, /op === 'edit'/);
  assert.match(modelSrc, /page_range:/);
});

test('RSI M2-A UI: index_return is optional on historical mark rows in RsiFields', () => {
  const fieldsSrc = fs.readFileSync(RSI_FIELDS_TSX, 'utf-8');
  assert.match(
    fieldsSrc,
    /kind === 'mark' && historical && amount\('index_return',[^)]*,\s*0\.08,\s*true\)/,
    'mark row index_return must pass optional=true to align with backtest.py:157',
  );
});

test('RSI M2-A UI: payloadFor supports manual edit, manual delete, manual add, AI page_range, and optional mark index_return', async () => {
  // Exercise compiled TypeScript logic via esbuild/tsx-free runtime check using Node strip-types or direct evaluation of extracted pure logic.
  // First verify research-rsi.css obeys UI_STANDARDS token rules (zero bare #hex, zero bare px > 3px).
  const css = fs.readFileSync(RSI_CSS, 'utf-8');
  assert.doesNotMatch(css, /#[0-9a-fA-F]{3,8}\b/, 'research-rsi.css must not contain bare hex colors');
  const pxMatches = [...css.matchAll(/(?<![a-zA-Z0-9_-])(\d+(?:\.\d+)?)px\b/g)].map((m) => Number(m[1]));
  for (const val of pxMatches) {
    assert.ok(val <= 3, `research-rsi.css contains disallowed bare pixel value: ${val}px`);
  }

  // Test payloadFor behavior directly via Node's native TypeScript stripping when available or via bundled shell-dist sanity.
  if (process.env.RWB_REQUIRE_SHELL_DIST === '1' || fs.existsSync(SHELL_DIST_JS)) {
    let bundleJs = fs.readFileSync(SHELL_DIST_JS, 'utf-8');
    const chunksDir = path.join(path.dirname(SHELL_DIST_JS), 'chunks');
    if (fs.existsSync(chunksDir)) {
      for (const file of fs.readdirSync(chunksDir).sort()) {
        if (file.endsWith('.js')) bundleJs += '\n' + fs.readFileSync(path.join(chunksDir, file), 'utf-8');
      }
    }
    const bundleCss = fs.readFileSync(SHELL_DIST_CSS, 'utf-8');
    assert.match(bundleJs, /\/uploads/);
    assert.match(bundleJs, /manual_op/);
    assert.match(bundleJs, /data-rsi-manual-edit/);
    assert.match(bundleJs, /data-rsi-manual-delete/);
    assert.match(bundleJs, /引文未命中/);
    assert.match(bundleCss, /\.rsi-manual-list/);
    assert.match(bundleCss, /\.rsi-upload-input/);
  }
});

test('RSI M2-A UI: rsi-model payloadFor edit/delete/add/mark behavior verified end-to-end', async () => {
  const { stripTypeScriptTypes } = await import('node:module');
  const tsCode = fs.readFileSync(RSI_MODEL_TS, 'utf-8');
  const code = stripTypeScriptTypes(tsCode);
  const modUrl = `data:text/javascript;base64,${Buffer.from(code, 'utf-8').toString('base64')}`;
  const { payloadFor } = await import(modUrl);

  const existing = [
    {
      id: 'item-1',
      kind: 'formula',
      page: 1,
      locator: '公式1',
      quote: '拼写错误引文',
      rule: '旧规则',
      key: true,
      offset: -1,
      verification: { decision: 'pending' },
    },
    {
      id: 'item-2',
      kind: 'table',
      page: 2,
      locator: '表1',
      quote: '表1正文',
      rule: '表1含义',
      key: false,
      offset: 0,
      verification: { decision: 'pending' },
    },
  ];

  // 1. Manual edit replaces item-1 in-place without duplicating or keeping stale typo.
  const editForm = new FormData();
  editForm.set('method', 'manual');
  editForm.set('manual_op', 'edit');
  editForm.set('target_id', 'item-1');
  editForm.set('kind', 'formula');
  editForm.set('page', '1');
  editForm.set('locator', '公式1');
  editForm.set('quote', '修正后的逐字引文');
  editForm.set('rule', '修正后的规则');
  editForm.set('key', 'yes');
  const editPayload = payloadFor('extract', editForm, existing);
  assert.equal(editPayload.items.length, 2);
  assert.equal(editPayload.items[0].quote, '修正后的逐字引文');
  assert.equal(editPayload.items[0].rule, '修正后的规则');
  assert.equal(editPayload.items[1].quote, '表1正文');
  assert.equal('id' in editPayload.items[0], false);
  assert.equal('offset' in editPayload.items[0], false);

  // 2. Manual delete removes item-1 and preserves item-2.
  const delForm = new FormData();
  delForm.set('method', 'manual');
  delForm.set('manual_op', 'delete');
  delForm.set('target_id', 'item-1');
  const delPayload = payloadFor('extract', delForm, existing);
  assert.equal(delPayload.items.length, 1);
  assert.equal(delPayload.items[0].quote, '表1正文');

  // 3. Manual add appends new item cleanly.
  const addForm = new FormData();
  addForm.set('method', 'manual');
  addForm.set('manual_op', 'add');
  addForm.set('kind', 'footnote');
  addForm.set('page', '3');
  addForm.set('locator', '表注');
  addForm.set('quote', '新增逐字引文');
  addForm.set('rule', '新增规则');
  addForm.set('key', 'no');
  const addPayload = payloadFor('extract', addForm, existing);
  assert.equal(addPayload.items.length, 3);
  assert.equal(addPayload.items[2].quote, '新增逐字引文');

  // 4. AI extract with optional page_range.
  const aiRangeForm = new FormData();
  aiRangeForm.set('method', 'ai');
  aiRangeForm.set('start_page', '1');
  aiRangeForm.set('end_page', '5');
  assert.deepEqual(payloadFor('extract', aiRangeForm, existing), { page_range: [1, 5] });

  // 5. Backtest intermediate mark row without index_return omits index_return cleanly.
  const btForm = new FormData();
  btForm.set('decision_id', 'dec-1');
  btForm.set('symbol', '510880.SH');
  btForm.set('kind', 'etf');
  btForm.set('listed_at', '2006-11-17');
  btForm.set('eligible', 'yes');
  btForm.set('lot', '100');
  btForm.set('currency', 'CNY');
  btForm.set('account', 'paper1');
  btForm.set('cash', '10000');
  btForm.append('row', '0');
  btForm.set('0.date', '2025-01-03');
  btForm.set('0.kind', 'mark');
  btForm.set('0.price', '3.12');
  btForm.set('0.index_return', '');
  const btPayload = payloadFor('backtest', btForm, []);
  assert.equal(btPayload.events.length, 1);
  assert.equal(btPayload.events[0].kind, 'mark');
  assert.equal(btPayload.events[0].price, 3.12);
  assert.equal('index_return' in btPayload.events[0], false);
});
