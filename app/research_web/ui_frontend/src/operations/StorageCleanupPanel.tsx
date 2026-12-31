import { useEffect, useRef } from 'react';
import { Button, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import { formatCleanupTime, formatStorageBytes } from './storage-utils';
import type { StorageCleanupController } from './useStorageCleanup';

function TriCheckbox({
  checked,
  indeterminate,
  disabled,
  ariaLabel,
  dataAttr,
  onChange,
}: {
  checked: boolean;
  indeterminate?: boolean;
  disabled?: boolean;
  ariaLabel: string;
  dataAttr?: string;
  onChange: () => void;
}) {
  const ref = useRef<HTMLInputElement | null>(null);
  useEffect(() => {
    if (ref.current) {
      ref.current.indeterminate = Boolean(indeterminate);
    }
  }, [indeterminate]);
  return (
    <input
      ref={ref}
      type="checkbox"
      className="rwb-ops-cleanup-check"
      checked={checked}
      disabled={disabled}
      aria-label={ariaLabel}
      aria-checked={indeterminate ? 'mixed' : checked}
      data-cleanup-check={dataAttr}
      onChange={onChange}
    />
  );
}

export function StorageCleanupPanel({ cleanup }: { cleanup: StorageCleanupController }) {
  const {
    cleanupLoading,
    cleanupBusy,
    cleanupLoadError,
    logRetentionHours,
    cleanupGroups,
    selectedCategories,
    selectedItemsByGroup,
    expandedGroups,
    setExpandedGroups,
    groupFilters,
    setGroupFilters,
    selectionSummary,
    loadCleanupCatalog,
    handleCloseCleanupConfirm,
    handleRetentionChange,
    getGroupSelection,
    handleToggleGroup,
    handleSelectGroupAll,
    handleClearGroup,
    handleToggleItem,
    handleApplyCleanupPreset,
    handleRunStorageCleanup,
  } = cleanup;

  const nonEmptyGroups = cleanupGroups.filter((g) => g.item_count > 0);
  const safeGroups = nonEmptyGroups.filter((g) => g.risk === 'safe');
  const cautionGroups = nonEmptyGroups.filter((g) => g.risk !== 'safe');
  const sections = [
    ...(safeGroups.length > 0
      ? [
          {
            key: 'safe',
            title: '可安全清理',
            hint: '可再生缓存与过期日志，清理不影响业务数据',
            groups: safeGroups,
          },
        ]
      : []),
    ...(cautionGroups.length > 0
      ? [
          {
            key: 'caution',
            title: '历史产物（按需勾选）',
            hint: '默认不勾选；仅删历史运行记录/快照，保留模板与版本',
            groups: cautionGroups,
          },
        ]
      : []),
  ];

  const selectedPct =
    selectionSummary.totalBytes > 0
      ? Math.min(100, Math.round((selectionSummary.bytes / selectionSummary.totalBytes) * 100))
      : 0;

  return (
    <div className="rwb-ops-cleanup-panel" data-ops-storage-cleanup-confirm="">
      <div className="rwb-ops-cleanup-panel-head">
        <div className="rwb-ops-cleanup-panel-copy">
          <strong className="rwb-ops-cleanup-panel-title">选择要清理的内容</strong>
          <span className="rwb-ops-cleanup-panel-sub">
            模板、版本、活跃日志与 DSH 源码始终只读保护
          </span>
        </div>
        <div
          className="rwb-sp-ops-range-tabs rwb-ops-cleanup-age-tabs"
          role="group"
          aria-label="历史日志保留阈值"
        >
          {(
            [
              [24, '24h 前日志'],
              [168, '7 天前'],
              [720, '30 天前'],
            ] as const
          ).map(([hours, label]) => (
            <button
              key={hours}
              type="button"
              className={`rwb-sp-ops-range-btn${logRetentionHours === hours ? ' is-active' : ''}`}
              data-cleanup-log-age={hours}
              aria-pressed={logRetentionHours === hours}
              disabled={cleanupLoading || cleanupBusy}
              onClick={() => void handleRetentionChange(hours)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {!cleanupLoadError && cleanupGroups.length > 0 ? (
        <div className="rwb-ops-cleanup-toolbar">
          <div className="rwb-ops-cleanup-toolbar-row">
            <div className="rwb-ops-cleanup-presets" role="group" aria-label="快捷选择">
              <button
                type="button"
                className="rwb-ops-cleanup-link-btn"
                disabled={cleanupBusy}
                data-cleanup-preset="safe"
                onClick={() => handleApplyCleanupPreset('safe')}
              >
                仅选安全项
              </button>
              <button
                type="button"
                className="rwb-ops-cleanup-link-btn"
                disabled={cleanupBusy}
                data-cleanup-preset="all"
                onClick={() => handleApplyCleanupPreset('all')}
              >
                全选
              </button>
              <button
                type="button"
                className="rwb-ops-cleanup-link-btn"
                disabled={cleanupBusy}
                data-cleanup-preset="none"
                onClick={() => handleApplyCleanupPreset('none')}
              >
                清空
              </button>
            </div>
            <span className="rwb-ops-cleanup-meter-label">
              已选占比 {selectedPct}%（总可清理 {formatStorageBytes(selectionSummary.totalBytes)}）
            </span>
          </div>
          <div className="rwb-ops-cleanup-meter" aria-hidden="true">
            <div className="rwb-ops-cleanup-meter-fill" style={{ width: `${selectedPct}%` }} />
          </div>
        </div>
      ) : null}

      {cleanupLoadError ? (
        <StatusBanner
          tone="danger"
          actions={
            <Button
              size="sm"
              variant="ghost"
              onClick={() => void loadCleanupCatalog(logRetentionHours)}
            >
              重试
            </Button>
          }
        >
          {cleanupLoadError}
        </StatusBanner>
      ) : cleanupLoading && cleanupGroups.length === 0 ? (
        <div className="rwb-ops-cleanup-skel" aria-busy="true" aria-label="正在扫描可清理项">
          <span className="rwb-skel-bar" />
          <span className="rwb-skel-bar" />
          <span className="rwb-skel-bar" />
        </div>
      ) : nonEmptyGroups.length === 0 ? (
        <p className="rwb-ops-cleanup-empty">当前阈值下没有可清理的缓存、历史日志或旧产物。</p>
      ) : (
        <div className="rwb-ops-cleanup-sections" data-cleanup-groups="">
          {sections.map((section) => (
            <div key={section.key} className="rwb-ops-cleanup-section">
              <div className="rwb-ops-cleanup-section-head">
                <span className="rwb-ops-cleanup-section-title">{section.title}</span>
                <span className="rwb-ops-cleanup-section-hint">{section.hint}</span>
              </div>
              <div className="rwb-ops-cleanup-groups">
                {section.groups.map((group) => {
                  const sel = getGroupSelection(group);
                  const isExpanded = Boolean(expandedGroups[group.id]);
                  const rawFilter = groupFilters[group.id] || '';
                  const filterQuery = rawFilter.trim().toLowerCase();
                  const filteredItems = filterQuery
                    ? group.items.filter(
                        (item) =>
                          item.label.toLowerCase().includes(filterQuery) ||
                          (item.meta || '').toLowerCase().includes(filterQuery),
                      )
                    : group.items;
                  return (
                    <div
                      key={group.id}
                      className={`rwb-ops-cleanup-group${isExpanded ? ' is-expanded' : ''}`}
                      data-cleanup-group={group.id}
                    >
                      <div className="rwb-ops-cleanup-group-head">
                        <label className="rwb-ops-cleanup-group-left">
                          <TriCheckbox
                            checked={sel.mode === 'all'}
                            indeterminate={sel.mode === 'partial'}
                            disabled={cleanupBusy}
                            ariaLabel={`选择${group.name}`}
                            dataAttr={group.id}
                            onChange={() => handleToggleGroup(group)}
                          />
                          <span className="rwb-ops-cleanup-group-copy">
                            <span className="rwb-ops-cleanup-group-title-row">
                              <span className="rwb-ops-cleanup-group-name">{group.name}</span>
                              <span
                                className={`rwb-ops-cleanup-group-count${sel.mode === 'partial' ? ' is-partial' : ''}`}
                              >
                                {sel.mode === 'partial'
                                  ? `已选 ${sel.items} / ${group.item_count} 项`
                                  : `${group.item_count} 项`}
                              </span>
                            </span>
                            <span className="rwb-ops-cleanup-group-desc">
                              {group.description}
                              {group.skipped_active_logs > 0
                                ? `（已跳过 ${group.skipped_active_logs} 个活跃日志）`
                                : ''}
                            </span>
                          </span>
                        </label>
                        <div className="rwb-ops-cleanup-group-right">
                          <span className="rwb-ops-cleanup-size">
                            {formatStorageBytes(group.bytes)}
                          </span>
                          <button
                            type="button"
                            className="rwb-ops-cleanup-expand-btn"
                            aria-expanded={isExpanded}
                            data-cleanup-expand={group.id}
                            onClick={() =>
                              setExpandedGroups((prev) => ({
                                ...prev,
                                [group.id]: !prev[group.id],
                              }))
                            }
                          >
                            <span>{isExpanded ? '收起' : '明细'}</span>
                            <ShellIcon
                              name="chevronDown"
                              className={`rwb-sp-collapsible-chevron${isExpanded ? ' is-rotated' : ''}`}
                            />
                          </button>
                        </div>
                      </div>

                      {isExpanded ? (
                        <div className="rwb-ops-cleanup-items" data-cleanup-items={group.id}>
                          <div className="rwb-ops-cleanup-items-bar">
                            {group.items.length > 5 ? (
                              <div className="rwb-ops-cleanup-filter-wrap">
                                <input
                                  type="search"
                                  className="rwb-ops-cleanup-filter"
                                  placeholder="筛选文件名或目录…"
                                  aria-label={`筛选${group.name}`}
                                  value={rawFilter}
                                  onChange={(e) =>
                                    setGroupFilters((prev) => ({
                                      ...prev,
                                      [group.id]: e.currentTarget.value,
                                    }))
                                  }
                                />
                                {rawFilter ? (
                                  <button
                                    type="button"
                                    className="rwb-ops-cleanup-filter-clear"
                                    aria-label="清空筛选"
                                    onClick={() =>
                                      setGroupFilters((prev) => ({
                                        ...prev,
                                        [group.id]: '',
                                      }))
                                    }
                                  >
                                    <ShellIcon name="close" />
                                  </button>
                                ) : null}
                              </div>
                            ) : (
                              <span className="rwb-ops-cleanup-items-hint">
                                按占用体积从大到小排序
                              </span>
                            )}
                            <div className="rwb-ops-cleanup-items-ops">
                              <button
                                type="button"
                                className="rwb-ops-cleanup-link-btn"
                                disabled={cleanupBusy}
                                onClick={() => handleSelectGroupAll(group.id)}
                              >
                                全选本类
                              </button>
                              <button
                                type="button"
                                className="rwb-ops-cleanup-link-btn"
                                disabled={cleanupBusy}
                                onClick={() => handleClearGroup(group.id)}
                              >
                                清空
                              </button>
                            </div>
                          </div>

                          {filteredItems.length === 0 ? (
                            <p className="rwb-ops-cleanup-empty">无匹配文件。</p>
                          ) : (
                            <div className="rwb-ops-cleanup-item-list">
                              {filteredItems.map((entry) => {
                                const itemChecked = Boolean(
                                  selectedCategories[group.id] ||
                                    selectedItemsByGroup[group.id]?.[entry.id],
                                );
                                const sharePct =
                                  group.bytes > 0
                                    ? Math.round((entry.bytes / group.bytes) * 100)
                                    : 0;
                                return (
                                  <label
                                    key={entry.id}
                                    className={`rwb-ops-cleanup-item-row${itemChecked ? ' is-checked' : ''}`}
                                    data-cleanup-item={entry.id}
                                  >
                                    <input
                                      type="checkbox"
                                      className="rwb-ops-cleanup-check"
                                      checked={itemChecked}
                                      disabled={cleanupBusy}
                                      onChange={() => handleToggleItem(group, entry.id)}
                                    />
                                    <span className="rwb-ops-cleanup-item-copy">
                                      <span
                                        className="rwb-ops-cleanup-item-name"
                                        data-tooltip={entry.label}
                                      >
                                        {entry.label}
                                      </span>
                                      <span className="rwb-ops-cleanup-item-meta">
                                        {entry.meta ? `${entry.meta} · ` : ''}
                                        {formatCleanupTime(entry.modified_at)}
                                      </span>
                                      {sharePct >= 5 ? (
                                        <span
                                          className="rwb-ops-cleanup-item-bar"
                                          aria-hidden="true"
                                        >
                                          <span
                                            className="rwb-ops-cleanup-item-bar-fill"
                                            style={{
                                              width: `${Math.min(100, sharePct)}%`,
                                            }}
                                          />
                                        </span>
                                      ) : null}
                                    </span>
                                    <span className="rwb-ops-cleanup-item-metrics">
                                      {sharePct >= 1 ? (
                                        <span className="rwb-ops-cleanup-item-pct">
                                          {sharePct}%
                                        </span>
                                      ) : null}
                                      <span className="rwb-ops-cleanup-size">
                                        {formatStorageBytes(entry.bytes)}
                                      </span>
                                    </span>
                                  </label>
                                );
                              })}
                            </div>
                          )}

                          {group.truncated_count > 0 ? (
                            <p className="rwb-ops-cleanup-truncated">
                              列表按体积展示前 {group.items.length} 项；勾选上方「{group.name}
                              」复选框可一次清理全部 {group.item_count} 项。
                            </p>
                          ) : null}
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="rwb-ops-cleanup-foot">
        <div className="rwb-ops-cleanup-summary-stack" data-cleanup-summary="">
          {selectionSummary.items > 0 ? (
            <>
              <span className="rwb-ops-cleanup-summary-lead">
                预计释放 {formatStorageBytes(selectionSummary.bytes)}
              </span>
              <span className="rwb-ops-cleanup-summary-sub">
                已选 {selectionSummary.items} 项 · {selectionSummary.files} 个文件
              </span>
            </>
          ) : (
            <span className="rwb-ops-cleanup-summary-sub">未选择任何清理项</span>
          )}
        </div>
        <div className="rwb-ops-cleanup-foot-actions">
          <button
            type="button"
            className="rwb-ops-cleanup-icon-btn"
            aria-label="取消"
            data-tooltip="取消"
            disabled={cleanupBusy}
            onClick={handleCloseCleanupConfirm}
          >
            <ShellIcon name="close" />
          </button>
          <button
            type="button"
            className="rwb-ops-cleanup-icon-btn is-danger"
            aria-label={cleanupBusy ? '正在清理…' : '清理所选'}
            data-tooltip={cleanupBusy ? '正在清理…' : '清理所选'}
            aria-busy={cleanupBusy || undefined}
            disabled={cleanupBusy || cleanupLoading || selectionSummary.items === 0}
            data-ops-storage-cleanup-confirm-btn=""
            onClick={() => void handleRunStorageCleanup()}
          >
            <ShellIcon
              name={cleanupBusy ? 'spinner' : 'trash'}
              className={cleanupBusy ? 'rwb-ops-cleanup-spin' : undefined}
            />
          </button>
        </div>
      </div>
    </div>
  );
}
