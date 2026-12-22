import { useEffect, useRef, useState } from 'react';
import { Badge, Button, RefreshButton } from './components';
import { EventRequestError, loadEvents, pageSize, retryEvent, subscribers } from './automation-events';
import type { EventPage, EventRow, Subscriber } from './automation-events';

const kinds = { announcement: '公告', data_update: '数据更新', research_update: '研究更新' };
const phases = { pending: '待领取', running: '处理中', failed: '失败', succeeded: '已完成' };
const tones = { pending: 'neutral', running: 'info', failed: 'danger', succeeded: 'success' } as const;

export function AutomationEvents() {
  const [open, setOpen] = useState(false);
  return (
    <details className="rwb-plans-section" onToggle={event => setOpen(event.currentTarget.open)}>
      <summary>业务事件</summary>
      {open && <EventList />}
    </details>
  );
}

function EventList() {
  const [page, setPage] = useState<EventPage>({ items: [], total: 0 });
  const [offset, setOffset] = useState(0);
  const [notice, setNotice] = useState('正在读取事件…');
  const [busy, setBusy] = useState('load');
  const active = useRef<AbortController | null>(null);

  async function load(start: number) {
    active.current?.abort();
    const request = new AbortController();
    active.current = request;
    setBusy('load');
    setNotice('正在读取事件…');
    try {
      const result = await loadEvents(start, request.signal);
      if (request.signal.aborted) return;
      setPage(result);
      setOffset(start);
      setNotice(result.total ? `共 ${result.total} 条事件` : '暂无业务事件。');
    } catch (error) {
      if (request.signal.aborted) return;
      setPage({ items: [], total: 0 });
      setOffset(0);
      setNotice(error instanceof EventRequestError ? error.message : '事件读取失败，请刷新。');
    } finally {
      if (!request.signal.aborted) setBusy('');
    }
  }

  useEffect(() => {
    void load(0);
    return () => active.current?.abort();
  }, []);

  async function retry(row: EventRow, name: Subscriber) {
    setBusy(`${row.id}/${name}`);
    setNotice('正在提交重试…');
    try {
      const next = await retryEvent(row, name);
      setPage(current => ({ ...current, items: current.items.map(item => item.id === row.id ? next : item) }));
      setNotice(`${subscribers[name]}已重新排队，等待领取。`);
    } catch (error) {
      setNotice(error instanceof EventRequestError ? error.message : '重试结果不明确，请刷新后核对。');
    } finally {
      setBusy('');
    }
  }

  return (
    <div className="rwb-plans-list">
      <div className="rwb-plan-row-head">
        <span className="rwb-muted-sm" role="status">{notice}</span>
        <RefreshButton iconOnly loading={busy === 'load'} disabled={!!busy} onClick={() => void load(0)} />
      </div>
      {page.items.map(row => (
        <article key={row.id} className="rwb-plan-row" style={{ overflowWrap: 'anywhere' }}>
          <div className="rwb-plan-row-head">
            <strong>{kinds[row.kind]} · {row.object_id}</strong>
            <span className="rwb-muted-sm">{row.source} · {row.revision} · {new Date(row.created_at * 1000).toLocaleString()}</span>
          </div>
          {row.rules.length > 0 && <div className="rwb-muted-sm">触发路径 · {row.rules.join(' → ')}</div>}
          {row.blocked ? <span role="note">{row.blocked === 'rule_cycle' ? '规则重复触发' : '超过触发层数上限'}，已拦截。</span> : (
            <div className="rwb-plan-title-group">
              {(Object.keys(subscribers) as Subscriber[]).map(name => {
                const item = row.subscriptions[name];
                if (!item) return null;
                const label = `重试${row.object_id} ${row.revision} 的${subscribers[name]}`;
                return (
                  <span key={name} className="rwb-plan-title-group">
                    <Badge size="sm" tone={tones[item.status]}>{subscribers[name]} · {phases[item.status]}{item.attempt > 0 && ` · 已领取 ${item.attempt} 次`}</Badge>
                    {item.status === 'failed' && (
                      <Button size="sm" aria-label={label} data-tooltip={label} disabled={!!busy}
                        pending={busy === `${row.id}/${name}`} onClick={() => void retry(row, name)}>重试</Button>
                    )}
                  </span>
                );
              })}
            </div>
          )}
        </article>
      ))}
      {page.total > pageSize && (
        <div className="rwb-action-row">
          <Button size="sm" disabled={!!busy || !offset} onClick={() => void load(offset - pageSize)}>上一页</Button>
          <span className="rwb-muted-sm">{offset / pageSize + 1} / {Math.ceil(page.total / pageSize)}</span>
          <Button size="sm" disabled={!!busy || offset + pageSize >= page.total} onClick={() => void load(offset + pageSize)}>下一页</Button>
        </div>
      )}
    </div>
  );
}
