import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  CopyableCode,
  Field,
  GlassModal,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  Tabs,
  ToggleSwitch,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { DataTable, type DataTableColumn, type DataTableRow } from './workspace-utils';
import {
  createLogicClaim,
  createLogicEntity,
  createLogicReportDraft,
  dispatchHarnessCommittee,
  fetchLogicEntities,
  fetchLogicEntityDetail,
  fmtNumber,
  fmtSignedPct,
  recomputeLogicAttribution,
  runEntityForensicScan,
  saveLogicReportDraftHandoff,
  updateEntityResonance,
  updateLogicClaim,
  updateLogicEntity,
} from './logic-api';
import {
  CLAIM_KIND_META,
  CLAIM_STATUS_META,
  EVIDENCE_TIER_META,
  FORENSIC_LAYER2_ITEMS,
  LIFECYCLE_STAGE_META,
  RESONANCE_DIMENSIONS,
  RESONANCE_STANCE_META,
  SOURCE_TYPE_LABELS,
  STANCE_META,
  VERDICT_TIER_META,
  type BetaAlphaRule,
  type BusinessPurityItem,
  type ClaimKind,
  type ClaimStance,
  type EvidenceTier,
  type ForensicCheckStatus,
  type ForensicLayer2Map,
  type ForensicScanResult,
  type LifecycleStage,
  type LogicEntityDetail,
  type LogicEntitySummary,
  type LogicThemeSummary,
  type RedTeamQuestion,
  type ResonanceDimensionId,
  type ResonanceStance,
  type SevenDimOverrides,
  type VerdictTier,
} from './logic-types';

export interface LogicEntitiesViewProps {
  entityId?: string | null;
  entityTab?: string | null;
  entityStageFilter?: string | null;
  refreshTick: number;
  themes: LogicThemeSummary[];
  onNavigate: (hash: string) => void;
  onOpenIntake: (opts?: { batchId?: string | null; themeSlug?: string | null; symbol?: string | null }) => void;
}

const VALID_ENTITY_TABS = new Set(['claims', 'forensic', 'resonance', 'evidence']);

function matchesStageFilter(stage: LifecycleStage, filter: string): boolean {
  if (!filter || filter === 'all') return true;
  if (filter === 'watchlist') {
    return stage === 'watchlist_dormant' || stage === 'watchlist_triggered';
  }
  return stage === stageFilterValue(filter);
}

function stageFilterValue(raw: string): string {
  return raw;
}

export function LogicEntitiesView({
  entityId = null,
  entityTab = null,
  entityStageFilter = null,
  refreshTick,
  themes,
  onNavigate,
  onOpenIntake,
}: LogicEntitiesViewProps) {
  // List state
  const [entities, setEntities] = useState<LogicEntitySummary[]>([]);
  const [listLoading, setListLoading] = useState(true);
  const [listRefreshing, setListRefreshing] = useState(false);
  const [listError, setListError] = useState('');
  const [stageFilter, setStageFilter] = useState(entityStageFilter || 'all');
  const [themeFilter, setThemeFilter] = useState('all');
  const [query, setQuery] = useState('');
  const [promotingId, setPromotingId] = useState<string | null>(null);

  // Create Entity / Watchlist modal
  const [createOpen, setCreateOpen] = useState(false);
  const [newSymbol, setNewSymbol] = useState('');
  const [newName, setNewName] = useState('');
  const [newThemeSlug, setNewThemeSlug] = useState('');
  const [newStage, setNewStage] = useState<LifecycleStage>('tracking');
  const [newVerdict, setNewVerdict] = useState<VerdictTier>('unrated');
  const [newFootprints, setNewFootprints] = useState('');
  const [newEventTrigger, setNewEventTrigger] = useState('');
  const [newVolumeTrigger, setNewVolumeTrigger] = useState('');
  const [creating, setCreating] = useState(false);

  // Detail state
  const [detail, setDetail] = useState<LogicEntityDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailRefreshing, setDetailRefreshing] = useState(false);
  const [detailError, setDetailError] = useState('');
  const resolvedTab = entityTab && VALID_ENTITY_TABS.has(entityTab) ? entityTab : 'claims';
  const [activeTab, setActiveTab] = useState<string>(resolvedTab);

  // Editable forensic / discipline / red-team / purity state
  const [layer2Draft, setLayer2Draft] = useState<ForensicLayer2Map>({});
  const [betaAlphaDraft, setBetaAlphaDraft] = useState<BetaAlphaRule>({});
  const [purityDraft, setPurityDraft] = useState<BusinessPurityItem[]>([]);
  const [redTeamDraft, setRedTeamDraft] = useState<RedTeamQuestion[]>([]);
  const [newRedTeamQ, setNewRedTeamQ] = useState('');
  const [savingEntity, setSavingEntity] = useState(false);
  const [scanningForensic, setScanningForensic] = useState(false);
  const [scanResult, setScanResult] = useState<ForensicScanResult | null>(null);

  // Editable seven-dim resonance state
  const [resonanceDraft, setResonanceDraft] = useState<SevenDimOverrides>({});
  const [savingResonance, setSavingResonance] = useState(false);

  // Add claim inline form
  const [addingClaim, setAddingClaim] = useState(false);
  const [claimTitle, setClaimTitle] = useState('');
  const [claimKind, setClaimKind] = useState<ClaimKind>('milestone');
  const [claimTier, setClaimTier] = useState<EvidenceTier>('L2');
  const [claimStance, setClaimStance] = useState<ClaimStance>('bullish');
  const [claimMetric, setClaimMetric] = useState('');
  const [claimDeadline, setClaimDeadline] = useState('');
  const [claimSource, setClaimSource] = useState('');
  const [submittingClaim, setSubmittingClaim] = useState(false);

  // Report draft handoff & attribution recompute
  const [creatingDraft, setCreatingDraft] = useState(false);
  const [recomputingAttr, setRecomputingAttr] = useState(false);

  useEffect(() => {
    setActiveTab(resolvedTab);
  }, [resolvedTab]);

  useEffect(() => {
    if (entityStageFilter) setStageFilter(entityStageFilter);
  }, [entityStageFilter]);

  const hydrateDetailDrafts = useCallback((loaded: LogicEntityDetail) => {
    const ent = loaded.entity;
    const nextL2: ForensicLayer2Map = {};
    for (const def of FORENSIC_LAYER2_ITEMS) {
      const existing = ent.forensic_layer2?.[def.key];
      const rawStatus = existing?.status;
      const normalizedStatus: ForensicCheckStatus =
        rawStatus === 'ok' || rawStatus === 'warn' || rawStatus === 'danger' ? rawStatus : 'unknown';
      nextL2[def.key] = {
        label: def.label,
        status: normalizedStatus,
        note: existing?.note || existing?.evidence || '',
        evidence: existing?.evidence || '',
      };
    }
    setLayer2Draft(nextL2);
    setBetaAlphaDraft({ ...(ent.beta_alpha_rule || {}) });
    setPurityDraft(Array.isArray(ent.business_purity) ? ent.business_purity.map((p) => ({ ...p })) : []);
    setRedTeamDraft(Array.isArray(ent.red_team_questions) ? ent.red_team_questions.map((q) => ({ ...q })) : []);

    const nextRes: SevenDimOverrides = {};
    for (const dim of RESONANCE_DIMENSIONS) {
      const merged = loaded.merged_seven_dim?.[dim.id];
      const override = ent.seven_dim_overrides?.[dim.id];
      nextRes[dim.id] = {
        stance: (override?.stance || merged?.stance || 'unknown') as ResonanceStance,
        note: override?.note ?? merged?.note ?? '',
      };
    }
    setResonanceDraft(nextRes);
  }, []);

  const loadList = useCallback(async (signal?: AbortSignal, silent = false) => {
    if (silent) setListRefreshing(true);
    else if (entities.length === 0) setListLoading(true);
    setListError('');
    try {
      const res = await fetchLogicEntities({}, signal);
      setEntities(res.items);
    } catch (err: unknown) {
      if (err && typeof err === 'object' && 'name' in err && (err as { name?: string }).name === 'AbortError') {
        return;
      }
      setListError(err instanceof Error ? err.message : '加载标的库失败');
    } finally {
      setListLoading(false);
      setListRefreshing(false);
    }
  }, [entities.length]);

  const loadDetail = useCallback(async (idOrSym: string, signal?: AbortSignal, silent = false) => {
    if (silent) setDetailRefreshing(true);
    else setDetailLoading(true);
    setDetailError('');
    try {
      const loaded = await fetchLogicEntityDetail(idOrSym, signal);
      setDetail(loaded);
      hydrateDetailDrafts(loaded);
    } catch (err: unknown) {
      if (err && typeof err === 'object' && 'name' in err && (err as { name?: string }).name === 'AbortError') {
        return;
      }
      setDetailError(err instanceof Error ? err.message : '加载标的档案失败');
    } finally {
      setDetailLoading(false);
      setDetailRefreshing(false);
    }
  }, [hydrateDetailDrafts]);

  useEffect(() => {
    const controller = new AbortController();
    if (entityId) {
      const same = detail?.entity?.id === entityId || detail?.entity?.symbol === entityId;
      setScanResult(null);
      void loadDetail(entityId, controller.signal, same);
    } else {
      void loadList(controller.signal, entities.length > 0);
    }
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [entityId, refreshTick]);

  const filteredEntities = useMemo(() => {
    const q = query.trim().toLowerCase();
    return entities.filter((ent) => {
      if (!matchesStageFilter(ent.lifecycle_stage, stageFilter)) return false;
      if (themeFilter !== 'all' && ent.primary_theme_slug !== themeFilter) return false;
      if (!q) return true;
      return (
        ent.symbol.toLowerCase().includes(q) ||
        ent.name.toLowerCase().includes(q) ||
        (ent.primary_theme_name || ent.primary_theme_slug || '').toLowerCase().includes(q)
      );
    });
  }, [entities, stageFilter, themeFilter, query]);

  const handleCreateEntity = async (e: FormEvent) => {
    e.preventDefault();
    if (!newSymbol.trim() || !newName.trim()) {
      notifyToast('请填写标的代码与名称', { tone: 'warning' });
      return;
    }
    const isWatchlist = newStage === 'watchlist_dormant' || newStage === 'watchlist_triggered';
    setCreating(true);
    try {
      const created = await createLogicEntity({
        symbol: newSymbol.trim().toUpperCase(),
        name: newName.trim(),
        primary_theme_slug: newThemeSlug || null,
        lifecycle_stage: newStage,
        verdict_tier: isWatchlist && newVerdict === 'unrated' ? 'event_only' : newVerdict,
        ...(isWatchlist
          ? {
              watchlist_rules: {
                footprints: newFootprints
                  .split(/[,，、\n]+/)
                  .map((s) => s.trim())
                  .filter(Boolean),
                event_trigger: newEventTrigger.trim(),
                volume_trigger: newVolumeTrigger.trim(),
                event_hit: newStage === 'watchlist_triggered',
                volume_hit: newStage === 'watchlist_triggered',
                short_term_only: true,
              },
            }
          : {}),
      });
      setCreateOpen(false);
      setNewSymbol('');
      setNewName('');
      setNewFootprints('');
      setNewEventTrigger('');
      setNewVolumeTrigger('');
      notifyToast(`已创建标的档案「${created.name}」`, { tone: 'success' });
      onNavigate(`#/frameworks/entities/${encodeURIComponent(created.id)}`);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '新建标的失败', { tone: 'error' });
    } finally {
      setCreating(false);
    }
  };

  const handlePromoteWatchlist = async (ent: LogicEntitySummary, fromDetail = false) => {
    setPromotingId(ent.id);
    try {
      await updateLogicEntity(ent.id, {
        expected_revision: ent.revision,
        lifecycle_stage: 'tracking',
      });
      notifyToast(`「${ent.name}」已晋升至在研跟踪，原笔记与证据零丢失`, { tone: 'success' });
      if (fromDetail) {
        await loadDetail(ent.id, undefined, true);
      } else {
        await loadList(undefined, true);
      }
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '晋升失败', { tone: 'error' });
    } finally {
      setPromotingId(null);
    }
  };

  const handleUpdateLifecycleOrVerdict = async (patch: { lifecycle_stage?: LifecycleStage; verdict_tier?: VerdictTier }) => {
    if (!detail) return;
    setSavingEntity(true);
    try {
      await updateLogicEntity(detail.entity.id, {
        expected_revision: detail.entity.revision,
        ...patch,
      });
      notifyToast('标的定性与阶段已同步更新', { tone: 'success' });
      await loadDetail(detail.entity.id, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '更新失败', { tone: 'error' });
    } finally {
      setSavingEntity(false);
    }
  };

  const handleToggleWatchlistHit = async (field: 'event_hit' | 'volume_hit', checked: boolean) => {
    if (!detail) return;
    const prevRules = detail.entity.watchlist_rules || {};
    const nextRules = {
      ...prevRules,
      [field]: checked,
      short_term_only: true,
    };
    const bothHit = Boolean(nextRules.event_hit && nextRules.volume_hit);
    const nextStage: LifecycleStage = bothHit ? 'watchlist_triggered' : 'watchlist_dormant';
    setSavingEntity(true);
    try {
      await updateLogicEntity(detail.entity.id, {
        expected_revision: detail.entity.revision,
        watchlist_rules: nextRules,
        lifecycle_stage: nextStage,
      });
      notifyToast(bothHit ? '双触发已命中，已切换为「观察池·唤醒」并推送至今日裁决' : '观察池触发状态已更新', {
        tone: bothHit ? 'warning' : 'success',
      });
      await loadDetail(detail.entity.id, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '更新触发状态失败', { tone: 'error' });
    } finally {
      setSavingEntity(false);
    }
  };

  const handleSaveForensic = async () => {
    if (!detail) return;
    setSavingEntity(true);
    try {
      const cleanedPurity = purityDraft
        .filter((p) => p.segment.trim())
        .map((p) => ({
          segment: p.segment.trim(),
          revenue_pct: p.revenue_pct ?? null,
          direction: p.direction || ('core_growth' as const),
          note: p.note || '',
        }));
      const cleanedRedTeam = redTeamDraft
        .filter((q) => q.question.trim())
        .map((q, idx) => ({
          id: q.id || `rt_${idx + 1}`,
          question: q.question.trim(),
          category: q.category || 'forensic',
          asked: Boolean(q.asked),
          answer: q.answer || '',
        }));
      await updateLogicEntity(detail.entity.id, {
        expected_revision: detail.entity.revision,
        forensic_layer2: layer2Draft,
        beta_alpha_rule: betaAlphaDraft,
        business_purity: cleanedPurity,
        red_team_questions: cleanedRedTeam,
      });
      notifyToast('二层法证排雷、仓位纪律与红队追问已保存', { tone: 'success' });
      await loadDetail(detail.entity.id, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '保存失败', { tone: 'error' });
    } finally {
      setSavingEntity(false);
    }
  };

  const handleForensicScan = async () => {
    if (!detail) return;
    setScanningForensic(true);
    try {
      const result = await runEntityForensicScan(detail.entity.id);
      setScanResult(result);
      notifyToast('一键法证体检已完成', { tone: 'success' });
      await loadDetail(detail.entity.id, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '法证体检执行失败', { tone: 'error' });
    } finally {
      setScanningForensic(false);
    }
  };

  const handleSaveResonance = async () => {
    if (!detail) return;
    setSavingResonance(true);
    try {
      await updateEntityResonance(detail.entity.symbol, resonanceDraft, detail.entity.name);
      notifyToast('七维共振已落库并与资产看盘页实时同步', { tone: 'success' });
      await loadDetail(detail.entity.id, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '七维共振保存失败', { tone: 'error' });
    } finally {
      setSavingResonance(false);
    }
  };

  const handleAddClaim = async (e: FormEvent) => {
    e.preventDefault();
    if (!detail || !claimTitle.trim()) return;
    setSubmittingClaim(true);
    try {
      await createLogicClaim({
        target_kind: 'entity',
        target_id: detail.entity.id,
        claim_kind: claimKind,
        evidence_tier: claimTier,
        stance: claimStance,
        title: claimTitle.trim(),
        verify_metric: claimMetric.trim(),
        verify_deadline: claimDeadline.trim() || null,
        source_label: claimSource.trim() || '主观研判',
      });
      setClaimTitle('');
      setClaimMetric('');
      setClaimDeadline('');
      setClaimSource('');
      setAddingClaim(false);
      notifyToast('已新增标的假设/硬条款', { tone: 'success' });
      await loadDetail(detail.entity.id, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '新增失败', { tone: 'error' });
    } finally {
      setSubmittingClaim(false);
    }
  };

  const handleClaimVerdict = async (claimId: string, status: 'supported' | 'refuted' | 'dismissed') => {
    if (!detail) return;
    try {
      await updateLogicClaim(claimId, { status });
      notifyToast('假设验证状态已更新', { tone: 'success' });
      await loadDetail(detail.entity.id, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '更新失败', { tone: 'error' });
    }
  };

  const handleHandoffReportDraft = async () => {
    if (!detail) return;
    setCreatingDraft(true);
    try {
      const draft = await createLogicReportDraft({
        target_kind: 'entity',
        target_id: detail.entity.id,
      });
      saveLogicReportDraftHandoff(draft);
      notifyToast(`已生成标的草稿《${draft.title}》，正在移交报告中心`, { tone: 'success' });
      onNavigate('#/reports?from=logic');
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '生成报告草稿失败', { tone: 'error' });
    } finally {
      setCreatingDraft(false);
    }
  };

  const handleRecomputeAttribution = async () => {
    if (!detail) return;
    setRecomputingAttr(true);
    try {
      const res = await recomputeLogicAttribution();
      notifyToast(
        `归因重算完成：更新 ${res.links_updated} 条持仓链路与 ${res.sources_updated} 个信源信用`,
        { tone: 'success' },
      );
      await loadDetail(detail.entity.id, undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '归因重算失败', { tone: 'error' });
    } finally {
      setRecomputingAttr(false);
    }
  };

  const dispatchEntityCommittee = (preset: 'value-defense' | 'growth-trading') => {
    if (!detail) return;
    const ent = detail.entity;
    const redFlags = FORENSIC_LAYER2_ITEMS.filter((item) => layer2Draft[item.key]?.status === 'danger')
      .map((item) => `${item.label}: ${layer2Draft[item.key]?.note || '红灯'}`)
      .join('；');
    const prompt =
      preset === 'value-defense'
        ? [
            `请以「价值防错与红队投委会（巴菲特+芒格+克拉曼）」深度排雷标的 ${ent.name} (${ent.symbol})。`,
            `当前阶段：${LIFECYCLE_STAGE_META[ent.lifecycle_stage]?.label || ent.lifecycle_stage} | 定性：${VERDICT_TIER_META[ent.verdict_tier]?.label || ent.verdict_tier}`,
            detail.pit_layer1?.veto_triggered ? `一层 PIT 排雷否决：${(detail.pit_layer1.veto_reasons || []).join('；')}` : '',
            redFlags ? `二层资本局红灯：${redFlags}` : '',
            '请输出：1) 商业模式与治理硬伤诊断；2) 最致命的 5 个红队做空追问；3) 明确仓位隔离建议（能否配底仓或严格禁止长拿）。',
          ]
            .filter(Boolean)
            .join('\n')
        : [
            `请以「成长交易风控投委会（林奇+德鲁肯米勒+PTJ）」评估标的 ${ent.name} (${ent.symbol}) 的赔率与风控纪律。`,
            `当前阶段：${LIFECYCLE_STAGE_META[ent.lifecycle_stage]?.label || ent.lifecycle_stage} | 主线：${ent.primary_theme_name || ent.primary_theme_slug || '未绑定'}`,
            '请用 5:1 盈亏比、200 日均线趋势、绝不摊平原则，给出明确的入场触发条件、止损位纪律与退潮清仓优先级。',
          ].join('\n');

    dispatchHarnessCommittee({
      groupId: 'strategy',
      presetPerspectiveId: preset,
      prompt,
      statusMessage:
        preset === 'value-defense'
          ? `已装载「价值防错/红队」排查 ${ent.name}`
          : `已装载「成长交易风控」评估 ${ent.name}`,
    });
  };

  // ==================== DETAIL VIEW ====================
  if (entityId) {
    if (detailLoading && (!detail || (detail.entity.id !== entityId && detail.entity.symbol !== entityId))) {
      return <StateView variant="loading" layout="detail" title="正在加载标的深度档案" />;
    }
    if (detailError && !detail) {
      return (
        <StateView
          variant="error"
          title="标的档案加载失败"
          action={
            <div className="rwb-logic-inline-actions">
              <Button variant="ghost" onClick={() => onNavigate('#/frameworks/entities')}>返回标的库</Button>
              <Button variant="primary" onClick={() => { void loadDetail(entityId); }}>重试</Button>
            </div>
          }
        >
          <p>{detailError}</p>
        </StateView>
      );
    }
    if (!detail) return null;

    const ent = detail.entity;
    const stageMeta = LIFECYCLE_STAGE_META[ent.lifecycle_stage] || { label: ent.lifecycle_stage, tone: 'neutral' as const };
    const verdictMeta = VERDICT_TIER_META[ent.verdict_tier] || { label: ent.verdict_tier, tone: 'neutral' as const };
    const isWatchlist = ent.lifecycle_stage === 'watchlist_dormant' || ent.lifecycle_stage === 'watchlist_triggered';
    const pit = detail.pit_layer1;

    const sourceCols: DataTableColumn[] = [
      { key: 'name', label: '信源 / 团队', align: 'left' },
      { key: 'type', label: '类型', align: 'left' },
      { key: 'tier', label: '默认等级', align: 'left' },
      { key: 'intakes', label: '投料次', align: 'right' },
      { key: 'mismatch', label: 'L0 注水', align: 'right' },
      { key: 'record', label: '兑现 / 证伪', align: 'right' },
      { key: 'alpha', label: '60D 相对主线 Alpha', align: 'right' },
    ];

    const sourceRows: DataTableRow[] = (detail.sources || []).map((src) => {
      const decided = src.claims_supported + src.claims_refuted;
      const winRate =
        typeof src.win_rate_pct === 'number'
          ? src.win_rate_pct
          : decided > 0
            ? (src.claims_supported / decided) * 100
            : null;
      const alphaVal = src.avg_alpha_60d_pct;
      return {
        id: src.id,
        cells: {
          name: <strong>{src.name}</strong>,
          type: (
            <Badge tone="neutral" size="sm">
              {SOURCE_TYPE_LABELS[src.source_type] || src.source_type || '未分类'}
            </Badge>
          ),
          tier: <Badge tone={EVIDENCE_TIER_META[src.default_tier]?.tone || 'neutral'} size="sm">{src.default_tier}</Badge>,
          intakes: <span className="rwb-logic-num">{src.total_intakes}</span>,
          mismatch: (
            <span className={`rwb-logic-num ${src.l0_mismatch_count > 0 ? 'rwb-logic-danger' : ''}`}>
              {src.l0_mismatch_count}
            </span>
          ),
          record: (
            <span className="rwb-logic-num">
              {src.claims_supported} / {src.claims_refuted}
              {winRate !== null ? ` (${winRate.toFixed(0)}%)` : ''}
            </span>
          ),
          alpha: (
            <span
              className={`rwb-logic-num ${
                typeof alphaVal === 'number'
                  ? alphaVal > 0
                    ? 'rwb-logic-up'
                    : alphaVal < 0
                      ? 'rwb-logic-down'
                      : ''
                  : 'rwb-logic-muted'
              }`}
            >
              {fmtSignedPct(alphaVal)}
            </span>
          ),
        },
      };
    });

    return (
      <div className="rwb-logic-section-stack" data-logic-entity-detail={ent.symbol}>
        {/* Detail Header */}
        <div className="rwb-logic-detail-bar">
          <div className="rwb-logic-detail-title-wrap">
            <div className="rwb-logic-inline-actions">
              <Button variant="ghost" size="sm" onClick={() => onNavigate('#/frameworks/entities')}>
                <ShellIcon name="arrowLeft" className="ui-icon" />
                标的库
              </Button>
              {ent.primary_theme_slug ? (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => onNavigate(`#/frameworks/themes/${encodeURIComponent(ent.primary_theme_slug!)}`)}
                >
                  主线：{ent.primary_theme_name || ent.primary_theme_slug}
                </Button>
              ) : null}
            </div>
            <div className="rwb-logic-detail-title-line">
              <h2>{ent.name}</h2>
              <CopyableCode value={ent.symbol} label={`复制代码 ${ent.symbol}`} />
              <Badge tone={stageMeta.tone} size="sm">{stageMeta.label}</Badge>
              <Badge tone={verdictMeta.tone} size="sm">{verdictMeta.label}</Badge>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => onNavigate(`#/assets?asset=${encodeURIComponent(ent.symbol)}`)}
              >
                <ShellIcon name="externalLink" className="ui-icon" />
                看盘页
              </Button>
            </div>
          </div>

          <div className="rwb-logic-header-actions">
            <Select
              aria-label="切换生命周期阶段"
              value={ent.lifecycle_stage}
              disabled={savingEntity}
              onChange={(e) => { void handleUpdateLifecycleOrVerdict({ lifecycle_stage: e.target.value as LifecycleStage }); }}
            >
              {(Object.keys(LIFECYCLE_STAGE_META) as LifecycleStage[]).map((k) => (
                <option key={k} value={k}>{LIFECYCLE_STAGE_META[k].label}</option>
              ))}
            </Select>
            <Select
              aria-label="切换定性评级"
              value={ent.verdict_tier}
              disabled={savingEntity}
              onChange={(e) => { void handleUpdateLifecycleOrVerdict({ verdict_tier: e.target.value as VerdictTier }); }}
            >
              {(Object.keys(VERDICT_TIER_META) as VerdictTier[]).map((k) => (
                <option key={k} value={k}>{VERDICT_TIER_META[k].label}</option>
              ))}
            </Select>
            <Button
              variant="secondary"
              size="sm"
              pending={creatingDraft}
              data-logic-handoff-report="entity"
              onClick={() => { void handleHandoffReportDraft(); }}
            >
              <ShellIcon name="document" className="ui-icon" />
              转报告草稿
            </Button>
            <Button variant="secondary" size="sm" onClick={() => dispatchEntityCommittee('value-defense')}>
              <ShellIcon name="shield" className="ui-icon" />
              价值防错/红队
            </Button>
            <Button variant="secondary" size="sm" onClick={() => dispatchEntityCommittee('growth-trading')}>
              <ShellIcon name="spark" className="ui-icon" />
              成长交易风控
            </Button>
            <RefreshButton label="刷新" loading={detailRefreshing} onClick={() => { void loadDetail(ent.id, undefined, true); }} />
          </div>
        </div>

        {/* Watchlist Dual-Trigger & 1-Click Promotion Banner */}
        {isWatchlist ? (
          <StatusBanner
            tone={ent.lifecycle_stage === 'watchlist_triggered' ? 'warning' : 'info'}
            title={
              ent.lifecycle_stage === 'watchlist_triggered'
                ? '跨界观察池已唤醒 · 短线事件·禁当底仓'
                : '跨界观察池（休眠隔离）· 短线事件·禁当底仓'
            }
            actions={
              <Button
                variant="primary"
                size="sm"
                pending={promotingId === ent.id}
                onClick={() => { void handlePromoteWatchlist(ent, true); }}
              >
                晋升在研跟踪
              </Button>
            }
          >
            <div className="rwb-logic-toolbar-group" style={{ marginTop: 'var(--space-1)' }}>
              <label className="rwb-logic-checkbox-wrap">
                <input
                  type="checkbox"
                  className="rwb-logic-checkbox"
                  checked={Boolean(ent.watchlist_rules?.event_hit)}
                  disabled={savingEntity}
                  onChange={(e) => { void handleToggleWatchlistHit('event_hit', e.target.checked); }}
                />
                <span>事件触发命中：{ent.watchlist_rules?.event_trigger || '公告/催化落地'}</span>
              </label>
              <label className="rwb-logic-checkbox-wrap">
                <input
                  type="checkbox"
                  className="rwb-logic-checkbox"
                  checked={Boolean(ent.watchlist_rules?.volume_hit)}
                  disabled={savingEntity}
                  onChange={(e) => { void handleToggleWatchlistHit('volume_hit', e.target.checked); }}
                />
                <span>放量触发命中：{ent.watchlist_rules?.volume_trigger || '放量突破关键平台'}</span>
              </label>
            </div>
          </StatusBanner>
        ) : null}

        {/* 4 T2 Tabs */}
        <Tabs
          label="标的深度档案页签"
          gliding
          value={activeTab}
          onChange={(nextTab) => {
            setActiveTab(nextTab);
            onNavigate(`#/frameworks/entities/${encodeURIComponent(ent.id)}?tab=${encodeURIComponent(nextTab)}`);
          }}
          items={[
            {
              value: 'claims',
              label: '假设与证伪日历',
              badge: detail.claims?.length || 0,
              panel: (
                <div className="rwb-logic-section-stack" style={{ paddingTop: 'var(--space-3)' }}>
                  {/* Cross-Version Diff Cards */}
                  {(detail.version_diffs || []).length > 0 ? (
                    <div className="rwb-logic-section-stack">
                      {detail.version_diffs.map((diff, idx) => (
                        <StatusBanner
                          key={diff.batch_id || idx}
                          tone={diff.fake_undervaluation_flag ? 'danger' : 'info'}
                          title={
                            diff.fake_undervaluation_flag
                              ? '跨版本 Diff 假低估红灯：股价大幅回撤但远期假设分母未同步下修'
                              : `跨版本假设演变（${diff.prev_date || '--'} → ${diff.current_date || diff.batch_date || '--'}）`
                          }
                        >
                          <div>
                            股价变动 <strong className="rwb-logic-num">{fmtSignedPct(diff.price_chg_pct, 1)}</strong> ·
                            远期营收假设变动 <strong className="rwb-logic-num">{fmtSignedPct(diff.rev_assumption_chg_pct, 1)}</strong>
                          </div>
                          {diff.note ? <div>{diff.note}</div> : null}
                        </StatusBanner>
                      ))}
                    </div>
                  ) : null}

                  <div className="rwb-logic-section-head">
                    <h3>可证伪命题、里程碑与硬条款日历</h3>
                    <div className="rwb-logic-inline-actions">
                      <Button variant="secondary" size="sm" onClick={() => onOpenIntake({ symbol: ent.symbol, themeSlug: ent.primary_theme_slug })}>
                        <ShellIcon name="upload" className="ui-icon" />
                        投料拆解
                      </Button>
                      <Button variant="primary" size="sm" onClick={() => setAddingClaim((p) => !p)}>
                        <ShellIcon name="plus" className="ui-icon" />
                        {addingClaim ? '收起' : '新增假设/硬条款'}
                      </Button>
                    </div>
                  </div>

                  {addingClaim ? (
                    <form className="rwb-logic-well rwb-logic-form-grid" onSubmit={(e) => { void handleAddClaim(e); }}>
                      <Field label="标题" required className="rwb-logic-form-full">
                        {(attrs) => (
                          <input
                            {...attrs}
                            type="text"
                            className="rwb-logic-input"
                            placeholder="如：26H2 第三次增资并表落地 / 36 个月不注入硬条款"
                            value={claimTitle}
                            onChange={(e) => setClaimTitle(e.target.value)}
                          />
                        )}
                      </Field>
                      <Field label="类型">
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
                          <input {...attrs} type="date" className="rwb-logic-input" value={claimDeadline} onChange={(e) => setClaimDeadline(e.target.value)} />
                        )}
                      </Field>
                      <Field label="量化验证口径">
                        {(attrs) => (
                          <input {...attrs} type="text" className="rwb-logic-input" placeholder="如：公告正式并表 / 单季营收 > 5亿" value={claimMetric} onChange={(e) => setClaimMetric(e.target.value)} />
                        )}
                      </Field>
                      <Field label="信源出处">
                        {(attrs) => (
                          <input {...attrs} type="text" className="rwb-logic-input" placeholder="如：26H1 公告 / 某券商研报" value={claimSource} onChange={(e) => setClaimSource(e.target.value)} />
                        )}
                      </Field>
                      <div className="rwb-logic-form-full rwb-logic-modal-actions">
                        <Button variant="primary" size="sm" type="submit" pending={submittingClaim}>保存</Button>
                      </div>
                    </form>
                  ) : null}

                  {(detail.claims || []).length === 0 ? (
                    <StateView variant="empty" title="暂无标的假设与证伪日历">
                      <p>点击「投料拆解」导入 PPT/公告，或手动添加带截止期的核心假设与硬条款。</p>
                    </StateView>
                  ) : (
                    <div className="rwb-logic-list">
                      {detail.claims.map((claim) => (
                        <div key={claim.id} className="rwb-logic-row">
                          <div className="rwb-logic-row-main">
                            <div className="rwb-logic-row-head">
                              <Badge tone={CLAIM_KIND_META[claim.claim_kind]?.tone || 'neutral'} size="sm">
                                {CLAIM_KIND_META[claim.claim_kind]?.label || claim.claim_kind}
                              </Badge>
                              <Badge tone={EVIDENCE_TIER_META[claim.evidence_tier]?.tone || 'neutral'} size="sm">
                                {claim.evidence_tier}
                              </Badge>
                              <Badge tone={STANCE_META[claim.stance]?.tone || 'neutral'} size="sm">
                                {STANCE_META[claim.stance]?.label || claim.stance}
                              </Badge>
                              <Badge tone={CLAIM_STATUS_META[claim.status]?.tone || 'neutral'} size="sm">
                                {CLAIM_STATUS_META[claim.status]?.label || claim.status}
                              </Badge>
                              <h4 className="rwb-logic-row-title">{claim.title}</h4>
                            </div>
                            {claim.verify_metric || claim.body ? (
                              <p className="rwb-logic-row-desc">{claim.verify_metric || claim.body}</p>
                            ) : null}
                            <div className="rwb-logic-row-meta">
                              <span>信源：{claim.source_label || '--'}</span>
                              {claim.verify_deadline ? <span className="rwb-logic-num">截止：{claim.verify_deadline}</span> : null}
                              {claim.resolution_note ? <span>裁决：{claim.resolution_note}</span> : null}
                            </div>
                          </div>
                          {claim.status === 'open' || claim.status === 'overdue' ? (
                            <div className="rwb-logic-row-actions">
                              <Button variant="ghost" size="sm" onClick={() => { void handleClaimVerdict(claim.id, 'supported'); }}>
                                兑现
                              </Button>
                              <Button variant="danger" size="sm" onClick={() => { void handleClaimVerdict(claim.id, 'refuted'); }}>
                                证伪
                              </Button>
                              <Button variant="ghost" size="sm" onClick={() => { void handleClaimVerdict(claim.id, 'dismissed'); }}>
                                忽略
                              </Button>
                            </div>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ),
            },
            {
              value: 'forensic',
              label: '双层法证排雷与红队',
              panel: (
                <div className="rwb-logic-section-stack" style={{ paddingTop: 'var(--space-3)' }}>
                  {/* Action Header */}
                  <div className="rwb-logic-section-head">
                    <h3>一层 PIT 硬底盘 + 二层 8 项资本局排雷</h3>
                    <div className="rwb-logic-inline-actions">
                      <Button variant="secondary" size="sm" pending={scanningForensic} onClick={() => { void handleForensicScan(); }}>
                        <ShellIcon name="shield" className="ui-icon" />
                        一键法证体检
                      </Button>
                      <Button variant="primary" size="sm" pending={savingEntity} onClick={() => { void handleSaveForensic(); }}>
                        <ShellIcon name="save" className="ui-icon" />
                        保存排雷与纪律
                      </Button>
                    </div>
                  </div>

                  {scanResult ? (
                    <StatusBanner
                      tone={scanResult.detected_flags.some((f) => f.severity === 'danger') ? 'danger' : 'success'}
                      title={`法证体检结论 · ${scanResult.summary}`}
                      onDismiss={() => setScanResult(null)}
                    >
                      {scanResult.detected_flags.length > 0 ? (
                        <div className="rwb-logic-list">
                          {scanResult.detected_flags.map((f, idx) => (
                            <div key={`${f.key}-${idx}`}>
                              <strong>{f.label}</strong>：{f.detail}
                            </div>
                          ))}
                        </div>
                      ) : (
                        <span>未触发新增自动排雷红灯。</span>
                      )}
                    </StatusBanner>
                  ) : null}

                  {/* Layer 1 PIT Strip (flat hairline, NO vertical dividers) */}
                  <section className="rwb-logic-kpi-strip" aria-label="一层 PIT 排雷底盘">
                    <div className="rwb-logic-kpi-item">
                      <span className="rwb-logic-kpi-label">一层 PIT 湖状态</span>
                      <span className="rwb-logic-row-title">
                        {pit?.available ? (
                          pit.veto_triggered ? (
                            <Badge tone="danger" size="sm">触发排雷一票否决</Badge>
                          ) : (
                            <Badge tone="success" size="sm">底盘正常 ({pit.as_of_date || '--'})</Badge>
                          )
                        ) : (
                          <Badge tone="warning" size="sm">{pit?.reason || 'PIT 湖未挂载·降级'}</Badge>
                        )}
                      </span>
                      {pit?.veto_reasons?.length ? (
                        <span className="rwb-logic-kpi-meta rwb-logic-danger">{pit.veto_reasons.join('；')}</span>
                      ) : null}
                    </div>
                    <div className="rwb-logic-kpi-item">
                      <span className="rwb-logic-kpi-label">最新财报营收</span>
                      <span className="rwb-logic-kpi-value rwb-logic-num">
                        {pit?.latest_financial?.revenue_yi != null
                          ? `${fmtNumber(pit.latest_financial.revenue_yi, 2)} 亿`
                          : '--'}
                      </span>
                      <span className="rwb-logic-kpi-meta">{pit?.latest_financial?.report_date || '无财报快照'}</span>
                    </div>
                    <div className="rwb-logic-kpi-item">
                      <span className="rwb-logic-kpi-label">归母 / 扣非净利</span>
                      <span className="rwb-logic-kpi-value rwb-logic-num">
                        {pit?.latest_financial?.net_profit_yi != null
                          ? `${fmtNumber(pit.latest_financial.net_profit_yi, 2)} 亿`
                          : '--'}
                      </span>
                      <span className="rwb-logic-kpi-meta rwb-logic-num">
                        扣非 {pit?.latest_financial?.deduct_net_profit_yi != null ? `${fmtNumber(pit.latest_financial.deduct_net_profit_yi, 2)} 亿` : '--'}
                      </span>
                    </div>
                    <div className="rwb-logic-kpi-item">
                      <span className="rwb-logic-kpi-label">股东与质押底盘</span>
                      <span className="rwb-logic-row-desc">{pit?.holders_summary || '待一键法证体检拉取或手动核查'}</span>
                    </div>
                  </section>

                  {/* Layer 2 8-item Capital Scheme Checklist */}
                  <div className="rwb-logic-forensic-list">
                    {FORENSIC_LAYER2_ITEMS.map((item) => {
                      const entry = layer2Draft[item.key] || { status: 'unknown', note: '' };
                      return (
                        <div key={item.key} className="rwb-logic-forensic-row">
                          <div className="rwb-logic-forensic-label">
                            <strong>{item.label}</strong>
                            <small>{item.hint}</small>
                          </div>
                          <Select
                            aria-label={`${item.label}状态`}
                            value={entry.status}
                            onChange={(e) =>
                              setLayer2Draft((prev) => ({
                                ...prev,
                                [item.key]: { ...entry, status: e.target.value as ForensicCheckStatus },
                              }))
                            }
                          >
                            <option value="unknown">待核查</option>
                            <option value="ok">已排除（安全）</option>
                            <option value="warn">存疑观察</option>
                            <option value="danger">实锤红灯</option>
                          </Select>
                          <input
                            type="text"
                            className="rwb-logic-input"
                            aria-label={`${item.label}证据摘录`}
                            placeholder="记录公告原文、条款或实据摘录…"
                            value={entry.note}
                            onChange={(e) =>
                              setLayer2Draft((prev) => ({
                                ...prev,
                                [item.key]: { ...entry, note: e.target.value },
                              }))
                            }
                          />
                        </div>
                      );
                    })}
                  </div>

                  {/* Beta / Alpha Position Discipline & Business Purity */}
                  <div className="rwb-logic-grid-2">
                    <div className="rwb-logic-well">
                      <strong style={{ fontSize: 'var(--text-sm)' }}>Beta / Alpha 仓位隔离纪律</strong>
                      <Field label="顺风阶段策略">
                        {(attrs) => (
                          <input
                            {...attrs}
                            type="text"
                            className="rwb-logic-input"
                            placeholder="如：仅博弈主线情绪弹性，严格止盈"
                            value={betaAlphaDraft.upside_rule || ''}
                            onChange={(e) => setBetaAlphaDraft((p) => ({ ...p, upside_rule: e.target.value }))}
                          />
                        )}
                      </Field>
                      <Field label="退潮清仓优先级">
                        {(attrs) => (
                          <input
                            {...attrs}
                            type="text"
                            className="rwb-logic-input"
                            placeholder="如：退潮首位清仓 / 破 20 日线无条件离场"
                            value={betaAlphaDraft.drawdown_priority || ''}
                            onChange={(e) => setBetaAlphaDraft((p) => ({ ...p, drawdown_priority: e.target.value }))}
                          />
                        )}
                      </Field>
                      <ToggleSwitch
                        label="允许回调逢低加仓"
                        description="瑕疵沾 Beta 或短线事件标的必须关闭此项，严禁左侧摊平"
                        checked={Boolean(betaAlphaDraft.allow_add_on_dip)}
                        onChange={(e) => setBetaAlphaDraft((p) => ({ ...p, allow_add_on_dip: e.target.checked }))}
                      />
                      <ToggleSwitch
                        label="合规/排雷硬拦截"
                        description="开启后该标的不允许作为底仓买入"
                        checked={Boolean(betaAlphaDraft.compliance_block)}
                        onChange={(e) => setBetaAlphaDraft((p) => ({ ...p, compliance_block: e.target.checked }))}
                      />
                      {betaAlphaDraft.compliance_block ? (
                        <input
                          type="text"
                          className="rwb-logic-input"
                          placeholder="填写拦截原因（如：36个月不注入+清仓分红）"
                          value={betaAlphaDraft.compliance_reason || ''}
                          onChange={(e) => setBetaAlphaDraft((p) => ({ ...p, compliance_reason: e.target.value }))}
                        />
                      ) : null}
                    </div>

                    <div className="rwb-logic-well">
                      <div className="rwb-logic-section-head">
                        <strong style={{ fontSize: 'var(--text-sm)' }}>业务营收纯度拆分</strong>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => setPurityDraft((p) => [...p, { segment: '', revenue_pct: null, note: '' }])}
                        >
                          <ShellIcon name="plus" className="ui-icon" />
                          添加板块
                        </Button>
                      </div>
                      {purityDraft.length === 0 ? (
                        <p className="rwb-logic-row-desc">暂无营收纯度拆分，点击「添加板块」区分真主业与边缘题材占比。</p>
                      ) : (
                        purityDraft.map((seg, idx) => (
                          <div key={idx} className="rwb-logic-toolbar-group">
                            <input
                              type="text"
                              className="rwb-logic-input"
                              style={{ flex: '2 1 8rem' }}
                              placeholder="业务板块（如：家电复合材料）"
                              value={seg.segment}
                              onChange={(e) =>
                                setPurityDraft((prev) =>
                                  prev.map((s, i) => (i === idx ? { ...s, segment: e.target.value } : s)),
                                )
                              }
                            />
                            <input
                              type="number"
                              className="rwb-logic-input rwb-logic-num"
                              style={{ width: '5.5rem' }}
                              placeholder="占比%"
                              value={seg.revenue_pct ?? ''}
                              onChange={(e) =>
                                setPurityDraft((prev) =>
                                  prev.map((s, i) =>
                                    i === idx ? { ...s, revenue_pct: e.target.value === '' ? null : Number(e.target.value) } : s,
                                  ),
                                )
                              }
                            />
                            <Button
                              variant="ghost"
                              size="sm"
                              aria-label="移除板块"
                              onClick={() => setPurityDraft((prev) => prev.filter((_, i) => i !== idx))}
                            >
                              <ShellIcon name="trash" className="ui-icon" />
                            </Button>
                          </div>
                        ))
                      )}
                    </div>
                  </div>

                  {/* Red-Team Questions Checklist */}
                  <div className="rwb-logic-well">
                    <div className="rwb-logic-section-head">
                      <strong style={{ fontSize: 'var(--text-sm)' }}>《公开数据查不到的高价值追问清单》</strong>
                      <span className="rwb-logic-count">{redTeamDraft.length} 问</span>
                    </div>
                    <div className="rwb-logic-toolbar-group">
                      <input
                        type="text"
                        className="rwb-logic-input"
                        style={{ flex: '1 1 16rem' }}
                        placeholder="添加给管理层/专家访谈的尖锐核验问题…"
                        value={newRedTeamQ}
                        onChange={(e) => setNewRedTeamQ(e.target.value)}
                      />
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => {
                          if (!newRedTeamQ.trim()) return;
                          setRedTeamDraft((prev) => [
                            ...prev,
                            { id: `rt_${Date.now()}`, question: newRedTeamQ.trim(), asked: false, answer: '' },
                          ]);
                          setNewRedTeamQ('');
                        }}
                      >
                        添加
                      </Button>
                    </div>
                    {redTeamDraft.length === 0 ? (
                      <p className="rwb-logic-row-desc">暂无红队追问，可手动添加或通过右上角「价值防错/红队」由投委会生成。</p>
                    ) : (
                      <div className="rwb-logic-list">
                        {redTeamDraft.map((q, idx) => (
                          <div key={q.id || idx} className="rwb-logic-row">
                            <div className="rwb-logic-row-main">
                              <label className="rwb-logic-checkbox-wrap">
                                <input
                                  type="checkbox"
                                  className="rwb-logic-checkbox"
                                  checked={Boolean(q.asked)}
                                  onChange={(e) =>
                                    setRedTeamDraft((prev) =>
                                      prev.map((item, i) => (i === idx ? { ...item, asked: e.target.checked } : item)),
                                    )
                                  }
                                />
                                <strong>{q.question}</strong>
                              </label>
                              <input
                                type="text"
                                className="rwb-logic-input"
                                placeholder="记录访谈回答或核验结论…"
                                value={q.answer || ''}
                                onChange={(e) =>
                                  setRedTeamDraft((prev) =>
                                    prev.map((item, i) => (i === idx ? { ...item, answer: e.target.value } : item)),
                                  )
                                }
                              />
                            </div>
                            <Button
                              variant="ghost"
                              size="sm"
                              aria-label="删除追问"
                              onClick={() => setRedTeamDraft((prev) => prev.filter((_, i) => i !== idx))}
                            >
                              <ShellIcon name="trash" className="ui-icon" />
                            </Button>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              ),
            },
            {
              value: 'resonance',
              label: '七维共振',
              panel: (
                <div className="rwb-logic-section-stack" style={{ paddingTop: 'var(--space-3)' }}>
                  <div className="rwb-logic-section-head">
                    <h3>七维共振研判（与资产看盘页双向实时同步）</h3>
                    <Button variant="primary" size="sm" pending={savingResonance} onClick={() => { void handleSaveResonance(); }}>
                      <ShellIcon name="save" className="ui-icon" />
                      同步保存
                    </Button>
                  </div>

                  <div className="rwb-logic-res-grid">
                    {RESONANCE_DIMENSIONS.map((def) => {
                      const entry = resonanceDraft[def.id] || { stance: 'unknown', note: '' };
                      const pitScore = detail.merged_seven_dim?.[def.id]?.pit_score ?? pit?.dimensions?.[def.id]?.score ?? null;
                      const pitEv = detail.merged_seven_dim?.[def.id]?.pit_evidence ?? pit?.dimensions?.[def.id]?.evidence;
                      return (
                        <div key={def.id} className="rwb-logic-res-item" data-logic-resonance-dim={def.id}>
                          <div className="rwb-logic-res-head">
                            <strong>
                              <span className="rwb-logic-mono rwb-logic-muted">{def.index}</span> {def.title}
                            </strong>
                            <span className="rwb-logic-muted rwb-logic-num" style={{ fontSize: 'var(--text-xs)' }} data-tooltip={pitEv || undefined}>
                              {pitScore !== null ? `PIT ${pitScore}` : def.tag}
                            </span>
                          </div>
                          <div className="rwb-logic-stance-group" role="group" aria-label={`${def.title}立场`}>
                            {(['bullish', 'neutral', 'bearish', 'unknown'] as ResonanceStance[]).map((st) => (
                              <button
                                key={st}
                                type="button"
                                aria-pressed={entry.stance === st}
                                className={`rwb-logic-stance-btn${entry.stance === st ? ' is-selected' : ''}`}
                                onClick={() =>
                                  setResonanceDraft((prev) => ({
                                    ...prev,
                                    [def.id]: { ...entry, stance: st },
                                  }))
                                }
                              >
                                {RESONANCE_STANCE_META[st].shortLabel}
                              </button>
                            ))}
                          </div>
                          <input
                            type="text"
                            className="rwb-logic-input"
                            placeholder={def.placeholder}
                            aria-label={`${def.title}事实备注`}
                            value={entry.note}
                            onChange={(e) =>
                              setResonanceDraft((prev) => ({
                                ...prev,
                                [def.id]: { ...entry, note: e.target.value },
                              }))
                            }
                          />
                        </div>
                      );
                    })}
                  </div>
                </div>
              ),
            },
            {
              value: 'evidence',
              label: '证据与信源信用',
              badge: (detail.intakes?.length || 0) + (detail.linked_reports?.length || 0),
              panel: (
                <div className="rwb-logic-section-stack" style={{ paddingTop: 'var(--space-3)' }}>
                  {/* Beta / Alpha Attribution Summary when present */}
                  {(detail.attribution_summary || (detail.journal_links && detail.journal_links.length > 0)) ? (
                    <section className="rwb-logic-kpi-strip" aria-label="标的 Beta/Alpha 归因汇总">
                      <div className="rwb-logic-kpi-item">
                        <span className="rwb-logic-kpi-label">绑定持仓复盘</span>
                        <span className="rwb-logic-kpi-value rwb-logic-num">
                          {detail.attribution_summary?.linked_count ?? detail.journal_links?.length ?? 0}
                        </span>
                        <span className="rwb-logic-kpi-meta">与指挥舱账本联动</span>
                      </div>
                      <div className="rwb-logic-kpi-item">
                        <span className="rwb-logic-kpi-label">平均个股收益</span>
                        <span
                          className={`rwb-logic-kpi-value rwb-logic-num ${
                            (detail.attribution_summary?.avg_stock_return_pct ?? 0) > 0
                              ? 'rwb-logic-up'
                              : (detail.attribution_summary?.avg_stock_return_pct ?? 0) < 0
                                ? 'rwb-logic-down'
                                : ''
                          }`}
                        >
                          {fmtSignedPct(detail.attribution_summary?.avg_stock_return_pct)}
                        </span>
                      </div>
                      <div className="rwb-logic-kpi-item">
                        <span className="rwb-logic-kpi-label">同期板块 Beta</span>
                        <span className="rwb-logic-kpi-value rwb-logic-num">
                          {fmtSignedPct(detail.attribution_summary?.avg_sector_beta_pct)}
                        </span>
                      </div>
                      <div className="rwb-logic-kpi-item">
                        <span className="rwb-logic-kpi-label">剥离后纯粹 Alpha</span>
                        <span
                          className={`rwb-logic-kpi-value rwb-logic-num ${
                            (detail.attribution_summary?.avg_alpha_return_pct ?? 0) > 0
                              ? 'rwb-logic-up'
                              : (detail.attribution_summary?.avg_alpha_return_pct ?? 0) < 0
                                ? 'rwb-logic-down'
                                : ''
                          }`}
                        >
                          {fmtSignedPct(detail.attribution_summary?.avg_alpha_return_pct)}
                        </span>
                      </div>
                    </section>
                  ) : null}

                  {/* Linked Reports reverse links */}
                  <div data-logic-linked-reports="entity">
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
                        暂无已生成的关联研究报告，点击「转报告草稿」可自动汇总排雷、假设与红队追问并移交报告中心。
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

                  <div>
                    <div className="rwb-logic-section-head">
                      <h3>历史拆解文档与 L0 撞库记录</h3>
                      <Button variant="primary" size="sm" onClick={() => onOpenIntake({ symbol: ent.symbol, themeSlug: ent.primary_theme_slug })}>
                        <ShellIcon name="upload" className="ui-icon" />
                        新增投料
                      </Button>
                    </div>
                    {(detail.intakes || []).length === 0 ? (
                      <p className="rwb-logic-row-desc">暂无与该标的绑定的投料拆解批次。</p>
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
                                <span>{batch.source_label || '--'}</span>
                                <span className="rwb-logic-num">{batch.doc_date || batch.created_at?.slice(0, 10) || '--'}</span>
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

                  <div>
                    <div className="rwb-logic-section-head">
                      <h3>关联信源历史兑现信用与 Beta/Alpha 归因</h3>
                      <Button
                        variant="secondary"
                        size="sm"
                        pending={recomputingAttr}
                        onClick={() => { void handleRecomputeAttribution(); }}
                      >
                        <ShellIcon name="refresh" className="ui-icon" />
                        重算归因
                      </Button>
                    </div>
                    <DataTable
                      ariaLabel="信源信用账本"
                      columns={sourceCols}
                      rows={sourceRows}
                      dense
                      emptyTitle="暂无关联信源信用记录"
                      emptyText="随着投料拆解与命题裁决持续沉淀，系统将自动统计各团队的 L0 偏差、兑现率与 60D 相对主线 Alpha。"
                    />
                  </div>
                </div>
              ),
            },
          ]}
        />
      </div>
    );
  }

  // ==================== LIST VIEW ====================
  const listCols: DataTableColumn[] = [
    { key: 'name', label: '标的 / 代码', align: 'left' },
    { key: 'theme', label: '主归属主线', align: 'left' },
    { key: 'stage', label: '生命周期阶段', align: 'left' },
    { key: 'verdict', label: '定性评级', align: 'left' },
    { key: 'pit', label: '一层 PIT', align: 'left' },
    { key: 'score', label: '七维分', align: 'right' },
    { key: 'overdue', label: '逾期', align: 'right' },
    { key: 'ops', label: '操作', align: 'right' },
  ];

  const listRows: DataTableRow[] = filteredEntities.map((ent) => {
    const stageMeta = LIFECYCLE_STAGE_META[ent.lifecycle_stage] || { label: ent.lifecycle_stage, tone: 'neutral' as const };
    const verdictMeta = VERDICT_TIER_META[ent.verdict_tier] || { label: ent.verdict_tier, tone: 'neutral' as const };
    const isWl = ent.lifecycle_stage === 'watchlist_dormant' || ent.lifecycle_stage === 'watchlist_triggered';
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
        theme: ent.primary_theme_slug ? (
          <button
            type="button"
            className="rwb-logic-link-btn"
            onClick={() => onNavigate(`#/frameworks/themes/${encodeURIComponent(ent.primary_theme_slug!)}`)}
          >
            {ent.primary_theme_name || ent.primary_theme_slug}
          </button>
        ) : (
          <span className="rwb-logic-muted">--</span>
        ),
        stage: (
          <div className="rwb-logic-inline-actions">
            <Badge tone={stageMeta.tone} size="sm">{stageMeta.label}</Badge>
            {isWl ? <span className="rwb-logic-muted" style={{ fontSize: 'var(--text-xs)' }}>禁当底仓</span> : null}
          </div>
        ),
        verdict: <Badge tone={verdictMeta.tone} size="sm">{verdictMeta.label}</Badge>,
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
        ops: (
          <div className="rwb-logic-inline-actions">
            {isWl ? (
              <Button
                variant="primary"
                size="sm"
                pending={promotingId === ent.id}
                onClick={() => { void handlePromoteWatchlist(ent); }}
              >
                晋升
              </Button>
            ) : null}
            <Button
              variant="ghost"
              size="sm"
              onClick={() => onNavigate(`#/frameworks/entities/${encodeURIComponent(ent.id)}`)}
            >
              档案
            </Button>
          </div>
        ),
      },
    };
  });

  return (
    <div className="rwb-logic-section-stack" data-logic-entities-view="true">
      {listError ? (
        <StatusBanner
          tone="danger"
          title="标的库加载异常"
          actions={<Button variant="ghost" size="sm" onClick={() => { void loadList(undefined, true); }}>重试</Button>}
        >
          {listError}
        </StatusBanner>
      ) : null}

      <div className="rwb-logic-toolbar">
        <SegmentedControl
          label="标的生命周期筛选"
          hideLegend
          size="sm"
          value={stageFilter}
          options={[
            { value: 'all', label: '全部', badge: entities.length },
            { value: 'watchlist', label: '跨界观察池' },
            { value: 'tracking', label: '在研跟踪' },
            { value: 'core_holding', label: '真核心底仓' },
            { value: 'beta_trade_only', label: '瑕疵沾Beta' },
            { value: 'blocked_refuted', label: '高危拦截' },
          ]}
          onChange={(next) => {
            setStageFilter(next);
            onNavigate(next === 'all' ? '#/frameworks/entities' : `#/frameworks/entities?stage=${encodeURIComponent(next)}`);
          }}
        />
      </div>

      <div className="rwb-logic-toolbar">
        <div className="rwb-logic-toolbar-group">
          <input
            type="search"
            className="rwb-logic-input rwb-logic-search-input"
            aria-label="搜索标的名称、代码或主线"
            placeholder="搜索代码、名称或主线…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <Select aria-label="按归属主线筛选" value={themeFilter} onChange={(e) => setThemeFilter(e.target.value)}>
            <option value="all">全部主线</option>
            {themes.map((t) => (
              <option key={t.slug} value={t.slug}>{t.name}</option>
            ))}
          </Select>
        </div>
        <div className="rwb-logic-toolbar-group">
          <Button variant="primary" size="sm" onClick={() => setCreateOpen(true)}>
            <ShellIcon name="plus" className="ui-icon" />
            新建标的/观察池
          </Button>
          <RefreshButton label="刷新" loading={listRefreshing} onClick={() => { void loadList(undefined, true); }} />
        </div>
      </div>

      {listLoading && entities.length === 0 ? (
        <StateView variant="loading" layout="table" title="正在加载标的库" />
      ) : (
        <DataTable
          ariaLabel="标的统一生命周期库"
          columns={listCols}
          rows={listRows}
          dense
          emptyTitle="暂无匹配标的"
          emptyText="点击「新建标的/观察池」建档，或通过右上角「+ 投料拆解」自动建档。"
        />
      )}

      {/* Create Entity / Watchlist Modal */}
      <GlassModal
        title="新建标的档案 / 加入跨界观察池"
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        size="md"
        footer={
          <div className="rwb-logic-modal-actions">
            <Button variant="ghost" size="sm" onClick={() => setCreateOpen(false)} disabled={creating}>取消</Button>
            <Button variant="primary" size="sm" pending={creating} onClick={(e) => { void handleCreateEntity(e as unknown as FormEvent); }}>
              保存
            </Button>
          </div>
        }
      >
        <form className="rwb-logic-form-grid" onSubmit={(e) => { void handleCreateEntity(e); }}>
          <Field label="证券代码" required>
            {(attrs) => (
              <input {...attrs} type="text" className="rwb-logic-input" placeholder="002290.SZ / 603682.SH" value={newSymbol} onChange={(e) => setNewSymbol(e.target.value)} />
            )}
          </Field>
          <Field label="标的名称" required>
            {(attrs) => (
              <input {...attrs} type="text" className="rwb-logic-input" placeholder="如：禾盛新材 / 艾芬达" value={newName} onChange={(e) => setNewName(e.target.value)} />
            )}
          </Field>
          <Field label="主归属主线">
            {(attrs) => (
              <Select {...attrs} value={newThemeSlug} onChange={(e) => setNewThemeSlug(e.target.value)}>
                <option value="">暂不绑定主线</option>
                {themes.map((t) => (
                  <option key={t.slug} value={t.slug}>{t.name}</option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="初始生命周期阶段">
            {(attrs) => (
              <Select {...attrs} value={newStage} onChange={(e) => setNewStage(e.target.value as LifecycleStage)}>
                {(Object.keys(LIFECYCLE_STAGE_META) as LifecycleStage[]).map((k) => (
                  <option key={k} value={k}>{LIFECYCLE_STAGE_META[k].label}</option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="定性评级" className="rwb-logic-form-full">
            {(attrs) => (
              <Select {...attrs} value={newVerdict} onChange={(e) => setNewVerdict(e.target.value as VerdictTier)}>
                {(Object.keys(VERDICT_TIER_META) as VerdictTier[]).map((k) => (
                  <option key={k} value={k}>{VERDICT_TIER_META[k].label}</option>
                ))}
              </Select>
            )}
          </Field>
          {(newStage === 'watchlist_dormant' || newStage === 'watchlist_triggered') ? (
            <>
              <Field label="跨界潜伏线索（逗号分隔）" className="rwb-logic-form-full">
                {(attrs) => (
                  <input {...attrs} type="text" className="rwb-logic-input" placeholder="如：新设子公司、招聘机器人研发、大股东变更" value={newFootprints} onChange={(e) => setNewFootprints(e.target.value)} />
                )}
              </Field>
              <Field label="事件触发条件">
                {(attrs) => (
                  <input {...attrs} type="text" className="rwb-logic-input" placeholder="如：正式公告跨界合作/并购" value={newEventTrigger} onChange={(e) => setNewEventTrigger(e.target.value)} />
                )}
              </Field>
              <Field label="量价触发条件">
                {(attrs) => (
                  <input {...attrs} type="text" className="rwb-logic-input" placeholder="如：成交额放大 2 倍并突破年线" value={newVolumeTrigger} onChange={(e) => setNewVolumeTrigger(e.target.value)} />
                )}
              </Field>
            </>
          ) : null}
        </form>
      </GlassModal>
    </div>
  );
}
