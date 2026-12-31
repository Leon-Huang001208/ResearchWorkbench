import React from 'react';
import { StatusBanner } from '../../../components';
import type { InlineTokenPayload } from '../../../fingpt-m2-types';
import { ShellIcon } from '../../../icons';
import type { ReaderTrackChangeOp } from '../ReportReaderCanvas';
import type { CompanionTurnV3 } from '../report-companion-tokens';
import {
  collectPendingEditOps,
  formatDuration,
  isEditableCompanionOp,
  numericLabel,
  opShortLabel,
  STARTER_ACTIONS,
  type LiveStreamState,
  type OpDecision,
} from './sidebarHelpers';

export interface SidebarAiFeedProps {
  turns: CompanionTurnV3[];
  live: LiveStreamState | null;
  error: string;
  locked: boolean;
  streaming: boolean;
  applyingOps: boolean;
  savingRuleTurnId: string | null;
  opDecisions: Record<string, OpDecision>;
  feedEndRef: React.RefObject<HTMLDivElement | null>;
  composerNode: React.ReactNode;
  renderUserTokens: (tokens: InlineTokenPayload[], fallbackText: string) => React.ReactNode;
  onStageCommand: (command: string, label: string) => void;
  onLocateOp: (opId: string) => void;
  onAcceptOps: (ops: ReaderTrackChangeOp[], turnId?: string) => void;
  onRejectOps: (opIds: string[]) => void;
  onCopyTurn: (text: string) => void;
  onSaveTurnAsRule: (turn: CompanionTurnV3) => void;
}

export function SidebarAiFeed({
  turns,
  live,
  error,
  locked,
  streaming,
  applyingOps,
  savingRuleTurnId,
  opDecisions,
  feedEndRef,
  composerNode,
  renderUserTokens,
  onStageCommand,
  onLocateOp,
  onAcceptOps,
  onRejectOps,
  onCopyTurn,
  onSaveTurnAsRule,
}: SidebarAiFeedProps) {
  const isHome = turns.length === 0 && !live;
  const pendingAllEditOps = collectPendingEditOps(turns, opDecisions);

  return (
    <div className="rwb-claude-body" data-report-claude-sidebar="">
      {error && <StatusBanner tone="danger">{error}</StatusBanner>}

      <div className="rwb-claude-feed">
        {isHome ? (
          <div className="rwb-claude-empty-stage">
            <p className="rwb-claude-empty-note">选中段落或直接输入指令，改动以修订模式呈现</p>
            <div className="rwb-claude-cmd-list">
              {STARTER_ACTIONS.map((item) => (
                <button
                  key={item.title}
                  type="button"
                  className="rwb-claude-cmd-row"
                  disabled={locked || streaming}
                  onClick={() => onStageCommand(item.command, item.title)}
                >
                  <span className="rwb-claude-cmd-icon" aria-hidden="true">
                    <ShellIcon name={item.icon} />
                  </span>
                  <span className="rwb-claude-cmd-title">{item.title}</span>
                  <span className="rwb-claude-cmd-key">{item.command}</span>
                </button>
              ))}
            </div>
          </div>
        ) : (
          <>
            {turns.map((turn) => {
              if (turn.role === 'user') {
                return (
                  <div key={turn.turn_id} className="rwb-claude-user-msg fg-user">
                    {turn.inline_tokens && turn.inline_tokens.length > 0
                      ? renderUserTokens(turn.inline_tokens, turn.content)
                      : turn.content}
                  </div>
                );
              }

              const steps = turn.steps || [];
              const ops = turn.operations || [];
              const editOps = ops.filter(isEditableCompanionOp);
              const commentOps = ops.filter((o) => o.kind === 'word_add_comment');
              const numInfo = numericLabel(turn.numeric_check);
              const dur = formatDuration(turn.duration_ms);
              const lastStepLabel = steps.length
                ? (steps[steps.length - 1].label || '').replace(/^正在调用/, '已调用')
                : '';
              const stepSummary = lastStepLabel
                ? `${lastStepLabel}${dur ? ` · ${dur}` : ''}`
                : dur
                  ? `已完成 · ${dur}`
                  : '';

              return (
                <article key={turn.turn_id} className="rwb-claude-assistant-msg">
                  {steps.length > 0 && (
                    <details className="rwb-claude-step-pill">
                      <summary className="rwb-mono-num">
                        <span>{stepSummary}</span>
                        <ShellIcon name="chevronDown" />
                      </summary>
                      <ul className="rwb-claude-step-list">
                        {steps.map((st, idx) => (
                          <li key={`${turn.turn_id}-st-${idx}`}>
                            <span>{st.label}</span>
                            {st.detail ? <span>· {st.detail}</span> : null}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}

                  {turn.content ? <p className="rwb-claude-reply">{turn.content}</p> : null}

                  {ops.length > 0 && (
                    <div className="rwb-claude-locator-card" data-claude-locator-card="">
                      <div className="rwb-claude-locator-head">
                        <strong className="rwb-mono-num">
                          已提出
                          {editOps.length ? ` ${editOps.length} 处修订` : ''}
                          {editOps.length && commentOps.length ? ' ·' : ''}
                          {commentOps.length ? ` ${commentOps.length} 条批注` : ''}
                        </strong>
                        {numInfo && (
                          <span className={`rwb-tc-num-status is-${numInfo.tone}`}>
                            {numInfo.text}
                          </span>
                        )}
                      </div>

                      <div className="rwb-claude-op-list">
                        {ops.map((op) => {
                          const state = opDecisions[op.op_id] || 'pending';
                          const isEditableOp = isEditableCompanionOp(op);
                          const diffSegs =
                            op.kind === 'word_replace_paragraph' && op.diff_segments?.length
                              ? op.diff_segments
                              : null;
                          return (
                            <div key={op.op_id} className={`rwb-claude-op-block is-${state}`}>
                              <div className="rwb-claude-op-row">
                                <button
                                  type="button"
                                  className={`rwb-claude-ref-chip is-${state}`}
                                  data-locator-op={op.op_id}
                                  onClick={() => onLocateOp(op.op_id)}
                                >
                                  <span className="rwb-ellipsis">{opShortLabel(op)}</span>
                                </button>
                                {isEditableOp && state === 'pending' && !locked && (
                                  <div className="rwb-claude-op-actions">
                                    <button
                                      type="button"
                                      className="rwb-claude-op-act is-accept"
                                      disabled={applyingOps}
                                      data-sidebar-accept-op={op.op_id}
                                      onClick={() =>
                                        onAcceptOps([op as ReaderTrackChangeOp], turn.turn_id)
                                      }
                                    >
                                      接受
                                    </button>
                                    <button
                                      type="button"
                                      className="rwb-claude-op-act"
                                      disabled={applyingOps}
                                      onClick={() => onRejectOps([op.op_id])}
                                    >
                                      拒绝
                                    </button>
                                  </div>
                                )}
                                {state === 'accepted' && (
                                  <span className="rwb-claude-locator-status is-accepted">已写入</span>
                                )}
                                {state === 'rejected' && (
                                  <span className="rwb-claude-locator-status">已忽略</span>
                                )}
                              </div>
                              {diffSegs ? (
                                <p className="rwb-claude-op-diff" data-sidebar-inline-diff="">
                                  {diffSegs.map((seg, sIdx) =>
                                    seg.op === 'del' ? (
                                      <del key={sIdx} className="rwb-tc-del">
                                        {seg.text}
                                      </del>
                                    ) : seg.op === 'ins' ? (
                                      <ins key={sIdx} className="rwb-tc-ins">
                                        {seg.text}
                                      </ins>
                                    ) : (
                                      <span key={sIdx}>{seg.text}</span>
                                    ),
                                  )}
                                </p>
                              ) : op.kind === 'word_insert_after' || op.kind === 'ppt_replace_text' ? (
                                <p className="rwb-claude-op-diff" data-sidebar-inline-diff="">
                                  <ins className="rwb-tc-ins">{op.new_text}</ins>
                                </p>
                              ) : op.kind === 'word_add_comment' ? (
                                <p className="rwb-claude-op-comment">{op.comment_text}</p>
                              ) : null}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  <div className="rwb-claude-turn-foot">
                    {turn.harness_id || turn.model || turn.reasoning_effort || dur ? (
                      <span className="rwb-claude-turn-meta">
                        {[turn.harness_id, turn.model, turn.reasoning_effort, dur]
                          .filter(Boolean)
                          .join(' · ')}
                      </span>
                    ) : (
                      <span />
                    )}
                    <div className="rwb-claude-turn-actions">
                      {turn.content ? (
                        <button
                          type="button"
                          className="rwb-claude-turn-action"
                          data-tooltip="复制回复"
                          onClick={() => onCopyTurn(turn.content)}
                        >
                          <ShellIcon name="copy" />
                          <span>复制</span>
                        </button>
                      ) : null}
                      {(turn.content || ops.length > 0) && !locked ? (
                        <button
                          type="button"
                          className="rwb-claude-turn-action"
                          disabled={savingRuleTurnId === turn.turn_id}
                          data-tooltip="沉淀为待确认长期写作规则"
                          onClick={() => onSaveTurnAsRule(turn)}
                        >
                          <ShellIcon name="bookOpen" />
                          <span>存为规则</span>
                        </button>
                      ) : null}
                    </div>
                  </div>
                </article>
              );
            })}

            {live && (
              <article className="rwb-claude-assistant-msg">
                {live.steps.length > 0 && (
                  <details className="rwb-claude-step-pill" open>
                    <summary>
                      <span>{live.steps[live.steps.length - 1].label}…</span>
                    </summary>
                    <ul className="rwb-claude-step-list">
                      {live.steps.map((st, idx) => (
                        <li key={`live-st-${idx}`}>
                          <span>{st.label}</span>
                          {st.detail ? <span>· {st.detail}</span> : null}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
                {live.text ? <p className="rwb-claude-reply">{live.text}</p> : null}
              </article>
            )}

            <div ref={feedEndRef} />
          </>
        )}
      </div>

      <div className="rwb-claude-dock">
        {pendingAllEditOps.length > 0 && !locked && (
          <div className="rwb-claude-status-strip" data-claude-status-strip="">
            <span className="rwb-claude-status-text rwb-mono-num">
              文档待审修订 · {pendingAllEditOps.length} 处
            </span>
            <div className="rwb-claude-status-actions">
              <button
                type="button"
                className="rwb-claude-status-btn"
                disabled={applyingOps}
                onClick={() => onRejectOps(pendingAllEditOps.map((o) => o.op_id))}
              >
                撤销
              </button>
              <button
                type="button"
                className="rwb-claude-status-btn is-primary"
                disabled={applyingOps}
                onClick={() => onAcceptOps(pendingAllEditOps)}
              >
                全部接受
              </button>
            </div>
          </div>
        )}
        {composerNode}
      </div>
    </div>
  );
}
