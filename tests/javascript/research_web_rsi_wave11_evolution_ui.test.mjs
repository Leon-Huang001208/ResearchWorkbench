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
const PANEL_TSX = path.join(UI_SRC, 'rsi/RsiEvolutionCenterPanel.tsx');
const PANEL_CSS = path.join(UI_SRC, 'styles/rsi-wave11-evolution.css');

async function loadPureHelpers(tsxPath, componentName) {
  const raw = fs.readFileSync(tsxPath, 'utf8');
  const marker = `export function ${componentName}(`;
  const idx = raw.indexOf(marker);
  assert.ok(idx > 0, `Could not find ${marker} in ${tsxPath}`);
  const headerSlice = raw
    .slice(0, idx)
    .replace(/^import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerSlice);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf8').toString('base64')}`;
  return import(url);
}

test('Wave 11 Evolution Center UI: pure helpers format honestly and never fabricate null metrics', async () => {
  const {
    EVOLUTION_KIND_TABS,
    MATURITY_LABELS,
    formatRatePct,
    formatCount,
    normalizeSummaryPayload,
    filterEvolutionComponents,
    buildEvolutionKpis,
    buildTrendRows,
    nextLifecycleActions,
    componentPatchPath,
  } = await loadPureHelpers(PANEL_TSX, 'RsiEvolutionCenterPanel');

  assert.deepEqual(
    EVOLUTION_KIND_TABS.map((t) => [t.key, t.label]),
    [
      ['all', '全部'],
      ['rule', '规则'],
      ['factor', '因子'],
      ['template_preset', '模板预设'],
      ['risk_guard', '风控护栏'],
    ],
  );

  assert.equal(MATURITY_LABELS.insufficient_history, '样本积累中');
  assert.equal(formatRatePct(null), '--');
  assert.equal(formatRatePct(undefined), '--');
  assert.equal(formatRatePct(Number.NaN), '--');
  assert.equal(formatRatePct(0.753), '75.3%');
  assert.equal(formatRatePct(0), '0.0%');
  assert.equal(formatCount(null), '--');
  assert.equal(formatCount(12), '12');

  // Empty payload defaults safely to insufficient_history with null rates
  const empty = normalizeSummaryPayload({});
  assert.equal(empty.progress.maturity_status, 'insufficient_history');
  assert.equal(empty.progress.reproduction_pass_rate, null);
  assert.deepEqual(empty.components, []);
  const emptyKpis = buildEvolutionKpis(empty.progress);
  assert.deepEqual(
    emptyKpis.map((k) => k.label),
    ['已复核草稿', '复现通过率', '沉淀组件', '复用次数'],
  );
  assert.equal(emptyKpis[1].value, '--');
  assert.equal(emptyKpis[0].sub, '复核率 --');

  // Populated payload with wrapped components.items
  const populated = normalizeSummaryPayload({
    progress: {
      total_drafts: 4,
      verified_drafts: 3,
      reproduced_drafts: 3,
      approved_drafts: 2,
      improved_drafts: 1,
      verification_rate: 0.75,
      reproduction_pass_rate: 0.6667,
      approval_rate: 0.6667,
      improvement_adoption_rate: 0.5,
      reusable_components_total: 3,
      verified_components_count: 2,
      total_adoptions: 5,
      maturity_status: 'compounding',
      monthly_trend: [
        { month: '2026-05', drafts_touched: 1, reproductions_run: 1, approvals: 0, components_distilled: 1 },
        { month: '2026-06', drafts_touched: 3, reproductions_run: 2, approvals: 2, components_distilled: 2 },
      ],
    },
    components: {
      items: [
        {
          component_id: 'evc_1',
          kind: 'rule',
          title: 'PB 80% 减仓规则',
          summary: '原件核验规则',
          source_draft_id: 'draft-1',
          template_id: 'pb_lf_60_inclusive_full',
          lifecycle: 'candidate',
          adoption_count: 0,
        },
        {
          component_id: 'evc_2',
          kind: 'template_preset',
          title: 'PB 分位择时预设',
          summary: '已复现预设',
          source_draft_id: 'draft-1',
          template_id: 'pb_lf_60_inclusive_full',
          lifecycle: 'verified',
          adoption_count: 3,
        },
        {
          component_id: 'evc_3',
          kind: 'risk_guard',
          title: '单笔风控上限',
          summary: '已退役规则',
          source_draft_id: 'draft-2',
          template_id: null,
          lifecycle: 'retired',
          adoption_count: 2,
        },
      ],
    },
  });

  assert.equal(populated.countsByKind.rule, 1);
  assert.equal(populated.countsByKind.template_preset, 1);
  assert.equal(populated.countsByKind.risk_guard, 1);
  assert.equal(populated.countsByKind.factor, 0);

  assert.equal(filterEvolutionComponents(populated.components, 'all').length, 3);
  assert.equal(filterEvolutionComponents(populated.components, 'rule').length, 1);
  assert.equal(filterEvolutionComponents(populated.components, 'factor').length, 0);

  const kpis = buildEvolutionKpis(populated.progress);
  assert.equal(kpis[0].value, '3');
  assert.equal(kpis[0].unit, '/ 4');
  assert.equal(kpis[1].value, '66.7%');
  assert.equal(kpis[2].value, '3');
  assert.equal(kpis[3].value, '5');

  const trend = buildTrendRows(populated.progress.monthly_trend);
  assert.equal(trend.length, 2);
  assert.equal(trend[1].barScale, 1);
  assert.ok(trend[0].barScale > 0 && trend[0].barScale < 1);

  // Lifecycle transition options
  assert.deepEqual(
    nextLifecycleActions(populated.components[0], 'draft-9').map((a) => [a.label, a.targetLifecycle, a.passTargetDraft]),
    [
      ['标记已验', 'verified', false],
      ['采纳复用', 'adopted', true],
      ['退役', 'retired', false],
    ],
  );
  assert.deepEqual(
    nextLifecycleActions(populated.components[1]).map((a) => [a.label, a.passTargetDraft]),
    [
      ['采纳复用', false],
      ['退役', false],
    ],
  );
  assert.deepEqual(nextLifecycleActions(populated.components[2]), []);

  assert.equal(
    componentPatchPath('evc/special id'),
    '/api/research-drafts/rsi/evolution/components/evc%2Fspecial%20id',
  );
});

test('Wave 11 Evolution Center CSS: strict zero token debt, zero pills, dual reduced-motion', () => {
  const css = fs.readFileSync(PANEL_CSS, 'utf8');
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, '');

  // Zero bare px > 3px
  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  const barePx = [];
  for (const match of stripped.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    if (!allowedPx.has(match[0])) barePx.push(match[0]);
  }
  assert.deepEqual(barePx, [], `Found disallowed bare px values: ${barePx.join(', ')}`);

  // Zero bare hex colors or rgb/rgba literals
  const hexColors = stripped.match(/#[0-9a-fA-F]{3,8}\b/g) ?? [];
  assert.deepEqual(hexColors, [], `Found bare hex colors: ${hexColors.join(', ')}`);
  assert.equal(/\brgba?\s*\(/.test(stripped), false, 'Found bare rgb/rgba literal');

  // Zero pills / capsules
  assert.equal(/999px/.test(stripped), false, 'Disallowed 999px pill radius found');
  assert.equal(/--radius-pill/.test(stripped), false, 'Disallowed --radius-pill found');

  // Dual reduced-motion support
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /:root\[data-motion='reduced'\]/);
});

test('Wave 11 Evolution Center TSX: V3 ultra-minimalist & API endpoint contract', () => {
  const tsx = fs.readFileSync(PANEL_TSX, 'utf8');

  // Strict UI anti-patterns absent
  assert.equal(tsx.includes('GlassCard'), false, 'Must not wrap in boxy GlassCard');
  assert.equal(tsx.includes('innerHTML'), false, 'Must never use innerHTML');
  assert.equal(tsx.includes('dangerouslySetInnerHTML'), false, 'Must never use dangerouslySetInnerHTML');
  assert.equal(/<svg[\s>]/.test(tsx), false, 'Must use ShellIcon instead of inline <svg>');

  // Expected props and default API paths
  assert.match(tsx, /currentDraftId\?:\s*string/);
  assert.match(tsx, /accountId\?:\s*string/);
  assert.match(tsx, /fetchJson\?:\s*<T>\(path:\s*string,\s*init\?:\s*RequestInit\)\s*=>\s*Promise<T>/);
  assert.ok(tsx.includes('/api/research-drafts/rsi/evolution/summary'));
  assert.ok(tsx.includes('/api/research-drafts/rsi/evolution/distill'));
  assert.ok(tsx.includes('/api/research-drafts/rsi/evolution/components'));
  assert.ok(tsx.includes("method: 'PATCH'"));

  // Key UI copy & honest insufficient_history handling
  assert.ok(tsx.includes('从当前草稿沉淀'));
  assert.ok(tsx.includes('样本积累中'));
  assert.ok(tsx.includes('标记已验'));
  assert.ok(tsx.includes('采纳复用'));
  assert.ok(tsx.includes('退役'));
});
