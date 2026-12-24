import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { parseRoute } from '../../app/research_web/ui/core.mjs';
import { intelWorkspaceModel } from '../../app/research_web/ui/intel-bridge.mjs';
import { chainSelection, validateSnapshot } from '../../app/research_web/ui_frontend/src/industry-chain.ts';

const snapshot = JSON.parse(readFileSync(new URL('../../app/research_web/ui/industry-chain.json', import.meta.url)));

test('every company deep link selects its exact chain and stage, including shared companies', () => {
  const data = validateSnapshot(snapshot);
  let shared = false;
  for (const chain of data.chains) for (const stage of chain.stages) for (const company of stage.codes) {
    const hash = '#/intel/chain?' + new URLSearchParams({ chain: chain.id, stage: stage.id, company });
    const model = intelWorkspaceModel({ route: parseRoute(hash) });
    assert.equal(model.view, 'chain');
    const result = chainSelection(data, model.routeHash);
    assert.equal(result.invalid, false);
    assert.equal(result.current.chain, chain);
    assert.equal(result.current.stage, stage);
    shared ||= result.memberships.some(p => p.chain !== chain);
  }
  assert.ok(shared);
  assert.equal(chainSelection(data, '#/intel/chain?company=unknown').invalid, true);
});

test('malformed snapshots fail before rendering and a valid retry succeeds', () => {
  for (const mutate of [
    d => { d.date = {}; }, d => { d.date = ' '; }, d => { d.chains[0].id = {}; },
    d => { d.chains[0].stages[0].id = ' '; }, d => d.chains.push(d.chains[0]),
    d => d.chains[0].stages.push(d.chains[0].stages[0]),
    d => { d.companies[0].source = 'http://example.org'; },
    d => { d.companies[0].storageSource = ['https://example.org']; },
    d => d.chains[0].stages[0].codes.push('unknown'),
  ]) {
    const bad = structuredClone(snapshot);
    mutate(bad);
    assert.throws(() => validateSnapshot(bad), /Invalid chain snapshot/);
  }
  assert.equal(validateSnapshot(snapshot), snapshot);
});
