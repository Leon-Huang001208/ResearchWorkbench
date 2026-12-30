import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  SegmentedControl,
  Select,
  StatusBanner,
  ToggleSwitch,
  notifyToast,
} from '../components';
import { ShellIcon } from '../icons';
import {
  deleteRunPlaceholderRule,
  rerunRunPlaceholderSlot,
  sanitizePlaceholderRulePayload,
  saveRunPlaceholderRule,
  type DataBindingKind,
  type DataBindingRule,
  type OfficeBootstrapHarness,
  type Period,
  type PlaceholderSlotRule,
  type PlaceholderSlotRulePayload,
  type ReasoningEffortLevel,
  type RerunPlaceholderSlotResponse,
} from '../report-editor-api';
import { computeInlineDiffSegments } from './editor/ReportReaderCanvas';

export interface PlaceholderRulePanelProps {
  open: boolean;
  api: string;
  runId: string;
  filename: string;
  revision: string;
  slot: PlaceholderSlotRule | null;
  allSlots: PlaceholderSlotRule[];
  harnesses: OfficeBootstrapHarness[];
  defaultHarnessId: string;
  locked: boolean;
  onSelectSlot: (slot: PlaceholderSlotRule) => void;
  onImportJson?: (file: File) => void;
  onExportJson?: () => void;
  onClose: () => void;
  onSaved: () => Promise<void> | void;
  onApplied: (run?: Period | null) => Promise<void> | void;
}

const DATA_BINDING_KINDS: Array<{ value: DataBindingKind; label: string }> = [
  { value: 'datahub', label: 'DataHub 指标' },
  { value: 'pit', label: 'PIT 时点数据' },
  { value: 'excel_cell', label: 'Excel 单元格' },
  { value: 'excel_chart', label: 'Excel 图表区' },
  { value: 'metric', label: '自定义指标' },
];

const REASONING_OPTIONS: Array<{ value: ReasoningEffortLevel; label: string }> = [
  { value: '', label: '默认档位' },
  { value: 'low', label: '低' },
  { value: 'medium', label: '中' },
  { value: 'high', label: '高' },
  { value: 'max', label: '深度' },
];

function isExplicitPlaceholderSlot(item: PlaceholderSlotRule): boolean {
  if (item.placeholder_key && item.placeholder_key.trim()) return true;
  const label = item.label || '';
  const val = item.current_value || '';
  return /\{\{[^}]+\}\}/.test(label) || /\{\{[^}]+\}\}/.test(val);
}

function formatSlotTitle(item: PlaceholderSlotRule): string {
  const raw = (item.placeholder_key || item.label || item.slot_id || '').trim();
  return raw.replace(/^\{\{\s*/, '').replace(/\s*\}\}$/, '') || item.slot_id;
}

function splitCommaList(raw: string): string[] {
  return raw
    .split(/[,，\n]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function joinCommaList(items: string[] | undefined): string {
  return Array.isArray(items) ? items.join(', ') : '';
}

function parseOptionalInt(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const parsed = Number.parseInt(trimmed, 10);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : null;
}

function emptyBinding(): DataBindingRule {
  return {
    kind: 'datahub',
    source: '',
    workbook: '',
    sheet: '',
    coord: '',
    metric_key: '',
    label: '',
    as_of: '',
  };
}

export function PlaceholderRulePanel({
  open,
  api,
  runId,
  filename,
  revision,
  slot,
  allSlots,
  harnesses,
  defaultHarnessId,
  locked,
  onSelectSlot,
  onImportJson,
  onExportJson,
  onClose,
  onSaved,
  onApplied,
}: PlaceholderRulePanelProps) {
  const jsonImportRef = useRef<HTMLInputElement>(null);
  const [editorTab, setEditorTab] = useState<'form' | 'json'>('form');
  const [draft, setDraft] = useState<PlaceholderSlotRulePayload | null>(null);
  const [jsonText, setJsonText] = useState('');
  const [jsonError, setJsonError] = useState('');
  const [saving, setSaving] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [error, setError] = useState('');

  // Single-slot rerun state
  const [rerunMode, setRerunMode] = useState<'agent' | 'data_only' | 'override'>('agent');
  const [agentId, setAgentId] = useState(defaultHarnessId);
  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffortLevel>('');
  const [extraInstruction, setExtraInstruction] = useState('');
  const [overrideText, setOverrideText] = useState('');
  const [preserveNumbers, setPreserveNumbers] = useState(false);
  const [rerunning, setRerunning] = useState(false);
  const [applying, setApplying] = useState(false);
  const [rerunResult, setRerunResult] = useState<RerunPlaceholderSlotResponse | null>(null);

  useEffect(() => {
    if (!slot) {
      setDraft(null);
      setJsonText('');
      return;
    }
    const clean = sanitizePlaceholderRulePayload({ ...slot, filename: slot.filename || filename });
    setDraft(clean);
    setJsonText(JSON.stringify(clean, null, 2));
    setJsonError('');
    setError('');
    setPreserveNumbers(Boolean(clean.constraints.preserve_numbers));
    setRerunResult(null);
    setExtraInstruction('');
    setOverrideText('');
  }, [slot, filename]);

  useEffect(() => {
    if (!agentId && defaultHarnessId) {
      setAgentId(defaultHarnessId);
    }
  }, [agentId, defaultHarnessId]);

  const diffSegments = useMemo(() => {
    if (!rerunResult || rerunResult.status !== 'completed') return null;
    return computeInlineDiffSegments(
      rerunResult.original_text ?? slot?.current_value ?? '',
      rerunResult.proposed_text ?? '',
    );
  }, [rerunResult, slot]);

  function updateDraft(updater: (prev: PlaceholderSlotRulePayload) => PlaceholderSlotRulePayload) {
    setDraft((prev) => {
      if (!prev) return prev;
      const next = updater(prev);
      setJsonText(JSON.stringify(next, null, 2));
      setJsonError('');
      return next;
    });
  }

  function handleJsonChange(nextText: string) {
    setJsonText(nextText);
    try {
      const parsed = JSON.parse(nextText) as PlaceholderSlotRulePayload;
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        setJsonError('规则 JSON 必须是对象结构');
        return;
      }
      setDraft(sanitizePlaceholderRulePayload({ ...parsed, slot_id: slot?.slot_id || parsed.slot_id, filename }));
      setJsonError('');
    } catch (err) {
      setJsonError(`JSON 语法错误：${(err as Error).message}`);
    }
  }

  async function handleSaveRule() {
    if (!slot || !draft || saving || locked || jsonError) return;
    setSaving(true);
    setError('');
    try {
      await saveRunPlaceholderRule(api, runId, slot.slot_id, {
        ...draft,
        slot_id: slot.slot_id,
        filename: filename || draft.filename,
      });
      notifyToast(`已保存槽位「${slot.label || slot.slot_id}」规则`, { tone: 'success' });
      await onSaved();
    } catch (err) {
      setError((err as Error).message || '保存占位符规则失败');
    } finally {
      setSaving(false);
    }
  }

  async function handleResetRule() {
    if (!slot || resetting || locked) return;
    setResetting(true);
    setError('');
    try {
      await deleteRunPlaceholderRule(api, runId, slot.slot_id);
      notifyToast('已清除自定义规则，恢复默认配置', { tone: 'info' });
      await onSaved();
    } catch (err) {
      setError((err as Error).message || '清除自定义规则失败');
    } finally {
      setResetting(false);
    }
  }

  async function handleRerunPreview() {
    if (!slot || !draft || rerunning || locked) return;
    if (rerunMode === 'override' && !overrideText.trim()) {
      setError('手动替换模式需要填写预览替换文本');
      return;
    }
    setRerunning(true);
    setError('');
    setRerunResult(null);
    try {
      if (!jsonError) {
        await saveRunPlaceholderRule(api, runId, slot.slot_id, {
          ...draft,
          slot_id: slot.slot_id,
          filename: filename || draft.filename,
        });
      }
      const res = await rerunRunPlaceholderSlot(api, runId, slot.slot_id, {
        filename: filename || draft.filename,
        revision: revision || '',
        mode: rerunMode,
        agent_id: rerunMode === 'agent' ? agentId || defaultHarnessId : '',
        reasoning_effort: rerunMode === 'agent' ? reasoningEffort : '',
        extra_instruction: extraInstruction.trim(),
        override_text: rerunMode === 'override' ? overrideText.trim() : null,
        auto_apply: false,
        preserve_numbers: preserveNumbers,
      });
      setRerunResult(res);
      await onSaved();
    } catch (err) {
      setError((err as Error).message || '单节精准重跑失败');
    } finally {
      setRerunning(false);
    }
  }

  async function handleApplyRerun() {
    if (!slot || !rerunResult || !rerunResult.proposed_text || applying || locked) return;
    setApplying(true);
    setError('');
    try {
      const res = await rerunRunPlaceholderSlot(api, runId, slot.slot_id, {
        filename: filename || slot.filename,
        revision: rerunResult.revision || revision || '',
        mode: 'override',
        override_text: rerunResult.proposed_text,
        auto_apply: true,
        preserve_numbers: preserveNumbers,
      });
      notifyToast(`已将单节重跑结果回写至「${slot.label || slot.slot_id}」`, { tone: 'success' });
      setRerunResult(null);
      await onApplied(res.run);
    } catch (err) {
      setError((err as Error).message || '采纳写回失败');
    } finally {
      setApplying(false);
    }
  }

  const explicitSlots = useMemo(
    () => allSlots.filter((item) => isExplicitPlaceholderSlot(item) || Boolean(item.has_custom_rule)),
    [allSlots],
  );

  const visibleSlots = useMemo(() => {
    if (explicitSlots.length === 0) {
      return allSlots.slice(0, 60);
    }
    if (slot && !explicitSlots.some((item) => item.slot_id === slot.slot_id)) {
      return [slot, ...explicitSlots];
    }
    return explicitSlots;
  }, [allSlots, explicitSlots, slot]);

  const advancedCustomCount = useMemo(() => {
    if (!draft) return 0;
    let count = 0;
    if (draft.keywords.length > 0) count += 1;
    if (draft.knowledge_scope.mode !== 'all') count += 1;
    if (!draft.rag_config.enabled) count += 1;
    if (draft.rerank.enabled) count += 1;
    if (draft.semantic_filter.enabled) count += 1;
    if (draft.replace_mode === 'token') count += 1;
    if (draft.knowledge_scope.time_window_days) count += 1;
    if (draft.data_bindings.length > 0) count += draft.data_bindings.length;
    if (draft.constraints.min_chars || draft.constraints.max_chars) count += 1;
    if (draft.constraints.tone.trim()) count += 1;
    if (draft.constraints.forbidden_terms.length > 0) count += 1;
    if (draft.constraints.preserve_numbers || draft.constraints.require_citations) count += 1;
    return count;
  }, [draft]);

  const hasBlockingConstraint = Boolean(
    rerunResult?.constraint_checks && !rerunResult.constraint_checks.passed,
  );
  const activeSlotTitle = slot ? formatSlotTitle(slot) : '';
  const trimmedCurrentValue = (slot?.current_value || '').trim();
  const showCurrentSnippet =
    Boolean(trimmedCurrentValue) &&
    trimmedCurrentValue !== `{{${activeSlotTitle}}}` &&
    trimmedCurrentValue !== activeSlotTitle;

  return (
    <GlassModal
      open={open && Boolean(slot && draft)}
      drawer
      size="lg"
      className="rwb-composer-dialog rwb-ph-composer-drawer"
      title="占位符规则"
      onClose={() => {
        if (!saving && !rerunning && !applying) onClose();
      }}
      footer={
        slot && draft ? (
          <div className="rwb-action-row rwb-ph-footer-row">
            <div className="rwb-action-row">
              {slot.has_custom_rule && !locked && (
                <Button
                  size="sm"
                  variant="ghost"
                  pending={resetting}
                  data-placeholder-reset=""
                  onClick={() => void handleResetRule()}
                >
                  恢复默认
                </Button>
              )}
            </div>
            <div className="rwb-action-row">
              <Button size="sm" variant="ghost" onClick={onClose}>
                关闭
              </Button>
              <Button
                size="sm"
                variant="primary"
                className="rwb-ph-primary-cta"
                pending={saving}
                disabled={locked || Boolean(jsonError)}
                data-placeholder-save=""
                onClick={() => void handleSaveRule()}
              >
                <ShellIcon name="save" />
                <span>保存规则</span>
              </Button>
            </div>
          </div>
        ) : null
      }
    >
      {slot && draft ? (
        <div className="rwb-ph-split-shell" data-placeholder-rule-panel="">
          {allSlots.length > 1 && (
            <aside className="rwb-ph-slot-nav" aria-label="占位符列表">
              <div className="rwb-ph-slot-nav-head rwb-mono-num">
                <span>
                  {explicitSlots.length > 0
                    ? `占位符 (${explicitSlots.length})`
                    : `章节槽位 (${visibleSlots.length})`}
                </span>
                {(onImportJson || onExportJson) && !locked && (
                  <div className="rwb-ph-slot-nav-io">
                    {onImportJson && (
                      <>
                        <input
                          ref={jsonImportRef}
                          type="file"
                          hidden
                          accept=".json,application/json"
                          onChange={(e) => {
                            const f = e.target.files?.[0];
                            e.target.value = '';
                            if (f) onImportJson(f);
                          }}
                        />
                        <button
                          type="button"
                          className="rwb-ph-slot-scope-btn"
                          data-outline-import-json=""
                          onClick={() => jsonImportRef.current?.click()}
                        >
                          导入
                        </button>
                      </>
                    )}
                    {onExportJson && (
                      <button
                        type="button"
                        className="rwb-ph-slot-scope-btn"
                        data-outline-export-json=""
                        onClick={onExportJson}
                      >
                        导出
                      </button>
                    )}
                  </div>
                )}
              </div>
              <div className="rwb-ph-slot-nav-list">
                {visibleSlots.map((item) => (
                  <button
                    key={item.slot_id}
                    type="button"
                    className={`rwb-ph-slot-nav-btn${item.slot_id === slot.slot_id ? ' is-active' : ''}`}
                    onClick={() => onSelectSlot(item)}
                  >
                    <span className="rwb-ellipsis">{formatSlotTitle(item)}</span>
                    {item.has_custom_rule ? <span className="rwb-ph-slot-tag">已配</span> : null}
                  </button>
                ))}
              </div>
            </aside>
          )}
          <div className="rwb-stack-md rwb-ph-drawer">
            {error && <StatusBanner tone="danger">{error}</StatusBanner>}
            {jsonError && <StatusBanner tone="warning">{jsonError}</StatusBanner>}

            {/* Master-Detail Right Header: Minimalist Title + Human Subtitle */}
            <section className="rwb-ph-meta-bar">
              <div className="rwb-ph-heading-stack">
                <h3 className="rwb-ph-slot-heading">{activeSlotTitle}</h3>
                <span className="rwb-ph-meta-text">
                  {slot.has_custom_rule
                    ? '已自定义规则 · 留空则回退模板默认写法'
                    : '默认自动结合本期底稿与知识库生成，一般无需额外配置'}
                </span>
              </div>
            </section>

            {showCurrentSnippet && (
              <div className="rwb-ph-current-inline">
                <span className="rwb-ph-field-kicker">当前正文</span>
                <p className="rwb-ph-current-text">{trimmedCurrentValue}</p>
              </div>
            )}

            <div className="rwb-stack-md rwb-ph-form-grid">
              {/* Single Core Field: Plain-language writing instruction */}
              <div className="rwb-stack-xs">
                <label className="rwb-ph-field">
                  <span>写作要求</span>
                  <textarea
                    rows={6}
                    disabled={locked}
                    placeholder="用自然语言说明这一节要写什么、重点看哪些指标、篇幅与语气；不填则按默认模板与本期底稿自动撰写"
                    value={draft.prompt}
                    onChange={(e) => updateDraft((prev) => ({ ...prev, prompt: e.target.value }))}
                  />
                </label>
                <span className="rwb-ph-meta-text">
                  只在需要固定口径、字数或分析视角时填写，平时可直接点底部「AI 一键填稿」。
                </span>
              </div>

              {/* Collapsible Single-Slot Rerun & Diff */}
              <details
                className="rwb-re-collapse"
                open={rerunResult ? true : undefined}
                data-placeholder-rerun-section=""
              >
                <summary>
                  <span>单节试跑与对比</span>
                  <span className="rwb-ph-collapse-meta">
                    <span>仅更新本节</span>
                    <ShellIcon name="chevronDown" />
                  </span>
                </summary>
                <div className="rwb-stack-sm">
                  <div className="rwb-ph-three-col">
                    <label className="rwb-ph-field">
                      <span>执行方式</span>
                      <Select
                        disabled={locked || rerunning}
                        value={rerunMode}
                        onChange={(e) => setRerunMode(e.target.value as 'agent' | 'data_only' | 'override')}
                      >
                        <option value="agent">AI 重新生成</option>
                        <option value="data_only">仅按数据刷新</option>
                        <option value="override">手动替换对比</option>
                      </Select>
                    </label>

                    {rerunMode === 'agent' && (
                      <>
                        <label className="rwb-ph-field">
                          <span>执行引擎</span>
                          <Select
                            disabled={locked || rerunning}
                            value={agentId}
                            onChange={(e) => setAgentId(e.target.value)}
                          >
                            {harnesses.length === 0 ? (
                              <option value="">默认引擎</option>
                            ) : (
                              harnesses.map((h) => (
                                <option key={h.id} value={h.id} disabled={!h.available}>
                                  {h.name}
                                  {!h.available ? '（不可用）' : ''}
                                </option>
                              ))
                            )}
                          </Select>
                        </label>
                        <label className="rwb-ph-field">
                          <span>思考深度</span>
                          <Select
                            disabled={locked || rerunning}
                            value={reasoningEffort}
                            onChange={(e) => setReasoningEffort(e.target.value as ReasoningEffortLevel)}
                          >
                            {REASONING_OPTIONS.map((opt) => (
                              <option key={opt.value || 'default'} value={opt.value}>
                                {opt.label}
                              </option>
                            ))}
                          </Select>
                        </label>
                      </>
                    )}
                  </div>

                  {rerunMode === 'override' ? (
                    <label className="rwb-ph-field">
                      <span>拟替换正文</span>
                      <textarea
                        rows={3}
                        disabled={locked || rerunning}
                        placeholder="输入拟替换的段落文本以生成修订对比并执行合规检查"
                        value={overrideText}
                        onChange={(e) => setOverrideText(e.target.value)}
                      />
                    </label>
                  ) : (
                    <label className="rwb-ph-field">
                      <span>本次补充说明（可选）</span>
                      <textarea
                        rows={2}
                        disabled={locked || rerunning}
                        placeholder="例如：语气更克制，补充与上周环比对比"
                        value={extraInstruction}
                        onChange={(e) => setExtraInstruction(e.target.value)}
                      />
                    </label>
                  )}

                  <div className="rwb-action-row rwb-ph-rerun-actions">
                    <ToggleSwitch
                      label="保留原数值不变"
                      checked={preserveNumbers}
                      disabled={locked || rerunning}
                      onChange={(e) => setPreserveNumbers(e.target.checked)}
                    />
                    <Button
                      size="sm"
                      variant="primary"
                      pending={rerunning}
                      disabled={locked}
                      data-placeholder-rerun-btn=""
                      onClick={() => void handleRerunPreview()}
                    >
                      <ShellIcon name="refresh" />
                      <span>试跑预览</span>
                    </Button>
                  </div>

                  {rerunResult?.status === 'handoff' && rerunResult.handoff_prompt && (
                    <div className="rwb-ph-diff-card rwb-stack-xs">
                      <div className="rwb-cr-head">
                        <strong>本地代理提示词</strong>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => {
                            navigator.clipboard?.writeText(rerunResult.handoff_prompt || '').catch(() => {});
                            notifyToast('已复制单节重跑提示词', { tone: 'info' });
                          }}
                        >
                          <ShellIcon name="copy" />
                          <span>复制</span>
                        </Button>
                      </div>
                      <pre className="rwb-ph-pre">{rerunResult.handoff_prompt}</pre>
                    </div>
                  )}

                  {rerunResult?.status === 'completed' && diffSegments && (
                    <div className="rwb-ph-diff-card rwb-stack-sm" data-placeholder-rerun-diff="">
                      <div className="rwb-cr-head">
                        <strong>修订对比预览</strong>
                        <div className="rwb-action-row">
                          {rerunResult.constraint_checks && (
                            <Badge
                              size="sm"
                              tone={rerunResult.constraint_checks.passed ? 'success' : 'danger'}
                            >
                              {rerunResult.constraint_checks.passed ? '约束通过' : '约束拦截'}
                            </Badge>
                          )}
                          {rerunResult.constraint_checks && (
                            <Badge
                              size="sm"
                              tone={rerunResult.constraint_checks.numbers_preserved ? 'neutral' : 'warning'}
                            >
                              {rerunResult.constraint_checks.numbers_preserved ? '数值未变' : '数值有变动'}
                            </Badge>
                          )}
                        </div>
                      </div>

                      {rerunResult.resolved_bindings && rerunResult.resolved_bindings.length > 0 && (
                        <div className="rwb-ph-binding-summary">
                          {rerunResult.resolved_bindings.map((item, idx) => (
                            <span key={`rb-${idx}`} className="rwb-ph-binding-chip">
                              {item.label}: {item.resolved ? `${String(item.value)}${item.unit}` : '未解析'}
                            </span>
                          ))}
                        </div>
                      )}

                      {rerunResult.constraint_checks?.issues &&
                        rerunResult.constraint_checks.issues.length > 0 && (
                          <div className="rwb-stack-xs">
                            {rerunResult.constraint_checks.issues.map((issue, idx) => (
                              <StatusBanner
                                key={`ci-${idx}`}
                                tone={issue.severity === 'blocking' ? 'danger' : 'warning'}
                              >
                                {issue.detail}
                              </StatusBanner>
                            ))}
                          </div>
                        )}

                      <p className="rwb-ph-diff-body" data-inline-track-change="">
                        {diffSegments.map((seg, idx) =>
                          seg.op === 'del' ? (
                            <del key={idx} className="rwb-tc-del">
                              {seg.text}
                            </del>
                          ) : seg.op === 'ins' ? (
                            <ins key={idx} className="rwb-tc-ins">
                              {seg.text}
                            </ins>
                          ) : (
                            <span key={idx}>{seg.text}</span>
                          ),
                        )}
                      </p>

                      <div className="rwb-action-row rwb-ph-diff-actions">
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={applying}
                          data-placeholder-rerun-reject=""
                          onClick={() => setRerunResult(null)}
                        >
                          放弃建议
                        </Button>
                        <Button
                          size="sm"
                          variant="primary"
                          pending={applying}
                          disabled={locked || hasBlockingConstraint}
                          data-placeholder-rerun-apply=""
                          onClick={() => void handleApplyRerun()}
                        >
                          <ShellIcon name="check" />
                          <span>采纳并写回</span>
                        </Button>
                      </div>
                    </div>
                  )}
                </div>
              </details>

              {/* Collapsible Advanced Settings: Retrieval, Bindings, Constraints & Raw JSON */}
              <details className="rwb-re-collapse">
                <summary>
                  <span>高级设置</span>
                  <span className="rwb-ph-collapse-meta">
                    <span>
                      {advancedCustomCount > 0 ? `已自定义 ${advancedCustomCount} 项` : '检索 · 绑定 · 字数 · JSON'}
                    </span>
                    <ShellIcon name="chevronDown" />
                  </span>
                </summary>
                <div className="rwb-stack-sm">
                  <div className="rwb-ph-subblock-head">
                    <h4 className="rwb-ph-subblock-title">编辑模式</h4>
                    <SegmentedControl
                      label="规则编辑视图"
                      hideLegend
                      size="sm"
                      value={editorTab}
                      options={[
                        { value: 'form', label: '参数表单' },
                        { value: 'json', label: 'JSON 源码' },
                      ]}
                      onChange={(val) => setEditorTab(val as 'form' | 'json')}
                    />
                  </div>

                  {editorTab === 'json' ? (
                    <label className="rwb-ph-field">
                      <span className="rwb-ph-field-kicker">规则 JSON（支持直接粘贴与微调）</span>
                      <textarea
                        className="rwb-ph-json-area"
                        rows={14}
                        spellCheck={false}
                        disabled={locked}
                        data-placeholder-json-editor=""
                        value={jsonText}
                        onChange={(e) => handleJsonChange(e.target.value)}
                      />
                    </label>
                  ) : (
                    <>
                      <div className="rwb-ph-subblock">
                        <h4 className="rwb-ph-subblock-title">参考资料与检索</h4>
                        <div className="rwb-ph-two-col">
                          <label className="rwb-ph-field">
                            <span>检索关键词</span>
                            <input
                              className="rwb-input"
                              disabled={locked}
                              placeholder="逗号分隔，如 ETF, 资金净流入"
                              value={joinCommaList(draft.keywords)}
                              onChange={(e) =>
                                updateDraft((prev) => ({ ...prev, keywords: splitCommaList(e.target.value) }))
                              }
                            />
                          </label>
                          <label className="rwb-ph-field">
                            <span>参考资料</span>
                            <Select
                              disabled={locked}
                              value={draft.knowledge_scope.mode}
                              onChange={(e) =>
                                updateDraft((prev) => ({
                                  ...prev,
                                  knowledge_scope: {
                                    ...prev.knowledge_scope,
                                    mode: e.target.value as 'all' | 'selected' | 'none',
                                  },
                                }))
                              }
                            >
                              <option value="all">全部知识库</option>
                              <option value="selected">指定资料</option>
                              <option value="none">不检索知识库</option>
                            </Select>
                          </label>
                        </div>

                        {draft.knowledge_scope.mode === 'selected' && (
                          <div className="rwb-ph-two-col">
                            <label className="rwb-ph-field">
                              <span>知识库 ID</span>
                              <input
                                className="rwb-input"
                                disabled={locked}
                                placeholder="kb-macro, kb-etf"
                                value={joinCommaList(draft.knowledge_scope.kb_ids)}
                                onChange={(e) =>
                                  updateDraft((prev) => ({
                                    ...prev,
                                    knowledge_scope: {
                                      ...prev.knowledge_scope,
                                      kb_ids: splitCommaList(e.target.value),
                                    },
                                  }))
                                }
                              />
                            </label>
                            <label className="rwb-ph-field">
                              <span>指定文档 ID</span>
                              <input
                                className="rwb-input"
                                disabled={locked}
                                placeholder="doc-001, doc-002"
                                value={joinCommaList(draft.knowledge_scope.doc_ids)}
                                onChange={(e) =>
                                  updateDraft((prev) => ({
                                    ...prev,
                                    knowledge_scope: {
                                      ...prev.knowledge_scope,
                                      doc_ids: splitCommaList(e.target.value),
                                    },
                                  }))
                                }
                              />
                            </label>
                          </div>
                        )}

                        <div className="rwb-ph-toggle-grid">
                          <ToggleSwitch
                            label="知识库检索"
                            checked={draft.rag_config.enabled}
                            disabled={locked}
                            onChange={(e) =>
                              updateDraft((prev) => ({
                                ...prev,
                                rag_config: { ...prev.rag_config, enabled: e.target.checked },
                              }))
                            }
                          />
                          <ToggleSwitch
                            label="相关性重排"
                            checked={draft.rerank.enabled}
                            disabled={locked}
                            onChange={(e) =>
                              updateDraft((prev) => ({
                                ...prev,
                                rerank: { ...prev.rerank, enabled: e.target.checked },
                              }))
                            }
                          />
                          <ToggleSwitch
                            label="语义过滤"
                            checked={draft.semantic_filter.enabled}
                            disabled={locked}
                            onChange={(e) =>
                              updateDraft((prev) => ({
                                ...prev,
                                semantic_filter: { ...prev.semantic_filter, enabled: e.target.checked },
                              }))
                            }
                          />
                        </div>
                      </div>

                      <div className="rwb-ph-subblock">
                        <h4 className="rwb-ph-subblock-title">回写与检索参数</h4>
                        <div className="rwb-ph-two-col">
                          <label className="rwb-ph-field">
                            <span>回写方式</span>
                          <Select
                            disabled={locked}
                            value={draft.replace_mode}
                            onChange={(e) =>
                              updateDraft((prev) => ({
                                ...prev,
                                replace_mode: e.target.value === 'token' ? 'token' : 'paragraph',
                              }))
                            }
                          >
                            <option value="paragraph">整段替换</option>
                            <option value="token">仅替换占位符</option>
                          </Select>
                        </label>
                        <label className="rwb-ph-field">
                          <span>资料时间窗口（天）</span>
                          <input
                            className="rwb-input"
                            type="number"
                            min={1}
                            max={3650}
                            disabled={locked}
                            placeholder="留空不限，如 30"
                            value={draft.knowledge_scope.time_window_days ?? ''}
                            onChange={(e) =>
                              updateDraft((prev) => ({
                                ...prev,
                                knowledge_scope: {
                                  ...prev.knowledge_scope,
                                  time_window_days: parseOptionalInt(e.target.value),
                                },
                              }))
                            }
                          />
                        </label>
                      </div>
                      <div className="rwb-ph-three-col">
                        <label className="rwb-ph-field">
                          <span>召回条数</span>
                          <input
                            className="rwb-input"
                            type="number"
                            min={1}
                            max={100}
                            disabled={locked || !draft.rag_config.enabled}
                            value={draft.rag_config.top_k}
                            onChange={(e) =>
                              updateDraft((prev) => ({
                                ...prev,
                                rag_config: {
                                  ...prev.rag_config,
                                  top_k: Math.max(1, Number.parseInt(e.target.value || '8', 10) || 8),
                                },
                              }))
                            }
                          />
                        </label>
                        <label className="rwb-ph-field">
                          <span>语义权重</span>
                          <input
                            className="rwb-input"
                            type="number"
                            min={0}
                            max={1}
                            step={0.05}
                            disabled={locked || !draft.rag_config.enabled}
                            value={draft.rag_config.hybrid_alpha}
                            onChange={(e) =>
                              updateDraft((prev) => ({
                                ...prev,
                                rag_config: {
                                  ...prev.rag_config,
                                  hybrid_alpha: Math.min(
                                    1,
                                    Math.max(0, Number.parseFloat(e.target.value || '0.5') || 0),
                                  ),
                                },
                              }))
                            }
                          />
                        </label>
                        <label className="rwb-ph-field">
                          <span>重排保留条数</span>
                          <input
                            className="rwb-input"
                            type="number"
                            min={1}
                            max={50}
                            disabled={locked || !draft.rerank.enabled}
                            value={draft.rerank.top_n}
                            onChange={(e) =>
                              updateDraft((prev) => ({
                                ...prev,
                                rerank: {
                                  ...prev.rerank,
                                  top_n: Math.max(1, Number.parseInt(e.target.value || '5', 10) || 5),
                                },
                              }))
                            }
                          />
                        </label>
                      </div>
                      {draft.rerank.enabled && (
                        <label className="rwb-ph-field">
                          <span>重排模型</span>
                          <input
                            className="rwb-input"
                            disabled={locked}
                            placeholder="例如 bge-reranker-v2-m3"
                            value={draft.rerank.model}
                            onChange={(e) =>
                              updateDraft((prev) => ({
                                ...prev,
                                rerank: { ...prev.rerank, model: e.target.value },
                              }))
                            }
                          />
                        </label>
                      )}
                      {draft.semantic_filter.enabled && (
                        <div className="rwb-ph-three-col">
                          <label className="rwb-ph-field">
                            <span>最低相关分</span>
                            <input
                              className="rwb-input"
                              type="number"
                              min={0}
                              max={1}
                              step={0.05}
                              disabled={locked}
                              value={draft.semantic_filter.min_score}
                              onChange={(e) =>
                                updateDraft((prev) => ({
                                  ...prev,
                                  semantic_filter: {
                                    ...prev.semantic_filter,
                                    min_score: Math.min(
                                      1,
                                      Math.max(0, Number.parseFloat(e.target.value || '0.65') || 0),
                                    ),
                                  },
                                }))
                              }
                            />
                          </label>
                          <label className="rwb-ph-field">
                            <span>包含主题</span>
                            <input
                              className="rwb-input"
                              disabled={locked}
                              placeholder="宏观, 利率"
                              value={joinCommaList(draft.semantic_filter.include_topics)}
                              onChange={(e) =>
                                updateDraft((prev) => ({
                                  ...prev,
                                  semantic_filter: {
                                    ...prev.semantic_filter,
                                    include_topics: splitCommaList(e.target.value),
                                  },
                                }))
                              }
                            />
                          </label>
                          <label className="rwb-ph-field">
                            <span>排除主题</span>
                            <input
                              className="rwb-input"
                              disabled={locked}
                              placeholder="谣言, 广告"
                              value={joinCommaList(draft.semantic_filter.exclude_topics)}
                              onChange={(e) =>
                                updateDraft((prev) => ({
                                  ...prev,
                                  semantic_filter: {
                                    ...prev.semantic_filter,
                                    exclude_topics: splitCommaList(e.target.value),
                                  },
                                }))
                              }
                            />
                          </label>
                        </div>
                      )}
                    </div>

                    <div className="rwb-ph-subblock">
                      <div className="rwb-cr-head">
                        <h4 className="rwb-ph-subblock-title">数据口径绑定</h4>
                        {!locked && (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() =>
                              updateDraft((prev) => ({
                                ...prev,
                                data_bindings: [...prev.data_bindings, emptyBinding()],
                              }))
                            }
                          >
                            <ShellIcon name="plus" />
                            <span>添加绑定</span>
                          </Button>
                        )}
                      </div>
                      {draft.data_bindings.length === 0 ? (
                        <p className="rwb-muted-sm">
                          可绑定 DataHub 指标或 Excel 单元格，重跑时自动注入最新口径。
                        </p>
                      ) : (
                        draft.data_bindings.map((binding, idx) => (
                          <div key={`bind-${idx}`} className="rwb-ph-binding-row">
                            <Select
                              aria-label="绑定类型"
                              disabled={locked}
                              value={binding.kind}
                              onChange={(e) =>
                                updateDraft((prev) => ({
                                  ...prev,
                                  data_bindings: prev.data_bindings.map((b, i) =>
                                    i === idx ? { ...b, kind: e.target.value as DataBindingKind } : b,
                                  ),
                                }))
                              }
                            >
                              {DATA_BINDING_KINDS.map((opt) => (
                                <option key={opt.value} value={opt.value}>
                                  {opt.label}
                                </option>
                              ))}
                            </Select>
                            <input
                              className="rwb-input"
                              disabled={locked}
                              placeholder="指标名称"
                              value={binding.label}
                              onChange={(e) =>
                                updateDraft((prev) => ({
                                  ...prev,
                                  data_bindings: prev.data_bindings.map((b, i) =>
                                    i === idx ? { ...b, label: e.target.value } : b,
                                  ),
                                }))
                              }
                            />
                            {binding.kind === 'excel_cell' || binding.kind === 'excel_chart' ? (
                              <>
                                <input
                                  className="rwb-input"
                                  disabled={locked}
                                  placeholder="工作表"
                                  value={binding.sheet}
                                  onChange={(e) =>
                                    updateDraft((prev) => ({
                                      ...prev,
                                      data_bindings: prev.data_bindings.map((b, i) =>
                                        i === idx ? { ...b, sheet: e.target.value } : b,
                                      ),
                                    }))
                                  }
                                />
                                <input
                                  className="rwb-input"
                                  disabled={locked}
                                  placeholder="单元格如 B2"
                                  value={binding.coord}
                                  onChange={(e) =>
                                    updateDraft((prev) => ({
                                      ...prev,
                                      data_bindings: prev.data_bindings.map((b, i) =>
                                        i === idx ? { ...b, coord: e.target.value } : b,
                                      ),
                                    }))
                                  }
                                />
                              </>
                            ) : (
                              <input
                                className="rwb-input"
                                disabled={locked}
                                placeholder="指标键如 csi300_pe_ttm"
                                value={binding.metric_key}
                                onChange={(e) =>
                                  updateDraft((prev) => ({
                                    ...prev,
                                    data_bindings: prev.data_bindings.map((b, i) =>
                                      i === idx ? { ...b, metric_key: e.target.value } : b,
                                    ),
                                  }))
                                }
                              />
                            )}
                            {!locked && (
                              <Button
                                size="sm"
                                variant="ghost"
                                aria-label="删除绑定"
                                onClick={() =>
                                  updateDraft((prev) => ({
                                    ...prev,
                                    data_bindings: prev.data_bindings.filter((_, i) => i !== idx),
                                  }))
                                }
                              >
                                <ShellIcon name="trash" />
                              </Button>
                            )}
                          </div>
                        ))
                      )}
                    </div>

                    <div className="rwb-ph-subblock">
                      <h4 className="rwb-ph-subblock-title">字数与合规</h4>
                      <div className="rwb-ph-three-col">
                        <label className="rwb-ph-field">
                          <span>最少字数</span>
                          <input
                            className="rwb-input"
                            type="number"
                            min={0}
                            disabled={locked}
                            value={draft.constraints.min_chars ?? ''}
                            onChange={(e) =>
                              updateDraft((prev) => ({
                                ...prev,
                                constraints: {
                                  ...prev.constraints,
                                  min_chars: parseOptionalInt(e.target.value),
                                },
                              }))
                            }
                          />
                        </label>
                        <label className="rwb-ph-field">
                          <span>最多字数</span>
                          <input
                            className="rwb-input"
                            type="number"
                            min={1}
                            disabled={locked}
                            value={draft.constraints.max_chars ?? ''}
                            onChange={(e) =>
                              updateDraft((prev) => ({
                                ...prev,
                                constraints: {
                                  ...prev.constraints,
                                  max_chars: parseOptionalInt(e.target.value),
                                },
                              }))
                            }
                          />
                        </label>
                        <label className="rwb-ph-field">
                          <span>写作风格</span>
                          <input
                            className="rwb-input"
                            disabled={locked}
                            placeholder="买方审慎客观"
                            value={draft.constraints.tone}
                            onChange={(e) =>
                              updateDraft((prev) => ({
                                ...prev,
                                constraints: { ...prev.constraints, tone: e.target.value },
                              }))
                            }
                          />
                        </label>
                      </div>
                      <label className="rwb-ph-field">
                        <span>禁用词</span>
                        <input
                          className="rwb-input"
                          disabled={locked}
                          placeholder="逗号分隔，如 保本, 稳赚, 必涨"
                          value={joinCommaList(draft.constraints.forbidden_terms)}
                          onChange={(e) =>
                            updateDraft((prev) => ({
                              ...prev,
                              constraints: {
                                ...prev.constraints,
                                forbidden_terms: splitCommaList(e.target.value),
                              },
                            }))
                          }
                        />
                      </label>
                      <div className="rwb-ph-toggle-grid">
                        <ToggleSwitch
                          label="严格保留原文数值"
                          checked={draft.constraints.preserve_numbers}
                          disabled={locked}
                          onChange={(e) => {
                            const checked = e.target.checked;
                            setPreserveNumbers(checked);
                            updateDraft((prev) => ({
                              ...prev,
                              constraints: { ...prev.constraints, preserve_numbers: checked },
                            }));
                          }}
                        />
                        <ToggleSwitch
                          label="保留数据来源引用"
                          checked={draft.constraints.require_citations}
                          disabled={locked}
                          onChange={(e) =>
                            updateDraft((prev) => ({
                              ...prev,
                              constraints: { ...prev.constraints, require_citations: e.target.checked },
                            }))
                          }
                        />
                      </div>
                    </div>
                    </>
                  )}
                </div>
              </details>
            </div>
          </div>
        </div>
      ) : null}
    </GlassModal>
  );
}
