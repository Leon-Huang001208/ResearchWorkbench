import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { accessSync, constants } from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { createAPI, createController } from '../../app/research_web/ui/core.mjs';
import * as composer from '../../app/research_web/ui/composer.mjs';
import * as shell from '../../app/research_web/ui/shell.mjs';

const root = new URL('../../app/research_web/ui/', import.meta.url);
const projectRoot = fileURLToPath(new URL('../../', import.meta.url));
const projectOwnerRoot = (() => {
  try {
    const commonDirectory = execFileSync('git', ['rev-parse', '--git-common-dir'], { cwd: projectRoot, encoding: 'utf8' }).trim();
    return path.dirname(path.resolve(projectRoot, commonDirectory));
  } catch {
    return projectRoot;
  }
})();
const cap = (extra = {}) => ({ id: 'my-skill', kind: 'skill', name: '我的研究', description: '真实资料', category: '资料研究', status: 'enabled', enabled: true, version: 2, builtin: false, metadata: { default_formats: ['md'], inputs: [{ name: 'file', label: '资料', type: 'file', required: true }], scenarios: ['研究'], required_tools: [], dependencies: [] }, ...extra });
const load = (name) => import(new URL(name, root));
const session = () => ({ id: 's1', mode: 'fingpt', status: 'idle', messages: [] });

function deferredResponse() {
  let resolve;
  let reject;
  const promise = new Promise((done, fail) => { resolve = done; reject = fail; });
  return {
    promise,
    resolveJSON: (body, init) => resolve(new Response(JSON.stringify(body), init)),
    reject,
  };
}

function projectPython({ callerCwd = process.cwd(), environment = process.env } = {}) {
  const executable = process.platform === 'win32' ? path.join('Scripts', 'python.exe') : path.join('bin', 'python');
  const override = environment.RWB_TEST_PYTHON;
  if (override) {
    const resolved = path.resolve(callerCwd, override);
    try { accessSync(resolved, constants.X_OK); return resolved; }
    catch { throw new Error(`RWB_TEST_PYTHON is not an executable file: ${resolved}`); }
  }
  const candidates = [
    path.join(projectRoot, '.venv', executable),
    projectOwnerRoot !== projectRoot
      ? path.join(projectOwnerRoot, '.venv', executable)
      : null,
    environment.VIRTUAL_ENV ? path.join(environment.VIRTUAL_ENV, executable) : null,
  ].filter(Boolean);
  for (const candidate of [...new Set(candidates)]) {
    try { accessSync(candidate, constants.X_OK); return candidate; }
    catch { /* Try the next explicit project environment. */ }
  }
  throw new Error(`No project Python found. Set RWB_TEST_PYTHON to an executable interpreter. Checked: ${candidates.join(', ')}`);
}

function productCapabilityFixture() {
  const marker = '__RWB_CAPABILITY_CATALOG__';
  const script = [
    'import json, tempfile',
    'from pathlib import Path',
    'from app.research_web.capabilities.catalog import CapabilityCatalog',
    'from app.research_web.capabilities.institute import ATOMIC_INSTITUTE_SLUGS',
    'from app.research_web.capabilities.seeds import RECEIPT_GATED_SKILLS, SKILL_SPECS',
    'from app.research_web.capabilities.pack_resources import PACK_NAMES',
    'from app.research_web.capabilities.scenario_method_packages import METHODS, METHOD_VERSION',
    'with tempfile.TemporaryDirectory(prefix="rwb-ui-capabilities-") as directory:',
    '    catalog = CapabilityCatalog(Path(directory))',
    '    payload = {"items": catalog.list(kind="skill")["items"], "expected_skill_count": len(SKILL_SPECS) + len(PACK_NAMES) + len(METHODS), "baseline_skill_ids": sorted([row["slug"] for row in SKILL_SPECS] + ["research-pack-" + key for key in PACK_NAMES]), "atomic_institute_ids": sorted(ATOMIC_INSTITUTE_SLUGS), "owned_method_ids": sorted(METHODS), "owned_method_version": METHOD_VERSION, "receipt_gated": sorted(RECEIPT_GATED_SKILLS)}',
    `    print(${JSON.stringify(marker)} + json.dumps(payload, ensure_ascii=False))`,
  ].join('\n');
  const result = spawnSync(projectPython(), ['-c', script], {
    cwd: projectRoot,
    encoding: 'utf8',
    env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' },
  });
  if (result.error || result.status !== 0) {
    throw new Error(`Product CapabilityCatalog failed (status ${result.status ?? 'spawn-error'}): ${result.error?.message || result.stderr || result.stdout}`);
  }
  const payload = result.stdout.split(/\r?\n/).find(line => line.startsWith(marker));
  if (!payload) throw new Error(`Product CapabilityCatalog returned no marked JSON payload. stdout: ${result.stdout}`);
  return JSON.parse(payload.slice(marker.length));
}

function productBuiltinResearchSkills() {
  return productCapabilityFixture().items;
}

function appRoot(handlers) {
  const appShell = { inert: false };
  return { innerHTML: '', appShell, addEventListener: (name, handler) => handlers.set(name, handler), querySelectorAll: () => [], querySelector: selector => selector === '.app-shell' ? appShell : null };
}

const appClickTarget = dataset => {
  const button = { dataset, disabled: false, closest: () => null };
  return { closest: selector => selector === '[data-scenario-open], [data-workbench-handoff]' ? null : button };
};

test('relative Python override resolves once against the caller cwd and runs from the worktree', () => {
  const availablePython = projectPython();
  const callerCwd = path.dirname(availablePython);
  const relativeOverride = path.relative(callerCwd, availablePython);
  const resolved = projectPython({
    callerCwd,
    environment: { ...process.env, RWB_TEST_PYTHON: relativeOverride },
  });
  assert.equal(resolved, path.resolve(callerCwd, relativeOverride));
  assert.equal(resolved, availablePython);
  assert.equal(path.isAbsolute(resolved), true);
  assert.throws(() => projectPython({ callerCwd, environment: { RWB_TEST_PYTHON: 'missing-python' } }), /not an executable file/);
  const probe = spawnSync(resolved, ['-c', 'print("rwb-relative-python-ok")'], {
    cwd: projectRoot,
    encoding: 'utf8',
  });
  assert.equal(probe.error, undefined);
  assert.equal(probe.status, 0, probe.stderr);
  assert.equal(probe.stdout.trim(), 'rwb-relative-python-ok');
});

test('one catalog filters kind, source, category and Chinese search, including disabled entries for inspection', async () => {
  const { filterCapabilities, renderCapabilityCatalog } = await load('capabilities.mjs');
  const items = [cap(), cap({ id: 'builtin', builtin: true }), cap({ id: 'off', status: 'disabled', enabled: false }), cap({ id: 'wf', kind: 'workflow' })];
  assert.deepEqual(filterCapabilities(items, { kind: 'skill', source: 'mine', category: '资料研究', query: '真实' }).map(x => x.id), ['my-skill', 'off', 'wf']);
  assert.match(renderCapabilityCatalog({ items, kind: 'skill', query: '不存在' }), /没有匹配/);
  assert.match(renderCapabilityCatalog({ items, kind: 'skill' }), /已停用/);
  assert.match(renderCapabilityCatalog({ items: [], error: '读取失败' }), /读取失败/);
});

test('capability workspace preserves legacy links and normalizes legacy links to three primary kinds', async () => {
  const { parseRoute } = await load('core.mjs');
  const { capabilityWorkspaceHash, capabilityWorkspaceKindKey } = await load('capability-workspace.mjs');
  assert.deepEqual(parseRoute('#/skills'), { page: 'skills', sessionId: null, capabilityView: 'library', capabilityKind: 'skill' });
  assert.deepEqual(parseRoute('#/skills?kind=tool'), { page: 'skills', sessionId: null, capabilityView: 'library', capabilityKind: 'connector', capabilityContext: 'tool' });
  assert.deepEqual(parseRoute('#/skills?view=mine&kind=workflow'), { page: 'skills', sessionId: null, capabilityView: 'mine', capabilityKind: 'skill', capabilityContext: 'workflow' });
  assert.deepEqual(parseRoute('#/skills?view=plans'), { page: 'skills', sessionId: null, capabilityView: 'plans', capabilityKind: 'skill', capabilityContext: 'workflow' });
  assert.deepEqual(parseRoute('#/skills?view=connections'), { page: 'skills', sessionId: null, capabilityView: 'connections', capabilityKind: 'connector', capabilityContext: 'tool' });
  assert.deepEqual(parseRoute('#/skills?kind=data&view=connections'), { page: 'skills', sessionId: null, capabilityView: 'connections', capabilityKind: 'connector', capabilityContext: 'data' });
  assert.deepEqual(parseRoute('#/skills?kind=tool&view=market'), { page: 'skills', sessionId: null, capabilityView: 'market', capabilityKind: 'connector', capabilityContext: 'tool' });
  assert.deepEqual(parseRoute('#/skills?kind=skill&view=market'), { page: 'skills', sessionId: null, capabilityView: 'library', capabilityKind: 'skill' });
  assert.deepEqual(parseRoute('#/skills?kind=tool&view=mine'), { page: 'skills', sessionId: null, capabilityView: 'library', capabilityKind: 'connector', capabilityContext: 'tool' });
  assert.deepEqual(parseRoute('#/skills?view=unknown'), { page: 'skills', sessionId: null, capabilityView: 'library', capabilityKind: 'skill' });
  assert.equal(capabilityWorkspaceHash('tool', 'connections'), '#/skills?kind=tool&view=connections');
  assert.equal(capabilityWorkspaceHash('tool', 'market'), '#/skills?kind=tool&view=market');
  assert.equal(capabilityWorkspaceHash('data'), '#/skills?kind=data');
  assert.deepEqual(capabilityWorkspaceKindKey('ArrowRight', 'skill'), { handled: true, kind: 'connector' });
  assert.deepEqual(capabilityWorkspaceKindKey('ArrowLeft', 'skill'), { handled: true, kind: 'plugin' });
  assert.deepEqual(capabilityWorkspaceKindKey('End', 'skill'), { handled: true, kind: 'plugin' });
  assert.deepEqual(capabilityWorkspaceKindKey('Enter', 'tool'), { handled: false });
});

test('unified skill panels and connector services keep tools contextual', async () => {
  const { collectCapabilityWorkspaceEntries, filterCapabilityWorkspaceEntries, renderCapabilityWorkspace } = await load('capability-workspace.mjs');
  const capabilities = [cap(), cap({ id: 'flow', kind: 'workflow', name: '我的流程', status: 'disabled', enabled: false })];
  const tools = [{ id: 'read_data', name: '读数据', selectable: true }];
  const dataCatalog = { summary: {}, sources: [{ id: 'source-one', name: '真实来源', readiness: {} }], capabilities: [] };
  const entries = collectCapabilityWorkspaceEntries({ capabilities, tools, dataCatalog });
  assert.deepEqual(filterCapabilityWorkspaceEntries(entries, { view: 'mine', kind: 'skill' }).map(item => item.id), ['my-skill', 'flow']);
  const html = renderCapabilityWorkspace({ capabilities, tools, dataCatalog });
  assert.match(html, /我的研究/); assert.match(html, /我的流程/); assert.doesNotMatch(html, /读数据|真实来源/);
  const connectors = renderCapabilityWorkspace({ capabilities, tools, dataCatalog, kind: 'connector' });
  assert.match(connectors, /真实来源/); assert.doesNotMatch(connectors, /读数据|我的研究/);
  assert.match(renderCapabilityWorkspace({ tools, kind: 'tool' }), /data-tool-detail="read_data"/);
  for (const label of ['技能', '连接器', '插件']) assert.ok(html.includes(`>${label}</a>`));
});

test('classified investor skills use live readiness for filtering and selection', async () => {
  const { renderCapabilityWorkspace, renderCapabilityPreviewDialog } = await load('capability-workspace.mjs');
  const ready = cap({ id: 'warren-buffett-perspective', name: 'Warren Buffett', category: '投资大师 · 国外',
    builtin: true, readiness: { admitted: true, status: 'available' } });
  const blocked = cap({ id: 'zhou-jintao-perspective', category: '投资大师 · 国内', builtin: true,
    readiness: { admitted: false, status: 'unverified', missing: [{ code: 'model_tool_capability_unverified' }] } });
  const scoped = cap({ id: 'research-pack-example', category: '研究组合包', builtin: true,
    readiness: { admitted: true, status: 'available' } });
  const capabilities = [ready, blocked, scoped];
  const all = renderCapabilityWorkspace({ capabilities });
  assert.match(all, /<option value="投资大师 · 国内"/);
  assert.match(all, /<option value="投资大师 · 国外"/);
  assert.match(all, /data-use-skill="zhou-jintao-perspective" disabled/);
  assert.match(all, /场景专用/);
  const available = renderCapabilityWorkspace({ capabilities, status: 'available', category: '投资大师 · 国外' });
  assert.match(available, /data-use-skill="warren-buffett-perspective"/);
  assert.doesNotMatch(available, /data-use-skill="(?:zhou-jintao-perspective|research-pack-example)"/);
  assert.match(renderCapabilityPreviewDialog({ detail: blocked }), /当前模型的工具能力待验证/);
});

test('Workflow plans show version-locked automations, runs, and isolated legacy schedules', async () => {
  const { renderCapabilityWorkspace } = await load('capability-workspace.mjs');
  const html = renderCapabilityWorkspace({
    kind: 'workflow', view: 'plans',
    capabilities: [cap({ id: 'flow', kind: 'workflow', name: '公司流程' })],
    automations: [{ id: 'auto-1', name: '晨报', enabled: true, next_run_at: '2026-09-12T01:00:00Z', target: { kind: 'workflow', id: 'flow', version: 2 }, schedule: { kind: 'daily', timezone: 'Asia/Shanghai' }, output_formats: ['md'], last_run_id: 'run-1' }],
    automationRuns: [{ id: 'run-1', automation_id: 'auto-1', research_status: 'failed', delivery_status: 'not_requested' }],
    reportWorkflows: [{ id: 'legacy', name: '旧周报', current_version: 3, next_run_at: '2026-09-13T01:00:00Z', latest_run: { status: 'completed' }, delivery_formats: ['docx'] }],
  });
  assert.match(html, /通用 Automation/);
  assert.match(html, /晨报/);
  assert.match(html, /data-run-automation="auto-1"/);
  assert.match(html, /data-disable-automation="auto-1"/);
  assert.match(html, /旧报告日程/);
  assert.match(html, /最近运行记录/);
  assert.match(html, /run-1/);
  assert.match(html, /data-retry-automation-run="run-1"/);
  assert.match(html, /data-migrate-report-schedule="legacy"/);
  assert.doesNotMatch(html, /读数据|真实行情/);
});

test('capability quicklook is an accessible dialog with truthful disabled reasons and draft-only use', async () => {
  const { renderCapabilityPreviewDialog } = await load('capability-workspace.mjs');
  const available = renderCapabilityPreviewDialog({ detail: { ...cap(), draft: {} } });
  assert.match(available, /role="dialog"/); assert.match(available, /aria-modal="true"/);
  assert.match(available, /data-use-skill="my-skill"/); assert.match(available, /立即使用/);
  assert.match(available, /data-cap-manage="my-skill"/); assert.match(available, /data-cap-close/);
  const blocked = renderCapabilityPreviewDialog({ detail: { ...cap({ enabled: false, status: 'blocked_dependencies', metadata: { ...cap().metadata, dependencies: ['missing-lib'] } }), draft: {} } });
  assert.match(blocked, /依赖不足/); assert.match(blocked, /missing-lib/); assert.match(blocked, /立即使用<\/button>/);
  assert.match(blocked, /data-use-skill="my-skill" disabled/);
  assert.doesNotMatch(renderCapabilityPreviewDialog({ tool: { id: 'x', name: '<img>', description: '<script>', selectable: false } }), /<img>|<script>/);
});

test('capability center renders every built-in Skill and disables receipt-gated calculators', async () => {
  const { filterCapabilities, renderCapabilityCatalog, renderCapabilityDetail } = await load('capabilities.mjs');
  const fixture = productCapabilityFixture();
  const builtinResearchSkills = fixture.items;
  const ownedIDs=['owned-company-evidence','owned-news-evidence','owned-research-prep'];
  assert.equal(fixture.expected_skill_count,48);
  assert.equal(fixture.baseline_skill_ids.length,45);
  assert.deepEqual(fixture.owned_method_ids,ownedIDs);
  assert.equal(fixture.owned_method_version,'1.0.0');
  const investors = builtinResearchSkills.filter(item => item.category.startsWith('投资大师 · '));
  assert.equal(investors.filter(item => item.category === '投资大师 · 国内').length, 9);
  assert.equal(investors.filter(item => item.category === '投资大师 · 国外').length, 24);
  const marketAnalysisIDs = [
    'behavioral-finance-analysis',
    'cross-market-comparison',
    'crowd-psychology-analysis',
    'expectation-gap-analysis',
    'flows-positioning-analysis',
    'market-game-theory',
    'market-microstructure-analysis',
    'multifactor-rotation-framework',
    'political-policy-analysis',
    'stock-resonance-analysis',
  ];
  const empiricalInstituteIDs = [
    'chief-orchestrator-three-horizon-verdict',
    'cycle-ai-semiconductor-optical',
    'cycle-energy-materials-lithium',
    'cycle-gold-precious-metals',
    'cycle-hog-agriculture',
    'flow-hot-money-and-metaphysics',
    'fundamental-valuation-pe-pb-roe-dividend',
    'indicator-bollinger-bands',
    'indicator-chip-distribution',
    'indicator-kdj-rsi-bias',
    'indicator-ma-ribbon-obv',
    'indicator-macd',
    'industry-cycle-lead-lag',
    'l1-l3-asset-allocation-and-fan-shield',
    'macro-bubbles-crises-liquidity',
    'pattern-long-flat-and-breakout-library',
    'sector-divergence-recovery',
  ];
  const atomicInstituteIDs = fixture.atomic_institute_ids || [];
  assert.equal(atomicInstituteIDs.length, 57);
  const coreIDs = builtinResearchSkills
    .filter(item => !investors.includes(item) && !ownedIDs.includes(item.id))
    .map(item => item.id)
    .sort();
  assert.deepEqual(
    coreIDs,
    [...fixture.baseline_skill_ids, ...marketAnalysisIDs, ...empiricalInstituteIDs, ...atomicInstituteIDs].sort(),
  );
  assert.equal(
    builtinResearchSkills.length,
    fixture.expected_skill_count +
      investors.length +
      marketAnalysisIDs.length +
      empiricalInstituteIDs.length +
      atomicInstituteIDs.length,
  );
  assert.equal(new Set(builtinResearchSkills.map(item => item.id)).size, builtinResearchSkills.length);
  assert.equal(builtinResearchSkills.every(item => item.kind === 'skill' && item.builtin), true);
  const receiptGated = new Set(fixture.receipt_gated);
  assert.equal(receiptGated.size, 9);
  assert.deepEqual(builtinResearchSkills.filter(item => !item.enabled).map(item => item.id).sort(), [...receiptGated].sort());

  const catalog = renderCapabilityCatalog({ items: builtinResearchSkills, kind: 'skill' });
  const selectableIDs = [...catalog.matchAll(/data-use-skill="([^"]+)"/g)].map(match => match[1]);
  assert.deepEqual(selectableIDs, builtinResearchSkills.map(item => item.id));
  for (const id of receiptGated) assert.match(catalog, new RegExp(`data-use-skill="${id}"[^>]*disabled`));
  for(const id of ownedIDs){
    const item=builtinResearchSkills.find(item=>item.id===id);
    assert.equal(item.version,1);assert.equal(item.enabled,true);assert.equal(item.status,'enabled');
    const button=catalog.match(new RegExp(`<button[^>]*data-use-skill="${id}"[^>]*>`))?.[0];
    assert.ok(button);assert.match(button,/\bdisabled\b/);
    const detail=renderCapabilityDetail(item);assert.match(detail,/v1/);assert.match(detail,new RegExp(`data-use-skill="${id}"`));
  }
  for (const item of builtinResearchSkills) {
    assert.ok(catalog.includes(item.name));
    assert.ok(catalog.includes(`<option value="${item.category}"`));
  }

  for (const category of new Set(builtinResearchSkills.map(item => item.category))) {
    const expected = builtinResearchSkills.filter(item => item.category === category).map(item => item.id);
    assert.deepEqual(filterCapabilities(builtinResearchSkills, { kind: 'skill', category }).map(item => item.id), expected);
  }

  const chineseItem = builtinResearchSkills.find(item => /[\u3400-\u9fff]/u.test(item.name));
  assert.ok(chineseItem, 'real catalog must contain a Chinese Skill name');
  const chineseQuery = chineseItem.name.match(/[\u3400-\u9fff]{2,}/u)[0].slice(0, 2);
  assert.ok(filterCapabilities(builtinResearchSkills, { kind: 'skill', query: chineseQuery }).some(item => item.id === chineseItem.id));

  const technicalItem = builtinResearchSkills.find(item => item.id.includes('-'));
  assert.ok(technicalItem, 'real catalog must contain a technical Skill ID');
  assert.deepEqual(filterCapabilities(builtinResearchSkills, { kind: 'skill', query: technicalItem.id }).map(item => item.id), [technicalItem.id]);

  const detail = renderCapabilityDetail(builtinResearchSkills.find(item => item.id === 'sell-side-report-reader'));
  assert.match(detail, /研报增量分析/);
  assert.match(detail, /data-tool-detail="research_run_script"/);
  assert.match(detail, /data-tool-detail="web_search"/);
  assert.match(detail, /无需文件/);
  assert.match(detail, /data-use-skill="sell-side-report-reader"/);
  assert.doesNotMatch(catalog, /zhengyan-research-router/);
});

test('capability kind tabs implement roving keyboard tabs and owned panels', async () => {
  const { capabilityTabKey, renderCapabilityCatalog } = await load('capabilities.mjs');
  assert.deepEqual(capabilityTabKey('ArrowRight', 'skill'), { handled: true, kind: 'connector' });
  assert.deepEqual(capabilityTabKey('ArrowLeft', 'skill'), { handled: true, kind: 'plugin' });
  assert.deepEqual(capabilityTabKey('Home', 'workflow'), { handled: true, kind: 'skill' });
  assert.deepEqual(capabilityTabKey('End', 'tool'), { handled: true, kind: 'plugin' });
  assert.deepEqual(capabilityTabKey('Enter', 'tool'), { handled: false });
  const html = renderCapabilityCatalog({ items: [cap()], kind: 'skill' });
  assert.match(html, /id="capability-tab-skill"[^>]*tabindex="0"[^>]*aria-controls="capability-panel-skill"/);
  assert.match(html, /id="capability-tab-connector"[^>]*tabindex="-1"/);
  assert.match(html, /id="capability-panel-skill" role="tabpanel"[^>]*aria-labelledby="capability-tab-skill"/);
  const selectedTab = html.match(/<button[^>]*id="capability-tab-skill"[^>]*>/)?.[0] || '';
  assert.match(selectedTab, /aria-selected="true"/);
  assert.match(selectedTab, /class="button"/);
  assert.doesNotMatch(selectedTab, /\bprimary\b/);
});

test('capability details escape hostile content and separate builtin read-only state from editable drafts', async () => {
  const { renderCapabilityDetail } = await load('capabilities.mjs');
  const html = renderCapabilityDetail(cap({ name: '<img src=x onerror=alert(1)>', builtin: true, draft: { instructions: '<script>bad</script>', files: [], steps: [] } }));
  assert.doesNotMatch(html, /<img|<script|data-cap-edit/);
  assert.match(html, /data-cap-copy/);
  assert.match(html, /资料.*file/s);
  assert.match(html, /my-skill/);
  assert.match(renderCapabilityDetail(cap({ status: 'disabled', enabled: false })), /data-use-skill="my-skill" disabled/);
});

test('tools are read-only declarations with selection only for selectable research tools', async () => {
  const { renderToolDetail } = await load('capabilities.mjs');
  const tool = { id: 'get_fund_detail', name: '基金数据 · get_fund_detail', selectable: true, parameters: { type: 'object' }, conditions: ['每次审批'], approval: 'native-per-call' };
  assert.match(renderToolDetail(tool), /data-use-tool="get_fund_detail"/);
  assert.match(renderToolDetail(tool), /每次审批/);
  assert.doesNotMatch(renderToolDetail({ ...tool, selectable: false }), /data-use-tool/);
  assert.doesNotMatch(renderToolDetail({ ...tool, id: 'get_fund_detail', selectable: false }), /data-use-tool/);
});

test('data catalog separates capabilities from sources and never turns registered code into availability', async () => {
  const { filterDataCatalog, renderDataCatalog, renderDataCapabilityDetail, renderDataSourceDetail } = await load('data-catalog.mjs');
  const { renderCapabilityWorkspace } = await load('capability-workspace.mjs');
  const readiness = { code_exists: true, integration_completed: false, configured: false, dependency_ready: false, allowed: false, callable: false, integration_state: 'disabled', health: 'untested' };
  const catalog = {
    summary: { capabilities: 2, sources: 2, callable_sources: 1, needs_configuration: 1, unavailable: 0 },
    capabilities: [
      { id: 'market_bars', name: '历史行情', category: '行情', description: '历史行情', tool_id: 'get_stock_kline', parameters: [], fields: ['date', 'close'], markets: ['A股'], source_count: 2, callable_source_count: 0 },
      { id: 'database_schema', name: '数据库目录', category: '数据源', description: '逐级读取数据库结构', tool_id: '', parameters: [], fields: ['database'], markets: ['用户数据库'], source_count: 1, callable_source_count: 1 },
    ],
    sources: [{ id: 'wind', name: 'Wind', family: 'formal', source_type: 'professional', description: '终端来源', auth_type: 'terminal', config_keys: [], dependencies: ['WindPy'], markets: ['A股'], fee: 'account', readiness }],
  };
  assert.deepEqual(filterDataCatalog(catalog, { view: 'capabilities', query: '行情' }).map(item => item.id), ['market_bars']);
  assert.deepEqual(filterDataCatalog(catalog, { view: 'sources', auth: 'terminal' }).map(item => item.id), ['wind']);
  const html = renderDataCatalog({ catalog });
  assert.match(html, /按数据能力/); assert.match(html, /按数据来源/); assert.match(html, /有代码.*不等于.*已适配/s);
  assert.doesNotMatch(renderDataCatalog({ catalog, showViewSwitch: false }), /data-view-switch/);
  assert.match(html, /data-cap-preview-trigger="data:market_bars"/);
  assert.match(html, /data-use-data-tool="get_stock_kline" disabled/);
  assert.doesNotMatch(html, /data-use-data-tool=""/);
  const detail = renderDataCapabilityDetail({ ...catalog.capabilities[0], bindings: [{ source: catalog.sources[0], priority: 1, datasets: ['daily'] }] });
  assert.match(detail, /目前没有.*不能运行/s);
  const schemaDetail = renderDataCapabilityDetail({ ...catalog.capabilities[1], bindings: [{ source: catalog.sources[0], priority: 1, datasets: ['databases'] }] });
  assert.doesNotMatch(schemaDetail, /<code><\/code>/);
  assert.doesNotMatch(schemaDetail, /data-use-data-tool/);
  const wsHtml = renderCapabilityWorkspace({ kind: 'data', dataCatalog: catalog });
  assert.doesNotMatch(wsHtml, /data-use-data-tool=""/);
  assert.match(renderDataSourceDetail({ ...catalog.sources[0], bindings: [] }), /代码存在.*DataHub 已适配.*配置齐备/s);
});

test('completed source probes refresh the open source detail without touching another detail', async () => {
  const { refreshProbedSourceDetail } = await load('capability-controller.mjs');
  const calls = [];
  const api = { dataSource: async id => { calls.push(id); return { id, readiness: { health: 'healthy' } }; } };
  assert.equal(await refreshProbedSourceDetail(api, { id: 'wind' }, 'cls'), null);
  assert.deepEqual(await refreshProbedSourceDetail(api, { id: 'cls' }, 'cls'), { id: 'cls', readiness: { health: 'healthy' } });
  assert.deepEqual(calls, ['cls']);
});

test('workflow steps are ordered templates, never completed activity evidence', async () => {
  const { renderWorkflowPlan } = await load('capabilities.mjs');
  const html = renderWorkflowPlan({ kind: 'workflow', id: 'wf', version: 3, steps: [{ title: '核对资料', instruction: '读取来源', skill_id: 'my-skill', tools: ['research_run_script'] }] });
  assert.match(html, /预设步骤.*不代表.*执行/s);
  assert.match(html, /核对资料/);
  assert.doesNotMatch(html, /已完成|completed|data-complete/);
});

test('package editor preserves complete file bytes, removes server issues, and reorders steps explicitly', async () => {
  const { editableDraft, moveStep, renderCapabilityEditor } = await load('capability-editor.mjs');
  const draft = { kind: 'workflow', metadata: cap().metadata, instructions: '', files: [{ path: 'x.png', base64: 'raw==', sha256: 'a', size: 4 }], steps: [{ title: '一' }, { title: '二' }], reviewed_scripts: ['hash'], import_issues: ['bad'] };
  const clean = editableDraft(draft);
  assert.deepEqual(clean.files, [{ path: 'x.png', base64: 'raw==' }]);
  assert.equal(clean.import_issues, undefined);
  assert.deepEqual(moveStep(clean.steps, 1, -1).map(x => x.title), ['二', '一']);
  assert.deepEqual(draft.steps.map(x => x.title), ['一', '二']);
  assert.match(renderCapabilityEditor({ draft: clean, items: [cap()], tools: [] }), /data-step-move/);
});

test('API uses real capability lifecycle, version and single-file import endpoints', async () => {
  const calls = [];
  const api = createAPI({ fetcher: async (url, options) => { calls.push([url, options]); return new Response('{}'); }, logger() {} });
  await api.capabilities(); await api.tools(); await api.capability('a/b');
  await api.saveCapability('a/b', { kind: 'skill' });
  await api.capabilityAction('a/b', 'rollback', { version: 1 });
  await api.capabilityVersion('a/b', 1);
  await api.importCapability(new File(['raw'], 'SKILL.md'));
  assert.deepEqual(calls.slice(0, 3).map(x => x[0]), ['/api/research/capabilities', '/api/research/tools', '/api/research/capabilities/a%2Fb']);
  assert.equal(calls[3][1].method, 'PATCH');
  assert.equal(calls[4][0], '/api/research/capabilities/a%2Fb/rollback');
  assert.equal(calls[6][1].body.get('file').name, 'SKILL.md');
});

test('selected capability version and tool intent survive drafts, send retries and explicit format precedence', async () => {
  const bodies = []; const keys = [];
  const controller = createController({ api: { detail: async () => session(), message: async (_id, body, key) => { bodies.push(body); keys.push(key); throw new Error('活动回合冲突'); } }, makeID: () => 'stable' });
  await controller.open({ page: 'fingpt', sessionId: 's1' });
  controller.setCapability(cap()); controller.setTools(['get_fund_detail']); controller.setDraft('问题'); controller.setFormats([]);
  await controller.open({ page: 'history', sessionId: null }); await controller.open({ page: 'fingpt', sessionId: 's1' });
  await controller.send(); await controller.send();
  assert.equal(bodies[0].capability_id, 'my-skill'); assert.equal(bodies[0].capability_version, 2);
  assert.deepEqual(bodies[0].tool_ids, ['get_fund_detail']); assert.deepEqual(bodies[0].expected_formats, []);
  assert.deepEqual(keys, ['stable', 'stable']); assert.equal(controller.state.draft, '问题');
  controller.setFormats(null); await controller.send(); assert.equal('expected_formats' in bodies[2], false);
});

test('creation session only adopts the returned draft and never sends a model request', async () => {
  let sends = 0; const navigations = [];
  const controller = createController({ api: { createCapabilitySession: async () => ({ ...session(), draft: '制作真实候选包' }), detail: async () => session(), message: async () => { sends++; } }, onNavigate: hash => navigations.push(hash) });
  await controller.createCapabilitySession('skill', '目标');
  await controller.open({ page: 'fingpt', sessionId: 's1' });
  assert.equal(controller.state.draft, '制作真实候选包'); assert.equal(sends, 0); assert.equal(navigations.length, 1);
});

test('slash keyboard selection consumes arrows, Enter and Escape without accidental submission', () => {
  assert.deepEqual(composer.slashKey('ArrowDown', 0, [cap()]), { handled: true, index: 0 });
  assert.deepEqual(composer.slashKey('Enter', 0, [cap()]), { handled: true, select: 'my-skill' });
  assert.deepEqual(composer.slashKey('Escape', 0, []), { handled: true, close: true });
  assert.deepEqual(composer.slashKey('Enter', 0, []), { handled: true });
});

test('shell has visible navigation, rail search and mobile close with no empty landing panel', () => {
  const rail = shell.renderPrimaryRail({ page: 'market' });
  assert.match(rail, /class="rail-label">市场/);
  assert.match(rail, /rail-mobile-close.*aria-label="关闭导航"/);
  assert.doesNotMatch(shell.renderTopbar({}), /data-toggle-search/);
  assert.match(rail, /data-toggle-search/);
  assert.match(shell.renderSidebar({ page: 'fingpt', collapsed: true, mobileOpen: true }), /sidebar-collapse.*aria-label="折叠 FinGPT 二级侧栏"/);
  assert.equal(shell.renderContextPanel({}), '');
});

test('composer defaults derive from selected catalog metadata, not parallel IDs', () => {
  const html = composer.renderComposer({ skills: [cap()], skillId: 'my-skill', capability: cap(), expectedFormats: null });
  assert.match(html, /自动 · MD/);
  assert.match(html, /v2/);
  assert.doesNotMatch(composer.renderComposer({ skills: [cap({ status: 'disabled', enabled: false })], slashOpen: true }), /data-skill-shortcut/);
});

test('invalid imports and missing dependencies remain inspectable without fake publication success', async () => {
  const { createCapabilityController } = await load('capability-controller.mjs');
  const events = []; const imported = cap({ status: 'invalid', enabled: false, version: 0, draft: { kind: 'skill', metadata: {}, instructions: 'raw', files: [], steps: [], reviewed_scripts: [] }, checks: { valid: false, status: 'blocked_dependencies', issues: [{ code: 'missing_dependency', message: '缺少库', path: 'scripts/run.py' }] } });
  const control = createCapabilityController({ api: { importCapability: async () => imported, capabilityAction: async () => { throw Object.assign(new Error('活动回合冲突'), { code: 'active_turn' }); } }, logger: event => events.push(event) });
  await control.import(new File(['raw'], 'SKILL.md'));
  assert.equal(control.state.detail.checks.valid, false); assert.match(control.state.success, /检查未通过/);
  await control.action('publish');
  assert.match(control.state.error, /active_turn.*活动回合冲突/); assert.equal(control.state.success, ''); assert.equal(control.state.detail, imported);
  assert.deepEqual(events, ['capability_operation_failed']);
});

test('saved drafts survive a fresh capability controller; failed writes preserve exact edited bytes', async () => {
  const { createCapabilityController } = await load('capability-controller.mjs');
  let saved = cap({ draft: { kind: 'skill', metadata: cap().metadata, instructions: '原稿', files: [{ path: 'x.md', content: '原字节' }], steps: [], reviewed_scripts: [] } });
  let fail = true;
  const api = { capability: async () => structuredClone(saved), saveCapability: async (_id, draft) => { if (fail) throw new Error('存储不可用'); saved = { ...saved, draft }; return structuredClone(saved); } };
  const control = createCapabilityController({ api, logger() {} }); await control.open('my-skill'); control.edit();
  control.state.editor.instructions = '用户编辑'; await control.save();
  assert.equal(control.state.editor.instructions, '用户编辑'); assert.equal(control.state.form, 'editor');
  fail = false; await control.save();
  const reloaded = createCapabilityController({ api }); await reloaded.open('my-skill');
  assert.equal(reloaded.state.detail.draft.instructions, '用户编辑'); assert.equal(reloaded.state.detail.draft.files[0].content, '原字节');
});

test('capability operation lock prevents duplicate publish; raw API errors never mark success', async () => {
  const { createCapabilityController } = await load('capability-controller.mjs');
  let resolve; let publishes = 0;
  const detail = cap({ draft: { files: [], metadata: {} } });
  const control = createCapabilityController({ api: { capability: async () => detail, capabilityAction: async () => { publishes++; return new Promise(done => { resolve = done; }); } } });
  await control.open('my-skill'); const first = control.action('publish'); await control.action('publish');
  assert.equal(publishes, 1); assert.equal(control.state.busy, true); resolve(detail); await first; assert.equal(control.state.busy, false);
});

test('only dedicated creation sessions expose actual output packages for review', async () => {
  const { creationArtifacts, renderCreationArtifacts } = await load('capabilities.mjs');
  const files = [{ id: 'out', kind: 'outputs', name: 'SKILL.md' }, { id: 'upload', kind: 'uploads', name: 'SKILL.md' }, { id: 'zip', kind: 'outputs', name: 'candidate.zip' }, { id: 'report', kind: 'outputs', name: 'report.md' }];
  assert.deepEqual(creationArtifacts({ purpose: 'research', files }), []);
  assert.deepEqual(creationArtifacts({ purpose: 'capability_creation', files }).map(x => x.id), ['out', 'zip']);
  assert.match(renderCreationArtifacts({ purpose: 'capability_creation', files }, true), /data-cap-artifact="out" disabled/);
});

test('complete editor payload captures inputs, ordered steps, explicit formats, and invalidates modified script review', async () => {
  const { readEditor, editableDraft } = await load('capability-editor.mjs');
  const previous = { kind: 'workflow', metadata: { inputs: [{ name: 'question' }] }, steps: [{ title: 'old' }], files: [{ path: 'scripts/run.py', content: 'print(1)', sha256: 'old-hash' }], reviewed_scripts: ['old-hash'] };
  const values = new FormData();
  for (const [key, value] of Object.entries({ name: '流程', slug: 'flow', description: '研究流程', category: '研究', scenarios: '研究\n交付', 'input-0-name': 'question', 'input-0-label': '问题', 'input-0-type': 'text', 'input-0-required': 'on', 'step-0-title': '核对', 'step-0-instruction': '核对来源', 'step-0-skill': 'my-skill', 'step-0-tools': 'research_run_script', 'file-0-path': 'scripts/run.py', 'file-0-content': 'print(2)' })) values.append(key, value);
  const draft = readEditor(values, previous);
  assert.deepEqual(draft.reviewed_scripts, []); assert.equal(draft.files[0].sha256, undefined);
  assert.deepEqual(draft.metadata.default_formats, []); assert.equal(draft.metadata.inputs[0].required, true);
  assert.equal(draft.steps[0].skill_id, 'my-skill'); assert.deepEqual(draft.steps[0].tools, ['research_run_script']);
  assert.deepEqual(editableDraft(draft).files, [{ path: 'scripts/run.py', content: 'print(2)' }]);
});

test('version exports use fixed local paths and never backend-provided arbitrary URLs', async () => {
  const { exportURL } = await load('capabilities.mjs');
  assert.equal(exportURL('my-skill', 2), '/api/research/capabilities/my-skill/versions/2/export');
  for (const id of ['../../runtime', 'https://evil.test', 'a%2fb']) assert.equal(exportURL(id, 2), null);
  assert.equal(exportURL('my-skill', -1), null);
});

test('catalog cards expose scenarios, required inputs and formats before opening detail', async () => {
  const { renderCapabilityCatalog } = await load('capabilities.mjs');
  const html = renderCapabilityCatalog({ items: [cap()] });
  assert.match(html, /场景：研究/); assert.match(html, /输入：资料（file · 必填）/); assert.match(html, /输出：md/);
});

test('offline runtime keeps draft editable and capability browsing available but disables real send', () => {
  const html = composer.renderComposer({ draft: '可继续准备', skills: [cap()], runtimeReady: false });
  assert.doesNotMatch(html, /<textarea[^>]*disabled/);
  assert.match(html, /type="submit"[^>]*disabled/);
  assert.match(html, /运行时未就绪/);
});

test('connecting runtime is distinct from a settled offline runtime', () => {
  const pending = composer.renderComposer({
    draft: '继续准备草稿', runtimeReady: false, runtimePending: true,
  });
  assert.doesNotMatch(pending, /<textarea[^>]*disabled/);
  assert.match(pending, /type="submit"[^>]*disabled/);
  assert.match(pending, /正在连接运行时/);
  assert.doesNotMatch(pending, /离线/);

  const offline = composer.renderComposer({
    draft: '继续准备草稿', runtimeReady: false, runtimePending: false,
  });
  assert.match(offline, /未就绪或离线/);
  assert.doesNotMatch(offline, /正在连接运行时/);
});

test('overlapping runtime refreshes stay pending and the latest request wins', async () => {
  const handlers = new Map(); const calls = []; const runtimeRequests = [];
  const rootElement = appRoot(handlers);
  const selectors = { '#app': rootElement, '#main': { scrollTop: 0, scrollTo() {} }, '#prompt': { focus() {} }, '.skip-link': { addEventListener() {} } };
  const previous = new Map(['document', 'window', 'location', 'history', 'fetch'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  const originalLog = console.info;
  let runtimeReads = 0;
  const submitTag = () => rootElement.innerHTML.match(/<button type="submit"[^>]*>/)?.[0] || '';
  const tick = () => new Promise(resolve => setImmediate(resolve));
  try {
    Object.defineProperty(globalThis, 'document', { configurable: true, value: { querySelector: key => selectors[key] || null, getElementById: () => null, activeElement: null, title: '' } });
    Object.defineProperty(globalThis, 'window', { configurable: true, value: { matchMedia: () => ({ matches: false }), addEventListener() {} } });
    Object.defineProperty(globalThis, 'location', { configurable: true, value: { hash: '#/fingpt' } });
    Object.defineProperty(globalThis, 'history', { configurable: true, value: { pushState: (_a, _b, hash) => { globalThis.location.hash = hash; } } });
    Object.defineProperty(globalThis, 'fetch', { configurable: true, value: async (url, options) => {
      calls.push([url, options.method]);
      if (url.endsWith('/runtime')) {
        runtimeReads += 1;
        if (runtimeReads === 1) return new Response(JSON.stringify({ connected: true, credential_configured: true }));
        const request = runtimeRequests.shift();
        assert.ok(request, `unexpected runtime request ${runtimeReads}`);
        return request.promise;
      }
      const payload = url.endsWith('/models') ? { groups: [] } : { items: [] };
      return new Response(JSON.stringify(payload));
    } });
    console.info = () => {};
    await load(`app.mjs?catalog-overlap=${Date.now()}`);
    assert.doesNotMatch(submitTag(), /disabled/);

    const olderFailure = deferredResponse(); const newerSuccess = deferredResponse();
    runtimeRequests.push(olderFailure, newerSuccess);
    const firstRefresh = handlers.get('click')({ target: appClickTarget({ refresh: '' }) });
    const secondRefresh = handlers.get('click')({ target: appClickTarget({ refresh: '' }) });
    await tick();
    const cachedPendingHTML = rootElement.innerHTML;
    const cachedPendingSubmit = submitTag();

    handlers.get('input')({ target: { id: 'prompt', value: '连接期间保留草稿', dataset: {}, closest: () => null } });
    await handlers.get('submit')({ preventDefault() {}, target: { id: 'composer', dataset: {}, matches: () => false } });
    const wroteWhilePending = calls.some(([, method]) => method !== 'GET');

    olderFailure.reject(new TypeError('older runtime refresh failed'));
    await firstRefresh;
    await tick();
    const afterOlderFailureHTML = rootElement.innerHTML;
    const afterOlderFailureSubmit = submitTag();

    newerSuccess.resolveJSON({ connected: true, credential_configured: true });
    await secondRefresh;
    const afterFinalSuccessHTML = rootElement.innerHTML;
    const afterFinalSuccessSubmit = submitTag();

    const olderStale = deferredResponse(); const latestSuccess = deferredResponse();
    runtimeRequests.push(olderStale, latestSuccess);
    const olderRefresh = handlers.get('click')({ target: appClickTarget({ refresh: '' }) });
    const latestRefresh = handlers.get('click')({ target: appClickTarget({ refresh: '' }) });
    await tick();
    latestSuccess.resolveJSON({ connected: true, credential_configured: true });
    await latestRefresh;
    const whileOlderOutstandingHTML = rootElement.innerHTML;
    const whileOlderOutstandingSubmit = submitTag();
    olderStale.resolveJSON({ connected: false, credential_configured: true });
    await olderRefresh;
    const afterStaleResultHTML = rootElement.innerHTML;
    const afterStaleResultSubmit = submitTag();

    assert.match(cachedPendingHTML, /正在连接运行时/);
    assert.match(cachedPendingSubmit, /disabled/);
    assert.equal(wroteWhilePending, false, 'pending runtime must block programmatic submit too');
    assert.match(afterOlderFailureHTML, /正在连接运行时/);
    assert.doesNotMatch(afterOlderFailureHTML, /未就绪或离线/);
    assert.match(afterOlderFailureSubmit, /disabled/);
    assert.doesNotMatch(afterFinalSuccessHTML, /正在连接运行时|未就绪或离线/);
    assert.doesNotMatch(afterFinalSuccessSubmit, /disabled/);
    assert.match(whileOlderOutstandingHTML, /正在连接运行时/);
    assert.match(whileOlderOutstandingSubmit, /disabled/);
    assert.doesNotMatch(afterStaleResultHTML, /正在连接运行时|未就绪或离线/);
    assert.doesNotMatch(afterStaleResultSubmit, /disabled/);
  } finally {
    console.info = originalLog;
    for (const [key, descriptor] of previous) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key]; }
  }
});

test('real app event handlers close/select slash, search and drawers without any model or tool write', async () => {
  const handlers = new Map(); const calls = []; const logs = [];
  const viewportChanges = []; const windowHandlers = new Map(); const viewport = { matches: true, addEventListener(name, handler) { if (name === 'change') viewportChanges.push(handler); } };
  const rootElement = appRoot(handlers);
  const main = { scrollTop: 0, scrollTo() {}, focus() {} };
  const prompt = { id: 'prompt', focus() {} };
  let focused = '';
  const searchResults = { innerHTML: '' };
  const searchInput = { id: 'global-search', value: '', dataset: { globalSearch: '' }, closest: () => null, setAttribute() {}, focus() { focused = 'input'; } };
  const resultItems = [0, 1].map(index => ({ dataset: { globalResult: 'skill' }, matches: () => true, focus(options) { assert.ok(!options?.preventScroll, 'focused search results must scroll into view'); focused = index; }, click() { focused = 'clicked'; } }));
  const selectors = { '#app': rootElement, '#main': main, '#prompt': prompt, '#global-search': searchInput, '#global-search-results [data-global-result]': resultItems[0], '.primary-rail .search-trigger': { focus() { focused = 'toggle'; } }, '.topbar .menu-toggle': { focus() { focused = 'toggle'; } }, '.skip-link': { addEventListener() {} } };
  const previous = new Map(['document', 'window', 'location', 'history', 'fetch'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  const originalLog = console.info;
  const builtinResearchSkills = productBuiltinResearchSkills();
  const selectedSkill = builtinResearchSkills.find(item => item.id === 'sell-side-report-reader');
  assert.ok(selectedSkill, 'real product catalog must contain the report specialist');
  const detail = { ...selectedSkill, draft: { kind: 'skill', metadata: selectedSkill.metadata, instructions: '真实候选', files: [], steps: [] } };
  try {
    Object.defineProperty(globalThis, 'document', { configurable: true, value: { querySelector: key => selectors[key] || null, querySelectorAll: () => resultItems, getElementById: id => id === 'global-search-results' ? searchResults : null, activeElement: null, title: '' } });
    Object.defineProperty(globalThis, 'window', { configurable: true, value: { matchMedia: () => viewport, addEventListener(name, handler) { windowHandlers.set(name, handler); } } });
    Object.defineProperty(globalThis, 'location', { configurable: true, value: { hash: '#/fingpt' } });
    Object.defineProperty(globalThis, 'history', { configurable: true, value: { pushState: (_a, _b, hash) => { globalThis.location.hash = hash; } } });
    Object.defineProperty(globalThis, 'fetch', { configurable: true, value: async (url, options) => {
      calls.push([url, options.method]);
      const payload = url.endsWith('/runtime') ? { connected: true, credential_configured: true } : url.endsWith('/models') ? { groups: [] } : url.endsWith(`/capabilities/${selectedSkill.id}`) ? detail : { items: url.endsWith('/capabilities') ? builtinResearchSkills : [] };
      return new Response(JSON.stringify(payload));
    } });
    console.info = (...args) => logs.push(args);
    await load(`app.mjs?capabilities-integration=${Date.now()}`);
    assert.equal(viewportChanges.length, 1);
    viewport.matches = false; viewportChanges[0]({ matches: false });
    assert.match(rootElement.innerHTML, /data-collapse-sidebar aria-label="折叠 FinGPT 二级侧栏"/);
    windowHandlers.get('focusin')({ target: { matches: () => true } });
    document.body = {}; document.activeElement = document.body;
    viewport.matches = true; viewportChanges[0]({ matches: true });
    assert.equal(focused, 'toggle', 'CSS-hidden sidebar control restores focus to the mobile opener');
    windowHandlers.get('focusin')({ target: { matches: () => false } });
    focused = '';
    viewportChanges[0]({ matches: true });
    assert.equal(focused, '', 'resizing must not steal focus from unrelated controls');
    windowHandlers.get('focusin')({ target: { matches: () => true } });
    windowHandlers.get('focusout')({ target: { matches: () => true, getClientRects: () => [{}] } });
    viewportChanges[0]({ matches: true });
    assert.equal(focused, '', 'deliberately blurred visible sidebar controls must not reclaim focus');
    assert.match(rootElement.innerHTML, /aria-label="展开二级导航"/);
    const input = async (id, value, dataset = {}) => handlers.get('input')({ target: { id, value, dataset, closest: () => null } });
    const click = async (dataset) => handlers.get('click')({ target: appClickTarget(dataset) });
    const key = async (key) => handlers.get('keydown')({ key, target: { id: 'prompt' }, preventDefault() {}, isComposing: false });
    await input('prompt', '/'); assert.match(rootElement.innerHTML, /id="slash-options"/);
    await key('Escape'); assert.doesNotMatch(rootElement.innerHTML, /id="slash-options"/);
    await click({ useSkill: selectedSkill.id });
    assert.match(rootElement.innerHTML, new RegExp(`capability-chips.*${selectedSkill.name} · v${selectedSkill.version}`, 's'));
    assert.match(rootElement.innerHTML, new RegExp(`<option value="${selectedSkill.id}" selected>`));
    assert.match(rootElement.innerHTML, /<textarea id="prompt"[^>]*><\/textarea>/);
    await click({ toggleSidebar: '' }); assert.match(rootElement.innerHTML, /secondary-sidebar mobile-open/);
    await click({ toggleSidebar: '' }); assert.doesNotMatch(rootElement.innerHTML, /secondary-sidebar mobile-open/);
    await click({ toggleSearch: '' }); assert.match(rootElement.innerHTML, /topbar search-open/);
    const beforeSearch = rootElement.innerHTML;
    searchInput.value = '研报';
    await handlers.get('input')({ target: searchInput, isComposing: false });
    assert.equal(rootElement.innerHTML, beforeSearch, 'typing must not replace the input DOM');
    assert.match(searchResults.innerHTML, /data-global-result/);
    await handlers.get('compositionstart')({ target: searchInput });
    searchInput.value = '公司';
    await handlers.get('input')({ target: searchInput, isComposing: true });
    await handlers.get('keydown')({ key: 'Escape', target: searchInput, isComposing: true, preventDefault() { throw Error('IME Escape must not close the search'); } });
    await handlers.get('compositionend')({ target: searchInput });
    assert.match(searchResults.innerHTML, /公司/);
    await handlers.get('keydown')({ key: 'ArrowDown', target: searchInput, preventDefault() {} }); assert.equal(focused, 0);
    await handlers.get('keydown')({ key: 'ArrowDown', target: resultItems[0], preventDefault() {} }); assert.equal(focused, 1);
    await handlers.get('keydown')({ key: 'ArrowDown', target: resultItems[1], preventDefault() {} }); assert.equal(focused, 1);
    await handlers.get('keydown')({ key: 'ArrowUp', target: resultItems[1], preventDefault() {} }); assert.equal(focused, 0);
    await handlers.get('keydown')({ key: 'ArrowUp', target: resultItems[0], preventDefault() {} }); assert.equal(focused, 'input');
    await key('Escape'); assert.doesNotMatch(rootElement.innerHTML, /topbar search-open/);
    assert.equal(focused, 'toggle');
    await click({ skillDetail: selectedSkill.id }); assert.equal(globalThis.location.hash, '#/skills');
    assert.match(rootElement.innerHTML, /role="dialog"[^>]*aria-modal="true"/);
    await click({ capClose: '' }); assert.match(rootElement.innerHTML, /role="tablist" aria-label="能力类型"/);
    assert.match(rootElement.innerHTML, /data-cap-kind-nav="skill"/);
    assert.doesNotMatch(rootElement.innerHTML, /data-cap-kind-filter/);
    assert.equal(calls.some(([, method]) => method !== 'GET'), false);
    assert.doesNotMatch(JSON.stringify(logs), /真实候选|sell-side-report-reader|\/api\/research/);
  } finally {
    console.info = originalLog;
    for (const [key, descriptor] of previous) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key]; }
  }
});

test('real landing modes filter catalog categories and select Workflow or Skill drafts without writes', async () => {
  const handlers = new Map(); const windowHandlers = new Map(); const calls = [];
  const rootElement = appRoot(handlers);
  const selectors = { '#app': rootElement, '#main': { scrollTop: 0, scrollTo() {} }, '#prompt': { focus() {} }, '.skip-link': { addEventListener() {} } };
  const previous = new Map(['document', 'window', 'location', 'history', 'fetch'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  const originalLog = console.info;
  const skillIDs = ['document-reading', 'company-research', 'industry-research', 'fund-evaluation'];
  const items = [...skillIDs.map(id => cap({ id })), cap({ id: 'flow-one', kind: 'workflow', name: '公司研究步骤', category: '公司' }), cap({ id: 'flow-two', kind: 'workflow', name: '行业研究步骤', category: '行业' }), cap({ id: 'legacy-method', kind: 'method', name: '事实核查' })];
  try {
    Object.defineProperty(globalThis, 'document', { configurable: true, value: { querySelector: key => selectors[key] || null, getElementById: () => null, activeElement: null, title: '' } });
    Object.defineProperty(globalThis, 'window', { configurable: true, value: { matchMedia: () => ({ matches: false }), addEventListener: (name, handler) => windowHandlers.set(name, handler) } });
    Object.defineProperty(globalThis, 'location', { configurable: true, value: { hash: '#/claw' } });
    Object.defineProperty(globalThis, 'history', { configurable: true, value: { pushState: (_a, _b, hash) => { globalThis.location.hash = hash; } } });
    Object.defineProperty(globalThis, 'fetch', { configurable: true, value: async (url, options) => {
      calls.push([url, options.method]);
      const payload = url.endsWith('/runtime') ? { connected: true, credential_configured: true } : url.endsWith('/models') ? { groups: [] } : { items: url.endsWith('/capabilities') ? items : [] };
      return new Response(JSON.stringify(payload));
    } });
    console.info = () => {};
    await load(`app.mjs?landing-integration=${Date.now()}`);
    assert.equal(rootElement.appShell.inert, false);
    await handlers.get('click')({ target: { closest: selector => selector === '[data-scenario-open], [data-workbench-handoff]' ? { dataset: { scenarioOpen: '' } } : null }, preventDefault() {} });
    assert.equal(rootElement.appShell.inert, true, 'open scenario dialog makes the app shell inert');
    assert.match(rootElement.innerHTML, /class="d-drawer-backdrop scenario-panel".*role="dialog" aria-modal="true"/s);
    handlers.get('keydown')({ key: 'Escape', target: { dataset: {} }, preventDefault() {} });
    assert.equal(rootElement.appShell.inert, false, 'closing the scenario dialog restores the app shell');
    assert.doesNotMatch(rootElement.innerHTML, /class="d-drawer-backdrop scenario-panel"/);
    const quickIDs = () => [...rootElement.innerHTML.matchAll(/data-skill-shortcut="([^"]+)"/g)].map(match => match[1]);
    const change = (id, value, dataset = {}) => handlers.get('change')({ target: { id, value, dataset, closest: () => null } });
    assert.doesNotMatch(rootElement.innerHTML, /claw-existing-templates|浏览研究入口与分类|claw-examples|claw-case-card|查看示例/);
    assert.deepEqual(quickIDs(), []);
    const reads = calls.length;
    await handlers.get('click')({ target: { closest: selector => selector === '[data-cm-open]' ? { dataset: { cmOpen: 'capabilities' }, disabled: false } : null } });
    assert.match(rootElement.innerHTML, /composer-command-panel/);
    assert.match(rootElement.innerHTML, /公司研究步骤/); assert.equal(calls.length, reads);
    const labels = [...rootElement.innerHTML.matchAll(/composer-command-label">([^<]+)</g)].map(match => match[1]);
    const index = labels.indexOf('公司研究步骤'); assert.ok(index >= 0);
    await handlers.get('click')({ target: { closest: selector => selector === '#claw-composer-menu' ? {} : selector === '[data-cm-row]' ? { dataset: { cmRow: String(index) }, disabled: false } : null } });
    assert.equal(globalThis.location.hash, '#/claw');
    assert.match(rootElement.innerHTML, /capability-chips.*公司研究步骤 · v2/s);
    await change('skill-select', 'legacy-method');
    assert.match(rootElement.innerHTML, /capability-chips.*公司研究步骤 · v2/s);
    assert.match(rootElement.innerHTML, /data-remove-method="legacy-method"/);
    await change('skill-select', 'document-reading');
    assert.match(rootElement.innerHTML, /capability-chips.*我的研究 · v2/s);
    globalThis.location.hash = '#/fingpt'; windowHandlers.get('hashchange')();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(quickIDs(), skillIDs);
    assert.match(rootElement.innerHTML, /从真实研究 Skill 开始/);
    assert.equal(calls.some(([, method]) => method !== 'GET'), false);
  } finally {
    console.info = originalLog;
    for (const [key, descriptor] of previous) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key]; }
  }
});

test('cached running session summaries do not indefinitely prevent backend-checked capability publication', async () => {
  const { renderCapabilityDetail } = await load('capabilities.mjs');
  const html = renderCapabilityDetail(cap({ draft: {}, checks: { valid: true } }), { running: true });
  assert.match(html, /data-cap-action="publish">/);
  assert.match(html, /会话列表.*后端.*全局活动/s);
});

test('live session summaries replace stale running status without copying transcripts', async () => {
  const { reconcileSessionSummary } = await load('core.mjs');
  const result = reconcileSessionSummary([{ id: 's1', status: 'running', title: '研究', mode: 'fingpt' }], { id: 's1', status: 'completed', can_cancel: false, title: '研究', mode: 'fingpt', messages: [{ text: '私有正文' }] });
  assert.equal(result[0].status, 'completed'); assert.equal(result[0].can_cancel, false); assert.equal(result[0].messages, undefined);
});

test('publication adopts the confirmed mutation response instead of risking an unnecessary failed readback', async () => {
  const { createCapabilityController } = await load('capability-controller.mjs');
  let reads = 0; const draft = { kind: 'skill', metadata: {}, files: [], steps: [] };
  const control = createCapabilityController({ api: { capability: async () => { if (reads++) throw new Error('只读连接中断'); return cap({ draft }); }, capabilityAction: async () => cap({ version: 3, draft }) }, logger() {} });
  await control.open('my-skill'); await control.action('publish');
  assert.equal(control.state.detail.version, 3); assert.equal(control.state.error, ''); assert.equal(reads, 1);
});

test('failed workflow version reads retry on explicit refresh and clear only the recovered version error', async () => {
  const handlers = new Map(); const calls = []; let versionReads = 0;
  const rootElement = appRoot(handlers);
  const main = { scrollTop: 0, scrollTo() {}, focus() {} };
  const selectors = { '#app': rootElement, '#main': main, '.skip-link': { addEventListener() {} } };
  const previous = new Map(['document', 'window', 'location', 'history', 'fetch', 'EventSource'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  const originalLog = console.info;
  const detail = { ...session(), capability: { id: 'wf', kind: 'workflow', version: 2 } };
  try {
    Object.defineProperty(globalThis, 'document', { configurable: true, value: { querySelector: key => selectors[key] || null, getElementById: () => null, activeElement: null, title: '' } });
    Object.defineProperty(globalThis, 'window', { configurable: true, value: { matchMedia: () => ({ matches: false }), addEventListener() {} } });
    Object.defineProperty(globalThis, 'location', { configurable: true, value: { hash: '#/fingpt?session=s1' } });
    Object.defineProperty(globalThis, 'history', { configurable: true, value: { pushState() {} } });
    Object.defineProperty(globalThis, 'EventSource', { configurable: true, value: class { addEventListener() {} close() {} } });
    Object.defineProperty(globalThis, 'fetch', { configurable: true, value: async (url, options) => {
      calls.push([url, options.method]);
      if (url.endsWith('/capabilities/wf/versions/2')) {
        if (++versionReads === 1) return new Response(JSON.stringify({ error: { code: 'temporary_failure', message: '暂时不可用' } }), { status: 503 });
        return new Response(JSON.stringify({ id: 'wf', version: 2, steps: [{ title: '版本恢复后的步骤', instruction: '仅显示模板' }] }));
      }
      const payload = url.endsWith('/sessions/s1') ? detail : url.endsWith('/runtime') ? { connected: true } : url.endsWith('/models') ? { groups: [] } : { items: [] };
      return new Response(JSON.stringify(payload));
    } });
    console.info = () => {};
    await load(`app.mjs?workflow-retry=${Date.now()}`);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(versionReads, 1); assert.match(rootElement.innerHTML, /未能读取本次 Workflow/);
    assert.doesNotMatch(rootElement.innerHTML, /版本恢复后的步骤/);
    await handlers.get('click')({ target: appClickTarget({ refresh: '' }) });
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(versionReads, 2, 'explicit refresh must retry the failed immutable-version read');
    assert.doesNotMatch(rootElement.innerHTML, /版本恢复后的步骤/, 'research panel is collapsed by default');
    await handlers.get('click')({ target: appClickTarget({ toggleContext: '' }) });
    await handlers.get('click')({ target: appClickTarget({ contextTab: 'activity' }) });
    assert.match(rootElement.innerHTML, /版本恢复后的步骤/);
    assert.doesNotMatch(rootElement.innerHTML, /未能读取本次 Workflow/);
    await handlers.get('click')({ target: appClickTarget({ refresh: '' }) });
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(versionReads, 2, 'successfully loaded immutable versions stay cached');
    assert.equal(calls.some(([, method]) => method !== 'GET'), false);
  } finally {
    console.info = originalLog;
    for (const [key, descriptor] of previous) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key]; }
  }
});

test('real retry events preserve drafts and never send behind task, delivery, or runtime gates', async () => {
  const previous = new Map(['document', 'window', 'location', 'history', 'fetch', 'EventSource'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  const originalLog = console.info;
  try {
    for (const [name, extra, runtime] of [
      ['delivery-pending', { delivery: { status: 'pending' } }, { connected: true }],
      ['admission-unknown', { delivery: { status: 'admission_unknown' } }, { connected: true }],
      ['cancel-unconfirmed', { can_cancel: true }, { connected: true }],
      ['stop-status-unknown', { mode: 'claw', status: 'idle', can_recheck_stop: true }, { connected: true }],
      ['runtime-offline', {}, { connected: false }],
      ['runtime-unconfigured', {}, { connected: true, credential_configured: false }],
      ['ready-with-draft', {}, { connected: true }],
      ['ready-empty', {}, { connected: true }],
    ]) {
      const handlers = new Map(); const calls = [];
      const rootElement = appRoot(handlers);
      const selectors = { '#app': rootElement, '#main': { scrollTop: 0, scrollTo() {}, focus() {} }, '#prompt': { focus() {} }, '.skip-link': { addEventListener() {} } };
      const detail = { id: 'retry-session', mode: 'fingpt', status: 'completed', messages: [{ id: 'u', role: 'user', text: '旧问题', seq: 1 }, { id: 'a', role: 'assistant', text: '既有正文', seq: 2 }], ...extra };
      Object.defineProperty(globalThis, 'document', { configurable: true, value: { querySelector: key => selectors[key] || null, getElementById: () => null, activeElement: null, title: '' } });
      Object.defineProperty(globalThis, 'window', { configurable: true, value: { matchMedia: () => ({ matches: false }), addEventListener() {} } });
      Object.defineProperty(globalThis, 'location', { configurable: true, value: { hash: `#/${detail.mode}?session=retry-session` } });
      Object.defineProperty(globalThis, 'history', { configurable: true, value: { pushState() {} } });
      Object.defineProperty(globalThis, 'EventSource', { configurable: true, value: class { addEventListener() {} close() {} } });
      Object.defineProperty(globalThis, 'fetch', { configurable: true, value: async (url, options) => {
        calls.push([url, options.method]);
        const payload = url.endsWith('/runtime') ? runtime : url.endsWith('/models') ? { groups: [] } : url.endsWith('/sessions/retry-session') ? detail : url.endsWith('/messages') ? { accepted: true } : { items: [] };
        return new Response(JSON.stringify(payload));
      } });
      console.info = () => {};
      await load(`app.mjs?retry-gate=${name}-${Date.now()}`);
      handlers.get('input')({ target: { id: 'prompt', value: name === 'ready-empty' ? '' : '保留现有草稿', dataset: {}, closest: () => null } });
      await handlers.get('click')({ target: appClickTarget({ retryRound: 'u' }) });
      assert.equal(calls.filter(([, method]) => method !== 'GET').length, name === 'ready-empty' ? 1 : 0, name);
      if (name !== 'ready-empty') {
        assert.match(rootElement.innerHTML, /保留现有草稿/, name);
        if (name === 'stop-status-unknown') {
          assert.match(rootElement.innerHTML, /data-claw-answer-action="retry"[^>]*disabled/);
          await handlers.get('submit')({ preventDefault() {}, target: { id: 'composer', dataset: {}, matches: () => false } });
          assert.equal(calls.filter(([, method]) => method !== 'GET').length, 0, 'unknown stop must block native form submission');
          assert.match(rootElement.innerHTML, /保留现有草稿/);
        } else assert.match(rootElement.innerHTML, /data-retry-round="u"[^>]*disabled/, name);
        if (name === 'ready-with-draft') {
          await handlers.get('submit')({ preventDefault() {}, target: { id: 'composer', dataset: {}, matches: () => false } });
          assert.equal(calls.filter(([, method]) => method !== 'GET').length, 1, 'ordinary send still accepts the current draft');
        }
      } else {
        assert.doesNotMatch(rootElement.innerHTML, /data-retry-round="u"[^>]*disabled/, name);
      }
    }
  } finally {
    console.info = originalLog;
    for (const [key, descriptor] of previous) { if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key]; }
  }
});
