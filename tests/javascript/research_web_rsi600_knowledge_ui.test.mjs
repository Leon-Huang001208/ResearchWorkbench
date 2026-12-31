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
const WORKSPACE_TSX = path.join(UI_SRC, 'rsi600/KnowledgeGraphWorkspace.tsx');
const WORKSPACE_CSS = path.join(UI_SRC, 'styles/rsi600-knowledge.css');

async function loadWorkspaceHelpers() {
  const raw = fs.readFileSync(WORKSPACE_TSX, 'utf-8');
  const cut = raw.indexOf('export function KnowledgeGraphWorkspace(');
  assert.ok(cut > 0, 'Could not locate KnowledgeGraphWorkspace component marker');
  const headerless = raw
    .slice(0, cut)
    .replace(/^\s*import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerless);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf-8').toString('base64')}`;
  return import(url);
}

test('RSI 600 KnowledgeGraphWorkspace pure helpers: KPIs, unknown exposure, tier guard & SVG layout', async () => {
  const mod = await loadWorkspaceHelpers();

  // 4-KPI strip labels
  const kpis = mod.buildKnowledgeKpis({
    counts: {
      reports: 12,
      methods: 7,
      entities: 18,
      edges: 25,
      needs_revalidation: 3,
      conflicts: 1,
      candidate_annotations: 2,
    },
    tier_counts: { L0_indexed: 5, L1_extracted: 3, L2_reproduced: 2, L3_tracked: 2 },
    category_counts: {},
  });
  assert.deepEqual(
    kpis.map((k) => ({ label: k.label, value: k.value })),
    [
      { label: '研报总库', value: '12' },
      { label: '方法节点', value: '7' },
      { label: '图谱实体', value: '18' },
      { label: '待复核影响', value: '3' },
    ],
  );
  assert.equal(kpis[3].tone, 'danger');

  // Exposure ratio: null/undefined MUST display unknown, NEVER 0%
  assert.equal(mod.formatExposureRatio(null), '未知 (unknown)');
  assert.equal(mod.formatExposureRatio(undefined), '未知 (unknown)');
  assert.equal(mod.formatExposureRatio(0.45), '45.0%');

  // Stop reason formatting
  assert.match(mod.formatStopReason('unknown_exposure_ratio'), /敞口比例未知/);
  assert.match(mod.formatStopReason('mechanism_hypothesis_only'), /机制假设/);

  // Full-text honesty guard on tier promotion
  const abstractL0 = mod.canPromoteTier({ tier: 'L0_indexed', full_text_available: false });
  assert.deepEqual(abstractL0, { nextTier: 'L1_extracted', requiresFullText: false, allowed: true });

  const abstractL1 = mod.canPromoteTier({ tier: 'L1_extracted', full_text_available: false });
  assert.deepEqual(abstractL1, { nextTier: 'L2_reproduced', requiresFullText: true, allowed: false });

  const fullTextL1 = mod.canPromoteTier({ tier: 'L1_extracted', full_text_available: true });
  assert.deepEqual(fullTextL1, { nextTier: 'L2_reproduced', requiresFullText: false, allowed: true });

  // SVG hop layout computation
  const layout = mod.buildPropagationSvgLayout({
    start_entity_id: 'e1',
    start_entity_name: '碳酸锂',
    shock_direction: '+1',
    shock_magnitude: 1,
    max_hops: 2,
    paths: [
      {
        target_entity_id: 'e2',
        target_entity_name: '正极材料',
        hop_count: 1,
        path_entity_ids: ['e1', 'e2'],
        path_entity_names: ['碳酸锂', '正极材料'],
        edge_ids: ['ed1'],
        relations: ['cost_input'],
        qualitative_direction: '-1',
        cumulative_lag_days: 15,
        offset_factors: [],
        evidence_levels: ['fact'],
        estimated_magnitude: null,
        numerical_extrapolation_stopped: true,
        numerical_extrapolation_stopped_reason: 'unknown_exposure_ratio',
      },
    ],
    affected_entities: [],
    cycles_detected: [],
    double_counting_warnings: [],
  });
  assert.equal(layout.nodes.length, 2);
  assert.equal(layout.edges.length, 1);
  assert.equal(layout.edges[0].stopped, true);
});

test('RSI 600 KnowledgeGraphWorkspace V3 ultra-minimalist & React contract guardrails', () => {
  const src = fs.readFileSync(WORKSPACE_TSX, 'utf-8');
  const css = fs.readFileSync(WORKSPACE_CSS, 'utf-8').replace(/\/\*[\s\S]*?\*\//g, '');

  // Both named and default exports for React.lazy
  assert.match(src, /export function KnowledgeGraphWorkspace\(/);
  assert.match(src, /export default KnowledgeGraphWorkspace;/);

  // Required 4 tabs and 4 KPI labels
  for (const label of ['研报分层库', '方法谱系', '产业链传导图谱', 'Obsidian 协作']) {
    assert.ok(src.includes(label), `Missing required tab label: ${label}`);
  }
  for (const kpi of ['研报总库', '方法节点', '图谱实体', '待复核影响']) {
    assert.ok(src.includes(kpi), `Missing required KPI label: ${kpi}`);
  }

  // API endpoints wired
  assert.match(src, /\/api\/research\/rsi-knowledge/);
  for (const suffix of [
    '/overview',
    '/reports',
    '/promote',
    '/lineage/methods',
    '/lineage/links',
    '/invalidate',
    '/graph',
    '/graph/entities',
    '/graph/edges',
    '/graph/propagate',
    '/obsidian/export',
    '/obsidian/annotations',
  ]) {
    assert.ok(src.includes(suffix), `Missing API endpoint suffix: ${suffix}`);
  }

  // STRICT V3 forbidden patterns in TSX
  assert.doesNotMatch(src, /\bGlassCard\b/);
  assert.doesNotMatch(src, /\binnerHTML\b/);
  assert.doesNotMatch(src, /\bdangerouslySetInnerHTML\b/);

  // Rules of Hooks: no hook invocations after component JSX return
  const compStart = src.indexOf('export function KnowledgeGraphWorkspace(');
  const compBody = src.slice(compStart);
  const returnIdx = compBody.indexOf('\n  return (');
  assert.ok(returnIdx > 0, 'Expected component JSX return');
  assert.doesNotMatch(compBody.slice(returnIdx), /\buse(State|Effect|Memo|Callback|Ref)\s*\(/);

  // STRICT V3 CSS token & zero-pill guardrails
  assert.doesNotMatch(css, /#[0-9a-fA-F]{3,8}\b/, 'Disallowed bare hex color literal in CSS');
  assert.doesNotMatch(css, /\brgba?\s*\(/i, 'Disallowed bare rgb/rgba color literal in CSS');
  assert.doesNotMatch(css, /--radius-pill/, 'Disallowed pill radius token in CSS');
  assert.doesNotMatch(css, /999px/, 'Disallowed 999px capsule border-radius in CSS');

  for (const m of css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(Number(m[1]) <= 3, `Disallowed bare px > 3px: ${m[0]}`);
  }
});
