import { useEffect, useRef, useState } from 'react';
import { Badge, Button } from './components';
import { simulateReportSchedules, SimulationError, simulationLabel } from './report-schedule-simulation';
import type { SimulationRow } from './report-schedule-simulation';

function instant(value?: string | null) {
  return value ? <time dateTime={value}>{value.replace('T', ' ').replace('+00:00', '')}</time> : '—';
}

export function ReportScheduleSimulation() {
  const active = useRef<AbortController | null>(null);
  const [rows, setRows] = useState<SimulationRow[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('仅核对下次触发时间，不生成报告或更改日程。');
  useEffect(() => () => active.current?.abort(), []);

  async function simulate() {
    active.current?.abort();
    const request = new AbortController();
    active.current = request;
    setBusy(true);
    setRows([]);
    setNotice('正在核对日程…');
    try {
      const items = await simulateReportSchedules(AbortSignal.any([request.signal, AbortSignal.timeout(30000)]));
      if (request.signal.aborted) return;
      setRows(items);
      setNotice(items.length ? `共 ${items.length} 项，时间均为 UTC。迁移时将重新核对。` : '暂无可模拟的旧报告日程。');
    } catch (error) {
      if (!request.signal.aborted) setNotice(error instanceof SimulationError ? error.message : '未能读取模拟结果，请重试。');
    } finally {
      if (!request.signal.aborted) setBusy(false);
    }
  }

  return (
    <div className="rwb-plans-list">
      <div className="rwb-plan-row-head">
        <span className="rwb-muted-sm" role="status">{notice}</span>
        <Button size="sm" pending={busy} onClick={() => void simulate()}>模拟</Button>
      </div>
      {rows.map(row => (
        <article className="rwb-plan-row" key={row.workflow_id} style={{ overflowWrap: 'anywhere' }}>
          <div className="rwb-plan-row-head">
            <strong>{row.name || row.workflow_id}</strong>
            <Badge tone={row.eligible ? 'success' : 'neutral'}>{simulationLabel(row)}</Badge>
          </div>
          <div className="rwb-muted-sm">已保存 {instant(row.saved_next_run_at)} · 旧日程 {instant(row.legacy_next_run_at)} · 新计划 {instant(row.automation_next_run_at)}</div>
        </article>
      ))}
    </div>
  );
}
