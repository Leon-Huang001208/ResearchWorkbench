import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

const root = new URL('../../', import.meta.url);
const read = (relPath) => fs.readFileSync(new URL(relPath, root), 'utf8');

const calendarTsx = () => {
  const parts = [read('app/research_web/ui_frontend/src/IntelCalendarWorkspace.tsx')];
  const subDir = new URL('app/research_web/ui_frontend/src/intel/calendar/', root);
  if (fs.existsSync(subDir)) {
    for (const entry of fs.readdirSync(subDir).sort()) {
      if (entry.endsWith('.ts') || entry.endsWith('.tsx')) {
        parts.push(read(`app/research_web/ui_frontend/src/intel/calendar/${entry}`));
      }
    }
  }
  return parts.join('\n');
};
const calendarCss = () => read('app/research_web/ui_frontend/src/styles/intel-calendar.css');

test('1. Replaces old Harness 预演 (rwb:harness-open) with FinGPT 预演 and adds 入逻辑库', () => {
  const tsx = calendarTsx();
  assert.equal(tsx.includes('rwb:harness-open'), false, 'Calendar must remove all rwb:harness-open dispatches');
  assert.equal(tsx.includes('Harness 预演'), false, 'Calendar must replace old Harness 预演 button label');

  assert.match(tsx, /import\s+\{\s*handoffToFinGPT,\s*handoffToLogicIntake\s*\}\s+from\s+'\.\/intel\/intel-handoffs'/);
  assert.match(tsx, /data-cal-action="fingpt"[\s\S]*?FinGPT 预演/);
  assert.match(tsx, /data-cal-action="logic-intake"[\s\S]*?入逻辑库/);
  assert.match(tsx, /handoffToFinGPT\(\{/);
  const logicIntakeCall = tsx.match(/handoffToLogicIntake\(\{[\s\S]*?\}\);/)?.[0] || '';
  assert.ok(logicIntakeCall.includes('source_label:'), 'handoffToLogicIntake must pass source_label');
  assert.ok(logicIntakeCall.includes('doc_date: item.date'), 'handoffToLogicIntake must pass doc_date');
  assert.ok(logicIntakeCall.includes('target_symbol:'), 'handoffToLogicIntake must pass target_symbol');
});

test('2. Strategy Holding (持仓) high-priority badges appear before 自选 across week bar, day cards, rows, and 60-day countdown', () => {
  const tsx = calendarTsx();
  assert.match(tsx, /data-cal-summary="holding"[\s\S]*?持仓 \{feed\?\.summary\.week_holding\}/);
  assert.match(tsx, /holdingCnt > 0 \? <span className="is-hold">持仓 \{holdingCnt\}<\/span>/);
  assert.match(tsx, /data-cal-toggle="portfolio"[\s\S]*?持仓\/自选/);
  assert.match(tsx, /!item\.is_holding && !item\.is_watchlist && !isBookmarked\(item\)/);

  const holdIdx = tsx.indexOf('data-cal-badge="holding"');
  const logicIdx = tsx.indexOf('data-cal-badge="logic-node"');
  const wlIdx = tsx.indexOf('data-cal-badge="watchlist"');
  assert.ok(holdIdx > 0 && logicIdx > holdIdx && wlIdx > logicIdx, 'Row badges must order 持仓 > 逻辑节点 > 自选');

  assert.match(tsx, /data-cal-countdown-badge="holding"[\s\S]*?持仓/);
  assert.match(tsx, /function itemPriorityRank\(/);
});

test('3. Logic OS Verification Node (逻辑节点) displays badge and jumps to theme or entities', () => {
  const tsx = calendarTsx();
  assert.match(tsx, /data-cal-badge="logic-node"[\s\S]*?逻辑节点/);
  assert.match(tsx, /data-cal-logic-jump="true"/);
  assert.match(tsx, /href=\{`#\/frameworks\/themes\?theme=\$\{encodeURIComponent\(selectedItem\.logic_theme_slug\)\}`\}/);
  assert.match(tsx, /href="#\/frameworks\/entities"/);
  assert.equal(tsx.includes('#/intel/hot?theme='), false);
});

test('4. One-click 推送 7 日日程 opens GlassModal with dry_run preview, channel selection, and explicit X-Research-User-Action send', () => {
  const tsx = calendarTsx();
  assert.match(tsx, /data-cal-push-open="true"[\s\S]*?推送 7 日日程/);
  assert.match(tsx, /<GlassModal[\s\S]*?title="推送未来 7 日日程"[\s\S]*?className="rwb-cal2-push-modal"/);
  assert.match(tsx, /data-cal-push-subtitle="true"[\s\S]*?\{pushPreview\.title\}/);
  assert.match(tsx, /\/api\/research\/events\/calendar-push/);
  assert.match(tsx, /dry_run:\s*true,\s*days:\s*7/);
  assert.match(tsx, /dry_run:\s*false,\s*days:\s*7/);
  assert.match(tsx, /'X-Research-User-Action':\s*'\?1'/);
  assert.match(tsx, /<SafeMarkdown content=\{pushPreview\.markdown\}/);
  assert.match(tsx, /data-cal-push-confirm="true"/);
  assert.match(tsx, /当前暂无已启用的通知渠道/);
});

test('5. Surfaces and filters market-mechanics key days, central bank/liquidity, Logic OS nodes, and southbound holidays', () => {
  const tsx = calendarTsx();
  assert.match(tsx, /\{\s*value:\s*'央行与流动性',\s*label:\s*'央行与流动性'\s*\}/);
  assert.match(tsx, /\{\s*value:\s*'宏观数据',\s*label:\s*'宏观数据'\s*\}/);
  assert.match(tsx, /\{\s*value:\s*'交易机制',\s*label:\s*'交易机制'\s*\}/);
  assert.match(tsx, /\{\s*value:\s*'逻辑验证',\s*label:\s*'逻辑节点'\s*\}/);
  assert.match(tsx, /\{\s*value:\s*'指数调样',\s*label:\s*'指数调样'\s*\}/);
  assert.match(tsx, /\{\s*value:\s*'南向休市',\s*label:\s*'南向休市'\s*\}/);
});

test('6. Macro event detail drawer renders pure-SVG 6-period trend mini-chart with zero bare #hex', () => {
  const tsx = calendarTsx();
  assert.match(tsx, /\/api\/research\/events\/calendar-macro-trend\?/);
  assert.match(tsx, /data-cal-macro-trend="true"/);
  assert.match(tsx, /className="rwb-cal2-trend-svg"/);
  assert.match(tsx, /stroke="var\(--text\)"/);
  assert.match(tsx, /stroke="var\(--line\)"/);
  assert.match(tsx, /selectedItem\.category === 'macro' && macroTrend\?\.available/);

  // Zero bare #hex inside TSX SVG/styling
  const hexInTsx = [...tsx.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(hexInTsx, [], `IntelCalendarWorkspace.tsx must not contain bare #hex colors: ${hexInTsx.join(', ')}`);
});

test('7. Detail drawer fetches up to 3 related 48h flashes and links to #/intel/search?q=...', () => {
  const tsx = calendarTsx();
  assert.match(tsx, /\/api\/research\/events\/calendar-related-news\?/);
  assert.match(tsx, /data-cal-related-news="true"/);
  assert.match(tsx, /data-cal-research-link="true"[\s\S]*?查相关研报\/纪要 ↗/);
  assert.match(tsx, /return `#\/intel\/search\?\$\{params\.toString\(\)\}`;/);
  assert.match(tsx, /sanitizeHref\(flash\.url \|\| undefined\)/);
  assert.equal(tsx.includes('dangerouslySetInnerHTML'), false, 'Calendar must never use dangerouslySetInnerHTML');
});

test('8. intel-calendar.css strictly enforces UI_STANDARDS: 0 bare px > 3, 0 bare #hex, 0 colored left bars, font-family inherit on buttons', () => {
  const cssRaw = calendarCss();
  const css = cssRaw.replace(/\/\*[\s\S]*?\*\//g, '');

  const barePx = [...css.matchAll(/(?<![-\w.#])(\d+(?:\.\d+)?)px\b/g)]
    .map((m) => Number(m[1]))
    .filter((v) => v > 3);
  assert.deepEqual(barePx, [], `intel-calendar.css must have 0 bare px > 3, found: ${barePx.join(', ')}`);

  const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `intel-calendar.css must have 0 bare #hex colors, found: ${bareHex.join(', ')}`);

  assert.equal(/border-left\s*:/.test(css), false, 'intel-calendar.css must not use colored left accent bars');
  assert.match(css, /\.rwb-cal2-root button[\s\S]*?font-family:\s*inherit;/);
  assert.match(css, /font-family:\s*var\(--font-num\);/);
  assert.match(css, /font-variant-numeric:\s*tabular-nums;/);
  assert.match(calendarTsx(), /import\s+'\.\/styles\/intel-calendar\.css';/);
});
