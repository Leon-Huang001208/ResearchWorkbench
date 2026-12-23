import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import failures, {executeTests, nodeBatch, runBatch} from '../../scripts/local_node_checks.mjs';
import {planVerification} from '../../scripts/plan_verification.mjs';
import {CENTER_DOCUMENT_NAMES} from '../../scripts/build_documentation_center.mjs';

const projectRoot = fileURLToPath(new URL('../../', import.meta.url));
const plan = (changedFiles, signals = []) => planVerification({projectRoot, changedFiles, signals});
const pages = [...CENTER_DOCUMENT_NAMES, 'api-manual'].map(name => `outputs/research-web-architecture/${name}.html`);
const governance = 'tests/javascript/actions_quota_governance.test.mjs';

test('generated pages match the documentation builder exactly and retain mandatory gates', () => {
  const policy = JSON.parse(fs.readFileSync(new URL('../../.agents/verification-policy.json', import.meta.url)));
  const route = policy.rules.find(rule => rule.id === 'documentation-center-pages');
  assert.deepEqual(route.match, {files: [...pages].sort(), prefixes: [], segments: [], suffixes: []});
  const result = plan(pages);
  assert.deepEqual(result.changeSummary.ruleIds, ['documentation-center-pages']);
  assert.deepEqual(result.receiptTemplate.requiredValidationIds.sort(), ['documentation-governance', 'research-web-verification-full']);
  assert.deepEqual(result.receiptTemplate.externalGateIds, ['project-constraints']);
  for (const name of ['index', 'api-atlas']) {
    assert.deepEqual(plan([`outputs/research-web-architecture/${name}.html`]).changeSummary.ruleIds, ['research-web-architecture-generated']);
  }
  for (const file of ['outputs/research-web-architecture/reference-datahub-tools-new.html',
    'tests/javascript/research_web_future.test.mjs', 'app/research_web/datahub/new.py']) {
    const unknown = plan([pages[0], file]);
    assert.ok(unknown.uncoveredRisks.includes('unknown_impact_boundary'));
    assert.equal(unknown.requiredLevel, 'L4');
  }
});

test('mixed changes keep all local and external IDs and run overlapping Node files once', () => {
  const files = [pages[0], governance, 'app/research_web/datahub/broker.py', 'tests/research_web/test_mcp_task_contracts.py'];
  const result = plan(files, ['validation_failure']);
  assert.equal(result.requiredLevel, 'L4');
  assert.deepEqual(result.uncoveredRisks, []);
  const batch = nodeBatch(result);
  assert.equal(batch.files.filter(file => file === governance).length, 1);
  assert.equal(batch.gates.filter(gate => gate.paths.includes(governance)).length, 2);
  assert.deepEqual(new Set([...batch.gates.map(gate => gate.id), ...batch.pending]), new Set(result.receiptTemplate.requiredValidationIds));
  assert.ok(batch.pending.includes('research-web-datahub-core'));
  assert.equal(batch.pending.filter(id => id === 'research-web-datahub-core').length, 1);
  assert.deepEqual(batch.ci, result.receiptTemplate.externalGateIds);
  for (const file of files) {
    const single = plan([file]);
    for (const lane of ['local', 'ci', 'realMachine']) {
      for (const gate of single[lane]) assert.ok(result[lane].some(item => item.id === gate.id));
    }
  }
});

test('execution rejects changed candidates, dirty trees, unsafe arguments and subprocess failures', () => {
  const input = {...plan([pages[0]]), binding: {headCommit: 'first'}, changeSet: {entries: [{origin: 'committed'}]}};
  const events = [];
  const report = event => events.push(event);
  for (const result of [{status: 1}, {status: null, signal: 'SIGTERM'}, {error: new Error('spawn failed')}]) {
    assert.throws(() => runBatch(() => input, () => result, report), /failed/);
  }
  const success = files => ({status: 0, summaries: Object.fromEntries(files.map(file => [file,
    {tests: 1, passed: 1, failed: 0, cancelled: 0, skipped: 0, todo: 0}]))});
  assert.throws(() => runBatch(() => input, () => ({status: 0}), report), /incomplete/);
  let reads = 0;
  assert.throws(() => runBatch(() => ({...input, binding: {headCommit: reads++}}), success, report), /candidate changed/);
  assert.throws(() => runBatch(() => ({...input, changeSet: {entries: [{origin: 'untracked'}]}}), assert.fail, report), /clean checkout/);
  assert.throws(() => nodeBatch({...input, local: [{value: 'node --test ../outside.test.mjs'}]}), /unsupported/);
  assert.ok(events.every(event => event.nodeTests !== 'passed'));
  runBatch(() => input, success, report);
  assert.deepEqual(events.at(-1).gateIds, ['research-web-verification-full']);
});

test('core is limited to broker contracts and external dispatch in the new routes', () => {
  const core = files => plan(files).receiptTemplate.requiredValidationIds.includes('research-web-datahub-core');
  for (const name of ['__init__', 'broker', 'task_contracts', 'providers_external', 'providers_alphadesk']) {
    assert.ok(core([...pages, `app/research_web/datahub/${name}.py`]));
  }
  assert.ok(core(['tests/research_web/test_datahub.py']));
  assert.equal(core([...pages, 'app/research_web/datahub/desk_wiki.py', 'tests/research_web/test_public_sources_phase2.py',
    'tests/research_web/test_mcp_task_contracts.py', 'scripts/dev_preview.py']), false);
});

test('failure events identify both owners and leave the other gate unverified', async () => {
  const output = [];
  for await (const line of failures([{type: 'test:fail', data: {file: governance}}])) output.push(JSON.parse(line).failedFile);
  const ok = 'tests/javascript/other.test.mjs';
  const local = ['first', 'second', 'third'].map((id, i) => ({id, value: `node --test ${i === 2 ? ok : governance}`}));
  const events = [];
  assert.throws(() => runBatch(() => ({local, receiptTemplate: {}, changeSet: {entries: []}}),
    () => ({status: 1, failedFiles: output}), event => events.push(event)), /Node tests failed/);
  assert.deepEqual(events.at(-1).failedGateIds, ['first', 'second']);
  assert.deepEqual(events.at(-1).unverifiedGateIds, ['third']);
  assert.throws(() => executeTests(['missing.test.mjs']), /unavailable|nested Node/);
});

test('isolated Node process cannot certify empty, skipped, partial, TODO or failed files', t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-batch-'));
  t.after(() => fs.rmSync(dir, {recursive: true, force: true}));
  fs.mkdirSync(path.join(dir, 'tests/javascript'), {recursive: true});
  const cases = {empty: '', skipped: "test.skip('s', () => {})", todo: "test.todo('t')",
    partial: "test('ok', () => {}); test.skip('s', () => {})", failure: "test('bad', () => assert.fail())",
    complete: "test('ok', () => {})"};
  const files = Object.keys(cases).map(key => `tests/javascript/${key}.test.mjs`);
  for (const [i, source] of Object.values(cases).entries()) {
    fs.writeFileSync(path.join(dir, files[i]), `import test from 'node:test'; import assert from 'node:assert'; ${source}`);
  }
  const runner = new URL('../../scripts/local_node_checks.mjs', import.meta.url).href;
  const invoke = selected => spawnSync(process.execPath, ['--input-type=module', '-e', `
    import {executeTests, runBatch} from ${JSON.stringify(runner)};
    const files = ${JSON.stringify(selected)};
    const local = files.map(file => ({id: file, value: 'node --test ' + file}));
    if (local[4]) local.push({...local[4], id: 'second-owner'});
    try {
      runBatch(() => ({local, receiptTemplate: {}, changeSet: {entries: []}}),
        paths => {
          const result = executeTests(paths, process.cwd());
          console.error(JSON.stringify({exit: result.status}));
          return result;
        }, event => console.error(JSON.stringify(event)));
    } catch { process.exitCode = 1; }
  `], {cwd: dir, env: {PATH: process.env.PATH}, encoding: 'utf8'});
  const zero = invoke(files.slice(0, 4));
  assert.equal(zero.status, 1, zero.stderr);
  const blocked = zero.stderr.trim().split('\n').map(line => JSON.parse(line));
  assert.ok(blocked.some(event => event.exit === 0));
  assert.equal(blocked.at(-1).nodeTests, 'blocked');
  assert.deepEqual(blocked.at(-1).unverifiedGateIds, files.slice(0, 4));
  const result = invoke(files);
  assert.equal(result.status, 1, result.stderr);
  const events = result.stderr.trim().split('\n').map(line => JSON.parse(line));
  assert.deepEqual(events.at(-1).failedGateIds, [files[4], 'second-owner']);
  assert.ok(events.every(event => event.nodeTests !== 'passed'));
  const evidence = events.find(event => event.incomplete);
  if (!evidence.summaries[files[5]]) {
    // Older Node runners have no per-file summaries. Every file must stay unverified.
    assert.deepEqual(evidence.incomplete, files);
    return;
  }
  assert.deepEqual(evidence.incomplete, files.slice(0, 5));
  assert.equal(evidence.summaries[files[3]].skipped, 1);
});

test('no planned Node files means no gate can be certified', () => {
  const events = [];
  runBatch(() => ({local: [], receiptTemplate: {}, changeSet: {entries: []}}), assert.fail, event => events.push(event));
  assert.deepEqual(events.at(-1), {nodeTests: 'not applicable'});
});
