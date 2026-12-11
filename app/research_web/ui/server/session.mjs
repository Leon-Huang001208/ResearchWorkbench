/** Server-only account entry; never stores a session token in JavaScript storage. */
import { mountLegacyAccountMenu } from './account-menu.mjs';
import { mountLegacyAccountWorkspace } from './account-workspace.mjs';
import { safeLog } from '../static/core.mjs';
const rawBasePath = document.querySelector?.('meta[name="rwb-base-path"]')?.getAttribute?.('content') || '';
const basePath = /^(?:\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(rawBasePath) ? rawBasePath : '';
globalThis.__RWB_BASE_PATH__ = basePath;
const withBase = url => (!basePath || typeof url !== 'string' || !url.startsWith('/') || url.startsWith('//') || url === basePath || url.startsWith(`${basePath}/`)) ? url : `${basePath}${url}`;
const needsBasePrefix = pathname => Boolean(basePath) && pathname !== basePath && !pathname.startsWith(`${basePath}/`) && (pathname.startsWith('/api/') || pathname.startsWith('/static/') || pathname.startsWith('/server-static/'));
const isResearchApiPath = pathname => pathname.startsWith('/api/research/') || (Boolean(basePath) && pathname.startsWith(`${basePath}/api/research/`));
const originalFetch = window.fetch.bind(window);
const identity = await originalFetch(withBase('/api/server/me'), { credentials: 'same-origin' });
if (!identity.ok) { location.replace(withBase('/auth')); throw Error('login_required'); }
const identityData = await identity.json();
const user = { ...identityData.user, primary: identityData.primary === true };
globalThis.__RWB_USER_ID__ = user.id;
globalThis.__RWB_FINGPT_WORKSPACE__ = identityData.fingpt_workspace === true;
globalThis.__RWB_USER_ROLE__ = user.role;
globalThis.__RWB_ACCOUNT__ = Object.freeze({ username: user.username, role: user.role, primary: user.primary === true, ...(user.mcp_readonly_enabled === true ? { mcp_readonly_enabled: true } : {}) });
document.documentElement.dataset.rwbPrimary = String(user.primary);
if (user.primary) {
  delete document.documentElement.dataset.rwbModelPolicy;
} else {
  document.documentElement.dataset.rwbModelPolicy = 'official-only';
}
const profileStyle = document.createElement('link');
profileStyle.rel = 'stylesheet'; profileStyle.href = withBase('/server-static/profile.css'); document.head.append(profileStyle);
const accountStyle = document.createElement('link');
accountStyle.rel = 'stylesheet'; accountStyle.href = withBase('/server-static/account-menu.css'); document.head.append(accountStyle);
const workspaceStyle = document.createElement('link');
workspaceStyle.rel = 'stylesheet'; workspaceStyle.href = withBase('/server-static/account-workspace.css'); document.head.append(workspaceStyle);
if (!user.primary) {
  const restrictedProviderSelector = '#settings-form [name="provider"] option[value="openai-compatible"], [data-mp-provider="openai-compatible"]';
  const restrictModelOptions = () => {
    const nodes = typeof document.querySelectorAll === 'function'
      ? document.querySelectorAll(restrictedProviderSelector)
      : [document.querySelector?.(restrictedProviderSelector)].filter(Boolean);
    for (const node of nodes) {
      if (!node.disabled) node.disabled = true;
      if (typeof node.setAttribute === 'function' && node.getAttribute?.('aria-hidden') !== 'true') {
        node.setAttribute('aria-hidden', 'true');
      }
      if ('tabIndex' in node && node.tabIndex !== -1) node.tabIndex = -1;
    }
  };
  restrictModelOptions();
  new MutationObserver(restrictModelOptions).observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ['disabled'],
  });
}
window.fetch = async (...args) => {
  const target = new URL(args[0] instanceof Request ? args[0].url : String(args[0]), location.href);
  const rewritten = target.origin === location.origin && needsBasePrefix(target.pathname);
  if (rewritten) target.pathname = `${basePath}${target.pathname}`;
  let response;
  if (target.origin === location.origin && isResearchApiPath(target.pathname)) {
    const input = args[0] instanceof Request ? (rewritten ? new Request(target.href, args[0]) : args[0]) : target;
    const request = new Request(input, args[1]);
    request.headers.set('X-RWB-Page-User', user.id);
    response = await originalFetch(request);
  } else if (rewritten) {
    const input = args[0] instanceof Request ? new Request(target.href, args[0]) : target;
    response = await originalFetch(input, args[1]);
  } else response = await originalFetch(...args);
  if (response.status === 401 && target.origin === location.origin && isResearchApiPath(target.pathname)) location.replace(withBase('/auth'));
  return response;
};
const NativeEventSource = window.EventSource;
window.EventSource = class extends NativeEventSource {
  constructor(url, options) {
    const target = new URL(url, location.href);
    if (target.origin === location.origin && needsBasePrefix(target.pathname)) target.pathname = `${basePath}${target.pathname}`;
    if (target.origin === location.origin && isResearchApiPath(target.pathname)) target.searchParams.set('rwb_user', user.id);
    super(target.href, options);
  }
};
if (basePath) {
  if (typeof window.open === 'function') {
    const nativeOpen = window.open.bind(window);
    window.open = (url, ...rest) => {
      if (typeof url === 'string' && (url.startsWith('/api/') || url.startsWith('/static/') || url.startsWith('/server-static/') || url.startsWith('/auth'))) {
        return nativeOpen(withBase(url), ...rest);
      }
      return nativeOpen(url, ...rest);
    };
  }
  if (window.XMLHttpRequest?.prototype?.open) {
    const nativeXhrOpen = window.XMLHttpRequest.prototype.open;
    window.XMLHttpRequest.prototype.open = function open(method, url, ...rest) {
      if (typeof url === 'string' && (url.startsWith('/api/') || url.startsWith('/static/') || url.startsWith('/server-static/'))) {
        return nativeXhrOpen.call(this, method, withBase(url), ...rest);
      }
      return nativeXhrOpen.call(this, method, url, ...rest);
    };
  }
  const rewriteAttr = (el, attr) => {
    const val = el?.getAttribute?.(attr);
    if (typeof val === 'string' && (val.startsWith('/static/') || val.startsWith('/server-static/') || val.startsWith('/api/') || val === '/auth')) {
      el.setAttribute(attr, withBase(val));
    }
  };
  const rewriteTree = rootNode => {
    if (!rootNode || rootNode.nodeType !== 1) return;
    rewriteAttr(rootNode, 'src');
    rewriteAttr(rootNode, 'href');
    rootNode.querySelectorAll?.('[src^="/static/"],[src^="/server-static/"],[src^="/api/"],[href^="/static/"],[href^="/server-static/"],[href^="/api/"],[href="/auth"]').forEach(el => {
      rewriteAttr(el, 'src');
      rewriteAttr(el, 'href');
    });
  };
  if (typeof MutationObserver === 'function' && document.documentElement) {
    new MutationObserver(mutations => {
      for (const m of mutations) {
        if (m.type === 'attributes') rewriteAttr(m.target, m.attributeName);
        else m.addedNodes?.forEach(rewriteTree);
      }
    }).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ['src', 'href'] });
  }
}
const appEntry = withBase('/static/app.mjs');
await import(appEntry);
mountLegacyAccountMenu({ root: document.querySelector('#app'), user, logger: safeLog });
mountLegacyAccountWorkspace({root:document.querySelector('#app'),user,logger:safeLog});
