import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');

const TSX_PATH = path.join(ROOT, 'app/research_web/ui_frontend/src/rsi600/Rsi600MatrixPanel.tsx');
const CSS_PATH = path.join(ROOT, 'app/research_web/ui_frontend/src/styles/rsi600-matrix.css');

test('Track B4 UI: Rsi600MatrixPanel.tsx exports named & default component and adheres to V3 rules', () => {
  assert.ok(fs.existsSync(TSX_PATH), 'Rsi600MatrixPanel.tsx must exist');
  const src = fs.readFileSync(TSX_PATH, 'utf8');

  // Named + default export for React.lazy
  assert.match(src, /export\s+function\s+Rsi600MatrixPanel\b/);
  assert.match(src, /export\s+default\s+Rsi600MatrixPanel\s*;/);

  // Consumes required API endpoints
  assert.match(src, /\/api\/research\/rsi-matrix\/audit/);
  assert.match(src, /\/api\/research\/rsi-matrix\/questions/);

  // Required editorial sections & 4 KPI labels
  assert.match(src, /600 项产品决定实时追溯矩阵/);
  assert.match(src, /决定总数/);
  assert.match(src, /已实装板块/);
  assert.match(src, /已贯通决定/);
  assert.match(src, /边界护栏项/);
  assert.match(src, /诚实运行边界与非自动化范围声明/);

  // Table headers for Q1–Q600 ledger
  for (const col of ['编号', '主题', '选择', '需求含义', '对应模块', '实时状态']) {
    assert.ok(src.includes(col), `Expected ledger table column header: ${col}`);
  }

  // Strict V3 anti-pattern checks
  assert.doesNotMatch(src, /<GlassCard\b/, 'Must not wrap in boxy <GlassCard>');
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/, 'Must not use dangerouslySetInnerHTML');
  assert.doesNotMatch(src, /\binnerHTML\b/, 'Must not use innerHTML');
  assert.doesNotMatch(src, /<svg\b/i, 'Must not embed raw inline <svg> (use ShellIcon)');
  assert.doesNotMatch(src, /window\.confirm\s*\(/, 'Must not call window.confirm');
  assert.doesNotMatch(src, /#[0-9a-fA-F]{3,8}\b/, 'Must not hardcode hex colors in TSX');
});

test('Track B4 CSS: rsi600-matrix.css enforces zero bare px > 3px, zero bare colors, zero pills/dots, and dual reduced-motion', () => {
  assert.ok(fs.existsSync(CSS_PATH), 'rsi600-matrix.css must exist');
  const raw = fs.readFileSync(CSS_PATH, 'utf8');
  const uncommented = raw.replace(/\/\*[\s\S]*?\*\//g, '');

  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  const barePx = [...uncommented.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)]
    .map(m => m[0])
    .filter(v => !allowedPx.has(v));
  assert.deepEqual(barePx, [], `rsi600-matrix.css must have 0 bare px > 3px, found: ${barePx.join(', ')}`);

  const bareHex = [...uncommented.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map(m => m[0]);
  assert.deepEqual(bareHex, [], `rsi600-matrix.css must have 0 bare hex literals, found: ${bareHex.join(', ')}`);

  const bareRgb = [...uncommented.matchAll(/\brgba?\s*\(/gi)].map(m => m[0]);
  assert.deepEqual(bareRgb, [], `rsi600-matrix.css must have 0 bare rgb/rgba literals`);

  // Zero pills or circular dots
  assert.doesNotMatch(uncommented, /999px/, 'Must not use 999px pill radius');
  assert.doesNotMatch(uncommented, /--radius-pill/, 'Must not use --radius-pill');
  assert.doesNotMatch(uncommented, /border-radius\s*:\s*50%/i, 'Must not use 50% circular dots');

  // Numeric alignment tokens
  assert.match(uncommented, /tabular-nums/);
  assert.match(uncommented, /var\(--font-num\)/);

  // Dual reduced-motion guards
  assert.match(uncommented, /@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)/);
  assert.match(uncommented, /:root\[data-motion='reduced'\]/);
});
