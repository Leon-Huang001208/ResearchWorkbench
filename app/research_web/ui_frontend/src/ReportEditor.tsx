import { useEffect, useMemo, useRef, useState } from 'react';
import { StateView, StatusBanner, notifyToast } from './components';
import {
  editorScenarioKey,
  getOfficeManifestUrl,
  openRunInOffice,
  reportRequest,
  type CorrectionEventInput,
  type Period,
} from './report-editor-api';
import { ReportCorrectionCenterModal } from './reports/ReportCorrectionCenterModal';
import {
  OfficeAddinSetupModal,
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
  const [addinSetupOpen, setAddinSetupOpen] = useState(false);
  const [correctionOpen, setCorrectionOpen] = useState(false);
  const [correctionPrefill, setCorrectionPrefill] = useState<Partial<CorrectionEventInput> | undefined>(undefined);
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [rightTab, setRightTab] = useState<SidebarTab>('ai');
  const initialPrimaryFile =
    initial.editor?.assignment?.filename ||
    filenames.find((name) => /\.(docx|pptx|md|markdown)$/i.test(name)) ||
    filenames[0] ||
    '';
  const [canvasMode, setCanvasMode] = useState<'edit' | 'pdf'>(() =>
    /\.(docx|pptx)$/i.test(initialPrimaryFile) ? 'pdf' : 'edit',
  );
  const [previewFallbackHint, setPreviewFallbackHint] = useState(false);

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

  // Gracefully fall back to 文本修订 when LibreOffice is unavailable
  useEffect(() => {
    if (canvasMode === 'pdf' && office.previewInfo && !office.previewInfo.available) {
      setCanvasMode('edit');
      setPreviewFallbackHint(true);
    }
  }, [canvasMode, office.previewInfo]);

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
      notifyToast(`已在 ${res.app} 中打开 ${res.filename}`, { tone: 'success' });
    } catch (err) {
      notifyToast((err as Error).message || '本机未检测到 Microsoft Office', { tone: 'info' });
      setAddinSetupOpen(true);
    } finally {
      setOpeningOffice(false);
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
        onOpenAddinSetup={() => setAddinSetupOpen(true)}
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
        showAssistantPane={showAssistantPane}
        onToggleAssistant={() => updateLayoutPrefs({ rightCollapsed: showAssistantPane })}
      />

      {error && <StatusBanner tone="danger">{error}</StatusBanner>}
      {notice && <StatusBanner tone="info">{notice}</StatusBanner>}
      {previewFallbackHint && canvasMode === 'edit' && (
        <StatusBanner tone="info">当前环境未安装 LibreOffice，已自动切换至文本修订视图</StatusBanner>
      )}
      {run.notes && <StatusBanner tone="info">审阅意见 · {run.notes}</StatusBanner>}
      <ReaderConflictBanner office={office} onRunChange={setRun} onPerform={(fn) => void perform(fn)} />

      <div className={gridClass} data-editor-layout={layoutPrefs.layout} data-editor-scenario={scenario}>
        <ReaderOutlineRail
          showOutlinePane={showOutlinePane}
          locked={locked}
          disabled={busy || office.syncing}
          office={office}
          onSelectGroup={(nextGroup) => {
            office.setGroup(nextGroup);
            setCanvasMode('edit');
          }}
          onUploadWorkbook={(input) => void perform(() => office.uploadWorkbook(input))}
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
          />
        )}
      </div>

      <OfficeAddinSetupModal
        open={addinSetupOpen}
        manifestUrl={getOfficeManifestUrl(api, typeof window !== 'undefined' ? window.location.origin : undefined)}
        onClose={() => setAddinSetupOpen(false)}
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
