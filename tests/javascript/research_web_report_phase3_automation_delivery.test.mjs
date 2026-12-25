import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.resolve(import.meta.dirname, '..', '..');
const SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');

test('Phase 3 wires R29/R34 Correction Center, Zero-LLM Rules Check, 3-Route Refresh & Delivery dry_run preview', () => {
  const ws = fs.readFileSync(path.join(SRC, 'ReportsWorkspace.tsx'), 'utf8');
  const desk = fs.readFileSync(path.join(SRC, 'ReportDesk.tsx'), 'utf8');
  const editor = fs.readFileSync(path.join(SRC, 'ReportEditor.tsx'), 'utf8');
  const sidebar = fs.readFileSync(path.join(SRC, 'reports/editor/ReportClaudeSidebar.tsx'), 'utf8');
  const series = fs.readFileSync(path.join(SRC, 'reports/ReportSeriesView.tsx'), 'utf8');
  const delivery = fs.readFileSync(path.join(SRC, 'ReportDeliveryPlanPanel.tsx'), 'utf8');
  const reportsCss = fs.readFileSync(path.join(SRC, 'styles/reports.css'), 'utf8');
  const editorCss = fs.readFileSync(path.join(SRC, 'styles/report-editor.css'), 'utf8');

  // 1. Global & Single-Run Correction Center wiring
  assert.match(ws, /ReportCorrectionCenterModal/);
  assert.match(ws, /data-open-correction-scan/);
  assert.match(ws, /更正影响扫描/);
  assert.match(desk, /ReportCorrectionCenterModal/);
  assert.match(desk, /data-open-correction-scan/);
  assert.match(editor, /ReportCorrectionCenterModal/);
  assert.match(editor, /onDerivedRevision/);
  assert.match(editor, /onJumpToDelivery/);

  // 2. Zero-LLM Rules Check & Citations embedded in Studio 审阅 tab (AI 助手 untouched)
  assert.match(sidebar, /ReportCitationRulesPanel/);
  assert.match(sidebar, /onAskAiFix/);
  assert.match(sidebar, /onFocusObject/);
  assert.match(sidebar, /onOpenCorrection/);

  // 3. 3-Route Periodic Refresh Panel in Governance Drawer
  assert.match(series, /data-report-refresh-panel/);
  assert.match(series, /fetchRefreshStatus/);
  assert.match(series, /triggerPeriodicRefresh/);
  assert.match(series, /datahub_pit/);
  assert.match(series, /excel_upload/);
  assert.match(series, /wind_excel/);
  assert.match(series, /需 Windows 真机/);

  // 4. Delivery dry_run Preview + Real Channels + Logic OS Viewpoint Sync
  assert.match(delivery, /fetchDeliveryChannels/);
  assert.match(delivery, /previewDeliveryExecution/);
  assert.match(delivery, /syncRunViewpointsToLogic/);
  assert.match(delivery, /data-delivery-preview-btn/);
  assert.match(delivery, /data-delivery-preview-modal/);
  assert.match(delivery, /data-delivery-confirm-push/);
  assert.match(delivery, /data-sync-viewpoints-logic/);

  // 5. Coordinated Phase 3 token-strict CSS classes
  for (const cls of [
    '.rwb-corr-modal',
    '.rwb-corr-flip',
    '.rwb-corr-handoff-card',
    '.rwb-refresh-card',
    '.rwb-deliv-preview-summary',
    '.rwb-deliv-preview-row',
  ]) {
    assert.ok(reportsCss.includes(cls), `reports.css missing ${cls}`);
  }
  for (const cls of ['.rwb-cr-panel', '.rwb-cr-metrics', '.rwb-cr-issue-row', '.rwb-cr-cit-row']) {
    assert.ok(editorCss.includes(cls), `report-editor.css missing ${cls}`);
  }

  // 6. Purity guard: zero #hex, zero inline style={{}}, zero dangerouslySetInnerHTML in Phase 3 edited TSX
  for (const [name, src] of [
    ['ReportDeliveryPlanPanel.tsx', delivery],
    ['ReportEditor.tsx', editor],
    ['ReportClaudeSidebar.tsx', sidebar],
  ]) {
    assert.doesNotMatch(src, /#[0-9a-fA-F]{3,8}\b/, `${name} must not contain raw #hex`);
    assert.doesNotMatch(src, /style=\{\{/, `${name} must not contain inline style={{}}`);
    assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${name} must not use dangerouslySetInnerHTML`);
  }
});
