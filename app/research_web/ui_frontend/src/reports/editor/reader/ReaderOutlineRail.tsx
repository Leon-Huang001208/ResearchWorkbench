import { useMemo, useRef, useState } from 'react';
import { Button } from '../../../components';
import { ShellIcon } from '../../../icons';
import type { PlaceholderSlotRule } from '../../../report-editor-api';
import { extractOutlineNodes, type OutlineHeadingNode } from './reader-blocks';
import type { ReaderOfficeController } from './reader-office-state';
import { ALL_OFFICE_SECTIONS, fileFormatMeta, isSpreadsheetFilename } from './reader-types';

export function ReaderOutlineRail({
  showOutlinePane,
  locked,
  disabled,
  office,
  filenames = [],
  placeholders = [],
  placeholdersLoading = false,
  onSelectGroup,
  onUploadWorkbook,
  onOpenPlaceholderRule,
  onRefreshPlaceholders,
  batchFill,
  onBatchFill,
  onRetryFailedBatchFill,
  onStopBatchFill,
  onImportPlaceholderJson,
  onExportPlaceholderJson,
  onToggleCollapse,
}: {
  showOutlinePane: boolean;
  locked: boolean;
  disabled: boolean;
  office: ReaderOfficeController;
  filenames?: string[];
  placeholders?: PlaceholderSlotRule[];
  placeholdersLoading?: boolean;
  onSelectGroup: (group: string) => void;
  onUploadWorkbook: (file: File) => void;
  onOpenPlaceholderRule?: (slot: PlaceholderSlotRule) => void;
  onAskFinGPT?: (target: { objectId?: string; label: string; isPlaceholder?: boolean }) => void;
  onRefreshPlaceholders?: () => void;
  batchFill?: {
    running: boolean;
    total: number;
    completed: number;
    currentLabel: string;
    failed: Array<{ slotId: string; label: string; error: string }>;
  } | null;
  onBatchFill?: () => void;
  onRetryFailedBatchFill?: () => void;
  onStopBatchFill?: () => void;
  onImportPlaceholderJson?: (file: File) => void;
  onExportPlaceholderJson?: () => void;
  onToggleCollapse: () => void;
}) {
  const uploadRef = useRef<HTMLInputElement>(null);
  const [railTab, setRailTab] = useState<'outline' | 'files'>('outline');
  const [fileQuery, setFileQuery] = useState('');
  const supportsPlaceholders = /\.(docx|pptx|md|markdown)$/i.test(office.filename || '');
  const allFiles = useMemo(
    () => (filenames.length ? filenames : [office.filename].filter(Boolean)),
    [filenames, office.filename],
  );
  const filteredRailFiles = useMemo(() => {
    const q = fileQuery.trim().toLowerCase();
    return q ? allFiles.filter((n) => n.toLowerCase().includes(q)) : allFiles;
  }, [allFiles, fileQuery]);
  const primaryRailFiles = useMemo(
    () => filteredRailFiles.filter((n) => !isSpreadsheetFilename(n)),
    [filteredRailFiles],
  );
  const supportingRailFiles = useMemo(
    () => filteredRailFiles.filter((n) => isSpreadsheetFilename(n)),
    [filteredRailFiles],
  );

  const explicitSlots = useMemo(
    () => placeholders.filter((s) => Boolean(s.placeholder_key)),
    [placeholders],
  );
  const explicitPlaceholderCount = explicitSlots.length;
  const customRuleCount = useMemo(
    () => placeholders.filter((s) => Boolean(s.has_custom_rule)).length,
    [placeholders],
  );
  const firstRuleSlot = explicitSlots[0] || placeholders[0] || null;

  const { nodes: outlineHeadings, anchoredChartGroups } = useMemo(
    () =>
      office.isSpreadsheet
        ? { nodes: [] as OutlineHeadingNode[], anchoredChartGroups: new Set<string>() }
        : extractOutlineNodes(office.file?.items || []),
    [office.isSpreadsheet, office.file?.items],
  );
  const chartGroups = useMemo(
    () => office.groups.filter((g) => g.startsWith('图表') && !anchoredChartGroups.has(g)),
    [office.groups, anchoredChartGroups],
  );
  const nonChartGroups = useMemo(
    () => office.groups.filter((g) => !g.startsWith('图表')),
    [office.groups],
  );

  function jumpToHeading(node: OutlineHeadingNode) {
    onSelectGroup(node.group || ALL_OFFICE_SECTIONS);
    office.setActive(node.id);
    if (typeof window !== 'undefined') {
      const scrollTarget = () => {
        const selector =
          node.kind === 'chart' && node.chartPart
            ? `[data-chart-anchor="${CSS.escape(node.chartPart)}"]`
            : `[data-reader-para-id="${CSS.escape(node.id)}"]`;
        const el = document.querySelector(selector);
        if (el && typeof el.scrollIntoView === 'function') {
          el.scrollIntoView({ behavior: 'auto', block: 'start' });
          return true;
        }
        return false;
      };
      window.setTimeout(() => {
        if (!scrollTarget()) window.setTimeout(scrollTarget, 120);
      }, 60);
    }
  }

  if (!showOutlinePane) {
    return null;
  }

  void placeholdersLoading;
  void onRefreshPlaceholders;
  void onImportPlaceholderJson;
  void onExportPlaceholderJson;
  void onToggleCollapse;

  return (
    <div className="rwb-re-left-wrap">
      <aside className="rwb-report-outline-pane" aria-label="文档导航">
        <div className="rwb-re-rail-head rwb-rail-head-tabs">
          <div className="rwb-rail-tabs" role="tablist" aria-label="左侧导航视图">
            <button
              type="button"
              role="tab"
              aria-selected={railTab === 'outline'}
              className={`rwb-rail-tab${railTab === 'outline' ? ' is-active' : ''}`}
              onClick={() => setRailTab('outline')}
            >
              目录
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={railTab === 'files'}
              className={`rwb-rail-tab${railTab === 'files' ? ' is-active' : ''}`}
              data-rail-files-tab=""
              onClick={() => setRailTab('files')}
            >
              <span>文件</span>
              <span className="rwb-rail-tab-count rwb-mono-num">{allFiles.length}</span>
            </button>
          </div>
          {!locked && (
            <>
              <input
                type="file"
                hidden
                accept=".xlsx"
                ref={uploadRef}
                onChange={(e) => {
                  const input = e.target.files?.[0];
                  e.target.value = '';
                  if (input) onUploadWorkbook(input);
                }}
              />
              <Button
                size="sm"
                variant="ghost"
                aria-label="上传底稿"
                data-tooltip="上传 Excel 底稿"
                disabled={disabled}
                onClick={() => uploadRef.current?.click()}
              >
                <ShellIcon name="plus" />
              </Button>
            </>
          )}
        </div>

        {railTab === 'files' ? (
          <section className="rwb-stack-xs rwb-re-rail-list" data-rail-files-list="">
            {allFiles.length > 6 && (
              <div className="rwb-re-popover-search rwb-rail-file-search">
                <ShellIcon name="search" />
                <input
                  type="search"
                  placeholder="筛选文件…"
                  value={fileQuery}
                  onChange={(e) => setFileQuery(e.target.value)}
                />
              </div>
            )}
            {primaryRailFiles.length > 0 && (
              <>
                <div className="rwb-outline-section-kicker">主成稿</div>
                {primaryRailFiles.map((name) => {
                  const fmt = fileFormatMeta(name);
                  return (
                    <button
                      key={name}
                      type="button"
                      className={`rwb-rail-file-row${name === office.filename ? ' is-active' : ''}`}
                      onClick={() => office.setFilename(name)}
                    >
                      <span className={`rwb-rd-fmt-icon is-${fmt.tone}`} aria-hidden="true">
                        <ShellIcon name={fmt.icon} />
                      </span>
                      <span className="rwb-ellipsis" title={name.length > 16 ? name : undefined}>
                        {name}
                      </span>
                    </button>
                  );
                })}
              </>
            )}
            {supportingRailFiles.length > 0 && (
              <>
                <div className="rwb-outline-section-kicker is-divided">
                  配套底稿（{supportingRailFiles.length}）
                </div>
                {supportingRailFiles.map((name) => {
                  const fmt = fileFormatMeta(name);
                  return (
                    <button
                      key={name}
                      type="button"
                      className={`rwb-rail-file-row${name === office.filename ? ' is-active' : ''}`}
                      onClick={() => office.setFilename(name)}
                    >
                      <span className={`rwb-rd-fmt-icon is-${fmt.tone}`} aria-hidden="true">
                        <ShellIcon name={fmt.icon} />
                      </span>
                      <span className="rwb-ellipsis" title={name.length > 16 ? name : undefined}>
                        {name}
                      </span>
                    </button>
                  );
                })}
              </>
            )}
            {filteredRailFiles.length === 0 && (
              <div className="rwb-outline-section-kicker">无匹配文件</div>
            )}
          </section>
        ) : (
          <section className="rwb-stack-xs rwb-re-rail-list" data-outline-tree="">
            {office.fileLoading && !office.file ? (
              <div className="rwb-outline-section-kicker">正在读取目录…</div>
            ) : office.isSpreadsheet ? (
              <>
                {nonChartGroups.length > 0 && (
                  <>
                    <div className="rwb-outline-section-kicker">工作表</div>
                    {nonChartGroups.map((g) => (
                      <div key={g} className="rwb-outline-group-row">
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-pressed={office.group === g}
                          onClick={() => onSelectGroup(g)}
                        >
                          <span className="rwb-ellipsis" title={g.length > 12 ? g : undefined}>
                            {g}
                          </span>
                        </Button>
                      </div>
                    ))}
                  </>
                )}
                {chartGroups.length > 0 && (
                  <>
                    <div className="rwb-outline-section-kicker is-divided">图表</div>
                    {chartGroups.map((g) => (
                      <div key={g} className="rwb-outline-group-row">
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-pressed={office.group === g}
                          onClick={() => onSelectGroup(g)}
                        >
                          <span className="rwb-ellipsis" title={g.length > 12 ? g : undefined}>
                            {g}
                          </span>
                        </Button>
                      </div>
                    ))}
                  </>
                )}
              </>
            ) : (
              <>
                {outlineHeadings.length > 0 ? (
                  <>
                    <div className="rwb-outline-section-kicker">章节与图表</div>
                    {outlineHeadings.map((h) => {
                      const isActiveHeading =
                        office.active === h.id &&
                        (office.group === h.group || office.group === ALL_OFFICE_SECTIONS);
                      return (
                        <div
                          key={h.id}
                          className={[
                            'rwb-outline-group-row',
                            h.level === 2 ? 'is-sub-heading' : '',
                            h.kind === 'chart' ? 'is-chart-node' : '',
                          ]
                            .filter(Boolean)
                            .join(' ')}
                        >
                          <Button
                            size="sm"
                            variant="ghost"
                            aria-pressed={isActiveHeading}
                            data-outline-heading-id={h.id}
                            data-outline-chart-group={h.chartGroup || undefined}
                            onClick={() => jumpToHeading(h)}
                          >
                            {h.kind === 'chart' && (
                              <span className="rwb-outline-chart-ic" aria-hidden="true">
                                <ShellIcon name="chart" />
                              </span>
                            )}
                            <span
                              className="rwb-ellipsis"
                              title={h.title.length > 12 ? h.title : undefined}
                            >
                              {h.title}
                            </span>
                          </Button>
                        </div>
                      );
                    })}
                  </>
                ) : (
                  nonChartGroups.map((g) => (
                    <div key={g} className="rwb-outline-group-row">
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-pressed={
                          office.group === g ||
                          (nonChartGroups.length === 1 && office.group === ALL_OFFICE_SECTIONS)
                        }
                        onClick={() => onSelectGroup(g)}
                      >
                        <span className="rwb-ellipsis" title={g.length > 12 ? g : undefined}>
                          {g}
                        </span>
                      </Button>
                    </div>
                  ))
                )}

                {chartGroups.length > 0 && (
                  <>
                    <div className="rwb-outline-section-kicker is-divided">图表</div>
                    {chartGroups.map((g) => (
                      <div key={g} className="rwb-outline-group-row">
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-pressed={office.group === g}
                          onClick={() => onSelectGroup(g)}
                        >
                          <span className="rwb-ellipsis" title={g.length > 12 ? g : undefined}>
                            {g}
                          </span>
                        </Button>
                      </div>
                    ))}
                  </>
                )}
              </>
            )}
          </section>
        )}

        {supportsPlaceholders && !locked && (explicitPlaceholderCount > 0 || placeholders.length > 0) && (
          <footer className="rwb-outline-ph-dock" data-outline-placeholder-list="">
            <div className="rwb-outline-ph-meta">
              <span className="rwb-muted-sm rwb-mono-num">
                {office.unfilled > 0
                  ? `待填 ${office.unfilled} 处`
                  : `已配规则 ${customRuleCount}/${explicitPlaceholderCount || placeholders.length}`}
              </span>
              {onOpenPlaceholderRule && firstRuleSlot && (
                <button
                  type="button"
                  className="rwb-outline-ph-rule-link rwb-mono-num"
                  data-outline-slot-id={firstRuleSlot.slot_id}
                  onClick={() => onOpenPlaceholderRule(firstRuleSlot)}
                >
                  <span>规则 ({explicitPlaceholderCount || placeholders.length})</span>
                  <span aria-hidden="true">›</span>
                </button>
              )}
            </div>

            {batchFill && !batchFill.running && batchFill.failed.length > 0 && (
              <div className="rwb-outline-ph-fail-bar" data-outline-batch-fail="">
                <span className="rwb-mono-num">{batchFill.failed.length} 项失败</span>
                {onRetryFailedBatchFill && (
                  <button
                    type="button"
                    className="rwb-outline-ph-toggle"
                    onClick={onRetryFailedBatchFill}
                  >
                    重试
                  </button>
                )}
              </div>
            )}

            <div className="rwb-outline-ph-dock-actions">
              {batchFill?.running ? (
                <button
                  type="button"
                  className="rwb-outline-ph-dock-cta is-running"
                  onClick={onStopBatchFill}
                >
                  <span className="rwb-mono-num">
                    填稿 {batchFill.completed}/{batchFill.total} · 停止
                  </span>
                </button>
              ) : (
                onBatchFill && (
                  <button
                    type="button"
                    className="rwb-outline-ph-dock-cta"
                    data-outline-batch-fill=""
                    disabled={disabled || placeholders.length === 0}
                    onClick={onBatchFill}
                  >
                    AI 一键填稿
                  </button>
                )
              )}
            </div>
          </footer>
        )}
      </aside>
      <div className="rwb-re-left-divider" aria-hidden="true" />
    </div>
  );
}
