import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Badge,
  Button,
  RefreshButton,
  StatusBanner,
  type Tone,
} from '../../components';
import { sanitizeHref } from '../../workspace-utils';
import type { MCPTokensListResponse } from '../../workspace-types';
import { HarnessOnboardingPanel } from './HarnessOnboardingPanel';
import type { BridgeStatusData, MCPTokenItem } from './types';
import {
  formatCompactRelative,
  formatDeviceRole,
  formatFullTime,
  formatPlatform,
  formatRelativeTime,
  readBasePath,
  resolveBridgeDevices,
  showToast,
  withBase,
} from './utils';

export function LocalDataBridgeSection({
  mcpEnabled,
  allowMcpHarness,
  refreshTick,
  onBusyChange,
  showRefreshButton = false,
  compactBridgeLink = false,
}: {
  mcpEnabled: boolean;
  allowMcpHarness?: boolean;
  refreshTick: number;
  onBusyChange?: (busy: boolean) => void;
  showRefreshButton?: boolean;
  compactBridgeLink?: boolean;
}) {
  const globalAllowMcp = (
    globalThis as {
      __RWB_ACCOUNT__?: { permissions?: { allow_mcp_harness?: boolean } };
    }
  ).__RWB_ACCOUNT__?.permissions?.allow_mcp_harness;
  const initialAllowMcp = allowMcpHarness ?? globalAllowMcp ?? true;
  const [harnessAllowed, setHarnessAllowed] = useState<boolean>(initialAllowMcp);
  const [bridge, setBridge] = useState<BridgeStatusData | null>(null);
  const [tokens, setTokens] = useState<MCPTokenItem[]>([]);
  const [endpointUrl, setEndpointUrl] = useState('');
  const [lastConnectedAt, setLastConnectedAt] = useState<number | null>(null);
  const [lastClientHint, setLastClientHint] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [creatingOpen, setCreatingOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [disconnectingId, setDisconnectingId] = useState<string | null>(null);
  const [label, setLabel] = useState('');
  const [createdToken, setCreatedToken] = useState<string | null>(null);
  const [readinessDismissed, setReadinessDismissed] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: Tone; text: string } | null>(null);
  const loadAllAbortRef = useRef<AbortController | null>(null);
  const loadAllReqGenRef = useRef(0);

  useEffect(() => {
    setHarnessAllowed(initialAllowMcp);
  }, [initialAllowMcp]);

  const loadAll = useCallback(async () => {
    if (typeof fetch !== 'function') return;
    loadAllAbortRef.current?.abort();
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    loadAllAbortRef.current = controller;
    const reqGen = ++loadAllReqGenRef.current;
    setLoading(true);
    onBusyChange?.(true);
    try {
      const fetchInit: RequestInit = {
        credentials: 'same-origin',
        ...(controller ? { signal: controller.signal } : {}),
      };
      const [statusRes, tokensRes] = await Promise.all([
        fetch(withBase('/api/server/data-bridge/status'), fetchInit),
        mcpEnabled
          ? fetch(withBase('/api/server/me/mcp-tokens'), fetchInit)
          : Promise.resolve(null),
      ]);
      if (reqGen !== loadAllReqGenRef.current || controller?.signal.aborted) return;
      if (statusRes.ok) {
        const data = (await statusRes.json()) as BridgeStatusData;
        if (reqGen !== loadAllReqGenRef.current || controller?.signal.aborted) return;
        setBridge(data);
      }
      if (tokensRes && tokensRes.ok) {
        const data = (await tokensRes.json()) as MCPTokensListResponse;
        if (reqGen !== loadAllReqGenRef.current || controller?.signal.aborted) return;
        setTokens(Array.isArray(data.items) ? data.items.filter((item) => !item.revoked) : []);
        if (typeof data.allowed === 'boolean') {
          setHarnessAllowed(data.allowed);
        }
        setEndpointUrl(typeof data.endpoint_url === 'string' ? data.endpoint_url : '');
        setLastConnectedAt(
          typeof data.last_connected_at === 'number' && Number.isFinite(data.last_connected_at)
            ? data.last_connected_at
            : null,
        );
        setLastClientHint(
          typeof data.last_client_hint === 'string' && data.last_client_hint.trim()
            ? data.last_client_hint.trim()
            : null,
        );
      }
    } catch (err) {
      if (
        reqGen !== loadAllReqGenRef.current ||
        controller?.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      setFeedback({ tone: 'danger', text: '读取桥接状态或令牌失败，请稍后重试。' });
    } finally {
      if (reqGen === loadAllReqGenRef.current) {
        loadAllAbortRef.current = null;
        setLoading(false);
        onBusyChange?.(false);
      }
    }
  }, [mcpEnabled, onBusyChange]);

  useEffect(() => {
    void loadAll();
    return () => {
      loadAllAbortRef.current?.abort();
      loadAllAbortRef.current = null;
      loadAllReqGenRef.current += 1;
    };
  }, [loadAll, refreshTick]);

  const copyText = async (text: string, okMsg: string) => {
    try {
      await navigator.clipboard.writeText(text);
      if (!showToast(okMsg, 'success')) {
        setFeedback({ tone: 'success', text: okMsg });
      }
    } catch {
      setFeedback({ tone: 'warning', text: '浏览器限制了自动复制，请手动选中复制。' });
    }
  };

  const handleCreateToken = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!mcpEnabled || creating) return;
    setCreating(true);
    setFeedback(null);
    try {
      const res = await fetch(withBase('/api/server/me/mcp-tokens'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ label: label.trim() || '办公电脑' }),
      });
      const body = (await res.json()) as { token?: string; error?: { message?: string } };
      if (!res.ok || !body.token) {
        setFeedback({ tone: 'danger', text: body.error?.message || '生成令牌失败，请重试。' });
        return;
      }
      setCreatedToken(body.token);
      setLabel('');
      await loadAll();
    } catch {
      setFeedback({ tone: 'danger', text: '生成令牌失败，请检查网络。' });
    } finally {
      setCreating(false);
    }
  };

  const handleRevoke = async (tokenId: string) => {
    if (revokingId) return;
    setRevokingId(tokenId);
    setFeedback(null);
    try {
      const res = await fetch(withBase(`/api/server/me/mcp-tokens/${encodeURIComponent(tokenId)}`), {
        method: 'DELETE',
        credentials: 'same-origin',
      });
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: '吊销令牌失败，请重试。' });
        return;
      }
      if (!showToast('令牌已吊销', 'info')) {
        setFeedback({ tone: 'info', text: '令牌已吊销。' });
      }
      await loadAll();
    } catch {
      setFeedback({ tone: 'danger', text: '吊销令牌失败，请检查网络。' });
    } finally {
      setRevokingId(null);
    }
  };

  const handleDisconnectBridgeDevice = async (clientId: string, deviceName: string) => {
    if (!clientId || disconnectingId) return;
    setDisconnectingId(clientId);
    setFeedback(null);
    try {
      const res = await fetch(
        withBase(`/api/server/data-bridge/devices/${encodeURIComponent(clientId)}/disconnect`),
        {
          method: 'POST',
          credentials: 'same-origin',
        },
      );
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: `断开设备「${deviceName}」失败，请稍后重试。` });
        return;
      }
      if (!showToast(`已断开设备「${deviceName}」`, 'info')) {
        setFeedback({ tone: 'info', text: `已断开设备「${deviceName}」。` });
      }
      await loadAll();
    } catch {
      setFeedback({ tone: 'danger', text: '断开设备失败，请检查网络连接。' });
    } finally {
      setDisconnectingId(null);
    }
  };

  const closeCreatePanel = () => {
    setCreatingOpen(false);
    setCreatedToken(null);
    setLabel('');
  };

  const publicOrigin =
    typeof window !== 'undefined' && window.location?.origin
      ? `${window.location.origin}${readBasePath()}`
      : '';
  const mcpUrl = `${publicOrigin}/mcp/harness`;
  const bundleHref = sanitizeHref(withBase('/api/server/data-bridge/client-bundle'));
  const devices = resolveBridgeDevices(bridge);
  const connected = Boolean(bridge?.connected) && devices.length > 0;
  const sources = Array.isArray(bridge?.sources) ? bridge.sources : [];
  const platformLabel = formatPlatform(bridge?.host_platform);
  const sourcesSummary = sources.join(' · ');
  const harnessReady = harnessAllowed === false || Boolean(formatCompactRelative(lastConnectedAt));
  const showReadinessStrip =
    mcpEnabled && !readinessDismissed && (!connected || !harnessReady);

  return (
    <>
      {feedback ? (
        <StatusBanner tone={feedback.tone} onDismiss={() => setFeedback(null)}>
          {feedback.text}
        </StatusBanner>
      ) : null}

      {showReadinessStrip ? (
        <section
          className="rwb-acct-group"
          aria-label="新成员就绪清单"
          data-onboarding-readiness=""
        >
          <div className="rwb-acct-group-head">
            <h2 className="rwb-acct-group-title">新成员就绪清单</h2>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setReadinessDismissed(true)}
            >
              先收起
            </Button>
          </div>
          <div className="rwb-acct-card">
            <div className="rwb-acct-row">
              <div className="rwb-acct-row-main">
                <div className="rwb-acct-row-title">
                  <span className="rwb-acct-dot is-online" aria-hidden="true" />
                  <span>1. 账号登录就绪</span>
                  <span className="rwb-acct-meta">·</span>
                  <span
                    className={`rwb-acct-dot${connected ? ' is-online' : ''}`}
                    aria-hidden="true"
                  />
                  <span>2. {connected ? '本机数据源已连' : '待连接本机数据源'}</span>
                  {harnessAllowed !== false ? (
                    <>
                      <span className="rwb-acct-meta">·</span>
                      <span
                        className={`rwb-acct-dot${harnessReady ? ' is-online' : ''}`}
                        aria-hidden="true"
                      />
                      <span>3. {harnessReady ? 'Harness 已接入' : '待接入 Harness Agent'}</span>
                    </>
                  ) : null}
                </div>
                <div className="rwb-acct-meta">
                  全部绿灯后本清单自动隐藏；请先在下方连接本机数据源并复制外部 Agent 接入命令。
                </div>
              </div>
            </div>
          </div>
        </section>
      ) : null}

      <section className="rwb-acct-group" aria-label="本机数据源与多设备" data-account-data-bridge="">
        <div className="rwb-acct-group-head">
          <h2 className="rwb-acct-group-title">本机数据源与设备节点</h2>
          {showRefreshButton ? (
            <RefreshButton loading={loading} onClick={() => void loadAll()} />
          ) : null}
        </div>
        <div className="rwb-acct-card">
          <div className="rwb-acct-row">
            <div className="rwb-acct-row-main">
              <div className="rwb-acct-row-title">
                <Badge tone={connected ? 'success' : 'warning'}>
                  {connected ? `已连接 · ${devices.length} 台` : '未连接'}
                </Badge>
                {connected ? (
                  <span className="rwb-acct-meta rwb-acct-mono">
                    {platformLabel ? `${platformLabel} · ` : ''}
                    {sources.length} 源
                  </span>
                ) : null}
              </div>
              {connected && sources.length ? (
                <div
                  className="rwb-acct-meta rwb-acct-mono"
                  data-tooltip={sourcesSummary}
                >
                  {sourcesSummary}
                </div>
              ) : (
                <div className="rwb-acct-meta">
                  支持多台本人电脑同时接入（Mac mini / MacBook Pro / Windows），互不踢下线
                </div>
              )}
            </div>
            <div className="rwb-acct-row-right">
              {compactBridgeLink ? (
                <a className={connected ? 'rwb-sp-btn' : 'rwb-acct-accent-btn'} href="#/settings/data">
                  {connected ? '管理设备与源' : '前往配置'}
                </a>
              ) : bundleHref ? (
                <a
                  className={connected ? 'rwb-sp-btn' : 'rwb-acct-accent-btn'}
                  href={bundleHref}
                  download="rwb-local-data-bridge.zip"
                  data-bridge-download=""
                >
                  下载启动包
                </a>
              ) : null}
            </div>
          </div>

          {devices.length > 0 ? (
            <div className="rwb-device-list" data-account-bridge-devices="">
              {devices.map((dev) => {
                const cid = dev.client_id || '';
                const name = dev.device_name || cid;
                const devSources = Array.isArray(dev.sources) ? dev.sources : [];
                return (
                  <div key={cid} className="rwb-acct-row rwb-device-item" data-bridge-device-row={cid}>
                    <div className="rwb-acct-row-main">
                      <div className="rwb-acct-row-title">
                        <span>{name}</span>
                        <Badge tone={dev.device_role === 'primary' ? 'success' : 'neutral'}>
                          {formatDeviceRole(dev.device_role)}
                        </Badge>
                        {dev.reports_mounted ? (
                          <Badge tone="info">研报：{dev.reports_root_name || '已挂载'}</Badge>
                        ) : null}
                      </div>
                      <div className="rwb-acct-meta rwb-acct-mono" data-tooltip={devSources.join(' · ')}>
                        {formatPlatform(dev.host_platform)} · {devSources.length} 源
                        {dev.last_seen_at ? ` · 心跳 ${formatRelativeTime(dev.last_seen_at)}` : ''}
                      </div>
                    </div>
                    <div className="rwb-acct-row-right">
                      <button
                        type="button"
                        className="rwb-acct-revoke"
                        disabled={disconnectingId === cid}
                        onClick={() => void handleDisconnectBridgeDevice(cid, name)}
                      >
                        {disconnectingId === cid ? '断开中…' : '断开'}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : null}
        </div>
      </section>

      <section className="rwb-acct-group" aria-label="个人令牌" data-account-pat-manager="">
        <div className="rwb-acct-group-head">
          <h2 className="rwb-acct-group-title">个人令牌</h2>
          {mcpEnabled && !creatingOpen && !createdToken ? (
            <Button size="sm" variant="secondary" onClick={() => setCreatingOpen(true)}>
              + 新建令牌
            </Button>
          ) : null}
        </div>
        {harnessAllowed === false ? (
          <StatusBanner tone="warning">
            管理员已关闭外部 Harness / MCP 接入（仅本机数据源 PAT 仍可用）
          </StatusBanner>
        ) : null}
        <div className="rwb-acct-card">
          {mcpEnabled && (creatingOpen || createdToken) ? (
            <div className="rwb-acct-create">
              {createdToken ? (
                <>
                  <div className="rwb-acct-secret-row">
                    <code className="rwb-acct-secret-code" data-tooltip={createdToken}>
                      {createdToken}
                    </code>
                    <div className="rwb-acct-row-right">
                      <Button
                        size="sm"
                        variant="primary"
                        onClick={() => void copyText(createdToken, '个人令牌已复制。')}
                      >
                        复制令牌
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => void copyText(mcpUrl, 'MCP 地址已复制。')}
                      >
                        复制 MCP 地址
                      </Button>
                      <Button size="sm" variant="ghost" onClick={closeCreatePanel}>
                        完成
                      </Button>
                    </div>
                  </div>
                  <div className="rwb-acct-meta">
                    仅展示这一次，请立即保存（永久有效，改密自动失效）。
                  </div>
                </>
              ) : (
                <form className="rwb-acct-create-form" onSubmit={(e) => void handleCreateToken(e)}>
                  <input
                    className="rwb-acct-input"
                    type="text"
                    value={label}
                    onChange={(e) => setLabel(e.target.value)}
                    maxLength={64}
                    placeholder="备注名称（如：办公电脑）"
                    aria-label="令牌备注名称"
                    autoFocus
                  />
                  <Button type="submit" variant="primary" size="sm" pending={creating}>
                    生成
                  </Button>
                  <Button type="button" variant="ghost" size="sm" onClick={closeCreatePanel}>
                    取消
                  </Button>
                </form>
              )}
            </div>
          ) : null}

          {!mcpEnabled ? (
            <div className="rwb-acct-row">
              <div className="rwb-acct-meta">当前服务器未启用个人令牌。</div>
            </div>
          ) : tokens.length === 0 ? (
            <div className="rwb-acct-row">
              <div className="rwb-acct-meta">
                暂无令牌，点击右上角「+ 新建令牌」生成。
              </div>
            </div>
          ) : (
            tokens.map((item) => {
              const ts = item.last_used_at || item.created_at;
              return (
                <div key={item.id} className="rwb-acct-row">
                  <div className="rwb-acct-row-main">
                    <div className="rwb-acct-row-title">
                      <span>{item.label}</span>
                      <span className="rwb-acct-meta rwb-acct-mono">{item.token_prefix}</span>
                    </div>
                  </div>
                  <div className="rwb-acct-row-right">
                    <span
                      className="rwb-acct-meta rwb-acct-mono"
                      data-tooltip={
                        item.last_used_at
                          ? `最近使用：${formatFullTime(item.last_used_at)}`
                          : `创建于：${formatFullTime(item.created_at)}`
                      }
                    >
                      {formatRelativeTime(ts)}
                    </span>
                    <button
                      type="button"
                      className="rwb-acct-revoke"
                      disabled={revokingId === item.id}
                      onClick={() => void handleRevoke(item.id)}
                    >
                      {revokingId === item.id ? '吊销中…' : '吊销'}
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </section>

      {mcpEnabled && harnessAllowed !== false ? (
        <section className="rwb-acct-group" aria-label="外部 Agent 一键接入" data-harness-onboarding="">
          <div className="rwb-acct-group-head">
            <h2 className="rwb-acct-group-title">外部 Agent 一键接入</h2>
          </div>
          <div className="rwb-acct-card rwb-harness-card">
            <HarnessOnboardingPanel
              allowed={harnessAllowed}
              endpointUrl={endpointUrl || mcpUrl}
              lastConnectedAt={lastConnectedAt}
              lastClientHint={lastClientHint}
              tokenInMemory={createdToken}
              onCreateTokenClick={() => setCreatingOpen(true)}
            />
          </div>
        </section>
      ) : null}
    </>
  );
}
