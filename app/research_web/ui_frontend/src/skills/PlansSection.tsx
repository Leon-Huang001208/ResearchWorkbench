import React, { useEffect, useRef, useState } from 'react';
import { AutomationEvents } from '../AutomationEvents';
import { ReportScheduleSimulation } from '../ReportScheduleSimulation';
import { Badge, Button, GlassCard, Select, StateView, StatusBanner } from '../components';
import { sanitizeHref } from '../workspace-utils';
import type { SkillsWorkspaceComponentProps } from './types';

export const FINGPT_AUTOMATION_PREFILL_KEY = 'rwb.automation.fingpt_prefill.v1';

export interface FinGPTAutomationPrefill {
  title?: string;
  prompt?: string;
  symbols?: string[];
  source_session_id?: string;
  schedule_hint?: {
    schedule_kind?: string;
    timezone?: string;
    time?: string;
    weekday?: number;
  };
}

export function consumeFinGPTAutomationPrefill(): FinGPTAutomationPrefill | null {
  if (typeof window === 'undefined') return null;
  try {
    const raw = window.sessionStorage?.getItem(FINGPT_AUTOMATION_PREFILL_KEY);
    if (!raw) return null;
    window.sessionStorage?.removeItem(FINGPT_AUTOMATION_PREFILL_KEY);
    const parsed = JSON.parse(raw) as FinGPTAutomationPrefill | null;
    if (!parsed || typeof parsed !== 'object') return null;
    return parsed;
  } catch {
    return null;
  }
}

export function PlansSection({ props }: { props: SkillsWorkspaceComponentProps }) {
  const plans = props.automations || [];
  const runs = props.automationRuns || [];
  const legacyItems = (props.reportWorkflows || []).filter((item) => item.nextRunAt);
  const channels = props.deliveryChannels || [];
  const targets = props.automationTargets || [];
  const [channelKind, setChannelKind] = useState('webhook');
  const [fingptPrefill, setFingptPrefill] = useState<FinGPTAutomationPrefill | null>(() =>
    consumeFinGPTAutomationPrefill(),
  );
  const openFormRef = useRef(props.onOpenAutomationForm);
  openFormRef.current = props.onOpenAutomationForm;

  useEffect(() => {
    const apply = () => {
      const next = consumeFinGPTAutomationPrefill();
      if (next) {
        setFingptPrefill(next);
        openFormRef.current?.(true);
      }
    };
    if (fingptPrefill) {
      openFormRef.current?.(true);
    }
    if (typeof window === 'undefined') return;
    window.addEventListener('hashchange', apply);
    return () => window.removeEventListener('hashchange', apply);
  }, [fingptPrefill]);

  return (
    <div className="rwb-plans-stack">
      <div className="rwb-sticky-page-head">
        <div className="rwb-section-head">
          <div>
            <span className="eyebrow">AUTOMATIONS</span>
            <h2>定时任务</h2>
            <p className="rwb-muted-sm">
              通用 Automation 聚合锁定版本、最近运行、下一次执行和独立交付状态。
            </p>
          </div>
          <Button
            variant="primary"
            data-create-automation=""
            disabled={props.busy}
            onClick={() => props.onOpenAutomationForm?.(true)}
          >
            新建计划
          </Button>
        </div>
      </div>

      <StatusBanner
        tone="info"
        title="Hot 周期简报"
        actions={
          <a className="rwb-button" href={sanitizeHref('#/intel/hot?view=plans')}>
            管理频道周期简报
          </a>
        }
      >
        由 Hot 的 PostgreSQL 队列管理计划与运行，保存后另行启用。
      </StatusBanner>

      <AutomationEvents />

      {fingptPrefill ? (
        <StatusBanner
          tone="info"
          title="已从 FinGPT 带入定期跟踪预填参数"
          actions={
            <Button size="sm" variant="ghost" onClick={() => setFingptPrefill(null)}>
              清除提示
            </Button>
          }
        >
          请核对下方的任务名称、日程与研究目标后手动点击保存；系统不会自动创建或启用任何定时任务。
        </StatusBanner>
      ) : null}

      {props.automationFormOpen ? (
        <GlassCard
          title="新建 Automation"
          subtitle="创建时锁定当前版本与内容哈希；保存后默认停用。"
          actions={
            <Button
              variant="ghost"
              size="sm"
              data-close-automation-form=""
              onClick={() => props.onOpenAutomationForm?.(false)}
            >
              ×
            </Button>
          }
        >
          <form
            key={fingptPrefill?.source_session_id || 'automation-form'}
            className="automation-form"
            data-automation-form=""
            onSubmit={(e) => {
              e.preventDefault();
              const fd = new FormData(e.currentTarget);
              props.onSaveAutomation?.({
                name: String(fd.get('name') || ''),
                target: String(fd.get('target') || ''),
                schedule_kind: String(fd.get('schedule_kind') || 'daily'),
                timezone: String(fd.get('timezone') || 'Asia/Shanghai'),
                time: String(fd.get('time') || '09:00'),
                weekday: Number(fd.get('weekday') || 0),
                day: Number(fd.get('day') || 1),
                once_at: String(fd.get('once_at') || ''),
                channel_ids: fd.getAll('channel_id').map(String),
                include_attachments: fd.get('include_attachments') === 'on',
                input_template: String(fd.get('input_template') || ''),
              });
            }}
          >
            <div className="rwb-editor-grid">
              <label className="rwb-field">
                <span>任务名称</span>
                <input name="name" required maxLength={160} defaultValue={fingptPrefill?.title || ''} />
              </label>
              <label className="rwb-field">
                <span>锁定能力</span>
                <Select name="target" required>
                  {targets.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </Select>
              </label>
              <label className="rwb-field">
                <span>日程</span>
                <Select name="schedule_kind" defaultValue={fingptPrefill?.schedule_hint?.schedule_kind || 'daily'}>
                  <option value="daily">每日</option>
                  <option value="weekly">每周</option>
                  <option value="monthly">每月</option>
                  <option value="once">仅一次</option>
                </Select>
              </label>
              <label className="rwb-field">
                <span>IANA 时区</span>
                <input name="timezone" defaultValue={fingptPrefill?.schedule_hint?.timezone || 'Asia/Shanghai'} required />
              </label>
              <label className="rwb-field">
                <span>时间</span>
                <input name="time" type="time" defaultValue={fingptPrefill?.schedule_hint?.time || '09:00'} required />
              </label>
              <label className="rwb-field">
                <span>周几（0=周一）</span>
                <input name="weekday" type="number" min={0} max={6} defaultValue={fingptPrefill?.schedule_hint?.weekday ?? 0} />
              </label>
              <label className="rwb-field">
                <span>每月日期</span>
                <input name="day" type="number" min={1} max={31} defaultValue={1} />
              </label>
              <label className="rwb-field">
                <span>一次执行时间</span>
                <input name="once_at" type="text" placeholder="2026-09-12T09:00:00+08:00" />
              </label>
              <label className="rwb-field">
                <span>交付渠道（可多选）</span>
                <select name="channel_id" multiple className="rwb-select">
                  {channels
                    .filter((c) => c.enabled)
                    .map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name} · {c.kind}
                      </option>
                    ))}
                </select>
              </label>
            </div>
            <label className="rwb-check-label">
              <input type="checkbox" name="include_attachments" />
              <span>显式附带研究文件引用</span>
            </label>
            <label className="rwb-field">
              <span>输入模板</span>
              <textarea
                name="input_template"
                required
                maxLength={100000}
                rows={3}
                defaultValue={fingptPrefill?.prompt || ''}
                placeholder="描述每次执行时固定使用的研究目标与边界"
              />
            </label>
            <div className="rwb-action-row">
              <Button data-close-automation-form="" onClick={() => props.onOpenAutomationForm?.(false)}>
                取消
              </Button>
              <Button
                type="submit"
                variant="primary"
                disabled={props.busy || !targets.length}
              >
                {props.busy ? '保存中…' : '保存计划'}
              </Button>
            </div>
          </form>
        </GlassCard>
      ) : null}

      <details className="delivery-channel-panel">
        <summary>配置外发渠道</summary>
        <div className="rwb-stack-sm">
          <p className="rwb-muted-sm">
            地址、密码、签名秘密和收件人只写入系统凭据库，不写入任务索引或日志。
          </p>
          <form
            data-delivery-channel-form=""
            onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget;
              const fd = new FormData(form);
              const payload: Record<string, string> = {};
              for (const [k, v] of fd.entries()) payload[k] = String(v);
              form.querySelectorAll<HTMLInputElement>('input[type="password"]').forEach((el) => {
                el.value = '';
              });
              props.onSaveDeliveryChannel?.(payload);
            }}
          >
            <div className="rwb-editor-grid">
              <label className="rwb-field">
                <span>名称</span>
                <input name="name" required maxLength={160} />
              </label>
              <label className="rwb-field">
                <span>类型</span>
                <Select
                  name="kind"
                  value={channelKind}
                  onChange={(e) => setChannelKind(e.target.value)}
                >
                  <option value="webhook">签名 Webhook</option>
                  <option value="smtp">SMTP</option>
                  <option value="feishu">飞书</option>
                  <option value="wecom">企业微信</option>
                  <option value="dingtalk">钉钉</option>
                </Select>
              </label>
              {channelKind === 'smtp' ? (
                <>
                  <label className="rwb-field">
                    <span>SMTP Host</span>
                    <input name="smtp_host" placeholder="smtp.example.com" />
                  </label>
                  <label className="rwb-field">
                    <span>SMTP Port</span>
                    <input name="smtp_port" type="number" min={1} max={65535} defaultValue="587" />
                  </label>
                  <label className="rwb-field">
                    <span>SMTP 用户名</span>
                    <input name="smtp_username" />
                  </label>
                  <label className="rwb-field">
                    <span>发件人</span>
                    <input name="sender" type="email" />
                  </label>
                  <label className="rwb-field">
                    <span>收件人（逗号分隔）</span>
                    <input name="recipients" placeholder="a@example.com, b@example.com" />
                  </label>
                </>
              ) : (
                <label className="rwb-field">
                  <span>Webhook 地址</span>
                  <input name="endpoint" type="url" placeholder="https://..." />
                </label>
              )}
              <label className="rwb-field">
                <span>密码 / 签名秘密</span>
                <input name="secret" type="password" autoComplete="new-password" />
              </label>
            </div>
            <div className="rwb-action-row">
              <Button type="submit" disabled={props.busy}>
                保存渠道
              </Button>
            </div>
          </form>
          {channels.length ? (
            <div className="rwb-stack-sm">
              {channels.map((ch) => (
                <div key={ch.id} className="rwb-list-row">
                  <span>
                    <strong>{ch.name}</strong> · {ch.kind}
                  </span>
                  <Badge tone={ch.enabled ? 'success' : 'neutral'} size="sm">
                    {ch.enabled ? '已启用' : '已停用'}
                  </Badge>
                </div>
              ))}
            </div>
          ) : null}
        </div>
      </details>

      <section className="rwb-plans-section" aria-label="通用 Automation">
        <div className="rwb-plans-sec-head">
          <h2>通用 Automation</h2>
          <p className="rwb-muted-sm">研究失败只允许手动重试；外发失败不会改变研究结果。</p>
        </div>
        {plans.length ? (
          <div className="rwb-plans-list">
            {plans.map((plan) => (
              <article key={plan.id} className="rwb-plan-row">
                <div className="rwb-plan-row-head">
                  <div className="rwb-plan-title-group">
                    <strong>{plan.name}</strong>
                    <span className="rwb-muted-sm">
                      {plan.targetKind} · {plan.targetId}
                    </span>
                    <Badge tone={plan.enabled ? 'success' : 'neutral'} size="sm">
                      {plan.enabled ? '已启用' : '已停用'}
                    </Badge>
                  </div>
                  <div className="rwb-action-row">
                    <Button
                      size="sm"
                      disabled={props.busy}
                      data-run-automation={plan.id}
                      onClick={() => props.onAutomationAction?.(plan.id, 'run')}
                    >
                      立即运行
                    </Button>
                    <Button
                      size="sm"
                      disabled={props.busy}
                      data-enable-automation={plan.enabled ? undefined : plan.id}
                      data-disable-automation={plan.enabled ? plan.id : undefined}
                      onClick={() =>
                        props.onAutomationAction?.(plan.id, plan.enabled ? 'disable' : 'enable')
                      }
                    >
                      {plan.enabled ? '停用' : '启用'}
                    </Button>
                    <Button
                      variant="danger"
                      size="sm"
                      disabled={props.busy}
                      data-delete-automation={plan.id}
                      onClick={() => props.onAutomationAction?.(plan.id, 'delete')}
                    >
                      移除
                    </Button>
                  </div>
                </div>
                <dl className="rwb-detail-facts rwb-plan-facts">
                  <div>
                    <dt>锁定版本</dt>
                    <dd>{plan.targetVersion ? `v${String(plan.targetVersion)}` : '—'}</dd>
                  </div>
                  <div>
                    <dt>下次执行</dt>
                    <dd>{plan.nextRunAt || '未安排'}</dd>
                  </div>
                  <div>
                    <dt>最近运行</dt>
                    <dd>{plan.researchStatusLabel || '尚未运行'}</dd>
                  </div>
                  <div>
                    <dt>交付状态</dt>
                    <dd>{plan.deliveryStatus || '尚未交付'}</dd>
                  </div>
                </dl>
              </article>
            ))}
          </div>
        ) : (
          <StateView title="暂无通用 Automation">
            <p>从已发布的 Skill、Workflow 或报告 Workflow 创建版本锁定的运行计划。</p>
          </StateView>
        )}
      </section>

      <section className="rwb-plans-section" aria-label="最近运行记录">
        <div className="rwb-plans-sec-head">
          <h2>最近运行记录</h2>
          <p className="rwb-muted-sm">研究状态与交付状态分别记录；失败研究仅支持显式手动重试。</p>
        </div>
        {runs.length ? (
          <div className="rwb-plans-list">
            {runs.map((run) => (
              <div key={run.id} className="rwb-list-row rwb-plan-compact-row">
                <div>
                  <strong>{run.id}</strong>
                  <p className="rwb-muted-sm">
                    {run.researchStatusLabel} · 交付 {run.deliveryStatus || '未请求'} ·{' '}
                    {run.scheduledAt || '未安排'}
                  </p>
                </div>
                {run.retryable ? (
                  <Button
                    size="sm"
                    disabled={props.busy}
                    data-retry-automation-run={run.id}
                    onClick={() => props.onAutomationAction?.(run.id, 'retry-run')}
                  >
                    手动重试
                  </Button>
                ) : null}
              </div>
            ))}
          </div>
        ) : (
          <p className="rwb-muted-sm">暂无运行记录。</p>
        )}
      </section>

      <section className="rwb-plans-section" aria-label="旧报告日程">
        <div className="rwb-plans-sec-head">
          <h2>旧报告日程</h2>
          <p className="rwb-muted-sm">迁移前旧接口持续可用；仅在对应 Automation 保存成功后停用旧日程。</p>
        </div>
        <ReportScheduleSimulation />
        {legacyItems.length ? (
          <div className="rwb-plans-list">
            {legacyItems.map((item) => (
              <div key={item.id} className="rwb-list-row rwb-plan-compact-row">
                <div>
                  <strong>{item.name}</strong>
                  <p className="rwb-muted-sm">
                    v{item.currentVersion ?? '—'} · 下次 {item.nextRunAt}
                  </p>
                </div>
                <div className="rwb-action-row">
                  <a
                    className="rwb-button"
                    data-report-workflow-detail={item.id}
                    href={sanitizeHref(`#/reports/${encodeURIComponent(item.id)}`)}
                  >
                    查看
                  </a>
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={props.busy}
                    data-migrate-report-schedule={item.id}
                    onClick={() => props.onAutomationAction?.(item.id, 'migrate-legacy')}
                  >
                    迁移
                  </Button>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="rwb-muted-sm">没有待迁移的旧报告日程。</p>
        )}
      </section>
    </div>
  );
}
