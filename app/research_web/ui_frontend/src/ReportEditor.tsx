import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { StateView, StatusBanner, notifyToast } from './components';
import {
  downloadRunModernExport,
  editorScenarioKey,
  fetchModernExportCapabilities,
  fetchRunPlaceholders,
  openRunInOffice,
  reportRequest,
  rerunRunPlaceholderSlot,
  sanitizePlaceholderRulePayload,
  saveRunPlaceholderRule,
  type CorrectionEventInput,
  type ModernExportCapabilities,
  type Period,
  type PlaceholderSlotRule,
  type PlaceholderSlotRulePayload,
} from './report-editor-api';
import { PlaceholderRulePanel } from './reports/PlaceholderRulePanel';
import { ReportCorrectionCenterModal } from './reports/ReportCorrectionCenterModal';
import {
  ReaderConflictBanner,
  ReaderOutlineRail,
  ReaderStudioTopBar,
  ReportReaderCanvas,
  useReaderLayoutPrefs,
  useReaderOfficeState,
  type ReaderSeriesHeader,
} from './reports/editor/ReportReaderCanvas';
import {
  ReportClaudeSidebar,
  useClaudeCompanionState,
  type SidebarTab,
} from './reports/editor/ReportClaudeSidebar';

export type ReportEditorSeriesHeader = ReaderSeriesHeader;

function describeModernExportEngine(
  format: 'pdf' | 'docx',
  engineUsed: string,
  capabilities: ModernExportCapabilities | null,
): string {
  if (format === 'pdf') {
    if (engineUsed === 'typst') return '已导出出版级 PDF（引擎：Typst）';
    if (engineUsed === 'weasyprint') return '已导出出版级 PDF（引擎：WeasyPrint HTML-Paged）';
    if (engineUsed === 'html_paged_soffice') {
      return '已导出 PDF（引擎：LibreOffice HTML-Paged；宿主机未安装 Typst/WeasyPrint，已降级导出）';
    }
    if (engineUsed === 'reportlab') {
      return '已导出 PDF（引擎：内置 ReportLab；宿主机未安装 Typst/WeasyPrint，已降级导出）';
    }
    const primary = capabilities?.pdf.primary_engine || engineUsed;
    return `已导出 PDF（引擎：${primary}）`;
  }
  if (engineUsed === 'pandoc_reference_doc') {
    return '已导出机构样式 Word（引擎：Pandoc · Zinc 机构样式基准）';
  }
  if (engineUsed === 'python_docx_fallback') {
    return '已导出机构样式 Word（引擎：python-docx；宿主机未安装 Pandoc，已降级导出）';
  }
  return `已导出机构样式 Word（引擎：${engineUsed}）`;
}

export function ReportEditor({
  initial,
  api,
  title,
  seriesHeader,
}: {
  initial: Period;
  api: string;
  title: string;
  seriesHeader?: ReportEditorSeriesHeader;
}) {
  const [run, setRun] = useState(initial);
  const versions = run.editor?.versions || {};
  const filenames = useMemo(() => Object.keys(versions), [versions]);

  const [busy, setBusy] = useState(false);
  const [openingOffice, setOpeningOffice] = useState(false);
  const [correctionOpen, setCorrectionOpen] = useState(false);
  const [correctionPrefill, setCorrectionPrefill] = useState<Partial<CorrectionEventInput> | undefined>(undefined);
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [rightTab, setRightTab] = useState<SidebarTab>('ai');
  const [fingptFocusSeed, setFingptFocusSeed] = useState<{
    seq: number;
    label: string;
    prompt?: string;
  } | null>(null);
  const initialPrimaryFile =
    initial.editor?.assignment?.filename ||
    filenames.find((name) => /\.(docx|pptx|md|markdown)$/i.test(name)) ||
    filenames[0] ||
    '';
  const [canvasMode, setCanvasMode] = useState<'edit' | 'pdf' | 'split'>(() =>
    /\.(docx|pptx)$/i.test(initialPrimaryFile) ? 'pdf' : 'edit',
  );

  // Phase R-2: Placeholder / Section JSON rules & Single-Slot Rerun
  const [placeholders, setPlaceholders] = useState<PlaceholderSlotRule[]>([]);
  const [placeholdersLoading, setPlaceholdersLoading] = useState(false);
  const [activeRuleSlot, setActiveRuleSlot] = useState<PlaceholderSlotRule | null>(null);
  const [batchFill, setBatchFill] = useState<{
    running: boolean;
    total: number;
    completed: number;
    currentLabel: string;
    failed: Array<{ slotId: string; label: string; error: string }>;
  } | null>(null);
  const batchCancelRef = useRef(false);
  const [chartSyncing, setChartSyncing] = useState(false);

  // Phase R-2: Modern MD Export (PDF + Reference-DOCX)
  const [exportCapabilities, setExportCapabilities] = useState<ModernExportCapabilities | null>(null);
  const [exportingFormat, setExportingFormat] = useState<'pdf' | 'docx' | null>(null);

  const base = `${api}/report-runs/${run.id}`;
  const docKey = `run:${run.id}`;
  const locked =
    run.status === 'cancelled' || run.final === 'finalized' || run.final === 'invalidated';

  const office = useReaderOfficeState({
    api,
    base,
    run,
    filenames,
    versions,
    canvasMode,
    onRunChange: setRun,
    onError: setError,
    onNotice: setNotice,
  });

  const companion = useClaudeCompanionState({
    api,
    run,
    docKey,
    filename: office.filename,
    fileRevision: office.file?.revision,
    locked,
    onRunChange: setRun,
    onReloadOffice: async () => {
      await office.readOffice();
      if (/\.(docx|pptx)$/i.test(office.filename) && office.previewInfo?.available !== false) {
        void office.triggerPreviewRender(true);
      }
    },
    onError: setError,
  });

  const loadPlaceholders = useCallback(
    async (signal?: AbortSignal) => {
      if (!office.filename || !/\.(docx|pptx|md|markdown)$/i.test(office.filename)) {
        setPlaceholders([]);
        return;
      }
      setPlaceholdersLoading(true);
      try {
        const res = await fetchRunPlaceholders(api, run.id, office.filename, signal);
        if (!signal?.aborted) {
          const nextSlots = res.slots || [];
          setPlaceholders(nextSlots);
          setActiveRuleSlot((prev) =>
            prev ? nextSlots.find((s) => s.slot_id === prev.slot_id) || prev : null,
          );
        }
      } catch {
        if (!signal?.aborted) setPlaceholders([]);
      } finally {
        if (!signal?.aborted) setPlaceholdersLoading(false);
      }
    },
    [api, run.id, office.filename],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadPlaceholders(controller.signal);
    return () => controller.abort();
  }, [loadPlaceholders, office.file?.revision]);

  const loadExportCapabilities = useCallback(() => {
    if (exportCapabilities) return;
    fetchModernExportCapabilities(api)
      .then((caps) => setExportCapabilities(caps))
      .catch(() => {});
  }, [api, exportCapabilities]);

  // Auto-switch to 文本修订 when AI proposes new inline Track Changes / margin comments
  const prevPendingCountRef = useRef(0);
  useEffect(() => {
    const nextCount = companion.pendingOps.length;
    if (nextCount > prevPendingCountRef.current) {
      setCanvasMode('edit');
    }
    prevPendingCountRef.current = nextCount;
  }, [companion.pendingOps.length]);

  const scenario = editorScenarioKey(office.filename || 'report.docx', run.status, run.final);
  const { layoutPrefs, updateLayoutPrefs } = useReaderLayoutPrefs(scenario);

  const assignment = run.editor?.assignment;
  const frozen =
    locked || busy || office.syncing || Boolean(office.collision) || Boolean(assignment);
  const history = versions[office.filename] || [];

  async function perform(action: () => Promise<unknown>) {
    if (busy || office.syncing) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await action();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function handleOpenInOffice() {
    if (openingOffice) return;
    setOpeningOffice(true);
    setError('');
    try {
      const res = await openRunInOffice(api, run.id, office.filename || null);
      notifyToast(
        `已在 ${res.app} 中打开 ${res.filename}，本地保存后切回网页将自动同步`,
        { tone: 'success' },
      );
      setNotice(`已在 ${res.app} 中打开 ${res.filename} · 本地保存后可直接同步回写网页端`);
    } catch (err) {
      notifyToast(
        (err as Error).message || '本机未检测到 Microsoft Office，可导出文件后在本地编辑回传',
        { tone: 'info' },
      );
    } finally {
      setOpeningOffice(false);
    }
  }

  async function handleModernExport(format: 'pdf' | 'docx', saveAsArtifact: boolean) {
    if (exportingFormat) return;
    setExportingFormat(format);
    setError('');
    setNotice('');
    try {
      const isMd = /\.(md|markdown)$/i.test(office.filename || '');
      const fallbackMarkdown = !isMd && office.file?.items?.length
        ? office.file.items
            .filter((it) => it.kind === 'text' || it.kind === 'chart_text')
            .map((it) => office.changes[it.id]?.value ?? it.value)
            .filter(Boolean)
            .join('\n\n')
        : '';
      const result = await downloadRunModernExport(api, run.id, {
        format,
        filename: isMd ? office.filename : '',
        markdown: isMd ? '' : fallbackMarkdown,
        title: seriesHeader?.workflowName || title,
        period: run.period || '',
        save_as_artifact: saveAsArtifact,
      });
      const blobUrl = URL.createObjectURL(result.blob);
      const anchor = document.createElement('a');
      anchor.href = blobUrl;
      anchor.download = result.filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(() => URL.revokeObjectURL(blobUrl), 5000);

      const message = describeModernExportEngine(format, result.engineUsed, exportCapabilities);
      setNotice(message);
      notifyToast(message, { tone: 'success' });
      if (saveAsArtifact) {
        await office.readOffice();
      }
    } catch (err) {
      setError((err as Error).message || '现代出版导出失败');
    } finally {
      setExportingFormat(null);
    }
  }

  async function handleReview(decision: 'submit' | 'approve' | 'reject') {
    const submit = decision === 'submit';
    const body = submit
      ? Object.fromEntries(Object.keys(versions).map((n) => [n, versions[n].at(-1)?.sha]))
      : { decision, notes, redispatch: false, expected_updated_at: run.updated };
    await reportRequest(`${base}${submit ? '/editor/submit' : '/review'}`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
    setNotes('');
    await office.readOffice();
    setNotice(submit ? '已提交审阅' : decision === 'approve' ? '已定稿，可下载交付文件' : '已退回本期修订');
  }

  function openSlotRuleByObject(objectId: string) {
    const found =
      placeholders.find((s) => s.object_id === objectId || s.slot_id === objectId) ||
      placeholders.find((s) => Boolean(s.placeholder_key)) ||
      placeholders[0] ||
      null;
    if (found) {
      setActiveRuleSlot(found);
    }
  }

  useEffect(
    () => () => {
      batchCancelRef.current = true;
    },
    [],
  );

  async function handleBatchFillPlaceholders(onlyFailed = false) {
    if (locked || batchFill?.running) return;
    const explicitSlots = placeholders.filter((s) => Boolean(s.placeholder_key) || Boolean(s.has_custom_rule));
    const targetSlots = onlyFailed && batchFill?.failed.length
      ? explicitSlots.filter((s) => batchFill.failed.some((f) => f.slotId === s.slot_id))
      : explicitSlots;
    if (targetSlots.length === 0) {
      notifyToast('当前文档没有可批量填充的占位符槽位', { tone: 'info' });
      return;
    }

    batchCancelRef.current = false;
    setBatchFill({
      running: true,
      total: targetSlots.length,
      completed: 0,
      currentLabel: targetSlots[0].label || targetSlots[0].slot_id,
      failed: [],
    });

    let currentRev = office.file?.revision || '';
    const failedList: Array<{ slotId: string; label: string; error: string }> = [];
    let succeededCount = 0;

    for (let idx = 0; idx < targetSlots.length; idx += 1) {
      if (batchCancelRef.current) break;
      const slot = targetSlots[idx];
      const slotLabel = slot.label || slot.slot_id;
      setBatchFill({
        running: true,
        total: targetSlots.length,
        completed: idx,
        currentLabel: slotLabel,
        failed: [...failedList],
      });
      try {
        const res = await rerunRunPlaceholderSlot(api, run.id, slot.slot_id, {
          filename: office.filename || slot.filename,
          revision: currentRev,
          mode: 'agent',
          agent_id: companion.selectedHarnessId || '',
          reasoning_effort: 'low',
          auto_apply: true,
          preserve_numbers: Boolean(slot.constraints?.preserve_numbers),
        });
        if (res.revision) currentRev = res.revision;
        if (res.run) setRun(res.run);
        if (res.status === 'completed') {
          succeededCount += 1;
        } else {
          failedList.push({
            slotId: slot.slot_id,
            label: slotLabel,
            error: (res as { error?: string }).error || '生成未完成',
          });
        }
      } catch (err) {
        failedList.push({
          slotId: slot.slot_id,
          label: slotLabel,
          error: (err as Error).message || '请求失败',
        });
      }
    }

    const cancelledNow = batchCancelRef.current;
    setBatchFill({
      running: false,
      total: targetSlots.length,
      completed: succeededCount,
      currentLabel: '',
      failed: failedList,
    });
    await office.readOffice();
    await loadPlaceholders();
    if (/\.(docx|pptx)$/i.test(office.filename) && office.previewInfo?.available !== false) {
      void office.triggerPreviewRender(true);
    }
    notifyToast(
      cancelledNow
        ? `已停止批量填稿：完成 ${succeededCount}/${targetSlots.length} 项`
        : failedList.length
          ? `批量填稿完成：成功 ${succeededCount} 项，失败 ${failedList.length} 项`
          : `已完成全部 ${succeededCount} 项占位符填稿并刷新预览`,
      { tone: failedList.length ? 'warning' : 'success' },
    );
  }

  async function handleImportPlaceholderRulesJson(inputFile: File) {
    if (locked) return;
    try {
      const rawText = await inputFile.text();
      const parsed = JSON.parse(rawText) as unknown;
      const entries: Array<{ matchKey: string; payload: Partial<PlaceholderSlotRulePayload> }> = [];
      if (Array.isArray(parsed)) {
        for (const item of parsed) {
          if (!item || typeof item !== 'object') continue;
          const obj = item as Record<string, unknown>;
          const key = String(obj.placeholder_key || obj.slot_id || obj.label || '').trim();
          if (key) entries.push({ matchKey: key, payload: obj as Partial<PlaceholderSlotRulePayload> });
        }
      } else if (parsed && typeof parsed === 'object') {
        const record = parsed as Record<string, unknown>;
        const rulesMap =
          record.rules && typeof record.rules === 'object' && !Array.isArray(record.rules)
            ? (record.rules as Record<string, unknown>)
            : record;
        for (const [k, v] of Object.entries(rulesMap)) {
          if (!v || typeof v !== 'object' || Array.isArray(v)) continue;
          entries.push({ matchKey: k.trim(), payload: v as Partial<PlaceholderSlotRulePayload> });
        }
      } else {
        throw new Error('JSON 根结构需为对象或数组');
      }

      const norm = (s: string) => s.replace(/^\{+|\}+$/g, '').replace(/\s+/g, '').toLowerCase();
      let imported = 0;
      for (const entry of entries) {
        const needle = norm(entry.matchKey);
        if (!needle) continue;
        const matched = placeholders.find(
          (slot) =>
            norm(slot.placeholder_key || '') === needle ||
            norm(slot.slot_id || '') === needle ||
            norm(slot.label || '') === needle,
        );
        if (!matched) continue;
        const clean = sanitizePlaceholderRulePayload({
          ...matched,
          ...entry.payload,
          slot_id: matched.slot_id,
          filename: office.filename || matched.filename,
        });
        await saveRunPlaceholderRule(api, run.id, matched.slot_id, clean);
        imported += 1;
      }
      await loadPlaceholders();
      notifyToast(
        imported > 0
          ? `已导入 ${imported}/${entries.length} 条占位符 JSON 规则`
          : '未匹配到当前文档的占位符，请核对 JSON 键名',
        { tone: imported > 0 ? 'success' : 'warning' },
      );
    } catch (err) {
      notifyToast(`导入 JSON 规则失败：${(err as Error).message || '格式错误'}`, { tone: 'error' });
    }
  }

  function handleExportPlaceholderRulesJson() {
    const target = placeholders.filter((s) => Boolean(s.placeholder_key) || Boolean(s.has_custom_rule));
    const list = target.length ? target : placeholders;
    const exported: Record<string, PlaceholderSlotRulePayload> = {};
    for (const slot of list) {
      const key = slot.placeholder_key || slot.label || slot.slot_id;
      exported[key] = sanitizePlaceholderRulePayload({ ...slot, filename: office.filename || slot.filename });
    }
    const blob = new Blob([JSON.stringify(exported, null, 2)], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${run.workflow || 'report'}-placeholder-rules.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    notifyToast(`已导出 ${Object.keys(exported).length} 条占位符规则 JSON`, { tone: 'success' });
  }

  async function handleSyncChartsInline() {
    if (chartSyncing || locked || !office.workbook) return;
    setChartSyncing(true);
    try {
      await office.refreshChartsFromWorkbook();
      if (/\.(docx|pptx)$/i.test(office.filename) && office.previewInfo?.available !== false) {
        void office.triggerPreviewRender(true);
      }
      notifyToast(`已从底稿「${office.workbook}」同步图表并刷新预览`, { tone: 'success' });
    } catch (err) {
      setError((err as Error).message || '底稿图表同步失败');
    } finally {
      setChartSyncing(false);
    }
  }

  if (run.final === 'invalidated') {
    return <StateView variant="error" title="定稿文件校验失败，请核对原件" />;
  }

  const displayTitle = seriesHeader?.workflowName || title;
  const showOutlinePane = layoutPrefs.layout === 'three_pane' && !layoutPrefs.leftCollapsed;
  const showAssistantPane = layoutPrefs.layout === 'split_agent' || !layoutPrefs.rightCollapsed;
  const gridClass = [
    'rwb-report-editor',
    'rwb-re-dual-grid',
    `is-layout-${layoutPrefs.layout}`,
    !showOutlinePane ? 'is-left-collapsed' : '',
    !showAssistantPane ? 'is-right-collapsed' : '',
  ]
    .filter(Boolean)
    .join(' ');
  const activeSelectionText = office.currentItem
    ? office.changes[office.currentItem.id]?.value ?? office.currentItem.value
    : '';

  return (
    <div className="rwb-re-studio rwb-stack-sm" data-report-studio-shell="">
      <ReaderStudioTopBar
        displayTitle={displayTitle}
        run={run}
        filename={office.filename}
        seriesHeader={seriesHeader}
        canvasMode={canvasMode}
        onCanvasModeChange={setCanvasMode}
        pendingEditCount={companion.pendingEditableOps.length}
        applyingOps={Boolean(companion.applyingOpId)}
        onAcceptAllOps={() => void companion.acceptOps(companion.pendingEditableOps)}
        onRejectAllOps={() => companion.rejectOps(companion.pendingEditableOps.map((o) => o.op_id))}
        openingOffice={openingOffice}
        onOpenInOffice={() => void handleOpenInOffice()}
        exportCapabilities={exportCapabilities}
        exportingFormat={exportingFormat}
        onOpenExportMenu={loadExportCapabilities}
        onModernExport={(fmt, saveArtifact) => void handleModernExport(fmt, saveArtifact)}
        locked={locked}
        dirtyCount={office.dirtyCount}
        saving={busy}
        onSave={() =>
          void perform(async () => {
            await office.saveOffice();
            if (/\.(docx|pptx)$/i.test(office.filename) && office.previewInfo?.available !== false) {
              void office.triggerPreviewRender(true);
            }
          })
        }
        onOpenDelivery={() => {
          setRightTab('delivery');
          if (layoutPrefs.rightCollapsed) updateLayoutPrefs({ rightCollapsed: false });
        }}
        showOutlinePane={showOutlinePane}
        onToggleOutline={() => updateLayoutPrefs({ leftCollapsed: showOutlinePane })}
        showAssistantPane={showAssistantPane}
        onToggleAssistant={() => updateLayoutPrefs({ rightCollapsed: showAssistantPane })}
      />

      {error && <StatusBanner tone="danger">{error}</StatusBanner>}
      {notice && <StatusBanner tone="info">{notice}</StatusBanner>}
      {run.notes && <StatusBanner tone="info">审阅意见 · {run.notes}</StatusBanner>}
      <ReaderConflictBanner office={office} onRunChange={setRun} onPerform={(fn) => void perform(fn)} />

      <div className={gridClass} data-editor-layout={layoutPrefs.layout} data-editor-scenario={scenario}>
        <ReaderOutlineRail
          showOutlinePane={showOutlinePane}
          locked={locked}
          disabled={busy || office.syncing}
          office={office}
          filenames={filenames}
          placeholders={placeholders}
          placeholdersLoading={placeholdersLoading}
          onSelectGroup={(nextGroup) => {
            office.setGroup(nextGroup);
            if (!(office.isSpreadsheet && !nextGroup.startsWith('图表'))) {
              setCanvasMode((prev) => (prev === 'split' ? 'split' : 'edit'));
            }
          }}
          onUploadWorkbook={(input) => void perform(() => office.uploadWorkbook(input))}
          onOpenPlaceholderRule={(slot) => setActiveRuleSlot(slot)}
          onAskFinGPT={({ objectId, label, isPlaceholder }) => {
            if (objectId) office.locateObject(objectId);
            setRightTab('ai');
            if (layoutPrefs.rightCollapsed) updateLayoutPrefs({ rightCollapsed: false });
            setFingptFocusSeed({
              seq: Date.now(),
              label,
              prompt: isPlaceholder ? `/rerun 请结合最新底稿撰写 ${label}：` : `/polish 请优化「${label}」：`,
            });
          }}
          onRefreshPlaceholders={() => void loadPlaceholders()}
          batchFill={batchFill}
          onBatchFill={() => void handleBatchFillPlaceholders(false)}
          onRetryFailedBatchFill={() => void handleBatchFillPlaceholders(true)}
          onStopBatchFill={() => {
            batchCancelRef.current = true;
          }}
          onImportPlaceholderJson={(f) => void handleImportPlaceholderRulesJson(f)}
          onExportPlaceholderJson={handleExportPlaceholderRulesJson}
          onToggleCollapse={() => updateLayoutPrefs({ leftCollapsed: showOutlinePane })}
        />

        <section className="rwb-report-page">
          <ReportReaderCanvas
            title={displayTitle}
            period={run.period}
            office={office}
            filenames={filenames}
            canvasMode={canvasMode}
            locked={locked}
            frozen={frozen}
            pendingOps={companion.pendingOps}
            applyingOpId={companion.applyingOpId}
            pulsedOpId={companion.pulsedOpId}
            onAcceptOp={(op) => void companion.acceptOps([op])}
            onRejectOp={(opId) => companion.rejectOps([opId])}
            onDismissComment={(opId) => companion.rejectOps([opId])}
            onOpenSlotRuleByObject={openSlotRuleByObject}
            chartSyncing={chartSyncing}
            onSyncCharts={() => void handleSyncChartsInline()}
            onAskFinGPT={({ objectId, label, prompt }) => {
              if (objectId) office.locateObject(objectId);
              setRightTab('ai');
              if (layoutPrefs.rightCollapsed) updateLayoutPrefs({ rightCollapsed: false });
              setFingptFocusSeed({ seq: Date.now(), label, prompt });
            }}
          />
        </section>

        {showAssistantPane && (
          <ReportClaudeSidebar
            api={api}
            base={base}
            run={run}
            docKey={docKey}
            filename={office.filename}
            fileUrl={office.officeUrl}
            file={office.file}
            activeItemId={office.active}
            activeItemLabel={office.currentItem?.label || ''}
            activeParagraphIndex={office.currentParagraphIndex}
            activeSelectionText={activeSelectionText}
            activeSectionLabel={office.currentItem?.group || office.group || ''}
            harnesses={companion.harnesses}
            selectedHarnessId={companion.selectedHarnessId}
            onSelectHarness={companion.setSelectedHarnessId}
            tab={rightTab}
            onTabChange={setRightTab}
            turns={companion.turns}
            onTurnsChange={companion.setTurns}
            opDecisions={companion.opDecisions}
            applyingOps={Boolean(companion.applyingOpId)}
            locked={locked}
            frozen={frozen}
            dirtyCount={office.dirtyCount}
            officePending={office.officePending}
            notes={notes}
            onNotesChange={setNotes}
            onReview={(d) => void perform(() => handleReview(d))}
            history={history}
            filenames={filenames}
            versions={versions}
            books={office.books}
            workbook={office.workbook}
            onSelectWorkbook={office.setBook}
            onRefreshChartsFromWorkbook={() => void perform(() => office.refreshChartsFromWorkbook())}
            onOfficeSyncBusy={office.setSyncing}
            onOfficeSyncPending={office.setOfficePending}
            onOfficeSynced={async (updated) => {
              setRun(updated);
              await office.readOffice();
              setNotice('本机 Office 修改已同步');
            }}
            smartUpdateBusy={office.smartUpdateBusy}
            onSmartImpact={(itemId, action) => void office.applySmartImpact(itemId, action)}
            onClearSelection={() => office.setActive('')}
            onLocateOp={(opId) => {
              setCanvasMode('edit');
              companion.locateOp(opId);
            }}
            onLocateObject={(objectId) => {
              if (office.locateObject(objectId)) setCanvasMode('edit');
            }}
            onAcceptOps={(ops, turnId) => void companion.acceptOps(ops, turnId)}
            onRejectOps={companion.rejectOps}
            onOpenCorrection={(prefill) => {
              setCorrectionPrefill(prefill);
              setCorrectionOpen(true);
            }}
            onMutated={async () => {
              await office.readOffice();
            }}
            onBatchFill={() => void handleBatchFillPlaceholders(false)}
            onModernExport={(format) => void handleModernExport(format, false)}
            exportingFormat={exportingFormat}
            focusSeed={fingptFocusSeed}
          />
        )}
      </div>

      <PlaceholderRulePanel
        open={Boolean(activeRuleSlot)}
        api={api}
        runId={run.id}
        filename={office.filename}
        revision={office.file?.revision || ''}
        slot={activeRuleSlot}
        allSlots={placeholders}
        harnesses={companion.harnesses}
        defaultHarnessId={companion.selectedHarnessId}
        locked={locked}
        onSelectSlot={(nextSlot) => {
          setActiveRuleSlot(nextSlot);
          if (nextSlot.object_id) office.locateObject(nextSlot.object_id);
        }}
        onImportJson={(f) => void handleImportPlaceholderRulesJson(f)}
        onExportJson={handleExportPlaceholderRulesJson}
        onClose={() => setActiveRuleSlot(null)}
        onSaved={async () => {
          await loadPlaceholders();
        }}
        onApplied={async (updatedRun) => {
          if (updatedRun) setRun(updatedRun);
          await office.readOffice();
          await loadPlaceholders();
          if (/\.(docx|pptx)$/i.test(office.filename) && office.previewInfo?.available !== false) {
            void office.triggerPreviewRender(true);
          }
        }}
      />

      <ReportCorrectionCenterModal
        open={correctionOpen}
        api={api}
        runId={run.id}
        runTitle={displayTitle}
        isFinalized={run.final === 'finalized'}
        initialEvent={correctionPrefill}
        onClose={() => setCorrectionOpen(false)}
        onApplied={() => {
          void office.readOffice();
        }}
        onDerivedRevision={(newRunId, workflowId) => {
          setCorrectionOpen(false);
          const params = new URLSearchParams({ run: newRunId, tab: 'production', view: 'edit' });
          window.location.hash = `#/reports/${encodeURIComponent(workflowId || run.workflow)}?${params.toString()}`;
        }}
        onJumpToDelivery={() => {
          setCorrectionOpen(false);
          setRightTab('delivery');
          if (layoutPrefs.rightCollapsed) updateLayoutPrefs({ rightCollapsed: false });
        }}
      />
    </div>
  );
}
