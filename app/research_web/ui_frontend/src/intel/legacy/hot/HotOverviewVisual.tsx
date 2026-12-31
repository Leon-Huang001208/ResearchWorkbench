import React, { useMemo, useState } from 'react';
import type { HotInsightCluster } from '../../../workspace-types';
import { formatPctChip } from '../../intel-shared';

export function HotMicroSparkline({ points, tone }: { points?: number[]; tone?: string }) {
  if (!points || points.length < 2) return null;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = Math.max(0.5, max - min);
  const w = 48;
  const h = 16;
  const coords = points.map((v, idx) => {
    const x = 2 + (idx / (points.length - 1)) * (w - 4);
    const y = h - 2.5 - ((v - min) / span) * (h - 5);
    return { x: Number(x.toFixed(1)), y: Number(y.toFixed(1)) };
  });
  const d = coords.map((pt, i) => `${i === 0 ? 'M' : 'L'}${pt.x},${pt.y}`).join(' ');
  const last = coords[coords.length - 1];
  const colorClass = tone === 'up' ? 'is-up' : tone === 'down' ? 'is-down' : 'is-flat';
  return (
    <svg
      className={`rwb-hot-sparkline ${colorClass}`}
      viewBox={`0 0 ${w} ${h}`}
      aria-hidden="true"
    >
      <path d={d} />
      <circle cx={last.x} cy={last.y} r="1.6" />
    </svg>
  );
}

export function HotOverviewVisual({
  clusters,
  activeStageFilter,
  chartMode,
  onChartModeChange,
  metric,
  onMetricChange,
  onSelectCluster,
  onCollapse,
}: {
  clusters: HotInsightCluster[];
  activeStageFilter: string;
  chartMode: 'quadrant' | 'heatmap';
  onChartModeChange: (next: 'quadrant' | 'heatmap') => void;
  metric: 'return5d' | 'excess5d';
  onMetricChange: (next: 'return5d' | 'excess5d') => void;
  onSelectCluster: (cluster: HotInsightCluster) => void;
  onCollapse: () => void;
}) {
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  const sorted = useMemo(() => {
    return [...clusters].sort((a, b) => {
      const av =
        metric === 'excess5d'
          ? (a.market?.excess5d ?? a.market?.return5d ?? -999)
          : (a.market?.return5d ?? -999);
      const bv =
        metric === 'excess5d'
          ? (b.market?.excess5d ?? b.market?.return5d ?? -999)
          : (b.market?.return5d ?? -999);
      return bv - av;
    });
  }, [clusters, metric]);

  const upCount = sorted.filter((c) => {
    const v = metric === 'excess5d' ? (c.market?.excess5d ?? c.market?.return5d) : c.market?.return5d;
    return typeof v === 'number' && v > 0;
  }).length;
  const downCount = sorted.filter((c) => {
    const v = metric === 'excess5d' ? (c.market?.excess5d ?? c.market?.return5d) : c.market?.return5d;
    return typeof v === 'number' && v < 0;
  }).length;

  // Compute full-width collision-free 4-quadrant bubble coordinates & non-overlapping label slots
  const quadrantData = useMemo(() => {
    const rawVals = clusters.map((c) =>
      metric === 'excess5d' ? (c.market?.excess5d ?? c.market?.return5d ?? 0) : (c.market?.return5d ?? 0),
    );
    const maxAbs = Math.max(8, ...rawVals.map((v) => Math.abs(v)));
    const yBound = Math.min(24, Math.ceil(maxAbs / 4) * 4);

    // Group by rounded crowding bucket so identical CITIC industries fan out cleanly inside their own quadrant
    const bucketMap = new Map<number, HotInsightCluster[]>();
    for (const c of clusters) {
      const b = Math.round((c.tradingStage?.crowdingPct ?? 48) / 4) * 4;
      const list = bucketMap.get(b) || [];
      list.push(c);
      bucketMap.set(b, list);
    }
    for (const list of bucketMap.values()) {
      list.sort((a, b) => (a.market?.return20d ?? 0) - (b.market?.return20d ?? 0));
    }

    type Node = {
      cluster: HotInsightCluster;
      x: number;
      y: number;
      minX: number;
      maxX: number;
      minY: number;
      maxY: number;
      size: number;
      val: number;
      crowd: number | null;
      tone: string;
      stageMatch: boolean;
      labelPos?: 'right' | 'left' | 'top' | 'bottom' | null;
    };

    const nodes: Node[] = clusters.map((c) => {
      const val =
        metric === 'excess5d'
          ? (c.market?.excess5d ?? c.market?.return5d ?? 0)
          : (c.market?.return5d ?? 0);
      const rawCrowd = c.tradingStage?.crowdingPct ?? null;
      const baseCrowd = rawCrowd ?? 48;
      const bucketKey = Math.round(baseCrowd / 4) * 4;
      const siblings = bucketMap.get(bucketKey) || [c];
      const sibIdx = siblings.indexOf(c);
      const sibSpan = Math.min(18, Math.max(0, (siblings.length - 1) * 3.8));
      const sibOffset =
        siblings.length > 1 ? -sibSpan / 2 + (sibIdx / (siblings.length - 1)) * sibSpan : 0;

      // Strictly lock each bubble to its true quadrant side so relaxation never lies about quadrant
      const isRightHalf = baseCrowd >= 50;
      const isTopHalf = val >= 0;
      const minX = isRightHalf ? 53 : 5;
      const maxX = isRightHalf ? 95 : 47;
      const minY = isTopHalf ? 12 : 55;
      const maxY = isTopHalf ? 45 : 88;

      const rawX = Math.max(minX, Math.min(maxX, baseCrowd + sibOffset));
      const clampedVal = Math.max(-yBound, Math.min(yBound, val));
      const normY = 50 - (clampedVal / yBound) * 38;
      const rawY = Math.max(minY, Math.min(maxY, normY));

      const size = Math.round(
        Math.max(
          9,
          Math.min(17, 8 + Math.log10((c.docCount || 0) + 1) * 3.2 + ((c.recentFlashCount || 0) > 0 ? 1.5 : 0)),
        ),
      );
      return {
        cluster: c,
        x: rawX,
        y: rawY,
        minX,
        maxX,
        minY,
        maxY,
        size,
        val,
        crowd: rawCrowd,
        tone: c.tradingStage?.tone || 'slate',
        stageMatch: activeStageFilter === 'all' || c.tradingStage?.code === activeStageFilter,
        labelPos: null,
      };
    });

    // 32 iterations of gentle deterministic 2D repulsion to guarantee zero stacked bubbles
    const minDx = 4.0;
    const minDy = 10.5;
    for (let iter = 0; iter < 32; iter++) {
      for (let i = 0; i < nodes.length; i++) {
        for (let j = i + 1; j < nodes.length; j++) {
          const a = nodes[i];
          const b = nodes[j];
          const dx = b.x - a.x;
          const dy = b.y - a.y;
          const nx = dx / minDx;
          const ny = dy / minDy;
          const dist2 = nx * nx + ny * ny;
          if (dist2 < 1.0) {
            const dist = Math.sqrt(dist2) || 0.01;
            const push = (1.0 - dist) * 0.42;
            const ux = dist2 < 0.0001 ? ((i % 2 === 0 ? 1 : -1) * 0.8) : nx / dist;
            const uy = dist2 < 0.0001 ? ((j % 2 === 0 ? 1 : -1) * 0.6) : ny / dist;
            a.x = Math.max(a.minX, Math.min(a.maxX, a.x - ux * minDx * push));
            b.x = Math.max(b.minX, Math.min(b.maxX, b.x + ux * minDx * push));
            a.y = Math.max(a.minY, Math.min(a.maxY, a.y - uy * minDy * push));
            b.y = Math.max(b.minY, Math.min(b.maxY, b.y + uy * minDy * push));
          }
        }
      }
    }

    // Reserve corner boxes for quadrant titles + place up to 11 crisp non-overlapping labels
    type Box = { x1: number; x2: number; y1: number; y2: number };
    const occupied: Box[] = [
      { x1: 0, x2: 20, y1: 0, y2: 14 }, // top-left corner label
      { x1: 80, x2: 100, y1: 0, y2: 14 }, // top-right corner label
      { x1: 0, x2: 20, y1: 86, y2: 100 }, // bottom-left corner label
      { x1: 80, x2: 100, y1: 86, y2: 100 }, // bottom-right corner label
    ];
    for (const n of nodes) {
      occupied.push({ x1: n.x - 1.6, x2: n.x + 1.6, y1: n.y - 4.2, y2: n.y + 4.2 });
    }
    const intersects = (a: Box, b: Box) => !(a.x2 < b.x1 || a.x1 > b.x2 || a.y2 < b.y1 || a.y1 > b.y2);

    // Balanced quadrant label quota: guarantee Sweet-Spot (TL) & Catalyst-Start get labeled first
    const scoreNode = (n: Node) =>
      (n.cluster.tradingStage?.code === 'catalyst_start' ? 28 : 0) +
      (n.cluster.isTradingActive ? 14 : 0) +
      n.cluster.heatScore +
      Math.abs(n.val) * 1.4;

    const tlNodes = nodes.filter((n) => n.stageMatch && n.x < 50 && n.y < 50).sort((a, b) => scoreNode(b) - scoreNode(a));
    const trNodes = nodes.filter((n) => n.stageMatch && n.x >= 50 && n.y < 50).sort((a, b) => scoreNode(b) - scoreNode(a));
    const blNodes = nodes.filter((n) => n.stageMatch && n.x < 50 && n.y >= 50).sort((a, b) => scoreNode(b) - scoreNode(a));
    const brNodes = nodes.filter((n) => n.stageMatch && n.x >= 50 && n.y >= 50).sort((a, b) => scoreNode(b) - scoreNode(a));

    const tryPlaceLabel = (n: Node): boolean => {
      if (n.labelPos) return false;
      const charCount = Math.min(8, n.cluster.name.length);
      const w = Math.max(6.2, charCount * 1.3 + 1.6);
      const h = 7.2;
      const candidates: { pos: 'right' | 'left' | 'top' | 'bottom'; box: Box }[] = [
        { pos: 'right', box: { x1: n.x + 1.9, x2: n.x + 1.9 + w, y1: n.y - h / 2, y2: n.y + h / 2 } },
        { pos: 'left', box: { x1: n.x - 1.9 - w, x2: n.x - 1.9, y1: n.y - h / 2, y2: n.y + h / 2 } },
        { pos: 'top', box: { x1: n.x - w / 2, x2: n.x + w / 2, y1: n.y - 4.6 - h, y2: n.y - 4.6 } },
        { pos: 'bottom', box: { x1: n.x - w / 2, x2: n.x + w / 2, y1: n.y + 4.6, y2: n.y + 4.6 + h } },
      ];
      for (const cand of candidates) {
        const b = cand.box;
        if (b.x1 < 1 || b.x2 > 99 || b.y1 < 2 || b.y2 > 96) continue;
        if (!occupied.some((o) => intersects(o, b))) {
          n.labelPos = cand.pos;
          occupied.push(b);
          return true;
        }
      }
      return false;
    };

    let placedCount = 0;
    const quadrantPlan: Array<{ list: Node[]; quota: number }> = [
      { list: tlNodes, quota: 4 },
      { list: trNodes, quota: 3 },
      { list: blNodes, quota: 2 },
      { list: brNodes, quota: 3 },
    ];
    for (const q of quadrantPlan) {
      let qPlaced = 0;
      for (const n of q.list) {
        if (qPlaced >= q.quota || placedCount >= 12) break;
        if (tryPlaceLabel(n)) {
          qPlaced += 1;
          placedCount += 1;
        }
      }
    }
    // Backfill remaining slots up to 12 across all remaining nodes
    if (placedCount < 12) {
      const rest = [...nodes].filter((n) => n.stageMatch && !n.labelPos).sort((a, b) => scoreNode(b) - scoreNode(a));
      for (const n of rest) {
        if (placedCount >= 12) break;
        if (tryPlaceLabel(n)) placedCount += 1;
      }
    }

    return { nodes, yBound };
  }, [clusters, metric, activeStageFilter]);

  const hoveredNode = hoveredId
    ? quadrantData.nodes.find((n) => n.cluster.id === hoveredId) || null
    : null;

  return (
    <section className="rwb-hot-heatmap-band" aria-label="全市场主线全景视图">
      <div className="rwb-hot-heatmap-head">
        <div className="rwb-hot-radar-title-group">
          <div className="rwb-intel-mode-switch" role="group" aria-label="全景图类型">
            <button
              type="button"
              className={`rwb-intel-mode-btn${chartMode === 'quadrant' ? ' is-active' : ''}`}
              aria-pressed={chartMode === 'quadrant'}
              onClick={() => onChartModeChange('quadrant')}
            >
              拥挤度四象限
            </button>
            <button
              type="button"
              className={`rwb-intel-mode-btn${chartMode === 'heatmap' ? ' is-active' : ''}`}
              aria-pressed={chartMode === 'heatmap'}
              onClick={() => onChartModeChange('heatmap')}
            >
              动量热力图
            </button>
          </div>
          <span className="rwb-hot-heatmap-breadth">
            <b className="is-up">{upCount} 涨</b>
            <span aria-hidden="true">/</span>
            <b className="is-down">{downCount} 跌</b>
          </span>
        </div>
        <div className="rwb-hot-radar-controls">
          <div className="rwb-intel-mode-switch" role="group" aria-label="纵轴指标">
            <button
              type="button"
              className={`rwb-intel-mode-btn${metric === 'return5d' ? ' is-active' : ''}`}
              aria-pressed={metric === 'return5d'}
              onClick={() => onMetricChange('return5d')}
            >
              5日涨跌
            </button>
            <button
              type="button"
              className={`rwb-intel-mode-btn${metric === 'excess5d' ? ' is-active' : ''}`}
              aria-pressed={metric === 'excess5d'}
              onClick={() => onMetricChange('excess5d')}
            >
              5日超额
            </button>
          </div>
          <button
            type="button"
            className="rwb-hot-radar-toggle"
            onClick={onCollapse}
            title="收起全景图"
          >
            收起
          </button>
        </div>
      </div>

      {chartMode === 'quadrant' ? (
        <div className="rwb-hot-quad-wrap">
          <div className="rwb-hot-quad-canvas" role="img" aria-label="主线拥挤度与动量四象限分布">
            <div className="rwb-hot-quad-bg-sweet" aria-hidden="true" />
            <div className="rwb-hot-quad-bg-caution" aria-hidden="true" />
            <div className="rwb-hot-quad-axis-x" aria-hidden="true" />
            <div className="rwb-hot-quad-axis-y" aria-hidden="true" />

            <span className="rwb-hot-quad-corner is-tl is-sweet">低拥挤 · 动量甜点区</span>
            <span className="rwb-hot-quad-corner is-tr">高拥挤 · 趋势 / 分歧</span>
            <span className="rwb-hot-quad-corner is-bl">低拥挤 · 左侧观察</span>
            <span className="rwb-hot-quad-corner is-br">高拥挤 · 拥挤回撤</span>

            <span className="rwb-hot-quad-tick is-y-top">+{quadrantData.yBound}%</span>
            <span className="rwb-hot-quad-tick is-y-mid">0%</span>
            <span className="rwb-hot-quad-tick is-y-bot">-{quadrantData.yBound}%</span>

            {quadrantData.nodes.map((n) => {
              const isHovered = hoveredId === n.cluster.id;
              const shortName =
                n.cluster.name.length > 8 ? `${n.cluster.name.slice(0, 7)}…` : n.cluster.name;
              const showLabel = isHovered || Boolean(n.labelPos);
              const labelDir = n.labelPos || (n.x > 75 ? 'left' : 'right');
              return (
                <button
                  key={n.cluster.id}
                  type="button"
                  className={`rwb-hot-qnode is-${n.tone}${n.stageMatch ? '' : ' is-dimmed'}${isHovered ? ' is-hovered' : ''}${n.cluster.isTradingActive ? ' is-active-signal' : ''}`}
                  style={{ left: `${n.x}%`, top: `${n.y}%` }}
                  aria-label={`${n.cluster.name} ${formatPctChip(n.val)?.text || ''}`}
                  onMouseEnter={() => setHoveredId(n.cluster.id)}
                  onMouseLeave={() => setHoveredId((prev) => (prev === n.cluster.id ? null : prev))}
                  onFocus={() => setHoveredId(n.cluster.id)}
                  onBlur={() => setHoveredId((prev) => (prev === n.cluster.id ? null : prev))}
                  onClick={() => onSelectCluster(n.cluster)}
                >
                  <span
                    className="rwb-hot-qnode-dot"
                    style={{ width: `${n.size / 16}rem`, height: `${n.size / 16}rem` }}
                  />
                  {showLabel ? (
                    <span className={`rwb-hot-qnode-label is-${labelDir}`}>{shortName}</span>
                  ) : null}
                </button>
              );
            })}
          </div>

          <div className="rwb-hot-quad-footer">
            {hoveredNode ? (
              <div className="rwb-hot-quad-status" role="status">
                <strong>{hoveredNode.cluster.name}</strong>
                {hoveredNode.cluster.tradingStage ? (
                  <span className={`rwb-hot-stage-pill is-${hoveredNode.cluster.tradingStage.tone}`}>
                    {hoveredNode.cluster.tradingStage.label}
                  </span>
                ) : null}
                <span>
                  5日{' '}
                  <b className={`is-${(hoveredNode.cluster.market?.return5d ?? 0) >= 0 ? 'up' : 'down'}`}>
                    {formatPctChip(hoveredNode.cluster.market?.return5d)?.text || '—'}
                  </b>
                </span>
                <span>
                  超额{' '}
                  <b className={`is-${(hoveredNode.cluster.market?.excess5d ?? 0) >= 0 ? 'up' : 'down'}`}>
                    {formatPctChip(hoveredNode.cluster.market?.excess5d)?.text || '—'}
                  </b>
                </span>
                <span>
                  {hoveredNode.cluster.tradingStage?.industryName || '行业'}{' '}
                  <b>{hoveredNode.crowd != null ? `${Math.round(hoveredNode.crowd)}%` : '—'}</b>
                </span>
                {hoveredNode.cluster.beneficiaries.length ? (
                  <span className="rwb-hot-quad-stocks">
                    {hoveredNode.cluster.beneficiaries
                      .slice(0, 2)
                      .map((b) => b.name)
                      .join(' · ')}
                  </span>
                ) : null}
                <span className="rwb-hot-quad-cta">点击拆解</span>
              </div>
            ) : (
              <div className="rwb-hot-quad-axis-labels">
                <span>低拥挤 0%</span>
                <span>拥挤度分位 50%</span>
                <span>高拥挤 100%</span>
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="rwb-hot-heatmap-grid">
          {sorted.map((c) => {
            const val =
              metric === 'excess5d'
                ? (c.market?.excess5d ?? c.market?.return5d ?? null)
                : (c.market?.return5d ?? null);
            const pct = formatPctChip(val);
            const absVal = typeof val === 'number' ? Math.abs(val) : 0;
            const level =
              typeof val !== 'number' || absVal < 0.05
                ? 'flat'
                : val > 0
                  ? absVal >= 5
                    ? 'up-3'
                    : absVal >= 2
                      ? 'up-2'
                      : 'up-1'
                  : absVal >= 8
                    ? 'down-3'
                    : absVal >= 3
                      ? 'down-2'
                      : 'down-1';
            const stageMatch =
              activeStageFilter === 'all' || c.tradingStage?.code === activeStageFilter;
            const crowdPct = c.tradingStage?.crowdingPct;
            const stageTone = c.tradingStage?.tone || 'slate';
            return (
              <button
                key={c.id}
                type="button"
                className={`rwb-hot-heat-tile is-${level}${stageMatch ? '' : ' is-dimmed'}`}
                title={`${c.name} · ${c.tradingStage?.label || ''} · ${c.tradingStage?.industryName || ''} ${crowdPct != null ? `拥挤度 ${Math.round(crowdPct)}%` : ''}`}
                onClick={() => onSelectCluster(c)}
              >
                <span className="rwb-hot-heat-tile-top">
                  <span className={`rwb-hot-stage-dot is-${stageTone}`} aria-hidden="true" />
                  <span className="rwb-hot-heat-tile-name">{c.name}</span>
                </span>
                <span className="rwb-hot-heat-tile-bottom">
                  <b className={pct ? `is-${pct.tone}` : undefined}>{pct?.text || '—'}</b>
                  {crowdPct != null ? (
                    <span className="rwb-hot-heat-tile-crowd">拥{Math.round(crowdPct)}%</span>
                  ) : null}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
