import type React from 'react';
import { useEffect, useRef, useState } from 'react';
import { notifyToast } from '../../components';
import { normalizeSegments, type ComposerSegment } from '../../FinGPTRichComposer';
import type {
  FinGPTM2Api,
  ReferencedMaterialPayload,
  ReferencedTickerPayload,
  ResearchStudyItem,
} from '../../fingpt-m2-types';
import type { MemoryRecallItem, MemoryRecallState } from '../fingpt-types';
import { timeOf } from '../fingpt-helpers';

export interface UseTerminalMemoryRecallArgs {
  m2Enabled: boolean;
  local: boolean;
  sessionId?: string;
  m2ApiRef: React.MutableRefObject<FinGPTM2Api | undefined>;
  referencedTickers: ReferencedTickerPayload[];
  referencedMaterials: ReferencedMaterialPayload[];
  setComposerSegments: React.Dispatch<React.SetStateAction<ComposerSegment[]>>;
}

export function useTerminalMemoryRecall({
  m2Enabled,
  local,
  sessionId,
  m2ApiRef,
  referencedTickers,
  referencedMaterials,
  setComposerSegments,
}: UseTerminalMemoryRecallArgs) {
  const [memoryRecall, setMemoryRecall] = useState<MemoryRecallState | null>(null);
  const [memoryRecallExpanded, setMemoryRecallExpanded] = useState(false);
  const [dismissedRecallSymbols, setDismissedRecallSymbols] = useState<Record<string, boolean>>({});
  const [attachedMemories, setAttachedMemories] = useState<MemoryRecallItem[]>([]);
  const memoryRecallCacheRef = useRef<Map<string, MemoryRecallItem[]>>(new Map());

  const referencedTickerKey = referencedTickers.map((tk) => `${tk.symbol}:${tk.name || ''}`).join('|');

  useEffect(() => {
    setMemoryRecall(null);
    setMemoryRecallExpanded(false);
    setDismissedRecallSymbols({});
    setAttachedMemories([]);
  }, [sessionId]);

  useEffect(() => {
    if (!m2Enabled || local || !referencedTickers.length) {
      setMemoryRecall(null);
      setMemoryRecallExpanded(false);
      return;
    }
    const candidates = [...referencedTickers].reverse();
    const target = candidates.find((tk) => !dismissedRecallSymbols[tk.symbol.toUpperCase()]);
    if (!target) {
      setMemoryRecall(null);
      return;
    }
    const symKey = target.symbol.toUpperCase();
    const label = target.name && target.name !== target.symbol ? target.name : target.symbol;
    const attachedKeys = new Set(attachedMemories.map((item) => item.key));
    const existingMatIds = new Set(referencedMaterials.map((item) => `${item.source_type}:${item.id}`));
    const filterFresh = (items: MemoryRecallItem[]) =>
      items.filter((item) => {
        if (attachedKeys.has(item.key)) return false;
        if (item.kind === 'session' && sessionId && item.id === sessionId) return false;
        if ((item.kind === 'report' || item.kind === 'knowledge') && existingMatIds.has(`${item.kind}:${item.id}`)) {
          return false;
        }
        return true;
      });
    const cached = memoryRecallCacheRef.current.get(symKey);
    if (cached) {
      const fresh = filterFresh(cached);
      setMemoryRecall(fresh.length ? { symbol: symKey, label, items: fresh } : null);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      const api = m2ApiRef.current;
      if (!api) return;
      const queryTerm = target.name && target.name !== target.symbol ? target.name : target.symbol;
      const runLookup = async () => {
        const out: MemoryRecallItem[] = [];
        const seen = new Set<string>();
        const pushUnique = (item: MemoryRecallItem) => {
          if (seen.has(item.key)) return;
          seen.add(item.key);
          out.push(item);
        };
        const [sessionRes, mentionRes] = await Promise.allSettled([
          api.searchSessions ? api.searchSessions({ q: queryTerm, limit: 4 }) : Promise.resolve({ total: 0, items: [] }),
          api.searchMentions
            ? api.searchMentions(queryTerm, { sessionId, limit: 4 })
            : Promise.resolve({ query: queryTerm, tickers: [], sessionFiles: [], knowledge: [], reports: [] }),
        ]);
        if (sessionRes.status === 'fulfilled' && Array.isArray(sessionRes.value?.items)) {
          const lowerName = queryTerm.toLowerCase();
          const lowerSym = symKey.toLowerCase();
          const bareCode = lowerSym.replace(/\.[a-z]+$/, '');
          const validSessions = sessionRes.value.items.filter((s) => {
            if (!s?.id || (sessionId && s.id === sessionId)) return false;
            const st = (s.status || '').toLowerCase();
            if (st === 'cancelled' || st === 'failed' || st === 'interrupted') return false;
            return true;
          });
          const isStrongMatch = (s: ResearchStudyItem) => {
            const fields = Array.isArray(s.matchFields) ? s.matchFields : [];
            if (fields.some((f) => f === 'title' || f === 'source' || f === 'file' || f === 'ticker')) return true;
            const tLower = (s.title || '').toLowerCase();
            return tLower.includes(lowerName) || tLower.includes(lowerSym) || (bareCode.length >= 4 && tLower.includes(bareCode));
          };
          const strongSessions = validSessions.filter(isStrongMatch);
          const chosenSessions = strongSessions.length > 0 ? strongSessions : validSessions.slice(0, 2);
          for (const s of chosenSessions) {
            const dateLabel = s.time ? timeOf(s.time) : '';
            pushUnique({
              key: `session:${s.id}`,
              kind: 'session',
              id: s.id,
              title: s.title || '历史研究会话',
              subtitle: [s.harnessName || s.model || '', dateLabel].filter(Boolean).join(' · ') || '历史研究',
              href: s.href || `#/fingpt?session=${encodeURIComponent(s.id)}`,
            });
          }
        }
        if (mentionRes.status === 'fulfilled' && mentionRes.value) {
          for (const rep of mentionRes.value.reports || []) {
            pushUnique({
              key: `report:${rep.sourceId || rep.id}`,
              kind: 'report',
              id: rep.sourceId || rep.id,
              title: rep.title,
              subtitle: rep.periodLabel || rep.subtitle || '内部研报',
              version: rep.version,
            });
          }
          for (const kb of mentionRes.value.knowledge || []) {
            pushUnique({
              key: `knowledge:${kb.sourceId || kb.id}`,
              kind: 'knowledge',
              id: kb.sourceId || kb.id,
              title: kb.title,
              subtitle: kb.kbName || kb.subtitle || '知识库文档',
              version: kb.version,
            });
          }
        }
        const trimmed = out.slice(0, 5);
        memoryRecallCacheRef.current.set(symKey, trimmed);
        if (cancelled) return;
        const fresh = filterFresh(trimmed);
        setMemoryRecall(fresh.length ? { symbol: symKey, label, items: fresh } : null);
      };
      void runLookup();
    }, 220);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [m2Enabled, local, referencedTickerKey, sessionId, dismissedRecallSymbols, attachedMemories.length]);

  const attachMemoryItems = (items: MemoryRecallItem[]) => {
    if (!items.length) return;
    const existingKeys = new Set(attachedMemories.map((x) => x.key));
    const added = items.filter((x) => !existingKeys.has(x.key));
    if (added.length) {
      setAttachedMemories((prev) => {
        const seen = new Set(prev.map((x) => x.key));
        const fresh = added.filter((x) => !seen.has(x.key));
        return fresh.length ? [...prev, ...fresh] : prev;
      });
      setComposerSegments((prev) => {
        const existingMemIds = new Set(prev.filter((s) => s.source_type === 'memory').map((s) => s.id || ''));
        const tokensToAdd: ComposerSegment[] = [];
        for (const mem of added) {
          if (existingMemIds.has(mem.id)) continue;
          tokensToAdd.push(
            {
              kind: mem.kind === 'report' ? 'report' : mem.kind === 'knowledge' ? 'knowledge' : 'file',
              id: mem.id,
              label: `历史记忆 · ${mem.title}`,
              source_type: 'memory',
              ...(mem.version ? { version: mem.version } : {}),
            },
            { kind: 'text', text: ' ' },
          );
        }
        return tokensToAdd.length ? normalizeSegments([...prev, ...tokensToAdd]) : prev;
      });
    }
    setMemoryRecall((prev) => {
      if (!prev) return null;
      const addedKeys = new Set(items.map((x) => x.key));
      const remaining = prev.items.filter((x) => !addedKeys.has(x.key));
      return remaining.length ? { ...prev, items: remaining } : null;
    });
    setMemoryRecallExpanded(false);
    notifyToast(`已挂载 ${items.length} 篇历史研究为本轮参考上下文`);
  };

  const dismissMemoryRecall = () => {
    if (memoryRecall) {
      setDismissedRecallSymbols((prev) => ({ ...prev, [memoryRecall.symbol]: true }));
    }
    setMemoryRecall(null);
    setMemoryRecallExpanded(false);
  };

  const clearAfterSubmit = () => {
    setAttachedMemories([]);
    setMemoryRecall(null);
    setMemoryRecallExpanded(false);
  };

  return {
    memoryRecall,
    memoryRecallExpanded,
    attachedMemories,
    setAttachedMemories,
    toggleMemoryRecallExpanded: () => setMemoryRecallExpanded((v) => !v),
    attachMemoryItems,
    dismissMemoryRecall,
    clearAfterSubmit,
  };
}
