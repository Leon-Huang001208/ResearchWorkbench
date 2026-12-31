import React from 'react';
import { ShellIcon } from '../icons';
import { PLAN_OUTLINE_STARTER_TEMPLATES, type PlanOutlineTemplate } from './planTypes';

export interface PlanTemplateMenuProps {
  templatesOpen: boolean;
  customTemplates: PlanOutlineTemplate[];
  saveTplOpen: boolean;
  saveTplName: string;
  saveTplInputRef: React.RefObject<HTMLInputElement | null>;
  onToggleOpen: () => void;
  onApplyTemplate: (tpl: PlanOutlineTemplate) => void;
  onDeleteTemplate: (id: string) => void;
  onOpenSaveForm: () => void;
  onCloseSaveForm: () => void;
  onSaveTplNameChange: (val: string) => void;
  onSaveCurrentTemplate: () => void;
}

export function PlanTemplateMenu({
  templatesOpen,
  customTemplates,
  saveTplOpen,
  saveTplName,
  saveTplInputRef,
  onToggleOpen,
  onApplyTemplate,
  onDeleteTemplate,
  onOpenSaveForm,
  onCloseSaveForm,
  onSaveTplNameChange,
  onSaveCurrentTemplate,
}: PlanTemplateMenuProps) {
  return (
    <div className="fg-plan-outline-tpl-anchor">
      <button
        type="button"
        className={`fg-plan-outline-head-btn${templatesOpen ? ' is-open' : ''}`}
        data-plan-outline-templates-trigger="true"
        aria-expanded={templatesOpen}
        onClick={onToggleOpen}
      >
        <ShellIcon name="bookmark" />
        <span>模板</span>
        <ShellIcon name="chevronDown" />
      </button>
      {templatesOpen && (
        <div className="fg-plan-outline-tpl-menu" data-plan-outline-templates-menu="true" role="menu">
          {customTemplates.length > 0 && (
            <div className="fg-plan-outline-tpl-group">
              <span className="fg-plan-outline-tpl-group-label">我的模板</span>
              {customTemplates.map((tpl) => (
                <div key={tpl.id} className="fg-plan-outline-tpl-row">
                  <button
                    type="button"
                    className="fg-plan-outline-tpl-apply"
                    data-plan-outline-template={tpl.id}
                    onClick={() => onApplyTemplate(tpl)}
                  >
                    <span className="fg-plan-outline-tpl-name">{tpl.name}</span>
                    <span className="fg-plan-outline-tpl-meta is-num">{tpl.items.length} 章</span>
                  </button>
                  <button
                    type="button"
                    className="fg-plan-outline-tpl-del"
                    aria-label={`删除模板 ${tpl.name}`}
                    onClick={() => onDeleteTemplate(tpl.id)}
                  >
                    <ShellIcon name="close" />
                  </button>
                </div>
              ))}
            </div>
          )}
          <div className="fg-plan-outline-tpl-group">
            <span className="fg-plan-outline-tpl-group-label">机构经典模板</span>
            {PLAN_OUTLINE_STARTER_TEMPLATES.map((tpl) => (
              <div key={tpl.id} className="fg-plan-outline-tpl-row">
                <button
                  type="button"
                  className="fg-plan-outline-tpl-apply"
                  data-plan-outline-template={tpl.id}
                  onClick={() => onApplyTemplate(tpl)}
                >
                  <span className="fg-plan-outline-tpl-name">{tpl.name}</span>
                  <span className="fg-plan-outline-tpl-meta is-num">{tpl.items.length} 章</span>
                </button>
              </div>
            ))}
          </div>
          <div className="fg-plan-outline-tpl-foot">
            {saveTplOpen ? (
              <div className="fg-plan-outline-tpl-save-form">
                <input
                  ref={saveTplInputRef}
                  type="text"
                  className="fg-plan-outline-tpl-input"
                  data-plan-outline-save-template-input="true"
                  placeholder="模板名称（如：新能源个股深度）"
                  value={saveTplName}
                  onChange={(e) => onSaveTplNameChange(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      onSaveCurrentTemplate();
                    } else if (e.key === 'Escape') {
                      e.preventDefault();
                      onCloseSaveForm();
                    }
                  }}
                />
                <button
                  type="button"
                  className="fg-plan-outline-editor-btn is-primary"
                  data-plan-outline-save-template-confirm="true"
                  disabled={!saveTplName.trim()}
                  onClick={onSaveCurrentTemplate}
                >
                  保存
                </button>
              </div>
            ) : (
              <button
                type="button"
                className="fg-plan-outline-tpl-save-trigger"
                data-plan-outline-save-template-trigger="true"
                onClick={onOpenSaveForm}
              >
                <ShellIcon name="plus" />
                <span>将当前提纲存为模板</span>
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
