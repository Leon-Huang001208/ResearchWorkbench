import React, { useEffect, useRef, useState } from 'react';
import { Button, GlassModal, notifyToast } from './components';
import { FileTypeIcon } from './FileTypeIcon';
import { ShellIcon } from './icons';
import type { FinGPTM2Api, LibraryKnowledgeItem, LibraryReportItem } from './fingpt-m2-types';

type MaterialTabId = 'upload' | 'knowledge' | 'reports';

interface UploadQueueItem {
  id: string;
  name: string;
  size: number;
  status: 'uploading' | 'done' | 'error';
  error?: string;
}

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : '操作未完成，请重试。';
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatMaterialTime(raw?: string | number | null): string {
  if (raw === undefined || raw === null || raw === '') return '';
  let d: Date | null = null;
  if (typeof raw === 'number' && Number.isFinite(raw) && raw > 0) {
    d = new Date(raw > 1e12 ? raw : raw * 1000);
  } else {
    const str = String(raw).trim();
    if (!str) return '';
    if (/^\d{9,13}(?:\.\d+)?$/.test(str)) {
      const n = Number(str);
      if (Number.isFinite(n) && n > 0) {
        d = new Date(n > 1e12 ? n : n * 1000);
      }
    } else {
      const parsed = new Date(str);
      if (!Number.isNaN(parsed.getTime())) d = parsed;
      else return str;
    }
  }
  if (!d || Number.isNaN(d.getTime())) return '';
  const pad = (v: number) => String(v).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

const REPORT_STATUS_LABELS: Record<string, string> = {
  pending: '待定稿',
  draft: '草稿',
  editing: '编辑中',
  awaiting_review: '待审阅',
  dispatched: '运行中',
  blocked: '已阻断',
  published: '',
  finalized: '',
  completed: '',
};

function formatMaterialVersionLabel(raw?: string): string {
  const clean = String(raw || '').trim();
  if (!clean) return '';
  const lower = clean.toLowerCase();
  if (lower in REPORT_STATUS_LABELS) return REPORT_STATUS_LABELS[lower];
  return `版本 ${clean.slice(0, 12)}`;
}

function cleanReportTitle(title: string, periodLabel?: string): string {
  let clean = String(title || '').trim();
  const period = String(periodLabel || '').trim();
  if (period) {
    const suffix = ` (${period})`;
    if (clean.endsWith(suffix)) {
      clean = clean.slice(0, -suffix.length).trim();
    }
  }
  return clean || title;
}

export interface FinGPTMaterialModalProps {
  open: boolean;
  onClose: () => void;
  m2?: FinGPTM2Api;
  onUploadFallback?: (files: File[]) => Promise<void>;
  onMaterialsAdded?: () => void;
}

export function FinGPTMaterialModal({
  open,
  onClose,
  m2,
  onUploadFallback,
  onMaterialsAdded,
}: FinGPTMaterialModalProps) {
  const [tab, setTab] = useState<MaterialTabId>('upload');
  const [dragging, setDragging] = useState(false);
  const [queue, setQueue] = useState<UploadQueueItem[]>([]);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState('');

  // Knowledge library state
  const [kbQuery, setKbQuery] = useState('');
  const [kbItems, setKbItems] = useState<LibraryKnowledgeItem[]>([]);
  const [kbLoading, setKbLoading] = useState(false);
  const [kbSelected, setKbSelected] = useState<Set<string>>(() => new Set());

  // Reports library state
  const [repQuery, setRepQuery] = useState('');
  const [repItems, setRepItems] = useState<LibraryReportItem[]>([]);
  const [repLoading, setRepLoading] = useState(false);
  const [repSelected, setRepSelected] = useState<Set<string>>(() => new Set());
  const [showUnavailableKb, setShowUnavailableKb] = useState(false);
  const [showUnavailableRep, setShowUnavailableRep] = useState(false);

  const [attaching, setAttaching] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const m2Ref = useRef(m2);
  m2Ref.current = m2;
  const hasM2 = Boolean(m2);

  useEffect(() => {
    if (!open) return;
    setError('');
    setShowUnavailableKb(false);
    setShowUnavailableRep(false);
  }, [open]);

  useEffect(() => {
    if (!open || tab !== 'knowledge' || !hasM2) return;
    let cancelled = false;
    setKbLoading(true);
    setError('');
    const timer = window.setTimeout(() => {
      const api = m2Ref.current;
      if (!api) {
        if (!cancelled) setKbLoading(false);
        return;
      }
      void api
        .searchKnowledge(kbQuery.trim(), 20)
        .then((items) => {
          if (!cancelled) setKbItems(items);
        })
        .catch((err) => {
          if (!cancelled) setError(errorText(err));
        })
        .finally(() => {
          if (!cancelled) setKbLoading(false);
        });
    }, 180);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [open, tab, kbQuery, hasM2]);

  useEffect(() => {
    if (!open || tab !== 'reports' || !hasM2) return;
    let cancelled = false;
    setRepLoading(true);
    setError('');
    const timer = window.setTimeout(() => {
      const api = m2Ref.current;
      if (!api) {
        if (!cancelled) setRepLoading(false);
        return;
      }
      void api
        .searchReports(repQuery.trim(), 20)
        .then((items) => {
          if (!cancelled) setRepItems(items);
        })
        .catch((err) => {
          if (!cancelled) setError(errorText(err));
        })
        .finally(() => {
          if (!cancelled) setRepLoading(false);
        });
    }, 180);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [open, tab, repQuery, hasM2]);

  async function handleFiles(fileList: File[]) {
    if (!fileList.length || uploading) return;
    setError('');
    const entries: UploadQueueItem[] = fileList.map((f, idx) => ({
      id: `${Date.now()}-${idx}-${f.name}`,
      name: f.name,
      size: f.size,
      status: 'uploading',
    }));
    setQueue((prev) => [...entries, ...prev].slice(0, 30));
    setUploading(true);
    try {
      if (m2) {
        await m2.uploadFiles(fileList);
      } else if (onUploadFallback) {
        await onUploadFallback(fileList);
      } else {
        throw new Error('当前环境暂不支持文件上传。');
      }
      setQueue((prev) =>
        prev.map((q) => (entries.some((e) => e.id === q.id) ? { ...q, status: 'done' } : q)),
      );
      notifyToast(`已上传 ${fileList.length} 份材料`);
      onMaterialsAdded?.();
    } catch (err) {
      const msg = errorText(err);
      setError(msg);
      setQueue((prev) =>
        prev.map((q) => (entries.some((e) => e.id === q.id) ? { ...q, status: 'error', error: msg } : q)),
      );
    } finally {
      setUploading(false);
    }
  }

  function toggleSelection(setter: React.Dispatch<React.SetStateAction<Set<string>>>, id: string) {
    setter((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function attachSelected(kind: 'knowledge' | 'report') {
    if (!m2 || attaching) return;
    const ids = kind === 'knowledge' ? Array.from(kbSelected) : Array.from(repSelected);
    if (!ids.length) return;
    setAttaching(true);
    setError('');
    try {
      let okCount = 0;
      for (const id of ids) {
        if (kind === 'knowledge') {
          const item = kbItems.find((x) => x.sourceId === id);
          await m2.addReference({
            sourceType: 'knowledge',
            sourceId: id,
            version: item?.version,
            title: item?.title,
          });
        } else {
          const item = repItems.find((x) => x.sourceId === id);
          await m2.addReference({
            sourceType: 'report',
            sourceId: id,
            version: item?.version,
            title: item?.title,
          });
        }
        okCount += 1;
      }
      if (kind === 'knowledge') setKbSelected(new Set());
      else setRepSelected(new Set());
      notifyToast(`已引用 ${okCount} 份资料到当前会话`);
      onMaterialsAdded?.();
      onClose();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setAttaching(false);
    }
  }

  const availableKbItems = kbItems.filter((x) => x.available);
  const unavailableKbItems = kbItems.filter((x) => !x.available);
  const visibleKbItems = showUnavailableKb || availableKbItems.length === 0 ? kbItems : availableKbItems;

  const availableRepItems = repItems.filter((x) => x.available);
  const unavailableRepItems = repItems.filter((x) => !x.available);
  const visibleRepItems = showUnavailableRep || availableRepItems.length === 0 ? repItems : availableRepItems;

  return (
    <GlassModal open={open} size="md" className="fg-material-modal" title="添加研究材料" onClose={onClose}>
      <div className="fg-material-dialog">
        <div className="fg-material-tabs" role="tablist" aria-label="材料来源">
          <button
            type="button"
            role="tab"
            className="fg-material-tab"
            aria-selected={tab === 'upload'}
            data-material-tab="upload"
            onClick={() => setTab('upload')}
          >
            本地上传
          </button>
          <button
            type="button"
            role="tab"
            className="fg-material-tab"
            aria-selected={tab === 'knowledge'}
            data-material-tab="knowledge"
            disabled={!m2}
            onClick={() => setTab('knowledge')}
          >
            <span>知识库</span>
            {availableKbItems.length > 0 && <span className="fg-material-tab-count is-num">{availableKbItems.length}</span>}
          </button>
          <button
            type="button"
            role="tab"
            className="fg-material-tab"
            aria-selected={tab === 'reports'}
            data-material-tab="reports"
            disabled={!m2}
            onClick={() => setTab('reports')}
          >
            <span>报告库</span>
            {availableRepItems.length > 0 && <span className="fg-material-tab-count is-num">{availableRepItems.length}</span>}
          </button>
        </div>

        {error && <p role="alert" className="fg-error">{error}</p>}

        {tab === 'upload' && (
          <div className="fg-material-pane" data-material-pane="upload">
            <div
              className="fg-upload-dropzone"
              data-dragging={dragging}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                const files = Array.from(e.dataTransfer?.files || []);
                if (files.length) void handleFiles(files);
              }}
            >
              <span className="fg-upload-icon-badge" aria-hidden="true">
                <ShellIcon name="upload" />
              </span>
              <strong>拖拽文件到此处，或选择本地资料</strong>
              <small>支持 PDF、Word、Excel、CSV、Markdown 与图片，单次最多 20 份（单文件 ≤ 30 MB）</small>
              <Button variant="primary" size="sm" className="fg-material-primary-btn" pending={uploading} onClick={() => fileInputRef.current?.click()}>
                选择文件
              </Button>
              <input
                ref={fileInputRef}
                type="file"
                hidden
                multiple
                onChange={(e) => {
                  const files = Array.from(e.target.files || []);
                  e.target.value = '';
                  if (files.length) void handleFiles(files);
                }}
              />
            </div>

            {queue.length > 0 && (
              <ul className="fg-upload-queue" aria-label="上传队列">
                {queue.map((item) => (
                  <li key={item.id} className="fg-upload-queue-row" data-status={item.status}>
                    <ShellIcon name={item.status === 'done' ? 'check' : item.status === 'error' ? 'errorCircle' : 'spinner'} />
                    <span className="fg-upload-queue-name">{item.name}</span>
                    <small className="is-num">{formatSize(item.size)}</small>
                    <small>{item.status === 'done' ? '已上传' : item.status === 'error' ? item.error || '失败' : '上传中…'}</small>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {tab === 'knowledge' && (
          <div className="fg-material-pane" data-material-pane="knowledge">
            <div className="fg-material-search">
              <ShellIcon name="search" className="fg-material-search-icon" />
              <input
                type="search"
                className="fg-material-search-input"
                aria-label="搜索知识库"
                placeholder="搜索知识库文档标题或主题…"
                value={kbQuery}
                onChange={(e) => setKbQuery(e.target.value)}
              />
              {kbQuery && (
                <button
                  type="button"
                  className="fg-material-search-clear"
                  aria-label="清空搜索"
                  onClick={() => setKbQuery('')}
                >
                  <ShellIcon name="close" />
                </button>
              )}
            </div>
            {kbLoading ? (
              <p className="fg-empty" role="status">正在检索知识库…</p>
            ) : visibleKbItems.length === 0 ? (
              <p className="fg-empty">未找到匹配的知识库文档</p>
            ) : (
              <div className="fg-library-scroll">
                <ul className="fg-library-list">
                  {visibleKbItems.map((item) => {
                    const checked = kbSelected.has(item.sourceId);
                    const metaParts = [
                      item.kbName || '',
                      formatMaterialVersionLabel(item.version),
                      formatMaterialTime(item.updatedAt),
                    ].filter(Boolean);
                    return (
                      <li key={item.sourceId} className="fg-library-row" data-selected={checked} data-unavailable={!item.available || undefined}>
                        <label>
                          <input
                            type="checkbox"
                            className="fg-library-check-input"
                            checked={checked}
                            disabled={!item.available}
                            onChange={() => toggleSelection(setKbSelected, item.sourceId)}
                          />
                          <FileTypeIcon format={item.format} name={item.title} size={18} className="fg-library-type-icon" />
                          <div className="fg-library-body">
                            <div className="fg-library-head">
                              <strong className="fg-library-title" title={item.title}>{item.title}</strong>
                              <span className="fg-library-tags">
                                {item.format && <span className="fg-library-fmt">{item.format.toUpperCase()}</span>}
                                {!item.available && <span className="fg-library-warn">未就绪</span>}
                              </span>
                            </div>
                            {item.excerpt && <p>{item.excerpt}</p>}
                            {metaParts.length > 0 && <small className="is-num">{metaParts.join(' · ')}</small>}
                          </div>
                        </label>
                      </li>
                    );
                  })}
                </ul>
                {unavailableKbItems.length > 0 && availableKbItems.length > 0 && (
                  <button
                    type="button"
                    className="fg-library-more-toggle"
                    onClick={() => setShowUnavailableKb((prev) => !prev)}
                  >
                    {showUnavailableKb
                      ? '收起未就绪记录'
                      : `另有 ${unavailableKbItems.length} 份未就绪文档`}
                  </button>
                )}
              </div>
            )}
            <div className="fg-material-footer">
              <div className="fg-material-footer-status">
                <small>
                  已选 <strong className="is-num" data-has-selection={kbSelected.size > 0 || undefined}>{kbSelected.size}</strong> 份
                </small>
                {kbSelected.size > 0 && (
                  <button
                    type="button"
                    className="fg-material-clear-btn"
                    onClick={() => setKbSelected(new Set())}
                  >
                    清空
                  </button>
                )}
              </div>
              <div className="fg-material-footer-actions">
                <button type="button" className="fg-material-cancel-btn" onClick={onClose}>
                  取消
                </button>
                <Button
                  variant="primary"
                  size="sm"
                  className="fg-material-primary-btn"
                  disabled={kbSelected.size === 0 || attaching}
                  pending={attaching}
                  onClick={() => void attachSelected('knowledge')}
                >
                  引用所选
                </Button>
              </div>
            </div>
          </div>
        )}

        {tab === 'reports' && (
          <div className="fg-material-pane" data-material-pane="reports">
            <div className="fg-material-search">
              <ShellIcon name="search" className="fg-material-search-icon" />
              <input
                type="search"
                className="fg-material-search-input"
                aria-label="搜索研报与报告库"
                placeholder="搜索报告标题、周期或工作流…"
                value={repQuery}
                onChange={(e) => setRepQuery(e.target.value)}
              />
              {repQuery && (
                <button
                  type="button"
                  className="fg-material-search-clear"
                  aria-label="清空搜索"
                  onClick={() => setRepQuery('')}
                >
                  <ShellIcon name="close" />
                </button>
              )}
            </div>
            {repLoading ? (
              <p className="fg-empty" role="status">正在检索报告库…</p>
            ) : visibleRepItems.length === 0 ? (
              <p className="fg-empty">未找到匹配的研报或报告</p>
            ) : (
              <div className="fg-library-scroll">
                <ul className="fg-library-list">
                  {visibleRepItems.map((item) => {
                    const checked = repSelected.has(item.sourceId);
                    const displayTitle = cleanReportTitle(item.title, item.periodLabel);
                    const statusLabel = formatMaterialVersionLabel(item.version);
                    const formattedTime = formatMaterialTime(item.updatedAt);
                    const showPeriod = Boolean(
                      item.periodLabel &&
                      !displayTitle.includes(item.periodLabel) &&
                      !(formattedTime && formattedTime.startsWith(item.periodLabel)),
                    );
                    const metaParts = [
                      showPeriod ? item.periodLabel : '',
                      statusLabel,
                      formattedTime,
                    ].filter(Boolean);
                    return (
                      <li key={item.sourceId} className="fg-library-row" data-selected={checked} data-unavailable={!item.available || undefined}>
                        <label>
                          <input
                            type="checkbox"
                            className="fg-library-check-input"
                            checked={checked}
                            disabled={!item.available}
                            onChange={() => toggleSelection(setRepSelected, item.sourceId)}
                          />
                          <FileTypeIcon format={item.format} name={displayTitle} size={18} className="fg-library-type-icon" />
                          <div className="fg-library-body">
                            <div className="fg-library-head">
                              <strong className="fg-library-title" title={displayTitle}>{displayTitle}</strong>
                              <span className="fg-library-tags">
                                {item.format && <span className="fg-library-fmt">{item.format.toUpperCase()}</span>}
                                {!item.available && <span className="fg-library-warn">未生成文件</span>}
                              </span>
                            </div>
                            {item.excerpt && <p>{item.excerpt}</p>}
                            {metaParts.length > 0 && <small className="is-num">{metaParts.join(' · ')}</small>}
                          </div>
                        </label>
                      </li>
                    );
                  })}
                </ul>
                {unavailableRepItems.length > 0 && availableRepItems.length > 0 && (
                  <button
                    type="button"
                    className="fg-library-more-toggle"
                    onClick={() => setShowUnavailableRep((prev) => !prev)}
                  >
                    {showUnavailableRep
                      ? '收起未生成文件的记录'
                      : `另有 ${unavailableRepItems.length} 份未生成文件的历史记录`}
                  </button>
                )}
              </div>
            )}
            <div className="fg-material-footer">
              <div className="fg-material-footer-status">
                <small>
                  已选 <strong className="is-num" data-has-selection={repSelected.size > 0 || undefined}>{repSelected.size}</strong> 份
                </small>
                {repSelected.size > 0 && (
                  <button
                    type="button"
                    className="fg-material-clear-btn"
                    onClick={() => setRepSelected(new Set())}
                  >
                    清空
                  </button>
                )}
              </div>
              <div className="fg-material-footer-actions">
                <button type="button" className="fg-material-cancel-btn" onClick={onClose}>
                  取消
                </button>
                <Button
                  variant="primary"
                  size="sm"
                  className="fg-material-primary-btn"
                  disabled={repSelected.size === 0 || attaching}
                  pending={attaching}
                  onClick={() => void attachSelected('report')}
                >
                  引用所选
                </Button>
              </div>
            </div>
          </div>
        )}
      </div>
    </GlassModal>
  );
}
