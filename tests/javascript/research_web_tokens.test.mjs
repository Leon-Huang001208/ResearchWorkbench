import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('../../', import.meta.url));
const UI = fileURLToPath(new URL('../../app/research_web/ui/', import.meta.url));

test('token scale is defined and reachable from the shell', () => {
  const tokens = readFileSync(join(UI, 'tokens.css'), 'utf8');
  for (const group of ['--space-2:', '--radius-md:', '--text-sm:', '--duration-base:']) {
    assert.ok(tokens.includes(group), `tokens.css is missing ${group}`);
  }
  const html = readFileSync(join(UI, 'index.html'), 'utf8');
  const tokenAt = html.indexOf('/static/tokens.css');
  const stylesAt = html.indexOf('/static/styles.css');
  assert.ok(tokenAt > 0, 'index.html must link tokens.css');
  // Tokens define the scale, so they must be evaluated before component sheets.
  assert.ok(tokenAt < stylesAt, 'tokens.css must load before styles.css');
});

test('bare px stays inside the recorded budget', async () => {
  const debt = JSON.parse(readFileSync(join(UI, '.token-debt.json'), 'utf8'));
  const allowed = new Set(['0px', '1px', '2px', '3px']);
  let total = 0;
  for (const name of readdirSync(UI).filter(n => n.endsWith('.css') && n !== 'tokens.css')) {
    const css = readFileSync(join(UI, name), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
    let count = 0;
    for (const m of css.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)) {
      if (!allowed.has(m[0])) count++;
    }
    total += count;
    const budget = debt.barePx[name];
    assert.notEqual(budget, undefined, `${name} is new; use var(--space-*) instead of bare px`);
    assert.ok(count <= budget, `${name}: ${count} bare px exceeds budget ${budget}`);
  }
  assert.ok(total <= 30, `global bare px total ${total} must remain <= 30`);
  for (const zeroSheet of [
    'aihot.css',
    'asset-chart.css',
    'asset-layout.css',
    'asset-workspace.css',
    'conversation-navigation.css',
    'discovery.css',
    'hot-reader.css',
    'intel.css',
    'market.css',
    'module-navigation.css',
    'questionnaire.css',
  ]) {
    assert.equal(debt.barePx[zeroSheet], 0, `${zeroSheet} must remain at 0 bare px`);
  }
});

test('semantic colour roles are defined for status and direction', () => {
  const tokens = readFileSync(join(UI, 'tokens.css'), 'utf8');
  for (const role of [
    '--color-success:',
    '--color-warning:',
    '--color-danger:',
    '--color-info:',
    '--color-up:',
    '--color-down:',
    '--color-well:',
    '--shadow-md:',
  ]) {
    assert.ok(tokens.includes(role), `tokens.css is missing ${role}`);
  }
  // Direction must be independent of status: a red "up" market stays expressible.
  assert.notEqual(tokens.includes('--color-up: var(--color-danger)'), true);

  for (const glassToken of [
    '--glass-card:',
    '--glass-overlay:',
    '--glass-shadow:',
    '--glass-backdrop-wash:',
    '--glass-ease:',
    '--glass-spring:',
    '--glass-font-scale:',
    ":root[data-contrast='high']",
    ":root[data-font-scale='compact']",
    ":root[data-font-scale='large']",
    ":root[data-rail-mode='compact']",
  ]) {
    assert.ok(tokens.includes(glassToken), `tokens.css is missing ${glassToken}`);
  }
});

test('bare colour stays inside the recorded budget', async () => {
  const debt = JSON.parse(readFileSync(join(UI, '.token-debt.json'), 'utf8'));
  for (const name of readdirSync(UI).filter(n => n.endsWith('.css') && n !== 'tokens.css')) {
    const css = readFileSync(join(UI, name), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
    let count = 0;
    for (const block of css.matchAll(/\{([^{}]*)\}/g)) {
      for (const decl of block[1].split(';')) {
        if (/^\s*--[a-z0-9-]+\s*:/.test(decl)) continue;
        if (/var\(/.test(decl)) continue;
        const hits = decl.match(/#[0-9a-fA-F]{3,8}\b/g);
        if (hits) count += hits.length;
      }
    }
    const budget = debt.bareColor[name];
    assert.notEqual(budget, undefined, `${name} is new; use a var(--color-*) role`);
    assert.ok(count <= budget, `${name}: ${count} bare colours exceeds budget ${budget}`);
  }
});

test('UI_STANDARDS.md referenced paths and tokens stay in sync with source', () => {
  const standardsPath = join(ROOT, 'UI_STANDARDS.md');
  assert.ok(existsSync(standardsPath), 'UI_STANDARDS.md must exist at repository root');
  const doc = readFileSync(standardsPath, 'utf8');

  const pathMatches = new Set();
  for (const match of doc.matchAll(/`((?:app|docs|scripts|tests)\/[A-Za-z0-9_./-]+)`/g)) {
    const rel = match[1];
    if (!rel.includes('*')) pathMatches.add(rel);
  }
  const GENERATED_BUILD_PATHS = new Set(['app/research_web/ui/shell-dist/']);
  assert.ok(pathMatches.size >= 15, 'UI_STANDARDS.md should reference concrete source paths');
  const missingPaths = [...pathMatches].filter(
    (rel) => !GENERATED_BUILD_PATHS.has(rel) && !existsSync(join(ROOT, rel)),
  );
  assert.deepEqual(missingPaths, [], `UI_STANDARDS.md references missing paths: ${missingPaths.join(', ')}`);

  const tokenCorpus = [
    'app/research_web/ui/tokens.css',
    'app/research_web/ui/appearance.css',
    'app/research_web/ui/styles.css',
    'app/research_web/ui/theme.js',
    'app/research_web/ui_frontend/src/styles/shell.css',
    'app/research_web/ui_frontend/src/styles/workspace-polish.css',
  ]
    .map((rel) => readFileSync(join(ROOT, rel), 'utf8'))
    .join('\n');

  const tokenMatches = new Set();
  for (const match of doc.matchAll(/`(--[a-z0-9-]+)`/g)) {
    tokenMatches.add(match[1]);
  }
  assert.ok(tokenMatches.size >= 50, 'UI_STANDARDS.md should document real CSS tokens');
  const missingTokens = [...tokenMatches].filter(
    (token) =>
      !tokenCorpus.includes(`${token}:`) &&
      !tokenCorpus.includes(`'${token}'`) &&
      !tokenCorpus.includes(`"${token}"`),
  );
  assert.deepEqual(missingTokens, [], `UI_STANDARDS.md references undefined tokens: ${missingTokens.join(', ')}`);
});
