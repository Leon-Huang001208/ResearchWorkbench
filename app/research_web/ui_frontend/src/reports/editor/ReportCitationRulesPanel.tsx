import { useCallback, useEffect, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  StateView,
  StatusBanner,
  TightSelect,
  notifyToast,
} from '../../components';
import { ShellIcon } from '../../icons';
import {
  fetchRunCitations,
  runDeterministicRulesCheck,
  saveRunCitations,
  type CitationTargetKind,
  type CorrectionEventInput,
  type DeterministicRulesCheckResponse,
  type DeterministicRulesIssue,
  type RunCitationRecord,
} from '../../report-editor-api';

export interface ReportCitationRulesPanelProps {
  api: string;
  runId: string;
  filename?: string;
  isFinalized?: boolean;
  availableObjects?: Array<{ id: string; label: string; group?: string }>;
  onFocusObject?: (objectId: string) => void;
  onAskAiFix?: (issue: DeterministicRulesIssue) => void;
  onOpenCorrection?: (prefill?: Partial<CorrectionEventInput>) => void;
}

const CATEGORY_LABELS: Record<string, string> = {
  fabricated_number: '疑似虚构数字',
  unit_mismatch: '单位不一致',
  period_mismatch: '期间口径不符',
  orphan_or_low_precision_citation: '引用失效/低精度',
  source_diversity_warning: '单源依赖过高',
};

const SOURCE_KIND_OPTIONS: Array<[string, string]> = [
  ['datahub_metric', 'DataHub 指标'],
  ['announcement', '公司公告'],
  ['research_claim', '逻辑主张'],
  ['strategy_run', '策略运行'],
  ['dossier', '研究档案'],
];

const TARGET_KIND_OPTIONS: Array<[CitationTargetKind, string]> = [
  ['paragraph', '正文段落'],
  ['table', '数据表格'],
  ['chart', '图表对象'],
  ['judgment', '核心判断'],
  ['report_level', '整篇级引用'],
];

function issueSeverityTone(severity: string): 'danger' | 'warning' | 'neutral' {
  if (severity === 'blocker' || severity === 'error') return 'danger';
  if (severity === 'warning') return 'warning';
  return 'neutral';
}

function formatPct(value: number | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  const pct = value <= 1 ? value * 100 : value;
  return `${pct.toFixed(0)}%`;
}

export function ReportCitationRulesPanel({
  api,
  runId,
  filename = 'report.docx',
  isFinalized = false,
  availableObjects = [],
  onFocusObject,
  onAskAiFix,
  onOpenCorrection,
}: ReportCitationRulesPanelProps) {
  // Block 1: Zero-LLM Deterministic Rules Check
  const [rulesResult, setRulesResult] = useState<DeterministicRulesCheckResponse | null>(null);
  const [rulesRunning, setRulesRunning] = useState(false);
  const [rulesError, setRulesError] = useState('');

  // Block 2: Bound Citations
  const [citations, setCitations] = useState<RunCitationRecord[]>([]);
  const [citationsLoading, setCitationsLoading] = useState(true);
  const [citationsError, setCitationsError] = useState('');
  const [addingCitation, setAddingCitation] = useState(false);
  const [savingCitation, setSavingCitation] = useState(false);

  const [newSourceKind, setNewSourceKind] = useState('datahub_metric');
  const [newSourceId, setNewSourceId] = useState('');
  const [newSourceLabel, setNewSourceLabel] = useState('');
  const [newTargetKind, setNewTargetKind] = useState<CitationTargetKind>('paragraph');
  const [newObjectId, setNewObjectId] = useState('');
  const [newCapturedValue, setNewCapturedValue] = useState('');

  const loadCitations = useCallback(
    async (signal?: AbortSignal) => {
      if (!runId) return;
      setCitationsLoading(true);
      setCitationsError('');
      try {
        const res = await fetchRunCitations(api, runId, signal);
        if (!signal?.aborted) {
          setCitations(Array.isArray(res.citations) ? res.citations : []);
        }
      } catch (err) {
        if (!signal?.aborted && (err as Error).name !== 'AbortError') {
          setCitationsError((err as Error).message || '读取来源引用失败');
        }
      } finally {
        if (!signal?.aborted) setCitationsLoading(false);
      }
    },
    [api, runId],
  );

  useEffect(() => {
    const controller = new AbortController();
    setRulesResult(null);
    setRulesError('');
    setAddingCitation(false);
    void loadCitations(controller.signal);
    return () => controller.abort();
  }, [loadCitations]);

  async function handleRunRulesCheck() {
    if (!runId || rulesRunning) return;
    setRulesRunning(true);
    setRulesError('');
    try {
      const res = await runDeterministicRulesCheck(api, runId, { filename });
      setRulesResult(res);
      notifyToast(
        res.issue_count === 0
          ? '规则核验全部通过，未发现数值或引用问题'
          : `规则核验完成：发现 ${res.issue_count} 项待核对问题`,
        { tone: res.blocker_count > 0 ? 'warning' : 'success' },
      );
    } catch (err) {
      setRulesError((err as Error).message || '运行规则核验失败');
    } finally {
      setRulesRunning(false);
    }
  }

  async function handleAddCitation() {
    if (!newSourceId.trim() || savingCitation || isFinalized) return;
    setSavingCitation(true);
    setCitationsError('');
    try {
      const nextList = [
        ...citations.map((c) => ({
          citation_id: c.citation_id,
          filename: c.filename,
          object_id: c.object_id,
          target_kind: c.target_kind,
          section_label: c.section_label,
          source_kind: c.source_kind,
          source_id: c.source_id,
          source_version: c.source_version,
          source_label: c.source_label,
          metric_key: c.metric_key,
          captured_value: c.captured_value,
          captured_unit: c.captured_unit,
          captured_at: c.captured_at,
        })),
        {
          filename,
          object_id: newTargetKind === 'report_level' ? '' : newObjectId.trim(),
          target_kind: newTargetKind,
          source_kind: newSourceKind,
          source_id: newSourceId.trim(),
          source_label: newSourceLabel.trim(),
          captured_value: newCapturedValue.trim(),
        },
      ];
      const saved = await saveRunCitations(api, runId, nextList, true);
      setCitations(saved.citations || []);
      setAddingCitation(false);
      setNewSourceId('');
      setNewSourceLabel('');
      setNewCapturedValue('');
      notifyToast('已保存来源引用绑定', { tone: 'success' });
    } catch (err) {
      setCitationsError((err as Error).message || '保存引用绑定失败');
    } finally {
      setSavingCitation(false);
    }
  }

  async function handleRemoveCitation(citationId: string) {
    if (isFinalized || savingCitation) return;
    setSavingCitation(true);
    setCitationsError('');
    try {
      const remaining = citations
        .filter((c) => c.citation_id !== citationId)
        .map((c) => ({
          citation_id: c.citation_id,
          filename: c.filename,
          object_id: c.object_id,
          target_kind: c.target_kind,
          section_label: c.section_label,
          source_kind: c.source_kind,
          source_id: c.source_id,
          source_version: c.source_version,
          source_label: c.source_label,
          metric_key: c.metric_key,
          captured_value: c.captured_value,
          captured_unit: c.captured_unit,
          captured_at: c.captured_at,
        }));
      const saved = await saveRunCitations(api, runId, remaining, true);
      setCitations(saved.citations || []);
      notifyToast('已解绑该来源引用', { tone: 'info' });
    } catch (err) {
      setCitationsError((err as Error).message || '解绑来源引用失败');
    } finally {
      setSavingCitation(false);
    }
  }

  const objectSelectOptions: Array<[string, string]> = [
    ['', '选择绑定段落/对象（留空按整篇）'],
    ...availableObjects.slice(0, 80).map((obj): [string, string] => [
      obj.id,
      obj.group ? `${obj.group} · ${obj.label}` : obj.label,
    ]),
  ];

  return (
    <div className="rwb-cr-panel" data-report-citation-rules-panel="">
      {/* Block 1: Zero-LLM Deterministic Rules Check */}
      <section className="rwb-cr-section" data-rules-check-section="">
        <header className="rwb-cr-head">
          <strong>零 LLM 规则核验</strong>
          <Button
            size="sm"
            variant="primary"
            pending={rulesRunning}
            data-run-rules-check=""
            onClick={handleRunRulesCheck}
          >
            <ShellIcon name="listChecks" />
            <span>{rulesResult ? '重新核验' : '运行规则核验'}</span>
          </Button>
        </header>

        {rulesError ? <StatusBanner tone="danger">{rulesError}</StatusBanner> : null}

        {rulesResult ? (
          <>
            <div className="rwb-cr-metrics">
              <div className="rwb-cr-metric">
                <span className="rwb-handoff-meta">引用覆盖率</span>
                <strong className="rwb-cr-metric-val">
                  {formatPct(rulesResult.citation_coverage)}
                </strong>
              </div>
              <div className="rwb-cr-metric">
                <span className="rwb-handoff-meta">数值一致率</span>
                <strong className="rwb-cr-metric-val">
                  {formatPct(rulesResult.numeric_consistency_rate)}
                </strong>
              </div>
            </div>

            {rulesResult.issues.length === 0 ? (
              <p className="rwb-handoff-meta">
                {rulesResult.summary || '全部确定性数值与引用规则检查通过。'}
              </p>
            ) : (
              <div className="rwb-stack-xs" data-rules-check-issues="">
                {rulesResult.issues.map((issue) => (
                  <div key={issue.issue_id} className="rwb-cr-issue-row">
                    <div className="rwb-cr-row-top">
                      <Badge size="sm" tone={issueSeverityTone(issue.severity)}>
                        {CATEGORY_LABELS[issue.category] || issue.category}
                      </Badge>
                      <span
                        className="rwb-handoff-meta rwb-ellipsis"
                        data-tooltip={issue.location || issue.object_id}
                      >
                        {issue.location || issue.object_id || '全文'}
                      </span>
                    </div>
                    <div className="rwb-cr-issue-desc">{issue.description}</div>
                    {issue.snippet ? (
                      <small className="rwb-handoff-meta rwb-ellipsis" data-tooltip={issue.snippet}>
                        「{issue.snippet}」
                      </small>
                    ) : null}
                    <div className="rwb-cr-row-actions">
                      {issue.object_id && onFocusObject ? (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => onFocusObject(issue.object_id)}
                        >
                          定位
                        </Button>
                      ) : null}
                      {onAskAiFix ? (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => onAskAiFix(issue)}
                        >
                          <ShellIcon name="spark" />
                          <span>交给 AI 修正</span>
                        </Button>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </>
        ) : (
          <p className="rwb-handoff-meta">
            确定性检测虚构数字（±5% 容差）、单位/期间口径冲突、失效引用及单源依赖。
          </p>
        )}
      </section>

      {/* Block 2: Bound Citations & Source Correction Trigger */}
      <section className="rwb-cr-section" data-citations-section="">
        <header className="rwb-cr-head">
          <div className="rwb-handoff-tags">
            <strong>来源引用与更正</strong>
            <span className="rwb-handoff-meta rwb-mono-num">{citations.length}</span>
            {isFinalized ? (
              <Badge size="sm" tone="neutral">
                已定稿只读
              </Badge>
            ) : null}
          </div>
          <div className="rwb-cr-row-actions">
            {!isFinalized ? (
              <Button
                size="sm"
                variant="ghost"
                data-toggle-add-citation=""
                onClick={() => setAddingCitation((v) => !v)}
              >
                <ShellIcon name={addingCitation ? 'close' : 'plus'} />
                <span>{addingCitation ? '取消' : '绑定引用'}</span>
              </Button>
            ) : null}
            {onOpenCorrection ? (
              <Button
                size="sm"
                variant="ghost"
                data-open-correction-center=""
                onClick={() => {
                  const first = citations[0];
                  onOpenCorrection(
                    first
                      ? {
                          source_kind: first.source_kind,
                          source_id: first.source_id,
                          source_label: first.source_label,
                          old_version: first.source_version,
                          old_value: first.captured_value,
                        }
                      : undefined,
                  );
                }}
              >
                分析来源更正
              </Button>
            ) : null}
          </div>
        </header>

        {citationsError ? <StatusBanner tone="danger">{citationsError}</StatusBanner> : null}

        {addingCitation && !isFinalized ? (
          <div className="rwb-stack-xs rwb-cr-add-form" data-add-citation-form="">
            <div className="rwb-corr-form">
              <Field label="来源类型">
                {() => (
                  <TightSelect
                    name="cit_source_kind"
                    label="来源类型"
                    value={newSourceKind}
                    options={SOURCE_KIND_OPTIONS}
                    onChange={setNewSourceKind}
                  />
                )}
              </Field>
              <Field label="绑定粒度">
                {() => (
                  <TightSelect
                    name="cit_target_kind"
                    label="绑定粒度"
                    value={newTargetKind}
                    options={TARGET_KIND_OPTIONS}
                    onChange={(v) => setNewTargetKind(v as CitationTargetKind)}
                  />
                )}
              </Field>
            </div>
            <Field label="来源标识 (source_id)" required>
              {(attrs) => (
                <input
                  {...attrs}
                  placeholder="如 etf_weekly_flow"
                  maxLength={160}
                  value={newSourceId}
                  onChange={(e) => setNewSourceId(e.target.value)}
                />
              )}
            </Field>
            {newTargetKind !== 'report_level' ? (
              <Field label="绑定文档对象">
                {() =>
                  availableObjects.length > 0 ? (
                    <TightSelect
                      name="cit_object_id"
                      label="绑定文档对象"
                      value={newObjectId}
                      options={objectSelectOptions}
                      onChange={setNewObjectId}
                    />
                  ) : (
                    <input
                      placeholder="对象 ID（留空按整篇）"
                      value={newObjectId}
                      onChange={(e) => setNewObjectId(e.target.value)}
                    />
                  )
                }
              </Field>
            ) : null}
            <div className="rwb-corr-form">
              <Field label="来源标题">
                {(attrs) => (
                  <input
                    {...attrs}
                    placeholder="可选"
                    value={newSourceLabel}
                    onChange={(e) => setNewSourceLabel(e.target.value)}
                  />
                )}
              </Field>
              <Field label="摘录数值">
                {(attrs) => (
                  <input
                    {...attrs}
                    placeholder="如 +12.5 亿元"
                    value={newCapturedValue}
                    onChange={(e) => setNewCapturedValue(e.target.value)}
                  />
                )}
              </Field>
            </div>
            <div className="rwb-cr-row-actions">
              <Button
                size="sm"
                variant="primary"
                disabled={!newSourceId.trim() || savingCitation}
                pending={savingCitation}
                onClick={handleAddCitation}
              >
                保存绑定
              </Button>
            </div>
          </div>
        ) : null}

        {citationsLoading && !citations.length ? (
          <StateView variant="loading" layout="feed" title="正在读取来源引用" />
        ) : !citations.length ? (
          <p className="rwb-handoff-meta">
            当前报告尚未登记来源引用绑定。
            {isFinalized ? '（已定稿报告禁止原地修改引用）' : ''}
          </p>
        ) : (
          <div className="rwb-stack-xs" data-citations-list="">
            {citations.map((cit) => (
              <div key={cit.citation_id} className="rwb-cr-cit-row">
                <div className="rwb-cr-row-top">
                  <strong
                    className="rwb-ellipsis"
                    data-tooltip={cit.source_label || `${cit.source_kind}:${cit.source_id}`}
                  >
                    {cit.source_label || cit.source_id}
                  </strong>
                  <Badge size="sm" tone="neutral">
                    {cit.target_kind === 'report_level' ? '整篇' : cit.target_kind}
                  </Badge>
                </div>
                <span className="rwb-handoff-meta">
                  {cit.source_kind}:{cit.source_id}
                  {cit.captured_value ? ` · ${cit.captured_value}` : ''}
                  {cit.source_version ? ` · ${cit.source_version}` : ''}
                </span>
                <div className="rwb-cr-row-actions">
                  {cit.object_id && onFocusObject ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => onFocusObject(cit.object_id)}
                    >
                      定位
                    </Button>
                  ) : null}
                  {onOpenCorrection ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() =>
                        onOpenCorrection({
                          source_kind: cit.source_kind,
                          source_id: cit.source_id,
                          source_label: cit.source_label,
                          old_version: cit.source_version,
                          old_value: cit.captured_value,
                        })
                      }
                    >
                      更正分析
                    </Button>
                  ) : null}
                  {!isFinalized ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={savingCitation}
                      aria-label="解绑引用"
                      onClick={() => handleRemoveCitation(cit.citation_id)}
                    >
                      <ShellIcon name="trash" />
                    </Button>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
