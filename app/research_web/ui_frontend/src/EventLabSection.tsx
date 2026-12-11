import React, { useEffect, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassCard,
  Select,
  StateView,
  StatusBanner,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import './styles/phase3-simulation.css';
import { DataTable, sanitizeHref, type DataTableColumn, type DataTableRow } from './workspace-utils';
import type {
  EventLabDetailModel,
  EventLabFilterState,
  EventLabRecord,
  EventLabSectionProps,
  EventLabStudyDraft,
  EventLabViewKind,
  WorkspaceNoticeTone,
} from './workspace-types';

const DEFAULT_VIEWS: Array<{ id: EventLabViewKind; label: string; href: string; active?: boolean }> = [
  { id: 'timeline', label: '事件时间线', href: '#/intel/timeline' },
  { id: 'studies', label: '事件与日历研究', href: '#/simulation/events' },
  { id: 'scores', label: '六维评分', href: '#/simulation/scores' },
];

const MARKETS: Record<string, string> = {
  CN: 'A股',
  US: '美股',
  HK: '港股',
};

const FAMILY_LABELS: Record<string, string> = {
  holiday: '节假日',
  weekday: '星期效应',
  month_end: '月末',
  month_start: '月初',
  quarter_end: '季末',
  quarter_start: '季初',
  year_end: '年末',
  year_start: '年初',
  macro: '宏观',
  policy: '政策',
  geopolitics: '地缘冲突',
  war: '战争',
  sports: '赛事',
  disaster: '灾害',
  unexpected: '突发事件',
  other: '其他重大事件',
};

const STATUS_LABELS: Record<string, string> = {
  candidate: '待确认',
  confirmed: '已确认',
  rejected: '已拒绝',
  announced: '已公布日程',
  scheduled: '已公布日程',
  occurred: '已发生',
  ongoing: '持续中',
  postponed: '已延期',
  cancelled: '已取消',
  scenario: '风险情景',
  DATA_INELIGIBLE: '数据不具备资格',
  INSUFFICIENT_SAMPLE: '样本不足',
  VALIDATION_FAILED: '验证未通过',
  VALIDATED: '冻结版本验证通过',
};

const EVENT_CATEGORIES: Record<string, string> = {
  macro: '宏观',
  policy: '政策',
  geopolitics: '地缘冲突',
  war: '战争',
  sports: '赛事',
  disaster: '灾害',
  unexpected: '突发事件',
  calendar: '日历效应',
  other: '其他',
};

const EVENT_LIFECYCLES: Record<string, string> = {
  announced: '已公布日程',
  occurred: '已发生',
  ongoing: '持续中',
  postponed: '已延期',
  cancelled: '已取消',
  scenario: '风险情景',
};

const EVENT_PRECISIONS: Record<string, string> = {
  month: '月份',
  day: '日期',
  minute: '含时区的时刻',
  interval: '日期区间',
  unknown: '时间精度待核实',
};

function toTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

function admissionTone(status?: string): Tone {
  if (status === 'confirmed' || status === 'VALIDATED') return 'success';
  if (status === 'rejected' || status === 'VALIDATION_FAILED' || status === 'DATA_INELIGIBLE') {
    return 'danger';
  }
  if (status === 'INSUFFICIENT_SAMPLE') return 'warning';
  return 'neutral';
}

function formatRuleLabel(rule: string): string {
  if (rule === 'holiday_episode') return '完整休市段';
  if (rule === 'reopening_gap') return '复市跳空';
  if (rule === 'event_during') return '事件期间';
  const weekday = /^weekday_(\d)_(\d+)$/.exec(rule);
  if (weekday) return `星期${'一二三四五'[Number(weekday[1])] || ''} · ${weekday[2]}交易日窗口`;
  const match = /^(holiday|event|month|quarter|year)_(pre|post|start|end)_(\d+)$/.exec(rule);
  if (!match) return rule;
  const prefixMap: Record<string, string> = {
    holiday: '节假日',
    event: '事件',
    month: '月',
    quarter: '季',
    year: '年',
  };
  const dirMap: Record<string, string> = {
    pre: '前',
    post: '后',
    start: '初',
    end: '末',
  };
  return `${prefixMap[match[1]] || match[1]}${dirMap[match[2]] || match[2]}${match[3]}交易日窗口`;
}

function formatPercent(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${(100 * value).toFixed(2)}%` : '待验证';
}

function calendarBasisText(basis?: string): string {
  const map: Record<string, string> = {
    verified_sessions: '已核验的交易时段',
    observed_price_dates_only: '仅已有行情日期，完整交易日历待核验',
    provider_declared_days_standard_hours_unverified: '已登记来源日期，特殊时段与历史公告待核验',
  };
  return (basis && map[basis]) || '按资料来源合同计算';
}

function EventDetailPanel({
  detail,
  busy,
  onClose,
  onViewLatest,
  onViewVersions,
  onViewVersion,
  onOpenEventDetail,
  onViewStudyRun,
  onContinueSource,
  onReviseEvent,
  onSplitEvent,
}: {
  detail: EventLabDetailModel;
  busy: boolean;
  onClose?: () => void;
  onViewLatest?: (eventId: string) => void;
  onViewVersions?: (eventId: string) => void;
  onViewVersion?: (eventId: string, revision: number) => void;
  onOpenEventDetail?: (eventId: string) => void;
  onViewStudyRun?: (runId: string) => void;
  onContinueSource?: (jobId: string) => void;
  onReviseEvent?: EventLabSectionProps['onReviseEvent'];
  onSplitEvent?: EventLabSectionProps['onSplitEvent'];
}) {
  const event = detail.event;
  const isEventEdit = detail.kind === 'event_detail';
  const isEventMeta = detail.kind === 'event_detail' || detail.kind === 'event_historical';
  const [revTitle, setRevTitle] = useState(event?.title || '');
  const [revCategory, setRevCategory] = useState(event?.category || 'macro');
  const [revPrecision, setRevPrecision] = useState(event?.datePrecision || 'day');
  const [revStart, setRevStart] = useState(event?.occurrenceStart || '');
  const [revEnd, setRevEnd] = useState(event?.occurrenceEnd || '');
  const [revLifecycle, setRevLifecycle] = useState(event?.lifecycle || 'occurred');
  const [revMarkets, setRevMarkets] = useState<string[]>(event?.markets || []);
  const [revDescription, setRevDescription] = useState(event?.description || '');
  const [revReason, setRevReason] = useState('');

  const [splitTitle0, setSplitTitle0] = useState(event?.title || '');
  const [splitStart0, setSplitStart0] = useState(event?.occurrenceStart || '');
  const [splitEnd0, setSplitEnd0] = useState(event?.occurrenceEnd || '');
  const [splitTitle1, setSplitTitle1] = useState(event?.title || '');
  const [splitStart1, setSplitStart1] = useState(event?.occurrenceStart || '');
  const [splitEnd1, setSplitEnd1] = useState(event?.occurrenceEnd || '');
  const [splitReason, setSplitReason] = useState('');

  useEffect(() => {
    setRevTitle(event?.title || '');
    setRevCategory(event?.category || 'macro');
    setRevPrecision(event?.datePrecision || 'day');
    setRevStart(event?.occurrenceStart || '');
    setRevEnd(event?.occurrenceEnd || '');
    setRevLifecycle(event?.lifecycle || 'occurred');
    setRevMarkets(event?.markets || []);
    setRevDescription(event?.description || '');
    setRevReason('');
    setSplitTitle0(event?.title || '');
    setSplitStart0(event?.occurrenceStart || '');
    setSplitEnd0(event?.occurrenceEnd || '');
    setSplitTitle1(event?.title || '');
    setSplitStart1(event?.occurrenceStart || '');
    setSplitEnd1(event?.occurrenceEnd || '');
    setSplitReason('');
  }, [detail.id, detail.revision, event?.title, event?.occurrenceStart, event?.occurrenceEnd]);

  const jsonHref = sanitizeHref(detail.exportJsonHref);
  const csvHref = sanitizeHref(detail.exportCsvHref);

  const summaryColumns: DataTableColumn[] = [
    { key: 'rule', label: '窗口' },
    { key: 'n', label: '样本', align: 'right' },
    { key: 'mean', label: '均值', align: 'right' },
    { key: 'median', label: '中位数', align: 'right' },
    { key: 'down', label: '下跌次数', align: 'right' },
  ];

  const summaryRows: DataTableRow[] = (detail.summaryRows || []).map((stat) => ({
    id: stat.rule,
    cells: {
      rule: stat.ruleLabel || formatRuleLabel(stat.rule),
      n: String(stat.n),
      mean: formatPercent(stat.mean),
      median: formatPercent(stat.median),
      down: String(stat.down),
    },
  }));

  return (
    <GlassCard
      title={detail.title || '研究证据与结果'}
      className="market-panel event-lab-detail"
      elevated
      actions={
        <Button
          variant="ghost"
          size="sm"
          data-event-action="close"
          onClick={onClose}
        >
          关闭详情
        </Button>
      }
    >
      <div className="event-lab-detail-stack">
        {detail.validationStatus ? (
          <div className="event-lab-detail-meta">
            <Badge tone={admissionTone(detail.validationStatus)}>
              {STATUS_LABELS[detail.validationStatus] || detail.validationStatus}
            </Badge>
          </div>
        ) : null}

        {detail.calendarBasis ? (
          <p className="rwb-muted">日历口径：{calendarBasisText(detail.calendarBasis)}</p>
        ) : null}

        {isEventMeta && event ? (
          <div className="event-lab-event-meta">
            <p>
              {detail.kind === 'event_historical' ? '历史只读版本' : '当前读取版本'}{' '}
              {detail.revision ?? event.revision ?? '—'} ·{' '}
              {event.occurrenceStart || event.occursAt || '时间待核实'}
              {event.occurrenceEnd ? ` 至 ${event.occurrenceEnd}` : ''} ·{' '}
              {(event.category && EVENT_CATEGORIES[event.category]) || event.category || '类别待核实'} ·{' '}
              {(event.lifecycle && EVENT_LIFECYCLES[event.lifecycle]) || event.lifecycle || '状态待核实'}
            </p>
            <p>
              时间精度：{(event.datePrecision && EVENT_PRECISIONS[event.datePrecision]) || '待核实'} ·
              相关市场：{(event.markets || []).map((id) => MARKETS[id] || id).join('、') || '待核实'} ·
              人工处理：{(event.admission && STATUS_LABELS[event.admission]) || '待确认'}
            </p>
            <p>{event.description || '暂无说明'}</p>
            <p className="rwb-muted">
              首次取得：{event.firstObserved || '待核实'}；公告／首次公开：
              {event.sourcePublishedAt || '未知'}。人工处理不授予历史时点或评分资格。
            </p>
            <div className="button-row">
              {detail.id ? (
                <Button
                  variant="ghost"
                  size="sm"
                  data-event-versions={detail.id}
                  onClick={() => onViewVersions?.(detail.id!)}
                >
                  查看版本历史
                </Button>
              ) : null}
              {detail.id ? (
                <Button
                  variant="ghost"
                  size="sm"
                  data-event-latest={detail.id}
                  onClick={() => onViewLatest?.(detail.id!)}
                >
                  {detail.kind === 'event_historical' ? '读取当前版本' : '重新读取当前版本'}
                </Button>
              ) : null}
            </div>
            {event.supersededBy ? (
              <StatusBanner tone="warning">
                此事件已由合并或拆分替代，保留历史记录。
              </StatusBanner>
            ) : null}
          </div>
        ) : null}

        {isEventEdit && event && !event.supersededBy ? (
          <div className="event-lab-edit-disclosures">
            <details className="rwb-ev-disclosure">
              <summary className="rwb-ev-disclosure-summary">
                <ShellIcon name="chevronDown" className="rwb-ev-disclosure-chevron" />
                <span>修订事件事实或日程</span>
              </summary>
              <p className="rwb-muted">
                保存基于版本 {detail.revision ?? event.revision ?? 1}；并发变更会拒绝提交，需重新读取并核对。修订后重新待确认，不补造历史可得性。
              </p>
              <form
                data-event-revise=""
                data-event-id={detail.id}
                data-event-revision={String(detail.revision ?? event.revision ?? 1)}
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!detail.id || !revMarkets.length) return;
                  onReviseEvent?.({
                    eventId: detail.id,
                    expectedRevision: detail.revision ?? event.revision ?? 1,
                    title: revTitle,
                    category: revCategory,
                    occurrenceStart: revStart,
                    occurrenceEnd: revEnd || null,
                    datePrecision: revPrecision,
                    markets: revMarkets,
                    lifecycle: revLifecycle,
                    description: revDescription,
                    reason: revReason,
                  });
                }}
              >
                <div className="event-lab-form-grid">
                  <Field label="事件名称" required>
                    {(attrs) => (
                      <input
                        {...attrs}
                        name="title"
                        maxLength={300}
                        required
                        value={revTitle}
                        onChange={(e) => setRevTitle(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                  <Field label="类别">
                    {(attrs) => (
                      <Select
                        {...attrs}
                        name="category"
                        value={revCategory}
                        onChange={(e) => setRevCategory(e.currentTarget.value)}
                      >
                        {Object.entries(EVENT_CATEGORIES).map(([id, label]) => (
                          <option key={id} value={id}>
                            {label}
                          </option>
                        ))}
                      </Select>
                    )}
                  </Field>
                  <Field label="时间精度">
                    {(attrs) => (
                      <Select
                        {...attrs}
                        name="date_precision"
                        value={revPrecision}
                        onChange={(e) => setRevPrecision(e.currentTarget.value)}
                      >
                        {Object.entries(EVENT_PRECISIONS).map(([id, label]) => (
                          <option key={id} value={id}>
                            {label}
                          </option>
                        ))}
                      </Select>
                    )}
                  </Field>
                  <Field label="开始时间" required>
                    {(attrs) => (
                      <input
                        {...attrs}
                        name="occurrence_start"
                        maxLength={40}
                        required
                        value={revStart}
                        onChange={(e) => setRevStart(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                  <Field label="结束时间（未知可留空）">
                    {(attrs) => (
                      <input
                        {...attrs}
                        name="occurrence_end"
                        maxLength={40}
                        value={revEnd}
                        onChange={(e) => setRevEnd(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                  <Field label="事件状态">
                    {(attrs) => (
                      <Select
                        {...attrs}
                        name="lifecycle"
                        value={revLifecycle}
                        onChange={(e) => setRevLifecycle(e.currentTarget.value)}
                      >
                        {Object.entries(EVENT_LIFECYCLES).map(([id, label]) => (
                          <option key={id} value={id}>
                            {label}
                          </option>
                        ))}
                      </Select>
                    )}
                  </Field>
                </div>
                <fieldset className="event-lab-market-checks">
                  <legend>相关市场</legend>
                  {Object.entries(MARKETS).map(([id, label]) => (
                    <label key={id}>
                      <input
                        type="checkbox"
                        name="market"
                        value={id}
                        checked={revMarkets.includes(id)}
                        onChange={(e) => {
                          const checked = e.currentTarget.checked;
                          setRevMarkets((prev) =>
                            checked ? [...new Set([...prev, id])] : prev.filter((m) => m !== id),
                          );
                        }}
                      />
                      <span>{label}</span>
                    </label>
                  ))}
                </fieldset>
                <Field label="说明">
                  {(attrs) => (
                    <textarea
                      {...attrs}
                      name="description"
                      maxLength={10000}
                      rows={3}
                      value={revDescription}
                      onChange={(e) => setRevDescription(e.currentTarget.value)}
                    />
                  )}
                </Field>
                <Field label="修订理由" required>
                  {(attrs) => (
                    <textarea
                      {...attrs}
                      name="reason"
                      maxLength={2000}
                      rows={2}
                      required
                      value={revReason}
                      onChange={(e) => setRevReason(e.currentTarget.value)}
                    />
                  )}
                </Field>
                <Button type="submit" variant="secondary" disabled={busy || !revMarkets.length}>
                  保存新待审版本
                </Button>
              </form>
            </details>

            <details className="rwb-ev-disclosure">
              <summary className="rwb-ev-disclosure-summary">
                <ShellIcon name="chevronDown" className="rwb-ev-disclosure-chevron" />
                <span>拆分为两个事件候选</span>
              </summary>
              <p className="rwb-muted">
                两个子事件沿用本版本的类别、市场、状态、时间精度和说明；分别核对名称与时间。父事件保留并标记被替代，子事件重新待确认。
              </p>
              <form
                data-event-split=""
                data-event-id={detail.id}
                data-event-revision={String(detail.revision ?? event.revision ?? 1)}
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!detail.id) return;
                  onSplitEvent?.({
                    eventId: detail.id,
                    expectedRevision: detail.revision ?? event.revision ?? 1,
                    reason: splitReason,
                    children: [
                      {
                        title: splitTitle0,
                        occurrenceStart: splitStart0,
                        occurrenceEnd: splitEnd0 || null,
                      },
                      {
                        title: splitTitle1,
                        occurrenceStart: splitStart1,
                        occurrenceEnd: splitEnd1 || null,
                      },
                    ],
                  });
                }}
              >
                <fieldset>
                  <legend>子事件 1</legend>
                  <Field label="名称" required>
                    {(attrs) => (
                      <input
                        {...attrs}
                        name="child_0_title"
                        maxLength={300}
                        required
                        value={splitTitle0}
                        onChange={(e) => setSplitTitle0(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                  <Field label="开始时间" required>
                    {(attrs) => (
                      <input
                        {...attrs}
                        name="child_0_occurrence_start"
                        maxLength={40}
                        required
                        value={splitStart0}
                        onChange={(e) => setSplitStart0(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                  <Field label="结束时间（未知可留空）">
                    {(attrs) => (
                      <input
                        {...attrs}
                        name="child_0_occurrence_end"
                        maxLength={40}
                        value={splitEnd0}
                        onChange={(e) => setSplitEnd0(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                </fieldset>
                <fieldset>
                  <legend>子事件 2</legend>
                  <Field label="名称" required>
                    {(attrs) => (
                      <input
                        {...attrs}
                        name="child_1_title"
                        maxLength={300}
                        required
                        value={splitTitle1}
                        onChange={(e) => setSplitTitle1(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                  <Field label="开始时间" required>
                    {(attrs) => (
                      <input
                        {...attrs}
                        name="child_1_occurrence_start"
                        maxLength={40}
                        required
                        value={splitStart1}
                        onChange={(e) => setSplitStart1(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                  <Field label="结束时间（未知可留空）">
                    {(attrs) => (
                      <input
                        {...attrs}
                        name="child_1_occurrence_end"
                        maxLength={40}
                        value={splitEnd1}
                        onChange={(e) => setSplitEnd1(e.currentTarget.value)}
                      />
                    )}
                  </Field>
                </fieldset>
                <Field label="拆分理由" required>
                  {(attrs) => (
                    <textarea
                      {...attrs}
                      name="reason"
                      maxLength={2000}
                      required
                      value={splitReason}
                      onChange={(e) => setSplitReason(e.currentTarget.value)}
                    />
                  )}
                </Field>
                <Button type="submit" variant="secondary" disabled={busy}>
                  拆分当前版本
                </Button>
              </form>
            </details>
          </div>
        ) : null}

        {detail.kind === 'event_versions' && detail.versions?.length ? (
          <div className="event-lab-versions">
            <h3>事件版本历史</h3>
            <p className="rwb-muted">历史版本只读；打开后显示该次保存的事实与来源状态。</p>
            {detail.id ? (
              <Button
                variant="ghost"
                size="sm"
                data-event-latest={detail.id}
                onClick={() => onViewLatest?.(detail.id!)}
              >
                读取当前版本
              </Button>
            ) : null}
            <ul className="event-lab-hairline-list">
              {detail.versions.map((ver) => (
                <li key={ver.revision}>
                  <Button
                    variant="ghost"
                    size="sm"
                    data-event-id={detail.id}
                    data-event-version={String(ver.revision)}
                    onClick={() => detail.id && onViewVersion?.(detail.id, ver.revision)}
                  >
                    版本 {ver.revision} · {ver.title}
                  </Button>
                  {ver.revisionReason ? <span className="rwb-muted"> · {ver.revisionReason}</span> : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {detail.kind === 'event_split' && detail.splitChildren?.length ? (
          <div className="event-lab-split-children">
            <p>拆分完成；子事件仍须确认与冻结。</p>
            <ul className="event-lab-hairline-list">
              {detail.splitChildren.map((child) => (
                <li key={child.id}>
                  <Button
                    variant="ghost"
                    size="sm"
                    data-event-detail={child.id}
                    onClick={() => onOpenEventDetail?.(child.id)}
                  >
                    {child.title} · 版本 {child.revision}
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {detail.kind === 'study_history' && detail.historyRuns?.length ? (
          <ul className="event-lab-history-list event-lab-hairline-list">
            {detail.historyRuns.map((run) => (
              <li key={run.id}>
                <Button
                  variant="ghost"
                  size="sm"
                  data-study-run={run.id}
                  onClick={() => onViewStudyRun?.(run.id)}
                >
                  {run.label}
                </Button>
              </li>
            ))}
          </ul>
        ) : null}

        {summaryRows.length > 0 ? (
          <DataTable columns={summaryColumns} rows={summaryRows} ariaLabel="事件窗口描述统计" />
        ) : null}

        {jsonHref || csvHref ? (
          <div className="button-row">
            {jsonHref ? (
              <a className="rwb-button" data-variant="ghost" href={jsonHref}>
                导出可复算 JSON
              </a>
            ) : null}
            {csvHref ? (
              <a className="rwb-button" data-variant="ghost" href={csvHref}>
                导出窗口 CSV
              </a>
            ) : null}
          </div>
        ) : null}

        {detail.canContinueSource && detail.id ? (
          <Button
            variant="secondary"
            data-source-next={detail.id}
            onClick={() => onContinueSource?.(detail.id!)}
          >
            继续本来源下一批
          </Button>
        ) : null}

        {detail.rawJson ? (
          <details className="rwb-ev-disclosure">
            <summary className="rwb-ev-disclosure-summary">
              <ShellIcon name="chevronDown" className="rwb-ev-disclosure-chevron" />
              <span>来源、版本、计算与缺口</span>
            </summary>
            <pre className="rwb-md-pre">{detail.rawJson}</pre>
          </details>
        ) : null}
      </div>
    </GlassCard>
  );
}

export function EventLabSection(props: EventLabSectionProps) {
  const {
    view,
    title,
    subtitle,
    notices = [],
    loading = false,
    busy = false,
    error = null,
    message = null,
    views = DEFAULT_VIEWS,
    filters = { period: 'future', market: '', category: '', start: '', end: '', q: '' },
    rows = [],
    selectedIds = [],
    hasMore = false,
    sources = [],
    scheduleSource = '',
    scheduleDraft,
    indices = [],
    bundles = [],
    freezes = [],
    sourceChoices = [],
    choices = {},
    families = {},
    studyDraft = {},
    studySelection = [],
    validationBatches = [],
    detail = null,
    onFilterChange,
    onApplyFilters,
    onSelectEvent,
    onOpenEventDetail,
    onConfirmEvent,
    onRejectEvent,
    onFreezeEvent,
    onOpenCoverage,
    onLoadMore,
    onCreateEvent,
    onMergeEvents,
    onReviseEvent,
    onSplitEvent,
    onViewEventVersions,
    onViewEventVersion,
    onViewLatestEvent,
    onRefreshSource,
    onSelectScheduleSource,
    onSaveSchedule,
    onContinueSource,
    onStudyDraftChange,
    onCreateStudy,
    onImportStudySource,
    onAnalyzeStudy,
    onPreflightStudy,
    onViewStudyDetail,
    onViewStudyHistory,
    onViewStudyRun,
    onToggleStudySelection,
    onSealStudies,
    onEvaluateBatch,
    onRunStudy,
    onViewScoreDetail,
    onCloseDetail,
    onSubmitAction,
  } = props;

  const [filterDraft, setFilterDraft] = useState<EventLabFilterState>(filters);
  const [mergeTitle, setMergeTitle] = useState('');
  const [mergeReason, setMergeReason] = useState('');
  const [createForm, setCreateForm] = useState({
    title: '',
    category: 'macro',
    occurrenceStart: '',
    occurrenceEnd: '',
    lifecycle: 'announced',
    markets: [] as string[],
    description: '',
  });
  const [sourceRefreshId, setSourceRefreshId] = useState(sources[0]?.id || '');
  const [sourceRefreshYear, setSourceRefreshYear] = useState('');
  const [schedEnabled, setSchedEnabled] = useState(Boolean(scheduleDraft?.enabled));
  const [schedInterval, setSchedInterval] = useState(
    String(scheduleDraft?.intervalHours ?? 24),
  );
  const [importPriceChoice, setImportPriceChoice] = useState('');
  const [calBundleId, setCalBundleId] = useState('');
  const [calChoice, setCalChoice] = useState('');
  const [calFreezeId, setCalFreezeId] = useState('');
  const [nativeChoice, setNativeChoice] = useState('');
  const [nativeIndexId, setNativeIndexId] = useState(indices[0]?.value || '');
  const [nativeProxyRef, setNativeProxyRef] = useState('');
  const [linksState, setLinksState] = useState({
    bundle_id: '',
    index_calendar_ref: '',
    proxy_ref: '',
    proxy_prices_ref: '',
    proxy_calendar_ref: '',
    factor_inputs_ref: '',
  });
  const [evalBatchId, setEvalBatchId] = useState('');
  const [evalAck, setEvalAck] = useState(false);
  const [scoreInputsId, setScoreInputsId] = useState('');
  const [scoreValidationId, setScoreValidationId] = useState('');
  const [scoreOverlayIds, setScoreOverlayIds] = useState<string[]>([]);

  useEffect(() => {
    setFilterDraft(filters);
  }, [filters.period, filters.market, filters.category, filters.start, filters.end, filters.q]);

  useEffect(() => {
    if (sources.length && !sources.some((s) => s.id === sourceRefreshId)) {
      setSourceRefreshId(sources[0].id);
    }
  }, [sources, sourceRefreshId]);

  useEffect(() => {
    if (!nativeIndexId && indices[0]?.value) {
      setNativeIndexId(indices[0].value);
    }
  }, [indices, nativeIndexId]);

  useEffect(() => {
    setSchedEnabled(Boolean(scheduleDraft?.enabled));
    if (scheduleDraft?.intervalHours !== undefined) {
      setSchedInterval(String(scheduleDraft.intervalHours));
    }
  }, [scheduleSource, scheduleDraft?.enabled, scheduleDraft?.intervalHours]);

  const activeViewMeta = views.find((v) => v.id === view) || views[0];
  const headingTitle = title || activeViewMeta?.label || '事件时间线';

  const updateFilterField = (key: keyof EventLabFilterState, val: string) => {
    const next = { ...filterDraft, [key]: val };
    setFilterDraft(next);
    onFilterChange?.(next);
  };

  const hasActiveTimelineFilters = Boolean(
    (filterDraft.period && filterDraft.period !== 'future') ||
      filterDraft.market ||
      filterDraft.category ||
      filterDraft.start ||
      filterDraft.end ||
      (filterDraft.q || '').trim(),
  );

  const clearTimelineFilters = () => {
    const reset: EventLabFilterState = {
      period: 'future',
      market: '',
      category: '',
      start: '',
      end: '',
      q: '',
    };
    setFilterDraft(reset);
    onFilterChange?.(reset);
    onApplyFilters?.(reset);
  };

  const timelineColumns: DataTableColumn[] = [
    { key: 'select', label: '选择' },
    { key: 'title', label: '事件' },
    { key: 'occurs', label: '发生／计划时间' },
    { key: 'markets', label: '市场' },
    { key: 'status', label: '状态' },
    { key: 'admission', label: '研究准入' },
  ];

  const timelineRows: DataTableRow[] = rows.map((record: EventLabRecord) => {
    const isChecked = selectedIds.includes(record.id);
    const statusKey = record.lifecycle || record.status || '';
    const admissionKey = record.admission || 'candidate';
    return {
      id: record.id,
      attributes: {
        'data-event-item': record.id,
      },
      cells: {
        select: (
          <input
            type="checkbox"
            aria-label={`选择 ${record.title}`}
            data-event-select={record.id}
            checked={isChecked}
            onChange={(e) => onSelectEvent?.(record.id, e.currentTarget.checked)}
          />
        ),
        title: (
          <Button
            variant="ghost"
            size="sm"
            data-event-detail={record.id}
            onClick={() => onOpenEventDetail?.(record.id)}
          >
            {record.title}
          </Button>
        ),
        occurs: record.occursAt || record.occurrenceStart || '时间待核实',
        markets: (record.markets || []).map((m) => MARKETS[m] || m).join('、') || '相关性待核验',
        status: STATUS_LABELS[statusKey] || statusKey || '待核实',
        admission: (
          <Badge tone={admissionTone(admissionKey)}>
            {STATUS_LABELS[admissionKey] || admissionKey || '待确认'}
          </Badge>
        ),
      },
    };
  });

  const selectedRecords = rows.filter((r) => selectedIds.includes(r.id));
  const familyKey = studyDraft.family || 'holiday';
  const familyRules = families[familyKey] || [];
  const selectedSchedSource =
    sources.find((s) => s.id === scheduleSource) || sources[0];
  const validatedChoices = (choices.validations || []).filter(
    (v) => v.status === 'VALIDATED' && ['base_score', 'event_overlay', 'calendar_overlay'].includes(v.role || ''),
  );
  const baseValidations = validatedChoices.filter((v) => v.role === 'base_score');
  const overlayValidations = validatedChoices.filter((v) =>
    ['event_overlay', 'calendar_overlay'].includes(v.role || ''),
  );

  return (
    <section
      className="event-lab intel-page"
      data-event-lab={view}
      data-event-timeline={view === 'timeline' ? 'true' : undefined}
      data-event-score={view === 'scores' ? 'true' : undefined}
      aria-busy={Boolean(loading || busy)}
    >
      <div className="rwb-sticky-page-head">
        <header className="event-lab-header">
          <div>
            <h1>{headingTitle}</h1>
            {subtitle ? <p className="rwb-muted">{subtitle}</p> : null}
          </div>
          <nav className="intel-tabs" aria-label="事件研究视图">
            {views.map((item) => {
              const safeHref = sanitizeHref(item.href) || '#';
              const isCurrent = item.active ?? item.id === view;
              return (
                <a
                  key={item.id}
                  href={safeHref}
                  aria-current={isCurrent ? 'page' : undefined}
                >
                  {item.label}
                </a>
              );
            })}
          </nav>
          <p className="rwb-muted">
            候选可浏览，确认并冻结后才能正式研究。历史数据覆盖、可成交回测、评分有效性分别验证。采集计划默认关闭。
          </p>
        </header>
      </div>

      {notices.map((notice, idx) => (
        <StatusBanner key={notice.id || `ev-notice-${idx}`} tone={toTone(notice.tone)}>
          {notice.text}
        </StatusBanner>
      ))}

      {error ? (
        <StatusBanner tone="danger" title="事件研究操作提示">
          {error}
        </StatusBanner>
      ) : null}

      {message ? (
        <StatusBanner tone="info">{message}</StatusBanner>
      ) : null}

      {loading ? (
        <StateView variant="loading" layout="table" title="正在读取事件研究数据">
          <p>正在同步冻结版本、来源覆盖与验证状态。</p>
        </StateView>
      ) : null}

      {view === 'timeline' ? (
        <div className="event-lab-timeline-body">
          <GlassCard title="筛选事件" compact>
            <form
              data-event-filters=""
              className="intel-filters"
              onSubmit={(e) => {
                e.preventDefault();
                onApplyFilters?.(filterDraft);
                onSubmitAction?.('filter', { ...filterDraft });
              }}
            >
              <Field label="时间范围">
                {(attrs) => (
                  <Select
                    {...attrs}
                    name="period"
                    data-event-filter="period"
                    value={filterDraft.period || 'future'}
                    onChange={(e) => updateFilterField('period', e.currentTarget.value)}
                  >
                    <option value="future">未来12个月</option>
                    <option value="history">历史（1990年起）</option>
                    <option value="scenarios">风险情景</option>
                  </Select>
                )}
              </Field>
              <Field label="市场">
                {(attrs) => (
                  <Select
                    {...attrs}
                    name="market"
                    data-event-filter="market"
                    value={filterDraft.market || ''}
                    onChange={(e) => updateFilterField('market', e.currentTarget.value)}
                  >
                    <option value="">全部市场</option>
                    {Object.entries(MARKETS).map(([code, label]) => (
                      <option key={code} value={code}>
                        {label}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <Field label="类别">
                {(attrs) => (
                  <Select
                    {...attrs}
                    name="category"
                    data-event-filter="category"
                    value={filterDraft.category || ''}
                    onChange={(e) => updateFilterField('category', e.currentTarget.value)}
                  >
                    <option value="">全部类别</option>
                    <option value="macro">宏观</option>
                    <option value="policy">政策</option>
                    <option value="geopolitics">地缘冲突</option>
                    <option value="war">战争</option>
                    <option value="sports">赛事</option>
                    <option value="unexpected">突发事件</option>
                    <option value="calendar">日历效应</option>
                  </Select>
                )}
              </Field>
              <Field label="开始日期">
                {(attrs) => (
                  <input
                    {...attrs}
                    name="start"
                    type="date"
                    min="1990-01-01"
                    data-event-filter="start"
                    value={filterDraft.start || ''}
                    onChange={(e) => updateFilterField('start', e.currentTarget.value)}
                  />
                )}
              </Field>
              <Field label="结束日期">
                {(attrs) => (
                  <input
                    {...attrs}
                    name="end"
                    type="date"
                    data-event-filter="end"
                    value={filterDraft.end || ''}
                    onChange={(e) => updateFilterField('end', e.currentTarget.value)}
                  />
                )}
              </Field>
              <Field label="搜索">
                {(attrs) => (
                  <div className="rwb-ev-search-wrap">
                    <input
                      {...attrs}
                      name="q"
                      type="search"
                      maxLength={120}
                      data-event-filter="q"
                      value={filterDraft.q || ''}
                      onChange={(e) => updateFilterField('q', e.currentTarget.value)}
                    />
                    {filterDraft.q ? (
                      <button
                        type="button"
                        className="rwb-search-clear"
                        aria-label="清空事件搜索"
                        data-event-search-clear=""
                        onClick={() => updateFilterField('q', '')}
                      >
                        <ShellIcon name="close" />
                      </button>
                    ) : null}
                  </div>
                )}
              </Field>
              <div className="rwb-ev-filter-actions">
                <Button type="submit" variant="primary" disabled={loading}>
                  筛选
                </Button>
                {hasActiveTimelineFilters ? (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    data-event-filter-clear=""
                    disabled={loading}
                    onClick={clearTimelineFilters}
                  >
                    清空筛选
                  </Button>
                ) : null}
              </div>
            </form>
          </GlassCard>

          <div className="intel-actions">
            <Button
              variant="primary"
              data-event-action="confirm"
              disabled={busy || !selectedIds.length}
              onClick={() => {
                onConfirmEvent?.(selectedIds);
                onSubmitAction?.('confirm', { ids: selectedIds });
              }}
            >
              确认所选
            </Button>
            <Button
              variant="secondary"
              data-event-action="reject"
              disabled={busy || !selectedIds.length}
              onClick={() => {
                onRejectEvent?.(selectedIds);
                onSubmitAction?.('reject', { ids: selectedIds });
              }}
            >
              拒绝所选
            </Button>
            <Button
              variant="secondary"
              data-event-action="freeze"
              disabled={busy || !selectedIds.length}
              onClick={() => {
                onFreezeEvent?.(selectedIds);
                onSubmitAction?.('freeze', { ids: selectedIds });
              }}
            >
              冻结所选版本
            </Button>
            <Button
              variant="ghost"
              data-event-action="coverage"
              onClick={() => {
                onOpenCoverage?.();
                onSubmitAction?.('coverage');
              }}
            >
              覆盖与缺口
            </Button>
          </div>

          <DataTable
            columns={timelineColumns}
            rows={timelineRows}
            ariaLabel="事件时间线列表"
            emptyTitle="暂无已收录事件"
            emptyText="当前范围没有已收录事件；这不表示没有事件发生。可查看来源覆盖或手动更新公开来源。"
          />

          <div className="event-lab-disclosures">
            <details className="rwb-ev-disclosure">
              <summary className="rwb-ev-disclosure-summary">
                <ShellIcon name="chevronDown" className="rwb-ev-disclosure-chevron" />
                <span>合并所选事件（{selectedRecords.length} 项）</span>
              </summary>
              <p className="rwb-muted">
                选择 2 至 30 项当前事件，将保留父事件与合并理由；新事件重新进入待确认状态。
              </p>
              {selectedRecords.length > 0 ? (
                <ul>
                  {selectedRecords.map((rec) => (
                    <li key={rec.id}>
                      {rec.title} · 版本 {rec.revision ?? 1}
                    </li>
                  ))}
                </ul>
              ) : null}
              <form
                data-event-merge=""
                onSubmit={(e) => {
                  e.preventDefault();
                  onMergeEvents?.({ title: mergeTitle, reason: mergeReason });
                }}
              >
                <Field label="合并后的名称" required>
                  {(attrs) => (
                    <input
                      {...attrs}
                      name="title"
                      maxLength={300}
                      required
                      value={mergeTitle}
                      onChange={(e) => setMergeTitle(e.currentTarget.value)}
                    />
                  )}
                </Field>
                <Field label="合并理由" required>
                  {(attrs) => (
                    <textarea
                      {...attrs}
                      name="reason"
                      maxLength={2000}
                      required
                      value={mergeReason}
                      onChange={(e) => setMergeReason(e.currentTarget.value)}
                    />
                  )}
                </Field>
                <Button
                  type="submit"
                  variant="secondary"
                  disabled={busy || selectedRecords.length < 2 || selectedRecords.length > 30}
                >
                  合并当前所选版本
                </Button>
              </form>
            </details>

            <details className="rwb-ev-disclosure">
              <summary className="rwb-ev-disclosure-summary">
                <ShellIcon name="chevronDown" className="rwb-ev-disclosure-chevron" />
                <span>人工录入事件候选</span>
              </summary>
              <p className="rwb-muted">
                人工候选保留录入时间，出处与历史可得性另行核验；录入或确认不等于预测因子准入。
              </p>
              <form
                data-event-create=""
                onSubmit={(e) => {
                  e.preventDefault();
                  onCreateEvent?.({
                    title: createForm.title,
                    category: createForm.category,
                    occurrenceStart: createForm.occurrenceStart,
                    occurrenceEnd: createForm.occurrenceEnd || null,
                    markets: createForm.markets,
                    lifecycle: createForm.lifecycle,
                    description: createForm.description,
                  });
                }}
              >
                <Field label="事件名称" required>
                  {(attrs) => (
                    <input
                      {...attrs}
                      name="title"
                      maxLength={300}
                      required
                      value={createForm.title}
                      onChange={(e) =>
                        setCreateForm((prev) => ({ ...prev, title: e.currentTarget.value }))
                      }
                    />
                  )}
                </Field>
                <Field label="类别">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="category"
                      value={createForm.category}
                      onChange={(e) =>
                        setCreateForm((prev) => ({ ...prev, category: e.currentTarget.value }))
                      }
                    >
                      {Object.entries(EVENT_CATEGORIES).map(([id, label]) => (
                        <option key={id} value={id}>
                          {label}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="开始日期" required>
                  {(attrs) => (
                    <input
                      {...attrs}
                      name="occurrence_start"
                      type="date"
                      min="1990-01-01"
                      required
                      value={createForm.occurrenceStart}
                      onChange={(e) =>
                        setCreateForm((prev) => ({
                          ...prev,
                          occurrenceStart: e.currentTarget.value,
                        }))
                      }
                    />
                  )}
                </Field>
                <Field label="结束日期（未知可留空）">
                  {(attrs) => (
                    <input
                      {...attrs}
                      name="occurrence_end"
                      type="date"
                      min="1990-01-01"
                      value={createForm.occurrenceEnd}
                      onChange={(e) =>
                        setCreateForm((prev) => ({
                          ...prev,
                          occurrenceEnd: e.currentTarget.value,
                        }))
                      }
                    />
                  )}
                </Field>
                <Field label="事件状态">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="lifecycle"
                      value={createForm.lifecycle}
                      onChange={(e) =>
                        setCreateForm((prev) => ({ ...prev, lifecycle: e.currentTarget.value }))
                      }
                    >
                      <option value="announced">已公布日程</option>
                      <option value="occurred">已发生</option>
                      <option value="ongoing">持续中</option>
                      <option value="scenario">风险情景</option>
                    </Select>
                  )}
                </Field>
                <fieldset className="event-lab-market-checks">
                  <legend>相关市场</legend>
                  {Object.entries(MARKETS).map(([code, label]) => (
                    <label key={code}>
                      <input
                        type="checkbox"
                        name="market"
                        value={code}
                        checked={createForm.markets.includes(code)}
                        onChange={(e) => {
                          const checked = e.currentTarget.checked;
                          setCreateForm((prev) => ({
                            ...prev,
                            markets: checked
                              ? [...new Set([...prev.markets, code])]
                              : prev.markets.filter((m) => m !== code),
                          }));
                        }}
                      />
                      <span>{label}</span>
                    </label>
                  ))}
                </fieldset>
                <Field label="说明与公开出处">
                  {(attrs) => (
                    <textarea
                      {...attrs}
                      name="description"
                      maxLength={10000}
                      rows={3}
                      value={createForm.description}
                      onChange={(e) =>
                        setCreateForm((prev) => ({ ...prev, description: e.currentTarget.value }))
                      }
                    />
                  )}
                </Field>
                <Button type="submit" variant="secondary" disabled={busy}>
                  保存待审候选
                </Button>
              </form>
            </details>

            <details className="rwb-ev-disclosure">
              <summary className="rwb-ev-disclosure-summary">
                <ShellIcon name="chevronDown" className="rwb-ev-disclosure-chevron" />
                <span>公开来源与采集计划</span>
              </summary>
              <form
                data-event-source=""
                onSubmit={(e) => {
                  e.preventDefault();
                  onRefreshSource?.({
                    source: sourceRefreshId,
                    year: sourceRefreshYear ? Number(sourceRefreshYear) : undefined,
                  });
                }}
              >
                <Field label="来源">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="source"
                      value={sourceRefreshId}
                      onChange={(e) => setSourceRefreshId(e.currentTarget.value)}
                    >
                      {sources.map((src) => (
                        <option key={src.id} value={src.id}>
                          {src.label || src.name || src.id}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="历史年份（可选）">
                  {(attrs) => (
                    <input
                      {...attrs}
                      name="year"
                      type="number"
                      min={1990}
                      max={2200}
                      value={sourceRefreshYear}
                      onChange={(e) => setSourceRefreshYear(e.currentTarget.value)}
                    />
                  )}
                </Field>
                <Button type="submit" variant="secondary" disabled={busy || !sourceRefreshId}>
                  手动更新／分批回填
                </Button>
              </form>

              <ul>
                {sources.map((src) => (
                  <li key={src.id}>
                    {src.label || src.name || src.id} ·{' '}
                    {src.requiresCredentials
                      ? '凭据未配置，当前不可调用'
                      : src.enabled
                        ? '计划已启用'
                        : '计划未启用'}
                    {src.coverageEnd ? ` · 覆盖至 ${src.coverageEnd}` : ''}
                  </li>
                ))}
              </ul>

              <form
                data-event-schedule=""
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!selectedSchedSource) return;
                  onSaveSchedule?.({
                    source: selectedSchedSource.id,
                    enabled: schedEnabled,
                    intervalHours: Number(schedInterval) || 24,
                  });
                }}
              >
                <Field label="来源">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="source"
                      value={selectedSchedSource?.id || ''}
                      onChange={(e) => onSelectScheduleSource?.(e.currentTarget.value)}
                    >
                      {sources.map((src) => (
                        <option key={src.id} value={src.id}>
                          {src.label || src.name || src.id}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="间隔小时" required>
                  {(attrs) => (
                    <input
                      {...attrs}
                      name="interval_hours"
                      type="number"
                      min={1}
                      max={720}
                      required
                      value={schedInterval}
                      onChange={(e) => setSchedInterval(e.currentTarget.value)}
                    />
                  )}
                </Field>
                <label>
                  <input
                    type="checkbox"
                    name="enabled"
                    checked={schedEnabled}
                    onChange={(e) => setSchedEnabled(e.currentTarget.checked)}
                  />
                  <span>启用所选来源采集</span>
                </label>
                <Button type="submit" variant="secondary" disabled={busy || !selectedSchedSource}>
                  保存计划
                </Button>
              </form>
              <p className="rwb-muted">
                默认关闭；保存不会启动模型。宿主禁用调度或来源未配置时会明确拒绝。采集失败／未知暂停并保留原任务。
              </p>
            </details>
          </div>
        </div>
      ) : null}

      {view === 'studies' ? (
        <div className="event-lab-studies-body">
          <p>
            预先固定窗口：节假日前后1／5／10交易日；月、季、年边界前后1／5日。失败及弃用试验同样留档。
          </p>
          <GlassCard title="新建事件或日历研究" compact>
            <form
              data-event-study=""
              onSubmit={(e) => {
                e.preventDefault();
                const resolvedStudyDraft: EventLabStudyDraft = {
                  ...studyDraft,
                  familyId: studyDraft.familyId || 'event-calendar-v1',
                  title: studyDraft.title || '',
                  indexId: studyDraft.indexId || indices[0]?.value || '',
                  bundleId: studyDraft.bundleId || '',
                  role: studyDraft.role || 'calendar_overlay',
                  family: familyKey,
                  rule: studyDraft.rule || familyRules[0] || '',
                  direction: studyDraft.direction || '1',
                  freezeId: studyDraft.freezeId || '',
                };
                onCreateStudy?.(resolvedStudyDraft);
                onSubmitAction?.('create-study', { ...resolvedStudyDraft });
              }}
            >
              <div className="event-lab-form-grid">
                <Field label="研究批次" required>
                  {(attrs) => (
                    <input
                      {...attrs}
                      name="family_id"
                      maxLength={128}
                      required
                      value={studyDraft.familyId || 'event-calendar-v1'}
                      onChange={(e) => onStudyDraftChange?.({ familyId: e.currentTarget.value })}
                    />
                  )}
                </Field>
                <Field label="研究名称" required>
                  {(attrs) => (
                    <input
                      {...attrs}
                      name="title"
                      maxLength={200}
                      required
                      value={studyDraft.title || ''}
                      onChange={(e) => onStudyDraftChange?.({ title: e.currentTarget.value })}
                    />
                  )}
                </Field>
                <Field label="代表指数">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="index_id"
                      value={studyDraft.indexId || indices[0]?.value || ''}
                      onChange={(e) => onStudyDraftChange?.({ indexId: e.currentTarget.value })}
                    >
                      {indices.map((idxOpt) => (
                        <option key={idxOpt.value} value={idxOpt.value}>
                          {idxOpt.label}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="冻结数据" required>
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="bundle_id"
                      required
                      value={studyDraft.bundleId || ''}
                      onChange={(e) => onStudyDraftChange?.({ bundleId: e.currentTarget.value })}
                    >
                      <option value="">请选择已登记资料</option>
                      {bundles.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.title}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="研究类别">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="role"
                      value={studyDraft.role || 'calendar_overlay'}
                      onChange={(e) => onStudyDraftChange?.({ role: e.currentTarget.value })}
                    >
                      <option value="calendar_overlay">日历效应</option>
                      <option value="event_overlay">重大事件</option>
                      <option value="base_score">六维基础评分</option>
                    </Select>
                  )}
                </Field>
                <Field label="事件家族">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="family"
                      value={familyKey}
                      onChange={(e) =>
                        onStudyDraftChange?.({ family: e.currentTarget.value, rule: '' })
                      }
                    >
                      {Object.entries(FAMILY_LABELS).map(([k, label]) => (
                        <option key={k} value={k}>
                          {label}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="预先固定窗口">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="rule"
                      value={studyDraft.rule || familyRules[0] || ''}
                      onChange={(e) => onStudyDraftChange?.({ rule: e.currentTarget.value })}
                    >
                      {familyRules.map((rule) => (
                        <option key={rule} value={rule}>
                          {formatRuleLabel(rule)}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="研究假设">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="direction"
                      value={studyDraft.direction || '1'}
                      onChange={(e) => onStudyDraftChange?.({ direction: e.currentTarget.value })}
                    >
                      <option value="1">窗口内偏强</option>
                      <option value="-1">窗口内偏弱</option>
                    </Select>
                  )}
                </Field>
                <Field label="已确认的事件版本">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="freeze_id"
                      value={studyDraft.freezeId || ''}
                      onChange={(e) => onStudyDraftChange?.({ freezeId: e.currentTarget.value })}
                    >
                      <option value="">无（仅日历或基础研究）</option>
                      {freezes.map((f) => (
                        <option key={f.id} value={f.id}>
                          {f.label || f.title || f.id}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
              </div>
              <Button type="submit" variant="primary" disabled={busy || !bundles.length}>
                创建研究
              </Button>
            </form>
          </GlassCard>

          <div className="event-lab-disclosures">
            <details className="rwb-ev-disclosure">
              <summary className="rwb-ev-disclosure-summary">
                <ShellIcon name="chevronDown" className="rwb-ev-disclosure-chevron" />
                <span>登记已有行情与日历</span>
              </summary>
              <form
                data-event-import=""
                onSubmit={(e) => {
                  e.preventDefault();
                  onImportStudySource?.('prices', { choice: importPriceChoice });
                }}
              >
                <Field label="指数日线" required>
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="choice"
                      required
                      value={importPriceChoice}
                      onChange={(e) => setImportPriceChoice(e.currentTarget.value)}
                    >
                      <option value="">选择已有指数资料</option>
                      {sourceChoices
                        .filter((c) => c.kind === 'prices')
                        .map((c) => {
                          const key = `${c.sessionId}/${c.datasetId}`;
                          return (
                            <option key={key} value={key}>
                              {c.title}
                            </option>
                          );
                        })}
                    </Select>
                  )}
                </Field>
                <Button type="submit" variant="secondary" disabled={busy}>
                  核验并登记日线
                </Button>
              </form>

              <form
                data-event-calendar=""
                onSubmit={(e) => {
                  e.preventDefault();
                  onImportStudySource?.('calendar', {
                    bundle_id: calBundleId,
                    calendar_choice: calChoice,
                    freeze_id: calFreezeId,
                  });
                }}
              >
                <Field label="研究指数资料" required>
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="bundle_id"
                      required
                      value={calBundleId}
                      onChange={(e) => setCalBundleId(e.currentTarget.value)}
                    >
                      <option value="">选择已登记日线</option>
                      {bundles.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.title}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="交易日历" required>
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="calendar_choice"
                      required
                      value={calChoice}
                      onChange={(e) => setCalChoice(e.currentTarget.value)}
                    >
                      <option value="">选择已有交易日历</option>
                      {sourceChoices
                        .filter((c) => c.kind === 'calendar')
                        .map((c) => {
                          const key = `${c.sessionId}/${c.datasetId}`;
                          return (
                            <option key={key} value={key}>
                              {c.title}
                            </option>
                          );
                        })}
                    </Select>
                  )}
                </Field>
                <Field label="已确认节假日定义">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="freeze_id"
                      value={calFreezeId}
                      onChange={(e) => setCalFreezeId(e.currentTarget.value)}
                    >
                      <option value="">不关联</option>
                      {freezes.map((f) => (
                        <option key={f.id} value={f.id}>
                          {f.title}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Button type="submit" variant="secondary" disabled={busy}>
                  关联日历
                </Button>
              </form>
              <p className="rwb-muted">
                日线、日历和交易代理分别核验。观测日期或标准交易时段假设不提供历史可得性证明。
              </p>
            </details>

            <details className="rwb-ev-disclosure">
              <summary className="rwb-ev-disclosure-summary">
                <ShellIcon name="chevronDown" className="rwb-ev-disclosure-chevron" />
                <span>登记原生证据与交易代理</span>
              </summary>
              <form
                data-event-native=""
                onSubmit={(e) => {
                  e.preventDefault();
                  onImportStudySource?.('native', {
                    native_choice: nativeChoice,
                    index_id: nativeIndexId,
                    proxy_ref: nativeProxyRef,
                  });
                }}
              >
                <Field label="已取得的原生资料" required>
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="native_choice"
                      required
                      value={nativeChoice}
                      onChange={(e) => setNativeChoice(e.currentTarget.value)}
                    >
                      <option value="">选择具有原生合同的资料</option>
                      {sourceChoices
                        .filter((c) => c.kind === 'native')
                        .map((c) => {
                          const key = `${c.sessionId}/${c.datasetId}`;
                          return (
                            <option key={key} value={key}>
                              {c.title}
                            </option>
                          );
                        })}
                    </Select>
                  )}
                </Field>
                <Field label="研究指数">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="index_id"
                      value={nativeIndexId}
                      onChange={(e) => setNativeIndexId(e.currentTarget.value)}
                    >
                      {indices.map((idxOpt) => (
                        <option key={idxOpt.value} value={idxOpt.value}>
                          {idxOpt.label}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="关联交易代理">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="proxy_ref"
                      value={nativeProxyRef}
                      onChange={(e) => setNativeProxyRef(e.currentTarget.value)}
                    >
                      <option value="">不关联</option>
                      {(choices.proxies || []).map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.title}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Button type="submit" variant="secondary" disabled={busy}>
                  核验原生资料
                </Button>
              </form>
            </details>

            <details className="rwb-ev-disclosure">
              <summary className="rwb-ev-disclosure-summary">
                <ShellIcon name="chevronDown" className="rwb-ev-disclosure-chevron" />
                <span>组合研究输入</span>
              </summary>
              <form
                data-event-links=""
                onSubmit={(e) => {
                  e.preventDefault();
                  onImportStudySource?.('link', linksState);
                }}
              >
                <Field label="指数日线" required>
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="bundle_id"
                      required
                      value={linksState.bundle_id}
                      onChange={(e) =>
                        setLinksState((p) => ({ ...p, bundle_id: e.currentTarget.value }))
                      }
                    >
                      <option value="">选择指数资料</option>
                      {bundles.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.title}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="指数日历">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="index_calendar_ref"
                      value={linksState.index_calendar_ref}
                      onChange={(e) =>
                        setLinksState((p) => ({
                          ...p,
                          index_calendar_ref: e.currentTarget.value,
                        }))
                      }
                    >
                      <option value="">不关联</option>
                      {(choices.calendars || []).map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.title}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="交易代理事实">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="proxy_ref"
                      value={linksState.proxy_ref}
                      onChange={(e) =>
                        setLinksState((p) => ({ ...p, proxy_ref: e.currentTarget.value }))
                      }
                    >
                      <option value="">不关联</option>
                      {(choices.proxies || []).map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.title}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="六维输入">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      name="factor_inputs_ref"
                      value={linksState.factor_inputs_ref}
                      onChange={(e) =>
                        setLinksState((p) => ({
                          ...p,
                          factor_inputs_ref: e.currentTarget.value,
                        }))
                      }
                    >
                      <option value="">不关联</option>
                      {(choices.inputs || []).map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.title}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Button type="submit" variant="secondary" disabled={busy}>
                  保存新输入版本
                </Button>
              </form>
            </details>
          </div>

          <p className="rwb-muted">
            没有冻结资料时，请先从已有研究会话的数据集中登记来源。缺失日历、交易代理或历史时点证据会明确阻止正式准入。
          </p>

          {rows.length > 0 ? (
            <ul className="event-lab-study-list">
              {rows.map((record) => (
                <li key={record.id} data-event-study-run={record.id}>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="event-lab-study-title-btn"
                    data-study-detail={record.id}
                    onClick={() => onViewStudyDetail?.(record.id)}
                  >
                    {record.specTitle || record.title}
                  </Button>
                  <div className="event-lab-row-actions">
                    <Button
                      variant="ghost"
                      size="sm"
                      data-study-analyze={record.id}
                      disabled={busy}
                      onClick={() => onAnalyzeStudy?.(record.id)}
                    >
                      计算描述统计
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      data-study-preflight={record.id}
                      onClick={() => onPreflightStudy?.(record.id)}
                    >
                      检查资格
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      data-study-history={record.id}
                      onClick={() => onViewStudyHistory?.(record.id)}
                    >
                      已保存结果
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <StateView variant="empty" title="尚未创建事件研究">
              <p>选择冻结资料并填写假设窗口后可创建研究批次。</p>
            </StateView>
          )}

          <details className="rwb-ev-disclosure">
            <summary className="rwb-ev-disclosure-summary">
              <ShellIcon name="chevronDown" className="rwb-ev-disclosure-chevron" />
              <span>封存与独立验证</span>
            </summary>
            <p className="rwb-muted">
              先固定窗口、方向和完整试验家族。打开测试集后，修改规则不能重复使用同一区间作为未见数据。
            </p>
            <form
              data-event-seal=""
              onSubmit={(e) => {
                e.preventDefault();
                onSealStudies?.(studySelection);
              }}
            >
              <fieldset>
                <legend>本次一起封存的研究</legend>
                {rows.map((rec) => (
                  <label key={rec.id}>
                    <input
                      type="checkbox"
                      name="study_id"
                      value={rec.id}
                      checked={studySelection.includes(rec.id)}
                      onChange={(e) =>
                        onToggleStudySelection?.(rec.id, e.currentTarget.checked)
                      }
                    />
                    <span>{rec.specTitle || rec.title}</span>
                  </label>
                ))}
              </fieldset>
              <Button type="submit" variant="secondary" disabled={busy}>
                封存所选研究
              </Button>
            </form>

            <form
              data-event-evaluate=""
              onSubmit={(e) => {
                e.preventDefault();
                if (!evalBatchId || !evalAck) return;
                onEvaluateBatch?.(evalBatchId, evalAck);
              }}
            >
              <Field label="已封存家族" required>
                {(attrs) => (
                  <Select
                    {...attrs}
                    name="batch_id"
                    required
                    value={evalBatchId}
                    onChange={(e) => setEvalBatchId(e.currentTarget.value)}
                  >
                    <option value="">选择已封存批次</option>
                    {validationBatches.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.title}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <label>
                <input
                  type="checkbox"
                  name="acknowledge"
                  required
                  checked={evalAck}
                  onChange={(e) => setEvalAck(e.currentTarget.checked)}
                />
                <span>确认本次打开测试集，接受样本不足或验证失败的结果</span>
              </label>
              <Button type="submit" variant="primary" disabled={busy || !evalBatchId || !evalAck}>
                执行独立验证
              </Button>
            </form>
          </details>
        </div>
      ) : null}

      {view === 'scores' ? (
        <div className="event-lab-scores-body">
          <GlassCard title="计算六维研究分" compact>
            <form
              data-event-score=""
              onSubmit={(e) => {
                e.preventDefault();
                onRunStudy?.({
                  inputsId: scoreInputsId,
                  validationId: scoreValidationId || undefined,
                  overlayIds: scoreOverlayIds,
                });
                onSubmitAction?.('run-score', {
                  inputsId: scoreInputsId,
                  validationId: scoreValidationId,
                  overlayIds: scoreOverlayIds,
                });
              }}
            >
              <Field label="六维研究输入" required>
                {(attrs) => (
                  <Select
                    {...attrs}
                    name="inputs_id"
                    required
                    value={scoreInputsId}
                    onChange={(e) => setScoreInputsId(e.currentTarget.value)}
                  >
                    <option value="">选择六维资料</option>
                    {(choices.inputs || []).map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.title}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <Field label="基础评分验证">
                {(attrs) => (
                  <Select
                    {...attrs}
                    name="validation_id"
                    value={scoreValidationId}
                    onChange={(e) => setScoreValidationId(e.currentTarget.value)}
                  >
                    <option value="">不关联</option>
                    {baseValidations.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.label || item.title}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              {!baseValidations.length ? (
                <p className="rwb-muted">尚无通过验证的基础评分证书。</p>
              ) : null}
              <fieldset>
                <legend>事件／日历修正验证</legend>
                {overlayValidations.map((item) => (
                  <label key={item.id}>
                    <input
                      type="checkbox"
                      name="overlay_id"
                      value={item.id}
                      checked={scoreOverlayIds.includes(item.id)}
                      onChange={(e) => {
                        const checked = e.currentTarget.checked;
                        setScoreOverlayIds((prev) =>
                          checked
                            ? [...new Set([...prev, item.id])]
                            : prev.filter((id) => id !== item.id),
                        );
                      }}
                    />
                    <span>{item.label || item.title}</span>
                  </label>
                ))}
                {!overlayValidations.length ? (
                  <p className="rwb-muted">尚无通过验证的事件／日历修正证书。</p>
                ) : null}
              </fieldset>
              <Button type="submit" variant="primary" disabled={busy}>
                计算研究分
              </Button>
            </form>
          </GlassCard>

          <p>
            未通过验证的研究及拒绝原因请到<a href="#/simulation/events">事件与日历研究</a>查看。列表筛选仅帮助选择，当前时点、冻结版本和来源资格仍由服务端重新核验。
          </p>
          <p className="rwb-muted">
            趋势、广度、情绪、资金、估值、风险六维等权；首版预测期为 20 交易日。事件修正合计限 ±5 分。任一维证据不足时总分保持“待验证”，不填中性分、不重配权重；分数不用于三地直接排名。
          </p>

          {rows.length > 0 ? (
            <ul className="event-lab-score-list">
              {rows.map((record) => {
                const status = record.scoreStatus || record.status || '待验证';
                const scoreText =
                  record.researchScore === null || record.researchScore === undefined
                    ? '待验证'
                    : String(record.researchScore);
                return (
                  <li key={record.id} data-event-study-run={record.id}>
                    <span className="event-lab-score-title">
                      {record.indexId || record.title} · {STATUS_LABELS[status] || status} · 历史研究分{' '}
                      {scoreText}
                    </span>
                    <div className="event-lab-row-actions">
                      <Button
                        variant="ghost"
                        size="sm"
                        data-score-detail={record.id}
                        onClick={() => onViewScoreDetail?.(record.id)}
                      >
                        查看证据
                      </Button>
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : (
            <StateView variant="empty" title="尚无获准综合评分">
              <p>目前没有获准的综合评分。可用性以每个指数的冻结版本和验证结果为准。</p>
            </StateView>
          )}
        </div>
      ) : null}

      {hasMore ? (
        <div className="event-lab-more">
          <Button
            variant="secondary"
            data-event-action="more"
            disabled={loading}
            onClick={() => onLoadMore?.()}
          >
            加载更多
          </Button>
        </div>
      ) : null}

      {detail ? (
        <EventDetailPanel
          detail={detail}
          busy={busy}
          onClose={onCloseDetail}
          onViewLatest={onViewLatestEvent}
          onViewVersions={onViewEventVersions}
          onViewVersion={onViewEventVersion}
          onOpenEventDetail={onOpenEventDetail}
          onViewStudyRun={onViewStudyRun}
          onContinueSource={onContinueSource}
          onReviseEvent={onReviseEvent}
          onSplitEvent={onSplitEvent}
        />
      ) : null}
    </section>
  );
}
