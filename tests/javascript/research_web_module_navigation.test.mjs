import test from 'node:test';
import { fingptDestinations, fingptWorkbenchHref, rsiDestinations } from './helpers/site-navigation.mjs';
import assert from 'node:assert/strict';
import { createDeliverySourceOpener, legacyRouteTarget, parseRoute } from '../../app/research_web/ui/core.mjs';
import { PRIMARY_NAVIGATION, moduleKey, secondaryEntries, createModulePreferences, renderModuleSidebar, closesSecondaryDrawer, focusModuleSelection, trapSecondaryFocus } from '../../app/research_web/ui/module-navigation.mjs';
import { icon, hasIcon } from '../../app/research_web/ui/icons.mjs';

test('primary navigation uses valid, independently recognizable glyphs and concise labels (<= 3 chars)', () => {
  const all = [...PRIMARY_NAVIGATION, { glyph: 'milestones' }, { glyph: 'settings' }];
  assert.equal(new Set(all.map(item => item.glyph)).size, all.length);
  assert.equal(new Set(all.map(item => icon(item.glyph))).size, all.length);
  for (const item of all) assert.equal(hasIcon(item.glyph), true);
  for (const item of PRIMARY_NAVIGATION) assert.ok(Array.from(item.title).length <= 3, item.title);
  assert.equal(hasIcon('not-a-real-icon'), false);
});
test('every canonical business module has secondary navigation and a current destination', () => {
  for (const href of [...PRIMARY_NAVIGATION.map(x => x.href), '#/progress', '#/progress/changelog', '#/settings/model', '#/account', '#/history?mode=claw&view=deleted']) {
    const route = parseRoute(href), items = secondaryEntries(route);
    assert(items.length, href); assert.equal(items.filter(x => x.active).length, 1, href);
    assert.match(renderModuleSidebar({ route }), /module-secondary-navigation/);
  }
});
test('legacy routes map to canonical module and active section', () => {
  for (const [href, key] of [['#/automations','skills'],['#/skills?view=plans','skills'],['#/workbench/funds','assets'],['#/workbench/industry','intel'],['#/simulation/scores','simulation'],['#/aihot/daily','intel'],['#/operations','settings'],['#/progress','settings']]) {
    const r = parseRoute(href); assert.equal(moduleKey(r), key); assert.equal(secondaryEntries(r).filter(x => x.active).length, 1, href);
  }
});
test('market sidebar preserves discoverable destinations when duplicate inner tabs are hidden', () => {
  const destinations = [
    ['dashboard', '市场全景', '#/market'],
    ['ranking', '综合排名', '#/market?view=ranking'],
    ['sectors', '板块与情绪', '#/market?view=sectors'],
  ];
  for (const [id, label, href] of destinations.filter(([, , h]) => h.startsWith('#/market'))) {
    const route = parseRoute(href), items = secondaryEntries(route);
    assert.deepEqual(items.map(item => [item.id, item.label, item.href]), destinations);
    assert.deepEqual(items.filter(item => item.active).map(item => item.id), [id], href);
    const html = renderModuleSidebar({ route, account: { role: 'user' } });
    assert.match(html, new RegExp(`href="${href.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}" aria-current="page">${label}</a>`));
    assert.equal((html.match(/<a href=/g) || []).length, destinations.length);
  }
});
test('progress route keeps a single progress sidebar entry without splitting overview/changelog', () => {
  const items = secondaryEntries(parseRoute('#/progress?status=developing&module=产品体验&item=feature-id&month=2026-11'));
  const progressItems = items.filter(x => x.id === 'progress' || x.id === 'overview' || x.id === 'changelog');
  assert.deepEqual(progressItems.map(x => [x.id, x.label, x.active]), [['progress', '研发进展', true]]);
  assert.equal(items.some(x => x.id === 'docs'), false);
});
test('permissions and plain text do not expose admin destinations', () => {
  assert(!secondaryEntries(parseRoute('#/settings/general'), { account: {role:'user'} }).some(x => x.href === '#/settings/users'));
  assert(secondaryEntries(parseRoute('#/settings/general'), { account: {role:'admin'} }).some(x => x.href === '#/settings/users'));
  assert(!secondaryEntries(parseRoute('#/aihot/daily'), { canManageNews:false }).some(x => x.href === '#/aihot/manage'));
});
test('per-module preferences persist and remain isolated by account', () => {
  const saved = new Map(); const storage={getItem:k=>saved.get(k),setItem:(k,v)=>saved.set(k,v)};let owner='account-a';
  const p=createModulePreferences({ storage, owner:()=>owner });assert.equal(p.get('assets'),false);
  p.set('assets',true);assert.equal(p.get('assets'),true);assert.equal(p.get('progress'),false);
  assert.equal(createModulePreferences({storage,owner:()=>owner}).get('assets'),true);
  owner='account-b';assert.equal(p.get('assets'),false);p.set('progress',true);owner='account-a';assert.equal(p.get('progress'),false);
});
test('blocked or malformed storage retains in-memory preference and logs a stable code', () => {
  const events=[];const p=createModulePreferences({storage:{getItem(){throw Error('private')},setItem(){throw Error('private')}},logger:code=>events.push(code)});
  assert.equal(p.get('assets'),false);p.set('assets',true);assert.equal(p.get('assets'),true);assert(events.includes('module_navigation_write_failed'));
  const invalid=createModulePreferences({storage:{getItem:()=>'{"collapsed":"yes"}'}});assert.equal(invalid.get('assets'),false);
});
test('drawer selection closes for same and different hashes but preserves modified clicks', () => {
  const target={closest:()=>({getAttribute:()=>'#/assets'})};
  assert.equal(closesSecondaryDrawer({target,button:0}),true);
  assert.equal(closesSecondaryDrawer({target,button:0,ctrlKey:true}),false);
  assert.equal(closesSecondaryDrawer({target,button:1}),false);
  assert.equal(closesSecondaryDrawer({target:{closest:()=>null}}),false);
});
test('detail Escape fallback focuses a visible opener when secondary navigation is hidden', () => {
  const focused=[];const nodes=[{getClientRects:()=>[],closest:()=>null,focus:()=>focused.push('hidden')},{getClientRects:()=>[{}],closest:()=>null,focus:()=>focused.push('opener')}];
  focusModuleSelection({querySelectorAll:()=>nodes});assert.deepEqual(focused,['opener']);
});
test('secondary focus wraps without making the persistent primary part of the trap', () => {
  let focused='';const first={getClientRects:()=>[{}],closest:()=>null,focus:()=>focused='first'},last={getClientRects:()=>[{}],closest:()=>null,focus:()=>focused='last'};
  const pane={ownerDocument:{activeElement:last},contains:()=>true,querySelectorAll:()=>[first,last]};let prevented=false;
  trapSecondaryFocus({key:'Tab',preventDefault:()=>prevented=true},{querySelector:()=>pane});assert(prevented);assert.equal(focused,'first');
  pane.ownerDocument.activeElement=first;trapSecondaryFocus({key:'Tab',shiftKey:true,preventDefault(){}},{querySelector:()=>pane});assert.equal(focused,'last');
});

test('Research Bot is removed from primary rail while Intel secondary nav exposes 4 canonical seats (incl. 产业图谱) and preserves archived direct routes', async () => {
  const { renderPrimaryRail } = await import('../../app/research_web/ui/shell.mjs');
  const route = parseRoute('#/research-bots');
  assert.doesNotMatch(renderPrimaryRail({ route }), /href="#\/research-bots"/);
  const expectedIntel = [
    ['discovery', '实时资讯', '#/intel/discovery'],
    ['search', '研究洞察', '#/intel/search'],
    ['chain', '产业图谱', '#/intel/chain'],
    ['timeline', '财经日历', '#/intel/timeline'],
  ];
  const intelDefault = secondaryEntries(parseRoute('#/intel/discovery'));
  assert.deepEqual(intelDefault.map(x => [x.id, x.label, x.href]), expectedIntel);
  assert.equal(intelDefault.some(x => x.id === 'hot'), false);
  assert.equal(intelDefault.some(x => x.id === 'aihot'), false);
  assert.equal(intelDefault.some(x => x.id === 'events'), false);
  const intelEnabled = secondaryEntries(parseRoute('#/intel/discovery'), { hotReady: true, aihotReady: true });
  assert.deepEqual(intelEnabled.map(x => [x.id, x.label, x.href]), expectedIntel);

  // Archived routes remain directly reachable and active in secondary nav when navigated directly.
  const hotDirect = secondaryEntries(parseRoute('#/intel/hot'));
  assert.equal(hotDirect.some(x => x.id === 'hot' && x.active), true);
  const signalsDirect = secondaryEntries(parseRoute('#/intel/signals'));
  assert.equal(signalsDirect.some(x => x.id === 'signals' && x.active), true);
  const aihotDirect = secondaryEntries(parseRoute('#/aihot/daily'));
  assert.equal(aihotDirect.some(x => x.id === 'aihot' && x.active), true);
});

test('strategy module exposes 5 canonical seats with macro default while preserving legacy archive routes', () => {
  const simNav = PRIMARY_NAVIGATION.find(item => item.page === 'simulation');
  assert.equal(simNav?.href, '#/simulation/macro');
  assert.equal(legacyRouteTarget('#/simulation'), '#/simulation/macro');
  assert.equal(legacyRouteTarget('#/market?view=macro'), '#/simulation/macro');
  assert.equal(legacyRouteTarget('#/market?view=cockpit'), '#/simulation/cockpit');
  assert.equal(legacyRouteTarget('#/workbench/etf-paper'), '#/simulation/etf-legacy');

  const expected = [
    ['macro', '宏观与配置', '#/simulation/macro'],
    ['cockpit', '框架与轮动', '#/simulation/cockpit'],
    ['journal', '持仓与风控', '#/simulation/journal'],
    ['etf', 'ETF 组合模拟', '#/simulation/etf'],
    ['methods', '方法论', '#/simulation/methods'],
  ];
  for (const [id, label, href] of expected) {
    const route = parseRoute(href);
    assert.equal(route.simulationView, id);
    const items = secondaryEntries(route);
    assert.deepEqual(items.map(item => [item.id, item.label, item.href]), expected);
    assert.deepEqual(items.filter(item => item.active).map(item => item.id), [id]);
    assert.match(renderModuleSidebar({ route }), new RegExp(`href="${href.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}" aria-current="page">${label}</a>`));
  }

  for (const legacyView of ['etf-legacy', 'strategies', 'events', 'scores']) {
    const route = parseRoute(`#/simulation/${legacyView}`);
    assert.equal(route.simulationView, legacyView);
    const active = secondaryEntries(route).filter(item => item.active);
    assert.deepEqual(active.map(item => item.id), [legacyView]);
  }
});

test('delivery opens only visible active sessions on the original page and account', async () => {
  const original = { page: 'delivery', generation: 1, accountId: 'user' };
  assert.equal(parseRoute('#/delivery').page, 'delivery');
  assert.equal(PRIMARY_NAVIGATION.find(x => x.page === 'delivery').glyph, 'archive');
  const source = { kind: 'session', id: 'a&b' };
  let context = original;
  const destinations = [];
  const open = createDeliverySourceOpener({
    current: () => context, navigate: hash => destinations.push(hash),
    api: { sessions: async view => {
      assert.equal(view, 'active');
      return { items: [{ id: 'hidden', mode: 'claw' }, { id: source.id, mode: 'fingpt', research_mode: 'specialist' }] };
    } },
    visibleSessions: rows => rows.filter(row => row.id !== 'hidden'),
  });
  await open(source);
  for (const id of ['hidden', 'missing']) await assert.rejects(open({ ...source, id }), /来源不可用/);
  for (const change of [{ accountId: 'other' }, { generation: 2 }, { page: 'market' }]) {
    const pending = open(source);
    context = { ...original, ...change };
    await assert.rejects(pending, /页面已变更/);
    context = original;
  }
  assert.deepEqual(destinations, ['#/specialist?session=a%26b']);
});

test('delivery requires permission and opens the precise production run', async () => {
  const source = { kind: 'report', workflow: 'weekly-1', id: 'ab'.repeat(16) };
  const destinations = [];
  let allowed = false;
  const open = createDeliverySourceOpener({
    current: () => ({ page: 'delivery', generation: 1, accountId: 'user' }),
    reportsAllowed: () => allowed, navigate: hash => destinations.push(hash),
  });
  await assert.rejects(open(source), /来源不可用/);
  allowed = true;
  for (const change of [{ workflow: '../other' }, { id: 'ab' }, { id: 'x'.repeat(32) }]) {
    await assert.rejects(open({ ...source, ...change }), /来源不可用/);
  }
  await open(source);
  assert.deepEqual(destinations, [`#/reports/weekly-1?tab=production&run=${source.id}`]);
  assert.equal(parseRoute(destinations[0]).reportRunId, source.id);
});

test('report menu keeps one default and limits workflow entries to the primary admin', () => {
  for (const view of ['desk', 'team', 'templates', 'library', 'local']) {
    const hash = `#/reports?view=${view}`;
    const items = secondaryEntries(parseRoute(hash));
    assert.deepEqual(items.filter(item => item.active).map(item => item.id), [view === 'desk' ? 'reports' : view], hash);
  }
  const restricted = secondaryEntries(parseRoute('#/reports'), { account: { role: 'user' } });
  assert.deepEqual(restricted.map(item => [item.label, item.active]), [
    ['团队报告', false], ['本机报告', true], ['团队模板', false],
  ]);
});

test('FinGPT and reports keep their defaults with distinct project and local destinations', () => {
  for (const [destinations, detailId, detail] of [
    [fingptDestinations, 'projects', '#/fingpt?project=default&view=projects'],
    [[
      ['reports', '我的报告', '#/reports'], ['team', '团队报告', '#/reports?view=team'],
      ['local', '本机报告', '#/reports?view=local'], ['templates', '模板与规则', '#/reports?view=templates'],
      ['library', '观点复盘', '#/reports?view=library'],
    ], 'local', '#/reports?source_id=dividend-sample&version=A&view=local'],
  ]) {
    for (const [id, , href] of [...destinations, [detailId, '', detail]]) {
      const items = secondaryEntries(parseRoute(href));
      assert.deepEqual(items.map(item => [item.id, item.label, item.href]), destinations, href);
      assert.deepEqual(items.filter(item => item.active).map(item => item.id), [id], href);
    }
  }
  for (const [, , href] of rsiDestinations) {
    const items = secondaryEntries(parseRoute(href));
    assert.deepEqual(items.map(item => [item.id, item.label, item.href]), fingptDestinations, href);
    assert.deepEqual(items.filter(item => item.active).map(item => item.id), ['rsi-workbench'], href);

    const scopedHref = `${href}&draft_id=project-1`;
    const scopedItems = secondaryEntries(parseRoute(scopedHref));
    assert.deepEqual(
      scopedItems.map(item => [item.id, item.label, item.href]),
      [
        ['ask', '新建研究', '#/fingpt?view=ask'],
        ['rsi-workbench', '策略研究工作台', `${fingptWorkbenchHref}&draft_id=project-1`],
        ['projects', '研究项目', '#/fingpt?view=projects'],
      ],
      scopedHref,
    );
    assert.deepEqual(scopedItems.filter(item => item.active).map(item => item.id), ['rsi-workbench'], scopedHref);
  }
});

test('legacy report hashes remain compatible', () => {
  assert.equal(legacyRouteTarget('#/reports/library'), '#/reports?view=library');
  assert.equal(legacyRouteTarget('#/reports/templates'), '#/reports?view=templates');
  assert.equal(legacyRouteTarget('#/reports/workflows'), '#/reports?view=workflows');
  assert.equal(legacyRouteTarget('#/reports/desk'), '#/reports');
});
