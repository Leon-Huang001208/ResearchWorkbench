import React from 'react';
import { Button } from '../components';
import { cleanHarnessDisplayName, ProviderIcon, ShellIcon } from '../icons';
import type { CollaborationWorkerSelection } from '../fingpt-m2-types';
import type { FinGPTWorkspaceProps } from '../workspace-types';

type PickerProvider = NonNullable<FinGPTWorkspaceProps['harnessPickerData']>['providers'][number];
type PickerActive = NonNullable<FinGPTWorkspaceProps['harnessPickerData']>['active'];

export function FinGPTAsOfPopover({
  value,
  onPick,
  onClose,
}: {
  value: string;
  onPick: (nextDate: string) => void;
  onClose: () => void;
}) {
  return (
    <div className="fg-asof-popover" role="dialog" aria-label="设定研究时点" data-asof-popover="true">
      <div className="fg-asof-popover-row">
        <ShellIcon name="calendar" />
        <span>研究截止时点 (as_of)</span>
        <input
          type="date"
          className="rwb-input fg-asof-input"
          aria-label="研究时点日期"
          value={value}
          onChange={(e) => onPick(e.target.value)}
        />
        {value && (
          <Button size="sm" variant="ghost" onClick={() => onPick('')}>
            清除
          </Button>
        )}
        <Button size="sm" variant="ghost" aria-label="关闭时点选择" onClick={onClose}>
          <ShellIcon name="close" />
        </Button>
      </div>
    </div>
  );
}

export function FinGPTCollabPopover({
  activeLead,
  readyProviders,
  historyLoading,
  collabEnabled,
  collabWorkers,
  activeCollabWorkers,
  collabModelMenuId,
  onToggleModelMenu,
  onToggleWorker,
  onUpdateWorkerModel,
  onClearWorkers,
  onClose,
}: {
  activeLead?: PickerActive | null;
  readyProviders: PickerProvider[];
  historyLoading: boolean;
  collabEnabled: boolean;
  collabWorkers: CollaborationWorkerSelection[];
  activeCollabWorkers: CollaborationWorkerSelection[];
  collabModelMenuId: string;
  onToggleModelMenu: (provId: string) => void;
  onToggleWorker: (prov: PickerProvider) => void;
  onUpdateWorkerModel: (harnessId: string, modelId: string) => void;
  onClearWorkers: () => void;
  onClose: () => void;
}) {
  return (
    <div className="fg-collab-popover" role="dialog" aria-label="多底座协同配置" data-collab-popover="true">
      <div className="fg-collab-popover-head">
        <div className="fg-collab-popover-title">
          <ShellIcon name="network" />
          <strong>多底座协同</strong>
          <span className={`fg-collab-popover-count is-num${activeCollabWorkers.length > 0 ? ' is-active' : ''}`}>
            {activeCollabWorkers.length}/2
          </span>
        </div>
        <div className="fg-collab-popover-controls">
          {activeCollabWorkers.length > 0 && (
            <button type="button" className="fg-collab-clear-link" onClick={onClearWorkers}>
              清空
            </button>
          )}
          <button type="button" className="fg-collab-close-btn" aria-label="关闭多底座协同设置" onClick={onClose}>
            <ShellIcon name="close" />
          </button>
        </div>
      </div>
      {activeLead?.harnessId && (
        <div className="fg-collab-lead-bar" data-collab-lead-bar="true">
          <span className="fg-collab-lead-label">主底座</span>
          <span className="fg-collab-lead-info">
            <ProviderIcon id={activeLead.harnessId} size={13} className="ui-icon fg-collab-lead-icon" />
            <span className="fg-collab-lead-model">
              {activeLead.modelLabel || activeLead.modelId || cleanHarnessDisplayName(activeLead.harnessName || activeLead.harnessId)}
            </span>
          </span>
          <span className="fg-collab-lead-role">拆解与汇总</span>
        </div>
      )}
      {readyProviders.length === 0 ? (
        historyLoading ? (
          <p className="fg-collab-popover-empty">正在读取可用底座…</p>
        ) : (
          <p className="fg-collab-popover-empty">
            暂无已就绪的外部 Agent，请前往 <a href="#/settings/agents">外部 Agent 设置</a> 配置。
          </p>
        )
      ) : (
        <div className="fg-collab-worker-list" role="group" aria-label="选择协作者底座">
          {readyProviders.map((prov) => {
            const selectedWorker = collabWorkers.find((w) => w.harnessId === prov.id);
            const checked = Boolean(collabEnabled && selectedWorker);
            const atLimit = !checked && activeCollabWorkers.length >= 2;
            const cleanName = cleanHarnessDisplayName(prov.name) || prov.id;
            const isLead = activeLead?.harnessId === prov.id;
            const provModels = Array.isArray(prov.models) ? prov.models : [];
            const activeModelId = selectedWorker?.model || prov.defaultModel || provModels[0]?.id || '';
            const activeModelLabel = provModels.find((m) => m.id === activeModelId)?.label || activeModelId || '默认模型';
            const modelMenuOpen = checked && provModels.length > 1 && collabModelMenuId === prov.id;
            return (
              <div
                key={prov.id}
                className={`fg-collab-worker-group${checked ? ' is-active' : ''}${atLimit ? ' is-dimmed' : ''}`}
              >
                <div className="fg-collab-worker-item">
                  <button
                    type="button"
                    role="checkbox"
                    aria-checked={checked}
                    className={`fg-collab-worker-row${checked ? ' is-active' : ''}`}
                    data-collab-worker-option={prov.id}
                    data-selected={checked ? 'true' : undefined}
                    onClick={() => {
                      if (checked && collabModelMenuId === prov.id) onToggleModelMenu('');
                      onToggleWorker(prov);
                    }}
                  >
                    <ProviderIcon id={prov.id} size={16} className="fg-collab-worker-icon" />
                    <span className="fg-collab-worker-name-line">
                      <span className="fg-collab-worker-name">{cleanName}</span>
                      {isLead && <span className="fg-collab-lead-tag">主底座</span>}
                    </span>
                  </button>
                  {checked && provModels.length > 1 ? (
                    <button
                      type="button"
                      className={`fg-collab-model-trigger${modelMenuOpen ? ' is-open' : ''}`}
                      data-collab-worker-model={prov.id}
                      aria-expanded={modelMenuOpen}
                      aria-label={`${cleanName} 切换模型`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onToggleModelMenu(collabModelMenuId === prov.id ? '' : prov.id);
                      }}
                    >
                      <span className="fg-collab-model-trigger-label">{activeModelLabel}</span>
                      <ShellIcon name="chevronDown" className="ui-icon fg-collab-model-chevron" />
                    </button>
                  ) : (
                    <span className="fg-collab-worker-model-hint">{activeModelLabel}</span>
                  )}
                </div>
                {modelMenuOpen && (
                  <div className="fg-collab-model-drawer" role="listbox" aria-label={`${cleanName} 模型列表`}>
                    {provModels.map((m) => {
                      const isCurModel = m.id === activeModelId;
                      return (
                        <button
                          key={m.id}
                          type="button"
                          role="option"
                          aria-selected={isCurModel}
                          className={`fg-collab-model-opt${isCurModel ? ' is-current' : ''}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            onUpdateWorkerModel(prov.id, m.id);
                          }}
                        >
                          <span>{m.label || m.id}</span>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
