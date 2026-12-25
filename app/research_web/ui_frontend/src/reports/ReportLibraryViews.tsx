import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  RefreshButton,
  Select,
  StateView,
  StatusBanner,
  notifyToast,
} from '../components';
import { ShellIcon } from '../icons';
import { SafeMarkdown, sanitizeHref } from '../workspace-utils';
import type {
  LocalReportEntry,
  LocalReportFileResponse,
  LocalReportsListResponse,
  SharedTemplateItem,
  TeamReportDetailResponse,
  TeamReportItem,
} from '../workspace-types';
import {
  copyText,
  formatLocalReportBytes,
  formatSharedTemplateTime,
  mapLocalReportsError,
  readReportsBasePath,
  resolveLocalExt,
  resolveLocalExtBadge,
  withReportsBase,
  type LocalMountStatus,
  type LocalReportsErrorState,
} from './report-workspace-helpers';

export function SharedReportTemplatesSection({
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
              撤回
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

export function LocalReportsSection({ onPublishedToTeam }: { onPublishedToTeam?: () => void }) {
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

  const openFile = useCallback(
    async (entry: LocalReportEntry) => {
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
    },
    [selectedClientId],
  );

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
              发布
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

export function TeamReportsSection({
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
          <span className="rwb-muted-sm rwb-mono-num">共 {filteredItems.length} 份只读研报</span>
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
              撤回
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
