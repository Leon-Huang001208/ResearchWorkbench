import React from 'react';
import { Button, Field, Select } from '../components';
import type { EventLabRecord, EventLabReferenceItem } from '../workspace-types';
import { STATUS_LABELS } from './constants';

export function EventScoreFormFields({
  scoreInputsId,
  setScoreInputsId,
  scoreValidationId,
  setScoreValidationId,
  scoreOverlayIds,
  toggleScoreOverlay,
  inputs,
  baseValidations,
  overlayValidations,
  busy,
}: {
  scoreInputsId: string;
  setScoreInputsId: (val: string) => void;
  scoreValidationId: string;
  setScoreValidationId: (val: string) => void;
  scoreOverlayIds: string[];
  toggleScoreOverlay: (id: string, checked: boolean) => void;
  inputs: EventLabReferenceItem[];
  baseValidations: EventLabReferenceItem[];
  overlayValidations: EventLabReferenceItem[];
  busy: boolean;
}) {
  return (
    <>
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
            {inputs.map((item) => (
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
              onChange={(e) => toggleScoreOverlay(item.id, e.currentTarget.checked)}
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
    </>
  );
}

export function EventScoreRowContent({
  record,
  onViewScoreDetail,
}: {
  record: EventLabRecord;
  onViewScoreDetail?: (runId: string) => void;
}) {
  const status = record.scoreStatus || record.status || '待验证';
  const scoreText =
    record.researchScore === null || record.researchScore === undefined
      ? '待验证'
      : String(record.researchScore);

  return (
    <>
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
    </>
  );
}
