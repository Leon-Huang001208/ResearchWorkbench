import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import {
  Button,
  Field,
  GlassModal,
  SegmentedControl,
  StatusBanner,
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

export type SeriesCadence = 'weekly' | 'biweekly' | 'monthly' | 'quarterly' | 'ad_hoc';
type ReportFrequency = 'once' | 'weekly' | 'biweekly' | 'monthly' | 'quarterly';
type ReportAttachPanel = 'upload' | 'template' | 'reference' | 'advanced' | null;
type ReferenceKind = 'research' | 'history';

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

const FREQUENCY_OPTIONS: Array<{ value: ReportFrequency; short: string; label: string }> = [
  { value: 'once', short: '仅本次', label: '仅本次（单次报告）' },
  { value: 'weekly', short: '每周', label: '每周（周一例行）' },
  { value: 'biweekly', short: '双周', label: '双周例行' },
  { value: 'monthly', short: '每月', label: '每月例行' },
  { value: 'quarterly', short: '每季', label: '每季例行' },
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

function buildScheduleForFrequency(freq: Exclude<ReportFrequency, 'once'>): Record<string, unknown> {
  if (freq === 'monthly' || freq === 'quarterly') {
    return {
      kind: 'monthly',
      enabled: true,
      day_of_month: 1,
      hour: 9,
      minute: 0,
      dispatch_mode: 'mcp_pull',
    };
  }
  return {
    kind: 'weekly',
    enabled: true,
    weekday: 0,
    hour: 9,
    minute: 0,
    dispatch_mode: 'mcp_pull',
  };
}

function fileIconMeta(name: string): { icon: string; tone: string } {
  const lower = name.toLowerCase();
  if (lower.endsWith('.pptx') || lower.endsWith('.ppt')) return { icon: 'filePptx', tone: 'pptx' };
  if (lower.endsWith('.xlsx') || lower.endsWith('.xls')) return { icon: 'fileXlsx', tone: 'xlsx' };
  if (lower.endsWith('.pdf')) return { icon: 'filePdf', tone: 'pdf' };
  if (lower.endsWith('.md') || lower.endsWith('.markdown')) return { icon: 'fileMd', tone: 'md' };
  return { icon: 'fileDocx', tone: 'docx' };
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

  const [frequency, setFrequency] = useState<ReportFrequency>('once');
  const [freqMenuOpen, setFreqMenuOpen] = useState(false);
  const freqMenuRef = useRef<HTMLDivElement>(null);

  const [attachPanel, setAttachPanel] = useState<ReportAttachPanel>(null);
  const [referenceKind, setReferenceKind] = useState<ReferenceKind>('research');
  const [dragOver, setDragOver] = useState(false);

  const [workflowId, setWorkflowId] = useState('');
  const [title, setTitle] = useState('');
  const [period, setPeriod] = useState(todayPeriod);
  const [prompt, setPrompt] = useState('');
  const [audience, setAudience] = useState('');
  const [deliveryNote, setDeliveryNote] = useState('');
  const [sectionsText, setSectionsText] = useState('');
  const [sourceRunId, setSourceRunId] = useState('');

  // Upload state
  const [mainFile, setMainFile] = useState<File | null>(null);
  const [workbookFile, setWorkbookFile] = useState<File | null>(null);
  const mainFileRef = useRef<HTMLInputElement>(null);
  const workbookFileRef = useRef<HTMLInputElement>(null);

  // Template state
  const [templateActive, setTemplateActive] = useState(false);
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

  const isRecurring = frequency !== 'once';
  const freqShortLabel =
    FREQUENCY_OPTIONS.find((opt) => opt.value === frequency)?.short || '仅本次';

  // Close frequency popover on outside click
  useEffect(() => {
    if (!freqMenuOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (freqMenuRef.current && !freqMenuRef.current.contains(e.target as Node)) {
        setFreqMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, [freqMenuOpen]);

  // Derive backend creation mode cleanly
  const effectiveMode: ReportCreateMode | 'series' = useMemo(() => {
    if (isRecurring) return 'series';
    if (mainFile || attachPanel === 'upload') return 'upload';
    if (attachPanel === 'reference' && referenceKind === 'history') return 'history';
    if (sourceRunId && !selectedKeys.length && !templateActive) return 'history';
    if (selectedKeys.length > 0 || (attachPanel === 'reference' && referenceKind === 'research')) {
      return 'research';
    }
    if (templateActive || attachPanel === 'template') return 'template';
    return 'scratch';
  }, [isRecurring, mainFile, attachPanel, referenceKind, sourceRunId, selectedKeys.length, templateActive]);

  useEffect(() => {
    if (!open) return;
    const presetMode = preset?.mode;
    setFreqMenuOpen(false);
    if (presetMode === 'series') {
      setFrequency('weekly');
      setAttachPanel(null);
      setTemplateActive(false);
    } else {
      setFrequency('once');
      if (presetMode === 'upload') {
        setAttachPanel('upload');
        setTemplateActive(false);
      } else if (presetMode === 'template' || preset?.smartTemplateId || preset?.templateContent) {
        setAttachPanel('template');
        setTemplateActive(true);
      } else if (presetMode === 'research') {
        setAttachPanel('reference');
        setReferenceKind('research');
        setTemplateActive(false);
      } else if (presetMode === 'history' || preset?.sourceRunId) {
        setAttachPanel('reference');
        setReferenceKind('history');
        setTemplateActive(false);
      } else {
        setAttachPanel(null);
        setReferenceKind('research');
        setTemplateActive(false);
      }
    }

    setError('');
    setDragOver(false);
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
      setTitle(preset.templateTitle || '');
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

  // Load templates when template panel is opened
  useEffect(() => {
    if (!open || isRecurring || (attachPanel !== 'template' && !templateActive)) return;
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
  }, [open, isRecurring, attachPanel, templateActive, base, api]);

  // Load cross-module research materials when reference panel is opened
  useEffect(() => {
    if (!open || isRecurring || attachPanel !== 'reference' || referenceKind !== 'research') {
      return;
    }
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
  }, [open, isRecurring, attachPanel, referenceKind, api]);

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

  const selectedTemplateLabel = useMemo(() => {
    if (!templateActive) return '';
    if (templateKind === 'project') {
      return available.find((p) => p.id === workflowId)?.name || '';
    }
    if (templateKind === 'smart') {
      return activeSmartTemplate?.name || '';
    }
    return activeSharedTemplate?.title || '';
  }, [templateActive, templateKind, available, workflowId, activeSmartTemplate, activeSharedTemplate]);

  function handlePickedDraftFile(picked: File | null) {
    setMainFile(picked);
    if (picked) {
      setFrequency('once');
      setTemplateActive(false);
      setSelectedKeys([]);
      setSourceRunId('');
      setAttachPanel(null);
      if (!title.trim()) {
        setTitle(picked.name.replace(/\.(docx|pptx|xlsx)$/i, ''));
      }
    }
  }

  function toggleSource(item: ResearchSourceItem) {
    const key = `${item.kind}:${item.id}`;
    setSelectedKeys((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : prev.length >= 20 ? prev : [...prev, key],
    );
  }

  function toggleAttachPanel(panel: Exclude<ReportAttachPanel, null>) {
    setError('');
    setFreqMenuOpen(false);
    if (attachPanel === panel) {
      setAttachPanel(null);
      return;
    }
    if (isRecurring && panel !== 'advanced') {
      setFrequency('once');
    }
    setAttachPanel(panel);
    if (panel === 'template') {
      setMainFile(null);
      setWorkbookFile(null);
      setSelectedKeys([]);
      setSourceRunId('');
      setTemplateActive(true);
      if (templateKind === 'project' && !workflowId && available.length) {
        setWorkflowId(available[0].id);
      }
    } else if (panel === 'reference') {
      setMainFile(null);
      setWorkbookFile(null);
      setTemplateActive(false);
    } else if (panel === 'upload') {
      setTemplateActive(false);
      setSelectedKeys([]);
      setSourceRunId('');
    }
  }

  const canSubmit = useMemo(() => {
    if (pending) return false;
    if (effectiveMode === 'series') return Boolean(title.trim());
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
        const cleanName = title.trim();
        const cadence = frequency === 'once' ? 'weekly' : frequency;
        if (onQuickCreateSeries) {
          await onQuickCreateSeries(cleanName, cadence);
        } else {
          const id = slugifyId(cleanName) || `report-${Date.now().toString(36)}`;
          await reportRequest(`${api}/report-workflows/quick-create`, {
            method: 'POST',
            body: JSON.stringify({
              workflow_id: id,
              name: cleanName,
              description: prompt.trim() || undefined,
              delivery_formats: ['docx', 'md'],
              schedule: buildScheduleForFrequency(cadence),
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

  function handleComposerKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && !e.nativeEvent.isComposing) {
      if (canSubmit) {
        e.preventDefault();
        void handleSubmit();
      }
    }
  }

  const hasPills = Boolean(
    mainFile ||
      workbookFile ||
      selectedTemplateLabel ||
      selectedKeys.length > 0 ||
      sourceRunId ||
      isRecurring,
  );
  const mainFileIcon = mainFile ? fileIconMeta(mainFile.name) : null;

  return (
    <GlassModal
      title="新建报告"
      size="md"
      className="rwb-composer-dialog"
      open={open}
      onClose={() => {
        if (!pending) onClose();
      }}
    >
      <div
        className={`rwb-composer${dragOver ? ' is-dragging' : ''}`}
        data-report-create-modal=""
        data-report-create-draft=""
        onKeyDown={handleComposerKeyDown}
        onDragOver={(e) => {
          e.preventDefault();
          if (!dragOver) setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          const file = e.dataTransfer?.files?.[0] || null;
          if (file && /\.(docx|pptx|xlsx)$/i.test(file.name)) {
            handlePickedDraftFile(file);
          }
        }}
      >
        <input
          ref={mainFileRef}
          type="file"
          hidden
          accept=".docx,.pptx,.xlsx"
          onChange={(e) => handlePickedDraftFile(e.target.files?.[0] || null)}
        />
        <input
          ref={workbookFileRef}
          type="file"
          hidden
          accept=".xlsx"
          onChange={(e) => setWorkbookFile(e.target.files?.[0] || null)}
        />

        {error && <StatusBanner tone="danger">{error}</StatusBanner>}

        <div className="rwb-composer-canvas">
          <input
            type="text"
            className="rwb-composer-title"
            aria-label="报告标题"
            data-autofocus=""
            placeholder={
              isRecurring
                ? '输入定期系列名称，如 华安 ETF 周报…'
                : mainFile
                  ? '输入报告标题（留空取文件名）…'
                  : '输入报告标题…'
            }
            maxLength={160}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
          <textarea
            className="rwb-composer-body"
            aria-label="写作要求"
            rows={3}
            maxLength={4000}
            placeholder={
              isRecurring
                ? '写下系列定位、重点维度或固定分析框架（可选）…'
                : '写下核心问题、关注维度或改稿要求（可选），也可直接拖入 Word / PPT / Excel…'
            }
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
          />

          {hasPills && (
            <div className="rwb-composer-pills">
              {isRecurring && (
                <span className="rwb-composer-pill" data-report-create-series="">
                  <ShellIcon name="clock" />
                  <span>定期系列 · {freqShortLabel}</span>
                  <button
                    type="button"
                    className="rwb-composer-pill-x"
                    aria-label="取消定期"
                    onClick={() => setFrequency('once')}
                  >
                    <ShellIcon name="close" />
                  </button>
                </span>
              )}
              {mainFile && mainFileIcon && (
                <span className="rwb-composer-pill">
                  <span className={`rwb-composer-pill-fmt is-${mainFileIcon.tone}`}>
                    <ShellIcon name={mainFileIcon.icon} />
                  </span>
                  <span className="rwb-ellipsis" data-tooltip={mainFile.name}>
                    {mainFile.name}
                  </span>
                  <button
                    type="button"
                    className="rwb-composer-pill-x"
                    aria-label="移除原稿"
                    onClick={() => {
                      setMainFile(null);
                      setWorkbookFile(null);
                    }}
                  >
                    <ShellIcon name="close" />
                  </button>
                </span>
              )}
              {workbookFile && (
                <span className="rwb-composer-pill">
                  <span className="rwb-composer-pill-fmt is-xlsx">
                    <ShellIcon name="fileXlsx" />
                  </span>
                  <span className="rwb-ellipsis" data-tooltip={workbookFile.name}>
                    {workbookFile.name}
                  </span>
                  <button
                    type="button"
                    className="rwb-composer-pill-x"
                    aria-label="移除底稿"
                    onClick={() => setWorkbookFile(null)}
                  >
                    <ShellIcon name="close" />
                  </button>
                </span>
              )}
              {selectedTemplateLabel && (
                <span className="rwb-composer-pill">
                  <ShellIcon name="layers" />
                  <span className="rwb-ellipsis" data-tooltip={selectedTemplateLabel}>
                    模板 · {selectedTemplateLabel}
                  </span>
                  <button
                    type="button"
                    className="rwb-composer-pill-x"
                    aria-label="清除模板"
                    onClick={() => {
                      setTemplateActive(false);
                      setAttachPanel(null);
                    }}
                  >
                    <ShellIcon name="close" />
                  </button>
                </span>
              )}
              {selectedKeys.length > 0 && (
                <span className="rwb-composer-pill">
                  <ShellIcon name="bookOpen" />
                  <span>引用素材 · {selectedKeys.length} 项</span>
                  <button
                    type="button"
                    className="rwb-composer-pill-x"
                    aria-label="清空素材"
                    onClick={() => setSelectedKeys([])}
                  >
                    <ShellIcon name="close" />
                  </button>
                </span>
              )}
              {sourceRunId && !selectedKeys.length && !templateActive && (
                <span className="rwb-composer-pill">
                  <ShellIcon name="history" />
                  <span>历史期次续写</span>
                  <button
                    type="button"
                    className="rwb-composer-pill-x"
                    aria-label="取消历史续写"
                    onClick={() => setSourceRunId('')}
                  >
                    <ShellIcon name="close" />
                  </button>
                </span>
              )}
            </div>
          )}
        </div>

        {attachPanel === 'upload' && (
          <div className="rwb-composer-panel" data-report-create-upload="">
            <div className={`rwb-composer-dropzone${dragOver ? ' is-dragover' : ''}`}>
              <div className="rwb-stack-xs">
                <strong className="rwb-composer-drop-title">
                  {mainFile
                    ? `${mainFile.name}（${(mainFile.size / 1024).toFixed(1)} KB）`
                    : '拖拽或选择本地原稿'}
                </strong>
                <span className="rwb-muted-sm">
                  支持 .docx / .pptx / .xlsx，自动识别章节与图表
                </span>
              </div>
              <div className="rwb-action-row">
                <Button size="sm" variant="primary" onClick={() => mainFileRef.current?.click()}>
                  {mainFile ? '更换' : '选择'}
                </Button>
                <Button size="sm" variant="ghost" onClick={() => workbookFileRef.current?.click()}>
                  {workbookFile ? '更换底稿' : '附加底稿'}
                </Button>
              </div>
            </div>
          </div>
        )}

        {attachPanel === 'template' && (
          <div className="rwb-composer-panel">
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
              hideCoreFields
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

        {attachPanel === 'reference' && (
          <div className="rwb-composer-panel">
            <SegmentedControl
              label="素材来源"
              hideLegend
              size="sm"
              value={referenceKind}
              options={[
                { value: 'research', label: '全站研究成果' },
                { value: 'history', label: '历史期次续写' },
              ]}
              onChange={(next) => {
                const kind = next as ReferenceKind;
                setReferenceKind(kind);
                if (kind === 'research') setSourceRunId('');
                else setSelectedKeys([]);
              }}
            />
            {referenceKind === 'research' ? (
              <ResearchSourcePicker
                hideCoreFields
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
            ) : (
              <HistoryPeriodPicker
                hideCoreFields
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

        {attachPanel === 'advanced' && (
          <div className="rwb-composer-panel">
            <div className="rwb-report-form-grid">
              <Field label="报告期">
                {(attrs) => (
                  <input
                    {...attrs}
                    value={period}
                    maxLength={80}
                    onChange={(e) => setPeriod(e.target.value)}
                  />
                )}
              </Field>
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
            </div>
            <div className="rwb-report-form-grid">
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
            <Field label="初始大纲（每行一节）">
              {(attrs) => (
                <textarea
                  {...attrs}
                  rows={2}
                  placeholder={'核心结论\n行业复盘\n驱动拆解\n风险提示'}
                  value={sectionsText}
                  onChange={(e) => setSectionsText(e.target.value)}
                />
              )}
            </Field>
          </div>
        )}

        <footer className="rwb-composer-foot">
          <div className="rwb-composer-tools">
            <div className="rwb-composer-menu-wrap" ref={freqMenuRef}>
              <button
                type="button"
                className={`rwb-composer-tool${isRecurring || freqMenuOpen ? ' is-active' : ''}`}
                aria-haspopup="menu"
                aria-expanded={freqMenuOpen}
                data-report-freq-trigger=""
                onClick={() => setFreqMenuOpen((v) => !v)}
              >
                <ShellIcon name="clock" />
                <span>{freqShortLabel}</span>
                <span className={`rwb-composer-chev${freqMenuOpen ? ' is-open' : ''}`} aria-hidden="true">
                  <ShellIcon name="chevronDown" />
                </span>
              </button>
              {freqMenuOpen && (
                <div className="rwb-composer-menu" role="menu" aria-label="重复频率">
                  {FREQUENCY_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      role="menuitemradio"
                      aria-checked={frequency === opt.value}
                      className={`rwb-composer-menu-opt${frequency === opt.value ? ' is-active' : ''}`}
                      onClick={() => {
                        setFrequency(opt.value);
                        setFreqMenuOpen(false);
                        setError('');
                        if (opt.value !== 'once') {
                          setAttachPanel(null);
                          setMainFile(null);
                          setWorkbookFile(null);
                          setTemplateActive(false);
                          setSelectedKeys([]);
                          setSourceRunId('');
                        }
                      }}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <span className="rwb-composer-sep" aria-hidden="true" />

            <button
              type="button"
              className={`rwb-composer-tool${attachPanel === 'upload' || mainFile ? ' is-active' : ''}`}
              data-report-attach="upload"
              onClick={() => toggleAttachPanel('upload')}
            >
              <ShellIcon name="upload" />
              <span>原稿</span>
            </button>
            <button
              type="button"
              className={`rwb-composer-tool${attachPanel === 'template' || templateActive ? ' is-active' : ''}`}
              data-report-attach="template"
              onClick={() => toggleAttachPanel('template')}
            >
              <ShellIcon name="layers" />
              <span>模板</span>
            </button>
            <button
              type="button"
              className={`rwb-composer-tool${
                attachPanel === 'reference' || selectedKeys.length > 0 || sourceRunId ? ' is-active' : ''
              }`}
              data-report-attach="reference"
              onClick={() => toggleAttachPanel('reference')}
            >
              <ShellIcon name="bookOpen" />
              <span>素材</span>
            </button>
            <button
              type="button"
              className={`rwb-composer-tool rwb-composer-tool-icon${attachPanel === 'advanced' ? ' is-active' : ''}`}
              aria-label="高级选项"
              data-tooltip="高级选项（报告期、项目、大纲）"
              data-report-attach="advanced"
              onClick={() => toggleAttachPanel('advanced')}
            >
              <ShellIcon name="more" />
            </button>
          </div>

          <div className="rwb-composer-actions">
            <Button
              variant="primary"
              size="sm"
              disabled={!canSubmit}
              pending={pending}
              onClick={handleSubmit}
            >
              <span>{mainFile ? '导入' : '创建'}</span>
              {canSubmit && !pending ? <kbd className="rwb-composer-kbd">⌘↵</kbd> : null}
            </Button>
          </div>
        </footer>
      </div>
    </GlassModal>
  );
}
