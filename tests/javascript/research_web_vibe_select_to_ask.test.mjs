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
const BUS_TS = path.join(UI_SRC, 'vibe/selectToAskBus.ts');
const POPOVER_TSX = path.join(UI_SRC, 'vibe/SelectToAskPopover.tsx');
const POPOVER_CSS = path.join(UI_SRC, 'styles/vibe-select-to-ask.css');

async function loadBusModule() {
  const raw = fs.readFileSync(BUS_TS, 'utf-8');
  const jsCode = stripTypeScriptTypes(raw);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf-8').toString('base64')}`;
  return import(url);
}

function createMockWindow(initialHash = '#/strategy-studio') {
  const listeners = new Map();
  const dispatched = [];
  const win = {
    location: { hash: initialHash },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      listeners.get(type)?.delete(fn);
    },
    dispatchEvent(event) {
      dispatched.push(event);
      const set = listeners.get(event.type);
      if (set) {
        for (const fn of [...set]) {
          fn(event);
        }
      }
      return true;
    },
    _dispatched: dispatched,
  };
  return win;
}

class MockCustomEvent {
  constructor(type, init = {}) {
    this.type = type;
    this.detail = init.detail;
  }
}

test('formatSelectToAskPrompt is deterministic, structured, quotes metrics and sanitizes control chars', async () => {
  const bus = await loadBusModule();

  const payload = {
    sourceModule: 'strategy_studio',
    selectionKind: 'chart_range',
    label: '600519.SH · 2024-06 至 2024-12 回撤区间\u0000\u001b\u202e\n恶意外溢',
    symbol: '600519.SH',
    dateRange: { start: '2024-06-01', end: '2024-12-31' },
    asOf: '2026-12-31 15:00',
    metrics: {
      最大回撤: '-18.42%',
      胜率: 0.62,
      缺失指标: null,
      异常数值: Number.NaN,
    },
    presetIntent: 'explain_drawdown',
  };

  const first = bus.formatSelectToAskPrompt(payload);
  const second = bus.formatSelectToAskPrompt(payload);
  assert.equal(first, second, 'Prompt formatter must be pure and deterministic');

  // Quotes module, kind, symbol, range, as-of, and metrics
  assert.match(first, /策略工坊/);
  assert.match(first, /图表区间/);
  assert.match(first, /标的：600519\.SH/);
  assert.match(first, /区间：2024-06-01 至 2024-12-31/);
  assert.match(first, /截至：2026-12-31 15:00/);
  assert.match(first, /- 最大回撤：-18\.42%/);
  assert.match(first, /- 胜率：0\.62/);
  assert.match(first, /- 缺失指标：--/);
  assert.match(first, /- 异常数值：--/);
  assert.match(first, /拆解原因/);

  // Control characters & bidi overrides stripped cleanly
  assert.doesNotMatch(first, /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F\u202E]/);
});

test('formatSelectToAskPrompt covers all preset intents and enforces length cap cleanly', async () => {
  const bus = await loadBusModule();

  for (const intent of [
    'explain_drawdown',
    'implied_expectations',
    'counter_evidence',
    'rule_sensitivity',
    'custom',
  ]) {
    const prompt = bus.formatSelectToAskPrompt({
      sourceModule: 'deep_research',
      selectionKind: 'metric_cell',
      label: '300750.SZ · 买价上限',
      presetIntent: intent,
      customQuestion: intent === 'custom' ? '假设碳酸锂涨价 30%，毛利率如何变化？' : undefined,
    });
    assert.ok(prompt.includes('深度研究'));
    assert.ok(prompt.includes('指标单元格'));
    assert.ok(prompt.length > 20);
    if (intent === 'custom') {
      assert.ok(prompt.includes('假设碳酸锂涨价 30%，毛利率如何变化？'));
    }
  }

  // Preset + custom follow-up both preserved
  const combined = bus.formatSelectToAskPrompt({
    sourceModule: 'portfolio',
    selectionKind: 'table_row',
    label: '中芯国际持仓行',
    presetIntent: 'counter_evidence',
    customQuestion: '重点核查资本开支折旧压力',
  });
  assert.match(combined, /核查反证/);
  assert.match(combined, /补充问题：重点核查资本开支折旧压力/);

  // Excessive payload capped cleanly within MAX_SELECT_TO_ASK_PROMPT_LENGTH
  const hugeMetrics = {};
  for (let i = 0; i < 30; i += 1) {
    hugeMetrics[`指标_${i}_${'长名'.repeat(15)}`] = '数值'.repeat(60);
  }
  const capped = bus.formatSelectToAskPrompt({
    sourceModule: 'asset_f9',
    selectionKind: 'table_row',
    label: '超长标题'.repeat(120),
    metrics: hugeMetrics,
    presetIntent: 'custom',
    customQuestion: '超长问题'.repeat(300),
  });
  assert.ok(
    capped.length <= bus.MAX_SELECT_TO_ASK_PROMPT_LENGTH,
    `Expected capped prompt <= ${bus.MAX_SELECT_TO_ASK_PROMPT_LENGTH}, got ${capped.length}`,
  );
});

test('emitSelectToAsk dispatches CustomEvent, navigates hash, and delivers via buffered consumePendingSelectToAsk', async () => {
  const bus = await loadBusModule();
  const prevWindow = globalThis.window;
  const prevCustomEvent = globalThis.CustomEvent;
  const mockWin = createMockWindow('#/portfolio');

  globalThis.window = mockWin;
  globalThis.CustomEvent = MockCustomEvent;

  try {
    bus.clearPendingSelectToAsk();
    assert.equal(bus.SELECT_TO_ASK_EVENT, 'rwb:select-to-ask');

    const received = [];
    const unsubscribe = bus.subscribeSelectToAsk((detail) => {
      received.push(detail);
    });

    const emitted = bus.emitSelectToAsk(
      {
        sourceModule: 'portfolio',
        selectionKind: 'table_row',
        label: '600519.SH 持仓权重 8.5%',
        symbol: '600519.SH',
        metrics: { 权重: '8.5%', 浮盈: '+12.4%' },
        presetIntent: 'counter_evidence',
      },
      { navigateToFinGPT: true, now: 1_000_000 },
    );

    // Live listener received event + hash navigated
    assert.equal(received.length, 1);
    assert.equal(received[0].prompt, emitted.prompt);
    assert.equal(mockWin._dispatched.length, 1);
    assert.equal(mockWin._dispatched[0].type, 'rwb:select-to-ask');
    assert.equal(mockWin.location.hash, '#/fingpt?view=ask');

    // Late-mounting FinGPT consumes exact payload once
    const consumed = bus.consumePendingSelectToAsk(1_005_000);
    assert.ok(consumed);
    assert.equal(consumed.prompt, emitted.prompt);
    assert.equal(consumed.payload.symbol, '600519.SH');
    assert.equal(bus.consumePendingSelectToAsk(1_005_001), null, 'Buffer must be empty after consumption');

    // Unsubscribe stops delivery
    unsubscribe();
    bus.emitSelectToAsk(
      {
        sourceModule: 'forecast_ledger',
        selectionKind: 'metric_cell',
        label: '胜率校准偏差',
        presetIntent: 'rule_sensitivity',
      },
      { navigateToFinGPT: false, now: 2_000_000 },
    );
    assert.equal(received.length, 1, 'Unsubscribed listener must not receive subsequent events');

    // Bounded buffer delivers latest payload when multiple emitted before FinGPT mounts
    for (let i = 1; i <= 12; i += 1) {
      bus.emitSelectToAsk(
        {
          sourceModule: 'rsi_backtest',
          selectionKind: 'chart_range',
          label: `回测区间 #${i}`,
          presetIntent: 'explain_drawdown',
        },
        { navigateToFinGPT: false, now: 3_000_000 + i * 100 },
      );
    }
    const replayed = [];
    const unsubReplay = bus.subscribeSelectToAsk(
      (detail) => replayed.push(detail),
      { consumePending: true, now: 3_005_000 },
    );
    assert.equal(replayed.length, 1);
    assert.equal(replayed[0].payload.label, '回测区间 #12');
    unsubReplay();

    // Expired buffered payload returns null
    bus.emitSelectToAsk(
      {
        sourceModule: 'today',
        selectionKind: 'node',
        label: '过期节点',
        presetIntent: 'implied_expectations',
      },
      { navigateToFinGPT: false, now: 4_000_000 },
    );
    assert.equal(
      bus.consumePendingSelectToAsk(4_000_000 + bus.DEFAULT_PENDING_TTL_MS + 1),
      null,
      'Expired pending payload must not be delivered',
    );
  } finally {
    bus.clearPendingSelectToAsk();
    if (prevWindow === undefined) delete globalThis.window;
    else globalThis.window = prevWindow;
    if (prevCustomEvent === undefined) delete globalThis.CustomEvent;
    else globalThis.CustomEvent = prevCustomEvent;
  }
});

test('SelectToAskPopover CSS obeys V3 ultra-minimalist zero-token-debt, zero-pill/dot, and dual reduced-motion guardrails', () => {
  const css = fs.readFileSync(POPOVER_CSS, 'utf-8');
  const uncommented = css.replace(/\/\*[\s\S]*?\*\//g, '');

  // Zero bare hex / rgb / rgba color literals
  assert.doesNotMatch(uncommented, /#[0-9a-fA-F]{3,8}\b/, 'No bare hex colors allowed');
  assert.doesNotMatch(uncommented, /\brgba?\s*\(/i, 'No bare rgb/rgba colors allowed');

  // Zero bare px > 3px
  const pxMatches = [...uncommented.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)].map((m) => Number(m[1]));
  for (const val of pxMatches) {
    assert.ok(val <= 3, `Disallowed bare pixel value ${val}px in vibe-select-to-ask.css`);
  }

  // Zero pills / capsules / circular decorative dots
  assert.doesNotMatch(uncommented, /999px/);
  assert.doesNotMatch(uncommented, /--radius-pill/);
  assert.doesNotMatch(uncommented, /border-radius:\s*50%/);

  // Required border-first floating surface tokens
  assert.match(uncommented, /border:\s*1px solid var\(--color-border-strong/);
  assert.match(uncommented, /background:\s*var\(--color-surface-elevated/);

  // Tabular numerals & dual reduced-motion guardrails
  assert.match(uncommented, /font-variant-numeric:\s*tabular-nums/);
  assert.match(uncommented, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(uncommented, /\[data-reduced-motion="true"\]/);
  assert.match(uncommented, /:root\[data-motion='reduced'\]/);
});

test('SelectToAskPopover TSX exports, presets, FinGPT submit, keyboard/outside-click close & zero-antipattern guardrails', () => {
  const src = fs.readFileSync(POPOVER_TSX, 'utf-8');
  const busSrc = fs.readFileSync(BUS_TS, 'utf-8');

  // Dual named + default export
  assert.match(src, /export function SelectToAskPopover\(/);
  assert.match(src, /export default SelectToAskPopover;/);

  // Zero-dependency check for selectToAskBus.ts (no runtime imports)
  assert.doesNotMatch(busSrc, /^\s*import\s+/m, 'selectToAskBus.ts must remain zero-dependency');

  // Required presets & Chinese UI labels
  assert.ok(busSrc.includes('拆解原因'), 'Missing preset label: 拆解原因');
  assert.ok(busSrc.includes('核查反证'), 'Missing preset label: 核查反证');
  assert.ok(busSrc.includes('敏感性推演'), 'Missing preset label: 敏感性推演');
  assert.ok(src.includes('发往 FinGPT'), 'Missing submit button label: 发往 FinGPT');
  assert.match(src, /SELECT_TO_ASK_POPOVER_PRESETS/);

  // Escape & outside-click close + IME composition guard
  assert.match(src, /event\.key === 'Escape'/);
  assert.match(src, /contains\(node\)/);
  assert.match(src, /isComposing/);

  // Strict V3 + LangAlpha anti-pattern guardrails
  assert.doesNotMatch(src, /<GlassCard\b/, 'No GlassCard allowed');
  assert.doesNotMatch(src, /<svg\b/i, 'No inline svg allowed; use ShellIcon');
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/, 'No dangerouslySetInnerHTML allowed');
  assert.doesNotMatch(src, /\.innerHTML\b/, 'No innerHTML usage allowed');
  assert.doesNotMatch(src, /status-dot|dot-indicator/i, 'No decorative status dots allowed');
  assert.doesNotMatch(src, /--radius-pill|999px/, 'No pill radius allowed');

  // Rules of Hooks: no React hooks called after component's first return
  const compStart = src.indexOf('export function SelectToAskPopover(');
  assert.ok(compStart > 0);
  const compBody = src.slice(compStart);
  const firstReturn = compBody.indexOf('return null;');
  assert.ok(firstReturn > 0);
  const afterReturn = compBody.slice(firstReturn);
  assert.doesNotMatch(afterReturn, /\buse(Memo|State|Effect|Callback|Ref)\s*\(/);
});
