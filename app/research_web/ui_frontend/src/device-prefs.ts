/**
 * R30.8C Account vs Device Preference Separation + R30.3C Startup Priority Resolver
 * + R30.1C Pinable Favorites Store.
 *
 * Account-synced state:
 *   - pinnedFavorites (business & management shortcuts)
 *   - namedViews
 *   - startup preference (default home / restore last / optional Today view)
 *   - personal display preferences (theme, chart style, font scale, density)
 *
 * Device-local state (never synced across devices):
 *   - sidebar/panel widths
 *   - temporary per-page filters
 *   - unsaved draft location markers
 *   - lastVisitedRoute, recentItems, searchHints (scrubbed on revocation)
 */

export type StartupMode = 'default' | 'restore_last' | 'overview' | 'today';

export interface PinnedFavoriteItem {
  id: string;
  label: string;
  href: string;
  icon?: string;
  category: 'business' | 'management' | 'capability' | 'custom';
  resourceId?: string;
  pinnedAt: string;
}

export interface NamedViewItem {
  id: string;
  label: string;
  href: string;
  resourceId?: string;
  updatedAt: string;
}

export interface StartupPreference {
  mode: StartupMode;
  defaultHome: string;
  restoreLastView: boolean;
}

export interface PersonalDisplayPrefs {
  themePreference: 'system' | 'light' | 'dark';
  chartStyle: 'cn' | 'intl';
  fontScale: 'compact' | 'default' | 'large';
  density: 'comfortable' | 'compact';
}

export interface AccountPreferences {
  schemaVersion: 1;
  accountId: string;
  revision: number;
  pinnedFavorites: PinnedFavoriteItem[];
  namedViews: NamedViewItem[];
  startup: StartupPreference;
  personalPrefs: PersonalDisplayPrefs;
  updatedAt: string;
}

export interface DraftLocationMarker {
  route: string;
  documentId?: string;
  paragraphId?: string;
  resourceId?: string;
  savedAt: string;
}

export interface RecentReferenceItem {
  id?: string;
  resourceId?: string;
  href: string;
  label: string;
  group: string;
  visitedAt?: string;
}

export interface SearchHintItem {
  id?: string;
  resourceId?: string;
  label: string;
  href: string;
}

export interface DeviceLayoutState {
  schemaVersion: 1;
  deviceId: string;
  sidebarWidth: number | null;
  contextPanelWidth: number | null;
  tempFilters: Record<string, Record<string, string>>;
  unsavedDraftLocations: Record<string, DraftLocationMarker>;
  lastVisitedRoute: string | null;
  recentItems: RecentReferenceItem[];
  searchHints: SearchHintItem[];
  updatedAt: string;
}

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem?(key: string): void;
}

export interface StartupResolutionInput {
  initialHash?: string;
  accountPrefs: AccountPreferences;
  deviceLayout: DeviceLayoutState;
  canAccessRoute?: (href: string) => boolean;
}

export interface StartupResolutionResult {
  targetHash: string;
  source: 'deep_link' | 'restore_last' | 'overview' | 'today' | 'default_home';
  permissionChecked: boolean;
  deniedFallback: boolean;
  reason?: string;
}

export interface PurgeRevokedResult {
  purgedCount: number;
  purgedTitlesCount: number;
  scrubbedKeys: string[];
  accountPrefs: AccountPreferences;
  deviceLayout: DeviceLayoutState;
}

export interface AccountPrefsMergeResult {
  merged: AccountPreferences;
  hadConflict: boolean;
  conflictFields: string[];
}

export const ACCOUNT_PREFS_PREFIX = 'rwb.account_prefs.v1.';
export const DEVICE_LAYOUT_PREFIX = 'rwb.device_layout.v1.';
export const DEVICE_ID_KEY = 'rwb.device_id.v1';
export const LEGACY_RECENT_VISITS_KEY = 'rwb.cmdk.recent.v1';
export const PREFS_CHANGE_EVENT = 'rwb-ia-prefs-change';

const DEFAULT_FALLBACK_HOME = '#/market';

export const DEFAULT_HOME_CHOICES: ReadonlyArray<{ href: string; label: string }> = [
  { href: '#/fingpt?view=ask', label: 'FinGPT' },
  { href: '#/market', label: '市场全景' },
  { href: '#/overview', label: '总览' },
  { href: '#/assets/search', label: '全市场看盘' },
  { href: '#/intel/discovery', label: '实时资讯' },
  { href: '#/frameworks', label: '今日裁决' },
  { href: '#/simulation/macro', label: '宏观与配置' },
  { href: '#/reports', label: '报告工作台' },
  { href: '#/delivery', label: '成果交付中心' },
  { href: '#/topics', label: '研究专题' },
  { href: '#/skills', label: '能力中心' },
];

const LEGACY_HOME_ALIASES: Record<string, string> = {
  '#/today': '#/overview',
  '#/assets': '#/assets/search',
  '#/simulation/etf': '#/simulation/macro',
  '#/fingpt': '#/fingpt?view=ask',
};

export function normalizeDefaultHomeValue(raw?: string | null): string {
  const href = String(raw || '').trim();
  const target = LEGACY_HOME_ALIASES[href] || href;
  return DEFAULT_HOME_CHOICES.some((choice) => choice.href === target) ? target : DEFAULT_FALLBACK_HOME;
}

// Account preferences have a legacy mirror. Never import another account's mirror.
const LEGACY_HOME_OWNER = 'rwb_default_home_owner';

export function applyStartupDefaultHome(reportWorkflowsAllowed: boolean): void {
  if (typeof window === 'undefined' || !window.location || normalizeRouteHashValue(window.location.hash)) return;
  // Settings and Today historically key UI preferences by the account username.
  const { __RWB_ACCOUNT__: account } = globalThis as { __RWB_ACCOUNT__?: { username?: string } };
  const prefs = readAccountPreferences(account?.username || undefined);
  const home = normalizeDefaultHomeValue(prefs.startup.defaultHome);
  const { targetHash } = resolveStartupRoute({
    accountPrefs: { ...prefs, startup: { ...prefs.startup, defaultHome: home } },
    // No account ownership can be established for the old shared device history.
    deviceLayout: defaultDeviceLayoutState(),
    canAccessRoute: (href) => href !== '#/reports' || reportWorkflowsAllowed,
  });
  if (targetHash === DEFAULT_FALLBACK_HOME) return;
  if (window.history?.replaceState) window.history.replaceState(window.history.state, '', targetHash);
  else window.location.hash = targetHash;
}

export const PINNABLE_SHORTCUT_PRESETS: ReadonlyArray<Omit<PinnedFavoriteItem, 'pinnedAt'>> = [
  { id: 'overview', label: '总览', href: '#/overview', icon: 'calendar', category: 'business' },
  { id: 'market', label: '市场全景', href: '#/market', icon: 'navMarket', category: 'business' },
  { id: 'assets', label: '自选终端', href: '#/assets', icon: 'navAssets', category: 'business' },
  { id: 'intel-discovery', label: '实时资讯', href: '#/intel/discovery', icon: 'navIntel', category: 'business' },
  { id: 'frameworks', label: '今日裁决', href: '#/frameworks', icon: 'navLogic', category: 'business' },
  { id: 'simulation-journal', label: '持仓与风控', href: '#/simulation/journal', icon: 'listChecks', category: 'business' },
  { id: 'reports', label: '报告工作台', href: '#/reports', icon: 'navReports', category: 'business' },
  { id: 'skills', label: '能力中心', href: '#/skills', icon: 'navCapability', category: 'capability' },
  { id: 'mgmt-data', label: '数据源与质量', href: '#/settings/data', icon: 'database', category: 'management' },
  { id: 'mgmt-channels', label: '通知渠道', href: '#/settings/channels', icon: 'send', category: 'management' },
  { id: 'mgmt-operations', label: '运行与用量', href: '#/settings/operations', icon: 'gauge', category: 'management' },
  { id: 'mgmt-model', label: '模型服务', href: '#/settings/model', icon: 'cpu', category: 'management' },
  { id: 'mgmt-general', label: '管理中心', href: '#/settings/general', icon: 'settings', category: 'management' },
];

function defaultStorage(): StorageLike | null {
  try {
    return typeof window !== 'undefined' && window.localStorage ? window.localStorage : null;
  } catch {
    return null;
  }
}

export function resolveCurrentAccountId(override?: string | null): string {
  if (override && override.trim()) return override.trim();
  const g = globalThis as { __RWB_USER_ID__?: string; __RWB_ACCOUNT__?: { id?: string; username?: string } };
  const raw = g.__RWB_USER_ID__ || g.__RWB_ACCOUNT__?.id || g.__RWB_ACCOUNT__?.username || 'single-user';
  return String(raw || 'single-user').trim() || 'single-user';
}

export function resolveCurrentDeviceId(storage: StorageLike | null = defaultStorage()): string {
  try {
    const existing = storage?.getItem(DEVICE_ID_KEY);
    if (existing && /^[a-zA-Z0-9_-]{4,64}$/.test(existing)) return existing;
    const generated = `dev-${Math.random().toString(36).slice(2, 10)}`;
    storage?.setItem(DEVICE_ID_KEY, generated);
    return generated;
  } catch {
    return 'dev-ephemeral';
  }
}

export function normalizeRouteHashValue(raw?: string | null): string {
  const trimmed = String(raw || '').trim();
  if (!trimmed || trimmed === '#' || trimmed === '#/') return '';
  if (trimmed.startsWith('#/')) return trimmed;
  if (trimmed.startsWith('/')) return `#${trimmed}`;
  if (trimmed.startsWith('#')) return `#/${trimmed.slice(1)}`;
  return `#/${trimmed}`;
}

export function isValidAppRouteHash(raw?: string | null): boolean {
  const normalized = normalizeRouteHashValue(raw);
  if (!normalized) return false;
  return /^#\/[a-z0-9][a-z0-9_/-]*(?:\?[^\s#]*)?$/i.test(normalized);
}

export function extractResourceIdFromHref(href?: string | null): string | null {
  const normalized = normalizeRouteHashValue(href);
  if (!normalized) return null;
  const [pathPart, queryPart = ''] = normalized.slice(2).split('?');
  const params = new URLSearchParams(queryPart);
  for (const key of ['session', 'dossier', 'run', 'event', 'resource', 'doc']) {
    const val = (params.get(key) || '').trim();
    if (val) return val;
  }
  const segments = pathPart.split('/').filter(Boolean);
  if (segments[0] === 'reports' && segments[1]) return segments[1];
  if (segments[0] === 'frameworks' && (segments[1] === 'entities' || segments[1] === 'themes') && segments[2]) {
    try {
      return decodeURIComponent(segments[2]);
    } catch {
      return segments[2];
    }
  }
  return null;
}

export function defaultAccountPreferences(accountId = resolveCurrentAccountId()): AccountPreferences {
  return {
    schemaVersion: 1,
    accountId,
    revision: 0,
    pinnedFavorites: [],
    namedViews: [],
    startup: {
      mode: 'default',
      defaultHome: DEFAULT_FALLBACK_HOME,
      restoreLastView: false,
    },
    personalPrefs: {
      themePreference: 'system',
      chartStyle: 'cn',
      fontScale: 'default',
      density: 'comfortable',
    },
    updatedAt: new Date(0).toISOString(),
  };
}

export function defaultDeviceLayoutState(deviceId = 'dev-local'): DeviceLayoutState {
  return {
    schemaVersion: 1,
    deviceId,
    sidebarWidth: null,
    contextPanelWidth: null,
    tempFilters: {},
    unsavedDraftLocations: {},
    lastVisitedRoute: null,
    recentItems: [],
    searchHints: [],
    updatedAt: new Date(0).toISOString(),
  };
}

function accountStorageKey(accountId: string): string {
  return `${ACCOUNT_PREFS_PREFIX}${encodeURIComponent(accountId)}`;
}

function deviceStorageKey(deviceId: string): string {
  return `${DEVICE_LAYOUT_PREFIX}${encodeURIComponent(deviceId)}`;
}

function emitPrefsChange(detail: { scope: 'account' | 'device' | 'revocation'; accountId?: string }): void {
  try {
    if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
      window.dispatchEvent(new CustomEvent(PREFS_CHANGE_EVENT, { detail }));
    }
  } catch {
    /* ignore in headless environments */
  }
}

export function readAccountPreferences(
  accountId: string = resolveCurrentAccountId(),
  storage: StorageLike | null = defaultStorage(),
): AccountPreferences {
  const base = defaultAccountPreferences(accountId);
  try {
    const raw = storage?.getItem(accountStorageKey(accountId));
    const parsed = raw ? (JSON.parse(raw) as Partial<AccountPreferences>) : null;
    const legacyOwner = storage?.getItem(LEGACY_HOME_OWNER);
    const ownsLegacy = !legacyOwner || legacyOwner === accountId;
    const legacyHome = ownsLegacy ? storage?.getItem('rwb_default_home') || '' : '';
    const legacyRemember = ownsLegacy ? storage?.getItem('rwb_remember_last_page') : null;
    const legacyTheme = storage?.getItem('research-web.appearance.v1');
    const legacyMarketColor = storage?.getItem('rwb_market_color');
    const legacyFontScale = storage?.getItem('rwb.appearance.fontScale.v1');
    const legacyDensity = storage?.getItem('rwb.appearance.density.v1');

    const defaultHome = isValidAppRouteHash(parsed?.startup?.defaultHome)
      ? normalizeRouteHashValue(parsed?.startup?.defaultHome)
      : isValidAppRouteHash(legacyHome)
        ? normalizeRouteHashValue(legacyHome)
        : base.startup.defaultHome;

    const restoreLastView =
      typeof parsed?.startup?.restoreLastView === 'boolean'
        ? parsed.startup.restoreLastView
        : legacyRemember === 'on';

    const mode: StartupMode =
      parsed?.startup?.mode === 'overview' || parsed?.startup?.mode === 'today' || parsed?.startup?.mode === 'restore_last' || parsed?.startup?.mode === 'default'
        ? parsed.startup.mode === 'today'
          ? 'overview'
          : parsed.startup.mode
        : defaultHome === '#/overview' || defaultHome === '#/today'
          ? 'overview'
          : restoreLastView
            ? 'restore_last'
            : 'default';

    const themePref = parsed?.personalPrefs?.themePreference || legacyTheme;
    const chartStyle = parsed?.personalPrefs?.chartStyle || legacyMarketColor;
    const fontScale = parsed?.personalPrefs?.fontScale || legacyFontScale;
    const density = parsed?.personalPrefs?.density || legacyDensity;

    return {
      schemaVersion: 1,
      accountId,
      revision: typeof parsed?.revision === 'number' && Number.isFinite(parsed.revision) ? parsed.revision : 0,
      pinnedFavorites: Array.isArray(parsed?.pinnedFavorites)
        ? parsed.pinnedFavorites.filter((item): item is PinnedFavoriteItem => Boolean(item && item.id && item.label && isValidAppRouteHash(item.href)))
        : [],
      namedViews: Array.isArray(parsed?.namedViews)
        ? parsed.namedViews.filter((item): item is NamedViewItem => Boolean(item && item.id && item.label && isValidAppRouteHash(item.href)))
        : [],
      startup: {
        mode,
        defaultHome,
        restoreLastView,
      },
      personalPrefs: {
        themePreference: themePref === 'light' || themePref === 'dark' ? themePref : 'system',
        chartStyle: chartStyle === 'intl' ? 'intl' : 'cn',
        fontScale: fontScale === 'compact' || fontScale === 'large' ? fontScale : 'default',
        density: density === 'compact' ? 'compact' : 'comfortable',
      },
      updatedAt: typeof parsed?.updatedAt === 'string' ? parsed.updatedAt : base.updatedAt,
    };
  } catch {
    return base;
  }
}

export function saveAccountPreferences(
  prefs: AccountPreferences,
  storage: StorageLike | null = defaultStorage(),
): AccountPreferences {
  const next: AccountPreferences = {
    ...prefs,
    schemaVersion: 1,
    revision: Math.max(0, Math.floor(prefs.revision || 0)) + 1,
    updatedAt: new Date().toISOString(),
  };
  try {
    storage?.setItem(accountStorageKey(next.accountId), JSON.stringify(next));
    // Keep legacy general-settings keys synchronized for SettingsWorkbench compatibility.
    const homeToSync =
      next.startup.mode === 'overview' || next.startup.mode === 'today'
        ? '#/overview'
        : normalizeDefaultHomeValue(next.startup.defaultHome);
    storage?.setItem(LEGACY_HOME_OWNER, next.accountId);
    storage?.setItem('rwb_default_home', homeToSync);
    storage?.setItem('rwb_remember_last_page', next.startup.restoreLastView ? 'on' : 'off');
  } catch {
    /* ignore storage quota/privacy failures */
  }
  emitPrefsChange({ scope: 'account', accountId: next.accountId });
  return next;
}

export function togglePinnedFavorite(
  item: Omit<PinnedFavoriteItem, 'pinnedAt'>,
  accountId: string = resolveCurrentAccountId(),
  storage: StorageLike | null = defaultStorage(),
): { pinned: boolean; favorites: PinnedFavoriteItem[]; prefs: AccountPreferences } {
  const current = readAccountPreferences(accountId, storage);
  const normalizedHref = normalizeRouteHashValue(item.href);
  const exists = current.pinnedFavorites.some((f) => f.id === item.id || f.href === normalizedHref);
  const nextFavorites = exists
    ? current.pinnedFavorites.filter((f) => f.id !== item.id && f.href !== normalizedHref)
    : [
        ...current.pinnedFavorites,
        {
          ...item,
          href: normalizedHref,
          pinnedAt: new Date().toISOString(),
        },
      ];
  const saved = saveAccountPreferences(
    {
      ...current,
      pinnedFavorites: nextFavorites,
    },
    storage,
  );
  return { pinned: !exists, favorites: saved.pinnedFavorites, prefs: saved };
}

export function readDeviceLayoutState(
  storage: StorageLike | null = defaultStorage(),
  deviceId: string = resolveCurrentDeviceId(storage),
): DeviceLayoutState {
  const base = defaultDeviceLayoutState(deviceId);
  try {
    const raw = storage?.getItem(deviceStorageKey(deviceId));
    if (!raw) return base;
    const parsed = JSON.parse(raw) as Partial<DeviceLayoutState>;
    return {
      schemaVersion: 1,
      deviceId,
      sidebarWidth: typeof parsed.sidebarWidth === 'number' && Number.isFinite(parsed.sidebarWidth) ? parsed.sidebarWidth : null,
      contextPanelWidth: typeof parsed.contextPanelWidth === 'number' && Number.isFinite(parsed.contextPanelWidth) ? parsed.contextPanelWidth : null,
      tempFilters: parsed.tempFilters && typeof parsed.tempFilters === 'object' ? parsed.tempFilters : {},
      unsavedDraftLocations:
        parsed.unsavedDraftLocations && typeof parsed.unsavedDraftLocations === 'object' ? parsed.unsavedDraftLocations : {},
      lastVisitedRoute: isValidAppRouteHash(parsed.lastVisitedRoute) ? normalizeRouteHashValue(parsed.lastVisitedRoute) : null,
      recentItems: Array.isArray(parsed.recentItems)
        ? parsed.recentItems.filter((item): item is RecentReferenceItem => Boolean(item && item.href && item.label))
        : [],
      searchHints: Array.isArray(parsed.searchHints)
        ? parsed.searchHints.filter((item): item is SearchHintItem => Boolean(item && item.href && item.label))
        : [],
      updatedAt: typeof parsed.updatedAt === 'string' ? parsed.updatedAt : base.updatedAt,
    };
  } catch {
    return base;
  }
}

export function saveDeviceLayoutState(
  state: DeviceLayoutState,
  storage: StorageLike | null = defaultStorage(),
): DeviceLayoutState {
  const next: DeviceLayoutState = {
    ...state,
    schemaVersion: 1,
    updatedAt: new Date().toISOString(),
  };
  try {
    storage?.setItem(deviceStorageKey(next.deviceId), JSON.stringify(next));
  } catch {
    /* ignore storage errors */
  }
  emitPrefsChange({ scope: 'device' });
  return next;
}

/**
 * R30.3C Explicit Startup Priority Resolver:
 *   1. Valid explicit deep link (after permission check)
 *   2. User-selected restore last view ONLY after permission re-check
 *   3. User's chosen default home (including optional Today view `#/today`)
 */
export function resolveStartupRoute({
  initialHash = '',
  accountPrefs,
  deviceLayout,
  canAccessRoute = () => true,
}: StartupResolutionInput): StartupResolutionResult {
  const normalizedDeep = normalizeRouteHashValue(initialHash);
  let deniedFallback = false;

  // Tier 1: Explicit valid deep link
  if (normalizedDeep && isValidAppRouteHash(normalizedDeep)) {
    if (canAccessRoute(normalizedDeep)) {
      return {
        targetHash: normalizedDeep,
        source: 'deep_link',
        permissionChecked: true,
        deniedFallback: false,
      };
    }
    deniedFallback = true;
  }

  // Tier 2: User-selected restore last view (ONLY after permission re-check)
  const wantsRestore = accountPrefs.startup.mode === 'restore_last' || accountPrefs.startup.restoreLastView;
  const candidateLast = normalizeRouteHashValue(deviceLayout.lastVisitedRoute);
  if (wantsRestore && candidateLast && isValidAppRouteHash(candidateLast)) {
    const isTransientSettings = /^#\/(settings|account)(\/|\?|$)/.test(candidateLast);
    if (!isTransientSettings && canAccessRoute(candidateLast)) {
      return {
        targetHash: candidateLast,
        source: 'restore_last',
        permissionChecked: true,
        deniedFallback,
      };
    }
    if (!isTransientSettings) {
      deniedFallback = true;
    }
  }

  // Tier 3: User's chosen default home (including optional Overview view)
  if (
    accountPrefs.startup.mode === 'overview' ||
    accountPrefs.startup.mode === 'today' ||
    accountPrefs.startup.defaultHome === '#/overview' ||
    accountPrefs.startup.defaultHome === '#/today'
  ) {
    if (canAccessRoute('#/overview')) {
      return {
        targetHash: '#/overview',
        source: 'overview',
        permissionChecked: true,
        deniedFallback,
        reason: deniedFallback ? 'permission_recheck_fallback' : undefined,
      };
    }
  }

  const rawDefault = isValidAppRouteHash(accountPrefs.startup.defaultHome)
    ? normalizeRouteHashValue(accountPrefs.startup.defaultHome)
    : DEFAULT_FALLBACK_HOME;
  const chosenDefault = rawDefault === '#/today' ? '#/overview' : rawDefault;
  const finalHome = canAccessRoute(chosenDefault) ? chosenDefault : DEFAULT_FALLBACK_HOME;
  return {
    targetHash: finalHome,
    source: finalHome === '#/overview' ? 'overview' : 'default_home',
    permissionChecked: true,
    deniedFallback: deniedFallback || finalHome !== chosenDefault,
    reason: deniedFallback ? 'permission_recheck_fallback' : undefined,
  };
}

/**
 * R30.8C Multi-device account preference conflict merge:
 * Merges favorites & named views without silent loss and surfaces scalar conflicts.
 */
export function mergeAccountPrefsWithConflict(
  local: AccountPreferences,
  remote: AccountPreferences,
): AccountPrefsMergeResult {
  const conflictFields: string[] = [];
  const diverged = local.revision !== remote.revision;

  if (diverged && local.startup.mode !== remote.startup.mode) {
    conflictFields.push('startup.mode');
  }
  if (diverged && local.startup.defaultHome !== remote.startup.defaultHome) {
    conflictFields.push('startup.defaultHome');
  }
  if (diverged && local.personalPrefs.themePreference !== remote.personalPrefs.themePreference) {
    conflictFields.push('personalPrefs.themePreference');
  }

  const favMap = new Map<string, PinnedFavoriteItem>();
  for (const item of [...remote.pinnedFavorites, ...local.pinnedFavorites]) {
    favMap.set(item.href, item);
  }
  const viewMap = new Map<string, NamedViewItem>();
  for (const item of [...remote.namedViews, ...local.namedViews]) {
    viewMap.set(item.id, item);
  }

  const winner = remote.revision >= local.revision ? remote : local;
  return {
    merged: {
      ...winner,
      revision: Math.max(local.revision, remote.revision) + 1,
      pinnedFavorites: [...favMap.values()],
      namedViews: [...viewMap.values()],
      updatedAt: new Date().toISOString(),
    },
    hadConflict: conflictFields.length > 0,
    conflictFields,
  };
}

/**
 * R30.8C Immediate revocation scrubbing:
 * Purges revoked resource titles, search hints, recent items, favorites, named views,
 * draft markers, and lastVisitedRoute so no revoked metadata can ever leak.
 */
export function purgeRevokedReferences(
  allowedIds: Iterable<string> | ((resourceId: string, href?: string) => boolean),
  options: {
    accountId?: string;
    deviceId?: string;
    storage?: StorageLike | null;
  } = {},
): PurgeRevokedResult {
  const storage = options.storage !== undefined ? options.storage : defaultStorage();
  const accountId = resolveCurrentAccountId(options.accountId);
  const deviceId = options.deviceId || resolveCurrentDeviceId(storage);

  const isAllowed =
    typeof allowedIds === 'function'
      ? allowedIds
      : (() => {
          const allowedSet = new Set(Array.from(allowedIds, (id) => String(id)));
          return (resourceId: string) => allowedSet.has(resourceId);
        })();

  const isItemAllowed = (explicitResourceId?: string, href?: string): boolean => {
    const rid = (explicitResourceId || '').trim() || extractResourceIdFromHref(href);
    if (!rid) return true; // Generic workspace route (no specific resource ID)
    return isAllowed(rid, href);
  };

  const currentAccount = readAccountPreferences(accountId, storage);
  const currentDevice = readDeviceLayoutState(storage, deviceId);

  let purgedCount = 0;
  let purgedTitlesCount = 0;
  const scrubbedKeys: string[] = [];

  const nextFavorites = currentAccount.pinnedFavorites.filter((fav) => {
    const ok = isItemAllowed(fav.resourceId, fav.href);
    if (!ok) {
      purgedCount += 1;
      purgedTitlesCount += 1;
    }
    return ok;
  });

  const nextNamedViews = currentAccount.namedViews.filter((view) => {
    const ok = isItemAllowed(view.resourceId, view.href);
    if (!ok) {
      purgedCount += 1;
      purgedTitlesCount += 1;
    }
    return ok;
  });

  const nextRecentItems = currentDevice.recentItems.filter((item) => {
    const ok = isItemAllowed(item.resourceId || item.id, item.href);
    if (!ok) {
      purgedCount += 1;
      purgedTitlesCount += 1;
    }
    return ok;
  });

  const nextSearchHints = currentDevice.searchHints.filter((hint) => {
    const ok = isItemAllowed(hint.resourceId || hint.id, hint.href);
    if (!ok) {
      purgedCount += 1;
      purgedTitlesCount += 1;
    }
    return ok;
  });

  const nextDraftLocations: Record<string, DraftLocationMarker> = {};
  for (const [key, marker] of Object.entries(currentDevice.unsavedDraftLocations)) {
    const ok = isItemAllowed(marker.resourceId || marker.documentId, marker.route);
    if (ok) {
      nextDraftLocations[key] = marker;
    } else {
      purgedCount += 1;
    }
  }

  let nextLastVisited = currentDevice.lastVisitedRoute;
  if (nextLastVisited && !isItemAllowed(undefined, nextLastVisited)) {
    nextLastVisited = null;
    purgedCount += 1;
  }

  // Also scrub legacy Cmd+K recent visits storage so revoked titles never appear in search popover.
  try {
    const rawLegacyRecent = storage?.getItem(LEGACY_RECENT_VISITS_KEY);
    if (rawLegacyRecent) {
      const parsedLegacy = JSON.parse(rawLegacyRecent);
      if (Array.isArray(parsedLegacy)) {
        const filteredLegacy = parsedLegacy.filter((entry: { href?: string; resourceId?: string }) => {
          const ok = isItemAllowed(entry?.resourceId, entry?.href);
          if (!ok) {
            purgedCount += 1;
            purgedTitlesCount += 1;
          }
          return ok;
        });
        if (filteredLegacy.length !== parsedLegacy.length) {
          storage?.setItem(LEGACY_RECENT_VISITS_KEY, JSON.stringify(filteredLegacy));
          scrubbedKeys.push(LEGACY_RECENT_VISITS_KEY);
        }
      }
    }
  } catch {
    /* ignore malformed legacy recent storage */
  }

  let savedAccount = currentAccount;
  if (
    nextFavorites.length !== currentAccount.pinnedFavorites.length ||
    nextNamedViews.length !== currentAccount.namedViews.length
  ) {
    savedAccount = saveAccountPreferences(
      {
        ...currentAccount,
        pinnedFavorites: nextFavorites,
        namedViews: nextNamedViews,
      },
      storage,
    );
    scrubbedKeys.push(accountStorageKey(accountId));
  }

  let savedDevice = currentDevice;
  if (
    nextRecentItems.length !== currentDevice.recentItems.length ||
    nextSearchHints.length !== currentDevice.searchHints.length ||
    Object.keys(nextDraftLocations).length !== Object.keys(currentDevice.unsavedDraftLocations).length ||
    nextLastVisited !== currentDevice.lastVisitedRoute
  ) {
    savedDevice = saveDeviceLayoutState(
      {
        ...currentDevice,
        recentItems: nextRecentItems,
        searchHints: nextSearchHints,
        unsavedDraftLocations: nextDraftLocations,
        lastVisitedRoute: nextLastVisited,
      },
      storage,
    );
    scrubbedKeys.push(deviceStorageKey(deviceId));
  }

  if (purgedCount > 0) {
    emitPrefsChange({ scope: 'revocation', accountId });
  }

  return {
    purgedCount,
    purgedTitlesCount,
    scrubbedKeys,
    accountPrefs: savedAccount,
    deviceLayout: savedDevice,
  };
}
