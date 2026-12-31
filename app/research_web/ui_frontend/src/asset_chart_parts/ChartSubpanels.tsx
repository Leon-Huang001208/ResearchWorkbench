import React from 'react';
import { ShellIcon } from '../icons';
import type { AssetChartActions, AssetChartViewModel } from '../workspace-types';

export function ChartReadoutBar({ readout }: { readout: AssetChartViewModel['readout'] }) {
  return (
    <div className="asset-terminal-quote asset-history-readout" data-asset-history="" aria-live="off">
      {readout.mode === 'loading-kline' ? (
        <span className="asset-history-skel" role="status" aria-label="正在加载行情历史">
          <span className="rwb-skel-bar asset-skel-chip-sm" />
          <span className="rwb-skel-bar asset-skel-chip-md" />
          <span className="rwb-skel-bar asset-skel-chip-md" />
          <span className="rwb-skel-bar asset-skel-chip-sm" />
        </span>
      ) : readout.mode === 'loading-timeshare' ? (
        <span className="rwb-inline-skel-pill" role="status" aria-label="正在加载分时行情">
          <i className="rwb-skel-bar" />
        </span>
      ) : readout.mode === 'error' ? (
        <span className="asset-chart-warning">{readout.errorText}</span>
      ) : readout.mode === 'empty' ? (
        <span>{readout.emptyText}</span>
      ) : (
        <>
          {readout.dateText ? (
            <span className="asset-history-date">
              <strong>{readout.dateText}</strong>
            </span>
          ) : null}
          {readout.items.map((item) => (
            <span key={item.label} title={item.title || undefined}>
              {item.label}{' '}
              <strong className={item.tone || undefined}>{item.value}</strong>
            </span>
          ))}
          {readout.eventPill ? (
            <span className="asset-event-pill" title={readout.eventPill.tooltip}>
              {readout.eventPill.label}
            </span>
          ) : null}
          {readout.warning ? (
            <span className="asset-chart-warning">{readout.warning}</span>
          ) : null}
        </>
      )}
    </div>
  );
}

export function ChartPanelHeaders({
  panels,
  panelHeaders,
  isTimeshare,
  chartLoadingEmpty,
  onOpenReplaceModal,
  onRemovePanel,
}: {
  panels: string[];
  panelHeaders: AssetChartViewModel['panelHeaders'];
  isTimeshare: boolean;
  chartLoadingEmpty: boolean;
  onOpenReplaceModal: (panelId: string) => void;
  onRemovePanel: (panelId: string) => void;
}) {
  return (
    <div
      className="asset-panel-headers"
      data-asset-panel-headers=""
      data-panels={panels.join(',')}
      hidden={isTimeshare || chartLoadingEmpty}
    >
      {!isTimeshare && !chartLoadingEmpty
        ? panelHeaders.map((header) => (
            <div
              key={header.id}
              className={`asset-panel-header${header.active ? ' is-active' : ''}${header.compact ? ' is-compact' : ''}`}
              style={{ top: `${header.top}px` }}
              data-asset-panel={header.id}
            >
              <button
                type="button"
                className="asset-panel-name kline-btn"
                data-asset-chart-action={`indicator-replace-${header.id}`}
                aria-label={`替换 ${header.name} 副图`}
                onClick={() => onOpenReplaceModal(header.id)}
              >
                {header.title}
              </button>
              <span
                className="asset-panel-readout"
                tabIndex={0}
                data-asset-panel-readout={header.id}
              >
                {header.values.map((val, idx) => (
                  <React.Fragment key={`${header.id}-${val.label}-${idx}`}>
                    {idx > 0 ? ' ' : null}
                    <span style={{ color: val.color }}>
                      {val.label}:{val.formatted}
                    </span>
                  </React.Fragment>
                ))}
              </span>
              <span className="asset-panel-tools">
                <button
                  type="button"
                  className="kline-btn"
                  data-asset-chart-action={`panel-remove-${header.id}`}
                  aria-label={`移除 ${header.name}`}
                  title="关闭此副图"
                  onClick={() => onRemovePanel(header.id)}
                >
                  <ShellIcon name="close" className="rwb-chart-inline-icon" />
                </button>
              </span>
            </div>
          ))
        : null}
    </div>
  );
}

export function ChartPanelControls({
  vm,
  stripItems,
  resolvedActions,
  onOpenAddModal,
}: {
  vm: AssetChartViewModel;
  stripItems: string[];
  resolvedActions: Partial<AssetChartActions>;
  onOpenAddModal: () => void;
}) {
  return (
    <div className="asset-panel-controls" hidden={!vm.showPanelControls}>
      <details className="asset-panel-legacy" hidden>
        <summary>增加副图</summary>
        <div data-asset-panel-choices="">
          {vm.indicatorCatalog.map((item) => (
            <button
              key={item.id}
              type="button"
              data-asset-chart-action={`panel-add-${item.id}`}
              disabled={vm.panels.includes(item.id)}
              onClick={() => resolvedActions.addPanel?.(item.id)}
            >
              {item.name}
            </button>
          ))}
        </div>
      </details>

      <div data-asset-indicator-strip="">
        <div className="asset-indicator-strip" role="toolbar" aria-label="副图指标开关">
          {stripItems.map((id) => {
            const open = vm.panels.includes(id);
            const name = vm.indicatorCatalog.find((item) => item.id === id)?.name || id;
            return (
              <button
                key={id}
                type="button"
                className={`kline-btn${open ? ' active' : ''}`}
                data-asset-chart-action={`panel-toggle-${id}`}
                aria-pressed={open}
                title={open ? `点击关闭 ${name} 副图` : `点击打开 ${name} 副图`}
                onClick={() => resolvedActions.togglePanel?.(id)}
              >
                {name}
              </button>
            );
          })}
          <button
            type="button"
            className="kline-btn"
            data-asset-chart-action="indicator-add"
            aria-label="增加副图与管理指标"
            title="增加副图与管理指标"
            onClick={onOpenAddModal}
          >
            <ShellIcon name="plus" className="rwb-chart-inline-icon" />
          </button>
          {vm.presets.length > 0 ? (
            <>
              <span className="asset-ind-strip-sep" aria-hidden="true" />
              <div className="asset-ind-preset-quick" role="group" aria-label="快捷切换配置方案">
                <button
                  type="button"
                  className={`kline-btn asset-ind-preset-pill${vm.activePresetId === 'default' ? ' is-active' : ''}`}
                  data-asset-chart-action="indicator-preset-default"
                  aria-pressed={vm.activePresetId === 'default'}
                  title="默认方案：成交量 / MACD"
                  onClick={() => resolvedActions.applyPreset?.('default')}
                >
                  默认
                </button>
                {vm.presets.map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    className={`kline-btn asset-ind-preset-pill${vm.activePresetId === preset.id ? ' is-active' : ''}`}
                    data-asset-chart-action={`indicator-preset-${preset.id}`}
                    aria-pressed={vm.activePresetId === preset.id}
                    title={`${preset.name}：${preset.panelsText}`}
                    onClick={() => resolvedActions.applyPreset?.(preset.id)}
                  >
                    {preset.name}
                  </button>
                ))}
              </div>
            </>
          ) : null}
        </div>
      </div>

      <span className="asset-range-summary" data-asset-range-summary="">
        {vm.rangeSummary}
      </span>
    </div>
  );
}
