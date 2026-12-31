import assert from 'node:assert/strict';
import fs from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');
const UI_SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');
const SHELL_DIST_JS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.js');
const SHELL_DIST_CSS = path.join(ROOT, 'app/research_web/ui/shell-dist/shell.css');

const read = (relPath) => fs.readFileSync(path.join(ROOT, relPath), 'utf8');
const lineCount = (relPath) => read(relPath).split(/\r?\n/).length;

async function importStrippedTs(absPath) {
  const raw = fs.readFileSync(absPath, 'utf8').replace(/^\s*import\s+[\s\S]*?;\s*$/gm, '');
  const js = stripTypeScriptTypes(raw);
  const url = `data:text/javascript;base64,${Buffer.from(js, 'utf8').toString('base64')}`;
  return import(url);
}

test('Wave 6 Track C: all 5 TSX megafiles are <1,000L and phase3-intel.css is <500L', () => {
  const tsxTargets = [
    'app/research_web/ui_frontend/src/rsi/RsiBacktestPanel.tsx',
    'app/research_web/ui_frontend/src/rsi/RsiReproductionCompare.tsx',
    'app/research_web/ui_frontend/src/reports/ReportLibraryViews.tsx',
    'app/research_web/ui_frontend/src/AlphaDeskNewsCenter.tsx',
    'app/research_web/ui_frontend/src/FinGPTPlanOutlineCard.tsx',
  ];
  for (const rel of tsxTargets) {
    const count = lineCount(rel);
    assert.ok(count < 1000, `${rel} must be < 1,000 lines, got ${count}`);
  }
  const cssLines = lineCount('app/research_web/ui_frontend/src/styles/phase3-intel.css');
  assert.ok(cssLines < 500, `phase3-intel.css must be < 500 lines, got ${cssLines}`);
});

test('Wave 6 Track C: zero reverse imports from any *_parts/ directory back to parent module', () => {
  const pairs = [
    { dir: 'rsi/backtest_parts', forbidden: /from\s+['"]\.\.\/RsiBacktestPanel(?:\.tsx?)?['"]/ },
    { dir: 'rsi/repro_parts', forbidden: /from\s+['"]\.\.\/RsiReproductionCompare(?:\.tsx?)?['"]/ },
    { dir: 'reports/library_parts', forbidden: /from\s+['"]\.\.\/ReportLibraryViews(?:\.tsx?)?['"]/ },
    { dir: 'news_parts', forbidden: /from\s+['"]\.\.\/AlphaDeskNewsCenter(?:\.tsx?)?['"]/ },
    { dir: 'fingpt_plan_parts', forbidden: /from\s+['"]\.\.\/FinGPTPlanOutlineCard(?:\.tsx?)?['"]/ },
  ];

  for (const { dir, forbidden } of pairs) {
    const absDir = path.join(UI_SRC, dir);
    assert.ok(fs.existsSync(absDir), `Expected parts directory ${dir}`);
    const files = fs.readdirSync(absDir).filter((f) => /\.(ts|tsx)$/.test(f)).sort();
    assert.ok(files.length >= 2, `Expected modular files inside ${dir}, found ${files.length}`);
    for (const file of files) {
      const src = fs.readFileSync(path.join(absDir, file), 'utf8');
      assert.doesNotMatch(src, forbidden, `${dir}/${file} must not reverse-import its parent`);
      assert.doesNotMatch(src, /dangerouslySetInnerHTML/, `${dir}/${file} must not use dangerouslySetInnerHTML`);
      assert.doesNotMatch(src, /<svg\b/i, `${dir}/${file} must not embed raw inline <svg>`);
    }
  }
});

test('Wave 6 Track C: phase3-intel.css modular split imports valid intel_parts/*.css with strict 0 bare px > 3px and 0 bare hex', () => {
  const indexPath = path.join(UI_SRC, 'styles/phase3-intel.css');
  const indexCss = fs.readFileSync(indexPath, 'utf8');
  const imports = [...indexCss.matchAll(/@import\s+['"](\.\/intel_parts\/[^'"]+\.css)['"];/g)].map(
    (m) => m[1],
  );
  assert.ok(imports.length >= 6, `Expected >= 6 domain sub-sheets imported by phase3-intel.css, found ${imports.length}`);

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  const allSheets = ['phase3-intel.css', ...imports];
  for (const rel of allSheets) {
    const abs = path.join(UI_SRC, 'styles', rel);
    assert.ok(fs.existsSync(abs), `Imported sub-sheet must exist: ${rel}`);
    const uncommented = fs.readFileSync(abs, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
    const barePx = [...uncommented.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)]
      .map((m) => m[0])
      .filter((v) => !allowedPx.has(v));
    assert.deepEqual(barePx, [], `${rel} must have zero bare px > 3px`);
    const bareHex = [...uncommented.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
    assert.deepEqual(bareHex, [], `${rel} must have zero bare hex literals`);
  }
});

test('Wave 6 Track C: VirtualList is wired into Reports library views and AlphaDeskNewsCenter with FakeDOM-safe fallback', () => {
  const reportParts = [
    read('app/research_web/ui_frontend/src/reports/ReportLibraryViews.tsx'),
    read('app/research_web/ui_frontend/src/reports/library_parts/LocalReportsSection.tsx'),
    read('app/research_web/ui_frontend/src/reports/library_parts/TeamReportsSection.tsx'),
  ];
  for (const src of reportParts) {
    assert.match(src, /import\s+\{\s*VirtualList\s*\}\s+from\s+['"][.\/]+components\/VirtualList['"]/);
    assert.match(src, /<VirtualList\b/);
  }

  const newsFeedList = read('app/research_web/ui_frontend/src/news_parts/NewsFeedList.tsx');
  assert.match(newsFeedList, /import\s+\{\s*VirtualList\s*\}\s+from\s+['"]\.\.\/components\/VirtualList['"]/);
  assert.match(newsFeedList, /<VirtualList\b/);
  assert.match(newsFeedList, /typeof window !== 'undefined' && typeof document !== 'undefined'/);
});

test('Wave 6 Track C: Multi-Doc Compare selection helper (reports/library_parts/multiDocCompare.ts) enforces min/max bounds and builds copilot payload', async () => {
  const mod = await importStrippedTs(path.join(UI_SRC, 'reports/library_parts/multiDocCompare.ts'));
  assert.equal(mod.COPILOT_COMPARE_ENDPOINT, '/api/research/platform/copilot/compare');
  assert.equal(mod.MIN_COMPARE_DOCS, 2);
  assert.equal(mod.MAX_COMPARE_DOCS, 6);

  let selected = [];
  assert.equal(mod.canRunMultiDocCompare(selected), false);

  for (let i = 1; i <= 6; i += 1) {
    const res = mod.toggleCompareDocSelection(selected, {
      id: `doc-${i}`,
      title: `研报 ${i}`,
      source: 'team_report',
      summary: `观点 ${i}`,
      symbols: [`60051${i}.SH`],
    });
    assert.equal(res.limitReached, false);
    selected = res.next;
  }
  assert.equal(selected.length, 6);
  assert.equal(mod.canRunMultiDocCompare(selected), true);

  // 7th doc hits max cap cleanly
  const overflow = mod.toggleCompareDocSelection(selected, {
    id: 'doc-7',
    title: '研报 7',
    source: 'team_report',
  });
  assert.equal(overflow.limitReached, true);
  assert.equal(overflow.next.length, 6);

  // Toggling an already selected doc removes it
  const removed = mod.toggleCompareDocSelection(selected, selected[0]);
  assert.equal(removed.limitReached, false);
  assert.equal(removed.next.length, 5);

  const afterExplicitRemove = mod.removeCompareDocSelection(removed.next, 'doc-2');
  assert.equal(afterExplicitRemove.length, 4);

  const payload = mod.buildCopilotComparePayload(afterExplicitRemove.slice(0, 2));
  assert.equal(payload.documents.length, 2);
  assert.equal(payload.documents[0].id, 'doc-3');
  assert.deepEqual(payload.dimensions, [...mod.DEFAULT_COMPARE_DIMENSIONS]);

  const customPayload = mod.buildCopilotComparePayload(afterExplicitRemove.slice(0, 2), ['盈利预测', '风险']);
  assert.deepEqual(customPayload.dimensions, ['盈利预测', '风险']);

  assert.deepEqual(mod.clearCompareDocSelection(), []);
});

test('Wave 6 Track C: news_parts/newsBuckets.ts flattens grouped day dividers for VirtualList cleanly', async () => {
  const mod = await importStrippedTs(path.join(UI_SRC, 'news_parts/newsBuckets.ts'));
  const today = '2026-12-31';
  const yesterday = '2026-12-30';
  const ev1 = { id: 'e1', title: '今日快讯 1' };
  const ev2 = { id: 'e2', title: '昨日快讯 1' };

  const rows = mod.flattenNewsGroupsForVirtualList(
    [
      [today, [ev1]],
      [yesterday, [ev2]],
    ],
    today,
  );
  // First group matching today has no leading divider; second group gets a day divider
  assert.equal(rows.length, 3);
  assert.equal(rows[0].kind, 'event');
  assert.equal(rows[0].key, 'e1');
  assert.equal(rows[1].kind, 'divider');
  assert.match(rows[1].label, /2026-12-30/);
  assert.equal(rows[2].kind, 'event');
  assert.equal(rows[2].key, 'e2');
});

test('Wave 6 Track C: built shell-dist bundles modular splits, VirtualList markers & copilot compare endpoint', (t) => {
  if (!fs.existsSync(SHELL_DIST_JS) || !fs.existsSync(SHELL_DIST_CSS)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail(`shell-dist missing while RWB_REQUIRE_SHELL_DIST=1: ${SHELL_DIST_JS}`);
    }
    t.skip('shell-dist not built in pre-build unit lane');
    return;
  }

  let js = fs.readFileSync(SHELL_DIST_JS, 'utf8');
  const chunksDir = path.join(path.dirname(SHELL_DIST_JS), 'chunks');
  if (fs.existsSync(chunksDir)) {
    for (const file of fs.readdirSync(chunksDir).sort()) {
      if (file.endsWith('.js')) js += '\n' + fs.readFileSync(path.join(chunksDir, file), 'utf8');
    }
  }
  const css = fs.readFileSync(SHELL_DIST_CSS, 'utf8');
  assert.match(js, /\/api\/research\/platform\/copilot\/compare/);
  assert.match(js, /data-virtual-list/);
  assert.match(js, /多研报对比矩阵/);
  assert.match(css, /\.rwb-intel-search-history/);
  assert.match(css, /\.rwb-res-docqa-panel/);
});
