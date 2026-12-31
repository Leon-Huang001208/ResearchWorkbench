import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.resolve(import.meta.dirname, '..', '..');
const SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');
const PY_REPORTS = path.join(ROOT, 'app/research_web/report_workflows');

test('R-3: ReportClaudeSidebar aligns with FinGPT V3 harness, model_override, reasoning_effort, and @/$/slash tokens', () => {
  const sidebar = fs.readFileSync(
    path.join(SRC, 'reports/editor/ReportClaudeSidebar.tsx'),
    'utf8',
  );
  const tokensHelper = fs.readFileSync(
    path.join(SRC, 'reports/editor/report-companion-tokens.ts'),
    'utf8',
  );

  // Unified FinGPT V3 rich composer + atomic tokens
  assert.match(sidebar, /FinGPTRichComposer/);
  assert.match(sidebar, /InlineTokenFlow/);
  assert.match(sidebar, /InlineTokenGlyph/);
  assert.match(sidebar, /FileTypeIcon/);
  assert.match(sidebar, /data-report-autocomplete=/);
  assert.match(sidebar, /fg-ac-popover/);

  // Model override + reasoning effort selector & payload pass-through
  assert.match(sidebar, /claude_sidebar_model/);
  assert.match(sidebar, /claude_sidebar_reasoning/);
  assert.match(sidebar, /model_override/);
  assert.match(sidebar, /reasoning_effort/);
  assert.match(sidebar, /#\/settings\/agents/);

  // All 5 Report Studio English slash commands & low/medium/high/max levels
  for (const cmd of ['/polish', '/check', '/compliance', '/rerun', '/summary']) {
    assert.ok(tokensHelper.includes(cmd), `Missing slash command ${cmd}`);
  }
  for (const level of ["'low'", "'medium'", "'high'", "'max'"]) {
    assert.ok(tokensHelper.includes(level), `Missing reasoning effort ${level}`);
  }

  // Zero residual built-in DSH (3081) or built-in AlphaDesk QA references
  assert.doesNotMatch(sidebar, /3081|alphadesk_qa|builtin_dsh/i);
  assert.doesNotMatch(tokensHelper, /3081|alphadesk_qa|builtin_dsh/i);
});

test('R-3: ReportExternalAgentsModal eliminates duplicate CRUD forms and links to unified #/settings/agents', () => {
  const modal = fs.readFileSync(path.join(SRC, 'ReportExternalAgentsModal.tsx'), 'utf8');

  assert.match(modal, /ExternalAgentsManager/);
  assert.match(modal, /ReportExternalAgentsModal/);
  assert.match(modal, /#\/settings\/agents/);
  assert.match(modal, /data-open-unified-agent-settings="true"/);

  // No duplicated create/edit/delete/secret form state
  assert.doesNotMatch(modal, /saveExternalAgent/);
  assert.doesNotMatch(modal, /deleteExternalAgent/);
  assert.doesNotMatch(modal, /SecretInput/);
  assert.doesNotMatch(modal, /interface DraftForm/);
});

test('R-3: FinGPTTerminal supports 1-click promote directly to Report Studio with .chart.json and .xlsx attachments', () => {
  const terminal = fs.readFileSync(path.join(SRC, 'FinGPTTerminal.tsx'), 'utf8');

  assert.match(terminal, /promoteToReportStudio/);
  assert.match(terminal, /data-fingpt-promote-report="true"/);
  assert.match(terminal, /\/api\/research\/report-runs\/handoffs\/drafts/);
  assert.match(terminal, /X-Research-User-Action/);
  assert.match(terminal, /Idempotency-Key/);
  assert.match(terminal, /source_kind:'fingpt_session'/);
  assert.match(terminal, /\.chart\.json/);
  assert.match(terminal, /\.xlsx/);
  assert.match(terminal, /auto_attach_session_artifacts/);
  assert.match(terminal, /tab=production&view=edit&run=/);
});

test('R-3: ReportArtifactPreviewBridge reuses FinGPT V3 interactive chart & multi-sheet Excel viewer', () => {
  const bridge = fs.readFileSync(
    path.join(SRC, 'reports/editor/ReportArtifactPreviewBridge.tsx'),
    'utf8',
  );

  assert.match(bridge, /FinGPTInteractiveChart/);
  assert.match(bridge, /parseInteractiveChartSpec/);
  assert.match(bridge, /FinGPTSpreadsheetViewer/);
  assert.match(bridge, /FileTypeIcon/);
  assert.match(bridge, /classifyReportArtifactPreview/);
  assert.match(bridge, /buildReportSpreadsheetPreviewFromOfficeItems/);
  assert.match(bridge, /data-report-artifact-bridge="true"/);
  assert.doesNotMatch(bridge, /dangerouslySetInnerHTML/);
});

test('R-3: Backend report_workflows modules carry model_override + reasoning_effort and zero built-in DSH/AlphaDesk QA refs', () => {
  const readWithParts = (baseFile, partsDirName) => {
    let text = fs.readFileSync(path.join(PY_REPORTS, baseFile), 'utf8');
    const partsDir = path.join(PY_REPORTS, partsDirName);
    if (fs.existsSync(partsDir)) {
      for (const name of fs.readdirSync(partsDir).sort()) {
        if (name.endsWith('.py')) {
          text += '\n' + fs.readFileSync(path.join(partsDir, name), 'utf8');
        }
      }
    }
    return text;
  };
  const companionPy = readWithParts('office_companion.py', 'office_parts');
  const executorsPy = fs.readFileSync(path.join(PY_REPORTS, 'agent_executors.py'), 'utf8');
  const handoffPy = readWithParts('draft_handoff.py', 'draft_handoff_parts');

  assert.match(companionPy, /model_override/);
  assert.match(companionPy, /reasoning_effort/);
  assert.match(companionPy, /slash_command/);
  assert.match(executorsPy, /reasoning_effort/);
  assert.match(executorsPy, /normalize_reasoning_effort/);
  assert.match(handoffPy, /fingpt_session/);
  assert.match(handoffPy, /studio_url/);
  assert.match(handoffPy, /HandoffAttachmentInput/);
  assert.match(handoffPy, /auto_attach_session_artifacts/);

  // Audit: no built-in 3081 or built-in AlphaDesk QA runtime references
  assert.doesNotMatch(companionPy, /3081|alphadesk|qa_worker|qa_bridge/i);
  assert.doesNotMatch(executorsPy, /3081|alphadesk|qa_worker|qa_bridge/i);
  assert.doesNotMatch(handoffPy, /3081|alphadesk|qa_worker|qa_bridge/i);
});
