import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  fetchPreviewStatus,
  hasOfficeChangesSince,
  renderDocumentPreview,
  reportRequest,
  type DocumentPreviewStatus,
  type DraftFile,
  type Period,
  type ReportObject,
} from '../../../report-editor-api';
import { ALL_OFFICE_SECTIONS, isProseObject, type OfficeChange } from './reader-types';

export function useReaderOfficeState({
  api,
  base,
  run,
  filenames,
  versions,
  canvasMode,
  onRunChange,
  onError,
  onNotice,
}: {
  api: string;
  base: string;
  run: Period;
  filenames: string[];
  versions: Record<string, { sha: string }[]>;
  canvasMode: 'edit' | 'pdf' | 'split';
  onRunChange: (next: Period) => void;
  onError: (msg: string) => void;
  onNotice: (msg: string) => void;
}) {
  const [filename, setFilename] = useState(
    () =>
      run.editor?.assignment?.filename ||
      filenames.find((name) => /\.(docx|pptx|md|markdown)$/i.test(name)) ||
      filenames[0] ||
      '',
  );
  const [file, setFile] = useState<DraftFile>();
  const [fileLoading, setFileLoading] = useState(false);
  const [group, setGroup] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const [active, setActive] = useState('');
  const [changes, setChanges] = useState<Record<string, OfficeChange>>({});
  const [book, setBook] = useState('');
  const [collision, setCollision] = useState<DraftFile>();
  const [resolutions, setResolutions] = useState<Record<string, string>>({});
  const [syncing, setSyncing] = useState(false);
  const [officePending, setOfficePending] = useState(false);
  const [smartUpdateBusy, setSmartUpdateBusy] = useState(false);
  const [proposingRule, setProposingRule] = useState(false);
  const [previewInfo, setPreviewInfo] = useState<DocumentPreviewStatus | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const [previewNonce, setPreviewNonce] = useState(0);
  const loadId = useRef(0);
  const previewLoadId = useRef(0);
  const fileCacheRef = useRef<Map<string, DraftFile>>(new Map());
  const previewCacheRef = useRef<Map<string, DocumentPreviewStatus>>(new Map());

  const officeUrl = filename ? `${base}/editor/${encodeURIComponent(filename)}` : '';
  const fileCacheKey = filename ? `${run.id}::${filename}` : '';
  const books = filenames.filter((n) => n.toLowerCase().endsWith('.xlsx') && n !== filename);
  const workbook = book || books.find((n) => n.includes('图表')) || books[0] || '';
  const isSpreadsheet = filename.toLowerCase().endsWith('.xlsx');
  const dirtyCount = Object.keys(changes).length;

  const readOffice = useCallback(
    async (reset = false, editedRevision?: string) => {
      if (!officeUrl) return undefined;
      const ticket = ++loadId.current;
      const latest = await reportRequest<DraftFile>(officeUrl);
      if (ticket !== loadId.current) return undefined;
      if (fileCacheKey) {
        fileCacheRef.current.set(fileCacheKey, latest);
      }
      onRunChange(latest.run);
      onError('');
      if (editedRevision && latest.revision !== editedRevision) {
        setCollision(latest);
        setResolutions({});
        return latest;
      }
      setFile((prev) =>
        !reset &&
        prev &&
        prev.revision === latest.revision &&
        prev.items.length === latest.items.length
          ? prev
          : latest,
      );
      const uniqueGroups = [...new Set(latest.items.map((i) => i.group))];
      const defaultGroup =
        !filename.toLowerCase().endsWith('.xlsx') && uniqueGroups.length > 1
          ? ALL_OFFICE_SECTIONS
          : latest.items[0]?.group || '';
      setGroup((prev) =>
        !reset && (prev === ALL_OFFICE_SECTIONS || latest.items.some((i) => i.group === prev))
          ? prev
          : defaultGroup,
      );
      return latest;
    },
    [officeUrl, fileCacheKey, filename, onRunChange, onError],
  );

  useEffect(() => {
    if (!officeUrl) return;
    setSearch('');
    setPage(0);
    setActive('');
    setBook('');
    setChanges({});
    setCollision(undefined);
    setResolutions({});
    setPreviewError('');
    setPreviewLoading(false);
    previewLoadId.current++;

    const cached = fileCacheKey ? fileCacheRef.current.get(fileCacheKey) : undefined;
    if (cached) {
      setFile(cached);
      const uniqueGroups = [...new Set(cached.items.map((i) => i.group))];
      const defaultGroup =
        !filename.toLowerCase().endsWith('.xlsx') && uniqueGroups.length > 1
          ? ALL_OFFICE_SECTIONS
          : cached.items[0]?.group || '';
      setGroup(defaultGroup);
      const cachedPreview = previewCacheRef.current.get(
        `${fileCacheKey}::${cached.revision || ''}`,
      );
      setPreviewInfo(cachedPreview || null);
      setFileLoading(false);
    } else {
      setFile(undefined);
      setPreviewInfo(null);
      setFileLoading(true);
    }

    let stopped = false;
    readOffice(!cached)
      .catch((e) => {
        if (!stopped) onError((e as Error).message);
      })
      .finally(() => {
        if (!stopped) setFileLoading(false);
      });
    return () => {
      stopped = true;
      loadId.current++;
    };
  }, [readOffice, officeUrl, fileCacheKey, filename]);

  const triggerPreviewRender = useCallback(
    async (force = false) => {
      if (!filename || isSpreadsheet) return;
      const pKey = `${run.id}::${filename}::${file?.revision || ''}`;
      if (!force) {
        const cachedPreview = previewCacheRef.current.get(pKey);
        if (cachedPreview?.pdf_ready) {
          setPreviewInfo(cachedPreview);
          setPreviewError('');
          setPreviewLoading(false);
          return;
        }
      }
      const ticket = ++previewLoadId.current;
      setPreviewLoading(true);
      setPreviewError('');
      try {
        const status = await fetchPreviewStatus(api, run.id, filename);
        if (ticket !== previewLoadId.current) return;
        if (!status.available) {
          setPreviewInfo(status);
          return;
        }
        const rendered = await renderDocumentPreview(api, run.id, filename, force);
        if (ticket !== previewLoadId.current) return;
        previewCacheRef.current.set(pKey, rendered);
        setPreviewInfo(rendered);
        if (!rendered.pdf_ready) {
          setPreviewError(rendered.reason || '高保真排版生成未完成，已切换为可读结构化降级视图');
        }
        if (force || rendered.pdf_ready) {
          setPreviewNonce((n) => n + 1);
        }
      } catch (err) {
        if (ticket !== previewLoadId.current) return;
        const msg = (err as Error).message || '';
        setPreviewError(
          /timeout|timed out|abort/i.test(msg)
            ? '高保真 PDF 预览渲染超时，已自动降级为结构化文本视图'
            : msg || '高保真 PDF 预览生成失败，已自动降级为结构化文本视图',
        );
      } finally {
        if (ticket === previewLoadId.current) {
          setPreviewLoading(false);
        }
      }
    },
    [api, run.id, filename, isSpreadsheet, file?.revision],
  );

  useEffect(() => {
    if ((canvasMode === 'pdf' || canvasMode === 'split') && filename && !isSpreadsheet && file) {
      void triggerPreviewRender(false);
    }
  }, [canvasMode, file, filename, isSpreadsheet, triggerPreviewRender]);

  const groups = useMemo(() => [...new Set(file?.items.map((item) => item.group))], [file]);
  const visible = useMemo(
    () =>
      file?.items.filter((item) => {
        if (search) {
          return [item.group, item.label, item.value, item.source]
            .join(' ')
            .toLowerCase()
            .includes(search.toLowerCase());
        }
        if (group === ALL_OFFICE_SECTIONS) {
          return isSpreadsheet ? true : item.kind !== 'chart_number';
        }
        return item.group === group;
      }) || [],
    [file, group, search, isSpreadsheet],
  );
  const unfilled = useMemo(
    () =>
      file?.items.filter(
        (i) => ['text', 'chart_text', 'string'].includes(i.kind) && /\{\{[^}]+\}\}/.test(i.value),
      ).length || 0,
    [file],
  );
  const proseItems = useMemo(() => (file?.items || []).filter(isProseObject), [file]);
  const currentItem = file?.items.find((item) => item.id === active);
  const currentParagraphIndex = useMemo(
    () => (currentItem ? proseItems.findIndex((p) => p.id === currentItem.id) : -1),
    [currentItem, proseItems],
  );
  const series = useMemo(() => {
    const match = active.match(/^(.+:s\d+:(?:val|yVal):)\d+$/);
    if (!file || !match) return [];
    return file.items
      .filter((i) => i.id.startsWith(match[1]))
      .map((i) => changes[i.id]?.value ?? i.value)
      .filter((v) => v.trim())
      .map(Number)
      .filter(Number.isFinite);
  }, [file, active, changes]);

  const nativeConflict = Boolean(
    collision && file && hasOfficeChangesSince(collision.run.editor?.versions[filename] || [], file.revision),
  );

  async function saveOffice() {
    if (!file || !officeUrl) return;
    try {
      const res = await reportRequest<{ run: Period }>(officeUrl, {
        method: 'PATCH',
        body: JSON.stringify({ revision: file.revision, edits: Object.values(changes), origin: 'web' }),
      });
      onRunChange(res.run);
      setChanges({});
      onNotice('已保存本期修订');
      await readOffice();
    } catch (err) {
      const latest = await reportRequest<DraftFile>(officeUrl);
      if (latest.revision !== file.revision && dirtyCount) {
        setCollision(latest);
        setResolutions({});
      } else throw err;
    }
  }

  async function uploadWorkbook(input: File) {
    const form = new FormData();
    form.set('file', input);
    form.set('revision', 'new');
    form.set('base', 'new');
    await reportRequest(`${base}/editor/${encodeURIComponent(input.name)}/office`, { method: 'POST', body: form });
    await readOffice();
    setBook(input.name);
    onNotice(`已加入本期底稿 · ${input.name}`);
  }

  async function refreshChartsFromWorkbook() {
    if (!file || !officeUrl || !workbook) return;
    const res = await reportRequest<{ run: Period }>(officeUrl, {
      method: 'PATCH',
      body: JSON.stringify({
        revision: file.revision,
        edits: Object.values(changes),
        origin: 'web',
        workbook,
        workbook_revision: versions[workbook]?.at(-1)?.sha,
      }),
    });
    onRunChange(res.run);
    setChanges({});
    await readOffice();
  }

  async function promoteRule(item?: ReportObject) {
    const target = item || currentItem;
    if (!target || target.kind !== 'text') return;
    const editedVal = changes[target.id]?.value;
    if (!editedVal || editedVal.trim() === target.value.trim()) return;
    setProposingRule(true);
    try {
      await reportRequest(`${api}/report-style-rules`, {
        method: 'POST',
        body: JSON.stringify({
          mode: 'propose_from_diff',
          section_scope: target.group || '全部章节',
          before_text: target.value,
          after_text: editedVal,
          workflow_ids: [run.workflow],
        }),
      });
      onNotice('已沉淀为待确认长期写作规则');
    } finally {
      setProposingRule(false);
    }
  }

  async function applySmartImpact(itemId: string, action: 'accept' | 'dismiss') {
    if (!file || smartUpdateBusy) return;
    setSmartUpdateBusy(true);
    try {
      const res = await reportRequest<{ run: Period }>(`${base}/smart-update/apply-item`, {
        method: 'POST',
        body: JSON.stringify({ revision: file.revision, item_ids: [itemId], action }),
      });
      onRunChange(res.run);
      await readOffice();
    } finally {
      setSmartUpdateBusy(false);
    }
  }

  function discardChanges() {
    loadId.current++;
    setChanges({});
    if (collision) {
      setFile(collision);
      onRunChange(collision.run);
      setCollision(undefined);
    }
  }

  function locateObject(objectId: string) {
    const targetItem = file?.items.find((it) => it.id === objectId);
    if (!targetItem) return false;
    setSearch('');
    if (group !== ALL_OFFICE_SECTIONS && group !== targetItem.group) {
      setGroup(targetItem.group);
    }
    setActive(targetItem.id);
    return true;
  }

  return {
    filename,
    setFilename,
    file,
    fileLoading,
    setFile,
    officeUrl,
    group,
    setGroup,
    search,
    setSearch,
    page,
    setPage,
    active,
    setActive,
    changes,
    setChanges,
    book,
    setBook,
    books,
    workbook,
    isSpreadsheet,
    collision,
    setCollision,
    resolutions,
    setResolutions,
    syncing,
    setSyncing,
    officePending,
    setOfficePending,
    smartUpdateBusy,
    proposingRule,
    previewInfo,
    previewLoading,
    previewError,
    previewNonce,
    groups,
    visible,
    proseItems,
    unfilled,
    currentItem,
    currentParagraphIndex,
    series,
    dirtyCount,
    nativeConflict,
    readOffice,
    saveOffice,
    uploadWorkbook,
    refreshChartsFromWorkbook,
    promoteRule,
    applySmartImpact,
    discardChanges,
    locateObject,
    triggerPreviewRender,
    patchChange: (id: string, value: string, extra?: Partial<OfficeChange>) =>
      setChanges((p) => ({ ...p, [id]: { ...p[id], id, value, ...extra } })),
  };
}

export type ReaderOfficeController = ReturnType<typeof useReaderOfficeState>;
