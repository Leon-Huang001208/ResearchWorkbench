import assert from 'node:assert/strict';
import test from 'node:test';
import { readFile } from 'node:fs/promises';

const root = new URL('../../app/research_web/ui/', import.meta.url);
const modules = await Promise.all(['markdown.mjs', 'core.mjs', 'views.mjs'].map(async (file) => {
  try { return await import(new URL(file, root)); } catch (error) {
    if (error.code === 'ERR_MODULE_NOT_FOUND') return {};
    throw error;
  }
}));
const [markdown, core, views] = modules;
const dataCatalog = await import(new URL('data-catalog.mjs', root));

test('Markdown retains fence lines with non-whitespace suffixes as escaped code', () => {
  for (const fence of ['```', '~~~', '````', '~~~~']) {
    for (const suffix of ['python', ' trailing words', ' <script>alert("x")</script>']) {
      const body = ['before', fence + suffix, 'after'];
      const source = [fence + 'text', ...body, fence, 'outside'].join('\n');
      const escapedBody = body.join('\n').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
      assert.equal(markdown.renderMarkdown(source), `<pre><code class="language-text">${escapedBody}</code></pre>\n<p>outside</p>`);
    }
  }
});

test('Markdown closes code with sufficient same-kind fences and optional whitespace', () => {
  for (const fence of ['```', '~~~', '````', '~~~~']) {
    for (const closing of [fence, fence + ' \t', ' \t' + fence + fence[0] + ' \t']) {
      const otherKind = fence[0] === '`' ? '~~~~' : '````';
      const body = ['<tag> & "quoted"', fence.slice(1), otherKind];
      assert.equal(
        markdown.renderMarkdown([fence, ...body, closing, 'outside'].join('\n')),
        `<pre><code>&lt;tag&gt; &amp; &quot;quoted&quot;\n${fence.slice(1)}\n${otherKind}</code></pre>\n<p>outside</p>`,
      );
    }
  }
});

test('a stalled response body times out once and leaves writes explicitly unconfirmed', async () => {
  let calls = 0;
  const api = core.createAPI({ requestTimeoutMs: 10, logger() {}, fetcher: async () => {
    calls++;
    return { ok: true, status: 200, json: () => new Promise(() => {}) };
  } });
  await assert.rejects(api.message('s1', { text: '草稿' }, 'same-key'), error => error.code === 'request_timeout');
  assert.equal(calls, 1);
});

test('stop remains available during a pending ordinary action and deduplicates stop clicks', async () => {
  let finishAction; let finishCancel; let cancels = 0;
  const detail = { id: 's1', mode: 'fingpt', status: 'running', can_cancel: true, messages: [] };
  const control = core.createController({ api: {
    detail: async () => detail,
    cancel: async () => { cancels++; await new Promise(resolve => { finishCancel = resolve; }); detail.status = 'cancelled'; detail.can_cancel = false; return { accepted: true }; },
  } });
  await control.open({ page: 'fingpt', sessionId: 's1' });
  const action = control.action(() => new Promise(resolve => { finishAction = resolve; }));
  try {
    const stopped = control.cancel();
    assert.equal(control.state.stopping, true);
    await control.cancel(); assert.equal(cancels, 1);
    finishCancel(); await stopped;
    assert.equal(control.state.detail.status, 'cancelled');
    assert.equal(control.state.stopping, false);
    assert.equal(control.state.busy, true);
  } finally { finishAction(); await action; }
});

test('composer does not disable stop behind ordinary busy state', async () => {
  const { renderComposer } = await import(new URL('composer.mjs', root));
  const html = renderComposer({ page: 'fingpt', busy: true, detail: { status: 'running', can_cancel: true } });
  assert.doesNotMatch(html.match(/<button[^>]*data-cancel[^>]*>/)[0], /disabled/);
  const stopping = renderComposer({ page: 'fingpt', stopping: true, detail: { status: 'running', can_cancel: true } });
  assert.match(stopping, /data-cancel[^>]*disabled/);
  const offline = renderComposer({ page: 'fingpt', runtimeReady: false, detail: { status: 'running', can_cancel: true } });
  assert.match(offline, /data-cancel[^>]*disabled/);
});

test('canonical native plan uses the current plan tab and hides stale compatibility items', async () => {
  const { renderContextPanel } = await import(new URL('shell.mjs', root));
  const detail = { research_plan: { turn: 2, seq: 1, status: 'available', history_complete: true,
    items: [{ content: 'canonical <item>', status: 'pending' }] }, plan: { todos: [{ content: 'stale', status: 'completed' }] } };
  const html = renderContextPanel({ detail, selectedTab: 'plan' });
  assert.match(html, /canonical &lt;item&gt;/);
  assert.doesNotMatch(html, /stale/);
  assert.match(views.renderResearchPlan({ ...detail, plan_error: 'stale error' }), /canonical &lt;item&gt;/);
  assert.doesNotMatch(renderContextPanel({ detail, selectedTab: 'activity' }), /canonical &lt;item&gt;/);
  assert.match(views.renderResearchPlan({ ...detail, research_plan: { status: 'incomplete', history_complete: false, items: [] } }), /历史不完整/);
  assert.doesNotMatch(views.renderResearchPlan({ ...detail, research_plan: { status: 'incomplete', history_complete: false, items: [] } }), /stale/);
});

test('native research plan stays separate from delivery and escapes original content', () => {
  const detail = { status: 'cancelled', plan: { turn: 3, seq: 9, version: '3:9', todos: [
    { content: '<img src=x>', status: 'completed' }, { content: 'B', status: 'in_progress' },
  ] } };
  const html = views.renderResearchPlan(detail);
  assert.match(html, /原生研究计划/);
  assert.match(html, /&lt;img src=x&gt;/);
  assert.match(html, /已取消/);
  assert.match(html, /不代表文件交付完成/);
  assert.match(html, /不证明并行执行/);
  assert.doesNotMatch(html, /<img src=x>/);
  assert.equal(views.renderResearchPlan({}), '');
  assert.equal(views.renderResearchPlan({ plan: null }), '');
  assert.match(views.renderResearchPlan({ plan_history_incomplete: true }), /历史不完整/);
  assert.match(views.renderResearchPlan({ plan_error: 'bad', plan: detail.plan }), /role="alert"/);
  assert.doesNotMatch(views.renderResearchPlan({ plan_error: 'bad', plan: detail.plan }), /&lt;img/);
});

test('research attachment picker accepts all three Office document formats', async () => {
  const { renderComposer } = await import(new URL('composer.mjs', root));
  const html = renderComposer({ page: 'fingpt' });
  const accept = html.match(/id="file-input"[^>]*accept="([^"]+)"/)[1].split(',');
  for (const suffix of ['.docx', '.xlsx', '.pptx']) assert.ok(accept.includes(suffix));
});

test('Office file actions and precise editor preserve escaped content and calculation limits', () => {
  const file = { id: 'a'.repeat(24), name: '验收.xlsx', size: 100, url: '/api/research/sessions/s/files/f/download' };
  assert.match(views.renderFiles([file]), /data-document-open/);
  const result = { status: 'completed', format: 'xlsx', mode: 'file', sha256: 'b'.repeat(64),
    document: { calculation: 'not_recalculated', sheets: [{ name: 'Inputs', rows: [['<img src=x>'], [2]] }] } };
  const targets = views.documentTargets(result);
  assert.deepEqual(targets[1].change, { kind: 'cell', sheet: 'Inputs', cell: 'A2' });
  const html = views.renderDocumentEditor({ file, result });
  assert.match(html, /公式未重算/);
  assert.match(html, /保存新版本/);
  assert.match(html, /&lt;img src=x&gt;/);
  assert.doesNotMatch(html, /<img src=x>/);
  assert.match(html, /data-document-revision/);
  assert.equal(views.documentEditValue('000001', 'string'), '000001');
  assert.equal(views.documentEditValue('true', 'boolean'), true);
  assert.equal(views.documentEditValue('7', 'number'), 7);
  assert.throws(() => views.documentEditValue('not a number', 'number'));
  const retained = views.renderDocumentEditor({ file, result, busy: true, error: '原生未就绪', draft: {
    target: 1, value: '000001', value_type: 'string', mode: 'native',
  } });
  assert.match(retained, /000001<\/textarea>/);
  assert.match(retained, /value="1" selected/);
  assert.match(retained, /value="native" selected/);
});

test('Office generation uses structured fields and preserves textual identifiers', () => {
  const word = views.documentCreationPayload({ format: 'docx', title: 'Word 验收报告',
    paragraphs: '这段内容保持不变。\n报告版本 A。', table: '项目\t数值\n样本\t2' });
  assert.deepEqual(word.content.tables, [[['项目', '数值'], ['样本', '2']]]);
  const excel = views.documentCreationPayload({ format: 'xlsx', sheet1_name: 'Inputs', sheet1_rows: '数值\n2\n3',
    sheet2_name: 'Summary', sheet2_rows: '合计\t=SUM(Inputs!A2:A3)\n000001\t7' });
  assert.equal(excel.content.sheets[0].rows[1][0], 2);
  assert.equal(excel.content.sheets[1].rows[1][0], '000001');
  assert.equal(excel.content.sheets[1].rows[0][1], '=SUM(Inputs!A2:A3)');
  assert.match(views.renderDocumentEditor({ creating: 'docx', file: { name: '新建 Word' } }), /document-create-form/);
  assert.equal(views.documentCreationPayload({ format: 'docx', mode: 'native', title: 'Word 验收报告' }).mode, 'native');
  assert.match(views.renderDocumentEditor({ creating: 'docx', file: { name: '新建 Word' }, draft: { mode: 'native' } }), /value="native" selected/);
});
const session = (id = 's1', extra = {}) => ({ id, title: '真实会话', mode: 'fingpt', status: 'idle', messages: [], activities: [], subagents: [], files: [], approvals: [], questions: [], ...extra });

test('Markdown renders real headings, paragraphs, code, lists, tables and source links', () => {
  assert.equal(typeof markdown.renderMarkdown, 'function');
  const result = markdown.renderMarkdown('# 研究\n\n**利润** 与 `cash`\n\n- 第一\n- 第二\n\n```python\nx < 2\n```\n\n[来源](https://example.com/report)\n\n| 项目 | 值 |\n| --- | --- |\n| 收入 | 10 |');
  for (const expected of ['<h1>研究</h1>', '<strong>利润</strong>', '<code>cash</code>', '<ul>', '<li>第二</li>', '<pre>', 'x &lt; 2', 'rel="noopener noreferrer"', '<table>', '<td>收入</td>']) assert.ok(result.includes(expected), expected);
});

test('Markdown treats HTML as text and refuses active or credential URLs', () => {
  assert.equal(typeof markdown.renderMarkdown, 'function');
  const result = markdown.renderMarkdown('<img src=x onerror=alert(1)>\n\n[x](javascript:alert) [x](data:text/html,test) [x](https://u:p@example.com)');
  assert.doesNotMatch(result, /<img|href="(?:javascript|data):|href="https:\/\/u:p/);
  assert.match(result, /&lt;img/);
  assert.equal(markdown.safeURL('//evil.test/x'), null);
  assert.equal(markdown.safeURL('/api/research/sessions/s/files/f'), '/api/research/sessions/s/files/f');
  assert.equal(markdown.safeURL('/\\evil.test'), null);
});

test('Markdown angle destinations support sources without relaxing URL safety', () => {
  const html = markdown.renderMarkdown('| 来源 | 类型 |\n| --- | --- |\n| [官网](<https://example.com/report>) | 官网 |');
  assert.match(html, /href="https:\/\/example.com\/report"/);
  for (const destination of ['javascript:alert', 'data:text/html,test', '//evil.test', 'https://u:p@example.com']) {
    assert.doesNotMatch(markdown.renderMarkdown(`[来源](<${destination}>)`), /<a /);
  }
});

test('conversation artifact links resolve only exact verified files in the same session', () => {
  const id = 'a'.repeat(24), url = `/api/research/sessions/s/files/${id}/download`;
  const file = { id, name: 'report.md', path: 'outputs/report.md', valid: true, url };
  const detail = { id: 's', mode: 'claw', messages: [{ role: 'assistant', text: '[报告](<outputs/report.md>)' }], files: [file], delivery: { files: [file] } };
  assert.match(views.renderConversation(detail), new RegExp(`href="${url}"`));
  for (const change of [
    { files: [] }, { delivery: null }, { id: 'other' },
    { delivery: { files: [{ ...file, valid: false }] } },
    { delivery: { files: [file, { ...file, id: 'b'.repeat(24) }] } },
    { delivery: { files: [{ ...file, url: url.replace('/s/', '/foreign/') }] } },
  ]) assert.doesNotMatch(views.renderConversation({ ...detail, ...change }), /<a /);
  for (const path of ['../outputs/report.md', 'outputs/../report.md', 'outputs/%2e%2e/report.md', '//evil.test/report.md']) {
    const bad = { ...file, path };
    assert.doesNotMatch(views.renderConversation({ ...detail, messages: [{ role: 'assistant', text: `[报告](<${path}>)` }], files: [bad], delivery: { files: [bad] } }), /<a /);
  }
  const code = { ...detail, messages: [{ role: 'assistant', text: '`[报告](<outputs/report.md>)`\n\n```md\n[报告](<outputs/report.md>)\n```' }] };
  assert.doesNotMatch(views.renderConversation(code), /<a /);
  assert.doesNotMatch(markdown.renderMarkdown('[报告](outputs/report.md)'), /<a /);
});

test('research replies reject stale relative and API aliases and expose the exact checked version', () => {
  const prefix='/api/research/sessions/s/files/';
  const current={id:'a'.repeat(24),name:'checked.html',path:'outputs/report-versions/v/checked.html',sha256:'1'.repeat(64),url:prefix+'a'.repeat(24)+'/download'};
  const stale={id:'b'.repeat(24),name:'friendly.html',path:'outputs/friendly.html',valid:true,url:prefix+'b'.repeat(24)+'/download'};
  const detail={id:'s',mode:'fingpt',status:'completed',files:[current,stale],delivery:{files:[stale]},research_quality:{status:'incomplete'},research_report:{content_sha256:'2'.repeat(64)},research_report_delivery:{status:'bound',version_id:'v',report_content_sha256:'2'.repeat(64),files:[current],aliases:{[current.path]:current.url}},messages:[{role:'user',text:'研究'},{role:'assistant',text:`[旧版](outputs/friendly.html) [直接旧版](${stale.url}) [来源](https://example.com/source)`}]};
  const rendered=views.renderConversation(detail);
  assert.doesNotMatch(rendered,new RegExp(`href="${stale.url}"`));
  assert.match(rendered,new RegExp(`href="${current.url}"`));
  assert.match(rendered,/Host核对的报告文件/);
  assert.match(rendered,/href="https:\/\/example.com\/source"/);
  assert.doesNotMatch(views.renderConversation({...detail,research_report_delivery:{status:'unavailable',files:[],aliases:{}}}),/href="\/api\/research\/sessions/);
  assert.doesNotMatch(views.renderConversation({...detail,research_report:{content_sha256:'3'.repeat(64)}}),/href="\/api\/research\/sessions/);
  for (const path of [`/x/..${stale.url}`,`http://127.0.0.1:8088/x/..${stale.url}`,stale.url.replace('/api/','/%61pi/'),stale.url.replace('/api/','/%2561pi/')]) {
    const attacked={...detail,research_report_delivery:{status:'unavailable',files:[],aliases:{}},messages:[{role:'assistant',text:`[旧版](${path})`}]};
    assert.doesNotMatch(views.renderConversation(attacked),/<a /);
  }
  const jsonFile={...stale,name:'research-report.json'};
  assert.doesNotMatch(views.renderConversation({...detail,files:[jsonFile],research_report_delivery:{},messages:[{role:'assistant',text:`[底稿](${stale.url})`}]}),/<a /);
  const bound = {...detail.research_report_delivery, aliases:{[current.url]:current.url}};
  for (const origin of ['https://127.0.0.1:13081','http://localhost:3081','https://[::1]:13081']) {
    const repaired=views.renderConversation({...detail,research_report_delivery:bound,messages:[{role:'assistant',text:`[本轮报告](${origin}${current.url})`}]});
    assert.match(repaired,new RegExp(`href="${current.url}"[^>]*>本轮报告</a>`));
    assert.doesNotMatch(repaired,new RegExp(`href="${origin.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')}`));
  }
  for (const path of [`https://evil.example${current.url}`,`https://user@localhost:3081${current.url}`,`https://localhost:3081/x/..${current.url}`,`https://localhost:3081${current.url}?download=1`,`https://localhost:3081${stale.url}`]) {
    const rejected=views.renderConversation({...detail,research_report_delivery:bound,messages:[{role:'assistant',text:`[错误入口](${path})`}]});
    assert.doesNotMatch(rejected,/>错误入口<\/a>/);
  }
});

test('routing accepts only product routes and safely round trips session identifiers', () => {
  assert.equal(typeof core.parseRoute, 'function');
  assert.deepEqual(core.parseRoute('#/claw?session=a%2Fb'), { page: 'claw', sessionId: 'a/b' });
  assert.deepEqual(core.parseRoute('#/market'), { page: 'market', sessionId: null, marketView: 'dashboard', marketBoardId: null });
  assert.deepEqual(core.parseRoute('#/unknown-product-route'), { page: 'fingpt', sessionId: null });
  assert.equal(core.legacyRouteTarget('#/history?mode=fingpt'), '#/fingpt?view=ask');
  assert.equal(core.legacyRouteTarget('#/history?view=active&mode=fingpt'), '#/fingpt?view=ask');
  assert.ok(!core.legacyRouteTarget('#/history?mode=fingpt&view=deleted'));
  assert.ok(!core.legacyRouteTarget('#/history?mode=claw'));
  assert.deepEqual(core.parseRoute('#/history?mode=claw&view=deleted'), { page: 'history', sessionId: null, historyMode: 'claw', historyView: 'deleted' });
  assert.deepEqual(core.parseRoute('#/history?mode=unknown&view=unknown'), { page: 'history', sessionId: null, historyMode: null, historyView: 'active' });
  assert.deepEqual(core.parseRoute('#/settings?connection=ifind'), { page: 'settings', sessionId: null, settingsSection: 'data', connectionId: 'ifind', legacySettingsConnection: true });
  assert.deepEqual(core.parseRoute('#/settings?connection=../../runtime'), { page: 'settings', sessionId: null, settingsSection: 'general' });
  assert.equal(core.sessionHash(session('a/b')), '#/fingpt?session=a%2Fb');
});

test('API encodes paths, includes idempotency, and exposes structured errors without logging bodies', async () => {
  assert.equal(typeof core.createAPI, 'function');
  const calls = []; const logs = [];
  const api = core.createAPI({ fetcher: async (...args) => { calls.push(args); return new Response(JSON.stringify({ accepted: true }), { status: 202 }); }, logger: (...args) => logs.push(args) });
  await api.message('a/b', { text: 'private prompt' }, 'unique-key');
  assert.equal(calls[0][0], '/api/research/sessions/a%2Fb/messages');
  assert.equal(calls[0][1].headers['Idempotency-Key'], 'unique-key');
  assert.equal(calls[0][1].credentials, 'same-origin');
  assert.equal(logs.some((line) => JSON.stringify(line).includes('private prompt')), false);
  const bad = core.createAPI({ fetcher: async () => new Response(JSON.stringify({ error: { code: 'runtime_unavailable', message: 'DSH 尚未连接' } }), { status: 503 }), logger() {} });
  await assert.rejects(bad.runtime(), (error) => error.message === 'DSH 尚未连接' && error.code === 'runtime_unavailable');
  const quotaExceeded = core.createAPI({
    fetcher: async () => new Response(JSON.stringify({
      error: 'storage_quota_exceeded',
      message: '个人服务端空间配额已满，请清理历史文件或联系管理员扩容。',
    }), { status: 507 }),
    logger() {},
  });
  await assert.rejects(
    quotaExceeded.testDeliveryChannel('ch-1', 'k-1'),
    (error) => error.message === '个人服务端空间配额已满，请清理历史文件或联系管理员扩容。'
      && error.code === 'storage_quota_exceeded'
      && error.status === 507,
  );
});

test('API does not assume success for malformed responses or transport failures', async () => {
  assert.equal(typeof core.createAPI, 'function');
  const malformed = core.createAPI({ fetcher: async () => new Response('<html>proxy</html>'), logger() {} });
  await assert.rejects(malformed.sessions(), /响应格式/);
  const offline = core.createAPI({ fetcher: async () => { throw new TypeError('secret internal details'); }, logger() {} });
  await assert.rejects(offline.runtime(), /网络/);
});

test('data probe polling handles completion, failure, malformed status and timeout', async () => {
  assert.equal(typeof core.waitForDataProbe, 'function');
  const statuses = [{ status: 'checking' }, { status: 'completed', health: 'healthy' }];
  const completed = await core.waitForDataProbe(async () => statuses.shift(), 'probe-1', { delay: 0 });
  assert.equal(completed.health, 'healthy');

  const failed = await core.waitForDataProbe(async () => ({ status: 'failed', health: 'unavailable' }), 'probe-2', { delay: 0 });
  assert.equal(failed.status, 'failed');

  await assert.rejects(core.waitForDataProbe(async () => ({ health: 'healthy' }), 'probe-3', { delay: 0 }), /响应格式异常/);
  await assert.rejects(core.waitForDataProbe(async () => ({ status: 'queued' }), 'probe-4', { maxAttempts: 2, delay: 0 }), /仍在进行/);
});

test('integration batch polling budget covers the serialized probe worst case', () => {
  assert.ok(core.INTEGRATION_BATCH_MAX_ATTEMPTS > 1);
  assert.ok(core.INTEGRATION_BATCH_POLL_INTERVAL_MS > 0);
  const pollingWindowMs = (core.INTEGRATION_BATCH_MAX_ATTEMPTS - 1) * core.INTEGRATION_BATCH_POLL_INTERVAL_MS;
  assert.ok(pollingWindowMs >= 21 * 20 * 1000);
});

test('controller preserves draft on failed sends and retries with the same idempotency key', async () => {
  assert.equal(typeof core.createController, 'function');
  const keys = []; let failures = 1;
  const api = { detail: async () => session(), sessions: async () => ({ items: [] }), message: async (_id, _body, key) => { keys.push(key); if (failures--) throw new Error('DSH 离线'); return { accepted: true }; } };
  const controller = core.createController({ api, makeID: () => 'stable-id' });
  await controller.open({ page: 'fingpt', sessionId: 's1' });
  controller.setDraft('真实问题');
  await controller.send();
  assert.equal(controller.state.draft, '真实问题');
  assert.match(controller.state.error, /DSH 离线/);
  await controller.send();
  assert.deepEqual(keys, ['stable-id', 'stable-id']);
  assert.equal(controller.state.draft, '');
  assert.equal(controller.state.detail.messages.length, 0, 'no fabricated assistant or optimistic message');
});

test('controller restores only explicit draft text and attachments after reload, isolated by session', async () => {
  const data = new Map(); const storage = { getItem: key => data.get(key) ?? null, setItem: (key, value) => data.set(key, value) };
  const api = { detail: async id => session(id), message: async () => ({ accepted: true }) };
  const first = core.createController({ api, draftStorage: storage });
  await first.open({ page: 'claw', sessionId: 'receiver' });
  first.setDraft('保留未发送问题'); first.addAttachments([{ id: 'owned-file', name: 'reference.md' }]);
  first.setTools(['private-tool']);
  const reload = core.createController({ api, draftStorage: storage });
  await reload.open({ page: 'claw', sessionId: 'other' });
  assert.equal(reload.state.draft, ''); assert.deepEqual(reload.state.attachments, []);
  await reload.open({ page: 'claw', sessionId: 'receiver' });
  assert.equal(reload.state.draft, '保留未发送问题');
  assert.deepEqual(reload.state.attachments, [{ id: 'owned-file', name: 'reference.md' }]);
  assert.deepEqual(reload.state.toolIds, []);
  await reload.send();
  const afterSend = core.createController({ api, draftStorage: storage });
  await afterSend.open({ page: 'claw', sessionId: 'receiver' });
  assert.equal(afterSend.state.draft, ''); assert.deepEqual(afterSend.state.attachments, []);
});

test('draft storage rejects oversized writes visibly without replacing the last valid copy', async () => {
  const data = new Map(); const events = []; const storage = { getItem: key => data.get(key) ?? null, setItem: (key, value) => data.set(key, value) };
  const api = { detail: async id => session(id) };
  const first = core.createController({ api, draftStorage: storage, logger: event => events.push(event) });
  await first.open({ page: 'claw', sessionId: 'receiver' }); first.setDraft('保留文字');
  first.addAttachments(Array.from({ length: 101 }, (_, i) => ({ id: `file-${i}`, name: `${i}.md` })));
  assert.equal(first.state.attachments.length, 101);
  assert.match(first.state.error, /无法保存/); assert.ok(events.includes('draft_storage_write_failed'));
  const reload = core.createController({ api, draftStorage: storage });
  await reload.open({ page: 'claw', sessionId: 'receiver' });
  assert.equal(reload.state.draft, '保留文字'); assert.deepEqual(reload.state.attachments, []);
});

test('controller ignores stale session loads and SSE events after navigating away', async () => {
  assert.equal(typeof core.createController, 'function');
  let resolveFirst; const streams = [];
  const api = { detail: (id) => id === 'first' ? new Promise((resolve) => { resolveFirst = resolve; }) : Promise.resolve(session(id)), events: (id, handlers) => { streams.push({ id, handlers, closed: false }); const stream = streams.at(-1); return () => { stream.closed = true; }; } };
  const controller = core.createController({ api });
  const first = controller.open({ page: 'fingpt', sessionId: 'first' });
  await controller.open({ page: 'fingpt', sessionId: 'second' });
  resolveFirst(session('first')); await first;
  assert.equal(controller.state.detail.id, 'second');
  await controller.open({ page: 'history', sessionId: null });
  streams[0].handlers.snapshot(session('second', { title: 'stale' }));
  assert.equal(controller.state.detail, null);
  assert.equal(streams[0].closed, true);
});

test('reconnection reloads a snapshot without resubmitting messages', async () => {
  assert.equal(typeof core.createController, 'function');
  let handlers; let reads = 0; let sends = 0;
  const api = { detail: async () => { reads++; return session(); }, events: (_id, callbacks) => { handlers = callbacks; return () => {}; }, message: async () => { sends++; } };
  const controller = core.createController({ api });
  await controller.open({ page: 'fingpt', sessionId: 's1' });
  handlers.error('事件连接已断开');
  assert.match(controller.state.streamError, /断开/);
  await handlers.open();
  assert.equal(reads, 2); assert.equal(sends, 0);
  assert.equal(controller.state.streamError, '');
});

test('file previews only use scoped same-origin file endpoints and sandbox HTML', () => {
  assert.equal(typeof views.renderFiles, 'function');
  const result = views.renderFiles([{ id: '1', name: '<unsafe>.html', mime: 'text/html', size: 12, url: '/api/research/sessions/s/files/1', preview_url: '/api/research/sessions/s/files/1/preview' }], '1');
  assert.match(result, /sandbox=""/);
  assert.match(result, /&lt;unsafe&gt;/);
  assert.match(result, /download/);
  assert.doesNotMatch(views.renderFiles([{ id: 'x', name: 'bad', url: 'https://evil.test/file', preview_url: 'javascript:alert(1)' }], 'x'), /href="https:\/\/evil|<iframe/);
});

test('session view is honest when empty and safely renders activity, approvals and questions', () => {
  assert.equal(typeof views.renderConversation, 'function');
  const result = views.renderConversation(session('s1', { messages: [{ role: 'assistant', text: '**真实答案**' }], activities: [{ id: 'a', type: 'tool', title: '检索', status: 'running', detail: '<script>x</script>' }], approvals: [{ id: 'p', title: '运行命令', detail: '需要授权' }], questions: [{ id: 'q', text: '研究期间？' }] }));
  assert.match(result, /<strong>真实答案<\/strong>/);
  assert.match(result, /data-approval="p"/);
  assert.match(result, /研究期间/);
  assert.doesNotMatch(result, /<script>|Claim|Evidence|Quality Gate|4 \/ 6/);
  assert.match(views.renderConversation(session()), /尚无消息/);
});

test('conversation distinguishes user and FinGPT messages without visible avatars or bylines', () => {
  const result = views.renderConversation(session('s1', { messages: [
    { role: 'user', text: '请分析现金流' },
    { role: 'assistant', text: '先看经营现金流。' },
  ] }));
  assert.match(result, /<article class="message user" aria-label="用户消息"><div class="markdown">/);
  assert.match(result, /<article class="message assistant" aria-label="FinGPT 回复"><div class="markdown">/);
  assert.doesNotMatch(result, /message-byline|class="avatar"|<strong>你<\/strong>|Research Workbench/);
});

test('conversation attributes assistant replies to the active research mode', () => {
  const assistant = [{ role: 'assistant', text: '真实回复' }];
  assert.match(views.renderConversation(session('fin', { mode: 'fingpt', messages: assistant })), /aria-label="FinGPT 回复"/);
  assert.match(views.renderConversation(session('claw', { mode: 'claw', messages: assistant })), /aria-label="Claw 回复"/);
  assert.match(views.renderConversation(session('other', { mode: 'other', messages: assistant })), /aria-label="助手回复"/);
});

test('conversation groups each answer into process, body with reference tags, and action bar', () => {
  const detail = session('s1', {
    status: 'completed',
    messages: [
      { id: 'u1', role: 'user', text: '真实问题', seq: 1 },
      { id: 'a1', role: 'assistant', text: '结论见 [doc1]。', seq: 4 },
      { id: 'u2', role: 'user', text: '追问', seq: 5 },
      { id: 'a2', role: 'assistant', text: '追问回答', seq: 8 },
    ],
    activities: [
      { id: 't1', type: 'tool', title: 'web_search', status: 'completed', duration_ms: 1000, seq: 2 },
      { id: 'child:t9', type: 'tool', title: 'web_search', status: 'completed', seq: 3 },
      { id: 't2', type: 'tool', title: 'research_run_script', status: 'failed', error: '真实失败', seq: 6 },
    ],
  });
  const html = views.renderConversation(detail, new Map(), { toolNames: { web_search: '网页检索' } });
  assert.match(html, /研究过程 · 1 步 · 1.0s/);
  assert.match(html, /<strong>网页检索<\/strong>/);
  assert.doesNotMatch(html, /研究过程 · 2 步/);
  assert.match(html, /data-doc-ref="1"/);
  assert.match(html, /data-retry-round="u1"/);
  assert.match(html, /data-copy-answer="a2"/);
  assert.match(html, /data-share-session/);
  assert.match(html, /data-answer-feedback="good" data-message="a2"/);
  assert.match(html, /<details open><summary><span class="activity-dot  failed/);
  assert.match(html, /<details class="answer-process" open>/);
  assert.match(html, /<details class="answer-process"><summary>/);
  const live = views.renderConversation(session('s1', { status: 'running', messages: [{ id: 'u', role: 'user', text: '进行中问题', seq: 1 }], activities: [] }));
  assert.match(live, /正在研究…/);
  assert.doesNotMatch(live, /data-retry-round|data-copy-answer/);
});

test('conversation renders reasoning as a collapsible thinking block and translates adapter errors', () => {
  const detail = session('s1', {
    status: 'completed',
    messages: [
      { id: 'u1', role: 'user', text: '宏观问题', seq: 1 },
      { id: 'a1', role: 'assistant', text: '正文结论。', seq: 3, reasoning: '先拆解变量。' },
    ],
    activities: [],
  });
  const html = views.renderConversation(detail);
  assert.match(html, /<details class="answer-thinking">/);
  assert.match(html, /思考过程/);
  assert.match(html, /先拆解变量。/);
  const streaming = views.renderConversation(session('s1', { status: 'running', messages: [{ id: 'u', role: 'user', text: '问', seq: 1 }, { id: 'a', role: 'assistant', text: '', seq: 2, reasoning: '推理片段' }] }));
  assert.match(streaming, /<details class="answer-thinking" open>/);
  assert.match(streaming, /正在思考…/);
  const failed = views.renderConversation(session('s2', { status: 'failed', error: 'compatible_stream_incomplete', messages: [{ id: 'u', role: 'user', text: '问', seq: 1 }] }));
  assert.match(failed, /模型响应不完整/);
  assert.doesNotMatch(failed, /compatible_stream_incomplete/);
});

test('entrypoint is self hosted and settings do not persist secrets in browser storage', async () => {
  const html = await readFile(new URL('index.html', root), 'utf8');
  const app = await readFile(new URL('app.mjs', root), 'utf8');
  assert.match(html, /type="module" src="\/static\/app.mjs"/);
  assert.doesNotMatch(html, /https:\/\/.*(?:script|stylesheet)/);
  assert.doesNotMatch(app, /localStorage|sessionStorage/);
  assert.match(app, /password/);
});

test('catalog initializes every default resource as pending and passes runtime pending explicitly', async () => {
  const app = await readFile(new URL('app.mjs', root), 'utf8');
  assert.match(app, /const defaultCatalogNames = \['runtime', 'models', 'workspaces', 'sessions', 'capabilities', 'tools', 'reportWorkflows'\];/);
  assert.match(app, /pending:\s*new Set\(defaultCatalogNames\)/);
  const { runtimeLabel } = await import(new URL('shell.mjs', root));
  assert.equal(runtimeLabel({ pending: new Set(['runtime']) }), 'DSH 连接中');
  assert.equal(runtimeLabel({ pending: new Set(), runtime: { execution_mode: 'external' } }), '外部研究宿主');
  assert.match(app, /const runtimePending = catalog\.pending\.has\('runtime'\);/);
  assert.match(app, /const runtimeReady = !runtimePending && catalog\.runtime\?\.connected === true && catalog\.runtime\?\.credential_configured !== false;/);
  assert.match(app, /runtimeReady, runtimePending/);
});

test('FinGPT ask waits for the requested route before painting the legacy workspace', async () => {
  const app = await readFile(new URL('app.mjs', root), 'utf8');
  const controller = core.createController({ api: {} });
  const bootRoute = controller.state.route;
  const ask = core.parseRoute('#/fingpt?view=ask');
  assert.equal(ask.terminal, true);
  assert.ok(!bootRoute.terminal);
  const beforePaint = app.slice(app.indexOf('function render() {'), app.indexOf('accountWorkspace.captureFocus();'));
  assert.match(beforePaint, /if \(state.route === bootRoute && parseRoute\(location.hash\).terminal\) return;/);
  await controller.open(ask);
  assert.notEqual(controller.state.route, bootRoute);
  assert.equal(controller.state.route.terminal, true);
});

test('catalog loader renders before requests and again as every resource settles', async () => {
  const app = await readFile(new URL('app.mjs', root), 'utf8');
  const start = app.indexOf('async function loadCatalog');
  const end = app.indexOf('\nfunction attachFrameworkStream', start);
  const loader = app.slice(start, end);
  assert.match(loader, /async function loadCatalog\(names = defaultCatalogNames\)/);

  const markPending = loader.indexOf('const requests = names.map(name => ({ name, generation: startCatalogRequest(name) }));');
  const renderPending = loader.indexOf('render();', markPending);
  const startRequests = loader.indexOf('await Promise.all(requests.map', renderPending);
  assert.ok(markPending >= 0, 'requested catalog names must be marked pending');
  assert.ok(renderPending > markPending, 'pending state must render after names are marked');
  assert.ok(startRequests > renderPending, 'pending state must render before requests are awaited');
  assert.match(loader, /finally\s*{\s*finishCatalogRequest\(name\);\s*render\(\);\s*}/s);
});

test('connection secrets are cleared immediately after request serialization', async () => {
  const app = await readFile(new URL('app.mjs', root), 'utf8');
  const request = app.indexOf('api.saveSourceConfiguration(sourceId, payload)');
  const clearPayload = app.indexOf('forgetConfigurationSecrets(payload)', request);
  const awaitResult = app.indexOf('await controller.action', request);
  assert.ok(request >= 0 && clearPayload > request);
  assert.ok(clearPayload < awaitResult, 'payload must be cleared before waiting for the response');
  assert.match(app.slice(request, awaitResult), /values\.keys\(\)/);
  assert.match(app, /querySelectorAll\('input\[type="password"\]'\)/);
});

test('connection probe feedback uses health and shared ZhiQiu removal discloses scope', async () => {
  const app = await readFile(new URL('app.mjs', root), 'utf8');
  const settings = await readFile(new URL('settings.mjs', root), 'utf8');
  // These two rules moved into source-connections.mjs; the dispatcher delegates.
  const connections = await readFile(new URL('source-connections.mjs', root), 'utf8');
  assert.match(connections, /current\.health === 'healthy'/);
  assert.match(connections, /知丘研报、公众号与纪要共享/);
  assert.match(app, /sourceConnections\.probe\(/);
  assert.match(settings, /data-model-profiles-root/);
  const { renderSettingsPage } = await import('../../app/research_web/ui/settings.mjs');
  const modelPage = renderSettingsPage({ route: {page: 'settings', settingsSection: 'model'}, hash: '#/settings/model', models: [], runtime: {}, modelFailures: [], connections: {sources: []}, busy: false });
  assert.doesNotMatch(modelPage, /<details/);
  const localPage = renderSettingsPage({ route: {page: 'settings', settingsSection: 'local'}, hash: '#/settings/local', models: [], runtime: {}, modelFailures: [], connections: {sources: []}, busy: false });
  assert.match(localPage, /<details class="local-tabbit-details">/);
  assert.doesNotMatch(app, /current\.status === 'healthy'/);
});

test('a stale refresh never overwrites a newer SSE snapshot', async () => {
  let handlers; let resolveRefresh; let reads = 0;
  const controller = core.createController({ api: {
    detail: async () => ++reads === 1 ? session() : new Promise((resolve) => { resolveRefresh = resolve; }),
    events: (_id, callbacks) => { handlers = callbacks; return () => {}; },
  } });
  await controller.open({ page: 'fingpt', sessionId: 's1' });
  const refresh = controller.refresh();
  handlers.snapshot(session('s1', { messages: [{ role: 'assistant', text: '最新输出' }] }));
  resolveRefresh(session()); await refresh;
  assert.equal(controller.state.detail.messages[0]?.text, '最新输出');
});

test('creation does not force navigation after the user has left the page', async () => {
  let resolveCreate; const navigations = [];
  const controller = core.createController({ api: { create: () => new Promise((resolve) => { resolveCreate = resolve; }) }, onNavigate: (hash) => navigations.push(hash) });
  controller.setDraft('保留的问题');
  const creation = controller.create('fingpt', 'w1');
  await controller.open({ page: 'settings', sessionId: null });
  resolveCreate(session()); await creation;
  assert.deepEqual(navigations, []);
});

test('upgrading opens a Claw session with the real returned draft without sending it', async () => {
  assert.equal(typeof core.createController({ api: {} }).upgrade, 'function');
  const navigations = []; let sends = 0;
  const controller = core.createController({ api: { detail: async (id) => session(id), upgrade: async () => session('claw1', { mode: 'claw', draft: '基于现有会话扩展研究' }), message: async () => { sends++; } }, onNavigate: (hash) => navigations.push(hash) });
  await controller.open({ page: 'fingpt', sessionId: 's1' });
  await controller.upgrade();
  await controller.open(core.parseRoute(navigations[0]));
  assert.equal(controller.state.draft, '基于现有会话扩展研究');
  assert.equal(sends, 0);
});

test('native file download route is accepted and traversal remains blocked', () => {
  assert.equal(views.fileURL('/api/research/sessions/s/files/f/download'), '/api/research/sessions/s/files/f/download');
  assert.equal(views.fileURL('/api/research/sessions/s/files/f/../../runtime'), null);
});

test('API uploads actual files as multipart and sends secrets only in configuration body', async () => {
  const calls = []; const logs = [];
  const api = core.createAPI({ fetcher: async (url, options) => { calls.push([url, options]); return new Response('{}'); }, logger: (...args) => logs.push(args) });
  const file = new File(['contents'], 'input.md', { type: 'text/markdown' });
  await api.upload('s1', [file]);
  assert.equal(calls[0][1].body.getAll('files')[0].name, 'input.md');
  assert.equal(calls[0][1].headers['Content-Type'], undefined);
  await api.configure({ provider: 'deepseek-official', model: 'deepseek-v4-flash', api_key: 'very-private' });
  assert.equal(JSON.parse(calls[1][1].body).api_key, 'very-private');
  assert.doesNotMatch(JSON.stringify(logs), /very-private|contents|input.md/);
});

test('API exposes local MySQL configuration without a password read path', async () => {
  const calls=[];const api=core.createAPI({fetcher:async(url,options)=>{calls.push([url,options]);return new Response(JSON.stringify({configured:true,secret_configured:true}));},logger(){}});
  await api.mysqlConfiguration();
  await api.saveMysqlConfiguration({label:'因子库',host:'db.test',port:3306,user:'reader',charset:'gbk',tls_mode:'required_no_verify',password:'one-shot'});
  await api.deleteMysqlConfiguration();
  assert.deepEqual(calls.map(([url,options])=>[url,options.method]),[
    ['/api/research/data/sources/mysql/configuration','GET'],
    ['/api/research/data/sources/mysql/configuration','PUT'],
    ['/api/research/data/sources/mysql/configuration','DELETE'],
  ]);
  assert.equal(Object.hasOwn(JSON.parse(calls[0][1].body || '{}'),'password'),false);
});

test('API exposes the unified connection center and generic configuration contract', async () => {
  const calls=[];const api=core.createAPI({fetcher:async(url,options)=>{calls.push([url,options]);return new Response('{}');},logger(){}});
  await api.connections();
  await api.sourceConfiguration('ifind');
  await api.saveSourceConfiguration('ifind',{backend:'auto',accounts:[]});
  await api.deleteSourceConfiguration('ifind');
  await api.connectionMigrationPreview();
  await api.migrateConnections({source_ids:['ifind'],confirm:true});
  assert.deepEqual(calls.map(([url,options])=>[url,options.method]),[
    ['/api/research/data/connections','GET'],
    ['/api/research/data/sources/ifind/configuration','GET'],
    ['/api/research/data/sources/ifind/configuration','PUT'],
    ['/api/research/data/sources/ifind/configuration','DELETE'],
    ['/api/research/data/connections/migration-preview','GET'],
    ['/api/research/data/connections/migrations','POST'],
  ]);
});

test('MySQL source detail shows the four-stage local connection state and settings link', () => {
  const html=dataCatalog.renderDataSourceDetail({id:'mysql',name:'用户 MySQL 数据库',family:'datahub',source_type:'database',description:'本机配置',auth_type:'account',dependencies:['PyMySQL','keyring'],markets:['用户数据库'],bindings:[],readiness:{code_exists:true,integration_completed:true,configured:true,dependency_ready:true,allowed:true,callable:false,integration_state:'ready',health:'untested'}},false);
  for(const label of ['未配置','已保存','已检测','可调用']) assert.match(html,new RegExp(label));
  assert.match(html,/href="#\/settings\/data\?connection=mysql"/);
});

test('SSE malformed payload reports errors and closing a stream releases it', () => {
  let source; const errors = []; const snapshots = [];
  class Source {
    constructor(url) { this.url = url; this.handlers = {}; source = this; }
    addEventListener(name, handler) { this.handlers[name] = handler; }
    close() { this.closed = true; }
  }
  const api = core.createAPI({ EventSourceClass: Source, logger() {} });
  const close = api.events('a/b', { error: (error) => errors.push(error), snapshot: (snapshot) => snapshots.push(snapshot), open() {} });
  assert.equal(source.url, '/api/research/sessions/a%2Fb/events');
  source.handlers.snapshot({ data: 'not json' });
  source.handlers.snapshot({ data: JSON.stringify(session()) });
  source.handlers.runtime_error({ data: JSON.stringify({ message: '真实运行失败' }) });
  assert.equal(snapshots.length, 1); assert.equal(errors.length, 2);
  assert.equal(errors[1], '真实运行失败');
  close(); assert.equal(source.closed, true);
});

test('native agent usage, duration and errors are visible without fake measurements', () => {
  const result = views.renderActivities({subagents: [{id:'child', name:'资料Agent', status:'failed', usage:{tokens:123}, duration_ms:2345, error:'<denied>', history_truncated:true}], activities:[{id:'t', title:'research_run_script', status:'completed', duration_ms:1200}]});
  assert.match(result, /123 tokens/);
  assert.match(result, /2\.3 秒/);
  assert.match(result, /1\.2 秒/);
  assert.match(result, /&lt;denied&gt;/);
  assert.match(result, /历史已截断/);
  assert.doesNotMatch(views.renderActivities({subagents:[{id:'unknown',status:'running'}]}), /0 tokens|0\.0 秒/);
});

test('dataset cards show real provenance, range and partial warning without claiming a snapshot is complete', () => {
  assert.equal(typeof views.renderDatasets, 'function');
  const result = views.renderDatasets('session-1', [{
    id: 'dataset-1', name: '<基金净值>', source: 'Eastmoney', source_url: 'https://fund.eastmoney.com/', status: 'partial',
    row_count: 20, requested_range: { start: '2024-01-01', end: '2024-12-31' }, actual_range: { start: '2024-01-02', end: '2024-12-30' },
    pagination_complete: true, pages_fetched: 2, provider_total: 21, retrieved_at: '2026-09-02T09:00:00+08:00', as_of: '2024-12-30',
    missing: ['2024-06-03'], limitations: ['供应商总量与唯一日期数不一致'], files: [{ name: 'rows.csv', sha256: 'a'.repeat(64) }],
  }, {
    id: 'dataset-2', name: '最新资讯', source: 'CLS', status: 'snapshot', row_count: 20, pagination_complete: true,
  }]);
  for (const expected of ['研究资料', '&lt;基金净值&gt;', 'Eastmoney', '请求范围', '实际范围', '20 条', '2 页', '供应商总量 21', '取数时间', '缺失：2024-06-03', '供应商总量与唯一日期数不一致', '资料不完整', '分页已结束，但资料仍不完整', '公开快照，不代表完整历史', '下载 CSV', '下载 JSON', '下载 manifest', 'a'.repeat(64)]) assert.match(result, new RegExp(expected));
  assert.match(result, /截至<\/dt><dd>2024-12-30/);
  assert.match(result, /href="https:\/\/fund\.eastmoney\.com\//);
  assert.doesNotMatch(result, /全量数据完整/);
});

test('dataset downloads only use the current session, safe dataset id and three fixed files', () => {
  assert.equal(typeof views.datasetFileURL, 'function');
  assert.equal(views.datasetFileURL('session-1', 'dataset-1', 'rows.csv'), '/api/research/sessions/session-1/datasets/dataset-1/files/rows.csv');
  for (const value of [
    views.datasetFileURL('session-1', 'dataset-1', 'rows.csv?download=1'),
    views.datasetFileURL('session-1', 'dataset-1', 'manifest.json#fragment'),
    views.datasetFileURL('session-1', 'dataset-1', 'other.txt'),
    views.datasetFileURL('session-1', 'dataset%2Fother', 'rows.json'),
    views.datasetFileURL('session/other', 'dataset-1', 'rows.json'),
  ]) assert.equal(value, null);
  const unsafe = views.renderDatasets('session-1', [{ id: '../dataset', name: '坏资料', source_url: 'javascript:alert(1)', files: [{ name: 'rows.csv', url: 'https://evil.test/download' }] }]);
  assert.doesNotMatch(unsafe, /evil\.test|javascript:|href="\/api\/research\/sessions/);
});

 test('native document UI keeps output visible while reporting uncertain cleanup', () => {
  const html = views.renderDocumentEditor({file: {name: 'owned.docx'}, result: {
    format: 'docx', mode: 'native', status: 'completed',
    diagnostics: {cleanup_outcome: 'unverified', function_outcome: 'available', last_completed_step: 'read_back'},
    output: {name: 'owned.docx', url: '/api/research/sessions/s/files/f/download'},
  }});
  assert.match(html, /清理：未确认/);
  assert.match(html, /read_back/);
  assert.match(html, /下载新版本/);
});

test('controller persists reference display provenance, rebuilds it and sends only real attachment IDs', async()=>{
  const data=new Map();const storage={getItem:key=>data.get(key)??null,setItem:(key,value)=>data.set(key,value)};
  const requests=[];const api={detail:async id=>session(id),message:async(id,body)=>{requests.push(body);return{accepted:true};}};
  const reference={id:'copy-id',name:'reference-uuid.md',source_name:'原收盘点评.md',source_session_id:'source-session',source_file_id:'original-file',url:'/private/url',path:'/private/path',secret:'never',sha256:'a'.repeat(64)};
  const first=core.createController({api,draftStorage:storage});await first.open({page:'claw',sessionId:'receiver'});first.setDraft('使用显式引用');first.addAttachments([reference]);
  const serialized=data.get('research-web:explicit-draft:v1:receiver');
  assert.doesNotMatch(serialized,/private|never|url|path|secret|sha256/);
  const restored=core.createController({api,draftStorage:storage});await restored.open({page:'claw',sessionId:'receiver'});
  assert.deepEqual(restored.state.attachments,[{id:'copy-id',name:'reference-uuid.md',source_name:'原收盘点评.md',source_session_id:'source-session',source_file_id:'original-file'}]);
  const {renderComposer}=await import('../../app/research_web/ui/composer.mjs');
  const html=renderComposer({page:'claw',draft:restored.state.draft,attachments:restored.state.attachments});
  assert.match(html,/原收盘点评.md/);assert.match(html,/来源会话/);assert.doesNotMatch(html,/reference-uuid.md/);
  await restored.send();assert.deepEqual(requests[0].attachment_ids,['copy-id']);assert.equal(requests[0].source_session_id,undefined);
});
test('restored reference display metadata is bounded and cannot carry URLs, paths or unknown fields',async()=>{
  const key='research-web:explicit-draft:v1:receiver';const data=new Map([[key,JSON.stringify({draft:'保留正文',attachments:[{id:'copy',name:'copy.md',source_name:'x'.repeat(501),source_session_id:'../foreign',source_file_id:'f'.repeat(256),url:'javascript:bad',path:'/outside',allow:true}]})]]);
  const events=[];const storage={getItem:key=>data.get(key)??null,setItem:(key,value)=>data.set(key,value)};
  const controller=core.createController({api:{detail:async id=>session(id)},draftStorage:storage,logger:event=>events.push(event)});
  await controller.open({page:'claw',sessionId:'receiver'});
  assert.deepEqual(controller.state.attachments,[{id:'copy',name:'copy.md'}]);assert.equal(controller.state.draft,'保留正文');
  assert.ok(events.includes('draft_attachment_source_invalid'));
});

test('audit download requires the same checked version and semantic attachment name', () => {
  const prefix='/api/research/sessions/s/files/';
  const audit={id:'a'.repeat(24),name:'research-report-abcdef123456-audit.json',path:'outputs/report-versions/v/audit.json',sha256:'1'.repeat(64),url:prefix+'a'.repeat(24)+'/download'};
  const detail={id:'s',mode:'fingpt',status:'completed',files:[audit],research_quality:{status:'incomplete'},research_report:{content_sha256:'2'.repeat(64),audit_attachment:{name:audit.name}},research_report_delivery:{status:'bound',version_id:'v',report_content_sha256:'2'.repeat(64),files:[audit]},messages:[{role:'assistant',text:'部分交付'}]};
  assert.match(views.renderConversation(detail),/同版本审计附件/);
  assert.doesNotMatch(views.renderConversation({...detail,research_report:{content_sha256:'2'.repeat(64)}}),/同版本审计附件/);
  assert.doesNotMatch(views.renderConversation({...detail,research_quality:{status:'invalid'}}),/同版本审计附件/);
});
