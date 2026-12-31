import { useEffect, useState } from 'react';
import {
  readLayoutPrefs,
  writeLayoutPrefs,
  type EditorLayoutPrefs,
  type Period,
  type ReportObject,
} from '../../../report-editor-api';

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
  issues?: Array<{
    category?: string;
    description?: string;
    original_value?: string;
    proposed_value?: string;
  }>;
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

export interface ReaderSeriesHeader {
  workflowName: string;
  runs: Period[];
  activeRunId: string;
  onSelectRun: (runId: string) => void;
  onOpenGovernance: () => void;
  onTriggerPeriod?: () => void;
}

export const ALL_OFFICE_SECTIONS = '__ALL__';
export const PAGE_SIZE = 400;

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

export function fileFormatMeta(name: string): {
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

export function isSpreadsheetFilename(name: string): boolean {
  return /\.(xlsx|xls|xlsm|csv|tsv)$/i.test(name || '');
}
