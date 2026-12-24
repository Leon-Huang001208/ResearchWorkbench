import test from 'node:test';
import assert from 'node:assert/strict';
import { simulateReportSchedules, simulationLabel } from '../src/report-schedule-simulation.ts';

const time = '2026-09-11T10:00:00.000001+00:00';
const row = { workflow_id: 'weekly', eligible: true, saved_next_run_at: time, legacy_next_run_at: time, automation_next_run_at: time };
const signal = new AbortController().signal;

test('simulation only requests preview with page identity', async t => {
  const request = t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/research/automations/migrations/report-schedules/preview');
    assert.equal(options.method, 'POST');
    assert.equal(options.headers.get('X-RWB-Page-User'), 'fixture');
    assert.equal(options.signal, signal);
    assert.deepEqual(JSON.parse(options.body), {});
    return Response.json({ items: [row] });
  });
  const before = globalThis.__RWB_USER_ID__;
  try {
    globalThis.__RWB_USER_ID__ = 'fixture';
    assert.deepEqual(await simulateReportSchedules(signal), [row]);
    assert.equal(request.mock.callCount(), 1);
  } finally {
    if (before === undefined) delete globalThis.__RWB_USER_ID__;
    else globalThis.__RWB_USER_ID__ = before;
  }
});

test('old preview, invalid date, duplicate and submillisecond disagreement fail closed', async t => {
  let items;
  t.mock.method(globalThis, 'fetch', async () => Response.json({ items }));
  for (items of [[{ workflow_id: 'old', eligible: true }], [row, row], [{ ...row, legacy_next_run_at: time.replace('000001', '000002') }], [{ ...row, automation_next_run_at: 'invalid' }]]) {
    await assert.rejects(simulateReportSchedules(signal), /不完整/);
  }
});

test('excluded plans show a safe reason and missing times', async t => {
  const blocked = { workflow_id: 'x', eligible: false, reason: 'schedule_owner_required' };
  t.mock.method(globalThis, 'fetch', async () => Response.json({ items: [blocked] }));
  assert.match(simulationLabel((await simulateReportSchedules(signal))[0]), /权限/);
  assert.doesNotMatch(simulationLabel({ ...blocked, reason: 'raw error' }), /raw/);
});

test('server error content stays private', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response('raw', { status: 403 }));
  await assert.rejects(simulateReportSchedules(signal), /无权/);
});
