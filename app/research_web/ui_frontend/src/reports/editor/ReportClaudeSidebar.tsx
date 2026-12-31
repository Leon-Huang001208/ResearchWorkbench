import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import '../../styles/report-r3-companion.css';
import { Button, Tabs } from '../../components';
import { FileTypeIcon } from '../../FileTypeIcon';
import { FinGPTModelPicker } from '../../FinGPTModelPicker';
import {
  FinGPTRichComposer,
  InlineTokenFlow,
  InlineTokenGlyph,
  type ActiveTrigger,
  type ComposerSegment,
  type FinGPTRichComposerHandle,
} from '../../FinGPTRichComposer';
import { ShellIcon } from '../../icons';
import { RunCollaborationSection } from '../../ReportOrchestrationPanel';
import { RunQualityReviewSection } from '../../ReportQualityReviewPanel';
import { RunAccessCollabSection } from '../../ReportAccessCollabPanel';
import { RunKnowledgeIngestSection } from '../../ReportKnowledgeInsightsPanel';
import { RunDeliveryExecutionSection } from '../../ReportDeliveryPlanPanel';
import {
  applyWebCompanionOperations,
  streamOfficeCompanion,
  type DeterministicRulesIssue,
} from '../../report-editor-api';
import { isProseObject } from './ReportReaderCanvas';
import { ReportCitationRulesPanel } from './ReportCitationRulesPanel';
import {
  getDefaultReasoningForHarness,
  getHarnessModels,
  getHarnessReasoningLevels,
  normalizeReasoningEffort,
  serializeReportComposerForSend,
  type CompanionHarnessOption,
  type CompanionStreamRequestV3,
  type CompanionTurnV3,
  type ReportReasoningEffort,
} from './report-companion-tokens';
import {
  buildHarnessPickerData,
  STARTER_ACTIONS,
  type LiveStreamState,
  type OpDecision,
  type ReportClaudeSidebarProps,
  type SidebarTab,
  type UseClaudeCompanionStateParams,
} from './sidebar/sidebarHelpers';
import { useClaudeCompanionStateCore } from './sidebar/useClaudeCompanionState';
import { useSidebarActions } from './sidebar/useSidebarActions';
import { SidebarAiFeed } from './sidebar/SidebarAiFeed';
import { SidebarReviewTab } from './sidebar/SidebarReviewTab';
import { SidebarDeliveryTab } from './sidebar/SidebarDeliveryTab';

export type { SidebarTab, OpDecision };

export function useClaudeCompanionState(params: UseClaudeCompanionStateParams) {
  return useClaudeCompanionStateCore({
    ...params,
    applyOperations: applyWebCompanionOperations,
  });
}

export function ReportClaudeSidebar({
  api,
  base,
  run,
  docKey,
  filename,
  fileUrl,
  file,
  activeItemId,
  activeItemLabel,
  activeParagraphIndex,
  activeSelectionText,
  activeSectionLabel,
  harnesses,
  selectedHarnessId,
  onSelectHarness,
  tab,
  onTabChange,
  turns,
  onTurnsChange,
  opDecisions,
  applyingOps,
  locked,
  frozen,
  dirtyCount,
  officePending,
  notes,
  onNotesChange,
  onReview,
  history,
  filenames = [],
  versions = {},
  books,
  workbook,
  onSelectWorkbook,
  onRefreshChartsFromWorkbook,
  onOfficeSyncBusy,
  onOfficeSyncPending,
  onOfficeSynced,
  smartUpdateBusy,
  onSmartImpact,
  onClearSelection,
  onLocateOp,
  onLocateObject,
  onAcceptOps,
  onRejectOps,
  onOpenCorrection,
  onMutated,
  onBatchFill,
  onModernExport,
  exportingFormat,
  focusSeed,
}: ReportClaudeSidebarProps) {
  const [segments, setSegments] = useState<ComposerSegment[]>([]);
  const [activeTrigger, setActiveTrigger] = useState<ActiveTrigger | null>(null);
  const [modelOverride, setModelOverride] = useState('');
  const [reasoningEffort, setReasoningEffort] = useState<ReportReasoningEffort>('medium');
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState('');
  const [live, setLive] = useState<LiveStreamState | null>(null);
  const composerRef = useRef<FinGPTRichComposerHandle>(null);
  const abortRef = useRef<AbortController | null>(null);
  const feedEndRef = useRef<HTMLDivElement>(null);

  const {
    acIndex,
    setAcIndex,
    autocompleteItems,
    plusMenuOpen,
    setPlusMenuOpen,
    plusMenuRef,
    savingRuleTurnId,
    quickChecking,
    quickCheckDone,
    quickIssues,
    clearing,
    handleQuickCheck,
    handleCopyTurn,
    handleSaveTurnAsRule,
    stageCommandToken,
    selectAutocompleteItem,
    handleClear,
    openMentionTrigger,
  } = useSidebarActions({
    api,
    run,
    docKey,
    filename,
    workbook,
    activeSectionLabel,
    books,
    history,
    streaming,
    segments,
    setSegments,
    activeTrigger,
    setActiveTrigger,
    composerRef,
    onTurnsChange,
    setLive,
    setError,
  });

  useEffect(() => {
    if (!focusSeed) return;
    if (focusSeed.prompt) {
      const cmdMatch = focusSeed.prompt.match(/^(\/[a-z]+)\s*(.*)$/i);
      const starter = cmdMatch
        ? STARTER_ACTIONS.find((a) => a.command.toLowerCase() === cmdMatch[1].toLowerCase())
        : undefined;
      if (cmdMatch && starter) {
        const rest = (cmdMatch[2] || '').trim();
        setSegments([
          { kind: 'plan', id: starter.command, label: starter.title },
          { kind: 'text', text: rest ? ` ${rest}` : ' ' },
        ]);
      } else {
        setSegments([{ kind: 'text', text: focusSeed.prompt }]);
      }
    }
    window.requestAnimationFrame(() => composerRef.current?.focus());
  }, [focusSeed?.seq]); // eslint-disable-line react-hooks/exhaustive-deps

  const availableObjects = useMemo(
    () =>
      (file?.items || []).slice(0, 120).map((it) => ({
        id: it.id,
        label: it.label || it.value.slice(0, 28),
        group: it.group,
      })),
    [file],
  );

  const handleAskAiFixIssue = useCallback(
    (issue: DeterministicRulesIssue) => {
      if (issue.object_id) onLocateObject(issue.object_id);
      const fixInstruction = [
        `请以修订模式修正核验问题（${issue.location || issue.category}）：${issue.description}`,
        issue.suggested_fix ? `建议修正：${issue.suggested_fix}` : '',
      ]
        .filter(Boolean)
        .join('。');
      setSegments([{ kind: 'text', text: fixInstruction }]);
      setActiveTrigger(null);
      onTabChange('ai');
    },
    [onLocateObject, onTabChange],
  );

  const typedHarnesses = harnesses as CompanionHarnessOption[];
  const selectedHarness = useMemo(
    () =>
      typedHarnesses.find((h) => h.id === selectedHarnessId) ||
      typedHarnesses.find((h) => h.available) ||
      typedHarnesses[0],
    [typedHarnesses, selectedHarnessId],
  );

  const harnessModels = useMemo(() => getHarnessModels(selectedHarness), [selectedHarness]);
  const effectiveModel = useMemo(() => {
    if (modelOverride && (!harnessModels.length || harnessModels.includes(modelOverride))) {
      return modelOverride;
    }
    return harnessModels[0] || selectedHarness?.model || '';
  }, [modelOverride, harnessModels, selectedHarness]);

  const reasoningLevels = useMemo(
    () => getHarnessReasoningLevels(selectedHarness, effectiveModel),
    [selectedHarness, effectiveModel],
  );

  const harnessPickerData = useMemo(
    () =>
      buildHarnessPickerData({
        typedHarnesses,
        selectedHarness,
        effectiveModel,
        reasoningEffort,
        reasoningLevels,
      }),
    [typedHarnesses, selectedHarness, effectiveModel, reasoningEffort, reasoningLevels],
  );

  const handleModelPickerSelect = useCallback(
    (rawValue: string) => {
      try {
        const parsed = JSON.parse(rawValue) as {
          kind?: string;
          harnessId?: string;
          model?: string;
          reasoningEffort?: string;
        };
        if (parsed.harnessId) onSelectHarness(parsed.harnessId);
        if (typeof parsed.model === 'string') setModelOverride(parsed.model);
        if (parsed.reasoningEffort) {
          setReasoningEffort(normalizeReasoningEffort(parsed.reasoningEffort, 'medium'));
        }
      } catch {
        // Ignore malformed picker payloads
      }
    },
    [onSelectHarness],
  );

  useEffect(() => {
    const nextModel = harnessModels[0] || selectedHarness?.model || '';
    setModelOverride(nextModel);
    const levels = getHarnessReasoningLevels(selectedHarness, nextModel);
    const rawDefault = getDefaultReasoningForHarness(selectedHarness, nextModel);
    const snappyDefault =
      rawDefault === 'high' && levels.some((lv) => lv.id === 'low') ? 'low' : rawDefault;
    setReasoningEffort(snappyDefault);
  }, [selectedHarness?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const hasComposerContent = useMemo(
    () => Boolean(serializeReportComposerForSend(segments).instruction),
    [segments],
  );

  useEffect(() => {
    feedEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [turns.length, live?.text, live?.steps.length]);

  useEffect(() => () => abortRef.current?.abort(), []);

  async function handleSend(overrideText?: string) {
    const serialized = serializeReportComposerForSend(segments, overrideText);
    const instruction = serialized.instruction;
    if (!instruction || streaming || locked) return;

    setError('');
    setActiveTrigger(null);
    if (!overrideText) setSegments([]);
    setStreaming(true);

    const tempUserTurn: CompanionTurnV3 = {
      turn_id: `local-user-${Date.now()}`,
      role: 'user',
      content: instruction,
      host: 'web_preview',
      harness_id: selectedHarness?.id,
      model: effectiveModel || selectedHarness?.model,
      reasoning_effort: reasoningEffort,
      slash_command: serialized.slashCommand || undefined,
      inline_tokens: serialized.inlineTokens,
      created_at: Date.now() / 1000,
    };
    onTurnsChange((prev) => [...prev, tempUserTurn]);

    const liveState: LiveStreamState = {
      turnId: '',
      steps: [],
      text: '',
      operations: [],
    };
    setLive({ ...liveState });

    const prose = (file?.items || []).filter(isProseObject);
    const paragraphs = prose.slice(0, 60).map((it, index) => ({
      index,
      object_id: it.id,
      text: it.value,
    }));

    const controller = new AbortController();
    abortRef.current = controller;

    const streamPayload: CompanionStreamRequestV3 = {
      host: 'web_preview',
      doc_key: docKey,
      run_id: run.id,
      instruction,
      harness_id: selectedHarness?.id || undefined,
      model: effectiveModel || selectedHarness?.model || undefined,
      model_override: effectiveModel || undefined,
      reasoning_effort: reasoningEffort,
      selection: activeSelectionText
        ? {
            text: activeSelectionText,
            location:
              activeItemLabel ||
              (activeParagraphIndex >= 0
                ? `第 ${activeParagraphIndex + 1} 段`
                : activeSectionLabel),
            object_id: activeItemId || null,
            paragraph_index: activeParagraphIndex >= 0 ? activeParagraphIndex : null,
          }
        : null,
      document_context: {
        title: filename,
        paragraphs,
      },
      attach_run_workbook: books.length > 0,
      referenced_materials: serialized.referencedMaterials,
      referenced_tickers: serialized.referencedTickers,
      selected_skills: serialized.selectedSkills,
      slash_command: serialized.slashCommand || undefined,
    };

    try {
      await streamOfficeCompanion(
        api,
        streamPayload,
        {
          onStep: (ev) => {
            liveState.turnId = ev.turn_id || liveState.turnId;
            liveState.steps = [...liveState.steps, ev];
            setLive({ ...liveState });
          },
          onDelta: (ev) => {
            liveState.turnId = ev.turn_id || liveState.turnId;
            liveState.text += ev.text || '';
            setLive({ ...liveState });
          },
          onOperations: (ev) => {
            liveState.turnId = ev.turn_id || liveState.turnId;
            liveState.operations = ev.operations || [];
            liveState.numericCheck = ev.numeric_check;
            setLive({ ...liveState });
          },
          onDone: (ev) => {
            if (ev.turn) {
              onTurnsChange((prev) => [...prev, ev.turn]);
            }
            setLive(null);
          },
          onError: (ev) => {
            setError(ev.message || 'FinGPT 执行失败');
            setLive(null);
          },
        },
        controller.signal,
      );
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        setError((err as Error).message || 'FinGPT 连接失败');
      }
      setLive(null);
    } finally {
      abortRef.current = null;
      setStreaming(false);
    }
  }

  const artifacts = run.artifacts || [];
  const smartUpdate = run.editor?.smart_update;

  const composerNode = (
    <div className="rwb-claude-composer fg-input" data-claude-composer="">
      {activeTrigger && autocompleteItems.length > 0 && (
        <div
          className="fg-ac-popover"
          role="listbox"
          aria-label="报告伴侣快捷补全"
          data-report-autocomplete={activeTrigger.kind}
        >
          {autocompleteItems.map((item, idx) => (
            <button
              key={item.key}
              type="button"
              role="option"
              aria-selected={idx === acIndex}
              className="fg-ac-row"
              data-active={idx === acIndex ? 'true' : undefined}
              data-ac-item={item.key}
              onMouseEnter={() => setAcIndex(idx)}
              onMouseDown={(e) => {
                e.preventDefault();
                selectAutocompleteItem(item);
              }}
            >
              <span className="fg-ac-lead-icon" aria-hidden="true">
                {item.token ? (
                  item.token.kind === 'file' ? (
                    <FileTypeIcon name={item.token.path || item.title} size={14} />
                  ) : (
                    <InlineTokenGlyph token={item.token} size={14} />
                  )
                ) : (
                  <ShellIcon name="terminal" />
                )}
              </span>
              <span className="fg-ac-title">{item.title}</span>
              {item.subtitle ? <span className="fg-ac-desc">{item.subtitle}</span> : null}
              <span className="fg-ac-badge">{item.badge}</span>
            </button>
          ))}
        </div>
      )}

      {activeSelectionText ? (
        <div className="fg-focus-chip rwb-claude-focus-chip" data-claude-selection-chip="">
          <ShellIcon name="pencil" />
          <span className="fg-focus-chip-text rwb-ellipsis">
            针对「
            {activeItemLabel ||
              (activeParagraphIndex >= 0
                ? `第 ${activeParagraphIndex + 1} 段`
                : activeSectionLabel || '当前段落')}
            」局部修订 ({activeSelectionText.length} 字)
          </span>
          <button
            type="button"
            className="fg-chip-icon-btn"
            aria-label="取消选中段落"
            onClick={onClearSelection}
          >
            <ShellIcon name="close" />
          </button>
        </div>
      ) : null}

      <FinGPTRichComposer
        ref={composerRef}
        segments={segments}
        draftKey={`rwb:report-composer-draft:${docKey}`}
        disabled={locked || streaming}
        placeholder="问文档，或 @ 引用上下文"
        onSegmentsChange={(next, meta) => {
          setSegments(next);
          setActiveTrigger(meta.trigger);
        }}
        onLiveTriggerChange={(trigger) => setActiveTrigger(trigger)}
        onKeyDown={(e) => {
          if (activeTrigger && autocompleteItems.length > 0) {
            if (e.key === 'ArrowDown') {
              e.preventDefault();
              setAcIndex((prev) => (prev + 1) % autocompleteItems.length);
              return;
            }
            if (e.key === 'ArrowUp') {
              e.preventDefault();
              setAcIndex((prev) => (prev - 1 + autocompleteItems.length) % autocompleteItems.length);
              return;
            }
            if (e.key === 'Enter' || e.key === 'Tab') {
              e.preventDefault();
              selectAutocompleteItem(autocompleteItems[acIndex] || autocompleteItems[0]);
              return;
            }
            if (e.key === 'Escape') {
              e.preventDefault();
              setActiveTrigger(null);
              return;
            }
          }
        }}
        onSubmit={() => {
          void handleSend();
        }}
      />

      <div className="fg-row fg-bar rwb-claude-bar">
        <div className="rwb-claude-bar-left">
          <div className="rwb-claude-plus-wrap" ref={plusMenuRef}>
            <button
              type="button"
              className={`rwb-claude-plus-btn${plusMenuOpen ? ' is-open' : ''}`}
              aria-label="引用与快捷操作"
              aria-haspopup="menu"
              aria-expanded={plusMenuOpen}
              data-tooltip="引用材料或快捷修订"
              disabled={locked || streaming}
              onClick={() => setPlusMenuOpen((v) => !v)}
            >
              <ShellIcon name="plus" />
            </button>

            {plusMenuOpen && (
              <div className="rwb-claude-plus-menu" role="menu" aria-label="引用与快捷修订">
                <button
                  type="button"
                  role="menuitem"
                  className="rwb-claude-plus-item"
                  onClick={openMentionTrigger}
                >
                  <ShellIcon name="paperclip" />
                  <span>引用底稿 / 知识库 (@)</span>
                </button>
                <div className="rwb-claude-plus-sep" role="separator" />
                {STARTER_ACTIONS.map((item) => (
                  <button
                    key={item.title}
                    type="button"
                    role="menuitem"
                    className="rwb-claude-plus-item"
                    onClick={() => {
                      setPlusMenuOpen(false);
                      stageCommandToken(item.command, item.title);
                    }}
                  >
                    <ShellIcon name={item.icon} />
                    <span>{item.title}</span>
                    <span className="rwb-claude-plus-cmd">{item.command}</span>
                  </button>
                ))}
                <button
                  type="button"
                  role="menuitem"
                  className="rwb-claude-plus-item"
                  onClick={() => {
                    setPlusMenuOpen(false);
                    stageCommandToken('/compliance', '合规自检');
                  }}
                >
                  <ShellIcon name="shield" />
                  <span>合规自检</span>
                  <span className="rwb-claude-plus-cmd">/compliance</span>
                </button>
                <div className="rwb-claude-plus-sep" role="separator" />
                <a
                  className="rwb-claude-plus-item"
                  href="#/settings/agents"
                  onClick={() => setPlusMenuOpen(false)}
                >
                  <ShellIcon name="settings" />
                  <span>外置 Agent 设置</span>
                </a>
              </div>
            )}
          </div>

          <div
            className="rwb-claude-picker-host"
            data-model-control="claude_sidebar_model"
            data-reasoning-control="claude_sidebar_reasoning"
          >
            <FinGPTModelPicker
              data={harnessPickerData}
              local={false}
              currentValue={effectiveModel}
              disabled={locked || streaming}
              home={false}
              onSelect={handleModelPickerSelect}
            />
          </div>
        </div>

        {streaming ? (
          <button
            type="button"
            className="rwb-claude-send-btn"
            data-send-state="stop"
            aria-label="停止生成"
            onClick={() => abortRef.current?.abort()}
          >
            <ShellIcon name="stop" />
          </button>
        ) : (
          <button
            type="button"
            className="rwb-claude-send-btn"
            data-send-state={!locked && hasComposerContent ? 'ready' : 'empty'}
            aria-label="发送指令"
            data-claude-send=""
            disabled={locked || !hasComposerContent}
            onClick={() => void handleSend()}
          >
            <ShellIcon name="arrowUp" />
          </button>
        )}
      </div>
    </div>
  );

  return (
    <aside className="rwb-claude-sidebar rwb-report-assistant-pane" aria-label="FinGPT 文档协作侧栏">
      <div className="rwb-claude-head">
        <Tabs
          label="侧栏视图"
          gliding
          value={tab}
          items={[
            { value: 'ai', label: 'FinGPT' },
            { value: 'review', label: '审阅' },
            { value: 'delivery', label: '交付' },
          ]}
          onChange={(val) => onTabChange(val as SidebarTab)}
        />
        {tab === 'ai' && turns.length > 0 && !locked && (
          <Button
            size="sm"
            variant="ghost"
            aria-label="新对话"
            data-tooltip="开启新对话"
            disabled={streaming || clearing}
            onClick={() => void handleClear()}
          >
            <ShellIcon name="plus" />
          </Button>
        )}
      </div>

      {tab === 'ai' && (
        <SidebarAiFeed
          turns={turns as CompanionTurnV3[]}
          live={live}
          error={error}
          locked={locked}
          streaming={streaming}
          applyingOps={applyingOps}
          savingRuleTurnId={savingRuleTurnId}
          opDecisions={opDecisions}
          feedEndRef={feedEndRef}
          composerNode={composerNode}
          renderUserTokens={(tokens, fallbackText) => (
            <InlineTokenFlow tokens={tokens} fallbackText={fallbackText} />
          )}
          onStageCommand={(command, label) => stageCommandToken(command, label)}
          onLocateOp={onLocateOp}
          onAcceptOps={onAcceptOps}
          onRejectOps={onRejectOps}
          onCopyTurn={(text) => void handleCopyTurn(text)}
          onSaveTurnAsRule={(turn) => void handleSaveTurnAsRule(turn)}
        />
      )}

      {tab === 'review' && (
        <SidebarReviewTab
          run={run}
          file={file}
          turns={turns as CompanionTurnV3[]}
          opDecisions={opDecisions}
          locked={locked}
          frozen={frozen}
          dirtyCount={dirtyCount}
          officePending={officePending}
          notes={notes}
          onNotesChange={onNotesChange}
          onReview={onReview}
          onTabChange={onTabChange}
          onBatchFill={onBatchFill}
          quickChecking={quickChecking}
          quickCheckDone={quickCheckDone}
          quickIssues={quickIssues}
          onQuickCheck={() => void handleQuickCheck()}
          onLocateObject={onLocateObject}
          onAskAiFixIssue={handleAskAiFixIssue}
          smartUpdateSlot={
            smartUpdate && smartUpdate.impact_items.length > 0 ? (
              <section className="rwb-review-checklist-block rwb-stack-xs" data-smart-update-panel="">
                <h3 className="rwb-review-kicker">数据变动提示（{smartUpdate.pending_count}）</h3>
                {smartUpdate.impact_items.map((item) => (
                  <div key={item.id} className="rwb-review-flat-row rwb-stack-xs">
                    <div className="rwb-review-row-head">
                      <strong className="rwb-review-issue-title">
                        {item.metric_label || item.section}
                      </strong>
                      <button
                        type="button"
                        className="rwb-claude-op-act"
                        onClick={() => onLocateObject(item.object_id)}
                      >
                        定位
                      </button>
                    </div>
                    <p className="rwb-muted-sm">{item.suggested}</p>
                    {item.status === 'pending' && !locked && (
                      <div className="rwb-claude-op-actions">
                        <button
                          type="button"
                          className="rwb-claude-op-act is-accept"
                          disabled={smartUpdateBusy}
                          onClick={() => onSmartImpact(item.id, 'accept')}
                        >
                          采纳
                        </button>
                        <button
                          type="button"
                          className="rwb-claude-op-act"
                          disabled={smartUpdateBusy}
                          onClick={() => onSmartImpact(item.id, 'dismiss')}
                        >
                          忽略
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </section>
            ) : null
          }
          detailsContent={
            <>
              <ReportCitationRulesPanel
                api={api}
                runId={run.id}
                filename={filename}
                isFinalized={run.final === 'finalized'}
                availableObjects={availableObjects}
                onFocusObject={onLocateObject}
                onAskAiFix={handleAskAiFixIssue}
                onOpenCorrection={onOpenCorrection}
              />
              <RunQualityReviewSection
                runId={run.id}
                activeFilename={filename}
                activeObjectId={activeItemId}
                activeLabel={activeSectionLabel}
                locked={locked}
                onLocateObject={onLocateObject}
                onMutated={onMutated}
              />
              <RunCollaborationSection
                runId={run.id}
                defaultSectionTitle={activeSectionLabel}
                locked={locked}
                compact
              />
            </>
          }
        />
      )}

      {tab === 'delivery' && (
        <SidebarDeliveryTab
          base={base}
          filename={filename}
          fileUrl={fileUrl}
          artifacts={artifacts}
          filenames={filenames}
          versions={versions}
          history={history}
          books={books}
          workbook={workbook}
          locked={locked}
          frozen={frozen}
          dirtyCount={dirtyCount}
          onSelectWorkbook={onSelectWorkbook}
          onRefreshChartsFromWorkbook={onRefreshChartsFromWorkbook}
          onOfficeSyncBusy={onOfficeSyncBusy}
          onOfficeSyncPending={onOfficeSyncPending}
          onOfficeSynced={onOfficeSynced}
          onModernExport={onModernExport}
          exportingFormat={exportingFormat}
          moreOptionsContent={
            <>
              <RunDeliveryExecutionSection runId={run.id} workflowId={run.workflow} />
              <RunAccessCollabSection
                runId={run.id}
                activeFilename={filename}
                activeObjectId={activeItemId}
                locked={locked}
                onMutated={onMutated}
              />
              <RunKnowledgeIngestSection runId={run.id} activeFilename={filename} />
            </>
          }
        />
      )}
    </aside>
  );
}
