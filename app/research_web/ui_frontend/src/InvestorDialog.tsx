import React, { useEffect, useRef, useState } from 'react';
import { Button, Field, GlassModal, Select } from './components';
import {
  api, authorize, failure, matches, question, readSession, roster, sendQuestion, sessionTitle,
  type Conversation, type HistoryRow, type Investor,
} from './investor-session';
import { citationNote, excerpts, unsafeText, withEvidence, type Published } from './investor-excerpts';
import './styles/investor-dialog.css';

const Guide = React.createContext<(text: string) => React.ReactNode>(text => text);

function SourceText({ title, text }: { title: string; text: string }) {
  const render = React.useContext(Guide);
  const [open, setOpen] = useState(false);
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{title}</summary>
    {open && <div className="rwb-investor-text" tabIndex={0}>{render(text)}</div>}
  </details>;
}

function Answer({ text }: { text: string }) {
  return <div className="rwb-investor-answer">{text.split(/(\*\*[^*\n]+\*\*)/g).map((part, i) =>
    i % 2 ? <strong key={i}>{part.slice(2, -2)}</strong> : part)}</div>;
}

const frames = [
  ['生意质量', '哪些证据表明竞争优势能延续？', '盈利增长能否转化为自由现金流？'],
  ['估值与安全边际', '当前价格隐含了怎样的增长假设？', '悲观情景下还有多少安全边际？'],
  ['周期与拐点', '哪些领先指标支持周期反转？', '库存和资本开支在哪些条件下会改变判断？'],
  ['风险与反证', '最可能推翻核心假设的事实是什么？', '怎样区分暂时波动与永久损失？'],
];

function useEdition(person?: Investor) {
  const [source, setSource] = useState<Published>();
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    setSource(undefined);
    setError('');
    if (person) api.capabilityVersion(person.id, person.version).then(data => {
      if (!matches(data, person) || !Array.isArray(data.files) || typeof data.instructions !== 'string' ||
        data.files.some(f => !f || typeof f.path !== 'string' || (f.content != null && typeof f.content !== 'string'))) throw new Error('材料版本不一致');
      if (current) setSource(data);
    }).catch(e => { if (current) setError(failure(e)); });
    return () => { current = false; };
  }, [person, attempt]);
  return { source: source && person && matches(source, person) ? source : undefined,
    error, reload: () => setAttempt(n => n + 1) };
}

function Materials({ person, edition }: { person: Investor; edition: ReturnType<typeof useEdition> }) {
  const { source, error, reload } = edition;
  const labels: Record<string, string> = {
    'references/casebook.md': '案例与反证',
    'references/voice.md': '表达样本与出处',
    'references/a-share-pit-empirical.md': '历史检验',
  };
  const sources = source ? [
    { title: '方法与适用边界', path: 'SKILL.md', text: source.instructions },
    ...source.files.flatMap(f => f.content && Object.hasOwn(labels, f.path)
      ? [{ title: labels[f.path], path: f.path, text: f.content }] : []),
  ].filter(s => s.text) : [];
  if (error) return <p role="alert">{error} · 仅保留草稿<Button onClick={reload}>重试</Button></p>;
  if (!source) return <small role="status">读取发布版本…</small>;
  return <details>
    <summary>研究依据 · v{person.version}</summary>
    <small>{person.id} · 版本资料仅供查阅，不代表模型已读。表达样本不可直接作为本人原话。</small>
    {sources.map(source => <SourceText key={source.path} title={source.title + ' · ' + source.path} text={source.text} />)}
  </details>;
}

type Task = { text: string; token: string; draft: string; selected: string };
function makeTask(prompt: string, selected: string): Task {
  return { text: withEvidence(prompt, selected), token: crypto.randomUUID(), draft: prompt, selected };
}
function Side({ person, task, recover, reserved, edition, preview }: {
  edition: ReturnType<typeof useEdition>; preview: string;
  person: Investor; task?: Task; recover?: string; reserved: Set<string>;
}) {
  const [row, setRow] = useState<Conversation>();
  const [draft, setDraft] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<Task>();
  const selected = React.useMemo(() => {
    if (pending) return pending.selected;
    if (draft) return edition.source ? excerpts(person, edition.source, draft) : '';
    return task?.selected || preview;
  }, [draft, edition.source, pending, person, preview, task]);
  const session = useRef(recover);
  const started = useRef('');
  const lock = useRef(false);
  const retryable = row && ['failed', 'cancelled', 'interrupted'].includes(row.status);
  const lastQuestion = row?.messages.filter(m => m.role === 'user').at(-1)?.text.split('分列历史依据、当前事实')[0].trim() || task?.draft;
  const running = row?.status === 'running' || row?.can_cancel;
  async function run(action: 'send' | 'cancel' | 'read', request?: Task) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError('');
    try {
      if (action === 'send' || (action === 'read' && !row)) await authorize(person);
      if (action === 'send' && request) {
        if (!session.current) {
          const created = await api.create({ mode: 'claw', title: sessionTitle(person) });
          if (!created.id || created.mode !== 'claw' || reserved.has(created.id)) {
            throw new Error('未能建立独立会话');
          }
          reserved.add(created.id);
          session.current = created.id;
        } else if (row) {
          const current = await readSession(session.current, person);
          if (current.status === 'running' || current.can_cancel) throw new Error('请先刷新当前会话');
        }
        setPending(request);
        await sendQuestion(session.current, person, request.text, request.token);
        setDraft('');
      }
      if (!session.current) throw new Error('缺少会话');
      if (action === 'cancel') {
        const current = await readSession(session.current, person);
        if (current.can_cancel) await api.cancel(session.current);
      }
      const next = await readSession(session.current, person);
      setRow(next);
      setPending(undefined);
    } catch (e) {
      if (request) {
        setDraft(request.draft);
        // Only allow edits on a definitive rejection. Unknown results retain the original key.
        const status = (e as { status?: number })?.status;
        if (status && [400, 403, 422].includes(status)) setPending(undefined);
      }
      setError(failure(e));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  useEffect(() => {
    if (task && started.current !== task.token) {
      started.current = task.token;
      void run('send', task);
    } else if (recover && !started.current) {
      started.current = recover;
      session.current = recover;
      void run('read');
    }
  }, [task, recover]);
  useEffect(() => {
    if (!running || busy || error) return;
    const timer = window.setTimeout(() => void run('read'), 3000);
    return () => window.clearTimeout(timer);
  }, [running, busy, error, row]);
  return <section aria-label={person.name}>
    <strong>{person.name}</strong>
    <p>{person.description.split('用户说')[0]}</p>
    <Materials person={person} edition={edition} />
    {!task && !recover && !draft && !selected && edition.source && <small>缺少可用方法选段，仅保留草稿。</small>}
    {selected && ((!task && !recover) || draft || pending) && <details className="rwb-investor-preview">
      <summary>{pending ? '待核对材料' : draft ? '追问随附材料' : '随问题发送的材料'} · {selected.length} 字符</summary>
      <div className="rwb-investor-text" tabIndex={0}>{selected}</div>
    </details>}
    {row?.messages.map((m, i) => ['assistant', 'user'].includes(m.role) &&
      <div className="rwb-investor-turn" key={i}>
        <small>{m.role === 'user' ? '我的提问' : '模拟分析 · ' + citationNote(person,
          row.messages.slice(0, i).reverse().find(turn => turn.role === 'user')?.text || '', m.text)}</small>
        {m.role === 'user' && m.text.includes('【材料开始】') ? <>
          <div className="rwb-investor-text">{m.text.split('分列历史依据、当前事实')[0].split('仅按本会话绑定的投资方法')[0].trim()}</div>
          <details><summary>完整提问与材料</summary><div className="rwb-investor-text">{m.text}</div></details>
        </> : <Answer text={m.text} />}
      </div>)}
    {(task || recover) && <>
      <div className="rwb-action-row">
        <small role="status">{running ? '分析中' : busy ? '处理中…' :
          row ? ({ failed: '执行失败', cancelled: '已取消', interrupted: '执行中断' } as Record<string,string>)[row.status] ||
            (row.messages.length ? '站内记录' : '暂无可显示的消息') : '草稿'}</small>
        {session.current && <Button size="sm" disabled={busy} onClick={() => run('read')}>刷新</Button>}
        {retryable && lastQuestion && <Button size="sm" disabled={busy}
          onClick={() => setDraft(lastQuestion)}>填回原问题</Button>}
        {row?.can_cancel && <Button size="sm" variant="danger" disabled={busy} onClick={() => run('cancel')}>取消</Button>}
      </div>
      {error && <p role="alert">{error} 请先核对站内历史，未自动重发。</p>}
      <Field label={row ? '单独追问' : '提问草稿'}>{attrs =>
        <textarea {...attrs} rows={2} maxLength={24000} disabled={busy} value={draft} onChange={e => setDraft(e.target.value)} />
      }</Field>
      {unsafeText(draft) && <small>请移除联系方式、链接或疑似凭据。</small>}
      <Button disabled={busy || running || !selected || unsafeText(draft) || !draft.trim() || Boolean(recover && !row) ||
        Boolean(pending && draft !== pending.draft)}
        onClick={() => run('send', pending || makeTask(draft, selected))}>
        {pending ? '重试原请求' : row ? '追问' : '重试'}
      </Button>
    </>}
  </section>;
}

export function InvestorDialog({ entry, compare, onClose, renderGuide }: {
  entry: { id: string; name: string; version?: string | number | null };
  compare: boolean; onClose: () => void; renderGuide: (text: string) => React.ReactNode;
}) {
  const [people, setPeople] = useState<Investor[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [second, setSecond] = useState('');
  const [pair, setPair] = useState(compare);
  const [frame, setFrame] = useState(0);
  const [target, setTarget] = useState('');
  const [draft, setDraft] = useState('');
  const [tasks, setTasks] = useState<Task[]>([]);
  const [history, setHistory] = useState<HistoryRow[]>([]);
  const [recover, setRecover] = useState('');
  const reserved = useRef(new Set<string>());
  const primary = people.find(p => p.id === entry.id && p.version === Number(entry.version));
  const other = people.find(p => pair && p.id === second && p.id !== entry.id);
  const left = useEdition(primary);
  const right = useEdition(other);
  const query = [target, frames[frame][0], draft].join(' ');
  const selections = React.useMemo(() => [
    primary && left.source ? excerpts(primary, left.source, query) : '',
    other && right.source ? excerpts(other, right.source, query) : '',
  ], [primary, other, left.source, right.source, query]);
  const invalid = unsafeText(query) || !selections[0] || (pair && !selections[1]);
  const active = Boolean(tasks.length || recover);
  useEffect(() => {
    roster().then(setPeople).catch(e => setError(failure(e))).finally(() => setLoading(false));
  }, []);
  async function findHistory() {
    if (!primary) return;
    try {
      const rows = (await api.sessions()).items.filter(h => h.mode === 'claw' && h.title === sessionTitle(primary));
      setHistory(rows);
      setError(rows.length ? '' : '未找到同名会话。改名后的记录请从站内历史打开。');
    } catch (e) { setError(failure(e)); }
  }
  function submit() {
    if (invalid || !primary || (pair && !other) || active) return;
    if (pair && !window.confirm('将分别创建两个独立会话，发送两次相同提问，可能产生两次模型费用。确认发送？')) return;
    const text = question(target, frames[frame][0], draft);
    setTasks(selections.slice(0, pair ? 2 : 1).map(selected => makeTask(text, selected)));
  }
  return <GlassModal open size="lg" title={pair ? '面对面 · 双人对比' : '面对面 · ' + entry.name}
    onClose={onClose} closeOnBackdrop={false} className="rwb-investor-dialog">
    <div className="rwb-investor">
      <small>公开方法模拟研究 · 非本人发言。案例转述与真实引语须分别核对原始出处。</small>
      {error && <p role="alert">{error}</p>}
      {loading ? <p role="status">核对技能权限与发布版本…</p> : !primary &&
        <p role="alert">当前技能或版本不可用，仅可编辑草稿。</p>}
      {!active && <>
        <div className="rwb-action-row">
          <Select aria-label="研究框架" value={frame} onChange={e => setFrame(Number(e.target.value))}>
            {frames.map(([name], i) => <option key={name} value={i}>{name}</option>)}
          </Select>
          {pair && <Select aria-label="对比视角" value={second} onChange={e => setSecond(e.target.value)}>
            <option value="">选择另一位大师</option>
            {Array.from(new Set(people.map(p => p.category))).map(c =>
              <optgroup label={c} key={c}>{people.filter(p => p.category === c && p.id !== entry.id)
                .map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</optgroup>)}
          </Select>}
          <Button onClick={() => setPair(!pair)}>{pair ? '切回单人' : '加入对比'}</Button>
          {!pair && primary && <Button onClick={findHistory}>恢复历史</Button>}
        </div>
        {!pair && history.map(h => <Button key={h.id} onClick={() => { setError(''); setRecover(h.id); }}>
          打开 {new Date(h.updated_at).toLocaleString()} · {h.id.slice(0, 8)}
        </Button>)}
        <Field label="标的与上下文">{attrs =>
          <textarea {...attrs} rows={2} maxLength={12000} placeholder="公司或资产、截至日期、已知数据和资料来源"
            value={target} onChange={e => setTarget(e.target.value)} />
        }</Field>
        <Field label="研究问题">{attrs =>
          <textarea {...attrs} rows={2} maxLength={8000} value={draft} placeholder="输入问题，或选择下方推荐问题"
            onChange={e => setDraft(e.target.value)} />
        }</Field>
        <div className="rwb-action-row">{frames[frame].slice(1).map(q =>
          <Button key={q} size="sm" onClick={() => setDraft(q)}>{q}</Button>)}</div>
        <div className="rwb-action-row">
          <small>看多与看空依据 · 反证 · 验证条件{pair && ' · 两次独立请求，可能分别计费'}</small>
          {unsafeText(query) && <small>请移除联系方式、链接或疑似凭据。</small>}
          <Button variant="primary" disabled={invalid || !primary || (pair && !other) || !draft.trim() || !target.trim()}
            onClick={submit}>{pair ? '确认双人提问' : '提问'}</Button>
        </div>
      </>}
      {active && <small>{tasks.length ? '各侧独立处理，请核对受理状态' : '恢复站内会话'} · 关闭窗口不会取消任务，可按单侧恢复历史。</small>}
      <Guide.Provider value={renderGuide}><div className="rwb-investor-columns">
        {primary && <Side edition={left} preview={selections[0]} person={primary} task={tasks[0]} recover={recover} reserved={reserved.current} />}
        {other && <Side edition={right} preview={selections[1]} key={other.id} person={other} task={tasks[1]} reserved={reserved.current} />}
      </div></Guide.Provider>
    </div>
  </GlassModal>;
}
