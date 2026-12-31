import React, { useEffect, useState } from 'react';
import { Button, Select } from '../../../components';
import { sanitizeHref } from '../../../workspace-utils';
import type { HotEventDetailModel, IntelWorkspaceProps } from '../../../workspace-types';
import { safeExternalProps } from '../../intel-shared';

type HotModel = NonNullable<IntelWorkspaceProps['hot']>;

export interface HotEngineEventDetailProps {
  detail: HotEventDetailModel;
  hot: HotModel;
  props: IntelWorkspaceProps;
  disabled: boolean;
}

export function HotEngineEventDetail({ detail, hot, props, disabled }: HotEngineEventDetailProps) {
  const [briefChannelId, setBriefChannelId] = useState(
    hot.filters.channelId || hot.channels[0]?.channelId || '',
  );
  const [correctionForm, setCorrectionForm] = useState<{
    type: string;
    title: string;
    target: string;
    targetExpected: string;
    channelIds: string[];
    dates: string;
    reason: string;
  }>({
    type: 'title',
    title: detail.title || '',
    target: '',
    targetExpected: '',
    channelIds: [],
    dates: '{"occurred":"","effective":""}',
    reason: '',
  });

  useEffect(() => {
    setBriefChannelId((prev) =>
      hot.channels.some((c) => c.channelId === prev)
        ? prev
        : hot.filters.channelId || hot.channels[0]?.channelId || '',
    );
  }, [hot.filters.channelId, hot.channels]);

  return (
  <aside className="hot-detail">
    <header>
      <h2>{detail.title}</h2>
      <Button
        variant="ghost"
        size="sm"
        data-hot-action="close-detail"
        onClick={() => props.onHotAction?.('close-detail')}
      >
        关闭详情
      </Button>
    </header>
    <p className="small muted">
      观察截止 {detail.cutoff || '未知'} · 事件版本 {detail.revision}
    </p>
    <p>
      发生时间 {detail.occurredAt || '未知'} · 生效时间 {detail.effectiveAt || '未知'}
    </p>
    {detail.judgments.map((j, idx) => (
      <section key={`${j.channelId}-${idx}`}>
        <h3>{j.channelName || j.channelId}</h3>
        <dl className="hot-metrics">
          <div>
            <dt>相关性</dt>
            <dd>{j.relevance ?? '—'}</dd>
          </div>
          <div>
            <dt>研究重要性</dt>
            <dd>{j.importance ?? '—'}</dd>
          </div>
          <div>
            <dt>传播热度</dt>
            <dd>{j.heat ?? '—'}</dd>
          </div>
          <div>
            <dt>信息增量</dt>
            <dd>{j.informationIncrement ?? '—'}</dd>
          </div>
        </dl>
        {j.reason ? <p>{j.reason}</p> : null}
      </section>
    ))}
    <h3>来源报道</h3>
    {detail.reports.map((rep) => {
      const repUrl = sanitizeHref(rep.url);
      const checked = (hot.selectedMaterialIds || []).includes(rep.materialId);
      return (
        <article key={rep.materialId} className="hot-report">
          <h3>
            {repUrl ? (
              <a href={repUrl} {...safeExternalProps(repUrl)}>
                {rep.title}
              </a>
            ) : (
              rep.title
            )}
          </h3>
          <p>{rep.excerpt || '来源未提供摘要。'}</p>
          <p className="muted small">
            发布 {rep.publishedAt || '未知'} · 取得 {rep.acquiredAt || '未知'}
          </p>
          <label className="small">
            <input
              type="checkbox"
              name="materialIds"
              data-hot-material={rep.materialId}
              value={rep.materialId}
              checked={checked}
              onChange={(e) =>
                props.onHotSelectMaterial?.(rep.materialId, e.currentTarget.checked)
              }
            />{' '}
            选择此材料用于拆分或重新归属
          </label>
        </article>
      );
    })}
    {detail.reportOffset + detail.reports.length < (detail.materialCount ?? 0) ? (
      <Button
        size="sm"
        variant="secondary"
        data-hot-action="more-reports"
        disabled={Boolean(props.loading)}
        onClick={() => props.onHotAction?.('more-reports')}
      >
        更多来源报道
      </Button>
    ) : null}
    <form
      data-hot-form="brief"
      data-hot-brief="true"
      onSubmit={(e) => {
        e.preventDefault();
        props.onHotSubmit?.('brief', { channelId: briefChannelId });
      }}
    >
      <label>
        简报频道
        <Select
          name="channelId"
          value={briefChannelId}
          onChange={(e) => setBriefChannelId(e.currentTarget.value)}
        >
          {hot.channels.map((c) => (
            <option key={c.channelId} value={c.channelId}>
              {c.name}
            </option>
          ))}
        </Select>
      </label>
      <Button type="submit" variant="primary" disabled={disabled}>
        生成此事件简报
      </Button>
    </form>
    <Button
      variant="secondary"
      data-hot-action="follow-event"
      data-hot-follow="event"
      disabled={disabled}
      onClick={() => props.onHotAction?.('follow-event', { eventId: detail.canonicalId })}
    >
      加入跟踪
    </Button>
    <details className="hot-correction">
      <summary>人工纠错</summary>
      <form
        id="hot-correction"
        data-hot-form="correction"
        onSubmit={(e) => {
          e.preventDefault();
          props.onHotSubmit?.('correction', correctionForm);
        }}
      >
        <label>
          纠错类型
          <Select
            name="type"
            value={correctionForm.type}
            onChange={(e) =>
              setCorrectionForm({ ...correctionForm, type: e.currentTarget.value })
            }
          >
            <option value="title">修改标题</option>
            <option value="merge">合并到目标事件</option>
            <option value="split">拆分已选材料为新事件</option>
            <option value="reassign">将已选材料改归目标事件</option>
            <option value="times">调整发生与生效时间</option>
            <option value="channels">重新指定频道关联</option>
          </Select>
        </label>
        {['title', 'split'].includes(correctionForm.type) ? (
          <label>
            事件标题
            <input
              name="title"
              required
              value={correctionForm.title}
              onChange={(e) =>
                setCorrectionForm({ ...correctionForm, title: e.currentTarget.value })
              }
            />
          </label>
        ) : null}
        {['merge', 'reassign'].includes(correctionForm.type) ? (
          <>
            <label>
              目标事件 ID
              <input
                name="target"
                required
                value={correctionForm.target}
                onChange={(e) =>
                  setCorrectionForm({ ...correctionForm, target: e.currentTarget.value })
                }
              />
            </label>
            <label>
              目标事件预期版本
              <input
                name="targetExpected"
                type="number"
                min="1"
                required
                value={correctionForm.targetExpected}
                onChange={(e) =>
                  setCorrectionForm({
                    ...correctionForm,
                    targetExpected: e.currentTarget.value,
                  })
                }
              />
            </label>
          </>
        ) : null}
        {correctionForm.type === 'times' ? (
          <label>
            时间 JSON（occurred 与 effective）
            <input
              name="dates"
              required
              value={correctionForm.dates}
              onChange={(e) =>
                setCorrectionForm({ ...correctionForm, dates: e.currentTarget.value })
              }
            />
          </label>
        ) : null}
        {correctionForm.type === 'channels' ? (
          <label>
            目标频道（多选）
            <select
              name="channelIds"
              multiple
              value={correctionForm.channelIds}
              onChange={(e) =>
                setCorrectionForm({
                  ...correctionForm,
                  channelIds: Array.from(e.currentTarget.selectedOptions).map((o) => o.value),
                })
              }
            >
              {hot.channels.map((ch) => (
                <option key={ch.channelId} value={ch.channelId}>
                  {ch.name}
                </option>
              ))}
            </select>
          </label>
        ) : null}
        <label>
          纠错原因
          <textarea
            name="reason"
            required
            rows={2}
            value={correctionForm.reason}
            onChange={(e) =>
              setCorrectionForm({ ...correctionForm, reason: e.currentTarget.value })
            }
          />
        </label>
        <Button type="submit" variant="secondary" disabled={disabled}>
          保存纠错
        </Button>
      </form>
    </details>
  </aside>
  );
}
