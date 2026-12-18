/**
 * Live quote polling and keyboard navigation runtime for the Asset/Watchlist hub.
 * Extracted from app.mjs to preserve the 256 KiB static health-check budget.
 */
import { detectAssetType, isCnEquitySymbol, isAShareTradingSession, normalizeAssetSymbol, readRecentAssetSymbols, watchlistNavigationSymbol } from './asset-datahub.mjs';
import { valuationSymbol } from './asset-valuation.mjs';
import { assetHref, assetModalBlocksKey } from './asset-navigation.mjs';

export function createAssetLiveRuntime({
  getState,
  getRoot,
  assetBridge,
  watchlistPreview,
  getWatchlistBoards,
  confirmDialog,
  toastController,
  isSettingsOverlayRoute,
  isAssetPage,
}) {
  let liveQuotePollingEnabled = true;
  let lastLiveBoardRefreshAt = 0;
  let lastLiveSingleRefreshAt = 0;
  let lastAssetNavSequence = [];

  function isAssetLiveRoute() {
    const r = getState()?.route;
    if (!r) return false;
    if (valuationSymbol(r) || r.assetView === 'dossiers') return false;
    if (r.page === 'assets') return !/^#\/?assets\/search/i.test(globalThis.location?.hash || '');
    return r.page === 'workbench' && (r.section || 'assets') === 'assets';
  }

  function loadWatchlistPreview(current, reload) {
    const wlSymbols = (assetBridge.state.watchlists || []).flatMap((list) =>
      (list?.items || []).map((item) => item?.asset || item?.symbol).filter(Boolean),
    );
    const acct = String(globalThis.__RWB_USER_ID__ || getState()?.account?.id || 'single-user');
    const recentSymbols = readRecentAssetSymbols(acct);
    const allSymbols = [...new Set([...wlSymbols, ...recentSymbols])];
    if (allSymbols.length) {
      const firstPreview = wlSymbols[0] || recentSymbols[0];
      void Promise.resolve(assetBridge.assetDataHub.loadWatchlistQuotes?.(allSymbols, { refresh: reload })).finally(() => {
        if (!current() || getWatchlistBoards?.()?.isBoardsMode?.()) return;
        const curPreviewSym = assetBridge.assetDataHub.state.previewSymbol;
        const curPreviewHasBars = Array.isArray(assetBridge.assetDataHub.state.previewBars) && assetBridge.assetDataHub.state.previewBars.length >= 2;
        if (firstPreview && (!curPreviewSym || !allSymbols.includes(curPreviewSym) || !curPreviewHasBars || reload)) {
          void assetBridge.assetDataHub.loadPreviewKline?.(firstPreview);
        }
      });
    }
  }

  function activeLiveStockSymbol() {
    const route = getState()?.route;
    const watchlistBoards = getWatchlistBoards?.();
    if (!isAssetLiveRoute()) return '';
    if (route?.asset) {
      const sym = normalizeAssetSymbol(route.asset);
      return detectAssetType(sym) === 'stock' ? sym : '';
    }
    if (watchlistBoards?.isBoardsMode?.()) {
      if (watchlistBoards.getAssetClass() !== 'stocks') return '';
      const sym = normalizeAssetSymbol(watchlistBoards.getSelectedSymbol() || '');
      return detectAssetType(sym) === 'stock' ? sym : '';
    }
    const sym = normalizeAssetSymbol(watchlistPreview.getActiveSymbol() || '');
    return detectAssetType(sym) === 'stock' ? sym : '';
  }

  function runLiveSingleTick() {
    if (!liveQuotePollingEnabled || !isAShareTradingSession()) return;
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
    const sym = activeLiveStockSymbol();
    if (!isCnEquitySymbol(sym)) return;
    lastLiveSingleRefreshAt = Date.now();
    void assetBridge.assetDataHub.refreshSingleLiveQuote(sym);
  }

  function runLiveBoardTick() {
    if (!liveQuotePollingEnabled || !isAShareTradingSession()) return;
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
    if (!isAssetLiveRoute()) return;
    const route = getState()?.route;
    const watchlistBoards = getWatchlistBoards?.();
    if (route?.asset) {
      if (/\.(HK|US)$/i.test(route.asset)) return;
      lastLiveBoardRefreshAt = Date.now();
      void assetBridge.assetDataHub.refreshActiveIntraday?.();
      return;
    }
    if (watchlistBoards?.isBoardsMode?.() && watchlistBoards.getAssetClass() !== 'stocks') return;
    lastLiveBoardRefreshAt = Date.now();
    void assetBridge.assetDataHub.refreshLiveMarketSnapshot().then((snap) => {
      if (snap?.size) watchlistBoards?.applyLiveSnapshot?.(snap);
    });
  }

  function readVisibleAssetList() {
    const root = getRoot?.();
    const watchlistBoards = getWatchlistBoards?.();
    const rows = [];
    let activeSymbol = '';
    if (watchlistBoards?.isBoardsMode?.()) {
      const pane = root?.querySelector?.('.rwb-wlb-pane:not([hidden])');
      const trs = pane?.querySelectorAll?.('tbody tr[data-symbol]') || [];
      for (const tr of trs) {
        const sym = normalizeAssetSymbol(tr.dataset?.symbol || '');
        if (!sym) continue;
        rows.push({ row: tr, symbol: sym, assetType: detectAssetType(sym, tr.dataset?.assetType) });
      }
      activeSymbol = normalizeAssetSymbol(watchlistBoards.getSelectedSymbol() || '');
    } else {
      const table = root?.querySelector?.('table.asset-wl-table:not(.rwb-wlb-table)');
      const tbody = table?.tBodies?.[0] || table?.querySelector?.('tbody');
      for (const tr of tbody?.rows || tbody?.children || []) {
        if (tr?.tagName !== 'TR' || tr.dataset?.navigationUnavailable) continue;
        const codeCell =
          tr.querySelector?.('.asset-wl-code-text') ||
          tr.querySelector?.('[data-rwb-wl-builtin="code"]') ||
          (tr.cells || tr.children || [])[1];
        const raw = String(
          tr.dataset?.watchlistSymbol || tr.dataset?.symbol || codeCell?.textContent || '',
        )
          .trim()
          .toUpperCase();
        if (!/^[0-9A-Z._-]{4,16}$/.test(raw)) continue;
        const sym = normalizeAssetSymbol(raw);
        if (!sym) continue;
        rows.push({ row: tr, symbol: sym, assetType: detectAssetType(sym, tr.dataset?.assetType) });
      }
      activeSymbol = normalizeAssetSymbol(watchlistPreview.getActiveSymbol() || '');
    }
    if (rows.length) {
      lastAssetNavSequence = rows.map((item) => ({ symbol: item.symbol, assetType: item.assetType }));
    }
    return { rows, activeSymbol };
  }

  function snapshotAssetNavSequence() {
    try {
      readVisibleAssetList();
    } catch { /* Non-fatal sequence snapshot */ }
  }

  function isAssetKeyboardNavBlocked(event) {
    if (!event || event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey || event.isComposing) return true;
    if (confirmDialog.isOpen || assetModalBlocksKey(document, event.key)) return true;
    if (document.querySelector?.('.rwb-gqs-popup:not([hidden])')) return true;
    const target = event.target || document.activeElement;
    const tag = String(target?.tagName || '').toUpperCase();
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(tag)) return true;
    if (target?.isContentEditable || target?.closest?.('[contenteditable="true"]')) return true;
    return false;
  }

  function fallbackAssetNavSequence() {
    if (lastAssetNavSequence.length > 1) return lastAssetNavSequence;
    const seen = new Set();
    const list = [];
    for (const wl of assetBridge.state.watchlists || []) {
      for (const item of wl?.items || []) {
        const sym = watchlistNavigationSymbol(item);
        if (!sym || seen.has(sym)) continue;
        seen.add(sym);
        list.push({ symbol: sym, assetType: item?.asset_type || detectAssetType(sym) });
      }
    }
    return list.length ? list : lastAssetNavSequence;
  }

  function mount() {
    if (typeof window !== 'undefined' && typeof window.setInterval === 'function') {
      window.setInterval(runLiveSingleTick, 5000);
      window.setInterval(runLiveBoardTick, 15000);
      document.addEventListener?.('visibilitychange', () => {
        if (document.visibilityState !== 'visible' || !liveQuotePollingEnabled || !isAShareTradingSession()) return;
        const now = Date.now();
        if (now - lastLiveSingleRefreshAt >= 5000) runLiveSingleTick();
        if (now - lastLiveBoardRefreshAt >= 15000) runLiveBoardTick();
      });
      window.__RWB_LIVE_QUOTES__ = {
        isTrading: () => isAShareTradingSession(),
        isEnabled: () => liveQuotePollingEnabled,
        setEnabled(next) {
          liveQuotePollingEnabled = Boolean(next);
          getWatchlistBoards?.()?.scan?.(getRoot?.());
        },
        triggerNow() {
          runLiveSingleTick();
          runLiveBoardTick();
        },
      };
    }

    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('keydown', (event) => {
        if (event.defaultPrevented || event.altKey || event.shiftKey) return;
        const route = getState()?.route;
        if (isAssetKeyboardNavBlocked(event)) return;
        if (isSettingsOverlayRoute(route, Boolean(globalThis.__RWB_ACCOUNT__))) return;
        if (event.key === 'F9' && route && valuationSymbol(route)) {
          event.preventDefault();
          assetBridge.requestOpenF9?.(route.asset, 'overview');
          return;
        }
        const isListRoute =
          route?.page === 'assets' &&
          !route?.asset &&
          route?.assetView !== 'dossiers' &&
          !/^#\/?assets\/search/i.test(globalThis.location?.hash || '');
        if (isListRoute && ['ArrowDown', 'ArrowUp', 'Enter', 'F9'].includes(event.key)) {
          if (event.key === 'Enter' && event.target?.closest?.('button, a[href], summary')) return;
          const { rows, activeSymbol } = readVisibleAssetList();
          if (!rows.length) return;
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            let curIdx = rows.findIndex(
              (item) => item.row.classList?.contains?.('is-selected') || item.row.classList?.contains?.('active'),
            );
            if (curIdx < 0 && activeSymbol) curIdx = rows.findIndex((item) => item.symbol === activeSymbol);
            const nextIdx = curIdx < 0
              ? (event.key === 'ArrowDown' ? 0 : rows.length - 1)
              : Math.max(0, Math.min(rows.length - 1, curIdx + (event.key === 'ArrowDown' ? 1 : -1)));
            const nextItem = rows[nextIdx];
            if (nextItem?.row) {
              nextItem.row.click?.();
              nextItem.row.focus?.({ preventScroll: true });
              nextItem.row.scrollIntoView?.({ block: 'nearest' });
            }
            return;
          }
          const targetSym = activeSymbol || rows[0]?.symbol || '';
          if (!targetSym) return;
          event.preventDefault();
          if (event.key === 'F9') {
            assetBridge.requestOpenF9?.(targetSym, 'overview');
          }
          const targetType = rows.find(item => item.symbol === targetSym)?.assetType;
          location.hash = assetHref(targetSym, detectAssetType(targetSym, targetType), 'overview');
          return;
        }
        if (isAssetPage() && route?.asset && ['PageDown', 'PageUp', ']', '['].includes(event.key)) {
          const seq = fallbackAssetNavSequence();
          if (seq.length < 2) return;
          const currentSym = normalizeAssetSymbol(route.asset);
          const curIdx = seq.findIndex((item) => item.symbol === currentSym);
          const delta = event.key === 'PageDown' || event.key === ']' ? 1 : -1;
          const nextIdx = curIdx < 0
            ? (delta > 0 ? 0 : seq.length - 1)
            : (curIdx + delta + seq.length) % seq.length;
          const next = seq[nextIdx];
          if (!next || next.symbol === currentSym) return;
          event.preventDefault();
          if (document.body?.classList?.contains?.('rwb-asset-f9-open')) {
            assetBridge.requestOpenF9?.(next.symbol, 'overview');
          }
          location.hash = assetHref(next.symbol, next.assetType || detectAssetType(next.symbol), 'overview');
          toastController.show(`翻股 ${nextIdx + 1}/${seq.length} · ${next.symbol}`, {
            tone: 'info',
            duration: 1400,
            dedupeKey: 'asset-kbd-step',
          });
        }
      });
    }
  }

  return {
    isLiveTrading: () => liveQuotePollingEnabled && isAShareTradingSession(),
    loadWatchlistPreview,
    snapshotAssetNavSequence,
    mount,
  };
}
