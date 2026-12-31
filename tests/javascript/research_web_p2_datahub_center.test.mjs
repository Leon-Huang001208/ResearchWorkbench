import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');
const SHELL_DIST_ENTRY = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');
const DATAHUB_CENTER_DIR = path.join(ROOT, 'app/research_web/ui_frontend/src/datahub-center');
const DATAHUB_CENTER_CSS = path.join(ROOT, 'app/research_web/ui_frontend/src/styles/datahub-center.css');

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
    get options() { return this.querySelectorAll('option'); }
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

function buildRichInitialData() {
  const staleIso = new Date(Date.now() - 6 * 86400 * 1000).toISOString();
  const freshIso = new Date().toISOString();
  return {
    catalog: {
      summary: {
        capabilities: 8,
        sources: 4,
        callable_sources: 2,
        needs_configuration: 1,
        unavailable: 1,
      },
      sources: [
        {
          id: 'akshare',
          name: 'AKShare',
          family: 'formal',
          source_type: 'library',
          auth_type: 'none',
          fee: 'free',
          markets: ['A股', '基金', '宏观'],
          readiness: {
            code_exists: true,
            integration_completed: true,
            configured: true,
            dependency_ready: true,
            allowed: true,
            callable: true,
            integration_state: 'ready',
            health: 'healthy',
            duration_ms: 142,
            last_checked_at: freshIso,
          },
          execution_evidence: [{ capability: 'market_bars', status: 'success', checked_at: freshIso }],
        },
        {
          id: 'baostock',
          name: 'BaoStock',
          family: 'formal',
          source_type: 'library',
          auth_type: 'none',
          fee: 'free',
          markets: ['A股'],
          readiness: {
            code_exists: true,
            integration_completed: true,
            configured: true,
            dependency_ready: true,
            allowed: true,
            callable: true,
            integration_state: 'ready',
            health: 'healthy',
            duration_ms: 210,
            last_checked_at: freshIso,
          },
        },
        {
          id: 'tushare',
          name: 'Tushare',
          family: 'datahub',
          source_type: 'professional',
          auth_type: 'api_key',
          config_keys: ['TUSHARE_TOKEN'],
          fee: 'possibly_metered',
          markets: ['A股'],
          secret_configured: false,
          readiness: {
            code_exists: true,
            integration_completed: true,
            configured: false,
            dependency_ready: true,
            allowed: true,
            callable: false,
            integration_state: 'blocked_config',
            health: 'untested',
          },
        },
        {
          id: 'wind',
          name: 'Wind',
          family: 'formal',
          source_type: 'professional',
          auth_type: 'terminal',
          config_keys: ['WIND_SESSION'],
          fee: 'account',
          markets: ['A股', '债券', '宏观'],
          secret_configured: true,
          readiness: {
            code_exists: true,
            integration_completed: true,
            configured: true,
            dependency_ready: true,
            allowed: true,
            callable: false,
            integration_state: 'error',
            health: 'unavailable',
            failure_code: 'terminal_disconnected',
            last_checked_at: freshIso,
          },
        },
      ],
      capabilities: [
        {
          id: 'market_bars',
          name: '股票历史日线',
          category: '股票',
          description: '沪深港美历史日线行情',
          tool_id: 'get_stock_kline',
          markets: ['A股'],
          fields: ['date', 'open', 'high', 'low', 'close', 'volume'],
          source_count: 3,
          callable_source_count: 2,
        },
        {
          id: 'fund_data',
          name: '公募与 ETF 净值',
          category: '基金',
          description: '基金净值与持仓',
          tool_id: 'get_fund_detail',
          markets: ['公募基金'],
          fields: ['date', 'nav', 'acc_nav'],
          source_count: 1,
          callable_source_count: 1,
        },
        {
          id: 'bond_data',
          name: '债券行情与估值',
          category: '债券',
          description: '可转债与利率债日线',
          tool_id: 'get_bond_market_data',
          markets: ['债券'],
          fields: ['date', 'clean_price', 'ytm'],
          source_count: 1,
          callable_source_count: 0,
        },
        {
          id: 'factor_macro',
          name: '宏观经济序列',
          category: '宏观',
          description: '中美官方宏观指标',
          tool_id: 'get_economic_series',
          markets: ['宏观'],
          fields: ['period', 'value', 'release_version'],
          source_count: 2,
          callable_source_count: 1,
        },
        {
          id: 'search_announcements',
          name: '上市公司公告',
          category: '公告',
          description: '交易所披露公告检索',
          tool_id: 'search_announcements',
          markets: ['A股'],
          fields: ['published_at', 'title'],
          source_count: 1,
          callable_source_count: 0,
        },
        {
          id: 'search_research',
          name: '卖方研报与纪要',
          category: '研报',
          description: '卖方研报与一致预期',
          tool_id: 'search_research_reports',
          markets: ['A股'],
          fields: ['title', 'institution'],
          source_count: 1,
          callable_source_count: 0,
        },
        {
          id: 'search_news',
          name: '财经快讯与舆情',
          category: '资讯',
          description: '实时快讯电报',
          tool_id: 'get_financial_news',
          markets: ['A股'],
          fields: ['published_at', 'headline'],
          source_count: 1,
          callable_source_count: 1,
        },
        {
          id: 'quant_factor_data',
          name: '量化因子与另类',
          category: '另类',
          description: '多因子与产业链指标',
          tool_id: 'search_quant_factors',
          markets: ['A股'],
          fields: ['factor_id', 'ic'],
          source_count: 1,
          callable_source_count: 0,
        },
      ],
      bindings: [
        { capability_id: 'market_bars', source_id: 'akshare', datasets: ['bars_daily'], priority: 1, implemented: true, coverage: '2001-至今 A股不复权日线' },
        { capability_id: 'market_bars', source_id: 'baostock', datasets: ['bars_daily'], priority: 2, implemented: true, coverage: '2005-至今 A股原始日线' },
        { capability_id: 'market_bars', source_id: 'tushare', datasets: ['bars_daily'], priority: 3, implemented: true, coverage: '全历史 A股日线（积分受限）' },
        { capability_id: 'bond_data', source_id: 'wind', datasets: ['bond_daily'], priority: 1, implemented: true, coverage: '境内债券日线' },
        { capability_id: 'factor_macro', source_id: 'akshare', datasets: ['macro_series'], priority: 1, implemented: true, coverage: 'CN CPI/GDP/PMI' },
        { capability_id: 'factor_macro', source_id: 'wind', datasets: ['macro_edb'], priority: 2, implemented: true, coverage: 'Wind EDB' },
      ],
    },
    tools: {
      domains: [
        { id: 'stock_data', name: '股票数据', status: 'available', tools: [{ name: 'get_stock_kline', availability: 'available', capability_id: 'market_bars' }] },
        { id: 'bond_data', name: '债券数据', status: 'credential_required', tools: [{ name: 'get_bond_market_data', availability: 'credential_required', capability_id: 'bond_data' }] },
        { id: 'financial_docs', name: '公告研报', status: 'qa_only', tools: [{ name: 'search_research_reports', availability: 'qa_only', capability_id: 'search_research' }] },
        { id: 'quant_factor_data', name: '量化因子', status: 'planned', tools: [{ name: 'search_quant_factors', availability: 'planned', capability_id: 'quant_factor_data' }] },
      ],
    },
    warehouse: {
      configured: true,
      enabled: true,
      scope: 'personal',
      shared_supported: false,
      calendar_ready: true,
      health: 'healthy',
      snapshot_sha256: 'a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90',
      recorded_facts: {
        engine: 'recorded_facts_v1',
        dataset_version: 'v2026.12.25-r1',
        as_of: freshIso,
        verified_periods: ['2025-01-02', '2025-01-03'],
        verified_fact_count: 14,
        source_versions: ['akshare-raw-v1'],
        latest_available_at: '2025-01-03T07:30:00+00:00',
        latest_ingested_at: '2025-01-03T08:00:00+00:00',
        revision_order: 'available_at_desc_ingested_at_desc',
      },
    },
    localStore: {
      workdisk: { verified: true, exists: true, root: '/Volumes/WorkDisk/Data/RWB/local_store' },
      initialized: true,
      open_gaps_count: 2,
      datasets: [
        {
          dataset_id: 'bars_daily',
          category: 'market',
          cadence: 'daily',
          default_source: 'akshare',
          adjustment: 'none',
          frequency: 'daily',
        },
        {
          dataset_id: 'macro_series',
          category: 'macro',
          cadence: 'weekly',
          default_source: 'akshare',
          adjustment: 'none',
          frequency: 'monthly',
        },
      ],
      watermarks: [
        {
          dataset_id: 'bars_daily',
          scope_key: '600519.SH',
          source: 'akshare',
          watermark_date: '2026-12-24',
          coverage_start: '2021-01-04',
          coverage_end: '2026-12-24',
          record_count: 1210,
          last_status: 'ok',
          last_success_at: freshIso,
        },
        {
          dataset_id: 'macro_series',
          scope_key: 'cn_cpi',
          source: 'wind',
          watermark_date: '2026-12-10',
          coverage_start: '2015-01-01',
          coverage_end: '2026-12-10',
          record_count: 140,
          last_status: 'failed',
          last_error_code: 'terminal_disconnected',
          last_error_message: 'Wind 终端未连接',
          last_success_at: staleIso,
          last_attempt_at: freshIso,
        },
      ],
      recent_runs: [
        { run_id: 'run-01', started_at: freshIso, status: 'failed', mode: 'incremental', datasets_attempted: 2, datasets_succeeded: 1 },
        { run_id: 'run-02', started_at: staleIso, status: 'degraded', mode: 'incremental', datasets_attempted: 2, datasets_succeeded: 1 },
      ],
      originals: { count: 42, raw_bytes: 10485760, compressed_bytes: 2097152 },
      disk_usage: {
        originals_bytes: 2097152,
        partitions_bytes: 8388608,
        catalog_bytes: 524288,
        staging_bytes: 0,
        total_bytes: 11010048,
      },
      scheduler: { active: true, last_tick_at: freshIso, in_flight_tasks: 1 },
    },
    gaps: [
      {
        dataset_id: 'bars_daily',
        scope_key: '600519.SH',
        missing_date: '2026-12-18',
        source: 'akshare',
        state: 'open',
        detected_at: freshIso,
        detail: '交易日数据缺失，上游返回空',
      },
      {
        dataset_id: 'bars_daily',
        scope_key: '000001.SZ',
        missing_date: '2026-12-19',
        source: 'akshare',
        state: 'open',
        detected_at: freshIso,
        detail: '标的当日停牌（halt），无成交记录',
      },
    ],
    workflows: [
      { id: 'wf-bond-weekly', name: '固定收益周报', datahub_tools: ['get_bond_market_data'] },
    ],
    corrections: [
      {
        correction_id: 'corr-2026-q3-01',
        scope_key: 'personal-v1',
        dataset_key: 'financials_pit',
        security: '600519.SH',
        status: 'matched',
        visible_at: '2026-12-20T09:00:00+00:00',
        recorded_at: '2026-12-20T08:55:00+00:00',
        summary: '2026Q3 净利润附注口径更正，首次可见时间已登记。',
      },
      {
        correction_id: 'corr-2026-q3-02',
        scope_key: 'personal-v1',
        dataset_key: 'financials_pit',
        security: '000001.SZ',
        status: 'unknown',
        visible_at: null,
        recorded_at: '2026-12-21T08:00:00+00:00',
        summary: '宿主核验暂返回 unknown（不视为排除）。',
      },
    ],
    auditEntries: [
      {
        id: 'audit-seed-1',
        timestamp: '2026-12-25T10:00:00Z',
        actor: 'alice',
        channel: 'nl_fingpt',
        category: 'access_denied',
        target: 'routing_policy:equities',
        outcome: 'denied',
        detail: 'FinGPT 自然语言修改默认源被拦截：需管理员权限。',
      },
      {
        id: 'audit-seed-2',
        timestamp: '2026-12-25T09:30:00Z',
        actor: 'admin',
        channel: 'ui',
        category: 'correction_event',
        target: 'corr-2026-q3-01',
        outcome: 'recorded',
        detail: '已核对 CorrectionRegistry 首次可见时间。',
      },
    ],
  };
}

test('P2-R8 static contract: all 8 DataHub Center modules, compare panel, triage banner, and token-clean CSS exist', () => {
  const requiredFiles = [
    'types.ts',
    'model.ts',
    'DataHubTriageBanner.tsx',
    'MultiSourceComparePanel.tsx',
    'DataHubCenterWorkspace.tsx',
    'modules/OverviewModule.tsx',
    'modules/SourcesModule.tsx',
    'modules/CatalogModule.tsx',
    'modules/WarehouseModule.tsx',
    'modules/SyncJobsModule.tsx',
    'modules/QualityModule.tsx',
    'modules/RoutingPolicyModule.tsx',
    'modules/AuditLogModule.tsx',
  ];
  for (const rel of requiredFiles) {
    const abs = path.join(DATAHUB_CENTER_DIR, rel);
    assert.ok(fs.existsSync(abs), `Missing DataHub Center module: ${rel}`);
    const src = fs.readFileSync(abs, 'utf8');
    assert.doesNotMatch(src, /dangerouslySetInnerHTML|\.innerHTML\b/, `${rel} must not use innerHTML`);
    assert.doesNotMatch(src, /<svg\b/, `${rel} must use ShellIcon instead of inline <svg>`);
  }

  // Token-budget guard on datahub-center.css: zero bare px > 3px, zero bare hex colors
  assert.ok(fs.existsSync(DATAHUB_CENTER_CSS), 'datahub-center.css must exist');
  const css = fs.readFileSync(DATAHUB_CENTER_CSS, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  const barePx = [...css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)]
    .map((m) => m[0])
    .filter((v) => !allowedPx.has(v));
  assert.deepEqual(barePx, [], `datahub-center.css has disallowed bare px values: ${barePx.join(', ')}`);

  let bareColors = 0;
  for (const block of css.matchAll(/\{([^{}]*)\}/g)) {
    for (const decl of block[1].split(';')) {
      if (/^\s*--[a-z0-9-]+\s*:/.test(decl) || /var\(/.test(decl)) continue;
      const hits = decl.match(/#[0-9a-fA-F]{3,8}\b/g);
      if (hits) bareColors += hits.length;
    }
  }
  assert.equal(bareColors, 0, 'datahub-center.css must contain zero bare hex colors');
  assert.match(css, /prefers-reduced-motion:\s*reduce/, 'datahub-center.css must honor prefers-reduced-motion');
  assert.match(css, /\[data-motion='reduced'\]/, 'datahub-center.css must honor data-motion="reduced"');

  // Verify clean mount inside SettingsWorkbench.tsx ONLY in data tab
  const settingsSrc = fs.readFileSync(
    path.join(ROOT, 'app/research_web/ui_frontend/src/SettingsWorkbench.tsx'),
    'utf8',
  );
  assert.match(settingsSrc, /import \{ DataHubCenterWorkspace \} from '\.\/datahub-center\/DataHubCenterWorkspace'/);
  assert.match(settingsSrc, /<DataHubCenterWorkspace[\s\S]*initialModule="sources"/);
});

test('P2-R8 mounted bundle: 8 modules, dual-view catalog, multi-source compare, triage banner, routing diff preview, and read-only audit', async (t) => {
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
    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'p2-datahub-center' });
    await flush();

    const fetchCalls = [];
    const mockFetcher = async (url, opts = {}) => {
      const href = String(url);
      fetchCalls.push({ url: href, method: opts.method || 'GET', headers: opts.headers || {} });
      if (href.includes('/api/research/data/local-store/sync')) {
        return { ok: true, status: 200, json: async () => ({ status: 'dry_run_ok' }) };
      }
      if (href.includes('/api/research/data/sources/')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            readiness: { health: 'healthy', callable: true },
            bindings: [{ datasets: ['bars_daily'] }],
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    };

    const data = buildRichInitialData();
    handle.render({
      children: h(shell.DataHubCenterWorkspace, {
        initialModule: 'overview',
        account: { id: 'u1', username: 'admin', role: 'admin', primary: true },
        initialData: data,
        disableAutoFetch: true,
        fetcher: mockFetcher,
      }),
    });
    await flush();

    // Triage Banner & NL / FinGPT Permission Disclosure
    const permBanner = container.querySelector('[data-datahub-nl-permission-disclosure]');
    assert.ok(permBanner, 'NL / FinGPT shared permission disclosure banner must render');
    assert.match(permBanner.textContent, /FinGPT/);
    assert.match(permBanner.textContent, /绝无隐式提权/);
    for (const level of ['critical', 'actionable', 'informational', 'history']) {
      assert.ok(container.querySelector(`[data-triage-chip="${level}"]`), `Missing triage chip: ${level}`);
    }
    // Filter by critical triage chip
    container.querySelector('[data-triage-chip="critical"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    const critItems = container.querySelectorAll('[data-triage-item-severity]');
    assert.ok(critItems.length >= 1);
    assert.ok(critItems.every((el) => el.getAttribute('data-triage-item-severity') === 'critical'));

    // Module 1: Overview (impact-first summary + quick jump)
    assert.ok(container.querySelector('[data-datahub-module="overview"]'));
    assert.match(container.textContent, /固定收益周报/);
    assert.ok(container.querySelector('[data-overview-jump="sources"]'));

    // Also test explicit `unknown` dependency graph when workflows absent
    const unknownImpact = shell.buildImpactSummary(data.catalog, data.localStore, data.warehouse, null);
    assert.equal(unknownImpact.dependencyGraphState, 'unknown');
    assert.match(unknownImpact.dependencyGraphNote, /unknown/);

    // Module 2: Sources (zero secret leak + rate/quota + domains)
    container.querySelector('[data-datahub-tab="sources"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.ok(container.querySelector('[data-datahub-module="sources"]'));
    assert.ok(container.querySelector('[data-sources-secret-safety-note]'));
    assert.match(container.textContent, /TUSHARE_TOKEN/);
    assert.match(container.textContent, /可能按次\/积分计费/);

    // Module 3: Dual-View Catalog (defaults to Research Object View + toggle Source View + Multi-Source Compare)
    container.querySelector('[data-datahub-tab="catalog"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    const catalogRoot = container.querySelector('[data-datahub-module="catalog"]');
    assert.equal(catalogRoot.getAttribute('data-catalog-perspective'), 'research_object');
    for (const objId of ['equities', 'funds', 'bonds', 'macro', 'announcements', 'reports', 'news', 'alternative']) {
      assert.ok(container.querySelector(`[data-research-object-group="${objId}"]`), `Missing research object group: ${objId}`);
    }
    // Verify 4-state availability badges rendered
    for (const st of ['available', 'credential_required', 'qa_only', 'planned']) {
      assert.ok(container.querySelector(`[data-availability-state="${st}"]`), `Missing 4-state badge: ${st}`);
    }
    // Verify MultiSourceComparePanel compares 2+ sources side-by-side
    const comparePanel = container.querySelector('[data-datahub-compare-panel]');
    assert.ok(comparePanel, 'MultiSourceComparePanel must render in Catalog');
    const compareCols = comparePanel.querySelectorAll('[data-compare-col]');
    assert.ok(compareCols.length >= 2, 'Compare panel must compare 2+ sources side-by-side');
    for (const rowKey of ['schema', 'coverage', 'latency', 'license', 'sample']) {
      assert.ok(comparePanel.querySelector(`[data-compare-row="${rowKey}"]`), `Missing compare row: ${rowKey}`);
    }
    // Trigger bounded read-only sample probe
    comparePanel.querySelector('[data-compare-sample-trigger]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.ok(fetchCalls.some((c) => c.url.includes('/api/research/data/sources/')));

    // Toggle to Source View via cross-jump provider chip
    container.querySelector('[data-jump-source-view="akshare"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.equal(container.querySelector('[data-datahub-module="catalog"]').getAttribute('data-catalog-perspective'), 'source');
    assert.ok(container.querySelector('[data-source-catalog-card="akshare"]'));

    // Module 4: Local Warehouse (datasets, snapshot hash, recorded_facts provenance, storage footprint)
    container.querySelector('[data-datahub-tab="warehouse"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.ok(container.querySelector('[data-datahub-module="warehouse"]'));
    const rfSection = container.querySelector('[data-warehouse-recorded-facts]');
    assert.ok(rfSection);
    assert.match(rfSection.textContent, /recorded_facts_v1/);
    assert.match(rfSection.textContent, /v2026\.12\.25-r1/);
    assert.match(rfSection.textContent, /14 条已核验/);
    assert.match(rfSection.textContent, /a1b2c3d4e5f60718/);
    assert.ok(container.querySelector('[data-warehouse-dataset="bars_daily"]'));

    // Module 5: Sync Jobs (schedules, aggregated retries, pause disclosure, explicit dry-run)
    container.querySelector('[data-datahub-tab="sync"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.ok(container.querySelector('[data-datahub-module="sync"]'));
    assert.match(container.querySelector('[data-sync-pause-disclosure]').textContent, /绝不强行中断正在执行中的同步任务/);
    assert.equal(container.querySelector('[data-sync-retry-count="macro_series"]').textContent, '2');
    container.querySelector('[data-sync-dry-run-all]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    const syncCall = fetchCalls.find((c) => c.url.includes('/api/research/data/local-store/sync'));
    assert.ok(syncCall, 'Explicit dry-run sync must call local-store/sync endpoint');
    assert.equal(syncCall.headers['X-Research-User-Action'], '?1');

    // Module 6: Quality (separates true errors vs market anomalies + correction_registry events)
    container.querySelector('[data-datahub-tab="quality"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.ok(container.querySelector('[data-datahub-module="quality"]'));
    assert.ok(container.querySelector('[data-quality-issue-kind="true_error"]'));
    assert.ok(container.querySelector('[data-quality-issue-kind="market_anomaly"]'));
    const corrSection = container.querySelector('[data-quality-correction-registry]');
    assert.ok(corrSection);
    assert.ok(corrSection.querySelector('[data-correction-event="corr-2026-q3-01"]'));
    assert.ok(corrSection.querySelector('[data-correction-event="corr-2026-q3-02"]'));
    assert.match(corrSection.textContent, /unknown/);

    // Module 7: Routing Policy (before/after diff confirmation preview before save)
    container.querySelector('[data-datahub-tab="routing"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.ok(container.querySelector('[data-datahub-module="routing"]'));
    const eqSelect = container.querySelector('[data-routing-primary-select="equities"]');
    const rpKey = Object.keys(eqSelect).find((k) => k.startsWith('__reactProps'));
    eqSelect[rpKey].onChange({ target: { value: 'baostock' } });
    await flush();
    // Diff confirmation preview must be opened explicitly before saving
    const previewBtn = container.querySelector('[data-routing-preview-diff]');
    assert.ok(previewBtn, 'Preview diff button must appear after draft routing edit');
    previewBtn.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    const diffBox = container.querySelector('[data-routing-diff-preview]');
    assert.ok(diffBox, 'Before/After diff confirmation preview must render');
    assert.match(diffBox.textContent, /变更前：akshare/);
    assert.match(diffBox.textContent, /变更后：baostock/);
    // Confirm save
    container.querySelector('[data-routing-confirm-save]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.ok(container.querySelector('[data-routing-saved-notice]'));

    // Module 8: Audit Log (strictly read-only chronological log including newly saved routing_update)
    container.querySelector('[data-datahub-tab="audit"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    const auditMod = container.querySelector('[data-datahub-module="audit"]');
    assert.equal(auditMod.getAttribute('data-audit-readonly'), 'true');
    assert.ok(auditMod.querySelector('[data-audit-category="routing_update"]'));
    assert.ok(auditMod.querySelector('[data-audit-category="access_denied"]'));
    assert.ok(auditMod.querySelector('[data-audit-category="correction_event"]'));
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});

test('P2-R8 mounted bundle: non-admin routing edit is denied & audited, and SettingsWorkbench mounts DataHubCenter cleanly', async (t) => {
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
    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'p2-datahub-rbac-settings' });
    await flush();

    // 1. Non-admin member routing edit must be denied & logged as access_denied
    const data = buildRichInitialData();
    data.auditEntries = [];
    handle.render({
      children: h(shell.DataHubCenterWorkspace, {
        initialModule: 'routing',
        account: { id: 'u2', username: 'member_bob', role: 'member', primary: false },
        initialData: data,
        disableAutoFetch: true,
      }),
    });
    await flush();

    const eqSelect = container.querySelector('[data-routing-primary-select="equities"]');
    const rpKey = Object.keys(eqSelect).find((k) => k.startsWith('__reactProps'));
    eqSelect[rpKey].onChange({ target: { value: 'baostock' } });
    await flush();
    container.querySelector('[data-routing-preview-diff]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    container.querySelector('[data-routing-confirm-save]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();

    container.querySelector('[data-datahub-tab="audit"]').dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    const deniedRow = container.querySelector('[data-audit-category="access_denied"]');
    assert.ok(deniedRow, 'Non-admin routing edit attempt must be recorded as access_denied');
    assert.match(deniedRow.textContent, /需要管理员权限/);

    // 2. Clean mount inside SettingsWorkbench (section === 'data') preserves DataSources & adds 8 module tabs
    handle.render({
      children: h(shell.SettingsWorkbench, {
        section: 'data',
        sections: [{ id: 'data', label: '数据源', description: '', refreshable: true }],
        account: null,
        busy: false,
        appearanceFields: [],
        runtime: null,
        runtimeLabel: 'DSH',
        runtimeError: '',
        runtimeErrorCode: '',
        runtimeErrorStatus: null,
        tabbit: null,
        localCategory: 'all',
        connections: {
          sources: [
            { id: 'akshare', name: 'AKShare', auth_type: 'none', configured: false, callable: true },
            { id: 'tushare', name: 'Tushare', auth_type: 'api_key', configured: false, integration_completed: true },
          ],
        },
        connectionsHtml: '',
        localIntegrationsHtml: '',
        hotHtml: '',
        discoveryTracking: { status: 'standalone', mode: 'standalone' },
        deliveryChannels: { items: [], loading: false, saving: false, error: '' },
        chartPreferences: { data: null, loading: false, saving: false, error: '' },
      }),
    });
    await flush();

    assert.ok(container.querySelector('[data-datahub-center]'), 'SettingsWorkbench data section must mount DataHubCenterWorkspace');
    assert.equal(container.querySelectorAll('[data-datahub-tab]').length, 8, 'Must expose all 8 DataHub Center module tabs');
    assert.ok(container.querySelector('[data-datahub-nl-permission-disclosure]'));
    assert.ok(container.querySelector('input[aria-label="搜索数据源"]'), 'Existing DataSourcesSettingsTab must remain mounted');

    // 3. Option-A Unified Lake mode: hides legacy sync trigger, displays managed badge, and avoids wildcard double-count
    const unifiedData = buildRichInitialData();
    unifiedData.localStore = {
      storage_backend: 'option_a_unified_lake',
      initialized: true,
      workdisk: { verified: true },
      datasets: [
        { dataset_id: 'bars_daily_raw', category: 'stock_data', cadence: 'daily', default_source: 'unified_lake/bronze', adjustment: 'dynamic_qfq', frequency: 'daily' },
      ],
      watermarks: [
        { dataset_id: 'bars_daily_raw', scope_key: '*', source: 'unified_lake/bronze', coverage_start: '1991-01-02', coverage_end: '2026-12-30', record_count: 35000000, last_status: 'ok', last_success_at: '2026-12-30T21:20:00Z' },
        { dataset_id: 'bars_daily_raw', scope_key: 'csindex_universe', source: 'unified_lake', coverage_end: '2026-12-30', record_count: 10815211, last_status: 'ok', last_success_at: '2026-12-30T22:49:00Z' },
      ],
      recent_runs: [],
      scheduler: {
        active: true,
        mode: 'launchd_pit_lake',
        schedule_label: '盘前 08:30 · 盘后 17:15（6 个 launchd 作业）',
        launchd_jobs: ['com.rwb.pit-lake.pre-market', 'com.rwb.pit-lake.daily-post-close'],
        last_tick_at: '2026-12-30T17:31:00Z',
        in_flight_tasks: 0,
      },
    };
    const unifiedJobs = shell.aggregateSyncJobs(unifiedData.localStore, {});
    assert.equal(unifiedJobs[0].recordCount, 35000000, 'Wildcard watermark must be authoritative without double-counting sub-scopes');

    handle.render({
      children: h(shell.DataHubCenterWorkspace, {
        initialModule: 'sync',
        initialData: unifiedData,
        disableAutoFetch: true,
      }),
    });
    await flush();
    assert.ok(container.querySelector('[data-sync-unified-managed]'), 'Unified Lake sync view must show managed badge');
    assert.equal(container.querySelector('[data-sync-dry-run-all]'), null, 'Unified Lake sync view must not show legacy sync trigger');
    assert.match(container.textContent, /运行中/);
    // Verify explicit Asia/Shanghai CST formatting with full ISO tooltip
    const lastTickEl = container.querySelector('[data-sync-last-tick]');
    assert.ok(lastTickEl, 'Sync module must expose last tick element');
    assert.equal(lastTickEl.textContent, '2026-12-31 01:31 CST');
    assert.equal(lastTickEl.getAttribute('data-tooltip'), '2026-12-30T17:31:00Z');
    const lastSuccEl = container.querySelector('[data-sync-last-success="bars_daily_raw"]');
    assert.ok(lastSuccEl, 'Sync job row must expose last success timestamp');
    assert.equal(lastSuccEl.textContent, '2026-12-31 06:49 CST');
    assert.equal(lastSuccEl.getAttribute('data-tooltip'), '2026-12-30T22:49:00Z');
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});

test('P2-R8 Track 3 polish: unified lake zero-gap short-circuit, CST timestamps, Asset Coverage Strip, and quality noise reduction', async (t) => {
  if (!fs.existsSync(SHELL_DIST_ENTRY)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist/shell.js missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_ENTRY}`);
    }
    t.skip('shell-dist/shell.js is not built in clean-checkout pre-build lane');
    return;
  }

  // Verify shell-dist matches shell_assets.py strict allowlist (4 base files + optional manifest-registered chunks/*.js)
  const distDir = path.dirname(SHELL_DIST_ENTRY);
  const distFiles = fs.readdirSync(distDir).sort();
  const baseDistFiles = ['THIRD_PARTY_LICENSES.md', 'build.json', 'shell.css', 'shell.js'];
  const withoutChunks = distFiles.filter((name) => name !== 'chunks');
  assert.deepEqual(withoutChunks, baseDistFiles);
  if (distFiles.includes('chunks')) {
    const manifest = JSON.parse(fs.readFileSync(path.join(distDir, 'build.json'), 'utf8'));
    const manifestFiles = manifest && typeof manifest.files === 'object' && manifest.files ? manifest.files : {};
    const manifestChunks = manifest && typeof manifest.chunks === 'object' && manifest.chunks ? manifest.chunks : {};
    const chunkFiles = fs.readdirSync(path.join(distDir, 'chunks')).sort();
    for (const chunkName of chunkFiles) {
      assert.ok(chunkName.endsWith('.js'), `Unexpected non-JS file in shell-dist/chunks/: ${chunkName}`);
      const registered =
        Object.prototype.hasOwnProperty.call(manifestFiles, `chunks/${chunkName}`) ||
        Object.prototype.hasOwnProperty.call(manifestChunks, chunkName) ||
        Object.prototype.hasOwnProperty.call(manifestChunks, `chunks/${chunkName}`);
      assert.ok(registered, `Chunk chunks/${chunkName} must be registered in shell-dist/build.json`);
    }
  }
  const bundleBytes = fs.statSync(SHELL_DIST_ENTRY).size;
  assert.ok(bundleBytes < 6 * 1024 * 1024, `shell.js (${bundleBytes} bytes) should remain compact under 6 MiB`);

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
    for (let i = 0; i < 6; i += 1) await new Promise((r) => setTimeout(r, 0));
  };

  let handle = null;
  try {
    const shell = await import(pathToFileURL(SHELL_DIST_ENTRY).href);

    // 1. Direct Asia/Shanghai CST formatter unit checks (including UTC 16:00 -> 00:00 CST midnight)
    assert.equal(shell.formatShanghaiTimestamp('2026-12-30T17:31:00Z'), '2026-12-31 01:31 CST');
    assert.equal(shell.formatShanghaiTimestamp('2026-12-30T16:00:00Z'), '2026-12-31 00:00 CST');
    assert.equal(shell.formatShanghaiTimestamp('2026-12-30T09:15:00+00:00'), '2026-12-30 17:15 CST');
    assert.equal(shell.formatShanghaiTimestamp(null), '--');
    assert.equal(shell.formatShanghaiTimestamp(''), '--');

    const stale20d = new Date(Date.now() - 20 * 86400 * 1000).toISOString();
    const freshNow = new Date().toISOString();

    // 2. Auto-fetch skips /datasets/{id}/gaps when option_a_unified_lake has open_gaps_count === 0
    const fetchedUrls = [];
    const manyDatasets = Array.from({ length: 24 }, (_, idx) => ({
      dataset_id: idx === 0 ? 'bars_daily_raw' : `dataset_tbl_${idx}`,
      category: idx === 0 ? 'stock_data' : 'ops',
      cadence: idx === 0 ? 'daily' : 'monthly',
      default_source: 'unified_lake/bronze',
      adjustment: idx === 0 ? 'dynamic_qfq' : 'none',
      frequency: idx === 0 ? 'daily' : 'monthly',
    }));
    const zeroGapLocalStore = {
      storage_backend: 'option_a_unified_lake',
      initialized: true,
      open_gaps_count: 0,
      workdisk: { verified: true, exists: true },
      datasets: manyDatasets,
      watermarks: [
        {
          dataset_id: 'bars_daily_raw',
          scope_key: '*',
          source: 'unified_lake/bronze',
          coverage_start: '1991-01-02',
          coverage_end: '2026-12-30',
          record_count: 35000000,
          last_status: 'ok',
          last_success_at: freshNow,
        },
        {
          dataset_id: 'bars_daily_raw',
          scope_key: 'csindex_universe',
          source: 'unified_lake',
          coverage_end: '2026-12-01',
          record_count: 10815211,
          last_status: 'ok',
          last_success_at: stale20d,
        },
        {
          dataset_id: 'data_catalog',
          scope_key: '*',
          source: 'unified_lake/silver',
          coverage_end: '2026-12-01',
          record_count: 35,
          last_status: 'ok',
          last_success_at: stale20d,
        },
        {
          dataset_id: 'dim_assets',
          scope_key: '*',
          source: 'unified_lake/silver',
          coverage_end: '2026-12-01',
          record_count: 12000,
          last_status: 'ok',
          last_success_at: stale20d,
        },
        {
          dataset_id: 'financials_pit',
          scope_key: '*',
          source: 'unified_lake/silver',
          coverage_end: '2026-09-30',
          record_count: 850000,
          last_status: 'ok',
          last_success_at: stale20d,
        },
        {
          dataset_id: 'dataset_tbl_1',
          scope_key: '*',
          source: 'unified_lake/bronze',
          record_count: 0,
          last_status: 'ok',
          last_success_at: stale20d,
        },
      ],
      asset_coverage_summary: [
        { key: 'a_shares', asset_type: 'stock', label: 'A股', count: 5392, min_date: '1990-12-19', max_date: '2026-12-30' },
        { key: 'csi_indices', asset_type: 'index', label: '中证指数', count: 312, min_date: '2005-01-04', max_date: '2026-12-30' },
        { key: 'etfs', asset_type: 'etf', label: 'ETF', count: 1028, min_date: '2005-02-23', max_date: '2026-12-30' },
      ],
      scheduler: { active: true, last_tick_at: '2026-12-30T17:31:00Z', in_flight_tasks: 0 },
    };

    const noisyCatalog = {
      sources: [
        {
          id: 'tushare',
          name: 'Tushare',
          auth_type: 'api_key',
          configured: false,
          readiness: { configured: false, integration_state: 'blocked_config', health: 'degraded', failure_code: 'missing_token' },
        },
        {
          id: 'legacy_disabled',
          name: 'Legacy Disabled',
          auth_type: 'api_key',
          configured: false,
          readiness: { configured: false, integration_state: 'disabled', health: 'unavailable', failure_code: 'disabled' },
        },
      ],
      capabilities: [],
      bindings: [],
    };

    // Quality classifier separates metadata / low-frequency / empty / unconfigured noise from actionable alerts
    const quietIssues = shell.classifyQualityIssues(noisyCatalog, zeroGapLocalStore, []);
    assert.equal(shell.countActionableQualityIssues(quietIssues), 0, 'Metadata/low-freq/unconfigured noise must NOT count as actionable');
    assert.ok(quietIssues.some((q) => q.kind === 'low_priority'), 'Low-priority items should still be classified for inspection');
    assert.equal(quietIssues.some((q) => q.kind === 'true_error' || q.kind === 'freshness_lag'), false);
    assert.equal(
      quietIssues.some((q) => q.datasetId === 'bars_daily_raw' && q.scopeKey === 'csindex_universe'),
      false,
      'Stale sub-scope watermark must be suppressed when dataset wildcard watermark is fresh',
    );

    // Adding 1 real gap + 1 market anomaly gap -> actionable count is strictly 1
    const mixedIssues = shell.classifyQualityIssues(noisyCatalog, zeroGapLocalStore, [
      { dataset_id: 'bars_daily_raw', scope_key: '600519.SH', missing_date: '2026-12-29', source: 'akshare', state: 'open', detail: '交易日缺失' },
      { dataset_id: 'bars_daily_raw', scope_key: '000001.SZ', missing_date: '2026-12-29', source: 'akshare', state: 'open', detail: '当日停牌（halt）' },
    ]);
    assert.equal(shell.countActionableQualityIssues(mixedIssues), 1, 'Only true_error gap counts toward actionable badge');

    const autoFetchMock = async (url) => {
      const href = String(url);
      fetchedUrls.push(href);
      if (href.includes('/api/research/data/local-store/status')) {
        return { ok: true, status: 200, json: async () => zeroGapLocalStore };
      }
      if (href.includes('/api/research/data/catalog')) {
        return { ok: true, status: 200, json: async () => noisyCatalog };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    };

    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'p2-track3-polish' });
    await flush();

    handle.render({
      children: h(shell.DataHubCenterWorkspace, {
        initialModule: 'warehouse',
        disableAutoFetch: false,
        fetcher: autoFetchMock,
      }),
    });
    await flush();

    const gapFetches = fetchedUrls.filter((u) => u.includes('/gaps'));
    assert.deepEqual(gapFetches, [], 'option_a_unified_lake with open_gaps_count === 0 must skip all /datasets/{id}/gaps fetches');

    // Verify quality tab has NO noisy badge when actionable count is 0
    const qualityTab = container.querySelector('[data-datahub-tab="quality"]');
    assert.ok(qualityTab);
    assert.equal(qualityTab.querySelector('.rwb-tab-badge'), null, 'Quality tab badge must hide when actionable issues === 0');

    // Verify WarehouseModule renders borderless Asset Coverage Strip + compact 6-column table
    const coverageEl = container.querySelector('[data-warehouse-asset-coverage]');
    assert.ok(coverageEl, 'WarehouseModule must render Asset Coverage Strip when asset_coverage_summary is present');
    assert.ok(coverageEl.querySelector('[data-asset-coverage-key="a_shares"]'));
    assert.ok(coverageEl.querySelector('[data-asset-coverage-key="csi_indices"]'));
    assert.ok(coverageEl.querySelector('[data-asset-coverage-key="etfs"]'));
    assert.match(coverageEl.textContent, /5,392/);

    const whTable = container.querySelector('[data-warehouse-datasets-table]');
    assert.ok(whTable);
    assert.equal(whTable.querySelectorAll('thead th').length, 6, 'Warehouse table must keep all 6 columns');
    assert.match(whTable.textContent, /lake\/bronze/);
    assert.match(whTable.textContent, /动态前复权/);

    // Verify QualityModule puts low_priority noise in collapsible disclosure & supports filter chip
    qualityTab.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.ok(container.querySelector('[data-quality-low-priority-group]'), 'Low-priority items must render in collapsible disclosure');
    assert.ok(container.querySelector('[data-quality-filter="low_priority"]'), 'Low-priority filter chip must exist');

    // Verify WarehouseModule degrades gracefully when asset_coverage_summary is absent
    const withoutCoverage = { ...zeroGapLocalStore };
    delete withoutCoverage.asset_coverage_summary;
    handle.render({
      children: h(shell.DataHubCenterWorkspace, {
        initialModule: 'warehouse',
        initialData: { catalog: noisyCatalog, localStore: withoutCoverage },
        disableAutoFetch: true,
      }),
    });
    await flush();
    assert.equal(
      container.querySelector('[data-warehouse-asset-coverage]'),
      null,
      'WarehouseModule must omit Asset Coverage Strip gracefully when asset_coverage_summary is absent',
    );
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});

test('WarehouseModule 10-row sample preview drawer fetches preview API, renders rows, closes cleanly, and degrades on 503/404', async (t) => {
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
  const prevFetch = Object.getOwnPropertyDescriptor(globalThis, 'fetch');
  for (const k of keys) {
    Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: windowObj[k] });
  }

  const flush = async () => {
    for (let i = 0; i < 6; i += 1) await new Promise((r) => setTimeout(r, 0));
  };

  const previewCalls = [];
  const mockPreviewFetch = async (url) => {
    const href = String(url);
    previewCalls.push(href);
    if (href.includes('/datasets/bars_daily_raw/preview')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          dataset_id: 'bars_daily_raw',
          columns: ['trade_date', 'symbol', 'close'],
          rows: [
            { trade_date: '2026-12-30', symbol: '600519.SH', close: 1528.5 },
            { trade_date: '2026-12-29', symbol: '000001.SZ', close: null },
          ],
          total_count: 18450000,
          sampled_count: 2,
        }),
      };
    }
    if (href.includes('/datasets/financials_pit/preview')) {
      return {
        ok: false,
        status: 503,
        json: async () => ({
          error: { code: 'lake_unavailable', message: '本地数据湖暂不可用' },
        }),
      };
    }
    return {
      ok: false,
      status: 404,
      json: async () => ({
        error: { code: 'unknown_dataset', message: '未知数据集' },
      }),
    };
  };
  Object.defineProperty(globalThis, 'fetch', { configurable: true, writable: true, value: mockPreviewFetch });

  let handle = null;
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?wh_preview=${Date.now()}`);
    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'p2-warehouse-preview' });
    await flush();

    const localStore = {
      initialized: true,
      storage_backend: 'option_a_unified_lake',
      datasets: [
        { dataset_id: 'bars_daily_raw', category: 'stock_data', frequency: 'daily', adjustment: 'dynamic_qfq', default_source: 'unified_lake/bronze' },
        { dataset_id: 'financials_pit', category: 'financial_data', frequency: 'quarterly', adjustment: 'none', default_source: 'unified_lake/silver' },
      ],
      watermarks: [
        { dataset_id: 'bars_daily_raw', scope_key: '*', record_count: 18450000, coverage_start: '1990-12-19', coverage_end: '2026-12-30', last_status: 'ok' },
      ],
    };

    handle.render({
      children: h(shell.DataHubCenterWorkspace, {
        initialModule: 'warehouse',
        initialData: { catalog: { sources: [], capabilities: [], bindings: [] }, localStore },
        disableAutoFetch: true,
      }),
    });
    await flush();

    // Initially no preview drawer is mounted
    assert.equal(container.querySelector('[data-warehouse-preview-drawer]'), null);

    // Click first dataset row -> fetches preview?limit=10 and renders table
    const barsRow = container.querySelector('tr[data-warehouse-dataset="bars_daily_raw"]');
    assert.ok(barsRow, 'bars_daily_raw row should exist');
    barsRow.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();

    assert.ok(
      previewCalls.some((u) => u === '/api/research/data/local-store/datasets/bars_daily_raw/preview?limit=10'),
      `Expected preview API call, got: ${JSON.stringify(previewCalls)}`,
    );
    const drawer = container.querySelector('[data-warehouse-preview-drawer]');
    assert.ok(drawer, 'Preview drawer must render after clicking a dataset row');
    assert.equal(drawer.getAttribute('data-warehouse-preview-dataset'), 'bars_daily_raw');
    assert.match(drawer.textContent, /抽样 2 \/ 总计 18,450,000 行/);
    const previewRows = drawer.querySelectorAll('tr[data-warehouse-preview-row]');
    assert.equal(previewRows.length, 2);
    assert.match(previewRows[0].textContent, /600519\.SH/);
    assert.match(previewRows[0].textContent, /1528\.5/);
    assert.match(previewRows[1].textContent, /--/);

    // Click second dataset row (503 lake_unavailable) -> degrades gracefully with warning banner
    const finRow = container.querySelector('tr[data-warehouse-dataset="financials_pit"]');
    assert.ok(finRow);
    finRow.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();

    const errText = container.querySelector('[data-warehouse-preview-error]');
    assert.ok(errText, 'Error banner should appear on 503 preview response');
    assert.match(errText.textContent, /本地数据湖暂不可用/);

    // Click close button -> dismisses drawer cleanly
    const closeBtn = container.querySelector('[data-warehouse-preview-close]');
    assert.ok(closeBtn);
    closeBtn.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.equal(container.querySelector('[data-warehouse-preview-drawer]'), null);
  } finally {
    handle?.dispose?.();
    await flush();
    if (prevFetch) Object.defineProperty(globalThis, 'fetch', prevFetch);
    else delete globalThis.fetch;
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});

test('WarehouseModule preview drawer renders inferred & backend column type badges, copies TSV inline, and displays Parquet freshness pill', async (t) => {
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
  const prevFetch = Object.getOwnPropertyDescriptor(globalThis, 'fetch');
  const prevNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  for (const k of keys) {
    Object.defineProperty(globalThis, k, { configurable: true, writable: true, value: windowObj[k] });
  }

  const copiedPayloads = [];
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    writable: true,
    value: {
      clipboard: {
        writeText: async (text) => {
          copiedPayloads.push(String(text));
        },
      },
    },
  });

  const flush = async () => {
    for (let i = 0; i < 6; i += 1) await new Promise((r) => setTimeout(r, 0));
  };

  const mockPreviewFetch = async (url) => {
    const href = String(url);
    if (href.includes('/datasets/bars_daily_raw/preview')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          dataset_id: 'bars_daily_raw',
          columns: ['trade_date', 'symbol', 'close'],
          rows: [
            { trade_date: '2026-12-30', symbol: '600519.SH', close: 1528.5 },
            { trade_date: '2026-12-29', symbol: '000001.SZ', close: 12.4 },
          ],
          total_count: 1000,
          sampled_count: 2,
          parquet_synced_at: '2026-12-30T15:30:00Z',
        }),
      };
    }
    return {
      ok: true,
      status: 200,
      json: async () => ({
        dataset_id: 'financials_pit',
        columns: ['ann_date', 'symbol', 'roe'],
        rows: [{ ann_date: '20261031', symbol: '600519.SH', roe: '18.42' }],
        column_types: { ann_date: 'date', symbol: 'text', roe: 'number' },
        parquet_synced_at: null,
        total_count: 50,
        sampled_count: 1,
      }),
    };
  };
  Object.defineProperty(globalThis, 'fetch', { configurable: true, writable: true, value: mockPreviewFetch });

  let handle = null;
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?wh_preview_enh=${Date.now()}`);
    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'p2-warehouse-preview-enh' });
    await flush();

    const localStore = {
      initialized: true,
      storage_backend: 'option_a_unified_lake',
      datasets: [
        { dataset_id: 'bars_daily_raw', category: 'stock_data', frequency: 'daily', adjustment: 'dynamic_qfq', default_source: 'unified_lake/bronze' },
        { dataset_id: 'financials_pit', category: 'financial_data', frequency: 'quarterly', adjustment: 'none', default_source: 'unified_lake/silver' },
      ],
      watermarks: [],
    };

    handle.render({
      children: h(shell.DataHubCenterWorkspace, {
        initialModule: 'warehouse',
        initialData: { catalog: { sources: [], capabilities: [], bindings: [] }, localStore },
        disableAutoFetch: true,
      }),
    });
    await flush();

    // 1. Row-inferred column types + Parquet synced timestamp pill + Copy TSV
    const barsRow = container.querySelector('tr[data-warehouse-dataset="bars_daily_raw"]');
    assert.ok(barsRow);
    barsRow.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();

    const drawer = container.querySelector('[data-warehouse-preview-drawer]');
    assert.ok(drawer);
    assert.equal(drawer.querySelector('th[data-warehouse-col="trade_date"]')?.getAttribute('data-warehouse-col-type'), 'date');
    assert.equal(drawer.querySelector('th[data-warehouse-col="symbol"]')?.getAttribute('data-warehouse-col-type'), 'text');
    assert.equal(drawer.querySelector('th[data-warehouse-col="close"]')?.getAttribute('data-warehouse-col-type'), 'number');

    const freshnessPill = drawer.querySelector('[data-warehouse-parquet-freshness]');
    assert.ok(freshnessPill, 'Parquet freshness pill must render');
    assert.match(freshnessPill.textContent, /Parquet · 2026-12-30 15:30/);

    const copyBtn = drawer.querySelector('[data-warehouse-preview-copy]');
    assert.ok(copyBtn, 'Copy TSV button must render');
    assert.match(copyBtn.textContent, /复制 TSV/);
    copyBtn.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();
    assert.equal(copiedPayloads.length, 1);
    assert.equal(
      copiedPayloads[0],
      'trade_date\tsymbol\tclose\n2026-12-30\t600519.SH\t1528.5\n2026-12-29\t000001.SZ\t12.4',
    );
    assert.equal(copyBtn.getAttribute('data-copied'), 'true');
    assert.match(copyBtn.textContent, /已复制/);

    // 2. Backend-provided column_types override + null parquet_synced_at pill
    const finRow = container.querySelector('tr[data-warehouse-dataset="financials_pit"]');
    assert.ok(finRow);
    finRow.dispatchEvent(new windowObj.MouseEvent('click', { bubbles: true }));
    await flush();

    const drawer2 = container.querySelector('[data-warehouse-preview-drawer]');
    assert.equal(drawer2.querySelector('th[data-warehouse-col="ann_date"]')?.getAttribute('data-warehouse-col-type'), 'date');
    assert.equal(drawer2.querySelector('th[data-warehouse-col="symbol"]')?.getAttribute('data-warehouse-col-type'), 'text');
    assert.equal(drawer2.querySelector('th[data-warehouse-col="roe"]')?.getAttribute('data-warehouse-col-type'), 'number');
    assert.match(drawer2.querySelector('[data-warehouse-parquet-freshness]')?.textContent || '', /Parquet · 未镜像/);
  } finally {
    handle?.dispose?.();
    await flush();
    if (prevFetch) Object.defineProperty(globalThis, 'fetch', prevFetch);
    else delete globalThis.fetch;
    if (prevNavigator) Object.defineProperty(globalThis, 'navigator', prevNavigator);
    else delete globalThis.navigator;
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});

test('DataHubCenterWorkspace renders live FinOps lake hit-rate & circuit-breaker strip and degrades gracefully on 404', async (t) => {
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
    for (let i = 0; i < 8; i += 1) await new Promise((r) => setTimeout(r, 0));
  };

  let handle = null;
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?dhc_rel=${Date.now()}`);
    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'p2-dhc-reliability' });
    await flush();

    // 1. Live fetch returning hit_rate + open & half_open circuit breakers
    const liveFetcher = async (url) => {
      const href = String(url);
      if (href.includes('/api/research/data/reliability')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            hit_rate: {
              local_hits: 85,
              upstream_calls: 15,
              total_requests: 100,
              lake_hit_rate: 0.85,
            },
            circuit_breakers: {
              'tushare:daily_bars': {
                state: 'open',
                available: false,
                failures_in_window: 5,
                remaining_cooldown_seconds: 42.3,
                last_error: 'vendor_rate_limited',
              },
              'akshare:news': {
                state: 'half_open',
                available: true,
                failures_in_window: 2,
                remaining_cooldown_seconds: 0,
                last_error: 'provider_timeout',
              },
              'wind:quotes': {
                state: 'closed',
                available: true,
                failures_in_window: 0,
                remaining_cooldown_seconds: 0,
                last_error: null,
              },
            },
          }),
        };
      }
      if (href.includes('/api/research/data/catalog')) {
        return { ok: true, status: 200, json: async () => ({ sources: [], capabilities: [], bindings: [] }) };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    };

    handle.render({
      children: h(shell.DataHubCenterWorkspace, {
        initialModule: 'quality',
        fetcher: liveFetcher,
      }),
    });
    await flush();

    const strip = container.querySelector('[data-datahub-reliability-strip]');
    assert.ok(strip, 'FinOps reliability strip should render when /api/research/data/reliability returns 200');
    assert.equal(container.querySelectorAll('[data-datahub-reliability-strip]').length, 1);
    assert.equal(container.querySelector('[data-datahub-hit-rate]')?.textContent, '85.0%');
    assert.match(container.querySelector('[data-datahub-hit-counts]')?.textContent || '', /85 \/ 15/);

    const openBadge = container.querySelector('[data-datahub-circuit-badge="tushare:daily_bars"]');
    assert.ok(openBadge, 'Open circuit breaker badge must render');
    assert.equal(openBadge.getAttribute('data-circuit-state'), 'open');
    assert.match(openBadge.textContent || '', /熔断/);

    const halfOpenBadge = container.querySelector('[data-datahub-circuit-badge="akshare:news"]');
    assert.ok(halfOpenBadge, 'Half-open circuit breaker badge must render');
    assert.equal(halfOpenBadge.getAttribute('data-circuit-state'), 'half_open');
    assert.match(halfOpenBadge.textContent || '', /半开探测/);

    assert.equal(
      container.querySelector('[data-datahub-circuit-badge="wind:quotes"]'),
      null,
      'Closed breaker should not clutter active breaker badges when open/half-open breakers exist',
    );

    // 2. Graceful 404 degradation when reliability endpoint is absent
    const container2 = documentObj.createElement('div');
    documentObj.body.appendChild(container2);
    const handle2 = shell.mountResearchShell(container2, { marker: 'p2-dhc-reliability-404' });
    try {
      const missingFetcher = async (url) => {
        if (String(url).includes('/api/research/data/catalog')) {
          return { ok: true, status: 200, json: async () => ({ sources: [], capabilities: [], bindings: [] }) };
        }
        return { ok: false, status: 404, json: async () => ({}) };
      };
      handle2.render({
        children: h(shell.DataHubCenterWorkspace, {
          initialModule: 'quality',
          fetcher: missingFetcher,
        }),
      });
      await flush();
      assert.equal(
        container2.querySelector('[data-datahub-reliability-strip]'),
        null,
        'Missing /api/research/data/reliability endpoint must degrade gracefully without rendering strip',
      );
    } finally {
      handle2?.dispose?.();
      await flush();
    }
  } finally {
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});

test('GlassModal A11y Focus Trap guards minimal FakeDOM (no closest/contains), traps Tab/Shift+Tab & focusin escape, and restores focus on close', async (t) => {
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
  // Wire minimal activeElement tracking on DomElement.prototype.focus (deliberately WITHOUT .closest or .contains!)
  documentObj.activeElement = documentObj.body;
  const origFocus = windowObj.HTMLElement.prototype.focus;
  windowObj.HTMLElement.prototype.focus = function focus() {
    documentObj.activeElement = this;
  };
  class KeyEvent extends windowObj.Event {
    constructor(type, init = {}) {
      super(type, init);
      this.key = init.key || '';
      this.shiftKey = Boolean(init.shiftKey);
      this.defaultPrevented = false;
    }
    preventDefault() {
      this.defaultPrevented = true;
    }
  }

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
    for (let i = 0; i < 6; i += 1) await new Promise((r) => setTimeout(r, 0));
  };

  let handle = null;
  try {
    const shell = await import(`${pathToFileURL(SHELL_DIST_ENTRY).href}?glass_trap=${Date.now()}`);
    const container = documentObj.createElement('div');
    documentObj.body.appendChild(container);
    handle = shell.mountResearchShell(container, { marker: 'glass-modal-trap' });
    await flush();

    let open = false;
    const renderScene = () => {
      handle.render({
        children: h(
          'div',
          null,
          h('button', { id: 'outside-trigger', type: 'button' }, '打开弹窗'),
          h('button', { id: 'outside-stray', type: 'button' }, '外部按钮'),
          h(
            shell.GlassModal,
            {
              title: '焦点陷阱验证',
              open,
              onClose: () => {
                open = false;
                renderScene();
              },
              footer: h(shell.Button, { id: 'trap-ok', variant: 'primary' }, '保存'),
            },
            h('input', { id: 'trap-input', type: 'text' }),
          ),
        ),
      });
    };
    renderScene();
    await flush();

    const trigger = container.querySelector('#outside-trigger');
    const stray = container.querySelector('#outside-stray');
    trigger.focus();
    assert.equal(documentObj.activeElement, trigger);

    open = true;
    renderScene();
    await flush();

    const dialogEl = container.querySelector('dialog.rwb-dialog');
    assert.ok(dialogEl);
    assert.equal(dialogEl.getAttribute('data-focus-trap'), 'true');
    const closeBtn = dialogEl.querySelector('.rwb-dialog-close-btn');
    const okBtn = dialogEl.querySelector('#trap-ok');
    assert.equal(documentObj.activeElement, closeBtn);

    // Shift+Tab on first focusable wraps to last (#trap-ok) even without .closest/.contains
    closeBtn.dispatchEvent(new KeyEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true }));
    assert.equal(documentObj.activeElement, okBtn);

    // Tab on last focusable wraps back to first (closeBtn)
    okBtn.dispatchEvent(new KeyEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true }));
    assert.equal(documentObj.activeElement, closeBtn);

    // focusin escape outside dialog is pulled back inside the modal
    stray.focus();
    assert.equal(documentObj.activeElement, stray);
    stray.dispatchEvent(new windowObj.Event('focusin', { bubbles: true }));
    assert.equal(documentObj.activeElement, closeBtn);

    // Closing modal restores focus to previously active #outside-trigger
    open = false;
    renderScene();
    await flush();
    assert.equal(documentObj.activeElement, trigger);
  } finally {
    windowObj.HTMLElement.prototype.focus = origFocus;
    handle?.dispose?.();
    await flush();
    for (const [k, desc] of prev) {
      if (desc) Object.defineProperty(globalThis, k, desc);
      else delete globalThis[k];
    }
  }
});
