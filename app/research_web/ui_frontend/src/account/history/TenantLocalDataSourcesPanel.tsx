import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Badge,
  RefreshButton,
  Select,
  StatusBanner,
  type Tone,
} from '../../components';
import { sanitizeHref } from '../../workspace-utils';
import type { BridgeCacheStats, BridgeDiagnoseData, BridgeStatusData } from './types';
import {
  LOCAL_BRIDGE_SOURCE_CATALOG,
  buildOneLineInstallCommand,
  detectClientOs,
  formatBridgeBytes,
  formatDeviceRole,
  formatPlatform,
  formatRelativeTime,
  readBasePath,
  resolveBridgeDevices,
  showToast,
  withBase,
} from './utils';

export function TenantLocalDataSourcesPanel({ mcpEnabled }: { mcpEnabled: boolean }) {
  const [bridge, setBridge] = useState<BridgeStatusData | null>(null);
  const [loading, setLoading] = useState(false);
  const [osTab, setOsTab] = useState<'macos' | 'windows'>(() => detectClientOs());
  const [deviceNameInput, setDeviceNameInput] = useState('');
  const [deviceRoleInput, setDeviceRoleInput] = useState<'primary' | 'data' | 'compute'>('data');
  const [generatingCmd, setGeneratingCmd] = useState(false);
  const [installCmd, setInstallCmd] = useState<string | null>(null);
  const [clearingDeviceId, setClearingDeviceId] = useState<string | null>(null);
  const [diagnosingDeviceId, setDiagnosingDeviceId] = useState<string | null>(null);
  const [disconnectingDeviceId, setDisconnectingDeviceId] = useState<string | null>(null);
  const [diagnosis, setDiagnosis] = useState<BridgeDiagnoseData | null>(null);
  const [feedback, setFeedback] = useState<{ tone: Tone; text: string } | null>(null);
  const statusAbortRef = useRef<AbortController | null>(null);
  const statusReqGenRef = useRef(0);

  const loadStatus = useCallback(async () => {
    if (typeof fetch !== 'function') return;
    statusAbortRef.current?.abort();
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    statusAbortRef.current = controller;
    const reqGen = ++statusReqGenRef.current;
    setLoading(true);
    try {
      const res = await fetch(withBase('/api/server/data-bridge/status'), {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(controller ? { signal: controller.signal } : {}),
      });
      if (reqGen !== statusReqGenRef.current || controller?.signal.aborted) return;
      if (res.ok) {
        const data = (await res.json()) as BridgeStatusData;
        if (reqGen !== statusReqGenRef.current || controller?.signal.aborted) return;
        setBridge(data);
      }
    } catch (err) {
      if (
        reqGen !== statusReqGenRef.current ||
        controller?.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError')
      ) {
        return;
      }
      setFeedback({ tone: 'danger', text: '读取本机数据源状态失败，请稍后重试。' });
    } finally {
      if (reqGen === statusReqGenRef.current) {
        statusAbortRef.current = null;
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadStatus();
    return () => {
      statusAbortRef.current?.abort();
      statusAbortRef.current = null;
      statusReqGenRef.current += 1;
    };
  }, [loadStatus]);

  const publicOrigin =
    typeof window !== 'undefined' && window.location?.origin
      ? `${window.location.origin}${readBasePath()}`
      : '';
  const bundleHref = sanitizeHref(withBase('/api/server/data-bridge/client-bundle'));
  const devices = resolveBridgeDevices(bridge);
  const connected = Boolean(bridge?.connected) && devices.length > 0;
  const sources = Array.isArray(bridge?.sources) ? bridge.sources : [];
  const sourceSet = new Set(sources);
  const platformLabel = formatPlatform(bridge?.host_platform);
  const cacheStats = bridge?.cache_stats || null;
  const clearingCache = clearingDeviceId !== null;
  const diagnosing = diagnosingDeviceId !== null;

  const handleGenerateAndCopyCmd = async () => {
    if (!mcpEnabled || generatingCmd || !publicOrigin) return;
    setGeneratingCmd(true);
    setFeedback(null);
    try {
      const cleanName = deviceNameInput.trim();
      const res = await fetch(withBase('/api/server/me/mcp-tokens'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          label:
            cleanName ||
            (osTab === 'windows' ? 'Windows 本机数据源' : 'macOS 本机数据源'),
        }),
      });
      const body = (await res.json()) as { token?: string; error?: { message?: string } };
      if (!res.ok || !body.token) {
        setFeedback({ tone: 'danger', text: body.error?.message || '生成一键安装命令失败，请重试。' });
        return;
      }
      const cmd = buildOneLineInstallCommand(
        osTab,
        publicOrigin,
        body.token,
        cleanName,
        deviceRoleInput,
      );
      setInstallCmd(cmd);
      try {
        await navigator.clipboard.writeText(cmd);
        if (!showToast('一键安装命令已复制，请粘贴到终端回车执行。', 'success')) {
          setFeedback({ tone: 'success', text: '一键安装命令已复制，请粘贴到终端回车执行。' });
        }
      } catch {
        setFeedback({ tone: 'info', text: '已生成一键安装命令，请点击下方命令框手动复制。' });
      }
    } catch {
      setFeedback({ tone: 'danger', text: '生成一键安装命令失败，请检查网络。' });
    } finally {
      setGeneratingCmd(false);
    }
  };

  const handleClearLocalCache = async (targetClientId?: string | null) => {
    if (!connected || clearingCache) return;
    const key = targetClientId || '__default__';
    setClearingDeviceId(key);
    setFeedback(null);
    try {
      const qs = targetClientId ? `?client_id=${encodeURIComponent(targetClientId)}` : '';
      const res = await fetch(withBase(`/api/server/data-bridge/clear-cache${qs}`), {
        method: 'POST',
        credentials: 'same-origin',
      });
      const body = (await res.json().catch(() => ({}))) as {
        cleared?: number;
        cache_stats?: BridgeCacheStats | null;
        executed_by?: { device_name?: string };
        error?: { message?: string };
      };
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: body.error?.message || '清空本机缓存失败，请确认设备在线。' });
        return;
      }
      void loadStatus();
      const targetLabel = body.executed_by?.device_name ? `（${body.executed_by.device_name}）` : '';
      const msg = `已清空本机缓存${targetLabel}（共清除 ${body.cleared ?? 0} 条）。`;
      if (!showToast(msg, 'success')) {
        setFeedback({ tone: 'success', text: msg });
      }
    } catch {
      setFeedback({ tone: 'danger', text: '清空本机缓存失败，请检查网络连接。' });
    } finally {
      setClearingDeviceId(null);
    }
  };

  const handleDiagnoseSources = async (targetClientId?: string | null) => {
    if (!connected || diagnosing) return;
    const key = targetClientId || '__default__';
    setDiagnosingDeviceId(key);
    setFeedback(null);
    try {
      const qs = targetClientId ? `?client_id=${encodeURIComponent(targetClientId)}` : '';
      const res = await fetch(withBase(`/api/server/data-bridge/diagnose${qs}`), {
        method: 'POST',
        credentials: 'same-origin',
      });
      const body = (await res.json().catch(() => ({}))) as BridgeDiagnoseData & {
        error?: { message?: string };
      };
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: body.error?.message || '本机测源失败，请确认设备在线。' });
        return;
      }
      setDiagnosis(body);
      void loadStatus();
      const readyCount = Array.isArray(body.sources) ? body.sources.length : sources.length;
      const devLabel = body.executed_by?.device_name ? `（${body.executed_by.device_name}）` : '';
      const msg = `已完成设备测源${devLabel}：${readyCount} 个数据源就绪。`;
      if (!showToast(msg, 'success')) {
        setFeedback({ tone: 'success', text: msg });
      }
    } catch {
      setFeedback({ tone: 'danger', text: '本机测源失败，请检查网络连接。' });
    } finally {
      setDiagnosingDeviceId(null);
    }
  };

  const handleDisconnectDevice = async (clientId: string, deviceLabel: string) => {
    if (!clientId || disconnectingDeviceId) return;
    setDisconnectingDeviceId(clientId);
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
        setFeedback({ tone: 'danger', text: `断开 ${deviceLabel} 失败，请稍后重试。` });
        return;
      }
      const msg = `已断开设备「${deviceLabel}」连接。`;
      if (!showToast(msg, 'info')) {
        setFeedback({ tone: 'info', text: msg });
      }
      await loadStatus();
    } catch {
      setFeedback({ tone: 'danger', text: '断开设备失败，请检查网络连接。' });
    } finally {
      setDisconnectingDeviceId(null);
    }
  };

  const extraSources = sources.filter(
    (id) => !LOCAL_BRIDGE_SOURCE_CATALOG.some((item) => item.id === id),
  );

  return (
    <div className="rwb-settings-stack" data-tenant-local-data-sources="true">
      {feedback ? (
        <StatusBanner tone={feedback.tone} onDismiss={() => setFeedback(null)}>
          {feedback.text}
        </StatusBanner>
      ) : null}

      {connected && bridge?.update_available ? (
        <StatusBanner
          tone="info"
          title="发现新版启动包"
          actions={
            bundleHref ? (
              <a
                className="rwb-acct-accent-btn"
                href={bundleHref}
                download="rwb-local-data-bridge.zip"
              >
                下载 v{bridge.latest_version}
              </a>
            ) : null
          }
        >
          当前本机桥接为 {bridge.client_version ? `v${bridge.client_version}` : '旧版本'}，服务端最新 v
          {bridge.latest_version}（支持开机自启与远程测源/清缓存）。
        </StatusBanner>
      ) : null}

      <section className="rwb-acct-group" aria-label="本机数据源与多设备连接" data-account-data-bridge="">
        <div className="rwb-acct-group-head">
          <h2 className="rwb-acct-group-title">本机数据源与多设备协同</h2>
          <RefreshButton loading={loading} onClick={() => void loadStatus()} />
        </div>
        <div className="rwb-acct-card">
          <div className="rwb-acct-row">
            <div className="rwb-acct-row-main">
              <div className="rwb-acct-row-title">
                <Badge tone={connected ? 'success' : 'warning'}>
                  {connected ? `已连接 · ${devices.length} 台设备` : '未连接'}
                </Badge>
                {connected ? (
                  <span className="rwb-acct-meta rwb-acct-mono">
                    {platformLabel ? `${platformLabel} · ` : ''}
                    {sources.length} 源就绪
                    {bridge?.client_version ? ` · v${bridge.client_version}` : ''}
                  </span>
                ) : null}
              </div>
              <div className="rwb-acct-meta">
                {connected
                  ? cacheStats
                    ? `网站入口在线 · 主节点缓存：${cacheStats.entries ?? 0} 条 · ${formatBridgeBytes(cacheStats.bytes)}（命中 ${cacheStats.hits ?? 0} 次，多设备按能力自动路由且互不干扰）`
                    : '网站入口在线 · 多台本人设备可同时在线并按数据源/研报挂载能力路由，不与其他账号共享。'
                  : '网站入口在线 · 暂无个人设备节点连接（当前仅可浏览获准共享存量，绝不会代用管理员账号）。'}
              </div>
            </div>
            <div className="rwb-acct-row-right">
              {connected ? (
                <>
                  <button
                    type="button"
                    className="rwb-sp-btn"
                    disabled={diagnosing}
                    onClick={() => void handleDiagnoseSources()}
                    data-bridge-diagnose=""
                  >
                    {diagnosing ? '测源中…' : '一键测源'}
                  </button>
                  <button
                    type="button"
                    className="rwb-sp-btn"
                    disabled={clearingCache}
                    onClick={() => void handleClearLocalCache()}
                    data-bridge-clear-cache=""
                  >
                    {clearingCache ? '清空中…' : '清本机缓存'}
                  </button>
                </>
              ) : null}
              {bundleHref ? (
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
            <div className="rwb-device-list" data-bridge-device-list="">
              {devices.map((dev) => {
                const cid = dev.client_id || '';
                const label = dev.device_name || cid;
                const devSources = Array.isArray(dev.sources) ? dev.sources : [];
                const devPlat = formatPlatform(dev.host_platform);
                return (
                  <div key={cid} className="rwb-acct-row rwb-device-item" data-bridge-device={cid}>
                    <div className="rwb-acct-row-main">
                      <div className="rwb-acct-row-title">
                        <span>{label}</span>
                        <Badge tone={dev.device_role === 'primary' ? 'success' : 'neutral'}>
                          {formatDeviceRole(dev.device_role)}
                        </Badge>
                        {dev.reports_mounted ? (
                          <Badge tone="info">
                            研报：{dev.reports_root_name || '已挂载'}
                          </Badge>
                        ) : null}
                      </div>
                      <div
                        className="rwb-acct-meta rwb-acct-mono"
                        data-tooltip={`${cid} · ${devSources.join(', ')}`}
                      >
                        {devPlat ? `${devPlat} · ` : ''}
                        {devSources.length} 源
                        {dev.client_version ? ` · v${dev.client_version}` : ''}
                        {dev.last_seen_at ? ` · 心跳 ${formatRelativeTime(dev.last_seen_at)}` : ''}
                        {dev.cache_stats
                          ? ` · 缓存 ${dev.cache_stats.entries ?? 0} 条/${formatBridgeBytes(dev.cache_stats.bytes)}`
                          : ''}
                      </div>
                    </div>
                    <div className="rwb-acct-row-right">
                      <button
                        type="button"
                        className="rwb-sp-btn"
                        disabled={diagnosing}
                        onClick={() => void handleDiagnoseSources(cid)}
                        data-bridge-device-diagnose={cid}
                      >
                        {diagnosingDeviceId === cid ? '测源中…' : '测源'}
                      </button>
                      <button
                        type="button"
                        className="rwb-sp-btn"
                        disabled={clearingCache}
                        onClick={() => void handleClearLocalCache(cid)}
                        data-bridge-device-clear={cid}
                      >
                        {clearingDeviceId === cid ? '清空中…' : '清缓存'}
                      </button>
                      <button
                        type="button"
                        className="rwb-acct-revoke"
                        disabled={disconnectingDeviceId === cid}
                        onClick={() => void handleDisconnectDevice(cid, label)}
                        data-bridge-device-disconnect={cid}
                      >
                        {disconnectingDeviceId === cid ? '断开中…' : '断开'}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : null}

          <div className="rwb-acct-row">
            <div className="rwb-acct-row-main">
              <div className="rwb-acct-row-title">
                <span>接入新设备（一键终端命令）</span>
                <div className="rwb-acct-os-tabs" role="tablist" aria-label="选择系统">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={osTab === 'macos'}
                    className={`rwb-acct-os-tab${osTab === 'macos' ? ' is-active' : ''}`}
                    onClick={() => {
                      setOsTab('macos');
                      setInstallCmd(null);
                    }}
                  >
                    macOS
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={osTab === 'windows'}
                    className={`rwb-acct-os-tab${osTab === 'windows' ? ' is-active' : ''}`}
                    onClick={() => {
                      setOsTab('windows');
                      setInstallCmd(null);
                    }}
                  >
                    Windows
                  </button>
                </div>
              </div>
              <div className="rwb-device-inputs">
                <input
                  type="text"
                  className="rwb-acct-input"
                  value={deviceNameInput}
                  maxLength={48}
                  placeholder="可选设备名（如：MacBook-Pro / Mac-mini）"
                  aria-label="设备名称"
                  onChange={(e) => {
                    setDeviceNameInput(e.currentTarget.value);
                    setInstallCmd(null);
                  }}
                />
                <Select
                  aria-label="设备角色"
                  value={deviceRoleInput}
                  onChange={(e) => {
                    setDeviceRoleInput(e.currentTarget.value as 'primary' | 'data' | 'compute');
                    setInstallCmd(null);
                  }}
                >
                  <option value="data">数据节点</option>
                  <option value="primary">主节点</option>
                  <option value="compute">计算节点</option>
                </Select>
              </div>
              <div className="rwb-acct-meta">
                {osTab === 'macos'
                  ? '支持多台 Mac 同时在线不互踢：打开「终端」粘贴回车即可后台常驻。'
                  : '打开 Windows PowerShell 粘贴回车即可，自动创建虚拟环境并后台常驻。'}
              </div>
            </div>
            <div className="rwb-acct-row-right">
              <button
                type="button"
                className="rwb-acct-accent-btn"
                disabled={!mcpEnabled || generatingCmd}
                onClick={() => void handleGenerateAndCopyCmd()}
                data-bridge-copy-cmd=""
              >
                {generatingCmd ? '生成中…' : `复制 ${osTab === 'macos' ? 'macOS' : 'Windows'} 一键命令`}
              </button>
            </div>
          </div>

          {installCmd ? (
            <div className="rwb-acct-create">
              <code className="rwb-acct-cmd-box">{installCmd}</code>
              <div className="rwb-acct-meta">
                已为你签发一条永久个人令牌并嵌入上述命令（可在「设置 → 账号 → 个人令牌」随时吊销）。
              </div>
            </div>
          ) : null}
        </div>
      </section>

      <section className="rwb-acct-group" aria-label="本机数据源清单">
        <div className="rwb-acct-group-head">
          <h2 className="rwb-acct-group-title">本机数据源清单（每账号完全隔离）</h2>
        </div>
        <div className="rwb-acct-card">
          {LOCAL_BRIDGE_SOURCE_CATALOG.map((item) => {
            const diag = diagnosis?.diagnostics?.[item.id];
            const ready = diag ? Boolean(diag.ready) : connected && sourceSet.has(item.id);
            const detailText = diag?.detail || item.hint;
            return (
              <div key={item.id} className="rwb-acct-row">
                <div className="rwb-acct-row-main">
                  <div className="rwb-acct-row-title">
                    <span>{item.name}</span>
                    <span className="rwb-acct-meta rwb-acct-mono">{item.id}</span>
                  </div>
                  <div className="rwb-acct-meta" data-tooltip={detailText}>
                    {detailText}
                  </div>
                </div>
                <div className="rwb-acct-row-right">
                  <span className={`rwb-acct-source-pill${ready ? ' is-ready' : ''}`}>
                    <span className={`rwb-acct-dot${ready ? ' is-online' : ''}`} aria-hidden="true" />
                    {ready ? '已就绪' : connected ? '未检测到' : '待连接'}
                  </span>
                </div>
              </div>
            );
          })}
          {extraSources.map((sourceId) => (
            <div key={sourceId} className="rwb-acct-row">
              <div className="rwb-acct-row-main">
                <div className="rwb-acct-row-title">
                  <span className="rwb-acct-mono">{sourceId}</span>
                </div>
                <div className="rwb-acct-meta">由本机桥接上报的自定义数据源</div>
              </div>
              <div className="rwb-acct-row-right">
                <span className="rwb-acct-source-pill is-ready">
                  <span className="rwb-acct-dot is-online" aria-hidden="true" />
                  已就绪
                </span>
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
