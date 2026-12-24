import React, { useEffect, useRef, useState } from 'react';
import { Badge, Button, GlassModal, notifyToast } from './components';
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

  const [attaching, setAttaching] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const m2Ref = useRef(m2);
  m2Ref.current = m2;
  const hasM2 = Boolean(m2);

  useEffect(() => {
    if (!open) return;
    setError('');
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

  return (
    <GlassModal open={open} size="md" className="fg-material-modal" title="添加研究材料" onClose={onClose}>
      <div className="fg-material-dialog">
        <div className="fg-m2-tabs" role="tablist" aria-label="材料来源">
          <button
            type="button"
            role="tab"
            className="fg-m2-tab"
            aria-selected={tab === 'upload'}
            data-material-tab="upload"
            onClick={() => setTab('upload')}
          >
            本地上传
          </button>
          <button
            type="button"
            role="tab"
            className="fg-m2-tab"
            aria-selected={tab === 'knowledge'}
            data-material-tab="knowledge"
            disabled={!m2}
            onClick={() => setTab('knowledge')}
          >
            知识库
          </button>
          <button
            type="button"
            role="tab"
            className="fg-m2-tab"
            aria-selected={tab === 'reports'}
            data-material-tab="reports"
            disabled={!m2}
            onClick={() => setTab('reports')}
          >
            研报 / 报告库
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
              <ShellIcon name="upload" />
              <strong>拖拽文件到此处，或点击选择本地资料</strong>
              <small>支持 PDF、Excel、CSV、Markdown、Word、图片等，单次最多 20 份（单文件不超过 30 MB）</small>
              <Button variant="primary" size="sm" pending={uploading} onClick={() => fileInputRef.current?.click()}>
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
            <input
              type="search"
              className="rwb-input"
              aria-label="搜索知识库"
              placeholder="搜索知识库文档标题或主题…"
              value={kbQuery}
              onChange={(e) => setKbQuery(e.target.value)}
            />
            {kbLoading ? (
              <p className="fg-empty" role="status">正在检索知识库…</p>
            ) : kbItems.length === 0 ? (
              <p className="fg-empty">未找到匹配的知识库文档</p>
            ) : (
              <ul className="fg-library-list">
                {kbItems.map((item) => {
                  const checked = kbSelected.has(item.sourceId);
                  return (
                    <li key={item.sourceId} className="fg-library-row" data-selected={checked}>
                      <label>
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={!item.available}
                          onChange={() => toggleSelection(setKbSelected, item.sourceId)}
                        />
                        <div className="fg-library-body">
                          <div className="fg-library-head">
                            <strong>{item.title}</strong>
                            {item.kbName && <Badge size="sm" tone="neutral">{item.kbName}</Badge>}
                            {item.format && <Badge size="sm" tone="neutral">{item.format.toUpperCase()}</Badge>}
                            {!item.available && <Badge size="sm" tone="warning">暂不可用</Badge>}
                          </div>
                          {item.excerpt && <p>{item.excerpt}</p>}
                          <small>{[item.version ? `版本 ${item.version}` : '', item.updatedAt].filter(Boolean).join(' · ')}</small>
                        </div>
                      </label>
                    </li>
                  );
                })}
              </ul>
            )}
            <div className="fg-material-footer">
              <small>已选 <span className="is-num">{kbSelected.size}</span> 份</small>
              <Button
                variant="primary"
                size="sm"
                disabled={kbSelected.size === 0 || attaching}
                pending={attaching}
                onClick={() => void attachSelected('knowledge')}
              >
                引用所选
              </Button>
            </div>
          </div>
        )}

        {tab === 'reports' && (
          <div className="fg-material-pane" data-material-pane="reports">
            <input
              type="search"
              className="rwb-input"
              aria-label="搜索研报与报告库"
              placeholder="搜索研报标题、周期或工作流…"
              value={repQuery}
              onChange={(e) => setRepQuery(e.target.value)}
            />
            {repLoading ? (
              <p className="fg-empty" role="status">正在检索报告库…</p>
            ) : repItems.length === 0 ? (
              <p className="fg-empty">未找到匹配的研报或报告</p>
            ) : (
              <ul className="fg-library-list">
                {repItems.map((item) => {
                  const checked = repSelected.has(item.sourceId);
                  return (
                    <li key={item.sourceId} className="fg-library-row" data-selected={checked}>
                      <label>
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={!item.available}
                          onChange={() => toggleSelection(setRepSelected, item.sourceId)}
                        />
                        <div className="fg-library-body">
                          <div className="fg-library-head">
                            <strong>{item.title}</strong>
                            {item.periodLabel && <Badge size="sm" tone="neutral">{item.periodLabel}</Badge>}
                            {item.format && <Badge size="sm" tone="neutral">{item.format.toUpperCase()}</Badge>}
                            {!item.available && <Badge size="sm" tone="warning">暂不可用</Badge>}
                          </div>
                          {item.excerpt && <p>{item.excerpt}</p>}
                          <small>{[item.workflowId, item.version ? `版本 ${item.version}` : '', item.updatedAt].filter(Boolean).join(' · ')}</small>
                        </div>
                      </label>
                    </li>
                  );
                })}
              </ul>
            )}
            <div className="fg-material-footer">
              <small>已选 <span className="is-num">{repSelected.size}</span> 份</small>
              <Button
                variant="primary"
                size="sm"
                disabled={repSelected.size === 0 || attaching}
                pending={attaching}
                onClick={() => void attachSelected('report')}
              >
                引用所选
              </Button>
            </div>
          </div>
        )}
      </div>
    </GlassModal>
  );
}
