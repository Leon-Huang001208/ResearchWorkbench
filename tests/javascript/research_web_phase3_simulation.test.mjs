import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

import { parseRoute } from '../../app/research_web/ui/core.mjs';
import { createEmbedBridge } from '../../app/research_web/ui/frameworks/embed-bridge.mjs';
import { dollarTestData } from '../../app/research_web/ui/frameworks/fixtures/dollar-v1.mjs';
import { goldTestData } from '../../app/research_web/ui/frameworks/fixtures/gold-v0.mjs';
import { simulationWorkspaceModel } from '../../app/research_web/ui/simulation-bridge.mjs';

const root = new URL('../../', import.meta.url);
const read = (relPath) => fs.readFileSync(new URL(relPath, root), 'utf8');

test('simulationWorkspaceModel projects frameworks hub with catalog merge and JSON serializability', () => {
  const route = parseRoute('#/frameworks');
  const model = simulationWorkspaceModel({
    route,
    frameworkState: {
      status: 'ready',
      catalog: {
        items: [
          { slug: 'gold', version: '1.2', status: '可用', coverage: 88, updated_at: '2026-12-01' },
          { slug: 'dollar', version: '2.0', status: '部分', coverage: 75, updated_at: '2026-12-02' },
        ],
      },
    },
  });

  assert.equal(model.mode, 'frameworks');
  assert.equal(model.title, '研究框架');
  assert.equal(model.frameworks.slug, null);
  assert.equal(model.frameworks.detail, null);
  assert.ok(model.frameworks.items.length >= 11);
  const goldCard = model.frameworks.items.find((item) => item.slug === 'gold');
  assert.equal(goldCard.version, '1.2');
  assert.equal(goldCard.coverage, 88);
  assert.equal(goldCard.updatedAt, '2026-12-01');

  const roundTrip = JSON.parse(JSON.stringify(model));
  assert.equal(roundTrip.mode, 'frameworks');
  assert.equal(roundTrip.frameworks.items.length, model.frameworks.items.length);
});

test('simulationWorkspaceModel projects native framework detail, embed bridge readiness, bot staleness, and static embeds', () => {
  const gold = goldTestData();
  const bridge = createEmbedBridge({ origin: 'https://workbench.test' });
  const fakeWindow = { postMessage() {} };
  bridge.bind({ contentWindow: fakeWindow }, gold, 'tok-1');
  bridge.receive({
    origin: 'https://workbench.test',
    source: fakeWindow,
    data: {
      channel: 'rwb-framework-v1',
      type: 'ack',
      slug: 'gold',
      revision: gold.snapshot.revision,
      token: 'tok-1',
    },
  });

  const readyModel = simulationWorkspaceModel({
    route: parseRoute('#/frameworks/gold?tab=positioning'),
    frameworkState: { status: 'ready', data: gold },
    frameworkBot: {
      open: true,
      mode: 'explain',
      sessionId: 'sess-1',
      revision: gold.snapshot.revision,
      draft: '黄金支撑位？',
      detail: { messages: [{ id: 'm1', role: 'user', text: '黄金支撑位？' }] },
    },
    frameworkEmbedBridge: bridge,
  });

  assert.equal(readyModel.mode, 'frameworks');
  assert.equal(readyModel.frameworks.anchor, 'positioning');
  assert.equal(readyModel.frameworks.detail.slug, 'gold');
  assert.equal(readyModel.frameworks.detail.native, true);
  assert.equal(readyModel.frameworks.detail.revision, gold.snapshot.revision);
  assert.equal(readyModel.frameworks.detail.embedUrl, '/frameworks-embed/gold/');
  assert.equal(readyModel.frameworks.bot.bridgeReady, true);
  assert.equal(readyModel.frameworks.bot.errorCode, undefined);
  assert.equal(readyModel.frameworks.bot.messages.length, 1);

  // When snapshot revision advances while bot stays bound to an older revision, staleness is flagged
  const staleModel = simulationWorkspaceModel({
    route: parseRoute('#/frameworks/gold'),
    frameworkState: { status: 'ready', data: gold },
    frameworkBot: {
      open: true,
      mode: 'verify',
      sessionId: 'sess-1',
      revision: '1'.repeat(64),
    },
    frameworkEmbedBridge: bridge,
  });
  assert.equal(staleModel.frameworks.bot.errorCode, 'framework_snapshot_changed');

  // Static embeds never mount native bot
  const staticModel = simulationWorkspaceModel({
    route: parseRoute('#/frameworks/ainvest'),
    frameworkState: {
      status: 'ready',
      data: {
        framework: { slug: 'ainvest', name: 'AInvest', display: { imported_at: '2026-10-14' } },
        snapshot: { revision: 'static-rev-1' },
      },
    },
  });
  assert.equal(staticModel.frameworks.detail.native, false);
  assert.equal(staticModel.frameworks.bot, null);
});

test('simulationWorkspaceModel prevents cross-framework snapshot leaks during route transition and sanitizes unsafe embed URLs', () => {
  const gold = goldTestData();
  const transitionModel = simulationWorkspaceModel({
    route: parseRoute('#/frameworks/dollar?tab=cross-border'),
    frameworkState: { status: 'ready', data: gold },
  });
  assert.equal(transitionModel.frameworks.slug, 'dollar');
  assert.equal(transitionModel.frameworks.detail, null);
  assert.equal(transitionModel.frameworks.status, 'loading');

  for (const unsafeUrl of [
    'javascript:alert(1)',
    'data:text/html,<script>alert(1)</script>',
    '//evil.example/embed',
    'vbscript:msgbox(1)',
  ]) {
    const hacked = dollarTestData();
    hacked.framework.display = { url: unsafeUrl };
    const model = simulationWorkspaceModel({
      route: parseRoute('#/frameworks/dollar'),
      frameworkState: { status: 'ready', data: hacked },
    });
    assert.equal(model.frameworks.detail.embedUrl, '/frameworks-embed/dollar/');
  }
});

test('simulationWorkspaceModel maps #/simulation/etf-legacy and #/workbench/etf-paper exclusively to etf-paper', () => {
  for (const hash of ['#/simulation/etf-legacy', '#/workbench/etf-paper']) {
    const model = simulationWorkspaceModel({
      route: parseRoute(hash),
      etfState: {
        readiness: { gaps: ['真实交易日历缺失'] },
        runs: [{ id: 'run-1', strategy: { strategy_id: 'etf-mom', version: 'v1' }, data_cutoff: '2026-11-01' }],
        result: {
          id: 'run-1',
          strategy: {
            strategy_id: 'etf-mom',
            version: 'v1',
            asset_pool: ['510300.SH'],
            risk_budget: 0.8,
            security_cap: 0.35,
            min_cash_weight: 0.05,
          },
          data_source: 'engineering-fixture',
          data_cutoff: '2026-11-01',
          ledger_gap: { day: '2026-10-29' },
          missing: ['dividend'],
          curve: [{ nav: 1.05 }],
          state: { cash: 50000, fees: 12.5, lots: [{ symbol: '510300.SH', quantity: 1000 }] },
          review: {
            net_return: 0.05,
            gross_return: 0.052,
            max_drawdown: -0.02,
            turnover: 0.15,
            benchmark: 'CSI300',
            benchmark_return: 0.03,
            cash_weight: 0.2,
            limitations: ['仅工程输入'],
          },
          events: [{ intent: { weights: { '510300.SH': 0.8 }, reasons: { '510300.SH': 'simulated_next_session_open' } } }],
          orders: [{ symbol: '510300.SH', side: 'buy', quantity: 1000, remaining: 0, status: 'filled', reason: 'simulated_next_session_open' }],
          fills: [{ id: 'f1' }],
          mechanical_shadow: { review: { net_return: 0.048 } },
        },
      },
    });
    assert.equal(model.mode, 'etf-paper');
    assert.equal(model.etfPaper.readinessGaps[0], '真实交易日历缺失');
    assert.equal(model.etfPaper.runs.length, 1);
    assert.equal(model.etfPaper.result.positions[0].shares, 1000);
    assert.equal(model.etfPaper.result.orders[0].status, '模拟成交完成');
    assert.equal(model.etfPaper.result.mechanicalShadowReturn, '4.80%');
    assert.equal(model.etfPaper.result.ledgerGapDay, '2026-10-29');
  }
});

test('simulationWorkspaceModel projects strategy validation state, CIs, and paginated trade rows', () => {
  const model = simulationWorkspaceModel({
    route: parseRoute('#/simulation/strategies'),
    strategyController: {
      state: {
        datasets: [{ id: 'ds-1', name: '沪深300样本', sha256: 'b'.repeat(64) }],
        runs: [{ id: 'run-a', dataset_id: 'ds-1', horizon: 5, created_at: '2026-11-16T03:00:00Z' }],
        file: { name: 'sample.zip' },
        loading: false,
        busy: 'run',
        error: '',
        message: '',
        selectedRule: 'volume_stall',
        draft: {
          dataset_id: 'ds-1',
          rules: ['volume_stall', 'sma5_close'],
          horizon: 5,
          high_window: 20,
          volume_ratio: 1.5,
          near_high_pct: 2,
          ma_previous_gap_pct: 3,
          ma_close_gap_pct: 2.5,
          sell_cost_bps: 10,
        },
        detail: {
          id: 'run-a',
          dataset_id: 'ds-1',
          horizon: 5,
          created_at: '2026-11-16T03:00:00Z',
          rules: [
            {
              id: 'volume_stall',
              signal_count: 100,
              downside: { n: 100, events: 52, rate: 0.52, ci95: [0.42, 0.62] },
              sale: { n: 100, events: 55, rate: 0.55, mean: 0.012, ci_effect: [-0.002, 0.025] },
              matched: { n: 80, trigger_mean: 0.01, control_mean: -0.002, mean: 0.012 },
            },
          ],
          coverage: {
            first_market_session: '2022-01-04',
            last_market_session: '2026-11-13',
            ticker_count: 160,
            analysis_days: 1000,
            raw_rows: 160000,
          },
          configuration: {
            rules: ['volume_stall'],
            horizon: 5,
            high_window: 20,
            volume_ratio: 1.5,
            near_high_pct: 2,
            ma_previous_gap_pct: 3,
            ma_close_gap_pct: 2.5,
            sell_cost_bps: 10,
          },
        },
        events: {
          offset: 50,
          limit: 50,
          total: 51,
          items: [
            {
              date: '2025-05-06',
              ticker: '600519.SH',
              hold_return: -0.025,
              sell_advantage: 0.018,
              open_executable: true,
              control_ticker: '000858.SZ',
              control_return: -0.005,
            },
          ],
        },
      },
    },
  });

  assert.equal(model.mode, 'strategies');
  assert.equal(model.busy, true);
  assert.equal(model.message, '正在计算策略与相似对照…');
  assert.equal(model.strategies.selectedFileName, 'sample.zip');
  assert.equal(model.strategies.detail.rules[0].label, '放量滞涨');
  assert.match(model.strategies.detail.rules[0].downsideCi95, /95% 区间/);
  assert.equal(model.strategies.events.offset, 50);
  assert.equal(model.strategies.events.items[0].openExecutable, '可按假设成交');
});

test('simulationWorkspaceModel maps #/simulation/events and #/simulation/scores to EventLabSectionProps and forwards callbacks', () => {
  const calls = [];
  const callbacks = {
    onRefresh: () => calls.push('refresh'),
    onFrameworkRetry: () => calls.push('fw-retry'),
    onFrameworkAnchor: (a) => calls.push(`fw-anchor:${a}`),
    onBindFrameworkIframe: (_el, s, r) => calls.push(`fw-bind:${s}:${r}`),
    onFrameworkBotOpen: () => calls.push('bot-open'),
    onFrameworkBotClose: () => calls.push('bot-close'),
    onFrameworkBotDraftChange: (v) => calls.push(`bot-draft:${v}`),
    onFrameworkBotSubmit: (q) => calls.push(`bot-submit:${q}`),
    onFrameworkBotVerify: () => calls.push('bot-verify'),
    onEtfReplaySubmit: () => calls.push('etf-submit'),
    onEtfSelectRun: (id) => calls.push(`etf-run:${id}`),
    onStrategySelectFile: () => calls.push('strat-file'),
    onStrategyImport: () => calls.push('strat-import'),
    onStrategyDraftChange: () => calls.push('strat-draft'),
    onStrategyRun: () => calls.push('strat-run'),
    onStrategyReload: () => calls.push('strat-reload'),
    onStrategySelectRun: (id) => calls.push(`strat-select-run:${id}`),
    onStrategySelectRule: (id) => calls.push(`strat-select-rule:${id}`),
    onStrategyEventsPage: (off) => calls.push(`strat-page:${off}`),
    eventLab: {
      onCreateStudy: (d) => calls.push(`ev-create:${d?.title}`),
      onRunStudy: (p) => calls.push(`ev-score:${p?.inputsId}`),
    },
  };

  const eventsModel = simulationWorkspaceModel({
    route: parseRoute('#/simulation/events'),
    eventResearch: {
      eventLab: {
        state: {
          view: 'studies',
          data: {
            items: [{ id: 'st-1', revision: 1, payload: { spec: { title: '节假日研究' } } }],
          },
          bundles: [{ id: 'b-1', revision: 2, payload: { label: '沪深300日线' } }],
          studyDraft: { family_id: 'fam-1', title: '测试', bundle_id: 'b-1' },
        },
      },
    },
    callbacks,
  });

  assert.equal(eventsModel.mode, 'events');
  assert.equal(eventsModel.eventLab.view, 'studies');
  assert.equal(eventsModel.eventLab.rows[0].specTitle, '节假日研究');
  assert.equal(eventsModel.eventLab.bundles[0].title, '沪深300日线');
  assert.equal(eventsModel.eventLab.studyDraft.bundleId, 'b-1');

  const scoresModel = simulationWorkspaceModel({
    route: parseRoute('#/simulation/scores'),
    eventResearch: {
      eventLab: {
        state: {
          view: 'scores',
          data: {
            items: [
              {
                id: 'sc-1',
                payload: { result: { index_id: 'SSE', status: 'VALIDATED', research_score: 64 } },
              },
            ],
          },
          detailKind: 'result',
          detail: {
            id: 'a'.repeat(32),
            payload: {
              study_id: 'st-1',
              validation: { status: 'VALIDATED' },
              calendar_basis: 'verified_sessions',
              summary: { holiday_pre_5: { n: 20, mean: 0.012, median: 0.01, down: 7 } },
            },
          },
        },
      },
    },
    callbacks,
  });

  assert.equal(scoresModel.mode, 'scores');
  assert.equal(scoresModel.eventLab.view, 'scores');
  assert.equal(scoresModel.eventLab.rows[0].indexId, 'SSE');
  assert.equal(scoresModel.eventLab.rows[0].researchScore, 64);
  assert.equal(scoresModel.eventLab.detail.summaryRows[0].n, 20);
  assert.match(scoresModel.eventLab.detail.exportJsonHref, /export\?format=json$/);

  eventsModel.onRefresh();
  eventsModel.onFrameworkBotOpen();
  eventsModel.onEtfSelectRun('r1');
  eventsModel.onStrategySelectRule('sma5_close');
  eventsModel.eventLab.onCreateStudy({ title: 'S1' });
  scoresModel.eventLab.onRunStudy({ inputsId: 'in-1' });
  assert.deepEqual(calls, [
    'refresh',
    'bot-open',
    'etf-run:r1',
    'strat-select-rule:sma5_close',
    'ev-create:S1',
    'ev-score:in-1',
  ]);
});

test('SimulationWorkspace.tsx preserves all Domain 2 selectors, iframe identity stability, and XSS-safe rendering', () => {
  const tsx = read('app/research_web/ui_frontend/src/SimulationWorkspace.tsx');
  assert.equal(tsx.includes('dangerouslySetInnerHTML'), false);
  assert.equal(tsx.includes('LegacyMarkup'), false);
  assert.match(tsx, /data-rwb-react-simulation="true"/);
  assert.match(tsx, /import '\.\/styles\/phase3-simulation\.css';/);
  assert.match(tsx, /sanitizeHref/);
  assert.match(tsx, /function sanitizeIframeSrc\(/);
  assert.match(tsx, /sanitizeIframeSrc\(detail\.embedUrl\)/);
  assert.match(tsx, /EventLabSection/);

  for (const contract of [
    'data-frameworks-hub',
    'data-native-framework',
    'data-framework-bot-slot',
    'data-framework-bot-open',
    'framework-${anchor}',
    'data-etf-workspace',
    'data-etf-run',
    'data-strategy-validation',
    'data-strategy-run',
    'data-strategy-history',
    'strategy-events-prev',
    'strategy-events-next',
  ]) {
    assert.ok(tsx.includes(contract), `SimulationWorkspace.tsx must preserve ${contract}`);
  }

  // Iframe stability: keyed by detail.slug and effect gated only on slug/revision/native
  assert.match(tsx, /<iframe[\s\S]*?key=\{detail\.slug\}/);
  assert.match(tsx, /\[detail\?\.slug,\s*detail\?\.revision,\s*detail\?\.native\]/);
  // Anchor effect stability: onAnchorRef + lastAnchoredRef gated only on [anchor, detail?.slug]
  assert.match(tsx, /onAnchorRef\.current\?\.\(anchor\)/);
  assert.match(tsx, /lastAnchoredRef\.current\s*=\s*\{\s*slug:\s*detail\.slug,\s*anchor\s*\}/);
  assert.match(tsx, /\[\s*anchor,\s*detail\?\.slug\s*\]/);
});

test('phase3-simulation.css obeys token strictness, responsive rules, and reduced-motion rules', () => {
  const raw = read('app/research_web/ui_frontend/src/styles/phase3-simulation.css');
  const css = raw.replace(/\/\*[\s\S]*?\*\//g, '');

  const barePx = [...css.matchAll(/(\d+(?:\.\d+)?)px\b/g)]
    .map((m) => Number(m[1]))
    .filter((value) => value > 3);
  assert.deepEqual(barePx, [], `Unexpected bare px > 3px: ${barePx.join(', ')}`);

  const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `Unexpected bare hex literals: ${bareHex.join(', ')}`);

  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /@media\s*\(max-width:\s*48rem\)/);
  assert.match(css, /@media\s*\(max-width:\s*40\.625rem\)/);
});
