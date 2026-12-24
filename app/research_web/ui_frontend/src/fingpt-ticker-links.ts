const KNOWN_US_TICKERS = new Set([
  'AAPL', 'MSFT', 'NVDA', 'TSLA', 'GOOGL', 'GOOG', 'AMZN', 'META', 'TSM', 'BABA',
  'PDD', 'JD', 'BIDU', 'NIO', 'XPEV', 'LI', 'BILI', 'AMD', 'INTC', 'AVGO', 'ASML',
  'JPM', 'SPY', 'QQQ', 'TLT', 'GLD', 'VOO', 'ORCL', 'CRM', 'NFLX', 'DIS', 'KO',
  'PEP', 'COST', 'WMT', 'JNJ', 'LLY', 'NVO', 'UNH', 'GS', 'BAC', 'XOM', 'CVX',
  'BA', 'CAT', 'IBM', 'PLTR', 'ARM', 'MU', 'QCOM', 'TXN', 'ADBE', 'NOW', 'SNOW',
  'UBER', 'SHOP', 'COIN', 'MSTR', 'SMCI', 'DELL', 'CRWD', 'PANW', 'TCEHY', 'NTES',
]);

function linkifyPlainSegment(segment: string): string {
  const tokenRe = /(\[[^\]]*\]\([^)]*\)|https?:\/\/[^\s)<>]+)/g;
  const parts = segment.split(tokenRe);
  const tickerRe =
    /(?<![A-Za-z0-9_./#-])(\d{6}\.(?:SH|SZ|BJ)|\d{4,5}\.HK|[A-Z]{1,5}\.US|\$[A-Z]{2,5}|(?:[A-Z]{2,5}))(?![A-Za-z0-9_./#])/g;
  return parts
    .map((part, idx) => {
      if (idx % 2 === 1) return part;
      return part.replace(tickerRe, (full: string, rawSymbol: string) => {
        const clean = rawSymbol.startsWith('$') ? rawSymbol.slice(1) : rawSymbol;
        const isSuffixed =
          /^\d{6}\.(?:SH|SZ|BJ)$/.test(clean) ||
          /^\d{4,5}\.HK$/.test(clean) ||
          /^[A-Z]{1,5}\.US$/.test(clean);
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
    const inlineParts = line.split(/(`[^`]*`)/g);
    out.push(
      inlineParts
        .map((chunk, idx) => (idx % 2 === 1 ? chunk : linkifyPlainSegment(chunk)))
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
