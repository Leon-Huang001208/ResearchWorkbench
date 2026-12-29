import assert from 'node:assert/strict';
import test from 'node:test';
import { legacyRouteTarget, parseRoute } from '../../app/research_web/ui/core.mjs';
import { renderModuleSidebar } from '../../app/research_web/ui/module-navigation.mjs';
import { renderPrimaryRail } from '../../app/research_web/ui/shell.mjs';
import { siteCases, connectionCases } from './helpers/site-navigation.mjs';

for (const { hash, current, rail } of connectionCases()) {
  test(`app settings rail ${hash} selects ${current}`, () => {
    assert.deepEqual(rail.moduleItems.settings.filter(item => item.active).map(item => item.href), [current]);
  });
}

function sidebar(hash, account, render = renderModuleSidebar) {
  const html = render({ route: parseRoute(hash), account });
  const links = [...html.matchAll(/<a\b([^>]*)>/g)].map(([, attrs]) => ({
    href: attrs.match(/href="([^"]+)"/)[1].replaceAll('&amp;', '&'),
    active: attrs.includes('aria-current="page"'),
  }));
  return { menu: links.map(x => x.href), current: links.filter(x => x.active).map(x => x.href) };
}

for (const { account, hash, parent, menu, current } of siteCases()) {
  if (hash.startsWith('#/reports') || hash.startsWith('#/fingpt') || hash === '#/today') {
    test(`legacy rail ${account.id} ${hash}`, () => {
      const actual = sidebar(hash, account, renderPrimaryRail);
      const module = parent.split('?')[0];
      assert.deepEqual(actual.menu.filter(url => url.startsWith(module)), [parent]);
      assert.deepEqual(actual.current, [parent]);
    });
  }
  // The history workspace has its own active/deleted tabs after entering from settings.
  if (!menu || hash === '#/history') continue;
  test(`rendered sidebar ${account.id} ${hash}`, () => {
    const actual = sidebar(hash, account);
    assert.deepEqual(actual.menu.sort(), [...menu].sort());
    assert.deepEqual(actual.current, [current]);
  });
}

test('strategy pages accept one trailing slash without swallowing additional path segments', () => {
  for (const view of ['macro', 'cockpit', 'journal', 'etf', 'methods']) {
    const href = `#/simulation/${view}/`;
    assert.equal(parseRoute(href).simulationView, view, href);
    assert.equal(parseRoute(`${href}?x=1`).simulationView, view, href);
  }
  for (const hash of ['#/simulation/journal//', '#/simulation/journal/other', '#/simulation/unknown/']) {
    assert.equal(parseRoute(hash).simulationView, undefined, hash);
  }
});

test('asset labels distinguish search from the watchlist', () => {
  const html = renderModuleSidebar({ route: parseRoute('#/assets') });
  assert.match(html, /href="#\/assets\/search"[^>]*>全市场看盘<\/a>/);
  assert.match(html, /href="#\/assets"[^>]*>自选终端<\/a>/);
});

test('legacy links keep their destinations and filters without adding menu entries', () => {
  for (const [hash, expected] of [
    ['#/settings/account', '#/account'], ['#/settings/docs', '#/settings/general'],
    ['#/history?mode=fingpt', '#/fingpt?view=ask'], ['#/workbench/funds', '#/assets/funds'],
    ['#/workbench/industry', '#/intel/search?kind=research'], ['#/workbench/hot', '#/intel/hot'],
    ['#/assets?view=dossiers&dossier=example', '#/frameworks/entities/example'],
    ['#/reports/team', '#/reports?view=team'], ['#/reports/local', '#/reports?view=local'],
    ['#/intel/filings?code=600000', '#/assets?view=announcements&asset=600000&asset_type=stock'],
  ]) assert.equal(legacyRouteTarget(hash), expected, hash);
  for (const hash of ['#/history', '#/history?mode=claw', '#/history?view=deleted', '#/history?mode=fingpt&view=deleted']) {
    assert.equal(legacyRouteTarget(hash), null);
    assert.deepEqual(sidebar(hash).current, [hash]);
  }
  for (const page of ['qa', 'specialist', 'claw']) {
    const route = parseRoute(`#/${page}?session=old`);
    assert.deepEqual([route.page, route.sessionId], [page, 'old']);
  }
  for (const view of ['plans', 'skills', 'projects']) assert.equal(parseRoute(`#/claw?view=${view}`).clawView, view);
  assert.equal(parseRoute('#/automations').capabilityView, 'plans');
  for (const view of ['daily', 'hot', 'archive', 'weekly', 'monthly', 'manage']) {
    assert.equal(parseRoute(`#/aihot/${view}`).aihotTab, view);
  }
});
