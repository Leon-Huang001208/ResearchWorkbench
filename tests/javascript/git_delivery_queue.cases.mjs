import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import {deliveryQueueStatus, withDeliveryQueue, withDetachedProgress} from '../../scripts/git_delivery_queue.mjs';

function fixture(t) {
  const stateDirectory = fs.mkdtempSync(path.join(os.tmpdir(), 'delivery-queue-'));
  t.after(() => fs.rmSync(stateDirectory, {recursive:true, force:true}));
  const lock = path.join(stateDirectory, 'repository.lock');
  const status = () => deliveryQueueStatus(stateDirectory);
  const run = (taskId, waitMs, work, action = 'prepare') => withDeliveryQueue({stateDirectory, taskId, action, waitMs}, async ({phase}) => {
    try { fs.writeFileSync(lock, JSON.stringify({pid:process.pid, nonce:randomUUID()}), {flag:'wx', mode:0o600}); }
    catch (error) { if (error.code === 'EEXIST') error.code = 'REPOSITORY_LOCKED'; throw error; }
    try { phase('acquired'); return await work(phase); }
    finally { fs.unlinkSync(lock); }
  });
  return {stateDirectory, lock, status, run};
}

test('delivery progress is scoped to the actual lock and waiting operations keep their order', async t => {
  const {run, status, stateDirectory} = fixture(t);
  const order = [];
  let first, second;
  await run('holder', 0, phase => {
    phase('fsck');
    first = run('first', 5000, () => order.push('first'));
    second = run('second', 5000, () => order.push('second'));
    const {holder, waiting} = status();
    assert.equal(holder.pid, process.pid);
    assert.equal(holder.taskId, 'holder');
    assert.equal(holder.action, 'prepare');
    assert.equal(holder.phase, 'fsck');
    assert.ok(holder.elapsedMs >= 0);
    assert.deepEqual(waiting.map(row => row.taskId), ['first','second']);
    assert.ok(waiting.every(row => row.elapsedMs >= 0));
    assert.ok(!JSON.stringify(status()).includes('nonce'));
  });
  await Promise.all([first, second]);
  assert.deepEqual(order, ['first','second']);
  assert.deepEqual(status(), {holder:null, waiting:[]});
  assert.deepEqual(fs.readdirSync(stateDirectory), []);
});

test('delivery progress tracks single through waiting, ownership and release', async t => {
  const {run, status, stateDirectory} = fixture(t);
  let single, waiting;
  await run('holder', 0, () => {
    single = run('member', 5000, phase => {
      phase('single');
      const {holder} = status();
      assert.equal(holder.taskId, 'member');
      assert.equal(holder.action, 'single');
      assert.equal(holder.phase, 'single');
    }, 'single');
    waiting = status().waiting;
  });
  await single;
  assert.deepEqual(waiting.map(({taskId, action}) => [taskId, action]), [['member', 'single']]);
  await assert.rejects(run('member', 0, assert.fail, 'unknown'), {code:'DELIVERY_ARGUMENT_INVALID'});
  assert.deepEqual(status(), {holder:null, waiting:[]});
  assert.deepEqual(fs.readdirSync(stateDirectory), []);
});

test('legacy lock and timeout keep the lock bytes intact and clear only own tickets', async t => {
  const {lock, run, status} = fixture(t);
  const raw = JSON.stringify({pid:process.pid, nonce:randomUUID()});
  fs.writeFileSync(lock, raw, {mode:0o600});
  assert.equal(status().holder.taskId, null);
  await assert.rejects(run('instant', 0, assert.fail), {code:'REPOSITORY_LOCKED'});
  await assert.rejects(run('limited', 50, assert.fail), {code:'REPOSITORY_LOCK_TIMEOUT'});
  assert.deepEqual(status().waiting, []);
  assert.equal(fs.readFileSync(lock,'utf8'), raw);
});

test('contention error thrown inside a critical section never replays the action', async t => {
  const {run, status} = fixture(t);
  let calls = 0;
  await assert.rejects(run('once', 2000, () => {
    calls++;
    throw Object.assign(new Error('nested'), {code:'REPOSITORY_LOCKED'});
  }), {code:'REPOSITORY_LOCKED'});
  assert.equal(calls, 1);
  assert.deepEqual(status(), {holder:null, waiting:[]});
});

test('a crashed waiter does not strand the queue or authorize removing its evidence', async t => {
  const {lock, run, status, stateDirectory} = fixture(t);
  fs.writeFileSync(lock, 'old lock', {mode:0o600});
  const module = new URL('../../scripts/git_delivery_queue.mjs',import.meta.url).href;
  const child = spawnSync(process.execPath, ['--input-type=module', '-e', `
    import {withDeliveryQueue, deliveryQueueStatus} from ${JSON.stringify(module)};
    const stateDirectory = process.argv[1];
    withDeliveryQueue({stateDirectory, action:'status', taskId:'interrupted', waitMs:60000}, () => process.exit(3));
    process.exit(deliveryQueueStatus(stateDirectory).waiting.length === 1 ? 0 : 4);
  `,stateDirectory]);
  assert.equal(child.status, 0, child.stderr.toString());
  assert.deepEqual(status().waiting, []);
  assert.equal(status().holder.pid, null);
  fs.unlinkSync(lock);
  assert.equal(await run('next',500, () => 42), 42);
  assert.equal(fs.readdirSync(stateDirectory).length, 1);
});

test('out-of-lock verification can coexist with another operation under the actual lock', async t => {
  const {stateDirectory, run, status} = fixture(t);
  await withDetachedProgress({stateDirectory, taskId:'candidate', action:'prepare'}, async ({phase}) => {
    phase('verify');
    assert.equal(status().holder, null);
    await run('observer', 0, () => {
      const now = status();
      assert.equal(now.holder.taskId, 'observer');
      assert.equal(now.detached[0].taskId, 'candidate');
      assert.equal(now.detached[0].phase, 'verify');
      assert.deepEqual(now.waiting, []);
    });
  });
  assert.deepEqual(status(), {holder:null, waiting:[]});
});

test('read-only status accepts absent state, rejects symlinks and never exposes foreign lock fields', async t => {
  const {stateDirectory, status, run, lock} = fixture(t);
  const missing = path.join(stateDirectory,'missing');
  assert.deepEqual(deliveryQueueStatus(missing), {holder:null, waiting:[]});
  assert.ok(!fs.existsSync(missing));
  fs.symlinkSync(stateDirectory, missing);
  assert.throws(() => deliveryQueueStatus(missing), {code:'PRIVATE_DIRECTORY_INVALID'});
  fs.symlinkSync(missing, lock);
  await assert.rejects(run('no-link', 0, assert.fail), {code:'REPOSITORY_LOCKED'});
  assert.equal(status().holder.pid,null);
  assert.ok(fs.lstatSync(lock).isSymbolicLink());
  fs.unlinkSync(lock);
  await run('holder', 0, () => {
    fs.writeFileSync(lock, JSON.stringify({pid:process.pid,nonce:'foreign',secret:'foreign'}));
    assert.equal(status().holder.taskId, null);
    assert.ok(!JSON.stringify(status()).includes('foreign'));
  });
});
