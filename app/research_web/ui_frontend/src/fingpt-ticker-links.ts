const KNOWN_US_TICKERS = new Set([
  'AAPL', 'MSFT', 'NVDA', 'TSLA', 'GOOGL', 'GOOG', 'AMZN', 'META', 'TSM', 'BABA',
  'PDD', 'JD', 'BIDU', 'NIO', 'XPEV', 'LI', 'BILI', 'AMD', 'INTC', 'AVGO', 'ASML',
  'JPM', 'SPY', 'QQQ', 'TLT', 'GLD', 'VOO', 'ORCL', 'CRM', 'NFLX', 'DIS', 'KO',
  'PEP', 'COST', 'WMT', 'JNJ', 'LLY', 'NVO', 'UNH', 'GS', 'BAC', 'XOM', 'CVX',
  'BA', 'CAT', 'IBM', 'PLTR', 'ARM', 'MU', 'QCOM', 'TXN', 'ADBE', 'NOW', 'SNOW',
  'UBER', 'SHOP', 'COIN', 'MSTR', 'SMCI', 'DELL', 'CRWD', 'PANW', 'TCEHY', 'NTES',
]);

const STANDALONE_INLINE_TICKER_RE = /^(?:\d{6}\.(?:SH|SZ|BJ)|\d{4,5}\.HK|[A-Z]{1,5}\.US)$/;

function linkifyPlainSegment(segment: string): string {
  const tokenRe = /(!?\[[^\]]*\]\([^)]*\)|https?:\/\/[^\s)<>]+)/g;
  const parts = segment.split(tokenRe);
  const tickerRe =
    /(?<![A-Za-z0-9_./#-])(\d{6}\.(?:SH|SZ|BJ)|\d{4,5}\.HK|[A-Z]{1,5}\.US|\$[A-Z]{2,5}|(?:[A-Z]{2,5}))(?![A-Za-z0-9_./#])/g;
  return parts
    .map((part, idx) => {
      if (idx % 2 === 1) return part;
      return part.replace(tickerRe, (full: string, rawSymbol: string) => {
        const clean = rawSymbol.startsWith('$') ? rawSymbol.slice(1) : rawSymbol;
        const isSuffixed = STANDALONE_INLINE_TICKER_RE.test(clean);
        const isKnownUs = rawSymbol.startsWith('$')
          ? /^[A-Z]{2,5}$/.test(clean)
          : KNOWN_US_TICKERS.has(clean);
        if (!isSuffixed && !isKnownUs) return full;
        return `[${full}](#/assets?asset=${encodeURIComponent(clean)}&view=overview)`;
      });
    })
    .join('');
}

export function linkifyTickersInMarkdown(markdown: string): string {
  const text = String(markdown || '');
  if (!text) return '';
  const lines = text.split('\n');
  const out: string[] = [];
  let inFence = false;
  let fenceChar = '';
  const lineTokenRe = /(!?\[[^\]]*\]\([^)]*\)|https?:\/\/[^\s)<>]+|``[^`]+``|`[^`]+`)/g;

  for (const line of lines) {
    const fenceMatch = line.match(/^\s*(```|~~~)/);
    if (fenceMatch) {
      if (!inFence) {
        inFence = true;
        fenceChar = fenceMatch[1][0];
      } else if (fenceMatch[1][0] === fenceChar) {
        inFence = false;
        fenceChar = '';
      }
      out.push(line);
      continue;
    }
    if (inFence) {
      out.push(line);
      continue;
    }
    const lineParts = line.split(lineTokenRe);
    out.push(
      lineParts
        .map((chunk, idx) => {
          if (idx % 2 === 0) return linkifyPlainSegment(chunk);
          // Single-backtick inline code: convert only standalone suffixed security tickers
          if (chunk.startsWith('`') && chunk.endsWith('`') && !chunk.startsWith('``')) {
            const inner = chunk.slice(1, -1).trim();
            if (STANDALONE_INLINE_TICKER_RE.test(inner)) {
              return `[${inner}](#/assets?asset=${encodeURIComponent(inner)}&view=overview)`;
            }
          }
          return chunk;
        })
        .join(''),
    );
  }
  return out.join('\n');
}

export function parseInboundFinGPTParams(hash: string): { symbol: string; prompt: string } {
  const raw = String(hash || '');
  const qIndex = raw.indexOf('?');
  if (qIndex < 0) return { symbol: '', prompt: '' };
  const params = new URLSearchParams(raw.slice(qIndex + 1));
  const symbol = String(params.get('symbol') || params.get('asset') || '').trim();
  const prompt = String(params.get('prompt') || params.get('q') || '').trim();
  return { symbol, prompt };
}

const WORKSPACE_ROOT_PREFIX_RE = /^(?:artifacts|uploads|references|inputs|outputs|notes|raw|review|collab)\//;
const WORKSPACE_FILE_EXT_RE = /\.(?:md|markdown|csv|tsv|xlsx|xls|xlsm|py|json|chart\.json|png|jpe?g|svg|webp|pdf|txt|docx|pptx|yaml|yml|sql)$/i;
const SESSION_FILE_API_RE = /^\/api\/research\/fingpt-harness\/sessions\/[^/]+\/files\/(.+?)(?:[?#].*)?$/;

/**
 * Extract a safe normalized workspace relative path from a Markdown link target if it points
 * to a session workspace file (`artifacts/...`, `inputs/...`, `outputs/...`, known file extensions,
 * session `/files/...` URL, or a known file in `workspaceFiles`). Returns `undefined` for external
 * links, anchors, dangerous schemes, or traversal paths.
 */
export function extractFinGPTWorkspaceFilePath(
  rawHref?: string | null,
  knownPaths?: ReadonlyArray<{ path: string; name?: string }>,
): string | undefined {
  if (typeof rawHref !== 'string') return undefined;
  const trimmed = rawHref.trim();
  if (!trimmed || /[\u0000-\u001f\u007f]/.test(trimmed)) return undefined;
  if (trimmed.startsWith('#')) return undefined;
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed)) return undefined;
  if (trimmed.startsWith('//') || trimmed.includes('\\')) return undefined;

  let candidate = '';
  if (trimmed.startsWith('/')) {
    const apiMatch = SESSION_FILE_API_RE.exec(trimmed);
    if (!apiMatch) return undefined;
    try {
      candidate = apiMatch[1]
        .split('/')
        .map((seg) => decodeURIComponent(seg))
        .join('/');
    } catch {
      return undefined;
    }
  } else {
    candidate = trimmed.split(/[?#]/)[0].replace(/^\.\//, '');
  }

  const segments = candidate.split('/').filter((seg) => seg.length > 0);
  if (!segments.length || segments.some((seg) => seg === '.' || seg === '..')) {
    return undefined;
  }
  const normalized = segments.join('/');

  if (knownPaths && knownPaths.length) {
    const exact = knownPaths.find((f) => f.path === normalized);
    if (exact) return exact.path;
    const byName = knownPaths.find((f) => f.name === normalized || f.path.endsWith(`/${normalized}`));
    if (byName) return byName.path;
  }

  if (WORKSPACE_ROOT_PREFIX_RE.test(normalized) || WORKSPACE_FILE_EXT_RE.test(normalized)) {
    return normalized;
  }
  return undefined;
}

/**
 * Safely resolve FinGPT session-workspace relative file/image paths
 * (`artifacts/...`, `uploads/...`, `references/...`, `inputs/...`, `outputs/...`, etc.)
 * to authenticated harness file URLs.
 * Rejects path traversal (`..`), backslashes, control chars, and non-workspace relative paths.
 */
export function resolveFinGPTWorkspaceHref(
  rawHref?: string | null,
  sessionId?: string | null,
): string | undefined {
  if (typeof rawHref !== 'string') return undefined;
  const trimmed = rawHref.trim();
  if (!trimmed || /[\u0000-\u001f\u007f]/.test(trimmed)) return undefined;
  if (trimmed.startsWith('#') || trimmed.startsWith('/') || /^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed)) {
    return trimmed;
  }
  const normalized = trimmed.replace(/^\.\//, '');
  if (!sessionId || !WORKSPACE_ROOT_PREFIX_RE.test(normalized)) {
    return undefined;
  }
  if (normalized.includes('\\')) return undefined;
  const segments = normalized.split('/').filter((seg) => seg.length > 0);
  if (!segments.length || segments.some((seg) => seg === '.' || seg === '..')) {
    return undefined;
  }
  const encodedRel = segments.map((seg) => encodeURIComponent(seg)).join('/');
  return `/api/research/fingpt-harness/sessions/${encodeURIComponent(sessionId)}/files/${encodedRel}`;
}
