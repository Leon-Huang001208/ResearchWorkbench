import React from 'react';
import {
  Badge,
  Button,
  Field,
  GlassCard,
  Select,
  StateView,
  StatusBanner,
} from './components';
import { ShellIcon } from './icons';
import './styles/phase3-simulation.css';
import { DataTable, sanitizeHref, type DataTableColumn, type DataTableRow } from './workspace-utils';
import type {
  EventLabDetailModel,
  EventLabRecord,
  EventLabSectionProps,
  EventLabStudyDraft,
} from './workspace-types';
import {
  DEFAULT_VIEWS,
  MARKETS,
  STATUS_LABELS,
  admissionTone,
  toTone,
} from './event-lab/constants';
import { useEventDetailForms } from './event-lab/useEventDetailForms';
import { useEventLabState } from './event-lab/useEventLabState';
import { EventDetailMetaHeader, EventDetailResultsBody } from './event-lab/EventDetailContent';
import { EventReviseFormFields, EventSplitFormFields } from './event-lab/EventDetailFormFields';
import {
  EventCreateFormFields,
  EventMergeFormFields,
  EventScheduleFormFields,
  EventSourceFormFields,
  EventSourcesStatusList,
  EventTimelineActionBar,
} from './event-lab/EventTimelineForms';
import {
  EventCalendarLinkFields,
  EventEvaluateFields,
  EventImportPriceFields,
  EventNativeSourceFields,
  EventSealFields,
  EventStudyCreateFields,
  EventStudyLinksFields,
  EventStudyRowContent,
} from './event-lab/EventStudyForms';
import { EventScoreFormFields, EventScoreRowContent } from './event-lab/EventScoreForms';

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
  const forms = useEventDetailForms(detail);
  const currentRevision = detail.revision ?? event?.revision ?? 1;

  return (
    <GlassCard
      title={detail.title || '研究证据与结果'}
      className="market-panel event-lab-detail"
      elevated
      actions={
        <Button variant="ghost" size="sm" data-event-action="close" onClick={onClose}>
          关闭详情
        </Button>
      }
    >
      <div className="event-lab-detail-stack">
        <EventDetailMetaHeader
          detail={detail}
          onViewVersions={onViewVersions}
          onViewLatest={onViewLatest}
        />

        {isEventEdit && event && !event.supersededBy ? (
          <div className="event-lab-edit-disclosures">
            <details className="rwb-ev-disclosure">
              <summary className="rwb-ev-disclosure-summary">
                <ShellIcon name="chevronDown" className="rwb-ev-disclosure-chevron" />
                <span>修订事件事实或日程</span>
              </summary>
              <p className="rwb-muted">
                保存基于版本 {currentRevision}；并发变更会拒绝提交，需重新读取并核对。修订后重新待确认，不补造历史可得性。
              </p>
              <form
                data-event-revise=""
                data-event-id={detail.id}
                data-event-revision={String(currentRevision)}
                onSubmit={(e) => {
                  e.preventDefault();
                  const payload = forms.buildRevisePayload();
                  if (payload) onReviseEvent?.(payload);
                }}
              >
                <EventReviseFormFields forms={forms} busy={busy} />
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
                data-event-revision={String(currentRevision)}
                onSubmit={(e) => {
                  e.preventDefault();
                  const payload = forms.buildSplitPayload();
                  if (payload) onSplitEvent?.(payload);
                }}
              >
                <EventSplitFormFields forms={forms} busy={busy} />
              </form>
            </details>
          </div>
        ) : null}

        <EventDetailResultsBody
          detail={detail}
          onViewLatest={onViewLatest}
          onViewVersion={onViewVersion}
          onOpenEventDetail={onOpenEventDetail}
          onViewStudyRun={onViewStudyRun}
          onContinueSource={onContinueSource}
        />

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

const TIMELINE_COLUMNS: DataTableColumn[] = [
  { key: 'select', label: '选择' },
  { key: 'title', label: '事件' },
  { key: 'occurs', label: '发生／计划时间' },
  { key: 'markets', label: '市场' },
  { key: 'status', label: '状态' },
  { key: 'admission', label: '研究准入' },
];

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

  const state = useEventLabState({
    filters,
    sources,
    scheduleSource,
    scheduleDraft,
    indices,
    onFilterChange,
    onApplyFilters,
  });

  const activeViewMeta = views.find((v) => v.id === view) || views[0];
  const headingTitle = title || activeViewMeta?.label || '事件时间线';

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
  const selectedSchedSource = sources.find((s) => s.id === scheduleSource) || sources[0];
  const validatedChoices = (choices.validations || []).filter(
    (v) =>
      v.status === 'VALIDATED' &&
      ['base_score', 'event_overlay', 'calendar_overlay'].includes(v.role || ''),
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
                <a key={item.id} href={safeHref} aria-current={isCurrent ? 'page' : undefined}>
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

      {message ? <StatusBanner tone="info">{message}</StatusBanner> : null}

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
                onApplyFilters?.(state.filterDraft);
                onSubmitAction?.('filter', { ...state.filterDraft });
              }}
            >
              <Field label="时间范围">
                {(attrs) => (
                  <Select
                    {...attrs}
                    name="period"
                    data-event-filter="period"
                    value={state.filterDraft.period || 'future'}
                    onChange={(e) => state.updateFilterField('period', e.currentTarget.value)}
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
                    value={state.filterDraft.market || ''}
                    onChange={(e) => state.updateFilterField('market', e.currentTarget.value)}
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
                    value={state.filterDraft.category || ''}
                    onChange={(e) => state.updateFilterField('category', e.currentTarget.value)}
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
                    value={state.filterDraft.start || ''}
                    onChange={(e) => state.updateFilterField('start', e.currentTarget.value)}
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
                    value={state.filterDraft.end || ''}
                    onChange={(e) => state.updateFilterField('end', e.currentTarget.value)}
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
                      value={state.filterDraft.q || ''}
                      onChange={(e) => state.updateFilterField('q', e.currentTarget.value)}
                    />
                    {state.filterDraft.q ? (
                      <button
                        type="button"
                        className="rwb-search-clear"
                        aria-label="清空事件搜索"
                        data-event-search-clear=""
                        onClick={() => state.updateFilterField('q', '')}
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
                {state.hasActiveTimelineFilters ? (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    data-event-filter-clear=""
                    disabled={loading}
                    onClick={state.clearTimelineFilters}
                  >
                    清空筛选
                  </Button>
                ) : null}
              </div>
            </form>
          </GlassCard>

          <EventTimelineActionBar
            busy={busy}
            selectedIds={selectedIds}
            onConfirmEvent={onConfirmEvent}
            onRejectEvent={onRejectEvent}
            onFreezeEvent={onFreezeEvent}
            onOpenCoverage={onOpenCoverage}
            onSubmitAction={onSubmitAction}
          />

          <DataTable
            columns={TIMELINE_COLUMNS}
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
                  onMergeEvents?.({ title: state.mergeTitle, reason: state.mergeReason });
                }}
              >
                <EventMergeFormFields
                  mergeTitle={state.mergeTitle}
                  setMergeTitle={state.setMergeTitle}
                  mergeReason={state.mergeReason}
                  setMergeReason={state.setMergeReason}
                  busy={busy}
                  selectedCount={selectedRecords.length}
                />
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
                    title: state.createForm.title,
                    category: state.createForm.category,
                    occurrenceStart: state.createForm.occurrenceStart,
                    occurrenceEnd: state.createForm.occurrenceEnd || null,
                    markets: state.createForm.markets,
                    lifecycle: state.createForm.lifecycle,
                    description: state.createForm.description,
                  });
                }}
              >
                <EventCreateFormFields
                  createForm={state.createForm}
                  setCreateForm={state.setCreateForm}
                  toggleCreateMarket={state.toggleCreateMarket}
                  busy={busy}
                />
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
                    source: state.sourceRefreshId,
                    year: state.sourceRefreshYear ? Number(state.sourceRefreshYear) : undefined,
                  });
                }}
              >
                <EventSourceFormFields
                  sources={sources}
                  sourceRefreshId={state.sourceRefreshId}
                  setSourceRefreshId={state.setSourceRefreshId}
                  sourceRefreshYear={state.sourceRefreshYear}
                  setSourceRefreshYear={state.setSourceRefreshYear}
                  busy={busy}
                />
              </form>

              <EventSourcesStatusList sources={sources} />

              <form
                data-event-schedule=""
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!selectedSchedSource) return;
                  onSaveSchedule?.({
                    source: selectedSchedSource.id,
                    enabled: state.schedEnabled,
                    intervalHours: Number(state.schedInterval) || 24,
                  });
                }}
              >
                <EventScheduleFormFields
                  sources={sources}
                  selectedSchedSource={selectedSchedSource}
                  schedInterval={state.schedInterval}
                  setSchedInterval={state.setSchedInterval}
                  schedEnabled={state.schedEnabled}
                  setSchedEnabled={state.setSchedEnabled}
                  busy={busy}
                  onSelectScheduleSource={onSelectScheduleSource}
                />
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
              <EventStudyCreateFields
                studyDraft={studyDraft}
                indices={indices}
                bundles={bundles}
                freezes={freezes}
                familyKey={familyKey}
                familyRules={familyRules}
                busy={busy}
                onStudyDraftChange={onStudyDraftChange}
              />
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
                  onImportStudySource?.('prices', { choice: state.importPriceChoice });
                }}
              >
                <EventImportPriceFields
                  importPriceChoice={state.importPriceChoice}
                  setImportPriceChoice={state.setImportPriceChoice}
                  sourceChoices={sourceChoices}
                  busy={busy}
                />
              </form>

              <form
                data-event-calendar=""
                onSubmit={(e) => {
                  e.preventDefault();
                  onImportStudySource?.('calendar', {
                    bundle_id: state.calBundleId,
                    calendar_choice: state.calChoice,
                    freeze_id: state.calFreezeId,
                  });
                }}
              >
                <EventCalendarLinkFields
                  calBundleId={state.calBundleId}
                  setCalBundleId={state.setCalBundleId}
                  calChoice={state.calChoice}
                  setCalChoice={state.setCalChoice}
                  calFreezeId={state.calFreezeId}
                  setCalFreezeId={state.setCalFreezeId}
                  bundles={bundles}
                  sourceChoices={sourceChoices}
                  freezes={freezes}
                  busy={busy}
                />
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
                    native_choice: state.nativeChoice,
                    index_id: state.nativeIndexId,
                    proxy_ref: state.nativeProxyRef,
                  });
                }}
              >
                <EventNativeSourceFields
                  nativeChoice={state.nativeChoice}
                  setNativeChoice={state.setNativeChoice}
                  nativeIndexId={state.nativeIndexId}
                  setNativeIndexId={state.setNativeIndexId}
                  nativeProxyRef={state.nativeProxyRef}
                  setNativeProxyRef={state.setNativeProxyRef}
                  sourceChoices={sourceChoices}
                  indices={indices}
                  proxies={choices.proxies || []}
                  busy={busy}
                />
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
                  onImportStudySource?.('link', state.linksState);
                }}
              >
                <EventStudyLinksFields
                  linksState={state.linksState}
                  setLinksState={state.setLinksState}
                  bundles={bundles}
                  calendars={choices.calendars || []}
                  proxies={choices.proxies || []}
                  inputs={choices.inputs || []}
                  busy={busy}
                />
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
                  <EventStudyRowContent
                    record={record}
                    busy={busy}
                    onViewStudyDetail={onViewStudyDetail}
                    onAnalyzeStudy={onAnalyzeStudy}
                    onPreflightStudy={onPreflightStudy}
                    onViewStudyHistory={onViewStudyHistory}
                  />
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
              <EventSealFields
                rows={rows}
                studySelection={studySelection}
                busy={busy}
                onToggleStudySelection={onToggleStudySelection}
              />
            </form>

            <form
              data-event-evaluate=""
              onSubmit={(e) => {
                e.preventDefault();
                if (!state.evalBatchId || !state.evalAck) return;
                onEvaluateBatch?.(state.evalBatchId, state.evalAck);
              }}
            >
              <EventEvaluateFields
                evalBatchId={state.evalBatchId}
                setEvalBatchId={state.setEvalBatchId}
                evalAck={state.evalAck}
                setEvalAck={state.setEvalAck}
                validationBatches={validationBatches}
                busy={busy}
              />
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
                  inputsId: state.scoreInputsId,
                  validationId: state.scoreValidationId || undefined,
                  overlayIds: state.scoreOverlayIds,
                });
                onSubmitAction?.('run-score', {
                  inputsId: state.scoreInputsId,
                  validationId: state.scoreValidationId,
                  overlayIds: state.scoreOverlayIds,
                });
              }}
            >
              <EventScoreFormFields
                scoreInputsId={state.scoreInputsId}
                setScoreInputsId={state.setScoreInputsId}
                scoreValidationId={state.scoreValidationId}
                setScoreValidationId={state.setScoreValidationId}
                scoreOverlayIds={state.scoreOverlayIds}
                toggleScoreOverlay={state.toggleScoreOverlay}
                inputs={choices.inputs || []}
                baseValidations={baseValidations}
                overlayValidations={overlayValidations}
                busy={busy}
              />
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
              {rows.map((record) => (
                <li key={record.id} data-event-study-run={record.id}>
                  <EventScoreRowContent
                    record={record}
                    onViewScoreDetail={onViewScoreDetail}
                  />
                </li>
              ))}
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
