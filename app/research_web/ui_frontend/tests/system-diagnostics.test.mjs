import test from 'node:test';
import assert from 'node:assert/strict';
import {parseRoute} from '../../ui/core.mjs';
import {secondaryEntries} from '../../ui/module-navigation.mjs';
import {resolveSettingsSection} from '../../ui/settings.mjs';
import {impactReasons, impactStates, label, capacity, reference, readSystem, isDiagnostics, isImpact} from '../src/system-diagnostics.ts';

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
    const result = await readSystem(path,'a',signal);
    assert.match(result.error,expected);
    assert.equal(!!result.denied, code !== 503);
  }
});


test('management deep link is available to logged-in members and administrators only', () => {
  const route = parseRoute('#/settings/system');
  assert.equal(resolveSettingsSection(route, [], null), 'general');
  assert.ok(!secondaryEntries(route).some(item => item.id === 'system'));
  for (const role of ['user', 'admin']) {
    const account = {role};
    assert.equal(resolveSettingsSection(route, [], account), 'system');
    const entry = secondaryEntries(route, {account}).find(item => item.id === 'system');
    assert.equal(entry.href, '#/settings/system');
    assert.equal(entry.active, true);
  }
});

test('tracking faults have localized labels without echoing unrecognized evidence', () => {
  for (const status of ['blocked', 'incomplete', 'invalid', 'disconnected', 'action_required']) {
    assert.notEqual(label(impactStates, status), '未确认');
    if (status !== 'action_required') assert.notEqual(label(impactReasons, `session_${status}`), '未确认');
  }
  for (const reason of ['not_accepted', 'previous_run_unconfirmed', 'daily_model_limit', 'execution_unknown', 'execution_not_accepted']) {
    assert.notEqual(label(impactReasons, `discovery_${reason}`), '未确认');
  }
  assert.equal(label(impactReasons, 'private-info'), '未确认');
  assert.equal(label(impactStates, 'constructor'), '未确认');
});

test('diagnostics binds the same page account and discards unauthorized response bodies', async t => {
  const path = '/api/server/system/diagnostics';
  t.mock.method(globalThis, 'fetch', async (url, {headers}) => {
    assert.equal(url, path);
    assert.equal(headers['X-RWB-Page-User'], 'admin-id');
    return Response.json({private:'forbidden'}, {status:403});
  });
  assert.deepEqual(await readSystem(path, 'admin-id', new AbortController().signal), {
    denied: true, error: '当前账号无权查看',
  });
});
