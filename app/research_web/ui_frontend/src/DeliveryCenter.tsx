import { useEffect, useRef, useState } from 'react';
import { Button, Field, SegmentedControl, StateView } from './components';
import './delivery-center.css';

type Source = {kind: 'session'; id: string} | {kind: 'report'; id: string; workflow: string};
type Item = {
  id: string; title: string; updated: number; source: Source; finalized: boolean;
  pending: boolean; missing: string[]; files: {id: string; name: string; verified: boolean}[];
};
type Props = {
  accountId: string;
  openSource: (source: Source) => void | Promise<void>;
  log: (event: string) => void;
};
const endpoint = '/api/research/delivery-center';
const views = [{value: 'tasks', label: '研究任务'}, {value: 'files', label: '单件成果'}];
const filters = [{value:'all', label:'全部'}, {value:'draft', label:'未定稿'},
  {value:'final', label:'定稿'}, {value:'missing', label:'缺件'}];

export function DeliveryCenter(props: Props) {
  return <AccountResults key={props.accountId} {...props} />;
}

function AccountResults({accountId, openSource, log}: Props) {
  const [view, setView] = useState('tasks');
  const [status, setStatus] = useState('all');
  const [query, setQuery] = useState('');
  const [revision, refresh] = useState(0);
  const [items, setItems] = useState<Item[]>();
  const [failed, setFailed] = useState(false);
  const active = useRef<AbortController | null>(null);
  const headers = {'X-RWB-Page-User': accountId};
  const reload = () => refresh(n => n + 1);
  useEffect(() => {
    const controller = new AbortController();
    active.current = controller;
    const invalidate = () => {
      active.current?.abort();
      setItems(undefined);
      if (!document.hidden) reload();
    };
    document.addEventListener('visibilitychange', invalidate);
    window.addEventListener('pageshow', invalidate);
    setFailed(false);
    setItems(undefined);
    const params = new URLSearchParams({q: query, view, status});
    if (!document.hidden) fetch(`${endpoint}?${params}`, {headers, signal: controller.signal, cache:'no-store'})
      .then(async response => {
        if (!response.ok) throw Error();
        const result = await response.json();
        if (!controller.signal.aborted) setItems(result.items);
      }).catch(() => {
        if (!controller.signal.aborted) { setFailed(true); log('delivery_center_search_failed'); }
      });
    return () => {
      active.current?.abort();
      document.removeEventListener('visibilitychange', invalidate);
      window.removeEventListener('pageshow', invalidate);
    };
  }, [query, view, status, revision, accountId]);

  async function open(id: string) {
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    setItems(undefined);
    try {
      const response = await fetch(`${endpoint}/${encodeURIComponent(id)}`, {headers, signal:controller.signal, cache:'no-store'});
      if (!response.ok) throw Error();
      const row: Item = await response.json();
      if (!controller.signal.aborted) await openSource(row.source);
      if (!controller.signal.aborted) reload();
    } catch {
      if (!controller.signal.aborted) { setFailed(true); log('delivery_center_source_unavailable'); }
    }
  }

  return <section className="delivery-center" aria-label="成果交付中心">
    <h2>成果交付中心</h2>
    <form role="search" onSubmit={event => {
      event.preventDefault();
      setQuery(String(new FormData(event.currentTarget).get('q') ?? '').trim());
      reload();
    }}>
      <Field label="查找成果">{attrs => <input {...attrs} name="q" type="search" maxLength={128} placeholder="任务、工作流或文件名" />}</Field>
      <Button type="submit" variant="primary">搜索</Button>
      <Button onClick={reload}>刷新</Button>
    </form>
    <div className="delivery-filters">
      <SegmentedControl hideLegend label="查看方式" options={views} value={view} onChange={next => {
        if (next === view) return;
        active.current?.abort();
        setItems(undefined);
        setView(next);
      }} />
      <SegmentedControl hideLegend label="成果状态" options={filters} value={status} onChange={setStatus} />
    </div>
    {failed ? <StateView variant="error" title="无法核验成果，请刷新或检查访问权限" action={<Button onClick={reload}>重试</Button>} />
      : !items ? <StateView variant="loading" layout="feed" title="读取成果" />
      : !items.length ? <StateView title="没有符合条件的成果">请调整关键词或状态筛选。</StateView>
      : <ul>{items.map(row => <li key={`${row.id}-${view === 'files' ? row.files[0].id : ''}`}>
        <div><strong>{view === 'files' ? row.files[0].name : row.title}</strong>
          <p>{row.source.kind === 'report' ? `报告 · ${row.source.workflow}` : '会话'} · {view === 'files' && `${row.title} · `}{row.id.slice(0, 8)} · {new Date(row.updated * 1000).toLocaleString()}</p>
          <p>{row.pending ? '待核验' : row.finalized ? '已定稿' : '未定稿'}{row.files.map(file => `${view === 'tasks' ? ` · ${file.name}` : ''}${file.verified ? '' : '（未通过核验）'}`)}</p>
          {!!row.missing.length && <p>缺少有效的 {row.missing.join('、').toUpperCase()}，请回到来源检查导出并补件。</p>}
        </div>
        <Button onClick={() => open(row.id)}>{row.source.kind === 'report' ? '查看报告' : '返回会话'}</Button>
      </li>)}</ul>}
  </section>;
}
