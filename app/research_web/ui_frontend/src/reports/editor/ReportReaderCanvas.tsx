import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  notifyToast,
} from '../../components';
import {
  FinGPTInteractiveChart,
  parseInteractiveChartSpec,
} from '../../FinGPTInteractiveChart';
import { FinGPTSpreadsheetViewer } from '../../FinGPTSpreadsheetViewer';
import { ShellIcon } from '../../icons';
import type { InteractiveChartSpec } from '../../fingpt-m2-types';
import { buildReportSpreadsheetPreviewFromOfficeItems } from './ReportArtifactPreviewBridge';
import {
  fetchPreviewStatus,
  hasOfficeChangesSince,
  readLayoutPrefs,
  renderDocumentPreview,
  reportRequest,
  writeLayoutPrefs,
  type DocumentPreviewStatus,
  type DraftFile,
  type EditorLayoutPrefs,
  type ModernExportCapabilities,
  type Period,
  type PlaceholderSlotRule,
  type ReportObject,
} from '../../report-editor-api';

export function useReaderLayoutPrefs(scenario: string) {
  const [layoutPrefs, setLayoutPrefs] = useState<EditorLayoutPrefs>(() => readLayoutPrefs(scenario));
  useEffect(() => {
    setLayoutPrefs(readLayoutPrefs(scenario));
  }, [scenario]);

  function updateLayoutPrefs(patch: Partial<EditorLayoutPrefs>) {
    setLayoutPrefs((prev) => {
      const next: EditorLayoutPrefs = { ...prev, ...patch };
      if (patch.layout === 'focus') {
        next.leftCollapsed = true;
        if (patch.rightCollapsed === undefined) next.rightCollapsed = true;
      } else if (patch.layout === 'split_agent') {
        next.leftCollapsed = true;
        next.rightCollapsed = false;
      } else if (patch.layout === 'three_pane' && prev.layout !== 'three_pane') {
        next.leftCollapsed = false;
        next.rightCollapsed = false;
      }
      writeLayoutPrefs(scenario, next);
      return next;
    });
  }

  return { layoutPrefs, updateLayoutPrefs };
}

export interface OfficeChange {
  id: string;
  value: string;
  bold?: boolean;
  size?: number;
  after?: number;
  align?: string;
}

export interface ReaderDiffSegment {
  op: 'eq' | 'del' | 'ins';
  text: string;
}

export interface ReaderNumericCheck {
  status: 'consistent' | 'changed' | 'warning' | string;
  issues?: Array<{ category?: string; description?: string; original_value?: string; proposed_value?: string }>;
}

export interface ReaderTrackChangeOp {
  op_id: string;
  kind:
    | 'word_replace_paragraph'
    | 'word_insert_after'
    | 'word_add_comment'
    | 'excel_set_values'
    | 'excel_add_note'
    | 'ppt_replace_text'
    | string;
  target_index?: number | null;
  object_id?: string | null;
  original_text?: string;
  new_text?: string;
  anchor_text?: string;
  comment_text?: string;
  style?: string;
  reason?: string;
  use_track_changes?: boolean;
  diff_segments?: ReaderDiffSegment[];
  numeric_check?: ReaderNumericCheck;
}

export const ALL_OFFICE_SECTIONS = '__ALL__';
const PAGE_SIZE = 400;

function tokenizeForDiff(text: string): string[] {
  if (!text) return [];
  return text.match(/[A-Za-z0-9._%+-]+|\s+|[^\sA-Za-z0-9._%+-]/g) || [text];
}

export function computeInlineDiffSegments(original: string, proposed: string): ReaderDiffSegment[] {
  if (original === proposed) return original ? [{ op: 'eq', text: original }] : [];
  if (!original) return [{ op: 'ins', text: proposed }];
  if (!proposed) return [{ op: 'del', text: original }];

  const a = tokenizeForDiff(original);
  const b = tokenizeForDiff(proposed);
  if (a.length * b.length > 40000) {
    return [
      { op: 'del', text: original },
      { op: 'ins', text: proposed },
    ];
  }

  let prefix = 0;
  while (prefix < a.length && prefix < b.length && a[prefix] === b[prefix]) prefix++;
  let suffix = 0;
  while (
    suffix < a.length - prefix &&
    suffix < b.length - prefix &&
    a[a.length - 1 - suffix] === b[b.length - 1 - suffix]
  ) {
    suffix++;
  }

  const aMid = a.slice(prefix, a.length - suffix);
  const bMid = b.slice(prefix, b.length - suffix);
  const m = aMid.length;
  const n = bMid.length;
  const dp: number[][] = Array.from({ length: m + 1 }, () => new Array<number>(n + 1).fill(0));
  for (let i = m - 1; i >= 0; i--) {
    for (let j = n - 1; j >= 0; j--) {
      dp[i][j] = aMid[i] === bMid[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }

  const raw: ReaderDiffSegment[] = [];
  if (prefix > 0) raw.push({ op: 'eq', text: a.slice(0, prefix).join('') });
  let i = 0;
  let j = 0;
  while (i < m && j < n) {
    if (aMid[i] === bMid[j]) {
      raw.push({ op: 'eq', text: aMid[i] });
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      raw.push({ op: 'del', text: aMid[i] });
      i++;
    } else {
      raw.push({ op: 'ins', text: bMid[j] });
      j++;
    }
  }
  while (i < m) raw.push({ op: 'del', text: aMid[i++] });
  while (j < n) raw.push({ op: 'ins', text: bMid[j++] });
  if (suffix > 0) raw.push({ op: 'eq', text: a.slice(a.length - suffix).join('') });

  const merged: ReaderDiffSegment[] = [];
  for (const seg of raw) {
    if (!seg.text) continue;
    const prev = merged[merged.length - 1];
    if (prev && prev.op === seg.op) prev.text += seg.text;
    else merged.push({ ...seg });
  }
  return merged;
}

function fileFormatMeta(name: string): {
  icon: 'fileDocx' | 'filePptx' | 'fileXlsx' | 'filePdf' | 'fileMd';
  tone: 'docx' | 'pptx' | 'xlsx' | 'pdf' | 'md';
} {
  const lower = (name || '').toLowerCase();
  if (lower.endsWith('.pptx') || lower.endsWith('.ppt')) return { icon: 'filePptx', tone: 'pptx' };
  if (lower.endsWith('.xlsx') || lower.endsWith('.xls') || lower.endsWith('.csv')) {
    return { icon: 'fileXlsx', tone: 'xlsx' };
  }
  if (lower.endsWith('.pdf')) return { icon: 'filePdf', tone: 'pdf' };
  if (lower.endsWith('.md') || lower.endsWith('.markdown')) return { icon: 'fileMd', tone: 'md' };
  return { icon: 'fileDocx', tone: 'docx' };
}

export function isProseObject(item: ReportObject): boolean {
  return item.kind === 'text' || item.kind === 'chart_text';
}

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

export function ReaderConflictBanner({
  office,
  onRunChange,
  onPerform,
}: {
  office: ReaderOfficeController;
  onRunChange: (next: Period) => void;
  onPerform: (action: () => Promise<unknown>) => void;
}) {
  const { file, collision, nativeConflict, changes, resolutions } = office;
  if (!collision) return null;
  const changedItems = Object.values(changes);
  const latestItems = new Map(collision.items.map((item) => [item.id, item]));
  const conflicts = changedItems.filter((edit) => {
    const before = file?.items.find((i) => i.id === edit.id);
    const latest = latestItems.get(edit.id);
    if (!before || !latest || latest.kind !== before.kind) return true;
    return (['value', 'bold', 'align', 'size', 'after'] as const).some(
      (key) =>
        edit[key] !== undefined &&
        edit[key] !== before[key] &&
        latest[key] !== before[key] &&
        latest[key] !== edit[key],
    );
  });

  if (nativeConflict) {
    return (
      <section className="rwb-stack-sm rwb-re-conflict-box">
        <h3>Office 已回传新版，请重新核对修改位置</h3>
        <Button
          size="sm"
          onClick={() => {
            office.setChanges({});
            office.setCollision(undefined);
            onPerform(() => office.readOffice(true));
          }}
        >
          放弃本轮修改并打开新版
        </Button>
      </section>
    );
  }

  return (
    <section className="rwb-stack-sm rwb-re-conflict-box">
      <h3>稿件已有新版本，请核对改动</h3>
      {conflicts.map((edit) => (
        <div key={edit.id} className="rwb-stack-xs">
          <p>当前版本 · {latestItems.get(edit.id)?.value ?? '对象已移除'}</p>
          <p>我的修改 · {edit.value}</p>
          <Select
            value={resolutions[edit.id] || ''}
            onChange={(e) => office.setResolutions((r) => ({ ...r, [edit.id]: e.target.value }))}
          >
            <option value="">选择处理方式</option>
            <option value="current">保留当前版本</option>
            {latestItems.has(edit.id) && <option value="mine">采用我的修改</option>}
          </Select>
        </div>
      ))}
      <Button
        size="sm"
        disabled={conflicts.some((edit) => !resolutions[edit.id])}
        onClick={() => {
          const merged: Record<string, OfficeChange> = {};
          for (const edit of changedItems) {
            const before = file?.items.find((i) => i.id === edit.id);
            const latest = latestItems.get(edit.id);
            if (!before || !latest || resolutions[edit.id] === 'current') continue;
            merged[edit.id] = { ...edit };
          }
          office.setFile(collision);
          onRunChange(collision.run);
          office.setChanges(merged);
          office.setCollision(undefined);
        }}
      >
        合并到草稿
      </Button>
    </section>
  );
}

function SeriesPreview({ data }: { data: number[] }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const low = data.reduce((a, b) => Math.min(a, b), Infinity);
  const high = data.reduce((a, b) => Math.max(a, b), -Infinity);
  useEffect(() => {
    const element = canvas.current;
    const context = element?.getContext('2d');
    if (!element || !context) return;
    context.clearRect(0, 0, element.width, element.height);
    context.strokeStyle = getComputedStyle(element).color;
    context.lineWidth = 2;
    context.beginPath();
    data.forEach((value, index) => {
      const x = 4 + ((element.width - 8) * index) / (data.length - 1);
      const y =
        high === low
          ? element.height / 2
          : 4 + ((element.height - 8) * (high - value)) / (high - low);
      context.lineTo(x, y);
    });
    context.stroke();
  }, [data, high, low]);
  if (data.length < 2) return null;
  return (
    <div className="rwb-re-series-box rwb-stack-xs">
      <small className="rwb-mono-num">
        系列走势 · {data.length} 点 · 最低 {low} · 最高 {high}
      </small>
      <canvas ref={canvas} width={640} height={140} aria-label="当前图表系列走势" />
    </div>
  );
}

function proseTierClass(item: ReportObject, value: string): string {
  const size = item.size || 0;
  const trimmed = value.trim();
  const classes = ['rwb-reader-prose'];
  if (/^[■▪◆]\s*/.test(trimmed)) classes.push('is-sec-h1');
  else if (/^(?:※※|[一二三四五六七八九十]+、)/.test(trimmed)) classes.push('is-sec-h2');
  else if (/^(?:图|表)\s*(?:\d+|[一二三四五六七八九十]+)\s*[：:.]/.test(trimmed)) classes.push('is-caption-title');
  else if (/^(?:数据来源|资料来源|注)\s*[：:]/.test(trimmed)) classes.push('is-source-note');
  else if (size >= 18) classes.push('is-h1');
  else if (size >= 14) classes.push('is-h2');
  else if (item.bold && trimmed.length > 0 && trimmed.length <= 42) classes.push('is-h3');
  else classes.push('is-body');
  if (item.bold) classes.push('is-bold');
  if (item.align === 'center') classes.push('is-align-center');
  else if (item.align === 'right') classes.push('is-align-right');
  return classes.join(' ');
}

function formatDisplayProse(value: string): string {
  const trimmed = value.trim();
  if (/^[■▪◆]\s*/.test(trimmed)) {
    return trimmed.replace(/^[■▪◆]\s*/, '');
  }
  if (/^※※\s*/.test(trimmed)) {
    return trimmed.replace(/^※※\s*/, '');
  }
  return value || '（空段落）';
}

type OutlineHeadingNode = {
  id: string;
  group: string;
  title: string;
  level: 1 | 2;
  kind: 'heading' | 'chart';
  chartPart?: string;
  chartGroup?: string;
};

function extractOutlineNodes(items: ReportObject[]): {
  nodes: OutlineHeadingNode[];
  anchoredChartGroups: Set<string>;
} {
  const chartsByAnchor = new Map<string, Array<{ chartPart: string; chartGroup: string; fallbackTitle: string }>>();
  const seenChartParts = new Set<string>();
  const textById = new Map<string, string>();
  for (const item of items) {
    if (item.kind === 'text') textById.set(item.id, (item.value || '').trim());
  }
  for (const item of items) {
    if (!item.anchor_after) continue;
    const m = item.id.match(CHART_SERIES_ID_RE);
    if (!m) continue;
    const chartPart = m[1];
    if (seenChartParts.has(chartPart)) continue;
    seenChartParts.add(chartPart);
    const anchorText = textById.get(item.anchor_after) || '';
    const captionTitle = /^(?:图|表)\s*(?:\d+|[一二三四五六七八九十]+)\s*[：:.]/.test(anchorText)
      ? anchorText
      : item.group || '图表';
    const list = chartsByAnchor.get(item.anchor_after) || [];
    list.push({ chartPart, chartGroup: item.group || '图表', fallbackTitle: captionTitle });
    chartsByAnchor.set(item.anchor_after, list);
  }

  const nodes: OutlineHeadingNode[] = [];
  const anchoredChartGroups = new Set<string>();

  for (const item of items) {
    if (!item.table_id && item.kind === 'text' && !(item.group && item.group.startsWith('图表'))) {
      const trimmed = (item.value || '').trim();
      if (
        trimmed &&
        trimmed.length <= 60 &&
        !/^\{\{[^}]+\}\}$/.test(trimmed) &&
        !/^(?:图|表)\s*(?:\d+|[一二三四五六七八九十]+)\s*[：:.]/.test(trimmed) &&
        !/^(?:数据来源|资料来源|注)\s*[：:]/.test(trimmed)
      ) {
        let level: 1 | 2 | null = null;
        let title = trimmed;
        if (/^[■▪◆]\s*/.test(trimmed)) {
          level = 1;
          title = trimmed.replace(/^[■▪◆]\s*/, '').trim();
        } else if (/^※※\s*/.test(trimmed)) {
          level = 2;
          title = trimmed.replace(/^※※\s*/, '').trim();
        } else if (/^#{1,2}\s+/.test(trimmed)) {
          level = 1;
          title = trimmed.replace(/^#+\s+/, '').trim();
        } else if (/^#{3,4}\s+/.test(trimmed)) {
          level = 2;
          title = trimmed.replace(/^#+\s+/, '').trim();
        } else if (/^[一二三四五六七八九十]+、/.test(trimmed)) {
          level = 1;
        } else if (/^（[一二三四五六七八九十]+）/.test(trimmed)) {
          level = 2;
        } else if (typeof item.size === 'number' && item.size >= 16) {
          level = 1;
        } else if (typeof item.size === 'number' && item.size >= 13.5 && item.bold) {
          level = 2;
        }
        if (level && title) {
          nodes.push({
            id: item.id,
            group: item.group || '正文',
            title,
            level,
            kind: 'heading',
          });
        }
      }
    }

    const anchored = chartsByAnchor.get(item.id);
    if (anchored && anchored.length) {
      for (const ch of anchored) {
        anchoredChartGroups.add(ch.chartGroup);
        nodes.push({
          id: `chart-anchor:${ch.chartPart}`,
          group: item.group || '正文',
          title: ch.fallbackTitle,
          level: 2,
          kind: 'chart',
          chartPart: ch.chartPart,
          chartGroup: ch.chartGroup,
        });
      }
    }
  }
  return { nodes, anchoredChartGroups };
}

function numericBadgeMeta(check?: ReaderNumericCheck): { label: string; tone: 'success' | 'warning' | 'neutral' } | null {
  if (!check || !check.status) return null;
  if (check.status === 'consistent') return { label: '数值一致', tone: 'success' };
  if (check.status === 'warning') return { label: '核对数字', tone: 'warning' };
  if (check.status === 'changed') return { label: '数据已更新', tone: 'neutral' };
  return null;
}

type WordTableRowBlock = {
  rowIndex: number;
  cells: Array<{ colIndex: number; items: ReportObject[] }>;
};

type ChartSeriesMeta = {
  seriesIndex: number;
  titleItem?: ReportObject;
  title: string;
};

type ChartTableRowBlock = {
  pointIndex: number;
  catItem?: ReportObject;
  cells: Array<{ seriesIndex: number; item?: ReportObject }>;
};

type RenderBlock =
  | { kind: 'heading'; key: string; title: string }
  | { kind: 'prose'; item: ReportObject; paraIndex: number }
  | { kind: 'word_table'; key: string; rows: WordTableRowBlock[] }
  | {
      kind: 'chart_table';
      key: string;
      chartPart: string;
      inline?: boolean;
      series: ChartSeriesMeta[];
      rows: ChartTableRowBlock[];
    }
  | { kind: 'table'; key: string; rows: Array<{ rowLabel: string; items: ReportObject[] }> };

const CHART_SERIES_ID_RE = /^(.+\/charts\/chart\d+\.xml):s(\d+):(tx|val|yVal|xVal|cat):(.+)$/;

function formatChartCellDisplay(
  raw: string,
  kind: string,
  role: 'cat' | 'val',
  seriesTitle: string,
): string {
  const trimmed = (raw || '').trim();
  if (!trimmed) return '—';
  if (kind !== 'chart_number') return trimmed;
  const num = Number(trimmed);
  if (!Number.isFinite(num)) return trimmed;
  if (role === 'cat' && Number.isInteger(num) && num >= 35000 && num <= 60000) {
    const dt = new Date(Date.UTC(1899, 11, 30) + num * 86400000);
    if (!Number.isNaN(dt.getTime())) {
      return dt.toISOString().slice(0, 10);
    }
  }
  if (role === 'val') {
    const looksPercent = /涨跌|涨幅|跌幅|收益|占比|比例|同比|环比|胜率|换手|%/.test(seriesTitle);
    if (looksPercent && Math.abs(num) <= 5) {
      const pct = num * 100;
      const sign = /涨跌|涨幅|跌幅|同比|环比|收益/.test(seriesTitle) && pct > 0 ? '+' : '';
      return `${sign}${pct.toFixed(2)}%`;
    }
    if (/[eE][+-]?\d+/.test(trimmed) || /\.\d{5,}/.test(trimmed)) {
      return Number(num.toFixed(4)).toLocaleString('zh-CN', { maximumFractionDigits: 4 });
    }
  }
  return trimmed;
}

function buildInteractiveChartSpecFromBlock(
  series: ChartSeriesMeta[],
  rows: ChartTableRowBlock[],
  changes: Record<string, { id: string; value: string }>,
  fallbackTitle: string,
): InteractiveChartSpec | null {
  if (!series.length || !rows.length) return null;

  // Downsample dense time series cleanly for responsive interactive rendering while preserving endpoints
  const maxChartPoints = 360;
  let sampledRows = rows;
  if (rows.length > maxChartPoints) {
    const step = (rows.length - 1) / (maxChartPoints - 1);
    const picked: ChartTableRowBlock[] = [];
    for (let i = 0; i < maxChartPoints; i += 1) {
      picked.push(rows[Math.round(i * step)]);
    }
    sampledRows = picked;
  }

  const categories = sampledRows.map((row) => {
    if (!row.catItem) return `#${row.pointIndex + 1}`;
    const raw = changes[row.catItem.id]?.value ?? row.catItem.value;
    return formatChartCellDisplay(raw, row.catItem.kind, 'cat', '');
  });

  const looksLikeDateSeries =
    categories.filter((c) => /^\d{4}-\d{2}-\d{2}$/.test(c)).length >=
    Math.max(3, Math.floor(categories.length * 0.5));

  const builtSeries = series
    .map((s, sIdx) => {
      const title =
        (s.titleItem ? changes[s.titleItem.id]?.value ?? s.titleItem.value : s.title).trim() ||
        `系列 ${s.seriesIndex}`;
      const rawNums = sampledRows.map((row) => {
        const item = row.cells[sIdx]?.item;
        if (!item) return null;
        const raw = (changes[item.id]?.value ?? item.value ?? '').trim();
        if (!raw) return null;
        const n = Number(raw);
        return Number.isFinite(n) ? n : null;
      });
      const finite = rawNums.filter((n): n is number => n !== null);
      if (!finite.length) return null;

      const looksPercent =
        /涨跌|涨幅|跌幅|收益|占比|比例|同比|环比|胜率|换手|%/.test(title) &&
        finite.every((n) => Math.abs(n) <= 5);
      const data = rawNums.map((n) => {
        if (n === null) return null;
        if (looksPercent) return Math.round(n * 10000) / 100;
        return Math.round(n * 10000) / 10000;
      });
      const isRight = /[(（]\s*右|右轴|right/i.test(title);
      return {
        name: title,
        data,
        axis: isRight ? ('right' as const) : ('left' as const),
        unit: looksPercent ? '%' : undefined,
        finiteScaled: data.filter((n): n is number => n !== null),
      };
    })
    .filter((item): item is NonNullable<typeof item> => item !== null);

  if (!builtSeries.length) return null;

  const hasRightAxis = builtSeries.some((s) => s.axis === 'right');
  const chartType: InteractiveChartSpec['type'] = hasRightAxis
    ? 'dual_axis'
    : looksLikeDateSeries || rows.length > 40
      ? 'line'
      : 'bar';

  const leftSeries = builtSeries.filter((s) => s.axis !== 'right');
  const rightSeries = builtSeries.filter((s) => s.axis === 'right');
  const leftUnit = leftSeries[0]?.unit;
  const rightUnit = rightSeries[0]?.unit;
  const allLeftNums = leftSeries.flatMap((s) => s.finiteScaled);
  const crossesZero =
    chartType === 'bar' &&
    allLeftNums.length > 0 &&
    Math.min(...allLeftNums) < 0 &&
    Math.max(...allLeftNums) > 0;

  const titleText =
    builtSeries.length === 1
      ? builtSeries[0].name
      : fallbackTitle || builtSeries.map((s) => s.name).join(' · ');

  return parseInteractiveChartSpec({
    version: 2,
    type: chartType,
    title: titleText,
    subtitle:
      rows.length > sampledRows.length
        ? `共 ${rows.length} 个数据点（抽样展示 ${sampledRows.length} 点）`
        : `共 ${rows.length} 项`,
    x_axis: { categories },
    y_axis: leftUnit ? { unit: leftUnit } : {},
    ...(hasRightAxis ? { y_axis_right: rightUnit ? { unit: rightUnit } : {} } : {}),
    ...(crossesZero ? { reference_lines: [{ value: 0, label: '0%', style: 'solid' }] } : {}),
    series: builtSeries.map(({ name, data, axis, unit }) => ({
      name,
      data,
      axis,
      ...(chartType === 'dual_axis' && (looksLikeDateSeries || rows.length > 40)
        ? { type: 'line' as const }
        : {}),
      ...(unit ? { unit } : {}),
    })),
  });
}

function buildChartTableFromItems(
  chartPart: string,
  sourceItems: ReportObject[],
): { series: ChartSeriesMeta[]; rows: ChartTableRowBlock[] } {
  const seriesMap = new Map<
    number,
    {
      seriesIndex: number;
      titleItem?: ReportObject;
      vals: Map<number, ReportObject>;
      cats: Map<number, ReportObject>;
    }
  >();
  const allIndices = new Set<number>();

  for (const it of sourceItems) {
    const m = it.id.match(CHART_SERIES_ID_RE);
    if (!m) continue;
    const sIdx = Number.parseInt(m[2], 10);
    const field = m[3];
    const suffix = m[4];
    if (!seriesMap.has(sIdx)) {
      seriesMap.set(sIdx, { seriesIndex: sIdx, vals: new Map(), cats: new Map() });
    }
    const entry = seriesMap.get(sIdx)!;
    if (field === 'tx') {
      if (!entry.titleItem) entry.titleItem = it;
    } else {
      const ptIdx = typeof it.point_index === 'number' ? it.point_index : Number.parseInt(suffix, 10);
      if (!Number.isFinite(ptIdx)) continue;
      allIndices.add(ptIdx);
      if (field === 'cat' || field === 'xVal') {
        if (!entry.cats.has(ptIdx)) entry.cats.set(ptIdx, it);
      } else {
        entry.vals.set(ptIdx, it);
      }
    }
  }

  const sortedSeries = [...seriesMap.values()].sort((a, b) => a.seriesIndex - b.seriesIndex);
  const series: ChartSeriesMeta[] = sortedSeries.map((s) => ({
    seriesIndex: s.seriesIndex,
    titleItem: s.titleItem,
    title: (s.titleItem?.value || '').trim() || `系列 ${s.seriesIndex}`,
  }));

  const sortedIndices = [...allIndices].sort((a, b) => a - b);
  const rows: ChartTableRowBlock[] = sortedIndices.map((ptIdx) => {
    let catItem: ReportObject | undefined;
    for (const s of sortedSeries) {
      if (s.cats.has(ptIdx)) {
        catItem = s.cats.get(ptIdx);
        break;
      }
    }
    return {
      pointIndex: ptIdx,
      catItem,
      cells: sortedSeries.map((s) => ({
        seriesIndex: s.seriesIndex,
        item: s.vals.get(ptIdx),
      })),
    };
  });
  return { series, rows };
}

function buildReaderBlocks(
  visible: ReportObject[],
  proseIndexById: Map<string, number>,
  showGroupHeaders: boolean,
  allFileItems?: ReportObject[],
): RenderBlock[] {
  const blocks: RenderBlock[] = [];
  let lastGroup = '';
  let pendingCells: ReportObject[] = [];
  let pendingWordTableId = '';
  let pendingWordTableItems: ReportObject[] = [];
  let pendingChartPart = '';
  let pendingChartItems: ReportObject[] = [];

  // Map anchored Word charts to the exact paragraph where they belong inline
  const anchoredChartsByPara = new Map<string, string[]>();
  const chartItemsByPart = new Map<string, ReportObject[]>();
  const emittedInlineCharts = new Set<string>();
  if (allFileItems) {
    for (const it of allFileItems) {
      const m = it.id.match(CHART_SERIES_ID_RE);
      if (!m) continue;
      const cp = m[1];
      const list = chartItemsByPart.get(cp) || [];
      list.push(it);
      chartItemsByPart.set(cp, list);
      if (it.anchor_after) {
        const parts = anchoredChartsByPara.get(it.anchor_after) || [];
        if (!parts.includes(cp)) {
          parts.push(cp);
          anchoredChartsByPara.set(it.anchor_after, parts);
        }
      }
    }
  }

  const flushCells = () => {
    if (!pendingCells.length) return;
    const rowMap = new Map<string, ReportObject[]>();
    for (const cell of pendingCells) {
      const rowMatch = cell.label.match(/^(?:第?\s*\d+\s*行|[A-Za-z]*(\d+)|R\d+)/);
      const rowKey = rowMatch ? rowMatch[0] : cell.label.split(/[·:：/\s]+/)[0] || cell.id;
      const list = rowMap.get(rowKey) || [];
      list.push(cell);
      rowMap.set(rowKey, list);
    }
    const rows = [...rowMap.entries()].map(([rowLabel, items]) => ({ rowLabel, items }));
    blocks.push({ kind: 'table', key: `tbl-${pendingCells[0].id}`, rows });
    pendingCells = [];
  };

  const flushChartTable = () => {
    if (!pendingChartItems.length) return;
    if (emittedInlineCharts.has(pendingChartPart)) {
      pendingChartPart = '';
      pendingChartItems = [];
      return;
    }
    const fullChartItems = chartItemsByPart.get(pendingChartPart) || pendingChartItems;
    const sourceItems = fullChartItems.length >= pendingChartItems.length ? fullChartItems : pendingChartItems;
    const { series, rows } = buildChartTableFromItems(pendingChartPart, sourceItems);
    blocks.push({
      kind: 'chart_table',
      key: `ctbl-${pendingChartPart}-${pendingChartItems[0].id}`,
      chartPart: pendingChartPart,
      inline: false,
      series,
      rows,
    });
    pendingChartPart = '';
    pendingChartItems = [];
  };

  const flushWordTable = () => {
    if (!pendingWordTableItems.length) return;
    const rowMap = new Map<number, Map<number, ReportObject[]>>();
    for (const it of pendingWordTableItems) {
      const r = typeof it.table_row === 'number' ? it.table_row : 0;
      const c = typeof it.table_col === 'number' ? it.table_col : 0;
      if (!rowMap.has(r)) rowMap.set(r, new Map());
      const colMap = rowMap.get(r)!;
      const list = colMap.get(c) || [];
      list.push(it);
      colMap.set(c, list);
    }
    const rows: WordTableRowBlock[] = [...rowMap.entries()]
      .sort((a, b) => a[0] - b[0])
      .map(([rowIndex, colMap]) => ({
        rowIndex,
        cells: [...colMap.entries()]
          .sort((a, b) => a[0] - b[0])
          .map(([colIndex, items]) => ({ colIndex, items })),
      }));
    blocks.push({
      kind: 'word_table',
      key: `wtbl-${pendingWordTableId}-${pendingWordTableItems[0].id}`,
      rows,
    });
    pendingWordTableId = '';
    pendingWordTableItems = [];
  };

  for (const item of visible) {
    if (showGroupHeaders && item.group && item.group !== lastGroup) {
      flushCells();
      flushWordTable();
      flushChartTable();
      if (item.group !== '正文' && !item.group.startsWith('图表')) {
        blocks.push({ kind: 'heading', key: `grp-${item.group}`, title: item.group });
      }
      lastGroup = item.group;
    }
    const chartMatch = item.id.match(CHART_SERIES_ID_RE);
    if (chartMatch) {
      flushCells();
      flushWordTable();
      const chartPart = chartMatch[1];
      if (pendingChartPart && pendingChartPart !== chartPart) {
        flushChartTable();
      }
      pendingChartPart = chartPart;
      pendingChartItems.push(item);
      continue;
    }
    flushChartTable();
    if (item.table_id) {
      flushCells();
      if (pendingWordTableId && pendingWordTableId !== item.table_id) {
        flushWordTable();
      }
      pendingWordTableId = item.table_id;
      pendingWordTableItems.push(item);
    } else if (isProseObject(item)) {
      flushCells();
      flushWordTable();
      blocks.push({
        kind: 'prose',
        item,
        paraIndex: proseIndexById.get(item.id) ?? -1,
      });
      const inlineCharts = anchoredChartsByPara.get(item.id);
      if (inlineCharts && inlineCharts.length) {
        for (const cp of inlineCharts) {
          if (emittedInlineCharts.has(cp)) continue;
          const cItems = chartItemsByPart.get(cp);
          if (!cItems || !cItems.length) continue;
          emittedInlineCharts.add(cp);
          const { series, rows } = buildChartTableFromItems(cp, cItems);
          if (series.length && rows.length) {
            blocks.push({
              kind: 'chart_table',
              key: `ctbl-inline-${cp}`,
              chartPart: cp,
              inline: true,
              series,
              rows,
            });
          }
        }
      }
    } else {
      flushWordTable();
      pendingCells.push(item);
    }
  }
  flushCells();
  flushWordTable();
  flushChartTable();
  return blocks;
}

function isSpreadsheetFilename(name: string): boolean {
  return /\.(xlsx|xls|xlsm|csv|tsv)$/i.test(name || '');
}

function CanvasFileSwitcher({
  filenames,
  activeFilename,
  onSelect,
}: {
  filenames: string[];
  activeFilename: string;
  onSelect: (name: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const wrapRef = useRef<HTMLDivElement>(null);
  const allFiles = useMemo(
    () => (filenames.length ? filenames : [activeFilename].filter(Boolean)),
    [filenames, activeFilename],
  );
  const activeFmt = fileFormatMeta(activeFilename || allFiles[0] || '');

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (ev: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(ev.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? allFiles.filter((n) => n.toLowerCase().includes(q)) : allFiles;
  }, [allFiles, query]);

  const primaryFiles = useMemo(() => filtered.filter((n) => !isSpreadsheetFilename(n)), [filtered]);
  const supportingFiles = useMemo(() => filtered.filter((n) => isSpreadsheetFilename(n)), [filtered]);

  if (allFiles.length <= 1) {
    return (
      <div className="rwb-reader-file-switcher" data-canvas-file-switcher="">
        <span className="rwb-reader-file-switcher-static">
          <span className={`rwb-rd-fmt-icon is-${activeFmt.tone}`} aria-hidden="true">
            <ShellIcon name={activeFmt.icon} />
          </span>
          <span className="rwb-ellipsis">{activeFilename || allFiles[0]}</span>
        </span>
      </div>
    );
  }

  return (
    <div className="rwb-reader-file-switcher" ref={wrapRef} data-canvas-file-switcher="">
      <button
        type="button"
        className="rwb-reader-file-switcher-btn"
        aria-expanded={open}
        aria-haspopup="listbox"
        data-canvas-file-trigger=""
        onClick={() => {
          const next = !open;
          setOpen(next);
          if (next) setQuery('');
        }}
      >
        <span className={`rwb-rd-fmt-icon is-${activeFmt.tone}`} aria-hidden="true">
          <ShellIcon name={activeFmt.icon} />
        </span>
        <span className="rwb-ellipsis">{activeFilename}</span>
        <ShellIcon name="chevronDown" />
      </button>

      {open && (
        <div className="rwb-re-popover rwb-re-file-popover" role="listbox" data-canvas-file-popover="">
          {allFiles.length > 4 && (
            <div className="rwb-re-popover-search">
              <ShellIcon name="search" />
              <input
                type="search"
                autoFocus
                placeholder="筛选文件或底稿…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>
          )}
          <div className="rwb-re-popover-list">
            {primaryFiles.length > 0 && (
              <>
                <div className="rwb-re-popover-group">主成稿</div>
                {primaryFiles.map((name) => {
                  const fmt = fileFormatMeta(name);
                  return (
                    <button
                      key={name}
                      type="button"
                      role="option"
                      aria-selected={name === activeFilename}
                      className={`rwb-re-popover-item${name === activeFilename ? ' is-active' : ''}`}
                      onClick={() => {
                        setOpen(false);
                        onSelect(name);
                      }}
                    >
                      <span className="rwb-re-popover-item-main">
                        <span className={`rwb-rd-fmt-icon is-${fmt.tone}`} aria-hidden="true">
                          <ShellIcon name={fmt.icon} />
                        </span>
                        <span className="rwb-ellipsis">{name}</span>
                      </span>
                      {name === activeFilename && <ShellIcon name="check" />}
                    </button>
                  );
                })}
              </>
            )}
            {supportingFiles.length > 0 && (
              <>
                <div className="rwb-re-popover-group">配套底稿（{supportingFiles.length}）</div>
                {supportingFiles.map((name) => {
                  const fmt = fileFormatMeta(name);
                  return (
                    <button
                      key={name}
                      type="button"
                      role="option"
                      aria-selected={name === activeFilename}
                      className={`rwb-re-popover-item${name === activeFilename ? ' is-active' : ''}`}
                      onClick={() => {
                        setOpen(false);
                        onSelect(name);
                      }}
                    >
                      <span className="rwb-re-popover-item-main">
                        <span className={`rwb-rd-fmt-icon is-${fmt.tone}`} aria-hidden="true">
                          <ShellIcon name={fmt.icon} />
                        </span>
                        <span className="rwb-ellipsis">{name}</span>
                      </span>
                      {name === activeFilename && <ShellIcon name="check" />}
                    </button>
                  );
                })}
              </>
            )}
            {filtered.length === 0 && <div className="rwb-re-popover-empty">无匹配文件</div>}
          </div>
        </div>
      )}
    </div>
  );
}

export function ReportReaderCanvas({
  title,
  period,
  office,
  filenames,
  canvasMode,
  locked,
  frozen,
  pendingOps,
  applyingOpId,
  pulsedOpId,
  onAcceptOp,
  onRejectOp,
  onDismissComment,
  onOpenSlotRuleByObject,
  chartSyncing = false,
  onSyncCharts,
  onAskFinGPT,
}: {
  title: string;
  period: string;
  office: ReaderOfficeController;
  filenames: string[];
  canvasMode: 'edit' | 'pdf' | 'split';
  locked: boolean;
  frozen: boolean;
  pendingOps: ReaderTrackChangeOp[];
  applyingOpId: string | null;
  pulsedOpId: string | null;
  onAcceptOp: (op: ReaderTrackChangeOp) => void;
  onRejectOp: (opId: string) => void;
  onDismissComment: (opId: string) => void;
  onOpenSlotRuleByObject?: (objectId: string) => void;
  chartSyncing?: boolean;
  onSyncCharts?: () => void;
  onAskFinGPT?: (payload: { objectId: string; label: string; prompt: string }) => void;
}) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [pdfZoom, setPdfZoom] = useState<75 | 100 | 125 | 150>(100);
  const [activePdfPage, setActivePdfPage] = useState(1);
  const [failedPdfPages, setFailedPdfPages] = useState<Record<number, boolean>>({});
  const [selectedQuote, setSelectedQuote] = useState<{
    text: string;
    objectId: string;
    label: string;
  } | null>(null);
  const pdfStageRef = useRef<HTMLDivElement>(null);
  const editColRef = useRef<HTMLDivElement>(null);
  const scrollSyncLockRef = useRef<{ source: 'pdf' | 'edit' | null; until: number }>({
    source: null,
    until: 0,
  });

  const handleSplitPaneScroll = useCallback((source: 'pdf' | 'edit') => {
    const now = Date.now();
    if (scrollSyncLockRef.current.source && scrollSyncLockRef.current.source !== source && now < scrollSyncLockRef.current.until) {
      return;
    }
    const fromEl = source === 'pdf' ? pdfStageRef.current : editColRef.current;
    const toEl = source === 'pdf' ? editColRef.current : pdfStageRef.current;
    if (!fromEl || !toEl) return;
    const fromMax = fromEl.scrollHeight - fromEl.clientHeight;
    const toMax = toEl.scrollHeight - toEl.clientHeight;
    if (fromMax <= 0 || toMax <= 0) return;
    const ratio = Math.max(0, Math.min(1, fromEl.scrollTop / fromMax));
    scrollSyncLockRef.current = { source, until: now + 120 };
    toEl.scrollTop = Math.round(ratio * toMax);
  }, []);
  const { file, filename, officeUrl, group, search, page, active, visible, proseItems, unfilled, series, changes } =
    office;

  const pdfPageCount = office.previewInfo?.page_count || 0;

  useEffect(() => {
    setEditingId(null);
    setSelectedQuote(null);
  }, [filename]);

  useEffect(() => {
    setActivePdfPage(1);
    setFailedPdfPages({});
  }, [filename, pdfPageCount, office.previewNonce, office.previewInfo]);

  const spreadsheetPreview = useMemo(() => {
    if (!office.isSpreadsheet || !file) return null;
    const downloadUrl = officeUrl
      ? officeUrl.replace(/\/editor\/([^/]+)$/, '/artifacts/$1')
      : '';
    return buildReportSpreadsheetPreviewFromOfficeItems(
      filename,
      file.items || [],
      downloadUrl,
      group && !group.startsWith('图表') ? group : undefined,
    );
  }, [office.isSpreadsheet, file, filename, officeUrl, group]);

  const jumpToPdfPage = useCallback(
    (nextPage: number) => {
      if (pdfPageCount <= 0) return;
      const clamped = Math.max(1, Math.min(pdfPageCount, nextPage));
      setActivePdfPage(clamped);
      const target = document.querySelector(`[data-pdf-page="${clamped}"]`);
      if (target && typeof target.scrollIntoView === 'function') {
        target.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    },
    [pdfPageCount],
  );

  const stepPdfZoom = useCallback((delta: -1 | 1) => {
    const steps: ReadonlyArray<75 | 100 | 125 | 150> = [75, 100, 125, 150];
    setPdfZoom((cur) => {
      const idx = steps.indexOf(cur);
      const nextIdx = Math.max(0, Math.min(steps.length - 1, idx + delta));
      return steps[nextIdx];
    });
  }, []);

  const pageCount = Math.ceil(visible.length / PAGE_SIZE);
  const pageItems = useMemo(
    () => visible.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE),
    [visible, page],
  );

  const proseIndexById = useMemo(() => {
    const map = new Map<string, number>();
    proseItems.forEach((item, idx) => map.set(item.id, idx));
    return map;
  }, [proseItems]);

  const blocks = useMemo(
    () =>
      buildReaderBlocks(
        pageItems,
        proseIndexById,
        !office.isSpreadsheet && group === ALL_OFFICE_SECTIONS && !search,
        file?.items,
      ),
    [pageItems, proseIndexById, office.isSpreadsheet, group, search, file?.items],
  );

  const opsByItemId = useMemo(() => {
    const replaceMap = new Map<string, ReaderTrackChangeOp>();
    const insertMap = new Map<string, ReaderTrackChangeOp[]>();
    const commentMap = new Map<string, ReaderTrackChangeOp[]>();

    for (const op of pendingOps) {
      let targetId = op.object_id || '';
      if (!targetId && typeof op.target_index === 'number' && proseItems[op.target_index]) {
        targetId = proseItems[op.target_index].id;
      }
      if (!targetId && proseItems.length > 0) {
        targetId = proseItems[0].id;
      }
      if (!targetId) continue;

      if (op.kind === 'word_replace_paragraph' || op.kind === 'ppt_replace_text') {
        replaceMap.set(targetId, op);
      } else if (op.kind === 'word_insert_after') {
        const list = insertMap.get(targetId) || [];
        list.push(op);
        insertMap.set(targetId, list);
      } else if (op.kind === 'word_add_comment') {
        const list = commentMap.get(targetId) || [];
        list.push(op);
        commentMap.set(targetId, list);
      }
    }
    return { replaceMap, insertMap, commentMap };
  }, [pendingOps, proseItems]);

  useEffect(() => {
    if (!pulsedOpId) return;
    const node = document.querySelector(`[data-tc-op-id="${CSS.escape(pulsedOpId)}"]`);
    if (node && typeof node.scrollIntoView === 'function') {
      node.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [pulsedOpId]);

  const previewFallbackReason = useMemo(() => {
    if (office.isSpreadsheet) return '';
    if (canvasMode !== 'pdf' && canvasMode !== 'split') return '';
    if (office.previewLoading) return '';
    if (office.previewError) return office.previewError;
    if (office.previewInfo && !office.previewInfo.available) {
      return (
        office.previewInfo.reason ||
        '当前环境未检测到 LibreOffice，无法生成 PDF 高保真排版，已自动切换至结构化文本与占位符预览'
      );
    }
    if (office.previewInfo && !office.previewInfo.pdf_ready) {
      return (
        office.previewInfo.reason ||
        '高保真排版页面尚未生成，已自动展示结构化文本与占位符视图'
      );
    }
    return '';
  }, [office.isSpreadsheet, canvasMode, office.previewLoading, office.previewError, office.previewInfo]);

  if (!file) {
    return (
      <div className="rwb-re-paper-wrap rwb-reader-stage" data-report-reader-canvas="">
        <div className="rwb-re-pdf-stage rwb-stack-sm" data-office-pdf-stage="">
          <div className="rwb-re-canvas-subbar rwb-reader-orig-bar">
            <CanvasFileSwitcher
              filenames={filenames}
              activeFilename={filename}
              onSelect={(name) => office.setFilename(name)}
            />
          </div>
          <div className="rwb-reader-loading-body">
            <StateView
              variant="loading"
              layout="detail"
              title={`正在打开 ${filename || '文档'}…`}
            />
          </div>
        </div>
      </div>
    );
  }

  const fileWithHF = file as DraftFile & { headers?: string[]; footers?: string[] };
  const wordFooters = (fileWithHF.footers || []).map((s) => s.trim()).filter(Boolean);

  const viewingSpreadsheetChart = Boolean(office.isSpreadsheet && group && group.startsWith('图表'));
  const showFallbackStructuredView = Boolean(previewFallbackReason);
  const showPdfPane =
    (canvasMode === 'pdf' || canvasMode === 'split') &&
    !showFallbackStructuredView &&
    !viewingSpreadsheetChart;
  const showEditPane =
    canvasMode === 'edit' ||
    canvasMode === 'split' ||
    showFallbackStructuredView ||
    viewingSpreadsheetChart;
  const isSplitView = canvasMode === 'split' && showPdfPane && showEditPane;

  return (
    <div
      className={`rwb-re-paper-wrap rwb-reader-stage${isSplitView ? ' is-split-view' : ''}`}
      data-report-reader-canvas=""
    >
      {showPdfPane && (
        <div
          ref={pdfStageRef}
          className="rwb-re-pdf-stage rwb-stack-sm"
          data-office-pdf-stage=""
          onScroll={isSplitView ? () => handleSplitPaneScroll('pdf') : undefined}
        >
          <div className="rwb-re-canvas-subbar rwb-reader-orig-bar">
            <CanvasFileSwitcher
              filenames={filenames}
              activeFilename={filename}
              onSelect={(name) => office.setFilename(name)}
            />
            <div className="rwb-reader-orig-meta">
              {office.isSpreadsheet && office.groups.length > 0 && (
                <span className="rwb-reader-unfilled-meta rwb-mono-num">
                  {office.groups.filter((g) => !g.startsWith('图表')).length || office.groups.length} 个工作表
                </span>
              )}
              {office.books.length > 0 && !office.isSpreadsheet && !locked && onSyncCharts && (
                <Button
                  size="sm"
                  variant="ghost"
                  pending={chartSyncing}
                  data-sync-charts-inline=""
                  data-tooltip={`从配套底稿 ${office.workbook || office.books[0]} 同步图表到 Word`}
                  onClick={onSyncCharts}
                >
                  <ShellIcon name="fileXlsx" />
                  <span>同步图表</span>
                </Button>
              )}
              {!office.isSpreadsheet && (
                <Button
                  size="sm"
                  variant="ghost"
                  pending={office.previewLoading}
                  aria-label="重新渲染原版 PDF 预览"
                  data-tooltip="重新渲染原版 PDF 预览"
                  onClick={() => void office.triggerPreviewRender(true)}
                >
                  <ShellIcon name="refresh" />
                </Button>
              )}
            </div>
          </div>
          {office.isSpreadsheet && spreadsheetPreview ? (
            <div className="rwb-reader-xlsx-stage" data-office-spreadsheet-stage="">
              <FinGPTSpreadsheetViewer
                preview={spreadsheetPreview}
                showDownload={false}
                onSelectSheet={(sheetName) => office.setGroup(sheetName)}
              />
            </div>
          ) : office.previewLoading && !office.previewInfo?.pdf_ready ? (
            <StateView
              variant="loading"
              layout="detail"
              title="正在渲染高保真原版排版…"
            />
          ) : office.previewInfo?.pdf_ready && office.previewInfo.page_count > 0 ? (
            <div className={`rwb-re-pdf-pages is-zoom-${pdfZoom}`}>
              {Array.from({ length: office.previewInfo.page_count }, (_, idx) => idx + 1).map(
                (pageNum) => (
                  <figure
                    key={`${filename}-${office.previewNonce}-${pageNum}`}
                    className="rwb-re-pdf-sheet rwb-reader-orig-sheet"
                    data-pdf-page={pageNum}
                    onMouseEnter={() => setActivePdfPage(pageNum)}
                  >
                    {failedPdfPages[pageNum] ? (
                      <div className="rwb-reader-pdf-page-err">
                        <span className="rwb-muted-sm">第 {pageNum} 页渲染图片加载失败</span>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => void office.triggerPreviewRender(true)}
                        >
                          <ShellIcon name="refresh" />
                          <span>重新加载</span>
                        </Button>
                      </div>
                    ) : (
                      <img
                        src={`${officeUrl}/preview-pages/${pageNum}?rev=${encodeURIComponent(file.revision || '0')}&v=${office.previewNonce}`}
                        alt={`第 ${pageNum} 页`}
                        loading={pageNum <= 3 ? 'eager' : 'lazy'}
                        onError={() =>
                          setFailedPdfPages((prev) => ({ ...prev, [pageNum]: true }))
                        }
                      />
                    )}
                    <figcaption className="rwb-mono-num">
                      第 {pageNum} / {office.previewInfo?.page_count} 页
                    </figcaption>
                  </figure>
                ),
              )}
              <div className="rwb-pdf-floating-dock" data-pdf-viewer-dock="">
                <button
                  type="button"
                  className="rwb-pdf-dock-btn"
                  aria-label="上一页"
                  disabled={activePdfPage <= 1}
                  onClick={() => jumpToPdfPage(activePdfPage - 1)}
                >
                  ‹
                </button>
                <span className="rwb-pdf-dock-label rwb-mono-num">
                  {activePdfPage} / {pdfPageCount}
                </span>
                <button
                  type="button"
                  className="rwb-pdf-dock-btn"
                  aria-label="下一页"
                  disabled={activePdfPage >= pdfPageCount}
                  onClick={() => jumpToPdfPage(activePdfPage + 1)}
                >
                  ›
                </button>
                <span className="rwb-pdf-dock-sep" aria-hidden="true" />
                <button
                  type="button"
                  className="rwb-pdf-dock-btn"
                  aria-label="缩小"
                  disabled={pdfZoom <= 75}
                  onClick={() => stepPdfZoom(-1)}
                >
                  −
                </button>
                <button
                  type="button"
                  className="rwb-pdf-dock-label rwb-pdf-dock-reset rwb-mono-num"
                  data-tooltip="重置缩放 100%"
                  onClick={() => setPdfZoom(100)}
                >
                  {pdfZoom}%
                </button>
                <button
                  type="button"
                  className="rwb-pdf-dock-btn"
                  aria-label="放大"
                  disabled={pdfZoom >= 150}
                  onClick={() => stepPdfZoom(1)}
                >
                  +
                </button>
              </div>
            </div>
          ) : office.previewInfo?.pdf_ready ? (
            <iframe
              className="rwb-re-pdf-frame"
              title={`${filename} 原版排版`}
              src={`${officeUrl}/preview.pdf?v=${office.previewNonce}`}
            />
          ) : (
            <div className="rwb-stack-sm" data-preview-fallback-canvas="">
              <StatusBanner
                tone="warning"
                actions={
                  <Button
                    size="sm"
                    variant="secondary"
                    pending={office.previewLoading}
                    data-retry-hi-fi-preview=""
                    onClick={() => void office.triggerPreviewRender(true)}
                  >
                    <ShellIcon name="refresh" />
                    <span>重试高保真预览</span>
                  </Button>
                }
              >
                尚未生成高保真 PDF 页面，已展示可读结构化视图，绝不白屏。
              </StatusBanner>
              <article className="rwb-re-paper rwb-reader-paper" aria-label={`${filename} 结构化降级预览`}>
                <div className="rwb-reader-body">
                  {blocks.map((block) =>
                    block.kind === 'heading' ? (
                      <h2 key={block.key} className="rwb-reader-section-title">
                        {block.title}
                      </h2>
                    ) : block.kind === 'prose' ? (
                      <p key={block.item.id} className={proseTierClass(block.item, block.item.value)}>
                        {changes[block.item.id]?.value ?? block.item.value}
                      </p>
                    ) : null,
                  )}
                </div>
              </article>
            </div>
          )}
        </div>
      )}
      {showEditPane && (
        <div
          ref={editColRef}
          className="rwb-stack-sm rwb-reader-edit-col"
          data-preview-fallback-canvas={showFallbackStructuredView ? '' : undefined}
          onScroll={isSplitView ? () => handleSplitPaneScroll('edit') : undefined}
        >
          {showFallbackStructuredView && (
            <div data-preview-fallback-banner="">
              <StatusBanner
                tone="warning"
                actions={
                  <Button
                    size="sm"
                    variant="secondary"
                    pending={office.previewLoading}
                    data-retry-hi-fi-preview=""
                    onClick={() => void office.triggerPreviewRender(true)}
                  >
                    <ShellIcon name="refresh" />
                    <span>重试高保真预览</span>
                  </Button>
                }
              >
                {previewFallbackReason}
              </StatusBanner>
            </div>
          )}
          <article className="rwb-re-paper rwb-reader-paper" aria-label={filename}>
          {/* Clean Editorial Paper Header: Hidden in Split View to avoid duplicating left file bar */}
          {!isSplitView && (
          <header className="rwb-reader-word-header" data-word-running-header="">
            <CanvasFileSwitcher
              filenames={filenames}
              activeFilename={filename}
              onSelect={(name) => office.setFilename(name)}
            />
            {unfilled > 0 && (
              <span className="rwb-reader-unfilled-meta rwb-mono-num">待填 {unfilled} 处</span>
            )}
          </header>
          )}

          {pageCount > 1 && !(blocks.length === 1 && blocks[0].kind === 'chart_table') && (
            <div className="rwb-action-row rwb-re-pager">
              <Button size="sm" variant="ghost" disabled={!page} onClick={() => office.setPage(page - 1)}>
                上一页
              </Button>
              <span className="rwb-muted-sm rwb-mono-num">
                第 {page + 1} / {pageCount} 页
              </span>
              <Button
                size="sm"
                variant="ghost"
                disabled={page + 1 >= pageCount}
                onClick={() => office.setPage(page + 1)}
              >
                下一页
              </Button>
            </div>
          )}

          {blocks.length === 0 ? (
            <StateView variant="empty" title="当前视图暂无可阅读内容" />
          ) : (
            <div
              className="rwb-reader-body"
              onMouseUp={() => {
                if (!onAskFinGPT || office.isSpreadsheet) return;
                const sel = typeof window !== 'undefined' ? window.getSelection() : null;
                const raw = (sel?.toString() || '').trim();
                if (raw.length < 2 || raw.length > 400) {
                  setSelectedQuote(null);
                  return;
                }
                const anchorEl =
                  sel?.anchorNode instanceof Element
                    ? sel.anchorNode
                    : sel?.anchorNode?.parentElement || null;
                const blockEl = anchorEl?.closest('[data-reader-para-id]') as HTMLElement | null;
                const oid = blockEl?.getAttribute('data-reader-para-id') || active || '';
                const matchedItem = file.items.find((it) => it.id === oid);
                setSelectedQuote({
                  text: raw,
                  objectId: oid,
                  label: matchedItem?.label || '选中文字',
                });
              }}
            >
              {selectedQuote && onAskFinGPT && !locked && (
                <div className="rwb-reader-sel-bar" data-selection-float-bar="">
                  <span className="rwb-reader-sel-quote rwb-ellipsis">
                    已选「{selectedQuote.text.slice(0, 28)}
                    {selectedQuote.text.length > 28 ? '…' : ''}」
                  </span>
                  <div className="rwb-reader-sel-actions">
                    <button
                      type="button"
                      className="rwb-reader-sel-btn"
                      onClick={() => {
                        onAskFinGPT({
                          objectId: selectedQuote.objectId,
                          label: selectedQuote.label,
                          prompt: `/polish 请润色选中表述「${selectedQuote.text}」：`,
                        });
                        setSelectedQuote(null);
                      }}
                    >
                      润色
                    </button>
                    <button
                      type="button"
                      className="rwb-reader-sel-btn"
                      onClick={() => {
                        onAskFinGPT({
                          objectId: selectedQuote.objectId,
                          label: selectedQuote.label,
                          prompt: `/check 请核对选中表述「${selectedQuote.text}」的数据口径与底稿一致性`,
                        });
                        setSelectedQuote(null);
                      }}
                    >
                      核数
                    </button>
                    <button
                      type="button"
                      className="rwb-reader-sel-btn"
                      onClick={() => {
                        onAskFinGPT({
                          objectId: selectedQuote.objectId,
                          label: selectedQuote.label,
                          prompt: `/rerun 请结合最新底稿重写「${selectedQuote.text}」：`,
                        });
                        setSelectedQuote(null);
                      }}
                    >
                      重写
                    </button>
                    <button
                      type="button"
                      className="rwb-reader-sel-btn is-primary"
                      onClick={() => {
                        onAskFinGPT({
                          objectId: selectedQuote.objectId,
                          label: selectedQuote.label,
                          prompt: `关于「${selectedQuote.text}」：`,
                        });
                        setSelectedQuote(null);
                      }}
                    >
                      问 FinGPT
                    </button>
                    <button
                      type="button"
                      className="rwb-reader-sel-close"
                      aria-label="关闭划词条"
                      onClick={() => setSelectedQuote(null)}
                    >
                      <ShellIcon name="close" />
                    </button>
                  </div>
                </div>
              )}
              {office.isSpreadsheet && office.currentItem && onAskFinGPT && (
                <div className="rwb-reader-xlsx-cite" data-xlsx-cite-bar="">
                  <span className="rwb-reader-xlsx-cite-info rwb-ellipsis">
                    <strong className="rwb-mono-num">{office.currentItem.label}</strong>
                    <span>{office.currentItem.value || '（空）'}</span>
                  </span>
                  <button
                    type="button"
                    className="rwb-reader-sel-btn is-primary"
                    data-xlsx-cite-fingpt=""
                    onClick={() => {
                      const it = office.currentItem!;
                      const coord = `${filename}!${it.label}`;
                      onAskFinGPT({
                        objectId: it.id,
                        label: coord,
                        prompt: `请引用底稿数据 @${coord}（当前值：${it.value || '空'}）更新正文表述：`,
                      });
                    }}
                  >
                    引用到 FinGPT
                  </button>
                </div>
              )}
              {blocks.map((block) => {
                if (block.kind === 'heading') {
                  return (
                    <h2 key={block.key} className="rwb-reader-section-title">
                      {block.title}
                    </h2>
                  );
                }

                if (block.kind === 'chart_table') {
                  const chartSpec = buildInteractiveChartSpecFromBlock(
                    block.series,
                    block.rows,
                    changes,
                    block.inline || group === '正文' ? '' : group || filename,
                  );
                  const tableMarkup = (
                    <div
                      className="rwb-reader-word-table-wrap rwb-reader-chart-table-wrap"
                      data-chart-data-table=""
                    >
                      <table className="rwb-reader-word-table rwb-reader-chart-table">
                        <thead>
                          <tr className="is-header-row">
                            <th className="rwb-ctbl-cat-col">分类 / 项</th>
                            {block.series.map((s) => {
                              const titleItem = s.titleItem;
                              const titleVal = titleItem
                                ? changes[titleItem.id]?.value ?? titleItem.value
                                : s.title;
                              return (
                                <th
                                  key={s.seriesIndex}
                                  className="rwb-ctbl-num-col"
                                  onClick={() => titleItem && office.setActive(titleItem.id)}
                                >
                                  {titleVal || `系列 ${s.seriesIndex}`}
                                </th>
                              );
                            })}
                          </tr>
                        </thead>
                        <tbody>
                          {block.rows.map((row) => {
                            const catItem = row.catItem;
                            const catRaw = catItem
                              ? changes[catItem.id]?.value ?? catItem.value
                              : `#${row.pointIndex + 1}`;
                            const catDisplay = catItem
                              ? formatChartCellDisplay(catRaw, catItem.kind, 'cat', '')
                              : catRaw;
                            const isEditingCat = Boolean(catItem && editingId === catItem.id && !frozen);
                            return (
                              <tr key={row.pointIndex}>
                                <td
                                  className={`rwb-ctbl-cat-col${catItem && active === catItem.id ? ' is-selected' : ''}`}
                                  onClick={() => catItem && office.setActive(catItem.id)}
                                  onDoubleClick={() => {
                                    if (catItem && !frozen) {
                                      office.setActive(catItem.id);
                                      setEditingId(catItem.id);
                                    }
                                  }}
                                >
                                  {isEditingCat && catItem ? (
                                    <input
                                      className="rwb-reader-inline-cell"
                                      autoFocus
                                      value={catRaw}
                                      onChange={(e) => office.patchChange(catItem.id, e.target.value)}
                                      onBlur={() => setEditingId(null)}
                                      onKeyDown={(e) => {
                                        if (e.key === 'Enter' || e.key === 'Escape') setEditingId(null);
                                      }}
                                    />
                                  ) : (
                                    catDisplay
                                  )}
                                </td>
                                {row.cells.map((cell, cIdx) => {
                                  const sMeta = block.series[cIdx];
                                  const item = cell.item;
                                  const rawVal = item ? changes[item.id]?.value ?? item.value : '';
                                  const displayVal = item
                                    ? formatChartCellDisplay(rawVal, item.kind, 'val', sMeta?.title || '')
                                    : '—';
                                  const isEditingCell = Boolean(item && editingId === item.id && !frozen);
                                  const isNeg = displayVal.startsWith('-');
                                  const isPos = displayVal.startsWith('+');
                                  return (
                                    <td
                                      key={cell.seriesIndex}
                                      className={[
                                        'rwb-ctbl-num-col',
                                        'rwb-mono-num',
                                        item && active === item.id ? 'is-selected' : '',
                                        isPos ? 'is-pos' : '',
                                        isNeg ? 'is-neg' : '',
                                      ]
                                        .filter(Boolean)
                                        .join(' ')}
                                      data-tooltip={
                                        item
                                          ? `${sMeta?.title || ''} · 原始值 ${rawVal}${item.source ? ` · ${item.source}` : ''}`
                                          : undefined
                                      }
                                      onClick={() => item && office.setActive(item.id)}
                                      onDoubleClick={() => {
                                        if (item && !frozen) {
                                          office.setActive(item.id);
                                          setEditingId(item.id);
                                        }
                                      }}
                                    >
                                      {isEditingCell && item ? (
                                        <input
                                          className="rwb-reader-inline-cell"
                                          autoFocus
                                          value={rawVal}
                                          onChange={(e) => office.patchChange(item.id, e.target.value)}
                                          onBlur={() => setEditingId(null)}
                                          onKeyDown={(e) => {
                                            if (e.key === 'Enter' || e.key === 'Escape') setEditingId(null);
                                          }}
                                        />
                                      ) : (
                                        displayVal
                                      )}
                                    </td>
                                  );
                                })}
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  );
                  return (
                    <div
                      key={block.key}
                      className={`rwb-reader-chart-bundle${block.inline ? ' is-inline' : ''}`}
                      data-chart-bundle=""
                      data-chart-anchor={block.chartPart}
                    >
                      {chartSpec && (
                        <div className="rwb-reader-chart-visual" data-chart-visual="">
                          <FinGPTInteractiveChart spec={chartSpec} compact={Boolean(block.inline)} />
                        </div>
                      )}
                      {block.inline ? (
                        <details className="rwb-re-collapse rwb-reader-inline-chart-data">
                          <summary>
                            <span>查看 / 编辑图表数据表（{block.rows.length} 项）</span>
                            <ShellIcon name="chevronDown" />
                          </summary>
                          {tableMarkup}
                        </details>
                      ) : (
                        tableMarkup
                      )}
                    </div>
                  );
                }

                if (block.kind === 'word_table') {
                  return (
                    <div key={block.key} className="rwb-reader-word-table-wrap" data-word-table="">
                      <table className="rwb-reader-word-table">
                        <tbody>
                          {block.rows.map((row) => (
                            <tr
                              key={row.rowIndex}
                              className={row.rowIndex === 0 ? 'is-header-row' : undefined}
                            >
                              {row.cells.map((cell) => {
                                const CellTag = row.rowIndex === 0 ? 'th' : 'td';
                                const primary = cell.items[0];
                                const isCellSelected = cell.items.some((it) => it.id === active);
                                return (
                                  <CellTag
                                    key={cell.colIndex}
                                    className={isCellSelected ? 'is-selected' : undefined}
                                    onClick={() => primary && office.setActive(primary.id)}
                                  >
                                    {cell.items.map((cellItem) => {
                                      const cellVal = changes[cellItem.id]?.value ?? cellItem.value;
                                      const isEditingCell = editingId === cellItem.id && !frozen;
                                      const cellReplaceOp = opsByItemId.replaceMap.get(cellItem.id);
                                      const cellDiff = cellReplaceOp
                                        ? cellReplaceOp.diff_segments?.length
                                          ? cellReplaceOp.diff_segments
                                          : computeInlineDiffSegments(
                                              cellReplaceOp.original_text ?? cellVal,
                                              cellReplaceOp.new_text ?? '',
                                            )
                                        : null;
                                      if (isEditingCell) {
                                        return (
                                          <input
                                            key={cellItem.id}
                                            className="rwb-reader-inline-cell"
                                            autoFocus
                                            value={cellVal}
                                            onChange={(e) => office.patchChange(cellItem.id, e.target.value)}
                                            onBlur={() => setEditingId(null)}
                                            onKeyDown={(e) => {
                                              if (e.key === 'Enter' || e.key === 'Escape') setEditingId(null);
                                            }}
                                          />
                                        );
                                      }
                                      if (cellDiff) {
                                        return (
                                          <span key={cellItem.id} className="rwb-wtbl-line" data-inline-track-change="">
                                            {cellDiff.map((seg, sIdx) =>
                                              seg.op === 'del' ? (
                                                <del key={sIdx} className="rwb-tc-del">{seg.text}</del>
                                              ) : seg.op === 'ins' ? (
                                                <ins key={sIdx} className="rwb-tc-ins">{seg.text}</ins>
                                              ) : (
                                                <span key={sIdx}>{seg.text}</span>
                                              ),
                                            )}
                                          </span>
                                        );
                                      }
                                      return (
                                        <span
                                          key={cellItem.id}
                                          className="rwb-wtbl-line"
                                          onDoubleClick={(e) => {
                                            e.stopPropagation();
                                            if (!frozen) {
                                              office.setActive(cellItem.id);
                                              setEditingId(cellItem.id);
                                            }
                                          }}
                                        >
                                          {cellVal}
                                        </span>
                                      );
                                    })}
                                  </CellTag>
                                );
                              })}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  );
                }

                if (block.kind === 'table') {
                  return (
                    <div key={block.key} className="rwb-reader-table-wrap">
                      <table className="rwb-reader-table">
                        <tbody>
                          {block.rows.map((row) => (
                            <tr key={row.rowLabel}>
                              {row.items.length === 1 ? (
                                <>
                                  <th>{row.items[0].label}</th>
                                  <td
                                    className={active === row.items[0].id ? 'is-selected' : ''}
                                    onClick={() => office.setActive(row.items[0].id)}
                                  >
                                    {changes[row.items[0].id]?.value ?? row.items[0].value}
                                  </td>
                                </>
                              ) : (
                                row.items.map((cell) => {
                                  const cellVal = changes[cell.id]?.value ?? cell.value;
                                  const isEditingCell = editingId === cell.id && !frozen && !['formula', 'readonly'].includes(cell.kind);
                                  return (
                                    <td
                                      key={cell.id}
                                      className={active === cell.id ? 'is-selected' : ''}
                                      data-tooltip={cell.source ? `${cell.label} · 源: ${cell.source}` : cell.label}
                                      onClick={() => office.setActive(cell.id)}
                                      onDoubleClick={() => {
                                        if (!frozen && !['formula', 'readonly'].includes(cell.kind)) {
                                          office.setActive(cell.id);
                                          setEditingId(cell.id);
                                        }
                                      }}
                                    >
                                      {isEditingCell ? (
                                        <input
                                          className="rwb-reader-inline-cell"
                                          autoFocus
                                          value={cellVal}
                                          onChange={(e) => office.patchChange(cell.id, e.target.value)}
                                          onBlur={() => setEditingId(null)}
                                          onKeyDown={(e) => {
                                            if (e.key === 'Enter' || e.key === 'Escape') setEditingId(null);
                                          }}
                                        />
                                      ) : (
                                        <span>{cellVal}</span>
                                      )}
                                    </td>
                                  );
                                })
                              )}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  );
                }

                const { item, paraIndex } = block;
                const edit = changes[item.id];
                const value = edit?.value ?? item.value;
                const isSelected = active === item.id;
                const isEditing = editingId === item.id && !frozen;
                const replaceOp = opsByItemId.replaceMap.get(item.id);
                const insertOps = opsByItemId.insertMap.get(item.id) || [];
                const commentOps = opsByItemId.commentMap.get(item.id) || [];
                const isPulsed =
                  Boolean(pulsedOpId) &&
                  (replaceOp?.op_id === pulsedOpId ||
                    insertOps.some((op) => op.op_id === pulsedOpId) ||
                    commentOps.some((op) => op.op_id === pulsedOpId));

                const diffSegments = replaceOp
                  ? replaceOp.diff_segments?.length
                    ? replaceOp.diff_segments
                    : computeInlineDiffSegments(replaceOp.original_text ?? value, replaceOp.new_text ?? '')
                  : null;
                const replaceNumMeta = numericBadgeMeta(replaceOp?.numeric_check);

                return (
                  <div
                    key={item.id}
                    className={[
                      'rwb-reader-block',
                      isSelected ? 'is-selected' : '',
                      edit ? 'is-dirty' : '',
                      replaceOp ? 'is-has-tc' : '',
                      isPulsed ? 'is-tc-pulse' : '',
                    ]
                      .filter(Boolean)
                      .join(' ')}
                    data-reader-para-id={item.id}
                    data-reader-para-index={paraIndex}
                    data-tc-op-id={replaceOp?.op_id || undefined}
                  >
                    <div
                      className="rwb-re-prose-view rwb-reader-para"
                      onClick={() => office.setActive(item.id)}
                      onDoubleClick={() => {
                        if (!frozen && !replaceOp) {
                          office.setActive(item.id);
                          setEditingId(item.id);
                        }
                      }}
                    >
                      {isEditing ? (
                        <textarea
                          className="rwb-reader-inline-edit"
                          autoFocus
                          rows={Math.min(14, Math.max(2, Math.ceil(value.length / 42) + 1))}
                          value={value}
                          aria-label={item.label}
                          onChange={(e) => office.patchChange(item.id, e.target.value)}
                          onBlur={() => setEditingId(null)}
                          onKeyDown={(e) => {
                            if (e.key === 'Escape') setEditingId(null);
                          }}
                        />
                      ) : diffSegments ? (
                        <p className={proseTierClass(item, value)} data-inline-track-change="">
                          {diffSegments.map((seg, idx) =>
                            seg.op === 'del' ? (
                              <del key={idx} className="rwb-tc-del">
                                {seg.text}
                              </del>
                            ) : seg.op === 'ins' ? (
                              <ins key={idx} className="rwb-tc-ins">
                                {seg.text}
                              </ins>
                            ) : (
                              <span key={idx}>{seg.text}</span>
                            ),
                          )}
                        </p>
                      ) : /^\{\{[^}]+\}\}$/.test(value.trim()) ? (
                        <div className="rwb-reader-ph-card" data-reader-placeholder-card="">
                          <div className="rwb-reader-ph-card-main">
                            <span className="rwb-reader-ph-name">
                              {value.trim().slice(2, -2).trim()}
                            </span>
                            <span className="rwb-reader-ph-state">待撰写</span>
                          </div>
                          {!locked && (
                            <div className="rwb-reader-ph-card-actions">
                              {onAskFinGPT && (
                                <button
                                  type="button"
                                  className="rwb-reader-ph-action is-primary"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    onAskFinGPT({
                                      objectId: item.id,
                                      label: value.trim(),
                                      prompt: `/rerun 请结合最新底稿撰写 ${value.trim()}：`,
                                    });
                                  }}
                                >
                                  AI 填稿
                                </button>
                              )}
                              {onOpenSlotRuleByObject && (
                                <button
                                  type="button"
                                  className="rwb-reader-ph-action"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    onOpenSlotRuleByObject(item.id);
                                  }}
                                >
                                  规则
                                </button>
                              )}
                            </div>
                          )}
                        </div>
                      ) : (
                        <p className={proseTierClass(item, value)}>
                          {formatDisplayProse(value)}
                        </p>
                      )}

                      {isSelected && !locked && edit?.value && edit.value.trim() !== item.value.trim() && (
                        <div className="rwb-reader-rule-hint">
                          <Button
                            size="sm"
                            variant="ghost"
                            pending={office.proposingRule}
                            onClick={(e) => {
                              e.stopPropagation();
                              void office.promoteRule(item);
                            }}
                          >
                            沉淀本次修改为长期规则
                          </Button>
                        </div>
                      )}
                    </div>

                    {/* Inline Track Change Action Pill */}
                    {replaceOp && (
                      <div className="rwb-tc-action-pill" data-tc-action-bar={replaceOp.op_id}>
                        <span className="rwb-tc-pill-meta">
                          <span>AI 修订</span>
                          {replaceNumMeta && (
                            <span className={`rwb-tc-num-status is-${replaceNumMeta.tone}`}>
                              · {replaceNumMeta.label}
                            </span>
                          )}
                          {replaceOp.reason && (
                            <span className="rwb-tc-reason rwb-ellipsis" data-tooltip={replaceOp.reason}>
                              · {replaceOp.reason}
                            </span>
                          )}
                        </span>
                        <div className="rwb-tc-pill-btns">
                          <button
                            type="button"
                            className="rwb-tc-btn is-accept"
                            disabled={locked || applyingOpId === replaceOp.op_id}
                            data-tc-accept-op={replaceOp.op_id}
                            onClick={(e) => {
                              e.stopPropagation();
                              onAcceptOp(replaceOp);
                            }}
                          >
                            ✓ 接受
                          </button>
                          <button
                            type="button"
                            className="rwb-tc-btn is-reject"
                            disabled={applyingOpId === replaceOp.op_id}
                            data-tc-reject-op={replaceOp.op_id}
                            onClick={(e) => {
                              e.stopPropagation();
                              onRejectOp(replaceOp.op_id);
                            }}
                          >
                            ✕ 拒绝
                          </button>
                        </div>
                      </div>
                    )}

                    {/* Inline Inserted Paragraphs */}
                    {insertOps.map((insOp) => {
                      const insMeta = numericBadgeMeta(insOp.numeric_check);
                      return (
                        <div
                          key={insOp.op_id}
                          className={`rwb-reader-inserted-block${pulsedOpId === insOp.op_id ? ' is-tc-pulse' : ''}`}
                          data-tc-op-id={insOp.op_id}
                        >
                          <p className="rwb-reader-prose is-body">
                            <ins className="rwb-tc-ins">{insOp.new_text}</ins>
                          </p>
                          <div className="rwb-tc-action-pill" data-tc-action-bar={insOp.op_id}>
                            <span className="rwb-tc-pill-meta">
                              <span>AI 新增段落</span>
                              {insMeta && (
                                <span className={`rwb-tc-num-status is-${insMeta.tone}`}>
                                  · {insMeta.label}
                                </span>
                              )}
                            </span>
                            <div className="rwb-tc-pill-btns">
                              <button
                                type="button"
                                className="rwb-tc-btn is-accept"
                                disabled={locked || applyingOpId === insOp.op_id}
                                data-tc-accept-op={insOp.op_id}
                                onClick={() => onAcceptOp(insOp)}
                              >
                                ✓ 接受
                              </button>
                              <button
                                type="button"
                                className="rwb-tc-btn is-reject"
                                disabled={applyingOpId === insOp.op_id}
                                data-tc-reject-op={insOp.op_id}
                                onClick={() => onRejectOp(insOp.op_id)}
                              >
                                ✕ 拒绝
                              </button>
                            </div>
                          </div>
                        </div>
                      );
                    })}

                    {/* Sleek Margin Comments */}
                    {commentOps.map((cmtOp) => (
                      <aside
                        key={cmtOp.op_id}
                        className={`rwb-margin-comment${pulsedOpId === cmtOp.op_id ? ' is-tc-pulse' : ''}`}
                        data-tc-op-id={cmtOp.op_id}
                        data-margin-comment=""
                      >
                        <div className="rwb-margin-comment-head">
                          <strong>AI 审阅批注</strong>
                          <button
                            type="button"
                            className="rwb-tc-btn"
                            onClick={() => onDismissComment(cmtOp.op_id)}
                          >
                            已解决
                          </button>
                        </div>
                        <p>{cmtOp.comment_text || cmtOp.reason}</p>
                      </aside>
                    ))}
                  </div>
                );
              })}

              {series.length > 1 && <SeriesPreview data={series} />}
            </div>
          )}

          {officeUrl && (
            <footer className="rwb-reader-word-footer" data-word-running-footer="">
              <div className="rwb-reader-word-footer-lines">
                {wordFooters.length > 0 ? (
                  wordFooters.map((line, idx) => (
                    <span key={`ftr-${idx}`} className="rwb-reader-word-hf-line">
                      {line}
                    </span>
                  ))
                ) : (
                  <span className="rwb-reader-word-hf-line">
                    {filename} · 双击段落轻编辑，右侧 FinGPT 将以修订模式标出改动
                  </span>
                )}
              </div>
              <span className="rwb-reader-word-page-num rwb-mono-num">
                第 {page + 1} / {Math.max(1, pageCount)} 页
              </span>
            </footer>
          )}
          </article>
        </div>
      )}
    </div>
  );
}

export interface ReaderSeriesHeader {
  workflowName: string;
  runs: Period[];
  activeRunId: string;
  onSelectRun: (runId: string) => void;
  onOpenGovernance: () => void;
  onTriggerPeriod?: () => void;
}

function formatIsoDate(sec: number): string {
  const d = new Date(sec * 1000);
  if (Number.isNaN(d.getTime())) return '';
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function formatHm(sec: number): string {
  const d = new Date(sec * 1000);
  if (Number.isNaN(d.getTime())) return '';
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

function normalizePeriodLabel(rawPeriod: string | undefined, updatedSec: number): string {
  const trimmed = (rawPeriod || '').trim();
  if (!trimmed) return formatIsoDate(updatedSec) || '未命名期次';
  const m = trimmed.match(/^(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})$/);
  if (m) {
    return `${m[1]}-${m[2].padStart(2, '0')}-${m[3].padStart(2, '0')}`;
  }
  return trimmed;
}

function buildPeriodSelectOptions(runs: Period[]): Array<[string, string]> {
  const baseLabels = runs.map((item) => normalizePeriodLabel(item.period, item.updated));
  const counts = new Map<string, number>();
  for (const lbl of baseLabels) {
    counts.set(lbl, (counts.get(lbl) || 0) + 1);
  }
  const used = new Map<string, number>();
  return runs.map((item, idx): [string, string] => {
    const base = baseLabels[idx];
    if ((counts.get(base) || 0) <= 1) return [item.id, base];
    const hm = formatHm(item.updated);
    let candidate = hm ? `${base} · ${hm}` : base;
    const seen = (used.get(candidate) || 0) + 1;
    used.set(candidate, seen);
    if (seen > 1) candidate = `${candidate} #${seen}`;
    return [item.id, candidate];
  });
}

function pdfEngineLabel(caps: ModernExportCapabilities | null): string {
  if (!caps) return '探测可用排版引擎…';
  const engine = caps.pdf.primary_engine;
  if (engine === 'typst') return 'Typst 出版级引擎';
  if (engine === 'weasyprint') return 'WeasyPrint HTML-Paged';
  if (engine === 'html_paged_soffice') return 'LibreOffice HTML-Paged（降级）';
  if (engine === 'reportlab') return '内置 ReportLab（降级）';
  return '当前宿主暂无可用 PDF 引擎';
}

function docxEngineLabel(caps: ModernExportCapabilities | null): string {
  if (!caps) return '探测可用 Word 引擎…';
  const engine = caps.docx.primary_engine;
  if (engine === 'pandoc_reference_doc') return 'Pandoc · 机构样式基准';
  return 'python-docx 机构样式（降级）';
}

export function ReaderStudioTopBar({
  displayTitle,
  run,
  filename,
  seriesHeader,
  canvasMode,
  onCanvasModeChange,
  pendingEditCount,
  applyingOps,
  onAcceptAllOps,
  onRejectAllOps,
  openingOffice,
  onOpenInOffice,
  exportCapabilities,
  exportingFormat,
  onOpenExportMenu,
  onModernExport,
  locked,
  dirtyCount,
  saving,
  onSave,
  onOpenDelivery,
  showOutlinePane,
  onToggleOutline,
  showAssistantPane,
  onToggleAssistant,
}: {
  displayTitle: string;
  run: Period;
  filename: string;
  seriesHeader?: ReaderSeriesHeader;
  canvasMode: 'edit' | 'pdf' | 'split';
  onCanvasModeChange: (mode: 'edit' | 'pdf' | 'split') => void;
  pendingEditCount: number;
  applyingOps: boolean;
  onAcceptAllOps: () => void;
  onRejectAllOps: () => void;
  openingOffice: boolean;
  onOpenInOffice: () => void;
  exportCapabilities: ModernExportCapabilities | null;
  exportingFormat: 'pdf' | 'docx' | null;
  onOpenExportMenu: () => void;
  onModernExport: (format: 'pdf' | 'docx', saveAsArtifact: boolean) => void;
  locked: boolean;
  dirtyCount: number;
  saving: boolean;
  onSave: () => void;
  onOpenDelivery: () => void;
  showOutlinePane?: boolean;
  onToggleOutline?: () => void;
  showAssistantPane: boolean;
  onToggleAssistant: () => void;
}) {
  const cancelled = run.status === 'cancelled';
  const isSpreadsheet = isSpreadsheetFilename(filename);
  const [periodMenuOpen, setPeriodMenuOpen] = useState(false);
  const [periodQuery, setPeriodQuery] = useState('');
  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const [moreMenuOpen, setMoreMenuOpen] = useState(false);
  const [saveAsArtifact, setSaveAsArtifact] = useState(false);
  const periodMenuRef = useRef<HTMLDivElement>(null);
  const exportMenuRef = useRef<HTMLDivElement>(null);
  const moreMenuRef = useRef<HTMLDivElement>(null);

  const periodOptions = useMemo(
    () =>
      seriesHeader?.runs?.length
        ? buildPeriodSelectOptions(seriesHeader.runs).map(([value, label]) => ({ value, label }))
        : [],
    [seriesHeader?.runs],
  );
  const filteredPeriodOptions = useMemo(() => {
    const q = periodQuery.trim().toLowerCase();
    return q ? periodOptions.filter((opt) => opt.label.toLowerCase().includes(q)) : periodOptions;
  }, [periodOptions, periodQuery]);
  const activePeriodLabel = useMemo(() => {
    const matched = periodOptions.find((opt) => opt.value === seriesHeader?.activeRunId);
    return matched?.label || normalizePeriodLabel(run.period, run.updated);
  }, [periodOptions, seriesHeader?.activeRunId, run.period, run.updated]);

  useEffect(() => {
    if (!periodMenuOpen && !exportMenuOpen && !moreMenuOpen) return;
    const onPointerDown = (ev: MouseEvent) => {
      if (periodMenuOpen && periodMenuRef.current && !periodMenuRef.current.contains(ev.target as Node)) {
        setPeriodMenuOpen(false);
      }
      if (exportMenuOpen && exportMenuRef.current && !exportMenuRef.current.contains(ev.target as Node)) {
        setExportMenuOpen(false);
      }
      if (moreMenuOpen && moreMenuRef.current && !moreMenuRef.current.contains(ev.target as Node)) {
        setMoreMenuOpen(false);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        setPeriodMenuOpen(false);
        setExportMenuOpen(false);
        setMoreMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [periodMenuOpen, exportMenuOpen, moreMenuOpen]);

  const showStatusBadge = cancelled || locked || run.status === 'awaiting_review';

  return (
    <header className="rwb-report-toolbar rwb-re-studio-bar rwb-re-topbar-44">
      <div className="rwb-action-row rwb-re-title-group">
        {onToggleOutline && (
          <Button
            size="sm"
            variant="ghost"
            data-toggle-outline=""
            aria-label={showOutlinePane ? '收起目录栏' : '展开目录栏'}
            aria-pressed={Boolean(showOutlinePane)}
            data-tooltip={showOutlinePane ? '收起目录栏' : '展开目录栏'}
            onClick={onToggleOutline}
          >
            <ShellIcon name="sidebar" />
          </Button>
        )}
        <a
          className="rwb-re-back-link"
          href="#/reports"
          aria-label="返回报告列表"
          data-tooltip="返回报告列表"
        >
          <ShellIcon name="arrowLeft" />
        </a>
        <h1 className="rwb-re-doc-title">
          {displayTitle}
        </h1>
        <span className="rwb-re-crumb-sep" aria-hidden="true">/</span>
        {seriesHeader && periodOptions.length > 0 ? (
          <div className="rwb-re-period-wrap" ref={periodMenuRef} data-editor-period-select="">
            <button
              type="button"
              className="rwb-re-period-trigger rwb-mono-num"
              aria-expanded={periodMenuOpen}
              aria-haspopup="listbox"
              data-period-crumb-trigger=""
              onClick={() => {
                const next = !periodMenuOpen;
                setPeriodMenuOpen(next);
                if (next) {
                  setPeriodQuery('');
                  setExportMenuOpen(false);
                  setMoreMenuOpen(false);
                }
              }}
            >
              <span>{activePeriodLabel}</span>
              <ShellIcon name="chevronDown" />
            </button>
            {periodMenuOpen && (
              <div className="rwb-re-popover rwb-re-period-popover" role="listbox" data-period-popover="">
                {periodOptions.length > 1 && (
                  <div className="rwb-re-popover-search">
                    <ShellIcon name="search" />
                    <input
                      type="search"
                      autoFocus
                      placeholder="搜索期次或日期…"
                      value={periodQuery}
                      onChange={(e) => setPeriodQuery(e.target.value)}
                    />
                  </div>
                )}
                <div className="rwb-re-popover-list">
                  {filteredPeriodOptions.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      role="option"
                      aria-selected={opt.value === seriesHeader.activeRunId}
                      className={`rwb-re-popover-item${opt.value === seriesHeader.activeRunId ? ' is-active' : ''}`}
                      onClick={() => {
                        setPeriodMenuOpen(false);
                        if (opt.value !== seriesHeader.activeRunId) {
                          seriesHeader.onSelectRun(opt.value);
                        }
                      }}
                    >
                      <span className="rwb-mono-num rwb-ellipsis">{opt.label}</span>
                      {opt.value === seriesHeader.activeRunId && <ShellIcon name="check" />}
                    </button>
                  ))}
                  {filteredPeriodOptions.length === 0 && (
                    <div className="rwb-re-popover-empty">无匹配期次</div>
                  )}
                </div>
              </div>
            )}
          </div>
        ) : (
          <span className="rwb-re-period-chip rwb-mono-num">
            {normalizePeriodLabel(run.period, run.updated)}
          </span>
        )}
        {showStatusBadge && (
          <Badge
            size="sm"
            tone={run.final === 'finalized' ? 'success' : run.status === 'awaiting_review' ? 'info' : 'neutral'}
          >
            {cancelled ? '已取消' : locked ? '已定稿' : '待审阅'}
          </Badge>
        )}
      </div>

      <div className="rwb-re-bar-center">
        {!isSpreadsheet && (
          <>
            <SegmentedControl
              label="视图模式"
              hideLegend
              size="sm"
              value={canvasMode === 'edit' ? 'edit' : 'pdf'}
              options={[
                { value: 'pdf', label: '预览' },
                { value: 'edit', label: '修订' },
              ]}
              onChange={(val) => onCanvasModeChange(val as 'edit' | 'pdf')}
            />
            <button
              type="button"
              className={`rwb-re-split-toggle${canvasMode === 'split' ? ' is-active' : ''}`}
              aria-label="双栏对照"
              aria-pressed={canvasMode === 'split'}
              data-canvas-split-toggle=""
              data-tooltip={canvasMode === 'split' ? '退出双栏对照' : '双栏对照（左预览 · 右修订）'}
              onClick={() => onCanvasModeChange(canvasMode === 'split' ? 'pdf' : 'split')}
            >
              <ShellIcon name="splitColumns" />
            </button>
          </>
        )}
      </div>

      <div className="rwb-action-row rwb-re-bar-controls">
        {pendingEditCount > 0 && !locked && (
          <div className="rwb-tc-bulk-pill" data-tc-bulk-bar="">
            <span className="rwb-tc-bulk-count">{pendingEditCount} 处修订</span>
            <button
              type="button"
              className="rwb-tc-btn is-accept"
              disabled={applyingOps}
              data-tc-accept-all=""
              onClick={onAcceptAllOps}
            >
              全部接受
            </button>
            <button
              type="button"
              className="rwb-tc-btn is-reject"
              disabled={applyingOps}
              data-tc-reject-all=""
              onClick={onRejectAllOps}
            >
              全部拒绝
            </button>
          </div>
        )}

        {!locked && dirtyCount > 0 && (
          <Button size="sm" variant="primary" pending={saving} data-studio-save="" onClick={onSave}>
            <ShellIcon name="save" />
            <span>保存 ({dirtyCount})</span>
          </Button>
        )}

        <div className="rwb-modern-export-wrap" ref={exportMenuRef}>
          <Button
            size="sm"
            variant="ghost"
            className="rwb-re-export-btn"
            pending={Boolean(exportingFormat)}
            aria-expanded={exportMenuOpen}
            data-modern-export-trigger=""
            data-tooltip="导出 PDF 或 Word"
            onClick={() => {
              const next = !exportMenuOpen;
              setExportMenuOpen(next);
              if (next) {
                setPeriodMenuOpen(false);
                setMoreMenuOpen(false);
                onOpenExportMenu();
              }
            }}
          >
            <ShellIcon name="download" />
            <span>导出</span>
            <ShellIcon name="chevronDown" />
          </Button>
          {exportMenuOpen && (
            <div className="rwb-modern-export-menu" role="menu" data-modern-export-menu="">
              <button
                type="button"
                role="menuitem"
                className="rwb-modern-export-item"
                disabled={Boolean(exportingFormat)}
                data-export-modern-pdf=""
                onClick={() => {
                  setExportMenuOpen(false);
                  onModernExport('pdf', saveAsArtifact);
                }}
              >
                <span className="rwb-modern-export-title">导出出版级 PDF</span>
                <small className="rwb-modern-export-sub">{pdfEngineLabel(exportCapabilities)}</small>
              </button>
              <button
                type="button"
                role="menuitem"
                className="rwb-modern-export-item"
                disabled={Boolean(exportingFormat)}
                data-export-modern-docx=""
                onClick={() => {
                  setExportMenuOpen(false);
                  onModernExport('docx', saveAsArtifact);
                }}
              >
                <span className="rwb-modern-export-title">导出机构样式 Word</span>
                <small className="rwb-modern-export-sub">{docxEngineLabel(exportCapabilities)}</small>
              </button>
              {!locked && (
                <label className="rwb-modern-export-opt">
                  <input
                    type="checkbox"
                    checked={saveAsArtifact}
                    onChange={(e) => setSaveAsArtifact(e.target.checked)}
                  />
                  <span>同时保存为本期产物</span>
                </label>
              )}
              <button
                type="button"
                role="menuitem"
                className="rwb-modern-export-item is-secondary"
                onClick={() => {
                  setExportMenuOpen(false);
                  onOpenDelivery();
                }}
              >
                <span className="rwb-modern-export-title">打开交付与外发抽屉</span>
                <small className="rwb-modern-export-sub">下载全部产物或配置渠道推送</small>
              </button>
            </div>
          )}
        </div>

        <div className="rwb-modern-export-wrap" ref={moreMenuRef}>
          <Button
            size="sm"
            variant="ghost"
            aria-label="更多操作"
            aria-expanded={moreMenuOpen}
            data-studio-more-trigger=""
            data-tooltip="更多操作"
            onClick={() => {
              const next = !moreMenuOpen;
              setMoreMenuOpen(next);
              if (next) setExportMenuOpen(false);
            }}
          >
            <ShellIcon name="more" />
          </Button>
          {moreMenuOpen && (
            <div className="rwb-modern-export-menu" role="menu" data-studio-more-menu="">
              <button
                type="button"
                role="menuitem"
                className="rwb-modern-export-item"
                disabled={openingOffice}
                data-open-in-office=""
                onClick={() => {
                  setMoreMenuOpen(false);
                  onOpenInOffice();
                }}
              >
                <span className="rwb-modern-export-title">在 Office 中打开 ↗</span>
                <small className="rwb-modern-export-sub">
                  使用本机 Office 打开 {filename || '原文件'}，本地保存后自动检测并同步回写网页端
                </small>
              </button>
              {seriesHeader?.onOpenGovernance && (
                <button
                  type="button"
                  role="menuitem"
                  className="rwb-modern-export-item"
                  data-studio-open-governance=""
                  onClick={() => {
                    setMoreMenuOpen(false);
                    seriesHeader.onOpenGovernance?.();
                  }}
                >
                  <span className="rwb-modern-export-title">流程与治理</span>
                  <small className="rwb-modern-export-sub">管理模板系列、定时草稿与审批配置</small>
                </button>
              )}
            </div>
          )}
        </div>

        <Button
          size="sm"
          variant="ghost"
          aria-label={showAssistantPane ? '收起 FinGPT 侧栏' : '展开 FinGPT 侧栏'}
          aria-pressed={showAssistantPane}
          data-tooltip={showAssistantPane ? '收起 FinGPT 侧栏' : '展开 FinGPT 侧栏'}
          onClick={onToggleAssistant}
        >
          <ShellIcon name="panel" />
        </Button>
      </div>
    </header>
  );
}

export function ReaderOutlineRail({
  showOutlinePane,
  locked,
  disabled,
  office,
  filenames = [],
  placeholders = [],
  placeholdersLoading = false,
  onSelectGroup,
  onUploadWorkbook,
  onOpenPlaceholderRule,
  onRefreshPlaceholders,
  batchFill,
  onBatchFill,
  onRetryFailedBatchFill,
  onStopBatchFill,
  onImportPlaceholderJson,
  onExportPlaceholderJson,
  onToggleCollapse,
}: {
  showOutlinePane: boolean;
  locked: boolean;
  disabled: boolean;
  office: ReaderOfficeController;
  filenames?: string[];
  placeholders?: PlaceholderSlotRule[];
  placeholdersLoading?: boolean;
  onSelectGroup: (group: string) => void;
  onUploadWorkbook: (file: File) => void;
  onOpenPlaceholderRule?: (slot: PlaceholderSlotRule) => void;
  onAskFinGPT?: (target: { objectId?: string; label: string; isPlaceholder?: boolean }) => void;
  onRefreshPlaceholders?: () => void;
  batchFill?: {
    running: boolean;
    total: number;
    completed: number;
    currentLabel: string;
    failed: Array<{ slotId: string; label: string; error: string }>;
  } | null;
  onBatchFill?: () => void;
  onRetryFailedBatchFill?: () => void;
  onStopBatchFill?: () => void;
  onImportPlaceholderJson?: (file: File) => void;
  onExportPlaceholderJson?: () => void;
  onToggleCollapse: () => void;
}) {
  const uploadRef = useRef<HTMLInputElement>(null);
  const [railTab, setRailTab] = useState<'outline' | 'files'>('outline');
  const [fileQuery, setFileQuery] = useState('');
  const supportsPlaceholders = /\.(docx|pptx|md|markdown)$/i.test(office.filename || '');
  const allFiles = useMemo(
    () => (filenames.length ? filenames : [office.filename].filter(Boolean)),
    [filenames, office.filename],
  );
  const filteredRailFiles = useMemo(() => {
    const q = fileQuery.trim().toLowerCase();
    return q ? allFiles.filter((n) => n.toLowerCase().includes(q)) : allFiles;
  }, [allFiles, fileQuery]);
  const primaryRailFiles = useMemo(
    () => filteredRailFiles.filter((n) => !isSpreadsheetFilename(n)),
    [filteredRailFiles],
  );
  const supportingRailFiles = useMemo(
    () => filteredRailFiles.filter((n) => isSpreadsheetFilename(n)),
    [filteredRailFiles],
  );

  const explicitSlots = useMemo(
    () => placeholders.filter((s) => Boolean(s.placeholder_key)),
    [placeholders],
  );
  const explicitPlaceholderCount = explicitSlots.length;
  const customRuleCount = useMemo(
    () => placeholders.filter((s) => Boolean(s.has_custom_rule)).length,
    [placeholders],
  );
  const firstRuleSlot = explicitSlots[0] || placeholders[0] || null;

  const { nodes: outlineHeadings, anchoredChartGroups } = useMemo(
    () =>
      office.isSpreadsheet
        ? { nodes: [] as OutlineHeadingNode[], anchoredChartGroups: new Set<string>() }
        : extractOutlineNodes(office.file?.items || []),
    [office.isSpreadsheet, office.file?.items],
  );
  const chartGroups = useMemo(
    () => office.groups.filter((g) => g.startsWith('图表') && !anchoredChartGroups.has(g)),
    [office.groups, anchoredChartGroups],
  );
  const nonChartGroups = useMemo(
    () => office.groups.filter((g) => !g.startsWith('图表')),
    [office.groups],
  );

  function jumpToHeading(node: OutlineHeadingNode) {
    onSelectGroup(node.group || ALL_OFFICE_SECTIONS);
    office.setActive(node.id);
    if (typeof window !== 'undefined') {
      const scrollTarget = () => {
        const selector =
          node.kind === 'chart' && node.chartPart
            ? `[data-chart-anchor="${CSS.escape(node.chartPart)}"]`
            : `[data-reader-para-id="${CSS.escape(node.id)}"]`;
        const el = document.querySelector(selector);
        if (el && typeof el.scrollIntoView === 'function') {
          el.scrollIntoView({ behavior: 'auto', block: 'start' });
          return true;
        }
        return false;
      };
      window.setTimeout(() => {
        if (!scrollTarget()) window.setTimeout(scrollTarget, 120);
      }, 60);
    }
  }

  if (!showOutlinePane) {
    return null;
  }

  return (
    <div className="rwb-re-left-wrap">
      <aside className="rwb-report-outline-pane" aria-label="文档导航">
        <div className="rwb-re-rail-head rwb-rail-head-tabs">
          <div className="rwb-rail-tabs" role="tablist" aria-label="左侧导航视图">
            <button
              type="button"
              role="tab"
              aria-selected={railTab === 'outline'}
              className={`rwb-rail-tab${railTab === 'outline' ? ' is-active' : ''}`}
              onClick={() => setRailTab('outline')}
            >
              目录
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={railTab === 'files'}
              className={`rwb-rail-tab${railTab === 'files' ? ' is-active' : ''}`}
              data-rail-files-tab=""
              onClick={() => setRailTab('files')}
            >
              <span>文件</span>
              <span className="rwb-rail-tab-count rwb-mono-num">{allFiles.length}</span>
            </button>
          </div>
          {!locked && (
            <>
              <input
                type="file"
                hidden
                accept=".xlsx"
                ref={uploadRef}
                onChange={(e) => {
                  const input = e.target.files?.[0];
                  e.target.value = '';
                  if (input) onUploadWorkbook(input);
                }}
              />
              <Button
                size="sm"
                variant="ghost"
                aria-label="上传底稿"
                data-tooltip="上传 Excel 底稿"
                disabled={disabled}
                onClick={() => uploadRef.current?.click()}
              >
                <ShellIcon name="plus" />
              </Button>
            </>
          )}
        </div>

        {railTab === 'files' ? (
          <section className="rwb-stack-xs rwb-re-rail-list" data-rail-files-list="">
            {allFiles.length > 6 && (
              <div className="rwb-re-popover-search rwb-rail-file-search">
                <ShellIcon name="search" />
                <input
                  type="search"
                  placeholder="筛选文件…"
                  value={fileQuery}
                  onChange={(e) => setFileQuery(e.target.value)}
                />
              </div>
            )}
            {primaryRailFiles.length > 0 && (
              <>
                <div className="rwb-outline-section-kicker">主成稿</div>
                {primaryRailFiles.map((name) => {
                  const fmt = fileFormatMeta(name);
                  return (
                    <button
                      key={name}
                      type="button"
                      className={`rwb-rail-file-row${name === office.filename ? ' is-active' : ''}`}
                      onClick={() => office.setFilename(name)}
                    >
                      <span className={`rwb-rd-fmt-icon is-${fmt.tone}`} aria-hidden="true">
                        <ShellIcon name={fmt.icon} />
                      </span>
                      <span className="rwb-ellipsis" title={name.length > 16 ? name : undefined}>
                        {name}
                      </span>
                    </button>
                  );
                })}
              </>
            )}
            {supportingRailFiles.length > 0 && (
              <>
                <div className="rwb-outline-section-kicker is-divided">
                  配套底稿（{supportingRailFiles.length}）
                </div>
                {supportingRailFiles.map((name) => {
                  const fmt = fileFormatMeta(name);
                  return (
                    <button
                      key={name}
                      type="button"
                      className={`rwb-rail-file-row${name === office.filename ? ' is-active' : ''}`}
                      onClick={() => office.setFilename(name)}
                    >
                      <span className={`rwb-rd-fmt-icon is-${fmt.tone}`} aria-hidden="true">
                        <ShellIcon name={fmt.icon} />
                      </span>
                      <span className="rwb-ellipsis" title={name.length > 16 ? name : undefined}>
                        {name}
                      </span>
                    </button>
                  );
                })}
              </>
            )}
            {filteredRailFiles.length === 0 && (
              <div className="rwb-outline-section-kicker">无匹配文件</div>
            )}
          </section>
        ) : (
        <section className="rwb-stack-xs rwb-re-rail-list" data-outline-tree="">
              {office.fileLoading && !office.file ? (
                <div className="rwb-outline-section-kicker">正在读取目录…</div>
              ) : office.isSpreadsheet ? (
                <>
                  {nonChartGroups.length > 0 && (
                    <>
                      <div className="rwb-outline-section-kicker">工作表</div>
                      {nonChartGroups.map((g) => (
                        <div key={g} className="rwb-outline-group-row">
                          <Button
                            size="sm"
                            variant="ghost"
                            aria-pressed={office.group === g}
                            onClick={() => onSelectGroup(g)}
                          >
                            <span className="rwb-ellipsis" title={g.length > 12 ? g : undefined}>
                              {g}
                            </span>
                          </Button>
                        </div>
                      ))}
                    </>
                  )}
                  {chartGroups.length > 0 && (
                    <>
                      <div className="rwb-outline-section-kicker is-divided">图表</div>
                      {chartGroups.map((g) => (
                        <div key={g} className="rwb-outline-group-row">
                          <Button
                            size="sm"
                            variant="ghost"
                            aria-pressed={office.group === g}
                            onClick={() => onSelectGroup(g)}
                          >
                            <span className="rwb-ellipsis" title={g.length > 12 ? g : undefined}>
                              {g}
                            </span>
                          </Button>
                        </div>
                      ))}
                    </>
                  )}
                </>
              ) : (
                <>
                  {outlineHeadings.length > 0 ? (
                    <>
                      <div className="rwb-outline-section-kicker">章节与图表</div>
                      {outlineHeadings.map((h) => {
                        const isActiveHeading =
                          office.active === h.id &&
                          (office.group === h.group || office.group === ALL_OFFICE_SECTIONS);
                        return (
                          <div
                            key={h.id}
                            className={[
                              'rwb-outline-group-row',
                              h.level === 2 ? 'is-sub-heading' : '',
                              h.kind === 'chart' ? 'is-chart-node' : '',
                            ]
                              .filter(Boolean)
                              .join(' ')}
                          >
                            <Button
                              size="sm"
                              variant="ghost"
                              aria-pressed={isActiveHeading}
                              data-outline-heading-id={h.id}
                              data-outline-chart-group={h.chartGroup || undefined}
                              onClick={() => jumpToHeading(h)}
                            >
                              {h.kind === 'chart' && (
                                <span className="rwb-outline-chart-ic" aria-hidden="true">
                                  <ShellIcon name="chart" />
                                </span>
                              )}
                              <span
                                className="rwb-ellipsis"
                                title={h.title.length > 12 ? h.title : undefined}
                              >
                                {h.title}
                              </span>
                            </Button>
                          </div>
                        );
                      })}
                    </>
                  ) : (
                    nonChartGroups.map((g) => (
                      <div key={g} className="rwb-outline-group-row">
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-pressed={office.group === g || (nonChartGroups.length === 1 && office.group === ALL_OFFICE_SECTIONS)}
                          onClick={() => onSelectGroup(g)}
                        >
                          <span className="rwb-ellipsis" title={g.length > 12 ? g : undefined}>
                            {g}
                          </span>
                        </Button>
                      </div>
                    ))
                  )}

                  {chartGroups.length > 0 && (
                    <>
                      <div className="rwb-outline-section-kicker is-divided">图表</div>
                      {chartGroups.map((g) => (
                        <div key={g} className="rwb-outline-group-row">
                          <Button
                            size="sm"
                            variant="ghost"
                            aria-pressed={office.group === g}
                            onClick={() => onSelectGroup(g)}
                          >
                            <span className="rwb-ellipsis" title={g.length > 12 ? g : undefined}>
                              {g}
                            </span>
                          </Button>
                        </div>
                      ))}
                    </>
                  )}
                </>
              )}
            </section>
        )}

        {supportsPlaceholders && !locked && (explicitPlaceholderCount > 0 || placeholders.length > 0) && (
          <footer className="rwb-outline-ph-dock" data-outline-placeholder-list="">
            <div className="rwb-outline-ph-meta">
              <span className="rwb-muted-sm rwb-mono-num">
                {office.unfilled > 0
                  ? `待填 ${office.unfilled} 处`
                  : `已配规则 ${customRuleCount}/${explicitPlaceholderCount || placeholders.length}`}
              </span>
              {onOpenPlaceholderRule && firstRuleSlot && (
                <button
                  type="button"
                  className="rwb-outline-ph-rule-link rwb-mono-num"
                  data-outline-slot-id={firstRuleSlot.slot_id}
                  onClick={() => onOpenPlaceholderRule(firstRuleSlot)}
                >
                  <span>规则 ({explicitPlaceholderCount || placeholders.length})</span>
                  <span aria-hidden="true">›</span>
                </button>
              )}
            </div>

            {batchFill && !batchFill.running && batchFill.failed.length > 0 && (
              <div className="rwb-outline-ph-fail-bar" data-outline-batch-fail="">
                <span className="rwb-mono-num">{batchFill.failed.length} 项失败</span>
                {onRetryFailedBatchFill && (
                  <button
                    type="button"
                    className="rwb-outline-ph-toggle"
                    onClick={onRetryFailedBatchFill}
                  >
                    重试
                  </button>
                )}
              </div>
            )}

            <div className="rwb-outline-ph-dock-actions">
              {batchFill?.running ? (
                <button
                  type="button"
                  className="rwb-outline-ph-dock-cta is-running"
                  onClick={onStopBatchFill}
                >
                  <span className="rwb-mono-num">
                    填稿 {batchFill.completed}/{batchFill.total} · 停止
                  </span>
                </button>
              ) : (
                onBatchFill && (
                  <button
                    type="button"
                    className="rwb-outline-ph-dock-cta"
                    data-outline-batch-fill=""
                    disabled={disabled || placeholders.length === 0}
                    onClick={onBatchFill}
                  >
                    AI 一键填稿
                  </button>
                )
              )}
            </div>
          </footer>
        )}
      </aside>
      <div className="rwb-re-left-divider" aria-hidden="true" />
    </div>
  );
}
