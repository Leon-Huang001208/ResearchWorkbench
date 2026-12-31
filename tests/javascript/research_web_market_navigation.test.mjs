import assert from 'node:assert/strict';
import test from 'node:test';
import { createAPI, parseRoute, routeDocumentTitle } from '../../app/research_web/ui/core.mjs';
import { renderPrimaryRail } from '../../app/research_web/ui/shell.mjs';

test('market is a first-level workspace before assets with canonical tab and board routing', () => {
  assert.deepEqual(parseRoute('#/market?view=sectors'), { page: 'market', sessionId: null, marketView: 'sectors', marketBoardId: null });
  assert.equal(parseRoute('#/market?view=quotes&board_id=BK0420').marketBoardId, 'BK0420');
  assert.equal(parseRoute('#/market?view=invalid&board_id=../../host').marketView, 'overview');
  assert.equal(parseRoute('#/market?board_id=../../host').marketBoardId, null);
  const html = renderPrimaryRail({ page: 'market' });
  assert.ok(html.indexOf('href="#/market"') < html.indexOf('href="#/assets"'));
  assert.match(html, /href="#\/market"[^>]*aria-current="page"/);
});

test('Overview (and #/today alias) and market have distinct titles and only one active primary link', () => {
  assert.equal(parseRoute('').page, 'market');
  assert.equal(routeDocumentTitle(parseRoute('#/today')), '总览 · Research Workbench');
  assert.equal(routeDocumentTitle(parseRoute('#/overview')), '总览 · Research Workbench');
  for (const [href, expectedActiveHref] of [
    ['#/overview', '#/overview'],
    ['#/today', '#/overview'],
    ['#/market', '#/market'],
  ]) {
    const html = renderPrimaryRail({ route: parseRoute(href) });
    assert.match(html, /class="rail-brand" href="#\/market"/);
    const current = [...html.matchAll(/<a href="([^"]+)"[^>]*aria-current="page"/g)];
    assert.deepEqual(current.map(match => match[1]), [expectedActiveHref]);
  }
});

test('market requests use the existing same-origin authenticated API transport', async () => {
  const calls = [];
  const api = createAPI({ logger() {}, fetcher: async (url, options) => { calls.push({ url, options }); return { ok: true, status: 200, json: async () => ({ data_success: true, status: 'complete', rows: [] }) }; } });
  await api.executeDataTool('get_stock_quote', { arguments: { exchange: 'ALL' }, scope: 'market', refresh: true }, { userAction: true });
  assert.equal(calls[0].url, '/api/research/data/tools/get_stock_quote/execute');
  assert.equal(calls[0].options.method, 'POST');
  assert.equal(calls[0].options.credentials, 'same-origin');
  assert.equal(calls[0].options.headers['X-Research-User-Action'], '?1');
});
