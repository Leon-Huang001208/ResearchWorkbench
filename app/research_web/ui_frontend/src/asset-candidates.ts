import type { AssetSearchItem } from './workspace-types';

const indices = [
  ['HSI', '恒生指数', 'HK', '恒指 hszs'],
  ['HSTECH', '恒生科技', 'HK', '恒生科技指数 恒科 hskj'],
  ['HSCEI', '恒生国企', 'HK', '恒生国企指数 国企指数 hsgq'],
  ['DJI', '道琼斯工业平均指数', 'US', '道指 djia dow'],
  ['NASDAQ', '纳斯达克综合指数', 'US', 'ixic us.ixic 纳指 纳斯达克综合 nsdk nasdaqcomposite'],
  ['NDX.GI', '纳斯达克100指数', 'US', '纳指100 纳斯达克100 nasdaq100 us.ndx'],
  ['SP500', '标普500', 'US', '标普500指数 spx s&p500'],
];

export function canonicalSymbol(value: string, assetType?: string): string {
  const text = value.normalize('NFKC').trim().toUpperCase();
  if (text === 'IXIC' || text === 'US.IXIC') return 'NASDAQ';
  if (text === 'US.NDX' || text === 'NDX') return assetType && assetType !== 'index' ? '' : 'NDX.GI';
  const hk = /^(\d{1,5})(?:\.HK)?$/.exec(text);
  return hk ? `${hk[1].padStart(5, '0')}.HK` : text;
}

// Filter only the supplied rows. Stock keys without a verified market must stay as stored.
export function filterWatchlistMembers<T extends { symbol: string; name: string; pinyinAbbr?: string }>(
  rows: T[], term: string,
): T[] {
  if (!term) return rows;
  const exact = canonicalSymbol(term);
  const indexAliases = new Set(indices.filter(([, , , aliases]) =>
    aliases.toUpperCase().split(' ').includes(term),
  ).map(([symbol]) => symbol));
  return rows.filter(({ symbol, name, pinyinAbbr }) => {
    const code = symbol.normalize('NFKC').toUpperCase();
    return code.includes(term) || code === exact || indexAliases.has(code) ||
      name?.normalize('NFKC').toUpperCase().includes(term) || pinyinAbbr?.toUpperCase().startsWith(term);
  });
}

export function isStockCode(asset: string): boolean {
  return /^(?:\d{6}\.(?:SH|SZ|BJ)|(?!00000)\d{5}\.HK|(?=[A-Z0-9.-]{1,16}\.US$)[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)*\.US)$/.test(asset);
}

export function overseasIndices(query: string): AssetSearchItem[] {
  const q = query.normalize('NFKC').toLowerCase().replace(/\s/g, '');
  if (!q) return [];
  return indices.filter(([asset, name, , aliases]) =>
    [asset.toLowerCase(), name, ...aliases.split(' ')].some((token) => token.includes(q)),
  ).map(([asset, name, exchange]) => ({ asset, name, exchange, asset_type: 'index' }));
}

export function isRegionalIndex(symbol: string): boolean {
  return /^HSI[0-9]{5}V[0-9]{2}\.HSID$/.test(symbol);
}

export function marketLabel(item: Pick<AssetSearchItem, 'asset' | 'asset_type' | 'exchange'>): string {
  if (isRegionalIndex(item.asset)) return '恒生目录';
  const market = item.asset.split('.').at(-1);
  if (item.asset_type === 'index') {
    const exchange = indices.find(([id]) => id === item.asset)?.[2] || item.exchange || market;
    return exchange === 'HK' ? '港指' : exchange === 'US' ? '美指' : '指数';
  }
  if (item.asset_type === 'commodity') return '商品';
  if (item.asset_type === 'futures') return '期货';
  if (item.asset_type === 'bond') return '债券';
  if (item.asset_type === 'etf') return 'ETF';
  if (item.asset_type === 'fund') return '基金';
  return market === 'HK' ? '港股' : market === 'US' ? '美股' : '';
}

// Bare tickers are search keys only. Never promote arbitrary input to a listing.
export function rankCandidates(query: string, candidates: AssetSearchItem[], limit: number): AssetSearchItem[] {
  const q = query.normalize('NFKC').trim().toUpperCase();
  const exact = canonicalSymbol(q);
  const seen = new Set<string>();
  const ranked = [];
  for (const row of candidates) {
    if (typeof row?.asset !== 'string' || typeof row.name !== 'string' || !row.name.trim()) continue;
    const asset = canonicalSymbol(row.asset, row.asset_type);
    if (!asset) continue;
    const asset_type = indices.some(([id]) => id === asset) ? 'index' : row.asset_type || 'stock';
    if (asset_type === 'stock' && !isStockCode(asset)) continue;
    const key = `${asset_type}:${asset}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const item = { ...row, asset, asset_type, name: row.name.slice(0, 120), exchange: isRegionalIndex(asset) ? '' : row.exchange || asset.split('.').at(-1) };
    const score = asset === exact ? 3 : asset.replace(/\.(US|HK|SH|SZ|BJ|OF|IB|CSI|CNI|SSI|SI)$/, '') === q ? 2 : item.name.toUpperCase() === q ? 1 : 0;
    ranked.push({ item, score });
  }
  return ranked.sort((a, b) => b.score - a.score).slice(0, limit).map(({ item }) => item);
}
