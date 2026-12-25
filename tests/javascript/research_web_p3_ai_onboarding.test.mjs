import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');
const SHELL_DIST_ENTRY = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');
const ONBOARDING_TSX = path.join(
  ROOT,
  'app/research_web/ui_frontend/src/datahub-center/OnboardingWorkspacePanel.tsx',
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
          return el.getAttribute(inner.slice(0, eq).trim()) === inner.slice(eq + 1).trim().replace(/^['"]|['"]$/g, '');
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
    get firstChild() { return this.childNodes[0] ?? null; }
    get nextSibling() {
      const i = this.parentNode?.childNodes.indexOf(this) ?? -1;
      return i >= 0 ? this.parentNode.childNodes[i + 1] ?? null : null;
    }
    get isConnected() {
      let c = this;
      while (c) {
        if (c === this.ownerDocument || c === this.ownerDocument?.documentElement) return true;
        c = c.parentNode;
      }
      return false;
    }
    appendChild(child) { return this.insertBefore(child, null); }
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
        for (const fn of [...(pathNodes[i][listeners]?.get(`${ev.type}:cap`) || [])]) fn.call(pathNodes[i], ev);
        if (ev.cancelBubble) return true;
      }
      for (let i = 0; i < pathNodes.length; i += 1) {
        if (i > 0 && !ev.bubbles) break;
        ev.currentTarget = pathNodes[i];
        for (const fn of [...(pathNodes[i][listeners]?.get(`${ev.type}:bub`) || [])]) fn.call(pathNodes[i], ev);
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
      if (v !== undefined && v !== null && v !== '') this.appendChild(new DomText(String(v), this.ownerDocument));
    }
  }
  class DomText extends DomNode {
    constructor(data, doc) { super(3, '#text', doc); this._data = String(data ?? ''); }
    get nodeValue() { return this._data; }
    set nodeValue(v) { this._data = String(v ?? ''); }
    get data() { return this._data; }
    set data(v) { this._data = String(v ?? ''); }
  }
  class DomComment extends DomNode {
    constructor(data, doc) { super(8, '#comment', doc); this._data = String(data ?? ''); }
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
    get type() { return this.getAttribute('type') || ''; }
    set type(v) { this.setAttribute('type', v); }
    get value() { return this._value; }
    set value(v) { this._value = String(v ?? ''); }
    focus() {}
    setAttribute(name, val) {
      const str = val === undefined ? '' : String(val);
      this.attributes.set(name, str);
      if (name === 'disabled') this.disabled = true;
      if (name === 'value') this._value = str;
    }
    getAttribute(name) { return this.attributes.has(name) ? this.attributes.get(name) : null; }
    removeAttribute(name) {
      this.attributes.delete(name);
      if (name === 'disabled') this.disabled = false;
    }
    hasAttribute(name) { return this.attributes.has(name); }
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
    querySelector(sel) { return this.querySelectorAll(sel)[0] ?? null; }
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
    createElement(tag) { return new DomElement(tag, this); }
    createElementNS(_ns, tag) { return new DomElement(tag, this); }
    createTextNode(d) { return new DomText(d, this); }
    createComment(d) { return new DomComment(d, this); }
    createDocumentFragment() { return new DomNode(11, '#document-fragment', this); }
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
      stopPropagation() { this.cancelBubble = true; }
    },
    MouseEvent: class {
      constructor(t, opts = {}) {
        this.type = t;
        this.bubbles = Boolean(opts.bubbles);
        this.cancelable = Boolean(opts.cancelable);
      }
      preventDefault() {}
      stopPropagation() { this.cancelBubble = true; }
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

function sampleTasks() {
  return [
    {
      task_id: 'onb-demo-01',
      source_id: 'copper_vendor',
      display_name: 'Copper Research Feed',
      state: 'verified_l4',
      created_at: '2026-12-25T10:00:00Z',
      updated_at: '2026-12-25T10:15:00Z',
      triage: {
        verdict: 'partial_pause_decision_queue',
        auto_proceed_allowed: false,
        summary: '局部等待决策：1 项免费能力已验证，1 项付费能力待决。',
        proceedable_capabilities: ['equity.daily_bar'],
        paused_capabilities: ['equity.minute_bar'],
        blocked_capabilities: [],
      },
      doc_spec: {
        doc_url: 'https://docs.copper.example/v2/daily',
        doc_version: '2026.12',
        endpoint: '/v2/equities/daily_bars',
        method: 'GET',
        pagination: 'cursor',
        security_flags: ['untrusted_doc_directive_neutralized:auto-promote'],
      },
      mappings: [
        {
          source_field: 'vol',
          canonical_field: 'volume',
          status: 'conversion_required',
          source_unit: 'lot',
          target_unit: 'share',
          scale_factor: 100,
          retain_raw_value: true,
          confidence: 0.92,
          rationale: '手转股 ×100，保留原值',
          provenance: {
            doc_url: 'https://docs.copper.example/v2/daily',
            section: 'fields.volume',
            extracted_at: '2026-12-25T10:05:00Z',
            excerpt_hash: 'abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789',
          },
        },
      ],
      equivalence: {
        capability_id: 'equity.daily_bar',
        sample_count: 5,
        field_match_rate: 1.0,
        numeric_match_rate: 1.0,
        passed: true,
        matched_fields: ['symbol', 'trade_date', 'close', 'volume'],
        missing_fields: [],
        unit_scale_mismatches: [],
        pit_gaps: [],
        summary: '金标核验通过：字段匹配率 100.0%',
      },
      implementation_plan: {
        tier: 'declarative_config',
        rationale: '标准 HTTP/REST 接口采用声明式配置。',
      },
      verification: {
        source_id: 'copper_vendor',
        capability_id: 'equity.daily_bar',
        gates: [
          { layer: 'L1', name: 'schema', passed: true, checks_passed: ['doc_fields_extracted'], checks_failed: [], detail: 'PASS' },
          { layer: 'L2', name: 'contract', passed: true, checks_passed: ['credential_ref_safe'], checks_failed: [], detail: 'PASS' },
          { layer: 'L3', name: 'semantic_equivalence', passed: true, checks_passed: ['golden_equivalence_passed'], checks_failed: [], detail: 'PASS' },
          { layer: 'L4', name: 'admission', passed: true, checks_passed: ['immediate_auto_select_eligible_no_observation_period'], checks_failed: [], detail: 'PASS' },
        ],
        highest_passed_layer: 'L4',
        admitted_l4: true,
        auto_select_eligible: true,
        observation_period_required: false,
        long_term_default_changed: false,
        verdict: 'admitted_l4',
        summary: '能力 equity.daily_bar 已通过 L1-L4 全部验证门，长期默认源保持不变。',
      },
      decisions: [
        {
          decision_id: 'dec-paid-001',
          category: 'cost',
          title: '确认新增费用或计费额度',
          reason: '分钟线属于 paid_new，禁止自动产生费用。',
          affected_capabilities: ['equity.minute_bar'],
          blocking: true,
          status: 'pending',
        },
      ],
      pending_decisions_count: 1,
      drift_alerts: [
        {
          alert_id: 'drift-001',
          task_id: 'onb-demo-01',
          source_id: 'copper_vendor',
          capability_id: 'equity.daily_bar',
          drift_type: 'latency_spike',
          severity: 'warning',
          detected_at: '2026-12-25T10:15:00Z',
          summary: 'P95 延迟飙升至 1800 ms',
          evidence: { observed_p95_ms: 1800 },
          recommended_action: '降低自动选源权重并监控备用源。',
          auto_repair_eligible: false,
          status: 'open',
        },
      ],
      open_drift_alerts_count: 1,
      default_source_approval: null,
      completed_steps: [
        { step_name: 'discover', completed_at: '2026-12-25T10:00:00Z', summary: '已发现' },
        { step_name: 'triage', completed_at: '2026-12-25T10:01:00Z', summary: '已分诊' },
      ],
      last_resume: null,
    },
  ];
}

test('P3 AI Onboarding UI obeys UI_STANDARDS token rules (0 bare px > 3, 0 bare #hex, 0 dots)', () => {
  const tsx = fs.readFileSync(ONBOARDING_TSX, 'utf8');
  const css = fs.readFileSync(DATAHUB_CENTER_CSS, 'utf8');
  const cssNoComments = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  const barePx = [...cssNoComments.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)]
    .map((m) => m[0])
    .filter((v) => !allowedPx.has(v));
  assert.deepEqual(barePx, [], `datahub-center.css must not introduce bare px > 3: ${barePx.join(', ')}`);

  const bareHex = cssNoComments.match(/#[0-9a-fA-F]{3,8}\b/g) || [];
  assert.deepEqual(bareHex, [], `datahub-center.css must not contain bare #hex: ${bareHex.join(', ')}`);

  assert.doesNotMatch(tsx, /#[0-9a-fA-F]{3,8}\b/, 'OnboardingWorkspacePanel.tsx must not use bare #hex');
  assert.doesNotMatch(tsx, /status-dot|pulse-dot|•\s*在线/, 'OnboardingWorkspacePanel.tsx must not render status dots');
});

test('P3 AI Onboarding mounted bundle: DataHubCenter mount preserves 8 tabs, decision queue, L1-L4 gates, drift alerts & explicit approval', async (t) => {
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
    assert.equal(typeof shell.OnboardingWorkspacePanel, 'function');

    const calls = [];
    const baseTasks = sampleTasks();
    const mockFetch = async (url, init = {}) => {
      const parsedBody = init.body ? JSON.parse(init.body) : {};
      calls.push({ url: String(url), method: init.method || 'GET', headers: init.headers || {}, body: parsedBody });
      if (String(url).includes('/decisions/dec-paid-001')) {
        const next = structuredClone(baseTasks[0]);
        next.decisions[0].status = 'approved';
        next.decisions[0].resolved_by = parsedBody.actor;
        next.pending_decisions_count = 0;
        return { ok: true, status: 200, json: async () => next };
      }
      if (String(url).includes('/resume')) {
        const next = structuredClone(baseTasks[0]);
        next.last_resume = {
          resumed_at: '2026-12-25T10:20:00Z',
          skipped_completed_steps: ['discover', 'triage'],
          next_recommended_step: 'explicit_default_approval_if_desired',
        };
        return { ok: true, status: 200, json: async () => next };
      }
      if (String(url).includes('/promote-default')) {
        const next = structuredClone(baseTasks[0]);
        next.state = 'promoted';
        next.default_source_approval = {
          approval_id: 'apr-123456abcdef',
          task_id: next.task_id,
          source_id: next.source_id,
          capability_ids: ['equity.daily_bar'],
          approved_by: parsedBody.actor,
          approved_at: '2026-12-25T10:25:00Z',
          rationale: parsedBody.rationale,
        };
        return { ok: true, status: 200, json: async () => next };
      }
      return { ok: true, status: 200, json: async () => ({ items: baseTasks, count: baseTasks.length }) };
    };

    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'p3-ai-onboarding-ui' });
    await flush();

    // 1. Mount inside DataHubCenterWorkspace without breaking 8 module tabs
    handle.render({
      children: h(shell.DataHubCenterWorkspace, {
        initialModule: 'overview',
        account: { id: 'u1', username: 'leon', role: 'admin', primary: true },
        disableAutoFetch: true,
        initialOnboardingTasks: baseTasks,
        fetcher: mockFetch,
      }),
    });
    await flush();

    assert.equal(container.querySelectorAll('[data-datahub-tab]').length, 8, 'Existing 8 DataHub Center tabs must stay intact');
    assert.equal(container.querySelector('[data-onboarding-workspace]'), null);

    // Toggle Onboarding Workspace open
    container.querySelector('[data-datahub-toggle-onboarding]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();

    assert.ok(container.querySelector('[data-onboarding-workspace]'), 'OnboardingWorkspacePanel must mount cleanly');
    assert.ok(container.querySelector('[data-onboarding-decision-card="dec-paid-001"]'));
    assert.ok(container.querySelector('[data-onboarding-doc-provenance]'));
    assert.ok(container.querySelector('[data-onboarding-mappings-table]'));
    assert.equal(container.querySelectorAll('[data-onboarding-gate]').length, 4, 'Must render L1-L4 gate pills');
    assert.ok(container.querySelector('[data-onboarding-drift-alert="drift-001"]'));

    // 2. Approve pending decision queue card -> sends X-Research-User-Action: ?1
    container.querySelector('[data-decision-approve="dec-paid-001"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    const decCall = calls.find((c) => c.url.includes('/decisions/dec-paid-001'));
    assert.ok(decCall);
    assert.equal(decCall.headers['X-Research-User-Action'], '?1');
    assert.equal(decCall.body.action, 'approve');

    // 3. Resume task from checkpoint
    container.querySelector('[data-onboarding-resume-btn="onb-demo-01"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    const resumeCall = calls.find((c) => c.url.includes('/resume'));
    assert.ok(resumeCall);
    assert.equal(resumeCall.headers['X-Research-User-Action'], '?1');

    // 4. Explicit default-source approval action requires checkbox + rationale
    const approveBtn = container.querySelector('[data-onboarding-approve-default-btn]');
    assert.equal(approveBtn.disabled, true, 'Approval button must stay disabled until checkbox and rationale are set');

    const rationaleInput = container.querySelector('[data-onboarding-approval-rationale]');
    const inputPropsKey = Object.keys(rationaleInput).find((k) => k.startsWith('__reactProps'));
    rationaleInput[inputPropsKey].onChange({ target: { value: 'L1-L4 全部通过，人工确认设为默认源' } });
    await flush();

    const checkbox = container.querySelector('[data-onboarding-explicit-checkbox]');
    const cbPropsKey = Object.keys(checkbox).find((k) => k.startsWith('__reactProps'));
    checkbox[cbPropsKey].onChange({ target: { checked: true } });
    await flush();

    const enabledApproveBtn = container.querySelector('[data-onboarding-approve-default-btn]');
    assert.equal(enabledApproveBtn.disabled, false);
    enabledApproveBtn.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();

    const promoCall = calls.find((c) => c.url.includes('/promote-default'));
    assert.ok(promoCall);
    assert.equal(promoCall.headers['X-Research-User-Action'], '?1');
    assert.equal(promoCall.body.explicit_user_approval, true);
    assert.equal(promoCall.body.auto_promote, false);
    assert.equal(promoCall.body.actor, 'leon');
    assert.ok(container.querySelector('[data-onboarding-approved-record]'));
    assert.match(container.querySelector('[data-onboarding-approved-record]').textContent, /apr-123456abcdef/);
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});
