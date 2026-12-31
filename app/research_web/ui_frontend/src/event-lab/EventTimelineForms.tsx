import React from 'react';
import { Button, Field, Select } from '../components';
import type { EventLabSectionProps, EventLabSourceItem } from '../workspace-types';
import { EVENT_CATEGORIES, MARKETS } from './constants';
import type { EventCreateFormState } from './useEventLabState';

export function EventTimelineActionBar({
  busy,
  selectedIds,
  onConfirmEvent,
  onRejectEvent,
  onFreezeEvent,
  onOpenCoverage,
  onSubmitAction,
}: {
  busy: boolean;
  selectedIds: string[];
  onConfirmEvent?: EventLabSectionProps['onConfirmEvent'];
  onRejectEvent?: EventLabSectionProps['onRejectEvent'];
  onFreezeEvent?: EventLabSectionProps['onFreezeEvent'];
  onOpenCoverage?: EventLabSectionProps['onOpenCoverage'];
  onSubmitAction?: EventLabSectionProps['onSubmitAction'];
}) {
  return (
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
  );
}

export function EventMergeFormFields({
  mergeTitle,
  setMergeTitle,
  mergeReason,
  setMergeReason,
  busy,
  selectedCount,
}: {
  mergeTitle: string;
  setMergeTitle: (val: string) => void;
  mergeReason: string;
  setMergeReason: (val: string) => void;
  busy: boolean;
  selectedCount: number;
}) {
  return (
    <>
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
        disabled={busy || selectedCount < 2 || selectedCount > 30}
      >
        合并当前所选版本
      </Button>
    </>
  );
}

export function EventCreateFormFields({
  createForm,
  setCreateForm,
  toggleCreateMarket,
  busy,
}: {
  createForm: EventCreateFormState;
  setCreateForm: React.Dispatch<React.SetStateAction<EventCreateFormState>>;
  toggleCreateMarket: (code: string, checked: boolean) => void;
  busy: boolean;
}) {
  return (
    <>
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
              onChange={(e) => toggleCreateMarket(code, e.currentTarget.checked)}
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
    </>
  );
}

export function EventSourceFormFields({
  sources,
  sourceRefreshId,
  setSourceRefreshId,
  sourceRefreshYear,
  setSourceRefreshYear,
  busy,
}: {
  sources: EventLabSourceItem[];
  sourceRefreshId: string;
  setSourceRefreshId: (val: string) => void;
  sourceRefreshYear: string;
  setSourceRefreshYear: (val: string) => void;
  busy: boolean;
}) {
  return (
    <>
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
    </>
  );
}

export function EventSourcesStatusList({ sources }: { sources: EventLabSourceItem[] }) {
  return (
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
  );
}

export function EventScheduleFormFields({
  sources,
  selectedSchedSource,
  schedInterval,
  setSchedInterval,
  schedEnabled,
  setSchedEnabled,
  busy,
  onSelectScheduleSource,
}: {
  sources: EventLabSourceItem[];
  selectedSchedSource?: EventLabSourceItem;
  schedInterval: string;
  setSchedInterval: (val: string) => void;
  schedEnabled: boolean;
  setSchedEnabled: (val: boolean) => void;
  busy: boolean;
  onSelectScheduleSource?: (sourceId: string) => void;
}) {
  return (
    <>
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
    </>
  );
}
