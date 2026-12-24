import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  Tabs,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { DataTable, type DataTableColumn, type DataTableRow } from './workspace-utils';
import {
  createLogicClaim,
  createLogicEntity,
  createLogicReportDraft,
  createLogicTheme,
  dispatchHarnessCommittee,
  fetchLogicThemeDetail,
  fetchLogicThemes,
  fmtNumber,
  fmtSignedPct,
  saveLogicReportDraftHandoff,
  updateLogicClaim,
  updateLogicTheme,
} from './logic-api';
import {
  BETA_STAGE_META,
  CLAIM_KIND_META,
  CLAIM_STATUS_META,
  EVIDENCE_TIER_META,
  LIFECYCLE_STAGE_META,
  PRICING_POWER_META,
  STANCE_META,
  THEME_DOMAIN_META,
  VERDICT_TIER_META,
  type BetaStage,
  type ClaimKind,
  type ClaimStance,
  type EvidenceTier,
  type GlobalAnchorItem,
  type LifecycleStage,
  type LogicThemeDetail,
  type LogicThemeSummary,
  type PricingPowerStage,
  type ThemeDomain,
  type ThemeNodeItem,
} from './logic-types';

export interface LogicThemesViewProps {
  themeSlug?: string | null;
  themeTab?: string | null;
  refreshTick: number;
  onThemesLoaded?: (items: LogicThemeSummary[]) => void;
  onNavigate: (hash: string) => void;
  onOpenIntake: (opts?: { batchId?: string | null; themeSlug?: string | null; symbol?: string | null }) => void;
}

const VALID_THEME_TABS = new Set(['tree', 'entities', 'data', 'materials']);

function parseGlobalAnchorsText(raw: string): GlobalAnchorItem[] {
  return raw
    .split(/[\n,，]+/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const [symPart, namePart] = line.split(/[:：|]/).map((s) => s.trim());
      const upperSym = symPart.toUpperCase();
      const market = upperSym.endsWith('.US')
        ? 'US'
        : upperSym.endsWith('.HK')
          ? 'HK'
          : upperSym.endsWith('.KS') || upperSym.endsWith('.KQ')
            ? 'KR'
            : 'GLOBAL';
      return {
        symbol: upperSym,
        name: namePart || upperSym,
        market,
        role: '',
        manual_only: market === 'KR',
        manual_trend: null,
        manual_note: '',
      };
    });
}

function sanitizeNodeForPatch(node: ThemeNodeItem): ThemeNodeItem {
  const rawLvl = String(node.level ?? 'L2').toUpperCase();
  const level: 'L1' | 'L2' | 'L3' =
    rawLvl === 'L1' || rawLvl === '1' ? 'L1' : rawLvl === 'L3' || rawLvl === '3' ? 'L3' : 'L2';
  const rawStatus = node.status || 'open';
  const status =
    rawStatus === 'supported' || rawStatus === 'refuted' || rawStatus === 'watch' ? rawStatus : 'open';
  return {
    node_id: node.node_id,
    parent_id: node.parent_id || null,
    title: node.title,
    level,
    thesis: node.thesis || '',
    stance: node.stance || 'neutral',
    status,
    verify_deadline: node.verify_deadline || null,
    updated_at: node.updated_at || null,
  };
}

function sanitizeAnchorForPatch(anchor: GlobalAnchorItem): GlobalAnchorItem {
  const trend = anchor.manual_trend;
  const normalizedTrend =
    trend === 'up' || trend === 'flat' || trend === 'down' || trend === 'unknown' ? trend : null;
  return {
    symbol: anchor.symbol,
    name: anchor.name || anchor.symbol,
    market: anchor.market || 'US',
    role: anchor.role || '',
    manual_only: Boolean(anchor.manual_only),
    manual_trend: normalizedTrend,
    manual_note: anchor.manual_note || '',
  };
}

function formatGlobalAnchorsText(anchors: GlobalAnchorItem[] | undefined): string {
  return (anchors || [])
    .map((a) => (a.name && a.name !== a.symbol ? `${a.symbol}: ${a.name}` : a.symbol))
    .join(', ');
}

function originLabel(origin: string): string {
  if (origin === 'builtin_embed') return '内置框架';
  if (origin === 'seed_template') return '实战样板';
  return '自建主线';
}

export function LogicThemesView({
  themeSlug = null,
  themeTab = null,
  refreshTick,
  onThemesLoaded,
  onNavigate,
  onOpenIntake,
}: LogicThemesViewProps) {
  // List state
  const [themes, setThemes] = useState<LogicThemeSummary[]>([]);
  const [listLoading, setListLoading] = useState(true);
  const [listRefreshing, setListRefreshing] = useState(false);
  const [listError, setListError] = useState('');
  const [domainFilter, setDomainFilter] = useState('all');
  const [betaFilter, setBetaFilter] = useState('all');
  const [query, setQuery] = useState('');

  // Create Theme modal
  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState('');
  const [newDomain, setNewDomain] = useState<ThemeDomain>('industry');
  const [newQuestion, setNewQuestion] = useState('');
  const [newBetaStage, setNewBetaStage] = useState<BetaStage>('watch');
  const [newPricingPower, setNewPricingPower] = useState<PricingPowerStage>('unknown');
  const [newValAnchor, setNewValAnchor] = useState('');
  const [newForbidAnchor, setNewForbidAnchor] = useState('');
  const [newGlobalAnchors, setNewGlobalAnchors] = useState('');
  const [newSw1, setNewSw1] = useState('');
  const [creating, setCreating] = useState(false);

  // Detail state
  const [detail, setDetail] = useState<LogicThemeDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailRefreshing, setDetailRefreshing] = useState(false);
  const [detailError, setDetailError] = useState('');
  const resolvedTab = themeTab && VALID_THEME_TABS.has(themeTab) ? themeTab : 'tree';
  const [activeTab, setActiveTab] = useState<string>(resolvedTab);

  // Edit Theme modal
  const [editOpen, setEditOpen] = useState(false);
  const [editBetaStage, setEditBetaStage] = useState<BetaStage>('watch');
  const [editBetaNote, setEditBetaNote] = useState('');
  const [editPricingPower, setEditPricingPower] = useState<PricingPowerStage>('unknown');
  const [editQuestion, setEditQuestion] = useState('');
  const [editValAnchor, setEditValAnchor] = useState('');
  const [editForbidAnchor, setEditForbidAnchor] = useState('');
  const [editGlobalAnchors, setEditGlobalAnchors] = useState('');
  const [editSw1, setEditSw1] = useState('');
  const [savingTheme, setSavingTheme] = useState(false);

  // Inline add node
  const [addingNode, setAddingNode] = useState(false);
  const [nodeTitle, setNodeTitle] = useState('');
  const [nodeThesis, setNodeThesis] = useState('');
  const [nodeParentId, setNodeParentId] = useState('');
  const [nodeStance, setNodeStance] = useState<ClaimStance>('neutral');

  // Inline add claim
  const [addingClaim, setAddingClaim] = useState(false);
  const [claimTitle, setClaimTitle] = useState('');
  const [claimBody, setClaimBody] = useState('');
  const [claimKind, setClaimKind] = useState<ClaimKind>('thesis');
  const [claimTier, setClaimTier] = useState<EvidenceTier>('L2');
  const [claimStance, setClaimStance] = useState<ClaimStance>('bullish');
  const [claimDeadline, setClaimDeadline] = useState('');
  const [claimSource, setClaimSource] = useState('');
  const [submittingClaim, setSubmittingClaim] = useState(false);

  // Quick add entity bound to this theme
  const [addEntityOpen, setAddEntityOpen] = useState(false);
  const [entSymbol, setEntSymbol] = useState('');
  const [entName, setEntName] = useState('');
  const [entStage, setEntStage] = useState<LifecycleStage>('tracking');
  const [addingEntity, setAddingEntity] = useState(false);

  // Manual global anchor trend edit
  const [editingAnchorSymbol, setEditingAnchorSymbol] = useState<string | null>(null);
  const [manualTrendDraft, setManualTrendDraft] = useState<'up' | 'flat' | 'down' | 'unknown'>('unknown');
  const [manualNoteDraft, setManualNoteDraft] = useState('');

  // Report draft handoff state
  const [creatingDraft, setCreatingDraft] = useState(false);

  useEffect(() => {
    setActiveTab(resolvedTab);
  }, [resolvedTab]);

  const loadList = useCallback(async (signal?: AbortSignal, silent = false) => {
    if (silent) setListRefreshing(true);
    else if (themes.length === 0) setListLoading(true);
    setListError('');
    try {
      const res = await fetchLogicThemes({}, signal);
      setThemes(res.items);
      onThemesLoaded?.(res.items);
    } catch (err: unknown) {
      if (err && typeof err === 'object' && 'name' in err && (err as { name?: string }).name === 'AbortError') {
        return;
      }
      setListError(err instanceof Error ? err.message : '加载主线图谱失败');
    } finally {
      setListLoading(false);
      setListRefreshing(false);
    }
  }, [onThemesLoaded, themes.length]);

  const loadDetail = useCallback(async (slug: string, signal?: AbortSignal, silent = false) => {
    if (silent) setDetailRefreshing(true);
    else setDetailLoading(true);
    setDetailError('');
    try {
      const next = await fetchLogicThemeDetail(slug, signal);
      setDetail(next);
    } catch (err: unknown) {
      if (err && typeof err === 'object' && 'name' in err && (err as { name?: string }).name === 'AbortError') {
        return;
      }
      setDetailError(err instanceof Error ? err.message : '加载主线详情失败');
    } finally {
      setDetailLoading(false);
      setDetailRefreshing(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    if (themeSlug) {
      const isSameSlug = detail?.theme?.slug === themeSlug;
      void loadDetail(themeSlug, controller.signal, isSameSlug);
    } else {
      void loadList(controller.signal, themes.length > 0);
    }
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [themeSlug, refreshTick]);

  const filteredThemes = useMemo(() => {
    const q = query.trim().toLowerCase();
    return themes.filter((t) => {
      if (domainFilter !== 'all' && t.domain !== domainFilter) return false;
      if (betaFilter !== 'all' && t.beta_stage !== betaFilter) return false;
      if (!q) return true;
      return (
        t.name.toLowerCase().includes(q) ||
        t.slug.toLowerCase().includes(q) ||
        (t.question || '').toLowerCase().includes(q) ||
        (t.valuation_anchor || '').toLowerCase().includes(q)
      );
    });
  }, [themes, domainFilter, betaFilter, query]);

  const handleCreateTheme = async (e: FormEvent) => {
    e.preventDefault();
    if (!newName.trim()) {
      notifyToast('请输入主线名称', { tone: 'warning' });
      return;
    }
    setCreating(true);
    try {
      const created = await createLogicTheme({
        name: newName.trim(),
        domain: newDomain,
        question: newQuestion.trim(),
        beta_stage: newBetaStage,
        pricing_power_stage: newPricingPower,
        valuation_anchor: newValAnchor.trim(),
        forbidden_anchor: newForbidAnchor.trim(),
        global_anchors: parseGlobalAnchorsText(newGlobalAnchors),
        sw1_industries: newSw1
          .split(/[,，、]+/)
          .map((s) => s.trim())
          .filter(Boolean),
      });
      setCreateOpen(false);
      setNewName('');
      setNewQuestion('');
      setNewValAnchor('');
      setNewForbidAnchor('');
      setNewGlobalAnchors('');
      setNewSw1('');
      notifyToast(`已创建主线「${created.name}」`, { tone: 'success' });
      onNavigate(`#/frameworks/themes/${encodeURIComponent(created.slug)}`);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '新建主线失败', { tone: 'error' });
    } finally {
      setCreating(false);
    }
  };

  const openEditModal = () => {
    if (!detail) return;
    const t = detail.theme;
    setEditBetaStage(t.beta_stage);
    setEditBetaNote(t.beta_note || '');
    setEditPricingPower(t.pricing_power_stage || 'unknown');
    setEditQuestion(t.question || '');
    setEditValAnchor(t.valuation_anchor || '');
    setEditForbidAnchor(t.forbidden_anchor || '');
    setEditGlobalAnchors(formatGlobalAnchorsText(t.global_anchors));
    setEditSw1((t.sw1_industries || []).join('、'));
    setEditOpen(true);
  };

  const handleSaveThemeEdit = async (e: FormEvent) => {
    e.preventDefault();
    if (!detail) return;
    setSavingTheme(true);
    try {
      await updateLogicTheme(detail.theme.slug, {
        expected_revision: detail.theme.revision,
        beta_stage: editBetaStage,
        beta_note: editBetaNote.trim(),
        pricing_power_stage: editPricingPower,
        question: editQuestion.trim(),
        valuation_anchor: editValAnchor.trim(),
        forbidden_anchor: editForbidAnchor.trim(),
        global_anchors: parseGlobalAnchorsText(editGlobalAnchors),
        sw1_industries: editSw1
          .split(/[,，、]+/)
          .map((s) => s.trim())
          .filter(Boolean),
      });
      setEditOpen(false);
      notifyToast('主线周期定锚已更新', { tone: 'success' });
      await loadDetail(detail.theme.slug, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '保存失败', { tone: 'error' });
    } finally {
      setSavingTheme(false);
    }
  };

  const handleAddNode = async (e: FormEvent) => {
    e.preventDefault();
    if (!detail || !nodeTitle.trim()) return;
    const nextNode: ThemeNodeItem = {
      node_id: `node_${Date.now()}`,
      parent_id: nodeParentId || null,
      title: nodeTitle.trim(),
      level: nodeParentId ? 'L2' : 'L1',
      thesis: nodeThesis.trim(),
      stance: nodeStance,
      status: 'open',
      verify_deadline: null,
      updated_at: new Date().toISOString().slice(0, 10),
    };
    setSavingTheme(true);
    try {
      await updateLogicTheme(detail.theme.slug, {
        expected_revision: detail.theme.revision,
        nodes: [...(detail.nodes || []).map(sanitizeNodeForPatch), nextNode],
      });
      setNodeTitle('');
      setNodeThesis('');
      setNodeParentId('');
      setAddingNode(false);
      notifyToast('已新增主线共识节点', { tone: 'success' });
      await loadDetail(detail.theme.slug, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '新增节点失败', { tone: 'error' });
    } finally {
      setSavingTheme(false);
    }
  };

  const handleAddThemeClaim = async (e: FormEvent) => {
    e.preventDefault();
    if (!detail || !claimTitle.trim()) return;
    setSubmittingClaim(true);
    try {
      await createLogicClaim({
        target_kind: 'theme',
        target_id: detail.theme.slug,
        claim_kind: claimKind,
        evidence_tier: claimTier,
        stance: claimStance,
        title: claimTitle.trim(),
        body: claimBody.trim(),
        verify_deadline: claimDeadline.trim() || null,
        source_label: claimSource.trim() || '主观研判',
      });
      setClaimTitle('');
      setClaimBody('');
      setClaimDeadline('');
      setClaimSource('');
      setAddingClaim(false);
      notifyToast('已添加主线命题并自动检测跨源冲突', { tone: 'success' });
      await loadDetail(detail.theme.slug, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '添加命题失败', { tone: 'error' });
    } finally {
      setSubmittingClaim(false);
    }
  };

  const handleClaimStatus = async (claimId: string, status: 'supported' | 'refuted' | 'dismissed') => {
    if (!detail) return;
    try {
      await updateLogicClaim(claimId, { status });
      notifyToast('命题状态已更新', { tone: 'success' });
      await loadDetail(detail.theme.slug, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '更新失败', { tone: 'error' });
    }
  };

  const handleQuickAddEntity = async (e: FormEvent) => {
    e.preventDefault();
    if (!detail || !entSymbol.trim() || !entName.trim()) {
      notifyToast('请填写标的代码与名称', { tone: 'warning' });
      return;
    }
    setAddingEntity(true);
    try {
      const created = await createLogicEntity({
        symbol: entSymbol.trim().toUpperCase(),
        name: entName.trim(),
        primary_theme_slug: detail.theme.slug,
        lifecycle_stage: entStage,
      });
      setAddEntityOpen(false);
      setEntSymbol('');
      setEntName('');
      notifyToast(`已将 ${created.name} 关联至本主线`, { tone: 'success' });
      await loadDetail(detail.theme.slug, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '添加标的失败', { tone: 'error' });
    } finally {
      setAddingEntity(false);
    }
  };

  const handleSaveManualAnchor = async (symbol: string) => {
    if (!detail) return;
    const nextAnchors = (detail.theme.global_anchors || []).map((a) =>
      sanitizeAnchorForPatch(
        a.symbol === symbol
          ? { ...a, manual_only: true, manual_trend: manualTrendDraft, manual_note: manualNoteDraft.trim() }
          : a,
      ),
    );
    try {
      await updateLogicTheme(detail.theme.slug, {
        expected_revision: detail.theme.revision,
        global_anchors: nextAnchors,
      });
      setEditingAnchorSymbol(null);
      notifyToast('已更新手动海外锚记录', { tone: 'success' });
      await loadDetail(detail.theme.slug, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '保存失败', { tone: 'error' });
    }
  };

  const handleHandoffReportDraft = async () => {
    if (!detail) return;
    setCreatingDraft(true);
    try {
      const draft = await createLogicReportDraft({
        target_kind: 'theme',
        target_id: detail.theme.slug,
      });
      saveLogicReportDraftHandoff(draft);
      notifyToast(`已生成主线草稿《${draft.title}》，正在移交报告中心`, { tone: 'success' });
      onNavigate('#/reports?from=logic');
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '生成报告草稿失败', { tone: 'error' });
    } finally {
      setCreatingDraft(false);
    }
  };

  const handleDispatchCycleCommittee = () => {
    if (!detail) return;
    const t = detail.theme;
    const anchorsText = (detail.global_anchor_quotes || [])
      .map((a) => `${a.name}(${a.symbol}): ${a.status === 'manual_only' ? a.manual_trend || '手动维护' : fmtSignedPct(a.change_pct)}`)
      .join('；');
    dispatchHarnessCommittee({
      groupId: 'macro',
      presetPerspectiveId: 'cycle-odds',
      prompt: [
        `请以「周期赔率投委会（马克斯+达利欧+索罗斯）」审视主线《${t.name}》(${t.slug})。`,
        `核心问题：${t.question || '--'}`,
        `当前 Beta 阶段：${BETA_STAGE_META[t.beta_stage]?.label || t.beta_stage}（${t.beta_note || '暂无说明'}）`,
        `主用估值锚：${t.valuation_anchor || '待设定'} | 明确禁用锚：${t.forbidden_anchor || '待设定'}`,
        anchorsText ? `全球前瞻锚：${anchorsText}` : '',
        '请输出：1) 当前周期位置与二阶导拐点判定；2) 赔率与拥挤度评估；3) 最可能触发主线证伪的反身性条件。',
      ]
        .filter(Boolean)
        .join('\n'),
      statusMessage: `已装载「周期赔率投委会」审视主线《${t.name}》`,
    });
  };

  // ==================== DETAIL VIEW ====================
  if (themeSlug) {
    if (detailLoading && (!detail || detail.theme.slug !== themeSlug)) {
      return <StateView variant="loading" layout="detail" title="正在加载主线工作区" />;
    }
    if (detailError && !detail) {
      return (
        <StateView
          variant="error"
          title="主线详情加载失败"
          action={
            <div className="rwb-logic-inline-actions">
              <Button variant="ghost" onClick={() => onNavigate('#/frameworks/themes')}>返回列表</Button>
              <Button variant="primary" onClick={() => { void loadDetail(themeSlug); }}>重试</Button>
            </div>
          }
        >
          <p>{detailError}</p>
        </StateView>
      );
    }
    if (!detail) return null;

    const theme = detail.theme;
    const betaMeta = BETA_STAGE_META[theme.beta_stage] || { label: theme.beta_stage, tone: 'neutral' as const };
    const rawBase = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
    const basePrefix = /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(rawBase) ? rawBase : '';
    const rawEmbedUrl =
      theme.origin === 'builtin_embed'
        ? detail.embedded_framework?.embed_url ||
          detail.embedded_framework?.display?.url ||
          `/frameworks-embed/${encodeURIComponent(theme.slug)}/`
        : detail.embedded_framework?.embed_url || detail.embedded_framework?.display?.url || null;
    const embedUrl =
      rawEmbedUrl && rawEmbedUrl.startsWith('/frameworks-embed/')
        ? `${basePrefix}${rawEmbedUrl}`
        : rawEmbedUrl;

    const entityCols: DataTableColumn[] = [
      { key: 'name', label: '标的 / 代码', align: 'left' },
      { key: 'stage', label: '生命周期', align: 'left' },
      { key: 'verdict', label: '定性评级', align: 'left' },
      { key: 'purity', label: '业务纯度拆分', align: 'left' },
      { key: 'pit', label: '一层 PIT', align: 'left' },
      { key: 'score', label: '七维分', align: 'right' },
      { key: 'overdue', label: '逾期', align: 'right' },
    ];

    const entityRows: DataTableRow[] = (detail.entities || []).map((ent) => {
      const stageMeta = LIFECYCLE_STAGE_META[ent.lifecycle_stage] || { label: ent.lifecycle_stage, tone: 'neutral' as const };
      const verdictMeta = VERDICT_TIER_META[ent.verdict_tier] || { label: ent.verdict_tier, tone: 'neutral' as const };
      const purityText = (ent.business_purity || [])
        .map((p) => `${p.segment}${p.revenue_pct != null ? ` ${p.revenue_pct}%` : ''}`)
        .join(' / ');
      return {
        id: ent.id,
        cells: {
          name: (
            <button
              type="button"
              className="rwb-logic-link-btn"
              onClick={() => onNavigate(`#/frameworks/entities/${encodeURIComponent(ent.id)}`)}
            >
              <strong>{ent.name}</strong>
              <span className="rwb-logic-mono rwb-logic-muted" style={{ fontSize: 'var(--text-xs)' }}>
                {ent.symbol}
              </span>
            </button>
          ),
          stage: <Badge tone={stageMeta.tone} size="sm">{stageMeta.shortLabel || stageMeta.label}</Badge>,
          verdict: <Badge tone={verdictMeta.tone} size="sm">{verdictMeta.label}</Badge>,
          purity: (
            <span className="rwb-logic-ellipsis" data-tooltip={purityText || '待补充营收拆分'}>
              {purityText || '--'}
            </span>
          ),
          pit: ent.pit_veto_triggered ? (
            <Badge tone="danger" size="sm">排雷否决</Badge>
          ) : ent.pit_status ? (
            <Badge tone="neutral" size="sm">{ent.pit_status}</Badge>
          ) : (
            <span className="rwb-logic-muted">--</span>
          ),
          score: <span className="rwb-logic-num">{ent.seven_dim_score != null ? fmtNumber(ent.seven_dim_score, 0) : '--'}</span>,
          overdue: (
            <span className={`rwb-logic-num ${(ent.overdue_claims_count || 0) > 0 ? 'rwb-logic-danger' : ''}`}>
              {ent.overdue_claims_count ?? 0}
            </span>
          ),
        },
      };
    });

    const sw1Cols: DataTableColumn[] = [
      { key: 'name', label: '申万一级行业', align: 'left' },
      { key: 'r5', label: '5 日涨跌', align: 'right' },
      { key: 'r20', label: '20 日动量', align: 'right' },
      { key: 'r60', label: '60 日趋势', align: 'right' },
      { key: 'crowd', label: '拥挤度 / 备注', align: 'left' },
    ];

    const sw1Rows: DataTableRow[] = (detail.industry_metrics || []).map((m, idx) => ({
      id: m.symbol || m.name || `sw-${idx}`,
      cells: {
        name: <strong>{m.name}</strong>,
        r5: (
          <span className={`rwb-logic-num ${(m.ret_5d_pct ?? 0) > 0 ? 'rwb-logic-up' : (m.ret_5d_pct ?? 0) < 0 ? 'rwb-logic-down' : ''}`}>
            {fmtSignedPct(m.ret_5d_pct)}
          </span>
        ),
        r20: (
          <span className={`rwb-logic-num ${(m.ret_20d_pct ?? 0) > 0 ? 'rwb-logic-up' : (m.ret_20d_pct ?? 0) < 0 ? 'rwb-logic-down' : ''}`}>
            {fmtSignedPct(m.ret_20d_pct)}
          </span>
        ),
        r60: (
          <span className={`rwb-logic-num ${(m.ret_60d_pct ?? 0) > 0 ? 'rwb-logic-up' : (m.ret_60d_pct ?? 0) < 0 ? 'rwb-logic-down' : ''}`}>
            {fmtSignedPct(m.ret_60d_pct)}
          </span>
        ),
        crowd: (
          <span className="rwb-logic-muted">
            {m.crowding_pct != null ? `${fmtNumber(m.crowding_pct, 1)}%` : m.crowding_status || m.note || m.source || '--'}
          </span>
        ),
      },
    }));

    return (
      <div className="rwb-logic-section-stack" data-logic-theme-detail={theme.slug}>
        {/* Detail Header */}
        <div className="rwb-logic-detail-bar">
          <div className="rwb-logic-detail-title-wrap">
            <div>
              <Button variant="ghost" size="sm" onClick={() => onNavigate('#/frameworks/themes')}>
                <ShellIcon name="arrowLeft" className="ui-icon" />
                主线图谱
              </Button>
            </div>
            <div className="rwb-logic-detail-title-line">
              <h2>{theme.name}</h2>
              <Badge tone={betaMeta.tone} size="sm">{betaMeta.label}</Badge>
              <Badge tone="neutral" size="sm">{THEME_DOMAIN_META[theme.domain]?.label || theme.domain}</Badge>
              <Badge tone="neutral" size="sm">{originLabel(theme.origin)}</Badge>
            </div>
            {theme.question ? <p className="rwb-logic-subtitle">{theme.question}</p> : null}
          </div>
          <div className="rwb-logic-header-actions">
            <Button
              variant="secondary"
              size="sm"
              pending={creatingDraft}
              data-logic-handoff-report="theme"
              onClick={() => { void handleHandoffReportDraft(); }}
            >
              <ShellIcon name="document" className="ui-icon" />
              转报告草稿
            </Button>
            <Button variant="secondary" size="sm" onClick={handleDispatchCycleCommittee}>
              <ShellIcon name="spark" className="ui-icon" />
              周期赔率投委会
            </Button>
            <Button variant="secondary" size="sm" onClick={openEditModal}>
              <ShellIcon name="edit" className="ui-icon" />
              编辑定锚
            </Button>
            <RefreshButton label="刷新" loading={detailRefreshing} onClick={() => { void loadDetail(theme.slug, undefined, true); }} />
          </div>
        </div>

        {/* Flat Hairline Anchor Strip (zero vertical dividers) */}
        <section className="rwb-logic-kpi-strip" aria-label="主线周期与估值锚">
          <div className="rwb-logic-kpi-item">
            <span className="rwb-logic-kpi-label">主用估值锚</span>
            <span className="rwb-logic-row-title">{theme.valuation_anchor || '待设定'}</span>
          </div>
          <div className="rwb-logic-kpi-item">
            <span className="rwb-logic-kpi-label">明确禁用锚</span>
            <span className={`rwb-logic-row-title ${theme.forbidden_anchor ? 'rwb-logic-warning' : ''}`}>
              {theme.forbidden_anchor || '未设置禁锚'}
            </span>
          </div>
          <div className="rwb-logic-kpi-item">
            <span className="rwb-logic-kpi-label">定价权阶段</span>
            <span className="rwb-logic-row-title">{PRICING_POWER_META[theme.pricing_power_stage] || '--'}</span>
          </div>
          <div className="rwb-logic-kpi-item">
            <span className="rwb-logic-kpi-label">Beta 阶段依据</span>
            <span className="rwb-logic-row-desc">{theme.beta_note || '点击右上角「编辑定锚」补充判断依据'}</span>
          </div>
        </section>

        {/* 4 T2 Tabs */}
        <Tabs
          label="主线工作区页签"
          gliding
          value={activeTab}
          onChange={(nextTab) => {
            setActiveTab(nextTab);
            onNavigate(`#/frameworks/themes/${encodeURIComponent(theme.slug)}?tab=${encodeURIComponent(nextTab)}`);
          }}
          items={[
            {
              value: 'tree',
              label: '逻辑树与分歧',
              badge: (detail.nodes?.length || 0) + (detail.claims?.length || 0),
              panel: (
                <div className="rwb-logic-section-stack" style={{ paddingTop: 'var(--space-3)' }}>
                  {theme.chain && theme.chain.length > 0 ? (
                    <div className="rwb-logic-chain-strip" aria-label="L1 因果链">
                      <span className="rwb-logic-kpi-label">L1 因果传导：</span>
                      {theme.chain.map((step, idx) => (
                        <span key={`${step}-${idx}`} className="rwb-logic-inline-actions">
                          <span className="rwb-logic-chip">{step}</span>
                          {idx < theme.chain.length - 1 ? <span className="rwb-logic-chain-sep">→</span> : null}
                        </span>
                      ))}
                    </div>
                  ) : null}

                  {/* L1 -> L2 Consensus Nodes */}
                  <div>
                    <div className="rwb-logic-section-head">
                      <h3>L1 → L2 分支共识节点树</h3>
                      <Button variant="ghost" size="sm" onClick={() => setAddingNode((p) => !p)}>
                        <ShellIcon name="plus" className="ui-icon" />
                        {addingNode ? '收起' : '新增节点'}
                      </Button>
                    </div>

                    {addingNode ? (
                      <form className="rwb-logic-well rwb-logic-form-grid" onSubmit={(e) => { void handleAddNode(e); }}>
                        <Field label="节点标题" required>
                          {(attrs) => (
                            <input
                              {...attrs}
                              type="text"
                              className="rwb-logic-input"
                              placeholder="如：HBM 供给瓶颈 / 模组厂存货出清"
                              value={nodeTitle}
                              onChange={(e) => setNodeTitle(e.target.value)}
                            />
                          )}
                        </Field>
                        <Field label="上级节点（可选）">
                          {(attrs) => (
                            <Select {...attrs} value={nodeParentId} onChange={(e) => setNodeParentId(e.target.value)}>
                              <option value="">顶层 L1 节点</option>
                              {(detail.nodes || []).map((n) => (
                                <option key={n.node_id} value={n.node_id}>{n.title}</option>
                              ))}
                            </Select>
                          )}
                        </Field>
                        <Field label="当前立场">
                          {(attrs) => (
                            <Select {...attrs} value={nodeStance} onChange={(e) => setNodeStance(e.target.value as ClaimStance)}>
                              <option value="bullish">正向催化</option>
                              <option value="neutral">观察中性</option>
                              <option value="bearish">负向压制</option>
                            </Select>
                          )}
                        </Field>
                        <Field label="核心推导逻辑" className="rwb-logic-form-full">
                          {(attrs) => (
                            <input
                              {...attrs}
                              type="text"
                              className="rwb-logic-input"
                              placeholder="填写节点的核心逻辑或证伪门槛…"
                              value={nodeThesis}
                              onChange={(e) => setNodeThesis(e.target.value)}
                            />
                          )}
                        </Field>
                        <div className="rwb-logic-form-full rwb-logic-modal-actions">
                          <Button variant="primary" size="sm" type="submit" pending={savingTheme}>保存</Button>
                        </div>
                      </form>
                    ) : null}

                    {(detail.nodes || []).length === 0 ? (
                      <p className="rwb-logic-row-desc">暂无自定义分支节点，可点击「新增节点」沉淀产业链分支逻辑。</p>
                    ) : (
                      <div className="rwb-logic-node-list">
                        {detail.nodes.map((node) => (
                          <div
                            key={node.node_id}
                            className={`rwb-logic-node-item${node.parent_id ? ' is-child' : ''}`}
                          >
                            <div className="rwb-logic-row-head">
                              <Badge tone="neutral" size="sm">
                                {typeof node.level === 'string' ? node.level : `L${node.level || (node.parent_id ? 2 : 1)}`}
                              </Badge>
                              {node.stance ? (
                                <Badge tone={STANCE_META[node.stance]?.tone || 'neutral'} size="sm">
                                  {STANCE_META[node.stance]?.label || node.stance}
                                </Badge>
                              ) : null}
                              <strong>{node.title}</strong>
                            </div>
                            {node.thesis ? <p className="rwb-logic-row-desc">{node.thesis}</p> : null}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Theme Claims & Conflicts */}
                  <div>
                    <div className="rwb-logic-section-head">
                      <h3>主线命题、证伪与跨源分歧</h3>
                      <Button variant="ghost" size="sm" onClick={() => setAddingClaim((p) => !p)}>
                        <ShellIcon name="plus" className="ui-icon" />
                        {addingClaim ? '收起' : '新增命题'}
                      </Button>
                    </div>

                    {addingClaim ? (
                      <form className="rwb-logic-well rwb-logic-form-grid" onSubmit={(e) => { void handleAddThemeClaim(e); }}>
                        <Field label="命题标题" required className="rwb-logic-form-full">
                          {(attrs) => (
                            <input
                              {...attrs}
                              type="text"
                              className="rwb-logic-input"
                              placeholder="填写可证伪的主线命题或风险反证…"
                              value={claimTitle}
                              onChange={(e) => setClaimTitle(e.target.value)}
                            />
                          )}
                        </Field>
                        <Field label="类别">
                          {(attrs) => (
                            <Select {...attrs} value={claimKind} onChange={(e) => setClaimKind(e.target.value as ClaimKind)}>
                              {(Object.keys(CLAIM_KIND_META) as ClaimKind[]).map((k) => (
                                <option key={k} value={k}>{CLAIM_KIND_META[k].label}</option>
                              ))}
                            </Select>
                          )}
                        </Field>
                        <Field label="证据等级">
                          {(attrs) => (
                            <Select {...attrs} value={claimTier} onChange={(e) => setClaimTier(e.target.value as EvidenceTier)}>
                              <option value="L0">L0 硬证</option>
                              <option value="L1">L1 一手</option>
                              <option value="L2">L2 待证伪</option>
                            </Select>
                          )}
                        </Field>
                        <Field label="立场">
                          {(attrs) => (
                            <Select {...attrs} value={claimStance} onChange={(e) => setClaimStance(e.target.value as ClaimStance)}>
                              <option value="bullish">看多</option>
                              <option value="neutral">中性</option>
                              <option value="bearish">看空/质疑</option>
                            </Select>
                          )}
                        </Field>
                        <Field label="验证截止日">
                          {(attrs) => (
                            <input
                              {...attrs}
                              type="date"
                              className="rwb-logic-input"
                              value={claimDeadline}
                              onChange={(e) => setClaimDeadline(e.target.value)}
                            />
                          )}
                        </Field>
                        <Field label="信源出处">
                          {(attrs) => (
                            <input
                              {...attrs}
                              type="text"
                              className="rwb-logic-input"
                              placeholder="如：某团队纪要 / 公告"
                              value={claimSource}
                              onChange={(e) => setClaimSource(e.target.value)}
                            />
                          )}
                        </Field>
                        <Field label="详细依据" className="rwb-logic-form-full">
                          {(attrs) => (
                            <textarea
                              {...attrs}
                              className="rwb-logic-textarea"
                              rows={2}
                              value={claimBody}
                              onChange={(e) => setClaimBody(e.target.value)}
                            />
                          )}
                        </Field>
                        <div className="rwb-logic-form-full rwb-logic-modal-actions">
                          <Button variant="primary" size="sm" type="submit" pending={submittingClaim}>保存</Button>
                        </div>
                      </form>
                    ) : null}

                    {(detail.claims || []).length === 0 ? (
                      <StateView variant="empty" title="暂无主线命题">
                        <p>点击「新增命题」或通过「+ 投料拆解」将卖方与一手观点沉淀至此。</p>
                      </StateView>
                    ) : (
                      <div className="rwb-logic-list">
                        {detail.claims.map((claim) => (
                          <div key={claim.id} className="rwb-logic-row">
                            <div className="rwb-logic-row-main">
                              <div className="rwb-logic-row-head">
                                <Badge tone={STANCE_META[claim.stance]?.tone || 'neutral'} size="sm">
                                  {STANCE_META[claim.stance]?.label || claim.stance}
                                </Badge>
                                <Badge tone={EVIDENCE_TIER_META[claim.evidence_tier]?.tone || 'neutral'} size="sm">
                                  {claim.evidence_tier}
                                </Badge>
                                <Badge tone={CLAIM_STATUS_META[claim.status]?.tone || 'neutral'} size="sm">
                                  {CLAIM_STATUS_META[claim.status]?.label || claim.status}
                                </Badge>
                                {claim.conflict_group_id && !claim.conflict_resolved ? (
                                  <Badge tone="warning" size="sm">存在跨源冲突</Badge>
                                ) : null}
                                <h4 className="rwb-logic-row-title">{claim.title}</h4>
                              </div>
                              {claim.body ? <p className="rwb-logic-row-desc">{claim.body}</p> : null}
                              <div className="rwb-logic-row-meta">
                                <span>信源：{claim.source_label || '--'}</span>
                                {claim.verify_deadline ? <span className="rwb-logic-num">截止：{claim.verify_deadline}</span> : null}
                                {claim.resolution_note ? <span>裁决：{claim.resolution_note}</span> : null}
                              </div>
                            </div>
                            {claim.status === 'open' || claim.status === 'overdue' ? (
                              <div className="rwb-logic-row-actions">
                                <Button variant="ghost" size="sm" onClick={() => { void handleClaimStatus(claim.id, 'supported'); }}>
                                  兑现
                                </Button>
                                <Button variant="danger" size="sm" onClick={() => { void handleClaimStatus(claim.id, 'refuted'); }}>
                                  证伪
                                </Button>
                              </div>
                            ) : null}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              ),
            },
            {
              value: 'entities',
              label: '标的纯度矩阵',
              badge: detail.entities?.length || 0,
              panel: (
                <div className="rwb-logic-section-stack" style={{ paddingTop: 'var(--space-3)' }}>
                  <div className="rwb-logic-section-head">
                    <h3>关联标的纯度与生命周期矩阵</h3>
                    <Button variant="primary" size="sm" onClick={() => setAddEntityOpen(true)}>
                      <ShellIcon name="plus" className="ui-icon" />
                      添加标的
                    </Button>
                  </div>
                  <DataTable
                    ariaLabel="主线标的纯度矩阵"
                    columns={entityCols}
                    rows={entityRows}
                    dense
                    emptyTitle="该主线暂未关联标的"
                    emptyText="点击「添加标的」或从标的库绑定归属主线，即可对照业务纯度与排雷状态。"
                  />
                </div>
              ),
            },
            {
              value: 'data',
              label: '动态数据与机制',
              panel: (
                <div className="rwb-logic-section-stack" style={{ paddingTop: 'var(--space-3)' }}>
                  {/* Seamless Embedded Builtin Framework */}
                  {embedUrl ? (
                    <div className="rwb-logic-embed-wrap">
                      <div className="rwb-logic-embed-bar">
                        <span>
                          内置研究机制框架
                          {detail.embedded_framework?.snapshot?.as_of
                            ? ` · 快照 ${detail.embedded_framework.snapshot.as_of}`
                            : ''}
                        </span>
                        <a
                          href={embedUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="rwb-logic-link-btn"
                        >
                          <ShellIcon name="externalLink" className="ui-icon" />
                          新标签页打开
                        </a>
                      </div>
                      <iframe
                        className="rwb-logic-embed-iframe"
                        src={embedUrl}
                        title={theme.name}
                        loading="lazy"
                        allow="fullscreen"
                      />
                    </div>
                  ) : null}

                  {/* Global Forward Anchors */}
                  <div>
                    <div className="rwb-logic-section-head">
                      <h3>全球前瞻锚（海外映射与现货对照）</h3>
                      <span className="rwb-logic-count">{(detail.global_anchor_quotes || []).length} 个锚</span>
                    </div>
                    {(detail.global_anchor_quotes || []).length === 0 ? (
                      <p className="rwb-logic-row-desc">暂未配置全球前瞻锚，可在「编辑定锚」中添加如 MU.US、NVDA.US 等代码。</p>
                    ) : (
                      <div className="rwb-logic-list">
                        {detail.global_anchor_quotes.map((anchor) => {
                          const isManual = anchor.status === 'manual_only';
                          const isEditing = editingAnchorSymbol === anchor.symbol;
                          return (
                            <div key={anchor.symbol} className="rwb-logic-row">
                              <div className="rwb-logic-row-main">
                                <div className="rwb-logic-row-head">
                                  <strong>{anchor.name}</strong>
                                  <span className="rwb-logic-mono rwb-logic-muted" style={{ fontSize: 'var(--text-xs)' }}>
                                    {anchor.symbol}
                                  </span>
                                  {isManual ? (
                                    <Badge tone="warning" size="sm">manual_only · 手动跟踪</Badge>
                                  ) : anchor.status === 'unavailable' ? (
                                    <Badge tone="neutral" size="sm">暂不可用</Badge>
                                  ) : (
                                    <Badge tone="success" size="sm">{anchor.source || 'DataHub 实时'}</Badge>
                                  )}
                                </div>
                                {isManual ? (
                                  <p className="rwb-logic-row-desc">
                                    当前趋势：{anchor.manual_trend || '未录入（该市场暂无自动行情源，请手动维护）'}
                                    {anchor.manual_note ? ` · ${anchor.manual_note}` : ''}
                                  </p>
                                ) : (
                                  <div className="rwb-logic-row-meta">
                                    <span className="rwb-logic-num">最新价：{fmtNumber(anchor.price, 2)}</span>
                                    <span
                                      className={`rwb-logic-num ${
                                        (anchor.change_pct ?? 0) > 0
                                          ? 'rwb-logic-up'
                                          : (anchor.change_pct ?? 0) < 0
                                            ? 'rwb-logic-down'
                                            : ''
                                      }`}
                                    >
                                      涨跌：{fmtSignedPct(anchor.change_pct)}
                                    </span>
                                    {anchor.as_of ? <span className="rwb-logic-num">{anchor.as_of}</span> : null}
                                  </div>
                                )}
                                {isEditing ? (
                                  <div className="rwb-logic-form-grid" style={{ marginTop: 'var(--space-2)' }}>
                                    <Select
                                      aria-label="手动趋势方向"
                                      value={manualTrendDraft}
                                      onChange={(e) => setManualTrendDraft(e.target.value as 'up' | 'flat' | 'down' | 'unknown')}
                                    >
                                      <option value="up">趋势上行 (up)</option>
                                      <option value="flat">横盘震荡 (flat)</option>
                                      <option value="down">趋势下行 (down)</option>
                                      <option value="unknown">待更新 (unknown)</option>
                                    </Select>
                                    <input
                                      type="text"
                                      className="rwb-logic-input"
                                      placeholder="备注（如：创阶段新高 / 跌破20日线）"
                                      value={manualNoteDraft}
                                      onChange={(e) => setManualNoteDraft(e.target.value)}
                                    />
                                    <div className="rwb-logic-inline-actions">
                                      <Button variant="primary" size="sm" onClick={() => { void handleSaveManualAnchor(anchor.symbol); }}>
                                        保存
                                      </Button>
                                      <Button variant="ghost" size="sm" onClick={() => setEditingAnchorSymbol(null)}>
                                        取消
                                      </Button>
                                    </div>
                                  </div>
                                ) : null}
                              </div>
                              {isManual && !isEditing ? (
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => {
                                    setEditingAnchorSymbol(anchor.symbol);
                                    const t = anchor.manual_trend;
                                    setManualTrendDraft(t === 'up' || t === 'flat' || t === 'down' ? t : 'unknown');
                                    setManualNoteDraft(anchor.manual_note || '');
                                  }}
                                >
                                  更新趋势
                                </Button>
                              ) : null}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {/* SW1 Industry Metrics */}
                  <div>
                    <div className="rwb-logic-section-head">
                      <h3>申万一级行业动量与拥挤度</h3>
                      {detail.industry_metrics_status ? (
                        <Badge tone="neutral" size="sm">{detail.industry_metrics_status}</Badge>
                      ) : null}
                    </div>
                    <DataTable
                      ariaLabel="主线申万行业指标"
                      columns={sw1Cols}
                      rows={sw1Rows}
                      dense
                      emptyTitle="暂无绑定行业动量数据"
                      emptyText="可在「编辑定锚」绑定申万一级行业名，挂载 PIT 湖或授权数据源后自动展示动量与拥挤度。"
                    />
                  </div>
                </div>
              ),
            },
            {
              value: 'materials',
              label: '资料与演变',
              badge: (detail.intakes?.length || 0) + (detail.linked_reports?.length || 0),
              panel: (
                <div className="rwb-logic-section-stack" style={{ paddingTop: 'var(--space-3)' }}>
                  {/* Linked Reports reverse links */}
                  <div data-logic-linked-reports="theme">
                    <div className="rwb-logic-section-head">
                      <h3>关联研究报告</h3>
                      <Button
                        variant="ghost"
                        size="sm"
                        pending={creatingDraft}
                        onClick={() => { void handleHandoffReportDraft(); }}
                      >
                        <ShellIcon name="document" className="ui-icon" />
                        转报告草稿
                      </Button>
                    </div>
                    {(detail.linked_reports || []).length === 0 ? (
                      <p className="rwb-logic-row-desc">
                        暂无已生成的关联研究报告，点击右上角「转报告草稿」可一键移交至报告中心。
                      </p>
                    ) : (
                      <div className="rwb-logic-list">
                        {(detail.linked_reports || []).map((rep) => (
                          <div key={rep.id} className="rwb-logic-row">
                            <div className="rwb-logic-row-main">
                              <div className="rwb-logic-row-head">
                                {rep.report_type ? (
                                  <Badge tone="neutral" size="sm">{rep.report_type}</Badge>
                                ) : null}
                                {rep.status ? (
                                  <Badge tone="info" size="sm">{rep.status}</Badge>
                                ) : null}
                                <button
                                  type="button"
                                  className="rwb-logic-link-btn"
                                  onClick={() => onNavigate(rep.href || '#/reports')}
                                >
                                  {rep.title}
                                </button>
                              </div>
                              {rep.summary ? <p className="rwb-logic-row-desc">{rep.summary}</p> : null}
                              <div className="rwb-logic-row-meta">
                                <span className="rwb-logic-num">
                                  {(rep.updated_at || rep.created_at || '').slice(0, 10) || '--'}
                                </span>
                              </div>
                            </div>
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => onNavigate(rep.href || '#/reports')}
                            >
                              <ShellIcon name="externalLink" className="ui-icon" />
                              打开报告
                            </Button>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="rwb-logic-section-head">
                    <h3>历史投料拆解与逻辑演变</h3>
                    <Button variant="primary" size="sm" onClick={() => onOpenIntake({ themeSlug: theme.slug })}>
                      <ShellIcon name="upload" className="ui-icon" />
                      向此主线投料
                    </Button>
                  </div>
                  {(detail.intakes || []).length === 0 ? (
                    <StateView variant="empty" title="暂无历史投料记录">
                      <p>通过「向此主线投料」导入行业深度 PPT、卖方周报或调研纪要。</p>
                    </StateView>
                  ) : (
                    <div className="rwb-logic-list">
                      {detail.intakes.map((batch) => (
                        <div key={batch.id} className="rwb-logic-row">
                          <div className="rwb-logic-row-main">
                            <div className="rwb-logic-row-head">
                              <Badge tone={batch.review_status === 'committed' ? 'success' : 'warning'} size="sm">
                                {batch.review_status === 'committed' ? '已落库' : '待审阅'}
                              </Badge>
                              <h4 className="rwb-logic-row-title">{batch.title}</h4>
                            </div>
                            <div className="rwb-logic-row-meta">
                              <span>{batch.source_label || '未注明信源'}</span>
                              <span className="rwb-logic-num">{batch.doc_date || batch.created_at?.slice(0, 10) || '--'}</span>
                              {batch.target_symbol ? <span>标的：{batch.target_symbol}</span> : null}
                            </div>
                          </div>
                          <Button variant="secondary" size="sm" onClick={() => onOpenIntake({ batchId: batch.id })}>
                            查看拆解
                          </Button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ),
            },
          ]}
        />

        {/* Edit Theme Anchors Modal */}
        <GlassModal
          title={`编辑主线定锚 · ${theme.name}`}
          open={editOpen}
          onClose={() => setEditOpen(false)}
          size="md"
          footer={
            <div className="rwb-logic-modal-actions">
              <Button variant="ghost" size="sm" onClick={() => setEditOpen(false)} disabled={savingTheme}>取消</Button>
              <Button variant="primary" size="sm" pending={savingTheme} onClick={(e) => { void handleSaveThemeEdit(e as unknown as FormEvent); }}>
                保存
              </Button>
            </div>
          }
        >
          <form className="rwb-logic-form-grid" onSubmit={(e) => { void handleSaveThemeEdit(e); }}>
            <Field label="核心研究问题" className="rwb-logic-form-full">
              {(attrs) => (
                <input {...attrs} type="text" className="rwb-logic-input" value={editQuestion} onChange={(e) => setEditQuestion(e.target.value)} />
              )}
            </Field>
            <Field label="当前 Beta 阶段">
              {(attrs) => (
                <Select {...attrs} value={editBetaStage} onChange={(e) => setEditBetaStage(e.target.value as BetaStage)}>
                  {(Object.keys(BETA_STAGE_META) as BetaStage[]).map((k) => (
                    <option key={k} value={k}>{BETA_STAGE_META[k].label}</option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="定价权阶段">
              {(attrs) => (
                <Select {...attrs} value={editPricingPower} onChange={(e) => setEditPricingPower(e.target.value as PricingPowerStage)}>
                  {(Object.keys(PRICING_POWER_META) as PricingPowerStage[]).map((k) => (
                    <option key={k} value={k}>{PRICING_POWER_META[k]}</option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Beta 阶段判断依据" className="rwb-logic-form-full">
              {(attrs) => (
                <input {...attrs} type="text" className="rwb-logic-input" value={editBetaNote} onChange={(e) => setEditBetaNote(e.target.value)} />
              )}
            </Field>
            <Field label="主用估值锚" className="rwb-logic-form-full">
              {(attrs) => (
                <input {...attrs} type="text" className="rwb-logic-input" placeholder="如：PB 历史分位 + 合约价二阶导" value={editValAnchor} onChange={(e) => setEditValAnchor(e.target.value)} />
              )}
            </Field>
            <Field label="明确禁用锚" className="rwb-logic-form-full">
              {(attrs) => (
                <input {...attrs} type="text" className="rwb-logic-input" placeholder="如：禁用低 PE 抄底（周期顶部低 PE 陷阱）" value={editForbidAnchor} onChange={(e) => setEditForbidAnchor(e.target.value)} />
              )}
            </Field>
            <Field label="全球前瞻锚（逗号分隔，支持 代码:名称）" className="rwb-logic-form-full">
              {(attrs) => (
                <input {...attrs} type="text" className="rwb-logic-input" placeholder="MU.US: 美光, WDC.US: 西数, 000660.KS: SK海力士" value={editGlobalAnchors} onChange={(e) => setEditGlobalAnchors(e.target.value)} />
              )}
            </Field>
            <Field label="绑定申万一级行业（顿号/逗号分隔）" className="rwb-logic-form-full">
              {(attrs) => (
                <input {...attrs} type="text" className="rwb-logic-input" placeholder="电子、通信、机械设备" value={editSw1} onChange={(e) => setEditSw1(e.target.value)} />
              )}
            </Field>
          </form>
        </GlassModal>

        {/* Quick Add Bound Entity Modal */}
        <GlassModal
          title={`添加标的至「${theme.name}」`}
          open={addEntityOpen}
          onClose={() => setAddEntityOpen(false)}
          size="sm"
          footer={
            <div className="rwb-logic-modal-actions">
              <Button variant="ghost" size="sm" onClick={() => setAddEntityOpen(false)} disabled={addingEntity}>取消</Button>
              <Button variant="primary" size="sm" pending={addingEntity} onClick={(e) => { void handleQuickAddEntity(e as unknown as FormEvent); }}>
                保存
              </Button>
            </div>
          }
        >
          <form className="rwb-logic-form-grid" onSubmit={(e) => { void handleQuickAddEntity(e); }}>
            <Field label="证券代码" required className="rwb-logic-form-full">
              {(attrs) => (
                <input {...attrs} type="text" className="rwb-logic-input" placeholder="如 002290.SZ / 688008.SH" value={entSymbol} onChange={(e) => setEntSymbol(e.target.value)} />
              )}
            </Field>
            <Field label="标的名称" required className="rwb-logic-form-full">
              {(attrs) => (
                <input {...attrs} type="text" className="rwb-logic-input" placeholder="如 禾盛新材" value={entName} onChange={(e) => setEntName(e.target.value)} />
              )}
            </Field>
            <Field label="初始阶段" className="rwb-logic-form-full">
              {(attrs) => (
                <Select {...attrs} value={entStage} onChange={(e) => setEntStage(e.target.value as LifecycleStage)}>
                  {(Object.keys(LIFECYCLE_STAGE_META) as LifecycleStage[]).map((k) => (
                    <option key={k} value={k}>{LIFECYCLE_STAGE_META[k].label}</option>
                  ))}
                </Select>
              )}
            </Field>
          </form>
        </GlassModal>
      </div>
    );
  }

  // ==================== LIST VIEW ====================
  return (
    <div className="rwb-logic-section-stack" data-logic-themes-view="true">
      {listError ? (
        <StatusBanner
          tone="danger"
          title="主线列表加载异常"
          actions={<Button variant="ghost" size="sm" onClick={() => { void loadList(undefined, true); }}>重试</Button>}
        >
          {listError}
        </StatusBanner>
      ) : null}

      <div className="rwb-logic-toolbar">
        <div className="rwb-logic-toolbar-group">
          <input
            type="search"
            className="rwb-logic-input rwb-logic-search-input"
            aria-label="搜索主线名称、核心问题或估值锚"
            placeholder="搜索主线名称、核心问题或估值锚…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <SegmentedControl
            label="研究域筛选"
            hideLegend
            size="sm"
            value={domainFilter}
            options={[
              { value: 'all', label: '全部' },
              { value: 'industry', label: '产业' },
              { value: 'macro', label: '宏观' },
              { value: 'commodity', label: '大宗' },
              { value: 'liquidity', label: '流动性' },
              { value: 'strategy', label: '策略' },
            ]}
            onChange={setDomainFilter}
          />
          <Select
            aria-label="按 Beta 阶段筛选"
            value={betaFilter}
            onChange={(e) => setBetaFilter(e.target.value)}
          >
            <option value="all">全部 Beta 阶段</option>
            {(Object.keys(BETA_STAGE_META) as BetaStage[]).map((k) => (
              <option key={k} value={k}>{BETA_STAGE_META[k].label}</option>
            ))}
          </Select>
        </div>

        <div className="rwb-logic-toolbar-group">
          <Button variant="primary" size="sm" onClick={() => setCreateOpen(true)}>
            <ShellIcon name="plus" className="ui-icon" />
            新建主线
          </Button>
          <RefreshButton label="刷新" loading={listRefreshing} onClick={() => { void loadList(undefined, true); }} />
        </div>
      </div>

      {listLoading && themes.length === 0 ? (
        <StateView variant="loading" layout="cards" title="正在加载主线图谱" />
      ) : filteredThemes.length === 0 ? (
        <StateView
          variant="empty"
          title="没有匹配的主线"
          action={
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setQuery('');
                setDomainFilter('all');
                setBetaFilter('all');
              }}
            >
              重置筛选
            </Button>
          }
        >
          <p>可调整筛选条件，或点击「新建主线」建立新的慢变量研究体系。</p>
        </StateView>
      ) : (
        <div className="rwb-logic-theme-grid">
          {filteredThemes.map((theme) => {
            const betaMeta = BETA_STAGE_META[theme.beta_stage] || { label: theme.beta_stage, tone: 'neutral' as const };
            return (
              <button
                key={theme.slug}
                type="button"
                className="rwb-logic-theme-card"
                data-logic-theme-card={theme.slug}
                onClick={() => onNavigate(`#/frameworks/themes/${encodeURIComponent(theme.slug)}`)}
              >
                <div className="rwb-logic-theme-card-head">
                  <div className="rwb-logic-inline-actions">
                    <Badge tone="neutral" size="sm">{THEME_DOMAIN_META[theme.domain]?.shortLabel || theme.domain}</Badge>
                    <span className="rwb-logic-muted" style={{ fontSize: 'var(--text-xs)' }}>
                      {originLabel(theme.origin)}
                    </span>
                  </div>
                  <Badge tone={betaMeta.tone} size="sm">{betaMeta.label}</Badge>
                </div>

                <h3 className="rwb-logic-theme-card-title rwb-logic-ellipsis" data-tooltip={theme.name}>
                  {theme.name}
                </h3>
                <p className="rwb-logic-row-desc rwb-logic-clamp-2" data-tooltip={theme.question || undefined}>
                  {theme.question || '尚未填写核心研究问题'}
                </p>

                {(theme.valuation_anchor || theme.forbidden_anchor) ? (
                  <div className="rwb-logic-anchor-pair">
                    {theme.valuation_anchor ? (
                      <div className="rwb-logic-anchor-row">
                        <span className="rwb-logic-anchor-tag">主锚</span>
                        <span className="rwb-logic-ellipsis" data-tooltip={theme.valuation_anchor}>
                          {theme.valuation_anchor}
                        </span>
                      </div>
                    ) : null}
                    {theme.forbidden_anchor ? (
                      <div className="rwb-logic-anchor-row">
                        <span className="rwb-logic-anchor-tag">禁锚</span>
                        <span className="rwb-logic-ellipsis rwb-logic-warning" data-tooltip={theme.forbidden_anchor}>
                          {theme.forbidden_anchor}
                        </span>
                      </div>
                    ) : null}
                  </div>
                ) : null}

                {theme.global_anchors && theme.global_anchors.length > 0 ? (
                  <div className="rwb-logic-chip-row">
                    {theme.global_anchors.slice(0, 4).map((a) => (
                      <span key={a.symbol} className="rwb-logic-chip rwb-logic-mono">
                        {a.symbol}
                      </span>
                    ))}
                  </div>
                ) : null}

                <div className="rwb-logic-theme-card-foot">
                  <span className="rwb-logic-num">节点 {theme.node_count ?? theme.nodes?.length ?? 0}</span>
                  <span className="rwb-logic-num">标的 {theme.entity_count ?? 0}</span>
                  <span className={`rwb-logic-num ${(theme.open_conflict_count ?? theme.conflict_count ?? 0) > 0 ? 'rwb-logic-warning' : ''}`}>
                    分歧 {theme.open_conflict_count ?? theme.conflict_count ?? 0}
                  </span>
                  <span className={`rwb-logic-num ${(theme.overdue_count ?? 0) > 0 ? 'rwb-logic-danger' : ''}`}>
                    到期 {theme.overdue_count ?? 0}
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      )}

      {/* Create New Theme Modal */}
      <GlassModal
        title="新建研究主线"
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        size="md"
        footer={
          <div className="rwb-logic-modal-actions">
            <Button variant="ghost" size="sm" onClick={() => setCreateOpen(false)} disabled={creating}>取消</Button>
            <Button variant="primary" size="sm" pending={creating} onClick={(e) => { void handleCreateTheme(e as unknown as FormEvent); }}>
              保存
            </Button>
          </div>
        }
      >
        <form className="rwb-logic-form-grid" onSubmit={(e) => { void handleCreateTheme(e); }}>
          <Field label="主线名称" required>
            {(attrs) => (
              <input {...attrs} type="text" className="rwb-logic-input" placeholder="如：AI 端侧硬件 / 固态电池" value={newName} onChange={(e) => setNewName(e.target.value)} />
            )}
          </Field>
          <Field label="研究域">
            {(attrs) => (
              <Select {...attrs} value={newDomain} onChange={(e) => setNewDomain(e.target.value as ThemeDomain)}>
                {(Object.keys(THEME_DOMAIN_META) as ThemeDomain[]).map((k) => (
                  <option key={k} value={k}>{THEME_DOMAIN_META[k].label}</option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="当前 Beta 阶段">
            {(attrs) => (
              <Select {...attrs} value={newBetaStage} onChange={(e) => setNewBetaStage(e.target.value as BetaStage)}>
                {(Object.keys(BETA_STAGE_META) as BetaStage[]).map((k) => (
                  <option key={k} value={k}>{BETA_STAGE_META[k].label}</option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="定价权阶段">
            {(attrs) => (
              <Select {...attrs} value={newPricingPower} onChange={(e) => setNewPricingPower(e.target.value as PricingPowerStage)}>
                {(Object.keys(PRICING_POWER_META) as PricingPowerStage[]).map((k) => (
                  <option key={k} value={k}>{PRICING_POWER_META[k]}</option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="核心研究问题" className="rwb-logic-form-full">
            {(attrs) => (
              <input {...attrs} type="text" className="rwb-logic-input" placeholder="一句话概括本主线当前最核心的定价变量…" value={newQuestion} onChange={(e) => setNewQuestion(e.target.value)} />
            )}
          </Field>
          <Field label="主用估值锚" className="rwb-logic-form-full">
            {(attrs) => (
              <input {...attrs} type="text" className="rwb-logic-input" placeholder="如：PB 历史分位 + 合约价二阶导" value={newValAnchor} onChange={(e) => setNewValAnchor(e.target.value)} />
            )}
          </Field>
          <Field label="明确禁用锚" className="rwb-logic-form-full">
            {(attrs) => (
              <input {...attrs} type="text" className="rwb-logic-input" placeholder="如：禁用低 PE 抄底" value={newForbidAnchor} onChange={(e) => setNewForbidAnchor(e.target.value)} />
            )}
          </Field>
          <Field label="全球前瞻锚（逗号分隔）" className="rwb-logic-form-full">
            {(attrs) => (
              <input {...attrs} type="text" className="rwb-logic-input" placeholder="NVDA.US: 英伟达, TSLA.US: 特斯拉" value={newGlobalAnchors} onChange={(e) => setNewGlobalAnchors(e.target.value)} />
            )}
          </Field>
          <Field label="申万一级行业（顿号/逗号分隔）" className="rwb-logic-form-full">
            {(attrs) => (
              <input {...attrs} type="text" className="rwb-logic-input" placeholder="电子、机械设备" value={newSw1} onChange={(e) => setNewSw1(e.target.value)} />
            )}
          </Field>
        </form>
      </GlassModal>
    </div>
  );
}
