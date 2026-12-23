import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';

import { fileURLToPath } from 'node:url';

const UI_DIR = fileURLToPath(new URL('../../app/research_web/ui/', import.meta.url));

test('appearance.css defines the single global base-select standard matching .rwb-sp-dropdown', () => {
  const css = readFileSync(join(UI_DIR, 'appearance.css'), 'utf8');
  assert.match(css, /@supports\s*\(\s*appearance:\s*base-select\s*\)/);
  assert.match(css, /select:where\(:not\(\[multiple\]\):not\(\[size\]\):not\(\.rwb-sr-only\)\)/);
  assert.match(css, /::picker-icon[\s\S]*?content:\s*''/);
  assert.match(css, /::picker-icon[\s\S]*?mask:\s*url\(/);
  assert.match(css, /:open::picker-icon[\s\S]*?transform:\s*rotate\(180deg\)/);
  assert.match(css, /::picker\(select\)[\s\S]*?appearance:\s*base-select/);
  assert.match(css, /option::checkmark[\s\S]*?display:\s*none/);
  assert.match(css, /option:checked[\s\S]*?background:\s*var\(--hover\)/);
  assert.match(css, /option:checked[\s\S]*?font-weight:\s*600/);
});

test('no component stylesheet under ui/ re-introduces ad-hoc base-select pickers or visible option checkmarks', () => {
  const cssFiles = readdirSync(UI_DIR).filter((name) => name.endsWith('.css') && name !== 'appearance.css');
  for (const name of cssFiles) {
    const content = readFileSync(join(UI_DIR, name), 'utf8');
    assert.doesNotMatch(
      content,
      /appearance:\s*base-select/,
      `${name} must inherit the unified dropdown standard from appearance.css instead of defining its own base-select`,
    );
    assert.doesNotMatch(
      content,
      /::picker\(select\)|::picker-icon|::checkmark/,
      `${name} must not override dropdown picker/checkmark primitives defined in appearance.css`,
    );
  }
});

test('asset chart adjustment select only customizes compact toolbar dimensions without breaking unified dropdown frame', () => {
  const chartCss = readFileSync(join(UI_DIR, 'asset-chart.css'), 'utf8');
  const layoutCss = readFileSync(join(UI_DIR, 'asset-layout.css'), 'utf8');
  assert.doesNotMatch(chartCss, /\.asset-chart-adjustment\s*\{[^}]*background:\s*transparent/);
  assert.doesNotMatch(layoutCss, /\.asset-chart-adjustment\s*\{[^}]*border-color:\s*transparent/);
  assert.match(layoutCss, /#app \.app-shell #main \.asset-market-terminal select\.asset-chart-adjustment/);
});

test('appearance.css unifies active states, form inputs, checkboxes, and asset dialogs with semantic tokens', () => {
  const css = readFileSync(join(UI_DIR, 'appearance.css'), 'utf8');
  assert.match(css, /\.rwb-button\[aria-pressed='true'\]/);
  assert.match(css, /\.rwb-segments input:checked \+ span/);
  assert.match(css, /input\[type='checkbox'\]:where\(:not\(\[role='switch'\]\):not\(\.rwb-sr-only\):not\(\.sr-only\)\)/);
  assert.match(css, /accent-color:\s*var\(--accent\)/);
  assert.match(css, /dialog\.asset-chip-settings,\s*\ndialog\.asset-indicator-dialog/);
});

test('appearance.css unifies button variants and 2-tier tabs standard across workspaces', () => {
  const css = readFileSync(join(UI_DIR, 'appearance.css'), 'utf8');
  assert.match(css, /5\. Unified Button System/);
  assert.match(css, /\.rwb-button\[data-variant='primary'\]/);
  assert.match(css, /\.rwb-button\[data-variant='ghost'\]/);
  assert.match(css, /\.rwb-button\[data-variant='danger'\]/);
  assert.match(css, /\.rwb-button\[data-size='sm'\]/);
  assert.match(css, /6\. Unified 2-Tier Tabs Standard/);
  assert.match(css, /\.intel-tabs,\s*\n\s*\.hot-tabs,\s*\n\s*\.workbench-tabs/);
  assert.match(css, /Tier 2: In-card \/ drawer underline tabs/);
});

test('appearance.css unifies disclosures, scrollbars, glass drawers, badges, notices, and data tables', () => {
  const css = readFileSync(join(UI_DIR, 'appearance.css'), 'utf8');
  assert.match(css, /7\. Unified Collapsible Disclosures/);
  assert.match(css, /summary::-webkit-details-marker/);
  assert.match(css, /8\. Unified Thin Scrollbars/);
  assert.match(css, /scrollbar-width:\s*thin/);
  assert.match(css, /9\. Unified Slide-out Glass Drawers/);
  assert.match(css, /10\. Unified Compact Pill Badges & Chips/);
  assert.match(css, /11\. Unified Notices & Status Banners/);
  assert.match(css, /12\. Unified Data Tables/);
  assert.match(css, /position:\s*sticky/);
});
