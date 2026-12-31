import { Badge, StatusBanner } from '../../components';
import {
  ASSET_TYPE_BADGES,
  fmtAmount,
  type F9DataHubSnapshot,
  type F9ViewModel,
} from '../../asset-f9-model';
import { INDEX_PROFILE_LABELS } from './f9-helpers';

export function F9MaterialsTab({
  dh,
  model,
  errors,
}: {
  dh: F9DataHubSnapshot;
  model: F9ViewModel;
  errors: Record<string, string>;
}) {
  const type = model.assetType;
  if (type === 'fund' || type === 'etf') {
    const fRows = (Array.isArray(dh.fundProfile) ? dh.fundProfile : [])
      .map((r) => ({
        label: String(r?.field || '').trim(),
        value: String(r?.value ?? r?.original_value ?? '').trim(),
      }))
      .filter((r) => r.label && r.value);
    return (
      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>基金完整档案</h3>
        </div>
        {fRows.length ? (
          <div className="rwb-f9-kv-grid is-materials">
            {fRows.map((r) => (
              <div key={r.label} className="rwb-f9-kv-row">
                <span className="rwb-f9-kv-k">{r.label}</span>
                <strong className="rwb-f9-kv-v">{r.value}</strong>
              </div>
            ))}
          </div>
        ) : (
          <div className="rwb-f9-empty">{errors.profile || '暂无基金档案'}</div>
        )}
      </section>
    );
  }

  if (type !== 'stock') {
    const q = dh.quote || {};
    const b =
      type === 'index' && (dh.profile?.directoryDetails || dh.symbol?.endsWith('.HSID'))
        ? dh.profile?.directoryDetails || {}
        : dh.bondInfo || dh.profile || {};
    const klineRows = Array.isArray(dh.klineRows) ? dh.klineRows : [];
    const rows = [
      { label: '标的代码', value: dh.symbol || '--' },
      { label: '资产类别', value: ASSET_TYPE_BADGES[type] || type },
      q.name ? { label: '标的简称', value: String(q.name) } : null,
      q.market ? { label: '所属市场', value: String(q.market) } : null,
      q.currency ? { label: '计价币种', value: String(q.currency) } : null,
      q.publisher ? { label: '发布机构', value: String(q.publisher) } : null,
      type === 'index'
        ? model.profileRows.find((row) => row.label === '行情来源') ?? null
        : dh.klineMeta?.provider
          ? { label: '行情来源', value: String(dh.klineMeta.provider) }
          : null,
      klineRows.length
        ? {
            label: '历史覆盖',
            value: `${klineRows[0].date} ~ ${klineRows[klineRows.length - 1].date}（${klineRows.length} 条）`,
          }
        : null,
      ...Object.entries(b)
        .filter(
          ([k, val]) =>
            val != null &&
            String(val).trim() &&
            k !== 'SECURITY_NAME_ABBR' &&
            !(type === 'index' && ['discontinued', 'end_date', 'status'].includes(k)) &&
            !(type === 'index' && k === 'PUBLISHER' && q.publisher === val),
        )
        .slice(0, 12)
        .map(([k, val]) => ({
          label:
            k === 'official_code'
              ? '官方代码'
              : k === 'TRADE_MARKET'
                ? '所属市场'
                : type === 'index'
                  ? INDEX_PROFILE_LABELS[k] ?? k
                  : k,
          value:
            type === 'index' && ['LIST_DATE', 'EXPIRE_DATE', 'INDEX_BASEPER'].includes(k)
              ? String(val).replace(/^(\d{4})(\d{2})(\d{2})$/, '$1-$2-$3')
              : String(val),
        })),
    ].filter((item): item is { label: string; value: string } => Boolean(item));
    return (
      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>品种基础档案</h3>
        </div>
        {type === 'index' && errors.kline && <p>{errors.kline}</p>}
        {dh.indexMembers && type === 'index' && (
          <details>
            <summary>
              {model.retired ? '历史成分' : '当前成分'} ·{' '}
              {dh.indexMembers.length
                ? `${errors.indexMembers ? '部分结果 · ' : ''}${dh.indexMembers.length} 项 · 国金未提供权重`
                : errors.indexMembers || '当前来源未提供可核验的成分'}
            </summary>
            {dh.indexMembers.length === 0 ? (
              <p>当前无法核实成分数量和权重。</p>
            ) : (
              errors.indexMembers && <p>{errors.indexMembers}</p>
            )}
            {dh.indexMembers.map((member) => (
              <div className="rwb-f9-kv-row" key={member.source_asset}>
                {member.asset ? (
                  <a href={`#/assets?view=overview&asset=${encodeURIComponent(member.asset)}&asset_type=stock`}>
                    {member.asset}
                  </a>
                ) : (
                  <span>{member.source_asset}</span>
                )}
                <strong>{member.effective_from} 纳入</strong>
              </div>
            ))}
          </details>
        )}
        {rows.length ? (
          <div className="rwb-f9-kv-grid is-materials">
            {rows.map((r) => (
              <div key={r.label} className="rwb-f9-kv-row">
                <span className="rwb-f9-kv-k">{r.label}</span>
                <strong className="rwb-f9-kv-v">{r.value}</strong>
              </div>
            ))}
          </div>
        ) : (
          <div className="rwb-f9-empty">{errors.profile || errors.kline || '暂无品种档案'}</div>
        )}
      </section>
    );
  }

  const p = dh.profile || {};
  const rows = [
    p.ORG_NAME ? { label: '公司全称', value: String(p.ORG_NAME) } : null,
    p.SECUCODE || dh.symbol ? { label: '证券代码', value: String(p.SECUCODE || dh.symbol) } : null,
    p.TRADE_MARKET ? { label: '上市板块', value: String(p.TRADE_MARKET) } : null,
    model.profileRows.find((row) => row.label === '行情来源'),
    p.EM2016 ? { label: '东财行业', value: String(p.EM2016) } : null,
    p.INDUSTRYCSRC1 ? { label: '证监会行业', value: String(p.INDUSTRYCSRC1) } : null,
    p.CHAIRMAN ? { label: '董事长', value: String(p.CHAIRMAN) } : null,
    p.PRESIDENT ? { label: '总经理', value: String(p.PRESIDENT) } : null,
    p.SECRETARY ? { label: '董事会秘书', value: String(p.SECRETARY) } : null,
    p.EMP_NUM != null ? { label: '员工人数', value: `${Number(p.EMP_NUM).toLocaleString('zh-CN')}人` } : null,
    p.REG_CAPITAL != null ? { label: '注册资本', value: fmtAmount(Number(p.REG_CAPITAL) * 1e4) } : null,
    p.ORG_WEB ? { label: '公司官网', value: String(p.ORG_WEB) } : null,
    p.ADDRESS ? { label: '办公地址', value: String(p.ADDRESS) } : null,
  ].filter((item): item is { label: string; value: string } => Boolean(item));
  const rawOps = Array.isArray(dh.operations) ? dh.operations : [];

  return (
    <>
      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>公司完整档案</h3>
        </div>
        {rows.length > 0 && /\.(HK|US)$/.test(model.symbol) && errors.profile ? (
          <StatusBanner tone="warning">{errors.profile}</StatusBanner>
        ) : null}
        {rows.length ? (
          <div className="rwb-f9-kv-grid is-materials">
            {rows.map((r) => (
              <div key={r.label} className="rwb-f9-kv-row">
                <span className="rwb-f9-kv-k">{r.label}</span>
                <strong className="rwb-f9-kv-v">{r.value}</strong>
              </div>
            ))}
          </div>
        ) : (
          <div className="rwb-f9-empty">{errors.profile || '暂无公司档案'}</div>
        )}
      </section>

      {p.ORG_PROFILE ? (
        <section className="rwb-f9-sub">
          <div className="rwb-f9-sec-head">
            <h3>主营与公司介绍</h3>
          </div>
          <p className="rwb-f9-intro">{String(p.ORG_PROFILE)}</p>
        </section>
      ) : null}

      {rawOps.length ? (
        <section className="rwb-f9-sub">
          <div className="rwb-f9-sec-head">
            <h3>
              经营要点与核心竞争力{' '}
              <span className="rwb-f9-sec-meta">东财 F10 · 共 {rawOps.length} 项</span>
            </h3>
          </div>
          <div className="rwb-f9-ops-list">
            {rawOps.map((op, idx) => {
              const cat = String(op?.KEY_CLASSIF || '经营要点').trim();
              const kw = String(op?.KEYWORD || '').trim();
              const isPoint = String(op?.IS_POINT || '0') === '1';
              const content = String(op?.MAINPOINT_CONTENT || '').trim();
              return (
                <article key={`${cat}-${idx}`} className={`rwb-f9-ops-card${isPoint ? ' is-key' : ''}`}>
                  <header className="rwb-f9-ops-head">
                    <span className="rwb-f9-ops-cat">{cat}</span>
                    {kw && kw !== cat ? <strong className="rwb-f9-ops-kw">{kw}</strong> : null}
                    {isPoint ? <Badge tone="info">核心亮点</Badge> : null}
                  </header>
                  <p className="rwb-f9-ops-body">{content}</p>
                </article>
              );
            })}
          </div>
        </section>
      ) : null}
    </>
  );
}
