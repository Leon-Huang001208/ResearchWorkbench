import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {CENTER_DOCUMENT_NAMES} from '../../scripts/build_documentation_center.mjs';
import test from 'node:test';

const readWorkflow = (name) => fs.readFileSync(
  new URL(`../../.github/workflows/${name}`, import.meta.url),
  'utf8',
);

const fullContractLanes = ['primary', 'secondary', 'tertiary', 'quaternary'];
const fullContractMatrix = JSON.stringify(fullContractLanes);
const shardSelectorPath = 'scripts/select_ci_pytest_shard.py';
const shardSelectorSource = fs.readFileSync(new URL(`../../${shardSelectorPath}`, import.meta.url), 'utf8');

const workflows = {
  bootstrap: readWorkflow('research-web-bootstrap.yml'),
  checks: readWorkflow('research-web-checks.yml'),
  constraints: readWorkflow('project-constraints.yml'),
  tabbit: readWorkflow('research-web-tabbit.yml'),
  windows: readWorkflow('research-web-windows-verify.yml'),
};
const verificationPolicy = JSON.parse(fs.readFileSync(
  new URL('../../.agents/verification-policy.json', import.meta.url),
  'utf8',
));

function workflowTriggers(source) {
  const lines = source.split(/\r?\n/);
  const start = lines.findIndex((line) => line === 'on:');
  assert.notEqual(start, -1, 'workflow must declare an on block');
  const triggers = [];
  for (const line of lines.slice(start + 1)) {
    if (/^\S/.test(line)) break;
    const match = line.match(/^  ([a-z_]+):\s*$/);
    if (match) triggers.push(match[1]);
  }
  return triggers;
}

function workflowJobs(source) {
  const lines = source.split(/\r?\n/);
  const start = lines.findIndex((line) => line === 'jobs:');
  assert.notEqual(start, -1, 'workflow must declare jobs');
  const jobs = [];
  for (let index = start + 1; index < lines.length;) {
    if (/^\S/.test(lines[index])) break;
    const line = lines[index];
    if (!/^  \S/.test(line)) {
      index += 1;
      continue;
    }
    const value = line.slice(2);
    if (value.startsWith('#') || value.startsWith('- ')) {
      index += 1;
      continue;
    }
    const quoted = value.match(/^(?:"((?:[^"\\]|\\.)*)"|'((?:[^']|'')*)')\s*:/);
    const separator = value.indexOf(':');
    if (!quoted && separator <= 0) {
      index += 1;
      continue;
    }
    const id = quoted
      ? (quoted[1] ?? quoted[2].replaceAll("''", "'"))
      : value.slice(0, separator).trim();
    let runsOn = null;
    index += 1;
    while (index < lines.length && !/^\S/.test(lines[index]) && !/^  \S/.test(lines[index])) {
      const runner = lines[index].match(/^    runs-on: (.+)$/);
      if (runner) runsOn = runner[1];
      index += 1;
    }
    jobs.push({id, runsOn});
  }
  return jobs;
}

function triggerPaths(source, event) {
  const lines = source.split(/\r?\n/);
  const onIndex = lines.findIndex((line) => line === 'on:');
  const eventIndex = lines.findIndex(
    (line, index) => index > onIndex && line === `  ${event}:`,
  );
  if (eventIndex === -1) return null;
  const paths = [];
  let readingPaths = false;
  for (const line of lines.slice(eventIndex + 1)) {
    if (/^\S/.test(line) || /^  [a-z_]+:\s*$/.test(line)) break;
    if (line === '    paths:') {
      readingPaths = true;
      continue;
    }
    if (readingPaths) {
      const match = line.match(/^      - "([^"]+)"$/);
      if (match) paths.push(match[1]);
      else if (/^    \S/.test(line)) break;
    }
  }
  return paths.length ? paths : null;
}

function matchesPath(pattern, file) {
  const escaped = pattern
    .replace(/[.+?^${}()|[\]\\]/g, '\\$&')
    .replaceAll('**', '::DOUBLE_STAR::')
    .replaceAll('*', '[^/]*')
    .replaceAll('::DOUBLE_STAR::', '.*');
  return new RegExp(`^${escaped}$`).test(file);
}

function triggersForPath(source, event, file) {
  if (!workflowTriggers(source).includes(event)) return false;
  const paths = triggerPaths(source, event);
  return paths === null || paths.some((pattern) => matchesPath(pattern, file));
}

function representativeRulePaths(rule) {
  return [
    ...rule.match.files,
    ...rule.match.prefixes.map(prefix => `${prefix}__routing_probe__.txt`),
    ...rule.match.segments.map(segment => `__routing_probe__/${segment}/file.txt`),
    ...rule.match.suffixes.map(suffix => `__routing_probe__/file${suffix}`),
  ];
}

for (const [gate, workflowName] of [
  ['research-web-bootstrap', 'bootstrap'],
]) {
  test(`${gate} workflow covers every deterministic policy matcher`, () => {
    const routedRules = verificationPolicy.rules.filter(rule => rule.ci.includes(gate));
    assert.ok(routedRules.length > 0);
    for (const rule of routedRules) {
      for (const file of representativeRulePaths(rule)) {
        for (const event of ['pull_request', 'push']) {
          assert.equal(
            triggersForPath(workflows[workflowName], event, file),
            true,
            `${gate}: ${rule.id}: ${event}: ${file}`,
          );
        }
      }
    }
  });
}

function policyRuleMatches(rule, file) {
  const segments = file.split('/');
  return rule.match.files.includes(file)
    || rule.match.prefixes.some(prefix => file.startsWith(prefix))
    || rule.match.segments.some(segment => segments.includes(segment))
    || rule.match.suffixes.some(suffix => file.endsWith(suffix));
}

function policyRequiresGate(file, gate) {
  return verificationPolicy.rules.some(rule => rule.ci.includes(gate) && policyRuleMatches(rule, file));
}

test('Checks installs hashed Web SDK and renderer blocks from the actual generated requirements', t => {
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'rwb-ci-lock-contract-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  for(const name of ['requirements/web.lock','requirements/research-test.in','app/research_web/capabilities/pack-runtime-lock.json','pyproject.toml']) {
    const target=path.join(root,name);fs.mkdirSync(path.dirname(target),{recursive:true});
    fs.copyFileSync(new URL('../../'+name,import.meta.url),target);
  }
  const lock=fs.readFileSync(path.join(root,'requirements/web.lock'),'utf8');
  const step=workflows.checks.split('      - name: Install declared test dependencies\n')[1]?.split('\n      - name:')[0];
  assert.ok(step,'dependency installation step must remain');
  const beforeInstall=step.slice(0,step.indexOf('pip install'));
  const heredoc=beforeInstall.match(/          \.venv\/bin\/python[^\n]*<<'([A-Za-z_]+)'\n([^]*?)\n          \1/);
  assert.ok(heredoc,'run the actual requirements generation before dependency installation');
  const code=heredoc[2].split('\n').map(line=>line.slice(10)).join('\n');
  const result=spawnSync(process.env.RWB_TEST_PYTHON || 'python3',['-B','-c',code],{
    cwd:root,env:{...process.env,RUNNER_TEMP:root,PYTHONDONTWRITEBYTECODE:'1'},encoding:'utf8',timeout:10000,
  });
  assert.equal(result.status,0,result.stderr);
  const install=step.split('\n').find(line=>line.includes('pip install')&&line.includes('--require-hashes')&&line.includes('--no-deps'));
  assert.ok(install,'install the generated requirements with pinned hashes and no implicit dependencies');
  const requirement=install.match(/(?:^|\s)-r\s+(?:"([^"]+)"|'([^']+)'|(\S+))/);
  assert.ok(requirement);
  const filename=(requirement[1]||requirement[2]||requirement[3]).replace(/\$(?:\{RUNNER_TEMP\}|RUNNER_TEMP)/g,root);
  const extracted=fs.readFileSync(filename,'utf8');
  const entries=extracted.split(/\n(?=[a-z0-9])/).filter(Boolean);
  for(const packageName of ['reportlab','openpyxl','et-xmlfile','mcp','mcp-types']) {
    const entry=entries.find(value=>value.startsWith(`${packageName}==`));
    assert.ok(entry,packageName);
    const original=lock.split(/\n(?=[a-z0-9])/).find(value=>value.startsWith(`${packageName}==`));
    assert.equal(entry.trimEnd(),original.trimEnd(),`${packageName} block must retain all original hashes`);
    assert.match(entry,/--hash=sha256:[a-f0-9]{64}/);
    if(['mcp','mcp-types'].includes(packageName)) assert.ok(entry.startsWith(`${packageName}==2.2.0`));
  }
});

test('Checks test-tools include the existing shared test declarations once without root runtime extras', t => {
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'rwb-ci-shared-test-closure-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  for(const name of ['requirements/web.lock','requirements/research-test.in','app/research_web/capabilities/pack-runtime-lock.json','pyproject.toml']) {
    const target=path.join(root,name);fs.mkdirSync(path.dirname(target),{recursive:true});
    fs.copyFileSync(new URL('../../'+name,import.meta.url),target);
  }
  const declaration=fs.readFileSync(path.join(root,'requirements/research-test.in'),'utf8').split(/\r?\n/).map(line=>line.trim()).filter(line=>line&&!line.startsWith('#'));
  const sqlalchemy=declaration.find(line=>line.startsWith('sqlalchemy'));
  assert.ok(sqlalchemy,'SQLAlchemy must come from the existing shared test file');
  fs.appendFileSync(path.join(root,'requirements/research-test.in'),`\n# duplicate declared tool\n${sqlalchemy}\n`);
  const step=workflows.checks.split('      - name: Install declared test dependencies\n')[1]?.split('\n      - name:')[0];
  const match=step.match(/          \.venv\/bin\/python[^\n]*<<'PY_LOCK'\n([^]*?)\n          PY_LOCK/);assert.ok(match);
  const code=match[1].split('\n').map(line=>line.slice(10)).join('\n');
  const result=spawnSync(process.env.RWB_TEST_PYTHON||'python3',['-B','-c',code+'\nprint(json.dumps(project["project"]["optional-dependencies"]["dev"]))'],{
    cwd:root,env:{...process.env,RUNNER_TEMP:root,PYTHONDONTWRITEBYTECODE:'1'},encoding:'utf8',timeout:10000,
  });
  assert.equal(result.status,0,result.stderr);
  const dev=JSON.parse(result.stdout.trim().split('\n').at(-1));
  const actual=fs.readFileSync(path.join(root,'rwb-test-tools.in'),'utf8').trim().split('\n');
  assert.deepEqual(actual,[...new Set([...dev,...declaration])]);
  assert.equal(actual.filter(line=>line===sqlalchemy).length,1);
  assert.deepEqual(actual.filter(line=>!dev.includes(line)),[sqlalchemy]);
  assert.equal(fs.readFileSync(path.join(root,'rwb-pack-dependencies.lock'),'utf8'),fs.readFileSync(new URL('../../requirements/web.lock',import.meta.url),'utf8'));
  const constraints=fs.readFileSync(path.join(root,'rwb-pack-dependencies.constraints'),'utf8');
  for(const name of ['mcp','mcp-types']) assert.match(constraints,new RegExp(`^${name}==2\\.2\\.0$`,'m'));
  assert.match(step,/pip install -r "\$RUNNER_TEMP\/rwb-test-tools\.in" -c "\$RUNNER_TEMP\/rwb-pack-dependencies\.constraints"/);
  assert.match(step,/pip install --no-index --no-deps --no-build-isolation \./);
  for(const event of ['pull_request','push']) assert.equal(triggersForPath(workflows.checks,event,'requirements/research-test.in'),true);
});

test('Checks reject missing, empty or invalid shared test declarations before installation', t => {
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'rwb-ci-shared-test-invalid-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const step=workflows.checks.split('      - name: Install declared test dependencies\n')[1]?.split('\n      - name:')[0];
  const match=step.match(/          \.venv\/bin\/python[^\n]*<<'PY_LOCK'\n([^]*?)\n          PY_LOCK/);assert.ok(match);
  const code=match[1].split('\n').map(line=>line.slice(10)).join('\n');
  for(const variant of ['missing','empty','invalid']) {
    const directory=path.join(root,variant);fs.mkdirSync(directory);
    for(const name of ['requirements/web.lock','app/research_web/capabilities/pack-runtime-lock.json','pyproject.toml']) {
      const target=path.join(directory,name);fs.mkdirSync(path.dirname(target),{recursive:true});
      fs.copyFileSync(new URL('../../'+name,import.meta.url),target);
    }
    if(variant!=='missing') fs.writeFileSync(path.join(directory,'requirements/research-test.in'),variant==='empty'?'# no declared tools\n':'sqlalchemy>=2,<3\n--index-url https://invalid.example\n');
    const result=spawnSync(process.env.RWB_TEST_PYTHON||'python3',['-B','-c',code],{
      cwd:directory,env:{...process.env,RUNNER_TEMP:directory,PYTHONDONTWRITEBYTECODE:'1'},encoding:'utf8',timeout:10000,
    });
    assert.notEqual(result.status,0,variant+': declaration failure must not succeed');
    assert.equal(fs.existsSync(path.join(directory,'rwb-test-tools.in')),false,variant);
    assert.match(fs.readFileSync(path.join(directory,'logs/ci-pack-dependencies.log'),'utf8'),/ci_pack_dependencies_prepare_failed/);
  }
});

test('Docker runtime test paths retain required Native bootstrap coverage', () => {
  const policy = JSON.parse(fs.readFileSync(
    new URL('../../.agents/verification-policy.json', import.meta.url), 'utf8',
  ));
  for (const file of [
    'tests/research_web/test_runtime_contract.py',
    'tests/research_web/test_runtime_mode.py',
    'tests/research_web/test_docker_runtime.py',
  ]) {
    assert.ok(policy.rules.some(rule => rule.match.files.includes(file)
      && rule.ci.includes('research-web-bootstrap')), `policy must require bootstrap: ${file}`);
    for (const event of ['pull_request', 'push']) {
      assert.equal(triggersForPath(workflows.bootstrap, event, file), true, `${event}: ${file}`);
    }
  }
});

test('documentation-only changes skip PR bootstrap while master pushes run full checks and clean bootstrap', () => {
  const file = 'docs/README.md';
  assert.equal(triggersForPath(workflows.constraints, 'push', file), true);
  assert.equal(triggersForPath(workflows.bootstrap, 'pull_request', file), false);
  assert.equal(triggersForPath(workflows.bootstrap, 'push', file), true);
  assert.equal(triggersForPath(workflows.checks, 'push', file), true);
  assert.equal(triggersForPath(workflows.windows, 'push', file), false);
});

test('tiered CI scope routes docs, js_only, scoped, and high-risk full changes accurately', t => {
  const step = workflows.checks.split('      - name: Choose contract test scope\n')[1]?.split('\n      - name:')[0];
  assert.match(step, /python -m scripts\.ci_scope --write-github-output/);
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-tiered-ci-scope-'));
  t.after(() => fs.rmSync(root, {recursive: true, force: true}));
  const runScope = (eventName, files, base = 'a'.repeat(40)) => {
    const repo = path.join(root, `repo-${fs.readdirSync(root).length}`);
    fs.mkdirSync(path.join(repo, 'scripts'), {recursive: true});
    fs.copyFileSync(new URL('../../scripts/ci_scope.py', import.meta.url), path.join(repo, 'scripts/ci_scope.py'));
    fs.copyFileSync(new URL('../../scripts/select_ci_pytest_shard.py', import.meta.url), path.join(repo, 'scripts/select_ci_pytest_shard.py'));
    fs.symlinkSync(fileURLToPath(new URL('../../tests', import.meta.url)), path.join(repo, 'tests'));
    fs.symlinkSync(fileURLToPath(new URL('../../app', import.meta.url)), path.join(repo, 'app'));
    const output = path.join(repo, 'github_output.txt');
    const runner = [
      'import json, os, subprocess',
      'from types import SimpleNamespace',
      'import scripts.ci_scope as ci_scope',
      'files = json.loads(os.environ["SCOPE_FILES"])',
      'def fake_run(argv, **kwargs):',
      '    if "fetch" in argv: return SimpleNamespace(returncode=0)',
      '    return SimpleNamespace(returncode=0, stdout=bytes([0]).join(b"M" + bytes([0]) + f.encode() for f in files) + bytes([0]))',
      'subprocess.run = fake_run',
      'ci_scope.main(["--write-github-output"])',
    ].join('\n');
    const result = spawnSync(process.env.RWB_TEST_PYTHON || 'python3', ['-B', '-c', runner], {
      cwd: repo,
      env: {
        ...process.env,
        GITHUB_EVENT_NAME: eventName,
        BASE_SHA: base,
        HEAD_SHA: 'b'.repeat(40),
        GITHUB_OUTPUT: output,
        SCOPE_FILES: JSON.stringify(files),
      },
      encoding: 'utf8',
      timeout: 10000,
    });
    assert.equal(result.status, 0, result.stderr);
    return Object.fromEntries(fs.readFileSync(output, 'utf8').trim().split('\n').map(line => line.split('=')));
  };

  const docs = runScope('pull_request', ['docs/README.md', 'docs/desktop_packaging.md', '.ai/reports/fix.md']);
  assert.equal(docs.mode, 'docs_only');
  assert.equal(docs.lanes, '[]');

  const jsOnly = runScope('pull_request', ['app/research_web/ui/workbench.mjs', 'tests/javascript/research_web_workbench.test.mjs']);
  assert.equal(jsOnly.mode, 'js_only');
  assert.equal(jsOnly.lanes, '["primary"]');
  assert.equal(jsOnly.run_js, 'true');

  const scoped = runScope('pull_request', ['app/research_web/mcp_facade/tools.py', 'tests/research_web/test_mcp_facade_tools.py']);
  assert.equal(scoped.mode, 'scoped');
  assert.equal(scoped.lanes, '["primary"]');
  assert.ok(JSON.parse(scoped.targeted_tests).includes('tests/research_web/test_mcp_facade_tools.py'));

  for (const fullFiles of [
    ['app/research_web/service.py'],
    ['app/research_web/datahub/providers_akshare.py'],
    ['.github/workflows/research-web-checks.yml'],
    ['scripts/ci_scope.py'],
    ['requirements/research-test.in'],
  ]) {
    const full = runScope('pull_request', fullFiles);
    assert.equal(full.mode, 'full', JSON.stringify(fullFiles));
    assert.equal(full.lanes, fullContractMatrix, JSON.stringify(fullFiles));
  }

  for (const event of ['push', 'workflow_dispatch']) {
    const mainline = runScope(event, ['docs/README.md'], '');
    assert.equal(mainline.mode, 'full');
    assert.equal(mainline.lanes, fullContractMatrix);
  }
});

test('Checks run blocks fit the GitHub expression limit after interpolation escaping', () => {
  function parsedLength(value) {
    const parts = value.split(/\$\{\{([^]*?)\}\}/);
    if (parts.length === 1) return value.length;
    const segments = parts.filter((_, index) => index % 2 === 0);
    const expressions = parts.filter((_, index) => index % 2 === 1);
    const literal = segments.map(segment => segment.replace(/['{}]/g, quote => quote + quote))
      .reduce((result, segment, index) => index ? `${result}{${index - 1}}${segment}` : segment, '');
    return `format('${literal}', ${expressions.map(value => value.trim()).join(', ')})`.length;
  }

  const quoteHeavyRun = "'x'".repeat(6800) + '${{ needs.scope.outputs.lanes }}';
  assert.ok(quoteHeavyRun.length < 21000 && parsedLength(quoteHeavyRun) > 21000);

  const lines = workflows.checks.split('\n');
  const blocks = [];
  for (let index = 0; index < lines.length; index++) {
    const match = lines[index].match(/^( +)run: \|$/);
    if (!match) continue;
    const indentation = match[1].length;
    const body = [];
    for (let next = index + 1; next < lines.length; next++) {
      if (lines[next].trim() && lines[next].match(/^ */)[0].length <= indentation) break;
      body.push(lines[next]);
    }
    const contentIndentation = Math.min(...body.filter(line => line.trim()).map(line => line.match(/^ */)[0].length));
    const decoded = body.map(line => line.slice(contentIndentation)).join('\n').replace(/\n*$/, '\n');
    const name = lines.slice(0, index).reverse().find(line => /^ +\- name: /.test(line))?.trim();
    blocks.push({name, length: parsedLength(decoded)});
  }
  assert.equal(blocks.length, lines.filter(line => /^ +run:/.test(line)).length, 'check every run declaration');
  for (const block of blocks) assert.ok(block.length <= 21000, `${block.name}: expanded run expression length ${block.length} exceeds 21000`);
});

test('scoped Python and JavaScript runs execute selected tests once via ci_scope and partition runner', t => {
  const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-scoped-commands-')));
  t.after(() => fs.rmSync(root, {recursive: true, force: true}));
  fs.mkdirSync(path.join(root, '.venv/bin'), {recursive: true});
  fs.mkdirSync(path.join(root, 'bin'));
  fs.mkdirSync(path.join(root, 'scripts'));
  fs.copyFileSync(new URL('../../scripts/ci_scope.py', import.meta.url), path.join(root, 'scripts/ci_scope.py'));
  fs.copyFileSync(new URL('../../scripts/select_ci_pytest_shard.py', import.meta.url), path.join(root, 'scripts/select_ci_pytest_shard.py'));
  fs.symlinkSync(fileURLToPath(new URL('../../tests', import.meta.url)), path.join(root, 'tests'));
  const calls = path.join(root, 'calls.jsonl');
  for (const [file, kind] of [['.venv/bin/python', 'python'], ['bin/git', 'git'], ['bin/node', 'node']]) {
    fs.writeFileSync(path.join(root, file), `#!${process.execPath}\nconst fs=require('node:fs');fs.appendFileSync(process.env.CI_SCOPE_RECORD,JSON.stringify({kind:${JSON.stringify(kind)},args:process.argv.slice(2),plugins:process.env.PYTEST_PLUGINS??null,bytecode:process.env.PYTHONDONTWRITEBYTECODE??null})+'\\n');\n`, {mode: 0o700});
  }
  const pyStep = workflows.checks.split('      - name: Run Research Web Python contracts\n')[1]?.split('\n      - name:')[0];
  const pyScript = pyStep.split('        run: |\n')[1].split('\n').map(line => line.slice(10)).join('\n');
  const pyCommand = pyScript
    .replaceAll('${{ matrix.lane }}', 'primary')
    .replaceAll('${{ needs.scope.outputs.mode }}', 'scoped')
    .replaceAll('${{ needs.scope.outputs.targeted_tests }}', '["tests/research_web/test_datahub_catalog.py"]')
    .replaceAll('${{ needs.scope.outputs.unit_tests }}', '["tests/unit/test_ci_scope.py"]')
    .replaceAll('${{ needs.scope.outputs.fetch_fixtures }}', 'false');
  const pyResult = spawnSync('/bin/bash', ['-e', '-c', pyCommand], {
    cwd: root,
    env: {
      ...process.env,
      PATH: path.join(root, 'bin') + path.delimiter + process.env.PATH,
      RUNNER_TEMP: root,
      GITHUB_RUN_ID: '1',
      GITHUB_RUN_ATTEMPT: '1',
      RWB_CONTRACT_LANE: 'primary',
      RWB_CI_MODE: 'scoped',
      RWB_CI_TARGETED_TESTS: '["tests/research_web/test_datahub_catalog.py"]',
      RWB_CI_UNIT_TESTS: '["tests/unit/test_ci_scope.py"]',
      RWB_FETCH_FIXTURES: 'false',
      CI_SCOPE_RECORD: calls,
    },
    encoding: 'utf8',
    timeout: 10000,
  });
  assert.equal(pyResult.status, 0, pyResult.stderr);
  const commands = fs.readFileSync(calls, 'utf8').trim().split('\n').map(line => JSON.parse(line));
  assert.equal(commands.length, 2);
  assert.equal(commands[0].args[0], 'scripts/run_ci_pytest_partitions.py');
  assert.deepEqual(commands[0].args.slice(commands[0].args.indexOf('--') + 1), [
    'tests/research_web/test_datahub_catalog.py', '--confcutdir=tests/research_web', '-q',
  ]);
  assert.equal(commands[0].plugins, 'tests.research_web.event_test_support');
  assert.deepEqual(commands[1].args.slice(commands[1].args.indexOf('--') + 1), [
    'tests/unit/test_ci_scope.py', '--confcutdir=tests/unit', '-q',
  ]);
  assert.equal(commands[1].plugins, null);
  assert.deepEqual(commands.map(c => c.bytecode), ['1', '1']);
});

test('installation changes trigger the GitHub macOS bootstrap gate', () => {
  for (const file of [
    'setup-web.sh',
    'rwb',
    'scripts/setup_web.py',
    'requirements/web.lock',
    'requirements/desktop.in',
    'services/hot/package-lock.json',
    'app/research_web/qa_frontend/package-lock.json',
    'app/research_web/ui_frontend/package-lock.json',
    'app/research_web/shell_assets.py',
    'vendor/cjpy/0.5.2/manifest.json',
  ]) {
    assert.equal(triggersForPath(workflows.bootstrap, 'push', file), true, file);
    assert.equal(triggersForPath(workflows.bootstrap, 'pull_request', file), true, file);
  }
  assert.match(workflows.bootstrap, /macos-15/);
  assert.doesNotMatch(workflows.bootstrap, /windows-2022/);
  for (const file of ['setup-web.cmd', 'rwb.cmd']) {
    assert.equal(triggersForPath(workflows.bootstrap, 'pull_request', file), false, file);
    assert.equal(triggersForPath(workflows.bootstrap, 'push', file), true, file);
  }
});

test('reopened platform scope selects Windows verification without automatic dispatch', () => {
  for (const file of [
    'setup-web.cmd',
    'rwb.cmd',
    'scripts/setup_web.py',
    'requirements/web.lock',
    'app/research_web/service_manager.py',
    'app/research_web/runtime_auth.py',
    'app/research_web/runtime/launcher.py',
    'app/research_web/local_integrations/manager.py',
    'tests/research_web/test_local_integrations.py',
    'vendor/cjpy/0.5.2/manifest.json',
    '.gitattributes',
  ]) {
    assert.equal(policyRequiresGate(file, 'research-web-windows-verify'), true, file);
    assert.equal(triggersForPath(workflows.windows, 'push', file), false, `push: ${file}`);
    assert.equal(triggersForPath(workflows.windows, 'pull_request', file), false, `pull_request: ${file}`);
  }

  for (const file of [
    'docs/README.md',
    'setup-web.sh',
    'rwb',
    'app/research_web/ui/app.mjs',
    'app/research_web/frameworks/service.py',
    'app/research_web/datahub/providers_akshare.py',
  ]) {
    assert.equal(policyRequiresGate(file, 'research-web-windows-verify'), false, file);
    assert.equal(triggersForPath(workflows.windows, 'push', file), false, file);
    assert.equal(triggersForPath(workflows.windows, 'pull_request', file), false, file);
  }
});

for (const file of [
  '.github/workflows/research-web-bootstrap.yml',
  '.github/workflows/research-web-windows-verify.yml',
  'tests/javascript/actions_quota_governance.test.mjs',
]) {
  test(`focused CI path automatically triggers both required Web workflows: ${file}`, () => {
    for (const event of ['pull_request', 'push']) {
      for (const name of ['bootstrap', 'checks']) {
        assert.equal(triggersForPath(workflows[name], event, file), true, `${name}: ${event}: ${file}`);
      }
    }
    assert.equal(triggersForPath(workflows.windows, 'pull_request', file), false, file);
    assert.equal(triggersForPath(workflows.windows, 'push', file), false, file);
  });
}

test('Bootstrap has exactly one macOS clean-install job and its intended triggers', () => {
  assert.deepEqual(
    workflowTriggers(workflows.bootstrap),
    ['pull_request', 'push', 'workflow_dispatch'],
  );
  assert.deepEqual(workflowJobs(workflows.bootstrap), [
    {id: 'clean-install', runsOn: 'macos-15'},
  ]);
});

test('macOS bootstrap proves product readiness and browser assets', () => {
  assert.match(workflows.bootstrap, /report\['installation_ok'\] is True/);
  assert.match(workflows.bootstrap, /report\['product_ready'\] is True/);
  assert.match(workflows.bootstrap, /http:\/\/127\.0\.0\.1:8088\/\s*>\s*root\.html/);
  assert.match(workflows.bootstrap, /http:\/\/127\.0\.0\.1:8088\/static\/app\.mjs\s*>\s*app\.mjs/);
  for (const event of ['pull_request', 'push']) {
    for (const file of ['app/research_web/service_manager.py', 'app/research_web/runtime_contract.py']) {
      assert.equal(triggersForPath(workflows.bootstrap, event, file), true, `${event}: ${file}`);
    }
  }
  for (const file of ['workbench.mjs', 'core.mjs']) {
    assert.match(workflows.bootstrap, new RegExp(`for asset_file in [^\n]*${file.replace('.', '\\.')}\\b`));
    assert.ok(workflows.bootstrap.includes(`"${file}"`));
  }
  assert.match(workflows.bootstrap, /shell-static-smoke\.json/);
  assert.match(workflows.bootstrap, /doctor\.json.*shell_frontend/);
});

test('macOS bootstrap keeps master/install uncached and allows PR layer caches otherwise', () => {
  assert.match(workflows.bootstrap, /Determine bootstrap cache policy/);
  assert.match(workflows.bootstrap, /bootstrap-dsh-/);
  assert.match(workflows.bootstrap, /bootstrap-pip-/);
  assert.match(workflows.bootstrap, /bootstrap-node-/);
  assert.match(workflows.bootstrap, /"setup-web\.sh"/);
  assert.match(workflows.bootstrap, /"scripts\/setup_web\.py"/);
  assert.match(workflows.bootstrap, /"runtimes\/research_web\.json"/);
  assert.match(workflows.bootstrap, /"requirements\/web\.lock"/);
  assert.match(workflows.bootstrap, /"vendor\/cjpy\/"/);
});

test('workflow job parser detects unquoted and quoted extra job keys', () => {
  const source = [
    'jobs:',
    '  clean-install:',
    '    runs-on: macos-14',
    '    strategy:',
    '      matrix:',
    '        os: [macos-14]',
    '  extra_job:',
    '    runs-on: ubuntu-latest',
    '  ExtraJob:',
    '    runs-on: windows-2022',
    '  "quoted-extra":',
    '    runs-on: macos-14',
    "  'single-quoted-extra':",
    '    runs-on: ubuntu-latest',
    '  inline-extra: { runs-on: ubuntu-latest, steps: [] }',
    '  commented-extra: # manual verification only',
  ].join('\n');

  const jobs = workflowJobs(source);
  assert.deepEqual(jobs, [
    {id: 'clean-install', runsOn: 'macos-14'},
    {id: 'extra_job', runsOn: 'ubuntu-latest'},
    {id: 'ExtraJob', runsOn: 'windows-2022'},
    {id: 'quoted-extra', runsOn: 'macos-14'},
    {id: 'single-quoted-extra', runsOn: 'ubuntu-latest'},
    {id: 'inline-extra', runsOn: null},
    {id: 'commented-extra', runsOn: null},
  ]);
  assert.equal(jobs.some(({id}) => id === 'strategy'), false);
  assert.equal(jobs.some(({id}) => id === 'matrix'), false);
});

test('ordinary Research Web PRs use Linux checks without unnecessary native bootstrap', () => {
  const ordinary = 'app/research_web/frameworks/service.py';
  assert.equal(triggersForPath(workflows.checks, 'pull_request', ordinary), true);
  assert.equal(triggersForPath(workflows.bootstrap, 'pull_request', ordinary), false);
  assert.equal(triggersForPath(workflows.bootstrap, 'push', ordinary), true);
  assert.equal(triggersForPath(workflows.windows, 'push', ordinary), false);

  const platformSpecific = 'app/research_web/service_manager.py';
  assert.equal(triggersForPath(workflows.checks, 'pull_request', platformSpecific), true);
  assert.equal(triggersForPath(workflows.bootstrap, 'pull_request', platformSpecific), true);
  assert.equal(policyRequiresGate(platformSpecific, 'research-web-windows-verify'), true);
  assert.equal(triggersForPath(workflows.windows, 'push', platformSpecific), false);
});

test('platform workflows retain explicit routing boundaries', () => {
  assert.deepEqual(workflowTriggers(workflows.tabbit), ['workflow_dispatch']);
  assert.deepEqual(workflowTriggers(workflows.windows), ['workflow_dispatch']);
  assert.deepEqual(workflowJobs(workflows.windows), [
    {id: 'windows-local-integrations', runsOn: 'windows-2022'},
  ]);
});

test('Windows verification executes the public installer and launcher contract', () => {
  assert.match(workflows.windows, /expected_sha:[\s\S]*required: true/);
  assert.match(workflows.windows, /GITHUB_SHA[\s\S]*EXPECTED_SHA/);
  assert.match(workflows.windows, /python-version: "3\.12"/);
  assert.match(workflows.windows, /node-version: "24\.19\.0"/);
  assert.match(workflows.windows, /shell: cmd[\s\S]*setup-web\.cmd --no-start/);
  assert.match(workflows.windows, /rwb\.cmd web start --no-open/);
  assert.match(workflows.windows, /rwb\.cmd web doctor --json > doctor\.json/);
  assert.match(workflows.windows, /rwb\.cmd web stop/);
  assert.match(workflows.windows, /tests\/research_web\/test_setup_web\.py/);
});

test('Mac clean installation verifies the installed Hot runtime without database or model calls', () => {
  assert.match(workflows.bootstrap, /node-version: "24\.19\.0"/);
  assert.match(workflows.bootstrap, /working-directory: services\/hot/);
  assert.match(workflows.bootstrap, /assertNodeRuntime\(\)/);
  assert.match(workflows.bootstrap, /"postgres", "pg-boss", "fast-xml-parser"/);
});

test('Research Web Checks selects empty, one focused runner, or four full runners and always reports', () => {
  const source = workflows.checks;
  assert.deepEqual(workflowJobs(source), [
    {id: 'scope', runsOn: 'ubuntu-latest'},
    {id: 'contracts', runsOn: 'ubuntu-latest'},
    {id: 'checks', runsOn: 'ubuntu-latest'},
  ]);
  assert.match(source, /^      fail-fast: false$/m);
  assert.match(source, /lane: \$\{\{ fromJSON\(needs\.scope\.outputs\.lanes\) \}\}/);
  const checks = source.split('\n  checks:\n')[1];
  assert.match(checks, /    if: always\(\)/);
  assert.match(checks, /    needs: \[scope, contracts\]/);
  assert.doesNotMatch(checks, /actions\/checkout@v4/);
  for (const block of source.split(/^  (?:scope|contracts|checks):\n/m).slice(1)) {
    const timeout = Number(block.match(/^    timeout-minutes: (\d+)$/m)?.[1]);
    assert.ok(timeout > 0 && timeout <= 25);
  }
  for (const block of [source.split(/^  scope:\n/m)[1].split(/^  contracts:\n/m)[0], source.split(/^  contracts:\n/m)[1].split(/^  checks:\n/m)[0]]) {
    assert.match(block, /uses: actions\/checkout@v4\n/);
  }
  const gate = checks.split('        run: |\n')[1].split('\n').map(line => line.slice(10)).join('\n');
  for (const [event, mode, lanes, valid] of [
    ['pull_request', 'skip', '[]', false],
    ['pull_request', 'docs_only', '[]', true],
    ['pull_request', 'js_only', '["primary"]', true],
    ['pull_request', 'scoped', '["primary"]', true],
    ['pull_request', 'full', fullContractMatrix, true],
    ['push', 'full', fullContractMatrix, true],
    ['workflow_dispatch', 'full', fullContractMatrix, true],
    ['push', 'scoped', '["primary"]', false],
    ['push', 'docs_only', '[]', false],
    ['workflow_dispatch', 'scoped', '["primary"]', false],
    ['push', 'full', '["primary"]', false],
    ['workflow_dispatch', 'full', '["primary","secondary","tertiary"]', false],
    ['pull_request', 'scoped', fullContractMatrix, false],
    ['pull_request', 'full', '["primary","secondary","tertiary","tertiary"]', false],
    ['pull_request', '', '', false],
  ]) {
    const allowedSkipped = event === 'pull_request' && mode === 'docs_only';
    for (const [scope, contracts] of [['success', 'success'], ['failure', 'success'],
      ['skipped', 'success'], ['success', 'failure'], ['success', 'cancelled'],
      ['success', 'skipped'], ['success', '']]) {
      const result = spawnSync('/bin/bash', ['-e', '-c', gate], {
        encoding: 'utf8', env: {...process.env, GITHUB_EVENT_NAME: event, CI_MODE: mode,
          CI_REUSE_RUN_ID: '', CI_LANES: lanes, CI_SCOPE_RESULT: scope, CI_CONTRACTS_RESULT: contracts},
      });
      assert.ifError(result.error);
      const contractsOk = allowedSkipped ? (contracts === 'skipped' || contracts === 'success') : contracts === 'success';
      const accepted = valid && scope === 'success' && contractsOk;
      assert.equal(result.status === 0, accepted, JSON.stringify({event, mode, lanes, scope, contracts}));
    }
  }
});

test('contract reuse checks PR scope and validates the run ID before skipping the matrix', t => {
  const [before, scope, contracts, checks] = workflows.checks.split(/^  (?:scope|contracts|checks):\n/m);
  assert.match(scope, /^    permissions:\n      actions: read\n      contents: read\n    \S/m);
  assert.doesNotMatch(before + contracts + checks, /^ +actions: /m);
  assert.match(scope, /uses: actions\/checkout@v4\n        with:\n          fetch-depth: 64\n          persist-credentials: false/);
  const [decision, reuse, validation] = scope.split(/      - name: /).slice(-3);
  assert.match(decision, /id: contract-scope/);
  assert.ok(decision.includes("RWB_SCOPE_LOCAL: '1'"));
  assert.equal(workflows.checks.match(/RWB_SCOPE_LOCAL:/g)?.length, 1);
  assert.match(reuse, /id: contract-reuse/);
  assert.ok(reuse.includes("if: github.event_name == 'pull_request' && steps.contract-scope.outputs.mode != 'docs_only'"));
  assert.ok(reuse.includes('GH_TOKEN: ${{ github.token }}'));
  assert.equal(workflows.checks.match(/GH_TOKEN:/g)?.length, 1);
  assert.ok(reuse.includes('CI_MODE: ${{ steps.contract-scope.outputs.mode }}'));
  assert.ok(reuse.includes('BASE_SHA: ${{ github.event.pull_request.base.sha }}'));
  assert.ok(reuse.includes('git show "$BASE_SHA:scripts/contract_reuse.mjs" > "$selector"'));
  assert.ok(reuse.includes('cmp -s "$selector" scripts/contract_reuse.mjs; then'));
  assert.ok(reuse.includes('node "$selector"'));
  assert.ok(!reuse.includes('node scripts/contract_reuse.mjs'));
  assert.ok(validation.startsWith('Validate contract run ID ${{ github.event.pull_request.base.sha }} ${{ github.event.pull_request.head.sha }} ${{ github.sha }}'));
  assert.ok(validation.includes('CI_REUSE_RUN_ID: ${{ steps.contract-reuse.outputs.run_id }}'));
  assert.ok(scope.includes('reuse_run_id: ${{ steps.validate-reuse.outputs.run_id }}'));
  assert.ok(contracts.includes("(github.event_name != 'pull_request' || needs.scope.outputs.reuse_run_id == '')"));
  assert.ok(checks.includes('CI_REUSE_RUN_ID: ${{ needs.scope.outputs.reuse_run_id }}'));
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-ci-reuse-'));
  t.after(() => fs.rmSync(root, {recursive: true, force: true}));
  const output = path.join(root, 'output');
  const script = validation.split('        run: |\n')[1].split('\n').map(line => line.slice(10)).join('\n');
  for (const id of ['', '51473945981', '0', '01', '-1', '+1', '1.0', '1e2', ' 1', '1 ', 'x1', '1\n2']) {
    fs.writeFileSync(output, '');
    const result = spawnSync('/bin/bash', ['-e', '-c', script], {
      encoding: 'utf8', env: {...process.env, CI_REUSE_RUN_ID: id, GITHUB_OUTPUT: output},
    });
    assert.ifError(result.error);
    assert.equal(result.status === 0, !id || id === '51473945981', id);
    assert.equal(fs.readFileSync(output, 'utf8'), result.status === 0 ? `run_id=${id}\n` : '');
  }
});

test('aggregate reports reuse only for valid PR lanes, successful scope and skipped contracts', () => {
  const gate = workflows.checks.split('\n  checks:\n')[1].split('        run: |\n')[1]
    .split('\n').map(line => line.slice(10)).join('\n');
  const verify = (overrides, accepted = false) => {
    const env = {...process.env, GITHUB_EVENT_NAME: 'pull_request', CI_REUSE_RUN_ID: '51473945981',
      CI_MODE: 'full', CI_LANES: fullContractMatrix, CI_SCOPE_RESULT: 'success', CI_CONTRACTS_RESULT: 'skipped', ...overrides};
    const result = spawnSync('/bin/bash', ['-e', '-c', gate], {encoding: 'utf8', env});
    assert.ifError(result.error);
    assert.equal(result.status === 0, accepted, JSON.stringify(overrides));
    assert.equal(/Reused .*run 51473945981/.test(result.stdout), accepted);
  };
  verify({}, true);
  for (const mode of ['js_only', 'scoped']) verify({CI_MODE: mode, CI_LANES: '["primary"]'}, true);
  for (const event of ['push', 'workflow_dispatch', '']) verify({GITHUB_EVENT_NAME: event});
  for (const id of ['', '0', '01', '-1', '+1', '1.0', '1e2', ' 1', '1 ', 'x1', '1\n2']) verify({CI_REUSE_RUN_ID: id});
  for (const result of ['failure', 'cancelled', 'skipped', '']) verify({CI_SCOPE_RESULT: result});
  for (const result of ['failure', 'cancelled', 'success', '']) verify({CI_CONTRACTS_RESULT: result});
  for (const [mode, lanes] of [['docs_only', '[]'], ['scoped', fullContractMatrix], ['unknown', '[]'], ['', ''],
    ['full', '["primary"]'], ['full', '["primary","secondary","tertiary","tertiary"]']]) {
    verify({CI_MODE: mode, CI_LANES: lanes});
  }
});

test('automatic workflows cancel stale non-master runs and use bounded jobs', () => {
  for (const source of [workflows.bootstrap, workflows.checks]) {
    assert.match(source, /concurrency:/);
    assert.match(source, /cancel-in-progress: \$\{\{ github\.ref != 'refs\/heads\/master' \}\}/);
    assert.match(source, /timeout-minutes:/);
  }
  for (const source of [workflows.constraints, workflows.windows]) {
    assert.match(source, /concurrency:/);
    assert.match(source, /cancel-in-progress:/);
    assert.match(source, /timeout-minutes:/);
  }
  assert.match(workflows.checks, /runs-on: ubuntu-latest/);
  assert.match(workflows.checks, /^  contracts:\n[\s\S]*?^    timeout-minutes: 25$/m,
    'the contract runner jobs enforce the 25 minute execution budget');
  assert.doesNotMatch(workflows.checks, /runs-on: (?:macos|windows)/);
  assert.match(workflows.checks, /python -m venv \.venv/);
  assert.doesNotMatch(
    workflows.checks,
    /pytest tests\/research_web --confcutdir/,
    'daily checks must not silently expand to the full Research Web suite',
  );
  for (const contract of [
    'test_protocol.py',
    'test_integration_coordinator.py',
    'test_documentation.py',
    'test_doc_sync.py',
    'test_cli_lazy.py',
    'test_multiuser_accounts.py',
    'test_multiuser_gateway.py',
    'test_multiuser_runtime.py',
    'test_multiuser_cli.py',
  ]) {
    assert.match(shardSelectorSource, new RegExp(contract.replace('.', '\\.')));
  }
  assert.match(workflows.checks, /RWB_TEST_PYTHON="\$PWD\/\.venv\/bin\/python"/);
});

test('Web evidence retention is short and full logs upload only on failure', () => {
  assert.match(workflows.bootstrap, /if: success\(\)[\s\S]*retention-days: 3/);
  assert.match(
    workflows.bootstrap,
    /if: failure\(\)[\s\S]*logs\/setup-web\.log[\s\S]*retention-days: 3/,
  );
  assert.match(workflows.windows, /retention-days: 3/);
});

test('Docker CI is dispatched by the Linux device for an exact commit', () => {
  const docker = readWorkflow('research-web-docker.yml');
  assert.deepEqual(workflowTriggers(docker), ['workflow_dispatch']);
  assert.match(docker, /expected_sha:[\s\S]*required: true[\s\S]*type: string/);
  assert.match(docker, /EXPECTED_SHA: \$\{\{ inputs\.expected_sha \}\}/);
  assert.match(docker, /git rev-parse HEAD/);
  assert.match(docker, /actual.*EXPECTED_SHA/);
  assert.deepEqual(workflowJobs(docker), [{id: 'stage-scope', runsOn: 'ubuntu-latest'}, {id: 'docker-runtime', runsOn: 'ubuntu-24.04'}]);
  for (const event of ['pull_request', 'push']) {
    for (const file of [
      'Dockerfile', '.dockerignore', 'compose.yaml', 'docker/supervisor.py',
      'docker/healthcheck.py', 'docker/stage_dsh.py', 'runtimes/research_web.json',
      'app/research_web/runtime_contract.py', 'app/research_web/runtime_state.py',
      'app/research_web/process_spec.py', 'app/research_web/__init__.py',
      'app/research_web/staged_runtime.py', 'app/research_web/runtime_auth.py',
      'app/research_web/launch_runtime.py', 'app/research_web/service_manager.py',
      'research_workbench_entrypoint/docker_runtime.py', 'research_workbench_entrypoint/runtime_mode.py',
      'core/settings/base.py', 'core/observability/logger.py',
      'scripts/setup_web.py', 'setup-web.sh', 'setup-web.cmd', 'rwb', 'rwb.cmd',
      'requirements/web.lock', 'requirements/web.in', 'pyproject.toml',
      'vendor/cjpy/0.5.2/manifest.json', 'vendor/dsh-tabbit/runtime.mjs',
      '.agents/verification-policy.json', 'tests/javascript/verification_policy.test.mjs',
      'tests/javascript/actions_quota_governance.test.mjs', 'tests/javascript/docker_runtime_contract.test.mjs',
      '.github/workflows/research-web-docker.yml',
    ]) assert.equal(triggersForPath(docker, event, file), false, `${event}: ${file}`);
    for (const file of ['docs/README.md', 'docs/actions-budget.md', 'app/research_web/ui/app.mjs', 'app/research_web/frameworks/service.py']) {
      assert.equal(triggersForPath(docker, event, file), false, `${event}: ${file}`);
    }
    for (const file of ['runtimes/research_web.json', 'app/research_web/runtime_contract.py', 'app/research_web/runtime_state.py', 'app/research_web/staged_runtime.py', 'app/research_web/process_spec.py', 'app/research_web/__init__.py']) {
      assert.equal(triggersForPath(workflows.bootstrap, event, file), true, `native ${event}: ${file}`);
    }
    assert.equal(triggersForPath(workflows.bootstrap, 'pull_request', 'Dockerfile'), false);
    assert.equal(triggersForPath(workflows.bootstrap, 'push', 'Dockerfile'), true);
  }
});

test('pytest evidence staging uses the no-follow allowlist helper and exact artifact directory', () => {
  for (const event of ['pull_request', 'push']) {
    assert.equal(
      triggersForPath(workflows.checks, event, 'scripts/stage_ci_pytest_evidence.py'),
      true,
      `${event}: staging helper must trigger checks`,
    );
    assert.equal(
      triggersForPath(workflows.checks, event, 'tests/unit/test_ci_pytest_evidence_staging.py'),
      true,
      `${event}: staging security contracts must trigger checks`,
    );
    assert.equal(triggersForPath(workflows.checks, event, 'scripts/ci_scope.py'), true);
    assert.equal(triggersForPath(workflows.checks, event, 'scripts/select_ci_pytest_shard.py'), true);
  }
  assert.match(workflows.checks, /scripts\/stage_ci_pytest_evidence\.py/);
  assert.match(workflows.checks, /if: always\(\) && \(needs\.scope\.outputs\.mode == 'scoped' \|\| needs\.scope\.outputs\.mode == 'full'\) && steps\.stage-safe-evidence\.outcome == 'success'/);
  assert.match(workflows.checks, /path: artifacts\/research-web-checks\n/);
  assert.doesNotMatch(workflows.checks, /cp "\$root\/\$relative"/);
  assert.doesNotMatch(workflows.checks, /\[ -f "\$root\/\$relative" \]/);
});

test('full lane staging keeps partial failure evidence and requires complete success evidence', t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-ci-lane-evidence-'));
  t.after(() => fs.rmSync(root, {recursive: true, force: true}));
  const step = workflows.checks.split('      - name: Stage safe pytest evidence\n')[1]?.split('\n      - name:')[0];
  assert.match(step, /CI_PYTHON_OUTCOME: \$\{\{ steps\.python-contracts\.outcome \}\}/);
  const script = step.split('        run: |\n')[1].split('\n').map(line => line.slice(10)).join('\n');
  const evidence = path.join(root, 'artifacts', 'research-web-checks');
  const record = path.join(root, 'arguments.json');
  fs.mkdirSync(path.join(root, '.venv', 'bin'), {recursive: true});
  fs.writeFileSync(path.join(root, '.venv', 'bin', 'python'),
    `#!${process.execPath}\nconst args = process.argv.slice(2);\nif (args[0] === '-') {\n  const result = require('node:child_process').spawnSync(process.env.RWB_TEST_PYTHON || 'python3', args, {stdio: 'inherit'});\n  process.exit(result.status ?? 1);\n}\nrequire('node:fs').writeFileSync(process.env.RECORD, JSON.stringify(args));\n`,
    {mode: 0o700});
  const stage = (lane, outcome, full = true) => spawnSync('/bin/bash', ['-e', '-c', script], {
    cwd: root, encoding: 'utf8', env: {...process.env, RUNNER_TEMP: root, GITHUB_WORKSPACE: root,
      CI_LANE: lane, CI_PYTHON_OUTCOME: outcome, CI_FULL: String(full), RECORD: record},
  });
  const addResult = (scope, status = 'passed') => {
    fs.mkdirSync(path.join(evidence, scope), {recursive: true});
    fs.writeFileSync(path.join(evidence, scope, 'scheduler-result.json'), JSON.stringify({status}));
  };
  assert.equal(stage('primary', 'success', false).status, 0);
  assert.deepEqual(JSON.parse(fs.readFileSync(record, 'utf8')).slice(-2), ['--max-bytes', '104857600']);
  assert.equal(stage('secondary', 'success').status, 1);
  addResult('research-web', 'not-run');
  assert.equal(stage('secondary', 'success').status, 1);
  assert.equal(stage('primary', 'failure').status, 0);
  addResult('research-web');
  assert.equal(stage('primary', 'success').status, 1);
  assert.equal(stage('primary', 'failure').status, 0);
  for (const lane of fullContractLanes.slice(1)) {
    assert.equal(stage(lane, 'success').status, 0);
    assert.equal(stage(lane, 'cancelled').status, 0);
  }
  addResult('unit');
  assert.equal(stage('primary', 'success').status, 0);
  assert.deepEqual(JSON.parse(fs.readFileSync(record, 'utf8')).slice(-2), ['--max-bytes', '26214400']);
});

test('full CI shards cover the entire Linux Research Web selector set once without macOS/live-Docker files', t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-ci-full-shard-'));
  t.after(() => fs.rmSync(root, {recursive: true, force: true}));
  const step = workflows.checks.split('      - name: Run Research Web Python contracts\n')[1]?.split('\n      - name:')[0];
  assert.ok(step);
  const script = step.split('        run: |\n')[1].split('\n').map(line => line.slice(10)).join('\n');
  fs.mkdirSync(path.join(root, '.venv/bin'), {recursive: true});
  fs.mkdirSync(path.join(root, 'bin'));
  fs.mkdirSync(path.join(root, 'scripts'));
  for (const name of ['scripts/ci_scope.py', 'scripts/select_ci_pytest_shard.py', 'scripts/ci_pytest_weights.json']) {
    fs.copyFileSync(new URL(`../../${name}`, import.meta.url), path.join(root, name));
  }
  fs.symlinkSync(fileURLToPath(new URL('../../tests', import.meta.url)), path.join(root, 'tests'));
  fs.symlinkSync(
    spawnSync(process.env.RWB_TEST_PYTHON || 'python3', ['-c', 'import sys; print(sys.executable)'], {encoding: 'utf8'}).stdout.trim(),
    path.join(root, 'bin/python'),
  );
  fs.writeFileSync(
    path.join(root, '.venv/bin/python'),
    `#!${process.execPath}\nconst fs=require('node:fs');fs.appendFileSync(process.env.CI_SCOPE_RECORD,JSON.stringify(process.argv.slice(2))+'\\n');\n`,
    {mode: 0o700},
  );
  fs.writeFileSync(path.join(root, 'bin/git'), '#!/bin/sh\nexit 0\n', {mode: 0o700});

  const command = script
    .replaceAll('${{ needs.scope.outputs.mode }}', 'full')
    .replaceAll('${{ needs.scope.outputs.targeted_tests }}', '[]')
    .replaceAll('${{ needs.scope.outputs.unit_tests }}', '[]')
    .replaceAll('${{ needs.scope.outputs.fetch_fixtures }}', 'true');
  const selectorOwner = new Map();
  const moduleOwner = new Map();
  const callsByLane = {};
  for (const lane of fullContractLanes) {
    const laneRecord = path.join(root, `lane-${lane}.jsonl`);
    const result = spawnSync('/bin/bash', ['-e', '-c', command], {
      cwd: root,
      env: {
        ...process.env,
        PATH: path.join(root, 'bin') + path.delimiter + process.env.PATH,
        RUNNER_TEMP: root,
        GITHUB_RUN_ID: '1',
        GITHUB_RUN_ATTEMPT: '1',
        CI_SCOPE_RECORD: laneRecord,
        RWB_CONTRACT_LANE: lane,
        RWB_CI_MODE: 'full',
        RWB_CI_TARGETED_TESTS: '[]',
        RWB_CI_UNIT_TESTS: '[]',
        RWB_FETCH_FIXTURES: 'true',
      },
      encoding: 'utf8',
      timeout: 15000,
    });
    assert.equal(result.status, 0, `${lane}: ${result.stderr}`);
    callsByLane[lane] = fs.readFileSync(laneRecord, 'utf8').trim().split('\n').map(line => JSON.parse(line));
    assert.equal(callsByLane[lane].length, lane === 'primary' ? 2 : 1);
    assert.ok(callsByLane[lane][0].includes('--confcutdir=tests/research_web'));
    const selectors = callsByLane[lane][0].filter(value => value.startsWith('tests/research_web/'));
    assert.ok(selectors.length > 0);
    for (const selector of selectors) {
      assert.equal(selectorOwner.has(selector), false, selector);
      selectorOwner.set(selector, lane);
      const module = selector.split('::')[0];
      moduleOwner.set(module, (moduleOwner.get(module) ?? new Set()).add(lane));
    }
  }
  assert.ok(callsByLane.primary[1].includes('--confcutdir=tests/unit'));
  for (const excluded of ['test_execution_cancel_native.py', 'test_owned_news_native_sdk.py', 'test_docker_resources_live.py']) {
    assert.equal(moduleOwner.has(`tests/research_web/${excluded}`), false, excluded);
  }
  for (const nativeFile of ['test_execution_cancel_native.py', 'test_owned_news_native_sdk.py']) {
    assert.ok(workflows.bootstrap.includes(`tests/research_web/${nativeFile}`), `${nativeFile} must execute on macOS`);
  }
  assert.equal(moduleOwner.size, 343);
  assert.equal(moduleOwner.get('tests/research_web/test_delivery_center.py').size, 1);
  assert.ok(moduleOwner.has('tests/research_web/test_fingpt_terminal.py'));
  assert.ok(moduleOwner.has('tests/research_web/test_shell_assets.py'));
  assert.ok(moduleOwner.get('tests/research_web/test_api.py').size >= 2);
  const unknown = spawnSync(process.env.RWB_TEST_PYTHON || 'python3', ['scripts/select_ci_pytest_shard.py', '--lane', 'unknown'], {cwd: root, encoding: 'utf8'});
  assert.equal(unknown.status, 2);
});

test('Project Constraints owns the portable architecture contract', () => {
  const javascript = workflows.checks.split('      - name: Run Research Web JavaScript contracts\n')[1]?.split('\n      - name:')[0];
  assert.match(javascript, /if \[ "\$test" != "tests\/javascript\/research_web_architecture\.test\.mjs" \]/);
  assert.doesNotMatch(javascript, /node --test[^\n]*research_web_architecture\.test\.mjs/);
  const constraints = workflows.constraints;
  assert.match(constraints, /node --test tests\/javascript\/research_web_architecture\.test\.mjs/);
});
