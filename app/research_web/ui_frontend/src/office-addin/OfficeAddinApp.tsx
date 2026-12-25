import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, StateView, StatusBanner, TightSelect, notifyToast } from '../components';
import { ShellIcon } from '../icons';
import { SafeMarkdown } from '../workspace-utils';
import {
  clearOfficeThread,
  fetchOfficeBootstrap,
  fetchOfficeThread,
  streamOfficeCompanion,
  type CompanionNumericCheck,
  type OfficeBootstrapHarness,
  type OfficeCompanionStepEvent,
  type OfficeCompanionTurn,
  type OfficeOperation,
  type OfficeSelectionPayload,
} from '../report-editor-api';
import {
  hostDisplayName,
  initOfficeHostBridge,
  type NativeOfficeApp,
  type OfficeHostBridge,
  type OfficeSnapshot,
} from './office-host-bridge';

function readApiBase(): string {
  const fromGlobal = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__;
  if (typeof fromGlobal === 'string' && /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(fromGlobal)) {
    return `${fromGlobal}/api/research`;
  }
  return '/api/research';
}

function readQueryParam(name: string): string {
  if (typeof window === 'undefined') return '';
  return (new URLSearchParams(window.location.search).get(name) || '').trim();
}

const STARTER_PROMPTS: Record<NativeOfficeApp, string[]> = {
  word: [
    '按买方研报口径润色选中段落（开启 Word 修订）',
    '核对全文数据口径并插入批注',
    '读取配套底稿更新核心结论与要点',
  ],
  excel: [
    '核对选中单元格公式与同比变动口径',
    '按 DataHub 最新数据补全空缺列并标注来源',
    '检查汇总行与分项一致性并添加批注',
  ],
  powerpoint: [
    '把当前页要点精炼为 3 条投委会核心结论',
    '统一本页数据单位与涨跌幅正负号口径',
    '结合配套底稿补充风险提示页文案',
  ],
};

const COMPOSER_PLACEHOLDERS: Record<NativeOfficeApp, string> = {
  word: '让 AI 直接以修订模式改稿、加批注或核对数据…',
  excel: '让 AI 核对公式、校验数据口径或写入单元格…',
  powerpoint: '让 AI 精炼路演要点、统一口径或改写文本框…',
};

function summarizeOperationsHeading(ops: OfficeOperation[], host: NativeOfficeApp): string {
  if (host === 'excel') {
    const sets = ops.filter((o) => o.kind === 'excel_set_values').length;
    const notes = ops.filter((o) => o.kind === 'excel_add_note').length;
    const parts: string[] = [];
    if (sets) parts.push(`${sets} 处单元格写入`);
    if (notes) parts.push(`${notes} 条批注`);
    return parts.length ? `已生成 ${parts.join(' · ')}` : `已生成 ${ops.length} 项 Excel 操作`;
  }
  if (host === 'powerpoint') {
    return `已生成 ${ops.length} 处 PPT 文本修订`;
  }
  const edits = ops.filter(
    (o) => o.kind === 'word_replace_paragraph' || o.kind === 'word_insert_after',
  ).length;
  const comments = ops.filter((o) => o.kind === 'word_add_comment').length;
  const parts: string[] = [];
  if (edits) parts.push(`${edits} 处 Word 修订`);
  if (comments) parts.push(`${comments} 条批注`);
  return parts.length ? `已生成 ${parts.join(' · ')}` : `已生成 ${ops.length} 项文档操作`;
}

function primaryApplyAllLabel(host: NativeOfficeApp, allApplied: boolean): string {
  if (allApplied) return '已全部写入';
  if (host === 'excel') return '全部写入 Excel 单元格';
  if (host === 'powerpoint') return '全部写入 PPT';
  return '全部以修订写入 Word';
}

function singleApplyLabel(op: OfficeOperation, applied: boolean): string {
  if (applied) return '已写入';
  if (op.kind === 'word_add_comment' || op.kind === 'excel_add_note') return '插批注';
  if (op.kind === 'excel_set_values') return '写入';
  if (op.kind === 'ppt_replace_text') return '写入';
  return '写入修订';
}

function numericBadgeInfo(
  check?: CompanionNumericCheck | null,
): { label: string; tone: 'success' | 'warning' } | null {
  if (!check) return null;
  if (check.status === 'consistent') return { label: '数值一致', tone: 'success' };
  return { label: '数值变动请核对', tone: 'warning' };
}

function formatDurationSec(ms?: number): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms <= 0) return '';
  return `${(ms / 1000).toFixed(1)}s`;
}

function renderOperationBody(op: OfficeOperation) {
  if (op.kind === 'word_replace_paragraph') {
    return (
      <div className="rwb-oa-op-body">
        <div className="rwb-oa-op-meta">
          <span>第 {op.target_index + 1} 段</span>
          {op.reason ? <span>· {op.reason}</span> : null}
        </div>
        <div className="rwb-oa-diff">
          {op.diff_segments?.length ? (
            op.diff_segments.map((seg, idx) =>
              seg.op === 'del' ? (
                <del key={idx} className="rwb-oa-del">
                  {seg.text}
                </del>
              ) : seg.op === 'ins' ? (
                <ins key={idx} className="rwb-oa-ins">
                  {seg.text}
                </ins>
              ) : (
                <span key={idx}>{seg.text}</span>
              ),
            )
          ) : (
            <>
              <del className="rwb-oa-del">{op.original_text}</del>{' '}
              <ins className="rwb-oa-ins">{op.new_text}</ins>
            </>
          )}
        </div>
      </div>
    );
  }

  if (op.kind === 'word_insert_after') {
    return (
      <div className="rwb-oa-op-body">
        <div className="rwb-oa-op-meta">
          <span>第 {op.target_index + 1} 段后插入</span>
          {op.reason ? <span>· {op.reason}</span> : null}
        </div>
        <div className="rwb-oa-diff">
          <ins className="rwb-oa-ins">{op.new_text}</ins>
        </div>
      </div>
    );
  }

  if (op.kind === 'word_add_comment') {
    return (
      <div className="rwb-oa-op-body">
        <div className="rwb-oa-op-meta">
          <span>第 {op.target_index + 1} 段批注</span>
          {op.anchor_text ? (
            <span className="rwb-ellipsis" data-tooltip={op.anchor_text}>
              · 「{op.anchor_text.slice(0, 24)}」
            </span>
          ) : null}
        </div>
        <div className="rwb-oa-comment-text">{op.comment_text}</div>
      </div>
    );
  }

  if (op.kind === 'excel_set_values') {
    const previewRows = (op.values || []).slice(0, 4);
    return (
      <div className="rwb-oa-op-body">
        <div className="rwb-oa-op-meta">
          <span className="rwb-mono-num">
            {op.sheet_name}!{op.address}
          </span>
          {op.reason ? <span>· {op.reason}</span> : null}
        </div>
        {previewRows.length ? (
          <div className="rwb-oa-excel-grid">
            {previewRows.map((row, rIdx) => (
              <div key={rIdx} className="rwb-oa-excel-row">
                {(Array.isArray(row) ? row : [row]).slice(0, 5).map((cell, cIdx) => (
                  <span key={cIdx} className="rwb-oa-excel-cell">
                    {String(cell ?? '--')}
                  </span>
                ))}
              </div>
            ))}
          </div>
        ) : null}
      </div>
    );
  }

  if (op.kind === 'excel_add_note') {
    return (
      <div className="rwb-oa-op-body">
        <div className="rwb-oa-op-meta">
          <span className="rwb-mono-num">
            {op.sheet_name}!{op.address}
          </span>
          <span>· 单元格批注</span>
        </div>
        <div className="rwb-oa-comment-text">{op.note_text}</div>
      </div>
    );
  }

  return (
    <div className="rwb-oa-op-body">
      <div className="rwb-oa-op-meta">
        <span>第 {op.slide_index + 1} 页</span>
        {op.reason ? <span>· {op.reason}</span> : null}
      </div>
      <div className="rwb-oa-diff">
        <del className="rwb-oa-del">{op.original_text}</del>{' '}
        <ins className="rwb-oa-ins">{op.new_text}</ins>
      </div>
    </div>
  );
}

export function OfficeAddinApp() {
  const api = useMemo(() => readApiBase(), []);
  const linkedRunId = useMemo(() => readQueryParam('run'), []);

  const [bridge, setBridge] = useState<OfficeHostBridge | null>(null);
  const [snapshot, setSnapshot] = useState<OfficeSnapshot | null>(null);
  const [selectionDismissed, setSelectionDismissed] = useState(false);

  const [harnesses, setHarnesses] = useState<OfficeBootstrapHarness[]>([]);
  const [harnessId, setHarnessId] = useState('');
  const [confirmedRulesCount, setConfirmedRulesCount] = useState(0);
  const [linkedRunLabel, setLinkedRunLabel] = useState('');

  const [turns, setTurns] = useState<OfficeCompanionTurn[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [prompt, setPrompt] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [liveSteps, setLiveSteps] = useState<OfficeCompanionStepEvent[]>([]);
  const [liveDelta, setLiveDelta] = useState('');
  const [liveOps, setLiveOps] = useState<OfficeOperation[]>([]);
  const [liveNumeric, setLiveNumeric] = useState<CompanionNumericCheck | null>(null);

  const [appliedOps, setAppliedOps] = useState<Record<string, boolean>>({});
  const [applyingOpId, setApplyingOpId] = useState('');

  const abortRef = useRef<AbortController | null>(null);
  const feedEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const host: NativeOfficeApp = snapshot?.host || bridge?.host || 'word';
  const docKey = linkedRunId || snapshot?.docKey || `office-${host}-default`;

  const refreshDocumentSnapshot = useCallback(async (activeBridge: OfficeHostBridge) => {
    try {
      const next = await activeBridge.readDocument();
      setSnapshot(next);
      setSelectionDismissed(false);
      return next;
    } catch {
      return null;
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');
    Promise.all([initOfficeHostBridge(), fetchOfficeBootstrap(api).catch(() => null)])
      .then(async ([resolvedBridge, boot]) => {
        if (cancelled) return;
        setBridge(resolvedBridge);
        const snap = await resolvedBridge.readDocument().catch(() => null);
        if (cancelled) return;
        if (snap) setSnapshot(snap);

        if (boot) {
          const list = Array.isArray(boot.harnesses) ? boot.harnesses : [];
          setHarnesses(list);
          setConfirmedRulesCount(boot.confirmed_rules_count || 0);
          setHarnessId(
            boot.default_harness_id ||
              list.find((h) => h.is_default)?.id ||
              list.find((h) => h.available)?.id ||
              list[0]?.id ||
              '',
          );
          if (linkedRunId) {
            const matched = boot.active_runs?.find((r) => r.id === linkedRunId);
            if (matched) {
              setLinkedRunLabel(`${matched.workflow_name || matched.workflow} · ${matched.period}`);
            }
          }
        }

        const key = linkedRunId || snap?.docKey || `office-${resolvedBridge.host}-default`;
        const thread = await fetchOfficeThread(api, key).catch(() => null);
        if (!cancelled && thread) {
          setTurns(Array.isArray(thread.turns) ? thread.turns : []);
          if (typeof thread.confirmed_rules_count === 'number') {
            setConfirmedRulesCount(thread.confirmed_rules_count);
          }
        }
      })
      .catch((err) => {
        if (!cancelled) setError((err as Error).message || '初始化 Office 插件失败');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [api, linkedRunId]);

  useEffect(() => {
    feedEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [turns.length, liveDelta, liveOps.length]);

  const activeSelection: OfficeSelectionPayload | null = selectionDismissed
    ? null
    : snapshot?.selection || null;

  const harnessOptions = useMemo<Array<[string, string]>>(() => {
    if (!harnesses.length) return [['default', '默认 Harness']];
    return harnesses.map((h) => [h.id, h.name || h.id]);
  }, [harnesses]);

  const selectedHarness = useMemo(
    () => harnesses.find((h) => h.id === harnessId) || harnesses[0],
    [harnesses, harnessId],
  );

  const handleNewChat = async () => {
    if (streaming) {
      abortRef.current?.abort();
      setStreaming(false);
    }
    setTurns([]);
    setLiveSteps([]);
    setLiveDelta('');
    setLiveOps([]);
    setLiveNumeric(null);
    setError('');
    try {
      await clearOfficeThread(api, docKey);
    } catch {
      // Best effort clear on server.
    }
  };

  const handleSend = async (explicitInstruction?: string) => {
    const instruction = (explicitInstruction ?? prompt).trim();
    if (!instruction || streaming) return;

    setError('');
    if (!explicitInstruction) setPrompt('');
    if (textareaRef.current) textareaRef.current.style.height = '';

    const latestSnap = bridge ? (await bridge.readDocument().catch(() => snapshot)) || snapshot : snapshot;
    if (latestSnap) setSnapshot(latestSnap);

    const userTurn: OfficeCompanionTurn = {
      turn_id: `u_${Date.now().toString(36)}`,
      role: 'user',
      content: instruction,
      host,
      created_at: Date.now() / 1000,
    };
    setTurns((prev) => [...prev, userTurn]);
    setStreaming(true);
    setLiveSteps([]);
    setLiveDelta('');
    setLiveOps([]);
    setLiveNumeric(null);

    const controller = new AbortController();
    abortRef.current = controller;

    let finalTurnReceived = false;
    let streamedText = '';
    let streamedOps: OfficeOperation[] = [];
    let streamedNumeric: CompanionNumericCheck | null = null;
    const collectedSteps: OfficeCompanionStepEvent[] = [];

    try {
      await streamOfficeCompanion(
        api,
        {
          host,
          doc_key: docKey,
          run_id: linkedRunId || null,
          instruction,
          harness_id: selectedHarness?.id || harnessId || undefined,
          model: selectedHarness?.model || undefined,
          selection: selectionDismissed ? null : latestSnap?.selection || null,
          document_context: latestSnap?.documentContext || null,
          attach_run_workbook: Boolean(linkedRunId),
        },
        {
          onStep(ev) {
            collectedSteps.push(ev);
            setLiveSteps((prev) => [...prev, ev]);
          },
          onDelta(ev) {
            streamedText += ev.text || '';
            setLiveDelta(streamedText);
          },
          onOperations(ev) {
            streamedOps = Array.isArray(ev.operations) ? ev.operations : [];
            streamedNumeric = ev.numeric_check || null;
            setLiveOps(streamedOps);
            setLiveNumeric(streamedNumeric);
          },
          onDone(ev) {
            finalTurnReceived = true;
            if (ev.turn) {
              setTurns((prev) => [...prev, ev.turn]);
            }
          },
          onError(ev) {
            setError(ev.message || 'AI 执行中断');
          },
        },
        controller.signal,
      );

      if (!finalTurnReceived && (streamedText || streamedOps.length)) {
        setTurns((prev) => [
          ...prev,
          {
            turn_id: `a_${Date.now().toString(36)}`,
            role: 'assistant',
            content: streamedText,
            host,
            harness_id: selectedHarness?.name || harnessId,
            steps: collectedSteps,
            operations: streamedOps,
            numeric_check: streamedNumeric,
            created_at: Date.now() / 1000,
          },
        ]);
      }
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        setError((err as Error).message || '请求 AI 助手失败，请重试');
      }
    } finally {
      abortRef.current = null;
      setStreaming(false);
      setLiveSteps([]);
      setLiveDelta('');
      setLiveOps([]);
      setLiveNumeric(null);
    }
  };

  const handleApplySingle = async (op: OfficeOperation) => {
    if (!bridge || applyingOpId) return;
    setApplyingOpId(op.op_id);
    try {
      const res = await bridge.applyOperation(op);
      if (res.ok) {
        setAppliedOps((prev) => ({ ...prev, [op.op_id]: true }));
        notifyToast(res.message, { tone: 'success' });
      } else {
        notifyToast(res.message, { tone: 'warning' });
      }
    } catch (err) {
      notifyToast((err as Error).message || '写入 Office 失败', { tone: 'error' });
    } finally {
      setApplyingOpId('');
    }
  };

  const handleApplyAll = async (ops: OfficeOperation[]) => {
    if (!bridge || applyingOpId) return;
    const pending = ops.filter((o) => !appliedOps[o.op_id]);
    if (!pending.length) return;
    setApplyingOpId('__all__');
    let okCount = 0;
    try {
      for (const op of pending) {
        const res = await bridge.applyOperation(op);
        if (res.ok) {
          okCount += 1;
          setAppliedOps((prev) => ({ ...prev, [op.op_id]: true }));
        }
      }
      notifyToast(
        host === 'word'
          ? `已以 Word 修订模式写入 ${okCount} 项修改`
          : `已写入 ${okCount} 项更改到 ${hostDisplayName(host)}`,
        { tone: 'success' },
      );
    } catch (err) {
      notifyToast((err as Error).message || '批量写入失败', { tone: 'error' });
    } finally {
      setApplyingOpId('');
    }
  };

  const handleLocate = async (op: OfficeOperation) => {
    if (!bridge) return;
    const ok = await bridge.locateTarget(op).catch(() => false);
    if (ok) {
      notifyToast('已在文档中定位目标位置', { tone: 'info' });
    }
  };

  const scopeFallbackLabel =
    host === 'excel' ? '当前工作表' : host === 'powerpoint' ? '当前幻灯片' : '整篇文档';

  return (
    <div className="rwb-oa-shell" data-office-addin="" data-office-host={host}>
      <header className="rwb-oa-header">
        <div className="rwb-oa-brand">
          <strong className="rwb-oa-title">RWB</strong>
          <span className="rwb-oa-host-tag">{hostDisplayName(host)}</span>
          {linkedRunLabel ? (
            <span className="rwb-oa-linked-pill rwb-ellipsis" data-tooltip={linkedRunLabel}>
              {linkedRunLabel}
            </span>
          ) : null}
        </div>
        <div className="rwb-oa-header-actions">
          <Button
            variant="ghost"
            size="sm"
            aria-label="新对话"
            data-tooltip="新对话"
            data-oa-new-chat=""
            onClick={handleNewChat}
          >
            <ShellIcon name="plus" />
          </Button>
        </div>
      </header>

      <main className="rwb-oa-feed" aria-live="polite">
        {error ? <StatusBanner tone="danger">{error}</StatusBanner> : null}

        {loading ? (
          <StateView variant="loading" layout="feed" title="正在连接 Office 文档…" />
        ) : !turns.length && !streaming ? (
          <div className="rwb-oa-empty" data-oa-empty="">
            <h1 className="rwb-oa-greeting">RWB 投研写作助手</h1>
            <p className="rwb-oa-subtitle">
              {snapshot?.documentContext.title || `已连接 ${hostDisplayName(host)}`}
              {confirmedRulesCount > 0 ? ` · 已加载 ${confirmedRulesCount} 条写作规则` : ''}
            </p>
            <div className="rwb-oa-starters">
              {STARTER_PROMPTS[host].map((line, idx) => (
                <button
                  key={idx}
                  type="button"
                  className="rwb-oa-starter-btn"
                  onClick={() => handleSend(line)}
                >
                  <span>{line}</span>
                  <ShellIcon name="arrowRight" />
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="rwb-oa-turns">
            {turns.map((turn) => {
              if (turn.role === 'user') {
                return (
                  <div key={turn.turn_id} className="rwb-oa-turn is-user">
                    <div className="rwb-oa-user-bubble">{turn.content}</div>
                  </div>
                );
              }
              const ops = Array.isArray(turn.operations) ? turn.operations : [];
              const numBadge = numericBadgeInfo(turn.numeric_check);
              const allApplied = ops.length > 0 && ops.every((o) => appliedOps[o.op_id]);
              const durText = formatDurationSec(turn.duration_ms);
              const stepSummary =
                turn.steps && turn.steps.length
                  ? `${turn.steps[turn.steps.length - 1].label}${durText ? ` · ${durText}` : ''}`
                  : durText
                    ? `已完成分析 · ${durText}`
                    : '';

              return (
                <article key={turn.turn_id} className="rwb-oa-turn is-assistant">
                  {stepSummary ? (
                    <details className="rwb-oa-steps">
                      <summary className="rwb-oa-steps-pill">{stepSummary}</summary>
                      {turn.steps?.length ? (
                        <ul className="rwb-oa-steps-list">
                          {turn.steps.map((st, idx) => (
                            <li key={`${st.stage}-${idx}`}>
                              <span>{st.label}</span>
                              {st.detail ? <small>{st.detail}</small> : null}
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </details>
                  ) : null}

                  {turn.content ? (
                    <div className="rwb-oa-reply">
                      <SafeMarkdown markdown={turn.content} />
                    </div>
                  ) : null}

                  {ops.length > 0 ? (
                    <section className="rwb-oa-card" data-oa-action-card="">
                      <header className="rwb-oa-card-head">
                        <strong>{summarizeOperationsHeading(ops, host)}</strong>
                        {numBadge ? (
                          <Badge size="sm" tone={numBadge.tone}>
                            {numBadge.label}
                          </Badge>
                        ) : null}
                      </header>

                      <div className="rwb-oa-op-list">
                        {ops.map((op) => {
                          const isApplied = Boolean(appliedOps[op.op_id]);
                          return (
                            <div key={op.op_id} className="rwb-oa-op" data-oa-op={op.kind}>
                              {renderOperationBody(op)}
                              <div className="rwb-oa-op-actions">
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  onClick={() => handleLocate(op)}
                                >
                                  定位
                                </Button>
                                <Button
                                  size="sm"
                                  variant={isApplied ? 'ghost' : 'secondary'}
                                  disabled={isApplied || Boolean(applyingOpId)}
                                  pending={applyingOpId === op.op_id}
                                  onClick={() => handleApplySingle(op)}
                                >
                                  {singleApplyLabel(op, isApplied)}
                                </Button>
                              </div>
                            </div>
                          );
                        })}
                      </div>

                      <footer className="rwb-oa-card-foot">
                        <Button
                          size="sm"
                          variant="primary"
                          disabled={allApplied || Boolean(applyingOpId)}
                          pending={applyingOpId === '__all__'}
                          data-oa-apply-all=""
                          onClick={() => handleApplyAll(ops)}
                        >
                          {primaryApplyAllLabel(host, allApplied)}
                        </Button>
                      </footer>
                    </section>
                  ) : null}
                </article>
              );
            })}

            {streaming ? (
              <article className="rwb-oa-turn is-assistant is-streaming">
                <div className="rwb-oa-steps-pill">
                  <ShellIcon name="spinner" />
                  <span>
                    {liveSteps.length
                      ? liveSteps[liveSteps.length - 1].label
                      : `正在读取 ${hostDisplayName(host)} 上下文…`}
                  </span>
                </div>
                {liveDelta ? (
                  <div className="rwb-oa-reply">
                    <SafeMarkdown markdown={liveDelta} />
                  </div>
                ) : null}
                {liveOps.length > 0 ? (
                  <div className="rwb-oa-card">
                    <div className="rwb-oa-card-head">
                      <strong>{summarizeOperationsHeading(liveOps, host)}</strong>
                      {numericBadgeInfo(liveNumeric) ? (
                        <Badge size="sm" tone={numericBadgeInfo(liveNumeric)!.tone}>
                          {numericBadgeInfo(liveNumeric)!.label}
                        </Badge>
                      ) : null}
                    </div>
                  </div>
                ) : null}
              </article>
            ) : null}
            <div ref={feedEndRef} />
          </div>
        )}
      </main>

      <footer className="rwb-oa-composer-wrap">
        <div className="rwb-oa-selection-row">
          {activeSelection?.location ? (
            <span className="rwb-oa-selection-pill" data-oa-selection-pill="">
              <span className="rwb-ellipsis" data-tooltip={activeSelection.text || activeSelection.location}>
                已选 · {activeSelection.location}
              </span>
              <button
                type="button"
                className="rwb-oa-pill-clear"
                aria-label="取消选中范围"
                onClick={() => setSelectionDismissed(true)}
              >
                <ShellIcon name="close" />
              </button>
            </span>
          ) : (
            <span className="rwb-oa-scope-hint">{scopeFallbackLabel}</span>
          )}
          {bridge ? (
            <button
              type="button"
              className="rwb-oa-sync-sel"
              aria-label="重新读取当前选区"
              data-tooltip="读取选区"
              onClick={() => refreshDocumentSnapshot(bridge)}
            >
              <ShellIcon name="refresh" />
            </button>
          ) : null}
        </div>

        <div className="rwb-oa-composer" data-oa-composer="">
          <textarea
            ref={textareaRef}
            className="rwb-oa-input"
            rows={2}
            aria-label="输入改稿指令"
            placeholder={COMPOSER_PLACEHOLDERS[host]}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                handleSend();
              }
            }}
          />
          <div className="rwb-oa-composer-bar">
            <div className="rwb-oa-composer-left">
              <TightSelect
                name="oa_harness"
                label="外置 Harness"
                value={harnessId || harnessOptions[0][0]}
                options={harnessOptions}
                onChange={setHarnessId}
              />
              {host === 'word' ? (
                <span className="rwb-oa-track-hint">修订模式</span>
              ) : null}
            </div>
            <button
              type="button"
              className={`rwb-oa-send-btn${streaming ? ' is-stop' : ''}`}
              aria-label={streaming ? '停止生成' : '发送指令'}
              disabled={!streaming && !prompt.trim()}
              data-oa-send=""
              onClick={() => {
                if (streaming) {
                  abortRef.current?.abort();
                } else {
                  handleSend();
                }
              }}
            >
              <ShellIcon name={streaming ? 'stop' : 'arrowUp'} />
            </button>
          </div>
        </div>
      </footer>
    </div>
  );
}
