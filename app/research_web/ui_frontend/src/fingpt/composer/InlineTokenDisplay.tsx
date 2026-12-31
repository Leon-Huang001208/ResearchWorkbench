import React from 'react';
import { FileTypeIcon } from '../../FileTypeIcon';
import { InteractiveTickerToken } from '../../FinGPTTickerCard';
import type { InlineTokenPayload } from '../../fingpt-m2-types';
import { resolveTickerAssetType } from './composerSegments';

/**
 * Reusable React glyph for inline tokens in User Message Bubbles (`.fg-user`) & popups.
 */
export function InlineTokenGlyph({ token, size = 14 }: { token: InlineTokenPayload; size?: number }) {
  if (token.kind === 'skill') {
    return (
      <svg
        className="fg-token-icon fg-token-icon--skill"
        width={size}
        height={size}
        viewBox="0 0 16 16"
        fill="none"
        aria-hidden="true"
      >
        <path
          d="M8 1.6 13.4 4.7v6.6L8 14.4 2.6 11.3V4.7L8 1.6Z"
          stroke="currentColor"
          strokeWidth="1.35"
          strokeLinejoin="round"
        />
        <path
          d="M2.8 4.9 8 7.9l5.2-3M8 7.9v6.3"
          stroke="currentColor"
          strokeWidth="1.25"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  if (token.kind === 'ticker') {
    const assetType = resolveTickerAssetType(token);
    return (
      <svg
        className={`fg-token-icon fg-token-icon--ticker fg-token-icon--${assetType}`}
        data-ticker-asset-type={assetType}
        width={size}
        height={size}
        viewBox="0 0 16 16"
        fill="none"
        aria-hidden="true"
      >
        {assetType === 'etf' ? (
          <>
            <path d="M8 2.2 13.6 5.2 8 8.2 2.4 5.2 8 2.2Z" stroke="currentColor" strokeWidth="1.35" strokeLinejoin="round" />
            <path d="M2.4 8.2 8 11.2l5.6-3" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" strokeLinejoin="round" />
            <path d="M2.4 11 8 14l5.6-3" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" strokeLinejoin="round" />
          </>
        ) : assetType === 'fund' ? (
          <>
            <path d="M7.4 3.1a5.3 5.3 0 1 0 5.5 5.5H7.4V3.1Z" stroke="currentColor" strokeWidth="1.35" strokeLinejoin="round" />
            <path d="M9.4 2.2v4.4h4.4A4.4 4.4 0 0 0 9.4 2.2Z" fill="currentColor" />
          </>
        ) : assetType === 'index' ? (
          <>
            <path d="M2.6 11.8a5.8 5.8 0 1 1 10.8 0" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
            <path d="M8 10.6 10.8 6.4" stroke="currentColor" strokeWidth="1.45" strokeLinecap="round" />
            <circle cx="8" cy="10.8" r="1.4" fill="currentColor" />
          </>
        ) : assetType === 'bond' ? (
          <>
            <path
              d="M2.2 4.5a1.2 1.2 0 0 1 1.2-1.2h9.2a1.2 1.2 0 0 1 1.2 1.2v1.8a1.7 1.7 0 0 0 0 3.4v1.8a1.2 1.2 0 0 1-1.2 1.2H3.4a1.2 1.2 0 0 1-1.2-1.2V9.7a1.7 1.7 0 0 0 0-3.4V4.5Z"
              stroke="currentColor"
              strokeWidth="1.35"
              strokeLinejoin="round"
            />
            <path d="M6.2 6.1v3.8M9.8 6.4l-1.8 3.2" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" />
          </>
        ) : assetType === 'commodity' ? (
          <>
            <path d="M5.2 4.2h5.6l1.3 3.4H3.9l1.3-3.4Z" fill="currentColor" />
            <path
              d="M2.2 9.4h4.6l.9 2.8H1.3l.9-2.8ZM9.2 9.4h4.6l.9 2.8H8.3l.9-2.8Z"
              stroke="currentColor"
              strokeWidth="1.25"
              strokeLinejoin="round"
            />
          </>
        ) : assetType === 'futures' ? (
          <>
            <path d="M5.2 13V3m0 0L2.8 5.4M5.2 3l2.4 2.4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
            <path d="M10.8 3v10m0 0-2.4-2.4m2.4 2.4 2.4-2.4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
          </>
        ) : (
          <>
            <path d="M5 2.5v2.2M5 10.3v2.7" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
            <rect x="3.2" y="4.7" width="3.6" height="5.6" rx="0.9" stroke="currentColor" strokeWidth="1.35" />
            <path d="M11 2v2M11 11.2v2.3" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
            <rect x="9.2" y="4" width="3.6" height="7.2" rx="0.9" fill="currentColor" />
          </>
        )}
      </svg>
    );
  }
  if (token.kind === 'asof') {
    return (
      <svg
        className="fg-token-icon fg-token-icon--asof"
        width={size}
        height={size}
        viewBox="0 0 16 16"
        fill="none"
        aria-hidden="true"
      >
        <rect x="2.2" y="3.2" width="11.6" height="10.6" rx="2" stroke="currentColor" strokeWidth="1.35" />
        <path d="M5.2 1.8v2.6M10.8 1.8v2.6M2.4 6.6h11.2" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
      </svg>
    );
  }
  if (token.kind === 'plan') {
    const cmdId = (token.id || '').toLowerCase();
    return (
      <svg
        className="fg-token-icon fg-token-icon--plan"
        width={size}
        height={size}
        viewBox="0 0 16 16"
        fill="none"
        aria-hidden="true"
      >
        {cmdId === '/polish' ? (
          <path d="M3 4.5h10M3 8h7M3 11.5h9" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
        ) : cmdId === '/check' ? (
          <>
            <circle cx="8" cy="8" r="5.5" stroke="currentColor" strokeWidth="1.35" />
            <path
              d="M5.6 8.1l1.6 1.6 3.2-3.4"
              stroke="currentColor"
              strokeWidth="1.35"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </>
        ) : cmdId === '/rerun' ? (
          <>
            <rect x="2.4" y="2.8" width="11.2" height="10.4" rx="1.8" stroke="currentColor" strokeWidth="1.35" />
            <path d="M2.6 6.4h10.8M6.6 6.4v6.6" stroke="currentColor" strokeWidth="1.3" />
          </>
        ) : cmdId === '/summary' ? (
          <>
            <path
              d="M4 2.5h5.2L12.5 5.8V13a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V3.5a1 1 0 0 1 1-1Z"
              stroke="currentColor"
              strokeWidth="1.3"
              strokeLinejoin="round"
            />
            <path d="M5.5 8h5M5.5 10.6h3.5" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" />
          </>
        ) : cmdId === '/compliance' ? (
          <path
            d="M8 2.2 13 4.2v3.6c0 3.1-2.1 5.2-5 6.1-2.9-.9-5-3-5-6.1V4.2L8 2.2Z"
            stroke="currentColor"
            strokeWidth="1.3"
            strokeLinejoin="round"
          />
        ) : (
          <path
            d="M3 4.5h10M3 8h7M3 11.5h5M11.2 10.6l1.3 1.3 2.3-2.6"
            stroke="currentColor"
            strokeWidth="1.4"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        )}
      </svg>
    );
  }
  if (token.kind === 'quote') {
    return (
      <svg
        className="fg-token-icon fg-token-icon--quote"
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        aria-hidden="true"
      >
        <path
          d="M16 3a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2 1 1 0 0 1 1 1v1a2 2 0 0 1-2 2 1 1 0 0 0-1 1v2a1 1 0 0 0 1 1 6 6 0 0 0 6-6V5a2 2 0 0 0-2-2z"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d="M5 3a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2 1 1 0 0 1 1 1v1a2 2 0 0 1-2 2 1 1 0 0 0-1 1v2a1 1 0 0 0 1 1 6 6 0 0 0 6-6V5a2 2 0 0 0-2-2z"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  if (token.source_type === 'attachment') {
    return (
      <svg
        className="fg-token-icon fg-token-icon--attachment"
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        aria-hidden="true"
      >
        <path
          d="m21.44 11.05-8.49 8.49a6 6 0 0 1-8.49-8.49l8.49-8.49a4 4 0 1 1 5.66 5.66l-8.5 8.49a2 2 0 1 1-2.82-2.83l7.78-7.78"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  if (token.source_type === 'memory') {
    return (
      <svg
        className="fg-token-icon fg-token-icon--memory"
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        aria-hidden="true"
      >
        <path
          d="M3 12a9 9 0 1 0 3-6.7L3 8"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d="M3 3v5h5M12 7v5l3 2"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  return (
    <FileTypeIcon
      name={token.path || token.label || token.id}
      format={token.ext}
      sourceType={
        token.source_type ||
        (token.kind === 'knowledge' ? 'knowledge' : token.kind === 'report' ? 'report' : undefined)
      }
      size={size}
      className="fg-file-type-icon fg-token-icon"
    />
  );
}

export function InlineTokenPill({ token }: { token: InlineTokenPayload }) {
  const labelText =
    token.kind === 'quote'
      ? (token.note || token.text || token.label || '').trim()
      : token.kind === 'asof'
        ? token.label || (token.date ? `截至 ${token.date}` : '历史时点')
        : token.kind === 'plan'
          ? !token.label || /^\/?plan$/i.test(token.label.trim())
            ? 'Plan'
            : token.label.replace(/^\/+/, '')
          : token.label || token.symbol || token.id || '';
  if (token.kind === 'ticker' && (token.symbol || token.id)) {
    return (
      <InteractiveTickerToken
        token={token}
        assetType={resolveTickerAssetType(token)}
        labelText={labelText}
        glyph={<InlineTokenGlyph token={token} size={14} />}
      />
    );
  }
  const extraVariant =
    token.source_type === 'attachment'
      ? ' fg-inline-token--attachment'
      : token.source_type === 'memory'
        ? ' fg-inline-token--memory'
        : '';
  return (
    <span
      className={`fg-inline-token fg-inline-token--${token.kind}${extraVariant}`}
      data-inline-token={token.kind}
      data-token-id={token.id || undefined}
      data-token-symbol={token.symbol || undefined}
      data-token-date={token.date || undefined}
    >
      <InlineTokenGlyph token={token} size={14} />
      <span className="fg-inline-token-text">
        <span className="fg-inline-token-label">{labelText}</span>
        {token.kind === 'ticker' && token.symbol && token.label && token.label !== token.symbol && (
          <>
            {' '}
            <span className="fg-inline-token-code">{token.symbol}</span>
          </>
        )}
      </span>
    </span>
  );
}

export function InlineTokenFlow({
  tokens,
  fallbackText,
  onClickQuoteCard,
}: {
  tokens?: InlineTokenPayload[];
  fallbackText: string;
  onClickQuoteCard?: (token: InlineTokenPayload) => void;
}) {
  if (!tokens || tokens.length === 0) return <>{fallbackText}</>;
  const hasQuoteTokens = tokens.some((seg) => seg.kind === 'quote');
  if (!hasQuoteTokens) {
    return (
      <span className="fg-inline-token-flow" data-user-inline-tokens="true">
        {tokens.map((seg, idx) =>
          seg.kind === 'text' ? (
            <React.Fragment key={`t-${idx}`}>{seg.text || ''}</React.Fragment>
          ) : (
            <InlineTokenPill key={`${seg.kind}-${seg.id || idx}-${idx}`} token={seg} />
          ),
        )}
      </span>
    );
  }

  const blocks: React.ReactNode[] = [];
  let inlineBuf: InlineTokenPayload[] = [];
  const flushInlineBuf = (keyPrefix: string) => {
    if (!inlineBuf.length) return;
    const hasMeaningful = inlineBuf.some((s) => s.kind !== 'text' || Boolean((s.text || '').trim()));
    if (hasMeaningful) {
      const trimmed = inlineBuf.map((seg, idx) => {
        if (seg.kind !== 'text') return seg;
        let nextText = seg.text || '';
        if (idx === 0) nextText = nextText.replace(/^\s+/, '');
        if (idx === inlineBuf.length - 1) nextText = nextText.replace(/\s+$/, '');
        return { ...seg, text: nextText };
      });
      blocks.push(
        <div key={keyPrefix} className="fg-user-quote-text" data-user-quote-text="true">
          {trimmed.map((seg, idx) =>
            seg.kind === 'text' ? (
              <React.Fragment key={`${keyPrefix}-t-${idx}`}>{seg.text || ''}</React.Fragment>
            ) : (
              <InlineTokenPill key={`${keyPrefix}-${seg.kind}-${seg.id || idx}-${idx}`} token={seg} />
            ),
          )}
        </div>,
      );
    }
    inlineBuf = [];
  };

  tokens.forEach((seg, idx) => {
    if (seg.kind !== 'quote') {
      inlineBuf.push(seg);
      return;
    }
    flushInlineBuf(`pre-${idx}`);
    const quoteBody = (seg.text || seg.label || '').replace(/\s+/g, ' ').trim();
    const prefix = typeof seg.prefix === 'string' && seg.prefix.trim() ? seg.prefix : '';
    const suffix = typeof seg.suffix === 'string' && seg.suffix.trim() ? seg.suffix : '';
    const hasContext = Boolean(prefix || suffix);
    const noteText = (seg.note || '').trim();
    const fileHeading = seg.path && seg.heading ? seg.heading : '';
    blocks.push(
      <button
        key={`quote-${seg.id || idx}-${idx}`}
        type="button"
        className="fg-user-quote-card"
        data-user-quote-card="true"
        data-inline-token="quote"
        data-quote-turn-id={seg.turn_id || undefined}
        data-quote-file-path={seg.path || undefined}
        aria-label={seg.heading ? `引用自 ${seg.heading}：${quoteBody}` : `引用原文：${quoteBody}`}
        data-tooltip={
          seg.path
            ? `引用自「${seg.heading || seg.path}」· 点击打开文件`
            : seg.heading
              ? `引用自「${seg.heading}」· 点击定位原文`
              : '点击定位原文'
        }
        onClick={() => onClickQuoteCard?.(seg)}
      >
        {fileHeading ? <span className="fg-user-quote-file-ref is-num">{fileHeading}</span> : null}
        <span className="fg-user-quote-card-inner">
          {prefix ? <span className="fg-user-quote-ctx">{prefix}</span> : null}
          {hasContext ? (
            <mark className="fg-user-quote-mark">{quoteBody}</mark>
          ) : (
            <span className="fg-user-quote-plain">{quoteBody}</span>
          )}
          {suffix ? <span className="fg-user-quote-ctx">{suffix}</span> : null}
        </span>
      </button>,
    );
    if (noteText) {
      blocks.push(
        <div key={`quote-note-${seg.id || idx}-${idx}`} className="fg-user-quote-note" data-user-quote-note="true">
          {noteText}
        </div>,
      );
    }
  });
  flushInlineBuf('post');

  return (
    <div className="fg-inline-token-flow fg-user-quote-flow" data-user-inline-tokens="true" data-has-quotes="true">
      {blocks}
    </div>
  );
}
