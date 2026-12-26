import { useEffect, useMemo, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  StateView,
  StatusBanner,
  TightSelect,
  ToggleSwitch,
  notifyToast,
} from '../components';
import { ShellIcon } from '../icons';
import {
  analyzeGlobalCorrections,
  analyzeRunCorrection,
  applyRunCorrection,
  type ApplyCorrectionResponse,
  type CorrectionEventInput,
  type CorrectionImpactAnalysis,
  type CorrectionImpactTarget,
} from '../report-editor-api';
import '../styles/report-r4-flow.css';

export interface ReportCorrectionCenterModalProps {
  open: boolean;
  api: string;
  runId?: string | null;
  runTitle?: string;
  isFinalized?: boolean;
  initialEvent?: Partial<CorrectionEventInput>;
  onClose: () => void;
  onApplied?: (result: ApplyCorrectionResponse) => void;
  onDerivedRevision?: (newRunId: string, workflowId: string) => void;
  onJumpToDelivery?: (runId: string, workflowId: string) => void;
  onJumpToTarget?: (objectId: string) => void;
  onRerunSlot?: (target: CorrectionImpactTarget) => void;
}

const SOURCE_KIND_OPTIONS: Array<[string, string]> = [
  ['datahub_metric', 'DataHub 指标'],
  ['announcement', '公司公告'],
  ['research_claim', '逻辑主张'],
  ['strategy_run', '策略运行'],
  ['experiment', '回测实验'],
  ['dossier', '研究档案'],
];

export function ReportCorrectionCenterModal({
  open,
  api,
  runId,
  runTitle,
  isFinalized = false,
  initialEvent,
  onClose,
  onApplied,
  onDerivedRevision,
  onJumpToDelivery,
  onJumpToTarget,
  onRerunSlot,
}: ReportCorrectionCenterModalProps) {
  const isSingleRun = Boolean(runId);

  const [sourceKind, setSourceKind] = useState('datahub_metric');
  const [sourceId, setSourceId] = useState('');
  const [sourceLabel, setSourceLabel] = useState('');
  const [oldVersion, setOldVersion] = useState('');
  const [newVersion, setNewVersion] = useState('');
  const [oldValue, setOldValue] = useState('');
  const [newValue, setNewValue] = useState('');
  const [diffSummary, setDiffSummary] = useState('');
  const [unlocalizable, setUnlocalizable] = useState(false);

  const [analyzing, setAnalyzing] = useState(false);
  const [analyzeError, setAnalyzeError] = useState('');
  const [impacts, setImpacts] = useState<CorrectionImpactAnalysis[]>([]);
  const [hasAnalyzed, setHasAnalyzed] = useState(false);

  const [selectedAnalysisId, setSelectedAnalysisId] = useState('');
  const [selectedTargetIds, setSelectedTargetIds] = useState<string[]>([]);
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [overrideOpenIds, setOverrideOpenIds] = useState<Record<string, boolean>>({});
  const [ackWholeReport, setAckWholeReport] = useState(false);
  const [newPeriod, setNewPeriod] = useState('');
  const [revisionNotes, setRevisionNotes] = useState('');

  const [applying, setApplying] = useState(false);
  const [applyError, setApplyError] = useState('');
  const [conflictCode, setConflictCode] = useState('');
  const [applyResult, setApplyResult] = useState<ApplyCorrectionResponse | null>(null);

  useEffect(() => {
    if (!open) return;
    setSourceKind(initialEvent?.source_kind || 'datahub_metric');
    setSourceId(initialEvent?.source_id || '');
    setSourceLabel(initialEvent?.source_label || '');
    setOldVersion(initialEvent?.old_version || '');
    setNewVersion(initialEvent?.new_version || '');
    setOldValue(initialEvent?.old_value || '');
    setNewValue(initialEvent?.new_value || '');
    setDiffSummary(initialEvent?.diff_summary || '');
    setUnlocalizable(Boolean(initialEvent?.unlocalizable));

    setAnalyzeError('');
    setImpacts([]);
    setHasAnalyzed(false);
    setSelectedAnalysisId('');
    setSelectedTargetIds([]);
    setOverrides({});
    setOverrideOpenIds({});
    setAckWholeReport(false);
    setNewPeriod('');
    setRevisionNotes('');
    setApplyError('');
    setConflictCode('');
    setApplyResult(null);
  }, [open, runId, initialEvent]);

  const activeAnalysis = useMemo(
    () =>
      impacts.find((item) => item.analysis_id === selectedAnalysisId) ||
      (isSingleRun ? impacts[0] || null : null),
    [impacts, selectedAnalysisId, isSingleRun],
  );

  const selectAnalysis = (analysis: CorrectionImpactAnalysis) => {
    setSelectedAnalysisId(analysis.analysis_id);
    setSelectedTargetIds(analysis.targets.map((t) => t.target_id));
    setOverrides({});
    setOverrideOpenIds({});
    setAckWholeReport(false);
    setApplyError('');
    setConflictCode('');
    setApplyResult(null);
  };

  async function handleAnalyze() {
    if (!sourceKind.trim() || !sourceId.trim() || analyzing) return;
    setAnalyzing(true);
    setAnalyzeError('');
    setApplyError('');
    setConflictCode('');
    setApplyResult(null);

    const event: CorrectionEventInput = {
      source_kind: sourceKind.trim(),
      source_id: sourceId.trim(),
      source_label: sourceLabel.trim(),
      old_version: oldVersion.trim(),
      new_version: newVersion.trim(),
      old_value: oldValue.trim(),
      new_value: newValue.trim(),
      diff_summary: diffSummary.trim(),
      unlocalizable,
    };

    try {
      const res = runId
        ? await analyzeRunCorrection(api, runId, event)
        : await analyzeGlobalCorrections(api, event);
      const list = Array.isArray(res.impacts) ? res.impacts : [];
      setImpacts(list);
      setHasAnalyzed(true);
      if (list.length === 1) {
        selectAnalysis(list[0]);
      } else if (list.length > 1 && isSingleRun) {
        selectAnalysis(list[0]);
      } else {
        setSelectedAnalysisId('');
        setSelectedTargetIds([]);
      }
    } catch (err) {
      setAnalyzeError((err as Error).message || '来源更正影响分析失败');
    } finally {
      setAnalyzing(false);
    }
  }

  function toggleTarget(targetId: string) {
    setSelectedTargetIds((prev) =>
      prev.includes(targetId) ? prev.filter((id) => id !== targetId) : [...prev, targetId],
    );
  }

  async function handleApply() {
    if (!activeAnalysis || applying) return;
    setApplying(true);
    setApplyError('');
    setConflictCode('');

    const expectedRevisions: Record<string, string> = {};
    const filteredOverrides: Record<string, string> = {};
    for (const target of activeAnalysis.targets) {
      if (!selectedTargetIds.includes(target.target_id)) continue;
      if (target.filename && target.revision && target.revision.length === 64) {
        expectedRevisions[target.filename] = target.revision;
      }
      const ov = overrides[target.target_id];
      if (typeof ov === 'string' && ov.trim()) {
        filteredOverrides[target.target_id] = ov;
      }
    }

    try {
      const res = await applyRunCorrection(api, activeAnalysis.run_id, {
        analysis_id: activeAnalysis.analysis_id,
        selected_target_ids: selectedTargetIds,
        overrides: filteredOverrides,
        expected_revisions: expectedRevisions,
        new_period: activeAnalysis.is_finalized ? newPeriod.trim() : '',
        acknowledge_whole_report_review: activeAnalysis.whole_report_review_required
          ? ackWholeReport
          : false,
        revision_notes: revisionNotes.trim(),
      });
      setApplyResult(res);
      notifyToast(
        res.created_new_version
          ? '已派生新修订期次，原定稿保持完好（未自动外发更正通知）'
          : `已局部更新 ${res.applied_target_ids.length} 处目标（未自动外发更正通知）`,
        { tone: 'success' },
      );
      onApplied?.(res);
    } catch (err) {
      const code = String((err as { code?: string })?.code || '');
      const status = (err as { status?: number })?.status;
      if (
        status === 409 ||
        code === 'citation_binding_changed' ||
        code === 'correction_object_conflict' ||
        code === 'revision_conflict'
      ) {
        setConflictCode(code || 'conflict');
      }
      setApplyError((err as Error).message || '应用来源更正失败');
    } finally {
      setApplying(false);
    }
  }

  const canApply = Boolean(
    activeAnalysis &&
      !applying &&
      !applyResult &&
      (selectedTargetIds.length > 0 ||
        (activeAnalysis.whole_report_review_required && ackWholeReport)),
  );

  const modalTitle = isSingleRun
    ? `来源更正影响分析${runTitle ? ` · ${runTitle}` : ''}`
    : '来源更正影响扫描';

  return (
    <GlassModal
      title={modalTitle}
      size="lg"
      open={open}
      onClose={() => {
        if (!analyzing && !applying) onClose();
      }}
      footer={
        applyResult ? (
          <>
            <Button variant="ghost" onClick={onClose}>
              关闭
            </Button>
            {applyResult.created_new_version && onDerivedRevision ? (
              <Button
                variant="secondary"
                data-corr-open-derived=""
                onClick={() => {
                  onDerivedRevision(applyResult.target_run_id, applyResult.workflow_id);
                  onClose();
                }}
              >
                打开新修订期次
              </Button>
            ) : null}
            {onJumpToDelivery ? (
              <Button
                variant="primary"
                data-corr-jump-delivery=""
                onClick={() => {
                  onJumpToDelivery(applyResult.target_run_id, applyResult.workflow_id);
                  onClose();
                }}
              >
                前往交付处理更正通知
              </Button>
            ) : null}
          </>
        ) : activeAnalysis ? (
          <>
            <Button variant="ghost" disabled={applying} onClick={onClose}>
              取消
            </Button>
            {!isSingleRun && impacts.length > 1 ? (
              <Button
                variant="ghost"
                disabled={applying}
                onClick={() => setSelectedAnalysisId('')}
              >
                返回受影响列表
              </Button>
            ) : null}
            <Button
              variant="primary"
              disabled={!canApply}
              pending={applying}
              data-corr-apply-btn=""
              data-corr-derive-revision-only={activeAnalysis.is_finalized ? 'true' : undefined}
              onClick={handleApply}
            >
              {activeAnalysis.is_finalized
                ? '派生新修订版并应用（不覆写原定稿）'
                : `应用已选更正 (${selectedTargetIds.length})`}
            </Button>
          </>
        ) : (
          <>
            <Button variant="ghost" disabled={analyzing} onClick={onClose}>
              关闭
            </Button>
            <Button
              variant="primary"
              disabled={!sourceId.trim() || analyzing}
              pending={analyzing}
              data-corr-analyze-btn=""
              onClick={handleAnalyze}
            >
              {isSingleRun ? '分析本期影响' : '扫描受权报告'}
            </Button>
          </>
        )
      }
    >
      <div className="rwb-corr-modal" data-report-correction-modal="">
        {analyzeError ? <StatusBanner tone="danger">{analyzeError}</StatusBanner> : null}

        {applyError ? (
          <StatusBanner
            tone="danger"
            actions={
              conflictCode ? (
                <Button size="sm" variant="ghost" onClick={handleAnalyze}>
                  重新分析
                </Button>
              ) : undefined
            }
          >
            {applyError}
            {conflictCode ? `（${conflictCode}：稿件或引用已变更，请重新分析后应用）` : ''}
          </StatusBanner>
        ) : null}

        {applyResult ? (
          <div className="rwb-corr-handoff-card" data-corr-notice-handoff="">
            <StatusBanner tone="success">
              {applyResult.created_new_version
                ? `已从定稿派生新修订期次 ${applyResult.target_run_id}，原定稿与 SHA-256 保持完好，新期次需重新质检与审批。`
                : `已完成局部更正（更新 ${applyResult.applied_target_ids.length} 处，未选段落与 ${applyResult.preserved_annotations_count} 条人工批注完整保留）。`}
            </StatusBanner>
            <StatusBanner tone="warning">
              尚未自动外发更正通知（auto_sent = false）。更正通知候选记录{' '}
              {applyResult.correction_notice_handoff.notice_candidate_id} 已登记为待交付授权，请前往「交付」显式确认发送。
            </StatusBanner>
          </div>
        ) : activeAnalysis ? (
          <div className="rwb-stack-sm" data-corr-analysis-detail="">
            <div className="rwb-handoff-head">
              <div className="rwb-handoff-head-copy">
                <h3 className="rwb-handoff-title">{activeAnalysis.title}</h3>
                <span className="rwb-handoff-meta">
                  {activeAnalysis.period || activeAnalysis.run_id} · 来源{' '}
                  {activeAnalysis.diff_source}
                </span>
              </div>
              <div className="rwb-handoff-tags">
                <Badge
                  size="sm"
                  tone={activeAnalysis.whole_report_review_required ? 'danger' : 'warning'}
                >
                  {activeAnalysis.whole_report_review_required
                    ? '整篇待复核'
                    : `可局部定位 ${activeAnalysis.affected_count} 处`}
                </Badge>
                {activeAnalysis.is_finalized ? (
                  <Badge size="sm" tone="info">
                    已定稿 · 派生修订
                  </Badge>
                ) : null}
              </div>
            </div>

            {activeAnalysis.is_finalized || isFinalized ? (
              <StatusBanner tone="warning">
                已定稿报告绝不原地改写，应用后将自动派生需重检重审的新修订期次（revision_of），原定稿与哈希保持完好。
              </StatusBanner>
            ) : null}

            {activeAnalysis.whole_report_review_required ? (
              <div className="rwb-stack-xs" data-corr-whole-report-warning="">
                <StatusBanner tone="danger">
                  {activeAnalysis.review_warning ||
                    '需要整篇复核，绝不宣称其余章节未受影响。'}
                </StatusBanner>
                {activeAnalysis.unlocalizable_reasons.map((reason, idx) => (
                  <div key={idx} className="rwb-handoff-row">
                    <span className="rwb-handoff-row-text" data-tooltip={reason}>
                      {reason}
                    </span>
                    <Badge size="sm" tone="danger">
                      不可局部定位
                    </Badge>
                  </div>
                ))}
                <ToggleSwitch
                  label="我已知悉须通篇复核其余章节，先登记待复核状态并应用已选目标"
                  checked={ackWholeReport}
                  onChange={(e) => setAckWholeReport(e.currentTarget.checked)}
                />
              </div>
            ) : null}

            {activeAnalysis.targets.length > 0 ? (
              <div className="rwb-corr-impact-list" data-corr-targets="">
                {activeAnalysis.targets.map((target) => {
                  const checked = selectedTargetIds.includes(target.target_id);
                  const ovOpen = Boolean(overrideOpenIds[target.target_id]);
                  const hasFlip =
                    target.sign_flipped || (target.direction_flips && target.direction_flips.length > 0);
                  return (
                    <div
                      key={target.target_id}
                      className={`rwb-corr-target${checked ? ' is-selected' : ''}`}
                      data-corr-target-id={target.target_id}
                    >
                      <div className="rwb-corr-target-head">
                        <label className="rwb-corr-target-check">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleTarget(target.target_id)}
                          />
                          <strong>{target.locator || target.object_id}</strong>
                        </label>
                        <div className="rwb-handoff-tags">
                          {hasFlip ? (
                            <Badge size="sm" tone="danger" data-corr-direction-flip="">
                              {target.direction_flips?.length
                                ? `方向翻转：${target.direction_flips.join(' / ')}`
                                : '方向/正负号翻转'}
                            </Badge>
                          ) : null}
                          <Badge size="sm" tone="neutral">
                            {target.target_kind}
                          </Badge>
                        </div>
                      </div>

                      <div className="rwb-corr-diff-row">
                        <span className="rwb-corr-old">{target.old_value || '原口径'}</span>
                        <span aria-hidden="true">→</span>
                        <span className="rwb-corr-new">{target.new_value || '新口径'}</span>
                        <span className="rwb-handoff-meta">· {target.diff_source}</span>
                      </div>

                      <div className="rwb-corr-suggested">
                        <small className="rwb-handoff-meta">建议更新文本</small>
                        <p>{target.suggested_text}</p>
                      </div>

                      <div className="rwb-cr-row-actions">
                        {onJumpToTarget && target.object_id ? (
                          <Button
                            size="sm"
                            variant="ghost"
                            data-corr-jump-target={target.object_id}
                            onClick={() => {
                              onJumpToTarget(target.object_id);
                              onClose();
                            }}
                          >
                            <ShellIcon name="arrowRight" />
                            <span>定位段落</span>
                          </Button>
                        ) : null}
                        {!activeAnalysis.is_finalized && onRerunSlot ? (
                          <Button
                            size="sm"
                            variant="ghost"
                            data-corr-rerun-slot={target.target_id}
                            onClick={() => {
                              onRerunSlot(target);
                              onClose();
                            }}
                          >
                            <ShellIcon name="refresh" />
                            <span>单节重跑</span>
                          </Button>
                        ) : null}
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() =>
                            setOverrideOpenIds((prev) => ({
                              ...prev,
                              [target.target_id]: !prev[target.target_id],
                            }))
                          }
                        >
                          <ShellIcon name="edit" />
                          <span>{ovOpen ? '收起人工覆盖' : '人工微调文本'}</span>
                        </Button>
                      </div>

                      {ovOpen ? (
                        <textarea
                          className="rwb-re-well-area"
                          rows={3}
                          aria-label={`人工覆盖 ${target.locator}`}
                          value={overrides[target.target_id] ?? target.suggested_text}
                          onChange={(e) =>
                            setOverrides((prev) => ({
                              ...prev,
                              [target.target_id]: e.target.value,
                            }))
                          }
                        />
                      ) : null}
                    </div>
                  );
                })}
              </div>
            ) : null}

            {activeAnalysis.is_finalized ? (
              <div className="rwb-corr-form">
                <Field label="新修订期次名称（可选）">
                  {(attrs) => (
                    <input
                      {...attrs}
                      placeholder="留空自动生成「原期次 修订版 v2」"
                      maxLength={80}
                      value={newPeriod}
                      onChange={(e) => setNewPeriod(e.target.value)}
                    />
                  )}
                </Field>
                <Field label="修订说明（可选）">
                  {(attrs) => (
                    <input
                      {...attrs}
                      placeholder="记录来源更正原因与复核重点"
                      maxLength={400}
                      value={revisionNotes}
                      onChange={(e) => setRevisionNotes(e.target.value)}
                    />
                  )}
                </Field>
              </div>
            ) : null}
          </div>
        ) : (
          <div className="rwb-stack-sm">
            <div className="rwb-corr-form">
              <Field label="来源类型" required>
                {() => (
                  <TightSelect
                    name="corr_source_kind"
                    label="来源类型"
                    value={sourceKind}
                    options={SOURCE_KIND_OPTIONS}
                    onChange={setSourceKind}
                  />
                )}
              </Field>
              <Field label="来源标识 (source_id)" required>
                {(attrs) => (
                  <input
                    {...attrs}
                    placeholder="如 etf_weekly_flow / ann_20261224"
                    maxLength={160}
                    value={sourceId}
                    onChange={(e) => setSourceId(e.target.value)}
                  />
                )}
              </Field>
              <Field label="原数值 (old_value)">
                {(attrs) => (
                  <input
                    {...attrs}
                    placeholder="如 净流入 +12.5 亿元"
                    maxLength={240}
                    value={oldValue}
                    onChange={(e) => setOldValue(e.target.value)}
                  />
                )}
              </Field>
              <Field label="更正后数值 (new_value)">
                {(attrs) => (
                  <input
                    {...attrs}
                    placeholder="如 净流出 -4.2 亿元"
                    maxLength={240}
                    value={newValue}
                    onChange={(e) => setNewValue(e.target.value)}
                  />
                )}
              </Field>
              <Field label="原版本 (old_version)">
                {(attrs) => (
                  <input
                    {...attrs}
                    placeholder="可选，如 v1"
                    maxLength={120}
                    value={oldVersion}
                    onChange={(e) => setOldVersion(e.target.value)}
                  />
                )}
              </Field>
              <Field label="新版本 (new_version)">
                {(attrs) => (
                  <input
                    {...attrs}
                    placeholder="可选，如 v2"
                    maxLength={120}
                    value={newVersion}
                    onChange={(e) => setNewVersion(e.target.value)}
                  />
                )}
              </Field>
            </div>

            <Field label="更正摘要">
              {(attrs) => (
                <input
                  {...attrs}
                  placeholder="说明口径变化或更正原因（可选）"
                  maxLength={500}
                  value={diffSummary}
                  onChange={(e) => setDiffSummary(e.target.value)}
                />
              )}
            </Field>

            <ToggleSwitch
              label="广义/结构性变更（无法限定单段，标记整篇待复核）"
              checked={unlocalizable}
              onChange={(e) => setUnlocalizable(e.currentTarget.checked)}
            />

            {hasAnalyzed && !impacts.length ? (
              <StateView variant="empty" title="未发现受该来源更正影响的受权报告">
                仅扫描当前账号有整篇阅读权限的报告；若来源尚未建立段落引用绑定，可先在工作室「审阅」中绑定引用。
              </StateView>
            ) : impacts.length > 0 ? (
              <div className="rwb-corr-impact-list" data-corr-global-results="">
                <div className="rwb-handoff-sec-head">
                  <strong>受影响报告清单（已按权限过滤）</strong>
                  <span className="rwb-mono-num">{impacts.length} 篇</span>
                </div>
                {impacts.map((item) => (
                  <div key={item.analysis_id} className="rwb-handoff-row">
                    <span className="rwb-handoff-row-text" data-tooltip={item.title}>
                      {item.title}
                      <span className="rwb-handoff-row-sub">
                        {' '}
                        · {item.period || item.run_id}
                      </span>
                    </span>
                    <span className="rwb-handoff-tags">
                      <Badge
                        size="sm"
                        tone={item.whole_report_review_required ? 'danger' : 'warning'}
                      >
                        {item.whole_report_review_required
                          ? '整篇待复核'
                          : `局部 ${item.affected_count} 处`}
                      </Badge>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => selectAnalysis(item)}
                      >
                        查看与处理
                      </Button>
                    </span>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        )}
      </div>
    </GlassModal>
  );
}
