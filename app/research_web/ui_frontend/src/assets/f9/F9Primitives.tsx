import { sanitizeHref } from '../../workspace-utils';

export interface F9TableColumn {
  key: string;
  label: string;
  align?: 'left' | 'right';
}

export interface F9TableCell {
  text: string;
  href?: string;
  tone?: 'up' | 'down' | '';
  tooltip?: string;
  className?: string;
}

export function F9Table({
  columns,
  rows,
  emptyText,
  ariaLabel,
}: {
  columns: F9TableColumn[];
  rows: Array<Record<string, string | F9TableCell>>;
  emptyText: string;
  ariaLabel?: string;
}) {
  if (!rows.length) {
    return <div className="rwb-f9-empty">{emptyText}</div>;
  }
  return (
    <div className="rwb-f9-table-wrap" tabIndex={0} role="region" aria-label={ariaLabel || 'F9 数据明细表'}>
      <table className="rwb-f9-table">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} scope="col" className={c.align === 'right' ? 'is-num' : undefined}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rowIdx) => (
            <tr key={`row-${rowIdx}`}>
              {columns.map((col) => {
                const raw = row[col.key];
                const cell: F9TableCell =
                  raw && typeof raw === 'object' ? raw : { text: String(raw ?? '--') };
                const cls = [
                  col.align === 'right' ? 'is-num' : '',
                  cell.tone ? `tone-${cell.tone}` : '',
                  cell.className || '',
                ]
                  .filter(Boolean)
                  .join(' ');
                const safeLink = cell.href ? sanitizeHref(cell.href) : undefined;
                const isExt = Boolean(safeLink && /^https?:/i.test(safeLink));
                return (
                  <td
                    key={col.key}
                    className={cls || undefined}
                    data-tooltip={cell.tooltip || undefined}
                  >
                    {safeLink ? (
                      <a
                        className="rwb-f9-holding-link"
                        href={safeLink}
                        target={isExt ? '_blank' : undefined}
                        rel={isExt ? 'noopener noreferrer' : undefined}
                      >
                        {cell.text}
                      </a>
                    ) : (
                      cell.text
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

export interface F9ArticleItem {
  title: string;
  meta: string;
  summary: string;
  href: string;
}

export function F9ArticleList({ items, emptyText }: { items: F9ArticleItem[]; emptyText: string }) {
  if (!items.length) {
    return <div className="rwb-f9-empty">{emptyText}</div>;
  }
  return (
    <div className="rwb-f9-article-list">
      {items.map((item, idx) => {
        const safeUrl = item.href ? sanitizeHref(item.href) : undefined;
        return (
          <article key={`${item.title}-${idx}`} className="rwb-f9-article">
            <div className="rwb-f9-article-head">
              {safeUrl ? (
                <a href={safeUrl} target="_blank" rel="noopener noreferrer">
                  {item.title}
                </a>
              ) : (
                <strong>{item.title}</strong>
              )}
              {item.meta ? <span>{item.meta}</span> : null}
            </div>
            {item.summary ? <p>{item.summary}</p> : null}
          </article>
        );
      })}
    </div>
  );
}
