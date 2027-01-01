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
const HUD_RAIL_TSX = path.join(UI_SRC, 'vibe/AgentHudRail.tsx');
const WAR_ROOM_TSX = path.join(UI_SRC, 'vibe/AgentWarRoomPanel.tsx');
const HUD_CSS = path.join(UI_SRC, 'styles/vibe-agent-hud.css');
const ICONS_TSX = path.join(UI_SRC, 'icons.tsx');

async function loadPureHelpers(tsxPath, componentMarker) {
  const raw = fs.readFileSync(tsxPath, 'utf8');
  const idx = raw.indexOf(componentMarker);
  assert.ok(idx > 0, `Could not find ${componentMarker} in ${tsxPath}`);
  const headerSlice = raw
    .slice(0, idx)
    .replace(/^import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerSlice);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf8').toString('base64')}`;
  return import(url);
}

function extractRegisteredIconNames() {
  const iconsSrc = fs.readFileSync(ICONS_TSX, 'utf8');
  const start = iconsSrc.indexOf('const ICON_ELEMENTS');
  const end = iconsSrc.indexOf('export function cleanHarnessDisplayName');
  assert.ok(start >= 0 && end > start, 'Could not locate ICON_ELEMENTS map in icons.tsx');
  const block = iconsSrc.slice(start, end);
  const names = new Set();
  for (const match of block.matchAll(/^\s{2}([a-zA-Z0-9_]+)\s*:/gm)) {
    names.add(match[1]);
  }
  return names;
}

test('AgentHudRail: pure snapshot normalization, SVG progress rings, handoff arcs & formatters', async () => {
  const mod = await loadPureHelpers(HUD_RAIL_TSX, 'export function AgentHudRail(');

  assert.equal(mod.AGENT_HUD_API_BASE, '/api/research/agent-hud');
  assert.equal(mod.AGENT_HUD_USER_ACTION_HEADER, 'X-Research-User-Action');
  assert.deepEqual(
    mod.HUD_DIVISIONS.map((d) => d.id),
    ['ic', 'total', 'industry', 'quant', 'redteam'],
  );

  // Verify all 5 division icons are registered in src/icons.tsx
  const registeredIcons = extractRegisteredIconNames();
  for (const div of mod.HUD_DIVISIONS) {
    assert.ok(
      registeredIcons.has(div.icon),
      `HUD division "${div.id}" icon "${div.icon}" must be registered in icons.tsx`,
    );
  }

  // Progress ring geometry math & clamping
  const ring0 = mod.buildProgressRingGeometry(0);
  assert.equal(ring0.pct, 0);
  assert.equal(ring0.dashOffset, ring0.circumference);

  const ring50 = mod.buildProgressRingGeometry(50);
  assert.equal(ring50.pct, 50);
  assert.ok(Math.abs(ring50.dashOffset - ring50.circumference / 2) < 0.1);

  const ringOver = mod.buildProgressRingGeometry(180);
  assert.equal(ringOver.pct, 100);
  assert.equal(ringOver.dashOffset, 0);

  // Curved handoff arc geometry
  const arcs = mod.buildHandoffArcGeometry([
    { id: 'h1', from_division: 'total', to_division: 'quant', artifact_type: 'macro_brief', summary: '利率框架', ts: '10:00:00' },
    { id: 'h2', from_division: 'quant', to_division: 'redteam', artifact_type: 'pit_eval', summary: '送审', ts: '10:05:00' },
    { id: 'h3', from_division: 'quant', to_division: 'quant', artifact_type: 'self', summary: 'ignore self', ts: '10:06:00' },
    { id: 'h4', from_division: 'unknown', to_division: 'ic', artifact_type: 'bad', summary: 'ignore unknown', ts: '10:07:00' },
  ]);
  assert.equal(arcs.length, 2, 'Should emit arcs only for valid cross-division handoffs');
  assert.match(arcs[0].path, /^M \d+(?:\.\d+)? \d+(?:\.\d+)? Q \d+(?:\.\d+)? \d+(?:\.\d+)? \d+(?:\.\d+)? \d+(?:\.\d+)?$/);
  assert.equal(arcs[0].fromDivision, 'total');
  assert.equal(arcs[0].toDivision, 'quant');
  assert.equal(mod.buildHandoffArcGeometry([]).length, 0);

  // Formatters
  assert.equal(mod.formatConfidencePct(0.82), '82%');
  assert.equal(mod.formatConfidencePct(74), '74%');
  assert.equal(mod.formatConfidencePct(null), '--');
  assert.equal(mod.formatBudgetLine({ limit_cny: 100, spent_cny: 24.5, pct: 24.5 }), '¥24.50 / ¥100 (25%)');
  assert.deepEqual(mod.divisionStateDisplay('running'), { label: '运行中', tone: 'success' });
  assert.deepEqual(mod.divisionStateDisplay('waiting_approval'), { label: '待审批', tone: 'warning' });
  assert.deepEqual(mod.divisionStateDisplay('idle'), { label: '静默待命', tone: 'neutral' });

  // Full snapshot normalization (including wrapped dispatch response)
  const snap = mod.normalizeHudSnapshot({
    dispatched_id: 'run-42',
    snapshot: {
      ok: true,
      updated_at: '2026-12-31T14:30:00Z',
      kill_switch: { active: false, reason: null, updated_at: '2026-12-31T14:00:00Z' },
      live_execution_enabled: 0,
      budget: { limit_cny: 200, spent_cny: 50, pct: 25 },
      summary: { total_runs: 12, promoted: 3, observe: 5, rejected: 4, active_specialists: 2 },
      divisions: [
        {
          id: 'quant',
          label: '金工量化',
          subtitle: 'Polars 因子与 PIT 回测',
          state: 'running',
          progress_pct: 64,
          active_count: 2,
          latest_note: '正在复验国家队 ETF 净申赎',
          specialists: [
            { id: 'q1', name: '择时量化专员', group: '金工', state: 'running', stance: '偏多', confidence: 0.78, latest_pit_note: 'T-1 滞后验证通过' },
          ],
        },
      ],
      active_squads: [
        { squad_id: 'sq1', title: '黄金×美联储联动', members: ['总量', '周期'], status: 'running', created_at: '2026-12-31T14:20:00Z', summary: '实际利率跟踪' },
      ],
      handoffs: [
        { id: 'hf1', from_division: 'quant', to_division: 'redteam', artifact_type: 'pilot_result', summary: 'Pilot B 移交红队', ts: '2026-12-31T14:28:00Z' },
      ],
      gate_conveyor: [
        { hyp_id: 'hyp-b', title: '国家队 ETF V3', pilot_id: 'pilot_b_national_etf', pit_gate: 'pass', oos_gate: 'pass', redteam_gate: 'warn', oos_sharpe: 0.59, verdict: 'promoted_candidate', updated_at: '2026-12-31T14:29:00Z' },
      ],
      bot_logs: [
        { ts: '2026-12-31T14:29:10Z', division: 'quant', level: 'info', message: 'Pilot B 复验完成' },
      ],
    },
  });

  assert.equal(snap.live_execution_enabled, 0);
  assert.equal(snap.divisions.length, 5, 'Should always expose all 5 canonical HUD divisions');
  const quant = snap.divisions.find((d) => d.id === 'quant');
  assert.equal(quant.state, 'running');
  assert.equal(quant.progress_pct, 64);
  assert.equal(quant.specialists.length, 1);
  assert.equal(snap.active_squads.length, 1);
  assert.equal(snap.gate_conveyor.length, 1);
  assert.equal(snap.bot_logs.length, 1);

  // Partial SSE frame merging (matches #422 agent.state / agent.handoff / pipeline.gate)
  const afterState = mod.mergeHudSseEvent(snap, {
    updated_at: '2026-12-31T14:35:00Z',
    divisions: [
      {
        id: 'quant',
        label: '金工量化',
        subtitle: 'Polars 因子与 PIT 回测',
        state: 'running',
        progress_pct: 92,
        active_count: 2,
        latest_note: '即将移交红队',
        specialists: [],
      },
    ],
  });
  assert.equal(afterState.updated_at, '2026-12-31T14:35:00Z');
  assert.equal(afterState.divisions.find((d) => d.id === 'quant').progress_pct, 92);
  assert.equal(afterState.handoffs.length, 1, 'agent.state without handoffs must preserve prev.handoffs');
  assert.equal(afterState.gate_conveyor.length, 1, 'agent.state without gate_conveyor must preserve prev.gate_conveyor');

  const afterHandoff = mod.mergeHudSseEvent(afterState, {
    updated_at: '2026-12-31T14:36:00Z',
    handoffs: [
      { id: 'hf2', from_division: 'redteam', to_division: 'ic', artifact_type: 'veto_report', summary: '红队终审', ts: '14:36:00' },
    ],
  });
  assert.equal(afterHandoff.handoffs[0].id, 'hf2');
  assert.equal(afterHandoff.divisions.find((d) => d.id === 'quant').progress_pct, 92, 'agent.handoff preserves divisions');

  const afterGate = mod.mergeHudSseEvent(afterHandoff, {
    updated_at: '2026-12-31T14:37:00Z',
    summary: { total_runs: 13, promoted: 4, observe: 5, rejected: 4, active_specialists: 2 },
    gate_conveyor: [
      { hyp_id: 'hyp-c', title: '中证红利 V3', pilot_id: 'pilot_a_dividend', pit_gate: 'pass', oos_gate: 'observe', redteam_gate: 'pass', oos_sharpe: 0.42, verdict: 'observe', updated_at: '14:37:00' },
    ],
  });
  assert.equal(afterGate.summary.total_runs, 13, 'pipeline.gate must merge updated summary');
  assert.equal(afterGate.summary.promoted, 4);
  assert.equal(afterGate.gate_conveyor[0].hyp_id, 'hyp-c');
  assert.equal(afterGate.handoffs[0].id, 'hf2', 'pipeline.gate preserves handoffs');
});

test('AgentWarRoomPanel: pure presets, 3-ring gate gauges, verdicts, prompts & bot.log helpers', async () => {
  const mod = await loadPureHelpers(WAR_ROOM_TSX, 'export function AgentWarRoomPanel(');

  assert.equal(mod.SELECT_TO_ASK_EVENT, 'rwb:select-to-ask');
  assert.deepEqual(
    mod.DISPATCH_PRESETS.map((p) => p.id),
    ['pilot_a_dividend', 'pilot_b_national_etf', 'squad_gold_fed', 'squad_consume_pharma'],
  );
  assert.deepEqual(
    mod.DISPATCH_PRESETS.map((p) => p.label),
    ['中证红利 PIT 复验', '国家队 ETF 复验', '黄金×美联储联动', '消费×医药联动'],
  );

  // Verify all preset icons are registered in src/icons.tsx
  const registeredIcons = extractRegisteredIconNames();
  for (const preset of mod.DISPATCH_PRESETS) {
    assert.ok(
      registeredIcons.has(preset.icon),
      `Dispatch preset "${preset.id}" icon "${preset.icon}" must be registered in icons.tsx`,
    );
  }

  // 3-ring gate geometry & tones
  const pitPass = mod.buildGateRingGeometry('pit', 'pass');
  assert.equal(pitPass.tone, 'success');
  assert.equal(pitPass.dashOffset, 0);

  const pitFail = mod.buildGateRingGeometry('pit', 'fail');
  assert.equal(pitFail.tone, 'danger');
  assert.equal(pitFail.statusLabel, '违规拦截');

  const oosObs = mod.buildGateRingGeometry('oos', 'observe');
  assert.equal(oosObs.tone, 'warning');
  assert.equal(oosObs.pct, 60);
  assert.ok(oosObs.dashOffset > 0 && oosObs.dashOffset < oosObs.circumference);

  const rtVeto = mod.buildGateRingGeometry('redteam', 'veto');
  assert.equal(rtVeto.tone, 'danger');
  assert.equal(rtVeto.statusLabel, '一票否决');

  // Honest verdict labels
  assert.deepEqual(mod.verdictDisplay('promoted_candidate'), { label: '晋级候选', tone: 'success' });
  assert.deepEqual(mod.verdictDisplay('observe'), { label: '待观察', tone: 'warning' });
  assert.deepEqual(mod.verdictDisplay('rejected_overfit'), { label: '过拟合淘汰', tone: 'danger' });

  assert.equal(mod.formatSharpe(0.591), '+0.59');
  assert.equal(mod.formatSharpe(-0.27), '-0.27');
  assert.equal(mod.formatSharpe(null), '--');

  // FinGPT prompt builder
  const prompt = mod.buildGateAskPrompt({
    hyp_id: 'hyp-etf-v3',
    title: '国家队宽基 ETF 净申赎 V3',
    pilot_id: 'pilot_b_national_etf',
    pit_gate: 'pass',
    oos_gate: 'pass',
    redteam_gate: 'warn',
    oos_sharpe: 0.59,
    verdict: 'promoted_candidate',
    updated_at: '2026-12-31T14:30:00Z',
  });
  assert.match(prompt, /国家队宽基 ETF 净申赎 V3/);
  assert.match(prompt, /hyp-etf-v3/);
  assert.match(prompt, /PIT 防前视=通过/);
  assert.match(prompt, /OOS Sharpe=\+0\.59/);
  assert.match(prompt, /红队反证=警示/);

  // bot.log formatting & newest-first ordering (matches #422 ORDER BY id DESC LIMIT 50)
  const logLine = mod.formatBotLogLine({
    ts: '2026-12-31T14:31:02Z',
    division: 'redteam',
    level: 'warn',
    message: '检测到 2024Q3 拥挤度预警',
  });
  assert.equal(logLine, '[14:31:02] [redteam/WARN] 检测到 2024Q3 拥挤度预警');
  assert.match(mod.formatBotLogLine(null), /暂无最新调度日志/);

  const newestFirstLogs = Array.from({ length: 30 }, (_, idx) => ({
    ts: `2026-12-31T14:${String(59 - idx).padStart(2, '0')}:00Z`,
    division: 'ic',
    level: 'info',
    message: `log-rank-${idx}`,
  }));
  assert.equal(mod.selectLatestBotLog(newestFirstLogs)?.message, 'log-rank-0', 'bot_logs[0] is the newest entry');
  const recent24 = mod.selectRecentBotLogs(newestFirstLogs, 24);
  assert.equal(recent24.length, 24);
  assert.equal(recent24[0].message, 'log-rank-0', 'Newest log stays first in expanded list');
  assert.equal(recent24[23].message, 'log-rank-23', 'Truncates oldest entries beyond 24, never newest');
});

test('Agent HUD & War Room TSX: exports, hooks, registered ShellIcons, API contracts & zero forbidden patterns', () => {
  const railSrc = fs.readFileSync(HUD_RAIL_TSX, 'utf8');
  const warSrc = fs.readFileSync(WAR_ROOM_TSX, 'utf8');

  // Combined chunk source budget (must remain lean well under 190 KiB)
  const combinedBytes = Buffer.byteLength(railSrc, 'utf8') + Buffer.byteLength(warSrc, 'utf8');
  assert.ok(
    combinedBytes < 140 * 1024,
    `Combined TSX source (${combinedBytes} B) should stay well under 190 KiB`,
  );

  // Dual named + default exports & props
  assert.match(railSrc, /export function AgentHudRail\(/);
  assert.match(railSrc, /export default AgentHudRail;/);
  assert.match(railSrc, /onOpenWarRoom\?:\s*\(\)\s*=>\s*void/);
  assert.match(railSrc, /onNavigate\?:\s*\(hash:\s*string\)\s*=>\s*void/);
  assert.match(railSrc, /\/snapshot/);
  assert.match(railSrc, /\/stream/);
  assert.match(railSrc, /\/emergency-stop/);
  assert.match(railSrc, /AbortController/);
  assert.match(railSrc, /进入作战台/);
  assert.match(railSrc, /全局急停/);

  assert.match(warSrc, /export function AgentWarRoomPanel\(/);
  assert.match(warSrc, /export default AgentWarRoomPanel;/);
  assert.match(warSrc, /onBackToChat\?:\s*\(\)\s*=>\s*void/);
  assert.match(warSrc, /onAskFinGPT\?:\s*\(prompt:\s*string\)\s*=>\s*void/);
  assert.match(warSrc, /\/dispatch/);
  assert.match(warSrc, /\/emergency-stop/);
  assert.match(warSrc, /rwb:select-to-ask/);
  assert.match(warSrc, /在 FinGPT 追问/);
  assert.match(warSrc, /bot\.log/);

  const registeredIcons = extractRegisteredIconNames();

  for (const [label, src, marker] of [
    ['AgentHudRail.tsx', railSrc, 'export function AgentHudRail('],
    ['AgentWarRoomPanel.tsx', warSrc, 'export function AgentWarRoomPanel('],
  ]) {
    // Forbidden patterns
    assert.doesNotMatch(src, /GlassCard/, `${label}: zero GlassCard allowed`);
    assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${label}: zero dangerouslySetInnerHTML allowed`);
    assert.doesNotMatch(src, /\.innerHTML\b/, `${label}: zero innerHTML allowed`);
    assert.doesNotMatch(src, /\bwindow\.(?:alert|confirm|prompt)\b/, `${label}: zero native dialogs allowed`);
    assert.doesNotMatch(src, /#[0-9a-fA-F]{3,8}\b/, `${label}: zero hardcoded hex colors allowed`);
    assert.doesNotMatch(src, /--radius-pill|999px|border-radius\s*:\s*50%/, `${label}: zero pills or circular dots`);

    // React Rules of Hooks: no hooks after `return (` inside component
    const compStart = src.indexOf(marker);
    assert.ok(compStart > 0, `${label}: missing component declaration`);
    const compBody = src.slice(compStart);
    const returnIdx = compBody.indexOf('\n  return (');
    assert.ok(returnIdx > 0, `${label}: missing top-level return`);
    assert.doesNotMatch(
      compBody.slice(returnIdx),
      /\buse(?:State|Effect|Memo|Callback|Ref|Reducer|Context|LayoutEffect|Id)\s*\(/,
      `${label}: zero React hooks allowed after return`,
    );

    // Every static <ShellIcon name="..." /> must be registered in icons.tsx
    const usedIcons = [...src.matchAll(/<ShellIcon\s+name="([^"]+)"/g)].map((m) => m[1]);
    assert.ok(usedIcons.length > 0, `${label}: expected registered ShellIcon usage`);
    for (const iconName of usedIcons) {
      assert.ok(
        registeredIcons.has(iconName),
        `${label}: ShellIcon "${iconName}" is not registered in icons.tsx`,
      );
    }
  }
});

test('Agent HUD CSS: 0 bare px > 3px, 0 bare hex/rgb colors, 0 pills/dots, Module 8 segmented controls & dual reduced-motion', () => {
  const raw = fs.readFileSync(HUD_CSS, 'utf8');
  const css = raw.replace(/\/\*[\s\S]*?\*\//g, '');

  assert.doesNotMatch(css, /#[0-9a-fA-F]{3,8}\b/, 'Zero bare hex colors allowed');
  assert.doesNotMatch(css, /\brgba?\s*\(/i, 'Zero bare rgb/rgba colors allowed');
  assert.doesNotMatch(css, /999px/, 'Zero 999px pill radius allowed');
  assert.doesNotMatch(css, /--radius-pill/, 'Zero --radius-pill capsules allowed');
  assert.doesNotMatch(css, /border-radius\s*:\s*50%/, 'Zero decorative circular status dots allowed');

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  for (const match of css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
    assert.ok(allowedPx.has(match[0]), `Disallowed bare pixel value in CSS: ${match[0]}`);
  }

  // Must use design tokens and tabular-nums
  assert.match(css, /var\(--space-/);
  assert.match(css, /var\(--color-/);
  assert.match(css, /var\(--font-num\)/);
  assert.match(css, /var\(--radius-/);
  assert.match(css, /var\(--accent\)/);
  assert.match(css, /font-variant-numeric:\s*tabular-nums/);

  // Dual reduced-motion guardrail
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /:root\[data-motion='reduced'\]/);

  // UI_STANDARDS Module 8: aria-pressed segmented controls must use pure luminance (no border/box/background)
  const segActiveMatch = css.match(/\.vibe-warroom-seg-btn\.is-active[\s\S]*?\{([^}]*)\}/);
  assert.ok(segActiveMatch, 'Expected .vibe-warroom-seg-btn.is-active rule');
  assert.doesNotMatch(
    segActiveMatch[1],
    /border|background|box-shadow/,
    'Segmented aria-pressed active state must not draw a border, accent box, or fog fill',
  );
});
