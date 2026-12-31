import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  aiEditTemplatePackage,
  createTemplatePackage,
  deleteRunPlaceholderRule,
  downloadRunModernExport,
  fetchModernExportCapabilities,
  fetchRunPlaceholders,
  fetchTemplatePackageDetail,
  fetchTemplatePackageVersionDiff,
  fetchTemplatePackages,
  rerunRunPlaceholderSlot,
  rollbackTemplatePackage,
  sanitizePlaceholderRulePayload,
  saveRunPlaceholderRule,
} from '../../app/research_web/ui_frontend/src/report-editor-api.ts';

const ROOT = path.resolve(import.meta.dirname, '..', '..');
const SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');

function readReaderCanvasBundle() {
  const parts = [fs.readFileSync(path.join(SRC, 'reports/editor/ReportReaderCanvas.tsx'), 'utf8')];
  const dir = path.join(SRC, 'reports/editor/reader');
  if (fs.existsSync(dir)) {
    for (const f of fs.readdirSync(dir).sort()) {
      if (f.endsWith('.ts') || f.endsWith('.tsx')) {
        parts.push(fs.readFileSync(path.join(dir, f), 'utf8'));
      }
    }
  }
  return parts.join('\n');
}

test('Phase R-2 Frontend retires Office.js Add-in entry and keeps file-level Open in Office with save-back hint', () => {
  const editor = fs.readFileSync(path.join(SRC, 'ReportEditor.tsx'), 'utf8');
  const canvas = readReaderCanvasBundle();

  for (const [name, src] of [
    ['ReportEditor.tsx', editor],
    ['ReportReaderCanvas.tsx', canvas],
  ]) {
    assert.doesNotMatch(src, /OfficeAddinSetupModal/, `${name} must retire OfficeAddinSetupModal`);
    assert.doesNotMatch(src, /data-open-addin-setup/, `${name} must remove add-in setup trigger`);
    assert.doesNotMatch(src, /配置插件/, `${name} must remove Office.js add-in button label`);
  }

  assert.match(canvas, /data-open-in-office/);
  assert.match(canvas, /在 Office 中打开 ↗/);
  assert.match(canvas, /自动检测并同步回写/);
  assert.match(editor, /本地保存后切回网页将自动同步/);
});

test('Phase R-2 Frontend wires Placeholder JSON Rule Panel, outline integration, and single-slot rerun with inline diff', () => {
  const panel = fs.readFileSync(path.join(SRC, 'reports/PlaceholderRulePanel.tsx'), 'utf8');
  const editor = fs.readFileSync(path.join(SRC, 'ReportEditor.tsx'), 'utf8');
  const canvas = readReaderCanvasBundle();

  assert.match(editor, /PlaceholderRulePanel/);
  assert.match(editor, /fetchRunPlaceholders/);
  assert.match(canvas, /data-outline-placeholder-list/);
  assert.match(canvas, /data-outline-slot-id/);
  assert.match(canvas, /\\\.\(docx\|pptx\|md\|markdown\)\$/i);

  for (const field of [
    'prompt',
    'keywords',
    'knowledge_scope',
    'rag_config',
    'rerank',
    'semantic_filter',
    'data_bindings',
    'constraints',
  ]) {
    assert.ok(panel.includes(field), `PlaceholderRulePanel missing rule field: ${field}`);
  }
  assert.match(panel, /data-placeholder-rule-panel/);
  assert.match(panel, /data-placeholder-json-editor/);
  assert.match(panel, /data-placeholder-rerun-btn/);
  assert.match(panel, /data-placeholder-rerun-diff/);
  assert.match(panel, /data-placeholder-rerun-apply/);
  assert.match(panel, /data-placeholder-rerun-reject/);
  assert.match(panel, /rwb-tc-del/);
  assert.match(panel, /rwb-tc-ins/);
  assert.match(panel, /computeInlineDiffSegments/);
});

test('Phase R-2 Frontend provides graceful Preview Fallback with zero blank screen and single retry action', () => {
  const canvas = readReaderCanvasBundle();
  assert.match(canvas, /data-preview-fallback-banner/);
  assert.match(canvas, /data-preview-fallback-canvas/);
  assert.match(canvas, /data-retry-hi-fi-preview/);
  assert.match(canvas, /重试高保真预览/);
  assert.match(canvas, /previewFallbackReason/);
  assert.match(canvas, /高保真 PDF 预览渲染超时/);
});

test('Phase R-2 Frontend wires Modern MD Export menu (PDF + Reference-DOCX) with honest engine notice', () => {
  const editor = fs.readFileSync(path.join(SRC, 'ReportEditor.tsx'), 'utf8');
  const canvas = readReaderCanvasBundle();

  assert.match(canvas, /data-modern-export-trigger/);
  assert.match(canvas, /data-modern-export-menu/);
  assert.match(canvas, /data-export-modern-pdf/);
  assert.match(canvas, /data-export-modern-docx/);
  assert.match(canvas, /导出出版级 PDF/);
  assert.match(canvas, /导出机构样式 Word/);
  assert.match(editor, /fetchModernExportCapabilities/);
  assert.match(editor, /downloadRunModernExport/);
  assert.match(editor, /describeModernExportEngine/);
  assert.match(editor, /已降级导出/);
});

test('Phase R-2 Frontend integrates AI-Assisted Template Package Studio (Word/PPT/Excel, diff, QA guards, rollback)', () => {
  const studio = fs.readFileSync(path.join(SRC, 'reports/TemplatePackageStudio.tsx'), 'utf8');
  const lib = fs.readFileSync(path.join(SRC, 'ReportTemplateLibrary.tsx'), 'utf8');

  assert.match(lib, /TemplatePackageStudio/);
  assert.match(lib, /版本化模板包/);

  assert.match(studio, /data-template-package-studio/);
  assert.match(studio, /accept="\.docx,\.pptx,\.xlsx"/);
  assert.match(studio, /data-upload-template-package/);
  assert.match(studio, /data-create-template-package/);
  assert.match(studio, /data-template-ai-dryrun/);
  assert.match(studio, /data-template-ai-apply/);
  assert.match(studio, /data-template-package-diff/);
  assert.match(studio, /data-pptx-overflow-check/);
  assert.match(studio, /data-excel-formula-check/);
  assert.match(studio, /data-rollback-template-version/);
  assert.match(studio, /slide_overflow_check/);
  assert.match(studio, /excel_formula_check/);
  assert.match(studio, /placeholders\.json/);
  assert.match(studio, /extraction_rules\.json/);
});

test('Phase R-2 Frontend obeys UI_STANDARDS.md purity (zero #hex, zero inline styles, zero bare px>3 in new CSS)', () => {
  const readerFiles = fs.existsSync(path.join(SRC, 'reports/editor/reader'))
    ? fs
        .readdirSync(path.join(SRC, 'reports/editor/reader'))
        .filter((f) => f.endsWith('.ts') || f.endsWith('.tsx'))
        .sort()
        .map((f) => `reports/editor/reader/${f}`)
    : [];
  const tsxFiles = [
    'ReportEditor.tsx',
    'reports/editor/ReportReaderCanvas.tsx',
    ...readerFiles,
    'ReportTemplateLibrary.tsx',
    'reports/PlaceholderRulePanel.tsx',
    'reports/TemplatePackageStudio.tsx',
  ];
  for (const rel of tsxFiles) {
    const src = fs.readFileSync(path.join(SRC, rel), 'utf8');
    assert.doesNotMatch(src, /#[0-9a-fA-F]{3,8}\b/, `${rel} must not contain raw #hex`);
    assert.doesNotMatch(src, /style=\{\{/, `${rel} must not contain inline style={{}}`);
    assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${rel} must not use dangerouslySetInnerHTML`);
  }

  const css = fs.readFileSync(path.join(SRC, 'styles/report-editor.css'), 'utf8');
  const r2Start = css.indexOf('Phase R-2: Placeholder Rules');
  assert.ok(r2Start >= 0, 'report-editor.css missing Phase R-2 section');
  const r2Css = css.slice(r2Start).replace(/\/\*[\s\S]*?\*\//g, '');

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  const barePx = [...r2Css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)]
    .map((m) => m[0])
    .filter((v) => !allowedPx.has(v));
  assert.deepEqual(barePx, [], `Phase R-2 CSS must not add bare px>3: ${barePx.join(', ')}`);

  const hexMatches = r2Css.match(/#[0-9a-fA-F]{3,8}\b/g) || [];
  assert.deepEqual(hexMatches, [], `Phase R-2 CSS must not contain raw #hex: ${hexMatches.join(', ')}`);
});

test('Phase R-2 API client helpers match backend route contracts and strip read-only slot fields', async () => {
  const sanitized = sanitizePlaceholderRulePayload({
    slot_id: 'ph:summary',
    label: '{{summary}}',
    section: '核心结论',
    filename: 'weekly.docx',
    object_id: 'p:1',
    placeholder_key: 'summary',
    replace_mode: 'token',
    prompt: '总结本周净流入',
    keywords: ['ETF', '净流入'],
    knowledge_scope: { mode: 'selected', kb_ids: ['kb1'], doc_ids: [], time_window_days: 30 },
    rag_config: { enabled: true, top_k: 6, chunk_size: 600, hybrid_alpha: 0.6 },
    rerank: { enabled: true, model: 'bge-reranker', top_n: 4 },
    semantic_filter: { enabled: true, min_score: 0.7, include_topics: ['ETF'], exclude_topics: [] },
    data_bindings: [],
    constraints: {
      min_chars: 80,
      max_chars: 300,
      preserve_numbers: true,
      forbidden_terms: ['保本'],
      tone: '审慎',
      require_citations: true,
    },
    current_value: 'should be stripped',
    has_custom_rule: true,
    updated_at: 123456,
  });
  assert.equal('current_value' in sanitized, false);
  assert.equal('has_custom_rule' in sanitized, false);
  assert.equal('updated_at' in sanitized, false);
  assert.equal(sanitized.replace_mode, 'token');
  assert.equal(sanitized.constraints.preserve_numbers, true);

  const calls = [];
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, init = {}) => {
    const headers = new Headers(init.headers);
    calls.push({
      url: String(url),
      method: (init.method || 'GET').toUpperCase(),
      userAction: headers.get('X-Research-User-Action'),
      body: init.body,
    });
    if (String(url).endsWith('/export/modern')) {
      return new Response(new Uint8Array([37, 80, 68, 70]), {
        status: 200,
        headers: {
          'Content-Type': 'application/pdf',
          'Content-Disposition': 'attachment; filename="export.pdf"; filename*=UTF-8\'\'weekly.pdf',
          'X-RWB-Export-Engine': 'reportlab',
          'X-RWB-Export-Sha256': 'abc123',
        },
      });
    }
    return new Response(JSON.stringify({ ok: true, items: [], slots: [], total: 0 }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  };

  try {
    const api = '/api/research';
    await fetchRunPlaceholders(api, 'run-1', 'weekly.docx');
    await saveRunPlaceholderRule(api, 'run-1', 'ph:summary', sanitized);
    await deleteRunPlaceholderRule(api, 'run-1', 'ph:summary');
    await rerunRunPlaceholderSlot(api, 'run-1', 'ph:summary', { mode: 'agent', auto_apply: false });
    await fetchModernExportCapabilities(api);
    const dl = await downloadRunModernExport(api, 'run-1', { format: 'pdf', filename: 'note.md' });
    assert.equal(dl.filename, 'weekly.pdf');
    assert.equal(dl.engineUsed, 'reportlab');
    assert.equal(dl.sha256, 'abc123');

    await fetchTemplatePackages(api, { format: 'pptx' });
    await createTemplatePackage(api, { name: '周报母版', format: 'docx' });
    await fetchTemplatePackageDetail(api, 'pkg-123');
    await fetchTemplatePackageVersionDiff(api, 'pkg-123', 2, 1);
    await aiEditTemplatePackage(api, 'pkg-123', { instruction: '新增章节', dry_run: true });
    await rollbackTemplatePackage(api, 'pkg-123', { target_version: 1, reason: '回滚测试' });

    assert.equal(calls[0].url, '/api/research/report-runs/run-1/placeholders?filename=weekly.docx');
    assert.equal(calls[1].method, 'PUT');
    assert.equal(calls[1].userAction, '?1');
    assert.equal(calls[2].method, 'DELETE');
    assert.equal(calls[2].userAction, '?1');
    assert.equal(calls[3].url, '/api/research/report-runs/run-1/placeholders/ph%3Asummary/rerun');
    assert.equal(calls[3].userAction, '?1');
    assert.equal(calls[4].url, '/api/research/report-runs/export/capabilities');
    assert.equal(calls[5].url, '/api/research/report-runs/run-1/export/modern');
    assert.equal(calls[5].userAction, '?1');
    assert.equal(calls[6].url, '/api/research/report-template-packages?format=pptx');
    assert.equal(calls[7].method, 'POST');
    assert.equal(calls[7].userAction, '?1');
    assert.equal(calls[8].url, '/api/research/report-template-packages/pkg-123');
    assert.equal(calls[9].url, '/api/research/report-template-packages/pkg-123/versions/2/diff?against_version=1');
    assert.equal(calls[10].url, '/api/research/report-template-packages/pkg-123/ai-edit');
    assert.equal(calls[10].userAction, '?1');
    assert.equal(calls[11].url, '/api/research/report-template-packages/pkg-123/rollback');
    assert.equal(calls[11].userAction, '?1');
  } finally {
    globalThis.fetch = origFetch;
  }
});
