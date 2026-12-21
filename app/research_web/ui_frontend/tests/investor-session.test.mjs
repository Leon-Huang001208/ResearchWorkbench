import test from 'node:test';
import assert from 'node:assert/strict';
import { api, authorize, question, readSession, roster, sendQuestion, sessionTitle } from '../src/investor-session.ts';

const person = { id: 'one', name: '示例', version: 2, kind: 'skill', institute_group: 'investors',
  enabled: true, status: 'enabled', readiness: { admitted: true } };

test('require explicit permission, group, enabled and published version', async t => {
  const variants = [{ enabled: false }, { status: 'disabled' }, { version: 0 }, { version: '2' },
    { kind: 'method' }, { readiness: undefined }, { readiness: { admitted: false } }, { institute_group: 'other' }];
  t.mock.method(api, 'capabilities', async () => ({ items: [person, ...variants.map(v => ({ ...person, ...v }))] }));
  assert.deepEqual(await roster(), [person]);
  await assert.rejects(authorize({ ...person, version: 1 }));
});

test('history rejects a foreign session, mixed binding or unrelated turn', async t => {
  const row = { id: 'sid', mode: 'claw', title: sessionTitle(person), capability: person,
    capability_history: [person], messages: [{ role: 'user', text: '问题' }] };
  let current = row;
  t.mock.method(api, 'detail', async () => current);
  assert.equal(await readSession('sid', person), row);
  for (const change of [{ id: 'other' }, { capability: { ...person, version: 1 } },
    { capability_history: [person, { ...person, id: 'other' }] }, { messages: [...row.messages, ...row.messages] }]) {
    current = { ...row, ...change };
    await assert.rejects(readSession('sid', person));
  }
});

test('prompt distinguishes inference, evidence and missing material', () => {
  const text = question('甲', '风险', '何时失效？');
  for (const word of ['甲', '风险', '何时失效', '看多', '看空', '反证', '验证指标', '转述', '原话', '未读取']) assert.ok(text.includes(word));
});

test('two independent sessions bind their own version, replay keeps the key, follow-up stays local', async t => {
  const calls = [];
  t.mock.method(api, 'message', async (...args) => {
    calls.push(args);
    return { accepted: calls.length !== 1 };
  });
  const second = { ...person, id: 'two', version: 3 };
  await assert.rejects(sendQuestion('left', person, '同题', 'key-left'));
  await sendQuestion('right', second, '同题', 'key-right');
  await sendQuestion('left', person, '同题', 'key-left');
  await sendQuestion('right', second, '仅右侧追问', 'key-next');
  assert.deepEqual(calls[0], calls[2]);
  assert.deepEqual(calls[0], ['left', { text: '同题', capability_id: 'one', capability_version: 2 }, 'key-left']);
  assert.deepEqual(calls[1], ['right', { text: '同题', capability_id: 'two', capability_version: 3 }, 'key-right']);
  assert.deepEqual(calls[3], ['right', { text: '仅右侧追问', capability_id: 'two', capability_version: 3 }, 'key-next']);
});
