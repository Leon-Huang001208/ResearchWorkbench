import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const ROOT = path.resolve(import.meta.dirname, '../..');
const SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');

test('Phase 3C ReportQualityReviewPanel exposes 8-dim policy, 6-state bar, diff & inline annotations', () => {
  const panel = fs.readFileSync(path.join(SRC, 'ReportQualityReviewPanel.tsx'), 'utf8');
  assert.match(panel, /export function WorkflowQualityPolicySection/);
  assert.match(panel, /export function RunQualityReviewSection/);
  assert.match(panel, /\/api\/research\/report-workflows\/\$\{encodeURIComponent\(workflowId\)\}\/quality-policy/);
  assert.match(panel, /\/api\/research\/report-runs\/\$\{encodeURIComponent\(runId\)\}\/quality-check/);
  assert.match(panel, /\/api\/research\/report-runs\/\$\{encodeURIComponent\(runId\)\}\/review-pack/);
  assert.match(panel, /\/api\/research\/report-runs\/\$\{encodeURIComponent\(runId\)\}\/annotations/);
  assert.match(panel, /六项独立状态与八维质检/);
  assert.match(panel, /数据核验/);
  assert.match(panel, /内容质量/);
  assert.match(panel, /文件质量/);
  assert.match(panel, /人工审阅/);
  assert.match(panel, /正式定稿/);
  assert.match(panel, /实际交付/);
  assert.match(panel, /带说明接受/);
  assert.doesNotMatch(panel, /#[0-9a-fA-F]{3,8}\b/);
});

test('Phase 3C mounts quality review sections in ReportsWorkspace and ReportEditor', () => {
  const workspace = [
    fs.readFileSync(path.join(SRC, 'ReportsWorkspace.tsx'), 'utf8'),
    fs.readFileSync(path.join(SRC, 'reports/ReportSeriesView.tsx'), 'utf8'),
    fs.readFileSync(path.join(SRC, 'reports/ReportSeriesSettingsDrawer.tsx'), 'utf8'),
  ].join('\n');
  const editor = [
    fs.readFileSync(path.join(SRC, 'ReportEditor.tsx'), 'utf8'),
    fs.readFileSync(path.join(SRC, 'reports/editor/ReportReaderCanvas.tsx'), 'utf8'),
    fs.readFileSync(path.join(SRC, 'reports/editor/ReportClaudeSidebar.tsx'), 'utf8'),
  ].join('\n');
  assert.match(workspace, /WorkflowQualityPolicySection/);
  assert.match(workspace, /RunQualityReviewSection/);
  assert.match(editor, /RunQualityReviewSection/);
});
