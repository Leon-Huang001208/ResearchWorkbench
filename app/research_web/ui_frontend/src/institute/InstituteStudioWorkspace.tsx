import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Button,
  RefreshButton,
  StateView,
  StatusBanner,
  notifyToast,
} from '../components';
import { ShellIcon } from '../icons';
import {
  ensurePaperclipRunning,
  fetchPaperclipStatus,
  normalizeInstituteSection,
} from './api';
import type { InstituteSection, PaperclipStatusPayload } from './types';
import '../styles/vibe-institute-studio.css';

const PAPERCLIP_MOUNT_PREFIX = '/paperclip-app';
const DEFAULT_COMPANY_PREFIX = 'RWB';

interface HashRouteState {
  section: InstituteSection;
  agentId: string;
}

function parseInstituteHash(): HashRouteState {
  if (typeof window === 'undefined') {
    return { section: 'dashboard', agentId: '' };
  }
  const rawHash = window.location.hash || '';
  const queryIdx = rawHash.indexOf('?');
  if (queryIdx < 0) {
    return { section: 'dashboard', agentId: '' };
  }
  const params = new URLSearchParams(rawHash.slice(queryIdx + 1));
  return {
    section: normalizeInstituteSection(params.get('section')),
    agentId: String(params.get('agent') || '').trim(),
  };
}

function syncInstituteHash(section: InstituteSection, agentId?: string): void {
  if (typeof window === 'undefined') return;
  const currentHash = window.location.hash || '';
  if (currentHash && !currentHash.startsWith('#/institute')) return;
  const params = new URLSearchParams();
  params.set('section', section);
  if ((section === 'chat' || section === 'agents') && agentId) {
    params.set('agent', agentId);
  }
  const nextHash = `#/institute?${params.toString()}`;
  if (window.location.hash !== nextHash) {
    try {
      window.history.replaceState(null, '', nextHash);
    } catch {
      window.location.hash = nextHash;
    }
  }
}

export function mapSectionToPaperclipPath(
  companyPrefix: string,
  section: InstituteSection,
  agentId?: string,
): string {
  const prefix = (companyPrefix || DEFAULT_COMPANY_PREFIX).trim() || DEFAULT_COMPANY_PREFIX;
  const safeAgent = (agentId || '').trim();
  switch (section) {
    case 'dashboard':
      return `/${prefix}/dashboard`;
    case 'chat':
      return safeAgent
        ? `/${prefix}/chats/${encodeURIComponent(safeAgent)}`
        : `/${prefix}/chats`;
    case 'agents':
      return safeAgent
        ? `/${prefix}/agents/${encodeURIComponent(safeAgent)}`
        : `/${prefix}/agents`;
    case 'org':
      return `/${prefix}/org`;
    case 'tasks':
      return `/${prefix}/issues`;
    case 'projects':
      return `/${prefix}/projects`;
    case 'skills':
      return `/${prefix}/skills`;
    case 'decisions':
      return `/${prefix}/approvals`;
    case 'goals':
      return `/${prefix}/goals`;
    case 'routines':
      return `/${prefix}/routines`;
    case 'artifacts':
      return `/${prefix}/artifacts`;
    case 'cases':
      return `/${prefix}/records`;
    case 'connectors':
      return `/${prefix}/apps`;
    case 'audit':
      return `/${prefix}/activity`;
    case 'status':
      return `/${prefix}/status`;
    default:
      return `/${prefix}/dashboard`;
  }
}

export function mapPaperclipPathToSection(
  rawPathname: string,
  companyPrefix: string,
): InstituteSection | null {
  const pathname = (rawPathname || '').trim();
  if (!pathname) return null;
  let rest = pathname;
  if (rest === PAPERCLIP_MOUNT_PREFIX || rest.startsWith(`${PAPERCLIP_MOUNT_PREFIX}/`)) {
    rest = rest.slice(PAPERCLIP_MOUNT_PREFIX.length) || '/';
  }
  const prefix = (companyPrefix || DEFAULT_COMPANY_PREFIX).trim() || DEFAULT_COMPANY_PREFIX;
  const parts = rest.split('/').filter(Boolean);
  if (!parts.length) return 'dashboard';
  const offset = parts[0].toUpperCase() === prefix.toUpperCase() ? 1 : 0;
  const seg = (parts[offset] || 'dashboard').toLowerCase();
  if (seg === 'dashboard') return 'dashboard';
  if (seg === 'chats' || seg === 'chat' || seg === 'board-chat') return 'chat';
  if (seg === 'org') return 'org';
  if (seg === 'agents') return 'agents';
  if (seg === 'issues' || seg === 'tasks') return 'tasks';
  if (seg === 'projects') return 'projects';
  if (seg === 'skills') return 'skills';
  if (seg === 'decisions' || seg === 'approvals') return 'decisions';
  if (seg === 'goals') return 'goals';
  if (seg === 'routines') return 'routines';
  if (seg === 'artifacts') return 'artifacts';
  if (seg === 'records' || seg === 'cases') return 'cases';
  if (seg === 'apps' || seg === 'connectors') return 'connectors';
  if (seg === 'activity' || seg === 'audit') return 'audit';
  if (seg === 'status' || seg === 'status-cards') return 'status';
  return null;
}

function readRwbThemePayload(): {
  type: 'rwb:theme-sync';
  theme: string;
  preset: string;
  contrast: string;
} {
  const root = typeof document !== 'undefined' ? document.documentElement : null;
  const theme = (root?.getAttribute('data-theme') || 'light').trim() || 'light';
  const preset = (root?.getAttribute('data-theme-preset') || 'zinc').trim() || 'zinc';
  const contrast = (root?.getAttribute('data-contrast') || 'normal').trim() || 'normal';
  return { type: 'rwb:theme-sync', theme, preset, contrast };
}

export interface InstituteStudioWorkspaceProps {
  initialSection?: InstituteSection;
  initialAgentId?: string;
}

export function InstituteStudioWorkspace({
  initialSection,
  initialAgentId,
}: InstituteStudioWorkspaceProps = {}) {
  const initialRoute = useMemo(() => {
    const fromHash = parseInstituteHash();
    return {
      section: initialSection ? normalizeInstituteSection(initialSection) : fromHash.section,
      agentId: initialAgentId || fromHash.agentId,
    };
  }, [initialSection, initialAgentId]);

  const [section, setSection] = useState<InstituteSection>(initialRoute.section);
  const [agentId, setAgentId] = useState<string>(initialRoute.agentId);

  const [status, setStatus] = useState<PaperclipStatusPayload | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [starting, setStarting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const frameLoadedRef = useRef<boolean>(false);
  const initialSrcRef = useRef<string | null>(null);
  const lastReportedPathRef = useRef<string>('');
  const lastSentPathRef = useRef<string>('');
  const hasLoadedStatusRef = useRef<boolean>(false);

  const companyPrefix = useMemo(() => {
    const raw = status?.company_prefix?.trim();
    return raw || DEFAULT_COMPANY_PREFIX;
  }, [status?.company_prefix]);

  const desiredPaperclipPath = useMemo(
    () => mapSectionToPaperclipPath(companyPrefix, section, agentId),
    [companyPrefix, section, agentId],
  );

  // Sync section when props change (e.g., clicking PrimaryRail hover menu links).
  useEffect(() => {
    if (!initialSection) return;
    const nextSec = normalizeInstituteSection(initialSection);
    const nextAgent = (initialAgentId || '').trim();
    setSection(nextSec);
    setAgentId(nextAgent);
  }, [initialSection, initialAgentId]);

  // Listen for direct hash changes while staying on #/institute.
  useEffect(() => {
    const onHashChange = () => {
      const rawHash = window.location.hash || '';
      if (!rawHash.startsWith('#/institute')) return;
      const parsed = parseInstituteHash();
      setSection(parsed.section);
      setAgentId(parsed.agentId);
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const loadStatus = useCallback(async (opts?: { silent?: boolean; signal?: AbortSignal }) => {
    const silent = Boolean(opts?.silent && hasLoadedStatusRef.current);
    if (silent) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }
    setError(null);
    try {
      const payload = await fetchPaperclipStatus(opts?.signal);
      if (opts?.signal?.aborted) return;
      hasLoadedStatusRef.current = true;
      setStatus(payload);
    } catch (err) {
      if (opts?.signal?.aborted) return;
      setError(err instanceof Error ? err.message : '无法读取 Paperclip 8090 运行状态');
    } finally {
      if (!opts?.signal?.aborted) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadStatus({ signal: controller.signal });
    return () => controller.abort();
  }, [loadStatus]);

  const handleEnsureRunning = useCallback(async () => {
    setStarting(true);
    setError(null);
    try {
      const payload = await ensurePaperclipRunning();
      hasLoadedStatusRef.current = true;
      setStatus(payload);
      if (payload.running) {
        initialSrcRef.current = null;
        frameLoadedRef.current = false;
        notifyToast('已启动 8090 投研 Paperclip 引擎', { tone: 'success' });
      } else {
        const msg = payload.detail || 'Paperclip 8090 启动后仍未就绪，请检查本机日志';
        setError(msg);
        notifyToast(msg, { tone: 'error' });
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : '一键启动 Paperclip 8090 失败';
      setError(msg);
      notifyToast(msg, { tone: 'error' });
    } finally {
      setStarting(false);
    }
  }, []);

  const postThemeSync = useCallback(() => {
    const win = iframeRef.current?.contentWindow;
    if (!win || typeof window === 'undefined') return;
    try {
      win.postMessage(readRwbThemePayload(), window.location.origin);
    } catch {
      // Ignore cross-frame timing errors before frame initialization completes.
    }
  }, []);

  const postNavigate = useCallback((targetPath: string) => {
    const win = iframeRef.current?.contentWindow;
    if (!win || typeof window === 'undefined' || !frameLoadedRef.current) return;
    if (lastSentPathRef.current === targetPath) return;
    lastSentPathRef.current = targetPath;
    try {
      win.postMessage(
        { type: 'rwb:paperclip-navigate', path: targetPath },
        window.location.origin,
      );
    } catch {
      // Ignore transient navigation errors.
    }
  }, []);

  // Push RWB dark/light + 6 presets + contrast changes immediately to the embedded iframe.
  useEffect(() => {
    if (!status?.running || typeof document === 'undefined') return;
    postThemeSync();
    const observer = new MutationObserver(() => {
      postThemeSync();
    });
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: [
        'data-theme',
        'data-theme-preset',
        'data-contrast',
        'data-contrast-level',
        'data-contrast-custom',
        'style',
      ],
    });
    return () => observer.disconnect();
  }, [status?.running, postThemeSync]);

  // Listen to route updates posted from the Paperclip iframe to keep RWB hash in sync.
  useEffect(() => {
    if (!status?.running) return;
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      const data = event.data as Record<string, unknown> | null;
      if (!data || typeof data !== 'object' || data.type !== 'rwb:paperclip-route') return;
      const reportedPathname = typeof data.pathname === 'string' ? data.pathname : '';
      if (!reportedPathname) return;
      lastReportedPathRef.current = reportedPathname;
      lastSentPathRef.current = reportedPathname;
      const mapped = mapPaperclipPathToSection(reportedPathname, companyPrefix);
      if (mapped) {
        syncInstituteHash(mapped);
      }
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [status?.running, companyPrefix]);

  // Navigate inside the live Paperclip SPA whenever parent section/agent changes.
  useEffect(() => {
    if (!status?.running || !frameLoadedRef.current) return;
    if (lastReportedPathRef.current === desiredPaperclipPath) return;
    postNavigate(desiredPaperclipPath);
  }, [status?.running, desiredPaperclipPath, postNavigate]);

  // Freeze initial iframe src once Paperclip is running so subsequent section switches use postMessage.
  const frameSrc = useMemo(() => {
    if (!status?.running) {
      initialSrcRef.current = null;
      return '';
    }
    if (!initialSrcRef.current) {
      initialSrcRef.current = `${PAPERCLIP_MOUNT_PREFIX}${desiredPaperclipPath}`;
      lastSentPathRef.current = desiredPaperclipPath;
    }
    return initialSrcRef.current;
  }, [status?.running, desiredPaperclipPath]);

  const handleFrameLoad = useCallback(() => {
    frameLoadedRef.current = true;
    postThemeSync();
    if (lastSentPathRef.current !== desiredPaperclipPath) {
      postNavigate(desiredPaperclipPath);
    }
  }, [postThemeSync, postNavigate, desiredPaperclipPath]);

  if (loading && !status) {
    return (
      <div className="inst-pc-loading">
        <StateView
          variant="loading"
          layout="detail"
          title="正在连接 8090 投研研究所（Paperclip）"
        />
      </div>
    );
  }

  if (!status?.running) {
    return (
      <section className="inst-pc-offline" aria-label="投研研究所 Paperclip 状态">
        <div className="inst-pc-offline-inner">
          <div className="inst-pc-offline-head">
            <span className="inst-pc-offline-icon" aria-hidden="true">
              <ShellIcon name="robot" className="inst-icon-md" />
            </span>
            <h1 className="inst-pc-offline-title">投研研究所 Paperclip 引擎未运行</h1>
          </div>
          <p className="inst-pc-offline-desc">
            {status?.detail ||
              '受管本机 Paperclip 实例（127.0.0.1:8090）尚未启动。点击下方按钮即可一键拉起并自动校验「投研研究所 (RWB)」15 位研究员组织树与任务空间。'}
          </p>
          {error ? (
            <StatusBanner tone="danger" title="状态检查或启动异常">
              {error}
            </StatusBanner>
          ) : null}
          <div className="inst-pc-offline-meta">
            <span>
              受管上游：<code>{status?.upstream_url || 'http://127.0.0.1:8090'}</code>
            </span>
            <span>
              接入模式：<code>同源反代 /paperclip-app</code>
            </span>
          </div>
          <div className="inst-pc-offline-actions">
            <Button
              variant="primary"
              pending={starting}
              onClick={() => void handleEnsureRunning()}
            >
              <ShellIcon name="play" className="inst-icon-xs" />
              一键启动 8090 投研 Paperclip
            </Button>
            <RefreshButton
              loading={refreshing}
              label="刷新状态"
              onClick={() => void loadStatus({ silent: true })}
            />
          </div>
        </div>
      </section>
    );
  }

  return (
    <div className="inst-pc-host" data-paperclip-company={companyPrefix}>
      <iframe
        ref={iframeRef}
        className="inst-pc-frame"
        src={frameSrc}
        title="投研研究所 · Paperclip"
        allow="clipboard-read; clipboard-write"
        onLoad={handleFrameLoad}
      />
    </div>
  );
}

export default InstituteStudioWorkspace;
