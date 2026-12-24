import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import {decide, independent, refresh} from '../../scripts/contract_reuse.mjs';

const asset = 'app/research_web/ui/asset-chart.css';
const note = 'docs/archive/README.md';
const checks = 'tests/javascript/git_safety.test.mjs';
test('only disjoint, explicitly isolated domains can reuse', () => {
  assert.ok(independent([asset], [note, checks]));
  assert.ok(independent([checks], [asset]));
  for (const item of [asset, 'app/research_web/ui/asset-layout.css', 'app/research_web/ui/discovery.css',
    'app/research_web/ui/tokens.css', 'scripts/git_safety.mjs', 'app/research_web/permissions.py',
    'tests/conftest.py', 'requirements/web.lock', 'docs/manual/help.md', '.github/workflows/project-constraints.yml']) {
    assert.equal(independent([asset], [note, item]), false, item);
  }
  assert.equal(independent([asset], []), false);
  assert.equal(independent(['unknown'], [note]), false);
});

test('actual Git refresh and exact previous run, never a chained reuse', t => {
  const cwd = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-contract-'));
  t.after(() => fs.rmSync(cwd, {recursive: true, force: true}));
  const git = (...args) => execFileSync(process.platform === 'darwin' ? '/usr/bin/git' : 'git',
    ['-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', '-c', 'commit.gpgsign=false', ...args], {cwd, encoding:'utf8'});
  const tip = () => git('rev-parse','HEAD').trim();
  const write = (file, value) => {
    fs.mkdirSync(path.dirname(path.join(cwd, file)), {recursive:true});
    fs.writeFileSync(path.join(cwd, file), value);
  };
  git('init', '-q', '-b', 'master');
  write(asset, 'old'); write(note, 'old'); git('add','.'); git('commit','-qm','seed');
  const oldBase = tip();
  git('switch','-qc','feature'); write(asset,'new'); git('commit','-qam','work');
  const prior = tip();
  git('switch','-q','master'); write(note,'new'); git('commit','-qam','docs');
  const base = tip();
  git('switch','-q','feature'); git('merge','-q','--no-edit','master');
  const head = tip();
  const preview = git('commit-tree', 'HEAD^{tree}', '-p', base, '-p', head, '-m', 'preview').trim();
  assert.deepEqual(refresh({base, head, preview}, git), {prior, oldBase});
  const repo = {id: 11, full_name:'a/b'};
  const pr = {id: 44, number: 7, head:{repo, ref:'feature', sha:head}, base:{repo, ref:'master', sha:base}};
  const env = {GITHUB_EVENT_NAME:'pull_request', GITHUB_REPOSITORY:'a/b', GITHUB_SHA:preview, CI_MODE:'full', RUN_JS:'true', RUN_EDITORIAL:'true'};
  const ok = {head_sha:prior, status:'completed', conclusion:'success'};
  const run = {...ok, id:42, run_attempt:1, event:'pull_request',path:'.github/workflows/research-web-checks.yml',
    pull_requests:[pr]};
  const original = git('commit-tree', `${prior}^{tree}`, '-p', oldBase, '-p', prior, '-m', 'old preview').trim();
  const commit = sha => ({sha, tree:{sha:git('rev-parse',`${sha}^{tree}`).trim()},
    parents:git('show','-s','--format=%P',sha).trim().split(' ').map(sha => ({sha}))});
  const step = (name, enabled=true) => ({name, status:'completed', conclusion:enabled?'success':'skipped'});
  const jobs = ['scope','checks','contracts-primary','contracts-secondary','contracts-tertiary','contracts-quaternary']
    .map(name => ({...ok,run_id:42,run_attempt:1,name,steps:name==='scope' ?
      [step(`Validate contract run ID ${oldBase} ${prior} ${original}`)] : [
        step('Run Research Web Python contracts'), step('Run Research Web JavaScript contracts',name==='contracts-primary'),
        step('Verify pinned editorial engine without model or paid requests',name==='contracts-primary')]} ));
  const invoke = (override={}, list=jobs, context=env) => decide(context, {pull_request:pr}, git,
    url => url.startsWith('git/commits/') ? commit(url.slice(-40)) : url.includes('/jobs?') ? {total_count:list.length,jobs:list} : {total_count:1,workflow_runs:[{...run,...override}]});
  assert.equal(invoke(),42);
  for (const bad of [{event:'push'}, {head_sha:head}, {run_attempt:2}, {pull_requests:[{...pr,number:8}]}, {conclusion:'failure'}, {id:-1}]) {
    assert.equal(invoke(bad),undefined);
  }
  assert.equal(invoke({}, jobs.slice(0,2)),undefined);
  for (const steps of [[], [...jobs[0].steps,...jobs[0].steps],
    [step(`Validate contract run ID ${base} ${prior} ${original}`)],
    [step(`Validate contract run ID ${oldBase} ${prior} ${preview}`)]]) {
    assert.equal(invoke({}, [{...jobs[0], steps},...jobs.slice(1)]),undefined);
  }
  assert.equal(invoke({},jobs,{...env,RUN_JS:'false'}),undefined);
  assert.equal(invoke({},jobs.map(j => ({...j,run_attempt:2}))),undefined);
  assert.equal(invoke({},jobs.map(j => j.name==='contracts-primary'?{...j,steps:[]}:j)),undefined);
  assert.equal(invoke({}, jobs.map(j => j.name === 'contracts-primary' ? {...j,conclusion:'skipped'} : j)),undefined);
  assert.equal(invoke({},jobs,{...env,GITHUB_EVENT_NAME:'push'}),undefined);
  assert.equal(invoke({},jobs,{...env,GITHUB_SHA:prior}),undefined);
  write(asset,'extra change'); git('commit','-qam','altered','--amend');
  const changed = tip();
  const altered = git('commit-tree','HEAD^{tree}','-p',base,'-p',changed,'-m','preview').trim();
  assert.equal(refresh({base,head:changed,preview:altered},git),undefined);
});
