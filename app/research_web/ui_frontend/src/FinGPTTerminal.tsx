import { createPortal } from 'react-dom';
import { takePrompt } from './terminal-handoff';
import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Button, GlassModal, notifyToast } from './components';
import { FinGPTFilePreviewModal, FinGPTResearchPanel } from './FinGPTResearchPanel';
import type { FileQuotePayload } from './FinGPTCodeViewer';
import { FinGPTMaterialModal } from './FinGPTMaterialModal';
import { FinGPTHistorySidebar, smoothScrollToBottom, syncScrollEdgeFade } from './FinGPTHistorySidebar';
import { FinGPTExportModal } from './FinGPTExportModal';
import { FinGPTCrossReviewModal, type FinGPTCrossReviewSubmitPayload } from './FinGPTCrossReviewModal';
import {
  findInvalidAsOfError,
  getAsOfPresets,
  normalizeSegments,
  parseAsOfDate,
  serializeComposerSegments,
  type ActiveTrigger,
  type AsOfPreset,
  type ComposerSegment,
  type FinGPTRichComposerHandle,
} from './FinGPTRichComposer';
import { parseInboundFinGPTParams, resolveFinGPTWorkspaceHref } from './fingpt-ticker-links';
import { parsePlanOutline } from './FinGPTPlanOutlineCard';
import { cleanHarnessDisplayName, ShellIcon } from './icons';
import { wordDocument } from './FinGPTWord';
import { exportImage, exportName, printReport, reportTitle, type ResearchExport } from './FinGPTExport';
import { sanitizeHref } from './workspace-utils';
import type { FinGPTWorkspaceProps } from './workspace-types';
import type {
  CollaborationConfig,
  CollaborationWorkerSelection,
  CompareWindowId,
  FinGPTSkillItem,
  FocusSelection,
  InlineTokenPayload,
  MentionTickerItem,
  MentionsResponse,
  ReferencedMaterialPayload,
  ReferencedTickerPayload,
  ResearchPanelTabId,
  ResearchStudyItem,
  ResearchTurnActivity,
} from './fingpt-m2-types';
import type {
  Answer,
  DataResult,
  FormProps,
  FullReaderState,
  LightboxImageState,
  MemoryRecallItem,
  MemoryRecallState,
  MentionRowItem,
  Note,
  PendingSteerState,
  QuoteEditorState,
  RecentMentionTicker,
  ResearchRound,
  SelectionBarState,
  Source,
  Step,
  Study,
  TerminalModel,
  Turn,
  TurnMeta,
  WorkspaceFile,
} from './fingpt/fingpt-types';
import {
  buildMemoryContextBlock,
  buildOrderedMentionRows,
  consumeStreamBody,
  downloadBlob,
  errorText,
  groupedSources,
  inlineTokensToComposerSegments,
  isImageAttachment,
  loadRecentMentionTickers,
  reportWithSources,
  researchModes,
  safeImagePreviewSrc,
  saveRecentMentionTicker,
  SLASH_COMMANDS,
  splitSources,
  synthesizePromptFromQuotes,
  timeOf,
} from './fingpt/fingpt-helpers';
import { DEFAULT_COMPARE_DIMENSIONS, DEFAULT_COMPARE_WINDOW } from './fingpt/FinGPTCompareBar';
import { FinGPTComposer, type QueuedFollowUp } from './fingpt/FinGPTComposer';
import { FinGPTFullscreenReader, FinGPTImageLightbox } from './fingpt/FinGPTFullscreenReader';
import { FinGPTLegacyDesk, FinGPTLegacyHistory } from './fingpt/FinGPTLegacyDesk';
import { FinGPTMarkdown } from './fingpt/FinGPTMarkdown';
import { FinGPTLookupFeed, FinGPTMessageFeed, SessionHeading, stripLegacyCompareText } from './fingpt/FinGPTMessageRow';
import { FinGPTQuotePopover, FinGPTSelectionToolbar } from './fingpt/FinGPTQuotePopover';
import { FinGPTTurnRail, type TurnRailItem } from './fingpt/FinGPTTurnRail';

export type { TerminalModel } from './fingpt/fingpt-types';

export function FinGPTTerminal(p:FormProps) {
  const t=p.terminal;
  const layout=new URLSearchParams(window.location?.search).get('fgLayout');
  const [compact,setCompact]=useState(()=>window.matchMedia('(max-width: 30rem)').matches);
  const docked=!['inline','header','focus'].includes(layout || '');
  const headerMode=!docked && (compact || layout==='header');
  useEffect(()=>{
    const screen=window.matchMedia('(max-width: 30rem)');
    const update=()=>setCompact(screen.matches);
    screen.addEventListener('change',update);
    return ()=>screen.removeEventListener('change',update);
  },[]);
  const addMenu=useRef<HTMLDivElement>(null);
  const menuId=React.useId();
  const [prefill,setPrefill]=useState('');
  const [composerSegments,setComposerSegments]=useState<ComposerSegment[]>(() =>
    p.draft && p.draft.trim() ? [{kind:'text',text:p.draft}] : [],
  );
  const serializedComposer=serializeComposerSegments(composerSegments);
  const draft=serializedComposer.plainText;
  const lastSyncedDraftRef=useRef<string>(p.draft);
  const lastDraftSessionIdRef=useRef<string | undefined>(p.sessionId);
  const syncDraftToHost=(nextPlainText:string)=>{
    const normalizedDraft=nextPlainText.trim() ? nextPlainText : '';
    lastSyncedDraftRef.current=normalizedDraft;
    t.setDraft(normalizedDraft);
  };
  const setPlainDraft=(nextText:string)=>{
    const cleanText=nextText && nextText.trim() ? nextText : '';
    lastSyncedDraftRef.current=cleanText;
    setComposerSegments(cleanText ? [{kind:'text',text:cleanText}] : []);
  };
  const [panel,setPanel]=useState('');
  const [localDesk,setWorkspace]=useState('refs');
  const [m2Tab,setM2Tab]=useState<ResearchPanelTabId>('sources');
  const [materialModalOpen,setMaterialModalOpen]=useState(false);
  const [composerDragging,setComposerDragging]=useState(false);
  const [auditPreviewFile,setAuditPreviewFile]=useState<WorkspaceFile | null>(null);
  const [requestedPanelFile,setRequestedPanelFile]=useState<{file:WorkspaceFile;nonce:number} | null>(null);
  const [requestedActivity,setRequestedActivity]=useState<{turnId?:string;step?:Step;branchId?:string;nonce:number} | null>(null);
  const [steering,setSteering]=useState(false);
  const [pendingSteer,setPendingSteer]=useState<{text:string;tokens?:InlineTokenPayload[];images?:Array<{path:string;name:string;src:string}>;status:'pending'|'read'} | null>(null);
  const [queuedBySession,setQueuedBySession]=useState<Record<string,QueuedFollowUp[]>>({});
  const queuedBySessionRef=useRef<Record<string,QueuedFollowUp[]>>(queuedBySession);
  queuedBySessionRef.current=queuedBySession;
  const autoDequeueArmedSessionRef=useRef<string | null>(null);
  const queueSessionKey=p.sessionId || '__new__';
  const queuedFollowUps=queuedBySession[queueSessionKey] || [];
  const [resuming,setResuming]=useState(false);
  const [selectionBar,setSelectionBar]=useState<{text:string;heading?:string;turnId?:string;prefix?:string;suffix?:string;top:number;left:number} | null>(null);
  const [quoteEditor,setQuoteEditor]=useState<
    | {mode:'new';text:string;heading?:string;turnId?:string;prefix?:string;suffix?:string;top:number;left:number;note:string}
    | {mode:'edit';quoteId:string;text:string;heading?:string;turnId?:string;note:string;anchorLeft?:number}
    | null
  >(null);
  const quoteInputRef=useRef<HTMLTextAreaElement | null>(null);
  const mainContainerRef=useRef<HTMLDivElement>(null);
  const [pinnedSkillIds,setPinnedSkillIds]=useState<string[]>([]);
  const [acMode,setAcMode]=useState<'mention'|'skill'|'slash'|'asof'|null>(null);
  const [acQuery,setAcQuery]=useState('');
  const [acIndex,setAcIndex]=useState(0);
  const [activeTrigger,setActiveTrigger]=useState<ActiveTrigger | null>(null);
  const [skillCatalog,setSkillCatalog]=useState<FinGPTSkillItem[]>([]);
  const [skillCatalogLoading,setSkillCatalogLoading]=useState(false);
  const [mentionData,setMentionData]=useState<MentionsResponse | null>(null);
  const [mentionLoading,setMentionLoading]=useState(false);
  const [mentionCategory,setMentionCategory]=useState('全部');
  const [recentMentionTickers,setRecentMentionTickers]=useState<RecentMentionTicker[]>(()=>loadRecentMentionTickers());
  const mentionAbortRef=useRef<AbortController | null>(null);
  const mentionTimerRef=useRef<number | null>(null);
  const [asOfPickerOpen,setAsOfPickerOpen]=useState(false);
  const [asOfError,setAsOfError]=useState('');
  const [copiedUserMsgId,setCopiedUserMsgId]=useState('');
  const copiedUserTimerRef=useRef<number | null>(null);
  useEffect(()=>()=>{if(copiedUserTimerRef.current!==null)globalThis.clearTimeout(copiedUserTimerRef.current);},[]);
  const [deepResearchOverride,setDeepResearchOverride]=useState<boolean | null>(null);
  const [planMode,setPlanMode]=useState(false);
  const [compareMode,setCompareMode]=useState(false);
  const [compareTickers,setCompareTickers]=useState<ReferencedTickerPayload[]>([]);
  const [compareWindow,setCompareWindow]=useState<CompareWindowId>(DEFAULT_COMPARE_WINDOW);
  const [compareStartDate,setCompareStartDate]=useState('');
  const [compareEndDate,setCompareEndDate]=useState('');
  const [memoryRecall,setMemoryRecall]=useState<MemoryRecallState | null>(null);
  const [memoryRecallExpanded,setMemoryRecallExpanded]=useState(false);
  const [dismissedRecallSymbols,setDismissedRecallSymbols]=useState<Record<string,boolean>>({});
  const [attachedMemories,setAttachedMemories]=useState<MemoryRecallItem[]>([]);
  const memoryRecallCacheRef=useRef<Map<string,MemoryRecallItem[]>>(new Map());
  const [collabEnabled,setCollabEnabled]=useState(false);
  const [collabWorkers,setCollabWorkers]=useState<CollaborationWorkerSelection[]>([]);
  const [collabPickerOpen,setCollabPickerOpen]=useState(false);
  const [collabModelMenuId,setCollabModelMenuId]=useState('');
  const [crossReviewTarget,setCrossReviewTarget]=useState<{turnId?:string;harnessId?:string;harnessName?:string;model?:string} | null>(null);
  const [crossReviewing,setCrossReviewing]=useState(false);
  const [crossReviewError,setCrossReviewError]=useState('');
  const [rerunningBranchId,setRerunningBranchId]=useState('');
  const composerAnchorRef=useRef<HTMLDivElement>(null);
  const lastEventSeqRef=useRef<Map<string,number>>(new Map());
  const workspace=t.openReferences ? (p.workNotesOpen?'notes':'refs') : localDesk;
  const [hideDesk,setHideDesk]=useState(false);
  const m2Enabled=Boolean(p.harnessesAllowed || t.sessionFamily==='external_harness' || t.m2);
  const m2ApiRef=useRef(t.m2);
  m2ApiRef.current=t.m2;
  const propDeepResearch=p.researchDepth==='agent' || p.researchDepth==='deep';
  const deepResearch=deepResearchOverride!==null ? deepResearchOverride : propDeepResearch;
  useEffect(()=>{setDeepResearchOverride(null);setRequestedPanelFile(null);},[p.researchDepth,p.sessionId]);
  useEffect(()=>{autoDequeueArmedSessionRef.current=null;setPlanMode(false);setCompareMode(false);setCompareTickers([]);setCompareWindow(DEFAULT_COMPARE_WINDOW);setCompareStartDate('');setCompareEndDate('');setMemoryRecall(null);setMemoryRecallExpanded(false);setDismissedRecallSymbols({});setAttachedMemories([]);},[p.sessionId]);
  const toggleDeepResearch=(next?:boolean)=>{
    const target=typeof next==='boolean' ? next : !deepResearch;
    setLocal(false);
    if(target){
      setPlanMode(false);
      setCompareMode(false);
      setCompareTickers([]);
    }
    setDeepResearchOverride(target);
    p.onResearchDepthChange?.(target ? 'agent' : 'quick');
  };
  const toggleCompareMode=(next:boolean)=>{
    if(next){
      setPlanMode(false);
      if(deepResearch)toggleDeepResearch(false);
      // Lift any inline ticker tokens already in composer straight into CompareBar's dedicated pool (no duplication)
      setComposerSegments((prev)=>{
        const lifted:ReferencedTickerPayload[]=[];
        const kept:ComposerSegment[]=[];
        for(const seg of prev){
          if(seg.kind==='ticker' && seg.symbol){
            lifted.push({
              symbol: seg.symbol,
              name: seg.label || seg.symbol,
              market: seg.market,
              asset_type: seg.asset_type,
            });
          }else{
            kept.push(seg);
          }
        }
        if(lifted.length>0){
          setCompareTickers((cur)=>{
            const seen=new Set(cur.map((t)=>t.symbol.toUpperCase()));
            const merged=[...cur];
            for(const item of lifted){
              const key=item.symbol.toUpperCase();
              if(!seen.has(key) && merged.length<6){
                seen.add(key);
                merged.push(item);
              }
            }
            return merged;
          });
          const nextSegs=normalizeSegments(kept);
          syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
          return nextSegs;
        }
        return prev;
      });
    }else{
      setCompareTickers([]);
      setCompareWindow(DEFAULT_COMPARE_WINDOW);
      setCompareStartDate('');
      setCompareEndDate('');
    }
    setCompareMode(next);
  };
  const handleSelectCompareTimeframe=useCallback((next:{window:CompareWindowId;startDate?:string;endDate?:string})=>{
    setCompareWindow(next.window);
    setCompareStartDate(next.window==='custom' ? (next.startDate || '') : '');
    setCompareEndDate(next.window==='custom' ? (next.endDate || '') : '');
  },[]);
  const handlePickCompareTicker=useCallback((ticker:ReferencedTickerPayload)=>{
    const sym=ticker.symbol.trim().toUpperCase();
    if(!sym)return;
    setCompareTickers((prev)=>{
      if(prev.some((x)=>x.symbol.trim().toUpperCase()===sym) || prev.length>=6)return prev;
      return [...prev,{
        symbol: ticker.symbol.trim(),
        name: ticker.name || ticker.symbol.trim(),
        market: ticker.market,
        asset_type: ticker.asset_type,
      }];
    });
  },[]);
  const handleSearchCompareTickers=useCallback(async (query:string,signal?:AbortSignal):Promise<MentionTickerItem[]>=>{
    const api=m2ApiRef.current;
    if(!api?.searchMentions)return [];
    try{
      const resp=await api.searchMentions(query,{sessionId:p.sessionId,limit:12,signal});
      return Array.isArray(resp?.tickers) ? resp.tickers : [];
    }catch{
      return [];
    }
  },[p.sessionId]);
  const handleDoneCompareSearch=useCallback(()=>{
    requestAnimationFrame(()=>composerRef.current?.focus());
  },[]);
  const handleRemoveCompareTicker=(symbol:string)=>{
    const target=symbol.trim().toUpperCase();
    setCompareTickers((prev)=>prev.filter((item)=>item.symbol.trim().toUpperCase()!==target));
    setComposerSegments((prev)=>{
      const next=normalizeSegments(
        prev.filter((seg)=>!(seg.kind==='ticker' && String(seg.symbol || '').trim().toUpperCase()===target)),
      );
      syncDraftToHost(serializeComposerSegments(next).plainText);
      return next;
    });
  };
  const mountedPinnedKey=(t.mountedCapabilities?.pinnedSkills || []).map(s=>s.id).join(',');
  useEffect(()=>{
    if(!mountedPinnedKey){
      setPinnedSkillIds([]);
      return;
    }
    const items=t.mountedCapabilities?.pinnedSkills || [];
    setPinnedSkillIds(items.map(s=>s.id));
  },[p.sessionId,mountedPinnedKey]);
  const ensureSkillCatalogLoaded=()=>{
    const api=m2ApiRef.current;
    if(!api?.listSkills || skillCatalog.length>0)return;
    setSkillCatalogLoading(true);
    void api.listSkills('')
      .then(items=>setSkillCatalog(items))
      .catch(()=>{})
      .finally(()=>setSkillCatalogLoading(false));
  };
  const buildLocalFallbackMentions=(query:string):MentionsResponse=>{
    const q=query.trim().toLowerCase();
    const files=(t.workspaceFiles || []).filter(f=>!q || (f.name+f.path+(f.title||'')).toLowerCase().includes(q)).slice(0,8);
    return {
      query,
      tickers:[],
      sessionFiles:files.map(f=>({
        kind:'session_file',
        id:f.path,
        path:f.path,
        name:f.name,
        title:f.title || f.name,
        category:f.category,
        sizeBytes:f.sizeBytes,
        subtitle:f.path,
      })),
      knowledge:[],
      reports:[],
    };
  };
  const fetchMentionsDebounced=(query:string)=>{
    if(mentionTimerRef.current){window.clearTimeout(mentionTimerRef.current);mentionTimerRef.current=null;}
    mentionAbortRef.current?.abort();
    const api=m2ApiRef.current;
    if(!api?.searchMentions){
      setMentionData(buildLocalFallbackMentions(query));
      setMentionLoading(false);
      return;
    }
    setMentionLoading(true);
    const runFetch=()=>{
      const abort=typeof AbortController!=='undefined' ? new AbortController() : null;
      mentionAbortRef.current=abort;
      void api.searchMentions!(query,{sessionId:p.sessionId,limit:16,signal:abort?.signal})
        .then(res=>{if(!abort?.signal.aborted)setMentionData(res);})
        .catch(()=>{if(!abort?.signal.aborted)setMentionData(buildLocalFallbackMentions(query));})
        .finally(()=>{if(!abort?.signal.aborted)setMentionLoading(false);});
    };
    mentionTimerRef.current=window.setTimeout(runFetch,120);
  };
  useEffect(()=>()=>{
    if(mentionTimerRef.current)window.clearTimeout(mentionTimerRef.current);
    mentionAbortRef.current?.abort();
  },[]);
  const openSkillAutocomplete=(insertDollar=false,initialQuery='')=>{
    setAsOfPickerOpen(false);
    setAcMode('skill');
    setAcQuery(initialQuery);
    setAcIndex(0);
    ensureSkillCatalogLoaded();
    if(insertDollar){
      setComposerSegments(prev=>{
        const next=normalizeSegments([...prev,{kind:'text',text:prev.length?' $':'$'}]);
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      requestAnimationFrame(()=>composerRef.current?.focus());
    }
  };
  useEffect(()=>{
    const handler=()=>{
      setComposerSegments(prev=>{
        const next=normalizeSegments([...prev,{kind:'text',text:prev.length?' $':'$'}]);
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      setAsOfPickerOpen(false);
      setAcMode('skill');
      setAcQuery('');
      setAcIndex(0);
      ensureSkillCatalogLoaded();
      requestAnimationFrame(()=>composerRef.current?.focus());
    };
    window.addEventListener('rwb:fingpt-open-skill-picker',handler);
    return ()=>window.removeEventListener('rwb:fingpt-open-skill-picker',handler);
  },[skillCatalog.length]);
  useEffect(()=>{
    if(!acMode && !asOfPickerOpen && !collabPickerOpen && !selectionBar && !quoteEditor)return;
    const onDown=(event:MouseEvent)=>{
      const target=event.target as HTMLElement | null;
      if(composerAnchorRef.current && target && !composerAnchorRef.current.contains(target)){
        setAcMode(null);
        setAsOfPickerOpen(false);
        setCollabPickerOpen(false);
      }
      if(selectionBar && target && !target.closest?.('[data-selection-toolbar="true"]')){
        setSelectionBar(null);
      }
      if(quoteEditor && target && !target.closest?.('[data-quote-popover="true"]') && !target.closest?.('[data-quote-edit]')){
        setQuoteEditor(null);
      }
    };
    const onKey=(event:KeyboardEvent)=>{
      if(event.key==='Escape'){
        event.stopPropagation();
        setAcMode(null);
        setAsOfPickerOpen(false);
        setCollabPickerOpen(false);
        setSelectionBar(null);
        setQuoteEditor(null);
      }
    };
    document.addEventListener('mousedown',onDown);
    document.addEventListener('keydown',onKey,true);
    return ()=>{
      document.removeEventListener('mousedown',onDown);
      document.removeEventListener('keydown',onKey,true);
    };
  },[acMode,asOfPickerOpen,collabPickerOpen,selectionBar,quoteEditor]);
  useEffect(()=>{
    if(quoteEditor){
      requestAnimationFrame(()=>{
        const el=quoteInputRef.current;
        if(el){
          el.focus();
          const len=el.value.length;
          if(typeof el.setSelectionRange==='function')el.setSelectionRange(len,len);
        }
      });
    }
  },[quoteEditor?.mode, quoteEditor && quoteEditor.mode==='edit' ? quoteEditor.quoteId : quoteEditor?.text]);
  const [narrow,setNarrow]=useState(()=>window.matchMedia('(max-width: 74rem)').matches);
  const [pending,setPending]=useState('');
  useEffect(()=>{
    setSelected(undefined);setRecord(undefined);
  },[p.accountNamespace]);
  const [selected,setSelected]=useState<Study>();
  const [title,setTitle]=useState('');
  const [pinned,setPinned]=useState<number>();
  const [record,setRecord]=useState<Answer>();
  const [output,setOutput]=useState<DataResult>();
  const [problem,setProblem]=useState('');
  const [loading,setLoading]=useState(false);
  const [local,setLocal]=useState(false);
  const referencedTickerKey=serializedComposer.referencedTickers.map(tk=>`${tk.symbol}:${tk.name||''}`).join('|');
  useEffect(()=>{
    if(!m2Enabled || local || !serializedComposer.referencedTickers.length){
      setMemoryRecall(null);
      setMemoryRecallExpanded(false);
      return;
    }
    const candidates=[...serializedComposer.referencedTickers].reverse();
    const target=candidates.find(tk=>!dismissedRecallSymbols[tk.symbol.toUpperCase()]);
    if(!target){
      setMemoryRecall(null);
      return;
    }
    const symKey=target.symbol.toUpperCase();
    const label=target.name && target.name!==target.symbol ? target.name : target.symbol;
    const attachedKeys=new Set(attachedMemories.map(item=>item.key));
    const existingMatIds=new Set(serializedComposer.referencedMaterials.map(item=>`${item.source_type}:${item.id}`));
    const filterFresh=(items:MemoryRecallItem[])=>items.filter(item=>{
      if(attachedKeys.has(item.key))return false;
      if(item.kind==='session' && p.sessionId && item.id===p.sessionId)return false;
      if((item.kind==='report' || item.kind==='knowledge') && existingMatIds.has(`${item.kind}:${item.id}`))return false;
      return true;
    });
    const cached=memoryRecallCacheRef.current.get(symKey);
    if(cached){
      const fresh=filterFresh(cached);
      setMemoryRecall(fresh.length ? {symbol:symKey,label,items:fresh} : null);
      return;
    }
    let cancelled=false;
    const timer=window.setTimeout(()=>{
      const api=m2ApiRef.current;
      if(!api)return;
      const queryTerm=target.name && target.name!==target.symbol ? target.name : target.symbol;
      const runLookup=async()=>{
        const out:MemoryRecallItem[]=[];
        const seen=new Set<string>();
        const pushUnique=(item:MemoryRecallItem)=>{
          if(seen.has(item.key))return;
          seen.add(item.key);
          out.push(item);
        };
        const [sessionRes,mentionRes]=await Promise.allSettled([
          api.searchSessions ? api.searchSessions({q:queryTerm,limit:4}) : Promise.resolve({total:0,items:[]}),
          api.searchMentions ? api.searchMentions(queryTerm,{sessionId:p.sessionId,limit:4}) : Promise.resolve({query:queryTerm,tickers:[],sessionFiles:[],knowledge:[],reports:[]}),
        ]);
        if(sessionRes.status==='fulfilled' && Array.isArray(sessionRes.value?.items)){
          const lowerName=queryTerm.toLowerCase();
          const lowerSym=symKey.toLowerCase();
          const bareCode=lowerSym.replace(/\.[a-z]+$/,'');
          const validSessions=sessionRes.value.items.filter(s=>{
            if(!s?.id || (p.sessionId && s.id===p.sessionId))return false;
            const st=(s.status || '').toLowerCase();
            if(st==='cancelled' || st==='failed' || st==='interrupted')return false;
            return true;
          });
          const isStrongMatch=(s:ResearchStudyItem)=>{
            const fields=Array.isArray(s.matchFields) ? s.matchFields : [];
            if(fields.some(f=>f==='title' || f==='source' || f==='file' || f==='ticker'))return true;
            const tLower=(s.title || '').toLowerCase();
            return tLower.includes(lowerName) || tLower.includes(lowerSym) || (bareCode.length>=4 && tLower.includes(bareCode));
          };
          const strongSessions=validSessions.filter(isStrongMatch);
          const chosenSessions=strongSessions.length > 0 ? strongSessions : validSessions.slice(0,2);
          for(const s of chosenSessions){
            const dateLabel=s.time ? timeOf(s.time) : '';
            pushUnique({
              key:`session:${s.id}`,
              kind:'session',
              id:s.id,
              title:s.title || '历史研究会话',
              subtitle:[s.harnessName || s.model || '',dateLabel].filter(Boolean).join(' · ') || '历史研究',
              href:s.href || `#/fingpt?session=${encodeURIComponent(s.id)}`,
            });
          }
        }
        if(mentionRes.status==='fulfilled' && mentionRes.value){
          for(const rep of mentionRes.value.reports || []){
            pushUnique({
              key:`report:${rep.sourceId || rep.id}`,
              kind:'report',
              id:rep.sourceId || rep.id,
              title:rep.title,
              subtitle:rep.periodLabel || rep.subtitle || '内部研报',
              version:rep.version,
            });
          }
          for(const kb of mentionRes.value.knowledge || []){
            pushUnique({
              key:`knowledge:${kb.sourceId || kb.id}`,
              kind:'knowledge',
              id:kb.sourceId || kb.id,
              title:kb.title,
              subtitle:kb.kbName || kb.subtitle || '知识库文档',
              version:kb.version,
            });
          }
        }
        const trimmed=out.slice(0,5);
        memoryRecallCacheRef.current.set(symKey,trimmed);
        if(cancelled)return;
        const fresh=filterFresh(trimmed);
        setMemoryRecall(fresh.length ? {symbol:symKey,label,items:fresh} : null);
      };
      void runLookup();
    },220);
    return ()=>{cancelled=true;window.clearTimeout(timer);};
  },[m2Enabled,local,referencedTickerKey,p.sessionId,dismissedRecallSymbols,attachedMemories.length]);
  const localDrawer=useState(false);
  const [side,setSide]=p.historyDrawer ?? localDrawer;
  const [historyQuery,setHistoryQuery]=useState('');
  const [historyFilter,setHistoryFilter]=useState('all');
  const [activeCollapsed,setActiveCollapsed]=useState(false);
  const [focus,setFocus]=useState(0);
  const terminal=useRef<HTMLDivElement>(null);
  const composerRef=useRef<FinGPTRichComposerHandle>(null);
  const attach=useRef<HTMLInputElement>(null);
  const request=useRef<AbortController | null>(null);
  const feed=useRef<HTMLDivElement>(null);
  const follow=useRef(true);
  const mode=researchModes.find(x=>x.value===p.researchDepth) || researchModes[0];
  const sessionLoading = Boolean((p.sessionId || t.loading) && (p.loading || t.loading));
  const home=!record && !pending && !t.messages.length && !t.running && !t.steps.length
    && !t.runError && !t.errorReading && t.status!=='cancelled' && !sessionLoading;
  const currentRound=t.messages.find(m=>m.turn && m.turn.id===pinned)?.turn || t.desk;
  const refs=record?.sources || (pinned ? currentRound?.sources : (m2Enabled && t.sources.length ? t.sources : (currentRound?.sources?.length ? currentRound.sources : t.sources))) || t.sources;
  const agent=(record?.mode || currentRound?.mode || t.lastMode || mode.value)==='agent';
  const deskSteps=record?.steps || (pinned ? currentRound?.steps : (currentRound?.steps?.length ? currentRound.steps : t.steps)) || t.steps;
  const activityTurns: ResearchTurnActivity[] = (() => {
    if (record) return [];
    const seen = new Map<string, ResearchTurnActivity>();
    let idx = 0;
    for (const msg of t.messages) {
      const round = msg.turn;
      if (!round) continue;
      const key = String(round.turnId || round.id);
      const existing = seen.get(key);
      if (existing) {
        if (!existing.question && msg.role === 'user' && msg.text) existing.question = msg.text;
        if (!existing.turnMeta && (msg.turnMeta || round.turnMeta)) existing.turnMeta = msg.turnMeta || round.turnMeta;
        continue;
      }
      idx += 1;
      seen.set(key, {
        id: round.id,
        turnId: round.turnId,
        roundNumber: round.roundNumber || idx,
        question: round.question || (msg.role === 'user' ? msg.text : ''),
        mode: round.mode,
        status: round.status,
        plan: round.plan || [],
        steps: round.steps || [],
        turnMeta: round.turnMeta || msg.turnMeta,
      });
    }
    return [...seen.values()];
  })();
  const grouped=agent || (record?.mode || currentRound?.mode || mode.value)==='deep';
  const [away,setAway]=useState(false);
  const [deskAway,setDeskAway]=useState(false);
  const deskScroll=useRef<HTMLDivElement>(null);
  const notesScroll=useRef(true);
  const feedProgrammaticScroll=useRef(false);
  const feedLastScrollTop=useRef(0);
  const feedTouchStartY=useRef(0);
  const feedScrollTimer=useRef<number|null>(null);
  const deskProgrammaticScroll=useRef(false);
  const deskLastScrollTop=useRef(0);
  const deskTouchStartY=useRef(0);
  const deskScrollTimer=useRef<number|null>(null);

  const releaseFeedAutoFollow=()=>{
    feedProgrammaticScroll.current=false;
    follow.current=false;
    if(feedScrollTimer.current!==null){
      globalThis.clearTimeout(feedScrollTimer.current);
      feedScrollTimer.current=null;
    }
  };

  const releaseDeskAutoFollow=()=>{
    deskProgrammaticScroll.current=false;
    notesScroll.current=false;
    if(deskScrollTimer.current!==null){
      globalThis.clearTimeout(deskScrollTimer.current);
      deskScrollTimer.current=null;
    }
  };

  const handleFeedScroll=(n:HTMLDivElement)=>{
    trackQuestion(n);
    syncScrollEdgeFade(n);
    const nearBottom=n.scrollHeight-n.scrollTop-n.clientHeight<80;
    if(nearBottom){
      feedProgrammaticScroll.current=false;
      if(feedScrollTimer.current!==null){globalThis.clearTimeout(feedScrollTimer.current);feedScrollTimer.current=null;}
      follow.current=true;
      setAway(false);
    }else if(!feedProgrammaticScroll.current){
      follow.current=false;
      setAway(true);
    }else if(n.scrollTop<feedLastScrollTop.current-2){
      releaseFeedAutoFollow();
      setAway(true);
    }
    feedLastScrollTop.current=n.scrollTop;
  };

  const handleFeedScrollToBottom=()=>{
    const el=feed.current;
    if(!el)return;
    feedProgrammaticScroll.current=true;
    feedLastScrollTop.current=el.scrollTop;
    follow.current=true;
    setAway(false);
    smoothScrollToBottom(el);
    if(feedScrollTimer.current!==null){globalThis.clearTimeout(feedScrollTimer.current);feedScrollTimer.current=null;}
    if(el.scrollHeight-el.scrollTop-el.clientHeight<80){
      feedProgrammaticScroll.current=false;
      syncScrollEdgeFade(el);
      return;
    }
    feedScrollTimer.current=globalThis.setTimeout(()=>{
      feedProgrammaticScroll.current=false;
      feedScrollTimer.current=null;
      if(feed.current)handleFeedScroll(feed.current);
    },1200) as unknown as number;
  };

  const handleMainWheel=(e:React.WheelEvent<HTMLDivElement>)=>{
    const feedEl=feed.current;
    if(!feedEl||e.ctrlKey||!e.deltaY)return;
    if(feedEl.scrollHeight<=feedEl.clientHeight+1)return;
    const target=e.target as HTMLElement|null;
    if(!target||feedEl.contains(target))return;
    let node:HTMLElement|null=target;
    while(node&&node!==e.currentTarget){
      if(
        node.matches?.(
          'dialog, [role="dialog"], [role="menu"], [role="listbox"], .fg-add-menu, .fg-picker-pop, .fg-collab-popover, .fg-compare-win-menu, .fg-compare-search-menu, .fg-ac-list, .fg-quote-popover',
        )
      ) {
        return;
      }
      const oy=globalThis.getComputedStyle?.(node).overflowY;
      if((oy==='auto'||oy==='scroll'||oy==='overlay')&&node.scrollHeight>node.clientHeight+1){
        const canScrollUp=e.deltaY<0&&node.scrollTop>0;
        const canScrollDown=e.deltaY>0&&node.scrollTop+node.clientHeight<node.scrollHeight-1;
        if(canScrollUp||canScrollDown)return;
      }
      node=node.parentElement;
    }
    const dy=e.deltaMode===1?e.deltaY*16:e.deltaMode===2?e.deltaY*feedEl.clientHeight:e.deltaY;
    if(dy<0)releaseFeedAutoFollow();
    feedEl.scrollTop+=dy;
  };

  const handleDeskScroll=(el:HTMLDivElement)=>{
    syncScrollEdgeFade(el);
    const nearBottom=el.scrollHeight-el.clientHeight-el.scrollTop<65;
    if(nearBottom){
      deskProgrammaticScroll.current=false;
      if(deskScrollTimer.current!==null){globalThis.clearTimeout(deskScrollTimer.current);deskScrollTimer.current=null;}
      notesScroll.current=true;
      setDeskAway(false);
    }else if(!deskProgrammaticScroll.current){
      notesScroll.current=false;
      setDeskAway(true);
    }else if(el.scrollTop<deskLastScrollTop.current-2){
      releaseDeskAutoFollow();
      setDeskAway(true);
    }
    deskLastScrollTop.current=el.scrollTop;
  };

  const handleDeskScrollToBottom=()=>{
    const el=deskScroll.current;
    if(!el)return;
    deskProgrammaticScroll.current=true;
    deskLastScrollTop.current=el.scrollTop;
    notesScroll.current=true;
    setDeskAway(false);
    setFocus(0);
    smoothScrollToBottom(el);
    if(deskScrollTimer.current!==null){globalThis.clearTimeout(deskScrollTimer.current);deskScrollTimer.current=null;}
    if(el.scrollHeight-el.clientHeight-el.scrollTop<65){
      deskProgrammaticScroll.current=false;
      syncScrollEdgeFade(el);
      return;
    }
    deskScrollTimer.current=globalThis.setTimeout(()=>{
      deskProgrammaticScroll.current=false;
      deskScrollTimer.current=null;
      if(deskScroll.current)handleDeskScroll(deskScroll.current);
    },1200) as unknown as number;
  };
  const [full,setFull]=useState<{report:ResearchExport;roundId?:number}>();
  const [readerSourcesOpen,setReaderSourcesOpen]=useState(false);
  const [readerActiveSource,setReaderActiveSource]=useState<number | null>(null);
  const [readerLocateToken,setReaderLocateToken]=useState(0);
  const closeFullReader=()=>{
    setFull(undefined);
    setReaderSourcesOpen(false);
    setReaderActiveSource(null);
  };
  const openReaderSource=(n:number)=>{
    setReaderSourcesOpen(true);
    setReaderActiveSource(n);
    setReaderLocateToken((prev)=>prev+1);
  };
  const [downloadReport,setDownloadReport]=useState<ResearchExport>();
  const [downloadTurnId,setDownloadTurnId]=useState<string|undefined>();
  const [saving,setSaving]=useState('');
  const [exportError,setExportError]=useState('');
  const [lightboxImage,setLightboxImage]=useState<{src:string;name:string}|null>(null);
  const [localImagePreviews,setLocalImagePreviews]=useState<Record<string,string>>({});
  const [pendingSentImagePaths,setPendingSentImagePaths]=useState<string[]>([]);
  const [pendingTurnImages,setPendingTurnImages]=useState<Array<{path:string;name:string;src:string}>>([]);
  const [pendingInlineTokens,setPendingInlineTokens]=useState<InlineTokenPayload[]>([]);
  const quoteLocateTimerRef=useRef<number | null>(null);
  useEffect(()=>()=>{if(quoteLocateTimerRef.current!==null)globalThis.clearTimeout(quoteLocateTimerRef.current);},[]);
  useEffect(()=>{
    setLocalImagePreviews({});
    setLightboxImage(null);
    setPendingSentImagePaths([]);
    setPendingTurnImages([]);
  },[p.sessionId]);
  const registerLocalImagePreviews=(files:File[])=>{
    if(typeof FileReader==='undefined' || typeof Blob==='undefined')return;
    for(const file of files){
      if(!isImageAttachment(file.name,file.type))continue;
      if(!(file instanceof Blob))continue;
      const key=file.name || 'image.png';
      try {
        const reader=new FileReader();
        reader.onload=()=>{
          if(typeof reader.result==='string' && /^data:image\/(?:png|jpe?g|webp|gif|bmp|avif);base64,/i.test(reader.result)){
            const dataUrl=reader.result;
            setLocalImagePreviews(prev=>prev[key]===dataUrl ? prev : {...prev,[key]:dataUrl});
          }
        };
        reader.readAsDataURL(file);
      } catch {
        // Ignore synthetic non-Blob test objects
      }
    }
  };
  useEffect(()=>{
    if(!lightboxImage || typeof window==='undefined')return;
    const onKey=(ev:KeyboardEvent)=>{
      if(ev.key==='Escape'){
        ev.preventDefault();
        ev.stopPropagation();
        setLightboxImage(null);
      }
    };
    window.addEventListener('keydown',onKey,true);
    return ()=>window.removeEventListener('keydown',onKey,true);
  },[lightboxImage]);
  const readMode=record?.mode || mode.value;
  const notes:Note[]=record?.notes || currentRound?.notes || t.notes.map((body,i)=>({title:'研究笔记 '+(i+1),body}));
  const sharedDesk=!!t.openReferences;
  const workspaceFiles=record?[]:(t.workspaceFiles || []);
  const inputFiles=record?[]:(t.inputFiles || []);
  const artifactFiles=record?[]:(t.artifactFiles || []);
  const allAuditFiles=[...artifactFiles, ...inputFiles, ...workspaceFiles];
  const activeInputs=inputFiles.filter(f=>f.includedInTurn!==false);
  const hasM2Artifacts=Boolean(requestedPanelFile || refs.length || notes.length || workspaceFiles.length || inputFiles.length || artifactFiles.length || (t.aiNotes?.length) || (t.todoProgress?.items?.length) || (t.aiNoteGroups?.length) || (t.userNotes?.content?.trim()) || (currentRound?.plan?.length) || t.plan.length || grouped || record);
  const deskOpen=!sharedDesk && !home && !hideDesk && !narrow && (m2Enabled ? hasM2Artifacts : !!(refs.length || notes.length || workspaceFiles.length || grouped || record));
  const running=record ? false : t.running || !!pending;
  const currentQuestion=record?.question || pending || t.messages.find(m=>m.role==='user' && m.turn && m.turn.id===pinned)?.text || t.messages.filter(m=>m.role==='user').at(-1)?.text || p.sessionTitle || '研究';
  const fileItems=record?[]:t.files;
  const latest=t.messages.filter(m=>m.role==='user').at(-1);
  const pendingQuestion=running && (!latest || (pending && latest.text!==pending));
  const railTurns:TurnRailItem[]=(()=>{
    if(record)return [];
    const items:TurnRailItem[]=[];
    for(let i=0;i<t.messages.length;i+=1){
      const msg=t.messages[i];
      if(msg.role!=='user' || msg.intermediate || !msg.text)continue;
      let answerText='';
      for(let j=i+1;j<t.messages.length;j+=1){
        const candidate=t.messages[j];
        if(candidate.role==='user' && !candidate.intermediate && candidate.text)break;
        if(candidate.role!=='assistant' || candidate.intermediate || !candidate.text)continue;
        const isCrossReview=
          (candidate.turnKind || candidate.turnMeta?.turnKind || candidate.turn?.turnMeta?.turnKind)==='cross_review' ||
          Boolean(candidate.crossReviewMeta || candidate.turnMeta?.crossReviewMeta);
        if(!isCrossReview || !answerText)answerText=candidate.text;
      }
      if(!answerText && msg.turn?.answer)answerText=msg.turn.answer;
      items.push({
        id:msg.id || `turn-${items.length}`,
        question:stripLegacyCompareText(msg.text),
        answer:answerText || undefined,
      });
    }
    if(pendingQuestion){
      items.push({
        id:`pending-${items.length}`,
        question:stripLegacyCompareText(currentQuestion),
      });
    }
    return items;
  })();
  const [activeQuestion,setActiveQuestion]=useState(0);
  function trackQuestion(el:HTMLDivElement){
    if(railTurns.length<1)return;
    if(railTurns.length===1){setActiveQuestion(0);return;}
    const nodes=el.querySelectorAll<HTMLElement>('.fg-user');
    let index=nodes.length-1;
    if(el.scrollTop+el.clientHeight<el.scrollHeight-1){
      const threshold=el.scrollTop+el.clientHeight*0.15;
      while(index>0 && nodes[index].offsetTop>threshold)index--;
    }
    setActiveQuestion(Math.max(0,index));
  }
  function jumpQuestion(index:number){
    const el=feed.current;
    const target=el?.querySelectorAll<HTMLElement>('.fg-user')[index];
    if(!el || !target)return;
    follow.current=index===railTurns.length-1;
    el.scrollTop=Math.max(0,target.offsetTop-12);
    setActiveQuestion(index);
  }
  const tasks=record ? [] : currentRound?.plan || t.plan;
  const visibleNotes=notes.length+tasks.length;
  const noteReport=record?.answer ?? currentRound?.answer ?? t.report;
  const showWriting=!record && t.running && currentRound===t.desk;
  const taskText=tasks.map(s=>'- ['+(s.status==='completed'?'x':' ')+'] '+s.title).join('\n');
  const showSidebar=(target:string)=>{
    setWorkspace(target);setHideDesk(false);
    if(target==='refs')setM2Tab('sources');
    else if(target==='notes')setM2Tab('notes');
    else if(target==='files')setM2Tab('files');
    else if(target==='activity')setM2Tab('activity');
    if(sharedDesk)t.openReferences?.();
    else if(narrow)setPanel('detail');
  };
  const openWorkspaceFileInPanel=(file:WorkspaceFile)=>{
    showSidebar('files');
    setRequestedPanelFile({file,nonce:Date.now()+Math.random()});
  };
  const openActivityInPanel=(opts?:{turnId?:string;step?:Step;branchId?:string})=>{
    showSidebar('activity');
    setRequestedActivity({turnId:opts?.turnId,step:opts?.step,branchId:opts?.branchId,nonce:Date.now()+Math.random()});
  };
  async function handleExcerptToNotes(payload:{text:string;sourceLabel?:string;sourceId?:string}) {
    if(!t.m2 || !p.sessionId)return;
    await t.m2.excerptToNotes(payload);
    notifyToast('已摘录到我的研究笔记');
  }
  const canSteer = Boolean(t.sessionFamily === 'external_harness' && p.sessionId && (running || t.canStop || p.busy));
  const m3Ref = useRef(t.m3);
  m3Ref.current = t.m3;
  const reopenRef = useRef(t.reopen);
  reopenRef.current = t.reopen;

  // Auto-reconnect & resume live SSE stream when reloading/opening a running external-harness session
  useEffect(() => {
    const sid = p.sessionId;
    if (!sid || t.sessionFamily !== 'external_harness' || !t.running) return;
    const afterSeq = lastEventSeqRef.current.get(sid) || 0;
    const abort = typeof AbortController !== 'undefined' ? new AbortController() : null;
    let activeHandle: { close: () => void; getLastSeq: () => number } | null = null;
    let closed = false;

    const handleEvent = (_eventType: string, payload: Record<string, unknown>, seq: number) => {
      if (seq > 0) {
        const prev = lastEventSeqRef.current.get(sid) || 0;
        if (seq > prev) lastEventSeqRef.current.set(sid, seq);
      }
      if (_eventType === 'steered' && typeof payload.instruction === 'string') {
        notifyToast('已收到纠偏指令，正在续写…');
      }
    };
    const handleDone = (finalEvt?: { lastSeq?: number }) => {
      if (finalEvt?.lastSeq) {
        const prev = lastEventSeqRef.current.get(sid) || 0;
        if (finalEvt.lastSeq > prev) lastEventSeqRef.current.set(sid, finalEvt.lastSeq);
      }
      if (!closed) void reopenRef.current?.();
    };

    if (m3Ref.current?.resumeStream) {
      activeHandle = m3Ref.current.resumeStream({
        afterSeq,
        onEvent: handleEvent,
        onDone: handleDone,
        signal: abort?.signal,
      });
    } else if (typeof globalThis.fetch === 'function') {
      const connectDirect = async (attempt = 0) => {
        if (closed || abort?.signal.aborted) return;
        const seqNow = lastEventSeqRef.current.get(sid) || 0;
        try {
          const res = await globalThis.fetch(
            `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/stream?after_seq=${seqNow}`,
            {
              method: 'GET',
              credentials: 'same-origin',
              headers: { Accept: 'text/event-stream' },
              ...(abort ? { signal: abort.signal } : {}),
            },
          );
          if (!res.ok) return;
          const out = await consumeStreamBody(res, {
            lastSeq: seqNow,
            onEvent: handleEvent,
            signal: abort?.signal,
          });
          if (out.lastSeq > seqNow) lastEventSeqRef.current.set(sid, out.lastSeq);
          if (closed || abort?.signal.aborted) return;
          if (out.terminal) {
            handleDone(out.terminal);
          } else if (attempt < 3) {
            window.setTimeout(() => void connectDirect(attempt + 1), 800 * (attempt + 1));
          }
        } catch {
          if (!closed && !abort?.signal.aborted && attempt < 3) {
            window.setTimeout(() => void connectDirect(attempt + 1), 800 * (attempt + 1));
          }
        }
      };
      void connectDirect(0);
    }

    return () => {
      closed = true;
      abort?.abort();
      activeHandle?.close();
    };
  }, [p.sessionId, t.sessionFamily, t.running]);

  function captureReportSelection(targetEl: HTMLElement | null, turnId?: string) {
    if (!m2Enabled) return;
    const sel = typeof globalThis.getSelection === 'function' ? globalThis.getSelection() : null;
    const text = sel && !sel.isCollapsed ? sel.toString().trim() : '';
    if (text.length < 1) {
      setSelectionBar(null);
      return;
    }
    const anchorEl =
      sel?.anchorNode && sel.anchorNode.nodeType === 1
        ? (sel.anchorNode as HTMLElement)
        : (sel?.anchorNode?.parentElement || targetEl);
    const bodyEl = anchorEl?.closest?.('.fg-body') || targetEl?.closest?.('.fg-assistant')?.querySelector?.('.fg-body');
    if (!bodyEl) {
      setSelectionBar(null);
      return;
    }
    let heading: string | undefined;
    try {
      const headings = Array.from(bodyEl.querySelectorAll('h2, h3, h4'));
      for (const h of headings) {
        if (sel?.anchorNode && typeof h.compareDocumentPosition === 'function') {
          if (h.compareDocumentPosition(sel.anchorNode) & Node.DOCUMENT_POSITION_FOLLOWING) {
            heading = (h.textContent || '').trim();
          }
        } else {
          heading = (h.textContent || '').trim();
        }
      }
    } catch {
      /* ignore */
    }
    let prefix: string | undefined;
    let suffix: string | undefined;
    try {
      const range = sel && sel.rangeCount > 0 ? sel.getRangeAt(0) : null;
      if (range && typeof document !== 'undefined' && typeof document.createRange === 'function') {
        const commonEl =
          range.commonAncestorContainer.nodeType === 1
            ? (range.commonAncestorContainer as HTMLElement)
            : range.commonAncestorContainer.parentElement;
        const blockEl =
          commonEl?.closest?.('p, li, td, th, blockquote, pre, h1, h2, h3, h4, h5, h6') || bodyEl;
        const scopeEl = bodyEl.contains(blockEl) ? blockEl : bodyEl;
        const beforeRange = document.createRange();
        beforeRange.setStart(scopeEl, 0);
        beforeRange.setEnd(range.startContainer, range.startOffset);
        const rawBefore = beforeRange.toString().replace(/\s+/g, ' ').replace(/^\s+/, '');
        if (rawBefore.trim()) {
          const tail = rawBefore.length > 42 ? rawBefore.slice(-42) : rawBefore;
          prefix = `...${tail}`.slice(0, 160);
        }
        const afterRange = document.createRange();
        afterRange.setStart(range.endContainer, range.endOffset);
        afterRange.setEnd(scopeEl, scopeEl.childNodes.length);
        const rawAfter = afterRange.toString().replace(/\s+/g, ' ').replace(/\s+$/, '');
        if (rawAfter.trim()) {
          const head = rawAfter.length > 42 ? rawAfter.slice(0, 42) : rawAfter;
          suffix = `${head}...`.slice(0, 160);
        }
      }
    } catch {
      /* fallback without surrounding context */
    }
    let top = 56;
    let left = 56;
    try {
      const containerRect = mainContainerRef.current?.getBoundingClientRect?.();
      const range = sel && sel.rangeCount > 0 ? sel.getRangeAt(0) : null;
      const rect = range?.getBoundingClientRect?.();
      if (rect && containerRect && (rect.width > 0 || rect.height > 0)) {
        top = Math.max(12, Math.round(rect.top - containerRect.top - 42));
        const maxLeft = Math.max(12, Math.round(containerRect.width - (containerRect.width < 480 ? 256 : 220)));
        left = Math.max(12, Math.min(Math.round(rect.left - containerRect.left + rect.width / 2 - 96), maxLeft));
      }
    } catch {
      /* fallback coords */
    }
    setSelectionBar({
      text: text.slice(0, 8000),
      ...(heading ? { heading } : {}),
      ...(turnId ? { turnId } : {}),
      ...(prefix ? { prefix } : {}),
      ...(suffix ? { suffix } : {}),
      top,
      left,
    });
  }

  function jumpToQuotedTurn(token: InlineTokenPayload) {
    if (token.path) {
      const targetPath = token.path;
      const matched = allAuditFiles.find((f) => f.path === targetPath) || {
        path: targetPath,
        name: targetPath.split('/').pop() || targetPath,
        category: targetPath.startsWith('uploads/') ? 'uploads' : 'artifacts',
        previewUrl: p.sessionId ? resolveFinGPTWorkspaceHref(targetPath, p.sessionId) || '' : '',
      };
      setM2Tab('files');
      setRequestedPanelFile({ file: matched, nonce: Date.now() });
      if (t.openReferences && !p.researchSpaceOpen) {
        t.openReferences();
      } else if (!t.openReferences) {
        setHideDesk(false);
        setWorkspace('refs');
      }
      return;
    }
    const container = feed.current;
    if (!container) return;
    let targetEl: HTMLElement | null = null;
    if (token.turn_id) {
      const candidates = Array.from(container.querySelectorAll<HTMLElement>('[data-assistant-turn-id]'));
      targetEl = candidates.find((el) => el.getAttribute('data-assistant-turn-id') === token.turn_id) || null;
    }
    if (!targetEl && token.text) {
      const needle = token.text.trim().slice(0, 60);
      if (needle) {
        const assistants = Array.from(container.querySelectorAll<HTMLElement>('.fg-assistant'));
        targetEl = assistants.find((el) => (el.textContent || '').includes(needle)) || null;
      }
    }
    if (!targetEl) return;
    try {
      targetEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
    } catch {
      targetEl.scrollIntoView?.();
    }
    if (quoteLocateTimerRef.current !== null) {
      globalThis.clearTimeout(quoteLocateTimerRef.current);
      quoteLocateTimerRef.current = null;
    }
    container.querySelectorAll<HTMLElement>('[data-quote-locate="true"]').forEach((el) => el.removeAttribute('data-quote-locate'));
    targetEl.setAttribute('data-quote-locate', 'true');
    const located = targetEl;
    quoteLocateTimerRef.current = globalThis.setTimeout(() => {
      quoteLocateTimerRef.current = null;
      located.removeAttribute('data-quote-locate');
    }, 1500) as unknown as number;
  }

  async function submitResume(opts?: { harnessId?: string; model?: string; reasoningEffort?: string }) {
    const sid = p.sessionId;
    if (!sid || resuming || running || t.sessionFamily !== 'external_harness') return;
    setResuming(true);
    setProblem('');
    notifyToast(opts?.harnessId ? '正在切换底座并从断点续跑…' : '正在从断点续跑…');
    try {
      const onEvent = (_eventType: string, _payload: Record<string, unknown>, seq: number) => {
        if (seq > 0) {
          const prev = lastEventSeqRef.current.get(sid) || 0;
          if (seq > prev) lastEventSeqRef.current.set(sid, seq);
        }
      };
      const activeSkillIds = serializedComposer.selectedSkills;
      if (m3Ref.current?.resumeTurn) {
        await m3Ref.current.resumeTurn({
          harnessId: opts?.harnessId,
          model: opts?.model,
          reasoningEffort: opts?.reasoningEffort,
          mode: readMode,
          ...(activeSkillIds.length ? { selectedSkills: activeSkillIds } : {}),
          onEvent,
        });
      } else {
        const res = await globalThis.fetch(
          `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/resume`,
          {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              Accept: 'text/event-stream',
              'X-Research-User-Action': '?1',
            },
            body: JSON.stringify({
              ...(opts?.harnessId ? { harness_id: opts.harnessId } : {}),
              ...(opts?.model ? { model: opts.model } : {}),
              ...(opts?.reasoningEffort ? { reasoning_effort: opts.reasoningEffort } : {}),
              ...(readMode ? { mode: readMode } : {}),
              ...(activeSkillIds.length ? { selected_skills: activeSkillIds } : {}),
            }),
          },
        );
        if (!res.ok) {
          let errMsg = `断点续跑请求失败（HTTP ${res.status}）`;
          try {
            const payload = await res.json();
            if (typeof payload?.detail === 'string') errMsg = payload.detail;
            else if (typeof payload?.message === 'string') errMsg = payload.message;
          } catch { /* ignore */ }
          throw new Error(errMsg);
        }
        const out = await consumeStreamBody(res, { lastSeq: 0, onEvent });
        if (out.lastSeq > (lastEventSeqRef.current.get(sid) || 0)) {
          lastEventSeqRef.current.set(sid, out.lastSeq);
        }
      }
      await reopenRef.current?.();
    } catch (err) {
      failed(err);
    } finally {
      setResuming(false);
    }
  }

  async function submitCrossReview(payload: FinGPTCrossReviewSubmitPayload) {
    const sid = p.sessionId;
    if (!sid || crossReviewing || running || t.sessionFamily !== 'external_harness') return;
    setCrossReviewing(true);
    setCrossReviewError('');
    setProblem('');
    try {
      const onEvent = (_eventType: string, _payload: Record<string, unknown>, seq: number) => {
        if (seq > 0) {
          const prev = lastEventSeqRef.current.get(sid) || 0;
          if (seq > prev) lastEventSeqRef.current.set(sid, seq);
        }
      };
      setCrossReviewTarget(null);
      notifyToast('已发起独立交叉复核…');
      if (m3Ref.current?.startCrossReviewStream) {
        await m3Ref.current.startCrossReviewStream({
          targetTurnId: payload.targetTurnId,
          reviewerHarnessId: payload.reviewerHarnessId,
          reviewerModel: payload.reviewerModel,
          reviewerReasoningEffort: payload.reviewerReasoningEffort,
          perspective: payload.perspective,
          instructions: payload.instructions,
          onEvent,
        });
      } else {
        const res = await globalThis.fetch(
          `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/cross-review`,
          {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              Accept: 'text/event-stream',
              'X-Research-User-Action': '?1',
            },
            body: JSON.stringify({
              reviewer_harness_id: payload.reviewerHarnessId,
              perspective: payload.perspective,
              ...(payload.targetTurnId ? { target_turn_id: payload.targetTurnId } : {}),
              ...(payload.reviewerModel ? { reviewer_model: payload.reviewerModel } : {}),
              ...(payload.reviewerReasoningEffort ? { reviewer_reasoning_effort: payload.reviewerReasoningEffort } : {}),
              ...(payload.instructions ? { instructions: payload.instructions } : {}),
            }),
          },
        );
        if (!res.ok) {
          let errMsg = `交叉复核请求失败（HTTP ${res.status}）`;
          try {
            const errPayload = await res.json();
            if (typeof errPayload?.detail === 'string') errMsg = errPayload.detail;
            else if (typeof errPayload?.message === 'string') errMsg = errPayload.message;
          } catch { /* ignore */ }
          throw new Error(errMsg);
        }
        const out = await consumeStreamBody(res, { lastSeq: 0, onEvent });
        if (out.lastSeq > (lastEventSeqRef.current.get(sid) || 0)) {
          lastEventSeqRef.current.set(sid, out.lastSeq);
        }
      }
      await reopenRef.current?.();
      notifyToast('独立交叉复核已完成');
    } catch (err) {
      const msg = errorText(err);
      setCrossReviewError(msg);
      failed(err);
    } finally {
      setCrossReviewing(false);
    }
  }

  async function submitRerunBranch(payload: {
    branchId: string;
    turnId?: string;
    instruction?: string;
    refreshSynthesis?: boolean;
  }) {
    const sid = p.sessionId;
    if (!sid || running || crossReviewing || rerunningBranchId || t.sessionFamily !== 'external_harness') return;
    setRerunningBranchId(payload.branchId);
    setProblem('');
    let terminalStatus = '';
    let streamError = '';
    try {
      const onEvent = (eventType: string, evPayload: Record<string, unknown>, seq: number) => {
        if (seq > 0) {
          const prev = lastEventSeqRef.current.get(sid) || 0;
          if (seq > prev) lastEventSeqRef.current.set(sid, seq);
        }
        if (eventType === 'error' || eventType === 'collab_branch_failed') {
          const msg =
            typeof evPayload?.message === 'string'
              ? evPayload.message
              : typeof evPayload?.error === 'string'
                ? evPayload.error
                : '';
          if (msg) streamError = msg;
          terminalStatus = 'failed';
        } else if (eventType === 'done' || eventType === 'turn_end' || eventType === 'cancelled') {
          const st =
            typeof evPayload?.status === 'string'
              ? evPayload.status.toLowerCase()
              : eventType === 'cancelled'
                ? 'cancelled'
                : '';
          if (st) terminalStatus = st;
          if (typeof evPayload?.error === 'string' && evPayload.error) {
            streamError = evPayload.error;
          }
        }
      };
      notifyToast(payload.refreshSynthesis === false ? '已开始重跑本章…' : '已开始重跑本章并将在完成后刷新终稿…');
      if (m3Ref.current?.rerunBranch) {
        const res = await m3Ref.current.rerunBranch(payload.branchId, {
          turnId: payload.turnId,
          instruction: payload.instruction,
          refreshSynthesis: payload.refreshSynthesis,
          onEvent,
        });
        if (!terminalStatus && res?.status) {
          terminalStatus = String(res.status).toLowerCase();
        }
      } else {
        const res = await globalThis.fetch(
          `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/branches/${encodeURIComponent(payload.branchId)}/rerun`,
          {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              Accept: 'text/event-stream',
              'X-Research-User-Action': '?1',
            },
            body: JSON.stringify({
              ...(payload.turnId ? { turn_id: payload.turnId } : {}),
              ...(payload.instruction ? { instruction: payload.instruction } : {}),
              refresh_synthesis: payload.refreshSynthesis !== false,
            }),
          },
        );
        if (!res.ok) {
          let errMsg = `单章重跑请求失败（HTTP ${res.status}）`;
          try {
            const errPayload = await res.json();
            if (typeof errPayload?.error?.message === 'string') errMsg = errPayload.error.message;
            else if (typeof errPayload?.detail === 'string') errMsg = errPayload.detail;
            else if (typeof errPayload?.message === 'string') errMsg = errPayload.message;
          } catch { /* ignore */ }
          throw new Error(errMsg);
        }
        const out = await consumeStreamBody(res, { lastSeq: 0, onEvent });
        if (out.lastSeq > (lastEventSeqRef.current.get(sid) || 0)) {
          lastEventSeqRef.current.set(sid, out.lastSeq);
        }
      }
      await reopenRef.current?.();
      if (terminalStatus === 'failed' || terminalStatus === 'error' || streamError) {
        const errMsg = streamError || '单章重跑失败';
        setProblem(errMsg);
        notifyToast(errMsg, { tone: 'error' });
      } else if (terminalStatus === 'stopped' || terminalStatus === 'cancelled') {
        notifyToast('已停止单章重跑');
      } else {
        notifyToast(payload.refreshSynthesis === false ? '单章重跑已完成' : '单章重跑与终稿刷新已完成');
      }
    } catch (err) {
      failed(err);
    } finally {
      setRerunningBranchId('');
    }
  }

  async function submitSteer(instructionText?: string, overrideSegments?: ComposerSegment[]): Promise<boolean> {
    const fromQueued = overrideSegments !== undefined;
    const sourceSegments = fromQueued ? overrideSegments : composerSegments;
    const sourceSerialized = fromQueued ? serializeComposerSegments(sourceSegments) : serializedComposer;
    const prevFocusList = sourceSerialized.focusSelections;
    const steerImageFiles = fromQueued ? [] : composerImageInputs;
    const steerImageAtts = fromQueued ? [] : imageAttachments;
    const clean =
      (instructionText ?? (sourceSerialized.prompt || draft)).trim() ||
      (prevFocusList.length > 0 ? synthesizePromptFromQuotes(prevFocusList) : '') ||
      (steerImageFiles.length > 0 || steerImageAtts.length > 0 ? '请结合新上传的图片调整当前研究。' : '');
    const sid = p.sessionId;
    if (!canSteer || !clean || steering || !sid) return false;
    const invalidErr = findInvalidAsOfError(sourceSegments);
    if (invalidErr) {
      setAsOfError(invalidErr);
      return false;
    }
    setSteering(true);
    setProblem('');
    setAsOfError('');
    const prevSegments = composerSegments;
    const prevFocus = prevFocusList[0] || null;
    const steerImageTokens: InlineTokenPayload[] = [
      ...steerImageFiles.map((f) => ({
        kind: 'file' as const,
        id: f.path,
        path: f.path,
        label: f.title || f.name,
        source_type: 'image_attachment',
      })),
      ...steerImageAtts.map((a) => ({
        kind: 'file' as const,
        id: a.id,
        path: a.id,
        label: a.name,
        source_type: 'image_attachment',
      })),
    ];
    const combinedInlineTokens = [...steerImageTokens, ...sourceSerialized.inlineTokens];
    const prevInlineTokens = combinedInlineTokens.length ? combinedInlineTokens : undefined;
    const prevPendingImages = [
      ...steerImageFiles.map((f) => ({
        path: f.path,
        name: f.title || f.name,
        src: safeImagePreviewSrc(
          localImagePreviews[f.name] ||
            f.previewUrl ||
            resolveFinGPTWorkspaceHref(f.path, sid) ||
            '',
        ),
      })),
      ...steerImageAtts.map((a) => ({
        path: a.id,
        name: a.name,
        src: safeImagePreviewSrc(localImagePreviews[a.name] || ''),
      })),
    ];
    setPendingSteer({
      text: clean,
      tokens: prevInlineTokens,
      images: prevPendingImages.length ? prevPendingImages : undefined,
      status: 'pending',
    });
    if (steerImageFiles.length) {
      const sentPaths = steerImageFiles.map((f) => f.path);
      setPendingSentImagePaths((prev) => Array.from(new Set([...prev, ...sentPaths])));
    }
    if (!fromQueued) {
      setComposerSegments([]);
      syncDraftToHost('');
    }
    try {
      const onEvent = (eventType: string, _payload: Record<string, unknown>, seq: number) => {
        if (seq > 0) {
          const prev = lastEventSeqRef.current.get(sid) || 0;
          if (seq > prev) lastEventSeqRef.current.set(sid, seq);
        }
        if (
          eventType === 'steered' ||
          eventType === 'turn_started' ||
          eventType === 'thinking' ||
          eventType === 'step' ||
          eventType === 'tool_call' ||
          eventType === 'token' ||
          eventType === 'done'
        ) {
          setPendingSteer((cur) => (cur && cur.status === 'pending' ? { ...cur, status: 'read' } : cur));
        }
      };
      const activeSkillIds = sourceSerialized.selectedSkills;
      const effectiveAsOf = sourceSerialized.asOfDate || p.researchAsOf || undefined;
      const activePicker = p.harnessPickerData?.active;
      const activeHarnessId = activePicker?.harnessId || undefined;
      const activeModelId = activePicker?.modelId || undefined;
      const activeReasoning = activePicker?.reasoningEffort || undefined;
      if (m3Ref.current?.steerTurn) {
        await m3Ref.current.steerTurn({
          instruction: clean,
          mode: deepResearch ? 'agent' : 'quick',
          ...(activeHarnessId ? { harnessId: activeHarnessId } : {}),
          ...(activeModelId ? { model: activeModelId } : {}),
          ...(activeReasoning ? { reasoningEffort: activeReasoning } : {}),
          asOf: effectiveAsOf,
          ...(activeSkillIds.length ? { selectedSkills: activeSkillIds } : {}),
          ...(prevFocus ? { focusSelection: prevFocus } : {}),
          ...(prevFocusList.length ? { focusSelections: prevFocusList } : {}),
          ...(prevInlineTokens ? { inlineTokens: prevInlineTokens } : {}),
          onEvent,
        });
      } else {
        const res = await globalThis.fetch(
          `/api/research/fingpt-harness/sessions/${encodeURIComponent(sid)}/steer`,
          {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              Accept: 'text/event-stream',
              'X-Research-User-Action': '?1',
            },
            body: JSON.stringify({
              instruction: clean,
              mode: deepResearch ? 'agent' : 'quick',
              ...(activeHarnessId ? { harness_id: activeHarnessId } : {}),
              ...(activeModelId ? { model: activeModelId } : {}),
              ...(activeReasoning ? { reasoning_effort: activeReasoning } : {}),
              ...(effectiveAsOf ? { as_of: effectiveAsOf } : {}),
              ...(activeSkillIds.length ? { selected_skills: activeSkillIds } : {}),
              ...(prevFocus
                ? {
                    focus_selection: {
                      text: prevFocus.text,
                      ...(prevFocus.note ? { note: prevFocus.note } : {}),
                      ...(prevFocus.heading ? { heading: prevFocus.heading } : {}),
                      ...(prevFocus.turnId ? { turn_id: prevFocus.turnId } : {}),
                    },
                  }
                : {}),
              ...(prevFocusList.length
                ? {
                    focus_selections: prevFocusList.map((fc) => ({
                      text: fc.text,
                      ...(fc.note ? { note: fc.note } : {}),
                      ...(fc.heading ? { heading: fc.heading } : {}),
                      ...(fc.turnId ? { turn_id: fc.turnId } : {}),
                    })),
                  }
                : {}),
              ...(prevInlineTokens ? { inline_tokens: prevInlineTokens } : {}),
            }),
          },
        );
        if (!res.ok) {
          let errMsg = `纠偏请求失败（HTTP ${res.status}）`;
          try {
            const payload = await res.json();
            if (typeof payload?.detail === 'string') errMsg = payload.detail;
            else if (typeof payload?.message === 'string') errMsg = payload.message;
          } catch { /* ignore */ }
          throw new Error(errMsg);
        }
        const out = await consumeStreamBody(res, { lastSeq: 0, onEvent });
        if (out.lastSeq > (lastEventSeqRef.current.get(sid) || 0)) {
          lastEventSeqRef.current.set(sid, out.lastSeq);
        }
      }
      await reopenRef.current?.();
      return true;
    } catch (err) {
      setPendingSteer(null);
      if (steerImageFiles.length) {
        const sentSet = new Set(steerImageFiles.map((f) => f.path));
        setPendingSentImagePaths((prev) => prev.filter((item) => !sentSet.has(item)));
      }
      if (!fromQueued) {
        setComposerSegments(prevSegments);
        syncDraftToHost(serializeComposerSegments(prevSegments).plainText);
      }
      failed(err);
      return false;
    } finally {
      setSteering(false);
      setPendingSteer(null);
    }
  }
  const enabled=!pending && !p.busy && !t.running && !p.loading && !loading;
  const modelValue=local?'local':p.model;
  const modelGroups=new Map<string,typeof p.modelOptions>();
  for(const option of p.modelOptions){
    const group=option.group || '';
    if(!modelGroups.has(group))modelGroups.set(group,[]);
    modelGroups.get(group)?.push(option);
  }

  const openExport=(report:ResearchExport,turnId?:string)=>{setExportError('');setDownloadTurnId(turnId);setDownloadReport(report);};
  const [promotingReport,setPromotingReport]=useState(false);

  async function promoteToReportStudio(report:ResearchExport,turnId?:string){
    if(promotingReport)return;
    const body=(report.markdown || '').trim();
    if(!body){notifyToast('当前回答暂无可转为报告的正文内容',{tone:'warning'});return;}
    setPromotingReport(true);
    try{
      const title=reportTitle(report);
      const sourceRunId=p.sessionId || turnId || `fingpt-${Date.now()}`;
      const fingerprintSeed=`${sourceRunId}:${turnId || 'latest'}:${body.length}:${body.slice(0,80)}`;
      let h=2166136261;
      for(let idx=0;idx<fingerprintSeed.length;idx+=1){h^=fingerprintSeed.charCodeAt(idx);h=Math.imul(h,16777619);}
      const requestId=`fingpt-promote-${(h>>>0).toString(16)}`;

      const seenAttach=new Set<string>();
      const attachments=allAuditFiles
        .filter(f=>{
          const lower=(f.name || f.path || '').toLowerCase();
          return Boolean(f.path) && (lower.endsWith('.chart.json') || lower.endsWith('.xlsx'));
        })
        .filter(f=>{
          const key=f.path || f.name;
          if(seenAttach.has(key))return false;
          seenAttach.add(key);
          return true;
        })
        .slice(0,16)
        .map(f=>({
          filename:f.name || f.path.split('/').pop() || 'artifact',
          kind:/\.chart\.json$/i.test(f.name || f.path) ? 'chart_json' : 'excel',
          source_rel_path:f.path,
          title:f.title || f.name,
        }));

      const citations=(report.sources || []).slice(0,48).map((rawSrc,idx)=>{
        const s=rawSrc as Source & {sourceKind?:string;accessedAt?:string;datasetId?:string};
        return {
          source_kind:s.sourceKind==='datahub' ? 'observation' : 'fingpt_session',
          source_id:String(s.id || `S${idx+1}`),
          source_version:String(s.asof || turnId || 'v1'),
          source_label:String(s.title || s.provider || `来源 ${idx+1}`).slice(0,200),
          captured_at:String(s.asof || s.accessedAt || ''),
          target_kind:'report_level' as const,
        };
      });

      const evidence_refs=(report.sources || []).slice(0,48).map((rawSrc,idx)=>{
        const s=rawSrc as Source & {sourceKind?:string;accessedAt?:string;datasetId?:string};
        const isDatahub=s.sourceKind==='datahub';
        return {
          evidence_id:String(s.id || `ev_${idx+1}`),
          origin_kind:isDatahub ? 'datahub_capture' : 'dossier_attachment',
          source_kind:isDatahub ? 'datahub' : 'fingpt_session',
          source_ref:String(s.url || s.datasetId || s.id || ''),
          capture_ref:isDatahub ? String(s.datasetId || `capture:${s.id || idx+1}`) : '',
          as_of:String(s.asof || ''),
          label:String(s.title || s.provider || '').slice(0,200),
          as_knowledge_original:false,
        };
      });

      const headers:Record<string,string>={
        'Content-Type':'application/json',
        Accept:'application/json',
        'X-Research-User-Action':'?1',
        'Idempotency-Key':requestId,
      };
      const pageUser=(globalThis as {__RWB_USER_ID__?:string}).__RWB_USER_ID__;
      if(pageUser)headers['X-RWB-Page-User']=pageUser;

      const resp=await fetch('/api/research/report-runs/handoffs/drafts',{
        method:'POST',
        credentials:'same-origin',
        headers,
        body:JSON.stringify({
          source_kind:'fingpt_session',
          source_run_id:sourceRunId,
          source_version:turnId || 'v1',
          source_title:title,
          source_route:p.sessionId ? `#/fingpt?session=${encodeURIComponent(p.sessionId)}` : '#/fingpt',
          request_id:requestId,
          title,
          summary:body.slice(0,360),
          markdown:body,
          data_as_of:t.mountedCapabilities?.asOf || '',
          citations,
          evidence_refs,
          attachments,
          auto_attach_session_artifacts:Boolean(p.sessionId),
        }),
      });
      if(!resp.ok){
        const rawErr=await resp.json().catch(()=>null);
        const errBody=(rawErr && typeof rawErr==='object' ? rawErr : {}) as {error?:string | {code?:string;message?:string};message?:string;detail?:string};
        const errCode=typeof errBody.error==='string' ? errBody.error : (errBody.error?.code || (typeof errBody.detail==='string' ? errBody.detail : ''));
        const errMsg=typeof errBody.error==='object' && errBody.error?.message ? errBody.error.message : (errBody.message || (typeof errBody.detail==='string' ? errBody.detail : ''));
        const friendly=
          errCode==='primary_administrator_required'
            ? '仅主账号管理员可执行「转为报告」操作'
            : errCode==='explicit_user_action_required'
              ? '需要明确用户操作确认后才能转为报告'
              : errCode==='handoff_identity_required'
                ? '当前会话缺少主账号身份上下文，请刷新页面后重试'
                : errMsg || `转为报告失败（HTTP ${resp.status}）`;
        throw new Error(friendly);
      }
      const saved=await resp.json() as {
        workflow_id?:string;
        run_id?:string;
        draft_id?:string;
        studio_url?:string;
        editor_url?:string;
        attached_artifacts?:Array<{filename?:string}>;
      };
      const wfId=String(saved.workflow_id || '');
      const runId=String(saved.run_id || saved.draft_id || '');
      const targetRoute=
        saved.studio_url ||
        (wfId && runId
          ? `#/reports/${encodeURIComponent(wfId)}?tab=production&view=edit&run=${encodeURIComponent(runId)}`
          : saved.editor_url || '#/reports');
      const attCount=(saved.attached_artifacts || []).length;
      notifyToast(
        attCount > 0
          ? `已一键转为报告草稿（保留 ${attCount} 份图表/Excel 附件），正在进入报告工作室`
          : '已一键转为报告草稿，正在进入报告工作室',
        {tone:'success'},
      );
      setFull(undefined);
      if(typeof window!=='undefined' && targetRoute){
        window.location.hash=targetRoute;
      }
    }catch(err){
      t.log('fingpt_promote_report_failed');
      notifyToast(errorText(err),{tone:'error'});
    }finally{
      setPromotingReport(false);
    }
  }
  async function saveReport(format:string){
    if(!downloadReport || saving)return;
    setSaving(format);setExportError('');
    const report=downloadReport;
    const file=exportName(report);
    try{
      if(format==='pdf')printReport(report);
      else if(format==='png')downloadBlob(await exportImage(report),file+'.png');
      else if(format==='docx')downloadBlob(wordDocument(report),file+'.docx');
      else downloadBlob(new Blob([reportWithSources(report)],{type:'text/markdown;charset=utf-8'}),file+'.md');
      setDownloadReport(undefined);
    }catch(error){t.log('report_export_failed');setExportError(errorText(error));}
    finally{setSaving('');}
  }
  const openPanel=(name:string)=>{setPanel(name);setProblem('');setFocus(0);};
  function dismiss() {
    request.current?.abort();request.current=null;setLoading(false);setPanel('');
    if(!record?.local)setOutput(undefined);
    setProblem('');setFocus(0);
  }
  const failed=(err:unknown)=>{t.log('action_failed');setProblem(errorText(err));};
  async function run(action:()=>void|Promise<void>){
    try {setProblem('');await action();} catch(err){failed(err);}
  }
  function fill(text:string,append=false) {
    const next=append && draft.trim() && draft.trim()!==text ? draft.trim()+'\n\n'+text : text;
    setPlainDraft(next);syncDraftToHost(next);
    requestAnimationFrame(()=>{composerRef.current?.focus();});
  }
  function startNew(){
    setPinned(undefined);setLocal(false);setAsOfError('');setPlanMode(false);setCompareMode(false);
    dismiss();setRecord(undefined);setPending('');setSide(false);
    void run(async()=>{await t.reset();lastSyncedDraftRef.current='';setComposerSegments([]);});
  }
  useEffect(()=>{
    const media=window.matchMedia('(max-width: 74rem)');
    const update=()=>{setNarrow(media.matches);if(!media.matches)setPanel(current=>current==='detail'?'':current);};
    media.addEventListener('change',update);
    return ()=>media.removeEventListener('change',update);
  },[]);
  useEffect(()=>{
    const closeMenu=()=>addMenu.current?.hidePopover?.();
    window.addEventListener('resize',closeMenu);
    return ()=>window.removeEventListener('resize',closeMenu);
  },[]);
  useLayoutEffect(()=>{
    const sessionChanged=p.sessionId!==lastDraftSessionIdRef.current;
    if(!sessionChanged && p.draft===lastSyncedDraftRef.current)return;
    lastDraftSessionIdRef.current=p.sessionId;
    const cleanText=p.draft && p.draft.trim() ? p.draft : '';
    setPlainDraft(cleanText);
    lastSyncedDraftRef.current=p.draft;
    if(p.draft && !cleanText){
      lastSyncedDraftRef.current='';
      t.setDraft('');
    }
  },[p.draft,p.sessionId]);
  function applyPrefill(prompt:string,replace=false) {
    const result=t.prefill(prompt,replace);
    if(result!=='applied'){setPrefill(prompt);return;}
    setPrefill('');setPinned(undefined);setLocal(false);setRecord(undefined);
    setPlainDraft(prompt);
    requestAnimationFrame(()=>{composerRef.current?.focus();});
  }
  const lastInboundHashRef = useRef('');
  useEffect(()=>{
    if(p.sessionId){setPrefill('');return;}
    const consumePrefill=()=>{
      const queued=takePrompt(p.accountNamespace);
      if(queued){
        if(enabled)applyPrefill(queued);
        else setPrefill(queued);
        return;
      }
      const currentHash = typeof window !== 'undefined' ? window.location?.hash || '' : '';
      if (!currentHash || currentHash === lastInboundHashRef.current) return;
      const inbound = parseInboundFinGPTParams(currentHash);
      const inboundText = inbound.prompt || (inbound.symbol ? `请分析 ${inbound.symbol} 的最新基本面、估值分位与核心催化/风险` : '');
      if (inboundText) {
        lastInboundHashRef.current = currentHash;
        if (enabled) applyPrefill(inboundText);
        else setPrefill(inboundText);
      }
    };
    consumePrefill();
    window.addEventListener('rwb:fingpt-prefill',consumePrefill);
    window.addEventListener('hashchange',consumePrefill);
    return ()=>{
      window.removeEventListener('rwb:fingpt-prefill',consumePrefill);
      window.removeEventListener('hashchange',consumePrefill);
    };
  },[p.sessionId,p.accountNamespace,enabled]);
  useLayoutEffect(()=>{
    const container=terminal.current?.parentElement;
    const dock=document.querySelector('.rwb-icon-dock');
    if(!container || !dock)return;
    function resize() {
      if(!container || !dock)return;
      const inset=Math.max(0,dock.getBoundingClientRect().right-container.getBoundingClientRect().left);
      container.style.setProperty('--fg-dock-inset',inset+'px');
    }
    resize();
    const observer=new ResizeObserver(resize);
    observer.observe(dock);observer.observe(container);
    return ()=>{observer.disconnect();container.style.removeProperty('--fg-dock-inset');};
  },[]);
  useEffect(()=>{follow.current=true;setFull(undefined);setDownloadReport(undefined);setRecord(undefined);setPinned(undefined);setHideDesk(false);setWorkspace('refs');setM2Tab('sources');setSide(false);setQuoteEditor(null);setSelectionBar(null);setPendingSteer(null);setCollabPickerOpen(false);setCollabModelMenuId('');setCrossReviewTarget(null);setCrossReviewError('');dismiss();return ()=>request.current?.abort();},[p.sessionId]);
  useEffect(()=>{
    if(!p.requestedResearchTab)return;
    if(p.requestedResearchTab.tab==='activity' && p.requestedResearchTab.branchId){
      openActivityInPanel({turnId:p.requestedResearchTab.turnId,branchId:p.requestedResearchTab.branchId});
      return;
    }
    setM2Tab(p.requestedResearchTab.tab);
    setHideDesk(false);
    setFocus(0);
  },[p.requestedResearchTab]);
  useLayoutEffect(()=>{
    const el=feed.current;
    if(!el)return;
    if(follow.current && !feedProgrammaticScroll.current)el.scrollTop=el.scrollHeight;
    trackQuestion(el);
    syncScrollEdgeFade(el);
  },[p.messages,t.steps.length,t.desk?.answer.length,record,railTurns.length]);
  useLayoutEffect(()=>{
    const el=feed.current;
    if(!el)return;
    syncScrollEdgeFade(el);
    if(typeof ResizeObserver==='undefined')return;
    const observer=new ResizeObserver(()=>{
      if(follow.current && !feedProgrammaticScroll.current)el.scrollTop=el.scrollHeight;
      syncScrollEdgeFade(el);
    });
    observer.observe(el);
    return ()=>observer.disconnect();
  },[home]);
  useLayoutEffect(()=>{
    const el=deskScroll.current;
    if(!el)return;
    if(notesScroll.current && !deskProgrammaticScroll.current && !focus && running)el.scrollTop=el.scrollHeight;
    syncScrollEdgeFade(el);
  },[refs.length,notes.length,running,workspace,focus]);
  const focusClearTimerRef=useRef<number | null>(null);
  useEffect(()=>()=>{
    if(feedScrollTimer.current!==null)globalThis.clearTimeout(feedScrollTimer.current);
    if(deskScrollTimer.current!==null)globalThis.clearTimeout(deskScrollTimer.current);
    if(focusClearTimerRef.current!==null)globalThis.clearTimeout(focusClearTimerRef.current);
  },[]);
  useEffect(()=>{
    if(!focus || m2Enabled)return;
    const frame=requestAnimationFrame(()=>{
      const node=document.getElementById('fg-source-'+focus);
      node?.scrollIntoView({behavior:'smooth',block:'center'});
    });return ()=>cancelAnimationFrame(frame);
  },[focus,m2Enabled,panel,workspace,hideDesk,pinned,p.referenceHost,m2Tab]);
  function source(n:number,turnId?:number){
    if(!m2Enabled)setPinned(turnId);
    showSidebar('refs');
    if(focusClearTimerRef.current!==null){
      globalThis.clearTimeout(focusClearTimerRef.current);
      focusClearTimerRef.current=null;
    }
    if(focus===n){
      setFocus(0);
      requestAnimationFrame(()=>setFocus(n));
    }else{
      setFocus(n);
    }
    const timer = globalThis.setTimeout(()=>{
      focusClearTimerRef.current=null;
      if(typeof window==='undefined' || typeof document==='undefined')return;
      setFocus(0);
    },2400);
    if(typeof timer==='object' && timer && 'unref' in timer && typeof (timer as {unref?:()=>void}).unref==='function'){
      (timer as {unref:()=>void}).unref();
    }
    focusClearTimerRef.current=timer as unknown as number;
  }
  async function fetchFor(name:string,task:(signal:AbortSignal)=>Promise<void>){
    request.current?.abort();
    const abort=new AbortController();request.current=abort;setLoading(true);openPanel(name);
    try {await task(abort.signal);} catch(err){if(!abort.signal.aborted)failed(err);}
    finally{if(request.current===abort)setLoading(false);}
  }
  function saveQuoteEditor(sendImmediately = false){
    if(!quoteEditor)return;
    const cleanNote=quoteEditor.note.trim();
    let nextSegs:ComposerSegment[];
    if(quoteEditor.mode==='edit'){
      nextSegs=normalizeSegments(
        composerSegments.map(seg=>
          seg.kind==='quote' && seg.id===quoteEditor.quoteId
            ? {
                ...seg,
                note: cleanNote || undefined,
                label: (cleanNote || seg.text || '').slice(0,80),
              }
            : seg,
        ),
      );
      setComposerSegments(nextSegs);
      syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
    }else{
      const tokenId=`q-${Date.now().toString(36)}-${Math.random().toString(36).slice(2,6)}`;
      const quoteToken:InlineTokenPayload={
        kind:'quote',
        id:tokenId,
        text:quoteEditor.text.slice(0,8000),
        label:(cleanNote || quoteEditor.text).slice(0,80),
        ...(cleanNote?{note:cleanNote.slice(0,2000)}:{}),
        ...(quoteEditor.heading?{heading:quoteEditor.heading.slice(0,240)}:{}),
        ...(quoteEditor.turnId?{turn_id:quoteEditor.turnId.slice(0,120)}:{}),
        ...(quoteEditor.prefix?{prefix:quoteEditor.prefix.slice(0,160)}:{}),
        ...(quoteEditor.suffix?{suffix:quoteEditor.suffix.slice(0,160)}:{}),
      };
      nextSegs=normalizeSegments([...composerSegments, quoteToken, {kind:'text',text:' '}]);
      if(!sendImmediately && composerRef.current){
        composerRef.current.insertToken(quoteToken);
      }else{
        setComposerSegments(nextSegs);
        syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
      }
    }
    setQuoteEditor(null);
    if(sendImmediately && enabled && !local){
      submit(undefined, nextSegs);
    }else{
      requestAnimationFrame(()=>composerRef.current?.focus());
    }
  }
  function handleQuoteFromFile(payload: FileQuotePayload) {
    const cleanNote = (payload.note || '').trim();
    const tokenId = `q-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
    const quoteToken: InlineTokenPayload = {
      kind: 'quote',
      id: tokenId,
      text: payload.text.slice(0, 8000),
      label: (cleanNote || payload.heading || payload.text).slice(0, 80),
      ...(cleanNote ? { note: cleanNote.slice(0, 2000) } : {}),
      ...(payload.heading ? { heading: payload.heading.slice(0, 240) } : {}),
      ...(payload.path ? { path: payload.path.slice(0, 500) } : {}),
      ...(payload.prefix ? { prefix: payload.prefix.slice(0, 160) } : {}),
      ...(payload.suffix ? { suffix: payload.suffix.slice(0, 160) } : {}),
    };
    const nextSegs = normalizeSegments([...composerSegments, quoteToken, { kind: 'text', text: ' ' }]);
    if (payload.sendImmediately && enabled && !local) {
      setComposerSegments(nextSegs);
      syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
      const maxBtn = document.querySelector<HTMLButtonElement>('.context-panel[data-wide="true"] [data-space-maximize="true"]');
      if (maxBtn) maxBtn.click();
      submit(undefined, nextSegs);
      return;
    }
    if (composerRef.current) {
      composerRef.current.insertToken(quoteToken);
    } else {
      setComposerSegments(nextSegs);
      syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
    }
    notifyToast(`已引用至输入框（${payload.heading}）`);
  }
  function submit(
    overrideQuestion?: string,
    overrideSegments?: ComposerSegment[],
    submitOpts?: { preserveComposer?: boolean },
  ) {
    const preserveComposer = Boolean(submitOpts?.preserveComposer);
    const currentSegs =
      overrideQuestion !== undefined
        ? [{kind:'text' as const,text:overrideQuestion}]
        : (overrideSegments !== undefined ? overrideSegments : composerSegments);
    const serialized = serializeComposerSegments(currentSegs);
    const activeQuotes = serialized.focusSelections;
    const trimmedPrompt = (overrideQuestion !== undefined ? overrideQuestion : serialized.prompt).trim();
    const rawQuestion =
      trimmedPrompt ||
      (overrideQuestion === undefined && activeQuotes.length > 0 ? synthesizePromptFromQuotes(activeQuotes) : '') ||
      (overrideQuestion === undefined && !preserveComposer && hasUploadedImages ? '请分析已上传的图片。' : '');
    const useCompareWorkflow = overrideQuestion === undefined && !preserveComposer && compareMode;
    const mergedReferencedTickers: ReferencedTickerPayload[] = (() => {
      const base = useCompareWorkflow ? [...compareTickers, ...serialized.referencedTickers] : serialized.referencedTickers;
      const seen = new Set<string>();
      const out: ReferencedTickerPayload[] = [];
      for (const item of base) {
        const key = String(item.symbol || '').trim().toUpperCase();
        if (!key || seen.has(key)) continue;
        seen.add(key);
        out.push(item);
      }
      return out;
    })();
    const hasProseText = overrideQuestion !== undefined
      ? Boolean(overrideQuestion.trim())
      : serialized.plainText.trim().length > 0;
    let baseQuestion = rawQuestion;
    if (useCompareWorkflow && !hasProseText && mergedReferencedTickers.length >= 2) {
      const tickerList = mergedReferencedTickers
        .map((item) => (item.name && item.name !== item.symbol ? `${item.name}(${item.symbol})` : item.symbol))
        .filter(Boolean);
      baseQuestion = `对 ${tickerList.join('、')} 进行横向对比分析`;
    }
    const memoryBlock = overrideQuestion === undefined && !preserveComposer ? buildMemoryContextBlock(attachedMemories) : '';
    const question = memoryBlock && baseQuestion ? `${baseQuestion}\n\n${memoryBlock}` : baseQuestion;
    if(overrideQuestion === undefined){
      const invalidErr = findInvalidAsOfError(currentSegs);
      if(invalidErr){
        setAsOfError(invalidErr);
        return;
      }
      if(!preserveComposer && asOfError) return;
    }
    if(!enabled || t.errorReading || !question)return;
    if(!preserveComposer)setAsOfError('');
    if(local) {
      void fetchFor('lookup',async signal=>{
        const result=await t.lookup(question,signal);
        if(signal.aborted)return;
        const answer=t.summarize(question,result);
        setOutput(result);setWorkspace('refs');setHideDesk(false);setPanel('');setRecord(answer);
        follow.current=true;setAway(false);
      });
      return;
    }
    follow.current=true;
    void run(async()=>{
      if(!t.ready)throw new Error('请先配置工作台模型，或选择「本地检索」直接查 DataHub。');
      setPending(question);setHideDesk(false);setWorkspace('refs');
      setPinned(undefined);
      const sendSkillIds=Array.from(new Set([...serialized.selectedSkills,...pinnedSkillIds]));
      const currentFocusList:FocusSelection[]=activeQuotes;
      const currentFocus=currentFocusList[0] || null;
      const effectiveAsOf=serialized.asOfDate || p.researchAsOf || undefined;
      const activeCollab:CollaborationConfig | undefined=
        m2Enabled && !local && collabEnabled && collabWorkers.length>0
          ? {enabled:true,workers:collabWorkers.slice(0,2)}
          : undefined;
      const isFirstTurnInSession=t.messages.length===0;
      const autoPlanForDeep=Boolean(m2Enabled && !local && deepResearch && !useCompareWorkflow && isFirstTurnInSession && !activeCollab);
      const effectivePlanFirst=Boolean((!preserveComposer && planMode) || serialized.planFirst || autoPlanForDeep);
      const turnImageFiles=overrideQuestion===undefined && !preserveComposer ? composerImageInputs : [];
      const turnImageAtts=overrideQuestion===undefined && !preserveComposer ? imageAttachments : [];
      const imageInlineTokens:InlineTokenPayload[]=[
        ...turnImageFiles.map(f=>({
          kind:'file' as const,
          id:f.path,
          path:f.path,
          label:f.title || f.name,
          source_type:'image_attachment',
        })),
        ...turnImageAtts.map(a=>({
          kind:'file' as const,
          id:a.id,
          path:a.id,
          label:a.name,
          source_type:'image_attachment',
        })),
      ];
      const baseInlineTokens=serialized.inlineTokens;
      const effectiveInlineTokens=imageInlineTokens.length
        ? [...imageInlineTokens,...baseInlineTokens]
        : baseInlineTokens;
      const hasRichTokens=effectiveInlineTokens.some(tok=>tok.kind!=='text');
      const sentImagePathsThisTurn=turnImageFiles.map(f=>f.path);
      const optimisticImagesThisTurn=[
        ...turnImageFiles.map(f=>({
          path:f.path,
          name:f.title || f.name,
          src:safeImagePreviewSrc(
            localImagePreviews[f.name] ||
            f.previewUrl ||
            (p.sessionId ? resolveFinGPTWorkspaceHref(f.path,p.sessionId) : '') ||
            '',
          ),
        })),
        ...turnImageAtts.map(a=>({
          path:a.id,
          name:a.name,
          src:safeImagePreviewSrc(localImagePreviews[a.name] || ''),
        })),
      ];
      if(sentImagePathsThisTurn.length){
        setPendingSentImagePaths(prev=>Array.from(new Set([...prev,...sentImagePathsThisTurn])));
      }
      if(optimisticImagesThisTurn.length){
        setPendingTurnImages(optimisticImagesThisTurn);
      }
      setPendingInlineTokens(baseInlineTokens);
      const memoryMaterials:ReferencedMaterialPayload[]=
        overrideQuestion === undefined && !preserveComposer
          ? attachedMemories
              .filter((m): m is MemoryRecallItem & {kind:'report'|'knowledge'} => m.kind==='report' || m.kind==='knowledge')
              .map(m=>({source_type:m.kind,id:m.id,title:m.title,...(m.version?{version:m.version}:{})}))
          : [];
      const mergedReferencedMaterials=[
        ...serialized.referencedMaterials,
        ...memoryMaterials.filter(mm=>!serialized.referencedMaterials.some(ex=>ex.source_type===mm.source_type && ex.id===mm.id)),
      ];
      try {
        if(m2Enabled){
          await t.send(question,{
            deepResearch,
            ...(effectivePlanFirst?{planFirst:true}:{}),
            ...(useCompareWorkflow?{compareMode:true,compareOptions:{window:compareWindow,dimensions:DEFAULT_COMPARE_DIMENSIONS,...(compareWindow==='custom'&&compareStartDate?{start_date:compareStartDate}:{}),...(compareWindow==='custom'&&compareEndDate?{end_date:compareEndDate}:{})}}:{}),
            ...(sendSkillIds.length?{selectedSkills:sendSkillIds}:{}),
            ...(pinnedSkillIds.length?{pinnedSkills:pinnedSkillIds}:{}),
            ...(mergedReferencedTickers.length?{referencedTickers:mergedReferencedTickers}:{}),
            ...(mergedReferencedMaterials.length?{referencedMaterials:mergedReferencedMaterials}:{}),
            ...(hasRichTokens?{inlineTokens:effectiveInlineTokens}:{}),
            ...(effectiveAsOf?{asOf:effectiveAsOf}:{}),
            ...(currentFocus?{focusSelection:currentFocus}:{}),
            ...(currentFocusList.length?{focusSelections:currentFocusList}:{}),
            ...(activeCollab?{collaboration:activeCollab}:{}),
          });
        }else{
          await t.send(question);
        }
        if(!preserveComposer){
          setComposerSegments([]);
          syncDraftToHost('');
          setPlanMode(false);
          setCompareMode(false);
          setCompareTickers([]);
          setAttachedMemories([]);
          setMemoryRecall(null);
          setMemoryRecallExpanded(false);
        }
      } catch(err) {
        if(sentImagePathsThisTurn.length){
          const rollback=new Set(sentImagePathsThisTurn);
          setPendingSentImagePaths(prev=>prev.filter(path=>!rollback.has(path)));
        }
        throw err;
      }
      finally{
        setPending('');
        setPendingTurnImages([]);
        setPendingInlineTokens([]);
      }
    });
  }
  const enqueueFollowUp = () => {
    const invalidErr = findInvalidAsOfError(composerSegments);
    if (invalidErr) {
      setAsOfError(invalidErr);
      return;
    }
    const serialized = serializeComposerSegments(composerSegments);
    const displayText =
      serialized.prompt.trim() ||
      serialized.plainText.trim() ||
      (serialized.focusSelections.length > 0 ? synthesizePromptFromQuotes(serialized.focusSelections) : '');
    if (!displayText) return;
    const snapshotSegments = composerSegments.map((seg) => ({ ...seg }));
    const nextItem: QueuedFollowUp = {
      id: `q-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`,
      text: displayText,
      segments: snapshotSegments,
      createdAt: Date.now(),
      expanded: false,
    };
    setQueuedBySession((prev) => ({
      ...prev,
      [queueSessionKey]: [...(prev[queueSessionKey] || []), nextItem],
    }));
    setAsOfError('');
    setComposerSegments([]);
    syncDraftToHost('');
    requestAnimationFrame(() => composerRef.current?.focus());
  };
  const handleRemoveQueuedItem = (id: string) => {
    setQueuedBySession((prev) => {
      const cur = prev[queueSessionKey] || [];
      const filtered = cur.filter((x) => x.id !== id);
      if (filtered.length === cur.length) return prev;
      if (filtered.length === 0) {
        const next = { ...prev };
        delete next[queueSessionKey];
        return next;
      }
      return { ...prev, [queueSessionKey]: filtered };
    });
  };
  const handleToggleQueueExpand = (id: string) => {
    setQueuedBySession((prev) => {
      const cur = prev[queueSessionKey] || [];
      return {
        ...prev,
        [queueSessionKey]: cur.map((x) => (x.id === id ? { ...x, expanded: !x.expanded } : x)),
      };
    });
  };
  const handleEditQueuedItem = (item: QueuedFollowUp) => {
    handleRemoveQueuedItem(item.id);
    const restored = item.segments.map((seg) => ({ ...seg }));
    setComposerSegments(restored);
    syncDraftToHost(serializeComposerSegments(restored).plainText);
    setAsOfError('');
    requestAnimationFrame(() => composerRef.current?.focus());
  };
  const handleSendQueuedNow = (item: QueuedFollowUp) => {
    const key = queueSessionKey;
    handleRemoveQueuedItem(item.id);
    if (canSteer) {
      void submitSteer(item.text, item.segments).then((ok) => {
        if (!ok) {
          setQueuedBySession((prev) => ({
            ...prev,
            [key]: [item, ...(prev[key] || [])],
          }));
        }
      });
      return;
    }
    if (enabled && !t.errorReading) {
      submit(undefined, item.segments, { preserveComposer: true });
    }
  };
  const handleCancelRun = () => {
    autoDequeueArmedSessionRef.current = null;
    void run(t.cancel);
  };
  useEffect(() => {
    if (running) {
      if (!steering && !resuming) {
        autoDequeueArmedSessionRef.current = queueSessionKey;
      }
      return;
    }
    if (autoDequeueArmedSessionRef.current !== queueSessionKey) return;
    if (steering || resuming || t.canStop) return;
    const failedOrStopped =
      Boolean(t.runError) ||
      Boolean(t.errorReading) ||
      t.status === 'cancelled' ||
      t.status === 'failed' ||
      t.status === 'interrupted';
    if (failedOrStopped) {
      autoDequeueArmedSessionRef.current = null;
      return;
    }
    if (t.status !== 'completed') return;
    if (!enabled || local) return;
    autoDequeueArmedSessionRef.current = null;
    const queue = queuedBySessionRef.current[queueSessionKey];
    if (!queue || queue.length === 0) return;
    const nextItem = queue[0];
    setQueuedBySession((prev) => {
      const cur = prev[queueSessionKey] || [];
      const filtered = cur.filter((x) => x.id !== nextItem.id);
      if (filtered.length === 0) {
        const next = { ...prev };
        delete next[queueSessionKey];
        return next;
      }
      return { ...prev, [queueSessionKey]: filtered };
    });
    submit(undefined, nextItem.segments, { preserveComposer: true });
  }, [running, t.status, t.runError, t.errorReading, t.canStop, enabled, local, steering, resuming, queueSessionKey]);
  const background=t.history.some(item=>item.running && item.id!==p.sessionId);
  useEffect(()=>{
    if(!background)return;
    let stopped=false;
    let timer:number;
    async function refresh(){
      try{if(!document.hidden)await t.refreshHistory();}
      catch{t.log('history_refresh_failed');}
      finally{if(!stopped)timer=window.setTimeout(refresh,5000);}
    }
    timer=window.setTimeout(refresh,3000);
    return ()=>{stopped=true;window.clearTimeout(timer);};
  },[background,p.sessionId]);
  const history = m2Enabled ? (
    <FinGPTHistorySidebar
      history={t.history}
      loading={Boolean(t.historyLoading)}
      currentSessionId={p.sessionId}
      m2={t.m2}
      onStartNew={startNew}
      onSelectStudy={() => { setRecord(undefined); setSide(false); }}
      onRename={(id, nextTitle) => t.rename(id, nextTitle)}
      onTrash={(id) => t.trash(id)}
      onRefreshHistory={t.refreshHistory}
    />
  ) : (
    <FinGPTLegacyHistory
      studies={t.history}
      historyLoading={Boolean(t.historyLoading)}
      currentSessionId={p.sessionId}
      historyQuery={historyQuery}
      historyFilter={historyFilter}
      activeCollapsed={activeCollapsed}
      onChangeQuery={setHistoryQuery}
      onChangeFilter={setHistoryFilter}
      onToggleActiveCollapsed={() => setActiveCollapsed((prev) => !prev)}
      onStartNew={startNew}
      onSelectStudy={() => { setRecord(undefined); setSide(false); }}
      onManageStudy={(item) => { setSelected(item); setTitle(item.title); setSide(false); openPanel('manage'); }}
    />
  );
  const message=<div role="alert" className="fg-error">{problem}</div>;
  const readyCollabProviders=(p.harnessPickerData?.providers || []).filter(prov=>prov.available && !prov.disabled);
  const isCollabAvailable=Boolean(m2Enabled && !local);
  const activeCollabWorkers=isCollabAvailable && collabEnabled ? collabWorkers : [];
  const toggleCollabWorker=(prov:{id:string;name:string;defaultModel?:string;models?:Array<{id:string}>})=>{
    const cleanName=cleanHarnessDisplayName(prov.name) || prov.id;
    const defaultModel=prov.defaultModel || prov.models?.[0]?.id || undefined;
    setCollabWorkers(prev=>{
      const exists=prev.some(w=>w.harnessId===prov.id);
      if(exists){
        const next=prev.filter(w=>w.harnessId!==prov.id);
        if(!next.length)setCollabEnabled(false);
        return next;
      }
      if(prev.length>=2){
        notifyToast('最多选择 2 个协作者底座');
        return prev;
      }
      setCollabEnabled(true);
      return [...prev,{harnessId:prov.id,harnessName:cleanName,...(defaultModel?{model:defaultModel}:{})}];
    });
  };
  const updateCollabWorkerModel=(harnessId:string, modelId:string)=>{
    setCollabWorkers(prev=>prev.map(w=>w.harnessId===harnessId ? {...w,model:modelId || undefined} : w));
    setCollabModelMenuId('');
  };
  const clearCollabWorkers=()=>{
    setCollabWorkers([]);
    setCollabEnabled(false);
    setCollabModelMenuId('');
  };
  const handleComposerDrop=(event:React.DragEvent<HTMLDivElement>)=>{
    event.preventDefault();
    event.stopPropagation();
    setComposerDragging(false);
    if(!enabled || local)return;
    const files=Array.from(event.dataTransfer?.files || []);
    if(files.length){
      registerLocalImagePreviews(files);
      void run(async()=>{
        await t.upload(files);
        notifyToast(`已添加 ${files.length} 份材料`);
      });
    }
  };
  const handlePasteFiles=(pastedFiles:File[])=>{
    if(!enabled || local || !pastedFiles.length)return;
    registerLocalImagePreviews(pastedFiles);
    void run(async()=>{
      await t.upload(pastedFiles);
      notifyToast(`已粘贴上传 ${pastedFiles.length} 份文件`);
    });
  };
  const handlePickMention=(item:MentionRowItem)=>{
    if(item.rowKind==='ticker' && item.token.symbol){
      setRecentMentionTickers(
        saveRecentMentionTicker({
          symbol: item.token.symbol,
          name: item.title,
          market: item.token.market,
          assetType: item.token.asset_type,
          subtitle: item.subtitle,
        }),
      );
      if(compareMode){
        const nextSym=item.token.symbol.trim().toUpperCase();
        setCompareTickers((prev)=>{
          if(prev.some((t)=>t.symbol.trim().toUpperCase()===nextSym) || prev.length>=6)return prev;
          return [
            ...prev,
            {
              symbol: item.token.symbol!,
              name: item.title || item.token.symbol!,
              market: item.token.market,
              asset_type: item.token.asset_type,
            },
          ];
        });
        if(activeTrigger?.kind==='mention' && activeTrigger.rawMatch){
          setComposerSegments((prev)=>{
            const next=normalizeSegments(
              prev.map((seg, idx)=>{
                if(idx!==activeTrigger.segmentIndex || seg.kind!=='text')return seg;
                const raw=seg.text || '';
                const before=raw.slice(0, activeTrigger.startIndex);
                const after=raw.slice(activeTrigger.startIndex + activeTrigger.rawMatch.length);
                return {...seg, text: `${before}${after}`};
              }),
            );
            syncDraftToHost(serializeComposerSegments(next).plainText);
            return next;
          });
        }
        setAcMode(null);
        setActiveTrigger(null);
        setAcQuery('');
        setAcIndex(0);
        setMentionCategory('全部');
        return;
      }
    }
    composerRef.current?.insertToken(item.token,activeTrigger);
    setAcMode(null);
    setActiveTrigger(null);
    setAcQuery('');
    setAcIndex(0);
    setMentionCategory('全部');
  };
  const handlePickSkill=(skill:FinGPTSkillItem)=>{
    composerRef.current?.insertToken(
      {kind:'skill',id:skill.id,label:skill.name || skill.id},
      activeTrigger,
    );
    setAcMode(null);
    setActiveTrigger(null);
    setAcQuery('');
    setAcIndex(0);
  };
  const handlePickAsOfPreset=(preset:AsOfPreset)=>{
    composerRef.current?.insertToken(
      {kind:'asof',id:preset.date,date:preset.date,label:preset.label},
      activeTrigger,
    );
    setAsOfError('');
    setAcMode(null);
    setActiveTrigger(null);
    setAcQuery('');
    setAcIndex(0);
    handleAsOfPick(preset.date);
  };
  const handleRunSlashCommand=(cmdId:string)=>{
    setAcMode(null);
    setActiveTrigger(null);
    setAcQuery('');
    setAcIndex(0);
    if(cmdId==='plan'){
      setComposerSegments(prev=>{
        const next=normalizeSegments(
          prev.map(seg=>seg.kind==='text'?{...seg,text:(seg.text||'').replace(/(?:^|\s)\/[^\s]*$/,'')}:seg),
        );
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      const next=!planMode;
      if(next){
        if(deepResearch)toggleDeepResearch(false);
        setCompareMode(false);
      }
      setPlanMode(next);
      notifyToast(next ? '已开启「Plan」模式（先确认研究提纲，再单轮执行）' : '已关闭「Plan」模式');
      requestAnimationFrame(()=>composerRef.current?.focus());
      return;
    }
    if(cmdId==='compare'){
      setComposerSegments(prev=>{
        const next=normalizeSegments(
          prev.map(seg=>seg.kind==='text'?{...seg,text:(seg.text||'').replace(/(?:^|\s)\/[^\s]*$/,'')}:seg),
        );
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      const next=!compareMode;
      toggleCompareMode(next);
      requestAnimationFrame(()=>composerRef.current?.focus());
      return;
    }
    if(cmdId==='asof'){
      setComposerSegments(prev=>{
        const cleaned=prev.map(seg=>seg.kind==='text'?{...seg,text:(seg.text||'').replace(/^\s*\/[^\s]*$/,'')}:seg);
        const next=normalizeSegments([...cleaned,{kind:'text',text:'/asof '}]);
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      setAsOfPickerOpen(false);
      setAcMode('asof');
      setAcQuery('');
      setAcIndex(0);
      requestAnimationFrame(()=>composerRef.current?.focus());
      return;
    }
    if(cmdId==='deep'){
      setComposerSegments(prev=>{
        const next=normalizeSegments(
          prev.map(seg=>seg.kind==='text'?{...seg,text:(seg.text||'').replace(/(?:^|\s)\/[^\s]*$/,'')}:seg),
        );
        syncDraftToHost(serializeComposerSegments(next).plainText);
        return next;
      });
      const next=!deepResearch;
      toggleDeepResearch(next);
      notifyToast(next ? '已开启「深度研究」（首轮先确认研究提纲，再分章并行深研）' : '已关闭「深度研究」，恢复常规对话');
      requestAnimationFrame(()=>composerRef.current?.focus());
      return;
    }
    setComposerSegments([]);
    syncDraftToHost('');
    if(cmdId==='collab'){
      setCollabPickerOpen(true);
      return;
    }
    if(cmdId==='model'){
      const trigger=composerAnchorRef.current?.querySelector<HTMLButtonElement>('.fg-picker-trigger');
      if(trigger)trigger.click();
      else composerAnchorRef.current?.querySelector<HTMLSelectElement>('.fg-model')?.focus();
      return;
    }
    if(cmdId==='attach'){
      if(m2Enabled)setMaterialModalOpen(true);
      else attach.current?.click();
      return;
    }
    if(cmdId==='export'){
      const latestAns=record?.answer || currentRound?.answer || t.messages.filter(m=>m.role==='assistant' && m.text).at(-1)?.text || '';
      if(!latestAns){
        notifyToast('当前会话暂无可导出的报告');
        return;
      }
      openExport(
        {markdown:latestAns,question:currentQuestion,sources:resolveAnswerSources(currentRound?.sources),model:record?'本地检索':t.model},
        currentRound?.turnId,
      );
      return;
    }
    if(cmdId==='clear'){
      startNew();
    }
  };
  const handleAsOfPick=(nextDate:string)=>{
    if(nextDate){
      const parsed=parseAsOfDate(nextDate);
      if(!parsed.ok){
        setAsOfError(parsed.error);
        return;
      }
      nextDate=parsed.date;
      setAsOfError('');
    }
    p.onResearchAsOfChange?.(nextDate);
    if(t.m2?.updateContext && p.sessionId){
      void run(async()=>{
        await t.m2!.updateContext!(nextDate?{asOf:nextDate}:{clearAsOf:true});
      });
    }
    if(nextDate)setAsOfPickerOpen(false);
  };
  const normalizedAcQuery=acQuery.trim().toLowerCase();
  const allMentionRows=buildOrderedMentionRows(mentionData,acQuery,recentMentionTickers);
  const mentionCategories=Array.from(new Set(allMentionRows.map(r=>r.groupLabel)));
  const activeMentionCategory=mentionCategory==='全部' || mentionCategories.includes(mentionCategory) ? mentionCategory : '全部';
  const orderedMentionRows=activeMentionCategory==='全部' ? allMentionRows : allMentionRows.filter(r=>r.groupLabel===activeMentionCategory);
  const asOfPresets=getAsOfPresets();
  const filteredSkills=skillCatalog.filter(sk=>
    !normalizedAcQuery ||
    sk.name.toLowerCase().includes(normalizedAcQuery) ||
    sk.id.toLowerCase().includes(normalizedAcQuery) ||
    (sk.description || '').toLowerCase().includes(normalizedAcQuery) ||
    (sk.category || '').toLowerCase().includes(normalizedAcQuery) ||
    (sk.instituteGroupName || '').toLowerCase().includes(normalizedAcQuery),
  );
  const filteredSlashCommands=SLASH_COMMANDS.filter(cmd=>
    !normalizedAcQuery ||
    cmd.id.includes(normalizedAcQuery) ||
    cmd.command.includes(normalizedAcQuery) ||
    cmd.description.toLowerCase().includes(normalizedAcQuery),
  );
  const selectedSkillIdSet=new Set(serializedComposer.selectedSkills);
  const activeAcCount=
    acMode==='mention'?orderedMentionRows.length
      : acMode==='skill'?filteredSkills.length
        : acMode==='asof'?asOfPresets.length
          : acMode==='slash'?filteredSlashCommands.length
            : 0;
  const clampedAcIndex=activeAcCount>0?Math.min(acIndex,activeAcCount-1):0;
  const readyExternalProviders=(p.harnessPickerData?.providers || []).filter(prov=>prov.available && !prov.disabled);
  const noExternalHarnessReady=Boolean(!local && !p.loading && !t.running && p.harnessesAllowed && readyExternalProviders.length===0);
  const hasInlineAsOfToken=composerSegments.some(seg=>seg.kind==='asof');
  const sentImagePathSet=useMemo(()=>{
    const set=new Set<string>(pendingSentImagePaths);
    for(const msg of t.messages){
      if(msg.role!=='user' || !Array.isArray(msg.inlineTokens))continue;
      for(const tok of msg.inlineTokens){
        if(tok.source_type==='image_attachment'){
          const key=(tok.path || tok.id || '').trim();
          if(key)set.add(key);
        }
      }
    }
    return set;
  },[t.messages,pendingSentImagePaths]);
  const imageActiveInputs=activeInputs.filter(f=>isImageAttachment(f.name,f.mimeType));
  const composerImageInputs=imageActiveInputs.filter(f=>!sentImagePathSet.has(f.path));
  const nonImageActiveInputs=activeInputs.filter(f=>!isImageAttachment(f.name,f.mimeType));
  const activeInputNameSet=new Set(activeInputs.map(f=>(f.name || '').trim().toLowerCase()).filter(Boolean));
  const imageAttachments=(p.attachments || []).filter(a=>isImageAttachment(a.name) && !(m2Enabled && activeInputNameSet.has((a.name || '').trim().toLowerCase())));
  const nonImageAttachments=(p.attachments || []).filter(a=>!isImageAttachment(a.name) && !(m2Enabled && activeInputNameSet.has((a.name || '').trim().toLowerCase())));
  const syncedAttachmentKeysRef=useRef<Set<string>>(new Set());
  const nonImageAttachmentSig=[
    ...nonImageActiveInputs.map(f=>`input:${f.path}:${f.title || f.name}`),
    ...nonImageAttachments.map(a=>`att:${a.id}:${a.name}`),
  ].join('|');
  useEffect(()=>{
    syncedAttachmentKeysRef.current=new Set();
  },[p.sessionId]);
  useEffect(()=>{
    const desired=new Map<string, InlineTokenPayload>();
    for(const f of nonImageActiveInputs){
      const key=`input:${f.path}`;
      desired.set(key,{
        kind:'file',
        id:f.path,
        path:f.path,
        label:f.title || f.name,
        source_type:'attachment',
      });
    }
    for(const a of nonImageAttachments){
      const key=`att:${a.id}`;
      desired.set(key,{
        kind:'file',
        id:a.id,
        path:a.id,
        label:a.name,
        source_type:'attachment',
      });
    }
    setComposerSegments(prev=>{
      const existingIds=new Set(
        prev
          .filter(s=>s.kind==='file' && s.source_type==='attachment')
          .map(s=>s.path || s.id || ''),
      );
      const desiredIds=new Set(Array.from(desired.values(),tok=>tok.path || tok.id || ''));
      let changed=false;
      const filtered=prev.filter(s=>{
        if(s.kind==='file' && s.source_type==='attachment'){
          const id=s.path || s.id || '';
          if(!desiredIds.has(id)){
            changed=true;
            return false;
          }
        }
        return true;
      });
      const toAppend:ComposerSegment[]=[];
      for(const [key,tok] of desired.entries()){
        const id=tok.path || tok.id || '';
        if(!existingIds.has(id) && !syncedAttachmentKeysRef.current.has(key)){
          toAppend.push(tok,{kind:'text',text:' '});
          syncedAttachmentKeysRef.current.add(key);
          changed=true;
        }
      }
      for(const oldKey of Array.from(syncedAttachmentKeysRef.current)){
        if(!desired.has(oldKey))syncedAttachmentKeysRef.current.delete(oldKey);
      }
      if(!changed)return prev;
      const merged=normalizeSegments([...filtered,...toAppend]);
      if(merged.length>0 && merged[0].kind==='text' && !(merged[0].text||'').trim()){
        merged.shift();
      }
      return merged;
    });
  },[nonImageAttachmentSig]);
  const activeCompareTickers = useMemo(() => {
    const merged = compareMode
      ? [...compareTickers, ...serializedComposer.referencedTickers]
      : serializedComposer.referencedTickers;
    const seen = new Set<string>();
    const out: ReferencedTickerPayload[] = [];
    for (const item of merged) {
      const key = String(item.symbol || '').trim().toUpperCase();
      if (!key || seen.has(key)) continue;
      seen.add(key);
      out.push(item);
    }
    return out;
  }, [compareMode, compareTickers, serializedComposer.referencedTickers]);
  const hasUploadedImages=composerImageInputs.length>0 || imageAttachments.length>0;
  const hasSendableInput=Boolean((serializedComposer.hasContent || hasUploadedImages || (compareMode && activeCompareTickers.length >= 2)) && !asOfError);
  const canResumeInterrupted=Boolean(
    !running
    && !t.canStop
    && !local
    && t.sessionFamily==='external_harness'
    && p.sessionId
    && (t.status==='cancelled' || t.status==='failed' || Boolean(t.runError)),
  );
  const resolveTurnModelLabel=(meta?:TurnMeta)=>{
    if(!meta?.harnessId)return '';
    const providers=p.harnessPickerData?.providers || [];
    const prov=providers.find(provItem=>provItem.id===meta.harnessId);
    const modelLabel=prov?.models?.find(mItem=>mItem.id===meta.model)?.label;
    return modelLabel || meta.model || cleanHarnessDisplayName(meta.harnessName || meta.harnessId);
  };
  const handoffBetweenMetas=(prevMeta?:TurnMeta, nextMeta?:TurnMeta)=>{
    if(!prevMeta?.harnessId || !nextMeta?.harnessId)return null;
    const harnessChanged=nextMeta.harnessId!==prevMeta.harnessId;
    const modelChanged=Boolean(nextMeta.model && prevMeta.model && nextMeta.model!==prevMeta.model);
    if(!harnessChanged && !modelChanged)return null;
    return {
      fromHarnessId:prevMeta.harnessId,
      fromLabel:resolveTurnModelLabel(prevMeta),
      toHarnessId:nextMeta.harnessId,
      toLabel:resolveTurnModelLabel(nextMeta),
    };
  };
  const pendingHandoff=(()=>{
    if(running || local || t.sessionFamily!=='external_harness' || !p.sessionId)return null;
    const active=p.harnessPickerData?.active;
    if(!active?.harnessId)return null;
    const priorTurns=Array.isArray(t.turns)?t.turns:[];
    let lastMeta:TurnMeta | undefined;
    for(let i=priorTurns.length-1;i>=0;i-=1){
      const tm=priorTurns[i]?.turnMeta;
      if(tm?.harnessId && (tm.status==='completed' || tm.status==='cancelled')){
        lastMeta=tm;
        break;
      }
    }
    if(!lastMeta){
      for(let i=priorTurns.length-1;i>=0;i-=1){
        if(priorTurns[i]?.turnMeta?.harnessId){
          lastMeta=priorTurns[i].turnMeta;
          break;
        }
      }
    }
    if(!lastMeta?.harnessId)return null;
    const harnessChanged=active.harnessId!==lastMeta.harnessId;
    const modelChanged=Boolean(active.modelId && lastMeta.model && active.modelId!==lastMeta.model);
    if(!harnessChanged && !modelChanged)return null;
    const fromLabel=resolveTurnModelLabel(lastMeta);
    const toLabel=active.modelLabel || active.modelId || cleanHarnessDisplayName(active.harnessName || active.harnessId);
    return {
      fromHarnessId:lastMeta.harnessId,
      fromLabel,
      toHarnessId:active.harnessId,
      toLabel,
    };
  })();
  const attachMemoryItems=(items:MemoryRecallItem[])=>{
    if(!items.length)return;
    const existingKeys=new Set(attachedMemories.map(x=>x.key));
    const added=items.filter(x=>!existingKeys.has(x.key));
    if(added.length){
      setAttachedMemories(prev=>{
        const seen=new Set(prev.map(x=>x.key));
        const fresh=added.filter(x=>!seen.has(x.key));
        return fresh.length ? [...prev,...fresh] : prev;
      });
      setComposerSegments(prev=>{
        const existingMemIds=new Set(
          prev
            .filter(s=>s.source_type==='memory')
            .map(s=>s.id || ''),
        );
        const tokensToAdd:ComposerSegment[]=[];
        for(const mem of added){
          if(existingMemIds.has(mem.id))continue;
          tokensToAdd.push(
            {
              kind:mem.kind==='report'?'report':mem.kind==='knowledge'?'knowledge':'file',
              id:mem.id,
              label:`历史记忆 · ${mem.title}`,
              source_type:'memory',
              ...(mem.version?{version:mem.version}:{}),
            },
            {kind:'text',text:' '},
          );
        }
        return tokensToAdd.length ? normalizeSegments([...prev,...tokensToAdd]) : prev;
      });
    }
    setMemoryRecall(prev=>{
      if(!prev)return null;
      const addedKeys=new Set(items.map(x=>x.key));
      const remaining=prev.items.filter(x=>!addedKeys.has(x.key));
      return remaining.length ? {...prev,items:remaining} : null;
    });
    setMemoryRecallExpanded(false);
    notifyToast(`已挂载 ${items.length} 篇历史研究为本轮参考上下文`);
  };
  const lastMessage = t.messages[t.messages.length - 1];
  const pendingPlanOrigin = useMemo<'deep' | 'plan' | null>(() => {
    if (running || !lastMessage || lastMessage.role !== 'assistant' || lastMessage.streaming) return null;
    if (lastMessage.turn?.status !== 'completed') return null;
    const prevUser = t.messages
      .slice(0, -1)
      .reverse()
      .find((msg) => msg.role === 'user');
    const turnMeta = lastMessage.turnMeta || lastMessage.turn?.turnMeta;
    const wasPlanTurn = Boolean(
      turnMeta?.planFirst ||
        lastMessage.turn?.turnMeta?.planFirst ||
        prevUser?.inlineTokens?.some((tk) => tk.kind === 'plan') ||
        /(?:^|\s)\/plan(?:\s|$)/i.test(prevUser?.text || ''),
    );
    if (!wasPlanTurn) return null;
    if (parsePlanOutline(lastMessage.text).items.length < 2) return null;
    const isDeepPlan =
      typeof turnMeta?.deepResearch === 'boolean'
        ? turnMeta.deepResearch
        : typeof lastMessage.turn?.turnMeta?.deepResearch === 'boolean'
          ? lastMessage.turn.turnMeta.deepResearch
          : /(?:^|\s)\/deep(?:\s|$)/i.test(prevUser?.text || '');
    return isDeepPlan ? 'deep' : 'plan';
  }, [running, lastMessage, t.messages]);
  const composerPlaceholder=canSteer
    ? '运行中，可输入补充要求随时纠偏…'
    : local
      ? '输入资产名称、股票代码，或试试「什么是 ETF？」'
      : compareMode
        ? '输入关注的问题，或直接发送对比…'
        : pendingPlanOrigin === 'deep'
          ? '可直接调整上方提纲并点「开始研究」，或在此补充要求…'
          : pendingPlanOrigin === 'plan'
            ? '可直接调整上方提纲并点「开始执行」，或在此补充要求…'
            : '想问什么都可以。@ 标的或文件，$ 使用技能，/ 输入命令';
  const composer = (
    <FinGPTComposer
      p={p}
      t={t}
      composerAnchorRef={composerAnchorRef}
      composerRef={composerRef}
      addMenuRef={addMenu}
      attachRef={attach}
      quoteInputRef={quoteInputRef}
      menuId={menuId}
      home={home}
      m2Enabled={m2Enabled}
      local={local}
      enabled={enabled}
      pending={pending}
      composerDragging={composerDragging}
      noExternalHarnessReady={noExternalHarnessReady}
      memoryRecall={memoryRecall}
      memoryRecallExpanded={memoryRecallExpanded}
      acMode={acMode}
      acQuery={acQuery}
      mentionLoading={mentionLoading}
      skillCatalogLoading={skillCatalogLoading}
      orderedMentionRows={orderedMentionRows}
      mentionCategories={mentionCategories}
      activeMentionCategory={activeMentionCategory}
      filteredSkills={filteredSkills}
      filteredSlashCommands={filteredSlashCommands}
      asOfPresets={asOfPresets}
      selectedSkillIdSet={selectedSkillIdSet}
      clampedAcIndex={clampedAcIndex}
      asOfPickerOpen={asOfPickerOpen}
      asOfError={asOfError}
      isCollabAvailable={isCollabAvailable}
      collabPickerOpen={collabPickerOpen}
      collabEnabled={collabEnabled}
      collabWorkers={collabWorkers}
      activeCollabWorkers={activeCollabWorkers}
      collabModelMenuId={collabModelMenuId}
      readyCollabProviders={readyCollabProviders}
      quoteEditor={quoteEditor}
      composerSegments={composerSegments}
      composerPlaceholder={composerPlaceholder}
      composerImageInputs={composerImageInputs}
      imageAttachments={imageAttachments}
      nonImageActiveInputs={nonImageActiveInputs}
      nonImageAttachments={nonImageAttachments}
      localImagePreviews={localImagePreviews}
      hasInlineAsOfToken={hasInlineAsOfToken}
      deepResearch={deepResearch}
      planMode={planMode}
      compareMode={compareMode}
      compareWindow={compareWindow}
      compareStartDate={compareStartDate}
      compareEndDate={compareEndDate}
      referencedTickers={activeCompareTickers}
      onSelectCompareTimeframe={handleSelectCompareTimeframe}
      onPickCompareTicker={handlePickCompareTicker}
      onRemoveCompareTicker={handleRemoveCompareTicker}
      onSearchCompareTickers={handleSearchCompareTickers}
      onDoneCompareSearch={handleDoneCompareSearch}
      modelValue={modelValue}
      modelGroups={modelGroups}
      canSteer={canSteer}
      hasSendableInput={hasSendableInput}
      steering={steering}
      queuedFollowUps={queuedFollowUps}
      canResumeInterrupted={canResumeInterrupted}
      resuming={resuming}
      pendingHandoff={pendingHandoff}
      panel={panel}
      problem={problem}
      onSetComposerDragging={setComposerDragging}
      onDrop={handleComposerDrop}
      onToggleMemoryRecallExpanded={() => setMemoryRecallExpanded((v) => !v)}
      onAttachMemoryItems={attachMemoryItems}
      onDismissMemoryRecall={() => {
        if (memoryRecall) {
          setDismissedRecallSymbols((prev) => ({ ...prev, [memoryRecall.symbol]: true }));
        }
        setMemoryRecall(null);
        setMemoryRecallExpanded(false);
      }}
      onSelectMentionCategory={(cat) => { setMentionCategory(cat); setAcIndex(0); }}
      onHoverAcIndex={setAcIndex}
      onPickMention={handlePickMention}
      onPickSkill={handlePickSkill}
      onPickAsOfPreset={handlePickAsOfPreset}
      onRunSlashCommand={handleRunSlashCommand}
      onAsOfPick={handleAsOfPick}
      onCloseAsOfPicker={() => setAsOfPickerOpen(false)}
      onToggleCollabModelMenu={(provId) => setCollabModelMenuId((cur) => (cur === provId ? '' : provId))}
      onToggleCollabWorker={toggleCollabWorker}
      onUpdateCollabWorkerModel={updateCollabWorkerModel}
      onClearCollabWorkers={clearCollabWorkers}
      onCloseCollabPicker={() => { setCollabPickerOpen(false); setCollabModelMenuId(''); }}
      onToggleCollabPicker={() => setCollabPickerOpen((v) => !v)}
      onOpenCollabFromAddMenu={() => {
        setAcMode(null);
        setAsOfPickerOpen(false);
        setCollabPickerOpen(true);
      }}
      onOpenMaterialFromAddMenu={() => {
        if (m2Enabled) setMaterialModalOpen(true);
        else attach.current?.click();
      }}
      onQuoteNoteChange={(nextNote) => setQuoteEditor((prev) => (prev ? { ...prev, note: nextNote } : null))}
      onCancelQuoteEditor={() => setQuoteEditor(null)}
      onSaveQuoteEditor={(sendImmediately) => saveQuoteEditor(sendImmediately)}
      onOpenLightbox={setLightboxImage}
      onShowSidebar={showSidebar}
      onRemoveLocalImagePreview={(name) => {
        setLocalImagePreviews((prev) => {
          if (!(name in prev)) return prev;
          const next = { ...prev };
          delete next[name];
          return next;
        });
      }}
      onOpenQuoteTokenEditor={(tok, tokenEl) => {
        const inputBox = tokenEl.closest?.('.fg-input');
        let anchorLeft = 0;
        if (inputBox) {
          const boxR = inputBox.getBoundingClientRect();
          const tokR = tokenEl.getBoundingClientRect();
          anchorLeft = Math.max(0, Math.min(Math.round(tokR.left - boxR.left), Math.max(0, Math.round(boxR.width - 360))));
        }
        setSelectionBar(null);
        setQuoteEditor({
          mode: 'edit',
          quoteId: tok.id || '',
          text: tok.text || tok.label || '',
          heading: tok.heading || undefined,
          turnId: tok.turn_id || undefined,
          note: tok.note || '',
          anchorLeft,
        });
      }}
      onSegmentsChange={(nextSegs, meta, _removedAttachmentIds, nextMemIds) => {
        const prevMemCount = composerSegments.filter((s) => s.source_type === 'memory').length;
        if (prevMemCount > nextMemIds.size) {
          setAttachedMemories((prev) => prev.filter((m) => nextMemIds.has(m.id)));
        }
        setComposerSegments(nextSegs);
        syncDraftToHost(serializeComposerSegments(nextSegs).plainText);
        if (meta.convertedAsOfDate) {
          setAsOfError('');
          setAcMode(null);
          setActiveTrigger(null);
          handleAsOfPick(meta.convertedAsOfDate);
          return;
        }
        if (meta.liveAsOfError) {
          setAsOfError(meta.liveAsOfError);
        } else if (asOfError && !findInvalidAsOfError(nextSegs)) {
          setAsOfError('');
        }
        if (!m2Enabled || local) {
          if (acMode) { setAcMode(null); setActiveTrigger(null); setAcQuery(''); }
          return;
        }
        if (meta.trigger) {
          setAsOfPickerOpen(false);
          setActiveTrigger(meta.trigger);
          setAcMode(meta.trigger.kind);
          setAcQuery(meta.trigger.query);
          setAcIndex(0);
          if (meta.trigger.kind === 'skill') ensureSkillCatalogLoaded();
          else if (meta.trigger.kind === 'mention') fetchMentionsDebounced(meta.trigger.query);
        } else if (acMode) {
          setAcMode(null);
          setActiveTrigger(null);
          setAcQuery('');
        }
      }}
      onLiveTriggerChange={(liveTrigger) => {
        if (!m2Enabled || local || !liveTrigger) return;
        setAsOfPickerOpen(false);
        setActiveTrigger(liveTrigger);
        setAcMode(liveTrigger.kind);
        setAcQuery(liveTrigger.query);
        setAcIndex(0);
        if (liveTrigger.kind === 'skill') ensureSkillCatalogLoaded();
        else if (liveTrigger.kind === 'mention') fetchMentionsDebounced(liveTrigger.query);
      }}
      onAsOfTokenRemoved={() => {
        setAsOfError('');
        handleAsOfPick('');
      }}
      onPasteFiles={handlePasteFiles}
      onKeyDown={(event) => {
        if (acMode && activeAcCount > 0) {
          if (event.key === 'ArrowDown') {
            event.preventDefault(); event.stopPropagation();
            setAcIndex((prev) => (prev + 1) % activeAcCount);
            return;
          }
          if (event.key === 'ArrowUp') {
            event.preventDefault(); event.stopPropagation();
            setAcIndex((prev) => (prev - 1 + activeAcCount) % activeAcCount);
            return;
          }
          if ((event.key === 'Enter' || event.key === 'Tab') && !event.shiftKey) {
            event.preventDefault(); event.stopPropagation();
            if (acMode === 'mention' && orderedMentionRows[clampedAcIndex]) {
              handlePickMention(orderedMentionRows[clampedAcIndex]);
            } else if (acMode === 'skill' && filteredSkills[clampedAcIndex]) {
              handlePickSkill(filteredSkills[clampedAcIndex]);
            } else if (acMode === 'asof' && asOfPresets[clampedAcIndex]) {
              handlePickAsOfPreset(asOfPresets[clampedAcIndex]);
            } else if (acMode === 'slash' && filteredSlashCommands[clampedAcIndex]) {
              handleRunSlashCommand(filteredSlashCommands[clampedAcIndex].id);
            }
            return;
          }
        }
        if (event.key === 'Escape' && (acMode || asOfPickerOpen || collabPickerOpen)) {
          event.preventDefault(); event.stopPropagation();
          setAcMode(null); setActiveTrigger(null); setAsOfPickerOpen(false); setCollabPickerOpen(false);
        }
      }}
      onSubmit={() => submit()}
      onEnqueueFollowUp={enqueueFollowUp}
      onSendQueuedNow={handleSendQueuedNow}
      onEditQueuedItem={handleEditQueuedItem}
      onRemoveQueuedItem={handleRemoveQueuedItem}
      onToggleQueueExpand={handleToggleQueueExpand}
      onCancelRun={handleCancelRun}
      onSubmitResume={() =>
        void submitResume(
          p.harnessPickerData?.active
            ? {
                harnessId: p.harnessPickerData.active.harnessId,
                model: p.harnessPickerData.active.modelId || undefined,
                reasoningEffort: p.harnessPickerData.active.reasoningEffort || undefined,
              }
            : undefined,
        )
      }
      onToggleDeepResearch={(next) => toggleDeepResearch(next)}
      onClosePlanMode={() => setPlanMode(false)}
      onToggleCompareMode={(next) => toggleCompareMode(next)}
      onSelectModel={(value) => {
        setLocal(value === 'local');
        if (value !== 'local' && value !== p.model) p.onModelChange?.(value);
      }}
      onUploadFiles={(files) => {
        registerLocalImagePreviews(files);
        void run(() => t.upload(files));
      }}
      run={run}
    />
  );

  const hasWorkspaceFiles = Boolean(allAuditFiles.length || fileItems.length);
  const sourceDetails = splitSources(record?.answer || currentRound?.answer || '', refs, hasWorkspaceFiles).details;
  const referenceGroups = groupedSources(refs, deskSteps, agent, currentQuestion);
  const hasWorkNotes = visibleNotes > 0;

  const desk = m2Enabled ? (
    <FinGPTResearchPanel
      sessionId={p.sessionId}
      sessionKey={[p.sessionId, record?.sessionId, record?.question, currentRound?.id].join(':')}
      sharedDesk={sharedDesk}
      activeTab={m2Tab}
      onTabChange={(nextTab) => { setM2Tab(nextTab); setFocus(0); }}
      onClose={() => { setHideDesk(true); dismiss(); }}
      running={running}
      sources={refs}
      sourceDetails={sourceDetails}
      focusedSource={focus}
      historyId={record?.sessionId}
      queryRows={t.queryRows}
      plan={tasks}
      steps={deskSteps}
      turns={activityTurns}
      turnMeta={currentRound?.turnMeta}
      inputFiles={inputFiles}
      artifactFiles={artifactFiles}
      workspaceFiles={workspaceFiles}
      legacyFiles={fileItems}
      userNotes={t.userNotes || { content: '', injectToContext: true, updatedAt: 0 }}
      aiNotes={t.aiNotes || []}
      todoProgress={t.todoProgress}
      todoTree={t.todoTree}
      aiNoteGroups={t.aiNoteGroups}
      legacyNotes={notes}
      qualitySummary={t.qualitySummary}
      legacyQuality={!record ? t.quality : undefined}
      legacyIssues={!record ? t.issues : undefined}
      m2={t.m2}
      m3={t.m3}
      requestedFile={requestedPanelFile}
      requestedActivity={requestedActivity}
      onOpenMaterialModal={() => setMaterialModalOpen(true)}
      onExcerptToNotes={t.m2 && p.sessionId ? handleExcerptToNotes : undefined}
      onRerunBranch={t.sessionFamily === 'external_harness' && p.sessionId ? submitRerunBranch : undefined}
      rerunningBranchId={rerunningBranchId}
      onQuoteFromFile={m2Enabled ? handleQuoteFromFile : undefined}
      canQuoteSend={Boolean(enabled && !local)}
      onOpenSource={(n) => source(n, pinned)}
      onLog={t.log}
    />
  ) : (
    <FinGPTLegacyDesk
      t={t}
      sessionId={p.sessionId}
      record={record}
      currentRound={currentRound}
      sharedDesk={sharedDesk}
      agent={agent}
      workspace={workspace}
      running={running}
      refs={refs}
      sourceDetails={sourceDetails}
      referenceGroups={referenceGroups}
      workspaceFiles={workspaceFiles}
      fileItems={fileItems}
      notes={notes}
      tasks={tasks}
      deskSteps={deskSteps}
      visibleNotes={visibleNotes}
      hasWorkNotes={hasWorkNotes}
      taskText={taskText}
      noteReport={noteReport}
      showWriting={showWriting}
      focus={focus}
      pinned={pinned}
      deskAway={deskAway}
      deskScrollRef={deskScroll}
      deskTouchStartYRef={deskTouchStartY}
      onClose={() => { setHideDesk(true); dismiss(); }}
      onSwitchWorkspace={(next) => { setFocus(0); setWorkspace(next); notesScroll.current = false; }}
      onReleaseAutoFollow={releaseDeskAutoFollow}
      onDeskScroll={handleDeskScroll}
      onScrollToBottom={handleDeskScrollToBottom}
      onOpenSource={source}
    />
  );

  const exitLookup = (q = '') => {
    setRecord(undefined); setOutput(undefined); dismiss(); setPinned(undefined);
    if (!q) return;
    if (p.sessionId && !draft.trim() && !p.attachments?.length) {
      void run(async () => { await t.reset(); fill(q); });
    } else fill(q, true);
  };

  const requestHeader = (
    <header className="fg-row fg-head">
      {record?.local && <small>本地检索 · DataHub 原始快照</small>}
      {!sharedDesk && !deskOpen && refs.length > 0 && (
        <Button variant="ghost" onClick={() => showSidebar('refs')}>
          <ShellIcon name="panel" />参考文件 · {refs.length}
        </Button>
      )}
    </header>
  );

  function resolveAnswerSources(roundSources?: Source[]): Source[] {
    if (refs.length > 0 && (m2Enabled || !roundSources?.length)) return refs;
    if (!roundSources?.length) return refs;
    if (!refs.length) return roundSources;
    const seen = new Set(roundSources.map((s) => s.id || s.datasetId || ''));
    return [...roundSources, ...refs.filter((s) => !seen.has(s.id || s.datasetId || ''))];
  }

  function renderLookupAnswerBody(text: string, question: string, round?: ResearchRound, streaming = false) {
    if (!text) return null;
    const answerSources = resolveAnswerSources(round?.sources);
    const split = !streaming && (!round || round.status === 'completed')
      ? splitSources(text, answerSources, hasWorkspaceFiles)
      : { text, details: new Map<number, string>() };
    return (
      <FinGPTMarkdown
        text={split.text}
        sources={answerSources}
        sourceDetails={split.details}
        queryRows={t.queryRows}
        historyId={record?.sessionId || p.sessionId}
        sessionId={p.sessionId}
        workspaceFiles={allAuditFiles}
        m2={t.m2}
        onOpenAuditFile={m2Enabled ? (file) => setAuditPreviewFile(file) : undefined}
        onOpenWorkspaceFile={m2Enabled ? (file) => setAuditPreviewFile(file) : undefined}
        open={(n) => source(n, round?.id)}
      />
    );
  }

  const handleCopyUserMessage = (m: Turn) => {
    const copyText = stripLegacyCompareText(m.text || '').trim();
    if (!copyText) return;
    const mark = () => {
      setCopiedUserMsgId(m.id);
      if (copiedUserTimerRef.current !== null) globalThis.clearTimeout(copiedUserTimerRef.current);
      copiedUserTimerRef.current = globalThis.setTimeout(() => {
        copiedUserTimerRef.current = null;
        if (typeof window === 'undefined') return;
        setCopiedUserMsgId((prev) => (prev === m.id ? '' : prev));
      }, 1600) as unknown as number;
    };
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      void navigator.clipboard.writeText(copyText).then(mark).catch(mark);
    } else {
      mark();
    }
  };

  const handleEditUserMessage = (m: Turn) => {
    const editableTokens = Array.isArray(m.inlineTokens)
      ? m.inlineTokens
          .filter((tok) => tok.source_type !== 'image_attachment')
          .map((tok) => (tok.kind === 'text' && tok.text ? { ...tok, text: stripLegacyCompareText(tok.text) } : tok))
      : undefined;
    const cleanText = stripLegacyCompareText(m.text || '');
    const restored = inlineTokensToComposerSegments(editableTokens, cleanText);
    setComposerSegments(restored.segments);
    syncDraftToHost(serializeComposerSegments(restored.segments).plainText);
    const turnCompareMode = Boolean(
      m.turn?.turnMeta?.compareMode ||
        m.turnMeta?.compareMode ||
        String(m.text || '').includes('[横向对比工作流]'),
    );
    if (turnCompareMode) toggleCompareMode(true);
    else if (restored.hasPlan) setPlanMode(true);
    if (restored.asOfDate) handleAsOfPick(restored.asOfDate);
    requestAnimationFrame(() => composerRef.current?.focus());
  };

  return (
    <div
      ref={terminal}
      className="fg-terminal"
      data-rwb-react-fingpt-terminal="true"
      data-layout={docked ? 'dock' : headerMode ? 'header' : layout}
      data-home={home}
      data-desk={deskOpen}
    >
      <aside className="fg-history" aria-label="研究任务">{history}</aside>
      <div
        ref={mainContainerRef}
        className="fg-main"
        data-both-sidebars={Boolean(p.researchSpaceOpen || deskOpen) && !narrow ? 'true' : undefined}
        onWheel={handleMainWheel}
      >
        {m2Enabled && selectionBar && !quoteEditor && (
          <FinGPTSelectionToolbar
            selectionBar={selectionBar}
            canExcerpt={Boolean(t.m2 && p.sessionId)}
            onQuote={() => {
              const containerW = mainContainerRef.current?.getBoundingClientRect?.()?.width || 720;
              const popW = 360;
              const clampedLeft = Math.max(12, Math.min(selectionBar.left, Math.max(12, Math.round(containerW - popW - 12))));
              const clampedTop = Math.max(12, selectionBar.top);
              setQuoteEditor({
                mode: 'new',
                text: selectionBar.text,
                ...(selectionBar.heading ? { heading: selectionBar.heading } : {}),
                ...(selectionBar.turnId ? { turnId: selectionBar.turnId } : {}),
                ...(selectionBar.prefix ? { prefix: selectionBar.prefix } : {}),
                ...(selectionBar.suffix ? { suffix: selectionBar.suffix } : {}),
                top: clampedTop,
                left: clampedLeft,
                note: '',
              });
              setSelectionBar(null);
            }}
            onExcerpt={() => {
              const excerptPayload = {
                text: selectionBar.text,
                sourceLabel: selectionBar.heading ? `选区 · ${selectionBar.heading}` : `选区 · ${currentQuestion.slice(0, 24)}`,
              };
              setSelectionBar(null);
              void run(() => handleExcerptToNotes(excerptPayload));
            }}
          />
        )}
        {m2Enabled && quoteEditor && quoteEditor.mode === 'new' && (
          <FinGPTQuotePopover
            editor={quoteEditor}
            inputRef={quoteInputRef}
            canSend={Boolean(enabled && !local)}
            onNoteChange={(nextNote) => setQuoteEditor((prev) => (prev ? { ...prev, note: nextNote } : null))}
            onCancel={() => setQuoteEditor(null)}
            onSave={(sendImmediately) => saveQuoteEditor(sendImmediately)}
          />
        )}
        {sharedDesk && <SessionHeading title={stripLegacyCompareText(record?.question || p.sessionTitle || t.messages.find((m) => m.role === 'user')?.text || '新研究')} />}
        <div className="fg-mobile">
          <Button variant="ghost" onClick={() => setSide(true)}><ShellIcon name="sidebar" />研究记录</Button>
          <Button variant="ghost" onClick={startNew}><ShellIcon name="edit" />新建研究</Button>
        </div>
        {p.notices?.filter((n, i, a) => a.findIndex((x) => x.text === n.text) === i).map((n, i) => (
          <div className="fg-notice" key={i} role="status">{n.text}</div>
        ))}
        {home ? (
          <div className="fg-home">
            <header className="fg-welcome">
              <h1>
                <span className="brand-mark"><img src="/static/assets/brand/brand-mark.png" alt="华安" width={108} height={120} /></span>
                <span>今天想在FinGPT研究什么</span>
              </h1>
            </header>
            {composer}
            {p.sessionId && p.children}
          </div>
        ) : (
          <>
            {requestHeader}
            <div className="fg-reader">
              <FinGPTTurnRail turns={railTurns} activeIndex={activeQuestion} onJump={jumpQuestion} />
              <div
                className="fg-feed"
                ref={feed}
                onWheel={(e) => { if (e.deltaY < 0) releaseFeedAutoFollow(); }}
                onTouchStart={(e) => { feedTouchStartY.current = e.touches?.[0]?.clientY ?? 0; }}
                onTouchMove={(e) => {
                  const curY = e.touches?.[0]?.clientY;
                  if (curY === undefined || curY > feedTouchStartY.current) releaseFeedAutoFollow();
                }}
                onScroll={(e) => handleFeedScroll(e.currentTarget)}
              >
                {record ? (
                  <FinGPTLookupFeed
                    record={record}
                    t={t}
                    enabled={enabled}
                    renderAnswerBody={renderLookupAnswerBody}
                    onExport={openExport}
                    run={run}
                  />
                ) : (
                  <FinGPTMessageFeed
                    t={t}
                    sessionId={p.sessionId}
                    sessionLoading={sessionLoading}
                    m2Enabled={m2Enabled}
                    sharedDesk={sharedDesk}
                    agent={agent}
                    running={running}
                    enabled={enabled}
                    pending={pending}
                    pendingQuestion={Boolean(pendingQuestion)}
                    pendingTurnImages={pendingTurnImages}
                    pendingInlineTokens={pendingInlineTokens}
                    pendingSteer={pendingSteer}
                    pendingHandoff={pendingHandoff}
                    latest={latest}
                    currentQuestion={currentQuestion}
                    draft={draft}
                    refs={refs}
                    inputFiles={inputFiles}
                    allAuditFiles={allAuditFiles}
                    localImagePreviews={localImagePreviews}
                    copiedUserMsgId={copiedUserMsgId}
                    crossReviewing={crossReviewing}
                    promotingReport={promotingReport}
                    deepResearch={deepResearch}
                    researchAsOf={p.researchAsOf}
                    skillCatalog={skillCatalog}
                    activeHarnessPicker={p.harnessPickerData?.active}
                    hasWorkspaceFiles={hasWorkspaceFiles}
                    recordSessionId={undefined}
                    handoffBetweenMetas={handoffBetweenMetas}
                    resolveAnswerSources={resolveAnswerSources}
                    onOpenAuditFile={(file) => setAuditPreviewFile(file)}
                    onOpenLightbox={setLightboxImage}
                    onCopyUserMessage={handleCopyUserMessage}
                    onEditUserMessage={handleEditUserMessage}
                    onJumpToQuotedTurn={jumpToQuotedTurn}
                    onCaptureReportSelection={captureReportSelection}
                    onShowSidebar={showSidebar}
                    onOpenActivity={openActivityInPanel}
                    onOpenSource={source}
                    onOpenExport={openExport}
                    onOpenFullscreen={(report, roundId) => setFull({ report, roundId })}
                    onPromoteReport={(report, turnId) => void promoteToReportStudio(report, turnId)}
                    onExcerptToNotes={handleExcerptToNotes}
                    onOpenCrossReview={(target) => {
                      setCrossReviewError('');
                      setCrossReviewTarget(target);
                    }}
                    onRetryQuestion={(question) => {
                      if (draft.trim() && draft.trim() !== question.trim()) setPrefill(question);
                      else fill(question, false);
                    }}
                    onFillFollowup={(q) => fill(q, true)}
                    onEnsureSkills={ensureSkillCatalogLoaded}
                    onToggleDeepResearch={(next) => toggleDeepResearch(next)}
                    onClearPlanMode={() => setPlanMode(false)}
                    onPinLegacyTurn={(turnId) => {
                      setFocus(0);
                      setPinned(turnId);
                      showSidebar('refs');
                      if (deskScroll.current) deskScroll.current.scrollTop = 0;
                    }}
                    onStartNew={startNew}
                    onSearchTickers={handleSearchCompareTickers}
                    run={run}
                  >
                    {p.children}
                  </FinGPTMessageFeed>
                )}
              </div>
              <Button
                className="fg-bottom"
                size="sm"
                variant="ghost"
                data-scroll-bottom-pill="feed"
                data-visible={away ? 'true' : 'false'}
                aria-label="滚动到底部"
                data-tooltip="滚动到底部"
                aria-hidden={!away}
                tabIndex={away ? 0 : -1}
                onClick={handleFeedScrollToBottom}
              >
                <ShellIcon name="chevronDown" />
              </Button>
            </div>
            {record?.local ? (
              <div className="fg-row fg-controls">
                <Button variant="ghost" onClick={() => openPanel('lookup')}>查看原始数据</Button>
                <Button variant="ghost" onClick={() => exitLookup()}>返回提问</Button>
                <Button variant="primary" onClick={() => { setLocal(false); exitLookup(); }}>用模型研究</Button>
              </div>
            ) : composer}
          </>
        )}
      </div>
      {sharedDesk && p.referenceHost && createPortal(desk, p.referenceHost)}
      <FinGPTImageLightbox image={lightboxImage} onClose={() => setLightboxImage(null)} />
      {deskOpen && <aside className="fg-desk" aria-label="研究工作台">{desk}</aside>}
      <GlassModal open={!!prefill && !p.sessionId} size="sm" title="替换当前草稿？" onClose={() => setPrefill('')}>
        <div className="fg-dialog">
          <p>替换将清除原问题和研究配置，解除附件关联。原文件仍会保留，新问题不会自动发送。</p>
          <p>{prefill.slice(0, 160)}{prefill.length > 160 ? '…' : ''}</p>
          <div className="fg-row">
            <Button onClick={() => setPrefill('')}>保留草稿</Button>
            <Button variant="danger" disabled={!enabled} onClick={() => applyPrefill(prefill, true)}>替换草稿</Button>
          </div>
        </div>
      </GlassModal>
      <FinGPTFullscreenReader
        full={full}
        sourcesOpen={readerSourcesOpen}
        activeSource={readerActiveSource}
        locateToken={readerLocateToken}
        hasWorkspaceFiles={hasWorkspaceFiles}
        sessionId={p.sessionId}
        historyId={record?.sessionId}
        allAuditFiles={allAuditFiles}
        m2={t.m2}
        m2Enabled={m2Enabled}
        queryRows={t.queryRows}
        resolveAnswerSources={resolveAnswerSources}
        promoteButton={full ? (
          <Button
            size="sm"
            variant="ghost"
            className="fg-reader-promote-btn"
            disabled={promotingReport}
            pending={promotingReport}
            data-fingpt-promote-report="true"
            onClick={() => void promoteToReportStudio(full.report, full.roundId != null ? String(full.roundId) : undefined)}
          >
            <ShellIcon name="document" />
            <span>转为报告</span>
          </Button>
        ) : undefined}
        onToggleSources={() => setReaderSourcesOpen((prev) => !prev)}
        onCloseSources={() => setReaderSourcesOpen(false)}
        onOpenSource={(n) => openReaderSource(n)}
        onOpenExport={(report) => openExport(report)}
        onOpenAuditFile={(file) => setAuditPreviewFile(file)}
        onClose={closeFullReader}
      />
      {m2Enabled && t.m3 && p.sessionId ? (
        <FinGPTExportModal
          open={Boolean(downloadReport)}
          report={downloadReport}
          turnId={downloadTurnId}
          sessionId={p.sessionId}
          isExternalSession={t.sessionFamily === 'external_harness'}
          m3={t.m3}
          onClose={() => { setDownloadReport(undefined); setDownloadTurnId(undefined); }}
          onLog={t.log}
        />
      ) : (
        <GlassModal open={!!downloadReport} size="sm" title="导出报告" onClose={() => { if (!saving) setDownloadReport(undefined); }}>
          {downloadReport && (
            <div className="fg-dialog fg-export-options">
              <strong>{reportTitle(downloadReport)}</strong>
              {Object.entries({ docx: 'Word 文档', pdf: '打印 / PDF', png: '长图 PNG', md: 'Markdown' }).map(([format, name]) => (
                <Button key={format} variant="ghost" disabled={!!saving} pending={saving === format} onClick={() => void saveReport(format)}>
                  <ShellIcon name={saving === format ? 'spinner' : 'download'} />{saving === format ? '导出中…' : name}
                </Button>
              ))}
              {exportError && <p className="fg-error" role="alert">{exportError}</p>}
            </div>
          )}
        </GlassModal>
      )}
      <FinGPTCrossReviewModal
        open={Boolean(crossReviewTarget)}
        targetTurnId={crossReviewTarget?.turnId}
        targetHarnessId={crossReviewTarget?.harnessId}
        targetHarnessName={crossReviewTarget?.harnessName}
        targetModel={crossReviewTarget?.model}
        providers={p.harnessPickerData?.providers || []}
        busy={crossReviewing}
        error={crossReviewError}
        onClose={() => { setCrossReviewTarget(null); setCrossReviewError(''); }}
        onSubmit={submitCrossReview}
      />
      <FinGPTFilePreviewModal
        file={auditPreviewFile}
        sessionId={p.sessionId}
        m2={t.m2}
        onClose={() => setAuditPreviewFile(null)}
        onOpenInPanel={(target) => {
          setAuditPreviewFile(null);
          openWorkspaceFileInPanel(target);
        }}
      />
      <FinGPTMaterialModal
        open={materialModalOpen}
        onClose={() => setMaterialModalOpen(false)}
        m2={t.m2}
        onUploadFallback={(files) => t.upload(files)}
        onMaterialsAdded={() => { if (m2Enabled && !home) setM2Tab('files'); }}
      />
      <GlassModal open={side} title="研究任务" drawer onClose={() => setSide(false)}>{side && history}</GlassModal>
      <GlassModal
        open={Boolean(panel)}
        size="lg"
        drawer={panel === 'detail'}
        onClose={dismiss}
        title={({ manage: '管理研究', trash: '删除研究', detail: '研究详情', lookup: 'DataHub 检索' } as Record<string, string>)[panel] || 'FinGPT'}
      >
        <div className="fg-dialog">
          {problem && message}
          {loading && <p role="status">正在读取 DataHub…</p>}
          {selected && panel === 'manage' && (
            <>
              <input className="rwb-input" aria-label="研究标题" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={80} />
              <div className="fg-row">
                <Button variant="primary" disabled={!title.trim()} onClick={() => void run(async () => { await t.rename(selected.id, title.trim()); dismiss(); })}>重命名</Button>
                <Button disabled={selected.running} variant="danger" onClick={() => openPanel('trash')}>删除</Button>
              </div>
            </>
          )}
          {selected && panel === 'trash' && (
            <>
              <p>将「{selected.title}」移到回收站？</p>
              <div className="fg-row">
                <Button onClick={dismiss}>取消</Button>
                <Button variant="danger" onClick={() => void run(async () => { await t.trash(selected.id); dismiss(); })}>删除</Button>
              </div>
            </>
          )}
          {panel === 'detail' && !deskOpen && desk}
          {panel === 'lookup' && output && (
            <>
              <strong>{output.tool_name} · {output.provider || output.source}</strong>
              <small>{output.as_of || output.retrieved_at}</small>
              {output.rows.map((r, i) => <pre key={i}>{JSON.stringify(r, null, 2)}</pre>)}
              {output.limitations?.map((v, i) => <small key={i}>{v}</small>)}
              {output.export_url && <a href={sanitizeHref(output.export_url)} download>下载 CSV</a>}
            </>
          )}
        </div>
      </GlassModal>
    </div>
  );
}
