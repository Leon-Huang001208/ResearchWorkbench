import {
  AnyRow,
  cleanSecurityName,
  extractCode6,
  fmtMoney,
  fmtPrice,
  fmtSignedPct,
  matchSymbolRecord,
  normalizeSymbol,
  toNum,
  toneOf,
} from '../market-metrics';
import { isWatchedSymbol } from './MarketPrimitives';

export interface MoverRowItem {
  symbol: string;
  name: string;
  tag: string;
  right: string;
  tone: 'up' | 'down' | 'flat';
  sub: string;
}

export interface HoldingWatchRow {
  symbol: string;
  name: string;
  isHolding: boolean;
  isWatched: boolean;
  price: number | null;
  changePct: number | null;
  change5mPct: number | null;
  amount: number | null;
  turnoverPct: number | null;
  vetoReasons: string[];
}

export interface HoldingsWatchlistModel {
  holdingRows: HoldingWatchRow[];
  watchlistOnlyRows: HoldingWatchRow[];
  summary: {
    total: number;
    up: number;
    down: number;
    avgPct: number | null;
  };
}

export function buildTopAmountRows(allQuotes: AnyRow[], limit = 10) {
  const list: Array<{ symbol: string; name: string; price: number; changePct: number | null; amount: number }> = [];
  for (const r of allQuotes) {
    if (!r || typeof r !== 'object') continue;
    const st = String(r.trade_status || '').toLowerCase();
    if (st === 'suspended' || st === 'unlisted' || st === 'delisted') continue;
    const amt = toNum(r.amount);
    const px = toNum(r.price);
    if (amt === null || amt <= 0 || px === null || px <= 0) continue;
    const sym = normalizeSymbol(r);
    if (!sym) continue;
    list.push({
      symbol: sym,
      name: cleanSecurityName(r.name || sym),
      price: px,
      changePct: toNum(r.change_pct),
      amount: amt,
    });
  }
  return list.sort((a, b) => b.amount - a.amount).slice(0, limit);
}

export function buildMoverRows(
  moverTab: 'limitup' | 'gainers' | 'losers' | 'amount',
  allBreadth: { gainers: AnyRow[]; losers: AnyRow[] },
  limitUpRows: AnyRow[],
  topAmountRows: Array<{ symbol: string; name: string; price: number; changePct: number | null; amount: number }>,
): MoverRowItem[] {
  if (moverTab === 'gainers') {
    return allBreadth.gainers.map((r) => ({
      symbol: r.symbol,
      name: r.name,
      tag: fmtPrice(r.price),
      right: fmtSignedPct(r.changePct),
      tone: 'up' as const,
      sub: fmtMoney(r.amount),
    }));
  }
  if (moverTab === 'losers') {
    return allBreadth.losers.map((r) => ({
      symbol: r.symbol,
      name: r.name,
      tag: fmtPrice(r.price),
      right: fmtSignedPct(r.changePct),
      tone: 'down' as const,
      sub: fmtMoney(r.amount),
    }));
  }
  if (moverTab === 'amount') {
    return topAmountRows.map((r) => ({
      symbol: r.symbol,
      name: r.name,
      tag: fmtPrice(r.price),
      right: fmtSignedPct(r.changePct),
      tone: toneOf(r.changePct),
      sub: fmtMoney(r.amount),
    }));
  }
  return limitUpRows.slice(0, 10).map((r) => ({
    symbol: r.symbol,
    name: r.name,
    tag: `${r.streak}连板`,
    right: fmtSignedPct(r.changePct),
    tone: 'up' as const,
    sub: `${r.industry} · 封${fmtMoney(r.sealFund)}`,
  }));
}

export function buildHoldingsWatchlistModel(
  allQuotes: AnyRow[],
  holdingsBySymbol: Record<string, AnyRow> | null | undefined,
  vetoesBySymbol: Record<string, AnyRow> | null | undefined,
  watchedSet: Set<string> | null | undefined,
): HoldingsWatchlistModel {
  const quoteByKey = new Map<string, AnyRow>();
  for (const q of allQuotes) {
    if (!q || typeof q !== 'object') continue;
    const norm = normalizeSymbol(q);
    if (norm) quoteByKey.set(norm, q);
    const c6 = extractCode6(norm || q);
    if (c6 && !quoteByKey.has(c6)) quoteByKey.set(c6, q);
  }

  const buildRow = (rawSym: string, holdingRec: AnyRow | null): HoldingWatchRow | null => {
    const sym = normalizeSymbol({ symbol: rawSym }) || String(rawSym || '').trim().toUpperCase();
    if (!sym) return null;
    const c6 = extractCode6(sym);
    const q = quoteByKey.get(sym) || quoteByKey.get(c6) || null;
    const vetoRec = matchSymbolRecord(vetoesBySymbol, sym);
    const vetoReasons = Array.isArray(vetoRec?.reasons)
      ? vetoRec.reasons.map((x: unknown) => String(x || '').trim()).filter(Boolean)
      : Array.isArray(holdingRec?.veto_reasons)
        ? holdingRec.veto_reasons.map((x: unknown) => String(x || '').trim()).filter(Boolean)
        : [];
    return {
      symbol: sym,
      name: cleanSecurityName(q?.name || holdingRec?.name || sym),
      isHolding: Boolean(holdingRec),
      isWatched: isWatchedSymbol(sym, watchedSet),
      price: toNum(q?.price ?? holdingRec?.latest_close),
      changePct: toNum(q?.change_pct),
      change5mPct: toNum(q?.change_5m_pct),
      amount: toNum(q?.amount),
      turnoverPct: toNum(q?.turnover_rate_pct),
      vetoReasons,
    };
  };

  const seenHoldingKeys = new Set<string>();
  const holdingsList: HoldingWatchRow[] = [];
  if (holdingsBySymbol && typeof holdingsBySymbol === 'object') {
    for (const [k, rec] of Object.entries(holdingsBySymbol)) {
      const rawSym = String(rec?.symbol || k || '').trim();
      const row = buildRow(rawSym, rec);
      if (!row) continue;
      const c6 = extractCode6(row.symbol);
      if (seenHoldingKeys.has(row.symbol) || (c6 && seenHoldingKeys.has(c6))) continue;
      seenHoldingKeys.add(row.symbol);
      if (c6) seenHoldingKeys.add(c6);
      holdingsList.push(row);
    }
  }
  holdingsList.sort((a, b) => Math.abs(b.changePct ?? -1) - Math.abs(a.changePct ?? -1));

  const rawWatched = watchedSet instanceof Set ? Array.from(watchedSet) : [];
  const preferredWatched = [...rawWatched].sort((a, b) => Number(b.includes('.')) - Number(a.includes('.')));
  const seenWatchKeys = new Set<string>();
  const watchOnly: HoldingWatchRow[] = [];
  for (const raw of preferredWatched) {
    const sym = normalizeSymbol({ symbol: raw });
    if (!sym) continue;
    const c6 = extractCode6(sym);
    if (seenHoldingKeys.has(sym) || (c6 && seenHoldingKeys.has(c6))) continue;
    if (seenWatchKeys.has(sym) || (c6 && seenWatchKeys.has(c6))) continue;
    seenWatchKeys.add(sym);
    if (c6) seenWatchKeys.add(c6);
    const row = buildRow(sym, null);
    if (row) watchOnly.push(row);
  }
  watchOnly.sort((a, b) => Math.abs(b.changePct ?? -1) - Math.abs(a.changePct ?? -1));

  let up = 0;
  let down = 0;
  let pctSum = 0;
  let pctCount = 0;
  for (const h of holdingsList) {
    if (h.changePct === null) continue;
    if (h.changePct > 0) up += 1;
    else if (h.changePct < 0) down += 1;
    pctSum += h.changePct;
    pctCount += 1;
  }

  return {
    holdingRows: holdingsList,
    watchlistOnlyRows: watchOnly,
    summary: {
      total: holdingsList.length,
      up,
      down,
      avgPct: pctCount > 0 ? pctSum / pctCount : null,
    },
  };
}
