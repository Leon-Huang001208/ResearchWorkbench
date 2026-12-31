import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  RefreshButton,
  StateView,
  StatusBanner,
  notifyToast,
} from '../components';
import { VirtualList } from '../components/VirtualList';
import { ShellIcon } from '../icons';
import { SafeMarkdown } from '../workspace-utils';
import type { SharedTemplateItem } from '../workspace-types';
import {
  copyText,
  formatSharedTemplateTime,
  withReportsBase,
} from './report-workspace-helpers';

export { LocalReportsSection } from './library_parts/LocalReportsSection';
export { TeamReportsSection } from './library_parts/TeamReportsSection';
export {
  COPILOT_COMPARE_ENDPOINT,
  DEFAULT_COMPARE_DIMENSIONS,
  MAX_COMPARE_DOCS,
  MIN_COMPARE_DOCS,
  buildCopilotComparePayload,
  canRunMultiDocCompare,
  clearCompareDocSelection,
  removeCompareDocSelection,
  toggleCompareDocSelection,
  type CompareDocCandidate,
  type CopilotCompareRequestPayload,
} from './library_parts/multiDocCompare';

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
        <VirtualList
          items={filteredItems}
          getKey={(tpl) => tpl.id}
          estimatedItemHeight={68}
          viewportHeight={600}
          threshold={80}
          className="rwb-rep-templates-list"
          renderItem={(tpl) => {
            const updatedText = formatSharedTemplateTime(tpl.updated_at);
            return (
              <div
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
          }}
        />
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
