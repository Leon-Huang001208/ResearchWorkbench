import React from 'react';
import { ShellIcon } from '../../../icons';
import type { DeterministicRulesIssue, DraftFile, Period } from '../../../report-editor-api';
import type { CompanionTurnV3 } from '../report-companion-tokens';
import { collectPendingEditOps, type OpDecision, type SidebarTab } from './sidebarHelpers';

export interface SidebarReviewTabProps {
  run: Period;
  file?: DraftFile;
  turns: CompanionTurnV3[];
  opDecisions: Record<string, OpDecision>;
  locked: boolean;
  frozen: boolean;
  dirtyCount: number;
  officePending: boolean;
  notes: string;
  onNotesChange: (val: string) => void;
  onReview: (decision: 'submit' | 'approve' | 'reject') => void;
  onTabChange: (next: SidebarTab) => void;
  onBatchFill?: () => void;
  quickChecking: boolean;
  quickCheckDone: boolean;
  quickIssues: DeterministicRulesIssue[];
  onQuickCheck: () => void;
  onLocateObject: (objectId: string) => void;
  onAskAiFixIssue: (issue: DeterministicRulesIssue) => void;
  smartUpdateSlot: React.ReactNode;
  detailsContent: React.ReactNode;
}

export function SidebarReviewTab({
  run,
  file,
  turns,
  opDecisions,
  locked,
  frozen,
  dirtyCount,
  officePending,
  notes,
  onNotesChange,
  onReview,
  onTabChange,
  onBatchFill,
  quickChecking,
  quickCheckDone,
  quickIssues,
  onQuickCheck,
  onLocateObject,
  onAskAiFixIssue,
  smartUpdateSlot,
  detailsContent,
}: SidebarReviewTabProps) {
  const unfilledPlaceholders = (file?.items || []).filter(
    (it) => it.kind === 'text' && /\{\{[^}]+\}\}/.test(it.value || ''),
  ).length;
  const pendingReviewEdits = collectPendingEditOps(turns, opDecisions).length;

  return (
    <div className="rwb-claude-body" data-review-pane="">
      <div className="rwb-claude-scroll-pane rwb-stack-md">
        <section className="rwb-review-checklist-block rwb-stack-xs">
          <h3 className="rwb-review-kicker">定稿前检查</h3>
          <div className="rwb-review-checklist">
            <div className="rwb-review-check-row">
              <div className="rwb-review-check-copy">
                <span className="rwb-review-check-label">内容完整度</span>
                <span
                  className={`rwb-review-check-val rwb-mono-num${
                    unfilledPlaceholders > 0 ? ' is-warn' : ' is-ok'
                  }`}
                >
                  {unfilledPlaceholders > 0 ? `尚有 ${unfilledPlaceholders} 处待填` : '全部占位符已填'}
                </span>
              </div>
              {unfilledPlaceholders > 0 && !locked && onBatchFill ? (
                <button
                  type="button"
                  className="rwb-review-inline-btn"
                  disabled={frozen}
                  onClick={onBatchFill}
                >
                  AI 填稿
                </button>
              ) : (
                <span className="rwb-review-check-done" aria-hidden="true">
                  <ShellIcon name="check" />
                </span>
              )}
            </div>

            <div className="rwb-review-check-row">
              <div className="rwb-review-check-copy">
                <span className="rwb-review-check-label">AI 修订确认</span>
                <span
                  className={`rwb-review-check-val rwb-mono-num${
                    pendingReviewEdits > 0 ? ' is-warn' : ' is-ok'
                  }`}
                >
                  {pendingReviewEdits > 0 ? `${pendingReviewEdits} 处待确认` : '无待确认修改'}
                </span>
              </div>
              {pendingReviewEdits > 0 ? (
                <button
                  type="button"
                  className="rwb-review-inline-btn"
                  onClick={() => onTabChange('ai')}
                >
                  去处理
                </button>
              ) : (
                <span className="rwb-review-check-done" aria-hidden="true">
                  <ShellIcon name="check" />
                </span>
              )}
            </div>

            <div className="rwb-review-check-row">
              <div className="rwb-review-check-copy">
                <span className="rwb-review-check-label">数据与口径核对</span>
                <span
                  className={`rwb-review-check-val rwb-mono-num${
                    quickIssues.length > 0 ? ' is-warn' : quickCheckDone ? ' is-ok' : ''
                  }`}
                >
                  {quickIssues.length > 0
                    ? `发现 ${quickIssues.length} 处需核对`
                    : quickCheckDone
                      ? '数字与期间校验通过'
                      : '核对数字、单位与统计期间'}
                </span>
              </div>
              <button
                type="button"
                className="rwb-review-inline-btn"
                data-quick-review-check=""
                disabled={quickChecking}
                onClick={onQuickCheck}
              >
                {quickChecking ? '检查中…' : quickCheckDone ? '重检' : '一键检查'}
              </button>
            </div>
          </div>

          {quickIssues.length > 0 && (
            <div className="rwb-stack-xs rwb-review-issue-list">
              {quickIssues.map((issue, idx) => (
                <div key={`${issue.location || idx}-${idx}`} className="rwb-review-flat-row rwb-stack-xs">
                  <div className="rwb-review-row-head">
                    <strong className="rwb-review-issue-title">
                      {issue.location || '正文核对'}
                    </strong>
                    <div className="rwb-claude-op-actions">
                      {issue.object_id && (
                        <button
                          type="button"
                          className="rwb-claude-op-act"
                          onClick={() => onLocateObject(issue.object_id!)}
                        >
                          定位
                        </button>
                      )}
                      {!locked && (
                        <button
                          type="button"
                          className="rwb-claude-op-act is-accept"
                          onClick={() => onAskAiFixIssue(issue)}
                        >
                          AI 修
                        </button>
                      )}
                    </div>
                  </div>
                  <p className="rwb-muted-sm">{issue.description}</p>
                </div>
              ))}
            </div>
          )}
        </section>

        {smartUpdateSlot}

        <details className="rwb-re-collapse">
          <summary>
            <span>审阅记录与合规规则</span>
            <ShellIcon name="chevronDown" />
          </summary>
          <div className="rwb-re-meta-body rwb-stack-md">{detailsContent}</div>
        </details>
      </div>

      {!locked && (
        <div className="rwb-claude-dock rwb-review-decision-dock">
          {run.status === 'awaiting_review' && (
            <textarea
              className="rwb-review-note-input"
              rows={2}
              disabled={frozen}
              placeholder="填写审阅意见或退回原因（可选）"
              value={notes}
              onChange={(e) => onNotesChange(e.target.value)}
            />
          )}
          {run.status !== 'awaiting_review' && unfilledPlaceholders > 0 && (
            <p className="rwb-review-dock-hint rwb-mono-num">
              尚有 {unfilledPlaceholders} 处待填，可先补全或直接送审
            </p>
          )}
          <div className="rwb-review-decision-bar">
            {run.status !== 'awaiting_review' ? (
              <button
                type="button"
                className="rwb-claude-status-btn is-primary rwb-review-decision-full"
                disabled={frozen || Boolean(dirtyCount) || officePending}
                onClick={() => onReview('submit')}
              >
                提交审阅
              </button>
            ) : (
              <>
                <button
                  type="button"
                  className="rwb-claude-status-btn"
                  disabled={frozen || Boolean(dirtyCount) || officePending}
                  onClick={() => onReview('reject')}
                >
                  退回修改
                </button>
                <button
                  type="button"
                  className="rwb-claude-status-btn is-primary"
                  disabled={frozen || Boolean(dirtyCount) || officePending}
                  onClick={() => onReview('approve')}
                >
                  批准定稿
                </button>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
