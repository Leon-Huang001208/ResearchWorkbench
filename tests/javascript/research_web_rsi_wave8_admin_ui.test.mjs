import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { stripTypeScriptTypes } from 'node:module';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, '../..');
const UI_SRC = path.join(ROOT, 'app/research_web/ui_frontend/src');
const DRAWER_TSX = path.join(UI_SRC, 'rsi/RsiAdminGrantDrawer.tsx');
const DRAWER_CSS = path.join(UI_SRC, 'styles/rsi-admin-drawer.css');
const ICONS_TSX = path.join(UI_SRC, 'icons.tsx');
const SHELL_DIST = path.join(ROOT, 'app/research_web/ui/shell-dist');

async function loadPureHelpers(filePath, componentMarker) {
  const raw = fs.readFileSync(filePath, 'utf-8');
  const cut = raw.indexOf(componentMarker);
  assert.ok(cut > 0, `Could not locate component marker ${componentMarker} in ${filePath}`);
  const headerless = raw
    .slice(0, cut)
    .replace(/^\s*import\s+[\s\S]*?;\s*$/gm, '');
  const jsCode = stripTypeScriptTypes(headerless);
  const url = `data:text/javascript;base64,${Buffer.from(jsCode, 'utf-8').toString('base64')}`;
  return import(url);
}

test('Wave 8 rsi-admin-drawer.css enforces V3 token guardrails: 0 bare hex/rgba, 0 bare px > 3px, 0 decorative dots & reduced motion', () => {
  const css = fs.readFileSync(DRAWER_CSS, 'utf-8');
  const uncommented = css.replace(/\/\*[\s\S]*?\*\//g, '');

  assert.doesNotMatch(uncommented, /#[0-9a-fA-F]{3,8}\b/, 'Zero bare hex colors allowed');
  assert.doesNotMatch(uncommented, /\brgba?\s*\(/i, 'Zero bare rgb/rgba colors allowed');

  const pxMatches = [...uncommented.matchAll(/(?<![-\w.#])(\d*\.?\d+)px\b/g)].map((m) => Number(m[1]));
  for (const val of pxMatches) {
    assert.ok(val <= 3, `Disallowed bare pixel value ${val}px in rsi-admin-drawer.css`);
  }

  // Zero decorative dots, zero boxy color-well or tinted badge/card fills
  assert.doesNotMatch(uncommented, /border-radius:\s*50%/);
  assert.doesNotMatch(uncommented, /background:\s*var\(--color-well\)/);
  assert.doesNotMatch(uncommented, /background:\s*var\(--color-success-bg\)/);
  assert.doesNotMatch(uncommented, /background:\s*var\(--color-warning-bg\)/);
  assert.doesNotMatch(uncommented, /background:\s*var\(--color-danger-bg\)/);

  // Tabular numerals & dual reduced-motion + touch/no-hover accessibility
  assert.match(uncommented, /font-family:\s*var\(--font-num\)/);
  assert.match(uncommented, /font-variant-numeric:\s*tabular-nums/);
  assert.match(uncommented, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(uncommented, /:root\[data-motion='reduced'\]/);
  assert.match(uncommented, /@media\s*\(pointer:\s*coarse\)/);
  assert.match(uncommented, /@media\s*\(hover:\s*none\)/);
});

test('Wave 8 RsiAdminGrantDrawer.tsx satisfies V3 icon, contract, copy & hooks hygiene standards', () => {
  const src = fs.readFileSync(DRAWER_TSX, 'utf-8');
  const iconsSrc = fs.readFileSync(ICONS_TSX, 'utf-8');

  assert.match(src, /import\s+'\.\.\/styles\/rsi-admin-drawer\.css'/);
  assert.doesNotMatch(src, /<svg\b/i, 'Zero inline <svg> allowed');
  assert.doesNotMatch(src, /dangerouslySetInnerHTML/);
  assert.doesNotMatch(src, /\bwindow\.(confirm|alert|prompt)\b/);

  // Every ShellIcon name used in RsiAdminGrantDrawer must be registered in icons.tsx
  const iconNames = [...src.matchAll(/<ShellIcon\s+name="([^"]+)"/g)].map((m) => m[1]);
  assert.ok(iconNames.length >= 3, 'Expected ShellIcon usage for permission & section headers');
  for (const name of iconNames) {
    assert.match(
      iconsSrc,
      new RegExp(`\\b${name}\\s*:`),
      `ShellIcon "${name}" must exist in icons.tsx`,
    );
  }

  // Required props contract for integrator mount
  assert.match(src, /open:\s*boolean/);
  assert.match(src, /onClose:\s*\(\)\s*=>\s*void/);
  assert.match(src, /currentMarket\?:\s*string/);
  assert.match(src, /onChanged\?:\s*\(\)\s*=>\s*void/);
  assert.match(src, /fetcher\?:\s*RsiAdminFetcher/);

  // Required two borderless V3 sections & controls
  assert.match(src, /AI 研报解读授权/);
  assert.match(src, /授权 AGY Neon（builtin-agy）/);
  assert.match(src, /撤权/);
  assert.match(src, /月度数据源绑定/);
  assert.match(src, /绑定到当前账号/);
  assert.match(src, /解绑/);
  assert.match(src, /仅管理员可配置研报解读授权与月度数据绑定/);
  assert.match(src, /data-tooltip=/);

  // API endpoints contract
  assert.match(src, /\/rsi-admin\/grants/);
  assert.match(src, /\/rsi-admin\/grants\/extraction/);
  assert.match(src, /\/rsi-admin\/grants\/data-binding/);

  // Hooks hygiene: all React hooks precede first return statement
  const compStart = src.indexOf('export function RsiAdminGrantDrawer(');
  assert.ok(compStart > 0);
  const compBody = src.slice(compStart);
  const firstReturn = compBody.indexOf('return (');
  assert.ok(firstReturn > 0);
  const afterReturn = compBody.slice(firstReturn);
  assert.doesNotMatch(afterReturn, /\buse(Memo|State|Effect|Callback|Ref)\s*\(/);
});

test('Wave 8 RsiAdminGrantDrawer pure helpers (summarizeStoreMarkets, formatGrantRecipientLabel, isAdminDeniedError, normalizeLimitCents)', async () => {
  const mod = await loadPureHelpers(DRAWER_TSX, 'export function RsiAdminGrantDrawer(');

  // formatGrantRecipientLabel
  assert.equal(mod.formatGrantRecipientLabel('harness://builtin-agy'), 'AGY Neon（builtin-agy）');
  assert.equal(mod.formatGrantRecipientLabel('harness://builtin-claude'), 'Claude Code（builtin-claude）');
  assert.equal(mod.formatGrantRecipientLabel('harness://builtin-codex'), 'Codex（builtin-codex）');
  assert.equal(mod.formatGrantRecipientLabel('harness://custom-runner'), '本地 Harness（custom-runner）');
  assert.equal(mod.formatGrantRecipientLabel(''), '--');
  assert.equal(mod.formatGrantRecipientLabel(null), '--');

  // isAdminDeniedError
  assert.equal(mod.isAdminDeniedError({ status: 403 }), true);
  assert.equal(mod.isAdminDeniedError({ status: 401 }), true);
  assert.equal(mod.isAdminDeniedError({ code: 'administrator_required' }), true);
  assert.equal(mod.isAdminDeniedError({ code: 'draft_identity_required' }), true);
  assert.equal(mod.isAdminDeniedError({ status: 422, code: 'invalid_grant' }), false);
  assert.equal(mod.isAdminDeniedError({ status: 500 }), false);
  assert.equal(mod.isAdminDeniedError(null), false);

  // normalizeLimitCents
  assert.equal(mod.normalizeLimitCents('100'), 100);
  assert.equal(mod.normalizeLimitCents(1), 1);
  assert.equal(mod.normalizeLimitCents(100000), 100000);
  assert.equal(mod.normalizeLimitCents(0), null);
  assert.equal(mod.normalizeLimitCents(100001), null);
  assert.equal(mod.normalizeLimitCents('12.5'), null);
  assert.equal(mod.normalizeLimitCents('abc'), null);

  // summarizeStoreMarkets
  assert.deepEqual(mod.summarizeStoreMarkets(null), []);
  assert.deepEqual(
    mod.summarizeStoreMarkets({ available: false, market_count: 0, dataset_count: 0, markets: [] }),
    [],
  );

  const summarized = mod.summarizeStoreMarkets(
    {
      available: true,
      market_count: 2,
      dataset_count: 11,
      markets: [
        {
          market: '000300.SH',
          fields: ['pb', 'volatility'],
          field_count: 2,
          min_periods: 60,
          max_periods: 60,
          start_month: '2020-01',
          end_month: '2024-12',
          sources: [
            {
              source_id: 'csi300_raw',
              fields: ['pb', 'volatility'],
              field_count: 2,
              provenance_mode: 'historical_vintage',
              min_periods: 60,
              max_periods: 60,
              start_month: '2020-01',
              end_month: '2024-12',
            },
          ],
        },
        {
          market: 'H00922.CSI',
          fields: [
            'cgb_1y_ytm',
            'cpi_yoy',
            'dividend_fund_aum',
            'dividend_fund_share',
            'index_return',
            'market_return',
            'mfi_14',
            'pb',
            'volatility',
          ],
          field_count: 9,
          min_periods: 152,
          max_periods: 155,
          start_month: '2014-01',
          end_month: '2026-11',
          sources: [
            {
              source_id: 'workdisk_gf_full',
              fields: [
                'cgb_1y_ytm',
                'cpi_yoy',
                'dividend_fund_aum',
                'dividend_fund_share',
                'index_return',
                'market_return',
                'mfi_14',
                'pb',
                'volatility',
              ],
              field_count: 9,
              provenance_mode: 'historical_vintage',
              min_periods: 152,
              max_periods: 155,
              start_month: '2014-01',
              end_month: '2026-11',
            },
          ],
        },
      ],
    },
    'H00922.CSI',
  );

  assert.equal(summarized.length, 2);
  // currentMarket sorts first
  assert.equal(summarized[0].market, 'H00922.CSI');
  assert.equal(summarized[0].isCurrentMarket, true);
  assert.equal(summarized[0].summaryLine, 'H00922.CSI · 9 项字段 · 152–155 期');
  assert.equal(summarized[0].primarySourceId, 'workdisk_gf_full');
  assert.equal(summarized[0].primaryProvenanceMode, 'historical_vintage');
  assert.equal(summarized[0].rangeLabel, '2014-01 ~ 2026-11');

  assert.equal(summarized[1].market, '000300.SH');
  assert.equal(summarized[1].isCurrentMarket, false);
  assert.equal(summarized[1].summaryLine, '000300.SH · 2 项字段 · 60 期');
});

test('Wave 8 built shell-dist integrity verification (when RWB_REQUIRE_SHELL_DIST=1)', (t) => {
  const buildJsonPath = path.join(SHELL_DIST, 'build.json');
  if (process.env.RWB_REQUIRE_SHELL_DIST !== '1' && !fs.existsSync(buildJsonPath)) {
    t.skip('shell-dist not built and RWB_REQUIRE_SHELL_DIST!=1');
    return;
  }
  assert.ok(fs.existsSync(buildJsonPath), 'shell-dist/build.json must exist');
  const manifest = JSON.parse(fs.readFileSync(buildJsonPath, 'utf-8'));
  assert.equal(manifest.schema_version, 1, 'shell-dist build.json schema_version must be 1');
  assert.ok(typeof manifest.source_sha256 === 'string' && manifest.source_sha256.length === 64);
  for (const filename of ['shell.js', 'shell.css']) {
    const expectedHash = manifest.files?.[filename];
    assert.ok(typeof expectedHash === 'string' && expectedHash.length === 64, `Expected sha256 for ${filename}`);
    const assetPath = path.join(SHELL_DIST, filename);
    assert.ok(fs.existsSync(assetPath), `Built asset must exist at ${assetPath}`);
    const raw = fs.readFileSync(assetPath);
    assert.ok(raw.length > 0, `Built asset ${filename} must be non-empty`);
    const actualHash = crypto.createHash('sha256').update(raw).digest('hex');
    assert.equal(actualHash, expectedHash, `SHA-256 mismatch for ${filename}`);
  }
});
