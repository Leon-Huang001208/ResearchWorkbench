import React, { useEffect, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassCard,
  RefreshButton,
  Select,
  StateView,
  StatusBanner,
  type Tone,
} from './components';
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
    <div className="rwb-ops-stack" data-research-bots="">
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
        <GlassCard
          title={`${draftState.existingId ? '编辑' : '新建'} Research Bot`}
          subtitle="新建和编辑保存后均停用。开启监控或立即运行会使用所选模型。运行状态未知时请先检查历史。"
          actions={
            <Button
              variant="ghost"
              size="sm"
              data-bot-cancel=""
              disabled={Boolean(props.busy)}
              onClick={() => props.onBotCancel?.()}
            >
              关闭
            </Button>
          }
        >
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
              <Field id="bot-tools" label="批准的研究工具（不选择则不能取行情、检索网页或执行脚本）">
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

              <Field id="bot-skills" label="绑定已发布技能（最多12项，可多选）">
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
        </GlassCard>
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
      ) : (
        <div className="rwb-bot-grid">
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
              <GlassCard
                key={item.id}
                compact
                title={
                  <span className="rwb-bot-card-title">
                    <span className="rwb-bot-avatar" aria-hidden="true">
                      {avatarGlyph}
                    </span>
                    <span>{item.name}</span>
                  </span>
                }
                actions={
                  <Badge tone={item.enabled ? 'success' : 'neutral'}>
                    {item.enabled ? '监控已启用' : '已停用'}
                  </Badge>
                }
              >
                <p className="rwb-bot-objective">{item.objective || '尚未填写研究目标'}</p>
                <p className="muted small">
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
                  <p className="small">{item.latestRun.summary}</p>
                ) : null}
                {item.latestRun?.failureCode ? (
                  <StatusBanner tone="danger">
                    {item.latestRun.failureCode}；请检查原运行记录。
                  </StatusBanner>
                ) : null}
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
              </GlassCard>
            );
          })}
        </div>
      )}

      {history ? (
        <GlassCard
          title={`运行历史与来源 · ${history.botName}`}
          actions={
            <Button
              size="sm"
              variant="ghost"
              data-bot-close-history=""
              onClick={() => props.onBotCloseHistory?.()}
            >
              关闭
            </Button>
          }
        >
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
        </GlassCard>
      ) : null}
    </div>
  );
}

function ClawViewsSection({ props }: { props: OperationsWorkspaceProps }) {
  const claw = props.clawViews;
  const view = claw?.view || 'projects';
  const busy = Boolean(props.busy);
  const [newName, setNewName] = useState(claw?.newProjectName || '');
  const [renameName, setRenameName] = useState(claw?.renameValue || '');
  const [targetSession, setTargetSession] = useState(claw?.targetSessionId || '');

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
    return (
      <div className="rwb-ops-stack" data-claw-schedules="">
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

        {renderNoticeStack(props.notices, props.error, props.message)}

        <GlassCard title="已确认日程">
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
        </GlassCard>

        <GlassCard title="执行记录">
          {!runs.length ? (
            <p className="muted">尚无执行记录。</p>
          ) : (
            <div className="rwb-claw-runs" aria-label="日程运行记录">
              {runs.map((r) => {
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
        </GlassCard>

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
    return (
      <div className="rwb-ops-stack" data-claw-skills="">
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

        {renderNoticeStack(props.notices, props.error, props.message)}

        {!capabilities.length ? (
          <StateView variant="empty" title="当前没有可选能力">
            <p>可前往能力中心查看或发布研究技能与工作流。</p>
          </StateView>
        ) : (
          <div className="rwb-claw-file-grid">
            {capabilities.map((c) => (
              <GlassCard
                key={c.id}
                compact
                title={c.name}
                subtitle={c.description || '无描述'}
                actions={
                  <Button
                    size="sm"
                    data-skill-shortcut={c.id}
                    disabled={c.enabled === false}
                    onClick={() => props.onClawSkillShortcut?.(c.id)}
                  >
                    选择能力
                  </Button>
                }
              >
                <Badge tone={c.enabled !== false ? 'success' : 'neutral'}>
                  {c.enabled !== false ? '已启用' : '未启用'}
                </Badge>
              </GlassCard>
            ))}
          </div>
        )}
      </div>
    );
  }

  // Projects view (shared by #/claw?view=projects & #/fingpt?view=projects)
  const detail = claw.projectDetail;
  const activeProjects = claw.projects.filter((p) => !p.archived);
  const sessions = detail?.sessions || [];

  return (
    <div className="rwb-ops-stack" data-claw-projects="">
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

      {renderNoticeStack(props.notices, props.error, props.message)}

      <GlassCard title="项目切换与新建">
        <div className="rwb-claw-project-toolbar">
          <Field id="claw-project-select" label="项目">
            {(attrs) => (
              <Select
                {...attrs}
                data-claw-project-select=""
                disabled={busy}
                value={detail?.id || claw.projectId || 'default'}
                onChange={(e) => props.onClawProjectSelect?.(e.currentTarget.value)}
              >
                {claw.projects.map((p) => (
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
      </GlassCard>

      {!detail ? (
        <StateView variant="loading" layout="detail" title="正在读取项目…">
          <p>正在获取项目下的会话、资料与产物列表。</p>
        </StateView>
      ) : (
        <>
          <GlassCard
            title={`${detail.name}${detail.archived ? ' · 已归档' : ''}`}
            actions={
              !detail.archived ? (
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
              )
            }
          >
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
          </GlassCard>

          <GlassCard title="研究会话">
            {sessions.length ? (
              <div className="rwb-claw-file-grid">
                {sessions.map((s) => {
                  const safeSessionHref = sanitizeHref(s.href);
                  return (
                    <article key={s.id} className="rwb-claw-project-row">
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
            ) : (
              <p className="muted">项目内尚无会话。</p>
            )}
          </GlassCard>

          <GlassCard title="资料与产物">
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
                    <article key={f.id} className="rwb-claw-project-row">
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
          </GlassCard>

          <GlassCard title="数据资料快照">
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
          </GlassCard>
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

function OperationsSection({ props }: { props: OperationsWorkspaceProps }) {
  const ops = props.operations;
  const range = ops?.range || '7d';
  const data = ops?.data || null;
  const [errorsExpanded, setErrorsExpanded] = useState(false);
  const [showEmptyDirs, setShowEmptyDirs] = useState(false);

  const sortedStorage = [...(data?.storage || [])].sort(
    (a, b) => parseStorageBytes(b.sizeLabel) - parseStorageBytes(a.sizeLabel),
  );
  const totalStorageBytes = sortedStorage.reduce(
    (sum, item) => sum + parseStorageBytes(item.sizeLabel),
    0,
  );
  const maxStorageBytes = sortedStorage.length ? parseStorageBytes(sortedStorage[0].sizeLabel) : 0;
  const nonEmptyStorage = sortedStorage.filter((item) => parseStorageBytes(item.sizeLabel) > 0);
  const emptyStorageCount = sortedStorage.length - nonEmptyStorage.length;
  const visibleStorage = showEmptyDirs ? sortedStorage : nonEmptyStorage;

  return (
    <div className="rwb-settings-stack" data-operations-workspace="">
      {renderNoticeStack(props.notices, props.error, props.message)}

      {!data ? (
        <div className="rwb-sp-group">
          <div className="rwb-sp-group-header">
            <h2 className="rwb-sp-group-title">服务状态</h2>
            <RefreshButton
              size="sm"
              label="刷新指标"
              loadingLabel="刷新中…"
              loading={Boolean(props.loading)}
              disabled={Boolean(props.busy || props.loading)}
              data-operations-refresh=""
              data-refresh=""
              onClick={() => props.onRefresh?.()}
            />
          </div>
          <div className="rwb-sp-card">
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">{props.loading ? '读取运行指标中…' : '暂无指标数据'}</span>
                <span className="rwb-sp-row-desc">点击右上角「刷新指标」获取服务健康、DataHub 与存储状态。</span>
              </div>
            </div>
          </div>
        </div>
      ) : (
        <>
          <div className="rwb-sp-group">
            <div className="rwb-sp-group-header">
              <h2 className="rwb-sp-group-title">
                服务状态
                {data.services.length > 0 ? (
                  <span className="rwb-sp-group-count">{data.services.length}</span>
                ) : null}
              </h2>
              <div className="rwb-sp-ops-header-right">
                {data.lastSuccessfulCommunication ? (
                  <span className="rwb-sp-ops-meta">最近通信 {data.lastSuccessfulCommunication}</span>
                ) : null}
                <RefreshButton
                  size="sm"
                  label="刷新指标"
                  loadingLabel="刷新中…"
                  loading={Boolean(props.loading)}
                  disabled={Boolean(props.busy || props.loading)}
                  data-operations-refresh=""
                  data-refresh=""
                  onClick={() => props.onRefresh?.()}
                />
              </div>
            </div>
            <div className="rwb-sp-card">
              {data.services.length ? (
                <div className="rwb-sp-ops-svc-grid">
                  {data.services.map((svc) => (
                    <div key={svc.id} className="rwb-sp-ops-svc-cell">
                      <div className="rwb-sp-ds-left">
                        <span className="rwb-sp-ds-avatar" aria-hidden="true">
                          <ShellIcon
                            name={svc.id === 'web' ? 'globe' : 'cpu'}
                            className="rwb-sp-ds-svg-icon"
                          />
                        </span>
                        <div className="rwb-sp-row-copy">
                          <span className="rwb-sp-row-title">{svc.label}</span>
                          <span className="rwb-sp-row-desc">
                            {[
                              `端口 ${svc.port}`,
                              svc.processRunning ? '进程运行中' : '进程未确认',
                            ].join(' · ')}
                          </span>
                        </div>
                      </div>
                      <span
                        className={`rwb-sp-status-pill ${svc.healthPassed ? 'is-live' : 'is-danger'}`}
                      >
                        <span
                          className={`rwb-sp-dot ${svc.healthPassed ? 'is-live' : 'is-danger'}`}
                          aria-hidden="true"
                        />
                        <span>{svc.healthPassed ? '健康' : '异常'}</span>
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-desc">服务状态尚未读取。</span>
                  </div>
                </div>
              )}
            </div>
          </div>

          <div className="rwb-sp-group">
            <div className="rwb-sp-group-header">
              <h2 className="rwb-sp-group-title">DataHub 与缓存</h2>
              <div className="rwb-sp-seg-group" role="group" aria-label="统计范围">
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
                    className={`rwb-sp-seg-btn${range === id ? ' is-active' : ''}`}
                    data-operations-range={id}
                    aria-pressed={range === id}
                    onClick={() => props.onOperationsRangeChange?.(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <div className="rwb-sp-card">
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

              {data.datahub.sources.length > 0 ? (
                <div className="rwb-sp-chip-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">来源快照分布</span>
                  </div>
                  <div className="rwb-sp-ops-source-chips">
                    {data.datahub.sources.map((item) => (
                      <span key={item.source} className="rwb-sp-ops-source-chip">
                        <span>{item.source}</span>
                        <span className="rwb-sp-ops-source-count">{item.snapshots}</span>
                      </span>
                    ))}
                  </div>
                </div>
              ) : null}

              {data.datahub.recentErrors.length > 0 ? (
                <div className={`rwb-sp-ds-item${errorsExpanded ? ' is-open' : ''}`}>
                  <button
                    type="button"
                    className="rwb-sp-row rwb-sp-ds-row"
                    aria-expanded={errorsExpanded}
                    onClick={() => setErrorsExpanded((prev) => !prev)}
                  >
                    <div className="rwb-sp-row-copy">
                      <span className="rwb-sp-row-title">最近失败记录</span>
                      <span className="rwb-sp-row-desc">仅显示脱敏错误码与来源，点击展开查看。</span>
                    </div>
                    <div className="rwb-sp-ds-right">
                      <span className="rwb-sp-status-pill is-danger">
                        <span className="rwb-sp-dot is-danger" aria-hidden="true" />
                        <span>{data.datahub.recentErrors.length} 条</span>
                      </span>
                      <ShellIcon
                        name="chevronDown"
                        className={`rwb-sp-collapsible-chevron${errorsExpanded ? ' is-rotated' : ''}`}
                      />
                    </div>
                  </button>
                  {errorsExpanded ? (
                    <div className="rwb-sp-subpanel">
                      {data.datahub.recentErrors.map((errItem, idx) => (
                        <div key={`${errItem.capability}-${idx}`} className="rwb-sp-row">
                          <div className="rwb-sp-row-copy">
                            <span className="rwb-sp-row-title">{errItem.capability}</span>
                            <span className="rwb-sp-row-desc">{errItem.source || '未知来源'}</span>
                          </div>
                          <span className="rwb-sp-mp-model-tag">{errItem.failureCode}</span>
                        </div>
                      ))}
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          </div>

          <div className="rwb-sp-group">
            <div className="rwb-sp-group-header">
              <h2 className="rwb-sp-group-title">
                本地存储占用
                {totalStorageBytes > 0 ? (
                  <span className="rwb-sp-group-count">{formatStorageBytes(totalStorageBytes)}</span>
                ) : null}
              </h2>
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
            <div className="rwb-sp-card">
              {visibleStorage.length ? (
                visibleStorage.map((item) => {
                  const bytes = parseStorageBytes(item.sizeLabel);
                  const pct =
                    maxStorageBytes > 0 && bytes > 0
                      ? Math.max(4, Math.round((bytes / maxStorageBytes) * 100))
                      : 0;
                  return (
                    <div key={item.name} className="rwb-sp-ops-storage-row">
                      <div className="rwb-sp-ops-storage-top">
                        <div className="rwb-sp-row-copy">
                          <span className="rwb-sp-row-title">{item.name}</span>
                          <span className="rwb-sp-row-desc">
                            {item.files} · 最近 24h {item.last24hLabel}
                          </span>
                        </div>
                        <span className="rwb-sp-ops-size">{item.sizeLabel}</span>
                      </div>
                      {pct > 0 ? (
                        <div className="rwb-sp-ops-bar-track" aria-hidden="true">
                          <div className="rwb-sp-ops-bar-fill" style={{ width: `${pct}%` }} />
                        </div>
                      ) : null}
                    </div>
                  );
                })
              ) : (
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-desc">暂无本地存储数据。</span>
                  </div>
                </div>
              )}
            </div>
          </div>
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
