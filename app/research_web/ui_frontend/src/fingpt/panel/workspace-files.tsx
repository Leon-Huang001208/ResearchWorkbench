import React from 'react';
import { Button } from '../../components';
import { ShellIcon } from '../../icons';
import { FileTypeIcon } from '../../FileTypeIcon';
import { sanitizeHref } from '../../workspace-utils';
import { parseInteractiveChartSpec } from '../../FinGPTInteractiveChart';
import type { FilePreviewResponse, FinGPTM2Api, WorkspaceFileItem } from '../../fingpt-m2-types';
import { CATEGORY_LABELS, formatFileSize, SOURCE_TYPE_LABELS } from './source-formatters';
import { AgentAttributionBadge } from './PanelStepRows';

export function parseInlineCsvPreview(text: string, file: WorkspaceFileItem, maxRows = 50): FilePreviewResponse {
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

export interface FileTreeDirNode {
  type: 'dir';
  path: string;
  name: string;
  children: FileTreeNode[];
  fileCount: number;
}

export interface FileTreeLeafNode {
  type: 'file';
  path: string;
  name: string;
  file: WorkspaceFileItem;
}

export type FileTreeNode = FileTreeDirNode | FileTreeLeafNode;

export function buildWorkspaceFileTree(files: WorkspaceFileItem[]): {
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

export function isImageFile(name: string, mime?: string): boolean {
  return Boolean((mime && mime.startsWith('image/')) || /\.(png|jpe?g|svg|webp|gif)$/i.test(name));
}

export function isTableFile(name: string): boolean {
  return /\.(csv|xlsx?|tsv)$/i.test(name);
}

export function isTextFile(name: string): boolean {
  return /\.(md|txt|py|json|js|mjs|ts|tsx|log|yaml|yml|sql|html|css)$/i.test(name);
}

export async function resolveWorkspaceFilePreview(
  file: WorkspaceFileItem,
  opts: { m2?: FinGPTM2Api; sessionId?: string; sheet?: string; preferDirectImage?: boolean; parseTables?: boolean } = {},
): Promise<FilePreviewResponse> {
  const { m2, sessionId, sheet = '', preferDirectImage = true, parseTables = true } = opts;
  const url = sanitizeHref(file.previewUrl) || '';
  const dl = sanitizeHref(file.downloadUrl || file.previewUrl) || '';
  if (preferDirectImage && isImageFile(file.name, file.mimeType) && url) {
    return {
      path: file.path, name: file.name, kind: 'image', mimeType: file.mimeType || 'image/png',
      sizeBytes: file.sizeBytes, previewUrl: url, downloadUrl: dl,
    };
  }
  if (m2 && sessionId) {
    return m2.previewFile(file.path, { sheet, maxRows: 200 });
  }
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
  if (parseTables && isTableFile(file.name) && url) {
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

export function renderMiddleTruncatedText(text: string): React.ReactNode {
  if (!text || text.length < 15) return text;
  const dotIdx = text.lastIndexOf('.');
  const extLen = dotIdx > 0 && text.length - dotIdx <= 6 ? text.length - dotIdx : 0;
  let tailLen = extLen > 0
    ? Math.min(Math.max(extLen + 5, 8), 10)
    : Math.min(8, Math.floor(text.length * 0.4));
  const candidateTail = text.slice(-tailLen);
  if (/[\u3400-\u9fff]/.test(candidateTail)) {
    tailLen = extLen > 0 ? Math.min(extLen + 3, 8) : Math.min(5, tailLen);
  }
  if (text.length - tailLen < 6) return text;
  const head = text.slice(0, text.length - tailLen);
  const tail = text.slice(text.length - tailLen);
  return (
    <>
      <span className="fg-mid-trunc-head">{head}</span>
      <span className="fg-mid-trunc-tail">{tail}</span>
    </>
  );
}

export function WorkspaceFileRowItem({
  file,
  isInput,
  busyPath,
  activeInTabs,
  treeDepth = 0,
  showAttribution = false,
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
  showAttribution?: boolean;
  onToggleInclude?: (file: WorkspaceFileItem, next: boolean) => void;
  onDeleteInput?: (file: WorkspaceFileItem) => void;
  onOpenTab?: (file: WorkspaceFileItem) => void;
  onFullscreenPreview: (file: WorkspaceFileItem) => void;
}) {
  const downloadHref = sanitizeHref(file.downloadUrl || file.previewUrl);
  const isBusy = busyPath === file.path;
  const compactTreeLeaf = !isInput;
  const fullTooltip = [
    file.path,
    formatFileSize(file.sizeBytes),
    file.agentLabel ? `生成：${file.agentLabel}` : '',
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <li
      className={`fg-workspace-file-row${compactTreeLeaf ? ' fg-tree-leaf' : ''}`}
      style={compactTreeLeaf ? ({ '--fg-tree-depth': treeDepth } as React.CSSProperties) : undefined}
      data-workspace-file={file.path}
      data-included={isInput ? String(file.includedInTurn !== false) : undefined}
      data-tab-active={activeInTabs ? 'true' : undefined}
    >
      <div className="fg-workspace-file-head">
        <button
          type="button"
          className="fg-file-row-main"
          data-open-file-tab={file.path}
          data-drill-file={file.path}
          aria-label={`打开 ${file.name}`}
          onClick={() => {
            if (onOpenTab) onOpenTab(file);
            else onFullscreenPreview(file);
          }}
        >
          <FileTypeIcon name={file.name} mimeType={file.mimeType} sourceType={file.sourceType} size={14} />
          <span className="fg-file-row-copy">
            <span
              className={`fg-workspace-file-name${compactTreeLeaf ? ' fg-mid-trunc' : ''}`}
              data-tooltip={fullTooltip || file.path}
            >
              {compactTreeLeaf ? renderMiddleTruncatedText(file.title || file.name) : (file.title || file.name)}
            </span>
            {!compactTreeLeaf && (
              <small className="fg-file-row-meta">
                {isInput && file.includedInTurn === false ? (
                  <span className="fg-file-excluded-label">已排除</span>
                ) : (
                  <>
                    {isInput && file.sourceType && <span>{SOURCE_TYPE_LABELS[file.sourceType] || CATEGORY_LABELS[file.category] || file.category}</span>}
                    {formatFileSize(file.sizeBytes) && <span className="is-num">{formatFileSize(file.sizeBytes)}</span>}
                    {showAttribution && (
                      <AgentAttributionBadge agentLabel={file.agentLabel} harnessId={file.harnessId} collabBranchId={file.collabBranchId} />
                    )}
                  </>
                )}
              </small>
            )}
          </span>
          {compactTreeLeaf && showAttribution && file.collabBranchId && (
            <AgentAttributionBadge agentLabel={file.agentLabel} harnessId={file.harnessId} collabBranchId={file.collabBranchId} />
          )}
        </button>
        <div className="fg-workspace-file-actions fg-hover-actions">
          {isInput && onToggleInclude && (() => {
            const included = file.includedInTurn !== false;
            return (
              <Button
                size="sm"
                variant="ghost"
                className="fg-icon-action"
                aria-label={`本轮包含 ${file.name}`}
                aria-pressed={included}
                data-toggle-include={file.path}
                data-tooltip={included ? '暂不带入本轮上下文' : '恢复带入本轮上下文'}
                disabled={isBusy}
                onClick={() => onToggleInclude(file, !included)}
              >
                <ShellIcon name={included ? 'eyeOff' : 'checkCircle'} />
              </Button>
            );
          })()}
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
    </li>
  );
}
