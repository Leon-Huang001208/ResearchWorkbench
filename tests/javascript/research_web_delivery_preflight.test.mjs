import assert from 'node:assert/strict';
import test from 'node:test';
import {preflight, priorityNodes, selectContracts} from '../../scripts/delivery_preflight.mjs';

const shell = 'tests/javascript/research_web_shell.test.mjs';
const other = 'tests/javascript/research_web_api.test.mjs';
const available = new Map([[shell, true], [other, false]]);
const ui = 'app/research_web/ui_frontend/src/main.tsx';
const pending = {requiredValidationIds: ['api'], externalGateIds: ['check'], releaseGateIds: ['device']};

function fixture(changedFiles = [ui]) {
  const calls = [];
  const events = [];
  const options = {
    plan: () => ({binding: {headCommit: 'a'}, changedFiles, receiptTemplate: pending}),
    available, report: event => events.push(event),
    fingerprint: () => 'current', build: () => calls.push('build'),
    test: (files, strict) => calls.push({files, strict}),
  };
  return {calls, events, options};
}

test('docs keep all gates pending and do not start JS or builds', () => {
  const {options, calls, events} = fixture(['docs/AGENT_WORKFLOW.md']);
  preflight(options);
  assert.deepEqual(calls, []);
  assert.deepEqual(events[0].pending, pending);
  assert.equal(events.at(-1).preflight, 'not applicable');
  assert.deepEqual(selectContracts([other], available), {shell: false, files: [other]});
});

test('cross-module changes include bundle and changed JS exactly once, even on a warm rerun', () => {
  const {options, calls} = fixture([ui, shell, other, 'app/research_web/api.py']);
  preflight(options);
  preflight(options);
  assert.deepEqual(calls, Array(2).fill({files: [other, shell], strict: true}));
});

test('stale build is replaced and verified before strict tests', () => {
  const {options, calls} = fixture();
  const hashes = ['', 'current', 'current'];
  preflight({...options, fingerprint: () => hashes.shift()});
  assert.deepEqual(calls, ['build', {files: [shell], strict: true}]);
});

test('failed build, invalid output and failed tests stop immediately', () => {
  const {options, calls, events} = fixture();
  const fail = () => { throw new Error('failed'); };
  assert.throws(() => preflight({...options, fingerprint: () => '', build: fail}), /failed/);
  assert.throws(() => preflight({...options, fingerprint: () => ''}), /stale/);
  assert.deepEqual(calls, ['build']);
  assert.throws(() => preflight({...options, test: fail}), /failed/);
  assert.ok(!events.some(event => event.preflight === 'passed'));
  assert.throws(() => selectContracts([ui], new Map()), /missing/);
});

test('HEAD, WIP and build drift invalidate success', () => {
  const {options} = fixture();
  for (const key of ['headCommit', 'changeSetSha256']) {
    let id = 0;
    assert.throws(() => preflight({...options, plan: () => ({...options.plan(), binding: {[key]: ++id}})}), /candidate changed/);
  }
  const hashes = ['a', 'b'];
  assert.throws(() => preflight({...options, fingerprint: () => hashes.shift()}), /shell changed/);
});

test('known failures precede affected nodes and block the build on failure', () => {
  const failed = 'tests/research_web/test_datahub.py::test_known';
  const direct = 'tests/unit/test_direct.py::test_other';
  const nodes = priorityNodes([failed], [direct, failed]);
  assert.deepEqual(nodes, [failed, direct]);
  assert.throws(() => priorityNodes(['tests/../test_other.py::test_bad']));
  assert.throws(() => priorityNodes(Array.from({length: 21}, (_, i) => failed + i)));
  const {options, calls} = fixture();
  assert.throws(() => preflight({...options, nodes, fingerprint: () => '', pytest(ids, head) {
    assert.deepEqual(ids, nodes);
    assert.equal(head, 'a');
    throw new Error('known failure');
  }}), /known failure/);
  assert.deepEqual(calls, []);
});
