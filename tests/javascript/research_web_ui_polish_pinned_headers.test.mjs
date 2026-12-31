import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const repoRoot = new URL('../../', import.meta.url);
const abs = (relPath) => new URL(relPath, repoRoot);
const read = (relPath) => fs.readFileSync(abs(relPath), 'utf8');
const readSkillsBundle = () => {
  const skillsDir = abs('app/research_web/ui_frontend/src/skills/');
  const subFiles = fs.existsSync(skillsDir)
    ? fs
        .readdirSync(skillsDir)
        .filter((f) => f.endsWith('.ts') || f.endsWith('.tsx'))
        .sort()
        .map((f) => fs.readFileSync(new URL(f, skillsDir), 'utf8'))
    : [];
  return [read('app/research_web/ui_frontend/src/SkillsWorkspace.tsx'), ...subFiles].join('\n');
};
const readTsTree = (relDir) => {
  const out = [];
  const walk = (dirUrl) => {
    if (!fs.existsSync(dirUrl)) return;
    for (const entry of fs.readdirSync(dirUrl, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      if (entry.isDirectory()) walk(new URL(`${entry.name}/`, dirUrl));
      else if (entry.name.endsWith('.ts') || entry.name.endsWith('.tsx')) {
        out.push(fs.readFileSync(new URL(entry.name, dirUrl), 'utf8'));
      }
    }
  };
  walk(abs(relDir.endsWith('/') ? relDir : `${relDir}/`));
  return out.join('\n');
};
const stripComments = (css) => css.replace(/\/\*[\s\S]*?\*\//g, '');

function escapeRegExp(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * Extract all CSS rule bodies whose full selector header matches `selectorPattern`.
 * Handles nested braces safely for top-level rules and @media blocks.
 */
function findCssRules(cssText, selectorPattern, mediaPattern = null) {
  const clean = stripComments(cssText);
  const blocks = [];
  let i = 0;
  const n = clean.length;

  function scan(endLimit, currentMedia) {
    while (i < endLimit) {
      while (i < endLimit && /\s/.test(clean[i])) i += 1;
      if (i >= endLimit) break;
      const braceOpen = clean.indexOf('{', i);
      if (braceOpen === -1 || braceOpen >= endLimit) break;
      const header = clean.slice(i, braceOpen).trim();
      let depth = 1;
      let cursor = braceOpen + 1;
      while (cursor < endLimit && depth > 0) {
        if (clean[cursor] === '{') depth += 1;
        else if (clean[cursor] === '}') depth -= 1;
        cursor += 1;
      }
      if (header.startsWith('@media') || header.startsWith('@supports')) {
        const nextMedia = currentMedia ? `${currentMedia} && ${header}` : header;
        i = braceOpen + 1;
        scan(cursor - 1, nextMedia);
        i = cursor;
        continue;
      }
      const body = clean.slice(braceOpen + 1, cursor - 1);
      if (
        !header.startsWith('@') &&
        splitTopLevelCommas(header).some((sel) => selectorPattern.test(sel.trim())) &&
        (!mediaPattern || mediaPattern.test(currentMedia))
      ) {
        blocks.push({ header, body, media: currentMedia });
      }
      i = cursor;
    }
  }

  scan(n, '');
  return blocks;
}

function parseDeclarations(body) {
  const map = new Map();
  for (const rawDecl of body.split(';')) {
    const colon = rawDecl.indexOf(':');
    if (colon === -1) continue;
    const prop = rawDecl.slice(0, colon).trim();
    const val = rawDecl.slice(colon + 1).trim();
    if (prop) map.set(prop, val);
  }
  return map;
}

function parseHexColor(hex) {
  const raw = hex.trim().replace(/^#/, '');
  if (!/^[0-9a-fA-F]{3,8}$/.test(raw)) return null;
  if (raw.length === 3 || raw.length === 4) {
    const r = parseInt(raw[0] + raw[0], 16);
    const g = parseInt(raw[1] + raw[1], 16);
    const b = parseInt(raw[2] + raw[2], 16);
    const a = raw.length === 4 ? parseInt(raw[3] + raw[3], 16) / 255 : 1;
    return { r, g, b, a };
  }
  if (raw.length === 6 || raw.length === 8) {
    const r = parseInt(raw.slice(0, 2), 16);
    const g = parseInt(raw.slice(2, 4), 16);
    const b = parseInt(raw.slice(4, 6), 16);
    const a = raw.length === 8 ? parseInt(raw.slice(6, 8), 16) / 255 : 1;
    return { r, g, b, a };
  }
  return null;
}

function splitTopLevelCommas(str) {
  const parts = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < str.length; i += 1) {
    const ch = str[i];
    if (ch === '(') depth += 1;
    else if (ch === ')') depth -= 1;
    else if (ch === ',' && depth === 0) {
      parts.push(str.slice(start, i).trim());
      start = i + 1;
    }
  }
  parts.push(str.slice(start).trim());
  return parts;
}

function resolveCssColor(expr, tokens, depth = 0) {
  if (!expr || depth > 10) return null;
  const trimmed = expr.trim();
  if (trimmed.startsWith('#')) return parseHexColor(trimmed);
  const varMatch = trimmed.match(/^var\(\s*(--[a-zA-Z0-9_-]+)(?:\s*,\s*(.+))?\)$/);
  if (varMatch) {
    const tokenVal = tokens.get(varMatch[1]);
    if (tokenVal) return resolveCssColor(tokenVal, tokens, depth + 1);
    if (varMatch[2]) return resolveCssColor(varMatch[2], tokens, depth + 1);
    return null;
  }
  const mixMatch = trimmed.match(/^color-mix\(\s*in\s+srgb\s*,([\s\S]+)\)$/i);
  if (mixMatch) {
    const args = splitTopLevelCommas(mixMatch[1]);
    if (args.length !== 2) return null;
    const parsePart = (part) => {
      const m = part.match(/^([\s\S]+?)\s+(\d+(?:\.\d+)?)%$/);
      if (m) return { colorStr: m[1].trim(), pct: Number(m[2]) };
      return { colorStr: part.trim(), pct: null };
    };
    const p1 = parsePart(args[0]);
    const p2 = parsePart(args[1]);
    let w1 = p1.pct;
    let w2 = p2.pct;
    if (w1 == null && w2 == null) {
      w1 = 50;
      w2 = 50;
    } else if (w1 != null && w2 == null) {
      w2 = 100 - w1;
    } else if (w1 == null && w2 != null) {
      w1 = 100 - w2;
    }
    const c1 = resolveCssColor(p1.colorStr, tokens, depth + 1);
    const c2 = resolveCssColor(p2.colorStr, tokens, depth + 1);
    if (!c1 || !c2) return null;
    const sum = w1 + w2 || 100;
    return {
      r: (c1.r * w1 + c2.r * w2) / sum,
      g: (c1.g * w1 + c2.g * w2) / sum,
      b: (c1.b * w1 + c2.b * w2) / sum,
      a: (c1.a * w1 + c2.a * w2) / sum,
    };
  }
  return null;
}

function srgbLuminance({ r, g, b }) {
  const channel = (v) => {
    const c = v / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

function wcagContrast(c1, c2) {
  const l1 = srgbLuminance(c1);
  const l2 = srgbLuminance(c2);
  const lighter = Math.max(l1, l2);
  const darker = Math.min(l1, l2);
  return (lighter + 0.05) / (darker + 0.05);
}

test('primary and split buttons consume --action / --on-action tokens and never hardcode var(--text) backgrounds', () => {
  const phase3SkillsCss = read('app/research_web/ui_frontend/src/styles/phase3-skills-reports.css');
  const shellCss = read('app/research_web/ui_frontend/src/styles/shell.css');
  const phase3SimCss = read('app/research_web/ui_frontend/src/styles/phase3-simulation.css');
  const appearanceCss = read('app/research_web/ui/appearance.css');
  const assetChartCss = read('app/research_web/ui/asset-chart.css');
  const convNavCss = read('app/research_web/ui/conversation-navigation.css');
  const questionnaireCss = read('app/research_web/ui/questionnaire.css');

  const targets = [
    {
      name: 'phase3-skills-reports.css .rwb-skills-split-caret',
      css: phase3SkillsCss,
      selector: /^\.rwb-skills-split-caret$/,
      hoverSelector: /\.rwb-skills-split-caret:hover/,
      pressedSelector: /\.rwb-skills-split-caret:active/,
      requireAction: true,
      requireOnAction: true,
    },
    {
      name: 'phase3-skills-reports.css .rwb-skills-btn-primary',
      css: phase3SkillsCss,
      selector: /\.rwb-skills-btn-primary$/,
      hoverSelector: /\.rwb-skills-btn-primary:hover/,
      pressedSelector: /\.rwb-skills-btn-primary:active/,
      requireAction: true,
      requireOnAction: true,
    },
    {
      name: 'phase3-skills-reports.css .rwb-editor-backdrop .rwb-button[data-variant=\'primary\']',
      css: phase3SkillsCss,
      selector: /\.rwb-editor-backdrop\s+\.rwb-button\[data-variant='primary'\]$/,
      requireAction: true,
      requireOnAction: true,
    },
    {
      name: 'phase3-skills-reports.css capability-preview-dialog primary button',
      css: phase3SkillsCss,
      selector: /dialog\.rwb-dialog\.capability-preview-dialog\s+\.rwb-dialog-footer\s+\.rwb-button\[data-variant='primary'\]$/,
      requireAction: true,
      requireOnAction: true,
    },
    {
      name: 'shell.css .rwb-agent-send-btn',
      css: shellCss,
      selector: /^\.rwb-agent-send-btn$/,
      requireAction: true,
      requireOnAction: true,
    },
    {
      name: 'phase3-simulation.css .framework-bot-launch',
      css: phase3SimCss,
      selector: /\.rwb-simulation-workspace\s+\.framework-bot-launch$/,
      requireAction: true,
      requireOnAction: true,
    },
    {
      name: 'appearance.css .framework-bot-launch',
      css: appearanceCss,
      selector: /^\.framework-bot-launch$/,
      requireAction: true,
      requireOnAction: true,
    },
    {
      name: 'asset-chart.css .asset-chip-settings footer button[type=submit]',
      css: assetChartCss,
      selector: /\.asset-chip-settings\s+footer\s+button\[type=submit\]$/,
      requireAction: true,
      requireOnAction: true,
    },
    {
      name: 'conversation-navigation.css .nav-project-dialog footer .primary',
      css: convNavCss,
      selector: /\.nav-project-dialog\s+footer\s+\.primary$/,
      requireAction: true,
      requireOnAction: true,
    },
    {
      name: 'questionnaire.css .question-form .codex-question-footer .button.primary',
      css: questionnaireCss,
      selector: /\.question-form\s+\.codex-question-footer\s+\.button\.primary$/,
      requireAction: true,
      requireOnAction: true,
    },
  ];

  for (const target of targets) {
    const rules = findCssRules(target.css, target.selector);
    assert.ok(rules.length > 0, `${target.name}: expected matching CSS rule`);
    const merged = new Map();
    for (const r of rules) {
      for (const [k, v] of parseDeclarations(r.body)) merged.set(k, v);
    }
    const bg = merged.get('background') || merged.get('background-color') || '';
    const color = merged.get('color') || '';
    assert.equal(/var\(--text\b/.test(bg), false, `${target.name} must NEVER set background to var(--text) (got "${bg}")`);
    if (target.requireAction) {
      assert.match(bg, /var\(--action\b/, `${target.name} must consume var(--action) for background (got "${bg}")`);
    }
    if (target.requireOnAction) {
      assert.match(color, /var\(--on-action\b/, `${target.name} must consume var(--on-action) for color (got "${color}")`);
    }
    if (target.hoverSelector) {
      const hoverRules = findCssRules(target.css, target.hoverSelector);
      assert.ok(hoverRules.length > 0, `${target.name}: expected hover rule`);
      const hoverBg = hoverRules
        .map((r) => parseDeclarations(r.body).get('background') || parseDeclarations(r.body).get('background-color') || '')
        .join(' ');
      assert.equal(/var\(--text\b/.test(hoverBg), false, `${target.name} hover must not use var(--text)`);
      assert.match(hoverBg, /var\(--action-hover\b/, `${target.name} hover must use var(--action-hover)`);
    }
    if (target.pressedSelector) {
      const pressedRules = findCssRules(target.css, target.pressedSelector);
      assert.ok(pressedRules.length > 0, `${target.name}: expected :active rule`);
      const pressedBg = pressedRules
        .map((r) => parseDeclarations(r.body).get('background') || parseDeclarations(r.body).get('background-color') || '')
        .join(' ');
      assert.match(pressedBg, /var\(--action-pressed\b/, `${target.name} :active must use var(--action-pressed)`);
    }
  }
});

test('dark-mode accent presets in appearance.css define --action-hover and --action-pressed with WCAG >= 4.5:1 contrast against --on-action', () => {
  const appearanceCss = read('app/research_web/ui/appearance.css');

  const getRuleTokens = (exactSelector) => {
    const rules = findCssRules(appearanceCss, new RegExp(`^${escapeRegExp(exactSelector)}$`));
    assert.ok(rules.length > 0, `appearance.css missing rule for ${exactSelector}`);
    const map = new Map();
    for (const r of rules) {
      for (const [k, v] of parseDeclarations(r.body)) map.set(k, v);
    }
    return map;
  };

  const rootTokens = getRuleTokens(':root');
  const darkBaseTokens = getRuleTokens(":root[data-theme='dark']");

  for (const preset of ['rose', 'grove', 'ocean', 'ember', 'iris']) {
    const lightPreset = getRuleTokens(`:root[data-theme-preset='${preset}']`);
    const darkPreset = getRuleTokens(`:root[data-theme='dark'][data-theme-preset='${preset}']`);

    assert.ok(
      darkPreset.has('--action-hover'),
      `dark preset '${preset}' must explicitly define --action-hover so it does not inherit light-mode dark hover`,
    );
    assert.ok(
      darkPreset.has('--action-pressed'),
      `dark preset '${preset}' must explicitly define --action-pressed`,
    );

    const cascade = new Map([...rootTokens, ...darkBaseTokens, ...lightPreset, ...darkPreset]);
    const onAction = resolveCssColor(cascade.get('--on-action'), cascade);
    assert.ok(onAction, `dark preset '${preset}' must resolve --on-action to a concrete color`);

    for (const token of ['--action', '--action-hover', '--action-pressed']) {
      const bg = resolveCssColor(cascade.get(token), cascade);
      assert.ok(bg, `dark preset '${preset}' must resolve ${token} ("${cascade.get(token)}")`);
      const ratio = wcagContrast(bg, onAction);
      assert.ok(
        ratio >= 4.5,
        `dark preset '${preset}' ${token} (${cascade.get(token)}) vs --on-action (${cascade.get('--on-action')}) contrast ${ratio.toFixed(2)}:1 must be >= 4.5:1`,
      );
    }
  }
});

test('SkillsWorkspace top-right action uses streamlined import-only CTA with drag-and-drop modal and Escape dismissal', () => {
  const skillsSrc = read('app/research_web/ui_frontend/src/SkillsWorkspace.tsx');
  const phase3SkillsCss = read('app/research_web/ui_frontend/src/styles/phase3-skills-reports.css');

  for (const hook of [
    'data-cap-import=""',
    'id="cap-import-file"',
    'rwb-import-modal',
    'rwb-import-dropzone',
    'data-cap-import-close=""',
  ]) {
    assert.ok(skillsSrc.includes(hook), `SkillsWorkspace.tsx must preserve import-modal hook: ${hook}`);
  }
  assert.equal(
    skillsSrc.includes('data-cap-create="manual"'),
    false,
    'SkillsWorkspace.tsx catalog header should focus on importing skills without a manual-create split button',
  );
  assert.match(skillsSrc, /\.key\s*===\s*'Escape'/, 'SkillsWorkspace.tsx must support Escape dismissal for import modal');

  const importDropRules = findCssRules(phase3SkillsCss, /^\.rwb-import-dropzone$/);
  assert.ok(importDropRules.length > 0, 'phase3-skills-reports.css must style .rwb-import-dropzone');
});

test('canvas backgrounds stay uniform var(--canvas) without radial-gradient banding and empty states use borderless editorial styling', () => {
  const workspacePolishCss = read('app/research_web/ui_frontend/src/styles/workspace-polish.css');
  const phase3SkillsCss = read('app/research_web/ui_frontend/src/styles/phase3-skills-reports.css');
  const shellCss = read('app/research_web/ui_frontend/src/styles/shell.css');

  const skillsMainRules = findCssRules(phase3SkillsCss, /^\.rwb-skills-main$/);
  assert.ok(skillsMainRules.length > 0, 'phase3-skills-reports.css must define .rwb-skills-main');
  for (const r of skillsMainRules) {
    const bg = parseDeclarations(r.body).get('background') || '';
    assert.equal(bg.includes('radial-gradient'), false, '.rwb-skills-main must NOT paint radial-gradient over #main');
  }
  const skillsMainBg = skillsMainRules.map((r) => parseDeclarations(r.body).get('background')).filter(Boolean).pop();
  assert.equal(skillsMainBg, 'transparent', '.rwb-skills-main must use background: transparent');

  const appMainRules = findCssRules(workspacePolishCss, /#app\s+\.app-shell\s+#main$/);
  assert.ok(appMainRules.length > 0, 'workspace-polish.css must style #app .app-shell #main');
  for (const r of appMainRules) {
    const bg = parseDeclarations(r.body).get('background') || '';
    assert.equal(
      bg.includes('radial-gradient'),
      false,
      '#app .app-shell #main must NOT paint radial-gradient banding in light or dark mode',
    );
    assert.equal(bg, 'var(--canvas)', '#app .app-shell #main must use uniform background: var(--canvas)');
  }

  const emptyStateRules = findCssRules(shellCss, /#app\s+\.app-shell\s+#main\s+\.rwb-state\[data-variant='empty'\]$/);
  assert.ok(emptyStateRules.length > 0, 'shell.css must style #app .app-shell #main .rwb-state[data-variant="empty"]');
  const emptyDecls = parseDeclarations(emptyStateRules[0].body);
  assert.equal(emptyDecls.get('border'), '0', '.rwb-state[data-variant="empty"] must be borderless');
  assert.equal(emptyDecls.get('background'), 'transparent', '.rwb-state[data-variant="empty"] must sit directly on canvas');

  const connectorEmptyRules = findCssRules(phase3SkillsCss, /^\.rwb-connector-empty$/);
  assert.ok(connectorEmptyRules.length > 0, 'phase3-skills-reports.css must style .rwb-connector-empty');
  const connectorEmptyDecls = parseDeclarations(connectorEmptyRules[0].body);
  assert.equal(connectorEmptyDecls.get('border'), '0', '.rwb-connector-empty must be borderless');
  assert.equal(connectorEmptyDecls.get('background'), 'transparent', '.rwb-connector-empty must sit directly on canvas');
});

test('SkillsWorkspace pinned header wraps hero + quick/unlock strips cleanly with unclipped create menu >= z-index 40', () => {
  const skillsSrc = read('app/research_web/ui_frontend/src/SkillsWorkspace.tsx');
  const phase3SkillsCss = read('app/research_web/ui_frontend/src/styles/phase3-skills-reports.css');

  // Verify .rwb-skills-pinned-head wraps .rwb-skills-hero + .rwb-connector-unlock-strip AND .rwb-skills-hero + .rwb-skill-quick-strip.
  const pinnedOccurrences = [...skillsSrc.matchAll(/className="rwb-skills-pinned-head"/g)];
  assert.ok(pinnedOccurrences.length >= 2, 'SkillsWorkspace.tsx must use .rwb-skills-pinned-head for both Skills and Connectors');

  assert.match(
    skillsSrc,
    /className="rwb-skills-pinned-head"[\s\S]*?className="rwb-skills-hero"[\s\S]*?className="rwb-connector-unlock-strip"/,
    'Connectors .rwb-skills-pinned-head must wrap .rwb-skills-hero and .rwb-connector-unlock-strip',
  );
  assert.match(
    skillsSrc,
    /className="rwb-skills-pinned-head"[\s\S]*?className="rwb-skills-hero"[\s\S]*?className="rwb-skill-quick-strip"/,
    'Skills .rwb-skills-pinned-head must wrap .rwb-skills-hero and .rwb-skill-quick-strip',
  );

  const pinnedRules = findCssRules(phase3SkillsCss, /^\.rwb-skills-pinned-head$/);
  assert.ok(pinnedRules.length > 0, 'phase3-skills-reports.css must define .rwb-skills-pinned-head');
  const pinnedDecls = parseDeclarations(pinnedRules.map((r) => r.body).join(';'));
  assert.equal(pinnedDecls.get('position'), 'sticky', '.rwb-skills-pinned-head must set position: sticky');
  assert.equal(pinnedDecls.get('top'), '0', '.rwb-skills-pinned-head must set top: 0');
  assert.notEqual(pinnedDecls.get('overflow'), 'hidden', '.rwb-skills-pinned-head must not clip dropdowns with overflow: hidden');
  const pinnedZ = Number(pinnedDecls.get('z-index') || 0);
  assert.ok(pinnedZ > 0, '.rwb-skills-pinned-head must set positive z-index');

  const menuRules = findCssRules(phase3SkillsCss, /^\.rwb-skills-create-menu$/);
  assert.ok(menuRules.length > 0, 'phase3-skills-reports.css must define .rwb-skills-create-menu');
  const menuZ = Number(parseDeclarations(menuRules[0].body).get('z-index') || 0);
  assert.ok(menuZ >= 40 && menuZ > pinnedZ, `.rwb-skills-create-menu z-index (${menuZ}) must be >= 40 and > pinned-head (${pinnedZ})`);

  const stageRules = findCssRules(phase3SkillsCss, /^\.rwb-skills-stage$/);
  assert.ok(stageRules.length > 0, 'phase3-skills-reports.css must define .rwb-skills-stage');
  for (const r of stageRules) {
    assert.notEqual(
      parseDeclarations(r.body).get('overflow'),
      'hidden',
      '.rwb-skills-stage must not use overflow: hidden (blocks sticky)',
    );
  }
});

test('shared .rwb-sticky-page-head contract is defined in shell.css, resets nested sticky tabs, and applies across all workspaces', () => {
  const shellCss = read('app/research_web/ui_frontend/src/styles/shell.css');
  const phase3SkillsCss = read('app/research_web/ui_frontend/src/styles/phase3-skills-reports.css');
  const settingsPanelCss = read('app/research_web/ui_frontend/src/styles/settings-panel.css');
  const workspacePolishCss = read('app/research_web/ui_frontend/src/styles/workspace-polish.css');

  const stickyHeadRules = findCssRules(shellCss, /\.rwb-sticky-page-head$/);
  assert.ok(stickyHeadRules.length > 0, 'shell.css must define .rwb-sticky-page-head');
  const stickyDecls = parseDeclarations(stickyHeadRules.map((r) => r.body).join(';'));
  assert.equal(stickyDecls.get('position'), 'sticky', '.rwb-sticky-page-head must set position: sticky');
  assert.equal(stickyDecls.get('top'), '0', '.rwb-sticky-page-head must set top: 0');
  const marginDecl = stickyDecls.get('margin') || '';
  const paddingDecl = stickyDecls.get('padding') || '';
  assert.match(marginDecl, /^0\s+/, '.rwb-sticky-page-head must keep margin-top: 0 so Chrome grid sticky does not leave a top peek gap');
  assert.match(marginDecl, /var\(--rwb-page-pad-x\s*,/, '.rwb-sticky-page-head margin must use var(--rwb-page-pad-x, ...) with fallback');
  assert.match(paddingDecl, /var\(--rwb-page-pad-x\s*,/, '.rwb-sticky-page-head padding must use var(--rwb-page-pad-x, ...) with fallback');
  assert.match(
    workspacePolishCss,
    /\.page-content:not\(:has\(\.rwb-skills-split\)\):has\(\.rwb-sticky-page-head\)\s*\{[^}]*--rwb-page-pad-top:\s*0rem;/,
    'workspace-polish.css must zero --rwb-page-pad-top when .page-content hosts .rwb-sticky-page-head',
  );
  assert.match(
    settingsPanelCss,
    /\.rwb-sp-settings-scroll:has\(\.rwb-sticky-page-head\)\s*\{[^}]*padding-top:\s*0;/,
    'settings-panel.css must zero scroll container padding-top when hosting .rwb-sticky-page-head',
  );
  assert.match(
    phase3SkillsCss,
    /\.rwb-skills-stage:has\(>\s*\.rwb-skills-pinned-head\)\s*\{[^}]*padding-top:\s*0;/,
    'phase3-skills-reports.css must zero .rwb-skills-stage padding-top when hosting .rwb-skills-pinned-head',
  );

  const nestedResetRules = findCssRules(
    `${shellCss}\n${phase3SkillsCss}`,
    /\.rwb-sticky-page-head\s+:is\([^)]*\.capability-workspace-subnav[^)]*\.rwb-subnav[^)]*\.report-workspace-tabs[^)]*\)$/,
  );
  assert.ok(
    nestedResetRules.length > 0,
    'shell.css or phase3-skills-reports.css must reset nested .capability-workspace-subnav / .rwb-subnav / .report-workspace-tabs inside .rwb-sticky-page-head',
  );
  const resetDecls = parseDeclarations(nestedResetRules.map((r) => r.body).join(';'));
  assert.equal(resetDecls.get('position'), 'static', 'nested subnav/tabs inside .rwb-sticky-page-head must reset to position: static');

  const intelLegacyBundle = [
    read('app/research_web/ui_frontend/src/IntelLegacyViews.tsx'),
    readTsTree('app/research_web/ui_frontend/src/intel/legacy'),
  ].join('\n');

  const workspaceFiles = [
    'app/research_web/ui_frontend/src/SkillsWorkspace.tsx',
    'app/research_web/ui_frontend/src/ReportsWorkspace.tsx',
    'app/research_web/ui_frontend/src/MarketWorkspace.tsx',
    'app/research_web/ui_frontend/src/AssetWorkspace.tsx',
    'app/research_web/ui_frontend/src/SimulationWorkspace.tsx',
    'app/research_web/ui_frontend/src/EventLabSection.tsx',
    'app/research_web/ui_frontend/src/OperationsWorkspace.tsx',
    'app/research_web/ui_frontend/src/ProgressWorkspace.tsx',
    'app/research_web/ui_frontend/src/AccountHistoryWorkspace.tsx',
  ];
  for (const rel of workspaceFiles) {
    const src = read(rel);
    assert.ok(src.includes('rwb-sticky-page-head'), `${rel} must apply .rwb-sticky-page-head to pinned top header/toolbar`);
  }
  assert.ok(
    intelLegacyBundle.includes('rwb-sticky-page-head'),
    'IntelLegacyViews.tsx / intel/legacy/* must apply .rwb-sticky-page-head to pinned top header/toolbar',
  );

  // Preserve .discovery-page > .intel-page-header / .intel-page > .intel-page-header direct-child selector contract.
  assert.match(
    intelLegacyBundle,
    /<div className="intel-page hot-reader">\s*<header className="intel-page-header\b[^"]*">/,
    'IntelLegacyViews.tsx / intel/legacy/* must keep <header className="intel-page-header ..."> as a direct child of .intel-page',
  );
});

function collectShellSourceFiles(sourceRoot) {
  const suffixes = new Set(['.css', '.json', '.md', '.mjs', '.ts', '.tsx', '.txt']);
  const files = [];
  function walk(dir) {
    const entries = fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name));
    for (const entry of entries) {
      if (entry.name.startsWith('.')) continue;
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        if (entry.name === 'node_modules') continue;
        walk(full);
      } else if (entry.isFile() && suffixes.has(path.extname(entry.name))) {
        files.push(full);
      }
    }
  }
  walk(sourceRoot);
  return files.sort();
}

function sha256File(filePath) {
  return createHash('sha256').update(fs.readFileSync(filePath)).digest('hex');
}

test('compiled shell-dist/shell.css includes pinned header classes and build.json matches ui_frontend SHA-256', (t) => {
  const compiledCssPath = path.resolve(abs('app/research_web/ui/shell-dist/shell.css').pathname);
  const manifestPath = path.resolve(abs('app/research_web/ui/shell-dist/build.json').pathname);
  if (!fs.existsSync(compiledCssPath) || !fs.existsSync(manifestPath)) {
    if (process.env.RWB_REQUIRE_SHELL_DIST === '1') {
      assert.fail('RWB_REQUIRE_SHELL_DIST=1 is set but app/research_web/ui/shell-dist/ is missing');
    }
    t.skip('app/research_web/ui/shell-dist/ is gitignored and not built in this checkout');
    return;
  }
  const compiledCss = read('app/research_web/ui/shell-dist/shell.css');
  assert.ok(compiledCss.includes('.rwb-skills-pinned-head'), 'shell-dist/shell.css must include .rwb-skills-pinned-head');
  assert.ok(compiledCss.includes('.rwb-sticky-page-head'), 'shell-dist/shell.css must include .rwb-sticky-page-head');

  const manifest = JSON.parse(read('app/research_web/ui/shell-dist/build.json'));
  assert.equal(manifest.schema_version, 1);

  const sourceRoot = path.resolve(abs('app/research_web/ui_frontend').pathname);
  const sourceFiles = collectShellSourceFiles(sourceRoot);
  const identity = {};
  for (const absFile of sourceFiles) {
    const relPosix = path.relative(sourceRoot, absFile).split(path.sep).join('/');
    identity[relPosix] = sha256File(absFile);
  }
  const sortedKeys = Object.keys(identity).sort();
  // Match Python's json.dumps(identity, sort_keys=True) separators (", ", ": ") used by shell_assets.py.
  const pythonJson = `{${sortedKeys.map((k) => `${JSON.stringify(k)}: ${JSON.stringify(identity[k])}`).join(', ')}}`;
  const expectedSourceSha = createHash('sha256').update(pythonJson).digest('hex');
  assert.equal(
    manifest.source_sha256,
    expectedSourceSha,
    'shell-dist/build.json source_sha256 must match current ui_frontend/ source files',
  );

  for (const bundleFile of ['shell.js', 'shell.css', 'THIRD_PARTY_LICENSES.md']) {
    const bundlePath = path.resolve(abs(`app/research_web/ui/shell-dist/${bundleFile}`).pathname);
    assert.equal(
      manifest.files?.[bundleFile],
      sha256File(bundlePath),
      `shell-dist/build.json files.${bundleFile} digest must match compiled file`,
    );
  }
});

test('Gate 2 regressions: edge-to-edge sticky head max-width, narrow Watchlist scroll overrides, and Intel responsive sticky rules', () => {
  const shellCss = read('app/research_web/ui_frontend/src/styles/shell.css');
  const batch4Css = read('app/research_web/ui_frontend/src/styles/batch4-research-depth.css');
  const intelCss = read('app/research_web/ui_frontend/src/styles/phase3-intel.css');
  const intelSrc = read('app/research_web/ui_frontend/src/IntelCalendarWorkspace.tsx');

  // 1. .rwb-sticky-page-head explicitly sets max-width: none so workspace > * { max-width: 100% } never clips edge-to-edge sticky header.
  const stickyRules = findCssRules(shellCss, /^#app\s+\.app-shell\s+#main\s+\.rwb-sticky-page-head$/);
  assert.ok(stickyRules.length > 0, 'shell.css must define #app .app-shell #main .rwb-sticky-page-head');
  const stickyDecls = parseDeclarations(stickyRules.map((r) => r.body).join(';'));
  assert.equal(stickyDecls.get('max-width'), 'none', '.rwb-sticky-page-head must set max-width: none');

  // 2. batch4-research-depth.css @media (max-width: 68rem) Watchlist scroll & sticky toolbar overrides.
  const media68 = /@media\s*\(max-width:\s*68rem\)/;
  const wlChecks = [
    {
      sel: /^#app\s+\.app-shell\s+#main:has\(\.asset-landing-page\.is-watchlist-mode\)$/,
      expected: { 'overflow-y': 'auto' },
    },
    {
      sel: /^#app\s+\.app-shell\s+#main\s+\.page-content:has\(\.asset-landing-page\.is-watchlist-mode\)$/,
      expected: { height: 'auto', overflow: 'visible' },
    },
    {
      sel: /^#app\s+\.app-shell\s+#main\s+\.asset-landing-page\.is-watchlist-mode$/,
      expected: { height: 'auto', overflow: 'visible' },
    },
    {
      sel: /^#app\s+\.app-shell\s+#main\s+section\.asset-wl-terminal$/,
      expected: { overflow: 'visible' },
    },
    {
      sel: /^#app\s+\.app-shell\s+#main\s+\.asset-wl-main$/,
      expected: { overflow: 'visible' },
    },
    {
      sel: /^#app\s+\.app-shell\s+#main\s+\.asset-wl-toolbar$/,
      expected: { position: 'sticky', top: '2.625rem' },
    },
  ];
  for (const { sel, expected } of wlChecks) {
    const matched = findCssRules(batch4Css, sel, media68);
    assert.ok(matched.length > 0, `batch4-research-depth.css @media (max-width: 68rem) missing ${sel}`);
    const decls = parseDeclarations(matched.map((r) => r.body).join(';'));
    for (const [prop, val] of Object.entries(expected)) {
      assert.equal(decls.get(prop), val, `${sel} under @media (max-width: 68rem) must set ${prop}: ${val}`);
    }
  }

  // 3. IntelWorkspace Page 4 Unified Calendar uses single-row .rwb-cal2-header + .rwb-cal2-tabs-list, and phase3-intel.css @media (max-width: 48rem) wraps/shrinks subnav.
  assert.match(
    intelSrc,
    /data-calendar-workspace="true"[\s\S]*?className="rwb-cal2-header"[\s\S]*?className="rwb-cal2-tabs-list"/,
    'IntelWorkspace.tsx Page 4 Unified Calendar must render .rwb-cal2-header and .rwb-cal2-tabs-list',
  );
  const media48 = /@media\s*\(max-width:\s*48rem\)/;
  for (const { sel, prop, val } of [
    { sel: /^#app\s+\.app-shell\s+#main\s+\[data-rwb-react-intel="true"\]\s+\.rwb-wl-subnav$/, prop: 'flex-wrap', val: 'wrap' },
    { sel: /^#app\s+\.app-shell\s+#main\s+\[data-rwb-react-intel="true"\]\s+\.rwb-wl-subnav-links$/, prop: 'min-inline-size', val: '0' },
    { sel: /^#app\s+\.app-shell\s+#main\s+\[data-rwb-react-intel="true"\]\s+\.rwb-wl-subnav-right$/, prop: 'min-inline-size', val: '0' },
    { sel: /^#app\s+\.app-shell\s+#main\s+\[data-rwb-react-intel="true"\]\s+\.rwb-wl-subnav-search$/, prop: 'min-inline-size', val: '0' },
  ]) {
    const matched = findCssRules(intelCss, sel, media48);
    assert.ok(matched.length > 0, `phase3-intel.css @media (max-width: 48rem) missing ${sel}`);
    const decls = parseDeclarations(matched.map((r) => r.body).join(';'));
    assert.equal(decls.get(prop), val, `${sel} under @media (max-width: 48rem) must set ${prop}: ${val}`);
  }

  // 4. phase3-intel.css @media (max-width: 68rem) resets .rwb-news-sidebar sticky/overflow.
  const newsSidebar68 = findCssRules(
    intelCss,
    /^#app\s+\.app-shell\s+#main\s+\[data-rwb-react-intel="true"\]\s+\.rwb-news-sidebar$/,
    media68,
  );
  assert.ok(newsSidebar68.length > 0, 'phase3-intel.css @media (max-width: 68rem) must reset .rwb-news-sidebar');
  const newsDecls = parseDeclarations(newsSidebar68.map((r) => r.body).join(';'));
  assert.equal(newsDecls.get('position'), 'static');
  assert.equal(newsDecls.get('max-block-size'), 'none');
  assert.equal(newsDecls.get('overflow'), 'visible');

  // 5. phase3-intel.css @media (max-height: 46rem) aligns .rwb-hot-switcher and .rwb-hot-detail-right to top: 2.625rem.
  const mediaHeight46 = /@media\s*\(max-height:\s*46rem\)/;
  for (const sel of [
    /^#app\s+\.app-shell\s+#main\s+\[data-rwb-react-intel="true"\]\s+\.rwb-hot-switcher$/,
    /^#app\s+\.app-shell\s+#main\s+\[data-rwb-react-intel="true"\]\s+\.rwb-hot-detail-right$/,
  ]) {
    const matched = findCssRules(intelCss, sel, mediaHeight46);
    assert.ok(matched.length > 0, `phase3-intel.css @media (max-height: 46rem) missing ${sel}`);
    const decls = parseDeclarations(matched.map((r) => r.body).join(';'));
    assert.equal(decls.get('top'), '2.625rem', `${sel} under @media (max-height: 46rem) must set top: 2.625rem`);
  }
});

test('skills source and institute group filters round-trip cleanly via URL hash across reloads', async () => {
  const { parseRoute } = await import('../../app/research_web/ui/core.mjs');
  const { capabilityWorkspaceHash } = await import('../../app/research_web/ui/capability-workspace.mjs');

  assert.equal(capabilityWorkspaceHash('skill', 'library'), '#/skills?kind=skill');
  assert.equal(capabilityWorkspaceHash('skill', 'library', { source: 'all', group: 'all' }), '#/skills?kind=skill');
  assert.equal(capabilityWorkspaceHash('skill', 'library', { source: 'mine' }), '#/skills?kind=skill&source=mine');
  assert.equal(
    capabilityWorkspaceHash('skill', 'library', { source: 'builtin', group: 'macro' }),
    '#/skills?kind=skill&source=builtin&group=macro',
  );

  const defaultRoute = parseRoute('#/skills?kind=skill');
  assert.equal(Object.hasOwn(defaultRoute, 'capabilitySource'), false);
  assert.equal(Object.hasOwn(defaultRoute, 'capabilityGroup'), false);

  const mineRoute = parseRoute('#/skills?kind=skill&source=mine');
  assert.equal(mineRoute.page, 'skills');
  assert.equal(mineRoute.capabilityKind, 'skill');
  assert.equal(mineRoute.capabilityView, 'library');
  assert.equal(mineRoute.capabilitySource, 'mine');
  assert.equal(Object.hasOwn(mineRoute, 'capabilityGroup'), false);

  const groupedRoute = parseRoute('#/skills?kind=skill&source=builtin&group=macro');
  assert.equal(groupedRoute.capabilitySource, 'builtin');
  assert.equal(groupedRoute.capabilityGroup, 'macro');

  const invalidRoute = parseRoute('#/skills?kind=skill&source=evil&group=../bad');
  assert.equal(Object.hasOwn(invalidRoute, 'capabilitySource'), false);
  assert.equal(Object.hasOwn(invalidRoute, 'capabilityGroup'), false);
});

test('IntelWorkspace search bars share persistent IntelSearchBox history across discovery, hot, research, and calendar', () => {
  const intelSrc = [
    read('app/research_web/ui_frontend/src/IntelNewsWorkspace.tsx'),
    read('app/research_web/ui_frontend/src/IntelResearchWorkspace.tsx'),
    read('app/research_web/ui_frontend/src/IntelCalendarWorkspace.tsx'),
    read('app/research_web/ui_frontend/src/IntelLegacyViews.tsx'),
    readTsTree('app/research_web/ui_frontend/src/intel'),
  ].join('\n');
  const intelCss = read('app/research_web/ui_frontend/src/styles/phase3-intel.css');

  assert.match(intelSrc, /INTEL_SEARCH_HISTORY_STORAGE_KEY\s*=\s*'rwb\.intel\.searchHistory\.v1'/);
  for (const scope of ['discovery', 'hot', 'research', 'calendar']) {
    assert.match(intelSrc, new RegExp(`<IntelSearchBox[\\s\\S]*?scope="${scope}"`), `IntelWorkspace must wire IntelSearchBox for ${scope}`);
  }
  assert.match(intelSrc, /data-intel-search-history=/);
  assert.match(intelSrc, /data-intel-search-history-clear=/);
  assert.match(intelSrc, /className="rwb-search-clear-btn"/);
  assert.match(intelCss, /\.rwb-intel-search-history\s*\{/);
  assert.match(intelCss, /\.rwb-wl-subnav-search\s*\{[^}]*overflow:\s*visible;/);
});

test('app.mjs stays within the 256 KiB WEB_TEXT_MAX_BYTES health-check budget', () => {
  const appBytes = fs.statSync(abs('app/research_web/ui/app.mjs')).size;
  assert.ok(
    appBytes <= 256 * 1024,
    `app.mjs (${appBytes} bytes) exceeds 256 KiB WEB_TEXT_MAX_BYTES health-check limit`,
  );
  assert.ok(fs.existsSync(abs('app/research_web/ui/asset-live-runtime.mjs')));
});

test('Capabilities workspace reuses global gliding SegmentedControl/Tabs/CopyableCode, enforces GPU-only zero-CLS motion, and fixes CTA/Plugins polish', () => {
  const skillsSrc = readSkillsBundle();
  const componentsSrc = read('app/research_web/ui_frontend/src/components.tsx');
  const shellCss = read('app/research_web/ui_frontend/src/styles/shell.css');
  const phase3SkillsCss = read('app/research_web/ui_frontend/src/styles/phase3-skills-reports.css');
  const settingsCss = read('app/research_web/ui_frontend/src/styles/settings-panel.css');

  // Global component reuse (no wild local SegmentedControl/CopyableCode replacements)
  assert.equal(skillsSrc.includes('function GlidingSegControl'), false);
  assert.equal(skillsSrc.includes('function CopyableIdChip'), false);
  assert.match(componentsSrc, /export function CopyableCode\(/);
  assert.match(componentsSrc, /export function notifyToast\(/);
  assert.match(skillsSrc, /<SegmentedControl[\s\S]*?gliding/);
  assert.match(skillsSrc, /<Tabs[\s\S]*?gliding/);
  assert.match(skillsSrc, /<CopyableCode/);

  // Primary CTA contrast & plugins single-row alignment
  assert.match(skillsSrc, /className="rwb-button rwb-skills-btn-primary"\s+data-variant="primary"/);
  assert.match(phase3SkillsCss, /a\.rwb-button\.rwb-skills-btn-primary/);
  assert.match(phase3SkillsCss, /\.rwb-skills-workspace\s+\.plugin-import\s+label:not\(\.rwb-sp-file-trigger\)/);
  const pluginPrimaryRules = findCssRules(settingsCss, /\.rwb-sp-plugins\s+\.button\.primary$/);
  assert.ok(pluginPrimaryRules.length > 0);
  assert.ok(
    pluginPrimaryRules.some((r) => {
      const decls = parseDeclarations(r.body);
      return decls.get('background') === 'transparent' && decls.get('color')?.includes('var(--text)');
    }),
    'settings-panel.css .rwb-sp-plugins .button.primary must use borderless transparent high-contrast text',
  );

  // Zero-CLS GPU motion & reduced-motion contracts
  const gliderRules = findCssRules(shellCss, /^\.rwb-glider-pill$/);
  assert.ok(gliderRules.length > 0);
  const gliderTransition = parseDeclarations(gliderRules[0].body).get('transition') || '';
  assert.equal(/\bwidth\b/.test(gliderTransition), false, '.rwb-glider-pill must not transition width (CLS/reflow)');
  const searchRules = findCssRules(phase3SkillsCss, /^\.rwb-skills-workspace\s+\.rwb-search-box$/);
  assert.ok(searchRules.length > 0);
  const searchTransition = parseDeclarations(searchRules[0].body).get('transition') || '';
  assert.equal(/\b(width|flex-basis)\b/.test(searchTransition), false, 'search box must not animate width/flex-basis');

  assert.match(phase3SkillsCss, /@starting-style\s*\{[\s\S]*?capability-preview-dialog\[open\]/);
  assert.match(phase3SkillsCss, /capability-preview-dialog\[data-closing='true'\]/);
  assert.match(phase3SkillsCss, /animation-fill-mode|backwards/);

  // No global '/' hijack & readable source labels
  assert.equal(skillsSrc.includes('rwb-skills-search-kbd'), false);
  for (const key of ['ext_sec_edgar', 'ext_registry', 'ext_sw_crowding']) {
    assert.ok(skillsSrc.includes(`${key}:`), `DATAHUB_SOURCE_LABELS must map ${key}`);
  }

  // Plan B symmetrical left-rail state/source shortcuts & clean hero header
  const bridgeSrc = read('app/research_web/ui/skills-reports-bridge.mjs');
  assert.match(bridgeSrc, /const catalogEntries = filterCapabilityWorkspaceEntries\(/);
  assert.match(bridgeSrc, /\bcatalogEntries,/);
  assert.match(skillsSrc, /data-rail-source="all"/);
  assert.match(skillsSrc, /data-rail-source="mine"/);
  assert.match(skillsSrc, /data-rail-status="all"/);
  assert.match(skillsSrc, /data-rail-status="pending"/);
  assert.equal(/<SegmentedControl[\s\S]{0,120}label="接口可用状态筛选"/.test(skillsSrc), false, 'Connectors hero must not render top-right 3-segment status switcher');
  assert.equal(/<SegmentedControl[\s\S]{0,120}label="来源"/.test(skillsSrc), false, 'Skills hero must not render top-right 3-segment source switcher');
  assert.match(skillsSrc, /全部数据接口均已就绪/);
  assert.equal(skillsSrc.includes('title={`${tool.name} (${tool.id})`}'), false, 'External MCP card title must use data-tooltip');
});
