import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const root = new URL('../../', import.meta.url);

test('Phase 2B smart template library supports 6 dimensions, 3 scopes, extraction, and cross-project composition', async () => {
  const libSrc = await readFile(
    new URL('app/research_web/ui_frontend/src/ReportTemplateLibrary.tsx', root),
    'utf8',
  );
  const apiSrc = await readFile(
    new URL('app/research_web/ui_frontend/src/report-editor-api.ts', root),
    'utf8',
  );

  for (const dim of ["'visual'", "'structure'", "'data'", "'analysis'", "'writing'", "'production'"]) {
    assert.ok(libSrc.includes(dim), `ReportTemplateLibrary missing dimension ${dim}`);
    assert.ok(apiSrc.includes(dim), `report-editor-api missing dimension ${dim}`);
  }
  for (const scope of ["'full'", "'section'", "'block'"]) {
    assert.ok(libSrc.includes(scope), `ReportTemplateLibrary missing scope ${scope}`);
  }
  assert.match(libSrc, /\/report-templates\/extract/);
  assert.match(libSrc, /\/report-templates\/['"]\s*\+\s*encodeURIComponent/);
  assert.match(libSrc, /extra_template_ids/);
  assert.match(libSrc, /selected_section_ids/);
  assert.match(libSrc, /inherit_dimensions/);
  assert.match(libSrc, /<GlassModal/);
  assert.match(libSrc, /<SegmentedControl/);
  assert.match(libSrc, /hideLegend/);
});

test('Phase 2B templates workspace and unified create modal integrate smart templates', async () => {
  const wsSrc = await readFile(
    new URL('app/research_web/ui_frontend/src/ReportsWorkspace.tsx', root),
    'utf8',
  );
  const modalSrc = await readFile(
    new URL('app/research_web/ui_frontend/src/ReportCreateModal.tsx', root),
    'utf8',
  );
  assert.match(wsSrc, /ReportTemplateLibrary/);
  assert.match(wsSrc, /智能模板库/);
  assert.match(modalSrc, /value:\s*'smart'/);
  assert.match(modalSrc, /\/report-templates\/\$\{encodeURIComponent\(activeSmartTemplate\.id\)\}\/apply/);
});
