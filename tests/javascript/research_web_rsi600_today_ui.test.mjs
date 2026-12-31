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
const DECK_TSX = path.join(UI_SRC, 'rsi600/TodayCommandDeck.tsx');
const DECK_CSS = path.join(UI_SRC, 'styles/rsi600-today.css');

async function loadDeckHelpers() {
  const raw = fs.readFileSync(DECK_TSX, 'utf-8');
  const cut = raw.indexOf('export function TodayCommandDeck(');
  assert.ok(cut > 0, 'Could not locate TodayCommandDeck component declaration');
  const headerless = raw
    .slice(0, cut)
    .replace(/^\s*import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerless);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf-8').toString('base64')}`;
  return import(url);
}

test('Today Command Deck CSS obeys V3 zero-token-debt, zero pills/dots, tabular-nums & dual reduced-motion', () => {
  const css = fs.readFileSync(DECK_CSS, 'utf-8');
  const uncommented = css.replace(/\/\*[\s\S]*?\*\//g, '');

  // Zero bare hex / rgb / rgba color literals
  assert.doesNotMatch(uncommented, /#[0-9a-fA-F]{3,8}\b/, 'No bare hex colors allowed');
  assert.doesNotMatch(uncommented, /\brgba?\s*\(/i, 'No bare rgb/rgba colors allowed');

  // Zero bare px > 3px
  const pxMatches = [...uncommented.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)].map((m) =>
    Number(m[1]),
  );
  for (const val of pxMatches) {
    assert.ok(val <= 3, `Disallowed bare pixel value ${val}px in rsi600-today.css`);
  }

  // Zero pills / capsules / circular decorative dots
  assert.doesNotMatch(uncommented, /999px/);
  assert.doesNotMatch(uncommented, /--radius-pill/);
  assert.doesNotMatch(uncommented, /border-radius:\s*50%/);

  // Tabular numerals and dual reduced-motion support
  assert.match(uncommented, /font-variant-numeric:\s*tabular-nums/);
  assert.match(uncommented, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(uncommented, /:root\[data-motion='reduced'\]/);
});

test('TodayCommandDeck preserves V3 editorial contracts, exports, API paths, CN labels & Rules of Hooks', () => {
  const src = fs.readFileSync(DECK_TSX, 'utf-8');

  // Named + default export for React.lazy
  assert.match(src, /export function TodayCommandDeck\(/);
  assert.match(src, /export default TodayCommandDeck;/);

  // API endpoints
  assert.match(src, /\/api\/research\/rsi-today\/command-deck/);
  assert.match(src, /\/api\/research\/rsi-today\/decisions/);
  assert.match(src, /\/resolve`/);
  assert.match(src, /\/api\/research\/rsi-today\/checkpoints/);

  // Required Chinese UI labels (reading depths, cadences, time budget, 4 zones, actions, blind spots)
  for (const label of [
    '1分钟速览',
    '5分钟简报',
    '深入查证',
    '日度',
    '周度',
    '月度',
    '15分',
    '30分',
    '60分',
    '重要风险',
    '合并变化',
    '等我决定',
    '待续工作',
    '关键变化',
    '检查盲区',
    '批准',
    '暂缓',
    '退回补证',
    '拒绝',
    '登记待决',
    '刷新',
  ]) {
    assert.ok(src.includes(label), `Missing required CN label: ${label}`);
  }

  // Anti-pattern guardrails
  assert.doesNotMatch(src, /<GlassCard\b/, 'No boxy GlassCard wrappers allowed');
  assert.doesNotMatch(src, /<svg\b/i, 'No inline svg allowed; use ShellIcon');
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/, 'No dangerouslySetInnerHTML allowed');
  assert.doesNotMatch(src, /\.innerHTML\b/, 'No innerHTML usage allowed');
  assert.doesNotMatch(src, /status-dot|dot-indicator/i, 'No decorative status dots allowed');

  // Rules of Hooks: no React hooks called after the component's JSX return
  const compStart = src.indexOf('export function TodayCommandDeck(');
  assert.ok(compStart > 0);
  const compBody = src.slice(compStart);
  const jsxReturn = compBody.indexOf('\n  return (\n');
  assert.ok(jsxReturn > 0);
  const afterReturn = compBody.slice(jsxReturn);
  assert.doesNotMatch(afterReturn, /\buse(Memo|State|Effect|Callback|Ref)\s*\(/);
});

test('TodayCommandDeck pure helpers sanitize hrefs, build paths, sync 3-level reading & validate forms', async () => {
  const mod = await loadDeckHelpers();

  // Safe href sanitization
  assert.equal(mod.sanitizeHref('#/frameworks'), '#/frameworks');
  assert.equal(mod.sanitizeHref('/api/research/rsi-today/command-deck'), '/api/research/rsi-today/command-deck');
  assert.equal(mod.sanitizeHref('https://example.com/report'), 'https://example.com/report');
  assert.equal(mod.sanitizeHref('javascript:alert(1)'), '');
  assert.equal(mod.sanitizeHref('data:text/html,<script>1</script>'), '');

  // Path builders
  assert.equal(
    mod.buildCommandDeckPath({ cadence: 'weekly', depth: '5m', availableMinutes: 60 }),
    '/api/research/rsi-today/command-deck?cadence=weekly&depth=5m&available_minutes=60',
  );
  assert.equal(
    mod.buildDecisionResolvePath('dec_123'),
    '/api/research/rsi-today/decisions/dec_123/resolve',
  );

  // Q223: 3-level reading body stays synchronized to the exact same as_of & status
  const sampleItem = {
    summary_1m: '一句话风险摘要',
    brief_5m: '五分钟详细简报',
    deep_evidence: { metric: 'exposure', value: 36.2 },
    as_of: '2026-12-31T10:00:00Z',
    status: 'pending',
  };
  const view1m = mod.selectReadingBody(sampleItem, '1m');
  const view5m = mod.selectReadingBody(sampleItem, '5m');
  const viewDeep = mod.selectReadingBody(sampleItem, 'deep');
  assert.equal(view1m.asOf, '2026-12-31T10:00:00Z');
  assert.equal(view5m.asOf, view1m.asOf);
  assert.equal(viewDeep.asOf, view1m.asOf);
  assert.equal(view1m.brief, null);
  assert.equal(view5m.brief, '五分钟详细简报');
  assert.equal(view5m.evidenceText, null);
  assert.match(viewDeep.evidenceText, /"exposure"/);

  // Form validators
  assert.equal(
    mod.validateDecisionCreateForm({
      category: 'risk_override',
      title: '   ',
      summary_1m: 'summary',
      brief_5m: '',
      deadline_at: '',
      default_consequence: '',
      restart_condition: '',
      estimated_minutes: '10',
      hard_risk_level: '2',
    }).ok,
    false,
  );
  const validDecision = mod.validateDecisionCreateForm({
    category: 'risk_override',
    title: '放宽单一行业敞口限制',
    summary_1m: '敞口达 36.2%',
    brief_5m: '需要风控确认是否临时豁免',
    deadline_at: '2026-12-31T15:00:00Z',
    default_consequence: '收盘前自动触发降仓提示',
    restart_condition: '回落至 33% 以下撤销',
    estimated_minutes: '15',
    hard_risk_level: '3',
  });
  assert.equal(validDecision.ok, true);
  assert.equal(validDecision.payload.estimated_minutes, 15);
  assert.equal(validDecision.payload.hard_risk_level, 3);

  assert.equal(
    mod.validateDecisionResolveForm({
      status: 'approved',
      rationale: '   ',
      restart_condition: '',
    }).ok,
    false,
  );
  const validResolve = mod.validateDecisionResolveForm({
    status: 'deferred',
    rationale: '待明早数据核对后决定',
    restart_condition: '次日开盘前 09:15 复核',
  });
  assert.equal(validResolve.ok, true);
  assert.equal(validResolve.payload.status, 'deferred');
  assert.equal(validResolve.payload.restart_condition, '次日开盘前 09:15 复核');
});
