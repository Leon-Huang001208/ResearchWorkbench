import test from 'node:test';
import assert from 'node:assert/strict';
import {capacity, reference, readSystem, isDiagnostics, isImpact} from '../src/system-diagnostics.ts';

test('capacity requires usable storage identity or live connection', () => {
  for (const state of ['offline', 'mismatch', 'unknown']) assert.equal(capacity(15, state), '未确认');
  for (const n of [-1, null, '1', true, 2**54]) assert.equal(capacity(n, 'verified'), '未确认');
  assert.equal(capacity(0, 'low_space'), '0 B');
  assert.equal(capacity(1024**3, 'online'), '1 GiB');
});
test('only known dependencies and in-snapshot device numbers are named', () => {
  for (const key of ['storage.constructor','service.__proto__','device.1','device.0.key','private']) {
    assert.equal(reference(key,1), '未确认');
  }
  assert.equal(reference('device.0',1), '设备 1');
  assert.equal(reference('business.history',1), '历史资料');
  assert.equal(isDiagnostics({health:'healthy'}),false);
  assert.equal(isImpact({tasks:[null]}),false);
});
test('authenticated GET only, fixed errors, no third party requests', async t => {
  const signal = new AbortController().signal;
  const path = '/team/api/server/system/impact';
  let status = 200;
  const mock = t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url,path);
    assert.equal(options.headers['X-RWB-Page-User'],'a');
    assert.equal(options.method,'GET');
    assert.equal(options.redirect,'error');
    assert.equal(options.cache,'no-store');
    assert.equal(options.signal,signal);
    return Response.json(status === 200 ? {tasks:[]} : {error:'private'}, {status});
  });
  for (const url of ['//external'+path, 'https://external'+path, '/..'+path]) await readSystem(url,'a',signal);
  await readSystem(path,'',signal);
  assert.equal(mock.mock.callCount(),0);
  assert.deepEqual(await readSystem(path,'a',signal),{data:{tasks:[]}});
  for (const [code, expected] of [[401,/登录/],[403,/无权/],[503,/暂时/]]) {
    status = code;
    assert.match((await readSystem(path,'a',signal)).error,expected);
  }
});
