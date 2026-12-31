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
const SHELL_DIST_JS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');
const SHELL_DIST_CSS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.css');

const RESEARCH_RSI_TSX = path.join(UI_SRC, 'ResearchRsi.tsx');
const COVERAGE_MATRIX_TSX = path.join(UI_SRC, 'rsi/RsiCoverageMatrix.tsx');
const RESEARCH_RSI_CSS = path.join(UI_SRC, 'styles/research-rsi.css');
const ICONS_TSX = path.join(UI_SRC, 'icons.tsx');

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

test('Wave 6 Track 1: research-rsi.css strictly obeys UI_STANDARDS token, zero-dot, accent-isolation & reduced-motion rules', () => {
  const raw = fs.readFileSync(RESEARCH_RSI_CSS, 'utf8');
  const clean = raw.replace(/\/\*[\s\S]*?\*\//g, '');

  assert.doesNotMatch(clean, /#[0-9a-fA-F]{3,8}\b/, 'research-rsi.css must not contain bare hex colors');
  assert.doesNotMatch(clean, /\brgba?\s*\(/i, 'research-rsi.css must not contain rgb()/rgba() literals');
  assert.doesNotMatch(clean, /border-radius\s*:\s*50%/, 'research-rsi.css must not define circular decorative dots');

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  for (const match of clean.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(allowedPx.has(match[0]), `research-rsi.css contains disallowed bare pixel value: ${match[0]}`);
  }

  // --accent only allowed on persistent selected/active states (workflow active step, active tabs & checkbox)
  for (const match of clean.matchAll(/([^{}]+)\{([^{}]*var\(--accent\)[^{}]*)\}/g)) {
    const selector = match[1].trim();
    assert.match(
      selector,
      /data-active='true'|input\[type='checkbox'\]|input:checked|data-checked='true'|aria-checked='true'/,
      `Unexpected --accent usage on transient selector: ${selector}`,
    );
  }

  // Wave 6 V3 centered editorial gallery & FT/Linear wide chart rules
  assert.match(clean, /\.rwb-rsi\[data-rsi-layout='gallery'\]\s*\{[^}]*max-inline-size:\s*74rem;/);
  assert.match(clean, /\.rwb-rsi\s+\.rwb-badge\s*\{[^}]*background:\s*transparent;/);
  assert.match(clean, /\.rwb-rsi\s+\.fg-ichart--wide\s+\.fg-ichart-legend-btn\s*\{[^}]*border:\s*0;/);

  // New Wave 6 layout & coverage styles live in research-rsi.css
  assert.match(clean, /\.rsi-inline-action-panel/);
  assert.match(clean, /\.rsi-inline-action-head/);
  assert.match(clean, /\.rsi-project-list\b/);
  assert.match(clean, /\.rsi-project-list-row\b/);
  assert.match(clean, /\.rsi-coverage-readiness\b/);
  assert.match(clean, /\.rsi-coverage-missing-chip\b/);
  assert.match(clean, /\.rsi-kpi-group\b/);
  assert.match(clean, /font-family:\s*var\(--font-num\)/);
  assert.match(clean, /font-variant-numeric:\s*tabular-nums/);
  assert.match(clean, /@media\s*\(prefers-reduced-motion:\s*reduce\)[\s\S]*\.rsi-project-list-row/);
  assert.match(clean, /:root\[data-motion='reduced'\][\s\S]*\.rsi-project-list-row/);
});

test('Wave 6 Track 1: ResearchRsi and RsiCoverageMatrix enforce zero inline svg, valid ShellIcon names & security guardrails', () => {
  const iconsSrc = fs.readFileSync(ICONS_TSX, 'utf8');

  for (const file of [RESEARCH_RSI_TSX, COVERAGE_MATRIX_TSX]) {
    const src = fs.readFileSync(file, 'utf8');
    const name = path.basename(file);
    assert.doesNotMatch(src, /<svg\b/i, `${name} must not render inline <svg>; use ShellIcon`);
    assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${name} must never use dangerouslySetInnerHTML`);
    assert.doesNotMatch(src, /\bwindow\.(?:confirm|alert|prompt)\b/, `${name} must not call native dialogs`);

    for (const match of src.matchAll(/<ShellIcon\s+name="([^"]+)"/g)) {
      const iconName = match[1];
      assert.match(
        iconsSrc,
        new RegExp(`\\b${iconName}\\s*:`),
        `${name} references unregistered ShellIcon "${iconName}"`,
      );
    }
  }
});

test('Wave 6 Track 1: ResearchRsi unifies Steps 2–7 with top-bar CTAs, inline action drawer & collapsed utility footer', () => {
  const src = fs.readFileSync(RESEARCH_RSI_TSX, 'utf8');

  // Top-bar CTAs & next-step links across all stages 2–7
  assert.match(src, /执行数据核验/);
  assert.match(src, /下一步：策略复现 →/);
  assert.match(src, /stageUrl\('reproduction', data\.draft_id\)/);

  assert.match(src, /运行策略复现/);
  assert.match(src, /下一步：独立复核 →/);
  assert.match(src, /stageUrl\('review', data\.draft_id\)/);

  assert.match(src, /复核与验收操作/);
  assert.match(src, /下一步：回测验证 →/);
  assert.match(src, /stageUrl\('backtest', data\.draft_id\)/);

  assert.match(src, /下一步：模拟运行 →/);
  assert.match(src, /stageUrl\('simulation', data\.draft_id\)/);

  assert.match(src, /模拟运行操作/);
  assert.match(src, /下一步：持续改进 →/);
  assert.match(src, /stageUrl\('improvement', data\.draft_id\)/);

  assert.match(src, /改进与更正操作/);

  // Sleek inline action drawer under header with auto-open conditions
  assert.match(src, /className="rsi-inline-action-panel"/);
  assert.match(src, /data-rsi-inline-action=\{stage\}/);
  assert.match(src, /stage === 'coverage' && coverageSnapshot === null && available\.includes\('check_data'\)/);
  assert.match(src, /stage === 'reproduction' && reproRuns\.length === 0/);
  assert.match(src, /stage === 'review' && !latestDecision/);

  // Results appears ONLY ONCE, inside the collapsed utility footer for ALL stages (never dumped raw on main canvas)
  const resultsMatches = [...src.matchAll(/<Results view=\{data\} stage=\{stage\} \/>/g)];
  assert.equal(resultsMatches.length, 1, '<Results> must only appear once inside the unified collapsed utility footer');
  const footerIdx = src.indexOf('data-rsi-utility-footer=""');
  const historyIdx = src.indexOf('data-rsi-utility="history"');
  const resultsIdx = src.indexOf('<Results view={data} stage={stage} />');
  assert.ok(footerIdx > 0 && historyIdx > footerIdx && resultsIdx > historyIdx);

  // Unified 1 primary CTA + 1 liquid-glass ⋯ overflow menu & Projects source dropdown
  assert.match(src, /data-rsi-more-menu=""/);
  assert.match(src, /data-rsi-projects-more=""/);
  assert.doesNotMatch(src, /rsi-workflow-sep/, 'Stepper must use quiet numbered items without noisy arrows');

  // Review stage provides clean editorial summary instead of empty canvas / raw JSON
  assert.match(src, /data-rsi-review-summary=""/);
});

test('Wave 6 Track 1: Projects list renders clean editorial hairline rows with cleaned titles, badges, tooltips & CTA buttons', () => {
  const src = fs.readFileSync(RESEARCH_RSI_TSX, 'utf8');

  assert.match(src, /className="rsi-project-list"/);
  assert.match(src, /className="rsi-project-list-row"[^>]*data-draft-id=\{item\.id\}/);
  assert.match(src, /cleanReportDisplayTitle\(item\.source\.title\)/);
  assert.match(src, /<Badge tone=\{item\.source\.sample \? 'warning' : 'neutral'\}>/);
  assert.match(src, /研究时点 \{item\.as_of\}/);
  assert.match(src, /className="rwb-button rwb-button-secondary rwb-button-sm rsi-cta-link"/);
  assert.match(src, /进入研究 →/);
  // Full filename + UUID + version tucked in data-tooltip
  assert.match(src, /\$\{item\.source\.title\} · 项目编号 \$\{item\.id\} · 版本 \$\{item\.source\.version\}/);
});

test('Wave 6 Track 1: RsiCoverageMatrix pure helpers formatCoverageFieldLabel & summarizeCoverageReadiness and human copy', async () => {
  const src = fs.readFileSync(COVERAGE_MATRIX_TSX, 'utf8');

  // Clean human copy in visible JSX (no raw available_at： or raw (post_hoc_export_unverified) in banner)
  assert.match(src, /数据可见时点：/);
  assert.doesNotMatch(src, /available_at：/, 'Visible inspector must use 数据可见时点： instead of raw available_at：');
  assert.doesNotMatch(src, /（post_hoc_export_unverified）/, 'Warning banner must not expose raw internal key');
  assert.match(src, /data-rsi-coverage-readiness=""/);
  assert.match(src, /data-coverage-kpi=\{fieldItem\.field\}/);

  // Readiness diagnosis bar renders above the KPI strip
  const readinessIdx = src.indexOf('data-rsi-coverage-readiness=""');
  const kpiStripIdx = src.indexOf('className="rsi-kpi-strip"');
  assert.ok(readinessIdx > 0 && kpiStripIdx > readinessIdx, 'Readiness summary bar must render above KPI strip');

  const {
    formatCoverageFieldLabel,
    summarizeCoverageReadiness,
    buildCoverageTooltip,
  } = await loadPureHelpers(COVERAGE_MATRIX_TSX, 'RsiCoverageMatrix');

  // All required Chinese field mappings
  const expectedMappings = {
    pb: { label: '市净率 PB', group: '估值' },
    pb_lf: { label: '市净率 PB', group: '估值' },
    volatility: { label: '60日波动率', group: '波动' },
    cpi_yoy: { label: 'CPI 同比', group: '宏观' },
    cgb_1y_ytm: { label: '1年国债收益率', group: '宏观' },
    dividend_fund_aum: { label: '红利基金规模', group: '资金' },
    dividend_fund_share: { label: '红利基金占比', group: '资金' },
    market_return: { label: '中证全指月收益', group: '波动复合' },
    mfi_14: { label: 'MFI(14) 资金流量', group: '价量' },
    mfi_signal: { label: 'MFI(14) 资金流量', group: '价量' },
    index_return: { label: '指数月收益', group: '基准' },
    composite_score: { label: '综合得分', group: '多因子' },
  };
  for (const [key, expected] of Object.entries(expectedMappings)) {
    assert.deepEqual(formatCoverageFieldLabel(key), expected, `Mapping mismatch for ${key}`);
  }
  assert.deepEqual(formatCoverageFieldLabel(' PB_LF '), { label: '市净率 PB', group: '估值' });
  assert.deepEqual(formatCoverageFieldLabel('custom_alpha'), { label: 'custom_alpha', group: '数据字段' });
  assert.deepEqual(formatCoverageFieldLabel(''), { label: '--', group: '数据字段' });

  // Readiness diagnosis summary across states
  const emptySummary = summarizeCoverageReadiness([]);
  assert.equal(emptySummary.totalFields, 0);
  assert.equal(emptySummary.completenessPct, null);
  assert.equal(emptySummary.tone, 'neutral');

  const readySummary = summarizeCoverageReadiness([
    { field: 'pb', expected: 60, available: 60, missing: 0, points: [] },
    { field: 'volatility', expected: 60, available: 60, missing: 0, points: [] },
  ]);
  assert.equal(readySummary.readyFields, 2);
  assert.equal(readySummary.missingFields, 0);
  assert.equal(readySummary.tone, 'success');
  assert.equal(readySummary.completenessPct, 100);
  assert.match(readySummary.headline, /全部 2 项字段已就绪/);

  const partialSummary = summarizeCoverageReadiness([
    { field: 'pb', expected: 60, available: 60, missing: 0, points: [] },
    { field: 'cpi_yoy', expected: 60, available: 48, missing: 12, points: [] },
    { field: 'mfi_14', expected: 60, available: 55, missing: 5, points: [] },
  ]);
  assert.equal(partialSummary.readyFields, 1);
  assert.equal(partialSummary.missingFields, 2);
  assert.equal(partialSummary.totalMissing, 17);
  assert.equal(partialSummary.tone, 'warning');
  assert.deepEqual(
    partialSummary.missingItems.map(i => [i.field, i.label, i.missing]),
    [
      ['cpi_yoy', 'CPI 同比', 12],
      ['mfi_14', 'MFI(14) 资金流量', 5],
    ],
  );

  const blockedSummary = summarizeCoverageReadiness([
    { field: 'dividend_fund_aum', expected: 60, available: 0, missing: 60, points: [] },
  ]);
  assert.equal(blockedSummary.readyFields, 0);
  assert.equal(blockedSummary.missingFields, 1);
  assert.equal(blockedSummary.tone, 'danger');

  // Backward compatibility: buildCoverageTooltip still preserves period, observed_trading_date & available_at
  const tip = buildCoverageTooltip('pb', {
    period: '2024-06',
    status: 'ready',
    observed_trading_date: '2024-06-28',
    available_at: '2024-06-30T23:59:59Z',
    value: 1.05,
  });
  assert.match(tip, /pb · 2024-06/);
  assert.match(tip, /available_at: 2024-06-30T23:59:59Z/);
});

test('Wave 6 Track 1: built shell-dist bundles unified shell CTAs, editorial project list & coverage readiness', (t) => {
  if (!fs.existsSync(SHELL_DIST_JS) || !fs.existsSync(SHELL_DIST_CSS)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_JS}`);
    }
    t.skip('shell-dist not built in pre-build unit lane');
    return;
  }

  let bundleJs = fs.readFileSync(SHELL_DIST_JS, 'utf8');
  const chunksDir = path.join(path.dirname(SHELL_DIST_JS), 'chunks');
  if (fs.existsSync(chunksDir)) {
    for (const file of fs.readdirSync(chunksDir).sort()) {
      if (file.endsWith('.js')) bundleJs += '\n' + fs.readFileSync(path.join(chunksDir, file), 'utf8');
    }
  }
  const bundleCss = fs.readFileSync(SHELL_DIST_CSS, 'utf8');

  assert.match(bundleJs, /执行数据核验/);
  assert.match(bundleJs, /运行策略复现/);
  assert.match(bundleJs, /复核与验收操作/);
  assert.match(bundleJs, /模拟运行操作/);
  assert.match(bundleJs, /改进与更正操作/);
  assert.match(bundleJs, /进入研究 →/);
  assert.match(bundleJs, /市净率 PB/);
  assert.match(bundleJs, /1年国债收益率/);
  assert.match(bundleJs, /数据可见时点：/);
  assert.match(bundleJs, /data-rsi-coverage-readiness/);
  assert.match(bundleJs, /data-rsi-inline-action/);

  assert.match(bundleCss, /\.rsi-inline-action-panel/);
  assert.match(bundleCss, /\.rsi-project-list-row/);
  assert.match(bundleCss, /\.rsi-coverage-readiness/);
  assert.match(bundleCss, /\.rsi-kpi-group/);
});
