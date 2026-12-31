import React, { useEffect, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  RefreshButton,
  Select,
  StateView,
  StatusBanner,
} from './components';
import { ResearchDrafts, currentHash, subscribe } from './ResearchDrafts';
import { ResearchRsi } from './ResearchRsi';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import type {
  OperationsWorkspaceProps,
  ResearchBotDraftModel,
} from './workspace-types';
import { BOT_AVATARS, renderNoticeStack } from './operations/shared';
import {
  formatStorageBytes,
  parseStorageBytes,
} from './operations/storage-utils';
import {
  ResearchBotCoreFields,
  ResearchBotHistorySection,
  ResearchBotLatestResult,
} from './operations/ResearchBotPanels';
import {
  ClawScheduleRunsList,
  ClawScheduleTableRows,
  ClawSkillsList,
} from './operations/ClawSchedulesPanels';
import {
  ClawProjectDatasetsSection,
  ClawProjectFilesSection,
  ClawProjectHeaderActions,
  ClawProjectSessionsList,
} from './operations/ClawProjectPanels';
import { useStorageCleanup } from './operations/useStorageCleanup';
import { StorageCleanupPanel } from './operations/StorageCleanupPanel';
import {
  OperationsDataHubBody,
  OperationsPersonalQuota,
  OperationsServicesStrip,
  OperationsStorageList,
} from './operations/OperationsPanels';
import './styles/phase3-ops-overlays.css';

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
            <ResearchBotCoreFields
              draftState={draftState}
              busy={Boolean(props.busy)}
              modelOptions={modelOptions}
              onUpdateDraft={updateDraft}
            />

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
                  <ResearchBotLatestResult latestRun={item.latestRun} />
                </article>
              );
            })}
          </div>
        </section>
      ) : null}

      {history ? (
        <ResearchBotHistorySection
          history={history}
          onClose={props.onBotCloseHistory}
          onOlder={props.onBotOlderHistory}
        />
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
                <ClawScheduleTableRows
                  automations={automations}
                  busy={busy}
                  onAction={props.onClawScheduleAction}
                />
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
          <ClawScheduleRunsList
            runs={runs}
            filteredRuns={filteredRuns}
            onClearFilter={() => setRunFilter('')}
          />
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
            <ClawSkillsList
              filteredCapabilities={filteredCapabilities}
              onClearFilter={() => setSkillFilter('')}
              onSkillShortcut={props.onClawSkillShortcut}
            />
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

  const filesCount = detail?.files.length ?? 0;
  const datasetsCount = detail?.datasets.length ?? 0;

  return (
    <div className="rwb-ops-stack rwb-sp-ops-editorial rwb-projects-v3" data-claw-projects="">
      <header className="rwb-projects-v3-head">
        <div className="rwb-projects-v3-title-group">
          <div className="rwb-projects-v3-title-row">
            <h1>项目工作区</h1>
            <span className="rwb-projects-v3-sep" aria-hidden="true">/</span>
            <Select
              id="claw-project-select"
              aria-label="切换研究项目"
              className="rwb-projects-v3-select"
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
            {claw.projects.length > 3 ? (
              <div className="rwb-ops-filter-box rwb-projects-v3-filter">
                <ShellIcon name="search" />
                <input
                  type="search"
                  data-claw-project-filter=""
                  aria-label="筛选项目"
                  placeholder="筛选项目…"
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
          <p className="rwb-projects-v3-meta">
            <span>{sessions.length} 会话</span>
            <span aria-hidden="true">·</span>
            <span>{filesCount} 资料</span>
            <span aria-hidden="true">·</span>
            <span>{datasetsCount} 快照</span>
          </p>
        </div>

        <ClawProjectHeaderActions
          detail={detail}
          busy={busy}
          loading={Boolean(props.loading)}
          newName={newName}
          renameName={renameName}
          onNewNameChange={setNewName}
          onRenameNameChange={setRenameName}
          onNewSession={props.onClawNewSession}
          onProjectCreate={props.onClawProjectCreate}
          onProjectRename={props.onClawProjectRename}
          onProjectArchive={props.onClawProjectArchive}
          onRefresh={props.onRefresh}
        />
      </header>

      {renderNoticeStack(props.notices, props.error, props.message)}

      {!detail ? (
        <StateView variant="loading" layout="detail" title="正在读取项目…">
          <p>正在获取项目下的会话、资料与产物列表。</p>
        </StateView>
      ) : (
        <div className="rwb-projects-v3-grid">
          <div className="rwb-projects-v3-primary">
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
              <ClawProjectSessionsList
                sessions={sessions}
                filteredSessions={filteredSessions}
                activeProjects={activeProjects}
                busy={busy}
                onClearFilter={() => setSessionFilter('')}
                onMoveSession={props.onClawMoveSession}
              />
            </section>

            {claw.mode === 'fingpt' && <ResearchDrafts key={selectedProjectId} entry="projects" />}
          </div>

          <aside className="rwb-projects-v3-secondary" aria-label="项目资料与快照">
            <ClawProjectFilesSection
              detail={detail}
              sessions={sessions}
              targetSession={targetSession}
              busy={busy}
              onTargetSessionChange={(val) => {
                setTargetSession(val);
                props.onClawReferenceTargetChange?.(val);
              }}
              onReferenceFile={props.onClawReferenceFile}
            />

            <ClawProjectDatasetsSection datasets={detail.datasets} mode={claw.mode} />
          </aside>
        </div>
      )}
    </div>
  );
}

function OperationsSection({ props }: { props: OperationsWorkspaceProps }) {
  const ops = props.operations;
  const range = ops?.range || '7d';
  const data = ops?.data || null;
  const [showEmptyDirs, setShowEmptyDirs] = useState(false);
  const cleanup = useStorageCleanup(props.onRefresh);
  const accountProp = (props as { account?: unknown }).account;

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

  return (
    <div className="rwb-settings-stack rwb-sp-ops-editorial" data-operations-workspace="">
      <div className="rwb-sticky-page-head">
        <div className="rwb-sp-ops-topbar">
          <OperationsServicesStrip services={data?.services || []} />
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

            <OperationsDataHubBody datahub={data.datahub} />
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
                  pressed={cleanup.cleanupConfirming}
                  aria-expanded={cleanup.cleanupConfirming}
                  data-ops-storage-cleanup-trigger=""
                  disabled={cleanup.cleanupBusy}
                  onClick={() => void cleanup.handleOpenCleanupConfirm()}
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

            {cleanup.cleanupConfirming ? <StorageCleanupPanel cleanup={cleanup} /> : null}

            {cleanup.cleanupFeedback ? (
              <StatusBanner
                tone={cleanup.cleanupFeedback.tone}
                onDismiss={() => cleanup.setCleanupFeedback(null)}
              >
                {cleanup.cleanupFeedback.text}
              </StatusBanner>
            ) : null}

            <OperationsPersonalQuota accountProp={accountProp} data={data} />

            <OperationsStorageList
              totalStorageBytes={totalStorageBytes}
              nonEmptyStorage={nonEmptyStorage}
              visibleStorage={visibleStorage}
            />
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
