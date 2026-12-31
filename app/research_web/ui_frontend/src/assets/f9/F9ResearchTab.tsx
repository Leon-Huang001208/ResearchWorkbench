import { Button, StatusBanner } from '../../components';
import {
  fmtAmount,
  fmtDate,
  safeExternalHref,
  toNum,
  type F9DataHubSnapshot,
} from '../../asset-f9-model';
import { F9ArticleList, F9Table, type F9ArticleItem } from './F9Primitives';

export function F9ResearchTab({
  dh,
  errors,
  onLoadMore,
}: {
  dh: F9DataHubSnapshot;
  errors: Record<string, string>;
  onLoadMore?: (topic: string) => Promise<unknown> | void;
}) {
  const exp = dh.consensusExpect && typeof dh.consensusExpect === 'object' ? dh.consensusExpect : null;
  const quiet = Boolean(dh.consensusQuietHours);
  const klineLast = Array.isArray(dh.klineRows) && dh.klineRows.length ? dh.klineRows[dh.klineRows.length - 1] : null;
  const livePx = toNum(dh.quote?.close ?? dh.quote?.price ?? klineLast?.close ?? exp?.price);
  const ratingCodeMap: Record<number, string> = { 1: '买入', 2: '增持', 3: '中性', 4: '减持', 5: '卖出' };

  const epsMap = exp?.eps_consensus && typeof exp.eps_consensus === 'object' ? exp.eps_consensus : {};
  const profMap = exp?.profit_consensus && typeof exp.profit_consensus === 'object' ? exp.profit_consensus : {};
  const years = [...new Set([...Object.keys(epsMap), ...Object.keys(profMap)])]
    .filter((y) => /^\d{4}$/.test(y))
    .sort()
    .slice(-4);
  const curYear = new Date().getFullYear();
  const targetPx = toNum(exp?.target_price);
  const upside = toNum(exp?.target_upside_pct);
  const rCode = toNum(exp?.rating_code);
  const rScore = toNum(exp?.rating_score);
  const fmtConsProfit = (val: unknown) => {
    const n = toNum(val);
    if (n === null) return '--';
    return Math.abs(n) < 1e5 ? `${Math.abs(n) >= 100 ? n.toFixed(1) : n.toFixed(2)}亿` : fmtAmount(n);
  };
  const consKpis = exp
    ? [
        { k: '一致目标价', v: targetPx !== null ? targetPx.toFixed(2) : '--', tone: 'flat' as const },
        {
          k: '目标空间',
          v: upside !== null ? `${upside > 0 ? '+' : ''}${upside.toFixed(2)}%` : '--',
          tone:
            upside !== null
              ? upside > 0
                ? ('up' as const)
                : upside < 0
                  ? ('down' as const)
                  : ('flat' as const)
              : ('flat' as const),
        },
        {
          k: '综合评级',
          v: (rCode !== null && ratingCodeMap[rCode]) || (rScore !== null ? `${rScore.toFixed(2)}分` : '--'),
          tone: 'flat' as const,
        },
        { k: '统计日期', v: String(exp.calc_date || '--').slice(0, 10), tone: 'flat' as const },
      ]
    : [];
  const forecastRows = years.map((y) => {
    const eps = toNum(epsMap[y]);
    const pe = livePx !== null && eps !== null && eps > 0 ? `${(livePx / eps).toFixed(2)}x` : '--';
    return {
      year: Number(y) >= curYear ? `${y}E` : y,
      eps: eps !== null ? eps.toFixed(2) : '--',
      profit: fmtConsProfit(profMap[y]),
      pe,
    };
  });

  const ratingRows = (Array.isArray(dh.consensusRating) ? dh.consensusRating : []).slice(0, 12).map((r) => ({
    date: fmtDate(r?.published_at),
    org: String(r?.org || '--'),
    rating: String(r?.rating || '--'),
    target: toNum(r?.target_price) !== null ? Number(r.target_price).toFixed(2) : '--',
    title: String(r?.title || '--'),
  }));

  const reportItems: F9ArticleItem[] = (Array.isArray(dh.research) ? dh.research : []).map((r) => ({
    title: String(r?.title || '机构研报'),
    meta: [
      r?.org_name || r?.institution || r?.publisher || r?.org,
      r?.rating,
      fmtDate(r?.published_at || r?.publish_date || r?.document_date),
    ]
      .filter((x) => x && x !== '--')
      .join(' · '),
    summary: String(r?.summary || r?.abstract || ''),
    href: safeExternalHref(r?.url || r?.href || r?.pdf_url),
  }));
  const daysLoaded = dh.researchDaysLoaded || 60;
  const loadingMore = Boolean(dh.researchLoadingMore);
  const canLoadMore = daysLoaded < 360;

  const investorItems: F9ArticleItem[] = (Array.isArray(dh.consensusInvestor) ? dh.consensusInvestor : [])
    .slice(0, 8)
    .map((r) => ({
      title: String(r?.title || '机构调研纪要'),
      meta: [r?.org || r?.authors, fmtDate(r?.published_at)].filter((x) => x && x !== '--').join(' · '),
      summary: String(r?.summary || ''),
      href: safeExternalHref(r?.url),
    }));
  const interItems: F9ArticleItem[] = (Array.isArray(dh.consensusInteraction) ? dh.consensusInteraction : [])
    .slice(0, 8)
    .map((r) => ({
      title: String(r?.title || '投资者互动问答'),
      meta: [r?.org, fmtDate(r?.published_at)].filter((x) => x && x !== '--').join(' · '),
      summary: String(r?.summary || ''),
      href: safeExternalHref(r?.url),
    }));

  return (
    <>
      {exp ? (
        <section className="rwb-f9-sub">
          <div className="rwb-f9-sec-head">
            <h3>
              卖方一致预期与盈利预测 <span className="rwb-f9-sec-meta">知丘一致预期</span>
            </h3>
          </div>
          <div className="rwb-f9-cons-kpis">
            {consKpis.map((item) => (
              <div key={item.k} className="rwb-f9-cons-kpi">
                <span className="rwb-f9-kv-k">{item.k}</span>
                <strong className={`rwb-f9-kv-v${item.tone !== 'flat' ? ` tone-${item.tone}` : ''}`}>
                  {item.v}
                </strong>
              </div>
            ))}
          </div>
          {forecastRows.length ? (
            <F9Table
              ariaLabel="分年度盈利预测"
              columns={[
                { key: 'year', label: '预测年度' },
                { key: 'eps', label: '一致预测 EPS（元）', align: 'right' },
                { key: 'profit', label: '一致预测归母净利', align: 'right' },
                { key: 'pe', label: '隐含预测 PE', align: 'right' },
              ]}
              rows={forecastRows}
              emptyText="暂无分年度盈利预测"
            />
          ) : null}
        </section>
      ) : quiet ? (
        <section className="rwb-f9-sub">
          <div className="rwb-f9-sec-head">
            <h3>
              卖方一致预期与机构调研 <span className="rwb-f9-sec-meta">知丘数据源</span>
            </h3>
          </div>
          <StatusBanner tone="info">
            知丘数据源当前处于夜间静默时段（quiet_hours），白天交易与研究时段将自动同步一致预期、券商评级、机构调研纪要与互动易问答；下方机构研报已自动切换兜底源展示。
          </StatusBanner>
        </section>
      ) : null}

      {ratingRows.length ? (
        <section className="rwb-f9-sub">
          <div className="rwb-f9-sec-head">
            <h3>
              券商评级与目标价 <span className="rwb-f9-sec-meta">近 {ratingRows.length} 条</span>
            </h3>
          </div>
          <F9Table
            ariaLabel="券商评级与目标价"
            columns={[
              { key: 'date', label: '日期' },
              { key: 'org', label: '机构' },
              { key: 'rating', label: '评级' },
              { key: 'target', label: '目标价', align: 'right' },
              { key: 'title', label: '报告标题' },
            ]}
            rows={ratingRows}
            emptyText="暂无评级变动记录"
          />
        </section>
      ) : null}

      <section className="rwb-f9-sub">
        <div className="rwb-f9-sec-head">
          <h3>
            机构研报汇总{' '}
            <span className="rwb-f9-sec-meta">
              近 {daysLoaded} 日 · 共 {reportItems.length} 篇
            </span>
          </h3>
          {canLoadMore ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="rwb-f9-more-btn"
              data-f9-more="research"
              pending={loadingMore}
              onClick={() => void onLoadMore?.('research')}
            >
              {loadingMore ? '正在加载更早研报…' : '加载更早 30 日研报'}
            </Button>
          ) : null}
        </div>
        <F9ArticleList
          items={reportItems}
          emptyText={errors.research || `近 ${daysLoaded} 日暂无机构研报记录`}
        />
        <div className="rwb-f9-list-foot">
          {canLoadMore ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="rwb-f9-more-btn"
              data-f9-more="research"
              pending={loadingMore}
              onClick={() => void onLoadMore?.('research')}
            >
              {loadingMore
                ? '正在加载更早研报…'
                : `已查近 ${daysLoaded} 日共 ${reportItems.length} 篇 · 加载更早 30 日研报`}
            </Button>
          ) : (
            `已查近 ${daysLoaded} 日全部 ${reportItems.length} 篇研报`
          )}
        </div>
      </section>

      {investorItems.length || interItems.length ? (
        <div className="rwb-f9-cons-split">
          <section className="rwb-f9-sub">
            <div className="rwb-f9-sec-head">
              <h3>
                机构调研纪要 <span className="rwb-f9-sec-meta">{investorItems.length} 条</span>
              </h3>
            </div>
            <F9ArticleList items={investorItems} emptyText="暂无机构调研纪要" />
          </section>
          <section className="rwb-f9-sub">
            <div className="rwb-f9-sec-head">
              <h3>
                互动易问答 <span className="rwb-f9-sec-meta">{interItems.length} 条</span>
              </h3>
            </div>
            <F9ArticleList items={interItems} emptyText="暂无互动易问答" />
          </section>
        </div>
      ) : null}
    </>
  );
}
