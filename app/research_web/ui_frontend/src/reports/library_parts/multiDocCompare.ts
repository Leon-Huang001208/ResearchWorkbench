export const COPILOT_COMPARE_ENDPOINT = '/api/research/platform/copilot/compare';
export const MIN_COMPARE_DOCS = 2;
export const MAX_COMPARE_DOCS = 6;

export interface CompareDocCandidate {
  id: string;
  title: string;
  source: 'team_report' | 'local_report' | 'shared_template';
  summary?: string;
  symbols?: string[];
  path?: string;
}

export interface CopilotCompareRequestPayload {
  documents: Array<{
    id: string;
    title: string;
    source: CompareDocCandidate['source'];
    summary: string;
    symbols: string[];
    path?: string;
  }>;
  dimensions: string[];
}

export const DEFAULT_COMPARE_DIMENSIONS: readonly string[] = [
  '核心观点',
  '关键假设',
  '估值与盈利预测',
  '主要风险',
];

export function toggleCompareDocSelection(
  selected: readonly CompareDocCandidate[],
  candidate: CompareDocCandidate,
  maxDocs = MAX_COMPARE_DOCS,
): { next: CompareDocCandidate[]; limitReached: boolean } {
  const exists = selected.some((item) => item.id === candidate.id);
  if (exists) {
    return {
      next: selected.filter((item) => item.id !== candidate.id),
      limitReached: false,
    };
  }
  const safeMax = Math.max(MIN_COMPARE_DOCS, Math.floor(maxDocs));
  if (selected.length >= safeMax) {
    return {
      next: [...selected],
      limitReached: true,
    };
  }
  return {
    next: [...selected, candidate],
    limitReached: false,
  };
}

export function removeCompareDocSelection(
  selected: readonly CompareDocCandidate[],
  docId: string,
): CompareDocCandidate[] {
  return selected.filter((item) => item.id !== docId);
}

export function clearCompareDocSelection(): CompareDocCandidate[] {
  return [];
}

export function canRunMultiDocCompare(selected: readonly CompareDocCandidate[]): boolean {
  return selected.length >= MIN_COMPARE_DOCS && selected.length <= MAX_COMPARE_DOCS;
}

export function buildCopilotComparePayload(
  selected: readonly CompareDocCandidate[],
  dimensions: readonly string[] = DEFAULT_COMPARE_DIMENSIONS,
): CopilotCompareRequestPayload {
  const cleanDims = dimensions.map((d) => String(d || '').trim()).filter(Boolean);
  return {
    documents: selected.slice(0, MAX_COMPARE_DOCS).map((doc) => ({
      id: doc.id,
      title: doc.title,
      source: doc.source,
      summary: (doc.summary || '').trim(),
      symbols: Array.isArray(doc.symbols) ? doc.symbols.filter(Boolean) : [],
      ...(doc.path ? { path: doc.path } : {}),
    })),
    dimensions: cleanDims.length > 0 ? cleanDims : [...DEFAULT_COMPARE_DIMENSIONS],
  };
}
