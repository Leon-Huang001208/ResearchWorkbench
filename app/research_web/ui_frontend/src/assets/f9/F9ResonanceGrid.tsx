import { Badge, Button } from '../../components';
import type { F9ResonanceSummary, F9TabId } from '../../asset-f9-model';

export function F9ResonanceGrid({
  res,
  onJumpTab,
}: {
  res: F9ResonanceSummary;
  onJumpTab: (tab: F9TabId) => void;
}) {
  const scored = res.dims.filter((d) => d.score !== null);
  const missing = res.dims.filter((d) => d.score === null);
  const sortedByScore = [...scored].sort((a, b) => (b.score ?? 0) - (a.score ?? 0));
  const strongest = sortedByScore[0] || null;
  const weakest = sortedByScore.length > 1 ? sortedByScore[sortedByScore.length - 1] : null;
  const strongCount = scored.filter((d) => (d.score ?? 0) >= 70).length;
  const jumpTab: { tab: F9TabId; label: string } = missing.some((d) => d.id === 'fundamental')
    ? { tab: 'financials', label: '补齐财务数据 →' }
    : res.pitAsOfDate
      ? { tab: 'pit', label: '查看 PIT 实证 →' }
      : { tab: 'overview', label: '查看 F9 资料 →' };

  const eraSlot = res.wikiEraSlot;
  const eraText = eraSlot
    ? eraSlot.summary
      ? String(eraSlot.summary)
      : `${eraSlot.era_id ? `Era ${eraSlot.era_id} · ` : ''}右脑 research-wiki 逻辑插槽（待挂载）`
    : '';
  const overviewTag = res.pitAsOfDate
    ? `${res.scoredCount}/${res.totalCount} 维 · PIT ${res.pitAsOfDate}`
    : `${res.scoredCount}/${res.totalCount} 维已量化`;

  return (
    <div className="rwb-f9-res-grid">
      {res.dims.map((dim) => {
        const sourceLabel =
          dim.source === 'pit' ? 'PIT仓' : dim.source === 'live+pit' ? '实时+PIT' : dim.tag;
        return (
          <div
            key={dim.id}
            className={`rwb-f9-res-card${dim.score === null ? ' is-pending' : ''}`}
            data-f9-res-dim={dim.id}
            data-f9-res-source={dim.source}
          >
            <div className="rwb-f9-res-head">
              <span className="rwb-f9-res-idx">{dim.index}</span>
              <strong>{dim.title}</strong>
              <Badge tone="neutral" className="rwb-f9-res-tag">
                {sourceLabel}
              </Badge>
            </div>
            <div className="rwb-f9-res-score-row">
              <span className={`rwb-f9-res-score tone-${dim.tone}`}>
                {dim.score === null ? '--' : String(dim.score)}
              </span>
              <span className={`rwb-f9-res-status tone-${dim.tone}`}>{dim.status}</span>
            </div>
            <div className={`rwb-f9-res-bar${dim.score === null ? ' is-pending' : ''}`}>
              <i
                className={dim.score === null ? undefined : `tone-${dim.tone}`}
                style={dim.score === null ? undefined : { width: `${dim.score}%` }}
              />
            </div>
            <p className="rwb-f9-res-factors" data-tooltip={dim.evidence}>
              {dim.evidence}
            </p>
          </div>
        );
      })}

      <div className="rwb-f9-res-card rwb-f9-res-overview-card" data-f9-res-overview="1">
        <div className="rwb-f9-res-head">
          <span className="rwb-f9-res-idx">Σ</span>
          <strong>共振结构总览</strong>
          <span className="rwb-f9-res-tag">{overviewTag}</span>
        </div>
        <div className="rwb-f9-res-overview-body">
          <div className="rwb-f9-res-spectrum" role="img" aria-label="七维共振分值谱图">
            {res.dims.map((d) => {
              const h = d.score === null ? 10 : Math.max(14, Math.min(100, d.score));
              const tip = `${d.index} ${d.title}：${d.score === null ? '待取得' : `${d.score} 分（${d.status}）`}`;
              return (
                <div key={d.id} className="rwb-f9-res-spec-col" data-tooltip={tip}>
                  <span className="rwb-f9-res-spec-val">{d.score === null ? '—' : d.score}</span>
                  <div className="rwb-f9-res-spec-track">
                    <i
                      className={`tone-${d.tone}${d.score === null ? ' is-pending' : ''}`}
                      style={{ height: `${h}%` }}
                    />
                  </div>
                  <span className="rwb-f9-res-spec-idx">{d.index}</span>
                </div>
              );
            })}
          </div>
          <div className="rwb-f9-res-insights">
            <div className="rwb-f9-res-insight-row">
              <span>强共振维</span>
              <strong>
                {strongCount} / {scored.length || res.totalCount} 项
              </strong>
            </div>
            {strongest ? (
              <div className="rwb-f9-res-insight-row">
                <span>最强催化</span>
                <strong className={`tone-${strongest.tone}`}>
                  {strongest.title} · {strongest.score}
                </strong>
              </div>
            ) : null}
            {weakest ? (
              <div className="rwb-f9-res-insight-row">
                <span>相对偏弱</span>
                <strong className={`tone-${weakest.tone}`}>
                  {weakest.title} · {weakest.score}
                </strong>
              </div>
            ) : null}
            {missing.length ? (
              <div className="rwb-f9-res-insight-row">
                <span>待补维度</span>
                <strong>{missing.map((d) => d.title).join('、')}</strong>
              </div>
            ) : null}
            {eraText ? (
              <div className="rwb-f9-res-insight-row" data-f9-wiki-era-slot="1">
                <span>右脑逻辑</span>
                <strong data-tooltip={eraSlot?.note || eraText}>{eraText}</strong>
              </div>
            ) : null}
            <div className="rwb-f9-res-overview-foot">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="rwb-f9-link"
                data-f9-res-jump-tab={jumpTab.tab}
                onClick={() => onJumpTab(jumpTab.tab)}
              >
                {jumpTab.label}
              </Button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
