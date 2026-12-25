import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

const project = new URL('../../', import.meta.url);
const workflow = fs.readFileSync(new URL('.github/workflows/research-web-bootstrap.yml', project), 'utf8');
const policyBlock = workflow.split('      - name: Determine bootstrap cache policy\n')[1]
  ?.split('\n      - name: Setup Python 3.12')[0];
const pythonScript = policyBlock
  ?.split("          python3 - <<'PY'\n")[1]
  ?.split('\n          PY')[0]
  ?.replace(/^          /gm, '');

function runCachePolicy({ eventName, base = '', head = '', dispatchCache = 'false', changedFiles = [], diffFail = false }) {
  assert.ok(pythonScript, 'Bootstrap cache-policy python step missing');
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-bootstrap-policy-'));
  const outFile = path.join(tmpDir, 'github-output');
  fs.writeFileSync(outFile, '', 'utf8');
  const harness = `
import json, os, subprocess
from types import SimpleNamespace
changed = json.loads(os.environ['TEST_CHANGED'])
diff_fail = os.environ['TEST_DIFF_FAIL'] == '1'
def fake_run(argv, **kwargs):
    if 'fetch' in argv:
        return SimpleNamespace(returncode=1 if diff_fail else 0, stdout=b'', stderr=b'')
    if 'diff' in argv:
        if diff_fail:
            return SimpleNamespace(returncode=1, stdout=b'', stderr=b'')
        payload = b'\\0'.join(item.encode() for item in changed) + b'\\0' if changed else b''
        return SimpleNamespace(returncode=0, stdout=payload, stderr=b'')
    raise AssertionError(f'Unexpected subprocess call: {argv}')
subprocess.run = fake_run
exec(${JSON.stringify(pythonScript)})
`;
  try {
    const result = spawnSync(process.env.RWB_TEST_PYTHON || 'python3', ['-B', '-c', harness], {
      cwd: project,
      encoding: 'utf8',
      env: {
        ...process.env,
        GITHUB_EVENT_NAME: eventName,
        BASE_SHA: base,
        HEAD_SHA: head,
        DISPATCH_CACHE: dispatchCache,
        GITHUB_OUTPUT: outFile,
        TEST_CHANGED: JSON.stringify(changedFiles),
        TEST_DIFF_FAIL: diffFail ? '1' : '0',
      },
    });
    assert.equal(result.status, 0, result.stderr);
    const entries = Object.fromEntries(
      fs.readFileSync(outFile, 'utf8')
        .trim()
        .split('\n')
        .filter(Boolean)
        .map(line => line.split('=', 2)),
    );
    return entries;
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

test('Bootstrap workflow preserves manual use_cache toggle, branch-scoped concurrency, and master push coverage', () => {
  assert.match(workflow, /  workflow_dispatch:\n    inputs:\n      use_cache:\n/);
  assert.match(workflow, /cancel-in-progress: \$\{\{ github\.ref != 'refs\/heads\/master' \}\}/);
  const [automatic] = workflow.split('  workflow_dispatch:');
  const [pullRequest, push] = automatic.split('\n  push:');
  assert.match(pullRequest, /pull_request:[\s\S]*"setup-web\.sh"/);
  assert.match(pullRequest, /"tests\/research_web\/test_resident\.py"/);
  assert.match(push, /branches:\n      - master\s*$/);
});

test('Bootstrap cache policy honors workflow_dispatch use_cache and keeps master push uncached', () => {
  const manualUncached = runCachePolicy({ eventName: 'workflow_dispatch', dispatchCache: 'false' });
  assert.equal(manualUncached.use_cache, 'false');

  const manualCached = runCachePolicy({ eventName: 'workflow_dispatch', dispatchCache: 'true' });
  assert.equal(manualCached.use_cache, 'true');

  const masterPush = runCachePolicy({ eventName: 'push' });
  assert.equal(masterPush.use_cache, 'false');
});

test('Bootstrap cache policy disables cache for core install/lockfile PR diffs and enables cache otherwise', () => {
  const base = 'a'.repeat(40);
  const head = 'b'.repeat(40);

  for (const uncachedFile of ['setup-web.sh', 'scripts/setup_web.py', 'requirements/web.lock', 'runtimes/research_web.json', 'vendor/cjpy/cjpy-0.5.2.whl']) {
    const res = runCachePolicy({ eventName: 'pull_request', base, head, changedFiles: [uncachedFile] });
    assert.equal(res.use_cache, 'false', uncachedFile);
  }

  const cachedPr = runCachePolicy({
    eventName: 'pull_request',
    base,
    head,
    changedFiles: ['app/research_web/service_manager.py', 'tests/research_web/test_resident.py'],
  });
  assert.equal(cachedPr.use_cache, 'true');

  const diffFailed = runCachePolicy({ eventName: 'pull_request', base, head, diffFail: true });
  assert.equal(diffFailed.use_cache, 'false');
});
