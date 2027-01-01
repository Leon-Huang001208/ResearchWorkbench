import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');

const TSX_PATH = path.join(
  ROOT,
  'app/research_web/ui_frontend/src/vibe/VibeWorkspaceSplitPane.tsx',
);
const CSS_PATH = path.join(
  ROOT,
  'app/research_web/ui_frontend/src/styles/vibe-workspace.css',
);

const tsx = fs.readFileSync(TSX_PATH, 'utf8');
const css = fs.readFileSync(CSS_PATH, 'utf8');
const cssNoComments = css.replace(/\/\*[\s\S]*?\*\//g, '');

test('VibeWorkspaceSplitPane exports both named and default component', () => {
  assert.match(tsx, /export\s+function\s+VibeWorkspaceSplitPane\b/);
  assert.match(tsx, /export\s+default\s+VibeWorkspaceSplitPane\s*;/);
});

test('VibeWorkspaceSplitPane enforces sandboxed iframe preview and zero unsafe HTML injection', () => {
  assert.doesNotMatch(tsx, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(tsx, /\binnerHTML\b/);
  assert.doesNotMatch(tsx, /<GlassCard\b/);
  assert.doesNotMatch(tsx, /<svg\b/i);
  assert.match(
    tsx,
    /<iframe[\s\S]*?sandbox="allow-scripts"[\s\S]*?srcDoc=\{dashboardHtml\}[\s\S]*?title=/,
  );
});

test('vibe-workspace.css enforces V3 zero-debt token discipline and LangAlpha edge-selection', () => {
  // Zero capsule radii or decorative dots
  assert.doesNotMatch(css, /999px/);
  assert.doesNotMatch(css, /--radius-pill/);
  assert.doesNotMatch(css, /border-radius\s*:\s*50%/);

  // Zero bare px > 3px
  const allowedPx = new Set(['0px', '1px', '2px', '3px']);
  const barePx = [...cssNoComments.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)]
    .map((m) => m[0])
    .filter((v) => !allowedPx.has(v));
  assert.deepEqual(barePx, [], 'vibe-workspace.css must contain zero bare px > 3px');

  // Zero bare hex / rgb / rgba color literals
  const bareHex = [...cssNoComments.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], 'vibe-workspace.css must contain zero bare hex literals');
  assert.doesNotMatch(cssNoComments, /\brgba?\s*\(/i);

  // LangAlpha border-first active selection tokens
  assert.match(css, /var\(--color-text-primary,\s*var\(--text\)\)/);
  assert.match(css, /var\(--color-border-strong,\s*var\(--control-line\)\)/);

  // Dual reduced-motion guardrails
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /:root\[data-motion='reduced'\]/);
});

test('VibeWorkspaceSplitPane wires split-pane structure, subagent steering, tabs, and API endpoints', () => {
  // Top quiet workspace switcher bar
  assert.match(tsx, /当前工作区/);
  assert.match(tsx, /\+ 新建工作区/);
  assert.match(tsx, /生成交互仪表盘 \/html-report/);

  // Left column: parallel subagent cards & thesis/invalidation editor
  assert.match(tsx, /角色：/);
  assert.match(tsx, /状态：/);
  assert.match(tsx, /工具调用/);
  assert.match(tsx, /Token/);
  assert.match(tsx, /中途插话纠偏/);
  assert.match(tsx, /论点失效红线/);

  // Right column: pure-text underline tabs
  assert.match(tsx, /交互仪表盘/);
  assert.match(tsx, /工作区文件/);
  assert.match(tsx, /按需技能路由/);

  // API endpoints
  assert.match(tsx, /\/api\/research\/vibe-workspace/);
  assert.match(tsx, /\/subagents\/\$\{encodeURIComponent\(runId\)\}\/steer/);
  assert.match(tsx, /\/html-report/);
  assert.match(tsx, /\/skills\/route/);
});
