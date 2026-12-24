import React, { useRef, useState } from 'react';
import { Button, Field, GlassModal, RefreshButton, Select } from './components';
import './project-tasks.css';

const root = '/api/research/project-tasks';
const states = { waiting: '待领取', claimed: '已领取', revoked: '已撤回授权', received: '已收件，待核验', accepted: '核验通过，未外发', rejected: '核验未通过' };
type Task = { id: string; manual?: boolean; goal: string; grant_id: string | null; status: keyof typeof states; result?: string; submission_id?: string; as_of: string; deliverable: string; files: { file_id: string; session_id: string; sha256: string }[] };
type Source = { id: string; session_id: string; session_title: string; name: string; sha256: string; size: number };
type Connection = { id: string; label: string; revoked: boolean; expires_at: number | null; scopes: string[] };
type History = { items: Task[]; project_id: string; mode: string };

const fileKey = (file: Source) => `${file.session_id}/${file.id}/${file.sha256}`;
const usable = (item: Connection) => !item.revoked && (item.expires_at == null || item.expires_at * 1000 > Date.now())
  && item.scopes.includes('rwb.data.configured');

function RequiredText({ name, label, maxLength, rows, disabled }: {
  name: string; label: string; maxLength: number; rows?: number; disabled?: boolean;
}) {
  const [error, setError] = useState('');
  const message = `请填写${label}`;
  const props = {
    name, required: true, maxLength, disabled,
    onInvalid: () => setError(message),
    onChange: ({ currentTarget }: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      const filled = Boolean(currentTarget.value.trim());
      currentTarget.setCustomValidity(filled ? '' : message);
      if (filled) setError('');
    },
  };
  return <Field label={label} required error={error}>{attrs => rows
    ? <textarea {...attrs} {...props} className="rwb-textarea" rows={rows} />
    : <input {...attrs} {...props} className="rwb-input" />}</Field>;
}

async function request<T>(url: string, body?: object): Promise<T> {
  const response = await fetch(url, { cache: 'no-store', credentials: 'same-origin', ...(body ? {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  } : {}) });
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    throw new Error(detail?.error?.message || `请求失败（${response.status}），请刷新后重试`);
  }
  return response.json();
}

export function ProjectTasks({ sessionId }: { sessionId: string }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [history, setHistory] = useState<History>();
  const [files, setFiles] = useState<Source[]>([]);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [grant, setGrant] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [stale, setStale] = useState(false);
  const [fileError, setFileError] = useState(false);
  const [connectionError, setConnectionError] = useState('');
  const [chosen, setChosen] = useState<string[]>([]);
  const selected = files.filter(file => chosen.includes(fileKey(file)));
  const missing = chosen.length - selected.length;
  const invalidGrant = grant && !connections.some(item => item.id === grant && usable(item));
  const locked = busy || stale;
  const pending = useRef<{ body: string; id: string } | null>(null);
  const historyUrl = `${root}?session_id=${encodeURIComponent(sessionId)}`;

  async function run(work: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('');
    try { await work(); }
    catch (err) { setError(err instanceof Error ? err.message : '操作失败，请重试'); }
    finally { setBusy(false); }
  }

  function refresh() {
    void run(async () => {
      setRefreshing(true);
      const current = await request<History>(historyUrl).catch(err => {
        setStale(true);
        throw err;
      });
      setStale(false);
      setHistory(current);
      const [project, tokens] = await Promise.allSettled([
        request<{ files: Source[] }>(`/api/research/projects/${encodeURIComponent(current.project_id)}?mode=${encodeURIComponent(current.mode)}`),
        request<{ allowed: boolean; dev_preview?: boolean; items: Connection[] }>('/api/server/me/mcp-tokens'),
      ]);
      setFileError(project.status === 'rejected');
      setFiles(project.status === 'fulfilled' ? project.value.files : []);
      const problem = tokens.status === 'rejected' ? '连接列表读取失败，请刷新重试。'
        : !tokens.value.allowed || tokens.value.dev_preview ? '当前账号或环境未开放外部连接。' : '';
      setConnectionError(problem);
      setConnections(!problem && tokens.status === 'fulfilled' ? tokens.value.items.filter(usable) : []);
    }).finally(() => setRefreshing(false));
  }

  function checkGrant() {
    if (grant && !connections.some(item => item.id === grant && usable(item))) {
      throw new Error('无法确认所选连接有效，请刷新或重新选择。');
    }
  }

  function save(form: HTMLFormElement) {
    if (!history || locked || missing) return;
    const data = new FormData(form);
    const body = { session_id: sessionId, project_id: history.project_id, grant_id: grant || null,
      goal: data.get('goal'), as_of: data.get('as_of'), deliverable: data.get('deliverable'),
      files: selected.map(f => ({ session_id: f.session_id, file_id: f.id, sha256: f.sha256 })) };
    void run(async () => {
      checkGrant();
      if (selected.length > 16 || selected.reduce((n, f) => n + f.size, 0) > 98304) throw new Error('所选资料最多 16 项，合计不超过 96 KiB');
      const text = JSON.stringify(body);
      if (pending.current?.body !== text) pending.current = { body: text, id: crypto.randomUUID() };
      const item = await request<Task>(root, { ...body, request_id: pending.current.id });
      pending.current = null;
      setHistory({ ...history, items: [...history.items.filter(t => t.id !== item.id), item] });
      form.reset(); setChosen([]); setGrant(''); setNotice(item.grant_id ? '任务已保存，等待指定连接领取。' : '任务已保存，尚未分配。');
    });
  }

  function download(task: Task) {
    void run(async () => {
      const packet = await request<object>(`${root}/${task.id}/manual-package`, {});
      setHistory(old => old && ({ ...old, items: old.items.map(t => t.id === task.id
        ? { ...t, status: 'claimed' as const, manual: true } : t) }));
      const link = document.createElement('a');
      link.href = URL.createObjectURL(new Blob([JSON.stringify(packet, null, 2)], { type: 'application/json' }));
      link.download = `research-${task.id}.json`;
      try { link.click(); }
      finally { window.setTimeout(() => URL.revokeObjectURL(link.href), 1000); }
      setNotice('已生成人工交接包。请确认文件下载成功，在选定客户端自行启动任务。');
    });
  }

  function receive(task: Task, form: HTMLFormElement) {
    const result = String(new FormData(form).get('result') || '').trim();
    void run(async () => {
      if (!result) throw new Error('请填写成果正文');
      // Each manual task accepts exactly one result, including after a lost response.
      const submission_id = task.id;
      await request(`${root}/${task.id}/manual-result`, { submission_id, result });
      setHistory(await request<History>(historyUrl));
      setNotice('人工成果已收件，请核验。');
    });
  }

  function change(task: Task, action: 'assign' | 'revoke' | 'accepted' | 'rejected') {
    void run(async () => {
      if (action === 'assign') checkGrant();
      const review = action === 'accepted' || action === 'rejected';
      const payload = review ? { submission_id: task.submission_id, decision: action } : action === 'assign' ? { grant_id: grant } : {};
      const item = await request<Task>(`${root}/${task.id}/${review ? 'review' : action}`, payload);
      setHistory(old => old && ({ ...old, items: old.items.map(t => t.id === item.id ? item : t) }));
      setNotice(review ? '已记录核验意见，未执行外发。' : action === 'assign' ? '已指定连接。' : '已停止后续读取和写回，外部已取得的副本无法收回。');
    });
  }

  return <>
    <Button size="sm" aria-haspopup="dialog" disabled={busy} onClick={e => { e.currentTarget.closest<HTMLElement>('[popover]')?.hidePopover(); setOpen(true); refresh(); }}>外部委托</Button>
    <GlassModal open={open} title="外部研究委托" onClose={() => {
      setOpen(false); setHistory(undefined); setChosen([]); setGrant('');
    }}>
      <div className="project-tasks">
        <div className="button-row"><RefreshButton label="刷新状态" loading={refreshing} disabled={busy} onClick={refresh} /><span role="status">{busy ? '处理中…' : notice}</span></div>
        {error && <p role="alert">{error}</p>}
        {open && history && <>
          {stale && <p role="alert">委托状态更新失败，已保留草稿，请刷新后继续。</p>}
          <Field label="执行连接" description={connectionError || (!connections.length ? '暂无可用连接，可先保存任务。' : undefined)}
            error={invalidGrant ? '所选连接无法使用，请刷新、重新选择或改为暂不分配。' : undefined}>
            {attrs => <Select {...attrs} name="connection" value={grant} disabled={locked} onChange={e => setGrant(e.target.value)}>
              <option value="">暂不分配</option>
              {invalidGrant && <option value={grant} disabled>原连接待确认 · {grant.slice(-6)}</option>}
              {connections.filter(usable).map(c => <option key={c.id} value={c.id}>{c.label} · {c.id.slice(-6)}</option>)}
            </Select>}
          </Field>
          <form method="post" action={root} aria-label="新建研究委托" onSubmit={e => { e.preventDefault(); save(e.currentTarget); }}>
            <fieldset disabled={locked}><legend>新建委托</legend>
              <RequiredText name="goal" label="研究目标" maxLength={4000} rows={3} />
              <RequiredText name="as_of" label="研究时点" maxLength={100} />
              <RequiredText name="deliverable" label="成果要求" maxLength={1000} />
              {fileError && <p role="alert">项目资料读取失败，请刷新重试。</p>}
              {missing > 0 && <div role="alert">有 {missing} 项已选附件{fileError ? '暂时无法核对' : '已删除或版本已变化'}，请刷新或移除后重新选择。
                <Button size="sm" onClick={() => setChosen(selected.map(fileKey))}>移除未确认附件</Button>
              </div>}
              <details><summary>授权项目资料（已选 {chosen.length} 项，最多 16 项、合计 96 KiB）</summary>
                {!fileError && !files.length && <p>暂无可选文件</p>}
                {files.map(f => {
                  const id = fileKey(f);
                  return <label className="task-file" key={id}><input type="checkbox" name={id} checked={chosen.includes(id)}
                    onChange={e => setChosen(e.target.checked ? [...chosen, id] : chosen.filter(key => key !== id))} />
                    {f.session_title} / {f.name}（{Math.ceil(f.size / 1024)} KiB）</label>;
                })}
              </details>
              <small>领取时仅交付以上要求和勾选的文件，不附带对话全文。内部方法、网页证据和受控报告不可作为普通附件。撤回授权无法收回已交付的副本。</small>
              <Button type="submit" variant="primary" disabled={locked || Boolean(invalidGrant) || missing > 0}>{grant ? '委托给所选连接' : '保存待分配任务'}</Button>
            </fieldset>
          </form>
          <h3>本会话的委托（{history.items.length}）</h3>
          {[...history.items].reverse().map(task => <article key={task.id}>
            <strong>{task.goal}</strong><p>{task.manual && '人工交接 · '}{!task.grant_id && task.status === 'waiting' ? '待分配' : task.manual && task.status === 'claimed' ? '已生成任务包' : states[task.status]} {task.grant_id && (connections.find(c => c.id === task.grant_id)?.label || (connectionError ? '连接状态未确认' : '连接已失效或不可用'))}</p>
            <p>{task.as_of} · {task.deliverable}</p>
            {task.files.map(ref => <p key={`${ref.session_id}/${ref.file_id}`}>{files.find(f => f.id === ref.file_id && f.session_id === ref.session_id && f.sha256 === ref.sha256)?.name || (fileError ? '附件版本未确认' : '原版本不可用')} · {ref.sha256.slice(0, 12)}</p>)}
            {!task.grant_id && (task.status === 'waiting' || (task.manual && task.status === 'claimed')) && <>
              <small>任务包包含上述要求和已授权附件。生成后仅支持人工交接，不会自动外发。</small>
              <Button disabled={locked} onClick={() => download(task)}>{task.manual ? '重新下载任务包' : '转为人工交接并下载'}</Button>
            </>}
            {task.manual && task.status === 'claimed' && <form method="post" action={root} aria-label={`录入成果：${task.goal}`} onSubmit={e => { e.preventDefault(); receive(task, e.currentTarget); }}>
              <RequiredText label="成果正文" name="result" rows={4} maxLength={10000} disabled={locked} />
              <Button type="submit" disabled={locked}>录入成果并待核验</Button>
            </form>}
            {task.result && <pre>{task.result}</pre>}
            {task.status === 'received' && <div className="button-row">
              <Button disabled={locked} onClick={() => change(task, 'accepted')}>核验通过</Button>
              <Button disabled={locked} onClick={() => change(task, 'rejected')}>核验未通过</Button>
            </div>}
            {task.status === 'waiting' && grant && !invalidGrant && grant !== task.grant_id && <Button disabled={locked} onClick={() => change(task, 'assign')}>分配给所选连接</Button>}
            {['waiting','claimed'].includes(task.status) && <Button variant="danger" disabled={locked} onClick={() => change(task, 'revoke')}>撤回授权</Button>}
          </article>)}
        </>}
      </div>
    </GlassModal>
  </>;
}
