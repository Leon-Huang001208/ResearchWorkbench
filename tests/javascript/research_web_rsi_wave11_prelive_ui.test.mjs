import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { stripTypeScriptTypes } from 'node:module';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');
const UI_SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');
const PANEL_TSX = path.join(UI_SRC, 'rsi/RsiPreliveReadinessPanel.tsx');
const PRELIVE_CSS = path.join(UI_SRC, 'styles/rsi-wave11-prelive.css');

async function loadPureHelpers() {
  const raw = fs.readFileSync(PANEL_TSX, 'utf8');
  const marker = 'export function RsiPreliveReadinessPanel(';
  const idx = raw.indexOf(marker);
  assert.ok(idx > 0, `Could not find ${marker} in ${PANEL_TSX}`);
  const headerSlice = raw
    .slice(0, idx)
    .replace(/^import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerSlice);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf8').toString('base64')}`;
  return import(url);
}

const SAMPLE_AUDIT_PACK = {
  report: {
    overall_status: 'observing',
    passed_count: 7,
    observing_count: 1,
    blocked_count: 0,
    total_gates: 8,
    readiness_score_pct: 87.5,
    observation_progress: {
      run_id: 'start-gf-1',
      status: 'running',
      elapsed_months: 2,
      target_months: 3,
      reconciled_count: 2,
      reconciled_streak: 2,
      pending_count: 0,
      unreconciled_gaps: 0,
      next_rebalance_action: '持仓不动（下次月末 2026-04-30）',
    },
    gates: [
      {
        id: 'source_authenticity',
        acceptance_id: 'A03',
        title: '真实研报源件核验',
        status: 'pass',
        summary: '已绑定真实非样例研报源件',
        next_action: '保持原件版本冻结',
        evidence_ids: ['ver-1'],
      },
      {
        id: 'simulation_observation',
        acceptance_id: 'A15/A16',
        title: '模拟盘冻结条款与月度连续观察',
        status: 'observing',
        summary: '模拟盘持续观察中：2/3 月',
        next_action: '按月完成信号与对账',
        evidence_ids: ['start-gf-1'],
      },
    ],
    blocking_reasons: [],
  },
  json_pack: {
    generated_at: '2026-04-01T12:00:00+00:00',
    draft_id: 'draft-gf-5dim',
    version: 'rep-1',
    overall_status: 'observing',
    gates: [],
    observation_progress: {
      run_id: 'start-gf-1',
      status: 'running',
      elapsed_months: 2,
      target_months: 3,
      reconciled_count: 2,
      pending_count: 0,
      unreconciled_gaps: 0,
      next_rebalance_action: '持仓不动',
    },
    freeze_snapshot: { account: 'paper-01' },
    disclaimer: '仅供研究与模拟观察核对，不构成投资建议或自动实盘下单授权',
  },
  markdown: '# 实盘前模拟观察月度审计包（A03–A20）\n',
};

test('Wave 11 Pre-Live UI: pure helpers format statuses, build URLs, normalize payloads & prepare JSON downloads', async () => {
  const mod = await loadPureHelpers();

  assert.deepEqual([...mod.OBSERVATION_MONTH_OPTIONS], [3, 6, 12]);

  assert.equal(
    mod.buildPreliveReadinessUrl('draft-1', 3),
    '/api/research-drafts/draft-1/rsi/prelive-readiness?min_months=3',
  );
  assert.equal(
    mod.buildPreliveReadinessUrl('draft/a b', 6, 'acct-9'),
    '/api/research-drafts/draft%2Fa%20b/rsi/prelive-readiness?min_months=6&account_id=acct-9',
  );
  assert.equal(
    mod.buildPreliveReadinessUrl('draft-1', 0),
    '/api/research-drafts/draft-1/rsi/prelive-readiness?min_months=1',
  );
  assert.equal(
    mod.buildPreliveReadinessUrl('draft-1', 120),
    '/api/research-drafts/draft-1/rsi/prelive-readiness?min_months=60',
  );

  assert.deepEqual(mod.formatOverallStatus('ready_for_live_review'), {
    label: '可进入实盘前评审',
    tone: 'success',
  });
  assert.deepEqual(mod.formatOverallStatus('observing'), {
    label: '模拟观察中',
    tone: 'warning',
  });
  assert.deepEqual(mod.formatOverallStatus('blocked'), {
    label: '存在阻断项',
    tone: 'danger',
  });
  assert.deepEqual(mod.formatOverallStatus('unexpected'), {
    label: '存在阻断项',
    tone: 'danger',
  });

  assert.deepEqual(mod.formatGateStatus('pass'), { label: '通过', tone: 'success' });
  assert.deepEqual(mod.formatGateStatus('observing'), { label: '观察中', tone: 'warning' });
  assert.deepEqual(mod.formatGateStatus('blocked'), { label: '阻断', tone: 'danger' });

  assert.equal(mod.normalizeAuditPackPayload(null), null);
  assert.equal(mod.normalizeAuditPackPayload({}), null);
  const normalized = mod.normalizeAuditPackPayload(SAMPLE_AUDIT_PACK);
  assert.ok(normalized);
  assert.equal(normalized.report.overall_status, 'observing');
  assert.equal(normalized.json_pack.draft_id, 'draft-gf-5dim');

  const download = mod.buildJsonDownloadPayload(normalized);
  assert.equal(download.filename, 'prelive-audit-draft-gf-5dim-2026-04-01.json');
  assert.deepEqual(JSON.parse(download.content), normalized.json_pack);
});

test('Wave 11 Pre-Live UI: TSX panel enforces props contract, layout markers, Rules of Hooks & zero forbidden patterns', () => {
  const src = fs.readFileSync(PANEL_TSX, 'utf8');

  // Required Props interface
  assert.match(src, /export interface RsiPreliveReadinessPanelProps/);
  assert.match(src, /draftId:\s*string;/);
  assert.match(src, /accountId\?:\s*string;/);
  assert.match(src, /minObservationMonths\?:\s*number;/);
  assert.match(src, /fetchJson\?:\s*<T>\(path:\s*string,\s*init\?:\s*RequestInit\)\s*=>\s*Promise<T>;/);

  // Required endpoint & Chinese copy
  assert.match(src, /\/api\/research-drafts\/\$\{encodeURIComponent\(draftId\)\}\/rsi\/prelive-readiness\?min_months=/);
  assert.match(src, /可进入实盘前评审/);
  assert.match(src, /模拟观察中/);
  assert.match(src, /存在阻断项/);
  assert.match(src, /复制 Markdown 审计包/);
  assert.match(src, /导出 JSON/);
  assert.match(src, /重新核验/);
  assert.match(src, /通过门数/);
  assert.match(src, /模拟观察月数/);
  assert.match(src, /待对账项/);
  assert.match(src, /阻断项/);

  // Layout markers & collapsible Markdown preview
  assert.match(src, /data-rsi-prelive-panel=""/);
  assert.match(src, /data-rsi-prelive-header=""/);
  assert.match(src, /data-rsi-prelive-months=""/);
  assert.match(src, /data-rsi-prelive-kpis=""/);
  assert.match(src, /data-rsi-prelive-table=""/);
  assert.match(src, /data-rsi-prelive-markdown=""/);
  assert.match(src, /<details\b[^>]*data-rsi-prelive-markdown=""/);
  assert.match(src, /<pre\b[^>]*className="rsi-prelive-md-pre"/);

  // Strict forbidden patterns
  assert.doesNotMatch(src, /GlassCard/, 'Zero boxy GlassCard wrappers allowed');
  assert.doesNotMatch(src, /<svg\b/i, 'Zero inline SVG allowed; use ShellIcon');
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/, 'Zero dangerouslySetInnerHTML allowed');
  assert.doesNotMatch(src, /\.innerHTML\b/, 'Zero innerHTML allowed');
  assert.doesNotMatch(src, /\bwindow\.(?:alert|confirm|prompt)\b/, 'Zero native browser dialogs');

  // Rules of Hooks: zero hooks after first conditional return
  const compStart = src.indexOf('export function RsiPreliveReadinessPanel(');
  const compBody = src.slice(compStart);
  const firstEarlyReturn = compBody.indexOf('if (loading && !pack)');
  assert.ok(firstEarlyReturn > 0, 'Expected early loading return');
  assert.doesNotMatch(
    compBody.slice(firstEarlyReturn),
    /\buse(?:State|Effect|Memo|Callback|Ref|Reducer|Context|LayoutEffect)\s*\(/,
    'Zero React hooks allowed after early returns',
  );
});

test('Wave 11 Pre-Live CSS: zero bare colors, zero bare px > 3px, zero pills/dots, semantic tokens & reduced motion', () => {
  const raw = fs.readFileSync(PRELIVE_CSS, 'utf8');
  const css = raw.replace(/\/\*[\s\S]*?\*\//g, '');

  assert.doesNotMatch(css, /#[0-9a-fA-F]{3,8}\b/, 'Zero bare hex colors allowed');
  assert.doesNotMatch(css, /\brgba?\s*\(/i, 'Zero bare rgb/rgba colors allowed');
  assert.doesNotMatch(css, /999px/, 'Zero pill radius 999px allowed');
  assert.doesNotMatch(css, /--radius-pill/, 'Zero --radius-pill capsules allowed');
  assert.doesNotMatch(css, /border-radius\s*:\s*50%/, 'Zero decorative circular dots allowed');

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  for (const match of css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(allowedPx.has(match[0]), `Disallowed bare pixel value: ${match[0]}`);
  }

  // Must consume semantic tokens & tabular-nums & dual reduced-motion
  assert.match(css, /var\(--space-/);
  assert.match(css, /var\(--color-/);
  assert.match(css, /var\(--font-num\)/);
  assert.match(css, /var\(--radius-/);
  assert.match(css, /font-variant-numeric:\s*tabular-nums/);
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /:root\[data-motion='reduced'\]/);
});
