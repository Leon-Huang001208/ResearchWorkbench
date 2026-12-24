import { randomUUID } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { performance } from 'node:perf_hooks';

// These tickets only schedule attempts. The original exclusive repository lock
// remains authoritative, including when another caller does not use tickets.
const prefix = 'delivery-ticket-';
const token = /^[a-z0-9][a-z0-9-]{0,79}$/;
const phases = new Set(['acquired','fsck','start','prepare','backup','verify','adopt','publish','status','cleanup','ready','collect','queue','single','record']);
const fail = code => { throw Object.assign(new Error(code), {code}); };

function readRecord(file) {
  const before = fs.lstatSync(file, {throwIfNoEntry:false});
  if (!before?.isFile() || before.nlink !== 1 || before.size > 1024) return null;
  let fd;
  try {
    fd = fs.openSync(file, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK);
    const current = fs.fstatSync(fd);
    if (before.ino !== current.ino || before.dev !== current.dev || !current.isFile() || current.nlink !== 1) return null;
    const buffer = Buffer.alloc(1024);
    const bytes = fs.readSync(fd, buffer);
    return JSON.parse(buffer.toString('utf8', 0, bytes));
  } catch (error) {
    // A lock can be observed just before initialization or just after release.
    if (error.code === 'ENOENT' || error instanceof SyntaxError) return null;
    throw error;
  } finally { if (fd !== undefined) fs.closeSync(fd); }
}

function live(pid) {
  if (!Number.isInteger(pid) || pid < 1 || pid > 2147483647) return false;
  try { process.kill(pid, 0); return true; }
  catch (error) { return error.code === 'EPERM'; }
}

function snapshot(dir) {
  const status = {holder:null, waiting:[]};
  const root = fs.lstatSync(dir, {throwIfNoEntry:false});
  if (!root) return {status};
  if (!root.isDirectory()) fail('PRIVATE_DIRECTORY_INVALID');
  const lock = path.join(dir, 'repository.lock');
  const stat = fs.lstatSync(lock, {throwIfNoEntry:false});
  const owner = stat && readRecord(lock);
  const now = Date.now();
  if (stat) status.holder = {pid:Number.isSafeInteger(owner?.pid) ? owner.pid : null, taskId:null,
    action:null, phase:null, elapsedMs:Math.max(0, Math.floor(now - stat.mtimeMs))};
  let first;
  for (const name of fs.readdirSync(dir).filter(n => n.startsWith(prefix)).sort()) {
    const row = readRecord(path.join(dir, name));
    if (!row || typeof row.taskId !== 'string' || !token.test(row.taskId) || !phases.has(row.action) ||
        !Number.isSafeInteger(row.start) || !live(row.pid)) continue;
    const {pid,taskId,action,phase} = row;
    const elapsedMs = Math.max(0, now - row.start);
    if (phase === 'waiting') {
      if (!Number.isSafeInteger(row.until) || row.until - row.start > 2147483647 ||
          now < row.start || now >= row.until) continue;
      first ??= name;
      status.waiting.push({pid,taskId,action,elapsedMs});
    } else if (phases.has(phase)) {
      if (row.detached === true) (status.detached ??= []).push({pid,taskId,action,phase,elapsedMs});
      else if (pid === owner?.pid && typeof owner.nonce === 'string' && owner.nonce === row.nonce)
        status.holder = {pid,taskId,action,phase,elapsedMs};
    }
  }
  return {status, first};
}

export function deliveryQueueStatus(stateDirectory) { return snapshot(stateDirectory).status; }

function waitForChange(dir, remaining) {
  return new Promise((resolve, reject) => {
    // Recheck occasionally for crashed processes and coalesced filesystem events.
    const timer = setTimeout(done, Math.min(1000, Math.ceil(remaining)));
    let watcher;
    function done(error) {
      clearTimeout(timer);
      watcher?.close();
      if (error) reject(error); else resolve();
    }
    try {
      watcher = fs.watch(dir, (event,name) => {
        if (!name || name === 'repository.lock' || name.startsWith(prefix)) done();
      });
      watcher.once('error', done);
    } catch (error) { done(error); }
  });
}

async function schedule({stateDirectory:dir, taskId, action, waitMs=0}, run, detached) {
  if (typeof taskId !== 'string' || !token.test(taskId) || !phases.has(action) || !Number.isSafeInteger(waitMs) || waitMs < 0 || waitMs > 2147483647)
    fail('DELIVERY_ARGUMENT_INVALID');
  if (!fs.lstatSync(dir).isDirectory()) fail('PRIVATE_DIRECTORY_INVALID');
  const deadline = performance.now() + waitMs;
  const name = prefix + String(process.hrtime.bigint()).padStart(24,'0') + '-' + randomUUID();
  const file = path.join(dir, name);
  const fd = fs.openSync(file, 'wx', 0o600);
  const own = fs.fstatSync(fd);
  const row = {pid:process.pid, taskId, action, detached, start:Date.now()};
  row.until = row.start + waitMs;
  let entered = false;
  function write(phase) {
    const msg = JSON.stringify({...row, phase}).padEnd(512);
    if (fs.writeSync(fd, msg, 0) !== 512) fail('DELIVERY_PROGRESS_WRITE_FAILED');
  }
  function phase(value) {
    if (!phases.has(value)) fail('DELIVERY_ARGUMENT_INVALID');
    if (!entered && !detached) {
      entered = true;
      row.start = Date.now();
      row.nonce = readRecord(path.join(dir, 'repository.lock'))?.nonce;
    }
    write(value);
  }
  try {
    if (detached) { phase('backup'); return await run({phase}); }
    write('waiting');
    for (;;) {
      const {status,first} = snapshot(dir);
      if (waitMs && performance.now() >= deadline) fail('REPOSITORY_LOCK_TIMEOUT');
      if (!status.holder && (!first || first === name)) {
        try { return await run({phase}); }
        catch (error) {
          if (entered || !waitMs || error.code !== 'REPOSITORY_LOCKED') throw error;
        }
      }
      if (!waitMs) fail('REPOSITORY_LOCKED');
      await waitForChange(dir, deadline - performance.now());
    }
  } finally {
    try {
      const current = fs.lstatSync(file, {throwIfNoEntry:false});
      if (current?.ino === own.ino && current.dev === own.dev && current.nlink === 1) fs.unlinkSync(file);
    } finally { fs.closeSync(fd); }
  }
}

export function withDeliveryQueue(input, run) { return schedule(input, run, false); }
export function withDetachedProgress(input, run) { return schedule(input, run, true); }
