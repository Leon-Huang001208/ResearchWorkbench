import assert from 'node:assert/strict';
import test from 'node:test';
import { parseRoute } from '../../app/research_web/ui/core.mjs';
import { createDisclosureState } from '../../app/research_web/ui/disclosures.mjs';
import { createFinancialCalendarController, renderFinancialCalendar } from '../../app/research_web/ui/market-calendar.mjs';
import { renderModuleSidebar } from '../../app/research_web/ui/module-navigation.mjs';

const clock = () => new Date('2026-11-07T16:30:00Z');
const calendarModule = () => import('../../app/research_web/ui/market-calendar.mjs');
const unpack = (path, options) => ({ path, body: options?.body || {} });
const toolResult = (rows = [], extra = {}) => ({
  data_success: true,
  status: 'complete',
  rows,
  retrieved_at: '2026-11-07T16:30:00Z',
  as_of: '2026-11-07T16:30:00Z',
  provider_metadata: { observed_at: '2026-11-07T16:30:00Z' },
  ...extra,
});
const envelope = (days = [], snapshot_id = 'snapshot-1') => ({ snapshot_id, days, sources: [] });

test('financial calendar is a direct market subpage and leaves existing market links intact', () => {
  const route = parseRoute('#/market?view=calendar');
  assert.equal(route.marketView, 'calendar');
  assert.equal(parseRoute('#/market?view=quotes&board_id=BK1234').marketBoardId, 'BK1234');
  assert.match(renderModuleSidebar({ route }), /view=calendar" aria-current="page">财经日历/);
  const html = renderFinancialCalendar({});
  assert.match(html, /<h1[^>]*>财经日历<\/h1>/);
  assert.doesNotMatch(html, /data-market-action="(?:pause|refresh)"/);
});

test('financial calendar controller starts only same-origin calendar reads via DataHub official schedule tool', async () => {
  const calls = [];
  const controller = createFinancialCalendarController({ api: { request: async (path, options) => { calls.push({ path, method: options.method, body: options.body }); return toolResult(); } }, now: clock });
  await controller.activate();
  controller.cancel();
  assert.equal(calls.length, 6);
  assert.ok(calls.every(c => c.path === '/data/tools/get_economic_calendar/execute' && c.method === 'POST' && c.body.scope === 'calendar' && c.body.arguments.scope === 'official_schedule'));
  assert.deepEqual(calls.slice(0, 3).map(c => c.body.arguments.source_id), ['fed_fomc', 'bls_cpi', 'bls_jobs']);
});

test('Shanghai week, month date selection and category parameters stay independent', async () => {
  const { createFinancialCalendarController } = await calendarModule();
  const calls = [];
  const controller = createFinancialCalendarController({ now: clock, api: { request: async (path, options) => { calls.push(unpack(path, options)); return toolResult([{ id: 'e1', date: '2026-11-08', title: 'FOMC' }]); } } });
  await controller.activate();
  assert.equal(calls.splice(0).length, 6);
  assert.equal(controller.state.mode, 'week');
  assert.equal(controller.state.today, '2026-11-08');
  assert.equal(controller.state.summary.days[0].date, '2026-11-02');
  assert.equal(controller.state.summary.days.at(-1).date, '2026-11-08');
  await controller.setMode('month');
  assert.equal(calls.splice(0).length, 6);
  assert.equal(controller.state.summary.days[0].date, '2026-11-01');
  assert.equal(controller.state.summary.days.at(-1).date, '2026-11-30');
  assert.deepEqual(controller.state.events.days.map(d => d.date), ['2026-11-08']);
  await controller.shiftPeriod(1);
  assert.equal(calls.splice(0).length, 6);
  assert.equal(controller.state.summary.days[0].date, '2026-12-01');
  assert.equal(controller.state.summary.days.at(-1).date, '2026-12-31');
  assert.deepEqual(controller.state.events.days.map(d => d.date), ['2026-12-01']);
  await controller.setDay('2026-12-04');
  assert.equal(calls.splice(0).length, 3);
  assert.deepEqual(controller.state.events.days.map(d => d.date), ['2026-12-04']);
  await controller.setCategory('ipo');
  assert.equal(calls.length, 0);
  assert.equal(controller.state.events.days[0].status, 'not_connected');
  await controller.setMarket('hk');
  await controller.setSubtype('ipo_lottery');
  await controller.setCategory('inst');
  await controller.setHoldingType('inc');
  await controller.setFilterSet('topAum');
  assert.equal(calls.length, 0);
  assert.equal(controller.state.market, 'hk');
  assert.equal(controller.state.holdingType, 'inc');
  assert.equal(controller.state.filterSet, 'topAum');
  assert.equal(controller.state.subtype, '');
  await controller.setCategory('economic');
  assert.equal(calls.length, 3);
});

test('daily pagination uses the original snapshot and discarded responses cannot overwrite new categories', async () => {
  const { createFinancialCalendarController } = await calendarModule();
  const pending = [];
  const day = '2026-11-08';
  let summaryDone = false;
  const controller = createFinancialCalendarController({ now: clock, api: { request(path, { body, signal }) {
    if (!summaryDone) return Promise.resolve(toolResult());
    return new Promise(resolve => pending.push({ source_id: body.arguments.source_id, resolve, signal }));
  } } });
  const first = controller.activate();
  for (let i = 0; i < 10 && pending.length === 0; i++) await Promise.resolve();
  summaryDone = true;
  const second = controller.setCategory('report');
  assert.equal(controller.state.events.days[0].status, 'not_connected');
  assert.deepEqual(controller.state.events.days[0].items, []);
  pending.forEach(entry => {
    assert.equal(entry.signal.aborted, true);
    entry.resolve(toolResult([{ id: 'late', date: day, title: 'Late' }]));
  });
  await Promise.allSettled([first, second]);
  assert.deepEqual(controller.state.events.days[0].items, []);
});

test('pagination keeps immutable first-page rows and requires explicit reread after snapshot expiry', async () => {
  const { createFinancialCalendarController } = await calendarModule();
  const day = '2026-11-08';
  const rows = Array.from({ length: 25 }, (_, i) => ({ id: `ev-${String(i).padStart(2, '0')}`, date: day, title: `事件 ${String(i).padStart(2, '0')}` }));
  let calls = 0;
  const controller = createFinancialCalendarController({ now: clock, logger() {}, api: { async request(path, options) {
    calls++;
    return toolResult(options.body.arguments.source_id === 'fed_fomc' ? rows : []);
  } } });
  await controller.activate();
  const callsAfterActivate = calls;
  const dayState = () => controller.state.events.days.find(d => d.date === day);
  assert.equal(dayState().items.length, 20);
  assert.equal(dayState().has_more, true);
  await controller.loadMore(day);
  assert.equal(calls, callsAfterActivate);
  assert.equal(dayState().items.length, 25);
  assert.equal(dayState().has_more, false);
  const firstId = dayState().items[0].id;
  assert.equal(firstId, 'ev-00');
  controller.state.events.snapshot_id = 'expired-snapshot';
  dayState().has_more = true;
  await controller.loadMore(day);
  assert.equal(controller.state.pageErrors.get(day).reload, true);
});

test('unknown and partially observed counts, exact fields and links retain their meaning', async () => {
  const { renderFinancialCalendar } = await calendarModule();
  const date = '2026-11-08';
  const state = { mode: 'week', date, today: date, category: 'economic',
    summary: envelope([{ date, status: 'partial', counts: { economic: 2, ipo: null, notify: null, report: null } }]),
    events: { ...envelope([{ date, status: 'partial', items: [{ id: '1', date, title: '<img onerror=alert(1)>', date_precision: 'date_range', end_date: '2026-11-09', source_id: 'fomc', source_url: 'https://www.federalreserve.gov/calendar.htm', observed_at: '2026-11-07T19:00:00Z', actual: 0 }, { id: '2', date, title: '无可用来源链接', source_url: 'javascript:alert(1)' }], total: 2, has_more: false }]), sources: [{ id: 'fomc', label: '美联储', url: 'https://www.federalreserve.gov/calendar.htm', status: 'partial', observed_at: '2026-11-07T19:00:00Z' }] },
  };
  const html = renderFinancialCalendar(state);
  assert.match(html, /≥2/);
  assert.match(html, /未覆盖/);
  assert.match(html, /部分覆盖/);
  assert.match(html, /11月9日/);
  assert.match(html, /美联储/);
  assert.match(html, /href="https:\/\/www\.federalreserve\.gov\/calendar\.htm"/);
  assert.match(html, />0<\/td>/);
  assert.match(html, /&lt;img/);
  assert.doesNotMatch(html, /<img|href="javascript:/);
});

test('disconnected categories retain their table schema and distinguish an empty covered date', async () => {
  const { renderFinancialCalendar } = await calendarModule();
  const date = '2026-11-08';
  const base = { mode: 'month', date, today: date };
  const missing = renderFinancialCalendar({ ...base, category: 'notify', subtype: 'notify_contract',
    events: envelope([{ date, status: 'not_connected', items: [], total: null, has_more: false }], null),
  });
  assert.match(missing, /<th scope="col">合同标的<\/th>/);
  assert.match(missing, /colspan="4">尚未接入<\/td>/);
  const empty = renderFinancialCalendar({ ...base, category: 'economic',
    events: envelope([{ date, status: 'covered', items: [], total: 0, has_more: false }]),
  });
  assert.match(empty, /colspan="6">当天没有事件<\/td>/);
  assert.doesNotMatch(empty, /尚未接入/);
});

test('shell restores scoped horizontal scroll for replaced calendar and table elements', async () => {
  const { renderFinancialCalendar } = await calendarModule();
  const date = '2026-11-08';
  const html = renderFinancialCalendar({ mode: 'month', date, today: date, category: 'economic' });
  const [monthKey, tableKey] = [...html.matchAll(/data-render-scroll-key="([^"]+)"/g)].map(match => match[1]);
  assert.deepEqual([monthKey, tableKey], ['financial-calendar:month:2026-11-01', 'financial-calendar:table:economic::all:2026-11-08']);
  const element = (key, left = 0) => ({ dataset: { renderScrollKey: key }, scrollLeft: left });
  const root = elements => ({ querySelectorAll: selector => selector === '[data-render-scroll-key]' ? elements : [] });
  const state = createDisclosureState();
  state.capture(root([element(monthKey, 321), element(tableKey, 102)]));
  const elements = [element(monthKey), element(tableKey), element('financial-calendar:table:ipo:ipo_listed:all:2026-11-08')];
  state.restore(root(elements));
  assert.deepEqual(elements.map(node => node.scrollLeft), [321, 102, 0]);
});

test('macro summary availability remains visible while another category is selected', async () => {
  const { renderFinancialCalendar } = await calendarModule();
  const date = '2026-11-08';
  const html = renderFinancialCalendar({ mode: 'month', date, today: date, category: 'report',
    summary: { ...envelope([{ date, status: 'stale', counts: { economic: 1 } }]), sources: [{ id: 'bls', status: 'unavailable' }] },
    events: envelope([{ date, status: 'not_connected', items: [], total: null }], null),
  });
  assert.match(html, /role="status"[^>]*>经济数据：部分来源已陈旧；部分来源暂不可用/);
  assert.match(html, /title="经济数据：≥1 · 数据已陈旧/);
  assert.match(html, /colspan="3">尚未接入/);
});
