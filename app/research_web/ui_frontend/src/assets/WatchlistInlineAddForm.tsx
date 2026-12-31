import React, { useEffect, useRef, useState } from 'react';
import { marketLabel as candidateMarketLabel } from '../asset-candidates';
import type { AssetSearchCandidate, AssetWorkspaceExtendedProps } from './asset-workspace-helpers';

export function WatchlistInlineAddForm({
  accountNamespace,
  targetWatchlistId,
  resetKey,
  queryAssetCandidates,
  onAddWatchlistSymbol,
  onAddedSymbol,
}: {
  accountNamespace: string;
  targetWatchlistId: string;
  resetKey: string;
  queryAssetCandidates: (q: string) => Promise<AssetSearchCandidate[]>;
  onAddWatchlistSymbol?: AssetWorkspaceExtendedProps['onAddWatchlistSymbol'];
  onAddedSymbol: (symbol: string) => void;
}) {
  const [addQuery, setAddQuery] = useState('');
  const [addSuggestions, setAddSuggestions] = useState<AssetSearchCandidate[]>([]);
  const [addActiveIdx, setAddActiveIdx] = useState(0);
  const [addOpen, setAddOpen] = useState(false);
  const [addBusy, setAddBusy] = useState(false);
  const [addError, setAddError] = useState('');
  const addReqIdRef = useRef(0);
  const addInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setAddError('');
  }, [resetKey]);

  useEffect(() => {
    const q = addQuery.trim();
    if (!q) {
      setAddSuggestions([]);
      setAddOpen(false);
      setAddActiveIdx(0);
      return;
    }
    const reqId = ++addReqIdRef.current;
    const timer = globalThis.setTimeout(() => {
      void queryAssetCandidates(q)
        .then((items) => {
          if (reqId !== addReqIdRef.current) return;
          setAddError('');
          setAddSuggestions(items);
          setAddActiveIdx(0);
          setAddOpen(true);
        })
        .catch(() => {
          if (reqId !== addReqIdRef.current) return;
          setAddSuggestions([]);
          setAddError('证券目录读取失败，请重试。');
          setAddOpen(false);
        });
    }, 120);
    return () => {
      globalThis.clearTimeout(timer);
      addReqIdRef.current += 1;
    };
  }, [addQuery, accountNamespace]);

  const commitAddCandidate = async (candidate: AssetSearchCandidate) => {
    if (addBusy || !candidate?.asset) return;
    if (!onAddWatchlistSymbol) return;
    setAddBusy(true);
    setAddError('');
    try {
      const res = await onAddWatchlistSymbol({
        watchlistId: targetWatchlistId,
        asset: candidate.asset,
        asset_type: candidate.asset_type,
        name: candidate.name || candidate.asset,
      });
      if (res && res.ok === false) {
        setAddError(res.error || '加入自选失败');
        return;
      }
      setAddQuery('');
      setAddSuggestions([]);
      setAddOpen(false);
      setAddActiveIdx(0);
      onAddedSymbol(candidate.asset);
    } catch (err) {
      setAddError(err instanceof Error ? err.message : '加入自选失败');
    } finally {
      setAddBusy(false);
    }
  };

  const handleInlineAddSubmit = async () => {
    if (addBusy) return;
    if (addOpen && addSuggestions[addActiveIdx]) {
      await commitAddCandidate(addSuggestions[addActiveIdx]);
      return;
    }
    if (addQuery.trim()) {
      setAddOpen(true);
      if (!addSuggestions.length) setAddError('请从匹配结果中选择证券。');
    }
  };

  return (
    <div className="asset-wl-add-wrap">
      <form
        className="asset-wl-inline-add"
        data-watchlist-item=""
        data-react-managed={onAddWatchlistSymbol ? 'true' : undefined}
        onSubmit={(e) => {
          if (!onAddWatchlistSymbol) return;
          e.preventDefault();
          e.stopPropagation();
          void handleInlineAddSubmit();
        }}
      >
        <input type="hidden" name="watchlist_id" value={targetWatchlistId} />
        <span className="asset-wl-plus" aria-hidden="true">+</span>
        <input
          ref={addInputRef}
          name="asset"
          type="text"
          className="asset-wl-add-input"
          value={addQuery}
          onChange={(e) => {
            addReqIdRef.current += 1;
            setAddSuggestions([]);
            setAddOpen(false);
            setAddQuery(e.currentTarget.value);
            if (addError) setAddError('');
          }}
          onFocus={() => {
            if (addSuggestions.length > 0) setAddOpen(true);
          }}
          onBlur={() => {
            globalThis.setTimeout(() => setAddOpen(false), 120);
          }}
          onKeyDown={(e) => {
            if (e.nativeEvent?.isComposing) return;
            if (e.key === 'ArrowDown') {
              if (!addSuggestions.length) return;
              e.preventDefault();
              setAddOpen(true);
              setAddActiveIdx((prev) => (prev + 1) % addSuggestions.length);
            } else if (e.key === 'ArrowUp') {
              if (!addSuggestions.length) return;
              e.preventDefault();
              setAddOpen(true);
              setAddActiveIdx((prev) => (prev - 1 + addSuggestions.length) % addSuggestions.length);
            } else if (e.key === 'Escape') {
              setAddOpen(false);
            } else if (e.key === 'Enter' && onAddWatchlistSymbol) {
              e.preventDefault();
              e.stopPropagation();
              void handleInlineAddSubmit();
            }
          }}
          autoComplete="off"
          required
          disabled={addBusy}
          placeholder="添加自选：代码 / 简称 / 简拼，回车加入"
          aria-label="添加自选股"
          aria-expanded={addOpen}
          aria-autocomplete="list"
        />
        {addError ? (
          <span className="asset-wl-add-err" role="alert">
            {addError}
          </span>
        ) : null}
      </form>
      {addOpen ? (
        <div className="asset-wl-suggest-popup" role="listbox" aria-label="自选股候选列表">
          {addSuggestions.length > 0 ? (
            addSuggestions.map((cand, idx) => (
              <button
                key={cand.asset}
                type="button"
                role="option"
                aria-selected={idx === addActiveIdx}
                className={`asset-wl-suggest-item${idx === addActiveIdx ? ' is-active' : ''}`}
                data-watchlist-suggest={cand.asset}
                onMouseEnter={() => setAddActiveIdx(idx)}
                onMouseDown={(e) => {
                  e.preventDefault();
                  void commitAddCandidate(cand);
                }}
              >
                <span className="asset-wl-suggest-name">{cand.name || cand.asset}</span>
                <span className="asset-wl-suggest-code">{cand.asset}</span>
                <span className="asset-wl-suggest-ex">{candidateMarketLabel(cand) || cand.exchange}</span>
              </button>
            ))
          ) : (
            <div className="asset-wl-suggest-empty">未找到匹配标的</div>
          )}
        </div>
      ) : null}
    </div>
  );
}
