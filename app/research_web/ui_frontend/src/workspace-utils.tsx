import React, { useEffect, useMemo, useRef, useState } from 'react';
import { StateView } from './components';
import { ShellIcon } from './icons';

const CONTROL_CHARS_RE = /[\u0000-\u001f\u007f]/;
const SCHEME_RE = /^[a-zA-Z][a-zA-Z0-9+.-]*:/;

/**
 * Strict URL allowlist matching Phase 2:
 * Allows `#...`, `/...` (excluding protocol-relative `//`), relative safe paths
 * without a URI scheme, `http://`, `https://`, and `mailto:`.
 * Blocks `javascript:`, `data:`, `vbscript:`, etc.
 */
export function sanitizeHref(href?: string | null): string | undefined {
  if (typeof href !== 'string') return undefined;
  const trimmed = href.trim();
  if (!trimmed || CONTROL_CHARS_RE.test(trimmed)) return undefined;
  if (trimmed.startsWith('//') || trimmed.startsWith('\\\\') || trimmed.startsWith('/\\')) {
    return undefined;
  }
  if (trimmed.startsWith('#')) return trimmed;
  if (trimmed.startsWith('/')) return trimmed;

  if (SCHEME_RE.test(trimmed)) {
    const lower = trimmed.toLowerCase();
    if (lower.startsWith('mailto:')) {
      const addr = trimmed.slice(7).trim();
      return addr && !CONTROL_CHARS_RE.test(addr) ? trimmed : undefined;
    }
    if (lower.startsWith('http://') || lower.startsWith('https://')) {
      try {
        const parsed = new URL(trimmed);
        return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? trimmed : undefined;
      } catch {
        return undefined;
      }
    }
    return undefined;
  }

  // Relative path without scheme: disallow explicit scheme-like colons before first slash
  const firstSlash = trimmed.search(/[/?#]/);
  const head = firstSlash >= 0 ? trimmed.slice(0, firstSlash) : trimmed;
  if (head.includes(':')) return undefined;
  return trimmed;
}

/**
 * Strict image URL allowlist: allows same-origin `/...` (excluding protocol-relative `//`)
 * and `http://` / `https://`. Blocks `javascript:`, `data:`, `vbscript:`, `file:`, and `..` traversal.
 */
export function sanitizeImageSrc(src?: string | null): string | undefined {
  if (typeof src !== 'string') return undefined;
  const trimmed = src.trim();
  if (!trimmed || CONTROL_CHARS_RE.test(trimmed)) return undefined;
  if (trimmed.startsWith('//') || trimmed.startsWith('\\\\') || trimmed.startsWith('/\\')) {
    return undefined;
  }
  if (trimmed.startsWith('/')) {
    const cleanPath = trimmed.split(/[?#]/)[0];
    if (cleanPath.split('/').some((seg) => seg === '..')) return undefined;
    return trimmed;
  }
  if (/^https?:\/\//i.test(trimmed)) {
    try {
      const parsed = new URL(trimmed);
      return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? trimmed : undefined;
    } catch {
      return undefined;
    }
  }
  return undefined;
}

export interface SafeMarkdownLinkInfo {
  label: string;
  rawHref: string;
  resolvedHref?: string;
}

function renderInlineMarkdown(
  text: string,
  keyPrefix: string,
  resolveHref?: (raw: string) => string | null | undefined,
  resolveImageSrc?: (raw: string) => string | null | undefined,
  renderLink?: (link: SafeMarkdownLinkInfo) => React.ReactNode | null,
  depth = 0,
): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  const tokenRe = /(!\[([^\]]*)\]\(([^)\s]+)\)|\[([^\]]+)\]\(([^)\s]+)\)|`([^`]+)`|\*\*([^*]+)\*\*|\*([^*]+)\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let partIdx = 0;

  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const key = `${keyPrefix}-${partIdx++}`;
    if (match[2] !== undefined && match[3] !== undefined) {
      const imgResolver = resolveImageSrc ?? resolveHref;
      const resolved = imgResolver ? imgResolver(match[3]) : match[3];
      const safeSrc = sanitizeImageSrc(resolved);
      if (safeSrc) {
        nodes.push(
          <img
            key={key}
            className="rwb-md-img"
            src={safeSrc}
            alt={match[2]}
            loading="lazy"
          />,
        );
      } else {
        nodes.push(
          <span key={key} className="rwb-md-blocked-link">
            {match[2] || '图片'}
          </span>,
        );
      }
    } else if (match[4] !== undefined && match[5] !== undefined) {
      const resolved = resolveHref ? resolveHref(match[5]) : match[5];
      const safeUrl = sanitizeHref(resolved);
      const customLink = renderLink?.({
        label: match[4],
        rawHref: match[5],
        resolvedHref: safeUrl,
      });
      if (customLink) {
        nodes.push(<React.Fragment key={key}>{customLink}</React.Fragment>);
      } else if (safeUrl) {
        const external = /^https?:/i.test(safeUrl);
        nodes.push(
          <a
            key={key}
            className="rwb-md-link"
            href={safeUrl}
            target={external ? '_blank' : undefined}
            rel={external ? 'noopener noreferrer' : undefined}
          >
            {match[4]}
          </a>,
        );
      } else {
        nodes.push(
          <span key={key} className="rwb-md-blocked-link">
            {match[4]}
          </span>,
        );
      }
    } else if (match[6] !== undefined) {
      nodes.push(
        <code key={key} className="rwb-md-inline-code">
          {match[6]}
        </code>,
      );
    } else if (match[7] !== undefined) {
      nodes.push(
        <strong key={key}>
          {depth < 3 ? renderInlineMarkdown(match[7], `${key}-b`, resolveHref, resolveImageSrc, renderLink, depth + 1) : match[7]}
        </strong>,
      );
    } else if (match[8] !== undefined) {
      nodes.push(
        <em key={key}>
          {depth < 3 ? renderInlineMarkdown(match[8], `${key}-i`, resolveHref, resolveImageSrc, renderLink, depth + 1) : match[8]}
        </em>,
      );
    }
    lastIndex = tokenRe.lastIndex;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

const MD_NUMERIC_CELL_RE =
  /^[+-]?(?:¥|￥|\$|€|£|HK\$|US\$)?\s*[\d,]+(?:\.\d+)?(?:\s*(?:%|‰|bp|bps|x|X|倍|亿|万|元|美元|港元|股|手))?$/;

function stripMarkdownFormatting(cell: string): string {
  return String(cell ?? '')
    .replace(/!\[([^\]]*)\]\([^)]+\)/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/\*([^*]+)\*/g, '$1')
    .trim();
}

function parseTableAlignments(separatorLine: string): Array<'left' | 'center' | 'right' | null> {
  return splitTableRow(separatorLine).map((cell) => {
    const t = cell.trim();
    const left = t.startsWith(':');
    const right = t.endsWith(':');
    if (left && right) return 'center';
    if (right) return 'right';
    if (left) return 'left';
    return null;
  });
}

function SafeMarkdownTable({
  blockKey,
  headers,
  alignments,
  bodyRows,
  resolveHref,
  resolveImageSrc,
  renderLink,
}: {
  blockKey: string;
  headers: string[];
  alignments: Array<'left' | 'center' | 'right' | null>;
  bodyRows: string[][];
  resolveHref?: (raw: string) => string | null | undefined;
  resolveImageSrc?: (raw: string) => string | null | undefined;
  renderLink?: (link: SafeMarkdownLinkInfo) => React.ReactNode | null;
}) {
  const [copied, setCopied] = useState(false);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) globalThis.clearTimeout(timerRef.current);
    };
  }, []);

  const numericCols = useMemo(() => {
    const out = new Set<number>();
    for (let cIdx = 0; cIdx < headers.length; cIdx += 1) {
      if (alignments[cIdx] === 'right') {
        out.add(cIdx);
        continue;
      }
      if (alignments[cIdx] === 'left') continue;
      let nonEmpty = 0;
      let numHits = 0;
      for (const row of bodyRows) {
        const plain = stripMarkdownFormatting(row[cIdx] ?? '');
        if (!plain || plain === '-' || plain === '--' || plain === '—' || plain.toUpperCase() === 'N/A') continue;
        nonEmpty += 1;
        if (MD_NUMERIC_CELL_RE.test(plain)) numHits += 1;
      }
      if (nonEmpty > 0 && numHits / nonEmpty >= 0.6) out.add(cIdx);
    }
    return out;
  }, [headers, alignments, bodyRows]);

  const handleCopyTable = () => {
    const tsvLines = [
      headers.map((h) => stripMarkdownFormatting(h).replace(/\t/g, ' ')).join('\t'),
      ...bodyRows.map((row) =>
        headers.map((_, cIdx) => stripMarkdownFormatting(row[cIdx] ?? '').replace(/\t/g, ' ')).join('\t'),
      ),
    ];
    const tsv = tsvLines.join('\n');
    const markCopied = () => {
      setCopied(true);
      if (timerRef.current !== null) globalThis.clearTimeout(timerRef.current);
      timerRef.current = globalThis.setTimeout(() => {
        setCopied(false);
        timerRef.current = null;
      }, 1600) as unknown as number;
    };
    if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      void navigator.clipboard.writeText(tsv).then(markCopied).catch(markCopied);
    } else {
      markCopied();
    }
  };

  return (
    <div className="rwb-md-table-wrap" data-md-table-wrap="true">
      <div
        className="market-table-scroll"
        tabIndex={0}
        role="region"
        aria-label="Markdown 数据表格"
      >
        <table className="market-table rwb-md-table">
          <thead>
            <tr>
              {headers.map((header, hIdx) => (
                <th
                  key={`${blockKey}-th-${hIdx}`}
                  scope="col"
                  className={numericCols.has(hIdx) ? 'is-num' : undefined}
                >
                  {renderInlineMarkdown(header, `${blockKey}-th-${hIdx}`, resolveHref, resolveImageSrc, renderLink)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {bodyRows.map((row, rIdx) => (
              <tr key={`${blockKey}-tr-${rIdx}`}>
                {headers.map((_, cIdx) => (
                  <td
                    key={`${blockKey}-td-${rIdx}-${cIdx}`}
                    className={numericCols.has(cIdx) ? 'is-num' : undefined}
                  >
                    {renderInlineMarkdown(row[cIdx] ?? '', `${blockKey}-td-${rIdx}-${cIdx}`, resolveHref, resolveImageSrc, renderLink)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="rwb-md-table-footer">
        <button
          type="button"
          className="rwb-md-table-copy"
          data-md-table-copy="true"
          data-copied={copied ? 'true' : undefined}
          aria-label={copied ? '已复制表格' : '复制表格'}
          data-tooltip={copied ? '已复制' : '复制表格'}
          onClick={handleCopyTable}
        >
          <ShellIcon name={copied ? 'check' : 'copy'} />
          <span>{copied ? '已复制' : '复制表格'}</span>
        </button>
      </div>
    </div>
  );
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map((cell) => cell.trim());
}

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes('|') || !trimmed.includes('-')) return false;
  const cells = splitTableRow(trimmed);
  return cells.length > 0 && cells.every((cell) => /^:?-{3,}:?$/.test(cell));
}

function isBlockStarter(line: string): boolean {
  const trimmed = line.trim();
  return (
    trimmed.startsWith('```') ||
    /^(#{1,6})\s+/.test(line) ||
    trimmed.startsWith('>') ||
    /^\s*[-*+]\s+/.test(line) ||
    /^\s*\d+\.\s+/.test(line) ||
    /^(?:-{3,}|\*{3,}|_{3,})$/.test(trimmed) ||
    /^!\[[^\]]*\]\([^)\s]+\)$/.test(trimmed)
  );
}

export interface SafeMarkdownFigureInfo {
  rawSrc: string;
  resolvedSrc: string;
  alt: string;
}

export interface SafeMarkdownProps {
  content?: string | null;
  markdown?: string | null;
  className?: string;
  resolveHref?: (raw: string) => string | null | undefined;
  resolveImageSrc?: (raw: string) => string | null | undefined;
  onFigureClick?: (figure: SafeMarkdownFigureInfo) => void;
  renderFigureFooter?: (figure: SafeMarkdownFigureInfo) => React.ReactNode;
  renderCustomFigure?: (figure: SafeMarkdownFigureInfo) => React.ReactNode | null;
  renderLink?: (link: SafeMarkdownLinkInfo) => React.ReactNode | null;
}

export function SafeMarkdown({
  content,
  markdown,
  className,
  resolveHref,
  resolveImageSrc,
  onFigureClick,
  renderFigureFooter,
  renderCustomFigure,
  renderLink,
}: SafeMarkdownProps) {
  const source = String(content ?? markdown ?? '');
  if (!source.trim()) return null;

  const lines = source.replace(/\r\n/g, '\n').split('\n');
  const blocks: React.ReactNode[] = [];
  let i = 0;
  let blockIdx = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();
    const bKey = `md-b-${blockIdx++}`;

    if (trimmed.startsWith('```')) {
      const lang = trimmed.slice(3).trim();
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      blocks.push(
        <pre key={bKey} className="rwb-md-pre" data-lang={lang || undefined}>
          <code>{codeLines.join('\n')}</code>
        </pre>,
      );
      continue;
    }

    const standaloneImage = /^!\[([^\]]*)\]\(([^)\s]+)\)$/.exec(trimmed);
    const standaloneChartLink =
      !standaloneImage && renderCustomFigure
        ? /^\[([^\]]*)\]\(([^)\s]+\.chart\.json)\)$/i.exec(trimmed)
        : null;
    const figureMatch = standaloneImage || standaloneChartLink;
    if (figureMatch) {
      const imgResolver = resolveImageSrc ?? resolveHref;
      const resolved = imgResolver ? imgResolver(figureMatch[2]) : figureMatch[2];
      const safeSrc = sanitizeImageSrc(resolved);
      if (safeSrc) {
        const figInfo: SafeMarkdownFigureInfo = {
          rawSrc: figureMatch[2],
          resolvedSrc: safeSrc,
          alt: figureMatch[1],
        };
        const customNode = renderCustomFigure?.(figInfo);
        if (customNode) {
          blocks.push(<React.Fragment key={bKey}>{customNode}</React.Fragment>);
          i += 1;
          continue;
        }
        const footer = renderFigureFooter?.(figInfo);
        blocks.push(
          <figure key={bKey} className="rwb-md-figure" data-figure-src={figureMatch[2]}>
            {onFigureClick ? (
              <button
                type="button"
                className="rwb-md-figure-trigger"
                aria-label={`放大查看 ${figureMatch[1] || '图表'}`}
                onClick={() => onFigureClick(figInfo)}
              >
                <img className="rwb-md-img" src={safeSrc} alt={figureMatch[1]} loading="lazy" />
              </button>
            ) : (
              <img className="rwb-md-img" src={safeSrc} alt={figureMatch[1]} loading="lazy" />
            )}
            {(figureMatch[1] || footer) ? (
              <figcaption>
                {figureMatch[1] ? <span className="rwb-md-figure-caption">{figureMatch[1]}</span> : null}
                {footer}
              </figcaption>
            ) : null}
          </figure>,
        );
      } else {
        blocks.push(
          <p key={bKey} className="rwb-md-p">
            <span className="rwb-md-blocked-link">{figureMatch[1] || '图片'}</span>
          </p>,
        );
      }
      i += 1;
      continue;
    }

    if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push(<hr key={bKey} className="rwb-md-hr" />);
      i += 1;
      continue;
    }

    const headingMatch = /^(#{1,6})\s+(.+)$/.exec(line);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const inline = renderInlineMarkdown(headingMatch[2], bKey, resolveHref, resolveImageSrc, renderLink);
      if (level === 1) {
        blocks.push(
          <h2 key={bKey} className="rwb-md-h2">
            {inline}
          </h2>,
        );
      } else if (level === 2) {
        blocks.push(
          <h3 key={bKey} className="rwb-md-h3">
            {inline}
          </h3>,
        );
      } else if (level === 3) {
        blocks.push(
          <h4 key={bKey} className="rwb-md-h4">
            {inline}
          </h4>,
        );
      } else {
        blocks.push(
          <h5 key={bKey} className="rwb-md-h4">
            {inline}
          </h5>,
        );
      }
      i += 1;
      continue;
    }

    if (trimmed.startsWith('>')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      blocks.push(
        <blockquote key={bKey} className="rwb-md-quote">
          {renderInlineMarkdown(quoteLines.join(' '), bKey, resolveHref, resolveImageSrc, renderLink)}
        </blockquote>,
      );
      continue;
    }

    if (
      line.includes('|') &&
      i + 1 < lines.length &&
      isTableSeparator(lines[i + 1])
    ) {
      const headers = splitTableRow(line);
      const alignments = parseTableAlignments(lines[i + 1]);
      i += 2;
      const bodyRows: string[][] = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes('|')) {
        bodyRows.push(splitTableRow(lines[i]));
        i += 1;
      }
      blocks.push(
        <SafeMarkdownTable
          key={bKey}
          blockKey={bKey}
          headers={headers}
          alignments={alignments}
          bodyRows={bodyRows}
          resolveHref={resolveHref}
          resolveImageSrc={resolveImageSrc}
          renderLink={renderLink}
        />,
      );
      continue;
    }

    if (/^\s*[-*+]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*+]\s+/, ''));
        i += 1;
      }
      blocks.push(
        <ul key={bKey} className="rwb-md-list">
          {items.map((item, idx) => (
            <li key={`${bKey}-li-${idx}`}>
              {renderInlineMarkdown(item, `${bKey}-${idx}`, resolveHref, resolveImageSrc, renderLink)}
            </li>
          ))}
        </ul>,
      );
      continue;
    }

    const olStartMatch = line.match(/^\s*(\d+)\.\s+/);
    if (olStartMatch) {
      const startNum = Number.parseInt(olStartMatch[1], 10);
      const validStart =
        Number.isSafeInteger(startNum) && startNum >= 0 && startNum <= 999_999_999 && startNum !== 1
          ? startNum
          : undefined;
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+\.\s+/, ''));
        i += 1;
      }
      blocks.push(
        <ol
          key={bKey}
          className="rwb-md-list rwb-md-olist"
          start={validStart}
        >
          {items.map((item, idx) => (
            <li key={`${bKey}-li-${idx}`}>
              {renderInlineMarkdown(item, `${bKey}-${idx}`, resolveHref, resolveImageSrc, renderLink)}
            </li>
          ))}
        </ol>,
      );
      continue;
    }

    if (!trimmed) {
      i += 1;
      continue;
    }

    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !isBlockStarter(lines[i]) &&
      !(lines[i].includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
    ) {
      paraLines.push(lines[i]);
      i += 1;
    }
    blocks.push(
      <p key={bKey} className="rwb-md-p">
        {renderInlineMarkdown(paraLines.join(' '), bKey, resolveHref, resolveImageSrc, renderLink)}
      </p>,
    );
  }

  return (
    <div className={className ? `rwb-md-body ${className}` : 'rwb-md-body'}>
      {blocks}
    </div>
  );
}

export interface DataTableColumn {
  key: string;
  label: React.ReactNode;
  align?: 'left' | 'right';
  sortable?: boolean;
  hidden?: boolean;
}

export interface DataTableRow {
  id: string;
  cells: Record<string, React.ReactNode>;
  sortValues?: Record<string, string | number>;
  toneMap?: Record<string, 'up' | 'down' | 'flat' | 'warn'>;
  href?: string;
  attributes?: Record<string, string | undefined>;
}

export interface DataTableProps {
  columns: readonly DataTableColumn[];
  rows: readonly DataTableRow[];
  caption?: string;
  ariaLabel?: string;
  sortKey?: string;
  sortDir?: 'asc' | 'desc';
  defaultSortKey?: string;
  defaultSortDir?: 'asc' | 'desc';
  onSort?: (key: string, nextDir: 'asc' | 'desc') => void;
  emptyTitle?: string;
  emptyText?: string;
  className?: string;
  dense?: boolean;
}

export function DataTable({
  columns,
  rows,
  caption,
  ariaLabel,
  sortKey,
  sortDir,
  defaultSortKey,
  defaultSortDir = 'asc',
  onSort,
  emptyTitle = '暂无记录',
  emptyText = '暂无数据',
  className,
  dense = true,
}: DataTableProps) {
  const [internalSort, setInternalSort] = useState<{ key: string; dir: 'asc' | 'desc' } | null>(
    defaultSortKey ? { key: defaultSortKey, dir: defaultSortDir } : null,
  );

  const activeSortKey = sortKey ?? internalSort?.key;
  const activeSortDir = sortDir ?? internalSort?.dir ?? 'asc';
  const visibleColumns = columns.filter((col) => !col.hidden);

  const sortedRows = useMemo(() => {
    if (onSort || !activeSortKey) return rows;
    return [...rows].sort((a, b) => {
      const aRaw = a.sortValues?.[activeSortKey] ?? a.cells[activeSortKey];
      const bRaw = b.sortValues?.[activeSortKey] ?? b.cells[activeSortKey];
      const aNum = typeof aRaw === 'number' ? aRaw : Number(aRaw);
      const bNum = typeof bRaw === 'number' ? bRaw : Number(bRaw);
      let cmp = 0;
      if (
        typeof aRaw !== 'boolean' &&
        typeof bRaw !== 'boolean' &&
        aRaw !== '' &&
        bRaw !== '' &&
        Number.isFinite(aNum) &&
        Number.isFinite(bNum)
      ) {
        cmp = aNum - bNum;
      } else {
        cmp = String(aRaw ?? '').localeCompare(String(bRaw ?? ''), 'zh-CN');
      }
      return activeSortDir === 'desc' ? -cmp : cmp;
    });
  }, [rows, onSort, activeSortKey, activeSortDir]);

  if (!rows.length) {
    return (
      <StateView variant="empty" title={emptyTitle}>
        <p>{emptyText}</p>
      </StateView>
    );
  }

  const handleSortClick = (key: string) => {
    const nextDir: 'asc' | 'desc' =
      activeSortKey === key && activeSortDir === 'asc' ? 'desc' : 'asc';
    if (onSort) {
      onSort(key, nextDir);
    } else {
      setInternalSort({ key, dir: nextDir });
    }
  };

  const hasSortableColumn = visibleColumns.some((col) => Boolean(col.sortable));

  return (
    <div
      className={className ? `market-table-scroll ${className}` : 'market-table-scroll'}
      tabIndex={0}
      role="region"
      aria-label={ariaLabel || caption || '数据表格'}
    >
      <table
        className={dense ? 'market-table rwb-data-table' : 'market-table'}
        data-no-sort={!hasSortableColumn ? 'true' : undefined}
      >
        {caption ? <caption>{caption}</caption> : null}
        <thead>
          <tr>
            {visibleColumns.map((col) => {
              const isSorted = activeSortKey === col.key;
              return (
                <th
                  key={col.key}
                  scope="col"
                  className={col.align === 'right' ? 'is-num' : undefined}
                  aria-sort={
                    isSorted
                      ? activeSortDir === 'asc'
                        ? 'ascending'
                        : 'descending'
                      : undefined
                  }
                >
                  {col.sortable ? (
                    <button
                      type="button"
                      className="market-sort-btn"
                      data-sort={col.key}
                      onClick={() => handleSortClick(col.key)}
                    >
                      <span>{col.label}</span>
                      {isSorted ? (
                        <span aria-hidden="true">{activeSortDir === 'asc' ? '↑' : '↓'}</span>
                      ) : null}
                    </button>
                  ) : (
                    col.label
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {sortedRows.map((row) => (
            <tr key={row.id} data-row-id={row.id} {...(row.attributes || {})}>
              {visibleColumns.map((col, idx) => {
                const value = row.cells[col.key] ?? '—';
                const tone = row.toneMap?.[col.key];
                const toneClass = tone && tone !== 'flat' ? ` tone-${tone}` : '';
                const safeHref = idx === 0 ? sanitizeHref(row.href) : undefined;
                return (
                  <td
                    key={col.key}
                    className={`${col.align === 'right' ? 'is-num' : ''}${toneClass}`.trim() || undefined}
                  >
                    {safeHref ? (
                      <a
                        className="market-row-link"
                        href={safeHref}
                        target={/^https?:/i.test(safeHref) ? '_blank' : undefined}
                        rel={/^https?:/i.test(safeHref) ? 'noopener noreferrer' : undefined}
                      >
                        {value}
                      </a>
                    ) : (
                      value
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
