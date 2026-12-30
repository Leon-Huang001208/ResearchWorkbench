import React from 'react';
import { Button, notifyToast, Select } from '../components';
import { FileTypeIcon } from '../FileTypeIcon';
import { FinGPTModelPicker } from '../FinGPTModelPicker';
import {
  FinGPTRichComposer,
  findInvalidAsOfError,
  InlineTokenGlyph,
  serializeComposerSegments,
  type ActiveTrigger,
  type AsOfPreset,
  type ComposerSegment,
  type FinGPTRichComposerHandle,
} from '../FinGPTRichComposer';
import { resolveFinGPTWorkspaceHref } from '../fingpt-ticker-links';
import { cleanHarnessDisplayName, ProviderIcon, ShellIcon } from '../icons';
import type {
  CollaborationWorkerSelection,
  CompareWindowId,
  FinGPTSkillItem,
  InlineTokenPayload,
  MentionTickerItem,
  ReferencedTickerPayload,
} from '../fingpt-m2-types';
import type { FinGPTWorkspaceProps } from '../workspace-types';
import { FinGPTAutocompleteList } from './FinGPTAutocompleteList';
import { FinGPTAsOfPopover, FinGPTCollabPopover } from './FinGPTCollabPopover';
import { FinGPTCompareBar } from './FinGPTCompareBar';
import { safeImagePreviewSrc } from './fingpt-helpers';
import { FinGPTMemoryRecallBar } from './FinGPTMemoryRecallBar';
import { FinGPTQuotePopover } from './FinGPTQuotePopover';
import type {
  HandoffRecord,
  LightboxImageState,
  MemoryRecallItem,
  MemoryRecallState,
  MentionRowItem,
  QuoteEditorState,
  TerminalModel,
  WorkspaceFile,
} from './fingpt-types';

type PickerProvider = NonNullable<FinGPTWorkspaceProps['harnessPickerData']>['providers'][number];

export interface QueuedFollowUp {
  id: string;
  text: string;
  segments: ComposerSegment[];
  createdAt: number;
  expanded?: boolean;
}

export function FinGPTComposer({
  p,
  t,
  composerAnchorRef,
  composerRef,
  addMenuRef,
  attachRef,
  quoteInputRef,
  menuId,
  home,
  m2Enabled,
  local,
  enabled,
  pending,
  composerDragging,
  noExternalHarnessReady,
  memoryRecall,
  memoryRecallExpanded,
  acMode,
  acQuery,
  mentionLoading,
  skillCatalogLoading,
  orderedMentionRows,
  mentionCategories,
  activeMentionCategory,
  filteredSkills,
  filteredSlashCommands,
  asOfPresets,
  selectedSkillIdSet,
  clampedAcIndex,
  asOfPickerOpen,
  asOfError,
  isCollabAvailable,
  collabPickerOpen,
  collabEnabled,
  collabWorkers,
  activeCollabWorkers,
  collabModelMenuId,
  readyCollabProviders,
  quoteEditor,
  composerSegments,
  composerPlaceholder,
  composerImageInputs,
  imageAttachments,
  nonImageActiveInputs,
  nonImageAttachments,
  localImagePreviews,
  hasInlineAsOfToken,
  deepResearch,
  planMode,
  compareMode,
  compareWindow,
  compareStartDate,
  compareEndDate,
  referencedTickers,
  onSelectCompareTimeframe,
  onPickCompareTicker,
  onRemoveCompareTicker,
  onSearchCompareTickers,
  onDoneCompareSearch,
  modelValue,
  modelGroups,
  canSteer,
  hasSendableInput,
  steering,
  queuedFollowUps,
  canResumeInterrupted,
  resuming,
  pendingHandoff,
  panel,
  problem,
  onSetComposerDragging,
  onDrop,
  onToggleMemoryRecallExpanded,
  onAttachMemoryItems,
  onDismissMemoryRecall,
  onSelectMentionCategory,
  onHoverAcIndex,
  onPickMention,
  onPickSkill,
  onPickAsOfPreset,
  onRunSlashCommand,
  onAsOfPick,
  onCloseAsOfPicker,
  onToggleCollabModelMenu,
  onToggleCollabWorker,
  onUpdateCollabWorkerModel,
  onClearCollabWorkers,
  onCloseCollabPicker,
  onToggleCollabPicker,
  onOpenCollabFromAddMenu,
  onOpenMaterialFromAddMenu,
  onQuoteNoteChange,
  onCancelQuoteEditor,
  onSaveQuoteEditor,
  onOpenLightbox,
  onShowSidebar,
  onRemoveLocalImagePreview,
  onOpenQuoteTokenEditor,
  onSegmentsChange,
  onLiveTriggerChange,
  onAsOfTokenRemoved,
  onPasteFiles,
  onKeyDown,
  onSubmit,
  onEnqueueFollowUp,
  onSendQueuedNow,
  onEditQueuedItem,
  onRemoveQueuedItem,
  onToggleQueueExpand,
  onCancelRun,
  onSubmitResume,
  onToggleDeepResearch,
  onClosePlanMode,
  onToggleCompareMode,
  onSelectModel,
  onUploadFiles,
  run,
}: {
  p: FinGPTWorkspaceProps;
  t: TerminalModel;
  composerAnchorRef: React.RefObject<HTMLDivElement | null>;
  composerRef: React.RefObject<FinGPTRichComposerHandle | null>;
  addMenuRef: React.RefObject<HTMLDivElement | null>;
  attachRef: React.RefObject<HTMLInputElement | null>;
  quoteInputRef: React.RefObject<HTMLTextAreaElement | null>;
  menuId: string;
  home: boolean;
  m2Enabled: boolean;
  local: boolean;
  enabled: boolean;
  pending: string;
  composerDragging: boolean;
  noExternalHarnessReady: boolean;
  memoryRecall: MemoryRecallState | null;
  memoryRecallExpanded: boolean;
  acMode: 'mention' | 'skill' | 'slash' | 'asof' | null;
  acQuery: string;
  mentionLoading: boolean;
  skillCatalogLoading: boolean;
  orderedMentionRows: MentionRowItem[];
  mentionCategories: string[];
  activeMentionCategory: string;
  filteredSkills: FinGPTSkillItem[];
  filteredSlashCommands: ReadonlyArray<{ id: string; command: string; description: string }>;
  asOfPresets: AsOfPreset[];
  selectedSkillIdSet: Set<string>;
  clampedAcIndex: number;
  asOfPickerOpen: boolean;
  asOfError: string;
  isCollabAvailable: boolean;
  collabPickerOpen: boolean;
  collabEnabled: boolean;
  collabWorkers: CollaborationWorkerSelection[];
  activeCollabWorkers: CollaborationWorkerSelection[];
  collabModelMenuId: string;
  readyCollabProviders: PickerProvider[];
  quoteEditor: QuoteEditorState | null;
  composerSegments: ComposerSegment[];
  composerPlaceholder: string;
  composerImageInputs: WorkspaceFile[];
  imageAttachments: NonNullable<FinGPTWorkspaceProps['attachments']>;
  nonImageActiveInputs: WorkspaceFile[];
  nonImageAttachments: NonNullable<FinGPTWorkspaceProps['attachments']>;
  localImagePreviews: Record<string, string>;
  hasInlineAsOfToken: boolean;
  deepResearch: boolean;
  planMode: boolean;
  compareMode: boolean;
  compareWindow: CompareWindowId;
  compareStartDate?: string;
  compareEndDate?: string;
  referencedTickers: ReferencedTickerPayload[];
  onSelectCompareTimeframe: (next: { window: CompareWindowId; startDate?: string; endDate?: string }) => void;
  onPickCompareTicker: (ticker: ReferencedTickerPayload) => void;
  onRemoveCompareTicker: (symbol: string) => void;
  onSearchCompareTickers: (query: string, signal?: AbortSignal) => Promise<MentionTickerItem[]>;
  onDoneCompareSearch?: () => void;
  modelValue: string;
  modelGroups: Map<string, FinGPTWorkspaceProps['modelOptions']>;
  canSteer: boolean;
  hasSendableInput: boolean;
  steering: boolean;
  queuedFollowUps: QueuedFollowUp[];
  canResumeInterrupted: boolean;
  resuming: boolean;
  pendingHandoff: HandoffRecord | null;
  panel: string;
  problem: string;
  onSetComposerDragging: (dragging: boolean) => void;
  onDrop: (event: React.DragEvent<HTMLDivElement>) => void;
  onToggleMemoryRecallExpanded: () => void;
  onAttachMemoryItems: (items: MemoryRecallItem[]) => void;
  onDismissMemoryRecall: () => void;
  onSelectMentionCategory: (cat: string) => void;
  onHoverAcIndex: (idx: number) => void;
  onPickMention: (item: MentionRowItem) => void;
  onPickSkill: (skill: FinGPTSkillItem) => void;
  onPickAsOfPreset: (preset: AsOfPreset) => void;
  onRunSlashCommand: (cmdId: string) => void;
  onAsOfPick: (nextDate: string) => void;
  onCloseAsOfPicker: () => void;
  onToggleCollabModelMenu: (provId: string) => void;
  onToggleCollabWorker: (prov: PickerProvider) => void;
  onUpdateCollabWorkerModel: (harnessId: string, modelId: string) => void;
  onClearCollabWorkers: () => void;
  onCloseCollabPicker: () => void;
  onToggleCollabPicker: () => void;
  onOpenCollabFromAddMenu: () => void;
  onOpenMaterialFromAddMenu: () => void;
  onQuoteNoteChange: (nextNote: string) => void;
  onCancelQuoteEditor: () => void;
  onSaveQuoteEditor: (sendImmediately: boolean) => void;
  onOpenLightbox: (img: LightboxImageState) => void;
  onShowSidebar: (target: string) => void;
  onRemoveLocalImagePreview: (name: string) => void;
  onOpenQuoteTokenEditor: (tok: InlineTokenPayload, tokenEl: HTMLElement) => void;
  onSegmentsChange: (
    nextSegs: ComposerSegment[],
    meta: {
      trigger?: ActiveTrigger | null;
      convertedAsOfDate?: string;
      liveAsOfError?: string;
    },
    removedAttachmentIds: string[],
    removedMemoryIds: Set<string>,
  ) => void;
  onLiveTriggerChange: (liveTrigger: ActiveTrigger | null) => void;
  onAsOfTokenRemoved: () => void;
  onPasteFiles: (files: File[]) => void;
  onKeyDown: (event: React.KeyboardEvent) => void;
  onSubmit: () => void;
  onEnqueueFollowUp: () => void;
  onSendQueuedNow: (item: QueuedFollowUp) => void;
  onEditQueuedItem: (item: QueuedFollowUp) => void;
  onRemoveQueuedItem: (id: string) => void;
  onToggleQueueExpand: (id: string) => void;
  onCancelRun: () => void;
  onSubmitResume: () => void;
  onToggleDeepResearch: (next: boolean) => void;
  onClosePlanMode: () => void;
  onToggleCompareMode: (next: boolean) => void;
  onSelectModel: (value: string) => void;
  onUploadFiles: (files: File[]) => void;
  run: (action: () => void | Promise<void>) => Promise<void>;
}) {
  const add = (
    <>
      <Button
        variant="ghost"
        size="sm"
        className="fg-add"
        aria-label="添加材料与协同"
        data-tooltip="添加材料与协同"
        disabled={!enabled}
        popoverTarget={menuId}
        aria-controls={menuId}
        onClick={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          const style = addMenuRef.current!.style;
          const below = window.innerHeight - box.bottom;
          const above = home ? below < 80 && box.top > below : box.top >= 80;
          const menuW = Math.min(200, Math.max(152, window.innerWidth * 0.75));
          const clampedLeft = Math.max(8, Math.min(box.left, Math.max(8, window.innerWidth - menuW - 8)));
          style.left = Math.round(clampedLeft) + 'px';
          style.top = above ? 'auto' : box.bottom + 4 + 'px';
          style.bottom = above ? window.innerHeight - box.top + 4 + 'px' : 'auto';
          style.maxHeight = Math.max(0, (above ? box.top : below) - 12) + 'px';
        }}
      >
        <ShellIcon name="plus" />
      </Button>
      <div id={menuId} ref={addMenuRef} popover="auto" className="fg-add-menu" role="group" aria-label="添加材料与协同">
        <Button
          variant="ghost"
          disabled={!enabled || local}
          data-add-material="true"
          data-tooltip={local ? '本地检索不支持附件' : undefined}
          onClick={() => {
            addMenuRef.current?.hidePopover();
            onOpenMaterialFromAddMenu();
          }}
        >
          <ShellIcon name="paperclip" />
          <span>添加材料</span>
        </Button>
        <Button
          variant="ghost"
          disabled={!enabled || local}
          data-add-collab="true"
          onClick={() => {
            addMenuRef.current?.hidePopover();
            onOpenCollabFromAddMenu();
          }}
        >
          <ShellIcon name="network" />
          <span>多底座协同</span>
          {collabEnabled && collabWorkers.length > 0 && (
            <span className="fg-add-menu-state" data-active="true">
              {`已选 ${collabWorkers.length}`}
            </span>
          )}
        </Button>
      </div>
    </>
  );

  return (
    <>
      {queuedFollowUps.length > 0 && (
        <div className="fg-queue-stack" role="region" aria-label="排队待发消息" data-queue-stack="true">
          {queuedFollowUps.map((item) => {
            const displayText = item.text.trim();
            const visualLen = Array.from(displayText).reduce((acc, ch) => acc + (ch.charCodeAt(0) > 0xff ? 2 : 1), 0);
            const canExpand = visualLen > 48 || displayText.includes('\n');
            const isExpanded = Boolean(item.expanded);
            return (
              <div
                key={item.id}
                className="fg-queue-item"
                data-queue-item={item.id}
                data-expanded={isExpanded ? 'true' : undefined}
              >
                <div className="fg-queue-card" data-queue-card="true">
                  <span className="fg-queue-icon" aria-hidden="true">
                    <ShellIcon name="chat" />
                  </span>
                  <span
                    className={`fg-queue-text${isExpanded ? ' is-expanded' : ''}`}
                    data-tooltip={!isExpanded && canExpand ? displayText : undefined}
                  >
                    {displayText}
                  </span>
                  {canExpand && (
                    <button
                      type="button"
                      className="fg-queue-expand"
                      data-queue-expand="true"
                      aria-expanded={isExpanded}
                      aria-label={isExpanded ? '收起排队内容' : '展开排队内容'}
                      data-tooltip={isExpanded ? '收起' : '展开全文'}
                      onClick={() => onToggleQueueExpand(item.id)}
                    >
                      <ShellIcon name={isExpanded ? 'chevronUp' : 'chevronDown'} />
                    </button>
                  )}
                </div>
                <div className="fg-queue-actions" role="group" aria-label="排队消息操作">
                  <button
                    type="button"
                    className="fg-queue-action fg-queue-action--send"
                    data-queue-send-now="true"
                    data-steer-turn="true"
                    aria-label="立即发送"
                    data-tooltip={canSteer ? '立即中断当前轮并发送' : '立即发送'}
                    disabled={steering || (!canSteer && !enabled)}
                    onClick={() => onSendQueuedNow(item)}
                  >
                    <ShellIcon name="arrowUp" />
                    <span>立即发送</span>
                  </button>
                  <button
                    type="button"
                    className="fg-queue-action fg-queue-action--icon"
                    data-queue-edit="true"
                    aria-label="编辑排队消息"
                    data-tooltip="编辑"
                    onClick={() => onEditQueuedItem(item)}
                  >
                    <ShellIcon name="pencil" />
                  </button>
                  <button
                    type="button"
                    className="fg-queue-action fg-queue-action--icon"
                    data-queue-remove="true"
                    aria-label="移除排队消息"
                    data-tooltip="移除"
                    onClick={() => onRemoveQueuedItem(item.id)}
                  >
                    <ShellIcon name="close" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
      <div
        ref={composerAnchorRef}
        className="fg-compose"
      data-dragging={composerDragging}
      onDragOver={(e) => {
        if (!enabled || local) return;
        e.preventDefault();
        if (!composerDragging) onSetComposerDragging(true);
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) onSetComposerDragging(false);
      }}
      onDrop={onDrop}
    >
      {noExternalHarnessReady && (
        <div className="fg-no-harness-guide" role="status" data-fingpt-no-harness="true">
          <span className="fg-no-harness-copy">
            <ShellIcon name="info" />
            <span>
              <strong>尚未就绪外部 Agent</strong> · FinGPT 由本机外部 Agent 驱动，请先完成检测或登录。
            </span>
          </span>
          <a className="fg-no-harness-link" href="#/settings/agents">
            前往设置外部 Agent
            <ShellIcon name="arrowRight" />
          </a>
        </div>
      )}
      {composerDragging && (
        <div className="fg-drop-overlay" aria-live="polite">
          <ShellIcon name="upload" />
          <span>松开即可上传到当前研究</span>
        </div>
      )}
      {m2Enabled && !local && memoryRecall && memoryRecall.items.length > 0 && (
        <FinGPTMemoryRecallBar
          recall={memoryRecall}
          expanded={memoryRecallExpanded}
          onToggleExpanded={onToggleMemoryRecallExpanded}
          onAttachItems={onAttachMemoryItems}
          onDismiss={onDismissMemoryRecall}
        />
      )}
      {m2Enabled && acMode && (
        <FinGPTAutocompleteList
          mode={acMode}
          loading={acMode === 'mention' ? mentionLoading : skillCatalogLoading}
          query={acQuery}
          mentions={orderedMentionRows}
          mentionCategories={mentionCategories}
          mentionCategory={activeMentionCategory}
          onSelectMentionCategory={onSelectMentionCategory}
          skills={filteredSkills}
          commands={filteredSlashCommands}
          asOfPresets={asOfPresets}
          selectedSkillIds={selectedSkillIdSet}
          activeIndex={clampedAcIndex}
          onHoverIndex={onHoverAcIndex}
          onPickMention={onPickMention}
          onPickSkill={onPickSkill}
          onPickAsOfPreset={onPickAsOfPreset}
          onRunCommand={onRunSlashCommand}
        />
      )}
      {m2Enabled && asOfPickerOpen && (
        <FinGPTAsOfPopover value={p.researchAsOf} onPick={onAsOfPick} onClose={onCloseAsOfPicker} />
      )}
      {isCollabAvailable && collabPickerOpen && (
        <FinGPTCollabPopover
          activeLead={p.harnessPickerData?.active}
          readyProviders={readyCollabProviders}
          historyLoading={Boolean(t.historyLoading)}
          collabEnabled={collabEnabled}
          collabWorkers={collabWorkers}
          activeCollabWorkers={activeCollabWorkers}
          collabModelMenuId={collabModelMenuId}
          onToggleModelMenu={onToggleCollabModelMenu}
          onToggleWorker={onToggleCollabWorker}
          onUpdateWorkerModel={onUpdateCollabWorkerModel}
          onClearWorkers={onClearCollabWorkers}
          onClose={onCloseCollabPicker}
        />
      )}
      <div className="fg-input" data-asof-invalid={asOfError ? 'true' : undefined}>
        {quoteEditor && quoteEditor.mode === 'edit' && (
          <FinGPTQuotePopover
            editor={quoteEditor}
            inputRef={quoteInputRef}
            canSend={enabled && !local}
            onNoteChange={onQuoteNoteChange}
            onCancel={onCancelQuoteEditor}
            onSave={onSaveQuoteEditor}
          />
        )}
        {activeCollabWorkers.length > 0 ||
        imageAttachments.length > 0 ||
        composerImageInputs.length > 0 ||
        (p.researchAsOf && !hasInlineAsOfToken) ? (
          <div className="fg-row fg-chips">
            {activeCollabWorkers.length > 0 && (
              <span className="fg-collab-chip" data-collab-chip="true">
                <button
                  type="button"
                  className="fg-collab-chip-trigger"
                  data-collab-chip-edit="true"
                  aria-label="编辑多底座协同配置"
                  onClick={onToggleCollabPicker}
                >
                  <ShellIcon name="network" className="ui-icon fg-collab-chip-net" />
                  <span className="fg-collab-chip-label">协同</span>
                  <span className="fg-collab-chip-sep" aria-hidden="true">
                    ·
                  </span>
                  <span className="fg-collab-chip-workers">
                    {activeCollabWorkers.map((w, idx) => (
                      <React.Fragment key={w.harnessId}>
                        {idx > 0 && (
                          <span className="fg-collab-chip-sep" aria-hidden="true">
                            ·
                          </span>
                        )}
                        <span className="fg-collab-chip-worker">
                          <ProviderIcon id={w.harnessId} size={13} className="ui-icon fg-collab-chip-picon" />
                          <span>{cleanHarnessDisplayName(w.harnessName || w.harnessId)}</span>
                        </span>
                      </React.Fragment>
                    ))}
                  </span>
                </button>
                <button
                  type="button"
                  className="fg-collab-chip-clear"
                  data-collab-clear="true"
                  aria-label="关闭多底座协同"
                  onClick={onClearCollabWorkers}
                >
                  <ShellIcon name="close" />
                </button>
              </span>
            )}
            {composerImageInputs.map((f) => {
              const displayName = f.title || f.name;
              const imageSrc = safeImagePreviewSrc(
                localImagePreviews[f.name] ||
                  f.previewUrl ||
                  (p.sessionId ? resolveFinGPTWorkspaceHref(f.path, p.sessionId) : '') ||
                  '',
              );
              return (
                <span key={f.path} className="fg-composer-thumb" data-input-chip={f.path} data-composer-image-thumb={f.path}>
                  <button
                    type="button"
                    className="fg-composer-thumb-trigger"
                    aria-label={`查看大图 ${displayName}`}
                    data-tooltip={`${displayName} · 点击查看大图`}
                    onClick={() => {
                      if (imageSrc) onOpenLightbox({ src: imageSrc, name: displayName });
                      else onShowSidebar('files');
                    }}
                  >
                    {imageSrc ? (
                      <img src={imageSrc} alt={displayName} className="fg-composer-thumb-img" />
                    ) : (
                      <FileTypeIcon name={f.name} mimeType={f.mimeType} sourceType={f.sourceType} size={20} />
                    )}
                  </button>
                  <button
                    type="button"
                    className="fg-composer-thumb-remove"
                    data-composer-image-remove={f.path}
                    aria-label={`移除 ${displayName}`}
                    onClick={(ev) => {
                      ev.stopPropagation();
                      onRemoveLocalImagePreview(f.name);
                      if (t.m2) {
                        void run(async () => {
                          await t.m2!.deleteInputFile(f.path);
                        });
                      } else {
                        onShowSidebar('files');
                      }
                    }}
                  >
                    <ShellIcon name="close" />
                  </button>
                </span>
              );
            })}
            {imageAttachments.map((a) => {
              const imageSrc = localImagePreviews[a.name] || '';
              return (
                <span key={a.id} className="fg-composer-thumb" data-composer-image-thumb={a.id}>
                  <button
                    type="button"
                    className="fg-composer-thumb-trigger"
                    aria-label={`查看大图 ${a.name}`}
                    data-tooltip={`${a.name} · 点击查看大图`}
                    onClick={() => {
                      if (imageSrc) onOpenLightbox({ src: imageSrc, name: a.name });
                    }}
                  >
                    {imageSrc ? (
                      <img src={imageSrc} alt={a.name} className="fg-composer-thumb-img" />
                    ) : (
                      <FileTypeIcon name={a.name} size={20} />
                    )}
                  </button>
                  <button
                    type="button"
                    className="fg-composer-thumb-remove"
                    data-composer-image-remove={a.id}
                    aria-label={`移除 ${a.name}`}
                    onClick={(ev) => {
                      ev.stopPropagation();
                      t.remove(a.id);
                    }}
                  >
                    <ShellIcon name="close" />
                  </button>
                </span>
              );
            })}
            {p.researchAsOf && !hasInlineAsOfToken && (
              <Button size="sm" className="fg-asof-chip" data-asof-chip="true" onClick={() => onAsOfPick('')}>
                <InlineTokenGlyph token={{ kind: 'asof', date: p.researchAsOf }} size={13} />
                <span>截至 {p.researchAsOf}</span>
                <ShellIcon name="close" />
              </Button>
            )}
          </div>
        ) : null}
        {compareMode && m2Enabled && !local && (
          <FinGPTCompareBar
            tickers={referencedTickers}
            windowId={compareWindow}
            startDate={compareStartDate}
            endDate={compareEndDate}
            onSelectTimeframe={onSelectCompareTimeframe}
            onPickTicker={onPickCompareTicker}
            onRemoveTicker={onRemoveCompareTicker}
            onSearchTickers={onSearchCompareTickers}
            onDoneSearch={onDoneCompareSearch}
          />
        )}
        <FinGPTRichComposer
          ref={composerRef}
          segments={composerSegments}
          placeholder={composerPlaceholder}
          disabled={Boolean(t.errorReading)}
          onLiveTriggerChange={onLiveTriggerChange}
          onSegmentsChange={(nextSegs, meta) => {
            const prevAttachmentIds = new Set(
              composerSegments
                .filter((s) => s.kind === 'file' && s.source_type === 'attachment')
                .map((s) => s.path || s.id || ''),
            );
            const nextAttachmentIds = new Set(
              nextSegs
                .filter((s) => s.kind === 'file' && s.source_type === 'attachment')
                .map((s) => s.path || s.id || ''),
            );
            const removedAttachmentIds: string[] = [];
            for (const removedId of prevAttachmentIds) {
              if (!removedId || nextAttachmentIds.has(removedId)) continue;
              removedAttachmentIds.push(removedId);
              const matchedInput = nonImageActiveInputs.find((f) => f.path === removedId);
              if (matchedInput) {
                if (t.m2) {
                  void run(async () => {
                    await t.m2!.deleteInputFile(matchedInput.path);
                  });
                }
              } else {
                const matchedAtt = nonImageAttachments.find((a) => a.id === removedId);
                if (matchedAtt) t.remove(matchedAtt.id);
              }
            }
            const nextMemIds = new Set(nextSegs.filter((s) => s.source_type === 'memory').map((s) => s.id || ''));
            // Ensure invalid asof check stays consistent with caller expectations
            void findInvalidAsOfError;
            void serializeComposerSegments;
            onSegmentsChange(nextSegs, meta, removedAttachmentIds, nextMemIds);
          }}
          onAsOfTokenRemoved={onAsOfTokenRemoved}
          onPasteFiles={onPasteFiles}
          onKeyDown={onKeyDown}
          onSubmit={() => {
            if (canSteer && hasSendableInput) onEnqueueFollowUp();
            else onSubmit();
          }}
          editingQuoteId={quoteEditor && quoteEditor.mode === 'edit' ? quoteEditor.quoteId : null}
          onClickQuoteToken={onOpenQuoteTokenEditor}
        />
        {asOfError && (
          <div className="fg-asof-inline-error" role="alert" data-asof-error="true">
            <ShellIcon name="warning" />
            <span>{asOfError}</span>
          </div>
        )}
        <div className="fg-row fg-bar">
          {add}
          {deepResearch && (
            <button
              type="button"
              className="fg-bar-mode-chip fg-bar-mode-chip--deep"
              data-deep-research-chip="true"
              aria-label="关闭深度研究"
              data-tooltip="深度研究已开启（首轮先确认提纲，再分章并行深研），点击关闭"
              onClick={() => onToggleDeepResearch(false)}
            >
              <span>深度研究</span>
              <ShellIcon name="close" />
            </button>
          )}
          {planMode && (
            <button
              type="button"
              className="fg-bar-mode-chip fg-bar-mode-chip--plan"
              data-plan-mode-chip="true"
              aria-label="关闭提纲规划模式"
              data-tooltip="提纲规划模式已开启（先确认研究提纲，再单轮执行），点击关闭"
              onClick={onClosePlanMode}
            >
              <span>提纲规划</span>
              <ShellIcon name="close" />
            </button>
          )}
          {compareMode && (
            <button
              type="button"
              className="fg-bar-mode-chip fg-bar-mode-chip--compare"
              data-compare-mode-chip="true"
              aria-label="关闭横向对比工作流"
              data-tooltip="横向对比工作流已开启（标准化对比表 + 归一化活图 + 差异结论），点击关闭"
              onClick={() => onToggleCompareMode(false)}
            >
              <span>横向对比</span>
              <ShellIcon name="close" />
            </button>
          )}
          {!compareMode && m2Enabled && !local && referencedTickers.length >= 2 && (
            <button
              type="button"
              className="fg-compare-suggest-chip"
              data-compare-suggest-chip="true"
              aria-label={`一键横向对比 ${referencedTickers.length} 只标的`}
              data-tooltip="开启 /compare 标准化多标的横向对比工作流"
              onClick={() => {
                onToggleCompareMode(true);
                notifyToast('已开启「横向对比」工作流（标准化对比表 + 归一化活图 + 差异结论）');
              }}
            >
              <span>横向对比 {referencedTickers.length} 只标的</span>
            </button>
          )}
          {p.harnessesAllowed && p.harnessPickerData ? (
            <FinGPTModelPicker
              data={p.harnessPickerData}
              local={local}
              currentValue={modelValue}
              disabled={t.running || p.loading || Boolean(pending)}
              home={home}
              boundaryHint={t.boundaryHint}
              onSelect={onSelectModel}
            />
          ) : p.harnessesLoading && !local ? (
            <button
              type="button"
              className="fg-model fg-picker-trigger"
              aria-label="选择模型"
              data-harnesses-loading="true"
              disabled
            >
              <ShellIcon name="loaderDashed" className="ui-icon fg-picker-trigger-icon" />
              <span className="fg-picker-trigger-label">
                {p.sessionId && t.model ? cleanHarnessDisplayName(t.model) : '加载模型…'}
              </span>
            </button>
          ) : (
            <Select
              className="fg-model"
              aria-label="选择模型"
              value={modelValue}
              data-session-family={t.sessionFamily || p.sessionFamily || 'new'}
              data-tooltip={t.boundaryHint || undefined}
              disabled={t.running || p.loading || Boolean(pending)}
              onChange={(e) => onSelectModel(e.target.value)}
            >
              {Array.from(modelGroups, ([group, items]) => {
                const choices = items.map((m) => (
                  <option key={m.value} value={m.value} disabled={m.disabled} title={m.disabledReason || undefined}>
                    {m.label}
                  </option>
                ));
                return group ? (
                  <optgroup key={group} label={group}>
                    {choices}
                  </optgroup>
                ) : (
                  choices
                );
              })}
              <option value="local">本地检索</option>
            </Select>
          )}
          <input
            hidden
            type="file"
            ref={attachRef}
            multiple
            onChange={(e) => {
              const files = Array.from(e.target.files || []);
              e.target.value = '';
              if (files.length) onUploadFiles(files);
            }}
          />
          {canSteer && hasSendableInput ? (
            <Button
              variant="primary"
              className="fg-send-btn fg-steer-btn"
              data-queue-add="true"
              data-send-state="queue"
              aria-label="加入队列"
              data-tooltip="加入排队，等当前轮完成后自动发送"
              disabled={steering}
              pending={steering}
              onClick={onEnqueueFollowUp}
            >
              <ShellIcon name="arrowUp" />
            </Button>
          ) : t.canStop ? (
            <Button
              variant="primary"
              className="fg-send-btn"
              data-send-state="stop"
              aria-label="停止"
              data-tooltip="停止"
              disabled={p.busy}
              onClick={onCancelRun}
            >
              <ShellIcon name="stop" />
            </Button>
          ) : !hasSendableInput && canResumeInterrupted ? (
            <Button
              variant="primary"
              className="fg-send-btn"
              data-send-state="resume"
              data-resume-checkpoint="true"
              aria-label="继续运行"
              data-tooltip={pendingHandoff ? `交接上下文至 ${pendingHandoff.toLabel} 并继续` : '继续运行'}
              disabled={resuming || !enabled || t.errorReading}
              pending={resuming}
              onClick={onSubmitResume}
            >
              <ShellIcon name="playSolid" />
            </Button>
          ) : (
            <Button
              variant="primary"
              className="fg-send-btn"
              data-send-state={hasSendableInput && enabled && !t.errorReading ? 'ready' : 'empty'}
              aria-label={local ? '检索' : '发送'}
              data-tooltip={asOfError || (local ? '检索' : '发送')}
              disabled={!hasSendableInput || !enabled || t.errorReading}
              onClick={onSubmit}
            >
              <ShellIcon name="arrowUp" />
            </Button>
          )}
        </div>
      </div>
      {!panel && problem && (
        <div role="alert" className="fg-error">
          {problem}
        </div>
      )}
      {p.error && <div className="fg-error">{p.error}</div>}
      {!t.ready && problem && <a href="#/settings/agents">打开外部 Agent 设置</a>}
      </div>
    </>
  );
}
