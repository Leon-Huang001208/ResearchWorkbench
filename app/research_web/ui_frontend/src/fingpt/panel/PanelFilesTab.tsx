import React from 'react';
import { Button } from '../../components';
import { ShellIcon } from '../../icons';
import { FileTypeIcon } from '../../FileTypeIcon';
import { sanitizeHref } from '../../workspace-utils';
import type { FinGPTM2Api, WorkspaceFileItem } from '../../fingpt-m2-types';
import {
  type FileTreeNode,
  renderMiddleTruncatedText,
  WorkspaceFileRowItem,
} from './workspace-files';

export function FileTreeToolbar({
  refreshingFiles,
  canRefresh,
  fileTreeQuery,
  allDirsCollapsed,
  hasDirs,
  onRefresh,
  onQueryChange,
  onToggleAllDirs,
}: {
  refreshingFiles: boolean;
  canRefresh: boolean;
  fileTreeQuery: string;
  allDirsCollapsed: boolean;
  hasDirs: boolean;
  onRefresh: () => void;
  onQueryChange: (next: string) => void;
  onToggleAllDirs: () => void;
}) {
  return (
    <div className="fg-file-tree-toolbar" data-file-tree-toolbar="true">
      <Button
        size="sm"
        variant="ghost"
        className="fg-icon-action"
        data-file-tree-refresh="true"
        pending={refreshingFiles}
        disabled={!canRefresh}
        aria-label="刷新文件列表"
        data-tooltip="刷新文件列表"
        onClick={onRefresh}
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
          onChange={(e) => onQueryChange(e.target.value)}
        />
        {fileTreeQuery && (
          <button
            type="button"
            className="fg-file-tree-clear"
            aria-label="清空搜索"
            onClick={() => onQueryChange('')}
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
        disabled={!hasDirs}
        aria-label={allDirsCollapsed ? '全部展开' : '全部折叠'}
        data-tooltip={allDirsCollapsed ? '全部展开' : '全部折叠'}
        onClick={onToggleAllDirs}
      >
        <ShellIcon name="chevronsUpDown" />
      </Button>
    </div>
  );
}

export function WorkspaceFileTreeNodes({
  nodes,
  depth = 0,
  trimmedFileQuery,
  collapsedDirs,
  busyPath,
  sessionId,
  m2,
  activeFileTabPath,
  showAgentAttribution,
  onToggleDir,
  onOpenTab,
  onFullscreenPreview,
}: {
  nodes: FileTreeNode[];
  depth?: number;
  trimmedFileQuery: string;
  collapsedDirs: Record<string, boolean>;
  busyPath: string;
  sessionId?: string;
  m2?: FinGPTM2Api;
  activeFileTabPath: string | null;
  showAgentAttribution: boolean;
  onToggleDir: (dirPath: string) => void;
  onOpenTab: (file: WorkspaceFileItem) => void;
  onFullscreenPreview: (file: WorkspaceFileItem) => void;
}) {
  return (
    <>
      {nodes.map((node) => {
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
                style={{ '--fg-tree-depth': depth } as React.CSSProperties}
                onClick={() => onToggleDir(node.path)}
              >
                <ShellIcon name={isCollapsed ? 'chevronRight' : 'chevronDown'} className="ui-icon fg-tree-chevron" />
                <span className="fg-tree-dir-name fg-mid-trunc" data-tooltip={node.path}>
                  {renderMiddleTruncatedText(node.name)}
                </span>
              </button>
              {!isCollapsed && node.children.length > 0 && (
                <ul className="fg-tree-children" role="group">
                  <WorkspaceFileTreeNodes
                    nodes={node.children}
                    depth={depth + 1}
                    trimmedFileQuery={trimmedFileQuery}
                    collapsedDirs={collapsedDirs}
                    busyPath={busyPath}
                    sessionId={sessionId}
                    m2={m2}
                    activeFileTabPath={activeFileTabPath}
                    showAgentAttribution={showAgentAttribution}
                    onToggleDir={onToggleDir}
                    onOpenTab={onOpenTab}
                    onFullscreenPreview={onFullscreenPreview}
                  />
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
            showAttribution={showAgentAttribution}
            onOpenTab={onOpenTab}
            onFullscreenPreview={onFullscreenPreview}
          />
        );
      })}
    </>
  );
}

export function PanelFilesTab({
  hidden,
  running,
  sessionId,
  m2,
  fileError,
  refreshingFiles,
  fileTreeQuery,
  trimmedFileQuery,
  allDirsCollapsed,
  dirCount,
  effectiveInputs,
  filteredInputs,
  filteredArtifacts,
  artifactTreeNodes,
  legacyFiles,
  collapsedDirs,
  busyPath,
  activeFileTabPath,
  showAgentAttribution,
  onRefresh,
  onQueryChange,
  onToggleAllDirs,
  onToggleDir,
  onOpenMaterialModal,
  onToggleInput,
  onDeleteInput,
  onOpenTab,
  onFullscreenPreview,
}: {
  hidden: boolean;
  running: boolean;
  sessionId?: string;
  m2?: FinGPTM2Api;
  fileError: string;
  refreshingFiles: boolean;
  fileTreeQuery: string;
  trimmedFileQuery: string;
  allDirsCollapsed: boolean;
  dirCount: number;
  effectiveInputs: WorkspaceFileItem[];
  filteredInputs: WorkspaceFileItem[];
  filteredArtifacts: WorkspaceFileItem[];
  artifactTreeNodes: FileTreeNode[];
  legacyFiles: { name: string; url: string }[];
  collapsedDirs: Record<string, boolean>;
  busyPath: string;
  activeFileTabPath: string | null;
  showAgentAttribution: boolean;
  onRefresh: () => void;
  onQueryChange: (next: string) => void;
  onToggleAllDirs: () => void;
  onToggleDir: (dirPath: string) => void;
  onOpenMaterialModal?: () => void;
  onToggleInput?: (file: WorkspaceFileItem, included: boolean) => void;
  onDeleteInput?: (file: WorkspaceFileItem) => void;
  onOpenTab: (file: WorkspaceFileItem) => void;
  onFullscreenPreview: (file: WorkspaceFileItem) => void;
}) {
  return (
    <section
      role="tabpanel"
      aria-label="文件"
      data-panel-view="files"
      hidden={hidden}
    >
      {fileError && <p role="alert" className="fg-error">{fileError}</p>}

      <FileTreeToolbar
        refreshingFiles={refreshingFiles}
        canRefresh={Boolean(m2?.listFiles && sessionId)}
        fileTreeQuery={fileTreeQuery}
        allDirsCollapsed={allDirsCollapsed}
        hasDirs={dirCount > 0}
        onRefresh={onRefresh}
        onQueryChange={onQueryChange}
        onToggleAllDirs={onToggleAllDirs}
      />

      {effectiveInputs.length > 0 && (
        <div className="fg-panel-block fg-files-inputs-block" data-files-group="inputs">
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
            <p className="fg-empty-inline">输入资料中无匹配文件</p>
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
                  onToggleInclude={onToggleInput}
                  onDeleteInput={onDeleteInput}
                  onOpenTab={onOpenTab}
                  onFullscreenPreview={onFullscreenPreview}
                />
              ))}
            </ul>
          )}
        </div>
      )}

      <section
        className={`fg-workspace-files${effectiveInputs.length === 0 ? ' is-standalone' : ''}`}
        aria-label="会话工作区文件"
        data-files-group="artifacts"
      >
        <div className="fg-panel-block-head">
          <h4>工作区产出</h4>
          <span className="count is-num">{filteredArtifacts.length + legacyFiles.length}</span>
          {effectiveInputs.length === 0 && onOpenMaterialModal && (
            <Button size="sm" variant="ghost" onClick={onOpenMaterialModal}>
              <ShellIcon name="plus" />
              添加材料
            </Button>
          )}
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
            <WorkspaceFileTreeNodes
              nodes={artifactTreeNodes}
              depth={0}
              trimmedFileQuery={trimmedFileQuery}
              collapsedDirs={collapsedDirs}
              busyPath={busyPath}
              sessionId={sessionId}
              m2={m2}
              activeFileTabPath={activeFileTabPath}
              showAgentAttribution={showAgentAttribution}
              onToggleDir={onToggleDir}
              onOpenTab={onOpenTab}
              onFullscreenPreview={onFullscreenPreview}
            />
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
  );
}
