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
} from '../../components';
import { VirtualList } from '../../components/VirtualList';
import { ShellIcon } from '../../icons';
import { SafeMarkdown, sanitizeHref } from '../../workspace-utils';
import type {
  LocalReportEntry,
  LocalReportFileResponse,
  LocalReportsListResponse,
} from '../../workspace-types';
import {
  copyText,
  formatLocalReportBytes,
  mapLocalReportsError,
  readReportsBasePath,
  resolveLocalExt,
  resolveLocalExtBadge,
  withReportsBase,
  type LocalMountStatus,
  type LocalReportsErrorState,
} from '../report-workspace-helpers';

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
                <VirtualList
                  items={entries}
                  getKey={(entry) => entry.rel_path}
                  estimatedItemHeight={44}
                  viewportHeight={560}
                  threshold={80}
                  className="rwb-rep-local-entries"
                  role="list"
                  ariaLabel="本机研报文件列表"
                  renderItem={(entry) => {
                    const isSelected = selectedEntry?.rel_path === entry.rel_path;
                    const badgeText = entry.kind === 'file' ? resolveLocalExtBadge(entry) : '';
                    return (
                      <div role="listitem">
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
                      </div>
                    );
                  }}
                />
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
