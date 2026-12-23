// Early feedback only. Never execute command strings from the verification policy.
import {execFileSync, spawnSync} from 'node:child_process';
import fs from 'node:fs';
import {createHash} from 'node:crypto';
import {homedir} from 'node:os';
import path from 'node:path';
import {parseArgs} from 'node:util';
import {fileURLToPath} from 'node:url';
import {planGitVerification} from '../.agents/runtime/leon-engineering/lib/verification/index.mjs';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const js = 'tests/javascript/';
const webTest = /^tests\/javascript\/research_web[\w.-]*\.test\.mjs$/;

export function selectContracts(changedFiles, available, forceShell = false) {
  const changed = new Set(changedFiles);
  const shell = forceShell || changedFiles.some(file =>
    /^(app\/research_web\/(ui_frontend\/|ui\/|shell_assets\.py$)|scripts\/dev_preview\.py$)/.test(file) ||
    webTest.test(file) && (!available.has(file) || available.get(file)));
  const files = [];
  for (const [file, usesBundle] of available) {
    if (changed.has(file) || shell && usesBundle) files.push(file);
  }
  if (shell && !files.some(file => available.get(file))) throw new Error('shell contracts missing');
  return {shell, files: files.sort()};
}

function contracts() {
  const result = new Map();
  for (const entry of fs.readdirSync(path.join(root, js), {withFileTypes: true})) {
    const file = js + entry.name;
    if (!webTest.test(file)) continue;
    if (!entry.isFile()) throw new Error(`invalid test path ${file}`);
    result.set(file, /shell-dist|RWB_REQUIRE_SHELL_DIST/.test(fs.readFileSync(path.join(root, file), 'utf8')));
  }
  return result;
}

// A matching installed wheel cannot supply files read directly by the Node tests.
const verify = `
from pathlib import Path
from hashlib import sha256
from app.research_web.shell_assets import SHELL_ASSET_PATH, shell_assets_root, shell_source_digest
root = Path('app/research_web')
shell_source_digest(root / 'ui_frontend')
assets = root / SHELL_ASSET_PATH
print(sha256((assets / 'build.json').read_bytes()).hexdigest() if shell_assets_root(root) == assets else '')
`;

// build-ui normally runs npm ci on a cold mirror. Preflight needs a prepared cache.
function requireBuildTools() {
  const cache = path.join(homedir(), '.research-workbench-dev/frontend-cache');
  const lock = fs.readFileSync(path.join(root, 'app/research_web/ui_frontend/package-lock.json'));
  const stamp = path.join(cache, 'package-lock.sha256');
  if (!fs.existsSync(stamp) || fs.readFileSync(stamp, 'utf8').trim() !== createHash('sha256').update(lock).digest('hex') ||
      !['typescript/bin/tsc', 'vite/bin/vite.js'].every(file =>
        fs.statSync(path.join(cache, 'ui_frontend/node_modules', file), {throwIfNoEntry: false})?.isFile())) {
    throw new Error('matching dev build cache required');
  }
}

function run(command, args, env) {
  const result = spawnSync(command, args, {cwd: root, env, stdio: 'inherit'});
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`${args[0]} failed (${result.signal ?? result.status})`);
}

export function priorityNodes(failed = [], affected = []) {
  const nodes = [...new Set([...failed, ...affected])];
  if (nodes.length > 20 || nodes.some(node => !/^tests\/(?:[\w-]+\/)*test_[\w-]+\.py::[^\r\n]+$/.test(node))) {
    throw new Error('expected up to 20 explicit pytest node IDs');
  }
  return nodes;
}

export function preflight({plan, available, forceShell, fingerprint, build, test, report, nodes = [], pytest}) {
  const before = plan();
  const {shell, files} = selectContracts(before.changedFiles, available, forceShell);
  report({binding: before.binding, level: before.requiredLevel, shell, files,
    pending: before.receiptTemplate});
  if (nodes.length) pytest(nodes, before.binding.headCommit);
  let manifest;
  if (shell) {
    manifest = fingerprint();
    if (!manifest) {
      build();
      manifest = fingerprint();
      if (!manifest) throw new Error('missing or stale shell after build');
      report({build: 'built', manifest});
    } else report({build: 'reused', manifest});
  }
  if (files.length) test(files, shell);
  if (shell && fingerprint() !== manifest) throw new Error('shell changed during tests');
  if (JSON.stringify(before.binding) !== JSON.stringify(plan().binding)) {
    throw new Error('candidate changed during preflight');
  }
  report({preflight: files.length || nodes.length ? 'passed' : 'not applicable'});
}

if (process.argv[1] && fs.realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const start = performance.now();
  const report = event => {
    const line = JSON.stringify({at: new Date().toISOString(), pid: process.pid,
      elapsedMs: Math.round(performance.now() - start), ...event});
    console.error(line);
    fs.mkdirSync(path.join(root, 'logs'), {recursive: true});
    fs.appendFileSync(path.join(root, 'logs/delivery-preflight.jsonl'), line + '\n');
  };
  try {
    const {values} = parseArgs({options: {
      base: {type: 'string'}, shell: {type: 'boolean'}, 'task-id': {type: 'string'},
      failed: {type: 'string', multiple: true}, affected: {type: 'string', multiple: true},
    }});
    if (!values.base) throw new Error('expected --base <commit> [--shell]');
    const python = process.env.RWB_TEST_PYTHON;
    const nodes = priorityNodes(values.failed, values.affected);
    const task = values['task-id'];
    if (nodes.length && (!python || !/^[a-z0-9][a-z0-9-]{0,79}$/.test(task ?? ''))) {
      throw new Error('pytest requires --task-id and RWB_TEST_PYTHON');
    }
    preflight({
      nodes,
      pytest: (ids, head) => {
        const batch = `early-${Date.now()}-${process.pid}`;
        const receipt = `logs/${task}/${batch}-lease.json`;
        report({batch, receipt, count: ids.length});
        run(python, ['scripts/test_artifact_retention.py', 'run', '--mode', 'wip',
          '--parent', '/private/var/tmp', '--receipt', receipt, '--task-id', task,
          '--candidate', head, '--batch-id', batch, '--python', python,
          ...ids.flatMap(id => ['--node-id', id])], process.env);
      },
      plan: () => planGitVerification({projectRoot: root, base: values.base}),
      available: contracts(), forceShell: values.shell, report,
      fingerprint: () => {
        if (!python) throw new Error('set RWB_TEST_PYTHON to the checked test environment');
        return execFileSync(python, ['-c', verify], {cwd: root, encoding: 'utf8'}).trim();
      },
      build: () => {
        requireBuildTools();
        run(python, ['scripts/dev_preview.py', 'build-ui', '--json'], process.env);
      },
      test: (files, shell) => run(process.execPath, ['--test', ...files],
        shell ? {...process.env, RWB_REQUIRE_SHELL_DIST: '1'} : process.env),
    });
  } catch (error) {
    report({preflight: 'failed', reason: error.code ?? error.message.split('\n')[0]});
    process.exitCode = 1;
  }
}
