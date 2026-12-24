// Reuse only the Web contracts. Branch protection, project checks and platform jobs still run.
import {execFileSync} from 'node:child_process';
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';

const workflow = '.github/workflows/research-web-checks.yml';
const oid = /^[0-9a-f]{40}$/;
const domains = new Map();
for (const [domain, names] of Object.entries({
  assets: ['asset-chart', 'asset-layout', 'asset-research', 'asset-workspace'],
  news: ['aihot', 'hot-reader', 'intel'],
  reports: ['report-workspace'],
  discovery: ['discovery'],
  chat: ['conversation-menus', 'conversation-navigation'],
  market: ['market-calendar', 'market-dashboard', 'market'],
})) {
  for (const name of names) domains.set(`app/research_web/ui/${name}.css`, domain);
}
// These standalone suites execute again in Project Constraints on the new merge tree.
for (const name of ['git_safety', 'git_safety_amend_prepared', 'git_backup_lock_recovery',
  'git_worktree_identity_recovery', 'iteration_closeout', 'resource_lifecycle']) {
  domains.set(`tests/javascript/${name}.test.mjs`, 'constraints');
}
for (const name of ['chart', 'format', 'range', 'tabs', 'valuation']) {
  domains.set(`tests/javascript/research_web_asset_${name}.test.mjs`, 'assets');
}
domains.set('app/research_web/ui/asset-format.mjs', 'assets');
// In particular, no global CSS, service code, shared fixtures or configuration.
function domainOf(name) {
  if (/^docs\/(?:archive|plans|research)\/[\w.-]+\.md$/.test(name)) return 'notes';
  return domains.get(name);
}

export function independent(change, upstream) {
  const left = new Set(change.map(domainOf));
  const isolated = x => ['notes', 'constraints'].includes(x);
  return change.length > 0 && upstream.length > 0 && !left.has(undefined) &&
    upstream.every(name => domainOf(name) && !left.has(domainOf(name))) &&
    // Different style sheets can target the same DOM. Require a non-runtime side.
    ([...left].every(isolated) || upstream.every(name => isolated(domainOf(name))));
}

export function refresh({base, head, preview}, git) {
  if (![base, head, preview].every(x => oid.test(x))) return;
  const parents = sha => git('show', '-s', '--format=%P', sha).trim().split(' ');
  const pair = parents(head);
  if (pair.length !== 2 || pair[1] !== base || parents(preview).join(' ') !== `${base} ${head}` ||
      git('rev-parse', `${preview}^{tree}`) !== git('rev-parse', `${head}^{tree}`)) return;
  const prior = pair[0];
  const oldBase = git('merge-base', '--all', base, prior).trim();
  if (!oid.test(oldBase) || oldBase === base || oldBase === prior) return;
  const diff = (from, to) => git('diff', '--raw', '--no-abbrev', '--no-renames', '-z', from, to, '--');
  const paths = raw => {
    const fields = raw.split('\0');
    if (fields.pop() !== '' || fields.length % 2) return [];
    const names = [];
    for (let i = 0; i < fields.length; i += 2) {
      if (!/^:100644 100644 [a-f0-9]{40} [a-f0-9]{40} M$/.test(fields[i])) return [];
      names.push(fields[i + 1]);
    }
    return names;
  };
  const patch = diff(oldBase, prior);
  if (patch !== diff(base, head) || !independent(paths(patch), paths(diff(oldBase, base)))) return;
  return {prior, oldBase};
}

export function evidence({prior, oldBase}, pr, env, api) {
  const {CI_MODE: mode, RUN_JS: js, RUN_EDITORIAL: editorial} = env;
  if (![js, editorial].every(value => ['true', 'false'].includes(value))) return;
  if (!['js_only', 'scoped', 'full'].includes(mode)) return;
  const runs = api(`actions/workflows/research-web-checks.yml/runs?event=pull_request&head_sha=${prior}&per_page=100`);
  if (runs.total_count !== runs.workflow_runs.length) return;
  const matched = runs.workflow_runs.filter(r => r.pull_requests?.some(p => p.id === pr.id));
  if (matched.length !== 1) return;
  const [r] = matched;
  const [link] = r.pull_requests;
  if (r.pull_requests.length !== 1 || link.number !== pr.number || link.base.sha !== pr.base.sha ||
      link.head.sha !== pr.head.sha || link.base.ref !== 'master' || link.head.ref !== pr.head.ref ||
      link.head.repo.id !== pr.base.repo.id || link.base.repo.id !== pr.base.repo.id ||
      r.event !== 'pull_request' || r.path !== workflow || r.head_sha !== prior ||
      r.status !== 'completed' || r.conclusion !== 'success' || r.run_attempt !== 1 ||
      !Number.isSafeInteger(r.id) || r.id <= 0) return;
  const jobs = api(`actions/runs/${r.id}/jobs?per_page=100`);
  const required = new Set(['scope', 'checks', 'contracts-primary']);
  if (mode === 'full') for (const lane of ['secondary', 'tertiary', 'quaternary']) required.add(`contracts-${lane}`);
  if (jobs.total_count !== required.size || jobs.jobs.length !== required.size) return;
  for (const job of jobs.jobs) {
    if (job.run_id !== r.id || job.run_attempt !== 1 || job.head_sha !== prior || job.status !== 'completed' ||
        job.conclusion !== 'success' || !required.delete(job.name)) return;
    if (!job.name.startsWith('contracts-')) continue;
    const primary = job.name === 'contracts-primary';
    for (const [name, enabled] of [
      ['Run Research Web Python contracts', mode !== 'js_only'],
      ['Run Research Web JavaScript contracts', primary && js === 'true'],
      ['Verify pinned editorial engine without model or paid requests', primary && editorial === 'true'],
    ]) {
      const matches = job.steps.filter(step => step.name === name);
      if (matches.length !== 1 || matches[0].status !== 'completed' ||
          matches[0].conclusion !== (enabled ? 'success' : 'skipped')) return;
    }
  }
  // GitHub updates pull_requests[] when the branch moves. The old job step retains
  // the event's base, head and checked-out merge commit, independent of that link.
  const prefix = 'Validate contract run ID ';
  const markers = jobs.jobs.find(job => job.name === 'scope').steps.filter(step => step.name.startsWith(prefix));
  if (markers.length !== 1 || markers[0].status !== 'completed' || markers[0].conclusion !== 'success') return;
  const preview = markers[0].name.slice(-40);
  if (!oid.test(preview) || markers[0].name !== `${prefix}${oldBase} ${prior} ${preview}`) return;
  const merge = api(`git/commits/${preview}`);
  const original = api(`git/commits/${prior}`);
  if (merge.sha !== preview || original.sha !== prior || !oid.test(original.tree.sha) ||
      merge.tree.sha !== original.tree.sha || merge.parents.map(p => p.sha).join(' ') !== `${oldBase} ${prior}`) return;
  return r.id;
}

export function decide(env, event, git, api) {
  const pr = event.pull_request;
  if (env.GITHUB_EVENT_NAME !== 'pull_request' || !pr || pr.base.ref !== 'master' ||
      pr.base.repo.full_name !== env.GITHUB_REPOSITORY || pr.head.repo.id !== pr.base.repo.id ||
      !Number.isSafeInteger(pr.id) || !Number.isSafeInteger(pr.number)) return;
  const candidate = refresh({base: pr.base.sha, head: pr.head.sha, preview: env.GITHUB_SHA}, git);
  return candidate && evidence(candidate, pr, env, api);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const env = process.env;
  let run;
  try {
    const read = (command, args) => execFileSync(command, args, {
      encoding: 'utf8', timeout: 15000, stdio: ['ignore', 'pipe', 'pipe'],
    });
    run = decide(env, JSON.parse(fs.readFileSync(env.GITHUB_EVENT_PATH, 'utf8')),
      (...args) => read('git', args),
      endpoint => JSON.parse(read('gh', ['api', `repos/${env.GITHUB_REPOSITORY}/${endpoint}`])));
  } catch {
    console.warn('Contract evidence unavailable. Running the selected contracts.');
  }
  console.log(run ? `Reusing Web contract run ${run}` : 'No reusable Web contract run');
  fs.appendFileSync(env.GITHUB_OUTPUT, `run_id=${run ?? ''}\n`);
}
