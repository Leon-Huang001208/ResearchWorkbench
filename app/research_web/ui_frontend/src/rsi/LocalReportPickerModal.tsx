import { useEffect, useRef, useState } from 'react';
import { Badge, Button, GlassModal, RefreshButton, Select, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import { request, type Source, type UploadResponse } from '../ResearchDrafts';
import '../styles/rsi-workbench-m2m4.css';

export interface LocalCatalogItem {
  rel_path: string;
  broker: string;
  filename: string;
  size_bytes: number;
  modified_at: string;
  imported: boolean;
}

export interface LocalCatalogResponse {
  available: boolean;
  root_label?: string;
  brokers: string[];
  items: LocalCatalogItem[];
  reason?: string;
  message?: string;
}

export type LocalCatalogRequestFn = <T>(
  path: string,
  signal: AbortSignal,
  body?: object,
  method?: string,
) => Promise<T>;

export interface LocalReportPickerModalProps {
  open: boolean;
  onClose: () => void;
  current: () => boolean;
  onImported?: (source: Source, item: LocalCatalogItem) => void;
  limit?: number;
  /** Optional transport override for isolated unit/render tests. Defaults to ResearchDrafts `request`. */
  requestImpl?: LocalCatalogRequestFn;
}

export interface LocalReportImportControlProps {
  current: () => boolean;
  onImported?: (source: Source, item: LocalCatalogItem) => void;
  disabled?: boolean;
  requestImpl?: LocalCatalogRequestFn;
}

export function formatCatalogFileSize(bytes: number | null | undefined): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '--';
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  return `${(kb / 1024).toFixed(2)} MB`;
}

export function buildLocalCatalogPath(query: string, broker: string, limit = 50): string {
  const params = new URLSearchParams();
  params.set('q', query.trim());
  params.set('broker', broker.trim());
  params.set('limit', String(Math.max(1, Math.min(200, Math.floor(limit || 50)))));
  return `/local-catalog?${params.toString()}`;
}

export function classifyLocalCatalogError(error: unknown): {
  kind: 'permission' | 'unavailable' | 'error';
  message: string;
} {
  const { status, code, message } = (error ?? {}) as {
    status?: number;
    code?: string;
    message?: string;
  };
  if (status === 401 || status === 403 || code === 'upload_identity_required' || code === 'draft_identity_required') {
    return {
      kind: 'permission',
      message: message || '从本地研报库导入真实原件需要已核实的独立账号权限。',
    };
  }
  if (status === 503 || code === 'catalog_unavailable' || code === 'workdisk_unmounted') {
    return {
      kind: 'unavailable',
      message: message || '本地研报库暂不可用，请确认 WorkDisk 已挂载后重试。',
    };
  }
  return {
    kind: 'error',
    message: message || '读取或导入本地研报库失败，请稍后重试。',
  };
}

export function LocalReportPickerModal({
  open,
  onClose,
  current,
  onImported,
  limit = 50,
  requestImpl = request,
}: LocalReportPickerModalProps) {
  const [query, setQuery] = useState('');
  const [broker, setBroker] = useState('');
  const [catalog, setCatalog] = useState<LocalCatalogResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [errorState, setErrorState] = useState<{ kind: 'permission' | 'unavailable' | 'error'; message: string } | null>(null);
  const [importingPath, setImportingPath] = useState('');
  const [importedPaths, setImportedPaths] = useState<Record<string, boolean>>({});
  const [importNotice, setImportNotice] = useState('');
  const [importError, setImportError] = useState('');
  const activeRead = useRef<AbortController | null>(null);
  const activeImport = useRef<AbortController | null>(null);
  const lastFetchedQuery = useRef<string>('');

  useEffect(() => () => {
    activeRead.current?.abort();
    activeImport.current?.abort();
  }, []);

  async function loadCatalog(silent = false, nextQuery = query, nextBroker = broker) {
    if (!open || !current()) return;
    activeRead.current?.abort();
    const controller = (activeRead.current = new AbortController());
    lastFetchedQuery.current = nextQuery;
    if (silent || catalog !== null) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }
    setErrorState(null);
    try {
      const path = buildLocalCatalogPath(nextQuery, nextBroker, limit);
      const data = await requestImpl<LocalCatalogResponse>(path, controller.signal);
      if (controller.signal.aborted || !current()) return;
      setCatalog({
        available: Boolean(data?.available),
        root_label: data?.root_label,
        brokers: Array.isArray(data?.brokers) ? data.brokers : [],
        items: Array.isArray(data?.items) ? data.items : [],
        reason: data?.reason,
        message: data?.message,
      });
    } catch (err) {
      if (controller.signal.aborted || !current()) return;
      setErrorState(classifyLocalCatalogError(err));
    } finally {
      if (activeRead.current === controller) activeRead.current = null;
      if (!controller.signal.aborted && current()) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }

  useEffect(() => {
    if (!open) {
      activeRead.current?.abort();
      activeImport.current?.abort();
      setImportingPath('');
      return;
    }
    setImportNotice('');
    setImportError('');
    void loadCatalog(false, query, broker);
  }, [open, broker]);

  useEffect(() => {
    if (!open || query === lastFetchedQuery.current) return;
    const timer = globalThis.setTimeout(() => {
      void loadCatalog(true, query, broker);
    }, 180);
    return () => globalThis.clearTimeout(timer);
  }, [open, query, broker]);

  async function handleImport(item: LocalCatalogItem) {
    if (importingPath || !current()) return;
    activeImport.current?.abort();
    const controller = (activeImport.current = new AbortController());
    setImportingPath(item.rel_path);
    setImportNotice('');
    setImportError('');
    try {
      const res = await requestImpl<UploadResponse>(
        '/local-catalog/import',
        controller.signal,
        { rel_path: item.rel_path },
        'POST',
      );
      if (controller.signal.aborted || !current()) return;
      setImportedPaths((prev) => ({ ...prev, [item.rel_path]: true }));
      setImportNotice(`已导入 ${res.source.title} · 版本 ${res.source.version.slice(0, 12)}`);
      onImported?.(res.source, { ...item, imported: true });
    } catch (err) {
      if (controller.signal.aborted || !current()) return;
      setImportError(classifyLocalCatalogError(err).message);
    } finally {
      if (activeImport.current === controller) activeImport.current = null;
      if (!controller.signal.aborted && current()) setImportingPath('');
    }
  }

  const brokers = catalog?.brokers ?? [];
  const items = catalog?.items ?? [];
  const hasFilters = Boolean(query.trim() || broker);

  return (
    <GlassModal
      title="从本地研报库导入"
      open={open}
      onClose={onClose}
      size="lg"
      footer={
        <Button size="sm" variant="secondary" onClick={onClose}>
          关闭
        </Button>
      }
    >
      <div className="rsi-local-picker" data-local-report-picker="">
        <div className="rsi-local-picker-toolbar">
          <div className="rsi-local-picker-broker">
            <Select
              aria-label="按券商筛选"
              value={broker}
              disabled={loading || catalog?.available === false}
              data-local-catalog-broker=""
              onChange={(event) => setBroker(event.currentTarget.value)}
            >
              <option value="">全部券商</option>
              {brokers.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </Select>
          </div>
          <label className="rwb-search-box rsi-local-picker-search">
            <ShellIcon name="search" className="ui-icon" />
            <input
              type="search"
              value={query}
              maxLength={120}
              disabled={catalog?.available === false}
              aria-label="搜索本地研报文件名或券商"
              placeholder="搜索标题、文件名、券商或主题…"
              data-local-catalog-search=""
              onChange={(event) => setQuery(event.currentTarget.value)}
              onKeyDown={(event) => {
                if (event.key === 'Escape' && query) {
                  event.preventDefault();
                  event.stopPropagation();
                  setQuery('');
                }
              }}
            />
            {query ? (
              <button
                type="button"
                className="rsi-local-picker-clear"
                aria-label="清空搜索"
                onClick={() => setQuery('')}
              >
                <ShellIcon name="close" className="ui-icon" />
              </button>
            ) : null}
          </label>
          <RefreshButton
            size="sm"
            loading={refreshing}
            disabled={loading}
            onClick={() => void loadCatalog(true)}
          />
        </div>

        {importNotice ? (
          <StatusBanner
            tone="success"
            onDismiss={() => setImportNotice('')}
            data-local-catalog-import-feedback=""
          >
            {importNotice}
          </StatusBanner>
        ) : null}
        {importError ? (
          <StatusBanner
            tone="danger"
            onDismiss={() => setImportError('')}
            data-local-catalog-import-error=""
          >
            {importError}
          </StatusBanner>
        ) : null}

        {loading && catalog === null ? (
          <StateView variant="loading" layout="feed" title="正在扫描本地研报库…" />
        ) : errorState?.kind === 'permission' ? (
          <StatusBanner tone="danger" title="需要已核实的独立账号" data-local-catalog-permission="">
            {errorState.message}
          </StatusBanner>
        ) : errorState?.kind === 'unavailable' ? (
          <StatusBanner
            tone="warning"
            title="本地研报库暂不可用"
            data-local-catalog-unavailable=""
            actions={
              <Button size="sm" onClick={() => void loadCatalog(true)}>
                重试
              </Button>
            }
          >
            {errorState.message}
          </StatusBanner>
        ) : errorState ? (
          <StateView
            variant="error"
            title="无法读取本地研报库"
            action={
              <Button size="sm" onClick={() => void loadCatalog(true)}>
                重试
              </Button>
            }
          >
            {errorState.message}
          </StateView>
        ) : catalog && !catalog.available ? (
          <StatusBanner
            tone="warning"
            title="本地研报库未挂载"
            data-local-catalog-unavailable=""
            actions={
              <Button size="sm" onClick={() => void loadCatalog(true)}>
                重新检测
              </Button>
            }
          >
            {catalog.message || catalog.reason || '未检测到 WorkDisk 本地研报目录，请先挂载存储卷或改用「上传 PDF」。'}
          </StatusBanner>
        ) : (
          <>
            <div className="rsi-local-picker-meta">
              <span>
                {catalog?.root_label ? `目录：${catalog.root_label}` : '本地只读研报目录'}
              </span>
              <span className="rsi-m2-num-inline">
                显示 {items.length} 份（上限 {limit}）
              </span>
            </div>
            {!items.length ? (
              <StateView
                variant="empty"
                title={hasFilters ? '未找到匹配的本地研报' : '本地研报库暂无可导入 PDF'}
                action={
                  hasFilters ? (
                    <Button
                      size="sm"
                      onClick={() => {
                        setQuery('');
                        setBroker('');
                      }}
                    >
                      重置筛选
                    </Button>
                  ) : undefined
                }
              >
                {hasFilters ? '可调整券商筛选或关键词后重试。' : '请确认本地目录内存在有效 PDF 原件。'}
              </StateView>
            ) : (
              <div className="rsi-local-picker-list" role="list" aria-label="本地研报列表">
                {items.map((item) => {
                  const isImported = Boolean(item.imported || importedPaths[item.rel_path]);
                  const isBusy = importingPath === item.rel_path;
                  return (
                    <div
                      key={item.rel_path}
                      role="listitem"
                      className="rsi-local-picker-row"
                      data-local-catalog-item={item.rel_path}
                    >
                      <div className="rsi-local-picker-row-main">
                        <span className="rsi-local-picker-icon" aria-hidden="true">
                          <ShellIcon name="document" className="ui-icon" />
                        </span>
                        <div className="rsi-local-picker-copy">
                          <span
                            className="rsi-local-picker-name rsi-m2-ellipsis"
                            data-tooltip={item.filename}
                          >
                            {item.filename}
                          </span>
                          <div className="rsi-local-picker-details">
                            <span>{item.broker || '未分类券商'}</span>
                            <span className="rsi-m2-num-inline">
                              {formatCatalogFileSize(item.size_bytes)}
                            </span>
                            <span className="rsi-m2-num-inline">{item.modified_at || '--'}</span>
                            <span
                              className="rsi-m2-ellipsis"
                              data-tooltip={item.rel_path}
                            >
                              {item.rel_path}
                            </span>
                          </div>
                        </div>
                      </div>
                      <div className="rsi-local-picker-actions">
                        {isImported ? <Badge tone="success">已导入</Badge> : null}
                        <Button
                          size="sm"
                          variant={isImported ? 'secondary' : 'primary'}
                          pending={isBusy}
                          disabled={Boolean(importingPath)}
                          data-local-catalog-import={item.rel_path}
                          onClick={() => void handleImport(item)}
                        >
                          {isBusy ? '导入中…' : '导入到草稿源'}
                        </Button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </>
        )}
      </div>
    </GlassModal>
  );
}

export function LocalReportImportControl({
  current,
  onImported,
  disabled,
  requestImpl,
}: LocalReportImportControlProps) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button
        size="sm"
        variant="secondary"
        disabled={disabled}
        data-rsi-local-catalog-btn=""
        onClick={() => setOpen(true)}
      >
        <ShellIcon name="folder" className="ui-icon" />
        从本地研报库导入
      </Button>
      <LocalReportPickerModal
        open={open}
        onClose={() => setOpen(false)}
        current={current}
        onImported={onImported}
        requestImpl={requestImpl}
      />
    </>
  );
}
