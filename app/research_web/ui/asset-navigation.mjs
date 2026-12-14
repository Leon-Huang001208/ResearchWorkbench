// Asset identity stays separate from the six-digit upstream news identifier.
export const ASSET_VIEWS = ['overview', 'financials', 'capital', 'holders', 'news', 'announcements', 'materials'];
export const ASSET_TOPICS = ASSET_VIEWS.filter(view => view !== 'overview');
export const assetTopicView = view => ASSET_TOPICS.includes(view) ? view : 'financials';
export const ASSET_TYPES = ['stock', 'etf', 'index', 'fund', 'bond', 'futures', 'commodity', 'theme'];
export function assetTopicKey(key, view = 'overview') {
  const index = ASSET_TOPICS.indexOf(assetTopicView(view));
  if (key === 'Home') return ASSET_TOPICS[0];
  if (key === 'End') return ASSET_TOPICS.at(-1);
  if (!['ArrowLeft', 'ArrowRight'].includes(key)) return null;
  return ASSET_TOPICS[(index + (key === 'ArrowRight' ? 1 : -1) + ASSET_TOPICS.length) % ASSET_TOPICS.length];
}
export const cleanAsset = value => /^[A-Za-z0-9][A-Za-z0-9._-]{1,31}$/.test(String(value || '')) ? String(value).toUpperCase() : '';
export function assetHref(asset = '', assetType = 'stock', view = 'overview') {
  const params = new URLSearchParams({ view: ASSET_VIEWS.includes(view) ? view : 'overview' });
  const identity = cleanAsset(asset);
  if (identity) { params.set('asset', identity); params.set('asset_type', ASSET_TYPES.includes(assetType) ? assetType : 'stock'); }
  return `#/assets?${params}`;
}
export function selectAssetObservation(items = [], route = {}) {
  const asset = cleanAsset(route.asset);
  if (!asset) return route.assetView && route.assetView !== 'overview' ? null : items.find(item => item.asset_type === (route.assetType || 'stock')) || null;
  const candidates = items.filter(item => item.asset_type === (route.assetType || 'stock'));
  const exact = candidates.find(item => cleanAsset(item.asset) === asset);
  if (exact) return exact;
  if (!/^\d{6}$/.test(asset)) return null;
  const matches = candidates.filter(item => cleanAsset(item.asset).split('.')[0] === asset);
  const identities = new Set(matches.map(item => cleanAsset(item.asset)));
  return identities.size === 1 ? matches[0] : null;
}
export function assetNewsCode(asset, assetType = 'stock') {
  if (assetType !== 'stock') return null;
  const match = /^(\d{6})(?:\.(SH|SZ|BJ))?$/.exec(cleanAsset(asset));
  if (!match) return null;
  const [, code, market] = match;
  const valid = market === 'SH' ? /^6\d{5}$/.test(code) : market === 'SZ' ? /^(00|30)\d{4}$/.test(code) : market === 'BJ' ? /^(4|8)\d{5}$|^92\d{4}$/.test(code) : /^(6\d{5}|(?:00|30)\d{4}|[48]\d{5}|92\d{4})$/.test(code);
  return valid ? code : null;
}

export function assetModalBlocksKey(doc, key) {
  const selector = 'dialog[open], [aria-modal="true"]';
  if (key !== 'F9' || !doc?.querySelectorAll) return Boolean(doc?.querySelector?.(selector));
  for (const modal of doc.querySelectorAll(selector)) {
    if (modal.checkVisibility?.({ visibilityProperty: true }) ?? modal.getClientRects().length > 0) return true;
  }
  return false;
}
