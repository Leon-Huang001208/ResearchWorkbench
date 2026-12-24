import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = process.cwd();

test('Phase 4A ReportAccessCollabPanel exposes space policy, 15-action ACL, chapters, merge & verify', () => {
  const src = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/ReportAccessCollabPanel.tsx'),
    'utf8',
  );
  assert.match(src, /export function WorkflowAccessPolicySection/);
  assert.match(src, /export function RunAccessCollabSection/);
  assert.match(src, /\/access-policy/);
  assert.match(src, /\/collaboration/);
  assert.match(src, /\/shares/);
  assert.match(src, /\/revoke/);
  assert.match(src, /\/chapters/);
  assert.match(src, /\/conflicts/);
  assert.match(src, /\/access-check/);
});

test('Phase 4A mounts access policy and collaboration sections in ReportsWorkspace and ReportEditor', () => {
  const ws = [
    fs.readFileSync(
      path.join(ROOT, 'app/research_web/ui_frontend/src/ReportsWorkspace.tsx'),
      'utf8',
    ),
    fs.readFileSync(
      path.join(ROOT, 'app/research_web/ui_frontend/src/reports/ReportSeriesView.tsx'),
      'utf8',
    ),
    fs.readFileSync(
      path.join(ROOT, 'app/research_web/ui_frontend/src/reports/ReportSeriesSettingsDrawer.tsx'),
      'utf8',
    ),
  ].join('\n');
  const ed = [
    fs.readFileSync(path.join(ROOT, 'app/research_web/ui_frontend/src/ReportEditor.tsx'), 'utf8'),
    fs.readFileSync(
      path.join(ROOT, 'app/research_web/ui_frontend/src/reports/editor/ReportReaderCanvas.tsx'),
      'utf8',
    ),
    fs.readFileSync(
      path.join(ROOT, 'app/research_web/ui_frontend/src/reports/editor/ReportClaudeSidebar.tsx'),
      'utf8',
    ),
  ].join('\n');
  assert.match(ws, /WorkflowAccessPolicySection/);
  assert.match(ws, /RunAccessCollabSection/);
  assert.match(ed, /RunAccessCollabSection/);
});
