import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import './styles/reports.css';
import { ReportDesk } from './ReportDesk';
import { ReportCreateModal, type ReportCreatePreset } from './ReportCreateModal';
import { ReportNavShell, type ReportNavKey } from './ReportNavShell';
import { ReportTemplateLibrary } from './ReportTemplateLibrary';
import { ReportStyleRulesPanel } from './ReportStyleRulesPanel';
import {
  RunCollaborationSection,
  WorkflowOrchestrationSection,
} from './ReportOrchestrationPanel';
import {
  RunProductionControlSection,
  WorkflowProductionControlSection,
} from './ReportProductionControlPanel';
import {
  RunQualityReviewSection,
  WorkflowQualityPolicySection,
} from './ReportQualityReviewPanel';
import {
  RunAccessCollabSection,
  WorkflowAccessPolicySection,
} from './ReportAccessCollabPanel';
import {
  RunKnowledgeIngestSection,
  WorkflowKnowledgePolicySection,
} from './ReportKnowledgeInsightsPanel';
import {
  RunDeliveryExecutionSection,
  WorkflowDeliveryPlansSection,
} from './ReportDeliveryPlanPanel';
import type { Period } from './report-editor-api';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  Tabs,
  ToggleSwitch,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { SafeMarkdown, sanitizeHref } from './workspace-utils';
import type {
  LocalReportEntry,
  LocalReportFileResponse,
  LocalReportsListResponse,
  ReportProjectDetailModel,
  ReportProjectSummary,
  ReportRunDetailModel,
  ReportRunStepStateModel,
  ReportsWorkspaceProps,
  SharedTemplateItem,
  TeamReportDetailResponse,
  TeamReportItem,
  WorkspaceNotice,
} from './workspace-types';

export interface ReportsWorkspaceComponentProps extends ReportsWorkspaceProps {
  onReportAction?: (action: string, payload?: Record<string, unknown>) => void;
}

const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'] as const;
const FORMAT_OPTIONS = ['html', 'md', 'pdf', 'docx', 'xlsx', 'pptx'] as const;
const GROUP_OPTIONS = [
  { value: '', label: '未指定小组' },
  { value: 'macro', label: '宏观经济组' },
  { value: 'strategy', label: '策略研究组' },
  { value: 'tech', label: '大科技产业组' },
  { value: 'manufacturing', label: '制造与新能源组' },
  { value: 'consumer', label: '大消费产业组' },
  { value: 'healthcare', label: '医药保健组' },
  { value: 'energy', label: '能源与基建组' },
  { value: 'finance', label: '金融与地产组' },
  { value: 'quant', label: '量化与基金组' },
] as const;

const CODEX_CRON_PROMPT = `调用 RWB MCP 的 list_report_workflows(due_only=true) 检查当前到期或待处理的固定报告。
若 due_count == 0，直接汇报“当前无到期固定报告”并结束；
否则对每条到期报告依次执行：
1. 调用 claim_report_run(workflow_id=..., agent_name="codex") 认领任务并读取完整生产规范（brief，含 workflow_steps 与 workbook_policies）；
2. 按 workflow_steps 顺序完成底稿刷新、DataHub 取数、Web Search / 知识库检索、图表表格更新与正文撰写，并用 update_report_run_status(run_id=..., status="running", step_updates=[...]) 同步各步进度；
3. 生成必需格式文件后调用 submit_report_run_artifact 回传交付物（大文件可用 append=true 分片或直传 HTTP upload 端点）；
4. 调用 update_report_run_status(run_id=..., status="awaiting_review", summary=..., data_status="passed", quality_status="passed") 提交人工审阅。`;

const STEP_STATUS_LABELS: Record<ReportRunStepStateModel['status'], string> = {
  pending: '待执行',
  running: '执行中',
  completed: '已完成',
  skipped: '已跳过',
  failed: '失败',
};

function stepStatusDotTone(status: ReportRunStepStateModel['status']): 'success' | 'info' | 'danger' | 'neutral' {
  if (status === 'completed') return 'success';
  if (status === 'running') return 'info';
  if (status === 'failed') return 'danger';
  return 'neutral';
}

function formatShortRunId(id: string): string {
  if (!id || id.length <= 16) return id;
  return `${id.slice(0, 8)}…${id.slice(-8)}`;
}

const STEP_CHANNEL_PRESETS = [
  'Wind Excel',
  'Web Search',
  '知识库检索',
  'DataHub MCP',
  '原生图表更新',
  '动态表格回填',
  '模板组装',
  'RWB MCP 回传',
] as const;

function toTone(tone?: WorkspaceNotice['tone']): 'info' | 'success' | 'warning' | 'danger' {
  if (tone === 'error') return 'danger';
  if (tone === 'warning') return 'warning';
  if (tone === 'success') return 'success';
  return 'info';
}

const workflowsHref = '#/reports?view=workflows';

function reportHref(
  id: string,
  tab: 'production' | 'configuration' | 'history' = 'production',
  runId?: string,
): string {
  if (!id) return workflowsHref;
  const params = new URLSearchParams({ tab });
  if (runId) params.set('run', runId);
  return `#/reports/${encodeURIComponent(id)}?${params.toString()}`;
}

function runStatusTone(status: string): 'neutral' | 'info' | 'success' | 'warning' | 'danger' {
  if (status === 'completed') return 'success';
  if (status === 'awaiting_review') return 'warning';
  if (status === 'dispatched' || status === 'running') return 'info';
  if (status === 'failed' || status === 'revision_requested' || status === 'blocked_data') {
    return 'danger';
  }
  return 'neutral';
}

function gateTone(status?: string): 'neutral' | 'info' | 'success' | 'warning' | 'danger' {
  if (status === 'passed' || status === 'complete' || status === 'finalized') return 'success';
  if (status === 'awaiting_review' || status === 'incomplete') return 'warning';
  if (status === 'dispatched' || status === 'running') return 'info';
  if (
    status === 'failed' ||
    status === 'blocked_data' ||
    status === 'rejected' ||
    status === 'invalid' ||
    status === 'invalidated'
  ) {
    return 'danger';
  }
  return 'neutral';
}

async function copyText(text: string, label: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    (globalThis as { __RWB_TOAST__?: { show?: (msg: string, opts?: Record<string, unknown>) => void } })
      .__RWB_TOAST__?.show?.(`已复制${label}`, { tone: 'success' });
    return true;
  } catch {
    (globalThis as { __RWB_TOAST__?: { show?: (msg: string, opts?: Record<string, unknown>) => void } })
      .__RWB_TOAST__?.show?.('剪贴板不可用，请手动复制', { tone: 'warning' });
    return false;
  }
}

function slugifyId(raw: string): string {
  const ascii = raw
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48);
  return ascii.length >= 2 ? ascii : '';
}

function readReportsBasePath(): string {
  const fromGlobal = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__;
  if (typeof fromGlobal === 'string' && /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(fromGlobal)) {
    return fromGlobal;
  }
  const meta =
    typeof document !== 'undefined'
      ? document.querySelector('meta[name="rwb-base-path"]')?.getAttribute('content') || ''
      : '';
  return /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(meta) ? meta : '';
}

function withReportsBase(path: string): string {
  const base = readReportsBasePath();
  if (!base || !path.startsWith('/') || path.startsWith('//')) return path;
  if (path === base || path.startsWith(`${base}/`)) return path;
  return `${base}${path}`;
}

function formatSharedTemplateTime(ts?: number | null): string {
  if (typeof ts !== 'number' || !Number.isFinite(ts) || ts <= 0) return '';
  const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m 前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h 前`;
  return `${Math.floor(diffSec / 86400)}d 前`;
}

function SharedReportTemplatesSection({
  isAdmin,
  canCreate,
  onUseTemplate,
}: {
  isAdmin: boolean;
  canCreate?: boolean;
  onUseTemplate?: (tpl: SharedTemplateItem) => void;
}) {
  const [items, setItems] = useState<SharedTemplateItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [previewItem, setPreviewItem] = useState<SharedTemplateItem | null>(null);
  const [publishOpen, setPublishOpen] = useState(false);
  const [publishTitle, setPublishTitle] = useState('');
  const [publishCategory, setPublishCategory] = useState('');
  const [publishSummary, setPublishSummary] = useState('');
  const [publishContent, setPublishContent] = useState('');
  const [publishBusy, setPublishBusy] = useState(false);
  const [publishError, setPublishError] = useState('');
  const [revokeTarget, setRevokeTarget] = useState<SharedTemplateItem | null>(null);
  const [revokeBusy, setRevokeBusy] = useState(false);
  const templatesAbortRef = useRef<AbortController | null>(null);
  const templatesReqGenRef = useRef(0);

  const loadTemplates = useCallback(async ({ silent = false }: { silent?: boolean } = {}) => {
    if (typeof fetch !== 'function') {
      setLoading(false);
      return;
    }
    templatesAbortRef.current?.abort();
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    templatesAbortRef.current = controller;
    const reqGen = ++templatesReqGenRef.current;
    if (silent) setRefreshing(true);
    else setLoading(true);
    setError('');
    try {
      const res = await fetch(withReportsBase('/api/server/shared-templates?kind=report_template'), {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(controller ? { signal: controller.signal } : {}),
      });
      const data = (await res.json().catch(() => null)) as {
        items?: SharedTemplateItem[];
        error?: { message?: string };
      } | null;
      if (reqGen !== templatesReqGenRef.current || controller?.signal.aborted) return;
      if (!res.ok || !data || !Array.isArray(data.items)) {
        throw new Error(data?.error?.message || '读取团队报告模板失败，请稍后重试。');
      }
      setItems(data.items);
    } catch (err) {
      if (
        reqGen !== templatesReqGenRef.current ||
        controller?.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      setError(err instanceof Error ? err.message : '读取团队报告模板失败，请稍后重试。');
    } finally {
      if (reqGen === templatesReqGenRef.current) {
        templatesAbortRef.current = null;
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadTemplates();
    return () => {
      templatesAbortRef.current?.abort();
      templatesAbortRef.current = null;
      templatesReqGenRef.current += 1;
    };
  }, [loadTemplates]);

  const filteredItems = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter((item) =>
      `${item.title} ${item.category || ''} ${item.summary || ''}`.toLowerCase().includes(q),
    );
  }, [items, query]);

  const handlePublish = async (event: FormEvent) => {
    event.preventDefault();
    if (publishBusy) return;
    const title = publishTitle.trim();
    const content = publishContent.trim();
    if (!title) {
      setPublishError('请输入报告模板名称。');
      return;
    }
    if (!content) {
      setPublishError('请输入报告模板大纲与规范内容。');
      return;
    }
    setPublishBusy(true);
    setPublishError('');
    try {
      const res = await fetch(withReportsBase('/api/server/shared-templates'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          kind: 'report_template',
          title,
          category: publishCategory.trim(),
          summary: publishSummary.trim(),
          content,
        }),
      });
      const data = (await res.json().catch(() => null)) as { error?: { message?: string } } | null;
      if (!res.ok) {
        setPublishError(data?.error?.message || '发布报告模板失败，请重试。');
        return;
      }
      setPublishOpen(false);
      setPublishTitle('');
      setPublishCategory('');
      setPublishSummary('');
      setPublishContent('');
      notifyToast(`已发布报告模板「${title}」`, { tone: 'success' });
      await loadTemplates({ silent: true });
    } catch (err) {
      setPublishError(err instanceof Error ? err.message : '发布报告模板失败，请重试。');
    } finally {
      setPublishBusy(false);
    }
  };

  const handleRevoke = async () => {
    if (!revokeTarget || revokeBusy) return;
    setRevokeBusy(true);
    try {
      const res = await fetch(
        withReportsBase(`/api/server/shared-templates/${encodeURIComponent(revokeTarget.id)}`),
        {
          method: 'DELETE',
          credentials: 'same-origin',
        },
      );
      const data = (await res.json().catch(() => null)) as { error?: { message?: string } } | null;
      if (!res.ok) {
        notifyToast(data?.error?.message || '撤回模板失败，请重试。', { tone: 'error' });
        setRevokeTarget(null);
        return;
      }
      if (previewItem?.id === revokeTarget.id) setPreviewItem(null);
      notifyToast(`已撤回「${revokeTarget.title}」`, { tone: 'info' });
      setRevokeTarget(null);
      await loadTemplates({ silent: true });
    } catch (err) {
      notifyToast(err instanceof Error ? err.message : '撤回模板失败，请重试。', { tone: 'error' });
      setRevokeTarget(null);
    } finally {
      setRevokeBusy(false);
    }
  };

  return (
    <div className="rwb-rep-templates-panel" data-shared-report-templates="">
      <header className="rwb-section-head rwb-rep-templates-head">
        <div className="rwb-stack-xs">
          <h1>团队报告模板</h1>
          <p className="rwb-muted-sm">只读标准研报结构模板，供个人或外部 Harness Agent 参考生成。</p>
        </div>
        <div className="rwb-action-row">
          {items.length > 0 || query ? (
            <div className={`rwb-search-box rwb-rep-tpl-search${query ? ' has-value' : ''}`}>
              <ShellIcon name="search" />
              <input
                type="search"
                aria-label="搜索团队报告模板"
                placeholder="搜索报告模板…"
                value={query}
                onChange={(e) => setQuery(e.currentTarget.value)}
              />
            </div>
          ) : null}
          <RefreshButton
            size="sm"
            iconOnly
            label="刷新模板"
            loading={refreshing}
            disabled={loading && items.length === 0}
            onClick={() => void loadTemplates({ silent: true })}
          />
          {isAdmin ? (
            <Button
              size="sm"
              variant="primary"
              onClick={() => {
                setPublishTitle('');
                setPublishCategory('');
                setPublishSummary('');
                setPublishContent('');
                setPublishError('');
                setPublishOpen(true);
              }}
            >
              发布报告模板
            </Button>
          ) : null}
        </div>
      </header>

      {loading && items.length === 0 ? (
        <StateView variant="loading" layout="feed" title="正在读取团队报告模板…" />
      ) : error && items.length === 0 ? (
        <StateView
          variant="error"
          title="读取团队报告模板失败"
          action={
            <Button size="sm" variant="secondary" onClick={() => void loadTemplates()}>
              重试
            </Button>
          }
        >
          <p>{error}</p>
        </StateView>
      ) : filteredItems.length === 0 ? (
        <StateView
          variant="empty"
          title={query ? '没有匹配的团队报告模板' : '暂无团队报告模板'}
          action={
            query ? (
              <Button size="sm" variant="ghost" onClick={() => setQuery('')}>
                清空搜索
              </Button>
            ) : isAdmin ? (
              <Button size="sm" variant="primary" onClick={() => setPublishOpen(true)}>
                发布报告模板
              </Button>
            ) : undefined
          }
        >
          <p>
            {query
              ? '试试其他关键词。'
              : isAdmin
                ? '点击右上角「发布报告模板」向团队成员共享只读研报模板。'
                : '管理员发布共享报告模板后，可在此预览与复制使用。'}
          </p>
        </StateView>
      ) : (
        <div className="rwb-rep-templates-list">
          {filteredItems.map((tpl) => {
            const updatedText = formatSharedTemplateTime(tpl.updated_at);
            return (
              <div
                key={tpl.id}
                className="rwb-list-row rwb-report-hairline-row"
                data-shared-report-template={tpl.id}
              >
                <div className="rwb-report-directory-main">
                  <div className="rwb-report-directory-title">
                    <strong>{tpl.title}</strong>
                    <Badge size="sm" tone="neutral">只读</Badge>
                    {tpl.category ? <Badge size="sm" tone="info">{tpl.category}</Badge> : null}
                  </div>
                  <div className="rwb-report-directory-meta">
                    {tpl.summary ? <span className="rwb-muted-sm">{tpl.summary}</span> : null}
                    {tpl.published_by || updatedText ? (
                      <span className="rwb-muted-sm rwb-mono-sm">
                        {[tpl.published_by ? `发布：${tpl.published_by}` : null, updatedText]
                          .filter(Boolean)
                          .join(' · ')}
                      </span>
                    ) : null}
                  </div>
                </div>
                <div className="rwb-action-row">
                  {canCreate && onUseTemplate ? (
                    <Button size="sm" variant="primary" onClick={() => onUseTemplate(tpl)}>
                      以此创建
                    </Button>
                  ) : null}
                  <Button size="sm" variant="secondary" onClick={() => setPreviewItem(tpl)}>
                    查看模板
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => void copyText(tpl.content, '报告模板')}
                  >
                    复制模板
                  </Button>
                  {isAdmin ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="rwb-rep-tpl-revoke-btn"
                      onClick={() => setRevokeTarget(tpl)}
                    >
                      撤回
                    </Button>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <GlassModal
        title={
          previewItem ? (
            <span className="rwb-report-head-title">
              <span>{previewItem.title}</span>
              <Badge size="sm" tone="neutral">只读</Badge>
            </span>
          ) : (
            '报告模板'
          )
        }
        open={Boolean(previewItem)}
        drawer
        size="lg"
        onClose={() => setPreviewItem(null)}
        footer={
          previewItem ? (
            <div className="rwb-action-row">
              {canCreate && onUseTemplate ? (
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => {
                    const target = previewItem;
                    setPreviewItem(null);
                    onUseTemplate(target);
                  }}
                >
                  <ShellIcon name="plus" />
                  <span>以此创建</span>
                </Button>
              ) : null}
              <Button
                size="sm"
                variant={canCreate && onUseTemplate ? 'secondary' : 'primary'}
                onClick={() => void copyText(previewItem.content, '报告模板')}
              >
                <ShellIcon name="copy" />
                <span>复制模板</span>
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setPreviewItem(null)}>
                关闭
              </Button>
            </div>
          ) : null
        }
      >
        {previewItem ? (
          <div className="rwb-stack-md">
            <div className="rwb-muted-sm">
              {[
                previewItem.category || null,
                previewItem.published_by ? `发布人：${previewItem.published_by}` : null,
                formatSharedTemplateTime(previewItem.updated_at) || null,
              ]
                .filter(Boolean)
                .join(' · ')}
            </div>
            {previewItem.summary ? <p className="rwb-muted-sm">{previewItem.summary}</p> : null}
            <div className="rwb-rep-tpl-markdown">
              <SafeMarkdown content={previewItem.content} />
            </div>
          </div>
        ) : null}
      </GlassModal>

      <GlassModal
        title="发布团队报告模板"
        open={publishOpen}
        size="md"
        onClose={() => {
          if (!publishBusy) {
            setPublishOpen(false);
            setPublishError('');
          }
        }}
        footer={
          <div className="rwb-action-row">
            <Button
              size="sm"
              variant="ghost"
              disabled={publishBusy}
              onClick={() => {
                setPublishOpen(false);
                setPublishError('');
              }}
            >
              取消
            </Button>
            <Button
              type="submit"
              form="rwb-rep-tpl-publish-form"
              size="sm"
              variant="primary"
              pending={publishBusy}
            >
              发布模板
            </Button>
          </div>
        }
      >
        <form id="rwb-rep-tpl-publish-form" className="rwb-stack-sm" onSubmit={handlePublish}>
          {publishError ? <StatusBanner tone="danger">{publishError}</StatusBanner> : null}
          <Field label="模板名称" required>
            {(attrs) => (
              <input
                {...attrs}
                className="rwb-input"
                type="text"
                maxLength={120}
                placeholder="例如：行业周报标准大纲"
                value={publishTitle}
                onChange={(e) => setPublishTitle(e.currentTarget.value)}
              />
            )}
          </Field>
          <Field label="分类">
            {(attrs) => (
              <input
                {...attrs}
                className="rwb-input"
                type="text"
                maxLength={40}
                placeholder="例如：行业周报 / 策略月报 / 财报点评"
                value={publishCategory}
                onChange={(e) => setPublishCategory(e.currentTarget.value)}
              />
            )}
          </Field>
          <Field label="摘要说明">
            {(attrs) => (
              <input
                {...attrs}
                className="rwb-input"
                type="text"
                maxLength={240}
                placeholder="一句话概括模板用途与适用周期"
                value={publishSummary}
                onChange={(e) => setPublishSummary(e.currentTarget.value)}
              />
            )}
          </Field>
          <Field label="模板内容 (Markdown)" required>
            {(attrs) => (
              <textarea
                {...attrs}
                className="rwb-textarea"
                rows={8}
                placeholder="输入研报章节结构、数据口径要求与交付清单（Markdown）"
                value={publishContent}
                onChange={(e) => setPublishContent(e.currentTarget.value)}
              />
            )}
          </Field>
        </form>
      </GlassModal>

      <GlassModal
        title="确认撤回报告模板"
        open={Boolean(revokeTarget)}
        size="sm"
        onClose={() => {
          if (!revokeBusy) setRevokeTarget(null);
        }}
        footer={
          <div className="rwb-action-row">
            <Button
              size="sm"
              variant="ghost"
              disabled={revokeBusy}
              onClick={() => setRevokeTarget(null)}
            >
              取消
            </Button>
            <Button
              size="sm"
              variant="danger"
              pending={revokeBusy}
              onClick={() => void handleRevoke()}
            >
              确认撤回
            </Button>
          </div>
        }
      >
        <p className="rwb-muted-sm">
          确定撤回报告模板「{revokeTarget?.title ?? ''}」？撤回后成员将无法继续在团队模板库查看。
        </p>
      </GlassModal>
    </div>
  );
}

type LocalMountStatus = 'loading' | 'mounted' | 'unmounted' | 'offline' | 'error';

interface LocalReportsErrorState {
  status: number;
  code: string;
  title: string;
  message: string;
}

function formatLocalReportBytes(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function resolveLocalExt(entry: LocalReportEntry): string {
  const raw = (entry.ext || '').trim().toLowerCase();
  if (raw) return raw.startsWith('.') ? raw : `.${raw}`;
  const idx = entry.name.lastIndexOf('.');
  return idx > 0 ? entry.name.slice(idx).toLowerCase() : '';
}

function resolveLocalExtBadge(entry: LocalReportEntry): string {
  const ext = resolveLocalExt(entry);
  if (ext === '.md' || ext === '.markdown') return 'MD';
  if (ext === '.pdf') return 'PDF';
  if (ext === '.txt') return 'TXT';
  return ext ? ext.slice(1).toUpperCase() : 'FILE';
}

function mapLocalReportsError(
  status: number,
  code: string,
  message?: string,
): LocalReportsErrorState {
  if (status === 409 || code === 'local_data_bridge_offline') {
    return {
      status: 409,
      code: 'local_data_bridge_offline',
      title: '本机桥接离线',
      message: message || '本机桥接尚未在线，请先在终端启动桥接后再刷新。',
    };
  }
  if (code === 'reports_dir_not_mounted') {
    return {
      status: 400,
      code: 'reports_dir_not_mounted',
      title: '未挂载本机研报目录',
      message: message || '请在启动桥接时传入 --reports-dir 参数指定只读研报目录。',
    };
  }
  if (code === 'unsupported_extension') {
    return {
      status: 400,
      code: 'unsupported_extension',
      title: '不支持的文件格式',
      message: message || '仅支持预览 .md、.markdown、.pdf 与 .txt 文件。',
    };
  }
  if (status === 403 || code === 'path_outside_mount') {
    return {
      status: 403,
      code: 'path_outside_mount',
      title: '访问被拒绝 (403)',
      message: message || '不允许访问挂载目录之外的路径或越界符号链接。',
    };
  }
  if (status === 404 || code === 'file_not_found') {
    return {
      status: 404,
      code: 'file_not_found',
      title: '文件或目录不存在 (404)',
      message: message || '目标路径不存在或已被移除，请刷新目录。',
    };
  }
  if (status === 413 || code === 'file_too_large') {
    return {
      status: 413,
      code: 'file_too_large',
      title: '文件超出预览限制 (413)',
      message: message || 'Markdown / 文本上限 2 MB，PDF 上限 15 MB。',
    };
  }
  return {
    status,
    code: code || 'unknown',
    title: '读取失败',
    message: message || '读取本机研报失败，请稍后重试。',
  };
}

function LocalReportsSection({ onPublishedToTeam }: { onPublishedToTeam?: () => void }) {
  const [mountStatus, setMountStatus] = useState<LocalMountStatus>('loading');
  const [refreshing, setRefreshing] = useState(false);
  const [rootName, setRootName] = useState('');
  const [subpath, setSubpath] = useState('');
  const [executedDeviceName, setExecutedDeviceName] = useState('');
  const [mountedDevices, setMountedDevices] = useState<
    Array<{ client_id: string; device_name: string; reports_root_name?: string | null }>
  >([]);
  const [selectedClientId, setSelectedClientId] = useState('');
  const [entries, setEntries] = useState<LocalReportEntry[]>([]);
  const [listError, setListError] = useState<LocalReportsErrorState | null>(null);
  const [selectedEntry, setSelectedEntry] = useState<LocalReportEntry | null>(null);
  const [fileLoading, setFileLoading] = useState(false);
  const [fileData, setFileData] = useState<LocalReportFileResponse | null>(null);
  const [fileError, setFileError] = useState<LocalReportsErrorState | null>(null);
  const [shareOpen, setShareOpen] = useState(false);
  const [shareTitle, setShareTitle] = useState('');
  const [shareSymbols, setShareSymbols] = useState('');
  const [shareSummary, setShareSummary] = useState('');
  const [shareBusy, setShareBusy] = useState(false);
  const [shareError, setShareError] = useState('');
  const listReqRef = useRef(0);
  const listAbortRef = useRef<AbortController | null>(null);
  const fileReqRef = useRef(0);
  const fileAbortRef = useRef<AbortController | null>(null);

  const openShareModal = (entry: LocalReportEntry) => {
    const stem = entry.name.replace(/\.[^.]+$/, '');
    setShareTitle(stem || entry.name);
    setShareSymbols('');
    setShareSummary('');
    setShareError('');
    setShareOpen(true);
  };

  const handleShareSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!selectedEntry || shareBusy) return;
    const title = shareTitle.trim();
    if (!title) {
      setShareError('请输入研报标题。');
      return;
    }
    setShareBusy(true);
    setShareError('');
    try {
      const symbols = shareSymbols
        .split(/[\s,，;；]+/)
        .map((s) => s.trim().toUpperCase())
        .filter(Boolean);
      const res = await fetch(withReportsBase('/api/server/team-reports'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title,
          summary: shareSummary.trim(),
          symbols,
          local_rel_path: selectedEntry.rel_path,
        }),
      });
      const body = (await res.json().catch(() => null)) as {
        error?: { message?: string; code?: string };
      } | null;
      if (!res.ok) {
        setShareError(body?.error?.message || body?.error?.code || '发布到团队失败，请重试。');
        return;
      }
      setShareOpen(false);
      notifyToast(`已发布「${title}」到团队研报`, { tone: 'success' });
      onPublishedToTeam?.();
    } catch (err) {
      setShareError(err instanceof Error ? err.message : '发布到团队失败，请重试。');
    } finally {
      setShareBusy(false);
    }
  };

  const publicOrigin =
    typeof window !== 'undefined' && window.location?.origin
      ? `${window.location.origin}${readReportsBasePath()}`
      : 'http://127.0.0.1:18088';
  const startupCommand = `python scripts/rwb_data_bridge.py --url ${publicOrigin} --reports-dir ~/Documents/Reports`;

  const loadDirectory = useCallback(
    async (
      nextSubpath: string,
      { silent = false, clientIdOverride }: { silent?: boolean; clientIdOverride?: string } = {},
    ) => {
      if (typeof fetch !== 'function') {
        setMountStatus('offline');
        return;
      }
      listAbortRef.current?.abort();
      const controller = typeof AbortController === 'function' ? new AbortController() : null;
      listAbortRef.current = controller;
      const reqId = ++listReqRef.current;
      if (silent) setRefreshing(true);
      else setMountStatus((prev) => (prev === 'mounted' && entries.length > 0 ? prev : 'loading'));
      setListError(null);

      try {
        const effectiveClientId =
          clientIdOverride !== undefined ? clientIdOverride : selectedClientId;
        const params = new URLSearchParams();
        if (nextSubpath) params.set('subpath', nextSubpath);
        if (effectiveClientId) params.set('client_id', effectiveClientId);
        const qs = params.toString() ? `?${params.toString()}` : '';
        const res = await fetch(withReportsBase(`/api/server/local-reports${qs}`), {
          credentials: 'same-origin',
          cache: 'no-store',
          ...(controller ? { signal: controller.signal } : {}),
        });
        const body = (await res.json().catch(() => null)) as
          | (LocalReportsListResponse & {
              executed_by?: { client_id?: string; device_name?: string; device_role?: string };
              error?: { code?: string; message?: string };
            })
          | null;
        if (reqId !== listReqRef.current || controller?.signal.aborted) return;

        if (!res.ok) {
          const errCode = body?.error?.code || '';
          const mapped = mapLocalReportsError(res.status, errCode, body?.error?.message);
          if (mapped.code === 'local_data_bridge_offline' || errCode === 'bridge_device_offline') {
            setMountStatus('offline');
            setEntries([]);
            setListError(null);
            return;
          }
          if (mapped.code === 'reports_dir_not_mounted') {
            setMountStatus('unmounted');
            setEntries([]);
            setListError(null);
            return;
          }
          setMountStatus('error');
          setListError(mapped);
          return;
        }

        if (!body || body.mounted === false) {
          setMountStatus('unmounted');
          setRootName(body?.root_name || '');
          setExecutedDeviceName('');
          setEntries([]);
          return;
        }

        setMountStatus('mounted');
        setRootName(body.root_name || '本机研报');
        setExecutedDeviceName(body.executed_by?.device_name || body.executed_by?.client_id || '');
        setSubpath(typeof body.subpath === 'string' ? body.subpath : nextSubpath);
        setEntries(Array.isArray(body.entries) ? body.entries : []);
      } catch (err) {
        if (
          reqId !== listReqRef.current ||
          controller?.signal.aborted ||
          (err instanceof Error && err.name === 'AbortError')
        ) {
          return;
        }
        setMountStatus('error');
        setListError(mapLocalReportsError(500, 'network_error', '网络请求失败，请检查服务连接。'));
      } finally {
        if (reqId === listReqRef.current) {
          listAbortRef.current = null;
          setRefreshing(false);
        }
      }
    },
    [entries.length, selectedClientId],
  );

  const loadMountedDevices = useCallback(async (signal?: AbortSignal) => {
    if (typeof fetch !== 'function') return;
    try {
      const res = await fetch(withReportsBase('/api/server/data-bridge/status'), {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(signal ? { signal } : {}),
      });
      if (!res.ok || signal?.aborted) return;
      const data = await res.json();
      if (signal?.aborted) return;
      const devs = Array.isArray(data?.devices) ? data.devices : [];
      const mounted = devs
        .filter((d: { reports_mounted?: boolean; client_id?: string }) => d?.reports_mounted && d?.client_id)
        .map(
          (d: {
            client_id: string;
            device_name?: string;
            reports_root_name?: string | null;
          }) => ({
            client_id: d.client_id,
            device_name: d.device_name || d.client_id,
            reports_root_name: d.reports_root_name,
          }),
        );
      setMountedDevices(mounted);
    } catch {
      // Ignore abort / network errors on auxiliary device list fetch.
    }
  }, []);

  useEffect(() => {
    void loadDirectory('');
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    void loadMountedDevices(controller?.signal);
    return () => {
      controller?.abort();
      listAbortRef.current?.abort();
      listAbortRef.current = null;
      listReqRef.current += 1;
      fileAbortRef.current?.abort();
      fileAbortRef.current = null;
      fileReqRef.current += 1;
    };
  }, []);

  const openFile = useCallback(async (entry: LocalReportEntry) => {
    fileAbortRef.current?.abort();
    fileAbortRef.current = null;
    setSelectedEntry(entry);
    setFileError(null);
    setFileData(null);
    const ext = resolveLocalExt(entry);
    if (ext === '.pdf') {
      if (typeof entry.size === 'number' && entry.size > 15 * 1024 * 1024) {
        setFileError(mapLocalReportsError(413, 'file_too_large'));
      }
      fileReqRef.current += 1;
      setFileLoading(false);
      return;
    }

    if (typeof fetch !== 'function') return;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    fileAbortRef.current = controller;
    const reqId = ++fileReqRef.current;
    setFileLoading(true);
    try {
      const fileParams = new URLSearchParams({ path: entry.rel_path });
      if (selectedClientId) fileParams.set('client_id', selectedClientId);
      const res = await fetch(
        withReportsBase(`/api/server/local-reports/file?${fileParams.toString()}`),
        {
          credentials: 'same-origin',
          cache: 'no-store',
          ...(controller ? { signal: controller.signal } : {}),
        },
      );
      const body = (await res.json().catch(() => null)) as
        | (LocalReportFileResponse & { error?: { code?: string; message?: string } })
        | null;
      if (reqId !== fileReqRef.current || controller?.signal.aborted) return;

      if (!res.ok) {
        const mapped = mapLocalReportsError(
          res.status,
          body?.error?.code || '',
          body?.error?.message,
        );
        if (mapped.code === 'local_data_bridge_offline') {
          setMountStatus('offline');
        }
        setFileError(mapped);
        return;
      }

      if (body) {
        setFileData(body);
      }
    } catch (err) {
      if (
        reqId !== fileReqRef.current ||
        controller?.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      setFileError(mapLocalReportsError(500, 'network_error', '读取研报文件失败，请重试。'));
    } finally {
      if (reqId === fileReqRef.current) {
        fileAbortRef.current = null;
        setFileLoading(false);
      }
    }
  }, [selectedClientId]);

  const handleSelectEntry = (entry: LocalReportEntry) => {
    if (entry.kind === 'dir') {
      setSelectedEntry(null);
      setFileData(null);
      setFileError(null);
      void loadDirectory(entry.rel_path, { silent: true });
      return;
    }
    void openFile(entry);
  };

  const segments = useMemo(
    () => (subpath ? subpath.split('/').filter(Boolean) : []),
    [subpath],
  );

  const selectedIsPdf = selectedEntry ? resolveLocalExt(selectedEntry) === '.pdf' : false;
  const pdfRawUrl = selectedEntry
    ? sanitizeHref(
        withReportsBase(
          `/api/server/local-reports/file?path=${encodeURIComponent(selectedEntry.rel_path)}&raw=1${selectedClientId ? `&client_id=${encodeURIComponent(selectedClientId)}` : ''}`,
        ),
      )
    : '';

  const statusText =
    mountStatus === 'mounted'
      ? `已挂载 ${rootName || '本机研报'}${executedDeviceName ? ` · 来自 ${executedDeviceName}` : ''} · 只读`
      : mountStatus === 'unmounted'
        ? '未挂载目录'
        : mountStatus === 'offline'
          ? '本机桥接离线'
          : mountStatus === 'error'
            ? '目录读取异常'
            : '正在检测本机研报目录…';

  return (
    <div className="rwb-rep-local" data-local-reports-workspace="">
      <div className="rwb-rep-local-strip" role="status">
        <div className="rwb-rep-local-status">
          <span
            className={`rwb-rep-local-dot${mountStatus === 'mounted' ? ' is-online' : ''}`}
            aria-hidden="true"
          />
          <span className="rwb-rep-local-status-text">{statusText}</span>
        </div>
        <div className="rwb-action-row">
          {mountedDevices.length > 1 ? (
            <Select
              aria-label="选择研报来源设备"
              value={selectedClientId}
              onChange={(e) => {
                const nextCid = e.currentTarget.value;
                setSelectedClientId(nextCid);
                setSelectedEntry(null);
                setFileData(null);
                void loadDirectory('', { clientIdOverride: nextCid });
              }}
            >
              <option value="">自动选择设备</option>
              {mountedDevices.map((dev) => (
                <option key={dev.client_id} value={dev.client_id}>
                  {dev.device_name}
                  {dev.reports_root_name ? ` (${dev.reports_root_name})` : ''}
                </option>
              ))}
            </Select>
          ) : null}
          <RefreshButton
            size="sm"
            iconOnly
            label="刷新目录"
            loading={refreshing}
            onClick={() => {
              void loadMountedDevices();
              void loadDirectory(subpath, { silent: entries.length > 0 });
            }}
          />
        </div>
      </div>

      {mountStatus === 'offline' || mountStatus === 'unmounted' ? (
        <div className="rwb-rep-local-cmd-strip">
          <code className="rwb-rep-local-cmd" data-tooltip={startupCommand}>
            {startupCommand}
          </code>
          <Button
            size="sm"
            variant="secondary"
            data-local-reports-copy-cmd=""
            onClick={() => void copyText(startupCommand, '桥接启动命令')}
          >
            <ShellIcon name="copy" />
            <span>复制命令</span>
          </Button>
        </div>
      ) : null}

      {mountStatus === 'loading' && entries.length === 0 ? (
        <StateView variant="loading" layout="split" title="正在读取本机研报目录…" />
      ) : mountStatus === 'error' && listError ? (
        <StateView
          variant="error"
          title={listError.title}
          action={
            <div className="rwb-action-row">
              {subpath ? (
                <Button size="sm" variant="secondary" onClick={() => void loadDirectory('')}>
                  返回根目录
                </Button>
              ) : null}
              <Button size="sm" variant="secondary" onClick={() => void loadDirectory(subpath)}>
                重试
              </Button>
            </div>
          }
        >
          <p>{listError.message}</p>
        </StateView>
      ) : mountStatus === 'offline' || mountStatus === 'unmounted' ? (
        <StateView
          variant="empty"
          title={mountStatus === 'offline' ? '本机桥接未在线' : '未挂载本机研报目录'}
          action={
            <RefreshButton
              size="sm"
              label="重新检测"
              loading={refreshing}
              onClick={() => void loadDirectory(subpath)}
            />
          }
        >
          <p>
            {mountStatus === 'offline'
              ? '运行上方命令连接本机桥接后，即可在网页直接只读预览本机研报。'
              : '请使用 --reports-dir 指定一个本机研报文件夹后重启桥接。'}
          </p>
        </StateView>
      ) : (
        <>
          <nav className="rwb-rep-local-crumb" aria-label="研报目录路径">
            <button
              type="button"
              className="rwb-rep-local-crumb-btn"
              disabled={!subpath}
              onClick={() => void loadDirectory('', { silent: true })}
            >
              根目录
            </button>
            {segments.map((seg, idx) => {
              const targetPath = segments.slice(0, idx + 1).join('/');
              const isCurrent = idx === segments.length - 1;
              return (
                <span key={targetPath} className="rwb-rep-local-crumb-seg">
                  <span className="rwb-rep-local-crumb-sep" aria-hidden="true">
                    /
                  </span>
                  <button
                    type="button"
                    className="rwb-rep-local-crumb-btn"
                    aria-current={isCurrent ? 'page' : undefined}
                    disabled={isCurrent}
                    onClick={() => void loadDirectory(targetPath, { silent: true })}
                  >
                    {seg}
                  </button>
                </span>
              );
            })}
          </nav>

          <div className="rwb-rep-local-split">
            <aside className="rwb-rep-local-list" aria-label="本机研报文件列表">
              {entries.length === 0 ? (
                <StateView
                  variant="empty"
                  title="当前目录暂无可预览文件"
                  action={
                    subpath ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => {
                          const parent = segments.slice(0, -1).join('/');
                          void loadDirectory(parent, { silent: true });
                        }}
                      >
                        返回上级
                      </Button>
                    ) : undefined
                  }
                />
              ) : (
                <ul className="rwb-rep-local-entries">
                  {entries.map((entry) => {
                    const isSelected = selectedEntry?.rel_path === entry.rel_path;
                    const badgeText = entry.kind === 'file' ? resolveLocalExtBadge(entry) : '';
                    return (
                      <li key={entry.rel_path}>
                        <button
                          type="button"
                          className={`rwb-rep-local-entry${isSelected ? ' is-selected' : ''}`}
                          data-local-report-entry={entry.rel_path}
                          onClick={() => handleSelectEntry(entry)}
                        >
                          <span className="rwb-rep-local-entry-main">
                            <ShellIcon name={entry.kind === 'dir' ? 'folder' : 'document'} />
                            <span className="rwb-rep-local-name" data-tooltip={entry.name}>
                              {entry.name}
                            </span>
                          </span>
                          <span className="rwb-rep-local-entry-meta">
                            {entry.kind === 'dir' ? (
                              <ShellIcon name="chevronRight" />
                            ) : (
                              <>
                                <span className="rwb-rep-local-size rwb-mono-num">
                                  {formatLocalReportBytes(entry.size)}
                                </span>
                                <Badge size="sm" tone={badgeText === 'PDF' ? 'info' : 'neutral'}>
                                  {badgeText}
                                </Badge>
                              </>
                            )}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </aside>

            <div className="rwb-rep-local-preview">
              {!selectedEntry ? (
                <StateView variant="empty" title="选择左侧文件开始预览">
                  <p>支持只读预览 .md、.markdown、.pdf 与 .txt 研报。</p>
                </StateView>
              ) : fileError ? (
                <StateView
                  variant="error"
                  title={fileError.title}
                  action={
                    <Button size="sm" variant="secondary" onClick={() => void openFile(selectedEntry)}>
                      重试
                    </Button>
                  }
                >
                  <p>{fileError.message}</p>
                </StateView>
              ) : selectedIsPdf ? (
                <div className="rwb-rep-local-preview-doc">
                  <div className="rwb-rep-local-preview-head">
                    <strong className="rwb-rep-local-preview-name" data-tooltip={selectedEntry.rel_path}>
                      {selectedEntry.name}
                    </strong>
                    <div className="rwb-action-row">
                      <span className="rwb-muted-sm rwb-mono-num">
                        {formatLocalReportBytes(selectedEntry.size)}
                      </span>
                      {pdfRawUrl ? (
                        <a
                          className="rwb-button"
                          data-size="sm"
                          data-variant="secondary"
                          href={pdfRawUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          新窗口打开
                        </a>
                      ) : null}
                      <Button
                        size="sm"
                        variant="primary"
                        data-publish-local-report=""
                        onClick={() => openShareModal(selectedEntry)}
                      >
                        发布到团队
                      </Button>
                    </div>
                  </div>
                  {pdfRawUrl ? (
                    <iframe
                      className="rwb-rep-local-pdf"
                      title={selectedEntry.name}
                      src={pdfRawUrl}
                    />
                  ) : (
                    <StateView variant="error" title="无法构建 PDF 预览地址" />
                  )}
                </div>
              ) : fileLoading ? (
                <StateView variant="loading" layout="detail" title="正在读取研报内容…" />
              ) : fileData ? (
                <div className="rwb-rep-local-preview-doc">
                  <div className="rwb-rep-local-preview-head">
                    <strong className="rwb-rep-local-preview-name" data-tooltip={fileData.rel_path}>
                      {fileData.name}
                    </strong>
                    <div className="rwb-action-row">
                      <span className="rwb-muted-sm rwb-mono-num">
                        {formatLocalReportBytes(fileData.size)}
                      </span>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => void copyText(fileData.content || '', '研报正文')}
                      >
                        <ShellIcon name="copy" />
                        <span>复制正文</span>
                      </Button>
                      <Button
                        size="sm"
                        variant="primary"
                        data-publish-local-report=""
                        onClick={() => openShareModal(selectedEntry)}
                      >
                        发布到团队
                      </Button>
                    </div>
                  </div>
                  <div className="rwb-rep-local-markdown">
                    <SafeMarkdown content={fileData.content || ''} />
                  </div>
                </div>
              ) : (
                <StateView variant="empty" title="未加载文件内容" />
              )}
            </div>
          </div>
        </>
      )}

      <GlassModal
        title="发布到团队研报"
        open={shareOpen}
        size="sm"
        onClose={() => {
          if (!shareBusy) setShareOpen(false);
        }}
        footer={
          <div className="rwb-action-row">
            <Button size="sm" variant="ghost" disabled={shareBusy} onClick={() => setShareOpen(false)}>
              取消
            </Button>
            <Button
              type="submit"
              form="rwb-local-report-share-form"
              size="sm"
              variant="primary"
              pending={shareBusy}
            >
              确认发布
            </Button>
          </div>
        }
      >
        <form id="rwb-local-report-share-form" className="rwb-stack-sm" onSubmit={handleShareSubmit}>
          <p className="rwb-muted-sm">
            默认仅留本机；确认后仅上传当前文件只读快照至团队研报，作者或管理员随时可撤回。
          </p>
          {shareError ? <StatusBanner tone="danger">{shareError}</StatusBanner> : null}
          <Field label="研报标题" required>
            {(attrs) => (
              <input
                {...attrs}
                className="rwb-input"
                type="text"
                maxLength={140}
                value={shareTitle}
                onChange={(e) => setShareTitle(e.currentTarget.value)}
              />
            )}
          </Field>
          <Field label="关联标的（可选）">
            {(attrs) => (
              <input
                {...attrs}
                className="rwb-input"
                type="text"
                placeholder="例如：600519.SH, 000858.SZ"
                value={shareSymbols}
                onChange={(e) => setShareSymbols(e.currentTarget.value)}
              />
            )}
          </Field>
          <Field label="一句话结论（可选）">
            {(attrs) => (
              <input
                {...attrs}
                className="rwb-input"
                type="text"
                maxLength={300}
                placeholder="核心观点或适用周期"
                value={shareSummary}
                onChange={(e) => setShareSummary(e.currentTarget.value)}
              />
            )}
          </Field>
        </form>
      </GlassModal>
    </div>
  );
}

function TeamReportsSection({
  isAdmin,
  currentUserId,
  currentUsername,
}: {
  isAdmin: boolean;
  currentUserId?: string;
  currentUsername?: string;
}) {
  const [items, setItems] = useState<TeamReportItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState<TeamReportItem | null>(null);
  const [detail, setDetail] = useState<TeamReportDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');
  const [composeOpen, setComposeOpen] = useState(false);
  const [composeTitle, setComposeTitle] = useState('');
  const [composeSymbols, setComposeSymbols] = useState('');
  const [composeSummary, setComposeSummary] = useState('');
  const [composeContent, setComposeContent] = useState('');
  const [composeBusy, setComposeBusy] = useState(false);
  const [composeError, setComposeError] = useState('');
  const [revokeTarget, setRevokeTarget] = useState<TeamReportItem | null>(null);
  const [revokeBusy, setRevokeBusy] = useState(false);
  const listAbortRef = useRef<AbortController | null>(null);
  const listGenRef = useRef(0);
  const detailAbortRef = useRef<AbortController | null>(null);
  const detailGenRef = useRef(0);

  const loadReports = useCallback(async ({ silent = false }: { silent?: boolean } = {}) => {
    if (typeof fetch !== 'function') {
      setLoading(false);
      return;
    }
    listAbortRef.current?.abort();
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    listAbortRef.current = controller;
    const gen = ++listGenRef.current;
    if (silent) setRefreshing(true);
    else setLoading(true);
    setError('');
    try {
      const res = await fetch(withReportsBase('/api/server/team-reports'), {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(controller ? { signal: controller.signal } : {}),
      });
      const data = (await res.json().catch(() => null)) as {
        items?: TeamReportItem[];
        error?: { message?: string };
      } | null;
      if (gen !== listGenRef.current || controller?.signal.aborted) return;
      if (!res.ok || !data || !Array.isArray(data.items)) {
        throw new Error(data?.error?.message || '读取团队研报失败，请稍后重试。');
      }
      setItems(data.items);
    } catch (err) {
      if (
        gen !== listGenRef.current ||
        controller?.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      setError(err instanceof Error ? err.message : '读取团队研报失败，请稍后重试。');
    } finally {
      if (gen === listGenRef.current) {
        listAbortRef.current = null;
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadReports();
    return () => {
      listAbortRef.current?.abort();
      detailAbortRef.current?.abort();
      listGenRef.current += 1;
      detailGenRef.current += 1;
    };
  }, [loadReports]);

  const openReport = useCallback(async (item: TeamReportItem) => {
    detailAbortRef.current?.abort();
    detailAbortRef.current = null;
    setSelected(item);
    setDetailError('');
    setDetail(null);
    if (item.kind === 'pdf') {
      detailGenRef.current += 1;
      setDetailLoading(false);
      return;
    }
    if (typeof fetch !== 'function') return;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    detailAbortRef.current = controller;
    const gen = ++detailGenRef.current;
    setDetailLoading(true);
    try {
      const res = await fetch(
        withReportsBase(`/api/server/team-reports/${encodeURIComponent(item.id)}`),
        {
          credentials: 'same-origin',
          cache: 'no-store',
          ...(controller ? { signal: controller.signal } : {}),
        },
      );
      const data = (await res.json().catch(() => null)) as
        | (TeamReportDetailResponse & { error?: { message?: string } })
        | null;
      if (gen !== detailGenRef.current || controller?.signal.aborted) return;
      if (!res.ok || !data) {
        throw new Error(data?.error?.message || '读取研报内容失败。');
      }
      setDetail(data);
    } catch (err) {
      if (
        gen !== detailGenRef.current ||
        controller?.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      setDetailError(err instanceof Error ? err.message : '读取研报内容失败。');
    } finally {
      if (gen === detailGenRef.current) {
        detailAbortRef.current = null;
        setDetailLoading(false);
      }
    }
  }, []);

  const filteredItems = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter((item) =>
      `${item.title} ${item.summary || ''} ${item.author_username || ''} ${(item.symbols || []).join(' ')}`
        .toLowerCase()
        .includes(q),
    );
  }, [items, query]);

  const canRevoke = (item: TeamReportItem) =>
    isAdmin ||
    (Boolean(currentUserId) && item.author_id === currentUserId) ||
    (Boolean(currentUsername) && item.author_username === currentUsername);

  const handleCompose = async (event: FormEvent) => {
    event.preventDefault();
    if (composeBusy) return;
    const title = composeTitle.trim();
    const content = composeContent.trim();
    if (!title || !content) {
      setComposeError('请填写研报标题与 Markdown 正文。');
      return;
    }
    setComposeBusy(true);
    setComposeError('');
    try {
      const symbols = composeSymbols
        .split(/[\s,，;；]+/)
        .map((s) => s.trim().toUpperCase())
        .filter(Boolean);
      const res = await fetch(withReportsBase('/api/server/team-reports'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title,
          summary: composeSummary.trim(),
          symbols,
          kind: 'markdown',
          filename: `${title}.md`,
          content,
        }),
      });
      const data = (await res.json().catch(() => null)) as {
        item?: TeamReportItem;
        error?: { message?: string };
      } | null;
      if (!res.ok) {
        setComposeError(data?.error?.message || '投稿失败，请重试。');
        return;
      }
      setComposeOpen(false);
      setComposeTitle('');
      setComposeSymbols('');
      setComposeSummary('');
      setComposeContent('');
      notifyToast(`已发布「${title}」到团队研报`, { tone: 'success' });
      await loadReports({ silent: true });
      if (data?.item) void openReport(data.item);
    } catch (err) {
      setComposeError(err instanceof Error ? err.message : '投稿失败，请重试。');
    } finally {
      setComposeBusy(false);
    }
  };

  const handleRevoke = async () => {
    if (!revokeTarget || revokeBusy) return;
    setRevokeBusy(true);
    try {
      const res = await fetch(
        withReportsBase(`/api/server/team-reports/${encodeURIComponent(revokeTarget.id)}`),
        {
          method: 'DELETE',
          credentials: 'same-origin',
        },
      );
      const data = (await res.json().catch(() => null)) as { error?: { message?: string } } | null;
      if (!res.ok) {
        notifyToast(data?.error?.message || '撤回失败，请重试。', { tone: 'error' });
        setRevokeTarget(null);
        return;
      }
      if (selected?.id === revokeTarget.id) {
        setSelected(null);
        setDetail(null);
      }
      notifyToast(`已撤回「${revokeTarget.title}」`, { tone: 'info' });
      setRevokeTarget(null);
      await loadReports({ silent: true });
    } catch (err) {
      notifyToast(err instanceof Error ? err.message : '撤回失败，请重试。', { tone: 'error' });
      setRevokeTarget(null);
    } finally {
      setRevokeBusy(false);
    }
  };

  const pdfInlineUrl =
    selected && selected.kind === 'pdf'
      ? sanitizeHref(withReportsBase(`/api/server/team-reports/${encodeURIComponent(selected.id)}?raw=1`))
      : '';
  const downloadUrl = selected
    ? sanitizeHref(
        withReportsBase(
          `/api/server/team-reports/${encodeURIComponent(selected.id)}?raw=1&download=1`,
        ),
      )
    : '';

  return (
    <div className="rwb-rep-local" data-team-reports-workspace="">
      <div className="rwb-rep-local-strip">
        <div className="rwb-action-row">
          <div className={`rwb-search-box rwb-rep-tpl-search${query ? ' has-value' : ''}`}>
            <ShellIcon name="search" />
            <input
              type="search"
              aria-label="搜索团队研报"
              placeholder="搜索标题、标的或作者…"
              value={query}
              onChange={(e) => setQuery(e.currentTarget.value)}
            />
          </div>
          <span className="rwb-muted-sm">共 {filteredItems.length} 份只读研报</span>
        </div>
        <div className="rwb-action-row">
          <RefreshButton
            size="sm"
            iconOnly
            label="刷新团队研报"
            loading={refreshing}
            onClick={() => void loadReports({ silent: items.length > 0 })}
          />
          <Button
            size="sm"
            variant="primary"
            data-compose-team-report=""
            onClick={() => {
              setComposeError('');
              setComposeOpen(true);
            }}
          >
            投稿研报
          </Button>
        </div>
      </div>

      {loading && items.length === 0 ? (
        <StateView variant="loading" layout="split" title="正在读取团队研报…" />
      ) : error && items.length === 0 ? (
        <StateView
          variant="error"
          title="读取团队研报失败"
          action={
            <Button size="sm" variant="secondary" onClick={() => void loadReports()}>
              重试
            </Button>
          }
        >
          <p>{error}</p>
        </StateView>
      ) : filteredItems.length === 0 ? (
        <StateView
          variant="empty"
          title={query ? '没有匹配的团队研报' : '暂无团队研报'}
          action={
            query ? (
              <Button size="sm" variant="ghost" onClick={() => setQuery('')}>
                清空搜索
              </Button>
            ) : (
              <Button size="sm" variant="primary" onClick={() => setComposeOpen(true)}>
                投稿研报
              </Button>
            )
          }
        >
          <p>
            {query
              ? '试试换一个标题、代码或作者关键词。'
              : '可在「本机研报目录」选中任意研报点「发布到团队」，或直接投稿 Markdown 研报。'}
          </p>
        </StateView>
      ) : (
        <div className="rwb-rep-local-split">
          <aside className="rwb-rep-local-list" aria-label="团队研报列表">
            <ul className="rwb-rep-local-entries">
              {filteredItems.map((item) => {
                const isSelected = selected?.id === item.id;
                const timeText = formatSharedTemplateTime(item.published_at);
                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      className={`rwb-rep-local-entry${isSelected ? ' is-selected' : ''}`}
                      data-team-report-item={item.id}
                      onClick={() => void openReport(item)}
                    >
                      <span className="rwb-rep-local-entry-main">
                        <ShellIcon name="document" />
                        <span className="rwb-rep-local-name" data-tooltip={item.title}>
                          {item.title}
                        </span>
                      </span>
                      <span className="rwb-rep-local-entry-meta">
                        <span className="rwb-muted-sm">
                          {[item.author_username, timeText].filter(Boolean).join(' · ')}
                        </span>
                        <Badge size="sm" tone={item.kind === 'pdf' ? 'info' : 'neutral'}>
                          {item.kind === 'pdf' ? 'PDF' : 'MD'}
                        </Badge>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </aside>

          <div className="rwb-rep-local-preview">
            {!selected ? (
              <StateView variant="empty" title="选择左侧研报开始阅读">
                <p>团队研报均为只读快照；支持按标的筛选、在线阅读与下载原件。</p>
              </StateView>
            ) : (
              <div className="rwb-rep-local-preview-doc">
                <div className="rwb-rep-local-preview-head">
                  <div className="rwb-stack-xs">
                    <strong className="rwb-rep-local-preview-name" data-tooltip={selected.title}>
                      {selected.title}
                    </strong>
                    <div className="rwb-action-row">
                      <span className="rwb-muted-sm">
                        {[
                          selected.author_username ? `作者：${selected.author_username}` : null,
                          formatSharedTemplateTime(selected.published_at) || null,
                          formatLocalReportBytes(selected.size),
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </span>
                      {(selected.symbols || []).slice(0, 4).map((sym) => (
                        <Badge key={sym} size="sm" tone="neutral">
                          {sym}
                        </Badge>
                      ))}
                    </div>
                  </div>
                  <div className="rwb-action-row">
                    {selected.kind === 'markdown' && detail?.content ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => void copyText(detail.content || '', '研报正文')}
                      >
                        <ShellIcon name="copy" />
                        <span>复制</span>
                      </Button>
                    ) : null}
                    {downloadUrl ? (
                      <a
                        className="rwb-button"
                        data-size="sm"
                        data-variant="secondary"
                        href={downloadUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        下载原件
                      </a>
                    ) : null}
                    {canRevoke(selected) ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        data-revoke-team-report={selected.id}
                        onClick={() => setRevokeTarget(selected)}
                      >
                        撤回
                      </Button>
                    ) : null}
                  </div>
                </div>
                {selected.summary ? (
                  <p className="rwb-muted-sm">{selected.summary}</p>
                ) : null}
                {selected.kind === 'pdf' ? (
                  pdfInlineUrl ? (
                    <iframe className="rwb-rep-local-pdf" title={selected.title} src={pdfInlineUrl} />
                  ) : (
                    <StateView variant="error" title="无法构建 PDF 预览地址" />
                  )
                ) : detailLoading ? (
                  <StateView variant="loading" layout="detail" title="正在读取研报内容…" />
                ) : detailError ? (
                  <StateView
                    variant="error"
                    title="读取失败"
                    action={
                      <Button size="sm" variant="secondary" onClick={() => void openReport(selected)}>
                        重试
                      </Button>
                    }
                  >
                    <p>{detailError}</p>
                  </StateView>
                ) : (
                  <div className="rwb-rep-local-markdown">
                    <SafeMarkdown content={detail?.content || ''} />
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      <GlassModal
        title="投稿团队研报 (Markdown)"
        open={composeOpen}
        size="md"
        onClose={() => {
          if (!composeBusy) setComposeOpen(false);
        }}
        footer={
          <div className="rwb-action-row">
            <Button size="sm" variant="ghost" disabled={composeBusy} onClick={() => setComposeOpen(false)}>
              取消
            </Button>
            <Button
              type="submit"
              form="rwb-team-report-compose-form"
              size="sm"
              variant="primary"
              pending={composeBusy}
            >
              发布研报
            </Button>
          </div>
        }
      >
        <form id="rwb-team-report-compose-form" className="rwb-stack-sm" onSubmit={handleCompose}>
          {composeError ? <StatusBanner tone="danger">{composeError}</StatusBanner> : null}
          <Field label="研报标题" required>
            {(attrs) => (
              <input
                {...attrs}
                className="rwb-input"
                type="text"
                maxLength={140}
                placeholder="例如：贵州茅台 2026Q3 业绩点评"
                value={composeTitle}
                onChange={(e) => setComposeTitle(e.currentTarget.value)}
              />
            )}
          </Field>
          <Field label="关联标的（可选）">
            {(attrs) => (
              <input
                {...attrs}
                className="rwb-input"
                type="text"
                placeholder="600519.SH, 000858.SZ"
                value={composeSymbols}
                onChange={(e) => setComposeSymbols(e.currentTarget.value)}
              />
            )}
          </Field>
          <Field label="一句话结论（可选）">
            {(attrs) => (
              <input
                {...attrs}
                className="rwb-input"
                type="text"
                maxLength={300}
                value={composeSummary}
                onChange={(e) => setComposeSummary(e.currentTarget.value)}
              />
            )}
          </Field>
          <Field label="研报正文 (Markdown)" required>
            {(attrs) => (
              <textarea
                {...attrs}
                className="rwb-textarea"
                rows={8}
                placeholder="粘贴研报正文（Markdown）…"
                value={composeContent}
                onChange={(e) => setComposeContent(e.currentTarget.value)}
              />
            )}
          </Field>
        </form>
      </GlassModal>

      <GlassModal
        title="确认撤回研报"
        open={Boolean(revokeTarget)}
        size="sm"
        onClose={() => {
          if (!revokeBusy) setRevokeTarget(null);
        }}
        footer={
          <div className="rwb-action-row">
            <Button size="sm" variant="ghost" disabled={revokeBusy} onClick={() => setRevokeTarget(null)}>
              取消
            </Button>
            <Button size="sm" variant="danger" pending={revokeBusy} onClick={() => void handleRevoke()}>
              确认撤回
            </Button>
          </div>
        }
      >
        <p className="rwb-muted-sm">
          确定从团队研报中撤回「{revokeTarget?.title ?? ''}」？此操作不会影响您本机原文件。
        </p>
      </GlassModal>
    </div>
  );
}

function McpGuideModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const mcpTools = [
    ['list_report_workflows(due_only=true)', '扫描当前到期或待修订的固定报告清单'],
    ['claim_report_run(workflow_id, agent_name)', '认领生产单（或按到期周期建单）并获取完整规范 Brief'],
    ['get_report_workflow_brief(workflow_id)', '读取章节大纲、绑定 Skill、DataHub 工具与模板片段'],
    ['submit_report_run_artifact(run_id, filename, content)', '回传报告文件（支持 utf-8 / base64 与分片 append）'],
    ['update_report_run_status(run_id, status)', '上报进度、取证摘要或提交 awaiting_review 人工审阅'],
    ['list_report_runs(workflow_id)', '回看历期产物与审阅批注，保持跨期口径一致'],
  ] as const;

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      title="外部 Harness Agent · MCP 定时接入"
      size="lg"
      footer={
        <div className="rwb-action-row">
          <Button
            variant="primary"
            size="sm"
            onClick={() => void copyText(CODEX_CRON_PROMPT, 'Codex 定时任务 Prompt')}
          >
            <ShellIcon name="copy" />
            <span>复制 Codex 定时 Prompt</span>
          </Button>
        </div>
      }
    >
      <div className="rwb-stack-md">
        <p className="rwb-muted-sm">
          RWB 只承担控制面（规范、日程、派单、产物归档与审阅定稿），执行完全交给已接入 RWB MCP 的外部 Agent（如 Codex / Claude Code / Antigravity）。
        </p>

        <section className="rwb-report-guide-block">
          <div className="rwb-report-guide-head">
            <h3>1. Codex 定时任务提示词（建议按小时或收盘后定时运行）</h3>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => void copyText(CODEX_CRON_PROMPT, 'Codex 定时 Prompt')}
            >
              <ShellIcon name="copy" />
              <span>复制</span>
            </Button>
          </div>
          <pre className="rwb-pre-code">{CODEX_CRON_PROMPT}</pre>
        </section>

        <section className="rwb-report-guide-block">
          <div className="rwb-report-guide-head">
            <h3>2. RWB Inbound MCP 报告工作流工具组</h3>
          </div>
          <div className="rwb-report-mcp-list">
            {mcpTools.map(([sig, desc]) => (
              <div key={sig} className="rwb-report-mcp-row">
                <code className="rwb-mono-sm">{sig}</code>
                <span className="rwb-muted-sm">{desc}</span>
              </div>
            ))}
          </div>
        </section>
      </div>
    </GlassModal>
  );
}

function DispatchModal({
  open,
  projectName,
  defaultWebhookUrl,
  busy,
  onClose,
  onConfirm,
}: {
  open: boolean;
  projectName: string;
  defaultWebhookUrl?: string;
  busy?: boolean;
  onClose: () => void;
  onConfirm: (payload: {
    periodLabel?: string;
    agentName?: string;
    revisionNotes?: string;
    webhookUrl?: string;
    openHarnessBridge?: boolean;
  }) => Promise<unknown> | void;
}) {
  const [periodLabel, setPeriodLabel] = useState('');
  const [agentName, setAgentName] = useState('codex');
  const [notes, setNotes] = useState('');
  const [webhookUrl, setWebhookUrl] = useState(defaultWebhookUrl || '');
  const [openBridge, setOpenBridge] = useState(false);

  useEffect(() => {
    if (open) {
      setPeriodLabel('');
      setNotes('');
      setWebhookUrl(defaultWebhookUrl || '');
      setOpenBridge(false);
    }
  }, [open, defaultWebhookUrl]);

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      title={`派发本期 · ${projectName}`}
      size="md"
      footer={
        <div className="rwb-action-row">
          <Button variant="secondary" size="sm" onClick={onClose} disabled={busy}>
            取消
          </Button>
          <Button
            variant="primary"
            size="sm"
            pending={busy}
            onClick={async () => {
              const res = await onConfirm({
                periodLabel: periodLabel.trim() || undefined,
                agentName: agentName.trim() || undefined,
                revisionNotes: notes.trim() || undefined,
                webhookUrl: webhookUrl.trim() || undefined,
                openHarnessBridge: openBridge,
              });
              if (res) onClose();
            }}
          >
            创建生产单
          </Button>
        </div>
      }
    >
      <div className="rwb-stack-md">
        <p className="rwb-muted-sm">
          创建后将锁定当前版本并进入「已派发待认领」，外部 Codex / Harness Agent 可通过 MCP 立即认领，也可复制任务包执行。
        </p>
        <div className="rwb-report-form-grid">
          <label className="rwb-field">
            <span>报告期标签（留空自动按周期生成）</span>
            <input
              className="rwb-input"
              placeholder="例如：2026-W50"
              value={periodLabel}
              onChange={(e) => setPeriodLabel(e.target.value)}
            />
          </label>
          <label className="rwb-field">
            <span>预期执行 Agent</span>
            <input
              className="rwb-input"
              placeholder="codex / claude-code"
              value={agentName}
              onChange={(e) => setAgentName(e.target.value)}
            />
          </label>
        </div>
        <label className="rwb-field">
          <span>本期补充指令（可选）</span>
          <textarea
            className="rwb-textarea"
            rows={3}
            placeholder="例如：本周重点补充 FOMC 议息会议与算力链资金流变化"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </label>
        <label className="rwb-field">
          <span>顺带推送至外部 Webhook（可选）</span>
          <input
            className="rwb-input"
            type="url"
            placeholder="留空则通过 MCP 拉取或手动复制任务包"
            value={webhookUrl}
            onChange={(e) => setWebhookUrl(e.target.value)}
          />
        </label>
        <ToggleSwitch
          label="创建后同步打开 Harness 派发抽屉"
          checked={openBridge}
          onChange={(e) => setOpenBridge(e.target.checked)}
        />
      </div>
    </GlassModal>
  );
}

function RejectReviewModal({
  open,
  busy,
  onClose,
  onConfirm,
}: {
  open: boolean;
  busy?: boolean;
  onClose: () => void;
  onConfirm: (notes: string, redispatch: boolean) => Promise<unknown> | void;
}) {
  const [notes, setNotes] = useState('');
  const [redispatch, setRedispatch] = useState(true);

  useEffect(() => {
    if (open) {
      setNotes('');
      setRedispatch(true);
    }
  }, [open]);

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      title="退回修订"
      size="md"
      footer={
        <div className="rwb-action-row">
          <Button variant="secondary" size="sm" onClick={onClose} disabled={busy}>
            取消
          </Button>
          <Button
            variant="primary"
            size="sm"
            pending={busy}
            onClick={async () => {
              const res = await onConfirm(notes.trim(), redispatch);
              if (res) onClose();
            }}
          >
            {redispatch ? '退回并重派 Harness' : '确认退回'}
          </Button>
        </div>
      }
    >
      <div className="rwb-stack-md">
        <label className="rwb-field">
          <span>修订批注（将直接附在下一轮任务包顶部）</span>
          <textarea
            className="rwb-textarea"
            rows={4}
            placeholder="写明需要补齐的数据口径、修改的段落或重新生成的格式"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </label>
        <ToggleSwitch
          label="自动创建带批注的新派发单，供外部 Agent 通过 MCP 立即接手"
          checked={redispatch}
          onChange={(e) => setRedispatch(e.target.checked)}
        />
      </div>
    </GlassModal>
  );
}

function railQuietTag(item: ReportProjectSummary): { text: string; tone: 'warning' | 'info' | 'danger' | 'muted' } | null {
  const st = item.latestRun?.status;
  if (st === 'awaiting_review') return { text: '待审', tone: 'warning' };
  if (st === 'revision_requested') return { text: '待修', tone: 'danger' };
  if (st === 'dispatched') return { text: '已派发', tone: 'info' };
  if (st === 'running') return { text: '执行中', tone: 'info' };
  if (item.status === 'draft' || item.status === 'needs_attention') return { text: '草稿', tone: 'muted' };
  return null;
}

function ReportStudioRail({
  allItems,
  items,
  activeId,
  directoryFilters,
  busy,
  creating,
  onSetCreating,
  onQuickCreate,
  onRenameWorkflow,
  onReorderWorkflows,
  onRequestDelete,
  onSelectProject,
  onFilterChange,
}: {
  allItems: ReportProjectSummary[];
  items: ReportProjectSummary[];
  activeId?: string;
  directoryFilters: { query: string; status: string };
  busy?: boolean;
  creating: boolean;
  onSetCreating: (next: boolean) => void;
  onQuickCreate?: ReportsWorkspaceProps['onQuickCreate'];
  onRenameWorkflow?: ReportsWorkspaceProps['onRenameWorkflow'];
  onReorderWorkflows?: ReportsWorkspaceProps['onReorderWorkflows'];
  onRequestDelete?: (item: ReportProjectSummary) => void;
  onSelectProject: (id: string) => void;
  onFilterChange?: ReportsWorkspaceProps['onDirectoryFilterChange'];
}) {
  const [query, setQuery] = useState(directoryFilters.query);
  const [newName, setNewName] = useState('');
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState('');
  const [optimisticOrder, setOptimisticOrder] = useState<string[] | null>(null);
  const [draggingId, setDraggingId] = useState<string | null>(null);
  const [dropTarget, setDropTarget] = useState<{ id: string; position: 'before' | 'after' } | null>(null);
  const createInputRef = useRef<HTMLInputElement | null>(null);
  const renameInputRef = useRef<HTMLInputElement | null>(null);
  const renameCommittedRef = useRef(false);

  useEffect(() => {
    setQuery(directoryFilters.query);
  }, [directoryFilters.query]);

  useEffect(() => {
    if (creating) {
      setNewName('');
      setRenamingId(null);
      requestAnimationFrame(() => createInputRef.current?.focus());
    }
  }, [creating]);

  const baseItems = allItems.length ? allItems : items;
  const serverOrderKey = baseItems.map((item) => item.id).join('|');
  useEffect(() => {
    setOptimisticOrder(null);
  }, [serverOrderKey]);

  const orderedItems = useMemo(() => {
    if (!optimisticOrder?.length) return baseItems;
    const byId = new Map(baseItems.map((item) => [item.id, item]));
    const next: ReportProjectSummary[] = [];
    for (const id of optimisticOrder) {
      const found = byId.get(id);
      if (found) {
        next.push(found);
        byId.delete(id);
      }
    }
    for (const rest of byId.values()) next.push(rest);
    return next;
  }, [baseItems, optimisticOrder]);

  const isSearching = query.trim().length > 0;
  const visibleItems = useMemo(() => {
    const q = query.trim().toLocaleLowerCase();
    if (!q) return orderedItems;
    return orderedItems.filter((item) =>
      `${item.name} ${item.id} ${item.description || ''}`.toLocaleLowerCase().includes(q),
    );
  }, [orderedItems, query]);

  const submitCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanName = newName.trim();
    if (!cleanName || busy) return;
    const base = slugifyId(cleanName);
    const suffix = Date.now().toString(36).slice(-4);
    const workflowId = base ? `${base}-${suffix}` : `report-${Date.now().toString(36)}`;
    const res = await onQuickCreate?.({
      workflow_id: workflowId,
      name: cleanName,
      delivery_formats: ['html', 'md'],
      publish: false,
    });
    if (res) {
      setNewName('');
      onSetCreating(false);
    }
  };

  const startRename = (item: ReportProjectSummary) => {
    if (busy) return;
    onSetCreating(false);
    renameCommittedRef.current = false;
    setRenamingId(item.id);
    setRenameDraft(item.name);
    requestAnimationFrame(() => {
      renameInputRef.current?.focus();
      renameInputRef.current?.select();
    });
  };

  const cancelRename = () => {
    renameCommittedRef.current = true;
    setRenamingId(null);
    setRenameDraft('');
  };

  const commitRename = async (item: ReportProjectSummary) => {
    if (renameCommittedRef.current) return;
    renameCommittedRef.current = true;
    const cleanName = renameDraft.trim();
    setRenamingId(null);
    if (!cleanName || cleanName === item.name) return;
    await onRenameWorkflow?.(item.id, cleanName);
  };

  const handleDropOn = (targetId: string, position: 'before' | 'after') => {
    if (!draggingId || draggingId === targetId || isSearching) {
      setDraggingId(null);
      setDropTarget(null);
      return;
    }
    const ids = orderedItems.map((item) => item.id).filter((id) => id !== draggingId);
    const targetIdx = ids.indexOf(targetId);
    if (targetIdx < 0) {
      setDraggingId(null);
      setDropTarget(null);
      return;
    }
    const insertAt = position === 'before' ? targetIdx : targetIdx + 1;
    ids.splice(insertAt, 0, draggingId);
    setDraggingId(null);
    setDropTarget(null);
    if (ids.join('|') === orderedItems.map((item) => item.id).join('|')) return;
    setOptimisticOrder(ids);
    void onReorderWorkflows?.(ids);
  };

  return (
    <aside className="rwb-rep-rail" aria-label="固定报告列表">
      <form
        className="rwb-rep-rail-controls"
        data-report-directory-filter=""
        onSubmit={(e) => {
          e.preventDefault();
          onFilterChange?.({ query: query.trim(), status: 'all' });
        }}
      >
        <div className={`rwb-search-box rwb-rep-rail-search${query ? ' has-value' : ''}`}>
          <label className="sr-only" htmlFor="rwb-rep-search">
            搜索固定报告
          </label>
          <input
            id="rwb-rep-search"
            type="search"
            name="q"
            maxLength={120}
            aria-label="搜索固定报告"
            placeholder="搜索报告…"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              if (!e.target.value && directoryFilters.query) {
                onFilterChange?.({ query: '', status: 'all' });
              }
            }}
          />
        </div>
        <button
          type="button"
          className={`rwb-rep-rail-add${creating ? ' is-active' : ''}`}
          disabled={busy}
          data-create-report-workflow=""
          data-tooltip={creating ? '取消新建' : '新建报告任务'}
          aria-label={creating ? '取消新建' : '新建报告任务'}
          aria-expanded={creating}
          onClick={() => onSetCreating(!creating)}
        >
          <ShellIcon name="plus" />
        </button>
      </form>

      {creating ? (
        <form className="rwb-rep-rail-create" onSubmit={(e) => void submitCreate(e)}>
          <input
            ref={createInputRef}
            autoFocus
            type="text"
            className="rwb-rep-rail-create-input"
            maxLength={120}
            disabled={busy}
            aria-label="新报告名称"
            placeholder="输入报告名称，回车创建"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                e.preventDefault();
                e.stopPropagation();
                onSetCreating(false);
              }
            }}
            onBlur={() => {
              if (!newName.trim() && !busy) onSetCreating(false);
            }}
          />
          {newName.trim() ? (
            <button
              type="submit"
              className="rwb-rep-rail-create-ok"
              disabled={busy}
              aria-label="确认创建"
              onMouseDown={(e) => e.preventDefault()}
            >
              <ShellIcon name="check" />
            </button>
          ) : null}
        </form>
      ) : null}

      <div className="rwb-rep-rail-list" role="listbox" aria-label="选择固定报告">
        {visibleItems.length ? (
          visibleItems.map((item) => {
            const selected = item.id === activeId;
            const tag = railQuietTag(item);
            const isRenaming = renamingId === item.id;
            const isDragging = draggingId === item.id;
            const dropEdge = dropTarget?.id === item.id ? dropTarget.position : null;
            const canDrag = !isRenaming && !isSearching && !busy && visibleItems.length > 1;

            return (
              <div
                key={item.id}
                data-report-row={item.id}
                draggable={canDrag}
                className={`rwb-rep-rail-row${selected ? ' is-selected' : ''}${isRenaming ? ' is-renaming' : ''}${isDragging ? ' is-dragging' : ''}${dropEdge ? ` is-drop-${dropEdge}` : ''}`}
                onDragStart={(e) => {
                  if (!canDrag) {
                    e.preventDefault();
                    return;
                  }
                  setDraggingId(item.id);
                  e.dataTransfer.effectAllowed = 'move';
                  try {
                    e.dataTransfer.setData('text/plain', item.id);
                  } catch {
                    /* ignore synthetic drag events */
                  }
                }}
                onDragOver={(e) => {
                  if (!draggingId || draggingId === item.id || isSearching) return;
                  e.preventDefault();
                  e.dataTransfer.dropEffect = 'move';
                  const rect = e.currentTarget.getBoundingClientRect();
                  const position: 'before' | 'after' =
                    e.clientY < rect.top + rect.height / 2 ? 'before' : 'after';
                  setDropTarget((prev) =>
                    prev?.id === item.id && prev.position === position
                      ? prev
                      : { id: item.id, position },
                  );
                }}
                onDragLeave={(e) => {
                  if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                    setDropTarget((prev) => (prev?.id === item.id ? null : prev));
                  }
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  const rect = e.currentTarget.getBoundingClientRect();
                  const position: 'before' | 'after' =
                    e.clientY < rect.top + rect.height / 2 ? 'before' : 'after';
                  handleDropOn(item.id, position);
                }}
                onDragEnd={() => {
                  setDraggingId(null);
                  setDropTarget(null);
                }}
              >
                {isRenaming ? (
                  <form
                    className="rwb-rep-rail-rename"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void commitRename(item);
                    }}
                  >
                    <input
                      ref={renameInputRef}
                      autoFocus
                      type="text"
                      className="rwb-rep-rail-rename-input"
                      maxLength={160}
                      disabled={busy}
                      aria-label={`重命名 ${item.name}`}
                      value={renameDraft}
                      onChange={(e) => setRenameDraft(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Escape') {
                          e.preventDefault();
                          e.stopPropagation();
                          cancelRename();
                        }
                      }}
                      onBlur={() => void commitRename(item)}
                    />
                  </form>
                ) : (
                  <>
                    <button
                      type="button"
                      role="option"
                      aria-selected={selected}
                      className={`rwb-rep-rail-item${selected ? ' is-selected' : ''}`}
                      onClick={() => onSelectProject(item.id)}
                      onDoubleClick={() => startRename(item)}
                    >
                      <span className="rwb-rep-rail-name-txt" data-tooltip={item.name}>
                        {item.name}
                      </span>
                      {tag ? <span className={`rwb-rep-rail-tag is-${tag.tone}`}>{tag.text}</span> : null}
                    </button>
                    <div className="rwb-rep-rail-actions" aria-label="报告操作">
                      <button
                        type="button"
                        className="rwb-rep-rail-act"
                        disabled={busy}
                        data-rename-report-workflow={item.id}
                        data-tooltip="重命名"
                        aria-label={`重命名 ${item.name}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          startRename(item);
                        }}
                      >
                        <ShellIcon name="rename" />
                      </button>
                      <button
                        type="button"
                        className="rwb-rep-rail-act is-danger"
                        disabled={busy}
                        data-delete-report-workflow={item.id}
                        data-tooltip="删除"
                        aria-label={`删除 ${item.name}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onRequestDelete?.(item);
                        }}
                      >
                        <ShellIcon name="trash" />
                      </button>
                    </div>
                  </>
                )}
              </div>
            );
          })
        ) : (
          <div className="rwb-rep-rail-empty">
            <p className="rwb-muted-sm">无匹配报告</p>
          </div>
        )}
      </div>
    </aside>
  );
}

function ExecutionBlueprintSection({
  detail,
  run,
}: {
  detail: ReportProjectDetailModel;
  run: ReportRunDetailModel | null;
}) {
  const [view, setView] = useState<'steps' | 'content'>('steps');
  const [expandedStepIds, setExpandedStepIds] = useState<Record<string, boolean>>({});

  const steps: ReportRunStepStateModel[] = useMemo(() => {
    if (run?.stepStates?.length) return run.stepStates;
    const inferredStatus: ReportRunStepStateModel['status'] =
      run?.finalizationStatus === 'finalized' || run?.status === 'completed'
        ? 'completed'
        : 'pending';
    return (detail.workflowSteps || []).map((step) => ({
      ...step,
      status: inferredStatus,
      note: '',
    }));
  }, [run?.stepStates, run?.status, run?.finalizationStatus, detail.workflowSteps]);

  const blueprint = detail.contentBlueprint;
  const workbooks = detail.workbookPolicies || [];
  const charts = blueprint?.charts || [];
  const tables = blueprint?.tables || [];
  const narratives = blueprint?.narratives || [];
  const fields = blueprint?.fields || [];
  const totalContentCount = workbooks.length + charts.length + tables.length + narratives.length + fields.length;

  const allChannels = useMemo(() => {
    const seen: string[] = [];
    for (const step of steps) {
      for (const ch of step.channels || []) {
        if (ch && !seen.includes(ch)) seen.push(ch);
      }
    }
    return seen;
  }, [steps]);

  const completedCount = steps.filter((s) => s.status === 'completed').length;
  const runningStep = steps.find((s) => s.status === 'running');

  if (!steps.length && !totalContentCount) return null;

  const toggleExpand = (id: string) => {
    setExpandedStepIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  return (
    <section className="rwb-rep-pipeline" aria-label="执行步骤与更新内容清单">
      <header className="rwb-rep-pipeline-head">
        <div className="rwb-rep-pipeline-title">
          <h3>执行步骤与更新清单</h3>
          <span className="rwb-muted-sm rwb-mono-num">
            {run
              ? runningStep
                ? `进行中：${runningStep.title}（${completedCount}/${steps.length}）`
                : `已完成 ${completedCount}/${steps.length} 步`
              : `共 ${steps.length} 步`}
          </span>
          {allChannels.length ? (
            <span className="rwb-rep-pipeline-channels">
              {allChannels.slice(0, 6).join(' · ')}
            </span>
          ) : null}
        </div>

        {totalContentCount > 0 ? (
          <div className="rwb-rep-seg" role="tablist" aria-label="切换执行视图">
            <button
              type="button"
              role="tab"
              aria-selected={view === 'steps'}
              className={`rwb-rep-seg-btn${view === 'steps' ? ' is-active' : ''}`}
              onClick={() => setView('steps')}
            >
              <span>执行步骤</span>
              <span className="rwb-rep-tab-count rwb-mono-num">{steps.length}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={view === 'content'}
              className={`rwb-rep-seg-btn${view === 'content' ? ' is-active' : ''}`}
              onClick={() => setView('content')}
            >
              <span>更新内容</span>
              <span className="rwb-rep-tab-count rwb-mono-num">{totalContentCount}</span>
            </button>
          </div>
        ) : null}
      </header>

      {view === 'steps' ? (
        <ol className="rwb-rep-step-list">
          {steps.map((step, idx) => {
            const expanded = Boolean(expandedStepIds[step.id]);
            const targets = step.targets || [];
            const visibleTargets = expanded ? targets : targets.slice(0, 5);
            const hiddenCount = Math.max(0, targets.length - visibleTargets.length);
            const dotTone = stepStatusDotTone(step.status);

            return (
              <li
                key={`${step.id}-${idx}`}
                className={`rwb-rep-step-row${step.status === 'running' ? ' is-running' : ''}`}
                data-report-step={step.id}
              >
                <div className="rwb-rep-step-idx">
                  <span className={`rwb-rep-dot is-${dotTone}`} aria-hidden="true" />
                  <span className="rwb-mono-num">{String(step.order || idx + 1).padStart(2, '0')}</span>
                </div>

                <div className="rwb-rep-step-body">
                  <div className="rwb-rep-step-title-line">
                    <strong>{step.title}</strong>
                    {(step.channels || []).map((ch) => (
                      <span key={ch} className="rwb-rep-ch-chip">
                        {ch}
                      </span>
                    ))}
                  </div>
                  {step.instruction ? (
                    <p className="rwb-rep-step-desc">{step.instruction}</p>
                  ) : null}
                  {targets.length ? (
                    <div className="rwb-rep-step-targets">
                      {visibleTargets.map((target, tIdx) => (
                        <span key={`${target}-${tIdx}`} className="rwb-rep-target-token" data-tooltip={target}>
                          {target}
                        </span>
                      ))}
                      {hiddenCount > 0 ? (
                        <button
                          type="button"
                          className="rwb-rep-inline-btn rwb-rep-more-btn"
                          onClick={() => toggleExpand(step.id)}
                        >
                          +{hiddenCount} 项
                        </button>
                      ) : expanded && targets.length > 5 ? (
                        <button
                          type="button"
                          className="rwb-rep-inline-btn rwb-rep-more-btn"
                          onClick={() => toggleExpand(step.id)}
                        >
                          收起
                        </button>
                      ) : null}
                    </div>
                  ) : null}
                  {step.note ? (
                    <p className="rwb-rep-step-note">
                      <span>Agent 回执：</span>
                      <span>{step.note}</span>
                    </p>
                  ) : null}
                </div>

                <div className="rwb-rep-step-status">
                  <span className={`rwb-rep-step-state is-${dotTone}`}>
                    {STEP_STATUS_LABELS[step.status]}
                  </span>
                  {step.updatedAtLabel ? (
                    <span className="rwb-muted-sm rwb-mono-num">{step.updatedAtLabel}</span>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ol>
      ) : (
        <div className="rwb-rep-content-groups">
          {workbooks.length ? (
            <div className="rwb-rep-content-group">
              <div className="rwb-rep-content-group-head">
                <h4>Excel 底稿刷新</h4>
                <span className="rwb-muted-sm rwb-mono-num">{workbooks.length} 份</span>
              </div>
              <div className="rwb-rep-content-rows">
                {workbooks.map((wb) => (
                  <div key={wb.workbook} className="rwb-rep-content-row">
                    <div className="rwb-rep-content-main">
                      <strong className="rwb-mono-sm" data-tooltip={wb.workbook}>
                        {wb.name || wb.workbook}
                      </strong>
                      <span className="rwb-rep-ch-chip">{wb.providersText}</span>
                    </div>
                    <div className="rwb-rep-content-meta rwb-mono-num">
                      {wb.requiredCellCount ? (
                        <span>
                          必检 {wb.requiredCellCount} 格
                          {wb.sheetGroups?.length ? `（${wb.sheetGroups.join('、')}）` : ''}
                        </span>
                      ) : (
                        <span>图表公式全量刷新</span>
                      )}
                      {wb.requiredDateCell ? (
                        <span>
                          日期校验 {wb.requiredDateCell}
                          {wb.maxAgeDays ? ` ≤${wb.maxAgeDays}天` : ''}
                        </span>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {charts.length ? (
            <div className="rwb-rep-content-group">
              <div className="rwb-rep-content-group-head">
                <h4>原生图表更新</h4>
                <span className="rwb-muted-sm rwb-mono-num">{charts.length} 张</span>
              </div>
              <div className="rwb-rep-content-rows">
                {charts.map((ch) => (
                  <div key={ch.id} className="rwb-rep-content-row">
                    <div className="rwb-rep-content-main">
                      <strong>{ch.title}</strong>
                      <span className="rwb-rep-ch-chip">{ch.chartType}</span>
                    </div>
                    <div className="rwb-rep-content-meta">
                      {[
                        ch.workbook && ch.sheet ? `${ch.workbook} · ${ch.sheet}` : ch.workbook || ch.sheet,
                        ch.series.length ? `序列：${ch.series.join(' / ')}` : '',
                        ch.nativePart || '',
                      ]
                        .filter(Boolean)
                        .join(' · ') || '随底稿同步更新'}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {tables.length ? (
            <div className="rwb-rep-content-group">
              <div className="rwb-rep-content-group-head">
                <h4>动态表格更新</h4>
                <span className="rwb-muted-sm rwb-mono-num">{tables.length} 张</span>
              </div>
              <div className="rwb-rep-content-rows">
                {tables.map((tb) => (
                  <div key={tb.id} className="rwb-rep-content-row">
                    <div className="rwb-rep-content-main">
                      <strong>{tb.title}</strong>
                      {tb.filterSummary ? (
                        <span className="rwb-rep-ch-chip">{tb.filterSummary}</span>
                      ) : null}
                    </div>
                    <div className="rwb-rep-content-meta">
                      {[
                        tb.workbook && tb.sheet ? `${tb.workbook} · ${tb.sheet}` : tb.workbook || tb.sheet,
                        tb.columns.length ? `列：${tb.columns.join(' / ')}` : '',
                      ]
                        .filter(Boolean)
                        .join(' · ') || '结构化表格更新'}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {narratives.length || fields.length ? (
            <div className="rwb-rep-content-group">
              <div className="rwb-rep-content-group-head">
                <h4>正文段落与报告期字段</h4>
                <span className="rwb-muted-sm rwb-mono-num">
                  {narratives.length} 段{fields.length ? ` · ${fields.length} 字段` : ''}
                </span>
              </div>
              <div className="rwb-rep-narrative-grid">
                {narratives.map((item) => (
                  <div key={item.id} className="rwb-rep-narrative-item">
                    <div className="rwb-rep-narrative-head">
                      <strong>{item.title}</strong>
                      <span className="rwb-muted-sm rwb-mono-num">
                        {item.targetWords ? `~${item.targetWords}字` : item.mode}
                      </span>
                    </div>
                    <span className="rwb-rep-narrative-sub">
                      {[
                        item.mode,
                        item.workbook ? `底稿 ${item.workbook}` : '',
                        item.keywords.length ? `检索词：${item.keywords.slice(0, 4).join('、')}` : '',
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </span>
                  </div>
                ))}
                {fields.map((fld) => (
                  <div key={fld.id} className="rwb-rep-narrative-item">
                    <div className="rwb-rep-narrative-head">
                      <strong>{fld.title}</strong>
                      <span className="rwb-muted-sm">自动字段</span>
                    </div>
                    <span className="rwb-rep-narrative-sub">按本期报告区间自动回填</span>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {blueprint?.retrieval || blueprint?.forbiddenTerms?.length ? (
            <div className="rwb-rep-blueprint-foot">
              {blueprint.retrieval ? (
                <span>
                  检索策略：{blueprint.retrieval.mode}
                  {blueprint.retrieval.topK ? ` Top ${blueprint.retrieval.topK}` : ''}
                  {blueprint.retrieval.rerankEnabled
                    ? ` + ${blueprint.retrieval.rerankProvider || 'Rerank'}`
                    : ''}
                </span>
              ) : null}
              {blueprint.forbiddenTerms?.length ? (
                <span>合规禁词校验：{blueprint.forbiddenTerms.join(' / ')}</span>
              ) : null}
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}

function ProductionTab({
  detail,
  selectedRunId,
  busy,
  onSelectRun,
  onCancelRun,
  onUploadArtifact,
  onReviewRun,
  onFetchBrief,
  onOpenDispatch,
}: {
  detail: ReportProjectDetailModel;
  selectedRunId?: string;
  busy?: boolean;
  onSelectRun?: (runId: string) => void;
  onCancelRun?: (runId: string) => void;
  onUploadArtifact?: ReportsWorkspaceProps['onUploadArtifact'];
  onReviewRun?: ReportsWorkspaceProps['onReviewRun'];
  onFetchBrief?: ReportsWorkspaceProps['onFetchBrief'];
  onOpenDispatch: () => void;
}) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [previewArtifact, setPreviewArtifact] = useState<{ name: string; url: string } | null>(null);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [briefPrompt, setBriefPrompt] = useState<string>('');
  const [briefLoading, setBriefLoading] = useState(false);
  const [prodPanel, setProdPanel] = useState<'overview' | 'collab' | 'quality' | 'delivery'>('overview');

  const run: ReportRunDetailModel | null = selectedRunId
    ? detail.runs.find((r) => r.id === selectedRunId) || null
    : detail.runs[0] || null;

  useEffect(() => {
    const previewable = (run?.artifacts || []).filter((a) => a.valid && a.previewUrl);
    const preferred =
      previewable.find((a) => a.format === 'html' || a.format === 'pdf') || previewable[0];
    setPreviewArtifact(
      preferred?.previewUrl ? { name: preferred.name, url: preferred.previewUrl } : null,
    );
    setBriefPrompt('');
  }, [run?.id]);

  const historical = run?.executionPurpose === 'historical_acceptance';
  const isExternal = run?.executionMode === 'external_harness';
  const isFinalized = run?.finalizationStatus === 'finalized' && !historical;
  const editorRun = run?.trigger === 'editor';
  const canOpenStudio = Boolean(
    run && run.status !== 'cancelled' && run.finalizationStatus !== 'invalidated',
  );
  const canReview = Boolean(run && !editorRun && isExternal && !isFinalized && run.artifacts.length > 0);
  const canUpload = Boolean(run && !editorRun && isExternal && !isFinalized && run.status !== 'cancelled');

  const gates = [
    {
      num: '01',
      label: '任务派发',
      value: run ? (run.agentName ? `${run.statusLabel} · ${run.agentName}` : run.statusLabel) : '待派发',
      tone: run ? runStatusTone(run.status) : 'neutral',
    },
    {
      num: '02',
      label: '数据取证',
      value: run ? run.dataStatusLabel : '未开始',
      tone: gateTone(run?.dataStatus),
    },
    {
      num: '03',
      label: '产物交付',
      value: run
        ? `${run.deliveryStatusLabel}${run.artifacts.length ? ` (${run.artifacts.length})` : ''}`
        : '未交付',
      tone: gateTone(run?.deliveryStatus),
    },
    {
      num: '04',
      label: '审阅定稿',
      value: run ? run.finalizationStatusLabel : '未定稿',
      tone: gateTone(run?.finalizationStatus),
    },
  ] as const;

  const loadBrief = async (copyAfter = false) => {
    setBriefLoading(true);
    try {
      const brief = await onFetchBrief?.(detail.id, run?.id);
      const text = brief?.clipboard_prompt || '';
      if (text) {
        setBriefPrompt(text);
        if (copyAfter) await copyText(text, '本期生产任务包');
      }
    } finally {
      setBriefLoading(false);
    }
  };

  const openInHarnessBridge = async () => {
    const brief = await onFetchBrief?.(detail.id, run?.id);
    if (!brief?.clipboard_prompt) return;
    globalThis.dispatchEvent?.(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: detail.instituteGroup || 'strategy',
          prompt: brief.clipboard_prompt,
          primarySkill: detail.skillIds?.[0] || '',
          attachedTools: detail.datahubTools || [],
          statusMessage: `固定报告 ${detail.name}（${run?.periodLabel || '本期'}）`,
        },
      }),
    );
  };

  if (!run) {
    return (
      <div className="rwb-stack-md">
        <StateView
          variant="empty"
          title={detail.ready ? '尚无生产记录' : '草稿尚未发布版本'}
          action={
            detail.ready ? (
              <Button variant="primary" size="sm" disabled={busy} onClick={onOpenDispatch}>
                派发首期给外部 Harness
              </Button>
            ) : (
              <a
                className="rwb-button"
                data-variant="primary"
                data-size="sm"
                href={sanitizeHref(reportHref(detail.id, 'configuration'))}
              >
                前往规范页发布 v1
              </a>
            )
          }
        >
          <p>
            {detail.ready
              ? '派发后可由接入 RWB MCP 的 Codex / Claude Code 自动认领并回传报告，也支持手动上传本地产出文件。'
              : '请先在「规范与日程」页确认章节大纲与交付格式并发布 v1，发布后即可派发或开启定时拉取。'}
          </p>
        </StateView>
        <ExecutionBlueprintSection detail={detail} run={null} />
      </div>
    );
  }

  return (
    <div className="rwb-stack-md">
      <div className="rwb-rep-period-bar">
        <div className="rwb-action-row">
          <h2 className="rwb-mono-num">{run.periodLabel}</h2>
          {canOpenStudio && (
            <a
              className="rwb-button rwb-button--sm rwb-button--primary"
              href={reportHref(detail.id, 'production', run.id) + '&view=edit'}
            >
              <ShellIcon name="edit" />
              <span>打开文档工作室</span>
            </a>
          )}
          <Badge size="sm" tone={runStatusTone(run.status)}>
            {run.statusLabel}
          </Badge>
          {run.agentName ? <span className="rwb-rep-ver rwb-mono-num">{run.agentName}</span> : null}
          {historical ? <Badge size="sm" tone="warning">历史验收归档</Badge> : null}
        </div>
        {detail.runs.length > 1 ? (
          <label className="report-record-select">
            <span>期次</span>
            <Select
              aria-label="选择生产记录"
              data-report-run-select=""
              value={run.id}
              onChange={(e) => onSelectRun?.(e.target.value)}
            >
              {detail.runs.map((item) => (
                <option key={item.id} value={item.id}>
                  {`${item.periodLabel} · v${item.version} · ${item.statusLabel}`}
                </option>
              ))}
            </Select>
          </label>
        ) : null}
      </div>

      <dl className="rwb-rep-gates" aria-label="四门质量与交付状态">
        {gates.map((gate) => (
          <div key={gate.num} className="rwb-rep-gate">
            <dt>
              <span className="rwb-mono-num">{gate.num}</span>
              <span>{gate.label}</span>
            </dt>
            <dd>
              <span className={`rwb-rep-dot is-${gate.tone === 'danger' ? 'danger' : gate.tone}`} aria-hidden="true" />
              <span>{gate.value}</span>
            </dd>
          </div>
        ))}
      </dl>

      {run.revisionNotes ? (
        <StatusBanner tone="warning" title="本轮修订要求">
          {run.revisionNotes}
        </StatusBanner>
      ) : null}

      {isFinalized ? (
        <StatusBanner tone="success" title="本期已正式定稿">
          {run.reviewedAtLabel ? `定稿时间：${run.reviewedAtLabel}` : '交付文件校验摘要已锁定。'}
          {run.reviewNotes ? ` · 备注：${run.reviewNotes}` : ''}
        </StatusBanner>
      ) : null}

      {!isExternal ? (
        <StatusBanner
          tone="info"
          title="历史遗留运行记录（只读）"
          actions={
            detail.ready ? (
              <Button size="sm" variant="secondary" disabled={busy} onClick={onOpenDispatch}>
                派发新一期给外部 Harness
              </Button>
            ) : undefined
          }
        >
          该记录来自旧版内置执行引擎，仅保留归档回看；新期报告统一派发给外部 Harness Agent（Codex / Claude Code 等）执行并回传。
        </StatusBanner>
      ) : null}

      {isExternal && !isFinalized ? (
        <div className="rwb-rep-action-strip">
          <div className="rwb-action-row">
            {canReview ? (
              <>
                <Button
                  size="sm"
                  variant="primary"
                  disabled={busy}
                  data-approve-report-run={run.id}
                  onClick={() => void onReviewRun?.(run.id, { decision: 'approve' })}
                >
                  <ShellIcon name="check" />
                  <span>确认正式定稿</span>
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={busy}
                  data-reject-report-run={run.id}
                  onClick={() => setRejectOpen(true)}
                >
                  退回并重派
                </Button>
              </>
            ) : null}
            {canUpload ? (
              <>
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  hidden
                  accept=".md,.html,.htm,.pdf,.docx,.xlsx,.pptx,.png,.jpg,.jpeg,.svg,.csv,.json,.txt"
                  onChange={(e) => {
                    if (e.target.files?.length) {
                      void onUploadArtifact?.(run.id, e.target.files, { markReadyForReview: true });
                      e.target.value = '';
                    }
                  }}
                />
                <Button
                  size="sm"
                  variant={canReview ? 'ghost' : 'secondary'}
                  disabled={busy}
                  data-upload-report-artifact={run.id}
                  onClick={() => fileInputRef.current?.click()}
                >
                  <ShellIcon name="shareUp" />
                  <span>上传本期产物</span>
                </Button>
              </>
            ) : null}
            <Button size="sm" variant="ghost" onClick={() => void openInHarnessBridge()}>
              <ShellIcon name="terminal" />
              <span>Harness 派发</span>
            </Button>
          </div>
          {run.canCancel ? (
            <Button
              size="sm"
              variant="ghost"
              disabled={busy}
              data-cancel-report-run={run.id}
              onClick={() => onCancelRun?.(run.id)}
            >
              取消本次
            </Button>
          ) : null}
        </div>
      ) : null}

      <ExecutionBlueprintSection detail={detail} run={run} />

      <div className="rwb-rep-split">
        <section className="rwb-rep-pane">
          <header className="rwb-rep-pane-head">
            <h3>本期交付产物</h3>
            <span className="rwb-muted-sm">{run.deliveryStatusLabel}</span>
          </header>
          {run.artifacts.length ? (
            <ul className="report-output-files">
              {run.artifacts.map((file, idx) => (
                <li key={`${file.name}-${idx}`}>
                  <div className="rwb-stack-xs">
                    <strong data-tooltip={file.name}>{file.name}</strong>
                    <span className="rwb-muted-sm rwb-mono-num">
                      {[file.format?.toUpperCase(), file.sizeLabel, file.source].filter(Boolean).join(' · ')}
                    </span>
                  </div>
                  <div className="rwb-action-row">
                    {file.valid && file.previewUrl ? (
                      <Button
                        size="sm"
                        variant={previewArtifact?.name === file.name ? 'secondary' : 'ghost'}
                        onClick={() =>
                          setPreviewArtifact(
                            previewArtifact?.name === file.name
                              ? null
                              : { name: file.name, url: file.previewUrl! },
                          )
                        }
                      >
                        {previewArtifact?.name === file.name ? '收起预览' : '页内预览'}
                      </Button>
                    ) : null}
                    {file.valid && file.url ? (
                      <a className="rwb-button" data-size="sm" data-variant="ghost" href={sanitizeHref(file.url)}>
                        <ShellIcon name="download" />
                        <span>下载</span>
                      </a>
                    ) : (
                      <span className="rwb-muted-sm">暂不可下载</span>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <div className="rwb-report-empty-box">
              <p className="rwb-muted-sm">
                等待外部 Harness Agent 回传交付物（必需格式：{detail.deliveryFormats.join(' · ')}）。
              </p>
              {canUpload ? (
                <Button size="sm" variant="secondary" onClick={() => fileInputRef.current?.click()}>
                  手动上传本地产物
                </Button>
              ) : null}
            </div>
          )}

          {run.invalid ? (
            <StatusBanner tone="warning">所选记录的完整性校验未通过或已失效，下载已暂停。</StatusBanner>
          ) : null}

          {previewArtifact ? (
            <div className="rwb-rep-preview-section">
              <div className="rwb-rep-pane-head">
                <h3>预览 · {previewArtifact.name}</h3>
                <div className="rwb-action-row">
                  <a
                    className="rwb-button"
                    data-size="sm"
                    data-variant="ghost"
                    target="_blank"
                    rel="noopener noreferrer"
                    href={sanitizeHref(previewArtifact.url)}
                  >
                    新窗口打开
                  </a>
                  <Button size="sm" variant="ghost" onClick={() => setPreviewArtifact(null)}>
                    收起
                  </Button>
                </div>
              </div>
              <iframe
                className="rwb-report-preview-frame"
                title={`预览 ${previewArtifact.name}`}
                src={sanitizeHref(previewArtifact.url)}
                sandbox="allow-same-origin"
              />
            </div>
          ) : null}
        </section>

        <aside className="rwb-rep-pane rwb-rep-pane-side">
          <header className="rwb-rep-pane-head">
            <h3>生产元数据与取证</h3>
          </header>
          {run.summary ? (
            <div className="rwb-report-summary-box">
              <p>{run.summary}</p>
            </div>
          ) : null}
          <dl className="rwb-detail-facts">
            <div>
              <dt>Run ID</dt>
              <dd className="rwb-rep-id-cell">
                <span className="rwb-mono-sm" data-tooltip={run.id}>
                  {formatShortRunId(run.id)}
                </span>
                <button
                  type="button"
                  className="rwb-rep-inline-btn rwb-rep-copy-mini"
                  onClick={() => void copyText(run.id, 'Run ID')}
                >
                  复制
                </button>
              </dd>
            </div>
            <div>
              <dt>锁定版本</dt>
              <dd className="rwb-mono-num">v{run.version}</dd>
            </div>
            <div>
              <dt>触发方式</dt>
              <dd>{run.trigger || 'manual'}</dd>
            </div>
            <div>
              <dt>执行 Agent</dt>
              <dd>{run.agentName || '待认领'}</dd>
            </div>
            <div>
              <dt>最近更新</dt>
              <dd className="rwb-mono-num">{run.updatedAtLabel || '—'}</dd>
            </div>
            {run.webhookDelivery ? (
              <div>
                <dt>Webhook 投递</dt>
                <dd className="rwb-mono-num">
                  {run.webhookDelivery.status}
                  {run.webhookDelivery.statusCode ? ` (${run.webhookDelivery.statusCode})` : ''}
                </dd>
              </div>
            ) : null}
          </dl>

          {run.evidence?.length ? (
            <div className="rwb-stack-xs rwb-report-evidence-list">
              <strong className="rwb-muted-sm">数据源取证记录</strong>
              {run.evidence.map((ev, idx) => (
                <div key={`ev-${idx}`} className="rwb-report-hairline-row rwb-report-evidence-row">
                  <span className="rwb-mono-sm">{ev.tool || ev.source}</span>
                  <span className="rwb-muted-sm">{[ev.asOf, ev.note].filter(Boolean).join(' · ')}</span>
                </div>
              ))}
            </div>
          ) : null}
        </aside>
      </div>

      {run.missing?.length &&
      !(run.status === 'dispatched' && run.artifacts.length === 0) ? (
        <StatusBanner tone="warning" title="待补齐项">
          <ul>
            {run.missing.map((gap, idx) => (
              <li key={`gap-${idx}`}>{gap}</li>
            ))}
          </ul>
        </StatusBanner>
      ) : null}

      <div className="rwb-re-subtab-bar">
        <SegmentedControl
          label="生产视图"
          hideLegend
          size="sm"
          value={prodPanel}
          options={[
            { value: 'overview', label: '概览' },
            { value: 'collab', label: '协作与控制' },
            { value: 'quality', label: '质检审阅' },
            { value: 'delivery', label: '权限与交付' },
          ]}
          onChange={(val) => setProdPanel(val as 'overview' | 'collab' | 'quality' | 'delivery')}
        />
      </div>

      {prodPanel === 'collab' && (
        <div className="rwb-stack-md">
          <RunCollaborationSection runId={run.id} locked={isFinalized} />
          <RunProductionControlSection runId={run.id} />
        </div>
      )}

      {prodPanel === 'quality' && <RunQualityReviewSection runId={run.id} locked={isFinalized} />}

      {prodPanel === 'delivery' && (
        <div className="rwb-stack-md">
          <RunDeliveryExecutionSection runId={run.id} workflowId={detail.id} />
          <RunAccessCollabSection runId={run.id} locked={isFinalized} />
          <RunKnowledgeIngestSection runId={run.id} />
        </div>
      )}

      <details
        className="report-original-evidence"
        onToggle={(e) => {
          if ((e.target as HTMLDetailsElement).open && !briefPrompt) {
            void loadBrief(false);
          }
        }}
      >
        <summary>
          <ShellIcon name="chevronDown" className="report-evidence-chevron" />
          <span>查看本期完整任务包 Prompt（rwb-report-dispatch-v1）</span>
        </summary>
        <div className="rwb-stack-sm">
          {briefPrompt ? (
            <pre className="rwb-pre-code">{briefPrompt}</pre>
          ) : (
            <p className="rwb-muted-sm">{briefLoading ? '正在编译任务包…' : '展开自动加载任务包。'}</p>
          )}
        </div>
      </details>

      <RejectReviewModal
        open={rejectOpen}
        busy={busy}
        onClose={() => setRejectOpen(false)}
        onConfirm={(notes, redispatch) =>
          onReviewRun?.(run.id, { decision: 'reject', notes, redispatch })
        }
      />
    </div>
  );
}

function ConfigurationTab({
  detail,
  busy,
  onSaveSchedule,
  onSaveSpec,
  onUploadTemplate,
}: {
  detail: ReportProjectDetailModel;
  busy?: boolean;
  onSaveSchedule?: ReportsWorkspaceProps['onSaveSchedule'];
  onSaveSpec?: ReportsWorkspaceProps['onSaveSpec'];
  onUploadTemplate?: ReportsWorkspaceProps['onUploadTemplate'];
}) {
  const templateInputRef = useRef<HTMLInputElement | null>(null);
  const [configSection, setConfigSection] = useState<'spec' | 'orchestration' | 'governance' | 'delivery'>('spec');

  const [kind, setKind] = useState<'manual' | 'once' | 'daily' | 'weekly' | 'monthly'>(
    detail.schedule.kind,
  );
  const [dispatchMode, setDispatchMode] = useState<'mcp_pull' | 'webhook'>(
    detail.schedule.dispatchMode === 'webhook' ? 'webhook' : 'mcp_pull',
  );
  const [webhookUrl, setWebhookUrl] = useState(detail.schedule.webhookUrl || '');
  const [onceAt, setOnceAt] = useState(detail.schedule.onceAt);
  const [weekday, setWeekday] = useState(detail.schedule.weekday);
  const [dayOfMonth, setDayOfMonth] = useState(detail.schedule.dayOfMonth ?? 1);
  const [hour, setHour] = useState(detail.schedule.hour);
  const [minute, setMinute] = useState(detail.schedule.minute);
  const [enabled, setEnabled] = useState(detail.schedule.enabled);

  const [description, setDescription] = useState(detail.description || '');
  const [instituteGroup, setInstituteGroup] = useState(detail.instituteGroup || '');
  const [skillText, setSkillText] = useState((detail.skillIds || []).join(', '));
  const [toolsText, setToolsText] = useState((detail.datahubTools || []).join(', '));
  const [instructions, setInstructions] = useState(detail.instructions || '');
  const [formats, setFormats] = useState<string[]>(
    detail.deliveryFormats.length ? detail.deliveryFormats.map((f) => f.toLowerCase()) : ['html', 'md'],
  );
  const [blocksText, setBlocksText] = useState(detail.blocks.map((b) => b.title).join('\n'));
  const [stepDrafts, setStepDrafts] = useState<
    Array<{ id: string; title: string; stage: string; channelsText: string; instruction: string; targets: string[] }>
  >(() =>
    (detail.workflowSteps || []).map((s, idx) => ({
      id: s.id || `step_${idx + 1}`,
      title: s.title,
      stage: s.stage || 'custom',
      channelsText: (s.channels || []).join(', '),
      instruction: s.instruction || '',
      targets: s.targets || [],
    })),
  );
  const [stepsModified, setStepsModified] = useState(false);

  useEffect(() => {
    setKind(detail.schedule.kind);
    setDispatchMode(detail.schedule.dispatchMode === 'webhook' ? 'webhook' : 'mcp_pull');
    setWebhookUrl(detail.schedule.webhookUrl || '');
    setOnceAt(detail.schedule.onceAt);
    setWeekday(detail.schedule.weekday);
    setDayOfMonth(detail.schedule.dayOfMonth ?? 1);
    setHour(detail.schedule.hour);
    setMinute(detail.schedule.minute);
    setEnabled(detail.schedule.enabled);

    setDescription(detail.description || '');
    setInstituteGroup(detail.instituteGroup || '');
    setSkillText((detail.skillIds || []).join(', '));
    setToolsText((detail.datahubTools || []).join(', '));
    setInstructions(detail.instructions || '');
    setFormats(
      detail.deliveryFormats.length ? detail.deliveryFormats.map((f) => f.toLowerCase()) : ['html', 'md'],
    );
    setBlocksText(detail.blocks.map((b) => b.title).join('\n'));
    setStepDrafts(
      (detail.workflowSteps || []).map((s, idx) => ({
        id: s.id || `step_${idx + 1}`,
        title: s.title,
        stage: s.stage || 'custom',
        channelsText: (s.channels || []).join(', '),
        instruction: s.instruction || '',
        targets: s.targets || [],
      })),
    );
    setStepsModified(false);
  }, [detail.id, detail.currentVersion, detail.schedule]);

  const updateStepDraft = (
    idx: number,
    patch: Partial<{ title: string; channelsText: string; instruction: string }>,
  ) => {
    setStepsModified(true);
    setStepDrafts((prev) => prev.map((item, i) => (i === idx ? { ...item, ...patch } : item)));
  };

  const appendChannelPreset = (idx: number, preset: string) => {
    setStepsModified(true);
    setStepDrafts((prev) =>
      prev.map((item, i) => {
        if (i !== idx) return item;
        const current = item.channelsText
          .split(/[,\n，]+/)
          .map((s) => s.trim())
          .filter(Boolean);
        if (current.includes(preset)) return item;
        return { ...item, channelsText: [...current, preset].join(', ') };
      }),
    );
  };

  const moveStepDraft = (idx: number, dir: -1 | 1) => {
    const target = idx + dir;
    if (target < 0 || target >= stepDrafts.length) return;
    setStepsModified(true);
    setStepDrafts((prev) => {
      const next = [...prev];
      const [moved] = next.splice(idx, 1);
      next.splice(target, 0, moved);
      return next;
    });
  };

  const removeStepDraft = (idx: number) => {
    setStepsModified(true);
    setStepDrafts((prev) => prev.filter((_, i) => i !== idx));
  };

  const addStepDraft = () => {
    setStepsModified(true);
    setStepDrafts((prev) => [
      ...prev,
      {
        id: `step_${Date.now().toString(36).slice(-4)}_${prev.length + 1}`,
        title: '',
        stage: 'custom',
        channelsText: 'DataHub MCP, Web Search',
        instruction: '',
        targets: [],
      },
    ]);
  };

  const toggleFormat = (fmt: string) => {
    setFormats((prev) =>
      prev.includes(fmt) ? (prev.length > 1 ? prev.filter((item) => item !== fmt) : prev) : [...prev, fmt],
    );
  };

  const handleSaveSpec = async (e: React.FormEvent) => {
    e.preventDefault();
    const lines = blocksText
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean);
    const nextBlocks = lines.map((title, idx) => ({
      id: detail.blocks[idx]?.id || `sec_${idx + 1}`,
      title,
      kind: detail.blocks[idx]?.kind || (/表|清单|数据/.test(title) ? 'table' : 'narrative'),
      required: detail.blocks[idx]?.required ?? true,
      source_refs: detail.blocks[idx]?.sourceRefs || [],
    }));
    const nextWorkflow = stepsModified
      ? {
          steps: stepDrafts
            .filter((s) => s.title.trim())
            .map((s, idx) => ({
              id: s.id || `step_${idx + 1}`,
              title: s.title.trim(),
              type: s.stage || 'custom',
              stage: s.stage || 'custom',
              channels: s.channelsText
                .split(/[,\n，]+/)
                .map((c) => c.trim())
                .filter(Boolean),
              instruction: s.instruction.trim(),
              ...(s.targets.length ? { targets: s.targets } : {}),
            })),
        }
      : undefined;
    await onSaveSpec?.(
      detail.id,
      {
        description: description.trim(),
        institute_group: instituteGroup,
        execution_mode: 'external_harness',
        skill_ids: skillText
          .split(/[,\n，]+/)
          .map((s) => s.trim())
          .filter(Boolean),
        datahub_tools: toolsText
          .split(/[,\n，]+/)
          .map((s) => s.trim())
          .filter(Boolean),
        instructions: instructions.trim(),
        blocks: nextBlocks,
        delivery: {
          formats,
        },
      },
      { publish: true, workflow: nextWorkflow },
    );
  };

  return (
    <div className="rwb-stack-md">
      <div className="rwb-re-subtab-bar">
        <SegmentedControl
          label="配置分组"
          hideLegend
          size="sm"
          value={configSection}
          options={[
            { value: 'spec', label: '基础规范与日程' },
            { value: 'orchestration', label: '编排与控制' },
            { value: 'governance', label: '质检与权限' },
            { value: 'delivery', label: '入库与交付' },
          ]}
          onChange={(val) =>
            setConfigSection(val as 'spec' | 'orchestration' | 'governance' | 'delivery')
          }
        />
      </div>

      {configSection === 'orchestration' && (
        <div className="rwb-stack-md">
          <WorkflowOrchestrationSection
            workflowId={detail.id}
            blocks={detail.blocks.map((b, i) => ({ id: b.id || `sec_${i + 1}`, title: b.title }))}
          />
          <WorkflowProductionControlSection workflowId={detail.id} />
        </div>
      )}

      {configSection === 'governance' && (
        <div className="rwb-stack-md">
          <WorkflowQualityPolicySection workflowId={detail.id} />
          <WorkflowAccessPolicySection workflowId={detail.id} />
        </div>
      )}

      {configSection === 'delivery' && (
        <div className="rwb-stack-md">
          <WorkflowDeliveryPlansSection workflowId={detail.id} />
          <WorkflowKnowledgePolicySection workflowId={detail.id} />
        </div>
      )}

      {configSection === 'spec' && (
    <div className="rwb-rep-config-grid">
      <section className="rwb-rep-pane">
        <header className="rwb-rep-pane-head">
          <div>
            <h3>定时调度与外部接入</h3>
            <span className="rwb-muted-sm">
              {detail.schedule.enabled
                ? `${detail.schedule.kind} · ${detail.schedule.dispatchMode === 'webhook' ? 'Webhook' : 'MCP 拉取'}${detail.schedule.nextRunAtLabel ? ` · 下次 ${detail.schedule.nextRunAtLabel}` : ''}`
                : '当前仅手动派发'}
            </span>
          </div>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => void copyText(CODEX_CRON_PROMPT, 'Codex 定时 Prompt')}
          >
            <ShellIcon name="copy" />
            <span>复制定时 Prompt</span>
          </Button>
        </header>

        <form
          className="report-schedule-form"
          data-report-schedule-form={detail.id}
          onSubmit={(e) => {
            e.preventDefault();
            onSaveSchedule?.(detail.id, {
              kind,
              onceAt: kind === 'once' ? onceAt : undefined,
              weekday: kind === 'weekly' ? weekday : undefined,
              dayOfMonth: kind === 'monthly' ? dayOfMonth : undefined,
              hour: ['daily', 'weekly', 'monthly'].includes(kind) ? hour : undefined,
              minute: ['daily', 'weekly', 'monthly'].includes(kind) ? minute : undefined,
              timezone: 'Asia/Shanghai',
              enabled: kind !== 'manual' && enabled,
              dispatchMode,
              webhookUrl: dispatchMode === 'webhook' ? webhookUrl.trim() : undefined,
            });
          }}
        >
          <div className="rwb-report-form-grid">
            <label className="rwb-field">
              <span>周期</span>
              <Select
                name="kind"
                value={kind}
                onChange={(e) =>
                  setKind(e.target.value as 'manual' | 'once' | 'daily' | 'weekly' | 'monthly')
                }
              >
                <option value="manual">仅手动</option>
                <option value="daily">每日</option>
                <option value="weekly">每周</option>
                <option value="monthly">每月</option>
                <option value="once">一次性</option>
              </Select>
            </label>
            <label className="rwb-field">
              <span>调度方式</span>
              <Select
                name="dispatch_mode"
                value={dispatchMode}
                onChange={(e) => setDispatchMode(e.target.value as 'mcp_pull' | 'webhook')}
              >
                <option value="mcp_pull">MCP 定时拉取（Codex 推荐）</option>
                <option value="webhook">Webhook 自动推送</option>
              </Select>
            </label>
          </div>

          {kind === 'once' ? (
            <label className="rwb-field">
              <span>执行时间</span>
              <input
                type="datetime-local"
                name="once_at"
                value={onceAt}
                onChange={(e) => setOnceAt(e.target.value)}
              />
            </label>
          ) : null}

          {kind === 'weekly' ? (
            <label className="rwb-field">
              <span>星期</span>
              <Select
                name="weekday"
                value={String(weekday)}
                onChange={(e) => setWeekday(Number(e.target.value))}
              >
                {WEEKDAYS.map((lbl, idx) => (
                  <option key={lbl} value={String(idx)}>
                    {lbl}
                  </option>
                ))}
              </Select>
            </label>
          ) : null}

          {kind === 'monthly' ? (
            <label className="rwb-field">
              <span>每月几号</span>
              <input
                type="number"
                name="day_of_month"
                min={1}
                max={31}
                value={dayOfMonth}
                onChange={(e) => setDayOfMonth(Number(e.target.value))}
              />
            </label>
          ) : null}

          {['daily', 'weekly', 'monthly'].includes(kind) ? (
            <div className="rwb-report-form-grid">
              <label className="rwb-field">
                <span>小时（北京时间）</span>
                <input
                  type="number"
                  name="hour"
                  min={0}
                  max={23}
                  value={hour}
                  onChange={(e) => setHour(Number(e.target.value))}
                />
              </label>
              <label className="rwb-field">
                <span>分钟</span>
                <input
                  type="number"
                  name="minute"
                  min={0}
                  max={59}
                  value={minute}
                  onChange={(e) => setMinute(Number(e.target.value))}
                />
              </label>
            </div>
          ) : null}

          {dispatchMode === 'webhook' ? (
            <label className="rwb-field">
              <span>外部 Harness Webhook URL</span>
              <input
                className="rwb-input"
                type="url"
                placeholder="https://your-harness-agent.example/dispatch"
                value={webhookUrl}
                onChange={(e) => setWebhookUrl(e.target.value)}
              />
            </label>
          ) : null}

          {kind !== 'manual' ? (
            <ToggleSwitch
              label="启用定时日程（到期后通过 MCP 暴露或 Webhook 推单，RWB 不在本地执行）"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
            />
          ) : null}

          <div className="rwb-action-row">
            <Button type="submit" size="sm" variant="secondary" disabled={busy}>
              保存调度
            </Button>
          </div>
        </form>

        <div className="rwb-rep-subblock">
          <header className="rwb-rep-pane-head">
            <h3>模板与参考资产</h3>
            <div>
              <input
                ref={templateInputRef}
                type="file"
                hidden
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) {
                    void onUploadTemplate?.(detail.id, file, 'templates');
                    e.target.value = '';
                  }
                }}
              />
              <Button
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() => templateInputRef.current?.click()}
              >
                <ShellIcon name="shareUp" />
                <span>上传模板</span>
              </Button>
            </div>
          </header>
          {detail.resources.length ? (
            <ul className="rwb-resource-list">
              {detail.resources.map((res, idx) => (
                <li key={`${res.path}-${idx}`} className={res.excluded ? 'resource-excluded' : ''}>
                  <div className="rwb-action-row">
                    <span className="rwb-muted-sm">{res.roleLabel}</span>
                    <strong className="rwb-mono-sm">{res.path}</strong>
                  </div>
                  <div className="rwb-action-row">
                    <span className="rwb-muted-sm rwb-mono-num">{res.sizeLabel}</span>
                    {res.downloadUrl ? (
                      <a className="rwb-rep-inline-btn" href={sanitizeHref(res.downloadUrl)}>
                        下载
                      </a>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="rwb-muted-sm">尚未上传固定模板或映射表。上传后将自动随任务包提供给外部 Agent。</p>
          )}
        </div>

        {detail.workbookPolicies.length ? (
          <div className="rwb-rep-subblock">
            <header className="rwb-rep-pane-head">
              <h3>Excel 底稿刷新契约</h3>
              <span className="rwb-muted-sm rwb-mono-num">{detail.workbookPolicies.length} 份</span>
            </header>
            <div className="rwb-rep-content-rows">
              {detail.workbookPolicies.map((pol) => (
                <div key={pol.workbook} className="rwb-rep-content-row">
                  <div className="rwb-rep-content-main">
                    <strong className="rwb-mono-sm">{pol.name || pol.workbook}</strong>
                    <span className="rwb-rep-ch-chip">{pol.providersText}</span>
                  </div>
                  <div className="rwb-rep-content-meta rwb-mono-num">
                    {pol.requiredCellCount ? <span>必检 {pol.requiredCellCount} 格</span> : <span>图表刷新</span>}
                    {pol.requiredDateCell ? <span>日期 {pol.requiredDateCell}</span> : null}
                    {pol.stabilityChecks ? <span>稳定校验 {pol.stabilityChecks} 次</span> : null}
                  </div>
                </div>
              ))}
            </div>
          </div>
        ) : null}
      </section>

      <section className="rwb-rep-pane rwb-rep-pane-side">
        <header className="rwb-rep-pane-head">
          <h3>报告规范与章节大纲</h3>
        </header>
        <form className="rwb-stack-sm" onSubmit={(e) => void handleSaveSpec(e)}>
          <label className="rwb-field">
            <span>报告说明</span>
            <input
              className="rwb-input"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <div className="rwb-report-form-grid">
            <label className="rwb-field">
              <span>归属研究组</span>
              <Select value={instituteGroup} onChange={(e) => setInstituteGroup(e.target.value)}>
                {GROUP_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </Select>
            </label>
            <div className="rwb-field">
              <span>必需交付格式</span>
              <div className="rwb-action-row">
                {FORMAT_OPTIONS.map((fmt) => {
                  const active = formats.includes(fmt);
                  return (
                    <Button
                      key={fmt}
                      size="sm"
                      variant={active ? 'secondary' : 'ghost'}
                      pressed={active}
                      onClick={() => toggleFormat(fmt)}
                    >
                      {fmt.toUpperCase()}
                    </Button>
                  );
                })}
              </div>
            </div>
          </div>
          <div className="rwb-report-form-grid">
            <label className="rwb-field">
              <span>绑定 Skill ID</span>
              <input
                className="rwb-input rwb-mono-sm"
                placeholder="逗号分隔"
                value={skillText}
                onChange={(e) => setSkillText(e.target.value)}
              />
            </label>
            <label className="rwb-field">
              <span>优先 DataHub 工具</span>
              <input
                className="rwb-input rwb-mono-sm"
                placeholder="逗号分隔"
                value={toolsText}
                onChange={(e) => setToolsText(e.target.value)}
              />
            </label>
          </div>
          <div className="rwb-rep-step-editor">
            <div className="rwb-rep-step-editor-head">
              <span>执行步骤编排（workflow.yaml）</span>
              <button type="button" className="rwb-rep-inline-btn" onClick={addStepDraft}>
                + 添加步骤
              </button>
            </div>
            {stepDrafts.length ? (
              <div className="rwb-rep-step-editor-list">
                {stepDrafts.map((step, idx) => (
                  <div key={step.id} className="rwb-rep-step-editor-row">
                    <div className="rwb-rep-step-editor-bar">
                      <span className="rwb-mono-num rwb-muted-sm">
                        {String(idx + 1).padStart(2, '0')}
                      </span>
                      <input
                        className="rwb-input"
                        placeholder="步骤名称，如：刷新 Excel Wind 底稿"
                        value={step.title}
                        onChange={(e) => updateStepDraft(idx, { title: e.target.value })}
                      />
                      <div className="rwb-rep-step-editor-ops">
                        <button
                          type="button"
                          className="rwb-rep-inline-btn"
                          disabled={idx === 0}
                          aria-label="上移步骤"
                          onClick={() => moveStepDraft(idx, -1)}
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          className="rwb-rep-inline-btn"
                          disabled={idx === stepDrafts.length - 1}
                          aria-label="下移步骤"
                          onClick={() => moveStepDraft(idx, 1)}
                        >
                          ↓
                        </button>
                        <button
                          type="button"
                          className="rwb-rep-inline-btn"
                          aria-label="删除步骤"
                          onClick={() => removeStepDraft(idx)}
                        >
                          删
                        </button>
                      </div>
                    </div>
                    <input
                      className="rwb-input rwb-mono-sm"
                      placeholder="涉及通道/工具（逗号分隔，如：Wind Excel, Web Search, 知识库检索）"
                      value={step.channelsText}
                      onChange={(e) => updateStepDraft(idx, { channelsText: e.target.value })}
                    />
                    <div className="rwb-rep-preset-row">
                      {STEP_CHANNEL_PRESETS.map((preset) => (
                        <button
                          key={preset}
                          type="button"
                          className="rwb-rep-preset-btn"
                          onClick={() => appendChannelPreset(idx, preset)}
                        >
                          +{preset}
                        </button>
                      ))}
                    </div>
                    <textarea
                      className="rwb-textarea"
                      rows={2}
                      placeholder="说明这一步需要拉取哪些数据、更新哪些图表/表格或执行哪些校验"
                      value={step.instruction}
                      onChange={(e) => updateStepDraft(idx, { instruction: e.target.value })}
                    />
                  </div>
                ))}
              </div>
            ) : (
              <p className="rwb-muted-sm">暂未自定义步骤，将按章节大纲与工具自动生成默认流水线。</p>
            )}
          </div>

          <label className="rwb-field">
            <span>章节大纲（每行一节）</span>
            <textarea
              className="rwb-textarea"
              rows={5}
              value={blocksText}
              onChange={(e) => setBlocksText(e.target.value)}
            />
          </label>
          <label className="rwb-field">
            <span>固定口径与写作规范</span>
            <textarea
              className="rwb-textarea"
              rows={3}
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
            />
          </label>
          <div className="rwb-action-row">
            <Button type="submit" size="sm" variant={detail.currentVersion ? 'secondary' : 'primary'} disabled={busy}>
              {detail.currentVersion ? '保存并发布新版本' : '保存并发布 v1'}
            </Button>
          </div>
        </form>

        <div className="rwb-rep-subblock">
          <header className="rwb-rep-pane-head">
            <h3>不可变版本</h3>
          </header>
          {detail.versions.length ? (
            <div className="rwb-stack-xs">
              {detail.versions.map((v) => (
                <div key={v.version} className="rwb-list-row rwb-report-hairline-row">
                  <strong className="rwb-mono-num">v{v.version}</strong>
                  <span className="rwb-muted-sm">
                    {v.current ? '当前生效 · ' : ''}
                    {v.published ? '已发布' : '未发布'}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="rwb-muted-sm">尚无已发布版本。</p>
          )}
        </div>
      </section>
    </div>
      )}
    </div>
  );
}

function HistoryTab({
  detail,
  busy,
  onSelectRun,
  onCancelRun,
}: {
  detail: ReportProjectDetailModel;
  busy?: boolean;
  onSelectRun?: (runId: string) => void;
  onCancelRun?: (runId: string) => void;
}) {
  return (
    <div className="rwb-rep-split">
      <section className="rwb-rep-pane">
        <header className="rwb-rep-pane-head">
          <h3>历期生产与定稿记录</h3>
          <span className="rwb-muted-sm rwb-mono-num">{detail.runs.length}</span>
        </header>
        {detail.runs.length ? (
          <div className="rwb-stack-xs">
            {detail.runs.map((run) => (
              <div key={run.id} className="rwb-list-row rwb-report-hairline-row">
                <div className="rwb-stack-xs">
                  <div className="rwb-action-row">
                    <strong className="rwb-mono-num">{run.periodLabel}</strong>
                    <span className="rwb-muted-sm">{run.statusLabel}</span>
                    {run.finalizationStatus === 'finalized' ? (
                      <Badge size="sm" tone="success">
                        正式定稿
                      </Badge>
                    ) : null}
                  </div>
                  <span className="rwb-muted-sm rwb-mono-num">
                    {[
                      `v${run.version}`,
                      run.agentName || run.trigger,
                      `${run.artifacts.length} 文件`,
                      run.updatedAtLabel,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </span>
                </div>
                <div className="rwb-action-row">
                  {run.canCancel ? (
                    <button
                      type="button"
                      className="rwb-rep-inline-btn"
                      disabled={busy}
                      data-cancel-report-run={run.id}
                      onClick={() => onCancelRun?.(run.id)}
                    >
                      取消
                    </button>
                  ) : null}
                  <a
                    className="rwb-rep-enter-link"
                    data-report-workflow-detail={detail.id}
                    href={sanitizeHref(reportHref(detail.id, 'production', run.id))}
                    onClick={() => onSelectRun?.(run.id)}
                  >
                    <span>查看</span>
                    <ShellIcon name="chevronRight" />
                  </a>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="rwb-muted-sm">尚无生产记录。</p>
        )}
      </section>

      <aside className="rwb-rep-pane rwb-rep-pane-side">
        <header className="rwb-rep-pane-head">
          <h3>历史只读归档</h3>
          <span className="rwb-muted-sm rwb-mono-num">{detail.historicalArtifacts.length}</span>
        </header>
        {detail.historicalArtifacts.length ? (
          <div className="rwb-stack-xs">
            {detail.historicalArtifacts.map((art, idx) => (
              <div key={`${art.name}-${idx}`} className="rwb-list-row rwb-report-hairline-row">
                <strong data-tooltip={art.name}>{art.name}</strong>
                <span className="rwb-muted-sm rwb-mono-num">{art.sizeLabel}</span>
              </div>
            ))}
          </div>
        ) : (
          <p className="rwb-muted-sm">尚无历史迁移归档文件。</p>
        )}
      </aside>
    </div>
  );
}

const LOGIC_DRAFT_HANDOFF_KEY = 'rwb.reports.logic_draft_handoff.v1';

interface LogicDraftHandoffPayload {
  draft_id?: string;
  source?: string;
  title: string;
  target_kind?: string;
  target_id?: string;
  symbol?: string;
  markdown?: string;
  content?: string;
  summary?: string;
  sections?: Array<string | { title?: string; heading?: string }>;
  as_of_date?: string;
  generated_at?: string;
  created_at?: string;
}

function parseDraftHandoffRaw(raw: string | null): LogicDraftHandoffPayload | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Record<string, unknown> | null;
    if (!parsed || typeof parsed !== 'object') return null;
    const source = parsed.source ? String(parsed.source) : undefined;
    const isStrategy = source === 'strategy_workbench';
    const isFinGPT = source === 'fingpt_harness';
    const title = String(parsed.title || '').trim();
    const markdown = String(parsed.markdown ?? parsed.content ?? '').trim();
    if (!title && !markdown) return null;
    return {
      draft_id: parsed.draft_id ? String(parsed.draft_id) : undefined,
      source,
      title: title || (isFinGPT ? '来自 FinGPT 的研究报告草稿' : isStrategy ? '来自策略工作台的配置周报草稿' : '来自 Logic OS 的研报草稿'),
      target_kind: parsed.target_kind ? String(parsed.target_kind) : undefined,
      target_id: parsed.target_id ? String(parsed.target_id) : undefined,
      symbol: parsed.symbol ? String(parsed.symbol) : undefined,
      markdown: markdown || title,
      summary: parsed.summary ? String(parsed.summary).trim() : undefined,
      sections: Array.isArray(parsed.sections)
        ? (parsed.sections as LogicDraftHandoffPayload['sections'])
        : undefined,
      as_of_date: parsed.as_of_date ? String(parsed.as_of_date) : undefined,
      generated_at: parsed.generated_at ? String(parsed.generated_at) : undefined,
      created_at: parsed.created_at ? String(parsed.created_at) : undefined,
    };
  } catch {
    return null;
  }
}

function readLogicDraftHandoff(): LogicDraftHandoffPayload | null {
  if (typeof window === 'undefined') return null;
  let localDraft: LogicDraftHandoffPayload | null = null;
  let sessionDraft: LogicDraftHandoffPayload | null = null;
  try {
    localDraft = parseDraftHandoffRaw(window.localStorage?.getItem(LOGIC_DRAFT_HANDOFF_KEY) ?? null);
  } catch {
    localDraft = null;
  }
  try {
    sessionDraft = parseDraftHandoffRaw(window.sessionStorage?.getItem(LOGIC_DRAFT_HANDOFF_KEY) ?? null);
  } catch {
    sessionDraft = null;
  }
  if (localDraft && sessionDraft) {
    const localTs = Date.parse(localDraft.generated_at || localDraft.created_at || '') || 0;
    const sessionTs = Date.parse(sessionDraft.generated_at || sessionDraft.created_at || '') || 0;
    return localTs >= sessionTs ? localDraft : sessionDraft;
  }
  return localDraft || sessionDraft;
}

function summarizeLogicDraft(draft: LogicDraftHandoffPayload): string {
  if (draft.summary) return draft.summary;
  const parts: string[] = [];
  if (draft.as_of_date) parts.push(`截至 ${draft.as_of_date}`);
  if (draft.symbol) parts.push(`标的 ${draft.symbol}`);
  if (draft.sections?.length) parts.push(`含 ${draft.sections.length} 个结构化章节`);
  const firstBodyLine = (draft.markdown || '')
    .split(/\r?\n/)
    .map((line) => line.replace(/^#+\s*/, '').replace(/^[-*]\s*/, '').trim())
    .find((line) => line.length >= 6 && line !== draft.title);
  if (firstBodyLine) {
    parts.push(firstBodyLine.length > 90 ? `${firstBodyLine.slice(0, 90)}…` : firstBodyLine);
  }
  if (draft.source === 'fingpt_harness') {
    return parts.join(' · ') || '已从 FinGPT 带入研究报告草稿，可直接预览、复制或填入新建报告。';
  }
  if (draft.source === 'strategy_workbench') {
    return parts.join(' · ') || '已从策略工作台带入配置周报草稿，可直接预览、复制或填入新建报告。';
  }
  return parts.join(' · ') || '已从 Logic OS 带入结构化研报草稿，可直接复制或填入新建报告。';
}

export function ReportsWorkspace(props: ReportsWorkspaceComponentProps) {
  const currentAccount = (
    globalThis as {
      __RWB_ACCOUNT__?: { id?: string; username?: string; role?: string; primary?: boolean };
    }
  ).__RWB_ACCOUNT__;
  const isAdmin = currentAccount?.role === 'admin';
  const topView = props.reportView || (props.projectId ? 'workflows' : 'desk');
  const library = ['library', 'local', 'team'].includes(topView);
  const subView = topView === 'library' && !props.allowed ? 'local' : topView;
  const base = readReportsBasePath();
  const navigateView = (view: string) => {
    window.location.hash = view === 'desk' ? '#/reports' : '#/reports?view=' + view;
  };
  const [dispatchOpen, setDispatchOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<ReportProjectSummary | null>(null);
  const [mcpGuideOpen, setMcpGuideOpen] = useState(false);
  const [templateCreatePreset, setTemplateCreatePreset] = useState<ReportCreatePreset | null>(null);
  const [templateSubTab, setTemplateSubTab] = useState<'smart' | 'rules' | 'team'>('smart');
  const [deskMode, setDeskMode] = useState<'all' | 'todo'>('all');
  const [deskCounts, setDeskCounts] = useState<{ all?: number; todo?: number }>({});
  const handleCountsChange = useCallback((next: { all: number; todo: number }) => {
    setDeskCounts((prev) =>
      prev.all === next.all && prev.todo === next.todo ? prev : next,
    );
  }, []);
  const [navCreateOpen, setNavCreateOpen] = useState(false);
  const [deskCreateTick, setDeskCreateTick] = useState(0);
  const [logicDraft, setLogicDraft] = useState<LogicDraftHandoffPayload | null>(() =>
    readLogicDraftHandoff(),
  );
  const [logicDraftPreviewOpen, setLogicDraftPreviewOpen] = useState(false);

  useEffect(() => {
    const syncLogicDraft = () => {
      const next = readLogicDraftHandoff();
      if (next) setLogicDraft(next);
    };
    syncLogicDraft();
    if (typeof window === 'undefined') return;
    const onHashChange = () => {
      if (
        window.location.hash.startsWith('#/reports') ||
        window.location.hash.includes('from=logic') ||
        window.location.hash.includes('from=strategy') ||
        window.location.hash.includes('from=fingpt')
      ) {
        syncLogicDraft();
      }
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const dismissLogicDraft = () => {
    setLogicDraft(null);
    setLogicDraftPreviewOpen(false);
    if (typeof window !== 'undefined') {
      try {
        window.localStorage?.removeItem(LOGIC_DRAFT_HANDOFF_KEY);
      } catch {
        // Ignore storage errors.
      }
      try {
        window.sessionStorage?.removeItem(LOGIC_DRAFT_HANDOFF_KEY);
      } catch {
        // Ignore storage errors.
      }
    }
  };

  const applyLogicDraftToCreate = () => {
    if (!logicDraft) return;
    const draftMarkdown = logicDraft.markdown || logicDraft.content || logicDraft.title;
    const isStrategyDraft = logicDraft.source === 'strategy_workbench';
    if (props.allowed) {
      setTemplateCreatePreset({
        mode: 'template',
        templateId: logicDraft.draft_id || (isStrategyDraft ? 'strategy-workbench-draft' : 'logic-os-draft'),
        templateTitle: logicDraft.title,
        templateContent: draftMarkdown,
      });
    } else {
      setLogicDraftPreviewOpen(true);
    }
  };

  const allItems = props.allItems?.length ? props.allItems : props.items;
  const detail = props.detail;
  const activeId = props.projectId || detail?.id || allItems[0]?.id || '';
  const tab = props.activeTab;

  // Full-viewport immersive Document Studio (no outer nav tree; ReportEditor owns left outline + canvas + AI companion)
  if (props.reportEditor && props.allowed) {
    return (
      <section
        className="report-workspace rwb-reports-workspace rwb-rep-editor-root"
        data-rwb-react-reports="true"
        data-report-workspace=""
        aria-label="研报文档工作室"
      >
        {props.error && <StatusBanner tone="danger">{props.error}</StatusBanner>}
        <ReportDesk
          projects={allItems}
          editorId={props.selectedRunId}
          projectId={props.projectId}
          base={base}
          refresh={props.onRefresh}
        />
      </section>
    );
  }

  const activeNavKey: ReportNavKey =
    topView === 'desk'
      ? deskMode === 'todo'
        ? 'todo'
        : 'all'
      : subView === 'local'
        ? 'local'
        : topView === 'team'
          ? 'team'
          : library
            ? 'knowledge'
            : topView === 'templates'
              ? templateSubTab === 'rules'
                ? 'templates_rules'
                : templateSubTab === 'team' || !props.allowed
                  ? 'templates_team'
                  : 'templates_smart'
              : activeId
                ? `series:${activeId}`
                : 'all';

  const handleSelectNav = (key: ReportNavKey) => {
    if (key === 'all') {
      setDeskMode('all');
      navigateView('desk');
      return;
    }
    if (key === 'todo') {
      setDeskMode('todo');
      navigateView('desk');
      return;
    }
    if (key === 'knowledge') {
      navigateView('library');
      return;
    }
    if (key === 'local') {
      navigateView('local');
      return;
    }
    if (key === 'team') {
      navigateView('team');
      return;
    }
    if (key === 'templates_smart') {
      setTemplateSubTab('smart');
      navigateView('templates');
      return;
    }
    if (key === 'templates_rules') {
      setTemplateSubTab('rules');
      navigateView('templates');
      return;
    }
    if (key === 'templates_team') {
      setTemplateSubTab('team');
      navigateView('templates');
      return;
    }
    if (key.startsWith('series:')) {
      const id = key.slice('series:'.length);
      if (props.onSelectProject) {
        props.onSelectProject(id);
      } else if (typeof window !== 'undefined') {
        window.location.hash = reportHref(id, 'production');
      }
    }
  };

  const handleOpenCreate = () => {
    if (topView === 'desk' || subView === 'library') {
      setDeskCreateTick((n) => n + 1);
    } else {
      setNavCreateOpen(true);
    }
  };

  const handleQuickCreateSeries = props.onQuickCreate
    ? async (name: string) => {
        const id = slugifyId(name) || `report-${Date.now().toString(36)}`;
        await props.onQuickCreate?.({ workflow_id: id, name });
      }
    : undefined;

  const copyWorkflowBrief = async () => {
    if (!detail) return;
    const brief = await props.onFetchBrief?.(detail.id, props.selectedRunId);
    if (brief?.clipboard_prompt) {
      await copyText(brief.clipboard_prompt, '报告生产任务包');
    }
  };

  const noticeNodes = (
    <>
      {(props.notices || []).map((n, idx) => (
        <StatusBanner key={n.id || `rep-notice-${idx}`} tone={toTone(n.tone)}>
          {n.text}
        </StatusBanner>
      ))}
      {props.error ? (
        <StatusBanner
          tone="danger"
          actions={
            <Button size="sm" data-refresh-report-workspace="" onClick={props.onRefresh}>
              重试
            </Button>
          }
        >
          {props.error}
        </StatusBanner>
      ) : null}
    </>
  );

  let mainContent: React.ReactNode;

  if (topView === 'desk' || subView === 'library') {
    mainContent = props.allowed ? (
      <>
        {props.error && <StatusBanner tone="danger">{props.error}</StatusBanner>}
        <ReportDesk
          projects={allItems}
          library={library}
          todoOnly={!library && deskMode === 'todo'}
          projectId={props.projectId}
          base={base}
          refresh={props.onRefresh}
          externalCreateTrigger={deskCreateTick}
          onCountsChange={handleCountsChange}
        />
      </>
    ) : (
      <LocalReportsSection onPublishedToTeam={() => navigateView('team')} />
    );
  } else if (subView === 'local') {
    mainContent = (
      <div className="rwb-rd-shell rwb-stack-md">
        <LocalReportsSection onPublishedToTeam={() => navigateView('team')} />
      </div>
    );
  } else if (topView === 'team') {
    mainContent = (
      <div className="rwb-rd-shell rwb-stack-md">
        <TeamReportsSection
          isAdmin={isAdmin}
          currentUserId={currentAccount?.id}
          currentUsername={currentAccount?.username}
        />
      </div>
    );
  } else if (topView === 'templates') {
    const activeTplTab = props.allowed ? templateSubTab : 'team';
    mainContent =
      activeTplTab === 'smart' && props.allowed ? (
        <ReportTemplateLibrary
          base={base}
          projects={allItems}
          onCreatedDraft={(created: Period) => {
            props.onRefresh?.();
            const params = new URLSearchParams({ run: created.id, tab: 'production', view: 'edit' });
            window.location.hash = `#/reports/${encodeURIComponent(created.workflow)}?${params.toString()}`;
          }}
        />
      ) : activeTplTab === 'rules' && props.allowed ? (
        <div className="rwb-rd-shell rwb-stack-md" aria-label="风格与长期规则">
          <header className="rwb-rd-page-head">
            <div className="rwb-rd-page-title">
              <h1>风格与长期规则</h1>
            </div>
          </header>
          <ReportStyleRulesPanel base={base} />
        </div>
      ) : (
        <div className="rwb-rd-shell rwb-stack-md" aria-label="智能模板库 · 团队只读模板">
          <SharedReportTemplatesSection
            isAdmin={isAdmin}
            canCreate={props.allowed}
            onUseTemplate={(tpl) =>
              setTemplateCreatePreset({
                mode: 'template',
                templateId: tpl.id,
                templateTitle: tpl.title,
                templateContent: tpl.content,
              })
            }
          />
        </div>
      );
  } else if (!props.allowed) {
    mainContent = (
      <div className="rwb-sticky-page-head">
        <StateView variant="empty" title="暂无报告工作流管理权限">
          <p>当前账户没有固定报告工作流权限。</p>
        </StateView>
      </div>
    );
  } else if (props.invalid) {
    mainContent = (
      <div className="rwb-sticky-page-head">
        <StateView
          variant="empty"
          title="报告地址无效"
          action={
            <Button size="sm" variant="secondary" onClick={() => handleSelectNav('all')}>
              返回全部报告
            </Button>
          }
        >
          <p>请从左侧导航重新选择报告或定期系列。</p>
        </StateView>
      </div>
    );
  } else if (Boolean(props.projectId && (!detail || detail.id !== props.projectId)) && !props.loading) {
    mainContent = (
      <div className="rwb-sticky-page-head rwb-stack-sm">
        {noticeNodes}
        <StateView
          variant="empty"
          title="报告项目不存在或不可访问"
          action={
            <Button size="sm" variant="secondary" onClick={() => handleSelectNav('all')}>
              返回全部报告
            </Button>
          }
        />
      </div>
    );
  } else if (!allItems.length && !props.loading && !detail) {
    mainContent = (
      <div className="rwb-stack-sm">
        {noticeNodes}
        <StateView
          variant="empty"
          title="尚无定期报告系列"
          action={
            <Button variant="primary" size="sm" onClick={() => setNavCreateOpen(true)}>
              新建报告
            </Button>
          }
        >
          <p>点击左侧「定期系列 +」创建定期报告，或直接新建一份专题研报。</p>
        </StateView>
      </div>
    );
  } else if (!detail) {
    mainContent = <StateView variant="loading" layout="detail" title="正在读取定期系列…" />;
  } else {
    const activeSummary = allItems.find((it) => it.id === detail.id) || null;
    mainContent = (
      <div className="rwb-rd-shell rwb-stack-md">
        {noticeNodes}
        <header className="rwb-sticky-page-head rwb-rd-series-head">
          <div className="rwb-rd-series-top">
            <div className="rwb-rd-page-title">
              <h1>{detail.name}</h1>
              {detail.currentVersion ? (
                <span className="rwb-rd-page-count rwb-mono-num">v{detail.currentVersion}</span>
              ) : null}
            </div>
            <div className="rwb-action-row">
              <Button size="sm" variant="ghost" onClick={() => setMcpGuideOpen(true)}>
                <ShellIcon name="terminal" />
                <span>MCP 接入</span>
              </Button>
              <Button size="sm" variant="ghost" disabled={props.busy} onClick={() => void copyWorkflowBrief()}>
                <ShellIcon name="copy" />
                <span>复制任务包</span>
              </Button>
              <RefreshButton
                size="sm"
                iconOnly
                label="刷新状态"
                loading={Boolean(props.loading)}
                disabled={props.busy || props.loading}
                data-refresh-report-workspace=""
                onClick={props.onRefresh}
              />
              {activeSummary && props.onDeleteWorkflow && (
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label="删除系列"
                  data-tooltip="删除该定期系列"
                  disabled={props.busy}
                  onClick={() => setDeleteTarget(activeSummary)}
                >
                  <ShellIcon name="trash" />
                </Button>
              )}
              <Button
                size="sm"
                variant={
                  tab === 'production' &&
                  (detail.runs.find((r) => r.id === props.selectedRunId) || detail.runs[0])
                    ?.status === 'awaiting_review'
                    ? 'secondary'
                    : 'primary'
                }
                data-report-trigger=""
                disabled={props.busy || props.loading || !detail.ready}
                onClick={() => setDispatchOpen(true)}
              >
                <span>派发本期</span>
              </Button>
            </div>
          </div>

          <nav className="rwb-rep-detail-tabs" role="tablist" aria-label="报告栏目">
            {(
              [
                ['production', '本期与审阅'],
                ['configuration', '规范与步骤'],
                ['history', '历史归档'],
              ] as const
            ).map(([key, label]) => {
              const active = tab === key;
              return (
                <a
                  key={key}
                  role="tab"
                  aria-selected={active}
                  aria-current={active ? 'page' : undefined}
                  href={sanitizeHref(reportHref(detail.id, key, props.selectedRunId))}
                  className={`rwb-rep-detail-tab${active ? ' is-active' : ''}`}
                  onClick={(e) => {
                    if (props.onTabChange) {
                      e.preventDefault();
                      props.onTabChange(key);
                    }
                  }}
                >
                  <span>{label}</span>
                  {key === 'history' && detail.runs.length ? (
                    <span className="rwb-rep-tab-count rwb-mono-num">{detail.runs.length}</span>
                  ) : null}
                </a>
              );
            })}
          </nav>
        </header>

        {tab === 'production' ? (
          <ProductionTab
            detail={detail}
            selectedRunId={props.selectedRunId}
            busy={props.busy}
            onSelectRun={props.onSelectRun}
            onCancelRun={props.onCancelRun}
            onUploadArtifact={props.onUploadArtifact}
            onReviewRun={props.onReviewRun}
            onFetchBrief={props.onFetchBrief}
            onOpenDispatch={() => setDispatchOpen(true)}
          />
        ) : tab === 'configuration' ? (
          <ConfigurationTab
            detail={detail}
            busy={props.busy}
            onSaveSchedule={props.onSaveSchedule}
            onSaveSpec={props.onSaveSpec}
            onUploadTemplate={props.onUploadTemplate}
          />
        ) : (
          <HistoryTab
            detail={detail}
            busy={props.busy}
            onSelectRun={props.onSelectRun}
            onCancelRun={props.onCancelRun}
          />
        )}
      </div>
    );
  }

  const isStrategyDraft = logicDraft?.source === 'strategy_workbench';
  const logicDraftBanner = logicDraft ? (
    <StatusBanner
      tone="info"
      title={
        isStrategyDraft
          ? `来自策略工作台的配置周报草稿：${logicDraft.title}`
          : `已带入逻辑草稿：${logicDraft.title}`
      }
      data-logic-draft-banner=""
      data-draft-source={isStrategyDraft ? 'strategy_workbench' : 'logic_os'}
      onDismiss={dismissLogicDraft}
      dismissLabel="关闭草稿提示"
      actions={
        <div className="rwb-action-row">
          <Button
            size="sm"
            variant="ghost"
            data-logic-draft-preview-btn=""
            onClick={() => setLogicDraftPreviewOpen(true)}
          >
            <ShellIcon name="eye" />
            <span>预览草稿</span>
          </Button>
          <Button
            size="sm"
            variant="ghost"
            data-logic-draft-copy=""
            onClick={() =>
              void copyText(
                logicDraft.markdown || logicDraft.content || logicDraft.title,
                isStrategyDraft ? '配置周报草稿全文' : '逻辑草稿全文',
              )
            }
          >
            <ShellIcon name="copy" />
            <span>复制草稿全文</span>
          </Button>
          <Button
            size="sm"
            variant="ghost"
            data-logic-draft-apply=""
            onClick={applyLogicDraftToCreate}
          >
            <ShellIcon name="document" />
            <span>填入新建报告</span>
          </Button>
        </div>
      }
    >
      {summarizeLogicDraft(logicDraft)}
    </StatusBanner>
  ) : null;

  return (
    <section
      className="report-workspace rwb-reports-workspace rwb-rep-nav-root"
      data-rwb-react-reports="true"
      data-report-workspace=""
      aria-label="研报工作空间"
    >
      <ReportNavShell
        activeKey={activeNavKey}
        projects={allItems}
        allCount={deskCounts.all}
        todoCount={deskCounts.todo}
        allowed={props.allowed}
        base={base}
        onSelectNav={handleSelectNav}
        onOpenCreate={handleOpenCreate}
        onQuickCreateSeries={handleQuickCreateSeries}
      >
        {logicDraftBanner}
        {mainContent}
      </ReportNavShell>

      <GlassModal
        title={logicDraft ? logicDraft.title : '逻辑草稿预览'}
        open={Boolean(logicDraft && logicDraftPreviewOpen)}
        drawer
        size="lg"
        onClose={() => setLogicDraftPreviewOpen(false)}
        footer={
          logicDraft ? (
            <div className="rwb-action-row">
              <Button
                size="sm"
                variant="primary"
                onClick={() =>
                  void copyText(
                    logicDraft.markdown || logicDraft.content || logicDraft.title,
                    '逻辑草稿全文',
                  )
                }
              >
                <ShellIcon name="copy" />
                <span>复制草稿全文</span>
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setLogicDraftPreviewOpen(false)}>
                关闭
              </Button>
            </div>
          ) : null
        }
      >
        {logicDraft ? (
          <div className="rwb-rep-tpl-markdown" data-logic-draft-preview="">
            <SafeMarkdown content={logicDraft.markdown || logicDraft.content || logicDraft.title} />
          </div>
        ) : null}
      </GlassModal>

      {props.allowed && (
        <ReportCreateModal
          open={navCreateOpen || Boolean(templateCreatePreset)}
          base={base}
          projects={allItems}
          runs={[]}
          preset={templateCreatePreset || undefined}
          onClose={() => {
            setNavCreateOpen(false);
            setTemplateCreatePreset(null);
          }}
          onCreated={(created: Period) => {
            setNavCreateOpen(false);
            setTemplateCreatePreset(null);
            props.onRefresh?.();
            const params = new URLSearchParams({ run: created.id, tab: 'production', view: 'edit' });
            window.location.hash = `#/reports/${encodeURIComponent(created.workflow)}?${params.toString()}`;
          }}
        />
      )}

      {detail ? (
        <DispatchModal
          open={dispatchOpen}
          projectName={detail.name}
          defaultWebhookUrl={detail.schedule.webhookUrl}
          busy={props.busy}
          onClose={() => setDispatchOpen(false)}
          onConfirm={(payload) => props.onDispatchHarness?.(detail.id, payload)}
        />
      ) : null}
      <McpGuideModal open={mcpGuideOpen} onClose={() => setMcpGuideOpen(false)} />
      <GlassModal
        open={Boolean(deleteTarget)}
        size="sm"
        title="删除固定报告"
        onClose={() => {
          if (!props.busy) setDeleteTarget(null);
        }}
        footer={
          <>
            <Button
              variant="ghost"
              size="sm"
              disabled={props.busy}
              onClick={() => setDeleteTarget(null)}
            >
              取消
            </Button>
            <Button
              variant="danger"
              size="sm"
              data-confirm-delete-report=""
              disabled={props.busy}
              onClick={async () => {
                if (!deleteTarget) return;
                const target = deleteTarget;
                const res = await props.onDeleteWorkflow?.(target.id, target.name);
                if (res) setDeleteTarget(null);
              }}
            >
              确认删除
            </Button>
          </>
        }
      >
        {deleteTarget ? (
          <div className="rwb-rep-delete-confirm">
            <p className="rwb-rep-delete-title">确定删除「{deleteTarget.name}」？</p>
            <p className="rwb-muted-sm">
              将同时移除该报告的规范草稿、历史版本与运行记录，此操作不可撤销。
            </p>
          </div>
        ) : null}
      </GlassModal>
    </section>
  );
}
