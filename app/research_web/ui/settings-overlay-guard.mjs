/**
 * Settings modal overlay route guard.
 *
 * Visually, `#/settings/*` (and `#/account` when authenticated) renders as a modal
 * on top of the previously mounted workspace (`lastBackgroundRef` in `workbench.tsx`).
 * Keeping the underlying workspace alive across `page -> settings -> same page`
 * guarantees that opening Settings (e.g. changing appearance/theme/palette) and
 * closing it back to the same route never tears down charts, cancels in-flight
 * background state, or triggers unnecessary data refetches across any module.
 */

export function isSettingsOverlayRoute(route, hasAccount = false) {
  if (!route || typeof route !== 'object') return false;
  return route.page === 'settings' || (route.page === 'account' && Boolean(hasAccount));
}

export function isAssetOverlayBackground(route) {
  if (!route || typeof route !== 'object') return false;
  if (route.assetView === 'dossiers') return false;
  if (route.page === 'assets') return true;
  return route.page === 'workbench' && (route.section || 'assets') === 'assets';
}

export function routesMatch(a, b) {
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false;
  const keysA = Object.keys(a).filter((key) => a[key] !== undefined);
  const keysB = Object.keys(b).filter((key) => b[key] !== undefined);
  if (keysA.length !== keysB.length) return false;
  return keysA.every((key) => a[key] === b[key]);
}

export function isHotBackgroundRoute(route) {
  if (!route || typeof route !== 'object') return false;
  return (
    (route.page === 'intel' && route.intelTab === 'hot') ||
    (route.page === 'workbench' && route.section === 'hot')
  );
}

export function createSettingsOverlayGuard() {
  let backgroundRoute = null;
  let dirty = false;
  let initialized = false;

  return {
    get backgroundRoute() {
      return backgroundRoute;
    },
    get dirty() {
      return dirty;
    },
    get active() {
      return Boolean(backgroundRoute);
    },
    markInitialized() {
      initialized = true;
    },
    markDirty() {
      if (backgroundRoute) dirty = true;
    },
    clear() {
      backgroundRoute = null;
      dirty = false;
    },
    planTransition({ currentRoute, requestedRoute, hasAccount = false, hasWorkbench = true } = {}) {
      if (!hasWorkbench) {
        backgroundRoute = null;
        dirty = false;
        return 'full';
      }
      const currentIsSettings = isSettingsOverlayRoute(currentRoute, hasAccount);
      const nextIsSettings = isSettingsOverlayRoute(requestedRoute, hasAccount);

      if (nextIsSettings) {
        if (
          !currentIsSettings &&
          initialized &&
          currentRoute?.page &&
          currentRoute.page !== 'progress'
        ) {
          backgroundRoute = { ...currentRoute };
          dirty = false;
          return 'enter-overlay';
        }
        if (currentIsSettings && backgroundRoute) {
          return 'enter-overlay';
        }
        return 'full';
      }

      if (currentIsSettings && backgroundRoute) {
        const canRestore = !dirty && routesMatch(backgroundRoute, requestedRoute);
        backgroundRoute = null;
        dirty = false;
        if (canRestore) {
          return 'restore-background';
        }
      } else {
        backgroundRoute = null;
        dirty = false;
      }

      return 'full';
    },
  };
}
