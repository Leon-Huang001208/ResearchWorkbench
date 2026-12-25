import React from 'react';
import type { Tone } from '../components';
import { sanitizeHref } from '../workspace-utils';
import type { WorkspaceNoticeTone } from '../workspace-types';

export const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not(:disabled)',
  'input:not(:disabled)',
  'select:not(:disabled)',
  'textarea:not(:disabled)',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

export const DISCOVERY_HORIZONS: Array<{ id: 'short' | 'medium' | 'long'; label: string; span: string }> = [
  { id: 'short', label: '短期', span: '近期变化' },
  { id: 'medium', label: '中期', span: '逻辑验证' },
  { id: 'long', label: '长期', span: '结构变化' },
];

export const NEWS_MACRO_SECTORS = ['宏观经济', '地缘与政策', '策略研究'] as const;
export const NEWS_INDUSTRY_SECTORS = [
  '大科技',
  '制造与新能源',
  '大消费',
  '医药保健',
  '能源与基建',
  '金融与地产',
] as const;

export const NEWS_SECTOR_ORDER = [
  '全部',
  ...NEWS_MACRO_SECTORS,
  ...NEWS_INDUSTRY_SECTORS,
  '其他',
] as const;

export const NEWS_SECTOR_SHORT_LABEL: Record<string, string> = {
  宏观经济: '宏观',
  地缘与政策: '地缘',
  策略研究: '策略',
  大科技: '科技',
  制造与新能源: '制造',
  大消费: '消费',
  医药保健: '医药',
  能源与基建: '能源',
  金融与地产: '金融',
};

export function shortSectorLabel(sec: string): string {
  return NEWS_SECTOR_SHORT_LABEL[sec] || sec;
}

export function toTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

export function safeExternalProps(href: string | undefined) {
  if (!href || !/^https?:/i.test(href)) return {};
  return { target: '_blank', rel: 'noopener noreferrer' };
}

export function IntelNavStrip({
  tabs,
  dataTabAttr = false,
}: {
  tabs?: Array<{ id: string; label: string; href: string; active?: boolean }>;
  dataTabAttr?: boolean;
}) {
  if (!tabs?.length) return null;
  return (
    <nav className="intel-tabs" aria-label="研究情报栏目">
      {tabs.map((tab) => {
        const safeHref = sanitizeHref(tab.href) || '#';
        return (
          <a
            key={tab.id}
            href={safeHref}
            className={tab.active ? 'active' : undefined}
            aria-current={tab.active ? 'page' : undefined}
            data-intel-tab={dataTabAttr ? tab.id : undefined}
          >
            {tab.label}
          </a>
        );
      })}
    </nav>
  );
}

export function buildDiscoveryAssetHref(code: string, assetType = 'stock', view = 'overview'): string {
  const trimmed = String(code || '').trim().toUpperCase();
  const clean = /^[A-Z0-9][A-Z0-9._-]{1,31}$/.test(trimmed) ? trimmed : '';
  const params = new URLSearchParams({ view });
  if (clean) {
    params.set('asset', clean);
    params.set('asset_type', assetType);
  }
  return `#/assets?${params.toString()}`;
}

export function mapDiscoveryCategoryToInstituteGroup(category?: string): string {
  const exact = String(category || '').trim();
  const exactMap: Record<string, string> = {
    宏观经济: 'macro',
    地缘与政策: 'geopolitics',
    策略研究: 'strategy',
    固定收益: 'fixed_income',
    金工量化: 'quant',
    大科技: 'tech',
    制造与新能源: 'manufacturing',
    大消费: 'consumer',
    医药保健: 'healthcare',
    能源与基建: 'energy_materials',
    金融与地产: 'financials',
  };
  if (exact && exactMap[exact]) return exactMap[exact];
  const raw = exact.toLowerCase();
  if (!raw) return 'strategy';
  if (/宏观|macro|央行|通胀|利率|gdp|货币|财政/.test(raw)) return 'macro';
  if (/地缘|政策|外交|关税|监管|policy|geopolit/.test(raw)) return 'geopolitics';
  if (/固收|债券|国债|信用债|fixed.?income|bond/.test(raw)) return 'fixed_income';
  if (/量化|因子|quant/.test(raw)) return 'quant';
  if (/大科技|科技|tmt|\bai\b|算力|芯片|半导体|互联网|软件|通信|电子|tech/.test(raw)) return 'tech';
  if (/制造|新能源|汽车|锂电|光伏|军工|机械|电网|机器人|manufactur/.test(raw)) return 'manufacturing';
  if (/消费|食品|白酒|零售|文旅|家电|consumer/.test(raw)) return 'consumer';
  if (/医药|医疗|生物|创新药|health/.test(raw)) return 'healthcare';
  if (/能源|石油|煤炭|有色|黄金|化工|材料|基建|公用|航运|energy|material/.test(raw)) return 'energy_materials';
  if (/金融|银行|保险|券商|地产|real.?estate|financ/.test(raw)) return 'financials';
  return 'strategy';
}

export function formatByteSize(bytes?: number | null): string {
  if (!bytes || !Number.isFinite(bytes) || bytes <= 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatPctChip(pct?: number | null): { text: string; tone: 'up' | 'down' | 'flat' } | null {
  if (typeof pct !== 'number' || !Number.isFinite(pct)) return null;
  const sign = pct > 0 ? '+' : '';
  return {
    text: `${sign}${pct.toFixed(2)}%`,
    tone: pct > 0 ? 'up' : pct < 0 ? 'down' : 'flat',
  };
}
