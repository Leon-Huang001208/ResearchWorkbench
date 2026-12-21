import { useEffect, useId, useRef, useState, type DragEvent, type FormEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  notifyToast,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { DataTable, type DataTableColumn, type DataTableRow } from './workspace-utils';
import {
  analyzeLogicIntake,
  applyHarnessToIntake,
  commitLogicIntake,
  dispatchHarnessCommittee,
  fetchLogicIntake,
  fmtNumber,
  fmtSignedPct,
} from './logic-api';
import {
  CLAIM_KIND_META,
  EVIDENCE_TIER_META,
  STANCE_META,
  type ClaimKind,
  type ClaimStance,
  type EvidenceTier,
  type IntakeProposedItem,
  type LogicIntakeBatch,
  type LogicIntakeHandoffPayload,
  type LogicThemeSummary,
} from './logic-types';

export interface LogicIntakeDrawerProps {
  open: boolean;
  onClose: () => void;
  batchId?: string | null;
  defaultThemeSlug?: string | null;
  defaultSymbol?: string | null;
  handoffDraft?: LogicIntakeHandoffPayload | null;
  themes?: LogicThemeSummary[];
  onCommitted?: (result?: { batchId?: string; refs?: Record<string, unknown> }) => void;
}

const ACCEPTED_EXTENSIONS = '.pptx,.pdf,.docx,.xlsx,.md,.txt,.zip';

function formatSeparationLine(item: string | { slide?: string | number; text: string; multiplier_tag?: string }): {
  tag?: string;
  text: string;
} {
  if (typeof item === 'string') return { text: item };
  const parts: string[] = [];
  if (item.slide !== undefined && item.slide !== null && String(item.slide).trim()) {
    parts.push(`Slide ${item.slide}`);
  }
  if (item.multiplier_tag) parts.push(item.multiplier_tag);
  return { tag: parts.join(' · ') || undefined, text: item.text || '' };
}

function severityTone(sev: string | undefined): { tone: Tone; label: string } {
  const s = String(sev || '').toLowerCase();
  if (s === 'danger' || s === 'high' || s === 'mismatch') return { tone: 'danger', label: '显著偏差' };
  if (s === 'warn' || s === 'warning' || s === 'medium') return { tone: 'warning', label: '需复核' };
  if (s === 'ok' || s === 'pass') return { tone: 'success', label: '核验一致' };
  return { tone: 'neutral', label: sev || '待核验' };
}

function buildHarnessPromptForBatch(batch: LogicIntakeBatch): string {
  const l0Flags = (batch.l0_crosscheck || [])
    .filter((row) => row.severity === 'danger' || row.severity === 'warn')
    .map((row) => `${row.field}: 文档声称 ${row.doc_value} vs L0 ${row.l0_value ?? '缺口'} (${row.note || ''})`)
    .join('；');
  const fragile = (batch.separation?.fragile_multipliers || []).join('；');
  const diffNote = batch.version_diff?.fake_undervaluation_flag
    ? `跨版本Diff预警：${batch.version_diff.note || '股价大幅回撤但远期营收假设未同步下修（警惕假低估）'}`
    : '';
  return [
    `请以「价值防错与红队投委会」视角精拆投料批次《${batch.title}》（信源：${batch.source_label || '未注明'}，标的：${batch.target_symbol || '未指定'}，主线：${batch.target_theme_slug || '未指定'}）。`,
    l0Flags ? `已撞出 L0 财报/PIT 偏差：${l0Flags}` : '',
    fragile ? `已检测到脆弱假设连乘：${fragile}` : '',
    diffNote,
    batch.raw_excerpt ? `文档关键摘录：\n${batch.raw_excerpt.slice(0, 1800)}` : '',
    '请输出：1) 行业趋势 vs 个股连乘剥离；2) 红队做空 5 问与公开数据查不到的高价值追问清单；3) 附一段标准 JSON 块（包含 proposed_items 与 red_team_questions）以便直接回填至 Logic OS。',
  ]
    .filter(Boolean)
    .join('\n\n');
}

export function LogicIntakeDrawer({
  open,
  onClose,
  batchId = null,
  defaultThemeSlug = null,
  defaultSymbol = null,
  handoffDraft = null,
  themes = [],
  onCommitted,
}: LogicIntakeDrawerProps) {
  const fileInputId = useId();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [inputMode, setInputMode] = useState<'file' | 'paste'>('file');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [pasteText, setPasteText] = useState('');
  const [titleInput, setTitleInput] = useState('');
  const [sourceLabel, setSourceLabel] = useState('');
  const [evidenceTier, setEvidenceTier] = useState<EvidenceTier>('L2');
  const [docDate, setDocDate] = useState('');
  const [targetThemeSlug, setTargetThemeSlug] = useState(defaultThemeSlug || '');
  const [targetSymbol, setTargetSymbol] = useState(defaultSymbol || '');

  const [loadingBatch, setLoadingBatch] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [applyingHarness, setApplyingHarness] = useState(false);
  const [error, setError] = useState('');

  const [batch, setBatch] = useState<LogicIntakeBatch | null>(null);
  const [proposedItems, setProposedItems] = useState<IntakeProposedItem[]>([]);
  const [showHarnessApply, setShowHarnessApply] = useState(false);
  const [harnessJsonInput, setHarnessJsonInput] = useState('');
  const [handoffBannerVisible, setHandoffBannerVisible] = useState(false);

  useEffect(() => {
    if (!open) {
      setHandoffBannerVisible(false);
      return;
    }
    setError('');
    setShowHarnessApply(false);
    setHarnessJsonInput('');
    if (!batchId) {
      setBatch(null);
      setProposedItems([]);
      if (handoffDraft) {
        setInputMode('paste');
        setSelectedFile(null);
        setTitleInput(handoffDraft.title || '');
        setPasteText(handoffDraft.text || '');
        setSourceLabel(handoffDraft.source_label || '');
        setEvidenceTier(handoffDraft.evidence_tier || 'L2');
        setDocDate(handoffDraft.doc_date || '');
        setTargetThemeSlug(handoffDraft.target_theme_slug || defaultThemeSlug || '');
        setTargetSymbol(handoffDraft.target_symbol || defaultSymbol || '');
        setHandoffBannerVisible(true);
      } else {
        setTargetThemeSlug(defaultThemeSlug || '');
        setTargetSymbol(defaultSymbol || '');
        setHandoffBannerVisible(false);
      }
      return;
    }

    const controller = new AbortController();
    setLoadingBatch(true);
    void fetchLogicIntake(batchId, controller.signal)
      .then((loaded) => {
        setBatch(loaded);
        setProposedItems(
          (loaded.proposed_items || []).map((item, idx) => ({
            ...item,
            id: item.id || `item-${idx}`,
            checked: item.checked !== false,
          })),
        );
        setTargetThemeSlug(loaded.target_theme_slug || defaultThemeSlug || '');
        setTargetSymbol(loaded.target_symbol || defaultSymbol || '');
        setSourceLabel(loaded.source_label || '');
        setEvidenceTier((loaded.evidence_tier as EvidenceTier) || 'L2');
      })
      .catch((err: unknown) => {
        if (err && typeof err === 'object' && 'name' in err && (err as { name?: string }).name === 'AbortError') {
          return;
        }
        setError(err instanceof Error ? err.message : '读取拆解批次失败');
      })
      .finally(() => {
        setLoadingBatch(false);
      });

    return () => controller.abort();
  }, [open, batchId, defaultThemeSlug, defaultSymbol, handoffDraft]);

  const resetToInputMode = () => {
    setBatch(null);
    setProposedItems([]);
    setSelectedFile(null);
    setPasteText('');
    setTitleInput('');
    setError('');
    setShowHarnessApply(false);
    setHarnessJsonInput('');
    setHandoffBannerVisible(false);
  };

  const handleFilePick = (file: File | null) => {
    if (!file) return;
    setSelectedFile(file);
    if (!titleInput.trim()) {
      setTitleInput(file.name.replace(/\.[^.]+$/, ''));
    }
    setError('');
  };

  const handleDrop = (e: DragEvent<HTMLLabelElement>) => {
    e.preventDefault();
    setDragOver(false);
    const file = e.dataTransfer?.files?.[0] || null;
    handleFilePick(file);
  };

  const handleAnalyzeSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');

    if (inputMode === 'file' && !selectedFile) {
      setError('请选择或拖入待拆解文件（支持 .pptx / .pdf / .docx / .xlsx / .md / .txt / .zip）');
      return;
    }
    if (inputMode === 'paste' && !pasteText.trim()) {
      setError('请粘贴纪要、研报要点或聊天摘录文本');
      return;
    }

    const formData = new FormData();
    if (inputMode === 'file' && selectedFile) {
      formData.append('file', selectedFile);
    } else {
      formData.append('text', pasteText.trim());
    }
    if (titleInput.trim()) formData.append('title', titleInput.trim());
    if (sourceLabel.trim()) formData.append('source_label', sourceLabel.trim());
    formData.append('evidence_tier', evidenceTier);
    if (docDate.trim()) formData.append('doc_date', docDate.trim());
    if (targetThemeSlug.trim()) formData.append('target_theme_slug', targetThemeSlug.trim());
    if (targetSymbol.trim()) formData.append('target_symbol', targetSymbol.trim().toUpperCase());

    setAnalyzing(true);
    try {
      const analyzed = await analyzeLogicIntake(formData);
      setBatch(analyzed);
      setProposedItems(
        (analyzed.proposed_items || []).map((item, idx) => ({
          ...item,
          id: item.id || `prop-${idx}`,
          checked: item.checked !== false,
        })),
      );
      if (analyzed.target_theme_slug) setTargetThemeSlug(analyzed.target_theme_slug);
      if (analyzed.target_symbol) setTargetSymbol(analyzed.target_symbol);
      if (analyzed.source_label) setSourceLabel(analyzed.source_label);
      notifyToast('拆解与 L0 撞库完成，请审阅并勾选落库项', { tone: 'success' });
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : '投料拆解失败，请稍后重试');
    } finally {
      setAnalyzing(false);
    }
  };

  const handleInspectChildBatch = async (childId: string) => {
    setLoadingBatch(true);
    setError('');
    try {
      const loaded = await fetchLogicIntake(childId);
      setBatch(loaded);
      setProposedItems(
        (loaded.proposed_items || []).map((item, idx) => ({
          ...item,
          id: item.id || `child-prop-${idx}`,
          checked: item.checked !== false,
        })),
      );
      setTargetThemeSlug(loaded.target_theme_slug || '');
      setTargetSymbol(loaded.target_symbol || '');
      setSourceLabel(loaded.source_label || '');
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : '读取子批次失败');
    } finally {
      setLoadingBatch(false);
    }
  };

  const updateProposedItem = (index: number, patch: Partial<IntakeProposedItem>) => {
    setProposedItems((prev) => prev.map((item, idx) => (idx === index ? { ...item, ...patch } : item)));
  };

  const addManualProposedItem = () => {
    setProposedItems((prev) => [
      ...prev,
      {
        id: `manual-${Date.now()}`,
        item_type: 'claim',
        checked: true,
        target_kind: targetSymbol.trim() ? 'entity' : 'theme',
        target_id: targetSymbol.trim() || targetThemeSlug.trim() || null,
        claim_kind: 'milestone',
        evidence_tier: evidenceTier,
        stance: 'neutral',
        title: '',
        body: '',
        verify_metric: '',
        verify_deadline: null,
        event_category: 'catalyst',
      },
    ]);
  };

  const handleCommit = async () => {
    if (!batch) return;
    const selected = proposedItems.filter((item) => item.checked && item.title.trim());
    if (selected.length === 0) {
      setError('请至少勾选一条带标题的落库项');
      return;
    }
    setCommitting(true);
    setError('');
    try {
      const res = await commitLogicIntake(batch.id, {
        target_theme_slug: targetThemeSlug.trim() || null,
        target_symbol: targetSymbol.trim() ? targetSymbol.trim().toUpperCase() : null,
        source_label: sourceLabel.trim() || batch.source_label || null,
        evidence_tier: evidenceTier,
        proposed_items: selected,
      });
      notifyToast(`已落库 ${selected.length} 条逻辑与证伪记录`, { tone: 'success' });
      onCommitted?.({ batchId: batch.id, refs: res.committed_refs });
      onClose();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : '落库失败，请检查字段后重试');
    } finally {
      setCommitting(false);
    }
  };

  const handleDispatchHarness = () => {
    if (!batch) return;
    dispatchHarnessCommittee({
      groupId: 'strategy',
      presetPerspectiveId: 'value-defense',
      prompt: buildHarnessPromptForBatch(batch),
      statusMessage: '已装载「价值防错与红队投委会」精拆任务',
    });
    setShowHarnessApply(true);
  };

  const handleApplyHarnessJson = async () => {
    if (!batch) return;
    const raw = harnessJsonInput.trim();
    if (!raw) {
      setError('请先粘贴 Harness 投委会输出的结构化 JSON 或 Markdown 代码块');
      return;
    }
    setApplyingHarness(true);
    setError('');
    try {
      let parsed: Record<string, unknown> | undefined;
      const fenced = /```(?:json)?\s*([\s\S]*?)```/i.exec(raw);
      const candidate = fenced ? fenced[1].trim() : raw;
      try {
        const obj = JSON.parse(candidate);
        if (obj && typeof obj === 'object' && !Array.isArray(obj)) {
          parsed = obj as Record<string, unknown>;
        }
      } catch {
        // Backend also supports raw_text fallback parsing
      }
      const updated = await applyHarnessToIntake(batch.id, {
        ...(parsed ? { payload: parsed } : {}),
        markdown: raw,
        perspective: 'value-defense',
      });
      setBatch(updated);
      setProposedItems(
        (updated.proposed_items || []).map((item, idx) => ({
          ...item,
          id: item.id || `harness-${idx}`,
          checked: item.checked !== false,
        })),
      );
      setHarnessJsonInput('');
      setShowHarnessApply(false);
      notifyToast('已合并 Harness 投委会结构化回填结果', { tone: 'success' });
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : '结构化回填失败，请确认 JSON 格式');
    } finally {
      setApplyingHarness(false);
    }
  };

  const l0Cols: DataTableColumn[] = [
    { key: 'field', label: '核验项', align: 'left' },
    { key: 'doc', label: '文档声称', align: 'right' },
    { key: 'l0', label: 'L0 实证', align: 'right' },
    { key: 'ratio', label: '偏差比', align: 'right' },
    { key: 'severity', label: '判定', align: 'left' },
    { key: 'note', label: '说明与来源', align: 'left' },
  ];

  const l0Rows: DataTableRow[] = (batch?.l0_crosscheck || []).map((row, idx) => {
    const meta = severityTone(row.severity);
    return {
      id: `l0-${idx}`,
      cells: {
        field: <strong>{row.field}</strong>,
        doc: <span className="rwb-logic-num">{String(row.doc_value ?? '--')}</span>,
        l0: <span className="rwb-logic-num">{row.l0_value != null ? String(row.l0_value) : 'L0_UNVERIFIED'}</span>,
        ratio: (
          <span className={`rwb-logic-num ${meta.tone === 'danger' ? 'rwb-logic-danger' : ''}`}>
            {typeof row.ratio === 'number' && Number.isFinite(row.ratio) ? `${fmtNumber(row.ratio, 2)}x` : '--'}
          </span>
        ),
        severity: <Badge tone={meta.tone} size="sm">{meta.label}</Badge>,
        note: (
          <span className="rwb-logic-muted" data-tooltip={`${row.note || ''} ${row.l0_source ? `[${row.l0_source}]` : ''}`.trim()}>
            {row.note || row.l0_source || '--'}
          </span>
        ),
      },
    };
  });

  const checkedCount = proposedItems.filter((item) => item.checked && item.title.trim()).length;

  const footer = batch ? (
    <div className="rwb-logic-toolbar" style={{ width: '100%' }}>
      <div className="rwb-logic-inline-actions">
        <Button variant="ghost" size="sm" onClick={resetToInputMode} disabled={committing}>
          新建拆解
        </Button>
        <Button variant="secondary" size="sm" onClick={handleDispatchHarness} disabled={committing}>
          <ShellIcon name="spark" className="ui-icon" />
          Harness 投委会精拆
        </Button>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setShowHarnessApply((prev) => !prev)}
          disabled={committing}
        >
          <ShellIcon name="code" className="ui-icon" />
          {showHarnessApply ? '收起回填' : '粘贴回填'}
        </Button>
      </div>
      <div className="rwb-logic-inline-actions">
        <Button variant="ghost" size="sm" onClick={onClose} disabled={committing}>
          取消
        </Button>
        <Button
          variant="primary"
          size="sm"
          pending={committing}
          disabled={batch.review_status === 'committed' || checkedCount === 0}
          onClick={() => { void handleCommit(); }}
        >
          {batch.review_status === 'committed' ? '已落库' : `一键落库 (${checkedCount})`}
        </Button>
      </div>
    </div>
  ) : (
    <div className="rwb-logic-modal-actions" style={{ width: '100%' }}>
      <Button variant="ghost" size="sm" onClick={onClose} disabled={analyzing}>
        取消
      </Button>
      <Button
        variant="primary"
        size="sm"
        pending={analyzing}
        onClick={(e) => { void handleAnalyzeSubmit(e as unknown as FormEvent); }}
      >
        开始拆解
      </Button>
    </div>
  );

  return (
    <GlassModal
      title={batch ? `拆解审阅 · ${batch.title}` : '投料拆解与 L0 撞库'}
      open={open}
      onClose={onClose}
      drawer
      size="lg"
      footer={footer}
    >
      <div className="rwb-logic-drawer-stack" data-logic-intake-drawer="true">
        {error ? (
          <StatusBanner tone="danger" title="操作提示" onDismiss={() => setError('')}>
            {error}
          </StatusBanner>
        ) : null}

      {!batch && handoffBannerVisible ? (
          <StatusBanner
            tone="info"
            data-logic-intake-handoff-banner="true"
            onDismiss={() => setHandoffBannerVisible(false)}
          >
            已从情报载入原文，点击开始拆解即可执行 L0 撞库
          </StatusBanner>
        ) : null}

        {loadingBatch ? (
          <StateView variant="loading" layout="detail" title="正在加载拆解批次" />
        ) : !batch ? (
          <form className="rwb-logic-drawer-stack" onSubmit={(e) => { void handleAnalyzeSubmit(e); }}>
            <SegmentedControl
              label="投料方式"
              hideLegend
              size="sm"
              value={inputMode}
              options={[
                { value: 'file', label: '上传文件 / ZIP 批量包' },
                { value: 'paste', label: '粘贴纪要 / 研报文本' },
              ]}
              onChange={(val) => setInputMode(val as 'file' | 'paste')}
            />

            {inputMode === 'file' ? (
              <label
                htmlFor={fileInputId}
                className={`rwb-logic-dropzone${dragOver ? ' is-dragover' : ''}`}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragOver(true);
                }}
                onDragLeave={() => setDragOver(false)}
                onDrop={handleDrop}
              >
                <input
                  id={fileInputId}
                  ref={fileInputRef}
                  type="file"
                  accept={ACCEPTED_EXTENSIONS}
                  onChange={(e) => handleFilePick(e.target.files?.[0] || null)}
                />
                <ShellIcon name="upload" className="ui-icon" />
                <strong>{selectedFile ? selectedFile.name : '拖拽文件至此，或点击选择'}</strong>
                <span className="rwb-logic-muted" style={{ fontSize: 'var(--text-xs)' }}>
                  支持 .pptx / .pdf / .docx / .xlsx / .md / .txt / .zip（单文件 ≤ 20 MiB，自动执行趋势/连乘剥离与 L0 财报撞库）
                </span>
              </label>
            ) : (
              <Field label="原始研究文本" required>
                {(attrs) => (
                  <textarea
                    {...attrs}
                    className="rwb-logic-textarea"
                    rows={8}
                    placeholder="粘贴卖方纪要、私募观点、电话会笔记或公告关键段落…"
                    value={pasteText}
                    onChange={(e) => setPasteText(e.target.value)}
                  />
                )}
              </Field>
            )}

            <div className="rwb-logic-form-grid">
              <Field label="标题（留空自动提取）">
                {(attrs) => (
                  <input
                    {...attrs}
                    type="text"
                    className="rwb-logic-input"
                    placeholder="如：禾盛新材 26H1 点评"
                    value={titleInput}
                    onChange={(e) => setTitleInput(e.target.value)}
                  />
                )}
              </Field>
              <Field label="信源 / 团队名">
                {(attrs) => (
                  <input
                    {...attrs}
                    type="text"
                    className="rwb-logic-input"
                    placeholder="如：丁柔茵团队 / 某私募"
                    value={sourceLabel}
                    onChange={(e) => setSourceLabel(e.target.value)}
                  />
                )}
              </Field>
              <Field label="初始证据等级">
                {(attrs) => (
                  <Select
                    {...attrs}
                    value={evidenceTier}
                    onChange={(e) => setEvidenceTier(e.target.value as EvidenceTier)}
                  >
                    <option value="L2">L2 卖方/二手（默认待证伪）</option>
                    <option value="L1">L1 一手调研/实拍</option>
                    <option value="L0">L0 公告/财报硬证</option>
                  </Select>
                )}
              </Field>
              <Field label="原文日期">
                {(attrs) => (
                  <input
                    {...attrs}
                    type="date"
                    className="rwb-logic-input"
                    value={docDate}
                    onChange={(e) => setDocDate(e.target.value)}
                  />
                )}
              </Field>
              <Field label="归属主线（可选）">
                {(attrs) => (
                  <Select
                    {...attrs}
                    value={targetThemeSlug}
                    onChange={(e) => setTargetThemeSlug(e.target.value)}
                  >
                    <option value="">自动识别或暂不绑定</option>
                    {themes.map((t) => (
                      <option key={t.slug} value={t.slug}>{t.name}</option>
                    ))}
                  </Select>
                )}
              </Field>
              <Field label="关联标的代码（可选）">
                {(attrs) => (
                  <input
                    {...attrs}
                    type="text"
                    className="rwb-logic-input"
                    placeholder="如 002290.SZ / 603682.SH"
                    value={targetSymbol}
                    onChange={(e) => setTargetSymbol(e.target.value)}
                  />
                )}
              </Field>
            </div>
          </form>
        ) : (
          <div className="rwb-logic-drawer-stack">
            {/* Batch Meta Summary */}
            <div className="rwb-logic-well">
              <div className="rwb-logic-row-head">
                <Badge tone={batch.review_status === 'committed' ? 'success' : 'warning'} size="sm">
                  {batch.review_status === 'committed' ? '已落库' : '待审阅'}
                </Badge>
                <Badge tone={EVIDENCE_TIER_META[batch.evidence_tier]?.tone || 'neutral'} size="sm">
                  {EVIDENCE_TIER_META[batch.evidence_tier]?.label || batch.evidence_tier}
                </Badge>
                <span className="rwb-logic-muted" style={{ fontSize: 'var(--text-xs)' }}>
                  {batch.original_filename || batch.input_type}
                  {batch.parse_meta?.page_count ? ` · ${batch.parse_meta.page_count} 页` : ''}
                  {batch.parse_meta?.char_count ? ` · ${batch.parse_meta.char_count} 字` : ''}
                  {batch.doc_date ? ` · ${batch.doc_date}` : ''}
                </span>
              </div>

              <div className="rwb-logic-form-grid">
                <Field label="绑定主线">
                  {(attrs) => (
                    <Select
                      {...attrs}
                      value={targetThemeSlug}
                      onChange={(e) => setTargetThemeSlug(e.target.value)}
                    >
                      <option value="">未绑定主线</option>
                      {themes.map((t) => (
                        <option key={t.slug} value={t.slug}>{t.name}</option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="绑定标的">
                  {(attrs) => (
                    <input
                      {...attrs}
                      type="text"
                      className="rwb-logic-input"
                      placeholder="如 002290.SZ"
                      value={targetSymbol}
                      onChange={(e) => setTargetSymbol(e.target.value)}
                    />
                  )}
                </Field>
                <Field label="信源名称">
                  {(attrs) => (
                    <input
                      {...attrs}
                      type="text"
                      className="rwb-logic-input"
                      value={sourceLabel}
                      onChange={(e) => setSourceLabel(e.target.value)}
                    />
                  )}
                </Field>
              </div>

              {batch.parse_meta?.warnings?.length ? (
                <StatusBanner tone="warning" title="解析提示">
                  {batch.parse_meta.warnings.join('；')}
                </StatusBanner>
              ) : null}

              {(batch.children || batch.child_batches) && (batch.children || batch.child_batches)!.length > 0 ? (
                <div className="rwb-logic-list">
                  <strong style={{ fontSize: 'var(--text-xs)' }}>ZIP 批量包已拆出 {(batch.children || batch.child_batches)!.length} 份子文档：</strong>
                  {(batch.children || batch.child_batches)!.map((child) => (
                    <div key={child.id} className="rwb-logic-row">
                      <div className="rwb-logic-row-main">
                        <span className="rwb-logic-row-title">{child.title || child.original_filename}</span>
                        <span className="rwb-logic-row-meta">
                          <span>{child.target_symbol || '未识别标的'}</span>
                          <span>{child.review_status === 'committed' ? '已落库' : '待审阅'}</span>
                        </span>
                      </div>
                      <Button variant="secondary" size="sm" onClick={() => { void handleInspectChildBatch(child.id); }}>
                        审阅此份
                      </Button>
                    </div>
                  ))}
                </div>
              ) : null}
            </div>

            {/* Harness Structured Apply Panel */}
            {showHarnessApply ? (
              <div className="rwb-logic-well">
                <div className="rwb-logic-section-head">
                  <h3>粘贴 Harness 投委会结构化回填</h3>
                  <Button
                    variant="primary"
                    size="sm"
                    pending={applyingHarness}
                    onClick={() => { void handleApplyHarnessJson(); }}
                  >
                    应用回填
                  </Button>
                </div>
                <textarea
                  className="rwb-logic-textarea"
                  rows={5}
                  aria-label="Harness 结构化回填 JSON"
                  placeholder='粘贴包含 {"proposed_items": [...], "red_team_questions": [...]} 的 JSON 或 Markdown 代码块…'
                  value={harnessJsonInput}
                  onChange={(e) => setHarnessJsonInput(e.target.value)}
                />
              </div>
            ) : null}

            {/* Stage 1: Industry Logic vs Company Multiplier Separation */}
            <section className="rwb-logic-drawer-stack">
              <div className="rwb-logic-section-head">
                <h3>1. 逻辑剥离（行业大逻辑 vs 个股连乘链）</h3>
              </div>

              {batch.separation?.fragile_multipliers && batch.separation.fragile_multipliers.length > 0 ? (
                <StatusBanner tone="warning" title="检测到多重未验证假设连乘">
                  {batch.separation.fragile_multipliers.join('；')}
                </StatusBanner>
              ) : null}

              <div className="rwb-logic-grid-2">
                <div className="rwb-logic-well">
                  <strong style={{ fontSize: 'var(--text-sm)' }}>行业大逻辑（L1 趋势）</strong>
                  {batch.separation?.industry_logic?.length ? (
                    <div className="rwb-logic-list">
                      {batch.separation.industry_logic.map((entry, idx) => {
                        const fmt = formatSeparationLine(entry);
                        return (
                          <p key={idx} className="rwb-logic-row-desc">
                            {fmt.tag ? <Badge tone="neutral" size="sm">{fmt.tag}</Badge> : null}{' '}
                            {fmt.text}
                          </p>
                        );
                      })}
                    </div>
                  ) : (
                    <p className="rwb-logic-row-desc">未检测到明确行业主线趋势段落。</p>
                  )}
                </div>

                <div className="rwb-logic-well">
                  <strong style={{ fontSize: 'var(--text-sm)' }}>个股假设连乘链（待证伪）</strong>
                  {batch.separation?.company_chain?.length ? (
                    <div className="rwb-logic-list">
                      {batch.separation.company_chain.map((entry, idx) => {
                        const fmt = formatSeparationLine(entry);
                        return (
                          <p key={idx} className="rwb-logic-row-desc">
                            {fmt.tag ? <Badge tone="warning" size="sm">{fmt.tag}</Badge> : null}{' '}
                            {fmt.text}
                          </p>
                        );
                      })}
                    </div>
                  ) : (
                    <p className="rwb-logic-row-desc">未提取到高风险个股假设连乘语句。</p>
                  )}
                </div>
              </div>
            </section>

            {/* Stage 2: L0 Fact Crosscheck */}
            <section className="rwb-logic-drawer-stack">
              <div className="rwb-logic-section-head">
                <h3>2. L0 财报 / PIT 事实撞库表</h3>
                <span className="rwb-logic-count">{l0Rows.length} 项核验</span>
              </div>
              <DataTable
                ariaLabel="L0 事实撞库核验表"
                columns={l0Cols}
                rows={l0Rows}
                dense
                emptyTitle="无显著数值撞库项"
                emptyText="当前文档未提取到可与财报/PIT 对照的历史财务声称，或该标的暂无 L0 财报记录。"
              />
            </section>

            {/* Stage 3: Cross-Version Diff & Cross-Source Conflicts */}
            {(batch.version_diff && (batch.version_diff.prev_batch_id || batch.version_diff.note || batch.version_diff.fake_undervaluation_flag)) ||
            (batch.detected_conflicts && batch.detected_conflicts.length > 0) ? (
              <section className="rwb-logic-drawer-stack">
                <div className="rwb-logic-section-head">
                  <h3>3. 跨版本 Diff 与跨源冲突预警</h3>
                </div>

                {batch.version_diff && (batch.version_diff.prev_batch_id || batch.version_diff.fake_undervaluation_flag || batch.version_diff.note) ? (
                  <StatusBanner
                    tone={batch.version_diff.fake_undervaluation_flag ? 'danger' : 'info'}
                    title={
                      batch.version_diff.fake_undervaluation_flag
                        ? '跨版本 Diff 红灯：警惕假低估陷阱（股价大跌而远期分母未下修）'
                        : '跨版本假设演变对比'
                    }
                  >
                    <div>
                      对比前版（{batch.version_diff.prev_date || '--'}）：
                      股价变动 <strong className="rwb-logic-num">{fmtSignedPct(batch.version_diff.price_chg_pct, 1)}</strong> ·
                      远期营收假设变动 <strong className="rwb-logic-num">{fmtSignedPct(batch.version_diff.rev_assumption_chg_pct, 1)}</strong>
                    </div>
                    {batch.version_diff.note ? <div>{batch.version_diff.note}</div> : null}
                  </StatusBanner>
                ) : null}

                {batch.detected_conflicts && batch.detected_conflicts.length > 0 ? (
                  <StatusBanner tone="warning" title={`检测到 ${batch.detected_conflicts.length} 条跨源/同所立场冲突`}>
                    <div className="rwb-logic-list">
                      {batch.detected_conflicts.map((c, idx) => (
                        <div key={`${c.existing_claim_id}-${idx}`}>
                          已有观点 [{c.existing_source_label || '历史记录'} · {STANCE_META[c.existing_stance]?.label || c.existing_stance}]：
                          <strong>{c.existing_title}</strong>
                          {c.note ? `（${c.note}）` : ''}
                        </div>
                      ))}
                    </div>
                  </StatusBanner>
                ) : null}
              </section>
            ) : null}

            {/* Stage 4: Editable & Checkable Proposed Items */}
            <section className="rwb-logic-drawer-stack">
              <div className="rwb-logic-section-head">
                <h3>4. 待审核落库清单（可勾选与编辑）</h3>
                <Button variant="ghost" size="sm" onClick={addManualProposedItem}>
                  <ShellIcon name="plus" className="ui-icon" />
                  补充条目
                </Button>
              </div>

              {proposedItems.length === 0 ? (
                <StateView variant="empty" title="暂无自动抽取条目">
                  <p>可点击右上角「补充条目」手动录入核心假设、证伪期限或硬条款后落库。</p>
                </StateView>
              ) : (
                <div className="rwb-logic-drawer-stack">
                  {proposedItems.map((item, idx) => (
                    <div key={item.id || idx} className="rwb-logic-proposed-item">
                      <div className="rwb-logic-proposed-head">
                        <label className="rwb-logic-checkbox-wrap">
                          <input
                            type="checkbox"
                            className="rwb-logic-checkbox"
                            checked={item.checked}
                            onChange={(e) => updateProposedItem(idx, { checked: e.target.checked })}
                          />
                          <span>落库</span>
                        </label>
                        <Select
                          aria-label="条目类型"
                          value={item.claim_kind || 'thesis'}
                          onChange={(e) => updateProposedItem(idx, { claim_kind: e.target.value as ClaimKind })}
                        >
                          {(Object.keys(CLAIM_KIND_META) as ClaimKind[]).map((kind) => (
                            <option key={kind} value={kind}>{CLAIM_KIND_META[kind].label}</option>
                          ))}
                        </Select>
                        <Select
                          aria-label="证据等级"
                          value={item.evidence_tier || 'L2'}
                          onChange={(e) => updateProposedItem(idx, { evidence_tier: e.target.value as EvidenceTier })}
                        >
                          <option value="L0">L0 硬证</option>
                          <option value="L1">L1 一手</option>
                          <option value="L2">L2 待证伪</option>
                        </Select>
                        <Select
                          aria-label="方向立场"
                          value={item.stance || 'neutral'}
                          onChange={(e) => updateProposedItem(idx, { stance: e.target.value as ClaimStance })}
                        >
                          <option value="bullish">看多</option>
                          <option value="neutral">中性</option>
                          <option value="bearish">看空/质疑</option>
                        </Select>
                        <input
                          type="date"
                          className="rwb-logic-input"
                          style={{ width: '9.5rem' }}
                          aria-label="验证截止日期"
                          value={item.verify_deadline || item.event_date || ''}
                          onChange={(e) =>
                            updateProposedItem(idx, {
                              verify_deadline: e.target.value || null,
                              event_date: e.target.value || null,
                            })
                          }
                        />
                      </div>
                      <input
                        type="text"
                        className="rwb-logic-input"
                        aria-label="命题标题"
                        placeholder="输入简洁明确的命题或硬条款标题…"
                        value={item.title}
                        onChange={(e) => updateProposedItem(idx, { title: e.target.value })}
                      />
                      <input
                        type="text"
                        className="rwb-logic-input"
                        aria-label="可量化验证口径或正文说明"
                        placeholder="可量化验证口径或摘录证据（可选）"
                        value={item.verify_metric || item.body || ''}
                        onChange={(e) => updateProposedItem(idx, { verify_metric: e.target.value, body: e.target.value })}
                      />
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        )}
      </div>
    </GlassModal>
  );
}
