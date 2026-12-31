import type { RefObject } from 'react';
import { SegmentedControl, ToggleSwitch } from '../../components';
import { ShellIcon } from '../../icons';
import {
  RESEARCH_CHANNEL_LABELS,
  RESEARCH_CHART_PRESETS,
  RESEARCH_DATE_RANGE_OPTIONS,
  RESEARCH_OVERSEAS_TICKERS,
  RESEARCH_QUANT_PRESETS,
  RESEARCH_QUANT_SORT_OPTIONS,
  RESEARCH_REPORT_SUBFILTERS,
  type ResearchDocsPayload,
  type ResearchQuickPortfolioAsset,
  type ResearchRailTab,
  type ResearchReportSubFilter,
} from './research-types';

export interface ResearchFilterPopoverProps {
  filterOpen: boolean;
  filterPopoverRef: RefObject<HTMLDivElement | null>;
  activeTab: ResearchRailTab;
  activeFilterCount: number;
  onToggleOpen: () => void;
  onResetActiveTabFilters: () => void;
  onOpenSnapshot: () => void;
  // Charts
  chartQuery: string;
  chartCount: number;
  onSelectChartPreset: (topic: string) => void;
  // Quant
  quantQuery: string;
  quantSortBy: 'date' | 'citations';
  quantChannel: string;
  quantData: ResearchDocsPayload | null;
  onQuantSortChange: (val: 'date' | 'citations') => void;
  onToggleQuantPreset: (topic: string) => void;
  onToggleQuantChannel: (ch: string) => void;
  // Overseas
  overseasAsset: string;
  overseasChannel: string;
  overseasData: ResearchDocsPayload | null;
  onToggleOverseasTicker: (asset: string) => void;
  onToggleOverseasChannel: (ch: string) => void;
  // General
  dateRange: 'all' | '7d' | '30d';
  deepOnly: boolean;
  negativeOnly: boolean;
  reportSubFilter: ResearchReportSubFilter;
  sourceChannel: string;
  availableChannels: Array<[string, number]>;
  serverQuery: string;
  activeAsset: string;
  showCustomAssetPill: boolean;
  quickPortfolioAssets: ResearchQuickPortfolioAsset[];
  filteredDocCount: number;
  syncClockLabel: string;
  onDateRangeChange: (val: 'all' | '7d' | '30d') => void;
  onDeepOnlyChange: (checked: boolean) => void;
  onNegativeOnlyChange: (checked: boolean) => void;
  onReportSubFilterChange: (sub: ResearchReportSubFilter) => void;
  onSourceChannelChange: (ch: string) => void;
  onClearServerQuery: () => void;
  onClearActiveAsset: () => void;
  onTriggerQuickAsset: (asset: string) => void;
}

export function ResearchFilterPopover({
  filterOpen,
  filterPopoverRef,
  activeTab,
  activeFilterCount,
  onToggleOpen,
  onResetActiveTabFilters,
  onOpenSnapshot,
  chartQuery,
  chartCount,
  onSelectChartPreset,
  quantQuery,
  quantSortBy,
  quantChannel,
  quantData,
  onQuantSortChange,
  onToggleQuantPreset,
  onToggleQuantChannel,
  overseasAsset,
  overseasChannel,
  overseasData,
  onToggleOverseasTicker,
  onToggleOverseasChannel,
  dateRange,
  deepOnly,
  negativeOnly,
  reportSubFilter,
  sourceChannel,
  availableChannels,
  serverQuery,
  activeAsset,
  showCustomAssetPill,
  quickPortfolioAssets,
  filteredDocCount,
  syncClockLabel,
  onDateRangeChange,
  onDeepOnlyChange,
  onNegativeOnlyChange,
  onReportSubFilterChange,
  onSourceChannelChange,
  onClearServerQuery,
  onClearActiveAsset,
  onTriggerQuickAsset,
}: ResearchFilterPopoverProps) {
  const quantChannels = Object.entries(quantData?.channel_counts || {}).filter(
    ([ch, cnt]) => ch !== 'all' && Number(cnt) > 0,
  );
  const overseasChannels = Object.entries(overseasData?.channel_counts || {}).filter(
    ([ch, cnt]) => ch !== 'all' && Number(cnt) > 0,
  );

  return (
    <div className="rwb-res-filter-wrap" ref={filterPopoverRef}>
      <button
        type="button"
        className={`rwb-res-filter-btn${filterOpen || activeFilterCount > 0 ? ' is-active' : ''}`}
        aria-expanded={filterOpen}
        aria-haspopup="dialog"
        data-res-filter-toggle="true"
        data-tooltip="筛选时间范围、来源渠道、持仓快捷筛与历史快照"
        onClick={onToggleOpen}
      >
        <span>筛选</span>
        {activeFilterCount > 0 ? (
          <span className="rwb-res-filter-cnt">{activeFilterCount}</span>
        ) : null}
        <ShellIcon name="chevronDown" className="rwb-res-filter-caret" />
      </button>

      {filterOpen ? (
        <div
          className="rwb-res-filter-popover"
          role="dialog"
          aria-label="研究洞察筛选"
          data-res-filter-popover="true"
        >
          <div className="rwb-res-popover-head">
            <span className="rwb-res-popover-title">筛选与工具</span>
            {activeFilterCount > 0 ? (
              <button
                type="button"
                className="rwb-res-text-btn"
                onClick={onResetActiveTabFilters}
              >
                重置筛选
              </button>
            ) : null}
          </div>

          {activeTab === 'charts' ? (
            <div className="rwb-res-popover-section">
              <span className="rwb-res-popover-label">图库主题</span>
              <div className="rwb-res-popover-chips">
                {RESEARCH_CHART_PRESETS.map((topic) => {
                  const isPicked = chartQuery === topic;
                  return (
                    <button
                      key={topic}
                      type="button"
                      aria-pressed={isPicked}
                      className={`rwb-res-quick-chip${isPicked ? ' active' : ''}`}
                      data-res-chart-preset={topic}
                      onClick={() => onSelectChartPreset(topic)}
                    >
                      <span>{topic}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          ) : activeTab === 'quant' ? (
            <>
              <div className="rwb-res-popover-section">
                <span className="rwb-res-popover-label">排序</span>
                <SegmentedControl
                  label="论文排序"
                  hideLegend
                  size="sm"
                  className="rwb-res-date-seg"
                  options={RESEARCH_QUANT_SORT_OPTIONS}
                  value={quantSortBy}
                  onChange={(val) => onQuantSortChange(val as 'date' | 'citations')}
                />
              </div>
              <div className="rwb-res-popover-section">
                <span className="rwb-res-popover-label">金工主题</span>
                <div className="rwb-res-popover-chips">
                  {RESEARCH_QUANT_PRESETS.map((topic) => {
                    const isPicked = quantQuery === topic;
                    return (
                      <button
                        key={topic}
                        type="button"
                        aria-pressed={isPicked}
                        className={`rwb-res-quick-chip${isPicked ? ' active' : ''}`}
                        data-res-quant-preset={topic}
                        onClick={() => onToggleQuantPreset(topic)}
                      >
                        <span>{topic}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
              {quantChannels.length > 1 ? (
                <div className="rwb-res-popover-section">
                  <span className="rwb-res-popover-label">来源渠道</span>
                  <div className="rwb-res-popover-chips">
                    {quantChannels.map(([ch, cnt]) => {
                      const isChActive = quantChannel === ch;
                      return (
                        <button
                          key={ch}
                          type="button"
                          aria-pressed={isChActive}
                          className={`rwb-res-quick-chip is-channel${isChActive ? ' active' : ''}`}
                          onClick={() => onToggleQuantChannel(ch)}
                        >
                          <span>{RESEARCH_CHANNEL_LABELS[ch] || ch}</span>
                          <span className="rwb-res-mono rwb-res-chip-cnt">{cnt}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : null}
            </>
          ) : activeTab === 'overseas' ? (
            <>
              <div className="rwb-res-popover-section">
                <span className="rwb-res-popover-label">美股 SEC 快捷筛</span>
                <div className="rwb-res-popover-chips">
                  {RESEARCH_OVERSEAS_TICKERS.map((tk) => {
                    const isPicked = overseasAsset === tk.asset;
                    return (
                      <button
                        key={tk.asset}
                        type="button"
                        aria-pressed={isPicked}
                        className={`rwb-res-quick-chip${isPicked ? ' active' : ''}`}
                        data-res-overseas-ticker={tk.asset}
                        onClick={() => onToggleOverseasTicker(tk.asset)}
                      >
                        <span>{tk.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
              {overseasChannels.length > 1 ? (
                <div className="rwb-res-popover-section">
                  <span className="rwb-res-popover-label">来源渠道</span>
                  <div className="rwb-res-popover-chips">
                    {overseasChannels.map(([ch, cnt]) => {
                      const isChActive = overseasChannel === ch;
                      return (
                        <button
                          key={ch}
                          type="button"
                          aria-pressed={isChActive}
                          className={`rwb-res-quick-chip is-channel${isChActive ? ' active' : ''}`}
                          onClick={() => onToggleOverseasChannel(ch)}
                        >
                          <span>{RESEARCH_CHANNEL_LABELS[ch] || ch}</span>
                          <span className="rwb-res-mono rwb-res-chip-cnt">{cnt}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : null}
            </>
          ) : (
            <>
              <div className="rwb-res-popover-section">
                <span className="rwb-res-popover-label">时间范围</span>
                <SegmentedControl
                  label="时间范围"
                  hideLegend
                  size="sm"
                  className="rwb-res-date-seg"
                  options={RESEARCH_DATE_RANGE_OPTIONS}
                  value={dateRange}
                  onChange={(val) => onDateRangeChange(val as 'all' | '7d' | '30d')}
                />
              </div>

              <div className="rwb-res-popover-section">
                <span className="rwb-res-popover-label">过滤开关</span>
                <div className="rwb-res-popover-toggles">
                  <ToggleSwitch
                    className="rwb-res-deep-toggle"
                    label="仅深度"
                    checked={deepOnly}
                    onChange={(ev) => onDeepOnlyChange(ev.currentTarget.checked)}
                  />
                  <ToggleSwitch
                    className="rwb-res-deep-toggle"
                    label="只看负面"
                    checked={negativeOnly}
                    onChange={(ev) => onNegativeOnlyChange(ev.currentTarget.checked)}
                  />
                </div>
              </div>

              {activeTab === 'report' ? (
                <div className="rwb-res-popover-section">
                  <span className="rwb-res-popover-label">研报子类型</span>
                  <div
                    className="rwb-res-subfilter-group"
                    role="group"
                    aria-label="卖方研报子类型筛选"
                  >
                    {RESEARCH_REPORT_SUBFILTERS.map((sub) => {
                      const isSubActive = reportSubFilter === sub.key;
                      return (
                        <button
                          key={sub.key}
                          type="button"
                          aria-pressed={isSubActive}
                          data-res-report-subfilter={sub.key}
                          className={`rwb-res-subfilter-btn${isSubActive ? ' is-active' : ''}`}
                          onClick={() => onReportSubFilterChange(sub.key)}
                        >
                          {sub.label}
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : null}

              {availableChannels.length > 0 ? (
                <div className="rwb-res-popover-section">
                  <span className="rwb-res-popover-label">来源渠道</span>
                  <div className="rwb-res-popover-chips">
                    <button
                      type="button"
                      aria-pressed={sourceChannel === 'all'}
                      className={`rwb-res-quick-chip is-channel${sourceChannel === 'all' ? ' active' : ''}`}
                      onClick={() => onSourceChannelChange('all')}
                    >
                      <span>全部</span>
                    </button>
                    {availableChannels.map(([ch, cnt]) => {
                      const isChActive = sourceChannel === ch;
                      return (
                        <button
                          key={ch}
                          type="button"
                          aria-pressed={isChActive}
                          className={`rwb-res-quick-chip is-channel${isChActive ? ' active' : ''}`}
                          onClick={() => onSourceChannelChange(isChActive ? 'all' : ch)}
                        >
                          <span>{RESEARCH_CHANNEL_LABELS[ch] || ch}</span>
                          <span className="rwb-res-mono rwb-res-chip-cnt">{cnt}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : null}

              {quickPortfolioAssets.length > 0 || showCustomAssetPill || serverQuery ? (
                <div className="rwb-res-popover-section">
                  <span className="rwb-res-popover-label">持仓与自选快捷筛</span>
                  <div className="rwb-res-popover-chips">
                    {serverQuery ? (
                      <span className="rwb-res-active-asset-pill">
                        <span>检索：{serverQuery}</span>
                        <button
                          type="button"
                          aria-label="清除全库检索"
                          onClick={onClearServerQuery}
                        >
                          ×
                        </button>
                      </span>
                    ) : null}
                    {showCustomAssetPill ? (
                      <span className="rwb-res-active-asset-pill">
                        <span className="rwb-res-mono">{activeAsset}</span>
                        <button
                          type="button"
                          aria-label="清除标的筛选"
                          onClick={onClearActiveAsset}
                        >
                          ×
                        </button>
                      </span>
                    ) : null}
                    {quickPortfolioAssets.map((w) => {
                      const isPicked = activeAsset === w.asset;
                      return (
                        <button
                          key={w.asset}
                          type="button"
                          aria-pressed={isPicked}
                          className={`rwb-res-quick-chip${w.isHolding ? ' is-holding-chip' : ''}${isPicked ? ' active' : ''}`}
                          onClick={() => onTriggerQuickAsset(w.asset)}
                        >
                          <span>{w.isHolding ? `持仓 · ${w.name}` : w.name}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : null}
            </>
          )}

          <div className="rwb-res-popover-foot">
            <button
              type="button"
              className="rwb-res-popover-snapshot-btn"
              data-res-snapshot-toggle=""
              onClick={onOpenSnapshot}
            >
              <ShellIcon name="database" className="rwb-res-btn-ico" />
              <span>历史快照</span>
            </button>
            <span className="rwb-res-popover-meta">
              {activeTab === 'charts'
                ? `${chartCount} 张图表`
                : `${filteredDocCount} 篇${syncClockLabel ? ` · ${syncClockLabel}` : ''}`}
            </span>
          </div>
        </div>
      ) : null}
    </div>
  );
}
