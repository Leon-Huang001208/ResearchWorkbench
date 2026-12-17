import assert from 'node:assert/strict';
import { notifySessionInvalidated } from '../../app/research_web/ui/server/account-api.mjs';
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
  await assert.rejects(window.fetch('/api/server/me/valuation/shared?symbol=600000.SH'), /valuation_session_missing/);
  assert.equal(sent.length, 0);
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
    assert.equal(documentElement.dataset.rwbModelPolicy, undefined);
  });
}

test('server session opens per-user model settings without forcing openai-compatible disabled', async () => {
  const source = fs.readFileSync(new URL('../../app/research_web/ui/server/session.mjs', import.meta.url), 'utf8').replace(/^import .*;\n/gm, '').replace(/await import\([^)]+\);/, '');
  const modernOption = { disabled: false, tabIndex: 0, dataset: { mpProvider: 'openai-compatible' } };
  const legacyOption = { disabled: false };
  const context = {
    window: {
      fetch: async () => ({ ok: true, json: async () => ({ user: { id: 'u1', username: 'bob', role: 'user' }, primary: false }) }),
      EventSource: class {},
    },
    document: {
      documentElement: { dataset: { rwbModelPolicy: 'official-only' } },
      createElement: () => ({}),
      body: {},
      head: { append() {} },
      querySelector: () => null,
      querySelectorAll: () => [legacyOption, modernOption],
    },
    Request, URL, mountLegacyAccountMenu, mountLegacyAccountWorkspace, safeLog() {},
    MutationObserver: class { observe() {} },
    location: {},
  };
  await runInNewContext(`(async () => {${source}\n})()`, context);
  assert.equal(context.document.documentElement.dataset.rwbModelPolicy, undefined);
  assert.equal(legacyOption.disabled, false);
  assert.equal(modernOption.disabled, false);
  assert.equal(modernOption.tabIndex, 0);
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
        return { ok: true, json: async () => ({ valuation_session: 'a'.repeat(64), user: { id: userId, username: 'alice', role: 'user' } }) };
      }
      sent.push(input);
      if (url.includes('expired')) return { status: 401, ok: false };
      return { status: 200, ok: true };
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
  assert.equal(sent[0].headers.has('X-RWB-Valuation-Session'), false);
  for (const path of ['/api/server/me/valuation/shared?symbol=600000.SH', '/rwb/api/server/me/valuation/personal']) {
    await window.fetch(path, { headers: { 'X-RWB-Valuation-Session': 'forged' } });
    assert.equal(sent.at(-1).headers.get('X-RWB-Valuation-Session'), 'a'.repeat(64));
    assert.equal(sent.at(-1).headers.get('X-RWB-Page-User'), userId);
  }
  for (const [bridgePath, method] of [
    ['/api/server/data-bridge/self-update', 'POST'],
    ['/rwb/api/server/data-bridge/preferences', 'PUT'],
  ]) {
    await window.fetch(bridgePath, { method });
    assert.equal(sent.at(-1).headers.get('X-RWB-Page-User'), userId);
    assert.equal(sent.at(-1).headers.has('X-RWB-Valuation-Session'), false);
  }
  assert.equal(JSON.stringify(context.__RWB_ACCOUNT__).includes('a'.repeat(64)), false);
  const messages = [];
  context.notifySessionInvalidated = notifySessionInvalidated;
  window.BroadcastChannel = class {
    constructor(name) { assert.equal(name, 'rwb-session/rwb'); }
    postMessage(value) { messages.push(value); }
    close() {}
  };
  context.Event = Event;
  window.dispatchEvent = event => messages.push(event.type);
  const path = '/api/server/me/mcp-tokens/example';
  await window.fetch(path);
  await window.fetch(`${path}-expired`, { method: 'DELETE' });
  await window.fetch(`https://other.invalid${path}`, { method: 'DELETE' });
  await window.fetch(new Request(`https://www.example.com${path}`, { method: 'DELETE' }), { method: 'GET' });
  assert.deepEqual(messages, []);
  await window.fetch(path, { method: 'DELETE' });
  assert.deepEqual(messages.splice(0), ['rwb-session-invalidated', 'invalidate']);
  await window.fetch(new Request(`https://www.example.com/rwb${path}`, { method: 'DELETE' }));
  assert.deepEqual(messages.splice(0), ['rwb-session-invalidated', 'invalidate']);
  await window.fetch('/api/server/logout', { method: 'POST' });
  assert.deepEqual(messages, ['rwb-session-invalidated', 'invalidate']);
});
