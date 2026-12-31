import test from 'node:test';
import assert from 'node:assert/strict';
import { readdir, readFile } from 'node:fs/promises';

const root = new URL('../../', import.meta.url);

test('Phase 2C binding confirmation and cross-period smart update modals follow UI standards and contracts', async () => {
  const modalSrc = await readFile(
    new URL('app/research_web/ui_frontend/src/ReportBindingUpdateModals.tsx', root),
    'utf8',
  );
  const libSrc = await readFile(
    new URL('app/research_web/ui_frontend/src/ReportTemplateLibrary.tsx', root),
    'utf8',
  );

  assert.match(modalSrc, /\/bindings/);
  assert.match(modalSrc, /\/smart-update/);
  assert.match(modalSrc, /keep_image/);
  assert.match(modalSrc, /classified_default/);
  assert.match(modalSrc, /confirm_each/);
  assert.match(modalSrc, /'auto'/);
  assert.match(modalSrc, /<GlassModal/);
  assert.match(modalSrc, /<SegmentedControl/);
  assert.match(modalSrc, /hideLegend/);
  assert.match(libSrc, /TemplateBindingsModal/);
  assert.match(libSrc, /SmartUpdateModal/);
  assert.match(libSrc, /绑定确认/);
  assert.match(libSrc, /智能更新/);
});

test('Phase 2C style rules panel and editor smart-update review integrate properly', async () => {
  const rulesSrc = await readFile(
    new URL('app/research_web/ui_frontend/src/ReportStyleRulesPanel.tsx', root),
    'utf8',
  );
  const wsSrc = await readFile(
    new URL('app/research_web/ui_frontend/src/ReportsWorkspace.tsx', root),
    'utf8',
  );
  const readerDir = new URL('app/research_web/ui_frontend/src/reports/editor/reader/', root);
  const readerEntries = (await readdir(readerDir)).filter((f) => f.endsWith('.ts') || f.endsWith('.tsx')).sort();
  const editorSrc = [
    await readFile(new URL('app/research_web/ui_frontend/src/ReportEditor.tsx', root), 'utf8'),
    await readFile(new URL('app/research_web/ui_frontend/src/reports/editor/ReportReaderCanvas.tsx', root), 'utf8'),
    ...(await Promise.all(readerEntries.map((f) => readFile(new URL(f, readerDir), 'utf8')))),
    await readFile(new URL('app/research_web/ui_frontend/src/reports/editor/ReportClaudeSidebar.tsx', root), 'utf8'),
  ].join('\n');

  assert.match(rulesSrc, /\/report-style-rules/);
  assert.match(rulesSrc, /propose_from_diff/);
  assert.match(rulesSrc, /确认生效/);
  assert.match(wsSrc, /ReportStyleRulesPanel/);
  assert.match(wsSrc, /风格与长期规则/);
  assert.match(editorSrc, /\/smart-update\/apply-item/);
  assert.match(editorSrc, /data-smart-update-panel/);
  assert.match(editorSrc, /沉淀本次修改为长期规则/);
});
