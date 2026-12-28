import React from 'react';

export type FileTypeIconKind =
  | 'python'
  | 'notebook'
  | 'markdown'
  | 'spreadsheet'
  | 'csv'
  | 'parquet'
  | 'json'
  | 'chart'
  | 'yaml'
  | 'toml'
  | 'xml'
  | 'js'
  | 'ts'
  | 'react'
  | 'css'
  | 'html'
  | 'rust'
  | 'go'
  | 'java'
  | 'cpp'
  | 'agent'
  | 'pdf'
  | 'word'
  | 'ppt'
  | 'text'
  | 'image'
  | 'svg'
  | 'audio'
  | 'video'
  | 'sql'
  | 'shell'
  | 'env'
  | 'docker'
  | 'git'
  | 'lock'
  | 'archive'
  | 'knowledge'
  | 'report'
  | 'default';

export const ALL_FILE_TYPE_ICON_KINDS: readonly FileTypeIconKind[] = [
  'python',
  'notebook',
  'markdown',
  'spreadsheet',
  'csv',
  'parquet',
  'json',
  'chart',
  'yaml',
  'toml',
  'xml',
  'js',
  'ts',
  'react',
  'css',
  'html',
  'rust',
  'go',
  'java',
  'cpp',
  'agent',
  'pdf',
  'word',
  'ppt',
  'text',
  'image',
  'svg',
  'audio',
  'video',
  'sql',
  'shell',
  'env',
  'docker',
  'git',
  'lock',
  'archive',
  'knowledge',
  'report',
  'default',
];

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
  if (
    lower === 'dockerfile' ||
    lower.startsWith('dockerfile.') ||
    lower === '.dockerignore' ||
    /^docker-compose(\.[^.]+)?\.ya?ml$/.test(lower)
  ) {
    return 'docker';
  }
  if (lower === '.gitignore' || lower === '.gitattributes' || lower === '.gitmodules') {
    return 'git';
  }
  if (
    lower === 'package-lock.json' ||
    lower === 'pnpm-lock.yaml' ||
    lower === 'yarn.lock' ||
    lower === 'poetry.lock' ||
    lower === 'uv.lock' ||
    lower === 'cargo.lock' ||
    lower.endsWith('.lock')
  ) {
    return 'lock';
  }
  if (lower === '.env' || lower.startsWith('.env.')) return 'env';

  const extMatch = lower.match(/\.([a-z0-9]+)$/);
  const ext = extMatch ? extMatch[1] : fmt;

  if (ext === 'py' || ext === 'pyw' || ext === 'pyi') return 'python';
  if (ext === 'ipynb') return 'notebook';
  if (ext === 'md' || ext === 'markdown' || ext === 'mdx') return 'markdown';
  if (ext === 'xlsx' || ext === 'xls' || ext === 'ods') return 'spreadsheet';
  if (ext === 'csv' || ext === 'tsv') return 'csv';
  if (
    ext === 'parquet' ||
    ext === 'feather' ||
    ext === 'arrow' ||
    ext === 'h5' ||
    ext === 'hdf5' ||
    ext === 'pkl' ||
    ext === 'pickle' ||
    ext === 'db' ||
    ext === 'sqlite' ||
    ext === 'sqlite3'
  ) {
    return 'parquet';
  }
  if (ext === 'json' || ext === 'jsonl' || ext === 'jsonc') return 'json';
  if (ext === 'yml' || ext === 'yaml') return 'yaml';
  if (ext === 'toml') return 'toml';
  if (ext === 'xml' || ext === 'plist' || ext === 'xsd' || ext === 'rss') return 'xml';
  if (ext === 'js' || ext === 'mjs' || ext === 'cjs') return 'js';
  if (ext === 'ts' || ext === 'mts' || ext === 'cts') return 'ts';
  if (ext === 'tsx' || ext === 'jsx') return 'react';
  if (ext === 'css' || ext === 'scss' || ext === 'sass' || ext === 'less') return 'css';
  if (ext === 'html' || ext === 'htm') return 'html';
  if (ext === 'rs') return 'rust';
  if (ext === 'go') return 'go';
  if (ext === 'java' || ext === 'kt' || ext === 'kts') return 'java';
  if (ext === 'c' || ext === 'h' || ext === 'cpp' || ext === 'hpp' || ext === 'cc' || ext === 'cxx') {
    return 'cpp';
  }
  if (ext === 'pdf') return 'pdf';
  if (ext === 'docx' || ext === 'doc' || ext === 'rtf') return 'word';
  if (ext === 'pptx' || ext === 'ppt' || ext === 'key') return 'ppt';
  if (ext === 'txt' || ext === 'log' || ext === 'rst' || ext === 'tex') return 'text';
  if (ext === 'svg' || mime === 'image/svg+xml') return 'svg';
  if (
    ext === 'png' ||
    ext === 'jpg' ||
    ext === 'jpeg' ||
    ext === 'webp' ||
    ext === 'gif' ||
    ext === 'bmp' ||
    ext === 'ico' ||
    mime.startsWith('image/')
  ) {
    return 'image';
  }
  if (
    ext === 'mp3' ||
    ext === 'wav' ||
    ext === 'm4a' ||
    ext === 'flac' ||
    ext === 'ogg' ||
    ext === 'aac' ||
    mime.startsWith('audio/')
  ) {
    return 'audio';
  }
  if (
    ext === 'mp4' ||
    ext === 'mov' ||
    ext === 'webm' ||
    ext === 'mkv' ||
    ext === 'avi' ||
    mime.startsWith('video/')
  ) {
    return 'video';
  }
  if (ext === 'sql') return 'sql';
  if (ext === 'sh' || ext === 'bash' || ext === 'zsh' || ext === 'fish' || ext === 'cmd' || ext === 'ps1') {
    return 'shell';
  }
  if (ext === 'ini' || ext === 'cfg' || ext === 'conf' || ext === 'properties') return 'env';
  if (ext === 'zip' || ext === 'tar' || ext === 'gz' || ext === 'tgz' || ext === '7z' || ext === 'rar') {
    return 'archive';
  }

  if (srcType === 'knowledge') return 'knowledge';
  if (srcType === 'report') return 'report';
  return 'default';
}

interface GlyphPrimitive {
  tag: 'path' | 'rect' | 'circle' | 'ellipse' | 'text';
  attrs: Record<string, string>;
  text?: string;
}

const MONO_BADGE_FONT = 'var(--font-mono)';

function badgeGlyph(bg: string, fg: string, label: string, fontSize = '6.2', y = '10.6'): GlyphPrimitive[] {
  return [
    { tag: 'rect', attrs: { x: '1.5', y: '2', width: '13', height: '12', rx: '2.5', fill: bg } },
    {
      tag: 'text',
      attrs: {
        x: '8',
        y,
        'text-anchor': 'middle',
        'font-size': fontSize,
        'font-weight': '700',
        'font-family': MONO_BADGE_FONT,
        fill: fg,
      },
      text: label,
    },
  ];
}

const GLYPH_SPEC: Record<FileTypeIconKind, GlyphPrimitive[]> = {
  python: [
    {
      tag: 'path',
      attrs: {
        d: 'M7.9 2.2c-1.8 0-2.4.8-2.4 1.9v1.5h2.6v.6H4.3c-1.1 0-2.1.8-2.1 2.4 0 1.6.9 2.4 2.1 2.4h1.1V9.5c0-1.2 1-2.2 2.2-2.2h2.7c.9 0 1.6-.7 1.6-1.6V4.1c0-1.1-.9-1.9-2.2-1.9H7.9Zm-1 1.2a.55.55 0 1 1 0 1.1.55.55 0 0 1 0-1.1Z',
        fill: 'var(--fti-py-blue)',
      },
    },
    {
      tag: 'path',
      attrs: {
        d: 'M8.1 13.8c1.8 0 2.4-.8 2.4-1.9v-1.5H7.9v-.6h3.8c1.1 0 2.1-.8 2.1-2.4 0-1.6-.9-2.4-2.1-2.4h-1.1v1.5c0 1.2-1 2.2-2.2 2.2H5.7c-.9 0-1.6.7-1.6 1.6v1.6c0 1.1.9 1.9 2.2 1.9h1.8Zm1-1.2a.55.55 0 1 1 0-1.1.55.55 0 0 1 0 1.1Z',
        fill: 'var(--fti-py-yellow)',
      },
    },
  ],
  notebook: [
    { tag: 'rect', attrs: { x: '3', y: '2', width: '10', height: '12', rx: '1.8', stroke: 'var(--fti-ppt)', 'stroke-width': '1.3', fill: 'none' } },
    { tag: 'path', attrs: { d: 'M1.8 5h2.2M1.8 8h2.2M1.8 11h2.2M6 6.2h4.6M6 9.2h3.4', stroke: 'var(--fti-ppt)', 'stroke-width': '1.25', 'stroke-linecap': 'round' } },
  ],
  markdown: [
    { tag: 'rect', attrs: { x: '1.5', y: '3', width: '13', height: '10', rx: '2', stroke: 'var(--fti-md)', 'stroke-width': '1.35', fill: 'none' } },
    {
      tag: 'path',
      attrs: {
        d: 'M3.7 10.5V5.5l1.9 2.3 1.9-2.3v5M11.3 5.5v4.6m0 0-1.5-1.5m1.5 1.5 1.5-1.5',
        stroke: 'var(--fti-md)',
        'stroke-width': '1.35',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  spreadsheet: [
    { tag: 'path', attrs: { d: 'M3.5 2h6l3 3v9a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z', stroke: 'var(--fti-excel)', 'stroke-width': '1.3', fill: 'none' } },
    { tag: 'path', attrs: { d: 'M9.2 2.2v3h3', stroke: 'var(--fti-excel)', 'stroke-width': '1.15', 'stroke-linejoin': 'round', fill: 'none' } },
    { tag: 'path', attrs: { d: 'M6.1 7.4 9.9 11.8M9.9 7.4 6.1 11.8', stroke: 'var(--fti-excel)', 'stroke-width': '1.35', 'stroke-linecap': 'round' } },
  ],
  csv: [
    { tag: 'rect', attrs: { x: '1.5', y: '2.4', width: '13', height: '11.2', rx: '2', stroke: 'var(--fti-md)', 'stroke-width': '1.3', fill: 'none' } },
    {
      tag: 'text',
      attrs: {
        x: '8',
        y: '10.3',
        'text-anchor': 'middle',
        'font-size': '5.1',
        'font-weight': '700',
        'font-family': MONO_BADGE_FONT,
        fill: 'var(--fti-md)',
      },
      text: 'CSV',
    },
  ],
  parquet: [
    {
      tag: 'path',
      attrs: {
        d: 'M8 2 13.5 5v6L8 14 2.5 11V5L8 2Z',
        stroke: 'var(--fti-chart)',
        'stroke-width': '1.3',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
    {
      tag: 'path',
      attrs: {
        d: 'M2.8 5.2 8 8.2l5.2-3M8 8.2V13.8',
        stroke: 'var(--fti-chart)',
        'stroke-width': '1.2',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  json: [
    {
      tag: 'path',
      attrs: {
        d: 'M5.8 3c-1.1 0-1.6.6-1.6 1.6v1.7c0 .7-.4 1.3-1.1 1.7.7.4 1.1 1 1.1 1.7v1.7c0 1 .5 1.6 1.6 1.6M10.2 3c1.1 0 1.6.6 1.6 1.6v1.7c0 .7.4 1.3 1.1 1.7-.7.4-1.1 1-1.1 1.7v1.7c0 1-.5 1.6-1.6 1.6',
        stroke: 'var(--fti-json)',
        'stroke-width': '1.45',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  chart: [
    { tag: 'path', attrs: { d: 'M2.5 13.2h11M4.2 11.2V8.2M7.6 11.2V6M11 11.2V7.2', stroke: 'var(--fti-chart)', 'stroke-width': '1.5', 'stroke-linecap': 'round' } },
    {
      tag: 'path',
      attrs: {
        d: 'M3.5 6.4 6.8 4 9.5 5.3 12.6 2.8',
        stroke: 'var(--fti-chart)',
        'stroke-width': '1.35',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  yaml: [
    { tag: 'circle', attrs: { cx: '3.6', cy: '4.4', r: '1.2', fill: 'var(--fti-yaml)' } },
    { tag: 'circle', attrs: { cx: '6', cy: '8', r: '1.2', fill: 'var(--fti-yaml)' } },
    { tag: 'circle', attrs: { cx: '6', cy: '11.6', r: '1.2', fill: 'var(--fti-yaml)' } },
    {
      tag: 'path',
      attrs: {
        d: 'M6.4 4.4h6.4M8.8 8h4M8.8 11.6h3.2',
        stroke: 'var(--fti-yaml)',
        'stroke-width': '1.35',
        'stroke-linecap': 'round',
      },
    },
  ],
  toml: [
    {
      tag: 'path',
      attrs: {
        d: 'M4.8 3H3v10h1.8M11.2 3H13v10h-1.8M5.8 5.6h4.4M8 5.6v5.2',
        stroke: 'var(--fti-agent)',
        'stroke-width': '1.35',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  xml: [
    {
      tag: 'path',
      attrs: {
        d: 'M5.4 4.6 2.2 8l3.2 3.4M10.6 4.6 13.8 8l-3.2 3.4M9 3.6 7 12.4',
        stroke: 'var(--fti-sql)',
        'stroke-width': '1.35',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  js: badgeGlyph('var(--fti-js-bg)', 'var(--fti-js-fg)', 'JS', '6.6', '10.7'),
  ts: badgeGlyph('var(--fti-ts-bg)', 'var(--fti-ts-fg)', 'TS', '6.6', '10.7'),
  react: [
    { tag: 'circle', attrs: { cx: '8', cy: '8', r: '1.4', fill: 'var(--fti-react)' } },
    { tag: 'ellipse', attrs: { cx: '8', cy: '8', rx: '6', ry: '2.4', stroke: 'var(--fti-react)', 'stroke-width': '1.15', fill: 'none' } },
    { tag: 'ellipse', attrs: { cx: '8', cy: '8', rx: '6', ry: '2.4', transform: 'rotate(60 8 8)', stroke: 'var(--fti-react)', 'stroke-width': '1.15', fill: 'none' } },
    { tag: 'ellipse', attrs: { cx: '8', cy: '8', rx: '6', ry: '2.4', transform: 'rotate(120 8 8)', stroke: 'var(--fti-react)', 'stroke-width': '1.15', fill: 'none' } },
  ],
  css: badgeGlyph('var(--fti-css-bg)', 'var(--fti-css-fg)', 'CSS', '5.4', '10.4'),
  html: [
    {
      tag: 'path',
      attrs: {
        d: 'M2.8 2.5h10.4l-.9 9.5L8 13.8 3.7 12l-.9-9.5Z',
        stroke: 'var(--fti-html-fg)',
        'stroke-width': '1.3',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
    {
      tag: 'path',
      attrs: {
        d: 'M10.4 5.4H5.8l.2 2.4h4.2l-.3 2.8L8 11.2l-1.9-.6-.1-1',
        stroke: 'var(--fti-html-fg)',
        'stroke-width': '1.25',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  rust: [
    { tag: 'circle', attrs: { cx: '8', cy: '8', r: '3.6', stroke: 'var(--fti-html-fg)', 'stroke-width': '1.3', fill: 'none' } },
    { tag: 'circle', attrs: { cx: '8', cy: '8', r: '1.3', fill: 'var(--fti-html-fg)' } },
    {
      tag: 'path',
      attrs: {
        d: 'M8 2.2v1.6M8 12.2v1.6M2.2 8h1.6M12.2 8h1.6M3.9 3.9l1.1 1.1M11 11l1.1 1.1M12.1 3.9 11 5M5 11l-1.1 1.1',
        stroke: 'var(--fti-html-fg)',
        'stroke-width': '1.3',
        'stroke-linecap': 'round',
      },
    },
  ],
  go: badgeGlyph('var(--fti-ts-bg)', 'var(--fti-react)', 'GO', '6.2', '10.6'),
  java: [
    {
      tag: 'path',
      attrs: {
        d: 'M3.5 6.8h7v3.4a3.2 3.2 0 0 1-3.2 3.2h-.6a3.2 3.2 0 0 1-3.2-3.2V6.8Z',
        stroke: 'var(--fti-pdf)',
        'stroke-width': '1.3',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
    {
      tag: 'path',
      attrs: {
        d: 'M10.5 7.4h1.4a1.5 1.5 0 0 1 0 3h-1.4M6 2.6c0 1 .9 1.2.9 2.2M8.4 2.4c0 1 .9 1.2.9 2.2',
        stroke: 'var(--fti-pdf)',
        'stroke-width': '1.2',
        'stroke-linecap': 'round',
        fill: 'none',
      },
    },
  ],
  cpp: badgeGlyph('var(--fti-ts-bg)', 'var(--fti-word)', 'C+', '6.2', '10.6'),
  agent: [
    {
      tag: 'path',
      attrs: {
        d: 'M8 2.2 9.4 6.6 13.8 8 9.4 9.4 8 13.8 6.6 9.4 2.2 8 6.6 6.6 8 2.2Z',
        stroke: 'var(--fti-agent)',
        'stroke-width': '1.3',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  pdf: [
    { tag: 'path', attrs: { d: 'M3.5 2h6l3 3v9a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z', stroke: 'var(--fti-pdf)', 'stroke-width': '1.3', fill: 'none' } },
    { tag: 'path', attrs: { d: 'M9.2 2.2v3h3', stroke: 'var(--fti-pdf)', 'stroke-width': '1.15', 'stroke-linejoin': 'round', fill: 'none' } },
    {
      tag: 'text',
      attrs: {
        x: '8',
        y: '11.6',
        'text-anchor': 'middle',
        'font-size': '4.8',
        'font-weight': '700',
        'font-family': MONO_BADGE_FONT,
        fill: 'var(--fti-pdf)',
      },
      text: 'PDF',
    },
  ],
  word: [
    { tag: 'path', attrs: { d: 'M3.5 2h6l3 3v9a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z', stroke: 'var(--fti-word)', 'stroke-width': '1.3', fill: 'none' } },
    { tag: 'path', attrs: { d: 'M9.2 2.2v3h3', stroke: 'var(--fti-word)', 'stroke-width': '1.15', 'stroke-linejoin': 'round', fill: 'none' } },
    {
      tag: 'path',
      attrs: {
        d: 'M5.2 7.4 6.3 11.6 8 8.5l1.7 3.1 1.1-4.2',
        stroke: 'var(--fti-word)',
        'stroke-width': '1.3',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  ppt: [
    { tag: 'rect', attrs: { x: '2', y: '2.8', width: '12', height: '9.2', rx: '1.6', stroke: 'var(--fti-ppt)', 'stroke-width': '1.3', fill: 'none' } },
    {
      tag: 'path',
      attrs: {
        d: 'M6.2 9.4V5.4h2.1a1.3 1.3 0 0 1 0 2.6H6.2M8 12v2M5.5 14h5',
        stroke: 'var(--fti-ppt)',
        'stroke-width': '1.3',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  text: [
    { tag: 'path', attrs: { d: 'M3.5 2h6l3 3v8.5a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z', stroke: 'var(--fti-default)', 'stroke-width': '1.3', fill: 'none' } },
    { tag: 'path', attrs: { d: 'M5.2 7.2h5.6M5.2 9.6h5.6M5.2 12h3.4', stroke: 'var(--fti-default)', 'stroke-width': '1.2', 'stroke-linecap': 'round' } },
  ],
  image: [
    { tag: 'rect', attrs: { x: '2', y: '2.5', width: '12', height: '11', rx: '2', stroke: 'var(--fti-image)', 'stroke-width': '1.3', fill: 'none' } },
    { tag: 'circle', attrs: { cx: '5.6', cy: '5.8', r: '1.1', fill: 'var(--fti-image)' } },
    {
      tag: 'path',
      attrs: {
        d: 'M3 11.6 6.2 8.4l2.2 2.1 2-2.2 2.6 3.3',
        stroke: 'var(--fti-image)',
        'stroke-width': '1.25',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  svg: [
    { tag: 'path', attrs: { d: 'M3.5 12.2C4.2 6.8 6.8 4.2 12.5 3.8', stroke: 'var(--fti-json)', 'stroke-width': '1.35', 'stroke-linecap': 'round', fill: 'none' } },
    { tag: 'rect', attrs: { x: '2.2', y: '10.8', width: '2.8', height: '2.8', rx: '0.6', fill: 'var(--fti-json)' } },
    { tag: 'rect', attrs: { x: '11', y: '2.4', width: '2.8', height: '2.8', rx: '0.6', fill: 'var(--fti-json)' } },
    { tag: 'circle', attrs: { cx: '11.4', cy: '11.4', r: '1.4', stroke: 'var(--fti-json)', 'stroke-width': '1.2', fill: 'none' } },
  ],
  audio: [
    {
      tag: 'path',
      attrs: {
        d: 'M3 8.8V7.2M5.5 11V5M8 13V3M10.5 10.6V5.4M13 8.8V7.2',
        stroke: 'var(--fti-sql)',
        'stroke-width': '1.45',
        'stroke-linecap': 'round',
      },
    },
  ],
  video: [
    { tag: 'rect', attrs: { x: '2', y: '3', width: '12', height: '10', rx: '2', stroke: 'var(--fti-yaml)', 'stroke-width': '1.3', fill: 'none' } },
    { tag: 'path', attrs: { d: 'M6.6 5.8 10.6 8l-4 2.2V5.8Z', fill: 'var(--fti-yaml)' } },
  ],
  sql: [
    { tag: 'ellipse', attrs: { cx: '8', cy: '4.2', rx: '4.8', ry: '1.8', stroke: 'var(--fti-sql)', 'stroke-width': '1.3', fill: 'none' } },
    {
      tag: 'path',
      attrs: {
        d: 'M3.2 4.2v7.6c0 1 2.1 1.8 4.8 1.8s4.8-.8 4.8-1.8V4.2M3.2 8c0 1 2.1 1.8 4.8 1.8s4.8-.8 4.8-1.8',
        stroke: 'var(--fti-sql)',
        'stroke-width': '1.3',
        fill: 'none',
      },
    },
  ],
  shell: [
    { tag: 'rect', attrs: { x: '2', y: '2.5', width: '12', height: '11', rx: '2', stroke: 'var(--fti-shell)', 'stroke-width': '1.3', fill: 'none' } },
    {
      tag: 'path',
      attrs: {
        d: 'M4.8 6.2 7 8 4.8 9.8M8.3 9.8h2.9',
        stroke: 'var(--fti-shell)',
        'stroke-width': '1.35',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  env: [
    { tag: 'path', attrs: { d: 'M3 4.8h10M3 8h10M3 11.2h10', stroke: 'var(--fti-zip)', 'stroke-width': '1.3', 'stroke-linecap': 'round' } },
    { tag: 'circle', attrs: { cx: '5.5', cy: '4.8', r: '1.4', fill: 'var(--fti-zip)' } },
    { tag: 'circle', attrs: { cx: '10.5', cy: '8', r: '1.4', fill: 'var(--fti-zip)' } },
    { tag: 'circle', attrs: { cx: '6.5', cy: '11.2', r: '1.4', fill: 'var(--fti-zip)' } },
  ],
  docker: [
    { tag: 'rect', attrs: { x: '3', y: '6.5', width: '2.8', height: '2.4', rx: '0.5', fill: 'var(--fti-react)' } },
    { tag: 'rect', attrs: { x: '6.5', y: '6.5', width: '2.8', height: '2.4', rx: '0.5', fill: 'var(--fti-react)' } },
    { tag: 'rect', attrs: { x: '6.5', y: '3.4', width: '2.8', height: '2.4', rx: '0.5', fill: 'var(--fti-react)' } },
    { tag: 'rect', attrs: { x: '10', y: '6.5', width: '2.8', height: '2.4', rx: '0.5', fill: 'var(--fti-react)' } },
    {
      tag: 'path',
      attrs: {
        d: 'M2 9.8h11.2c.6 0 1 .4.8 1-.6 1.8-2.4 2.8-5.4 2.8-3.4 0-5.8-1.2-6.6-3.8Z',
        stroke: 'var(--fti-react)',
        'stroke-width': '1.2',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  git: [
    { tag: 'circle', attrs: { cx: '5', cy: '4', r: '1.5', stroke: 'var(--fti-ppt)', 'stroke-width': '1.3', fill: 'none' } },
    { tag: 'circle', attrs: { cx: '5', cy: '12', r: '1.5', stroke: 'var(--fti-ppt)', 'stroke-width': '1.3', fill: 'none' } },
    { tag: 'circle', attrs: { cx: '11.2', cy: '6.2', r: '1.5', stroke: 'var(--fti-ppt)', 'stroke-width': '1.3', fill: 'none' } },
    {
      tag: 'path',
      attrs: {
        d: 'M5 5.5v5M5 10.5c0-2.2 1.8-2.8 4.7-3.4',
        stroke: 'var(--fti-ppt)',
        'stroke-width': '1.3',
        'stroke-linecap': 'round',
        fill: 'none',
      },
    },
  ],
  lock: [
    { tag: 'rect', attrs: { x: '3.2', y: '7.2', width: '9.6', height: '6.6', rx: '1.6', stroke: 'var(--fti-agent)', 'stroke-width': '1.3', fill: 'none' } },
    {
      tag: 'path',
      attrs: {
        d: 'M5.5 7.2V5.3a2.5 2.5 0 0 1 5 0v1.9M8 10v1.6',
        stroke: 'var(--fti-agent)',
        'stroke-width': '1.3',
        'stroke-linecap': 'round',
        fill: 'none',
      },
    },
  ],
  archive: [
    { tag: 'rect', attrs: { x: '2.4', y: '2.4', width: '11.2', height: '11.2', rx: '2', stroke: 'var(--fti-zip)', 'stroke-width': '1.3', fill: 'none' } },
    { tag: 'path', attrs: { d: 'M7 4.4h1.4M7.6 6.2H9M7 8h1.4', stroke: 'var(--fti-zip)', 'stroke-width': '1.3', 'stroke-linecap': 'round' } },
    { tag: 'rect', attrs: { x: '6.6', y: '9.4', width: '2.8', height: '2.2', rx: '0.6', stroke: 'var(--fti-zip)', 'stroke-width': '1.15', fill: 'none' } },
  ],
  knowledge: [
    {
      tag: 'path',
      attrs: {
        d: 'M2.2 4.2c1.8-.8 3.9-.6 5.8.6 1.9-1.2 4-1.4 5.8-.6v8.2c-1.8-.8-3.9-.6-5.8.6-1.9-1.2-4-1.4-5.8-.6V4.2ZM8 4.8V13',
        stroke: 'var(--fti-knowledge)',
        'stroke-width': '1.3',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
        fill: 'none',
      },
    },
  ],
  report: [
    { tag: 'path', attrs: { d: 'M3.2 2.2h7.6l2 2V13a1 1 0 0 1-1 1H3.2a1 1 0 0 1-1-1V3.2a1 1 0 0 1 1-1Z', stroke: 'var(--fti-report)', 'stroke-width': '1.3', fill: 'none' } },
    { tag: 'path', attrs: { d: 'M5 6h5.5M5 8.5h5.5M5 11h3.5', stroke: 'var(--fti-report)', 'stroke-width': '1.25', 'stroke-linecap': 'round' } },
  ],
  default: [
    { tag: 'path', attrs: { d: 'M3.5 2h6l3 3v8.5a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z', stroke: 'var(--fti-default)', 'stroke-width': '1.3', fill: 'none' } },
    { tag: 'path', attrs: { d: 'M9.2 2.2v3h3', stroke: 'var(--fti-default)', 'stroke-width': '1.2', fill: 'none' } },
  ],
};

function toReactSvgProps(attrs: Record<string, string>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(attrs)) {
    const camel = k.replace(/-([a-z])/g, (_, ch: string) => ch.toUpperCase());
    out[camel] = v;
  }
  return out;
}

function renderGlyph(kind: FileTypeIconKind): React.ReactNode {
  const spec = GLYPH_SPEC[kind] || GLYPH_SPEC.default;
  return (
    <>
      {spec.map((item, idx) =>
        React.createElement(item.tag, { key: idx, ...toReactSvgProps(item.attrs) }, item.text),
      )}
    </>
  );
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
  const spec = GLYPH_SPEC[resolved] || GLYPH_SPEC.default;
  for (const item of spec) {
    svg.appendChild(svgEl(doc, item.tag, item.attrs, item.text));
  }
  return svg;
}
