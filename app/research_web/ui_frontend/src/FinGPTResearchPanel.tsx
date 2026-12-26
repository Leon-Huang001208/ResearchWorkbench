import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, GlassModal, notifyToast, Select, ToggleSwitch } from './components';
import { cleanHarnessDisplayName, ProviderIcon, ShellIcon } from './icons';
import { smoothScrollToBottom, syncScrollEdgeFade } from './FinGPTHistorySidebar';
import { FileTypeIcon } from './FileTypeIcon';
import { SafeMarkdown, sanitizeHref, type SafeMarkdownLinkInfo } from './workspace-utils';
import { extractFinGPTWorkspaceFilePath, resolveFinGPTWorkspaceHref } from './fingpt-ticker-links';
import { FinGPTInteractiveChart, parseInteractiveChartSpec } from './FinGPTInteractiveChart';
import { FinGPTSpreadsheetViewer } from './FinGPTSpreadsheetViewer';
import type {
  AiNoteGroup,
  AiNoteItem,
  FilePreviewResponse,
  FinGPTM2Api,
  FinGPTM3Api,
  QualitySummary,
  ResearchPanelTabId,
  ResearchSource,
  ResearchStep,
  ResearchTurnActivity,
  ResearchTurnMeta,
  TodoProgress,
  TodoTreeTopic,
  UserNotesState,
  WorkspaceFileItem,
} from './fingpt-m2-types';

const BATCH_SIZE = 30;

const STATUS_LABELS: Record<string, string> = {
  completed: '已完成',
  done: '已完成',
  success: '已完成',
  failed: '失败',
  running: '执行中',
  in_progress: '执行中',
  pending: '待处理',
  cancelled: '已停止',
  interrupted: '已中断',
  passed: '核验通过',
  incomplete: '有待核实',
  invalid: '检查未通过',
};

const SOURCE_FILTERS: ReadonlyArray<{ id: 'all' | 'datahub' | 'web' | 'document'; label: string }> = [
  { id: 'all', label: '全部' },
  { id: 'datahub', label: 'DataHub' },
  { id: 'web', label: '外部网页' },
  { id: 'document', label: '文档' },
];

const CATEGORY_LABELS: Record<string, string> = {
  uploads: '上传',
  references: '引用',
  artifacts: '产出',
};

const SOURCE_TYPE_LABELS: Record<string, string> = {
  upload: '本地上传',
  knowledge: '知识库',
  report: '报告库',
};

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : '操作未完成，请重试。';
}

function sourceNumber(s: ResearchSource, i: number): number {
  return /^S[1-9]\d*$/.test(s.id) ? Number(s.id.slice(1)) : i + 1;
}

function workspaceFileIcon(name: string, mime?: string): string {
  const lower = name.toLowerCase();
  if (/\.chart\.json$/i.test(lower)) return 'chart';
  if ((mime && mime.startsWith('image/')) || /\.(png|jpe?g|svg|webp|gif)$/.test(lower)) return 'image';
  if (/\.(py|js|mjs|ts|tsx|json|sh|sql)$/.test(lower)) return 'code';
  if (/\.(csv|xlsx?|tsv)$/.test(lower)) return 'table';
  return 'document';
}

function formatFileSize(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDuration(ms?: number | null): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '--';
  return ms < 1000 ? `${Math.round(ms)}ms` : `${(ms / 1000).toFixed(1)}s`;
}

function formatTokens(usage?: ResearchTurnMeta['tokenUsage']): string {
  if (!usage) return '--';
  const input = typeof usage.inputTokens === 'number' && Number.isFinite(usage.inputTokens) ? usage.inputTokens : null;
  const output = typeof usage.outputTokens === 'number' && Number.isFinite(usage.outputTokens) ? usage.outputTokens : null;
  const total = typeof usage.totalTokens === 'number' && Number.isFinite(usage.totalTokens) ? usage.totalTokens : null;
  const fmt = (v: number) => v.toLocaleString('en-US');
  if (input !== null || output !== null) {
    return `${input !== null ? fmt(input) : '--'} / ${output !== null ? fmt(output) : '--'}`;
  }
  return total !== null ? fmt(total) : '--';
}

function downloadBlob(blob: Blob, filename: string) {
  const href = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = href;
  a.download = filename;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(href), 1000);
}

function rowsToCsv(rows: Record<string, unknown>[]): string {
  if (!rows.length) return '';
  const keys = Array.from(new Set(rows.flatMap((row) => Object.keys(row || {}))));
  const escape = (val: unknown) => {
    const str = val == null ? '' : typeof val === 'object' ? JSON.stringify(val) : String(val);
    return /[",\r\n]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str;
  };
  return [keys.map(escape).join(','), ...rows.map((row) => keys.map((k) => escape(row?.[k])).join(','))].join('\n');
}

function shortHarnessLabel(meta?: ResearchTurnMeta): string {
  const raw = cleanHarnessDisplayName(meta?.harnessName || meta?.harnessId || '');
  if (!raw) return '外置';
  if (/claude/i.test(raw)) return 'Claude';
  if (/codex/i.test(raw)) return 'Codex';
  if (/antigravity|\bagy\b/i.test(raw)) return 'Antigravity';
  if (/\bdsh\b|deepseek/i.test(raw)) return 'DeepSeek Harness';
  if (/opencode/i.test(raw)) return 'OpenCode';
  if (/openclaw/i.test(raw)) return 'OpenClaw';
  if (/hermes/i.test(raw)) return 'Hermes';
  return raw.slice(0, 14);
}

export function compactAgentBadgeLabel(
  agentLabel?: string,
  harnessId?: string,
  collabBranchId?: string,
): { display: string; full: string } {
  const full = cleanHarnessDisplayName(agentLabel || '') || (collabBranchId ? `分支 ${collabBranchId}` : '');
  const idLow = (harnessId || '').trim().toLowerCase();
  let short = '';
  if (idLow === 'builtin-claude' || /claude/i.test(idLow)) short = 'Claude Code';
  else if (idLow === 'builtin-codex' || /codex/i.test(idLow)) short = 'Codex CLI';
  else if (idLow === 'builtin-agy' || /antigravity|\bagy\b/i.test(idLow)) short = 'Antigravity';
  else if (idLow === 'builtin-external-dsh' || /deepseek|\bdsh\b/i.test(idLow)) short = 'DeepSeek Harness';
  else if (idLow === 'builtin-opencode' || /opencode/i.test(idLow)) short = 'OpenCode';
  else if (idLow === 'builtin-openclaw' || /openclaw/i.test(idLow)) short = 'OpenClaw';
  else if (idLow === 'builtin-hermes' || /hermes/i.test(idLow)) short = 'Hermes';
  if (!short && full) {
    const segments = full.split('·').map((seg) => cleanHarnessDisplayName(seg.trim())).filter(Boolean);
    short = segments.length > 1 ? segments[segments.length - 1] : full;
  }
  return { display: short || full, full: full || short };
}

function AgentAttributionBadge({
  agentLabel,
  harnessId,
  collabBranchId,
}: {
  agentLabel?: string;
  harnessId?: string;
  collabBranchId?: string;
}) {
  const { display, full } = compactAgentBadgeLabel(agentLabel, harnessId, collabBranchId);
  if (!display) return null;
  return (
    <span
      className="fg-agent-attr-badge"
      data-agent-attribution={full}
      data-collab-branch-id={collabBranchId || undefined}
      title={full}
    >
      {harnessId && <ProviderIcon id={harnessId} size={12} className="fg-agent-attr-icon" />}
      <span>{display}</span>
    </span>
  );
}

function parseInlineCsvPreview(text: string, file: WorkspaceFileItem, maxRows = 50): FilePreviewResponse {
  const delimiter = /\.tsv$/i.test(file.name) ? '\t' : ',';
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = '';
  let inQuotes = false;
  const src = text.replace(/^\uFEFF/, '');
  for (let i = 0; i < src.length; i += 1) {
    const ch = src[i];
    if (inQuotes) {
      if (ch === '"' && src[i + 1] === '"') {
        cell += '"';
        i += 1;
      } else if (ch === '"') {
        inQuotes = false;
      } else {
        cell += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === delimiter) {
      row.push(cell);
      cell = '';
    } else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && src[i + 1] === '\n') i += 1;
      row.push(cell);
      if (row.some((c) => c.trim().length > 0)) rows.push(row);
      row = [];
      cell = '';
    } else {
      cell += ch;
    }
  }
  if (cell.length > 0 || row.length > 0) {
    row.push(cell);
    if (row.some((c) => c.trim().length > 0)) rows.push(row);
  }
  const columns = rows.length ? rows[0].map((c, idx) => c.trim() || `col_${idx + 1}`) : [];
  const dataRows = rows.slice(1);
  return {
    path: file.path,
    name: file.name,
    kind: 'table',
    tableFormat: /\.tsv$/i.test(file.name) ? 'tsv' : 'csv',
    mimeType: file.mimeType || 'text/csv',
    sizeBytes: file.sizeBytes,
    previewUrl: file.previewUrl || '',
    downloadUrl: file.downloadUrl || file.previewUrl || '',
    columns,
    headers: columns,
    rows: dataRows.slice(0, maxRows),
    totalRows: dataRows.length,
    totalCols: columns.length,
    truncated: dataRows.length > maxRows,
    rawText: src.slice(0, 128 * 1024),
    rawTruncated: src.length > 128 * 1024,
    sheetNames: [],
    activeSheet: '',
  };
}

interface FileTreeDirNode {
  type: 'dir';
  path: string;
  name: string;
  children: FileTreeNode[];
  fileCount: number;
}

interface FileTreeLeafNode {
  type: 'file';
  path: string;
  name: string;
  file: WorkspaceFileItem;
}

type FileTreeNode = FileTreeDirNode | FileTreeLeafNode;

function buildWorkspaceFileTree(files: WorkspaceFileItem[]): {
  nodes: FileTreeNode[];
  dirPaths: string[];
} {
  const rootChildren = new Map<string, FileTreeDirNode | FileTreeLeafNode>();
  const allDirs: string[] = [];

  function ensureDir(map: Map<string, FileTreeNode>, seg: string, fullPath: string): FileTreeDirNode {
    const existing = map.get(`d:${seg}`);
    if (existing && existing.type === 'dir') return existing;
    const node: FileTreeDirNode = {
      type: 'dir',
      path: fullPath,
      name: seg,
      children: [],
      fileCount: 0,
    };
    map.set(`d:${seg}`, node);
    allDirs.push(fullPath);
    return node;
  }

  const dirChildMaps = new WeakMap<FileTreeDirNode, Map<string, FileTreeNode>>();

  for (const file of files) {
    const cleanPath = String(file.path || file.name || '').replace(/^\/+/, '').replace(/^\.\//, '');
    const parts = cleanPath.split('/').filter(Boolean);
    if (parts.length <= 1) {
      rootChildren.set(`f:${cleanPath}`, {
        type: 'file',
        path: file.path,
        name: file.name || cleanPath,
        file,
      });
      continue;
    }
    let curMap = rootChildren;
    let curPrefix = '';
    for (let idx = 0; idx < parts.length - 1; idx += 1) {
      const seg = parts[idx];
      curPrefix = curPrefix ? `${curPrefix}/${seg}` : seg;
      const dir = ensureDir(curMap, seg, curPrefix);
      dir.fileCount += 1;
      let nextMap = dirChildMaps.get(dir);
      if (!nextMap) {
        nextMap = new Map<string, FileTreeNode>();
        dirChildMaps.set(dir, nextMap);
      }
      curMap = nextMap;
    }
    const leafName = parts[parts.length - 1];
    curMap.set(`f:${file.path}`, {
      type: 'file',
      path: file.path,
      name: leafName,
      file,
    });
  }

  function finalize(map: Map<string, FileTreeNode>): FileTreeNode[] {
    const dirs: FileTreeDirNode[] = [];
    const leaves: FileTreeLeafNode[] = [];
    for (const node of map.values()) {
      if (node.type === 'dir') {
        const childMap = dirChildMaps.get(node);
        node.children = childMap ? finalize(childMap) : [];
        dirs.push(node);
      } else {
        leaves.push(node);
      }
    }
    dirs.sort((a, b) => a.name.localeCompare(b.name, 'zh-CN'));
    leaves.sort((a, b) => a.name.localeCompare(b.name, 'zh-CN'));
    return [...dirs, ...leaves];
  }

  return {
    nodes: finalize(rootChildren),
    dirPaths: allDirs,
  };
}

function isImageFile(name: string, mime?: string): boolean {
  return Boolean((mime && mime.startsWith('image/')) || /\.(png|jpe?g|svg|webp|gif)$/i.test(name));
}

function isTableFile(name: string): boolean {
  return /\.(csv|xlsx?|tsv)$/i.test(name);
}

function isTextFile(name: string): boolean {
  return /\.(md|txt|py|json|js|mjs|ts|tsx|log|yaml|yml|sql|html|css)$/i.test(name);
}

export interface FinGPTResearchPanelProps {
  sessionId?: string;
  sessionKey: string;
  sharedDesk: boolean;
  activeTab: ResearchPanelTabId;
  onTabChange: (tab: ResearchPanelTabId) => void;
  onClose?: () => void;
  running: boolean;
  sources: ResearchSource[];
  sourceDetails: Map<number, string>;
  focusedSource: number;
  historyId?: string;
  queryRows?: (datasetId: string, historyId?: string, offset?: number) => Promise<Record<string, unknown>[]>;
  plan: ResearchStep[];
  steps: ResearchStep[];
  turns?: ResearchTurnActivity[];
  turnMeta?: ResearchTurnMeta;
  inputFiles: WorkspaceFileItem[];
  artifactFiles: WorkspaceFileItem[];
  workspaceFiles: WorkspaceFileItem[];
  legacyFiles: { name: string; url: string }[];
  userNotes: UserNotesState;
  aiNotes: AiNoteItem[];
  todoProgress?: TodoProgress | null;
  todoTree?: TodoTreeTopic[];
  aiNoteGroups?: AiNoteGroup[];
  legacyNotes: { title: string; body: string }[];
  qualitySummary?: QualitySummary;
  legacyQuality?: string;
  legacyIssues?: string[];
  m2?: FinGPTM2Api;
  m3?: FinGPTM3Api;
  requestedFile?: { file: WorkspaceFileItem; nonce: number } | null;
  onOpenMaterialModal?: () => void;
  onExcerptToNotes?: (payload: { text: string; sourceLabel?: string; sourceId?: string }) => Promise<void>;
  onOpenSource?: (n: number) => void;
  onLog?: (event: string) => void;
}

function PanelSourceItem({
  item,
  n,
  detail,
  focused,
  historyId,
  queryRows,
  matchedFile,
  onPreviewFile,
  onExcerpt,
  onLog,
}: {
  item: ResearchSource;
  n: number;
  detail?: string;
  focused: boolean;
  historyId?: string;
  queryRows?: (datasetId: string, historyId?: string, offset?: number) => Promise<Record<string, unknown>[]>;
  matchedFile?: WorkspaceFileItem;
  onPreviewFile?: (file: WorkspaceFileItem) => void;
  onExcerpt?: () => Promise<void>;
  onLog?: (event: string) => void;
}) {
  const [rows, setRows] = useState<Record<string, unknown>[]>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [expanded, setExpanded] = useState(false);
  const [excerpting, setExcerpting] = useState(false);
  const url = sanitizeHref(item.url);

  async function inspect() {
    if (rows || !item.datasetId || !queryRows) {
      setExpanded(!expanded);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const result = await queryRows(item.datasetId, historyId, item.row_offset);
      if (!result.length) throw new Error('这条快照记录暂时无法读取。');
      setRows(result);
      setExpanded(true);
    } catch (e) {
      setError(errorText(e));
      onLog?.('source_unavailable');
    } finally {
      setLoading(false);
    }
  }

  async function handleExcerpt() {
    if (!onExcerpt || excerpting) return;
    setExcerpting(true);
    try {
      await onExcerpt();
    } finally {
      setExcerpting(false);
    }
  }

  const providerLabel = item.institution || (item.provider === 'ext_alphadesk' ? 'AlphaDesk' : item.provider);
  const dateLabel = item.sourceDate || item.asof || '';
  const kindBadge =
    item.sourceKind === 'datahub' ? (
      <Badge size="sm" tone="info" className="fg-source-kind" data-source-kind="datahub">DataHub</Badge>
    ) : item.sourceKind === 'web' ? (
      <Badge size="sm" tone="warning" className="fg-source-kind" data-source-kind="web">外部网页</Badge>
    ) : item.sourceKind === 'document' ? (
      <Badge size="sm" tone="neutral" className="fg-source-kind" data-source-kind="document">文档</Badge>
    ) : null;

  const metaParts = [
    providerLabel,
    item.channel && item.channel !== providerLabel ? item.channel : '',
    dateLabel,
    item.accessedAt && !dateLabel ? `访问时间 ${item.accessedAt}` : item.accessedAt ? `访问时间 ${item.accessedAt}` : '',
  ].filter((v) => v && v !== item.title);
  const visitCount = Number(item.visitCount ?? 1) || 1;

  const columns = useMemo(
    () => (rows && rows.length ? Array.from(new Set(rows.flatMap((r) => Object.keys(r || {})))).slice(0, 8) : []),
    [rows],
  );

  return (
    <li id={`fg-source-${n}`} className="fg-source-card" tabIndex={-1} data-active={focused} data-source-index={n} data-source-kind={item.sourceKind || undefined}>
      <span className="fg-source-id is-num" aria-label={`S${n}`}>{String(n).padStart(2, '0')}</span>
      <div className="fg-source-body" data-snapshot={Boolean(item.datasetId)}>
        <div className="fg-source-head">
          <strong>
            {url ? (
              <a href={url} target="_blank" rel="noopener noreferrer">
                {item.title || item.id}
                {item.sourceKind === 'web' && <ShellIcon name="externalLink" />}
              </a>
            ) : matchedFile && onPreviewFile ? (
              <button type="button" className="fg-link-button" onClick={() => onPreviewFile(matchedFile)}>
                {item.title || item.id}
              </button>
            ) : (
              item.title || item.id
            )}
          </strong>
          {kindBadge}
          <AgentAttributionBadge agentLabel={item.agentLabel} harnessId={item.harnessId} collabBranchId={item.collabBranchId} />
          <div className="fg-source-actions fg-hover-actions">
            {item.datasetId && queryRows && (
              <Button
                size="sm"
                variant="ghost"
                className="fg-icon-action"
                pending={loading}
                aria-label={expanded ? '收起数据' : '查看数据'}
                data-tooltip={expanded ? '收起数据' : '查看数据'}
                onClick={() => void inspect()}
              >
                <ShellIcon name="table" />
              </Button>
            )}
            {matchedFile && onPreviewFile && (
              <Button
                size="sm"
                variant="ghost"
                className="fg-icon-action"
                aria-label={`预览文档 ${item.title || item.id}`}
                data-tooltip="预览文档"
                onClick={() => onPreviewFile(matchedFile)}
              >
                <ShellIcon name="eye" />
              </Button>
            )}
            {onExcerpt && (
              <Button
                size="sm"
                variant="ghost"
                className="fg-icon-action"
                pending={excerpting}
                aria-label={`摘录 ${item.title || item.id} 到笔记`}
                data-tooltip="摘录到笔记"
                onClick={() => void handleExcerpt()}
              >
                <ShellIcon name="bookmark" />
              </Button>
            )}
          </div>
        </div>
        {detail ? (
          <div className="fg-source-detail-inline">
            <small className="fg-ref-meta">
              {metaParts.join(' · ')}
              {visitCount > 1 && (
                <span className="fg-source-visits is-num" data-visit-count={visitCount}>
                  {metaParts.length ? ' · ' : ''}引用 {visitCount} 次
                </span>
              )}
            </small>
            <p>{detail}</p>
            {item.asof && <small>来源时间 {item.asof}</small>}
          </div>
        ) : (
          <small className="fg-ref-meta">
            {metaParts.join(' · ')}
            {visitCount > 1 && (
              <span className="fg-source-visits is-num" data-visit-count={visitCount}>
                {metaParts.length ? ' · ' : ''}引用 {visitCount} 次
              </span>
            )}
          </small>
        )}
        {item.excerpt && <p className="fg-source-excerpt">{item.excerpt}</p>}
        {error && <small role="alert" className="fg-error">{error}</small>}
        {expanded && rows && (
          <div className="fg-source-rows">
            <div className="fg-source-rows-head">
              <small>{item.row_offset === undefined ? `快照前 ${rows.length} 条` : `原始快照第 ${item.row_offset + 1} 条`}</small>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => downloadBlob(new Blob([rowsToCsv(rows)], { type: 'text/csv;charset=utf-8' }), `${item.id || 'data'}.csv`)}
              >
                <ShellIcon name="download" />
                导出 CSV
              </Button>
            </div>
            {columns.length > 0 ? (
              <div className="fg-mini-table-wrap">
                <table className="fg-mini-table">
                  <thead>
                    <tr>{columns.map((col) => <th key={col}>{col}</th>)}</tr>
                  </thead>
                  <tbody>
                    {rows.slice(0, 10).map((row, rIdx) => (
                      <tr key={rIdx}>
                        {columns.map((col) => {
                          const val = row?.[col];
                          return <td key={col}>{val == null ? '--' : typeof val === 'object' ? JSON.stringify(val) : String(val)}</td>;
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <pre>{JSON.stringify(rows, null, 2)}</pre>
            )}
          </div>
        )}
      </div>
    </li>
  );
}

function parseArgsJson(raw?: string): Record<string, unknown> | null {
  if (!raw || !raw.trim()) return null;
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? (parsed as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

export function unwrapStepDisplay(
  step: Pick<ResearchStep, 'kind' | 'name' | 'innerToolName' | 'skillId' | 'skillName' | 'title' | 'args' | 'hint'>,
): { realToolName: string; paramHint: string; skillName: string; displayLabel: string } {
  const argsObj = parseArgsJson(step.args);
  const rawName = (step.name || '').trim();
  const strippedRaw = rawName.replace(/^mcp__[a-z0-9_-]+__/i, '');
  let inner = (step.innerToolName || '').trim();
  if (!inner && /^rwb_datahub_execute_tool$/i.test(strippedRaw) && argsObj) {
    inner = String(argsObj.tool_name || argsObj.tool || argsObj.name || '').trim();
  }
  const realToolName = (inner || strippedRaw).replace(/^mcp__[a-z0-9_-]+__/i, '');
  const skillName = (
    step.skillName ||
    step.skillId ||
    (argsObj ? String(argsObj.skill_name || argsObj.skill_id || '') : '')
  ).trim();

  let paramHint = (step.hint || '').trim();
  if (!paramHint && argsObj) {
    const nestedRaw = argsObj.arguments ?? argsObj.arguments_json ?? argsObj.params;
    const nestedObj =
      nestedRaw && typeof nestedRaw === 'object' && !Array.isArray(nestedRaw)
        ? (nestedRaw as Record<string, unknown>)
        : typeof nestedRaw === 'string'
          ? parseArgsJson(nestedRaw)
          : null;
    const src = nestedObj || argsObj;
    const val =
      src.query ??
      src.keyword ??
      src.asset ??
      src.assets ??
      src.symbol ??
      src.symbols ??
      src.code ??
      src.codes ??
      src.name ??
      src.path ??
      src.file_path ??
      src.dataset ??
      src.series ??
      src.index ??
      src.metric ??
      src.command ??
      '';
    paramHint = Array.isArray(val) ? val.slice(0, 3).map(String).join('、') : String(val || '').trim().slice(0, 72);
  }

  const rawTitle = (step.title || '').trim();
  let displayLabel = rawTitle;
  if (skillName) {
    displayLabel = rawTitle && rawTitle.includes(skillName) ? rawTitle : skillName;
  } else if (
    realToolName &&
    (!rawTitle ||
      rawTitle === rawName ||
      /rwb_datahub_execute_tool|mcp__rwb-datahub__/i.test(rawTitle))
  ) {
    displayLabel = paramHint && paramHint !== realToolName ? `${realToolName} · ${paramHint}` : realToolName;
  }
  return { realToolName, paramHint, skillName, displayLabel: displayLabel || realToolName || '执行步骤' };
}

export function classifyStepVisual(
  step: Pick<ResearchStep, 'kind' | 'name' | 'innerToolName' | 'skillId' | 'skillName' | 'title' | 'args' | 'hint' | 'status' | 'reason'>,
  { legacyAlphaDesk = false }: { legacyAlphaDesk?: boolean } = {},
): { icon: string; verb: string; cleanTitle: string } {
  const kind = (step.kind || '').toLowerCase();
  const unwrapped = unwrapStepDisplay(step);
  const name = unwrapped.realToolName || (step.name || '').trim();
  const title = unwrapped.displayLabel || (step.title || '').trim();
  const combined = `${step.name || ''} ${name} ${title}`.toLowerCase();
  const isRunning = step.status === 'running' || step.status === 'in_progress';
  const isFailed = step.status === 'failed';

  if (kind === 'thinking') {
    return { icon: 'brain', verb: '', cleanTitle: title || '思考过程' };
  }
  if (
    kind === 'skill' ||
    Boolean(unwrapped.skillName) ||
    /^(?:get_skill_guide|read_skill_asset|load_skill|skill)$/i.test(name) ||
    /调用技能|加载技能/.test(title)
  ) {
    const stripped = title.replace(/^(?:已?调用技能|加载研究技能|加载技能)\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'zap',
      verb: isRunning ? '正在调用技能' : '调用技能',
      cleanTitle: unwrapped.skillName || stripped || name,
    };
  }
  if (kind === 'review') {
    return { icon: 'shield', verb: '', cleanTitle: title || '证据核验' };
  }
  if (/steered|纠偏/.test(combined)) {
    return { icon: 'refresh', verb: '', cleanTitle: title || '研究方向已纠偏' };
  }
  if (kind === 'command' || /^(exec|bash|shell|run_command|execute_command)$/i.test(name) || /执行命令|\bbash\b|\bexec\b/.test(combined)) {
    const stripped = title.replace(/^执行命令\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'terminal',
      verb: isRunning ? '正在执行' : '执行命令',
      cleanTitle: stripped && !/^exec$/i.test(stripped) ? stripped : name || 'exec',
    };
  }
  if (kind === 'file_read' || /^(read|read_file|view_file|cat|head|grep|glob|ls|list_dir)$/i.test(name) || /\bread\b|读取文件/.test(combined)) {
    const stripped = title.replace(/^(?:已读取|正在读取|读取)\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'eye',
      verb: isRunning ? '正在读取' : '已读取',
      cleanTitle: stripped || name,
    };
  }
  if (
    kind === 'file' ||
    kind === 'file_write' ||
    /^(write|edit|multiedit|write_file|edit_file|create_file|update_file|apply_patch)$/i.test(name) ||
    /写入文件|编辑文件|创建文件|修改文件/.test(combined)
  ) {
    const isEdit = /edit|update|patch|修改|编辑/i.test(combined);
    const stripped = title.replace(/^(?:新建|更新|写入文件|编辑文件|创建文件|修改文件)\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'fileEdit',
      verb: isEdit ? '编辑文件' : '写入文件',
      cleanTitle: stripped || title || name,
    };
  }
  if (kind === 'web_search' || /web_?search|web_?fetch|联网搜索|tavily|perplexity|search_web/i.test(combined)) {
    const stripped = title.replace(/^联网搜索\s*[·:：-]?\s*/, '').trim();
    return {
      icon: 'globe',
      verb: isRunning ? '正在搜索' : '联网搜索',
      cleanTitle: stripped || name,
    };
  }
  if (
    /mcp__rwb-datahub__|rwb_|search_assets|get_stock_|get_index_|search_announcements|search_research_reports|get_financial_news|query_external_dataset|datahub|pit_/i.test(
      combined,
    )
  ) {
    const verb = legacyAlphaDesk
      ? step.reason === '未确认完成'
        ? '结果未确认'
        : isFailed
          ? '检索失败'
          : isRunning
            ? '正在检索'
            : '完成检索'
      : isRunning
        ? '正在查询'
        : isFailed
          ? '查询失败'
          : '查询数据';
    return { icon: 'database', verb, cleanTitle: title || name };
  }
  if (kind === 'step') {
    return { icon: 'terminal', verb: '', cleanTitle: title || name || '执行步骤' };
  }
  const fallbackVerb = legacyAlphaDesk
    ? step.reason === '未确认完成'
      ? '结果未确认'
      : isFailed
        ? '检索失败'
        : isRunning
          ? '正在检索'
          : '完成检索'
    : isRunning
      ? '正在执行'
      : isFailed
        ? '执行失败'
        : '调用工具';
  return { icon: 'hammer', verb: fallbackVerb, cleanTitle: title || name || '执行步骤' };
}

function PanelStepRow({ step }: { step: ResearchStep }) {
  const [expanded, setExpanded] = useState(false);
  const visual = classifyStepVisual(step);
  const isRunning = step.status === 'running' || step.status === 'in_progress';

  return (
    <div className="fg-panel-step" data-status={step.status} data-kind={step.kind || 'tool'} data-step-icon={isRunning ? 'loaderDashed' : visual.icon}>
      <button
        type="button"
        className="fg-panel-step-trigger"
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
      >
        <ShellIcon name={isRunning ? 'loaderDashed' : visual.icon} />
        {visual.verb && <span className="fg-panel-step-verb">{visual.verb}</span>}
        <span className="fg-panel-step-title">{visual.cleanTitle}</span>
        <AgentAttributionBadge agentLabel={step.agentLabel} harnessId={step.harnessId} collabBranchId={step.collabBranchId} />
        {step.ms !== undefined && <span className="fg-panel-step-ms is-num">{formatDuration(step.ms)}</span>}
        <ShellIcon name={expanded ? 'chevronUp' : 'chevronDown'} />
      </button>
      {expanded && (
        <div className="fg-panel-step-detail">
          <small>{[step.name, STATUS_LABELS[step.status] || step.status, step.reason].filter(Boolean).join(' · ')}</small>
          {step.args && step.args !== '{}' && <pre>{step.args}</pre>}
          {step.detail && <div className="fg-step-body">{step.detail}</div>}
        </div>
      )}
    </div>
  );
}

function WorkspaceFileRowItem({
  file,
  isInput,
  busyPath,
  sessionId,
  m2,
  activeInTabs,
  treeDepth = 0,
  onToggleInclude,
  onDeleteInput,
  onOpenTab,
  onFullscreenPreview,
}: {
  file: WorkspaceFileItem;
  isInput: boolean;
  busyPath: string;
  sessionId?: string;
  m2?: FinGPTM2Api;
  activeInTabs?: boolean;
  treeDepth?: number;
  onToggleInclude?: (file: WorkspaceFileItem, next: boolean) => void;
  onDeleteInput?: (file: WorkspaceFileItem) => void;
  onOpenTab?: (file: WorkspaceFileItem) => void;
  onFullscreenPreview: (file: WorkspaceFileItem) => void;
}) {
  const [inlineOpen, setInlineOpen] = useState(false);
  const [inlinePreview, setInlinePreview] = useState<FilePreviewResponse | null>(null);
  const [previewText, setPreviewText] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState('');
  const [loadingInline, setLoadingInline] = useState(false);
  const reqIdRef = useRef(0);
  const mountedRef = useRef(true);
  const abortRef = useRef<AbortController | null>(null);
  const previewHref = sanitizeHref(file.previewUrl);
  const downloadHref = sanitizeHref(file.downloadUrl || file.previewUrl);
  const isImage = isImageFile(file.name, file.mimeType);
  const isTable = !isImage && isTableFile(file.name);
  const isText = !isImage && !isTable && isTextFile(file.name);
  const canInline = Boolean((isImage && previewHref) || ((isTable || isText) && (previewHref || (m2 && sessionId))));
  const isBusy = busyPath === file.path;

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    reqIdRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    setInlineOpen(false);
    setInlinePreview(null);
    setPreviewText(null);
    setPreviewError('');
    setLoadingInline(false);
  }, [sessionId, file.path]);

  async function loadInlinePreview(sheet = '') {
    const reqId = ++reqIdRef.current;
    abortRef.current?.abort();
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    abortRef.current = controller;
    setLoadingInline(true);
    setPreviewError('');
    try {
      if (m2 && sessionId) {
        try {
          const structured = await m2.previewFile(file.path, {
            sheet,
            maxRows: 50,
            ...(controller ? { signal: controller.signal } : {}),
          });
          if (!mountedRef.current || reqId !== reqIdRef.current) return;
          setInlinePreview(structured);
          return;
        } catch (primaryErr) {
          if (controller?.signal.aborted || (primaryErr instanceof Error && primaryErr.name === 'AbortError')) {
            return;
          }
          if (!previewHref || /\.(xlsx?)$/i.test(file.name)) {
            throw primaryErr;
          }
        }
      }
      if (!previewHref) return;
      const res = await fetch(previewHref, {
        credentials: 'same-origin',
        ...(controller ? { signal: controller.signal } : {}),
      });
      if (!res.ok) throw new Error(`无法预览（HTTP ${res.status}）`);
      const text = (await res.text()).slice(0, 24000);
      if (!mountedRef.current || reqId !== reqIdRef.current) return;
      if (isTable && /\.(csv|tsv)$/i.test(file.name)) {
        setInlinePreview(parseInlineCsvPreview(text, file, 50));
      } else {
        setPreviewText(text);
      }
    } catch (err) {
      if (controller?.signal.aborted || (err instanceof Error && err.name === 'AbortError')) return;
      if (mountedRef.current && reqId === reqIdRef.current) {
        setPreviewError(errorText(err));
      }
    } finally {
      if (mountedRef.current && reqId === reqIdRef.current) {
        setLoadingInline(false);
      }
    }
  }

  async function toggleInline() {
    if (inlineOpen) {
      reqIdRef.current += 1;
      abortRef.current?.abort();
      abortRef.current = null;
      setLoadingInline(false);
      setInlineOpen(false);
      return;
    }
    setInlineOpen(true);
    if (isImage) {
      setLoadingInline(false);
      return;
    }
    if (inlinePreview !== null || previewText !== null) return;
    await loadInlinePreview();
  }

  return (
    <li
      className={`fg-workspace-file-row${treeDepth > 0 ? ' fg-tree-leaf' : ''}`}
      style={treeDepth > 0 ? ({ '--fg-tree-depth': treeDepth } as React.CSSProperties) : undefined}
      data-workspace-file={file.path}
      data-included={isInput ? String(file.includedInTurn !== false) : undefined}
      data-open={inlineOpen || undefined}
      data-tab-active={activeInTabs ? 'true' : undefined}
    >
      <div className="fg-workspace-file-head">
        {isInput && onToggleInclude && (
          <input
            type="checkbox"
            className="fg-file-include-check"
            aria-label={`本轮包含 ${file.name}`}
            data-tooltip={file.includedInTurn !== false ? '本轮作为输入上下文' : '暂不参与本轮'}
            checked={file.includedInTurn !== false}
            disabled={isBusy}
            onChange={(e) => onToggleInclude(file, e.target.checked)}
          />
        )}
        <button
          type="button"
          className="fg-file-row-main"
          data-open-file-tab={file.path}
          data-drill-file={file.path}
          aria-label={`打开 ${file.name}`}
          onClick={() => {
            if (onOpenTab) onOpenTab(file);
            else if (canInline) void toggleInline();
            else onFullscreenPreview(file);
          }}
        >
          <FileTypeIcon name={file.name} mimeType={file.mimeType} sourceType={file.sourceType} size={15} />
          <span className="fg-file-row-copy">
            <span className="fg-workspace-file-name" data-tooltip={file.path}>
              {file.title || file.name}
            </span>
            <small className="fg-file-row-meta">
              {isInput && file.sourceType && <span>{SOURCE_TYPE_LABELS[file.sourceType] || CATEGORY_LABELS[file.category] || file.category}</span>}
              {!isInput && !treeDepth && <span>{CATEGORY_LABELS[file.category] || file.category}</span>}
              {formatFileSize(file.sizeBytes) && <span className="is-num">{formatFileSize(file.sizeBytes)}</span>}
              <AgentAttributionBadge agentLabel={file.agentLabel} harnessId={file.harnessId} collabBranchId={file.collabBranchId} />
            </small>
          </span>
        </button>
        <div className="fg-workspace-file-actions fg-hover-actions">
          {canInline && (
            <Button
              size="sm"
              variant="ghost"
              className="fg-icon-action"
              data-inline-preview={file.path}
              data-loading={loadingInline ? 'true' : undefined}
              aria-expanded={inlineOpen}
              aria-label={inlineOpen ? `收起 ${file.name}` : `预览 ${file.name}`}
              data-tooltip={inlineOpen ? '收起行内预览' : '快速行内预览'}
              onClick={() => void toggleInline()}
            >
              <ShellIcon name={loadingInline ? 'spinner' : 'eye'} />
            </Button>
          )}
          <Button
            size="sm"
            variant="ghost"
            className="fg-icon-action"
            aria-label={`全屏预览 ${file.name}`}
            data-tooltip="全屏预览"
            onClick={() => onFullscreenPreview(file)}
          >
            <ShellIcon name="maximize" />
          </Button>
          {downloadHref && (
            <a
              className="rwb-button fg-icon-action"
              data-variant="ghost"
              data-size="sm"
              href={downloadHref}
              download={file.name}
              aria-label={`下载 ${file.name}`}
              data-tooltip="下载"
            >
              <ShellIcon name="download" />
            </a>
          )}
          {isInput && onDeleteInput && (
            <Button
              size="sm"
              variant="ghost"
              className="fg-icon-action"
              disabled={isBusy}
              aria-label={`移除 ${file.name}`}
              data-tooltip="移除材料"
              onClick={() => onDeleteInput(file)}
            >
              <ShellIcon name="trash" />
            </Button>
          )}
        </div>
      </div>
      {inlineOpen && (
        <div className="fg-workspace-preview" data-inline-kind={inlinePreview?.kind || (isImage ? 'image' : 'text')}>
          {loadingInline && (
            <div className="fg-inline-loading" role="status">
              <ShellIcon name="spinner" />
              <span>正在加载预览…</span>
            </div>
          )}
          {!loadingInline && isImage && previewHref && (
            <div className="fg-inline-image-frame">
              <img src={previewHref} alt={file.name} loading="lazy" />
            </div>
          )}
          {!loadingInline && previewError && <small role="alert" className="fg-error">{previewError}</small>}
          {!loadingInline && !isImage && inlinePreview?.kind === 'chart' && inlinePreview.chartSpec && (
            <div className="fg-inline-chart-preview">
              <FinGPTInteractiveChart spec={inlinePreview.chartSpec} compact onZoom={() => onFullscreenPreview(file)} />
            </div>
          )}
          {!loadingInline && !isImage && inlinePreview?.kind === 'table' && (
            <div className="fg-inline-table-preview">
              <div className="fg-inline-table-bar">
                <small className="is-num">
                  {inlinePreview.totalRows !== undefined
                    ? `共 ${inlinePreview.totalRows} 行${inlinePreview.truncated ? '（已截断，可全屏查看）' : ''}`
                    : `${(inlinePreview.rows || []).length} 行`}
                </small>
                {inlinePreview.sheetNames && inlinePreview.sheetNames.length > 1 && (
                  <Select
                    aria-label={`切换 ${file.name} 工作表`}
                    value={inlinePreview.activeSheet || inlinePreview.sheetNames[0]}
                    onChange={(e) => void loadInlinePreview(e.target.value)}
                  >
                    {inlinePreview.sheetNames.map((sheet) => (
                      <option key={sheet} value={sheet}>{sheet}</option>
                    ))}
                  </Select>
                )}
              </div>
              {(inlinePreview.columns?.length || inlinePreview.rows?.length) ? (
                <div className="fg-mini-table-wrap">
                  <table className="fg-mini-table">
                    <thead>
                      <tr>{(inlinePreview.columns || []).map((col, idx) => <th key={idx}>{col}</th>)}</tr>
                    </thead>
                    <tbody>
                      {(inlinePreview.rows || []).map((row, rIdx) => (
                        <tr key={rIdx}>
                          {row.map((cell, cIdx) => <td key={cIdx}>{cell == null ? '' : String(cell)}</td>)}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="fg-empty-inline">表格暂无可展示数据</p>
              )}
            </div>
          )}
          {!loadingInline && !isImage && inlinePreview?.kind === 'text' && (
            /\.md$/i.test(file.name) ? (
              <div className="fg-body">
                <SafeMarkdown
                  content={inlinePreview.text || ''}
                  resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                  resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                />
              </div>
            ) : (
              <pre>{inlinePreview.text || ''}</pre>
            )
          )}
          {!loadingInline && !isImage && inlinePreview?.kind === 'image' && (
            <div className="fg-inline-image-frame">
              <img src={sanitizeHref(inlinePreview.previewUrl || file.previewUrl)} alt={file.name} loading="lazy" />
            </div>
          )}
          {!loadingInline && !isImage && inlinePreview && !['table', 'text', 'image'].includes(inlinePreview.kind) && (
            <div className="fg-inline-fallback">
              <small>该文件建议使用全屏查看</small>
              <Button size="sm" variant="ghost" onClick={() => onFullscreenPreview(file)}>
                <ShellIcon name="maximize" />
                全屏预览
              </Button>
            </div>
          )}
          {!loadingInline && !isImage && !inlinePreview && previewText !== null && <pre>{previewText}</pre>}
        </div>
      )}
    </li>
  );
}

function AiNoteCard({
  note,
  onExcerpt,
}: {
  note: AiNoteItem;
  onExcerpt?: () => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [excerpting, setExcerpting] = useState(false);

  async function handleExcerpt() {
    if (!onExcerpt || excerpting) return;
    setExcerpting(true);
    try {
      await onExcerpt();
    } finally {
      setExcerpting(false);
    }
  }

  return (
    <div className="fg-ai-note-card">
      <div className="fg-ai-note-head">
        <button
          type="button"
          className="fg-ai-note-toggle"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
        >
          <ShellIcon name={open ? 'chevronDown' : 'chevronRight'} />
          <span>{note.title}</span>
          {note.harnessName && <small>{note.harnessName}</small>}
        </button>
        {onExcerpt && (
          <div className="fg-hover-actions">
            <Button
              size="sm"
              variant="ghost"
              className="fg-icon-action"
              pending={excerpting}
              aria-label={`摘录 ${note.title} 到笔记`}
              data-tooltip="摘录到笔记"
              onClick={() => void handleExcerpt()}
            >
              <ShellIcon name="bookmark" />
            </Button>
          </div>
        )}
      </div>
      {open && (
        <div className="fg-ai-note-body">
          <SafeMarkdown content={note.content} />
        </div>
      )}
    </div>
  );
}

export function FinGPTFilePreviewModal({
  file,
  sessionId,
  m2,
  onClose,
}: {
  file: WorkspaceFileItem | null;
  sessionId?: string;
  m2?: FinGPTM2Api;
  onClose: () => void;
}) {
  const [previewData, setPreviewData] = useState<FilePreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const m2Ref = useRef(m2);
  m2Ref.current = m2;
  const reqIdRef = useRef(0);

  async function loadPreview(target: WorkspaceFileItem, sheet = '') {
    const reqId = ++reqIdRef.current;
    setPreviewLoading(true);
    setPreviewError('');
    try {
      const api = m2Ref.current;
      if (api && sessionId) {
        const data = await api.previewFile(target.path, { sheet, maxRows: 200 });
        if (reqId !== reqIdRef.current) return;
        setPreviewData(data);
        return;
      }
      const url = sanitizeHref(target.previewUrl) || '';
      const dl = sanitizeHref(target.downloadUrl || target.previewUrl) || '';
      if (isImageFile(target.name, target.mimeType)) {
        setPreviewData({
          path: target.path, name: target.name, kind: 'image', mimeType: target.mimeType || 'image/png',
          sizeBytes: target.sizeBytes, previewUrl: url, downloadUrl: dl,
        });
      } else if (/\.pdf$/i.test(target.name)) {
        setPreviewData({
          path: target.path, name: target.name, kind: 'pdf', mimeType: 'application/pdf',
          sizeBytes: target.sizeBytes, previewUrl: url, downloadUrl: dl,
        });
      } else if (isTableFile(target.name) && url) {
        const res = await fetch(url, { credentials: 'same-origin' });
        if (!res.ok) throw new Error(`读取预览失败（HTTP ${res.status}）`);
        if (reqId !== reqIdRef.current) return;
        setPreviewData(parseInlineCsvPreview(await res.text(), target, 200));
      } else if (isTextFile(target.name) && url) {
        const res = await fetch(url, { credentials: 'same-origin' });
        if (!res.ok) throw new Error(`读取预览失败（HTTP ${res.status}）`);
        if (reqId !== reqIdRef.current) return;
        setPreviewData({
          path: target.path, name: target.name, kind: 'text', mimeType: target.mimeType || 'text/plain',
          sizeBytes: target.sizeBytes, previewUrl: url, downloadUrl: dl, text: await res.text(),
        });
      } else {
        setPreviewData({
          path: target.path, name: target.name, kind: 'binary', mimeType: target.mimeType || 'application/octet-stream',
          sizeBytes: target.sizeBytes, previewUrl: url, downloadUrl: dl,
        });
      }
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      setPreviewError(errorText(err));
      setPreviewData(null);
    } finally {
      if (reqId === reqIdRef.current) setPreviewLoading(false);
    }
  }

  useEffect(() => {
    if (!file) {
      reqIdRef.current += 1;
      setPreviewData(null);
      setPreviewError('');
      setPreviewLoading(false);
      return;
    }
    void loadPreview(file);
  }, [file, sessionId]);

  return (
    <GlassModal
      open={Boolean(file)}
      size="xl"
      className="fg-file-preview-modal"
      title={file?.name || '文件预览'}
      onClose={onClose}
    >
      {file && (
        <div className="fg-file-preview-dialog">
          <div className="fg-file-preview-bar">
            <div className="fg-file-preview-meta">
              <span>{file.path}</span>
              {formatFileSize(previewData?.sizeBytes ?? file.sizeBytes) && (
                <small className="is-num">{formatFileSize(previewData?.sizeBytes ?? file.sizeBytes)}</small>
              )}
              {previewData?.kind === 'table' && previewData.totalRows !== undefined && (
                <small className="is-num">
                  共 {previewData.totalRows} 行{previewData.truncated ? '（预览前 200 行）' : ''}
                </small>
              )}
            </div>
            <div className="fg-file-preview-actions">
              {previewData?.kind === 'table' && previewData.sheetNames && previewData.sheetNames.length > 1 && (
                <Select
                  aria-label="选择工作表"
                  value={previewData.activeSheet || previewData.sheetNames[0]}
                  onChange={(e) => void loadPreview(file, e.target.value)}
                >
                  {previewData.sheetNames.map((sheet) => (
                    <option key={sheet} value={sheet}>{sheet}</option>
                  ))}
                </Select>
              )}
              {previewData?.text && (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    void navigator.clipboard?.writeText(previewData.text || '').then(() => notifyToast('已复制文件内容'));
                  }}
                >
                  <ShellIcon name="copy" />
                  复制
                </Button>
              )}
              {(previewData?.downloadUrl || file.downloadUrl || file.previewUrl) && (
                <a
                  className="rwb-button"
                  data-variant="primary"
                  data-size="sm"
                  href={sanitizeHref(previewData?.downloadUrl || file.downloadUrl || file.previewUrl)}
                  download={file.name}
                >
                  <ShellIcon name="download" />
                  下载原文件
                </a>
              )}
            </div>
          </div>

          {previewLoading && <p className="fg-empty" role="status">正在加载文件预览…</p>}
          {previewError && <p role="alert" className="fg-error">{previewError}</p>}

          {!previewLoading && previewData && (
            <div className="fg-file-preview-stage" data-preview-kind={previewData.kind}>
              {previewData.kind === 'chart' && (previewData.chartSpec || parseInteractiveChartSpec(previewData.text)) && (
                <FinGPTInteractiveChart spec={(previewData.chartSpec || parseInteractiveChartSpec(previewData.text))!} />
              )}

              {previewData.kind === 'image' && (
                <img src={sanitizeHref(previewData.previewUrl)} alt={previewData.name} />
              )}

              {previewData.kind === 'table' && (
                <FinGPTSpreadsheetViewer
                  preview={previewData}
                  loadingSheet={previewLoading}
                  showDownload={false}
                  onSelectSheet={(sheet) => void loadPreview(file, sheet)}
                />
              )}

              {previewData.kind === 'text' && (
                <div className="fg-preview-text-stage">
                  {previewData.truncated && (
                    <div className="fg-preview-truncated" role="status">文件较大，已截断展示，可下载原文件查看完整内容。</div>
                  )}
                  {/\.md$/i.test(previewData.name) ? (
                    <div className="fg-body">
                      <SafeMarkdown
                        content={previewData.text || ''}
                        resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                        resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                      />
                    </div>
                  ) : (
                    <pre className="fg-preview-code">{previewData.text || ''}</pre>
                  )}
                </div>
              )}

              {previewData.kind === 'pdf' && (
                <iframe
                  className="fg-preview-pdf"
                  title={previewData.name}
                  src={sanitizeHref(previewData.previewUrl)}
                />
              )}

              {previewData.kind === 'binary' && (
                <div className="fg-preview-binary">
                  <ShellIcon name="document" />
                  <p>当前文件类型暂不支持在线预览，请下载到本地打开。</p>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </GlassModal>
  );
}

export function FinGPTResearchPanel({
  sessionId,
  sessionKey,
  sharedDesk,
  activeTab,
  onTabChange,
  onClose,
  running,
  sources,
  sourceDetails,
  focusedSource,
  historyId,
  queryRows,
  plan,
  steps,
  turns,
  turnMeta,
  inputFiles,
  artifactFiles,
  workspaceFiles,
  legacyFiles,
  userNotes,
  aiNotes,
  todoProgress,
  todoTree,
  aiNoteGroups,
  legacyNotes,
  qualitySummary,
  legacyQuality,
  legacyIssues,
  m2,
  m3,
  requestedFile,
  onOpenMaterialModal,
  onExcerptToNotes,
  onLog,
}: FinGPTResearchPanelProps) {
  const [sourceFilter, setSourceFilter] = useState<'all' | 'datahub' | 'web' | 'document'>('all');
  const [sourceViewMode, setSourceViewMode] = useState<'auto' | 'grouped' | 'list'>('auto');
  const [collapsedSourceGroups, setCollapsedSourceGroups] = useState<Record<string, boolean>>({});
  const [collapsedNoteGroups, setCollapsedNoteGroups] = useState<Record<string, boolean>>({});
  const [sourceLimit, setSourceLimit] = useState(BATCH_SIZE);
  const [stepLimit, setStepLimit] = useState(BATCH_SIZE);
  const [selectedActivityTurn, setSelectedActivityTurn] = useState<string>('all');
  const [collapsedRounds, setCollapsedRounds] = useState<Record<string, boolean>>({});
  const [busyPath, setBusyPath] = useState('');
  const [fileError, setFileError] = useState('');

  // Right-Panel Multi-File Tab Bar + Drill-In Reader state
  const [openFileTabs, setOpenFileTabs] = useState<WorkspaceFileItem[]>([]);
  const [activeFileTabPath, setActiveFileTabPath] = useState<string | null>(null);
  const [tabPreviews, setTabPreviews] = useState<Record<string, { data: FilePreviewResponse | null; loading: boolean; error: string }>>({});
  const tabReqIdsRef = useRef<Record<string, number>>({});

  // T3 Code Collapsible File Tree state
  const [fileTreeQuery, setFileTreeQuery] = useState('');
  const [collapsedDirs, setCollapsedDirs] = useState<Record<string, boolean>>({});
  const [refreshedWorkspaceFiles, setRefreshedWorkspaceFiles] = useState<WorkspaceFileItem[] | null>(null);
  const [refreshingFiles, setRefreshingFiles] = useState(false);

  const drillFile = useMemo(
    () => (activeFileTabPath ? openFileTabs.find((f) => f.path === activeFileTabPath) || null : null),
    [activeFileTabPath, openFileTabs],
  );
  const activeTabState = activeFileTabPath ? tabPreviews[activeFileTabPath] : undefined;
  const drillData = activeTabState?.data ?? null;
  const drillLoading = Boolean(activeTabState?.loading);
  const drillError = activeTabState?.error ?? '';

  // Dual Work Notes editor state (debounced autosave)
  const [noteDraft, setNoteDraft] = useState(userNotes.content);
  const [injectToContext, setInjectToContext] = useState(userNotes.injectToContext);
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const [savingNotesKb, setSavingNotesKb] = useState(false);
  const [noteError, setNoteError] = useState('');
  const [noteErrorRoute, setNoteErrorRoute] = useState('');
  const saveTimerRef = useRef<number | null>(null);
  const lastSavedRef = useRef(userNotes.content);

  // Fullscreen File Preview Modal state
  const [previewTarget, setPreviewTarget] = useState<WorkspaceFileItem | null>(null);
  const [previewData, setPreviewData] = useState<FilePreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState('');

  useEffect(() => {
    setSelectedActivityTurn('all');
    setCollapsedRounds({});
    setOpenFileTabs([]);
    setActiveFileTabPath(null);
    setTabPreviews({});
    tabReqIdsRef.current = {};
    setFileTreeQuery('');
    setCollapsedDirs({});
    setRefreshedWorkspaceFiles(null);
    setSourceLimit(BATCH_SIZE);
    setStepLimit(BATCH_SIZE);
    setSourceViewMode('auto');
  }, [sessionId]);

  useEffect(() => {
    setRefreshedWorkspaceFiles(null);
  }, [workspaceFiles, artifactFiles, inputFiles]);

  useEffect(() => {
    if (focusedSource > 0) {
      setSourceFilter('all');
      setActiveFileTabPath(null);
      if (focusedSource > sourceLimit) setSourceLimit(focusedSource + 10);
    }
  }, [focusedSource]);

  const hasQueryGroups = useMemo(() => sources.some((s) => Boolean(s.queryGroup?.trim())), [sources]);
  const effectiveSourceView: 'grouped' | 'list' =
    sourceViewMode === 'auto' ? (hasQueryGroups ? 'grouped' : 'list') : sourceViewMode;

  async function resolvePreviewForFile(file: WorkspaceFileItem, sheet = ''): Promise<FilePreviewResponse> {
    if (m2 && sessionId) {
      return m2.previewFile(file.path, { sheet, maxRows: 200 });
    }
    const url = sanitizeHref(file.previewUrl) || '';
    const dl = sanitizeHref(file.downloadUrl || file.previewUrl) || '';
    if (/\.chart\.json$/i.test(file.name) && url) {
      const res = await fetch(url, { credentials: 'same-origin' });
      if (!res.ok) throw new Error(`读取图表失败（HTTP ${res.status}）`);
      const text = await res.text();
      return {
        path: file.path, name: file.name, kind: 'chart', mimeType: 'application/json',
        sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl, text,
        chartSpec: parseInteractiveChartSpec(text),
      };
    }
    if (isImageFile(file.name, file.mimeType)) {
      return {
        path: file.path, name: file.name, kind: 'image', mimeType: file.mimeType || 'image/png',
        sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
      };
    }
    if (/\.pdf$/i.test(file.name)) {
      return {
        path: file.path, name: file.name, kind: 'pdf', mimeType: 'application/pdf',
        sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
      };
    }
    if (isTableFile(file.name) && url) {
      const res = await fetch(url, { credentials: 'same-origin' });
      if (!res.ok) throw new Error(`读取预览失败（HTTP ${res.status}）`);
      return parseInlineCsvPreview(await res.text(), file, 200);
    }
    if (isTextFile(file.name) && url) {
      const res = await fetch(url, { credentials: 'same-origin' });
      if (!res.ok) throw new Error(`读取预览失败（HTTP ${res.status}）`);
      return {
        path: file.path, name: file.name, kind: 'text', mimeType: file.mimeType || 'text/plain',
        sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl, text: await res.text(),
      };
    }
    return {
      path: file.path, name: file.name, kind: 'binary', mimeType: file.mimeType || 'application/octet-stream',
      sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
    };
  }

  async function openDrillInReader(file: WorkspaceFileItem, sheet = '', opts: { forceReload?: boolean } = {}) {
    setOpenFileTabs((prev) => {
      const idx = prev.findIndex((t) => t.path === file.path);
      if (idx >= 0) {
        const next = [...prev];
        next[idx] = { ...prev[idx], ...file };
        return next;
      }
      return [...prev, file];
    });
    setActiveFileTabPath(file.path);

    const existing = tabPreviews[file.path];
    if (!sheet && !opts.forceReload && existing?.data && !existing.error) {
      return;
    }

    const reqId = (tabReqIdsRef.current[file.path] || 0) + 1;
    tabReqIdsRef.current[file.path] = reqId;
    setTabPreviews((prev) => ({
      ...prev,
      [file.path]: { data: prev[file.path]?.data ?? null, loading: true, error: '' },
    }));
    try {
      const data = await resolvePreviewForFile(file, sheet);
      if (tabReqIdsRef.current[file.path] !== reqId) return;
      setTabPreviews((prev) => ({
        ...prev,
        [file.path]: { data, loading: false, error: '' },
      }));
    } catch (err) {
      if (tabReqIdsRef.current[file.path] !== reqId) return;
      setTabPreviews((prev) => ({
        ...prev,
        [file.path]: { data: null, loading: false, error: errorText(err) },
      }));
    }
  }

  function closeFileTab(path: string) {
    setOpenFileTabs((prev) => {
      const idx = prev.findIndex((t) => t.path === path);
      if (idx < 0) return prev;
      const next = prev.filter((t) => t.path !== path);
      if (activeFileTabPath === path) {
        const fallback = next[Math.min(idx, next.length - 1)] || null;
        setActiveFileTabPath(fallback ? fallback.path : null);
      }
      return next;
    });
    setTabPreviews((prev) => {
      if (!(path in prev)) return prev;
      const copy = { ...prev };
      delete copy[path];
      return copy;
    });
  }

  const lastRequestedNonceRef = useRef<number | null>(null);
  useEffect(() => {
    if (!requestedFile || requestedFile.nonce === lastRequestedNonceRef.current) return;
    lastRequestedNonceRef.current = requestedFile.nonce;
    void openDrillInReader(requestedFile.file, '', { forceReload: false });
  }, [requestedFile]);

  async function handleRefreshFileTree() {
    if (!m2?.listFiles || !sessionId || refreshingFiles) return;
    setRefreshingFiles(true);
    setFileError('');
    try {
      const items = await m2.listFiles();
      if (Array.isArray(items)) setRefreshedWorkspaceFiles(items);
    } catch (err) {
      setFileError(errorText(err));
    } finally {
      setRefreshingFiles(false);
    }
  }

  useEffect(() => {
    setNoteDraft(userNotes.content);
    setInjectToContext(userNotes.injectToContext);
    lastSavedRef.current = userNotes.content;
    setSaveState('idle');
    setNoteError('');
    setNoteErrorRoute('');
  }, [sessionId, userNotes.content, userNotes.injectToContext]);

  useEffect(() => {
    return () => {
      if (saveTimerRef.current) window.clearTimeout(saveTimerRef.current);
    };
  }, []);

  const effectiveTodoTree = useMemo<TodoTreeTopic[]>(
    () => (todoTree && todoTree.length ? todoTree : todoProgress?.tree || []),
    [todoTree, todoProgress?.tree],
  );
  const effectiveTodoTotals = useMemo(() => {
    if (effectiveTodoTree.length) {
      const total = effectiveTodoTree.reduce((acc, topic) => acc + (topic.totalCount || topic.children.length || 1), 0);
      const completed = effectiveTodoTree.reduce((acc, topic) => acc + (topic.completedCount || 0), 0);
      return { total, completed };
    }
    return {
      total: todoProgress?.total || 0,
      completed: todoProgress?.completed || 0,
    };
  }, [effectiveTodoTree, todoProgress]);

  const sourceWorkspaceFiles = refreshedWorkspaceFiles ?? workspaceFiles;
  const effectiveInputs = useMemo(
    () =>
      refreshedWorkspaceFiles
        ? refreshedWorkspaceFiles.filter((f) => f.category === 'uploads' || f.category === 'references')
        : inputFiles.length
          ? inputFiles
          : sourceWorkspaceFiles.filter((f) => f.category === 'uploads' || f.category === 'references'),
    [refreshedWorkspaceFiles, inputFiles, sourceWorkspaceFiles],
  );
  const effectiveArtifacts = useMemo(
    () =>
      refreshedWorkspaceFiles
        ? refreshedWorkspaceFiles.filter((f) => f.category !== 'uploads' && f.category !== 'references')
        : artifactFiles.length
          ? artifactFiles
          : sourceWorkspaceFiles.filter((f) => f.category === 'artifacts'),
    [refreshedWorkspaceFiles, artifactFiles, sourceWorkspaceFiles],
  );
  const allFileCount = effectiveInputs.length + effectiveArtifacts.length + legacyFiles.length;

  const trimmedFileQuery = fileTreeQuery.trim().toLowerCase();
  const filteredInputs = useMemo(
    () =>
      trimmedFileQuery
        ? effectiveInputs.filter((f) =>
            `${f.path} ${f.name} ${f.title || ''}`.toLowerCase().includes(trimmedFileQuery),
          )
        : effectiveInputs,
    [effectiveInputs, trimmedFileQuery],
  );
  const filteredArtifacts = useMemo(
    () =>
      trimmedFileQuery
        ? effectiveArtifacts.filter((f) =>
            `${f.path} ${f.name} ${f.title || ''}`.toLowerCase().includes(trimmedFileQuery),
          )
        : effectiveArtifacts,
    [effectiveArtifacts, trimmedFileQuery],
  );
  const artifactTree = useMemo(() => buildWorkspaceFileTree(filteredArtifacts), [filteredArtifacts]);
  const allDirsCollapsed =
    artifactTree.dirPaths.length > 0 && artifactTree.dirPaths.every((p) => Boolean(collapsedDirs[p]));

  function toggleAllTreeDirs() {
    if (!artifactTree.dirPaths.length) return;
    const nextState = !allDirsCollapsed;
    const nextMap: Record<string, boolean> = {};
    for (const p of artifactTree.dirPaths) nextMap[p] = nextState;
    setCollapsedDirs(nextMap);
  }

  function renderTreeNodes(nodes: FileTreeNode[], depth = 0): React.ReactNode {
    return nodes.map((node) => {
      if (node.type === 'dir') {
        const isCollapsed = !trimmedFileQuery && Boolean(collapsedDirs[node.path]);
        return (
          <li
            key={`dir:${node.path}`}
            className="fg-tree-dir"
            data-tree-dir-node={node.path}
            style={{ '--fg-tree-depth': depth } as React.CSSProperties}
          >
            <button
              type="button"
              className="fg-tree-dir-row"
              data-tree-dir={node.path}
              aria-expanded={!isCollapsed}
              onClick={() =>
                setCollapsedDirs((prev) => ({
                  ...prev,
                  [node.path]: !prev[node.path],
                }))
              }
            >
              <ShellIcon name={isCollapsed ? 'chevronRight' : 'chevronDown'} className="ui-icon fg-tree-chevron" />
              <ShellIcon name="folder" className="ui-icon fg-tree-folder-icon" />
              <span className="fg-tree-dir-name">{node.name}</span>
              <span className="fg-tree-dir-count is-num">{node.fileCount}</span>
            </button>
            {!isCollapsed && node.children.length > 0 && (
              <ul className="fg-tree-children" role="group">
                {renderTreeNodes(node.children, depth + 1)}
              </ul>
            )}
          </li>
        );
      }
      return (
        <WorkspaceFileRowItem
          key={node.file.path}
          file={node.file}
          isInput={false}
          busyPath={busyPath}
          sessionId={sessionId}
          m2={m2}
          activeInTabs={activeFileTabPath === node.file.path}
          treeDepth={depth}
          onOpenTab={(file) => void openDrillInReader(file)}
          onFullscreenPreview={(file) => void openFullscreenPreview(file)}
        />
      );
    });
  }

  const mergedAiNotes = useMemo<AiNoteItem[]>(() => {
    if (aiNotes.length) return aiNotes;
    return legacyNotes.map((n, idx) => ({
      id: `legacy-note-${idx + 1}`,
      title: n.title,
      content: n.body,
    }));
  }, [aiNotes, legacyNotes]);

  const filteredSources = useMemo(() => {
    if (sourceFilter === 'all') return sources;
    return sources.filter((s) => s.sourceKind === sourceFilter);
  }, [sources, sourceFilter]);

  const sourceKindCounts = useMemo(() => {
    const datahub = qualitySummary?.datahubCount ?? sources.filter((s) => s.sourceKind === 'datahub').length;
    const web = qualitySummary?.webCount ?? sources.filter((s) => s.sourceKind === 'web').length;
    const doc = qualitySummary?.documentCount ?? sources.filter((s) => s.sourceKind === 'document').length;
    return { all: sources.length, datahub, web, document: doc };
  }, [sources, qualitySummary]);

  const gaps = useMemo(() => {
    const list = [...(qualitySummary?.gaps || []), ...(legacyIssues || [])];
    return Array.from(new Set(list.filter(Boolean)));
  }, [qualitySummary, legacyIssues]);

  const activityTurns = useMemo<ResearchTurnActivity[]>(() => {
    if (turns && turns.length > 0) return turns;
    if (plan.length || steps.length || turnMeta) {
      return [{ id: 'current', turnId: turnMeta?.turnId, roundNumber: 1, plan, steps, turnMeta }];
    }
    return [];
  }, [turns, plan, steps, turnMeta]);

  const isMultiTurnActivity = activityTurns.length > 1;
  const newestFirstTurns = useMemo(() => [...activityTurns].reverse(), [activityTurns]);
  const activityCount = useMemo(
    () => (turns && turns.length > 0 ? turns.reduce((acc, t) => acc + t.plan.length + t.steps.length, 0) : plan.length + steps.length),
    [turns, plan.length, steps.length],
  );
  const notesCount = mergedAiNotes.length + (noteDraft.trim() ? 1 : 0);

  async function persistNotes(nextContent: string, nextInject?: boolean) {
    if (!m2 || !sessionId) return;
    setSaveState('saving');
    setNoteError('');
    try {
      await m2.saveNotes({
        content: nextContent,
        ...(nextInject !== undefined ? { injectToContext: nextInject } : {}),
      });
      lastSavedRef.current = nextContent;
      setSaveState('saved');
    } catch (err) {
      setSaveState('error');
      setNoteError(errorText(err));
    }
  }

  function handleNoteChange(nextValue: string) {
    setNoteDraft(nextValue);
    setSaveState('idle');
    if (saveTimerRef.current) window.clearTimeout(saveTimerRef.current);
    if (!m2 || !sessionId) return;
    saveTimerRef.current = window.setTimeout(() => {
      void persistNotes(nextValue);
    }, 600);
  }

  function handleNoteBlur() {
    if (saveTimerRef.current) {
      window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    if (noteDraft !== lastSavedRef.current) {
      void persistNotes(noteDraft);
    }
  }

  async function handleToggleInject(next: boolean) {
    const prev = injectToContext;
    setInjectToContext(next);
    if (!m2 || !sessionId) return;
    try {
      await m2.saveNotes({ injectToContext: next });
      notifyToast(next ? '已将研究笔记加入本轮参考上下文' : '已暂停将研究笔记注入上下文');
    } catch (err) {
      setInjectToContext(prev);
      setNoteError(errorText(err));
    }
  }

  async function handleToggleInput(file: WorkspaceFileItem, included: boolean) {
    if (!m2) return;
    setBusyPath(file.path);
    setFileError('');
    try {
      await m2.toggleInputInclusion(file.path, included);
    } catch (err) {
      setFileError(errorText(err));
    } finally {
      setBusyPath('');
    }
  }

  async function handleDeleteInput(file: WorkspaceFileItem) {
    if (!m2) return;
    setBusyPath(file.path);
    setFileError('');
    try {
      await m2.deleteInputFile(file.path);
      notifyToast(`已移除 ${file.name}`);
    } catch (err) {
      setFileError(errorText(err));
    } finally {
      setBusyPath('');
    }
  }

  async function openFullscreenPreview(file: WorkspaceFileItem, sheet = '') {
    setPreviewTarget(file);
    setPreviewLoading(true);
    setPreviewError('');
    try {
      if (m2 && sessionId) {
        const data = await m2.previewFile(file.path, { sheet, maxRows: 200 });
        setPreviewData(data);
        return;
      }
      // Graceful fallback without backend preview API
      const url = sanitizeHref(file.previewUrl) || '';
      const dl = sanitizeHref(file.downloadUrl || file.previewUrl) || '';
      if (isImageFile(file.name, file.mimeType)) {
        setPreviewData({
          path: file.path, name: file.name, kind: 'image', mimeType: file.mimeType || 'image/png',
          sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
        });
      } else if (/\.pdf$/i.test(file.name)) {
        setPreviewData({
          path: file.path, name: file.name, kind: 'pdf', mimeType: 'application/pdf',
          sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
        });
      } else if (isTextFile(file.name) && url) {
        const res = await fetch(url, { credentials: 'same-origin' });
        if (!res.ok) throw new Error(`读取预览失败（HTTP ${res.status}）`);
        setPreviewData({
          path: file.path, name: file.name, kind: 'text', mimeType: file.mimeType || 'text/plain',
          sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl, text: await res.text(),
        });
      } else {
        setPreviewData({
          path: file.path, name: file.name, kind: 'binary', mimeType: file.mimeType || 'application/octet-stream',
          sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
        });
      }
    } catch (err) {
      setPreviewError(errorText(err));
      setPreviewData(null);
    } finally {
      setPreviewLoading(false);
    }
  }

  function closePreview() {
    setPreviewTarget(null);
    setPreviewData(null);
    setPreviewError('');
  }

  function exportLocalMarkdownNote() {
    const content = noteDraft || '# 研究笔记\n';
    downloadBlob(new Blob([content], { type: 'text/markdown;charset=utf-8' }), `FinGPT-研究笔记-${sessionId || 'local'}.md`);
  }

  async function handleSaveNotesToKnowledge() {
    if (!m3 || !sessionId || savingNotesKb) return;
    setSavingNotesKb(true);
    setNoteError('');
    setNoteErrorRoute('');
    try {
      await m3.saveToKnowledge({
        scope: 'notes',
        title: '研究笔记',
        markdown: noteDraft,
      });
      notifyToast('已保存研究笔记到知识库');
    } catch (err) {
      setNoteError(errorText(err));
      if (err && typeof err === 'object' && 'payload' in err) {
        const p = (err as { payload?: { settings_route?: unknown } }).payload;
        if (typeof p?.settings_route === 'string') setNoteErrorRoute(p.settings_route);
      }
    } finally {
      setSavingNotesKb(false);
    }
  }

  const tabs: ReadonlyArray<{ id: ResearchPanelTabId; label: string; count: number; icon: string }> = [
    { id: 'sources', label: '来源', count: sources.length, icon: 'globe' },
    { id: 'activity', label: '活动', count: activityCount, icon: 'activity' },
    { id: 'files', label: '文件', count: allFileCount, icon: 'folder' },
    { id: 'notes', label: '笔记', count: notesCount, icon: 'pencil' },
  ];

  const mdExportHref = m2 && sessionId ? sanitizeHref(m2.notesExportUrl('md')) : undefined;
  const docxExportHref = m2 && sessionId ? sanitizeHref(m2.notesExportUrl('docx')) : undefined;
  const panelScrollRef = useRef<HTMLDivElement>(null);
  const [panelAway, setPanelAway] = useState(false);
  const panelProgrammaticScrollRef = useRef(false);
  const panelLastScrollTopRef = useRef(0);
  const panelTouchStartYRef = useRef(0);
  const panelScrollTimerRef = useRef<number | null>(null);

  const releasePanelAutoFollow = () => {
    panelProgrammaticScrollRef.current = false;
    if (panelScrollTimerRef.current !== null) {
      globalThis.clearTimeout(panelScrollTimerRef.current);
      panelScrollTimerRef.current = null;
    }
  };

  const handlePanelScroll = (el: HTMLDivElement) => {
    syncScrollEdgeFade(el);
    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
    const nearBottom = maxScroll - el.scrollTop < 80;
    if (nearBottom) {
      releasePanelAutoFollow();
      setPanelAway(false);
    } else if (!panelProgrammaticScrollRef.current) {
      setPanelAway(true);
    } else if (el.scrollTop < panelLastScrollTopRef.current - 2) {
      releasePanelAutoFollow();
      setPanelAway(true);
    }
    panelLastScrollTopRef.current = el.scrollTop;
  };

  const handlePanelScrollToBottom = () => {
    const el = panelScrollRef.current;
    if (!el) return;
    panelProgrammaticScrollRef.current = true;
    panelLastScrollTopRef.current = el.scrollTop;
    setPanelAway(false);
    smoothScrollToBottom(el);
    if (panelScrollTimerRef.current !== null) {
      globalThis.clearTimeout(panelScrollTimerRef.current);
      panelScrollTimerRef.current = null;
    }
    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
    if (maxScroll - el.scrollTop < 80) {
      panelProgrammaticScrollRef.current = false;
      syncScrollEdgeFade(el);
      return;
    }
    panelScrollTimerRef.current = globalThis.setTimeout(() => {
      panelProgrammaticScrollRef.current = false;
      panelScrollTimerRef.current = null;
      if (panelScrollRef.current) handlePanelScroll(panelScrollRef.current);
    }, 1200) as unknown as number;
  };

  useLayoutEffect(() => {
    const el = panelScrollRef.current;
    if (!el) return;
    syncScrollEdgeFade(el);
    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
    if (maxScroll - el.scrollTop < 80) setPanelAway(false);
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => {
      syncScrollEdgeFade(el);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [activeTab, Boolean(drillFile), drillLoading, sources.length, steps.length, workspaceFiles.length, aiNotes.length]);

  useEffect(() => () => releasePanelAutoFollow(), []);

  return (
    <div className="fg-desk-content fg-m2-panel" key={sessionKey} data-m2-panel="true">
      {!sharedDesk && (
        <div className="fg-row fg-desk-title">
          <strong>研究空间</strong>
          {onClose && (
            <Button size="sm" variant="ghost" aria-label="关闭研究空间" data-tooltip="关闭研究空间" onClick={onClose}>
              <ShellIcon name="close" />
            </Button>
          )}
        </div>
      )}

      <div className="fg-m2-tabs" role="tablist" aria-label="研究空间标签页">
        {tabs.map((tab) => {
          const selected = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={selected}
              data-panel-tab={tab.id}
              className="fg-m2-tab"
              onClick={() => {
                setActiveFileTabPath(null);
                onTabChange(tab.id);
              }}
            >
              <span>{tab.label}</span>
              {tab.count > 0 && <span className="fg-m2-tab-count is-num">{tab.count}</span>}
            </button>
          );
        })}
      </div>

      {openFileTabs.length > 0 && (activeFileTabPath !== null || activeTab === 'files') && (
        <div className="fg-file-tabs-bar" data-file-tabs-bar="true" role="tablist" aria-label="已打开文件标签页">
          <button
            type="button"
            role="tab"
            className="fg-file-tab-tree-btn"
            data-file-tab="__tree__"
            aria-selected={activeFileTabPath === null}
            data-active={activeFileTabPath === null ? 'true' : undefined}
            onClick={() => {
              setActiveFileTabPath(null);
              onTabChange('files');
            }}
          >
            <ShellIcon name="folder" />
            <span>文件</span>
          </button>
          {openFileTabs.map((tab) => {
            const isTabActive = activeFileTabPath === tab.path;
            return (
              <div
                key={tab.path}
                className="fg-file-tab"
                data-file-tab={tab.path}
                data-active={isTabActive ? 'true' : undefined}
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={isTabActive}
                  className="fg-file-tab-btn"
                  data-tooltip={tab.path}
                  onClick={() => void openDrillInReader(tab)}
                >
                  <FileTypeIcon name={tab.name} mimeType={tab.mimeType} sourceType={tab.sourceType} size={13} />
                  <span className="fg-file-tab-name">{tab.title || tab.name}</span>
                </button>
                <button
                  type="button"
                  className="fg-file-tab-close"
                  data-file-tab-close={tab.path}
                  aria-label={`关闭 ${tab.name}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    closeFileTab(tab.path);
                  }}
                >
                  <ShellIcon name="close" />
                </button>
              </div>
            );
          })}
        </div>
      )}

      {drillFile ? (
        <div className="fg-drill-reader" data-drill-reader="true" data-drill-path={drillFile.path}>
          <div className="fg-drill-bar">
            <button
              type="button"
              className="fg-drill-back"
              data-drill-back="true"
              onClick={() => setActiveFileTabPath(null)}
            >
              <ShellIcon name="chevronLeft" />
              <FileTypeIcon name={drillFile.name} mimeType={drillFile.mimeType} sourceType={drillFile.sourceType} size={14} />
              <span className="fg-drill-breadcrumbs" data-drill-breadcrumbs="true">
                {drillFile.path.split('/').map((seg, idx, arr) => (
                  <React.Fragment key={`${seg}-${idx}`}>
                    {idx > 0 && <span className="fg-drill-crumb-sep" aria-hidden="true">/</span>}
                    <span className={idx === arr.length - 1 ? 'fg-drill-filename fg-drill-crumb-leaf' : 'fg-drill-crumb-dir'}>
                      {idx === arr.length - 1 ? (drillFile.title || seg) : seg}
                    </span>
                  </React.Fragment>
                ))}
              </span>
            </button>
            <div className="fg-drill-actions">
              {(drillData?.downloadUrl || drillFile.downloadUrl || drillFile.previewUrl) && (
                <a
                  className="rwb-button fg-icon-action"
                  data-variant="ghost"
                  data-size="sm"
                  href={sanitizeHref(drillData?.downloadUrl || drillFile.downloadUrl || drillFile.previewUrl)}
                  download={drillFile.name}
                  aria-label={`下载 ${drillFile.name}`}
                  data-tooltip="下载"
                >
                  <ShellIcon name="download" />
                </a>
              )}
              <Button
                size="sm"
                variant="ghost"
                className="fg-icon-action"
                aria-label={`全屏预览 ${drillFile.name}`}
                data-tooltip="全屏查看"
                onClick={() => void openFullscreenPreview(drillFile)}
              >
                <ShellIcon name="maximize" />
              </Button>
            </div>
          </div>
          <div
            className="fg-desk-scroll fg-drill-body"
            ref={panelScrollRef}
            onWheel={(e) => {
              if (e.deltaY < 0) releasePanelAutoFollow();
            }}
            onTouchStart={(e) => {
              panelTouchStartYRef.current = e.touches?.[0]?.clientY ?? 0;
            }}
            onTouchMove={(e) => {
              const curY = e.touches?.[0]?.clientY;
              if (curY === undefined || curY > panelTouchStartYRef.current) releasePanelAutoFollow();
            }}
            onScroll={(e) => handlePanelScroll(e.currentTarget)}
          >
            {drillLoading && !drillData && <p className="fg-empty" role="status">正在读取 {drillFile.name}…</p>}
            {drillError && <p role="alert" className="fg-error">{drillError}</p>}
            {drillData && (
              <>
                {drillData.kind === 'chart' && (drillData.chartSpec || parseInteractiveChartSpec(drillData.text)) && (
                  <FinGPTInteractiveChart
                    spec={(drillData.chartSpec || parseInteractiveChartSpec(drillData.text))!}
                    lineageFile={drillFile}
                    onZoom={() => void openFullscreenPreview(drillFile)}
                  />
                )}
                {drillData.kind === 'image' && (
                  <div className="fg-drill-image">
                    <img src={sanitizeHref(drillData.previewUrl)} alt={drillData.name} />
                  </div>
                )}
                {drillData.kind === 'table' && (
                  <FinGPTSpreadsheetViewer
                    preview={drillData}
                    loadingSheet={drillLoading}
                    compact
                    showDownload={false}
                    onSelectSheet={(sheet) => void openDrillInReader(drillFile, sheet, { forceReload: true })}
                  />
                )}
                {drillData.kind === 'text' && (
                  /todo\.md$/i.test(drillData.name) && effectiveTodoTree.length > 0 ? (
                    <div className="fg-drill-todo-tree" data-drill-todo-tree="true">
                      <ul className="fg-todo-tree-list">
                        {effectiveTodoTree.map((topic) => (
                          <li
                            key={topic.id}
                            className="fg-todo-tree-topic"
                            data-todo-level="1"
                            data-todo-topic={topic.id}
                            data-done={topic.done ? 'true' : 'false'}
                          >
                            <div className="fg-todo-tree-topic-row">
                              <ShellIcon name={topic.done ? 'checkCircle' : 'completedCircle'} />
                              <span className="fg-todo-tree-num is-num">{topic.number}.</span>
                              <strong className="fg-todo-tree-title">{topic.title}</strong>
                              <span className="fg-todo-tree-ratio is-num">
                                {topic.completedCount}/{topic.totalCount}
                              </span>
                            </div>
                            {topic.children.length > 0 && (
                              <ul className="fg-todo-tree-children">
                                {topic.children.map((child) => (
                                  <li
                                    key={child.id}
                                    className="fg-todo-check-item fg-todo-tree-child"
                                    data-todo-level="2"
                                    data-todo-subitem={child.id}
                                    data-checked={child.done ? 'true' : 'false'}
                                    data-done={child.done ? 'true' : 'false'}
                                  >
                                    <ShellIcon name={child.done ? 'checkCircle' : 'completedCircle'} />
                                    <span className="fg-todo-tree-num is-num">{child.number}</span>
                                    <span className="fg-todo-tree-child-title">{child.title}</span>
                                    {child.notePath && (
                                      <button
                                        type="button"
                                        className="fg-todo-note-link"
                                        data-open-subnote={child.notePath}
                                        onClick={() =>
                                          void openDrillInReader({
                                            path: child.notePath!,
                                            name: child.notePath!.split('/').pop() || 'note.md',
                                            title: child.title,
                                            category: 'artifacts',
                                            previewUrl: resolveFinGPTWorkspaceHref(child.notePath!, sessionId) || '',
                                          })
                                        }
                                      >
                                        <FileTypeIcon name={child.notePath} size={13} />
                                        <span>笔记</span>
                                      </button>
                                    )}
                                  </li>
                                ))}
                              </ul>
                            )}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : /\.md$/i.test(drillData.name) ? (
                    <div className="fg-body fg-drill-md">
                      <SafeMarkdown
                        content={drillData.text || ''}
                        resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                        resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                        renderLink={(link: SafeMarkdownLinkInfo) => {
                          const allKnown = [...effectiveArtifacts, ...effectiveInputs];
                          const rel = extractFinGPTWorkspaceFilePath(link.rawHref, allKnown);
                          if (!rel) return null;
                          const target = allKnown.find((f) => f.path === rel) || {
                            path: rel,
                            name: rel.split('/').pop() || rel,
                            category: rel.startsWith('uploads/') ? 'uploads' : 'artifacts',
                            previewUrl: resolveFinGPTWorkspaceHref(rel, sessionId) || '',
                          };
                          const safeHref = sanitizeHref(link.resolvedHref || target.previewUrl || resolveFinGPTWorkspaceHref(rel, sessionId)) || '#';
                          return (
                            <a
                              className="fg-inline-file-link"
                              href={safeHref}
                              data-workspace-file-link={target.path}
                              onClick={(e) => {
                                e.preventDefault();
                                e.stopPropagation();
                                void openDrillInReader(target);
                              }}
                            >
                              <FileTypeIcon name={target.name} mimeType={target.mimeType} size={14} />
                              <span className="fg-inline-file-link-label">{link.label}</span>
                            </a>
                          );
                        }}
                      />
                    </div>
                  ) : (
                    <pre className="fg-preview-code">{drillData.text || ''}</pre>
                  )
                )}
                {drillData.kind === 'pdf' && (
                  <iframe className="fg-preview-pdf" title={drillData.name} src={sanitizeHref(drillData.previewUrl)} />
                )}
                {drillData.kind === 'binary' && (
                  <div className="fg-preview-binary">
                    <ShellIcon name="document" />
                    <p>当前文件类型暂不支持在线阅读，请下载到本地打开。</p>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      ) : (
      <div
        className="fg-desk-scroll fg-m2-panel-body"
        ref={panelScrollRef}
        onWheel={(e) => {
          if (e.deltaY < 0) releasePanelAutoFollow();
        }}
        onTouchStart={(e) => {
          panelTouchStartYRef.current = e.touches?.[0]?.clientY ?? 0;
        }}
        onTouchMove={(e) => {
          const curY = e.touches?.[0]?.clientY;
          if (curY === undefined || curY > panelTouchStartYRef.current) releasePanelAutoFollow();
        }}
        onScroll={(e) => handlePanelScroll(e.currentTarget)}
      >
        {/* TAB 1: Sources & Evidence */}
        <section
          role="tabpanel"
          aria-label="来源"
          data-panel-view="sources"
          hidden={activeTab !== 'sources'}
        >
          {(sources.length > 0 || gaps.length > 0 || legacyQuality) && (
            <div className="fg-quality-strip" data-has-gaps={gaps.length > 0}>
              <div className="fg-quality-metrics">
                <span>来源 <strong className="is-num">{sourceKindCounts.all}</strong></span>
                {sourceKindCounts.datahub > 0 && <span>DataHub <strong className="is-num">{sourceKindCounts.datahub}</strong></span>}
                {sourceKindCounts.web > 0 && <span>网页 <strong className="is-num">{sourceKindCounts.web}</strong></span>}
                {sourceKindCounts.document > 0 && <span>文档 <strong className="is-num">{sourceKindCounts.document}</strong></span>}
                {legacyQuality && <Badge size="sm" tone={legacyQuality === 'passed' ? 'success' : 'warning'}>{STATUS_LABELS[legacyQuality] || legacyQuality}</Badge>}
              </div>
              {gaps.length > 0 && (
                <div className="fg-quality-gaps" role="status">
                  <ShellIcon name="warning" />
                  <span>{gaps.join('；')}</span>
                </div>
              )}
            </div>
          )}

          {sources.length > 0 && (
            <div className="fg-sources-toolbar">
              <div className="fg-filter-pills" role="group" aria-label="按来源类型筛选">
                {SOURCE_FILTERS.map((flt) => {
                  const count = sourceKindCounts[flt.id];
                  const active = sourceFilter === flt.id;
                  return (
                    <button
                      key={flt.id}
                      type="button"
                      className="fg-filter-pill"
                      data-source-filter={flt.id}
                      aria-pressed={active}
                      onClick={() => setSourceFilter(flt.id)}
                    >
                      {flt.label}
                      {count > 0 && <span className="is-num">{count}</span>}
                    </button>
                  );
                })}
              </div>
              {hasQueryGroups && (
                <div className="fg-source-view-toggle" role="group" aria-label="来源分组视图">
                  <button
                    type="button"
                    className="fg-filter-pill"
                    data-source-view-mode="grouped"
                    aria-pressed={effectiveSourceView === 'grouped'}
                    onClick={() => setSourceViewMode('grouped')}
                  >
                    按主题
                  </button>
                  <button
                    type="button"
                    className="fg-filter-pill"
                    data-source-view-mode="list"
                    aria-pressed={effectiveSourceView === 'list'}
                    onClick={() => setSourceViewMode('list')}
                  >
                    列表
                  </button>
                </div>
              )}
            </div>
          )}

          {filteredSources.length === 0 ? (
            <p className="fg-empty">
              {running ? '正在收集资料与引用来源…' : sources.length ? '当前筛选条件下暂无来源' : '本轮暂无参考来源'}
            </p>
          ) : (() => {
            const visibleSources = filteredSources.slice(0, sourceLimit);
            const remainingSources = filteredSources.length - visibleSources.length;
            const renderSourceNode = (item: ResearchSource) => {
              const n = sourceNumber(item, sources.indexOf(item));
              const matchedFile = item.sourceKind === 'document'
                ? [...effectiveInputs, ...effectiveArtifacts].find(
                    (f) => f.name === item.title || f.path === item.title || f.path === item.url,
                  )
                : undefined;
              return (
                <PanelSourceItem
                  key={`${item.id}-${item.datasetId || ''}-${n}`}
                  item={item}
                  n={n}
                  detail={sourceDetails.get(n)}
                  focused={focusedSource === n}
                  historyId={historyId}
                  queryRows={queryRows}
                  matchedFile={matchedFile}
                  onPreviewFile={matchedFile ? (f) => void openDrillInReader(f) : undefined}
                  onExcerpt={
                    onExcerptToNotes
                      ? () =>
                          onExcerptToNotes({
                            text: [item.title, item.excerpt || sourceDetails.get(n) || '', item.url || ''].filter(Boolean).join('\n'),
                            sourceLabel: `S${n} ${item.title || item.id}`,
                            sourceId: item.id,
                          })
                      : undefined
                  }
                  onLog={onLog}
                />
              );
            };
            if (effectiveSourceView === 'grouped') {
              const groupedMap = new Map<string, ResearchSource[]>();
              for (const item of visibleSources) {
                const grp = item.queryGroup?.trim() || '其他来源';
                if (!groupedMap.has(grp)) groupedMap.set(grp, []);
                groupedMap.get(grp)!.push(item);
              }
              return (
                <div className="fg-source-groups" data-sources-grouped="true">
                  {Array.from(groupedMap, ([groupName, items]) => {
                    const collapsed = Boolean(collapsedSourceGroups[groupName]);
                    return (
                      <section key={groupName} className="fg-source-group" data-source-group={groupName}>
                        <button
                          type="button"
                          className="fg-source-group-head"
                          aria-expanded={!collapsed}
                          onClick={() => setCollapsedSourceGroups((prev) => ({ ...prev, [groupName]: !collapsed }))}
                        >
                          <ShellIcon name={collapsed ? 'chevronRight' : 'chevronDown'} />
                          <span className="fg-source-group-name">{groupName}</span>
                          <span className="fg-source-group-count is-num">{items.length}</span>
                        </button>
                        {!collapsed && <ol className="fg-sources">{items.map(renderSourceNode)}</ol>}
                      </section>
                    );
                  })}
                  {remainingSources > 0 && (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="fg-batch-more"
                      data-expand-batch="sources"
                      onClick={() => setSourceLimit((prev) => prev + BATCH_SIZE)}
                    >
                      展开剩余 {remainingSources} 条来源
                    </Button>
                  )}
                </div>
              );
            }
            return (
              <>
                <ol className="fg-sources">{visibleSources.map(renderSourceNode)}</ol>
                {remainingSources > 0 && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="fg-batch-more"
                    data-expand-batch="sources"
                    onClick={() => setSourceLimit((prev) => prev + BATCH_SIZE)}
                  >
                    展开剩余 {remainingSources} 条来源
                  </Button>
                )}
              </>
            );
          })()}
        </section>

        {/* TAB 2: Activity */}
        <section
          role="tabpanel"
          aria-label="活动"
          data-panel-view="activity"
          hidden={activeTab !== 'activity'}
        >
          {isMultiTurnActivity ? (
            <>
              <div className="fg-activity-round-pills" role="group" aria-label="按轮次筛选活动">
                <button
                  type="button"
                  className="fg-filter-pill"
                  data-activity-turn="all"
                  aria-pressed={selectedActivityTurn === 'all'}
                  onClick={() => setSelectedActivityTurn('all')}
                >
                  全部
                  <span className="is-num">({activityCount})</span>
                </button>
                {newestFirstTurns.map((turn) => {
                  const key = String(turn.turnId || turn.id);
                  const count = turn.plan.length + turn.steps.length;
                  const active = selectedActivityTurn === key;
                  return (
                    <button
                      key={key}
                      type="button"
                      className="fg-filter-pill"
                      data-activity-turn={key}
                      aria-pressed={active}
                      onClick={() => {
                        setSelectedActivityTurn(key);
                        setCollapsedRounds((prev) => ({ ...prev, [key]: false }));
                      }}
                    >
                      第 {turn.roundNumber} 轮 · {shortHarnessLabel(turn.turnMeta)}
                      {count > 0 && <span className="is-num">{count}</span>}
                    </button>
                  );
                })}
              </div>

              <div className="fg-activity-rounds">
                {newestFirstTurns
                  .filter((turn) => selectedActivityTurn === 'all' || String(turn.turnId || turn.id) === selectedActivityTurn)
                  .map((turn) => {
                    const key = String(turn.turnId || turn.id);
                    const count = turn.plan.length + turn.steps.length;
                    const collapsed = selectedActivityTurn === 'all' && Boolean(collapsedRounds[key]);
                    const meta = turn.turnMeta;
                    return (
                      <section
                        key={key}
                        className="fg-activity-round"
                        data-activity-round={turn.roundNumber}
                        data-turn-id={key}
                      >
                        <button
                          type="button"
                          className="fg-activity-round-head"
                          aria-expanded={!collapsed}
                          onClick={() => setCollapsedRounds((prev) => ({ ...prev, [key]: !collapsed }))}
                        >
                          <div className="fg-activity-round-title">
                            <ShellIcon name={collapsed ? 'chevronRight' : 'chevronDown'} />
                            <strong>{meta?.turnKind === 'cross_review' ? '独立复核' : `第 ${turn.roundNumber} 轮`}</strong>
                            <span>{cleanHarnessDisplayName(meta?.harnessName || meta?.harnessId || '') || '外置 Harness'}</span>
                            {meta?.turnKind === 'cross_review' && <Badge size="sm" tone="neutral">{meta.crossReviewMeta?.perspectiveLabel || '交叉复核'}</Badge>}
                            {meta?.turnKind === 'collaboration' && <Badge size="sm" tone="neutral">多底座协同</Badge>}
                            {meta?.handoffApplied && <Badge size="sm" tone="neutral">跨底座接续</Badge>}
                            <span className="fg-activity-round-count is-num">{count} 步</span>
                          </div>
                          {meta && (
                            <div className="fg-activity-round-meta">
                              {meta.model && <span>{meta.model}</span>}
                              {meta.transportUsed && <span>{meta.transportUsed.toUpperCase()}</span>}
                              <span>耗时 <strong className="is-num">{formatDuration(meta.durationMs)}</strong></span>
                              <span>Token <strong className="is-num">{formatTokens(meta.tokenUsage)}</strong></span>
                            </div>
                          )}
                        </button>

                        {!collapsed && (
                          <div className="fg-activity-round-body">
                            {turn.plan.length > 0 && (
                              <div className="fg-panel-block">
                                <div className="fg-panel-block-head">
                                  <h4>执行计划</h4>
                                  <span className="count is-num">
                                    {turn.plan.filter((p) => p.status === 'completed' || p.status === 'done').length}/{turn.plan.length}
                                  </span>
                                </div>
                                <ul className="fg-plan-list">
                                  {turn.plan.map((item, idx) => (
                                    <li key={item.subId || idx} className="fg-plan-item" data-status={item.status}>
                                      <ShellIcon
                                        name={
                                          item.status === 'completed' || item.status === 'done'
                                            ? 'check'
                                            : item.status === 'failed'
                                              ? 'errorCircle'
                                              : item.status === 'in_progress' || item.status === 'running'
                                                ? 'spinner'
                                                : item.status === 'cancelled' || item.status === 'interrupted'
                                                  ? 'stop'
                                                  : 'clock'
                                        }
                                      />
                                      <span>{item.title}</span>
                                    </li>
                                  ))}
                                </ul>
                              </div>
                            )}

                            {turn.steps.length > 0 && (
                              <div className="fg-panel-block">
                                <div className="fg-panel-block-head">
                                  <h4>思考与工具调用</h4>
                                  <span className="count is-num">{turn.steps.length}</span>
                                </div>
                                <div className="fg-panel-steps">
                                  {turn.steps.slice(0, stepLimit).map((step, idx) => (
                                    <PanelStepRow key={step.callId || step.seq || idx} step={step} />
                                  ))}
                                  {turn.steps.length > stepLimit && (
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      className="fg-batch-more"
                                      data-expand-batch="steps"
                                      onClick={() => setStepLimit((prev) => prev + BATCH_SIZE)}
                                    >
                                      展开剩余 {turn.steps.length - stepLimit} 项步骤
                                    </Button>
                                  )}
                                </div>
                              </div>
                            )}

                            {turn.plan.length === 0 && turn.steps.length === 0 && (
                              <p className="fg-empty-inline">该轮暂无记录执行轨迹</p>
                            )}
                          </div>
                        )}
                      </section>
                    );
                  })}
              </div>
            </>
          ) : (
            <>
              {turnMeta && (
                <div className="fg-activity-summary">
                  <span>{turnMeta.harnessName || turnMeta.harnessId || '外置 Harness'}</span>
                  {turnMeta.model && <span>{turnMeta.model}</span>}
                  {turnMeta.transportUsed && <span>{turnMeta.transportUsed.toUpperCase()}</span>}
                  <span>耗时 <strong className="is-num">{formatDuration(turnMeta.durationMs)}</strong></span>
                  <span>Token <strong className="is-num">{formatTokens(turnMeta.tokenUsage)}</strong></span>
                </div>
              )}

              {plan.length > 0 && (
                <div className="fg-panel-block">
                  <div className="fg-panel-block-head">
                    <h4>执行计划</h4>
                    <span className="count is-num">
                      {plan.filter((p) => p.status === 'completed' || p.status === 'done').length}/{plan.length}
                    </span>
                  </div>
                  <ul className="fg-plan-list">
                    {plan.map((item, idx) => (
                      <li key={item.subId || idx} className="fg-plan-item" data-status={item.status}>
                        <ShellIcon
                          name={
                            item.status === 'completed' || item.status === 'done'
                              ? 'check'
                              : item.status === 'failed'
                                ? 'errorCircle'
                                : item.status === 'in_progress' || item.status === 'running'
                                  ? 'spinner'
                                  : item.status === 'cancelled' || item.status === 'interrupted'
                                    ? 'stop'
                                    : 'clock'
                          }
                        />
                        <span>{item.title}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {steps.length > 0 && (
                <div className="fg-panel-block">
                  <div className="fg-panel-block-head">
                    <h4>思考与工具调用</h4>
                    <span className="count is-num">{steps.length}</span>
                  </div>
                  <div className="fg-panel-steps">
                    {steps.slice(0, stepLimit).map((step, idx) => (
                      <PanelStepRow key={step.callId || step.seq || idx} step={step} />
                    ))}
                    {steps.length > stepLimit && (
                      <Button
                        size="sm"
                        variant="ghost"
                        className="fg-batch-more"
                        data-expand-batch="steps"
                        onClick={() => setStepLimit((prev) => prev + BATCH_SIZE)}
                      >
                        展开剩余 {steps.length - stepLimit} 项步骤
                      </Button>
                    )}
                  </div>
                </div>
              )}

              {plan.length === 0 && steps.length === 0 && (
                <p className="fg-empty">{running ? '正在执行研究任务…' : '本轮暂无执行轨迹'}</p>
              )}
            </>
          )}
        </section>

        {/* TAB 3: Files (Inputs + Workspace Artifacts) */}
        <section
          role="tabpanel"
          aria-label="文件"
          data-panel-view="files"
          hidden={activeTab !== 'files'}
        >
          {fileError && <p role="alert" className="fg-error">{fileError}</p>}

          <div className="fg-file-tree-toolbar" data-file-tree-toolbar="true">
            <Button
              size="sm"
              variant="ghost"
              className="fg-icon-action"
              data-file-tree-refresh="true"
              pending={refreshingFiles}
              disabled={!m2?.listFiles || !sessionId}
              aria-label="刷新文件列表"
              data-tooltip="刷新文件列表"
              onClick={() => void handleRefreshFileTree()}
            >
              <ShellIcon name="refresh" />
            </Button>
            <div className="fg-file-tree-search-wrap">
              <input
                type="search"
                className="fg-file-tree-search"
                data-file-tree-search="true"
                placeholder="搜索文件…"
                aria-label="搜索文件"
                value={fileTreeQuery}
                onChange={(e) => setFileTreeQuery(e.target.value)}
              />
              {fileTreeQuery && (
                <button
                  type="button"
                  className="fg-file-tree-clear"
                  aria-label="清空搜索"
                  onClick={() => setFileTreeQuery('')}
                >
                  <ShellIcon name="close" />
                </button>
              )}
            </div>
            <Button
              size="sm"
              variant="ghost"
              className="fg-icon-action"
              data-file-tree-toggle-all="true"
              data-all-collapsed={allDirsCollapsed ? 'true' : 'false'}
              disabled={artifactTree.dirPaths.length === 0}
              aria-label={allDirsCollapsed ? '全部展开' : '全部折叠'}
              data-tooltip={allDirsCollapsed ? '全部展开' : '全部折叠'}
              onClick={toggleAllTreeDirs}
            >
              <ShellIcon name="chevronsUpDown" />
            </Button>
          </div>

          <div className="fg-panel-block" data-files-group="inputs">
            <div className="fg-panel-block-head">
              <h4>输入资料</h4>
              <span className="count is-num">{filteredInputs.length}</span>
              {onOpenMaterialModal && (
                <Button size="sm" variant="ghost" onClick={onOpenMaterialModal}>
                  <ShellIcon name="plus" />
                  添加材料
                </Button>
              )}
            </div>
            {filteredInputs.length === 0 ? (
              <p className="fg-empty-inline">
                {trimmedFileQuery
                  ? '输入资料中无匹配文件'
                  : '暂未添加输入材料，可上传本地文件或引用知识库 / 报告库'}
              </p>
            ) : (
              <ul className="fg-file-list">
                {filteredInputs.map((f) => (
                  <WorkspaceFileRowItem
                    key={f.path}
                    file={f}
                    isInput
                    busyPath={busyPath}
                    sessionId={sessionId}
                    m2={m2}
                    activeInTabs={activeFileTabPath === f.path}
                    onToggleInclude={m2 ? handleToggleInput : undefined}
                    onDeleteInput={m2 ? handleDeleteInput : undefined}
                    onOpenTab={(file) => void openDrillInReader(file)}
                    onFullscreenPreview={(file) => void openFullscreenPreview(file)}
                  />
                ))}
              </ul>
            )}
          </div>

          <section className="fg-workspace-files" aria-label="会话工作区文件" data-files-group="artifacts">
            <div className="fg-panel-block-head">
              <h4>工作区产出</h4>
              <span className="count is-num">{filteredArtifacts.length + legacyFiles.length}</span>
            </div>
            {filteredArtifacts.length === 0 && legacyFiles.length === 0 ? (
              <p className="fg-empty-inline">
                {trimmedFileQuery
                  ? `未找到匹配「${fileTreeQuery.trim()}」的工作区文件`
                  : running
                    ? '等待模型生成文件产出…'
                    : '本轮暂无代码、图表或报告产出'}
              </p>
            ) : (
              <ul className="fg-file-tree" data-file-tree="true" role="tree" aria-label="工作区目录树">
                {renderTreeNodes(artifactTree.nodes, 0)}
                {legacyFiles
                  .filter((lf) => !trimmedFileQuery || lf.name.toLowerCase().includes(trimmedFileQuery))
                  .map((lf) => (
                    <li key={lf.url} className="fg-workspace-file-row">
                      <div className="fg-workspace-file-head">
                        <FileTypeIcon name={lf.name} size={15} />
                        <span className="fg-workspace-file-name">{lf.name}</span>
                        <a
                          className="rwb-button"
                          data-variant="ghost"
                          data-size="sm"
                          href={sanitizeHref(lf.url)}
                          download={lf.name}
                          aria-label={`下载 ${lf.name}`}
                        >
                          <ShellIcon name="download" />
                        </a>
                      </div>
                    </li>
                  ))}
              </ul>
            )}
          </section>
        </section>

        {/* TAB 4: Dual Work Notes */}
        <section
          role="tabpanel"
          aria-label="笔记"
          data-panel-view="notes"
          hidden={activeTab !== 'notes'}
        >
          <div className="fg-panel-block fg-user-notes-block">
            <div className="fg-panel-block-head">
              <h4>我的研究笔记</h4>
              <span className="fg-note-save-state" role="status">
                {saveState === 'saving'
                  ? '保存中…'
                  : saveState === 'saved'
                    ? '已自动保存'
                    : saveState === 'error'
                      ? '保存失败'
                      : ''}
              </span>
            </div>

            <div className="fg-note-toolbar">
              <div className="fg-note-inject-row">
                <ToggleSwitch
                  label="作为本轮参考上下文"
                  checked={injectToContext}
                  disabled={!m2 || !sessionId}
                  onChange={(e) => void handleToggleInject(e.target.checked)}
                />
              </div>
              <div className="fg-note-export-links">
                {m3 && sessionId && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="fg-icon-action"
                    data-save-notes-kb="true"
                    aria-label="保存笔记到知识库"
                    data-tooltip="保存到知识库"
                    disabled={savingNotesKb || !noteDraft.trim()}
                    pending={savingNotesKb}
                    onClick={() => void handleSaveNotesToKnowledge()}
                  >
                    <ShellIcon name="book" />
                  </Button>
                )}
                {mdExportHref ? (
                  <a className="rwb-button" data-variant="ghost" data-size="sm" href={mdExportHref} download>
                    <ShellIcon name="download" />
                    .md
                  </a>
                ) : (
                  <Button size="sm" variant="ghost" onClick={exportLocalMarkdownNote}>
                    <ShellIcon name="download" />
                    .md
                  </Button>
                )}
                {docxExportHref && (
                  <a className="rwb-button" data-variant="ghost" data-size="sm" href={docxExportHref} download>
                    <ShellIcon name="download" />
                    .docx
                  </a>
                )}
              </div>
            </div>

            <textarea
              className="fg-user-notes-editor"
              aria-label="我的研究笔记 Markdown 编辑器"
              placeholder="随时记录研究假设、关键数据或待核实清单（支持 Markdown，自动保存）…"
              rows={8}
              value={noteDraft}
              onChange={(e) => handleNoteChange(e.target.value)}
              onBlur={handleNoteBlur}
            />
            {noteError && (
              <small role="alert" className="fg-error">
                {noteError}
                {noteErrorRoute && (
                  <>
                    {' '}
                    <a href={noteErrorRoute}>前往设置</a>
                  </>
                )}
              </small>
            )}
          </div>

          {(effectiveTodoTree.length > 0 || (todoProgress && todoProgress.total > 0)) && (
            <div className="fg-panel-block fg-todo-progress-block" data-todo-progress="true">
              <div className="fg-panel-block-head">
                <FileTypeIcon name="todo.md" size={14} />
                <h4>研究进度 · todo.md</h4>
                <span className="count is-num">{effectiveTodoTotals.completed}/{effectiveTodoTotals.total}</span>
                <Button
                  size="sm"
                  variant="ghost"
                  data-drill-todo="true"
                  onClick={() =>
                    void openDrillInReader({
                      path: todoProgress?.path || 'artifacts/todo.md',
                      name: (todoProgress?.path || 'artifacts/todo.md').split('/').pop() || 'todo.md',
                      category: 'artifacts',
                      title: 'todo.md',
                      previewUrl: resolveFinGPTWorkspaceHref(todoProgress?.path || 'artifacts/todo.md', sessionId) || '',
                    })
                  }
                >
                  <ShellIcon name="bookOpen" />
                  阅读
                </Button>
              </div>
              <div className="fg-todo-bar-track" aria-hidden="true">
                <div
                  className="fg-todo-bar-fill"
                  style={{ width: `${Math.min(100, Math.round((effectiveTodoTotals.completed / Math.max(1, effectiveTodoTotals.total)) * 100))}%` }}
                />
              </div>
              {effectiveTodoTree.length > 0 ? (
                <ul className="fg-todo-tree-list" data-todo-tree="true">
                  {effectiveTodoTree.map((topic) => (
                    <li
                      key={topic.id}
                      className="fg-todo-tree-topic"
                      data-todo-level="1"
                      data-todo-topic={topic.id}
                      data-done={topic.done ? 'true' : 'false'}
                    >
                      <div className="fg-todo-tree-topic-row">
                        <ShellIcon name={topic.done ? 'checkCircle' : 'completedCircle'} />
                        <span className="fg-todo-tree-num is-num">{topic.number}.</span>
                        <span className="fg-todo-tree-title">{topic.title}</span>
                        <span className="fg-todo-tree-ratio is-num">
                          {topic.completedCount}/{topic.totalCount}
                        </span>
                      </div>
                      {topic.children.length > 0 && (
                        <ul className="fg-todo-tree-children">
                          {topic.children.map((child) => (
                            <li
                              key={child.id}
                              className="fg-todo-check-item fg-todo-tree-child"
                              data-todo-level="2"
                              data-todo-subitem={child.id}
                              data-checked={child.done ? 'true' : 'false'}
                              data-done={child.done ? 'true' : 'false'}
                            >
                              <ShellIcon name={child.done ? 'checkCircle' : 'completedCircle'} />
                              <span className="fg-todo-tree-num is-num">{child.number}</span>
                              <span className="fg-todo-tree-child-title">{child.title}</span>
                              {child.notePath && (
                                <button
                                  type="button"
                                  className="fg-todo-note-link"
                                  data-open-subnote={child.notePath}
                                  onClick={() =>
                                    void openDrillInReader({
                                      path: child.notePath!,
                                      name: child.notePath!.split('/').pop() || 'note.md',
                                      title: child.title,
                                      category: 'artifacts',
                                      previewUrl: resolveFinGPTWorkspaceHref(child.notePath!, sessionId) || '',
                                    })
                                  }
                                >
                                  <FileTypeIcon name={child.notePath} size={13} />
                                </button>
                              )}
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                <ul className="fg-todo-checklist">
                  {(todoProgress?.items || []).map((item) => (
                    <li key={item.id} className="fg-todo-check-item" data-checked={item.checked ? 'true' : 'false'}>
                      <ShellIcon name={item.checked ? 'checkCircle' : 'completedCircle'} />
                      <span>{item.text}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {aiNoteGroups && aiNoteGroups.length > 0 && (
            <div className="fg-panel-block fg-ai-note-groups-block" data-ai-note-groups="true">
              <div className="fg-panel-block-head">
                <h4>专题过程笔记</h4>
                <span className="count is-num">{aiNoteGroups.length}</span>
              </div>
              <div className="fg-note-group-list">
                {aiNoteGroups.map((grp) => {
                  const collapsed = Boolean(collapsedNoteGroups[grp.id]);
                  const hasTopicCounts = typeof grp.totalCount === 'number' && grp.totalCount > 0;
                  return (
                    <section key={grp.id} className="fg-note-group-card" data-note-group={grp.id} data-done={grp.done ? 'true' : undefined}>
                      <button
                        type="button"
                        className="fg-note-group-head"
                        aria-expanded={!collapsed}
                        onClick={() => setCollapsedNoteGroups((prev) => ({ ...prev, [grp.id]: !collapsed }))}
                      >
                        <ShellIcon name={collapsed ? 'chevronRight' : 'chevronDown'} />
                        <span>{grp.number ? `${grp.number}. ${grp.title}` : grp.title}</span>
                        <span className="count is-num">
                          {hasTopicCounts ? `${grp.completedCount ?? 0}/${grp.totalCount}` : grp.notes.length}
                        </span>
                      </button>
                      {!collapsed && (
                        <div className="fg-note-group-body">
                          {grp.todoItems.length > 0 && (
                            <ul className="fg-todo-checklist fg-todo-checklist-compact">
                              {grp.todoItems.map((it) => (
                                <li key={it.id} className="fg-todo-check-item" data-checked={it.checked ? 'true' : 'false'}>
                                  <ShellIcon name={it.checked ? 'checkCircle' : 'completedCircle'} />
                                  <span>{it.text}</span>
                                </li>
                              ))}
                            </ul>
                          )}
                          {grp.notes.map((nf) => (
                            <button
                              key={nf.path}
                              type="button"
                              className="fg-note-group-file"
                              data-drill-note={nf.path}
                              onClick={() =>
                                void openDrillInReader({
                                  path: nf.path,
                                  name: nf.name,
                                  title: nf.title,
                                  category: 'artifacts',
                                  sizeBytes: nf.sizeBytes,
                                  previewUrl: nf.previewUrl || resolveFinGPTWorkspaceHref(nf.path, sessionId) || '',
                                })
                              }
                            >
                              <FileTypeIcon name={nf.name} size={14} />
                              <span className="fg-note-group-file-title">{nf.title || nf.name}</span>
                              <ShellIcon name="chevronRight" className="ui-icon fg-note-group-arrow" />
                            </button>
                          ))}
                        </div>
                      )}
                    </section>
                  );
                })}
              </div>
            </div>
          )}

          <div className="fg-panel-block fg-ai-notes-block">
            <div className="fg-panel-block-head">
              <h4>AI 过程笔记</h4>
              <span className="count is-num">{mergedAiNotes.length}</span>
            </div>
            {mergedAiNotes.length === 0 ? (
              <p className="fg-empty-inline">暂无 AI 过程笔记，研究中的结构化拆解与笔记会显示在这里</p>
            ) : (
              <div className="fg-ai-notes-list">
                {mergedAiNotes.map((note) => (
                  <AiNoteCard
                    key={note.id}
                    note={note}
                    onExcerpt={
                      onExcerptToNotes
                        ? () =>
                            onExcerptToNotes({
                              text: note.content,
                              sourceLabel: `AI 过程笔记 · ${note.title}`,
                              sourceId: note.id,
                            })
                        : undefined
                    }
                  />
                ))}
              </div>
            )}
          </div>
        </section>
      </div>
      )}

      <Button
        size="sm"
        variant="ghost"
        className="fg-bottom"
        data-scroll-bottom-pill="research"
        data-visible={panelAway ? 'true' : 'false'}
        aria-label="滚动到底部"
        aria-hidden={!panelAway}
        tabIndex={panelAway ? 0 : -1}
        onClick={handlePanelScrollToBottom}
      >
        <ShellIcon name="chevronDown" />
        <span>滚动到底部</span>
      </Button>

      {/* Fullscreen File Preview Modal (GlassModal size="xl") */}
      <GlassModal
        open={Boolean(previewTarget)}
        size="xl"
        className="fg-file-preview-modal"
        title={previewTarget?.name || '文件预览'}
        onClose={closePreview}
      >
        {previewTarget && (
          <div className="fg-file-preview-dialog">
            <div className="fg-file-preview-bar">
              <div className="fg-file-preview-meta">
                <span>{previewTarget.path}</span>
                {formatFileSize(previewData?.sizeBytes ?? previewTarget.sizeBytes) && (
                  <small className="is-num">{formatFileSize(previewData?.sizeBytes ?? previewTarget.sizeBytes)}</small>
                )}
                {previewData?.kind === 'table' && previewData.totalRows !== undefined && (
                  <small className="is-num">
                    共 {previewData.totalRows} 行{previewData.truncated ? '（预览前 200 行）' : ''}
                  </small>
                )}
              </div>
              <div className="fg-file-preview-actions">
                {previewData?.kind === 'table' && previewData.sheetNames && previewData.sheetNames.length > 1 && (
                  <Select
                    aria-label="选择工作表"
                    value={previewData.activeSheet || previewData.sheetNames[0]}
                    onChange={(e) => void openFullscreenPreview(previewTarget, e.target.value)}
                  >
                    {previewData.sheetNames.map((sheet) => (
                      <option key={sheet} value={sheet}>{sheet}</option>
                    ))}
                  </Select>
                )}
                {previewData?.text && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      void navigator.clipboard?.writeText(previewData.text || '').then(() => notifyToast('已复制文件内容'));
                    }}
                  >
                    <ShellIcon name="copy" />
                    复制
                  </Button>
                )}
                {(previewData?.downloadUrl || previewTarget.downloadUrl || previewTarget.previewUrl) && (
                  <a
                    className="rwb-button"
                    data-variant="primary"
                    data-size="sm"
                    href={sanitizeHref(previewData?.downloadUrl || previewTarget.downloadUrl || previewTarget.previewUrl)}
                    download={previewTarget.name}
                  >
                    <ShellIcon name="download" />
                    下载原文件
                  </a>
                )}
              </div>
            </div>

            {previewLoading && <p className="fg-empty" role="status">正在加载文件预览…</p>}
            {previewError && <p role="alert" className="fg-error">{previewError}</p>}

            {!previewLoading && previewData && (
              <div className="fg-file-preview-stage" data-preview-kind={previewData.kind}>
                {previewData.kind === 'chart' && (previewData.chartSpec || parseInteractiveChartSpec(previewData.text)) && (
                  <FinGPTInteractiveChart spec={(previewData.chartSpec || parseInteractiveChartSpec(previewData.text))!} />
                )}

                {previewData.kind === 'image' && (
                  <img src={sanitizeHref(previewData.previewUrl)} alt={previewData.name} />
                )}

                {previewData.kind === 'table' && (
                  <FinGPTSpreadsheetViewer
                    preview={previewData}
                    loadingSheet={previewLoading}
                    showDownload={false}
                    onSelectSheet={(sheet) => void openFullscreenPreview(previewTarget, sheet)}
                  />
                )}

                {previewData.kind === 'text' && (
                  <div className="fg-preview-text-stage">
                    {previewData.truncated && (
                      <div className="fg-preview-truncated" role="status">文件较大，已截断展示，可下载原文件查看完整内容。</div>
                    )}
                    {/\.md$/i.test(previewData.name) ? (
                      <div className="fg-body">
                        <SafeMarkdown
                          content={previewData.text || ''}
                          resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                          resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                        />
                      </div>
                    ) : (
                      <pre className="fg-preview-code">{previewData.text || ''}</pre>
                    )}
                  </div>
                )}

                {previewData.kind === 'pdf' && (
                  <iframe
                    className="fg-preview-pdf"
                    title={previewData.name}
                    src={sanitizeHref(previewData.previewUrl)}
                  />
                )}

                {previewData.kind === 'binary' && (
                  <div className="fg-preview-binary">
                    <ShellIcon name="document" />
                    <p>当前文件类型暂不支持在线预览，请下载到本地打开。</p>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </GlassModal>
    </div>
  );
}
