import React from 'react';

export type FileTypeIconKind =
  | 'python'
  | 'markdown'
  | 'spreadsheet'
  | 'json'
  | 'chart'
  | 'yaml'
  | 'js'
  | 'ts'
  | 'react'
  | 'css'
  | 'html'
  | 'agent'
  | 'pdf'
  | 'word'
  | 'ppt'
  | 'image'
  | 'sql'
  | 'shell'
  | 'archive'
  | 'knowledge'
  | 'report'
  | 'default';

export interface ResolveFileTypeOptions {
  mimeType?: string;
  format?: string;
  sourceType?: string;
  kind?: FileTypeIconKind;
}

export function resolveFileTypeKind(
  nameOrPath?: string | null,
  opts: ResolveFileTypeOptions = {},
): FileTypeIconKind {
  if (opts.kind) return opts.kind;
  const raw = String(nameOrPath || '').trim();
  const base = raw.split('/').pop() || raw;
  const lower = base.toLowerCase();
  const fmt = String(opts.format || '').trim().toLowerCase().replace(/^\./, '');
  const mime = String(opts.mimeType || '').trim().toLowerCase();
  const srcType = String(opts.sourceType || '').trim().toLowerCase();

  if (lower === 'agents.md' || lower === 'claude.md') return 'agent';
  if (/\.chart\.json$/i.test(lower)) return 'chart';

  const extMatch = lower.match(/\.([a-z0-9]+)$/);
  const ext = extMatch ? extMatch[1] : fmt;

  if (ext === 'py' || ext === 'pyw' || ext === 'ipynb') return 'python';
  if (ext === 'md' || ext === 'markdown' || ext === 'mdx') return 'markdown';
  if (ext === 'xlsx' || ext === 'xls' || ext === 'csv' || ext === 'tsv' || ext === 'ods') return 'spreadsheet';
  if (ext === 'json' || ext === 'jsonl' || ext === 'jsonc') return 'json';
  if (ext === 'yml' || ext === 'yaml') return 'yaml';
  if (ext === 'js' || ext === 'mjs' || ext === 'cjs') return 'js';
  if (ext === 'ts' || ext === 'mts' || ext === 'cts') return 'ts';
  if (ext === 'tsx' || ext === 'jsx') return 'react';
  if (ext === 'css' || ext === 'scss' || ext === 'sass' || ext === 'less') return 'css';
  if (ext === 'html' || ext === 'htm') return 'html';
  if (ext === 'pdf') return 'pdf';
  if (ext === 'docx' || ext === 'doc' || ext === 'rtf') return 'word';
  if (ext === 'pptx' || ext === 'ppt' || ext === 'key') return 'ppt';
  if (
    ext === 'png' ||
    ext === 'jpg' ||
    ext === 'jpeg' ||
    ext === 'svg' ||
    ext === 'webp' ||
    ext === 'gif' ||
    ext === 'bmp' ||
    mime.startsWith('image/')
  ) {
    return 'image';
  }
  if (ext === 'sql') return 'sql';
  if (ext === 'sh' || ext === 'bash' || ext === 'zsh' || ext === 'fish' || ext === 'cmd' || ext === 'ps1') {
    return 'shell';
  }
  if (ext === 'zip' || ext === 'tar' || ext === 'gz' || ext === 'tgz' || ext === '7z' || ext === 'rar') {
    return 'archive';
  }

  if (srcType === 'knowledge') return 'knowledge';
  if (srcType === 'report') return 'report';
  return 'default';
}

function renderGlyph(kind: FileTypeIconKind): React.ReactNode {
  switch (kind) {
    case 'python':
      return (
        <>
          <path
            d="M7.9 2.2c-1.8 0-2.4.8-2.4 1.9v1.5h2.6v.6H4.3c-1.1 0-2.1.8-2.1 2.4 0 1.6.9 2.4 2.1 2.4h1.1V9.5c0-1.2 1-2.2 2.2-2.2h2.7c.9 0 1.6-.7 1.6-1.6V4.1c0-1.1-.9-1.9-2.2-1.9H7.9Zm-1 1.2a.55.55 0 1 1 0 1.1.55.55 0 0 1 0-1.1Z"
            fill="var(--fti-py-blue)"
          />
          <path
            d="M8.1 13.8c1.8 0 2.4-.8 2.4-1.9v-1.5H7.9v-.6h3.8c1.1 0 2.1-.8 2.1-2.4 0-1.6-.9-2.4-2.1-2.4h-1.1v1.5c0 1.2-1 2.2-2.2 2.2H5.7c-.9 0-1.6.7-1.6 1.6v1.6c0 1.1.9 1.9 2.2 1.9h1.8Zm1-1.2a.55.55 0 1 1 0-1.1.55.55 0 0 1 0 1.1Z"
            fill="var(--fti-py-yellow)"
          />
        </>
      );
    case 'markdown':
      return (
        <>
          <rect x="1.5" y="3" width="13" height="10" rx="2" stroke="var(--fti-md)" strokeWidth="1.35" fill="none" />
          <path
            d="M3.7 10.5V5.5l1.9 2.3 1.9-2.3v5M11.3 5.5v4.6m0 0-1.5-1.5m1.5 1.5 1.5-1.5"
            stroke="var(--fti-md)"
            strokeWidth="1.35"
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
          />
        </>
      );
    case 'spreadsheet':
      return (
        <>
          <rect x="2" y="2" width="12" height="12" rx="2" stroke="var(--fti-excel)" strokeWidth="1.35" fill="none" />
          <path
            d="M2.5 5.8h11M2.5 9.6h11M6.3 2.5v11M10.1 2.5v11"
            stroke="var(--fti-excel)"
            strokeWidth="1.2"
          />
        </>
      );
    case 'json':
      return (
        <>
          <path
            d="M5.8 3c-1.1 0-1.6.6-1.6 1.6v1.7c0 .7-.4 1.3-1.1 1.7.7.4 1.1 1 1.1 1.7v1.7c0 1 .5 1.6 1.6 1.6M10.2 3c1.1 0 1.6.6 1.6 1.6v1.7c0 .7.4 1.3 1.1 1.7-.7.4-1.1 1-1.1 1.7v1.7c0 1-.5 1.6-1.6 1.6"
            stroke="var(--fti-json)"
            strokeWidth="1.45"
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
          />
        </>
      );
    case 'chart':
      return (
        <>
          <path
            d="M2.5 13.2h11M4.2 11.2V8.2M7.6 11.2V6M11 11.2V7.2"
            stroke="var(--fti-chart)"
            strokeWidth="1.5"
            strokeLinecap="round"
          />
          <path
            d="M3.5 6.4 6.8 4 9.5 5.3 12.6 2.8"
            stroke="var(--fti-chart)"
            strokeWidth="1.35"
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
          />
        </>
      );
    case 'yaml':
      return (
        <>
          <circle cx="4.5" cy="4.5" r="1.7" fill="var(--fti-yaml)" />
          <circle cx="11.5" cy="11.5" r="1.7" fill="var(--fti-yaml)" />
          <path
            d="M6.2 4.5h3.3a2 2 0 0 1 2 2v3.3M4.5 6.2v3.3a2 2 0 0 0 2 2h3.3"
            stroke="var(--fti-yaml)"
            strokeWidth="1.35"
            strokeLinecap="round"
            fill="none"
          />
        </>
      );
    case 'js':
      return (
        <>
          <rect x="1.5" y="2" width="13" height="12" rx="2.5" fill="var(--fti-js-bg)" />
          <text
            x="8"
            y="10.7"
            textAnchor="middle"
            fontSize="6.6"
            fontWeight="700"
            fontFamily="var(--font-mono)"
            fill="var(--fti-js-fg)"
          >
            JS
          </text>
        </>
      );
    case 'ts':
      return (
        <>
          <rect x="1.5" y="2" width="13" height="12" rx="2.5" fill="var(--fti-ts-bg)" />
          <text
            x="8"
            y="10.7"
            textAnchor="middle"
            fontSize="6.6"
            fontWeight="700"
            fontFamily="var(--font-mono)"
            fill="var(--fti-ts-fg)"
          >
            TS
          </text>
        </>
      );
    case 'react':
      return (
        <>
          <circle cx="8" cy="8" r="1.4" fill="var(--fti-react)" />
          <ellipse cx="8" cy="8" rx="6" ry="2.4" stroke="var(--fti-react)" strokeWidth="1.15" fill="none" />
          <ellipse
            cx="8"
            cy="8"
            rx="6"
            ry="2.4"
            transform="rotate(60 8 8)"
            stroke="var(--fti-react)"
            strokeWidth="1.15"
            fill="none"
          />
          <ellipse
            cx="8"
            cy="8"
            rx="6"
            ry="2.4"
            transform="rotate(120 8 8)"
            stroke="var(--fti-react)"
            strokeWidth="1.15"
            fill="none"
          />
        </>
      );
    case 'css':
      return (
        <>
          <rect x="1.5" y="2" width="13" height="12" rx="2.5" fill="var(--fti-css-bg)" />
          <text
            x="8"
            y="10.4"
            textAnchor="middle"
            fontSize="5.4"
            fontWeight="700"
            fontFamily="var(--font-mono)"
            fill="var(--fti-css-fg)"
          >
            CSS
          </text>
        </>
      );
    case 'html':
      return (
        <>
          <rect x="1.5" y="2" width="13" height="12" rx="2.5" fill="var(--fti-html-bg)" />
          <text
            x="8"
            y="10.8"
            textAnchor="middle"
            fontSize="7.4"
            fontWeight="700"
            fontFamily="var(--font-mono)"
            fill="var(--fti-html-fg)"
          >
            #
          </text>
        </>
      );
    case 'agent':
      return (
        <>
          <circle cx="8" cy="8" r="6" stroke="var(--fti-agent)" strokeWidth="1.35" fill="none" />
          <path
            d="M5.4 6.2 7.3 8 5.4 9.8M8.3 9.8h2.5"
            stroke="var(--fti-agent)"
            strokeWidth="1.35"
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
          />
        </>
      );
    case 'pdf':
      return (
        <>
          <path
            d="M3.5 2h6l3 3v9a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z"
            stroke="var(--fti-pdf)"
            strokeWidth="1.3"
            fill="none"
          />
          <text
            x="8"
            y="11.6"
            textAnchor="middle"
            fontSize="4.9"
            fontWeight="700"
            fontFamily="var(--font-mono)"
            fill="var(--fti-pdf)"
          >
            PDF
          </text>
        </>
      );
    case 'word':
      return (
        <>
          <path
            d="M3.5 2h6l3 3v9a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z"
            stroke="var(--fti-word)"
            strokeWidth="1.3"
            fill="none"
          />
          <path
            d="M5.2 7.2 6.3 11.4 8 8.3l1.7 3.1 1.1-4.2"
            stroke="var(--fti-word)"
            strokeWidth="1.3"
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
          />
        </>
      );
    case 'ppt':
      return (
        <>
          <rect x="2" y="2.8" width="12" height="9.2" rx="1.6" stroke="var(--fti-ppt)" strokeWidth="1.3" fill="none" />
          <path
            d="M6.2 9.4V5.4h2.1a1.3 1.3 0 0 1 0 2.6H6.2M8 12v2M5.5 14h5"
            stroke="var(--fti-ppt)"
            strokeWidth="1.3"
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
          />
        </>
      );
    case 'image':
      return (
        <>
          <rect x="2" y="2.5" width="12" height="11" rx="2" stroke="var(--fti-image)" strokeWidth="1.3" fill="none" />
          <circle cx="5.6" cy="5.8" r="1.1" fill="var(--fti-image)" />
          <path
            d="M3 11.6 6.2 8.4l2.2 2.1 2-2.2 2.6 3.3"
            stroke="var(--fti-image)"
            strokeWidth="1.25"
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
          />
        </>
      );
    case 'sql':
      return (
        <>
          <ellipse cx="8" cy="4.2" rx="4.8" ry="1.8" stroke="var(--fti-sql)" strokeWidth="1.3" fill="none" />
          <path
            d="M3.2 4.2v7.6c0 1 2.1 1.8 4.8 1.8s4.8-.8 4.8-1.8V4.2M3.2 8c0 1 2.1 1.8 4.8 1.8s4.8-.8 4.8-1.8"
            stroke="var(--fti-sql)"
            strokeWidth="1.3"
            fill="none"
          />
        </>
      );
    case 'shell':
      return (
        <>
          <rect x="2" y="2.5" width="12" height="11" rx="2" stroke="var(--fti-shell)" strokeWidth="1.3" fill="none" />
          <path
            d="M4.8 6.2 7 8 4.8 9.8M8.3 9.8h2.9"
            stroke="var(--fti-shell)"
            strokeWidth="1.35"
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
          />
        </>
      );
    case 'archive':
      return (
        <>
          <rect x="2.2" y="2.5" width="11.6" height="11" rx="2" stroke="var(--fti-zip)" strokeWidth="1.3" fill="none" />
          <path
            d="M8 2.8v2M8 6.4v2M8 10v2.5M6.4 8h3.2"
            stroke="var(--fti-zip)"
            strokeWidth="1.35"
            strokeLinecap="round"
          />
        </>
      );
    case 'knowledge':
      return (
        <>
          <path
            d="M2.2 4.2c1.8-.8 3.9-.6 5.8.6 1.9-1.2 4-1.4 5.8-.6v8.2c-1.8-.8-3.9-.6-5.8.6-1.9-1.2-4-1.4-5.8-.6V4.2ZM8 4.8V13"
            stroke="var(--fti-knowledge)"
            strokeWidth="1.3"
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
          />
        </>
      );
    case 'report':
      return (
        <>
          <path
            d="M3.2 2.2h7.6l2 2V13a1 1 0 0 1-1 1H3.2a1 1 0 0 1-1-1V3.2a1 1 0 0 1 1-1Z"
            stroke="var(--fti-report)"
            strokeWidth="1.3"
            fill="none"
          />
          <path
            d="M5 6h5.5M5 8.5h5.5M5 11h3.5"
            stroke="var(--fti-report)"
            strokeWidth="1.25"
            strokeLinecap="round"
          />
        </>
      );
    default:
      return (
        <>
          <path
            d="M3.5 2h6l3 3v8.5a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z"
            stroke="var(--fti-default)"
            strokeWidth="1.3"
            fill="none"
          />
          <path d="M9.2 2.2v3h3" stroke="var(--fti-default)" strokeWidth="1.2" fill="none" />
        </>
      );
  }
}

export function FileTypeIcon({
  name,
  mimeType,
  format,
  sourceType,
  kind,
  size = 15,
  className = 'fg-file-type-icon',
}: {
  name?: string | null;
  mimeType?: string;
  format?: string;
  sourceType?: string;
  kind?: FileTypeIconKind;
  size?: number;
  className?: string;
}) {
  const resolved = resolveFileTypeKind(name, { mimeType, format, sourceType, kind });
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill="none"
      aria-hidden="true"
      data-file-type-icon={resolved}
    >
      {renderGlyph(resolved)}
    </svg>
  );
}

const SVG_NS = 'http://www.w3.org/2000/svg';

function svgEl(doc: Document, tag: string, attrs: Record<string, string>, text?: string): SVGElement {
  const el =
    typeof doc.createElementNS === 'function'
      ? doc.createElementNS(SVG_NS, tag)
      : (doc.createElement(tag) as unknown as SVGElement);
  for (const [k, v] of Object.entries(attrs)) {
    el.setAttribute(k, v);
  }
  if (text !== undefined) el.textContent = text;
  return el;
}

/**
 * Create a matching inline SVG element imperatively (zero innerHTML, 100% tokens.css variables)
 * for contentEditable inline atomic tokens inside FinGPTRichComposer.
 */
export function createFileTypeIconDom(
  doc: Document,
  nameOrPath?: string | null,
  opts: ResolveFileTypeOptions & { size?: number; className?: string } = {},
): SVGElement {
  const resolved = resolveFileTypeKind(nameOrPath, opts);
  const size = String(opts.size ?? 14);
  const svg = svgEl(doc, 'svg', {
    class: opts.className || 'fg-file-type-icon',
    width: size,
    height: size,
    viewBox: '0 0 16 16',
    fill: 'none',
    'aria-hidden': 'true',
    'data-file-type-icon': resolved,
  });
  const add = (tag: string, attrs: Record<string, string>, text?: string) => {
    svg.appendChild(svgEl(doc, tag, attrs, text));
  };

  switch (resolved) {
    case 'python':
      add('path', { d: 'M7.9 2.2c-1.8 0-2.4.8-2.4 1.9v1.5h2.6v.6H4.3c-1.1 0-2.1.8-2.1 2.4 0 1.6.9 2.4 2.1 2.4h1.1V9.5c0-1.2 1-2.2 2.2-2.2h2.7c.9 0 1.6-.7 1.6-1.6V4.1c0-1.1-.9-1.9-2.2-1.9H7.9Zm-1 1.2a.55.55 0 1 1 0 1.1.55.55 0 0 1 0-1.1Z', fill: 'var(--fti-py-blue)' });
      add('path', { d: 'M8.1 13.8c1.8 0 2.4-.8 2.4-1.9v-1.5H7.9v-.6h3.8c1.1 0 2.1-.8 2.1-2.4 0-1.6-.9-2.4-2.1-2.4h-1.1v1.5c0 1.2-1 2.2-2.2 2.2H5.7c-.9 0-1.6.7-1.6 1.6v1.6c0 1.1.9 1.9 2.2 1.9h1.8Zm1-1.2a.55.55 0 1 1 0-1.1.55.55 0 0 1 0 1.1Z', fill: 'var(--fti-py-yellow)' });
      break;
    case 'markdown':
      add('rect', { x: '1.5', y: '3', width: '13', height: '10', rx: '2', stroke: 'var(--fti-md)', 'stroke-width': '1.35', fill: 'none' });
      add('path', { d: 'M3.7 10.5V5.5l1.9 2.3 1.9-2.3v5M11.3 5.5v4.6m0 0-1.5-1.5m1.5 1.5 1.5-1.5', stroke: 'var(--fti-md)', 'stroke-width': '1.35', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', fill: 'none' });
      break;
    case 'spreadsheet':
      add('rect', { x: '2', y: '2', width: '12', height: '12', rx: '2', stroke: 'var(--fti-excel)', 'stroke-width': '1.35', fill: 'none' });
      add('path', { d: 'M2.5 5.8h11M2.5 9.6h11M6.3 2.5v11M10.1 2.5v11', stroke: 'var(--fti-excel)', 'stroke-width': '1.2' });
      break;
    case 'json':
      add('path', { d: 'M5.8 3c-1.1 0-1.6.6-1.6 1.6v1.7c0 .7-.4 1.3-1.1 1.7.7.4 1.1 1 1.1 1.7v1.7c0 1 .5 1.6 1.6 1.6M10.2 3c1.1 0 1.6.6 1.6 1.6v1.7c0 .7.4 1.3 1.1 1.7-.7.4-1.1 1-1.1 1.7v1.7c0 1-.5 1.6-1.6 1.6', stroke: 'var(--fti-json)', 'stroke-width': '1.45', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', fill: 'none' });
      break;
    case 'chart':
      add('path', { d: 'M2.5 13.2h11M4.2 11.2V8.2M7.6 11.2V6M11 11.2V7.2', stroke: 'var(--fti-chart)', 'stroke-width': '1.5', 'stroke-linecap': 'round' });
      add('path', { d: 'M3.5 6.4 6.8 4 9.5 5.3 12.6 2.8', stroke: 'var(--fti-chart)', 'stroke-width': '1.35', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', fill: 'none' });
      break;
    case 'yaml':
      add('circle', { cx: '4.5', cy: '4.5', r: '1.7', fill: 'var(--fti-yaml)' });
      add('circle', { cx: '11.5', cy: '11.5', r: '1.7', fill: 'var(--fti-yaml)' });
      add('path', { d: 'M6.2 4.5h3.3a2 2 0 0 1 2 2v3.3M4.5 6.2v3.3a2 2 0 0 0 2 2h3.3', stroke: 'var(--fti-yaml)', 'stroke-width': '1.35', 'stroke-linecap': 'round', fill: 'none' });
      break;
    case 'js':
      add('rect', { x: '1.5', y: '2', width: '13', height: '12', rx: '2.5', fill: 'var(--fti-js-bg)' });
      add('text', { x: '8', y: '10.7', 'text-anchor': 'middle', 'font-size': '6.6', 'font-weight': '700', 'font-family': 'var(--font-mono)', fill: 'var(--fti-js-fg)' }, 'JS');
      break;
    case 'ts':
      add('rect', { x: '1.5', y: '2', width: '13', height: '12', rx: '2.5', fill: 'var(--fti-ts-bg)' });
      add('text', { x: '8', y: '10.7', 'text-anchor': 'middle', 'font-size': '6.6', 'font-weight': '700', 'font-family': 'var(--font-mono)', fill: 'var(--fti-ts-fg)' }, 'TS');
      break;
    case 'react':
      add('circle', { cx: '8', cy: '8', r: '1.4', fill: 'var(--fti-react)' });
      add('ellipse', { cx: '8', cy: '8', rx: '6', ry: '2.4', stroke: 'var(--fti-react)', 'stroke-width': '1.15', fill: 'none' });
      add('ellipse', { cx: '8', cy: '8', rx: '6', ry: '2.4', transform: 'rotate(60 8 8)', stroke: 'var(--fti-react)', 'stroke-width': '1.15', fill: 'none' });
      add('ellipse', { cx: '8', cy: '8', rx: '6', ry: '2.4', transform: 'rotate(120 8 8)', stroke: 'var(--fti-react)', 'stroke-width': '1.15', fill: 'none' });
      break;
    case 'css':
      add('rect', { x: '1.5', y: '2', width: '13', height: '12', rx: '2.5', fill: 'var(--fti-css-bg)' });
      add('text', { x: '8', y: '10.4', 'text-anchor': 'middle', 'font-size': '5.4', 'font-weight': '700', 'font-family': 'var(--font-mono)', fill: 'var(--fti-css-fg)' }, 'CSS');
      break;
    case 'html':
      add('rect', { x: '1.5', y: '2', width: '13', height: '12', rx: '2.5', fill: 'var(--fti-html-bg)' });
      add('text', { x: '8', y: '10.8', 'text-anchor': 'middle', 'font-size': '7.4', 'font-weight': '700', 'font-family': 'var(--font-mono)', fill: 'var(--fti-html-fg)' }, '#');
      break;
    case 'agent':
      add('circle', { cx: '8', cy: '8', r: '6', stroke: 'var(--fti-agent)', 'stroke-width': '1.35', fill: 'none' });
      add('path', { d: 'M5.4 6.2 7.3 8 5.4 9.8M8.3 9.8h2.5', stroke: 'var(--fti-agent)', 'stroke-width': '1.35', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', fill: 'none' });
      break;
    case 'pdf':
      add('path', { d: 'M3.5 2h6l3 3v9a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z', stroke: 'var(--fti-pdf)', 'stroke-width': '1.3', fill: 'none' });
      add('text', { x: '8', y: '11.6', 'text-anchor': 'middle', 'font-size': '4.9', 'font-weight': '700', 'font-family': 'var(--font-mono)', fill: 'var(--fti-pdf)' }, 'PDF');
      break;
    case 'word':
      add('path', { d: 'M3.5 2h6l3 3v9a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z', stroke: 'var(--fti-word)', 'stroke-width': '1.3', fill: 'none' });
      add('path', { d: 'M5.2 7.2 6.3 11.4 8 8.3l1.7 3.1 1.1-4.2', stroke: 'var(--fti-word)', 'stroke-width': '1.3', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', fill: 'none' });
      break;
    case 'ppt':
      add('rect', { x: '2', y: '2.8', width: '12', height: '9.2', rx: '1.6', stroke: 'var(--fti-ppt)', 'stroke-width': '1.3', fill: 'none' });
      add('path', { d: 'M6.2 9.4V5.4h2.1a1.3 1.3 0 0 1 0 2.6H6.2M8 12v2M5.5 14h5', stroke: 'var(--fti-ppt)', 'stroke-width': '1.3', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', fill: 'none' });
      break;
    case 'image':
      add('rect', { x: '2', y: '2.5', width: '12', height: '11', rx: '2', stroke: 'var(--fti-image)', 'stroke-width': '1.3', fill: 'none' });
      add('circle', { cx: '5.6', cy: '5.8', r: '1.1', fill: 'var(--fti-image)' });
      add('path', { d: 'M3 11.6 6.2 8.4l2.2 2.1 2-2.2 2.6 3.3', stroke: 'var(--fti-image)', 'stroke-width': '1.25', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', fill: 'none' });
      break;
    case 'sql':
      add('ellipse', { cx: '8', cy: '4.2', rx: '4.8', ry: '1.8', stroke: 'var(--fti-sql)', 'stroke-width': '1.3', fill: 'none' });
      add('path', { d: 'M3.2 4.2v7.6c0 1 2.1 1.8 4.8 1.8s4.8-.8 4.8-1.8V4.2M3.2 8c0 1 2.1 1.8 4.8 1.8s4.8-.8 4.8-1.8', stroke: 'var(--fti-sql)', 'stroke-width': '1.3', fill: 'none' });
      break;
    case 'shell':
      add('rect', { x: '2', y: '2.5', width: '12', height: '11', rx: '2', stroke: 'var(--fti-shell)', 'stroke-width': '1.3', fill: 'none' });
      add('path', { d: 'M4.8 6.2 7 8 4.8 9.8M8.3 9.8h2.9', stroke: 'var(--fti-shell)', 'stroke-width': '1.35', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', fill: 'none' });
      break;
    case 'archive':
      add('rect', { x: '2.2', y: '2.5', width: '11.6', height: '11', rx: '2', stroke: 'var(--fti-zip)', 'stroke-width': '1.3', fill: 'none' });
      add('path', { d: 'M8 2.8v2M8 6.4v2M8 10v2.5M6.4 8h3.2', stroke: 'var(--fti-zip)', 'stroke-width': '1.35', 'stroke-linecap': 'round' });
      break;
    case 'knowledge':
      add('path', { d: 'M2.2 4.2c1.8-.8 3.9-.6 5.8.6 1.9-1.2 4-1.4 5.8-.6v8.2c-1.8-.8-3.9-.6-5.8.6-1.9-1.2-4-1.4-5.8-.6V4.2ZM8 4.8V13', stroke: 'var(--fti-knowledge)', 'stroke-width': '1.3', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', fill: 'none' });
      break;
    case 'report':
      add('path', { d: 'M3.2 2.2h7.6l2 2V13a1 1 0 0 1-1 1H3.2a1 1 0 0 1-1-1V3.2a1 1 0 0 1 1-1Z', stroke: 'var(--fti-report)', 'stroke-width': '1.3', fill: 'none' });
      add('path', { d: 'M5 6h5.5M5 8.5h5.5M5 11h3.5', stroke: 'var(--fti-report)', 'stroke-width': '1.25', 'stroke-linecap': 'round' });
      break;
    default:
      add('path', { d: 'M3.5 2h6l3 3v8.5a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z', stroke: 'var(--fti-default)', 'stroke-width': '1.3', fill: 'none' });
      add('path', { d: 'M9.2 2.2v3h3', stroke: 'var(--fti-default)', 'stroke-width': '1.2', fill: 'none' });
      break;
  }
  return svg;
}
