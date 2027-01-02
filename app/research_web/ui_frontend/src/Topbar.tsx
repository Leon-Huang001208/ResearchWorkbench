import { marketLabel, overseasIndices, rankCandidates } from './asset-candidates';
import { fetchMultiAssetDirectoryItems } from './AssetSearchBox';
import type { AssetSearchItem } from './workspace-types';
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Badge, Button, Field, GlassModal, SecretInput, StatusBanner, notifyToast } from './components';
import { ShellIcon } from './icons';
import { getPageGuideShortcuts, resolvePageGuide } from './page-guide-catalog';
import type { RailAccountSummary } from './PrimaryRail';
import { GLOBAL_INBOX_COUNT_EVENT, GLOBAL_INBOX_TOGGLE_EVENT } from './GlobalInboxDrawer';
import {
  clearSafeReturnAnchor,
  evaluateSafeReturn,
  readSafeReturnAnchor,
  SAFE_RETURN_CHANGE_EVENT,
  type SafeReturnAnchor,
  type SafeReturnDecision,
} from './safe-return';

interface AppNavHistoryState {
  entries: string[];
  index: number;
  navigating: boolean;
}

const MAX_NAV_HISTORY = 100;

function normalizeRouteHash(raw: string): string {
  const trimmed = (raw || '').trim();
  if (!trimmed || trimmed === '#' || trimmed === '#/') return '#/market';
  return trimmed.startsWith('#') ? trimmed : `#${trimmed}`;
}

let appNavHistory: AppNavHistoryState | null = null;

function getAppNavHistory(): AppNavHistoryState {
  if (!appNavHistory) {
    const initial = normalizeRouteHash(
      typeof window !== 'undefined' ? window.location?.hash || '' : '',
    );
    appNavHistory = { entries: [initial], index: 0, navigating: false };
  }
  return appNavHistory;
}

function recordAppNavHash(nextHash: string): AppNavHistoryState {
  const hist = getAppNavHistory();
  const normalized = normalizeRouteHash(nextHash);
  if (hist.navigating) {
    hist.navigating = false;
    if (hist.entries[hist.index] !== normalized) {
      hist.entries[hist.index] = normalized;
    }
    return hist;
  }
  if (hist.entries[hist.index] === normalized) {
    return hist;
  }
  if (hist.index > 0 && hist.entries[hist.index - 1] === normalized) {
    hist.index -= 1;
    return hist;
  }
  if (hist.index < hist.entries.length - 1 && hist.entries[hist.index + 1] === normalized) {
    hist.index += 1;
    return hist;
  }
  const truncated = hist.entries.slice(0, hist.index + 1);
  truncated.push(normalized);
  if (truncated.length > MAX_NAV_HISTORY) {
    truncated.shift();
  }
  hist.entries = truncated;
  hist.index = truncated.length - 1;
  return hist;
}

export interface SearchSessionResult {
  id: string;
  title: string;
  href: string;
  pageLabel: string;
  snippet?: string;
}

export type SearchCapabilityAttr =
  | 'data-tool-detail'
  | 'data-data-capability-detail'
  | 'data-report-workflow-detail'
  | 'data-skill-detail'
  | 'data-skill-shortcut';

export interface SearchCapabilityResult {
  kind: 'skill' | 'tool' | 'data' | 'report-workflow';
  id: string;
  name: string;
  description: string;
  detailAttr: SearchCapabilityAttr;
}

export interface SearchResultsModel {
  isClawNative: boolean;
  pending: boolean;
  error: string;
  unavailableCount: number;
  hasMore: boolean;
  heading: string;
  emptyText: string;
  sessions: SearchSessionResult[];
  capabilities: SearchCapabilityResult[];
}

export interface TopbarProps {
  secondaryOpen: boolean;
  searchOpen: boolean;
  searchQuery: string;
  breadcrumb?: { moduleLabel: string; sectionLabel?: string } | null;
  hasContextControl?: boolean;
  hasSidebarControl?: boolean;
  onToggleResearchHistory?: () => void;
  contextOpen?: boolean;
  settingsActive?: boolean;
  showManagement?: boolean;
  account?: RailAccountSummary | null;
  inboxActionCount?: number;
  onOpenInbox?: () => void;
  runtimeStatus: { label: string; tone: 'warning' | 'danger'; title: string } | null;
  searchResults: SearchResultsModel;
}

const RECENT_VISITS_KEY = 'rwb.cmdk.recent.v1';
const MAX_RECENT_VISITS = 5;

interface RecentVisitEntry {
  href: string;
  label: string;
  group: string;
}

function readRecentVisits(): RecentVisitEntry[] {
  try {
    const raw = window.localStorage.getItem(RECENT_VISITS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is RecentVisitEntry => Boolean(item?.href && item?.label))
      .slice(0, MAX_RECENT_VISITS);
  } catch {
    return [];
  }
}

function saveRecentVisit(entry: RecentVisitEntry): RecentVisitEntry[] {
  const prev = readRecentVisits().filter((item) => item.href !== entry.href);
  const next = [entry, ...prev].slice(0, MAX_RECENT_VISITS);
  try {
    window.localStorage.setItem(RECENT_VISITS_KEY, JSON.stringify(next));
  } catch {
    /* ignore storage errors */
  }
  return next;
}

function readTopbarBasePath(): string {
  const fromGlobal = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__;
  if (typeof fromGlobal === 'string' && /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(fromGlobal)) {
    return fromGlobal;
  }
  const meta =
    typeof document !== 'undefined' && typeof document.querySelector === 'function'
      ? document.querySelector('meta[name="rwb-base-path"]')?.getAttribute?.('content') || ''
      : '';
  return /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(meta) ? meta : '';
}

function MustChangePasswordGuard() {
  const [required, setRequired] = useState(false);
  const [curPw, setCurPw] = useState('');
  const [newPw, setNewPw] = useState('');
  const [confirmPw, setConfirmPw] = useState('');
  const [busy, setBusy] = useState(false);
  const [errorText, setErrorText] = useState('');

  useEffect(() => {
    if (typeof fetch !== 'function') return;
    let cancelled = false;
    const base = readTopbarBasePath();
    void fetch(`${base}/api/server/me`, { credentials: 'same-origin', cache: 'no-store' })
      .then((res) => (res.ok ? res.json() : null))
      .then((data: { must_change_password?: boolean } | null) => {
        if (!cancelled && data?.must_change_password === true) {
          setRequired(true);
        }
      })
      .catch(() => {
        /* ignore in standalone mode */
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!required) return null;

  const base = readTopbarBasePath();

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setErrorText('');
    if (!curPw) {
      setErrorText('请输入当前初始密码。');
      return;
    }
    if (newPw.length < 8) {
      setErrorText('新密码至少需要 8 个字符。');
      return;
    }
    if (newPw !== confirmPw) {
      setErrorText('两次输入的新密码不一致。');
      return;
    }
    setBusy(true);
    try {
      const res = await fetch(`${base}/api/server/me/password`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ current_password: curPw, new_password: newPw }),
      });
      const data = (await res.json().catch(() => null)) as {
        error?: { message?: string; code?: string };
      } | null;
      if (!res.ok) {
        setErrorText(data?.error?.message || data?.error?.code || '修改密码失败，请检查当前密码。');
        return;
      }
      setRequired(false);
      setCurPw('');
      setNewPw('');
      setConfirmPw('');
      notifyToast('密码已更新，可以开始使用工作台', { tone: 'success' });
      globalThis.location?.reload?.();
    } catch {
      setErrorText('网络异常，请重试。');
    } finally {
      setBusy(false);
    }
  };

  const handleLogout = async () => {
    try {
      await fetch(`${base}/api/server/logout`, { method: 'POST', credentials: 'same-origin' });
    } finally {
      globalThis.location?.assign?.(`${base}/auth`);
    }
  };

  return (
    <GlassModal
      open
      title="首次登录请修改初始密码"
      size="sm"
      closeOnBackdrop={false}
      closeOnEscape={false}
      onClose={() => {
        /* mandatory until changed */
      }}
      footer={
        <div className="rwb-action-row">
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => void handleLogout()}>
            退出登录
          </Button>
          <Button
            type="submit"
            form="rwb-must-change-pw-form"
            size="sm"
            variant="primary"
            pending={busy}
          >
            保存新密码
          </Button>
        </div>
      }
    >
      <form id="rwb-must-change-pw-form" className="rwb-stack-sm" onSubmit={handleSubmit}>
        <p className="rwb-muted-sm">
          管理员已要求此账号先更新初始密码，完成后将立即解锁全部工作台功能。
        </p>
        {errorText ? <StatusBanner tone="danger">{errorText}</StatusBanner> : null}
        <Field label="当前密码" required>
          {(attrs) => (
            <SecretInput
              {...attrs}
              autoComplete="current-password"
              value={curPw}
              onChange={(e) => setCurPw(e.currentTarget.value)}
            />
          )}
        </Field>
        <Field label="新密码（至少 8 位）" required>
          {(attrs) => (
            <SecretInput
              {...attrs}
              autoComplete="new-password"
              value={newPw}
              onChange={(e) => setNewPw(e.currentTarget.value)}
            />
          )}
        </Field>
        <Field label="确认新密码" required>
          {(attrs) => (
            <SecretInput
              {...attrs}
              autoComplete="new-password"
              value={confirmPw}
              onChange={(e) => setConfirmPw(e.currentTarget.value)}
            />
          )}
        </Field>
      </form>
    </GlassModal>
  );
}

function buildAssetOverviewHref(asset: string, assetType = 'stock'): string {
  const params = new URLSearchParams({
    view: 'overview',
    asset: asset.trim().toUpperCase(),
    asset_type: ['stock', 'etf', 'index', 'fund', 'theme', 'bond', 'futures', 'commodity'].includes(assetType) ? assetType : 'stock',
  });
  return `#/assets?${params.toString()}`;
}

function detectDirectSymbolQuery(raw: string): { symbol: string; assetType: string } | null {
  const clean = raw.trim().toUpperCase();
  if (/^\d{6}(\.(SH|SZ|BJ))?$/.test(clean)) {
    const isEtf = /^(51|56|58|15|16)/.test(clean);
    return { symbol: clean, assetType: isEtf ? 'etf' : 'stock' };
  }
  return null;
}

function assetTypeLabel(assetType?: string): string {
  if (assetType === 'etf') return 'ETF';
  if (assetType === 'index') return '指数';
  if (assetType === 'fund') return '基金';
  if (assetType === 'bond') return '债券';
  return '个股';
}

const QUICK_COMMANDS: Array<{
  id: string;
  label: string;
  group: string;
  href: string;
  icon: string;
  keywords: string;
}> = [
  { id: 'fingpt', label: 'FinGPT', group: '研究', href: '#/fingpt?view=ask', icon: 'chat', keywords: 'AI 问答 搜索 研究 Agent 数据 查询' },
  { id: 'institute', label: '投研研究所', group: '研究', href: '#/institute', icon: 'robot', keywords: '研究所 投研研究所 多Agent 团队对话 组织架构 技能池 待拍板 Paperclip' },
  { id: 'institute-dashboard', label: '研究所看板', group: '研究所', href: '#/institute?section=dashboard', icon: 'gauge', keywords: '研究所 看板 KPI 审批 Paperclip' },
  { id: 'institute-chat', label: '团队对话', group: '研究所', href: '#/institute?section=chat', icon: 'chat', keywords: '研究所 团队对话 1v1 研究员 讨论' },
  { id: 'institute-tasks', label: '任务工单', group: '研究所', href: '#/institute?section=tasks', icon: 'listChecks', keywords: '研究所 任务工单 工单 派发 执行' },
  { id: 'institute-projects', label: '研究所专题', group: '研究所', href: '#/institute?section=projects', icon: 'folder', keywords: '研究所 专题 目标 OKR 课题' },
  { id: 'institute-org', label: '组织架构', group: '研究所', href: '#/institute?section=org', icon: 'network', keywords: '研究所 组织架构 三级 汇报链 投委会' },
  { id: 'institute-agents', label: '研究员', group: '研究所', href: '#/institute?section=agents', icon: 'robot', keywords: '研究所 研究员 Agent 提示词 模型 预算' },
  { id: 'institute-skills', label: '技能池', group: '研究所', href: '#/institute?section=skills', icon: 'spark', keywords: '研究所 技能池 Skill PIT 模板 沉淀' },
  { id: 'market-dashboard', label: '市场全景', group: '市场', href: '#/market', icon: 'gauge', keywords: '市场 全景 全球指数 广度 规模风向标 大盘' },
  { id: 'market-ranking', label: '综合排名', group: '市场', href: '#/market?view=ranking', icon: 'candles', keywords: '综合排名 九宫格 涨跌幅 5分钟 换手率 个股热图 成交额' },
  { id: 'market-sectors', label: '板块与情绪', group: '市场', href: '#/market?view=sectors', icon: 'network', keywords: '板块 行业 概念 涨停池 连板梯队 资金流向 热图' },
  { id: 'assets-search', label: '全市场看盘', group: '资产', href: '#/assets/search', icon: 'search', keywords: '资产 全市场看盘 搜索 检索 个股 指数 ETF 基金 债券 行情' },
  { id: 'assets-stocks', label: '自选终端', group: '资产', href: '#/assets', icon: 'candles', keywords: '资产 自选终端 自选股 预定义板块 批量导入 个股 指数 ETF 基金 债券 K线 趋势线' },
  { id: 'overview', label: '总览', group: '总览', href: '#/overview', icon: 'calendarClock', keywords: '总览 今日 全景 架构 数据流 RSI 风险 关键变化 等我决定 继续工作 选择研报' },
  { id: 'fingpt-rsi-workbench', label: '策略研究', group: '研究', href: '#/fingpt?view=projects&rsi=evidence', icon: 'chart', keywords: 'FinGPT 策略研究 策略研究工作台 RSI 原文证据 数据核验 策略复现 研究验收 账户回测 模拟运行 策略改进 独立复核 全局急停' },
  { id: 'fingpt-projects', label: '研究项目', group: '研究', href: '#/fingpt?view=projects', icon: 'layers', keywords: 'FinGPT 项目工作区 研究草稿 续接 会话 资料' },
  { id: 'intel-discovery', label: '实时资讯', group: '情报', href: '#/intel/discovery', icon: 'radar', keywords: '情报 实时资讯 实时快讯 财联社 新闻 线索 AI 资讯 AIHOT' },
  { id: 'intel-search', label: '研究洞察', group: '情报', href: '#/intel/search', icon: 'search', keywords: '情报 研究洞察 研报 公告 业绩纪要 知识库' },
  { id: 'intel-chain', label: '产业图谱', group: '情报', href: '#/intel/chain', icon: 'network', keywords: '产业链 公司 上下游 环节' },
  { id: 'intel-timeline', label: '财经日历', group: '情报', href: '#/intel/timeline', icon: 'calendarClock', keywords: '情报 财经日历 事件日历 宏观 FOMC CPI 财报 新股 解禁 分红 大会 赛事 休市 节假日' },
  { id: 'frameworks-pulse', label: '今日裁决', group: '逻辑', href: '#/frameworks', icon: 'navLogic', keywords: '逻辑 今日裁决 待审拆解 证伪 冲突 观察池 事件时间轴' },
  { id: 'frameworks-themes', label: '主线图谱', group: '逻辑', href: '#/frameworks/themes', icon: 'network', keywords: '逻辑 主线图谱 研究框架 估值锚 全球锚 Beta周期' },
  { id: 'frameworks-entities', label: '标的库', group: '逻辑', href: '#/frameworks/entities', icon: 'book', keywords: '逻辑 标的库 研究档案 跨界观察池 法证排雷 七维共振 证据' },
  { id: 'simulation-macro', label: '宏观与配置', group: '策略', href: '#/simulation/macro', icon: 'globe', keywords: '策略 宏观 配置 风险预算 土壤 六周期 隐含周期 宽基 利率曲线 美元流动性 CDS 黄金择时' },
  { id: 'simulation-cockpit', label: '框架与轮动', group: '策略', href: '#/simulation/cockpit', icon: 'shield', keywords: '策略 框架 轮动 投研指挥舱 衰减 形态卡 Barra CNE6 申万行业 排雷 因子货架' },
  { id: 'simulation-journal', label: '持仓与风控', group: '策略', href: '#/simulation/journal', icon: 'listChecks', keywords: '策略 持仓 风控 止损 账本 集中度 复盘 卖飞 扛单 排雷 铁律' },
  { id: 'simulation-etf', label: 'ETF 组合模拟', group: '策略', href: '#/simulation/etf', icon: 'pieChart', keywords: '策略 ETF 组合 模拟 回测 再平衡 压力测试 基准 净值' },
  { id: 'simulation-methods', label: '方法论', group: '策略', href: '#/simulation/methods', icon: 'book', keywords: '策略 方法论 框架 宏观 行业 公司 债券 基金 事件 估值 组合' },
  { id: 'reports', label: '报告', group: '报告', href: '#/reports', icon: 'navReports', keywords: '报告 定期 周报 日报 月报 期次 待处理 已定稿 编辑 审阅 定稿 工作室' },
  { id: 'reports-local', label: '本机报告', group: '报告', href: '#/reports?view=local', icon: 'document', keywords: '本机研报 本地报告 研报目录 研报版本 测试材料' },
  { id: 'reports-templates', label: '模板与复盘', group: '报告', href: '#/reports?view=templates', icon: 'layers', keywords: '模板与复盘 模板与规则 观点复盘 智能模板 写作规则 团队模板 历史报告' },
  { id: 'delivery', label: '成果交付中心', group: '成果', href: '#/delivery', icon: 'archive', keywords: '研究任务 单件成果 交付 定稿 缺件' },
  { id: 'topics-embeds', label: '研究看板', group: '专题', href: '#/topics', icon: 'navTopics', keywords: '专题 研究看板 黄金 美元流动性 AInvest AI供给侧 债市 厄尔尼诺 见证逆潮 推理芯片 存储芯片' },
  { id: 'skills', label: '技能', group: '能力', href: '#/skills?kind=skill', icon: 'spark', keywords: '能力 能力中心 技能 工作流 大师视角' },
  { id: 'skills-connector', label: '连接器', group: '能力', href: '#/skills?kind=connector', icon: 'plug', keywords: '能力 连接器 DataHub 工具 MCP 在线调试 数据接口' },
  { id: 'settings', label: '系统设置', group: '系统', href: '#/settings/general', icon: 'settings', keywords: '设置 模型 数据源 账号 主题' },
];

export function Topbar({
  secondaryOpen,
  searchOpen,
  searchQuery,
  breadcrumb = null,
  hasContextControl = false,
  hasSidebarControl = true,
  onToggleResearchHistory,
  contextOpen = false,
  inboxActionCount,
  onOpenInbox,
  runtimeStatus,
  searchResults,
  settingsActive,
}: TopbarProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [navState, setNavState] = useState(() => {
    const hist = getAppNavHistory();
    return { canBack: hist.index > 0, canForward: hist.index < hist.entries.length - 1 };
  });
  const [recentVisits, setRecentVisits] = useState<RecentVisitEntry[]>(() =>
    typeof window !== 'undefined' ? readRecentVisits() : [],
  );
  const [assetHits, setAssetHits] = useState<AssetSearchItem[]>([]);
  const [assetSearching, setAssetSearching] = useState(false);
  const [hasLocalQuery, setHasLocalQuery] = useState(() => Boolean(searchQuery));
  const [currentHash, setCurrentHash] = useState(() =>
    typeof window !== 'undefined' ? window.location?.hash || '' : '',
  );
  const [guideOpen, setGuideOpen] = useState(false);
  const [liveInboxCount, setLiveInboxCount] = useState<number>(() => inboxActionCount || 0);
  const [safeReturnAnchor, setSafeReturnAnchor] = useState<SafeReturnAnchor | null>(() => readSafeReturnAnchor());
  const [returnDiffDecision, setReturnDiffDecision] = useState<SafeReturnDecision | null>(null);

  useEffect(() => {
    if (typeof inboxActionCount === 'number') setLiveInboxCount(inboxActionCount);
  }, [inboxActionCount]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const onCount = (event: Event) => {
      const detail = (event as CustomEvent<{ actionableCount?: number }>).detail;
      if (typeof detail?.actionableCount === 'number') {
        setLiveInboxCount(detail.actionableCount);
      }
    };
    const onSafeReturn = () => setSafeReturnAnchor(readSafeReturnAnchor());
    window.addEventListener(GLOBAL_INBOX_COUNT_EVENT, onCount);
    window.addEventListener(SAFE_RETURN_CHANGE_EVENT, onSafeReturn);
    return () => {
      window.removeEventListener(GLOBAL_INBOX_COUNT_EVENT, onCount);
      window.removeEventListener(SAFE_RETURN_CHANGE_EVENT, onSafeReturn);
    };
  }, []);

  const handleToggleInbox = () => {
    if (onOpenInbox) {
      onOpenInbox();
      return;
    }
    if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function' && typeof CustomEvent === 'function') {
      window.dispatchEvent(new CustomEvent(GLOBAL_INBOX_TOGGLE_EVENT, { detail: { toggle: true } }));
    }
  };

  const handleSafeReturnClick = () => {
    if (!safeReturnAnchor) return;
    const liveVersionHash =
      (globalThis as { __RWB_LIVE_DOC_VERSIONS__?: Record<string, string> }).__RWB_LIVE_DOC_VERSIONS__?.[
        safeReturnAnchor.documentId
      ] || safeReturnAnchor.versionHash;
    const decision = evaluateSafeReturn(safeReturnAnchor, { versionHash: liveVersionHash });
    if (decision.requiresDiffReview) {
      setReturnDiffDecision(decision);
      return;
    }
    clearSafeReturnAnchor();
    if (typeof window !== 'undefined' && window.location) {
      window.location.hash = decision.returnHref;
    }
  };

  const showSafeReturn = Boolean(
    safeReturnAnchor && (settingsActive || /^#\/settings(\/|\?|$)/.test(currentHash)),
  );

  const pageGuide = useMemo(
    () => resolvePageGuide(currentHash, breadcrumb),
    [currentHash, breadcrumb?.moduleLabel, breadcrumb?.sectionLabel],
  );
  const guideShortcuts = useMemo(() => getPageGuideShortcuts(pageGuide), [pageGuide]);

  useEffect(() => {
    setHasLocalQuery(Boolean(searchQuery));
  }, [searchQuery]);

  const handleClearGlobalSearch = () => {
    const input = inputRef.current;
    if (!input) return;
    input.value = '';
    setHasLocalQuery(false);
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.focus({ preventScroll: true });
  };

  useEffect(() => {
    const syncHash = () => {
      const raw = typeof window !== 'undefined' ? window.location?.hash || '' : '';
      setCurrentHash(raw);
      setGuideOpen(false);
      const hist = recordAppNavHash(raw);
      setNavState({
        canBack: hist.index > 0,
        canForward: hist.index < hist.entries.length - 1,
      });
    };
    syncHash();
    window?.addEventListener?.('hashchange', syncHash);
    return () => window?.removeEventListener?.('hashchange', syncHash);
  }, []);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.isComposing || event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key !== '?') return;
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || target?.isContentEditable) return;
      if (searchOpen) return;
      event.preventDefault();
      setGuideOpen((prev) => !prev);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [searchOpen]);

  useEffect(() => {
    if (typeof window === 'undefined' || !window.location) return;
    const hash = normalizeRouteHash(window.location.hash || '');
    if (hash.startsWith('#/settings') || hash.startsWith('#/account')) return;
    const params = new URLSearchParams(hash.split('?')[1] || '');
    const assetParam = params.get('asset');
    const label = assetParam
      ? `${assetParam.toUpperCase()}${breadcrumb?.sectionLabel ? ` · ${breadcrumb.sectionLabel}` : ''}`
      : breadcrumb?.sectionLabel || breadcrumb?.moduleLabel || '';
    const group = breadcrumb?.moduleLabel || '页面';
    if (!label) return;
    setRecentVisits(saveRecentVisit({ href: hash, label, group }));
  }, [breadcrumb?.moduleLabel, breadcrumb?.sectionLabel]);

  useEffect(() => {
    const q = searchQuery.normalize('NFKC').trim();
    if (!searchOpen || q.length < 1) {
      setAssetHits([]);
      setAssetSearching(false);
      return;
    }
    const local = overseasIndices(q);
    setAssetHits(rankCandidates(q, local, 6));
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setAssetSearching(true);
      Promise.all([
        fetch(`/api/research/assets/search?q=${encodeURIComponent(q)}&limit=20`, {
          credentials: 'same-origin',
          signal: controller.signal,
        })
          .then((resp) => (resp.ok ? resp.json() : null))
          .catch(() => null),
        fetchMultiAssetDirectoryItems(q, { limit: 12, signal: controller.signal }),
      ])
        .then(([data, multiItems]) => {
          if (controller.signal.aborted) return;
          const items = Array.isArray(data?.items) ? data.items : [];
          const combined: AssetSearchItem[] = [];
          const seen = new Set<string>();
          for (const row of [...items, ...multiItems, ...local]) {
            const sym = String(row?.asset || '').trim().toUpperCase();
            if (!sym || seen.has(sym)) continue;
            seen.add(sym);
            combined.push(row as AssetSearchItem);
          }
          setAssetHits(rankCandidates(q, combined, 8));
        })
        .catch(() => {
          if (!controller.signal.aborted) setAssetHits(rankCandidates(q, local, 8));
        })
        .finally(() => {
          if (!controller.signal.aborted) setAssetSearching(false);
        });
    }, 180);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [searchOpen, searchQuery]);

  const navigateHistory = (delta: -1 | 1) => {
    const hist = getAppNavHistory();
    const targetIndex = hist.index + delta;
    if (targetIndex < 0 || targetIndex >= hist.entries.length) return;
    const targetHash = hist.entries[targetIndex];
    hist.index = targetIndex;
    setNavState({
      canBack: hist.index > 0,
      canForward: hist.index < hist.entries.length - 1,
    });
    if (normalizeRouteHash(window?.location?.hash || '') === targetHash) return;
    hist.navigating = true;
    if (window?.location) window.location.hash = targetHash;
  };

  const [cmdkRendered, setCmdkRendered] = useState(searchOpen);
  const [cmdkClosing, setCmdkClosing] = useState(false);
  const cmdkTimerRef = useRef<number | null>(null);

  useEffect(() => {
    if (searchOpen) {
      if (cmdkTimerRef.current !== null) {
        window.clearTimeout(cmdkTimerRef.current);
        cmdkTimerRef.current = null;
      }
      setCmdkRendered(true);
      setCmdkClosing(false);
    } else if (cmdkRendered) {
      if (
        typeof window === 'undefined' ||
        window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches ||
        document.documentElement?.dataset?.motion === 'reduced'
      ) {
        setCmdkRendered(false);
        setCmdkClosing(false);
        return;
      }
      setCmdkClosing(true);
      cmdkTimerRef.current = window.setTimeout(() => {
        cmdkTimerRef.current = null;
        setCmdkRendered(false);
        setCmdkClosing(false);
      }, 160);
    }
  }, [searchOpen, cmdkRendered]);

  useEffect(() => () => {
    if (cmdkTimerRef.current !== null) window.clearTimeout(cmdkTimerRef.current);
  }, []);

  useLayoutEffect(() => {
    const input = inputRef.current;
    if (!input) return;
    if (searchQuery === '' && input.value !== '') {
      input.value = '';
    } else if (document.activeElement !== input && input.value !== searchQuery) {
      input.value = searchQuery;
    }
  }, [searchQuery, searchOpen]);

  const searchLabel = searchResults.isClawNative
    ? '搜索Claw会话标题、正文和能力'
    : '输入股票代码、页面名称、会话或能力';
  const searchPlaceholder = searchResults.isClawNative
    ? '搜索 Claw 标题、正文或能力…'
    : '输入股票代码/名称直达，或搜索页面、会话与能力…';
  const trimmedQuery = searchQuery.trim().toLowerCase();
  const directSymbol = trimmedQuery ? detectDirectSymbolQuery(searchQuery) : null;
  const showDirectSymbolFallback = Boolean(
    directSymbol &&
      !assetHits.some(
        (hit) =>
          hit.asset.toUpperCase() === directSymbol.symbol ||
          hit.asset.split('.')[0].toUpperCase() === directSymbol.symbol,
      ),
  );
  const matchedCommands = trimmedQuery
    ? QUICK_COMMANDS.filter(
        (cmd) =>
          cmd.label.toLowerCase().includes(trimmedQuery) ||
          cmd.group.toLowerCase().includes(trimmedQuery) ||
          cmd.keywords.toLowerCase().includes(trimmedQuery),
      )
    : QUICK_COMMANDS.slice(0, 6);
  const visibleRecent = !trimmedQuery ? recentVisits : [];
  const hasAnyResults =
    visibleRecent.length > 0 ||
    assetHits.length > 0 ||
    showDirectSymbolFallback ||
    searchResults.sessions.length > 0 ||
    searchResults.capabilities.length > 0 ||
    matchedCommands.length > 0;
  const searchExpanded = Boolean(searchOpen);

  return (
    <header className={`topbar rwb-topbar ${searchOpen ? 'search-open' : ''}`.trim()}>
      <div className="topbar-nav-controls" aria-label="侧栏与页面历史">
        {onToggleResearchHistory ? (
          <button type="button" className="rwb-topbar-nav-btn rwb-sidebar-toggle"
            aria-label={secondaryOpen ? '收起研究记录' : '展开研究记录'}
            data-tooltip={secondaryOpen ? '收起研究记录' : '展开研究记录'}
            aria-expanded={secondaryOpen} onClick={onToggleResearchHistory}>
            <ShellIcon name="sidebar" />
          </button>
        ) : hasSidebarControl ? (
          <button
            type="button"
            className="rwb-topbar-nav-btn rwb-sidebar-toggle"
            data-toggle-sidebar=""
            aria-label="切换侧边栏"
            title="收起/展开侧边栏"
            aria-controls="module-secondary-navigation"
            aria-expanded={secondaryOpen}
          >
            <ShellIcon name="sidebar" />
          </button>
        ) : null}
        <button
          type="button"
          className="rwb-topbar-nav-btn"
          aria-label="后退"
          title={navState.canBack ? '后退' : '已是应用内第一页'}
          disabled={!navState.canBack}
          onClick={() => navigateHistory(-1)}
        >
          <ShellIcon name="chevronLeft" />
        </button>
        <button
          type="button"
          className="rwb-topbar-nav-btn"
          aria-label="前进"
          title={navState.canForward ? '前进' : '已是应用内最新页'}
          disabled={!navState.canForward}
          onClick={() => navigateHistory(1)}
        >
          <ShellIcon name="chevronRight" />
        </button>
      </div>

      {breadcrumb?.moduleLabel ? (
        <>
          <span className="topbar-nav-sep" aria-hidden="true" />
          <nav className="topbar-breadcrumb" aria-label="当前位置">
            <span className="topbar-crumb-module">
              {breadcrumb.moduleLabel}
            </span>
            {breadcrumb.sectionLabel ? (
              <>
                <span className="topbar-crumb-sep" aria-hidden="true">/</span>
                <span className="topbar-crumb-section">{breadcrumb.sectionLabel}</span>
              </>
            ) : null}
          </nav>
          <button
            type="button"
            className={`rwb-topbar-info-btn${guideOpen ? ' is-active' : ''}`}
            data-page-guide-trigger=""
            aria-label={`查看「${pageGuide.title}」页面功能说明`}
            aria-haspopup="dialog"
            aria-expanded={guideOpen}
            data-tooltip="页面功能说明 (?)"
            title="页面功能说明 (?)"
            onClick={() => setGuideOpen((prev) => !prev)}
          >
            <ShellIcon name="info" />
          </button>
        </>
      ) : (
        <button
          type="button"
          className={`rwb-topbar-info-btn${guideOpen ? ' is-active' : ''}`}
          data-page-guide-trigger=""
          aria-label={`查看「${pageGuide.title}」页面功能说明`}
          aria-haspopup="dialog"
          aria-expanded={guideOpen}
          data-tooltip="页面功能说明 (?)"
          title="页面功能说明 (?)"
          onClick={() => setGuideOpen((prev) => !prev)}
        >
          <ShellIcon name="info" />
        </button>
      )}

      {cmdkRendered ? (
        <div
          className={`rwb-cmdk-backdrop${cmdkClosing ? ' is-closing' : ''}`}
          data-close-search=""
          aria-hidden="true"
        />
      ) : null}

      <div
        className={`search-popover rwb-cmdk-dialog${cmdkClosing ? ' is-closing' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label="命令面板与全局搜索"
        hidden={!cmdkRendered}
      >
        <div className="global-search rwb-cmdk-shell">
          <div className="rwb-cmdk-input-row">
            <label className="sr-only" htmlFor="global-search">{searchLabel}</label>
            <span className="rwb-cmdk-search-icon" aria-hidden="true">
              <ShellIcon name="search" />
            </span>
            <input
              ref={inputRef}
              id="global-search"
              data-global-search=""
              type="search"
              defaultValue={searchQuery}
              placeholder={searchPlaceholder}
              maxLength={searchResults.isClawNative ? 500 : undefined}
              autoComplete="off"
              role="combobox"
              aria-expanded={searchExpanded}
              aria-controls="global-search-results"
              onInput={(e) => setHasLocalQuery(Boolean(e.currentTarget.value))}
            />
            {hasLocalQuery || Boolean(searchQuery) ? (
              <button
                type="button"
                className="rwb-cmdk-clear-btn"
                data-clear-global-search=""
                aria-label="清空搜索"
                title="清空搜索"
                onClick={handleClearGlobalSearch}
              >
                <span aria-hidden="true">×</span>
              </button>
            ) : null}
            <button
              type="button"
              className="rwb-cmdk-esc-btn"
              data-close-search=""
              aria-label="关闭搜索"
              title="关闭 (ESC)"
            >
              <span>ESC</span>
            </button>
          </div>

          <div
            className="global-results rwb-cmdk-body"
            id="global-search-results"
            role="listbox"
            aria-label="搜索结果"
          >
            {searchResults.heading ? (
              <p className="rwb-cmdk-status">{searchResults.heading}</p>
            ) : null}
            {searchResults.pending ? (
              <p className="rwb-cmdk-status" role="status">正在搜索 Claw 正文…</p>
            ) : null}
            {searchResults.error ? (
              <p className="rwb-cmdk-status" role="status">
                {searchResults.error}{' '}
                <button type="button" className="text-button" data-retry-native-search="">
                  重试正文搜索
                </button>
              </p>
            ) : null}
            {!searchResults.pending && searchResults.unavailableCount > 0 ? (
              <p className="rwb-cmdk-status" role="status">
                部分历史未搜索：{searchResults.unavailableCount} 个会话格式暂不支持或原生不可见；当前结果不代表全部历史。
              </p>
            ) : null}
            {searchResults.hasMore ? (
              <p className="rwb-cmdk-status">结果可能不完整，请缩小关键词。</p>
            ) : null}

            {trimmedQuery ? (
              <div className="rwb-cmdk-group">
                <button type="button" role="option" className="rwb-cmdk-item" data-global-result="fingpt"
                  data-global-result-key="fingpt:question" data-ask-fingpt="">
                  <span className="rwb-cmdk-item-icon"><ShellIcon name="chat" /></span>
                  <span className="rwb-cmdk-item-main"><strong>向 FinGPT 提问</strong>
                    <span className="rwb-cmdk-item-desc">{searchQuery}</span>
                  </span>
                </button>
              </div>
            ) : null}
            {visibleRecent.length > 0 ? (
              <div className="rwb-cmdk-group">
                <div className="rwb-cmdk-group-title">最近访问</div>
                {visibleRecent.map((item) => (
                  <a
                    key={`recent:${item.href}`}
                    role="option"
                    href={item.href}
                    className="rwb-cmdk-item"
                    data-global-result="recent"
                    data-global-result-key={`recent:${item.href}`}
                    data-close-search=""
                  >
                    <span className="rwb-cmdk-item-icon" aria-hidden="true">
                      <ShellIcon name="history" />
                    </span>
                    <span className="rwb-cmdk-item-main">
                      <strong>{item.label}</strong>
                    </span>
                    <span className="rwb-cmdk-item-tag">{item.group}</span>
                  </a>
                ))}
              </div>
            ) : null}

            {(assetHits.length > 0 || showDirectSymbolFallback || assetSearching) ? (
              <div className="rwb-cmdk-group">
                <div className="rwb-cmdk-group-title">
                  {assetSearching ? '正在检索资产标的…' : '资产标的直达'}
                </div>
                {assetHits.map((hit) => {
                  const href = buildAssetOverviewHref(hit.asset, hit.asset_type);
                  return (
                    <a
                      key={`asset:${hit.asset}`}
                      role="option"
                      href={href}
                      className="rwb-cmdk-item"
                      data-global-result="asset"
                      data-global-result-key={`asset:${hit.asset}`}
                      data-close-search=""
                    >
                      <span className="rwb-cmdk-item-icon" aria-hidden="true">
                        <ShellIcon name="navAssets" />
                      </span>
                      <span className="rwb-cmdk-item-main">
                        <strong>{hit.name}</strong>
                        <span className="rwb-cmdk-item-desc">{hit.asset}</span>
                      </span>
                      <span className="rwb-cmdk-item-tag">{marketLabel(hit) || assetTypeLabel(hit.asset_type)}</span>
                    </a>
                  );
                })}
                {showDirectSymbolFallback && directSymbol ? (
                  <a
                    key={`asset-direct:${directSymbol.symbol}`}
                    role="option"
                    href={buildAssetOverviewHref(directSymbol.symbol, directSymbol.assetType)}
                    className="rwb-cmdk-item"
                    data-global-result="asset"
                    data-global-result-key={`asset-direct:${directSymbol.symbol}`}
                    data-close-search=""
                  >
                    <span className="rwb-cmdk-item-icon" aria-hidden="true">
                      <ShellIcon name="navAssets" />
                    </span>
                    <span className="rwb-cmdk-item-main">
                      <strong>直达标的 {directSymbol.symbol}</strong>
                      <span className="rwb-cmdk-item-desc">打开资产观察与行情研究页</span>
                    </span>
                    <span className="rwb-cmdk-item-tag">{assetTypeLabel(directSymbol.assetType)}</span>
                  </a>
                ) : null}
              </div>
            ) : null}

            {matchedCommands.length > 0 ? (
              <div className="rwb-cmdk-group">
                <div className="rwb-cmdk-group-title">{trimmedQuery ? '页面与功能' : '快速跳转'}</div>
                {matchedCommands.map((cmd) => (
                  <a
                    key={`cmd:${cmd.id}`}
                    role="option"
                    href={cmd.href}
                    className="rwb-cmdk-item"
                    data-global-result="command"
                    data-global-result-key={`cmd:${cmd.id}`}
                    data-close-search=""
                  >
                    <span className="rwb-cmdk-item-icon" aria-hidden="true">
                      <ShellIcon name={cmd.icon} />
                    </span>
                    <span className="rwb-cmdk-item-main">
                      <strong>{cmd.label}</strong>
                    </span>
                    <span className="rwb-cmdk-item-tag">{cmd.group}</span>
                  </a>
                ))}
              </div>
            ) : null}

            {searchResults.sessions.length > 0 ? (
              <div className="rwb-cmdk-group">
                <div className="rwb-cmdk-group-title">研究会话</div>
                {searchResults.sessions.map((session) => (
                  <a
                    key={`session:${session.id}`}
                    role="option"
                    href={session.href}
                    className="rwb-cmdk-item"
                    data-global-result="session"
                    data-global-result-key={`session:${session.id}`}
                    data-session-id={session.id}
                  >
                    <span className="rwb-cmdk-item-icon" aria-hidden="true">
                      <ShellIcon name="chat" />
                    </span>
                    <span className="rwb-cmdk-item-main">
                      <strong>{session.title}</strong>
                      {session.snippet ? (
                        <span className="native-search-snippet">{session.snippet}</span>
                      ) : null}
                    </span>
                    <span className="rwb-cmdk-item-tag">{session.pageLabel}</span>
                  </a>
                ))}
              </div>
            ) : null}

            {searchResults.capabilities.length > 0 ? (
              <div className="rwb-cmdk-group">
                <div className="rwb-cmdk-group-title">能力与工具</div>
                {searchResults.capabilities.map((cap) => {
                  const attrProps = { [cap.detailAttr]: cap.id };
                  return (
                    <button
                      key={`${cap.kind}:${cap.id}`}
                      type="button"
                      role="option"
                      className="rwb-cmdk-item"
                      data-global-result={cap.kind}
                      data-global-result-key={`${cap.kind}:${cap.id}`}
                      {...attrProps}
                    >
                      <span className="rwb-cmdk-item-icon" aria-hidden="true">
                        <ShellIcon name={cap.kind === 'skill' ? 'spark' : cap.kind === 'data' ? 'database' : 'plug'} />
                      </span>
                      <span className="rwb-cmdk-item-main">
                        <strong>{cap.name}</strong>
                        {cap.description ? <span className="rwb-cmdk-item-desc">{cap.description}</span> : null}
                      </span>
                      <span className="rwb-cmdk-item-tag">{cap.kind}</span>
                    </button>
                  );
                })}
              </div>
            ) : null}

            {!hasAnyResults && !searchResults.pending && !searchResults.error ? (
              <div className="rwb-cmdk-empty">
                <p className="rwb-cmdk-empty-text">
                  {searchResults.emptyText || '未找到匹配的页面、会话或能力'}
                </p>
                {hasLocalQuery || Boolean(searchQuery) ? (
                  <button
                    type="button"
                    className="rwb-cmdk-reset-btn"
                    data-reset-global-search=""
                    onClick={handleClearGlobalSearch}
                  >
                    清空关键词
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>

          <div className="rwb-cmdk-footer" aria-hidden="true">
            <span><kbd>↑↓</kbd> 选择</span>
            <span><kbd>↵</kbd> 打开</span>
            <span><kbd>ESC</kbd> 关闭</span>
          </div>
        </div>
      </div>

      <div className="topbar-right">
        {showSafeReturn && safeReturnAnchor ? (
          <button
            type="button"
            className="rwb-topbar-safe-return-btn"
            data-safe-return-trigger=""
            title={`安全返回 ${safeReturnAnchor.sourceLabel || safeReturnAnchor.documentId}（段落 ${safeReturnAnchor.paragraphId}）`}
            onClick={handleSafeReturnClick}
          >
            <ShellIcon name="arrowLeft" />
            <span>返回原段落</span>
          </button>
        ) : null}
        {hasContextControl ? (
          <Button
            size="sm"
            variant="ghost"
            className="topbar-context-button"
            data-toggle-context=""
            aria-expanded={Boolean(contextOpen)}
          >
            <ShellIcon name="panel" />
            <span>研究空间</span>
          </Button>
        ) : null}
        {runtimeStatus ? (
          <a
            href="#/settings/model"
            className={`runtime-status ${runtimeStatus.tone}`}
            title={runtimeStatus.title}
          >
            {runtimeStatus.label}
          </a>
        ) : null}
        <button
          type="button"
          className="rwb-topbar-nav-btn rwb-topbar-inbox-btn"
          data-global-inbox-trigger=""
          aria-label={`通知${liveInboxCount > 0 ? `（${liveInboxCount} 条未处理）` : ''}`}
          data-tooltip="通知"
          title="通知"
          onClick={handleToggleInbox}
        >
          <ShellIcon name="bell" />
          {liveInboxCount > 0 ? (
            <span className="rwb-topbar-inbox-count" data-inbox-badge-count="">
              {liveInboxCount}
            </span>
          ) : null}
        </button>
        <div className="navigation-footer rwb-topbar-footer">
          <a
            href="#/settings/general"
            className={`rwb-topbar-nav-btn rwb-topbar-settings-btn rail-link rail-settings${settingsActive ? ' is-active active' : ''}`}
            title="管理中心与设置"
            aria-label="设置"
            aria-current={settingsActive ? 'page' : undefined}
          >
            <ShellIcon name="settings" />
          </a>
        </div>
      </div>
      <GlassModal
        open={Boolean(returnDiffDecision)}
        onClose={() => setReturnDiffDecision(null)}
        size="md"
        title={(
          <span className="rwb-shared-diff-title-row">
            <span>返回前版本差异确认</span>
            <Badge tone="warning">版本已更新</Badge>
          </span>
        )}
        footer={(
          <div className="rwb-action-row">
            <Button size="sm" variant="ghost" onClick={() => setReturnDiffDecision(null)}>
              留在此页
            </Button>
            <Button
              size="sm"
              variant="primary"
              data-safe-return-open-diff=""
              onClick={() => {
                if (!returnDiffDecision) return;
                const href = returnDiffDecision.returnHref;
                setReturnDiffDecision(null);
                clearSafeReturnAnchor();
                if (typeof window !== 'undefined' && window.location) {
                  window.location.hash = href;
                }
              }}
            >
              带着草稿前往对比
            </Button>
          </div>
        )}
      >
        {returnDiffDecision ? (
          <div className="rwb-shared-diff-body" data-safe-return-diff-modal="">
            <StatusBanner tone="warning" title="未保存内容受保护">
              {returnDiffDecision.reason}
            </StatusBanner>
            <div className="rwb-shared-diff-meta">
              <Badge tone="neutral">文档 {returnDiffDecision.documentId}</Badge>
              <Badge tone="neutral">段落 {returnDiffDecision.paragraphId}</Badge>
            </div>
            <p className="rwb-muted-sm">
              离开时版本：{returnDiffDecision.baseVersionHash} · 当前最新版本：{returnDiffDecision.currentVersionHash}
            </p>
          </div>
        ) : null}
      </GlassModal>
      <GlassModal
        open={guideOpen}
        onClose={() => setGuideOpen(false)}
        size="md"
        className="rwb-page-guide-modal"
        returnFocusSelector="[data-page-guide-trigger]"
        title={(
          <span className="rwb-page-guide-title-wrap">
            <span className="rwb-page-guide-badge">{pageGuide.module}</span>
            <span>{pageGuide.title}</span>
          </span>
        )}
        footer={(
          <div className="rwb-page-guide-footer">
            <span className="rwb-page-guide-hint">任意页面按 <kbd>?</kbd> 可随时打开说明</span>
            <Button size="sm" variant="secondary" onClick={() => setGuideOpen(false)}>
              知道了
            </Button>
          </div>
        )}
      >
        <div className="rwb-page-guide-body">
          <p className="rwb-page-guide-tagline">{pageGuide.tagline}</p>

          <section className="rwb-page-guide-sec" aria-label="功能模块">
            <h3 className="rwb-page-guide-sec-title">功能模块</h3>
            <div className="rwb-page-guide-grid">
              {pageGuide.modules.map((mod) => (
                <article key={mod.name} className="rwb-page-guide-card">
                  <h4>{mod.name}</h4>
                  <p>{mod.summary}</p>
                </article>
              ))}
            </div>
          </section>

          <section className="rwb-page-guide-sec" aria-label="怎么使用">
            <h3 className="rwb-page-guide-sec-title">怎么使用</h3>
            <ol className="rwb-page-guide-steps">
              {pageGuide.steps.map((step, idx) => (
                <li key={idx}>
                  <span className="rwb-page-guide-step-num" aria-hidden="true">{idx + 1}</span>
                  <span>{step}</span>
                </li>
              ))}
            </ol>
          </section>

          {guideShortcuts.length > 0 ? (
            <section className="rwb-page-guide-sec" aria-label="快捷操作">
              <h3 className="rwb-page-guide-sec-title">快捷操作</h3>
              <div className="rwb-page-guide-shortcuts">
                {guideShortcuts.map((sc) => (
                  <div key={sc.label} className="rwb-page-guide-shortcut-item">
                    <span className="rwb-page-guide-keys">
                      {sc.keys.map((k) => (
                        <kbd key={k}>{k}</kbd>
                      ))}
                    </span>
                    <span>{sc.label}</span>
                  </div>
                ))}
              </div>
            </section>
          ) : null}
        </div>
      </GlassModal>
      <MustChangePasswordGuard />
    </header>
  );
}
