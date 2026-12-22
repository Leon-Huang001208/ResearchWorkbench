import React, { useRef, useState } from 'react';
import { Button, GlassModal } from './components';
import './project-tasks.css';

const root = '/api/research/project-tasks';
const states = { waiting: '待领取', claimed: '已领取', revoked: '已撤回授权', received: '已收件，待核验', accepted: '核验通过，未外发', rejected: '核验未通过' };
type Task = { id: string; manual?: boolean; goal: string; grant_id: string | null; status: keyof typeof states; result?: string; submission_id?: string; as_of: string; deliverable: string; files: { file_id: string; session_id: string; sha256: string }[] };
type Source = { id: string; session_id: string; session_title: string; name: string; sha256: string; size: number };
type Connection = { id: string; label: string; revoked: boolean; expires_at: number | null; scopes: string[] };
type History = { items: Task[]; project_id: string; mode: string };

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
      setConnections([]);
      setFiles([]);
      setGrant('');
      const current = await request<History>(historyUrl).catch(err => {
        setHistory(undefined);
        throw err;
      });
      setHistory(current);
      const [project, tokens] = await Promise.allSettled([
        request<{ files: Source[] }>(`/api/research/projects/${encodeURIComponent(current.project_id)}?mode=${encodeURIComponent(current.mode)}`),
        request<{ allowed: boolean; items: Connection[] }>('/api/server/me/mcp-tokens'),
      ]);
      setFiles(project.status === 'fulfilled' ? project.value.files : []);
      const available = tokens.status === 'fulfilled' && tokens.value.allowed ? tokens.value.items.filter(
        item => !item.revoked && (!item.expires_at || item.expires_at * 1000 > Date.now()) && item.scopes.includes('rwb.data.configured'),
      ) : [];
      setConnections(available);
      setNotice([project.status === 'rejected' && '未能读取项目资料。', !available.length && '暂无可用连接，可先保存任务。'].filter(Boolean).join(''));
    });
  }

  function save(form: HTMLFormElement) {
    if (!history) return;
    const data = new FormData(form);
    const selected = files.filter(file => data.has(`${file.session_id}/${file.id}/${file.sha256}`));
    const body = { session_id: sessionId, project_id: history.project_id, grant_id: grant || null,
      goal: data.get('goal'), as_of: data.get('as_of'), deliverable: data.get('deliverable'),
      files: selected.map(f => ({ session_id: f.session_id, file_id: f.id, sha256: f.sha256 })) };
    void run(async () => {
      if (selected.length > 16 || selected.reduce((n, f) => n + f.size, 0) > 98304) throw new Error('所选资料最多 16 项，合计不超过 96 KiB');
      const text = JSON.stringify(body);
      if (pending.current?.body !== text) pending.current = { body: text, id: crypto.randomUUID() };
      const item = await request<Task>(root, { ...body, request_id: pending.current.id });
      pending.current = null;
      setHistory({ ...history, items: [...history.items.filter(t => t.id !== item.id), item] });
      form.reset(); setGrant(''); setNotice(item.grant_id ? '任务已保存，等待指定连接领取。' : '任务已保存，尚未分配。');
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
      const review = action === 'accepted' || action === 'rejected';
      const payload = review ? { submission_id: task.submission_id, decision: action } : action === 'assign' ? { grant_id: grant } : {};
      const item = await request<Task>(`${root}/${task.id}/${review ? 'review' : action}`, payload);
      setHistory(old => old && ({ ...old, items: old.items.map(t => t.id === item.id ? item : t) }));
      setNotice(review ? '已记录核验意见，未执行外发。' : action === 'assign' ? '已指定连接。' : '已停止后续读取和写回，外部已取得的副本无法收回。');
    });
  }

  return <>
    <button type="button" className="button small" aria-haspopup="dialog" disabled={busy} onClick={() => { setGrant(''); setOpen(true); refresh(); }}>外部委托</button>
    <GlassModal open={open} title="外部研究委托" onClose={() => setOpen(false)}>
      <div className="project-tasks">
        <div className="button-row"><Button disabled={busy} onClick={refresh}>刷新状态</Button><span role="status">{busy ? '处理中…' : notice}</span></div>
        {error && <p role="alert">{error}</p>}
        {open && history && <>
          <label>执行连接<select className="rwb-select" name="connection" value={grant} disabled={busy} onChange={e => setGrant(e.target.value)}>
            <option value="">暂不分配</option>{connections.map(c => <option key={c.id} value={c.id}>{c.label} · {c.id.slice(-6)}</option>)}
          </select></label>
          <form method="post" action={root} aria-label="新建研究委托" onSubmit={e => { e.preventDefault(); save(e.currentTarget); }}>
            <fieldset disabled={busy}><legend>新建委托</legend>
              <label>研究目标（必填）<textarea name="goal" required maxLength={4000} rows={3} /></label>
              <label>研究时点（必填）<input name="as_of" required maxLength={100} /></label>
              <label>成果要求（必填）<input name="deliverable" required maxLength={1000} /></label>
              <details><summary>授权项目资料（可选，最多 16 项、合计 96 KiB）</summary>
                {!files.length && <p>暂无可选文件</p>}
                {files.map(f => { const id = `${f.session_id}/${f.id}/${f.sha256}`; return <label className="task-file" key={id}><input type="checkbox" name={id} />{f.session_title} / {f.name}（{Math.ceil(f.size / 1024)} KB）</label>; })}
              </details>
              <small>领取时仅交付以上要求和勾选的文件，不附带对话全文。内部方法、网页证据和受控报告不可作为普通附件。撤回授权无法收回已交付的副本。</small>
              <Button type="submit" variant="primary" disabled={busy}>{grant ? '委托给所选连接' : '保存待分配任务'}</Button>
            </fieldset>
          </form>
          <h3>本会话的委托（{history.items.length}）</h3>
          {[...history.items].reverse().map(task => <article key={task.id}>
            <strong>{task.goal}</strong><p>{task.manual && '人工交接 · '}{!task.grant_id && task.status === 'waiting' ? '待分配' : task.manual && task.status === 'claimed' ? '已生成任务包' : states[task.status]} {task.grant_id && (connections.find(c => c.id === task.grant_id)?.label || '连接不可用')}</p>
            <p>{task.as_of} · {task.deliverable}</p>
            {task.files.map(ref => <p key={`${ref.session_id}/${ref.file_id}`}>{files.find(f => f.id === ref.file_id && f.session_id === ref.session_id && f.sha256 === ref.sha256)?.name || '原版本不可用'} · {ref.sha256.slice(0, 12)}</p>)}
            {!task.grant_id && (task.status === 'waiting' || (task.manual && task.status === 'claimed')) && <>
              <small>任务包包含上述要求和已授权附件。生成后仅支持人工交接，不会自动外发。</small>
              <Button disabled={busy} onClick={() => download(task)}>{task.manual ? '重新下载任务包' : '转为人工交接并下载'}</Button>
            </>}
            {task.manual && task.status === 'claimed' && <form method="post" action={root} onSubmit={e => { e.preventDefault(); receive(task, e.currentTarget); }}>
              <label>成果正文<textarea name="result" required rows={4} maxLength={10000} disabled={busy} /></label>
              <Button type="submit" disabled={busy}>录入成果并待核验</Button>
            </form>}
            {task.result && <pre>{task.result}</pre>}
            {task.status === 'received' && <div className="button-row">
              <Button disabled={busy} onClick={() => change(task, 'accepted')}>核验通过</Button>
              <Button disabled={busy} onClick={() => change(task, 'rejected')}>核验未通过</Button>
            </div>}
            {task.status === 'waiting' && grant && grant !== task.grant_id && <Button disabled={busy} onClick={() => change(task, 'assign')}>分配给所选连接</Button>}
            {['waiting','claimed'].includes(task.status) && <Button variant="danger" disabled={busy} onClick={() => change(task, 'revoke')}>撤回授权</Button>}
          </article>)}
        </>}
      </div>
    </GlassModal>
  </>;
}
