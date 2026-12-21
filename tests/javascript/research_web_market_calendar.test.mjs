import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import { legacyRouteTarget, parseRoute } from '../../app/research_web/ui/core.mjs';
import { createDisclosureState } from '../../app/research_web/ui/disclosures.mjs';
import { RETIRED_MARKET_CALENDAR_REDIRECT } from '../../app/research_web/ui/market-calendar.mjs';
import { MARKET_HUB_VIEWS, resolveHubView } from '../../app/research_web/ui/market-hub.mjs';
import { renderModuleSidebar } from '../../app/research_web/ui/module-navigation.mjs';
import { marketWorkspaceModel } from '../../app/research_web/ui/shell-bridge.mjs';

const readText = (relPath) => fs.readFileSync(new URL(`../../${relPath}`, import.meta.url), 'utf8');

test('legacy market calendar routes redirect cleanly to unified #/intel/timeline in core.mjs', () => {
  assert.equal(legacyRouteTarget('#/market?view=calendar'), '#/intel/timeline');
  assert.equal(legacyRouteTarget('#/market?view=calendar&foo=1'), '#/intel/timeline');
  assert.equal(legacyRouteTarget('#/market?foo=1&view=calendar'), '#/intel/timeline');
  assert.equal(legacyRouteTarget('#/market/calendar'), '#/intel/timeline');
  assert.equal(legacyRouteTarget('#/market/calendar?date=2026-12-16'), '#/intel/timeline');
  assert.equal(legacyRouteTarget('#/market'), null);
  assert.equal(legacyRouteTarget('#/market?view=macro'), '#/simulation/macro');
  assert.equal(legacyRouteTarget('#/market?view=cockpit'), '#/simulation/cockpit');

  // Retired calendar view is no longer parsed as an active marketView
  const parsed = parseRoute('#/market?view=calendar');
  assert.notEqual(parsed.marketView, 'calendar');
  assert.equal(parseRoute('#/market?view=quotes&board_id=BK1234').marketBoardId, 'BK1234');
  assert.match(renderModuleSidebar({ route: parseRoute('#/market') }), /#\/market"[^>]*>市场/);
});

test('retired market-calendar dead stack is completely removed from runtime and replaced by a minimal stub', () => {
  assert.equal(RETIRED_MARKET_CALENDAR_REDIRECT, '#/intel/timeline');
  const stubSrc = readText('app/research_web/ui/market-calendar.mjs');
  assert.ok(stubSrc.length < 512, 'market-calendar.mjs must remain a minimal retired stub');
  assert.doesNotMatch(stubSrc, /innerHTML|createFinancialCalendarController|renderFinancialCalendar/);

  assert.equal(resolveHubView('calendar'), 'dashboard');
  assert.equal(MARKET_HUB_VIEWS.some((v) => v.id === 'calendar'), false);

  const model = marketWorkspaceModel({ route: { page: 'market', marketView: 'calendar' } });
  assert.equal(model.activeView, 'dashboard');
  assert.equal('calendarHtml' in model, false);

  assert.doesNotMatch(readText('app/research_web/ui/app.mjs'), /market-calendar\.mjs/);
  assert.doesNotMatch(readText('app/research_web/ui/market-dashboard.mjs'), /market-calendar\.mjs/);
  assert.doesNotMatch(readText('app/research_web/ui/index.html'), /market-calendar\.mjs/);
  assert.doesNotMatch(readText('app/research_web/ui/market-hub.mjs'), /calendarController|onCalendarClick|calendarHtml|market-calendar\.mjs/);
  assert.doesNotMatch(readText('app/research_web/ui/shell-bridge.mjs'), /calendarHtml/);
  assert.doesNotMatch(readText('app/research_web/ui_frontend/src/MarketWorkspace.tsx'), /CalendarHostView|calendarHtml/);
  assert.doesNotMatch(readText('app/research_web/ui_frontend/src/page-guide-catalog.ts'), /'market-calendar'/);
  assert.doesNotMatch(readText('app/research_web/ui_frontend/src/SecondarySidebar.tsx'), /view=calendar|\/market\/calendar/);
});

test('shell restores scoped horizontal scroll for replaced table elements', () => {
  const monthKey = 'financial-calendar:month:2026-11-01';
  const tableKey = 'financial-calendar:table:economic::all:2026-11-08';
  const element = (key, left = 0) => ({ dataset: { renderScrollKey: key }, scrollLeft: left });
  const root = (elements) => ({ querySelectorAll: (selector) => (selector === '[data-render-scroll-key]' ? elements : []) });
  const state = createDisclosureState();
  state.capture(root([element(monthKey, 321), element(tableKey, 102)]));
  const elements = [element(monthKey), element(tableKey), element('financial-calendar:table:ipo:ipo_listed:all:2026-11-08')];
  state.restore(root(elements));
  assert.deepEqual(elements.map((node) => node.scrollLeft), [321, 102, 0]);
});
