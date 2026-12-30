import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import type { InlineTokenPayload } from './fingpt-m2-types';

export interface TickerQuickQuote {
  symbol: string;
  price?: number | null;
  changePct?: number | null;
  peTtm?: number | null;
  pb?: number | null;
  amount?: number | null;
  date?: string;
  provider?: string;
  unit?: string;
  unavailable?: boolean;
}

const QUOTE_CACHE_TTL_MS = 60_000;
const quoteCache = new Map<string, { at: number; data: TickerQuickQuote }>();

const ASSET_CATEGORY_LABELS: Record<string, string> = {
  stock: '股票',
  etf: 'ETF',
  fund: '基金',
  index: '指数',
  bond: '债券',
  commodity: '商品',
  futures: '期货',
};

export function tickerAssetCategoryLabel(assetType: string): string {
  return ASSET_CATEGORY_LABELS[assetType] || '标的';
}

export function buildTickerAssetHref(symbol: string, assetType = 'stock'): string {
  const clean = String(symbol || '').trim().toUpperCase();
  const safeType = ['stock', 'etf', 'index', 'fund', 'bond', 'futures', 'commodity'].includes(assetType)
    ? assetType
    : 'stock';
  const params = new URLSearchParams({
    asset: clean,
    asset_type: safeType,
    view: 'overview',
  });
  return `#/assets?${params.toString()}`;
}

function toFiniteNumber(val: unknown): number | null {
  if (typeof val === 'number' && Number.isFinite(val)) return val;
  if (typeof val === 'string' && val.trim()) {
    const parsed = Number(val.trim().replace(/%$/, ''));
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

function formatAmountCompact(amount: number): string {
  if (!Number.isFinite(amount) || amount <= 0) return '';
  if (amount >= 1e8) return `${(amount / 1e8).toFixed(2)} 亿`;
  if (amount >= 1e4) return `${(amount / 1e4).toFixed(1)} 万`;
  return amount.toFixed(0);
}

export async function fetchQuickTickerSnapshot(
  symbol: string,
  assetType: string,
  signal?: AbortSignal,
): Promise<TickerQuickQuote> {
  const key = `${assetType}:${symbol.toUpperCase()}`;
  const cached = quoteCache.get(key);
  if (cached && Date.now() - cached.at < QUOTE_CACHE_TTL_MS) {
    return cached.data;
  }
  if (typeof globalThis.fetch !== 'function') {
    return { symbol, unavailable: true };
  }

  let toolName = 'get_stock_quote';
  let args: Record<string, unknown> = { assets: [symbol] };
  if (assetType === 'index') {
    toolName = 'get_index_quote';
    args = { assets: [symbol] };
  } else if (assetType === 'etf' || assetType === 'fund') {
    toolName = 'get_fund_quote';
    args = { assets: [symbol] };
  } else if (assetType === 'commodity') {
    toolName = 'get_commodity_spot';
    args = { symbol };
  } else if (assetType === 'bond' || assetType === 'futures') {
    const empty: TickerQuickQuote = { symbol, unavailable: true };
    quoteCache.set(key, { at: Date.now(), data: empty });
    return empty;
  }

  try {
    const resp = await globalThis.fetch(`/api/research/data/tools/${encodeURIComponent(toolName)}/execute`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ arguments: args }),
      signal,
    });
    if (!resp.ok) {
      return { symbol, unavailable: true };
    }
    const payload = (await resp.json()) as {
      rows?: Array<Record<string, unknown>>;
      provider?: string;
      as_of?: string;
    };
    const row = Array.isArray(payload?.rows) ? payload.rows[0] : null;
    if (!row || typeof row !== 'object') {
      const empty: TickerQuickQuote = { symbol, unavailable: true };
      quoteCache.set(key, { at: Date.now(), data: empty });
      return empty;
    }
    const price =
      toFiniteNumber(row.price) ??
      toFiniteNumber(row.close) ??
      toFiniteNumber(row.unit_nav) ??
      toFiniteNumber(row.nav) ??
      toFiniteNumber(row.latest_price);
    const yclose =
      toFiniteNumber(row.yclose) ??
      toFiniteNumber(row.prev_close) ??
      toFiniteNumber(row.pre_close);
    let changePct =
      toFiniteNumber(row.change_pct) ??
      toFiniteNumber(row.pct_chg) ??
      toFiniteNumber(row.change_percent) ??
      toFiniteNumber(row.daily_return_pct);
    if (changePct === null && price !== null && yclose !== null && yclose > 0) {
      changePct = ((price - yclose) / yclose) * 100;
    }
    const peTtm = toFiniteNumber(row.pe_ttm) ?? toFiniteNumber(row.pe);
    const pb = toFiniteNumber(row.pb);
    const amount = toFiniteNumber(row.amount);
    const date = String(row.date || row.trade_date || row['时间'] || payload.as_of || '').slice(0, 10);
    const unit = assetType === 'fund' ? '净值' : '';
    const data: TickerQuickQuote = {
      symbol,
      price,
      changePct,
      peTtm,
      pb,
      amount,
      date,
      provider: String(payload.provider || ''),
      unit,
      unavailable: price === null,
    };
    quoteCache.set(key, { at: Date.now(), data });
    return data;
  } catch {
    return { symbol, unavailable: true };
  }
}

export function InteractiveTickerToken({
  token,
  assetType,
  labelText,
  glyph,
}: {
  token: InlineTokenPayload;
  assetType: string;
  labelText: string;
  glyph: React.ReactNode;
}) {
  const symbol = String(token.symbol || token.id || '').trim();
  const href = buildTickerAssetHref(symbol, assetType);
  const anchorRef = useRef<HTMLAnchorElement>(null);
  const openTimerRef = useRef<number | null>(null);
  const closeTimerRef = useRef<number | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number; below: boolean }>({ top: 0, left: 0, below: false });
  const [loading, setLoading] = useState(false);
  const [quote, setQuote] = useState<TickerQuickQuote | null>(null);

  const clearTimers = () => {
    if (openTimerRef.current) {
      window.clearTimeout(openTimerRef.current);
      openTimerRef.current = null;
    }
    if (closeTimerRef.current) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  };

  useEffect(
    () => () => {
      clearTimers();
      abortRef.current?.abort();
    },
    [],
  );

  const openCard = () => {
    const el = anchorRef.current;
    if (!el || typeof el.getBoundingClientRect !== 'function') return;
    const rect = el.getBoundingClientRect();
    const below = rect.top < 150;
    const vw = typeof window !== 'undefined' ? window.innerWidth : 1280;
    const cardW = Math.min(256, Math.max(220, vw - 24));
    const clampedLeft = Math.max(12, Math.min(vw - cardW - 12, rect.left));
    setPos({
      top: below ? rect.bottom + 8 : rect.top - 8,
      left: clampedLeft,
      below,
    });
    setOpen(true);
    if (!quote && symbol) {
      abortRef.current?.abort();
      const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
      abortRef.current = ctrl;
      setLoading(true);
      void fetchQuickTickerSnapshot(symbol, assetType, ctrl?.signal)
        .then((res) => {
          if (!ctrl?.signal.aborted) setQuote(res);
        })
        .finally(() => {
          if (!ctrl?.signal.aborted) setLoading(false);
        });
    }
  };

  const handleEnter = () => {
    clearTimers();
    if (open) return;
    openTimerRef.current = window.setTimeout(openCard, 240);
  };

  const handleLeave = () => {
    clearTimers();
    closeTimerRef.current = window.setTimeout(() => setOpen(false), 180);
  };

  const chg = quote?.changePct;
  const chgTone = typeof chg === 'number' ? (chg > 0 ? 'up' : chg < 0 ? 'down' : 'flat') : 'flat';
  const chgText =
    typeof chg === 'number' ? `${chg > 0 ? '+' : ''}${chg.toFixed(2)}%` : '';
  const priceText =
    typeof quote?.price === 'number'
      ? assetType === 'fund' || assetType === 'etf'
        ? quote.price.toFixed(4).replace(/0+$/, '').replace(/\.$/, '')
        : quote.price.toFixed(2)
      : '';

  const popover =
    open && typeof document !== 'undefined' && document.body
      ? createPortal(
          <div
            className={`fg-ticker-hover-card ${pos.below ? 'is-below' : 'is-above'}`}
            role="dialog"
            aria-label={`${labelText} 快捷行情`}
            data-ticker-hover-card={symbol}
            style={{ top: `${pos.top}px`, left: `${pos.left}px` }}
            onMouseEnter={handleEnter}
            onMouseLeave={handleLeave}
          >
            <div className="fg-ticker-hover-head">
              <span className="fg-ticker-hover-icon">{glyph}</span>
              <span className="fg-ticker-hover-name">{labelText}</span>
              <span className="fg-ticker-hover-cat">{tickerAssetCategoryLabel(assetType)}</span>
            </div>
            <div className="fg-ticker-hover-code is-num">{symbol}</div>
            {loading ? (
              <div className="fg-ticker-hover-loading">正在读取最新快照…</div>
            ) : quote && !quote.unavailable && priceText ? (
              <>
                <div className="fg-ticker-hover-quote is-num">
                  <span className="fg-ticker-hover-price">{priceText}</span>
                  {chgText && (
                    <span className={`fg-ticker-hover-chg is-${chgTone}`} data-quote-tone={chgTone}>
                      {chgText}
                    </span>
                  )}
                </div>
                <div className="fg-ticker-hover-meta is-num">
                  {typeof quote.peTtm === 'number' && <span>PE {quote.peTtm.toFixed(1)}</span>}
                  {typeof quote.pb === 'number' && <span>PB {quote.pb.toFixed(2)}</span>}
                  {typeof quote.amount === 'number' && quote.amount > 0 && (
                    <span>成交 {formatAmountCompact(quote.amount)}</span>
                  )}
                  {quote.date && <span>{quote.date}</span>}
                </div>
              </>
            ) : (
              <div className="fg-ticker-hover-fallback">点击直达资产页查看完整行情与基本面</div>
            )}
            <a className="fg-ticker-hover-link" href={href} onClick={() => setOpen(false)}>
              <span>查看资产详情</span>
              <span aria-hidden="true">→</span>
            </a>
          </div>,
          document.body,
        )
      : null;

  return (
    <>
      <a
        ref={anchorRef}
        href={href}
        className="fg-inline-token fg-inline-token--ticker fg-inline-token--interactive"
        data-inline-token="ticker"
        data-ticker-interactive="true"
        data-token-id={token.id || undefined}
        data-token-symbol={symbol || undefined}
        onMouseEnter={handleEnter}
        onMouseLeave={handleLeave}
        onFocus={openCard}
        onBlur={handleLeave}
      >
        {glyph}
        <span className="fg-inline-token-text">
          <span className="fg-inline-token-label">{labelText}</span>
          {symbol && labelText && labelText !== symbol && (
            <>
              {' '}
              <span className="fg-inline-token-code">{symbol}</span>
            </>
          )}
        </span>
      </a>
      {popover}
    </>
  );
}
