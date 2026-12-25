import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const ROOT = path.resolve(import.meta.dirname, '../..');
const SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');

test('Phase 3A ReportOrchestrationPanel exposes L0-L5 depths, institute division, capability tiers and save-as-workflow', () => {
  const panel = fs.readFileSync(path.join(SRC, 'ReportOrchestrationPanel.tsx'), 'utf8');
  assert.match(panel, /export function WorkflowOrchestrationSection/);
  assert.match(panel, /export function RunCollaborationSection/);
  assert.match(panel, /export function SaveAsWorkflowModal/);
  assert.match(panel, /\/api\/research\/report-workflows\/\$\{encodeURIComponent\(workflowId\)\}\/orchestration/);
  assert.match(panel, /\/api\/research\/report-runs\/\$\{encodeURIComponent\(runId\)\}\/collaborations/);
  assert.match(panel, /\/api\/research\/report-runs\/\$\{encodeURIComponent\(runId\)\}\/save-as-workflow/);
  assert.match(panel, /研究深度、研究所分工与能力约束/);
  assert.match(panel, /保存为生产流程/);
  assert.match(panel, /追加章节协作/);
  assert.match(panel, /必用/);
  assert.match(panel, /推荐/);
  assert.match(panel, /可选/);
  assert.match(panel, /禁用/);
  assert.doesNotMatch(panel, /#[0-9a-fA-F]{3,8}\b/);
});

test('Phase 3A mounts orchestration & collaboration panels in ReportsWorkspace and ReportEditor', () => {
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
  assert.match(workspace, /WorkflowOrchestrationSection/);
  assert.match(workspace, /RunCollaborationSection/);
  assert.match(editor, /RunCollaborationSection/);
});
