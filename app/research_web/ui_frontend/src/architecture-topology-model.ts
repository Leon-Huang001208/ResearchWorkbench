import { withBase } from './AccountHistoryWorkspace';

export type ArchitectureStageId = string;
export type ArchitectureAutomationMode = 'auto' | 'hybrid' | 'manual_gate';
export type ArchitectureNodeStatus = 'active' | 'ready' | 'warning' | 'blocked' | 'idle';
export type ArchitectureEdgeKind = 'dataflow' | 'code_import' | 'rsi_feedback';
export type ArchitectureMetricTone = 'neutral' | 'info' | 'success' | 'warning' | 'danger';
export type ArchitectureZoomLevel = 'macro' | 'full' | 'internal';
export type NodeVisualArchetype =
  | 'silo'
  | 'lake'
  | 'bridge'
  | 'gate'
  | 'brain'
  | 'orchestrator'
  | 'terminal'
  | 'radar'
  | 'factory'
  | 'loop'
  | 'provider'
  | 'module';
export type NodeVisualScale = 'hero' | 'standard' | 'satellite';

export interface ArchitectureStage {
  id: ArchitectureStageId;
  code: string;
  title: string;
  subtitle: string;
  order: number;
}

export interface ArchitectureRouteItem {
  path: string;
  methods: string[];
  module: string;
  name: string;
}

export interface ArchitectureFileItem {
  path: string;
  lines: number;
}

export interface ArchitectureMetricItem {
  label: string;
  value: string;
  tone: ArchitectureMetricTone;
}

export interface ArchitectureNode {
  id: string;
  stage: ArchitectureStageId;
  title: string;
  short_title: string;
  icon: string;
  href: string;
  summary: string;
  automation_mode: ArchitectureAutomationMode;
  status: ArchitectureNodeStatus;
  discovered: boolean;
  route_count: number;
  routes: ArchitectureRouteItem[];
  file_count: number;
  line_count: number;
  backend_files: ArchitectureFileItem[];
  frontend_files: string[];
  storage_targets: string[];
  metrics: ArchitectureMetricItem[];
  member_node_ids?: string[];
  archetype?: NodeVisualArchetype;
  visual_scale?: NodeVisualScale;
}

export type ArchitectureEdgeChannel = 'data' | 'control' | 'rsi';

export interface ArchitectureEdge {
  id: string;
  source: string;
  target: string;
  kind: ArchitectureEdgeKind;
  label: string;
  ast_imports: number;
  verified_by_ast: boolean;
  active: boolean;
  channel?: ArchitectureEdgeChannel;
}

export interface ArchitectureRecentEvent {
  id: string;
  node_id: string;
  target_node_id?: string;
  kind: string;
  method?: string;
  path?: string;
  status_code?: number;
  duration_ms?: number;
  tone: ArchitectureMetricTone;
  title: string;
  detail: string;
  at: string;
  hops?: string[];
}

export function architectureFlowStreamUrl(): string {
  return withBase('/api/research/operations/architecture-flow/stream');
}

export async function triggerLiveArchitectureProbe(): Promise<void> {
  const user = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  const headers: Record<string, string> = {};
  if (user) headers['X-RWB-Page-User'] = user;
  // Fire 3 real read-only probes across L1/L4/L5 so the SSE middleware emits genuine cross-layer pulses.
  const endpoints = [
    '/api/research/data/catalog',
    '/api/research/report-workflows',
    '/api/research/fingpt-harness/sessions?limit=4',
  ];
  await Promise.allSettled(
    endpoints.map((ep) =>
      fetch(withBase(ep), {
        method: 'GET',
        credentials: 'same-origin',
        cache: 'no-store',
        headers,
      }),
    ),
  );
}

export interface ArchitectureRuntimeCounters {
  data_sources_callable: number;
  data_sources_total: number;
  data_sources_failing: number;
  sessions_running: number;
  sessions_total: number;
  workflows_running: number;
  workflows_awaiting_review: number;
  workflows_blocked: number;
  workflows_total: number;
  automation_events_total: number;
  automation_events_failed: number;
  rsi_pending_proposals: number;
  rsi_active_rules: number;
}

export interface ArchitectureBriefQuickAction {
  kind: 'probe_datahub' | 'open_route' | 'ask_fingpt';
  label: string;
}

export interface ArchitectureLiveBriefItem {
  id: string;
  title: string;
  detail: string;
  node_id: string;
  href: string;
  severity: 'info' | 'success' | 'warning' | 'danger';
  status: string;
  at?: string;
  quick_action?: ArchitectureBriefQuickAction;
}

export interface ArchitectureLiveBriefCounts {
  doing: number;
  tasks: number;
  issues: number;
  blockers: number;
  outputs: number;
  freshness: number;
  evolution: number;
  guardrails: number;
}

export interface ArchitectureActivityTick {
  id: string;
  at: string;
  node_id: string;
  label: string;
  tone: 'success' | 'warning' | 'danger' | 'info';
  duration_ms?: number | null;
  hops?: string[];
}

export interface ArchitectureSlowEdge {
  source: string;
  target: string;
  max_ms: number;
  avg_ms: number;
  count: number;
}

export interface ArchitectureAutonomySummary {
  pct: number;
  auto: number;
  hybrid: number;
  manual_gate: number;
  remaining_gates: { node_id: string; title: string; reason: string }[];
}

export interface ArchitectureLiveBrief {
  doing: ArchitectureLiveBriefItem[];
  tasks: ArchitectureLiveBriefItem[];
  issues: ArchitectureLiveBriefItem[];
  blockers: ArchitectureLiveBriefItem[];
  outputs: ArchitectureLiveBriefItem[];
  freshness: ArchitectureLiveBriefItem[];
  evolution: ArchitectureLiveBriefItem[];
  guardrails: ArchitectureLiveBriefItem[];
  counts: ArchitectureLiveBriefCounts;
  activity_ticks?: ArchitectureActivityTick[];
  slow_edges?: ArchitectureSlowEdge[];
  autonomy?: ArchitectureAutonomySummary;
}

export interface ArchitectureTopologyPayload {
  schema: string;
  scope?: 'system' | 'module';
  parent_node?: {
    id: string;
    title: string;
    short_title: string;
    stage: string;
    href: string;
  } | null;
  generated_at: string;
  git_head: string | null;
  topology_hash: string;
  build_ms: number;
  summary: {
    total_nodes: number;
    discovered_nodes: number;
    total_routes: number;
    total_py_files: number;
    total_py_lines: number;
    total_edges: number;
    ast_verified_edges: number;
    rsi_feedback_edges: number;
    automation_readiness_pct: number;
    automation_breakdown: {
      auto: number;
      hybrid: number;
      manual_gate: number;
    };
    runtime: ArchitectureRuntimeCounters;
    active_witness_flags: Record<string, boolean>;
  };
  stages: ArchitectureStage[];
  nodes: ArchitectureNode[];
  edges: ArchitectureEdge[];
  recent_events: ArchitectureRecentEvent[];
  live_brief?: Partial<Omit<ArchitectureLiveBrief, 'counts'>> & {
    counts?: Partial<ArchitectureLiveBriefCounts>;
  };
}

export interface ArchitectureBaselineNodeDetail {
  title: string;
  short_title: string;
  stage: string;
  route_count: number;
  file_count: number;
  automation_mode: ArchitectureAutomationMode;
}

export interface ArchitectureBaselineSnapshot {
  saved_at: string;
  git_head: string | null;
  topology_hash: string;
  nodes: Record<
    string,
    {
      stage: string;
      route_count: number;
      file_count: number;
      automation_mode: string;
      title: string;
    }
  >;
  nodeDetails?: Record<string, ArchitectureBaselineNodeDetail>;
  edge_ids: string[];
}

export interface ArchitectureDiffChangeItem {
  kind: 'added_node' | 'changed_node' | 'removed_node' | 'added_edge';
  id: string;
  title: string;
  detail: string;
  stage?: string;
}

export interface ArchitectureDiffResult {
  hasBaseline: boolean;
  hasChanges: boolean;
  baselineSavedAt: string | null;
  baselineGitHead: string | null;
  addedNodeIds: Set<string>;
  changedNodeIds: Set<string>;
  removedNodeIds: string[];
  addedEdgeIds: Set<string>;
  removedEdgeIds: string[];
  nodeChangeReasons: Record<string, string[]>;
}

export interface DemoFlowScenario {
  id: string;
  title: string;
  subtitle: string;
  accentTone: 'accent' | 'success' | 'warning' | 'info';
  steps: readonly { nodeId: string; edgeId?: string; gateVerdict?: 'PASS' | 'HOLD' | 'AUTO' }[];
}

export const DEMO_FLOW_SCENARIOS: readonly DemoFlowScenario[] = [
  {
    id: 'research-rsi-loop',
    title: '全链路投研 → 研究 RSI 闭环',
    subtitle: 'DataHub 取数 → 市场/逻辑裁决 → 排雷验证门 → 策略模拟 → 研究 RSI 回流',
    accentTone: 'success',
    steps: [
      { nodeId: 'datahub' },
      { nodeId: 'market', edgeId: 'datahub__market__dataflow' },
      { nodeId: 'logic_os', edgeId: 'market__logic_os__dataflow' },
      { nodeId: 'veto_validation', edgeId: 'logic_os__veto_validation__dataflow', gateVerdict: 'PASS' },
      { nodeId: 'strategy', edgeId: 'veto_validation__strategy__dataflow' },
      { nodeId: 'rsi_research', edgeId: 'strategy__rsi_research__rsi_feedback', gateVerdict: 'HOLD' },
      { nodeId: 'logic_os', edgeId: 'rsi_research__logic_os__rsi_feedback' },
    ],
  },
  {
    id: 'datahub-rsi-auto',
    title: 'DataHub 摩擦采样 → 工具 RSI 自演化',
    subtitle: 'DataHub 报错采样 → 工具 RSI 提案重放 → 低风险规则自动回写 DataHub',
    accentTone: 'info',
    steps: [
      { nodeId: 'mcp_bridge' },
      { nodeId: 'datahub', edgeId: 'mcp_bridge__datahub__dataflow' },
      { nodeId: 'rsi_datahub', edgeId: 'datahub__rsi_datahub__rsi_feedback', gateVerdict: 'AUTO' },
      { nodeId: 'datahub', edgeId: 'rsi_datahub__datahub__rsi_feedback' },
    ],
  },
  {
    id: 'intel-report-delivery',
    title: '实时情报 → FinGPT 编排 → 报告审阅与外发',
    subtitle: '快讯入库 → FinGPT + Skill 路由 → 调度审批门 → 报告工厂 → 成果外发',
    accentTone: 'warning',
    steps: [
      { nodeId: 'datahub' },
      { nodeId: 'intel', edgeId: 'datahub__intel__dataflow' },
      { nodeId: 'fingpt', edgeId: 'intel__fingpt__dataflow' },
      { nodeId: 'automation_gate', edgeId: 'fingpt__automation_gate__dataflow', gateVerdict: 'HOLD' },
      { nodeId: 'reports', edgeId: 'automation_gate__reports__dataflow' },
      { nodeId: 'delivery', edgeId: 'reports__delivery__dataflow', gateVerdict: 'PASS' },
    ],
  },
];

const BASELINE_STORAGE_KEY = 'rwb.architecture.baseline.v1';

export function readArchitectureBaseline(
  storage: Pick<Storage, 'getItem'> | null | undefined = typeof window !== 'undefined' ? window.localStorage : null,
): ArchitectureBaselineSnapshot | null {
  if (!storage) return null;
  try {
    const raw = storage.getItem(BASELINE_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<ArchitectureBaselineSnapshot>;
    if (!parsed || typeof parsed.topology_hash !== 'string' || !parsed.nodes || !Array.isArray(parsed.edge_ids)) {
      return null;
    }
    return {
      saved_at: typeof parsed.saved_at === 'string' ? parsed.saved_at : new Date().toISOString(),
      git_head: typeof parsed.git_head === 'string' ? parsed.git_head : null,
      topology_hash: parsed.topology_hash,
      nodes: parsed.nodes,
      ...(parsed.nodeDetails && typeof parsed.nodeDetails === 'object' ? { nodeDetails: parsed.nodeDetails } : {}),
      edge_ids: parsed.edge_ids,
    };
  } catch {
    return null;
  }
}

export function createBaselineSnapshot(payload: ArchitectureTopologyPayload): ArchitectureBaselineSnapshot {
  const nodes: ArchitectureBaselineSnapshot['nodes'] = {};
  const nodeDetails: Record<string, ArchitectureBaselineNodeDetail> = {};
  for (const node of payload.nodes) {
    nodes[node.id] = {
      stage: node.stage,
      route_count: node.route_count,
      file_count: node.file_count,
      automation_mode: node.automation_mode,
      title: node.title,
    };
    nodeDetails[node.id] = {
      title: node.title,
      short_title: node.short_title || node.title,
      stage: node.stage,
      route_count: node.route_count,
      file_count: node.file_count,
      automation_mode: node.automation_mode,
    };
  }
  return {
    saved_at: new Date().toISOString(),
    git_head: payload.git_head,
    topology_hash: payload.topology_hash,
    nodes,
    nodeDetails,
    edge_ids: payload.edges.map((e) => e.id),
  };
}

export function saveArchitectureBaseline(
  payload: ArchitectureTopologyPayload,
  storage: Pick<Storage, 'setItem'> | null | undefined = typeof window !== 'undefined' ? window.localStorage : null,
): ArchitectureBaselineSnapshot {
  const snap = createBaselineSnapshot(payload);
  if (storage) {
    try {
      storage.setItem(BASELINE_STORAGE_KEY, JSON.stringify(snap));
    } catch {
      // Ignore quota / private mode storage errors
    }
  }
  return snap;
}

export function computeArchitectureDiff(
  current: ArchitectureTopologyPayload | null,
  baseline: ArchitectureBaselineSnapshot | null,
): ArchitectureDiffResult {
  const empty: ArchitectureDiffResult = {
    hasBaseline: Boolean(baseline),
    hasChanges: false,
    baselineSavedAt: baseline?.saved_at ?? null,
    baselineGitHead: baseline?.git_head ?? null,
    addedNodeIds: new Set(),
    changedNodeIds: new Set(),
    removedNodeIds: [],
    addedEdgeIds: new Set(),
    removedEdgeIds: [],
    nodeChangeReasons: {},
  };
  if (!current || !baseline) return empty;

  const currentNodeMap = new Map(current.nodes.map((n) => [n.id, n]));
  for (const node of current.nodes) {
    const prev = baseline.nodes[node.id];
    if (!prev) {
      empty.addedNodeIds.add(node.id);
      empty.nodeChangeReasons[node.id] = ['新增模块'];
      continue;
    }
    const reasons: string[] = [];
    if (prev.route_count !== node.route_count) {
      reasons.push(`路由 ${prev.route_count} → ${node.route_count}`);
    }
    if (prev.file_count !== node.file_count) {
      reasons.push(`源码文件 ${prev.file_count} → ${node.file_count}`);
    }
    if (prev.stage !== node.stage) {
      reasons.push(`层级 ${prev.stage} → ${node.stage}`);
    }
    if (prev.automation_mode !== node.automation_mode) {
      reasons.push(`自动化模式 ${prev.automation_mode} → ${node.automation_mode}`);
    }
    if (reasons.length > 0) {
      empty.changedNodeIds.add(node.id);
      empty.nodeChangeReasons[node.id] = reasons;
    }
  }
  for (const prevId of Object.keys(baseline.nodes)) {
    if (!currentNodeMap.has(prevId)) {
      empty.removedNodeIds.push(prevId);
    }
  }

  const prevEdgeSet = new Set(baseline.edge_ids);
  const currEdgeSet = new Set(current.edges.map((e) => e.id));
  for (const edge of current.edges) {
    if (!prevEdgeSet.has(edge.id)) {
      empty.addedEdgeIds.add(edge.id);
    }
  }
  for (const prevEdgeId of baseline.edge_ids) {
    if (!currEdgeSet.has(prevEdgeId)) {
      empty.removedEdgeIds.push(prevEdgeId);
    }
  }

  empty.hasChanges =
    empty.addedNodeIds.size > 0 ||
    empty.changedNodeIds.size > 0 ||
    empty.removedNodeIds.length > 0 ||
    empty.addedEdgeIds.size > 0 ||
    empty.removedEdgeIds.length > 0;

  return empty;
}

export async function fetchArchitectureTopology(signal?: AbortSignal): Promise<ArchitectureTopologyPayload> {
  const url = withBase('/api/research/operations/architecture-topology');
  const user = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  const headers: Record<string, string> = {};
  if (user) headers['X-RWB-Page-User'] = user;
  const response = await fetch(url, {
    method: 'GET',
    credentials: 'same-origin',
    cache: 'no-store',
    headers,
    signal,
  });
  if (!response.ok) {
    throw new Error(`架构拓扑读取失败 (HTTP ${response.status})`);
  }
  const data = (await response.json()) as ArchitectureTopologyPayload;
  if (!data || !Array.isArray(data.nodes) || !Array.isArray(data.stages)) {
    throw new Error('架构拓扑返回格式异常');
  }
  return data;
}

export async function fetchModuleInternalTopology(
  nodeId: string,
  signal?: AbortSignal,
): Promise<ArchitectureTopologyPayload> {
  const url = withBase(`/api/research/operations/architecture-topology/module/${encodeURIComponent(nodeId)}`);
  const user = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  const headers: Record<string, string> = {};
  if (user) headers['X-RWB-Page-User'] = user;

  let response: Response;
  try {
    response = await fetch(url, {
      method: 'GET',
      credentials: 'same-origin',
      cache: 'no-store',
      headers,
      signal,
    });
  } catch (err) {
    if (signal?.aborted || (err instanceof DOMException && err.name === 'AbortError')) {
      throw err;
    }
    throw new Error('无法连接到后端架构服务，请确认服务已启动后重试');
  }

  if (!response.ok) {
    if (response.status === 404) {
      throw new Error(`未找到模块「${nodeId}」的内部架构视图`);
    }
    if (response.status === 502 || response.status === 503 || response.status === 504) {
      throw new Error('架构自省服务正在重启或暂不可用，请稍后重试');
    }
    if (response.status === 401 || response.status === 403) {
      throw new Error('当前会话暂不可读取模块内部架构，请刷新后重试');
    }
    throw new Error('模块内部架构暂时无法加载，请稍后重试');
  }

  let data: ArchitectureTopologyPayload;
  try {
    data = (await response.json()) as ArchitectureTopologyPayload;
  } catch {
    throw new Error('模块内部架构返回格式异常，请稍后重试');
  }

  if (!data || !Array.isArray(data.nodes) || !Array.isArray(data.stages)) {
    throw new Error('模块内部架构数据不完整，请稍后重试');
  }
  return data;
}

const NODE_ARCHETYPE_BY_ID: Readonly<Record<string, NodeVisualArchetype>> = {
  // Global 19 modules (+ compatible aliases)
  datahub: 'silo',
  local_store: 'lake',
  knowledge: 'lake',
  mcp_bridge: 'bridge',
  dq_governance: 'gate',
  veto_validation: 'gate',
  veto_gate: 'gate',
  automation_gate: 'gate',
  rsi_datahub: 'loop',
  logic_os: 'brain',
  fingpt: 'orchestrator',
  capabilities: 'orchestrator',
  market: 'terminal',
  assets: 'terminal',
  intel: 'radar',
  strategy: 'radar',
  strategy_sim: 'radar',
  reports: 'factory',
  delivery: 'factory',
  rsi_research: 'loop',
  operations: 'loop',

  // L0 Macro 9 hubs
  macro_datahub: 'silo',
  macro_knowledge_lake: 'lake',
  macro_governance: 'gate',
  macro_logic: 'brain',
  macro_fingpt: 'orchestrator',
  macro_terminals: 'terminal',
  macro_intel_strategy: 'radar',
  macro_reports: 'factory',
  macro_rsi: 'loop',

  // L2 DataHub internal 13 subnodes
  dh_prov_commercial: 'provider',
  dh_prov_gj_mysql: 'provider',
  dh_prov_public: 'provider',
  dh_prov_mcp_intel: 'provider',
  dh_warehouse: 'lake',
  dh_snapshots: 'lake',
  dh_bridge: 'bridge',
  dh_core: 'orchestrator',
  dh_broker_engine: 'orchestrator',
  dh_connections: 'radar',
  dh_gov_rsi_routes: 'loop',
  dh_http_routes: 'terminal',
  dh_contracts: 'module',
};

const ICON_ARCHETYPE_FALLBACK: Readonly<Record<string, NodeVisualArchetype>> = {
  database: 'silo',
  layers: 'lake',
  archive: 'lake',
  book: 'lake',
  plug: 'bridge',
  shield: 'gate',
  lock: 'gate',
  calendarClock: 'gate',
  network: 'brain',
  chat: 'orchestrator',
  grid: 'orchestrator',
  cpu: 'orchestrator',
  globe: 'terminal',
  candles: 'terminal',
  radar: 'radar',
  flask: 'radar',
  key: 'radar',
  document: 'factory',
  send: 'factory',
  spark: 'loop',
  zap: 'loop',
  gauge: 'loop',
  table: 'provider',
};

const HERO_NODE_IDS: ReadonlySet<string> = new Set([
  'datahub',
  'logic_os',
  'fingpt',
  'reports',
  'rsi_research',
  'macro_datahub',
  'macro_logic',
  'macro_fingpt',
  'macro_reports',
  'macro_rsi',
  'macro_governance',
  'dh_core',
  'dh_broker_engine',
]);

const SATELLITE_NODE_IDS: ReadonlySet<string> = new Set([
  'delivery',
  'operations',
  'capabilities',
  'mcp_bridge',
  'knowledge',
  'dh_bridge',
  'dh_contracts',
]);

export function getNodeVisualArchetype(
  node: Pick<ArchitectureNode, 'id' | 'stage' | 'icon' | 'archetype'>,
): NodeVisualArchetype {
  if (node.archetype) return node.archetype;
  const direct = NODE_ARCHETYPE_BY_ID[node.id];
  if (direct) return direct;
  if (node.id.startsWith('dh_prov_')) return 'provider';

  const byIcon = ICON_ARCHETYPE_FALLBACK[node.icon];
  if (byIcon) return byIcon;

  switch (node.stage) {
    case 'dh_providers':
      return 'provider';
    case 'data_foundation':
    case 'ingest':
    case 'dh_storage':
    case 'mod_storage':
      return 'lake';
    case 'compute_gate':
    case 'compute':
      return 'gate';
    case 'dh_broker':
    case 'mod_service':
      return 'orchestrator';
    default:
      return 'module';
  }
}

export type NodeGravityTier = 'anchor' | 'core' | 'flank';

const ANCHOR_NODE_IDS: ReadonlySet<string> = new Set([
  'datahub',
  'logic_os',
  'fingpt',
  'reports',
  'rsi_research',
  'dh_core',
  'dh_broker_engine',
  'macro_datahub',
  'macro_logic',
  'macro_fingpt',
  'macro_reports',
  'macro_rsi',
]);

const CORE_NODE_IDS: ReadonlySet<string> = new Set([
  'dq_governance',
  'market',
  'assets',
  'intel',
  'strategy',
  'strategy_sim',
  'local_store',
  'dh_http_routes',
  'dh_snapshots',
  'dh_warehouse',
  'macro_governance',
  'macro_terminals',
  'macro_intel_strategy',
  'macro_knowledge_lake',
]);

export function getNodeVisualScale(node: Pick<ArchitectureNode, 'id' | 'visual_scale'>): NodeVisualScale {
  if (node.visual_scale) return node.visual_scale;
  if (HERO_NODE_IDS.has(node.id)) return 'hero';
  if (SATELLITE_NODE_IDS.has(node.id)) return 'satellite';
  return 'standard';
}

export type NodeBespokeKind =
  | 'datahub_silo'
  | 'pit_vault'
  | 'wiki_library'
  | 'mcp_bridge'
  | 'dq_checkpoint'
  | 'veto_shield'
  | 'scheduler_clock'
  | 'tool_rsi_gear'
  | 'logic_crystal'
  | 'fingpt_cluster'
  | 'skill_matrix'
  | 'market_board'
  | 'asset_terminal'
  | 'intel_radar'
  | 'strategy_lab'
  | 'report_press'
  | 'delivery_beacon'
  | 'research_rsi_orbit'
  | 'ops_gauge'
  | 'provider_rack'
  | 'generic_unit';

const NODE_BESPOKE_BY_ID: Readonly<Record<string, NodeBespokeKind>> = {
  // All 19 distinct global RWB modules (+ compatible aliases)
  datahub: 'datahub_silo',
  local_store: 'pit_vault',
  knowledge: 'wiki_library',
  mcp_bridge: 'mcp_bridge',
  dq_governance: 'dq_checkpoint',
  veto_validation: 'veto_shield',
  veto_gate: 'veto_shield',
  automation_gate: 'scheduler_clock',
  rsi_datahub: 'tool_rsi_gear',
  logic_os: 'logic_crystal',
  fingpt: 'fingpt_cluster',
  capabilities: 'skill_matrix',
  market: 'market_board',
  assets: 'asset_terminal',
  intel: 'intel_radar',
  strategy: 'strategy_lab',
  strategy_sim: 'strategy_lab',
  reports: 'report_press',
  delivery: 'delivery_beacon',
  rsi_research: 'research_rsi_orbit',
  operations: 'ops_gauge',

  // Macro 9 hubs
  macro_datahub: 'datahub_silo',
  macro_knowledge_lake: 'pit_vault',
  macro_governance: 'dq_checkpoint',
  macro_logic: 'logic_crystal',
  macro_fingpt: 'fingpt_cluster',
  macro_terminals: 'market_board',
  macro_intel_strategy: 'intel_radar',
  macro_reports: 'report_press',
  macro_rsi: 'research_rsi_orbit',

  // DataHub 13 internal subnodes
  dh_prov_commercial: 'provider_rack',
  dh_prov_gj_mysql: 'provider_rack',
  dh_prov_public: 'provider_rack',
  dh_prov_mcp_intel: 'provider_rack',
  dh_warehouse: 'pit_vault',
  dh_snapshots: 'wiki_library',
  dh_bridge: 'mcp_bridge',
  dh_core: 'fingpt_cluster',
  dh_broker_engine: 'datahub_silo',
  dh_connections: 'intel_radar',
  dh_gov_rsi_routes: 'tool_rsi_gear',
  dh_http_routes: 'delivery_beacon',
  dh_contracts: 'dq_checkpoint',
};

const ICON_BESPOKE_FALLBACK: Readonly<Record<string, NodeBespokeKind>> = {
  database: 'datahub_silo',
  layers: 'pit_vault',
  book: 'wiki_library',
  archive: 'wiki_library',
  plug: 'mcp_bridge',
  shield: 'dq_checkpoint',
  lock: 'veto_shield',
  calendarClock: 'scheduler_clock',
  zap: 'tool_rsi_gear',
  network: 'logic_crystal',
  chat: 'fingpt_cluster',
  cpu: 'fingpt_cluster',
  grid: 'skill_matrix',
  globe: 'market_board',
  candles: 'asset_terminal',
  radar: 'intel_radar',
  key: 'intel_radar',
  flask: 'strategy_lab',
  document: 'report_press',
  fileText: 'report_press',
  send: 'delivery_beacon',
  spark: 'research_rsi_orbit',
  sparkles: 'research_rsi_orbit',
  gauge: 'ops_gauge',
  table: 'provider_rack',
  server: 'provider_rack',
};

export function getNodeBespokeKind(
  node: Pick<ArchitectureNode, 'id' | 'stage' | 'icon' | 'archetype'>,
): NodeBespokeKind {
  const direct = NODE_BESPOKE_BY_ID[node.id];
  if (direct) return direct;
  if (node.id.startsWith('dh_prov_')) return 'provider_rack';

  const byIcon = ICON_BESPOKE_FALLBACK[node.icon];
  if (byIcon) return byIcon;

  switch (node.stage) {
    case 'dh_providers':
      return 'provider_rack';
    case 'dh_storage':
    case 'mod_storage':
    case 'data_foundation':
      return 'pit_vault';
    case 'compute_gate':
      return 'dq_checkpoint';
    case 'dh_broker':
    case 'mod_service':
      return 'fingpt_cluster';
    default:
      return 'generic_unit';
  }
}

export interface NodeHealthRatio {
  pct: number;
  label: string;
  tone: 'success' | 'warning' | 'danger' | 'neutral';
}

export function extractNodeHealthRatio(node: ArchitectureNode): NodeHealthRatio | null {
  for (const metric of node.metrics) {
    const val = (metric.value || '').trim();
    const ratioMatch = val.match(/(\d+(?:\.\d+)?)\s*\/\s*(\d+(?:\.\d+)?)/);
    if (ratioMatch) {
      const num = Number(ratioMatch[1]);
      const den = Number(ratioMatch[2]);
      if (Number.isFinite(num) && Number.isFinite(den) && den > 0) {
        const pct = Math.max(0, Math.min(100, Math.round((num / den) * 100)));
        let tone: NodeHealthRatio['tone'] = 'neutral';
        if (node.status === 'blocked' || metric.tone === 'danger' || pct < 50) {
          tone = 'danger';
        } else if (metric.tone === 'warning' || (pct < 95 && metric.tone !== 'success')) {
          tone = 'warning';
        } else {
          tone = 'success';
        }
        return { pct, label: `${ratioMatch[1]}/${ratioMatch[2]}`, tone };
      }
    }

    const pctMatch = val.match(/^(\d+(?:\.\d+)?)%$/);
    if (pctMatch) {
      const pct = Math.max(0, Math.min(100, Math.round(Number(pctMatch[1]))));
      const tone: NodeHealthRatio['tone'] =
        metric.tone === 'danger'
          ? 'danger'
          : metric.tone === 'warning'
            ? 'warning'
            : metric.tone === 'success'
              ? 'success'
              : 'neutral';
      return { pct, label: `${pct}%`, tone };
    }
  }

  if (node.status === 'blocked') {
    return { pct: 25, label: '阻塞', tone: 'danger' };
  }
  if (node.status === 'warning') {
    return { pct: 68, label: '异常', tone: 'warning' };
  }
  if (node.status === 'active') {
    return { pct: 100, label: '运行', tone: 'success' };
  }
  return null;
}

export function getNodeGravityTier(node: Pick<ArchitectureNode, 'id' | 'visual_scale'>): NodeGravityTier {
  if (ANCHOR_NODE_IDS.has(node.id)) return 'anchor';
  if (CORE_NODE_IDS.has(node.id)) return 'core';
  if (node.visual_scale === 'hero') return 'anchor';
  return 'flank';
}

interface MacroHubSpec {
  id: string;
  layerCode: 'L5' | 'L4' | 'L3' | 'L2' | 'L1';
  stageAliases: readonly string[];
  fallbackStage: string;
  title: string;
  short_title: string;
  defaultIcon: string;
  archetype: NodeVisualArchetype;
  visual_scale: NodeVisualScale;
  memberIds: readonly string[];
}

const MACRO_HUB_SPECS: readonly MacroHubSpec[] = [
  {
    id: 'macro_reports',
    layerCode: 'L5',
    stageAliases: ['delivery_rsi', 'deliver'],
    fallbackStage: 'delivery_rsi',
    title: '报告与分发',
    short_title: '报告与分发',
    defaultIcon: 'document',
    archetype: 'factory',
    visual_scale: 'hero',
    memberIds: ['reports', 'delivery'],
  },
  {
    id: 'macro_rsi',
    layerCode: 'L5',
    stageAliases: ['delivery_rsi', 'deliver'],
    fallbackStage: 'delivery_rsi',
    title: 'RSI 自进化闭环',
    short_title: 'RSI 自进化',
    defaultIcon: 'spark',
    archetype: 'loop',
    visual_scale: 'hero',
    memberIds: ['rsi_research', 'rsi_datahub', 'operations'],
  },
  {
    id: 'macro_terminals',
    layerCode: 'L4',
    stageAliases: ['apps', 'decide'],
    fallbackStage: 'apps',
    title: '行情与资产终端',
    short_title: '行情与资产',
    defaultIcon: 'candles',
    archetype: 'terminal',
    visual_scale: 'standard',
    memberIds: ['market', 'assets'],
  },
  {
    id: 'macro_intel_strategy',
    layerCode: 'L4',
    stageAliases: ['apps', 'decide'],
    fallbackStage: 'apps',
    title: '情报与策略模拟',
    short_title: '情报与策略',
    defaultIcon: 'radar',
    archetype: 'radar',
    visual_scale: 'standard',
    memberIds: ['intel', 'strategy', 'strategy_sim'],
  },
  {
    id: 'macro_logic',
    layerCode: 'L3',
    stageAliases: ['intelligence', 'think'],
    fallbackStage: 'intelligence',
    title: 'Logic OS 逻辑中枢',
    short_title: 'Logic OS',
    defaultIcon: 'network',
    archetype: 'brain',
    visual_scale: 'hero',
    memberIds: ['logic_os'],
  },
  {
    id: 'macro_fingpt',
    layerCode: 'L3',
    stageAliases: ['intelligence', 'think'],
    fallbackStage: 'intelligence',
    title: 'FinGPT 编排中枢',
    short_title: 'FinGPT 编排',
    defaultIcon: 'chat',
    archetype: 'orchestrator',
    visual_scale: 'hero',
    memberIds: ['fingpt', 'capabilities'],
  },
  {
    id: 'macro_governance',
    layerCode: 'L2',
    stageAliases: ['compute_gate', 'compute'],
    fallbackStage: 'compute_gate',
    title: '风控与审批闸门',
    short_title: '风控与审批门',
    defaultIcon: 'shield',
    archetype: 'gate',
    visual_scale: 'hero',
    memberIds: ['dq_governance', 'veto_validation', 'veto_gate', 'automation_gate'],
  },
  {
    id: 'macro_datahub',
    layerCode: 'L1',
    stageAliases: ['data_foundation', 'ingest'],
    fallbackStage: 'data_foundation',
    title: 'DataHub 多源中枢',
    short_title: 'DataHub 中枢',
    defaultIcon: 'database',
    archetype: 'silo',
    visual_scale: 'hero',
    memberIds: ['datahub'],
  },
  {
    id: 'macro_knowledge_lake',
    layerCode: 'L1',
    stageAliases: ['data_foundation', 'ingest'],
    fallbackStage: 'data_foundation',
    title: 'PIT 湖、知识库与桥接',
    short_title: 'PIT 湖与桥接',
    defaultIcon: 'layers',
    archetype: 'lake',
    visual_scale: 'standard',
    memberIds: ['local_store', 'knowledge', 'mcp_bridge'],
  },
];

const STATUS_SEVERITY: Readonly<Record<ArchitectureNodeStatus, number>> = {
  blocked: 5,
  warning: 4,
  active: 3,
  ready: 2,
  idle: 1,
};

const AUTOMATION_STRICTNESS: Readonly<Record<ArchitectureAutomationMode, number>> = {
  manual_gate: 3,
  hybrid: 2,
  auto: 1,
};

const METRIC_TONE_PRIORITY: Readonly<Record<ArchitectureMetricTone, number>> = {
  danger: 5,
  warning: 4,
  success: 3,
  info: 2,
  neutral: 1,
};

const NODE_ID_ALIASES: Readonly<Record<string, string>> = {
  veto_gate: 'veto_validation',
  veto_validation: 'veto_gate',
  strategy_sim: 'strategy',
  strategy: 'strategy_sim',
};

function resolveStageIdForHub(spec: MacroHubSpec, stages: readonly ArchitectureStage[]): ArchitectureStageId {
  const byCode = stages.find((s) => s.code.toUpperCase() === spec.layerCode);
  if (byCode) return byCode.id;
  for (const alias of spec.stageAliases) {
    const byId = stages.find((s) => s.id === alias);
    if (byId) return byId.id;
  }
  return spec.fallbackStage;
}

function aggregateHubStatus(members: readonly ArchitectureNode[]): ArchitectureNodeStatus {
  let worst: ArchitectureNodeStatus = 'idle';
  for (const member of members) {
    if (STATUS_SEVERITY[member.status] > STATUS_SEVERITY[worst]) {
      worst = member.status;
    }
  }
  return worst;
}

function aggregateHubAutomation(members: readonly ArchitectureNode[]): ArchitectureAutomationMode {
  let strictest: ArchitectureAutomationMode = 'auto';
  for (const member of members) {
    if (AUTOMATION_STRICTNESS[member.automation_mode] > AUTOMATION_STRICTNESS[strictest]) {
      strictest = member.automation_mode;
    }
  }
  return strictest;
}

const STRUCTURAL_METRIC_LABEL_RE = /^(?:路由|源码|文件|代码|聚合模块|模块)$/;
const OPERATIONAL_METRIC_LABEL_RE =
  /(?:数据阻塞|待审阅|活跃会话|可用源|异常|待审批|失败|阻塞|提案|摩擦|告警|运行|执行|排队|待决|待办|探针)/;

function isOperationalMetric(metric: ArchitectureMetricItem): boolean {
  const label = (metric.label || '').trim();
  if (!label || STRUCTURAL_METRIC_LABEL_RE.test(label)) return false;
  if (OPERATIONAL_METRIC_LABEL_RE.test(label)) return true;
  return metric.tone === 'danger' || metric.tone === 'warning' || metric.tone === 'success';
}

function metricOperationalScore(metric: ArchitectureMetricItem): number {
  const toneScore = METRIC_TONE_PRIORITY[metric.tone] * 10;
  const keywordBonus = OPERATIONAL_METRIC_LABEL_RE.test(metric.label) ? 5 : 0;
  return toneScore + keywordBonus;
}

function aggregateHubMetrics(members: readonly ArchitectureNode[]): ArchitectureMetricItem[] {
  const highlighted: ArchitectureMetricItem[] = [];
  const seenKeys = new Set<string>();
  const allOperational = members
    .flatMap((m) => m.metrics)
    .filter(isOperationalMetric)
    .sort((a, b) => metricOperationalScore(b) - metricOperationalScore(a));

  for (const metric of allOperational) {
    if (highlighted.length >= 2) break;
    const key = `${metric.label}:${metric.value}`;
    if (seenKeys.has(key)) continue;
    seenKeys.add(key);
    highlighted.push(metric);
  }

  return highlighted;
}

export function resolveMacroNodeId(rawNodeId: string, macroTopology: ArchitectureTopologyPayload): string {
  if (!rawNodeId) return rawNodeId;
  for (const node of macroTopology.nodes) {
    if (node.id === rawNodeId) return node.id;
  }
  const alias = NODE_ID_ALIASES[rawNodeId];
  for (const node of macroTopology.nodes) {
    if (node.member_node_ids?.includes(rawNodeId)) {
      return node.id;
    }
    if (alias && node.member_node_ids?.includes(alias)) {
      return node.id;
    }
  }
  return rawNodeId;
}

export function buildMacroHubTopology(full: ArchitectureTopologyPayload): ArchitectureTopologyPayload {
  const nodeById = new Map<string, ArchitectureNode>(full.nodes.map((n) => [n.id, n]));
  const assignedMemberIds = new Set<string>();
  const memberToMacroId = new Map<string, string>();
  const macroNodes: ArchitectureNode[] = [];

  for (const spec of MACRO_HUB_SPECS) {
    const members: ArchitectureNode[] = [];
    for (const memberId of spec.memberIds) {
      const found = nodeById.get(memberId);
      if (found && !assignedMemberIds.has(found.id)) {
        members.push(found);
        assignedMemberIds.add(found.id);
        memberToMacroId.set(found.id, spec.id);
      }
    }
    if (members.length === 0) continue;

    const primary = members[0];
    const routeSeen = new Set<string>();
    const mergedRoutes: ArchitectureRouteItem[] = [];
    const fileMap = new Map<string, ArchitectureFileItem>();
    const frontendSet = new Set<string>();
    const storageSet = new Set<string>();
    let totalRouteCount = 0;
    let totalFileCount = 0;
    let totalLineCount = 0;

    for (const m of members) {
      totalRouteCount += m.route_count;
      totalFileCount += m.file_count;
      totalLineCount += m.line_count;
      for (const route of m.routes) {
        const key = `${route.methods.join(',')} ${route.path}`;
        if (!routeSeen.has(key)) {
          routeSeen.add(key);
          mergedRoutes.push(route);
        }
      }
      for (const file of m.backend_files) {
        const existing = fileMap.get(file.path);
        if (!existing || file.lines > existing.lines) {
          fileMap.set(file.path, file);
        }
      }
      for (const fe of m.frontend_files) frontendSet.add(fe);
      for (const target of m.storage_targets) storageSet.add(target);
    }

    const mergedBackendFiles = Array.from(fileMap.values()).sort((a, b) => b.lines - a.lines);
    const summary =
      members.length === 1
        ? primary.summary
        : `聚合 ${members.map((m) => m.short_title).join(' · ')}。${primary.summary}`;

    macroNodes.push({
      id: spec.id,
      stage: resolveStageIdForHub(spec, full.stages),
      title: spec.title,
      short_title: spec.short_title,
      icon: primary.icon || spec.defaultIcon,
      href: primary.href,
      summary,
      automation_mode: aggregateHubAutomation(members),
      status: aggregateHubStatus(members),
      discovered: members.some((m) => m.discovered),
      route_count: totalRouteCount,
      routes: mergedRoutes,
      file_count: totalFileCount,
      line_count: totalLineCount,
      backend_files: mergedBackendFiles,
      frontend_files: Array.from(frontendSet),
      storage_targets: Array.from(storageSet),
      metrics: aggregateHubMetrics(members),
      member_node_ids: members.map((m) => m.id),
      archetype: spec.archetype,
      visual_scale: spec.visual_scale,
    });
  }

  // Keep any newly auto-discovered or unmapped module visible as its own node in its stage
  for (const node of full.nodes) {
    if (assignedMemberIds.has(node.id)) continue;
    memberToMacroId.set(node.id, node.id);
    macroNodes.push({
      ...node,
      member_node_ids: [node.id],
      archetype: getNodeVisualArchetype(node),
      visual_scale: getNodeVisualScale(node),
    });
  }

  const macroNodeIdSet = new Set(macroNodes.map((n) => n.id));
  const edgeAccumulator = new Map<
    string,
    {
      edge: ArchitectureEdge;
      labels: string[];
    }
  >();

  for (const edge of full.edges) {
    if (edge.kind !== 'dataflow' && edge.kind !== 'rsi_feedback') {
      continue;
    }
    const source = memberToMacroId.get(edge.source) ?? edge.source;
    const target = memberToMacroId.get(edge.target) ?? edge.target;
    if (source === target) continue;
    if (!macroNodeIdSet.has(source) || !macroNodeIdSet.has(target)) continue;

    const id = `${source}__${target}__${edge.kind}`;
    const existing = edgeAccumulator.get(id);
    if (!existing) {
      edgeAccumulator.set(id, {
        edge: {
          id,
          source,
          target,
          kind: edge.kind,
          label: edge.label,
          ast_imports: edge.ast_imports,
          verified_by_ast: edge.verified_by_ast,
          active: edge.active,
        },
        labels: edge.label ? [edge.label] : [],
      });
    } else {
      existing.edge.ast_imports += edge.ast_imports;
      existing.edge.verified_by_ast = existing.edge.verified_by_ast || edge.verified_by_ast;
      existing.edge.active = existing.edge.active || edge.active;
      if (edge.label && !existing.labels.includes(edge.label)) {
        existing.labels.push(edge.label);
      }
    }
  }

  const macroEdges: ArchitectureEdge[] = Array.from(edgeAccumulator.values()).map(({ edge, labels }) => {
    let label = edge.label;
    if (labels.length === 2) {
      label = `${labels[0]} · ${labels[1]}`;
    } else if (labels.length > 2) {
      label = `${labels[0]} 等 ${labels.length} 条主链路`;
    }
    return { ...edge, label };
  });

  const autoCount = macroNodes.filter((n) => n.automation_mode === 'auto').length;
  const hybridCount = macroNodes.filter((n) => n.automation_mode === 'hybrid').length;
  const manualCount = macroNodes.filter((n) => n.automation_mode === 'manual_gate').length;
  const autoReadinessPct = Math.round(((autoCount + 0.5 * hybridCount) / Math.max(macroNodes.length, 1)) * 100);

  const macroPayload: ArchitectureTopologyPayload = {
    ...full,
    summary: {
      ...full.summary,
      total_nodes: macroNodes.length,
      discovered_nodes: macroNodes.filter((n) => n.discovered).length,
      total_edges: macroEdges.length,
      ast_verified_edges: macroEdges.filter((e) => e.verified_by_ast).length,
      rsi_feedback_edges: macroEdges.filter((e) => e.kind === 'rsi_feedback').length,
      automation_readiness_pct: autoReadinessPct,
      automation_breakdown: {
        auto: autoCount,
        hybrid: hybridCount,
        manual_gate: manualCount,
      },
    },
    nodes: macroNodes,
    edges: macroEdges,
    recent_events: full.recent_events,
  };

  macroPayload.recent_events = full.recent_events.map((ev) => ({
    ...ev,
    node_id: resolveMacroNodeId(ev.node_id, macroPayload),
    target_node_id: ev.target_node_id ? resolveMacroNodeId(ev.target_node_id, macroPayload) : undefined,
  }));

  return macroPayload;
}

export function automationModeLabel(mode: ArchitectureAutomationMode): string {
  if (mode === 'auto') return '全自动';
  if (mode === 'hybrid') return '人机协同';
  return '人工门控';
}

export function nodeStatusLabel(status: ArchitectureNodeStatus): { text: string; tone: ArchitectureMetricTone } {
  switch (status) {
    case 'active':
      return { text: '运行中', tone: 'success' };
    case 'warning':
      return { text: '待关注', tone: 'warning' };
    case 'blocked':
      return { text: '已阻塞', tone: 'danger' };
    case 'idle':
      return { text: '待启用', tone: 'neutral' };
    default:
      return { text: '已就绪', tone: 'info' };
  }
}

export function buildArchitectureReviewPrompt(
  node: ArchitectureNode,
  edges: ArchitectureEdge[],
  allNodes: ArchitectureNode[],
  question: string,
  topology: ArchitectureTopologyPayload,
): string {
  const nodeMap = new Map(allNodes.map((n) => [n.id, n.title]));
  const upstream = edges
    .filter((e) => e.target === node.id)
    .map((e) => `- ${nodeMap.get(e.source) || e.source} (${e.source}) → [${e.kind}] ${e.label}`);
  const downstream = edges
    .filter((e) => e.source === node.id)
    .map((e) => `- → ${nodeMap.get(e.target) || e.target} (${e.target}) [${e.kind}] ${e.label}`);
  const backendFiles = node.backend_files.slice(0, 8).map((f) => `- \`${f.path}\` (${f.lines} 行)`);
  const frontendFiles = node.frontend_files.slice(0, 6).map((f) => `- \`${f}\``);
  const routes = node.routes.slice(0, 10).map((r) => `- \`${r.methods.join('/')} ${r.path}\``);

  return [
    `# RWB 架构审查 / 修改提问`,
    `- **目标模块**：${node.title} (\`${node.id}\`) · 阶段 \`${node.stage}\``,
    `- **当前状态**：${nodeStatusLabel(node.status).text} · 自动化级别：${automationModeLabel(node.automation_mode)}`,
    `- **代码基线**：Git \`${topology.git_head || 'unknown'}\` · 拓扑哈希 \`${topology.topology_hash}\``,
    ``,
    `## 我的疑问 / 改造诉求`,
    question.trim() || '请解释该模块当前在 RWB 中的真实边界、上下游耦合以及推进 RSI 全自动化的阻塞点。',
    ``,
    `## 关联代码与路由（实时自省结果）`,
    `### 后端源码 (${node.file_count} 文件 / ${node.line_count} 行)`,
    ...(backendFiles.length ? backendFiles : ['- （无直接后端文件）']),
    ``,
    `### 前端视图`,
    ...(frontendFiles.length ? frontendFiles : ['- （无直接映射前端文件）']),
    ``,
    `### 挂载路由 (${node.route_count} 条，列举前 10 条)`,
    ...(routes.length ? routes : ['- （无挂载路由）']),
    ``,
    `## 上下游拓扑关系`,
    `### 上游输入`,
    ...(upstream.length ? upstream : ['- 无']),
    `### 下游输出`,
    ...(downstream.length ? downstream : ['- 无']),
  ].join('\n');
}

// ============================================================================
// Direction 7 — Chinese Live Journey Translation
// ============================================================================

export interface LiveJourneyDescriptor {
  label: string;
  routeSummary: string;
  tone: 'success' | 'warning' | 'danger';
  failed: boolean;
}

const LIVE_OPERATION_RULES: readonly { pattern: RegExp; label: string }[] = [
  { pattern: /get_index_quote|market_indices/i, label: '指数行情' },
  { pattern: /get_financial_news|get_news|\bflash\b|ai[-_]?news|aihot/i, label: '财经快讯' },
  { pattern: /get_stock_quote|get_realtime|get_kline|minute[-_]?k|intraday/i, label: '个股行情' },
  { pattern: /get_financial_statement|get_fundamental|asset[-_]research|\bf9\b/i, label: '财务查询' },
  { pattern: /get_macro|calendar/i, label: '宏观日历' },
  { pattern: /onboarding|governance/i, label: '准入治理' },
  { pattern: /\/probes?\b|probe/i, label: '健康探针' },
  { pattern: /snapshot|evidence/i, label: '冻结快照' },
  { pattern: /local[-_]?store|\/pit\b/i, label: 'PIT 读穿' },
  { pattern: /\/data\/tools|\/datahub\/execution/i, label: '工具取数' },
  { pattern: /\/data\/catalog|\/data\/sources|\/datahub\/catalog/i, label: '目录扫描' },
  { pattern: /\/datahub\/rsi/i, label: '工具 RSI' },
  { pattern: /\/fingpt|\/sessions|\/harness|\/claw/i, label: 'FinGPT' },
  { pattern: /\/logic|\/frameworks|\/dossiers/i, label: 'Logic 裁决' },
  { pattern: /\/reports|\/report-workflows|\/report-runs|\/report-projects|\/workflows/i, label: '报告生成' },
  { pattern: /\/delivery/i, label: '成果外发' },
  { pattern: /\/rsi|\/drafts|\/research-drafts/i, label: 'RSI 评估' },
  { pattern: /\/market/i, label: '行情扫描' },
  { pattern: /\/assets|\/asset-/i, label: '资产查询' },
  { pattern: /\/intel|\/discovery|\/events|\/event-/i, label: '情报同步' },
  { pattern: /\/strategy|\/pit-cockpit|\/portfolio-decisions|\/analytics/i, label: '策略回测' },
  { pattern: /\/automations|\/automation-runs|\/research-bots|\/project-tasks/i, label: '调度触发' },
  { pattern: /\/capabilities|\/specialists|\/plugins/i, label: '技能路由' },
  { pattern: /\/knowledge/i, label: '知识检索' },
  { pattern: /\/mcp|\/local-integrations|\/integrations/i, label: 'MCP 桥接' },
  { pattern: /\/data\b/i, label: '数据调用' },
  { pattern: /\/operations|\/workbench|\/documentation/i, label: '系统观测' },
];

function extractHttpErrorCode(ev: ArchitectureRecentEvent): number | null {
  if (typeof ev.status_code === 'number' && Number.isFinite(ev.status_code)) {
    return ev.status_code >= 400 ? ev.status_code : null;
  }
  const combined = `${ev.title || ''} ${ev.detail || ''}`;
  const match = combined.match(/(?:HTTP[\s/:]+|status[=:\s]+|状态[码:\s]+)([45]\d{2})\b(?!\.\d)/i);
  if (!match) return null;
  const code = Number(match[1]);
  return Number.isFinite(code) && code >= 400 && code <= 599 ? code : null;
}

function resolveDisplayNodeName(
  nodeId: string | undefined,
  topology?: ArchitectureTopologyPayload | null,
): string {
  if (!nodeId) return '';
  if (topology) {
    const direct = topology.nodes.find((n) => n.id === nodeId);
    if (direct) return direct.short_title || direct.title;
    const alias = NODE_ID_ALIASES[nodeId];
    const owner = topology.nodes.find(
      (n) => n.member_node_ids?.includes(nodeId) || (alias ? n.member_node_ids?.includes(alias) : false),
    );
    if (owner) return owner.short_title || owner.title;
  }
  return nodeId;
}

export function describeLiveOperation(
  ev: ArchitectureRecentEvent,
  topology?: ArchitectureTopologyPayload | null,
): LiveJourneyDescriptor {
  const errorCode = extractHttpErrorCode(ev);
  const failed = ev.tone === 'danger' || errorCode !== null;
  const tone: LiveJourneyDescriptor['tone'] = failed
    ? 'danger'
    : ev.tone === 'warning'
      ? 'warning'
      : 'success';

  const haystack = `${ev.path || ''} ${ev.title || ''} ${ev.detail || ''}`;
  let label = '';
  for (const rule of LIVE_OPERATION_RULES) {
    if (rule.pattern.test(haystack)) {
      label = rule.label;
      break;
    }
  }

  const srcName = resolveDisplayNodeName(ev.node_id, topology);
  const dstName = resolveDisplayNodeName(ev.target_node_id, topology);

  if (!label) {
    const trimmedTitle = (ev.title || '').trim();
    const looksChinese = /[\u4e00-\u9fff]/.test(trimmedTitle);
    const looksRawHttp = /^(GET|POST|PUT|PATCH|DELETE)\s+\//i.test(trimmedTitle);
    if (looksChinese && !looksRawHttp) {
      label = trimmedTitle.length > 20 ? `${trimmedTitle.slice(0, 19)}…` : trimmedTitle;
    } else if (srcName && srcName !== ev.node_id) {
      label = `${srcName} 实时调用`;
    } else {
      label = '实时链路调用';
    }
  }

  const hopText = dstName && dstName !== srcName ? `${srcName || ev.node_id} → ${dstName}` : srcName || ev.node_id || '系统总线';
  const suffixParts: string[] = [];
  if (errorCode !== null) {
    suffixParts.push(`HTTP ${errorCode}`);
  } else if (typeof ev.duration_ms === 'number' && Number.isFinite(ev.duration_ms) && ev.duration_ms >= 0) {
    suffixParts.push(`${Math.round(ev.duration_ms)}ms`);
  }
  const routeSummary = suffixParts.length > 0 ? `${hopText} · ${suffixParts.join(' · ')}` : hopText;

  return {
    label,
    routeSummary,
    tone,
    failed,
  };
}

// ============================================================================
// Direction 8 — Pipeline RSI Gates / Valves
// ============================================================================

export interface ArchitecturePipeGateLiveItem {
  id: string;
  title: string;
  status: string;
  severity: string;
  href?: string;
}

export interface ArchitecturePipeGate {
  id: string;
  edgeId: string;
  nodeId: string;
  title: string;
  gateType: 'manual_gate' | 'warning' | 'blocked';
  statusLabel: string;
  reason: string;
  unlockHint: string;
  liveItems?: ArchitecturePipeGateLiveItem[];
  pendingCount?: number;
}

function buildGateCopy(
  node: ArchitectureNode,
  gateType: ArchitecturePipeGate['gateType'],
): { reason: string; unlockHint: string } {
  const ids = new Set<string>([node.id, ...(node.member_node_ids ?? [])]);
  const alertMetric = node.metrics.find((m) => m.tone === 'danger' || m.tone === 'warning');
  const metricSuffix = alertMetric ? `（${alertMetric.label} ${alertMetric.value}）` : '';

  if (
    ids.has('datahub') ||
    ids.has('macro_datahub') ||
    node.id.startsWith('dh_prov_')
  ) {
    return {
      reason:
        gateType === 'blocked'
          ? `上游数据源主通道已阻塞${metricSuffix}，下游行情与研报取数暂停放行。`
          : `上游数据源存在异常或部分降级${metricSuffix}，可能触发回退路由。`,
      unlockHint: '前往「数据源与接入」检查异常源凭据与探针状态，或允许工具级 RSI 自动切换健康源。',
    };
  }

  if (ids.has('dh_connections')) {
    return {
      reason: `外部数据源凭据与探针准入受人工门控保护${metricSuffix}，防止未授权密钥变更。`,
      unlockHint: '在 DataHub 连接面板完成 OS Keychain 凭据配置并运行健康探针校验后放行。',
    };
  }

  if (
    ids.has('dq_governance') ||
    ids.has('macro_governance') ||
    ids.has('automation_gate') ||
    ids.has('veto_validation') ||
    ids.has('veto_gate')
  ) {
    if (gateType === 'blocked') {
      return {
        reason: `风控排雷硬红线或数据准入闸门已拦截当前链路${metricSuffix}，禁止未经复核放行至策略与报告。`,
        unlockHint: '打开治理与排雷面板核对触发红线的标的或数据源，修正或显式豁免后恢复流转。',
      };
    }
    if (gateType === 'warning') {
      return {
        reason: `治理与审批闸门检测到待处理告警或异常调度任务${metricSuffix}，需要人工确认。`,
        unlockHint: '在调度与治理中心处理异常事件，并为低风险周期任务配置自动放行白名单。',
      };
    }
    return {
      reason: `数据准入与定时调度链路处于人工门控状态${metricSuffix}，关键放行需人工复核。`,
      unlockHint: '在自动化调度中心为低风险只读任务开启自动放行，仅对高风险变更保留人工审批。',
    };
  }

  if (ids.has('reports') || ids.has('macro_reports')) {
    if (gateType === 'blocked') {
      return {
        reason: `报告工作流因缺失必需数据快照（blocked_data）或质检未通过而阻断产出${metricSuffix}。`,
        unlockHint: '在报告工作流中补齐缺失数据源并重跑质量校验，校验通过后即可恢复渲染外发。',
      };
    }
    if (gateType === 'warning') {
      return {
        reason: `存在待审阅研报草稿（awaiting_review）或口径告警${metricSuffix}，等待人工定稿。`,
        unlockHint: '在报告中心完成草稿复核并确认引用快照一致后一键定稿进入成果外发。',
      };
    }
    return {
      reason: `研报定稿与对外分发默认配置人工门控${metricSuffix}，保障结论与合规口径准确。`,
      unlockHint: '在常规数据日报模板中配置自动质检通过规则，逐步提升周期研报自动化率。',
    };
  }

  if (ids.has('rsi_research') || ids.has('macro_rsi') || ids.has('dh_gov_rsi_routes')) {
    if (gateType === 'blocked') {
      return {
        reason: `RSI 自进化总熔断开关或独立复核门控已阻止规则自动回写${metricSuffix}。`,
        unlockHint: '核查 RSI 演进提案的样本外验证与复核回执，确认无回归风险后解除熔断。',
      };
    }
    if (gateType === 'warning') {
      return {
        reason: `有待审批的 RSI 演进提案或路由修复建议${metricSuffix}，等待人工确认回流。`,
        unlockHint: '在 RSI 面板查看提案重放对比结果，批准通过后将自动回写至目标模块。',
      };
    }
    return {
      reason: `RSI 闭环回写当前启用人工门控${metricSuffix}，防止未经验证的策略或路由变更直接生效。`,
      unlockHint: '先为低风险别名/参数微调启用自动回写，积累稳定回放记录后再逐步扩大自动范围。',
    };
  }

  if (gateType === 'blocked') {
    return {
      reason: `「${node.short_title}」当前处于阻塞状态${metricSuffix}，需排除前置依赖后方可恢复流转。`,
      unlockHint: '打开右侧检查器查看异常指标与关联路由，修复阻塞项后重新扫描验证。',
    };
  }
  if (gateType === 'warning') {
    return {
      reason: `「${node.short_title}」检测到运行时告警或待关注项${metricSuffix}。`,
      unlockHint: '检查该模块的实时运行指标与最近操作流，确认是否存在降级、超时或待审项。',
    };
  }
  return {
    reason: `「${node.short_title}」当前为人工门控节点${metricSuffix}，关键放行需人工确认。`,
    unlockHint: '评审该模块的自动化边界，将可自动校验的低风险链路逐步切换为人机协同或全自动。',
  };
}

function scoreGateEdge(edge: ArchitectureEdge): number {
  let score = 0;
  if (edge.kind === 'dataflow') score += 30;
  else if (edge.kind === 'rsi_feedback') score += 25;
  else score += 5;
  if (edge.active) score += 10;
  if (edge.verified_by_ast) score += 4;
  score += Math.min(edge.ast_imports, 5);
  return score;
}

export function extractPipelineGates(
  topology: ArchitectureTopologyPayload,
  visibleEdges: ArchitectureEdge[],
): ArchitecturePipeGate[] {
  const liveBlockedNodeIds = new Set((topology.live_brief?.blockers ?? []).map((b) => b.node_id));
  const candidates: { node: ArchitectureNode; gateType: ArchitecturePipeGate['gateType']; priority: number }[] = [];

  for (const node of topology.nodes) {
    const hasLiveBlocker =
      liveBlockedNodeIds.has(node.id) ||
      Boolean(node.member_node_ids?.some((memberId) => liveBlockedNodeIds.has(memberId)));
    if (node.status === 'blocked' || hasLiveBlocker) {
      candidates.push({ node, gateType: 'blocked', priority: 3 });
    } else if (node.status === 'warning') {
      candidates.push({ node, gateType: 'warning', priority: 2 });
    } else if (node.automation_mode === 'manual_gate') {
      candidates.push({ node, gateType: 'manual_gate', priority: 1 });
    }
  }

  candidates.sort((a, b) => b.priority - a.priority);

  const usedEdgeIds = new Set<string>();
  const gates: ArchitecturePipeGate[] = [];
  const rawBlockers = Array.isArray(topology.live_brief?.blockers) ? topology.live_brief.blockers : [];
  const rawIssues = Array.isArray(topology.live_brief?.issues) ? topology.live_brief.issues : [];
  const rawEvolution = Array.isArray(topology.live_brief?.evolution) ? topology.live_brief.evolution : [];
  const rt = topology.summary?.runtime;

  for (const { node, gateType } of candidates) {
    const outgoing = visibleEdges
      .filter((e) => e.source === node.id && !usedEdgeIds.has(e.id))
      .sort((a, b) => scoreGateEdge(b) - scoreGateEdge(a));
    const incoming = outgoing.length
      ? []
      : visibleEdges
          .filter((e) => e.target === node.id && !usedEdgeIds.has(e.id))
          .sort((a, b) => scoreGateEdge(b) - scoreGateEdge(a));

    const chosenEdge = outgoing[0] ?? incoming[0];
    if (!chosenEdge) continue;

    usedEdgeIds.add(chosenEdge.id);
    const statusLabel =
      gateType === 'blocked' ? '已阻塞' : gateType === 'warning' ? '待关注' : '人工门控';
    const { reason, unlockHint } = buildGateCopy(node, gateType);

    // Collect real live blockers / actionable issues / RSI evolution items matching this gate node
    const matchedLive: ArchitecturePipeGateLiveItem[] = [];
    const seenLiveKeys = new Set<string>();
    const pushMatched = (item: ArchitectureLiveBriefItem) => {
      if (!matchesNodeId(node, item.node_id)) return;
      if (item.status === 'optional' || item.status === 'measured') return;
      const cleanTitle = sanitizeBriefText(item.title, true) || item.title.trim();
      const key = `${item.id}:${cleanTitle}`;
      const titleKey = `title:${cleanTitle.toLowerCase()}`;
      if (seenLiveKeys.has(key) || seenLiveKeys.has(titleKey)) return;
      seenLiveKeys.add(key);
      seenLiveKeys.add(titleKey);
      matchedLive.push({
        id: item.id,
        title: cleanTitle,
        status: item.status,
        severity: item.severity,
        ...(item.href ? { href: item.href } : {}),
      });
    };

    for (const item of rawBlockers) pushMatched(item);
    for (const item of rawIssues) pushMatched(item);
    for (const item of rawEvolution) {
      if (item.status === 'pending_approval' || item.severity === 'warning' || item.severity === 'danger') {
        pushMatched(item);
      }
    }

    let pendingCount = matchedLive.length;
    if (
      matchesNodeId(node, 'rsi_datahub') ||
      matchesNodeId(node, 'rsi_research') ||
      node.id === 'dh_gov_rsi_routes'
    ) {
      pendingCount = Math.max(pendingCount, rt?.rsi_pending_proposals ?? 0);
    } else if (matchesNodeId(node, 'reports')) {
      pendingCount = Math.max(
        pendingCount,
        (rt?.workflows_blocked ?? 0) + (rt?.workflows_awaiting_review ?? 0),
      );
    }

    gates.push({
      id: `gate__${node.id}__${chosenEdge.id}`,
      edgeId: chosenEdge.id,
      nodeId: node.id,
      title: node.short_title || node.title,
      gateType,
      statusLabel,
      reason,
      unlockHint,
      liveItems: matchedLive.slice(0, 3),
      pendingCount,
    });
  }

  return gates;
}

// ============================================================================
// Direction 9 — Before/After Architecture Diff Details
// ============================================================================

export function buildArchitectureDiffSummary(
  topology: ArchitectureTopologyPayload | null,
  baseline: ArchitectureBaselineSnapshot | null,
  diff: ArchitectureDiffResult,
): ArchitectureDiffChangeItem[] {
  if (!diff.hasBaseline || !diff.hasChanges) return [];

  const items: ArchitectureDiffChangeItem[] = [];
  const nodeById = new Map<string, ArchitectureNode>((topology?.nodes ?? []).map((n) => [n.id, n]));
  const edgeById = new Map<string, ArchitectureEdge>((topology?.edges ?? []).map((e) => [e.id, e]));

  for (const id of diff.addedNodeIds) {
    const node = nodeById.get(id);
    items.push({
      kind: 'added_node',
      id,
      title: node?.title || id,
      detail: node ? `新增模块（${node.route_count} 路由 · ${node.file_count} 文件）` : '新增模块',
      stage: node?.stage,
    });
  }

  for (const id of diff.changedNodeIds) {
    const node = nodeById.get(id);
    const reasons = diff.nodeChangeReasons[id];
    items.push({
      kind: 'changed_node',
      id,
      title: node?.title || id,
      detail: reasons && reasons.length > 0 ? reasons.join(' · ') : '模块边界或指标已变化',
      stage: node?.stage,
    });
  }

  for (const id of diff.removedNodeIds) {
    const detail = baseline?.nodeDetails?.[id];
    const basic = baseline?.nodes?.[id];
    const prev = detail ?? basic;
    items.push({
      kind: 'removed_node',
      id,
      title: prev?.title || id,
      detail: prev ? `已从当前拓扑移除（原 ${prev.route_count} 路由 · ${prev.file_count} 文件）` : '已从当前拓扑移除',
      stage: prev?.stage,
    });
  }

  for (const edgeId of diff.addedEdgeIds) {
    const edge = edgeById.get(edgeId);
    if (edge) {
      const srcTitle = nodeById.get(edge.source)?.short_title || edge.source;
      const dstTitle = nodeById.get(edge.target)?.short_title || edge.target;
      const kindLabel =
        edge.kind === 'rsi_feedback' ? 'RSI 闭环' : edge.kind === 'code_import' ? '代码依赖' : '主数据流';
      items.push({
        kind: 'added_edge',
        id: edgeId,
        title: `${srcTitle} → ${dstTitle}`,
        detail: `新增${kindLabel}连线${edge.label ? `：${edge.label}` : ''}`,
      });
    } else {
      items.push({
        kind: 'added_edge',
        id: edgeId,
        title: edgeId,
        detail: '新增拓扑连线',
      });
    }
  }

  return items;
}

function normalizeAutomationMode(value: string | undefined): ArchitectureAutomationMode {
  if (value === 'auto' || value === 'hybrid' || value === 'manual_gate') {
    return value;
  }
  return 'hybrid';
}

export function buildRemovedBaselineNodes(
  topology: ArchitectureTopologyPayload | null,
  baseline: ArchitectureBaselineSnapshot | null,
  diff: ArchitectureDiffResult,
): ArchitectureNode[] {
  if (!baseline || diff.removedNodeIds.length === 0) return [];

  const validStageIds = new Set((topology?.stages ?? []).map((s) => s.id));
  const fallbackStage = topology?.stages[topology.stages.length - 1]?.id ?? 'data_foundation';
  const removedNodes: ArchitectureNode[] = [];

  for (const id of diff.removedNodeIds) {
    const detail = baseline.nodeDetails?.[id];
    const basic = baseline.nodes?.[id];
    const prev = detail ?? basic;
    if (!prev) continue;

    const stage = validStageIds.size === 0 || validStageIds.has(prev.stage) ? prev.stage : fallbackStage;
    const title = prev.title || id;
    const shortTitle = detail?.short_title || title;
    const automationMode = normalizeAutomationMode(prev.automation_mode);

    removedNodes.push({
      id,
      stage,
      title,
      short_title: shortTitle,
      icon: 'archive',
      href: '#/overview',
      summary: '该模块存在于已保存基线快照中，当前架构拓扑已移除（Diff 对比幽灵节点）。',
      automation_mode: automationMode,
      status: 'idle',
      discovered: false,
      route_count: prev.route_count,
      routes: [],
      file_count: prev.file_count,
      line_count: 0,
      backend_files: [],
      frontend_files: [],
      storage_targets: [],
      metrics: [{ label: '基线对比', value: '已移除', tone: 'danger' }],
      archetype: getNodeVisualArchetype({ id, stage, icon: 'archive' }),
      visual_scale: getNodeVisualScale({ id }),
    });
  }

  return removedNodes;
}

// ============================================================================
// Direction 10 — Figma-Style Canvas Pin Annotations
// ============================================================================

export type ArchitecturePinTargetType = 'node' | 'edge' | 'gate';

export interface ArchitecturePin {
  id: string;
  targetType: ArchitecturePinTargetType;
  targetId: string;
  targetTitle: string;
  scope: ArchitectureZoomLevel;
  parentModuleId: string | null;
  question: string;
  createdAt: string;
  resolved: boolean;
}

const PINS_STORAGE_KEY = 'rwb.arch.pins.v1';

function isPinTargetType(value: unknown): value is ArchitecturePinTargetType {
  return value === 'node' || value === 'edge' || value === 'gate';
}

function isZoomLevel(value: unknown): value is ArchitectureZoomLevel {
  return value === 'macro' || value === 'full' || value === 'internal';
}

export function readArchitecturePins(
  storage: Pick<Storage, 'getItem'> | null | undefined = typeof window !== 'undefined' ? window.localStorage : null,
): ArchitecturePin[] {
  if (!storage) return [];
  try {
    const raw = storage.getItem(PINS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    const pins: ArchitecturePin[] = [];
    for (const item of parsed) {
      if (!item || typeof item !== 'object') continue;
      const rec = item as Partial<ArchitecturePin>;
      if (typeof rec.id !== 'string' || !rec.id.trim()) continue;
      if (!isPinTargetType(rec.targetType)) continue;
      if (typeof rec.targetId !== 'string' || !rec.targetId.trim()) continue;
      pins.push({
        id: rec.id,
        targetType: rec.targetType,
        targetId: rec.targetId,
        targetTitle: typeof rec.targetTitle === 'string' && rec.targetTitle.trim() ? rec.targetTitle : rec.targetId,
        scope: isZoomLevel(rec.scope) ? rec.scope : 'macro',
        parentModuleId: typeof rec.parentModuleId === 'string' && rec.parentModuleId.trim() ? rec.parentModuleId : null,
        question: typeof rec.question === 'string' ? rec.question : '',
        createdAt: typeof rec.createdAt === 'string' ? rec.createdAt : new Date().toISOString(),
        resolved: Boolean(rec.resolved),
      });
    }
    return pins;
  } catch {
    return [];
  }
}

export function saveArchitecturePins(
  pins: ArchitecturePin[],
  storage: Pick<Storage, 'setItem'> | null | undefined = typeof window !== 'undefined' ? window.localStorage : null,
): void {
  if (!storage) return;
  try {
    storage.setItem(PINS_STORAGE_KEY, JSON.stringify(pins));
  } catch {
    // Ignore quota / private mode storage errors
  }
}

function pinScopeLabel(scope: ArchitectureZoomLevel, parentModuleId: string | null): string {
  if (scope === 'internal') {
    return parentModuleId ? `模块内部视图 L2 (${parentModuleId})` : '模块内部视图 L2';
  }
  if (scope === 'full') return '全部模块视图 L1';
  return '全景骨架视图 L0';
}

function pinTargetTypeLabel(targetType: ArchitecturePinTargetType): string {
  if (targetType === 'edge') return '数据管线';
  if (targetType === 'gate') return 'RSI 门控闸门';
  return '模块节点';
}

function formatNodeEvidenceSection(node: ArchitectureNode, edges: ArchitectureEdge[], nodeMap: Map<string, string>): string[] {
  const backendFiles = node.backend_files.slice(0, 8).map((f) => `- \`${f.path}\` (${f.lines} 行)`);
  const frontendFiles = node.frontend_files.slice(0, 6).map((f) => `- \`${f}\``);
  const routes = node.routes.slice(0, 10).map((r) => `- \`${r.methods.join('/')} ${r.path}\``);
  const relatedEdges = edges
    .filter((e) => e.source === node.id || e.target === node.id)
    .slice(0, 10)
    .map((e) => {
      const src = nodeMap.get(e.source) || e.source;
      const dst = nodeMap.get(e.target) || e.target;
      const astTag = e.verified_by_ast ? `AST ${e.ast_imports} 处` : '声明链路';
      return `- ${src} → ${dst} [${e.kind} · ${astTag}] ${e.label}`;
    });

  const lines: string[] = [
    `- **模块状态**：${nodeStatusLabel(node.status).text} · 自动化：${automationModeLabel(node.automation_mode)} · 阶段 \`${node.stage}\``,
  ];
  if (node.member_node_ids && node.member_node_ids.length > 1) {
    lines.push(`- **聚合子模块**：${node.member_node_ids.map((m) => `\`${m}\``).join('、')}`);
  }
  lines.push(
    ``,
    `### 后端源码 (${node.file_count} 文件 / ${node.line_count} 行)`,
    ...(backendFiles.length ? backendFiles : ['- （无直接后端文件）']),
    ``,
    `### 前端文件`,
    ...(frontendFiles.length ? frontendFiles : ['- （无直接映射前端文件）']),
    ``,
    `### 挂载路由 (${node.route_count} 条，列举前 10 条)`,
    ...(routes.length ? routes : ['- （无挂载路由）']),
    ``,
    `### 关联 AST 与数据流链路`,
    ...(relatedEdges.length ? relatedEdges : ['- （无关联链路）']),
  );
  return lines;
}

export function buildPinActionPrompt(pin: ArchitecturePin, topology: ArchitectureTopologyPayload): string {
  const nodeMap = new Map<string, string>(topology.nodes.map((n) => [n.id, n.title]));
  const lines: string[] = [
    `# RWB 架构图钉评审任务`,
    `- **标注对象**：[${pinTargetTypeLabel(pin.targetType)}] ${pin.targetTitle} (\`${pin.targetId}\`)`,
    `- **所在视图**：${pinScopeLabel(pin.scope, pin.parentModuleId)}`,
    `- **图钉状态**：${pin.resolved ? '已解决' : '待处理'} · 创建时间 ${pin.createdAt}`,
    `- **代码基线**：Git \`${topology.git_head || 'unknown'}\` · 拓扑哈希 \`${topology.topology_hash}\``,
    ``,
    `## 图钉问题 / 改造诉求`,
    pin.question.trim() || '请结合实时代码拓扑给出该位置的边界诊断、自动化改造建议与最小验证步骤。',
    ``,
    `## 关联源码、路由与 AST 链路证据`,
  ];

  if (pin.targetType === 'node') {
    const node =
      topology.nodes.find((n) => n.id === pin.targetId) ??
      topology.nodes.find((n) => n.member_node_ids?.includes(pin.targetId));
    if (node) {
      lines.push(...formatNodeEvidenceSection(node, topology.edges, nodeMap));
    } else {
      lines.push(`- 当前视图未直接挂载节点 \`${pin.targetId}\`，请切回对应层级后对照仓库源码核查。`);
    }
  } else if (pin.targetType === 'edge') {
    const edge = topology.edges.find((e) => e.id === pin.targetId);
    if (edge) {
      const srcNode = topology.nodes.find((n) => n.id === edge.source);
      const dstNode = topology.nodes.find((n) => n.id === edge.target);
      lines.push(
        `- **链路方向**：${srcNode?.title || edge.source} (\`${edge.source}\`) → ${dstNode?.title || edge.target} (\`${edge.target}\`)`,
        `- **链路类型**：\`${edge.kind}\` · ${edge.verified_by_ast ? `AST 已验证 (${edge.ast_imports} 处导入)` : '规范数据流声明'} · ${edge.active ? '当前活跃' : '当前静默'}`,
        `- **业务说明**：${edge.label || '（无）'}`,
      );
      if (srcNode) {
        lines.push(
          ``,
          `### 上游模块源码与路由：${srcNode.title}`,
          ...(srcNode.backend_files.slice(0, 5).map((f) => `- \`${f.path}\` (${f.lines} 行)`) || ['- 无']),
          ...(srcNode.routes.slice(0, 5).map((r) => `- 路由 \`${r.methods.join('/')} ${r.path}\``) || []),
        );
      }
      if (dstNode) {
        lines.push(
          ``,
          `### 下游模块源码与路由：${dstNode.title}`,
          ...(dstNode.backend_files.slice(0, 5).map((f) => `- \`${f.path}\` (${f.lines} 行)`) || ['- 无']),
          ...(dstNode.routes.slice(0, 5).map((r) => `- 路由 \`${r.methods.join('/')} ${r.path}\``) || []),
        );
      }
    } else {
      lines.push(`- 当前视图未找到管线 \`${pin.targetId}\`（可能位于其他缩放层级或已被过滤）。`);
    }
  } else {
    const gates = extractPipelineGates(topology, topology.edges);
    const gate = gates.find((g) => g.id === pin.targetId || g.nodeId === pin.targetId || g.edgeId === pin.targetId);
    const gateNodeId = gate?.nodeId ?? (pin.targetId.startsWith('gate__') ? pin.targetId.split('__')[1] : pin.targetId);
    const gateNode = topology.nodes.find((n) => n.id === gateNodeId);
    const gateEdge = gate ? topology.edges.find((e) => e.id === gate.edgeId) : undefined;

    if (gate) {
      lines.push(
        `- **门控类型**：${gate.statusLabel} (\`${gate.gateType}\`)`,
        `- **当前原因**：${gate.reason}`,
        `- **建议解阻方向**：${gate.unlockHint}`,
      );
    }
    if (gateEdge) {
      lines.push(
        `- **卡控管线**：${nodeMap.get(gateEdge.source) || gateEdge.source} → ${nodeMap.get(gateEdge.target) || gateEdge.target} [${gateEdge.kind}] ${gateEdge.label}`,
      );
    }
    if (gateNode) {
      lines.push(``, ...formatNodeEvidenceSection(gateNode, topology.edges, nodeMap));
    } else if (!gate) {
      lines.push(`- 当前视图未找到闸门 \`${pin.targetId}\`，请结合最新运行状态复核。`);
    }
  }

  lines.push(
    ``,
    `## 期望输出`,
    `1. 定位当前真实代码边界与根因（引用具体文件与路由）；`,
    `2. 给出最小可逆改动方案与风险点；`,
    `3. 列出对应的验收命令或测试清单。`,
  );

  return lines.join('\n');
}

// ============================================================================
// North-Star Mission Brief (Doing / Tasks / Issues / Blockers)
// ============================================================================

const LIVE_BRIEF_FRESH_WINDOW_MS = 20_000;

const WITNESS_FLAG_META: Readonly<Record<string, { title: string; detail: string; node_id: string; href: string }>> = {
  datahub_tasks: {
    title: 'DataHub 取数',
    detail: 'DataHub · 运行中',
    node_id: 'datahub',
    href: '#/settings/data',
  },
  market: {
    title: '市场刷新',
    detail: '市场全景 · 运行中',
    node_id: 'market',
    href: '#/market',
  },
  history_jobs: {
    title: '历史行情补全',
    detail: '资产终端 · 运行中',
    node_id: 'assets',
    href: '#/assets',
  },
  local_data_sync: {
    title: 'PIT 湖同步',
    detail: 'PIT 研究湖 · 同步中',
    node_id: 'local_store',
    href: '#/settings/knowledge',
  },
  asset_tasks: {
    title: '资产共振计算',
    detail: '资产终端 · 运行中',
    node_id: 'assets',
    href: '#/assets',
  },
};

function normalizeBriefSeverity(value: unknown): ArchitectureLiveBriefItem['severity'] {
  if (value === 'success' || value === 'warning' || value === 'danger' || value === 'info') {
    return value;
  }
  return 'info';
}

function compactQuickActionLabel(kind: ArchitectureBriefQuickAction['kind'], rawLabel: string): string {
  const clean = rawLabel.trim();
  if (clean.length <= 2) return clean;
  if (/复测/.test(clean) || kind === 'probe_datahub') return '复测';
  if (/补数/.test(clean)) return '补数';
  if (/审阅|定稿/.test(clean)) return '审阅';
  if (/审批/.test(clean)) return '审批';
  if (/答复/.test(clean)) return '答复';
  if (/排查|诊断/.test(clean) || kind === 'ask_fingpt') return '排查';
  return '处理';
}

function normalizeQuickAction(value: unknown): ArchitectureBriefQuickAction | undefined {
  if (!value || typeof value !== 'object') return undefined;
  const rec = value as Partial<ArchitectureBriefQuickAction>;
  if (rec.kind !== 'probe_datahub' && rec.kind !== 'open_route' && rec.kind !== 'ask_fingpt') {
    return undefined;
  }
  const rawLabel = typeof rec.label === 'string' && rec.label.trim() ? rec.label.trim() : '';
  if (!rawLabel) return undefined;
  return { kind: rec.kind, label: compactQuickActionLabel(rec.kind, rawLabel) };
}

const BRIEF_SLUG_MAP: readonly { pattern: RegExp; replacement: string }[] = [
  { pattern: /\bchinext[-_]50[-_]weekly\b/gi, replacement: '创业板50周报' },
  { pattern: /\betf[-_]weekly[-_]strategy\b/gi, replacement: 'ETF周度策略' },
  { pattern: /\bhs300[-_]weekly\b/gi, replacement: '沪深300周报' },
  { pattern: /\bmacro[-_]weekly\b/gi, replacement: '宏观周报' },
  { pattern: /\bdaily[-_]brief\b/gi, replacement: '每日简报' },
];

const BRIEF_CODE_REPLACEMENTS: readonly { pattern: RegExp; replacement: string }[] = [
  { pattern: /东方财富公开市场行情/g, replacement: '东方财富' },
  { pattern: /中国证券网/g, replacement: '中证网' },
  { pattern: /\(\s*blocked_dependency\s*\)/gi, replacement: ' 缺依赖' },
  { pattern: /\bblocked_dependency\b/gi, replacement: '缺依赖' },
  { pattern: /缺本地依赖/g, replacement: '缺依赖' },
  { pattern: /\(\s*[a-z0-9_]*archive_stale[a-z0-9_]*\s*\)/gi, replacement: ' 归档陈旧' },
  { pattern: /\b[a-z0-9_]*archive_stale[a-z0-9_]*\b/gi, replacement: '归档陈旧' },
  { pattern: /\(\s*[a-z0-9_]+_stale\s*\)/gi, replacement: ' 归档陈旧' },
  { pattern: /\b[a-z0-9_]+_stale\b/gi, replacement: '归档陈旧' },
  { pattern: /\(\s*(?:unconfigured|missing_credential|missing_api_key|no_credential)\s*\)/gi, replacement: ' 未配凭据' },
  { pattern: /\b(?:unconfigured|missing_credential|missing_api_key|no_credential)\b/gi, replacement: '未配凭据' },
  { pattern: /\(\s*(?:timeout|timed_out|read_timeout)\s*\)/gi, replacement: ' 响应超时' },
  { pattern: /\b(?:timeout|timed_out|read_timeout)\b/gi, replacement: '响应超时' },
  { pattern: /\(\s*(?:rate_limit|rate_limited|too_many_requests)\s*\)/gi, replacement: ' 上游限流' },
  { pattern: /\b(?:rate_limit|rate_limited|too_many_requests)\b/gi, replacement: '上游限流' },
  { pattern: /\(\s*blocked_data\s*\)/gi, replacement: ' 必需数据缺失' },
  { pattern: /\bblocked_data\b/gi, replacement: '必需数据缺失' },
  { pattern: /\(\s*awaiting_review\s*\)/gi, replacement: ' 草稿待审阅' },
  { pattern: /\bawaiting_review\b/gi, replacement: '草稿待审阅' },
  { pattern: /链路不可用/g, replacement: '异常' },
  { pattern: /状态\s*[:：]?\s*failed\b/gi, replacement: '推理中断' },
  { pattern: /\bHTTP\s*200(?:\s*[·•|/]\s*)?/gi, replacement: '' },
  { pattern: /当前有\s*(\d+)\s*个数据源并发拉取任务在途/g, replacement: '$1 项并发拉取在途' },
  { pattern: /当前有\s*(\d+)\s*个([^\s，。]+?)正在执行/g, replacement: '$1 项$2在途' },
];

function sanitizeBriefText(raw: string, isTitle = false): string {
  let text = raw.trim();
  if (!text) return '';

  // Translate raw HTTP request headlines such as "实时请求: POST /data/tools/get_index_quote"
  if (/^(?:实时请求\s*[:：]\s*)?(?:GET|POST|PUT|PATCH|DELETE)\s+\//i.test(text)) {
    for (const rule of LIVE_OPERATION_RULES) {
      if (rule.pattern.test(text)) {
        return rule.label;
      }
    }
    if (isTitle) {
      return '链路调用';
    }
    text = text.replace(/^(?:实时请求\s*[:：]\s*)?(?:GET|POST|PUT|PATCH|DELETE)\s+\S+\s*/i, '');
  }

  for (const { pattern, replacement } of BRIEF_SLUG_MAP) {
    text = text.replace(pattern, replacement);
  }
  for (const { pattern, replacement } of BRIEF_CODE_REPLACEMENTS) {
    text = text.replace(pattern, replacement);
  }

  if (isTitle) {
    const finGptFailMatch = text.match(/^FinGPT\s*(?:推理中断|会话失败|会话异常|异常)\s*[:：]\s*(.+)$/i);
    if (finGptFailMatch && finGptFailMatch[1].trim()) {
      text = `FinGPT · ${finGptFailMatch[1].trim()}`;
    }
    if (text.length > 14) {
      text = text.replace(/\s*[（(][A-Za-z0-9._-]{3,16}[）)]/g, '').trim();
    }
  } else {
    text = text.replace(/、/g, ' · ');
  }

  text = text
    .replace(/\s+/g, ' ')
    .replace(/\s*([·•])\s*\1+\s*/g, ' · ')
    .replace(/^[·•\s]+|[·•\s]+$/g, '')
    .trim();

  return text;
}

function sanitizeBriefItem(item: ArchitectureLiveBriefItem): ArchitectureLiveBriefItem {
  const cleanTitle = sanitizeBriefText(item.title, true) || item.title.trim();
  const cleanDetail = sanitizeBriefText(item.detail, false);
  return {
    ...item,
    title: cleanTitle,
    detail: cleanDetail,
  };
}

const BRIEF_SEVERITY_RANK: Readonly<Record<ArchitectureLiveBriefItem['severity'], number>> = {
  danger: 4,
  warning: 3,
  success: 2,
  info: 1,
};

function parseTitleCount(title: string): { baseTitle: string; count: number } {
  const mulMatch = title.match(/^(.*?)\s*[×xX]\s*(\d+)$/);
  if (mulMatch && mulMatch[1].trim()) {
    return { baseTitle: mulMatch[1].trim(), count: Math.max(1, Number(mulMatch[2]) || 1) };
  }
  return { baseTitle: title.trim(), count: 1 };
}

function parseTimestampMs(at: string | undefined): number {
  if (!at) return 0;
  if (at === 'now') return Date.now();
  const ts = Date.parse(at);
  return Number.isFinite(ts) ? ts : 0;
}

function dedupeDoingItems(items: ArchitectureLiveBriefItem[]): { items: ArchitectureLiveBriefItem[]; removed: number } {
  const byKey = new Map<string, ArchitectureLiveBriefItem>();
  const order: string[] = [];
  let removed = 0;

  for (const raw of items) {
    const item = sanitizeBriefItem(raw);
    const { baseTitle } = parseTitleCount(item.title);
    const key = `${item.node_id}::${baseTitle.toLowerCase()}`;
    const existing = byKey.get(key);
    if (!existing) {
      byKey.set(key, item);
      order.push(key);
    } else {
      removed += 1;
      const prevTs = parseTimestampMs(existing.at);
      const nextTs = parseTimestampMs(item.at);
      if (nextTs > prevTs) {
        byKey.set(key, item);
      }
    }
  }

  return {
    items: order.map((k) => byKey.get(k)!),
    removed,
  };
}

function dedupeCountedItems(
  items: ArchitectureLiveBriefItem[],
  includeStatusInKey: boolean,
): { items: ArchitectureLiveBriefItem[]; removed: number } {
  const byKey = new Map<string, { item: ArchitectureLiveBriefItem; baseTitle: string; totalCount: number }>();
  const order: string[] = [];
  let removed = 0;

  for (const raw of items) {
    const item = sanitizeBriefItem(raw);
    const { baseTitle, count } = parseTitleCount(item.title);
    const key = includeStatusInKey
      ? `${item.node_id}::${item.status}::${baseTitle.toLowerCase()}`
      : `${item.node_id}::${baseTitle.toLowerCase()}`;
    const existing = byKey.get(key);
    if (!existing) {
      byKey.set(key, { item, baseTitle, totalCount: count });
      order.push(key);
    } else {
      removed += 1;
      existing.totalCount += count;
      const prevTs = parseTimestampMs(existing.item.at);
      const nextTs = parseTimestampMs(item.at);
      const pickNewer = nextTs > prevTs;
      const highestSeverity =
        BRIEF_SEVERITY_RANK[item.severity] > BRIEF_SEVERITY_RANK[existing.item.severity]
          ? item.severity
          : existing.item.severity;
      existing.item = {
        ...(pickNewer ? item : existing.item),
        severity: highestSeverity,
        quick_action: existing.item.quick_action ?? item.quick_action,
        at: pickNewer ? item.at : existing.item.at,
      };
    }
  }

  const deduped = order.map((k) => {
    const entry = byKey.get(k)!;
    if (entry.totalCount <= 1) return entry.item;
    const title = `${entry.baseTitle} ×${entry.totalCount}`;
    const detail = entry.item.detail || `${entry.totalCount} 项待处理`;
    return {
      ...entry.item,
      title,
      detail,
    };
  });

  return { items: deduped, removed };
}

function cloneBriefItems(items: unknown): ArchitectureLiveBriefItem[] {
  if (!Array.isArray(items)) return [];
  const out: ArchitectureLiveBriefItem[] = [];
  for (const raw of items) {
    if (!raw || typeof raw !== 'object') continue;
    const rec = raw as Partial<ArchitectureLiveBriefItem>;
    if (typeof rec.title !== 'string' || !rec.title.trim()) continue;
    const quickAction = normalizeQuickAction(rec.quick_action);
    out.push(
      sanitizeBriefItem({
        id: typeof rec.id === 'string' && rec.id.trim() ? rec.id : `brief-${out.length}`,
        title: rec.title.trim(),
        detail: typeof rec.detail === 'string' ? rec.detail : '',
        node_id: typeof rec.node_id === 'string' && rec.node_id.trim() ? rec.node_id : 'operations',
        href: typeof rec.href === 'string' && rec.href.trim() ? rec.href : '#/overview',
        severity: normalizeBriefSeverity(rec.severity),
        status: typeof rec.status === 'string' && rec.status.trim() ? rec.status : 'active',
        ...(typeof rec.at === 'string' && rec.at.trim() ? { at: rec.at } : {}),
        ...(quickAction ? { quick_action: quickAction } : {}),
      }),
    );
  }
  return out;
}

function isFreshLiveEvent(ev: ArchitectureRecentEvent, nowMs: number): boolean {
  if (!ev.at) return false;
  if (ev.at === 'now') return true;
  const ts = Date.parse(ev.at);
  if (!Number.isFinite(ts)) return false;
  const age = nowMs - ts;
  return age >= -5_000 && age <= LIVE_BRIEF_FRESH_WINDOW_MS;
}

function resolveNodeHref(nodeId: string, topology: ArchitectureTopologyPayload | null): string {
  if (topology) {
    const direct = topology.nodes.find((n) => n.id === nodeId);
    if (direct?.href) return direct.href;
    const owner = topology.nodes.find((n) => n.member_node_ids?.includes(nodeId));
    if (owner?.href) return owner.href;
  }
  switch (nodeId) {
    case 'datahub':
    case 'dq_governance':
    case 'rsi_datahub':
      return '#/settings/data';
    case 'fingpt':
      return '#/fingpt?view=ask';
    case 'logic_os':
      return '#/frameworks';
    case 'reports':
      return '#/reports';
    case 'delivery':
      return '#/delivery';
    case 'market':
      return '#/market';
    case 'assets':
      return '#/assets';
    case 'intel':
      return '#/intel/discovery';
    case 'strategy':
    case 'strategy_sim':
      return '#/simulation/macro';
    case 'automation_gate':
    case 'operations':
      return '#/settings/operations';
    default:
      return '#/overview';
  }
}

function deriveCanonicalHops(ev: ArchitectureRecentEvent): string[] {
  const haystack = `${ev.path || ''} ${ev.title || ''}`.toLowerCase();
  if (/get_index_quote|market_indices/.test(haystack)) {
    return ['datahub', 'dq_governance', 'market'];
  }
  if (/get_financial_news|get_news|\bflash\b|ai[-_]?news|aihot/.test(haystack)) {
    return ['datahub', 'dq_governance', 'intel'];
  }
  if (/\/fingpt|\/sessions|\/harness|\/claw/.test(haystack)) {
    return ['datahub', 'logic_os', 'fingpt'];
  }
  if (/\/reports|\/report-workflows|\/report-runs|\/report-projects|\/workflows/.test(haystack)) {
    return ['datahub', 'dq_governance', 'strategy', 'reports'];
  }
  if (/\/rsi|\/drafts|\/research-drafts/.test(haystack)) {
    return ['datahub', 'rsi_datahub', 'rsi_research'];
  }
  const hops: string[] = [];
  if (ev.node_id) hops.push(ev.node_id);
  if (ev.target_node_id && ev.target_node_id !== ev.node_id) hops.push(ev.target_node_id);
  return hops;
}

function dedupeOrderedHops(rawHops: readonly string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of rawHops) {
    const id = (raw || '').trim();
    if (!id || seen.has(id)) continue;
    seen.add(id);
    out.push(id);
  }
  return out;
}

export function resolveLiveEventHops(
  ev: ArchitectureRecentEvent,
  topology?: ArchitectureTopologyPayload | null,
): string[] {
  const explicitHops = Array.isArray(ev.hops) ? dedupeOrderedHops(ev.hops) : [];
  let hops = explicitHops.length >= 2 ? explicitHops : dedupeOrderedHops(deriveCanonicalHops(ev));

  if (topology && topology.nodes.length > 0) {
    const nodeIds = new Set(topology.nodes.map((n) => n.id));
    const mapped = dedupeOrderedHops(hops.map((id) => resolveMacroNodeId(id, topology)));
    const existing = mapped.filter((id) => nodeIds.has(id));
    if (existing.length >= 2) {
      hops = existing;
    } else if (existing.length === 1) {
      hops = existing;
    }

    if (hops.length < 2) {
      const startId = hops[0] || resolveMacroNodeId(ev.node_id, topology);
      if (startId && nodeIds.has(startId)) {
        const outgoing = topology.edges
          .filter((e) => e.kind === 'dataflow' && e.source === startId && e.target !== startId && nodeIds.has(e.target))
          .sort((a, b) => Number(b.active) - Number(a.active) || b.ast_imports - a.ast_imports);
        if (outgoing[0]) {
          hops = [startId, outgoing[0].target];
        } else {
          const incoming = topology.edges
            .filter((e) => e.kind === 'dataflow' && e.target === startId && e.source !== startId && nodeIds.has(e.source))
            .sort((a, b) => Number(b.active) - Number(a.active) || b.ast_imports - a.ast_imports);
          if (incoming[0]) {
            hops = [incoming[0].source, startId];
          }
        }
      }
    }
  }

  return hops;
}

function normalizeActivityTicks(
  rawTicks: unknown,
  liveEvents: ArchitectureRecentEvent[] | undefined,
  topology: ArchitectureTopologyPayload | null,
): ArchitectureActivityTick[] {
  const byId = new Map<string, ArchitectureActivityTick>();

  if (Array.isArray(rawTicks)) {
    for (const raw of rawTicks) {
      if (!raw || typeof raw !== 'object') continue;
      const rec = raw as Partial<ArchitectureActivityTick>;
      if (typeof rec.node_id !== 'string' || !rec.node_id.trim()) continue;
      const id = typeof rec.id === 'string' && rec.id.trim() ? rec.id.trim() : `tick-${byId.size}`;
      const rawLabel = typeof rec.label === 'string' ? rec.label : '';
      const label = sanitizeBriefText(rawLabel, true) || rawLabel.trim() || '链路调用';
      const tone: ArchitectureActivityTick['tone'] =
        rec.tone === 'success' || rec.tone === 'warning' || rec.tone === 'danger' || rec.tone === 'info'
          ? rec.tone
          : 'info';
      const hops = Array.isArray(rec.hops)
        ? rec.hops.filter((h): h is string => typeof h === 'string' && h.trim().length > 0)
        : undefined;
      byId.set(id, {
        id,
        at: typeof rec.at === 'string' && rec.at.trim() ? rec.at : new Date().toISOString(),
        node_id: rec.node_id.trim(),
        label,
        tone,
        duration_ms: typeof rec.duration_ms === 'number' && Number.isFinite(rec.duration_ms) ? rec.duration_ms : null,
        ...(hops && hops.length > 0 ? { hops } : {}),
      });
    }
  }

  for (const ev of liveEvents ?? []) {
    if (!isBusinessLiveEvent(ev)) continue;
    const id = ev.id ? `sse-${ev.id}` : `sse-${byId.size}`;
    if (byId.has(id) || (ev.id && byId.has(ev.id))) continue;
    const desc = describeLiveOperation(ev, topology);
    const hops = deriveCanonicalHops(ev);
    byId.set(id, {
      id,
      at: ev.at || new Date().toISOString(),
      node_id: ev.node_id,
      label: desc.label,
      tone: desc.tone,
      duration_ms: typeof ev.duration_ms === 'number' && Number.isFinite(ev.duration_ms) ? ev.duration_ms : null,
      ...(hops.length > 0 ? { hops } : {}),
    });
  }

  return Array.from(byId.values())
    .sort((a, b) => parseTimestampMs(a.at) - parseTimestampMs(b.at))
    .slice(-24);
}

function normalizeSlowEdges(
  rawSlowEdges: unknown,
  liveEvents: ArchitectureRecentEvent[] | undefined,
): ArchitectureSlowEdge[] {
  const byPair = new Map<string, { source: string; target: string; max_ms: number; total_ms: number; count: number }>();

  if (Array.isArray(rawSlowEdges)) {
    for (const raw of rawSlowEdges) {
      if (!raw || typeof raw !== 'object') continue;
      const rec = raw as Partial<ArchitectureSlowEdge>;
      if (typeof rec.source !== 'string' || !rec.source.trim()) continue;
      if (typeof rec.target !== 'string' || !rec.target.trim()) continue;
      const maxMs = typeof rec.max_ms === 'number' && Number.isFinite(rec.max_ms) ? rec.max_ms : 0;
      const avgMs = typeof rec.avg_ms === 'number' && Number.isFinite(rec.avg_ms) ? rec.avg_ms : maxMs;
      const count = typeof rec.count === 'number' && Number.isFinite(rec.count) && rec.count > 0 ? Math.round(rec.count) : 1;
      if (maxMs < 2000) continue;
      const key = `${rec.source.trim()}__${rec.target.trim()}`;
      byPair.set(key, {
        source: rec.source.trim(),
        target: rec.target.trim(),
        max_ms: Math.round(maxMs * 10) / 10,
        total_ms: avgMs * count,
        count,
      });
    }
  }

  for (const ev of liveEvents ?? []) {
    if (!isBusinessLiveEvent(ev)) continue;
    if (typeof ev.duration_ms !== 'number' || !Number.isFinite(ev.duration_ms) || ev.duration_ms < 2000) continue;
    const source = (ev.node_id || '').trim();
    const target = (ev.target_node_id || ev.node_id || '').trim();
    if (!source || !target) continue;
    const key = `${source}__${target}`;
    const existing = byPair.get(key);
    if (!existing) {
      byPair.set(key, {
        source,
        target,
        max_ms: Math.round(ev.duration_ms * 10) / 10,
        total_ms: ev.duration_ms,
        count: 1,
      });
    } else {
      existing.max_ms = Math.max(existing.max_ms, Math.round(ev.duration_ms * 10) / 10);
      existing.total_ms += ev.duration_ms;
      existing.count += 1;
    }
  }

  return Array.from(byPair.values())
    .map((entry) => ({
      source: entry.source,
      target: entry.target,
      max_ms: entry.max_ms,
      avg_ms: Math.round((entry.total_ms / Math.max(entry.count, 1)) * 10) / 10,
      count: entry.count,
    }))
    .sort((a, b) => b.max_ms - a.max_ms)
    .slice(0, 5);
}

function normalizeAutonomySummary(
  rawAutonomy: unknown,
  topology: ArchitectureTopologyPayload | null,
): ArchitectureAutonomySummary {
  if (rawAutonomy && typeof rawAutonomy === 'object') {
    const rec = rawAutonomy as Partial<ArchitectureAutonomySummary>;
    if (typeof rec.pct === 'number' && Number.isFinite(rec.pct)) {
      const gates = Array.isArray(rec.remaining_gates)
        ? rec.remaining_gates
            .filter((g): g is { node_id: string; title: string; reason: string } => Boolean(g && typeof g === 'object' && typeof g.node_id === 'string'))
            .map((g) => ({
              node_id: g.node_id.trim(),
              title: sanitizeBriefText(g.title || g.node_id, true) || g.node_id,
              reason: sanitizeBriefText(g.reason || '人工门控', false) || '人工门控',
            }))
        : [];
      return {
        pct: Math.max(0, Math.min(100, Math.round(rec.pct))),
        auto: typeof rec.auto === 'number' && Number.isFinite(rec.auto) ? rec.auto : 0,
        hybrid: typeof rec.hybrid === 'number' && Number.isFinite(rec.hybrid) ? rec.hybrid : 0,
        manual_gate: typeof rec.manual_gate === 'number' && Number.isFinite(rec.manual_gate) ? rec.manual_gate : gates.length,
        remaining_gates: gates,
      };
    }
  }

  if (!topology) {
    return { pct: 0, auto: 0, hybrid: 0, manual_gate: 0, remaining_gates: [] };
  }

  const ab = topology.summary?.automation_breakdown;
  const auto = ab?.auto ?? topology.nodes.filter((n) => n.automation_mode === 'auto').length;
  const hybrid = ab?.hybrid ?? topology.nodes.filter((n) => n.automation_mode === 'hybrid').length;
  const manual_gate = ab?.manual_gate ?? topology.nodes.filter((n) => n.automation_mode === 'manual_gate').length;
  const pct =
    typeof topology.summary?.automation_readiness_pct === 'number'
      ? Math.max(0, Math.min(100, Math.round(topology.summary.automation_readiness_pct)))
      : Math.round(((auto + 0.5 * hybrid) / Math.max(topology.nodes.length, 1)) * 100);

  const remaining_gates = topology.nodes
    .filter((n) => n.automation_mode === 'manual_gate')
    .slice()
    .sort((a, b) => STATUS_SEVERITY[b.status] - STATUS_SEVERITY[a.status])
    .map((n) => {
      const gateType: ArchitecturePipeGate['gateType'] =
        n.status === 'blocked' ? 'blocked' : n.status === 'warning' ? 'warning' : 'manual_gate';
      const copy = buildGateCopy(n, gateType);
      return {
        node_id: n.member_node_ids?.[0] ?? n.id,
        title: n.short_title || n.title,
        reason: sanitizeBriefText(copy.reason, false) || '人工门控',
      };
    });

  return { pct, auto, hybrid, manual_gate, remaining_gates };
}

export function normalizeLiveBrief(
  topology: ArchitectureTopologyPayload | null,
  liveEvents?: ArchitectureRecentEvent[],
): ArchitectureLiveBrief {
  const empty: ArchitectureLiveBrief = {
    doing: [],
    tasks: [],
    issues: [],
    blockers: [],
    outputs: [],
    freshness: [],
    evolution: [],
    guardrails: [],
    counts: {
      doing: 0,
      tasks: 0,
      issues: 0,
      blockers: 0,
      outputs: 0,
      freshness: 0,
      evolution: 0,
      guardrails: 0,
    },
    activity_ticks: [],
    slow_edges: [],
    autonomy: { pct: 0, auto: 0, hybrid: 0, manual_gate: 0, remaining_gates: [] },
  };
  if (!topology && (!liveEvents || liveEvents.length === 0)) {
    return empty;
  }

  let doing: ArchitectureLiveBriefItem[] = [];
  let tasks: ArchitectureLiveBriefItem[] = [];
  let issues: ArchitectureLiveBriefItem[] = [];
  let blockers: ArchitectureLiveBriefItem[] = [];
  let outputs: ArchitectureLiveBriefItem[] = [];
  let freshness: ArchitectureLiveBriefItem[] = [];
  let evolution: ArchitectureLiveBriefItem[] = [];
  let guardrails: ArchitectureLiveBriefItem[] = [];

  const lb = topology?.live_brief;
  const bc = lb?.counts;
  const hasCoreBackendBrief = Boolean(
    lb && (Array.isArray(lb.doing) || Array.isArray(lb.tasks) || Array.isArray(lb.issues) || Array.isArray(lb.blockers)),
  );

  if (hasCoreBackendBrief && lb) {
    doing = cloneBriefItems(lb.doing);
    tasks = cloneBriefItems(lb.tasks);
    issues = cloneBriefItems(lb.issues);
    blockers = cloneBriefItems(lb.blockers);
  } else if (topology) {
    const rt = topology.summary?.runtime;
    const witnessFlags = topology.summary?.active_witness_flags ?? {};

    if (rt) {
      if (rt.sessions_running > 0) {
        const item: ArchitectureLiveBriefItem = {
          id: 'synth-doing-sessions',
          title: `FinGPT 会话 (${rt.sessions_running})`,
          detail: 'FinGPT · 运行中',
          node_id: 'fingpt',
          href: '#/fingpt?view=ask',
          severity: 'success',
          status: 'running',
        };
        doing.push(item);
        tasks.push({ ...item, id: 'synth-task-sessions' });
      }
      if (rt.workflows_running > 0) {
        const item: ArchitectureLiveBriefItem = {
          id: 'synth-doing-workflows',
          title: `报告生成 (${rt.workflows_running})`,
          detail: '报告工作流 · 生成中',
          node_id: 'reports',
          href: '#/reports',
          severity: 'success',
          status: 'running',
        };
        doing.push(item);
        tasks.push({ ...item, id: 'synth-task-workflows-running' });
      }
      if (rt.workflows_total > 0) {
        tasks.push({
          id: 'synth-task-workflows-total',
          title: `报告工作流 (${rt.workflows_total})`,
          detail: `运行 ${rt.workflows_running} · 待审 ${rt.workflows_awaiting_review} · 缺数 ${rt.workflows_blocked}`,
          node_id: 'reports',
          href: '#/reports',
          severity: 'info',
          status: 'scheduled',
        });
      }
      if (rt.automation_events_total > 0) {
        tasks.push({
          id: 'synth-task-automation',
          title: `自动化调度 (${rt.automation_events_total})`,
          detail: rt.automation_events_failed > 0 ? `失败 ${rt.automation_events_failed}` : '正常',
          node_id: 'automation_gate',
          href: '#/settings/operations',
          severity: rt.automation_events_failed > 0 ? 'warning' : 'info',
          status: 'scheduled',
        });
      }
      if (rt.data_sources_failing > 0) {
        issues.push({
          id: 'synth-issue-sources',
          title: `异常源 (${rt.data_sources_failing})`,
          detail: `在线 ${rt.data_sources_callable}/${rt.data_sources_total} · 异常 ${rt.data_sources_failing}`,
          node_id: 'datahub',
          href: '#/settings/data',
          severity: 'warning',
          status: 'degraded',
          quick_action: { kind: 'probe_datahub', label: '复测' },
        });
      }
      if (rt.automation_events_failed > 0) {
        issues.push({
          id: 'synth-issue-automation-failed',
          title: `调度失败 (${rt.automation_events_failed})`,
          detail: '自动化调度 · 失败',
          node_id: 'automation_gate',
          href: '#/settings/operations',
          severity: 'danger',
          status: 'failed',
          quick_action: { kind: 'open_route', label: '处理' },
        });
      }
      if (rt.workflows_blocked > 0) {
        blockers.push({
          id: 'synth-blocker-workflows-blocked',
          title: `研报缺数 (${rt.workflows_blocked})`,
          detail: '报告工作流 · 缺数据',
          node_id: 'reports',
          href: '#/reports',
          severity: 'danger',
          status: 'blocked_data',
          quick_action: { kind: 'open_route', label: '补数' },
        });
      }
      if (rt.workflows_awaiting_review > 0) {
        blockers.push({
          id: 'synth-blocker-workflows-review',
          title: `研报待审 (${rt.workflows_awaiting_review})`,
          detail: '报告工作流 · 待审阅',
          node_id: 'reports',
          href: '#/reports',
          severity: 'warning',
          status: 'awaiting_review',
          quick_action: { kind: 'open_route', label: '审阅' },
        });
      }
      if (rt.rsi_pending_proposals > 0) {
        blockers.push({
          id: 'synth-blocker-rsi-proposals',
          title: `RSI 提案 (${rt.rsi_pending_proposals})`,
          detail: 'DataHub RSI · 待审批',
          node_id: 'rsi_datahub',
          href: '#/settings/data',
          severity: 'warning',
          status: 'pending_approval',
          quick_action: { kind: 'open_route', label: '审阅' },
        });
        tasks.push({
          id: 'synth-task-rsi-proposals',
          title: `RSI 提案 (${rt.rsi_pending_proposals})`,
          detail: `生效规则 ${rt.rsi_active_rules}`,
          node_id: 'rsi_datahub',
          href: '#/settings/data',
          severity: 'info',
          status: 'pending',
        });
      }
    }

    for (const [flagKey, active] of Object.entries(witnessFlags)) {
      if (!active) continue;
      const meta = WITNESS_FLAG_META[flagKey];
      if (!meta) continue;
      doing.push({
        id: `synth-witness-${flagKey}`,
        title: meta.title,
        detail: meta.detail,
        node_id: meta.node_id,
        href: meta.href,
        severity: 'success',
        status: 'running',
      });
    }

    // Supplement from blocked/warning nodes if not already represented
    const coveredIssueNodes = new Set(issues.map((i) => i.node_id));
    const coveredBlockerNodes = new Set(blockers.map((b) => b.node_id));
    for (const node of topology.nodes) {
      const targetNodeId = node.member_node_ids?.[0] ?? node.id;
      const opMetric = node.metrics.find(isOperationalMetric);
      if (node.status === 'blocked' && !coveredBlockerNodes.has(targetNodeId) && !coveredBlockerNodes.has(node.id)) {
        coveredBlockerNodes.add(targetNodeId);
        blockers.push({
          id: `synth-node-blocked-${node.id}`,
          title: `${node.short_title} 已阻塞`,
          detail: opMetric ? `${opMetric.label} ${opMetric.value}` : node.summary,
          node_id: targetNodeId,
          href: node.href,
          severity: 'danger',
          status: 'blocked',
        });
      } else if (node.status === 'warning' && !coveredIssueNodes.has(targetNodeId) && !coveredIssueNodes.has(node.id)) {
        coveredIssueNodes.add(targetNodeId);
        issues.push({
          id: `synth-node-warning-${node.id}`,
          title: `${node.short_title} 待关注`,
          detail: opMetric ? `${opMetric.label} ${opMetric.value}` : node.summary,
          node_id: targetNodeId,
          href: node.href,
          severity: 'warning',
          status: 'warning',
        });
      }
    }
  }

  // Dimensions 5–8: preserve backend arrays when present, otherwise synthesize graceful fallbacks
  const rt = topology?.summary?.runtime;

  if (Array.isArray(lb?.outputs)) {
    outputs = cloneBriefItems(lb.outputs);
  } else if (topology && rt) {
    const completedWorkflows = Math.max(
      0,
      rt.workflows_total - rt.workflows_running - rt.workflows_blocked - rt.workflows_awaiting_review,
    );
    if (completedWorkflows > 0) {
      outputs.push({
        id: 'synth-output-reports',
        title: `已就绪报告工作流 (${completedWorkflows})`,
        detail: `共配置 ${rt.workflows_total} 条报告工作流，${completedWorkflows} 条处于完成或就绪状态`,
        node_id: 'reports',
        href: '#/reports',
        severity: 'success',
        status: 'completed',
      });
    }
    const completedSessions = Math.max(0, rt.sessions_total - rt.sessions_running);
    if (completedSessions > 0) {
      outputs.push({
        id: 'synth-output-sessions',
        title: `已完成研究会话 (${completedSessions})`,
        detail: `FinGPT / Harness 累计留存 ${rt.sessions_total} 条研究会话`,
        node_id: 'fingpt',
        href: '#/fingpt?view=ask',
        severity: 'info',
        status: 'completed',
      });
    }
    const succeededAutomation = Math.max(0, rt.automation_events_total - rt.automation_events_failed);
    if (succeededAutomation > 0) {
      outputs.push({
        id: 'synth-output-delivery',
        title: `近期自动化完成回执 (${succeededAutomation})`,
        detail: `共记录 ${rt.automation_events_total} 次自动化执行，成功 ${succeededAutomation} 次`,
        node_id: 'delivery',
        href: '#/delivery',
        severity: 'success',
        status: 'completed',
      });
    }
  }

  if (Array.isArray(lb?.freshness)) {
    freshness = cloneBriefItems(lb.freshness);
  } else if (topology) {
    if (rt && rt.data_sources_total > 0) {
      freshness.push({
        id: 'synth-freshness-datahub',
        title: `DataHub 数据源可用水位 (${rt.data_sources_callable}/${rt.data_sources_total})`,
        detail:
          rt.data_sources_failing > 0
            ? `其中 ${rt.data_sources_failing} 个已配置源存在探测异常，其余链路可正常调用`
            : '已配置数据源探测健康，可支撑实时行情与财报取数',
        node_id: 'datahub',
        href: '#/settings/data',
        severity: rt.data_sources_failing > 0 ? 'warning' : 'success',
        status: rt.data_sources_failing > 0 ? 'degraded' : 'healthy',
      });
    }
    const pitNode = topology.nodes.find(
      (n) => n.id === 'local_store' || n.member_node_ids?.includes('local_store'),
    );
    if (pitNode) {
      const st = nodeStatusLabel(pitNode.status);
      freshness.push({
        id: 'synth-freshness-pit',
        title: `本地 PIT 研究湖 · ${st.text}`,
        detail: pitNode.summary,
        node_id: 'local_store',
        href: pitNode.href || '#/settings/knowledge',
        severity: st.tone === 'neutral' ? 'info' : st.tone,
        status: pitNode.status,
      });
    }
  }

  if (Array.isArray(lb?.evolution)) {
    evolution = cloneBriefItems(lb.evolution);
  } else if (topology) {
    const ab = topology.summary?.automation_breakdown;
    const pct = topology.summary?.automation_readiness_pct ?? 0;
    evolution.push({
      id: 'synth-evolution-readiness',
      title: `系统自动化就绪度 ${pct}%`,
      detail: ab
        ? `全自动 ${ab.auto} 个 · 人机协同 ${ab.hybrid} 个 · 人工门控 ${ab.manual_gate} 个`
        : '按当前已挂载模块实时统计的自动化比例',
      node_id: 'rsi_research',
      href: '#/fingpt?view=projects',
      severity: pct >= 70 ? 'success' : 'info',
      status: 'measured',
    });
    if (rt && (rt.rsi_active_rules > 0 || rt.rsi_pending_proposals > 0)) {
      evolution.push({
        id: 'synth-evolution-datahub-rsi',
        title: `工具级 RSI 规则 (${rt.rsi_active_rules} 生效 / ${rt.rsi_pending_proposals} 待审)`,
        detail: '持续采样 DataHub 工具调用摩擦率并生成路由与参数优化提案',
        node_id: 'rsi_datahub',
        href: '#/settings/data',
        severity: rt.rsi_pending_proposals > 0 ? 'warning' : 'success',
        status: rt.rsi_pending_proposals > 0 ? 'pending_approval' : 'active',
      });
    }
    const manualNodes = topology.nodes.filter((n) => n.automation_mode === 'manual_gate').slice(0, 3);
    for (const mn of manualNodes) {
      const targetId = mn.member_node_ids?.[0] ?? mn.id;
      evolution.push({
        id: `synth-evolution-gate-${mn.id}`,
        title: `人工门控瓶颈：${mn.short_title}`,
        detail: '该节点当前为人工门控，为低风险场景配置校验白名单可显著提升整体自治率',
        node_id: targetId,
        href: mn.href,
        severity: 'warning',
        status: 'manual_gate',
      });
    }
  }

  if (Array.isArray(lb?.guardrails)) {
    guardrails = cloneBriefItems(lb.guardrails);
  } else if (topology) {
    guardrails.push({
      id: 'synth-guardrail-baseline',
      title: `代码基线 ${topology.git_head || 'local'}`,
      detail: `实时自省挂载 ${topology.summary.total_routes} 条路由 · ${topology.summary.total_py_files} 个后端文件 · ${topology.summary.ast_verified_edges} 条 AST 校验链路`,
      node_id: 'operations',
      href: '#/settings/operations',
      severity: 'info',
      status: 'verified',
      at: topology.generated_at,
    });
    if (topology.summary.discovered_nodes > 0) {
      guardrails.push({
        id: 'synth-guardrail-discovered',
        title: `自动发现新增模块 (${topology.summary.discovered_nodes})`,
        detail: '检测到未登记在静态清单中的新源码域，建议核对架构基线与边界门禁',
        node_id: 'operations',
        href: '#/overview',
        severity: 'warning',
        status: 'discovered',
      });
    }
  }

  // Merge fresh real SSE operations (within last 20s) into doing / issues
  const nowMs = Date.now();
  const existingDoingKeys = new Set(doing.map((d) => `${d.id}`));
  const existingDoingSig = new Set(doing.map((d) => `${d.node_id}:${d.title}`));
  const existingIssueKeys = new Set(issues.map((i) => `${i.id}`));
  const existingIssueSig = new Set(issues.map((i) => `${i.node_id}:${i.title}`));

  let addedDoing = 0;
  let addedIssues = 0;

  for (const ev of liveEvents ?? []) {
    if (!isFreshLiveEvent(ev, nowMs)) continue;
    if (!isBusinessLiveEvent(ev)) continue;
    const desc = describeLiveOperation(ev, topology);
    const itemId = `sse-${ev.id}`;
    const sig = `${ev.node_id}:${desc.label}`;
    const href = resolveNodeHref(ev.node_id, topology);

    if (desc.failed) {
      if (existingIssueKeys.has(itemId) || existingIssueSig.has(sig)) continue;
      existingIssueKeys.add(itemId);
      existingIssueSig.add(sig);
      issues.unshift({
        id: itemId,
        title: `${desc.label} 失败`,
        detail: desc.routeSummary,
        node_id: ev.node_id,
        href,
        severity: 'danger',
        status: 'failed',
        at: ev.at,
        quick_action: { kind: 'ask_fingpt', label: '排查' },
      });
      addedIssues += 1;
    } else {
      if (existingDoingKeys.has(itemId) || existingDoingSig.has(sig)) continue;
      existingDoingKeys.add(itemId);
      existingDoingSig.add(sig);
      doing.unshift({
        id: itemId,
        title: desc.label,
        detail: desc.routeSummary,
        node_id: ev.node_id,
        href,
        severity: desc.tone === 'warning' ? 'warning' : 'success',
        status: 'running',
        at: ev.at,
      });
      addedDoing += 1;
    }
  }

  // Deduplicate doing, blockers, and issues after sanitization and fresh SSE merge
  const dedupedDoing = dedupeDoingItems(doing);
  const dedupedBlockers = dedupeCountedItems(blockers, true);
  const dedupedIssues = dedupeCountedItems(issues, false);

  doing = dedupedDoing.items;
  blockers = dedupedBlockers.items;
  issues = dedupedIssues.items;

  const activity_ticks = normalizeActivityTicks(lb?.activity_ticks, liveEvents, topology);
  const slow_edges = normalizeSlowEdges(lb?.slow_edges, liveEvents);
  const autonomy = normalizeAutonomySummary(lb?.autonomy, topology);

  return {
    doing,
    tasks,
    issues,
    blockers,
    outputs,
    freshness,
    evolution,
    guardrails,
    counts: {
      doing:
        typeof bc?.doing === 'number'
          ? Math.max(doing.length, bc.doing - dedupedDoing.removed + addedDoing)
          : doing.length,
      tasks: typeof bc?.tasks === 'number' ? Math.max(tasks.length, bc.tasks) : tasks.length,
      issues:
        typeof bc?.issues === 'number'
          ? Math.max(issues.length, bc.issues - dedupedIssues.removed + addedIssues)
          : issues.length,
      blockers:
        typeof bc?.blockers === 'number'
          ? Math.max(blockers.length, bc.blockers - dedupedBlockers.removed)
          : blockers.length,
      outputs: typeof bc?.outputs === 'number' ? Math.max(outputs.length, bc.outputs) : outputs.length,
      freshness: typeof bc?.freshness === 'number' ? Math.max(freshness.length, bc.freshness) : freshness.length,
      evolution: typeof bc?.evolution === 'number' ? Math.max(evolution.length, bc.evolution) : evolution.length,
      guardrails: typeof bc?.guardrails === 'number' ? Math.max(guardrails.length, bc.guardrails) : guardrails.length,
    },
    activity_ticks,
    slow_edges,
    autonomy,
  };
}

// ============================================================================
// Flagship Directions 3, 4, 6, 9, 10 Helpers
// ============================================================================

const CONTROL_CHANNEL_NODE_IDS: ReadonlySet<string> = new Set([
  'dq_governance',
  'veto_validation',
  'veto_gate',
  'automation_gate',
  'operations',
  'macro_governance',
  'dh_gov_rsi_routes',
  'dh_connections',
]);

export function getEdgeChannel(edge: ArchitectureEdge): ArchitectureEdgeChannel {
  if (edge.channel === 'data' || edge.channel === 'control' || edge.channel === 'rsi') {
    return edge.channel;
  }
  if (edge.kind === 'rsi_feedback') {
    return 'rsi';
  }
  if (CONTROL_CHANNEL_NODE_IDS.has(edge.source) || CONTROL_CHANNEL_NODE_IDS.has(edge.target)) {
    return 'control';
  }
  return 'data';
}

const BUSINESS_ACTION_PATH_RE =
  /\/(?:execute|probes?|sync|runs?|verify|analyze|backtest|refresh|dispatch|generate)(?:\/|\?|$)|\/data\/tools\/|\/datahub\/execution/i;

const PASSIVE_POLL_PATH_RE =
  /^\/api\/research\/(?:operations(?:\/|$)|assets(?:\/|\?|$)|reports(?:\/|\?|$)|report-workflows(?:\/|\?|$)|data\/catalog(?:\/|\?|$)|fingpt(?:\/sessions)?(?:\/|\?|$)|fingpt-harness\/sessions(?:\/|\?|$)|sessions(?:\/|\?|$)|navigation(?:\/|\?|$)|notifications(?:\/|\?|$)|today(?:\/|\?|$)|market\/ticker(?:\/|\?|$)|intel\/flash(?:\/|\?|$)|resident(?:\/|\?|$))/i;

export function isBusinessLiveEvent(ev: ArchitectureRecentEvent): boolean {
  if (ev.tone === 'danger' || extractHttpErrorCode(ev) !== null) {
    return true;
  }

  let method = (ev.method || '').trim().toUpperCase();
  const titleText = (ev.title || '').trim();
  if (!method) {
    const titleMethodMatch = titleText.match(/^(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\b/i);
    if (titleMethodMatch) {
      method = titleMethodMatch[1].toUpperCase();
    }
  }

  if (method && method !== 'GET' && method !== 'HEAD' && method !== 'OPTIONS') {
    return true;
  }

  let path = (ev.path || '').trim();
  if (!path) {
    const titlePathMatch = titleText.match(/(\/api\/[^\s?#]+|\/mcp[^\s?#]*)/i);
    if (titlePathMatch) {
      path = titlePathMatch[1];
    }
  }

  if (path && BUSINESS_ACTION_PATH_RE.test(path)) {
    return true;
  }
  if (path && PASSIVE_POLL_PATH_RE.test(path)) {
    return false;
  }
  if (method === 'GET' || method === 'HEAD' || method === 'OPTIONS') {
    return false;
  }
  return Boolean(path || titleText);
}

export interface NodePodStatus {
  state: 'running' | 'blocked' | 'warning' | 'idle';
  headline: string;
  roleHint: string;
  progressPct?: number;
  doingCount: number;
  blockerCount: number;
  issueCount: number;
}

const NODE_ROLE_HINTS: Readonly<Record<string, string>> = {
  // Global 19 modules (+ aliases)
  datahub: '多源行情与财务中枢',
  local_store: '本地不可变历史仓',
  knowledge: '研报图谱与知识检索',
  mcp_bridge: '外部 Harness 与本机桥',
  dq_governance: '数据源准入与质量门',
  veto_validation: '五红线排雷与策略验证',
  veto_gate: '五红线排雷与策略验证',
  automation_gate: '定时调度与人工审批门',
  rsi_datahub: '工具摩擦监控与自修复',
  logic_os: '投资主线与四源裁决',
  fingpt: '多底座 AI 深度研究',
  capabilities: '原子技能与专家路由',
  market: '三地指数与板块广度',
  assets: '个股 K 线与 F9 共振',
  intel: '快讯研报与财经日历',
  strategy: '宏观配置与四席模拟',
  strategy_sim: '宏观配置与四席模拟',
  reports: '研报模板生产与审阅',
  delivery: '成果归档与多渠道外发',
  rsi_research: '研报复现与自进化',
  operations: '运行健康与存储审计',

  // Macro 9 hubs
  macro_datahub: '多源行情与财务中枢',
  macro_knowledge_lake: 'PIT 湖、知识库与桥接',
  macro_governance: '风控排雷与审批闸门',
  macro_logic: '投资主线与四源裁决',
  macro_fingpt: '多底座 AI 编排中枢',
  macro_terminals: '三地行情与个股终端',
  macro_intel_strategy: '实时情报与策略模拟',
  macro_reports: '研报生产与成果外发',
  macro_rsi: '研究与工具自进化闭环',

  // DataHub 13 internal subnodes
  dh_http_routes: 'HTTP 与执行路由入口',
  dh_gov_rsi_routes: '准入治理与 RSI 路由',
  dh_contracts: '四通道统一任务契约',
  dh_core: '目录规划与 PIT 门面',
  dh_broker_engine: '多源选路互证与降级',
  dh_connections: '凭据管理与健康探针',
  dh_snapshots: '不可变快照证据归档',
  dh_warehouse: 'WorkDisk PIT 读穿',
  dh_bridge: '非主租户本机代理桥',
  dh_prov_commercial: 'Wind/天软/iFinD 源',
  dh_prov_gj_mysql: '国金与量化 MySQL',
  dh_prov_public: '开源公开行情接口',
  dh_prov_mcp_intel: '金融 MCP 与宏观源',
};

function matchesNodeId(node: ArchitectureNode, targetId: string): boolean {
  if (!targetId) return false;
  if (node.id === targetId) return true;
  if (node.member_node_ids?.includes(targetId)) return true;
  const alias = NODE_ID_ALIASES[targetId];
  if (alias && (node.id === alias || node.member_node_ids?.includes(alias))) return true;
  return false;
}

function getNodeRoleHint(node: ArchitectureNode): string {
  const direct = NODE_ROLE_HINTS[node.id];
  if (direct) return direct;
  const raw = (node.summary || '').trim().split(/[。；，,]/)[0]?.trim() || node.title;
  return raw.length > 11 ? `${raw.slice(0, 10)}…` : raw;
}

function clampHeadline(text: string, maxLen = 18): string {
  const clean = text.trim();
  return clean.length > maxLen ? `${clean.slice(0, maxLen - 1)}…` : clean;
}

function compactMetricLabel(label: string): string {
  const clean = label.trim();
  if (clean === '数据阻塞') return '缺数';
  if (clean === '待审阅') return '待审';
  if (clean === '活跃会话') return '会话';
  if (clean === '可用源') return '在线';
  if (clean === '异常源') return '异常';
  if (clean === '待审批') return '待批';
  if (clean === '待审提案') return '提案';
  return clean;
}

export function buildNodePodStatus(
  node: ArchitectureNode,
  liveBrief: ArchitectureLiveBrief,
): NodePodStatus {
  const matchedDoing = liveBrief.doing.filter((item) => matchesNodeId(node, item.node_id));
  const matchedBlockers = liveBrief.blockers.filter((item) => matchesNodeId(node, item.node_id));
  const matchedIssues = liveBrief.issues.filter((item) => matchesNodeId(node, item.node_id));

  const doingCount = matchedDoing.length;
  const blockerCount = matchedBlockers.length;
  const issueCount = matchedIssues.length;
  const roleHint = getNodeRoleHint(node);
  const opMetrics = node.metrics.filter(isOperationalMetric);

  // 1. Blocked (highest priority)
  if (blockerCount > 0 || node.status === 'blocked') {
    let headline = '';
    if (matchesNodeId(node, 'reports')) {
      const reviewCnt = matchedBlockers.filter((b) => b.status === 'awaiting_review').length;
      const blockedCnt = matchedBlockers.filter((b) => b.status === 'blocked_data').length;
      const parts: string[] = [];
      if (reviewCnt > 0) parts.push(`待审 ${reviewCnt}`);
      if (blockedCnt > 0) parts.push(`缺数 ${blockedCnt}`);
      if (parts.length > 0) {
        headline = parts.join(' · ');
      }
    }
    if (!headline) {
      const alertMetrics = opMetrics.filter((m) => m.tone === 'danger' || m.tone === 'warning').slice(0, 2);
      if (alertMetrics.length > 0) {
        headline = alertMetrics.map((m) => `${compactMetricLabel(m.label)} ${m.value}`).join(' · ');
      } else if (blockerCount === 1) {
        headline = clampHeadline(matchedBlockers[0].title, 12);
      } else if (blockerCount > 1) {
        headline = `阻塞 ${blockerCount}`;
      } else {
        headline = '阻塞';
      }
    }
    return {
      state: 'blocked',
      headline,
      roleHint,
      progressPct: 35,
      doingCount,
      blockerCount,
      issueCount,
    };
  }

  // 2. Running
  if (doingCount > 0 || node.status === 'active') {
    let headline = '';
    if (matchesNodeId(node, 'fingpt') && doingCount > 0) {
      headline = `会话 ${doingCount}`;
    } else if (doingCount === 1) {
      headline = clampHeadline(matchedDoing[0].title, 12);
    } else if (doingCount > 1) {
      headline = `运行 ${doingCount}`;
    } else if (opMetrics.length > 0) {
      headline = `${compactMetricLabel(opMetrics[0].label)} ${opMetrics[0].value}`;
    } else {
      headline = '运行中';
    }
    return {
      state: 'running',
      headline,
      roleHint,
      progressPct: 68,
      doingCount,
      blockerCount,
      issueCount,
    };
  }

  // 3. Warning
  if (issueCount > 0 || node.status === 'warning') {
    let headline = '';
    if (matchesNodeId(node, 'datahub')) {
      const avail = opMetrics.find((m) => m.label.includes('可用源'));
      const fail = opMetrics.find((m) => m.label.includes('异常'));
      if (avail && fail) {
        headline = `异常 ${fail.value} · ${avail.value}`;
      } else if (avail && issueCount > 0) {
        headline = `异常 ${issueCount} · ${avail.value}`;
      } else if (fail) {
        headline = `异常 ${fail.value}`;
      } else if (avail) {
        headline = `在线 ${avail.value}`;
      }
    }
    if (!headline) {
      const warnMetrics = opMetrics.filter((m) => m.tone === 'warning' || m.tone === 'danger').slice(0, 2);
      if (warnMetrics.length > 0) {
        headline = warnMetrics.map((m) => `${compactMetricLabel(m.label)} ${m.value}`).join(' · ');
      } else if (issueCount === 1) {
        headline = clampHeadline(matchedIssues[0].title, 12);
      } else if (issueCount > 1) {
        headline = `异常 ${issueCount}`;
      } else {
        headline = '异常';
      }
    }
    return {
      state: 'warning',
      headline,
      roleHint,
      progressPct: 72,
      doingCount,
      blockerCount,
      issueCount,
    };
  }

  // 4. Idle
  return {
    state: 'idle',
    headline: '',
    roleHint,
    doingCount: 0,
    blockerCount: 0,
    issueCount: 0,
  };
}

export interface TraceLineageResult {
  anchorNodeId: string;
  nodeIds: Set<string>;
  edgeIds: Set<string>;
  upstreamIds: string[];
  downstreamIds: string[];
  chainSummary: string;
}

export function computeTraceLineage(
  anchorNodeId: string,
  topology: ArchitectureTopologyPayload,
): TraceLineageResult {
  const nodeById = new Map<string, ArchitectureNode>(topology.nodes.map((n) => [n.id, n]));
  const stageOrderById = new Map<string, number>(topology.stages.map((s) => [s.id, s.order]));

  const resolvedAnchor = nodeById.has(anchorNodeId)
    ? anchorNodeId
    : (topology.nodes.find((n) => matchesNodeId(n, anchorNodeId))?.id ?? anchorNodeId);

  const nodeIds = new Set<string>([resolvedAnchor]);
  const edgeIds = new Set<string>();
  const upstreamIds: string[] = [];
  const downstreamIds: string[] = [];

  const dataflowEdges = topology.edges.filter((e) => e.kind === 'dataflow');
  const MAX_TRACE_NODES = 6;
  const MAX_UPSTREAM_NODES = 4;
  const MAX_DOWNSTREAM_NODES = 2;
  const MAX_UP_DEPTH = 4;
  const MAX_DOWN_DEPTH = 2;

  const scoreSpineEdge = (
    edge: ArchitectureEdge,
    currId: string,
    nextId: string,
    direction: 'up' | 'down',
  ): number => {
    const currNode = nodeById.get(currId);
    const nextNode = nodeById.get(nextId);
    const currOrd = stageOrderById.get(currNode?.stage ?? '') ?? 0;
    const nextOrd = stageOrderById.get(nextNode?.stage ?? '') ?? 0;
    // Stage order goes L5 (1) -> L1 (5): upstream moves toward higher order, downstream toward lower order.
    const progressDelta = direction === 'up' ? nextOrd - currOrd : currOrd - nextOrd;

    let score = 0;
    if (progressDelta === 1) score += 32;
    else if (progressDelta >= 2) score += 22;
    else if (progressDelta === 0) score += direction === 'down' ? 8 : 4;
    else score -= 12;

    const channel = getEdgeChannel(edge);
    if (channel === 'data') score += 14;
    else if (channel === 'control') score += 12;

    if (nextNode) {
      const scale = getNodeVisualScale(nextNode);
      if (scale === 'hero') score += 10;
      else if (scale === 'standard') score += 4;
    }

    if (edge.active) score += 8;
    if (edge.verified_by_ast) score += 4;
    score += Math.min(edge.ast_imports, 4);
    return score;
  };

  // Surgical Upstream Spine: at most 2 direct parents, then top-1 primary parent per hop
  const upVisited = new Set<string>([resolvedAnchor]);
  const upChildOf = new Map<string, string>(); // node -> child closer to anchor
  const upQueue: { id: string; depth: number }[] = [{ id: resolvedAnchor, depth: 0 }];
  while (
    upQueue.length > 0 &&
    upstreamIds.length < MAX_UPSTREAM_NODES &&
    nodeIds.size < MAX_TRACE_NODES
  ) {
    const curr = upQueue.shift()!;
    if (curr.depth >= MAX_UP_DEPTH) continue;
    const candidates = dataflowEdges
      .filter((edge) => edge.target === curr.id && nodeById.has(edge.source) && !upVisited.has(edge.source))
      .sort((a, b) => scoreSpineEdge(b, curr.id, b.source, 'up') - scoreSpineEdge(a, curr.id, a.source, 'up'));

    const branchLimit = curr.depth === 0 ? 2 : 1;
    let picked = 0;
    for (const edge of candidates) {
      if (picked >= branchLimit) break;
      if (upstreamIds.length >= MAX_UPSTREAM_NODES || nodeIds.size >= MAX_TRACE_NODES) break;
      upVisited.add(edge.source);
      upChildOf.set(edge.source, curr.id);
      nodeIds.add(edge.source);
      edgeIds.add(edge.id);
      upstreamIds.push(edge.source);
      upQueue.push({ id: edge.source, depth: curr.depth + 1 });
      picked += 1;
    }
  }

  // Surgical Downstream Spine: top 1-2 direct children, then top-1 primary child per hop
  const downVisited = new Set<string>([resolvedAnchor]);
  const downParentOf = new Map<string, string>(); // node -> parent closer to anchor
  const downQueue: { id: string; depth: number }[] = [{ id: resolvedAnchor, depth: 0 }];
  while (
    downQueue.length > 0 &&
    downstreamIds.length < MAX_DOWNSTREAM_NODES &&
    nodeIds.size < MAX_TRACE_NODES
  ) {
    const curr = downQueue.shift()!;
    if (curr.depth >= MAX_DOWN_DEPTH) continue;
    const candidates = dataflowEdges
      .filter((edge) => edge.source === curr.id && nodeById.has(edge.target) && !downVisited.has(edge.target))
      .sort((a, b) => scoreSpineEdge(b, curr.id, b.target, 'down') - scoreSpineEdge(a, curr.id, a.target, 'down'));

    const branchLimit = curr.depth === 0 && nodeIds.size <= 4 ? 2 : 1;
    let picked = 0;
    for (const edge of candidates) {
      if (picked >= branchLimit) break;
      if (downstreamIds.length >= MAX_DOWNSTREAM_NODES || nodeIds.size >= MAX_TRACE_NODES) break;
      downVisited.add(edge.target);
      downParentOf.set(edge.target, curr.id);
      nodeIds.add(edge.target);
      edgeIds.add(edge.id);
      downstreamIds.push(edge.target);
      downQueue.push({ id: edge.target, depth: curr.depth + 1 });
      picked += 1;
    }
  }

  // Direct RSI feedback edge touching anchor (keep strictly within MAX_TRACE_NODES cap)
  const directRsi = topology.edges
    .filter(
      (edge) =>
        edge.kind === 'rsi_feedback' &&
        (edge.source === resolvedAnchor || edge.target === resolvedAnchor),
    )
    .sort((a, b) => Number(b.active) - Number(a.active) || b.ast_imports - a.ast_imports);

  for (const edge of directRsi) {
    const partnerId = edge.source === resolvedAnchor ? edge.target : edge.source;
    if (!nodeById.has(partnerId)) continue;
    if (nodeIds.has(partnerId)) {
      edgeIds.add(edge.id);
    } else if (nodeIds.size < MAX_TRACE_NODES) {
      nodeIds.add(partnerId);
      edgeIds.add(edge.id);
      break;
    }
  }

  // Build crisp representative chainSummary: [deepest L1-ish upstream] -> anchor -> [deepest L5-ish downstream]
  const pickDeepest = (ids: string[], preferHighOrder: boolean): string | null => {
    if (ids.length === 0) return null;
    let best = ids[0];
    let bestOrder = stageOrderById.get(nodeById.get(best)?.stage ?? '') ?? 0;
    for (const id of ids.slice(1)) {
      const ord = stageOrderById.get(nodeById.get(id)?.stage ?? '') ?? 0;
      if (preferHighOrder ? ord > bestOrder : ord < bestOrder) {
        best = id;
        bestOrder = ord;
      }
    }
    return best;
  };

  const upChain: string[] = [];
  const rootUp = pickDeepest(upstreamIds, true);
  if (rootUp) {
    let cursor: string | undefined = rootUp;
    const seen = new Set<string>();
    while (cursor && cursor !== resolvedAnchor && !seen.has(cursor) && upChain.length < 4) {
      seen.add(cursor);
      upChain.push(cursor);
      cursor = upChildOf.get(cursor);
    }
  }

  const downChain: string[] = [];
  const leafDown = pickDeepest(downstreamIds, false);
  if (leafDown) {
    let cursor: string | undefined = leafDown;
    const seen = new Set<string>();
    while (cursor && cursor !== resolvedAnchor && !seen.has(cursor) && downChain.length < 4) {
      seen.add(cursor);
      downChain.unshift(cursor);
      cursor = downParentOf.get(cursor);
    }
  }

  const labelOf = (id: string): string => {
    const n = nodeById.get(id);
    return n?.short_title || n?.title || id;
  };

  const orderedChain = [...upChain.slice(-3), resolvedAnchor, ...downChain.slice(0, 2)];
  const chainSummary = orderedChain.map(labelOf).join(' → ');

  return {
    anchorNodeId: resolvedAnchor,
    nodeIds,
    edgeIds,
    upstreamIds,
    downstreamIds,
    chainSummary,
  };
}

export function buildBriefItemFixPrompt(
  item: ArchitectureLiveBriefItem,
  topology: ArchitectureTopologyPayload,
): string {
  const nodeMap = new Map<string, string>(topology.nodes.map((n) => [n.id, n.title]));
  const node =
    topology.nodes.find((n) => n.id === item.node_id) ??
    topology.nodes.find((n) => matchesNodeId(n, item.node_id));
  const lineage = node ? computeTraceLineage(node.id, topology) : null;

  const severityLabel =
    item.severity === 'danger'
      ? '严重/阻塞'
      : item.severity === 'warning'
        ? '待关注/告警'
        : item.severity === 'success'
          ? '运行中'
          : '信息';

  const lines: string[] = [
    `# RWB 实时态势诊断与修复任务`,
    `- **问题/阻塞项**：${item.title} (\`${item.id}\`)`,
    `- **当前级别**：${severityLabel} · 状态 \`${item.status}\`${item.at ? ` · 时间 ${item.at}` : ''}`,
    `- **归属模块**：${node ? `${node.title} (\`${node.id}\`)` : `\`${item.node_id}\``} · 入口 \`${item.href}\``,
    `- **代码基线**：Git \`${topology.git_head || 'unknown'}\` · 拓扑哈希 \`${topology.topology_hash}\``,
  ];

  if (lineage) {
    lines.push(`- **上下游影响链路**：${lineage.chainSummary}`);
  }

  lines.push(
    ``,
    `## 现场详情`,
    item.detail.trim() || '（无补充详情，请结合下列源码与路由进一步定位）',
    ``,
    `## 关联模块源码与路由（实时自省）`,
  );

  if (node) {
    lines.push(...formatNodeEvidenceSection(node, topology.edges, nodeMap));
  } else {
    lines.push(`- 当前拓扑快照中未直接挂载模块 \`${item.node_id}\`，请对照后端路由与运行日志排查。`);
  }

  lines.push(
    ``,
    `## 期望输出`,
    `1. 结合上述真实源码与路由定位直接根因及受影响下游范围；`,
    `2. 给出最小可逆的修复/解阻方案（含是否可转为低风险自动放行）；`,
    `3. 列出对应的测试或探针验收命令。`,
  );

  return lines.join('\n');
}

// ============================================================================
// v10 Top-1% Flagship Helpers (Directions 5, 6, 8, 9, 10)
// ============================================================================

export interface BlastRadiusResult {
  sourceNodeId: string;
  directIds: Set<string>;
  indirectIds: Set<string>;
  edgeIds: Set<string>;
  affectedBlockers: number;
  summary: string;
}

export function computeBlastRadius(
  sourceNodeId: string,
  topology: ArchitectureTopologyPayload,
  liveBrief?: ArchitectureLiveBrief | null,
): BlastRadiusResult {
  const nodeById = new Map<string, ArchitectureNode>(topology.nodes.map((n) => [n.id, n]));
  const resolvedSource = nodeById.has(sourceNodeId)
    ? sourceNodeId
    : (topology.nodes.find((n) => matchesNodeId(n, sourceNodeId))?.id ?? sourceNodeId);

  const directIds = new Set<string>();
  const indirectIds = new Set<string>();
  const edgeIds = new Set<string>();

  const forwardEdges = topology.edges.filter((edge) => {
    if (edge.kind === 'code_import' || edge.kind === 'rsi_feedback') return false;
    const ch = getEdgeChannel(edge);
    return ch === 'data' || ch === 'control';
  });

  const visitedDepth = new Map<string, number>([[resolvedSource, 0]]);
  const queue: { id: string; depth: number }[] = [{ id: resolvedSource, depth: 0 }];
  const MAX_DEPTH = 4;

  while (queue.length > 0) {
    const curr = queue.shift()!;
    if (curr.depth >= MAX_DEPTH) continue;
    for (const edge of forwardEdges) {
      if (edge.source !== curr.id) continue;
      if (!nodeById.has(edge.target)) continue;
      if (edge.target === resolvedSource) continue;

      const nextDepth = curr.depth + 1;
      const prevDepth = visitedDepth.get(edge.target);
      edgeIds.add(edge.id);

      if (prevDepth === undefined) {
        visitedDepth.set(edge.target, nextDepth);
        if (nextDepth === 1) {
          directIds.add(edge.target);
        } else {
          indirectIds.add(edge.target);
        }
        queue.push({ id: edge.target, depth: nextDepth });
      }
    }
  }

  const impactedIds = new Set<string>([...directIds, ...indirectIds]);
  let affectedBlockers = 0;

  if (liveBrief) {
    for (const blocker of liveBrief.blockers) {
      const matched = Array.from(impactedIds).some((id) => {
        const node = nodeById.get(id);
        return node ? matchesNodeId(node, blocker.node_id) : id === blocker.node_id;
      });
      if (matched) {
        affectedBlockers += 1;
      }
    }
  } else {
    for (const id of impactedIds) {
      if (nodeById.get(id)?.status === 'blocked') {
        affectedBlockers += 1;
      }
    }
  }

  const totalImpacted = impactedIds.size;
  let summary = '末端节点 · 无下游波及';
  if (totalImpacted > 0) {
    if (affectedBlockers > 0) {
      summary = `波及 ${totalImpacted} 模块 · 含 ${affectedBlockers} 阻塞`;
    } else if (indirectIds.size > 0) {
      summary = `直接影响 ${directIds.size} · 间接波及 ${indirectIds.size}`;
    } else {
      summary = `直接影响 ${directIds.size} 模块`;
    }
  }

  return {
    sourceNodeId: resolvedSource,
    directIds,
    indirectIds,
    edgeIds,
    affectedBlockers,
    summary,
  };
}

export interface ArchitectureCommitFileChange {
  path: string;
  basename: string;
  insertions: number;
  deletions: number;
  node_id?: string | null;
}

export interface ArchitectureGitCommitItem {
  sha: string;
  short_sha: string;
  committed_at: string;
  subject: string;
  touched_nodes: string[];
  files_changed: number;
  insertions: number;
  deletions: number;
  change_type?: string;
  change_label?: string;
  title_zh?: string;
  summary_zh?: string;
  is_working_tree?: boolean;
  changed_files?: ArchitectureCommitFileChange[];
}

const COMMIT_CHANGE_LABELS: Readonly<Record<string, string>> = {
  wip: '当前改动',
  feat: '新增',
  fix: '修复',
  refactor: '重构',
  perf: '优化',
  docs: '文档',
  chore: '维护',
};

const COMMIT_FALLBACK_NODE_NAMES: Readonly<Record<string, string>> = {
  datahub: 'DataHub',
  local_store: 'PIT 研究湖',
  knowledge: '知识库',
  mcp_bridge: 'MCP 桥接',
  dq_governance: 'DQ 治理门',
  veto_validation: '排雷验证',
  veto_gate: '排雷验证',
  automation_gate: '调度审批门',
  rsi_datahub: '工具级 RSI',
  logic_os: 'Logic OS',
  fingpt: 'FinGPT 编排',
  capabilities: '能力中心',
  market: '市场全景',
  assets: '资产终端',
  intel: '情报日历',
  strategy: '策略模拟',
  strategy_sim: '策略模拟',
  reports: '报告工厂',
  delivery: '成果外发',
  rsi_research: '研究级 RSI',
  operations: '系统观测',
};

const COMMIT_TOPIC_ZH_RULES: readonly { pattern: RegExp; phrase: string }[] = [
  { pattern: /scrollbar|dock|flyout|header clipping/i, phrase: '侧栏弹层与顶栏样式' },
  { pattern: /pinyin|gb2312|gbk/i, phrase: '全字库中文拼音搜索' },
  { pattern: /projects?\s+workspace/i, phrase: '专题工作区界面' },
  { pattern: /secondary\s+sidebar/i, phrase: '次级侧边栏显示' },
  { pattern: /architecture\s+map|atlas/i, phrase: '架构文档与模块索引' },
  { pattern: /sensitivity/i, phrase: 'RSI 参数敏感度分析' },
  { pattern: /reports?\s+dock/i, phrase: '报告入口导航' },
  { pattern: /indicator|rule\s+recognition|benchmark/i, phrase: '指标规则识别与策略基准' },
  { pattern: /rebalance|position\s+drift/i, phrase: '月度调仓建议与持仓偏离诊断' },
  { pattern: /alert|pause/i, phrase: '暂停任务告警控制' },
  { pattern: /split|megafile|dockerfile/i, phrase: '核心大文件拆分与构建精简' },
  { pattern: /rbac|multiuser|audit|rate[-_\s]?limit/i, phrase: '多用户权限、审计与限流' },
  { pattern: /tracing|observability|telemetry|heartbeat/i, phrase: '全链路观测、缓存与慢查询监控' },
  { pattern: /datahub|source|probe/i, phrase: '数据源治理与健康探针' },
  { pattern: /fingpt/i, phrase: 'FinGPT 推理编排' },
  { pattern: /\blogic\b/i, phrase: 'Logic OS 逻辑引擎' },
  { pattern: /overview|architecture|topology/i, phrase: '全景架构流视图' },
];

export function resolveCommitChangeMeta(
  commit: Pick<ArchitectureGitCommitItem, 'change_type' | 'change_label' | 'is_working_tree' | 'subject'>,
): { changeType: string; changeLabel: string } {
  if (commit.is_working_tree || commit.change_type === 'wip') {
    return { changeType: 'wip', changeLabel: commit.change_label?.trim() || '当前改动' };
  }
  const explicit = (commit.change_type || '').trim().toLowerCase();
  if (explicit && COMMIT_CHANGE_LABELS[explicit]) {
    return { changeType: explicit, changeLabel: commit.change_label?.trim() || COMMIT_CHANGE_LABELS[explicit] };
  }
  const subj = (commit.subject || '').trim();
  const prefixMatch = subj.match(/^(feat|fix|refactor|perf|docs|chore|style|test|build|ci)(?:\([^)]*\))?!?:\s*/i);
  if (prefixMatch) {
    const raw = prefixMatch[1].toLowerCase();
    const mapped =
      raw === 'style' ? 'refactor' : raw === 'test' || raw === 'build' || raw === 'ci' ? 'chore' : raw;
    return {
      changeType: mapped,
      changeLabel: commit.change_label?.trim() || COMMIT_CHANGE_LABELS[mapped] || '维护',
    };
  }
  return { changeType: 'chore', changeLabel: commit.change_label?.trim() || '维护' };
}

function lookupCommitNodeName(
  nodeId: string,
  nodeNameMap?: ReadonlyMap<string, string> | Readonly<Record<string, string>>,
): string {
  if (nodeNameMap instanceof Map) {
    const found = nodeNameMap.get(nodeId);
    if (found) return found;
  } else if (nodeNameMap && typeof nodeNameMap === 'object') {
    const found = (nodeNameMap as Readonly<Record<string, string>>)[nodeId];
    if (found) return found;
  }
  return COMMIT_FALLBACK_NODE_NAMES[nodeId] || nodeId;
}

export function formatCommitTitleZh(
  commit: Pick<
    ArchitectureGitCommitItem,
    'title_zh' | 'subject' | 'touched_nodes' | 'files_changed' | 'change_type' | 'change_label' | 'is_working_tree'
  >,
  nodeNameMap?: ReadonlyMap<string, string> | Readonly<Record<string, string>>,
): string {
  if (typeof commit.title_zh === 'string' && commit.title_zh.trim()) {
    return commit.title_zh.trim();
  }

  const nodeNames = (commit.touched_nodes ?? []).map((id) => lookupCommitNodeName(id, nodeNameMap));
  if (commit.is_working_tree) {
    if (nodeNames.length === 0) return '当前未提交改动';
    if (nodeNames.length <= 2) return `当前未提交改动：${nodeNames.join('与')}`;
    return `当前未提交改动（涉及 ${nodeNames.length} 个模块）`;
  }

  const { changeLabel } = resolveCommitChangeMeta(commit);
  const rawSubject = (commit.subject || '').trim();
  const stripped = rawSubject
    .replace(/^(feat|fix|refactor|perf|docs|chore|style|test|build|ci)(?:\([^)]*\))?!?:\s*/i, '')
    .trim();

  const cjkCount = (stripped.match(/[\u4e00-\u9fff]/g) ?? []).length;
  if (cjkCount >= 3) {
    return stripped;
  }

  for (const rule of COMMIT_TOPIC_ZH_RULES) {
    if (rule.pattern.test(rawSubject)) {
      return `${changeLabel}${rule.phrase}`;
    }
  }

  if (nodeNames.length > 0) {
    const labelList = nodeNames.slice(0, 2).join('、');
    return `${changeLabel}${labelList}能力与实现`;
  }

  return `${changeLabel}系统能力与配置`;
}

export async function fetchArchitectureHistory(
  limit = 6,
  signal?: AbortSignal,
): Promise<ArchitectureGitCommitItem[]> {
  const safeLimit = Math.max(1, Math.min(12, Math.round(Number.isFinite(limit) ? limit : 6)));
  const url = withBase(`/api/research/operations/architecture-topology/history?limit=${safeLimit}`);
  const user = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  const headers: Record<string, string> = {};
  if (user) headers['X-RWB-Page-User'] = user;

  let response: Response;
  try {
    response = await fetch(url, {
      method: 'GET',
      credentials: 'same-origin',
      cache: 'no-store',
      headers,
      signal,
    });
  } catch (err) {
    if (signal?.aborted || (err instanceof DOMException && err.name === 'AbortError')) {
      throw err;
    }
    throw new Error('架构演进历史暂不可用，请稍后重试');
  }

  if (!response.ok) {
    throw new Error('架构演进历史暂不可用，请稍后重试');
  }

  let data: { commits?: unknown };
  try {
    data = (await response.json()) as { commits?: unknown };
  } catch {
    throw new Error('架构演进历史返回格式异常');
  }

  if (!Array.isArray(data?.commits)) return [];
  const items: ArchitectureGitCommitItem[] = [];
  for (const raw of data.commits) {
    if (!raw || typeof raw !== 'object') continue;
    const rec = raw as Partial<ArchitectureGitCommitItem>;
    if (typeof rec.sha !== 'string' || !rec.sha.trim()) continue;
    const touchedNodes = Array.isArray(rec.touched_nodes)
      ? rec.touched_nodes.filter((n): n is string => typeof n === 'string' && n.trim().length > 0)
      : [];
    const filesChanged =
      typeof rec.files_changed === 'number' && Number.isFinite(rec.files_changed) ? rec.files_changed : 0;
    const isWorkingTree = Boolean(rec.is_working_tree) || rec.sha.trim() === 'working-tree';
    const baseItem: ArchitectureGitCommitItem = {
      sha: rec.sha.trim(),
      short_sha:
        typeof rec.short_sha === 'string' && rec.short_sha.trim()
          ? rec.short_sha.trim()
          : isWorkingTree
            ? '当前'
            : rec.sha.slice(0, 7),
      committed_at: typeof rec.committed_at === 'string' ? rec.committed_at : '',
      subject: typeof rec.subject === 'string' ? rec.subject.trim() : '',
      touched_nodes: touchedNodes,
      files_changed: filesChanged,
      insertions: typeof rec.insertions === 'number' && Number.isFinite(rec.insertions) ? rec.insertions : 0,
      deletions: typeof rec.deletions === 'number' && Number.isFinite(rec.deletions) ? rec.deletions : 0,
      is_working_tree: isWorkingTree,
    };
    const { changeType, changeLabel } = resolveCommitChangeMeta({
      change_type: rec.change_type,
      change_label: rec.change_label,
      is_working_tree: isWorkingTree,
      subject: baseItem.subject,
    });
    const titleZh =
      typeof rec.title_zh === 'string' && rec.title_zh.trim()
        ? rec.title_zh.trim()
        : formatCommitTitleZh({ ...baseItem, change_type: changeType, change_label: changeLabel });
    const summaryZh =
      typeof rec.summary_zh === 'string' && rec.summary_zh.trim()
        ? rec.summary_zh.trim()
        : touchedNodes.length > 0
          ? `涉及 ${touchedNodes.length} 个模块 · 改 ${filesChanged} 文件`
          : `改 ${filesChanged} 文件`;

    const changedFiles: ArchitectureCommitFileChange[] = [];
    if (Array.isArray(rec.changed_files)) {
      for (const rawFile of rec.changed_files as unknown[]) {
        if (!rawFile || typeof rawFile !== 'object') continue;
        const f = rawFile as Partial<ArchitectureCommitFileChange>;
        if (typeof f.path !== 'string') continue;
        const cleanPath = f.path.trim();
        if (!cleanPath) continue;
        const basename =
          typeof f.basename === 'string' && f.basename.trim()
            ? f.basename.trim()
            : cleanPath.split('/').pop() || cleanPath;
        changedFiles.push({
          path: cleanPath,
          basename,
          insertions: typeof f.insertions === 'number' && Number.isFinite(f.insertions) ? f.insertions : 0,
          deletions: typeof f.deletions === 'number' && Number.isFinite(f.deletions) ? f.deletions : 0,
          node_id: typeof f.node_id === 'string' && f.node_id.trim() ? f.node_id.trim() : null,
        });
      }
    }

    items.push({
      ...baseItem,
      change_type: changeType,
      change_label: changeLabel,
      title_zh: titleZh,
      summary_zh: summaryZh,
      ...(changedFiles.length > 0 ? { changed_files: changedFiles } : {}),
    });
  }
  return items;
}

export interface ArchitectureCodeSymbol {
  name: string;
  kind: string;
  lineno: number;
  summary?: string;
}

export interface ArchitectureCodePeekPayload {
  path: string;
  total_lines: number;
  symbols: ArchitectureCodeSymbol[];
  preview: string;
  recent_logs: { at: string; label: string; detail: string; tone: string }[];
}

export async function fetchArchitectureCodePeek(
  relPath: string,
  nodeId?: string,
  signal?: AbortSignal,
): Promise<ArchitectureCodePeekPayload> {
  const params = new URLSearchParams({ path: relPath });
  if (nodeId && nodeId.trim()) {
    params.set('node_id', nodeId.trim());
  }
  const url = withBase(`/api/research/operations/architecture-topology/code-peek?${params.toString()}`);
  const user = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  const headers: Record<string, string> = {};
  if (user) headers['X-RWB-Page-User'] = user;

  let response: Response;
  try {
    response = await fetch(url, {
      method: 'GET',
      credentials: 'same-origin',
      cache: 'no-store',
      headers,
      signal,
    });
  } catch (err) {
    if (signal?.aborted || (err instanceof DOMException && err.name === 'AbortError')) {
      throw err;
    }
    throw new Error('源码预览暂不可用，请确认服务已启动');
  }

  if (!response.ok) {
    if (response.status === 400 || response.status === 403) {
      throw new Error('仅支持预览受管源码目录内的安全文件');
    }
    if (response.status === 404) {
      throw new Error('未找到对应的源码文件');
    }
    throw new Error('源码预览暂不可用，请稍后重试');
  }

  let data: Partial<ArchitectureCodePeekPayload>;
  try {
    data = (await response.json()) as Partial<ArchitectureCodePeekPayload>;
  } catch {
    throw new Error('源码预览返回格式异常');
  }

  const symbols: ArchitectureCodeSymbol[] = Array.isArray(data.symbols)
    ? data.symbols
        .filter((s): s is ArchitectureCodeSymbol => Boolean(s && typeof s === 'object' && typeof s.name === 'string'))
        .map((s) => ({
          name: s.name,
          kind: typeof s.kind === 'string' ? s.kind : 'symbol',
          lineno: typeof s.lineno === 'number' && Number.isFinite(s.lineno) ? s.lineno : 1,
          ...(typeof s.summary === 'string' && s.summary.trim() ? { summary: s.summary.trim() } : {}),
        }))
    : [];

  const recent_logs = Array.isArray(data.recent_logs)
    ? data.recent_logs
        .filter((l): l is { at: string; label: string; detail: string; tone: string } => Boolean(l && typeof l === 'object'))
        .map((l) => ({
          at: typeof l.at === 'string' ? l.at : '',
          label: sanitizeBriefText(typeof l.label === 'string' ? l.label : '', true) || '事件',
          detail: sanitizeBriefText(typeof l.detail === 'string' ? l.detail : '', false),
          tone: typeof l.tone === 'string' ? l.tone : 'info',
        }))
    : [];

  return {
    path: typeof data.path === 'string' ? data.path : relPath,
    total_lines: typeof data.total_lines === 'number' && Number.isFinite(data.total_lines) ? data.total_lines : 0,
    symbols,
    preview: typeof data.preview === 'string' ? data.preview : '',
    recent_logs,
  };
}

const MUTED_ISSUES_STORAGE_KEY = 'rwb.arch.muted-issues.v1';

export function readMutedIssueIds(
  storage: Pick<Storage, 'getItem'> | null | undefined = typeof window !== 'undefined' ? window.localStorage : null,
): string[] {
  if (!storage) return [];
  try {
    const raw = storage.getItem(MUTED_ISSUES_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    const seen = new Set<string>();
    const out: string[] = [];
    for (const item of parsed) {
      if (typeof item !== 'string') continue;
      const trimmed = item.trim();
      if (!trimmed || seen.has(trimmed)) continue;
      seen.add(trimmed);
      out.push(trimmed);
    }
    return out;
  } catch {
    return [];
  }
}

export function saveMutedIssueIds(
  ids: string[],
  storage: Pick<Storage, 'setItem'> | null | undefined = typeof window !== 'undefined' ? window.localStorage : null,
): void {
  if (!storage) return;
  try {
    const unique = Array.from(new Set(ids.map((id) => id.trim()).filter(Boolean)));
    storage.setItem(MUTED_ISSUES_STORAGE_KEY, JSON.stringify(unique));
  } catch {
    // Ignore quota / private mode storage errors
  }
}

export interface ArchitectureSearchHit {
  id: string;
  kind: 'node' | 'brief' | 'route' | 'file';
  nodeId: string;
  title: string;
  subtitle: string;
  drillInto?: boolean;
}

const SEARCH_KIND_TIEBREAKER: Readonly<Record<ArchitectureSearchHit['kind'], number>> = {
  node: 4,
  brief: 3,
  route: 2,
  file: 1,
};

export function searchArchitectureEntities(
  query: string,
  topology: ArchitectureTopologyPayload | null,
  liveBrief?: ArchitectureLiveBrief | null,
): ArchitectureSearchHit[] {
  const q = query.trim().toLowerCase();
  if (!q || !topology) return [];

  const scored: { hit: ArchitectureSearchHit; score: number }[] = [];
  const seenIds = new Set<string>();

  const pushHit = (hit: ArchitectureSearchHit, score: number) => {
    if (seenIds.has(hit.id)) return;
    seenIds.add(hit.id);
    scored.push({ hit, score });
  };

  // 1. Modules / Nodes
  for (const node of topology.nodes) {
    const idL = node.id.toLowerCase();
    const shortL = (node.short_title || '').toLowerCase();
    const titleL = (node.title || '').toLowerCase();
    const roleHint = getNodeRoleHint(node);
    const roleL = roleHint.toLowerCase();
    const sumL = (node.summary || '').toLowerCase();

    let score = 0;
    if (idL === q || shortL === q || titleL === q) score = 100;
    else if (shortL.startsWith(q) || titleL.startsWith(q) || idL.startsWith(q)) score = 94;
    else if (shortL.includes(q) || titleL.includes(q) || idL.includes(q)) score = 82;
    else if (roleL.includes(q) || sumL.includes(q)) score = 68;

    if (score > 0) {
      pushHit(
        {
          id: `node:${node.id}`,
          kind: 'node',
          nodeId: node.id,
          title: node.short_title || node.title,
          subtitle: roleHint,
          drillInto: true,
        },
        score,
      );
    }
  }

  // 2. Live Brief items (blockers, issues, doing, tasks, outputs)
  if (liveBrief) {
    const briefGroups: readonly { list: ArchitectureLiveBriefItem[]; tag: string; baseScore: number }[] = [
      { list: liveBrief.blockers, tag: '阻塞', baseScore: 84 },
      { list: liveBrief.issues, tag: '异常', baseScore: 78 },
      { list: liveBrief.doing, tag: '运行中', baseScore: 76 },
      { list: liveBrief.tasks, tag: '任务', baseScore: 70 },
      { list: liveBrief.outputs, tag: '成果', baseScore: 64 },
    ];
    for (const group of briefGroups) {
      for (const item of group.list) {
        const titleL = item.title.toLowerCase();
        const detailL = item.detail.toLowerCase();
        const nodeL = item.node_id.toLowerCase();
        if (titleL.includes(q) || detailL.includes(q) || nodeL.includes(q)) {
          const bonus = titleL.startsWith(q) ? 8 : titleL.includes(q) ? 4 : 0;
          pushHit(
            {
              id: `brief:${item.id}`,
              kind: 'brief',
              nodeId: item.node_id,
              title: item.title,
              subtitle: item.detail ? `${group.tag} · ${item.detail}` : group.tag,
              drillInto: false,
            },
            group.baseScore + bonus,
          );
        }
      }
    }
  }

  // 3. Routes & Files
  for (const node of topology.nodes) {
    const nodeLabel = node.short_title || node.title;
    for (const route of node.routes) {
      const pathL = route.path.toLowerCase();
      const nameL = (route.name || '').toLowerCase();
      if (pathL.includes(q) || nameL.includes(q)) {
        const bonus = pathL.endsWith(q) ? 6 : 0;
        pushHit(
          {
            id: `route:${node.id}:${route.path}`,
            kind: 'route',
            nodeId: node.id,
            title: route.path,
            subtitle: `${nodeLabel} · ${route.methods.join('/') || 'GET'}`,
            drillInto: true,
          },
          58 + bonus,
        );
      }
    }

    for (const file of node.backend_files) {
      const pathL = file.path.toLowerCase();
      const baseName = file.path.split('/').pop() || file.path;
      if (pathL.includes(q)) {
        const bonus = baseName.toLowerCase().includes(q) ? 6 : 0;
        pushHit(
          {
            id: `file:${node.id}:${file.path}`,
            kind: 'file',
            nodeId: node.id,
            title: baseName,
            subtitle: `${nodeLabel} · ${file.lines} 行`,
            drillInto: true,
          },
          50 + bonus,
        );
      }
    }

    for (const fePath of node.frontend_files) {
      const pathL = fePath.toLowerCase();
      const baseName = fePath.split('/').pop() || fePath;
      if (pathL.includes(q)) {
        const bonus = baseName.toLowerCase().includes(q) ? 5 : 0;
        pushHit(
          {
            id: `file:${node.id}:${fePath}`,
            kind: 'file',
            nodeId: node.id,
            title: baseName,
            subtitle: `${nodeLabel} · 前端视图`,
            drillInto: true,
          },
          48 + bonus,
        );
      }
    }
  }

  return scored
    .sort((a, b) => {
      if (b.score !== a.score) return b.score - a.score;
      return SEARCH_KIND_TIEBREAKER[b.hit.kind] - SEARCH_KIND_TIEBREAKER[a.hit.kind];
    })
    .slice(0, 10)
    .map((entry) => entry.hit);
}
