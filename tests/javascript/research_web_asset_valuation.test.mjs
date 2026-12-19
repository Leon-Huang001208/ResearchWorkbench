import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';
import { ASSET_VIEWS, assetHref, assetModalBlocksKey } from '../../app/research_web/ui/asset-navigation.mjs';
import { createSettingsOverlayGuard, isAssetOverlayBackground } from '../../app/research_web/ui/settings-overlay-guard.mjs';
import { createAssetDataHubController, normalizeAssetSymbol, isCnEquitySymbol } from '../../app/research_web/ui/asset-datahub.mjs';
import { bindValuationLifecycle, createValuationController, valuationSymbol } from '../../app/research_web/ui/asset-valuation.mjs';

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
    valuationSymbol: route => valuationSymbol(route, account),
    pageGeneration: 1, workspaceRoute: () => context.state.route, isAssetOverlayBackground, normalizeAssetSymbol,
    assetBridge: { assetDataHub, async loadPersonal() {}, configureTerminal() {} },
    catalog: { errors: {} }, workbenchContext: {},
    URL, URLSearchParams, AbortController, Request, Headers,
    async fetch(url, init) {
      requests.push(new Request(new URL(url, 'https://synthetic.invalid/'), init));
      return response('shared', symbol, 'denied');
    },
  };
  context.valuation = createValuationController({ request: context.fetch, user: () => context.__RWB_USER_ID__ });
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

function response(mode, target = symbol, status = 'ok') {
  const fields = Object.fromEntries(['close', 'pe_ttm', 'pb', 'pb_mrq', 'ps_ttm', 'total_shares'].map((key, index) => {
    const state = status === 'ok' ? ['ok', 'ok', 'missing', 'unsupported', 'expired', 'denied'][index] : status;
    return [key, { status: state, value: state === 'ok' ? index * (mode === 'personal' ? 456 : 123) : null }];
  }));
  return Response.json({ symbol: target, mode, status, fields, source: mode === 'personal' ? 'wind' : status === 'ok' ? 'synthetic' : null,
    data_date: '2026-12-14', collected_at: '2026-12-14T12:30:00+08:00' });
}

function fixture(personal) {
  const calls = [];
  const account = { id: 'user-1' };
  const controller = createValuationController({ user: () => account.id, request: async (url, options) => {
    calls.push(new Request(new URL(url, 'https://synthetic.invalid'), options));
    if (options.method === 'POST') return personal();
    return response('shared', new URLSearchParams(url.split('?')[1]).get('symbol'));
  } });
  return { controller, account, calls };
}

test('pilot is scoped to ordinary stock overview on either route', () => {
  const route = { page: 'workbench', section: 'assets', assetView: 'overview', asset: '300001.SZ' };
  const account = { role: 'admin', primary: false };
  assert.equal(valuationSymbol(route, account), '300001.SZ');
  assert.equal(valuationSymbol({ ...route, asset: '000001.SZ' }, account), '000001.SZ');
  for (const change of [{ assetView: 'financials' }, { asset: '000001.SH' }, { assetType: 'fund' }, { asset: '00700.HK' }]) {
    assert.equal(valuationSymbol({ ...route, ...change }, account), '');
  }
});

test('personal replaces shared with one page-bound Wind POST, then refresh only reads shared', async () => {
  const { controller, calls } = fixture(() => response('personal'));
  await controller.shared(symbol);
  assert.equal(controller.getSnapshot().result.rows[1].value, 123);
  const job = controller.personal(symbol);
  assert.equal(controller.getSnapshot().result, undefined);
  assert.equal(controller.personal(symbol), undefined);
  await job;
  const data = controller.getSnapshot().result;
  assert.deepEqual(data.rows.map(row => row.value), [0, 456, null, null, null, null]);
  assert.deepEqual(data.rows.map(row => row.status), ['可用', '可用', '缺失', '不支持', '已过期', '未授权']);
  assert.equal(data.source, '本人 Wind');
  assert.equal(data.date, '2026-12-14');
  assert.equal(data.collected, '2026-12-14T12:30:00+08:00');
  const req = calls[1];
  assert.equal(req.url, 'https://synthetic.invalid/api/server/me/valuation/personal');
  assert.equal(req.cache, 'no-store');
  assert.equal(req.redirect, 'error');
  assert.equal(req.headers.get('X-RWB-Page-User'), 'user-1');
  assert.deepEqual(await req.json(), { symbol, source: 'wind' });
  await controller.shared(symbol);
  assert.equal(controller.getSnapshot().result.rows[1].value, 123);
  assert.deepEqual(calls.map(req => req.method), ['GET', 'POST', 'GET']);
});

for (const action of ['cancel', 'switch', 'logout', 'restore', 'account']) {
  test(`late personal result discarded after ${action}`, async () => {
    let finish;
    const { controller, calls, account } = fixture(() => new Promise(resolve => { finish = resolve; }));
    await controller.shared(symbol);
    const job = controller.personal(symbol);
    if (action === 'cancel') controller.cancel();
    if (action === 'switch') await controller.shared('000001.SZ');
    if (action === 'account') account.id = 'user-2';
    if (action === 'logout' || action === 'restore') {
      controller.clear();
      assert.equal(controller.getSnapshot(), null);
      if (action === 'restore') await controller.shared(symbol);
    }
    finish(response('personal'));
    await job;
    if (action !== 'account') assert.equal(calls[1].signal.aborted, true);
    assert.equal(calls.filter(req => req.method === 'POST').length, 1);
    const snapshot = controller.getSnapshot();
    if (action === 'cancel') assert.match(snapshot.message, /已取消.*扣费/);
    else if (action === 'switch' || action === 'restore') {
      assert.equal(snapshot.mode, 'shared');
      assert.equal(snapshot.symbol, action === 'switch' ? '000001.SZ' : symbol);
    } else assert.equal(snapshot, null);
  });
}

test('untrusted data and errors never restore previous quotes or cause retries', async () => {
  for (const reply of [() => response('shared'), () => response('personal', '000001.SZ'),
    () => Response.json({ error: { code: 'local_data_bridge_offline', message: 'sensitive' } }, { status: 409 }),
    () => { throw new Error('sensitive'); }]) {
    const { controller, calls } = fixture(reply);
    await controller.shared(symbol);
    await controller.personal(symbol);
    const snapshot = controller.getSnapshot();
    assert.ok(snapshot.message);
    assert.equal(snapshot.result, undefined);
    assert.doesNotMatch(JSON.stringify(snapshot), /sensitive/);
    assert.equal(calls.length, 2);
  }
});

test('pagehide and logout erase personal values, persisted pageshow reads shared once', async () => {
  const { controller, calls } = fixture(() => response('personal'));
  const events = {};
  const target = { addEventListener(name, callback) { events[name] = callback; } };
  const route = { page: 'assets', section: 'assets', assetView: 'overview', asset: symbol };
  globalThis.__RWB_ACCOUNT__ = { primary: false };
  try {
    bindValuationLifecycle(controller, () => route, target, target);
    await controller.shared(symbol);
    await controller.personal(symbol);
    events.pagehide();
    assert.equal(controller.getSnapshot(), null);
    events.pageshow({ persisted: false });
    events.pageshow({ persisted: true });
    assert.deepEqual(calls.map(req => req.method), ['GET', 'POST', 'GET']);
    events['rwb-session-invalidated']();
    assert.equal(controller.getSnapshot(), null);
  } finally {
    delete globalThis.__RWB_ACCOUNT__;
  }
});

test('trading session ticks stop in pilot and resume on other topics', () => {
  const source = readFileSync(new URL('../../app/research_web/ui/asset-live-runtime.mjs', import.meta.url), 'utf8');
  const route = { page: 'assets', section: 'assets', assetView: 'overview', asset: symbol };
  const win = { setInterval() {} };
  const calls = [];
  const create = runInNewContext(`${source.slice(source.indexOf('function createAssetLiveRuntime('))}\ncreateAssetLiveRuntime`, {
    window: win, document: {}, isAShareTradingSession: () => true, normalizeAssetSymbol, isCnEquitySymbol,
    valuationSymbol: r => valuationSymbol(r, { primary: false }), detectAssetType: () => 'stock',
  });
  create({ getState: () => ({ route }), assetBridge: { assetDataHub: {
    refreshSingleLiveQuote: sym => calls.push(sym), refreshActiveIntraday: () => calls.push('intraday'),
  } } }).mount();
  win.__RWB_LIVE_QUOTES__.triggerNow();
  assert.deepEqual(calls, []);
  route.assetView = 'financials';
  win.__RWB_LIVE_QUOTES__.triggerNow();
  assert.deepEqual(calls, [symbol, 'intraday']);
});

for (const pending of [false, true]) {
  test(`another tab invalidates personal data without mutating page identity (pending=${pending})`, async () => {
    let channel;
    let finish;
    const { controller, calls } = fixture(() => new Promise(resolve => { finish = resolve; }));
    const events = {};
    const target = {
      addEventListener(name, callback) { events[name] = callback; },
      BroadcastChannel: class {
        constructor(name) { assert.equal(name, 'rwb-session'); channel = this; }
      },
    };
    const route = { page: 'assets', section: 'assets', assetView: 'overview', asset: symbol };
    globalThis.__RWB_ACCOUNT__ = { primary: false };
    try {
      bindValuationLifecycle(controller, () => route, target, target);
      await controller.shared(symbol);
      const query = controller.personal(symbol);
      if (!pending) {
        finish(response('personal'));
        await query;
        assert.equal(controller.getSnapshot().result.rows[1].value, 456);
      }
      channel.onmessage({ data: 'invalidate' });
      assert.equal(controller.getSnapshot(), null);
      if (pending) {
        assert.equal(calls[1].signal.aborted, true);
        finish(response('personal'));
        await query;
      }
      assert.equal(controller.getSnapshot(), null);
      assert.equal(controller.personal(symbol), undefined);
      assert.equal(calls.length, 2);
    } finally {
      delete globalThis.__RWB_ACCOUNT__;
    }
  });
}

test('visibility restore clears old values and stays closed on same-user session replacement', async () => {
  const events = {};
  const target = { addEventListener(name, callback) { events[name] = callback; } };
  const route = { page: 'assets', section: 'assets', assetView: 'overview', asset: symbol };
  const methods = [];
  const controller = createValuationController({ user: () => 'unchanged', request: async (_, init) => {
    methods.push(init.method || 'GET');
    return methods.length === 3 ? Response.json({ error: { code: 'session_revoked' } }, { status: 401 })
      : response(init.method ? 'personal' : 'shared');
  } });
  globalThis.__RWB_ACCOUNT__ = { primary: false };
  try {
    bindValuationLifecycle(controller, () => route, target, target);
    await controller.shared(symbol);
    await controller.personal(symbol);
    target.hidden = true;
    events.visibilitychange();
    assert.equal(controller.getSnapshot(), null);
    target.hidden = false;
    events.visibilitychange();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(controller.getSnapshot().blocked, true);
    assert.equal(controller.getSnapshot().result, undefined);
    assert.equal(controller.personal(symbol), undefined);
    assert.deepEqual(methods, ['GET', 'POST', 'GET']);
  } finally {
    delete globalThis.__RWB_ACCOUNT__;
  }
});

for (const capability of ['available', 'missing', 'throws']) {
  test(`fixed storage signal clears personal result across windows, BroadcastChannel ${capability}`, async () => {
    const { notifySessionInvalidated } = await import('../../app/research_web/ui/server/account-api.mjs');
    const events = {};
    const { controller, calls } = fixture(() => response('personal'));
    const receiver = { addEventListener(name, callback) { events[name] = callback; } };
    if (capability !== 'missing') receiver.BroadcastChannel = class {
      constructor() { if (capability === 'throws') throw new Error('denied'); }
    };
    const route = { page: 'assets', section: 'assets', assetView: 'overview', asset: symbol };
    const writes = [];
    const sender = {
      BroadcastChannel: class { constructor() { throw new Error('unavailable'); } },
      localStorage: {
        setItem(key, newValue) { writes.push([key, newValue]); events.storage({ key, newValue }); },
        removeItem(key) { writes.push([key]); events.storage({ key, newValue: null }); },
      },
    };
    globalThis.__RWB_ACCOUNT__ = { primary: false };
    globalThis.__RWB_BASE_PATH__ = '/rwb';
    try {
      bindValuationLifecycle(controller, () => route, receiver, receiver);
      await controller.shared(symbol);
      await controller.personal(symbol);
      events.storage({ key: 'rwb-session/other', newValue: 'invalidate' });
      assert.equal(controller.getSnapshot().mode, 'personal');
      notifySessionInvalidated(sender, '/rwb', () => {});
      assert.deepEqual(writes, [['rwb-session/rwb', 'invalidate'], ['rwb-session/rwb']]);
      assert.equal(controller.getSnapshot(), null);
      assert.equal(calls.length, 2);
      if (capability !== 'available') {
        await controller.shared(symbol);
        await controller.personal(symbol);
        events.blur();
        assert.equal(controller.getSnapshot(), null);
      }
    } finally {
      delete globalThis.__RWB_ACCOUNT__;
      delete globalThis.__RWB_BASE_PATH__;
    }
  });
}

test('settings over a valuation background keep the dock paused until a different topic opens', () => {
  const settingsOverlay = createSettingsOverlayGuard();
  settingsOverlay.markInitialized();
  const stock = { page: 'assets', section: 'assets', assetView: 'overview', asset: symbol };
  const state = { route: stock };
  const pauses = [];
  const source = app.slice(app.indexOf('const overlayTransition = settingsOverlay.planTransition('),
    app.indexOf("if (overlayTransition === 'enter-overlay') {"));
  for (const requestedRoute of [{ page: 'settings' }, { page: 'settings', settingsSection: 'hot' }, stock,
    { ...stock, assetView: 'materials' }]) {
    runInNewContext(source, {
      requestedRoute, state, settingsOverlay, workbench: {}, __RWB_ACCOUNT__: { primary: false },
      valuationSymbol: route => valuationSymbol(route, { primary: false }),
      globalDock: { setFeedsPaused: value => pauses.push(value) },
    });
    state.route = requestedRoute;
  }
  assert.deepEqual(pauses, [true, false]);
});

test('watchlist F9 clicks and keys reject pilot reservations, preserve other stocks and respect visible modals', () => {
  const bridge = readFileSync(new URL('../../app/research_web/ui/asset-page-bridge.mjs', import.meta.url), 'utf8');
  const runtime = readFileSync(new URL('../../app/research_web/ui/asset-live-runtime.mjs', import.meta.url), 'utf8');
  const account = { primary: false };
  const notices = [];
  const modals = [{ checkVisibility: () => false }];
  let keydown;
  const route = { page: 'assets', section: 'assets', assetView: 'overview' };
  const context = {
    ASSET_VIEWS, assetHref, assetModalBlocksKey, normalizeAssetSymbol, detectAssetType: () => 'stock', location: {},
    getState: () => ({ route }),
    isAssetPage: () => true, root: { querySelector: () => null }, assetDataHub: { state: {} },
    valuationSymbol: route => valuationSymbol(route, account), notify: message => notices.push(message),
    pendingF9Request: { symbol }, document: { querySelector: () => null, querySelectorAll: () => modals },
    window: { addEventListener(name, callback) { if (name === 'keydown') keydown = callback; } },
  };
  const start = bridge.indexOf('function requestOpenF9(');
  context.assetBridge = { requestOpenF9: runInNewContext(
    `${bridge.slice(start, bridge.indexOf('function cancel(', start))}\nrequestOpenF9`, context) };
  const create = runInNewContext(`${runtime.slice(runtime.indexOf('function createAssetLiveRuntime('))}\ncreateAssetLiveRuntime`, context);
  context.assetLiveRuntime = create({
    getState: context.getState, assetBridge: context.assetBridge, confirmDialog: {}, isSettingsOverlayRoute: () => false,
    getRoot: () => ({ querySelector: () => ({ tBodies: [{ rows: [{ tagName: 'TR', dataset: { symbol } }] }] }) }),
    watchlistPreview: { getActiveSymbol: () => symbol },
  });
  context.assetLiveRuntime.mount();
  const callback = app.match(/function openWatchlistDetail\(sym, topic\) \{[\s\S]*?\n\}/)?.[0];
  assert.ok(callback);
  context.openWatchlistDetail = runInNewContext(`(${callback})`, context);
  for (const controller of ['createWatchlistPreviewController', 'createWatchlistToolsController']) {
    const options = app.split(`${controller}({`)[1].split('\n});')[0];
    const binding = options.match(/onOpenDetail: (\w+),/)?.[1];
    assert.equal(binding, 'openWatchlistDetail', controller);
    const openDetail = context[binding];
    const pending = context.pendingF9Request;
    openDetail('00700.HK', ' ');
    assert.equal(context.pendingF9Request, pending);
    assert.equal(context.location.hash, assetHref('00700.HK'));
    openDetail('00700.HK', 'overview');
    assert.equal(context.pendingF9Request.symbol, '00700.HK');
    openDetail(symbol, 'overview');
    assert.equal(context.pendingF9Request, null);
    assert.equal(context.location.hash, assetHref(symbol));
  }
  assert.equal(notices.length, 2);
  const press = target => keydown({ key: 'F9', target, preventDefault() {} });
  context.location.hash = '#/assets';
  modals.push({ checkVisibility: () => true });
  press();
  modals.pop();
  press({ tagName: 'INPUT' });
  press({ isContentEditable: true });
  assert.equal(context.location.hash, '#/assets');
  press();
  assert.equal(context.location.hash, assetHref(symbol));
  assert.equal(context.pendingF9Request, null);
  assert.equal(notices.length, 3);
  assert.match(notices[2], /「资料」/);
  route.asset = symbol;
  press();
  assert.equal(notices.length, 4);
  assert.equal(context.pendingF9Request, null);
  delete route.asset;
  account.primary = true;
  press();
  assert.equal(context.pendingF9Request.symbol, symbol);
});

test('personal failures distinguish permission, session, rate and billing risks without replay', async () => {
  for (const [status, code, expected] of [
    [401, 'account_changed', /账号已切换/], [401, 'session_revoked', /会话已失效/],
    [403, 'permission_denied', /个人估值查询被拒绝.*试点授权.*Wind 权限/], [403, null, /个人估值查询被拒绝.*试点授权.*Wind 权限/],
    [409, 'bridge_upgrade_required', /2\.3\.0/], [429, 'rate_limited', /过于频繁/],
    [429, 'local_data_bridge_busy', /忙/], [504, 'local_data_bridge_timeout', /超时.*扣费/],
    [502, null, /扣费情况未知.*重复扣费/], [503, 'unknown_proxy', /扣费情况未知.*重复扣费/],
    [504, 'upstream_timeout', /超时.*扣费/], [504, null, /超时.*扣费/],
  ]) {
    const { controller, calls } = fixture(() => code
      ? Response.json({ error: { code, message: 'sensitive' } }, { status })
      : new Response('sensitive', { status }));
    await controller.shared(symbol);
    await controller.personal(symbol);
    const snapshot = controller.getSnapshot();
    assert.match(snapshot.message, expected);
    assert.doesNotMatch(snapshot.message, /sensitive/);
    assert.equal(snapshot.result, undefined);
    if (status === 401 || status === 403) {
      assert.equal(snapshot.blocked, true);
      assert.equal(controller.personal(symbol), undefined);
    }
    assert.equal(calls.length, 2);
    await controller.shared(symbol);
    assert.equal(calls.at(-1).method, 'GET');
    assert.equal(calls.filter(call => call.method === 'POST').length, 1);
  }
});

test('a browser timeout warns about possible charges without reissuing the personal request', async () => {
  const methods = [];
  const controller = createValuationController({ user: () => 'synthetic', timeout: 5,
    request: async (_url, { method = 'GET', signal }) => {
      methods.push(method);
      if (method === 'GET') return response('shared');
      return new Promise((resolve, reject) => {
        const fallback = setTimeout(() => resolve(response('personal')), 100);
        signal.addEventListener('abort', () => { clearTimeout(fallback); reject(signal.reason); }, { once: true });
      });
    },
  });
  await controller.shared(symbol);
  await controller.personal(symbol);
  assert.match(controller.getSnapshot().message, /超时.*扣费/);
  assert.deepEqual(methods, ['GET', 'POST']);
});
