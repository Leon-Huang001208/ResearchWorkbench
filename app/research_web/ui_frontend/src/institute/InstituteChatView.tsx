import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from 'react';
import { Button, StateView, StatusBanner, TightSelect, notifyToast } from '../components';
import { ShellIcon } from '../icons';
import { sanitizeHref } from '../workspace-utils';
import {
  agentAvatarInitials,
  clearAgentMessages,
  convertMessageToTask,
  fetchAgentMessages,
  formatClockTime,
  formatCnyAmount,
  formatDurationMs,
  formatEngineModeLabel,
  formatRelativeTime,
  formatShortDate,
  resolveAvatarToneClass,
  sendAgentMessage,
  submitMessageFeedback,
  taskStatusMeta,
} from './api';
import type {
  InstituteAgent,
  InstituteMessage,
  InstituteMessageMetric,
  InstituteModelOption,
  InstituteRun,
  InstituteSection,
  InstituteSkill,
  InstituteTask,
  UpdateTaskPayload,
} from './types';

export interface InstituteChatViewProps {
  agents: InstituteAgent[];
  tasks: InstituteTask[];
  skills: InstituteSkill[];
  runs: InstituteRun[];
  availableModels: InstituteModelOption[];
  selectedAgentId: string;
  onSelectAgent: (agentId: string) => void;
  onNavigateSection: (section: InstituteSection) => void;
  onOpenAgentConfig: (agentId: string) => void;
  onOpenTask: (taskId: string) => void;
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

function renderMarkdownBlocks(content: string): ReactNode[] {
  const lines = String(content || '').split('\n');
  const nodes: ReactNode[] = [];
  for (let i = 0; i < lines.length; i += 1) {
    const raw = lines[i];
    const trimmed = raw.trim();
    if (!trimmed) {
      nodes.push(<div key={`sp-${i}`} className="inst-msg-spacer" aria-hidden="true" />);
      continue;
    }
    const headingMatch = trimmed.match(/^(#{1,3})\s+(.+)$/);
    if (headingMatch) {
      nodes.push(
        <p key={`h-${i}`} className="inst-msg-heading">
          {renderInlineFormatted(headingMatch[2])}
        </p>,
      );
      continue;
    }
    const bulletMatch = trimmed.match(/^[-*•]\s+(.+)$/);
    if (bulletMatch) {
      nodes.push(
        <p key={`li-${i}`} className="inst-msg-bullet">
          <span className="inst-msg-bullet-mark" aria-hidden="true">
            –
          </span>
          <span>{renderInlineFormatted(bulletMatch[1])}</span>
        </p>,
      );
      continue;
    }
    nodes.push(
      <p key={`p-${i}`} className="inst-msg-line">
        {renderInlineFormatted(raw)}
      </p>,
    );
  }
  return nodes;
}

const DIVISION_ORDER = ['投委会', '总量研究', '产业研究', '独立制衡', '能力中枢'];

function divisionRank(division: string): number {
  const idx = DIVISION_ORDER.indexOf(division);
  return idx >= 0 ? idx : DIVISION_ORDER.length;
}

function priorityRank(priority?: string | null): number {
  const p = String(priority || '').toLowerCase();
  if (p === 'high') return 0;
  if (p === 'medium') return 1;
  return 2;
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

function normalizeMessageMetrics(raw: InstituteMessage['meta']): InstituteMessageMetric[] {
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

async function copyTextToClipboard(text: string): Promise<boolean> {
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fallback below
    }
  }
  if (typeof document !== 'undefined') {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch {
      return false;
    }
  }
  return false;
}

const STATUS_FILTER_OPTIONS: ReadonlyArray<readonly [string, string]> = [
  ['all', '全部状态'],
  ['in_progress', '进行中'],
  ['open', '待办'],
  ['blocked', '阻塞'],
  ['done', '已完成'],
];

export function InstituteChatView({
  agents,
  tasks,
  skills,
  runs,
  availableModels,
  selectedAgentId,
  onSelectAgent,
  onNavigateSection,
  onOpenAgentConfig,
  onOpenTask,
  onOpenCreateTask,
  onUpdateTask,
  onWorkspaceMutated,
  busy,
}: InstituteChatViewProps) {
  const [mateSearch, setMateSearch] = useState('');
  const [matesOpenMobile, setMatesOpenMobile] = useState(false);

  // Column 4: Properties Drawer (Tasks | Details)
  const [propsOpen, setPropsOpen] = useState(true);
  const [propsTab, setPropsTab] = useState<'tasks' | 'details'>('tasks');
  const [taskScope, setTaskScope] = useState<'agent' | 'all'>('agent');
  const [taskStatusFilter, setTaskStatusFilter] = useState<string>('all');
  const [taskSort, setTaskSort] = useState<'recent' | 'priority'>('recent');
  const [taskSearch, setTaskSearch] = useState('');

  // Messages & actions
  const [messages, setMessages] = useState<InstituteMessage[]>([]);
  const [loadingMsgs, setLoadingMsgs] = useState(false);
  const [msgsError, setMsgsError] = useState<string | null>(null);
  const [clearingThread, setClearingThread] = useState(false);

  // Modern unified composer state
  const [draft, setDraft] = useState('');
  const [composerMenuOpen, setComposerMenuOpen] = useState(false);
  const [createTaskChecked, setCreateTaskChecked] = useState(false);
  const [symbolInput, setSymbolInput] = useState('');
  const [sending, setSending] = useState(false);

  // Per-message action states
  const [copiedMsgId, setCopiedMsgId] = useState<string | null>(null);
  const [feedbackBusyId, setFeedbackBusyId] = useState<string | null>(null);
  const [convertingMsgId, setConvertingMsgId] = useState<string | null>(null);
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
    setComposerMenuOpen(false);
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
    const filtered = tasks.filter((t) => {
      if (taskScope === 'agent' && activeAgentId && t.agent_id !== activeAgentId) {
        return false;
      }
      if (taskStatusFilter !== 'all' && String(t.status).toLowerCase() !== taskStatusFilter) {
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

    return [...filtered].sort((a, b) => {
      if (taskSort === 'priority') {
        const diff = priorityRank(a.priority) - priorityRank(b.priority);
        if (diff !== 0) return diff;
      }
      return String(b.updated_at || '').localeCompare(String(a.updated_at || ''));
    });
  }, [tasks, taskScope, taskStatusFilter, taskSort, activeAgentId, taskSearch]);

  const agentSkills = useMemo(() => {
    if (!activeAgent) return [];
    const ids = new Set(activeAgent.skill_ids || []);
    return skills.filter((s) => ids.has(s.id));
  }, [activeAgent, skills]);

  const agentRecentRuns = useMemo(() => {
    if (!activeAgentId) return [];
    return runs.filter((r) => r.agent_id === activeAgentId).slice(0, 5);
  }, [runs, activeAgentId]);

  const activeModelLabel = useMemo(() => {
    if (!activeAgent) return 'auto';
    const match = availableModels.find((m) => m.id === activeAgent.model_id);
    return match ? match.label : activeAgent.model_id || activeAgent.runtime || 'auto';
  }, [activeAgent, availableModels]);

  const quickPrompts = useMemo(() => quickPromptsForAgent(activeAgent), [activeAgent]);

  // ── Handlers ───────────────────────────────────────────────────────────

  const handleNewThread = async () => {
    if (!activeAgentId || clearingThread) return;
    setClearingThread(true);
    try {
      const res = await clearAgentMessages(activeAgentId);
      setMessages(Array.isArray(res.messages) ? res.messages : []);
      notifyToast(`已开启与「${activeAgent?.name || '研究员'}」的新会话`, { tone: 'success' });
      textareaRef.current?.focus();
    } catch (err) {
      notifyToast(err instanceof Error ? err.message : '新开会话失败', { tone: 'error' });
    } finally {
      setClearingThread(false);
    }
  };

  const handleSend = useCallback(async () => {
    if (!activeAgentId || sending) return;
    const content = draft.trim();
    if (!content) return;

    setSending(true);
    setMsgsError(null);
    setComposerMenuOpen(false);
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

  const handleCopyMessage = async (msg: InstituteMessage) => {
    const ok = await copyTextToClipboard(msg.content);
    if (ok) {
      setCopiedMsgId(msg.id);
      window.setTimeout(() => {
        setCopiedMsgId((prev) => (prev === msg.id ? null : prev));
      }, 1400);
    } else {
      notifyToast('复制失败，请手动选中复制', { tone: 'warning' });
    }
  };

  const handleFeedback = async (msg: InstituteMessage, target: 'up' | 'down') => {
    if (feedbackBusyId) return;
    const nextAction: 'up' | 'down' | 'clear' = msg.feedback === target ? 'clear' : target;
    setFeedbackBusyId(msg.id);
    try {
      const res = await submitMessageFeedback(msg.id, nextAction);
      const stored =
        res.feedback === 'up' || res.feedback === 'down' ? res.feedback : '';
      setMessages((prev) =>
        prev.map((m) => (m.id === msg.id ? { ...m, feedback: stored } : m)),
      );
    } catch (err) {
      notifyToast(err instanceof Error ? err.message : '提交反馈失败', { tone: 'error' });
    } finally {
      setFeedbackBusyId(null);
    }
  };

  const handleConvertToTask = async (msg: InstituteMessage) => {
    if (convertingMsgId) return;
    setConvertingMsgId(msg.id);
    try {
      const res = await convertMessageToTask(msg.id);
      notifyToast(`已转为研究工单 ${res.task.code}`, { tone: 'success' });
      await onWorkspaceMutated();
      onOpenTask(res.task.id);
    } catch (err) {
      notifyToast(err instanceof Error ? err.message : '转为工单失败', { tone: 'error' });
    } finally {
      setConvertingMsgId(null);
    }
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

  const agentSpend = activeAgent?.spend_cny ?? 0;
  const agentBudget = activeAgent?.budget_limit_cny ?? 100;
  const agentBudgetPct =
    agentBudget > 0 ? Math.min(100, Math.round((agentSpend / agentBudget) * 100)) : 0;

  return (
    <div
      className={`inst-chat-layout${propsOpen ? ' has-drawer' : ''}${
        matesOpenMobile ? ' is-mates-open' : ''
      }`}
    >
      {/* Column 2: TEAMMATES */}
      <aside className="inst-chat-mates" aria-label="研究员通讯录">
        <div className="inst-chat-mates-head">
          <div className="inst-chat-mates-title-row">
            <span className="inst-chat-mates-heading">Chat</span>
            <div className="inst-chat-mates-head-actions">
              <button
                type="button"
                className="inst-icon-btn"
                aria-label="新开会话"
                data-tooltip="新开与当前研究员的会话"
                disabled={!activeAgent || clearingThread}
                onClick={() => void handleNewThread()}
              >
                <ShellIcon
                  name={clearingThread ? 'spinner' : 'plus'}
                  className={`inst-icon-sm${clearingThread ? ' is-spin' : ''}`}
                />
              </button>
              <button
                type="button"
                className="inst-icon-btn inst-mobile-only"
                aria-label="关闭研究员列表"
                onClick={() => setMatesOpenMobile(false)}
              >
                <ShellIcon name="close" className="inst-icon-sm" />
              </button>
            </div>
          </div>

          <div className="inst-search-slot">
            <ShellIcon name="search" className="inst-search-icon" />
            <input
              type="search"
              className="inst-search-input"
              placeholder="搜索研究员..."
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
                </div>
                {list.map((ag, idx) => {
                  const selected = ag.id === activeAgentId;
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
            <span>浏览全部研究员</span>
          </button>
        </footer>
      </aside>

      {/* Column 3: 1v1 Conversation Main Area */}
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
                  className={`inst-avatar is-sm ${resolveAvatarToneClass(activeAgent.avatar_tone, 0)}`}
                  aria-hidden="true"
                >
                  {agentAvatarInitials(activeAgent.name)}
                </span>
                <h2
                  className="inst-chat-peer-name"
                  data-tooltip={`${activeAgent.name} · ${activeAgent.role_title}`}
                >
                  {activeAgent.name}
                </h2>
              </>
            ) : (
              <h2 className="inst-chat-peer-name">选择一位研究员开始对话</h2>
            )}
          </div>

          <div className="inst-chat-header-right">
            {activeAgent ? (
              <button
                type="button"
                className="inst-icon-btn"
                aria-label="配置研究员 Prompt 与模型"
                data-tooltip="配置研究员 Prompt / 模型 / Skills"
                onClick={() => onOpenAgentConfig(activeAgent.id)}
              >
                <ShellIcon name="settings" className="inst-icon-sm" />
              </button>
            ) : null}
            <Button
              variant="ghost"
              size="sm"
              pressed={propsOpen}
              aria-label={propsOpen ? '收起 Properties 面板' : '展开 Properties 面板'}
              data-tooltip={propsOpen ? '收起右侧属性面板' : '展开右侧属性面板'}
              onClick={() => setPropsOpen((prev) => !prev)}
            >
              <ShellIcon name="panelRight" className="ui-icon" />
              <span>Properties</span>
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
              {activeAgent?.bio || '输入研究问题，或点左下 + 勾选「同时建工单」沉淀可追踪研究任务。'}
            </StateView>
          ) : (
            <div className="inst-msg-stack">
              {messages.map((msg) => {
                const isUser = msg.role === 'user';
                const metrics = normalizeMessageMetrics(msg.meta);
                const safeDrill = sanitizeHref(msg.meta?.drill_href);
                const drillLabel =
                  (typeof msg.meta?.drill_label === 'string' && msg.meta.drill_label.trim()) ||
                  '穿透查看';
                const engineLabel = formatEngineModeLabel(
                  msg.meta?.engine_mode,
                  msg.meta?.model_label,
                );
                const isCopied = copiedMsgId === msg.id;

                if (isUser) {
                  return (
                    <article key={msg.id} className="inst-msg-row is-user">
                      <div className="inst-msg-user-col">
                        <div className="inst-msg-user-bubble">
                          <div className="inst-msg-content">{renderMarkdownBlocks(msg.content)}</div>
                        </div>
                        <span className="inst-msg-user-time">{formatClockTime(msg.created_at)}</span>
                      </div>
                    </article>
                  );
                }

                return (
                  <article key={msg.id} className="inst-msg-row is-assistant">
                    {activeAgent ? (
                      <span
                        className={`inst-avatar is-sm ${resolveAvatarToneClass(activeAgent.avatar_tone, 0)}`}
                        aria-hidden="true"
                      >
                        {agentAvatarInitials(activeAgent.name)}
                      </span>
                    ) : null}

                    <div className="inst-msg-stream-body">
                      <header className="inst-msg-head">
                        <span className="inst-msg-author">{activeAgent?.name || '研究员'}</span>
                        {engineLabel ? (
                          <span className="inst-msg-engine-tag" data-tooltip={msg.meta?.fallback_reason || engineLabel}>
                            {engineLabel}
                          </span>
                        ) : null}
                        {typeof msg.meta?.duration_ms === 'number' && msg.meta.duration_ms > 0 ? (
                          <span className="inst-msg-time">{formatDurationMs(msg.meta.duration_ms)}</span>
                        ) : null}
                        <span className="inst-msg-time">{formatClockTime(msg.created_at)}</span>
                      </header>

                      <div className="inst-msg-content">{renderMarkdownBlocks(msg.content)}</div>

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
                        <div className="inst-msg-links">
                          {msg.meta?.task_code ? (
                            <button
                              type="button"
                              className="inst-msg-task-link"
                              onClick={() => {
                                if (typeof msg.meta?.task_id === 'string' && msg.meta.task_id) {
                                  onOpenTask(msg.meta.task_id);
                                } else {
                                  onNavigateSection('tasks');
                                }
                              }}
                            >
                              <ShellIcon name="listChecks" className="inst-icon-xs" />
                              <span>{msg.meta.task_code}</span>
                            </button>
                          ) : null}
                          {safeDrill ? (
                            <a className="inst-msg-drill-link" href={safeDrill}>
                              <span>{drillLabel}</span>
                              <ShellIcon name="externalLink" className="inst-icon-xs" />
                            </a>
                          ) : null}
                        </div>
                      ) : null}

                      {/* Minimalist assistant message action bar: Copy / ThumbsUp / ThumbsDown / To Task */}
                      <div className="inst-msg-actions" role="toolbar" aria-label="消息操作">
                        <button
                          type="button"
                          className={`inst-msg-action-btn${isCopied ? ' is-success' : ''}`}
                          aria-label="复制消息内容"
                          data-tooltip={isCopied ? '已复制' : '复制'}
                          onClick={() => void handleCopyMessage(msg)}
                        >
                          <ShellIcon name={isCopied ? 'check' : 'copy'} className="inst-icon-xs" />
                          <span>{isCopied ? '已复制' : '复制'}</span>
                        </button>

                        <button
                          type="button"
                          className={`inst-msg-action-btn${msg.feedback === 'up' ? ' is-active' : ''}`}
                          aria-label="赞同此回答"
                          aria-pressed={msg.feedback === 'up'}
                          data-tooltip="有帮助"
                          disabled={feedbackBusyId === msg.id}
                          onClick={() => void handleFeedback(msg, 'up')}
                        >
                          <ShellIcon name="thumbUp" className="inst-icon-xs" />
                        </button>

                        <button
                          type="button"
                          className={`inst-msg-action-btn${msg.feedback === 'down' ? ' is-danger' : ''}`}
                          aria-label="标记回答需改进"
                          aria-pressed={msg.feedback === 'down'}
                          data-tooltip="待改进"
                          disabled={feedbackBusyId === msg.id}
                          onClick={() => void handleFeedback(msg, 'down')}
                        >
                          <ShellIcon name="thumbDown" className="inst-icon-xs" />
                        </button>

                        <button
                          type="button"
                          className="inst-msg-action-btn"
                          aria-label="转为研究工单"
                          data-tooltip="将本条分析转为可追踪工单"
                          disabled={convertingMsgId === msg.id}
                          onClick={() => void handleConvertToTask(msg)}
                        >
                          <ShellIcon
                            name={convertingMsgId === msg.id ? 'spinner' : 'listChecks'}
                            className={`inst-icon-xs${convertingMsgId === msg.id ? ' is-spin' : ''}`}
                          />
                          <span>转为工单</span>
                        </button>
                      </div>
                    </div>
                  </article>
                );
              })}
              <div ref={messagesEndRef} />
            </div>
          )}
        </div>

        {/* Modern unified rounded bottom composer box (Paperclip screenshot 1) */}
        <footer className="inst-chat-composer">
          <div className="inst-composer-box">
            {composerMenuOpen ? (
              <div className="inst-composer-popover" role="region" aria-label="快捷附加与指令">
                <div className="inst-composer-popover-row">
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
                    placeholder="关联标的 (如 510300.SH)"
                    aria-label="关联证券代码"
                    value={symbolInput}
                    onChange={(e) => setSymbolInput(e.target.value)}
                    disabled={sending}
                  />
                </div>
                <div className="inst-composer-prompts">
                  {quickPrompts.map((prompt, idx) => (
                    <button
                      key={idx}
                      type="button"
                      className="inst-prompt-chip"
                      data-tooltip={prompt}
                      onClick={() => {
                        setDraft(prompt);
                        setComposerMenuOpen(false);
                        textareaRef.current?.focus();
                      }}
                    >
                      <ShellIcon name="spark" className="inst-icon-xs" />
                      <span className="inst-prompt-chip-text">{prompt}</span>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            <textarea
              ref={textareaRef}
              className="inst-composer-textarea"
              rows={2}
              placeholder={
                activeAgent
                  ? `向 ${activeAgent.name} 发送投研指令…（Enter 发送，Shift+Enter 换行）`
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
                <button
                  type="button"
                  className={`inst-cmd-plus-btn${composerMenuOpen ? ' is-open' : ''}`}
                  aria-label="附加标的、同步建工单或快捷指令"
                  aria-expanded={composerMenuOpen}
                  data-tooltip="附加选项与快捷投研指令"
                  onClick={() => setComposerMenuOpen((prev) => !prev)}
                >
                  <ShellIcon name="plus" className="inst-icon-sm" />
                </button>

                {createTaskChecked ? (
                  <button
                    type="button"
                    className="inst-cmd-chip is-accent"
                    onClick={() => setCreateTaskChecked(false)}
                  >
                    <ShellIcon name="listChecks" className="inst-icon-xs" />
                    <span>同时建工单</span>
                    <ShellIcon name="close" className="inst-icon-xs" />
                  </button>
                ) : null}

                {symbolInput.trim() ? (
                  <button
                    type="button"
                    className="inst-cmd-chip"
                    onClick={() => setSymbolInput('')}
                  >
                    <span>{symbolInput.trim()}</span>
                    <ShellIcon name="close" className="inst-icon-xs" />
                  </button>
                ) : null}
              </div>

              <button
                type="button"
                className="inst-circle-send-btn"
                aria-label={sending ? '正在发送消息' : '发送消息'}
                data-tooltip="发送 (Enter)"
                disabled={!activeAgent || !draft.trim() || sending}
                onClick={() => void handleSend()}
              >
                <ShellIcon
                  name={sending ? 'spinner' : 'arrowUp'}
                  className={`inst-icon-sm${sending ? ' is-spin' : ''}`}
                />
              </button>
            </div>
          </div>
        </footer>
      </section>

      {/* Column 4: Properties Drawer (Tasks | Details) */}
      {propsOpen ? (
        <aside className="inst-chat-tasks" aria-label="右侧属性面板">
          <header className="inst-drawer-head">
            <h3 className="inst-drawer-title">Properties</h3>
            <button
              type="button"
              className="inst-icon-btn"
              aria-label="关闭 Properties 面板"
              data-tooltip="收起属性面板"
              onClick={() => setPropsOpen(false)}
            >
              <ShellIcon name="close" className="inst-icon-sm" />
            </button>
          </header>

          <div className="inst-drawer-tabs" role="tablist" aria-label="属性页签">
            <button
              type="button"
              role="tab"
              aria-selected={propsTab === 'tasks'}
              className={`inst-drawer-tab${propsTab === 'tasks' ? ' is-active' : ''}`}
              onClick={() => setPropsTab('tasks')}
            >
              <span>Tasks</span>
              <span className="inst-count-inline">{drawerTasks.length}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={propsTab === 'details'}
              className={`inst-drawer-tab${propsTab === 'details' ? ' is-active' : ''}`}
              onClick={() => setPropsTab('details')}
            >
              <span>Details</span>
            </button>
          </div>

          {propsTab === 'tasks' ? (
            <>
              <div className="inst-drawer-controls">
                <div className="inst-drawer-search-row">
                  <div className="inst-search-slot">
                    <ShellIcon name="search" className="inst-search-icon" />
                    <input
                      type="search"
                      className="inst-search-input"
                      placeholder="搜索工单…"
                      aria-label="搜索工单"
                      value={taskSearch}
                      onChange={(e) => setTaskSearch(e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className="inst-icon-btn"
                    aria-label="新建关联工单"
                    data-tooltip="新建工单"
                    onClick={() => onOpenCreateTask(activeAgentId || undefined)}
                  >
                    <ShellIcon name="plus" className="inst-icon-sm" />
                  </button>
                </div>

                <div className="inst-drawer-filter-row">
                  <TightSelect
                    label="按状态筛选"
                    value={taskStatusFilter}
                    options={STATUS_FILTER_OPTIONS}
                    onChange={setTaskStatusFilter}
                  />
                  <button
                    type="button"
                    className="inst-drawer-sort-btn"
                    data-tooltip={taskSort === 'recent' ? '按最近更新排序' : '按优先级排序'}
                    onClick={() =>
                      setTaskSort((prev) => (prev === 'recent' ? 'priority' : 'recent'))
                    }
                  >
                    <ShellIcon name="arrowUpDown" className="inst-icon-xs" />
                    <span>{taskSort === 'recent' ? '最新' : '优先级'}</span>
                  </button>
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

                          <button
                            type="button"
                            className="inst-drawer-task-main"
                            onClick={() => onOpenTask(task.id)}
                          >
                            <span className="inst-drawer-task-title" data-tooltip={task.title}>
                              {task.title}
                            </span>
                            <span className="inst-drawer-task-meta">
                              <span className="inst-code-tag">{task.code}</span>
                              {taskScope === 'all' ? (
                                <span
                                  className="inst-drawer-task-owner"
                                  data-tooltip={task.agent_name}
                                >
                                  {task.agent_name}
                                </span>
                              ) : null}
                              <span className="inst-meta-time">
                                {formatShortDate(task.updated_at)}
                              </span>
                            </span>
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </>
          ) : (
            <div className="inst-drawer-scroll">
              {activeAgent ? (
                <div className="inst-details-pane">
                  <section className="inst-details-group">
                    <div className="inst-details-head">
                      <span className="inst-section-eyebrow">模型与预算</span>
                      <button
                        type="button"
                        className="inst-inline-link"
                        onClick={() => onOpenAgentConfig(activeAgent.id)}
                      >
                        <span>配置</span>
                        <ShellIcon name="chevronRight" className="inst-icon-xs" />
                      </button>
                    </div>
                    <dl className="inst-details-kv">
                      <div className="inst-details-kv-row">
                        <dt>岗位</dt>
                        <dd data-tooltip={activeAgent.role_title}>{activeAgent.role_title}</dd>
                      </div>
                      <div className="inst-details-kv-row">
                        <dt>部门</dt>
                        <dd>{activeAgent.division}</dd>
                      </div>
                      <div className="inst-details-kv-row">
                        <dt>模型</dt>
                        <dd className="inst-mono-val" data-tooltip={activeModelLabel}>
                          {activeModelLabel}
                        </dd>
                      </div>
                      <div className="inst-details-kv-row">
                        <dt>本月预算</dt>
                        <dd className="inst-num-val">
                          {formatCnyAmount(agentSpend)} / {formatCnyAmount(agentBudget)}
                        </dd>
                      </div>
                    </dl>
                    <div className="inst-budget-track" aria-label={`预算已使用 ${agentBudgetPct}%`}>
                      <span
                        className="inst-budget-fill"
                        style={{ width: `${agentBudgetPct}%` }}
                      />
                    </div>
                  </section>

                  <section className="inst-details-group">
                    <div className="inst-details-head">
                      <span className="inst-section-eyebrow">
                        绑定技能 ({agentSkills.length})
                      </span>
                      <button
                        type="button"
                        className="inst-inline-link"
                        onClick={() => onNavigateSection('skills')}
                      >
                        <span>技能池</span>
                        <ShellIcon name="chevronRight" className="inst-icon-xs" />
                      </button>
                    </div>
                    {agentSkills.length === 0 ? (
                      <p className="inst-details-empty">暂未绑定专属技能</p>
                    ) : (
                      <div className="inst-details-skill-tags">
                        {agentSkills.map((sk) => (
                          <span
                            key={sk.id}
                            className="inst-details-skill-tag"
                            data-tooltip={`${sk.name} (${sk.version}) · ${sk.description}`}
                          >
                            {sk.name}
                          </span>
                        ))}
                      </div>
                    )}
                  </section>

                  <section className="inst-details-group">
                    <div className="inst-details-head">
                      <span className="inst-section-eyebrow">最近 5 次运行</span>
                    </div>
                    {agentRecentRuns.length === 0 ? (
                      <p className="inst-details-empty">暂无最近运行记录</p>
                    ) : (
                      <ul className="inst-details-runs">
                        {agentRecentRuns.map((run) => {
                          const st = taskStatusMeta(run.status);
                          const eng = formatEngineModeLabel(run.engine_mode, run.model_label);
                          return (
                            <li key={run.id} className="inst-details-run-row">
                              <button
                                type="button"
                                className="inst-details-run-btn"
                                onClick={() => {
                                  if (run.task_id) {
                                    onOpenTask(run.task_id);
                                  } else {
                                    onOpenAgentConfig(activeAgent.id);
                                  }
                                }}
                              >
                                <span className={`inst-task-status-icon is-${st.tone}`} aria-hidden="true">
                                  <ShellIcon name={st.icon} className="inst-icon-xs" />
                                </span>
                                <span className="inst-details-run-copy">
                                  <span className="inst-details-run-title" data-tooltip={run.summary}>
                                    {run.summary || run.trigger}
                                  </span>
                                  <span className="inst-details-run-meta">
                                    <span>{eng || run.trigger}</span>
                                    <span>{formatDurationMs(run.duration_ms)}</span>
                                    <span>{formatRelativeTime(run.finished_at || run.started_at)}</span>
                                  </span>
                                </span>
                              </button>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </section>
                </div>
              ) : (
                <div className="inst-drawer-empty">
                  <p>请先选择一位研究员</p>
                </div>
              )}
            </div>
          )}
        </aside>
      ) : null}
    </div>
  );
}
