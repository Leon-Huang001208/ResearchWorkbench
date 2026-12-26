import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.resolve(import.meta.dirname, '..', '..');
const SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');

function readSrc(rel) {
  return fs.readFileSync(path.join(SRC, rel), 'utf8');
}

test('Phase R-4 CSS (report-r4-flow.css) has 0 bare px>3, 0 #hex, 0 status dots, and dual reduced-motion', () => {
  const raw = readSrc('styles/report-r4-flow.css');
  const css = raw.replace(/\/\*[\s\S]*?\*\//g, '');

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  const barePx = [];
  for (const match of css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    if (!allowedPx.has(match[0])) barePx.push(match[0]);
  }
  assert.deepEqual(barePx, [], `report-r4-flow.css must have 0 bare px>3, found: ${barePx.join(', ')}`);

  const bareHex = css.match(/#[0-9a-fA-F]{3,8}\b/g) || [];
  assert.deepEqual(bareHex, [], `report-r4-flow.css must have 0 raw #hex, found: ${bareHex.join(', ')}`);

  assert.doesNotMatch(css, /border-radius\s*:\s*50%/, 'report-r4-flow.css must not draw circular status dots');
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /:root\[data-motion='reduced'\]/);

  for (const cls of [
    '.rwb-r4-stage-bar',
    '.rwb-r4-wind-dropzone',
    '.rwb-r4-alert-strip',
    '.rwb-r4-finalize-drawer',
    '.rwb-r4-footer-equal-pair',
    '.rwb-r4-autodraft-box',
    '.rwb-r4-outbound-picker',
  ]) {
    assert.ok(raw.includes(cls), `report-r4-flow.css missing ${cls}`);
  }
});

test('Phase R-4 StudioStageProgressBar implements 4-stage bar, drag-drop Wind .xlsx resume, and on-demand alerts', () => {
  const src = readSrc('reports/editor/StudioStageProgressBar.tsx');

  // 4 stages: 数据 -> 成稿 -> 审阅 -> 定稿
  assert.match(src, /export function resolveStudioStages/);
  assert.match(src, /'data', '1', '数据'/);
  assert.match(src, /'draft', '2', '成稿'/);
  assert.match(src, /'review', '3', '审阅'/);
  assert.match(src, /'finalize', '4', '定稿'/);
  assert.match(src, /data-r4-stage-progress/);

  // Missing-Wind-workbook single-card drag-drop .xlsx upload-and-resume strip (ONLY when blocked)
  assert.match(src, /workbookBlocker\?\.blocked/);
  assert.match(src, /data-r4-wind-dropzone/);
  assert.match(src, /onDragOver/);
  assert.match(src, /onDrop/);
  assert.match(src, /\.xlsx/);
  assert.match(src, /拖入最新 \.xlsx 底稿继续/);

  // On-demand single-line R29 correction & compliance alerts (ONLY when triggered)
  assert.match(src, /showCorrectionStrip && correctionAlert/);
  assert.match(src, /data-r4-correction-alert/);
  assert.match(src, /派生新修订版/);
  assert.match(src, /单节重跑/);
  assert.match(src, /showComplianceStrip/);
  assert.match(src, /data-r4-compliance-alert/);
});

test('Phase R-4 FinalizeDeliveryDrawer enforces two-step check, unchecked-by-default outbound channels & equal footer actions', () => {
  const src = readSrc('reports/editor/FinalizeDeliveryDrawer.tsx');

  // Step 1: compliance / placeholder / date green summary + blocker jump links
  assert.match(src, /data-finalize-step="1"/);
  assert.match(src, /占位符替换完整度/);
  assert.match(src, /合规禁用词核验/);
  assert.match(src, /日期与数值口径/);
  assert.match(src, /data-finalize-blocker-jump/);

  // Step 2: outbound channels ALL UNCHECKED BY DEFAULT + dry_run preview
  assert.match(src, /data-finalize-step="2"/);
  assert.match(src, /export function createInitialFinalizeChannelSelection\(\): string\[\] \{[\s\S]*return \[\];/);
  assert.match(src, /setSelectedChannelIds\(createInitialFinalizeChannelSelection\(\)\)/);
  assert.match(src, /默认全部不勾选/);
  assert.match(src, /previewDeliveryExecution/);
  assert.match(src, /dry_run:\s*true/);
  assert.match(src, /data-finalize-channel-checkbox/);

  // Equal footer actions: 仅定稿 vs 定稿并推送 + explicit human confirm
  assert.match(src, /data-finalize-only-btn/);
  assert.match(src, /仅定稿/);
  assert.match(src, /data-finalize-and-deliver-btn/);
  assert.match(src, /定稿并推送/);
  assert.match(src, /human_confirmed:\s*true/);
  assert.match(src, /auto_dispatch:\s*false/);
});

test('Phase R-4 SeriesView, SettingsDrawer, CorrectionModal & DeliveryPlanPanel enforce driving feel, default-OFF auto-draft & human gate', () => {
  const series = readSrc('reports/ReportSeriesView.tsx');
  const drawer = readSrc('reports/ReportSeriesSettingsDrawer.tsx');
  const correction = readSrc('reports/ReportCorrectionCenterModal.tsx');
  const delivery = readSrc('ReportDeliveryPlanPanel.tsx');

  // SeriesView wires R4 stage bar, FinalizeDeliveryDrawer, one-click generate new period & drag-drop resume
  assert.match(series, /StudioStageProgressBar/);
  assert.match(series, /FinalizeDeliveryDrawer/);
  assert.match(series, /ReportCorrectionCenterModal/);
  assert.match(series, /data-generate-new-period/);
  assert.match(series, /生成新一期/);
  assert.match(series, /handleDragDropWorkbookResume/);
  assert.match(series, /report-r4-flow\.css/);

  // ReportSeriesSettingsDrawer tucks config into 流程与治理 drawer with default-OFF scheduled auto-draft
  assert.match(drawer, /流程与治理 · /);
  assert.match(drawer, /data-r4-governance-drawer/);
  assert.match(drawer, /data-scheduled-auto-draft-toggle/);
  assert.match(drawer, /按需开启定时自动出草稿（默认关闭）/);
  assert.match(drawer, /detail\.schedule\.enabled && detail\.schedule\.kind !== 'manual'/);

  // ReportCorrectionCenterModal enforces derive-revision-only on finalized runs & supports jump/slot-rerun
  assert.match(correction, /data-corr-derive-revision-only/);
  assert.match(correction, /派生新修订版并应用（不覆写原定稿）/);
  assert.match(correction, /data-corr-jump-target/);
  assert.match(correction, /data-corr-rerun-slot/);
  assert.match(correction, /auto_sent = false/);

  // ReportDeliveryPlanPanel never pre-checks outbound channels by default and enforces human_confirmed
  assert.match(delivery, /const \[selectedOutboundIds, setSelectedOutboundIds\] = useState<string\[\]>\(\[\]\)/);
  assert.match(delivery, /data-delivery-outbound-checkbox/);
  assert.match(delivery, /human_confirmed:\s*true/);
  assert.match(delivery, /auto_dispatch:\s*false/);
  assert.doesNotMatch(delivery, /activeFeishu/);
});

test('Phase R-4 TSX files satisfy UI purity guard (0 #hex, 0 inline style={{}}, 0 dangerouslySetInnerHTML)', () => {
  const files = [
    'reports/editor/StudioStageProgressBar.tsx',
    'reports/editor/FinalizeDeliveryDrawer.tsx',
    'reports/ReportSeriesView.tsx',
    'reports/ReportSeriesSettingsDrawer.tsx',
    'reports/ReportCorrectionCenterModal.tsx',
    'ReportDeliveryPlanPanel.tsx',
  ];
  for (const rel of files) {
    const src = readSrc(rel);
    assert.doesNotMatch(src, /#[0-9a-fA-F]{3,8}\b/, `${rel} must not contain raw #hex`);
    assert.doesNotMatch(src, /style=\{\{/, `${rel} must not contain inline style={{}}`);
    assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${rel} must not use dangerouslySetInnerHTML`);
  }
});
