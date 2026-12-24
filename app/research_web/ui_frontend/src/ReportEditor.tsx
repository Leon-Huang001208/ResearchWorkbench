import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  Tabs,
  TightSelect,
  ToggleSwitch,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { ReportOfficeSync } from './ReportOfficeSync';
import { ReportExternalAgentsModal } from './ReportExternalAgentsModal';
import { RunCollaborationSection } from './ReportOrchestrationPanel';
import { RunQualityReviewSection } from './ReportQualityReviewPanel';
import { RunAccessCollabSection } from './ReportAccessCollabPanel';
import { RunKnowledgeIngestSection } from './ReportKnowledgeInsightsPanel';
import { RunDeliveryExecutionSection } from './ReportDeliveryPlanPanel';
import {
  applyAgentJob,
  cancelAgentJob,
  editorScenarioKey,
  editorScenarioLabel,
  executeExternalAgentJob,
  fetchAgentJob,
  fetchExternalAgents,
  fetchPreviewStatus,
  hasOfficeChangesSince,
  listRunAgentJobs,
  readLayoutPrefs,
  renderDocumentPreview,
  reportRequest,
  writeLayoutPrefs,
  type AgentExecutionJob,
  type Assignment,
  type DocumentPreviewStatus,
  type DraftFile,
  type EditorLayoutMode,
  type EditorLayoutPrefs,
  type ExternalAgentProfile,
  type Period,
} from './report-editor-api';

interface Connection {
  id: string;
  label: string;
  revoked: boolean;
  expires_at: number | null;
}

interface Change {
  id: string;
  value: string;
  bold?: boolean;
  size?: number;
  after?: number;
  align?: string;
}

function SeriesPreview({ data }: { data: number[] }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const low = data.reduce((a, b) => Math.min(a, b), Infinity);
  const high = data.reduce((a, b) => Math.max(a, b), -Infinity);
  useEffect(() => {
    const element = canvas.current;
    const context = element?.getContext('2d');
    if (!element || !context) return;
    context.clearRect(0, 0, element.width, element.height);
    context.strokeStyle = getComputedStyle(element).color;
    context.lineWidth = 2;
    context.beginPath();
    data.forEach((value, index) => {
      const x = 4 + ((element.width - 8) * index) / (data.length - 1);
      const y =
        high === low
          ? element.height / 2
          : 4 + ((element.height - 8) * (high - value)) / (high - low);
      context.lineTo(x, y);
    });
    context.stroke();
  }, [data, high, low]);
  if (data.length < 2) return null;
  return (
    <div className="rwb-re-series-box rwb-stack-xs">
      <small>
        系列走势 · {data.length} 点 · 最低 {low} · 最高 {high}
      </small>
      <canvas ref={canvas} width={640} height={140} aria-label="当前图表系列走势" />
    </div>
  );
}

const pageSize = 80;
const ALL_SECTIONS = '__ALL__';
const origins: Record<string, string> = {
  history: '历史报告',
  template: '项目模板',
  scratch: '从零创建',
  smart_update: '智能更新',
  upload: '上传原稿',
  artifact: '报告原稿',
  research: '研究成果',
  office: 'Office 回传',
  web: '网页编辑',
  agent: '采纳 Agent 建议',
  harness: '外部 Agent 改稿',
};

const LAYOUT_OPTIONS = [
  { value: 'three_pane', label: '三栏' },
  { value: 'focus', label: '全屏' },
  { value: 'split_agent', label: '对话预览' },
] as const;

const QUICK_PROMPTS = [
  { label: '润色表达', text: '润色本段文字，使其更符合专业卖方研究报告的机构表达口径，逻辑紧凑、措辞克制。' },
  { label: '精简要点', text: '在不丢失核心观点和数据的前提下，将本段压缩约 30%，提炼为更凝练的结论句。' },
  { label: '核对逻辑', text: '检查本段的因果推导与表述严谨性，修正模糊或口语化表述，补充必要过渡。' },
  { label: '管理层摘要', text: '将本段改写为面向管理层的核心摘要，先给结论再给支撑依据。' },
];

type RightTab = 'ai' | 'review' | 'delivery';
type CanvasMode = 'edit' | 'pdf';
type AgentTaskKind = 'rewrite_object' | 'section_review' | 'custom_prompt';

export interface ReportEditorSeriesHeader {
  workflowName: string;
  runs: Period[];
  activeRunId: string;
  onSelectRun: (runId: string) => void;
  onOpenGovernance: () => void;
  onTriggerPeriod?: () => void;
}

export function ReportEditor({
  initial,
  api,
  title,
  seriesHeader,
}: {
  initial: Period;
  api: string;
  title: string;
  seriesHeader?: ReportEditorSeriesHeader;
}) {
  const [run, setRun] = useState(initial);
  const versions = run.editor!.versions;
  const filenames = Object.keys(versions);
  const [filename, setFilename] = useState(
    () =>
      initial.editor?.assignment?.filename ||
      filenames.find((name) => /\.(docx|pptx|md|markdown)$/i.test(name)) ||
      filenames[0],
  );
  const [file, setFile] = useState<DraftFile>();
  const [group, setGroup] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const [active, setActive] = useState('');
  const [changes, setChanges] = useState<Record<string, Change>>({});
  const [book, setBook] = useState('');
  const [instruction, setInstruction] = useState('');
  const [connections, setConnections] = useState<Connection[]>([]);
  const [connectionError, setConnectionError] = useState('');
  const [grant, setGrant] = useState('');
  const sending = useRef<AbortController | undefined>(undefined);
  const [notes, setNotes] = useState('');
  const [busy, setBusy] = useState(false);
  const [smartUpdateBusy, setSmartUpdateBusy] = useState(false);
  const [proposingRule, setProposingRule] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [officePending, setOfficePending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [collision, setCollision] = useState<DraftFile>();
  const [resolutions, setResolutions] = useState<Record<string, string>>({});
  const scenario = editorScenarioKey(filename, run.status, run.final);
  const [layoutPrefs, setLayoutPrefs] = useState<EditorLayoutPrefs>(() =>
    readLayoutPrefs(scenario),
  );
  const [rightTab, setRightTab] = useState<RightTab>('ai');
  const [canvasMode, setCanvasMode] = useState<CanvasMode>('edit');

  // Pluggable External Agents state
  const [agents, setAgents] = useState<ExternalAgentProfile[]>([]);
  const [selectedAgentId, setSelectedAgentId] = useState('');
  const [agentsModalOpen, setAgentsModalOpen] = useState(false);
  const [agentTaskKind, setAgentTaskKind] = useState<AgentTaskKind>('rewrite_object');
  const [preserveNumbers, setPreserveNumbers] = useState(false);
  const [activeJob, setActiveJob] = useState<AgentExecutionJob | null>(null);
  const [editableProposal, setEditableProposal] = useState('');
  const [recentJobs, setRecentJobs] = useState<AgentExecutionJob[]>([]);
  const [agentRunning, setAgentRunning] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);

  // LibreOffice PDF / Page Preview state
  const [previewInfo, setPreviewInfo] = useState<DocumentPreviewStatus | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const [previewNonce, setPreviewNonce] = useState(0);

  const loadId = useRef(0);
  const upload = useRef<HTMLInputElement>(null);
  const base = api + '/report-runs/' + run.id;
  const url = base + '/editor/' + encodeURIComponent(filename);
  const count = Object.keys(changes).length;
  const pendingRevision = count ? file?.revision : undefined;
  const cancelled = run.status === 'cancelled';
  const locked = cancelled || run.final === 'finalized' || run.final === 'invalidated';
  const assignment = run.editor?.assignment;
  const smartUpdate = run.editor?.smart_update;
  const unsent = assignment?.grant_id === 'webhook' && !assignment.sent && !busy;
  const frozen = locked || busy || syncing || !!collision || !!assignment;
  const history = versions[filename];
  const books = filenames.filter(
    (name) => name.toLowerCase().endsWith('.xlsx') && name !== filename,
  );
  const workbook = book || books.find((name) => name.includes('图表')) || books[0];
  const isSpreadsheet = filename.toLowerCase().endsWith('.xlsx');
  const isOfficeFile = /\.(docx|pptx|xlsx)$/i.test(filename);
  const groups = useMemo(() => [...new Set(file?.items.map((item) => item.group))], [file]);
  const visible = useMemo(
    () =>
      file?.items.filter((item) =>
        search
          ? [item.group, item.label, item.value, item.source]
              .join(' ')
              .toLowerCase()
              .includes(search.toLowerCase())
          : group === ALL_SECTIONS || item.group === group,
      ) || [],
    [file, group, search],
  );
  const unfilled = useMemo(
    () =>
      file?.items.filter(
        (item) =>
          ['text', 'chart_text', 'string'].includes(item.kind) &&
          /\{\{[^}]+\}\}/.test(item.value),
      ).length,
    [file],
  );
  const current = file?.items.find((item) => item.id === active);
  const series = useMemo(() => {
    const match = active.match(/^(.+:s\d+:(?:val|yVal):)\d+$/);
    if (!file || !match) return [];
    return file.items
      .filter((i) => i.id.startsWith(match[1]))
      .map((i) => changes[i.id]?.value ?? i.value)
      .filter((v) => v.trim())
      .map(Number)
      .filter(Number.isFinite);
  }, [file, active, changes]);
  const pageCount = Math.ceil(visible.length / pageSize);
  const selectedAgent = useMemo(
    () => agents.find((a) => a.id === selectedAgentId) || agents.find((a) => a.available),
    [agents, selectedAgentId],
  );

  const loadAgents = useCallback(async () => {
    try {
      const res = await fetchExternalAgents(api, run.workflow);
      setAgents(res.items);
      setSelectedAgentId((prev) =>
        prev && res.items.some((it) => it.id === prev)
          ? prev
          : res.effective_default_agent_id || res.items[0]?.id || '',
      );
    } catch {
      // Keep editor usable even if agent probe endpoint is unreachable
    }
  }, [api, run.workflow]);

  useEffect(() => {
    void loadAgents();
  }, [loadAgents]);

  useEffect(() => {
    listRunAgentJobs(api, run.id)
      .then((res) => setRecentJobs(res.items || []))
      .catch(() => {});
  }, [api, run.id]);

  // Poll active external agent job
  useEffect(() => {
    if (!activeJob || activeJob.status !== 'running') {
      setAgentRunning(false);
      return;
    }
    setAgentRunning(true);
    let stopped = false;
    const tickTimer = window.setInterval(() => {
      setElapsedSec(Math.max(0, Math.floor((Date.now() - activeJob.started_at * 1000) / 1000)));
    }, 1000);
    let pollTimer: number;
    async function poll() {
      try {
        const latest = await fetchAgentJob(api, activeJob!.job_id);
        if (stopped) return;
        setActiveJob(latest);
        if (latest.status === 'completed') {
          setEditableProposal(latest.proposed_text || '');
          setAgentRunning(false);
          setRecentJobs((prev) => [latest, ...prev.filter((j) => j.job_id !== latest.job_id)].slice(0, 15));
          notifyToast(`${latest.agent_name} 已完成执行，可核对建议并一键写入`, { tone: 'success' });
          return;
        }
        if (latest.status === 'failed' || latest.status === 'cancelled') {
          setAgentRunning(false);
          setRecentJobs((prev) => [latest, ...prev.filter((j) => j.job_id !== latest.job_id)].slice(0, 15));
          return;
        }
      } catch (err) {
        if (!stopped) setError((err as Error).message);
      }
      if (!stopped) pollTimer = window.setTimeout(poll, 1200);
    }
    pollTimer = window.setTimeout(poll, 900);
    return () => {
      stopped = true;
      window.clearInterval(tickTimer);
      window.clearTimeout(pollTimer);
    };
  }, [activeJob, api]);

  // Fetch preview status when switching to PDF mode or file changes
  const triggerPreviewRender = useCallback(
    async (force = false) => {
      setPreviewLoading(true);
      setPreviewError('');
      try {
        const status = await fetchPreviewStatus(api, run.id, filename);
        if (!status.available) {
          setPreviewInfo(status);
          return;
        }
        const rendered = await renderDocumentPreview(api, run.id, filename, force);
        setPreviewInfo(rendered);
        setPreviewNonce((n) => n + 1);
      } catch (err) {
        setPreviewError((err as Error).message || '生成 PDF 成品预览失败');
      } finally {
        setPreviewLoading(false);
      }
    },
    [api, run.id, filename],
  );

  useEffect(() => {
    if (canvasMode === 'pdf' && file) {
      void triggerPreviewRender(false);
    }
  }, [canvasMode, file?.revision, triggerPreviewRender, file]);

  async function handleRunExternalAgent() {
    if (!file || !selectedAgent || !instruction.trim() || agentRunning) return;
    if (agentTaskKind === 'rewrite_object' && (!current || current.kind !== 'text')) {
      setError('请先在文档画布中点击选中一个正文段落，或切换为「整节质检 / 自由指令」');
      return;
    }
    setError('');
    setNotice('');
    setAgentRunning(true);
    setElapsedSec(0);
    try {
      const job = await executeExternalAgentJob(api, run.id, {
        agent_id: selectedAgent.id,
        filename,
        revision: file.revision,
        task_kind: agentTaskKind,
        object_id: current?.id || '',
        section_group: current?.group || group || '',
        instruction: instruction.trim(),
        preserve_numbers: preserveNumbers,
        wait_seconds: 1.5,
      });
      setActiveJob(job);
      if (job.status === 'handoff') {
        setAgentRunning(false);
        setEditableProposal(job.original_text || '');
        if (job.handoff_prompt) {
          navigator.clipboard?.writeText(job.handoff_prompt).catch(() => {});
        }
        notifyToast(
          job.app_launched
            ? `已唤起 ${job.agent_name} 并复制任务提示词，粘贴执行后把结果贴回下方即可写入稿件`
            : `已生成 ${job.agent_name} 任务提示词并复制到剪贴板`,
          { tone: 'info' },
        );
        setRecentJobs((prev) => [job, ...prev.filter((j) => j.job_id !== job.job_id)].slice(0, 15));
      } else if (job.status === 'completed') {
        setEditableProposal(job.proposed_text || '');
        setAgentRunning(false);
        setRecentJobs((prev) => [job, ...prev.filter((j) => j.job_id !== job.job_id)].slice(0, 15));
      } else if (job.status === 'failed') {
        setAgentRunning(false);
      }
    } catch (err) {
      setAgentRunning(false);
      setError((err as Error).message || '调用外部 Agent 失败');
    }
  }

  async function handleCancelExternalJob() {
    if (!activeJob) return;
    try {
      const updated = await cancelAgentJob(api, activeJob.job_id);
      setActiveJob(updated);
      setAgentRunning(false);
      notifyToast('已取消外部 Agent 执行', { tone: 'info' });
    } catch (err) {
      setError((err as Error).message || '取消任务失败');
    }
  }

  async function handleApplyExternalJob() {
    if (!activeJob || !file) return;
    setBusy(true);
    setError('');
    try {
      const res = await applyAgentJob(api, activeJob.job_id, {
        revision: file.revision,
        override_text: editableProposal,
        preserve_numbers: preserveNumbers,
      });
      setRun(res.run);
      setActiveJob(res.job);
      await read();
      notifyToast(`已采纳 ${res.job.agent_name} 建议并写入 ${filename}`, { tone: 'success' });
      setNotice(`已采纳 ${res.job.agent_name} 的改写并生成新版本`);
    } catch (err) {
      setError((err as Error).message || '写入稿件失败');
    } finally {
      setBusy(false);
    }
  }

  async function handleSmartImpact(itemId: string, action: 'accept' | 'dismiss') {
    if (!file || smartUpdateBusy) return;
    setSmartUpdateBusy(true);
    setError('');
    try {
      const res = await reportRequest<{ revision: string; run: Period }>(
        base + '/smart-update/apply-item',
        {
          method: 'POST',
          body: JSON.stringify({
            revision: file.revision,
            item_ids: [itemId],
            action,
          }),
        },
      );
      setRun(res.run);
      await read();
      setNotice(action === 'accept' ? '已采纳智能更新建议并保存新版' : '已忽略该条更新建议');
    } catch (err) {
      setError((err as Error).message || '处理智能更新项失败');
    } finally {
      setSmartUpdateBusy(false);
    }
  }

  async function promoteEditToLongTermRule() {
    if (!current || current.kind !== 'text') return;
    const editedVal = changes[current.id]?.value;
    if (!editedVal || editedVal.trim() === current.value.trim()) return;
    setProposingRule(true);
    setError('');
    try {
      await reportRequest(api + '/report-style-rules', {
        method: 'POST',
        body: JSON.stringify({
          mode: 'propose_from_diff',
          section_scope: current.group || '全部章节',
          before_text: current.value,
          after_text: editedVal,
          workflow_ids: [run.workflow],
        }),
      });
      setNotice('已从本次修改提炼为待确认长期规则，可在模板库「风格与长期规则」确认后生效');
    } catch (err) {
      setError((err as Error).message || '提炼长期规则失败');
    } finally {
      setProposingRule(false);
    }
  }

  const read = useCallback(
    async (reset = false, editedRevision?: string) => {
      const ticket = ++loadId.current;
      const latest = await reportRequest<DraftFile>(url);
      if (ticket !== loadId.current) return;
      setRun(latest.run);
      setError('');
      if (editedRevision && latest.revision !== editedRevision) {
        setCollision(latest);
        setResolutions({});
        return latest;
      }
      setFile(latest);
      const uniqueGroups = [...new Set(latest.items.map((i) => i.group))];
      const defaultGroup =
        !filename.toLowerCase().endsWith('.xlsx') && uniqueGroups.length > 1
          ? ALL_SECTIONS
          : latest.items[0]?.group || '';
      setGroup((prev) =>
        !reset && (prev === ALL_SECTIONS || latest.items.some((i) => i.group === prev))
          ? prev
          : defaultGroup,
      );
      return latest;
    },
    [url, filename],
  );

  useEffect(() => {
    setFile(undefined);
    setError('');
    setNotice('');
    setSearch('');
    setPage(0);
    setActive('');
    setBook('');
    setPreviewInfo(null);
    let stopped = false;
    read(true).catch((e) => {
      if (!stopped) setError(e.message);
    });
    return () => {
      stopped = true;
      loadId.current++;
    };
  }, [read]);

  useEffect(() => {
    if (!count && !officePending) return;
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = '';
    }
    const navigation = (window as Window & { navigation?: EventTarget }).navigation;
    function leaving(event: Event) {
      const target = event as Event & { hashChange: boolean };
      if (
        target.hashChange &&
        target.cancelable &&
        !window.confirm('离开将丢失未保存的修改并断开 Office 关联，确认离开？')
      ) {
        event.preventDefault();
      }
    }
    navigation?.addEventListener('navigate', leaving);
    window.addEventListener('beforeunload', warn);
    return () => {
      navigation?.removeEventListener('navigate', leaving);
      window.removeEventListener('beforeunload', warn);
    };
  }, [count, officePending]);

  useEffect(() => {
    setLayoutPrefs(readLayoutPrefs(scenario));
  }, [scenario]);

  function updateLayoutPrefs(patchPrefs: Partial<EditorLayoutPrefs>) {
    setLayoutPrefs((prev) => {
      const next: EditorLayoutPrefs = { ...prev, ...patchPrefs };
      if (patchPrefs.layout === 'focus') {
        next.leftCollapsed = true;
        if (patchPrefs.rightCollapsed === undefined) next.rightCollapsed = true;
      } else if (patchPrefs.layout === 'split_agent') {
        next.leftCollapsed = true;
        next.rightCollapsed = false;
      } else if (patchPrefs.layout === 'three_pane' && prev.layout !== 'three_pane') {
        next.leftCollapsed = false;
        next.rightCollapsed = false;
      }
      writeLayoutPrefs(scenario, next);
      return next;
    });
  }

  useEffect(() => {
    if (locked) return;
    const controller = new AbortController();
    reportRequest<{ items: Connection[]; allowed: boolean; dev_preview?: boolean }>(
      api.replace(/\/research$/, '/server/me/mcp-tokens'),
      { signal: controller.signal },
    )
      .then((result) => {
        if (!result.allowed || result.dev_preview) return;
        setConnections(
          result.items.filter(
            (item) => !item.revoked && (!item.expires_at || item.expires_at * 1000 > Date.now()),
          ),
        );
      })
      .catch(() => {
        if (!controller.signal.aborted) setConnectionError('无法读取个人 MCP 连接');
      });
    return () => controller.abort();
  }, [api, locked]);

  useEffect(() => {
    setGrant('');
  }, [file?.webhook?.id]);

  useEffect(() => {
    if (!assignment || busy || collision) return;
    let stopped = false;
    let timer: number;
    async function check(task: Assignment) {
      try {
        const latest = await reportRequest<Pick<Period, 'editor'>>(base);
        if (stopped) return;
        if (latest.editor?.assignment?.task_id !== task.task_id) {
          const updated = await read(false, pendingRevision);
          if (!updated || stopped) return;
          const saved = updated.run.editor?.versions[task.filename]?.some(
            (v) => v.task_id === task.task_id,
          );
          setNotice(saved ? 'Agent 已写入草稿 · ' + task.filename : '任务已结束，请核对最新版');
          if (saved) setInstruction('');
          return;
        }
        if (latest.editor?.assignment?.sent && !task.sent) {
          setRun((previous) => ({
            ...previous,
            editor: { ...previous.editor!, assignment: { ...task, sent: true } },
          }));
          return;
        }
      } catch (err) {
        if (!stopped) setError((err as Error).message);
      }
      if (!stopped) timer = window.setTimeout(() => check(task), 3000);
    }
    void check(assignment);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [assignment, base, busy, collision, pendingRevision, read]);

  async function perform(action: () => Promise<unknown>) {
    if (busy || syncing) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await action();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function patch(id: string, value: string, extra: Partial<Change> = {}) {
    setChanges((previous) => ({ ...previous, [id]: { ...previous[id], id, value, ...extra } }));
    setNotice('');
  }

  async function save(refresh = false) {
    if (!file) return;
    const edits = Object.values(changes);
    try {
      const response = await reportRequest<{ run: Period; matched?: number; missing?: number }>(
        url,
        {
          method: 'PATCH',
          body: JSON.stringify({
            revision: file.revision,
            edits,
            origin: 'web',
            ...(refresh ? { workbook, workbook_revision: versions[workbook].at(-1)?.sha } : {}),
          }),
        },
      );
      setRun(response.run);
      setChanges({});
      setNotice(
        refresh
          ? '匹配 ' + response.matched + ' 个数据点，' + response.missing + ' 个缺少来源，保留原值'
          : '已保存本期修订',
      );
      await read();
    } catch (err) {
      const latest = await reportRequest<DraftFile>(url);
      if (latest.revision !== file.revision && count) {
        setCollision(latest);
        setResolutions({});
      } else throw err;
    }
  }

  async function addWorkbook(input: File) {
    const form = new FormData();
    form.set('file', input);
    form.set('revision', 'new');
    form.set('base', 'new');
    await reportRequest(base + '/editor/' + encodeURIComponent(input.name) + '/office', {
      method: 'POST',
      body: form,
    });
    const latest = await read();
    setBook(input.name);
    setNotice(
      latest?.revision === file?.revision
        ? '已加入本期底稿 · ' + input.name
        : '已加入底稿，当前稿件已有新修订，请重新核对后送审',
    );
  }

  async function review(decision: 'submit' | 'approve' | 'reject') {
    const submit = decision === 'submit';
    if (!file || file.revision !== versions[filename].at(-1)?.sha) {
      await read();
      throw new Error('稿件已有新修订，请重新核对后送审');
    }
    const body = submit
      ? Object.fromEntries(filenames.map((name) => [name, versions[name].at(-1)?.sha]))
      : { decision, notes, redispatch: false, expected_updated_at: run.updated };
    await reportRequest(base + (submit ? '/editor/submit' : '/review'), {
      method: 'POST',
      body: JSON.stringify(body),
    });
    setNotes('');
    await read();
    setNotice(
      submit ? '已提交审阅' : decision === 'approve' ? '已定稿，可下载交付文件' : '已退回本期修订',
    );
  }

  async function cancelTask(task: Assignment) {
    try {
      await reportRequest(base + '/agent-tasks/' + task.task_id, { method: 'DELETE' });
      setNotice('已撤销改稿任务');
    } finally {
      await read(false, pendingRevision);
    }
  }

  async function rewrite() {
    if (!file || !current || count || frozen || !grant) return;
    if (grant === 'webhook' && !file.webhook) return;
    const ticket = loadId.current;
    const task = await reportRequest<Assignment>(url + '/agent', {
      method: 'POST',
      body: JSON.stringify({
        revision: file.revision,
        object_id: current.id,
        instruction: instruction.trim(),
        grant_id: grant,
        webhook_id: grant === 'webhook' ? file.webhook?.id : undefined,
      }),
    }).catch(async (err) => {
      await read();
      throw err;
    });
    if (ticket !== loadId.current) return;
    setRun({ ...run, editor: { ...run.editor!, assignment: task } });
    if (grant === 'webhook') await sendWebhook(task);
  }

  async function sendWebhook(task: Assignment) {
    const controller = new AbortController();
    sending.current = controller;
    const timeout = window.setTimeout(() => controller.abort(), 120000);
    try {
      await reportRequest(base + '/agent-result', {
        method: 'POST',
        signal: controller.signal,
        body: JSON.stringify({ task_id: task.task_id, grant_id: 'webhook' }),
      });
    } catch (err) {
      if (
        !controller.signal.aborted &&
        err instanceof Error &&
        'code' in err &&
        typeof err.code === 'string'
      ) {
        await read(false, pendingRevision);
        if (err.code === 'report_task_sent') return;
        throw err;
      }
      await cancelTask(task);
      if (controller.signal.aborted) return;
      setNotice('');
      throw err;
    } finally {
      window.clearTimeout(timeout);
      sending.current = undefined;
    }
    await read(false, pendingRevision);
    setInstruction('');
    setNotice('Agent 已写入草稿 · ' + task.filename);
  }

  const selection = current && (changes[active]?.value ?? current.value);
  const changedItems = Object.values(changes);
  const latestItems = new Map(collision?.items.map((item) => [item.id, item]));
  const nativeConflict =
    collision &&
    file &&
    hasOfficeChangesSince(collision.run.editor!.versions[filename], file.revision);
  const conflicts = collision
    ? changedItems.filter((edit) => {
        const before = file?.items.find((i) => i.id === edit.id);
        const latest = latestItems.get(edit.id);
        if (!before || !latest || latest.kind !== before.kind) return true;
        return (['value', 'bold', 'align', 'size', 'after'] as const).some(
          (key) =>
            edit[key] !== undefined &&
            edit[key] !== before[key] &&
            latest[key] !== before[key] &&
            latest[key] !== edit[key],
        );
      })
    : [];

  const creation = run.editor?.creation;
  const showOutlinePane = layoutPrefs.layout === 'three_pane' && !layoutPrefs.leftCollapsed;
  const showAssistantPane =
    layoutPrefs.layout === 'split_agent' || !layoutPrefs.rightCollapsed;
  const editorGridClass = [
    'rwb-report-editor',
    `is-layout-${layoutPrefs.layout}`,
    !showOutlinePane ? 'is-left-collapsed' : '',
    !showAssistantPane ? 'is-right-collapsed' : '',
  ]
    .filter(Boolean)
    .join(' ');

  if (run.final === 'invalidated') {
    return <StateView variant="error" title="定稿文件校验失败，请核对原件" />;
  }

  return (
    <div className="rwb-re-studio rwb-stack-sm">
      <header className="rwb-report-toolbar rwb-re-studio-bar">
        <div className="rwb-action-row rwb-re-title-group">
          {!count && (
            <a
              className="rwb-re-back-link"
              href="#/reports"
              data-tooltip="返回报告列表"
            >
              <ShellIcon name="arrowLeft" />
              <span>返回</span>
            </a>
          )}
          <h1 className="rwb-re-doc-title" data-tooltip={seriesHeader?.workflowName || title}>
            {seriesHeader?.workflowName || title}
          </h1>
          {seriesHeader && seriesHeader.runs.length > 0 ? (
            <div className="rwb-re-period-select" data-editor-period-select="">
              <TightSelect
                name="editor_period_select"
                label="切换期次"
                value={seriesHeader.activeRunId}
                options={seriesHeader.runs.map((item): [string, string] => [
                  item.id,
                  item.period || new Date(item.updated * 1000).toLocaleDateString('zh-CN'),
                ])}
                onChange={(nextRunId) => {
                  if (nextRunId && nextRunId !== seriesHeader.activeRunId) {
                    seriesHeader.onSelectRun(nextRunId);
                  }
                }}
              />
            </div>
          ) : (
            <span className="rwb-re-period-chip">{run.period}</span>
          )}
          <Badge tone={run.final === 'finalized' ? 'success' : run.status === 'awaiting_review' ? 'info' : 'neutral'}>
            {cancelled
              ? '已取消'
              : locked
                ? '已定稿'
                : run.status === 'awaiting_review'
                  ? '待审阅'
                  : '编辑中'}
          </Badge>
        </div>

        <div className="rwb-action-row rwb-re-bar-controls">
          <SegmentedControl
            label="画布视图"
            hideLegend
            size="sm"
            value={canvasMode}
            options={[
              { value: 'edit', label: '文档编辑' },
              { value: 'pdf', label: 'PDF 预览' },
            ]}
            onChange={(val) => setCanvasMode(val as CanvasMode)}
          />

          <div className="rwb-re-agent-pill">
            <TightSelect
              name="editor_external_agent"
              label="切换外部 Agent"
              value={selectedAgentId}
              options={
                agents.length
                  ? agents.map((ag): [string, string] => [
                      ag.id,
                      ag.available ? ag.name : `${ag.name}（不可用）`,
                    ])
                  : [['', '外部 Agent']]
              }
              onChange={(val) => {
                if (val) setSelectedAgentId(val);
              }}
            />
            <Button
              size="sm"
              variant="ghost"
              aria-label="管理外部 Agent"
              data-tooltip="添加、切换或测试任意外部 Agent"
              onClick={() => setAgentsModalOpen(true)}
            >
              <ShellIcon name="sliders" />
            </Button>
          </div>

          <SegmentedControl
            label="编辑布局"
            hideLegend
            size="sm"
            value={layoutPrefs.layout}
            options={LAYOUT_OPTIONS.map((opt) => ({ value: opt.value, label: opt.label }))}
            onChange={(next) => updateLayoutPrefs({ layout: next as EditorLayoutMode })}
          />

          {layoutPrefs.layout === 'three_pane' && (
            <Button
              size="sm"
              variant="ghost"
              aria-label={layoutPrefs.leftCollapsed ? '展开大纲栏' : '收起大纲栏'}
              data-tooltip={`${layoutPrefs.leftCollapsed ? '展开' : '收起'}大纲与文件栏（记住于${editorScenarioLabel(scenario)}）`}
              aria-pressed={!layoutPrefs.leftCollapsed}
              onClick={() => updateLayoutPrefs({ leftCollapsed: !layoutPrefs.leftCollapsed })}
            >
              <ShellIcon name="sidebar" />
            </Button>
          )}

          {layoutPrefs.layout !== 'split_agent' && (
            <Button
              size="sm"
              variant="ghost"
              aria-label={layoutPrefs.rightCollapsed ? '展开助手栏' : '收起助手栏'}
              data-tooltip={`${layoutPrefs.rightCollapsed ? '展开' : '收起'}助手与审阅栏（记住于${editorScenarioLabel(scenario)}）`}
              aria-pressed={!layoutPrefs.rightCollapsed}
              onClick={() => updateLayoutPrefs({ rightCollapsed: !layoutPrefs.rightCollapsed })}
            >
              <ShellIcon name="panel" />
            </Button>
          )}

          {count > 0 && (
            <Button
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={() => {
                loadId.current++;
                setChanges({});
                if (collision) {
                  setFile(collision);
                  setRun(collision.run);
                  setCollision(undefined);
                }
              }}
            >
              撤销
            </Button>
          )}

          {!locked && (
            <Button
              size="sm"
              variant="primary"
              pending={busy}
              disabled={!count || frozen}
              onClick={() => perform(() => save())}
            >
              <ShellIcon name="save" />
              保存{count ? ` (${count})` : ''}
            </Button>
          )}

          {seriesHeader?.onOpenGovernance && (
            <Button
              size="sm"
              variant="ghost"
              data-studio-open-governance=""
              data-tooltip="打开流程与治理抽屉"
              onClick={seriesHeader.onOpenGovernance}
            >
              <ShellIcon name="settings" />
              <span>流程与治理</span>
            </Button>
          )}
        </div>
      </header>

      {error && (
        <StatusBanner
          tone="danger"
          actions={!count && <Button size="sm" onClick={() => perform(() => read())}>重试</Button>}
        >
          {error}
        </StatusBanner>
      )}
      {notice && <StatusBanner tone="info">{notice}</StatusBanner>}
      {assignment && (
        <StatusBanner
          tone="info"
          actions={
            <>
              {unsent && (
                <Button size="sm" onClick={() => perform(() => sendWebhook(assignment))}>
                  继续发送
                </Button>
              )}
              <Button
                size="sm"
                disabled={busy && !sending.current}
                onClick={() =>
                  busy ? sending.current?.abort() : perform(() => cancelTask(assignment))
                }
              >
                撤销任务
              </Button>
            </>
          }
        >
          {assignment.filename} ·{' '}
          {assignment.grant_id === 'webhook'
            ? unsent
              ? '改稿任务待发送至项目 Webhook'
              : '等待项目 Webhook 返回改稿'
            : '等待外部 Agent 调用 get_report_edit_task 并写回，可关闭页面'}
        </StatusBanner>
      )}
      {run.notes && <StatusBanner tone="info">审阅意见 · {run.notes}</StatusBanner>}

      {nativeConflict && (
        <section className="rwb-stack-sm rwb-re-conflict-box">
          <h3>Office 已回传新版，请重新核对修改位置</h3>
          <p>下列修改仍在本页。请先复制要保留的内容，再打开新版。</p>
          {changedItems.map((edit) => (
            <p key={edit.id}>
              {file?.items.find((i) => i.id === edit.id)?.label} · {edit.value}
            </p>
          ))}
          <Button
            onClick={() => {
              setChanges({});
              setCollision(undefined);
              void perform(() => read(true));
            }}
          >
            放弃本轮修改并打开新版
          </Button>
        </section>
      )}

      {collision && !nativeConflict && (
        <section className="rwb-stack-sm rwb-re-conflict-box">
          <h3>稿件已有新版本，请核对改动</h3>
          {conflicts.map((edit) => (
            <div key={edit.id} className="rwb-stack-xs">
              <p>当前版本 · {latestItems.get(edit.id)?.value ?? '对象已移除'}</p>
              <p>我的修改 · {edit.value}</p>
              <Select
                value={resolutions[edit.id] || ''}
                onChange={(e) => setResolutions({ ...resolutions, [edit.id]: e.target.value })}
              >
                <option value="">选择处理方式</option>
                <option value="current">保留当前版本</option>
                {latestItems.has(edit.id) && <option value="mine">采用我的修改</option>}
              </Select>
            </div>
          ))}
          <Button
            disabled={conflicts.some((edit) => !resolutions[edit.id])}
            onClick={() => {
              setFile(collision);
              setRun(collision.run);
              const merged: Record<string, Change> = {};
              for (const edit of changedItems) {
                const before = file?.items.find((i) => i.id === edit.id);
                const latest = latestItems.get(edit.id);
                if (!before || !latest || resolutions[edit.id] === 'current') continue;
                merged[edit.id] = {
                  ...edit,
                  value: before.value === edit.value ? latest.value : edit.value,
                  bold: before.bold === edit.bold ? undefined : edit.bold,
                  size: before.size === edit.size ? undefined : edit.size,
                  after: before.after === edit.after ? undefined : edit.after,
                  align: before.align === edit.align ? undefined : edit.align,
                };
              }
              setChanges(merged);
              setCollision(undefined);
            }}
          >
            合并到草稿
          </Button>
        </section>
      )}

      {!file && !error && <StateView variant="loading" layout="split" title="正在读取稿件" />}

      {file && (
        <div
          className={editorGridClass}
          data-editor-layout={layoutPrefs.layout}
          data-editor-scenario={scenario}
        >
          {showOutlinePane && (
            <aside className="rwb-stack-md rwb-report-outline-pane">
              <section className="rwb-stack-xs">
                <div className="rwb-re-rail-head">
                  <h3>稿件</h3>
                  {!locked && (
                    <>
                      <input
                        type="file"
                        hidden
                        accept=".xlsx"
                        ref={upload}
                        onChange={(e) => {
                          const input = e.target.files?.[0];
                          e.target.value = '';
                          if (input) void perform(() => addWorkbook(input));
                        }}
                      />
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label="添加底稿"
                        data-tooltip="上传 Excel 底稿"
                        disabled={frozen || !!count}
                        onClick={() => upload.current?.click()}
                      >
                        <ShellIcon name="plus" />
                      </Button>
                    </>
                  )}
                </div>
                {filenames.map((name) => (
                  <Button
                    key={name}
                    size="sm"
                    variant="ghost"
                    aria-pressed={name === filename}
                    disabled={!!count || busy || syncing || officePending || !!assignment}
                    onClick={() => setFilename(name)}
                  >
                    <ShellIcon name={name.toLowerCase().endsWith('.xlsx') ? 'table' : 'document'} />
                    <span className="rwb-ellipsis" data-tooltip={name}>
                      {name}
                    </span>
                  </Button>
                ))}
              </section>

              <section className="rwb-stack-xs">
                <div className="rwb-re-rail-head">
                  <h3>文档大纲</h3>
                  <small>{groups.length}</small>
                </div>
                {!isSpreadsheet && groups.length > 1 && (
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-pressed={group === ALL_SECTIONS && !search}
                    onClick={() => {
                      setSearch('');
                      setGroup(ALL_SECTIONS);
                      setPage(0);
                      setActive('');
                      setCanvasMode('edit');
                    }}
                  >
                    <span className="rwb-ellipsis">全部正文</span>
                    <small className="rwb-re-outline-count">{file.items.length}</small>
                  </Button>
                )}
                {groups.map((name) => {
                  const secCount = file.items.filter((i) => i.group === name).length;
                  return (
                    <Button
                      key={name}
                      size="sm"
                      variant="ghost"
                      aria-pressed={group === name && !search}
                      onClick={() => {
                        setSearch('');
                        setGroup(name);
                        setPage(0);
                        setActive('');
                        setCanvasMode('edit');
                      }}
                    >
                      <span className="rwb-ellipsis" data-tooltip={name}>
                        {name}
                      </span>
                      <small className="rwb-re-outline-count">{secCount}</small>
                    </Button>
                  );
                })}
              </section>

              {creation && (
                <details className="rwb-re-collapse">
                  <summary>来源与元信息</summary>
                  <div className="rwb-stack-xs rwb-re-meta-body">
                    <small>方式 · {origins[creation.mode] || creation.mode}</small>
                    {creation.template_title && <small>模板 · {creation.template_title}</small>}
                    {creation.detected && (
                      <small>
                        {creation.detected.group_count} 节 · {creation.detected.text_count} 段 ·{' '}
                        {creation.detected.chart_count} 图表
                      </small>
                    )}
                    {!!creation.research_sources?.length && (
                      <small>
                        研究 · {creation.research_sources.map((s) => s.title).join('、')}
                      </small>
                    )}
                  </div>
                </details>
              )}
            </aside>
          )}

          <section className="rwb-report-page">
            {canvasMode === 'pdf' ? (
              <div className="rwb-re-pdf-stage rwb-stack-md">
                <div className="rwb-report-toolbar rwb-re-canvas-subbar">
                  <div className="rwb-action-row">
                    <strong>成品分页预览 · {filename}</strong>
                    {previewInfo?.page_count ? (
                      <Badge size="sm" tone="neutral">
                        共 {previewInfo.page_count} 页
                      </Badge>
                    ) : null}
                  </div>
                  <div className="rwb-action-row">
                    <Button
                      size="sm"
                      variant="ghost"
                      pending={previewLoading}
                      onClick={() => void triggerPreviewRender(true)}
                    >
                      <ShellIcon name="refresh" />
                      重新渲染
                    </Button>
                    {previewInfo?.pdf_ready && (
                      <a
                        className="rwb-button rwb-button--sm rwb-button--primary"
                        href={`${url}/preview.pdf?download=1&v=${previewNonce}`}
                        download={`${filename.replace(/\.[^.]+$/, '')}.pdf`}
                      >
                        <ShellIcon name="download" />
                        下载 PDF
                      </a>
                    )}
                  </div>
                </div>

                {previewError && <StatusBanner tone="danger">{previewError}</StatusBanner>}
                {previewLoading && !previewInfo?.page_count && (
                  <StateView variant="loading" layout="detail" title="正在通过 LibreOffice 生成成品 PDF 预览…" />
                )}
                {!previewLoading && previewInfo && !previewInfo.available && (
                  <StatusBanner tone="warning">
                    当前主机未检测到 LibreOffice（soffice），暂无法渲染 PDF 分页图。你仍可直接下载或在「交付与同步」中使用本机原生 Word / Excel 打开查看。
                  </StatusBanner>
                )}
                {previewInfo?.available && previewInfo.page_count > 0 && (
                  <div className="rwb-re-pdf-pages">
                    {Array.from({ length: previewInfo.page_count }, (_, idx) => idx + 1).map(
                      (pageNo) => (
                        <figure key={`${previewInfo.revision}-${pageNo}`} className="rwb-re-pdf-sheet">
                          <img
                            src={`${url}/preview-pages/${pageNo}?rev=${previewInfo.revision}&n=${previewNonce}`}
                            alt={`${filename} 第 ${pageNo} 页`}
                            loading="lazy"
                          />
                          <figcaption>
                            第 {pageNo} / {previewInfo.page_count} 页
                          </figcaption>
                        </figure>
                      ),
                    )}
                  </div>
                )}
                {previewInfo?.available &&
                  previewInfo.pdf_ready &&
                  previewInfo.page_count === 0 && (
                    <iframe
                      className="rwb-re-pdf-frame"
                      title={`${filename} PDF 预览`}
                      src={`${url}/preview.pdf?rev=${previewInfo.revision}&n=${previewNonce}`}
                    />
                  )}
              </div>
            ) : (
              <div className="rwb-re-paper-wrap">
                <div className="rwb-report-toolbar rwb-re-canvas-subbar">
                  <div className="rwb-action-row">
                    {!showOutlinePane && filenames.length > 1 && (
                      <Select
                        aria-label="切换文件"
                        value={filename}
                        disabled={!!count || busy || syncing || officePending || !!assignment}
                        onChange={(e) => setFilename(e.target.value)}
                      >
                        {filenames.map((name) => (
                          <option key={name} value={name}>
                            {name}
                          </option>
                        ))}
                      </Select>
                    )}
                    {!showOutlinePane && groups.length > 1 && (
                      <Select
                        aria-label="切换大纲章节"
                        value={group}
                        onChange={(e) => {
                          setSearch('');
                          setGroup(e.target.value);
                          setPage(0);
                          setActive('');
                        }}
                      >
                        {!isSpreadsheet && <option value={ALL_SECTIONS}>全部正文</option>}
                        {groups.map((name) => (
                          <option key={name} value={name}>
                            {name}
                          </option>
                        ))}
                      </Select>
                    )}
                    <strong className="rwb-re-section-heading">
                      {search ? `搜索「${search}」` : group === ALL_SECTIONS ? '全部正文' : group}
                    </strong>
                    <small className="rwb-muted-sm">{visible.length} 项</small>
                    {!!unfilled && (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          setSearch('{{');
                          setPage(0);
                          setActive('');
                        }}
                      >
                        待填占位 · {unfilled}
                      </Button>
                    )}
                  </div>
                  <input
                    type="search"
                    placeholder="检索正文、指标或图表…"
                    aria-label="搜索文件"
                    value={search}
                    onChange={(e) => {
                      setSearch(e.target.value);
                      setPage(0);
                      setActive('');
                    }}
                  />
                </div>

                {file.hasFormulas && (
                  <p className="rwb-muted-sm rwb-re-formula-note">
                    当前底稿含 Excel 公式，网页显示上次计算值；修改基础输入后建议在原生 Excel 重算并自动同步。
                  </p>
                )}

                {pageCount > 1 && (
                  <div className="rwb-action-row rwb-re-pager">
                    <Button size="sm" variant="ghost" disabled={!page} onClick={() => setPage(page - 1)}>
                      上一页
                    </Button>
                    <small>
                      {page + 1} / {pageCount}
                    </small>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={page + 1 >= pageCount}
                      onClick={() => setPage(page + 1)}
                    >
                      下一页
                    </Button>
                  </div>
                )}

                {!visible.length && <StateView variant="empty" title="没有匹配内容" />}

                {visible.length > 0 && (
                  <article className="rwb-re-paper">
                    {visible.slice(page * pageSize, (page + 1) * pageSize).map((item) => {
                      const edit = changes[item.id];
                      const value = edit?.value ?? item.value;
                      const isActive = active === item.id;
                      const isText = item.kind === 'text';
                      const effectiveBold = edit?.bold ?? item.bold;
                      const effectiveAlign = (edit?.align || item.align || 'left') as
                        | 'left'
                        | 'center'
                        | 'right';
                      const effectiveSize = edit?.size ?? item.size;
                      const isHeadingLike =
                        isText &&
                        (!!effectiveBold ||
                          (typeof effectiveSize === 'number' && effectiveSize >= 14) ||
                          /标题|heading/i.test(item.label));

                      if (isText) {
                        return (
                          <div
                            key={item.id}
                            className={[
                              'rwb-re-block',
                              isActive ? 'is-active' : '',
                              edit ? 'is-dirty' : '',
                              isHeadingLike ? 'is-heading' : '',
                            ]
                              .filter(Boolean)
                              .join(' ')}
                            onClick={() => {
                              if (!isActive) setActive(item.id);
                            }}
                          >
                            {isActive && !locked && (
                              <div
                                className="rwb-re-inline-bar"
                                onClick={(e) => e.stopPropagation()}
                              >
                                <span className="rwb-re-block-tag">
                                  {search ? `${item.group} · ` : ''}
                                  {item.label}
                                  {edit ? ' · 已修改' : ''}
                                </span>
                                <div className="rwb-action-row">
                                  <Button
                                    size="sm"
                                    variant="ghost"
                                    disabled={frozen}
                                    aria-pressed={!!effectiveBold}
                                    onClick={() =>
                                      patch(item.id, value, { bold: !effectiveBold })
                                    }
                                  >
                                    B
                                  </Button>
                                  <Select
                                    aria-label="段落对齐"
                                    disabled={frozen}
                                    value={edit?.align || item.align || ''}
                                    onChange={(e) =>
                                      patch(item.id, value, { align: e.target.value || undefined })
                                    }
                                  >
                                    <option value="">默认对齐</option>
                                    <option value="left">左对齐</option>
                                    <option value="center">居中</option>
                                    <option value="right">右对齐</option>
                                  </Select>
                                  <Select
                                    aria-label="字号"
                                    disabled={frozen}
                                    value={edit?.size ?? ''}
                                    onChange={(e) =>
                                      patch(item.id, value, {
                                        size: Number(e.target.value) || undefined,
                                      })
                                    }
                                  >
                                    <option value="">{item.size ? `${item.size}pt` : '字号'}</option>
                                    {[9, 10.5, 12, 14, 16, 18, 20, 24, 28].map((n) => (
                                      <option value={n} key={n}>
                                        {n}pt
                                      </option>
                                    ))}
                                  </Select>
                                  {item.id.startsWith('word/document.xml:') && (
                                    <Select
                                      aria-label="段后间距"
                                      disabled={frozen}
                                      value={edit?.after ?? ''}
                                      onChange={(e) =>
                                        patch(item.id, value, {
                                          after: e.target.value ? Number(e.target.value) : undefined,
                                        })
                                      }
                                    >
                                      <option value="">
                                        {item.after !== undefined ? `段后 ${item.after}` : '段后距'}
                                      </option>
                                      {[0, 3, 6, 9, 12, 18, 24].map((n) => (
                                        <option value={n} key={n}>
                                          {n}pt
                                        </option>
                                      ))}
                                    </Select>
                                  )}
                                  <Button
                                    size="sm"
                                    variant="primary"
                                    onClick={() => {
                                      setAgentTaskKind('rewrite_object');
                                      setRightTab('ai');
                                      if (layoutPrefs.rightCollapsed) {
                                        updateLayoutPrefs({ rightCollapsed: false });
                                      }
                                    }}
                                  >
                                    <ShellIcon name="spark" />
                                    AI 改写
                                  </Button>
                                  {edit?.value && edit.value.trim() !== item.value.trim() && (
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      pending={proposingRule}
                                      disabled={frozen}
                                      onClick={() => void promoteEditToLongTermRule()}
                                    >
                                      沉淀本次修改为长期规则
                                    </Button>
                                  )}
                                </div>
                              </div>
                            )}

                            {isActive ? (
                              <textarea
                                className="rwb-re-prose-input"
                                autoFocus
                                rows={Math.min(18, Math.max(2, Math.ceil(value.length / 36) + 1))}
                                readOnly={frozen}
                                style={{
                                  fontSize: effectiveSize ? `${effectiveSize}pt` : undefined,
                                  fontWeight: effectiveBold ? 600 : undefined,
                                  textAlign: effectiveAlign,
                                }}
                                value={value}
                                onChange={(e) => patch(item.id, e.target.value)}
                              />
                            ) : (
                              <div className="rwb-re-prose-view">
                                <p
                                  style={{
                                    fontSize: effectiveSize ? `${effectiveSize}pt` : undefined,
                                    fontWeight: effectiveBold ? 600 : undefined,
                                    textAlign: effectiveAlign,
                                  }}
                                >
                                  {value || '（空段落，点击输入内容）'}
                                </p>
                                {!locked && (
                                  <button
                                    type="button"
                                    className="rwb-re-hover-ai"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      setActive(item.id);
                                      setAgentTaskKind('rewrite_object');
                                      setRightTab('ai');
                                      if (layoutPrefs.rightCollapsed) {
                                        updateLayoutPrefs({ rightCollapsed: false });
                                      }
                                    }}
                                  >
                                    <ShellIcon name="spark" />
                                    <span>AI 改写</span>
                                  </button>
                                )}
                              </div>
                            )}
                          </div>
                        );
                      }

                      return (
                        <div
                          key={item.id}
                          className={['rwb-re-cell-row', isActive ? 'is-active' : '', edit ? 'is-dirty' : '']
                            .filter(Boolean)
                            .join(' ')}
                        >
                          <div className="rwb-re-cell-label">
                            <span>
                              {search ? `${item.group} · ` : ''}
                              {item.label}
                              {edit ? ' *' : ''}
                            </span>
                            {item.source && <small data-tooltip={item.source}>源 · {item.source}</small>}
                          </div>
                          <input
                            value={value}
                            readOnly={frozen || ['formula', 'readonly'].includes(item.kind)}
                            onFocus={() => setActive(item.id)}
                            onChange={(e) => patch(item.id, e.target.value)}
                          />
                        </div>
                      );
                    })}
                    {series.length > 1 && <SeriesPreview data={series} />}
                  </article>
                )}
              </div>
            )}
          </section>

          {showAssistantPane && (
            <aside className="rwb-stack-md rwb-report-assistant-pane">
              <div className="rwb-re-drawer-tabs">
                <Tabs
                  label="工作区侧栏"
                  gliding
                  value={rightTab}
                  items={[
                    { value: 'ai', label: 'AI 助手' },
                    { value: 'review', label: '审阅' },
                    { value: 'delivery', label: '交付' },
                  ]}
                  onChange={(val) => setRightTab(val as RightTab)}
                />
              </div>

              {rightTab === 'ai' && (
                <div className="rwb-re-ai-shell">
                  <div className="rwb-re-ai-stream">
                    <div className="rwb-re-rail-head">
                      <span className="rwb-muted-sm rwb-ellipsis" data-tooltip={selectedAgent?.status_label}>
                        {selectedAgent ? `${selectedAgent.name} · ${selectedAgent.available ? '已就绪' : '未就绪'}` : '未选择外部 Agent'}
                      </span>
                      <Button size="sm" variant="ghost" onClick={() => setAgentsModalOpen(true)}>
                        管理
                      </Button>
                    </div>

                    <div className="rwb-re-target-card">
                      {agentTaskKind === 'rewrite_object' ? (
                        current ? (
                          <>
                            <small>
                              已选段落 · {current.group} / {current.label}
                            </small>
                            <p>{(changes[current.id]?.value ?? current.value).slice(0, 140)}</p>
                          </>
                        ) : (
                          <small>点击中间纸面任一段落，再在下方输入改写要求。</small>
                        )
                      ) : (
                        <small>
                          作用范围：当前章节「{group || '全文'}」（自动携带已确认长期规则）
                        </small>
                      )}
                    </div>

                    {activeJob && (
                      <div className="rwb-re-job-card rwb-stack-xs" data-agent-job-card="">
                        <div className="rwb-re-rail-head">
                          <strong>
                            {activeJob.agent_name} ·{' '}
                            {activeJob.status === 'running'
                              ? `执行中 (${elapsedSec}s)`
                              : activeJob.status === 'handoff'
                                ? '已交接桌面端'
                                : activeJob.status === 'completed'
                                  ? `完成 (${(activeJob.duration_ms / 1000).toFixed(1)}s)`
                                  : activeJob.status === 'cancelled'
                                    ? '已取消'
                                    : '执行失败'}
                          </strong>
                          <Badge
                            size="sm"
                            tone={
                              activeJob.status === 'completed'
                                ? 'success'
                                : activeJob.status === 'handoff'
                                  ? 'info'
                                  : activeJob.status === 'failed'
                                    ? 'danger'
                                    : 'neutral'
                            }
                          >
                            {activeJob.applied
                              ? '已写入'
                              : activeJob.status === 'handoff'
                                ? '待贴回'
                                : activeJob.status}
                          </Badge>
                        </div>

                        {activeJob.status === 'failed' && (
                          <StatusBanner tone="danger">{activeJob.error}</StatusBanner>
                        )}

                        {activeJob.status === 'handoff' && (
                          <>
                            <small className="rwb-muted-sm">
                              {activeJob.app_launched
                                ? `已唤起 ${activeJob.agent_name} 并复制任务提示词；在 ${activeJob.agent_name} 中直接 Cmd+V 运行，再将改写结果粘贴到下方写入稿件。`
                                : `请复制任务提示词发给 ${activeJob.agent_name}，再将改写结果粘贴到下方写入稿件。`}
                            </small>
                            <textarea
                              className="rwb-re-well-area"
                              rows={5}
                              placeholder={`粘贴 ${activeJob.agent_name} 返回的正文…`}
                              value={editableProposal}
                              aria-label="粘贴桌面端 Agent 返回正文"
                              onChange={(e) => setEditableProposal(e.target.value)}
                            />
                            <div className="rwb-action-row">
                              {activeJob.handoff_prompt && (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  onClick={() => {
                                    navigator.clipboard?.writeText(activeJob.handoff_prompt || '').catch(() => {});
                                    notifyToast('已重新复制任务提示词', { tone: 'info' });
                                  }}
                                >
                                  复制提示词
                                </Button>
                              )}
                              {activeJob.object_id && !locked && !activeJob.applied && (
                                <Button
                                  size="sm"
                                  variant="primary"
                                  pending={busy}
                                  disabled={!editableProposal.trim()}
                                  onClick={() => void handleApplyExternalJob()}
                                >
                                  写入稿件
                                </Button>
                              )}
                              <Button size="sm" variant="ghost" onClick={() => setActiveJob(null)}>
                                收起
                              </Button>
                            </div>
                          </>
                        )}

                        {activeJob.status === 'completed' && (
                          <>
                            {activeJob.diff && activeJob.task_kind === 'rewrite_object' && (
                              <small className="rwb-muted-sm">
                                字数 {activeJob.diff.original_chars} → {activeJob.diff.proposed_chars} ·{' '}
                                {activeJob.diff.numbers_preserved ? '数值完全一致' : '数值有变动（请核对）'}
                              </small>
                            )}
                            <textarea
                              className="rwb-re-well-area"
                              rows={6}
                              value={editableProposal}
                              aria-label="Agent 建议结果"
                              onChange={(e) => setEditableProposal(e.target.value)}
                            />
                            <div className="rwb-action-row">
                              {activeJob.object_id && !locked && !activeJob.applied && (
                                <Button
                                  size="sm"
                                  variant="primary"
                                  pending={busy}
                                  onClick={() => void handleApplyExternalJob()}
                                >
                                  采纳并写入稿件
                                </Button>
                              )}
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => {
                                  navigator.clipboard?.writeText(editableProposal).catch(() => {});
                                  notifyToast('已复制建议内容', { tone: 'info' });
                                }}
                              >
                                复制
                              </Button>
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => setActiveJob(null)}
                              >
                                收起
                              </Button>
                            </div>
                          </>
                        )}
                      </div>
                    )}

                    {recentJobs.length > 0 && (
                      <details className="rwb-re-collapse">
                        <summary>执行记录 · {recentJobs.length}</summary>
                        <div className="rwb-stack-xs rwb-re-meta-body">
                          {recentJobs.slice(0, 6).map((job) => (
                            <button
                              key={job.job_id}
                              type="button"
                              className="rwb-re-history-item"
                              onClick={() => {
                                setActiveJob(job);
                                setEditableProposal(job.proposed_text || '');
                              }}
                            >
                              <span>
                                {job.agent_name} · {job.object_label || job.section_group || '章节'}
                              </span>
                              <small>{job.applied ? '已写入' : job.status}</small>
                            </button>
                          ))}
                        </div>
                      </details>
                    )}

                    {smartUpdate && (
                    <section className="rwb-stack-sm" data-smart-update-panel="">
                      <div className="rwb-smart-tpl-head">
                        <h3>智能更新核对</h3>
                        <Badge size="sm" tone={smartUpdate.pending_count ? 'warning' : 'success'}>
                          待确认 {smartUpdate.pending_count}
                        </Badge>
                      </div>
                      <small className="rwb-muted-sm">
                        数值 {smartUpdate.updated_numbers.length} · 图表 {smartUpdate.updated_charts.length} · 反转 {smartUpdate.sign_flips.length}
                      </small>
                      {smartUpdate.sign_flips.length > 0 && (
                        <StatusBanner tone="warning">
                          检出 {smartUpdate.sign_flips.length} 处指标正负/方向反转，已定位受影响段落。
                        </StatusBanner>
                      )}
                      {smartUpdate.impact_items.slice(0, 12).map((imp) => (
                        <div key={imp.id} className="rwb-smart-slot-row rwb-stack-xs">
                          <div className="rwb-smart-tpl-head">
                            <small>{imp.section}</small>
                            <Badge
                              size="sm"
                              tone={
                                imp.status === 'applied'
                                  ? 'success'
                                  : imp.status === 'dismissed'
                                    ? 'neutral'
                                    : 'warning'
                              }
                            >
                              {imp.status === 'applied' ? '已更新' : imp.status === 'dismissed' ? '已忽略' : '待确认'}
                            </Badge>
                          </div>
                          <small className="rwb-muted-sm">{imp.reason}</small>
                          <div className="rwb-action-row">
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => {
                                const target = file.items.find((it) => it.id === imp.object_id);
                                if (target) {
                                  setSearch('');
                                  setGroup(target.group);
                                  setActive(target.id);
                                }
                              }}
                            >
                              定位
                            </Button>
                            {imp.status === 'pending' && !locked && (
                              <>
                                <Button
                                  size="sm"
                                  variant="primary"
                                  disabled={frozen || !!count || smartUpdateBusy}
                                  onClick={() => void handleSmartImpact(imp.id, 'accept')}
                                >
                                  采纳
                                </Button>
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  disabled={frozen || smartUpdateBusy}
                                  onClick={() => void handleSmartImpact(imp.id, 'dismiss')}
                                >
                                  忽略
                                </Button>
                              </>
                            )}
                          </div>
                        </div>
                      ))}
                    </section>
                  )}

                  {!locked && ['editing', 'revision_requested'].includes(run.status) && !assignment && (
                    <details className="rwb-re-collapse">
                      <summary>MCP / 项目 Webhook 传统派发</summary>
                      <div className="rwb-stack-xs rwb-re-meta-body">
                        {connectionError && <small>{connectionError}</small>}
                        <Select
                          aria-label="改稿连接"
                          value={grant}
                          disabled={frozen}
                          onChange={(e) => setGrant(e.target.value)}
                        >
                          <option value="">选择 MCP 或项目 Webhook</option>
                          {connections.map((item) => (
                            <option key={item.id} value={item.id}>
                              MCP · {item.label} · {item.id.slice(-6)}
                            </option>
                          ))}
                          {file.webhook && (
                            <option value="webhook">Webhook · {file.webhook.host}</option>
                          )}
                        </Select>
                        <Button
                          size="sm"
                          disabled={
                            frozen ||
                            !!count ||
                            !grant ||
                            !current?.value?.trim() ||
                            !instruction.trim()
                          }
                          onClick={() => perform(rewrite)}
                        >
                          派发至所选通道
                        </Button>
                      </div>
                    </details>
                  )}
                  </div>

                  <div className="rwb-re-ai-composer rwb-stack-xs">
                    <div className="rwb-re-quick-chips">
                      {QUICK_PROMPTS.map((chip) => (
                        <button
                          key={chip.label}
                          type="button"
                          className="rwb-re-chip"
                          disabled={agentRunning || locked}
                          onClick={() => setInstruction(chip.text)}
                        >
                          {chip.label}
                        </button>
                      ))}
                    </div>

                    <textarea
                      className="rwb-re-well-area"
                      rows={3}
                      maxLength={4000}
                      disabled={agentRunning || locked}
                      placeholder={
                        agentTaskKind === 'rewrite_object'
                          ? '输入改写要求，Cmd+Enter 发送…'
                          : '输入审阅或生成指令，Cmd+Enter 发送…'
                      }
                      aria-label="外部 Agent 指令"
                      value={instruction}
                      onChange={(e) => setInstruction(e.target.value)}
                      onKeyDown={(e) => {
                        if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
                          e.preventDefault();
                          void handleRunExternalAgent();
                        }
                      }}
                    />

                    <div className="rwb-re-exec-foot">
                      <div className="rwb-re-composer-opts">
                        <TightSelect
                          name="editor_task_kind"
                          label="任务模式"
                          value={agentTaskKind}
                          options={[
                            ['rewrite_object', '改写段落'],
                            ['section_review', '整节质检'],
                            ['custom_prompt', '自由指令'],
                          ]}
                          onChange={(val) => setAgentTaskKind(val as AgentTaskKind)}
                        />
                        {agentTaskKind === 'rewrite_object' && (
                          <ToggleSwitch
                            label="保数字"
                            checked={preserveNumbers}
                            onChange={(e) => setPreserveNumbers(e.target.checked)}
                          />
                        )}
                      </div>
                      {agentRunning ? (
                        <Button size="sm" variant="danger" onClick={() => void handleCancelExternalJob()}>
                          停止 ({elapsedSec}s)
                        </Button>
                      ) : (
                        <Button
                          size="sm"
                          variant="primary"
                          disabled={
                            locked ||
                            !selectedAgent?.available ||
                            !instruction.trim() ||
                            (agentTaskKind === 'rewrite_object' && (!current || current.kind !== 'text'))
                          }
                          onClick={() => void handleRunExternalAgent()}
                        >
                          <ShellIcon name="spark" />
                          <span>执行</span>
                        </Button>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {rightTab === 'review' && (
                <div className="rwb-stack-md">
                  <section className="rwb-stack-sm">
                    <h3>审阅流转</h3>
                    {!locked &&
                      (run.status === 'awaiting_review' ? (
                        <>
                          <textarea
                            className="rwb-textarea"
                            placeholder="填写审阅意见…"
                            aria-label="审阅意见"
                            rows={3}
                            value={notes}
                            onChange={(e) => setNotes(e.target.value)}
                          />
                          <div className="rwb-action-row">
                            <Button
                              size="sm"
                              disabled={frozen || !!count || officePending || !notes.trim()}
                              onClick={() => perform(() => review('reject'))}
                            >
                              退回修订
                            </Button>
                            <Button
                              size="sm"
                              variant="primary"
                              disabled={frozen || !!count || officePending}
                              onClick={() => perform(() => review('approve'))}
                            >
                              批准定稿
                            </Button>
                          </div>
                        </>
                      ) : (
                        <Button
                          size="sm"
                          variant="primary"
                          disabled={frozen || !!count || officePending}
                          onClick={() => perform(() => review('submit'))}
                        >
                          提交审阅
                        </Button>
                      ))}
                    {run.editor!.reviews.map((rev, i) => (
                      <small key={i} className="rwb-muted-sm">
                        {rev.decision === 'approve' ? '定稿' : '退回'} · {rev.notes || '无备注'}
                      </small>
                    ))}
                  </section>

                  <RunQualityReviewSection
                    runId={run.id}
                    activeFilename={filename}
                    activeObjectId={active}
                    activeLabel={current?.label || ''}
                    locked={locked}
                    onLocateObject={(objectId) => {
                      const target = file.items.find((item) => item.id === objectId);
                      if (target) {
                        setGroup(target.group);
                        setActive(target.id);
                        setCanvasMode('edit');
                      }
                    }}
                    onMutated={async () => {
                      await read();
                    }}
                  />

                  <details className="rwb-re-collapse">
                    <summary>章节协作分工</summary>
                    <div className="rwb-re-meta-body">
                      <RunCollaborationSection
                        runId={run.id}
                        defaultSectionTitle={current?.group || ''}
                        locked={locked}
                        compact
                      />
                    </div>
                  </details>
                </div>
              )}

              {rightTab === 'delivery' && (
                <div className="rwb-stack-md">
                  {!locked && isOfficeFile && (
                    <ReportOfficeSync
                      key={filename}
                      url={url}
                      filename={filename}
                      revisions={history}
                      disabled={frozen || !!count}
                      onBusy={setSyncing}
                      onPending={setOfficePending}
                      saved={async (updated) => {
                        setRun(updated);
                        await read();
                        setNotice('本机 Office 修改已同步');
                      }}
                    />
                  )}

                  <section className="rwb-stack-xs">
                    <h3>下载成品</h3>
                    <div className="rwb-action-row">
                      <a
                        className="rwb-button rwb-button--sm rwb-button--primary"
                        href={`${url}/preview.pdf?download=1`}
                        download={`${filename.replace(/\.[^.]+$/, '')}.pdf`}
                      >
                        <ShellIcon name="download" />
                        导出 PDF
                      </a>
                      {run.artifacts.map((name) => (
                        <a
                          key={name}
                          className="rwb-button rwb-button--sm rwb-button--ghost"
                          download={name}
                          href={base + '/artifacts/' + encodeURIComponent(name)}
                        >
                          {name}
                        </a>
                      ))}
                    </div>
                  </section>

                  {!locked && books.length > 0 && file.items.some((i) => !!i.source) && (
                    <section className="rwb-stack-xs">
                      <h3>底稿图表同步</h3>
                      <Select
                        aria-label="关联底稿"
                        value={workbook}
                        onChange={(e) => setBook(e.target.value)}
                      >
                        {books.map((b) => (
                          <option key={b} value={b}>
                            {b}
                          </option>
                        ))}
                      </Select>
                      <Button
                        size="sm"
                        disabled={frozen || !!count}
                        onClick={() => perform(() => save(true))}
                      >
                        按底稿引用刷新图表
                      </Button>
                    </section>
                  )}

                  <details className="rwb-re-collapse">
                    <summary>多渠道交付方案</summary>
                    <div className="rwb-re-meta-body">
                      <RunDeliveryExecutionSection runId={run.id} workflowId={run.workflow} />
                    </div>
                  </details>

                  <details className="rwb-re-collapse">
                    <summary>权限与分享</summary>
                    <div className="rwb-re-meta-body">
                      <RunAccessCollabSection
                        runId={run.id}
                        activeFilename={filename}
                        activeObjectId={active}
                        locked={locked}
                        onMutated={async () => {
                          await read();
                        }}
                      />
                    </div>
                  </details>

                  <details className="rwb-re-collapse">
                    <summary>知识库与观点入库</summary>
                    <div className="rwb-re-meta-body">
                      <RunKnowledgeIngestSection runId={run.id} activeFilename={filename} />
                    </div>
                  </details>

                  <details className="rwb-re-collapse">
                    <summary>文件历史版本 · {history.length} 版</summary>
                    <div className="rwb-stack-xs rwb-re-meta-body">
                      {history.map((v, i) => (
                        <p key={i} className="rwb-re-version-row">
                          <a download={filename} href={url + '/versions/' + v.sha}>
                            第 {i + 1} 版 · {origins[v.origin] || v.origin}
                          </a>
                          <small>{new Date(v.at * 1000).toLocaleString('zh-CN')}</small>
                        </p>
                      ))}
                    </div>
                  </details>
                </div>
              )}
            </aside>
          )}
        </div>
      )}

      <ReportExternalAgentsModal
        open={agentsModalOpen}
        api={api}
        workflowId={run.workflow}
        onClose={() => setAgentsModalOpen(false)}
        onChanged={(res) => {
          setAgents(res.items);
          if (!res.items.some((a) => a.id === selectedAgentId)) {
            setSelectedAgentId(res.effective_default_agent_id || res.items[0]?.id || '');
          }
        }}
      />
    </div>
  );
}
