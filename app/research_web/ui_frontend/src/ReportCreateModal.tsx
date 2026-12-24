import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  Field,
  GlassModal,
  SegmentedControl,
  StatusBanner,
  Tabs,
  TightSelect,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import type { ReportProjectSummary, SharedTemplateItem } from './workspace-types';
import {
  reportRequest,
  type Period,
  type ReportCreateMode,
  type ResearchSourceItem,
  type ResearchSourcesResponse,
  type SmartTemplateItem,
} from './report-editor-api';
import { slugifyId } from './reports/report-workspace-helpers';
import { ResearchSourcePicker } from './reports/create/ResearchSourcePicker';
import {
  HistoryPeriodPicker,
  TemplateSourcePicker,
  type PresetTemplateData,
  type TemplateSourceKind,
} from './reports/create/TemplateHistoryPicker';

export type ReportCreateEntryTab = 'draft' | 'upload' | 'series';
export type SeriesCadence = 'weekly' | 'biweekly' | 'monthly' | 'quarterly' | 'ad_hoc';

export interface ReportCreatePreset {
  mode?: ReportCreateMode | 'series';
  workflowId?: string;
  sourceRunId?: string;
  templateId?: string;
  smartTemplateId?: string;
  templateTitle?: string;
  templateContent?: string;
}

export interface ReportCreateModalProps {
  open: boolean;
  base: string;
  projects: ReportProjectSummary[];
  runs: Period[];
  preset?: ReportCreatePreset;
  onClose: () => void;
  onCreated: (created: Period) => void;
  onQuickCreateSeries?: (name: string, cadence?: string) => Promise<void> | void;
}

const ENTRY_TAB_OPTIONS: Array<{ value: ReportCreateEntryTab; label: string }> = [
  { value: 'draft', label: '起草与汇稿' },
  { value: 'upload', label: '上传原稿' },
  { value: 'series', label: '新建定期' },
];

type DraftOriginMode = 'scratch' | 'research' | 'template' | 'history';

const DRAFT_ORIGIN_OPTIONS: Array<{ value: DraftOriginMode; label: string }> = [
  { value: 'scratch', label: '空白起草' },
  { value: 'research', label: '全站研究成果' },
  { value: 'template', label: '套用模板' },
  { value: 'history', label: '历史续写' },
];

const SERIES_CADENCE_OPTIONS: Array<[SeriesCadence, string]> = [
  ['weekly', '每周（周一例行）'],
  ['biweekly', '双周例行'],
  ['monthly', '每月例行'],
  ['quarterly', '每季例行'],
  ['ad_hoc', '按需手动派发'],
];

function todayPeriod(): string {
  return new Date().toLocaleDateString('sv-SE');
}

function canReuseRun(run: Period): boolean {
  return (
    run.final !== 'invalidated' &&
    run.artifacts.some((name) => /\.(docx|pptx|xlsx)$/i.test(name))
  );
}

function buildScheduleForCadence(cadence: SeriesCadence): Record<string, unknown> | null {
  if (cadence === 'ad_hoc') return null;
  if (cadence === 'monthly') {
    return { enabled: true, frequency: 'monthly', day_of_month: 1, time: '09:00' };
  }
  if (cadence === 'quarterly') {
    return { enabled: true, frequency: 'monthly', day_of_month: 1, time: '09:00' };
  }
  return { enabled: true, frequency: 'weekly', weekday: 0, time: '09:00' };
}

export function ReportCreateModal({
  open,
  base,
  projects,
  runs,
  preset,
  onClose,
  onCreated,
  onQuickCreateSeries,
}: ReportCreateModalProps) {
  const api = base + '/api/research';
  const available = useMemo(
    () => projects.filter((p) => p.currentVersion && p.status !== 'disabled'),
    [projects],
  );

  const [entryTab, setEntryTab] = useState<ReportCreateEntryTab>('draft');
  const [draftOrigin, setDraftOrigin] = useState<DraftOriginMode>('scratch');
  const [workflowId, setWorkflowId] = useState('');
  const [title, setTitle] = useState('');
  const [period, setPeriod] = useState(todayPeriod);
  const [prompt, setPrompt] = useState('');
  const [audience, setAudience] = useState('');
  const [deliveryNote, setDeliveryNote] = useState('');
  const [sectionsText, setSectionsText] = useState('');
  const [sourceRunId, setSourceRunId] = useState('');
  const [showAdvanced, setShowAdvanced] = useState(false);

  // Series creation state
  const [seriesName, setSeriesName] = useState('');
  const [seriesCadence, setSeriesCadence] = useState<SeriesCadence>('weekly');

  // Upload state
  const [mainFile, setMainFile] = useState<File | null>(null);
  const [workbookFile, setWorkbookFile] = useState<File | null>(null);
  const mainFileRef = useRef<HTMLInputElement>(null);
  const workbookFileRef = useRef<HTMLInputElement>(null);

  // Template state
  const [templateKind, setTemplateKind] = useState<TemplateSourceKind>('project');
  const [sharedTemplates, setSharedTemplates] = useState<SharedTemplateItem[]>([]);
  const [smartTemplates, setSmartTemplates] = useState<SmartTemplateItem[]>([]);
  const [templatesLoading, setTemplatesLoading] = useState(false);
  const [templatesError, setTemplatesError] = useState('');
  const [selectedTemplateId, setSelectedTemplateId] = useState('');
  const [selectedSmartTemplateId, setSelectedSmartTemplateId] = useState('');
  const [presetTemplate, setPresetTemplate] = useState<PresetTemplateData | null>(null);

  // Research sources state
  const [researchItems, setResearchItems] = useState<ResearchSourceItem[]>([]);
  const [researchCounts, setResearchCounts] = useState<Record<string, number>>({});
  const [researchLoading, setResearchLoading] = useState(false);
  const [researchError, setResearchError] = useState('');
  const [sourceKindFilter, setSourceKindFilter] = useState('all');
  const [sourceQuery, setSourceQuery] = useState('');
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);

  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  // Effective legacy mode for create payload / effects
  const effectiveMode: ReportCreateMode | 'series' =
    entryTab === 'upload' ? 'upload' : entryTab === 'series' ? 'series' : draftOrigin;

  useEffect(() => {
    if (!open) return;
    const presetMode = preset?.mode;
    if (presetMode === 'upload') {
      setEntryTab('upload');
      setDraftOrigin('scratch');
    } else if (presetMode === 'series') {
      setEntryTab('series');
      setDraftOrigin('scratch');
    } else {
      setEntryTab('draft');
      const nextOrigin: DraftOriginMode =
        presetMode === 'research' || presetMode === 'template' || presetMode === 'history'
          ? presetMode
          : preset?.sourceRunId
            ? 'history'
            : preset?.smartTemplateId || preset?.templateContent
              ? 'template'
              : 'scratch';
      setDraftOrigin(nextOrigin);
    }

    setError('');
    setPeriod(todayPeriod());
    setPrompt('');
    setAudience('');
    setDeliveryNote('');
    setSectionsText('');
    setSeriesName('');
    setSeriesCadence('weekly');
    setMainFile(null);
    setWorkbookFile(null);
    setSelectedKeys([]);
    setSourceKindFilter('all');
    setSourceQuery('');
    setShowAdvanced(false);

    if (preset?.smartTemplateId) {
      setPresetTemplate(null);
      setTemplateKind('smart');
      setSelectedSmartTemplateId(preset.smartTemplateId);
      setSelectedTemplateId('');
      setTitle(preset.templateTitle || '');
      setWorkflowId(preset.workflowId || '');
      setSourceRunId('');
    } else if (preset?.templateContent) {
      setTemplateKind('shared');
      setSelectedTemplateId(preset.templateId || '__preset__');
      setSelectedSmartTemplateId('');
      setPresetTemplate({
        id: preset.templateId || '__preset__',
        title: preset.templateTitle || '团队模板',
        content: preset.templateContent,
      });
      setTitle(preset.templateTitle ? `${preset.templateTitle}` : '');
      setWorkflowId('');
      setSourceRunId('');
    } else {
      setPresetTemplate(null);
      setTemplateKind(available.length ? 'project' : 'smart');
      setSelectedTemplateId('');
      setSelectedSmartTemplateId('');
      const wantsWorkflow =
        presetMode === 'history' || presetMode === 'template' || Boolean(preset?.sourceRunId);
      const initialWorkflow = preset?.workflowId || (wantsWorkflow ? available[0]?.id || '' : '');
      setWorkflowId(initialWorkflow);
      setSourceRunId(preset?.sourceRunId || '');
      setTitle('');
    }
  }, [open, preset, available]);

  // Load smart & shared templates when entering template origin
  useEffect(() => {
    if (!open || effectiveMode !== 'template') return;
    const controller = new AbortController();
    setTemplatesLoading(true);
    setTemplatesError('');
    const sharedReq = fetch(base + '/api/server/shared-templates?kind=report_template', {
      credentials: 'same-origin',
      cache: 'no-store',
      signal: controller.signal,
    }).then(async (res) => {
      const data = (await res.json().catch(() => null)) as {
        items?: SharedTemplateItem[];
        error?: { message?: string };
      } | null;
      if (!res.ok || !Array.isArray(data?.items)) {
        throw new Error(data?.error?.message || '无法读取团队模板');
      }
      return data.items;
    });
    const smartReq = reportRequest<{ items: SmartTemplateItem[] }>(api + '/report-templates', {
      signal: controller.signal,
    }).then((data) => data.items || []);

    Promise.allSettled([sharedReq, smartReq])
      .then(([sharedRes, smartRes]) => {
        if (controller.signal.aborted) return;
        const errors: string[] = [];
        if (sharedRes.status === 'fulfilled') {
          setSharedTemplates(sharedRes.value);
          setSelectedTemplateId((prev) => prev || sharedRes.value[0]?.id || '');
        } else if ((sharedRes.reason as Error)?.name !== 'AbortError') {
          errors.push((sharedRes.reason as Error)?.message || '无法读取团队模板');
        }
        if (smartRes.status === 'fulfilled') {
          setSmartTemplates(smartRes.value);
          setSelectedSmartTemplateId((prev) => prev || smartRes.value[0]?.id || '');
        } else if ((smartRes.reason as Error)?.name !== 'AbortError') {
          errors.push((smartRes.reason as Error)?.message || '无法读取智能模板');
        }
        if (errors.length) setTemplatesError(errors.join('；'));
      })
      .finally(() => {
        if (!controller.signal.aborted) setTemplatesLoading(false);
      });
    return () => controller.abort();
  }, [open, effectiveMode, base, api]);

  // Load cross-module research materials when entering research origin
  useEffect(() => {
    if (!open || effectiveMode !== 'research') return;
    const controller = new AbortController();
    setResearchLoading(true);
    setResearchError('');
    reportRequest<ResearchSourcesResponse>(api + '/report-runs/editor/sources', {
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) {
          setResearchItems(data.items || []);
          setResearchCounts(data.counts || {});
        }
      })
      .catch((err) => {
        if (!controller.signal.aborted && (err as Error).name !== 'AbortError') {
          setResearchError((err as Error).message || '无法读取研究成果列表');
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setResearchLoading(false);
      });
    return () => controller.abort();
  }, [open, effectiveMode, api]);

  const reusableRuns = useMemo(
    () => runs.filter((r) => (!workflowId || r.workflow === workflowId) && canReuseRun(r)),
    [runs, workflowId],
  );

  useEffect(() => {
    if (effectiveMode !== 'history') return;
    if (!workflowId && available.length) {
      setWorkflowId(available[0].id);
    }
  }, [effectiveMode, workflowId, available]);

  useEffect(() => {
    if (effectiveMode !== 'history') return;
    if (sourceRunId && reusableRuns.some((r) => r.id === sourceRunId)) return;
    if (reusableRuns.length) setSourceRunId(reusableRuns[0].id);
    else setSourceRunId('');
  }, [effectiveMode, reusableRuns, sourceRunId]);

  const activeSharedTemplate = useMemo(() => {
    if (presetTemplate && selectedTemplateId === presetTemplate.id) {
      return presetTemplate;
    }
    const found = sharedTemplates.find((t) => t.id === selectedTemplateId);
    return found ? { id: found.id, title: found.title, content: found.content } : null;
  }, [presetTemplate, sharedTemplates, selectedTemplateId]);

  const activeSmartTemplate = useMemo(
    () => smartTemplates.find((t) => t.id === selectedSmartTemplateId) || null,
    [smartTemplates, selectedSmartTemplateId],
  );

  const projectSelectOptions = useMemo<Array<[string, string]>>(
    () => [
      ['', '自动新建独立专题项目'],
      ...available.map((p): [string, string] => [p.id, p.name]),
    ],
    [available],
  );

  function toggleSource(item: ResearchSourceItem) {
    const key = `${item.kind}:${item.id}`;
    setSelectedKeys((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : prev.length >= 20 ? prev : [...prev, key],
    );
  }

  const canSubmit = useMemo(() => {
    if (pending) return false;
    if (effectiveMode === 'series') return Boolean(seriesName.trim());
    if (!period.trim()) return false;
    if (effectiveMode === 'scratch') return Boolean(title.trim() || workflowId);
    if (effectiveMode === 'upload') return Boolean(mainFile);
    if (effectiveMode === 'template') {
      if (templateKind === 'project') return Boolean(workflowId);
      if (templateKind === 'smart') return Boolean(activeSmartTemplate);
      return Boolean(activeSharedTemplate?.content);
    }
    if (effectiveMode === 'research') return selectedKeys.length > 0;
    if (effectiveMode === 'history') return Boolean(workflowId && sourceRunId);
    return false;
  }, [
    pending,
    effectiveMode,
    seriesName,
    period,
    title,
    workflowId,
    mainFile,
    templateKind,
    activeSmartTemplate,
    activeSharedTemplate,
    selectedKeys,
    sourceRunId,
  ]);

  async function handleSubmit() {
    if (!canSubmit) return;
    setPending(true);
    setError('');
    try {
      if (effectiveMode === 'series') {
        const cleanName = seriesName.trim();
        if (onQuickCreateSeries) {
          await onQuickCreateSeries(cleanName, seriesCadence);
        } else {
          const id = slugifyId(cleanName) || `report-${Date.now().toString(36)}`;
          await reportRequest(`${api}/report-workflows/quick-create`, {
            method: 'POST',
            body: JSON.stringify({
              workflow_id: id,
              name: cleanName,
              delivery_formats: ['docx', 'md'],
              schedule: buildScheduleForCadence(seriesCadence),
              publish: true,
            }),
          });
          notifyToast(`已创建定期系列「${cleanName}」`, { tone: 'success' });
        }
        onClose();
        return;
      }

      let created: Period;
      if (effectiveMode === 'upload') {
        const form = new FormData();
        form.set('file', mainFile!);
        form.set('period', period.trim());
        if (workflowId) form.set('workflow_id', workflowId);
        if (title.trim()) form.set('title', title.trim());
        if (prompt.trim()) form.set('prompt', prompt.trim());
        if (workbookFile) form.set('workbook', workbookFile);
        created = await reportRequest<Period>(api + '/report-runs/editor/upload', {
          method: 'POST',
          body: form,
        });
        const detected = created.editor?.creation?.detected;
        if (detected) {
          notifyToast(
            `已识别 ${detected.group_count} 节/页、${detected.text_count} 段正文、${detected.chart_count} 处图表对象`,
            { tone: 'success' },
          );
        }
      } else if (effectiveMode === 'template' && templateKind === 'smart' && activeSmartTemplate) {
        created = await reportRequest<Period>(
          `${api}/report-templates/${encodeURIComponent(activeSmartTemplate.id)}/apply`,
          {
            method: 'POST',
            body: JSON.stringify({
              workflow_id: workflowId || null,
              title: title.trim() || activeSmartTemplate.name,
              period: period.trim(),
              prompt: prompt.trim(),
              audience: audience.trim(),
              inherit_dimensions: activeSmartTemplate.dimensions,
            }),
          },
        );
      } else {
        const sections = sectionsText
          .split(/\n|；|;/)
          .map((line) => line.trim())
          .filter(Boolean)
          .slice(0, 32);
        const payload: Record<string, unknown> = {
          mode: effectiveMode,
          period: period.trim(),
          workflow_id: workflowId || null,
          title: title.trim(),
          prompt: prompt.trim(),
          audience: audience.trim(),
          delivery_note: deliveryNote.trim(),
          sections,
        };
        if (effectiveMode === 'history') {
          payload.source = sourceRunId;
        } else if (effectiveMode === 'template' && templateKind === 'shared' && activeSharedTemplate) {
          payload.template_id = activeSharedTemplate.id;
          payload.template_title = activeSharedTemplate.title;
          payload.template_content = activeSharedTemplate.content;
        } else if (effectiveMode === 'research') {
          payload.research_sources = selectedKeys.map((key) => {
            const idx = key.indexOf(':');
            return { kind: key.slice(0, idx), id: key.slice(idx + 1) };
          });
        }
        created = await reportRequest<Period>(api + '/report-runs/editor/create', {
          method: 'POST',
          body: JSON.stringify(payload),
        });
      }
      onCreated(created);
    } catch (err) {
      setError((err as Error).message || '创建报告失败，请重试');
    } finally {
      setPending(false);
    }
  }

  return (
    <GlassModal
      title="新建报告"
      size="lg"
      open={open}
      onClose={() => {
        if (!pending) onClose();
      }}
      footer={
        <>
          <Button variant="ghost" disabled={pending} onClick={onClose}>
            取消
          </Button>
          <Button variant="primary" disabled={!canSubmit} pending={pending} onClick={handleSubmit}>
            创建
          </Button>
        </>
      }
    >
      <div className="rwb-stack-md" data-report-create-modal="">
        <Tabs
          label="创建方式"
          gliding
          value={entryTab}
          onChange={(next) => {
            setEntryTab(next as ReportCreateEntryTab);
            setError('');
            setShowAdvanced(false);
          }}
          items={ENTRY_TAB_OPTIONS.map((opt) => ({ value: opt.value, label: opt.label }))}
        />

        {error && <StatusBanner tone="danger">{error}</StatusBanner>}

        {entryTab === 'draft' && (
          <div className="rwb-stack-sm" data-report-create-draft="">
            <SegmentedControl
              label="引用素材起点（可选）"
              hideLegend
              size="sm"
              value={draftOrigin}
              options={DRAFT_ORIGIN_OPTIONS.map((opt) => ({
                value: opt.value,
                label: opt.label,
              }))}
              onChange={(next) => {
                setDraftOrigin(next as DraftOriginMode);
                setError('');
                setShowAdvanced(false);
              }}
            />

            {draftOrigin === 'scratch' && (
              <div className="rwb-stack-sm">
                <div className="rwb-report-form-grid">
                  <Field label="报告标题" required>
                    {(attrs) => (
                      <input
                        {...attrs}
                        placeholder="如 2026Q4 半导体产业链专题"
                        maxLength={160}
                        value={title}
                        onChange={(e) => setTitle(e.target.value)}
                      />
                    )}
                  </Field>
                  <Field label="报告期" required>
                    {(attrs) => (
                      <input
                        {...attrs}
                        value={period}
                        maxLength={80}
                        onChange={(e) => setPeriod(e.target.value)}
                      />
                    )}
                  </Field>
                </div>

                <Field label="写作要求">
                  {(attrs) => (
                    <textarea
                      {...attrs}
                      className="rwb-re-well-area"
                      rows={3}
                      maxLength={4000}
                      placeholder="核心问题、重点维度或结论方向（可选）"
                      value={prompt}
                      onChange={(e) => setPrompt(e.target.value)}
                    />
                  )}
                </Field>

                <div className="rwb-re-adv-section">
                  <button
                    type="button"
                    className="rwb-re-adv-toggle"
                    aria-expanded={showAdvanced}
                    onClick={() => setShowAdvanced((v) => !v)}
                  >
                    <span>高级选项</span>
                    <ShellIcon name={showAdvanced ? 'chevronUp' : 'chevronDown'} />
                  </button>

                  {showAdvanced && (
                    <div className="rwb-stack-sm rwb-re-details-body">
                      <div className="rwb-report-form-grid">
                        <Field label="归属项目">
                          {() => (
                            <TightSelect
                              name="create_workflow"
                              label="归属项目"
                              value={workflowId}
                              options={projectSelectOptions}
                              onChange={setWorkflowId}
                            />
                          )}
                        </Field>
                        <Field label="目标读者">
                          {(attrs) => (
                            <input
                              {...attrs}
                              placeholder="如 投委会 / 机构客户"
                              maxLength={120}
                              value={audience}
                              onChange={(e) => setAudience(e.target.value)}
                            />
                          )}
                        </Field>
                      </div>
                      <Field label="初始大纲（每行一节）">
                        {(attrs) => (
                          <textarea
                            {...attrs}
                            className="rwb-re-well-area"
                            rows={2}
                            placeholder={'核心结论\n行业复盘\n驱动拆解\n风险提示'}
                            value={sectionsText}
                            onChange={(e) => setSectionsText(e.target.value)}
                          />
                        )}
                      </Field>
                      <Field label="交付要求">
                        {(attrs) => (
                          <input
                            {...attrs}
                            placeholder="如 控制 3 页以内，保留核心指标口径"
                            maxLength={1000}
                            value={deliveryNote}
                            onChange={(e) => setDeliveryNote(e.target.value)}
                          />
                        )}
                      </Field>
                    </div>
                  )}
                </div>
              </div>
            )}

            {draftOrigin === 'research' && (
              <ResearchSourcePicker
                items={researchItems}
                counts={researchCounts}
                loading={researchLoading}
                error={researchError}
                kindFilter={sourceKindFilter}
                query={sourceQuery}
                selectedKeys={selectedKeys}
                title={title}
                period={period}
                prompt={prompt}
                onKindFilterChange={setSourceKindFilter}
                onQueryChange={setSourceQuery}
                onToggleSource={toggleSource}
                onClearSelected={() => setSelectedKeys([])}
                onTitleChange={setTitle}
                onPeriodChange={setPeriod}
                onPromptChange={setPrompt}
              />
            )}

            {draftOrigin === 'template' && (
              <div className="rwb-stack-sm">
                <SegmentedControl
                  label="模板来源"
                  hideLegend
                  size="sm"
                  value={templateKind}
                  options={[
                    { value: 'project', label: `项目 (${available.length})` },
                    { value: 'smart', label: `智能 (${smartTemplates.length})` },
                    { value: 'shared', label: `团队 (${sharedTemplates.length})` },
                  ]}
                  onChange={(next) => setTemplateKind(next as TemplateSourceKind)}
                />
                <TemplateSourcePicker
                  templateKind={templateKind}
                  availableProjects={available}
                  smartTemplates={smartTemplates}
                  sharedTemplates={sharedTemplates}
                  presetTemplate={presetTemplate}
                  templatesLoading={templatesLoading}
                  templatesError={templatesError}
                  workflowId={workflowId}
                  selectedSmartTemplateId={selectedSmartTemplateId}
                  selectedTemplateId={selectedTemplateId}
                  title={title}
                  period={period}
                  audience={audience}
                  prompt={prompt}
                  onWorkflowIdChange={setWorkflowId}
                  onSelectSmartTemplate={(val) => {
                    setSelectedSmartTemplateId(val);
                    const picked = smartTemplates.find((t) => t.id === val);
                    if (picked && !title.trim()) setTitle(picked.name);
                  }}
                  onSelectSharedTemplate={(val) => {
                    setSelectedTemplateId(val);
                    const picked = sharedTemplates.find((t) => t.id === val);
                    if (picked && !title.trim()) setTitle(picked.title);
                  }}
                  onTitleChange={setTitle}
                  onPeriodChange={setPeriod}
                  onAudienceChange={setAudience}
                  onPromptChange={setPrompt}
                />
              </div>
            )}

            {draftOrigin === 'history' && (
              <HistoryPeriodPicker
                availableProjects={available}
                reusableRuns={reusableRuns}
                workflowId={workflowId}
                sourceRunId={sourceRunId}
                period={period}
                prompt={prompt}
                onWorkflowIdChange={(val) => {
                  setWorkflowId(val);
                  setSourceRunId('');
                }}
                onSourceRunIdChange={setSourceRunId}
                onPeriodChange={setPeriod}
                onPromptChange={setPrompt}
              />
            )}
          </div>
        )}

        {entryTab === 'upload' && (
          <div className="rwb-stack-sm" data-report-create-upload="">
            <div className="rwb-report-upload-row">
              <input
                ref={mainFileRef}
                type="file"
                hidden
                accept=".docx,.pptx,.xlsx"
                onChange={(e) => {
                  const picked = e.target.files?.[0] || null;
                  setMainFile(picked);
                  if (picked && !title.trim()) {
                    setTitle(picked.name.replace(/\.(docx|pptx|xlsx)$/i, ''));
                  }
                }}
              />
              <Button size="sm" variant="primary" onClick={() => mainFileRef.current?.click()}>
                <ShellIcon name="upload" />
                <span>{mainFile ? '更换原稿' : '选择原稿'}</span>
              </Button>
              <span className="rwb-muted-sm rwb-ellipsis" data-tooltip={mainFile?.name}>
                {mainFile
                  ? `${mainFile.name}（${(mainFile.size / 1024).toFixed(1)} KB）`
                  : '支持 .docx / .pptx / .xlsx，自动识别章节与图表'}
              </span>
            </div>

            <div className="rwb-report-upload-row">
              <input
                ref={workbookFileRef}
                type="file"
                hidden
                accept=".xlsx"
                onChange={(e) => setWorkbookFile(e.target.files?.[0] || null)}
              />
              <Button size="sm" variant="ghost" onClick={() => workbookFileRef.current?.click()}>
                <ShellIcon name="table" />
                <span>{workbookFile ? '更换底稿' : '附加 Excel 底稿'}</span>
              </Button>
              <span className="rwb-muted-sm rwb-ellipsis" data-tooltip={workbookFile?.name}>
                {workbookFile ? workbookFile.name : '可选 · 用于图表联动刷新'}
              </span>
            </div>

            <div className="rwb-report-form-grid">
              <Field label="报告标题">
                {(attrs) => (
                  <input
                    {...attrs}
                    placeholder="默认取文件名"
                    maxLength={160}
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                  />
                )}
              </Field>
              <Field label="报告期" required>
                {(attrs) => (
                  <input
                    {...attrs}
                    value={period}
                    maxLength={80}
                    onChange={(e) => setPeriod(e.target.value)}
                  />
                )}
              </Field>
            </div>

            <div className="rwb-re-adv-section">
              <button
                type="button"
                className="rwb-re-adv-toggle"
                aria-expanded={showAdvanced}
                onClick={() => setShowAdvanced((v) => !v)}
              >
                <span>高级选项</span>
                <ShellIcon name={showAdvanced ? 'chevronUp' : 'chevronDown'} />
              </button>

              {showAdvanced && (
                <div className="rwb-stack-sm rwb-re-details-body">
                  <Field label="归属项目">
                    {() => (
                      <TightSelect
                        name="upload_workflow"
                        label="归属项目"
                        value={workflowId}
                        options={projectSelectOptions}
                        onChange={setWorkflowId}
                      />
                    )}
                  </Field>
                  <Field label="改稿说明">
                    {(attrs) => (
                      <textarea
                        {...attrs}
                        className="rwb-re-well-area"
                        rows={2}
                        maxLength={4000}
                        placeholder="重点修改目标（可选）"
                        value={prompt}
                        onChange={(e) => setPrompt(e.target.value)}
                      />
                    )}
                  </Field>
                </div>
              )}
            </div>
          </div>
        )}

        {entryTab === 'series' && (
          <div className="rwb-stack-sm" data-report-create-series="">
            <div className="rwb-report-form-grid">
              <Field label="系列名称" required>
                {(attrs) => (
                  <input
                    {...attrs}
                    placeholder="如 华安 ETF 周报 / 半导体月度跟踪"
                    maxLength={160}
                    value={seriesName}
                    onChange={(e) => setSeriesName(e.target.value)}
                  />
                )}
              </Field>
              <Field label="周期" required>
                {() => (
                  <TightSelect
                    name="series_cadence"
                    label="周期"
                    value={seriesCadence}
                    options={SERIES_CADENCE_OPTIONS}
                    onChange={(val) => setSeriesCadence(val as SeriesCadence)}
                  />
                )}
              </Field>
            </div>
            <p className="rwb-muted-sm">
              创建后自动建立定期报告系列，可在文档工作室顶栏直接派发新期或配置流程与治理策略。
            </p>
          </div>
        )}
      </div>
    </GlassModal>
  );
}
