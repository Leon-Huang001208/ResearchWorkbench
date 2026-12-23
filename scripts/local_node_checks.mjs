// Run only the Node test portion of a clean Git-bound plan. No shell execution or PASS cache.
import fs from 'node:fs';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';
import {validateProjectTaskContext} from './plan_verification.mjs';
import {planGitVerification, safeRegularFile, assertNoSymlinkComponents} from '../.agents/runtime/leon-engineering/lib/verification/index.mjs';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));

export function nodeBatch(plan) {
  const files = new Set(), gates = [], pending = [];
  for (const gate of plan.local) {
    if (!gate.value.startsWith('node --test ')) {
      pending.push(gate.id);
      continue;
    }
    const paths = gate.value.split(' ').slice(2);
    if (paths.some(file => !/^tests\/javascript\/[a-zA-Z0-9_-]+\.test\.mjs$/.test(file))) {
      throw new Error(`unsupported Node test arguments for ${gate.id}`);
    }
    gates.push({id: gate.id, level: gate.level, paths});
    for (const file of paths) files.add(file);
  }
  return {files: [...files], gates, pending, ci: plan.receiptTemplate.externalGateIds,
    realMachine: plan.receiptTemplate.releaseGateIds};
}

// The standard reporter still prints the complete test output. Use structured
// runner events for attribution, never test names or human-readable stack traces.
export default async function* failures(events) {
  for await (const {type, data} of events) {
    if (type === 'test:summary' && data.file) yield JSON.stringify({summary: data}) + '\n';
    if (type === 'test:fail') yield JSON.stringify({failedFile: data.file ?? null}) + '\n';
  }
}

export function executeTests(files, cwd = root) {
  cwd = fs.realpathSync(cwd);
  if (process.env.NODE_TEST_CONTEXT) throw new Error('nested Node test execution is unsupported');
  for (const file of files) safeRegularFile(cwd, file, 'PATH_ERROR');
  const result = spawnSync(process.execPath, ['--test', '--test-reporter=spec',
    '--test-reporter-destination=stdout', `--test-reporter=${import.meta.url}`,
    '--test-reporter-destination=stderr', ...files], {cwd, stdio: ['ignore', 'inherit', 'pipe'], encoding: 'utf8'});
  const failedFiles = new Set();
  const summaries = {};
  for (const line of (result.stderr ?? '').split('\n').filter(Boolean)) {
    try {
      const {failedFile, summary} = JSON.parse(line);
      const location = failedFile ?? summary?.file;
      if (location) {
        const file = path.relative(cwd, path.resolve(cwd, location)).split(path.sep).join('/');
        if (!files.includes(file)) continue;
        if (failedFile || !summary.success) failedFiles.add(file);
        if (summary) summaries[file] = summary.counts;
      }
    } catch {
      process.stderr.write(line + '\n');
    }
  }
  return {status: result.status, signal: result.signal, error: result.error, summaries, failedFiles: [...failedFiles]};
}

export function runBatch(readPlan, run, report) {
  const before = readPlan();
  if (before.changeSet.entries.some(item => item.origin !== 'committed')) {
    throw new Error('clean checkout required');
  }
  const batch = nodeBatch(before);
  report({binding: before.binding, ...batch});
  if (!batch.files.length) return report({nodeTests: 'not applicable'});
  const result = run(batch.files);
  const incomplete = batch.files.filter(file => {
    const c = result.summaries?.[file];
    return !c || !(c.tests > 0 && c.passed === c.tests && c.failed === 0 &&
      c.cancelled === 0 && c.skipped === 0 && c.todo === 0);
  });
  report({summaries: result.summaries, incomplete});
  if (result.error || result.status !== 0 || result.failedFiles?.length || incomplete.length) {
    const failedFiles = result.failedFiles ?? [];
    const failed = batch.gates.filter(gate => gate.paths.some(file => failedFiles.includes(file)));
    report({nodeTests: 'blocked', failedFiles, failedGateIds: failed.map(g => g.id),
      unverifiedGateIds: batch.gates.filter(g => !failed.includes(g)).map(g => g.id)});
    if (result.error) throw result.error;
    if (result.status === 0) throw new Error('incomplete Node test evidence');
    throw new Error(`Node tests failed (${result.signal ?? result.status})`);
  }
  if (JSON.stringify(before.binding) !== JSON.stringify(readPlan().binding)) {
    throw new Error('candidate changed during Node tests');
  }
  report({nodeTests: 'passed', binding: before.binding, gateIds: batch.gates.map(gate => gate.id)});
}

if (process.argv[1] && fs.realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const start = performance.now();
  const report = event => {
    const line = JSON.stringify({at: new Date().toISOString(), pid: process.pid,
      elapsedMs: Math.round(performance.now() - start), ...event});
    console.error(line);
    assertNoSymlinkComponents(root, 'logs/local-node-checks.jsonl', {required: false});
    fs.mkdirSync(path.join(root, 'logs'), {recursive: true});
    fs.appendFileSync(path.join(root, 'logs/local-node-checks.jsonl'), line + '\n');
  };
  try {
    const {values} = parseArgs({options: {'task-context': {type: 'string'}, help: {type: 'boolean'}, base: {type: 'string'}, signal: {type: 'string', multiple: true}}});
    if (values.help) {
      console.log(`node scripts/local_node_checks.mjs --base <commit> [--signal validation_failure] [--task-context <path>]
在干净候选上合并当前 Git 计划中的 Node 测试，按完整文件路径去重。
输出中 gates 保留各门的文件和层级。pending、ci、realMachine 仍须分别验收。
失败后按项目流程重新规划，合批结果不能单独证明可合并。`);
      process.exit(0);
    }
    if (!values.base) throw new Error('expected --base <commit> [--signal validation_failure]');
    const context = values['task-context'];
    if (context === '') throw new Error('empty task context');
    runBatch(() => {
      const task = context && validateProjectTaskContext(JSON.parse(fs.readFileSync(safeRegularFile(root, context), 'utf8')));
      const plan = planGitVerification({projectRoot: root, base: values.base, signals: values.signal ?? [], task});
      if (task && plan.schemaVersion !== 4) throw new Error('platform task requires plan v4');
      return plan;
    }, executeTests, report);
  } catch (error) {
    report({nodeTests: 'failed', reason: error.code ?? error.message.split('\n')[0]});
    process.exitCode = 1;
  }
}
