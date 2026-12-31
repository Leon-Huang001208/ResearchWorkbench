import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.resolve(import.meta.dirname, '..', '..');
const SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');

test('R1+R2 ReportEditor uses paper canvas, 3-tab drawer, switchable external agents and PDF preview', () => {
  const readerDir = path.join(SRC, 'reports/editor/reader');
  const readerParts = fs.existsSync(readerDir)
    ? fs
        .readdirSync(readerDir)
        .filter((f) => f.endsWith('.ts') || f.endsWith('.tsx'))
        .sort()
        .map((f) => fs.readFileSync(path.join(readerDir, f), 'utf8'))
    : [];
  const editor = [
    fs.readFileSync(path.join(SRC, 'ReportEditor.tsx'), 'utf8'),
    fs.readFileSync(path.join(SRC, 'reports/editor/ReportReaderCanvas.tsx'), 'utf8'),
    ...readerParts,
    fs.readFileSync(path.join(SRC, 'reports/editor/ReportClaudeSidebar.tsx'), 'utf8'),
  ].join('\n');
  const css = fs.readFileSync(path.join(SRC, 'styles/report-editor.css'), 'utf8');
  const modal = fs.readFileSync(path.join(SRC, 'ReportExternalAgentsModal.tsx'), 'utf8');
  const ws = [
    fs.readFileSync(path.join(SRC, 'ReportsWorkspace.tsx'), 'utf8'),
    fs.readFileSync(path.join(SRC, 'reports/ReportSeriesView.tsx'), 'utf8'),
    fs.readFileSync(path.join(SRC, 'reports/ReportSeriesSettingsDrawer.tsx'), 'utf8'),
  ].join('\n');
  const settings = fs.readFileSync(path.join(SRC, 'SettingsWorkbench.tsx'), 'utf8');
  const nav = fs.readFileSync(path.join(ROOT, 'app/research_web/ui/navigation-catalog.mjs'), 'utf8');
  const core = fs.readFileSync(path.join(ROOT, 'app/research_web/ui/core.mjs'), 'utf8');
  const desk = fs.readFileSync(path.join(SRC, 'ReportDesk.tsx'), 'utf8');
  const navShell = fs.readFileSync(path.join(SRC, 'ReportNavShell.tsx'), 'utf8');

  assert.match(editor, /rwb-re-paper/);
  assert.match(editor, /rwb-re-prose-view/);
  assert.match(editor, /PDF 预览/);
  assert.match(editor, /label:\s*'FinGPT'/);
  assert.match(editor, /label:\s*'审阅'/);
  assert.match(editor, /label:\s*'交付'/);
  assert.match(editor, /data-period-crumb-trigger/);
  assert.match(editor, /data-canvas-file-switcher/);
  assert.match(editor, /streamOfficeCompanion/);
  assert.match(editor, /applyWebCompanionOperations/);
  assert.match(editor, /openRunInOffice/);
  assert.match(editor, /renderDocumentPreview/);

  assert.match(modal, /ExternalAgentsManager/);
  assert.match(modal, /local_cli/);
  assert.match(modal, /desktop_app/);
  assert.match(modal, /openai_compatible/);
  assert.match(modal, /webhook/);

  assert.doesNotMatch(ws, /ExternalAgentsManager/);
  assert.doesNotMatch(ws, /configSection[^\n]*agents/);
  assert.match(settings, /ExternalAgentsManager/);
  assert.match(settings, /activeId === 'agents'/);
  assert.match(nav, /id: 'agents'/);
  assert.match(core, /settingsSections[^\n]*'agents'/);
  assert.match(ws, /rwb-re-subtab-bar/);
  assert.doesNotMatch(desk, /ReportExternalAgentsModal/);
  assert.doesNotMatch(desk, /#\/settings/);
  assert.match(navShell, /#\/settings/);
  assert.match(css, /\.rwb-re-paper/);
  assert.match(css, /\.rwb-re-pdf-sheet/);
});
