import { useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, SegmentedControl } from '../../../components';
import { ShellIcon } from '../../../icons';
import type { ModernExportCapabilities, Period } from '../../../report-editor-api';
import { isSpreadsheetFilename, type ReaderSeriesHeader } from './reader-types';

function formatIsoDate(sec: number): string {
  const d = new Date(sec * 1000);
  if (Number.isNaN(d.getTime())) return '';
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function formatHm(sec: number): string {
  const d = new Date(sec * 1000);
  if (Number.isNaN(d.getTime())) return '';
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

function normalizePeriodLabel(rawPeriod: string | undefined, updatedSec: number): string {
  const trimmed = (rawPeriod || '').trim();
  if (!trimmed) return formatIsoDate(updatedSec) || '未命名期次';
  const m = trimmed.match(/^(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})$/);
  if (m) {
    return `${m[1]}-${m[2].padStart(2, '0')}-${m[3].padStart(2, '0')}`;
  }
  return trimmed;
}

function buildPeriodSelectOptions(runs: Period[]): Array<[string, string]> {
  const baseLabels = runs.map((item) => normalizePeriodLabel(item.period, item.updated));
  const counts = new Map<string, number>();
  for (const lbl of baseLabels) {
    counts.set(lbl, (counts.get(lbl) || 0) + 1);
  }
  const used = new Map<string, number>();
  return runs.map((item, idx): [string, string] => {
    const base = baseLabels[idx];
    if ((counts.get(base) || 0) <= 1) return [item.id, base];
    const hm = formatHm(item.updated);
    let candidate = hm ? `${base} · ${hm}` : base;
    const seen = (used.get(candidate) || 0) + 1;
    used.set(candidate, seen);
    if (seen > 1) candidate = `${candidate} #${seen}`;
    return [item.id, candidate];
  });
}

function pdfEngineLabel(caps: ModernExportCapabilities | null): string {
  if (!caps) return '探测可用排版引擎…';
  const engine = caps.pdf.primary_engine;
  if (engine === 'typst') return 'Typst 出版级引擎';
  if (engine === 'weasyprint') return 'WeasyPrint HTML-Paged';
  if (engine === 'html_paged_soffice') return 'LibreOffice HTML-Paged（降级）';
  if (engine === 'reportlab') return '内置 ReportLab（降级）';
  return '当前宿主暂无可用 PDF 引擎';
}

function docxEngineLabel(caps: ModernExportCapabilities | null): string {
  if (!caps) return '探测可用 Word 引擎…';
  const engine = caps.docx.primary_engine;
  if (engine === 'pandoc_reference_doc') return 'Pandoc · 机构样式基准';
  return 'python-docx 机构样式（降级）';
}

export function ReaderStudioTopBar({
  displayTitle,
  run,
  filename,
  seriesHeader,
  canvasMode,
  onCanvasModeChange,
  pendingEditCount,
  applyingOps,
  onAcceptAllOps,
  onRejectAllOps,
  openingOffice,
  onOpenInOffice,
  exportCapabilities,
  exportingFormat,
  onOpenExportMenu,
  onModernExport,
  locked,
  dirtyCount,
  saving,
  onSave,
  onOpenDelivery,
  showOutlinePane,
  onToggleOutline,
  showAssistantPane,
  onToggleAssistant,
}: {
  displayTitle: string;
  run: Period;
  filename: string;
  seriesHeader?: ReaderSeriesHeader;
  canvasMode: 'edit' | 'pdf' | 'split';
  onCanvasModeChange: (mode: 'edit' | 'pdf' | 'split') => void;
  pendingEditCount: number;
  applyingOps: boolean;
  onAcceptAllOps: () => void;
  onRejectAllOps: () => void;
  openingOffice: boolean;
  onOpenInOffice: () => void;
  exportCapabilities: ModernExportCapabilities | null;
  exportingFormat: 'pdf' | 'docx' | null;
  onOpenExportMenu: () => void;
  onModernExport: (format: 'pdf' | 'docx', saveAsArtifact: boolean) => void;
  locked: boolean;
  dirtyCount: number;
  saving: boolean;
  onSave: () => void;
  onOpenDelivery: () => void;
  showOutlinePane?: boolean;
  onToggleOutline?: () => void;
  showAssistantPane: boolean;
  onToggleAssistant: () => void;
}) {
  const cancelled = run.status === 'cancelled';
  const isSpreadsheet = isSpreadsheetFilename(filename);
  const [periodMenuOpen, setPeriodMenuOpen] = useState(false);
  const [periodQuery, setPeriodQuery] = useState('');
  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const [moreMenuOpen, setMoreMenuOpen] = useState(false);
  const [saveAsArtifact, setSaveAsArtifact] = useState(false);
  const periodMenuRef = useRef<HTMLDivElement>(null);
  const exportMenuRef = useRef<HTMLDivElement>(null);
  const moreMenuRef = useRef<HTMLDivElement>(null);

  const periodOptions = useMemo(
    () =>
      seriesHeader?.runs?.length
        ? buildPeriodSelectOptions(seriesHeader.runs).map(([value, label]) => ({ value, label }))
        : [],
    [seriesHeader?.runs],
  );
  const filteredPeriodOptions = useMemo(() => {
    const q = periodQuery.trim().toLowerCase();
    return q ? periodOptions.filter((opt) => opt.label.toLowerCase().includes(q)) : periodOptions;
  }, [periodOptions, periodQuery]);
  const activePeriodLabel = useMemo(() => {
    const matched = periodOptions.find((opt) => opt.value === seriesHeader?.activeRunId);
    return matched?.label || normalizePeriodLabel(run.period, run.updated);
  }, [periodOptions, seriesHeader?.activeRunId, run.period, run.updated]);

  useEffect(() => {
    if (!periodMenuOpen && !exportMenuOpen && !moreMenuOpen) return;
    const onPointerDown = (ev: MouseEvent) => {
      if (periodMenuOpen && periodMenuRef.current && !periodMenuRef.current.contains(ev.target as Node)) {
        setPeriodMenuOpen(false);
      }
      if (exportMenuOpen && exportMenuRef.current && !exportMenuRef.current.contains(ev.target as Node)) {
        setExportMenuOpen(false);
      }
      if (moreMenuOpen && moreMenuRef.current && !moreMenuRef.current.contains(ev.target as Node)) {
        setMoreMenuOpen(false);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        setPeriodMenuOpen(false);
        setExportMenuOpen(false);
        setMoreMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [periodMenuOpen, exportMenuOpen, moreMenuOpen]);

  const showStatusBadge = cancelled || locked || run.status === 'awaiting_review';

  return (
    <header className="rwb-report-toolbar rwb-re-studio-bar rwb-re-topbar-44">
      <div className="rwb-action-row rwb-re-title-group">
        {onToggleOutline && (
          <Button
            size="sm"
            variant="ghost"
            data-toggle-outline=""
            aria-label={showOutlinePane ? '收起目录栏' : '展开目录栏'}
            aria-pressed={Boolean(showOutlinePane)}
            data-tooltip={showOutlinePane ? '收起目录栏' : '展开目录栏'}
            onClick={onToggleOutline}
          >
            <ShellIcon name="sidebar" />
          </Button>
        )}
        <a
          className="rwb-re-back-link"
          href="#/reports"
          aria-label="返回报告列表"
          data-tooltip="返回报告列表"
        >
          <ShellIcon name="arrowLeft" />
        </a>
        <h1 className="rwb-re-doc-title">{displayTitle}</h1>
        <span className="rwb-re-crumb-sep" aria-hidden="true">/</span>
        {seriesHeader && periodOptions.length > 0 ? (
          <div className="rwb-re-period-wrap" ref={periodMenuRef} data-editor-period-select="">
            <button
              type="button"
              className="rwb-re-period-trigger rwb-mono-num"
              aria-expanded={periodMenuOpen}
              aria-haspopup="listbox"
              data-period-crumb-trigger=""
              onClick={() => {
                const next = !periodMenuOpen;
                setPeriodMenuOpen(next);
                if (next) {
                  setPeriodQuery('');
                  setExportMenuOpen(false);
                  setMoreMenuOpen(false);
                }
              }}
            >
              <span>{activePeriodLabel}</span>
              <ShellIcon name="chevronDown" />
            </button>
            {periodMenuOpen && (
              <div className="rwb-re-popover rwb-re-period-popover" role="listbox" data-period-popover="">
                {periodOptions.length > 1 && (
                  <div className="rwb-re-popover-search">
                    <ShellIcon name="search" />
                    <input
                      type="search"
                      autoFocus
                      placeholder="搜索期次或日期…"
                      value={periodQuery}
                      onChange={(e) => setPeriodQuery(e.target.value)}
                    />
                  </div>
                )}
                <div className="rwb-re-popover-list">
                  {filteredPeriodOptions.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      role="option"
                      aria-selected={opt.value === seriesHeader.activeRunId}
                      className={`rwb-re-popover-item${opt.value === seriesHeader.activeRunId ? ' is-active' : ''}`}
                      onClick={() => {
                        setPeriodMenuOpen(false);
                        if (opt.value !== seriesHeader.activeRunId) {
                          seriesHeader.onSelectRun(opt.value);
                        }
                      }}
                    >
                      <span className="rwb-mono-num rwb-ellipsis">{opt.label}</span>
                      {opt.value === seriesHeader.activeRunId && <ShellIcon name="check" />}
                    </button>
                  ))}
                  {filteredPeriodOptions.length === 0 && (
                    <div className="rwb-re-popover-empty">无匹配期次</div>
                  )}
                </div>
              </div>
            )}
          </div>
        ) : (
          <span className="rwb-re-period-chip rwb-mono-num">
            {normalizePeriodLabel(run.period, run.updated)}
          </span>
        )}
        {showStatusBadge && (
          <Badge
            size="sm"
            tone={run.final === 'finalized' ? 'success' : run.status === 'awaiting_review' ? 'info' : 'neutral'}
          >
            {cancelled ? '已取消' : locked ? '已定稿' : '待审阅'}
          </Badge>
        )}
      </div>

      <div className="rwb-re-bar-center">
        {!isSpreadsheet && (
          <>
            <SegmentedControl
              label="视图模式"
              hideLegend
              size="sm"
              value={canvasMode === 'edit' ? 'edit' : 'pdf'}
              options={[
                { value: 'pdf', label: '预览' },
                { value: 'edit', label: '修订' },
              ]}
              onChange={(val) => onCanvasModeChange(val as 'edit' | 'pdf')}
            />
            <button
              type="button"
              className={`rwb-re-split-toggle${canvasMode === 'split' ? ' is-active' : ''}`}
              aria-label="双栏对照"
              aria-pressed={canvasMode === 'split'}
              data-canvas-split-toggle=""
              data-tooltip={canvasMode === 'split' ? '退出双栏对照' : '双栏对照（左预览 · 右修订）'}
              onClick={() => onCanvasModeChange(canvasMode === 'split' ? 'pdf' : 'split')}
            >
              <ShellIcon name="splitColumns" />
            </button>
          </>
        )}
      </div>

      <div className="rwb-action-row rwb-re-bar-controls">
        {pendingEditCount > 0 && !locked && (
          <div className="rwb-tc-bulk-pill" data-tc-bulk-bar="">
            <span className="rwb-tc-bulk-count">{pendingEditCount} 处修订</span>
            <button
              type="button"
              className="rwb-tc-btn is-accept"
              disabled={applyingOps}
              data-tc-accept-all=""
              onClick={onAcceptAllOps}
            >
              全部接受
            </button>
            <button
              type="button"
              className="rwb-tc-btn is-reject"
              disabled={applyingOps}
              data-tc-reject-all=""
              onClick={onRejectAllOps}
            >
              全部拒绝
            </button>
          </div>
        )}

        {!locked && dirtyCount > 0 && (
          <Button size="sm" variant="primary" pending={saving} data-studio-save="" onClick={onSave}>
            <ShellIcon name="save" />
            <span>保存 ({dirtyCount})</span>
          </Button>
        )}

        <div className="rwb-modern-export-wrap" ref={exportMenuRef}>
          <Button
            size="sm"
            variant="ghost"
            className="rwb-re-export-btn"
            pending={Boolean(exportingFormat)}
            aria-expanded={exportMenuOpen}
            data-modern-export-trigger=""
            data-tooltip="导出 PDF 或 Word"
            onClick={() => {
              const next = !exportMenuOpen;
              setExportMenuOpen(next);
              if (next) {
                setPeriodMenuOpen(false);
                setMoreMenuOpen(false);
                onOpenExportMenu();
              }
            }}
          >
            <ShellIcon name="download" />
            <span>导出</span>
            <ShellIcon name="chevronDown" />
          </Button>
          {exportMenuOpen && (
            <div className="rwb-modern-export-menu" role="menu" data-modern-export-menu="">
              <button
                type="button"
                role="menuitem"
                className="rwb-modern-export-item"
                disabled={Boolean(exportingFormat)}
                data-export-modern-pdf=""
                onClick={() => {
                  setExportMenuOpen(false);
                  onModernExport('pdf', saveAsArtifact);
                }}
              >
                <span className="rwb-modern-export-title">导出出版级 PDF</span>
                <small className="rwb-modern-export-sub">{pdfEngineLabel(exportCapabilities)}</small>
              </button>
              <button
                type="button"
                role="menuitem"
                className="rwb-modern-export-item"
                disabled={Boolean(exportingFormat)}
                data-export-modern-docx=""
                onClick={() => {
                  setExportMenuOpen(false);
                  onModernExport('docx', saveAsArtifact);
                }}
              >
                <span className="rwb-modern-export-title">导出机构样式 Word</span>
                <small className="rwb-modern-export-sub">{docxEngineLabel(exportCapabilities)}</small>
              </button>
              {!locked && (
                <label className="rwb-modern-export-opt">
                  <input
                    type="checkbox"
                    checked={saveAsArtifact}
                    onChange={(e) => setSaveAsArtifact(e.target.checked)}
                  />
                  <span>同时保存为本期产物</span>
                </label>
              )}
              <button
                type="button"
                role="menuitem"
                className="rwb-modern-export-item is-secondary"
                onClick={() => {
                  setExportMenuOpen(false);
                  onOpenDelivery();
                }}
              >
                <span className="rwb-modern-export-title">打开交付与外发抽屉</span>
                <small className="rwb-modern-export-sub">下载全部产物或配置渠道推送</small>
              </button>
            </div>
          )}
        </div>

        <div className="rwb-modern-export-wrap" ref={moreMenuRef}>
          <Button
            size="sm"
            variant="ghost"
            aria-label="更多操作"
            aria-expanded={moreMenuOpen}
            data-studio-more-trigger=""
            data-tooltip="更多操作"
            onClick={() => {
              const next = !moreMenuOpen;
              setMoreMenuOpen(next);
              if (next) setExportMenuOpen(false);
            }}
          >
            <ShellIcon name="more" />
          </Button>
          {moreMenuOpen && (
            <div className="rwb-modern-export-menu" role="menu" data-studio-more-menu="">
              <button
                type="button"
                role="menuitem"
                className="rwb-modern-export-item"
                disabled={openingOffice}
                data-open-in-office=""
                onClick={() => {
                  setMoreMenuOpen(false);
                  onOpenInOffice();
                }}
              >
                <span className="rwb-modern-export-title">在 Office 中打开 ↗</span>
                <small className="rwb-modern-export-sub">
                  使用本机 Office 打开 {filename || '原文件'}，本地保存后自动检测并同步回写网页端
                </small>
              </button>
              {seriesHeader?.onOpenGovernance && (
                <button
                  type="button"
                  role="menuitem"
                  className="rwb-modern-export-item"
                  data-studio-open-governance=""
                  onClick={() => {
                    setMoreMenuOpen(false);
                    seriesHeader.onOpenGovernance?.();
                  }}
                >
                  <span className="rwb-modern-export-title">流程与治理</span>
                  <small className="rwb-modern-export-sub">管理模板系列、定时草稿与审批配置</small>
                </button>
              )}
            </div>
          )}
        </div>

        <Button
          size="sm"
          variant="ghost"
          aria-label={showAssistantPane ? '收起 FinGPT 侧栏' : '展开 FinGPT 侧栏'}
          aria-pressed={showAssistantPane}
          data-tooltip={showAssistantPane ? '收起 FinGPT 侧栏' : '展开 FinGPT 侧栏'}
          onClick={onToggleAssistant}
        >
          <ShellIcon name="panel" />
        </Button>
      </div>
    </header>
  );
}
