import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  RefreshButton,
  SecretInput,
  StateView,
  StatusBanner,
  ToggleSwitch,
} from '../components';
import { ShellIcon } from '../icons';
import { withBase } from '../AccountHistoryWorkspace';
import { LocalBridgeReportsDirCard, LocalBridgeStatusBar } from '../LocalBridgeStatusBar';
import {
  DataSourceInlineEditor,
  dataSourceStatusMeta,
  type DataSourceRecord,
} from './DataSourcesTabs';
import { SettingsSelect } from './shared';
import type { SettingsWorkbenchProps, TabbitStatusData } from './types';

const WAREHOUSE_TLS_OPTIONS = [
  ['verify-full', '校验证书与主机名'],
  ['require', '本机 TLS'],
  ['disable', '仅本机连接'],
] as const;

interface KnowledgeStatusData {
  enabled?: boolean;
  configured?: boolean;
  workspace_id?: string | null;
  user_id?: string | null;
  connectivity?: string;
  sync?: {
    configured?: boolean;
    enabled?: boolean;
    source_root?: string;
    knowledge_base_id?: string;
    running?: boolean;
    last_scan_at?: string | null;
    last_scan_result?: string | null;
    last_error?: string | null;
    current_count?: number;
    pending_count?: number;
    error_count?: number;
    items?: Array<{ path?: string; state?: string; error?: string | null; size?: number }>;
  };
}

interface WarehouseStatusData {
  configured?: boolean;
  enabled?: boolean;
  profile_id?: string | null;
  password_configured?: boolean;
  health?: string;
  failure_code?: string | null;
  configuration?: {
    host?: string;
    port?: number;
    database?: string;
    user?: string;
    sslmode?: string;
  };
}

type KnowledgeNoticeState = { tone: 'success' | 'danger'; text: string } | null;

export function KnowledgeAndStorageTab({
  connections,
  selectedConnectionId,
  connectionDetailOpen,
  selectedConnectionConfiguration,
  busy,
  onSaveConnectionSilent,
  onRemoveConnection,
  showLocalBridgeReports = false,
}: {
  connections?: SettingsWorkbenchProps['connections'];
  selectedConnectionId?: string;
  connectionDetailOpen?: boolean;
  selectedConnectionConfiguration?: Record<string, unknown> | null;
  busy: boolean;
  onSaveConnectionSilent?: (sourceId: string, payload: Record<string, unknown>) => Promise<void> | void;
  onRemoveConnection?: (sourceId: string) => void;
  showLocalBridgeReports?: boolean;
}) {
  const [knowledge, setKnowledge] = useState<KnowledgeStatusData | null>(null);
  const [knowledgeLoading, setKnowledgeLoading] = useState(true);
  const [knowledgeActionBusy, setKnowledgeActionBusy] = useState(false);
  const [knowledgeNotice, setKnowledgeNotice] = useState<KnowledgeNoticeState>(null);
  const [loginOpen, setLoginOpen] = useState(false);
  const [filesOpen, setFilesOpen] = useState(false);
  const [wkStatusFilter, setWkStatusFilter] = useState<'all' | 'current' | 'error' | 'pending'>('all');
  const [wkEmail, setWkEmail] = useState('');
  const [wkPassword, setWkPassword] = useState('');

  const [warehouse, setWarehouse] = useState<WarehouseStatusData | null>(null);
  const [warehouseBusy, setWarehouseBusy] = useState(false);
  const [warehouseNotice, setWarehouseNotice] = useState<KnowledgeNoticeState>(null);
  const [whOpen, setWhOpen] = useState(false);
  const [whHost, setWhHost] = useState('127.0.0.1');
  const [whPort, setWhPort] = useState('55432');
  const [whDb, setWhDb] = useState('rwb_market_research');
  const [whUser, setWhUser] = useState('research');
  const [whTls, setWhTls] = useState('verify-full');
  const [whPassword, setWhPassword] = useState('');

  const fetchKnowledge = async () => {
    setKnowledgeLoading(true);
    try {
      const res = await fetch('/api/research/knowledge', { credentials: 'same-origin' });
      if (res.ok) setKnowledge(await res.json());
    } catch {
      // ignore network error in offline tests
    } finally {
      setKnowledgeLoading(false);
    }
  };

  const fetchWarehouse = async () => {
    setWarehouseBusy(true);
    try {
      const res = await fetch('/api/research/data/warehouse', { credentials: 'same-origin' });
      if (res.ok) {
        const data: WarehouseStatusData = await res.json();
        setWarehouse(data);
        const cfg = data.configuration || {};
        if (cfg.host) setWhHost(String(cfg.host));
        if (cfg.port) setWhPort(String(cfg.port));
        if (cfg.database) setWhDb(String(cfg.database));
        if (cfg.user) setWhUser(String(cfg.user));
        if (cfg.sslmode) setWhTls(String(cfg.sslmode));
      }
    } catch {
      // ignore
    } finally {
      setWarehouseBusy(false);
    }
  };

  useEffect(() => {
    void fetchKnowledge();
    void fetchWarehouse();
  }, []);

  const handleKnowledgeLogin = async (event: FormEvent) => {
    event.preventDefault();
    if (!wkEmail.trim() || !wkPassword) return;
    setKnowledgeActionBusy(true);
    setKnowledgeNotice(null);
    try {
      const res = await fetch('/api/research/knowledge/login', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Research-User-Action': '?1' },
        body: JSON.stringify({ email: wkEmail.trim(), password: wkPassword }),
      });
      setWkPassword('');
      if (res.ok) {
        setKnowledge(await res.json());
        setLoginOpen(false);
        setKnowledgeNotice({ tone: 'success', text: 'WeKnora 账号已绑定。' });
      } else {
        const errData = await res.json().catch(() => null);
        const detail = String(errData?.detail || errData?.message || '');
        setKnowledgeNotice({
          tone: 'danger',
          text:
            knowledge?.enabled === false
              ? '当前临时预览服务未启用 WeKnora 入口，部署到 8088 常驻服务后即可登录绑定。'
              : detail || `登录绑定失败（HTTP ${res.status}），请核对邮箱与密码。`,
        });
      }
    } catch {
      setKnowledgeNotice({ tone: 'danger', text: '连接 WeKnora 服务失败。' });
    } finally {
      setKnowledgeActionBusy(false);
    }
  };

  const handleToggleKnowledgeSync = async (nextEnabled: boolean) => {
    const kbId = knowledge?.sync?.knowledge_base_id || '';
    if (!kbId) {
      setKnowledgeNotice({ tone: 'danger', text: '请先在 WeKnora 绑定目标知识库。' });
      return;
    }
    setKnowledgeActionBusy(true);
    setKnowledgeNotice(null);
    try {
      const res = await fetch('/api/research/knowledge/sync/config', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Research-User-Action': '?1' },
        body: JSON.stringify({ knowledge_base_id: kbId, enabled: nextEnabled }),
      });
      if (res.ok) {
        setKnowledge(await res.json());
        setKnowledgeNotice({
          tone: 'success',
          text: nextEnabled ? '已启用目录自动同步。' : '已暂停目录自动同步。',
        });
      } else {
        setKnowledgeNotice({ tone: 'danger', text: '更新目录同步配置失败，请重试。' });
      }
    } catch {
      setKnowledgeNotice({ tone: 'danger', text: '连接 WeKnora 服务失败。' });
    } finally {
      setKnowledgeActionBusy(false);
    }
  };

  const handleScanKnowledge = async () => {
    setKnowledgeActionBusy(true);
    setKnowledgeNotice(null);
    try {
      const res = await fetch('/api/research/knowledge/sync/scan', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Research-User-Action': '?1' },
        body: JSON.stringify({}),
      });
      if (res.ok) {
        setKnowledge(await res.json());
        setKnowledgeNotice({ tone: 'success', text: '已完成一次目录扫描。' });
      } else {
        setKnowledgeNotice({ tone: 'danger', text: '扫描未完成，请检查 WeKnora 凭据或服务状态。' });
      }
    } catch {
      setKnowledgeNotice({ tone: 'danger', text: '连接 WeKnora 服务失败。' });
    } finally {
      setKnowledgeActionBusy(false);
    }
  };

  const handleSaveWarehouse = async (event: FormEvent) => {
    event.preventDefault();
    setWarehouseBusy(true);
    setWarehouseNotice(null);
    try {
      const payload: Record<string, unknown> = {
        operation: 'save',
        configuration: {
          host: whHost.trim() || '127.0.0.1',
          port: Number(whPort) || 55432,
          database: whDb.trim() || 'rwb_market_research',
          user: whUser.trim() || 'research',
          sslmode: whTls,
          ...(whPassword ? { password: whPassword } : {}),
        },
      };
      const res = await fetch('/api/research/data/warehouse', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Research-User-Action': '?1' },
        body: JSON.stringify(payload),
      });
      setWhPassword('');
      if (res.ok) {
        setWarehouse(await res.json());
        setWarehouseNotice({ tone: 'success', text: '研究数据仓库配置已保存。' });
      } else {
        setWarehouseNotice({ tone: 'danger', text: '保存失败，请检查配置参数。' });
      }
    } catch {
      setWarehouseNotice({ tone: 'danger', text: '无法连接到研究数据仓库接口。' });
    } finally {
      setWarehouseBusy(false);
    }
  };

  const mysqlSource = (((connections?.sources || []) as unknown as DataSourceRecord[]).find((s) => s.id === 'mysql')) || null;
  const mysqlSelected = Boolean(mysqlSource && mysqlSource.id === selectedConnectionId);
  const mysqlExpanded = Boolean(mysqlSelected && connectionDetailOpen);
  const mysqlStatus = mysqlSource ? dataSourceStatusMeta(mysqlSource) : { label: '未配置', tone: 'muted' as const };

  const wkSync = knowledge?.sync;
  const wkItems = (wkSync?.items || []).filter((item) => item.state !== 'withdrawn');
  const wkCurrentItems = wkItems.filter((item) => item.state === 'current');
  const wkErrorItems = wkItems.filter((item) => item.state === 'error');
  const wkPendingItems = wkItems.filter((item) => item.state !== 'current' && item.state !== 'error');
  const filteredWkItems =
    wkStatusFilter === 'current'
      ? wkCurrentItems
      : wkStatusFilter === 'error'
        ? wkErrorItems
        : wkStatusFilter === 'pending'
          ? wkPendingItems
          : wkItems;

  const renderNoticeBanner = (notice: KnowledgeNoticeState, attrName: string) => {
    if (!notice) return null;
    const toneClass = notice.tone === 'success' ? 'is-live' : 'is-danger';
    return (
      <div
        className={`rwb-sp-substatus ${toneClass}`}
        role={notice.tone === 'danger' ? 'alert' : 'status'}
        {...{ [attrName]: notice.tone }}
      >
        <span className={`rwb-sp-dot ${toneClass}`} aria-hidden="true" />
        <span>{notice.text}</span>
      </div>
    );
  };
  const wkTone =
    knowledge?.connectivity === 'healthy' || knowledge?.enabled
      ? 'live'
      : knowledge?.connectivity === 'authentication_required'
        ? 'danger'
        : knowledge?.configured
          ? 'configured'
          : 'muted';
  const wkStatusLabel =
    knowledge?.connectivity === 'healthy'
      ? '已连接'
      : knowledge?.connectivity === 'authentication_required'
        ? '需重新登录'
        : knowledge?.configured
          ? '已绑定'
          : '未配置';

  const whStatusLabel = warehouse?.enabled ? '已启用' : warehouse?.configured ? '已配置' : '未配置';
  const whTone = warehouse?.enabled ? 'live' : warehouse?.configured ? 'configured' : 'muted';

  return (
    <div className="rwb-settings-stack" data-settings-knowledge-group="">
      {showLocalBridgeReports ? <LocalBridgeReportsDirCard /> : null}
      <div className="rwb-sp-group" data-research-knowledge-root="native">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">研报知识库 · WeKnora</h2>
        </div>
        <div className="rwb-sp-card">
          <div className={`rwb-sp-ds-item${loginOpen ? ' is-open' : ''}`}>
            <button
              type="button"
              className="rwb-sp-row rwb-sp-ds-row"
              onClick={() => setLoginOpen((prev) => !prev)}
              aria-expanded={loginOpen}
            >
              <div className="rwb-sp-ds-left">
                <span className="rwb-sp-ds-avatar has-icon is-padded" aria-hidden="true">
                  <img src="/static/icons/sources/weknora.png" alt="" className="rwb-sp-ds-avatar-img is-contain" />
                </span>
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">WeKnora 账号绑定</span>
                  <span className="rwb-sp-row-desc">
                    {knowledgeLoading
                      ? '正在读取绑定状态…'
                      : knowledge?.workspace_id
                        ? `空间 ${knowledge.workspace_id} · 用于管理研报入库与原文引用检索`
                        : '绑定已有 WeKnora 账号，同步本地研报资料'}
                  </span>
                </div>
              </div>
              <div className="rwb-sp-ds-right">
                <span className={`rwb-sp-status-pill is-${wkTone}`}>
                  <span className={`rwb-sp-dot is-${wkTone}`} aria-hidden="true" />
                  <span>{wkStatusLabel}</span>
                </span>
                <ShellIcon
                  name="chevronDown"
                  className={`rwb-sp-collapsible-chevron${loginOpen ? ' is-rotated' : ''}`}
                />
              </div>
            </button>
            {loginOpen ? (
              <div className="rwb-sp-subpanel">
                {renderNoticeBanner(knowledgeNotice, 'data-knowledge-notice-tone')}
                <form className="rwb-sp-subform" onSubmit={handleKnowledgeLogin} autoComplete="off">
                  <div className="rwb-sp-row">
                    <div className="rwb-sp-row-copy">
                      <label className="rwb-sp-row-title" htmlFor="wk-email">WeKnora 邮箱与密码</label>
                      <span className="rwb-sp-row-desc">密码仅用于本次换取本机凭据，不会保存在浏览器或日志中。</span>
                    </div>
                    <div className="rwb-sp-row-control rwb-sp-inline-pair">
                      <input
                        id="wk-email"
                        type="email"
                        className="rwb-sp-compact-input"
                        value={wkEmail}
                        onChange={(event) => setWkEmail(event.target.value)}
                        placeholder="WeKnora 邮箱"
                      />
                      <input
                        type="password"
                        className="rwb-sp-compact-input"
                        value={wkPassword}
                        onChange={(event) => setWkPassword(event.target.value)}
                        placeholder="密码"
                      />
                    </div>
                  </div>
                  <div className="rwb-sp-subactions">
                    <div className="rwb-sp-subactions-left">
                      <RefreshButton
                        size="sm"
                        iconOnly
                        label="刷新状态"
                        loading={Boolean(knowledgeActionBusy)}
                        disabled={knowledgeActionBusy}
                        onClick={() => void fetchKnowledge()}
                      />
                      <button
                        type="submit"
                        className="rwb-sp-btn is-primary"
                        disabled={knowledgeActionBusy || !wkEmail.trim() || !wkPassword}
                      >
                        {knowledgeActionBusy ? '绑定中…' : '登录并绑定'}
                      </button>
                    </div>
                  </div>
                </form>
              </div>
            ) : null}
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-ds-left">
              <span className="rwb-sp-ds-avatar" aria-hidden="true">
                <ShellIcon name="folder" className="rwb-sp-ds-svg-icon" />
              </span>
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">本地研报同步目录</span>
                <span className="rwb-sp-row-desc">
                  {wkSync?.source_root || '/Volumes/WorkDisk/Data/RWB/knowledge-inbox'}（支持 PDF / Word / Markdown，单文件 ≤ 8 MiB）
                </span>
              </div>
            </div>
            <div className="rwb-sp-row-control">
              <button
                type="button"
                className="rwb-sp-btn"
                disabled={knowledgeActionBusy || !wkSync?.configured}
                onClick={() => void handleScanKnowledge()}
              >
                {knowledgeActionBusy ? '扫描中…' : '扫描一次'}
              </button>
              <ToggleSwitch
                checked={Boolean(wkSync?.enabled)}
                label="启用目录自动同步"
                disabled={knowledgeActionBusy || !wkSync?.configured}
                onChange={(event) => void handleToggleKnowledgeSync(event.target.checked)}
              />
            </div>
          </div>

          {!loginOpen ? renderNoticeBanner(knowledgeNotice, 'data-knowledge-notice-tone') : null}

          <div className={`rwb-sp-ds-item${filesOpen ? ' is-open' : ''}`}>
            <button
              type="button"
              className="rwb-sp-row rwb-sp-ds-row"
              onClick={() => setFilesOpen((prev) => !prev)}
              aria-expanded={filesOpen}
            >
              <div className="rwb-sp-ds-left">
                <span className="rwb-sp-ds-avatar" aria-hidden="true">
                  <ShellIcon name="layers" className="rwb-sp-ds-svg-icon" />
                </span>
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">资料入库状态</span>
                  <span className="rwb-sp-row-desc">
                    可检索 {wkSync?.current_count ?? 0} · 等待处理 {wkSync?.pending_count ?? 0} · 失败 {wkSync?.error_count ?? 0}
                  </span>
                </div>
              </div>
              <div className="rwb-sp-ds-right">
                <span className="rwb-sp-status-pill">{wkItems.length} 个文件</span>
                <ShellIcon
                  name="chevronDown"
                  className={`rwb-sp-collapsible-chevron${filesOpen ? ' is-rotated' : ''}`}
                />
              </div>
            </button>
            {filesOpen ? (
              <div className="rwb-sp-subpanel">
                {wkItems.length > 5 ? (
                  <div className="rwb-sp-ds-filter-bar" role="tablist" aria-label="资料状态筛选">
                    {(
                      [
                        ['all', '全部', wkItems.length],
                        ['current', '可检索', wkCurrentItems.length],
                        ['error', '失败', wkErrorItems.length],
                        ['pending', '待处理', wkPendingItems.length],
                      ] as const
                    ).map(([id, label, count]) => {
                      const active = wkStatusFilter === id;
                      return (
                        <button
                          key={id}
                          type="button"
                          role="tab"
                          aria-selected={active}
                          data-wk-status-filter={id}
                          className={`rwb-sp-ds-filter-pill${active ? ' is-active' : ''}`}
                          onClick={() => setWkStatusFilter(id)}
                        >
                          <span>{label}</span>
                          <span className="rwb-sp-ds-filter-count">{count}</span>
                        </button>
                      );
                    })}
                  </div>
                ) : null}
                <div className="rwb-sp-file-list">
                  {filteredWkItems.length ? (
                    filteredWkItems.map((item) => (
                      <div key={item.path} className="rwb-sp-file-row">
                        <div className="rwb-sp-file-main">
                          <span className="rwb-sp-file-name">{item.path}</span>
                          <span
                            className={`rwb-sp-status-pill is-${
                              item.state === 'current' ? 'live' : item.state === 'error' ? 'danger' : 'muted'
                            }`}
                          >
                            {item.state === 'current'
                              ? '可检索'
                              : item.state === 'error'
                                ? '失败'
                                : item.state === 'pending'
                                  ? '待处理'
                                  : item.state}
                          </span>
                        </div>
                        {item.state === 'error' && item.error ? (
                          <span className="rwb-sp-file-error">{item.error}</span>
                        ) : null}
                      </div>
                    ))
                  ) : (
                    <span className="rwb-sp-row-desc">
                      {wkItems.length ? '当前筛选下暂无文件。' : '当前目录暂无活跃资料文件。'}
                    </span>
                  )}
                </div>
              </div>
            ) : null}
          </div>
        </div>
      </div>

      <div className="rwb-sp-group" data-research-warehouse-root="native">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">数据库与研究仓</h2>
        </div>
        <div className="rwb-sp-card">
          <div className={`rwb-sp-ds-item${whOpen ? ' is-open' : ''}`}>
            <button
              type="button"
              className="rwb-sp-row rwb-sp-ds-row"
              onClick={() => setWhOpen((prev) => !prev)}
              aria-expanded={whOpen}
            >
              <div className="rwb-sp-ds-left">
                <span className="rwb-sp-ds-avatar has-icon is-padded" aria-hidden="true">
                  <img src="/static/icons/sources/postgresql.svg" alt="" className="rwb-sp-ds-avatar-img is-contain" />
                </span>
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">研究数据仓库 · PostgreSQL</span>
                  <span className="rwb-sp-row-desc">
                    本地金融数据仓，沉淀行情与财务历史快照、保留原件与冻结版本。
                  </span>
                </div>
              </div>
              <div className="rwb-sp-ds-right">
                <span className={`rwb-sp-status-pill is-${whTone}`}>
                  <span className={`rwb-sp-dot is-${whTone}`} aria-hidden="true" />
                  <span>{whStatusLabel}</span>
                </span>
                <ShellIcon
                  name="chevronDown"
                  className={`rwb-sp-collapsible-chevron${whOpen ? ' is-rotated' : ''}`}
                />
              </div>
            </button>
            {whOpen ? (
              <div className="rwb-sp-subpanel">
                {renderNoticeBanner(warehouseNotice, 'data-warehouse-notice-tone')}
                <form className="rwb-sp-subform" onSubmit={handleSaveWarehouse} autoComplete="off">
                  <div className="rwb-sp-row">
                    <div className="rwb-sp-row-copy">
                      <label className="rwb-sp-row-title" htmlFor="wh-host">主机与端口</label>
                      <span className="rwb-sp-row-desc">默认使用独立 55432 端口，避免占用常规 5432 实例。</span>
                    </div>
                    <div className="rwb-sp-row-control rwb-sp-inline-pair">
                      <input id="wh-host" className="rwb-sp-compact-input" value={whHost} onChange={(e) => setWhHost(e.target.value)} />
                      <input type="number" className="rwb-sp-compact-input is-port" value={whPort} onChange={(e) => setWhPort(e.target.value)} />
                    </div>
                  </div>
                  <div className="rwb-sp-row">
                    <div className="rwb-sp-row-copy">
                      <label className="rwb-sp-row-title" htmlFor="wh-db">数据库名与用户名</label>
                      <span className="rwb-sp-row-desc">仅允许独立的 rwb_market_* 专用库。</span>
                    </div>
                    <div className="rwb-sp-row-control rwb-sp-inline-pair">
                      <input id="wh-db" className="rwb-sp-compact-input is-wide" value={whDb} onChange={(e) => setWhDb(e.target.value)} />
                      <input className="rwb-sp-compact-input" value={whUser} onChange={(e) => setWhUser(e.target.value)} />
                    </div>
                  </div>
                  <div className="rwb-sp-row">
                    <div className="rwb-sp-row-copy">
                      <span className="rwb-sp-row-title">TLS 模式与密码</span>
                      <span className="rwb-sp-row-desc">密码仅存本机凭据库，本机受信任 socket 可留空。</span>
                    </div>
                    <div className="rwb-sp-row-control rwb-sp-inline-pair">
                      <SettingsSelect
                        id="wh-tls-select"
                        name="wh_tls"
                        label="TLS 模式"
                        value={whTls}
                        options={WAREHOUSE_TLS_OPTIONS}
                        onChange={setWhTls}
                      />
                      <input
                        type="password"
                        className="rwb-sp-compact-input"
                        value={whPassword}
                        onChange={(e) => setWhPassword(e.target.value)}
                        placeholder={warehouse?.password_configured ? '已保存' : '密码（可留空）'}
                      />
                    </div>
                  </div>
                  <div className="rwb-sp-subactions">
                    <div className="rwb-sp-subactions-left">
                      <RefreshButton
                        size="sm"
                        iconOnly
                        label="刷新状态"
                        loading={Boolean(warehouseBusy)}
                        disabled={warehouseBusy}
                        onClick={() => void fetchWarehouse()}
                      />
                      <button
                        type="submit"
                        className="rwb-sp-btn is-icon is-primary"
                        aria-label="保存配置"
                        data-tooltip="保存配置"
                        disabled={warehouseBusy}
                      >
                        <ShellIcon name={warehouseBusy ? 'spinner' : 'save'} />
                      </button>
                    </div>
                  </div>
                </form>
              </div>
            ) : null}
          </div>

          {mysqlSource ? (
            <div className={`rwb-sp-ds-item${mysqlExpanded ? ' is-open' : ''}`}>
              <button
                type="button"
                className="rwb-sp-row rwb-sp-ds-row"
                data-connection-select="mysql"
                aria-pressed={mysqlSelected}
                aria-expanded={mysqlExpanded}
              >
                <div className="rwb-sp-ds-left">
                  <span className="rwb-sp-ds-avatar has-icon is-padded" aria-hidden="true">
                    <img src="/static/icons/sources/mysql.svg" alt="" className="rwb-sp-ds-avatar-img is-contain" loading="lazy" />
                  </span>
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">用户 MySQL 数据库</span>
                    <span className="rwb-sp-row-desc">连接自有只读 MySQL 实例，供研究任务直接查询外部业务表。</span>
                  </div>
                </div>
                <div className="rwb-sp-ds-right">
                  <span className={`rwb-sp-status-pill is-${mysqlStatus.tone}`}>
                    <span className={`rwb-sp-dot is-${mysqlStatus.tone}`} aria-hidden="true" />
                    <span>{mysqlStatus.label}</span>
                  </span>
                  <ShellIcon
                    name="chevronDown"
                    className={`rwb-sp-collapsible-chevron${mysqlExpanded ? ' is-rotated' : ''}`}
                  />
                </div>
              </button>
              {mysqlExpanded ? (
                <DataSourceInlineEditor
                  source={mysqlSource}
                  configuration={selectedConnectionConfiguration || null}
                  busy={busy}
                  onSaveConnectionSilent={onSaveConnectionSilent}
                  onRemoveConnection={onRemoveConnection}
                />
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

const LOCAL_ITEM_META: Record<
  string,
  {
    name: string;
    icon?: string;
    svgIcon?: string;
    verifyTarget?: 'excel' | 'word' | 'powerpoint' | 'wind_excel';
    sourceLink?: string;
    desc: string;
  }
> = {
  research_web_service: {
    name: 'Research Web 本机服务',
    svgIcon: 'activity',
    desc: '本机网页与 Python 运行时正在回环地址在线运行。',
  },
  excel_app: {
    name: 'Microsoft Excel',
    icon: '/static/icons/sources/local_excel.png',
    verifyTarget: 'excel',
    desc: '本机表格生成、财务模型导出与公式校验。',
  },
  word_app: {
    name: 'Microsoft Word',
    icon: '/static/icons/sources/local_word.png',
    verifyTarget: 'word',
    desc: '本机研报排版与 DOCX 文档读写。',
  },
  powerpoint_app: {
    name: 'Microsoft PowerPoint',
    icon: '/static/icons/sources/local_ppt.png',
    verifyTarget: 'powerpoint',
    desc: '本机路演 PPT 幻灯片生成与导出。',
  },
  wind_terminal: {
    name: 'Wind 金融终端',
    icon: '/static/icons/sources/wind.png',
    sourceLink: '#/settings/data',
    desc: '复用本机已登录万得终端会话。',
  },
  wind_excel_addin: {
    name: 'Wind Excel 插件',
    icon: '/static/icons/sources/wind.png',
    verifyTarget: 'wind_excel',
    desc: '通过本机 Excel 调用万得函数与数据提取。',
  },
  chrome_app: {
    name: 'Google Chrome',
    icon: '/static/icons/sources/local_chrome.png',
    desc: '支持受控网页浏览与登录态数据采集。',
  },
  edge_app: {
    name: 'Microsoft Edge',
    icon: '/static/icons/sources/local_edge.png',
    desc: '可选本机 Chromium 浏览器入口。',
  },
  folder_sync: {
    name: '全局资料库文件夹同步',
    svgIcon: 'folder',
    desc: '自动监听本机多目录资料变化并同步索引。',
  },
  excel_automation_bridge: {
    name: 'Excel 自动化桥',
    icon: '/static/icons/sources/local_excel.png',
    desc: '跨进程 Excel COM / AppleScript 桥接层。',
  },
  ifind_terminal: {
    name: 'iFinD 桌面终端',
    icon: '/static/icons/sources/ext_ths.png',
    desc: '同花顺 iFinD Windows 桌面终端本机集成。',
  },
  browser_extension: {
    name: 'Research Workbench 浏览器扩展',
    svgIcon: 'globe',
    desc: '一键剪藏网页研报与当前标签页上下文。',
  },
  local_mcp: {
    name: '本地 MCP 服务',
    svgIcon: 'plug',
    desc: '将本机工具以标准 MCP 协议暴露给外部客户端。',
  },
  local_lark_cli: {
    name: '飞书文档 / lark-cli',
    icon: '/static/icons/sources/channel_feishu.png',
    desc: '一键归档研报与晨会纪要到飞书云文档或多维表格。',
  },
  local_obsidian: {
    name: 'Obsidian',
    icon: '/static/icons/sources/local_obsidian.png',
    desc: '双向同步研究结论与框架卡片到本地笔记库。',
  },
  local_notion: {
    name: 'Notion',
    icon: '/static/icons/sources/local_notion.png',
    desc: '将专题研究与跟踪清单同步至 Notion 工作区。',
  },
  local_mlx_whisper: {
    name: '本地语音转写 · MLX Whisper',
    svgIcon: 'activity',
    desc: '本机离线转写业绩电话会与路演录音，自动生成纪要并入库。',
  },
  local_mineru_ocr: {
    name: 'PDF 深度解析 · MinerU / OCR',
    svgIcon: 'document',
    desc: '高保真提取扫描版财报与带复杂图表的卖方研报表格。',
  },
  local_wps: {
    name: 'WPS Office',
    icon: '/static/icons/sources/local_wps.png',
    desc: '国产办公套件文字、表格与演示文档本机读写。',
  },
  local_headless_export: {
    name: '无头文档导出 · Pandoc / LibreOffice',
    svgIcon: 'layers',
    desc: '后台静默将 Markdown 研报渲染为规范 PDF / DOCX / PPTX。',
  },
  local_futu_opend: {
    name: '富途 OpenD / IBKR 网关',
    icon: '/static/icons/sources/local_futu.png',
    desc: '连接本机券商网关获取港美股实时盘口与账户持仓同步。',
  },
  local_choice_terminal: {
    name: '东方财富 Choice 终端',
    icon: '/static/icons/sources/ext_eastmoney.png',
    desc: '复用本机 Choice 金融终端与 Excel 函数插件能力。',
  },
  local_bloomberg_terminal: {
    name: 'Bloomberg Terminal',
    icon: '/static/icons/sources/local_bloomberg.png',
    desc: '对接本机彭博终端桌面会话与数据提取。',
  },
};

const LOCAL_ROADMAP_ITEMS = [
  'local_lark_cli',
  'local_obsidian',
  'local_notion',
  'local_mlx_whisper',
  'local_mineru_ocr',
  'local_wps',
  'local_headless_export',
  'local_futu_opend',
  'local_choice_terminal',
  'local_bloomberg_terminal',
] as const;

const LOCAL_WINDOWS_ONLY_IDS = new Set([
  'ifind_terminal',
  'local_choice_terminal',
  'local_bloomberg_terminal',
]);

const LOCAL_PLANNED_IDS = new Set([
  'folder_sync',
  'excel_automation_bridge',
  'ifind_terminal',
  'browser_extension',
  'local_mcp',
]);

function formatLocalPlatform(platform?: string): string {
  const key = String(platform || '').toLowerCase();
  if (key === 'macos' || key === 'darwin') return 'macOS';
  if (key === 'windows' || key === 'win32') return 'Windows';
  if (key === 'linux') return 'Linux';
  return platform || '本机';
}

function localStatusMeta(
  itemId: string,
  rawStatus: string,
  bucket?: string,
): { label: string; tone: 'live' | 'warning' | 'danger' | 'muted' } {
  const s = String(rawStatus || '');
  if (itemId === 'chrome_app' || itemId === 'edge_app') {
    if (s.includes('未发现')) return { label: '未安装', tone: 'muted' };
    if (bucket === 'system_fault' || s.includes('故障')) return { label: '异常', tone: 'danger' };
    return { label: '已安装', tone: 'live' };
  }
  if (bucket === 'available' || s === '可用' || s === '在线') return { label: '可用', tone: 'live' };
  if (bucket === 'system_fault' || s.includes('失效') || s.includes('故障')) return { label: '验证已失效', tone: 'danger' };
  if (s.includes('待验证') || s.includes('待处理')) return { label: '待验证', tone: 'warning' };
  if (s.includes('未发现')) return { label: '未安装', tone: 'muted' };
  if (bucket === 'not_delivered' || s.includes('不适用') || s.includes('待配置')) return { label: '待实现', tone: 'muted' };
  return { label: s || '待检测', tone: 'muted' };
}

export function LocalIntegrationsTab({
  localIntegrations,
  localVerificationTarget,
  onToggleOfficeAutoConsent,
  tabbit,
  tabbitError,
  tabbitErrorCode,
  tabbitErrorStatus,
  busy,
}: {
  localIntegrations: NonNullable<SettingsWorkbenchProps['localIntegrations']>;
  localVerificationTarget?: string;
  onToggleOfficeAutoConsent?: (currentlyEnabled: boolean) => void;
  tabbit: TabbitStatusData | null;
  tabbitError?: string;
  tabbitErrorCode?: string;
  tabbitErrorStatus?: number | null;
  busy: boolean;
}) {
  const [showPlanned, setShowPlanned] = useState(false);
  const [tabbitExpanded, setTabbitExpanded] = useState(false);
  const [expandedLocalId, setExpandedLocalId] = useState<string>('');

  const savedTabbit = tabbit?.saved_config || {};
  const [browserEnabled, setBrowserEnabled] = useState(Boolean(savedTabbit.browser_enabled ?? tabbit?.browser_enabled));
  const [webFetchEnabled, setWebFetchEnabled] = useState(Boolean(savedTabbit.web_fetch_enabled ?? tabbit?.web_fetch_enabled));
  const [instanceId, setInstanceId] = useState(String(savedTabbit.instance_id || tabbit?.selected_instance || tabbit?.instance_id || ''));

  useEffect(() => {
    setBrowserEnabled(Boolean(tabbit?.saved_config?.browser_enabled ?? tabbit?.browser_enabled));
    setWebFetchEnabled(Boolean(tabbit?.saved_config?.web_fetch_enabled ?? tabbit?.web_fetch_enabled));
    setInstanceId(String(tabbit?.saved_config?.instance_id || tabbit?.selected_instance || tabbit?.instance_id || ''));
  }, [
    tabbit?.saved_config?.browser_enabled,
    tabbit?.saved_config?.web_fetch_enabled,
    tabbit?.saved_config?.instance_id,
    tabbit?.browser_enabled,
    tabbit?.web_fetch_enabled,
    tabbit?.selected_instance,
    tabbit?.instance_id,
  ]);

  const items = Array.isArray(localIntegrations.items) ? localIntegrations.items : [];
  const statusItems = Array.isArray(localIntegrations.integration_status?.items)
    ? localIntegrations.integration_status!.items!
    : [];
  const statusById = new Map(statusItems.map((it) => [it.id, it]));

  const officeAutoEnabled = statusItems.some(
    (it) => ['excel_app', 'word_app', 'powerpoint_app'].includes(it.id) && it.details?.auto_probe_consent === true,
  );

  const isPlanned = (item: (typeof items)[number]) => {
    if (LOCAL_PLANNED_IDS.has(item.id)) return true;
    const st = statusById.get(item.id);
    if (st?.bucket === 'not_delivered') return true;
    return item.status === '不适用' || item.implemented === false || item.applicable === false;
  };

  const isMacHost = ['macos', 'darwin'].includes(String(localIntegrations.platform || '').toLowerCase());
  const officeItems = items.filter((it) => it.category === 'office' && it.id !== 'wind_terminal' && !isPlanned(it));
  const browserItems = items.filter((it) => it.category === 'browsers' && !isPlanned(it));
  const serviceItem = items.find((it) => it.id === 'research_web_service');
  const existingIds = new Set(items.map((it) => it.id));
  const roadmapRecords = LOCAL_ROADMAP_ITEMS.filter((id) => !existingIds.has(id)).map((id) => ({
    id,
    name: LOCAL_ITEM_META[id]?.name || id,
    status: '待实现',
    summary: LOCAL_ITEM_META[id]?.desc || '',
  }));
  const plannedItems = [
    ...items.filter((it) => isPlanned(it) && it.id !== 'browser_extension'),
    ...roadmapRecords,
  ];

  const activeItems = [...officeItems, ...browserItems, ...(serviceItem ? [serviceItem] : [])];
  const detectedCount = activeItems.filter((it) => !String(it.status || '').includes('未发现')).length;
  const availableCount = activeItems.filter((it) => {
    const st = statusById.get(it.id);
    const meta = localStatusMeta(it.id, it.status || '', st?.bucket);
    return meta.tone === 'live';
  }).length;

  const isTabbitTenantBlocked = tabbitErrorStatus === 403 || tabbitErrorCode === 'server_capability_disabled';
  const tabbitOnlineCount =
    typeof tabbit?.online_instances === 'number'
      ? tabbit.online_instances
      : Array.isArray(tabbit?.instances)
        ? tabbit.instances.filter((x) => x.online).length
        : 0;
  const tabbitSummary = tabbit
    ? `dsh-tabbit ${tabbit.plugin_version || '—'} · 浏览器 ${tabbit.browser_version || '未检测到'} · 在线实例 ${tabbitOnlineCount}`
    : tabbitError || '管理 Tabbit CLI 浏览器自动化与网页抓取能力。';

  const renderLocalRow = (item: (typeof items)[number], planned = false) => {
    const meta = LOCAL_ITEM_META[item.id] || { name: item.name || item.label || item.id, desc: item.summary || '' };
    const st = statusById.get(item.id);
    const badge =
      planned && isMacHost && LOCAL_WINDOWS_ONLY_IDS.has(item.id)
        ? { label: '仅 Windows', tone: 'muted' as const }
        : planned
          ? { label: '待实现', tone: 'muted' as const }
          : localStatusMeta(item.id, item.status || '', st?.bucket);
    const verifying = Boolean(meta.verifyTarget && localVerificationTarget === meta.verifyTarget);
    const needsAttention = !planned && (badge.tone === 'warning' || badge.tone === 'danger');
    const expanded = needsAttention && expandedLocalId === item.id;
    const rawDetails = { ...(item.details || {}), ...(st?.details || {}) };
    const failureMsg = String(rawDetails.failure_reason || rawDetails.error || rawDetails.remediation || '');
    const statusText = String(item.detail || item.summary || '');

    const rowInner = (
      <>
        <div className="rwb-sp-ds-left">
          <span className={`rwb-sp-ds-avatar${meta.icon ? ' has-icon' : ''}`} aria-hidden="true">
            {meta.icon ? (
              <img src={meta.icon} alt="" className="rwb-sp-ds-avatar-img" loading="lazy" />
            ) : (
              <ShellIcon name={meta.svgIcon || 'plug'} className="rwb-sp-ds-svg-icon" />
            )}
          </span>
          <div className="rwb-sp-row-copy">
            <span className="rwb-sp-row-title">{meta.name}</span>
            <span className="rwb-sp-row-desc">{meta.desc}</span>
          </div>
        </div>
        <div className="rwb-sp-ds-right">
          <span className={`rwb-sp-status-pill is-${badge.tone}`}>
            <span className={`rwb-sp-dot is-${badge.tone}`} aria-hidden="true" />
            <span>{badge.label}</span>
          </span>
          {needsAttention ? (
            <ShellIcon
              name="chevronDown"
              className={`rwb-sp-collapsible-chevron${expanded ? ' is-rotated' : ''}`}
            />
          ) : null}
        </div>
      </>
    );

    return (
      <div key={item.id} className={`rwb-sp-ds-item${expanded ? ' is-open' : ''}`}>
        {needsAttention ? (
          <button
            type="button"
            className="rwb-sp-row rwb-sp-ds-row"
            aria-expanded={expanded}
            onClick={() => setExpandedLocalId((prev) => (prev === item.id ? '' : item.id))}
          >
            {rowInner}
          </button>
        ) : (
          <div className="rwb-sp-row">{rowInner}</div>
        )}
        {expanded ? (
          <div className="rwb-sp-subpanel">
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-desc">{failureMsg || statusText || `当前状态：${badge.label}`}</span>
              </div>
              {meta.verifyTarget ? (
                <button
                  type="button"
                  className="rwb-sp-btn"
                  data-local-integration-verify={meta.verifyTarget}
                  disabled={busy}
                >
                  {verifying ? '验证中…' : '验证本机调用'}
                </button>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>
    );
  };

  return (
    <div className="rwb-settings-stack">
      {officeItems.length ? (
        <div className="rwb-sp-group">
          <div className="rwb-sp-group-header">
            <div className="rwb-sp-title-with-count">
              <h2 className="rwb-sp-group-title">Office 与金融插件</h2>
              <span className="rwb-sp-group-count">{officeItems.length}</span>
            </div>
            <RefreshButton
              size="sm"
              label="重新检测全部"
              loadingLabel="检测中…"
              loading={Boolean(busy)}
              disabled={busy}
              data-refresh=""
            />
          </div>
          <div className="rwb-sp-card">
            {officeItems.map((it) => renderLocalRow(it, false))}
          </div>
        </div>
      ) : null}

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <div className="rwb-sp-title-with-count">
            <h2 className="rwb-sp-group-title">浏览器与自动化</h2>
            <span className="rwb-sp-group-count">{browserItems.length + 1}</span>
          </div>
        </div>
        <div className="rwb-sp-card">
          {browserItems.map((it) => renderLocalRow(it, false))}

          <div className={`rwb-sp-ds-item${tabbitExpanded ? ' is-open' : ''}`}>
            <button
              type="button"
              className="rwb-sp-row rwb-sp-ds-row"
              aria-expanded={tabbitExpanded}
              onClick={() => setTabbitExpanded((prev) => !prev)}
            >
              <div className="rwb-sp-ds-left">
                <span className="rwb-sp-ds-avatar has-icon" aria-hidden="true">
                  <img src="/static/icons/sources/local_tabbit.png" alt="" className="rwb-sp-ds-avatar-img" loading="lazy" />
                </span>
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">Tabbit CLI</span>
                  <span className="rwb-sp-row-desc">{tabbitSummary}</span>
                </div>
              </div>
              <div className="rwb-sp-ds-right">
                <span className={`rwb-sp-status-pill ${savedTabbit.browser_enabled ? 'is-live' : ''}`}>
                  <span className={`rwb-sp-dot ${savedTabbit.browser_enabled ? 'is-live' : ''}`} aria-hidden="true" />
                  <span>{isTabbitTenantBlocked ? '已禁用' : savedTabbit.browser_enabled ? '已开启' : '已关闭'}</span>
                </span>
                <ShellIcon
                  name="chevronDown"
                  className={`rwb-sp-collapsible-chevron${tabbitExpanded ? ' is-rotated' : ''}`}
                />
              </div>
            </button>

            {tabbitExpanded ? (
              <div className="rwb-sp-subpanel">
                {isTabbitTenantBlocked ? (
                  <div className="rwb-sp-substatus">
                    <span>多用户租户模式下已禁用本机 Tabbit CLI 浏览器配置。</span>
                  </div>
                ) : (
                  <form id="tabbit-settings-form">
                    <input type="hidden" name="instance_id" value={instanceId} />
                    {tabbit?.restart_required ? (
                      <div className="rwb-sp-substatus">
                        <span className="rwb-sp-dot is-warning" aria-hidden="true" />
                        <span>配置已保存，研究任务空闲后重启 Runtime 生效。</span>
                      </div>
                    ) : null}
                    <div className="rwb-sp-row">
                      <div className="rwb-sp-row-copy">
                        <span className="rwb-sp-row-title">浏览器自动化</span>
                        <span className="rwb-sp-row-desc">允许 Agent 按任务调用本机 Tabbit 浏览器。</span>
                      </div>
                      <div className="rwb-sp-row-control">
                        <ToggleSwitch
                          name="browser_enabled"
                          label="浏览器自动化"
                          checked={browserEnabled}
                          onChange={(e) => {
                            const next = e.target.checked;
                            setBrowserEnabled(next);
                            if (!next) setWebFetchEnabled(false);
                          }}
                        />
                      </div>
                    </div>
                    <div className="rwb-sp-row">
                      <div className="rwb-sp-row-copy">
                        <span className="rwb-sp-row-title">Tabbit 接管 web_fetch</span>
                        <span className="rwb-sp-row-desc">使用真实浏览器登录态抓取受限网页。</span>
                      </div>
                      <div className="rwb-sp-row-control">
                        <ToggleSwitch
                          name="web_fetch_enabled"
                          label="Tabbit 接管 web_fetch"
                          checked={webFetchEnabled}
                          onChange={(e) => {
                            const next = e.target.checked;
                            setWebFetchEnabled(next);
                            if (next) setBrowserEnabled(true);
                          }}
                        />
                      </div>
                    </div>
                    <div className="rwb-sp-subactions">
                      <a
                        className="rwb-sp-row-desc rwb-sp-subactions-meta"
                        href="https://github.com/Tabbit-Browser/dsh-tabbit#readme"
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        安装说明 ↗
                      </a>
                      <div className="rwb-sp-subactions-left">
                        <RefreshButton
                          size="sm"
                          iconOnly
                          label="刷新诊断"
                          loading={Boolean(busy)}
                          disabled={busy}
                          data-tabbit-refresh=""
                        />
                        <button
                          type="submit"
                          className="rwb-sp-btn is-icon is-primary"
                          aria-label="保存配置"
                          data-tooltip="保存配置"
                          disabled={busy}
                        >
                          <ShellIcon name={busy ? 'spinner' : 'save'} />
                        </button>
                      </div>
                    </div>
                  </form>
                )}
              </div>
            ) : null}
          </div>
        </div>
      </div>

      {plannedItems.length ? (
        <div className="rwb-sp-group">
          <div className="rwb-sp-group-header">
            <div className="rwb-sp-title-with-count">
              <h2 className="rwb-sp-group-title">待实现</h2>
              <span className="rwb-sp-group-count">{plannedItems.length}</span>
            </div>
            <button
              type="button"
              className="rwb-sp-ds-group-toggle"
              aria-expanded={showPlanned}
              onClick={() => setShowPlanned((prev) => !prev)}
            >
              <span>{showPlanned ? '收起' : '展开全部'}</span>
              <ShellIcon
                name="chevronDown"
                className={`rwb-sp-collapsible-chevron${showPlanned ? ' is-rotated' : ''}`}
              />
            </button>
          </div>
          <div className="rwb-sp-card">
            {showPlanned ? (
              plannedItems.map((it) => renderLocalRow(it, true))
            ) : (
              <button
                type="button"
                className="rwb-sp-ds-public-summary"
                aria-expanded={false}
                onClick={() => setShowPlanned(true)}
              >
                <span>飞书文档、Obsidian、MLX Whisper、MinerU、WPS、富途 OpenD 等 {plannedItems.length} 项规划中能力</span>
                <span className="rwb-sp-status-pill">待实现</span>
              </button>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}

const HOT_TIMEZONE_OPTIONS = [
  ['Asia/Shanghai', '北京时间（Asia/Shanghai）'],
  ['America/New_York', '美东时间（America/New_York）'],
  ['UTC', '协调世界时（UTC）'],
] as const;

const HOT_FREQ_OPTIONS = [
  ['300', '每 5 分钟'],
  ['600', '每 10 分钟'],
  ['1800', '每 30 分钟'],
  ['3600', '每 1 小时'],
] as const;

const HOT_RETENTION_OPTIONS = [
  ['30', '保留 30 天'],
  ['90', '保留 90 天'],
  ['180', '保留 180 天'],
  ['365', '保留 365 天'],
] as const;

export function HotSettingsTab({
  hotState,
}: {
  hotState: NonNullable<SettingsWorkbenchProps['hotState']>;
}) {
  const baseConfig = (hotState.config && typeof hotState.config === 'object' ? hotState.config : {}) as Record<string, any>;
  const [draft, setDraft] = useState<Record<string, any>>(() => JSON.parse(JSON.stringify(baseConfig)));
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [rawJsonOpen, setRawJsonOpen] = useState(false);
  const [rawJsonText, setRawJsonText] = useState(() => JSON.stringify(baseConfig, null, 2));
  const [jsonError, setJsonError] = useState('');

  useEffect(() => {
    const next = hotState.config && typeof hotState.config === 'object' ? hotState.config : {};
    setDraft(JSON.parse(JSON.stringify(next)));
    setRawJsonText(JSON.stringify(next, null, 2));
    setJsonError('');
  }, [hotState.config]);

  const disabled = Boolean(hotState.busy || hotState.pending);
  const stateKey = String(hotState.status?.state || 'disabled');
  const statusBadge =
    stateKey === 'initialized'
      ? { label: '运行中', tone: 'live' as const }
      : stateKey === 'stopped'
        ? { label: '已停止', tone: 'warning' as const }
        : { label: '未初始化', tone: 'muted' as const };

  const collection = draft.collection || {};
  const worker = draft.worker || {};
  const database = draft.database || {};
  const budget = draft.budget || {};
  const model = draft.model || {};
  const retention = draft.retention || {};

  const isDirty = JSON.stringify(draft) !== JSON.stringify(baseConfig);
  const currentFreq = String(collection.frequencySeconds ?? 600);
  const freqOptions: ReadonlyArray<readonly [string, string]> = HOT_FREQ_OPTIONS.some(([v]) => v === currentFreq)
    ? HOT_FREQ_OPTIONS
    : [...HOT_FREQ_OPTIONS, [currentFreq, `每 ${Math.max(1, Math.round(Number(currentFreq) / 60))} 分钟`]];
  const currentRetention = String(retention.days ?? 365);
  const retentionOptions: ReadonlyArray<readonly [string, string]> = HOT_RETENTION_OPTIONS.some(
    ([v]) => v === currentRetention,
  )
    ? HOT_RETENTION_OPTIONS
    : [...HOT_RETENTION_OPTIONS, [currentRetention, `保留 ${currentRetention} 天`]];

  const patchDraft = (updater: (prev: Record<string, any>) => Record<string, any>) => {
    setDraft((prev) => {
      const next = updater(prev);
      setRawJsonText(JSON.stringify(next, null, 2));
      setJsonError('');
      return next;
    });
  };

  return (
    <form
      data-hot-workspace=""
      data-hot-form="configuration"
      data-hot-form-key="configuration"
      className="rwb-settings-stack"
    >
      <textarea
        name="configuration"
        aria-hidden="true"
        tabIndex={-1}
        className="rwb-sr-only"
        readOnly
        value={jsonError ? rawJsonText : JSON.stringify(draft, null, 2)}
      />

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">热点事件后台引擎</h2>
          <div className="rwb-sp-chart-actions">
            {stateKey === 'initialized' ? (
              <a className="rwb-sp-btn" href="#/intel/hot">
                查看事件 ↗
              </a>
            ) : null}
            <RefreshButton
              size="sm"
              label="刷新状态"
              loadingLabel="刷新中…"
              loading={Boolean(hotState.loading)}
              disabled={Boolean(hotState.loading)}
              data-hot-action="refresh"
            />
            <button type="submit" className="rwb-sp-btn is-primary" disabled={disabled || !isDirty || Boolean(jsonError)}>
              保存配置
            </button>
          </div>
        </div>
        <div className="rwb-sp-card">
          {hotState.error ? (
            <div className="rwb-sp-substatus is-danger" role="alert">
              <span className="rwb-sp-dot is-danger" aria-hidden="true" />
              <span>{hotState.error}</span>
            </div>
          ) : null}
          {hotState.message ? (
            <div className="rwb-sp-substatus is-live" role="status">
              <span className="rwb-sp-dot is-live" aria-hidden="true" />
              <span>{hotState.message}</span>
            </div>
          ) : null}
          {hotState.pending ? (
            <div className="rwb-sp-substatus" role="status">
              <span className="rwb-sp-dot is-warning" aria-hidden="true" />
              <span>上次操作结果尚未确认，可点击重试原请求。</span>
              <button type="button" className="rwb-sp-btn" data-hot-action="retry" disabled={Boolean(hotState.busy)}>
                重试
              </button>
            </div>
          ) : null}

          <div className="rwb-sp-row">
            <div className="rwb-sp-ds-left">
              <span className={`rwb-sp-ds-avatar${statusBadge.tone === 'live' ? ' is-emerald' : ''}`} aria-hidden="true">
                <ShellIcon name="radar" className="rwb-sp-ds-svg-icon" />
              </span>
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">24 小时事件采集与归组</span>
                <span className="rwb-sp-row-desc">
                  {stateKey === 'disabled'
                    ? '关闭时仍可直接用数据源按需查新闻；首次启用需在终端执行 rwb hot setup。'
                    : '后台定时抓取并去重生成事件时间线与定期简报。'}
                </span>
              </div>
            </div>
            <div className="rwb-sp-channel-actions">
              <span className={`rwb-sp-status-pill is-${statusBadge.tone}`}>
                <span className={`rwb-sp-dot is-${statusBadge.tone}`} aria-hidden="true" />
                <span>{statusBadge.label}</span>
              </span>
              {stateKey === 'stopped' ? (
                <button type="button" className="rwb-sp-btn is-primary" data-hot-action="start" disabled={disabled}>
                  启动
                </button>
              ) : null}
              {stateKey === 'initialized' ? (
                <>
                  <button type="button" className="rwb-sp-btn" data-hot-action="restart" disabled={disabled}>
                    重启
                  </button>
                  <button type="button" className="rwb-sp-btn" data-hot-action="stop" disabled={disabled}>
                    停止
                  </button>
                </>
              ) : null}
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">AI 模型研判</span>
              <span className="rwb-sp-row-desc">自动对归组事件评估研究重要性、相关性与信息增量。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="hot-model-toggle"
                label="AI 模型研判"
                checked={Boolean(model.enabled)}
                onChange={(e) =>
                  patchDraft((prev) => ({ ...prev, model: { ...(prev.model || {}), enabled: e.target.checked } }))
                }
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">采集频率</span>
              <span className="rwb-sp-row-desc">后台定时抓取新报道的时间间隔。</span>
            </div>
            <div className="rwb-sp-row-control">
              <SettingsSelect
                id="hot-freq-select"
                name="hot_freq_ui"
                label="采集频率"
                value={currentFreq}
                options={freqOptions}
                onChange={(val) =>
                  patchDraft((prev) => ({
                    ...prev,
                    collection: { ...(prev.collection || {}), frequencySeconds: Number(val) || 600 },
                  }))
                }
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">数据保留</span>
              <span className="rwb-sp-row-desc">历史事件与原始材料在本地数据库的保留期限。</span>
            </div>
            <div className="rwb-sp-row-control">
              <SettingsSelect
                id="hot-retention-select"
                name="hot_retention_ui"
                label="数据保留"
                value={currentRetention}
                options={retentionOptions}
                onChange={(val) =>
                  patchDraft((prev) => ({
                    ...prev,
                    retention: { ...(prev.retention || {}), days: Number(val) || 365 },
                  }))
                }
              />
            </div>
          </div>
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">高级参数</h2>
          <button
            type="button"
            className="rwb-sp-ds-group-toggle"
            aria-expanded={advancedOpen}
            onClick={() => setAdvancedOpen((prev) => !prev)}
          >
            <span>{advancedOpen ? '收起' : '展开'}</span>
            <ShellIcon name="chevronDown" className={`rwb-sp-collapsible-chevron${advancedOpen ? ' is-rotated' : ''}`} />
          </button>
        </div>
        <div className="rwb-sp-card">
          {advancedOpen ? (
              <>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">启用热点服务</span>
                    <span className="rwb-sp-row-desc">控制服务配置里的 enabled 标志，保存后重启生效。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <ToggleSwitch
                      id="hot-enabled-toggle"
                      label="启用热点服务"
                      checked={Boolean(draft.enabled)}
                      onChange={(e) => patchDraft((prev) => ({ ...prev, enabled: e.target.checked }))}
                    />
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">显示时区</span>
                    <span className="rwb-sp-row-desc">事件时间线与冻结简报使用的默认时区。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <SettingsSelect
                      id="hot-timezone-select"
                      name="hot_timezone_ui"
                      label="显示时区"
                      value={String(draft.timezone || 'Asia/Shanghai')}
                      options={HOT_TIMEZONE_OPTIONS}
                      onChange={(val) => patchDraft((prev) => ({ ...prev, timezone: val }))}
                    />
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">抓取上限与回溯天数</span>
                    <span className="rwb-sp-row-desc">单次最多抓取条数与首次回溯天数。</span>
                  </div>
                  <div className="rwb-sp-row-control rwb-sp-inline-pair">
                    <label className="rwb-sp-mini-num">
                      <span>上限</span>
                      <input
                        type="number"
                        min={10}
                        max={5000}
                        value={Number(collection.maxItems ?? 200)}
                        onChange={(e) =>
                          patchDraft((prev) => ({
                            ...prev,
                            collection: { ...(prev.collection || {}), maxItems: Math.max(1, Number(e.target.value) || 1) },
                          }))
                        }
                      />
                    </label>
                    <label className="rwb-sp-mini-num">
                      <span>回溯</span>
                      <input
                        type="number"
                        min={1}
                        max={365}
                        value={Number(collection.backfillDays ?? 30)}
                        onChange={(e) =>
                          patchDraft((prev) => ({
                            ...prev,
                            collection: { ...(prev.collection || {}), backfillDays: Math.max(1, Number(e.target.value) || 1) },
                          }))
                        }
                      />
                    </label>
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">数据库主机与端口</span>
                    <span className="rwb-sp-row-desc">专用 PostgreSQL 实例地址（密码存系统凭据库）。</span>
                  </div>
                  <div className="rwb-sp-row-control rwb-sp-inline-pair">
                    <input
                      className="rwb-sp-compact-input"
                      value={String(database.host || '127.0.0.1')}
                      placeholder="127.0.0.1"
                      onChange={(e) =>
                        patchDraft((prev) => ({ ...prev, database: { ...(prev.database || {}), host: e.target.value } }))
                      }
                    />
                    <input
                      type="number"
                      className="rwb-sp-compact-input is-port"
                      value={Number(database.port ?? 55432)}
                      onChange={(e) =>
                        patchDraft((prev) => ({
                          ...prev,
                          database: { ...(prev.database || {}), port: Number(e.target.value) || 55432 },
                        }))
                      }
                    />
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">专用数据库名</span>
                    <span className="rwb-sp-row-desc">隔离存储热点事件与原文材料的 PostgreSQL 库名。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <input
                      className="rwb-sp-compact-input"
                      value={String(database.name || 'rwb_hot')}
                      placeholder="rwb_hot"
                      onChange={(e) =>
                        patchDraft((prev) => ({ ...prev, database: { ...(prev.database || {}), name: e.target.value } }))
                      }
                    />
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">并发、重试与每日预算</span>
                    <span className="rwb-sp-row-desc">预算设为 0 表示不限制。</span>
                  </div>
                  <div className="rwb-sp-row-control rwb-sp-inline-pair">
                    <label className="rwb-sp-mini-num">
                      <span>并发</span>
                      <input
                        type="number"
                        min={1}
                        max={16}
                        value={Number(worker.concurrency ?? 2)}
                        onChange={(e) =>
                          patchDraft((prev) => ({
                            ...prev,
                            worker: { ...(prev.worker || {}), concurrency: Math.max(1, Number(e.target.value) || 1) },
                          }))
                        }
                      />
                    </label>
                    <label className="rwb-sp-mini-num">
                      <span>重试</span>
                      <input
                        type="number"
                        min={0}
                        max={10}
                        value={Number(worker.maxRetries ?? 3)}
                        onChange={(e) =>
                          patchDraft((prev) => ({
                            ...prev,
                            worker: { ...(prev.worker || {}), maxRetries: Math.max(0, Number(e.target.value) || 0) },
                          }))
                        }
                      />
                    </label>
                    <label className="rwb-sp-mini-num">
                      <span>日预算</span>
                      <input
                        type="number"
                        min={0}
                        value={Number(budget.maxCallsPerDay ?? 0)}
                        onChange={(e) =>
                          patchDraft((prev) => ({
                            ...prev,
                            budget: { ...(prev.budget || {}), maxCallsPerDay: Math.max(0, Number(e.target.value) || 0) },
                          }))
                        }
                      />
                    </label>
                  </div>
                </div>

                <div className={`rwb-sp-ds-item${rawJsonOpen ? ' is-open' : ''}`}>
                  <button
                    type="button"
                    className="rwb-sp-row rwb-sp-ds-row"
                    aria-expanded={rawJsonOpen}
                    onClick={() => setRawJsonOpen((prev) => !prev)}
                  >
                    <div className="rwb-sp-row-copy">
                      <span className="rwb-sp-row-title">原始 JSON 配置</span>
                      <span className="rwb-sp-row-desc">仅调试底层字段时使用。</span>
                    </div>
                    <ShellIcon
                      name="chevronDown"
                      className={`rwb-sp-collapsible-chevron${rawJsonOpen ? ' is-rotated' : ''}`}
                    />
                  </button>
                  {rawJsonOpen ? (
                    <div className="rwb-sp-subpanel">
                      <div className="rwb-sp-chip-row">
                        <textarea
                          rows={8}
                          spellCheck={false}
                          className="rwb-sp-json-editor"
                          value={rawJsonText}
                          onChange={(e) => {
                            const nextText = e.target.value;
                            setRawJsonText(nextText);
                            try {
                              const parsed = JSON.parse(nextText);
                              if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
                                setDraft(parsed);
                                setJsonError('');
                              } else {
                                setJsonError('JSON 根必须是对象');
                              }
                            } catch {
                              setJsonError('JSON 格式有误，请修正后再保存');
                            }
                          }}
                        />
                        {jsonError ? <span className="rwb-sp-field-error">{jsonError}</span> : null}
                      </div>
                    </div>
                  ) : null}
                </div>
              </>
            ) : (
              <button
                type="button"
                className="rwb-sp-ds-public-summary"
                aria-expanded={false}
                onClick={() => setAdvancedOpen(true)}
              >
                <span>
                  时区 {draft.timezone || 'Asia/Shanghai'} · PostgreSQL {database.host || '127.0.0.1'}:{database.port ?? 55432} · 并发 {worker.concurrency ?? 2} · 原始 JSON
                </span>
              </button>
            )}
          </div>
        </div>
    </form>
  );
}

