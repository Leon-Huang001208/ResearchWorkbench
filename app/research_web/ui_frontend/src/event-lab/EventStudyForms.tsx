import React from 'react';
import { Button, Field, Select } from '../components';
import type {
  EventLabRecord,
  EventLabReferenceItem,
  EventLabSectionProps,
  EventLabSourceChoice,
  EventLabStudyDraft,
} from '../workspace-types';
import { FAMILY_LABELS, formatRuleLabel } from './constants';
import type { EventLinksFormState } from './useEventLabState';

export function EventStudyCreateFields({
  studyDraft,
  indices,
  bundles,
  freezes,
  familyKey,
  familyRules,
  busy,
  onStudyDraftChange,
}: {
  studyDraft: EventLabStudyDraft;
  indices: NonNullable<EventLabSectionProps['indices']>;
  bundles: EventLabReferenceItem[];
  freezes: EventLabReferenceItem[];
  familyKey: string;
  familyRules: string[];
  busy: boolean;
  onStudyDraftChange?: EventLabSectionProps['onStudyDraftChange'];
}) {
  return (
    <>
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
    </>
  );
}

export function EventImportPriceFields({
  importPriceChoice,
  setImportPriceChoice,
  sourceChoices,
  busy,
}: {
  importPriceChoice: string;
  setImportPriceChoice: (val: string) => void;
  sourceChoices: EventLabSourceChoice[];
  busy: boolean;
}) {
  return (
    <>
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
    </>
  );
}

export function EventCalendarLinkFields({
  calBundleId,
  setCalBundleId,
  calChoice,
  setCalChoice,
  calFreezeId,
  setCalFreezeId,
  bundles,
  sourceChoices,
  freezes,
  busy,
}: {
  calBundleId: string;
  setCalBundleId: (val: string) => void;
  calChoice: string;
  setCalChoice: (val: string) => void;
  calFreezeId: string;
  setCalFreezeId: (val: string) => void;
  bundles: EventLabReferenceItem[];
  sourceChoices: EventLabSourceChoice[];
  freezes: EventLabReferenceItem[];
  busy: boolean;
}) {
  return (
    <>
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
    </>
  );
}

export function EventNativeSourceFields({
  nativeChoice,
  setNativeChoice,
  nativeIndexId,
  setNativeIndexId,
  nativeProxyRef,
  setNativeProxyRef,
  sourceChoices,
  indices,
  proxies,
  busy,
}: {
  nativeChoice: string;
  setNativeChoice: (val: string) => void;
  nativeIndexId: string;
  setNativeIndexId: (val: string) => void;
  nativeProxyRef: string;
  setNativeProxyRef: (val: string) => void;
  sourceChoices: EventLabSourceChoice[];
  indices: NonNullable<EventLabSectionProps['indices']>;
  proxies: EventLabReferenceItem[];
  busy: boolean;
}) {
  return (
    <>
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
            {proxies.map((p) => (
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
    </>
  );
}

export function EventStudyLinksFields({
  linksState,
  setLinksState,
  bundles,
  calendars,
  proxies,
  inputs,
  busy,
}: {
  linksState: EventLinksFormState;
  setLinksState: React.Dispatch<React.SetStateAction<EventLinksFormState>>;
  bundles: EventLabReferenceItem[];
  calendars: EventLabReferenceItem[];
  proxies: EventLabReferenceItem[];
  inputs: EventLabReferenceItem[];
  busy: boolean;
}) {
  return (
    <>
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
            {calendars.map((c) => (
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
            {proxies.map((c) => (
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
            {inputs.map((c) => (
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
    </>
  );
}

export function EventStudyRowContent({
  record,
  busy,
  onViewStudyDetail,
  onAnalyzeStudy,
  onPreflightStudy,
  onViewStudyHistory,
}: {
  record: EventLabRecord;
  busy: boolean;
  onViewStudyDetail?: (studyId: string) => void;
  onAnalyzeStudy?: (studyId: string) => void;
  onPreflightStudy?: (studyId: string) => void;
  onViewStudyHistory?: (studyId: string) => void;
}) {
  return (
    <>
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
    </>
  );
}

export function EventSealFields({
  rows,
  studySelection,
  busy,
  onToggleStudySelection,
}: {
  rows: EventLabRecord[];
  studySelection: string[];
  busy: boolean;
  onToggleStudySelection?: (studyId: string, selected: boolean) => void;
}) {
  return (
    <>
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
    </>
  );
}

export function EventEvaluateFields({
  evalBatchId,
  setEvalBatchId,
  evalAck,
  setEvalAck,
  validationBatches,
  busy,
}: {
  evalBatchId: string;
  setEvalBatchId: (val: string) => void;
  evalAck: boolean;
  setEvalAck: (val: boolean) => void;
  validationBatches: EventLabReferenceItem[];
  busy: boolean;
}) {
  return (
    <>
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
    </>
  );
}
