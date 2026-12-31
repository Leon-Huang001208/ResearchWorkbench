import React, { useEffect, useState } from 'react';
import { Button, Select } from '../../../components';
import type { IntelWorkspaceProps } from '../../../workspace-types';
import { toLocalDatetimeInput } from './hot-helpers';

type HotModel = NonNullable<IntelWorkspaceProps['hot']>;

export interface HotEngineConfigTabsProps {
  hot: HotModel;
  props: IntelWorkspaceProps;
  disabled: boolean;
}

export function HotEngineConfigTabs({ hot, props, disabled }: HotEngineConfigTabsProps) {
  const [channelForm, setChannelForm] = useState({
    channelId: hot.editChannel || '',
    config:
      hot.channelDraftJson || '{\n  "name": "新频道",\n  "topics": [],\n  "sourceIds": []\n}',
  });
  const [planForm, setPlanForm] = useState({
    name: '频道周期简报',
    channelId: hot.filters.channelId || hot.channels[0]?.channelId || '',
    firstRunAt: '',
    intervalSeconds: '86400',
    windowSeconds: '86400',
    maxEvents: '10',
    timezone: hot.timezone || 'Asia/Shanghai',
    sort: 'importance',
    enabled: false,
    reason: '',
  });
  const [sourceDrafts, setSourceDrafts] = useState<
    Record<string, { enabled: string; frequencySeconds: string; useCatalog: boolean; reason: string }>
  >({});

  useEffect(() => {
    const defaultChannel = hot.filters.channelId || hot.channels[0]?.channelId || '';
    const defaultTimezone = hot.timezone || 'Asia/Shanghai';
    const matchedPlan = hot.editPlan
      ? (hot.plans || []).find((p) => p.planId === hot.editPlan)
      : undefined;
    const draft = hot.planDraft || matchedPlan;
    if (draft || hot.editPlan) {
      setPlanForm({
        name: String(draft?.name || '频道周期简报'),
        channelId: String(draft?.channelId || defaultChannel),
        firstRunAt: toLocalDatetimeInput(draft?.firstRunAt),
        intervalSeconds: String(draft?.intervalSeconds ?? 86400),
        windowSeconds: String(draft?.windowSeconds ?? 86400),
        maxEvents: String(draft?.maxEvents ?? 10),
        timezone: String(draft?.timezone || defaultTimezone),
        sort: String(draft?.sort || 'importance'),
        enabled: Boolean(draft?.enabled),
        reason: '',
      });
    } else {
      setPlanForm({
        name: '频道周期简报',
        channelId: defaultChannel,
        firstRunAt: '',
        intervalSeconds: '86400',
        windowSeconds: '86400',
        maxEvents: '10',
        timezone: defaultTimezone,
        sort: 'importance',
        enabled: false,
        reason: '',
      });
    }
  }, [hot?.editPlan, hot?.planDraft, hot?.plans, hot?.filters.channelId, hot?.channels, hot?.timezone]);

  useEffect(() => {
    setChannelForm({
      channelId: hot.editChannel || '',
      config:
        hot.channelDraftJson || '{\n  "name": "新频道",\n  "topics": [],\n  "sourceIds": []\n}',
    });
  }, [hot.editChannel, hot.channelDraftJson]);

  return (
    <>
    {hot.view === 'sources' ? (
      <div className="hot-source-grid">
        {(hot.sources || []).map((src) => {
          const catalogAllowed = src.catalogActivationAllowed !== false;
          const draft = sourceDrafts[src.id] || {
            enabled: src.enabled ? 'true' : 'false',
            frequencySeconds: String(src.frequencySeconds ?? 0),
            useCatalog: false,
            reason: '',
          };
          return (
            <article key={src.id} className="hot-card">
              <h2>{src.name || src.id}</h2>
              <p>
                {src.enabled ? '启用' : '暂停'} · {src.coverage || '状态未核验'}
              </p>
              <Button
                size="sm"
                variant="secondary"
                data-hot-action="source-toggle"
                disabled={disabled}
                onClick={() =>
                  props.onHotAction?.('source-toggle', { sourceId: src.id })
                }
              >
                {src.enabled ? '暂停来源' : '启用来源'}
              </Button>
              <form
                data-hot-form="source"
                onSubmit={(e) => {
                  e.preventDefault();
                  const allowCatalog = catalogAllowed && draft.useCatalog;
                  props.onHotSubmit?.('source', {
                    sourceId: src.id,
                    enabled: draft.enabled,
                    frequencySeconds: draft.frequencySeconds,
                    useCatalog: allowCatalog ? 'true' : 'false',
                    reason: draft.reason,
                  });
                }}
              >
                <input type="hidden" name="sourceId" value={src.id} />
                <label>
                  来源开关
                  <Select
                    name="enabled"
                    value={draft.enabled}
                    onChange={(e) =>
                      setSourceDrafts({
                        ...sourceDrafts,
                        [src.id]: { ...draft, enabled: e.currentTarget.value },
                      })
                    }
                  >
                    <option value="true">启用</option>
                    <option value="false">暂停</option>
                  </Select>
                </label>
                <label>
                  采集间隔（秒，0 使用默认值）
                  <input
                    name="frequencySeconds"
                    type="number"
                    min="0"
                    max="86400"
                    step="1"
                    required
                    value={draft.frequencySeconds}
                    onChange={(e) =>
                      setSourceDrafts({
                        ...sourceDrafts,
                        [src.id]: { ...draft, frequencySeconds: e.currentTarget.value },
                      })
                    }
                  />
                </label>
                <label className="small">
                  <input
                    type="checkbox"
                    name="useCatalog"
                    disabled={!catalogAllowed}
                    checked={Boolean(catalogAllowed && draft.useCatalog)}
                    onChange={(e) =>
                      setSourceDrafts({
                        ...sourceDrafts,
                        [src.id]: { ...draft, useCatalog: e.currentTarget.checked },
                      })
                    }
                  />{' '}
                  按目录授权启用采集
                </label>
                <label>
                  目录激活理由
                  <textarea
                    name="reason"
                    rows={2}
                    maxLength={1000}
                    required={Boolean(catalogAllowed && draft.useCatalog)}
                    value={draft.reason}
                    onChange={(e) =>
                      setSourceDrafts({
                        ...sourceDrafts,
                        [src.id]: { ...draft, reason: e.currentTarget.value },
                      })
                    }
                  />
                </label>
                <Button type="submit" size="sm" variant="primary" disabled={disabled}>
                  保存来源配置
                </Button>
              </form>
            </article>
          );
        })}
      </div>
    ) : null}

    {hot.view === 'channels' ? (
      <div>
        <div className="hot-source-grid">
          {hot.channels.map((ch) => (
            <article key={ch.channelId} className="hot-card">
              <h2>{ch.name}</h2>
              <p>
                版本 {ch.version} · {ch.channelId}
              </p>
              <p>{ch.topics.join('、')}</p>
              <Button
                size="sm"
                variant="secondary"
                data-hot-action="edit-channel"
                disabled={disabled}
                onClick={() =>
                  props.onHotAction?.('edit-channel', { channelId: ch.channelId })
                }
              >
                编辑频道
              </Button>
            </article>
          ))}
        </div>
        <form
          data-hot-form="channel"
          onSubmit={(e) => {
            e.preventDefault();
            props.onHotSubmit?.('channel', channelForm);
          }}
        >
          <h2>{hot.editChannel ? '修改频道' : '新增频道'}</h2>
          <label>
            频道 ID
            <input
              name="channelId"
              required
              value={channelForm.channelId}
              readOnly={Boolean(hot.editChannel)}
              onChange={(e) =>
                setChannelForm({ ...channelForm, channelId: e.currentTarget.value })
              }
            />
          </label>
          <label>
            版本化配置
            <textarea
              name="config"
              rows={8}
              value={channelForm.config}
              onChange={(e) =>
                setChannelForm({ ...channelForm, config: e.currentTarget.value })
              }
            />
          </label>
          <Button type="submit" variant="primary" disabled={disabled}>
            保存频道
          </Button>
        </form>
      </div>
    ) : null}

    {hot.view === 'plans' ? (
      <div className="hot-plans-section">
        <div className="hot-source-grid">
          {(hot.plans || []).length ? (
            (hot.plans || []).map((plan) => (
              <article key={plan.planId} className="hot-card">
                <h2>{plan.name}</h2>
                <p>
                  {plan.enabled ? '已启用' : '已停用'} · 版本 {plan.version}
                </p>
                {plan.scheduleLabel ? <p>{plan.scheduleLabel}</p> : null}
                <div className="button-row">
                  <Button
                    size="sm"
                    variant="secondary"
                    data-hot-action="toggle-plan"
                    data-plan={plan.planId}
                    disabled={disabled}
                    onClick={() =>
                      props.onHotAction?.('toggle-plan', { planId: plan.planId })
                    }
                  >
                    {plan.enabled ? '停用计划' : '启用计划'}
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    data-hot-action="edit-plan"
                    data-plan={plan.planId}
                    disabled={disabled}
                    onClick={() => {
                      setPlanForm({
                        name: plan.name,
                        channelId:
                          plan.channelId ||
                          hot.filters.channelId ||
                          hot.channels[0]?.channelId ||
                          '',
                        firstRunAt: toLocalDatetimeInput(plan.firstRunAt),
                        intervalSeconds: String(plan.intervalSeconds ?? 86400),
                        windowSeconds: String(plan.windowSeconds ?? 86400),
                        maxEvents: String(plan.maxEvents ?? 10),
                        timezone: plan.timezone || hot.timezone || 'Asia/Shanghai',
                        sort: plan.sort || 'importance',
                        enabled: Boolean(plan.enabled),
                        reason: '',
                      });
                      props.onHotAction?.('edit-plan', { planId: plan.planId });
                    }}
                  >
                    编辑计划
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    data-hot-action="plan-runs"
                    data-plan={plan.planId}
                    disabled={disabled}
                    onClick={() =>
                      props.onHotAction?.('plan-runs', { planId: plan.planId })
                    }
                  >
                    查看周期运行
                  </Button>
                </div>
              </article>
            ))
          ) : (
            <p className="muted">暂无周期简报。</p>
          )}
        </div>
        <form
          data-hot-form="brief-plan"
          onSubmit={(e) => {
            e.preventDefault();
            props.onHotSubmit?.('brief-plan', {
              ...planForm,
              enabled: planForm.enabled ? 'true' : 'false',
            });
          }}
        >
          <h2>{hot.editPlan ? '编辑周期简报' : '新建周期简报'}</h2>
          <label>
            名称
            <input
              name="name"
              required
              maxLength={120}
              value={planForm.name}
              onChange={(e) => setPlanForm({ ...planForm, name: e.currentTarget.value })}
            />
          </label>
          <label>
            频道
            <Select
              name="channelId"
              required
              value={planForm.channelId}
              onChange={(e) =>
                setPlanForm({ ...planForm, channelId: e.currentTarget.value })
              }
            >
              {hot.channels.map((ch) => (
                <option key={ch.channelId} value={ch.channelId}>
                  {ch.name}
                </option>
              ))}
            </Select>
          </label>
          <label>
            首次触发时间
            <input
              name="firstRunAt"
              type="datetime-local"
              step="1"
              required
              value={planForm.firstRunAt}
              onChange={(e) =>
                setPlanForm({ ...planForm, firstRunAt: e.currentTarget.value })
              }
            />
          </label>
          <label>
            执行间隔（秒）
            <input
              name="intervalSeconds"
              type="number"
              min="60"
              max="604800"
              required
              value={planForm.intervalSeconds}
              onChange={(e) =>
                setPlanForm({ ...planForm, intervalSeconds: e.currentTarget.value })
              }
            />
          </label>
          <label>
            选材窗口（秒）
            <input
              name="windowSeconds"
              type="number"
              min="60"
              max="31622400"
              required
              value={planForm.windowSeconds}
              onChange={(e) =>
                setPlanForm({ ...planForm, windowSeconds: e.currentTarget.value })
              }
            />
          </label>
          <label>
            事件上限
            <input
              name="maxEvents"
              type="number"
              min="1"
              max="20"
              required
              value={planForm.maxEvents}
              onChange={(e) =>
                setPlanForm({ ...planForm, maxEvents: e.currentTarget.value })
              }
            />
          </label>
          <label>
            显示时区
            <input
              name="timezone"
              required
              maxLength={80}
              value={planForm.timezone}
              onChange={(e) =>
                setPlanForm({ ...planForm, timezone: e.currentTarget.value })
              }
            />
          </label>
          <label>
            选材排序
            <Select
              name="sort"
              value={planForm.sort}
              onChange={(e) => setPlanForm({ ...planForm, sort: e.currentTarget.value })}
            >
              <option value="importance">研究重要性</option>
              <option value="heat">传播热度</option>
              <option value="recent">最近观察记录</option>
            </Select>
          </label>
          <label>
            修改理由
            <textarea
              name="reason"
              rows={2}
              required
              maxLength={1000}
              value={planForm.reason}
              onChange={(e) => setPlanForm({ ...planForm, reason: e.currentTarget.value })}
            />
          </label>
          <div className="button-row">
            <Button type="submit" variant="primary" disabled={disabled}>
              {hot.editPlan ? '保存计划' : '保存为停用计划'}
            </Button>
            <Button
              type="button"
              variant="ghost"
              data-hot-action="new-plan"
              disabled={disabled}
              onClick={() => {
                setPlanForm({
                  name: '频道周期简报',
                  channelId: hot.filters.channelId || hot.channels[0]?.channelId || '',
                  firstRunAt: '',
                  intervalSeconds: '86400',
                  windowSeconds: '86400',
                  maxEvents: '10',
                  timezone: hot.timezone || 'Asia/Shanghai',
                  sort: 'importance',
                  enabled: false,
                  reason: '',
                });
                props.onHotAction?.('new-plan');
              }}
            >
              新建另一计划
            </Button>
          </div>
        </form>
        {hot.selectedPlanId ? (
          <section className="hot-plan-runs">
            <h3>周期运行 · {hot.selectedPlanId}</h3>
            {(hot.planRuns || []).length ? (
              <div className="hot-source-grid">
                {(hot.planRuns || []).map((run) => (
                  <article key={run.runId} className="hot-card">
                    <h4>{run.status}</h4>
                    <p className="small muted">
                      运行 {run.runId}
                      {run.createdAt ? ` · ${run.createdAt}` : ''}
                    </p>
                    {run.summary ? <p className="small">{run.summary}</p> : null}
                  </article>
                ))}
              </div>
            ) : (
              <p className="muted small">暂无保存的运行；读取页面不会触发计划。</p>
            )}
          </section>
        ) : null}
      </div>
    ) : null}
    </>
  );
}
