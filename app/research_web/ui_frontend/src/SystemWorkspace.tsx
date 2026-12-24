import { useEffect, useState } from 'react';
import { withBase } from './AccountHistoryWorkspace';
import { Badge, RefreshButton, StateView, StatusBanner } from './components';
import { DataTable, type DataTableRow } from './workspace-utils';
import {
  capacity, impactReasons, impactStates, isDiagnostics, isImpact, isRow, kinds, label, readSystem, reference,
  unknown, validCount, zones, type Diagnostics,
} from './system-diagnostics';

const connection = { online: '在线', offline: '离线' };
const grant = { approved: '已授权', revoked: '已撤销', pending: '待授权' };
const deviceStates = { ...grant, offline: '离线', available: '可用', restricted: '受限', busy: '忙碌', maintenance: '维护中' };
const storageStates = { verified: '身份已核验', low_space: '低于保留量', mismatch: '身份不符', offline: '离线' };
const suggestions = {
  mismatch: '暂停写入并核对卷身份', offline: '检查挂载，避免新建空库',
  low_space: '保留必要空间，先核对原件和引用', verified: '按所在卷核对剩余空间',
};
const observations = {current: '最新', delayed: '延迟', failed: '失败', waiting: '等待', accessible: '可访问', unavailable: '不可用'};

function Table({title, headings, rows}: {title:string; headings:string[]; rows:DataTableRow[]}) {
  return <DataTable ariaLabel={title} caption={title} rows={rows} emptyTitle={`暂无${title}记录`}
    emptyText="当前账号尚无可展示的观测结果" columns={headings.map(key => ({key, label:key,
      align: key === '剩余空间' || key === '数量' ? 'right' : 'left', sortable:false}))} />;
}

export function SystemReport({data}: {data: Diagnostics}) {
  const refs = (values: unknown) => Array.isArray(values) && values.length
    ? values.map(value => reference(value, data.devices.length)).join('、') : '—';
  const environment = label({development:'开发预览', testing:'自动化测试', production:'正式研究', sandbox:'个人实验'}, data.facts.environment);
  const issue = data.health === 'attention' || data.check_first.length > 0;
  const healthy = data.health === 'healthy' && !issue && !data.unknown.length && environment !== unknown
    && data.impact.length > 0 && Object.keys(zones).some(k => isRow(data.storage[k]))
    && data.facts.bridge === 'online' && data.facts['service.web'] === 'ready' && data.facts['service.runtime'] === 'ready';
  return <section aria-label="系统诊断" className="rwb-settings-stack">
    <div className="rwb-sp-row">
      <div className="rwb-sp-row-copy"><strong className="rwb-sp-row-title">环境 · {environment}</strong>
        <span className="rwb-sp-row-desc">设备桥 · {label(connection, data.facts.bridge)}</span></div>
      <Badge tone={issue ? 'warning' : healthy ? 'success' : 'neutral'}>{issue ? '需要关注' : healthy ? '观测正常' : '状态未确认'}</Badge>
    </div>
    {data.check_first.length > 0 && <StatusBanner tone="warning" title="建议优先检查">{refs(data.check_first)}</StatusBanner>}
    {data.unknown.length > 0 && <p className="muted small">尚未确认 · {refs(data.unknown)}</p>}
    <Table title="业务观测" headings={['业务','实际观测','数量','可能关联（原因未确认）']} rows={data.impact.map((r,i) => ({id:String(i),cells:{
      业务:label(kinds,r.kind), 实际观测:label(observations,r.observed), 数量:validCount(r.count) ? r.count : unknown,
      '可能关联（原因未确认）':refs(r.possible_blockers),
    }}))} />
    <Table title="设备状态" headings={['设备','平台','连接','授权','状态','报告目录','剩余空间']} rows={data.devices.map((r,i) => ({id:String(i),cells:{
      设备:`设备 ${i+1}`, 平台:label({darwin:'macOS', windows:'Windows',linux:'Linux'},r.platform), 连接:label(connection,r.connection),
      授权:label(grant,r.grant), 状态:label(deviceStates,r.state), 报告目录:r.connection === 'online' ? label({mounted:'已挂载',unmounted:'未挂载'},r.reports) : unknown,
      剩余空间:capacity(r.free_bytes,r.connection === 'online' ? 'online' : null),
    }}))} />
    <Table title="存储分区" headings={['逻辑区','卷状态','剩余空间','建议']} rows={Object.entries(zones).flatMap(([id,name]) => {
      const r = data.storage[id];
      if (!isRow(r)) return [];
      return [{id,cells:{逻辑区:name, 卷状态:label(storageStates,r.state),
        剩余空间:capacity(r.free_bytes, r.state === 'online' ? null : r.state), 建议:label(suggestions,r.state)}}];
    })} />
    <p className="muted small">多个逻辑区可能共用同一卷，剩余空间不可相加。此页只读。</p>
    <Table title="服务状态" headings={['服务','就绪情况']} rows={Object.entries(data.facts).flatMap(([id,value]) => {
      const name = reference(id,data.devices.length);
      return id.startsWith('service.') && name !== unknown ? [{id,cells:{服务:name,就绪情况:label({ready:'就绪',not_ready:'未就绪'},value)}}] : [];
    })} />
  </section>;
}

export function ImpactReport({tasks, admin}: {tasks:Record<string,unknown>[]; admin:boolean}) {
  if (!tasks.length) return <StateView title="未发现受影响的自动化运行" layout="table" />;
  return <Table title="受影响任务" headings={['任务运行','阶段','状态','责任人','已确认原因','获准操作']} rows={tasks.map((r,i) => {
    const tech = admin && isRow(r.technical) ? r.technical : null;
    const actions = Array.isArray(r.actions) ? r.actions.map(a => label({view_report:'查看报告',retry:'重试研究'},a)).filter(a => a !== unknown) : [];
    const key = typeof r.run_id === 'string' && /^automation-run-[a-f0-9]{32,64}$/.test(r.run_id) ? r.run_id.slice(-10) : `任务 ${i+1}`;
    return {id:String(i),cells:{
      任务运行:tech ? <details className="rwb-ops-details"><summary>{key}</summary>
        <div>报告关联 · {tech.report_link_verified === true ? '已核验' : unknown}</div>
        <div>交付尝试 · {validCount(tech.delivery_attempts) ? tech.delivery_attempts : unknown}</div></details> : key,
      阶段:label({research:'研究',delivery:'交付'},r.stage), 状态:label(impactStates,r.status),
      责任人:typeof r.responsible === 'string' && /^[\p{L}\p{N}_. -]{1,64}$/u.test(r.responsible) ? r.responsible : unknown,
      已确认原因:label(impactReasons,r.reason),
      获准操作:actions.join('、') || '—',
    }};
  })} />;
}

type Props = {userId:string; admin?:boolean};
function Readout({userId, admin, diagnostics=false, deny}: Props & {diagnostics?:boolean; deny:(reason:string)=>void}) {
  const [revision, refresh] = useState(0);
  const [pending, setPending] = useState(true);
  const [result, setResult] = useState<Awaited<ReturnType<typeof readSystem>>>();
  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    let active = true;
    const path = withBase(`/api/server/system/${diagnostics ? 'diagnostics' : 'impact'}`);
    void readSystem(path, userId, controller.signal).then(response => {
      clearTimeout(timer);
      if (!active) return;
      if (response.denied && response.error) deny(response.error);
      else { setResult(response); setPending(false); }
    });
    return () => { active = false; clearTimeout(timer); controller.abort(); };
  }, [userId, diagnostics, revision, deny]);
  return <section className="rwb-settings-stack">
    <div className="rwb-sp-row"><strong className="rwb-sp-row-title">{diagnostics ? '环境、设备与存储' : '业务影响'}</strong>
      <RefreshButton loading={pending} onClick={() => { setPending(true); refresh(n => n+1); }} /></div>
    {!result ? <StateView variant="loading" title="正在读取" layout="table" /> : result.error ?
      <StateView variant="error" title={result.error} layout="table" /> :
      diagnostics && isDiagnostics(result.data) ? <SystemReport data={result.data} /> :
      !diagnostics && isImpact(result.data) ? <ImpactReport tasks={result.data.tasks} admin={!!admin} /> : null}
  </section>;
}

function AccountView(props: Props) {
  const [open,setOpen] = useState(false);
  const [denied, deny] = useState('');
  useEffect(() => {
    const invalidate = () => deny('账号已变更，请重新登录');
    window.addEventListener('rwb-session-invalidated', invalidate);
    return () => window.removeEventListener('rwb-session-invalidated', invalidate);
  }, []);
  if (denied) return <StateView variant="error" title={denied}
    action={<RefreshButton onClick={() => {setOpen(false); deny('');}} />} />;
  return <div className="rwb-settings-stack">
    <Readout {...props} deny={deny} />
    {props.admin && <details className="rwb-ops-details" onToggle={e => setOpen(e.currentTarget.open)}>
      <summary>技术诊断</summary>{open && <Readout {...props} deny={deny} diagnostics />}
    </details>}
  </div>;
}

export function SystemWorkspace(props: Props) {
  return props.userId.trim() ? <AccountView key={`${props.userId}:${!!props.admin}`} {...props} />
    : <StateView title="请先登录" />;
}
