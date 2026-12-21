import React, { useEffect, useState } from 'react';
import { Badge, Button, GlassCard, SegmentedControl, StatusBanner } from './components';
import { defaultFetchSearchAssets } from './AssetSearchBox';
import { isStockCode } from './asset-candidates';
import type { IntelWorkspaceProps } from './workspace-types';

type Company = { name: string; code: string; source: string; storageSource?: string };
type Stage = { id: string; name: string; codes: string[] };
type Chain = { id: string; name: string; stages: Stage[] };
type Snapshot = { date: string; companies: Company[]; chains: Chain[] };
type Props = {
  hash?: string;
  onError: IntelWorkspaceProps['onChainError'];
  assetHref: IntelWorkspaceProps['chainAssetHref'];
};

function validate(data: Snapshot) {
  const codes = new Set(data.companies.map(c => c.code));
  if (!data.date || !data.chains.length || !codes.size || codes.size !== data.companies.length ||
    !data.companies.every(c => typeof c.name === 'string' && typeof c.code === 'string' &&
      [c.source, c.storageSource ?? c.source].every(url => new URL(url).protocol === 'https:')) ||
    !data.chains.every(c => c.id && typeof c.name === 'string' && c.stages.length &&
      c.stages.every(s => s.id && typeof s.name === 'string' && s.codes.length && s.codes.every(code => codes.has(code))))) {
    throw new Error('Invalid chain snapshot');
  }
  return data;
}

function Overview({ code, onError, assetHref }: Props & { code: string }) {
  const [status, setStatus] = useState<'idle' | 'pending' | 'missing' | 'error'>('idle');
  const [controller] = useState(() => new AbortController());
  useEffect(() => () => controller.abort(), [controller]);
  const valid = isStockCode(code) && /^(?:(?:60\d{4}|68[89]\d{3})\.SH|(?:00\d{4}|30[01]\d{3})\.SZ|(?:[48]\d{5}|92\d{4})\.BJ|.+\.(HK|US))$/.test(code);
  async function open() {
    if (!valid || !assetHref) return;
    if (/\.(HK|US)$/.test(code)) {
      setStatus('pending');
      try {
        const result = await defaultFetchSearchAssets(code, { signal: controller.signal });
        if (controller.signal.aborted) return;
        if (!result.items?.some(item => item.asset_type === 'stock' && item.asset === code)) {
          setStatus('missing');
          return;
        }
      } catch {
        if (controller.signal.aborted) return;
        onError?.('industry_chain_asset_search_failed');
        setStatus('error');
        return;
      }
    }
    window.location.hash = assetHref(code);
  }
  return <>
    <Button size="sm" variant="primary" pending={status === 'pending'} disabled={!valid || !assetHref} onClick={open}>
      {status === 'pending' ? '核对代码中…' : '资产概览 F9'}
    </Button>
    <span role="status">{!valid ? '代码无效' : status === 'missing' ? '证券目录未精确匹配，暂无法跳转。' :
      status === 'error' ? '证券目录不可用，请重试。' : ''}</span>
  </>;
}

export function IndustryChain({ hash, onError, assetHref }: Props) {
  const [data, setData] = useState<Snapshot>();
  const [failed, setFailed] = useState(false);
  const [attempt, retry] = useState(0);
  const [query, search] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    const base = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
    fetch(base + '/static/industry-chain.json', { signal: controller.signal })
      .then(response => {
        if (!response.ok) throw new Error(String(response.status));
        return response.json();
      })
      .then(validate)
      .then(snapshot => { if (!controller.signal.aborted) setData(snapshot); })
      .catch(() => {
        if (controller.signal.aborted) return;
        onError?.('industry_chain_snapshot_failed');
        setFailed(true);
      });
    return () => controller.abort();
  }, [attempt, onError]);
  if (failed) return <StatusBanner tone="warning">产业图谱加载失败。
    <Button size="sm" onClick={() => { setFailed(false); retry(attempt + 1); }}>重试</Button>
  </StatusBanner>;
  if (!data) return <div role="status">正在加载产业图谱…</div>;

  const params = new URLSearchParams(hash?.split('?')[1]);
  const positions = data.chains.flatMap(chain => chain.stages.map(stage => ({ chain, stage })));
  const company = data.companies.find(c => c.code === params.get('company'));
  const memberships = positions.filter(p => company && p.stage.codes.includes(company.code));
  const chain = data.chains.find(c => c.id === params.get('chain')) ?? memberships[0]?.chain ?? data.chains[0];
  const stage = chain.stages.find(s => s.id === params.get('stage'));
  const current = memberships.find(p => p.chain === chain && (!stage || p.stage === stage));
  const invalid = (params.has('chain') && params.get('chain') !== chain.id) ||
    (params.has('stage') && !stage) || (params.has('company') && !current);
  const keyword = query.trim().toUpperCase();
  function go(id: string, step?: string, code?: string) {
    const next = new URLSearchParams({ chain: id });
    if (step) next.set('stage', step);
    if (code) next.set('company', code);
    search('');
    window.location.hash = '#/intel/chain?' + next;
  }
  const visible = keyword ? positions : positions.filter(p => p.chain === chain && (!stage || p.stage === stage));
  const groups = visible.map(p => ({ ...p, rows: data.companies.filter(c =>
    p.stage.codes.includes(c.code) && (c.name + c.code).toUpperCase().includes(keyword)) })).filter(p => p.rows.length);

  return <section className="intel-page rwb-chain">
    <header className="intel-page-header">
      <div className="rwb-chain-row"><strong>产业图谱</strong><Badge tone="warning">示例数据</Badge></div>
    </header>
    <div className="rwb-chain-body">
      <div className="rwb-chain-row"><span className="muted">公司官网整理 · {data.date} · {data.chains.length} 条产业链 · {data.companies.length} 家公司 · 仅示意业务归属</span></div>
      <div className="rwb-chain-row">
        <SegmentedControl label="产业链" hideLegend options={data.chains.map(c => ({ value: c.id, label: c.name }))}
          value={chain.id} onChange={id => go(id)} />
        <input className="rwb-select" aria-label="跨链搜索公司" type="search" placeholder="搜索全部公司名称或代码"
          value={query} onChange={e => search(e.target.value)} />
      </div>
      {invalid && <StatusBanner tone="warning">链接中的产业链、环节或公司不在当前覆盖范围内。</StatusBanner>}
      {!keyword && <div className="rwb-chain-row">
        <Button size="sm" pressed={!stage} onClick={() => go(chain.id)}>全部环节</Button>
        {chain.stages.map(s => <Button key={s.id} size="sm" pressed={stage === s}
          onClick={() => go(chain.id, s.id)}>{s.name} · {s.codes.length}</Button>)}
      </div>}
      {keyword && <div className="rwb-chain-row" role="status">{groups.length ? '跨链搜索结果' : '未找到匹配公司'}
        <Button size="sm" onClick={() => search('')}>清除搜索</Button></div>}
      {company && current && !keyword && <GlassCard compact title={company.name} subtitle={company.code}>
        <div className="rwb-chain-row">所属环节
          {memberships.map(p => <Button size="sm" key={p.chain.id + '/' + p.stage.id}
            pressed={p === current} onClick={() => go(p.chain.id, p.stage.id, company.code)}>{p.chain.name} · {p.stage.name}</Button>)}
        </div>
        <div className="rwb-chain-row">
          <Overview key={hash} code={company.code} assetHref={assetHref} onError={onError} />
          <a href={chain.id === 'storage' && company.storageSource || company.source} target="_blank" rel="noreferrer">公司来源 ↗</a>
        </div>
      </GlassCard>}
      <div className="rwb-chain-groups">
        {groups.map(p => <GlassCard compact key={p.chain.id + '/' + p.stage.id}
          title={p.stage.name} subtitle={keyword ? p.chain.name : p.stage === current?.stage ? '同环节公司' : undefined}>
          {p.rows.map(c => <Button className="rwb-chain-company" key={c.code} variant="ghost"
            pressed={!keyword && company === c && current?.stage === p.stage}
            onClick={() => go(p.chain.id, p.stage.id, c.code)}>{c.name}<span className="muted">{c.code}</span></Button>)}
        </GlassCard>)}
      </div>
    </div>
  </section>;
}
