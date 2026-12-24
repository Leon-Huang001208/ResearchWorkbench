import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = process.cwd();

test('Phase 4B ReportKnowledgeInsightsPanel exposes KB policy, incremental ingest, library search & viewpoint trace', () => {
  const src = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/ReportKnowledgeInsightsPanel.tsx'),
    'utf8',
  );
  assert.match(src, /export function WorkflowKnowledgePolicySection/);
  assert.match(src, /export function RunKnowledgeIngestSection/);
  assert.match(src, /export function ReportLibraryInsightsSection/);
  assert.match(src, /\/knowledge-policy/);
  assert.match(src, /\/knowledge-ingest/);
  assert.match(src, /\/report-library\/search/);
  assert.match(src, /\/report-viewpoints\/trace/);
  assert.match(src, /\/verify/);
});

test('Phase 4B mounts knowledge policy, ingest and library insights across ReportsWorkspace, ReportEditor and ReportDesk', () => {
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
  const desk = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/ReportDesk.tsx'),
    'utf8',
  );
  assert.match(ws, /WorkflowKnowledgePolicySection/);
  assert.match(ws, /RunKnowledgeIngestSection/);
  assert.match(ed, /RunKnowledgeIngestSection/);
  assert.match(desk, /ReportLibraryInsightsSection/);
});
