import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, SegmentedControl, Select, StateView, StatusBanner } from './components';
import { ShellIcon } from './icons';
import { ReportOfficeSync } from './ReportOfficeSync';
import { RunCollaborationSection } from './ReportOrchestrationPanel';
import { RunQualityReviewSection } from './ReportQualityReviewPanel';
import { RunAccessCollabSection } from './ReportAccessCollabPanel';
import { RunKnowledgeIngestSection } from './ReportKnowledgeInsightsPanel';
import { RunDeliveryExecutionSection } from './ReportDeliveryPlanPanel';
import {
  editorScenarioKey,
  editorScenarioLabel,
  hasOfficeChangesSince,
  readLayoutPrefs,
  reportRequest,
  writeLayoutPrefs,
  type Assignment,
  type DraftFile,
  type EditorLayoutMode,
  type EditorLayoutPrefs,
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

function SeriesPreview({ data }: {data: number[]}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const low = data.reduce((a,b) => Math.min(a,b), Infinity);
  const high = data.reduce((a,b) => Math.max(a,b), -Infinity);
  useEffect(() => {
    const element = canvas.current;
    const context = element?.getContext('2d');
    if (!element || !context) return;
    context.clearRect(0, 0, element.width, element.height);
    context.strokeStyle = getComputedStyle(element).color;
    context.lineWidth = 2;
    context.beginPath();
    data.forEach((value, index) => {
      const x = 4 + (element.width - 8) * index / (data.length - 1);
      const y = high === low ? element.height / 2 : 4 + (element.height - 8) * (high - value) / (high - low);
      context.lineTo(x, y);
    });
    context.stroke();
  }, [data, high, low]);
  if (data.length < 2) return null;
  return <div className="rwb-stack-xs">
    <small>系列走势 · {data.length} 点 · 最低 {low} · 最高 {high}</small>
    <canvas ref={canvas} width={640} height={160} style={{width: '100%'}} aria-label="当前图表系列走势" />
  </div>;
}

const pageSize = 60;
const origins: Record<string, string> = {
  history: '历史报告',
  template: '项目模板',
  scratch: '从零创建',
  smart_update: '智能更新',
  upload: '上传原稿',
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

export function ReportEditor({ initial, api, title }: {initial: Period; api: string; title: string}) {
  const [run, setRun] = useState(initial);
  const versions = run.editor!.versions;
  const filenames = Object.keys(versions);
  const [filename, setFilename] = useState(() => initial.editor?.assignment?.filename
    || filenames.find(name => /\.(docx|pptx)$/i.test(name)) || filenames[0]);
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
  const [layoutPrefs, setLayoutPrefs] = useState<EditorLayoutPrefs>(() => readLayoutPrefs(scenario));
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
  const books = filenames.filter(name => name.toLowerCase().endsWith('.xlsx') && name !== filename);
  const workbook = book || books.find(name => name.includes('图表')) || books[0];
  const groups = useMemo(() => [...new Set(file?.items.map(item => item.group))], [file]);
  const visible = useMemo(() => file?.items.filter(item => search
    ? [item.group, item.label, item.value, item.source].join(' ').toLowerCase().includes(search.toLowerCase())
    : item.group === group) || [], [file, group, search]);
  const unfilled = useMemo(() => file?.items.filter(item =>
    ['text', 'chart_text', 'string'].includes(item.kind) && /\{\{[^}]+\}\}/.test(item.value)).length, [file]);
  const current = file?.items.find(item => item.id === active);
  const series = useMemo(() => {
    const match = active.match(/^(.+:s\d+:(?:val|yVal):)\d+$/);
    if (!file || !match) return [];
    return file.items.filter(i => i.id.startsWith(match[1]))
      .map(i => changes[i.id]?.value ?? i.value).filter(v => v.trim()).map(Number).filter(Number.isFinite);
  }, [file, active, changes]);
  const pageCount = Math.ceil(visible.length / pageSize);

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

  const read = useCallback(async (reset = false, editedRevision?: string) => {
    const ticket = ++loadId.current;
    const latest = await reportRequest<DraftFile>(url);
    if (ticket !== loadId.current) return;
    setRun(latest.run);
    setError('');
    // A pending formatting edit also carries the old text. Merge it against its original revision.
    if (editedRevision && latest.revision !== editedRevision) {
      setCollision(latest);
      setResolutions({});
      return latest;
    }
    setFile(latest);
    setGroup(prev => !reset && latest.items.some(i => i.group === prev) ? prev : latest.items[0]?.group || '');
    return latest;
  }, [url]);

  useEffect(() => {
    setFile(undefined);
    setError('');
    setNotice('');
    setSearch('');
    setPage(0);
    setActive('');
    setBook('');
    let stopped = false;
    read(true).catch(e => { if (!stopped) setError(e.message); });
    return () => { stopped = true; loadId.current++; };
  }, [read]);

  useEffect(() => {
    if (!count && !officePending) return;
    function warn(event: BeforeUnloadEvent) { event.preventDefault(); event.returnValue = ''; }
    const navigation = (window as Window & {navigation?: EventTarget}).navigation;
    function leaving(event: Event) {
      const target = event as Event & {hashChange: boolean};
      if (target.hashChange && target.cancelable && !window.confirm('离开将丢失未保存的修改并断开 Office 关联，确认离开？')) {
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
    setInstruction('');
  }, [active, filename]);

  useEffect(() => {
    if (locked) return;
    const controller = new AbortController();
    reportRequest<{items: Connection[]; allowed: boolean; dev_preview?: boolean}>(
      api.replace(/\/research$/, '/server/me/mcp-tokens'), {signal: controller.signal},
    ).then(result => {
      if (!result.allowed || result.dev_preview) return;
      setConnections(result.items.filter(item => !item.revoked && (!item.expires_at || item.expires_at * 1000 > Date.now())));
    }).catch(() => {
      if (!controller.signal.aborted) setConnectionError('无法读取个人 MCP 连接');
    });
    return () => controller.abort();
  }, [api, locked]);

  useEffect(() => { setGrant(''); }, [file?.webhook?.id]);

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
          const saved = updated.run.editor?.versions[task.filename]?.some(v => v.task_id === task.task_id);
          setNotice(saved ? 'Agent 已写入草稿 · ' + task.filename : '任务已结束，请核对最新版');
          if (saved) setInstruction('');
          return;
        }
        if (latest.editor?.assignment?.sent && !task.sent) {
          setRun(previous => ({...previous, editor: {...previous.editor!, assignment: {...task, sent: true}}}));
          return;
        }
      } catch (err) {
        if (!stopped) setError((err as Error).message);
      }
      if (!stopped) timer = window.setTimeout(() => check(task), 3000);
    }
    void check(assignment);
    return () => { stopped = true; window.clearTimeout(timer); };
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
    setChanges(previous => ({ ...previous, [id]: { ...previous[id], id, value, ...extra } }));
    setNotice('');
  }

  async function save(refresh = false) {
    if (!file) return;
    const edits = Object.values(changes);
    try {
      const response = await reportRequest<{run: Period; matched?: number; missing?: number}>(url, {
        method: 'PATCH', body: JSON.stringify({
          revision: file.revision, edits, origin: 'web',
          ...(refresh ? { workbook, workbook_revision: versions[workbook].at(-1)?.sha } : {}),
        }),
      });
      setRun(response.run);
      setChanges({});
      setNotice(refresh ? '匹配 ' + response.matched + ' 个数据点，' + response.missing + ' 个缺少来源，保留原值' : '已保存本期修订');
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
    await reportRequest(base + '/editor/' + encodeURIComponent(input.name) + '/office',
      {method: 'POST', body: form});
    const latest = await read();
    setBook(input.name);
    setNotice(latest?.revision === file?.revision ? '已加入本期底稿 · ' + input.name
      : '已加入底稿，当前稿件已有新修订，请重新核对后送审');
  }

  async function review(decision: 'submit' | 'approve' | 'reject') {
    const submit = decision === 'submit';
    if (!file || file.revision !== versions[filename].at(-1)?.sha) {
      await read();
      throw new Error('稿件已有新修订，请重新核对后送审');
    }
    const body = submit ? Object.fromEntries(filenames.map(name => [name, versions[name].at(-1)?.sha]))
      : {decision, notes, redispatch: false, expected_updated_at: run.updated};
    await reportRequest(base + (submit ? '/editor/submit' : '/review'), {method: 'POST', body: JSON.stringify(body)});
    setNotes('');
    await read();
    setNotice(submit ? '已提交审阅' : decision === 'approve' ? '已定稿，可下载交付文件' : '已退回本期修订');
  }

  async function cancelTask(task: Assignment) {
    try {
      await reportRequest(base + '/agent-tasks/' + task.task_id, {method: 'DELETE'});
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
      method: 'POST', body: JSON.stringify({
        revision: file.revision, object_id: current.id, instruction: instruction.trim(), grant_id: grant,
        webhook_id: grant === 'webhook' ? file.webhook?.id : undefined,
      }),
    }).catch(async err => { await read(); throw err; });
    if (ticket !== loadId.current) return;
    setRun({...run, editor: {...run.editor!, assignment: task}});
    if (grant === 'webhook') await sendWebhook(task);
  }

  async function sendWebhook(task: Assignment) {
    const controller = new AbortController();
    sending.current = controller;
    const timeout = window.setTimeout(() => controller.abort(), 120000);
    try {
      await reportRequest(base + '/agent-result', {
        method: 'POST', signal: controller.signal, body: JSON.stringify({task_id: task.task_id, grant_id: 'webhook'}),
      });
    } catch (err) {
      if (!controller.signal.aborted && err instanceof Error && 'code' in err && typeof err.code === 'string') {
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
  const latestItems = new Map(collision?.items.map(item => [item.id, item]));
  const nativeConflict = collision && file && hasOfficeChangesSince(collision.run.editor!.versions[filename], file.revision);
  const conflicts = collision ? changedItems.filter(edit => {
    const before = file?.items.find(i => i.id === edit.id);
    const latest = latestItems.get(edit.id);
    if (!before || !latest || latest.kind !== before.kind) return true;
    return (['value', 'bold', 'align', 'size', 'after'] as const).some(key =>
      edit[key] !== undefined && edit[key] !== before[key] && latest[key] !== before[key] && latest[key] !== edit[key]);
  }) : [];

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

  if (run.final === 'invalidated') return <StateView variant="error" title="定稿文件校验失败，请核对原件" />;
  return <div className="rwb-stack-sm">
    <header className="rwb-report-toolbar">
      <div className="rwb-action-row"><h1>{title}</h1><span>{run.period}</span>
        <Badge tone={run.final === 'finalized' ? 'success' : 'neutral'}>{cancelled ? '已取消' : locked ? '已定稿' : run.status === 'awaiting_review' ? '待审阅' : '编辑中'}</Badge>
      </div>
      <div className="rwb-action-row">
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
            data-tooltip={`${layoutPrefs.rightCollapsed ? '展开' : '收起'}助手与属性栏（记住于${editorScenarioLabel(scenario)}）`}
            aria-pressed={!layoutPrefs.rightCollapsed}
            onClick={() => updateLayoutPrefs({ rightCollapsed: !layoutPrefs.rightCollapsed })}
          >
            <ShellIcon name="panel" />
            {layoutPrefs.layout === 'focus' && <span>助手</span>}
          </Button>
        )}
        {count > 0 && <Button size="sm" disabled={busy} onClick={() => {
          loadId.current++;
          setChanges({});
          if (collision) {
            setFile(collision);
            setRun(collision.run);
            setCollision(undefined);
          }
        }}>撤销本轮修改</Button>}
        {!locked && <Button variant="primary" pending={busy} disabled={!count || frozen} onClick={() => perform(() => save())}>
          保存{count ? ' (' + count + ')' : ''}
        </Button>}
        {!count && <a href={'#/reports/' + run.workflow + '?tab=production&run=' + run.id}>期次详情</a>}
      </div>
    </header>
    {error && <StatusBanner tone="danger" actions={!count && <Button onClick={() => perform(() => read())}>重试</Button>}>{error}</StatusBanner>}
    {notice && <StatusBanner tone="info">{notice}</StatusBanner>}
    {assignment && <StatusBanner tone="info" actions={<>
      {unsent && <Button size="sm" onClick={() => perform(() => sendWebhook(assignment))}>继续发送</Button>}
      <Button size="sm" disabled={busy && !sending.current}
        onClick={() => busy ? sending.current?.abort() : perform(() => cancelTask(assignment))}>撤销任务</Button>
    </>}>
      {assignment.filename} · {assignment.grant_id === 'webhook'
        ? unsent ? '改稿任务待发送至项目 Webhook' : '等待项目 Webhook 返回改稿'
        : '等待外部 Agent 调用 get_report_edit_task 并写回，可关闭页面'}
    </StatusBanner>}
    {run.notes && <StatusBanner tone="info">审阅意见 · {run.notes}</StatusBanner>}
    {nativeConflict && <section className="rwb-stack-sm">
      <h3>Office 已回传新版，请重新核对修改位置</h3>
      <p>下列修改仍在本页。请先复制要保留的内容，再打开新版。</p>
      {changedItems.map(edit => <p key={edit.id}>
        {file?.items.find(i => i.id === edit.id)?.label} · {edit.value}
        {edit.size && ' · ' + edit.size + ' 磅'}{edit.align && ' · ' + edit.align}
        {edit.bold !== undefined && (edit.bold ? ' · 加粗' : ' · 取消加粗')}
        {edit.after !== undefined && ' · 段后 ' + edit.after + ' 磅'}
      </p>)}
      <Button onClick={() => { setChanges({}); setCollision(undefined); void perform(() => read(true)); }}>放弃本轮修改并打开新版</Button>
    </section>}
    {collision && !nativeConflict && <section className="rwb-stack-sm">
      <h3>稿件已有新版本，请核对改动</h3>
      {conflicts.map(edit => <div key={edit.id}>
        <p>当前版本 · {latestItems.get(edit.id)?.value ?? '对象已移除'}</p><p>我的修改 · {edit.value}</p>
        {edit.size && <p>字号 · {latestItems.get(edit.id)?.size ?? '默认'} / {edit.size}</p>}
        {edit.after !== undefined && <p>段后间距 · {latestItems.get(edit.id)?.after ?? '默认'} / {edit.after}</p>}
        {edit.align && <p>对齐 · {latestItems.get(edit.id)?.align || '默认'} / {edit.align}</p>}
        {edit.bold !== undefined && <p>加粗 · {String(latestItems.get(edit.id)?.bold ?? '默认')} / {String(edit.bold)}</p>}
        <Select value={resolutions[edit.id] || ''} onChange={e => setResolutions({...resolutions, [edit.id]: e.target.value})}>
          <option value="">选择处理方式</option><option value="current">保留当前版本</option>
          {latestItems.has(edit.id) && <option value="mine">采用我的修改</option>}
        </Select>
      </div>)}
      <Button disabled={conflicts.some(edit => !resolutions[edit.id])} onClick={() => {
        setFile(collision);
        setRun(collision.run);
        const merged: Record<string, Change> = {};
        for (const edit of changedItems) {
          const before = file?.items.find(i => i.id === edit.id);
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
      }}>合并到草稿</Button>
    </section>}
    {!file && !error && <StateView variant="loading" layout="feed" title="正在读取稿件" />}
    {file && <div className={editorGridClass} data-editor-layout={layoutPrefs.layout} data-editor-scenario={scenario}>
      {showOutlinePane && <aside className="rwb-stack-sm rwb-report-outline-pane">
        <h3>文件与底稿</h3>
        {filenames.map(name => <Button key={name} size="sm" aria-pressed={name === filename} disabled={!!count || busy || syncing || officePending || !!assignment}
          onClick={() => setFilename(name)}>{name}</Button>)}
        {!locked && <>
          <input type="file" hidden accept=".xlsx" ref={upload} onChange={e => {
            const input = e.target.files?.[0];
            e.target.value = '';
            if (input) void perform(() => addWorkbook(input));
          }} />
          <Button size="sm" disabled={frozen || !!count} onClick={() => upload.current?.click()}>添加本期底稿</Button>
        </>}
        <h3>大纲</h3>
        {groups.map(name => <Button size="sm" key={name} aria-pressed={group === name && !search}
          onClick={() => { setSearch(''); setGroup(name); setPage(0); setActive(''); }}>{name}</Button>)}
        {creation && <section className="rwb-stack-xs">
          <h3>来源信息</h3>
          <small>方式 · {origins[creation.mode] || creation.mode}</small>
          {creation.template_title && <small>模板 · {creation.template_title}</small>}
          {creation.detected && (
            <small>
              识别 · {creation.detected.group_count} 节/页 · {creation.detected.text_count} 段 · {creation.detected.chart_count} 图表对象
            </small>
          )}
          {!!creation.research_sources?.length && (
            <small>
              研究成果 · {creation.research_sources.map((s) => s.title).join('、')}
            </small>
          )}
          {creation.prompt && <small data-tooltip={creation.prompt}>要求 · {creation.prompt}</small>}
        </section>}
      </aside>}
      <section className="rwb-report-page">
        <div className="rwb-report-toolbar">
          <div className="rwb-action-row">
            {!showOutlinePane && filenames.length > 1 && (
              <Select
                aria-label="切换文件"
                value={filename}
                disabled={!!count || busy || syncing || officePending || !!assignment}
                onChange={(e) => setFilename(e.target.value)}
              >
                {filenames.map((name) => (
                  <option key={name} value={name}>{name}</option>
                ))}
              </Select>
            )}
            {!showOutlinePane && groups.length > 1 && (
              <Select
                aria-label="切换大纲章节"
                value={group}
                onChange={(e) => { setSearch(''); setGroup(e.target.value); setPage(0); setActive(''); }}
              >
                {groups.map((name) => (
                  <option key={name} value={name}>{name}</option>
                ))}
              </Select>
            )}
            <strong>{search ? '搜索结果' : group} · {visible.length}</strong>
          </div>
          <input type="search" placeholder="搜索文字、单元格或图表" aria-label="搜索文件" value={search}
            onChange={e => { setSearch(e.target.value); setPage(0); setActive(''); }} />
        </div>
        {pageCount > 1 && <div className="rwb-action-row">
          <Button size="sm" disabled={!page} onClick={() => setPage(page-1)}>上一页</Button>
          <span>{page+1} / {pageCount}</span>
          <Button size="sm" disabled={page+1 >= pageCount} onClick={() => setPage(page+1)}>下一页</Button>
        </div>}
        {!!unfilled && <Button size="sm" onClick={() => { setSearch('{{'); setPage(0); setActive(''); }}>待填写模板内容 · {unfilled}</Button>}
        {file.hasFormulas && <p className="rwb-muted-sm">公式显示 Excel 上次保存的结果。修改输入后，在 Excel 重算并回传。</p>}
        {!visible.length && <StateView variant="empty" title="没有匹配内容" />}
        {visible.slice(page*pageSize, (page+1)*pageSize).map(item => {
          const edit = changes[item.id];
          const value = edit?.value ?? item.value;
          return <label key={item.id} className={'rwb-report-field' + (item.kind === 'text' ? ' is-text' : '')}>
            <span>{search ? item.group + ' · ' : ''}{item.label}{edit ? ' *' : ''}</span>
            {item.kind === 'text'
              ? <textarea rows={Math.min(15, Math.max(2, Math.ceil(value.length / 30)))} readOnly={frozen}
                  style={{ fontSize: edit?.size ? edit.size + 'pt' : undefined, fontWeight: (edit?.bold ?? item.bold) ? 'bold' : undefined, textAlign: (edit?.align || item.align) as 'left' | 'center' | 'right' }}
                  value={value} onFocus={() => setActive(item.id)} onChange={e => patch(item.id, e.target.value)} />
              : <input value={value} readOnly={frozen || ['formula', 'readonly'].includes(item.kind)}
                  onFocus={() => setActive(item.id)} onChange={e => patch(item.id, e.target.value)} />}
          </label>;
        })}
      </section>
      {showAssistantPane && <aside className="rwb-stack-md rwb-report-assistant-pane">
        {smartUpdate && <section className="rwb-stack-sm" data-smart-update-panel="">
          <div className="rwb-smart-tpl-head">
            <h3>智能更新核对</h3>
            <Badge size="sm" tone={smartUpdate.pending_count ? 'warning' : 'success'}>
              待确认 {smartUpdate.pending_count}
            </Badge>
          </div>
          <small className="rwb-muted-sm">
            数值 {smartUpdate.updated_numbers.length} 处 · 图表 {smartUpdate.updated_charts.length} · 保留原图 {smartUpdate.preserved_images.length} · 反转 {smartUpdate.sign_flips.length}
          </small>
          {smartUpdate.sign_flips.length > 0 && (
            <StatusBanner tone="warning">
              检出 {smartUpdate.sign_flips.length} 处指标正负/方向反转，已定位受影响段落与标题。
            </StatusBanner>
          )}
          {smartUpdate.applied_rules.length > 0 && (
            <small className="rwb-muted-sm">
              已带入长期规则：{smartUpdate.applied_rules.map((r) => r.title).join('、')}
            </small>
          )}
          {smartUpdate.impact_items.slice(0, 12).map((imp) => (
            <div key={imp.id} className="rwb-smart-slot-row rwb-stack-xs">
              <div className="rwb-smart-tpl-head">
                <small>{imp.section} · {imp.kind === 'chart_title' ? '图表标题' : imp.kind === 'heading' ? '标题' : '正文'}</small>
                <Badge size="sm" tone={imp.status === 'applied' ? 'success' : imp.status === 'dismissed' ? 'neutral' : 'warning'}>
                  {imp.status === 'applied' ? '已更新' : imp.status === 'dismissed' ? '已忽略' : '待确认'}
                </Badge>
              </div>
              <small className="rwb-muted-sm">{imp.reason}</small>
              <div className="rwb-action-row">
                <Button size="sm" variant="ghost" onClick={() => {
                  const target = file.items.find((it) => it.id === imp.object_id);
                  if (target) {
                    setSearch('');
                    setGroup(target.group);
                    setActive(target.id);
                  }
                }}>定位</Button>
                {imp.status === 'pending' && !locked && <>
                  <Button size="sm" variant="primary" disabled={frozen || !!count || smartUpdateBusy}
                    onClick={() => void handleSmartImpact(imp.id, 'accept')}>采纳建议</Button>
                  <Button size="sm" variant="ghost" disabled={frozen || smartUpdateBusy}
                    onClick={() => void handleSmartImpact(imp.id, 'dismiss')}>忽略</Button>
                </>}
              </div>
            </div>
          ))}
        </section>}
        {current && <section className="rwb-stack-sm">
          <h3>{current.group} · {current.label}</h3>
          {series.length > 1 && <SeriesPreview data={series} />}
          {current.source && <span>数据来源 · {current.source}</span>}
          {current.formula && <code>={current.formula}</code>}
          {current.kind === 'text' && !locked && <>
            <div className="rwb-action-row">
              <Button size="sm" disabled={frozen} aria-pressed={changes[active]?.bold ?? current.bold ?? false}
                onClick={() => patch(active, selection!, {bold: !(changes[active]?.bold ?? current.bold)})}>加粗</Button>
              <Select aria-label="段落对齐" disabled={frozen} value={changes[active]?.align || current.align || ''}
                onChange={e => patch(active, selection!, {align: e.target.value || undefined})}>
                <option value="">原对齐方式</option><option value="left">左对齐</option>
                <option value="center">居中</option><option value="right">右对齐</option>
              </Select>
            </div>
            <label>字号（磅）<Select disabled={frozen} value={changes[active]?.size ?? ''}
              onChange={e => patch(active, selection!, {size: Number(e.target.value) || undefined})}>
              <option value="">{current.size || '沿用原稿'}</option>
              {[9,10.5,12,14,16,18,20,24,28,32,36,40,48].map(n => <option value={n} key={n}>{n}</option>)}
            </Select></label>
            {active.startsWith('word/document.xml:') && <label>段后间距（磅）<Select disabled={frozen} value={changes[active]?.after ?? ''}
              onChange={e => patch(active, selection!, {after: e.target.value ? Number(e.target.value) : undefined})}>
              <option value="">{current.after ?? '沿用原稿'}</option>
              {[0,3,6,9,12,18,24].map(n => <option value={n} key={n}>{n}</option>)}
            </Select></label>}
            {['editing', 'revision_requested'].includes(run.status) && !assignment && <>
              <h3>外部 Harness Agent</h3>
              {connectionError && <small>{connectionError}</small>}
              <Select aria-label="改稿连接" value={grant} disabled={frozen} onChange={e => setGrant(e.target.value)}>
                <option value="">选择改稿连接</option>
                {connections.map(item => <option key={item.id} value={item.id}>MCP · {item.label} · {item.id.slice(-6)}</option>)}
                {file.webhook && <option value="webhook">Webhook · {file.webhook.host}</option>}
              </Select>
              {!file.webhook && !count && <a href={'#/reports/' + run.workflow + '?tab=configuration'}>在规范与日程中配置 Webhook</a>}
              <textarea rows={3} maxLength={4000} disabled={frozen} placeholder="修改要求" aria-label="修改要求" value={instruction} onChange={e => setInstruction(e.target.value)} />
              <small>{count ? '请先保存本轮修改' : '发送期次、所选段落和改稿要求，完成后自动保存新版'}</small>
              <Button size="sm" variant="primary" disabled={frozen || !!count || !grant || !current.value.trim() || !instruction.trim()}
                onClick={() => perform(rewrite)}>直接改稿</Button>
            </>}
            {changes[active]?.value && changes[active].value.trim() !== current.value.trim() && (
              <Button size="sm" variant="ghost" pending={proposingRule} disabled={frozen}
                onClick={() => void promoteEditToLongTermRule()}>
                沉淀本次修改为长期规则
              </Button>
            )}
          </>}
        </section>}
        {!locked && books.length > 0 && file.items.some(i => !!i.source) && <section className="rwb-stack-sm">
          <h3>图表数据</h3>
          <Select aria-label="关联底稿" value={workbook} onChange={e => setBook(e.target.value)}>
            {books.map(b => <option key={b} value={b}>{b}</option>)}
          </Select>
          <Button size="sm" disabled={frozen || !!count} onClick={() => perform(() => save(true))}>按引用刷新图表</Button>
        </section>}
        {!locked && <ReportOfficeSync key={filename} url={url} filename={filename} revisions={history}
          disabled={frozen || !!count} onBusy={setSyncing} onPending={setOfficePending} saved={async updated => { setRun(updated); await read(); setNotice('本机修改已同步'); }} />}
        <RunCollaborationSection
          runId={run.id}
          defaultSectionTitle={current?.group || ''}
          locked={locked}
          compact
        />
        <RunQualityReviewSection
          runId={run.id}
          activeFilename={filename}
          activeObjectId={active}
          activeLabel={current?.label || ''}
          locked={locked}
          onLocateObject={(objectId) => {
            const target = file.items.find((item) => item.id === objectId);
            if (target) setActive(target.id);
          }}
          onMutated={async () => {
            await read();
          }}
        />
        <RunAccessCollabSection
          runId={run.id}
          activeFilename={filename}
          activeObjectId={active}
          locked={locked}
          onMutated={async () => {
            await read();
          }}
        />
        <RunKnowledgeIngestSection runId={run.id} activeFilename={filename} />
        <RunDeliveryExecutionSection runId={run.id} workflowId={run.workflow} />
        <section className="rwb-stack-sm">
          <h3>审阅与交付</h3>
          {!locked && (run.status === 'awaiting_review' ? <>
            <textarea placeholder="审阅意见" aria-label="审阅意见" rows={3} value={notes} onChange={e => setNotes(e.target.value)} />
            <div className="rwb-action-row">
              <Button disabled={frozen || !!count || officePending || !notes.trim()} onClick={() => perform(() => review('reject'))}>退回</Button>
              <Button variant="primary" disabled={frozen || !!count || officePending} onClick={() => perform(() => review('approve'))}>定稿</Button>
            </div>
          </> : <Button disabled={frozen || !!count || officePending} onClick={() => perform(() => review('submit'))}>提交审阅</Button>)}
          {run.artifacts.map(name => <a key={name} download={name} href={base + '/artifacts/' + encodeURIComponent(name)}>下载 {name}</a>)}
          {run.editor!.reviews.map((review, i) => <small key={i}>{review.decision === 'approve' ? '定稿' : '退回'} · {review.notes}</small>)}
        </section>
        <details><summary>文件历史 · {history.length} 版</summary>
          {history.map((v, i) => <p key={i}><a download={filename} href={url + '/versions/' + v.sha}>
            第 {i+1} 版 · {origins[v.origin] || v.origin} · {new Date(v.at*1000).toLocaleString('zh-CN')}</a>
            {v.workbook && <small> · {v.workbook} · 匹配 {v.matched}，缺少 {v.missing}</small>}
            {!!v.objects?.length && <small> · 共 {v.affected ?? v.objects.length} 处 · {v.objects.slice(0, 3).map(key =>
              file.items.find(item => item.id === key)?.label || '已移除').join('、')}</small>}
          </p>)}
        </details>
      </aside>}
    </div>}
  </div>;
}
