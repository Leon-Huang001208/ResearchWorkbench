import { useEffect, useMemo, useState } from 'react';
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
  { value: 'low', label: '低 (low)' },
  { value: 'medium', label: '中 (medium)' },
  { value: 'high', label: '高 (high)' },
  { value: 'max', label: '深度 (max)' },
];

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
  onClose,
  onSaved,
  onApplied,
}: PlaceholderRulePanelProps) {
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

  const formatExt = (filename.split('.').pop() || '').toUpperCase();
  const hasBlockingConstraint = Boolean(
    rerunResult?.constraint_checks && !rerunResult.constraint_checks.passed,
  );

  return (
    <GlassModal
      open={open && Boolean(slot && draft)}
      drawer
      size="lg"
      title={slot ? `占位符与章节规则 · ${slot.label || slot.slot_id}` : '占位符与章节规则'}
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
        <div className="rwb-stack-md rwb-ph-drawer" data-placeholder-rule-panel="">
          {error && <StatusBanner tone="danger">{error}</StatusBanner>}
          {jsonError && <StatusBanner tone="warning">{jsonError}</StatusBanner>}

          {/* Top Slot Context & Quick Switch */}
          <section className="rwb-ph-meta-bar">
            <div className="rwb-action-row">
              <Badge size="sm" tone="neutral">
                {formatExt || 'DOC'}
              </Badge>
              <Badge size="sm" tone={slot.placeholder_key ? 'info' : 'neutral'}>
                {slot.placeholder_key ? `{{${slot.placeholder_key}}}` : '章节段落'}
              </Badge>
              <Badge size="sm" tone={slot.has_custom_rule ? 'success' : 'neutral'}>
                {slot.has_custom_rule ? '已自定义规则' : '默认规则'}
              </Badge>
            </div>
            {allSlots.length > 1 && (
              <Select
                aria-label="切换槽位"
                value={slot.slot_id}
                onChange={(e) => {
                  const found = allSlots.find((item) => item.slot_id === e.target.value);
                  if (found) onSelectSlot(found);
                }}
              >
                {allSlots.map((item) => (
                  <option key={item.slot_id} value={item.slot_id}>
                    {item.section ? `[${item.section}] ` : ''}
                    {item.label || item.slot_id}
                  </option>
                ))}
              </Select>
            )}
          </section>

          {slot.current_value !== undefined && (
            <div className="rwb-ph-current-box">
              <span className="rwb-ph-field-kicker">当前原文</span>
              <p className="rwb-ph-current-text">{slot.current_value || '（空段落）'}</p>
            </div>
          )}

          {/* Structured Form vs Raw JSON Editor */}
          <div className="rwb-action-row rwb-ph-mode-row">
            <SegmentedControl
              label="规则编辑视图"
              hideLegend
              size="sm"
              value={editorTab}
              options={[
                { value: 'form', label: '结构化配置' },
                { value: 'json', label: 'JSON 源码' },
              ]}
              onChange={(val) => setEditorTab(val as 'form' | 'json')}
            />
            <span className="rwb-muted-sm">
              替换模式：{draft.replace_mode === 'token' ? '仅替换占位符' : '替换整段'}
            </span>
          </div>

          {editorTab === 'json' ? (
            <label className="rwb-ph-field">
              <span className="rwb-ph-field-kicker">槽位 JSON 规则（支持直接粘贴与微调）</span>
              <textarea
                className="rwb-ph-json-area"
                rows={16}
                spellCheck={false}
                disabled={locked}
                data-placeholder-json-editor=""
                value={jsonText}
                onChange={(e) => handleJsonChange(e.target.value)}
              />
            </label>
          ) : (
            <div className="rwb-stack-md rwb-ph-form-grid">
              {/* Prompt & Keywords */}
              <section className="rwb-ph-section rwb-stack-xs">
                <h4>提示词与检索关键词</h4>
                <label className="rwb-ph-field">
                  <span>槽位专属提示词 (prompt)</span>
                  <textarea
                    rows={3}
                    disabled={locked}
                    placeholder="例如：结合本周资金流与估值变化，用 150 字提炼核心配置观点，不编造数字"
                    value={draft.prompt}
                    onChange={(e) => updateDraft((prev) => ({ ...prev, prompt: e.target.value }))}
                  />
                </label>
                <div className="rwb-ph-two-col">
                  <label className="rwb-ph-field">
                    <span>检索关键词 (keywords，逗号分隔)</span>
                    <input
                      className="rwb-input"
                      disabled={locked}
                      placeholder="ETF, 资金净流入, 创业板50"
                      value={joinCommaList(draft.keywords)}
                      onChange={(e) =>
                        updateDraft((prev) => ({ ...prev, keywords: splitCommaList(e.target.value) }))
                      }
                    />
                  </label>
                  <label className="rwb-ph-field">
                    <span>回写模式 (replace_mode)</span>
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
                      <option value="paragraph">整段替换 (paragraph)</option>
                      <option value="token">仅替换占位符 (token)</option>
                    </Select>
                  </label>
                </div>
              </section>

              {/* Knowledge Scope */}
              <section className="rwb-ph-section rwb-stack-xs">
                <h4>知识库范围 (knowledge_scope)</h4>
                <div className="rwb-ph-two-col">
                  <label className="rwb-ph-field">
                    <span>检索范围模式</span>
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
                      <option value="all">全部知识库 (all)</option>
                      <option value="selected">指定知识库 / 文档 (selected)</option>
                      <option value="none">不检索知识库 (none)</option>
                    </Select>
                  </label>
                  <label className="rwb-ph-field">
                    <span>时间窗口（天，留空不限）</span>
                    <input
                      className="rwb-input"
                      type="number"
                      min={1}
                      max={3650}
                      disabled={locked}
                      placeholder="例如 30"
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
                {draft.knowledge_scope.mode === 'selected' && (
                  <div className="rwb-ph-two-col">
                    <label className="rwb-ph-field">
                      <span>知识库 ID (kb_ids)</span>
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
                      <span>指定文档 ID (doc_ids)</span>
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
              </section>

              {/* RAG & Rerank & Semantic Filter */}
              <section className="rwb-ph-section rwb-stack-xs">
                <h4>RAG 检索、重排与语义筛选</h4>
                <div className="rwb-ph-toggle-grid">
                  <ToggleSwitch
                    label="启用 RAG (rag_config)"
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
                    label="启用重排 (rerank)"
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
                    label="启用语义筛选 (semantic_filter)"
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
                <div className="rwb-ph-three-col">
                  <label className="rwb-ph-field">
                    <span>RAG Top-K</span>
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
                    <span>Hybrid Alpha (0-1)</span>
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
                            hybrid_alpha: Math.min(1, Math.max(0, Number.parseFloat(e.target.value || '0.5') || 0)),
                          },
                        }))
                      }
                    />
                  </label>
                  <label className="rwb-ph-field">
                    <span>重排 Top-N</span>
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
                    <span>重排模型 (rerank.model)</span>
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
                      <span>最低语义分 (min_score)</span>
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
                      <span>包含主题 (include_topics)</span>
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
                      <span>排除主题 (exclude_topics)</span>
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
              </section>

              {/* Data Bindings */}
              <section className="rwb-ph-section rwb-stack-xs">
                <div className="rwb-cr-head">
                  <h4>数据绑定口径 (data_bindings)</h4>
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
                    暂无数据绑定；添加 DataHub/PIT 指标或 Excel 单元格后，单节重跑可自动注入最新口径。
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
                        placeholder="指标显示名"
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
                            placeholder="Sheet 名称"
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
                          placeholder="metric_key（如 csi300_pe_ttm）"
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
              </section>

              {/* Constraints */}
              <section className="rwb-ph-section rwb-stack-xs">
                <h4>字数与合规约束 (constraints)</h4>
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
                          constraints: { ...prev.constraints, min_chars: parseOptionalInt(e.target.value) },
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
                          constraints: { ...prev.constraints, max_chars: parseOptionalInt(e.target.value) },
                        }))
                      }
                    />
                  </label>
                  <label className="rwb-ph-field">
                    <span>语气风格 (tone)</span>
                    <input
                      className="rwb-input"
                      disabled={locked}
                      placeholder="机构买方审慎客观"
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
                  <span>禁用词列表 (forbidden_terms，逗号分隔)</span>
                  <input
                    className="rwb-input"
                    disabled={locked}
                    placeholder="保本, 稳赚, 必涨"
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
                    label="严格保留原文数值顺序"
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
                    label="要求保留数据口径/引用"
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
              </section>
            </div>
          )}

          {/* Single-Slot Rerun Execution & Inline Diff */}
          <section className="rwb-ph-rerun-box rwb-stack-sm" data-placeholder-rerun-section="">
            <div className="rwb-cr-head">
              <h4>单节精准重跑（仅局部更新当前槽位）</h4>
              <Badge size="sm" tone="neutral">
                不动其他章节
              </Badge>
            </div>

            <div className="rwb-ph-three-col">
              <label className="rwb-ph-field">
                <span>执行模式</span>
                <Select
                  disabled={locked || rerunning}
                  value={rerunMode}
                  onChange={(e) => setRerunMode(e.target.value as 'agent' | 'data_only' | 'override')}
                >
                  <option value="agent">外置 Harness AI 重跑</option>
                  <option value="data_only">仅按数据绑定刷新</option>
                  <option value="override">手动替换对比</option>
                </Select>
              </label>

              {rerunMode === 'agent' && (
                <>
                  <label className="rwb-ph-field">
                    <span>外置 Harness</span>
                    <Select
                      disabled={locked || rerunning}
                      value={agentId}
                      onChange={(e) => setAgentId(e.target.value)}
                    >
                      {harnesses.length === 0 ? (
                        <option value="">默认外置 Harness</option>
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
                    <span>思考档位</span>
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
                  placeholder="输入拟替换的段落文本以生成红删绿增对比并执行约束校验"
                  value={overrideText}
                  onChange={(e) => setOverrideText(e.target.value)}
                />
              </label>
            ) : (
              <label className="rwb-ph-field">
                <span>本次补充指令（可选）</span>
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
                label="本次重跑严禁改动数字"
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
                <ShellIcon name="spark" />
                <span>单节重跑预览</span>
              </Button>
            </div>

            {/* Handoff Prompt Fallback */}
            {rerunResult?.status === 'handoff' && rerunResult.handoff_prompt && (
              <div className="rwb-ph-diff-card rwb-stack-xs">
                <div className="rwb-cr-head">
                  <strong>桌面端代理派发提示词</strong>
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

            {/* Inline Track Changes Diff Preview */}
            {rerunResult?.status === 'completed' && diffSegments && (
              <div className="rwb-ph-diff-card rwb-stack-sm" data-placeholder-rerun-diff="">
                <div className="rwb-cr-head">
                  <strong>单节重跑红删绿增预览</strong>
                  <div className="rwb-action-row">
                    {rerunResult.constraint_checks && (
                      <Badge
                        size="sm"
                        tone={rerunResult.constraint_checks.passed ? 'success' : 'danger'}
                      >
                        {rerunResult.constraint_checks.passed ? '约束校验通过' : '约束拦截'}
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
          </section>
        </div>
      ) : null}
    </GlassModal>
  );
}
