import test from 'node:test';
import assert from 'node:assert/strict';
import { loadEvents, retryEvent } from '../src/automation-events.ts';

const row = { id: 'a'.repeat(64), source: 'exchange', object_id: 'A', revision: 'v1', kind: 'announcement', created_at: 1, rules: [], blocked: null, subscriptions: { notify: { status: 'failed', attempt: 2 }, archive: { status: 'succeeded', attempt: 1 } } };

test('list requests one fresh page with cancellation', async t => {
  const { signal } = new AbortController();
  const page = { items: [row], total: 6 };
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/research/automations/events?offset=5&limit=5');
    assert.equal(options.signal, signal);
    assert.equal(options.cache, 'no-store');
    return Response.json(page);
  });
  assert.deepEqual(await loadEvents(5, signal), page);
});

test('disabled and denied never appear as an empty event journal', async t => {
  let status = 403;
  t.mock.method(globalThis, 'fetch', async () => new Response('', { status }));
  await assert.rejects(loadEvents(0), /无权/);
  status = 404;
  await assert.rejects(loadEvents(0), /未启用/);
});

test('only retry the failed subscription using the displayed attempt', async t => {
  const next = { ...row, subscriptions: { ...row.subscriptions, notify: { status: 'pending', attempt: 2 } } };
  const request = t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, `/api/research/automations/events/${row.id}/notify/retry`);
    assert.equal(options.method, 'POST');
    assert.equal(options.headers['X-Research-User-Action'], '?1');
    assert.deepEqual(JSON.parse(options.body), { attempt: 2 });
    return Response.json(next, { status: 202 });
  });
  await assert.rejects(retryEvent(row, 'archive'), /仅失败/);
  await assert.rejects(retryEvent({ ...row, blocked: 'rule_cycle' }, 'notify'), /仅失败/);
  assert.deepEqual(await retryEvent(row, 'notify'), next);
  assert.equal(request.mock.callCount(), 1);
});

test('conflicts and mismatched receipts are not successes', async t => {
  let status = 409;
  t.mock.method(globalThis, 'fetch', async () => Response.json(row, { status }));
  await assert.rejects(retryEvent(row, 'notify'), /状态已变化/);
  status = 202;
  await assert.rejects(retryEvent(row, 'notify'), /不明确/);
});

test('malformed event rows cannot enter the rendered list', async t => {
  t.mock.method(globalThis, 'fetch', async () => Response.json({ items: [{ ...row, rules: null }], total: 1 }));
  await assert.rejects(loadEvents(0), /格式异常/);
});
