import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const ROOT = path.resolve(import.meta.dirname, '../..');
const SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');

test('Phase 3B ReportProductionControlPanel exposes trigger dedup, recovery switching and budget ledger', () => {
  const panel = fs.readFileSync(path.join(SRC, 'ReportProductionControlPanel.tsx'), 'utf8');
  assert.match(panel, /export function WorkflowProductionControlSection/);
  assert.match(panel, /export function RunProductionControlSection/);
  assert.match(panel, /\/api\/research\/report-workflows\/\$\{encodeURIComponent\(workflowId\)\}\/production-control/);
  assert.match(panel, /\/api\/research\/report-runs\/\$\{encodeURIComponent\(runId\)\}\/budget/);
  assert.match(panel, /条件触发去重、断点恢复与预算策略/);
  assert.match(panel, /已触达预算上限，暂停新增付费调用/);
  assert.match(panel, /实际回传/);
  assert.match(panel, /估算/);
  assert.match(panel, /未知/);
  assert.doesNotMatch(panel, /#[0-9a-fA-F]{3,8}\b/);
});

test('Phase 3B mounts production control sections in ReportsWorkspace', () => {
  const workspace = [
    fs.readFileSync(path.join(SRC, 'ReportsWorkspace.tsx'), 'utf8'),
    fs.readFileSync(path.join(SRC, 'reports/ReportSeriesView.tsx'), 'utf8'),
    fs.readFileSync(path.join(SRC, 'reports/ReportSeriesSettingsDrawer.tsx'), 'utf8'),
  ].join('\n');
  assert.match(workspace, /WorkflowProductionControlSection/);
  assert.match(workspace, /RunProductionControlSection/);
});
