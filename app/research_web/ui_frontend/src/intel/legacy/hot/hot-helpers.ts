import type {
  HotInsightBriefing,
  HotInsightCluster,
  IntelWorkspaceProps,
} from '../../../workspace-types';
import { formatPctChip } from '../../intel-shared';

export const HOT_TABS: Array<{ id: NonNullable<IntelWorkspaceProps['hot']>['view']; label: string }> = [
  { id: 'events', label: '事件' },
  { id: 'sources', label: '来源覆盖' },
  { id: 'channels', label: '频道配置' },
  { id: 'briefs', label: '简报' },
  { id: 'research', label: '研究与报告' },
  { id: 'follows', label: '我的关注' },
  { id: 'plans', label: '周期简报' },
];

export interface HotAihotDrawerState {
  open: boolean;
  mode: 'digest' | 'story';
  kind: 'daily' | 'weekly' | 'monthly';
  loading: boolean;
  digest: RemoteAihotDigest | null;
  story: RemoteAihotStory | null;
  error: string;
}

export function toLocalDatetimeInput(value?: string): string {
  if (!value) return '';
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return value.slice(0, 23);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, -1);
}


export interface HotThemeEnrichment {
  theme_id: string;
  theme_name: string;
  query_keyword?: string;
  retrieved_at?: string;
  stale?: boolean;
  zhiqiu_status?: { state: string; message: string };
  sell_side_reports?: Array<{
    id?: string;
    title: string;
    broker?: string;
    author?: string;
    published_at?: string;
    summary?: string;
    kind?: string;
  }>;
  wechat_articles?: Array<{
    id?: string;
    title: string;
    account?: string;
    published_at?: string;
    summary?: string;
    url?: string | null;
  }>;
  consensus?: Array<{
    symbol: string;
    name: string;
    broker?: string;
    rating?: string;
    target_price?: number | null;
    eps_fy1?: number | null;
    published_at?: string;
    title?: string;
  }>;
}

export interface TrackedThemeItem {
  theme_id: string;
  name: string;
  added_at?: string;
  baseline_return_5d?: number | null;
  baseline_doc_count?: number;
  current_return_5d?: number | null;
  delta_return_5d?: number | null;
  delta_doc_count?: number;
}

export interface RemoteAihotDigest {
  kind: 'daily' | 'weekly' | 'monthly';
  date?: string | null;
  retrieved_at?: string;
  aihot_url?: string;
  lead?: { title?: string; summary?: string };
  sections?: Array<{
    label: string;
    items: Array<{
      id?: string;
      title: string;
      summary?: string;
      source_name?: string;
      original_url?: string | null;
      aihot_url?: string | null;
    }>;
  }>;
  flashes?: Array<{
    id?: string;
    title: string;
    summary?: string;
    original_url?: string | null;
    aihot_url?: string | null;
  }>;
}

export interface RemoteAihotStory {
  story_id: string;
  title: string;
  digest?: string;
  why_hot?: string;
  latest_at?: string | null;
  aihot_url?: string;
  timeline?: Array<{
    title: string;
    summary?: string;
    published_at?: string | null;
    source_name?: string;
    original_url?: string | null;
  }>;
}

export function buildHotClusterHarnessPrompt(
  cluster: HotInsightCluster,
  enrichment?: HotThemeEnrichment | null,
): string {
  const stage = cluster.tradingStage;
  const lines = [
    `请对热点主线「${cluster.name}」进行买方四维深度推演与预期差核验：`,
    `- 热点标题：${cluster.title}`,
    `- 催化热度：${cluster.heatScore} · 证据支撑：${cluster.supportLevel || '中'}${stage ? ` · 交易阶段：${stage.label}（${stage.reason || ''}）` : ''}`,
    `- 核心买方逻辑：${cluster.thesis}`,
  ];
  if (cluster.recentChange && cluster.recentChange !== cluster.thesis) {
    lines.push(`- 最新边际变化：${cluster.recentChange}`);
  }
  if (stage?.industryName) {
    const qParts = [
      `对应行业：${stage.industryName}`,
      stage.crowdingLabel ? `拥挤度：${stage.crowdingLabel}${stage.crowdingPct != null ? `(${stage.crowdingPct}%)` : ''}` : '',
      stage.trendLabel ? `趋势：${stage.trendLabel}` : '',
      stage.pe != null ? `PE：${stage.pe}` : '',
    ].filter(Boolean);
    lines.push(`- 量化温度：${qParts.join(' · ')}`);
  }
  if (cluster.chainRaw) lines.push(`- 产业链传导：${cluster.chainRaw}`);
  if (cluster.beneficiaries.length) {
    lines.push(
      `- 核心受益标的：${cluster.beneficiaries.slice(0, 5).map((b) => `${b.name}(${b.symbol})`).join('、')}`,
    );
  }
  if (enrichment?.consensus?.length) {
    lines.push(
      `- 卖方最新预期/评级：${enrichment.consensus
        .slice(0, 4)
        .map(
          (c) =>
            `${c.name}(${c.symbol}) ${c.broker || ''} ${c.rating || ''}${c.target_price != null ? ` 目标价${c.target_price}` : ''}`,
        )
        .join('；')}`,
    );
  }
  if (cluster.divergences.length) {
    lines.push(
      `- 核心分歧与反证：${cluster.divergences
        .slice(0, 3)
        .map((d) => `[${d.kind === 'counter' ? '反证' : d.kind === 'support' ? '支撑' : '待验'}] ${d.thesis}`)
        .join('；')}`,
    );
  }
  if (cluster.milestones.length) {
    lines.push(`- 关键验证里程碑：${cluster.milestones.slice(0, 3).map((m) => m.event).join('；')}`);
  }
  if (cluster.recentFlashes?.length) {
    lines.push(
      `- 近24h实时电报：${cluster.recentFlashes
        .slice(0, 3)
        .map((f) => `${f.title}（${f.source || '快讯'}）`)
        .join('；')}`,
    );
  }
  lines.push('请结合最新研报、一致预期变动、行业拥挤度与证伪条件，给出买卖赔率判断与受益标的弹性排序。');
  return lines.join('\n');
}

export function stripHotTitlePrefix(name?: string, title?: string): string {
  const cleanTitle = (title || '').trim();
  const cleanName = (name || '').trim();
  if (!cleanTitle || !cleanName) return cleanTitle;
  const prefixes = [`${cleanName}：`, `${cleanName}:`, `${cleanName} - `, `${cleanName}—`];
  for (const prefix of prefixes) {
    if (cleanTitle.startsWith(prefix)) {
      return cleanTitle.slice(prefix.length).trim() || cleanTitle;
    }
  }
  return cleanTitle;
}

export function buildHotMorningBriefPrompt(
  clusters: HotInsightCluster[],
  briefings: HotInsightBriefing[],
): string {
  const sweetSpots = clusters
    .filter(
      (c) =>
        c.tradingStage?.code === 'catalyst_start' ||
        ((c.tradingStage?.crowdingPct ?? 50) < 50 && (c.market?.return5d ?? 0) >= 0),
    )
    .slice(0, 5);
  const topActive = clusters.slice(0, 6);
  const pulseThemes = [...clusters]
    .filter((c) => (c.recentFlashCount || 0) > 0)
    .sort((a, b) => (b.recentFlashCount || 0) - (a.recentFlashCount || 0))
    .slice(0, 4);
  const daily = briefings.find((b) => b.id === 'daily_reading')?.items?.slice(0, 3) || [];

  const lines: string[] = [
    '请基于以下全市场 27 条主线全景数据、行业拥挤度与近 24h 实时电报，生成一份买方投研晨会纪要（含：今日资金格局判断、低拥挤甜点主线赔率排序、高位拥挤风险提示与核心受益标的观察清单）：',
  ];
  if (sweetSpots.length) {
    lines.push(
      `\n【低拥挤 / 催化启动甜点区】\n${sweetSpots
        .map(
          (c) =>
            `- ${c.name}（${c.tradingStage?.label || ''} · 5日 ${formatPctChip(c.market?.return5d)?.text || '—'} · ${c.tradingStage?.industryName || ''}拥挤${c.tradingStage?.crowdingPct != null ? `${Math.round(c.tradingStage.crowdingPct)}%` : '—'}）：${c.thesis}`,
        )
        .join('\n')}`,
    );
  }
  lines.push(
    `\n【全市场 Top 热点主线】\n${topActive
      .map(
        (c) =>
          `- #${c.rank} ${c.name}（${c.tradingStage?.label || ''} · 5日 ${formatPctChip(c.market?.return5d)?.text || '—'} · 20日 ${formatPctChip(c.market?.return20d)?.text || '—'} · 拥挤${c.tradingStage?.crowdingPct != null ? `${Math.round(c.tradingStage.crowdingPct)}%` : '—'} ${c.tradingStage?.crowdingDirection || ''}）`,
      )
      .join('\n')}`,
  );
  if (pulseThemes.length) {
    lines.push(
      `\n【24h 快讯异动脉冲】\n${pulseThemes
        .map((c) => `- ${c.name}（+${c.recentFlashCount} 条电报）：${c.recentFlashes?.[0]?.title || ''}`)
        .join('\n')}`,
    );
  }
  if (daily.length) {
    lines.push(
      `\n【全球精选研读】\n${daily.map((it) => `- ${it.title}${it.kind ? `（${it.kind}）` : ''}`).join('\n')}`,
    );
  }
  return lines.join('\n');
}

export function buildHotComparePrompt(selected: HotInsightCluster[]): string {
  const lines = [
    `请作为买方策略与行业联合研究员，对以下 ${selected.length} 条主线做横向赔率、胜率、拥挤度与催化兑现节奏对比，并给出优先配置排序：`,
  ];
  for (const c of selected) {
    lines.push(
      `\n### ${c.name}（#${c.rank} · ${c.tradingStage?.label || ''}）`,
      `- 行情与拥挤度：5日 ${formatPctChip(c.market?.return5d)?.text || '—'} / 20日 ${formatPctChip(c.market?.return20d)?.text || '—'} / 超额 ${formatPctChip(c.market?.excess5d)?.text || '—'} / ${c.tradingStage?.industryName || ''}拥挤 ${c.tradingStage?.crowdingPct != null ? `${Math.round(c.tradingStage.crowdingPct)}%` : '—'}（${c.tradingStage?.crowdingDirection || ''}）`,
      `- 核心买方逻辑：${c.thesis}`,
      `- 核心标的：${c.beneficiaries.slice(0, 4).map((b) => `${b.name}(${b.symbol})`).join('、') || '无'}`,
      `- 关键反证/分歧：${c.divergences.slice(0, 2).map((d) => d.thesis).join('；') || '待补充'}`,
    );
  }
  return lines.join('\n');
}
