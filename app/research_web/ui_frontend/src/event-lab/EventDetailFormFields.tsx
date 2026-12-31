import React from 'react';
import { Button, Field, Select } from '../components';
import { EVENT_CATEGORIES, EVENT_LIFECYCLES, EVENT_PRECISIONS, MARKETS } from './constants';
import type { EventDetailFormsState } from './useEventDetailForms';

export function EventReviseFormFields({
  forms,
  busy,
}: {
  forms: EventDetailFormsState;
  busy: boolean;
}) {
  return (
    <>
      <div className="event-lab-form-grid">
        <Field label="事件名称" required>
          {(attrs) => (
            <input
              {...attrs}
              name="title"
              maxLength={300}
              required
              value={forms.revTitle}
              onChange={(e) => forms.setRevTitle(e.currentTarget.value)}
            />
          )}
        </Field>
        <Field label="类别">
          {(attrs) => (
            <Select
              {...attrs}
              name="category"
              value={forms.revCategory}
              onChange={(e) => forms.setRevCategory(e.currentTarget.value)}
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
              value={forms.revPrecision}
              onChange={(e) => forms.setRevPrecision(e.currentTarget.value)}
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
              value={forms.revStart}
              onChange={(e) => forms.setRevStart(e.currentTarget.value)}
            />
          )}
        </Field>
        <Field label="结束时间（未知可留空）">
          {(attrs) => (
            <input
              {...attrs}
              name="occurrence_end"
              maxLength={40}
              value={forms.revEnd}
              onChange={(e) => forms.setRevEnd(e.currentTarget.value)}
            />
          )}
        </Field>
        <Field label="事件状态">
          {(attrs) => (
            <Select
              {...attrs}
              name="lifecycle"
              value={forms.revLifecycle}
              onChange={(e) => forms.setRevLifecycle(e.currentTarget.value)}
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
              checked={forms.revMarkets.includes(id)}
              onChange={(e) => forms.toggleRevMarket(id, e.currentTarget.checked)}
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
            value={forms.revDescription}
            onChange={(e) => forms.setRevDescription(e.currentTarget.value)}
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
            value={forms.revReason}
            onChange={(e) => forms.setRevReason(e.currentTarget.value)}
          />
        )}
      </Field>
      <Button type="submit" variant="secondary" disabled={busy || !forms.revMarkets.length}>
        保存新待审版本
      </Button>
    </>
  );
}

export function EventSplitFormFields({
  forms,
  busy,
}: {
  forms: EventDetailFormsState;
  busy: boolean;
}) {
  return (
    <>
      <fieldset>
        <legend>子事件 1</legend>
        <Field label="名称" required>
          {(attrs) => (
            <input
              {...attrs}
              name="child_0_title"
              maxLength={300}
              required
              value={forms.splitTitle0}
              onChange={(e) => forms.setSplitTitle0(e.currentTarget.value)}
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
              value={forms.splitStart0}
              onChange={(e) => forms.setSplitStart0(e.currentTarget.value)}
            />
          )}
        </Field>
        <Field label="结束时间（未知可留空）">
          {(attrs) => (
            <input
              {...attrs}
              name="child_0_occurrence_end"
              maxLength={40}
              value={forms.splitEnd0}
              onChange={(e) => forms.setSplitEnd0(e.currentTarget.value)}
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
              value={forms.splitTitle1}
              onChange={(e) => forms.setSplitTitle1(e.currentTarget.value)}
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
              value={forms.splitStart1}
              onChange={(e) => forms.setSplitStart1(e.currentTarget.value)}
            />
          )}
        </Field>
        <Field label="结束时间（未知可留空）">
          {(attrs) => (
            <input
              {...attrs}
              name="child_1_occurrence_end"
              maxLength={40}
              value={forms.splitEnd1}
              onChange={(e) => forms.setSplitEnd1(e.currentTarget.value)}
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
            value={forms.splitReason}
            onChange={(e) => forms.setSplitReason(e.currentTarget.value)}
          />
        )}
      </Field>
      <Button type="submit" variant="secondary" disabled={busy}>
        拆分当前版本
      </Button>
    </>
  );
}
