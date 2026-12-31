export type AssetBootstrapField = 'bars' | 'pit' | 'watchlist';

export interface ColumnarPayloadLike {
  format?: string;
  columns?: readonly string[];
  rows?: ReadonlyArray<unknown>;
  [key: string]: unknown;
}

export interface AssetBootstrapPayload {
  symbol: string;
  requested_symbol?: string;
  fields?: AssetBootstrapField[];
  bars?: {
    available: boolean;
    found: boolean;
    symbol: string;
    asset_meta: Record<string, unknown> | null;
    latest_bar: Record<string, unknown> | null;
    coverage: {
      start_date?: string | null;
      end_date?: string | null;
      bar_count?: number;
    } | null;
    reason?: string;
  };
  pit?: Record<string, unknown>;
  watchlist?: {
    in_watchlist: boolean;
    count: number;
    watchlists: Array<{
      watchlist_id: string;
      name: string;
      asset: string;
      asset_type?: string;
      item_name?: string;
    }>;
  };
  [key: string]: unknown;
}

export interface AssetBootstrapResult {
  ok: boolean;
  fallbackUsed: boolean;
  symbol: string;
  data: AssetBootstrapPayload | null;
  reason?: string;
}

export interface FetchAssetBootstrapOptions {
  fields?: readonly AssetBootstrapField[];
  apiBase?: string;
  signal?: AbortSignal;
  fetcher?: typeof fetch;
  fallbackLegacyFetcher?: (symbol: string) => Promise<AssetBootstrapPayload | null> | AssetBootstrapPayload | null;
}

export interface ColumnarDatasetPreviewResult<T = Record<string, unknown>> {
  ok: boolean;
  format: 'columnar' | 'records' | 'fallback';
  datasetId: string;
  columns: string[];
  columnTypes: Record<string, string>;
  rows: T[];
  totalCount: number;
  sampledCount: number;
  parquetSyncedAt: string | null;
  reason?: string;
}

export interface FetchColumnarPreviewOptions {
  limit?: number;
  apiBase?: string;
  signal?: AbortSignal;
  fetcher?: typeof fetch;
  fallbackRecordsFetcher?: (
    datasetId: string,
    limit: number,
  ) => Promise<Record<string, unknown> | null> | Record<string, unknown> | null;
}

/**
 * Unpacks backend `?format=columnar` payloads (`{ columns, rows: unknown[][] }`)
 * into standard row objects (`Record<string, unknown>[]`). Passes through already-unpacked
 * object-record rows cleanly so callers stay format-agnostic.
 */
export function unpackColumnarPayload<T = Record<string, unknown>>(
  payload: ColumnarPayloadLike | ReadonlyArray<Record<string, unknown>> | null | undefined,
): T[] {
  if (!payload) return [];
  if (Array.isArray(payload)) {
    return payload.filter((row): row is T => Boolean(row) && typeof row === 'object');
  }
  const obj = payload as ColumnarPayloadLike;
  const rawRows = Array.isArray(obj.rows) ? obj.rows : [];
  if (!rawRows.length) return [];
  const columns = Array.isArray(obj.columns) ? obj.columns.map((c: unknown) => String(c)) : [];
  const isColumnar =
    obj.format === 'columnar' || (columns.length > 0 && Array.isArray(rawRows[0]));

  if (!isColumnar) {
    return rawRows.filter((row: unknown): row is T => Boolean(row) && typeof row === 'object' && !Array.isArray(row));
  }

  const unpacked: T[] = new Array(rawRows.length);
  for (let i = 0; i < rawRows.length; i += 1) {
    const tuple = rawRows[i];
    if (Array.isArray(tuple)) {
      const rec: Record<string, unknown> = {};
      for (let c = 0; c < columns.length; c += 1) {
        rec[columns[c]] = c < tuple.length ? tuple[c] : null;
      }
      unpacked[i] = rec as T;
    } else if (tuple && typeof tuple === 'object') {
      unpacked[i] = tuple as T;
    } else {
      unpacked[i] = {} as T;
    }
  }
  return unpacked;
}

export function buildAssetBootstrapUrl(
  symbol: string,
  options?: { fields?: readonly AssetBootstrapField[]; apiBase?: string },
): string {
  const base = String(options?.apiBase ?? '/api/research').replace(/\/+$/, '');
  const encodedSym = encodeURIComponent(String(symbol || '').trim());
  const fields = Array.isArray(options?.fields)
    ? options.fields.map((f) => String(f).trim()).filter(Boolean)
    : [];
  const query = fields.length ? `?fields=${encodeURIComponent(fields.join(','))}` : '';
  return `${base}/assets/${encodedSym}/bootstrap${query}`;
}

export function buildColumnarPreviewUrl(
  datasetId: string,
  options?: { limit?: number; apiBase?: string },
): string {
  const base = String(options?.apiBase ?? '/api/research').replace(/\/+$/, '');
  const encodedId = encodeURIComponent(String(datasetId || '').trim());
  const limit = Math.max(1, Math.min(20, Math.floor(options?.limit ?? 10)));
  return `${base}/data/local-store/datasets/${encodedId}/preview?limit=${limit}&format=columnar`;
}

/**
 * Fetches the unified asset BFF endpoint `/api/research/assets/{symbol}/bootstrap`,
 * gracefully falling back to legacy multi-endpoint loaders when the BFF route is
 * unavailable (e.g. 404/405/501/503 or mocked test environments).
 */
export async function fetchAssetBootstrap(
  symbol: string,
  options: FetchAssetBootstrapOptions = {},
): Promise<AssetBootstrapResult> {
  const cleanSym = String(symbol || '').trim();
  if (!cleanSym) {
    return { ok: false, fallbackUsed: false, symbol: '', data: null, reason: 'empty_symbol' };
  }

  const fetchImpl = options.fetcher ?? (typeof globalThis.fetch === 'function' ? globalThis.fetch.bind(globalThis) : null);
  const tryFallback = async (reason: string): Promise<AssetBootstrapResult> => {
    if (typeof options.fallbackLegacyFetcher === 'function') {
      try {
        const legacyData = await options.fallbackLegacyFetcher(cleanSym);
        if (legacyData) {
          return { ok: true, fallbackUsed: true, symbol: cleanSym, data: legacyData, reason };
        }
      } catch {
        return { ok: false, fallbackUsed: true, symbol: cleanSym, data: null, reason: `${reason}_legacy_failed` };
      }
    }
    return { ok: false, fallbackUsed: true, symbol: cleanSym, data: null, reason };
  };

  if (!fetchImpl) {
    return tryFallback('fetch_unavailable');
  }

  const url = buildAssetBootstrapUrl(cleanSym, { fields: options.fields, apiBase: options.apiBase });
  try {
    const res = await fetchImpl(url, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal: options.signal,
    });
    if (!res || !res.ok) {
      const status = res?.status ?? 0;
      return tryFallback(`http_${status || 'error'}`);
    }
    const payload = (await res.json()) as AssetBootstrapPayload | null;
    if (!payload || typeof payload !== 'object' || !('symbol' in payload)) {
      return tryFallback('invalid_bootstrap_payload');
    }
    return {
      ok: true,
      fallbackUsed: false,
      symbol: String(payload.symbol || cleanSym),
      data: payload,
    };
  } catch (err: unknown) {
    if (err && typeof err === 'object' && (err as { name?: string }).name === 'AbortError') {
      return { ok: false, fallbackUsed: false, symbol: cleanSym, data: null, reason: 'aborted' };
    }
    return tryFallback('network_error');
  }
}

/**
 * Fetches a bounded local-store dataset preview using `?format=columnar` to minimize
 * JSON key overhead, unpacking tuples into object records via `unpackColumnarPayload`.
 */
export async function fetchColumnarDatasetPreview<T = Record<string, unknown>>(
  datasetId: string,
  options: FetchColumnarPreviewOptions = {},
): Promise<ColumnarDatasetPreviewResult<T>> {
  const cleanId = String(datasetId || '').trim();
  const limit = Math.max(1, Math.min(20, Math.floor(options.limit ?? 10)));
  const emptyResult = (reason: string): ColumnarDatasetPreviewResult<T> => ({
    ok: false,
    format: 'fallback',
    datasetId: cleanId,
    columns: [],
    columnTypes: {},
    rows: [],
    totalCount: 0,
    sampledCount: 0,
    parquetSyncedAt: null,
    reason,
  });

  if (!cleanId) return emptyResult('empty_dataset_id');

  const fetchImpl = options.fetcher ?? (typeof globalThis.fetch === 'function' ? globalThis.fetch.bind(globalThis) : null);

  const normalizePreviewPayload = (
    payload: Record<string, unknown>,
    fallbackFormat: 'columnar' | 'records' | 'fallback',
  ): ColumnarDatasetPreviewResult<T> => {
    const columns = Array.isArray(payload.columns) ? payload.columns.map((c) => String(c)) : [];
    const columnTypes =
      payload.column_types && typeof payload.column_types === 'object'
        ? ({ ...(payload.column_types as Record<string, string>) })
        : {};
    const rows = unpackColumnarPayload<T>(payload as ColumnarPayloadLike);
    const fmt = payload.format === 'columnar' ? 'columnar' : fallbackFormat;
    return {
      ok: true,
      format: fmt,
      datasetId: String(payload.dataset_id || cleanId),
      columns,
      columnTypes,
      rows,
      totalCount: Number(payload.total_count ?? rows.length) || 0,
      sampledCount: Number(payload.sampled_count ?? rows.length) || 0,
      parquetSyncedAt: payload.parquet_synced_at ? String(payload.parquet_synced_at) : null,
    };
  };

  const tryFallback = async (reason: string): Promise<ColumnarDatasetPreviewResult<T>> => {
    if (typeof options.fallbackRecordsFetcher === 'function') {
      try {
        const legacy = await options.fallbackRecordsFetcher(cleanId, limit);
        if (legacy && typeof legacy === 'object') {
          return normalizePreviewPayload(legacy, 'fallback');
        }
      } catch {
        return emptyResult(`${reason}_legacy_failed`);
      }
    }
    return emptyResult(reason);
  };

  if (!fetchImpl) return tryFallback('fetch_unavailable');

  const url = buildColumnarPreviewUrl(cleanId, { limit, apiBase: options.apiBase });
  try {
    const res = await fetchImpl(url, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal: options.signal,
    });
    if (!res || !res.ok) {
      return tryFallback(`http_${res?.status || 'error'}`);
    }
    const payload = (await res.json()) as Record<string, unknown> | null;
    if (!payload || typeof payload !== 'object') {
      return tryFallback('invalid_preview_payload');
    }
    return normalizePreviewPayload(payload, 'records');
  } catch (err: unknown) {
    if (err && typeof err === 'object' && (err as { name?: string }).name === 'AbortError') {
      return emptyResult('aborted');
    }
    return tryFallback('network_error');
  }
}
