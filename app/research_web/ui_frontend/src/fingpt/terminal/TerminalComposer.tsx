import React from 'react';
import type { ComposerSegment, FinGPTRichComposerHandle } from '../../FinGPTRichComposer';
import type { FormProps, HandoffRecord, TerminalModel } from '../fingpt-types';
import { FinGPTComposer } from '../FinGPTComposer';
import type { useTerminalAttachments } from './useTerminalAttachments';
import type { useTerminalAutocomplete } from './useTerminalAutocomplete';
import type { useTerminalMemoryRecall } from './useTerminalMemoryRecall';
import type { useTerminalQueueAndCompare } from './useTerminalQueueAndCompare';
import type { useTerminalSelectionQuotes } from './useTerminalSelectionQuotes';

export interface TerminalComposerProps {
  p: FormProps;
  t: TerminalModel;
  composerAnchorRef: React.RefObject<HTMLDivElement | null>;
  composerRef: React.RefObject<FinGPTRichComposerHandle | null>;
  addMenuRef: React.RefObject<HTMLDivElement | null>;
  attachRef: React.RefObject<HTMLInputElement | null>;
  menuId: string;
  home: boolean;
  m2Enabled: boolean;
  local: boolean;
  setLocal: React.Dispatch<React.SetStateAction<boolean>>;
  enabled: boolean;
  pending: string;
  noExternalHarnessReady: boolean;
  asOfError: string;
  setAsOfError: React.Dispatch<React.SetStateAction<string>>;
  composerSegments: ComposerSegment[];
  composerPlaceholder: string;
  hasInlineAsOfToken: boolean;
  deepResearch: boolean;
  planMode: boolean;
  setPlanMode: React.Dispatch<React.SetStateAction<boolean>>;
  modelValue: string;
  modelGroups: Map<string, FormProps['modelOptions']>;
  canSteer: boolean;
  hasSendableInput: boolean;
  steering: boolean;
  canResumeInterrupted: boolean;
  resuming: boolean;
  pendingHandoff: HandoffRecord | null;
  panel: string;
  problem: string;
  att: ReturnType<typeof useTerminalAttachments>;
  qc: ReturnType<typeof useTerminalQueueAndCompare>;
  mem: ReturnType<typeof useTerminalMemoryRecall>;
  ac: ReturnType<typeof useTerminalAutocomplete>;
  sq: ReturnType<typeof useTerminalSelectionQuotes>;
  onOpenMaterialModal: () => void;
  onShowSidebar: (target: string) => void;
  onSubmit: () => void;
  onSubmitResume: () => void;
  onToggleDeepResearch: (next?: boolean) => void;
  run: (action: () => void | Promise<void>) => Promise<void>;
}

export function TerminalComposer({
  p,
  t,
  composerAnchorRef,
  composerRef,
  addMenuRef,
  attachRef,
  menuId,
  home,
  m2Enabled,
  local,
  setLocal,
  enabled,
  pending,
  noExternalHarnessReady,
  asOfError,
  setAsOfError,
  composerSegments,
  composerPlaceholder,
  hasInlineAsOfToken,
  deepResearch,
  planMode,
  setPlanMode,
  modelValue,
  modelGroups,
  canSteer,
  hasSendableInput,
  steering,
  canResumeInterrupted,
  resuming,
  pendingHandoff,
  panel,
  problem,
  att,
  qc,
  mem,
  ac,
  sq,
  onOpenMaterialModal,
  onShowSidebar,
  onSubmit,
  onSubmitResume,
  onToggleDeepResearch,
  run,
}: TerminalComposerProps) {
  return (
    <FinGPTComposer
      p={p}
      t={t}
      composerAnchorRef={composerAnchorRef}
      composerRef={composerRef}
      addMenuRef={addMenuRef}
      attachRef={attachRef}
      quoteInputRef={sq.quoteInputRef}
      menuId={menuId}
      home={home}
      m2Enabled={m2Enabled}
      local={local}
      enabled={enabled}
      pending={pending}
      composerDragging={att.composerDragging}
      noExternalHarnessReady={noExternalHarnessReady}
      memoryRecall={mem.memoryRecall}
      memoryRecallExpanded={mem.memoryRecallExpanded}
      acMode={ac.acMode}
      acQuery={ac.acQuery}
      mentionLoading={ac.mentionLoading}
      skillCatalogLoading={ac.skillCatalogLoading}
      orderedMentionRows={ac.orderedMentionRows}
      mentionCategories={ac.mentionCategories}
      activeMentionCategory={ac.activeMentionCategory}
      filteredSkills={ac.filteredSkills}
      filteredSlashCommands={ac.filteredSlashCommands}
      asOfPresets={ac.asOfPresets}
      selectedSkillIdSet={ac.selectedSkillIdSet}
      clampedAcIndex={ac.clampedAcIndex}
      asOfPickerOpen={ac.asOfPickerOpen}
      asOfError={asOfError}
      isCollabAvailable={qc.isCollabAvailable}
      collabPickerOpen={qc.collabPickerOpen}
      collabEnabled={qc.collabEnabled}
      collabWorkers={qc.collabWorkers}
      activeCollabWorkers={qc.activeCollabWorkers}
      collabModelMenuId={qc.collabModelMenuId}
      readyCollabProviders={qc.readyCollabProviders}
      quoteEditor={sq.quoteEditor}
      composerSegments={composerSegments}
      composerPlaceholder={composerPlaceholder}
      composerImageInputs={att.composerImageInputs}
      imageAttachments={att.imageAttachments}
      nonImageActiveInputs={att.nonImageActiveInputs}
      nonImageAttachments={att.nonImageAttachments}
      localImagePreviews={att.localImagePreviews}
      hasInlineAsOfToken={hasInlineAsOfToken}
      deepResearch={deepResearch}
      planMode={planMode}
      compareMode={qc.compareMode}
      compareWindow={qc.compareWindow}
      compareStartDate={qc.compareStartDate}
      compareEndDate={qc.compareEndDate}
      referencedTickers={qc.activeCompareTickers}
      onSelectCompareTimeframe={qc.handleSelectCompareTimeframe}
      onPickCompareTicker={qc.handlePickCompareTicker}
      onRemoveCompareTicker={qc.handleRemoveCompareTicker}
      onSearchCompareTickers={qc.handleSearchCompareTickers}
      onDoneCompareSearch={qc.handleDoneCompareSearch}
      modelValue={modelValue}
      modelGroups={modelGroups}
      canSteer={canSteer}
      hasSendableInput={hasSendableInput}
      steering={steering}
      queuedFollowUps={qc.queuedFollowUps}
      canResumeInterrupted={canResumeInterrupted}
      resuming={resuming}
      pendingHandoff={pendingHandoff}
      panel={panel}
      problem={problem}
      onSetComposerDragging={att.setComposerDragging}
      onDrop={att.handleComposerDrop}
      onToggleMemoryRecallExpanded={mem.toggleMemoryRecallExpanded}
      onAttachMemoryItems={mem.attachMemoryItems}
      onDismissMemoryRecall={mem.dismissMemoryRecall}
      onSelectMentionCategory={(cat) => {
        ac.setMentionCategory(cat);
        ac.setAcIndex(0);
      }}
      onHoverAcIndex={ac.setAcIndex}
      onPickMention={ac.handlePickMention}
      onPickSkill={ac.handlePickSkill}
      onPickAsOfPreset={ac.handlePickAsOfPreset}
      onRunSlashCommand={ac.handleRunSlashCommand}
      onAsOfPick={ac.handleAsOfPick}
      onCloseAsOfPicker={() => ac.setAsOfPickerOpen(false)}
      onToggleCollabModelMenu={(provId) => qc.setCollabModelMenuId((cur) => (cur === provId ? '' : provId))}
      onToggleCollabWorker={qc.toggleCollabWorker}
      onUpdateCollabWorkerModel={qc.updateCollabWorkerModel}
      onClearCollabWorkers={qc.clearCollabWorkers}
      onCloseCollabPicker={() => {
        qc.setCollabPickerOpen(false);
        qc.setCollabModelMenuId('');
      }}
      onToggleCollabPicker={() => qc.setCollabPickerOpen((v) => !v)}
      onOpenCollabFromAddMenu={() => {
        ac.setAcMode(null);
        ac.setAsOfPickerOpen(false);
        qc.setCollabPickerOpen(true);
      }}
      onOpenMaterialFromAddMenu={() => {
        if (m2Enabled) onOpenMaterialModal();
        else attachRef.current?.click();
      }}
      onQuoteNoteChange={(nextNote) => sq.setQuoteEditor((prev) => (prev ? { ...prev, note: nextNote } : null))}
      onCancelQuoteEditor={() => sq.setQuoteEditor(null)}
      onSaveQuoteEditor={(sendImmediately) => sq.saveQuoteEditor(sendImmediately)}
      onOpenLightbox={att.setLightboxImage}
      onShowSidebar={onShowSidebar}
      onRemoveLocalImagePreview={att.removeLocalImagePreview}
      onOpenQuoteTokenEditor={sq.openQuoteTokenEditor}
      onSegmentsChange={ac.handleSegmentsChange}
      onLiveTriggerChange={ac.handleLiveTriggerChange}
      onAsOfTokenRemoved={() => {
        setAsOfError('');
        ac.handleAsOfPick('');
      }}
      onPasteFiles={att.handlePasteFiles}
      onKeyDown={(event) => ac.handleComposerKeyDown(event, qc.collabPickerOpen)}
      onSubmit={onSubmit}
      onEnqueueFollowUp={qc.enqueueFollowUp}
      onSendQueuedNow={qc.handleSendQueuedNow}
      onEditQueuedItem={qc.handleEditQueuedItem}
      onRemoveQueuedItem={qc.handleRemoveQueuedItem}
      onToggleQueueExpand={qc.handleToggleQueueExpand}
      onCancelRun={qc.handleCancelRun}
      onSubmitResume={onSubmitResume}
      onToggleDeepResearch={onToggleDeepResearch}
      onClosePlanMode={() => setPlanMode(false)}
      onToggleCompareMode={(next) => qc.toggleCompareMode(next)}
      onSelectModel={(value) => {
        setLocal(value === 'local');
        if (value !== 'local' && value !== p.model) p.onModelChange?.(value);
      }}
      onUploadFiles={(files) => {
        att.registerLocalImagePreviews(files);
        void run(() => t.upload(files));
      }}
      run={run}
    />
  );
}
