import { detectAssetType, normalizeAssetSymbol } from './asset-datahub.mjs';
import { safeLog } from './core.mjs';

export function valuationSymbol(route, account = globalThis.__RWB_ACCOUNT__) {
  if (!account || account.primary === true || !['assets', 'workbench'].includes(route.page)
      || route.section !== 'assets' || route.assetView !== 'overview') return '';
  const symbol = normalizeAssetSymbol(route.asset || '');
  return detectAssetType(symbol, route.assetType) === 'stock' && /^(?:6\d{5}\.SH|(?:00|30)\d{4}\.SZ)$/.test(symbol) ? symbol : '';
}

const labels = {
  close: '收盘价（元）', pe_ttm: '市盈率（TTM）', pb: '市净率（PB）',
  pb_mrq: '市净率（MRQ）', ps_ttm: '市销率（TTM）', total_shares: '总股本（股）',
};
const statuses = { ok: '可用', missing: '缺失', denied: '未授权', expired: '已过期', unsupported: '不支持' };
const billingWarning = '扣费情况未知，重试可能重复扣费。';
const errors = {
  account_changed: '账号已切换，请刷新页面。', session_revoked: '会话已失效，请重新登录。',
  permission_denied: '当前账号未获授权。', quota_exceeded: '本人可用额度不足。',
  local_data_bridge_offline: '本人电脑上的助手离线，请先连接。', local_data_bridge_busy: '助手忙，请等待当前查询结束。',
  bridge_upgrade_required: '请在本人电脑上将助手升级至 2.3.0 或更高版本。',
  local_data_bridge_reconnected: '电脑助手已重新连接，原查询已失效。',
  rate_limited: '个人查询过于频繁，请稍后再试。',
  local_data_bridge_timeout: `电脑助手响应超时。${billingWarning}`, upstream_timeout: `数据源响应超时。${billingWarning}`,
  cache_only: '当前仅允许读取缓存。', source_unavailable: '本人 Wind 数据源不可用。',
  invalid_bridge_result: '电脑助手返回的数据无效。',
};

function readResult(data, symbol, mode) {
  const personal = mode === 'personal';
  if (data?.symbol !== symbol || data.mode !== mode || !Object.hasOwn(statuses, data.status)
      || (personal ? data.source !== 'wind' : data.source !== 'synthetic' && !(data.source === null && data.status !== 'ok'))
      || !data.fields) throw new Error('invalid_valuation');
  const rows = Object.entries(labels).map(([key, label]) => {
    const cell = data.fields[key];
    const valid = cell?.status === 'ok';
    if (!Object.hasOwn(statuses, cell?.status) || (valid && (data.status !== 'ok' || !Number.isFinite(cell.value)
        || (personal && !['close', 'pe_ttm', 'pb'].includes(key))))) throw new Error('invalid_field');
    return { label, value: valid ? cell.value : null, status: statuses[cell.status] };
  });
  return {
    rows, status: statuses[data.status], source: personal ? '本人 Wind' : data.source ? '共享合成数据' : '未提供',
    date: /^\d{4}-\d\d-\d\d$/.test(data.data_date) ? data.data_date : '未提供',
    collected: /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(data.collected_at) ? data.collected_at : '未提供',
  };
}

// Keep both modes out of the shell model, history, DataHub and persistent caches.
export function createValuationController({ request = (...args) => fetch(...args), user = () => globalThis.__RWB_USER_ID__, timeout = 30000 } = {}) {
  const listeners = new Set();
  const owner = user();
  let snapshot = null;
  let active;
  function publish(next) {
    snapshot = next;
    listeners.forEach(listener => listener());
  }
  function clear() {
    active?.abort();
    active = undefined;
    publish(null);
  }
  async function load(symbol, mode) {
    if (!owner || owner !== user()) return clear();
    active?.abort();
    const controller = new AbortController();
    active = controller;
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(timeout)]);
    const personal = mode === 'personal';
    publish({ symbol, mode, pending: true });
    try {
      const headers = { 'X-RWB-Page-User': owner };
      const options = { headers, signal, cache: 'no-store', credentials: 'same-origin', redirect: 'error' };
      if (personal) {
        headers['Content-Type'] = 'application/json';
        options.method = 'POST';
        options.body = JSON.stringify({ symbol, source: 'wind' });
      }
      const url = personal ? 'personal' : `shared?${new URLSearchParams({ symbol })}`;
      const response = await request(`/api/server/me/valuation/${url}`, options);
      const data = await response.json().catch(() => null);
      if (active !== controller) return;
      if (owner !== user()) return clear();
      signal.throwIfAborted();
      if (!response.ok) {
        const code = data?.error?.code;
        let message = Object.hasOwn(errors, code) ? errors[code] : '查询失败，请检查连接和权限。';
        if (response.status === 401) message = code === 'account_changed' ? errors.account_changed : errors.session_revoked;
        if (response.status === 504 && personal && code !== 'local_data_bridge_timeout') message = errors.upstream_timeout;
        if (response.status === 403) message = personal
          ? '个人估值查询被拒绝。请核对账号和设备的试点授权，以及本人的 Wind 权限。'
          : errors.permission_denied;
        if (personal && response.status >= 500 && !message.includes(billingWarning)) message += billingWarning;
        safeLog('valuation_failed', { status: response.status });
        publish({ symbol, mode, message, blocked: !personal || response.status === 401 || response.status === 403 });
      } else {
        publish({ symbol, mode, result: readResult(data, symbol, mode) });
      }
    } catch {
      if (active !== controller) return;
      if (owner !== user()) return clear();
      safeLog('valuation_failed', { status: signal.aborted ? 'timeout' : 'request_failed' });
      const reason = signal.aborted ? '查询超时。' : '无法读取估值数据。';
      publish({ symbol, mode, blocked: !personal, message: personal ? reason + billingWarning : reason });
    } finally {
      if (active === controller) active = undefined;
    }
  }
  return {
    clear,
    subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener); },
    getSnapshot: () => snapshot,
    shared: symbol => load(symbol, 'shared'),
    personal(symbol) {
      if (snapshot?.symbol === symbol && !snapshot.pending && !snapshot.blocked) return load(symbol, 'personal');
    },
    cancel() {
      if (!active) return;
      active.abort();
      active = undefined;
      const message = snapshot.mode === 'personal' ? `已取消等待。${billingWarning}` : '已取消查询。';
      publish({ symbol: snapshot.symbol, mode: snapshot.mode, blocked: snapshot.mode === 'shared', message });
    },
  };
}

export function bindValuationLifecycle(controller, route, win = window, doc = document) {
  if (!globalThis.__RWB_ACCOUNT__ || globalThis.__RWB_ACCOUNT__.primary) return;
  const key = `rwb-session${globalThis.__RWB_BASE_PATH__ || ''}`;
  let channel;
  function listen() {
    if (!win.BroadcastChannel || channel) return;
    try {
      channel = new win.BroadcastChannel(key);
      channel.onmessage = event => {
        if (event.data === 'invalidate') controller.clear();
      };
    } catch { safeLog('session_listener_failed'); }
  }
  function restore() {
    const symbol = valuationSymbol(route());
    if (!doc.hidden && symbol && !controller.getSnapshot()) void controller.shared(symbol);
  }
  listen();
  win.addEventListener('rwb-session-invalidated', controller.clear);
  win.addEventListener('storage', event => {
    if (event.key === key && event.newValue === 'invalidate') controller.clear();
  });
  // Storage may be blocked or full even when the API exists.
  win.addEventListener('blur', () => {
    if (!channel && controller.getSnapshot()?.mode === 'personal') controller.clear();
  });
  win.addEventListener('pagehide', () => {
    controller.clear();
    channel?.close();
    channel = undefined;
  });
  win.addEventListener('pageshow', event => {
    if (event.persisted) {
      listen();
      restore();
    }
  });
  doc.addEventListener('visibilitychange', () => {
    if (doc.hidden) controller.clear();
    else restore();
  });
}
