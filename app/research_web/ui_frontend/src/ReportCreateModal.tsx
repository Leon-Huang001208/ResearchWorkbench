import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  SegmentedControl,
  StateView,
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

export interface ReportCreatePreset {
  mode?: ReportCreateMode;
  workflowId?: string;
  sourceRunId?: string;
  templateId?: string;
  smartTemplateId?: string;
  templateTitle?: string;
  templateContent?: string;
}

interface ReportCreateModalProps {
  open: boolean;
  base: string;
  projects: ReportProjectSummary[];
  runs: Period[];
  preset?: ReportCreatePreset;
  onClose: () => void;
  onCreated: (created: Period) => void;
}

const MODE_OPTIONS: Array<{ value: ReportCreateMode; label: string }> = [
  { value: 'scratch', label: '从零起草' },
  { value: 'upload', label: '上传旧稿' },
  { value: 'template', label: '使用模板' },
  { value: 'research', label: '研究成果' },
  { value: 'history', label: '历史更新' },
];

const SOURCE_KIND_FILTERS = [
  { value: 'all', label: '全部' },
  { value: 'observation', label: '观察' },
  { value: 'dossier', label: '档案' },
  { value: 'strategy_run', label: '回测' },
  { value: 'framework', label: '框架' },
] as const;

function todayPeriod(): string {
  return new Date().toLocaleDateString('sv-SE');
}

function canReuseRun(run: Period): boolean {
  return run.final !== 'invalidated' && run.artifacts.some((name) => /\.(docx|pptx|xlsx)$/i.test(name));
}

export function ReportCreateModal({
  open,
  base,
  projects,
  runs,
  preset,
  onClose,
  onCreated,
}: ReportCreateModalProps) {
  const api = base + '/api/research';
  const available = useMemo(
    () => projects.filter((p) => p.currentVersion && p.status !== 'disabled'),
    [projects],
  );
  const [mode, setMode] = useState<ReportCreateMode>('scratch');
  const [workflowId, setWorkflowId] = useState('');
  const [title, setTitle] = useState('');
  const [period, setPeriod] = useState(todayPeriod);
  const [prompt, setPrompt] = useState('');
  const [audience, setAudience] = useState('');
  const [deliveryNote, setDeliveryNote] = useState('');
  const [sectionsText, setSectionsText] = useState('');
  const [sourceRunId, setSourceRunId] = useState('');
  const [showAdvanced, setShowAdvanced] = useState(false);

  // Upload state
  const [mainFile, setMainFile] = useState<File | null>(null);
  const [workbookFile, setWorkbookFile] = useState<File | null>(null);
  const mainFileRef = useRef<HTMLInputElement>(null);
  const workbookFileRef = useRef<HTMLInputElement>(null);

  // Template state
  const [templateKind, setTemplateKind] = useState<'project' | 'smart' | 'shared'>('project');
  const [sharedTemplates, setSharedTemplates] = useState<SharedTemplateItem[]>([]);
  const [smartTemplates, setSmartTemplates] = useState<SmartTemplateItem[]>([]);
  const [templatesLoading, setTemplatesLoading] = useState(false);
  const [templatesError, setTemplatesError] = useState('');
  const [selectedTemplateId, setSelectedTemplateId] = useState('');
  const [selectedSmartTemplateId, setSelectedSmartTemplateId] = useState('');
  const [presetTemplate, setPresetTemplate] = useState<{
    id: string;
    title: string;
    content: string;
  } | null>(null);

  // Research sources state
  const [researchItems, setResearchItems] = useState<ResearchSourceItem[]>([]);
  const [researchLoading, setResearchLoading] = useState(false);
  const [researchError, setResearchError] = useState('');
  const [sourceKindFilter, setSourceKindFilter] = useState('all');
  const [sourceQuery, setSourceQuery] = useState('');
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);

  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    const nextMode = preset?.mode || (preset?.sourceRunId ? 'history' : 'scratch');
    setMode(nextMode);
    setError('');
    setPeriod(todayPeriod());
    setPrompt('');
    setAudience('');
    setDeliveryNote('');
    setSectionsText('');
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
      const initialWorkflow =
        preset?.workflowId ||
        (nextMode === 'history' || nextMode === 'template' ? available[0]?.id || '' : '');
      setWorkflowId(initialWorkflow);
      setSourceRunId(preset?.sourceRunId || '');
      setTitle('');
    }
  }, [open, preset, available]);

  // Load smart & shared templates when entering template mode
  useEffect(() => {
    if (!open || mode !== 'template') return;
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
  }, [open, mode, base, api]);

  // Load research sources when entering research mode
  useEffect(() => {
    if (!open || mode !== 'research') return;
    const controller = new AbortController();
    setResearchLoading(true);
    setResearchError('');
    reportRequest<ResearchSourcesResponse>(api + '/report-runs/editor/sources', {
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) setResearchItems(data.items || []);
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
  }, [open, mode, api]);

  const reusableRuns = useMemo(
    () => runs.filter((r) => (!workflowId || r.workflow === workflowId) && canReuseRun(r)),
    [runs, workflowId],
  );

  useEffect(() => {
    if (mode !== 'history') return;
    if (!workflowId && available.length) {
      setWorkflowId(available[0].id);
    }
  }, [mode, workflowId, available]);

  useEffect(() => {
    if (mode !== 'history') return;
    if (sourceRunId && reusableRuns.some((r) => r.id === sourceRunId)) return;
    if (reusableRuns.length) setSourceRunId(reusableRuns[0].id);
    else setSourceRunId('');
  }, [mode, reusableRuns, sourceRunId]);

  const visibleResearch = useMemo(() => {
    const q = sourceQuery.trim().toLowerCase();
    return researchItems.filter((item) => {
      if (sourceKindFilter !== 'all' && item.kind !== sourceKindFilter) return false;
      if (!q) return true;
      return `${item.title} ${item.kind_label} ${item.summary}`.toLowerCase().includes(q);
    });
  }, [researchItems, sourceKindFilter, sourceQuery]);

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
    if (pending || !period.trim()) return false;
    if (mode === 'scratch') return Boolean(title.trim() || workflowId);
    if (mode === 'upload') return Boolean(mainFile);
    if (mode === 'template') {
      if (templateKind === 'project') return Boolean(workflowId);
      if (templateKind === 'smart') return Boolean(activeSmartTemplate);
      return Boolean(activeSharedTemplate?.content);
    }
    if (mode === 'research') return selectedKeys.length > 0;
    if (mode === 'history') return Boolean(workflowId && sourceRunId);
    return false;
  }, [
    pending,
    period,
    mode,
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
      let created: Period;
      if (mode === 'upload') {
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
      } else if (mode === 'template' && templateKind === 'smart' && activeSmartTemplate) {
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
          mode,
          period: period.trim(),
          workflow_id: workflowId || null,
          title: title.trim(),
          prompt: prompt.trim(),
          audience: audience.trim(),
          delivery_note: deliveryNote.trim(),
          sections,
        };
        if (mode === 'history') {
          payload.source = sourceRunId;
        } else if (mode === 'template' && templateKind === 'shared' && activeSharedTemplate) {
          payload.template_id = activeSharedTemplate.id;
          payload.template_title = activeSharedTemplate.title;
          payload.template_content = activeSharedTemplate.content;
        } else if (mode === 'research') {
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
          <Button disabled={pending} onClick={onClose}>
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
          value={mode}
          onChange={(next) => {
            setMode(next as ReportCreateMode);
            setError('');
            setShowAdvanced(false);
          }}
          items={MODE_OPTIONS.map((opt) => ({ value: opt.value, label: opt.label }))}
        />

        {error && <StatusBanner tone="danger">{error}</StatusBanner>}

        {mode === 'scratch' && (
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

        {mode === 'upload' && (
          <div className="rwb-stack-sm">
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
              <span className="rwb-muted-sm rwb-ellipsis">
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
              <span className="rwb-muted-sm rwb-ellipsis">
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

        {mode === 'template' && (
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
              onChange={(next) => setTemplateKind(next as 'project' | 'smart' | 'shared')}
            />

            {templateKind === 'project' ? (
              !available.length ? (
                <StateView
                  variant="empty"
                  title="暂无固定报告项目模板"
                  action={<a href="#/reports?view=workflows">前往固定报告</a>}
                />
              ) : (
                <Field label="项目模板" required>
                  {() => (
                    <TightSelect
                      name="tpl_project"
                      label="项目模板"
                      value={workflowId}
                      options={[
                        ['', '请选择项目'] as [string, string],
                        ...available.map((p): [string, string] => [
                          p.id,
                          `${p.name}（v${p.currentVersion}）`,
                        ]),
                      ]}
                      onChange={setWorkflowId}
                    />
                  )}
                </Field>
              )
            ) : templateKind === 'smart' ? (
              <>
                {templatesError && <StatusBanner tone="warning">{templatesError}</StatusBanner>}
                {templatesLoading && !smartTemplates.length ? (
                  <StateView variant="loading" layout="feed" title="正在读取智能模板" />
                ) : !smartTemplates.length ? (
                  <StateView
                    variant="empty"
                    title="暂无智能模板"
                    action={<a href="#/reports?view=templates">前往模板库提取</a>}
                  />
                ) : (
                  <div className="rwb-report-form-grid">
                    <Field label="智能模板" required>
                      {() => (
                        <TightSelect
                          name="tpl_smart"
                          label="智能模板"
                          value={selectedSmartTemplateId}
                          options={smartTemplates.map((t): [string, string] => [
                            t.id,
                            `${t.name}（${t.sections.length} 节）`,
                          ])}
                          onChange={(val) => {
                            setSelectedSmartTemplateId(val);
                            const picked = smartTemplates.find((t) => t.id === val);
                            if (picked && !title.trim()) setTitle(picked.name);
                          }}
                        />
                      )}
                    </Field>
                    <Field label="报告标题">
                      {(attrs) => (
                        <input
                          {...attrs}
                          placeholder="默认沿用模板名"
                          maxLength={160}
                          value={title}
                          onChange={(e) => setTitle(e.target.value)}
                        />
                      )}
                    </Field>
                  </div>
                )}
              </>
            ) : (
              <>
                {templatesError && <StatusBanner tone="warning">{templatesError}</StatusBanner>}
                {templatesLoading && !sharedTemplates.length && !presetTemplate ? (
                  <StateView variant="loading" layout="feed" title="正在读取团队模板" />
                ) : !sharedTemplates.length && !presetTemplate ? (
                  <StateView
                    variant="empty"
                    title="暂无团队模板"
                    action={<a href="#/reports?view=templates">查看模板库</a>}
                  />
                ) : (
                  <div className="rwb-report-form-grid">
                    <Field label="团队模板" required>
                      {() => (
                        <TightSelect
                          name="tpl_shared"
                          label="团队模板"
                          value={selectedTemplateId}
                          options={[
                            ...(presetTemplate
                              ? ([[presetTemplate.id, presetTemplate.title]] as Array<[string, string]>)
                              : []),
                            ...sharedTemplates
                              .filter((t) => t.id !== presetTemplate?.id)
                              .map((t): [string, string] => [
                                t.id,
                                t.category ? `${t.title} · ${t.category}` : t.title,
                              ]),
                          ]}
                          onChange={(val) => {
                            setSelectedTemplateId(val);
                            const picked = sharedTemplates.find((t) => t.id === val);
                            if (picked && !title.trim()) setTitle(picked.title);
                          }}
                        />
                      )}
                    </Field>
                    <Field label="报告标题">
                      {(attrs) => (
                        <input
                          {...attrs}
                          placeholder="默认沿用模板名"
                          maxLength={160}
                          value={title}
                          onChange={(e) => setTitle(e.target.value)}
                        />
                      )}
                    </Field>
                  </div>
                )}
              </>
            )}

            <div className="rwb-report-form-grid">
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
              <Field label="目标读者">
                {(attrs) => (
                  <input
                    {...attrs}
                    placeholder="可选"
                    maxLength={120}
                    value={audience}
                    onChange={(e) => setAudience(e.target.value)}
                  />
                )}
              </Field>
            </div>
            <Field label="补充要求">
              {(attrs) => (
                <textarea
                  {...attrs}
                  className="rwb-re-well-area"
                  rows={2}
                  maxLength={4000}
                  placeholder="如 重点突出资金流向和行业轮动（可选）"
                  value={prompt}
                  onChange={(e) => setPrompt(e.target.value)}
                />
              )}
            </Field>
          </div>
        )}

        {mode === 'research' && (
          <div className="rwb-stack-sm">
            <div className="rwb-rd-bar">
              <SegmentedControl
                label="成果类型"
                hideLegend
                size="sm"
                value={sourceKindFilter}
                options={SOURCE_KIND_FILTERS.map((opt) => ({ value: opt.value, label: opt.label }))}
                onChange={setSourceKindFilter}
              />
              <input
                type="search"
                className="rwb-rd-search-input"
                aria-label="搜索研究成果"
                placeholder="搜索观察、档案、回测…"
                value={sourceQuery}
                onChange={(e) => setSourceQuery(e.target.value)}
              />
            </div>

            {researchError && <StatusBanner tone="danger">{researchError}</StatusBanner>}
            {researchLoading && !researchItems.length ? (
              <StateView variant="loading" layout="feed" title="正在汇总研究成果" />
            ) : !visibleResearch.length ? (
              <StateView
                variant="empty"
                title={sourceQuery || sourceKindFilter !== 'all' ? '没有匹配的研究成果' : '暂无可引用的研究成果'}
              />
            ) : (
              <div className="rwb-report-source-list" role="listbox" aria-label="研究成果清单">
                {visibleResearch.map((item) => {
                  const key = `${item.kind}:${item.id}`;
                  const checked = selectedKeys.includes(key);
                  return (
                    <label
                      key={key}
                      className={`rwb-report-source-item${checked ? ' is-selected' : ''}`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleSource(item)}
                      />
                      <span className="rwb-report-source-copy">
                        <strong>
                          {item.title}
                          <Badge size="sm" tone="neutral">
                            {item.kind_label}
                          </Badge>
                        </strong>
                        <small data-tooltip={item.summary}>{item.summary}</small>
                      </span>
                    </label>
                  );
                })}
              </div>
            )}

            <div className="rwb-report-form-grid">
              <Field label="报告标题">
                {(attrs) => (
                  <input
                    {...attrs}
                    placeholder="留空按首条成果命名"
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
            <Field label={`整理要求（已选 ${selectedKeys.length} 项）`}>
              {(attrs) => (
                <textarea
                  {...attrs}
                  className="rwb-re-well-area"
                  rows={2}
                  maxLength={4000}
                  placeholder="可选"
                  value={prompt}
                  onChange={(e) => setPrompt(e.target.value)}
                />
              )}
            </Field>
          </div>
        )}

        {mode === 'history' && (
          <div className="rwb-stack-sm">
            {!available.length ? (
              <StateView
                variant="empty"
                title="暂无可更新的报告项目"
                action={<a href="#/reports?view=workflows">查看固定报告</a>}
              />
            ) : (
              <>
                <div className="rwb-report-form-grid">
                  <Field label="报告项目" required>
                    {() => (
                      <TightSelect
                        name="hist_workflow"
                        label="报告项目"
                        value={workflowId}
                        options={available.map((p): [string, string] => [p.id, p.name])}
                        onChange={(val) => {
                          setWorkflowId(val);
                          setSourceRunId('');
                        }}
                      />
                    )}
                  </Field>
                  <Field label="新报告期" required>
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
                <Field label="来源历史期次" required>
                  {() => (
                    <TightSelect
                      name="hist_source_run"
                      label="来源历史期次"
                      value={sourceRunId}
                      options={
                        reusableRuns.length
                          ? reusableRuns.map((r): [string, string] => [
                              r.id,
                              `${r.period || new Date(r.updated * 1000).toLocaleDateString('zh-CN')} · ${r.final === 'finalized' ? '已定稿' : r.status}`,
                            ])
                          : [['', '暂无可续写的 Office 历史稿']]
                      }
                      onChange={setSourceRunId}
                    />
                  )}
                </Field>
                <Field label="本期更新重点">
                  {(attrs) => (
                    <textarea
                      {...attrs}
                      className="rwb-re-well-area"
                      rows={2}
                      maxLength={4000}
                      placeholder="如 沿用上期版式，更新本周数据与判断（可选）"
                      value={prompt}
                      onChange={(e) => setPrompt(e.target.value)}
                    />
                  )}
                </Field>
              </>
            )}
          </div>
        )}
      </div>
    </GlassModal>
  );
}
