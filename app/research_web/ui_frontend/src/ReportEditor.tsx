import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, Select, StateView, StatusBanner } from './components';
import { ReportOfficeSync } from './ReportOfficeSync';
import { hasOfficeChangesSince, reportRequest, type DraftFile, type Period } from './report-editor-api';

interface Change {
  id: string;
  value: string;
  bold?: boolean;
  size?: number;
  after?: number;
  align?: string;
  agent?: boolean;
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
  history: '历史报告', template: '项目模板', office: 'Office 回传', web: '网页编辑', agent: '采纳 Agent 建议',
};

export function ReportEditor({ initial, api, title }: {initial: Period; api: string; title: string}) {
  const [run, setRun] = useState(initial);
  const versions = run.editor!.versions;
  const filenames = Object.keys(versions);
  const [filename, setFilename] = useState(filenames[0]);
  const [file, setFile] = useState<DraftFile>();
  const [group, setGroup] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const [active, setActive] = useState('');
  const [changes, setChanges] = useState<Record<string, Change>>({});
  const [book, setBook] = useState('');
  const [instruction, setInstruction] = useState('');
  const [candidate, setCandidate] = useState('');
  const [agent, setAgent] = useState<{sid: string; filename: string; object: string; original: string; pending: boolean; answer?: string}>();
  const [notes, setNotes] = useState('');
  const [busy, setBusy] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [officePending, setOfficePending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [collision, setCollision] = useState<DraftFile>();
  const [resolutions, setResolutions] = useState<Record<string, string>>({});
  const loadId = useRef(0);
  const upload = useRef<HTMLInputElement>(null);
  const base = api + '/report-runs/' + run.id;
  const url = base + '/editor/' + encodeURIComponent(filename);
  const count = Object.keys(changes).length;
  const locked = run.final === 'finalized' || run.final === 'invalidated';
  const frozen = locked || busy || syncing || !!collision;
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

  const read = useCallback(async (reset = false) => {
    const ticket = ++loadId.current;
    const latest = await reportRequest<DraftFile>(url);
    if (ticket !== loadId.current) return;
    setRun(latest.run);
    setFile(latest);
    setGroup(prev => !reset && latest.items.some(i => i.group === prev) ? prev : latest.items[0]?.group || '');
    setError('');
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

  useEffect(() => { setInstruction(''); }, [active, filename]);
  useEffect(() => {
    setCandidate(agent?.filename === filename && agent.object === active ? agent.answer || '' : '');
  }, [active, filename, agent]);

  useEffect(() => {
    if (!agent?.pending) return;
    const controller = new AbortController();
    let timer: number;
    async function poll() {
      if (!agent) return;
      try {
        const detail = await reportRequest<{status: string; messages: {role: string; text: string}[]}>(
          api + '/sessions/' + encodeURIComponent(agent.sid), {signal: controller.signal});
        if (controller.signal.aborted) return;
        if (detail.status === 'completed') {
          const answer = [...detail.messages].reverse().find(m => m.role === 'assistant' && m.text);
          if (!answer) throw new Error('本轮未返回改稿正文，请查看会话。');
          setAgent({...agent, pending: false, answer: answer.text});
          return;
        }
        if (['failed','cancelled','error','interrupted','waiting_input','waiting_approval'].includes(detail.status)) {
          throw new Error('改稿已暂停，请查看会话。');
        }
        timer = window.setTimeout(poll, 2500);
      } catch (err) {
        if (!controller.signal.aborted) {
          setAgent({...agent, pending: false});
          setError((err as Error).message);
        }
      }
    }
    timer = window.setTimeout(poll, 1500);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [agent, api]);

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
          revision: file.revision, edits: edits.map(({agent, ...edit}) => edit),
          origin: edits.some(edit => edit.agent) ? 'agent' : 'web',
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

  async function askAgent(external: boolean) {
    if (!current) return;
    const prompt = [
      title + ' · ' + run.period + ' · ' + filename,
      current.group + ' · ' + current.label,
      '只修改下列段落，保留事实和统计口径。仅返回建议正文，供作者确认。',
      instruction, changes[active]?.value ?? current.value,
    ].join('\n');
    if (external) {
      window.dispatchEvent(new CustomEvent('rwb:harness-open', {detail: { prompt, groupId: 'strategy', statusMessage: '报告局部改稿' }}));
      return;
    }
    const session = await reportRequest<{id: string}>(api + '/sessions', {
      method: 'POST', body: JSON.stringify({mode: 'claw', title: ('改稿 · ' + title + ' · ' + run.period).slice(0,120), source_scope: ['uploads']}),
    });
    const job = {sid: session.id, filename, object: active, original: changes[active]?.value ?? current.value};
    setAgent({...job, pending: false});
    await reportRequest(api + '/sessions/' + encodeURIComponent(session.id) + '/messages', {
      method: 'POST', headers: {'Idempotency-Key': crypto.randomUUID()}, body: JSON.stringify({text: prompt}),
    });
    setAgent({...job, pending: true});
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

  if (run.final === 'invalidated') return <StateView variant="error" title="定稿文件校验失败，请核对原件" />;
  return <div className="rwb-stack-sm">
    <header className="rwb-report-toolbar">
      <div className="rwb-action-row"><h1>{title}</h1><span>{run.period}</span>
        <Badge tone={locked ? 'success' : 'neutral'}>{locked ? '已定稿' : run.status === 'awaiting_review' ? '待审阅' : '编辑中'}</Badge>
      </div>
      <div className="rwb-action-row">
        {count > 0 && <Button size="sm" disabled={busy} onClick={() => { setChanges({}); setCollision(undefined); }}>撤销本轮修改</Button>}
        {!locked && <Button variant="primary" pending={busy} disabled={!count || frozen} onClick={() => perform(() => save())}>
          保存{count ? ' (' + count + ')' : ''}
        </Button>}
        {!count && <a href={'#/reports/' + run.workflow + '?tab=production&run=' + run.id}>期次详情</a>}
      </div>
    </header>
    {error && <StatusBanner tone="danger" actions={!count && <Button onClick={() => perform(() => read())}>重试</Button>}>{error}</StatusBanner>}
    {notice && <StatusBanner tone="info">{notice}</StatusBanner>}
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
    {file && <div className="rwb-report-editor">
      <aside className="rwb-stack-sm">
        <h3>文件与底稿</h3>
        {filenames.map(name => <Button key={name} size="sm" aria-pressed={name === filename} disabled={!!count || busy || syncing || officePending}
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
      </aside>
      <section className="rwb-report-page">
        <div className="rwb-report-toolbar">
          <strong>{search ? '搜索结果' : group} · {visible.length}</strong>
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
      <aside className="rwb-stack-md">
        {agent && <div className="rwb-action-row">
          <a href={'#/claw?session=' + encodeURIComponent(agent.sid)} target="_blank" rel="noreferrer">查看改稿会话</a>
          {agent.pending && <span role="status">正在改稿…</span>}
        </div>}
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
            <h3>Agent 改稿</h3>
            <textarea rows={3} placeholder="修改要求" aria-label="修改要求" value={instruction} onChange={e => setInstruction(e.target.value)} />
            <div className="rwb-action-row">
              <Button size="sm" disabled={frozen || agent?.pending || !instruction.trim()} onClick={() => perform(() => askAgent(false))}>Claw 改写</Button>
              <Button size="sm" disabled={frozen || !instruction.trim()} onClick={() => perform(() => askAgent(true))}>外部 Agent</Button>
            </div>
            {agent?.filename === filename && agent.object === active && selection !== agent.original && <small>发起后原文已改动，请对照当前段落再采纳。</small>}
            <textarea rows={4} aria-label="Agent 建议" placeholder="粘贴 Agent 返回的建议" value={candidate} onChange={e => setCandidate(e.target.value)} />
            <Button size="sm" disabled={frozen || !candidate.trim()} onClick={() => { patch(active, candidate, {agent: true}); setCandidate(''); }}>采纳建议</Button>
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
            第 {i+1} 版 · {origins[v.origin]} · {new Date(v.at*1000).toLocaleString('zh-CN')}</a>
            {v.workbook && <small> · {v.workbook} · 匹配 {v.matched}，缺少 {v.missing}</small>}
            {!!v.objects?.length && <small> · 共 {v.affected ?? v.objects.length} 处 · {v.objects.slice(0, 3).map(key =>
              file.items.find(item => item.id === key)?.label || '已移除').join('、')}</small>}
          </p>)}
        </details>
      </aside>
    </div>}
  </div>;
}
