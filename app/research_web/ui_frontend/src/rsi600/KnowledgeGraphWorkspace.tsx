import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Badge, Button, RefreshButton, Select, StateView, StatusBanner, type Tone } from '../components';
import { ShellIcon } from '../icons';
import '../styles/rsi600-knowledge.css';

export type KnowledgeTabKey = 'reports' | 'lineage' | 'graph' | 'obsidian';

export type ReportCategory =
  | 'macro'
  | 'strategy'
  | 'industry'
  | 'equity'
  | 'quant'
  | 'fixed_income'
  | 'fund'
  | 'commodity'
  | 'overseas';

export type ReportTier = 'L0_indexed' | 'L1_extracted' | 'L2_reproduced' | 'L3_tracked';
export type ExplorationBudget = 'priority_core' | 'standard' | 'low_budget_scan' | 'deferred';
export type DedupStatus =
  | 'unique'
  | 'exact_duplicate'
  | 'layout_variant'
  | 'content_revision'
  | 'secondary_citation';

export type LineageRelationType =
  | 'origin'
  | 'secondary_cite'
  | 'equivalent_reuse'
  | 'variant'
  | 'cross_market_migration'
  | 'independent_verification'
  | 'counter_evidence';

export type EntityType =
  | 'company'
  | 'group'
  | 'security'
  | 'industry'
  | 'product'
  | 'macro_indicator'
  | 'method';

export type EdgeRelationType =
  | 'supplies'
  | 'customer_of'
  | 'competes_with'
  | 'macro_drives'
  | 'cost_input'
  | 'depends_on'
  | 'contradicts';

export type EdgeDirection = '+1' | '-1' | 'mixed';
export type EvidenceLevel = 'fact' | 'statistical' | 'mechanism_hypothesis' | 'conditional_causal';

export interface KnowledgeReport {
  report_id: string;
  title: string;
  category: ReportCategory;
  author: string;
  institution?: string;
  published_date: string;
  tier: ReportTier;
  exploration_budget: ExplorationBudget;
  full_text_available: boolean;
  dedup_status: DedupStatus;
  canonical_report_id: string | null;
  abstract: string;
  extracted_claims: string[];
  extracted_formulas: string[];
  extracted_methods: string[];
  evidence_anchors: string[];
  status: string;
  revalidation_reason: string;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeMethod {
  method_id: string;
  name: string;
  method_type: string;
  summary: string;
  formula: string;
  validity_status: string;
  approval_status: string;
  source_report_id: string | null;
  evidence_level: string;
  revalidation_reason: string;
  updated_at: string;
}

export interface LineageLinkItem {
  link: {
    link_id: string;
    source_node_id: string;
    source_node_type: string;
    target_node_id: string;
    target_node_type: string;
    relation_type: LineageRelationType;
    validity_inherited: boolean;
    evidence_anchor: string;
    note: string;
    created_at: string;
  };
  node: {
    node_id: string;
    node_type: string;
    title?: string;
    name?: string;
    status?: string;
    validity_status?: string;
    approval_status?: string;
  };
}

export interface LineageDetail {
  node_id: string;
  node_type: 'report' | 'method';
  node: {
    node_id: string;
    node_type: string;
    title?: string;
    name?: string;
    status?: string;
    validity_status?: string;
    approval_status?: string;
    revalidation_reason?: string;
  };
  upstream: LineageLinkItem[];
  downstream: LineageLinkItem[];
  revision_events: {
    event_id: string;
    trigger_node_id: string;
    reason: string;
    severity: string;
    affected_node_ids: string[];
    created_at: string;
  }[];
}

export interface GraphEntity {
  entity_id: string;
  entity_type: EntityType;
  canonical_name: string;
  ticker_or_code: string;
  description: string;
  status: string;
  aliases: { alias_id: string; alias_name: string; valid_from: string; valid_to: string | null }[];
}

export interface GraphEdge {
  edge_id: string;
  source_entity_id: string;
  target_entity_id: string;
  relation_type: EdgeRelationType;
  direction: EdgeDirection;
  exposure_ratio: number | null;
  exposure_status: 'known' | 'unknown';
  lag_days: number;
  offset_factors: string[];
  evidence_level: EvidenceLevel;
  source_ref: string;
  valid_from: string;
  conflict_status: string;
}

export interface PropagationPath {
  target_entity_id: string;
  target_entity_name: string;
  hop_count: number;
  path_entity_ids: string[];
  path_entity_names: string[];
  edge_ids: string[];
  relations: EdgeRelationType[];
  qualitative_direction: EdgeDirection;
  cumulative_lag_days: number;
  offset_factors: string[];
  evidence_levels: EvidenceLevel[];
  estimated_magnitude: number | null;
  numerical_extrapolation_stopped: boolean;
  numerical_extrapolation_stopped_reason: string | null;
  has_conflict_edge?: boolean;
}

export interface PropagationResult {
  start_entity_id: string;
  start_entity_name: string;
  shock_direction: '+1' | '-1';
  shock_magnitude: number;
  max_hops: number;
  paths: PropagationPath[];
  affected_entities: {
    entity_id: string;
    entity_name: string;
    min_hop: number;
    path_count: number;
    qualitative_direction: EdgeDirection;
    min_lag_days: number;
    max_lag_days: number;
    double_counting_risk: boolean;
    numerical_extrapolation_stopped: boolean;
  }[];
  cycles_detected: {
    cycle_entity_ids: string[];
    cycle_entity_names: string[];
    reason: string;
  }[];
  double_counting_warnings: {
    entity_id: string;
    entity_name: string;
    path_count: number;
    warning: string;
  }[];
}

export interface ObsidianNote {
  filename: string;
  node_id: string;
  node_type: string;
  markdown: string;
}

export interface ObsidianAnnotation {
  annotation_id: string;
  target_id: string;
  target_type: string;
  author: string;
  markdown_note: string;
  parsed_proposals: { kind: string; value: unknown; line: number }[];
  queue_status: string;
  created_at: string;
}

export interface KnowledgeOverview {
  counts: {
    reports: number;
    methods: number;
    entities: number;
    edges: number;
    needs_revalidation: number;
    conflicts: number;
    candidate_annotations: number;
  };
  tier_counts: Record<ReportTier, number>;
  category_counts: Record<ReportCategory, number>;
}

export interface KnowledgeKpiCard {
  key: 'reports' | 'methods' | 'entities' | 'needs_revalidation';
  label: string;
  value: string;
  sub: string;
  tone: Tone;
}

export interface SvgNodePos {
  entityId: string;
  name: string;
  hop: number;
  x: number;
  y: number;
  isOrigin: boolean;
  direction: EdgeDirection;
}

export interface SvgEdgeGeom {
  key: string;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  direction: EdgeDirection;
  stopped: boolean;
}

export interface PropagationSvgLayout {
  width: number;
  height: number;
  nodes: SvgNodePos[];
  edges: SvgEdgeGeom[];
}

export interface KnowledgeGraphWorkspaceProps {
  accountId?: string;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
}

export const RSI_KNOWLEDGE_API_BASE = '/api/research/rsi-knowledge';

export const KNOWLEDGE_TABS: readonly { key: KnowledgeTabKey; label: string }[] = [
  { key: 'reports', label: '研报分层库' },
  { key: 'lineage', label: '方法谱系' },
  { key: 'graph', label: '产业链传导图谱' },
  { key: 'obsidian', label: 'Obsidian 协作' },
];

export const REPORT_CATEGORY_OPTIONS: readonly { value: ReportCategory; label: string }[] = [
  { value: 'macro', label: '宏观' },
  { value: 'strategy', label: '策略' },
  { value: 'industry', label: '行业' },
  { value: 'equity', label: '个股' },
  { value: 'quant', label: '金工量化' },
  { value: 'fixed_income', label: '固收' },
  { value: 'fund', label: '基金' },
  { value: 'commodity', label: '商品' },
  { value: 'overseas', label: '海外' },
];

export const REPORT_TIER_LABELS: Record<ReportTier, string> = {
  L0_indexed: 'L0 索引',
  L1_extracted: 'L1 抽取',
  L2_reproduced: 'L2 复现',
  L3_tracked: 'L3 追踪',
};

export const NEXT_TIER_MAP: Record<ReportTier, ReportTier | null> = {
  L0_indexed: 'L1_extracted',
  L1_extracted: 'L2_reproduced',
  L2_reproduced: 'L3_tracked',
  L3_tracked: null,
};

export const DEDUP_LABELS: Record<DedupStatus, string> = {
  unique: '原创唯一',
  exact_duplicate: '完全重复',
  layout_variant: '版式变体',
  content_revision: '内容修订',
  secondary_citation: '二次转引',
};

export const LINEAGE_RELATION_OPTIONS: readonly { value: LineageRelationType; label: string }[] = [
  { value: 'origin', label: '原始来源 (origin)' },
  { value: 'secondary_cite', label: '二次引用 (secondary_cite)' },
  { value: 'equivalent_reuse', label: '等价复用 (不继承有效性)' },
  { value: 'variant', label: '参数/结构变体 (variant)' },
  { value: 'cross_market_migration', label: '跨市场迁移 (cross_market_migration)' },
  { value: 'independent_verification', label: '独立验证 (independent_verification)' },
  { value: 'counter_evidence', label: '反证样本 (counter_evidence)' },
];

export const ENTITY_TYPE_OPTIONS: readonly { value: EntityType; label: string }[] = [
  { value: 'company', label: '公司' },
  { value: 'group', label: '集团' },
  { value: 'security', label: '证券' },
  { value: 'industry', label: '行业' },
  { value: 'product', label: '产品' },
  { value: 'macro_indicator', label: '宏观指标' },
  { value: 'method', label: '方法节点' },
];

export const EDGE_RELATION_OPTIONS: readonly { value: EdgeRelationType; label: string }[] = [
  { value: 'supplies', label: '上游供应 (supplies)' },
  { value: 'customer_of', label: '下游客户 (customer_of)' },
  { value: 'competes_with', label: '竞争替代 (competes_with)' },
  { value: 'macro_drives', label: '宏观驱动 (macro_drives)' },
  { value: 'cost_input', label: '成本投入 (cost_input)' },
  { value: 'depends_on', label: '核心依赖 (depends_on)' },
  { value: 'contradicts', label: '反向冲突 (contradicts)' },
];

export const EVIDENCE_LEVEL_OPTIONS: readonly { value: EvidenceLevel; label: string }[] = [
  { value: 'fact', label: '事实证据 (fact)' },
  { value: 'statistical', label: '统计相关 (statistical)' },
  { value: 'conditional_causal', label: '条件因果 (conditional_causal)' },
  { value: 'mechanism_hypothesis', label: '机制假设 (mechanism_hypothesis)' },
];

export function buildKnowledgeKpis(overview: KnowledgeOverview | null): KnowledgeKpiCard[] {
  const counts = overview?.counts;
  const needsReval = counts?.needs_revalidation ?? 0;
  const conflicts = counts?.conflicts ?? 0;
  const pendingNotes = counts?.candidate_annotations ?? 0;
  return [
    {
      key: 'reports',
      label: '研报总库',
      value: counts ? String(counts.reports) : '--',
      sub: overview
        ? `L2/L3 深度 ${(overview.tier_counts.L2_reproduced ?? 0) + (overview.tier_counts.L3_tracked ?? 0)} 篇`
        : '9 分类分层入库',
      tone: 'neutral',
    },
    {
      key: 'methods',
      label: '方法节点',
      value: counts ? String(counts.methods) : '--',
      sub: '研报↔方法双向谱系',
      tone: 'neutral',
    },
    {
      key: 'entities',
      label: '图谱实体',
      value: counts ? String(counts.entities) : '--',
      sub: counts ? `有向边 ${counts.edges} · 冲突 ${conflicts}` : '产业链实体与时序别名',
      tone: conflicts > 0 ? 'warning' : 'neutral',
    },
    {
      key: 'needs_revalidation',
      label: '待复核影响',
      value: counts ? String(needsReval) : '--',
      sub: counts ? `Obsidian 候选批注 ${pendingNotes}` : '修订/失效影响与候选队列',
      tone: needsReval > 0 ? 'danger' : 'neutral',
    },
  ];
}

export function formatExposureRatio(ratio: number | null | undefined): string {
  if (ratio === null || ratio === undefined || !Number.isFinite(ratio)) {
    return '未知 (unknown)';
  }
  return `${(ratio * 100).toFixed(1)}%`;
}

export function formatStopReason(reason: string | null | undefined): string {
  if (!reason) return '--';
  const labels: Record<string, string> = {
    unknown_exposure_ratio: '敞口比例未知（绝不按 0 处理）',
    mechanism_hypothesis_only: '仅机制假设证据（停止数值外推）',
    mixed_or_contradictory_direction: '传导方向混合或存在冲突边',
    numerical_unavailable: '缺少可量化路径参数',
  };
  return reason
    .split(';')
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => labels[part] ?? part)
    .join('；');
}

export function canPromoteTier(report: Pick<KnowledgeReport, 'tier' | 'full_text_available'>): {
  nextTier: ReportTier | null;
  requiresFullText: boolean;
  allowed: boolean;
} {
  const nextTier = NEXT_TIER_MAP[report.tier];
  if (!nextTier) {
    return { nextTier: null, requiresFullText: false, allowed: false };
  }
  const requiresFullText =
    (nextTier === 'L2_reproduced' || nextTier === 'L3_tracked') && !report.full_text_available;
  return {
    nextTier,
    requiresFullText,
    allowed: !requiresFullText,
  };
}

export function buildPropagationSvgLayout(result: PropagationResult | null): PropagationSvgLayout {
  if (!result) {
    return { width: 640, height: 180, nodes: [], edges: [] };
  }
  const colWidth = 176;
  const rowHeight = 64;
  const padX = 20;
  const padY = 24;
  const nodeWidth = 132;
  const nodeHeight = 40;

  const hopMap = new Map<number, { entityId: string; name: string; direction: EdgeDirection }[]>();
  const seen = new Map<string, number>();

  hopMap.set(0, [
    { entityId: result.start_entity_id, name: result.start_entity_name, direction: result.shock_direction },
  ]);
  seen.set(result.start_entity_id, 0);

  for (const path of result.paths) {
    const existingHop = seen.get(path.target_entity_id);
    if (existingHop === undefined) {
      seen.set(path.target_entity_id, path.hop_count);
      const bucket = hopMap.get(path.hop_count) ?? [];
      bucket.push({
        entityId: path.target_entity_id,
        name: path.target_entity_name,
        direction: path.qualitative_direction,
      });
      hopMap.set(path.hop_count, bucket);
    }
  }

  const maxHop = Math.max(0, ...Array.from(hopMap.keys()));
  const maxRows = Math.max(1, ...Array.from(hopMap.values()).map((items) => items.length));
  const width = Math.max(540, padX * 2 + (maxHop + 1) * colWidth);
  const height = Math.max(160, padY * 2 + maxRows * rowHeight);

  const nodes: SvgNodePos[] = [];
  const posById = new Map<string, SvgNodePos>();

  for (let hop = 0; hop <= maxHop; hop += 1) {
    const bucket = hopMap.get(hop) ?? [];
    bucket.forEach((item, idx) => {
      const x = padX + hop * colWidth;
      const y = padY + idx * rowHeight;
      const pos: SvgNodePos = {
        entityId: item.entityId,
        name: item.name,
        hop,
        x,
        y,
        isOrigin: hop === 0,
        direction: item.direction,
      };
      nodes.push(pos);
      posById.set(item.entityId, pos);
    });
  }

  const edgeSet = new Set<string>();
  const edges: SvgEdgeGeom[] = [];
  for (const path of result.paths) {
    const ids = path.path_entity_ids;
    for (let i = 0; i < ids.length - 1; i += 1) {
      const src = posById.get(ids[i]);
      const tgt = posById.get(ids[i + 1]);
      if (!src || !tgt) continue;
      const key = `${ids[i]}->${ids[i + 1]}`;
      if (edgeSet.has(key)) continue;
      edgeSet.add(key);
      edges.push({
        key,
        x1: src.x + nodeWidth,
        y1: src.y + nodeHeight / 2,
        x2: tgt.x,
        y2: tgt.y + nodeHeight / 2,
        direction: path.qualitative_direction,
        stopped: path.numerical_extrapolation_stopped,
      });
    }
  }

  return { width, height, nodes, edges };
}

function statusTone(status: string): Tone {
  if (status === 'approved' || status === 'reproduced' || status === 'active') return 'success';
  if (status === 'needs_revalidation' || status === 'detected' || status === 'candidate_review') {
    return 'warning';
  }
  if (status === 'invalidated' || status === 'revoked') return 'danger';
  return 'neutral';
}

async function defaultFetchJson<T>(
  path: string,
  init?: RequestInit,
  accountId?: string,
): Promise<T> {
  const headers = new Headers(init?.headers ?? undefined);
  if (init?.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  if (accountId && !headers.has('X-RWB-Page-User')) {
    headers.set('X-RWB-Page-User', accountId);
  }
  const response = await fetch(path, {
    credentials: 'same-origin',
    ...init,
    headers,
  });
  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = { detail: text };
    }
  }
  if (!response.ok) {
    const detail =
      parsed && typeof parsed === 'object' && 'detail' in parsed
        ? String((parsed as { detail: unknown }).detail)
        : `请求失败 (${response.status})`;
    throw new Error(detail);
  }
  return parsed as T;
}

export function KnowledgeGraphWorkspace({
  accountId,
  fetchJson,
}: KnowledgeGraphWorkspaceProps = {}) {
  const [activeTab, setActiveTab] = useState<KnowledgeTabKey>('reports');
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [error, setError] = useState<string>('');
  const [notice, setNotice] = useState<string>('');

  const [overview, setOverview] = useState<KnowledgeOverview | null>(null);
  const [reports, setReports] = useState<KnowledgeReport[]>([]);
  const [methods, setMethods] = useState<KnowledgeMethod[]>([]);
  const [entities, setEntities] = useState<GraphEntity[]>([]);
  const [edges, setEdges] = useState<GraphEdge[]>([]);
  const [obsidianNotes, setObsidianNotes] = useState<ObsidianNote[]>([]);
  const [annotations, setAnnotations] = useState<ObsidianAnnotation[]>([]);

  // Tab 1: Report intake & promotion state
  const [categoryFilter, setCategoryFilter] = useState<string>('all');
  const [rptTitle, setRptTitle] = useState<string>('');
  const [rptCategory, setRptCategory] = useState<ReportCategory>('quant');
  const [rptAuthor, setRptAuthor] = useState<string>('');
  const [rptDate, setRptDate] = useState<string>('2026-12-31');
  const [rptAbstract, setRptAbstract] = useState<string>('');
  const [rptFullText, setRptFullText] = useState<string>('');
  const [submittingReport, setSubmittingReport] = useState<boolean>(false);
  const [promotingId, setPromotingId] = useState<string | null>(null);
  const [promoteAnchor, setPromoteAnchor] = useState<string>('sec2-table1');
  const [promoteClaim, setPromoteClaim] = useState<string>('实证复现样本外 IC 稳定');

  // Tab 2: Lineage & invalidation state
  const [selectedNodeId, setSelectedNodeId] = useState<string>('');
  const [lineageDetail, setLineageDetail] = useState<LineageDetail | null>(null);
  const [methodName, setMethodName] = useState<string>('');
  const [methodFormula, setMethodFormula] = useState<string>('');
  const [linkSourceId, setLinkSourceId] = useState<string>('');
  const [linkTargetId, setLinkTargetId] = useState<string>('');
  const [linkRelation, setLinkRelation] = useState<LineageRelationType>('origin');
  const [invalidateReason, setInvalidateReason] = useState<string>('底层口径修订，需触发下游复核');
  const [submittingLineage, setSubmittingLineage] = useState<boolean>(false);

  // Tab 3: Graph entities, edges & shock propagation state
  const [entName, setEntName] = useState<string>('');
  const [entType, setEntType] = useState<EntityType>('company');
  const [entTicker, setEntTicker] = useState<string>('');
  const [edgeSrcId, setEdgeSrcId] = useState<string>('');
  const [edgeTgtId, setEdgeTgtId] = useState<string>('');
  const [edgeRel, setEdgeRel] = useState<EdgeRelationType>('supplies');
  const [edgeDir, setEdgeDir] = useState<EdgeDirection>('+1');
  const [edgeExposure, setEdgeExposure] = useState<string>('');
  const [edgeLag, setEdgeLag] = useState<string>('15');
  const [edgeEvidence, setEdgeEvidence] = useState<EvidenceLevel>('fact');
  const [edgeOffsets, setEdgeOffsets] = useState<string>('');
  const [shockStartId, setShockStartId] = useState<string>('');
  const [shockDir, setShockDir] = useState<'+1' | '-1'>('+1');
  const [shockMag, setShockMag] = useState<string>('1.0');
  const [shockHops, setShockHops] = useState<string>('3');
  const [propagation, setPropagation] = useState<PropagationResult | null>(null);
  const [simulating, setSimulating] = useState<boolean>(false);

  // Tab 4: Obsidian export & candidate annotation queue state
  const [selectedNoteFile, setSelectedNoteFile] = useState<string>('');
  const [obsTargetId, setObsTargetId] = useState<string>('');
  const [obsAuthor, setObsAuthor] = useState<string>('');
  const [obsMarkdown, setObsMarkdown] = useState<string>('');
  const [submittingObs, setSubmittingObs] = useState<boolean>(false);

  const abortRef = useRef<AbortController | null>(null);

  const requestJson = useCallback(
    <T,>(path: string, init?: RequestInit): Promise<T> => {
      if (fetchJson) return fetchJson<T>(path, init);
      return defaultFetchJson<T>(path, init, accountId);
    },
    [fetchJson, accountId],
  );

  const loadAll = useCallback(
    async (silent = false) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setError('');
      if (silent) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      try {
        const [ov, rpts, mths, gr, obsExp, obsAnn] = await Promise.all([
          requestJson<KnowledgeOverview>(`${RSI_KNOWLEDGE_API_BASE}/overview`, {
            method: 'GET',
            signal: controller.signal,
          }),
          requestJson<{ items: KnowledgeReport[] }>(`${RSI_KNOWLEDGE_API_BASE}/reports`, {
            method: 'GET',
            signal: controller.signal,
          }),
          requestJson<{ items: KnowledgeMethod[] }>(`${RSI_KNOWLEDGE_API_BASE}/lineage/methods`, {
            method: 'GET',
            signal: controller.signal,
          }),
          requestJson<{ entities: GraphEntity[]; edges: GraphEdge[] }>(
            `${RSI_KNOWLEDGE_API_BASE}/graph`,
            { method: 'GET', signal: controller.signal },
          ),
          requestJson<{ notes: ObsidianNote[] }>(`${RSI_KNOWLEDGE_API_BASE}/obsidian/export`, {
            method: 'GET',
            signal: controller.signal,
          }),
          requestJson<{ items: ObsidianAnnotation[] }>(
            `${RSI_KNOWLEDGE_API_BASE}/obsidian/annotations`,
            { method: 'GET', signal: controller.signal },
          ),
        ]);
        if (controller.signal.aborted) return;
        setOverview(ov);
        setReports(rpts.items ?? []);
        setMethods(mths.items ?? []);
        setEntities(gr.entities ?? []);
        setEdges(gr.edges ?? []);
        setObsidianNotes(obsExp.notes ?? []);
        setAnnotations(obsAnn.items ?? []);

        if (!selectedNodeId) {
          const firstNode = rpts.items?.[0]?.report_id ?? mths.items?.[0]?.method_id ?? '';
          if (firstNode) setSelectedNodeId(firstNode);
        }
        if (!shockStartId && gr.entities?.[0]?.entity_id) {
          setShockStartId(gr.entities[0].entity_id);
        }
        if (!selectedNoteFile && obsExp.notes?.[0]?.filename) {
          setSelectedNoteFile(obsExp.notes[0].filename);
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : '加载知识图谱工作区失败');
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [requestJson, selectedNodeId, shockStartId, selectedNoteFile],
  );

  useEffect(() => {
    void loadAll(false);
    return () => {
      abortRef.current?.abort();
    };
  }, [loadAll]);

  const loadLineageForNode = useCallback(
    async (nodeId: string) => {
      if (!nodeId) {
        setLineageDetail(null);
        return;
      }
      try {
        const detail = await requestJson<LineageDetail>(
          `${RSI_KNOWLEDGE_API_BASE}/lineage/${encodeURIComponent(nodeId)}`,
          { method: 'GET' },
        );
        setLineageDetail(detail);
      } catch (err) {
        setError(err instanceof Error ? err.message : '读取节点谱系失败');
      }
    },
    [requestJson],
  );

  useEffect(() => {
    if (activeTab === 'lineage' && selectedNodeId) {
      void loadLineageForNode(selectedNodeId);
    }
  }, [activeTab, selectedNodeId, loadLineageForNode]);

  const kpis = useMemo(() => buildKnowledgeKpis(overview), [overview]);

  const filteredReports = useMemo(() => {
    if (categoryFilter === 'all') return reports;
    return reports.filter((r) => r.category === categoryFilter);
  }, [reports, categoryFilter]);

  const allLineageNodes = useMemo(
    () => [
      ...reports.map((r) => ({ id: r.report_id, label: `[研报] ${r.title}`, status: r.status })),
      ...methods.map((m) => ({
        id: m.method_id,
        label: `[方法] ${m.name}`,
        status: m.validity_status,
      })),
    ],
    [reports, methods],
  );

  const entityNameById = useMemo(() => {
    const map = new Map<string, string>();
    for (const ent of entities) map.set(ent.entity_id, ent.canonical_name);
    return map;
  }, [entities]);

  const svgLayout = useMemo(() => buildPropagationSvgLayout(propagation), [propagation]);

  const selectedNote = useMemo(
    () => obsidianNotes.find((n) => n.filename === selectedNoteFile) ?? obsidianNotes[0] ?? null,
    [obsidianNotes, selectedNoteFile],
  );

  async function handleIngestReport(event: FormEvent) {
    event.preventDefault();
    if (!rptTitle.trim()) return;
    setSubmittingReport(true);
    setError('');
    setNotice('');
    try {
      const saved = await requestJson<KnowledgeReport>(`${RSI_KNOWLEDGE_API_BASE}/reports`, {
        method: 'POST',
        body: JSON.stringify({
          title: rptTitle.trim(),
          category: rptCategory,
          author: rptAuthor.trim(),
          published_date: rptDate.trim(),
          abstract: rptAbstract.trim(),
          full_text: rptFullText.trim(),
        }),
      });
      setRptTitle('');
      setRptAbstract('');
      setRptFullText('');
      setNotice(
        `已入库研报「${saved.title}」 · 去重判定: ${DEDUP_LABELS[saved.dedup_status] ?? saved.dedup_status}`,
      );
      await loadAll(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : '研报入库失败');
    } finally {
      setSubmittingReport(false);
    }
  }

  async function handlePromoteReport(report: KnowledgeReport) {
    const check = canPromoteTier(report);
    if (!check.nextTier || !check.allowed) return;
    setPromotingId(report.report_id);
    setError('');
    setNotice('');
    try {
      await requestJson(`${RSI_KNOWLEDGE_API_BASE}/reports/${encodeURIComponent(report.report_id)}/promote`, {
        method: 'POST',
        body: JSON.stringify({
          target_tier: check.nextTier,
          claims: promoteClaim.trim() ? [promoteClaim.trim()] : [],
          evidence_anchors: promoteAnchor.trim() ? [promoteAnchor.trim()] : [],
        }),
      });
      setNotice(`已升级「${report.title}」至 ${REPORT_TIER_LABELS[check.nextTier]}`);
      await loadAll(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : '升级研报层级失败');
    } finally {
      setPromotingId(null);
    }
  }

  async function handleRegisterMethod(event: FormEvent) {
    event.preventDefault();
    if (!methodName.trim()) return;
    setSubmittingLineage(true);
    setError('');
    setNotice('');
    try {
      const created = await requestJson<KnowledgeMethod>(`${RSI_KNOWLEDGE_API_BASE}/lineage/methods`, {
        method: 'POST',
        body: JSON.stringify({
          name: methodName.trim(),
          formula: methodFormula.trim(),
          source_report_id: reports[0]?.report_id ?? null,
        }),
      });
      setMethodName('');
      setMethodFormula('');
      setSelectedNodeId(created.method_id);
      setNotice(`已登记方法节点「${created.name}」`);
      await loadAll(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : '登记方法失败');
    } finally {
      setSubmittingLineage(false);
    }
  }

  async function handleCreateLink(event: FormEvent) {
    event.preventDefault();
    if (!linkSourceId || !linkTargetId) return;
    setSubmittingLineage(true);
    setError('');
    setNotice('');
    try {
      await requestJson(`${RSI_KNOWLEDGE_API_BASE}/lineage/links`, {
        method: 'POST',
        body: JSON.stringify({
          source_node_id: linkSourceId,
          target_node_id: linkTargetId,
          relation_type: linkRelation,
          validity_inherited: false,
        }),
      });
      setNotice(
        linkRelation === 'equivalent_reuse'
          ? '已建立等价复用链接（Q21 约束：有效性不继承，目标节点需独立验证）'
          : '已建立双向谱系链接',
      );
      await loadAll(true);
      if (selectedNodeId) await loadLineageForNode(selectedNodeId);
    } catch (err) {
      setError(err instanceof Error ? err.message : '建立谱系链接失败');
    } finally {
      setSubmittingLineage(false);
    }
  }

  async function handleInvalidateNode(nodeId: string) {
    if (!nodeId || !invalidateReason.trim()) return;
    setSubmittingLineage(true);
    setError('');
    setNotice('');
    try {
      const res = await requestJson<{ affected_count: number; event_id: string }>(
        `${RSI_KNOWLEDGE_API_BASE}/lineage/${encodeURIComponent(nodeId)}/invalidate`,
        {
          method: 'POST',
          body: JSON.stringify({
            reason: invalidateReason.trim(),
            severity: 'invalidation',
          }),
        },
      );
      setNotice(
        `已触发修订/失效传播 (${res.event_id})：标记 ${res.affected_count} 个下游关联节点为待复核，历史快照已封存`,
      );
      await loadAll(true);
      await loadLineageForNode(nodeId);
    } catch (err) {
      setError(err instanceof Error ? err.message : '触发失效影响传播失败');
    } finally {
      setSubmittingLineage(false);
    }
  }

  async function handleCreateEntity(event: FormEvent) {
    event.preventDefault();
    if (!entName.trim()) return;
    setError('');
    setNotice('');
    try {
      const saved = await requestJson<GraphEntity>(`${RSI_KNOWLEDGE_API_BASE}/graph/entities`, {
        method: 'POST',
        body: JSON.stringify({
          entity_type: entType,
          canonical_name: entName.trim(),
          ticker_or_code: entTicker.trim(),
        }),
      });
      setEntName('');
      setEntTicker('');
      if (!shockStartId) setShockStartId(saved.entity_id);
      setNotice(`已登记图谱实体「${saved.canonical_name}」`);
      await loadAll(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建图谱实体失败');
    }
  }

  async function handleCreateEdge(event: FormEvent) {
    event.preventDefault();
    if (!edgeSrcId || !edgeTgtId) return;
    setError('');
    setNotice('');
    try {
      const parsedExposure = edgeExposure.trim() === '' ? null : Number(edgeExposure.trim());
      const parsedLag = Number(edgeLag.trim() || '0');
      const offsets = edgeOffsets
        .split(/[,，]/)
        .map((s) => s.trim())
        .filter(Boolean);
      await requestJson<GraphEdge>(`${RSI_KNOWLEDGE_API_BASE}/graph/edges`, {
        method: 'POST',
        body: JSON.stringify({
          source_entity_id: edgeSrcId,
          target_entity_id: edgeTgtId,
          relation_type: edgeRel,
          direction: edgeDir,
          exposure_ratio: parsedExposure,
          lag_days: parsedLag,
          offset_factors: offsets,
          evidence_level: edgeEvidence,
        }),
      });
      setEdgeExposure('');
      setEdgeOffsets('');
      setNotice('已创建产业链有向边');
      await loadAll(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建产业链有向边失败');
    }
  }

  async function handleSimulatePropagation(event: FormEvent) {
    event.preventDefault();
    if (!shockStartId) return;
    setSimulating(true);
    setError('');
    setNotice('');
    try {
      const res = await requestJson<PropagationResult>(`${RSI_KNOWLEDGE_API_BASE}/graph/propagate`, {
        method: 'POST',
        body: JSON.stringify({
          start_entity_id: shockStartId,
          shock_direction: shockDir,
          shock_magnitude: Number(shockMag || '1'),
          max_hops: Number(shockHops || '3'),
        }),
      });
      setPropagation(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : '传导推演失败');
    } finally {
      setSimulating(false);
    }
  }

  async function handleSubmitAnnotation(event: FormEvent) {
    event.preventDefault();
    if (!obsTargetId || !obsMarkdown.trim()) return;
    setSubmittingObs(true);
    setError('');
    setNotice('');
    try {
      await requestJson(`${RSI_KNOWLEDGE_API_BASE}/obsidian/annotations`, {
        method: 'POST',
        body: JSON.stringify({
          target_id: obsTargetId,
          markdown_note: obsMarkdown.trim(),
          author: obsAuthor.trim() || accountId || 'analyst',
        }),
      });
      setObsMarkdown('');
      setNotice('批注已进入 candidate_review 候选审核队列（绝不直接修改正式已批准节点）');
      await loadAll(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : '提交 Obsidian 候选批注失败');
    } finally {
      setSubmittingObs(false);
    }
  }

  return (
    <section
      className="rsi-kg-workspace"
      data-rsi600-knowledge-workspace=""
      aria-label="知识图谱与研报谱系工作区"
    >
      <header className="rsi-kg-header">
        <div className="rsi-kg-title-group">
          <h2 className="rsi-kg-title">知识图谱与研报谱系</h2>
          <p className="rsi-kg-subtitle">
            海量研报 L0–L3 分层处理 · 研报↔方法双向谱系 · 产业链多层传导推演 · Obsidian 候选协作
          </p>
        </div>
        <div className="rsi-kg-header-actions">
          <RefreshButton loading={refreshing} onClick={() => void loadAll(true)} />
        </div>
      </header>

      {error ? <StatusBanner tone="danger">{error}</StatusBanner> : null}
      {notice ? <StatusBanner tone="info">{notice}</StatusBanner> : null}

      <div className="rsi-kg-kpi-strip" data-rsi-kg-kpis="">
        {kpis.map((item) => (
          <div key={item.key} className="rsi-kg-kpi" data-kpi-key={item.key}>
            <span className="rsi-kg-kpi-label">{item.label}</span>
            <span className="rsi-kg-kpi-value" data-tone={item.tone}>
              {item.value}
            </span>
            <span className="rsi-kg-kpi-sub">{item.sub}</span>
          </div>
        ))}
      </div>

      <div className="rsi-kg-tabs" role="tablist" aria-label="知识图谱模块页签">
        {KNOWLEDGE_TABS.map((tab) => {
          const count =
            tab.key === 'reports'
              ? overview?.counts.reports
              : tab.key === 'lineage'
                ? overview?.counts.methods
                : tab.key === 'graph'
                  ? overview?.counts.entities
                  : overview?.counts.candidate_annotations;
          return (
            <button
              key={tab.key}
              type="button"
              role="tab"
              className="rsi-kg-tab"
              aria-selected={activeTab === tab.key}
              data-kg-tab={tab.key}
              onClick={() => setActiveTab(tab.key)}
            >
              <span>{tab.label}</span>
              {typeof count === 'number' ? <span className="rsi-kg-tab-count">{count}</span> : null}
            </button>
          );
        })}
      </div>

      {loading && !overview ? (
        <StateView variant="loading" layout="table" title="加载知识图谱工作区" />
      ) : (
        <div className="rsi-kg-panel" role="tabpanel">
          {activeTab === 'reports' ? (
            <>
              <div className="rsi-kg-section">
                <div className="rsi-kg-inline-bar">
                  <div className="rsi-kg-tier-strip">
                    {(['L0_indexed', 'L1_extracted', 'L2_reproduced', 'L3_tracked'] as ReportTier[]).map(
                      (tier) => (
                        <span key={tier} className="rsi-kg-tier-metric">
                          <span>{REPORT_TIER_LABELS[tier]}</span>
                          <strong className="rsi-kg-num">{overview?.tier_counts[tier] ?? 0}</strong>
                        </span>
                      ),
                    )}
                  </div>
                  <Select
                    aria-label="按分类筛选研报"
                    value={categoryFilter}
                    onChange={(e) => setCategoryFilter(e.target.value)}
                  >
                    <option value="all">全部 9 分类</option>
                    {REPORT_CATEGORY_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </Select>
                </div>

                <form className="rsi-kg-form-grid" onSubmit={(e) => void handleIngestReport(e)}>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">研报标题</span>
                    <input
                      className="rsi-kg-input"
                      value={rptTitle}
                      onChange={(e) => setRptTitle(e.target.value)}
                      placeholder="输入研报标题（自动去重识别）"
                      required
                    />
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">分类 (9 类全覆盖)</span>
                    <Select
                      value={rptCategory}
                      onChange={(e) => setRptCategory(e.target.value as ReportCategory)}
                    >
                      {REPORT_CATEGORY_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">作者</span>
                    <input
                      className="rsi-kg-input"
                      value={rptAuthor}
                      onChange={(e) => setRptAuthor(e.target.value)}
                      placeholder="研究员姓名"
                    />
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">发布日期</span>
                    <input
                      className="rsi-kg-input"
                      value={rptDate}
                      onChange={(e) => setRptDate(e.target.value)}
                      placeholder="YYYY-MM-DD"
                    />
                  </label>
                  <label className="rsi-kg-field rsi-kg-field-wide">
                    <span className="rsi-kg-label">摘要（仅填摘要时将明确标记为非全文）</span>
                    <input
                      className="rsi-kg-input"
                      value={rptAbstract}
                      onChange={(e) => setRptAbstract(e.target.value)}
                      placeholder="核心观点摘要"
                    />
                  </label>
                  <label className="rsi-kg-field rsi-kg-field-wide">
                    <span className="rsi-kg-label">正文全文（可选；L2/L3 复现必须具备真实正文）</span>
                    <textarea
                      className="rsi-kg-textarea"
                      value={rptFullText}
                      onChange={(e) => setRptFullText(e.target.value)}
                      placeholder="粘贴研报全文内容；留空则如实记为 full_text_available=false"
                    />
                  </label>
                  <div className="rsi-kg-form-actions rsi-kg-field-wide">
                    <Button type="submit" variant="primary" pending={submittingReport}>
                      <ShellIcon name="plus" className="ui-icon" />
                      入库
                    </Button>
                  </div>
                </form>
              </div>

              <div className="rsi-kg-section">
                <div className="rsi-kg-section-head">
                  <h3 className="rsi-kg-section-title">分层研报清单</h3>
                  <div className="rsi-kg-form-actions">
                    <input
                      className="rsi-kg-input"
                      aria-label="升级默认论断"
                      value={promoteClaim}
                      onChange={(e) => setPromoteClaim(e.target.value)}
                      placeholder="升级抽取论断"
                    />
                    <input
                      className="rsi-kg-input"
                      aria-label="升级证据锚点"
                      value={promoteAnchor}
                      onChange={(e) => setPromoteAnchor(e.target.value)}
                      placeholder="证据锚点"
                    />
                  </div>
                </div>
                {filteredReports.length === 0 ? (
                  <p className="rsi-kg-empty">暂无研报记录，可在上方录入研报开始 L0→L3 分层处理。</p>
                ) : (
                  <div className="rsi-kg-table-wrap">
                    <table className="rsi-kg-table" data-kg-reports-table="">
                      <thead>
                        <tr>
                          <th>研报标题</th>
                          <th>分类</th>
                          <th>去重判定</th>
                          <th>正文状态</th>
                          <th>当前层级</th>
                          <th>复核状态</th>
                          <th className="is-num">操作</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredReports.map((rpt) => {
                          const promo = canPromoteTier(rpt);
                          return (
                            <tr key={rpt.report_id}>
                              <td>
                                <span className="rsi-kg-ellipsis" data-tooltip={rpt.title}>
                                  {rpt.title}
                                </span>
                                <div className="rsi-kg-subline">
                                  {rpt.author} · {rpt.published_date} · 预算 {rpt.exploration_budget}
                                </div>
                              </td>
                              <td>
                                {REPORT_CATEGORY_OPTIONS.find((c) => c.value === rpt.category)?.label ??
                                  rpt.category}
                              </td>
                              <td>
                                <Badge tone={rpt.dedup_status === 'unique' ? 'neutral' : 'warning'}>
                                  {DEDUP_LABELS[rpt.dedup_status] ?? rpt.dedup_status}
                                </Badge>
                              </td>
                              <td>
                                <Badge tone={rpt.full_text_available ? 'success' : 'warning'}>
                                  {rpt.full_text_available ? '全文可用' : '仅摘要'}
                                </Badge>
                              </td>
                              <td>
                                <Badge tone={rpt.tier === 'L3_tracked' ? 'success' : 'info'}>
                                  {REPORT_TIER_LABELS[rpt.tier]}
                                </Badge>
                              </td>
                              <td>
                                <Badge tone={statusTone(rpt.status)}>{rpt.status}</Badge>
                              </td>
                              <td className="is-num">
                                <div className="rsi-kg-row-actions">
                                  {promo.nextTier ? (
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      disabled={!promo.allowed}
                                      pending={promotingId === rpt.report_id}
                                      data-tooltip={
                                        promo.requiresFullText
                                          ? '仅摘要研报禁止升级至 L2/L3，请先补充全文'
                                          : `升级至 ${REPORT_TIER_LABELS[promo.nextTier]}`
                                      }
                                      onClick={() => void handlePromoteReport(rpt)}
                                    >
                                      升至 {promo.nextTier.slice(0, 2)}
                                    </Button>
                                  ) : (
                                    <span className="rsi-kg-subline">已顶层</span>
                                  )}
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          ) : null}

          {activeTab === 'lineage' ? (
            <>
              <div className="rsi-kg-section">
                <div className="rsi-kg-section-head">
                  <h3 className="rsi-kg-section-title">登记方法与双向谱系链接</h3>
                  <p className="rsi-kg-section-note">
                    Q21 强约束：equivalent_reuse 绝不继承来源方法有效性或审批状态
                  </p>
                </div>
                <form className="rsi-kg-form-grid" onSubmit={(e) => void handleRegisterMethod(e)}>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">新方法名称</span>
                    <input
                      className="rsi-kg-input"
                      value={methodName}
                      onChange={(e) => setMethodName(e.target.value)}
                      placeholder="例如：红利低波 PB-ROE 轮动"
                    />
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">核心公式 / 规则</span>
                    <input
                      className="rsi-kg-input"
                      value={methodFormula}
                      onChange={(e) => setMethodFormula(e.target.value)}
                      placeholder="score = z(ROE) - z(PB)"
                    />
                  </label>
                  <div className="rsi-kg-form-actions">
                    <Button type="submit" variant="primary" pending={submittingLineage}>
                      登记方法
                    </Button>
                  </div>
                </form>

                <form className="rsi-kg-form-grid" onSubmit={(e) => void handleCreateLink(e)}>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">上游节点</span>
                    <Select value={linkSourceId} onChange={(e) => setLinkSourceId(e.target.value)}>
                      <option value="">选择上游节点</option>
                      {allLineageNodes.map((n) => (
                        <option key={n.id} value={n.id}>
                          {n.label}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">下游节点</span>
                    <Select value={linkTargetId} onChange={(e) => setLinkTargetId(e.target.value)}>
                      <option value="">选择下游节点</option>
                      {allLineageNodes.map((n) => (
                        <option key={n.id} value={n.id}>
                          {n.label}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">谱系关系 (Q68)</span>
                    <Select
                      value={linkRelation}
                      onChange={(e) => setLinkRelation(e.target.value as LineageRelationType)}
                    >
                      {LINEAGE_RELATION_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <div className="rsi-kg-form-actions">
                    <Button type="submit" variant="secondary" pending={submittingLineage}>
                      建立链接
                    </Button>
                  </div>
                </form>
              </div>

              <div className="rsi-kg-section">
                <div className="rsi-kg-split">
                  <div>
                    <h3 className="rsi-kg-section-title">知识节点列表</h3>
                    {allLineageNodes.length === 0 ? (
                      <p className="rsi-kg-empty">暂无研报或方法节点。</p>
                    ) : (
                      <ul className="rsi-kg-list">
                        {allLineageNodes.map((node) => (
                          <li key={node.id}>
                            <button
                              type="button"
                              className="rsi-kg-list-btn"
                              aria-current={selectedNodeId === node.id ? 'true' : undefined}
                              onClick={() => setSelectedNodeId(node.id)}
                            >
                              <span className="rsi-kg-ellipsis" data-tooltip={node.label}>
                                {node.label}
                              </span>
                              <Badge tone={statusTone(node.status)}>{node.status}</Badge>
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <div className="rsi-kg-panel">
                    {lineageDetail ? (
                      <>
                        <div className="rsi-kg-section-head">
                          <div>
                            <h3 className="rsi-kg-section-title">
                              {lineageDetail.node.title || lineageDetail.node.name || lineageDetail.node_id}
                            </h3>
                            <p className="rsi-kg-section-note">
                              节点 ID: {lineageDetail.node_id} · 类型: {lineageDetail.node_type}
                            </p>
                          </div>
                          <div className="rsi-kg-form-actions">
                            <input
                              className="rsi-kg-input"
                              aria-label="修订或失效原因"
                              value={invalidateReason}
                              onChange={(e) => setInvalidateReason(e.target.value)}
                              placeholder="填写修订或失效原因"
                            />
                            <Button
                              variant="danger"
                              size="sm"
                              pending={submittingLineage}
                              data-kg-invalidate-btn=""
                              onClick={() => void handleInvalidateNode(lineageDetail.node_id)}
                            >
                              一键失效追溯
                            </Button>
                          </div>
                        </div>

                        <div className="rsi-kg-lineage-cols">
                          <div>
                            <h4 className="rsi-kg-section-title">上游引用 ({lineageDetail.upstream.length})</h4>
                            {lineageDetail.upstream.length === 0 ? (
                              <p className="rsi-kg-empty">无上游依赖节点</p>
                            ) : (
                              lineageDetail.upstream.map((item) => (
                                <div key={item.link.link_id} className="rsi-kg-lineage-item">
                                  <span>{item.node.title || item.node.name || item.node.node_id}</span>
                                  <span className="rsi-kg-subline">
                                    关系: {item.link.relation_type} · 有效性继承:{' '}
                                    {item.link.validity_inherited ? '是' : '否'}
                                  </span>
                                </div>
                              ))
                            )}
                          </div>
                          <div>
                            <h4 className="rsi-kg-section-title">
                              下游受影响 ({lineageDetail.downstream.length})
                            </h4>
                            {lineageDetail.downstream.length === 0 ? (
                              <p className="rsi-kg-empty">无下游衍生节点</p>
                            ) : (
                              lineageDetail.downstream.map((item) => (
                                <div key={item.link.link_id} className="rsi-kg-lineage-item">
                                  <span>{item.node.title || item.node.name || item.node.node_id}</span>
                                  <span className="rsi-kg-subline">
                                    关系: {item.link.relation_type} · 状态:{' '}
                                    {item.node.validity_status || item.node.status || 'active'}
                                  </span>
                                </div>
                              ))
                            )}
                          </div>
                        </div>

                        {lineageDetail.revision_events.length > 0 ? (
                          <div>
                            <h4 className="rsi-kg-section-title">历史修订快照与影响记录</h4>
                            {lineageDetail.revision_events.map((ev) => (
                              <div key={ev.event_id} className="rsi-kg-lineage-item">
                                <span>
                                  [{ev.severity}] {ev.reason}
                                </span>
                                <span className="rsi-kg-subline">
                                  波及下游 {ev.affected_node_ids.length} 项 · 记录于 {ev.created_at}
                                </span>
                              </div>
                            ))}
                          </div>
                        ) : null}
                      </>
                    ) : (
                      <p className="rsi-kg-empty">请选择左侧研报或方法节点查看双向谱系与影响追溯。</p>
                    )}
                  </div>
                </div>
              </div>
            </>
          ) : null}

          {activeTab === 'graph' ? (
            <>
              <div className="rsi-kg-section">
                <div className="rsi-kg-section-head">
                  <h3 className="rsi-kg-section-title">产业链多层冲击传导模拟器 (Q165)</h3>
                  <p className="rsi-kg-section-note">
                    遇敞口未知 (unknown) 或 mechanism_hypothesis 证据自动停止数值外推，保留定性路径
                  </p>
                </div>

                <form
                  className="rsi-kg-form-grid"
                  data-kg-propagate-form=""
                  onSubmit={(e) => void handleSimulatePropagation(e)}
                >
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">冲击起始实体</span>
                    <Select value={shockStartId} onChange={(e) => setShockStartId(e.target.value)}>
                      <option value="">选择起始实体</option>
                      {entities.map((ent) => (
                        <option key={ent.entity_id} value={ent.entity_id}>
                          {ent.canonical_name} ({ent.entity_type})
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">冲击方向</span>
                    <Select
                      value={shockDir}
                      onChange={(e) => setShockDir(e.target.value as '+1' | '-1')}
                    >
                      <option value="+1">正向冲击 (+1)</option>
                      <option value="-1">负向冲击 (-1)</option>
                    </Select>
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">冲击幅度</span>
                    <input
                      className="rsi-kg-input"
                      type="number"
                      step="0.1"
                      min="0.1"
                      value={shockMag}
                      onChange={(e) => setShockMag(e.target.value)}
                    />
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">最大跳数</span>
                    <Select value={shockHops} onChange={(e) => setShockHops(e.target.value)}>
                      <option value="1">1 跳</option>
                      <option value="2">2 跳</option>
                      <option value="3">3 跳（默认）</option>
                      <option value="4">4 跳</option>
                    </Select>
                  </label>
                  <div className="rsi-kg-form-actions">
                    <Button type="submit" variant="primary" pending={simulating}>
                      推演传导
                    </Button>
                  </div>
                </form>

                {propagation ? (
                  <div className="rsi-kg-panel" data-kg-propagation-result="">
                    {propagation.cycles_detected.length > 0 ? (
                      <StatusBanner tone="warning">
                        检测到 {propagation.cycles_detected.length} 条环路传导并已自动截断：
                        {propagation.cycles_detected.map((c) => c.cycle_entity_names.join(' → ')).join('；')}
                      </StatusBanner>
                    ) : null}
                    {propagation.double_counting_warnings.length > 0 ? (
                      <StatusBanner tone="warning">
                        重复计数预警：{propagation.double_counting_warnings.map((w) => w.warning).join('；')}
                      </StatusBanner>
                    ) : null}

                    {svgLayout.nodes.length > 0 ? (
                      <div className="rsi-kg-svg-stage">
                        <svg
                          className="rsi-kg-svg"
                          viewBox={`0 0 ${svgLayout.width} ${svgLayout.height}`}
                          role="img"
                          aria-label="产业链多层传导路径图"
                        >
                          {svgLayout.edges.map((ed) => (
                            <line
                              key={ed.key}
                              className="rsi-kg-svg-edge"
                              data-dir={ed.direction}
                              data-stopped={ed.stopped ? 'true' : 'false'}
                              x1={ed.x1}
                              y1={ed.y1}
                              x2={ed.x2}
                              y2={ed.y2}
                            />
                          ))}
                          {svgLayout.nodes.map((node) => (
                            <g key={node.entityId} transform={`translate(${node.x}, ${node.y})`}>
                              <rect
                                className="rsi-kg-svg-node-box"
                                data-origin={node.isOrigin ? 'true' : 'false'}
                                width="132"
                                height="40"
                                rx="6"
                              />
                              <text className="rsi-kg-svg-node-label" x="8" y="17">
                                {node.name.slice(0, 10)}
                              </text>
                              <text className="rsi-kg-svg-node-meta" x="8" y="32">
                                {node.isOrigin ? '冲击源' : `第 ${node.hop} 跳 · ${node.direction}`}
                              </text>
                            </g>
                          ))}
                        </svg>
                      </div>
                    ) : null}

                    {propagation.paths.length === 0 ? (
                      <p className="rsi-kg-empty">该起始实体暂无有效下游传导边。</p>
                    ) : (
                      <div className="rsi-kg-table-wrap">
                        <table className="rsi-kg-table" data-kg-propagation-table="">
                          <thead>
                            <tr>
                              <th>传导路径</th>
                              <th className="is-num">跳数</th>
                              <th>定性方向</th>
                              <th className="is-num">累计时滞 (天)</th>
                              <th>对冲/抵消因素</th>
                              <th className="is-num">数值外推 / 停止原因</th>
                            </tr>
                          </thead>
                          <tbody>
                            {propagation.paths.map((p, idx) => (
                              <tr key={`${p.target_entity_id}-${idx}`}>
                                <td>
                                  <span>{p.path_entity_names.join(' → ')}</span>
                                  <div className="rsi-kg-subline">
                                    关系: {p.relations.join(' / ')} · 证据: {p.evidence_levels.join(' / ')}
                                  </div>
                                </td>
                                <td className="is-num">{p.hop_count}</td>
                                <td>
                                  <span
                                    className={
                                      p.qualitative_direction === '+1'
                                        ? 'rsi-kg-dir-pos'
                                        : p.qualitative_direction === '-1'
                                          ? 'rsi-kg-dir-neg'
                                          : 'rsi-kg-dir-mixed'
                                    }
                                  >
                                    {p.qualitative_direction}
                                  </span>
                                </td>
                                <td className="is-num">{p.cumulative_lag_days}</td>
                                <td>{p.offset_factors.length > 0 ? p.offset_factors.join('、') : '--'}</td>
                                <td className="is-num">
                                  {p.numerical_extrapolation_stopped ? (
                                    <Badge tone="warning">
                                      停止外推：{formatStopReason(p.numerical_extrapolation_stopped_reason)}
                                    </Badge>
                                  ) : (
                                    <span className="rsi-kg-num">
                                      {p.estimated_magnitude !== null ? p.estimated_magnitude.toFixed(4) : '--'}
                                    </span>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                ) : null}
              </div>

              <div className="rsi-kg-section">
                <h3 className="rsi-kg-section-title">实体与传导边登记</h3>
                <form className="rsi-kg-form-grid" onSubmit={(e) => void handleCreateEntity(e)}>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">实体名称</span>
                    <input
                      className="rsi-kg-input"
                      value={entName}
                      onChange={(e) => setEntName(e.target.value)}
                      placeholder="例如：碳酸锂 / 宁德时代"
                    />
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">实体类型</span>
                    <Select
                      value={entType}
                      onChange={(e) => setEntType(e.target.value as EntityType)}
                    >
                      {ENTITY_TYPE_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">证券代码 / 编码</span>
                    <input
                      className="rsi-kg-input"
                      value={entTicker}
                      onChange={(e) => setEntTicker(e.target.value)}
                      placeholder="如 300750.SZ"
                    />
                  </label>
                  <div className="rsi-kg-form-actions">
                    <Button type="submit" variant="secondary">
                      新增实体
                    </Button>
                  </div>
                </form>

                <form className="rsi-kg-form-grid" onSubmit={(e) => void handleCreateEdge(e)}>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">源实体</span>
                    <Select value={edgeSrcId} onChange={(e) => setEdgeSrcId(e.target.value)}>
                      <option value="">选择源实体</option>
                      {entities.map((ent) => (
                        <option key={ent.entity_id} value={ent.entity_id}>
                          {ent.canonical_name}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">目标实体</span>
                    <Select value={edgeTgtId} onChange={(e) => setEdgeTgtId(e.target.value)}>
                      <option value="">选择目标实体</option>
                      {entities.map((ent) => (
                        <option key={ent.entity_id} value={ent.entity_id}>
                          {ent.canonical_name}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">传导关系</span>
                    <Select
                      value={edgeRel}
                      onChange={(e) => setEdgeRel(e.target.value as EdgeRelationType)}
                    >
                      {EDGE_RELATION_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">方向</span>
                    <Select
                      value={edgeDir}
                      onChange={(e) => setEdgeDir(e.target.value as EdgeDirection)}
                    >
                      <option value="+1">正向 (+1)</option>
                      <option value="-1">负向 (-1)</option>
                      <option value="mixed">混合 (mixed)</option>
                    </Select>
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">敞口比例（留空即 unknown）</span>
                    <input
                      className="rsi-kg-input"
                      type="number"
                      step="0.05"
                      min="0"
                      value={edgeExposure}
                      onChange={(e) => setEdgeExposure(e.target.value)}
                      placeholder="留空 = unknown"
                    />
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">时滞 (天)</span>
                    <input
                      className="rsi-kg-input"
                      type="number"
                      min="0"
                      value={edgeLag}
                      onChange={(e) => setEdgeLag(e.target.value)}
                    />
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">证据级别 (Q166)</span>
                    <Select
                      value={edgeEvidence}
                      onChange={(e) => setEdgeEvidence(e.target.value as EvidenceLevel)}
                    >
                      {EVIDENCE_LEVEL_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">抵消因素（逗号分隔）</span>
                    <input
                      className="rsi-kg-input"
                      value={edgeOffsets}
                      onChange={(e) => setEdgeOffsets(e.target.value)}
                      placeholder="长协锁价, 顺价能力"
                    />
                  </label>
                  <div className="rsi-kg-form-actions">
                    <Button type="submit" variant="secondary">
                      新增有向边
                    </Button>
                  </div>
                </form>

                {edges.length > 0 ? (
                  <div className="rsi-kg-table-wrap">
                    <table className="rsi-kg-table">
                      <thead>
                        <tr>
                          <th>关系边</th>
                          <th>方向</th>
                          <th className="is-num">敞口比例</th>
                          <th className="is-num">时滞 (天)</th>
                          <th>证据级别</th>
                          <th>冲突状态</th>
                        </tr>
                      </thead>
                      <tbody>
                        {edges.map((ed) => (
                          <tr key={ed.edge_id}>
                            <td>
                              {entityNameById.get(ed.source_entity_id) ?? ed.source_entity_id} →{' '}
                              {entityNameById.get(ed.target_entity_id) ?? ed.target_entity_id}
                              <div className="rsi-kg-subline">{ed.relation_type}</div>
                            </td>
                            <td>{ed.direction}</td>
                            <td className="is-num">{formatExposureRatio(ed.exposure_ratio)}</td>
                            <td className="is-num">{ed.lag_days}</td>
                            <td>{ed.evidence_level}</td>
                            <td>
                              <Badge tone={statusTone(ed.conflict_status)}>{ed.conflict_status}</Badge>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : null}
              </div>
            </>
          ) : null}

          {activeTab === 'obsidian' ? (
            <>
              <div className="rsi-kg-section">
                <div className="rsi-kg-section-head">
                  <h3 className="rsi-kg-section-title">Obsidian Vault Markdown 确定性导出 (Q70)</h3>
                  <p className="rsi-kg-section-note">
                    含 YAML frontmatter（id / type / as_of / evidence_level / source_ref）与 [[wikilink]]
                  </p>
                </div>
                <div className="rsi-kg-split">
                  <div>
                    {obsidianNotes.length === 0 ? (
                      <p className="rsi-kg-empty">暂无可导出的知识笔记。</p>
                    ) : (
                      <ul className="rsi-kg-list">
                        {obsidianNotes.map((note) => (
                          <li key={note.filename}>
                            <button
                              type="button"
                              className="rsi-kg-list-btn"
                              aria-current={selectedNote?.filename === note.filename ? 'true' : undefined}
                              onClick={() => setSelectedNoteFile(note.filename)}
                            >
                              <span className="rsi-kg-ellipsis" data-tooltip={note.filename}>
                                {note.filename}
                              </span>
                              <Badge tone="neutral">{note.node_type}</Badge>
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                  <div>
                    {selectedNote ? (
                      <pre className="rsi-kg-markdown-pre" data-kg-obsidian-preview="">
                        {selectedNote.markdown}
                      </pre>
                    ) : (
                      <p className="rsi-kg-empty">选择左侧笔记预览 Obsidian Markdown 内容。</p>
                    )}
                  </div>
                </div>
              </div>

              <div className="rsi-kg-section">
                <div className="rsi-kg-section-head">
                  <h3 className="rsi-kg-section-title">Obsidian 批注与修改提案入队 (Q23)</h3>
                  <p className="rsi-kg-section-note">
                    所有外部批注仅进入 candidate_review 审核队列，绝不直接改写已批准正式节点
                  </p>
                </div>
                <form className="rsi-kg-form-grid" onSubmit={(e) => void handleSubmitAnnotation(e)}>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">目标知识节点</span>
                    <Select value={obsTargetId} onChange={(e) => setObsTargetId(e.target.value)}>
                      <option value="">选择目标节点</option>
                      {allLineageNodes.map((n) => (
                        <option key={n.id} value={n.id}>
                          {n.label}
                        </option>
                      ))}
                      {entities.map((ent) => (
                        <option key={ent.entity_id} value={ent.entity_id}>
                          [实体] {ent.canonical_name}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="rsi-kg-field">
                    <span className="rsi-kg-label">批注作者</span>
                    <input
                      className="rsi-kg-input"
                      value={obsAuthor}
                      onChange={(e) => setObsAuthor(e.target.value)}
                      placeholder="analyst"
                    />
                  </label>
                  <label className="rsi-kg-field rsi-kg-field-wide">
                    <span className="rsi-kg-label">Markdown 批注 / 参数提案</span>
                    <textarea
                      className="rsi-kg-textarea"
                      value={obsMarkdown}
                      onChange={(e) => setObsMarkdown(e.target.value)}
                      placeholder="例如：param: window=60\n> 建议补充 2022 熊市样本验证 [[reports/rpt_xxx]]"
                    />
                  </label>
                  <div className="rsi-kg-form-actions rsi-kg-field-wide">
                    <Button type="submit" variant="primary" pending={submittingObs}>
                      提交候选审核
                    </Button>
                  </div>
                </form>

                {annotations.length > 0 ? (
                  <div className="rsi-kg-table-wrap">
                    <table className="rsi-kg-table" data-kg-annotations-table="">
                      <thead>
                        <tr>
                          <th>目标节点</th>
                          <th>作者</th>
                          <th>解析提案数</th>
                          <th>队列状态</th>
                          <th>创建时间</th>
                        </tr>
                      </thead>
                      <tbody>
                        {annotations.map((ann) => (
                          <tr key={ann.annotation_id}>
                            <td>
                              {ann.target_id} ({ann.target_type})
                              <div className="rsi-kg-subline">{ann.markdown_note.slice(0, 80)}</div>
                            </td>
                            <td>{ann.author}</td>
                            <td className="is-num">{ann.parsed_proposals.length}</td>
                            <td>
                              <Badge tone="warning">{ann.queue_status}</Badge>
                            </td>
                            <td className="rsi-kg-num">{ann.created_at}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="rsi-kg-empty">候选审核队列暂无待处理批注。</p>
                )}
              </div>
            </>
          ) : null}
        </div>
      )}
    </section>
  );
}

export default KnowledgeGraphWorkspace;
