import test from 'node:test';
import assert from 'node:assert/strict';
import { createAssetSearchController, renderAssetSearch, normalizeAssetSearch } from '../../app/research_web/ui/asset-search.mjs';

const row = (asset = '603986.SH', name = '兆易创新') => ({ asset, name, exchange: asset.split('.')[1], asset_type: 'stock' });
const tick = () => new Promise(resolve => setTimeout(resolve, 0));
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };

test('asset search normalizes full-width text without losing leading zeroes', () => {
  assert.equal(normalizeAssetSearch(' ０００００１ '), '000001');
  assert.equal(normalizeAssetSearch(' ZYCX '), 'zycx');
  assert.equal(normalizeAssetSearch('兆易创新'), '兆易创新');
  assert.equal(normalizeAssetSearch('x'.repeat(121)).length, 120);
});

test('asset search renders one accessible search input and escaped candidates', () => {
  const html = renderAssetSearch({ query: 'zycx', open: true, status: 'ready', items: [row('603986.SH', '<script>')], selected: 0 });
  assert.match(html, /role="combobox"/);
  assert.match(html, /role="listbox"/);
  assert.match(html, /role="option"/);
  assert.match(html, /603986.SH/);
  assert.match(html, /&lt;script&gt;/);
  assert.doesNotMatch(html, /<select|<script>/);
});

test('directory warm-up and actual empty results have different messages', () => {
  assert.match(renderAssetSearch({ query: 'zycx', open: true, status: 'loading', items: [] }), /目录|准备/);
  assert.doesNotMatch(renderAssetSearch({ query: 'zycx', open: true, status: 'loading', items: [] }), /没有匹配/);
  assert.match(renderAssetSearch({ query: 'zycx', open: true, status: 'empty', items: [] }), /没有匹配/);
  assert.match(renderAssetSearch({ query: 'zycx', open: true, status: 'error', error: '目录读取失败', items: [] }), /目录读取失败/);
});

test('late search responses cannot overwrite a newer query', async () => {
  const first = deferred(); const second = deferred(); const calls = [];
  const c = createAssetSearchController({ api: { searchAssets(q, opts) { calls.push([q, opts]); return calls.length === 1 ? first.promise : second.promise; } }, debounceMs: 0 });
  const one = c.search('gzmt'); const two = c.search('zycx');
  second.resolve({ status: 'ready', items: [row()], total_count: 6000 }); await two;
  first.resolve({ status: 'ready', items: [row('600519.SH', '贵州茅台')] }); await one;
  assert.equal(c.state.query, 'zycx'); assert.equal(c.state.items[0].asset, '603986.SH');
  assert.equal(calls[0][1].signal.aborted, true); c.dispose();
});

test('keyboard selection uses matching candidates and Escape closes the list', async () => {
  let chosen; const c = createAssetSearchController({ api: { searchAssets: async () => ({ status: 'ready', items: [row(), row('600519.SH', '贵州茅台')] }) }, onSelect: item => { chosen = item; } });
  await c.search('x'); c.key('ArrowDown'); c.key('Enter');
  assert.equal(chosen.asset, '600519.SH');
  c.key('Escape'); assert.equal(c.state.open, false); c.dispose();
});

test('switching account invalidates pending results and selection', async () => {
  let owner = 'one'; let chosen = false; const pending = deferred();
  const c = createAssetSearchController({ api: { searchAssets: () => pending.promise }, account: () => owner, onSelect: () => { chosen = true; } });
  const load = c.search('zycx'); owner = 'two'; pending.resolve({ status: 'ready', items: [row()] }); await load;
  c.key('Enter'); assert.equal(chosen, false); assert.equal(c.state.items.length, 0); c.dispose();
});

test('warm directory polling retains bounded old results then settles', async () => {
  let calls = 0;
  const c = createAssetSearchController({ api: { searchAssets: async () => ++calls === 1 ? { status: 'stale', items: [row()], total_count: 6000 } : { status: 'ready', items: [row()], total_count: 6001 } }, pollMs: 0 });
  await c.search('zycx'); await tick(); await tick();
  assert.equal(c.state.items[0].asset, '603986.SH'); assert.equal(c.state.status, 'ready'); assert.equal(c.state.totalCount, 6001); c.dispose();
});

test('nonstock and malformed candidates are never selectable', async () => {
  const c = createAssetSearchController({ api: { searchAssets: async () => ({ status: 'ready', items: [{ ...row(), asset_type: 'index' }, row('javascript:alert(1)'), row()] }) } });
  await c.search('z'); assert.deepEqual(c.state.items.map(item => item.asset), ['603986.SH']); c.dispose();
});

test('disposed searches cannot publish state or start further polling', async () => {
  const pending = deferred(); let calls = 0;
  const c = createAssetSearchController({ api: { searchAssets: () => { calls++; return pending.promise; } } });
  const load = c.search('zycx'); c.dispose(); pending.resolve({ status: 'loading', items: [] }); await load; await tick();
  assert.equal(c.state.items.length, 0); assert.equal(calls, 1);
});

test('multi-asset search shows 最近浏览 when opened empty, records selection, and supports clearing', () => {
  const store = new Map();
  const storage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  };
  storage.setItem(
    'rwb.asset.recent.v1:single-user',
    JSON.stringify([
      { symbol: '688825.SH', name: '长鑫科技', assetType: 'stock' },
      { symbol: '600519.SH', name: '贵州茅台', assetType: 'stock' },
    ]),
  );

  let selected = null;
  const c = createAssetSearchController({
    api: { searchAssets: async () => ({ status: 'ready', items: [] }) },
    account: () => 'single-user',
    storage,
    multiAsset: true,
    onSelect: (item) => { selected = item; },
  });

  assert.equal(c.openRecent(), true);
  assert.equal(c.state.status, 'recent');
  assert.equal(c.state.items.length, 2);
  const html = renderAssetSearch(c.state);
  assert.match(html, /历史记录/);
  assert.match(html, /长鑫科技/);
  assert.match(html, /沪A/);
  assert.match(html, /data-asset-search-clear-recent/);

  c.key('ArrowDown');
  c.key('Enter');
  assert.equal(selected?.asset, '600519.SH');

  c.clearRecent();
  assert.equal(c.openRecent(), false);
  assert.equal(c.state.open, true);
  assert.match(renderAssetSearch(c.state), /暂无最近浏览记录/);
  c.dispose();
});

test('regional index selection and recent history keep the directory suffix out of exchange', async () => {
  const item = { asset: 'HSI03101V00.HSID', asset_type: 'index', name: 'HSUST' };
  const selected = [];
  const store = new Map();
  const c = createAssetSearchController({
    api: { searchAssets: async () => ({ status: 'ready', items: [item] }) },
    account: () => 'regional',
    storage: { getItem: key => store.get(key), setItem: (key, value) => store.set(key, value) },
    multiAsset: true,
    onSelect: candidate => selected.push(candidate),
  });
  await c.search('HSUST');
  c.key('Enter');
  await c.search('');
  assert.equal(c.openRecent(), true);
  c.select(0);
  const expected = { ...item, exchange: '', tag: '恒生目录' };
  assert.deepEqual(selected, [expected, expected]);
  c.dispose();
});

test('React candidates preserve the listing exchange only on listed assets', async () => {
  const { marketLabel, rankCandidates } = await import('../../app/research_web/ui_frontend/src/asset-candidates.ts');
  const item = { asset: 'HSI03101V00.HSID', asset_type: 'index', name: 'HSUST' };
  const stock = { asset: '00700.HK', asset_type: 'stock', name: '腾讯控股' };
  const [index, listed] = rankCandidates('HSUST', [stock, item], 2);
  assert.equal(index.exchange, '');
  assert.equal(marketLabel(index), '恒生目录');
  assert.equal(listed.exchange, 'HK');
});
