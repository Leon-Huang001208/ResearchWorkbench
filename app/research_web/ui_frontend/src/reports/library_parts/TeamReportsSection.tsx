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
} from '../../components';
import { VirtualList } from '../../components/VirtualList';
import { ShellIcon } from '../../icons';
import { SafeMarkdown, sanitizeHref } from '../../workspace-utils';
import type { TeamReportDetailResponse, TeamReportItem } from '../../workspace-types';
import {
  copyText,
  formatLocalReportBytes,
  formatSharedTemplateTime,
  withReportsBase,
} from '../report-workspace-helpers';
import {
  COPILOT_COMPARE_ENDPOINT,
  MAX_COMPARE_DOCS,
  buildCopilotComparePayload,
  canRunMultiDocCompare,
  clearCompareDocSelection,
  toggleCompareDocSelection,
  type CompareDocCandidate,
  type CopilotCompareRequestPayload,
} from './multiDocCompare';

export function TeamReportsSection({
  isAdmin,
  currentUserId,
  currentUsername,
  onCompareDocs,
}: {
  isAdmin: boolean;
  currentUserId?: string;
  currentUsername?: string;
  onCompareDocs?: (payload: CopilotCompareRequestPayload) => void;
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
  const [compareSelection, setCompareSelection] = useState<CompareDocCandidate[]>([]);
  const [compareBusy, setCompareBusy] = useState(false);
  const [compareResultOpen, setCompareResultOpen] = useState(false);
  const [compareResultMarkdown, setCompareResultMarkdown] = useState('');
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

  const compareIds = useMemo(
    () => new Set(compareSelection.map((doc) => doc.id)),
    [compareSelection],
  );

  const handleToggleCompare = useCallback((item: TeamReportItem) => {
    const candidate: CompareDocCandidate = {
      id: item.id,
      title: item.title,
      source: 'team_report',
      summary: item.summary || '',
      symbols: item.symbols || [],
    };
    setCompareSelection((prev) => {
      const { next, limitReached } = toggleCompareDocSelection(prev, candidate);
      if (limitReached) {
        notifyToast(`多研报横向对比最多支持选择 ${MAX_COMPARE_DOCS} 份文档`, { tone: 'info' });
      }
      return next;
    });
  }, []);

  const handleRunCompare = useCallback(async () => {
    if (!canRunMultiDocCompare(compareSelection) || compareBusy) return;
    const payload = buildCopilotComparePayload(compareSelection);
    if (onCompareDocs) {
      onCompareDocs(payload);
      return;
    }
    if (typeof fetch !== 'function') return;
    setCompareBusy(true);
    try {
      const res = await fetch(withReportsBase(COPILOT_COMPARE_ENDPOINT), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const body = (await res.json().catch(() => null)) as {
        markdown?: string;
        summary?: string;
        error?: { message?: string };
      } | null;
      if (!res.ok) {
        notifyToast(body?.error?.message || '多文档对比服务暂未就绪，请稍后重试。', { tone: 'warning' });
        return;
      }
      setCompareResultMarkdown(
        body?.markdown ||
          body?.summary ||
          `已完成 ${payload.documents.length} 份研报的对比矩阵生成。`,
      );
      setCompareResultOpen(true);
    } catch (err) {
      notifyToast(err instanceof Error ? err.message : '发起多文档对比失败。', { tone: 'error' });
    } finally {
      setCompareBusy(false);
    }
  }, [compareSelection, compareBusy, onCompareDocs]);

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
          {compareSelection.length > 0 ? (
            <div className="rwb-action-row" data-report-compare-bar="">
              <Badge size="sm" tone="info">
                已选对比 {compareSelection.length}/{MAX_COMPARE_DOCS}
              </Badge>
              <Button
                size="sm"
                variant="primary"
                data-report-compare-run=""
                disabled={!canRunMultiDocCompare(compareSelection)}
                pending={compareBusy}
                onClick={() => void handleRunCompare()}
              >
                对比研报
              </Button>
              <Button
                size="sm"
                variant="ghost"
                data-report-compare-clear=""
                onClick={() => setCompareSelection(clearCompareDocSelection())}
              >
                清空
              </Button>
            </div>
          ) : null}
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
            <VirtualList
              items={filteredItems}
              getKey={(item) => item.id}
              estimatedItemHeight={52}
              viewportHeight={560}
              threshold={80}
              className="rwb-rep-local-entries"
              role="list"
              ariaLabel="团队研报列表"
              renderItem={(item) => {
                const isSelected = selected?.id === item.id;
                const isCompared = compareIds.has(item.id);
                const timeText = formatSharedTemplateTime(item.published_at);
                return (
                  <div role="listitem" className="rwb-action-row">
                    <input
                      type="checkbox"
                      aria-label={`选择对比 ${item.title}`}
                      data-report-compare-toggle={item.id}
                      checked={isCompared}
                      onChange={() => handleToggleCompare(item)}
                    />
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
                  </div>
                );
              }}
            />
          </aside>

          <div className="rwb-rep-local-preview">
            {!selected ? (
              <StateView variant="empty" title="选择左侧研报开始阅读">
                <p>团队研报均为只读快照；支持按标的筛选、在线阅读、多文档对比与下载原件。</p>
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
                {selected.summary ? <p className="rwb-muted-sm">{selected.summary}</p> : null}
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
        title="多研报对比矩阵"
        open={compareResultOpen}
        drawer
        size="lg"
        onClose={() => setCompareResultOpen(false)}
        footer={
          <div className="rwb-action-row">
            <Button
              size="sm"
              variant="secondary"
              onClick={() => void copyText(compareResultMarkdown, '多研报对比结果')}
            >
              <ShellIcon name="copy" />
              <span>复制结论</span>
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setCompareResultOpen(false)}>
              关闭
            </Button>
          </div>
        }
      >
        <div className="rwb-rep-local-markdown">
          <SafeMarkdown content={compareResultMarkdown} />
        </div>
      </GlassModal>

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
