import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  TightSelect,
  notifyToast,
} from '../../components';
import { ShellIcon } from '../../icons';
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
const PAGE_SIZE = 120;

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
  canvasMode: 'edit' | 'pdf';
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

  const officeUrl = filename ? `${base}/editor/${encodeURIComponent(filename)}` : '';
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
      onRunChange(latest.run);
      onError('');
      if (editedRevision && latest.revision !== editedRevision) {
        setCollision(latest);
        setResolutions({});
        return latest;
      }
      setFile(latest);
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
    [officeUrl, filename, onRunChange, onError],
  );

  useEffect(() => {
    if (!officeUrl) return;
    setFile(undefined);
    setSearch('');
    setPage(0);
    setActive('');
    setBook('');
    setPreviewInfo(null);
    let stopped = false;
    readOffice(true).catch((e) => {
      if (!stopped) onError((e as Error).message);
    });
    return () => {
      stopped = true;
      loadId.current++;
    };
  }, [readOffice, officeUrl]);

  const triggerPreviewRender = useCallback(
    async (force = false) => {
      if (!filename) return;
      setPreviewLoading(true);
      setPreviewError('');
      try {
        const status = await fetchPreviewStatus(api, run.id, filename);
        if (!status.available) {
          setPreviewInfo(status);
          return;
        }
        const rendered = await renderDocumentPreview(api, run.id, filename, force);
        setPreviewInfo(rendered);
        if (!rendered.pdf_ready) {
          setPreviewError(rendered.reason || '高保真排版生成未完成，已切换为可读结构化降级视图');
        }
        setPreviewNonce((n) => n + 1);
      } catch (err) {
        const msg = (err as Error).message || '';
        setPreviewError(
          /timeout|timed out|abort/i.test(msg)
            ? '高保真 PDF 预览渲染超时，已自动降级为结构化文本视图'
            : msg || '高保真 PDF 预览生成失败，已自动降级为结构化文本视图',
        );
      } finally {
        setPreviewLoading(false);
      }
    },
    [api, run.id, filename],
  );

  useEffect(() => {
    if (canvasMode === 'pdf' && filename) void triggerPreviewRender(false);
  }, [canvasMode, file?.revision, filename, triggerPreviewRender]);

  const groups = useMemo(() => [...new Set(file?.items.map((item) => item.group))], [file]);
  const visible = useMemo(
    () =>
      file?.items.filter((item) =>
        search
          ? [item.group, item.label, item.value, item.source]
              .join(' ')
              .toLowerCase()
              .includes(search.toLowerCase())
          : group === ALL_OFFICE_SECTIONS || item.group === group,
      ) || [],
    [file, group, search],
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
  if (size >= 18) classes.push('is-h1');
  else if (size >= 14) classes.push('is-h2');
  else if (item.bold && trimmed.length > 0 && trimmed.length <= 42) classes.push('is-h3');
  else classes.push('is-body');
  if (item.bold) classes.push('is-bold');
  if (item.align === 'center') classes.push('is-align-center');
  else if (item.align === 'right') classes.push('is-align-right');
  return classes.join(' ');
}

function numericBadgeMeta(check?: ReaderNumericCheck): { label: string; tone: 'success' | 'warning' | 'neutral' } | null {
  if (!check || !check.status) return null;
  if (check.status === 'consistent') return { label: '数值一致', tone: 'success' };
  if (check.status === 'warning') return { label: '核对数字', tone: 'warning' };
  if (check.status === 'changed') return { label: '数据已更新', tone: 'neutral' };
  return null;
}

type RenderBlock =
  | { kind: 'heading'; key: string; title: string }
  | { kind: 'prose'; item: ReportObject; paraIndex: number }
  | { kind: 'table'; key: string; rows: Array<{ rowLabel: string; items: ReportObject[] }> };

function buildReaderBlocks(
  visible: ReportObject[],
  proseIndexById: Map<string, number>,
  showGroupHeaders: boolean,
): RenderBlock[] {
  const blocks: RenderBlock[] = [];
  let lastGroup = '';
  let pendingCells: ReportObject[] = [];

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

  for (const item of visible) {
    if (showGroupHeaders && item.group && item.group !== lastGroup) {
      flushCells();
      blocks.push({ kind: 'heading', key: `grp-${item.group}`, title: item.group });
      lastGroup = item.group;
    }
    if (isProseObject(item)) {
      flushCells();
      blocks.push({
        kind: 'prose',
        item,
        paraIndex: proseIndexById.get(item.id) ?? -1,
      });
    } else {
      pendingCells.push(item);
    }
  }
  flushCells();
  return blocks;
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
}: {
  title: string;
  period: string;
  office: ReaderOfficeController;
  filenames: string[];
  canvasMode: 'edit' | 'pdf';
  locked: boolean;
  frozen: boolean;
  pendingOps: ReaderTrackChangeOp[];
  applyingOpId: string | null;
  pulsedOpId: string | null;
  onAcceptOp: (op: ReaderTrackChangeOp) => void;
  onRejectOp: (opId: string) => void;
  onDismissComment: (opId: string) => void;
  onOpenSlotRuleByObject?: (objectId: string) => void;
}) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const { file, filename, officeUrl, group, search, page, active, visible, proseItems, unfilled, series, changes } =
    office;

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
      ),
    [pageItems, proseIndexById, office.isSpreadsheet, group, search],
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
    if (canvasMode !== 'pdf') return '';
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
  }, [canvasMode, office.previewLoading, office.previewError, office.previewInfo]);

  if (!file) {
    return <StateView variant="loading" layout="detail" title="正在读取文档…" />;
  }

  const fileWithHF = file as DraftFile & { headers?: string[]; footers?: string[] };
  const wordHeaders = (fileWithHF.headers || []).map((s) => s.trim()).filter(Boolean);
  const wordFooters = (fileWithHF.footers || []).map((s) => s.trim()).filter(Boolean);

  const showFallbackStructuredView = Boolean(previewFallbackReason);

  return (
    <div className="rwb-re-paper-wrap rwb-reader-stage" data-report-reader-canvas="">
      {canvasMode === 'pdf' && !showFallbackStructuredView ? (
        <div className="rwb-re-pdf-stage rwb-stack-md" data-office-pdf-stage="">
          <div className="rwb-action-row rwb-re-canvas-subbar rwb-reader-orig-bar">
            <div className="rwb-reader-running-meta">
              <span className="rwb-muted-sm">
                原版排版（PDF 预览）· {filename}
                {office.previewInfo?.page_count ? ` · 共 ${office.previewInfo.page_count} 页` : ''}
              </span>
            </div>
            <div className="rwb-action-row">
              {filenames.length > 1 && (
                <div className="rwb-reader-file-pills" role="tablist" aria-label="文档文件">
                  {filenames.map((name) => (
                    <button
                      key={name}
                      type="button"
                      role="tab"
                      aria-selected={name === filename}
                      className={`rwb-reader-file-pill${name === filename ? ' is-active' : ''}`}
                      onClick={() => office.setFilename(name)}
                    >
                      {name}
                    </button>
                  ))}
                </div>
              )}
              <Button
                size="sm"
                variant="ghost"
                pending={office.previewLoading}
                onClick={() => void office.triggerPreviewRender(true)}
              >
                <ShellIcon name="refresh" />
                <span>刷新排版</span>
              </Button>
            </div>
          </div>
          {office.previewLoading && !office.previewInfo?.pdf_ready ? (
            <StateView
              variant="loading"
              layout="detail"
              title="正在渲染高保真原版排版…"
            />
          ) : office.previewInfo?.pdf_ready && office.previewInfo.page_count > 0 ? (
            <div className="rwb-re-pdf-pages">
              {Array.from({ length: office.previewInfo.page_count }, (_, idx) => idx + 1).map(
                (pageNum) => (
                  <figure key={pageNum} className="rwb-re-pdf-sheet rwb-reader-orig-sheet">
                    <img
                      src={`${officeUrl}/preview-pages/${pageNum}?v=${office.previewNonce}`}
                      alt={`第 ${pageNum} 页`}
                      loading="lazy"
                    />
                    <figcaption className="rwb-mono-num">
                      第 {pageNum} / {office.previewInfo?.page_count} 页
                    </figcaption>
                  </figure>
                ),
              )}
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
      ) : (
        <div className="rwb-stack-sm" data-preview-fallback-canvas={showFallbackStructuredView ? '' : undefined}>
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
          {/* Authentic Word Running Header */}
          <header className="rwb-reader-word-header" data-word-running-header="">
            <div className="rwb-reader-word-header-lines">
              {wordHeaders.length > 0 ? (
                wordHeaders.map((line, idx) => (
                  <span key={`hdr-${idx}`} className="rwb-reader-word-hf-line">
                    {line}
                  </span>
                ))
              ) : (
                <span className="rwb-reader-word-hf-line">
                  {title} · {period}
                </span>
              )}
            </div>
            <div className="rwb-reader-word-header-aside">
              {unfilled > 0 && (
                <Badge size="sm" tone="warning">
                  待填 {unfilled} 处
                </Badge>
              )}
              {filenames.length > 1 && (
                <div className="rwb-reader-file-pills" role="tablist" aria-label="文档文件">
                  {filenames.map((name) => (
                    <button
                      key={name}
                      type="button"
                      role="tab"
                      aria-selected={name === filename}
                      className={`rwb-reader-file-pill${name === filename ? ' is-active' : ''}`}
                      onClick={() => office.setFilename(name)}
                    >
                      {name}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </header>

          {pageCount > 1 && (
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
            <div className="rwb-reader-body">
              {blocks.map((block) => {
                if (block.kind === 'heading') {
                  return (
                    <h2 key={block.key} className="rwb-reader-section-title">
                      {block.title}
                    </h2>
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
                      ) : (
                        <p className={proseTierClass(item, value)}>
                          {value || '（空段落）'}
                        </p>
                      )}

                      {isSelected && !locked && (
                        <div className="rwb-reader-rule-hint">
                          {onOpenSlotRuleByObject && /\.(docx|pptx|md|markdown)$/i.test(filename) && (
                            <Button
                              size="sm"
                              variant="ghost"
                              data-open-slot-rule-inline={item.id}
                              onClick={(e) => {
                                e.stopPropagation();
                                onOpenSlotRuleByObject(item.id);
                              }}
                            >
                              <ShellIcon name="sliders" />
                              <span>槽位规则与单节重跑</span>
                            </Button>
                          )}
                          {edit?.value && edit.value.trim() !== item.value.trim() && (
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
                          )}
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
                    {filename} · 双击段落轻编辑，右侧 AI 助手将以修订模式标出改动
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
  showAssistantPane,
  onToggleAssistant,
}: {
  displayTitle: string;
  run: Period;
  filename: string;
  seriesHeader?: ReaderSeriesHeader;
  canvasMode: 'edit' | 'pdf';
  onCanvasModeChange: (mode: 'edit' | 'pdf') => void;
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
  showAssistantPane: boolean;
  onToggleAssistant: () => void;
}) {
  const cancelled = run.status === 'cancelled';
  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const [saveAsArtifact, setSaveAsArtifact] = useState(false);
  const exportMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!exportMenuOpen) return;
    const onPointerDown = (ev: MouseEvent) => {
      if (exportMenuRef.current && !exportMenuRef.current.contains(ev.target as Node)) {
        setExportMenuOpen(false);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') setExportMenuOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [exportMenuOpen]);

  return (
    <header className="rwb-report-toolbar rwb-re-studio-bar rwb-re-topbar-44">
      <div className="rwb-action-row rwb-re-title-group">
        <a className="rwb-re-back-link" href="#/reports" data-tooltip="返回报告列表">
          <ShellIcon name="arrowLeft" />
          <span>返回</span>
        </a>
        <h1 className="rwb-re-doc-title" data-tooltip={displayTitle}>
          {displayTitle}
        </h1>
        {seriesHeader && seriesHeader.runs.length > 0 ? (
          <div className="rwb-re-period-select" data-editor-period-select="">
            <TightSelect
              name="editor_period_select"
              label="切换期次"
              value={seriesHeader.activeRunId}
              options={seriesHeader.runs.map((item): [string, string] => [
                item.id,
                item.period || new Date(item.updated * 1000).toLocaleDateString('zh-CN'),
              ])}
              onChange={(nextRunId) => {
                if (nextRunId && nextRunId !== seriesHeader.activeRunId) {
                  seriesHeader.onSelectRun(nextRunId);
                }
              }}
            />
          </div>
        ) : (
          <span className="rwb-re-period-chip">{run.period}</span>
        )}
        <Badge
          size="sm"
          tone={run.final === 'finalized' ? 'success' : run.status === 'awaiting_review' ? 'info' : 'neutral'}
        >
          {cancelled ? '已取消' : locked ? '已定稿' : run.status === 'awaiting_review' ? '待审阅' : '编辑中'}
        </Badge>
      </div>

      <div className="rwb-re-bar-center">
        <SegmentedControl
          label="视图模式"
          hideLegend
          size="sm"
          value={canvasMode}
          options={[
            { value: 'pdf', label: '原版排版' },
            { value: 'edit', label: '文本修订' },
          ]}
          onChange={(val) => onCanvasModeChange(val as 'edit' | 'pdf')}
        />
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

        <Button
          size="sm"
          variant="ghost"
          pending={openingOffice}
          data-open-in-office=""
          data-tooltip={`使用本机 Office 打开 ${filename || '原文件'}，本地保存后自动检测并同步回写网页端`}
          onClick={onOpenInOffice}
        >
          <ShellIcon name="externalLink" />
          <span>在 Office 中打开 ↗</span>
        </Button>

        <div className="rwb-modern-export-wrap" ref={exportMenuRef}>
          <Button
            size="sm"
            variant="ghost"
            pending={Boolean(exportingFormat)}
            aria-expanded={exportMenuOpen}
            data-modern-export-trigger=""
            data-tooltip="导出出版级 PDF 或机构样式 Word"
            onClick={() => {
              const next = !exportMenuOpen;
              setExportMenuOpen(next);
              if (next) onOpenExportMenu();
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

        {!locked && dirtyCount > 0 && (
          <Button size="sm" variant="primary" pending={saving} data-studio-save="" onClick={onSave}>
            <ShellIcon name="save" />
            <span>保存 ({dirtyCount})</span>
          </Button>
        )}

        {seriesHeader?.onOpenGovernance && (
          <Button
            size="sm"
            variant="ghost"
            aria-label="流程与治理"
            data-studio-open-governance=""
            data-tooltip="打开流程与治理抽屉"
            onClick={seriesHeader.onOpenGovernance}
          >
            <ShellIcon name="settings" />
            <span>治理</span>
          </Button>
        )}

        <Button
          size="sm"
          variant="ghost"
          aria-label={showAssistantPane ? '收起 AI 侧栏' : '展开 AI 侧栏'}
          aria-pressed={showAssistantPane}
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
  placeholders = [],
  placeholdersLoading = false,
  onSelectGroup,
  onUploadWorkbook,
  onOpenPlaceholderRule,
  onRefreshPlaceholders,
  onToggleCollapse,
}: {
  showOutlinePane: boolean;
  locked: boolean;
  disabled: boolean;
  office: ReaderOfficeController;
  placeholders?: PlaceholderSlotRule[];
  placeholdersLoading?: boolean;
  onSelectGroup: (group: string) => void;
  onUploadWorkbook: (file: File) => void;
  onOpenPlaceholderRule?: (slot: PlaceholderSlotRule) => void;
  onRefreshPlaceholders?: () => void;
  onToggleCollapse: () => void;
}) {
  const uploadRef = useRef<HTMLInputElement>(null);
  const [slotFilter, setSlotFilter] = useState<'all' | 'placeholders'>('all');
  const supportsPlaceholders = /\.(docx|pptx|md|markdown)$/i.test(office.filename || '');

  const visibleSlots = useMemo(() => {
    const sorted = [...placeholders].sort((a, b) => {
      const aPh = a.placeholder_key ? 0 : 1;
      const bPh = b.placeholder_key ? 0 : 1;
      if (aPh !== bPh) return aPh - bPh;
      return (b.has_custom_rule ? 1 : 0) - (a.has_custom_rule ? 1 : 0);
    });
    if (slotFilter === 'placeholders') {
      return sorted.filter((s) => Boolean(s.placeholder_key) || Boolean(s.has_custom_rule));
    }
    return sorted;
  }, [placeholders, slotFilter]);

  const explicitPlaceholderCount = useMemo(
    () => placeholders.filter((s) => Boolean(s.placeholder_key)).length,
    [placeholders],
  );
  const customRuleCount = useMemo(
    () => placeholders.filter((s) => Boolean(s.has_custom_rule)).length,
    [placeholders],
  );

  return (
    <div className={`rwb-re-left-wrap${showOutlinePane ? '' : ' is-collapsed'}`}>
      {showOutlinePane && (
        <aside className="rwb-stack-md rwb-report-outline-pane" aria-label="文档目录与占位符规则">
          <section className="rwb-stack-xs">
            <div className="rwb-re-rail-head">
              <h3>目录</h3>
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
            {!office.isSpreadsheet && office.groups.length > 1 && (
              <Button
                size="sm"
                variant="ghost"
                aria-pressed={office.group === ALL_OFFICE_SECTIONS}
                onClick={() => onSelectGroup(ALL_OFFICE_SECTIONS)}
              >
                <span className="rwb-ellipsis">全部正文</span>
              </Button>
            )}
            {office.groups.map((g) => {
              const sectionSlot = placeholders.find((s) => s.section === g);
              return (
                <div key={g} className="rwb-outline-group-row">
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-pressed={office.group === g}
                    onClick={() => onSelectGroup(g)}
                  >
                    <span className="rwb-ellipsis" data-tooltip={g}>
                      {g}
                    </span>
                  </Button>
                  {sectionSlot && onOpenPlaceholderRule && (
                    <button
                      type="button"
                      className="rwb-outline-slot-trigger"
                      aria-label={`配置 ${g} JSON 规则`}
                      data-tooltip={`配置「${g}」JSON 规则与单节重跑`}
                      onClick={() => onOpenPlaceholderRule(sectionSlot)}
                    >
                      <ShellIcon name="sliders" />
                    </button>
                  )}
                </div>
              );
            })}
          </section>

          {supportsPlaceholders && onOpenPlaceholderRule && (
            <section className="rwb-stack-xs rwb-outline-ph-section" data-outline-placeholder-list="">
              <div className="rwb-re-rail-head">
                <h3>占位符规则</h3>
                <div className="rwb-action-row">
                  <span className="rwb-muted-sm rwb-mono-num">
                    {customRuleCount}/{placeholders.length}
                  </span>
                  {onRefreshPlaceholders && (
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label="刷新占位符槽位"
                      data-tooltip="重新扫描文档占位符与槽位"
                      pending={placeholdersLoading}
                      onClick={onRefreshPlaceholders}
                    >
                      <ShellIcon name="refresh" />
                    </Button>
                  )}
                </div>
              </div>

              {explicitPlaceholderCount > 0 && (
                <div className="rwb-outline-ph-filter">
                  <SegmentedControl
                    label="槽位筛选"
                    hideLegend
                    size="sm"
                    value={slotFilter}
                    options={[
                      { value: 'all', label: `全部 (${placeholders.length})` },
                      { value: 'placeholders', label: `占位符 (${explicitPlaceholderCount})` },
                    ]}
                    onChange={(val) => setSlotFilter(val as 'all' | 'placeholders')}
                  />
                </div>
              )}

              {visibleSlots.length === 0 ? (
                <small className="rwb-muted-sm">
                  {placeholdersLoading ? '正在扫描文档槽位…' : '暂未识别到可配置槽位'}
                </small>
              ) : (
                <div className="rwb-outline-ph-items">
                  {visibleSlots.slice(0, 30).map((slot) => (
                    <button
                      key={slot.slot_id}
                      type="button"
                      className={`rwb-outline-ph-btn${slot.has_custom_rule ? ' is-configured' : ''}`}
                      data-outline-slot-id={slot.slot_id}
                      data-tooltip={`${slot.section ? `[${slot.section}] ` : ''}${slot.label || slot.slot_id}`}
                      onClick={() => {
                        if (slot.object_id) office.locateObject(slot.object_id);
                        onOpenPlaceholderRule(slot);
                      }}
                    >
                      <span className="rwb-ellipsis">{slot.label || slot.slot_id}</span>
                      {slot.has_custom_rule && (
                        <Badge size="sm" tone="info">
                          规则
                        </Badge>
                      )}
                    </button>
                  ))}
                </div>
              )}
            </section>
          )}
        </aside>
      )}
      <div className="rwb-re-left-divider">
        <button
          type="button"
          className="rwb-edge-handle"
          aria-expanded={showOutlinePane}
          aria-label={showOutlinePane ? '收起目录栏' : '展开目录栏'}
          onClick={onToggleCollapse}
        >
          <span className="rwb-edge-handle-core" aria-hidden="true">
            <span className="rwb-edge-handle-seg rwb-edge-handle-seg--top" />
            <span className="rwb-edge-handle-seg rwb-edge-handle-seg--bottom" />
          </span>
        </button>
      </div>
    </div>
  );
}
