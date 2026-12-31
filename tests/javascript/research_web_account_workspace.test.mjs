import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseRoute, legacyRouteTarget } from '../../app/research_web/ui/core.mjs';
import { renderSettingsPage, resolveSettingsSection } from '../../app/research_web/ui/settings.mjs';
import { renderAccountMenu } from '../../app/research_web/ui/server/account-menu.mjs';
import { createAccountAPI, legacyAccountTarget } from '../../app/research_web/ui/server/account-api.mjs';
import { createAccountWorkspace, renderAccountProfile, userActions } from '../../app/research_web/ui/server/account-workspace.mjs';

test('identity header opens account workspace and settings has only admin user management', () => {
  const admin = { username:'admin', role:'admin' };
  const menu = renderAccountMenu(admin);
  assert.match(menu, /class="account-identity[^\"]*"[^>]*href="#\/account"/);
  assert.doesNotMatch(menu, /<span>我的账号<\/span>|href="\/account"/);
  assert.equal(parseRoute('#/account').page, 'account');
  assert.equal(legacyRouteTarget('#/settings/account'), '#/account');
  assert.equal(parseRoute('#/settings/users').settingsSection, 'users');
  assert.match(renderSettingsPage({account:admin}), /href="#\/settings\/users"/);
  for (const account of [null, {username:'reader',role:'user'}]) {
    const html = renderSettingsPage({account,route:{settingsSection:'users'}});
    assert.doesNotMatch(html, /data-account-management-slot|href="#\/settings\/users"/);
    assert.equal(resolveSettingsSection({settingsSection:'users'}, [], account), 'general');
  }
});

test('profile escapes identity and does not invent usage; compatibility enters the app', () => {
  const html=renderAccountProfile({username:'<img src=x>',role:'user'});
  assert.ok(html.includes('&lt;img src=x&gt;'));
  assert.ok(!html.includes('settings-navigation'));
  assert.ok(!html.includes('Token'));
  assert.equal(legacyAccountTarget('/account'),'/#/account');
  assert.equal(legacyAccountTarget('/auth'),null);
  assert.equal(legacyAccountTarget('/','#/settings/account'),'/#/account');
  assert.deepEqual(userActions({id:'primary'},{id:'me'},'primary'),{reset:true,toggle:false,stop:false});
  assert.deepEqual(userActions({id:'me'},{id:'me'},'primary'),{reset:true,toggle:false,stop:true});
});

test('API preserves cookie/body binding; expired/non-JSON errors never leak responses', async () => {
  const sent=[],redirects=[],logs=[];
  const request=createAccountAPI({fetcher:async(...args)=>{sent.push(args);return {ok:true,status:201,json:async()=>({ok:true})};},logger:(...args)=>logs.push(args)});
  await request('users','POST',{username:'sample',password:'fake-test-only'});
  assert.equal(sent[0][1].credentials,'same-origin');
  assert.deepEqual(JSON.parse(sent[0][1].body),{username:'sample',password:'fake-test-only'});
  const expired=createAccountAPI({fetcher:async()=>({ok:false,status:401,json:async()=>{throw Error('secret-response');}}),redirect:url=>redirects.push(url),logger:(...args)=>logs.push(args)});
  await assert.rejects(expired('users'),error=>error.code==='login_required');
  assert.deepEqual(redirects,['/auth']);
  const forbidden=createAccountAPI({fetcher:async()=>({ok:false,status:403,json:async()=>({error:{code:'private-response'}})}),logger:(...args)=>logs.push(args)});
  await assert.rejects(forbidden('users'),error=>error.code==='forbidden');
  assert.ok(!JSON.stringify(logs).includes('secret-response')&&!JSON.stringify(logs).includes('fake-test-only'));
});

test('login rejection remains on login; network timeout is bounded and not automatically retried', async () => {
  const redirects=[];let calls=0;
  const request=createAccountAPI({fetcher:async()=>({ok:false,status:401,json:async()=>({error:{code:'invalid_credentials'}})}),redirect:url=>redirects.push(url)});
  await assert.rejects(request('login','POST',{}),error=>error.code==='invalid_credentials');
  assert.deepEqual(redirects,[]);
  const timeout=createAccountAPI({timeout:5,fetcher:async(url,options)=>{calls++;return new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(Error('aborted'))));}});
  await assert.rejects(timeout('users'),error=>error.code==='account_network_failed');
  assert.equal(calls,1);
});

function deferredWorkspace(role='admin') {
  const pending=[],events={},panels=[];
  const slot={contains:panel=>slot.panel===panel,replaceChildren:panel=>{slot.panel=panel;}};
  const root={querySelector:()=>slot,addEventListener(){}};
  const document={createElement(){const status={textContent:'',setAttribute(){}};const list={innerHTML:''};const panel={status,list,querySelector:s=>s==='[data-user-message]'?status:s==='[data-user-list]'?list:null,querySelectorAll:()=>[],replaceChildren(){},contains:()=>false};panels.push(panel);return panel;},addEventListener(){},activeElement:null,body:{}};
  const window={location:{hash:'#/settings/users'},addEventListener:(name,fn)=>{events[name]=fn;}};
  const controller=createAccountWorkspace({root,user:{id:'admin',role},document,window,fetcher:()=>new Promise(resolve=>pending.push(resolve))});
  return {controller,pending,events,panels,window};
}
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const response=()=>({ok:true,status:200,json:async()=>({items:[{id:'admin',username:'admin',role:'admin',enabled:true}],primary_user_id:'admin'})});
test('leaving and returning during initial load reloads the new panel and ignores stale response', async () => {
  const f=deferredWorkspace();f.controller.sync();assert.equal(f.pending.length,1);
  f.window.location.hash='#/account';f.events.hashchange();f.window.location.hash='#/settings/users';f.controller.sync();
  assert.equal(f.panels.length,2);f.pending.shift()(response());await flush();assert.equal(f.pending.length,1);
  assert.equal(f.panels[1].list.innerHTML,'');f.pending.shift()(response());await flush();
  assert.ok(f.panels[1].list.innerHTML.includes('admin'));assert.equal(f.panels[1].status.textContent,'');
});
test('ordinary users never mount management DOM or fetch user data', () => {
  const f=deferredWorkspace('user');f.controller.sync();assert.equal(f.panels.length,0);assert.equal(f.pending.length,0);
});
test('missing primary identity fails closed rather than exposing unknown stop controls', async () => {
  const f=deferredWorkspace();f.controller.sync();f.pending.shift()({ok:true,status:200,json:async()=>({items:[{id:'primary',username:'admin',role:'admin',enabled:true}]})});await flush();
  assert.equal(f.panels[0].list.innerHTML,'');assert.match(f.panels[0].status.textContent,/返回异常/);
});

test('AccountHistoryWorkspace wires VirtualList (passthrough <= 80 items, windowed > 80 items)', async (t) => {
  const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
  const shellEntry = path.join(rootDir, 'app/research_web/ui/shell-dist/shell.js');
  if (!fs.existsSync(shellEntry)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${shellEntry}`);
    }
    t.skip('shell-dist/shell.js is not built');
    return;
  }

  const REACT_ELEMENT_TYPE = Symbol.for('react.transitional.element');
  const h = (type, props, ...children) => {
    const p = props ? { ...props } : {};
    if (children.length === 1) p.children = children[0];
    else if (children.length > 1) p.children = children;
    return { $$typeof: REACT_ELEMENT_TYPE, type, key: p.key ?? null, props: p };
  };

  class MiniNode {
    constructor(nodeType, nodeName, doc) {
      this.nodeType = nodeType;
      this.nodeName = nodeName;
      this.ownerDocument = doc;
      this.parentNode = null;
      this.childNodes = [];
    }
    get firstChild() { return this.childNodes[0] ?? null; }
    get nextSibling() {
      const i = this.parentNode?.childNodes.indexOf(this) ?? -1;
      return i >= 0 ? this.parentNode.childNodes[i + 1] ?? null : null;
    }
    appendChild(c) { return this.insertBefore(c, null); }
    insertBefore(c, ref) {
      if (c.nodeType === 11) {
        for (const item of [...c.childNodes]) this.insertBefore(item, ref);
        return c;
      }
      if (c.parentNode) c.parentNode.removeChild(c);
      c.parentNode = this;
      if (!ref) this.childNodes.push(c);
      else {
        const i = this.childNodes.indexOf(ref);
        if (i === -1) this.childNodes.push(c);
        else this.childNodes.splice(i, 0, c);
      }
      return c;
    }
    removeChild(c) {
      const i = this.childNodes.indexOf(c);
      if (i !== -1) { this.childNodes.splice(i, 1); c.parentNode = null; }
      return c;
    }
    addEventListener() {}
    removeEventListener() {}
    get textContent() {
      if (this.nodeType === 3 || this.nodeType === 8) return this._d;
      return this.childNodes.map((c) => c.textContent).join('');
    }
    set textContent(v) {
      if (this.nodeType === 3 || this.nodeType === 8) { this._d = String(v ?? ''); return; }
      for (const c of [...this.childNodes]) this.removeChild(c);
      if (v !== undefined && v !== null && v !== '') this.appendChild(new MiniText(String(v), this.ownerDocument));
    }
  }
  class MiniText extends MiniNode {
    constructor(d, doc) { super(3, '#text', doc); this._d = String(d ?? ''); }
    get nodeValue() { return this._d; }
    set nodeValue(v) { this._d = String(v ?? ''); }
    get data() { return this._d; }
    set data(v) { this._d = String(v ?? ''); }
  }
  class MiniComment extends MiniNode {
    constructor(d, doc) { super(8, '#comment', doc); this._d = String(d ?? ''); }
  }
  class MiniElement extends MiniNode {
    constructor(tag, doc) {
      super(1, tag.toUpperCase(), doc);
      this.tagName = tag.toUpperCase();
      this.attributes = new Map();
      this.style = {};
      this.dataset = {};
      this.disabled = false;
      this.checked = false;
      this._value = '';
      this.clientHeight = 640;
      this.scrollTop = 0;
    }
    get type() { return this.getAttribute('type') || ''; }
    set type(v) { this.setAttribute('type', v); }
    get value() { return this._value; }
    set value(v) { this._value = String(v ?? ''); }
    get options() { return []; }
    focus() {}
    querySelectorAll() { return []; }
    querySelector() { return null; }
    setAttribute(k, v) {
      const str = v === undefined ? '' : String(v);
      this.attributes.set(k, str);
      if (k === 'disabled') this.disabled = true;
      if (k === 'value') this._value = str;
    }
    getAttribute(k) { return this.attributes.has(k) ? this.attributes.get(k) : null; }
    removeAttribute(k) {
      this.attributes.delete(k);
      if (k === 'disabled') this.disabled = false;
    }
    hasAttribute(k) { return this.attributes.has(k); }
    findByAttr(attr) {
      const out = [];
      const walk = (n) => {
        for (const c of n.childNodes) {
          if (c.nodeType === 1) {
            if (c.hasAttribute(attr)) out.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return out;
    }
  }
  class MiniDoc extends MiniNode {
    constructor() {
      super(9, '#document', null);
      this.ownerDocument = this;
      this.documentElement = new MiniElement('html', this);
      this.body = new MiniElement('body', this);
      this.documentElement.appendChild(this.body);
      this.appendChild(this.documentElement);
    }
    createElement(tag) { return new MiniElement(tag, this); }
    createElementNS(_ns, tag) { return new MiniElement(tag, this); }
    createTextNode(d) { return new MiniText(d, this); }
    createComment(d) { return new MiniComment(d, this); }
    createDocumentFragment() { return new MiniNode(11, '#document-fragment', this); }
  }

  const doc = new MiniDoc();
  const win = {
    document: doc,
    Node: MiniNode,
    Element: MiniElement,
    HTMLElement: MiniElement,
    HTMLInputElement: MiniElement,
    HTMLButtonElement: MiniElement,
    HTMLIFrameElement: MiniElement,
    Text: MiniText,
    Comment: MiniComment,
    requestAnimationFrame: (fn) => setTimeout(() => fn(Date.now()), 0),
    cancelAnimationFrame: (id) => clearTimeout(id),
    addEventListener() {},
    removeEventListener() {},
  };
  const keys = Object.keys(win);
  const prev = new Map(keys.map((k) => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
  const prevWindow = Object.getOwnPropertyDescriptor(globalThis, 'window');
  Object.defineProperty(globalThis, 'window', { configurable: true, writable: true, value: win });
  for (const k of keys) {
    Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: win[k] });
  }
  const wait = async () => {
    for (let i = 0; i < 6; i += 1) await new Promise((r) => setTimeout(r, 0));
  };
  const makeSessions = (n) => Array.from({ length: n }, (_, i) => ({
    id: `sess-${i + 1}`,
    title: `深度研究会话 #${i + 1}`,
    mode: 'qa',
    status: 'completed',
    statusLabel: '已完成',
    updatedAtLabel: '2026-12-30',
    href: `#/fingpt?session=sess-${i + 1}`,
  }));

  let handle = null;
  try {
    const shell = await import(`${pathToFileURL(shellEntry).href}?acct_vl=${Date.now()}`);
    const container = doc.createElement('div');
    doc.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'acct-virtual-list' });
    await wait();

    // 1. Small list (10 items <= 80 threshold): passthrough mode
    handle.render({
      children: h(shell.AccountHistoryWorkspace, {
        section: 'history',
        history: { view: 'active', sessions: makeSessions(10), activeCount: 10, deletedCount: 0, filterQuery: '' },
      }),
    });
    await wait();
    const smallList = container.findByAttr('data-virtual-list')[0];
    assert.ok(smallList, 'History list must render VirtualList host');
    assert.equal(smallList.getAttribute('data-virtual-list'), 'passthrough');
    assert.equal(smallList.getAttribute('data-virtual-total'), '10');
    assert.equal(smallList.getAttribute('data-virtual-rendered'), '10');

    // 2. Large list (100 items > 80 threshold): virtualized window mode
    handle.render({
      children: h(shell.AccountHistoryWorkspace, {
        section: 'history',
        history: { view: 'active', sessions: makeSessions(100), activeCount: 100, deletedCount: 0, filterQuery: '' },
      }),
    });
    await wait();
    const bigList = container.findByAttr('data-virtual-list')[0];
    assert.ok(bigList, 'Large history list must render VirtualList host');
    assert.equal(bigList.getAttribute('data-virtual-list'), 'virtualized');
    assert.equal(bigList.getAttribute('data-virtual-total'), '100');
    const rendered = Number(bigList.getAttribute('data-virtual-rendered'));
    assert.ok(rendered > 0 && rendered < 100, `Expected windowed rendered count < 100, got ${rendered}`);
  } finally {
    handle?.dispose?.();
    await wait();
    if (prevWindow) Object.defineProperty(globalThis, 'window', prevWindow);
    else delete globalThis.window;
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});
