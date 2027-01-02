import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { Button, StateView, StatusBanner, notifyToast } from '../components';
import { ShellIcon } from '../icons';
import { sanitizeHref } from '../workspace-utils';
import {
  agentAvatarInitials,
  agentStatusMeta,
  fetchAgentMessages,
  formatClockTime,
  formatShortDate,
  resolveAvatarToneClass,
  sendAgentMessage,
  taskStatusMeta,
} from './api';
import type {
  InstituteAgent,
  InstituteMessage,
  InstituteMessageMetric,
  InstituteSection,
  InstituteTask,
  UpdateTaskPayload,
} from './types';

export interface InstituteChatViewProps {
  agents: InstituteAgent[];
  tasks: InstituteTask[];
  selectedAgentId: string;
  onSelectAgent: (agentId: string) => void;
  onNavigateSection: (section: InstituteSection) => void;
  onOpenCreateTask: (presetAgentId?: string) => void;
  onUpdateTask: (taskId: string, payload: UpdateTaskPayload) => Promise<void>;
  onWorkspaceMutated: () => Promise<void>;
  busy?: boolean;
}

function renderInlineFormatted(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  const re = /\*\*([^*]+)\*\*|`([^`]+)`/g;
  let last = 0;
  let idx = 0;
  let match: RegExpExecArray | null;
  while ((match = re.exec(text)) !== null) {
    if (match.index > last) parts.push(text.slice(last, match.index));
    if (match[1] !== undefined) {
      parts.push(<strong key={`b-${idx++}`}>{match[1]}</strong>);
    } else if (match[2] !== undefined) {
      parts.push(
        <code key={`c-${idx++}`} className="inst-inline-code">
          {match[2]}
        </code>,
      );
    }
    last = re.lastIndex;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

const DIVISION_ORDER = ['投委会', '总量研究', '产业研究', '独立制衡', '能力中枢'];

function divisionRank(division: string): number {
  const idx = DIVISION_ORDER.indexOf(division);
  return idx >= 0 ? idx : DIVISION_ORDER.length;
}

function quickPromptsForAgent(agent: InstituteAgent | null): string[] {
  if (!agent) {
    return ['梳理当前投研研究所的重点任务与红队审查结论'];
  }
  const id = agent.id.toLowerCase();
  if (id.includes('ficc') || id.includes('gold')) {
    return [
      '结合美联储利率路径与黄金 ETF 持仓，给出本周黄金配置观点',
      '复核 10 年期美债收益率与黄金背离窗口及风险阈值',
      '生成一份黄金与长久期国债的资产配置对比备忘',
    ];
  }
  if (id.includes('red_team')) {
    return [
      '对当前 Pilot A/B 样本外策略做一次过拟合与幸存者偏差审查',
      '核查锁仓 Vault 否决条件是否触发，并列出高危参数',
      '检查近期研究结论是否存在前视偏差或数据泄漏',
    ];
  }
  if (id.includes('quant')) {
    return [
      '汇报最新 Pilot A/B PIT 因子回测指标与样本外夏普表现',
      '对比中证红利与国家队宽基 ETF 资金流的拥挤度信号',
      '检查当前 Polars 因子管线的缺失值与 PIT 对齐状态',
    ];
  }
  if (id.includes('strategy') || id.includes('flow')) {
    return [
      '跟踪国家队 8 大宽基 ETF 最新净申赎与护盘节奏',
      '梳理当前大盘风格轮动与资金拥挤度信号',
      '对比红利低波与成长方向的估值分位和赔率',
    ];
  }
  if (id.includes('skill')) {
    return [
      '盘点本周值得沉淀为全所公有 Skill 的高频投研方法论',
      '审查当前各研究员专属 Skill 版本与待迭代清单',
      '检查 WorkDisk 与本地数据源连接健康度',
    ];
  }
  if (id.includes('macro') || id.includes('geopolicy')) {
    return [
      '梳理本周宏观经济核心增量数据与政策博弈点',
      '评估外部地缘变化对出口链、大宗商品及汇率的影响',
      '给出当前宏观象限下的大类资产胜率排序',
    ];
  }
  return [
    `请结合 ${agent.division} 视角，梳理当前核心跟踪主线与关键催化`,
    '列举本组当前高胜率/高赔率标的及对应证伪指标',
    '复核本组最近工单进展并给出下一步研究拆解',
  ];
}

function normalizeMessageMetrics(
  raw: InstituteMessage['meta'],
): InstituteMessageMetric[] {
  if (!raw || !raw.metrics) return [];
  if (Array.isArray(raw.metrics)) {
    return raw.metrics.filter(
      (item): item is InstituteMessageMetric =>
        Boolean(item && typeof item === 'object' && item.label),
    );
  }
  if (typeof raw.metrics === 'object') {
    return Object.entries(raw.metrics)
      .filter(([, val]) => val !== null && val !== undefined && String(val).trim() !== '')
      .map(([label, val]) => ({ label, value: String(val) }));
  }
  return [];
}

function nextCycleStatus(status: string): 'open' | 'in_progress' | 'done' {
  const norm = String(status || '').trim().toLowerCase();
  if (norm === 'open') return 'in_progress';
  if (norm === 'in_progress') return 'done';
  return 'open';
}

export function InstituteChatView({
  agents,
  tasks,
  selectedAgentId,
  onSelectAgent,
  onNavigateSection,
  onOpenCreateTask,
  onUpdateTask,
  onWorkspaceMutated,
  busy,
}: InstituteChatViewProps) {
  const [mateSearch, setMateSearch] = useState('');
  const [matesOpenMobile, setMatesOpenMobile] = useState(false);
  const [tasksDrawerOpen, setTasksDrawerOpen] = useState(true);
  const [taskScope, setTaskScope] = useState<'agent' | 'all'>('agent');
  const [taskSearch, setTaskSearch] = useState('');

  const [messages, setMessages] = useState<InstituteMessage[]>([]);
  const [loadingMsgs, setLoadingMsgs] = useState(false);
  const [msgsError, setMsgsError] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [createTaskChecked, setCreateTaskChecked] = useState(false);
  const [symbolInput, setSymbolInput] = useState('');
  const [sending, setSending] = useState(false);
  const [updatingTaskId, setUpdatingTaskId] = useState<string | null>(null);

  const composingRef = useRef(false);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const activeAgent = useMemo(() => {
    if (!agents.length) return null;
    return agents.find((a) => a.id === selectedAgentId) || agents[0];
  }, [agents, selectedAgentId]);

  const activeAgentId = activeAgent?.id || '';

  const loadMessages = useCallback(async (agentId: string, signal?: AbortSignal) => {
    if (!agentId) {
      setMessages([]);
      return;
    }
    setLoadingMsgs(true);
    setMsgsError(null);
    try {
      const resp = await fetchAgentMessages(agentId, signal);
      if (signal?.aborted) return;
      setMessages(Array.isArray(resp.messages) ? resp.messages : []);
    } catch (err) {
      if (signal?.aborted) return;
      setMsgsError(err instanceof Error ? err.message : '加载对话记录失败');
    } finally {
      if (!signal?.aborted) {
        setLoadingMsgs(false);
      }
    }
  }, []);

  useEffect(() => {
    if (!activeAgentId) return;
    const controller = new AbortController();
    void loadMessages(activeAgentId, controller.signal);
    return () => controller.abort();
  }, [activeAgentId, loadMessages]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'auto', block: 'end' });
  }, [messages.length, activeAgentId]);

  const groupedAgents = useMemo(() => {
    const q = mateSearch.trim().toLowerCase();
    const filtered = q
      ? agents.filter(
          (ag) =>
            ag.name.toLowerCase().includes(q) ||
            ag.role_title.toLowerCase().includes(q) ||
            ag.division.toLowerCase().includes(q) ||
            ag.id.toLowerCase().includes(q),
        )
      : agents;

    const map = new Map<string, InstituteAgent[]>();
    for (const ag of filtered) {
      const div = ag.division || '其他';
      const bucket = map.get(div) || [];
      bucket.push(ag);
      map.set(div, bucket);
    }

    return Array.from(map.entries()).sort(([a], [b]) => {
      const diff = divisionRank(a) - divisionRank(b);
      return diff !== 0 ? diff : a.localeCompare(b, 'zh-CN');
    });
  }, [agents, mateSearch]);

  const drawerTasks = useMemo(() => {
    const q = taskSearch.trim().toLowerCase();
    return tasks.filter((t) => {
      if (taskScope === 'agent' && activeAgentId && t.agent_id !== activeAgentId) {
        return false;
      }
      if (!q) return true;
      return (
        t.title.toLowerCase().includes(q) ||
        t.code.toLowerCase().includes(q) ||
        t.agent_name.toLowerCase().includes(q) ||
        (t.symbol && t.symbol.toLowerCase().includes(q))
      );
    });
  }, [tasks, taskScope, activeAgentId, taskSearch]);

  const agentTaskCount = useMemo(
    () => tasks.filter((t) => t.agent_id === activeAgentId).length,
    [tasks, activeAgentId],
  );

  const quickPrompts = useMemo(() => quickPromptsForAgent(activeAgent), [activeAgent]);

  const handleSend = useCallback(async () => {
    if (!activeAgentId || sending) return;
    const content = draft.trim();
    if (!content) return;

    setSending(true);
    setMsgsError(null);
    try {
      const resp = await sendAgentMessage(activeAgentId, {
        content,
        create_task: createTaskChecked || undefined,
        symbol: symbolInput.trim() || undefined,
      });
      setMessages((prev) => {
        const next = [...prev];
        if (resp.user_message) next.push(resp.user_message);
        if (resp.assistant_message) next.push(resp.assistant_message);
        return next;
      });
      setDraft('');
      setCreateTaskChecked(false);
      if (resp.created_task) {
        notifyToast(`已同步创建工单 ${resp.created_task.code}`, { tone: 'success' });
        await onWorkspaceMutated();
      } else {
        void onWorkspaceMutated();
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : '发送消息失败';
      setMsgsError(msg);
      notifyToast(msg, { tone: 'error' });
    } finally {
      setSending(false);
    }
  }, [activeAgentId, sending, draft, createTaskChecked, symbolInput, onWorkspaceMutated]);

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== 'Enter' || event.shiftKey) return;
    if (event.nativeEvent.isComposing || composingRef.current || event.keyCode === 229) {
      return;
    }
    event.preventDefault();
    void handleSend();
  };

  const handleToggleTaskStatus = async (task: InstituteTask) => {
    if (updatingTaskId) return;
    setUpdatingTaskId(task.id);
    try {
      const nextStatus = nextCycleStatus(task.status);
      await onUpdateTask(task.id, { status: nextStatus });
    } finally {
      setUpdatingTaskId(null);
    }
  };

  return (
    <div
      className={`inst-chat-layout${tasksDrawerOpen ? ' has-drawer' : ''}${
        matesOpenMobile ? ' is-mates-open' : ''
      }`}
    >
      {/* Column 2 (of 4): TEAMMATES list */}
      <aside className="inst-chat-mates" aria-label="研究员通讯录">
        <div className="inst-chat-mates-head">
          <div className="inst-chat-mates-title-row">
            <span className="inst-section-eyebrow">TEAMMATES</span>
            <span className="inst-count-inline">{agents.length}</span>
            <button
              type="button"
              className="inst-icon-btn inst-mobile-only"
              aria-label="关闭研究员列表"
              onClick={() => setMatesOpenMobile(false)}
            >
              <ShellIcon name="close" className="inst-icon-sm" />
            </button>
          </div>
          <div className="inst-search-slot">
            <ShellIcon name="search" className="inst-search-icon" />
            <input
              type="search"
              className="inst-search-input"
              placeholder="搜索研究员、部门…"
              aria-label="搜索研究员"
              value={mateSearch}
              onChange={(e) => setMateSearch(e.target.value)}
            />
          </div>
        </div>

        <div className="inst-mates-scroll" role="listbox" aria-label="全部研究员">
          {groupedAgents.length === 0 ? (
            <div className="inst-stream-empty">未匹配到研究员</div>
          ) : (
            groupedAgents.map(([division, list]) => (
              <div key={division} className="inst-mates-group">
                <div className="inst-mates-group-label">
                  <span>{division}</span>
                  <span className="inst-count-inline">{list.length}</span>
                </div>
                {list.map((ag, idx) => {
                  const selected = ag.id === activeAgentId;
                  const st = agentStatusMeta(ag.status);
                  return (
                    <button
                      key={ag.id}
                      type="button"
                      role="option"
                      aria-selected={selected}
                      className={`inst-mate-item${selected ? ' is-selected' : ''}`}
                      onClick={() => {
                        onSelectAgent(ag.id);
                        setMatesOpenMobile(false);
                      }}
                    >
                      <span
                        className={`inst-avatar is-sm ${resolveAvatarToneClass(ag.avatar_tone, idx)}`}
                        aria-hidden="true"
                      >
                        {agentAvatarInitials(ag.name)}
                      </span>
                      <span className="inst-mate-copy">
                        <span className="inst-mate-name" data-tooltip={ag.name}>
                          {ag.name}
                        </span>
                        <span className="inst-mate-role" data-tooltip={ag.role_title}>
                          {ag.role_title}
                        </span>
                      </span>
                      <span className="inst-mate-trail">
                        {ag.active_task_count > 0 ? (
                          <span className="inst-count-inline" data-tooltip={`${ag.active_task_count} 个进行中工单`}>
                            {ag.active_task_count}
                          </span>
                        ) : null}
                        <span
                          className={`inst-mate-status is-${st.tone}`}
                          data-tooltip={st.label}
                          aria-label={st.label}
                        >
                          <ShellIcon name={st.icon} className="inst-icon-xs" />
                        </span>
                      </span>
                    </button>
                  );
                })}
              </div>
            ))
          )}
        </div>

        <footer className="inst-chat-mates-foot">
          <button
            type="button"
            className="inst-mates-org-btn"
            onClick={() => onNavigateSection('agents')}
          >
            <ShellIcon name="network" className="inst-icon-sm" />
            <span>浏览组织架构树</span>
          </button>
        </footer>
      </aside>

      {/* Column 3 (of 4): 1v1 conversation main stage */}
      <section className="inst-chat-main" aria-label="研究员 1v1 对话">
        <header className="inst-chat-header">
          <div className="inst-chat-header-left">
            <button
              type="button"
              className="inst-icon-btn inst-mobile-only"
              aria-label="展开研究员列表"
              onClick={() => setMatesOpenMobile(true)}
            >
              <ShellIcon name="sidebar" className="inst-icon-sm" />
            </button>
            {activeAgent ? (
              <>
                <span
                  className={`inst-avatar ${resolveAvatarToneClass(activeAgent.avatar_tone, 0)}`}
                  aria-hidden="true"
                >
                  {agentAvatarInitials(activeAgent.name)}
                </span>
                <div className="inst-chat-peer">
                  <div className="inst-chat-peer-row">
                    <h2 className="inst-chat-peer-name" data-tooltip={activeAgent.name}>
                      {activeAgent.name}
                    </h2>
                    <span className="inst-peer-division">{activeAgent.division}</span>
                  </div>
                  <p className="inst-chat-peer-role" data-tooltip={activeAgent.bio || activeAgent.role_title}>
                    {activeAgent.role_title}
                  </p>
                </div>
              </>
            ) : (
              <h2 className="inst-chat-peer-name">选择一位研究员开始对话</h2>
            )}
          </div>

          <div className="inst-chat-header-right">
            {activeAgent ? (
              <>
                <button
                  type="button"
                  className="inst-meta-pill-btn"
                  onClick={() => onNavigateSection('skills')}
                  data-tooltip="查看绑定技能池"
                >
                  <ShellIcon name="spark" className="inst-icon-xs" />
                  <span>{activeAgent.skill_ids.length} 项技能</span>
                </button>
                {activeAgent.runtime ? (
                  <span className="inst-runtime-tag" data-tooltip={`执行引擎: ${activeAgent.runtime}`}>
                    {activeAgent.runtime}
                  </span>
                ) : null}
              </>
            ) : null}
            <Button
              variant="ghost"
              size="sm"
              pressed={tasksDrawerOpen}
              aria-label={tasksDrawerOpen ? '收起任务抽屉' : '展开任务抽屉'}
              data-tooltip={tasksDrawerOpen ? '收起任务抽屉' : '展开任务抽屉'}
              onClick={() => setTasksDrawerOpen((prev) => !prev)}
            >
              <ShellIcon name="panelRight" className="ui-icon" />
              <span className="inst-drawer-toggle-text">
                任务 <span className="inst-count-inline">{agentTaskCount}</span>
              </span>
            </Button>
          </div>
        </header>

        {msgsError ? (
          <div className="inst-chat-banner">
            <StatusBanner
              tone="danger"
              actions={
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    if (activeAgentId) void loadMessages(activeAgentId);
                  }}
                >
                  重试
                </Button>
              }
            >
              {msgsError}
            </StatusBanner>
          </div>
        ) : null}

        <div className="inst-chat-messages" role="log" aria-live="polite">
          {loadingMsgs && messages.length === 0 ? (
            <StateView variant="loading" layout="feed" title="正在拉取研究员对话上下文…" />
          ) : messages.length === 0 ? (
            <StateView
              variant="empty"
              title={activeAgent ? `与 ${activeAgent.name} 开启 1v1 投研协作` : '暂无对话'}
              icon={<ShellIcon name="chat" className="ui-icon" />}
            >
              {activeAgent?.bio || '输入研究问题，或直接勾选「同时建工单」将本次探讨沉淀为可追踪研究任务。'}
            </StateView>
          ) : (
            <div className="inst-msg-stack">
              {messages.map((msg) => {
                const isUser = msg.role === 'user';
                const metrics = normalizeMessageMetrics(msg.meta);
                const safeDrill = sanitizeHref(msg.meta?.drill_href);
                const drillLabel =
                  (typeof msg.meta?.drill_label === 'string' && msg.meta.drill_label.trim()) ||
                  '穿透查看实证与图表';
                const lines = String(msg.content || '').split('\n');

                return (
                  <article
                    key={msg.id}
                    className={`inst-msg-row${isUser ? ' is-user' : ' is-assistant'}`}
                  >
                    {!isUser && activeAgent ? (
                      <span
                        className={`inst-avatar is-sm ${resolveAvatarToneClass(activeAgent.avatar_tone, 0)}`}
                        aria-hidden="true"
                      >
                        {agentAvatarInitials(activeAgent.name)}
                      </span>
                    ) : null}
                    <div className="inst-msg-bubble">
                      <header className="inst-msg-head">
                        <span className="inst-msg-author">
                          {isUser ? '我 · 投委会' : activeAgent?.name || '研究员'}
                        </span>
                        <span className="inst-msg-time">{formatClockTime(msg.created_at)}</span>
                      </header>
                      <div className="inst-msg-content">
                        {lines.map((line, i) =>
                          line.trim() === '' ? (
                            <div key={i} className="inst-msg-spacer" aria-hidden="true" />
                          ) : (
                            <p key={i} className="inst-msg-line">
                              {renderInlineFormatted(line)}
                            </p>
                          ),
                        )}
                      </div>

                      {metrics.length > 0 ? (
                        <div className="inst-msg-metrics">
                          {metrics.map((metric, idx) => (
                            <div key={`${metric.label}-${idx}`} className="inst-msg-metric-cell">
                              <span className="inst-msg-metric-label">{metric.label}</span>
                              <span
                                className={`inst-msg-metric-val${
                                  metric.tone ? ` is-${metric.tone}` : ''
                                }`}
                              >
                                {String(metric.value)}
                              </span>
                            </div>
                          ))}
                        </div>
                      ) : null}

                      {safeDrill || msg.meta?.task_code ? (
                        <footer className="inst-msg-foot">
                          {msg.meta?.task_code ? (
                            <span className="inst-code-tag">
                              <ShellIcon name="listChecks" className="inst-icon-xs" />
                              <span>{msg.meta.task_code}</span>
                            </span>
                          ) : null}
                          {safeDrill ? (
                            <a className="inst-msg-drill-link" href={safeDrill}>
                              <span>{drillLabel}</span>
                              <ShellIcon name="externalLink" className="inst-icon-xs" />
                            </a>
                          ) : null}
                        </footer>
                      ) : null}
                    </div>
                  </article>
                );
              })}
              <div ref={messagesEndRef} />
            </div>
          )}
        </div>

        <footer className="inst-chat-composer">
          <div className="inst-prompt-chips" aria-label="常用投研快捷指令">
            {quickPrompts.map((prompt, idx) => (
              <button
                key={idx}
                type="button"
                className="inst-prompt-chip"
                data-tooltip={prompt}
                onClick={() => {
                  setDraft(prompt);
                  textareaRef.current?.focus();
                }}
              >
                <ShellIcon name="spark" className="inst-icon-xs" />
                <span className="inst-prompt-chip-text">{prompt}</span>
              </button>
            ))}
          </div>

          <div className="inst-composer-box">
            <textarea
              ref={textareaRef}
              className="inst-composer-textarea"
              rows={2}
              placeholder={
                activeAgent
                  ? `向 ${activeAgent.name} 提问或派发研究指令…（Enter 发送，Shift+Enter 换行）`
                  : '选择研究员后输入消息…'
              }
              value={draft}
              disabled={!activeAgent || sending}
              onCompositionStart={() => {
                composingRef.current = true;
              }}
              onCompositionEnd={() => {
                composingRef.current = false;
              }}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={handleKeyDown}
            />
            <div className="inst-composer-toolbar">
              <div className="inst-composer-options">
                <label className="inst-check-option">
                  <input
                    type="checkbox"
                    checked={createTaskChecked}
                    onChange={(e) => setCreateTaskChecked(e.target.checked)}
                    disabled={sending}
                  />
                  <span className="inst-check-box" aria-hidden="true" />
                  <span>同时建工单</span>
                </label>
                <input
                  type="text"
                  className="inst-symbol-mini-input"
                  placeholder="关联标的 (如 600519.SH)"
                  aria-label="关联证券代码"
                  value={symbolInput}
                  onChange={(e) => setSymbolInput(e.target.value)}
                  disabled={sending}
                />
              </div>

              <Button
                variant="primary"
                size="sm"
                className="inst-send-btn"
                pending={sending}
                disabled={!activeAgent || !draft.trim() || sending}
                onClick={() => void handleSend()}
              >
                <ShellIcon name="send" className="inst-icon-sm" />
                <span>{sending ? '发送中…' : '发送'}</span>
              </Button>
            </div>
          </div>
        </footer>
      </section>

      {/* Column 4 (of 4): Right Properties / Tasks Drawer */}
      {tasksDrawerOpen ? (
        <aside className="inst-chat-tasks" aria-label="关联任务抽屉">
          <header className="inst-drawer-head">
            <div className="inst-drawer-title-group">
              <h3 className="inst-drawer-title">Tasks</h3>
              <span className="inst-count-inline">{drawerTasks.length}</span>
            </div>
            <div className="inst-drawer-actions">
              <button
                type="button"
                className="inst-icon-btn"
                aria-label="新建关联工单"
                data-tooltip="新建关联工单"
                onClick={() => onOpenCreateTask(activeAgentId || undefined)}
              >
                <ShellIcon name="plus" className="inst-icon-sm" />
              </button>
              <button
                type="button"
                className="inst-icon-btn"
                aria-label="关闭任务抽屉"
                data-tooltip="收起任务抽屉"
                onClick={() => setTasksDrawerOpen(false)}
              >
                <ShellIcon name="close" className="inst-icon-sm" />
              </button>
            </div>
          </header>

          <div className="inst-drawer-controls">
            <div className="inst-search-slot">
              <ShellIcon name="search" className="inst-search-icon" />
              <input
                type="search"
                className="inst-search-input"
                placeholder="筛选工单…"
                aria-label="筛选工单"
                value={taskSearch}
                onChange={(e) => setTaskSearch(e.target.value)}
              />
            </div>

            <div className="inst-pure-switch" role="group" aria-label="任务范围筛选">
              <button
                type="button"
                aria-pressed={taskScope === 'agent'}
                onClick={() => setTaskScope('agent')}
              >
                本研究员
              </button>
              <button
                type="button"
                aria-pressed={taskScope === 'all'}
                onClick={() => setTaskScope('all')}
              >
                全研究所
              </button>
            </div>
          </div>

          <div className="inst-drawer-scroll">
            {drawerTasks.length === 0 ? (
              <div className="inst-drawer-empty">
                <p>当前筛选下暂无工单</p>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => onOpenCreateTask(activeAgentId || undefined)}
                >
                  <ShellIcon name="plus" className="inst-icon-xs" />
                  <span>新建工单</span>
                </Button>
              </div>
            ) : (
              <ul className="inst-drawer-task-list">
                {drawerTasks.map((task) => {
                  const st = taskStatusMeta(task.status);
                  const safeDrill = sanitizeHref(task.drill_href);
                  const isUpdating = updatingTaskId === task.id;
                  return (
                    <li key={task.id} className="inst-drawer-task-item">
                      <button
                        type="button"
                        className={`inst-task-cycle-btn is-${st.tone}`}
                        disabled={isUpdating || busy}
                        aria-label={`切换状态（当前：${st.label}）`}
                        data-tooltip={`当前：${st.label}，点击流转状态`}
                        onClick={() => void handleToggleTaskStatus(task)}
                      >
                        <ShellIcon
                          name={isUpdating ? 'spinner' : st.icon}
                          className={`inst-icon-sm${isUpdating ? ' is-spin' : ''}`}
                        />
                      </button>

                      <div className="inst-drawer-task-body">
                        <div className="inst-drawer-task-title" data-tooltip={task.title}>
                          {task.title}
                        </div>
                        <div className="inst-drawer-task-meta">
                          <span className="inst-code-tag">{task.code}</span>
                          {taskScope === 'all' ? (
                            <span className="inst-drawer-task-owner" data-tooltip={task.agent_name}>
                              {task.agent_name}
                            </span>
                          ) : null}
                          <span className="inst-meta-time">{formatShortDate(task.updated_at)}</span>
                        </div>
                      </div>

                      {safeDrill ? (
                        <a
                          className="inst-drill-icon-link"
                          href={safeDrill}
                          aria-label={`穿透查看 ${task.title}`}
                          data-tooltip="打开关联页面"
                        >
                          <ShellIcon name="externalLink" className="inst-icon-xs" />
                        </a>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </aside>
      ) : null}
    </div>
  );
}
