import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { LEGACY_HOST_RATCHET, runRouteIntegrityCheck, scanInternalLinks } from '../../scripts/check_ui_route_integrity.mjs';
import { legacyRouteTarget, parseRoute } from '../../app/research_web/ui/core.mjs';
import { settingsSections } from '../../app/research_web/ui/navigation-catalog.mjs';
import { resolveSettingsSection } from '../../app/research_web/ui/settings.mjs';
import { secondaryEntries } from '../../app/research_web/ui/module-navigation.mjs';

test('UI route integrity checker passes across PrimaryRail, Topbar, page guides, links, and legacy host ratchets', async () => {
  const result = await runRouteIntegrityCheck();
  assert.equal(result.status, 'PASS', JSON.stringify(result.problems, null, 2));
  assert.deepEqual(result.problems, []);
  assert.equal(result.primaryModules, 12, 'Institute and Today are distinct business modules alongside Market');
  assert.equal(result.managementModules, 0, 'settings and account stay in the top-right header, not duplicated in left Dock');
  assert.ok(result.activeSubpages >= 19, 'all active PrimaryRail subpages should be audited');
  assert.ok(result.quickCommands >= result.activeSubpages, 'Topbar QUICK_COMMANDS must cover every active subpage');
  assert.ok(result.checkedLinks > 50, 'internal hash link scan must inspect repository links');
  assert.equal(result.tsxInnerHtmlTotal, 0, 'all ui_frontend TSX files must maintain 0 .innerHTML usages');
  assert.equal(result.tsxLegacyHostTotal, 0, 'all ui_frontend TSX files must maintain 0 legacy host usages');
  assert.ok(result.mjsInnerHtmlTotal <= LEGACY_HOST_RATCHET.mjsInnerHtmlTotalMax);
});

test('M1 page guides resolve the actual project view independently of query order', async () => {
  const { resolvePageGuide } = await import('../../app/research_web/ui_frontend/src/page-guide-catalog.ts');
  assert.equal(resolvePageGuide('#/overview').id, 'overview');
  assert.equal(resolvePageGuide('#/today').id, 'overview');
  assert.equal(resolvePageGuide('#/fingpt?view=ask').id, 'fingpt-terminal');
  for (const hash of ['#/fingpt?view=projects', '#/fingpt?project=default&view=projects']) {
    const guide = resolvePageGuide(hash);
    assert.deepEqual([guide.id, guide.module, guide.title], ['fingpt-projects', 'FinGPT', '研究项目'], hash);
  }
});

test('old local report bookmarks retain source and version on the canonical route', () => {
  const old = '#/reports/local?source_id=dividend-sample&version=A';
  const target = legacyRouteTarget(old);
  assert.equal(target, '#/reports?source_id=dividend-sample&version=A&view=local');
  assert.equal(legacyRouteTarget(target), null);
  assert.equal(parseRoute(target).reportView, 'local');
});

test('settings.mjs adminOnly permission guard protects both users and security identically', () => {
  const adminSections = settingsSections.filter((s) => s.adminOnly).map((s) => s.id);
  assert.ok(adminSections.includes('users'));
  assert.ok(adminSections.includes('security'));

  for (const id of adminSections) {
    assert.equal(resolveSettingsSection({ settingsSection: id }, [], null), 'general', `${id} anonymous`);
    assert.equal(resolveSettingsSection({ settingsSection: id }, [], { role: 'user' }), 'general', `${id} user`);
    assert.equal(resolveSettingsSection({ settingsSection: id }, [], { role: 'member' }), 'general', `${id} member`);
    assert.equal(resolveSettingsSection({ settingsSection: id }, [], { role: 'admin' }), id, `${id} admin`);
  }
});

test('retired #/settings/docs and #/market?view=calendar redirect cleanly via core.mjs', () => {
  assert.equal(legacyRouteTarget('#/settings/docs'), '#/settings/general');
  assert.equal(legacyRouteTarget('#/settings/docs?tab=api'), '#/settings/general');
  assert.equal(parseRoute('#/settings/docs').settingsSection, 'general');
  assert.equal(parseRoute('#/settings/docs').settingsSectionFallback, true);

  assert.equal(legacyRouteTarget('#/market?view=calendar'), '#/intel/timeline');
  assert.equal(legacyRouteTarget('#/market/calendar'), '#/intel/timeline');
  assert.notEqual(parseRoute('#/market?view=calendar').marketView, 'calendar');
});

test('module-navigation.mjs hides dead signals drift on active intel routes while keeping direct signals route reachable', () => {
  const discoveryItems = secondaryEntries(parseRoute('#/intel/discovery'));
  assert.equal(discoveryItems.some((item) => item.id === 'signals'), false);
  assert.equal(discoveryItems.some((item) => item.id === 'timeline'), true);

  const signalsItems = secondaryEntries(parseRoute('#/intel/signals'));
  assert.equal(signalsItems.some((item) => item.id === 'signals' && item.active), true);
});

test('scanInternalLinks rejects dead settings links and retired calendar redirects', () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rwb-route-check-'));
  try {
    const sampleRel = 'sample.tsx';
    fs.writeFileSync(
      path.join(tmpDir, sampleRel),
      [
        'const a = "#/settings/connections";',
        'const b = "#/settings/docs";',
        'const c = "#/market?view=calendar";',
        'const d = "#/unknown-page/foo";',
        'const ok = "#/settings/knowledge";',
      ].join('\n'),
      'utf8',
    );
    const validSettingsIds = new Set([...settingsSections.map((s) => s.id), 'account']);
    const result = scanInternalLinks([sampleRel], tmpDir, {
      parseRoute,
      legacyRouteTarget,
      validSettingsIds,
    });
    assert.equal(result.problems.length, 4, JSON.stringify(result.problems));
    assert.ok(result.problems.some((p) => p.includes('#/settings/connections')));
    assert.ok(result.problems.some((p) => p.includes('#/settings/docs')));
    assert.ok(result.problems.some((p) => p.includes('#/market?view=calendar')));
    assert.ok(result.problems.some((p) => p.includes('#/unknown-page/foo')));
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
