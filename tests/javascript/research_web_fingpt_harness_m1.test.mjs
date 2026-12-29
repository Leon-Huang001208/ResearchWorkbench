import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';

import {
  EXTERNAL_HARNESS_GROUP_LABEL,
  applyHarnessEvent,
  bindHarnessesCatalogSync,
  buildGroupedComposerModelOptions,
  buildHarnessPickerData,
  createOptimisticModelSwitcher,
  encodeExternalHarnessValue,
  formatTurnDuration,
  formatTurnTokens,
  projectHarnessSession,
} from '../../app/research_web/ui/fingpt-harness-client.mjs';
import { createController, parseRoute, sessionHash } from '../../app/research_web/ui/core.mjs';
import { terminalModel } from '../../app/research_web/ui/fingpt-terminal.mjs';
import { fingptWorkspaceModel, topbarModel } from '../../app/research_web/ui/shell-bridge.mjs';
import { primaryRailModel } from '../../app/research_web/ui/shell.mjs';

const rootDir = path.resolve(fileURLToPath(new URL('../../', import.meta.url)));
const shellDistEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');
const readText = (relPath) => fs.readFileSync(path.join(rootDir, relPath), 'utf8');

const sampleHarnesses = () => ({
  allowed: true,
  access_allowed: true,
  preference: {
    harness_id: 'builtin-codex',
    model: 'gpt-5.4',
    effective_harness_id: 'builtin-codex',
    effective_model: 'gpt-5.4',
  },
  items: [
    {
      id: 'builtin-codex',
      name: 'Codex',
      kind: 'local_cli',
      adapter_type: 'codex',
      builtin: true,
      enabled: true,
      fingpt_supported: true,
      available: true,
      status: 'ready',
      executable_path: '/opt/homebrew/bin/codex',
      effective_transport: 'cli',
      preferred_transport: 'auto',
      supports_acp: false,
      default_model: 'gpt-5.4',
      models: ['gpt-5.4', 'o3-pro'],
    },
    {
      id: 'builtin-claude',
      name: 'Claude Code',
      kind: 'local_cli',
      adapter_type: 'claude_code',
      builtin: true,
      enabled: true,
      fingpt_supported: true,
      available: true,
      status: 'ready',
      executable_path: '/Users/leon/.local/bin/claude',
      effective_transport: 'cli',
      preferred_transport: 'auto',
      supports_acp: false,
      default_model: 'claude-sonnet-4-6',
      models: ['claude-sonnet-4-6', 'claude-opus-4-6'],
    },
    {
      id: 'builtin-agy',
      name: 'Antigravity',
      kind: 'local_cli',
      adapter_type: 'antigravity',
      builtin: true,
      enabled: true,
      fingpt_supported: true,
      available: false,
      status: 'not_installed',
      supports_acp: true,
      acp_command: 'agy',
      acp_args: ['acp'],
      preferred_transport: 'auto',
      effective_transport: 'acp',
      default_model: '',
      models: [],
    },
    {
      id: 'builtin-external-dsh',
      name: 'DeepSeek Harness (dsh)',
      kind: 'external_dsh',
      adapter_type: 'external_dsh',
      builtin: true,
      enabled: true,
      fingpt_supported: true,
      available: false,
      status: 'unconfigured',
      endpoint_url: '',
      default_model: '',
      models: [],
    },
    {
      id: 'custom-my-cli',
      name: 'My Custom CLI',
      kind: 'local_cli',
      adapter_type: 'generic_cli',
      builtin: false,
      enabled: true,
      fingpt_supported: true,
      available: true,
      status: 'ready',
      command: 'my-cli',
      default_model: '',
      models: [],
    },
    {
      id: 'builtin-opencode',
      name: 'OpenCode',
      kind: 'local_cli',
      adapter_type: 'generic_cli',
      builtin: true,
      enabled: true,
      fingpt_supported: true,
      available: true,
      status: 'ready',
      command: 'opencode',
      default_model: '',
      models: ['local-a', 'local-b'],
    },
    {
      id: 'builtin-workbuddy',
      name: 'WorkBuddy',
      kind: 'desktop_app',
      builtin: true,
      enabled: true,
      fingpt_supported: false,
      available: true,
      status: 'ready',
    },
    {
      id: 'builtin-ollama',
      name: 'Ollama 本地模型',
      kind: 'openai_compatible',
      builtin: true,
      enabled: true,
      fingpt_supported: false,
      available: false,
      status: 'needs_config',
      base_url: 'http://127.0.0.1:11434/v1',
      model: '',
      models: [],
    },
  ],
});

const sampleCatalog = (overrides = {}) => ({
  runtime: { connected: true, model: 'deepseek-r1', provider: 'deepseek', credential_configured: true },
  modelProfiles: [
    { id: 'prof-1', name: 'DeepSeek', provider: 'deepseek', model: 'deepseek-r1', active: true, credential_configured: true },
    { id: 'prof-2', name: 'OpenAI', provider: 'openai', model: 'gpt-4.1', active: false, credential_configured: true },
  ],
  models: [],
  sessions: [],
  harnessSessions: [],
  capabilities: [],
  tools: [],
  harnesses: sampleHarnesses(),
  ...overrides,
});

const sampleExternalDetail = (overrides = {}) => ({
  id: 'fgh-sess-1',
  title: '茅台估值与现金流分析',
  session_family: 'external_harness',
  harness_id: 'builtin-codex',
  harness_name: 'Codex',
  model: 'gpt-5.4',
  mode: 'agent',
  status: 'completed',
  active_turn_id: null,
  created_at: 1766540000,
  updated_at: 1766540050,
  messages: [
    { id: 'u-1', turn_id: 't-1', role: 'user', text: '分析 600519.SH 的现金流质量与海外对标' },
    {
      id: 'a-1',
      turn_id: 't-1',
      role: 'assistant',
      text: '贵州茅台自由现金流充沛 [S1]，国际烈酒可比估值位于历史中枢 [S2]，参考本地研报摘要 [S3]。',
      turn_meta: {
        turn_id: 't-1',
        harness_id: 'builtin-codex',
        harness_name: 'Codex',
        model: 'gpt-5.4',
        transport_used: 'acp',
        mode: 'agent',
        status: 'completed',
        resumed_native: false,
        handoff_applied: false,
        duration_ms: 12400,
        token_usage: { input_tokens: 1200, output_tokens: 480, cache_read_tokens: 300, total_tokens: 1680 },
      },
    },
    { id: 'u-2', turn_id: 't-2', role: 'user', text: '切换 Claude Code 复核敏感性假设' },
    {
      id: 'a-2',
      turn_id: 't-2',
      role: 'assistant',
      text: '已基于上下文账本完成敏感性复核。',
      turn_meta: {
        turn_id: 't-2',
        harness_id: 'builtin-claude',
        harness_name: 'Claude Code',
        model: 'claude-sonnet-4-6',
        transport_used: 'cli',
        mode: 'agent',
        status: 'completed',
        resumed_native: false,
        handoff_applied: true,
        duration_ms: 8300,
        token_usage: { input_tokens: null, output_tokens: null, cache_read_tokens: null, total_tokens: null },
      },
    },
  ],
  plan: [
    { id: 'p-1', turn_id: 't-1', title: '拉取 600519.SH 财报与现金流', status: 'completed' },
    { id: 'p-2', turn_id: 't-1', title: '检索海外烈酒估值参考', status: 'in_progress' },
    { id: 'p-3', turn_id: 't-1', title: '输出敏感性校验脚本', status: 'failed' },
  ],
  sources: [
    {
      id: 'S1',
      turn_id: 't-1',
      source_kind: 'datahub',
      title: '贵州茅台财务摘要',
      provider: 'Wind PIT',
      dataset_id: 'ds-600519',
      as_of: '2026-12-24',
      excerpt: '经营现金流净额同比 +14.2%',
    },
    {
      id: 'S2',
      turn_id: 't-1',
      source_kind: 'web',
      title: 'Diageo FY26 Valuation Overview',
      provider: 'Reuters',
      url: 'https://example.com/diageo-valuation',
      accessed_at: '2026-12-24 12:30:00',
      excerpt: 'Peer forward P/E at 18.5x.',
    },
    {
      id: 'S3',
      turn_id: 't-1',
      source_kind: 'document',
      title: '白酒行业深度跟踪.pdf',
      provider: '会话上传',
      excerpt: '批价与渠道库存边际企稳',
    },
  ],
  steps: [
    {
      id: 'st-think-1',
      turn_id: 't-1',
      kind: 'thinking',
      title: '拆解现金流与估值框架',
      status: 'completed',
      summary: '先核验经营现金流/净利润比值，再对比海外可比公司。',
    },
    {
      id: 'st-tool-1',
      turn_id: 't-1',
      kind: 'tool_call',
      title: '获取股票财务数据',
      tool_name: 'get_stock_financials',
      status: 'completed',
      arguments: { asset: '600519.SH' },
      result_summary: '返回 12 期财报摘要',
      source_ids: ['S1'],
      duration_ms: 420,
    },
  ],
  workspace_files: [
    {
      path: 'artifacts/dcf_check.py',
      name: 'dcf_check.py',
      category: 'artifacts',
      size_bytes: 2048,
      mime_type: 'text/x-python',
      preview_url: '/api/research/fingpt-harness/sessions/fgh-sess-1/files/artifacts/dcf_check.py',
      download_url: '/api/research/fingpt-harness/sessions/fgh-sess-1/files/artifacts/dcf_check.py?download=1',
    },
    {
      path: 'artifacts/valuation_chart.png',
      name: 'valuation_chart.png',
      category: 'artifacts',
      size_bytes: 153600,
      mime_type: 'image/png',
      preview_url: '/api/research/fingpt-harness/sessions/fgh-sess-1/files/artifacts/valuation_chart.png',
      download_url: '/api/research/fingpt-harness/sessions/fgh-sess-1/files/artifacts/valuation_chart.png?download=1',
    },
  ],
  turns: [],
  ...overrides,
});

test('grouped selector builds External Harness and Transitional Built-in groups with text-only status and hides WorkBuddy/unauthorized tenants', () => {
  const catalog = sampleCatalog();
  const home = buildGroupedComposerModelOptions({ catalog, state: {}, detail: null, page: 'fingpt' });
  assert.equal(home.harnessesAllowed, true);
  assert.equal(home.sessionFamily, null);

  const extOptions = home.modelOptions.filter((o) => o.group === EXTERNAL_HARNESS_GROUP_LABEL);
  const builtinOptions = home.modelOptions.filter((o) => o.family === 'builtin');
  assert.equal(builtinOptions.length, 0, 'V3-M1 removes built-in AlphaDesk/DSH model options completely');
  assert.ok(extOptions.length >= 6);
  // Ready harnesses with discovered models omit redundant '（就绪）' suffix
  assert.ok(extOptions.some((o) => o.label === 'Codex · gpt-5.4'));
  assert.ok(extOptions.some((o) => o.label === 'Claude Code · claude-sonnet-4-6'));
  // Ready harness with empty models: [] offers a single crisp CLI-default option with model=""
  const emptyModelReadyOpt = extOptions.find((o) => o.harnessId === 'custom-my-cli');
  assert.ok(emptyModelReadyOpt);
  assert.equal(emptyModelReadyOpt.label, 'My Custom CLI');
  assert.equal(emptyModelReadyOpt.value, encodeExternalHarnessValue('custom-my-cli', ''));
  // Ready harness with models but no default_model also offers '<name>（默认）' (model="")
  assert.ok(extOptions.some((o) => o.label === 'OpenCode（默认）' && o.value === encodeExternalHarnessValue('builtin-opencode', '')));
  assert.ok(extOptions.some((o) => o.label === 'OpenCode · local-a'));
  // Non-ready harnesses append clear status suffix (clean brand names, zero parenthetical (agy)/(dsh))
  assert.ok(extOptions.some((o) => o.label === 'Antigravity（未安装）'));
  assert.ok(extOptions.some((o) => o.label === 'DeepSeek Harness（待配置）'));
  // No redundant '（就绪）' on ready composer options
  assert.equal(extOptions.some((o) => o.label.includes('（就绪）')), false);
  // Disabled providers and hidden models are strictly excluded; model_entries order & friendly labels are preserved
  const orderedCatalog = sampleCatalog({
    harnesses: {
      allowed: true,
      access_allowed: true,
      preference: { harness_id: 'builtin-codex', model: 'codex/b' },
      items: [
        {
          id: 'builtin-codex',
          name: 'Codex CLI',
          kind: 'local_cli',
          builtin: true,
          enabled: true,
          fingpt_supported: true,
          available: true,
          status: 'ready',
          default_model: 'codex/b',
          model_entries: [
            { id: 'codex/b', label: 'GPT-B Friendly', enabled: true, favorite: true, custom: false, order: 0 },
            { id: 'codex/a', label: 'GPT-A Friendly', enabled: true, favorite: false, custom: true, order: 1 },
            { id: 'codex/hidden', label: 'Hidden Model', enabled: false, favorite: false, custom: false, order: 2 },
          ],
        },
        {
          id: 'builtin-claude',
          name: 'Claude Code',
          kind: 'local_cli',
          builtin: true,
          enabled: false,
          fingpt_supported: true,
          available: true,
          status: 'disabled',
          model_entries: [{ id: 'claude-1', label: 'Claude 1', enabled: true }],
        },
      ],
    },
  });
  const orderedView = buildGroupedComposerModelOptions({ catalog: orderedCatalog, state: {}, detail: null, page: 'fingpt' });
  const orderedExt = orderedView.modelOptions.filter((o) => o.family === 'external_harness');
  assert.deepEqual(
    orderedExt.map((o) => [o.label, o.value]),
    [
      ['Codex · GPT-B Friendly', encodeExternalHarnessValue('builtin-codex', 'codex/b')],
      ['Codex · GPT-A Friendly', encodeExternalHarnessValue('builtin-codex', 'codex/a')],
    ],
  );
  // WorkBuddy is excluded from FinGPT
  assert.equal(extOptions.some((o) => /WorkBuddy/i.test(o.label)), false);
  // Zero colored status dot characters
  for (const opt of home.modelOptions) {
    assert.doesNotMatch(opt.label, /[●•🟢🟡🔴⚪✓]/);
  }
  // On home screen, all external harness options are selectable and zero built-in engines remain
  assert.equal(extOptions.every((o) => !o.disabled), true);
  assert.equal(home.legacyEnginesEnabled, false);

  // Non-primary / unauthorized account hides external harnesses completely
  const restricted = buildGroupedComposerModelOptions({
    catalog: sampleCatalog({ harnesses: { allowed: false, access_allowed: false, items: [], preference: null } }),
    state: {},
    detail: null,
    page: 'fingpt',
  });
  assert.equal(restricted.harnessesAllowed, false);
  assert.equal(restricted.modelOptions.some((o) => o.group === EXTERNAL_HARNESS_GROUP_LABEL), false);
  assert.equal(restricted.modelOptions.some((o) => o.family === 'external_harness'), false);
});

test('pure-external FinGPT omits built-in options and allows external <-> external switching', () => {
  const catalog = sampleCatalog();

  const inExternal = buildGroupedComposerModelOptions({
    catalog,
    state: { selectedHarnessId: 'builtin-codex', selectedHarnessModel: 'gpt-5.4' },
    detail: sampleExternalDetail(),
    page: 'fingpt',
  });
  assert.equal(inExternal.sessionFamily, 'external_harness');
  const extInExt = inExternal.modelOptions.filter((o) => o.family === 'external_harness');
  const builtinInExt = inExternal.modelOptions.filter((o) => o.family === 'builtin');
  assert.equal(extInExt.every((o) => !o.disabled), true);
  assert.equal(builtinInExt.length, 0);

  const picker = buildHarnessPickerData({ catalog, state: {}, detail: sampleExternalDetail(), page: 'fingpt' });
  assert.equal(picker.legacyEnginesEnabled, false);
  assert.equal(picker.builtinOptions.length, 0);
  assert.equal(picker.providers.some((p) => p.id === 'builtin-external-dsh'), true);
});

test('optimistic instant switch updates UI synchronously (<100ms) with zero state.busy lock, zero loadCatalog, background session isolation, and rollback on failure', async () => {
  const catalog = sampleCatalog({
    sessions: [{ id: 'bg-running', fingpt_terminal: true, status: 'running' }],
  });
  const state = {
    busy: false,
    stopping: false,
    researchMode: 'agent',
    selectedHarnessId: 'builtin-codex',
    selectedHarnessModel: 'gpt-5.4',
    terminalEngine: 'external_harness',
    detail: sampleExternalDetail(),
  };
  let renderCount = 0;
  let loadCatalogCalled = 0;
  const toasts = [];
  const apiCalls = [];
  let resolveSwitch;
  let rejectSwitch;
  let failNext = false;

  const api = {
    switchFingptHarness: (sid, body) => {
      apiCalls.push({ op: 'switchSession', sid, body });
      return new Promise((resolve, reject) => {
        if (failNext) rejectSwitch = () => reject(Object.assign(new Error('harness_family_mismatch'), { status: 409 }));
        else resolveSwitch = () => resolve({ ...state.detail, harness_id: body.harness_id, model: body.model });
      });
    },
    setHarnessPreference: async (body) => {
      apiCalls.push({ op: 'setPreference', body });
      return { ...body, effective_harness_id: body.harness_id, effective_model: body.model };
    },
    activateModelProfile: async (id) => {
      apiCalls.push({ op: 'activateProfile', id });
      return { configured: true };
    },
  };

  const switcher = createOptimisticModelSwitcher({
    state,
    catalog,
    api,
    render: () => {
      renderCount += 1;
    },
    notify: (message, opts) => toasts.push({ message, ...opts }),
    safeLog: () => {},
  });

  // 1. Instant optimistic switch from Codex -> Claude Code with reasoningEffort while another session runs in background
  const startedAt = performance.now();
  const pendingPromise = switcher(encodeExternalHarnessValue('builtin-claude', 'claude-sonnet-4-6', 'high'));
  const syncDurationMs = performance.now() - startedAt;

  assert.ok(syncDurationMs < 100, `expected <100ms sync optimistic update, got ${syncDurationMs}ms`);
  assert.equal(state.busy, false, 'must NEVER lock state.busy during switch');
  assert.equal(loadCatalogCalled, 0, 'must NEVER trigger blocking loadCatalog');
  assert.equal(state.selectedHarnessId, 'builtin-claude');
  assert.equal(state.selectedHarnessModel, 'claude-sonnet-4-6');
  assert.equal(state.selectedReasoningEffort, 'high');
  assert.equal(state.detail.harness_id, 'builtin-claude');
  assert.equal(state.detail.model, 'claude-sonnet-4-6');
  assert.equal(state.detail.reasoning_effort, 'high');
  assert.equal(renderCount, 1, 'UI must re-render synchronously before network settles');

  resolveSwitch();
  const ok = await pendingPromise;
  assert.equal(ok, true);
  assert.equal(apiCalls.filter((c) => c.op === 'switchSession').length, 1);
  assert.equal(apiCalls.find((c) => c.op === 'switchSession').body.reasoning_effort, 'high');
  assert.equal(apiCalls.filter((c) => c.op === 'setPreference').length, 1);
  assert.equal(apiCalls.find((c) => c.op === 'setPreference').body.reasoning_effort, 'high');

  // Silent in-memory sync on #/settings/* causes ZERO render() and ZERO loadCatalog() refetches (#46)
  const listeners = new Map();
  const prevWin = globalThis.window;
  globalThis.window = {
    addEventListener: (type, fn) => listeners.set(type, fn),
  };
  let syncRenders = 0;
  let syncLoads = 0;
  const syncCatalog = { harnesses: { allowed: true, items: [], preference: null } };
  const syncState = { route: { page: 'settings' } };
  try {
    bindHarnessesCatalogSync({
      loadCatalog: () => { syncLoads += 1; },
      catalog: syncCatalog,
      state: syncState,
      render: () => { syncRenders += 1; },
    });
    const handler = listeners.get('rwb:harnesses-updated');
    assert.ok(handler);
    handler({ detail: { payload: { items: [{ id: 'builtin-codex' }], preference: { harness_id: 'builtin-codex' } } } });
    assert.equal(syncCatalog.harnesses.items.length, 1);
    assert.equal(syncRenders, 0, 'Settings page must NOT re-render/flash on silent catalog sync');
    assert.equal(syncLoads, 0, 'Silent payload sync must NOT trigger redundant GET /harnesses');
    syncState.route.page = 'fingpt';
    handler({ detail: { payload: { items: [{ id: 'builtin-claude' }] } } });
    assert.equal(syncRenders, 1, 'FinGPT page refreshes composer picker in-memory');
    assert.equal(syncLoads, 0);
  } finally {
    if (prevWin === undefined) delete globalThis.window;
    else globalThis.window = prevWin;
  }

  // 2. Legacy built-in selection payloads are ignored without calling API
  const beforeCalls = apiCalls.length;
  const blocked = await switcher(JSON.stringify({ kind: 'builtin', engine: 'alphadesk', profileId: 'prof-1' }));
  assert.equal(blocked, false);
  assert.equal(apiCalls.length, beforeCalls);

  // 3. Error rollback restores previous selection and notifies with error toast
  failNext = true;
  const failPromise = switcher(encodeExternalHarnessValue('builtin-codex', 'o3-pro'));
  assert.equal(state.selectedHarnessId, 'builtin-codex');
  assert.equal(state.selectedHarnessModel, 'o3-pro');
  rejectSwitch();
  const failedOk = await failPromise;
  assert.equal(failedOk, false);
  assert.equal(state.selectedHarnessId, 'builtin-claude');
  assert.equal(state.selectedHarnessModel, 'claude-sonnet-4-6');
  assert.equal(state.detail.harness_id, 'builtin-claude');
  assert.equal(toasts.at(-1).tone, 'error');
});

test('5-artifact projection, SSE reducer, token/duration formatters, and stop partial preservation', async () => {
  assert.equal(formatTurnDuration(12400), '12.4s');
  assert.equal(formatTurnDuration(450), '450ms');
  assert.equal(formatTurnDuration(null), '--');
  assert.equal(formatTurnTokens({ input_tokens: 1200, output_tokens: 480, cache_read_tokens: 300 }), '1,200 / 480 · 缓存 300');
  assert.equal(formatTurnTokens({ input_tokens: null, output_tokens: null, total_tokens: null }), '--');
  assert.equal(formatTurnTokens(null), '--');

  const detail = sampleExternalDetail();
  const proj = projectHarnessSession(detail);
  assert.equal(proj.plan.length, 3);
  assert.deepEqual(proj.plan.map((p) => p.status), ['completed', 'in_progress', 'failed']);
  assert.equal(proj.steps.some((s) => s.kind === 'thinking'), true);
  assert.equal(proj.steps.some((s) => s.kind === 'tool' && s.name === 'get_stock_financials'), true);
  assert.deepEqual(proj.sources.map((s) => [s.id, s.sourceKind, s.channel]), [
    ['S1', 'datahub', 'DataHub'],
    ['S2', 'web', '外部网页'],
    ['S3', 'document', '文档'],
  ]);
  assert.equal(proj.sources[1].accessedAt, '2026-12-24 12:30:00');
  assert.equal(proj.workspaceFiles.length, 2);
  assert.equal(proj.workspaceFiles[0].name, 'dcf_check.py');
  assert.equal(proj.messages[1].turnMeta.harnessName, 'Codex');
  assert.equal(proj.messages[1].turnMeta.durationMs, 12400);
  assert.equal(proj.messages[3].turnMeta.handoffApplied, true);
  assert.equal(proj.messages[3].turnMeta.tokenUsage.inputTokens, null);

  // Granular SSE event reducer
  let live = sampleExternalDetail({ status: 'running', active_turn_id: 't-3', messages: [], plan: [], sources: [], steps: [], workspace_files: [] });
  live = applyHarnessEvent(live, 'plan', { turn_id: 't-3', items: [{ id: 'p1', title: '查财报', status: 'in_progress' }] });
  live = applyHarnessEvent(live, 'thinking', { id: 'th-1', turn_id: 't-3', title: '思考中', summary: '核对口径' });
  live = applyHarnessEvent(live, 'tool_call', { id: 'tc-1', turn_id: 't-3', tool_name: 'get_stock_quote', status: 'completed', duration_ms: 150 });
  live = applyHarnessEvent(live, 'source', { id: 'S1', turn_id: 't-3', source_kind: 'web', title: '公告原文', url: 'https://example.com/a', accessed_at: '2026-12-24 13:00' });
  live = applyHarnessEvent(live, 'workspace_file', { path: 'artifacts/summary.md', name: 'summary.md', category: 'artifacts', size_bytes: 512 });
  live = applyHarnessEvent(live, 'delta', { turn_id: 't-3', delta: '第一段' });
  live = applyHarnessEvent(live, 'delta', { turn_id: 't-3', delta: '第二段' });
  live = applyHarnessEvent(live, 'turn_end', { turn_id: 't-3', status: 'completed', turn_meta: { turn_id: 't-3', harness_id: 'builtin-codex', harness_name: 'Codex', model: 'gpt-5.4', duration_ms: 5600, token_usage: { input_tokens: 400, output_tokens: 120 } } });
  assert.equal(live.messages[0].text, '第一段第二段');
  assert.equal(live.messages[0].streaming, false);
  assert.equal(live.messages[0].turn_meta.duration_ms, 5600);
  assert.equal(live.workspace_files[0].name, 'summary.md');

  // Stop / cancel on external harness session via controller preserves partial artifacts
  let stopCalled = 0;
  const partialCancelled = sampleExternalDetail({ status: 'cancelled', active_turn_id: null });
  const ctl = createController({
    draftStorage: null,
    logger: () => {},
    api: {
      fingptHarnessSession: async () => sampleExternalDetail({ status: 'running', active_turn_id: 't-1' }),
      stopFingptHarness: async (sid) => {
        stopCalled += 1;
        assert.equal(sid, 'fgh-sess-1');
        return { session_id: sid, stopped: true, status: 'cancelled', session: partialCancelled };
      },
    },
  });
  const route = parseRoute(sessionHash(sampleExternalDetail()));
  assert.equal(route.sessionFamily, 'external_harness');
  await ctl.open(route);
  await ctl.cancel();
  assert.equal(stopCalled, 1);
  assert.equal(ctl.state.detail.status, 'cancelled');
  assert.equal(ctl.state.detail.steps.length, 2);
  assert.equal(ctl.state.detail.sources.length, 3);
  // Verify sidebar history deduplicates external_harness sessions even if present in catalog.sessions,
  // and rename/trash refresh both sessions and harnessSessions.
  const reloadedCatalogs = [];
  const dedupTerminal = terminalModel({
    api: { rename: async () => ({}), deleteSession: async () => ({}) },
    controller: { state: { route: { page: 'fingpt', terminal: true }, detail: null }, refresh: async () => {} },
    catalog: sampleCatalog({
      sessions: [
        { id: 'fgh-sess-1', fingpt_terminal: true, session_family: 'external_harness', title: 'Duplicate' },
        { id: 'legacy-1', fingpt_terminal: true, execution_engine: 'alphadesk', title: 'Legacy Builtin' },
      ],
      harnessSessions: [sampleExternalDetail()],
    }),
    loadCatalog: async (names) => reloadedCatalogs.push(names),
    showRoute: async () => {},
    safeLog: () => {},
    answerFeedback: new Map(),
  });
  assert.deepEqual(
    dedupTerminal.history.map((h) => h.id),
    ['fgh-sess-1'],
    'FinGPT sidebar history shows ONLY external_harness sessions and omits retired legacy built-in sessions',
  );
  await dedupTerminal.rename('fgh-sess-1', '新标题');
  await dedupTerminal.trash('fgh-sess-1');
  assert.deepEqual(reloadedCatalogs, [
    ['sessions', 'harnessSessions'],
    ['sessions', 'harnessSessions'],
  ]);
});

test('FinGPTTerminal removes legacy manual AlphaDesk/DSH toggle and renders Scheme A controls + 5-artifact projection + Settings harness UI', async (t) => {
  // Static guards against regressions
  const terminalSrc = readText('app/research_web/ui_frontend/src/FinGPTTerminal.tsx');
  assert.doesNotMatch(terminalSrc, /label="执行方式"/, 'Legacy manual AlphaDesk/DSH segmented control must be removed');
  const settingsSrc = readText('app/research_web/ui_frontend/src/SettingsWorkbench.tsx');
  assert.match(settingsSrc, /ExternalHarnessesSettings/);
  const extSettingsSrc = readText('app/research_web/ui_frontend/src/ExternalHarnessesSettings.tsx');
  assert.match(extSettingsSrc, /<StateView variant="loading" layout="detail"/);
  assert.doesNotMatch(extSettingsSrc, /正在扫描本机外置 Harness/);
  assert.doesNotMatch(extSettingsSrc, /rwb-sp-group-desc/);
  assert.doesNotMatch(extSettingsSrc, /\/\/opt\/homebrew/);
  assert.match(extSettingsSrc, /<GlassModal/);
  assert.match(extSettingsSrc, /rwb-harness-textarea/);
  assert.match(extSettingsSrc, /rwb-harness-input/);
  const terminalCss = readText('app/research_web/ui_frontend/src/styles/fingpt-terminal.css');
  assert.match(terminalCss, /select\.fg-model\s*\{[^}]*overflow:\s*hidden/s);
  assert.match(terminalCss, /option::checkmark\s*\{[^}]*display:\s*none/s);
  assert.doesNotMatch(terminalCss, /content:\s*'✓'/);

  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') assert.fail('build-ui required');
    t.skip('unbuilt checkout');
    return;
  }

  // Reuse minimal DOM harness pattern from research_web_shell_components.test.mjs
  const { createWorkbench, ExternalHarnessesSettings, mountResearchShell, resolveProviderBrand } = await import(pathToFileURL(shellDistEntry).href);
  assert.equal(resolveProviderBrand('builtin-codex'), 'codex');
  assert.equal(resolveProviderBrand('builtin-claude'), 'claude');
  assert.equal(resolveProviderBrand('builtin-claude-desktop', 'desktop_app'), 'claude');
  assert.equal(resolveProviderBrand('builtin-agy'), 'antigravity');
  assert.equal(resolveProviderBrand('builtin-external-dsh'), 'deepseek');
  assert.equal(resolveProviderBrand('builtin-opencode'), 'opencode');
  assert.equal(resolveProviderBrand('builtin-openclaw'), 'openclaw');
  assert.equal(resolveProviderBrand('builtin-hermes'), 'hermes');
  assert.equal(resolveProviderBrand('builtin-ollama', 'openai_compatible'), 'ollama');
  assert.equal(resolveProviderBrand('builtin-workbuddy', 'desktop_app'), 'workbuddy');
  assert.equal(resolveProviderBrand('__builtin__'), 'builtin');
  assert.equal(resolveProviderBrand('custom-my-cli'), 'custom');
  const { default: React } = await import('../../app/research_web/ui_frontend/node_modules/react/index.js').catch(() => ({ default: null }));
  const env = installMinimalDom();
  try {
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb = createWorkbench(container);
    const detail = sampleExternalDetail();
    const route = parseRoute(sessionHash(detail));
    const harnessesWithLevels = sampleHarnesses();
    harnessesWithLevels.items = harnessesWithLevels.items.map((it) =>
      it.id === 'builtin-codex'
        ? {
            ...it,
            model_entries: [
              {
                id: 'gpt-5.4',
                label: 'GPT 5.4',
                enabled: true,
                favorite: true,
                custom: false,
                order: 0,
                default_reasoning_effort: 'high',
                reasoning_levels: [
                  { id: 'low', label: 'Low' },
                  { id: 'medium', label: 'Medium' },
                  { id: 'high', label: 'High' },
                  { id: 'xhigh', label: 'Extra' },
                ],
              },
              { id: 'o3-pro', label: 'O3 Pro', enabled: true, favorite: false, custom: false, order: 1, reasoning_levels: [] },
            ],
          }
        : it,
    );
    const catalog = sampleCatalog({ harnesses: harnessesWithLevels, harnessSessions: [detail] });
    const state = {
      route,
      detail,
      draft: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'gpt-5.4',
      selectedReasoningEffort: 'high',
      terminalEngine: 'external_harness',
      researchMode: 'agent',
      sourceScope: ['datahub', 'uploads'],
      toolIds: [],
      methodIds: [],
      expectedFormats: null,
    };
    const sent = [];
    const modelSelections = [];
    const terminal = terminalModel({
      api: {},
      controller: { state, cancel: async () => {} },
      catalog,
      safeLog: () => {},
      answerFeedback: new Map(),
    });
    terminal.send = async (q) => sent.push(q);
    terminal.skills = async () => [];

    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route }),
      rail: primaryRailModel({ route }),
      page: '',
      fingpt: fingptWorkspaceModel({
        state,
        route,
        detail,
        catalog,
        terminal,
        onModelChange: (val) => modelSelections.push(JSON.parse(val)),
      }),
    });
    await flush();

    // 1. 3-Pane Liquid-Glass Model + Thinking Level Picker with official provider icons & switching boundary
    const trigger = container.querySelector('.fg-picker-trigger');
    assert.ok(trigger, '3-pane FinGPTModelPicker trigger must render when harnessesAllowed');
    assert.ok(trigger.querySelector('[data-provider-icon="codex"]'), 'Trigger must display active provider icon');
    assert.match(trigger.textContent, /GPT 5\.4 · High/);
    trigger.click();
    await flush();
    const popover = container.querySelector('.fg-picker-popover');
    assert.ok(popover, '3-pane popover must open on trigger click');
    // Left rail uses icon-only official brand marks (no abbreviated text) with full-name tooltip & aria-label
    const codexTab = popover.querySelector('[data-rail-tab="builtin-codex"]');
    assert.ok(codexTab && codexTab.querySelector('[data-provider-icon="codex"]'));
    assert.equal(codexTab.textContent.trim(), '', 'Left rail provider buttons must be icon-only');
    assert.equal(codexTab.getAttribute('aria-label'), 'Codex');
    assert.equal(codexTab.getAttribute('data-tooltip'), 'Codex');
    assert.ok(popover.querySelector('[data-rail-tab="builtin-claude"] [data-provider-icon="claude"]'));
    assert.ok(popover.querySelector('[data-rail-tab="builtin-agy"] [data-provider-icon="antigravity"]'));
    assert.ok(popover.querySelector('[data-rail-tab="builtin-external-dsh"] [data-provider-icon="deepseek"]'));
    assert.ok(popover.querySelector('[data-rail-tab="custom-my-cli"] [data-provider-icon="custom"]'));
    // Built-in rail tab is completely removed in V3-M1
    assert.equal(popover.querySelector('[data-rail-tab="builtin"]'), null, 'Built-in rail tab must not render in V3-M1');
    assert.equal(popover.textContent.includes('过渡内置'), false, 'No legacy built-in label in picker');

    // Zero-ready-harness empty-state guide renders a minimalist banner with a valid #/settings/agents link
    const emptyCatalog = sampleCatalog({
      harnesses: {
        allowed: true,
        access_allowed: true,
        preference: null,
        items: [
          {
            id: 'builtin-codex',
            name: 'Codex',
            enabled: true,
            fingpt_supported: true,
            available: false,
            status: 'not_installed',
            models: [],
          },
        ],
      },
      harnessSessions: [],
    });
    const emptyRoute = { page: 'fingpt', terminal: true };
    const emptyState = { route: emptyRoute, detail: null, draft: '', researchMode: 'quick', sourceScope: ['datahub', 'uploads'], toolIds: [], methodIds: [], expectedFormats: null };
    const emptyTerminal = terminalModel({
      api: {},
      controller: { state: emptyState, cancel: async () => {} },
      catalog: emptyCatalog,
      safeLog: () => {},
      answerFeedback: new Map(),
    });
    assert.equal(emptyTerminal.ready, false, 'terminal.ready must be false when zero external harnesses are ready');
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route: emptyRoute }),
      rail: primaryRailModel({ route: emptyRoute }),
      page: '',
      fingpt: fingptWorkspaceModel({ state: emptyState, route: emptyRoute, detail: null, catalog: emptyCatalog, terminal: emptyTerminal }),
    });
    await flush();
    const emptyGuide = container.querySelector('[data-fingpt-no-harness="true"]');
    assert.ok(emptyGuide, 'FinGPT must render empty-state guide when zero external harnesses are ready');
    const guideLink = emptyGuide.querySelector('a[href="#/settings/agents"]');
    assert.ok(guideLink, 'Zero-harness empty-state guide must link to #/settings/agents');

    // Restore original active study view for subsequent assertions
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route }),
      rail: primaryRailModel({ route }),
      page: '',
      fingpt: fingptWorkspaceModel({
        state,
        route,
        detail,
        catalog,
        terminal,
        onModelChange: (val) => modelSelections.push(JSON.parse(val)),
      }),
    });
    await flush();
    const restoredTrigger = container.querySelector('.fg-picker-trigger');
    restoredTrigger.click();
    await flush();
    const restoredPopover = container.querySelector('.fg-picker-popover');
    // Favorites rail tab & Settings '+' link exist
    assert.ok(restoredPopover.querySelector('[data-rail-tab="favorites"]'));
    assert.equal(restoredPopover.querySelector('.fg-picker-rail-settings').getAttribute('href'), '#/settings/agents');
    // Right pane shows Thinking Levels for active model and clicking 'Extra' emits reasoningEffort: 'xhigh'
    const levelsPane = restoredPopover.querySelector('[data-picker-levels]');
    assert.ok(levelsPane, 'Thinking Level right pane must appear for models with reasoning_levels');
    assert.match(levelsPane.textContent, /Thinking Level.*Low.*Medium.*High.*Extra/s);
    restoredPopover.querySelector('[data-picker-level="xhigh"]').click();
    await flush();
    assert.deepEqual(modelSelections, [{ kind: 'external_harness', harnessId: 'builtin-codex', model: 'gpt-5.4', reasoningEffort: 'xhigh' }]);
    assert.equal(container.querySelector('.fg-picker-popover'), null, 'Popover closes after selecting level');

    // 2. Plan / Todo with status icons, collapsible Agent-mode execution trail, thinking & tool steps
    const trailToggle = container.querySelector('.fg-trail .fg-think');
    assert.ok(trailToggle, 'Completed Agent-mode ResearchTrail must expose collapsible toggle');
    assert.equal(trailToggle.getAttribute('aria-expanded'), 'false', 'Completed Agent-mode trail auto-collapses by default');
    trailToggle.click();
    await flush();
    const taskRows = container.querySelectorAll('.fg-task-q');
    assert.equal(taskRows.length, 3);
    assert.match(taskRows[0].textContent, /拉取 600519\.SH/);
    assert.equal(taskRows[0].querySelectorAll('svg').length, 1);
    assert.equal(container.querySelectorAll('.fg-step[data-kind="thinking"]').length, 1);
    assert.equal(container.querySelectorAll('.fg-step[data-kind="tool"]').length, 1);

    // 3. Distinguished source kinds: DataHub vs 外部网页 (drill-down with clickable URL) vs 文档
    const desk = container.querySelector('.fg-desk');
    assert.ok(desk, 'Desk panel should be open when sources & workspace files exist');
    assert.ok(desk.querySelector('.fg-source-card[data-source-kind="datahub"]'), 'DataHub source row rendered');
    assert.ok(desk.querySelector('.fg-source-card[data-source-kind="web"]'), 'Web source row rendered');
    assert.ok(desk.querySelector('.fg-source-card[data-source-kind="document"]'), 'Document source row rendered');
    assert.ok(desk.querySelector('[data-source-filter="web"]'), 'Mixed sources render kind filter bar');
    desk.querySelector('.fg-source-card[data-source-kind="web"] [data-source-open]').click();
    await flush();
    const webLink = desk.querySelector('a[href="https://example.com/diageo-valuation"]');
    assert.ok(webLink, 'Web source drill-down detail must expose clickable external URL');
    desk.querySelector('[data-source-detail-back="true"]').click();
    await flush();

    // 4. Workspace intermediate files with preview & download links
    const wsSection = desk.querySelector('.fg-workspace-files');
    assert.ok(wsSection, 'Workspace files section must render');
    assert.match(wsSection.textContent, /dcf_check\.py/);
    assert.match(wsSection.textContent, /valuation_chart\.png/);
    assert.ok(wsSection.querySelector('a[download="dcf_check.py"]'));
    assert.ok(wsSection.querySelector('a[download="valuation_chart.png"]'));

    // 5. V2-M1: Answer footers stay clean (minimal icon actions only, ZERO long TurnMetaBar text under answers)
    assert.equal(container.querySelectorAll('[data-turn-meta]').length, 0);
    assert.equal(container.querySelectorAll('.fg-answer-footer .fg-actions').length, 2);

    // 6. Cancelled turn preserves partial artifacts and renders retry button
    const cancelledDetail = sampleExternalDetail({ status: 'cancelled' });
    const cancelledTerminal = terminalModel({
      api: {},
      controller: { state: { ...state, detail: cancelledDetail }, cancel: async () => {} },
      catalog,
      safeLog: () => {},
      answerFeedback: new Map(),
    });
    cancelledTerminal.send = async (q) => sent.push(q);
    cancelledTerminal.skills = async () => [];
    wb.paint({
      className: 'app-shell',
      topbar: topbarModel({ route }),
      rail: primaryRailModel({ route }),
      page: '',
      fingpt: fingptWorkspaceModel({ state: { ...state, detail: cancelledDetail }, route, detail: cancelledDetail, catalog, terminal: cancelledTerminal }),
    });
    await flush();
    const cancelBar = container.querySelector('.fg-cancel-bar');
    assert.ok(cancelBar, 'Cancelled external harness turn must show interrupted status line');
    assert.match(cancelBar.textContent, /运行已中断/);
    const resumePlayBtn = container.querySelector('.fg-send-btn[data-send-state="resume"][data-resume-checkpoint="true"]');
    assert.ok(resumePlayBtn, 'Cancelled external harness turn must switch composer send button to ▶ resume');
    assert.ok(container.querySelector('.fg-workspace-files'), 'Workspace files remain preserved after cancel');

    wb.unmount?.();

    // 7. Settings ExternalHarnessesSettings: T3-style Master-Detail provider & per-model selector + GlassModal + 403 hide
    const settingsHost = env.doc.createElement('div');
    env.doc.body.appendChild(settingsHost);
    const requests = [];
    let currentItems = sampleHarnesses().items.map((it) =>
      it.id === 'builtin-codex'
        ? {
            ...it,
            version: '0.180.0',
            model_entries: [
              {
                id: 'gpt-5.4',
                label: 'GPT 5.4 Display',
                enabled: true,
                favorite: true,
                custom: false,
                order: 0,
                reasoning_levels: [
                  { id: 'low', label: 'Low' },
                  { id: 'medium', label: 'Medium' },
                  { id: 'high', label: 'High' },
                  { id: 'xhigh', label: 'Extra' },
                ],
                default_reasoning_effort: 'high',
              },
              { id: 'o3-pro', label: 'O3 Pro', enabled: true, favorite: false, custom: true, order: 1 },
              { id: 'legacy-hidden', label: 'Hidden Legacy', enabled: false, favorite: false, custom: false, order: 2 },
            ],
          }
        : it,
    );
    const mockFetcher = async (url, init = {}) => {
      const pathOnly = String(url).split('?')[0];
      requests.push({ url: String(url), path: pathOnly, method: init.method || 'GET', body: init.body ? JSON.parse(init.body) : null });
      if (pathOnly.includes('/probe')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            item: { ...currentItems[0], available: true, status: 'ready', version: '0.24.0' },
            probe: { status: 'ready', available: true, version: '0.24.0', message: 'Codex 就绪' },
          }),
        };
      }
      if ((init.method || 'GET') === 'PUT' && pathOnly.includes('/harnesses/')) {
        const id = pathOnly.split('/').pop();
        const body = init.body ? JSON.parse(init.body) : {};
        currentItems = currentItems.map((i) => (i.id === id ? { ...i, ...body } : i));
        const updated = currentItems.find((i) => i.id === id);
        return { ok: true, status: 200, json: async () => ({ item: updated, items: currentItems }) };
      }
      if ((init.method || 'GET') === 'POST' && pathOnly.endsWith('/harnesses')) {
        const body = init.body ? JSON.parse(init.body) : {};
        const created = { id: 'custom-new-cli', builtin: false, available: true, status: 'ready', fingpt_supported: true, ...body };
        currentItems = [...currentItems, created];
        return { ok: true, status: 201, json: async () => ({ item: created, items: currentItems }) };
      }
      if ((init.method || 'GET') === 'DELETE') {
        const id = pathOnly.split('/').pop();
        currentItems = currentItems.filter((i) => i.id !== id);
        return { ok: true, status: 200, json: async () => ({ deleted: id, items: currentItems }) };
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({ allowed: true, items: currentItems, preference: sampleHarnesses().preference }),
      };
    };

    const el = (type, props) => ({ $$typeof: Symbol.for('react.transitional.element'), type, key: null, props: props || {} });
    const shell = mountResearchShell(settingsHost, {
      children: el(ExternalHarnessesSettings, { api: '/api/research', fetcher: mockFetcher }),
    });
    await flush();
    assert.ok(settingsHost.querySelector('[data-external-harnesses-settings]'));
    assert.ok(settingsHost.querySelector('[data-harness-master-detail]'));
    assert.equal(requests.some((r) => r.url.includes('/harnesses?scope=all')), true);
    assert.ok(settingsHost.querySelector('[data-harness-row="builtin-codex"]'));
    assert.equal(
      settingsHost.querySelector('[data-harness-row="builtin-codex"] .rwb-hm-provider-name').hasAttribute('data-tooltip'),
      false,
      'Non-truncated provider names must not show redundant hover tooltips',
    );
    assert.ok(settingsHost.querySelector('[data-harness-row="builtin-codex"] [data-provider-icon="codex"]'));
    assert.ok(settingsHost.querySelector('[data-harness-row="builtin-claude"] [data-provider-icon="claude"]'));
    assert.ok(settingsHost.querySelector('[data-harness-row="builtin-agy"] [data-provider-icon="antigravity"]'));
    assert.ok(settingsHost.querySelector('[data-harness-row="builtin-external-dsh"] [data-provider-icon="deepseek"]'));
    assert.ok(settingsHost.querySelector('[data-harness-row="custom-my-cli"] [data-provider-icon="custom"]'));
    assert.ok(settingsHost.querySelector('[data-harness-row="builtin-workbuddy"]'));
    assert.ok(settingsHost.querySelector('[data-harness-row="builtin-workbuddy"] [data-provider-icon="workbuddy"]'));

    // Exactly ONE '+ 添加提供方' button (in left rail footer; zero duplicate in header bar)
    const addProviderBtns = settingsHost.querySelectorAll('button').filter((b) => b.textContent.includes('添加提供方'));
    assert.equal(addProviderBtns.length, 1, 'Must render exactly 1 添加提供方 button (left rail footer only)');

    // Default selected provider (Codex): minimal header badges (status only, no CLI/FinGPT·报告/设为默认/探测/配置 buttons)
    assert.equal(settingsHost.querySelector('[data-harness-detail]').getAttribute('data-harness-detail'), 'builtin-codex');
    assert.equal(settingsHost.querySelector('[data-harness-scope="fingpt"]'), null, 'No redundant FinGPT·报告 badge');
    assert.equal(settingsHost.querySelector('[data-harness-transport="cli"]'), null, 'No redundant CLI badge');
    assert.ok(settingsHost.querySelector('[data-enabled-models] [data-model-row="gpt-5.4"]'));
    assert.equal(
      settingsHost.querySelector('[data-enabled-models] [data-model-row="gpt-5.4"] [data-reasoning-count="4"]').textContent,
      '4 档思考',
    );
    assert.ok(settingsHost.querySelector('[data-enabled-models] [data-model-row="o3-pro"]'));
    assert.ok(settingsHost.querySelector('[data-hidden-models] [data-model-row="legacy-hidden"]'));
    // Verify single dynamic bulk toggle: shows '全部停用' (and NOT '全部启用') when enabled models exist
    const bulkBtns = settingsHost.querySelectorAll('.rwb-hm-bulk-actions button');
    assert.equal(bulkBtns.some((b) => b.textContent.trim() === '全部停用'), true);
    assert.equal(bulkBtns.some((b) => b.textContent.trim() === '全部启用'), false, 'Must not show both 全部停用 and 全部启用 side-by-side');
    // Verify DOM container identity stays stable (no remount) and zero redundant GET /harnesses on clicks
    const detailNodeBefore = settingsHost.querySelector('[data-harness-detail]');
    const getCountBefore = requests.filter((r) => r.method === 'GET').length;

    const findBtn = (host, label) => host.querySelectorAll('button').find((b) => b.getAttribute('aria-label') === label);
    assert.equal(findBtn(settingsHost, '探测 Codex'), undefined, 'Per-provider probe button removed');
    assert.equal(findBtn(settingsHost, '配置 Codex'), undefined, 'Auto-discovered builtin Codex must not show edit button');
    assert.doesNotMatch(settingsHost.textContent, /设为 FinGPT 默认/, '设为 FinGPT 默认 button removed');

    // Reorder model (move o3-pro up) persists model_order
    const moveUpBtn = findBtn(settingsHost, '上移 O3 Pro');
    assert.ok(moveUpBtn);
    moveUpBtn.click();
    await flush();
    const reorderReq = requests.findLast((r) => r.path.endsWith('/harnesses/builtin-codex') && r.method === 'PUT');
    assert.ok(reorderReq && reorderReq.url.includes('scope=all&include_disabled=true'));
    assert.deepEqual(reorderReq.body.model_order, ['o3-pro', 'gpt-5.4']);

    // Star / favorite toggle persists favorite_models
    const starBtn = findBtn(settingsHost, '收藏 O3 Pro');
    assert.ok(starBtn);
    starBtn.click();
    await flush();
    const starReq = requests.findLast((r) => r.path.endsWith('/harnesses/builtin-codex') && r.method === 'PUT');
    assert.equal(starReq.body.favorite_models.includes('o3-pro'), true);
    assert.equal(settingsHost.querySelector('[data-harness-detail]'), detailNodeBefore, 'Settings detail DOM must NOT remount on reorder/star');
    assert.equal(requests.filter((r) => r.method === 'GET').length, getCountBefore, 'Reorder/star must NOT trigger redundant GET refetches');

    // Open Add Custom Model modal
    const addModelBtn = settingsHost.querySelectorAll('button').find((b) => b.textContent.includes('添加自定义模型'));
    assert.ok(addModelBtn);
    addModelBtn.click();
    await flush();
    assert.ok(settingsHost.querySelector('[data-custom-model-editor]'));
    const cancelModelBtn = settingsHost.querySelectorAll('button').find((b) => b.textContent.trim() === '取消');
    cancelModelBtn.click();
    await flush();

    // Select Reports-only WorkBuddy -> shows '仅报告' badge & desktop note, no edit button
    settingsHost.querySelector('[data-harness-row="builtin-workbuddy"] .rwb-hm-provider-select').click();
    await flush();
    const wbDetail = settingsHost.querySelector('[data-harness-detail]');
    assert.equal(wbDetail.getAttribute('data-harness-detail'), 'builtin-workbuddy');
    assert.equal(wbDetail.querySelector('[data-harness-scope="reports"]').textContent, '仅报告');
    assert.equal(findBtn(settingsHost, '配置 WorkBuddy'), undefined, 'Builtin WorkBuddy must not show edit button');
    assert.match(wbDetail.textContent, /桌面端应用仅用于报告工作流/);

    // Select Antigravity -> shows ACP badge, NO edit button for auto-discovered builtin
    settingsHost.querySelector('[data-harness-row="builtin-agy"] .rwb-hm-provider-select').click();
    await flush();
    assert.equal(settingsHost.querySelector('[data-harness-transport="acp"]').textContent, 'ACP');
    assert.equal(findBtn(settingsHost, '配置 Antigravity'), undefined, 'Auto-discovered builtin Antigravity must not show edit button');

    // Select Ollama -> DOES show edit button with ONLY 2 simple fields (API 地址 + 模型名称)
    settingsHost.querySelector('[data-harness-row="builtin-ollama"] .rwb-hm-provider-select').click();
    await flush();
    const editOllamaBtn = findBtn(settingsHost, '配置 Ollama 本地模型');
    assert.ok(editOllamaBtn, 'builtin-ollama must show edit button');
    editOllamaBtn.click();
    await flush();
    const ollamaEditor = settingsHost.querySelector('[data-harness-editor]');
    assert.ok(ollamaEditor);
    assert.match(ollamaEditor.textContent, /API 地址/);
    assert.match(ollamaEditor.textContent, /模型名称/);
    assert.doesNotMatch(ollamaEditor.textContent, /ACP 参数/, 'Ollama modal must show only 2 simple fields');
    const cancelOllamaBtn = settingsHost.querySelectorAll('button').find((b) => b.textContent.trim() === '取消');
    cancelOllamaBtn.click();
    await flush();

    // Select custom CLI -> DOES show edit button (with collapsed button-driven 高级选项) & delete button -> save omits kind
    settingsHost.querySelector('[data-harness-row="custom-my-cli"] .rwb-hm-provider-select').click();
    await flush();
    const editCustomBtn = findBtn(settingsHost, '配置 My Custom CLI');
    assert.ok(editCustomBtn, 'Custom CLI must show edit button');
    editCustomBtn.click();
    await flush();
    const customEditor = settingsHost.querySelector('[data-harness-editor]');
    assert.ok(customEditor);
    const advTrigger = customEditor.querySelector('.rwb-hm-advanced-trigger');
    assert.ok(advTrigger, 'Must use dedicated .rwb-hm-advanced-trigger button (not native details box)');
    assert.equal(advTrigger.getAttribute('aria-expanded'), 'false');
    assert.equal(customEditor.querySelector('[data-harness-advanced-body]'), null, 'Advanced fields collapsed by default');
    advTrigger.click();
    await flush();
    assert.equal(advTrigger.getAttribute('aria-expanded'), 'true');
    assert.ok(customEditor.querySelector('[data-harness-advanced-body]'), 'Advanced fields expand on click');
    assert.ok(customEditor.querySelectorAll('.rwb-harness-textarea').length >= 1, 'Advanced textarea uses styled .rwb-harness-textarea');
    const saveCustomBtn = settingsHost.querySelectorAll('button').find((b) => b.textContent.trim() === '保存');
    assert.ok(saveCustomBtn);
    saveCustomBtn.click();
    await flush();
    const putCustom = requests.find((r) => r.path.endsWith('/harnesses/custom-my-cli') && r.method === 'PUT');
    assert.ok(putCustom);
    assert.equal(putCustom.body.preferred_transport, 'auto');
    assert.equal(Object.hasOwn(putCustom.body, 'kind'), false, 'PUT /harnesses/{id} must omit kind');

    const delBtn = findBtn(settingsHost, '删除 My Custom CLI');
    assert.ok(delBtn);
    delBtn.click();
    await flush();
    assert.equal(requests.some((r) => r.path.endsWith('/harnesses/custom-my-cli') && r.method === 'DELETE' && r.url.includes('scope=all&include_disabled=true')), true);
    assert.equal(settingsHost.querySelector('[data-harness-row="custom-my-cli"]'), null);
    shell.dispose();

    // Non-primary tenant (HTTP 403 external_harness_forbidden) hides section cleanly
    const hiddenHost = env.doc.createElement('div');
    env.doc.body.appendChild(hiddenHost);
    const forbiddenShell = mountResearchShell(hiddenHost, {
      children: el(ExternalHarnessesSettings, {
        api: '/api/research',
        fetcher: async () => ({
          ok: false,
          status: 403,
          json: async () => ({ error: { code: 'external_harness_forbidden', message: 'forbidden' } }),
        }),
      }),
    });
    await flush();
    assert.equal(hiddenHost.querySelector('[data-external-harnesses-settings]'), null);
    forbiddenShell.dispose();
  } finally {
    env.cleanup();
  }
});

test('Settings ExternalHarnessesSettings: default globalThis.fetch + inline callbacks execute exactly 1 GET on mount and 0 GETs on toggle/star/reorder', async (t) => {
  const extSettingsSrc = readText('app/research_web/ui_frontend/src/ExternalHarnessesSettings.tsx');
  assert.doesNotMatch(extSettingsSrc, /globalThis\.fetch\.bind/, 'Must not call globalThis.fetch.bind on render (causes infinite useEffect refetch loop)');
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') assert.fail('build-ui required');
    t.skip('unbuilt checkout');
    return;
  }
  const { mountResearchShell, ExternalHarnessesSettings } = await import(pathToFileURL(shellDistEntry).href);
  const el = (type, props) => ({ $$typeof: Symbol.for('react.transitional.element'), type, key: null, props: props || {} });
  const env = installMinimalDom();
  const prevFetch = globalThis.fetch;
  let getCount = 0;
  let putCount = 0;
  let items = [
    {
      id: 'builtin-codex',
      name: 'Codex',
      kind: 'local_cli',
      builtin: true,
      enabled: true,
      fingpt_supported: true,
      available: true,
      status: 'ready',
      default_model: 'gpt-5.4',
      models: ['gpt-5.4', 'o3-pro'],
      model_entries: [
        { id: 'gpt-5.4', label: 'GPT-5.4', custom: false, enabled: true, favorite: false, order: 0 },
        { id: 'o3-pro', label: 'O3 Pro', custom: false, enabled: true, favorite: false, order: 1 },
      ],
    },
  ];
  globalThis.fetch = async (url, init = {}) => {
    const method = (init.method || 'GET').toUpperCase();
    const u = String(url);
    const pathOnly = u.split('?')[0];
    if (method === 'GET' && pathOnly.includes('/harnesses')) {
      getCount += 1;
      return { ok: true, status: 200, json: async () => ({ allowed: true, items, preference: { harness_id: 'builtin-codex', model: 'gpt-5.4' } }) };
    }
    if (method === 'PUT' && pathOnly.endsWith('/harnesses/builtin-codex')) {
      putCount += 1;
      const body = JSON.parse(String(init.body || '{}'));
      const hidden = new Set(body.hidden_models || []);
      const favs = new Set(body.favorite_models || []);
      const order = Array.isArray(body.model_order) ? body.model_order : ['gpt-5.4', 'o3-pro'];
      const base = items[0];
      const nextEntries = [
        ...order.map((id, idx) => ({ id, label: id === 'gpt-5.4' ? 'GPT-5.4' : 'O3 Pro', custom: false, enabled: true, favorite: favs.has(id), order: idx })),
        ...[...hidden].map((id, idx) => ({ id, label: id === 'gpt-5.4' ? 'GPT-5.4' : 'O3 Pro', custom: false, enabled: false, favorite: favs.has(id), order: order.length + idx })),
      ];
      items = [{ ...base, ...body, model_entries: nextEntries }];
      return { ok: true, status: 200, json: async () => ({ allowed: true, item: items[0], items, preference: { harness_id: 'builtin-codex', model: 'gpt-5.4' } }) };
    }
    return { ok: true, status: 200, json: async () => ({}) };
  };
  try {
    const host = env.doc.createElement('div');
    env.doc.body.appendChild(host);
    // Intentionally omit `fetcher` (exercises defaultFetch) and pass fresh inline onHarnessesChange
    const shell = mountResearchShell(host, {
      children: el(ExternalHarnessesSettings, {
        api: '/api/research',
        onHarnessesChange: () => {},
      }),
    });
    await flush();
    await flush();
    assert.equal(getCount, 1, `Expected exactly 1 initial GET /harnesses without fetcher prop, got ${getCount}`);

    // Click star + hide toggle and verify 0 additional GET /harnesses calls
    const starBtn = host.querySelectorAll('button').find((b) => b.getAttribute('aria-label') === '收藏 O3 Pro');
    assert.ok(starBtn);
    starBtn.click();
    await flush();

    const toggleSwitch = host.querySelector('[data-enabled-models] [data-model-row="o3-pro"] [role="switch"]');
    assert.ok(toggleSwitch);
    toggleSwitch.click();
    await flush();
    await flush();

    assert.equal(putCount, 2, 'Expected 2 PUT /harnesses/builtin-codex calls for star + hide toggle');
    assert.equal(getCount, 1, `Expected ZERO additional GET /harnesses after clicks (still 1 total), got ${getCount}`);
    assert.ok(
      host.querySelector('[data-hidden-models] [data-model-row="o3-pro"]'),
      'Hidden model o3-pro must stay in hidden section without being overwritten by refetch',
    );
    shell.dispose();
  } finally {
    globalThis.fetch = prevFetch;
    env.cleanup();
  }
});

test('Settings ExternalHarnessesSettings: toggling Hermes Agent OFF preserves all 3 Reports-only providers even when PUT returns scope=fingpt items', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') assert.fail('build-ui required');
    t.skip('unbuilt checkout');
    return;
  }
  const { mountResearchShell, ExternalHarnessesSettings } = await import(pathToFileURL(shellDistEntry).href);
  const el = (type, props) => ({ $$typeof: Symbol.for('react.transitional.element'), type, key: null, props: props || {} });
  const env = installMinimalDom();
  let putUrl = '';
  const allItems = [
    { id: 'builtin-hermes', name: 'Hermes Agent', kind: 'local_cli', builtin: true, enabled: true, fingpt_supported: true, available: true, status: 'ready', models: [] },
    { id: 'builtin-workbuddy', name: 'WorkBuddy', kind: 'desktop_app', builtin: true, enabled: true, fingpt_supported: false, available: true, status: 'ready', models: [] },
    { id: 'builtin-claude-desktop', name: 'Claude Desktop', kind: 'desktop_app', builtin: true, enabled: true, fingpt_supported: false, available: true, status: 'ready', models: [] },
    { id: 'builtin-ollama', name: 'Ollama', kind: 'openai_compatible', builtin: true, enabled: true, fingpt_supported: false, available: true, status: 'ready', models: [] },
  ];
  const mockFetcher = async (url, init = {}) => {
    const method = (init.method || 'GET').toUpperCase();
    if (method === 'GET') {
      return { ok: true, status: 200, json: async () => ({ allowed: true, items: allItems, preference: { harness_id: 'builtin-hermes' } }) };
    }
    if (method === 'PUT') {
      putUrl = String(url);
      const body = JSON.parse(String(init.body || '{}'));
      const updatedHermes = { ...allItems[0], ...body, status: body.enabled === false ? 'disabled' : 'ready' };
      // Simulate narrower scope='fingpt' response (omitting all 3 Reports-only items)
      return { ok: true, status: 200, json: async () => ({ allowed: true, item: updatedHermes, items: [updatedHermes] }) };
    }
    return { ok: true, status: 200, json: async () => ({}) };
  };
  try {
    const host = env.doc.createElement('div');
    env.doc.body.appendChild(host);
    const shell = mountResearchShell(host, {
      children: el(ExternalHarnessesSettings, { api: '/api/research', fetcher: mockFetcher }),
    });
    await flush();
    assert.ok(host.querySelector('[data-harness-row="builtin-workbuddy"]'));
    assert.ok(host.querySelector('[data-harness-row="builtin-claude-desktop"]'));
    assert.ok(host.querySelector('[data-harness-row="builtin-ollama"]'));

    // Toggle Hermes Agent OFF
    const hermesSwitch = host.querySelector('[data-harness-row="builtin-hermes"] [role="switch"]');
    assert.ok(hermesSwitch);
    hermesSwitch.click();
    await flush();

    assert.match(putUrl, /\/harnesses\/builtin-hermes\?scope=all&include_disabled=true$/, 'PUT must request scope=all&include_disabled=true');
    assert.ok(host.querySelector('[data-harness-row="builtin-hermes"]'), 'Hermes row stays visible');
    assert.ok(host.querySelector('[data-harness-row="builtin-workbuddy"]'), 'WorkBuddy must NOT disappear on Hermes toggle');
    assert.ok(host.querySelector('[data-harness-row="builtin-claude-desktop"]'), 'Claude Desktop must NOT disappear on Hermes toggle');
    assert.ok(host.querySelector('[data-harness-row="builtin-ollama"]'), 'Ollama must NOT disappear on Hermes toggle');
    assert.ok(host.querySelector('[data-harness-row="builtin-ollama"] [data-provider-icon="ollama"]'));
    shell.dispose();
  } finally {
    env.cleanup();
  }
});

test('Workbench: opening and closing Settings over FinGPT keeps FinGPT DOM and .fg-top-tools mounted with zero remount or flow shift', async (t) => {
  if (!fs.existsSync(shellDistEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') assert.fail('build-ui required');
    t.skip('unbuilt checkout');
    return;
  }
  const { createWorkbench } = await import(pathToFileURL(shellDistEntry).href);
  const env = installMinimalDom();
  try {
    const container = env.doc.createElement('div');
    env.doc.body.appendChild(container);
    const wb = createWorkbench(container);
    const route = parseRoute('#/fingpt?view=ask');
    const catalog = sampleCatalog();
    const state = {
      route,
      detail: null,
      draft: '',
      selectedHarnessId: 'builtin-codex',
      selectedHarnessModel: 'gpt-5.4',
      terminalEngine: 'external_harness',
      researchMode: 'agent',
      sourceScope: ['datahub'],
      toolIds: [],
      methodIds: [],
      expectedFormats: null,
    };
    const terminal = terminalModel({
      api: {},
      controller: { state, cancel: async () => {} },
      catalog,
      safeLog: () => {},
      answerFeedback: new Map(),
    });
    terminal.skills = async () => [];
    terminal.openReferences = () => {};
    const fgProps = fingptWorkspaceModel({ state, route, detail: null, catalog, terminal, onModelChange: () => {} });
    const basePaint = {
      className: 'app-shell',
      topbar: topbarModel({ route }),
      rail: primaryRailModel({ route }),
      sidebar: null,
      page: '',
      context: null,
      overlays: '',
      preserveFinGPT: false,
      appearance: null,
      fingpt: fgProps,
    };

    wb.paint(basePaint);
    await flush();
    const terminalBefore = container.querySelector('.fg-terminal');
    const topToolsBefore = container.querySelector('.fg-top-tools');
    assert.ok(terminalBefore, 'FinGPT terminal must mount before opening Settings');
    assert.ok(topToolsBefore, '.fg-top-tools must mount before opening Settings');

    // Open Settings modal overlay over FinGPT
    const settingsRoute = parseRoute('#/settings/agents');
    wb.paint({
      ...basePaint,
      className: 'app-shell wide-page',
      topbar: topbarModel({ route: settingsRoute }),
      rail: primaryRailModel({ route: settingsRoute }),
      fingpt: null,
      settings: {
        section: 'general',
        sections: [{ id: 'general', label: '通用', description: '', href: '#/settings/general', icon: 'settings' }],
        appearanceFields: [],
      },
    });
    await flush();
    assert.equal(
      container.querySelector('.fg-terminal'),
      terminalBefore,
      'FinGPT terminal DOM node must NOT unmount/remount when Settings opens',
    );
    assert.ok(
      container.querySelector('.fg-top-tools'),
      '.fg-top-tools must stay mounted behind Settings so .fg-main padding-top never jumps',
    );
    assert.ok(
      container.querySelector('.rwb-settings-modal-host'),
      'Settings modal must mount inside zero-flow .rwb-settings-modal-host',
    );

    // Close Settings modal overlay back to FinGPT
    wb.paint(basePaint);
    await flush();
    assert.equal(
      container.querySelector('.fg-terminal'),
      terminalBefore,
      'FinGPT terminal DOM node must NOT unmount/remount when Settings closes',
    );
    assert.equal(container.querySelector('.rwb-settings-modal-host'), null);
  } finally {
    env.cleanup();
  }
});

async function flush() {
  await new Promise((r) => setTimeout(r, 80));
}

function installMinimalDom() {
  const listenersSymbol = Symbol('listeners');

  function matchSimpleSelector(el, selector) {
    if (!el || el.nodeType !== 1) return false;
    const sel = selector.trim();
    if (!sel || sel === '*') return true;
    const parts = sel.match(/(\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|:[a-zA-Z0-9_-]+(?:\([^)]*\))?|[a-zA-Z0-9_-]+)/g);
    if (!parts) return false;
    for (const part of parts) {
      if (part.startsWith('#')) {
        if (el.getAttribute('id') !== part.slice(1)) return false;
      } else if (part.startsWith('.')) {
        if (!(el.getAttribute('class') || '').split(/\s+/).includes(part.slice(1))) return false;
      } else if (part.startsWith('[')) {
        const inner = part.slice(1, -1);
        const eq = inner.indexOf('=');
        if (eq === -1) {
          if (!el.hasAttribute(inner)) return false;
        } else {
          const attrName = inner.slice(0, eq).trim();
          const expected = inner.slice(eq + 1).trim().replace(/^['"]|['"]$/g, '');
          if (el.getAttribute(attrName) !== expected) return false;
        }
      } else if (el.tagName.toLowerCase() !== part.toLowerCase()) {
        return false;
      }
    }
    return true;
  }

  function matchSelector(el, selectorGroup) {
    return selectorGroup.split(',').map((s) => s.trim()).some((sel) => {
      const tokens = sel.split(/\s+/).filter(Boolean);
      if (tokens.length === 1) return matchSimpleSelector(el, tokens[0]);
      if (!matchSimpleSelector(el, tokens.at(-1))) return false;
      let cur = el;
      for (let i = tokens.length - 2; i >= 0; i -= 1) {
        let p = cur.parentNode;
        while (p && !matchSimpleSelector(p, tokens[i])) p = p.parentNode;
        if (!p) return false;
        cur = p;
      }
      return true;
    });
  }

  class DomEvent {
    constructor(type, init = {}) {
      this.type = type;
      this.bubbles = Boolean(init.bubbles);
      this.cancelable = Boolean(init.cancelable);
      this.defaultPrevented = false;
      this.target = null;
      this.currentTarget = null;
    }
    preventDefault() { if (this.cancelable) this.defaultPrevented = true; }
    stopPropagation() { this._stopped = true; }
  }

  class Node {
    constructor(nodeType, doc) {
      this.nodeType = nodeType;
      this.ownerDocument = doc;
      this.parentNode = null;
      this.childNodes = [];
      this[listenersSymbol] = new Map();
    }
    get firstChild() { return this.childNodes[0] || null; }
    get lastChild() { return this.childNodes.at(-1) || null; }
    get nextSibling() {
      if (!this.parentNode) return null;
      const i = this.parentNode.childNodes.indexOf(this);
      return i >= 0 ? this.parentNode.childNodes[i + 1] || null : null;
    }
    appendChild(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      this.childNodes.push(child);
      return child;
    }
    insertBefore(child, ref) {
      if (!ref) return this.appendChild(child);
      if (child.parentNode) child.parentNode.removeChild(child);
      const idx = this.childNodes.indexOf(ref);
      child.parentNode = this;
      this.childNodes.splice(idx < 0 ? this.childNodes.length : idx, 0, child);
      return child;
    }
    removeChild(child) {
      const idx = this.childNodes.indexOf(child);
      if (idx >= 0) this.childNodes.splice(idx, 1);
      child.parentNode = null;
      return child;
    }
    contains(other) {
      let cur = other;
      while (cur) { if (cur === this) return true; cur = cur.parentNode; }
      return false;
    }
    addEventListener(type, fn) {
      if (!this[listenersSymbol].has(type)) this[listenersSymbol].set(type, new Set());
      this[listenersSymbol].get(type).add(fn);
    }
    removeEventListener(type, fn) { this[listenersSymbol].get(type)?.delete(fn); }
    dispatchEvent(event) {
      event.target = event.target || this;
      let cur = this;
      while (cur) {
        event.currentTarget = cur;
        for (const fn of [...(cur[listenersSymbol].get(event.type) || [])]) fn.call(cur, event);
        if (!event.bubbles || event._stopped) break;
        cur = cur.parentNode;
      }
      return !event.defaultPrevented;
    }
  }

  class TextNode extends Node {
    constructor(text, doc) { super(3, doc); this.nodeValue = String(text); }
    get textContent() { return this.nodeValue; }
    set textContent(v) { this.nodeValue = String(v); }
  }

  class CommentNode extends Node {
    constructor(text, doc) { super(8, doc); this.nodeValue = String(text); }
  }

  class Element extends Node {
    constructor(tagName, doc, ns = 'http://www.w3.org/1999/xhtml') {
      super(1, doc);
      this.tagName = ns === 'http://www.w3.org/1999/xhtml' ? tagName.toUpperCase() : tagName;
      this.nodeName = this.tagName;
      this.namespaceURI = ns;
      this._attrs = new Map();
      this.style = {
        setProperty: (k, v) => { this.style[k] = v; },
        removeProperty: (k) => { delete this.style[k]; },
      };
      this.dataset = {};
      this._value = '';
      this.checked = false;
      this.disabled = false;
    }
    get id() { return this.getAttribute('id') || ''; }
    set id(v) { this.setAttribute('id', v); }
    get className() { return this.getAttribute('class') || ''; }
    set className(v) { this.setAttribute('class', v); }
    get value() { return this._value; }
    set value(v) { this._value = v == null ? '' : String(v); }
    get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
    get options() { return this.querySelectorAll('option'); }
    setAttribute(name, val) {
      const k = String(name);
      const s = String(val);
      this._attrs.set(k, s);
      if (k === 'disabled') this.disabled = true;
      if (k === 'value') this._value = s;
      if (k.startsWith('data-')) {
        const prop = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        this.dataset[prop] = s;
      }
    }
    getAttribute(name) { return this._attrs.has(name) ? this._attrs.get(name) : null; }
    hasAttribute(name) { return this._attrs.has(name); }
    removeAttribute(name) {
      this._attrs.delete(name);
      if (name === 'disabled') this.disabled = false;
    }
    get textContent() {
      return this.childNodes.map((c) => (c.nodeType === 3 ? c.nodeValue : c.nodeType === 1 ? c.textContent : '')).join('');
    }
    set textContent(v) {
      this.childNodes = [];
      if (v !== '' && v != null) this.appendChild(new TextNode(v, this.ownerDocument));
    }
    get innerHTML() { return this.textContent; }
    set innerHTML(v) { this.textContent = v; }
    getBoundingClientRect() { return { left: 0, right: 0, top: 0, bottom: 0, width: 0, height: 0 }; }
    focus() { this.ownerDocument.activeElement = this; }
    blur() {}
    scrollIntoView() {}
    showModal() { this.open = true; this.setAttribute('open', ''); }
    close() { this.open = false; this.removeAttribute('open'); }
    click() { this.dispatchEvent(new DomEvent('click', { bubbles: true, cancelable: true })); }
    closest(sel) {
      let cur = this;
      while (cur && cur.nodeType === 1) { if (matchSelector(cur, sel)) return cur; cur = cur.parentNode; }
      return null;
    }
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of n.childNodes) {
          if (c.nodeType === 1) { if (matchSelector(c, sel)) out.push(c); walk(c); }
        }
      };
      walk(this);
      return out;
    }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  }

  class Document extends Node {
    constructor() {
      super(9, null);
      this.ownerDocument = this;
      this.documentElement = new Element('html', this);
      this.head = new Element('head', this);
      this.body = new Element('body', this);
      this.documentElement.appendChild(this.head);
      this.documentElement.appendChild(this.body);
      this.activeElement = this.body;
      this.defaultView = null;
    }
    createElement(tag) { return new Element(tag, this); }
    createElementNS(ns, tag) { return new Element(tag, this, ns); }
    createTextNode(t) { return new TextNode(t, this); }
    createComment(t) { return new CommentNode(t, this); }
    getElementById(id) { return this.documentElement.querySelector(`#${id}`); }
    querySelector(sel) { return this.documentElement.querySelector(sel); }
    querySelectorAll(sel) { return this.documentElement.querySelectorAll(sel); }
  }

  const doc = new Document();
  class HTMLIFrameElement extends Element {}
  class HTMLInputElement extends Element {}
  class HTMLTextAreaElement extends Element {}
  class HTMLSelectElement extends Element {}
  class HTMLDialogElement extends Element {}
  class SVGElement extends Element {}
  const win = {
    document: doc,
    location: { hash: '#/fingpt?view=ask', search: '', origin: 'http://127.0.0.1:18088' },
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    addEventListener() {},
    removeEventListener() {},
    dispatchEvent() { return true; },
    requestAnimationFrame: (fn) => setTimeout(fn, 0),
    cancelAnimationFrame: (id) => clearTimeout(id),
    setTimeout,
    clearTimeout,
    HTMLElement: Element,
    Element,
    Node,
    HTMLIFrameElement,
    HTMLInputElement,
    HTMLTextAreaElement,
    HTMLSelectElement,
    HTMLDialogElement,
    SVGElement,
    Event: DomEvent,
    CustomEvent: DomEvent,
    navigator: { clipboard: { writeText: async () => {} } },
  };
  doc.defaultView = win;

  const saved = {
    window: globalThis.window,
    document: globalThis.document,
    HTMLElement: globalThis.HTMLElement,
    Element: globalThis.Element,
    Node: globalThis.Node,
    HTMLIFrameElement: globalThis.HTMLIFrameElement,
    HTMLInputElement: globalThis.HTMLInputElement,
    HTMLTextAreaElement: globalThis.HTMLTextAreaElement,
    HTMLSelectElement: globalThis.HTMLSelectElement,
    HTMLDialogElement: globalThis.HTMLDialogElement,
    SVGElement: globalThis.SVGElement,
    matchMedia: globalThis.matchMedia,
    requestAnimationFrame: globalThis.requestAnimationFrame,
    cancelAnimationFrame: globalThis.cancelAnimationFrame,
    CustomEvent: globalThis.CustomEvent,
  };
  Object.assign(globalThis, {
    window: win,
    document: doc,
    HTMLElement: Element,
    Element,
    Node,
    HTMLIFrameElement,
    HTMLInputElement,
    HTMLTextAreaElement,
    HTMLSelectElement,
    HTMLDialogElement,
    SVGElement,
    matchMedia: win.matchMedia,
    requestAnimationFrame: win.requestAnimationFrame,
    cancelAnimationFrame: win.cancelAnimationFrame,
    CustomEvent: DomEvent,
  });

  return {
    doc,
    win,
    Event: DomEvent,
    cleanup() {
      for (const [k, v] of Object.entries(saved)) {
        if (v === undefined) delete globalThis[k];
        else globalThis[k] = v;
      }
    },
  };
}
