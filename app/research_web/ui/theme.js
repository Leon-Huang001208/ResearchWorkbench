(function () {
  'use strict';
  const STORAGE_KEY = 'research-web.appearance.v1';
  const normalize = value => ['light', 'dark', 'system'].includes(value) ? value : 'system';
  const APPEARANCE_OPTIONS = Object.freeze({
    glass: ['liquid', 'frosted', 'solid', 'clear'],
    motion: ['system', 'reduced'],
    density: ['comfortable', 'compact'],
    contrast: ['standard', 'high'],
    fontScale: ['default', 'compact', 'large'],
    railMode: ['standard', 'compact'],
  });
  const appearanceKey = name => `rwb.appearance.${name}.v1`;

  function createAppearanceController({ root, storage, log = () => {}, onChange = () => {} }) {
    const preferences = {};
    const set = (name, value, { persist = true, silent = false } = {}) => {
      if (!Object.hasOwn(APPEARANCE_OPTIONS, name)) return;
      const options = APPEARANCE_OPTIONS[name];
      const normalized = options.includes(value) ? value : options[0];
      preferences[name] = normalized;
      root.dataset[name] = normalized;
      if (persist) {
        try { storage?.setItem(appearanceKey(name), normalized); }
        catch { log('appearance_storage_write_failed'); }
      }
      if (!silent) onChange({ type: 'appearance', name, value: normalized, snapshot: { ...preferences } });
      return normalized;
    };
    const reset = ({ persist = true, silent = false } = {}) => {
      for (const name of Object.keys(APPEARANCE_OPTIONS)) {
        set(name, APPEARANCE_OPTIONS[name][0], { persist, silent: true });
      }
      const snapshot = { ...preferences };
      if (!silent) onChange({ type: 'reset', snapshot });
      return snapshot;
    };
    for (const name of Object.keys(APPEARANCE_OPTIONS)) {
      let value;
      try { value = storage?.getItem(appearanceKey(name)); }
      catch { log('appearance_storage_read_failed'); }
      set(name, value, { persist: false, silent: true });
    }
    return {
      get: name => (Object.hasOwn(APPEARANCE_OPTIONS, name) ? preferences[name] : undefined),
      set,
      reset,
      snapshot: () => ({ ...preferences }),
      keys: () => Object.keys(APPEARANCE_OPTIONS),
    };
  }

  function createThemeController({ root, storage, systemDark = false, log = () => {}, onChange = () => {} }) {
    let preference = 'system';
    let osDark = Boolean(systemDark);
    try { preference = normalize(storage?.getItem(STORAGE_KEY)); }
    catch { log('theme_storage_read_failed'); }
    function apply() {
      const resolved = preference === 'system' ? (osDark ? 'dark' : 'light') : preference;
      root.dataset.theme = resolved;
      root.dataset.themePreference = preference;
      root.style.colorScheme = resolved;
      return resolved;
    }
    apply();
    return {
      get preference() { return preference; },
      get resolved() { return root.dataset.theme; },
      setPreference(value, { persist = true, silent = false } = {}) {
        preference = normalize(value);
        if (persist) {
          try { storage?.setItem(STORAGE_KEY, preference); }
          catch { log('theme_storage_write_failed'); }
        }
        const resolved = apply();
        log('theme_changed');
        if (!silent) onChange({ type: 'theme', preference, resolved });
        return resolved;
      },
      setSystemDark(value) {
        osDark = Boolean(value);
        if (preference === 'system') {
          const resolved = apply();
          onChange({ type: 'systemDark', preference, resolved });
        }
      },
    };
  }
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      createThemeController,
      createAppearanceController,
      STORAGE_KEY,
      APPEARANCE_OPTIONS,
      appearanceKey,
    };
    return;
  }
  // Fixed event names only: no storage contents, document text or exception bodies.
  const log = event => console.info('[research-web]', event);
  let storage, system;
  try { storage = window.localStorage; } catch { log('theme_storage_unavailable'); }
  try { system = window.matchMedia('(prefers-color-scheme: dark)'); }
  catch { log('theme_system_preference_unavailable'); }
  const emitChange = detail => {
    try {
      window.dispatchEvent(new CustomEvent('rwb-appearance-change', { detail }));
    } catch {
      // Ignore environments without CustomEvent
    }
  };
  const controller = createThemeController({ root: document.documentElement, storage, systemDark: system?.matches, log, onChange: emitChange });
  const appearance = createAppearanceController({ root: document.documentElement, storage, log, onChange: emitChange });
  const syncControls = () => {
    document.querySelectorAll('[data-theme-option]').forEach(input => {
      input.checked = input.value === controller.preference;
    });
    document.querySelectorAll('select[data-appearance-option]').forEach(select => {
      select.value = appearance.get(select.dataset.appearanceOption);
    });
    document.querySelectorAll('input[data-appearance-option]').forEach(input => {
      const name = input.dataset.appearanceOption;
      if (!Object.hasOwn(APPEARANCE_OPTIONS, name)) return;
      const current = appearance.get(name);
      if (input.type === 'checkbox') {
        const onValue = input.dataset.onValue || APPEARANCE_OPTIONS[name][1] || '';
        input.checked = current === onValue;
      } else {
        input.checked = input.value === current;
      }
    });
  };
  const resetDefaults = () => {
    controller.setPreference('system', { silent: true });
    appearance.reset({ silent: true });
    syncControls();
    emitChange({ type: 'reset', preference: controller.preference, resolved: controller.resolved, snapshot: appearance.snapshot() });
  };
  const applyPreferences = (preferences, { persist = true, silent = false } = {}) => {
    if (preferences && typeof preferences === 'object') {
      if (Object.hasOwn(preferences, 'themePreference')) {
        controller.setPreference(preferences.themePreference, { persist, silent: true });
      }
      for (const name of Object.keys(APPEARANCE_OPTIONS)) {
        if (Object.hasOwn(preferences, name)) {
          appearance.set(name, preferences[name], { persist, silent: true });
        }
      }
    }
    syncControls();
    const snapshot = appearance.snapshot();
    if (!silent) {
      emitChange({ type: 'sync', preference: controller.preference, resolved: controller.resolved, snapshot });
    }
    return { themePreference: controller.preference, ...snapshot };
  };
  window.ResearchWebTheme = { controller, appearance, syncControls, resetDefaults, applyPreferences };
  window.__RWB_APPEARANCE__ = {
    controller,
    appearance,
    syncControls,
    resetDefaults,
    applyPreferences,
    options: APPEARANCE_OPTIONS,
    STORAGE_KEY,
    appearanceKey,
  };
  document.addEventListener('DOMContentLoaded', syncControls, { once: true });
  document.addEventListener('change', event => {
    const target = event.target;
    if (!target || typeof target.matches !== 'function') return;
    if (target.matches('[data-theme-option]')) controller.setPreference(target.value);
    else if (target.matches('select[data-appearance-option]')) {
      appearance.set(target.dataset.appearanceOption, target.value);
    } else if (target.matches('input[data-appearance-option]')) {
      const name = target.dataset.appearanceOption;
      if (!Object.hasOwn(APPEARANCE_OPTIONS, name)) return;
      if (target.type === 'checkbox') {
        const options = APPEARANCE_OPTIONS[name];
        const onValue = target.dataset.onValue || options[1] || '';
        const offValue = target.dataset.offValue || options[0] || '';
        appearance.set(name, target.checked ? onValue : offValue);
      } else {
        appearance.set(name, target.value);
      }
    } else return;
    syncControls();
  });
  const onSystemChange = event => { controller.setSystemDark(event.matches); syncControls(); };
  if (system?.addEventListener) system.addEventListener('change', onSystemChange);
  else if (system?.addListener) system.addListener(onSystemChange);
  window.addEventListener('storage', event => {
    if (!storage || event.storageArea !== storage) return;
    let changed = false;
    if (event.key === STORAGE_KEY || event.key === null) {
      controller.setPreference(event.newValue, { persist: false, silent: true });
      changed = true;
    }
    for (const name of Object.keys(APPEARANCE_OPTIONS)) {
      if (event.key === appearanceKey(name) || event.key === null) {
        appearance.set(name, event.newValue, { persist: false, silent: true });
        changed = true;
      }
    }
    syncControls();
    if (changed) {
      emitChange({ type: 'storage', preference: controller.preference, resolved: controller.resolved, snapshot: appearance.snapshot() });
    }
  });
  const EXTRA_UI_FONTS = {
    system: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Segoe UI', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif",
    hiragino: "'Hiragino Sans GB', 'Helvetica Neue', 'PingFang SC', sans-serif",
    serif: "Georgia, 'Songti SC', 'STSong', 'Noto Serif CJK SC', serif",
    heiti: "'Helvetica Neue', 'Heiti SC', 'STHeiti', sans-serif",
  };
  const EXTRA_NUM_FONTS = {
    sans: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif",
    din: "'DIN Alternate', 'Helvetica Neue', -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', sans-serif",
    'sf-mono': "'SF Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
    menlo: 'Menlo, ui-monospace, monospace',
  };
  const EXTRA_MONO_FONTS = {
    'sf-mono': "'SF Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
    menlo: 'Menlo, ui-monospace, monospace',
    monaco: 'Monaco, ui-monospace, monospace',
    courier: "'Courier New', Courier, monospace",
  };
  function syncExtraAppearance() {
    try {
      const root = document.documentElement;
      const legacyPreset = storage?.getItem('rwb_theme_preset') || 'zinc';
      const lightPreset = storage?.getItem('rwb_theme_preset_light') || legacyPreset;
      const darkPreset = storage?.getItem('rwb_theme_preset_dark') || legacyPreset;
      const activePreset = root.dataset.theme === 'dark' ? darkPreset : lightPreset;
      if (activePreset && activePreset !== 'zinc') root.dataset.themePreset = activePreset;
      else delete root.dataset.themePreset;

      const rawContrastV2 = storage?.getItem('rwb_contrast_v2');
      const rawContrastLegacy = storage?.getItem('rwb_contrast_pct');
      let contrastPct = 50;
      if (rawContrastV2 !== null && rawContrastV2 !== undefined && rawContrastV2 !== '' && Number.isFinite(Number(rawContrastV2))) {
        contrastPct = Math.min(100, Math.max(0, Math.round(Number(rawContrastV2))));
      } else if (rawContrastLegacy !== null && rawContrastLegacy !== undefined && rawContrastLegacy !== '' && Number.isFinite(Number(rawContrastLegacy))) {
        const legacyVal = Number(rawContrastLegacy);
        contrastPct = legacyVal === 100 ? 50 : Math.min(100, Math.max(0, Math.round(((legacyVal - 80) / 50) * 100)));
      }
      const contrastT = contrastPct / 100;
      root.style.setProperty('--rwb-contrast-pct', `${contrastPct}%`);
      root.style.setProperty('--rwb-line-mix', `${Math.round(5 + contrastT * 21)}%`);
      root.style.setProperty('--rwb-control-line-mix', `${Math.round(10 + contrastT * 28)}%`);
      root.style.setProperty('--rwb-muted-mix', `${Math.round(44 + contrastT * 34)}%`);
      if (contrastPct !== 50) root.dataset.contrastCustom = 'on';
      else delete root.dataset.contrastCustom;
      if (contrastPct <= 20) root.dataset.contrastLevel = 'low';
      else if (contrastPct >= 80) root.dataset.contrastLevel = 'high';
      else if (contrastPct >= 65) root.dataset.contrastLevel = 'medium';
      else delete root.dataset.contrastLevel;

      const rawTransStr = storage?.getItem('rwb_glass_transparency');
      const rawLegacyOpacityStr = storage?.getItem('rwb_glass_opacity');
      let transparency = 60;
      if (rawTransStr !== null && rawTransStr !== undefined && rawTransStr !== '' && Number.isFinite(Number(rawTransStr))) {
        transparency = Math.min(100, Math.max(0, Math.round(Number(rawTransStr))));
      } else if (rawLegacyOpacityStr !== null && rawLegacyOpacityStr !== undefined && rawLegacyOpacityStr !== '' && Number.isFinite(Number(rawLegacyOpacityStr))) {
        const legacyOp = Math.min(100, Math.max(12, Number(rawLegacyOpacityStr)));
        transparency = Math.min(100, Math.max(0, Math.round(((100 - legacyOp) / 88) * 100)));
      }
      const t = transparency / 100;
      const glassOpacity = Math.round(100 - t * 88);
      root.style.setProperty('--rwb-glass-opacity', `${glassOpacity}%`);
      root.style.setProperty('--rwb-glass-panel-opacity', `${Math.round(100 - t * 56)}%`);
      root.style.setProperty('--rwb-glass-rail-opacity', `${Math.round(100 - t * 58)}%`);
      root.style.setProperty('--rwb-glass-card-opacity', `${Math.round(100 - t * 64)}%`);
      root.style.setProperty('--rwb-glass-blur', `${Math.round(t * 16)}px`);
      root.style.setProperty('--rwb-glass-sat', `${Math.round(100 + t * 120)}%`);
      root.style.setProperty('--rwb-glass-bright', (1 + t * 0.06).toFixed(3));
      if (rawTransStr !== null || rawLegacyOpacityStr !== null) {
        root.dataset.glass = transparency <= 0 ? 'solid' : transparency >= 45 ? 'liquid' : 'frosted';
      }

      const uiFontKey = storage?.getItem('rwb_ui_font') || 'system';
      const resolvedUiFont = EXTRA_UI_FONTS[uiFontKey] || EXTRA_UI_FONTS.system;
      root.style.fontFamily = resolvedUiFont;
      if (document.body) document.body.style.fontFamily = resolvedUiFont;

      const numFontKey = storage?.getItem('rwb_num_font') || 'sans';
      root.style.setProperty('--font-num', EXTRA_NUM_FONTS[numFontKey] || EXTRA_NUM_FONTS.sans);

      const monoFontKey = storage?.getItem('rwb_mono_font') || 'sf-mono';
      root.style.setProperty('--font-mono', EXTRA_MONO_FONTS[monoFontKey] || EXTRA_MONO_FONTS['sf-mono']);

      const marketColor = storage?.getItem('rwb_market_color') === 'intl' ? 'intl' : 'cn';
      root.dataset.marketColor = marketColor;

      const tabularNums = storage?.getItem('rwb_tabular_nums') === 'off' ? 'off' : 'on';
      root.dataset.tabularNums = tabularNums;
    } catch { /* ignore storage errors */ }
  }
  syncExtraAppearance();
  if (!document.body && typeof document.addEventListener === 'function') {
    document.addEventListener('DOMContentLoaded', syncExtraAppearance, { once: true });
  }
  window.addEventListener('rwb-appearance-change', syncExtraAppearance);
})();
