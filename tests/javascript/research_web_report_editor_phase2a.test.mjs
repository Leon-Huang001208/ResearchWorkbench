import test from 'node:test';
import assert from 'node:assert/strict';
import { readdir, readFile } from 'node:fs/promises';
import {
  editorScenarioKey,
  readLayoutPrefs,
  writeLayoutPrefs,
} from '../../app/research_web/ui_frontend/src/report-editor-api.ts';

const root = new URL('../../', import.meta.url);

test('Phase 2A unified report creation modal covers all five creation modes and standard controls', async () => {
  const modalSrc = await readFile(new URL('app/research_web/ui_frontend/src/ReportCreateModal.tsx', root), 'utf8');
  for (const mode of ["'scratch'", "'upload'", "'template'", "'research'", "'history'"]) {
    assert.ok(modalSrc.includes(mode), `ReportCreateModal missing mode ${mode}`);
  }
  assert.match(modalSrc, /\/report-runs\/editor\/sources/);
  assert.match(modalSrc, /\/report-runs\/editor\/create/);
  assert.match(modalSrc, /\/report-runs\/editor\/upload/);
  assert.match(modalSrc, /<GlassModal/);
  assert.match(modalSrc, /<SegmentedControl/);
  assert.match(modalSrc, /hideLegend/);
});

test('Phase 2A report editor supports three layout modes, side pane toggles, and per-scenario persistence', async () => {
  const readerDir = new URL('app/research_web/ui_frontend/src/reports/editor/reader/', root);
  const readerEntries = (await readdir(readerDir)).filter((f) => f.endsWith('.ts') || f.endsWith('.tsx')).sort();
  const editorSrc = [
    await readFile(new URL('app/research_web/ui_frontend/src/ReportEditor.tsx', root), 'utf8'),
    await readFile(new URL('app/research_web/ui_frontend/src/reports/editor/ReportReaderCanvas.tsx', root), 'utf8'),
    ...(await Promise.all(readerEntries.map((f) => readFile(new URL(f, readerDir), 'utf8')))),
    await readFile(new URL('app/research_web/ui_frontend/src/reports/editor/ReportClaudeSidebar.tsx', root), 'utf8'),
  ].join('\n');
  const apiSrc = await readFile(new URL('app/research_web/ui_frontend/src/report-editor-api.ts', root), 'utf8');
  const cssSrc = await readFile(new URL('app/research_web/ui_frontend/src/styles/report-editor.css', root), 'utf8');

  for (const layout of ["'three_pane'", "'focus'", "'split_agent'"]) {
    assert.ok(editorSrc.includes(layout), `ReportEditor missing layout ${layout}`);
  }
  assert.match(editorSrc, /editorScenarioKey\(/);
  assert.match(editorSrc, /readLayoutPrefs\(/);
  assert.match(editorSrc, /writeLayoutPrefs\(/);
  assert.match(editorSrc, /data-editor-layout=/);
  assert.match(editorSrc, /data-editor-scenario=/);
  assert.match(apiSrc, /rwb\.reportEditor\.layout\.v1/);
  assert.match(apiSrc, /__RWB_USER_ID__/);
  assert.match(cssSrc, /\.is-layout-focus/);
  assert.match(cssSrc, /\.is-layout-split_agent/);
  assert.match(cssSrc, /\.is-left-collapsed/);
  assert.match(cssSrc, /\.is-right-collapsed/);
});

test('Phase 2A layout preference storage isolates scenarios and accounts cleanly', async () => {
  // Dynamically import compiled report-editor-api helpers via shell-dist or pure JS extraction
  const backing = new Map();
  const prevStorage = globalThis.localStorage;
  const prevUser = globalThis.__RWB_USER_ID__;
  globalThis.localStorage = {
    getItem: (k) => (backing.has(k) ? backing.get(k) : null),
    setItem: (k, v) => backing.set(k, String(v)),
    removeItem: (k) => backing.delete(k),
    clear: () => backing.clear(),
  };
  try {
    assert.equal(editorScenarioKey('report.docx', 'editing', 'pending'), 'docx:edit');
    assert.equal(editorScenarioKey('deck.pptx', 'editing', 'pending'), 'pptx:edit');
    assert.equal(editorScenarioKey('data.xlsx', 'editing', 'pending'), 'xlsx:edit');
    assert.equal(editorScenarioKey('report.docx', 'awaiting_review', 'pending'), 'review');
    assert.equal(editorScenarioKey('report.docx', 'completed', 'finalized'), 'review');

    globalThis.__RWB_USER_ID__ = 'alice';
    assert.deepEqual(readLayoutPrefs('docx:edit'), {
      layout: 'three_pane',
      leftCollapsed: false,
      rightCollapsed: false,
    });
    assert.deepEqual(readLayoutPrefs('xlsx:edit'), {
      layout: 'three_pane',
      leftCollapsed: false,
      rightCollapsed: true,
    });

    writeLayoutPrefs('docx:edit', { layout: 'focus', leftCollapsed: true, rightCollapsed: true });
    writeLayoutPrefs('pptx:edit', { layout: 'split_agent', leftCollapsed: true, rightCollapsed: false });
    assert.deepEqual(readLayoutPrefs('docx:edit'), {
      layout: 'focus',
      leftCollapsed: true,
      rightCollapsed: true,
    });
    assert.deepEqual(readLayoutPrefs('pptx:edit'), {
      layout: 'split_agent',
      leftCollapsed: true,
      rightCollapsed: false,
    });

    // Different user does not inherit alice's stored preferences
    globalThis.__RWB_USER_ID__ = 'bob';
    assert.deepEqual(readLayoutPrefs('docx:edit'), {
      layout: 'three_pane',
      leftCollapsed: false,
      rightCollapsed: false,
    });
  } finally {
    globalThis.localStorage = prevStorage;
    globalThis.__RWB_USER_ID__ = prevUser;
  }
});

test('Phase 2A templates view exposes direct creation entry with preset template', async () => {
  const wsSrc = [
    await readFile(new URL('app/research_web/ui_frontend/src/ReportsWorkspace.tsx', root), 'utf8'),
    await readFile(new URL('app/research_web/ui_frontend/src/reports/ReportLibraryViews.tsx', root), 'utf8'),
  ].join('\n');
  const deskSrc = await readFile(new URL('app/research_web/ui_frontend/src/ReportDesk.tsx', root), 'utf8');
  assert.match(wsSrc, /ReportCreateModal/);
  assert.match(wsSrc, /以此创建/);
  assert.match(deskSrc, /ReportCreateModal/);
  assert.match(deskSrc, /data-report-unified-create/);
});
