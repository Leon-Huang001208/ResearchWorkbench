import React, { Fragment, useEffect, useRef, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  RefreshButton,
  Select,
  StateView,
  StatusBanner,
  notifyToast,
  type Tone,
} from './components';
import { ResearchDrafts, currentHash, subscribe } from './ResearchDrafts';
import { ResearchRsi } from './ResearchRsi';
import { ShellIcon } from './icons';
import { SafeMarkdown, sanitizeHref } from './workspace-utils';
import type {
  OperationsWorkspaceProps,
  ResearchBotDraftModel,
  WorkspaceNotice,
  WorkspaceNoticeTone,
} from './workspace-types';
import './styles/phase3-ops-overlays.css';

const BOT_AVATARS: Record<string, string> = {
  cow: '🐮',
  cat: '🐱',
  dog: '🐶',
  bear: '🐻',
  rabbit: '🐰',
  panda: '🐼',
  fox: '🦊',
  penguin: '🐧',
};

function noticeTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

function InlineMarkdownReport({ name, url }: { name: string; url: string }) {
  const [content, setContent] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const handleToggle = (event: React.SyntheticEvent<HTMLDetailsElement>) => {
    if (!event.currentTarget.open || content !== null || loading) return;
    setLoading(true);
    setError('');
    fetch(url, { credentials: 'same-origin' })
      .then((resp) => {
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        return resp.text();
      })
      .then((text) => setContent(text))
      .catch((err) => setError(err instanceof Error ? err.message : '报告正文加载失败'))
      .finally(() => setLoading(false));
  };

  return (
    <details className="rwb-ops-details" onToggle={handleToggle}>
      <summary>完整报告 · {name}</summary>
      <div className="rwb-inline-md-report" data-inline-markdown-report="1">
        {loading ? <p className="muted small">正在加载报告正文…</p> : null}
        {error ? <p className="muted small">加载失败：{error}</p> : null}
        {content !== null ? <SafeMarkdown content={content} /> : null}
      </div>
    </details>
  );
}

function renderNoticeStack(notices?: WorkspaceNotice[], error?: string | null, message?: string | null) {
  return (
    <>
      {notices?.map((n, idx) => (
        <StatusBanner key={n.id || `ops-notice-${idx}`} tone={noticeTone(n.tone)}>
          {n.text}
        </StatusBanner>
      ))}
      {error ? (
        <StatusBanner tone="danger" title="操作提示">
          {error}
        </StatusBanner>
      ) : null}
      {message ? (
        <StatusBanner tone="info">{message}</StatusBanner>
      ) : null}
    </>
  );
}

function ResearchBotsSection({
  props,
}: {
  props: OperationsWorkspaceProps;
}) {
  const bots = props.researchBots;
  const draftProp = bots?.draft || null;
  const draftIdentity = draftProp ? `${draftProp.existingId || 'new'}:${draftProp.requestId}` : '';

  const [draftState, setDraftState] = useState<ResearchBotDraftModel | null>(draftProp);

  useEffect(() => {
    setDraftState(draftProp);
  }, [draftIdentity]);

  const updateDraft = (patch: Partial<ResearchBotDraftModel>) => {
    setDraftState((prev) => {
      if (!prev) return prev;
      const next = { ...prev, ...patch };
      props.onBotDraftChange?.(patch);
      return next;
    });
  };

  const disabled = Boolean(props.busy || props.loading || bots?.uncertain);
  const modelOptions = bots?.modelOptions || [];
  const toolOptions = bots?.toolOptions || [];
  const skillOptions = bots?.skillOptions || [];

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!draftState || disabled) return;
    props.onBotSubmit?.(draftState);
  };

  const items = bots?.items || [];
  const history = bots?.history || null;

  return (
    <div className="rwb-ops-stack rwb-sp-ops-editorial" data-research-bots="">
      <div className="rwb-sticky-page-head">
        <header className="page-header rwb-ops-header">
          <div>
            <span className="eyebrow">RESEARCH BOTS</span>
            <h1>Research Bot</h1>
            <p className="muted">定时研究机器人：保存默认停用，启用监控或试跑后按配置执行并保留完整来源快照。</p>
          </div>
          <div className="button-row">
            <RefreshButton
              size="sm"
              label="刷新"
              loading={Boolean(props.loading)}
              disabled={Boolean(props.busy || props.loading)}
              data-bot-refresh=""
              onClick={() => props.onRefresh?.()}
            />
            <Button
              variant="primary"
              data-bot-create=""
              data-bot-new=""
              disabled={disabled}
              onClick={() => props.onBotNew?.()}
            >
              新建 Bot
            </Button>
          </div>
        </header>
      </div>

      {renderNoticeStack(props.notices, props.error, props.message)}

      {bots?.uncertain ? (
        <StatusBanner tone="warning">
          状态尚未核实，请刷新后再操作。写入不会自动重发。
        </StatusBanner>
      ) : null}

      {props.loading && !items.length ? (
        <StateView variant="loading" layout="cards" title="读取 Research Bot 中…">
          <p>正在同步 Bot 定义与最近运行记录。</p>
        </StateView>
      ) : null}

      {draftState ? (
        <section
          className="rwb-sp-ops-section rwb-ops-form-section"
          aria-label={`${draftState.existingId ? '编辑' : '新建'} Research Bot`}
        >
          <div className="rwb-sp-ops-sec-head">
            <div className="rwb-ops-sec-heading">
              <h2 className="rwb-sp-ops-sec-title">
                {`${draftState.existingId ? '编辑' : '新建'} Research Bot`}
              </h2>
              <p className="rwb-sp-ops-empty-desc">
                新建和编辑保存后均停用。开启监控或立即运行会使用所选模型。运行状态未知时请先检查历史。
              </p>
            </div>
            <Button
              variant="ghost"
              size="sm"
              data-bot-cancel=""
              disabled={Boolean(props.busy)}
              onClick={() => props.onBotCancel?.()}
            >
              关闭
            </Button>
          </div>
          <form className="rwb-bot-form" data-bot-form="" onSubmit={handleSubmit}>
            <div className="rwb-ops-form-grid">
              <Field id="bot-name" label="名称" required>
                {(attrs) => (
                  <input
                    {...attrs}
                    name="name"
                    required
                    maxLength={80}
                    disabled={Boolean(props.busy)}
                    value={draftState.name}
                    onChange={(e) => updateDraft({ name: e.currentTarget.value })}
                  />
                )}
              </Field>
              <Field id="bot-avatar" label="头像">
                {(attrs) => (
                  <Select
                    {...attrs}
                    name="avatar"
                    disabled={Boolean(props.busy)}
                    value={draftState.avatar}
                    onChange={(e) => updateDraft({ avatar: e.currentTarget.value })}
                  >
                    {Object.entries(BOT_AVATARS).map(([id, iconChar]) => (
                      <option key={id} value={id}>
                        {iconChar} {id}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <Field id="bot-color" label="颜色">
                {(attrs) => (
                  <input
                    {...attrs}
                    type="color"
                    name="color"
                    disabled={Boolean(props.busy)}
                    value={draftState.color}
                    onChange={(e) => updateDraft({ color: e.currentTarget.value })}
                  />
                )}
              </Field>
              <Field id="bot-interval" label="检查间隔（分钟）" required>
                {(attrs) => (
                  <input
                    {...attrs}
                    type="number"
                    min={5}
                    max={1440}
                    name="interval_minutes"
                    required
                    disabled={Boolean(props.busy)}
                    value={draftState.intervalMinutes}
                    onChange={(e) =>
                      updateDraft({ intervalMinutes: Number(e.currentTarget.value) || 30 })
                    }
                  />
                )}
              </Field>
            </div>

            <Field id="bot-objective" label="研究目标" required>
              {(attrs) => (
                <textarea
                  {...attrs}
                  name="objective"
                  rows={3}
                  maxLength={3000}
                  required
                  disabled={Boolean(props.busy)}
                  value={draftState.objective}
                  onChange={(e) => updateDraft({ objective: e.currentTarget.value })}
                />
              )}
            </Field>

            <div className="rwb-ops-form-grid">
              <Field id="bot-keywords" label="关键词（逗号分隔）">
                {(attrs) => (
                  <input
                    {...attrs}
                    name="keywords"
                    disabled={Boolean(props.busy)}
                    value={draftState.keywordsText}
                    onChange={(e) => updateDraft({ keywordsText: e.currentTarget.value })}
                  />
                )}
              </Field>
              <Field id="bot-watchlist" label="观察标的代码（逗号分隔）">
                {(attrs) => (
                  <input
                    {...attrs}
                    name="watchlist"
                    disabled={Boolean(props.busy)}
                    value={draftState.watchlistText}
                    onChange={(e) => updateDraft({ watchlistText: e.currentTarget.value })}
                  />
                )}
              </Field>
            </div>

            <Field id="bot-model" label="分析模型" required>
              {(attrs) => (
                <Select
                  {...attrs}
                  name="model"
                  required
                  disabled={Boolean(props.busy)}
                  value={draftState.model}
                  onChange={(e) => updateDraft({ model: e.currentTarget.value })}
                >
                  {modelOptions.map((opt) => (
                    <option key={opt.value} value={opt.value} disabled={opt.disabled}>
                      {opt.label}
                    </option>
                  ))}
                </Select>
              )}
            </Field>

            <div className="rwb-ops-form-grid">
              <Field
                id="bot-tools"
                label="批准的研究工具（不选择则不能取行情、检索网页或执行脚本）"
                description={`已选 ${draftState.approvedTools.length} 项`}
              >
                {(attrs) => (
                  <select
                    {...attrs}
                    className="rwb-select rwb-multi-select"
                    name="approved_tools"
                    multiple
                    size={5}
                    disabled={Boolean(props.busy)}
                    value={draftState.approvedTools}
                    onChange={(e) =>
                      updateDraft({
                        approvedTools: Array.from(e.currentTarget.selectedOptions).map((o) => o.value),
                      })
                    }
                  >
                    {toolOptions.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                )}
              </Field>

              <Field
                id="bot-skills"
                label="绑定已发布技能（最多12项，可多选）"
                description={`已选 ${draftState.skills.length} 项`}
              >
                {(attrs) => (
                  <select
                    {...attrs}
                    className="rwb-select rwb-multi-select"
                    name="skills"
                    multiple
                    size={6}
                    disabled={Boolean(props.busy)}
                    value={draftState.skills}
                    onChange={(e) =>
                      updateDraft({
                        skills: Array.from(e.currentTarget.selectedOptions).map((o) => o.value),
                      })
                    }
                  >
                    {skillOptions.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
            </div>

            <Field id="bot-arguments" label="技能参数（按技能标识填写 JSON 对象）">
              {(attrs) => (
                <textarea
                  {...attrs}
                  name="arguments"
                  rows={3}
                  disabled={Boolean(props.busy)}
                  value={draftState.argumentsJson}
                  onChange={(e) => updateDraft({ argumentsJson: e.currentTarget.value })}
                />
              )}
            </Field>

            <div className="button-row">
              <Button
                type="submit"
                variant="primary"
                disabled={disabled || !modelOptions.length}
              >
                {props.busy ? '保存中…' : '保存 Bot（不自动运行）'}
              </Button>
            </div>
          </form>
        </section>
      ) : null}

      {!props.loading && !props.error && !items.length ? (
        <StateView
          variant="empty"
          title="尚无 Research Bot"
          action={
            <Button variant="primary" disabled={disabled} onClick={() => props.onBotNew?.()}>
              创建第一个 Bot
            </Button>
          }
        >
          <p>创建第一个 Research Bot。保存设置后可开启监控。</p>
        </StateView>
      ) : items.length ? (
        <section className="rwb-sp-ops-section" aria-label="已配置 Research Bot">
          <div className="rwb-sp-ops-sec-head">
            <h2 className="rwb-sp-ops-sec-title">
              已配置 Bot
              <span className="rwb-sp-ops-sec-sub">{items.length} 项</span>
            </h2>
          </div>
          <div className="rwb-bot-list">
            {items.map((item) => {
              const avatarGlyph = Object.hasOwn(BOT_AVATARS, item.avatar)
                ? BOT_AVATARS[item.avatar]
                : BOT_AVATARS.cow;
              const actions: Array<{
                action: 'edit' | 'run' | 'enable' | 'disable' | 'history' | 'delete';
                label: string;
              }> = [
                { action: 'edit', label: '编辑' },
                { action: 'run', label: '立即运行' },
                { action: item.enabled ? 'disable' : 'enable', label: item.enabled ? '停用' : '开启监控' },
                { action: 'history', label: '历史与来源' },
                { action: 'delete', label: '移除' },
              ];
              return (
                <article key={item.id} className="rwb-sp-row rwb-bot-row">
                  <div className="rwb-bot-row-head">
                    <span className="rwb-bot-card-title">
                      <span className="rwb-bot-avatar" aria-hidden="true">
                        {avatarGlyph}
                      </span>
                      <strong className="rwb-sp-row-title">{item.name}</strong>
                      <Badge tone={item.enabled ? 'success' : 'neutral'} size="sm">
                        {item.enabled ? '监控已启用' : '已停用'}
                      </Badge>
                    </span>
                    <div className="button-row rwb-bot-actions">
                      {actions.map(({ action, label }) => (
                        <Button
                          key={action}
                          size="sm"
                          variant={action === 'delete' ? 'danger' : 'secondary'}
                          data-bot-action={action}
                          data-bot-id={item.id}
                          disabled={disabled}
                          onClick={() => props.onBotAction?.(item.id, action)}
                        >
                          {label}
                        </Button>
                      ))}
                    </div>
                  </div>
                  <p className="rwb-bot-objective">{item.objective || '尚未填写研究目标'}</p>
                  <p className="muted small rwb-bot-meta">
                    关键词：{item.keywords.join('、') || '全部'} · 标的：{item.watchlist.join('、') || '无'} · 技能{' '}
                    {item.skillsCount} 项
                  </p>
                  <dl className="rwb-ops-dl">
                    <div>
                      <dt>间隔</dt>
                      <dd>{item.intervalMinutes} 分钟</dd>
                    </div>
                    <div>
                      <dt>下次检查</dt>
                      <dd>{item.nextRunAt || '未启用'}</dd>
                    </div>
                    <div>
                      <dt>运行</dt>
                      <dd>{item.latestRun?.statusLabel || '尚未运行'}</dd>
                    </div>
                    <div>
                      <dt>模型</dt>
                      <dd>{item.modelId || '未指定'}</dd>
                    </div>
                  </dl>
                  {item.latestRun?.botResult ? (
                    <div className="rwb-bot-result">
                      <strong>{item.latestRun.botResult.headline}</strong>
                      <p>{item.latestRun.botResult.judgment}</p>
                      <p className="small">
                        研判：{item.latestRun.botResult.signal} · 置信度：
                        {item.latestRun.botResult.confidence ?? '未提供'}（非收益概率）
                      </p>
                      <p className="small">
                        观察条件：{item.latestRun.botResult.buyZone || '未提供'} · 失效条件：
                        {item.latestRun.botResult.sellZone || '未提供'}
                      </p>
                      {item.latestRun.botResult.risks?.length ? (
                        <p className="small">风险：{item.latestRun.botResult.risks.join('；')}</p>
                      ) : null}
                      {item.latestRun.botResult.triggers?.length ? (
                        <p className="small">下一验证点：{item.latestRun.botResult.triggers.join('；')}</p>
                      ) : null}
                    </div>
                  ) : item.latestRun?.summary ? (
                    <p className="small rwb-bot-summary">{item.latestRun.summary}</p>
                  ) : null}
                  {item.latestRun?.failureCode ? (
                    <StatusBanner tone="danger">
                      {item.latestRun.failureCode}；请检查原运行记录。
                    </StatusBanner>
                  ) : null}
                </article>
              );
            })}
          </div>
        </section>
      ) : null}

      {history ? (
        <section className="rwb-sp-ops-section rwb-bot-history-section" aria-label={`运行历史与来源 · ${history.botName}`}>
          <div className="rwb-sp-ops-sec-head">
            <h2 className="rwb-sp-ops-sec-title">{`运行历史与来源 · ${history.botName}`}</h2>
            <Button
              size="sm"
              variant="ghost"
              data-bot-close-history=""
              onClick={() => props.onBotCloseHistory?.()}
            >
              关闭
            </Button>
          </div>
          {history.error ? <StatusBanner tone="danger">{history.error}</StatusBanner> : null}
          {!history.items.length && !history.loading && !history.error ? (
            <p className="muted">暂无运行历史。</p>
          ) : null}
          <div className="rwb-bot-history-list">
            {history.items.map((run) => {
              const sessionHref = run.sessionId
                ? sanitizeHref(`#/claw?session=${encodeURIComponent(run.sessionId)}`)
                : undefined;
              return (
                <article key={run.id} className="rwb-bot-history-item">
                  <header>
                    <strong>{run.statusLabel}</strong>
                    <span className="muted small">
                      {run.timestampLabel} · {run.trigger} · 定义v{run.definitionVersion}
                    </span>
                  </header>
                  {sessionHref ? (
                    <a className="text-button" href={sessionHref}>
                      查看原研究会话
                    </a>
                  ) : null}
                  {run.summary ? <p className="small">{run.summary}</p> : null}
                  {run.evidenceJson ? (
                    <details className="rwb-ops-details">
                      <summary>本次冻结资讯与技能</summary>
                      <pre className="rwb-ops-pre">{run.evidenceJson}</pre>
                    </details>
                  ) : null}
                </article>
              );
            })}
          </div>
          {history.loading ? (
            <p role="status" className="muted small">
              读取历史…
            </p>
          ) : null}
          {history.nextBefore ? (
            <div className="button-row">
              <Button
                size="sm"
                data-bot-older-history=""
                disabled={Boolean(history.loading)}
                onClick={() => props.onBotOlderHistory?.()}
              >
                加载更早
              </Button>
            </div>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}

function ClawViewsSection({ props }: { props: OperationsWorkspaceProps }) {
  const hash = React.useSyncExternalStore(subscribe, currentHash, () => '');
  const claw = props.clawViews;
  const view = claw?.view || 'projects';
  const busy = Boolean(props.busy);
  const [newName, setNewName] = useState(claw?.newProjectName || '');
  const [renameName, setRenameName] = useState(claw?.renameValue || '');
  const [targetSession, setTargetSession] = useState(claw?.targetSessionId || '');
  const [projectFilter, setProjectFilter] = useState('');
  const [sessionFilter, setSessionFilter] = useState('');
  const [runFilter, setRunFilter] = useState('');
  const [skillFilter, setSkillFilter] = useState('');

  useEffect(() => {
    setNewName(claw?.newProjectName || '');
  }, [claw?.newProjectName]);

  useEffect(() => {
    setRenameName(claw?.renameValue || claw?.projectDetail?.name || '');
  }, [claw?.projectDetail?.id, claw?.renameValue, claw?.projectDetail?.name]);

  useEffect(() => {
    setTargetSession(claw?.targetSessionId || '');
  }, [claw?.targetSessionId, claw?.projectDetail?.id]);

  if (!claw) {
    return (
      <StateView variant="loading" layout="cards" title="读取 Claw 工作区中…">
        <p>正在加载项目与日程数据。</p>
      </StateView>
    );
  }

  if (view === 'plans') {
    const automations = claw.automations || [];
    const runs = claw.runs || [];
    const reportsHref = sanitizeHref('#/reports');
    const runQuery = runFilter.trim().toLowerCase();
    const filteredRuns = runQuery
      ? runs.filter((r) =>
          `${r.name} ${r.statusLabel} ${r.triggerLabel} ${r.automationId} ${r.versionLabel}`
            .toLowerCase()
            .includes(runQuery),
        )
      : runs;
    return (
      <div className="rwb-ops-stack rwb-sp-ops-editorial" data-claw-schedules="">
        <div className="rwb-sticky-page-head">
          <header className="page-header rwb-ops-header">
            <div>
              <span className="eyebrow">CLAW SCHEDULES</span>
              <h1>Agent 日程</h1>
              <p className="muted">
                在对话中提出任务、澄清参数并确认创建。每周执行日不是交易日历，节假日仍按所选星期运行。
              </p>
            </div>
            <div className="button-row">
              <RefreshButton
                size="sm"
                label="刷新日程与运行"
                loading={Boolean(props.loading)}
                disabled={busy}
                data-claw-schedule-refresh=""
                onClick={() => props.onClawScheduleAction?.('refresh')}
              />
              <Button
                variant="primary"
                data-claw-case="schedule"
                disabled={busy}
                onClick={() => props.onClawScheduleAction?.('new-task')}
              >
                新建任务
              </Button>
            </div>
          </header>
        </div>

        {renderNoticeStack(props.notices, props.error, props.message)}

        <section className="rwb-sp-ops-section" aria-label="已确认日程">
          <div className="rwb-sp-ops-sec-head">
            <h2 className="rwb-sp-ops-sec-title">
              已确认日程
              {automations.length ? (
                <span className="rwb-sp-ops-sec-sub">{automations.length} 项</span>
              ) : null}
            </h2>
          </div>
          <div className="market-table-scroll" tabIndex={0} role="region" aria-label="已确认日程">
            <table className="market-table rwb-data-table">
              <thead>
                <tr>
                  <th scope="col">任务名称</th>
                  <th scope="col">模型与版本</th>
                  <th scope="col">执行时间</th>
                  <th scope="col">下次执行</th>
                  <th scope="col">状态</th>
                  <th scope="col">操作</th>
                </tr>
              </thead>
              <tbody>
                {automations.length ? (
                  automations.map((a) => (
                    <tr key={a.id}>
                      <td>
                        <strong>{a.name}</strong>
                        {a.researchStatusLabel ? (
                          <details className="rwb-ops-details">
                            <summary>研究内容</summary>
                            <p className="small">{a.researchStatusLabel}</p>
                          </details>
                        ) : null}
                      </td>
                      <td>
                        <span>{a.targetId}</span>
                        <small className="muted"> · v{a.targetVersion ?? '—'}</small>
                      </td>
                      <td>{a.scheduleLabel || '—'}</td>
                      <td>{a.nextRunAt || '尚未安排'}</td>
                      <td>
                        <Badge tone={a.enabled ? 'success' : 'neutral'}>
                          {a.enabled ? '已启用' : '已停用'}
                        </Badge>
                      </td>
                      <td>
                        <div className="button-row">
                          <Button
                            size="sm"
                            data-run-automation={a.id}
                            disabled={busy}
                            onClick={() => props.onClawScheduleAction?.('run', a.id)}
                          >
                            试跑
                          </Button>
                          <Button
                            size="sm"
                            data-claw-edit-task={a.id}
                            disabled={busy}
                            onClick={() => props.onClawScheduleAction?.('edit-in-chat', a.id)}
                          >
                            在对话中修改
                          </Button>
                          <Button
                            size="sm"
                            data-enable-automation={a.enabled ? undefined : a.id}
                            data-disable-automation={a.enabled ? a.id : undefined}
                            disabled={busy}
                            onClick={() =>
                              props.onClawScheduleAction?.(a.enabled ? 'disable' : 'enable', a.id)
                            }
                          >
                            {a.enabled ? '停用' : '启用'}
                          </Button>
                          <Button
                            size="sm"
                            variant="danger"
                            data-delete-automation={a.id}
                            disabled={busy}
                            onClick={() => props.onClawScheduleAction?.('delete', a.id)}
                          >
                            删除
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={6}>暂无任务。先在会话中说明研究内容和时间。</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        <section className="rwb-sp-ops-section" aria-label="执行记录">
          <div className="rwb-sp-ops-sec-head">
            <h2 className="rwb-sp-ops-sec-title">
              执行记录
              {runs.length ? (
                <span className="rwb-sp-ops-sec-sub">
                  {runQuery ? `${filteredRuns.length}/${runs.length}` : `${runs.length} 条`}
                </span>
              ) : null}
            </h2>
            {runs.length > 3 ? (
              <div className="rwb-ops-filter-box">
                <ShellIcon name="search" />
                <input
                  type="search"
                  data-claw-run-filter=""
                  aria-label="筛选执行记录"
                  placeholder="筛选执行记录…"
                  value={runFilter}
                  onChange={(e) => setRunFilter(e.currentTarget.value)}
                />
                {runFilter ? (
                  <button
                    type="button"
                    className="rwb-search-clear-btn"
                    aria-label="清空执行记录筛选"
                    onClick={() => setRunFilter('')}
                  >
                    <ShellIcon name="close" />
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>
          {!runs.length ? (
            <p className="muted">尚无执行记录。</p>
          ) : !filteredRuns.length ? (
            <StateView
              variant="empty"
              title="没有匹配的运行记录"
              action={
                <Button size="sm" onClick={() => setRunFilter('')}>
                  清空筛选
                </Button>
              }
            >
              <p>试试其他任务名称或状态关键词。</p>
            </StateView>
          ) : (
            <div className="rwb-claw-runs" aria-label="日程运行记录">
              {filteredRuns.map((r) => {
                const sessionHref = r.sessionId
                  ? sanitizeHref(`#/claw?session=${encodeURIComponent(r.sessionId)}`)
                  : undefined;
                return (
                  <article key={r.id} className="rwb-claw-run-card">
                    <header className="rwb-claw-run-header">
                      <strong>{r.name}</strong>
                      <div className="button-row">
                        <Badge tone="neutral">{r.triggerLabel}</Badge>
                        <Badge tone="info">{r.statusLabel}</Badge>
                      </div>
                    </header>
                    <p className="muted small">
                      来源：Automation {r.automationId} · 定义 {r.versionLabel} · {r.createdAtLabel}
                    </p>
                    {r.failureCode ? (
                      <StatusBanner tone="danger">{r.failureCode}</StatusBanner>
                    ) : null}
                    {r.resultError ? (
                      <StatusBanner tone="warning">结果受限：{r.resultError}</StatusBanner>
                    ) : null}
                    {r.resultText ? (
                      <details className="rwb-ops-details">
                        <summary>运行结果</summary>
                        <SafeMarkdown content={r.resultText} />
                      </details>
                    ) : null}
                    {r.files?.length ? (
                      <details className="rwb-ops-details">
                        <summary>文件（{r.files.length}）</summary>
                        <p className="muted small">
                          来源：执行会话 {r.sessionId || '尚未关联'} · 定义 {r.versionLabel}
                        </p>
                        {r.files.map((f) => {
                          const safeFileUrl = sanitizeHref(f.url);
                          const safePreviewUrl = sanitizeHref(f.previewUrl);
                          const isInlineMd =
                            /\.md$/i.test(f.name) &&
                            Boolean(r.sessionId) &&
                            Boolean(safePreviewUrl);
                          return (
                            <div key={f.id} className="rwb-claw-run-file">
                              {safeFileUrl ? (
                                <a className="text-button" href={safeFileUrl}>
                                  {f.name}
                                </a>
                              ) : (
                                <span>{f.name}</span>
                              )}
                              {isInlineMd && safePreviewUrl ? (
                                <InlineMarkdownReport name={f.name} url={safePreviewUrl} />
                              ) : null}
                            </div>
                          );
                        })}
                      </details>
                    ) : null}
                    {sessionHref ? (
                      <a className="rwb-button" data-size="sm" href={sessionHref}>
                        查看执行会话与文件
                      </a>
                    ) : (
                      <p className="muted small">执行会话尚未关联。</p>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </section>

        {reportsHref ? (
          <div>
            <a className="text-button" href={reportsHref}>
              打开报告生产
            </a>
          </div>
        ) : null}
      </div>
    );
  }

  if (view === 'skills') {
    const skillsHref = sanitizeHref('#/skills');
    const capabilities = claw.capabilities || [];
    const skillQuery = skillFilter.trim().toLowerCase();
    const filteredCapabilities = skillQuery
      ? capabilities.filter((c) =>
          `${c.name} ${c.description || ''} ${c.id}`.toLowerCase().includes(skillQuery),
        )
      : capabilities;
    return (
      <div className="rwb-ops-stack rwb-sp-ops-editorial" data-claw-skills="">
        <div className="rwb-sticky-page-head">
          <header className="page-header rwb-ops-header">
            <div>
              <span className="eyebrow">CLAW CAPABILITIES</span>
              <h1>选择能力</h1>
              <p className="muted">选择只放入研究草稿。能力与连接由能力中心统一管理。</p>
            </div>
            {skillsHref ? (
              <a className="rwb-button" href={skillsHref}>
                管理能力与连接 · 能力中心
              </a>
            ) : null}
          </header>
        </div>

        {renderNoticeStack(props.notices, props.error, props.message)}

        {!capabilities.length ? (
          <StateView variant="empty" title="当前没有可选能力">
            <p>可前往能力中心查看或发布研究技能与工作流。</p>
          </StateView>
        ) : (
          <section className="rwb-sp-ops-section" aria-label="可选能力列表">
            <div className="rwb-sp-ops-sec-head">
              <h2 className="rwb-sp-ops-sec-title">
                可用能力
                <span className="rwb-sp-ops-sec-sub">
                  {skillQuery ? `${filteredCapabilities.length}/${capabilities.length}` : `${capabilities.length} 项`}
                </span>
              </h2>
              {capabilities.length > 3 ? (
                <div className="rwb-ops-filter-box">
                  <ShellIcon name="search" />
                  <input
                    type="search"
                    data-claw-skill-filter=""
                    aria-label="筛选可选能力"
                    placeholder="筛选能力名称或描述…"
                    value={skillFilter}
                    onChange={(e) => setSkillFilter(e.currentTarget.value)}
                  />
                  {skillFilter ? (
                    <button
                      type="button"
                      className="rwb-search-clear-btn"
                      aria-label="清空能力筛选"
                      onClick={() => setSkillFilter('')}
                    >
                      <ShellIcon name="close" />
                    </button>
                  ) : null}
                </div>
              ) : null}
            </div>
            {!filteredCapabilities.length ? (
              <StateView
                variant="empty"
                title="没有匹配的能力"
                action={
                  <Button size="sm" onClick={() => setSkillFilter('')}>
                    清空筛选
                  </Button>
                }
              >
                <p>试试其他能力名称或关键词。</p>
              </StateView>
            ) : (
              <div className="rwb-claw-file-grid">
                {filteredCapabilities.map((c) => (
                  <article key={c.id} className="rwb-sp-row rwb-claw-project-row">
                    <div className="rwb-sp-row-copy">
                      <div className="rwb-claw-row-title-line">
                        <strong className="rwb-sp-row-title">{c.name}</strong>
                        <Badge tone={c.enabled !== false ? 'success' : 'neutral'} size="sm">
                          {c.enabled !== false ? '已启用' : '未启用'}
                        </Badge>
                      </div>
                      <span className="rwb-sp-row-desc">{c.description || '无描述'}</span>
                    </div>
                    <div className="rwb-sp-row-control">
                      <Button
                        size="sm"
                        data-skill-shortcut={c.id}
                        disabled={c.enabled === false}
                        onClick={() => props.onClawSkillShortcut?.(c.id)}
                      >
                        选择能力
                      </Button>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>
        )}
      </div>
    );
  }

  if (claw.mode === 'fingpt' && new URLSearchParams(hash.split('?')[1]).has('rsi')) {
    return <ResearchRsi hash={hash} />;
  }

  // Projects view (shared by #/claw?view=projects & #/fingpt?view=projects)
  const detail = claw.projectDetail;
  const activeProjects = claw.projects.filter((p) => !p.archived);
  const sessions = detail?.sessions || [];
  const selectedProjectId = detail?.id || claw.projectId || 'default';
  const projQuery = projectFilter.trim().toLowerCase();
  const visibleProjects = projQuery
    ? claw.projects.filter(
        (p) => p.id === selectedProjectId || p.name.toLowerCase().includes(projQuery),
      )
    : claw.projects;
  const sessQuery = sessionFilter.trim().toLowerCase();
  const filteredSessions = sessQuery
    ? sessions.filter((s) => s.title.toLowerCase().includes(sessQuery))
    : sessions;

  return (
    <div className="rwb-ops-stack rwb-sp-ops-editorial" data-claw-projects="">
      <div className="rwb-sticky-page-head">
        <header className="page-header rwb-ops-header">
          <div>
            <span className="eyebrow">PROJECT WORKSPACE</span>
            <h1>项目工作区</h1>
            <p className="muted">按研究项目组织会话、资料与产物。引用文件必须显式选择接收会话。</p>
          </div>
          <RefreshButton
            size="sm"
            label="刷新"
            loading={Boolean(props.loading)}
            disabled={busy}
            data-claw-project-refresh=""
            onClick={() => props.onRefresh?.()}
          />
        </header>
      </div>

      {renderNoticeStack(props.notices, props.error, props.message)}

      {claw.mode === 'fingpt' && <ResearchDrafts key={selectedProjectId} entry="projects" />}

      <section className="rwb-sp-ops-section" aria-label="项目切换与新建">
        <div className="rwb-sp-ops-sec-head">
          <h2 className="rwb-sp-ops-sec-title">项目切换与新建</h2>
          {claw.projects.length > 3 ? (
            <div className="rwb-ops-filter-box">
              <ShellIcon name="search" />
              <input
                type="search"
                data-claw-project-filter=""
                aria-label="筛选项目"
                placeholder="筛选项目名称…"
                value={projectFilter}
                onChange={(e) => setProjectFilter(e.currentTarget.value)}
              />
              {projectFilter ? (
                <button
                  type="button"
                  className="rwb-search-clear-btn"
                  aria-label="清空项目筛选"
                  onClick={() => setProjectFilter('')}
                >
                  <ShellIcon name="close" />
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
        <div className="rwb-claw-project-toolbar">
          <Field id="claw-project-select" label="项目">
            {(attrs) => (
              <Select
                {...attrs}
                data-claw-project-select=""
                disabled={busy}
                value={selectedProjectId}
                onChange={(e) => props.onClawProjectSelect?.(e.currentTarget.value)}
              >
                {visibleProjects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                    {p.archived ? ' · 已归档' : ''}
                  </option>
                ))}
              </Select>
            )}
          </Field>

          <form
            className="rwb-claw-inline-form"
            data-claw-project-create=""
            onSubmit={(e) => {
              e.preventDefault();
              if (!busy && newName.trim()) props.onClawProjectCreate?.(newName.trim());
            }}
          >
            <Field id="claw-project-new-name" label="新项目名称" required>
              {(attrs) => (
                <input
                  {...attrs}
                  name="name"
                  maxLength={120}
                  required
                  disabled={busy}
                  value={newName}
                  onChange={(e) => setNewName(e.currentTarget.value)}
                />
              )}
            </Field>
            <Button type="submit" disabled={busy || !newName.trim()}>
              创建项目
            </Button>
          </form>
        </div>
      </section>

      {!detail ? (
        <StateView variant="loading" layout="detail" title="正在读取项目…">
          <p>正在获取项目下的会话、资料与产物列表。</p>
        </StateView>
      ) : (
        <>
          <section className="rwb-sp-ops-section" aria-label={detail.name}>
            <div className="rwb-sp-ops-sec-head">
              <h2 className="rwb-sp-ops-sec-title">
                {`${detail.name}${detail.archived ? ' · 已归档' : ''}`}
              </h2>
              {!detail.archived ? (
                <Button
                  variant="primary"
                  size="sm"
                  data-claw-new-session={detail.id}
                  disabled={busy}
                  onClick={() => props.onClawNewSession?.(detail.id)}
                >
                  在项目中新建研究
                </Button>
              ) : (
                <Badge tone="warning">已归档</Badge>
              )}
            </div>
            {detail.id !== 'default' ? (
              <form
                className="rwb-claw-inline-form"
                data-claw-project-update={detail.id}
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!busy && renameName.trim()) {
                    props.onClawProjectRename?.(detail.id, renameName.trim());
                  }
                }}
              >
                <Field id="claw-project-name" label="项目名称" required>
                  {(attrs) => (
                    <input
                      {...attrs}
                      name="name"
                      maxLength={120}
                      required
                      disabled={busy}
                      value={renameName}
                      onChange={(e) => setRenameName(e.currentTarget.value)}
                    />
                  )}
                </Field>
                <Button type="submit" disabled={busy || !renameName.trim()}>
                  改名
                </Button>
                <Button
                  type="button"
                  data-claw-project-archive={detail.id}
                  data-archived={detail.archived ? 'false' : 'true'}
                  disabled={busy}
                  onClick={() => props.onClawProjectArchive?.(detail.id, !detail.archived)}
                >
                  {detail.archived ? '恢复项目' : '归档项目'}
                </Button>
              </form>
            ) : null}
          </section>

          <section className="rwb-sp-ops-section" aria-label="研究会话">
            <div className="rwb-sp-ops-sec-head">
              <h2 className="rwb-sp-ops-sec-title">
                研究会话
                {sessions.length ? (
                  <span className="rwb-sp-ops-sec-sub">
                    {sessQuery ? `${filteredSessions.length}/${sessions.length}` : `${sessions.length} 项`}
                  </span>
                ) : null}
              </h2>
              {sessions.length > 3 ? (
                <div className="rwb-ops-filter-box">
                  <ShellIcon name="search" />
                  <input
                    type="search"
                    data-claw-session-filter=""
                    aria-label="筛选研究会话"
                    placeholder="筛选会话标题…"
                    value={sessionFilter}
                    onChange={(e) => setSessionFilter(e.currentTarget.value)}
                  />
                  {sessionFilter ? (
                    <button
                      type="button"
                      className="rwb-search-clear-btn"
                      aria-label="清空会话筛选"
                      onClick={() => setSessionFilter('')}
                    >
                      <ShellIcon name="close" />
                    </button>
                  ) : null}
                </div>
              ) : null}
            </div>
            {!sessions.length ? (
              <p className="muted">项目内尚无会话。</p>
            ) : !filteredSessions.length ? (
              <StateView
                variant="empty"
                title="没有匹配的研究会话"
                action={
                  <Button size="sm" onClick={() => setSessionFilter('')}>
                    清空筛选
                  </Button>
                }
              >
                <p>试试其他会话关键词。</p>
              </StateView>
            ) : (
              <div className="rwb-claw-file-grid">
                {filteredSessions.map((s) => {
                  const safeSessionHref = sanitizeHref(s.href);
                  return (
                    <article key={s.id} className="rwb-sp-row rwb-claw-project-row">
                      {safeSessionHref ? (
                        <a className="text-button" href={safeSessionHref}>
                          {s.title}
                        </a>
                      ) : (
                        <span>{s.title}</span>
                      )}
                      <label className="rwb-claw-move-label">
                        <span className="small muted">移入项目</span>
                        <Select
                          data-claw-session-project={s.id}
                          disabled={busy}
                          value=""
                          onChange={(e) => {
                            const nextProj = e.currentTarget.value;
                            if (nextProj) props.onClawMoveSession?.(s.id, nextProj);
                          }}
                        >
                          <option value="">选择项目</option>
                          {activeProjects.map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.name}
                            </option>
                          ))}
                        </Select>
                      </label>
                    </article>
                  );
                })}
              </div>
            )}
          </section>

          <section className="rwb-sp-ops-section" aria-label="资料与产物">
            <div className="rwb-sp-ops-sec-head">
              <h2 className="rwb-sp-ops-sec-title">
                资料与产物
                {detail.files.length ? (
                  <span className="rwb-sp-ops-sec-sub">{detail.files.length} 项</span>
                ) : null}
              </h2>
            </div>
            <Field id="claw-reference-target" label="显式引用到">
              {(attrs) => (
                <Select
                  {...attrs}
                  data-claw-reference-target=""
                  disabled={busy}
                  value={targetSession}
                  onChange={(e) => {
                    const val = e.currentTarget.value;
                    setTargetSession(val);
                    props.onClawReferenceTargetChange?.(val);
                  }}
                >
                  <option value="">选择接收会话</option>
                  {sessions.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.title}
                    </option>
                  ))}
                </Select>
              )}
            </Field>

            {detail.files.length ? (
              <div className="rwb-claw-file-grid">
                {detail.files.map((f) => {
                  const safePreview = sanitizeHref(f.previewUrl);
                  const safeUrl = sanitizeHref(f.url);
                  return (
                    <article key={f.id} className="rwb-sp-row rwb-claw-project-row">
                      <div>
                        <strong>{f.name}</strong>
                        <p className="muted small">
                          来源：{f.sessionTitle} · {f.kindLabel}
                        </p>
                      </div>
                      <div className="button-row">
                        {safePreview ? (
                          <a
                            className="rwb-button"
                            data-size="sm"
                            href={safePreview}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            预览
                          </a>
                        ) : null}
                        {safeUrl ? (
                          <a className="rwb-button" data-size="sm" href={safeUrl}>
                            下载
                          </a>
                        ) : null}
                        {!detail.archived ? (
                          <Button
                            size="sm"
                            data-claw-reference={f.id}
                            data-source-session={f.sessionId}
                            data-sha256={f.sha256}
                            disabled={busy}
                            onClick={() =>
                              props.onClawReferenceFile?.({
                                fileId: f.id,
                                sourceSessionId: f.sessionId,
                                sha256: f.sha256,
                              })
                            }
                          >
                            引用到草稿
                          </Button>
                        ) : null}
                      </div>
                    </article>
                  );
                })}
              </div>
            ) : (
              <p className="muted">尚无可用文件。</p>
            )}
          </section>

          <section className="rwb-sp-ops-section" aria-label="数据资料快照">
            <div className="rwb-sp-ops-sec-head">
              <h2 className="rwb-sp-ops-sec-title">
                数据资料快照
                {detail.datasets.length ? (
                  <span className="rwb-sp-ops-sec-sub">{detail.datasets.length} 项</span>
                ) : null}
              </h2>
            </div>
            {detail.datasets.length ? (
              <ul className="rwb-ops-simple-list">
                {detail.datasets.map((d) => {
                  const href = sanitizeHref(
                    `#/${claw.mode}?session=${encodeURIComponent(d.sessionId)}`,
                  );
                  return (
                    <li key={`${d.datasetId}:${d.sessionId}`}>
                      {href ? (
                        <a className="text-button" href={href}>
                          {d.name} · {d.sessionTitle}
                        </a>
                      ) : (
                        <span>
                          {d.name} · {d.sessionTitle}
                        </span>
                      )}
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="muted">尚无数据资料；查看来源会话不会自动载入其他会话。</p>
            )}
          </section>
        </>
      )}
    </div>
  );
}

function parseStorageBytes(sizeLabel: string): number {
  const m = String(sizeLabel || '').trim().match(/^([\d.]+)\s*(B|KB|MB|GB|TB)$/i);
  if (!m) return 0;
  const n = Number(m[1]);
  const unit = m[2].toUpperCase();
  const mult: Record<string, number> = { B: 1, KB: 1024, MB: 1024 ** 2, GB: 1024 ** 3, TB: 1024 ** 4 };
  return Number.isFinite(n) ? n * (mult[unit] || 1) : 0;
}

function formatStorageBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${Math.round(bytes)} B`;
}

function parseSnapshotCount(label: string): number {
  const m = String(label || '').match(/(\d+(?:\.\d+)?)/);
  return m ? Number(m[1]) : 0;
}

function formatSharePct(part: number, total: number): string {
  if (!Number.isFinite(part) || !Number.isFinite(total) || total <= 0 || part <= 0) return '0%';
  const raw = (part / total) * 100;
  if (raw < 1) return '<1%';
  return raw >= 10 ? `${Math.round(raw)}%` : `${raw.toFixed(1)}%`;
}

interface AccountQuotaSnapshot {
  usedBytes: number;
  quotaBytes: number;
  status: 'normal' | 'warning' | 'exceeded';
  isPrimary: boolean;
}

function readAccountQuotaFromGlobal(accountOverride?: unknown): AccountQuotaSnapshot | null {
  const source = (accountOverride ??
    (globalThis as { __RWB_ACCOUNT__?: unknown }).__RWB_ACCOUNT__) as
    | {
        primary?: unknown;
        storage_used_bytes?: unknown;
        storage_quota_bytes?: unknown;
        quota_status?: unknown;
      }
    | null
    | undefined;
  if (!source || typeof source !== 'object') return null;
  const used = source.storage_used_bytes;
  const quota = source.storage_quota_bytes;
  if (typeof used !== 'number' || !Number.isFinite(used) || used < 0) return null;
  if (typeof quota !== 'number' || !Number.isFinite(quota) || quota <= 0) return null;
  const isPrimary = source.primary === true;
  const rawStatus = source.quota_status;
  const ratio = used / quota;
  const status: 'normal' | 'warning' | 'exceeded' = isPrimary
    ? 'normal'
    : rawStatus === 'exceeded' || ratio >= 1
      ? 'exceeded'
      : rawStatus === 'warning' || ratio >= 0.8
        ? 'warning'
        : 'normal';
  return { usedBytes: used, quotaBytes: quota, status, isPrimary };
}

function formatQuotaMb(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0';
  const mb = bytes / (1024 * 1024);
  if (mb >= 100) return mb.toFixed(0);
  return mb.toFixed(1);
}

type CleanableCategoryId =
  | 'old_logs'
  | 'market_cache'
  | 'calendar_cache'
  | 'datasets'
  | 'report_workflow_history'
  | 'report_project_history';

type LogRetentionHours = 24 | 168 | 720;

interface CleanupItemEntry {
  id: string;
  label: string;
  meta?: string;
  bytes: number;
  files: number;
  modified_at?: number;
}

interface CleanupGroupEntry {
  id: CleanableCategoryId;
  name: string;
  description: string;
  risk: 'safe' | 'caution';
  default_selected: boolean;
  bytes: number;
  files: number;
  item_count: number;
  truncated_count: number;
  skipped_active_logs: number;
  items: CleanupItemEntry[];
}

function formatCleanupTime(epochSeconds?: number): string {
  if (!epochSeconds || !Number.isFinite(epochSeconds) || epochSeconds <= 0) return '--';
  const d = new Date(epochSeconds * 1000);
  if (Number.isNaN(d.getTime())) return '--';
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  const mm = pad(d.getMonth() + 1);
  const dd = pad(d.getDate());
  if (d.getFullYear() !== now.getFullYear()) {
    return `${d.getFullYear()}-${mm}-${dd}`;
  }
  return `${mm}-${dd} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function TriCheckbox({
  checked,
  indeterminate,
  disabled,
  ariaLabel,
  dataAttr,
  onChange,
}: {
  checked: boolean;
  indeterminate?: boolean;
  disabled?: boolean;
  ariaLabel: string;
  dataAttr?: string;
  onChange: () => void;
}) {
  const ref = useRef<HTMLInputElement | null>(null);
  useEffect(() => {
    if (ref.current) {
      ref.current.indeterminate = Boolean(indeterminate);
    }
  }, [indeterminate]);
  return (
    <input
      ref={ref}
      type="checkbox"
      className="rwb-ops-cleanup-check"
      checked={checked}
      disabled={disabled}
      aria-label={ariaLabel}
      aria-checked={indeterminate ? 'mixed' : checked}
      data-cleanup-check={dataAttr}
      onChange={onChange}
    />
  );
}

function withBaseOpsPath(path: string): string {
  const rawBase = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
  const base = /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(rawBase) ? rawBase : '';
  if (!base || !path.startsWith('/') || path.startsWith('//')) return path;
  if (path === base || path.startsWith(`${base}/`)) return path;
  return `${base}${path}`;
}

function OperationsSection({ props }: { props: OperationsWorkspaceProps }) {
  const ops = props.operations;
  const range = ops?.range || '7d';
  const data = ops?.data || null;
  const [errorsExpanded, setErrorsExpanded] = useState(false);
  const [showEmptyDirs, setShowEmptyDirs] = useState(false);
  const [cleanupConfirming, setCleanupConfirming] = useState(false);
  const [cleanupLoading, setCleanupLoading] = useState(false);
  const [cleanupBusy, setCleanupBusy] = useState(false);
  const [cleanupLoadError, setCleanupLoadError] = useState<string | null>(null);
  const [cleanupFeedback, setCleanupFeedback] = useState<{ tone: Tone; text: string } | null>(null);
  const [logRetentionHours, setLogRetentionHours] = useState<LogRetentionHours>(24);
  const [cleanupGroups, setCleanupGroups] = useState<CleanupGroupEntry[]>([]);
  const [selectedCategories, setSelectedCategories] = useState<Record<string, boolean>>({});
  const [selectedItemsByGroup, setSelectedItemsByGroup] = useState<
    Record<string, Record<string, boolean>>
  >({});
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({});
  const [groupFilters, setGroupFilters] = useState<Record<string, string>>({});
  const cleanupPreviewAbortRef = useRef<AbortController | null>(null);
  const accountProp = (props as { account?: unknown }).account;
  const [personalQuota, setPersonalQuota] = useState<AccountQuotaSnapshot | null>(() =>
    readAccountQuotaFromGlobal(accountProp),
  );

  useEffect(() => {
    return () => {
      cleanupPreviewAbortRef.current?.abort();
      cleanupPreviewAbortRef.current = null;
    };
  }, []);

  const loadCleanupCatalog = async (
    retentionHours: LogRetentionHours,
    options?: { preserveNonLogSelection?: boolean },
  ) => {
    if (typeof fetch !== 'function') return;
    cleanupPreviewAbortRef.current?.abort();
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    cleanupPreviewAbortRef.current = controller;
    setCleanupLoading(true);
    setCleanupLoadError(null);
    try {
      const url = withBaseOpsPath(
        `/api/research/operations/storage?include_items=true&min_log_age_hours=${retentionHours}`,
      );
      const res = await fetch(url, {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(controller ? { signal: controller.signal } : {}),
      });
      if (controller?.signal.aborted) return;
      if (!res.ok) {
        setCleanupLoadError(`加载可清理清单失败（HTTP ${res.status}）`);
        return;
      }
      const body = (await res.json().catch(() => null)) as {
        cleanup_groups?: CleanupGroupEntry[];
      } | null;
      if (controller?.signal.aborted) return;
      const groups = Array.isArray(body?.cleanup_groups) ? body.cleanup_groups : [];
      setCleanupGroups(groups);
      if (options?.preserveNonLogSelection) {
        const validIdsByGroup = new Map(
          groups.map((g) => [g.id, new Set(g.items.map((entry) => entry.id))]),
        );
        setSelectedCategories((prev) => {
          const next = { ...prev };
          for (const g of groups) {
            if (g.item_count <= 0) {
              next[g.id] = false;
            }
          }
          const oldLogsGroup = groups.find((g) => g.id === 'old_logs');
          if (oldLogsGroup) {
            next.old_logs = Boolean(oldLogsGroup.default_selected && oldLogsGroup.item_count > 0);
          }
          return next;
        });
        setSelectedItemsByGroup((prev) => {
          const next: Record<string, Record<string, boolean>> = {};
          for (const [gid, pickedMap] of Object.entries(prev)) {
            if (gid === 'old_logs') continue;
            const validIds = validIdsByGroup.get(gid as CleanableCategoryId);
            if (!validIds) continue;
            const pruned: Record<string, boolean> = {};
            for (const [itemId, checked] of Object.entries(pickedMap)) {
              if (checked && validIds.has(itemId)) {
                pruned[itemId] = true;
              }
            }
            if (Object.keys(pruned).length > 0) {
              next[gid] = pruned;
            }
          }
          return next;
        });
      } else {
        const nextCats: Record<string, boolean> = {};
        for (const group of groups) {
          nextCats[group.id] = Boolean(group.default_selected && group.item_count > 0);
        }
        setSelectedCategories(nextCats);
        setSelectedItemsByGroup({});
      }
    } catch {
      if (!controller?.signal.aborted) {
        setCleanupLoadError('加载可清理清单失败，请稍后重试。');
      }
    } finally {
      if (cleanupPreviewAbortRef.current === controller) {
        cleanupPreviewAbortRef.current = null;
      }
      if (!controller?.signal.aborted) {
        setCleanupLoading(false);
      }
    }
  };

  const handleOpenCleanupConfirm = async () => {
    if (cleanupConfirming) {
      cleanupPreviewAbortRef.current?.abort();
      cleanupPreviewAbortRef.current = null;
      setCleanupLoading(false);
      setCleanupConfirming(false);
      return;
    }
    setCleanupFeedback(null);
    setCleanupConfirming(true);
    await loadCleanupCatalog(logRetentionHours, { preserveNonLogSelection: false });
  };

  const handleRetentionChange = async (hours: LogRetentionHours) => {
    if (hours === logRetentionHours && cleanupGroups.length > 0) return;
    setLogRetentionHours(hours);
    await loadCleanupCatalog(hours, { preserveNonLogSelection: true });
  };

  const getGroupSelection = (group: CleanupGroupEntry) => {
    if (group.item_count <= 0) {
      return { mode: 'none' as const, items: 0, files: 0, bytes: 0 };
    }
    if (selectedCategories[group.id]) {
      return {
        mode: 'all' as const,
        items: group.item_count,
        files: group.files,
        bytes: group.bytes,
      };
    }
    const picked = selectedItemsByGroup[group.id] || {};
    let items = 0;
    let files = 0;
    let bytes = 0;
    for (const entry of group.items) {
      if (picked[entry.id]) {
        items += 1;
        files += entry.files;
        bytes += entry.bytes;
      }
    }
    if (items === 0) {
      return { mode: 'none' as const, items: 0, files: 0, bytes: 0 };
    }
    if (items === group.items.length && group.truncated_count === 0) {
      return {
        mode: 'all' as const,
        items: group.item_count,
        files: group.files,
        bytes: group.bytes,
      };
    }
    return { mode: 'partial' as const, items, files, bytes };
  };

  const handleToggleGroup = (group: CleanupGroupEntry) => {
    const state = getGroupSelection(group);
    const selectAll = state.mode !== 'all';
    setSelectedCategories((prev) => ({ ...prev, [group.id]: selectAll }));
    setSelectedItemsByGroup((prev) => {
      const next = { ...prev };
      delete next[group.id];
      return next;
    });
  };

  const handleToggleItem = (group: CleanupGroupEntry, itemId: string) => {
    if (selectedCategories[group.id]) {
      const nextMap: Record<string, boolean> = {};
      for (const entry of group.items) {
        if (entry.id !== itemId) nextMap[entry.id] = true;
      }
      setSelectedCategories((prev) => ({ ...prev, [group.id]: false }));
      setSelectedItemsByGroup((prev) => ({ ...prev, [group.id]: nextMap }));
      return;
    }
    const current = { ...(selectedItemsByGroup[group.id] || {}) };
    if (current[itemId]) {
      delete current[itemId];
    } else {
      current[itemId] = true;
    }
    const checkedCount = group.items.filter((entry) => current[entry.id]).length;
    if (checkedCount === group.items.length && group.truncated_count === 0) {
      setSelectedCategories((cats) => ({ ...cats, [group.id]: true }));
      setSelectedItemsByGroup((prev) => {
        const cleaned = { ...prev };
        delete cleaned[group.id];
        return cleaned;
      });
      return;
    }
    setSelectedItemsByGroup((prev) => ({ ...prev, [group.id]: current }));
  };

  const selectionSummary = cleanupGroups.reduce(
    (acc, group) => {
      const sel = getGroupSelection(group);
      acc.items += sel.items;
      acc.files += sel.files;
      acc.bytes += sel.bytes;
      acc.totalBytes += group.bytes;
      return acc;
    },
    { items: 0, files: 0, bytes: 0, totalBytes: 0 },
  );

  const handleApplyCleanupPreset = (preset: 'safe' | 'all' | 'none') => {
    const nextCats: Record<string, boolean> = {};
    for (const group of cleanupGroups) {
      if (group.item_count <= 0) {
        nextCats[group.id] = false;
      } else if (preset === 'all') {
        nextCats[group.id] = true;
      } else if (preset === 'safe') {
        nextCats[group.id] = Boolean(group.default_selected);
      } else {
        nextCats[group.id] = false;
      }
    }
    setSelectedCategories(nextCats);
    setSelectedItemsByGroup({});
  };

  const handleRunStorageCleanup = async () => {
    if (cleanupBusy || typeof fetch !== 'function') return;
    const categoriesToClean: CleanableCategoryId[] = [];
    const itemIdsToClean: string[] = [];
    for (const group of cleanupGroups) {
      if (group.item_count <= 0) continue;
      if (selectedCategories[group.id]) {
        categoriesToClean.push(group.id);
      } else {
        const picked = selectedItemsByGroup[group.id] || {};
        for (const entry of group.items) {
          if (picked[entry.id]) itemIdsToClean.push(entry.id);
        }
      }
    }
    if (categoriesToClean.length === 0 && itemIdsToClean.length === 0) {
      setCleanupFeedback({ tone: 'warning', text: '请先勾选至少一项要清理的内容。' });
      return;
    }
    setCleanupBusy(true);
    setCleanupFeedback(null);
    try {
      const res = await fetch(withBaseOpsPath('/api/research/operations/storage/cleanup'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({
          categories: categoriesToClean,
          item_ids: itemIdsToClean,
          min_log_age_hours: logRetentionHours,
          dry_run: false,
        }),
      });
      const body = (await res.json().catch(() => null)) as {
        ok?: boolean;
        reclaimed_bytes?: number;
        removed_files?: number;
        removed_items?: number;
        error?: { message?: string } | string;
        message?: string;
      } | null;
      if (!res.ok || !body?.ok) {
        const errMsg =
          (typeof body?.error === 'object' && body?.error?.message) ||
          (typeof body?.message === 'string' && body.message) ||
          `清理失败（HTTP ${res.status}）`;
        setCleanupFeedback({ tone: 'danger', text: errMsg });
        return;
      }
      const reclaimed = Number(body.reclaimed_bytes || 0);
      const removedFiles = Number(body.removed_files || 0);
      const summary =
        removedFiles > 0
          ? `已清理 ${removedFiles} 个文件，释放 ${formatStorageBytes(reclaimed)}。`
          : '所选项目均已不存在或受保护，未删除任何文件。';
      setCleanupFeedback({ tone: 'success', text: summary });
      notifyToast(summary, { tone: 'success' });
      setCleanupConfirming(false);
      setCleanupGroups([]);
      setSelectedCategories({});
      setSelectedItemsByGroup({});
      props.onRefresh?.();
    } catch (err) {
      setCleanupFeedback({
        tone: 'danger',
        text: err instanceof Error ? err.message : '清理请求失败，请稍后重试。',
      });
    } finally {
      setCleanupBusy(false);
    }
  };

  useEffect(() => {
    const syncSnapshot = readAccountQuotaFromGlobal(accountProp);
    if (syncSnapshot) {
      setPersonalQuota(syncSnapshot);
    }
    const hasMultiuserContext = Boolean(
      (globalThis as { __RWB_ACCOUNT__?: unknown }).__RWB_ACCOUNT__,
    );
    if (!hasMultiuserContext || typeof fetch !== 'function') return;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    fetch(withBaseOpsPath('/api/server/me'), {
      credentials: 'same-origin',
      cache: 'no-store',
      ...(controller ? { signal: controller.signal } : {}),
    })
      .then((res) => (res.ok ? res.json().catch(() => null) : null))
      .then((payload) => {
        const next = readAccountQuotaFromGlobal(payload);
        if (next) setPersonalQuota(next);
      })
      .catch(() => {
        // Silent fallback to synchronous __RWB_ACCOUNT__ snapshot
      });
    return () => {
      controller?.abort();
    };
  }, [accountProp, data]);

  const sortedStorage = [...(data?.storage || [])].sort(
    (a, b) => parseStorageBytes(b.sizeLabel) - parseStorageBytes(a.sizeLabel),
  );
  const totalStorageBytes = sortedStorage.reduce(
    (sum, item) => sum + parseStorageBytes(item.sizeLabel),
    0,
  );
  const nonEmptyStorage = sortedStorage.filter((item) => parseStorageBytes(item.sizeLabel) > 0);
  const emptyStorageCount = sortedStorage.length - nonEmptyStorage.length;
  const visibleStorage = showEmptyDirs ? sortedStorage : nonEmptyStorage;

  const sourceItems = (data?.datahub.sources || []).map((item, idx) => ({
    ...item,
    count: parseSnapshotCount(item.snapshots),
    toneIndex: idx % 4,
  }));
  const totalSourceSnapshots = sourceItems.reduce((sum, item) => sum + item.count, 0);

  return (
    <div className="rwb-settings-stack rwb-sp-ops-editorial" data-operations-workspace="">
      <div className="rwb-sticky-page-head">
        <div className="rwb-sp-ops-topbar">
          {data && data.services.length > 0 ? (
            <div className="rwb-sp-ops-status-strip" aria-label="服务状态">
              {data.services.map((svc, idx) => (
                <Fragment key={svc.id}>
                  {idx > 0 ? <span className="rwb-sp-ops-sep" aria-hidden="true" /> : null}
                  <span className={`rwb-sp-ops-svc${svc.healthPassed ? '' : ' is-danger'}`}>
                    {!svc.healthPassed ? (
                      <span className="rwb-sp-dot is-danger" aria-hidden="true" />
                    ) : null}
                    <span className="rwb-sp-ops-svc-name">{svc.label}</span>
                    <span className="rwb-sp-ops-svc-port">:{svc.port}</span>
                    <span className="rwb-sp-ops-svc-state">
                      {!svc.healthPassed
                        ? '异常'
                        : svc.processRunning
                          ? '运行中'
                          : '健康 · 进程未确认'}
                    </span>
                  </span>
                </Fragment>
              ))}
            </div>
          ) : (
            <h2 className="rwb-sp-ops-sec-title">运行与用量</h2>
          )}
          <div className="rwb-sp-ops-header-right">
            {data?.lastSuccessfulCommunication ? (
              <span className="rwb-sp-ops-meta">最近通信 {data.lastSuccessfulCommunication}</span>
            ) : null}
            <RefreshButton
              size="sm"
              label="刷新"
              loadingLabel="刷新中…"
              loading={Boolean(props.loading)}
              disabled={Boolean(props.busy || props.loading)}
              data-operations-refresh=""
              data-refresh=""
              onClick={() => props.onRefresh?.()}
            />
          </div>
        </div>
      </div>

      {renderNoticeStack(props.notices, props.error, props.message)}

      {!data ? (
        <div className="rwb-sp-ops-empty">
          <p className="rwb-sp-ops-empty-title">
            {props.loading ? '正在读取运行指标…' : '暂无运行指标数据'}
          </p>
          <p className="rwb-sp-ops-empty-desc">
            点击右上角「刷新」获取服务健康、DataHub 与本地存储状态。
          </p>
        </div>
      ) : (
        <>
          <section className="rwb-sp-ops-section" aria-label="DataHub 与缓存">
            <div className="rwb-sp-ops-sec-head">
              <h2 className="rwb-sp-ops-sec-title">DataHub 与缓存</h2>
              <div className="rwb-sp-ops-range-tabs" role="group" aria-label="统计范围">
                {(
                  [
                    ['today', '今天'],
                    ['7d', '7 天'],
                    ['30d', '30 天'],
                  ] as const
                ).map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    className={`rwb-sp-ops-range-btn${range === id ? ' is-active' : ''}`}
                    data-operations-range={id}
                    aria-pressed={range === id}
                    onClick={() => props.onOperationsRangeChange?.(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            <div className="rwb-sp-ops-stats">
              <div className="rwb-sp-ops-stat">
                <span className="rwb-sp-ops-stat-label">查询调用</span>
                <strong className="rwb-sp-ops-stat-val">{data.datahub.calls}</strong>
              </div>
              <div className="rwb-sp-ops-stat">
                <span className="rwb-sp-ops-stat-label">快照数</span>
                <strong className="rwb-sp-ops-stat-val">{data.datahub.snapshotsCount}</strong>
              </div>
              <div className="rwb-sp-ops-stat">
                <span className="rwb-sp-ops-stat-label">返回行数</span>
                <strong className="rwb-sp-ops-stat-val">{data.datahub.snapshotRows}</strong>
              </div>
              <div className="rwb-sp-ops-stat">
                <span className="rwb-sp-ops-stat-label">快照体积</span>
                <strong className="rwb-sp-ops-stat-val">{data.datahub.snapshotBytes}</strong>
              </div>
            </div>

            {sourceItems.length > 0 ? (
              <div className="rwb-sp-ops-dist-block">
                {totalSourceSnapshots > 0 ? (
                  <div className="rwb-sp-ops-dist-bar" aria-hidden="true">
                    {sourceItems.map((item) => {
                      const pct = Math.max(
                        2,
                        Math.round((item.count / totalSourceSnapshots) * 1000) / 10,
                      );
                      return (
                        <div
                          key={item.source}
                          className={`rwb-sp-ops-dist-seg is-tone-${item.toneIndex}`}
                          style={{ width: `${pct}%` }}
                        />
                      );
                    })}
                  </div>
                ) : null}
                <div className="rwb-sp-ops-legend">
                  {sourceItems.map((item) => (
                    <span key={item.source} className="rwb-sp-ops-legend-item">
                      <span
                        className={`rwb-sp-ops-legend-dot is-tone-${item.toneIndex}`}
                        aria-hidden="true"
                      />
                      <span className="rwb-sp-ops-legend-name">{item.source}</span>
                      <span className="rwb-sp-ops-legend-meta">
                        {totalSourceSnapshots > 0 && item.count > 0
                          ? `${item.count} · ${formatSharePct(item.count, totalSourceSnapshots)}`
                          : item.snapshots}
                      </span>
                    </span>
                  ))}
                </div>
              </div>
            ) : null}

            {data.datahub.recentErrors.length > 0 ? (
              <div className="rwb-sp-ops-err-block">
                <button
                  type="button"
                  className="rwb-sp-ops-err-trigger"
                  aria-expanded={errorsExpanded}
                  onClick={() => setErrorsExpanded((prev) => !prev)}
                >
                  <span className="rwb-sp-ops-err-left">
                    <span className="rwb-sp-dot is-danger" aria-hidden="true" />
                    <span className="rwb-sp-ops-err-title">最近失败记录</span>
                    <span className="rwb-sp-ops-err-sub">
                      {data.datahub.recentErrors.length} 条 · 脱敏错误码
                    </span>
                  </span>
                  <span className="rwb-sp-ops-err-toggle">
                    <span>{errorsExpanded ? '收起' : '展开'}</span>
                    <ShellIcon
                      name="chevronDown"
                      className={`rwb-sp-collapsible-chevron${errorsExpanded ? ' is-rotated' : ''}`}
                    />
                  </span>
                </button>
                {errorsExpanded ? (
                  <div className="rwb-sp-ops-err-list">
                    {data.datahub.recentErrors.map((errItem, idx) => (
                      <div key={`${errItem.capability}-${idx}`} className="rwb-sp-ops-err-row">
                        <span className="rwb-sp-ops-err-cap">
                          {errItem.capability}
                          <span className="rwb-sp-ops-err-src">
                            {' '}
                            · {errItem.source || '未知来源'}
                          </span>
                        </span>
                        <span className="rwb-sp-ops-err-right">
                          {errItem.at ? (
                            <span className="rwb-sp-ops-err-time">
                              {formatCleanupTime(errItem.at)}
                            </span>
                          ) : null}
                          <span className="rwb-sp-ops-err-code">{errItem.failureCode}</span>
                        </span>
                      </div>
                    ))}
                  </div>
                ) : null}
              </div>
            ) : null}
          </section>

          <section className="rwb-sp-ops-section" aria-label="本地存储占用">
            <div className="rwb-sp-ops-sec-head">
              <h2 className="rwb-sp-ops-sec-title">
                本地存储占用
                {totalStorageBytes > 0 ? (
                  <span className="rwb-sp-ops-sec-sub">
                    {formatStorageBytes(totalStorageBytes)}
                  </span>
                ) : null}
              </h2>
              <div className="rwb-sp-ops-sec-actions">
                <Button
                  size="sm"
                  variant="secondary"
                  pressed={cleanupConfirming}
                  aria-expanded={cleanupConfirming}
                  data-ops-storage-cleanup-trigger=""
                  disabled={cleanupBusy}
                  onClick={() => void handleOpenCleanupConfirm()}
                >
                  选择清理
                </Button>
                {emptyStorageCount > 0 ? (
                  <button
                    type="button"
                    className="rwb-sp-ds-group-toggle"
                    onClick={() => setShowEmptyDirs((prev) => !prev)}
                  >
                    {showEmptyDirs ? '隐藏空目录' : `显示 ${emptyStorageCount} 个空目录`}
                  </button>
                ) : null}
              </div>
            </div>

            {cleanupConfirming ? (
              <div className="rwb-ops-cleanup-panel" data-ops-storage-cleanup-confirm="">
                <div className="rwb-ops-cleanup-panel-head">
                  <div className="rwb-ops-cleanup-panel-copy">
                    <strong className="rwb-ops-cleanup-panel-title">选择要清理的内容</strong>
                    <span className="rwb-ops-cleanup-panel-sub">
                      模板、版本、活跃日志与 DSH 源码始终只读保护
                    </span>
                  </div>
                  <div
                    className="rwb-sp-ops-range-tabs rwb-ops-cleanup-age-tabs"
                    role="group"
                    aria-label="历史日志保留阈值"
                  >
                    {(
                      [
                        [24, '24h 前日志'],
                        [168, '7 天前'],
                        [720, '30 天前'],
                      ] as const
                    ).map(([hours, label]) => (
                      <button
                        key={hours}
                        type="button"
                        className={`rwb-sp-ops-range-btn${logRetentionHours === hours ? ' is-active' : ''}`}
                        data-cleanup-log-age={hours}
                        aria-pressed={logRetentionHours === hours}
                        disabled={cleanupLoading || cleanupBusy}
                        onClick={() => void handleRetentionChange(hours)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>

                {!cleanupLoadError && cleanupGroups.length > 0 ? (
                  <div className="rwb-ops-cleanup-toolbar">
                    <div className="rwb-ops-cleanup-toolbar-row">
                      <div className="rwb-ops-cleanup-presets" role="group" aria-label="快捷选择">
                        <button
                          type="button"
                          className="rwb-ops-cleanup-link-btn"
                          disabled={cleanupBusy}
                          data-cleanup-preset="safe"
                          onClick={() => handleApplyCleanupPreset('safe')}
                        >
                          仅选安全项
                        </button>
                        <button
                          type="button"
                          className="rwb-ops-cleanup-link-btn"
                          disabled={cleanupBusy}
                          data-cleanup-preset="all"
                          onClick={() => handleApplyCleanupPreset('all')}
                        >
                          全选
                        </button>
                        <button
                          type="button"
                          className="rwb-ops-cleanup-link-btn"
                          disabled={cleanupBusy}
                          data-cleanup-preset="none"
                          onClick={() => handleApplyCleanupPreset('none')}
                        >
                          清空
                        </button>
                      </div>
                      <span className="rwb-ops-cleanup-meter-label">
                        已选占比{' '}
                        {selectionSummary.totalBytes > 0
                          ? Math.min(
                              100,
                              Math.round(
                                (selectionSummary.bytes / selectionSummary.totalBytes) * 100,
                              ),
                            )
                          : 0}
                        %（总可清理 {formatStorageBytes(selectionSummary.totalBytes)}）
                      </span>
                    </div>
                    <div className="rwb-ops-cleanup-meter" aria-hidden="true">
                      <div
                        className="rwb-ops-cleanup-meter-fill"
                        style={{
                          width: `${
                            selectionSummary.totalBytes > 0
                              ? Math.min(
                                  100,
                                  Math.round(
                                    (selectionSummary.bytes / selectionSummary.totalBytes) * 100,
                                  ),
                                )
                              : 0
                          }%`,
                        }}
                      />
                    </div>
                  </div>
                ) : null}

                {cleanupLoadError ? (
                  <StatusBanner
                    tone="danger"
                    actions={
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => void loadCleanupCatalog(logRetentionHours)}
                      >
                        重试
                      </Button>
                    }
                  >
                    {cleanupLoadError}
                  </StatusBanner>
                ) : cleanupLoading && cleanupGroups.length === 0 ? (
                  <div className="rwb-ops-cleanup-skel" aria-busy="true" aria-label="正在扫描可清理项">
                    <span className="rwb-skel-bar" />
                    <span className="rwb-skel-bar" />
                    <span className="rwb-skel-bar" />
                  </div>
                ) : (
                  (() => {
                    const nonEmptyGroups = cleanupGroups.filter((g) => g.item_count > 0);
                    if (nonEmptyGroups.length === 0) {
                      return (
                        <p className="rwb-ops-cleanup-empty">
                          当前阈值下没有可清理的缓存、历史日志或旧产物。
                        </p>
                      );
                    }
                    const safeGroups = nonEmptyGroups.filter((g) => g.risk === 'safe');
                    const cautionGroups = nonEmptyGroups.filter((g) => g.risk !== 'safe');
                    const sections = [
                      ...(safeGroups.length > 0
                        ? [
                            {
                              key: 'safe',
                              title: '可安全清理',
                              hint: '可再生缓存与过期日志，清理不影响业务数据',
                              groups: safeGroups,
                            },
                          ]
                        : []),
                      ...(cautionGroups.length > 0
                        ? [
                            {
                              key: 'caution',
                              title: '历史产物（按需勾选）',
                              hint: '默认不勾选；仅删历史运行记录/快照，保留模板与版本',
                              groups: cautionGroups,
                            },
                          ]
                        : []),
                    ];

                    return (
                      <div className="rwb-ops-cleanup-sections" data-cleanup-groups="">
                        {sections.map((section) => (
                          <div key={section.key} className="rwb-ops-cleanup-section">
                            <div className="rwb-ops-cleanup-section-head">
                              <span className="rwb-ops-cleanup-section-title">{section.title}</span>
                              <span className="rwb-ops-cleanup-section-hint">{section.hint}</span>
                            </div>
                            <div className="rwb-ops-cleanup-groups">
                              {section.groups.map((group) => {
                                const sel = getGroupSelection(group);
                                const isExpanded = Boolean(expandedGroups[group.id]);
                                const rawFilter = groupFilters[group.id] || '';
                                const filterQuery = rawFilter.trim().toLowerCase();
                                const filteredItems = filterQuery
                                  ? group.items.filter(
                                      (item) =>
                                        item.label.toLowerCase().includes(filterQuery) ||
                                        (item.meta || '').toLowerCase().includes(filterQuery),
                                    )
                                  : group.items;
                                return (
                                  <div
                                    key={group.id}
                                    className={`rwb-ops-cleanup-group${isExpanded ? ' is-expanded' : ''}`}
                                    data-cleanup-group={group.id}
                                  >
                                    <div className="rwb-ops-cleanup-group-head">
                                      <label className="rwb-ops-cleanup-group-left">
                                        <TriCheckbox
                                          checked={sel.mode === 'all'}
                                          indeterminate={sel.mode === 'partial'}
                                          disabled={cleanupBusy}
                                          ariaLabel={`选择${group.name}`}
                                          dataAttr={group.id}
                                          onChange={() => handleToggleGroup(group)}
                                        />
                                        <span className="rwb-ops-cleanup-group-copy">
                                          <span className="rwb-ops-cleanup-group-title-row">
                                            <span className="rwb-ops-cleanup-group-name">
                                              {group.name}
                                            </span>
                                            <span
                                              className={`rwb-ops-cleanup-group-count${sel.mode === 'partial' ? ' is-partial' : ''}`}
                                            >
                                              {sel.mode === 'partial'
                                                ? `已选 ${sel.items} / ${group.item_count} 项`
                                                : `${group.item_count} 项`}
                                            </span>
                                          </span>
                                          <span className="rwb-ops-cleanup-group-desc">
                                            {group.description}
                                            {group.skipped_active_logs > 0
                                              ? `（已跳过 ${group.skipped_active_logs} 个活跃日志）`
                                              : ''}
                                          </span>
                                        </span>
                                      </label>
                                      <div className="rwb-ops-cleanup-group-right">
                                        <span className="rwb-ops-cleanup-size">
                                          {formatStorageBytes(group.bytes)}
                                        </span>
                                        <button
                                          type="button"
                                          className="rwb-ops-cleanup-expand-btn"
                                          aria-expanded={isExpanded}
                                          data-cleanup-expand={group.id}
                                          onClick={() =>
                                            setExpandedGroups((prev) => ({
                                              ...prev,
                                              [group.id]: !prev[group.id],
                                            }))
                                          }
                                        >
                                          <span>{isExpanded ? '收起' : '明细'}</span>
                                          <ShellIcon
                                            name="chevronDown"
                                            className={`rwb-sp-collapsible-chevron${isExpanded ? ' is-rotated' : ''}`}
                                          />
                                        </button>
                                      </div>
                                    </div>

                                    {isExpanded ? (
                                      <div
                                        className="rwb-ops-cleanup-items"
                                        data-cleanup-items={group.id}
                                      >
                                        <div className="rwb-ops-cleanup-items-bar">
                                          {group.items.length > 5 ? (
                                            <div className="rwb-ops-cleanup-filter-wrap">
                                              <input
                                                type="search"
                                                className="rwb-ops-cleanup-filter"
                                                placeholder="筛选文件名或目录…"
                                                aria-label={`筛选${group.name}`}
                                                value={rawFilter}
                                                onChange={(e) =>
                                                  setGroupFilters((prev) => ({
                                                    ...prev,
                                                    [group.id]: e.currentTarget.value,
                                                  }))
                                                }
                                              />
                                              {rawFilter ? (
                                                <button
                                                  type="button"
                                                  className="rwb-ops-cleanup-filter-clear"
                                                  aria-label="清空筛选"
                                                  onClick={() =>
                                                    setGroupFilters((prev) => ({
                                                      ...prev,
                                                      [group.id]: '',
                                                    }))
                                                  }
                                                >
                                                  <ShellIcon name="close" />
                                                </button>
                                              ) : null}
                                            </div>
                                          ) : (
                                            <span className="rwb-ops-cleanup-items-hint">
                                              按占用体积从大到小排序
                                            </span>
                                          )}
                                          <div className="rwb-ops-cleanup-items-ops">
                                            <button
                                              type="button"
                                              className="rwb-ops-cleanup-link-btn"
                                              disabled={cleanupBusy}
                                              onClick={() => {
                                                setSelectedCategories((prev) => ({
                                                  ...prev,
                                                  [group.id]: true,
                                                }));
                                                setSelectedItemsByGroup((prev) => {
                                                  const next = { ...prev };
                                                  delete next[group.id];
                                                  return next;
                                                });
                                              }}
                                            >
                                              全选本类
                                            </button>
                                            <button
                                              type="button"
                                              className="rwb-ops-cleanup-link-btn"
                                              disabled={cleanupBusy}
                                              onClick={() => {
                                                setSelectedCategories((prev) => ({
                                                  ...prev,
                                                  [group.id]: false,
                                                }));
                                                setSelectedItemsByGroup((prev) => {
                                                  const next = { ...prev };
                                                  delete next[group.id];
                                                  return next;
                                                });
                                              }}
                                            >
                                              清空
                                            </button>
                                          </div>
                                        </div>

                                        {filteredItems.length === 0 ? (
                                          <p className="rwb-ops-cleanup-empty">无匹配文件。</p>
                                        ) : (
                                          <div className="rwb-ops-cleanup-item-list">
                                            {filteredItems.map((entry) => {
                                              const itemChecked = Boolean(
                                                selectedCategories[group.id] ||
                                                  selectedItemsByGroup[group.id]?.[entry.id],
                                              );
                                              const sharePct =
                                                group.bytes > 0
                                                  ? Math.round((entry.bytes / group.bytes) * 100)
                                                  : 0;
                                              return (
                                                <label
                                                  key={entry.id}
                                                  className={`rwb-ops-cleanup-item-row${itemChecked ? ' is-checked' : ''}`}
                                                  data-cleanup-item={entry.id}
                                                >
                                                  <input
                                                    type="checkbox"
                                                    className="rwb-ops-cleanup-check"
                                                    checked={itemChecked}
                                                    disabled={cleanupBusy}
                                                    onChange={() =>
                                                      handleToggleItem(group, entry.id)
                                                    }
                                                  />
                                                  <span className="rwb-ops-cleanup-item-copy">
                                                    <span
                                                      className="rwb-ops-cleanup-item-name"
                                                      data-tooltip={entry.label}
                                                    >
                                                      {entry.label}
                                                    </span>
                                                    <span className="rwb-ops-cleanup-item-meta">
                                                      {entry.meta ? `${entry.meta} · ` : ''}
                                                      {formatCleanupTime(entry.modified_at)}
                                                    </span>
                                                    {sharePct >= 5 ? (
                                                      <span
                                                        className="rwb-ops-cleanup-item-bar"
                                                        aria-hidden="true"
                                                      >
                                                        <span
                                                          className="rwb-ops-cleanup-item-bar-fill"
                                                          style={{
                                                            width: `${Math.min(100, sharePct)}%`,
                                                          }}
                                                        />
                                                      </span>
                                                    ) : null}
                                                  </span>
                                                  <span className="rwb-ops-cleanup-item-metrics">
                                                    {sharePct >= 1 ? (
                                                      <span className="rwb-ops-cleanup-item-pct">
                                                        {sharePct}%
                                                      </span>
                                                    ) : null}
                                                    <span className="rwb-ops-cleanup-size">
                                                      {formatStorageBytes(entry.bytes)}
                                                    </span>
                                                  </span>
                                                </label>
                                              );
                                            })}
                                          </div>
                                        )}

                                        {group.truncated_count > 0 ? (
                                          <p className="rwb-ops-cleanup-truncated">
                                            列表按体积展示前 {group.items.length} 项；勾选上方「
                                            {group.name}」复选框可一次清理全部 {group.item_count}{' '}
                                            项。
                                          </p>
                                        ) : null}
                                      </div>
                                    ) : null}
                                  </div>
                                );
                              })}
                            </div>
                          </div>
                        ))}
                      </div>
                    );
                  })()
                )}

                <div className="rwb-ops-cleanup-foot">
                  <div className="rwb-ops-cleanup-summary-stack" data-cleanup-summary="">
                    {selectionSummary.items > 0 ? (
                      <>
                        <span className="rwb-ops-cleanup-summary-lead">
                          预计释放 {formatStorageBytes(selectionSummary.bytes)}
                        </span>
                        <span className="rwb-ops-cleanup-summary-sub">
                          已选 {selectionSummary.items} 项 · {selectionSummary.files} 个文件
                        </span>
                      </>
                    ) : (
                      <span className="rwb-ops-cleanup-summary-sub">未选择任何清理项</span>
                    )}
                  </div>
                  <div className="rwb-ops-cleanup-foot-actions">
                    <button
                      type="button"
                      className="rwb-ops-cleanup-icon-btn"
                      aria-label="取消"
                      data-tooltip="取消"
                      disabled={cleanupBusy}
                      onClick={() => {
                        cleanupPreviewAbortRef.current?.abort();
                        cleanupPreviewAbortRef.current = null;
                        setCleanupLoading(false);
                        setCleanupConfirming(false);
                      }}
                    >
                      <ShellIcon name="close" />
                    </button>
                    <button
                      type="button"
                      className="rwb-ops-cleanup-icon-btn is-danger"
                      aria-label={cleanupBusy ? '正在清理…' : '清理所选'}
                      data-tooltip={cleanupBusy ? '正在清理…' : '清理所选'}
                      aria-busy={cleanupBusy || undefined}
                      disabled={cleanupBusy || cleanupLoading || selectionSummary.items === 0}
                      data-ops-storage-cleanup-confirm-btn=""
                      onClick={() => void handleRunStorageCleanup()}
                    >
                      <ShellIcon
                        name={cleanupBusy ? 'spinner' : 'trash'}
                        className={cleanupBusy ? 'rwb-ops-cleanup-spin' : undefined}
                      />
                    </button>
                  </div>
                </div>
              </div>
            ) : null}

            {cleanupFeedback ? (
              <StatusBanner tone={cleanupFeedback.tone} onDismiss={() => setCleanupFeedback(null)}>
                {cleanupFeedback.text}
              </StatusBanner>
            ) : null}

            {personalQuota ? (
              personalQuota.isPrimary ? (
                <div className="rwb-ops-quota-row" data-ops-personal-quota="primary">
                  <div className="rwb-ops-quota-head">
                    <span className="rwb-ops-quota-label">宿主常驻存储（主账号）</span>
                    <span className="rwb-ops-quota-value">
                      已用 {formatQuotaMb(personalQuota.usedBytes)} MB · 不受租户写配额限制
                    </span>
                  </div>
                </div>
              ) : (
                <>
                  {personalQuota.status === 'warning' ? (
                    <StatusBanner tone="warning">
                      个人空间配额接近上限（已用 {formatQuotaMb(personalQuota.usedBytes)} MB / 上限{' '}
                      {formatQuotaMb(personalQuota.quotaBytes)} MB），可点击上方「选择清理」释放旧缓存或历史产物。
                    </StatusBanner>
                  ) : personalQuota.status === 'exceeded' ? (
                    <StatusBanner tone="danger">
                      个人空间配额已满（已用 {formatQuotaMb(personalQuota.usedBytes)} MB / 上限{' '}
                      {formatQuotaMb(personalQuota.quotaBytes)} MB），新文件写入将受限，请点击「选择清理」或联系管理员扩容。
                    </StatusBanner>
                  ) : null}
                  <div className="rwb-ops-quota-row" data-ops-personal-quota="">
                    <div className="rwb-ops-quota-head">
                      <span className="rwb-ops-quota-label">个人空间配额</span>
                      <span className="rwb-ops-quota-value">
                        已用 {formatQuotaMb(personalQuota.usedBytes)} MB / 上限{' '}
                        {formatQuotaMb(personalQuota.quotaBytes)} MB
                      </span>
                    </div>
                    <div className="rwb-ops-quota-track" aria-hidden="true">
                      <div
                        className="rwb-ops-quota-fill"
                        data-tone={
                          personalQuota.status === 'exceeded'
                            ? 'danger'
                            : personalQuota.status === 'warning'
                              ? 'warning'
                              : 'normal'
                        }
                        style={{
                          width: `${Math.min(
                            100,
                            Math.max(
                              0,
                              Math.round(
                                (personalQuota.usedBytes / personalQuota.quotaBytes) * 100,
                              ),
                            ),
                          )}%`,
                        }}
                      />
                    </div>
                  </div>
                </>
              )
            ) : null}

            {totalStorageBytes > 0 && nonEmptyStorage.length > 0 ? (
              <div className="rwb-sp-ops-dist-bar" aria-hidden="true">
                {nonEmptyStorage.map((item, idx) => {
                  const bytes = parseStorageBytes(item.sizeLabel);
                  const pct = Math.max(1.5, Math.round((bytes / totalStorageBytes) * 1000) / 10);
                  return (
                    <div
                      key={item.name}
                      className={`rwb-sp-ops-dist-seg is-tone-${idx % 4}`}
                      style={{ width: `${pct}%` }}
                    />
                  );
                })}
              </div>
            ) : null}

            {visibleStorage.length ? (
              <div className="rwb-sp-ops-storage-list">
                {visibleStorage.map((item, idx) => {
                  const bytes = parseStorageBytes(item.sizeLabel);
                  const toneIndex = bytes > 0 ? idx % 4 : 3;
                  return (
                    <div key={item.name} className="rwb-sp-ops-storage-row">
                      <div className="rwb-sp-ops-storage-left">
                        <span
                          className={`rwb-sp-ops-legend-dot is-tone-${toneIndex}`}
                          aria-hidden="true"
                        />
                        <div className="rwb-sp-ops-storage-copy">
                          <span className="rwb-sp-ops-storage-name">{item.name}</span>
                          <span className="rwb-sp-ops-storage-meta">
                            · {item.files} · 最近 24h {item.last24hLabel}
                          </span>
                        </div>
                      </div>
                      <div className="rwb-sp-ops-storage-right">
                        <span className="rwb-sp-ops-storage-pct">
                          {formatSharePct(bytes, totalStorageBytes)}
                        </span>
                        <span className="rwb-sp-ops-size">{item.sizeLabel}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <p className="rwb-sp-ops-empty-desc">暂无本地存储数据。</p>
            )}
          </section>
        </>
      )}
    </div>
  );
}

export function OperationsWorkspace(props: OperationsWorkspaceProps) {
  const isClawViews = props.section === 'claw-views';

  // CRITICAL: When section === 'claw-views', root MUST emit data-rwb-react-claw-views="true"
  // and MUST NEVER emit any FinGPT workspace marker attribute.
  return (
    <section
      className="rwb-ops-workspace"
      data-rwb-react-claw-views={isClawViews ? 'true' : undefined}
      data-rwb-react-operations={!isClawViews ? 'true' : undefined}
      data-ops-section={props.section}
    >
      {isClawViews ? (
        <ClawViewsSection props={props} />
      ) : props.section === 'research-bots' ? (
        <ResearchBotsSection props={props} />
      ) : (
        <OperationsSection props={props} />
      )}
    </section>
  );
}
