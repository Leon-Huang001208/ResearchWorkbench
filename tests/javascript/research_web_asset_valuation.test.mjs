import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';
import { createAssetDataHubController, normalizeAssetSymbol } from '../../app/research_web/ui/asset-datahub.mjs';

// Exercise the route loader without booting the shell or contacting any provider.
const app = readFileSync(new URL('../../app/research_web/ui/app.mjs', import.meta.url), 'utf8');
const loader = app.slice(app.indexOf('async function loadAssetWorkspace('), app.indexOf('function resetSettingsRequests('));
const symbol = '600000.SH';

async function openStock(account, { reload = false } = {}) {
  const tools = [];
  const requests = [];
  const api = {
    async request(path) {
      tools.push(path);
      return { status: 'complete', data_success: true, rows: [], provider: 'synthetic' };
    },
  };
  const assetDataHub = createAssetDataHubController({ api, retryDelaysMs: [] });
  const context = {
    __RWB_ACCOUNT__: account,
    __RWB_USER_ID__: account && 'synthetic-user',
    state: { route: { page: 'assets', section: 'assets', asset: symbol, assetView: 'overview', assetType: 'stock' } },
    pageGeneration: 1, isAssetPage: () => true, normalizeAssetSymbol,
    assetBridge: { assetDataHub, async loadPersonal() {}, configureTerminal() {} },
    catalog: { errors: {} }, workbenchContext: {},
    URL, URLSearchParams, AbortController, Request, Headers,
    async fetch(url, init) {
      requests.push(new Request(new URL(url, 'https://synthetic.invalid/'), init));
      return Response.json({ symbol, mode: 'shared', status: 'denied', fields: {}, source: null, data_date: null, collected_at: null });
    },
  };
  const load = runInNewContext(`${loader}\nloadAssetWorkspace`, context);
  try {
    await load(() => true, { reload });
    return { tools, requests };
  } finally {
    assetDataHub.cancel();
  }
}

for (const [name, account] of [['primary', { role: 'admin', primary: true }], ['single user', undefined]]) {
  test(`stock overview preserves the existing ${name} quote path`, async () => {
    const { tools, requests } = await openStock(account);
    assert.ok(tools.includes('/data/tools/get_stock_quote/execute'));
    assert.equal(requests.length, 0);
  });
}

for (const reload of [false, true]) {
  test(`ordinary stock overview only reads shared valuation (reload=${reload})`, async () => {
    const { tools, requests } = await openStock({ role: 'user', primary: false }, { reload });
    assert.deepEqual(tools, [], 'opening a stock must not trigger automatic DataHub queries');
    assert.equal(requests.length, 1);
    const [request] = requests;
    assert.equal(request.method, 'GET');
    assert.equal(request.cache, 'no-store');
    assert.equal(request.headers.get('X-RWB-Page-User'), 'synthetic-user');
    assert.equal(request.url, `https://synthetic.invalid/api/server/me/valuation/shared?symbol=${symbol}`);
  });
}
