import { useCallback, useEffect, useRef, useState } from 'react';
import { Button, RefreshButton, StateView, StatusBanner } from './components';
import { hasShellIcon, ShellIcon } from './icons';
import { LocalBridgeStatusBar } from './LocalBridgeStatusBar';
import { SystemWorkspace } from './SystemWorkspace';
import { OperationsWorkspace } from './OperationsWorkspace';
import { ProgressWorkspace } from './ProgressWorkspace';
import { UsersManagementTab } from './UsersManagementTab';
import { SecurityAuditTab } from './SecurityAuditTab';
import { PluginsSettingsTab } from './PluginsSettingsTab';
import { ExternalAgentsManager } from './ReportExternalAgentsModal';
import { ExternalHarnessesSettings } from './ExternalHarnessesSettings';
import { DataHubCenterWorkspace } from './datahub-center/DataHubCenterWorkspace';
import { AccountSettingsTab } from './settings/AccountSettingsTab';
import { AppearanceSettingsTab, GeneralSettingsTab } from './settings/AppearanceAndGeneralTabs';
import { ChartPreferencesTab, NotificationChannelsTab } from './settings/ChannelsAndChartTabs';
import { DataSourcesSettingsTab, UnifiedBridgeDataSourcesView } from './settings/DataSourcesTabs';
import {
  HotSettingsTab,
  KnowledgeAndStorageTab,
  LocalIntegrationsTab,
} from './settings/KnowledgeLocalHotTabs';
import {
  ModelSettingsTab,
  prefetchModelProfiles,
  TabbitCliCard,
} from './settings/ModelAndRuntimeTab';
import type { SettingsWorkbenchProps } from './settings/types';
import './styles/settings-panel.css';

export type {
  AppearanceChoice,
  AppearanceSyncState,
  ChartChipSettings,
  ChartPreferencesData,
  DeliveryChannelActionResult,
  DeliveryChannelItem,
  DeliveryChannelSavePayload,
  DiscoveryTrackingDiagnostic,
  DiscoveryTrackingUser,
  RuntimeDiagnosticData,
  SettingsSectionId,
  SettingsSectionMeta,
  SettingsWorkbenchProps,
  TabbitInstanceInfo,
  TabbitStatusData,
} from './settings/types';

const DEFAULT_HOME_OPTIONS = [
  ['#/fingpt?view=ask', 'FinGPT'],
  ['#/market', '市场'],
  ['#/overview', '总览'],
  ['#/assets/search', '资产'],
  ['#/intel/discovery', '情报'],
  ['#/frameworks', '逻辑'],
  ['#/simulation/macro', '策略'],
  ['#/reports', '报告'],
  ['#/delivery', '成果'],
  ['#/topics', '专题'],
  ['#/skills', '能力'],
] as const;


export function SettingsWorkbench({
  section,
  sections,
  account,
  busy,
  appearanceFields,
  appearanceSync,
  onUpdateAppearance,
  runtime,
  runtimeLabel,
  runtimeError,
  runtimeErrorCode,
  runtimeErrorStatus,
  runtimeRefreshedAt,
  runtimeRefreshPending,
  runtimeRefreshError,
  runtimeRefreshErrorCode,
  runtimeRefreshErrorStatus,
  onRefreshRuntime,
  tabbit,
  tabbitError,
  tabbitErrorCode,
  tabbitErrorStatus,
  localCategory,
  localIntegrations,
  localVerificationTarget,
  onToggleOfficeAutoConsent,
  connections,
  selectedConnectionId,
  connectionDetailOpen,
  selectedConnectionConfiguration,
  onSaveConnectionSilent,
  onRemoveConnection,
  hotState,
  discoveryTracking,
  onRefreshDiscoveryTracking,
  onControlDiscoveryTracking,
  deliveryChannels,
  onSaveDeliveryChannel,
  onDeleteDeliveryChannel,
  onTestDeliveryChannel,
  chartPreferences,
  onSaveChartPreferences,
  operationsProps,
  progressProps,
}: SettingsWorkbenchProps) {
  const visibleSections = sections.filter(
    (item) => item.id !== 'docs' && (!item.accountOnly || account?.id) && (!item.adminOnly || account?.role === 'admin'),
  );
  const normalizedSection = section === 'docs' ? 'general' : section;
  const isAccountSection = normalizedSection === 'account' && Boolean(account);
  const activeMeta = isAccountSection
    ? { id: 'account', label: '账号', description: '', refreshable: false }
    : visibleSections.find((item) => item.id === normalizedSection) || visibleSections[0];
  const activeId = activeMeta?.id || 'general';
  const showTabbit = !localCategory || ['all', 'browsers'].includes(localCategory);

  const [navFilter, setNavFilter] = useState('');
  const [railAccountOpen, setRailAccountOpen] = useState(false);
  const [railSigningOut, setRailSigningOut] = useState(false);
  const railAccountRef = useRef<HTMLDivElement | null>(null);
  const navSearchRef = useRef<HTMLInputElement | null>(null);
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (scrollContainerRef.current) {
      scrollContainerRef.current.scrollTop = 0;
    }
    setRailAccountOpen(false);
  }, [activeId]);

  useEffect(() => {
    if (!railAccountOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      if (railAccountRef.current && !railAccountRef.current.contains(event.target as Node)) {
        setRailAccountOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, [railAccountOpen]);

  const [railLogoutError, setRailLogoutError] = useState('');
  const [adminBridgeSetupOpen, setAdminBridgeSetupOpen] = useState(false);

  const handleRailLogout = async () => {
    if (railSigningOut) return;
    setRailSigningOut(true);
    setRailLogoutError('');
    try {
      const basePath = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
      const res = await fetch(`${basePath}/api/server/logout`, {
        method: 'POST',
        credentials: 'same-origin',
      });
      if (!res.ok && res.status !== 401) throw new Error('退出登录失败，请重试。');
      try {
        sessionStorage.removeItem('rwb.bridge-landing.v1');
      } catch {
        // Ignore storage restrictions.
      }
      globalThis.location?.assign?.(`${basePath}/auth`);
    } catch (err) {
      setRailLogoutError(err instanceof Error ? err.message : '退出登录失败，请重试。');
      setRailSigningOut(false);
    }
  };

  const [modalClosing, setModalClosing] = useState(false);
  const closeModalTimerRef = useRef<number | null>(null);

  useEffect(() => () => {
    if (closeModalTimerRef.current !== null) window.clearTimeout(closeModalTimerRef.current);
  }, []);

  const closeSettingsModal = () => {
    if (!globalThis.location || modalClosing) return;
    let returnHash = '#/market';
    try {
      const saved = globalThis.sessionStorage?.getItem('rwb.last_non_settings_hash') || '';
      if (saved && saved.startsWith('#/') && !/^#\/(settings|account)(\/|\?|$)/.test(saved)) {
        returnHash = saved;
      }
    } catch {
      /* ignore storage errors */
    }
    if (
      typeof window === 'undefined' ||
      window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches ||
      document.documentElement?.dataset?.motion === 'reduced'
    ) {
      globalThis.location.hash = returnHash;
      return;
    }
    setModalClosing(true);
    closeModalTimerRef.current = window.setTimeout(() => {
      closeModalTimerRef.current = null;
      globalThis.location.hash = returnHash;
    }, 170);
  };

  const [subpage, setSubpageState] = useState<{ label: string; onBack: () => void } | null>(null);
  const subpageRef = useRef<{ label: string; onBack: () => void } | null>(null);
  const handleSubpageChange = useCallback((next: { label: string; onBack: () => void } | null) => {
    subpageRef.current = next;
    setSubpageState(next);
    if (scrollContainerRef.current) {
      scrollContainerRef.current.scrollTop = 0;
    }
  }, []);

  useEffect(() => {
    subpageRef.current = null;
    setSubpageState(null);
  }, [activeId]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        if (subpageRef.current) {
          event.preventDefault();
          subpageRef.current.onBack();
          return;
        }
        closeSettingsModal();
        return;
      }
      if (event.key === '/' && !event.metaKey && !event.ctrlKey && !event.altKey) {
        const target = event.target as HTMLElement | null;
        if (
          target &&
          (target.tagName === 'INPUT' ||
            target.tagName === 'TEXTAREA' ||
            target.tagName === 'SELECT' ||
            target.isContentEditable)
        ) {
          return;
        }
        event.preventDefault();
        navSearchRef.current?.focus();
      }
    };
    globalThis.addEventListener?.('keydown', onKeyDown);
    return () => globalThis.removeEventListener?.('keydown', onKeyDown);
  }, []);

  useEffect(() => {
    prefetchModelProfiles();
  }, []);

  const SETTINGS_SEARCH_KEYWORDS: Record<string, string> = {
    general: '默认首页 应用内通知 删除前确认 工作台 偏好 授权 home notice',
    appearance: '主题 浅色 深色 暗黑 跟随系统 预设 玫瑰 鸢尾 森林 海洋 暖橙 磨砂 玻璃 透明度 对比度 字体 等宽数字 涨跌配色 红涨绿跌 theme dark light font contrast',
    chart: 'k线 图表 副图 技术指标 macd kdj rsi boll ma ema wr cci atr obv 筹码分布 方案 预设 candle indicator chip',
    system: '业务影响 受影响任务 故障 责任人 跟踪 交付 system',
    users: '用户 账号 成员 权限 令牌 邮箱 批量 导入 强退 删除 租户 users',
    security: '安全 审计 封禁 ip 解封 锁定 登录 失败 限流 扫描 调用 排行 audit security',
    data: '数据源 wind 万得 天软 tinysoft 同花顺 ifind 华安 国金 道乐 tikhub 中金 中国证券网 上海证券报 cnstock 公开来源 akshare 东财 新浪 腾讯 宏观 央行 行情 基金 商品 api key',
    knowledge: '知识库 weknora 研报 同步目录 入库 数据仓 postgresql pg mysql 数据库 warehouse',
    channels: '通知 渠道 飞书 企微 企业微信 钉钉 邮件 email webhook 推送 feishu wecom dingtalk',
    local: '本机 应用 excel word powerpoint ppt office chrome edge tabbit 浏览器 自动化 wps obsidian notion bloomberg 富途',
    hot: '热点 事件 新闻 采集 后台 引擎 ai研判 频率 保留 时区',
    model: '模型 服务商 deepseek openai gpt minimax 阿里云 api key llm',
    operations: '运行 用量 服务状态 健康 端口 web 8088 datahub 快照 缓存 本地存储 磁盘 日志',
    agents: '外部 Agent agent harness mcp codex claude cursor antigravity 接入 探测 webhook',
    plugins: '插件 沙箱 zip 扩展 权限 审批 指纹 plugin sandbox',
    progress: '研发 进展 里程碑 更新日志 changelog 版本',
    docs: '项目文档 文档中心 架构 api 接口 技能目录 paperclip docs',
  };

  const navItems: Array<{
    id: string;
    label: string;
    href: string;
    group: string;
    icon: string;
    active: boolean;
    external?: boolean;
  }> = [
    ...visibleSections.map((item) => ({
      id: item.id,
      label: item.label,
      href: `#/settings/${item.id}`,
      group: item.group || '',
      icon: item.icon || 'settings',
      active: item.id === activeId,
    })),
    {
      id: 'docs',
      label: '项目文档',
      href: `${((globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '')}/api/research/documentation/index.html`,
      group: '项目',
      icon: 'document',
      active: false,
      external: true,
    },
  ];

  const query = navFilter.trim().toLowerCase();
  const filteredNavItems = query
    ? navItems.filter((item) => {
        const keywords = SETTINGS_SEARCH_KEYWORDS[item.id] || '';
        return (
          item.label.toLowerCase().includes(query) ||
          item.group.toLowerCase().includes(query) ||
          keywords.toLowerCase().includes(query)
        );
      })
    : navItems;

  const groupedNav: Array<{ group: string; items: typeof navItems }> = [];
  for (const item of filteredNavItems) {
    const last = groupedNav[groupedNav.length - 1];
    if (last && last.group === item.group) {
      last.items.push(item);
    } else {
      groupedNav.push({ group: item.group, items: [item] });
    }
  }

  return (
    <div
      className={`settings-layout rwb-settings-modal-backdrop${modalClosing ? ' is-closing' : ''}`}
      data-settings-modal-backdrop=""
      onClick={(event) => {
        if (event.target === event.currentTarget) closeSettingsModal();
      }}
    >
      <div
        className={`rwb-settings-modal${modalClosing ? ' is-closing' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label="设置"
        data-settings-modal=""
      >
        <aside className="rwb-settings-modal-rail">
          <label className="rwb-settings-modal-search">
            <ShellIcon name="search" />
            <input
              ref={navSearchRef}
              type="search"
              value={navFilter}
              placeholder="搜索"
              aria-label="搜索设置项"
              data-settings-sidebar-search=""
              onChange={(e) => setNavFilter(e.currentTarget.value)}
            />
            <kbd className="rwb-settings-sidebar-kbd" aria-hidden="true">/</kbd>
          </label>

          <nav className="settings-navigation rwb-settings-modal-nav" aria-label="设置分类">
            {groupedNav.length > 0 ? (
              groupedNav.map((grp) => (
                <div key={grp.group || '__top__'} className="rwb-settings-sidebar-group">
                  {grp.group ? (
                    <span className="rwb-settings-sidebar-group-title">{grp.group}</span>
                  ) : null}
                  {grp.items.map((item) => {
                    const iconName = hasShellIcon(item.icon) ? item.icon : 'settings';
                    return (
                      <a
                        key={item.id}
                        href={item.href}
                        target={item.external ? '_blank' : undefined}
                        rel={item.external ? 'noopener noreferrer' : undefined}
                        className={`settings-navigation-link rwb-settings-modal-nav-link ${item.active ? 'active' : ''}`.trim()}
                        aria-current={item.active ? 'page' : undefined}
                        data-settings-project-docs={item.id === 'docs' ? '' : undefined}
                      >
                        <ShellIcon name={iconName} />
                        <span>{item.label}</span>
                        {item.external ? (
                          <span className="rwb-sp-nav-ext" aria-hidden="true">↗</span>
                        ) : null}
                      </a>
                    );
                  })}
                </div>
              ))
            ) : (
              <p className="small muted">未找到匹配的设置项</p>
            )}
          </nav>

          {account ? (
            <div className="rwb-settings-modal-rail-footer" ref={railAccountRef}>
              {railAccountOpen ? (
                <div className="rwb-sp-rail-account-popover" role="menu" aria-label="账号菜单">
                  <div className="rwb-sp-rail-popover-header">
                    <span className="rwb-sp-rail-avatar-circle" aria-hidden="true">
                      {Array.from(String(account.username || 'A'))[0]?.toLocaleUpperCase() || 'A'}
                    </span>
                    <div className="rwb-sp-rail-popover-meta">
                      <strong>{account.username}</strong>
                      <small>{account.role === 'admin' ? '管理员' : '普通用户'}</small>
                    </div>
                  </div>
                  <div className="rwb-sp-rail-popover-divider" />
                  <button
                    type="button"
                    role="menuitem"
                    className="rwb-sp-rail-popover-item"
                    onClick={() => {
                      setRailAccountOpen(false);
                      if (globalThis.location) {
                        globalThis.location.hash = '#/account';
                      }
                    }}
                  >
                    <ShellIcon name="user" />
                    <span>管理账号</span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="rwb-sp-rail-popover-item is-danger"
                    disabled={railSigningOut}
                    onClick={() => void handleRailLogout()}
                  >
                    <ShellIcon name="logout" />
                    <span>{railSigningOut ? '退出中…' : '退出登录'}</span>
                  </button>
                  {railLogoutError ? (
                    <p className="rwb-sp-rail-popover-error" role="alert">
                      {railLogoutError}
                    </p>
                  ) : null}
                </div>
              ) : null}
              <button
                type="button"
                className={`rwb-sp-rail-avatar-btn ${activeId === 'account' || railAccountOpen ? 'is-active' : ''}`.trim()}
                aria-label={`账号菜单：${account.username}`}
                aria-expanded={railAccountOpen}
                aria-haspopup="menu"
                onClick={() => {
                  setRailLogoutError('');
                  setRailAccountOpen((prev) => !prev);
                }}
              >
                {Array.from(String(account.username || 'A'))[0]?.toLocaleUpperCase() || 'A'}
              </button>
            </div>
          ) : null}
        </aside>

        <section className="settings-page rwb-settings-modal-main" data-settings-section={activeId}>
          <header className="settings-page-header rwb-sp-settings-topbar">
            <div className="rwb-sp-breadcrumb" aria-label="设置位置">
              {subpage ? (
                <>
                  <button
                    type="button"
                    className="rwb-sp-breadcrumb-back"
                    onClick={subpage.onBack}
                  >
                    <ShellIcon name="chevronLeft" className="ui-icon" />
                    <span>{activeMeta?.label || '通用'}</span>
                  </button>
                  <span aria-hidden="true">/</span>
                  <strong>{subpage.label}</strong>
                </>
              ) : (
                <>
                  <span>设置</span>
                  <span aria-hidden="true">/</span>
                  <strong>{activeMeta?.label || '通用'}</strong>
                </>
              )}
            </div>
            <div className="rwb-sp-topbar-actions">
              {activeMeta?.refreshable &&
              !['data', 'channels', 'local', 'model'].includes(activeMeta.id) ? (
                <RefreshButton size="sm" label="刷新状态" loading={Boolean(busy)} disabled={busy} data-refresh="" />
              ) : null}
              <button
                type="button"
                className="rwb-sp-close-btn"
                data-settings-close=""
                aria-label="关闭设置"
                title="关闭设置 (Esc)"
                onClick={closeSettingsModal}
              >
                <ShellIcon name="close" />
              </button>
            </div>
          </header>

          <div className="rwb-sp-settings-scroll" ref={scrollContainerRef}>
            <div className="rwb-sp-settings-content">
              {activeMeta?.description && !['appearance', 'general', 'account', 'users', 'security', 'data', 'knowledge', 'channels', 'chart', 'local', 'hot', 'model', 'operations', 'agents', 'plugins', 'progress', 'legacy'].includes(activeId) ? (
                <p className="rwb-sp-section-intro">{activeMeta.description}</p>
              ) : null}

              {activeId === 'general' ? (
                <GeneralSettingsTab
                  account={account}
                  defaultHomeOptions={DEFAULT_HOME_OPTIONS}
                  discoveryTracking={discoveryTracking}
                  onRefreshDiscoveryTracking={onRefreshDiscoveryTracking}
                  onControlDiscoveryTracking={onControlDiscoveryTracking}
                  runtime={runtime}
                  runtimeRefreshedAt={runtimeRefreshedAt}
                  runtimeRefreshPending={runtimeRefreshPending}
                  runtimeRefreshError={runtimeRefreshError}
                  runtimeRefreshErrorCode={runtimeRefreshErrorCode}
                  runtimeRefreshErrorStatus={runtimeRefreshErrorStatus}
                  onRefreshRuntime={onRefreshRuntime}
                />
              ) : null}

              {activeId === 'appearance' ? (
                <AppearanceSettingsTab
                  appearanceFields={appearanceFields}
                  appearanceSync={appearanceSync}
                  onUpdateAppearance={onUpdateAppearance}
                />
              ) : null}

              {activeId === 'account' && account ? (
                <AccountSettingsTab account={account} />
              ) : null}

              {activeId === 'system' && account?.id ? (
                <SystemWorkspace userId={account.id} admin={account.role === 'admin'} />
              ) : null}

              {activeId === 'users' ? (
                <div
                  data-account-management-slot=""
                  data-rwb-react-users="true"
                  className="rwb-island-host"
                >
                  <UsersManagementTab currentAccount={account} />
                </div>
              ) : null}

              {activeId === 'security' ? (
                <SecurityAuditTab currentAccount={account} />
              ) : null}

              {activeId === 'model' ? (
                <ModelSettingsTab
                  account={account}
                  runtime={runtime}
                  runtimeLabel={runtimeLabel}
                  runtimeError={runtimeError}
                  runtimeErrorCode={runtimeErrorCode}
                  runtimeErrorStatus={runtimeErrorStatus}
                  runtimeRefreshedAt={runtimeRefreshedAt}
                  runtimeRefreshPending={runtimeRefreshPending}
                  runtimeRefreshError={runtimeRefreshError}
                  runtimeRefreshErrorCode={runtimeRefreshErrorCode}
                  runtimeRefreshErrorStatus={runtimeRefreshErrorStatus}
                  onRefreshRuntime={onRefreshRuntime}
                  onSubpageChange={handleSubpageChange}
                  busy={busy}
                />
              ) : null}

              {activeId === 'data' ? (
                <div className="rwb-settings-stack" data-settings-data-group="">
                  <DataHubCenterWorkspace
                    initialModule="sources"
                    account={account}
                    connectionsSources={connections?.sources}
                    sourcesContent={
                      account && !account.primary ? (
                        <UnifiedBridgeDataSourcesView
                          key={account.username || 'tenant'}
                          mcpEnabled={account.mcp_readonly_enabled !== false}
                        />
                      ) : connections?.sources ? (
                        <DataSourcesSettingsTab
                          connections={connections}
                          selectedConnectionId={selectedConnectionId}
                          connectionDetailOpen={connectionDetailOpen}
                          selectedConnectionConfiguration={selectedConnectionConfiguration}
                          busy={busy}
                          onSaveConnectionSilent={onSaveConnectionSilent}
                          onRemoveConnection={onRemoveConnection}
                          topSlot={
                            account ? (
                              <LocalBridgeStatusBar
                                key={account.username || 'admin'}
                                required={false}
                                mcpEnabled={account.mcp_readonly_enabled !== false}
                                setupOpen={adminBridgeSetupOpen}
                                onSetupOpenChange={setAdminBridgeSetupOpen}
                              />
                            ) : undefined
                          }
                        />
                      ) : (
                        <StateView variant="loading" layout="cards" title="正在读取数据源连接…" />
                      )
                    }
                  />
                </div>
              ) : null}

              {activeId === 'knowledge' ? (
                <KnowledgeAndStorageTab
                  connections={connections}
                  selectedConnectionId={selectedConnectionId}
                  connectionDetailOpen={connectionDetailOpen}
                  selectedConnectionConfiguration={selectedConnectionConfiguration}
                  busy={busy}
                  onSaveConnectionSilent={onSaveConnectionSilent}
                  onRemoveConnection={onRemoveConnection}
                  showLocalBridgeReports={Boolean(account)}
                />
              ) : null}

              {activeId === 'local' ? (
                localIntegrations ? (
                  <LocalIntegrationsTab
                    localIntegrations={localIntegrations}
                    localVerificationTarget={localVerificationTarget}
                    onToggleOfficeAutoConsent={onToggleOfficeAutoConsent}
                    tabbit={tabbit}
                    tabbitError={tabbitError}
                    tabbitErrorCode={tabbitErrorCode}
                    tabbitErrorStatus={tabbitErrorStatus}
                    busy={busy}
                  />
                ) : (
                  <div className="rwb-settings-stack">
                    <StateView variant="loading" layout="cards" title="正在读取本机应用诊断…" />
                    {showTabbit ? (
                      <TabbitCliCard
                        tabbit={tabbit}
                        error={tabbitError}
                        errorCode={tabbitErrorCode}
                        errorStatus={tabbitErrorStatus}
                        busy={busy}
                      />
                    ) : null}
                  </div>
                )
              ) : null}

              {activeId === 'chart' ? (
                <div className="rwb-sp-group" data-settings-chart-group="">
                  <ChartPreferencesTab
                    chartPreferences={chartPreferences}
                    onSaveChartPreferences={onSaveChartPreferences}
                  />
                </div>
              ) : null}

              {activeId === 'channels' ? (
                <div className="rwb-sp-group" data-settings-channels-group="">
                  <NotificationChannelsTab
                    deliveryChannels={deliveryChannels}
                    onSaveDeliveryChannel={onSaveDeliveryChannel}
                    onDeleteDeliveryChannel={onDeleteDeliveryChannel}
                    onTestDeliveryChannel={onTestDeliveryChannel}
                  />
                </div>
              ) : null}

              {activeId === 'hot' ? (
                hotState ? (
                  <HotSettingsTab hotState={hotState} />
                ) : (
                  <StateView variant="loading" layout="cards" title="正在读取热点服务配置…" />
                )
              ) : null}

              {activeId === 'operations' ? (
                operationsProps ? (
                  <OperationsWorkspace {...operationsProps} />
                ) : (
                  <StateView variant="loading" layout="cards" title="正在读取运行与用量…" />
                )
              ) : null}

              {activeId === 'agents' ? (
                <div className="rwb-settings-stack" data-settings-agents-group="">
                  <ExternalHarnessesSettings
                    api="/api/research"
                    fallback={
                      <div className="rwb-sp-group">
                        <ExternalAgentsManager api="/api/research" />
                      </div>
                    }
                  />
                </div>
              ) : null}

              {activeId === 'plugins' ? (
                <div className="rwb-sp-plugins-host" data-settings-plugins-group="">
                  <PluginsSettingsTab currentAccount={account} />
                </div>
              ) : null}

              {activeId === 'progress' ? (
                progressProps ? (
                  <ProgressWorkspace {...progressProps} />
                ) : (
                  <StateView variant="loading" layout="feed" title="正在读取研发进展…" />
                )
              ) : null}

              {activeId === 'legacy' ? (
                <div className="rwb-settings-stack" data-settings-legacy-archive="">
                  <StatusBanner tone="info">
                    以下旧版模块已退出主导航与日常研究流程，现役研究统一由右下角 Harness Agent 承载；旧页面与历史数据仍完整保留，仅作归档回看。
                  </StatusBanner>

                  <div className="rwb-sp-group">
                    <div className="rwb-sp-group-header">
                      <h2 className="rwb-sp-group-title">旧版对话与协作工作台</h2>
                    </div>
                    <div className="rwb-sp-card">
                      {[
                        {
                          title: 'FinGPT 机构投研对话',
                          desc: '已退出主流程的旧版单会话投研对话页面，保留历史对话回看。',
                          href: '#/fingpt',
                        },
                        {
                          title: 'Claw 协作会话',
                          desc: '已退出主流程的旧版多步任务协作工作区，保留历史执行记录。',
                          href: '#/claw',
                        },
                        {
                          title: 'Claw 项目空间',
                          desc: '保留历史 Claw 项目分组、会话归档与跨会话文件引用。',
                          href: '#/claw?view=projects',
                        },
                        {
                          title: '会话回收站',
                          desc: '恢复已删除的 FinGPT 与 Claw 会话。',
                          href: '#/history?view=deleted',
                        },
                      ].map((entry) => (
                        <div className="rwb-sp-row" key={entry.href}>
                          <div className="rwb-sp-row-copy">
                            <span className="rwb-sp-row-title">{entry.title}</span>
                            <span className="rwb-sp-row-desc">{entry.desc}</span>
                          </div>
                          <div className="rwb-sp-row-control">
                            <a className="rwb-button" href={entry.href}>
                              打开归档
                            </a>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="rwb-sp-group">
                    <div className="rwb-sp-group-header">
                      <h2 className="rwb-sp-group-title">旧版情报与热点研究</h2>
                    </div>
                    <div className="rwb-sp-card">
                      {[
                        {
                          title: '旧版热点洞察',
                          desc: '原情报二级导航中的热点洞察与本地 Hot 事件工作区；精华已拆入实时资讯（AI 日报/当前高热）、逻辑主线图谱与策略轮动，保留历史路由与数据回看。',
                          href: '#/intel/hot',
                        },
                        {
                          title: '旧版机会与风险',
                          desc: '原情报模块下的机会与风险信号/档案视图，已统一收编至「逻辑 → 标的库」，保留兼容直达。',
                          href: '#/intel/signals',
                        },
                      ].map((entry) => (
                        <div className="rwb-sp-row" key={entry.href}>
                          <div className="rwb-sp-row-copy">
                            <span className="rwb-sp-row-title">{entry.title}</span>
                            <span className="rwb-sp-row-desc">{entry.desc}</span>
                          </div>
                          <div className="rwb-sp-row-control">
                            <a className="rwb-button" href={entry.href}>
                              打开归档
                            </a>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="rwb-sp-group">
                    <div className="rwb-sp-group-header">
                      <h2 className="rwb-sp-group-title">旧版策略与实验研究</h2>
                    </div>
                    <div className="rwb-sp-card">
                      {[
                        {
                          title: '旧版 ETF 模拟（工程 JSON）',
                          desc: '仅接受手工上传工程验证 JSON 的旧版 ETF 纸面模拟工具，保留历史运行回看。',
                          href: '#/simulation/etf-legacy',
                        },
                        {
                          title: '旧版策略验证（卖点规则 ZIP）',
                          desc: '仅支持手工上传行情 ZIP 的 4 条短线卖出规则对照检验工作台。',
                          href: '#/simulation/strategies',
                        },
                        {
                          title: '事件与日历研究',
                          desc: '基于历史冻结批次统计 9 大指数事件窗口收益与胜率分布的旧版实验台。',
                          href: '#/simulation/events',
                        },
                        {
                          title: '六维评分（历史实验）',
                          desc: '基于 9 大指数六轴打分与事件修正的历史评分实验，已被宏观与配置及框架轮动替代。',
                          href: '#/simulation/scores',
                        },
                      ].map((entry) => (
                        <div className="rwb-sp-row" key={entry.href}>
                          <div className="rwb-sp-row-copy">
                            <span className="rwb-sp-row-title">{entry.title}</span>
                            <span className="rwb-sp-row-desc">{entry.desc}</span>
                          </div>
                          <div className="rwb-sp-row-control">
                            <a className="rwb-button" href={entry.href}>
                              打开归档
                            </a>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="rwb-sp-group">
                    <div className="rwb-sp-group-header">
                      <h2 className="rwb-sp-group-title">旧版自动化与研究机器人</h2>
                    </div>
                    <div className="rwb-sp-card">
                      {[
                        {
                          title: '旧版定时计划（Automations）',
                          desc: '保留历史版本锁定的定时任务定义与运行记录。',
                          href: '#/automations',
                        },
                        {
                          title: '旧版研究机器人（Research Bots）',
                          desc: '保留历史机器人配置与运行状态回看。',
                          href: '#/research-bots',
                        },
                      ].map((entry) => (
                        <div className="rwb-sp-row" key={entry.href}>
                          <div className="rwb-sp-row-copy">
                            <span className="rwb-sp-row-title">{entry.title}</span>
                            <span className="rwb-sp-row-desc">{entry.desc}</span>
                          </div>
                          <div className="rwb-sp-row-control">
                            <a className="rwb-button" href={entry.href}>
                              打开归档
                            </a>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
