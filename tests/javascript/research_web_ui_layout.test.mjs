import assert from 'node:assert/strict';
import test from 'node:test';

test('global search keeps tool and data destinations separate from research skills', async () => {
  const shell = await import('../../app/research_web/ui/shell.mjs');
  const html = shell.renderGlobalSearch('行情', [], [
    { id: 'bars', kind: 'data', name: '行情数据' },
    { id: 'read', kind: 'tool', name: '行情工具' },
    { id: 'off', kind: 'skill', name: '行情分析', enabled: false },
  ]);
  assert.match(html, /data-data-capability-detail="bars"/);
  assert.match(html, /data-tool-detail="read"/);
  assert.match(html, /data-skill-detail="off"/);
  assert.doesNotMatch(html, /data-skill-shortcut="(?:bars|read|off)"/);
});
import { readFile } from 'node:fs/promises';

const root = new URL('../../app/research_web/ui/', import.meta.url);

test('product shell keeps the compact product navigation, real recent work and searchable catalog', async () => {
  const shell = await import(new URL('shell.mjs', root));
  const sessions = [
    { id: 'run-1', title: '半导体设备需求', mode: 'fingpt', status: 'running' },
    { id: 'run-2', title: 'Claw 不应混入', mode: 'claw', status: 'running' },
  ];
  const skills = [{ id: 'company-research', name: '公司研究', description: '基于资料完成公司研究' }];
  const html = shell.renderSidebar({ page: 'fingpt', sessionId: null, sessions, skills, collapsed: false });
  const rail = shell.renderPrimaryRail({ page: 'fingpt' });
  for (const expected of ['市场', '资产', '情报', '能力', '设置']) assert.match(rail, new RegExp(expected));
  assert.doesNotMatch(rail, /研究历史|data-new/);
  assert.doesNotMatch(rail, /data-collapse-sidebar/);
  assert.match(html, /data-collapse-sidebar/);
  assert.doesNotMatch(rail, /data-theme-(?:select|option)/);
  for (const expected of ['FinGPT', '新聊天', '半导体设备需求', '最近']) assert.match(html, new RegExp(expected));
  assert.ok(!html.includes('#/history?mode=fingpt'));
  assert.doesNotMatch(html, /Claw 不应混入|工作空间/);
  const matches = shell.filterGlobalSearch('公司研究', sessions, skills);
  assert.deepEqual(matches.map((item) => item.kind), ['skill']);
  assert.match(shell.renderGlobalSearch('', sessions, skills), /data-global-search/);
  assert.match(rail, /class="search-trigger"[^>]*data-toggle-search/);
});

test('every function page omits breadcrumb and topbar search while retaining navigation and search content', async () => {
  const shell = await import(new URL('shell.mjs', root));
  for (const page of ['fingpt', 'claw', 'workbench', 'intel', 'frameworks', 'skills', 'operations', 'settings', 'history']) {
    for (const section of ['', 'assets', 'hot']) {
      const html = shell.renderTopbar({ page, section, detail: { title: '独立会话标题样例' }, searchOpen: true });
      assert.doesNotMatch(html, /topbar-title|title-separator|page-subtitle|mobile-search-toggle|data-toggle-search|独立会话标题样例/);
      assert.match(html, /data-toggle-sidebar/);
      assert.match(html, /search-popover/);
      assert.match(html, /id="global-search"/);
    }
  }
});

test('topbar hides healthy runtime chrome and only surfaces actionable runtime states', async () => {
  const shell = await import(new URL('shell.mjs', root));
  const healthy = shell.renderTopbar({ runtime: { connected: true, credential_configured: true }, runtimeLabel: 'DSH 已连接' });
  assert.doesNotMatch(healthy, /runtime-status|DSH 已连接|data-refresh|刷新服务状态/);

  const needsModel = shell.renderTopbar({ runtime: { connected: true, credential_configured: false }, runtimeLabel: 'DSH 待授权' });
  assert.match(needsModel, /class="runtime-status warning"/);
  assert.match(needsModel, />需要配置模型<\/a>/);

  const connecting = shell.renderTopbar({ runtime: { connected: false, health_check_passed: true }, runtimeLabel: 'DSH 事件通道连接中' });
  assert.match(connecting, /class="runtime-status warning"/);
  assert.match(connecting, />研究服务连接中<\/a>/);

  const unavailable = shell.renderTopbar({ runtime: { connected: false, health_check_passed: false }, runtimeLabel: 'DSH 不可用' });
  assert.match(unavailable, /class="runtime-status danger"/);
  assert.match(unavailable, />研究服务不可用<\/a>/);

  const unloaded = shell.renderTopbar({ runtime: null, runtimeLabel: 'DSH 未连接' });
  assert.doesNotMatch(unloaded, /runtime-status|DSH 未连接/);
  for (const html of [needsModel, connecting, unavailable, unloaded]) {
    assert.match(html, /data-toggle-sidebar/);
    assert.doesNotMatch(html, /data-refresh|刷新服务状态/);
  }
});

test('global search opens report Workflows through their real package detail', async () => {
  const shell = await import(new URL('shell.mjs', root));
  const html = shell.renderGlobalSearch('创业板', [], [{
    id: 'chinext-50-weekly',
    kind: 'report-workflow',
    name: '创业板50周报',
    description: '固定模板报告',
  }]);
  assert.match(html, /data-global-result="report-workflow"/);
  assert.match(html, /data-report-workflow-detail="chinext-50-weekly"/);
  assert.doesNotMatch(html, /data-skill-shortcut="chinext-50-weekly"/);
});

test('composer provides non-submitting real Skill shortcuts and file drop/paste affordances', async () => {
  const composer = await import(new URL('composer.mjs', root));
  const skills = [
    { id: 'document-reading', name: '资料解读', description: '读取附件' },
    { id: 'company-research', name: '公司研究', description: '研究公司' },
    { id: 'industry-research', name: '行业研究', description: '研究行业' },
    { id: 'fund-evaluation', name: '基金评价', description: '评价基金' },
    { id: 'unrelated', name: '未分类', description: '不属于研究快捷入口' },
  ];
  const shortcuts = composer.researchQuickSkills(skills);
  assert.deepEqual(shortcuts.map((skill) => skill.id), skills.slice(0, 4).map((skill) => skill.id));
  const html = composer.renderComposer({ page: 'claw', draft: '', attachments: [], expectedFormats: null, skills, skillId: '', disabled: false, taskPending: false, detail: null });
  for (const expected of ['data-dropzone', 'data-cm-open', 'data-paste-support', '添加附件、技能或输出格式', '任务目标或补充信息']) assert.match(html, new RegExp(expected));
  assert.match(composer.renderQuickSkills(skills), /data-skill-shortcut/);
  assert.doesNotMatch(html, /fetch\(|POST \/api\/research/);
});

test('app wires shell-only interactions without changing controller routes or API selectors', async () => {
  const app = await readFile(new URL('app.mjs', root), 'utf8');
  const shell = await readFile(new URL('shell.mjs', root), 'utf8');
  const clawActions = await readFile(new URL('claw-actions.mjs', root), 'utf8');
  for (const expected of ['renderSidebar', 'renderContextPanel', 'renderComposer', 'skillShortcut', 'globalSearch', 'clipboardData', 'dataTransfer']) assert.match(app, new RegExp(expected));
  assert.match(app, /#\/fingpt/);
  assert.match(shell + clawActions + app, /#\/claw/);
  assert.match(app, /has-secondary/);
  assert.match(app, /<div class="navigation-column">/);
  assert.doesNotMatch(app, /fetch\(['"`]https?:\/\//);
});

test('Claw landing shows enabled catalog Workflow templates while FinGPT keeps its four Skill shortcuts', async () => {
  const { renderQuickSkills } = await import(new URL('composer.mjs', root));
  const skills = ['document-reading', 'company-research', 'industry-research', 'fund-evaluation'].map(id => ({ id, kind: 'skill', name: id, enabled: true }));
  const workflow = { id: 'real-workflow', kind: 'workflow', name: '真实研究模板', enabled: true, metadata: { scenarios: ['资料研究'], inputs: [{ label: '主题', type: 'text', required: true }], default_formats: ['html'] } };
  const catalog = [...skills, workflow, { ...workflow, id: 'my-workflow', name: '我的模板' }, { ...workflow, id: 'disabled-workflow', enabled: false }, { ...workflow, id: 'draft-workflow', enabled: undefined }];
  const claw = renderQuickSkills(catalog, { page: 'claw' });
  assert.doesNotMatch(claw, /quick-directory|浏览研究入口与分类|id="quick-category"/);
  assert.deepEqual([...claw.matchAll(/data-skill-shortcut="([^"]+)"/g)].map(match => match[1]), ['real-workflow', 'my-workflow']);
  for (const expected of ['场景：资料研究', '输入：主题（text · 必填）', '输出：html']) assert.ok(claw.includes(expected));
  assert.doesNotMatch(claw, /type="submit"|data-run|已完成步骤/);
  assert.deepEqual([...renderQuickSkills(catalog).matchAll(/data-skill-shortcut="([^"]+)"/g)].map(match => match[1]), skills.map(skill => skill.id));
  assert.match(renderQuickSkills(skills, { page: 'claw' }), /尚无已启用的研究步骤模板/);
  assert.doesNotMatch(renderQuickSkills(skills, { page: 'claw' }), /data-skill-shortcut/);
});

test('landing category filters derive from the displayed catalog kind and escape category labels', async () => {
  const { renderQuickSkills } = await import(new URL('composer.mjs', root));
  const catalog = [
    { id: 'document-reading', kind: 'skill', name: '资料解读', category: '资料研究', enabled: true },
    { id: 'company-research', kind: 'skill', name: '公司研究', category: '<风险>', enabled: true },
    { id: 'flow', kind: 'workflow', name: '流程', category: '步骤分类', enabled: true },
  ];
  const html = renderQuickSkills(catalog, { page: 'fingpt', category: '资料研究' });
  assert.match(html, /id="quick-category"[^>]*data-quick-category/);
  assert.match(html, /<details class="quick-directory" open>/);
  assert.match(html, /<label[^>]*for="quick-category"/);
  assert.match(html, /value="资料研究" selected/);
  assert.match(html, /&lt;风险&gt;/);
  assert.doesNotMatch(html, /<风险>|步骤分类|data-skill-shortcut="company-research"/);
  assert.match(html, /data-skill-shortcut="document-reading"/);
  assert.match(renderQuickSkills(catalog, { category: 'obsolete' }), /data-skill-shortcut="company-research"/);
  const claw = renderQuickSkills(catalog, { page: 'claw' });
  assert.doesNotMatch(claw, /步骤分类|quick-directory|id="quick-category"/);
  assert.doesNotMatch(claw, /value="资料研究"/);
});

test('right panel tabs stay scoped to the current detail and failed activity errors are visible', async () => {
  const shell = await import(new URL('shell.mjs', root));
  const views = await import(new URL('views.mjs', root));
  const detail = { id: 'only-this-session', mode: 'claw', activities: [{ id: 'failed-call', title: '真实工具', status: 'failed', error: '真实失败原因' }], datasets: [], files: [] };
  const html = shell.renderContextPanel({ detail, selectedTab: 'activity' });
  assert.match(html, /data-context-tab="datasets"/);
  assert.match(html, /真实失败原因/);
  assert.match(views.renderActivities(detail), /<details open>/);
  assert.doesNotMatch(shell.renderContextPanel({ detail, selectedTab: 'files' }), /other-session/);
});

test('primary rail stays independent while only the secondary session sidebar collapses', async () => {
  const shell = await import(new URL('shell.mjs', root));
  assert.equal(typeof shell.renderPrimaryRail, 'function');
  const rail = shell.renderPrimaryRail({ page: 'fingpt', secondaryOpen: true });
  const secondary = shell.renderSidebar({ page: 'fingpt', sessions: [], collapsed: true });
  assert.match(rail, /primary-rail/);
  assert.match(rail, /data-toggle-sidebar/);
  assert.match(rail, /市场/);
  assert.doesNotMatch(rail, /data-new|研究历史/);
  assert.match(secondary, /secondary-sidebar/);
  assert.match(secondary, /data-new/);
  assert.match(secondary, /data-collapse-sidebar/);
  assert.doesNotMatch(secondary, /main-nav/);
});

test('desktop layout renders a real global rail and a separate mode-owned second column', async () => {
  const css = await readFile(new URL('appearance.css', root), 'utf8');
  assert.match(css, /\.app-shell\.has-secondary[^\{]*\{[^}]*grid-template-columns:\s*4\.25rem 15\.5rem minmax\(0, 1fr\)/);
  assert.match(css, /grid-template-areas:\s*'rail sidebar top' 'rail sidebar main'/);
  assert.match(css, /\.primary-rail\s*\{[^}]*grid-area:\s*rail[^}]*width:\s*4\.25rem|\.navigation-open \.primary-rail\s*\{[^}]*width:\s*4\.25rem/);
  assert.match(css, /\.secondary-sidebar\s*\{[^}]*grid-area:\s*sidebar/);
  assert.match(css, /\.navigation-open \.secondary-sidebar[^\{]*\{[^}]*left:\s*4\.25rem|inset:\s*var\(--space-12\) auto 0 4\.25rem/);
});

test('capability tabs keep hover and pressed feedback within the underline navigation language', async () => {
  const css = await readFile(new URL('appearance.css', root), 'utf8');
  assert.match(css, /\.capability-tabs \.button:hover:not\(:disabled\)\s*\{[^}]*background:\s*transparent;[^}]*border-bottom-color:\s*var\(--control-line\);[^}]*color:\s*var\(--text\);/);
  assert.match(css, /\.capability-tabs \.button:active:not\(:disabled\)\s*\{[^}]*background:\s*transparent;/);
  assert.match(css, /\.capability-tabs \.button\[aria-selected='true'\][^\{]*\{[^}]*background:\s*transparent;[^}]*border-bottom-color:\s*var\(--text\);[^}]*color:\s*var\(--text\);/);
  assert.doesNotMatch(css, /\.capability-tabs \.button\.primary/);
});

test('a collapsed desktop secondary sidebar becomes an exposed narrow-screen drawer when opened', async () => {
  const shell = await import(new URL('shell.mjs', root));
  const drawer = shell.renderSidebar({ page: 'fingpt', sessions: [], collapsed: true, mobileOpen: true });
  assert.match(drawer, /secondary-sidebar mobile-open collapsed/);
  assert.doesNotMatch(drawer.match(/<aside[^>]*>/)[0], /aria-hidden="true"/);
});

test('both modes expose current-session files through the existing context panel, without workspace tabs', async () => {
  const shell = await import(new URL('shell.mjs', root));
  for (const mode of ['claw', 'fingpt']) {
    const html = shell.renderSidebar({ page: mode, detail: { id: 'current', mode } });
    assert.match(html, /data-toggle-context/);
    assert.doesNotMatch(html, /data-claw-sidebar-view/);
    assert.match(html, /管理项目/);
  }
});

test('research sidebars own their mode-specific new action and recent sessions', async () => {
  const shell = await import(new URL('shell.mjs', root));
  const sessions = [
    { id: 'fingpt-1', title: 'FinGPT 最近研究', mode: 'fingpt', status: 'idle' },
    { id: 'claw-1', title: 'Claw 最近研究', mode: 'claw', status: 'running' },
  ];
  const fingpt = shell.renderSidebar({ page: 'fingpt', sessionId: 'fingpt-1', sessions });
  assert.match(fingpt, /aria-label="FinGPT 会话侧栏"/);
  assert.match(fingpt, /data-new/);
  assert.match(fingpt, /FinGPT 最近研究/);
  assert.doesNotMatch(fingpt, /#\/history\?mode=fingpt/);
  assert.doesNotMatch(fingpt, /Claw 最近研究|data-claw-sidebar-view|workspace-select/);

  const claw = shell.renderSidebar({ page: 'claw', sessionId: 'claw-1', sessions });
  assert.match(claw, /aria-label="Claw 会话与项目侧栏"/);
  assert.match(claw, /data-new/);
  assert.match(claw, /Claw 最近研究/);
  assert.match(claw, /#\/history\?mode=claw/);
  assert.doesNotMatch(claw, /FinGPT 最近研究/);

  for (const page of ['skills', 'history', 'operations', 'settings', 'workbench']) {
    assert.equal(shell.renderSidebar({ page, sessions }), '');
    assert.doesNotMatch(shell.renderPrimaryRail({ page }), /class="rail-link rail-toggle|打开会话侧栏|关闭会话侧栏/);
  }
});

test('workspace files keep existing real preview controls in the context panel', async () => {
  const shell = await import(new URL('shell.mjs', root));
  const detail = { id: 'claw-current', mode: 'claw', title: '当前 Claw', files: [{ id: 'file-1', name: '当前产物.docx', size: 10, url: '/api/research/sessions/claw-current/files/file-1/download', preview_url: '/api/research/sessions/claw-current/files/file-1/preview' }] };
  const sidebar = shell.renderSidebar({ page: 'claw', detail });
  assert.match(sidebar, /data-toggle-context/);
  assert.doesNotMatch(sidebar, /data-claw-sidebar-view/);
  const context = shell.renderContextPanel({ detail, selectedTab: 'files', selectedPreview: 'file-1' });
  assert.match(context, /当前产物\.docx/);
  assert.match(context, /file-1\/preview/);
});

test('a lone slash lists enabled Skills, Workflows and legacy methods without submitting a model request', async () => {
  const composer = await import(new URL('composer.mjs', root));
  const skills = [{ id: 'enabled-one', name: '已启用一', description: '' }, { id: 'disabled', name: '已禁用', description: '', enabled: false }, { id: 'enabled-two', name: '已启用二', description: '' }, { id: 'workflow-one', kind: 'workflow', name: '研究步骤', enabled: true, version: 1 }, { id: 'method-one', kind: 'method', name: '事实核查', enabled: true, version: 1 }];
  assert.deepEqual(composer.skillMatches('', skills).map((skill) => skill.id), ['enabled-one', 'enabled-two', 'workflow-one', 'method-one']);
  const html = composer.renderComposer({ page: 'fingpt', draft: '/', skills, slashOpen: true });
  assert.match(html, /已启用一/);
  assert.match(html, /已启用二/);
  assert.match(html, /研究步骤/);
  assert.match(html, /事实核查/);
  assert.doesNotMatch(html, /method-picker|data-method-id=/);
  assert.doesNotMatch(html, /已禁用|fetch\(|POST \/api\/research/);
});

test('running tasks are selected from the complete real session catalog before recent sessions are capped', async () => {
  const shell = await import(new URL('shell.mjs', root));
  const sessions = Array.from({ length: 11 }, (_, index) => ({ id: `session-${index}`, title: `会话 ${index}`, status: index === 10 ? 'running' : 'idle', mode: 'fingpt' }));
  const html = shell.renderSidebar({ page: 'fingpt', sessions });
  assert.match(html, /会话 10/);
  assert.match(html, /aria-label="运行中"/);
});

test('session rows keep the link and menu trigger as sibling controls', async () => {
  const shell = await import(new URL('shell.mjs', root));
  const result = shell.renderSessionRow({ id: 's1', title: '现金流研究', mode: 'fingpt', status: 'idle' }, 's1', 's1');
  assert.match(result, /class="session-row active menu-open"/);
  assert.match(result, /<a[^>]+class="recent-item active"/);
  assert.match(result, /<\/a><button[^>]+data-session-menu="s1"/);
  assert.doesNotMatch(result, /<a\b(?:(?!<\/a>).)*<button/s);
});

test('deleted history exposes recovery, retention and permanent deletion without reopening the session', async () => {
  const views = await import(new URL('views.mjs', root));
  const result = views.renderHistory([{ id: 'gone', title: '已删除研究', mode: 'claw', deleted_at: '2026-09-01T00:00:00Z', purge_at: '2026-10-01T00:00:00Z' }], '', 'claw', 'deleted');
  assert.match(result, /data-restore-session="gone"/);
  assert.match(result, /data-purge-session="gone"/);
  assert.match(result, /永久删除/);
  assert.doesNotMatch(result, /href="#\/claw\?session=gone"/);
});
