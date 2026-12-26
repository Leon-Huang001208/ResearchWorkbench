import { useRef, useState } from 'react';
import { Badge, Button, notifyToast } from '../../components';
import { ShellIcon } from '../../icons';
import '../../styles/report-r4-flow.css';

export type StudioStageId = 'data' | 'draft' | 'review' | 'finalize';
export type StudioStageState = 'completed' | 'active' | 'blocked' | 'pending';

export interface StudioStageItem {
  id: StudioStageId;
  num: string;
  label: string;
  status: StudioStageState;
}

export interface WindWorkbookBlockerInfo {
  blocked: boolean;
  reason_code?: string;
  expected_workbooks?: string[];
  missing_workbooks?: string[];
  attached_workbooks?: string[];
  can_drag_drop_resume?: boolean;
  resume_ready?: boolean;
  host_wind_available?: boolean;
  message?: string;
}

export interface StudioCorrectionAlertInfo {
  kind: 'invalidated' | 'correction_review' | 'source_updated';
  summary: string;
  affectedCount?: number;
  wholeReportReview?: boolean;
  primaryObjectId?: string;
  primaryLocator?: string;
}

export interface StudioComplianceBlockerItem {
  code: string;
  label: string;
  location?: string;
  object_id?: string;
  severity?: 'blocker' | 'warning';
}

export interface StudioStageProgressBarProps {
  runStatus?: string;
  finalizationStatus?: string;
  dataStatus?: string;
  hasArtifacts?: boolean;
  isFinalized?: boolean;
  stages?: StudioStageItem[];
  activeStage?: StudioStageId;
  onSelectStage?: (stage: StudioStageId) => void;
  workbookBlocker?: WindWorkbookBlockerInfo | null;
  uploadingWorkbook?: boolean;
  onUploadWorkbookResume?: (files: FileList | File[]) => Promise<unknown> | void;
  correctionAlert?: StudioCorrectionAlertInfo | null;
  complianceBlockers?: StudioComplianceBlockerItem[];
  onJumpToTarget?: (objectId: string) => void;
  onRerunSlot?: (objectId: string) => void;
  onDeriveRevision?: () => void;
  onOpenCorrectionCenter?: () => void;
  onOpenFinalizeDrawer?: () => void;
  onOpenGovernanceDrawer?: () => void;
  scheduledAutoDraftEnabled?: boolean;
}

export function resolveStudioStages(input: {
  runStatus?: string;
  finalizationStatus?: string;
  dataStatus?: string;
  hasArtifacts?: boolean;
  workbookBlocked?: boolean;
}): { currentStage: StudioStageId; stages: StudioStageItem[] } {
  const status = String(input.runStatus || '').toLowerCase();
  const isFinal = String(input.finalizationStatus || '').toLowerCase() === 'finalized';
  const blocked = Boolean(input.workbookBlocked || status === 'blocked_data' || input.dataStatus === 'blocked_data');
  const hasArtifacts = Boolean(input.hasArtifacts);

  let currentStage: StudioStageId = 'data';
  let states: [StudioStageState, StudioStageState, StudioStageState, StudioStageState] = [
    'active',
    'pending',
    'pending',
    'pending',
  ];

  if (isFinal) {
    currentStage = 'finalize';
    states = ['completed', 'completed', 'completed', 'completed'];
  } else if (status === 'awaiting_review') {
    currentStage = 'review';
    states = [blocked ? 'blocked' : 'completed', 'completed', 'active', 'pending'];
  } else if (blocked) {
    currentStage = 'data';
    states = ['blocked', 'pending', 'pending', 'pending'];
  } else if (hasArtifacts || status === 'running' || status === 'completed' || status === 'revision_requested') {
    currentStage = 'draft';
    states = ['completed', 'active', 'pending', 'pending'];
  }

  const defs: Array<[StudioStageId, string, string]> = [
    ['data', '1', '数据'],
    ['draft', '2', '成稿'],
    ['review', '3', '审阅'],
    ['finalize', '4', '定稿'],
  ];

  return {
    currentStage,
    stages: defs.map(([id, num, label], idx) => ({
      id,
      num,
      label,
      status: states[idx],
    })),
  };
}

export function StudioStageProgressBar({
  runStatus,
  finalizationStatus,
  dataStatus,
  hasArtifacts,
  isFinalized = false,
  stages: providedStages,
  activeStage,
  onSelectStage,
  workbookBlocker,
  uploadingWorkbook = false,
  onUploadWorkbookResume,
  correctionAlert,
  complianceBlockers = [],
  onJumpToTarget,
  onRerunSlot,
  onDeriveRevision,
  onOpenCorrectionCenter,
  onOpenFinalizeDrawer,
  onOpenGovernanceDrawer,
  scheduledAutoDraftEnabled = false,
}: StudioStageProgressBarProps) {
  const dropInputRef = useRef<HTMLInputElement | null>(null);
  const [dragOver, setDragOver] = useState(false);

  const resolved = resolveStudioStages({
    runStatus,
    finalizationStatus,
    dataStatus,
    hasArtifacts,
    workbookBlocked: Boolean(workbookBlocker?.blocked),
  });
  const stageItems = providedStages && providedStages.length === 4 ? providedStages : resolved.stages;
  const currentStage = activeStage || resolved.currentStage;

  const showWindDropzone = Boolean(
    workbookBlocker?.blocked && !isFinalized && workbookBlocker.can_drag_drop_resume !== false,
  );
  const hardComplianceBlockers = complianceBlockers.filter((b) => b.severity !== 'warning');
  const showCorrectionStrip = Boolean(correctionAlert);
  const showComplianceStrip = hardComplianceBlockers.length > 0;

  async function acceptWorkbookFiles(fileList: FileList | File[]) {
    const arr = Array.from(fileList || []);
    const xlsxFiles = arr.filter((f) => f.name.toLowerCase().endsWith('.xlsx'));
    if (!xlsxFiles.length) {
      notifyToast('请拖入 .xlsx 格式的 Excel 底稿文件', { tone: 'warning' });
      return;
    }
    await onUploadWorkbookResume?.(xlsxFiles);
  }

  const missingNames =
    workbookBlocker?.missing_workbooks?.length
      ? workbookBlocker.missing_workbooks
      : workbookBlocker?.expected_workbooks || [];

  return (
    <div className="rwb-r4-flow-stack" data-r4-studio-stage-shell="">
      {/* 1. Compact 4-stage topbar progress: 数据 → 成稿 → 审阅 → 定稿 */}
      <nav
        className="rwb-r4-stage-bar"
        aria-label="四态生产进度"
        data-r4-stage-progress=""
        data-report-mainline=""
      >
        <div className="rwb-r4-stage-list">
          {stageItems.map((stage, idx) => {
            const isCurrent = stage.id === currentStage || stage.status === 'active';
            const cls = [
              'rwb-r4-stage-btn',
              isCurrent ? 'is-active' : '',
              stage.status === 'completed' ? 'is-completed' : '',
              stage.status === 'blocked' ? 'is-blocked' : '',
            ]
              .filter(Boolean)
              .join(' ');
            return (
              <div
                key={stage.id}
                className="rwb-r4-stage-node"
                data-r4-stage={stage.id}
                data-report-mainline-step={stage.id}
              >
                <button
                  type="button"
                  className={cls}
                  aria-current={isCurrent ? 'step' : undefined}
                  onClick={() => onSelectStage?.(stage.id)}
                >
                  {stage.status === 'completed' ? (
                    <ShellIcon name="checkCircle" className="rwb-r4-stage-icon" />
                  ) : stage.status === 'blocked' ? (
                    <ShellIcon name="warning" className="rwb-r4-stage-icon" />
                  ) : (
                    <span className="rwb-r4-stage-num">{stage.num}</span>
                  )}
                  <span>{stage.label}</span>
                </button>
                {idx < stageItems.length - 1 ? (
                  <span className="rwb-r4-stage-sep" aria-hidden="true">
                    →
                  </span>
                ) : null}
              </div>
            );
          })}
        </div>

        <div className="rwb-r4-stage-meta">
          <Badge size="sm" tone={scheduledAutoDraftEnabled ? 'info' : 'neutral'}>
            {scheduledAutoDraftEnabled ? '定时出草稿已开启' : '手动一键出稿'}
          </Badge>
          {onOpenFinalizeDrawer ? (
            <Button
              size="sm"
              variant={isFinalized ? 'secondary' : 'primary'}
              data-r4-open-finalize=""
              onClick={onOpenFinalizeDrawer}
            >
              <ShellIcon name="check" />
              <span>{isFinalized ? '交付推送' : '定稿与交付'}</span>
            </Button>
          ) : null}
          {onOpenGovernanceDrawer ? (
            <Button
              size="sm"
              variant="ghost"
              data-r4-open-governance=""
              onClick={onOpenGovernanceDrawer}
            >
              <ShellIcon name="settings" />
              <span>流程与治理</span>
            </Button>
          ) : null}
        </div>
      </nav>

      {/* 2. Missing Wind .xlsx single-card drag-drop upload-and-resume strip (ONLY when blocked) */}
      {showWindDropzone ? (
        <section
          className={`rwb-r4-wind-dropzone${dragOver ? ' is-dragover' : ''}`}
          aria-label="拖入最新 Wind 底稿续跑"
          data-r4-wind-dropzone=""
          onDragOver={(e) => {
            e.preventDefault();
            if (!dragOver) setDragOver(true);
          }}
          onDragLeave={(e) => {
            e.preventDefault();
            setDragOver(false);
          }}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(false);
            if (e.dataTransfer?.files?.length) {
              void acceptWorkbookFiles(e.dataTransfer.files);
            }
          }}
        >
          <input
            ref={dropInputRef}
            type="file"
            hidden
            accept=".xlsx"
            data-r4-wind-file-input=""
            onChange={(e) => {
              if (e.target.files?.length) {
                void acceptWorkbookFiles(e.target.files);
                e.target.value = '';
              }
            }}
          />
          <div className="rwb-r4-wind-copy">
            <ShellIcon name="upload" className="rwb-r4-wind-icon" />
            <div className="rwb-r4-wind-text">
              <p className="rwb-r4-wind-title">
                拖入最新 .xlsx 底稿继续
                {missingNames.length ? `（缺少：${missingNames.join('、')}）` : ''}
              </p>
              <p className="rwb-r4-wind-sub">
                {workbookBlocker?.message ||
                  '当前期次依赖 Windows 端刷好的 Wind Excel 底稿，补传校验通过后即可从当前卡点无缝续跑。'}
              </p>
            </div>
          </div>
          <div className="rwb-r4-wind-actions">
            <Button
              size="sm"
              variant="primary"
              pending={uploadingWorkbook}
              data-r4-wind-upload-btn=""
              onClick={() => dropInputRef.current?.click()}
            >
              <ShellIcon name="shareUp" />
              <span>选择 .xlsx 并续跑</span>
            </Button>
          </div>
        </section>
      ) : null}

      {/* 3. On-demand single-line R29 source-correction alert banner (ONLY when triggered) */}
      {showCorrectionStrip && correctionAlert ? (
        <div
          className={`rwb-r4-alert-strip ${correctionAlert.kind === 'invalidated' ? 'is-danger' : 'is-warning'}`}
          role="alert"
          data-r4-correction-alert={correctionAlert.kind}
        >
          <div className="rwb-r4-alert-main">
            <ShellIcon name="warning" className="rwb-r4-alert-icon" />
            <span className="rwb-r4-alert-text" data-tooltip={correctionAlert.summary}>
              {correctionAlert.summary}
              {typeof correctionAlert.affectedCount === 'number' && correctionAlert.affectedCount > 0
                ? ` · 影响 ${correctionAlert.affectedCount} 处`
                : ''}
            </span>
          </div>
          <div className="rwb-r4-alert-actions">
            {correctionAlert.primaryObjectId && onJumpToTarget ? (
              <Button
                size="sm"
                variant="ghost"
                data-r4-corr-jump=""
                onClick={() => onJumpToTarget(correctionAlert.primaryObjectId!)}
              >
                定位段落
              </Button>
            ) : null}
            {isFinalized ? (
              <Button
                size="sm"
                variant="secondary"
                data-r4-corr-derive=""
                onClick={() => (onDeriveRevision || onOpenCorrectionCenter)?.()}
              >
                派生新修订版
              </Button>
            ) : correctionAlert.primaryObjectId && onRerunSlot ? (
              <Button
                size="sm"
                variant="secondary"
                data-r4-corr-rerun=""
                onClick={() => onRerunSlot(correctionAlert.primaryObjectId!)}
              >
                单节重跑
              </Button>
            ) : onOpenCorrectionCenter ? (
              <Button
                size="sm"
                variant="secondary"
                data-r4-corr-open=""
                onClick={onOpenCorrectionCenter}
              >
                处理来源更正
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* 4. On-demand single-line compliance / placeholder hard-blocker alert banner (ONLY when triggered) */}
      {showComplianceStrip ? (
        <div
          className="rwb-r4-alert-strip is-danger"
          role="alert"
          data-r4-compliance-alert=""
        >
          <div className="rwb-r4-alert-main">
            <ShellIcon name="errorCircle" className="rwb-r4-alert-icon" />
            <span
              className="rwb-r4-alert-text"
              data-tooltip={hardComplianceBlockers.map((b) => b.label).join('；')}
            >
              合规与完整性硬拦截（{hardComplianceBlockers.length} 项）：{hardComplianceBlockers[0].label}
            </span>
          </div>
          <div className="rwb-r4-alert-actions">
            {hardComplianceBlockers[0].object_id && onJumpToTarget ? (
              <Button
                size="sm"
                variant="secondary"
                data-r4-compliance-jump=""
                onClick={() => onJumpToTarget(hardComplianceBlockers[0].object_id!)}
              >
                直达修复
              </Button>
            ) : onOpenFinalizeDrawer ? (
              <Button
                size="sm"
                variant="secondary"
                data-r4-compliance-inspect=""
                onClick={onOpenFinalizeDrawer}
              >
                查看拦截项
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
