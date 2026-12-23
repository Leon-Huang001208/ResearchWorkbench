import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const src = new URL('../../app/research_web/ui_frontend/src/', import.meta.url);
const ui = readFileSync(new URL('ProjectTasks.tsx', src), 'utf8');

test('refresh retains draft, connection and exact file versions on transient errors', () => {
  const refresh = ui.slice(ui.indexOf('function refresh()'), ui.indexOf('function save('));
  assert.doesNotMatch(refresh, /setGrant\(|setChosen\(|setHistory\(undefined\)|reset\(/);
  assert.match(refresh, /setStale\(true\)/);
  assert.match(ui, /file.session_id.*file.id.*file.sha256/);
  assert.match(ui, /checked=\{chosen.includes\(id\)\}/);
  assert.match(ui, /if \(!history \|\| locked \|\| missing\) return/);
  assert.match(ui, /移除未确认附件/);
});

test('unavailable token and file endpoints are distinct from empty lists and expired grants', () => {
  assert.match(ui, /tokens.status === 'rejected' \? '连接列表读取失败/);
  assert.match(ui, /!tokens.value.allowed/);
  assert.match(ui, /!item.revoked.*expires_at \* 1000 > Date.now\(\)/);
  assert.match(ui, /item.scopes.includes\('rwb.data.configured'\)/);
  assert.match(ui, /action === 'assign'\) checkGrant\(\)/);
  assert.match(ui, /checkGrant\(\);\s+if \(selected.length/);
  assert.match(ui, /fileError \? '附件版本未确认' : '原版本不可用'/);
});

test('both forms are named and required errors use the shared Field semantics', () => {
  assert.equal(ui.match(/<form [^>]*aria-label=/g)?.length, 2);
  assert.equal(ui.match(/<RequiredText /g)?.length, 4);
  assert.match(ui, /<Field label=\{label\} required error=\{error\}/);
  assert.match(ui, /onInvalid: .*setError/);
  assert.match(ui, /setCustomValidity\(filled \? '' : message\)/);
  assert.doesNotMatch(readFileSync(new URL('project-tasks.css', src), 'utf8'), /[0-9]px/);
});

test('FinGPT terminal exposes external delegation for existing non-specialist sessions', () => {
  const workspace = readFileSync(new URL('FinGPTWorkspace.tsx', src), 'utf8');
  const terminal = workspace.slice(workspace.indexOf('<FinGPTTerminal '), workspace.indexOf('</FinGPTTerminal>'));
  assert.match(terminal, /props.sessionId && props.page !== 'specialist' && <ProjectTasks .*sessionId=\{props.sessionId\}/);
});
