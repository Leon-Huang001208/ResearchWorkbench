import assert from 'node:assert/strict';
import fs from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';

const ROOT_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const SHELL_DIST_ENTRY = path.join(ROOT_DIR, 'app/research_web/ui/shell-dist/shell.js');
const readRel = (relPath) => fs.readFileSync(path.join(ROOT_DIR, relPath), 'utf8');

test('ArchitectureFlowWorkspace obeys UI_STANDARDS token, safety, and reduced-motion contracts', () => {
  const tsx = readRel('app/research_web/ui_frontend/src/ArchitectureFlowWorkspace.tsx');
  assert.equal(tsx.includes('dangerouslySetInnerHTML'), false);
  assert.equal(tsx.includes('LegacyMarkup'), false);
  assert.match(tsx, /data-rwb-architecture-flow="1"/);
  assert.match(tsx, /prefers-reduced-motion/);
  assert.match(tsx, /data-motion/);
  assert.equal(tsx.includes('ambientBeads'), false, 'ArchitectureFlowWorkspace must not run fake idle ambientBeads loops');
  assert.equal(tsx.includes('ambientFlow'), false, 'ArchitectureFlowWorkspace must not run fake idle ambientFlow loops');
  assert.equal(tsx.includes('<canvas'), false, 'ArchitectureFlowWorkspace 2D pulses must render in SVG with zero <canvas> coordinate drift');
  assert.equal(tsx.includes('演示端到端闭环'), false, 'ArchitectureFlowWorkspace must not include fake demo walkthrough');
  assert.equal(tsx.includes('演示闭环'), false, 'ArchitectureFlowWorkspace must not include fake demo walkthrough');

  const tsx3d = readRel('app/research_web/ui_frontend/src/Architecture3DCanvas.tsx');
  assert.equal(tsx3d.includes('dangerouslySetInnerHTML'), false);
  assert.match(tsx3d, /data-rwb-arch-3d="1"/);
  assert.match(tsx3d, /prefers-reduced-motion/);
  assert.match(tsx3d, /data-motion/);
  assert.equal(tsx3d.includes('ambientFlow'), false, 'Architecture3DCanvas must not run fake idle ambientFlow loops');
  assert.equal(tsx3d.includes('ambientBeads'), false, 'Architecture3DCanvas must not run fake idle ambientBeads loops');
  assert.equal(tsx3d.includes('createRadialGradient'), false, 'Architecture3DCanvas must have zero radial atmospheric fog gradients');

  const css = readRel('app/research_web/ui_frontend/src/styles/architecture-flow.css').replace(/\/\*[\s\S]*?\*\//g, '');
  const barePx = [...css.matchAll(/(\d+(?:\.\d+)?)px\b/g)].map((m) => Number(m[1])).filter((v) => v > 3);
  assert.deepEqual(barePx, [], `architecture-flow.css must have zero bare px > 3px: ${barePx.join(', ')}`);
  const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `architecture-flow.css must have zero bare hex colors: ${bareHex.join(', ')}`);
  assert.equal(/backdrop-filter\s*:/i.test(css), false, 'architecture-flow.css must have zero backdrop-filter fog/blur');
  assert.equal(/filter\s*:\s*[^;]*blur\(/i.test(css), false, 'architecture-flow.css must have zero filter: blur()');
  assert.equal(/radial-gradient\s*\(/i.test(css), false, 'architecture-flow.css must have zero radial-gradient haze');
});

test('Architecture diff and review brief builder detect added/changed/removed modules and edges', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist not built yet');
    return;
  }

  const shell = await import(pathToFileURL(SHELL_DIST_ENTRY).href);
  assert.equal(typeof shell.ArchitectureFlowWorkspace, 'function');
  assert.equal(typeof shell.computeArchitectureDiff, 'function');
  assert.equal(typeof shell.createBaselineSnapshot, 'function');
  assert.equal(typeof shell.buildArchitectureReviewPrompt, 'function');

  const basePayload = {
    schema: 'rwb-architecture-topology-v1',
    generated_at: '2026-12-31T00:00:00Z',
    git_head: 'abc1234',
    topology_hash: '1111111111111111',
    build_ms: 5,
    summary: {
      total_nodes: 2,
      discovered_nodes: 0,
      total_routes: 5,
      total_py_files: 10,
      total_py_lines: 1000,
      total_edges: 1,
      ast_verified_edges: 1,
      rsi_feedback_edges: 0,
      automation_readiness_pct: 75,
      automation_breakdown: { auto: 1, hybrid: 1, manual_gate: 0 },
      runtime: {},
      active_witness_flags: {},
    },
    stages: [],
    nodes: [
      {
        id: 'datahub',
        stage: 'ingest',
        title: 'DataHub',
        short_title: 'DataHub',
        icon: 'database',
        href: '#/settings/data',
        summary: 'DataHub',
        automation_mode: 'auto',
        status: 'ready',
        discovered: false,
        route_count: 3,
        routes: [{ path: '/api/research/data/catalog', methods: ['GET'], module: 'app.research_web.datahub.routes', name: 'catalog' }],
        file_count: 4,
        line_count: 400,
        backend_files: [{ path: 'app/research_web/datahub/routes.py', lines: 120 }],
        frontend_files: ['app/research_web/ui_frontend/src/datahub-center/DataHubCenterWorkspace.tsx'],
        storage_targets: ['DataHub Cache'],
        metrics: [],
      },
      {
        id: 'legacy_node',
        stage: 'act',
        title: 'Legacy',
        short_title: 'Legacy',
        icon: 'archive',
        href: '#/settings/legacy',
        summary: 'Old',
        automation_mode: 'manual_gate',
        status: 'idle',
        discovered: false,
        route_count: 2,
        routes: [],
        file_count: 1,
        line_count: 50,
        backend_files: [],
        frontend_files: [],
        storage_targets: [],
        metrics: [],
      },
    ],
    edges: [
      {
        id: 'datahub__legacy_node__dataflow',
        source: 'datahub',
        target: 'legacy_node',
        kind: 'dataflow',
        label: 'old link',
        ast_imports: 1,
        verified_by_ast: true,
        active: false,
      },
    ],
    recent_events: [],
  };

  const baseline = shell.createBaselineSnapshot(basePayload);
  const nextPayload = {
    ...basePayload,
    git_head: 'def5678',
    topology_hash: '2222222222222222',
    nodes: [
      { ...basePayload.nodes[0], route_count: 4 },
      { ...basePayload.nodes[1], id: 'rsi_datahub', title: 'RSI DataHub', stage: 'rsi', automation_mode: 'auto' },
    ],
    edges: [
      {
        id: 'datahub__rsi_datahub__rsi_feedback',
        source: 'datahub',
        target: 'rsi_datahub',
        kind: 'rsi_feedback',
        label: 'friction feed',
        ast_imports: 2,
        verified_by_ast: true,
        active: true,
      },
    ],
  };

  const diff = shell.computeArchitectureDiff(nextPayload, baseline);
  assert.equal(diff.hasBaseline, true);
  assert.equal(diff.hasChanges, true);
  assert.equal(diff.addedNodeIds.has('rsi_datahub'), true);
  assert.equal(diff.changedNodeIds.has('datahub'), true);
  assert.deepEqual(diff.removedNodeIds, ['legacy_node']);
  assert.equal(diff.addedEdgeIds.has('datahub__rsi_datahub__rsi_feedback'), true);

  const brief = shell.buildArchitectureReviewPrompt(
    nextPayload.nodes[0],
    nextPayload.edges,
    nextPayload.nodes,
    '是否可以把低风险提案全自动放行？',
    nextPayload,
  );
  assert.match(brief, /是否可以把低风险提案全自动放行/);
  assert.match(brief, /app\/research_web\/datahub\/routes\.py/);
  assert.match(brief, /def5678/);
});

test('Semantic zoom macro hub aggregation, archetypes, scales, and SSE node mapping', () => {
  const modelSrc = readRel('app/research_web/ui_frontend/src/architecture-topology-model.ts');
  const stripped = stripTypeScriptTypes(modelSrc, { mode: 'transform' })
    .replace(/import\s+\{[^}]*\}\s+from\s+['"][^'"]+['"];?/g, 'const withBase = (p) => p;')
    .replace(/\bexport\s+(?=(?:async\s+)?(?:function|const|class|let|var)\b)/g, '');
  const factory = new Function(
    `${stripped}\nreturn { getNodeVisualArchetype, getNodeVisualScale, buildMacroHubTopology, resolveMacroNodeId };`,
  );
  const { getNodeVisualArchetype, getNodeVisualScale, buildMacroHubTopology, resolveMacroNodeId } = factory();

  assert.equal(getNodeVisualArchetype({ id: 'datahub', stage: 'ingest', icon: 'database' }), 'silo');
  assert.equal(getNodeVisualArchetype({ id: 'macro_governance', stage: 'compute', icon: 'shield' }), 'gate');
  assert.equal(getNodeVisualArchetype({ id: 'dh_prov_akshare', stage: 'd1', icon: 'server' }), 'provider');
  assert.equal(getNodeVisualArchetype({ id: 'dh_bridge', stage: 'd2', icon: 'plug' }), 'bridge');
  assert.equal(getNodeVisualArchetype({ id: 'logic_os', stage: 'think', icon: 'cpu' }), 'brain');

  assert.equal(getNodeVisualScale({ id: 'macro_datahub' }), 'hero');
  assert.equal(getNodeVisualScale({ id: 'dh_core' }), 'hero');
  assert.equal(getNodeVisualScale({ id: 'delivery' }), 'satellite');
  assert.equal(getNodeVisualScale({ id: 'market' }), 'standard');

  const mkNode = (id, stage, status = 'ready', extra = {}) => ({
    id,
    stage,
    title: id,
    short_title: id,
    icon: 'box',
    href: `#/${id}`,
    summary: `summary ${id}`,
    automation_mode: 'auto',
    status,
    discovered: false,
    route_count: 2,
    routes: [{ path: `/api/${id}`, methods: ['GET'], module: `m.${id}`, name: id }],
    file_count: 1,
    line_count: 100,
    backend_files: [{ path: `app/${id}.py`, lines: 100 }],
    frontend_files: [],
    storage_targets: [],
    metrics: [],
    ...extra,
  });

  const fullPayload = {
    schema: 'rwb-architecture-topology-v1',
    generated_at: '2026-12-31T00:00:00Z',
    git_head: 'abc1234',
    topology_hash: 'hash1',
    build_ms: 4,
    summary: {
      total_nodes: 20,
      discovered_nodes: 1,
      total_routes: 40,
      total_py_files: 20,
      total_py_lines: 2000,
      total_edges: 5,
      ast_verified_edges: 4,
      rsi_feedback_edges: 1,
      automation_readiness_pct: 80,
      automation_breakdown: { auto: 18, hybrid: 1, manual_gate: 1 },
      runtime: {},
      active_witness_flags: {},
    },
    stages: [
      { id: 'deliver', code: 'L5', title: '交付', subtitle: '', order: 0 },
      { id: 'decide', code: 'L4', title: '决策', subtitle: '', order: 1 },
      { id: 'think', code: 'L3', title: '认知', subtitle: '', order: 2 },
      { id: 'compute', code: 'L2', title: '治理', subtitle: '', order: 3 },
      { id: 'ingest', code: 'L1', title: '底座', subtitle: '', order: 4 },
    ],
    nodes: [
      mkNode('reports', 'deliver', 'active'),
      mkNode('delivery', 'deliver', 'blocked'),
      mkNode('rsi_research', 'deliver', 'ready'),
      mkNode('rsi_datahub', 'deliver', 'ready'),
      mkNode('operations', 'deliver', 'ready'),
      mkNode('market', 'decide', 'ready'),
      mkNode('assets', 'decide', 'ready'),
      mkNode('intel', 'decide', 'ready'),
      mkNode('strategy_sim', 'decide', 'ready'),
      mkNode('logic_os', 'think', 'ready'),
      mkNode('fingpt', 'think', 'active'),
      mkNode('capabilities', 'think', 'ready'),
      mkNode('dq_governance', 'compute', 'warning', { automation_mode: 'manual_gate' }),
      mkNode('veto_gate', 'compute', 'ready'),
      mkNode('automation_gate', 'compute', 'ready'),
      mkNode('datahub', 'ingest', 'warning'),
      mkNode('local_store', 'ingest', 'ready'),
      mkNode('knowledge', 'ingest', 'ready'),
      mkNode('mcp_bridge', 'ingest', 'ready'),
      mkNode('custom_ai_module', 'think', 'ready', { discovered: true }),
    ],
    edges: [
      { id: 'e1', source: 'datahub', target: 'dq_governance', kind: 'dataflow', label: 'ingest', ast_imports: 1, verified_by_ast: true, active: true },
      { id: 'e2', source: 'dq_governance', target: 'veto_gate', kind: 'dataflow', label: 'self-loop-in-macro', ast_imports: 1, verified_by_ast: true, active: false },
      { id: 'e3', source: 'datahub', target: 'logic_os', kind: 'code_import', label: 'import-only', ast_imports: 2, verified_by_ast: true, active: false },
      { id: 'e4', source: 'rsi_research', target: 'datahub', kind: 'rsi_feedback', label: 'rsi-loop', ast_imports: 1, verified_by_ast: true, active: true },
    ],
    recent_events: [
      { id: 'ev1', node_id: 'dq_governance', target_node_id: 'datahub', kind: 'http', tone: 'info', title: 'req', detail: '', at: '2026-12-31T00:00:00Z' },
    ],
  };

  const macro = buildMacroHubTopology(fullPayload);
  // 9 canonical macro hubs + 1 newly discovered module kept visible
  assert.equal(macro.nodes.length, 10);
  assert.ok(macro.nodes.some((n) => n.id === 'custom_ai_module' && n.discovered));

  // Worst-case status aggregation: blocked > warning > active > ready > idle
  const macroReports = macro.nodes.find((n) => n.id === 'macro_reports');
  assert.equal(macroReports.status, 'blocked');
  assert.deepEqual(macroReports.member_node_ids, ['reports', 'delivery']);
  assert.equal(macroReports.route_count, 4);

  // Self-loops and code_import edges dropped; dataflow + rsi_feedback preserved
  assert.equal(macro.edges.some((e) => e.source === e.target), false);
  assert.equal(macro.edges.some((e) => e.kind === 'code_import'), false);
  assert.equal(macro.edges.length, 2);
  assert.equal(macro.recent_events[0].node_id, 'macro_governance');
  assert.equal(macro.recent_events[0].target_node_id, 'macro_datahub');

  // SSE node ID resolution
  assert.equal(resolveMacroNodeId('dq_governance', macro), 'macro_governance');
  assert.equal(resolveMacroNodeId('mcp_bridge', macro), 'macro_knowledge_lake');
  assert.equal(resolveMacroNodeId('macro_datahub', macro), 'macro_datahub');
});

test('Directions 7-10: Chinese live journey, pipeline RSI valves, diff summary/ghosts, and pin prompts', () => {
  const modelSrc = readRel('app/research_web/ui_frontend/src/architecture-topology-model.ts');
  const stripped = stripTypeScriptTypes(modelSrc, { mode: 'transform' })
    .replace(/import\s+\{[^}]*\}\s+from\s+['"][^'"]+['"];?/g, 'const withBase = (p) => p;')
    .replace(/\bexport\s+(?=(?:async\s+)?(?:function|const|class|let|var)\b)/g, '');
  const factory = new Function(
    `${stripped}\nreturn { describeLiveOperation, extractPipelineGates, createBaselineSnapshot, computeArchitectureDiff, buildArchitectureDiffSummary, buildRemovedBaselineNodes, buildPinActionPrompt, normalizeLiveBrief, getEdgeChannel, isBusinessLiveEvent, buildNodePodStatus, computeTraceLineage, buildBriefItemFixPrompt, getNodeGravityTier, getNodeBespokeKind, extractNodeHealthRatio, computeBlastRadius, searchArchitectureEntities, readMutedIssueIds, saveMutedIssueIds };`,
  );
  const {
    describeLiveOperation,
    extractPipelineGates,
    createBaselineSnapshot,
    computeArchitectureDiff,
    buildArchitectureDiffSummary,
    buildRemovedBaselineNodes,
    buildPinActionPrompt,
    normalizeLiveBrief,
    getEdgeChannel,
    isBusinessLiveEvent,
    buildNodePodStatus,
    computeTraceLineage,
    buildBriefItemFixPrompt,
    getNodeGravityTier,
    getNodeBespokeKind,
    extractNodeHealthRatio,
    computeBlastRadius,
    searchArchitectureEntities,
    readMutedIssueIds,
    saveMutedIssueIds,
  } = factory();

  const topology = {
    schema: 'rwb-architecture-topology-v1',
    generated_at: '2026-12-31T00:00:00Z',
    git_head: 'feed123',
    topology_hash: 'h1',
    build_ms: 3,
    summary: {
      total_nodes: 3,
      discovered_nodes: 0,
      total_routes: 12,
      total_py_files: 6,
      total_py_lines: 600,
      total_edges: 2,
      ast_verified_edges: 2,
      rsi_feedback_edges: 0,
      automation_readiness_pct: 66,
      automation_breakdown: { auto: 2, hybrid: 0, manual_gate: 1 },
      runtime: {},
      active_witness_flags: {},
    },
    stages: [
      { id: 'deliver', code: 'L5', title: '交付', subtitle: '', order: 0 },
      { id: 'compute', code: 'L2', title: '治理', subtitle: '', order: 1 },
      { id: 'ingest', code: 'L1', title: '底座', subtitle: '', order: 2 },
    ],
    nodes: [
      {
        id: 'datahub',
        stage: 'ingest',
        title: 'DataHub 多源中枢',
        short_title: 'DataHub',
        icon: 'database',
        href: '#/settings/data',
        summary: 'DataHub',
        automation_mode: 'auto',
        status: 'warning',
        discovered: false,
        route_count: 5,
        routes: [{ path: '/api/research/data/catalog', methods: ['GET'], module: 'dh.routes', name: 'catalog' }],
        file_count: 2,
        line_count: 200,
        backend_files: [{ path: 'app/research_web/datahub/routes.py', lines: 200 }],
        frontend_files: [],
        storage_targets: [],
        metrics: [{ label: '可用源', value: '86/104', tone: 'warning' }],
      },
      {
        id: 'dq_governance',
        stage: 'compute',
        title: 'DQ 治理门',
        short_title: 'DQ 治理门',
        icon: 'shield',
        href: '#/settings/data',
        summary: 'Governance gate',
        automation_mode: 'manual_gate',
        status: 'ready',
        discovered: false,
        route_count: 4,
        routes: [],
        file_count: 2,
        line_count: 200,
        backend_files: [{ path: 'app/research_web/datahub/governance.py', lines: 200 }],
        frontend_files: [],
        storage_targets: [],
        metrics: [],
      },
      {
        id: 'reports',
        stage: 'deliver',
        title: '报告工厂',
        short_title: '报告工厂',
        icon: 'fileText',
        href: '#/reports',
        summary: 'Reports',
        automation_mode: 'auto',
        status: 'blocked',
        discovered: false,
        route_count: 3,
        routes: [],
        file_count: 2,
        line_count: 200,
        backend_files: [{ path: 'app/research_web/reports/routes.py', lines: 200 }],
        frontend_files: [],
        storage_targets: [],
        metrics: [{ label: '数据阻塞', value: '3', tone: 'danger' }],
      },
    ],
    edges: [
      { id: 'dh__dq', source: 'datahub', target: 'dq_governance', kind: 'dataflow', label: '准入校验', ast_imports: 2, verified_by_ast: true, active: true },
      { id: 'dq__rep', source: 'dq_governance', target: 'reports', kind: 'dataflow', label: '研报供给', ast_imports: 1, verified_by_ast: true, active: true },
    ],
    recent_events: [],
  };

  // Direction 7: Chinese live journey translation + failure detection
  const okJourney = describeLiveOperation(
    {
      id: 'ev1',
      node_id: 'datahub',
      target_node_id: 'dq_governance',
      kind: 'http',
      path: '/api/research/data/tools/get_index_quote',
      status_code: 200,
      duration_ms: 145,
      tone: 'info',
      title: 'GET /api/research/data/tools/get_index_quote',
      detail: '',
      at: '2026-12-31T00:00:00Z',
    },
    topology,
  );
  assert.equal(okJourney.label, '指数行情');
  assert.equal(okJourney.failed, false);
  assert.equal(okJourney.tone, 'success');
  assert.match(okJourney.routeSummary, /DataHub → DQ 治理门/);
  assert.match(okJourney.routeSummary, /145ms/);

  // Regression guard: HTTP 200 with float duration like 528.4ms or 475.2ms must NEVER be flagged as HTTP 528/475 failure
  const okFloatDurationJourney = describeLiveOperation(
    {
      id: 'ev1b',
      node_id: 'datahub',
      target_node_id: 'dq_governance',
      kind: 'http',
      path: '/api/research/data/tools/get_index_quote',
      status_code: 200,
      duration_ms: 528.4,
      tone: 'info',
      title: 'GET /api/research/data/tools/get_index_quote',
      detail: 'HTTP 200 · 528.4ms · 475.2ms',
      at: '2026-12-31T00:00:00Z',
    },
    topology,
  );
  assert.equal(okFloatDurationJourney.failed, false);
  assert.equal(okFloatDurationJourney.tone, 'success');
  assert.doesNotMatch(okFloatDurationJourney.routeSummary, /HTTP 528|HTTP 475/);

  const errJourney = describeLiveOperation(
    {
      id: 'ev2',
      node_id: 'reports',
      kind: 'http',
      path: '/api/research/report-workflows',
      status_code: 502,
      tone: 'danger',
      title: 'POST /api/research/report-workflows 502',
      detail: 'HTTP 502 Bad Gateway',
      at: '2026-12-31T00:00:00Z',
    },
    topology,
  );
  assert.equal(errJourney.label, '报告生成');
  assert.equal(errJourney.failed, true);
  assert.equal(errJourney.tone, 'danger');
  assert.match(errJourney.routeSummary, /HTTP 502/);

  // Direction 8: Pipeline RSI gates (max 1 gate per edge, prioritized blocked > warning > manual_gate)
  const gates = extractPipelineGates(topology, topology.edges);
  assert.equal(gates.length, 2);
  assert.equal(gates[0].nodeId, 'reports');
  assert.equal(gates[0].gateType, 'blocked');
  assert.equal(gates[0].edgeId, 'dq__rep');
  assert.ok(gates[0].reason.length > 5 && gates[0].unlockHint.length > 5);
  assert.equal(gates[1].nodeId, 'datahub');
  assert.equal(gates[1].gateType, 'warning');
  assert.equal(gates[1].edgeId, 'dh__dq');

  // Direction 9: Before/After Diff Summary + Removed Baseline Ghost Nodes
  const baseline = createBaselineSnapshot(topology);
  const nextTopology = {
    ...topology,
    git_head: 'cafe999',
    topology_hash: 'h2',
    nodes: [
      { ...topology.nodes[0], route_count: 7 },
      { ...topology.nodes[2] },
      {
        ...topology.nodes[1],
        id: 'new_agent_hub',
        title: '新编排节点',
        short_title: '新编排',
      },
    ],
    edges: [
      { id: 'dh__new', source: 'datahub', target: 'new_agent_hub', kind: 'dataflow', label: '新通道', ast_imports: 1, verified_by_ast: true, active: true },
    ],
  };
  const diff = computeArchitectureDiff(nextTopology, baseline);
  const summaryItems = buildArchitectureDiffSummary(nextTopology, baseline, diff);
  assert.ok(summaryItems.some((item) => item.kind === 'added_node' && item.id === 'new_agent_hub'));
  assert.ok(summaryItems.some((item) => item.kind === 'changed_node' && item.id === 'datahub'));
  assert.ok(summaryItems.some((item) => item.kind === 'removed_node' && item.id === 'dq_governance'));
  assert.ok(summaryItems.some((item) => item.kind === 'added_edge' && item.id === 'dh__new'));

  const ghosts = buildRemovedBaselineNodes(nextTopology, baseline, diff);
  assert.equal(ghosts.length, 1);
  assert.equal(ghosts[0].id, 'dq_governance');
  assert.equal(ghosts[0].stage, 'compute');

  // Direction 10: Figma-style pin action prompt
  const pinPrompt = buildPinActionPrompt(
    {
      id: 'pin-1',
      targetType: 'node',
      targetId: 'datahub',
      targetTitle: 'DataHub 多源中枢',
      scope: 'full',
      parentModuleId: null,
      question: '能否自动切换降级行情源？',
      createdAt: '2026-12-31T00:00:00Z',
      resolved: false,
    },
    topology,
  );
  assert.match(pinPrompt, /能否自动切换降级行情源/);
  assert.match(pinPrompt, /app\/research_web\/datahub\/routes\.py/);
  assert.match(pinPrompt, /feed123/);

  // 8-dimension live_brief normalization (fallback synthesis + live SSE merge)
  const freshNow = new Date().toISOString();
  const brief = normalizeLiveBrief(topology, [
    {
      id: 'sse-live-1',
      node_id: 'datahub',
      target_node_id: 'dq_governance',
      kind: 'http',
      path: '/api/research/data/tools/get_index_quote',
      status_code: 200,
      duration_ms: 88,
      tone: 'info',
      title: 'GET /api/research/data/tools/get_index_quote',
      detail: '',
      at: freshNow,
    },
  ]);
  for (const dim of ['doing', 'tasks', 'issues', 'blockers', 'outputs', 'freshness', 'evolution', 'guardrails']) {
    assert.ok(Array.isArray(brief[dim]), `live_brief.${dim} must be an array`);
    assert.equal(typeof brief.counts[dim], 'number', `live_brief.counts.${dim} must be a number`);
  }
  assert.ok(brief.doing.some((item) => item.title.includes('指数行情')));
  assert.ok(brief.blockers.length >= 1);
  assert.ok(brief.evolution.length >= 1);
  assert.ok(brief.guardrails.length >= 1);

  // Flagship Directions 3, 4, 6, 9, 10: channel typing, passive-poll guard, pod status, trace lineage, fix prompt
  assert.equal(
    getEdgeChannel({ id: 'c1', source: 'datahub', target: 'dq_governance', kind: 'dataflow', label: '', ast_imports: 1, verified_by_ast: true, active: true }),
    'control',
  );
  assert.equal(
    getEdgeChannel({ id: 'c2', source: 'rsi_research', target: 'datahub', kind: 'rsi_feedback', label: '', ast_imports: 1, verified_by_ast: true, active: true }),
    'rsi',
  );
  assert.equal(
    getEdgeChannel({ id: 'c3', source: 'datahub', target: 'reports', kind: 'dataflow', label: '', ast_imports: 1, verified_by_ast: true, active: true }),
    'data',
  );

  assert.equal(
    isBusinessLiveEvent({
      id: 'poll-1',
      node_id: 'datahub',
      kind: 'http',
      method: 'GET',
      path: '/api/research/data/catalog',
      status_code: 200,
      tone: 'info',
      title: 'GET /api/research/data/catalog',
      detail: '',
      at: freshNow,
    }),
    false,
  );
  assert.equal(
    isBusinessLiveEvent({
      id: 'exec-1',
      node_id: 'datahub',
      kind: 'http',
      method: 'POST',
      path: '/api/research/data/tools/get_index_quote/execute',
      status_code: 200,
      tone: 'info',
      title: 'POST execute',
      detail: '',
      at: freshNow,
    }),
    true,
  );

  const podBlocked = buildNodePodStatus(topology.nodes[2], brief);
  assert.equal(podBlocked.state, 'blocked');
  assert.ok(podBlocked.headline.length > 0);
  const podRunning = buildNodePodStatus(topology.nodes[0], brief);
  assert.equal(podRunning.state, 'running');
  assert.ok(podRunning.roleHint.length > 0);
  const idleBrief = normalizeLiveBrief(topology, []);
  const podWarn = buildNodePodStatus(topology.nodes[0], idleBrief);
  assert.equal(podWarn.state, 'warning');

  const trace = computeTraceLineage('reports', topology);
  assert.equal(trace.anchorNodeId, 'reports');
  assert.ok(trace.nodeIds.has('reports'));
  assert.ok(trace.nodeIds.has('dq_governance'));
  assert.ok(trace.nodeIds.has('datahub'));
  assert.ok(trace.edgeIds.has('dh__dq'));
  assert.ok(trace.edgeIds.has('dq__rep'));
  assert.match(trace.chainSummary, /DataHub/);
  assert.match(trace.chainSummary, /报告工厂/);

  const fixPrompt = buildBriefItemFixPrompt(
    {
      id: 'blk-1',
      title: '研报数据阻塞: chinext-50-weekly',
      detail: '必需数据缺失',
      node_id: 'reports',
      href: '#/reports',
      severity: 'danger',
      status: 'blocked_data',
    },
    topology,
  );
  assert.match(fixPrompt, /chinext-50-weekly/);
  assert.match(fixPrompt, /app\/research_web\/reports\/routes\.py/);
  assert.match(fixPrompt, /feed123/);

  // v5 Luxury Polish: Visual Gravity Tiers + Executive Chinese sanitization & deduplication
  assert.equal(getNodeGravityTier({ id: 'datahub' }), 'anchor');
  assert.equal(getNodeGravityTier({ id: 'logic_os' }), 'anchor');
  assert.equal(getNodeGravityTier({ id: 'dq_governance' }), 'core');
  assert.equal(getNodeGravityTier({ id: 'market' }), 'core');
  assert.equal(getNodeGravityTier({ id: 'delivery' }), 'flank');
  assert.equal(getNodeGravityTier({ id: 'mcp_bridge' }), 'flank');

  const dirtyTopology = {
    ...topology,
    live_brief: {
      doing: [
        {
          id: 'd1',
          title: '实时请求: POST /data/tools/get_index_quote/execute',
          detail: 'HTTP 200 · 94.3ms',
          node_id: 'datahub',
          href: '#/settings/data',
          severity: 'info',
          status: 'live_http',
          at: freshNow,
        },
        {
          id: 'd2',
          title: '指数行情',
          detail: 'DataHub → DQ 治理门 · 88ms',
          node_id: 'datahub',
          href: '#/settings/data',
          severity: 'success',
          status: 'running',
          at: freshNow,
        },
      ],
      tasks: [],
      issues: [
        {
          id: 'i1',
          title: '公开行情源异常',
          detail: 'OpenBB(blocked_dependency)、中国证券网(cnstock_archive_stale)',
          node_id: 'datahub',
          href: '#/settings/data',
          severity: 'warning',
          status: 'warning',
        },
        {
          id: 'i2',
          title: 'FinGPT 会话失败',
          detail: '状态 failed',
          node_id: 'fingpt',
          href: '#/fingpt',
          severity: 'danger',
          status: 'failed',
        },
      ],
      blockers: [
        {
          id: 'b1',
          title: '研报数据阻塞: chinext-50-weekly',
          detail: '工作流 chinext-50-weekly · 必需数据缺失',
          node_id: 'reports',
          href: '#/reports',
          severity: 'danger',
          status: 'blocked_data',
          at: '2026-12-31T10:00:00Z',
        },
        {
          id: 'b2',
          title: '研报数据阻塞: chinext-50-weekly',
          detail: '工作流 chinext-50-weekly · 必需数据缺失',
          node_id: 'reports',
          href: '#/reports',
          severity: 'danger',
          status: 'blocked_data',
          at: '2026-12-31T16:00:00Z',
        },
      ],
      outputs: [],
      freshness: [],
      evolution: [],
      guardrails: [],
      counts: { doing: 2, tasks: 0, issues: 2, blockers: 2, outputs: 0, freshness: 0, evolution: 0, guardrails: 0 },
    },
  };
  const cleanBrief = normalizeLiveBrief(dirtyTopology, []);
  const allText = [...cleanBrief.doing, ...cleanBrief.issues, ...cleanBrief.blockers]
    .map((x) => `${x.title} ${x.detail}`)
    .join('\n');
  assert.doesNotMatch(allText, /POST\s*\//);
  assert.doesNotMatch(allText, /HTTP\s*200/);
  assert.doesNotMatch(allText, /blocked_dependency/);
  assert.doesNotMatch(allText, /cnstock_archive_stale/);
  assert.doesNotMatch(allText, /状态\s*failed/i);
  assert.equal(cleanBrief.doing.length, 1, 'duplicate doing action for same node must deduplicate');
  assert.equal(cleanBrief.blockers.length, 1, 'duplicate chinext-50-weekly blockers must collapse into 1');
  assert.match(cleanBrief.blockers[0].title, /×2/);

  // v6 Masterpiece: 19 unique bespoke kinds, living internal health ratio, and real-only activity_ticks
  const all19Ids = [
    'datahub', 'local_store', 'knowledge', 'mcp_bridge',
    'dq_governance', 'veto_gate', 'automation_gate', 'rsi_datahub',
    'logic_os', 'fingpt', 'capabilities',
    'market', 'assets', 'intel', 'strategy_sim',
    'reports', 'delivery', 'rsi_research', 'operations',
  ];
  const distinctKinds = new Set(all19Ids.map((id) => getNodeBespokeKind({ id, stage: 'ingest', icon: 'box' })));
  assert.equal(distinctKinds.size, 19, 'all 19 global modules must map to 19 unique bespoke visual kinds');
  assert.equal(getNodeBespokeKind({ id: 'dh_prov_akshare', stage: 'd1', icon: 'server' }), 'provider_rack');

  const ratio86 = extractNodeHealthRatio(topology.nodes[0]);
  assert.ok(ratio86 && ratio86.pct >= 80 && ratio86.pct <= 85, `expected ~83% for 86/104, got ${JSON.stringify(ratio86)}`);
  const ratioCalm = extractNodeHealthRatio({ ...topology.nodes[1], status: 'ready', metrics: [] });
  assert.equal(ratioCalm, null, 'calm idle node without ratio metric must return null');

  assert.ok(Array.isArray(brief.activity_ticks), 'normalizeLiveBrief must always expose activity_ticks array');
  assert.ok(brief.activity_ticks.length >= 1, 'fresh business SSE event must appear in activity_ticks');

  // v10 Top-1%: hops, slow_edges, autonomy, computeBlastRadius, searchArchitectureEntities, muted issues storage
  const slowBrief = normalizeLiveBrief(topology, [
    {
      id: 'sse-slow-1',
      node_id: 'datahub',
      target_node_id: 'dq_governance',
      kind: 'http',
      method: 'POST',
      path: '/api/research/data/tools/get_index_quote/execute',
      status_code: 200,
      duration_ms: 4650,
      tone: 'info',
      title: 'POST get_index_quote',
      detail: '',
      at: freshNow,
    },
  ]);
  assert.ok(Array.isArray(slowBrief.slow_edges) && slowBrief.slow_edges.length >= 1, 'slow SSE >=2000ms must populate slow_edges');
  assert.equal(slowBrief.slow_edges[0].source, 'datahub');
  assert.ok(slowBrief.slow_edges[0].max_ms >= 4600);
  assert.ok(slowBrief.autonomy && typeof slowBrief.autonomy.pct === 'number' && slowBrief.autonomy.manual_gate >= 1);
  assert.ok(Array.isArray(slowBrief.activity_ticks[0]?.hops) && slowBrief.activity_ticks[0].hops.length >= 2);

  const blast = computeBlastRadius('datahub', topology, slowBrief);
  assert.equal(blast.sourceNodeId, 'datahub');
  assert.equal(blast.directIds.has('dq_governance'), true);
  assert.equal(blast.indirectIds.has('reports'), true);
  assert.equal(blast.directIds.has('datahub'), false);
  assert.equal(blast.indirectIds.has('dq_governance'), false);
  assert.ok(blast.edgeIds.has('dh__dq') && blast.edgeIds.has('dq__rep'));
  assert.ok(blast.affectedBlockers >= 1);
  assert.ok(blast.summary.length > 0);

  const memStore = new Map();
  const fakeStorage = {
    getItem: (k) => (memStore.has(k) ? memStore.get(k) : null),
    setItem: (k, v) => memStore.set(k, String(v)),
  };
  saveMutedIssueIds(['issue-a', 'issue-b'], fakeStorage);
  assert.deepEqual(readMutedIssueIds(fakeStorage), ['issue-a', 'issue-b']);

  const searchHits = searchArchitectureEntities('DataHub', topology, slowBrief);
  assert.ok(searchHits.length >= 1 && searchHits.some((h) => h.nodeId === 'datahub'));
  const fileHits = searchArchitectureEntities('governance.py', topology, slowBrief);
  assert.ok(fileHits.some((h) => h.kind === 'file' && h.nodeId === 'dq_governance'));
});
