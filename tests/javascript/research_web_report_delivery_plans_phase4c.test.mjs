import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = process.cwd();

test('Phase 4C ReportDeliveryPlanPanel exposes reusable delivery plans, multi-target execution & selective retry', () => {
  const src = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/ReportDeliveryPlanPanel.tsx'),
    'utf8',
  );
  assert.match(src, /export function WorkflowDeliveryPlansSection/);
  assert.match(src, /export function RunDeliveryExecutionSection/);
  assert.match(src, /\/delivery-plans/);
  assert.match(src, /\/deliveries\/execute/);
  assert.match(src, /\/retry-failed/);
});

test('Phase 4C mounts delivery plan and execution panels in ReportsWorkspace and ReportEditor', () => {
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
  assert.match(ws, /WorkflowDeliveryPlansSection/);
  assert.match(ws, /RunDeliveryExecutionSection/);
  assert.match(ed, /RunDeliveryExecutionSection/);
});
