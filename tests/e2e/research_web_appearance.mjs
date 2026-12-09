/** Read-only appearance checks. Never submits research or operates an existing browser. */
import assert from 'node:assert/strict';
import { readFile, mkdir, writeFile } from 'node:fs/promises';
import { resolve, dirname, sep } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const project = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const started = performance.now();
const ui = resolve(project, 'app/research_web/ui');
const base = process.env.RESEARCH_WEB_URL || 'http://127.0.0.1:8088';
const live = process.argv.includes('--live');
const output = process.env.RESEARCH_WEB_APPEARANCE_OUTPUT || resolve(project, 'outputs/research-web-appearance', live ? 'live' : 'isolated');
const logDir = process.env.RESEARCH_WEB_APPEARANCE_OUTPUT || resolve(project, 'logs');
await mkdir(output, { recursive: true }); await mkdir(logDir, { recursive: true });
const { chromium } = await import(pathToFileURL(process.env.PLAYWRIGHT_CORE_PATH || '/Users/leon/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright-core/index.mjs'));
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, colorScheme: 'light' });
const page = await context.newPage();
page.setDefaultTimeout(15000);
const report = { live, checks: [], screenshots: [], errors: [], blockedWrites: 0 };
page.on('pageerror', error => report.errors.push(error.name));
await context.route('**/*', async route => {
  const request = route.request(), url = new URL(request.url());
  if (url.origin !== base || !['GET', 'HEAD'].includes(request.method())) {
    report.blockedWrites += 1; return route.abort();
  }
  if (!live && (url.pathname === '/' || url.pathname.startsWith('/static/'))) {
    const file = resolve(ui, url.pathname === '/' ? 'index.html' : url.pathname.slice('/static/'.length));
    if (!file.startsWith(ui + sep)) return route.abort();
    try {
      const types = { css: 'text/css', js: 'text/javascript', mjs: 'text/javascript', html: 'text/html', png: 'image/png', json: 'application/json', svg: 'image/svg+xml' };
      return route.fulfill({ body: await readFile(file), contentType: types[file.split('.').at(-1)] || 'application/octet-stream' });
    } catch { return route.fulfill({ status: 404 }); }
  }
  return route.continue();
});
const check = name => report.checks.push(name);
const shot = async name => { await page.screenshot({ path: resolve(output, name + '.png'), fullPage: true }); report.screenshots.push(name + '.png'); };
const setTheme = async value => {
  await page.goto(base + '/#/settings');
  const option = page.locator(`[data-theme-option][value="${value}"]`);
  await option.waitFor();
  const label = { system: '跟随系统', light: '浅色', dark: '深色' }[value];
  await page.locator('.appearance-option').filter({ hasText: label }).click();
  assert.equal(await option.isChecked(), true);
};
try {
  await page.goto(base + '/#/fingpt');
  await page.locator('#prompt').waitFor();
  await page.waitForFunction(() => document.querySelector('#skill-select')?.options.length > 1);
  await page.locator('#prompt').fill('外观切换应保留这条尚未发送的草稿');
  await setTheme('dark');
  await page.goto(base + '/#/fingpt'); await page.locator('#prompt').waitFor();
  assert.equal(await page.locator('#prompt').inputValue(), '外观切换应保留这条尚未发送的草稿');
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');
  await page.reload(); await page.locator('#prompt').waitFor();
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark'); check('manual theme persists across reload; switching does not clear draft');
  await setTheme('system');
  await page.emulateMedia({ colorScheme: 'light' });
  await page.waitForFunction(() => document.documentElement.dataset.theme === 'light');
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.waitForFunction(() => document.documentElement.dataset.theme === 'dark');
  check('system appearance changes applied');
  if (process.env.RESEARCH_WEB_REQUIRE_REACT_SHELL === '1') {
    await page.locator('.app-shell[data-shell-marker="rwb-shell-ready"]').waitFor();
    await page.locator('.rwb-card.appearance-settings').waitFor();
  }
  const preferences = { glass: 'solid', motion: 'reduced', density: 'compact' };
  const secondTab = await context.newPage();
  try {
    await secondTab.goto(base + '/#/settings/general');
    for (const [key, value] of Object.entries(preferences)) {
      const selector = `select[data-appearance-option="${key}"]`;
      await secondTab.locator(selector).waitFor();
      await page.locator(selector).selectOption(value);
      assert.equal(await page.locator('html').getAttribute(`data-${key}`), value);
      await secondTab.waitForFunction(({ key, value }) => document.documentElement.dataset[key] === value, { key, value });
      assert.equal(await secondTab.locator(selector).inputValue(), value);
    }
    await page.reload();
    for (const [key, value] of Object.entries(preferences)) {
      assert.equal(await page.locator(`select[data-appearance-option="${key}"]`).inputValue(), value);
    }
    assert.equal(await page.locator('.rail-link').first().evaluate(node => getComputedStyle(node).transitionDuration), '0s');
    assert.equal(await page.locator('.primary-rail').evaluate(node => getComputedStyle(node).backdropFilter), 'none');
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator('.menu-toggle').click();
    const sidebar = page.locator('.secondary-sidebar');
    assert.equal(await sidebar.evaluate(node => getComputedStyle(node).backdropFilter), 'none');
    await page.locator('.secondary-sidebar .sidebar-collapse').click();
    await page.locator('[data-appearance-option="glass"]').selectOption('clear');
    await page.locator('.menu-toggle').click();
    assert.match(await sidebar.evaluate(node => getComputedStyle(node).backdropFilter), /blur/);
    await page.locator('.secondary-sidebar .sidebar-collapse').click();
    await page.setViewportSize({ width: 1440, height: 1000 });
    assert.match(await page.locator('.primary-rail').evaluate(node => getComputedStyle(node).backdropFilter), /blur/);

    for (const [key, value] of Object.entries({ contrast: 'high', fontScale: 'large', railMode: 'compact' })) {
      await page.evaluate(({ key, value }) => window.__RWB_APPEARANCE__.appearance.set(key, value), { key, value });
      const attr = `data-${key.replace(/[A-Z]/g, m => `-${m.toLowerCase()}`)}`;
      assert.equal(await page.locator('html').getAttribute(attr), value);
      await secondTab.waitForFunction(({ key, value }) => document.documentElement.dataset[key] === value, { key, value });
    }
    await page.reload();
    for (const [key, value] of Object.entries({ contrast: 'high', fontScale: 'large', railMode: 'compact' })) {
      const attr = `data-${key.replace(/[A-Z]/g, m => `-${m.toLowerCase()}`)}`;
      assert.equal(await page.locator('html').getAttribute(attr), value);
    }
    for (const [key, value] of Object.entries({ glass: 'frosted', motion: 'system', density: 'comfortable', contrast: 'standard', fontScale: 'default', railMode: 'standard' })) {
      await page.evaluate(({ key, value }) => window.__RWB_APPEARANCE__.appearance.set(key, value), { key, value });
    }
    await page.reload();
    check('glass, motion, density, contrast, fontScale and railMode apply immediately, sync across tabs and survive reload');
  } finally { await secondTab.close(); }
  for (const theme of ['light', 'dark']) {
    await page.setViewportSize({ width: 1440, height: 1000 });
    await setTheme(theme);
    const contrastCheck = await page.evaluate(() => {
      const parseRgb = value => {
        const match = value.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
        return match ? [Number(match[1]), Number(match[2]), Number(match[3])] : [0, 0, 0];
      };
      const lum = ([r, g, b]) => {
        const toLin = c => {
          const s = c / 255;
          return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
        };
        return 0.2126 * toLin(r) + 0.7152 * toLin(g) + 0.0722 * toLin(b);
      };
      const ratio = (a, b) => {
        const la = lum(parseRgb(a)), lb = lum(parseRgb(b));
        return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
      };
      const mainBg = getComputedStyle(document.querySelector('#main')).backgroundColor;
      const bodyStyle = getComputedStyle(document.body);
      const fixture = document.createElement('button');
      fixture.className = 'button primary';
      fixture.textContent = '对比度';
      document.body.append(fixture);
      const btnStyle = getComputedStyle(fixture);
      const btnRatio = ratio(btnStyle.color, btnStyle.backgroundColor);
      fixture.remove();
      return {
        bodyRatio: ratio(bodyStyle.color, bodyStyle.backgroundColor),
        btnRatio,
        mainOpaque: mainBg === bodyStyle.backgroundColor,
      };
    });
    assert.ok(contrastCheck.bodyRatio >= 4.5, `${theme} body contrast ${contrastCheck.bodyRatio}`);
    assert.ok(contrastCheck.btnRatio >= 4.5, `${theme} primary button contrast ${contrastCheck.btnRatio}`);
    assert.equal(contrastCheck.mainOpaque, true);
    const buttonStates = await page.evaluate(() => {
      const fixture = document.createElement('section');
      fixture.setAttribute('aria-label', '仅测试：按钮状态');
      fixture.innerHTML = '<button class="button primary">默认</button><button class="button primary" disabled>正在提交…</button><button class="button danger-outline">拒绝</button><button class="button danger-outline" disabled>停止中</button>';
      document.body.append(fixture);
      const result = [...fixture.querySelectorAll('button')].map(button => ({ disabled: button.disabled, color: getComputedStyle(button).color, background: getComputedStyle(button).backgroundColor, cursor: getComputedStyle(button).cursor }));
      fixture.remove(); return result;
    });
    assert.notEqual(buttonStates[0].color, buttonStates[1].color);
    assert.equal(buttonStates[1].cursor, 'not-allowed');
    assert.equal(buttonStates[3].color, buttonStates[1].color);
    assert.notEqual(buttonStates[2].color, buttonStates[3].color);
    check(`${theme}: default, loading-disabled, danger, danger-disabled computed styles`);
    for (const width of [1440, 1600, 1920, 820, 390]) {
      await page.setViewportSize({ width, height: width < 600 ? 844 : 1000 });
      await page.goto(base + '/#/fingpt'); await page.locator('#prompt').waitFor();
      await page.waitForFunction(() => document.querySelectorAll('.quick-skill-card').length > 0);
      const geometry = await page.evaluate(() => ({
        overflow: document.documentElement.scrollWidth > innerWidth,
        mainOverflow: document.querySelector('#main').scrollWidth > document.querySelector('#main').clientWidth,
        input: document.querySelector('#prompt').getBoundingClientRect().width,
        filter: getComputedStyle(document.querySelector('.rail-brand .brand-mark img')).filter,
      }));
      assert.equal(geometry.overflow, false); assert.equal(geometry.mainOverflow, false); assert.ok(geometry.input > 240);
      assert.equal(geometry.filter.includes('invert(1)'), theme === 'dark');
      if (width === 1440) {
        // The approved 68px rail + 248px secondary sidebar shifts the canvas,
        // while the landing content remains one aligned 800px column.
        const boxes = await page.evaluate(() => Object.fromEntries(['.greeting', '.composer', '.quick-skill-grid'].map(selector => [selector, document.querySelector(selector).getBoundingClientRect().toJSON()])));
        assert.equal(boxes['.composer'].width, 800);
        assert.ok(Math.abs(boxes['.greeting'].x - boxes['.composer'].x) <= 2);
        assert.ok(Math.abs(boxes['.quick-skill-grid'].x - boxes['.composer'].x) <= 2);
        assert.ok(boxes['.greeting'].y + boxes['.greeting'].height < boxes['.composer'].y);
        assert.ok(boxes['.composer'].y + boxes['.composer'].height < boxes['.quick-skill-grid'].y);
        assert.equal(boxes['.quick-skill-grid'].height, 94);
        check(`${theme}: approved secondary-navigation canvas keeps one aligned 800px content column`);
      }
      await shot(`${theme}-fingpt-${width}`);
      if (width <= 1050) {
        await page.locator('.menu-toggle').click();
        assert.equal(await page.locator('.primary-rail').isVisible(), true);
        assert.equal(await page.locator('.secondary-sidebar').isVisible(), true);
        await page.locator('.secondary-sidebar .sidebar-collapse').click();
        assert.equal(await page.locator('.secondary-sidebar').isVisible(), false);
        assert.equal(await page.locator('.primary-rail').isVisible(), true);
      }
      check(`${theme} ${width}: layout, symbol, navigation`);
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
    for (const route of ['claw', 'skills', 'settings', 'history']) {
      await page.goto(base + '/#/' + route); await page.locator('#main h1').first().waitFor();
      assert.equal(await page.locator('html').getAttribute('data-theme'), theme);
      await shot(`${theme}-${route}`); check(`${theme} ${route}: rendered`);
    }
    for (const [width, columns] of [[1440, 4], [1280, 3], [768, 2], [390, 1]]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
      await page.goto(base + '/#/skills?kind=skill');
      await page.locator('.capability-workspace-card').first().waitFor();
      const geometry = await page.evaluate(() => ({
        columns: getComputedStyle(document.querySelector('.capability-workspace-grid')).gridTemplateColumns.split(' ').length,
        overflow: document.documentElement.scrollWidth > innerWidth,
        mainOverflow: document.querySelector('#main').scrollWidth > document.querySelector('#main').clientWidth,
      }));
      assert.equal(geometry.columns, columns); assert.equal(geometry.overflow, false); assert.equal(geometry.mainOverflow, false);
      await shot(`${theme}-capability-workspace-${width}`); check(`${theme} capability workspace ${width}: ${columns} columns without overflow`);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator('[data-cap-preview-trigger]').first().click();
    await page.waitForFunction(() => {
      const dialog = document.querySelector('.capability-preview-dialog');
      return Boolean(dialog) && getComputedStyle(dialog).transform === 'none';
    });
    const mobileDialog = await page.locator('.capability-preview-dialog').boundingBox();
    const mobileBackdrop = await page.locator('.capability-dialog-backdrop').boundingBox();
    assert.ok(mobileDialog); assert.ok(mobileBackdrop); assert.ok(Math.abs(mobileDialog.width - mobileBackdrop.width) <= 5); assert.ok(mobileDialog.x <= 5); assert.equal(Math.round(mobileDialog.y), 0); assert.ok(mobileDialog.height >= 844);
    await shot(`${theme}-capability-workspace-dialog-390`);
    await page.keyboard.press('Escape');
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(base + `/?capability-keyboard=${theme}#/skills?kind=skill`);
    await page.locator('.capability-workspace-card').first().waitFor();
    await page.waitForLoadState('networkidle');
    for (const kind of ['connector', 'plugin', 'skill']) {
      const link = page.locator(`#module-secondary-navigation a[href="#/skills?kind=${kind}"]`);
      await link.waitFor({ state: 'visible' });
      await link.press('Enter');
      await page.waitForURL(new RegExp(`kind=${kind}$`));
      await page.locator(`#module-secondary-navigation a[href="#/skills?kind=${kind}"][aria-current="page"]`).waitFor();
      await page.evaluate(() => document.activeElement?.blur());
      await shot(`${theme}-capability-${kind}-1440`);
      if (kind !== 'skill') continue;
      const trigger = page.locator('[data-cap-preview-trigger]').first();
      await trigger.focus(); await trigger.click();
      await page.locator('.capability-preview-dialog').waitFor();
      const closeButton = page.locator('.capability-preview-dialog [data-cap-close]').first();
      const lastButton = page.locator('.capability-preview-dialog button:not(:disabled)').last();
      await page.waitForFunction(() => document.activeElement?.matches('.capability-preview-dialog [data-cap-close]'));
      assert.equal(await closeButton.evaluate(element => element === document.activeElement), true);
      await lastButton.focus(); await page.keyboard.press('Tab');
      assert.equal(await closeButton.evaluate(element => element === document.activeElement), true);
      await page.keyboard.press('Shift+Tab');
      assert.equal(await lastButton.evaluate(element => element === document.activeElement), true);
      const colors = await page.locator('.capability-preview-dialog').evaluate(el => ({ bg: getComputedStyle(el).backgroundColor, expected: getComputedStyle(document.body).backgroundColor }));
      assert.equal(colors.bg, colors.expected);
      await shot(`${theme}-${kind}-detail`);
      await page.keyboard.press('Escape');
      await page.locator('.capability-preview-dialog').waitFor({ state: 'detached' });
      assert.equal(await page.locator('.capability-preview-dialog').count(), 0);
      assert.equal(await trigger.evaluate(element => element === document.activeElement), true);
    }
    await page.goto(base + '/#/skills?kind=skill&source=mine');
    await page.locator('[data-cap-import]').click();
    await page.locator('.rwb-import-modal').waitFor();
    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth || document.querySelector('#main').scrollWidth > document.querySelector('#main').clientWidth), false);
    await shot(`${theme}-skill-import-mobile`);
    await page.locator('[data-cap-import-close]').click();
    await page.setViewportSize({ width: 1440, height: 1000 });
    check(`${theme}: canonical tabs, Skill detail focus and mobile import modal`);
  }
  await page.goto(base + '/#/fingpt'); await page.locator('#prompt').waitFor();
  await page.locator('[data-collapse-sidebar]').click();
  assert.equal(await page.locator('.primary-nav').isVisible(), true);
  await page.locator('.topbar .sidebar-reopen').click();
  assert.equal(await page.locator('.secondary-sidebar').isVisible(), true);
  await page.goto(base + '/#/claw'); await page.locator('#prompt').waitFor();
  const clawSidebar = page.locator('[data-nav-mode="claw"]');
  await clawSidebar.locator('a[href="#/claw?view=projects&project=default"]').waitFor({ state: 'visible' });
  check('primary navigation and Claw project entry remain available after secondary-sidebar collapse');
  await clawSidebar.locator('[data-toggle-search]').click();
  await page.locator('#global-search').fill('company');
  await page.locator('.global-results').waitFor(); check('existing global search opens');
  await page.keyboard.press('Escape');
  assert.equal(await page.locator('.search-popover').isVisible(), false);
  const composerMenu = page.locator('#claw-composer-menu');
  await page.locator('#composer-add').click();
  await composerMenu.getByRole('menuitem', { name: /^输出格式/ }).click();
  const markdown = composerMenu.getByRole('menuitemcheckbox', { name: 'MD', exact: true });
  await markdown.click();
  assert.equal(await markdown.getAttribute('aria-checked'), 'true');
  const chatOnly = composerMenu.getByRole('menuitemcheckbox', { name: '仅聊天，无需文件' });
  await chatOnly.click();
  assert.equal(await chatOnly.getAttribute('aria-checked'), 'true');
  await composerMenu.getByRole('button', { name: '返回上一级' }).click();
  await composerMenu.getByRole('menuitem', { name: /^技能/ }).click();
  const methods = composerMenu.getByRole('menuitemcheckbox');
  await methods.nth(3).waitFor();
  for (let index = 0; index < 3; index += 1) await methods.nth(index).click();
  assert.equal(await methods.nth(3).isDisabled(), true);
  assert.equal(await page.locator('[data-remove-method]').count(), 3);
  await shot('dark-method-picker');
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');
  await page.locator('[data-remove-method]').first().click();
  assert.equal(await page.locator('[data-remove-method]').count(), 2);
  check('search Escape, output format and max-three Method selection remain usable without writes');
  const sessions = await page.evaluate(async () => (await (await fetch('/api/research/sessions')).json()).items || []);
  const session = sessions.find(item => item.mode === 'claw') || sessions[0];
  if (session) {
    await page.goto(`${base}/#/${session.mode === 'claw' ? 'claw' : 'fingpt'}?session=${encodeURIComponent(session.id)}`);
    await page.locator('.context-toggle[data-toggle-context]').waitFor();
    assert.equal(await page.locator('.context-panel').count(), 0);
    await page.locator('.context-toggle[data-toggle-context]').click();
    for (const tab of ['activity', 'datasets', 'files']) {
      await page.locator(`[data-context-tab="${tab}"]`).click();
      assert.equal(await page.locator(`[data-context-tab="${tab}"]`).getAttribute('aria-selected'), 'true');
    }
    await shot('dark-session-files');
    await page.locator('.context-close').click();
    assert.equal(await page.locator('.context-panel').count(), 0); check('real session readback; activity/data/files panel opens and closes');
  }
  if (process.env.RESEARCH_WEB_REQUIRE_REACT_SHELL === '1') {
    const shellModule = '**/static/shell-dist/shell.js';
    await page.route(shellModule, route => route.fulfill({
      contentType: 'text/javascript',
      body: 'export function createWorkbench() { throw new Error("fixture init error"); }',
    }));
    try {
      await page.goto(`${base}/?shell-init-fixture=1#/settings/general`);
      const light = page.locator('.appearance-option').filter({ hasText: '浅色' });
      await light.click();
      assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
      assert.equal(await page.locator('[data-shell-marker="rwb-shell-ready"]').count(), 0);
      assert.equal(await page.locator('link[href="/static/shell-dist/shell.css"]').count(), 0);
      check('a loaded Shell module with a failed initializer leaves legacy settings usable');
    } finally {
      await page.unroute(shellModule);
    }
  }
  assert.deepEqual(report.errors, []);
  assert.equal(report.blockedWrites, 0); check('zero model/mutation requests; zero browser runtime errors');
  report.status = 'passed';
} catch (error) {
  report.status = 'failed'; report.failure = error.stack || error.message;
  await shot('failure').catch(() => {});
  process.exitCode = 1;
} finally {
  await browser.close();
  report.durationMs = Math.round(performance.now() - started);
  await writeFile(resolve(output, 'verification.json'), JSON.stringify(report, null, 2));
  await writeFile(resolve(logDir, `research-web-appearance-${live ? 'live' : 'isolated'}.json`), JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report));
}
