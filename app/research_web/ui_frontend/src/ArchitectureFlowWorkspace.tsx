import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
  type WheelEvent as ReactWheelEvent,
} from 'react';
import {
  Button,
  StateView,
  StatusBanner,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { resolveCurrentAccountId } from './device-prefs';
import { isLiveHttpRuntime } from './live-inbox-feed';
import { queuePrompt } from './terminal-handoff';
import {
  architectureFlowStreamUrl,
  automationModeLabel,
  buildArchitectureDiffSummary,
  buildArchitectureReviewPrompt,
  buildBriefItemFixPrompt,
  buildNodePodStatus,
  buildPinActionPrompt,
  buildRemovedBaselineNodes,
  computeArchitectureDiff,
  computeBlastRadius,
  computeTraceLineage,
  describeLiveOperation,
  extractNodeHealthRatio,
  extractPipelineGates,
  fetchArchitectureCodePeek,
  fetchArchitectureHistory,
  fetchArchitectureTopology,
  fetchModuleInternalTopology,
  formatCommitTitleZh,
  getEdgeChannel,
  getNodeBespokeKind,
  getNodeGravityTier,
  getNodeVisualArchetype,
  getNodeVisualScale,
  isBusinessLiveEvent,
  nodeStatusLabel,
  normalizeLiveBrief,
  readArchitectureBaseline,
  readArchitecturePins,
  readMutedIssueIds,
  resolveCommitChangeMeta,
  resolveLiveEventHops,
  saveArchitectureBaseline,
  saveArchitecturePins,
  saveMutedIssueIds,
  searchArchitectureEntities,
  triggerLiveArchitectureProbe,
  type ArchitectureActivityTick,
  type ArchitectureBaselineSnapshot,
  type ArchitectureCodePeekPayload,
  type ArchitectureEdge,
  type ArchitectureGitCommitItem,
  type ArchitectureLiveBriefItem,
  type ArchitectureNode,
  type ArchitecturePin,
  type ArchitecturePinTargetType,
  type ArchitecturePipeGate,
  type ArchitectureRecentEvent,
  type ArchitectureSearchHit,
  type ArchitectureSlowEdge,
  type ArchitectureTopologyPayload,
  type ArchitectureZoomLevel,
  type BlastRadiusResult,
  type NodeBespokeKind,
  type NodeGravityTier,
} from './architecture-topology-model';
import { Architecture3DCanvas } from './Architecture3DCanvas';
import './styles/architecture-flow.css';

type ViewMode = '2d' | '3d';
type SseState = 'connecting' | 'connected' | 'offline';
type WingFilter =
  | 'overview'
  | 'doing'
  | 'tasks'
  | 'issues'
  | 'blockers'
  | 'outputs'
  | 'freshness'
  | 'evolution'
  | 'guardrails';

interface NodeAnchorBox {
  left: number;
  top: number;
  right: number;
  bottom: number;
  cx: number;
  cy: number;
  width: number;
  height: number;
  stageIndex: number;
}

interface PolyPoint {
  x: number;
  y: number;
}

interface ComputedConduit {
  edge: ArchitectureEdge;
  d: string;
  points: PolyPoint[];
  cumLengths: number[];
  totalLength: number;
  isExteriorRsi: boolean;
}

interface LiveNodeHit {
  atMs: number;
  durationMs: number | null;
  statusCode: number | null;
  path: string;
  label: string;
  failed: boolean;
  count: number;
}

interface LiveSignalParticle {
  id: string;
  sourceId: string;
  targetId: string;
  t: number;
  tone: string;
  label: string;
  failed?: boolean;
  finalFailed?: boolean;
  haltedAtMs?: number | null;
  arrived?: boolean;
  relayed?: boolean;
  remainingHops?: string[];
}

interface ArrivalRipple {
  nodeId: string;
  tone: 'success' | 'warning' | 'danger';
  age: number;
  maxAge: number;
}

interface ActiveJourneyNotice {
  label: string;
  routeSummary: string;
  durationMs?: number | null;
  failed?: boolean;
  tone: 'success' | 'warning' | 'danger';
}

interface PinTargetDraft {
  targetType: ArchitecturePinTargetType;
  targetId: string;
  targetTitle: string;
}

interface PortTerminalPad {
  key: string;
  nodeId: string;
  x: number;
  y: number;
  edgeIds: string[];
}

interface SlowConduitCallout {
  edgeId: string;
  x: number;
  y: number;
  anchor: 'start' | 'middle';
  label: string;
  tooltip: string;
}

function formatDurationCompact(ms: number): string {
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`;
  return `${Math.round(ms)}ms`;
}

function snapPointToBoxEdge(
  pt: PolyPoint,
  box: NodeAnchorBox,
): { x: number; y: number; side: 'top' | 'bottom' | 'left' | 'right' } {
  const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));
  const dTop = Math.abs(pt.y - box.top);
  const dBot = Math.abs(pt.y - box.bottom);
  const dLeft = Math.abs(pt.x - box.left);
  const dRight = Math.abs(pt.x - box.right);
  const minD = Math.min(dTop, dBot, dLeft, dRight);
  if (minD === dTop) {
    return { x: clamp(pt.x, box.left + 4, box.right - 4), y: box.top, side: 'top' };
  }
  if (minD === dBot) {
    return { x: clamp(pt.x, box.left + 4, box.right - 4), y: box.bottom, side: 'bottom' };
  }
  if (minD === dLeft) {
    return { x: box.left, y: clamp(pt.y, box.top + 4, box.bottom - 4), side: 'left' };
  }
  return { x: box.right, y: clamp(pt.y, box.top + 4, box.bottom - 4), side: 'right' };
}

function isEditableKeyboardTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  const tag = target.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';
}

function isLikelyFilePath(val: string): boolean {
  const trimmed = val.trim();
  if (!trimmed) return false;
  return trimmed.includes('/') || /\.(py|ts|tsx|js|jsx|mjs|css|json|sql|md)$/i.test(trimmed);
}

function formatPeekFileName(relPath: string, allPaths: readonly string[]): string {
  const parts = relPath.split('/').filter(Boolean);
  const base = parts[parts.length - 1] || relPath;
  const duplicates = allPaths.filter((p) => (p.split('/').pop() || p) === base).length;
  if (duplicates > 1 && parts.length >= 2) {
    return `${parts[parts.length - 2]}/${base}`;
  }
  return base;
}

const STATIC_PEEK_METRIC_LABELS = new Set(['文件', '代码', '源码', '路由', '行数', '文件数', '代码行']);

export interface ArchitectureFlowWorkspaceProps {
  initialTopology?: ArchitectureTopologyPayload | null;
  accountNamespace?: string;
  onNavigate?: (href: string) => void;
  onSwitchToToday?: () => void;
}

const EMPTY_ID_SET: Set<string> = new Set<string>();

const COMPACT_STAGE_TITLES: Readonly<Record<string, string>> = {
  L5: '交付',
  L4: '应用',
  L3: '编排',
  L2: '治理',
  L1: '数据',
  D4: '入口',
  D3: '调度',
  D2: '存储',
  D1: '数据源',
  M4: '路由',
  M3: '引擎',
  M2: '模型',
  M1: '存储',
};

const WING_PRIMARY_TABS: readonly {
  key: 'overview' | 'blockers' | 'doing' | 'issues';
  label: string;
  signal?: 'blockers' | 'doing' | 'issues';
}[] = [
  { key: 'overview', label: '全部' },
  { key: 'blockers', label: '阻塞', signal: 'blockers' },
  { key: 'doing', label: '运行', signal: 'doing' },
  { key: 'issues', label: '问题', signal: 'issues' },
] as const;

const WING_MORE_TABS: readonly {
  key: Exclude<WingFilter, 'overview' | 'blockers' | 'doing' | 'issues'>;
  label: string;
}[] = [
  { key: 'tasks', label: '任务' },
  { key: 'outputs', label: '成果' },
  { key: 'freshness', label: '水位' },
  { key: 'evolution', label: '进化' },
  { key: 'guardrails', label: '资源' },
] as const;

const WING_FILTER_TITLES: Readonly<Record<WingFilter, { title: string; empty: string }>> = {
  overview: { title: '全部', empty: '空闲' },
  doing: { title: '运行', empty: '空闲' },
  tasks: { title: '任务', empty: '空闲' },
  issues: { title: '问题', empty: '空闲' },
  blockers: { title: '阻塞', empty: '空闲' },
  outputs: { title: '成果', empty: '空闲' },
  freshness: { title: '水位', empty: '空闲' },
  evolution: { title: '进化', empty: '空闲' },
  guardrails: { title: '资源', empty: '空闲' },
};

const SKELETON_LEDGER_GROUPS: readonly { title: string; rows: readonly string[] }[] = [
  { title: '阻塞', rows: ['78%', '64%'] },
  { title: '运行', rows: ['72%', '84%', '58%'] },
  { title: '问题', rows: ['68%', '76%'] },
] as const;

const SKELETON_TIERS: readonly {
  code: string;
  title: string;
  pods: readonly { gravity: NodeGravityTier; titleWidth: string }[];
}[] = [
  {
    code: 'L5',
    title: '交付',
    pods: [
      { gravity: 'anchor', titleWidth: '4.5rem' },
      { gravity: 'flank', titleWidth: '4rem' },
      { gravity: 'anchor', titleWidth: '4.8rem' },
      { gravity: 'flank', titleWidth: '4.2rem' },
    ],
  },
  {
    code: 'L4',
    title: '应用',
    pods: [
      { gravity: 'core', titleWidth: '4.5rem' },
      { gravity: 'core', titleWidth: '4.2rem' },
      { gravity: 'core', titleWidth: '4.5rem' },
      { gravity: 'core', titleWidth: '4.2rem' },
    ],
  },
  {
    code: 'L3',
    title: '编排',
    pods: [
      { gravity: 'anchor', titleWidth: '4.8rem' },
      { gravity: 'anchor', titleWidth: '5.2rem' },
      { gravity: 'flank', titleWidth: '4.2rem' },
    ],
  },
  {
    code: 'L2',
    title: '治理',
    pods: [
      { gravity: 'core', titleWidth: '4.6rem' },
      { gravity: 'core', titleWidth: '4.2rem' },
      { gravity: 'core', titleWidth: '4.6rem' },
      { gravity: 'flank', titleWidth: '4.2rem' },
    ],
  },
  {
    code: 'L1',
    title: '数据',
    pods: [
      { gravity: 'anchor', titleWidth: '4.8rem' },
      { gravity: 'core', titleWidth: '4.5rem' },
      { gravity: 'flank', titleWidth: '3.8rem' },
      { gravity: 'flank', titleWidth: '4.2rem' },
    ],
  },
] as const;

type WingCardSectionKind = 'blockers' | 'doing' | 'issues' | 'other';

function escapeRegExp(raw: string): string {
  return raw.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

const STATUS_SHORT_MAP: Readonly<Record<string, string>> = {
  awaiting_review: '待审',
  pending_review: '待审',
  review: '待审',
  blocked_data: '缺数',
  data_missing: '缺数',
  missing_data: '缺数',
  blocked: '阻塞',
  live_http: '运行',
  running: '运行',
  active: '运行',
  in_progress: '运行',
  queued: '排队',
  pending: '待定',
  degraded: '降级',
  warning: '告警',
  error: '异常',
  failed: '失败',
  offline: '离线',
  ready: '就绪',
  ok: '正常',
  healthy: '正常',
  completed: '完成',
  done: '完成',
  manual: '人工',
  manual_gate: '人工',
  hybrid: '半自',
  auto: '自动',
  full_auto: '全自',
  measured: '实测',
  optional: '可选',
  proposed: '待审',
  pending_approval: '待审',
};

function formatCompactStatus(raw?: string): string {
  if (!raw) return '';
  const key = raw.trim().toLowerCase();
  if (STATUS_SHORT_MAP[key]) return STATUS_SHORT_MAP[key];
  const cleaned = raw.trim();
  if (cleaned === '等待人工审阅' || cleaned === '待审阅') return '待审';
  if (cleaned === '缺少数据' || cleaned === '数据阻塞') return '缺数';
  if (cleaned === '运行中') return '运行';
  return cleaned.length > 4 ? cleaned.slice(0, 4) : cleaned;
}

function formatCompactDetail(raw?: string): string {
  if (!raw) return '';
  return raw
    .replace(/^工作流\s+/u, '')
    .replace(/草稿已就绪，等待人工审阅定稿[。.]?/u, '待人工审阅')
    .replace(/等待人工审阅定稿[。.]?/u, '待审')
    .replace(/等待补齐缺失行情后继续[。.]?/u, '缺行情')
    .trim();
}

function formatWingCardDisplay(
  item: ArchitectureLiveBriefItem,
  sectionKind: WingCardSectionKind,
  modTitle: string,
): { title: string; status: string; detail: string } {
  let title = (item.title || '').trim();
  let status = formatCompactStatus(item.status);
  let detail = formatCompactDetail(item.detail);

  // In `issues` section, strip redundant trailing 异常/告警/失败 from the title
  if (sectionKind === 'issues') {
    const strippedTail = title.replace(/\s*(?:连接)?(?:异常|告警|失败)$/u, '').trim();
    if (strippedTail) title = strippedTail;
  }

  // Strip redundant module prefixes already shown in the footer (only when remainder is non-empty)
  const prefixPatterns = [
    modTitle ? `${escapeRegExp(modTitle)}\\s*(?:推理|处理|执行)?\\s*[·:：\\-]\\s*` : '',
    'FinGPT\\s*(?:推理|编排|会话)?\\s*[·:：]\\s*',
    'DataHub\\s*[·:：]\\s*',
  ].filter(Boolean);

  let prefixStripped = false;
  for (const pat of prefixPatterns) {
    const stripped = title.replace(new RegExp(`^${pat}`, 'iu'), '').trim();
    if (stripped && stripped !== title) {
      title = stripped;
      prefixStripped = true;
      break;
    }
  }
  if (!prefixStripped && modTitle) {
    const spaceStripped = title.replace(new RegExp(`^${escapeRegExp(modTitle)}\\s+`, 'iu'), '').trim();
    if (spaceStripped.length >= 2 && spaceStripped !== title) {
      title = spaceStripped;
    }
  }

  // Suppress section-redundant status badges
  if (sectionKind === 'doing') {
    if (status === '运行' || status === '进行中') {
      status = '';
    }
  } else if (sectionKind === 'issues') {
    if (/^(?:会话)?推理中断$/u.test(detail)) {
      status = '中断';
      detail = '';
    } else if (status === '异常') {
      status = '';
    }
  }

  // Suppress pure status-echo details with no extra metric
  if (
    detail &&
    /^(?:FinGPT|DataHub|市场全景|资产终端|PIT\s*研究湖|报告工作流|研报工厂)?\s*[·:：]?\s*(?:运行中|同步中|生成中|处理中|进行中|执行中|推理中)$/iu.test(
      detail,
    )
  ) {
    detail = '';
  }

  // Strip redundant leading `${modTitle} ` before `→ ` when footer already shows modTitle
  if (detail && modTitle) {
    const arrowRe = new RegExp(`^${escapeRegExp(modTitle)}\\s*(?=→)`, 'iu');
    detail = detail.replace(arrowRe, '').trim();
    if (detail === modTitle) detail = '';
  }

  // In `issues` section, strip redundant `· 异常` / `异常 ` inside detail
  if (detail && sectionKind === 'issues') {
    detail = detail
      .replace(/·\s*异常\s+(?=\d)/gu, '· ')
      .replace(/\s*·\s*异常$/gu, '')
      .replace(/^异常\s*·\s*/gu, '')
      .replace(/异常\s+(?=\d)/gu, '')
      .trim();
  }

  if (detail && (detail === title || detail === status)) {
    detail = '';
  }

  return { title: title || item.title, status, detail };
}

const PIN_QUICK_CHIPS = [
  '绕过门控？',
  '能否全自动？',
  '耦合过重？',
] as const;

const MIN_ZOOM = 0.65;
const MAX_ZOOM = 1.65;
const DRILL_CACHE_TTL_MS = 30_000;
const DRILL_PREFETCH_DELAY_MS = 120;

function isReducedMotion(): boolean {
  if (typeof window === 'undefined') return true;
  try {
    if (document.documentElement.getAttribute('data-motion') === 'reduced') return true;
    return Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches);
  } catch {
    return false;
  }
}

function measureLocalBox(el: HTMLElement, ancestor: HTMLElement): { left: number; top: number; width: number; height: number } {
  let left = 0;
  let top = 0;
  let cur: HTMLElement | null = el;
  while (cur && cur !== ancestor) {
    left += cur.offsetLeft;
    top += cur.offsetTop;
    cur = cur.offsetParent as HTMLElement | null;
  }
  return {
    left,
    top,
    width: el.offsetWidth,
    height: el.offsetHeight,
  };
}

function formatShortTime(iso?: string): string {
  if (!iso) return '';
  const parsed = Date.parse(iso);
  if (!Number.isFinite(parsed)) return '';
  const d = new Date(parsed);
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  const ss = String(d.getSeconds()).padStart(2, '0');
  return `${hh}:${mm}:${ss}`;
}

function formatCommitDateCompact(commit: Pick<ArchitectureGitCommitItem, 'is_working_tree' | 'committed_at'>): string {
  if (commit.is_working_tree) return '未提交';
  if (!commit.committed_at) return '';
  const parsed = Date.parse(commit.committed_at);
  if (!Number.isFinite(parsed)) return '';
  const d = new Date(parsed);
  const now = new Date();
  if (
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate()
  ) {
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  }
  return `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function stripDuplicateCommitPrefix(
  titleZh: string,
  changeLabel: string,
  isWorkingTree?: boolean,
): string {
  const trimmed = titleZh.trim();
  if (!trimmed) return trimmed;
  if (isWorkingTree || changeLabel === '当前改动') {
    const wipParen = trimmed.match(/^当前未提交改动[（(](.+)[）)]$/u);
    if (wipParen?.[1]?.trim()) return wipParen[1].trim();
    const wipStripped = trimmed.replace(/^当前未提交改动[：:\s·\-]*/u, '').trim();
    if (wipStripped) return wipStripped;
  }
  if (changeLabel) {
    const stripped = trimmed.replace(new RegExp(`^${escapeRegExp(changeLabel)}[：:\\s·\\-]*`, 'u'), '').trim();
    if (stripped) return stripped;
  }
  return trimmed;
}

/** Build a smooth SVG path with rounded 90-degree corners from an orthogonal polyline. */
function buildRoundedOrthoPath(points: PolyPoint[], cornerRadius = 10): {
  d: string;
  points: PolyPoint[];
  cumLengths: number[];
  totalLength: number;
} {
  if (points.length === 0) return { d: '', points: [], cumLengths: [0], totalLength: 0 };
  if (points.length === 1) return { d: `M ${points[0].x} ${points[0].y}`, points, cumLengths: [0], totalLength: 0 };

  const clean: PolyPoint[] = [points[0]];
  for (let i = 1; i < points.length; i += 1) {
    const prev = clean[clean.length - 1];
    if (Math.hypot(points[i].x - prev.x, points[i].y - prev.y) > 0.5) {
      clean.push(points[i]);
    }
  }

  const cumLengths: number[] = [0];
  let totalLength = 0;
  for (let i = 1; i < clean.length; i += 1) {
    totalLength += Math.hypot(clean[i].x - clean[i - 1].x, clean[i].y - clean[i - 1].y);
    cumLengths.push(totalLength);
  }

  if (clean.length === 2) {
    return {
      d: `M ${clean[0].x.toFixed(1)} ${clean[0].y.toFixed(1)} L ${clean[1].x.toFixed(1)} ${clean[1].y.toFixed(1)}`,
      points: clean,
      cumLengths,
      totalLength,
    };
  }

  const cmds: string[] = [`M ${clean[0].x.toFixed(1)} ${clean[0].y.toFixed(1)}`];
  for (let i = 1; i < clean.length - 1; i += 1) {
    const p0 = clean[i - 1];
    const p1 = clean[i];
    const p2 = clean[i + 1];
    const d1 = Math.hypot(p1.x - p0.x, p1.y - p0.y);
    const d2 = Math.hypot(p2.x - p1.x, p2.y - p1.y);
    const r = Math.min(cornerRadius, d1 * 0.45, d2 * 0.45);
    if (r < 1) {
      cmds.push(`L ${p1.x.toFixed(1)} ${p1.y.toFixed(1)}`);
      continue;
    }
    const ux1 = (p1.x - p0.x) / d1;
    const uy1 = (p1.y - p0.y) / d1;
    const ux2 = (p2.x - p1.x) / d2;
    const uy2 = (p2.y - p1.y) / d2;
    const bx = p1.x - ux1 * r;
    const by = p1.y - uy1 * r;
    const ax = p1.x + ux2 * r;
    const ay = p1.y + uy2 * r;
    cmds.push(`L ${bx.toFixed(1)} ${by.toFixed(1)} Q ${p1.x.toFixed(1)} ${p1.y.toFixed(1)} ${ax.toFixed(1)} ${ay.toFixed(1)}`);
  }
  const last = clean[clean.length - 1];
  cmds.push(`L ${last.x.toFixed(1)} ${last.y.toFixed(1)}`);
  return { d: cmds.join(' '), points: clean, cumLengths, totalLength };
}

function evalPolyline(conduit: ComputedConduit, t: number): PolyPoint {
  const { points, cumLengths, totalLength } = conduit;
  if (points.length === 0) return { x: 0, y: 0 };
  if (points.length === 1 || totalLength <= 0.01) return points[0];
  const targetDist = Math.max(0, Math.min(1, t)) * totalLength;
  for (let i = 1; i < cumLengths.length; i += 1) {
    if (cumLengths[i] >= targetDist) {
      const segLen = Math.max(0.001, cumLengths[i] - cumLengths[i - 1]);
      const localT = (targetDist - cumLengths[i - 1]) / segLen;
      const a = points[i - 1];
      const b = points[i];
      return {
        x: a.x + (b.x - a.x) * localT,
        y: a.y + (b.y - a.y) * localT,
      };
    }
  }
  return points[points.length - 1];
}

/** Direction 4: 19 truly distinct, sculpted dual-tone SVG schematic emblems (rich inner facet fills, crisp 1.4px outline). */
function ModuleEmblem({
  kind,
  gravity,
}: {
  kind: NodeBespokeKind;
  gravity: NodeGravityTier;
}) {
  return (
    <svg
      className="rwb-arch-emblem"
      data-kind={kind}
      data-gravity={gravity}
      viewBox="0 0 32 32"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {kind === 'datahub_silo' ? (
        <>
          <path className="rwb-arch-emblem-facet" d="M5.5 8.5v15c0 1.2 2.2 2.2 5 2.2s5-1 5-2.2v-15" />
          <ellipse className="rwb-arch-emblem-facet-strong" cx="10.5" cy="8.5" rx="5" ry="2.1" />
          <path d="M5.5 14c0 1.2 2.2 2.2 5 2.2s5-1 5-2.2" strokeWidth="0.85" opacity="0.6" />
          <path d="M5.5 19c0 1.2 2.2 2.2 5 2.2s5-1 5-2.2" strokeWidth="0.85" opacity="0.48" />
          <path className="rwb-arch-emblem-facet" d="M16.5 12v11.5c0 1.2 2.2 2.2 5 2.2s5-1 5-2.2V12" />
          <ellipse className="rwb-arch-emblem-facet-strong" cx="21.5" cy="12" rx="5" ry="2.1" />
          <path d="M15.5 10.5h3.5V9" strokeWidth="0.9" opacity="0.72" />
          <path d="M21.5 9.8V6.2M19.5 6.2h4" strokeWidth="0.9" opacity="0.62" />
        </>
      ) : kind === 'pit_vault' ? (
        <>
          <path className="rwb-arch-emblem-facet" d="M5 10v13.5c0 1.6 4.9 2.8 11 2.8s11-1.2 11-2.8V10" />
          <ellipse className="rwb-arch-emblem-facet-strong" cx="16" cy="10" rx="11" ry="3.2" />
          <path d="M5 15c0 1.6 4.9 2.8 11 2.8s11-1.2 11-2.8" strokeWidth="0.9" opacity="0.62" />
          <path d="M5 19.5c0 1.6 4.9 2.8 11 2.8s11-1.2 11-2.8" strokeWidth="0.9" opacity="0.5" />
          <ellipse cx="16" cy="10" rx="4.2" ry="1.2" strokeWidth="0.85" opacity="0.7" />
          <path d="M16 5.2v3.6" strokeWidth="0.9" opacity="0.6" />
        </>
      ) : kind === 'wiki_library' ? (
        <>
          <path className="rwb-arch-emblem-facet" d="M5.5 25V8.5l4-2.5h13l4 2.5V25H5.5z" />
          <path d="M5.5 14h21M5.5 19.5h21" strokeWidth="0.9" opacity="0.58" />
          <path d="M10.5 9.5v4.5M14.5 9.5v4.5M19 9.5v4.5" strokeWidth="0.9" opacity="0.65" />
          <path d="M11.5 15v4.5M16.5 15v4.5M21 15v4.5" strokeWidth="0.9" opacity="0.55" />
          <path d="M12.5 22.2h7" strokeWidth="0.9" opacity="0.65" />
        </>
      ) : kind === 'mcp_bridge' ? (
        <>
          <path className="rwb-arch-emblem-facet" d="M9.5 10.5c3.8 6.2 9.2 6.2 13 0V23h-13V10.5z" stroke="none" />
          <path d="M4 23h24" />
          <path d="M9.5 23V8.5M22.5 23V8.5" />
          <path d="M8 8.5h3M21 8.5h3" strokeWidth="0.9" />
          <path d="M9.5 10.5c3.8 6.2 9.2 6.2 13 0" />
          <path d="M4.5 17.8c2.2-1.4 3.8-3.8 5-7.3M27.5 17.8c-2.2-1.4-3.8-3.8-5-7.3" strokeWidth="0.9" opacity="0.68" />
          <path d="M13 14.5v8.5M16 15.2V23M19 14.5v8.5" strokeWidth="0.85" opacity="0.52" />
        </>
      ) : kind === 'dq_checkpoint' ? (
        <>
          <path className="rwb-arch-emblem-facet" d="M6 25.5V9.5L16 5.5l10 4v16" />
          <path d="M6 13h20" strokeWidth="0.9" opacity="0.58" />
          <path className="rwb-arch-emblem-facet-strong" d="M11.5 25.5v-8h9v8" />
          <path d="M14.5 17.5v8M17.5 17.5v8" strokeWidth="0.85" opacity="0.58" />
          <path d="M12 9.8h8" strokeWidth="0.9" opacity="0.72" />
        </>
      ) : kind === 'veto_shield' ? (
        <>
          <path className="rwb-arch-emblem-facet" d="M16 4.5l10 4v8.2c0 5.4-4.2 8.8-10 11-5.8-2.2-10-5.6-10-11V8.5l10-4z" />
          <path className="rwb-arch-emblem-facet-strong" d="M16 8l6.5 2.6v5.6c0 3.5-2.7 5.8-6.5 7.3-3.8-1.5-6.5-3.8-6.5-7.3v-5.6L16 8z" strokeWidth="0.85" opacity="0.65" />
          <path d="M12.5 13l7 6.5M19.5 13l-7 6.5" strokeWidth="1.35" />
        </>
      ) : kind === 'scheduler_clock' ? (
        <>
          <circle className="rwb-arch-emblem-facet" cx="16" cy="16" r="10.5" />
          <circle cx="16" cy="16" r="7.2" strokeWidth="0.85" opacity="0.44" />
          <path d="M16 7.5v1.8M16 22.7v1.8M7.5 16h1.8M22.7 16h1.8" strokeWidth="0.9" opacity="0.65" />
          <path d="M16 11v5l3.8 2.4" />
        </>
      ) : kind === 'tool_rsi_gear' ? (
        <>
          <circle className="rwb-arch-emblem-facet" cx="12.5" cy="13.5" r="5.5" />
          <circle cx="12.5" cy="13.5" r="2.1" strokeWidth="0.9" />
          <path d="M12.5 6.2v1.8M12.5 19v1.8M5.2 13.5H7M18 13.5h1.8M7.6 8.6l1.3 1.3M16.1 17.1l1.3 1.3M17.4 8.6l-1.3 1.3M8.9 17.1l-1.3 1.3" strokeWidth="0.9" />
          <circle className="rwb-arch-emblem-facet-strong" cx="21.5" cy="21" r="4" />
          <circle cx="21.5" cy="21" r="1.4" strokeWidth="0.85" />
          <path d="M21.5 15.6v1.4M21.5 25v1.4M16.1 21h1.4M25.5 21h1.4" strokeWidth="0.85" />
        </>
      ) : kind === 'logic_crystal' ? (
        <>
          <polygon className="rwb-arch-emblem-facet" points="16,3.8 26.5,16 16,28.2 5.5,16" />
          <polygon className="rwb-arch-emblem-facet-strong" points="16,8.5 22,16 16,23.5 10,16" strokeWidth="0.95" />
          <path d="M16 3.8v24.4M5.5 16h21" strokeWidth="0.85" opacity="0.48" />
          <path d="M10 10l2 2M22 10l-2 2M10 22l2-2M22 22l-2-2" strokeWidth="0.85" opacity="0.58" />
        </>
      ) : kind === 'fingpt_cluster' ? (
        <>
          <rect className="rwb-arch-emblem-facet-strong" x="12.5" y="5" width="7" height="20.5" rx="0.8" />
          <rect className="rwb-arch-emblem-facet" x="5" y="11" width="5.5" height="14.5" rx="0.8" />
          <rect className="rwb-arch-emblem-facet" x="21.5" y="9" width="5.5" height="16.5" rx="0.8" />
          <path d="M14.5 9h3M14.5 13h3M14.5 17h3" strokeWidth="0.9" opacity="0.7" />
          <path d="M10.5 15.5h2M19.5 14h2" strokeWidth="0.95" />
          <path d="M4 25.5h24" />
        </>
      ) : kind === 'skill_matrix' ? (
        <>
          <rect className="rwb-arch-emblem-facet-strong" x="5.5" y="5.5" width="5.5" height="5.5" rx="0.8" />
          <rect x="13.2" y="5.5" width="5.5" height="5.5" rx="0.8" />
          <rect x="21" y="5.5" width="5.5" height="5.5" rx="0.8" strokeWidth="0.9" opacity="0.62" />
          <rect x="5.5" y="13.2" width="5.5" height="5.5" rx="0.8" />
          <rect className="rwb-arch-emblem-facet-strong" x="13.2" y="13.2" width="5.5" height="5.5" rx="0.8" />
          <rect x="21" y="13.2" width="5.5" height="5.5" rx="0.8" />
          <rect x="5.5" y="21" width="5.5" height="5.5" rx="0.8" strokeWidth="0.9" opacity="0.62" />
          <rect x="13.2" y="21" width="5.5" height="5.5" rx="0.8" />
          <rect className="rwb-arch-emblem-facet-strong" x="21" y="21" width="5.5" height="5.5" rx="0.8" />
        </>
      ) : kind === 'market_board' ? (
        <>
          <rect className="rwb-arch-emblem-facet" x="4" y="6.5" width="24" height="15.5" rx="1.4" />
          <path d="M7.5 17.5l4-4.2 3.5 2.5 5.2-5.8 4.3 2.2" />
          <path d="M8.5 19.5v-1.2M12.5 19.5v-3.5M16.5 19.5v-2.2M20.5 19.5v-5M24 19.5v-3.2" strokeWidth="0.85" opacity="0.54" />
          <path d="M12 25.5h8M16 22v3.5" strokeWidth="1" opacity="0.68" />
        </>
      ) : kind === 'asset_terminal' ? (
        <>
          <rect className="rwb-arch-emblem-facet" x="4.5" y="7" width="11" height="10.5" rx="1" />
          <rect className="rwb-arch-emblem-facet" x="17" y="7" width="10.5" height="10.5" rx="1" />
          <path d="M7 13.5h5.5M7 10.5h3.5M19.5 13.5l2-2.5 2 1.5 1.8-2.5" strokeWidth="0.9" opacity="0.72" />
          <path className="rwb-arch-emblem-facet-strong" d="M6.5 21.5h19l2 3.5h-23l2-3.5z" />
          <path d="M10 17.5v4M22 17.5v4" strokeWidth="0.9" opacity="0.58" />
        </>
      ) : kind === 'intel_radar' ? (
        <>
          <path d="M9.5 22.5A9.5 9.5 0 0 1 22.5 9.5" />
          <path d="M13 22.5A6 6 0 0 1 22.5 13" strokeWidth="0.9" opacity="0.62" />
          <path d="M7 24.5l7.5-7.5" />
          <path className="rwb-arch-emblem-facet-strong" d="M14.5 17l3.5-8 5 5-8.5 3z" />
          <path d="M5 25.5h10" strokeWidth="1" opacity="0.68" />
        </>
      ) : kind === 'strategy_lab' ? (
        <>
          <path d="M6 12.5h20" />
          <path d="M16 7.5v17.5M10.5 25h11" />
          <path className="rwb-arch-emblem-facet-strong" d="M8.5 12.5L6 18.5h5l-2.5-6z" />
          <path className="rwb-arch-emblem-facet-strong" d="M23.5 12.5L21 18.5h5l-2.5-6z" />
          <path d="M13.5 7.5h5" strokeWidth="0.9" opacity="0.68" />
        </>
      ) : kind === 'report_press' ? (
        <>
          <path className="rwb-arch-emblem-facet" d="M5 25V14.5l6.5-3.8v3.8l6.5-3.8v3.8l9-4.8V25H5z" />
          <circle className="rwb-arch-emblem-facet-strong" cx="9.5" cy="8.2" r="2.6" strokeWidth="1" />
          <path d="M5 20h22" strokeWidth="0.9" opacity="0.58" />
          <path d="M11.5 25v-5M18 25v-5" strokeWidth="0.9" opacity="0.58" />
        </>
      ) : kind === 'delivery_beacon' ? (
        <>
          <path d="M16 6.5v19M11.5 25.5h9" />
          <path d="M12.5 21.5h7M13.5 17.5h5" strokeWidth="0.9" opacity="0.62" />
          <path d="M10.5 12.2a7.5 7.5 0 0 1 0-5.4M21.5 12.2a7.5 7.5 0 0 0 0-5.4" strokeWidth="1" />
          <path d="M7.5 14a11 11 0 0 1 0-9M24.5 14a11 11 0 0 0 0-9" strokeWidth="0.85" opacity="0.58" />
          <circle className="rwb-arch-emblem-facet-strong" cx="16" cy="9.5" r="2.2" />
        </>
      ) : kind === 'research_rsi_orbit' ? (
        <>
          <polygon className="rwb-arch-emblem-facet-strong" points="16,11.5 20.5,16 16,20.5 11.5,16" />
          <path d="M24.5 14.5A8.8 8.8 0 0 0 8.5 10.5" />
          <path d="M21.8 14.5h3.2v-3.2" />
          <path d="M7.5 17.5a8.8 8.8 0 0 0 16 4" />
          <path d="M10.2 17.5H7v3.2" />
        </>
      ) : kind === 'ops_gauge' ? (
        <>
          <circle className="rwb-arch-emblem-facet" cx="16" cy="17" r="10" />
          <path d="M9.5 19.5a7 7 0 0 1 13 0" strokeWidth="0.9" opacity="0.58" />
          <path d="M16 17l4.5-4.5" />
          <circle className="rwb-arch-emblem-facet-strong" cx="16" cy="17" r="1.8" />
          <path d="M12.5 5.2h7" strokeWidth="0.9" opacity="0.62" />
        </>
      ) : kind === 'provider_rack' ? (
        <>
          <rect className="rwb-arch-emblem-facet" x="5" y="6" width="22" height="5.2" rx="1" />
          <rect className="rwb-arch-emblem-facet" x="5" y="13.4" width="22" height="5.2" rx="1" />
          <rect className="rwb-arch-emblem-facet" x="5" y="20.8" width="22" height="5.2" rx="1" />
          <path d="M8.5 8.6h5.5M8.5 16h5.5M8.5 23.4h5.5" strokeWidth="0.9" opacity="0.64" />
          <path d="M21.5 8.6h2M21.5 16h2M21.5 23.4h2" strokeWidth="0.9" opacity="0.58" />
        </>
      ) : (
        <>
          <polygon className="rwb-arch-emblem-facet" points="16,5 25.5,10.2 25.5,21.8 16,27 6.5,21.8 6.5,10.2" />
          <path d="M6.5 10.2L16 15.6l9.5-5.4M16 15.6V27" strokeWidth="0.9" opacity="0.58" />
        </>
      )}
    </svg>
  );
}

/** Item 7: Dock each port micro-valve cleanly at the gated node's own port collar (ZERO arrow collisions!). */
function getPortMountedValveAnchor(
  conduit: ComputedConduit,
  gateNodeId: string,
): { x: number; y: number; vertical: boolean; tapX: number | null } {
  const pts = conduit.points;
  if (pts.length < 2) return { x: 0, y: 0, vertical: true, tapX: null };
  const fromSource = conduit.edge.source === gateNodeId;
  const p0 = fromSource ? pts[0] : pts[pts.length - 1];
  const p1 = fromSource ? pts[1] : pts[pts.length - 2];
  const dx = p1.x - p0.x;
  const dy = p1.y - p0.y;
  const len = Math.hypot(dx, dy);
  if (len < 1) return { x: p0.x, y: p0.y, vertical: true, tapX: null };
  const vertical = Math.abs(dy) >= Math.abs(dx);
  // Sit right at the gated node's own collar (12px out from port); if on target incoming stem (where arrowhead lives),
  // offset cleanly +13px horizontally beside the stem with a tiny tap stem back to the wire so zero arrowhead collision!
  const along = Math.min(13, Math.max(8, len * 0.42));
  const baseX = p0.x + (dx / len) * along;
  const baseY = p0.y + (dy / len) * along;
  if (!fromSource && vertical) {
    return { x: baseX + 13, y: baseY, vertical, tapX: baseX };
  }
  return { x: baseX, y: baseY, vertical, tapX: null };
}

function getConduitMidAnchor(conduit: ComputedConduit): PolyPoint {
  if (conduit.points.length >= 4) {
    const p1 = conduit.points[1];
    const p2 = conduit.points[2];
    if (Math.hypot(p2.x - p1.x, p2.y - p1.y) >= 24) {
      return { x: (p1.x + p2.x) / 2, y: (p1.y + p2.y) / 2 };
    }
  }
  return evalPolyline(conduit, 0.5);
}

function pinTargetLabel(type: ArchitecturePinTargetType): string {
  if (type === 'edge') return '数据管线';
  if (type === 'gate') return 'RSI 门控闸门';
  return '模块节点';
}

export function ArchitectureFlowWorkspace({
  initialTopology = null,
  accountNamespace,
  onNavigate,
}: ArchitectureFlowWorkspaceProps) {
  const [topology, setTopology] = useState<ArchitectureTopologyPayload | null>(initialTopology);
  const [drillModuleId, setDrillModuleId] = useState<string | null>(null);
  const [drillTopology, setDrillTopology] = useState<ArchitectureTopologyPayload | null>(null);
  const [drillLoading, setDrillLoading] = useState(false);
  const [drillingNodeId, setDrillingNodeId] = useState<string | null>(null);
  const [loading, setLoading] = useState(!initialTopology);
  const [refreshing, setRefreshing] = useState(false);
  const [probing, setProbing] = useState(false);
  const [error, setError] = useState('');

  // Left Collapsible Swiss Editorial Ledger (immediately visible on load)
  const [wingOpen, setWingOpen] = useState(true);
  const [wingFilter, setWingFilter] = useState<WingFilter>('overview');
  const [wingMoreOpen, setWingMoreOpen] = useState(false);

  const [viewMode, setViewMode] = useState<ViewMode>('2d');
  const [reset3DNonce, setReset3DNonce] = useState(0);
  const [dirty3D, setDirty3D] = useState(false);

  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);
  const [linkedHoverNodeId, setLinkedHoverNodeId] = useState<string | null>(null);
  const [hoveredLayerId, setHoveredLayerId] = useState<string | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [peekRootNodeId, setPeekRootNodeId] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [selectedGateId, setSelectedGateId] = useState<string | null>(null);
  const [hoveredGateInfo, setHoveredGateInfo] = useState<{ gateId: string; x: number; y: number } | null>(null);
  const [zoomTransition, setZoomTransition] = useState<'in' | 'out' | null>(null);

  // Smooth 2D Pan & Zoom (double-click empty space to reset) + End-to-End Trace Spotlight
  const [panZoom, setPanZoom] = useState<{ x: number; y: number; scale: number }>({ x: 0, y: 0, scale: 1 });
  const [isPanning, setIsPanning] = useState(false);
  const panDragRef = useRef<{ active: boolean; startX: number; startY: number; x0: number; y0: number }>({
    active: false,
    startX: 0,
    startY: 0,
    x0: 0,
    y0: 0,
  });
  const [traceAnchorNodeId, setTraceAnchorNodeId] = useState<string | null>(null);
  const [blastSourceNodeId, setBlastSourceNodeId] = useState<string | null>(null);

  // Direction 6: AI Git Commit Architecture Time Machine (`历史`)
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState('');
  const [historyCommits, setHistoryCommits] = useState<ArchitectureGitCommitItem[]>([]);
  const [hoveredCommitSha, setHoveredCommitSha] = useState<string | null>(null);
  const [selectedCommitSha, setSelectedCommitSha] = useState<string | null>(null);

  // Direction 8: Non-Core Issue Mute (`静音`)
  const [mutedIssueIds, setMutedIssueIds] = useState<string[]>(() => readMutedIssueIds());

  // Direction 9: Linear Peek Live Code & Log Peek
  const [peekFilePath, setPeekFilePath] = useState<string | null>(null);
  const [codePeekLoading, setCodePeekLoading] = useState(false);
  const [codePeekError, setCodePeekError] = useState('');
  const [codePeekData, setCodePeekData] = useState<ArchitectureCodePeekPayload | null>(null);

  // Direction 10: Frameless `/` Instant Search
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchActiveIdx, setSearchActiveIdx] = useState(0);

  // Direction 4: Active Multi-Hop Replay Tick & Timeline Hover Preview
  const [activeReplayTickId, setActiveReplayTickId] = useState<string | null>(null);
  const [hoveredTickHops, setHoveredTickHops] = useState<string[] | null>(null);

  // Baseline & Before/After Diff Compare (surfaces ONLY when diff.hasChanges is true)
  const [baseline, setBaseline] = useState<ArchitectureBaselineSnapshot | null>(() => readArchitectureBaseline());
  const [diffCompareActive, setDiffCompareActive] = useState(false);

  // Direct Right-Click Canvas Pin Annotations & Floating Popover Anchor (ZERO dark backdrop / blur!)
  const [pins, setPins] = useState<ArchitecturePin[]>(() => readArchitecturePins());
  const [pinDraftTarget, setPinDraftTarget] = useState<PinTargetDraft | null>(null);
  const [pinDraftText, setPinDraftText] = useState('');
  const [activePinId, setActivePinId] = useState<string | null>(null);
  const [popoverAnchor, setPopoverAnchor] = useState<{ x: number; y: number } | null>(null);

  // Real-Only Business SSE State
  const [, setSseState] = useState<SseState>('connecting');
  const [liveEvents, setLiveEvents] = useState<ArchitectureRecentEvent[]>([]);
  const [liveNodeHits, setLiveNodeHits] = useState<Record<string, LiveNodeHit>>({});
  const [signalWakeCount, setSignalWakeCount] = useState(0);
  const [svgPulseTick, setSvgPulseTick] = useState(0);
  const [activeJourneyNotice, setActiveJourneyNotice] = useState<ActiveJourneyNotice | null>(null);

  const [questionText, setQuestionText] = useState('');
  const [showAllRoutes, setShowAllRoutes] = useState(false);

  const stageWrapRef = useRef<HTMLDivElement | null>(null);
  const floatingOverlayRef = useRef<HTMLElement | null>(null);
  const historyPopoverRef = useRef<HTMLElement | null>(null);
  const searchBoxRef = useRef<HTMLElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const boardInnerRef = useRef<HTMLDivElement | null>(null);
  const wingMoreRef = useRef<HTMLDivElement | null>(null);
  const nodeRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const liveSignalsRef = useRef<LiveSignalParticle[]>([]);
  const arrivalRipplesRef = useRef<ArrivalRipple[]>([]);
  const journeyTimerRef = useRef<number | null>(null);
  const replayTimersRef = useRef<number[]>([]);
  const codePeekAbortRef = useRef<AbortController | null>(null);
  const pendingCodePeekRef = useRef<{ path: string; nodeId: string } | null>(null);
  const drillCacheRef = useRef<Map<string, { data: ArchitectureTopologyPayload; atMs: number }>>(new Map());
  const drillInFlightRef = useRef<Map<string, Promise<ArchitectureTopologyPayload>>>(new Map());
  const drillReqSeqRef = useRef(0);
  const drillPrefetchTimerRef = useRef<number | null>(null);

  const [boardSize, setBoardSize] = useState<{ width: number; height: number }>({ width: 960, height: 540 });
  const [anchors, setAnchors] = useState<Record<string, NodeAnchorBox>>({});

  const mountedRef = useRef(true);
  const loadedOnceRef = useRef(Boolean(initialTopology));

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (journeyTimerRef.current !== null) {
        window.clearTimeout(journeyTimerRef.current);
      }
      if (drillPrefetchTimerRef.current !== null) {
        window.clearTimeout(drillPrefetchTimerRef.current);
      }
      for (const timerId of replayTimersRef.current) {
        window.clearTimeout(timerId);
      }
      replayTimersRef.current = [];
      codePeekAbortRef.current?.abort();
    };
  }, []);

  // Reset 3D camera dirty state & gate hover when switching module or 2D/3D view
  useEffect(() => {
    setDirty3D(false);
    setHoveredGateInfo(null);
  }, [drillModuleId, viewMode]);

  // Reset inline code peek & question text whenever inspected sheet node changes (preserving history->code-peek handoff)
  const activeSheetTargetId = peekRootNodeId || (drillModuleId && drillTopology ? selectedNodeId : null);
  useEffect(() => {
    const pending = pendingCodePeekRef.current;
    if (pending && pending.nodeId === activeSheetTargetId) {
      pendingCodePeekRef.current = null;
      setQuestionText('');
      setShowAllRoutes(false);
      return;
    }
    codePeekAbortRef.current?.abort();
    setPeekFilePath(null);
    setCodePeekData(null);
    setCodePeekError('');
    setCodePeekLoading(false);
    setQuestionText('');
    setShowAllRoutes(false);
  }, [activeSheetTargetId]);

  // Auto-focus instant search input on open
  useEffect(() => {
    if (!searchOpen) return;
    const raf = window.requestAnimationFrame(() => {
      searchInputRef.current?.focus();
    });
    return () => window.cancelAnimationFrame(raf);
  }, [searchOpen]);

  // Fetch Git commit history when `历史` popover opens
  useEffect(() => {
    if (!historyOpen) return;
    const controller = new AbortController();
    setHistoryLoading(true);
    setHistoryError('');
    void fetchArchitectureHistory(6, controller.signal)
      .then((commits) => {
        if (controller.signal.aborted || !mountedRef.current) return;
        setHistoryCommits(commits);
      })
      .catch((err) => {
        if (controller.signal.aborted || !mountedRef.current) return;
        setHistoryError(err instanceof Error ? err.message : '架构演进历史暂不可用');
      })
      .finally(() => {
        if (!controller.signal.aborted && mountedRef.current) {
          setHistoryLoading(false);
        }
      });
    return () => controller.abort();
  }, [historyOpen]);

  const computeStageAnchor = useCallback((clientX: number, clientY: number, popW = 296, popH = 220) => {
    const stage = stageWrapRef.current;
    if (!stage) return null;
    const rect = stage.getBoundingClientRect();
    const rawX = clientX - rect.left + 12;
    const rawY = clientY - rect.top + 10;
    const x = Math.max(12, Math.min(rect.width - popW - 12, rawX));
    const y = Math.max(38, Math.min(rect.height - popH - 20, rawY));
    return { x, y };
  }, []);

  // Dismiss any open floating popover/sheet/menu on outside click
  const hasFloatingOverlay = Boolean(
    pinDraftTarget || activePinId || selectedGateId || peekRootNodeId || (selectedNodeId && drillModuleId),
  );
  useEffect(() => {
    if (!wingMoreOpen && !hasFloatingOverlay && !historyOpen && !searchOpen) return;
    const onPointerDown = (ev: PointerEvent) => {
      const target = ev.target as HTMLElement | null;
      if (wingMoreOpen && wingMoreRef.current && !wingMoreRef.current.contains(target)) {
        setWingMoreOpen(false);
      }
      if (
        historyOpen &&
        historyPopoverRef.current &&
        !historyPopoverRef.current.contains(target) &&
        !target?.closest('.rwb-arch-history-trigger')
      ) {
        setHistoryOpen(false);
        setHoveredCommitSha(null);
      }
      if (searchOpen && searchBoxRef.current && !searchBoxRef.current.contains(target)) {
        setSearchOpen(false);
      }
      if (
        hasFloatingOverlay &&
        floatingOverlayRef.current &&
        !floatingOverlayRef.current.contains(target) &&
        !target?.closest(
          '.rwb-arch-valve, .rwb-arch-svg-pin, .rwb-arch-pin-flag, .rwb-arch-pod, .rwb-arch-pod-info-btn, .rwb-arch-hud-crumb-btn',
        )
      ) {
        setPinDraftTarget(null);
        setActivePinId(null);
        setSelectedGateId(null);
        setSelectedNodeId(null);
        setPeekRootNodeId(null);
        setPopoverAnchor(null);
      }
    };
    window.addEventListener('pointerdown', onPointerDown);
    return () => {
      window.removeEventListener('pointerdown', onPointerDown);
    };
  }, [wingMoreOpen, hasFloatingOverlay, historyOpen, searchOpen]);

  const loadTopology = useCallback(async (signal?: AbortSignal) => {
    if (!loadedOnceRef.current) setLoading(true);
    else setRefreshing(true);
    setError('');
    try {
      const next = await fetchArchitectureTopology(signal);
      if (signal?.aborted || !mountedRef.current) return;
      loadedOnceRef.current = true;
      setTopology(next);
      setLiveEvents((prev) => (prev.length > 0 ? prev : (next.recent_events || []).filter(isBusinessLiveEvent)));
      setBaseline((prev) => prev ?? saveArchitectureBaseline(next));
    } catch (err) {
      if (signal?.aborted || !mountedRef.current) return;
      setError(err instanceof Error ? err.message : '无法加载架构拓扑，请稍后重试。');
    } finally {
      if (!signal?.aborted && mountedRef.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, []);

  useEffect(() => {
    if (initialTopology) return;
    const controller = new AbortController();
    void loadTopology(controller.signal);
    return () => controller.abort();
  }, [initialTopology, loadTopology]);

  // Unified 2-level navigation: Direct 19 Real Modules ('full') -> Module Internal Architecture ('internal')
  const zoomLevel: ArchitectureZoomLevel = drillModuleId && drillTopology ? 'internal' : 'full';
  const isAtRootView = zoomLevel === 'full';

  const activeTopology = useMemo(() => {
    if (zoomLevel === 'internal' && drillTopology) return drillTopology;
    return topology;
  }, [zoomLevel, drillTopology, topology]);

  const activeTopologyRef = useRef<ArchitectureTopologyPayload | null>(activeTopology);
  useEffect(() => {
    activeTopologyRef.current = activeTopology;
  }, [activeTopology]);

  // Subscribe to live backend SSE stream — STRICTLY gated by isBusinessLiveEvent (Direction 6: ZERO passive poll noise!)
  useEffect(() => {
    if (initialTopology || !isLiveHttpRuntime() || typeof EventSource === 'undefined') {
      setSseState('offline');
      return;
    }
    setSseState('connecting');
    const es = new EventSource(architectureFlowStreamUrl());

    const ingestPulse = (ev: ArchitectureRecentEvent, emitVisual: boolean) => {
      if (!isBusinessLiveEvent(ev)) return;
      setLiveEvents((prev) => {
        const deduped = prev.filter((item) => item.id !== ev.id);
        return [ev, ...deduped].slice(0, 24);
      });
      if (!emitVisual) return;

      const curTopo = activeTopologyRef.current;
      const journey = describeLiveOperation(ev, curTopo);
      const nowMs = Date.now();
      setLiveNodeHits((prev) => {
        const prior = prev[ev.node_id];
        return {
          ...prev,
          [ev.node_id]: {
            atMs: nowMs,
            durationMs: typeof ev.duration_ms === 'number' ? ev.duration_ms : null,
            statusCode: typeof ev.status_code === 'number' ? ev.status_code : null,
            path: ev.path || ev.title,
            label: journey.label,
            failed: journey.failed,
            count: (prior?.count || 0) + 1,
          },
        };
      });

      setActiveJourneyNotice({
        label: journey.label,
        routeSummary: journey.routeSummary,
        durationMs: typeof ev.duration_ms === 'number' ? ev.duration_ms : null,
        failed: journey.failed,
        tone: journey.tone,
      });
      if (journeyTimerRef.current !== null) {
        window.clearTimeout(journeyTimerRef.current);
      }
      journeyTimerRef.current = window.setTimeout(() => {
        if (mountedRef.current) setActiveJourneyNotice(null);
      }, 4500);

      const hops = resolveLiveEventHops(ev, curTopo);
      if (hops.length >= 2) {
        const srcResolved = hops[0];
        const dstResolved = hops[1];
        const restHops = hops.slice(2);
        const isLastHop = restHops.length === 0;
        const capsuleText = journey.failed
          ? `${journey.label} · 失败`
          : typeof ev.duration_ms === 'number'
            ? `${journey.label} · ${formatDurationCompact(ev.duration_ms)}`
            : journey.label;
        liveSignalsRef.current = [
          ...liveSignalsRef.current.slice(-18),
          {
            id: ev.id,
            sourceId: srcResolved,
            targetId: dstResolved,
            t: 0,
            tone: journey.tone,
            label: capsuleText,
            failed: journey.failed && isLastHop,
            finalFailed: journey.failed,
            haltedAtMs: null,
            arrived: false,
            relayed: false,
            remainingHops: restHops,
          },
        ];
        setSignalWakeCount((n) => n + 1);
      }
    };

    es.onopen = () => {
      if (mountedRef.current) setSseState('connected');
    };
    es.onerror = () => {
      if (mountedRef.current) setSseState('offline');
    };
    es.addEventListener('snapshot', (message) => {
      if (!mountedRef.current) return;
      setSseState('connected');
      try {
        const parsed = JSON.parse((message as MessageEvent).data) as { items?: ArchitectureRecentEvent[] };
        if (Array.isArray(parsed.items) && parsed.items.length > 0) {
          const businessItems = parsed.items.filter(isBusinessLiveEvent);
          if (businessItems.length > 0) {
            setLiveEvents((prev) => {
              const seen = new Set(businessItems.map((i) => i.id));
              return [...businessItems, ...prev.filter((i) => !seen.has(i.id))].slice(0, 24);
            });
          }
        }
      } catch {
        // ignore malformed snapshot
      }
    });
    es.addEventListener('pulse', (message) => {
      if (!mountedRef.current) return;
      setSseState('connected');
      try {
        const ev = JSON.parse((message as MessageEvent).data) as ArchitectureRecentEvent;
        if (ev && ev.node_id) ingestPulse(ev, true);
      } catch {
        // ignore malformed pulse
      }
    });

    return () => {
      es.close();
    };
  }, [initialTopology]);

  const fetchModuleTopologyDeduped = useCallback(
    (moduleId: string, forceRefresh = false): Promise<ArchitectureTopologyPayload> => {
      if (!forceRefresh) {
        const cached = drillCacheRef.current.get(moduleId);
        if (cached && Date.now() - cached.atMs < DRILL_CACHE_TTL_MS) {
          return Promise.resolve(cached.data);
        }
        const existing = drillInFlightRef.current.get(moduleId);
        if (existing) return existing;
      }
      const promise = fetchModuleInternalTopology(moduleId)
        .then((payload) => {
          drillCacheRef.current.set(moduleId, { data: payload, atMs: Date.now() });
          return payload;
        })
        .finally(() => {
          if (drillInFlightRef.current.get(moduleId) === promise) {
            drillInFlightRef.current.delete(moduleId);
          }
        });
      drillInFlightRef.current.set(moduleId, promise);
      return promise;
    },
    [],
  );

  // Silent 120ms hover prefetch on root view (works for both 2D and 3D hoveredNodeId!)
  useEffect(() => {
    if (drillPrefetchTimerRef.current !== null) {
      window.clearTimeout(drillPrefetchTimerRef.current);
      drillPrefetchTimerRef.current = null;
    }
    if (!hoveredNodeId || zoomLevel === 'internal') return;
    const cached = drillCacheRef.current.get(hoveredNodeId);
    if (cached && Date.now() - cached.atMs < DRILL_CACHE_TTL_MS) return;
    if (drillInFlightRef.current.has(hoveredNodeId)) return;

    const targetId = hoveredNodeId;
    drillPrefetchTimerRef.current = window.setTimeout(() => {
      drillPrefetchTimerRef.current = null;
      if (!mountedRef.current) return;
      void fetchModuleTopologyDeduped(targetId).catch(() => {
        // Ignore speculative prefetch errors
      });
    }, DRILL_PREFETCH_DELAY_MS);

    return () => {
      if (drillPrefetchTimerRef.current !== null) {
        window.clearTimeout(drillPrefetchTimerRef.current);
        drillPrefetchTimerRef.current = null;
      }
    };
  }, [hoveredNodeId, zoomLevel, fetchModuleTopologyDeduped]);

  const openModuleDrilldown = useCallback(
    async (moduleId: string, options?: { forceRefresh?: boolean }) => {
      const reqSeq = ++drillReqSeqRef.current;
      const forceRefresh = Boolean(options?.forceRefresh);
      setSelectedNodeId(null);
      setPeekRootNodeId(null);
      setSelectedEdgeId(null);
      setSelectedGateId(null);
      setHoveredNodeId(null);
      setLinkedHoverNodeId(null);
      setTraceAnchorNodeId(null);
      setBlastSourceNodeId(null);
      setPanZoom({ x: 0, y: 0, scale: 1 });

      const cached = !forceRefresh ? drillCacheRef.current.get(moduleId) : undefined;
      const cacheAge = cached ? Date.now() - cached.atMs : Infinity;
      if (cached && cacheAge < DRILL_CACHE_TTL_MS) {
        setZoomTransition('in');
        setDrillModuleId(moduleId);
        setDrillTopology(cached.data);
        setDrillLoading(false);
        setDrillingNodeId(null);
        // Background silent refresh if entry is >10s old
        if (cacheAge > 10_000) {
          void fetchModuleTopologyDeduped(moduleId, true)
            .then((fresh) => {
              if (!mountedRef.current || drillReqSeqRef.current !== reqSeq) return;
              setDrillTopology(fresh);
            })
            .catch(() => {
              // Keep cached view silently
            });
        }
        return;
      }

      setDrillLoading(true);
      setDrillingNodeId(moduleId);
      try {
        const next = await fetchModuleTopologyDeduped(moduleId, forceRefresh);
        if (!mountedRef.current || drillReqSeqRef.current !== reqSeq) return;
        setZoomTransition('in');
        setDrillModuleId(moduleId);
        setDrillTopology(next);
      } catch (err) {
        if (!mountedRef.current || drillReqSeqRef.current !== reqSeq) return;
        notifyToast(err instanceof Error ? err.message : '无法加载模块内部架构', { tone: 'warning' });
      } finally {
        if (mountedRef.current && drillReqSeqRef.current === reqSeq) {
          setDrillLoading(false);
          setDrillingNodeId(null);
        }
      }
    },
    [fetchModuleTopologyDeduped],
  );

  const exitToRoot = useCallback(() => {
    drillReqSeqRef.current += 1;
    setZoomTransition('out');
    setDrillModuleId(null);
    setDrillTopology(null);
    setDrillLoading(false);
    setDrillingNodeId(null);
    setSelectedNodeId(null);
    setPeekRootNodeId(null);
    setSelectedEdgeId(null);
    setSelectedGateId(null);
    setHoveredNodeId(null);
    setLinkedHoverNodeId(null);
    setTraceAnchorNodeId(null);
    setBlastSourceNodeId(null);
    setPanZoom({ x: 0, y: 0, scale: 1 });
  }, []);

  // Direction 10: Global Keyboard Navigation (`/`, `⌘K`/`Ctrl+K`, `2`, `3`, `[`, step-by-step `Esc`)
  useEffect(() => {
    const onGlobalKeyDown = (ev: KeyboardEvent) => {
      if (ev.isComposing) return;
      const inEditable = isEditableKeyboardTarget(ev.target);

      if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === 'k') {
        if (!inEditable || searchOpen) {
          ev.preventDefault();
          ev.stopPropagation();
          setSearchOpen((prev) => {
            const next = !prev;
            if (next) {
              setSearchQuery('');
              setSearchActiveIdx(0);
            }
            return next;
          });
        }
        return;
      }

      if (ev.key === 'Escape') {
        if (searchOpen) {
          ev.preventDefault();
          ev.stopPropagation();
          setSearchOpen(false);
        } else if (historyOpen) {
          ev.preventDefault();
          setHistoryOpen(false);
          setHoveredCommitSha(null);
        } else if (pinDraftTarget) {
          ev.preventDefault();
          setPinDraftTarget(null);
          setPopoverAnchor(null);
        } else if (activePinId) {
          ev.preventDefault();
          setActivePinId(null);
          setPopoverAnchor(null);
        } else if (selectedGateId) {
          ev.preventDefault();
          setSelectedGateId(null);
          setPopoverAnchor(null);
        } else if (peekRootNodeId) {
          ev.preventDefault();
          setPeekRootNodeId(null);
        } else if (selectedNodeId) {
          ev.preventDefault();
          setSelectedNodeId(null);
        } else if (wingMoreOpen) {
          ev.preventDefault();
          setWingMoreOpen(false);
        } else if (blastSourceNodeId) {
          ev.preventDefault();
          setBlastSourceNodeId(null);
        } else if (traceAnchorNodeId) {
          ev.preventDefault();
          setTraceAnchorNodeId(null);
        } else if (selectedCommitSha) {
          ev.preventDefault();
          setSelectedCommitSha(null);
          setHoveredCommitSha(null);
        } else if (selectedEdgeId) {
          ev.preventDefault();
          setSelectedEdgeId(null);
        } else if (zoomLevel === 'internal') {
          ev.preventDefault();
          exitToRoot();
        }
        return;
      }

      if (inEditable || ev.metaKey || ev.ctrlKey || ev.altKey) return;

      if (ev.key === '/') {
        ev.preventDefault();
        ev.stopPropagation();
        setSearchOpen(true);
        setSearchQuery('');
        setSearchActiveIdx(0);
      } else if (ev.key === '2') {
        ev.preventDefault();
        setViewMode('2d');
      } else if (ev.key === '3') {
        ev.preventDefault();
        setViewMode('3d');
      } else if (ev.key === '[') {
        ev.preventDefault();
        setWingOpen((prev) => !prev);
      }
    };

    window.addEventListener('keydown', onGlobalKeyDown, true);
    return () => window.removeEventListener('keydown', onGlobalKeyDown, true);
  }, [
    searchOpen,
    historyOpen,
    pinDraftTarget,
    activePinId,
    selectedGateId,
    peekRootNodeId,
    selectedNodeId,
    wingMoreOpen,
    blastSourceNodeId,
    traceAnchorNodeId,
    selectedCommitSha,
    selectedEdgeId,
    zoomLevel,
    exitToRoot,
  ]);

  // Unified 8-Dimension Live Brief (Direction 6 + 7)
  const liveBrief = useMemo(() => normalizeLiveBrief(topology, liveEvents), [topology, liveEvents]);

  // Direction 8: Persisted Non-Core Issue Mute filtering
  const mutedIssueIdSet = useMemo(() => new Set(mutedIssueIds), [mutedIssueIds]);
  const visibleIssues = useMemo(
    () => liveBrief.issues.filter((item) => !mutedIssueIdSet.has(item.id)),
    [liveBrief.issues, mutedIssueIdSet],
  );
  const visibleIssueCount = visibleIssues.length;
  const mutedIssueActiveCount = Math.max(liveBrief.issues.length - visibleIssues.length, mutedIssueIds.length);

  // Direction 9: End-to-End Trace Spotlight
  const activeTrace = useMemo(() => {
    if (!traceAnchorNodeId || !activeTopology) return null;
    if (!activeTopology.nodes.some((n) => n.id === traceAnchorNodeId)) return null;
    return computeTraceLineage(traceAnchorNodeId, activeTopology);
  }, [traceAnchorNodeId, activeTopology]);

  // Direction 5: Downstream Blast Radius Radar (`波及`)
  const activeBlastRadius = useMemo<BlastRadiusResult | null>(() => {
    if (!blastSourceNodeId || !activeTopology) return null;
    if (!activeTopology.nodes.some((n) => n.id === blastSourceNodeId)) return null;
    return computeBlastRadius(blastSourceNodeId, activeTopology, liveBrief);
  }, [blastSourceNodeId, activeTopology, liveBrief]);

  // Direction 6: Active Git Commit Highlight Set
  const activeCommitHighlightIds = useMemo<Set<string> | null>(() => {
    const sha = hoveredCommitSha || selectedCommitSha;
    if (!sha) return null;
    const commit = historyCommits.find((c) => c.sha === sha);
    if (!commit || commit.touched_nodes.length === 0) return null;
    return new Set(commit.touched_nodes);
  }, [hoveredCommitSha, selectedCommitSha, historyCommits]);

  // Direction 10: Instant Search Hits
  const searchHits = useMemo<ArchitectureSearchHit[]>(
    () => searchArchitectureEntities(searchQuery, activeTopology, liveBrief),
    [searchQuery, activeTopology, liveBrief],
  );

  useEffect(() => {
    setSearchActiveIdx((prev) => {
      if (searchHits.length === 0) return 0;
      return Math.max(0, Math.min(prev, searchHits.length - 1));
    });
  }, [searchHits.length]);

  // Architecture Diff + Before/After Summary + Removed Ghost Nodes
  const diff = useMemo(
    () => (zoomLevel === 'internal' ? computeArchitectureDiff(null, null) : computeArchitectureDiff(topology, baseline)),
    [zoomLevel, topology, baseline],
  );

  const diffSummaryItems = useMemo(
    () => (zoomLevel === 'internal' ? [] : buildArchitectureDiffSummary(topology, baseline, diff)),
    [zoomLevel, topology, baseline, diff],
  );

  const removedBaselineNodes = useMemo(
    () => (diffCompareActive && isAtRootView ? buildRemovedBaselineNodes(activeTopology, baseline, diff) : []),
    [diffCompareActive, isAtRootView, activeTopology, baseline, diff],
  );

  const removedNodeIdSet = useMemo(() => new Set(removedBaselineNodes.map((n) => n.id)), [removedBaselineNodes]);
  const displayAddedNodeIds = diff.addedNodeIds;
  const displayChangedNodeIds = diff.changedNodeIds;
  const displayAddedEdgeIds = diff.addedEdgeIds;

  const fullNodeMap = useMemo(() => {
    const map = new Map<string, ArchitectureNode>();
    for (const n of topology?.nodes || []) map.set(n.id, n);
    return map;
  }, [topology]);

  const fullNodeNameMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const [id, n] of fullNodeMap) map.set(id, n.short_title || n.title || id);
    return map;
  }, [fullNodeMap]);

  const nodeMap = useMemo(() => {
    const map = new Map<string, ArchitectureNode>();
    for (const n of activeTopology?.nodes || []) map.set(n.id, n);
    return map;
  }, [activeTopology]);

  const nodesByStage = useMemo(() => {
    const grouped: Record<string, ArchitectureNode[]> = {};
    if (!activeTopology) return grouped;
    for (const stage of activeTopology.stages) grouped[stage.id] = [];
    for (const node of activeTopology.nodes) {
      if (!grouped[node.stage]) grouped[node.stage] = [];
      grouped[node.stage].push(node);
    }
    if (diffCompareActive && removedBaselineNodes.length > 0) {
      for (const ghost of removedBaselineNodes) {
        if (!grouped[ghost.stage]) grouped[ghost.stage] = [];
        grouped[ghost.stage].push(ghost);
      }
    }
    return grouped;
  }, [activeTopology, diffCompareActive, removedBaselineNodes]);

  const focusNodeId = hoveredNodeId || selectedNodeId;

  const activeSignalPairs = useMemo(() => {
    const pairs = new Set<string>();
    for (const sig of liveSignalsRef.current) {
      pairs.add(`${sig.sourceId}__${sig.targetId}`);
      pairs.add(`${sig.targetId}__${sig.sourceId}`);
    }
    return pairs;
  }, [signalWakeCount, svgPulseTick]);

  // Strict Adjacent-Layer Backbone on 19-module root view; automatically reveal AST code_import on hover/select or inside internal view!
  const visibleEdges = useMemo(() => {
    if (!activeTopology) return [];
    const hasMainflow = activeTopology.edges.some((e) => e.kind === 'dataflow' || e.kind === 'rsi_feedback');
    const stageOrder = new Map(activeTopology.stages.map((s, idx) => [s.id, idx]));
    const nodeStageIdx = new Map(activeTopology.nodes.map((n) => [n.id, stageOrder.get(n.stage) ?? 0]));

    return activeTopology.edges.filter((edge) => {
      if (activeTrace && activeTrace.edgeIds.has(edge.id)) return true;
      if (activeBlastRadius && activeBlastRadius.edgeIds.has(edge.id)) return true;
      if (edge.kind === 'rsi_feedback') return true;
      if (edge.kind === 'dataflow') {
        if (!isAtRootView) return true;
        const srcIdx = nodeStageIdx.get(edge.source) ?? 0;
        const dstIdx = nodeStageIdx.get(edge.target) ?? 0;
        if (Math.abs(srcIdx - dstIdx) <= 1) return true;
        if (focusNodeId && (edge.source === focusNodeId || edge.target === focusNodeId)) return true;
        if (selectedEdgeId === edge.id) return true;
        if (activeSignalPairs.has(`${edge.source}__${edge.target}`)) return true;
        return false;
      }
      if (edge.kind === 'code_import') {
        if (!hasMainflow) return true;
        if (zoomLevel === 'internal') return true;
        if (focusNodeId && (edge.source === focusNodeId || edge.target === focusNodeId)) return true;
      }
      return false;
    });
  }, [
    activeTopology,
    activeTrace,
    activeBlastRadius,
    isAtRootView,
    zoomLevel,
    focusNodeId,
    selectedEdgeId,
    activeSignalPairs,
  ]);

  // Port-Integrated Valves strictly on visible conduits (top 4 on root view)
  const pipeGates = useMemo<ArchitecturePipeGate[]>(() => {
    if (!activeTopology) return [];
    const all = extractPipelineGates(activeTopology, visibleEdges);
    if (isAtRootView) return all.slice(0, 4);
    return all;
  }, [activeTopology, visibleEdges, isAtRootView]);

  const selectedGate = useMemo(
    () => (selectedGateId ? pipeGates.find((g) => g.id === selectedGateId) || null : null),
    [selectedGateId, pipeGates],
  );

  const hoveredGate = useMemo(
    () => (hoveredGateInfo ? pipeGates.find((g) => g.id === hoveredGateInfo.gateId) || null : null),
    [hoveredGateInfo, pipeGates],
  );

  // Figma-Style Canvas Pin Annotations
  const unresolvedPins = useMemo(() => pins.filter((p) => !p.resolved), [pins]);

  const indexedVisiblePins = useMemo(() => {
    const visibleNodeIds = new Set((activeTopology?.nodes || []).map((n) => n.id));
    const visibleEdgeIds = new Set(visibleEdges.map((e) => e.id));
    const visibleGateIds = new Set(pipeGates.map((g) => g.id));
    const list: { pin: ArchitecturePin; num: number }[] = [];
    unresolvedPins.forEach((pin, idx) => {
      const matchScope =
        pin.scope === zoomLevel && (zoomLevel !== 'internal' || pin.parentModuleId === drillModuleId);
      const matchTarget =
        (pin.targetType === 'node' && visibleNodeIds.has(pin.targetId)) ||
        (pin.targetType === 'edge' && visibleEdgeIds.has(pin.targetId)) ||
        (pin.targetType === 'gate' && visibleGateIds.has(pin.targetId));
      if (matchScope || matchTarget) {
        list.push({ pin, num: idx + 1 });
      }
    });
    return list;
  }, [unresolvedPins, activeTopology, visibleEdges, pipeGates, zoomLevel, drillModuleId]);

  const activePin = useMemo(
    () => (activePinId ? pins.find((p) => p.id === activePinId) || null : null),
    [activePinId, pins],
  );

  const openPinComposer = useCallback(
    (target: PinTargetDraft, clientPos?: { x: number; y: number }) => {
      setPinDraftTarget(target);
      setPinDraftText('');
      setSelectedNodeId(null);
      setPeekRootNodeId(null);
      setSelectedGateId(null);
      setActivePinId(null);
      setPopoverAnchor(clientPos ? computeStageAnchor(clientPos.x, clientPos.y, 296, 224) : null);
    },
    [computeStageAnchor],
  );

  const handleSaveNewPin = useCallback(() => {
    if (!pinDraftTarget) return;
    const text = pinDraftText.trim();
    if (!text) {
      notifyToast('请先输入你的疑问或整改要求', { tone: 'warning' });
      return;
    }
    const created: ArchitecturePin = {
      id: `pin-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      targetType: pinDraftTarget.targetType,
      targetId: pinDraftTarget.targetId,
      targetTitle: pinDraftTarget.targetTitle,
      scope: zoomLevel,
      parentModuleId: zoomLevel === 'internal' ? drillModuleId : null,
      question: text,
      createdAt: new Date().toISOString(),
      resolved: false,
    };
    setPins((prev) => {
      const next = [...prev, created];
      saveArchitecturePins(next);
      return next;
    });
    setPinDraftTarget(null);
    setPinDraftText('');
    setActivePinId(created.id);
    notifyToast('已在架构画布插下整改图钉', { tone: 'success' });
  }, [pinDraftTarget, pinDraftText, zoomLevel, drillModuleId]);

  const handleTogglePinResolved = useCallback((pinId: string) => {
    setPins((prev) => {
      const next = prev.map((p) => (p.id === pinId ? { ...p, resolved: !p.resolved } : p));
      saveArchitecturePins(next);
      return next;
    });
    setActivePinId(null);
    notifyToast('已更新图钉处理状态', { tone: 'success' });
  }, []);

  const handleDeletePin = useCallback((pinId: string) => {
    setPins((prev) => {
      const next = prev.filter((p) => p.id !== pinId);
      saveArchitecturePins(next);
      return next;
    });
    setActivePinId(null);
    notifyToast('已移除该架构图钉', { tone: 'info' });
  }, []);

  // Measure DOM anchors in transform-invariant local board coordinates (offsetLeft/offsetTop!)
  const recomputeAnchors = useCallback(() => {
    const board = boardInnerRef.current;
    if (!board || !activeTopology) return;
    const stageOrder = new Map(activeTopology.stages.map((s, idx) => [s.id, idx]));
    const nextAnchors: Record<string, NodeAnchorBox> = {};
    for (const node of activeTopology.nodes) {
      const el = nodeRefs.current[node.id];
      if (!el) continue;
      const box = measureLocalBox(el, board);
      nextAnchors[node.id] = {
        left: box.left,
        top: box.top,
        right: box.left + box.width,
        bottom: box.top + box.height,
        cx: box.left + box.width / 2,
        cy: box.top + box.height / 2,
        width: box.width,
        height: box.height,
        stageIndex: stageOrder.get(node.stage) ?? 0,
      };
    }
    setBoardSize({ width: Math.max(board.offsetWidth, 680), height: Math.max(board.offsetHeight, 420) });
    setAnchors(nextAnchors);
  }, [activeTopology]);

  useEffect(() => {
    const raf = window.requestAnimationFrame(() => recomputeAnchors());
    const board = boardInnerRef.current;
    if (!board || typeof ResizeObserver === 'undefined') {
      return () => window.cancelAnimationFrame(raf);
    }
    const ro = new ResizeObserver(() => recomputeAnchors());
    ro.observe(board);
    return () => {
      window.cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, [recomputeAnchors, viewMode, zoomLevel, drillModuleId, wingOpen, diffCompareActive]);

  // Orthogonal Rounded-Corner Conduits with ONE unified right-side RSI collector bus
  const conduits = useMemo<ComputedConduit[]>(() => {
    if (!activeTopology || visibleEdges.length === 0) return [];

    const stageMinTop = new Map<number, number>();
    const stageMaxBottom = new Map<number, number>();
    let maxRight = 0;
    for (const box of Object.values(anchors)) {
      maxRight = Math.max(maxRight, box.right);
      const prevTop = stageMinTop.get(box.stageIndex);
      if (prevTop === undefined || box.top < prevTop) stageMinTop.set(box.stageIndex, box.top);
      const prevBot = stageMaxBottom.get(box.stageIndex);
      if (prevBot === undefined || box.bottom > prevBot) stageMaxBottom.set(box.stageIndex, box.bottom);
    }

    const outPorts = new Map<string, ArchitectureEdge[]>();
    const inPorts = new Map<string, ArchitectureEdge[]>();
    const corridorGroups = new Map<number, ArchitectureEdge[]>();
    const rsiExteriorEdges: ArchitectureEdge[] = [];
    const sameStageEdges: ArchitectureEdge[] = [];

    const isExteriorRsiEdge = (edge: ArchitectureEdge, src: NodeAnchorBox, dst: NodeAnchorBox) =>
      edge.kind === 'rsi_feedback' && (src.stageIndex < dst.stageIndex || Math.abs(src.stageIndex - dst.stageIndex) >= 2);

    for (const edge of visibleEdges) {
      const src = anchors[edge.source];
      const dst = anchors[edge.target];
      if (!src || !dst) continue;
      if (isExteriorRsiEdge(edge, src, dst)) {
        rsiExteriorEdges.push(edge);
        continue;
      }
      if (src.stageIndex === dst.stageIndex) {
        sameStageEdges.push(edge);
        continue;
      }
      const goingUp = src.stageIndex > dst.stageIndex;
      const outKey = `${edge.source}:${goingUp ? 'top' : 'bot'}`;
      const inKey = `${edge.target}:${goingUp ? 'bot' : 'top'}`;
      const outList = outPorts.get(outKey) || [];
      outList.push(edge);
      outPorts.set(outKey, outList);

      const inList = inPorts.get(inKey) || [];
      inList.push(edge);
      inPorts.set(inKey, inList);

      const upperStageIdx = goingUp ? dst.stageIndex : src.stageIndex;
      const corList = corridorGroups.get(upperStageIdx) || [];
      corList.push(edge);
      corridorGroups.set(upperStageIdx, corList);
    }

    for (const [key, list] of outPorts) {
      list.sort((a, b) => (anchors[a.target]?.cx ?? 0) - (anchors[b.target]?.cx ?? 0));
      outPorts.set(key, list);
    }
    for (const [key, list] of inPorts) {
      list.sort((a, b) => (anchors[a.source]?.cx ?? 0) - (anchors[b.source]?.cx ?? 0));
      inPorts.set(key, list);
    }
    for (const [corIdx, list] of corridorGroups) {
      list.sort((a, b) => {
        const ax = ((anchors[a.source]?.cx ?? 0) + (anchors[a.target]?.cx ?? 0)) / 2;
        const bx = ((anchors[b.source]?.cx ?? 0) + (anchors[b.target]?.cx ?? 0)) / 2;
        return ax - bx;
      });
      corridorGroups.set(corIdx, list);
    }

    // Item 2: Single centered port per node (ZERO 3-4 cramped parallel vertical stubs!)
    const computePortX = (box: NodeAnchorBox): number => box.cx;

    const hasSiblingToRight = (nodeId: string, box: NodeAnchorBox): boolean =>
      Object.entries(anchors).some(
        ([id, other]) => id !== nodeId && other.stageIndex === box.stageIndex && other.left >= box.right - 4,
      );

    const out: ComputedConduit[] = [];

    // 1. Tight unified right-hand RSI collector rail (generous right clearance so `RSI` label is never shaved!)
    const unifiedRsiBusX = Math.max(maxRight + 16, boardSize.width - 28);
    rsiExteriorEdges.forEach((edge, idx) => {
      const src = anchors[edge.source];
      const dst = anchors[edge.target];
      if (!src || !dst) return;
      const busX = unifiedRsiBusX;
      const y0 = src.cy;
      const y3 = dst.cy;
      const goingDown = src.stageIndex < dst.stageIndex;
      const srcBlockedRight = hasSiblingToRight(edge.source, src);
      const dstBlockedRight = hasSiblingToRight(edge.target, dst);

      if (Math.abs(src.stageIndex - dst.stageIndex) === 1 && srcBlockedRight && dstBlockedRight) {
        const upperStageIdx = Math.min(src.stageIndex, dst.stageIndex);
        const upperBot = stageMaxBottom.get(upperStageIdx) ?? Math.min(src.bottom, dst.bottom);
        const lowerTop = stageMinTop.get(upperStageIdx + 1) ?? upperBot + 48;
        const midY = (upperBot + lowerTop) / 2;
        const pts: PolyPoint[] = goingDown
          ? [
              { x: src.cx, y: src.bottom },
              { x: src.cx, y: midY },
              { x: dst.cx, y: midY },
              { x: dst.cx, y: dst.top - 4 },
            ]
          : [
              { x: src.cx, y: src.top },
              { x: src.cx, y: midY },
              { x: dst.cx, y: midY },
              { x: dst.cx, y: dst.bottom + 4 },
            ];
        const built = buildRoundedOrthoPath(pts, 10);
        out.push({ edge, ...built, isExteriorRsi: false });
        return;
      }

      const pts: PolyPoint[] = [];
      if (!srcBlockedRight) {
        pts.push({ x: src.right, y: y0 }, { x: busX, y: y0 });
      } else {
        const exitDown = goingDown || src.stageIndex === 0;
        const nextStageTop = stageMinTop.get(src.stageIndex + 1);
        const prevStageBot = stageMaxBottom.get(src.stageIndex - 1);
        const exitCorridorY = exitDown
          ? Math.min(
              nextStageTop !== undefined ? nextStageTop - 10 : Infinity,
              (stageMaxBottom.get(src.stageIndex) ?? src.bottom) + 22 + (idx % 2) * 6,
            )
          : Math.max(
              prevStageBot !== undefined ? prevStageBot + 10 : -Infinity,
              (stageMinTop.get(src.stageIndex) ?? src.top) - 22 - (idx % 2) * 6,
            );
        pts.push(
          { x: src.cx, y: exitDown ? src.bottom : src.top },
          { x: src.cx, y: exitCorridorY },
          { x: busX, y: exitCorridorY },
        );
      }

      if (!dstBlockedRight) {
        pts.push({ x: busX, y: y3 }, { x: dst.right + 4, y: y3 });
      } else {
        const enterFromTop = goingDown && dst.stageIndex > 0;
        const enterCorridorY = enterFromTop
          ? (stageMinTop.get(dst.stageIndex) ?? dst.top) - 12 - (idx % 2) * 6
          : (stageMaxBottom.get(dst.stageIndex) ?? dst.bottom) + 12 + (idx % 2) * 6;
        pts.push(
          { x: busX, y: enterCorridorY },
          { x: dst.cx, y: enterCorridorY },
          { x: dst.cx, y: enterFromTop ? dst.top - 4 : dst.bottom + 4 },
        );
      }

      const built = buildRoundedOrthoPath(pts, 11);
      out.push({ edge, ...built, isExteriorRsi: true });
    });

    // 2. Same-stage horizontal conduits
    sameStageEdges.forEach((edge, idx) => {
      const src = anchors[edge.source];
      const dst = anchors[edge.target];
      if (!src || !dst) return;
      const goRight = src.cx < dst.cx;
      const minX = Math.min(src.right, dst.right);
      const maxX = Math.max(src.left, dst.left);
      const blockedBetween = Object.entries(anchors).some(
        ([id, box]) =>
          id !== edge.source &&
          id !== edge.target &&
          box.stageIndex === src.stageIndex &&
          box.cx > minX &&
          box.cx < maxX,
      );
      let pts: PolyPoint[];
      if (!blockedBetween) {
        const x0 = goRight ? src.right : src.left;
        const x3 = goRight ? dst.left - 4 : dst.right + 4;
        const y = (src.cy + dst.cy) / 2;
        pts = [
          { x: x0, y },
          { x: x3, y },
        ];
      } else if (src.stageIndex === 0) {
        const botEdge = stageMaxBottom.get(src.stageIndex) ?? Math.max(src.bottom, dst.bottom);
        const hopY = botEdge + 10 + (idx % 3) * 6;
        pts = [
          { x: src.cx, y: src.bottom },
          { x: src.cx, y: hopY },
          { x: dst.cx, y: hopY },
          { x: dst.cx, y: dst.bottom + 4 },
        ];
      } else {
        const topEdge = stageMinTop.get(src.stageIndex) ?? Math.min(src.top, dst.top);
        const hopY = topEdge - 14 - (idx % 3) * 7;
        pts = [
          { x: src.cx, y: src.top },
          { x: src.cx, y: hopY },
          { x: dst.cx, y: hopY },
          { x: dst.cx, y: dst.top - 4 },
        ];
      }
      const built = buildRoundedOrthoPath(pts, 9);
      out.push({ edge, ...built, isExteriorRsi: false });
    });

    // 3. Direction 2: Bundled Architectural Collector Trunks (ONE shared data trunk per corridor, ONE offset control rail!)
    for (const [upperStageIdx, list] of corridorGroups) {
      const upperBot = stageMaxBottom.get(upperStageIdx) ?? 0;
      const lowerTop = stageMinTop.get(upperStageIdx + 1) ?? upperBot + 52;
      const corridorMidY = (upperBot + lowerTop) / 2;
      const controlRailY = Math.min(lowerTop - 13, corridorMidY + 10);
      const skipRailY = Math.max(upperBot + 13, corridorMidY - 10);

      list.forEach((edge) => {
        const src = anchors[edge.source];
        const dst = anchors[edge.target];
        if (!src || !dst) return;
        const goingUp = src.stageIndex > dst.stageIndex;
        const isAdjacent = Math.abs(src.stageIndex - dst.stageIndex) <= 1;
        const channel = getEdgeChannel(edge);
        const x0 = computePortX(src);
        const x3 = computePortX(dst);
        const y0 = goingUp ? src.top : src.bottom;
        const y3 = goingUp ? dst.bottom + 4 : dst.top - 4;
        const midY =
          channel === 'control' || (zoomLevel === 'internal' && edge.kind === 'code_import')
            ? controlRailY
            : !isAdjacent
              ? skipRailY
              : corridorMidY;

        const pts: PolyPoint[] =
          Math.abs(x3 - x0) < 4
            ? [
                { x: x0, y: y0 },
                { x: x0, y: y3 },
              ]
            : [
                { x: x0, y: y0 },
                { x: x0, y: midY },
                { x: x3, y: midY },
                { x: x3, y: y3 },
              ];
        const built = buildRoundedOrthoPath(pts, 18);
        out.push({ edge, ...built, isExteriorRsi: false });
      });
    }

    return out;
  }, [activeTopology, visibleEdges, anchors, boardSize.width, zoomLevel]);

  // Direction 5: Sort conduits into clean z-order (under-layer dashed control/imports -> data with halo bridge -> RSI top)
  const orderedConduits = useMemo(() => {
    const rank = (c: ComputedConduit): number => {
      const ch = getEdgeChannel(c.edge);
      if (c.edge.kind === 'code_import') return 0;
      if (ch === 'control') return 1;
      if (ch === 'data') return 2;
      return 3;
    };
    return [...conduits].sort((a, b) => rank(a) - rank(b));
  }, [conduits]);

  // Subtle architectural T-junction crosshairs where multiple vertical stems meet a shared horizontal data trunk
  const trunkJunctions = useMemo<PolyPoint[]>(() => {
    const byY = new Map<number, { xs: number[]; count: number }>();
    for (const c of conduits) {
      if (c.isExteriorRsi || getEdgeChannel(c.edge) !== 'data' || c.points.length !== 4) continue;
      const yKey = Math.round(c.points[1].y);
      const bucket = byY.get(yKey) || { xs: [], count: 0 };
      bucket.count += 1;
      bucket.xs.push(c.points[1].x, c.points[2].x);
      byY.set(yKey, bucket);
    }
    const ticks: PolyPoint[] = [];
    const seen = new Set<string>();
    for (const [y, bucket] of byY) {
      if (bucket.count < 2) continue;
      const minX = Math.min(...bucket.xs);
      const maxX = Math.max(...bucket.xs);
      for (const x of bucket.xs) {
        if (x <= minX + 2 || x >= maxX - 2) continue;
        const k = `${Math.round(x / 3)}:${y}`;
        if (seen.has(k)) continue;
        seen.add(k);
        ticks.push({ x, y });
      }
    }
    return ticks;
  }, [conduits]);

  const conduitById = useMemo(() => {
    const map = new Map<string, ComputedConduit>();
    for (const c of conduits) map.set(c.edge.id, c);
    return map;
  }, [conduits]);

  const conduitByPair = useMemo(() => {
    const map = new Map<string, ComputedConduit>();
    for (const c of conduits) {
      map.set(`${c.edge.source}__${c.edge.target}`, c);
    }
    return map;
  }, [conduits]);

  // Direction 1: Deduplicated 4px × 4px Hardware Port Terminal Pads on pod frame edges
  const portTerminals = useMemo<PortTerminalPad[]>(() => {
    const padMap = new Map<string, PortTerminalPad>();
    for (const conduit of conduits) {
      const pts = conduit.points;
      if (pts.length < 2) continue;
      const endpoints: { nodeId: string; pt: PolyPoint }[] = [
        { nodeId: conduit.edge.source, pt: pts[0] },
        { nodeId: conduit.edge.target, pt: pts[pts.length - 1] },
      ];
      for (const ep of endpoints) {
        const box = anchors[ep.nodeId];
        if (!box) continue;
        const snapped = snapPointToBoxEdge(ep.pt, box);
        const key = `${ep.nodeId}:${snapped.side}:${Math.round(snapped.x)}:${Math.round(snapped.y)}`;
        const existing = padMap.get(key);
        if (existing) {
          if (!existing.edgeIds.includes(conduit.edge.id)) existing.edgeIds.push(conduit.edge.id);
        } else {
          padMap.set(key, {
            key,
            nodeId: ep.nodeId,
            x: snapped.x,
            y: snapped.y,
            edgeIds: [conduit.edge.id],
          });
        }
      }
    }
    return Array.from(padMap.values());
  }, [conduits, anchors]);

  // Direction 3: Slow-Link Latency Thermal Callouts (max_ms >= 2000) tucked cleanly beside vertical stems
  const slowConduitCallouts = useMemo<SlowConduitCallout[]>(() => {
    const rawSlow: ArchitectureSlowEdge[] = liveBrief.slow_edges ?? [];
    if (rawSlow.length === 0 || conduits.length === 0) return [];
    const valveByEdge = new Map<string, { x: number; y: number }>();
    for (const gate of pipeGates) {
      const c = conduitById.get(gate.edgeId);
      if (c) {
        const pos = getPortMountedValveAnchor(c, gate.nodeId);
        valveByEdge.set(gate.edgeId, { x: pos.x, y: pos.y });
      }
    }
    const usedEdgeIds = new Set<string>();
    const out: SlowConduitCallout[] = [];
    for (const slow of rawSlow) {
      if (typeof slow.max_ms !== 'number' || slow.max_ms < 2000) continue;
      const conduit =
        conduitByPair.get(`${slow.source}__${slow.target}`) ??
        conduitByPair.get(`${slow.target}__${slow.source}`);
      if (!conduit || usedEdgeIds.has(conduit.edge.id)) continue;
      usedEdgeIds.add(conduit.edge.id);

      const pts = conduit.points;
      const valve = valveByEdge.get(conduit.edge.id);
      let x = 0;
      let y = 0;
      let anchor: 'start' | 'middle' = 'start';

      const stems: { x: number; yMid: number; len: number }[] = [];
      for (let i = 0; i < pts.length - 1; i += 1) {
        const a = pts[i];
        const b = pts[i + 1];
        if (Math.abs(a.x - b.x) < 2 && Math.abs(a.y - b.y) >= 14) {
          stems.push({ x: a.x, yMid: (a.y + b.y) / 2, len: Math.abs(a.y - b.y) });
        }
      }
      if (stems.length > 0) {
        // Prefer a vertical stem far from any port valve on the same conduit
        const bestStem =
          stems.find((s) => !valve || Math.hypot(s.x - valve.x, s.yMid - valve.y) > 22) || stems[0];
        x = bestStem.x + 7;
        y = bestStem.yMid + 3;
        if (valve && Math.abs(valve.y - y) < 14 && Math.abs(valve.x - bestStem.x) < 18) {
          y = valve.y + (valve.y > bestStem.yMid ? -14 : 14);
        }
        anchor = 'start';
      } else {
        const mid = getConduitMidAnchor(conduit);
        x = mid.x;
        y = mid.y - 7;
        anchor = 'middle';
      }

      const srcName = nodeMap.get(slow.source)?.short_title || slow.source;
      const dstName = nodeMap.get(slow.target)?.short_title || slow.target;
      const label = `${(slow.max_ms / 1000).toFixed(1)}s`;
      out.push({
        edgeId: conduit.edge.id,
        x,
        y,
        anchor,
        label,
        tooltip: `${srcName} → ${dstName} 慢链路峰值 ${label}（均值 ${(slow.avg_ms / 1000).toFixed(1)}s · ${slow.count} 次）`,
      });
    }
    return out;
  }, [liveBrief.slow_edges, conduits, conduitByPair, conduitById, pipeGates, nodeMap]);

  const exteriorRsiLabel = useMemo(() => {
    const ext = conduits.filter((c) => c.isExteriorRsi);
    if (ext.length === 0) return null;
    let minY = Infinity;
    let maxY = -Infinity;
    let maxX = 0;
    for (const c of ext) {
      for (const pt of c.points) {
        if (pt.y < minY) minY = pt.y;
        if (pt.y > maxY) maxY = pt.y;
        if (pt.x > maxX) maxX = pt.x;
      }
    }
    return {
      x: Math.min(boardSize.width + 18, maxX + 13),
      y: Number.isFinite(minY) && Number.isFinite(maxY) ? (minY + maxY) / 2 : boardSize.height / 2,
    };
  }, [conduits, boardSize.height, boardSize.width]);

  // Combined Focus / Blast Radius / Trace Spotlight
  const highlightedEdgeIds = useMemo(() => {
    const set = new Set<string>();
    if (activeBlastRadius) {
      for (const id of activeBlastRadius.edgeIds) set.add(id);
      return set;
    }
    if (activeTrace) {
      for (const id of activeTrace.edgeIds) set.add(id);
      return set;
    }
    if (selectedEdgeId) {
      set.add(selectedEdgeId);
      return set;
    }
    if (selectedGate) {
      set.add(selectedGate.edgeId);
      return set;
    }
    if (!focusNodeId) return set;
    for (const edge of visibleEdges) {
      if (edge.source === focusNodeId || edge.target === focusNodeId) {
        set.add(edge.id);
      }
    }
    return set;
  }, [activeBlastRadius, activeTrace, selectedEdgeId, selectedGate, focusNodeId, visibleEdges]);

  const highlightedNodeIds = useMemo(() => {
    const set = new Set<string>();
    if (activeBlastRadius) {
      set.add(activeBlastRadius.sourceNodeId);
      for (const id of activeBlastRadius.directIds) set.add(id);
      for (const id of activeBlastRadius.indirectIds) set.add(id);
      return set;
    }
    if (activeTrace) {
      for (const id of activeTrace.nodeIds) set.add(id);
      return set;
    }
    if (selectedEdgeId) {
      const edge = visibleEdges.find((e) => e.id === selectedEdgeId);
      if (edge) {
        set.add(edge.source);
        set.add(edge.target);
      }
      return set;
    }
    if (selectedGate) {
      set.add(selectedGate.nodeId);
      const edge = visibleEdges.find((e) => e.id === selectedGate.edgeId);
      if (edge) {
        set.add(edge.source);
        set.add(edge.target);
      }
      return set;
    }
    if (!focusNodeId) return set;
    set.add(focusNodeId);
    for (const edge of visibleEdges) {
      if (edge.source === focusNodeId) set.add(edge.target);
      if (edge.target === focusNodeId) set.add(edge.source);
    }
    return set;
  }, [activeBlastRadius, activeTrace, selectedEdgeId, selectedGate, focusNodeId, visibleEdges]);

  const highlightedLayerIds = useMemo(() => {
    const set = new Set<string>();
    for (const id of highlightedNodeIds) {
      const n = nodeMap.get(id);
      if (n) set.add(n.stage);
    }
    if (hoveredLayerId) set.add(hoveredLayerId);
    return set;
  }, [highlightedNodeIds, nodeMap, hoveredLayerId]);

  const hasActiveFocus =
    Boolean(activeBlastRadius) ||
    Boolean(activeTrace) ||
    Boolean(focusNodeId) ||
    Boolean(selectedEdgeId) ||
    Boolean(selectedGate);

  // Direction 10 + v27: Gentle spotlight when hovering a row in left `态势` ledger OR a bottom timeline tick
  const hoveredTickNodeSet = useMemo<Set<string> | null>(
    () => (hoveredTickHops && hoveredTickHops.length > 0 ? new Set(hoveredTickHops) : null),
    [hoveredTickHops],
  );

  const hoveredTickEdgeSet = useMemo<Set<string> | null>(() => {
    if (!hoveredTickHops || hoveredTickHops.length < 2) return null;
    const set = new Set<string>();
    for (let i = 0; i < hoveredTickHops.length - 1; i += 1) {
      const a = hoveredTickHops[i];
      const b = hoveredTickHops[i + 1];
      for (const edge of visibleEdges) {
        if ((edge.source === a && edge.target === b) || (edge.source === b && edge.target === a)) {
          set.add(edge.id);
        }
      }
    }
    return set.size > 0 ? set : null;
  }, [hoveredTickHops, visibleEdges]);

  const linkedEdgeIds = useMemo(() => {
    const set = new Set<string>();
    if (hoveredTickEdgeSet) {
      for (const id of hoveredTickEdgeSet) set.add(id);
    }
    if (!linkedHoverNodeId) return set;
    for (const edge of visibleEdges) {
      if (edge.source === linkedHoverNodeId || edge.target === linkedHoverNodeId) {
        set.add(edge.id);
      }
    }
    return set;
  }, [linkedHoverNodeId, hoveredTickEdgeSet, visibleEdges]);

  const nowCheckMs = Date.now();
  const resolvedLiveHits = useMemo(() => {
    const out: Record<string, LiveNodeHit> = {};
    for (const [rawId, hit] of Object.entries(liveNodeHits)) {
      if (nowCheckMs - hit.atMs >= 5000) continue;
      out[rawId] = hit;
    }
    return out;
  }, [liveNodeHits, nowCheckMs]);

  const liveNodeHitIds = useMemo(() => new Set(Object.keys(resolvedLiveHits)), [resolvedLiveHits]);

  const liveHotEdgeIds = useMemo(() => {
    const set = new Set<string>();
    for (const sig of liveSignalsRef.current) {
      const c =
        conduitByPair.get(`${sig.sourceId}__${sig.targetId}`) ||
        conduitByPair.get(`${sig.targetId}__${sig.sourceId}`);
      if (c) set.add(c.edge.id);
    }
    return set;
  }, [conduitByPair, signalWakeCount, svgPulseTick]);

  // Direction 10: Track corridor trunk Y values carrying an active live pulse so T-junction ticks ignite!
  const litTrunkYs = useMemo(() => {
    const ys = new Set<number>();
    for (const edgeId of liveHotEdgeIds) {
      const c = conduitById.get(edgeId);
      if (c && c.points.length === 4) ys.add(Math.round(c.points[1].y));
    }
    return ys;
  }, [liveHotEdgeIds, conduitById]);

  // Smoothly recenter pan/zoom when Trace Spotlight or Blast Radius activates while user was panned away
  useEffect(() => {
    if (!traceAnchorNodeId && !blastSourceNodeId) return;
    setPanZoom((prev) =>
      Math.abs(prev.x) > 1 || Math.abs(prev.y) > 1 || Math.abs(prev.scale - 1) > 0.01
        ? { x: 0, y: 0, scale: 1 }
        : prev,
    );
  }, [traceAnchorNodeId, blastSourceNodeId]);

  const activateBlastRadius = useCallback(
    (nodeId: string) => {
      if (!nodeId) return;
      if (zoomLevel === 'internal') exitToRoot();
      setTraceAnchorNodeId(null);
      setSelectedGateId(null);
      setPopoverAnchor(null);
      setSelectedCommitSha(null);
      setHoveredCommitSha(null);
      setBlastSourceNodeId((prev) => (prev === nodeId ? null : nodeId));
    },
    [zoomLevel, exitToRoot],
  );

  const handleMuteIssue = useCallback((issueId: string) => {
    setMutedIssueIds((prev) => {
      if (prev.includes(issueId)) return prev;
      const next = [...prev, issueId];
      saveMutedIssueIds(next);
      return next;
    });
  }, []);

  const handleRestoreMutedIssues = useCallback(() => {
    setMutedIssueIds([]);
    saveMutedIssueIds([]);
    notifyToast('已恢复静音异常', { tone: 'info' });
  }, []);

  // Direction 4: Synchronized Multi-Hop Optical Ribbon Replay on bottom timeline click
  const launchTickReplay = useCallback(
    (tick: ArchitectureActivityTick) => {
      for (const timerId of replayTimersRef.current) {
        window.clearTimeout(timerId);
      }
      replayTimersRef.current = [];
      if (zoomLevel === 'internal') exitToRoot();
      setTraceAnchorNodeId(null);
      setBlastSourceNodeId(null);

      const curTopo = activeTopologyRef.current;
      let hops: string[] = Array.isArray(tick.hops) ? tick.hops.filter(Boolean) : [];
      if (hops.length < 2 && tick.node_id && curTopo) {
        const outEdge =
          curTopo.edges.find((e) => e.source === tick.node_id && (e.kind === 'dataflow' || e.kind === 'rsi_feedback')) ||
          curTopo.edges.find((e) => e.target === tick.node_id && (e.kind === 'dataflow' || e.kind === 'rsi_feedback'));
        if (outEdge) {
          hops = outEdge.source === tick.node_id ? [outEdge.source, outEdge.target] : [outEdge.source, outEdge.target];
        } else {
          hops = [tick.node_id];
        }
      }

      const tone: 'success' | 'warning' | 'danger' =
        tick.tone === 'danger' ? 'danger' : tick.tone === 'warning' ? 'warning' : 'success';
      const routeSummary = hops
        .map((id) => fullNodeMap.get(id)?.short_title || nodeMap.get(id)?.short_title || id)
        .join(' → ');

      setActiveReplayTickId(tick.id);
      setActiveJourneyNotice({
        label: `回放 ${tick.label}`,
        routeSummary,
        durationMs: typeof tick.duration_ms === 'number' ? tick.duration_ms : null,
        failed: tick.tone === 'danger',
        tone,
      });

      const totalDisplayMs = Math.max(4200, Math.max(1, hops.length - 1) * 420 + 2600);
      if (journeyTimerRef.current !== null) {
        window.clearTimeout(journeyTimerRef.current);
      }
      journeyTimerRef.current = window.setTimeout(() => {
        if (mountedRef.current) {
          setActiveJourneyNotice(null);
          setActiveReplayTickId(null);
        }
      }, totalDisplayMs);

      if (hops.length < 2) {
        if (tick.node_id) {
          const nowMs = Date.now();
          setLiveNodeHits((prev) => ({
            ...prev,
            [tick.node_id]: {
              atMs: nowMs,
              durationMs: typeof tick.duration_ms === 'number' ? tick.duration_ms : null,
              statusCode: null,
              path: tick.label,
              label: `回放 ${tick.label}`,
              failed: tick.tone === 'danger',
              count: (prev[tick.node_id]?.count || 0) + 1,
            },
          }));
        }
        return;
      }

      const nowMs = Date.now();
      const [srcId, dstId, ...restHops] = hops;
      const isLast = restHops.length === 0;
      setLiveNodeHits((prev) => ({
        ...prev,
        [srcId]: {
          atMs: nowMs,
          durationMs: typeof tick.duration_ms === 'number' ? tick.duration_ms : null,
          statusCode: null,
          path: tick.label,
          label: tick.label,
          failed: false,
          count: (prev[srcId]?.count || 0) + 1,
        },
      }));
      liveSignalsRef.current = [
        ...liveSignalsRef.current.slice(-18),
        {
          id: `replay-${tick.id}-0-${nowMs}`,
          sourceId: srcId,
          targetId: dstId,
          t: 0,
          tone,
          label: tick.label,
          failed: tick.tone === 'danger' && isLast,
          finalFailed: tick.tone === 'danger',
          haltedAtMs: null,
          arrived: false,
          relayed: false,
          remainingHops: restHops,
        },
      ];
      setSignalWakeCount((n) => n + 1);
    },
    [zoomLevel, exitToRoot, fullNodeMap, nodeMap],
  );

  // Direction 9: Toggle inline Live Code & Log Peek inside Linear Peek sheet
  const handleToggleCodePeek = useCallback(
    (relPath: string, nodeId: string) => {
      if (peekFilePath === relPath) {
        codePeekAbortRef.current?.abort();
        setPeekFilePath(null);
        setCodePeekData(null);
        setCodePeekError('');
        setCodePeekLoading(false);
        return;
      }
      codePeekAbortRef.current?.abort();
      const controller = new AbortController();
      codePeekAbortRef.current = controller;
      setPeekFilePath(relPath);
      setCodePeekData(null);
      setCodePeekError('');
      setCodePeekLoading(true);
      void fetchArchitectureCodePeek(relPath, nodeId, controller.signal)
        .then((payload) => {
          if (controller.signal.aborted || !mountedRef.current) return;
          setCodePeekData(payload);
        })
        .catch((err) => {
          if (controller.signal.aborted || !mountedRef.current) return;
          setCodePeekError(err instanceof Error ? err.message : '源码预览暂不可用');
        })
        .finally(() => {
          if (!controller.signal.aborted && mountedRef.current) {
            setCodePeekLoading(false);
          }
        });
    },
    [peekFilePath],
  );

  // Direction 10: Instant Search Result Activation
  const handleSelectSearchHit = useCallback(
    (hit: ArchitectureSearchHit, forceDrill = false) => {
      setSearchOpen(false);
      setSearchQuery('');
      if (hit.kind === 'brief') {
        if (zoomLevel === 'internal') exitToRoot();
        setBlastSourceNodeId(null);
        setTraceAnchorNodeId(hit.nodeId);
        return;
      }
      if (zoomLevel === 'internal') {
        if (nodeMap.has(hit.nodeId)) {
          setSelectedNodeId(hit.nodeId);
        } else {
          exitToRoot();
          setBlastSourceNodeId(null);
          setTraceAnchorNodeId(hit.nodeId);
        }
        return;
      }
      if (forceDrill || hit.kind === 'route' || hit.kind === 'file' || traceAnchorNodeId === hit.nodeId) {
        void openModuleDrilldown(hit.nodeId);
      } else {
        setBlastSourceNodeId(null);
        setTraceAnchorNodeId(hit.nodeId);
      }
    },
    [zoomLevel, exitToRoot, nodeMap, traceAnchorNodeId, openModuleDrilldown],
  );

  const activityTicks: ArchitectureActivityTick[] = liveBrief.activity_ticks ?? [];
  // Pure-SVG Real-Only Liquid Fiber-Optic Pulse Wave + Multi-Hop Sequential Relay RAF Loop (2D & 3D!)
  useEffect(() => {
    if (isReducedMotion()) return;
    if (liveSignalsRef.current.length === 0 && arrivalRipplesRef.current.length === 0) {
      return;
    }

    let rafId = 0;
    let lastFramePerf = performance.now();
    let lastCommitPerf = 0;

    const recordHopArrival = (nodeId: string, label: string, failed: boolean) => {
      const nowMs = Date.now();
      setLiveNodeHits((prev) => ({
        ...prev,
        [nodeId]: {
          atMs: nowMs,
          durationMs: null,
          statusCode: null,
          path: label,
          label,
          failed,
          count: (prev[nodeId]?.count || 0) + 1,
        },
      }));
    };

    const spawnNextHop = (sig: LiveSignalParticle): LiveSignalParticle | null => {
      if (!sig.remainingHops || sig.remainingHops.length === 0) return null;
      const [nextTarget, ...rest] = sig.remainingHops;
      const nextIsLast = rest.length === 0;
      return {
        id: `${sig.id}-hop-${nextTarget}-${Date.now()}`,
        sourceId: sig.targetId,
        targetId: nextTarget,
        t: 0,
        tone: sig.tone,
        label: sig.label,
        failed: Boolean(sig.finalFailed && nextIsLast),
        finalFailed: sig.finalFailed,
        haltedAtMs: null,
        arrived: false,
        relayed: false,
        remainingHops: rest,
      };
    };

    const stepFrame = () => {
      const nowPerf = performance.now();
      const dtMs = Math.min(64, Math.max(4, nowPerf - lastFramePerf));
      lastFramePerf = nowPerf;
      const stepScale = dtMs / 16.667;

      // In 3D mode, Architecture3DCanvas advances sig.t; we ONLY watch for hop relay handoffs here!
      if (viewMode === '3d') {
        const spawned: LiveSignalParticle[] = [];
        for (const sig of liveSignalsRef.current) {
          if (!sig.failed && !sig.relayed && sig.t >= 0.88 && sig.remainingHops && sig.remainingHops.length > 0) {
            sig.relayed = true;
            recordHopArrival(sig.targetId, sig.label, false);
            const nextHop = spawnNextHop(sig);
            if (nextHop) spawned.push(nextHop);
          }
        }
        if (spawned.length > 0) {
          liveSignalsRef.current = [...liveSignalsRef.current.slice(-18), ...spawned];
        }
        if (liveSignalsRef.current.length > 0) {
          rafId = window.requestAnimationFrame(stepFrame);
        }
        return;
      }

      const remaining: LiveSignalParticle[] = [];

      for (const sig of liveSignalsRef.current) {
        const sigTone: 'success' | 'warning' | 'danger' =
          sig.failed || sig.tone === 'danger' ? 'danger' : sig.tone === 'warning' ? 'warning' : 'success';
        const hasConduit =
          conduitByPair.has(`${sig.sourceId}__${sig.targetId}`) ||
          conduitByPair.has(`${sig.targetId}__${sig.sourceId}`);

        if (!hasConduit) {
          if (!sig.arrived && anchors[sig.targetId]) {
            arrivalRipplesRef.current.push({ nodeId: sig.targetId, tone: sigTone, age: 0, maxAge: 36 });
          }
          if (!sig.failed && !sig.relayed && sig.remainingHops && sig.remainingHops.length > 0) {
            sig.relayed = true;
            recordHopArrival(sig.targetId, sig.label, false);
            const nextHop = spawnNextHop(sig);
            if (nextHop) remaining.push(nextHop);
          }
          continue;
        }

        if (sig.failed && sig.t >= 0.92) {
          sig.t = 0.92;
          if (!sig.haltedAtMs) sig.haltedAtMs = nowPerf;
          if (nowPerf - sig.haltedAtMs > 3500) continue;
        } else {
          sig.t += 0.014 * stepScale;
          if (sig.t >= 0.90 && !sig.arrived && !sig.failed) {
            sig.arrived = true;
            recordHopArrival(sig.targetId, sig.label, false);
            if (anchors[sig.targetId]) {
              arrivalRipplesRef.current.push({ nodeId: sig.targetId, tone: sigTone, age: 0, maxAge: 36 });
            }
          }
          if (sig.t >= 0.96 && !sig.relayed && !sig.failed && sig.remainingHops && sig.remainingHops.length > 0) {
            sig.relayed = true;
            const nextHop = spawnNextHop(sig);
            if (nextHop) remaining.push(nextHop);
          }
          if (sig.t >= 1) continue;
        }
        remaining.push(sig);
      }
      liveSignalsRef.current = remaining;

      const nextRipples: ArrivalRipple[] = [];
      for (const rip of arrivalRipplesRef.current) {
        rip.age += stepScale;
        if (rip.age < rip.maxAge) nextRipples.push(rip);
      }
      arrivalRipplesRef.current = nextRipples;

      const hasMore = liveSignalsRef.current.length > 0 || arrivalRipplesRef.current.length > 0;
      if (!hasMore || nowPerf - lastCommitPerf >= 33) {
        lastCommitPerf = nowPerf;
        setSvgPulseTick((n) => (n + 1) % 100000);
      }

      if (hasMore) {
        rafId = window.requestAnimationFrame(stepFrame);
      }
    };

    rafId = window.requestAnimationFrame(stepFrame);
    return () => window.cancelAnimationFrame(rafId);
  }, [activeTopology, conduitByPair, viewMode, anchors, signalWakeCount]);

  // 2D Stage Smooth Pan, Scroll Zoom & Double-Click Reset
  const isViewTransformed =
    Math.abs(panZoom.scale - 1) > 0.01 || Math.abs(panZoom.x) > 1 || Math.abs(panZoom.y) > 1;

  const handleStagePointerDown = (ev: ReactPointerEvent<HTMLDivElement>) => {
    if (ev.button !== 0) return;
    const target = ev.target as HTMLElement | null;
    if (target?.closest('button, a, .rwb-arch-pod, .rwb-arch-valve, .rwb-arch-svg-pin')) {
      return;
    }
    ev.currentTarget.setPointerCapture(ev.pointerId);
    panDragRef.current = {
      active: true,
      startX: ev.clientX,
      startY: ev.clientY,
      x0: panZoom.x,
      y0: panZoom.y,
    };
    setIsPanning(true);
  };

  const handleStagePointerMove = (ev: ReactPointerEvent<HTMLDivElement>) => {
    if (!panDragRef.current.active) return;
    const dx = ev.clientX - panDragRef.current.startX;
    const dy = ev.clientY - panDragRef.current.startY;
    setPanZoom((prev) => ({
      ...prev,
      x: panDragRef.current.x0 + dx,
      y: panDragRef.current.y0 + dy,
    }));
  };

  const handleStagePointerUp = (ev: ReactPointerEvent<HTMLDivElement>) => {
    if (!panDragRef.current.active) return;
    panDragRef.current.active = false;
    setIsPanning(false);
    if (ev.currentTarget.hasPointerCapture(ev.pointerId)) {
      ev.currentTarget.releasePointerCapture(ev.pointerId);
    }
  };

  const handleStageDoubleClick = (ev: ReactMouseEvent<HTMLDivElement>) => {
    const target = ev.target as HTMLElement | null;
    if (target?.closest('button, a, .rwb-arch-pod, .rwb-arch-valve, .rwb-arch-svg-pin')) {
      return;
    }
    setPanZoom({ x: 0, y: 0, scale: 1 });
  };

  const handleStageWheel = (ev: ReactWheelEvent<HTMLDivElement>) => {
    if (Math.abs(ev.deltaY) < 2) return;
    const factor = ev.deltaY < 0 ? 1.07 : 0.93;
    setPanZoom((prev) => ({
      ...prev,
      scale: Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, Number((prev.scale * factor).toFixed(3)))),
    }));
  };

  const handleSaveBaseline = () => {
    if (!topology) return;
    const next = saveArchitectureBaseline(topology);
    setBaseline(next);
    setDiffCompareActive(false);
    notifyToast('已确认最新代码架构变更', { tone: 'success' });
  };

  const handleTriggerRealProbe = async () => {
    setProbing(true);
    try {
      await triggerLiveArchitectureProbe();
      notifyToast('已触发真实后端复测探针，实时脉冲已沿管道同步', { tone: 'info' });
      void loadTopology();
    } finally {
      if (mountedRef.current) setProbing(false);
    }
  };

  // Direct Click-to-Drill-Down UX:
  // - Root 19-module view: single-clicking ANY of the 19 pods drills straight into its 3-4 layer internal architecture
  // - Internal module view: single-clicking a leaf sub-module opens the compact Leaf Detail Sheet
  const handleNodeActivate = useCallback(
    (nodeId: string) => {
      const node = nodeMap.get(nodeId);
      if (!node) return;
      if (zoomLevel === 'internal') {
        setSelectedEdgeId(null);
        setSelectedGateId(null);
        setPeekRootNodeId(null);
        setSelectedNodeId(node.id);
        setShowAllRoutes(false);
        return;
      }
      setPeekRootNodeId(null);
      void openModuleDrilldown(node.id);
    },
    [zoomLevel, nodeMap, openModuleDrilldown],
  );

  const selectedNode = selectedNodeId ? nodeMap.get(selectedNodeId) || null : null;
  const isRootSheet = Boolean(peekRootNodeId && fullNodeMap.has(peekRootNodeId));
  const sheetNode = isRootSheet
    ? fullNodeMap.get(peekRootNodeId!) || null
    : zoomLevel === 'internal'
      ? selectedNode
      : null;
  const sheetTopology = isRootSheet ? topology : activeTopology;
  const sheetNodeMap = isRootSheet ? fullNodeMap : nodeMap;
  const sheetUpstream = useMemo(
    () => (sheetNode && sheetTopology ? sheetTopology.edges.filter((e) => e.target === sheetNode.id) : []),
    [sheetNode, sheetTopology],
  );
  const sheetDownstream = useMemo(
    () => (sheetNode && sheetTopology ? sheetTopology.edges.filter((e) => e.source === sheetNode.id) : []),
    [sheetNode, sheetTopology],
  );

  const navigateRoute = useCallback(
    (href: string) => {
      if (onNavigate) {
        onNavigate(href);
      } else if (typeof window !== 'undefined') {
        window.location.hash = href;
      }
    },
    [onNavigate],
  );

  const handoffPromptToFinGPT = useCallback(
    (prompt: string, _sourceNodeId: string) => {
      const cleanPrompt = String(prompt || '').trim();
      const owner =
        String(accountNamespace || resolveCurrentAccountId() || 'single-user').trim() || 'single-user';
      if (cleanPrompt) {
        queuePrompt(owner, cleanPrompt);
      }
      setSelectedNodeId(null);
      setPeekRootNodeId(null);
      setSelectedGateId(null);
      setActivePinId(null);
      navigateRoute('#/fingpt?view=ask');
      if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
        window.dispatchEvent(new CustomEvent('rwb:fingpt-prefill'));
      }
      notifyToast('已带入架构上下文，前往 FinGPT 追问', { tone: 'info' });
    },
    [accountNamespace, navigateRoute],
  );

  const handleCopyPath = async (fp: string) => {
    try {
      await navigator.clipboard.writeText(fp);
      notifyToast(`已复制 ${fp}`, { tone: 'success' });
    } catch {
      notifyToast('未授予剪贴板权限', { tone: 'warning' });
    }
  };

  const handleCopyReviewBrief = async () => {
    if (!sheetNode || !sheetTopology) return;
    const prompt = buildArchitectureReviewPrompt(
      sheetNode,
      sheetTopology.edges,
      sheetTopology.nodes,
      questionText,
      sheetTopology,
    );
    try {
      await navigator.clipboard.writeText(prompt);
      notifyToast('已复制带真实代码与拓扑上下文的架构审查单', { tone: 'success' });
    } catch {
      notifyToast('浏览器未授予剪贴板权限，请手动复制', { tone: 'warning' });
    }
  };

  const handleAskInFinGPT = () => {
    if (!sheetNode || !sheetTopology) return;
    const prompt = buildArchitectureReviewPrompt(
      sheetNode,
      sheetTopology.edges,
      sheetTopology.nodes,
      questionText,
      sheetTopology,
    );
    handoffPromptToFinGPT(prompt, sheetNode.id);
  };

  const handleCopyBriefItemPrompt = async (item: ArchitectureLiveBriefItem) => {
    if (!topology) return;
    const prompt = buildBriefItemFixPrompt(item, topology);
    try {
      await navigator.clipboard.writeText(prompt);
      notifyToast('已复制诊断与整改单，可直接贴给 Agent 或 FinGPT', { tone: 'success' });
    } catch {
      handoffPromptToFinGPT(prompt, item.node_id);
    }
  };

  const handleCopyPinPrompt = async (pin: ArchitecturePin) => {
    if (!activeTopology) return;
    const prompt = buildPinActionPrompt(pin, activeTopology);
    try {
      await navigator.clipboard.writeText(prompt);
      notifyToast('已复制图钉整改任务单，可直接贴给 Agent 执行', { tone: 'success' });
    } catch {
      notifyToast('浏览器未授予剪贴板权限，请手动复制', { tone: 'warning' });
    }
  };

  const handleSendPinToFinGPT = (pin: ArchitecturePin) => {
    if (!activeTopology) return;
    const prompt = buildPinActionPrompt(pin, activeTopology);
    handoffPromptToFinGPT(prompt, pin.targetId);
  };

  const handleAskGateInFinGPT = (gate: ArchitecturePipeGate) => {
    if (!activeTopology) return;
    const node = nodeMap.get(gate.nodeId);
    const syntheticPin: ArchitecturePin = {
      id: gate.id,
      targetType: 'gate',
      targetId: gate.id,
      targetTitle: `${gate.title} 闸门`,
      scope: zoomLevel,
      parentModuleId: zoomLevel === 'internal' ? drillModuleId : null,
      question: `当前闸门状态：${gate.statusLabel}。原因：${gate.reason} 请结合源码给出推进全自动化的具体改动方案。`,
      createdAt: new Date().toISOString(),
      resolved: false,
    };
    const prompt = buildPinActionPrompt(syntheticPin, activeTopology);
    handoffPromptToFinGPT(prompt, node?.id || gate.nodeId);
  };

  const renderWingItemCard = (
    item: ArchitectureLiveBriefItem,
    sectionKind: WingCardSectionKind = 'other',
  ) => {
    const modTitle = fullNodeMap.get(item.node_id)?.short_title || item.node_id;
    const isTraced = Boolean(
      (traceAnchorNodeId && traceAnchorNodeId === item.node_id) ||
      (blastSourceNodeId && blastSourceNodeId === item.node_id),
    );
    const isLinkedFromCanvas = Boolean(hoveredNodeId && item.node_id === hoveredNodeId);
    const canProbe = item.quick_action?.kind === 'probe_datahub';
    const display = formatWingCardDisplay(item, sectionKind, modTitle);
    const showBlast = (sectionKind === 'blockers' || sectionKind === 'issues') && Boolean(item.node_id);
    const showMute = sectionKind === 'issues';

    return (
      <article
        key={item.id}
        className="rwb-arch-wing-card"
        data-severity={item.severity}
        data-traced={isTraced ? 'true' : undefined}
        data-linked-hover={isLinkedFromCanvas ? 'true' : undefined}
        onMouseEnter={() => {
          if (item.node_id) setLinkedHoverNodeId(item.node_id);
        }}
        onMouseLeave={() => {
          setLinkedHoverNodeId((prev) => (prev === item.node_id ? null : prev));
        }}
        onClick={() => {
          if (!item.node_id) return;
          if (zoomLevel === 'internal') {
            exitToRoot();
          }
          setBlastSourceNodeId(null);
          setTraceAnchorNodeId((prev) => (prev === item.node_id ? null : item.node_id));
        }}
      >
        <div className="rwb-arch-wing-card-top">
          <span className="rwb-arch-wing-card-title" data-tooltip={item.title}>
            {display.title}
          </span>
          {display.status ? (
            <span className="rwb-arch-wing-status" data-severity={item.severity}>
              {display.status}
            </span>
          ) : null}
        </div>
        {display.detail ? (
          <p className="rwb-arch-wing-card-detail" data-tooltip={item.detail || display.detail}>
            {display.detail}
          </p>
        ) : null}
        <div className="rwb-arch-wing-card-foot">
          <span className="rwb-arch-wing-card-mod">
            {item.node_id ? (
              <button
                type="button"
                className="rwb-arch-wing-mod-link"
                data-tooltip={`进入 ${modTitle}`}
                onClick={(ev) => {
                  ev.stopPropagation();
                  void openModuleDrilldown(item.node_id);
                }}
              >
                {modTitle}
              </button>
            ) : (
              modTitle
            )}
            {item.at ? ` · ${formatShortTime(item.at)}` : ''}
          </span>
          <div className="rwb-arch-wing-card-actions" onClick={(ev) => ev.stopPropagation()}>
            {showBlast ? (
              <button
                type="button"
                className="rwb-arch-mini-act"
                data-active={blastSourceNodeId === item.node_id ? 'true' : undefined}
                data-tooltip="查看下游波及范围"
                onClick={() => activateBlastRadius(item.node_id)}
              >
                波及
              </button>
            ) : null}
            {showMute ? (
              <button
                type="button"
                className="rwb-arch-mini-act"
                data-tooltip="静音此非核心异常"
                onClick={() => handleMuteIssue(item.id)}
              >
                静音
              </button>
            ) : null}
            {canProbe ? (
              <button
                type="button"
                className="rwb-arch-mini-act"
                data-tone="primary"
                disabled={probing}
                onClick={() => void handleTriggerRealProbe()}
              >
                {probing ? '…' : '复测'}
              </button>
            ) : item.href ? (
              <button
                type="button"
                className="rwb-arch-mini-act"
                data-tone="primary"
                onClick={() => navigateRoute(item.href)}
              >
                处理
              </button>
            ) : null}
            <button
              type="button"
              className="rwb-arch-mini-act"
              data-tooltip="复制给 AI 排查"
              onClick={() => void handleCopyBriefItemPrompt(item)}
            >
              AI
            </button>
          </div>
        </div>
      </article>
    );
  };

  if (loading && !topology) {
    return (
      <div
        className="rwb-arch-shell rwb-arch-skeleton"
        data-rwb-architecture-flow="1"
        data-arch-skeleton="1"
        data-zoom="full"
        role="status"
        aria-busy="true"
        aria-label="正在扫描 RWB 全景架构拓扑"
      >
        <div className="rwb-arch-studio-layout">
          <aside className="rwb-arch-wing" aria-hidden="true">
            <header className="rwb-arch-wing-head">
              <div className="rwb-arch-wing-bar">
                <h2 className="rwb-arch-wing-title">态势</h2>
                <span className="rwb-arch-wing-collapse rwb-arch-skel-muted">
                  <ShellIcon name="chevronLeft" />
                </span>
              </div>
              <div className="rwb-arch-wing-tabs">
                <span className="rwb-arch-wing-tab" data-active="true">全部</span>
                <span className="rwb-arch-wing-tab">阻塞</span>
                <span className="rwb-arch-wing-tab">运行</span>
                <span className="rwb-arch-wing-tab">问题</span>
                <span className="rwb-arch-wing-more-wrap">
                  <span className="rwb-arch-wing-tab">更多</span>
                </span>
              </div>
            </header>

            <div className="rwb-arch-wing-body">
              {SKELETON_LEDGER_GROUPS.map((grp) => (
                <section key={grp.title} className="rwb-arch-wing-sec">
                  <div className="rwb-arch-wing-sec-head">
                    <h3 className="rwb-arch-wing-sec-title">{grp.title}</h3>
                  </div>
                  <div className="rwb-arch-wing-cards">
                    {grp.rows.map((w, rIdx) => (
                      <div key={`${grp.title}-${rIdx}`} className="rwb-arch-wing-card rwb-arch-skel-row">
                        <span className="rwb-arch-skel-bar rwb-arch-skel-bar-title" style={{ width: w }} />
                        <span className="rwb-arch-skel-bar rwb-arch-skel-bar-meta" />
                      </div>
                    ))}
                  </div>
                </section>
              ))}
            </div>
          </aside>

          <div className="rwb-arch-stage-wrap" aria-hidden="true">
            <div className="rwb-arch-hud-bar">
              <div className="rwb-arch-hud-left" />
              <div className="rwb-arch-hud-center">
                <div className="rwb-arch-dim-switch">
                  <span className="rwb-arch-dim-btn" data-active="true">2D</span>
                  <span className="rwb-arch-dim-dot">·</span>
                  <span className="rwb-arch-dim-btn">3D</span>
                </div>
              </div>
              <div className="rwb-arch-hud-right">
                <span className="rwb-arch-strip-btn rwb-arch-skel-muted">复位</span>
                <span className="rwb-arch-strip-btn rwb-arch-skel-muted">历史</span>
                <span className="rwb-arch-strip-btn rwb-arch-skel-muted" aria-label="刷新">
                  <ShellIcon name="refresh" />
                </span>
              </div>
            </div>

            <div className="rwb-arch-viewport" data-view-mode="2d">
              <div className="rwb-arch-pan-stage">
                <div className="rwb-arch-board-inner">
                  <svg className="rwb-arch-skel-conduits" viewBox="0 0 1000 500" preserveAspectRatio="none">
                    <line x1="160" y1="55" x2="160" y2="445" className="rwb-arch-skel-wire" />
                    <line x1="400" y1="55" x2="400" y2="445" className="rwb-arch-skel-wire" />
                    <line x1="640" y1="55" x2="640" y2="445" className="rwb-arch-skel-wire" />
                    <line x1="860" y1="55" x2="860" y2="445" className="rwb-arch-skel-wire" />
                  </svg>

                  <div className="rwb-arch-layers" data-zoom="full">
                    {SKELETON_TIERS.map((tier) => (
                      <section
                        key={tier.code}
                        className="rwb-arch-tier"
                        data-arch-layer-code={tier.code}
                      >
                        <div className="rwb-arch-tier-ruler">
                          <span className="rwb-arch-stage-code">{tier.code}</span>
                          <h3 className="rwb-arch-stage-title">{tier.title}</h3>
                        </div>
                        <div
                          className="rwb-arch-tier-nodes"
                          data-cols={tier.pods.length}
                          style={{ '--tier-cols': tier.pods.length } as CSSProperties}
                        >
                          {tier.pods.map((pod, pIdx) => (
                            <div key={`${tier.code}-${pIdx}`} className="rwb-arch-pod-wrap">
                              <div className="rwb-arch-pod rwb-arch-skel-pod" data-gravity={pod.gravity}>
                                <span className="rwb-arch-pod-lockup">
                                  <span className="rwb-arch-skel-emblem" data-gravity={pod.gravity} />
                                  <span className="rwb-arch-pod-copy">
                                    <span
                                      className="rwb-arch-skel-bar rwb-arch-skel-pod-title"
                                      style={{ width: pod.titleWidth }}
                                    />
                                  </span>
                                </span>
                              </div>
                            </div>
                          ))}
                        </div>
                      </section>
                    ))}
                  </div>
                </div>
              </div>

              <div className="rwb-arch-timeline">
                <span className="rwb-arch-timeline-label">-15m</span>
                <div className="rwb-arch-timeline-track">
                  <span className="rwb-arch-timeline-rail" />
                </div>
                <span className="rwb-arch-timeline-label">实时</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (error && !topology) {
    return (
      <StateView
        variant="error"
        title="架构拓扑暂不可用"
        action={<Button onClick={() => void loadTopology()}>重试</Button>}
      >
        {error}
      </StateView>
    );
  }

  if (!topology || !activeTopology) return null;

  const diffTotalCount =
    diff.addedNodeIds.size + diff.changedNodeIds.size + diff.removedNodeIds.length + diff.addedEdgeIds.size;

  const selectedGateNode = selectedGate ? nodeMap.get(selectedGate.nodeId) || null : null;
  const activeMoreTab = WING_MORE_TABS.find((t) => t.key === wingFilter) || null;
  const canResetView = viewMode === '3d' ? dirty3D : isViewTransformed;

  return (
    <div className="rwb-arch-shell" data-rwb-architecture-flow="1" data-zoom={zoomLevel}>
      {error ? (
        <div className="rwb-arch-error-strip">
          <StatusBanner tone="warning" title="最近一次静默刷新未完成">
            {error}
          </StatusBanner>
        </div>
      ) : null}

      <div className="rwb-arch-studio-layout">
        {/* Direction 7: Bloomberg / Linear 2-Line Executive Left `态势` Ledger (Blockers FIRST!) */}
        {wingOpen ? (
          <aside className="rwb-arch-wing" aria-label="态势">
            <header className="rwb-arch-wing-head">
              <div className="rwb-arch-wing-bar">
                <h2 className="rwb-arch-wing-title">态势</h2>
                <button
                  type="button"
                  className="rwb-arch-wing-collapse"
                  aria-label="收起态势"
                  data-tooltip="收起"
                  onClick={() => setWingOpen(false)}
                >
                  <ShellIcon name="chevronLeft" />
                </button>
              </div>

              <div className="rwb-arch-wing-tabs" role="tablist" aria-label="态势维度">
                {WING_PRIMARY_TABS.map((t) => {
                  const active = wingFilter === t.key;
                  const count =
                    t.signal === 'issues'
                      ? visibleIssueCount
                      : t.signal
                        ? liveBrief.counts[t.signal]
                        : null;
                  return (
                    <button
                      key={t.key}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      className="rwb-arch-wing-tab"
                      data-active={active ? 'true' : undefined}
                      data-signal={t.signal}
                      data-lit={count !== null && count > 0 ? 'true' : undefined}
                      onClick={() => {
                        setWingFilter(t.key);
                        setWingMoreOpen(false);
                      }}
                    >
                      <span>{t.label}</span>
                      {count !== null ? <span className="rwb-arch-wing-tab-num">{count}</span> : null}
                    </button>
                  );
                })}
                <div ref={wingMoreRef} className="rwb-arch-wing-more-wrap">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={Boolean(activeMoreTab)}
                    aria-haspopup="menu"
                    aria-expanded={wingMoreOpen}
                    className="rwb-arch-wing-tab"
                    data-active={activeMoreTab ? 'true' : undefined}
                    onClick={() => setWingMoreOpen((prev) => !prev)}
                  >
                    <span>{activeMoreTab ? activeMoreTab.label : '更多'}</span>
                  </button>
                  {wingMoreOpen ? (
                    <div className="rwb-arch-wing-more-menu" role="menu" aria-label="更多态势维度">
                      {WING_MORE_TABS.map((opt) => (
                        <button
                          key={opt.key}
                          type="button"
                          role="menuitem"
                          className="rwb-arch-wing-more-item"
                          data-active={wingFilter === opt.key ? 'true' : undefined}
                          onClick={() => {
                            setWingFilter(opt.key);
                            setWingMoreOpen(false);
                          }}
                        >
                          <span>{opt.label}</span>
                          <span className="rwb-arch-wing-more-count">{liveBrief.counts[opt.key]}</span>
                        </button>
                      ))}
                    </div>
                  ) : null}
                </div>
              </div>
            </header>

            {/* Scrollable Editorial Ledger Body — Blockers FIRST! */}
            <div className="rwb-arch-wing-body">
              {wingFilter === 'overview' ? (
                <>
                  <section className="rwb-arch-wing-sec" aria-label="阻塞">
                    <div className="rwb-arch-wing-sec-head">
                      <h3 className="rwb-arch-wing-sec-title">阻塞</h3>
                      {liveBrief.blockers.length > 3 ? (
                        <button
                          type="button"
                          className="rwb-arch-wing-sec-link"
                          onClick={() => setWingFilter('blockers')}
                        >
                          全部 →
                        </button>
                      ) : null}
                    </div>
                    {liveBrief.blockers.length === 0 ? (
                      <p className="rwb-arch-wing-empty">空闲</p>
                    ) : (
                      <div className="rwb-arch-wing-cards">
                        {liveBrief.blockers.slice(0, 3).map((item) => renderWingItemCard(item, 'blockers'))}
                      </div>
                    )}
                  </section>

                  <section className="rwb-arch-wing-sec" aria-label="运行">
                    <div className="rwb-arch-wing-sec-head">
                      <h3 className="rwb-arch-wing-sec-title">运行</h3>
                      {liveBrief.doing.length > 3 ? (
                        <button
                          type="button"
                          className="rwb-arch-wing-sec-link"
                          onClick={() => setWingFilter('doing')}
                        >
                          全部 →
                        </button>
                      ) : null}
                    </div>
                    {liveBrief.doing.length === 0 ? (
                      <p className="rwb-arch-wing-empty">空闲</p>
                    ) : (
                      <div className="rwb-arch-wing-cards">
                        {liveBrief.doing.slice(0, 3).map((item) => renderWingItemCard(item, 'doing'))}
                      </div>
                    )}
                  </section>

                  <section className="rwb-arch-wing-sec" aria-label="问题">
                    <div className="rwb-arch-wing-sec-head">
                      <h3 className="rwb-arch-wing-sec-title">问题</h3>
                      <span className="rwb-arch-wing-sec-acts">
                        <button
                          type="button"
                          className="rwb-arch-wing-sec-link"
                          disabled={probing}
                          data-tooltip="全量复测探针并刷新拓扑"
                          onClick={() => void handleTriggerRealProbe()}
                        >
                          {probing ? '测中' : '全测'}
                        </button>
                        {visibleIssues.length > 3 ? (
                          <button
                            type="button"
                            className="rwb-arch-wing-sec-link"
                            onClick={() => setWingFilter('issues')}
                          >
                            全部 →
                          </button>
                        ) : null}
                      </span>
                    </div>
                    {visibleIssues.length === 0 ? (
                      <p className="rwb-arch-wing-empty">空闲</p>
                    ) : (
                      <div className="rwb-arch-wing-cards">
                        {visibleIssues.slice(0, 3).map((item) => renderWingItemCard(item, 'issues'))}
                      </div>
                    )}
                    {mutedIssueIds.length > 0 ? (
                      <div className="rwb-arch-muted-foot">
                        <span>已静音 {mutedIssueActiveCount}</span>
                        <span aria-hidden="true">·</span>
                        <button
                          type="button"
                          className="rwb-arch-mini-act"
                          onClick={handleRestoreMutedIssues}
                        >
                          恢复
                        </button>
                      </div>
                    ) : null}
                  </section>
                </>
              ) : (
                <section className="rwb-arch-wing-sec" aria-label={WING_FILTER_TITLES[wingFilter].title}>
                  {wingFilter === 'issues' ? (
                    <div className="rwb-arch-wing-util-bar">
                      <button
                        type="button"
                        className="rwb-arch-wing-sec-link"
                        disabled={probing}
                        data-tooltip="全量复测探针并刷新拓扑"
                        onClick={() => void handleTriggerRealProbe()}
                      >
                        {probing ? '测中' : '全测'}
                      </button>
                    </div>
                  ) : null}

                  {/* Direction 7: RSI 全自动演进刻轨 */}
                  {wingFilter === 'evolution' && liveBrief.autonomy ? (
                    <div className="rwb-arch-autonomy-rail" aria-label="RSI 全自动演进刻轨">
                      <div className="rwb-arch-autonomy-head">
                        <span className="rwb-arch-autonomy-text">
                          自动 <strong className="rwb-arch-autonomy-num">{liveBrief.autonomy.pct}%</strong> · 剩{' '}
                          <strong className="rwb-arch-autonomy-num">{liveBrief.autonomy.manual_gate}</strong> 扇人工门
                        </span>
                      </div>
                      <div className="rwb-arch-autonomy-track" aria-hidden="true">
                        <span
                          className="rwb-arch-autonomy-fill"
                          style={{ width: `${Math.max(4, Math.min(100, liveBrief.autonomy.pct))}%` }}
                        />
                      </div>
                      {liveBrief.autonomy.remaining_gates.length > 0 ? (
                        <div className="rwb-arch-gate-pills">
                          {liveBrief.autonomy.remaining_gates.map((rg) => (
                            <button
                              key={rg.node_id}
                              type="button"
                              className="rwb-arch-gate-pill"
                              data-tooltip={rg.reason}
                              onMouseEnter={() => setLinkedHoverNodeId(rg.node_id)}
                              onMouseLeave={() => setLinkedHoverNodeId((prev) => (prev === rg.node_id ? null : prev))}
                              onClick={() => {
                                if (zoomLevel === 'internal') exitToRoot();
                                const matchedGate = pipeGates.find((g) => g.nodeId === rg.node_id);
                                if (matchedGate) {
                                  setSelectedGateId(matchedGate.id);
                                  setPopoverAnchor(null);
                                } else {
                                  setBlastSourceNodeId(null);
                                  setTraceAnchorNodeId((prev) => (prev === rg.node_id ? null : rg.node_id));
                                }
                              }}
                            >
                              {rg.title}
                            </button>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  ) : null}

                  {(wingFilter === 'issues' ? visibleIssues : liveBrief[wingFilter]).length === 0 ? (
                    <p className="rwb-arch-wing-empty">{WING_FILTER_TITLES[wingFilter].empty}</p>
                  ) : (
                    <div className="rwb-arch-wing-cards">
                      {(wingFilter === 'issues' ? visibleIssues : liveBrief[wingFilter]).map((item) =>
                        renderWingItemCard(
                          item,
                          wingFilter === 'blockers'
                            ? 'blockers'
                            : wingFilter === 'doing'
                              ? 'doing'
                              : wingFilter === 'issues'
                                ? 'issues'
                                : 'other',
                        ),
                      )}
                    </div>
                  )}

                  {wingFilter === 'issues' && mutedIssueIds.length > 0 ? (
                    <div className="rwb-arch-muted-foot">
                      <span>已静音 {mutedIssueActiveCount}</span>
                      <span aria-hidden="true">·</span>
                      <button
                        type="button"
                        className="rwb-arch-mini-act"
                        onClick={handleRestoreMutedIssues}
                      >
                        恢复
                      </button>
                    </div>
                  ) : null}
                </section>
              )}
            </div>
          </aside>
        ) : null}

        {/* Full-Bleed Frameless Architectural Studio Stage */}
        <div ref={stageWrapRef} className="rwb-arch-stage-wrap" data-view-mode={viewMode}>
          {/* Frameless Full-Height Top Overlay: ONLY 2D·3D, 刷新, 待办 (+ contextual ← / 变更 / collapsed micro-strip) */}
          <div className="rwb-arch-hud-bar">
            <div className="rwb-arch-hud-left">
              {!wingOpen ? (
                <button
                  type="button"
                  className="rwb-arch-strip-btn rwb-arch-collapsed-strip"
                  aria-label="展开态势"
                  onClick={() => setWingOpen(true)}
                >
                  <ShellIcon name="chevronRight" />
                  <span data-tone={liveBrief.counts.blockers > 0 ? 'danger' : undefined}>
                    阻塞 {liveBrief.counts.blockers}
                  </span>
                  <span className="rwb-arch-dim-dot" aria-hidden="true">·</span>
                  <span data-tone={liveBrief.counts.doing > 0 ? 'success' : undefined}>
                    运行 {liveBrief.counts.doing}
                  </span>
                </button>
              ) : null}

              {zoomLevel === 'internal' ? (
                <>
                  {!wingOpen ? <span className="rwb-arch-hud-sep" aria-hidden="true" /> : null}
                  <button
                    type="button"
                    className="rwb-arch-strip-btn"
                    aria-label="返回全景"
                    data-tooltip="返回全景"
                    onClick={exitToRoot}
                  >
                    <ShellIcon name="arrowLeft" />
                  </button>
                  <button
                    type="button"
                    className="rwb-arch-hud-crumb-btn"
                    data-active={peekRootNodeId === drillModuleId ? 'true' : undefined}
                    aria-label={`查看 ${activeTopology.parent_node?.short_title || ''} 整体详情`}
                    onClick={() => {
                      if (!drillModuleId) return;
                      setSelectedNodeId(null);
                      setSelectedGateId(null);
                      setPinDraftTarget(null);
                      setActivePinId(null);
                      setPeekRootNodeId((prev) => (prev === drillModuleId ? null : drillModuleId));
                    }}
                  >
                    <span className="rwb-arch-hud-crumb-title">
                      {activeTopology.parent_node?.short_title || drillModuleId}
                    </span>
                  </button>
                  {activeTopology.parent_node?.href ? (
                    <a
                      href={activeTopology.parent_node.href}
                      className="rwb-arch-strip-btn rwb-arch-open-icon-btn"
                      aria-label={`打开${activeTopology.parent_node.short_title || ''}页面`}
                    >
                      <svg
                        viewBox="0 0 16 16"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.5"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        aria-hidden="true"
                      >
                        <path d="M4.5 11.5L11.5 4.5M6 4.5H11.5V10" />
                      </svg>
                    </a>
                  ) : null}
                </>
              ) : drillLoading ? (
                <span className="rwb-arch-hud-hint">…</span>
              ) : null}
            </div>

            <div className="rwb-arch-hud-center">
              <div className="rwb-arch-dim-switch" role="tablist" aria-label="视图维度">
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === '2d'}
                  className="rwb-arch-dim-btn"
                  data-active={viewMode === '2d' ? 'true' : undefined}
                  onClick={() => setViewMode('2d')}
                >
                  2D
                </button>
                <span className="rwb-arch-dim-dot" aria-hidden="true">·</span>
                <button
                  type="button"
                  role="tab"
                  aria-selected={viewMode === '3d'}
                  className="rwb-arch-dim-btn"
                  data-active={viewMode === '3d' ? 'true' : undefined}
                  onClick={() => setViewMode('3d')}
                >
                  3D
                </button>
              </div>
            </div>

            <div className="rwb-arch-hud-right">
              {zoomLevel !== 'internal' && (diff.hasChanges || diffCompareActive) ? (
                <button
                  type="button"
                  className="rwb-arch-strip-btn"
                  data-tone="warning"
                  data-active={diffCompareActive ? 'true' : undefined}
                  onClick={() => setDiffCompareActive((prev) => !prev)}
                >
                  <span>{diff.hasChanges ? `变更 +${diffTotalCount}` : '变更'}</span>
                </button>
              ) : null}

              <button
                type="button"
                className="rwb-arch-strip-btn"
                disabled={!canResetView}
                aria-label={viewMode === '3d' ? '复位3D视角' : '复位画布'}
                onClick={() => {
                  if (viewMode === '3d') {
                    setReset3DNonce((n) => n + 1);
                  } else {
                    setPanZoom({ x: 0, y: 0, scale: 1 });
                  }
                }}
              >
                <span>复位</span>
              </button>

              <button
                type="button"
                className="rwb-arch-strip-btn rwb-arch-history-trigger"
                data-active={historyOpen || Boolean(selectedCommitSha) ? 'true' : undefined}
                aria-expanded={historyOpen}
                aria-label="架构演进历史"
                onClick={() => setHistoryOpen((prev) => !prev)}
              >
                <span>历史</span>
              </button>

              <button
                type="button"
                className="rwb-arch-strip-btn"
                data-spinning={refreshing ? 'true' : undefined}
                disabled={refreshing}
                aria-label="刷新"
                data-tooltip="刷新"
                onClick={() => {
                  if (drillModuleId) void openModuleDrilldown(drillModuleId, { forceRefresh: true });
                  else void loadTopology();
                }}
              >
                <ShellIcon name="refresh" />
              </button>
            </div>
          </div>

          {/* Direction 10: Frameless `/` Instant Search Bar (ZERO backdrop, ZERO blur!) */}
          {searchOpen ? (
            <section
              ref={searchBoxRef}
              className="rwb-arch-search-float"
              role="dialog"
              aria-label="架构全局搜索"
            >
              <div className="rwb-arch-search-input-row">
                <input
                  ref={searchInputRef}
                  type="text"
                  className="rwb-arch-search-input"
                  aria-label="搜索架构模块、阻塞、路由或源码"
                  placeholder="搜索模块、阻塞、路由或源码…"
                  value={searchQuery}
                  onChange={(ev) => {
                    setSearchQuery(ev.target.value);
                    setSearchActiveIdx(0);
                  }}
                  onKeyDown={(ev) => {
                    if (ev.nativeEvent.isComposing) return;
                    if (ev.key === 'ArrowDown') {
                      ev.preventDefault();
                      setSearchActiveIdx((prev) =>
                        searchHits.length === 0 ? 0 : (prev + 1) % searchHits.length,
                      );
                    } else if (ev.key === 'ArrowUp') {
                      ev.preventDefault();
                      setSearchActiveIdx((prev) =>
                        searchHits.length === 0 ? 0 : (prev - 1 + searchHits.length) % searchHits.length,
                      );
                    } else if (ev.key === 'Enter' && searchHits.length > 0) {
                      ev.preventDefault();
                      const chosen = searchHits[searchActiveIdx] || searchHits[0];
                      if (chosen) handleSelectSearchHit(chosen, ev.shiftKey);
                    } else if (ev.key === 'Escape') {
                      ev.preventDefault();
                      setSearchOpen(false);
                    }
                  }}
                />
                <span className="rwb-arch-search-kbd" aria-hidden="true">Esc</span>
              </div>
              {searchQuery.trim() ? (
                searchHits.length === 0 ? (
                  <p className="rwb-arch-search-empty">无匹配模块或源码</p>
                ) : (
                  <div className="rwb-arch-search-list" role="listbox" aria-label="搜索结果">
                    {searchHits.map((hit, idx) => {
                      const active = idx === searchActiveIdx;
                      const kindLabel =
                        hit.kind === 'node'
                          ? '模块'
                          : hit.kind === 'brief'
                            ? '态势'
                            : hit.kind === 'route'
                              ? '路由'
                              : '源码';
                      return (
                        <div
                          key={hit.id}
                          role="option"
                          aria-selected={active}
                          className="rwb-arch-search-item"
                          data-active={active ? 'true' : undefined}
                          onMouseEnter={() => {
                            setSearchActiveIdx(idx);
                            setLinkedHoverNodeId(hit.nodeId);
                          }}
                          onMouseLeave={() => setLinkedHoverNodeId((prev) => (prev === hit.nodeId ? null : prev))}
                          onClick={() => handleSelectSearchHit(hit)}
                        >
                          <span className="rwb-arch-search-kind" data-kind={hit.kind}>
                            {kindLabel}
                          </span>
                          <span className="rwb-arch-search-copy">
                            <span className="rwb-arch-search-title">{hit.title}</span>
                            <span className="rwb-arch-search-sub">{hit.subtitle}</span>
                          </span>
                          {hit.kind === 'node' && zoomLevel !== 'internal' ? (
                            <button
                              type="button"
                              className="rwb-arch-mini-act"
                              onClick={(ev) => {
                                ev.stopPropagation();
                                handleSelectSearchHit(hit, true);
                              }}
                            >
                              进入
                            </button>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                )
              ) : (
                <div className="rwb-arch-search-hint-row">
                  <span>2 2D · 3 3D · [ 态势 · Esc 关闭</span>
                </div>
              )}
            </section>
          ) : null}

          {/* Direction 6: AI Git Commit Architecture Time Machine Popover (ZERO backdrop, ZERO blur!) */}
          {historyOpen ? (
            <aside
              ref={historyPopoverRef}
              className="rwb-arch-float-popover rwb-arch-history-popover"
              role="dialog"
              aria-label="架构演进历史"
            >
              <div className="rwb-arch-pop-head">
                <span className="rwb-arch-pop-title">架构演进</span>
                {selectedCommitSha ? (
                  <button
                    type="button"
                    className="rwb-arch-mini-act"
                    onClick={() => {
                      setSelectedCommitSha(null);
                      setHoveredCommitSha(null);
                    }}
                  >
                    清除
                  </button>
                ) : null}
                <button
                  type="button"
                  className="rwb-arch-pop-close"
                  aria-label="关闭"
                  onClick={() => {
                    setHistoryOpen(false);
                    setHoveredCommitSha(null);
                  }}
                >
                  ×
                </button>
              </div>
              {historyLoading ? (
                <p className="rwb-arch-wing-empty">正在读取演进记录…</p>
              ) : historyError ? (
                <p className="rwb-arch-wing-empty">{historyError}</p>
              ) : historyCommits.length === 0 ? (
                <p className="rwb-arch-wing-empty">暂无最近演进记录</p>
              ) : (
                <>
                  {!selectedCommitSha ? (
                    <p className="rwb-arch-history-hint">点击某条改动，在画布高亮受影响模块</p>
                  ) : null}
                  <div className="rwb-arch-history-list">
                    {historyCommits.map((commit) => {
                      const isSelected = selectedCommitSha === commit.sha;
                      const meta = resolveCommitChangeMeta(commit);
                      const fullTitleZh = commit.title_zh?.trim() || formatCommitTitleZh(commit, fullNodeNameMap);
                      const displayTitleZh = stripDuplicateCommitPrefix(
                        fullTitleZh,
                        meta.changeLabel,
                        commit.is_working_tree,
                      );
                      const dateLabel = formatCommitDateCompact(commit);
                      const tooltipText = commit.is_working_tree
                        ? `${fullTitleZh}${commit.subject ? ` · ${commit.subject}` : ''}`
                        : `${fullTitleZh} (${commit.short_sha}${commit.subject ? ` · ${commit.subject}` : ''})`;
                      return (
                        <div key={commit.sha} className="rwb-arch-history-entry">
                          <button
                            type="button"
                            className="rwb-arch-history-row"
                            data-selected={isSelected ? 'true' : undefined}
                            data-working-tree={commit.is_working_tree ? 'true' : undefined}
                            data-tooltip={tooltipText}
                            onMouseEnter={() => setHoveredCommitSha(commit.sha)}
                            onMouseLeave={() => setHoveredCommitSha((prev) => (prev === commit.sha ? null : prev))}
                            onClick={() => {
                              setTraceAnchorNodeId(null);
                              setBlastSourceNodeId(null);
                              setSelectedCommitSha((prev) => (prev === commit.sha ? null : commit.sha));
                            }}
                          >
                            <span className="rwb-arch-history-top">
                              <span className="rwb-arch-history-headline">
                                <span className="rwb-arch-history-kind" data-kind={meta.changeType}>
                                  {meta.changeLabel}
                                </span>
                                <span className="rwb-arch-history-title">{displayTitleZh}</span>
                              </span>
                              {dateLabel ? (
                                <span className="rwb-arch-history-time" data-wip={commit.is_working_tree ? 'true' : undefined}>
                                  {dateLabel}
                                </span>
                              ) : null}
                            </span>
                            {commit.touched_nodes.length > 0 || commit.files_changed > 0 ? (
                              <span className="rwb-arch-history-meta">
                                <span className="rwb-arch-history-chips">
                                  {commit.touched_nodes.slice(0, 5).map((nid) => (
                                    <span key={nid} className="rwb-arch-history-chip">
                                      {fullNodeMap.get(nid)?.short_title || nid}
                                    </span>
                                  ))}
                                </span>
                                {commit.files_changed > 0 ? (
                                  <span className="rwb-arch-history-files">改 {commit.files_changed} 文件</span>
                                ) : null}
                              </span>
                            ) : null}
                          </button>

                          {isSelected && commit.changed_files && commit.changed_files.length > 0 ? (
                            <div className="rwb-arch-history-files-list">
                              {commit.changed_files.slice(0, 8).map((cf) => {
                                const canPeek = cf.path.startsWith('app/research_web/');
                                const targetModId = cf.node_id || commit.touched_nodes[0] || '';
                                const canOpenSheet = canPeek && Boolean(targetModId && fullNodeMap.has(targetModId));
                                return canOpenSheet ? (
                                  <button
                                    key={cf.path}
                                    type="button"
                                    className="rwb-arch-history-file-item"
                                    data-clickable="true"
                                    data-tooltip={`预览 ${cf.path}`}
                                    onClick={(ev) => {
                                      ev.stopPropagation();
                                      setHistoryOpen(false);
                                      setHoveredCommitSha(null);
                                      setSelectedGateId(null);
                                      setSelectedNodeId(null);
                                      pendingCodePeekRef.current = { path: cf.path, nodeId: targetModId };
                                      setPeekRootNodeId(targetModId);
                                      handleToggleCodePeek(cf.path, targetModId);
                                    }}
                                  >
                                    <span className="rwb-arch-history-file-name">{cf.basename}</span>
                                    <span className="rwb-arch-history-file-diff">
                                      <span className="rwb-arch-diff-ins">+{cf.insertions}</span>
                                      <span className="rwb-arch-diff-del">-{cf.deletions}</span>
                                    </span>
                                  </button>
                                ) : (
                                  <div
                                    key={cf.path}
                                    className="rwb-arch-history-file-item"
                                    data-tooltip={cf.path}
                                  >
                                    <span className="rwb-arch-history-file-name">{cf.basename}</span>
                                    <span className="rwb-arch-history-file-diff">
                                      <span className="rwb-arch-diff-ins">+{cf.insertions}</span>
                                      <span className="rwb-arch-diff-del">-{cf.deletions}</span>
                                    </span>
                                  </div>
                                );
                              })}
                            </div>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                </>
              )}
            </aside>
          ) : null}

          {/* Direction 5: Downstream Blast Radius Radar Dismissible Strip */}
          {activeBlastRadius ? (
            <div className="rwb-arch-trace-banner rwb-arch-blast-banner" data-view={viewMode} role="status">
              <span className="rwb-arch-blast-tag">波及</span>
              <span className="rwb-arch-trace-chain">{activeBlastRadius.summary.replace(/^波及\s*/u, '')}</span>
              <button
                type="button"
                className="rwb-arch-strip-btn"
                aria-label="清除波及雷达"
                onClick={() => setBlastSourceNodeId(null)}
              >
                ×
              </button>
            </div>
          ) : null}

          {/* Floating Bottom-Center End-to-End Trace Spotlight Strip */}
          {activeTrace && !activeBlastRadius ? (
            <div className="rwb-arch-trace-banner" data-view={viewMode} role="status">
              <span className="rwb-arch-trace-chain">{activeTrace.chainSummary}</span>
              <button
                type="button"
                className="rwb-arch-strip-btn"
                aria-label="清除追踪"
                onClick={() => setTraceAnchorNodeId(null)}
              >
                ×
              </button>
            </div>
          ) : null}

          {/* Contextual Diff Summary Strip (ONLY visible when user clicks 变更 +N) */}
          {diffCompareActive && zoomLevel !== 'internal' ? (
            <aside className="rwb-arch-diff-strip" aria-label="变更">
              <div className="rwb-arch-diff-strip-head">
                <span className="rwb-arch-diff-strip-title">
                  <span>{diff.baselineGitHead || '基线'}</span>
                </span>
                <span className="rwb-arch-diff-strip-actions">
                  {diff.hasChanges ? (
                    <button type="button" className="rwb-arch-strip-btn" onClick={handleSaveBaseline}>
                      确认
                    </button>
                  ) : null}
                  <button
                    type="button"
                    className="rwb-arch-strip-btn"
                    aria-label="关闭"
                    onClick={() => setDiffCompareActive(false)}
                  >
                    <ShellIcon name="close" />
                  </button>
                </span>
              </div>
              {diffSummaryItems.length === 0 ? (
                <p className="rwb-muted-sm">无变更</p>
              ) : (
                <div className="rwb-arch-diff-list">
                  {diffSummaryItems.map((item) => (
                    <button
                      key={`${item.kind}-${item.id}`}
                      type="button"
                      className="rwb-arch-diff-row"
                      onClick={() => {
                        if (item.kind === 'added_edge') {
                          setSelectedEdgeId(item.id);
                        } else if (item.kind !== 'removed_node' && nodeMap.has(item.id)) {
                          void openModuleDrilldown(item.id);
                        }
                      }}
                    >
                      <span className="rwb-arch-diff-kind" data-kind={item.kind}>
                        {item.kind === 'added_node'
                          ? '新增'
                          : item.kind === 'removed_node'
                            ? '移除'
                            : item.kind === 'added_edge'
                              ? '新边'
                              : '变更'}
                      </span>
                      <span className="rwb-arch-diff-row-title">{item.title}</span>
                      <span className="rwb-arch-diff-row-detail">{item.detail}</span>
                    </button>
                  ))}
                </div>
              )}
            </aside>
          ) : null}

          {/* Real-Time Chinese Journey / Replay Readout (2D, appears ONLY during active SSE pulse or timeline replay) */}
          {viewMode === '2d' && activeJourneyNotice && !activeTrace && !activeBlastRadius ? (
            <div className="rwb-arch-journey-pill" data-tone={activeJourneyNotice.tone} role="status">
              <span className="rwb-arch-journey-label">
                {activeJourneyNotice.label}
                {activeJourneyNotice.failed
                  ? ' · 失败'
                  : typeof activeJourneyNotice.durationMs === 'number'
                    ? ` · ${formatDurationCompact(activeJourneyNotice.durationMs)}`
                    : ''}
              </span>
            </div>
          ) : null}

          {/* Main Studio Canvas: 3D Isometric Workshop OR 2D Precision Topology with Gesture Pan/Zoom */}
          {viewMode === '3d' ? (
            <Architecture3DCanvas
              topology={activeTopology}
              visibleEdges={visibleEdges}
              selectedNodeId={selectedNodeId}
              hoveredNodeId={hoveredNodeId}
              demoActiveNodeId={null}
              demoVisitedNodeIds={EMPTY_ID_SET}
              demoVisitedEdgeIds={EMPTY_ID_SET}
              diffAddedNodeIds={displayAddedNodeIds}
              diffChangedNodeIds={displayChangedNodeIds}
              liveSignalsRef={liveSignalsRef}
              liveNodeHitIds={liveNodeHitIds}
              onHoverNode={setHoveredNodeId}
              onSelectNode={handleNodeActivate}
              onDrillDownNode={zoomLevel === 'internal' ? undefined : handleNodeActivate}
              onInspectNode={
                zoomLevel === 'internal'
                  ? undefined
                  : (id) => {
                      setSelectedNodeId(null);
                      setSelectedGateId(null);
                      setPinDraftTarget(null);
                      setActivePinId(null);
                      setPeekRootNodeId((prev) => (prev === id ? null : id));
                    }
              }
              onContextPinTarget={({ targetType, targetId, targetTitle, clientX, clientY }) => {
                setSelectedNodeId(null);
                setSelectedGateId(null);
                setPeekRootNodeId(null);
                setActivePinId(null);
                setHoveredGateInfo(null);
                setPinDraftTarget({ targetType, targetId, targetTitle });
                setPinDraftText('');
                setPopoverAnchor(computeStageAnchor(clientX, clientY, 296, 196));
              }}
              pipeGates={pipeGates}
              selectedGateId={selectedGateId}
              onHoverGate={setHoveredGateInfo}
              onSelectGate={(gateId, anchor) => {
                const rawPos =
                  anchor ?? (hoveredGateInfo && hoveredGateInfo.gateId === gateId ? hoveredGateInfo : null);
                const stageW = stageWrapRef.current?.clientWidth || 900;
                const stageH = stageWrapRef.current?.clientHeight || 560;
                const anchorPos = rawPos
                  ? {
                      x: Math.max(12, Math.min(stageW - 296, rawPos.x + 12)),
                      y: Math.max(38, Math.min(stageH - 196, rawPos.y + 8)),
                    }
                  : null;
                setHoveredGateInfo(null);
                setSelectedNodeId(null);
                setPeekRootNodeId(null);
                setSelectedEdgeId(null);
                setPinDraftTarget(null);
                setActivePinId(null);
                setSelectedGateId((prev) => (prev === gateId ? null : gateId));
                setPopoverAnchor(anchorPos);
              }}
              diffCompareActive={diffCompareActive}
              diffAddedEdgeIds={displayAddedEdgeIds}
              pins={unresolvedPins}
              pinMode={false}
              onPinTarget={openPinComposer}
              activeJourneyNotice={activeJourneyNotice}
              traceNodeIds={activeTrace?.nodeIds ?? hoveredTickNodeSet}
              traceEdgeIds={activeTrace?.edgeIds ?? hoveredTickEdgeSet}
              liveBrief={liveBrief}
              linkedHoverNodeId={linkedHoverNodeId}
              blastRadius={activeBlastRadius}
              commitHighlightIds={activeCommitHighlightIds}
              slowEdges={liveBrief.slow_edges}
              resetNonce={reset3DNonce}
              onCameraDirtyChange={setDirty3D}
            />
          ) : (
            <div
              className="rwb-arch-viewport"
              data-view-mode="2d"
              data-panning={isPanning ? 'true' : undefined}
              onMouseLeave={() => setHoveredLayerId(null)}
              onPointerDown={handleStagePointerDown}
              onPointerMove={handleStagePointerMove}
              onPointerUp={handleStagePointerUp}
              onPointerCancel={handleStagePointerUp}
              onDoubleClick={handleStageDoubleClick}
              onWheel={handleStageWheel}
            >
              <div
                className="rwb-arch-pan-stage"
                style={{
                  transform: `translate3d(${panZoom.x}px, ${panZoom.y}px, 0) scale(${panZoom.scale})`,
                }}
              >
                <div
                  key={`${zoomLevel}:${drillModuleId || 'root'}`}
                  ref={boardInnerRef}
                  className="rwb-arch-board-inner"
                  data-zoom-transition={zoomTransition || undefined}
                >
                  <svg
                    className="rwb-arch-svg-layer"
                    width={boardSize.width + 48}
                    height={boardSize.height + 16}
                    aria-hidden="false"
                  >
                    <defs>
                      <marker
                        id="rwb-arrow-default"
                        viewBox="0 0 8 8"
                        refX="6.5"
                        refY="4"
                        markerWidth="5.5"
                        markerHeight="5.5"
                        orient="auto-start-reverse"
                      >
                        <path d="M 1 1.4 L 6.8 4 L 1 6.6 z" className="rwb-arch-marker-default" />
                      </marker>
                      <marker
                        id="rwb-arrow-accent"
                        viewBox="0 0 8 8"
                        refX="6.5"
                        refY="4"
                        markerWidth="6"
                        markerHeight="6"
                        orient="auto-start-reverse"
                      >
                        <path d="M 1 1.4 L 6.8 4 L 1 6.6 z" className="rwb-arch-marker-accent" />
                      </marker>
                      <marker
                        id="rwb-arrow-rsi"
                        viewBox="0 0 8 8"
                        refX="6.5"
                        refY="4"
                        markerWidth="6"
                        markerHeight="6"
                        orient="auto-start-reverse"
                      >
                        <path d="M 1 1.4 L 6.8 4 L 1 6.6 z" className="rwb-arch-marker-rsi" />
                      </marker>
                      <marker
                        id="rwb-arrow-diff"
                        viewBox="0 0 8 8"
                        refX="6.5"
                        refY="4"
                        markerWidth="6"
                        markerHeight="6"
                        orient="auto-start-reverse"
                      >
                        <path d="M 1 1.4 L 6.8 4 L 1 6.6 z" className="rwb-arch-marker-diff" />
                      </marker>
                      <marker
                        id="rwb-arrow-blast"
                        viewBox="0 0 8 8"
                        refX="6.5"
                        refY="4"
                        markerWidth="6"
                        markerHeight="6"
                        orient="auto-start-reverse"
                      >
                        <path d="M 1 1.4 L 6.8 4 L 1 6.6 z" className="rwb-arch-marker-blast" />
                      </marker>
                    </defs>

                    {/* Direction 5: Bundled Collector Trunks + Underpass Halo Bridge Breaks */}
                    {orderedConduits.map((conduit) => {
                      const channel = getEdgeChannel(conduit.edge);
                      const isBlastEdge = Boolean(activeBlastRadius && activeBlastRadius.edgeIds.has(conduit.edge.id));
                      const isCommitEdge = Boolean(
                        !hasActiveFocus &&
                          activeCommitHighlightIds &&
                          activeCommitHighlightIds.has(conduit.edge.source) &&
                          activeCommitHighlightIds.has(conduit.edge.target),
                      );
                      const isHighlighted = highlightedEdgeIds.has(conduit.edge.id) || isCommitEdge;
                      const isLinked = !hasActiveFocus && linkedEdgeIds.has(conduit.edge.id);
                      const isLiveHot = liveHotEdgeIds.has(conduit.edge.id);
                      const isDimmed =
                        (hasActiveFocus && !isHighlighted && !isLiveHot) ||
                        (!hasActiveFocus && Boolean(activeCommitHighlightIds) && !isCommitEdge && !isLiveHot);
                      const diffState =
                        displayAddedEdgeIds.has(conduit.edge.id) || (diffCompareActive && diff.addedEdgeIds.has(conduit.edge.id))
                          ? 'added'
                          : undefined;
                      const markerId =
                        isBlastEdge
                          ? 'url(#rwb-arrow-blast)'
                          : isLiveHot || channel === 'rsi'
                            ? 'url(#rwb-arrow-rsi)'
                            : diffState
                              ? 'url(#rwb-arrow-diff)'
                              : isHighlighted || isLinked
                                ? 'url(#rwb-arrow-accent)'
                                : 'url(#rwb-arrow-default)';

                      const srcTitle = nodeMap.get(conduit.edge.source)?.short_title || conduit.edge.source;
                      const dstTitle = nodeMap.get(conduit.edge.target)?.short_title || conduit.edge.target;
                      const edgeDisplayTitle = `${srcTitle} → ${dstTitle}`;
                      const showCasing = (channel === 'data' || channel === 'rsi') && conduit.edge.kind !== 'code_import';
                      const showHaloBreak = (channel === 'data' || channel === 'rsi') && conduit.edge.kind !== 'code_import' && !isDimmed;

                      return (
                        <g key={conduit.edge.id}>
                          {showHaloBreak ? (
                            <path className="rwb-arch-edge-halo" d={conduit.d} />
                          ) : null}
                          {showCasing ? (
                            <path
                              className="rwb-arch-edge-casing"
                              d={conduit.d}
                              data-channel={channel}
                              data-blast={isBlastEdge ? 'true' : undefined}
                              data-highlighted={isHighlighted || isLinked ? 'true' : undefined}
                              data-dimmed={isDimmed ? 'true' : undefined}
                            />
                          ) : null}
                          <path
                            className="rwb-arch-edge-path"
                            d={conduit.d}
                            markerEnd={markerId}
                            data-kind={conduit.edge.kind}
                            data-channel={channel}
                            data-blast={isBlastEdge ? 'true' : undefined}
                            data-highlighted={isHighlighted ? 'true' : undefined}
                            data-hover-spotlight={Boolean(hoveredNodeId && isHighlighted) ? 'true' : undefined}
                            data-linked-hover={isLinked ? 'true' : undefined}
                            data-live-pulse={isLiveHot ? 'true' : undefined}
                            data-dimmed={isDimmed ? 'true' : undefined}
                            data-diff={diffState}
                          />
                          <path
                            className="rwb-arch-edge-hit"
                            d={conduit.d}
                            onClick={() => {
                              setSelectedGateId(null);
                              setSelectedEdgeId((prev) => (prev === conduit.edge.id ? null : conduit.edge.id));
                            }}
                            onContextMenu={(ev) => {
                              ev.preventDefault();
                              openPinComposer(
                                {
                                  targetType: 'edge',
                                  targetId: conduit.edge.id,
                                  targetTitle: edgeDisplayTitle,
                                },
                                { x: ev.clientX, y: ev.clientY },
                              );
                            }}
                          >
                            <title>{`${edgeDisplayTitle} · ${conduit.edge.label} (${channel}) · 右键插钉`}</title>
                          </path>
                        </g>
                      );
                    })}

                    {/* Architectural T-Junction Crosshair Ticks (ignite along active pulse path!) */}
                    {trunkJunctions.length > 0 ? (
                      <g className="rwb-arch-trunk-junctions" aria-hidden="true">
                        {trunkJunctions.map((pt, jIdx) => {
                          const lit = litTrunkYs.has(Math.round(pt.y));
                          return (
                            <path
                              key={`tj-${jIdx}`}
                              className="rwb-arch-trunk-tick"
                              data-lit={lit ? 'true' : undefined}
                              d={`M ${(pt.x - 2.5).toFixed(1)} ${pt.y.toFixed(1)} L ${(pt.x + 2.5).toFixed(1)} ${pt.y.toFixed(1)} M ${pt.x.toFixed(1)} ${(pt.y - 2.5).toFixed(1)} L ${pt.x.toFixed(1)} ${(pt.y + 2.5).toFixed(1)}`}
                            />
                          );
                        })}
                      </g>
                    ) : null}

                    {/* Pure-SVG 0.00px Liquid Fiber-Optic Signal Pulse Waves + Source/Target Port Ignition (ZERO idle!) */}
                    {liveSignalsRef.current.length > 0 || arrivalRipplesRef.current.length > 0 ? (
                      <g className="rwb-arch-pulse-layer" aria-hidden="true">
                        {liveSignalsRef.current.map((sig) => {
                          const forwardConduit = conduitByPair.get(`${sig.sourceId}__${sig.targetId}`);
                          const reverseConduit = forwardConduit ? undefined : conduitByPair.get(`${sig.targetId}__${sig.sourceId}`);
                          const conduit = forwardConduit ?? reverseConduit;
                          if (!conduit) return null;
                          const reversed = Boolean(!forwardConduit && reverseConduit);
                          const tone =
                            sig.failed || sig.tone === 'danger' ? 'danger' : sig.tone === 'warning' ? 'warning' : 'success';
                          const headPos = reversed ? (1 - sig.t) * 100 : sig.t * 100;
                          const sheathOffset = reversed ? -headPos : 24 - headPos;
                          const coreOffset = reversed ? -headPos : 14 - headPos;
                          const faultPt = sig.failed && sig.t >= 0.92 ? evalPolyline(conduit, reversed ? 0.08 : 0.92) : null;
                          const faultPhase = (svgPulseTick % 32) / 32;
                          const sourcePort = reversed
                            ? conduit.points[conduit.points.length - 1]
                            : conduit.points[0];
                          const showSourceIgnition = sig.t < 0.18 && Boolean(sourcePort);
                          const ignitionFrac = sig.t / 0.18;

                          return (
                            <g key={sig.id}>
                              {showSourceIgnition && sourcePort ? (
                                <circle
                                  className="rwb-arch-ignition-ring"
                                  data-tone={tone}
                                  cx={sourcePort.x}
                                  cy={sourcePort.y}
                                  r={3.5 + ignitionFrac * 11}
                                  opacity={(1 - ignitionFrac) * 0.82}
                                />
                              ) : null}
                              <path
                                className="rwb-arch-pulse-sheath"
                                data-tone={tone}
                                d={conduit.d}
                                pathLength={100}
                                strokeDasharray="24 130"
                                strokeDashoffset={sheathOffset}
                              />
                              <path
                                className="rwb-arch-pulse-core"
                                data-tone={tone}
                                d={conduit.d}
                                pathLength={100}
                                strokeDasharray="14 130"
                                strokeDashoffset={coreOffset}
                              />
                              <path
                                className="rwb-arch-pulse-head"
                                data-tone={tone}
                                d={conduit.d}
                                pathLength={100}
                                strokeDasharray="0.2 130"
                                strokeDashoffset={-headPos}
                              />
                              <path
                                className="rwb-arch-pulse-spark"
                                d={conduit.d}
                                pathLength={100}
                                strokeDasharray="0.15 130"
                                strokeDashoffset={-headPos}
                              />
                              {faultPt ? (
                                <circle
                                  className="rwb-arch-fault-ring"
                                  cx={faultPt.x}
                                  cy={faultPt.y}
                                  r={5 + faultPhase * 14}
                                  opacity={(1 - faultPhase) * 0.85}
                                />
                              ) : null}
                            </g>
                          );
                        })}

                        {arrivalRipplesRef.current.map((rip, idx) => {
                          const box = anchors[rip.nodeId];
                          if (!box) return null;
                          const p = rip.age / rip.maxAge;
                          return (
                            <circle
                              key={`rip-${rip.nodeId}-${idx}`}
                              className="rwb-arch-arrival-ripple"
                              data-tone={rip.tone}
                              cx={box.cx}
                              cy={box.cy}
                              r={14 + p * 32}
                              opacity={(1 - p) * 0.52}
                            />
                          );
                        })}
                      </g>
                    ) : null}

                    {/* Direction 4: Port-Integrated Pipe Flange Valves (mounted cleanly at the gated pod's port neck!) */}
                    {pipeGates.map((gate) => {
                      const conduit = conduitById.get(gate.edgeId);
                      if (!conduit) return null;
                      const pos = getPortMountedValveAnchor(conduit, gate.nodeId);
                      const isSel = selectedGateId === gate.id;
                      const gatePins = indexedVisiblePins.filter(
                        (p) => p.pin.targetType === 'gate' && p.pin.targetId === gate.id,
                      );

                      return (
                        <g key={gate.id}>
                          {pos.tapX !== null ? (
                            <line
                              className="rwb-arch-valve-tap"
                              x1={pos.tapX.toFixed(1)}
                              y1={pos.y.toFixed(1)}
                              x2={(pos.x - 5.5).toFixed(1)}
                              y2={pos.y.toFixed(1)}
                            />
                          ) : null}
                          <g
                            className="rwb-arch-valve"
                            data-gate-id={gate.id}
                            data-gate-type={gate.gateType}
                            data-selected={isSel ? 'true' : undefined}
                            role="button"
                            tabIndex={0}
                            aria-label={`${gate.title} · ${gate.statusLabel}`}
                            transform={`translate(${pos.x.toFixed(1)}, ${pos.y.toFixed(1)})`}
                            onMouseEnter={(ev) => {
                              const rect = stageWrapRef.current?.getBoundingClientRect();
                              if (rect) {
                                setHoveredGateInfo({
                                  gateId: gate.id,
                                  x: ev.clientX - rect.left,
                                  y: ev.clientY - rect.top,
                                });
                              }
                            }}
                            onMouseLeave={() => {
                              setHoveredGateInfo((prev) => (prev?.gateId === gate.id ? null : prev));
                            }}
                            onClick={(ev) => {
                              ev.stopPropagation();
                              setHoveredGateInfo(null);
                              setSelectedNodeId(null);
                              setPeekRootNodeId(null);
                              setSelectedEdgeId(null);
                              setPinDraftTarget(null);
                              setActivePinId(null);
                              if (selectedGateId === gate.id) {
                                setSelectedGateId(null);
                                setPopoverAnchor(null);
                              } else {
                                setSelectedGateId(gate.id);
                                setPopoverAnchor(computeStageAnchor(ev.clientX, ev.clientY, 280, 176));
                              }
                            }}
                            onContextMenu={(ev) => {
                              ev.preventDefault();
                              ev.stopPropagation();
                              setHoveredGateInfo(null);
                              openPinComposer(
                                {
                                  targetType: 'gate',
                                  targetId: gate.id,
                                  targetTitle: `${gate.title} 闸门`,
                                },
                                { x: ev.clientX, y: ev.clientY },
                              );
                            }}
                            onKeyDown={(ev) => {
                              if (ev.key === 'Enter' || ev.key === ' ') {
                                ev.preventDefault();
                                setHoveredGateInfo(null);
                                setSelectedNodeId(null);
                                setSelectedGateId(gate.id);
                                setPopoverAnchor(null);
                              }
                            }}
                          >
                            <circle r="13" fill="transparent" />
                            <polygon className="rwb-arch-valve-diamond" points="0,-5.8 5.8,0 0,5.8 -5.8,0" />
                            {gate.gateType === 'blocked' ? (
                              <>
                                <line className="rwb-arch-valve-glyph" x1="-2.5" y1="-2.5" x2="2.5" y2="2.5" />
                                <line className="rwb-arch-valve-glyph" x1="2.5" y1="-2.5" x2="-2.5" y2="2.5" />
                              </>
                            ) : (
                              <line className="rwb-arch-valve-glyph" x1="-3.1" y1="0" x2="3.1" y2="0" />
                            )}
                          </g>

                          {gatePins.map(({ pin, num }, pIdx) => (
                            <g
                              key={pin.id}
                              className="rwb-arch-svg-pin"
                              role="button"
                              tabIndex={0}
                              aria-label={`图钉 #${num}：${pin.question}`}
                              transform={`translate(${(pos.x + 12 + pIdx * 14).toFixed(1)}, ${(pos.y - 11).toFixed(1)})`}
                              onClick={(ev) => {
                                ev.stopPropagation();
                                setPinDraftTarget(null);
                                setSelectedGateId(null);
                                setActivePinId(pin.id);
                                setPopoverAnchor(computeStageAnchor(ev.clientX, ev.clientY, 296, 200));
                              }}
                            >
                              <title>{`图钉 #${num}：${pin.question}`}</title>
                              <circle className="rwb-arch-svg-pin-bg" r="7.5" />
                              <text className="rwb-arch-svg-pin-num" y="0.5">
                                {num}
                              </text>
                            </g>
                          ))}
                        </g>
                      );
                    })}

                    {/* Numbered SVG Pins anchored on conduits */}
                    {indexedVisiblePins
                      .filter((p) => p.pin.targetType === 'edge')
                      .map(({ pin, num }) => {
                        const conduit = conduitById.get(pin.targetId);
                        if (!conduit) return null;
                        const pos = getConduitMidAnchor(conduit);
                        return (
                          <g
                            key={pin.id}
                            className="rwb-arch-svg-pin"
                            role="button"
                            tabIndex={0}
                            aria-label={`管线图钉 #${num}：${pin.question}`}
                            transform={`translate(${pos.x.toFixed(1)}, ${(pos.y - 12).toFixed(1)})`}
                            onClick={(ev) => {
                              ev.stopPropagation();
                              setActivePinId(pin.id);
                            }}
                          >
                            <title>{`图钉 #${num}：${pin.question}`}</title>
                            <circle className="rwb-arch-svg-pin-bg" r="7.5" />
                            <text className="rwb-arch-svg-pin-num" y="0.5">
                              {num}
                            </text>
                          </g>
                        );
                      })}

                    {/* Direction 3: Slow-Link Latency Thermal Callouts (max_ms >= 2000) */}
                    {slowConduitCallouts.length > 0 ? (
                      <g className="rwb-arch-slow-callouts">
                        {slowConduitCallouts.map((callout) => (
                          <text
                            key={`slow-${callout.edgeId}`}
                            className="rwb-arch-slow-callout"
                            x={callout.x.toFixed(1)}
                            y={callout.y.toFixed(1)}
                            textAnchor={callout.anchor}
                          >
                            <title>{callout.tooltip}</title>
                            {callout.label}
                          </text>
                        ))}
                      </g>
                    ) : null}

                    {exteriorRsiLabel ? (
                      <text
                        className="rwb-arch-rsi-gutter-label"
                        x={exteriorRsiLabel.x}
                        y={exteriorRsiLabel.y}
                        textAnchor="middle"
                        transform={`rotate(90, ${exteriorRsiLabel.x}, ${exteriorRsiLabel.y})`}
                      >
                        RSI
                      </text>
                    ) : null}
                  </svg>

                  {/* Direction 3: Open Elevation Tiers + Compact 4.5rem Ruler + Tactile Live Module Pods */}
                  <div className="rwb-arch-layers" data-zoom={zoomLevel}>
                    {activeTopology.stages.map((stage) => {
                      const stageNodes = nodesByStage[stage.id] || [];
                      const layerFocused =
                        hoveredLayerId === stage.id ||
                        (focusNodeId ? nodeMap.get(focusNodeId)?.stage === stage.id : false);
                      const xrayDim = hasActiveFocus && !highlightedLayerIds.has(stage.id);
                      const compactLabel = COMPACT_STAGE_TITLES[stage.code] || stage.title.slice(0, 3);

                      return (
                        <section
                          key={stage.id}
                          className="rwb-arch-tier"
                          data-arch-stage={stage.id}
                          data-arch-layer-code={stage.code}
                          data-layer-focus={layerFocused ? 'true' : undefined}
                          data-xray-dim={xrayDim ? 'true' : undefined}
                          aria-label={`${stage.code} ${stage.title}`}
                          onMouseEnter={() => setHoveredLayerId(stage.id)}
                          onMouseLeave={() => setHoveredLayerId((prev) => (prev === stage.id ? null : prev))}
                        >
                          <div className="rwb-arch-tier-ruler" data-tooltip={`${stage.code} ${stage.title}：${stage.subtitle}`}>
                            <span className="rwb-arch-stage-code">{stage.code}</span>
                            <h3 className="rwb-arch-stage-title">{compactLabel}</h3>
                          </div>

                          <div
                            className="rwb-arch-tier-nodes"
                            data-cols={stageNodes.length}
                            style={{ '--tier-cols': Math.max(stageNodes.length, 1) } as CSSProperties}
                          >
                            {stageNodes.map((node) => {
                              const isRemovedGhost = removedNodeIdSet.has(node.id);
                              const isSelected =
                                selectedNodeId === node.id || (zoomLevel !== 'internal' && peekRootNodeId === node.id);
                              const blastRole = activeBlastRadius
                                ? activeBlastRadius.sourceNodeId === node.id
                                  ? 'source'
                                  : activeBlastRadius.directIds.has(node.id)
                                    ? 'direct'
                                    : activeBlastRadius.indirectIds.has(node.id)
                                      ? 'indirect'
                                      : undefined
                                : undefined;
                              const isCommitHit = Boolean(activeCommitHighlightIds?.has(node.id));
                              const isCommitDim = Boolean(
                                !hasActiveFocus && activeCommitHighlightIds && !isCommitHit && !isRemovedGhost,
                              );
                              const isTraceHit = Boolean(activeTrace && activeTrace.nodeIds.has(node.id));
                              const isTraceDim = Boolean(activeTrace && !activeTrace.nodeIds.has(node.id) && !isRemovedGhost);
                              const isDimmed =
                                (!activeTrace && hasActiveFocus && !highlightedNodeIds.has(node.id) && !isRemovedGhost) ||
                                isCommitDim;
                              const diffTag = isRemovedGhost
                                ? 'removed'
                                : displayAddedNodeIds.has(node.id)
                                  ? 'added'
                                  : displayChangedNodeIds.has(node.id)
                                    ? 'changed'
                                    : undefined;
                              const recentHit = resolvedLiveHits[node.id];
                              const isLiveHit = Boolean(recentHit);

                              const archetype = getNodeVisualArchetype(node);
                              const bespokeKind = getNodeBespokeKind(node);
                              const scale = getNodeVisualScale(node);
                              const gravity = getNodeGravityTier(node);
                              const healthRatio = extractNodeHealthRatio(node);
                              const isLinkedHover =
                                !hasActiveFocus &&
                                (linkedHoverNodeId === node.id || Boolean(hoveredTickNodeSet?.has(node.id)));
                              const pod = buildNodePodStatus(node, liveBrief);
                              const nodePins = indexedVisiblePins.filter(
                                (p) => p.pin.targetType === 'node' && p.pin.targetId === node.id,
                              );

                              const subTone =
                                isRemovedGhost
                                  ? 'danger'
                                  : recentHit?.failed || pod.state === 'blocked'
                                    ? 'danger'
                                    : pod.state === 'warning'
                                      ? 'warning'
                                      : isLiveHit || pod.state === 'running'
                                        ? 'success'
                                        : zoomLevel === 'internal' && healthRatio && healthRatio.tone !== 'neutral'
                                          ? healthRatio.tone
                                          : undefined;

                              const changeReasonHint =
                                diffCompareActive && diffTag === 'changed'
                                  ? diff.nodeChangeReasons[node.id]?.[0] || '已变更'
                                  : null;

                              const podSubtitle = changeReasonHint
                                ? changeReasonHint
                                : isRemovedGhost
                                  ? '已移除'
                                  : isLiveHit && recentHit?.label
                                    ? recentHit.label
                                    : pod.state !== 'idle' && pod.headline
                                      ? pod.headline
                                      : zoomLevel === 'internal' && healthRatio
                                        ? healthRatio.label
                                        : null;

                              return (
                                <div key={node.id} className="rwb-arch-pod-wrap">
                                  <button
                                    ref={(el) => {
                                      if (!isRemovedGhost) nodeRefs.current[node.id] = el;
                                    }}
                                    type="button"
                                    className="rwb-arch-pod"
                                    data-arch-node={node.id}
                                    data-archetype={archetype}
                                    data-bespoke-kind={bespokeKind}
                                    data-scale={scale}
                                    data-gravity={gravity}
                                    data-status={node.status}
                                    data-pod-state={isRemovedGhost ? 'blocked' : pod.state}
                                    data-selected={isSelected ? 'true' : undefined}
                                    data-linked-hover={isLinkedHover ? 'true' : undefined}
                                    data-trace-hit={isTraceHit ? 'true' : undefined}
                                    data-trace-dim={isTraceDim ? 'true' : undefined}
                                    data-blast={blastRole}
                                    data-commit-hit={isCommitHit ? 'true' : undefined}
                                    data-live-hit={isLiveHit ? 'true' : undefined}
                                    data-drilling={drillingNodeId === node.id ? 'true' : undefined}
                                    data-dimmed={isDimmed ? 'true' : undefined}
                                    data-diff={diffTag}
                                    data-tooltip={
                                      isRemovedGhost
                                        ? `${node.title} · 已移除`
                                        : zoomLevel === 'internal'
                                          ? `${node.title} · ${node.summary}`
                                          : `${node.title} · ${pod.roleHint}`
                                    }
                                    onMouseEnter={() => {
                                      if (!isRemovedGhost) setHoveredNodeId(node.id);
                                    }}
                                    onMouseLeave={() => setHoveredNodeId((prev) => (prev === node.id ? null : prev))}
                                    onClick={() => {
                                      if (isRemovedGhost) return;
                                      handleNodeActivate(node.id);
                                    }}
                                    onContextMenu={(ev) => {
                                      if (isRemovedGhost) return;
                                      ev.preventDefault();
                                      openPinComposer(
                                        {
                                          targetType: 'node',
                                          targetId: node.id,
                                          targetTitle: node.title,
                                        },
                                        { x: ev.clientX, y: ev.clientY },
                                      );
                                    }}
                                  >
                                    <span className="rwb-arch-pod-lockup">
                                      <span className="rwb-arch-pod-glyph" aria-hidden="true">
                                        <ModuleEmblem kind={bespokeKind} gravity={gravity} />
                                      </span>
                                      <span className="rwb-arch-pod-copy">
                                        <span className="rwb-arch-pod-head">
                                          <span className="rwb-arch-pod-title">{node.short_title}</span>
                                          {isLiveHit && recentHit?.durationMs != null ? (
                                            <span className="rwb-arch-latency-pill">{Math.round(recentHit.durationMs)}ms</span>
                                          ) : diffTag === 'removed' ? (
                                            <span className="rwb-arch-pod-tag" data-tone="danger">移除</span>
                                          ) : diffTag === 'added' ? (
                                            <span className="rwb-arch-pod-tag" data-tone="success">新增</span>
                                          ) : diffTag === 'changed' ? (
                                            <span className="rwb-arch-pod-tag" data-tone="warning">变更</span>
                                          ) : null}
                                        </span>
                                        {podSubtitle ? (
                                          <span className="rwb-arch-pod-sub" data-tone={subTone}>
                                            {podSubtitle}
                                          </span>
                                        ) : null}
                                      </span>
                                    </span>
                                  </button>

                                  {zoomLevel !== 'internal' && !isRemovedGhost ? (
                                    <button
                                      type="button"
                                      className="rwb-arch-pod-info-btn"
                                      data-active={peekRootNodeId === node.id ? 'true' : undefined}
                                      aria-label={`查看 ${node.short_title} 详情`}
                                      onClick={(ev) => {
                                        ev.stopPropagation();
                                        setSelectedGateId(null);
                                        setPinDraftTarget(null);
                                        setActivePinId(null);
                                        setPopoverAnchor(null);
                                        setPeekRootNodeId((prev) => (prev === node.id ? null : node.id));
                                      }}
                                    >
                                      <svg
                                        viewBox="0 0 16 16"
                                        fill="none"
                                        stroke="currentColor"
                                        strokeWidth="1.4"
                                        strokeLinecap="round"
                                        strokeLinejoin="round"
                                        aria-hidden="true"
                                      >
                                        <circle cx="8" cy="8" r="6" />
                                        <path d="M8 7.2v3.6M8 5.2h.01" />
                                      </svg>
                                    </button>
                                  ) : null}

                                  {nodePins.length > 0 ? (
                                    <span className="rwb-arch-node-pin-stack">
                                      {nodePins.map(({ pin, num }) => (
                                        <button
                                          key={pin.id}
                                          type="button"
                                          className="rwb-arch-pin-flag"
                                          aria-label={`查看图钉 #${num}：${pin.question}`}
                                          data-tooltip={`图钉 #${num}：${pin.question}`}
                                          onClick={(ev) => {
                                            ev.stopPropagation();
                                            setPinDraftTarget(null);
                                            setSelectedGateId(null);
                                            setActivePinId(pin.id);
                                            setPopoverAnchor(computeStageAnchor(ev.clientX, ev.clientY, 296, 200));
                                          }}
                                        >
                                          {num}
                                        </button>
                                      ))}
                                    </span>
                                  ) : null}
                                </div>
                              );
                            })}
                          </div>
                        </section>
                      );
                    })}
                  </div>

                  {/* Direction 1: Crisp 4px × 4px Hardware Port Terminal Solder Pads on exact 1px pod edges */}
                  {portTerminals.length > 0 ? (
                    <svg
                      className="rwb-arch-port-layer"
                      width={boardSize.width + 48}
                      height={boardSize.height + 16}
                      aria-hidden="true"
                    >
                      {portTerminals.map((pad) => {
                        const padHit = resolvedLiveHits[pad.nodeId];
                        const padHasLiveEdge = pad.edgeIds.some((eid) => liveHotEdgeIds.has(eid));
                        const padHasHighlightEdge = pad.edgeIds.some((eid) => highlightedEdgeIds.has(eid));
                        const padHasLinkedEdge = !hasActiveFocus && pad.edgeIds.some((eid) => linkedEdgeIds.has(eid));
                        const isPadBlastDanger = Boolean(
                          activeBlastRadius &&
                            (activeBlastRadius.sourceNodeId === pad.nodeId || activeBlastRadius.directIds.has(pad.nodeId)),
                        );
                        const isPadNodeActive =
                          hoveredNodeId === pad.nodeId ||
                          selectedNodeId === pad.nodeId ||
                          linkedHoverNodeId === pad.nodeId ||
                          Boolean(activeTrace?.nodeIds.has(pad.nodeId)) ||
                          Boolean(activeCommitHighlightIds?.has(pad.nodeId));

                        let padState: 'danger' | 'sage' | 'cobalt' | 'dim' | undefined;
                        if (isPadBlastDanger || padHit?.failed) {
                          padState = 'danger';
                        } else if (padHasLiveEdge || Boolean(padHit)) {
                          padState = 'sage';
                        } else if (isPadNodeActive || padHasHighlightEdge || padHasLinkedEdge) {
                          padState = 'cobalt';
                        } else if (hasActiveFocus || Boolean(activeCommitHighlightIds)) {
                          padState = 'dim';
                        }

                        return (
                          <rect
                            key={pad.key}
                            className="rwb-arch-port-pad"
                            data-state={padState}
                            x={(pad.x - 2).toFixed(1)}
                            y={(pad.y - 2).toFixed(1)}
                            width="4"
                            height="4"
                          />
                        );
                      })}
                    </svg>
                  ) : null}
                </div>
              </div>
            </div>
          )}

          {/* Item 6 + Direction 4 + v27: Real-Only Bottom Activity Timeline (`-15m` … `实时`, shared across BOTH 2D & 3D!) */}
          {activityTicks.length > 0 ? (
            <div className="rwb-arch-timeline" role="region" aria-label="实时活动时间刻度">
              <span className="rwb-arch-timeline-label" aria-hidden="true">-15m</span>
              <div className="rwb-arch-timeline-track">
                <span className="rwb-arch-timeline-rail" aria-hidden="true" />
                {activityTicks.map((tick, idx) => {
                  const pct =
                    activityTicks.length <= 1
                      ? 50
                      : 3 + (idx / (activityTicks.length - 1)) * 94;
                  const dur = typeof tick.duration_ms === 'number' ? tick.duration_ms : 0;
                  const hRem = Math.max(0.25, Math.min(0.75, 0.25 + (Math.min(dur, 3000) / 3000) * 0.5));
                  const timeStr = formatShortTime(tick.at).slice(0, 5);
                  const durStr =
                    typeof tick.duration_ms === 'number' ? ` · ${formatDurationCompact(tick.duration_ms)}` : '';
                  const tickHops =
                    Array.isArray(tick.hops) && tick.hops.length >= 2
                      ? tick.hops
                      : tick.node_id
                        ? [tick.node_id]
                        : [];
                  const hopSummary = tickHops
                    .map((id) => fullNodeMap.get(id)?.short_title || nodeMap.get(id)?.short_title || id)
                    .join(' → ');
                  const tip = `${timeStr ? `${timeStr} ` : ''}${tick.label}${hopSummary ? ` · ${hopSummary}` : ''}${durStr} · 点击回放`;
                  return (
                    <button
                      key={tick.id}
                      type="button"
                      className="rwb-arch-timeline-tick"
                      data-tone={tick.tone}
                      data-replaying={activeReplayTickId === tick.id ? 'true' : undefined}
                      data-tooltip={tip}
                      aria-label={tip}
                      style={{ left: `${pct.toFixed(2)}%`, height: `${hRem.toFixed(3)}rem` }}
                      onMouseEnter={() => {
                        if (tick.node_id) setLinkedHoverNodeId(tick.node_id);
                        if (tickHops.length > 0) setHoveredTickHops(tickHops);
                      }}
                      onMouseLeave={() => {
                        setLinkedHoverNodeId((prev) => (prev === tick.node_id ? null : prev));
                        setHoveredTickHops(null);
                      }}
                      onClick={(ev) => {
                        ev.stopPropagation();
                        launchTickReplay(tick);
                      }}
                    />
                  );
                })}
              </div>
              <span className="rwb-arch-timeline-label" aria-hidden="true">实时</span>
            </div>
          ) : null}

          {/* v24: Crisp Hover Explanation Card for 2D & 3D Diamond Valves (ZERO blur, pointer-events: none) */}
          {hoveredGate && hoveredGateInfo && !selectedGateId ? (() => {
            const stageW = stageWrapRef.current?.clientWidth || 900;
            const stageH = stageWrapRef.current?.clientHeight || 560;
            const tipW = 248;
            const tipH = 84;
            const left = Math.max(12, Math.min(stageW - tipW - 12, hoveredGateInfo.x + 14));
            const top = Math.max(40, Math.min(stageH - tipH - 12, hoveredGateInfo.y - 12));
            return (
              <div
                className="rwb-arch-valve-tooltip"
                role="tooltip"
                style={{ left: `${left.toFixed(0)}px`, top: `${top.toFixed(0)}px` }}
              >
                <div className="rwb-arch-valve-tip-head">
                  <span className="rwb-arch-valve-tip-title">{hoveredGate.title}</span>
                  <span
                    className="rwb-arch-pop-status"
                    data-tone={hoveredGate.gateType === 'blocked' ? 'danger' : 'warning'}
                  >
                    {hoveredGate.statusLabel}
                  </span>
                </div>
                <p className="rwb-arch-valve-tip-reason">{hoveredGate.reason}</p>
                <span className="rwb-arch-valve-tip-hint">点击查看解锁方案</span>
              </div>
            );
          })() : null}

          {/* Item 10: Anchored RSI Valve Micro-Popover (ZERO dark backdrop, ZERO blur, 3 crisp elements!) */}
          {selectedGate ? (
            <aside
              ref={floatingOverlayRef}
              className="rwb-arch-float-popover rwb-arch-valve-popover"
              role="dialog"
              aria-label={selectedGate.title}
              style={
                popoverAnchor
                  ? { left: `${popoverAnchor.x.toFixed(0)}px`, top: `${popoverAnchor.y.toFixed(0)}px` }
                  : undefined
              }
            >
              <div className="rwb-arch-pop-head">
                <span className="rwb-arch-pop-title">{selectedGate.title}</span>
                <span className="rwb-arch-pop-status" data-tone={selectedGate.gateType === 'blocked' ? 'danger' : 'warning'}>
                  {formatCompactStatus(selectedGate.statusLabel)}
                </span>
                <button
                  type="button"
                  className="rwb-arch-pop-close"
                  aria-label="关闭"
                  onClick={() => {
                    setSelectedGateId(null);
                    setPopoverAnchor(null);
                  }}
                >
                  ×
                </button>
              </div>
              <div className="rwb-arch-pop-row">
                <span className="rwb-arch-pop-k">卡点</span>
                <p className="rwb-arch-pop-v">{selectedGate.reason}</p>
              </div>
              {selectedGate.liveItems && selectedGate.liveItems.length > 0 ? (
                <div className="rwb-arch-pop-row">
                  <span className="rwb-arch-pop-k">当前阻塞 / 待审</span>
                  <div className="rwb-arch-pop-live-list">
                    {selectedGate.liveItems.slice(0, 3).map((li) => (
                      <div key={li.id} className="rwb-arch-pop-live-item">
                        {li.href ? (
                          <a
                            href={li.href}
                            className="rwb-arch-pop-live-link"
                            data-tooltip={li.title}
                            onClick={() => {
                              setSelectedGateId(null);
                              setPopoverAnchor(null);
                            }}
                          >
                            {li.title}
                          </a>
                        ) : (
                          <span className="rwb-arch-pop-live-title" data-tooltip={li.title}>
                            {li.title}
                          </span>
                        )}
                        <span
                          className="rwb-arch-pop-status"
                          data-tone={
                            li.severity === 'danger'
                              ? 'danger'
                              : li.severity === 'warning'
                                ? 'warning'
                                : li.severity === 'success'
                                  ? 'success'
                                  : undefined
                          }
                        >
                          {formatCompactStatus(li.status)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}
              <div className="rwb-arch-pop-row">
                <span className="rwb-arch-pop-k">解锁全自动</span>
                <p className="rwb-arch-pop-v">{selectedGate.unlockHint}</p>
              </div>
              <div className="rwb-arch-pop-foot">
                <button
                  type="button"
                  className="rwb-arch-mini-act"
                  data-active={blastSourceNodeId === selectedGate.nodeId ? 'true' : undefined}
                  onClick={() => activateBlastRadius(selectedGate.nodeId)}
                >
                  波及
                </button>
                {selectedGate.nodeId === 'datahub' ? (
                  <button
                    type="button"
                    className="rwb-arch-mini-act"
                    disabled={probing}
                    onClick={() => void handleTriggerRealProbe()}
                  >
                    {probing ? '…' : '复测'}
                  </button>
                ) : null}
                {selectedGateNode?.href ? (
                  <a
                    href={selectedGateNode.href}
                    className="rwb-arch-mini-act"
                    data-tone="primary"
                    onClick={() => {
                      setSelectedGateId(null);
                      setPopoverAnchor(null);
                    }}
                  >
                    处理 →
                  </a>
                ) : null}
                <button
                  type="button"
                  className="rwb-arch-mini-act"
                  onClick={() => handleAskGateInFinGPT(selectedGate)}
                >
                  AI
                </button>
              </div>
            </aside>
          ) : null}

          {/* Item 11: Figma-Style Pin Composer Popover (ZERO dark backdrop, ZERO blur!) */}
          {pinDraftTarget ? (
            <aside
              ref={floatingOverlayRef}
              className="rwb-arch-float-popover rwb-arch-pin-popover"
              role="dialog"
              aria-label={`批注 ${pinDraftTarget.targetTitle}`}
              style={
                popoverAnchor
                  ? { left: `${popoverAnchor.x.toFixed(0)}px`, top: `${popoverAnchor.y.toFixed(0)}px` }
                  : undefined
              }
            >
              <div className="rwb-arch-pop-head">
                <span className="rwb-arch-pop-title">{pinDraftTarget.targetTitle}</span>
                <span className="rwb-arch-pop-meta">{pinTargetLabel(pinDraftTarget.targetType)}</span>
                <button
                  type="button"
                  className="rwb-arch-pop-close"
                  aria-label="关闭"
                  onClick={() => {
                    setPinDraftTarget(null);
                    setPopoverAnchor(null);
                  }}
                >
                  ×
                </button>
              </div>
              <textarea
                className="rwb-arch-pop-textarea"
                aria-label="输入问题或整改要求"
                placeholder="写下疑问或整改指令…"
                value={pinDraftText}
                onChange={(e) => setPinDraftText(e.target.value)}
                onKeyDown={(e) => {
                  if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
                    e.preventDefault();
                    handleSaveNewPin();
                  }
                }}
              />
              <div className="rwb-arch-pop-chips">
                {PIN_QUICK_CHIPS.map((chip) => (
                  <button
                    key={chip}
                    type="button"
                    className="rwb-arch-chip-btn"
                    onClick={() => setPinDraftText(chip)}
                  >
                    {chip}
                  </button>
                ))}
              </div>
              <div className="rwb-arch-pop-foot">
                <button type="button" className="rwb-arch-mini-act" data-tone="primary" onClick={handleSaveNewPin}>
                  保存
                </button>
              </div>
            </aside>
          ) : null}

          {/* Item 11: Figma-Style Pin Detail Popover (ZERO dark backdrop, ZERO blur!) */}
          {activePin ? (
            <aside
              ref={floatingOverlayRef}
              className="rwb-arch-float-popover rwb-arch-pin-popover"
              role="dialog"
              aria-label={`图钉 ${activePin.targetTitle}`}
              style={
                popoverAnchor
                  ? { left: `${popoverAnchor.x.toFixed(0)}px`, top: `${popoverAnchor.y.toFixed(0)}px` }
                  : undefined
              }
            >
              <div className="rwb-arch-pop-head">
                <span className="rwb-arch-pop-title">{activePin.targetTitle}</span>
                <span className="rwb-arch-pop-status" data-tone={activePin.resolved ? 'success' : 'warning'}>
                  {activePin.resolved ? '已解' : '待办'}
                </span>
                <button
                  type="button"
                  className="rwb-arch-pop-close"
                  aria-label="删除图钉"
                  data-tooltip="删除"
                  onClick={() => {
                    handleDeletePin(activePin.id);
                    setPopoverAnchor(null);
                  }}
                >
                  ×
                </button>
              </div>
              <p className="rwb-arch-pop-question">{activePin.question}</p>
              <div className="rwb-arch-pop-foot">
                <button
                  type="button"
                  className="rwb-arch-mini-act"
                  data-tone="primary"
                  onClick={() => void handleCopyPinPrompt(activePin)}
                >
                  复制
                </button>
                <button
                  type="button"
                  className="rwb-arch-mini-act"
                  onClick={() => handleSendPinToFinGPT(activePin)}
                >
                  FinGPT
                </button>
                <button
                  type="button"
                  className="rwb-arch-mini-act"
                  onClick={() => {
                    handleTogglePinResolved(activePin.id);
                    setPopoverAnchor(null);
                  }}
                >
                  {activePin.resolved ? '重开' : '解决'}
                </button>
              </div>
            </aside>
          ) : null}

          {/* Item 9 + v20 + v26: Linear-Peek Content-Fitted Floating Side Sheet (Root Module OR Internal Leaf Sub-Module!) */}
          {sheetNode && sheetTopology ? (() => {
            const peekStatus = nodeStatusLabel(sheetNode.status);
            const peekStatsLine = [
              sheetNode.route_count > 0 ? `${sheetNode.route_count} 路由` : null,
              sheetNode.file_count > 0 ? `${sheetNode.file_count} 文件` : null,
              sheetNode.line_count > 0 ? `${sheetNode.line_count.toLocaleString()} 行` : null,
            ]
              .filter(Boolean)
              .join(' · ');

            const liveMetrics = (sheetNode.metrics || []).filter(
              (m) => m.label && m.value && !STATIC_PEEK_METRIC_LABELS.has(m.label.trim()),
            );
            const candidateEvents = [...liveEvents, ...(sheetTopology.recent_events || [])];
            const latestLiveEvent = candidateEvents.find(
              (ev) =>
                isBusinessLiveEvent(ev) &&
                (ev.node_id === sheetNode.id ||
                  ev.target_node_id === sheetNode.id ||
                  (!isRootSheet &&
                    drillModuleId &&
                    (ev.node_id === drillModuleId || ev.target_node_id === drillModuleId))),
            );
            const latestJourney = latestLiveEvent ? describeLiveOperation(latestLiveEvent, topology) : null;

            const seenFilePaths = new Set<string>();
            const realFiles: { path: string; lines: number | null }[] = [];
            for (const f of sheetNode.backend_files.slice(0, 6)) {
              if (!f.path || seenFilePaths.has(f.path)) continue;
              seenFilePaths.add(f.path);
              realFiles.push({ path: f.path, lines: f.lines });
            }
            const inlineSymbols: string[] = [];
            for (const fp of sheetNode.frontend_files) {
              if (!fp) continue;
              if (isLikelyFilePath(fp)) {
                if (!seenFilePaths.has(fp) && realFiles.length < 9) {
                  seenFilePaths.add(fp);
                  realFiles.push({ path: fp, lines: null });
                }
              } else if (!inlineSymbols.includes(fp)) {
                inlineSymbols.push(fp);
              }
            }
            const allRealPaths = realFiles.map((f) => f.path);

            const quickAskChips: readonly { label: string; prompt: string }[] = [
              {
                label: '解释职责',
                prompt: `请结合源码解释「${sheetNode.title}」的职责边界与关键输入输出。`,
              },
              {
                label: '排查风险',
                prompt: `请检查「${sheetNode.title}」当前存在的边界风险、异常点或耦合隐患。`,
              },
              {
                label: '推进全自动',
                prompt: `如何将「${sheetNode.title}」推进到更高的 RSI 全自动化水平？`,
              },
            ];

            return (
              <aside
                ref={floatingOverlayRef}
                className="rwb-arch-peek-sheet"
                role="dialog"
                aria-label={sheetNode.title}
                data-rwb-arch-inspector={sheetNode.id}
                data-sheet-scope={isRootSheet ? 'root' : 'leaf'}
              >
                <header className="rwb-arch-peek-head">
                  <span className="rwb-arch-peek-emblem" aria-hidden="true">
                    <ModuleEmblem kind={getNodeBespokeKind(sheetNode)} gravity="flank" />
                  </span>
                  <div className="rwb-arch-peek-title-wrap">
                    <h3 className="rwb-arch-peek-title">{sheetNode.title}</h3>
                    <span className="rwb-arch-peek-sub">
                      <span className="rwb-arch-peek-status-text" data-tone={peekStatus.tone}>
                        {formatCompactStatus(peekStatus.text)}
                      </span>
                      {' · '}
                      {automationModeLabel(sheetNode.automation_mode)}
                    </span>
                  </div>
                  <div className="rwb-arch-peek-head-acts">
                    <button
                      type="button"
                      className="rwb-arch-pop-close"
                      aria-label="关闭"
                      onClick={() => {
                        setSelectedNodeId(null);
                        setPeekRootNodeId(null);
                        setSelectedEdgeId(null);
                      }}
                    >
                      ×
                    </button>
                  </div>
                </header>

                <div className="rwb-arch-peek-body">
                  <section className="rwb-arch-peek-sec">
                    <div className="rwb-arch-peek-sec-head">
                      <span>职责</span>
                      {peekStatsLine ? <span className="rwb-arch-peek-meta">{peekStatsLine}</span> : null}
                    </div>
                    <p className="rwb-arch-peek-summary">{sheetNode.summary}</p>
                    {liveMetrics.length > 0 || (latestLiveEvent && latestJourney) ? (
                      <div className="rwb-arch-peek-runtime">
                        <span className="rwb-arch-peek-runtime-tag">运行态</span>
                        <span className="rwb-arch-peek-runtime-vals">
                          {liveMetrics.length > 0 ? (
                            liveMetrics.slice(0, 3).map((m, mIdx) => (
                              <span key={`${m.label}-${mIdx}`} className="rwb-arch-peek-runtime-item">
                                {mIdx > 0 ? <span aria-hidden="true">·</span> : null}
                                <span className="rwb-arch-peek-meta">{m.label}</span>
                                <span className="rwb-arch-peek-runtime-val" data-tone={m.tone}>
                                  {m.value}
                                </span>
                              </span>
                            ))
                          ) : latestLiveEvent && latestJourney ? (
                            <span className="rwb-arch-peek-runtime-item">
                              <span className="rwb-arch-peek-runtime-val" data-tone={latestJourney.tone}>
                                {latestJourney.label}
                              </span>
                              {typeof latestLiveEvent.duration_ms === 'number' ? (
                                <>
                                  <span aria-hidden="true">·</span>
                                  <span className="rwb-arch-peek-meta">
                                    {formatDurationCompact(latestLiveEvent.duration_ms)}
                                  </span>
                                </>
                              ) : null}
                              {latestLiveEvent.at ? (
                                <>
                                  <span aria-hidden="true">·</span>
                                  <span className="rwb-arch-peek-meta">{formatShortTime(latestLiveEvent.at)}</span>
                                </>
                              ) : null}
                            </span>
                          ) : null}
                        </span>
                      </div>
                    ) : null}
                  </section>

                  {sheetNode.routes.length > 0 ? (
                    <section className="rwb-arch-peek-sec">
                      <div className="rwb-arch-peek-sec-head">
                        <span>接口路由</span>
                        {sheetNode.routes.length > 4 ? (
                          <button
                            type="button"
                            className="rwb-arch-mini-act"
                            onClick={() => setShowAllRoutes((prev) => !prev)}
                          >
                            {showAllRoutes ? '收起' : `展开全部 ${sheetNode.routes.length} 条`}
                          </button>
                        ) : null}
                      </div>
                      <div className="rwb-arch-code-list">
                        {(showAllRoutes ? sheetNode.routes : sheetNode.routes.slice(0, 4)).map((route, idx) => (
                          <div key={`${route.path}-${idx}`} className="rwb-arch-code-row">
                            <span className="rwb-arch-code-path" data-tooltip={route.path}>
                              {route.methods.join('/')} {route.path}
                            </span>
                          </div>
                        ))}
                      </div>
                    </section>
                  ) : null}

                  {realFiles.length > 0 || inlineSymbols.length > 0 ? (
                    <section className="rwb-arch-peek-sec">
                      <div className="rwb-arch-peek-sec-head">
                        <span>源码</span>
                      </div>
                      {realFiles.length > 0 ? (
                        <div className="rwb-arch-code-list">
                          {realFiles.map((file) => {
                            const isOpen = peekFilePath === file.path;
                            const shortName = formatPeekFileName(file.path, allRealPaths);
                            return (
                              <div key={file.path} className="rwb-arch-code-entry">
                                <button
                                  type="button"
                                  className="rwb-arch-code-copy-row"
                                  data-open={isOpen ? 'true' : undefined}
                                  data-tooltip={file.path}
                                  onClick={() => handleToggleCodePeek(file.path, sheetNode.id)}
                                >
                                  <span className="rwb-arch-code-path">{shortName}</span>
                                  <span className="rwb-arch-code-row-meta">
                                    {file.lines != null && file.lines > 0 ? (
                                      <span className="rwb-arch-code-lines">{file.lines} 行</span>
                                    ) : null}
                                    <span className="rwb-arch-code-preview-cue">{isOpen ? '收起' : '预览'}</span>
                                  </span>
                                </button>
                                {isOpen ? (
                                  <div className="rwb-arch-code-peek">
                                    <div className="rwb-arch-code-peek-bar">
                                      <span className="rwb-arch-peek-meta">
                                        {codePeekData ? `${codePeekData.total_lines} 行` : '只读预览'}
                                      </span>
                                      <span className="rwb-arch-code-peek-acts">
                                        <button
                                          type="button"
                                          className="rwb-arch-mini-act"
                                          onClick={() => void handleCopyPath(file.path)}
                                        >
                                          复制
                                        </button>
                                        <button
                                          type="button"
                                          className="rwb-arch-pop-close"
                                          aria-label="收起预览"
                                          onClick={() => handleToggleCodePeek(file.path, sheetNode.id)}
                                        >
                                          ×
                                        </button>
                                      </span>
                                    </div>
                                    {codePeekLoading ? (
                                      <p className="rwb-arch-wing-empty">读取源码与日志…</p>
                                    ) : codePeekError ? (
                                      <p className="rwb-arch-wing-empty">{codePeekError}</p>
                                    ) : codePeekData ? (
                                      <>
                                        {codePeekData.symbols.length > 0 ? (
                                          <div className="rwb-arch-peek-symbols">
                                            {codePeekData.symbols.slice(0, 12).map((sym) => (
                                              <span
                                                key={`${sym.kind}-${sym.name}-${sym.lineno}`}
                                                className="rwb-arch-peek-sym"
                                                data-tooltip={sym.summary || `${sym.kind} ${sym.name}:${sym.lineno}`}
                                              >
                                                {sym.kind} {sym.name}:{sym.lineno}
                                              </span>
                                            ))}
                                          </div>
                                        ) : null}
                                        {codePeekData.preview ? (
                                          <pre className="rwb-arch-peek-pre">{codePeekData.preview}</pre>
                                        ) : null}
                                        {codePeekData.recent_logs.length > 0 ? (
                                          <div className="rwb-arch-peek-logs">
                                            <span className="rwb-arch-pop-k">最近日志</span>
                                            {codePeekData.recent_logs.slice(0, 5).map((log, lIdx) => (
                                              <div key={`log-${lIdx}`} className="rwb-arch-peek-log-row">
                                                <span className="rwb-arch-peek-log-time">{formatShortTime(log.at)}</span>
                                                <span className="rwb-arch-peek-log-label" data-tone={log.tone}>
                                                  {log.label}
                                                </span>
                                                {log.detail ? (
                                                  <span className="rwb-arch-peek-log-detail" data-tooltip={log.detail}>
                                                    {log.detail}
                                                  </span>
                                                ) : null}
                                              </div>
                                            ))}
                                          </div>
                                        ) : null}
                                      </>
                                    ) : null}
                                  </div>
                                ) : null}
                              </div>
                            );
                          })}
                        </div>
                      ) : null}
                      {inlineSymbols.length > 0 ? (
                        <div className="rwb-arch-peek-sym-group">
                          <span className="rwb-arch-pop-k">核心符号</span>
                          <div className="rwb-arch-peek-symbols">
                            {inlineSymbols.slice(0, 8).map((sym) => (
                              <span key={sym} className="rwb-arch-peek-sym">
                                {sym}
                              </span>
                            ))}
                          </div>
                        </div>
                      ) : null}
                    </section>
                  ) : null}

                  {sheetUpstream.length > 0 || sheetDownstream.length > 0 ? (
                    <section className="rwb-arch-peek-sec">
                      <div className="rwb-arch-peek-sec-head">
                        <span>上下游关联</span>
                      </div>
                      <div className="rwb-arch-neighbor-list">
                        {sheetUpstream.slice(0, 4).map((edge) => (
                          <button
                            key={edge.id}
                            type="button"
                            className="rwb-arch-neighbor-btn"
                            onMouseEnter={() => {
                              if (!isRootSheet || zoomLevel !== 'internal') {
                                setHoveredNodeId(edge.source);
                                setSelectedEdgeId(edge.id);
                              }
                            }}
                            onMouseLeave={() => {
                              setHoveredNodeId((prev) => (prev === edge.source ? null : prev));
                              setSelectedEdgeId((prev) => (prev === edge.id ? null : prev));
                            }}
                            onClick={() => {
                              setSelectedEdgeId(null);
                              setHoveredNodeId(null);
                              if (isRootSheet) setPeekRootNodeId(edge.source);
                              else setSelectedNodeId(edge.source);
                            }}
                          >
                            <span className="rwb-arch-neighbor-left">
                              <span className="rwb-arch-neighbor-dir" data-dir="in">输入</span>
                              <span className="rwb-arch-neighbor-name">
                                {sheetNodeMap.get(edge.source)?.short_title || edge.source}
                              </span>
                            </span>
                            <span className="rwb-arch-peek-meta">{edge.label}</span>
                          </button>
                        ))}
                        {sheetDownstream.slice(0, 4).map((edge) => (
                          <button
                            key={edge.id}
                            type="button"
                            className="rwb-arch-neighbor-btn"
                            onMouseEnter={() => {
                              if (!isRootSheet || zoomLevel !== 'internal') {
                                setHoveredNodeId(edge.target);
                                setSelectedEdgeId(edge.id);
                              }
                            }}
                            onMouseLeave={() => {
                              setHoveredNodeId((prev) => (prev === edge.target ? null : prev));
                              setSelectedEdgeId((prev) => (prev === edge.id ? null : prev));
                            }}
                            onClick={() => {
                              setSelectedEdgeId(null);
                              setHoveredNodeId(null);
                              if (isRootSheet) setPeekRootNodeId(edge.target);
                              else setSelectedNodeId(edge.target);
                            }}
                          >
                            <span className="rwb-arch-neighbor-left">
                              <span className="rwb-arch-neighbor-dir" data-dir="out">输出</span>
                              <span className="rwb-arch-neighbor-name">
                                {sheetNodeMap.get(edge.target)?.short_title || edge.target}
                              </span>
                            </span>
                            <span className="rwb-arch-peek-meta">{edge.label}</span>
                          </button>
                        ))}
                      </div>
                    </section>
                  ) : null}

                  <section className="rwb-arch-peek-sec">
                    <div className="rwb-arch-peek-sec-head">
                      <span>向 AI 提问</span>
                    </div>
                    <div className="rwb-arch-peek-quick-chips">
                      {quickAskChips.map((chip) => (
                        <button
                          key={chip.label}
                          type="button"
                          className="rwb-arch-gate-pill"
                          onClick={() => setQuestionText(chip.prompt)}
                        >
                          {chip.label}
                        </button>
                      ))}
                    </div>
                    <div className="rwb-arch-peek-ask">
                      <input
                        type="text"
                        className="rwb-arch-peek-input"
                        aria-label="输入关于该模块的架构问题"
                        placeholder="输入疑问或整改建议…"
                        value={questionText}
                        onChange={(e) => setQuestionText(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                            e.preventDefault();
                            handleAskInFinGPT();
                          }
                        }}
                      />
                      <button
                        type="button"
                        className="rwb-arch-mini-act"
                        onClick={() => void handleCopyReviewBrief()}
                      >
                        复制
                      </button>
                      <button
                        type="button"
                        className="rwb-arch-mini-act"
                        data-tone="primary"
                        onClick={handleAskInFinGPT}
                      >
                        FinGPT
                      </button>
                    </div>
                  </section>
                </div>
              </aside>
            );
          })() : null}
        </div>
      </div>
    </div>
  );
}
