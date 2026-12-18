import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const css = (path) => readFileSync(new URL(`../../app/research_web/${path}`, import.meta.url), 'utf8');
const shell = css('ui_frontend/src/styles/shell.css');
const dock = css('ui/asset-workspace.css');

function rule(source, selector) {
  const start = source.indexOf(`${selector} {`);
  assert.notEqual(start, -1, selector);
  return source.slice(start, source.indexOf('}', start));
}

const z = (block) => Number(block.match(/z-index:\s*(\d+)/)?.[1]);

test('command palette raises its topbar stacking context above the landing hero and dock', () => {
  const modal = z(rule(shell, '.topbar:has(> .rwb-cmdk-backdrop)'));
  const landing = css('ui_frontend/src/styles/batch4-research-depth.css');
  assert.ok(modal > z(rule(landing, '.asset-landing-hero')));
  const quick = z(rule(dock, '.rwb-global-quick-search:has(.rwb-gqs-popup.is-open)'));
  const floatingButton = z(rule(shell, '.rwb-harness-bridge'));
  assert.ok(modal > quick && quick > floatingButton);
  assert.ok(floatingButton > z(rule(dock, '.rwb-global-quick-search')));
});

test('expanded watchlist menu clears the F9 content layer', () => {
  const react = css('ui_frontend/src/styles/asset-f9.css');
  const layout = css('ui/asset-layout.css');
  const menuBar = rule(react, '.rwb-asset-pinned-bar.is-inline-flow:has(.rwb-f9-star-pop)');
  assert.ok(z(menuBar) > z(rule(layout, '.rwb-f9-layer')));
});

test('quick search history and results use an opaque theme surface', () => {
  assert.match(rule(dock, '.rwb-gqs-popup'), /background: var\(--surface\);/);
});

test('dock refresh stays borderless and neutral during hover, press and spin', () => {
  const base = rule(dock, '.rwb-dock-refresh');
  assert.match(base, /border: 0;/);
  assert.match(base, /background: transparent;/);
  assert.match(rule(dock, '.rwb-dock-refresh:hover'), /background: var\(--hover\);/);
  assert.match(rule(dock, '.rwb-dock-refresh:focus-visible'), /outline: 2px solid/);
  assert.match(rule(dock, '.rwb-dock-refresh.is-spinning .rwb-dock-refresh-icon'), /animation: rwbDockSpin/);
  for (const block of dock.matchAll(/\.rwb-dock-refresh[^{]*\{[^}]*\}/g)) {
    assert.doesNotMatch(block[0], /var\(--accent\)/);
  }
});
