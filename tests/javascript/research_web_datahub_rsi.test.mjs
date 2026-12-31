import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');
const SHELL_DIST_ENTRY = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');
const RSI_PANEL_TSX = path.join(
  ROOT,
  'app/research_web/ui_frontend/src/datahub-center/RsiEvolutionPanel.tsx',
);
const DATAHUB_CENTER_TSX = path.join(
  ROOT,
  'app/research_web/ui_frontend/src/datahub-center/DataHubCenterWorkspace.tsx',
);
const DATAHUB_CENTER_CSS = path.join(
  ROOT,
  'app/research_web/ui_frontend/src/styles/datahub-center.css',
);

function createDomShim() {
  const listeners = Symbol('listeners');
  const parseSel = (sel) => {
    const tokens = sel.trim().split(/\s+/).filter(Boolean);
    const matchSimple = (el, partSel) => {
      if (!el || el.nodeType !== 1) return false;
      const parts = partSel.match(/(\[[^\]]+\]|#[a-zA-Z0-9_-]+|\.[a-zA-Z0-9_-]+|[a-zA-Z0-9_-]+)/g);
      if (!parts) return false;
      return parts.every((p) => {
        if (p.startsWith('#')) return el.getAttribute('id') === p.slice(1);
        if (p.startsWith('.')) return (el.getAttribute('class') || '').split(/\s+/).includes(p.slice(1));
        if (p.startsWith('[')) {
          const inner = p.slice(1, -1);
          const eq = inner.indexOf('=');
          if (eq === -1) return el.hasAttribute(inner);
          return (
            el.getAttribute(inner.slice(0, eq).trim()) ===
            inner.slice(eq + 1).trim().replace(/^['"]|['"]$/g, '')
          );
        }
        return el.tagName.toLowerCase() === p.toLowerCase();
      });
    };
    return (el) => {
      if (!matchSimple(el, tokens[tokens.length - 1])) return false;
      let curr = el;
      for (let i = tokens.length - 2; i >= 0; i -= 1) {
        let anc = curr.parentNode;
        while (anc && !matchSimple(anc, tokens[i])) anc = anc.parentNode;
        if (!anc) return false;
        curr = anc;
      }
      return true;
    };
  };

  class DomNode {
    constructor(nodeType, nodeName, ownerDocument) {
      this.nodeType = nodeType;
      this.nodeName = nodeName;
      this.ownerDocument = ownerDocument;
      this.parentNode = null;
      this.childNodes = [];
      this[listeners] = new Map();
    }
    get firstChild() {
      return this.childNodes[0] ?? null;
    }
    get nextSibling() {
      const i = this.parentNode?.childNodes.indexOf(this) ?? -1;
      return i >= 0 ? (this.parentNode.childNodes[i + 1] ?? null) : null;
    }
    get isConnected() {
      let c = this;
      while (c) {
        if (c === this.ownerDocument || c === this.ownerDocument?.documentElement) return true;
        c = c.parentNode;
      }
      return false;
    }
    appendChild(child) {
      return this.insertBefore(child, null);
    }
    insertBefore(child, ref) {
      if (child.nodeType === 11) {
        for (const item of [...child.childNodes]) this.insertBefore(item, ref);
        return child;
      }
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      if (!ref) this.childNodes.push(child);
      else {
        const i = this.childNodes.indexOf(ref);
        if (i === -1) this.childNodes.push(child);
        else this.childNodes.splice(i, 0, child);
      }
      return child;
    }
    removeChild(child) {
      const i = this.childNodes.indexOf(child);
      if (i !== -1) {
        this.childNodes.splice(i, 1);
        child.parentNode = null;
      }
      return child;
    }
    addEventListener(type, fn, opts) {
      const cap = typeof opts === 'boolean' ? opts : Boolean(opts?.capture);
      const key = `${type}:${cap ? 'cap' : 'bub'}`;
      if (!this[listeners].has(key)) this[listeners].set(key, []);
      this[listeners].get(key).push(fn);
    }
    removeEventListener(type, fn, opts) {
      const cap = typeof opts === 'boolean' ? opts : Boolean(opts?.capture);
      const list = this[listeners].get(`${type}:${cap ? 'cap' : 'bub'}`);
      if (!list) return;
      const i = list.indexOf(fn);
      if (i !== -1) list.splice(i, 1);
    }
    dispatchEvent(ev) {
      ev.target = ev.target || this;
      const pathNodes = [];
      let curr = this;
      while (curr) {
        pathNodes.push(curr);
        curr = curr.parentNode;
      }
      for (let i = pathNodes.length - 1; i >= 0; i -= 1) {
        ev.currentTarget = pathNodes[i];
        for (const fn of [...(pathNodes[i][listeners]?.get(`${ev.type}:cap`) || [])]) {
          fn.call(pathNodes[i], ev);
        }
        if (ev.cancelBubble) return true;
      }
      for (let i = 0; i < pathNodes.length; i += 1) {
        if (i > 0 && !ev.bubbles) break;
        ev.currentTarget = pathNodes[i];
        for (const fn of [...(pathNodes[i][listeners]?.get(`${ev.type}:bub`) || [])]) {
          fn.call(pathNodes[i], ev);
        }
        if (ev.cancelBubble) break;
      }
      return true;
    }
    get textContent() {
      if (this.nodeType === 3 || this.nodeType === 8) return this._data;
      return this.childNodes.map((c) => c.textContent).join('');
    }
    set textContent(v) {
      if (this.nodeType === 3 || this.nodeType === 8) {
        this._data = String(v ?? '');
        return;
      }
      for (const c of [...this.childNodes]) this.removeChild(c);
      if (v !== undefined && v !== null && v !== '') {
        this.appendChild(new DomText(String(v), this.ownerDocument));
      }
    }
  }

  class DomText extends DomNode {
    constructor(data, doc) {
      super(3, '#text', doc);
      this._data = String(data ?? '');
    }
    get nodeValue() {
      return this._data;
    }
    set nodeValue(v) {
      this._data = String(v ?? '');
    }
    get data() {
      return this._data;
    }
    set data(v) {
      this._data = String(v ?? '');
    }
  }

  class DomComment extends DomNode {
    constructor(data, doc) {
      super(8, '#comment', doc);
      this._data = String(data ?? '');
    }
  }

  class DomElement extends DomNode {
    constructor(tag, doc) {
      super(1, tag.toUpperCase(), doc);
      this.tagName = tag.toUpperCase();
      this.attributes = new Map();
      this.style = {};
      this.dataset = {};
      this.disabled = false;
      this.checked = false;
      this._value = '';
    }
    get type() {
      return this.getAttribute('type') || '';
    }
    set type(v) {
      this.setAttribute('type', v);
    }
    get value() {
      return this._value;
    }
    set value(v) {
      const str = String(v ?? '');
      this._value = str;
      this.attributes.set('value', str);
    }
    focus() {}
    setAttribute(name, val) {
      const str = val === undefined ? '' : String(val);
      this.attributes.set(name, str);
      if (name === 'disabled') this.disabled = true;
      if (name === 'value') this._value = str;
    }
    getAttribute(name) {
      return this.attributes.has(name) ? this.attributes.get(name) : null;
    }
    removeAttribute(name) {
      this.attributes.delete(name);
      if (name === 'disabled') this.disabled = false;
    }
    hasAttribute(name) {
      return this.attributes.has(name);
    }
    querySelectorAll(sel) {
      const pred = parseSel(sel);
      const out = [];
      const walk = (n) => {
        for (const c of n.childNodes) {
          if (c.nodeType === 1) {
            if (pred(c)) out.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return out;
    }
    querySelector(sel) {
      return this.querySelectorAll(sel)[0] ?? null;
    }
  }

  class DomDocument extends DomNode {
    constructor() {
      super(9, '#document', null);
      this.ownerDocument = this;
      this.documentElement = new DomElement('html', this);
      this.head = new DomElement('head', this);
      this.body = new DomElement('body', this);
      this.documentElement.appendChild(this.head);
      this.documentElement.appendChild(this.body);
      this.appendChild(this.documentElement);
    }
    createElement(tag) {
      return new DomElement(tag, this);
    }
    createElementNS(_ns, tag) {
      return new DomElement(tag, this);
    }
    createTextNode(d) {
      return new DomText(d, this);
    }
    createComment(d) {
      return new DomComment(d, this);
    }
    createDocumentFragment() {
      return new DomNode(11, '#document-fragment', this);
    }
  }

  const documentObj = new DomDocument();
  const windowObj = {
    document: documentObj,
    navigator: { userAgent: 'node-dom-shim' },
    Node: DomNode,
    Element: DomElement,
    HTMLElement: DomElement,
    HTMLDialogElement: DomElement,
    HTMLInputElement: DomElement,
    HTMLSelectElement: DomElement,
    HTMLButtonElement: DomElement,
    HTMLIFrameElement: class HTMLIFrameElement extends DomElement {},
    Text: DomText,
    Comment: DomComment,
    Event: class {
      constructor(t, opts = {}) {
        this.type = t;
        this.bubbles = Boolean(opts.bubbles);
        this.cancelable = Boolean(opts.cancelable);
      }
      preventDefault() {}
      stopPropagation() {
        this.cancelBubble = true;
      }
    },
    MouseEvent: class {
      constructor(t, opts = {}) {
        this.type = t;
        this.bubbles = Boolean(opts.bubbles);
        this.cancelable = Boolean(opts.cancelable);
      }
      preventDefault() {}
      stopPropagation() {
        this.cancelBubble = true;
      }
    },
    requestAnimationFrame: (fn) => setTimeout(() => fn(Date.now()), 0),
    cancelAnimationFrame: (id) => clearTimeout(id),
    setTimeout,
    clearTimeout,
    addEventListener() {},
    removeEventListener() {},
  };
  windowObj.window = windowObj;
  documentObj.defaultView = windowObj;
  return { documentObj, windowObj };
}

function sampleRsiStatus() {
  return {
    total_events: 48,
    ok_count: 35,
    normalized_count: 7,
    violation_count: 4,
    runtime_error_count: 2,
    empty_count: 0,
    friction_rate: 0.125,
    active_rules_count: 1,
    pending_proposals_count: 2,
    rolled_back_count: 1,
    top_friction_tools: [
      {
        tool_name: 'equity_daily_bars',
        calls: 24,
        violations: 3,
        normalized: 5,
        runtime_errors: 1,
        empty_count: 0,
        top_error_codes: ['invalid_tool_arguments', 'extra_forbidden'],
      },
      {
        tool_name: 'macro_indicator_series',
        calls: 12,
        violations: 1,
        normalized: 2,
        runtime_errors: 1,
        empty_count: 0,
        top_error_codes: ['provider_timeout'],
      },
    ],
    recent_audits: [],
  };
}

function sampleRsiProposals() {
  return [
    {
      proposal_id: 'prop-act-01',
      fingerprint: 'fp-alias-01',
      tool_name: 'equity_daily_bars',
      kind: 'alias_mapping',
      risk_level: 'low',
      auto_eligible: true,
      status: 'active',
      title: '自动映射参数 ticker → asset',
      summary: 'FinGPT 多次传入 ticker 而非 asset，沙箱回放全部通过后已自动热更新。',
      patch: { from_field: 'ticker', to_field: 'asset' },
      evidence_count: 6,
      verification: {
        passed: true,
        summary: '字段无冲突且全部样本通过校验',
        replayed_samples: 6,
        passed_samples: 6,
      },
      created_at: '2026-12-27T10:00:00Z',
      updated_at: '2026-12-27T10:02:00Z',
      decided_by: 'rsi_engine',
      decided_at: '2026-12-27T10:02:00Z',
      rationale: '低风险参数别名自动生效',
    },
    {
      proposal_id: 'prop-med-01',
      fingerprint: 'fp-drop-01',
      tool_name: 'equity_daily_bars',
      kind: 'drop_unknown_field',
      risk_level: 'medium',
      auto_eligible: false,
      status: 'pending',
      title: '忽略多余参数 include_raw',
      summary: '外部 MCP 客户端重复携带冗余字段 include_raw 触发 extra_forbidden。',
      patch: { field: 'include_raw' },
      evidence_count: 4,
      verification: {
        passed: true,
        summary: '剥离冗余字段后全部样本合法',
        replayed_samples: 4,
        passed_samples: 4,
      },
      created_at: '2026-12-27T10:05:00Z',
      updated_at: '2026-12-27T10:05:00Z',
      decided_by: '',
      decided_at: '',
      rationale: '',
    },
    {
      proposal_id: 'prop-high-01',
      fingerprint: 'fp-route-01',
      tool_name: 'macro_indicator_series',
      kind: 'source_route_hint',
      risk_level: 'high',
      auto_eligible: false,
      status: 'verified',
      title: 'US 宏观序列切换备用数据源路由建议',
      summary: 'US 宏观查询在当前主源持续超时，建议人工核验并调整路由策略。',
      patch: { market_hint: 'US', provider: 'fred', recommendation: '优先尝试 FRED 公共源' },
      evidence_count: 3,
      verification: {
        passed: true,
        summary: '证据充分，待人工确认',
        replayed_samples: 3,
        passed_samples: 3,
      },
      created_at: '2026-12-27T10:08:00Z',
      updated_at: '2026-12-27T10:08:00Z',
      decided_by: '',
      decided_at: '',
      rationale: '',
    },
    {
      proposal_id: 'prop-rb-01',
      fingerprint: 'fp-note-01',
      tool_name: 'macro_indicator_series',
      kind: 'instruction_note',
      risk_level: 'low',
      auto_eligible: true,
      status: 'rolled_back',
      title: '增补 MCP 调用指令说明',
      summary: '提示调用方使用 ISO 日期格式。',
      patch: { error_code: 'invalid_date', note: '请使用 YYYY-MM-DD 格式' },
      evidence_count: 2,
      verification: null,
      created_at: '2026-12-27T09:00:00Z',
      updated_at: '2026-12-27T09:30:00Z',
      decided_by: 'leon',
      decided_at: '2026-12-27T09:30:00Z',
      rationale: '已有静态提示覆盖',
    },
  ];
}

test('RSI UI obeys UI_STANDARDS token rules (0 bare px > 3, 0 bare #hex/rgba, 0 status dots, 0 native confirm/prompt)', () => {
  const rsiTsx = fs.readFileSync(RSI_PANEL_TSX, 'utf8');
  const wsTsx = fs.readFileSync(DATAHUB_CENTER_TSX, 'utf8');
  const css = fs.readFileSync(DATAHUB_CENTER_CSS, 'utf8');
  const cssNoComments = css.replace(/\/\*[\s\S]*?\*\//g, '');

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  const barePx = [...cssNoComments.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)]
    .map((m) => m[0])
    .filter((v) => !allowedPx.has(v));
  assert.deepEqual(barePx, [], `datahub-center.css must not contain bare px > 3: ${barePx.join(', ')}`);

  const bareHex = cssNoComments.match(/#[0-9a-fA-F]{3,8}\b/g) || [];
  assert.deepEqual(bareHex, [], `datahub-center.css must not contain bare #hex: ${bareHex.join(', ')}`);

  const bareRgba = cssNoComments.match(/rgba?\(/gi) || [];
  assert.deepEqual(bareRgba, [], `datahub-center.css must not contain bare rgb()/rgba()`);

  assert.doesNotMatch(rsiTsx, /#[0-9a-fA-F]{3,8}\b/, 'RsiEvolutionPanel.tsx must not use bare #hex');
  assert.doesNotMatch(rsiTsx, /window\.(confirm|prompt|alert)/, 'RsiEvolutionPanel.tsx must not call window.confirm/prompt/alert');
  assert.doesNotMatch(rsiTsx, /dangerouslySetInnerHTML/, 'RsiEvolutionPanel.tsx must not use dangerouslySetInnerHTML');
  assert.doesNotMatch(rsiTsx, /status-dot|pulse-dot/, 'RsiEvolutionPanel.tsx must not render status dots');
  assert.match(rsiTsx, /X-Research-User-Action['"]?\s*:\s*['"]\?1['"]/, 'RsiEvolutionPanel.tsx must send X-Research-User-Action: ?1');
  assert.match(wsTsx, /data-datahub-toggle-rsi/, 'DataHubCenterWorkspace.tsx must expose RSI toggle button');
});

test('RSI Governance UI mounted bundle: empty state, KPIs, friction leaderboard, filters, write actions & DataHubCenterWorkspace toggle', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in clean-checkout pre-build lane');
    return;
  }

  const REACT_ELEMENT_TYPE = Symbol.for('react.transitional.element');
  const h = (type, props, ...children) => {
    const normalizedProps = props ? { ...props } : {};
    if (children.length === 1) normalizedProps.children = children[0];
    else if (children.length > 1) normalizedProps.children = children;
    return { $$typeof: REACT_ELEMENT_TYPE, type, key: normalizedProps.key ?? null, props: normalizedProps };
  };

  const { documentObj, windowObj } = createDomShim();
  const keys = [
    'window', 'document', 'Node', 'Element', 'HTMLElement', 'HTMLDialogElement',
    'HTMLInputElement', 'HTMLSelectElement', 'HTMLButtonElement', 'HTMLIFrameElement',
    'Text', 'Comment', 'Event', 'MouseEvent', 'requestAnimationFrame', 'cancelAnimationFrame',
  ];
  const prev = new Map(keys.map((k) => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
  for (const k of keys) {
    Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: windowObj[k] });
  }

  const flush = async () => {
    for (let i = 0; i < 4; i += 1) await new Promise((r) => setTimeout(r, 0));
  };

  let handle = null;
  try {
    const shell = await import(pathToFileURL(SHELL_DIST_ENTRY).href);
    assert.ok(
      typeof shell.DataHubCenterWorkspace === 'function' ||
        (typeof shell.DataHubCenterWorkspace === 'object' &&
          typeof shell.DataHubCenterWorkspace?.type === 'function'),
      'DataHubCenterWorkspace must be exported as a React component',
    );

    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'datahub-rsi-ui-test' });
    await flush();

    // 1. Empty state & DataHubCenterWorkspace toggle integration
    handle.render({
      children: h(shell.DataHubCenterWorkspace, {
        initialModule: 'overview',
        account: { id: 'u1', username: 'leon', role: 'admin', primary: true },
        disableAutoFetch: true,
        initialRsiOpen: false,
      }),
    });
    await flush();

    assert.equal(container.querySelectorAll('[data-datahub-tab]').length, 8, 'Existing 8 DataHub tabs must remain intact');
    assert.equal(container.querySelector('[data-rsi-panel]'), null, 'RSI panel should be closed initially');

    const toggleBtn = container.querySelector('[data-datahub-toggle-rsi]');
    assert.ok(toggleBtn, 'RSI toggle button must exist in DataHub Center topbar');
    toggleBtn.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();

    const emptyPanel = container.querySelector('[data-rsi-panel]');
    assert.ok(emptyPanel, 'Clicking RSI toggle must open RsiEvolutionPanel');
    assert.match(emptyPanel.textContent, /契约自进化（RSI）/);
    assert.match(
      container.querySelector('[data-rsi-friction-empty]').textContent,
      /暂无工具调用摩擦记录，FinGPT 或外部 MCP 调用 DataHub 后将自动汇总/,
    );
    assert.ok(container.querySelector('[data-rsi-proposals-empty]'));

    // Close via panel收起 button
    container.querySelector('[data-rsi-close]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.equal(container.querySelector('[data-rsi-panel]'), null, 'Close button must collapse RSI panel');

    // 2. Populated RSI state, KPI band, friction leaderboard, filter, & write actions
    const calls = [];
    const baseProposals = sampleRsiProposals();
    const mockFetch = async (url, init = {}) => {
      const parsedBody = init.body ? JSON.parse(init.body) : {};
      calls.push({
        url: String(url),
        method: init.method || 'GET',
        headers: init.headers || {},
        body: parsedBody,
      });

      if (String(url).includes('/api/research/datahub/rsi/evaluate')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({ created_count: 1, auto_activated_count: 1 }),
        };
      }
      if (String(url).includes('/proposals/prop-med-01/approve')) {
        const updated = { ...structuredClone(baseProposals[1]), status: 'active', decided_by: parsedBody.actor, rationale: parsedBody.rationale };
        return { ok: true, status: 200, json: async () => ({ proposal: updated }) };
      }
      if (String(url).includes('/proposals/prop-high-01/reject')) {
        const updated = { ...structuredClone(baseProposals[2]), status: 'rejected', decided_by: parsedBody.actor, rationale: parsedBody.rationale };
        return { ok: true, status: 200, json: async () => ({ proposal: updated }) };
      }
      if (String(url).includes('/proposals/prop-act-01/rollback')) {
        const updated = { ...structuredClone(baseProposals[0]), status: 'rolled_back', decided_by: parsedBody.actor, rationale: parsedBody.rationale };
        return { ok: true, status: 200, json: async () => ({ proposal: updated }) };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    };

    handle.render({
      children: h(shell.DataHubCenterWorkspace, {
        key: 'populated-rsi',
        initialModule: 'overview',
        account: { id: 'u1', username: 'leon', role: 'admin', primary: true },
        disableAutoFetch: true,
        initialRsiOpen: true,
        initialRsiStatus: sampleRsiStatus(),
        initialRsiProposals: baseProposals,
        fetcher: mockFetch,
      }),
    });
    await flush();

    // Header badge shows pending proposals count (2)
    const headerBadge = container.querySelector('[data-datahub-rsi-badge]');
    assert.ok(headerBadge, 'Header toggle must show compact badge when pending_proposals_count > 0');
    assert.equal(headerBadge.textContent.trim(), '2');

    // 5 KPI cards
    assert.equal(container.querySelectorAll('[data-rsi-kpi]').length, 5);
    assert.match(container.querySelector('[data-rsi-kpi="total_events"]').textContent, /48/);
    assert.match(container.querySelector('[data-rsi-kpi="normalized_count"]').textContent, /7/);
    assert.match(container.querySelector('[data-rsi-kpi="friction_rate"]').textContent, /12\.5%/);
    assert.match(container.querySelector('[data-rsi-kpi="active_rules_count"]').textContent, /1/);
    assert.match(container.querySelector('[data-rsi-kpi="pending_proposals_count"]').textContent, /2/);

    // High-friction leaderboard
    const frictionRows = container.querySelectorAll('[data-rsi-friction-row]');
    assert.equal(frictionRows.length, 2);
    assert.match(frictionRows[0].textContent, /equity_daily_bars/);
    assert.match(frictionRows[0].textContent, /invalid_tool_arguments/);

    // Proposals badges & sandbox verification text
    assert.equal(container.querySelectorAll('[data-rsi-proposal]').length, 4);
    const activeRow = container.querySelector('[data-rsi-proposal="prop-act-01"]');
    assert.match(activeRow.textContent, /参数别名/);
    assert.match(activeRow.textContent, /低风险·可自动/);
    assert.match(activeRow.textContent, /已生效/);
    assert.match(activeRow.textContent, /命中 6 次/);
    assert.match(
      container.querySelector('[data-rsi-verification="prop-act-01"]').textContent,
      /沙箱验证通过：回放 6\/6 条样本/,
    );
    const pendingRow = container.querySelector('[data-rsi-proposal="prop-med-01"]');
    assert.match(pendingRow.textContent, /忽略冗余字段/);
    assert.match(pendingRow.textContent, /中风险·需确认/);
    assert.match(pendingRow.textContent, /待审批/);

    // Segmented filter: switch to 'pending' -> 2 proposals
    const pendingRadio = container.querySelector('input[type="radio"][value="pending"]');
    assert.ok(pendingRadio, 'SegmentedControl radio for pending must exist');
    const radioPropsKey = Object.keys(pendingRadio).find((k) => k.startsWith('__reactProps'));
    pendingRadio[radioPropsKey].onChange({ target: { value: 'pending' } });
    await flush();
    assert.equal(container.querySelectorAll('[data-rsi-proposal]').length, 2);

    // Switch back to 'all' -> 4 proposals
    const allRadio = container.querySelector('input[type="radio"][value="all"]');
    const allPropsKey = Object.keys(allRadio).find((k) => k.startsWith('__reactProps'));
    allRadio[allPropsKey].onChange({ target: { value: 'all' } });
    await flush();
    assert.equal(container.querySelectorAll('[data-rsi-proposal]').length, 4);

    // 3. Evaluate action -> sends X-Research-User-Action: ?1
    container.querySelector('[data-rsi-evaluate]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    const evalCall = calls.find((c) => c.url.includes('/api/research/datahub/rsi/evaluate'));
    assert.ok(evalCall, 'Evaluate button must POST /api/research/datahub/rsi/evaluate');
    assert.equal(evalCall.method, 'POST');
    assert.equal(evalCall.headers['X-Research-User-Action'], '?1');
    assert.equal(evalCall.headers['Content-Type'], 'application/json');
    assert.equal(evalCall.body.auto_apply_low_risk, true);
    assert.equal(evalCall.body.min_occurrences, 2);
    assert.equal(evalCall.body.actor, 'leon');
    assert.match(container.querySelector('[data-rsi-notice]').textContent, /新生成 1 条提案，自动生效 1 条低风险规则/);

    // 4. Approve pending proposal -> sends X-Research-User-Action: ?1 & updates status to active
    container.querySelector('[data-rsi-approve="prop-med-01"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    const approveCall = calls.find((c) => c.url.includes('/proposals/prop-med-01/approve'));
    assert.ok(approveCall, 'Approve button must POST /proposals/prop-med-01/approve');
    assert.equal(approveCall.headers['X-Research-User-Action'], '?1');
    assert.equal(approveCall.body.actor, 'leon');
    assert.equal(container.querySelector('[data-rsi-proposal="prop-med-01"]').getAttribute('data-rsi-status'), 'active');

    // 5. Reject pending proposal -> sends X-Research-User-Action: ?1 & updates status to rejected
    container.querySelector('[data-rsi-reject="prop-high-01"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    const rejectCall = calls.find((c) => c.url.includes('/proposals/prop-high-01/reject'));
    assert.ok(rejectCall, 'Reject button must POST /proposals/prop-high-01/reject');
    assert.equal(rejectCall.headers['X-Research-User-Action'], '?1');
    assert.equal(container.querySelector('[data-rsi-proposal="prop-high-01"]').getAttribute('data-rsi-status'), 'rejected');

    // 6. Rollback active proposal -> sends X-Research-User-Action: ?1 & updates status to rolled_back
    container.querySelector('[data-rsi-rollback="prop-act-01"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    const rollbackCall = calls.find((c) => c.url.includes('/proposals/prop-act-01/rollback'));
    assert.ok(rollbackCall, 'Rollback button must POST /proposals/prop-act-01/rollback');
    assert.equal(rollbackCall.headers['X-Research-User-Action'], '?1');
    assert.equal(container.querySelector('[data-rsi-proposal="prop-act-01"]').getAttribute('data-rsi-status'), 'rolled_back');

    // Verify KPI counts updated dynamically (active_rules_count=1 from prop-med-01, pending=0)
    assert.match(container.querySelector('[data-rsi-kpi="active_rules_count"]').textContent, /1/);
    assert.match(container.querySelector('[data-rsi-kpi="pending_proposals_count"]').textContent, /0/);
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});

test('RsiEvolutionPanel: handles backend auto_activated array, single mount fetch & network rejection', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in clean-checkout pre-build lane');
    return;
  }

  const REACT_ELEMENT_TYPE = Symbol.for('react.transitional.element');
  const h = (type, props, ...children) => {
    const normalizedProps = props ? { ...props } : {};
    if (children.length === 1) normalizedProps.children = children[0];
    else if (children.length > 1) normalizedProps.children = children;
    return { $$typeof: REACT_ELEMENT_TYPE, type, key: normalizedProps.key ?? null, props: normalizedProps };
  };

  const { documentObj, windowObj } = createDomShim();
  const keys = [
    'window', 'document', 'Node', 'Element', 'HTMLElement', 'HTMLDialogElement',
    'HTMLInputElement', 'HTMLSelectElement', 'HTMLButtonElement', 'HTMLIFrameElement',
    'Text', 'Comment', 'Event', 'MouseEvent', 'requestAnimationFrame', 'cancelAnimationFrame',
  ];
  const prev = new Map(keys.map((k) => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
  for (const k of keys) {
    Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: windowObj[k] });
  }
  const flush = async () => {
    for (let i = 0; i < 4; i += 1) await new Promise((r) => setTimeout(r, 0));
  };

  let handle = null;
  let fetchProposalsCount = 0;
  let rejectNextEval = false;
  const mockFetcher = async (url, init = {}) => {
    const u = String(url);
    const method = (init.method || 'GET').toUpperCase();
    if (method === 'GET' && u.includes('/api/research/datahub/rsi/status')) {
      return { ok: true, status: 200, json: async () => sampleRsiStatus() };
    }
    if (method === 'GET' && u.includes('/api/research/datahub/rsi/proposals')) {
      fetchProposalsCount += 1;
      return { ok: true, status: 200, json: async () => ({ items: sampleRsiProposals(), count: 4 }) };
    }
    if (method === 'POST' && u.includes('/api/research/datahub/rsi/evaluate')) {
      if (rejectNextEval) {
        throw new Error('network_offline_test');
      }
      // Exact backend response shape from rsi/service.py::evaluate_cycle
      return {
        ok: true,
        status: 200,
        json: async () => ({
          created: [{ proposal_id: 'prop-new-1' }],
          updated: [],
          auto_activated: [{ proposal_id: 'prop-new-1' }, { proposal_id: 'prop-new-2' }],
          pending_review: [],
          skipped: [],
          proposals: sampleRsiProposals(),
        }),
      };
    }
    return { ok: false, status: 404, json: async () => ({}) };
  };
  try {
    const shell = await import(pathToFileURL(SHELL_DIST_ENTRY).href);
    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'datahub-rsi-ui-autofetch-test' });
    await flush();

    handle.render({
      children: h(shell.DataHubCenterWorkspace, {
        initialModule: 'overview',
        initialRsiOpen: true,
        disableAutoFetch: false,
        fetcher: mockFetcher,
        account: { id: 'u1', username: 'leon', role: 'admin', primary: true },
      }),
    });
    await flush();
    await flush();
    // Mount without pre-seeded RSI data must fetch proposals ONLY ONCE (no double-fetch loop)
    assert.equal(fetchProposalsCount, 1);

    // Click evaluate -> parses backend `auto_activated` array length (= 2) cleanly
    container.querySelector('[data-rsi-evaluate]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    await flush();
    assert.match(
      container.querySelector('[data-rsi-notice]').textContent,
      /新生成 1 条提案，自动生效 2 条低风险规则/,
    );

    // Network rejection on write action must set errorMsg cleanly without unhandled rejection
    rejectNextEval = true;
    container.querySelector('[data-rsi-evaluate]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    await flush();
    assert.match(container.querySelector('[data-rsi-error]').textContent, /network_offline_test/);
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});
