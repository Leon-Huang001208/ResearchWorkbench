import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  TightSelect,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { SmartUpdateModal, TemplateBindingsModal } from './ReportBindingUpdateModals';
import { TemplatePackageStudio } from './reports/TemplatePackageStudio';
import type { ReportProjectSummary } from './workspace-types';
import {
  reportRequest,
  type Period,
  type SmartTemplateExtractResponse,
  type SmartTemplateItem,
  type SmartTemplateSection,
  type SmartTemplateSlot,
  type TemplateDimension,
  type TemplateScope,
  type TemplateSlotRole,
} from './report-editor-api';

const DIMENSION_META: Array<{ id: TemplateDimension; label: string }> = [
  { id: 'visual', label: '视觉' },
  { id: 'structure', label: '结构' },
  { id: 'data', label: '数据' },
  { id: 'analysis', label: '分析' },
  { id: 'writing', label: '写作' },
  { id: 'production', label: '生产' },
];

const SCOPE_OPTIONS: Array<{ value: string; label: string }> = [
  { value: 'all', label: '全部粒度' },
  { value: 'full', label: '整份报告' },
  { value: 'section', label: '章节 / 单页' },
  { value: 'block', label: '图表 / 规则块' },
];

const ROLE_LABELS: Record<TemplateSlotRole, string> = {
  fixed: '固定原文',
  dynamic_numeric: '动态数字',
  dynamic_narrative: '重新分析',
};

function roleTone(role: TemplateSlotRole): 'neutral' | 'info' | 'warning' {
  if (role === 'fixed') return 'neutral';
  if (role === 'dynamic_numeric') return 'info';
  return 'warning';
}

function todayPeriod(): string {
  return new Date().toLocaleDateString('sv-SE');
}

export function ReportTemplateLibrary({
  base,
  projects,
  onCreatedDraft,
  externalView,
  hideViewSwitch = false,
}: {
  base: string;
  projects: ReportProjectSummary[];
  onCreatedDraft: (period: Period) => void;
  externalView?: 'packages' | 'smart';
  hideViewSwitch?: boolean;
}) {
  const api = base + '/api/research';
  const [libraryView, setLibraryView] = useState<'packages' | 'smart'>('packages');
  const activeView = externalView ?? libraryView;
  const [items, setItems] = useState<SmartTemplateItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [scopeFilter, setScopeFilter] = useState('all');
  const [dimensionFilter, setDimensionFilter] = useState('all');
  const [query, setQuery] = useState('');

  // Extract modal state
  const [extractOpen, setExtractOpen] = useState(false);
  const [extractSourceMode, setExtractSourceMode] = useState<'history' | 'upload'>('history');
  const [runs, setRuns] = useState<Period[]>([]);
  const [selectedWorkflow, setSelectedWorkflow] = useState('');
  const [selectedRunIds, setSelectedRunIds] = useState<string[]>([]);
  const [uploadDocs, setUploadDocs] = useState<File[]>([]);
  const [uploadBooks, setUploadBooks] = useState<File[]>([]);
  const docsInputRef = useRef<HTMLInputElement>(null);
  const booksInputRef = useRef<HTMLInputElement>(null);
  const [extracting, setExtracting] = useState(false);
  const [extractError, setExtractError] = useState('');
  const [extracted, setExtracted] = useState<SmartTemplateExtractResponse | null>(null);
  const [draftName, setDraftName] = useState('');
  const [draftScope, setDraftScope] = useState<TemplateScope>('full');
  const [draftDims, setDraftDims] = useState<TemplateDimension[]>(DIMENSION_META.map((d) => d.id));
  const [keptSectionIds, setKeptSectionIds] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);

  // Inspect / edit drawer state
  const [inspectItem, setInspectItem] = useState<SmartTemplateItem | null>(null);
  const [editSections, setEditSections] = useState<SmartTemplateSection[]>([]);
  const [editSaving, setEditSaving] = useState(false);

  // Phase 2C: binding confirmation & smart update modals
  const [bindingTarget, setBindingTarget] = useState<SmartTemplateItem | null>(null);
  const [updateTarget, setUpdateTarget] = useState<SmartTemplateItem | null>(null);

  // Compose & apply modal state
  const [applyTarget, setApplyTarget] = useState<SmartTemplateItem | null>(null);
  const [applyTitle, setApplyTitle] = useState('');
  const [applyPeriod, setApplyPeriod] = useState(todayPeriod);
  const [applyPrompt, setApplyPrompt] = useState('');
  const [applySectionIds, setApplySectionIds] = useState<string[]>([]);
  const [extraIds, setExtraIds] = useState<string[]>([]);
  const [inheritDims, setInheritDims] = useState<TemplateDimension[]>(DIMENSION_META.map((d) => d.id));
  const [applying, setApplying] = useState(false);
  const [applyError, setApplyError] = useState('');

  const availableProjects = useMemo(
    () => projects.filter((p) => p.currentVersion && p.status !== 'disabled'),
    [projects],
  );

  const loadTemplates = useCallback(
    async ({ silent = false }: { silent?: boolean } = {}) => {
      if (silent) setRefreshing(true);
      else setLoading(true);
      setError('');
      try {
        const res = await reportRequest<{ items: SmartTemplateItem[] }>(api + '/report-templates');
        setItems(res.items || []);
      } catch (err) {
        setError((err as Error).message || '读取智能模板库失败');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [api],
  );

  useEffect(() => {
    void loadTemplates();
  }, [loadTemplates]);

  useEffect(() => {
    if (!extractOpen || extractSourceMode !== 'history') return;
    reportRequest<{ items: Period[] }>(api + '/report-runs/editor/periods')
      .then((data) => {
        setRuns(data.items || []);
        if (!selectedWorkflow && availableProjects.length) {
          setSelectedWorkflow(availableProjects[0].id);
        }
      })
      .catch(() => undefined);
  }, [extractOpen, extractSourceMode, api, selectedWorkflow, availableProjects]);

  const projectRuns = useMemo(
    () =>
      runs.filter(
        (r) =>
          (!selectedWorkflow || r.workflow === selectedWorkflow) &&
          r.final !== 'invalidated' &&
          r.artifacts.some((a) => /\.(docx|pptx)$/i.test(a)),
      ),
    [runs, selectedWorkflow],
  );

  const visibleItems = useMemo(() => {
    const q = query.trim().toLowerCase();
    return items.filter((item) => {
      if (scopeFilter !== 'all' && item.scope !== scopeFilter) return false;
      if (dimensionFilter !== 'all' && !item.dimensions.includes(dimensionFilter as TemplateDimension)) {
        return false;
      }
      if (!q) return true;
      return `${item.name} ${item.summary} ${item.sections.map((s) => s.title).join(' ')}`
        .toLowerCase()
        .includes(q);
    });
  }, [items, scopeFilter, dimensionFilter, query]);

  function openExtract() {
    setExtractError('');
    setExtracted(null);
    setUploadDocs([]);
    setUploadBooks([]);
    setSelectedRunIds([]);
    setDraftName('');
    setDraftScope('full');
    setDraftDims(DIMENSION_META.map((d) => d.id));
    setKeptSectionIds([]);
    setExtractSourceMode(availableProjects.length ? 'history' : 'upload');
    setExtractOpen(true);
  }

  async function runExtract() {
    setExtracting(true);
    setExtractError('');
    try {
      const form = new FormData();
      if (extractSourceMode === 'history') {
        if (!selectedWorkflow || !selectedRunIds.length) {
          throw new Error('请选择报告项目并至少勾选 1 期历史报告');
        }
        form.set('workflow_id', selectedWorkflow);
        form.set('run_ids', selectedRunIds.join(','));
      } else {
        if (!uploadDocs.length) {
          throw new Error('请至少上传 1 份 Word (.docx) 或 PowerPoint (.pptx) 成稿');
        }
        uploadDocs.forEach((file) => form.append('files', file));
        uploadBooks.forEach((book) => form.append('workbooks', book));
      }
      const result = await reportRequest<SmartTemplateExtractResponse>(api + '/report-templates/extract', {
        method: 'POST',
        body: form,
      });
      setExtracted(result);
      setKeptSectionIds(result.sections.map((s) => s.id));
      const baseName =
        extractSourceMode === 'history'
          ? (availableProjects.find((p) => p.id === selectedWorkflow)?.name || '历史报告') + '智能模板'
          : (uploadDocs[0]?.name.replace(/\.(docx|pptx)$/i, '') || '报告') + '智能模板';
      setDraftName(baseName);
    } catch (err) {
      setExtractError((err as Error).message || '模板提取失败');
    } finally {
      setExtracting(false);
    }
  }

  function updateExtractedSlotRole(secId: string, slotId: string, role: TemplateSlotRole) {
    setExtracted((prev) => {
      if (!prev) return prev;
      return {
        ...prev,
        sections: prev.sections.map((sec) =>
          sec.id !== secId
            ? sec
            : {
                ...sec,
                items: sec.items.map((slot) => (slot.id === slotId ? { ...slot, role } : slot)),
              },
        ),
      };
    });
  }

  async function saveExtractedTemplate() {
    if (!extracted || !draftName.trim()) return;
    setSaving(true);
    setExtractError('');
    try {
      const kept = extracted.sections.filter((s) => keptSectionIds.includes(s.id));
      const saved = await reportRequest<SmartTemplateItem>(api + '/report-templates', {
        method: 'POST',
        body: JSON.stringify({
          name: draftName.trim(),
          scope: draftScope,
          source_workflow: extractSourceMode === 'history' ? selectedWorkflow : null,
          source_files: extracted.source_files,
          dimensions: draftDims,
          sections: kept,
          rules: extracted.rules,
        }),
      });
      setExtractOpen(false);
      notifyToast(`已保存智能模板「${saved.name}」`, { tone: 'success' });
      await loadTemplates({ silent: true });
    } catch (err) {
      setExtractError((err as Error).message || '保存智能模板失败');
    } finally {
      setSaving(false);
    }
  }

  async function saveInspectedEdits() {
    if (!inspectItem) return;
    setEditSaving(true);
    try {
      const updated = await reportRequest<SmartTemplateItem>(
        api + '/report-templates/' + encodeURIComponent(inspectItem.id),
        {
          method: 'PATCH',
          body: JSON.stringify({ sections: editSections }),
        },
      );
      setInspectItem(updated);
      notifyToast('已保存模板分类修正', { tone: 'success' });
      await loadTemplates({ silent: true });
    } catch (err) {
      notifyToast((err as Error).message || '保存修正失败', { tone: 'error' });
    } finally {
      setEditSaving(false);
    }
  }

  async function removeTemplate(item: SmartTemplateItem) {
    try {
      await reportRequest(api + '/report-templates/' + encodeURIComponent(item.id), { method: 'DELETE' });
      if (inspectItem?.id === item.id) setInspectItem(null);
      notifyToast(`已删除「${item.name}」`, { tone: 'info' });
      await loadTemplates({ silent: true });
    } catch (err) {
      notifyToast((err as Error).message || '删除模板失败', { tone: 'error' });
    }
  }

  function openApplyModal(item: SmartTemplateItem) {
    setApplyTarget(item);
    setApplyTitle(item.name.replace(/智能模板$/, ''));
    setApplyPeriod(todayPeriod());
    setApplyPrompt('');
    setApplySectionIds(item.sections.map((s) => s.id));
    setExtraIds([]);
    setInheritDims(item.dimensions.length ? item.dimensions : DIMENSION_META.map((d) => d.id));
    setApplyError('');
  }

  async function confirmApply() {
    if (!applyTarget || !applyPeriod.trim()) return;
    setApplying(true);
    setApplyError('');
    try {
      const created = await reportRequest<Period>(
        api + '/report-templates/' + encodeURIComponent(applyTarget.id) + '/apply',
        {
          method: 'POST',
          body: JSON.stringify({
            period: applyPeriod.trim(),
            title: applyTitle.trim() || applyTarget.name,
            prompt: applyPrompt.trim(),
            selected_section_ids: applySectionIds,
            extra_template_ids: extraIds,
            inherit_dimensions: inheritDims,
          }),
        },
      );
      setApplyTarget(null);
      notifyToast(`已按模板生成草稿「${applyTitle.trim() || applyTarget.name}」`, { tone: 'success' });
      onCreatedDraft(created);
    } catch (err) {
      setApplyError((err as Error).message || '应用模板失败');
    } finally {
      setApplying(false);
    }
  }

  return (
    <div className="rwb-rd-shell rwb-stack-md" data-smart-template-library="">
      {!hideViewSwitch ? (
        <header className="rwb-rd-page-head">
          <div className="rwb-rd-page-title">
            <h1>{activeView === 'packages' ? 'AI 版本化模板包' : '智能模板库'}</h1>
            {activeView === 'smart' && <span className="rwb-rd-page-count">{visibleItems.length}</span>}
          </div>
          <div className="rwb-rd-bar-right">
            <SegmentedControl
              label="模板管理视图"
              hideLegend
              size="sm"
              value={activeView}
              options={[
                { value: 'packages', label: '版本化模板包 (Word/PPT/Excel)' },
                { value: 'smart', label: '智能提取模板' },
              ]}
              onChange={(val) => setLibraryView(val as 'packages' | 'smart')}
            />
            {activeView === 'smart' && (
              <>
                <TightSelect
                  name="template_scope"
                  label="模板粒度"
                  value={scopeFilter}
                  options={SCOPE_OPTIONS.map((opt): [string, string] => [opt.value, opt.label])}
                  onChange={setScopeFilter}
                />
                <TightSelect
                  name="template_dimension"
                  label="按复用维度筛选"
                  value={dimensionFilter}
                  options={[
                    ['all', '全部维度'] as [string, string],
                    ...DIMENSION_META.map((dim): [string, string] => [dim.id, `含${dim.label}规则`]),
                  ]}
                  onChange={setDimensionFilter}
                />
                <input
                  type="search"
                  className="rwb-rd-search-input"
                  aria-label="搜索智能模板"
                  placeholder="搜索模板或章节…"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
                <RefreshButton
                  size="sm"
                  iconOnly
                  label="刷新模板库"
                  loading={refreshing}
                  onClick={() => void loadTemplates({ silent: true })}
                />
                <Button size="sm" variant="primary" data-extract-smart-template="" onClick={openExtract}>
                  <ShellIcon name="spark" />
                  <span>提取</span>
                </Button>
              </>
            )}
          </div>
        </header>
      ) : activeView === 'smart' ? (
        <div className="rwb-rd-subbar">
          <div className="rwb-action-row">
            <TightSelect
              name="template_scope"
              label="模板粒度"
              value={scopeFilter}
              options={SCOPE_OPTIONS.map((opt): [string, string] => [opt.value, opt.label])}
              onChange={setScopeFilter}
            />
            <TightSelect
              name="template_dimension"
              label="按复用维度筛选"
              value={dimensionFilter}
              options={[
                ['all', '全部维度'] as [string, string],
                ...DIMENSION_META.map((dim): [string, string] => [dim.id, `含${dim.label}规则`]),
              ]}
              onChange={setDimensionFilter}
            />
            <input
              type="search"
              className="rwb-rd-search-input"
              aria-label="搜索智能模板"
              placeholder="搜索模板或章节…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <div className="rwb-action-row">
            <RefreshButton
              size="sm"
              iconOnly
              label="刷新模板库"
              loading={refreshing}
              onClick={() => void loadTemplates({ silent: true })}
            />
            <Button size="sm" variant="primary" data-extract-smart-template="" onClick={openExtract}>
              <ShellIcon name="spark" />
              <span>提取</span>
            </Button>
          </div>
        </div>
      ) : null}

      {activeView === 'packages' ? (
        <TemplatePackageStudio api={api} projects={projects} />
      ) : (
        <>
          {error && <StatusBanner tone="danger">{error}</StatusBanner>}

          {loading && !items.length ? (
            <StateView variant="loading" layout="feed" title="正在读取智能模板库" />
          ) : !visibleItems.length ? (
            <StateView
              variant="empty"
              title={query || scopeFilter !== 'all' || dimensionFilter !== 'all' ? '没有匹配的智能模板' : '暂无智能模板'}
              action={
                <Button size="sm" variant="primary" onClick={openExtract}>
                  从历史报告提取
                </Button>
              }
            >
              <p className="rwb-muted-sm">
                上传或勾选多期历史周报与配套底稿，系统会自动识别固定段落、动态数字和图表来源，确认后即可反复复用。
              </p>
            </StateView>
          ) : (
            <div className="rwb-stack-xs">
              {visibleItems.map((tpl) => (
                <div key={tpl.id} className="rwb-report-period" data-smart-template-id={tpl.id}>
                  <div className="rwb-report-tpl-info">
                    <div className="rwb-action-row">
                      <strong>{tpl.name}</strong>
                      <Badge size="sm" tone="neutral">
                        {tpl.scope_label}
                      </Badge>
                      <Badge size="sm" tone="info">
                        {tpl.sections.length} 节
                      </Badge>
                      {tpl.dimensions.map((dim) => (
                        <Badge key={dim} size="sm" tone="neutral">
                          {DIMENSION_META.find((d) => d.id === dim)?.label || dim}
                        </Badge>
                      ))}
                    </div>
                    <small data-tooltip={tpl.summary}>{tpl.summary}</small>
                  </div>
                  <div className="rwb-action-row">
                    <Button size="sm" variant="primary" onClick={() => openApplyModal(tpl)}>
                      组合创建
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setInspectItem(tpl);
                        setEditSections(tpl.sections.map((s) => ({ ...s, items: [...s.items] })));
                      }}
                    >
                      查看与纠正
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setBindingTarget(tpl)}>
                      绑定确认
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setUpdateTarget(tpl)}>
                      智能更新
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => void removeTemplate(tpl)}>
                      删除
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      {/* Extract Modal */}
      <GlassModal
        title="从报告提取智能模板"
        size="lg"
        open={extractOpen}
        onClose={() => {
          if (!extracting && !saving) setExtractOpen(false);
        }}
        footer={
          extracted ? (
            <>
              <Button disabled={saving} onClick={() => setExtracted(null)}>
                重新选材
              </Button>
              <Button
                variant="primary"
                pending={saving}
                disabled={!draftName.trim() || !keptSectionIds.length}
                onClick={saveExtractedTemplate}
              >
                保存模板
              </Button>
            </>
          ) : (
            <>
              <Button disabled={extracting} onClick={() => setExtractOpen(false)}>
                取消
              </Button>
              <Button variant="primary" pending={extracting} onClick={runExtract}>
                开始识别
              </Button>
            </>
          )
        }
      >
        <div className="rwb-stack-md rwb-report-form">
          {extractError && <StatusBanner tone="danger">{extractError}</StatusBanner>}

          {!extracted ? (
            <>
              <SegmentedControl
                label="提取材料来源"
                hideLegend
                size="sm"
                value={extractSourceMode}
                options={[
                  { value: 'history', label: '从历史期次提取' },
                  { value: 'upload', label: '上传文件提取' },
                ]}
                onChange={(next) => {
                  setExtractSourceMode(next as 'history' | 'upload');
                  setExtractError('');
                }}
              />

              {extractSourceMode === 'history' ? (
                <div className="rwb-stack-sm">
                  <label>
                    选择报告项目
                    <Select
                      value={selectedWorkflow}
                      onChange={(e) => {
                        setSelectedWorkflow(e.target.value);
                        setSelectedRunIds([]);
                      }}
                    >
                      <option value="">请选择项目</option>
                      {availableProjects.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </Select>
                  </label>
                  {!projectRuns.length ? (
                    <StateView
                      variant="empty"
                      title="该项目暂无可提取的 Word / PPT 期次"
                    >
                      <p className="rwb-muted-sm">可切换至「上传文件提取」直接导入多期历史成稿和 Excel 底稿。</p>
                    </StateView>
                  ) : (
                    <div className="rwb-report-source-list">
                      {projectRuns.map((run) => {
                        const checked = selectedRunIds.includes(run.id);
                        return (
                          <label
                            key={run.id}
                            className={`rwb-report-source-item${checked ? ' is-selected' : ''}`}
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() =>
                                setSelectedRunIds((prev) =>
                                  prev.includes(run.id)
                                    ? prev.filter((id) => id !== run.id)
                                    : prev.length >= 6
                                      ? prev
                                      : [...prev, run.id],
                                )
                              }
                            />
                            <span className="rwb-report-source-copy">
                              <strong>
                                {run.period || new Date(run.updated * 1000).toLocaleDateString('sv-SE')}
                                <Badge size="sm" tone={run.final === 'finalized' ? 'success' : 'neutral'}>
                                  {run.final === 'finalized' ? '已定稿' : run.status}
                                </Badge>
                              </strong>
                              <small>{run.artifacts.join(' · ')}</small>
                            </span>
                          </label>
                        );
                      })}
                    </div>
                  )}
                  <small className="rwb-muted-sm">
                    选择 2 期及以上同系列报告时，系统自动对比识别固定文字、动态数字槽位和需重写的分析段落。
                  </small>
                </div>
              ) : (
                <div className="rwb-stack-sm">
                  <div className="rwb-report-upload-row">
                    <input
                      ref={docsInputRef}
                      type="file"
                      hidden
                      multiple
                      accept=".docx,.pptx"
                      onChange={(e) => setUploadDocs(Array.from(e.target.files || []).slice(0, 6))}
                    />
                    <Button size="sm" variant="secondary" onClick={() => docsInputRef.current?.click()}>
                      <ShellIcon name="upload" />
                      <span>选择 1–6 份 Word / PPT 成稿</span>
                    </Button>
                    <span className="rwb-muted-sm">
                      {uploadDocs.length
                        ? uploadDocs.map((f) => f.name).join('、')
                        : '支持同时选多期成稿对比提取'}
                    </span>
                  </div>
                  <div className="rwb-report-upload-row">
                    <input
                      ref={booksInputRef}
                      type="file"
                      hidden
                      multiple
                      accept=".xlsx"
                      onChange={(e) => setUploadBooks(Array.from(e.target.files || []).slice(0, 3))}
                    />
                    <Button size="sm" variant="ghost" onClick={() => booksInputRef.current?.click()}>
                      <ShellIcon name="table" />
                      <span>附加配套 Excel 底稿（可选）</span>
                    </Button>
                    <span className="rwb-muted-sm">
                      {uploadBooks.length
                        ? uploadBooks.map((f) => f.name).join('、')
                        : '用于联合识别正文数字与图表底稿映射'}
                    </span>
                  </div>
                </div>
              )}
            </>
          ) : (
            <div className="rwb-stack-sm">
              <StatusBanner tone="info">
                识别完成：{extracted.summary.sections} 节 · 固定原文 {extracted.summary.fixed} · 动态数字{' '}
                {extracted.summary.dynamic_numeric} · 重新分析 {extracted.summary.dynamic_narrative} · 图表{' '}
                {extracted.summary.charts}（自动关联 {extracted.summary.auto_bound}，待确认{' '}
                {extracted.summary.suggested + extracted.summary.ambiguous}）
              </StatusBanner>

              <div className="rwb-report-form-grid">
                <label>
                  模板名称
                  <input
                    className="rwb-input"
                    value={draftName}
                    maxLength={160}
                    onChange={(e) => setDraftName(e.target.value)}
                  />
                </label>
                <label>
                  保存粒度
                  <Select
                    value={draftScope}
                    onChange={(e) => setDraftScope(e.target.value as TemplateScope)}
                  >
                    <option value="full">整份报告</option>
                    <option value="section">章节 / 单页</option>
                    <option value="block">图表 / 规则块</option>
                  </Select>
                </label>
              </div>

              <div className="rwb-action-row">
                <small className="rwb-muted-sm">保留维度：</small>
                {DIMENSION_META.map((dim) => {
                  const active = draftDims.includes(dim.id);
                  return (
                    <Button
                      key={dim.id}
                      size="sm"
                      variant="ghost"
                      aria-pressed={active}
                      onClick={() =>
                        setDraftDims((prev) =>
                          prev.includes(dim.id)
                            ? prev.length > 1
                              ? prev.filter((d) => d !== dim.id)
                              : prev
                            : [...prev, dim.id],
                        )
                      }
                    >
                      {dim.label}
                    </Button>
                  );
                })}
              </div>

              <div className="rwb-report-source-list">
                {extracted.sections.map((sec) => {
                  const kept = keptSectionIds.includes(sec.id);
                  return (
                    <div key={sec.id} className="rwb-report-tpl-section">
                      <label className="rwb-report-source-item">
                        <input
                          type="checkbox"
                          checked={kept}
                          onChange={() =>
                            setKeptSectionIds((prev) =>
                              prev.includes(sec.id) ? prev.filter((id) => id !== sec.id) : [...prev, sec.id],
                            )
                          }
                        />
                        <span className="rwb-report-source-copy">
                          <strong>
                            {sec.title}
                            <Badge size="sm" tone={roleTone(sec.role)}>
                              {ROLE_LABELS[sec.role]}
                            </Badge>
                            <Badge size="sm" tone="neutral">
                              {sec.depth} · {sec.items.length} 段
                            </Badge>
                          </strong>
                        </span>
                      </label>
                      {kept && sec.items.slice(0, 4).map((slot: SmartTemplateSlot) => (
                        <div key={slot.id} className="rwb-report-tpl-slot">
                          <small data-tooltip={slot.pattern}>{slot.pattern}</small>
                          <Select
                            aria-label={`修正 ${slot.label} 分类`}
                            value={slot.role}
                            onChange={(e) =>
                              updateExtractedSlotRole(sec.id, slot.id, e.target.value as TemplateSlotRole)
                            }
                          >
                            <option value="fixed">固定原文</option>
                            <option value="dynamic_numeric">动态数字</option>
                            <option value="dynamic_narrative">重新分析</option>
                          </Select>
                        </div>
                      ))}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </GlassModal>

      {/* Inspect / Correct Drawer */}
      <GlassModal
        title={inspectItem ? `${inspectItem.name} · 规则与分类` : '模板详情'}
        drawer
        size="lg"
        open={Boolean(inspectItem)}
        onClose={() => {
          if (!editSaving) setInspectItem(null);
        }}
        footer={
          inspectItem ? (
            <div className="rwb-action-row">
              <Button size="sm" variant="primary" pending={editSaving} onClick={saveInspectedEdits}>
                保存修正
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setInspectItem(null)}>
                关闭
              </Button>
            </div>
          ) : null
        }
      >
        {inspectItem ? (
          <div className="rwb-stack-md">
            <p className="rwb-muted-sm">{inspectItem.summary}</p>
            {editSections.map((sec, secIdx) => (
              <section key={sec.id} className="rwb-stack-xs rwb-report-tpl-section">
                <div className="rwb-action-row">
                  <strong>{sec.title}</strong>
                  <Badge size="sm" tone="neutral">
                    {sec.depth}
                  </Badge>
                </div>
                {sec.items.slice(0, 12).map((slot, slotIdx) => (
                  <div key={slot.id} className="rwb-report-tpl-slot">
                    <small data-tooltip={slot.sample}>{slot.pattern || slot.sample}</small>
                    <Select
                      aria-label={`编辑 ${slot.label} 分类`}
                      value={slot.role}
                      onChange={(e) => {
                        const nextRole = e.target.value as TemplateSlotRole;
                        setEditSections((prev) =>
                          prev.map((s, si) =>
                            si !== secIdx
                              ? s
                              : {
                                  ...s,
                                  items: s.items.map((it, ii) =>
                                    ii === slotIdx ? { ...it, role: nextRole } : it,
                                  ),
                                },
                          ),
                        );
                      }}
                    >
                      <option value="fixed">固定原文</option>
                      <option value="dynamic_numeric">动态数字</option>
                      <option value="dynamic_narrative">重新分析</option>
                    </Select>
                  </div>
                ))}
              </section>
            ))}
          </div>
        ) : null}
      </GlassModal>

      {/* Cross-Project Compose & Apply Modal */}
      <GlassModal
        title={applyTarget ? `组合创建 · ${applyTarget.name}` : '组合创建报告'}
        size="lg"
        open={Boolean(applyTarget)}
        onClose={() => {
          if (!applying) setApplyTarget(null);
        }}
        footer={
          <>
            <Button disabled={applying} onClick={() => setApplyTarget(null)}>
              取消
            </Button>
            <Button
              variant="primary"
              pending={applying}
              disabled={!applyPeriod.trim() || !applySectionIds.length}
              onClick={confirmApply}
            >
              创建
            </Button>
          </>
        }
      >
        {applyTarget ? (
          <div className="rwb-stack-md rwb-report-form">
            {applyError && <StatusBanner tone="danger">{applyError}</StatusBanner>}
            <div className="rwb-report-form-grid">
              <label>
                新报告标题
                <input
                  className="rwb-input"
                  value={applyTitle}
                  maxLength={160}
                  onChange={(e) => setApplyTitle(e.target.value)}
                />
              </label>
              <label>
                报告期
                <input
                  className="rwb-input"
                  value={applyPeriod}
                  maxLength={80}
                  onChange={(e) => setApplyPeriod(e.target.value)}
                />
              </label>
            </div>

            <div className="rwb-stack-xs">
              <small className="rwb-muted-sm">勾选要沿用的章节（{applySectionIds.length}/{applyTarget.sections.length}）</small>
              <div className="rwb-report-source-list">
                {applyTarget.sections.map((sec) => {
                  const checked = applySectionIds.includes(sec.id);
                  return (
                    <label
                      key={sec.id}
                      className={`rwb-report-source-item${checked ? ' is-selected' : ''}`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setApplySectionIds((prev) =>
                            prev.includes(sec.id) ? prev.filter((id) => id !== sec.id) : [...prev, sec.id],
                          )
                        }
                      />
                      <span className="rwb-report-source-copy">
                        <strong>
                          {sec.title}
                          <Badge size="sm" tone={roleTone(sec.role)}>
                            {ROLE_LABELS[sec.role]}
                          </Badge>
                        </strong>
                      </span>
                    </label>
                  );
                })}
              </div>
            </div>

            {items.filter((t) => t.id !== applyTarget.id).length > 0 && (
              <div className="rwb-stack-xs">
                <small className="rwb-muted-sm">跨项目叠加其他模板章节 / 规则（可选）</small>
                <div className="rwb-report-source-list">
                  {items
                    .filter((t) => t.id !== applyTarget.id)
                    .map((other) => {
                      const checked = extraIds.includes(other.id);
                      return (
                        <label
                          key={other.id}
                          className={`rwb-report-source-item${checked ? ' is-selected' : ''}`}
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() =>
                              setExtraIds((prev) =>
                                prev.includes(other.id) ? prev.filter((id) => id !== other.id) : [...prev, other.id],
                              )
                            }
                          />
                          <span className="rwb-report-source-copy">
                            <strong>
                              {other.name}
                              <Badge size="sm" tone="neutral">
                                {other.scope_label} · {other.sections.length} 节
                              </Badge>
                            </strong>
                            <small>{other.summary}</small>
                          </span>
                        </label>
                      );
                    })}
                </div>
              </div>
            )}

            <label>
              本期写作要求（可选）
              <textarea
                rows={2}
                maxLength={4000}
                placeholder="例如：沿用上期框架，重点更新本周数据与核心结论"
                value={applyPrompt}
                onChange={(e) => setApplyPrompt(e.target.value)}
              />
            </label>
          </div>
        ) : null}
      </GlassModal>

      <TemplateBindingsModal
        base={base}
        template={bindingTarget}
        onClose={() => setBindingTarget(null)}
        onSaved={() => void loadTemplates({ silent: true })}
      />

      <SmartUpdateModal
        base={base}
        template={updateTarget}
        projects={availableProjects}
        runs={runs}
        onClose={() => setUpdateTarget(null)}
        onCreated={onCreatedDraft}
      />
    </div>
  );
}
