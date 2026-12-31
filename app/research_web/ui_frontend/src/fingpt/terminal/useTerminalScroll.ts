import type React from 'react';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { smoothScrollToBottom, syncScrollEdgeFade } from '../../FinGPTHistorySidebar';
import type { Answer } from '../fingpt-types';

export interface UseTerminalScrollArgs {
  home: boolean;
  running: boolean;
  workspace: string;
  focus: number;
  setFocus: React.Dispatch<React.SetStateAction<number>>;
  railTurnsCount: number;
  messagesProp: unknown;
  stepsLength: number;
  deskAnswerLength?: number;
  record?: Answer;
  refsLength: number;
  notesLength: number;
}

export function useTerminalScroll({
  home,
  running,
  workspace,
  focus,
  setFocus,
  railTurnsCount,
  messagesProp,
  stepsLength,
  deskAnswerLength,
  record,
  refsLength,
  notesLength,
}: UseTerminalScrollArgs) {
  const feed = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [away, setAway] = useState(false);
  const [deskAway, setDeskAway] = useState(false);
  const deskScroll = useRef<HTMLDivElement>(null);
  const notesScroll = useRef(true);
  const feedProgrammaticScroll = useRef(false);
  const feedLastScrollTop = useRef(0);
  const feedTouchStartY = useRef(0);
  const feedScrollTimer = useRef<number | null>(null);
  const deskProgrammaticScroll = useRef(false);
  const deskLastScrollTop = useRef(0);
  const deskTouchStartY = useRef(0);
  const deskScrollTimer = useRef<number | null>(null);
  const [activeQuestion, setActiveQuestion] = useState(0);

  function trackQuestion(el: HTMLDivElement) {
    if (railTurnsCount < 1) return;
    if (railTurnsCount === 1) {
      setActiveQuestion(0);
      return;
    }
    const nodes = el.querySelectorAll<HTMLElement>('.fg-user');
    let index = nodes.length - 1;
    if (el.scrollTop + el.clientHeight < el.scrollHeight - 1) {
      const threshold = el.scrollTop + el.clientHeight * 0.15;
      while (index > 0 && nodes[index].offsetTop > threshold) index--;
    }
    setActiveQuestion(Math.max(0, index));
  }

  function jumpQuestion(index: number) {
    const el = feed.current;
    const target = el?.querySelectorAll<HTMLElement>('.fg-user')[index];
    if (!el || !target) return;
    follow.current = index === railTurnsCount - 1;
    el.scrollTop = Math.max(0, target.offsetTop - 12);
    setActiveQuestion(index);
  }

  const releaseFeedAutoFollow = () => {
    feedProgrammaticScroll.current = false;
    follow.current = false;
    if (feedScrollTimer.current !== null) {
      globalThis.clearTimeout(feedScrollTimer.current);
      feedScrollTimer.current = null;
    }
  };

  const releaseDeskAutoFollow = () => {
    deskProgrammaticScroll.current = false;
    notesScroll.current = false;
    if (deskScrollTimer.current !== null) {
      globalThis.clearTimeout(deskScrollTimer.current);
      deskScrollTimer.current = null;
    }
  };

  const handleFeedScroll = (n: HTMLDivElement) => {
    trackQuestion(n);
    syncScrollEdgeFade(n);
    const nearBottom = n.scrollHeight - n.scrollTop - n.clientHeight < 80;
    if (nearBottom) {
      feedProgrammaticScroll.current = false;
      if (feedScrollTimer.current !== null) {
        globalThis.clearTimeout(feedScrollTimer.current);
        feedScrollTimer.current = null;
      }
      follow.current = true;
      setAway(false);
    } else if (!feedProgrammaticScroll.current) {
      follow.current = false;
      setAway(true);
    } else if (n.scrollTop < feedLastScrollTop.current - 2) {
      releaseFeedAutoFollow();
      setAway(true);
    }
    feedLastScrollTop.current = n.scrollTop;
  };

  const handleFeedScrollToBottom = () => {
    const el = feed.current;
    if (!el) return;
    feedProgrammaticScroll.current = true;
    feedLastScrollTop.current = el.scrollTop;
    follow.current = true;
    setAway(false);
    smoothScrollToBottom(el);
    if (feedScrollTimer.current !== null) {
      globalThis.clearTimeout(feedScrollTimer.current);
      feedScrollTimer.current = null;
    }
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 80) {
      feedProgrammaticScroll.current = false;
      syncScrollEdgeFade(el);
      return;
    }
    feedScrollTimer.current = globalThis.setTimeout(() => {
      feedProgrammaticScroll.current = false;
      feedScrollTimer.current = null;
      if (feed.current) handleFeedScroll(feed.current);
    }, 1200) as unknown as number;
  };

  const handleMainWheel = (e: React.WheelEvent<HTMLDivElement>) => {
    const feedEl = feed.current;
    if (!feedEl || e.ctrlKey || !e.deltaY) return;
    if (feedEl.scrollHeight <= feedEl.clientHeight + 1) return;
    const target = e.target as HTMLElement | null;
    if (!target || feedEl.contains(target)) return;
    let node: HTMLElement | null = target;
    while (node && node !== e.currentTarget) {
      if (
        node.matches?.(
          'dialog, [role="dialog"], [role="menu"], [role="listbox"], .fg-add-menu, .fg-picker-pop, .fg-collab-popover, .fg-compare-win-menu, .fg-compare-search-menu, .fg-ac-list, .fg-quote-popover',
        )
      ) {
        return;
      }
      const oy = globalThis.getComputedStyle?.(node).overflowY;
      if ((oy === 'auto' || oy === 'scroll' || oy === 'overlay') && node.scrollHeight > node.clientHeight + 1) {
        const canScrollUp = e.deltaY < 0 && node.scrollTop > 0;
        const canScrollDown = e.deltaY > 0 && node.scrollTop + node.clientHeight < node.scrollHeight - 1;
        if (canScrollUp || canScrollDown) return;
      }
      node = node.parentElement;
    }
    const dy = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * feedEl.clientHeight : e.deltaY;
    if (dy < 0) releaseFeedAutoFollow();
    feedEl.scrollTop += dy;
  };

  const handleDeskScroll = (el: HTMLDivElement) => {
    syncScrollEdgeFade(el);
    const nearBottom = el.scrollHeight - el.clientHeight - el.scrollTop < 65;
    if (nearBottom) {
      deskProgrammaticScroll.current = false;
      if (deskScrollTimer.current !== null) {
        globalThis.clearTimeout(deskScrollTimer.current);
        deskScrollTimer.current = null;
      }
      notesScroll.current = true;
      setDeskAway(false);
    } else if (!deskProgrammaticScroll.current) {
      notesScroll.current = false;
      setDeskAway(true);
    } else if (el.scrollTop < deskLastScrollTop.current - 2) {
      releaseDeskAutoFollow();
      setDeskAway(true);
    }
    deskLastScrollTop.current = el.scrollTop;
  };

  const handleDeskScrollToBottom = () => {
    const el = deskScroll.current;
    if (!el) return;
    deskProgrammaticScroll.current = true;
    deskLastScrollTop.current = el.scrollTop;
    notesScroll.current = true;
    setDeskAway(false);
    setFocus(0);
    smoothScrollToBottom(el);
    if (deskScrollTimer.current !== null) {
      globalThis.clearTimeout(deskScrollTimer.current);
      deskScrollTimer.current = null;
    }
    if (el.scrollHeight - el.clientHeight - el.scrollTop < 65) {
      deskProgrammaticScroll.current = false;
      syncScrollEdgeFade(el);
      return;
    }
    deskScrollTimer.current = globalThis.setTimeout(() => {
      deskProgrammaticScroll.current = false;
      deskScrollTimer.current = null;
      if (deskScroll.current) handleDeskScroll(deskScroll.current);
    }, 1200) as unknown as number;
  };

  useLayoutEffect(() => {
    const el = feed.current;
    if (!el) return;
    if (follow.current && !feedProgrammaticScroll.current) el.scrollTop = el.scrollHeight;
    trackQuestion(el);
    syncScrollEdgeFade(el);
  }, [messagesProp, stepsLength, deskAnswerLength, record, railTurnsCount]);

  useLayoutEffect(() => {
    const el = feed.current;
    if (!el) return;
    syncScrollEdgeFade(el);
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => {
      if (follow.current && !feedProgrammaticScroll.current) el.scrollTop = el.scrollHeight;
      syncScrollEdgeFade(el);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [home]);

  useLayoutEffect(() => {
    const el = deskScroll.current;
    if (!el) return;
    if (notesScroll.current && !deskProgrammaticScroll.current && !focus && running) el.scrollTop = el.scrollHeight;
    syncScrollEdgeFade(el);
  }, [refsLength, notesLength, running, workspace, focus]);

  useEffect(
    () => () => {
      if (feedScrollTimer.current !== null) globalThis.clearTimeout(feedScrollTimer.current);
      if (deskScrollTimer.current !== null) globalThis.clearTimeout(deskScrollTimer.current);
    },
    [],
  );

  return {
    feed,
    follow,
    away,
    setAway,
    deskAway,
    deskScroll,
    notesScroll,
    feedTouchStartY,
    deskTouchStartY,
    activeQuestion,
    trackQuestion,
    jumpQuestion,
    releaseFeedAutoFollow,
    releaseDeskAutoFollow,
    handleFeedScroll,
    handleFeedScrollToBottom,
    handleMainWheel,
    handleDeskScroll,
    handleDeskScrollToBottom,
  };
}
