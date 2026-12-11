import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';
import { mountLegacyAccountMenu } from '../../app/research_web/ui/server/account-menu.mjs';
import { mountLegacyAccountWorkspace } from '../../app/research_web/ui/server/account-workspace.mjs';

test('server fetch wrapper preserves RequestInit overrides and binds requests and streams to the page account', async () => {
  const source = fs.readFileSync(new URL('../../app/research_web/ui/server/session.mjs', import.meta.url), 'utf8').replace(/^import .*;\n/gm, '').replace(/await import\([^)]+\);/, '');
  const userId = '11111111-1111-4111-8111-111111111111';
  const sent = [];
  const window = {
    fetch: async input => {
      if (input === '/api/server/me') return { ok: true, json: async () => ({ user: { id: userId, username: 'alice', role: 'user' } }) };
      sent.push(input); return { status: 200 };
    },
    EventSource: class { constructor(url) { this.url = url; } },
  };
  const context = { window, Request, URL, mountLegacyAccountMenu, mountLegacyAccountWorkspace, safeLog() {}, MutationObserver: class { observe() {} }, location: { href: 'https://unit.tailabc.ts.net/', origin: 'https://unit.tailabc.ts.net', replace() {} }, document: { documentElement: { dataset: {} }, createElement: () => ({ style: {}, setAttribute() {} }), body: { append() {} }, head: { append() {} }, querySelector: () => null } };
  await runInNewContext(`(async () => {${source}\n})()`, context);
  assert.equal(context.__RWB_ACCOUNT__.username, 'alice');
  assert.equal(context.__RWB_ACCOUNT__.role, 'user');
  assert.equal(Object.isFrozen(context.__RWB_ACCOUNT__), true);
  assert.ok(!source.includes('document.body.append'));
  const signal = AbortSignal.abort();
  const initial = new Request('https://unit.tailabc.ts.net/api/research/sessions', { method: 'POST', body: 'old' });
  await window.fetch(initial, { method: 'DELETE', headers: { 'X-Override': 'yes' }, body: 'new', signal });
  assert.equal(sent[0].method, 'DELETE');
  assert.equal(sent[0].headers.get('X-Override'), 'yes');
  assert.equal(sent[0].headers.get('X-RWB-Page-User'), userId);
  assert.equal(sent[0].signal.aborted, true);
  assert.equal(await sent[0].text(), 'new');
  const events = new window.EventSource('/api/research/sessions/example/events');
  assert.equal(new URL(events.url).searchParams.get('rwb_user'), userId);
});

for (const { name, role, primary, expected } of [
  { name: 'primary admin', role: 'admin', primary: true, expected: 'true' },
  { name: 'ordinary user', role: 'user', primary: false, expected: 'false' },
  { name: 'non-primary admin', role: 'admin', primary: false, expected: 'false' },
  { name: 'untrusted primary string', role: 'admin', primary: 'true', expected: 'false' },
]) {
  test(`server profile exposes the trusted primary identity before loading CSS: ${name}`, async () => {
    const source = fs.readFileSync(new URL('../../app/research_web/ui/server/session.mjs', import.meta.url), 'utf8').replace(/^import .*;\n/gm, '').replace(/await import\([^)]+\);/, '');
    const documentElement = { dataset: {} };
    let primaryAtProfileLoad;
    const context = {
      window: { fetch: async () => ({ ok: true, json: async () => ({ user: { id: 'synthetic', username: 'fixture', role }, primary }) }), EventSource: class {} },
      document: { documentElement, createElement: () => ({}), body: {}, querySelector: () => null, head: { append(node) { if (node.href === '/server-static/profile.css') primaryAtProfileLoad = documentElement.dataset.rwbPrimary; } } },
      Request, URL, mountLegacyAccountMenu, mountLegacyAccountWorkspace, safeLog() {}, MutationObserver: class { observe() {} }, location: {},
    };
    await runInNewContext(`(async () => {${source}\n})()`, context);
    assert.equal(context.__RWB_ACCOUNT__.primary, expected === 'true');
    assert.equal(documentElement.dataset.rwbPrimary, expected);
    assert.equal(primaryAtProfileLoad, expected);
    assert.equal(documentElement.dataset.rwbModelPolicy, expected === 'true' ? undefined : 'official-only');
  });
}

test('server session restricts both modern and legacy openai-compatible selectors and re-enforces on disabled reset', async () => {
  const source = fs.readFileSync(new URL('../../app/research_web/ui/server/session.mjs', import.meta.url), 'utf8').replace(/^import .*;\n/gm, '').replace(/await import\([^)]+\);/, '');
  const attrs = new Map();
  let disabledSetterCalls = 0;
  let modernDisabled = false;
  const modernDenied = {
    tabIndex: 0,
    dataset: { mpProvider: 'openai-compatible' },
    get disabled() { return modernDisabled; },
    set disabled(val) { disabledSetterCalls += 1; modernDisabled = Boolean(val); },
    getAttribute: k => attrs.get(k) ?? null,
    setAttribute: (k, v) => attrs.set(k, String(v)),
  };
  const modernAllowed = { disabled: false, tabIndex: 0, dataset: { mpProvider: 'deepseek-official' } };
  const legacyDenied = { disabled: false };
  let observerCallback = null;
  let observedOptions = null;
  const selectorMap = {
    '#settings-form [name="provider"] option[value="openai-compatible"], [data-mp-provider="openai-compatible"]': [legacyDenied, modernDenied],
  };
  const context = {
    window: {
      fetch: async () => ({ ok: true, json: async () => ({ user: { id: 'u1', username: 'bob', role: 'user' }, primary: false }) }),
      EventSource: class {},
    },
    document: {
      documentElement: { dataset: {} },
      createElement: () => ({}),
      body: {},
      head: { append() {} },
      querySelector: () => null,
      querySelectorAll: selector => selectorMap[selector] || [],
    },
    Request, URL, mountLegacyAccountMenu, mountLegacyAccountWorkspace, safeLog() {},
    MutationObserver: class {
      constructor(cb) { observerCallback = cb; }
      observe(_target, options) { observedOptions = options; }
    },
    location: {},
  };
  await runInNewContext(`(async () => {${source}\n})()`, context);
  assert.equal(legacyDenied.disabled, true);
  assert.equal(modernDenied.disabled, true);
  assert.equal(attrs.get('aria-hidden'), 'true');
  assert.equal(modernDenied.tabIndex, -1);
  assert.equal(modernAllowed.disabled, false);
  assert.equal(observedOptions.childList, true);
  assert.equal(observedOptions.subtree, true);
  assert.equal(observedOptions.attributes, true);
  assert.deepEqual(Array.from(observedOptions.attributeFilter), ['disabled']);

  // Loop guard: calling observer again while disabled is true does not mutate disabled
  const callsAfterBoot = disabledSetterCalls;
  observerCallback();
  assert.equal(disabledSetterCalls, callsAfterBoot);

  // Simulate model-settings.mjs sync() clearing disabled while picker is open
  modernDisabled = false;
  observerCallback();
  assert.equal(modernDenied.disabled, true);
  assert.equal(disabledSetterCalls, callsAfterBoot + 1);
});

test('server session prefixes fetch, EventSource, stylesheets, and 401 redirects when mounted under a subpath', async () => {
  const source = fs.readFileSync(new URL('../../app/research_web/ui/server/session.mjs', import.meta.url), 'utf8').replace(/^import .*;\n/gm, '').replace(/await import\([^)]+\);/, '');
  const userId = '22222222-2222-4222-8222-222222222222';
  const sent = [];
  const styles = [];
  const redirects = [];
  const window = {
    fetch: async input => {
      const url = input instanceof Request ? input.url : String(input);
      if (url === '/rwb/api/server/me') {
        return { ok: true, json: async () => ({ user: { id: userId, username: 'alice', role: 'user' } }) };
      }
      sent.push(input);
      if (url.includes('expired')) return { status: 401 };
      return { status: 200 };
    },
    EventSource: class { constructor(url) { this.url = url; } },
  };
  const context = {
    window,
    Request,
    URL,
    mountLegacyAccountMenu,
    mountLegacyAccountWorkspace,
    safeLog() {},
    MutationObserver: class { observe() {} },
    location: {
      href: 'https://www.example.com/rwb/',
      origin: 'https://www.example.com',
      replace(url) { redirects.push(url); },
    },
    document: {
      documentElement: { dataset: {} },
      createElement: () => ({ style: {}, setAttribute() {} }),
      body: { append() {} },
      head: { append(node) { styles.push(node.href); } },
      querySelector: sel => (sel === 'meta[name="rwb-base-path"]' ? { getAttribute: () => '/rwb' } : null),
    },
  };
  await runInNewContext(`(async () => {${source}\n})()`, context);
  assert.equal(context.__RWB_BASE_PATH__, '/rwb');
  assert.deepEqual(styles, [
    '/rwb/server-static/profile.css',
    '/rwb/server-static/account-menu.css',
    '/rwb/server-static/account-workspace.css',
  ]);
  await window.fetch('/api/research/sessions');
  assert.equal(sent[0].url, 'https://www.example.com/rwb/api/research/sessions');
  assert.equal(sent[0].headers.get('X-RWB-Page-User'), userId);
  await window.fetch('/api/research/expired');
  assert.deepEqual(redirects, ['/rwb/auth']);
  const events = new window.EventSource('/api/research/sessions/1/events');
  const eventUrl = new URL(events.url);
  assert.equal(eventUrl.pathname, '/rwb/api/research/sessions/1/events');
  assert.equal(eventUrl.searchParams.get('rwb_user'), userId);
});
