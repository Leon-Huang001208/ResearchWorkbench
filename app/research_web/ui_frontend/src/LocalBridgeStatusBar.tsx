import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Badge,
  Button,
  CopyableCode,
  RefreshButton,
  SegmentedControl,
  Select,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import {
  buildOneLineInstallCommand,
  detectClientOs,
  formatPlatform,
  readBasePath,
  resolveBridgeDevices,
  withBase,
  type BridgeDeviceItem,
  type BridgeDiagnoseData,
  type BridgeStatusData,
} from './AccountHistoryWorkspace';

function showBridgeToast(message: string, tone: 'success' | 'info' | 'warning' | 'error' = 'info'): boolean {
  if (typeof window === 'undefined') return false;
  const fn = (window as unknown as { __rwbToast?: (msg: string, t?: string) => void }).__rwbToast;
  if (typeof fn === 'function') {
    fn(message, tone);
    return true;
  }
  return false;
}

function formatCacheMb(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes <= 0) return '0 MB';
  const mb = bytes / (1024 * 1024);
  return mb < 0.1 ? '<0.1 MB' : `${mb.toFixed(1)} MB`;
}

function formatDiskGb(bytes?: number | null): string | null {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes <= 0) return null;
  const gb = bytes / (1024 * 1024 * 1024);
  return gb >= 100 ? `${gb.toFixed(0)} GB` : `${gb.toFixed(1)} GB`;
}

interface BridgePreferencesData {
  home_dir?: string;
  cache_max_mb?: number;
  reports_dir?: string;
  disk_free_bytes?: number | null;
}

export interface LocalBridgeStatusBarProps {
  /** Whether bridge is required for this user (true for non-primary tenant, false for admin). */
  required: boolean;
  mcpEnabled?: boolean;
  /** Externally managed bridge status (if provided by UnifiedBridgeDataSourcesView). */
  bridge?: BridgeStatusData | null;
  loading?: boolean;
  selectedTarget?: string;
  onSelectTarget?: (target: string) => void;
  onRefresh?: () => void;
  setupOpen?: boolean;
  onSetupOpenChange?: (open: boolean) => void;
}

export function LocalBridgeStatusBar({
  required,
  mcpEnabled = true,
  bridge: externalBridge,
  loading: externalLoading = false,
  selectedTarget = '__auto__',
  onSelectTarget,
  onRefresh,
  setupOpen: controlledSetupOpen,
  onSetupOpenChange,
}: LocalBridgeStatusBarProps) {
  const [internalBridge, setInternalBridge] = useState<BridgeStatusData | null>(null);
  const [internalLoading, setInternalLoading] = useState(false);
  const [internalSetupOpen, setInternalSetupOpen] = useState(false);
  const [osTab, setOsTab] = useState<'macos' | 'windows'>(() => detectClientOs());
  const [deviceNameInput, setDeviceNameInput] = useState('');
  const [installDirInput, setInstallDirInput] = useState('');
  const [deviceRoleInput, setDeviceRoleInput] = useState<'primary' | 'data' | 'compute'>('data');
  const [generatingCmd, setGeneratingCmd] = useState(false);
  const [installCmd, setInstallCmd] = useState<string | null>(null);
  const [diagnosingId, setDiagnosingId] = useState<string | null>(null);
  const [clearingId, setClearingId] = useState<string | null>(null);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [disconnectingId, setDisconnectingId] = useState<string | null>(null);
  const [diagnosis, setDiagnosis] = useState<BridgeDiagnoseData | null>(null);
  const [prefsLoading, setPrefsLoading] = useState(false);
  const [prefsSaving, setPrefsSaving] = useState(false);
  const [prefsHomeDir, setPrefsHomeDir] = useState('');
  const [cacheMaxMbInput, setCacheMaxMbInput] = useState('2048');
  const [reportsDirInput, setReportsDirInput] = useState('');
  const [feedback, setFeedback] = useState<{ tone: Tone; text: string } | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const managedExternally = externalBridge !== undefined;
  const bridge = managedExternally ? externalBridge : internalBridge;
  const loading = managedExternally ? externalLoading : internalLoading;
  const setupOpen = controlledSetupOpen !== undefined ? controlledSetupOpen : internalSetupOpen;
  const setSetupOpen = useCallback(
    (next: boolean) => {
      if (!next) setInstallCmd(null);
      if (onSetupOpenChange) onSetupOpenChange(next);
      else setInternalSetupOpen(next);
    },
    [onSetupOpenChange],
  );

  useEffect(() => {
    if (!setupOpen) setInstallCmd(null);
  }, [setupOpen]);

  const loadSelfStatus = useCallback(async () => {
    if (managedExternally || typeof fetch !== 'function') return;
    abortRef.current?.abort();
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    abortRef.current = ctrl;
    setInternalLoading(true);
    try {
      const res = await fetch(withBase('/api/server/data-bridge/status'), {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(ctrl ? { signal: ctrl.signal } : {}),
      });
      if (res.ok && !ctrl?.signal.aborted) {
        const data = (await res.json()) as BridgeStatusData;
        setInternalBridge(data);
      }
    } catch {
      // Admin single-user mode without multiuser gateway quietly hides status errors.
    } finally {
      if (!ctrl?.signal.aborted) setInternalLoading(false);
    }
  }, [managedExternally]);

  useEffect(() => {
    if (!managedExternally) {
      void loadSelfStatus();
    }
    return () => abortRef.current?.abort();
  }, [managedExternally, loadSelfStatus]);

  const devices: BridgeDeviceItem[] = resolveBridgeDevices(bridge);
  const connected = Boolean(bridge?.connected) && devices.length > 0;
  const activeClientId =
    selectedTarget && selectedTarget !== '__auto__' && selectedTarget !== '__all__'
      ? selectedTarget
      : devices[0]?.client_id || null;
  const bundleHref = sanitizeHref(withBase('/api/server/data-bridge/client-bundle'));
  const publicOrigin =
    typeof window !== 'undefined' && window.location?.origin
      ? `${window.location.origin}${readBasePath()}`
      : '';

  useEffect(() => {
    setInstallCmd(null);
  }, [osTab]);

  useEffect(() => {
    setPrefsHomeDir('');
    setCacheMaxMbInput('2048');
    setReportsDirInput('');
  }, [activeClientId]);

  const triggerRefresh = () => {
    if (onRefresh) onRefresh();
    else void loadSelfStatus();
  };

  const handleGenerateCmd = async () => {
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
          label: cleanName || (osTab === 'windows' ? 'Windows 本机数据桥' : 'macOS 本机数据桥'),
        }),
      });
      const body = (await res.json().catch(() => ({}))) as { token?: string; error?: { message?: string } };
      if (!res.ok || !body.token) {
        setFeedback({ tone: 'danger', text: body.error?.message || '生成一键命令失败，请重试。' });
        return;
      }
      const cmd = buildOneLineInstallCommand(
        osTab,
        publicOrigin,
        body.token,
        cleanName,
        deviceRoleInput,
        installDirInput.trim(),
      );
      setInstallCmd(cmd);
      try {
        await navigator.clipboard.writeText(cmd);
        if (!showBridgeToast('一键接入命令已复制，请粘贴到本机终端执行。', 'success')) {
          setFeedback({ tone: 'success', text: '一键接入命令已复制，请粘贴到本机终端执行。' });
        }
      } catch {
        setFeedback({ tone: 'info', text: '命令已生成，请点击下方代码块复制执行。' });
      }
    } catch {
      setFeedback({ tone: 'danger', text: '生成一键命令失败，请检查网络连接。' });
    } finally {
      setGeneratingCmd(false);
    }
  };

  const handleDiagnose = async (targetCid?: string | null) => {
    if (!connected || diagnosingId !== null) return;
    const cid = targetCid || activeClientId;
    setDiagnosingId(cid || '__default__');
    setFeedback(null);
    try {
      const qs = cid ? `?client_id=${encodeURIComponent(cid)}` : '';
      const res = await fetch(withBase(`/api/server/data-bridge/diagnose${qs}`), {
        method: 'POST',
        credentials: 'same-origin',
      });
      const data = (await res.json().catch(() => ({}))) as BridgeDiagnoseData & { error?: { message?: string } };
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: data.error?.message || '本机测源失败，请确认桥接在线。' });
        return;
      }
      setDiagnosis(data);
      setSetupOpen(true);
      triggerRefresh();
      showBridgeToast('本机数据源诊断已完成。', 'success');
    } catch {
      setFeedback({ tone: 'danger', text: '本机测源失败，请检查网络。' });
    } finally {
      setDiagnosingId(null);
    }
  };

  const handleClearCache = async (targetCid?: string | null) => {
    if (!connected || clearingId !== null) return;
    const cid = targetCid || activeClientId;
    setClearingId(cid || '__default__');
    setFeedback(null);
    try {
      const qs = cid ? `?client_id=${encodeURIComponent(cid)}` : '';
      const res = await fetch(withBase(`/api/server/data-bridge/clear-cache${qs}`), {
        method: 'POST',
        credentials: 'same-origin',
      });
      const data = (await res.json().catch(() => ({}))) as { cleared?: number; error?: { message?: string } };
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: data.error?.message || '清理本机缓存失败。' });
        return;
      }
      triggerRefresh();
      const msg = `已清理本机查询缓存（清除 ${data.cleared ?? 0} 条）。`;
      if (!showBridgeToast(msg, 'success')) {
        setFeedback({ tone: 'success', text: msg });
      }
    } catch {
      setFeedback({ tone: 'danger', text: '清理本机缓存失败，请检查网络。' });
    } finally {
      setClearingId(null);
    }
  };

  const handleSelfUpdate = async (targetCid?: string | null, allDevices = false) => {
    if (!connected || updatingId !== null) return;
    const cid = allDevices ? null : targetCid || activeClientId;
    setUpdatingId(allDevices ? '__all__' : cid || '__default__');
    setFeedback(null);
    try {
      const res = await fetch(withBase('/api/server/data-bridge/self-update'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(allDevices ? { all_devices: true } : { client_id: cid || undefined }),
      });
      const data = (await res.json().catch(() => ({}))) as {
        updated?: boolean;
        version?: string;
        synced_devices?: Array<{ device_name?: string }>;
        failed_devices?: Array<{ error_code?: string }>;
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        const msg =
          data.error?.code === 'bridge_upgrade_required'
            ? '当前设备客户端版本较旧，请在本机终端执行 rwb update 或重新运行一键安装命令。'
            : data.error?.message || '触发本机客户端更新失败。';
        setFeedback({ tone: 'danger', text: msg });
        return;
      }
      const syncedCount = data.synced_devices?.length ?? 1;
      const failedCount = data.failed_devices?.length ?? 0;
      const msg =
        failedCount > 0
          ? `已触发 ${syncedCount} 台设备升级（${failedCount} 台失败），客户端重启后自动重连。`
          : `已向 ${syncedCount} 台设备下发安全更新（SHA-256 校验通过后自动热重启）。`;
      triggerRefresh();
      if (!showBridgeToast(msg, 'success')) {
        setFeedback({ tone: 'success', text: msg });
      }
    } catch {
      setFeedback({ tone: 'danger', text: '触发客户端更新失败，请检查网络连接。' });
    } finally {
      setUpdatingId(null);
    }
  };

  const handleLoadPreferences = async (targetCid?: string | null) => {
    if (!connected || prefsLoading) return;
    const cid = targetCid || activeClientId;
    setPrefsLoading(true);
    setFeedback(null);
    try {
      const qs = cid ? `?client_id=${encodeURIComponent(cid)}` : '';
      const res = await fetch(withBase(`/api/server/data-bridge/preferences${qs}`), {
        credentials: 'same-origin',
        cache: 'no-store',
      });
      const data = (await res.json().catch(() => ({}))) as BridgePreferencesData & {
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        const msg =
          data.error?.code === 'bridge_upgrade_required'
            ? '读取本机空间偏好需要客户端 v2.6.0+，请先执行更新。'
            : data.error?.message || '读取本机空间配置失败。';
        setFeedback({ tone: 'warning', text: msg });
        return;
      }
      if (typeof data.home_dir === 'string') setPrefsHomeDir(data.home_dir);
      if (typeof data.cache_max_mb === 'number' && Number.isFinite(data.cache_max_mb)) {
        setCacheMaxMbInput(String(data.cache_max_mb));
      }
      if (typeof data.reports_dir === 'string') setReportsDirInput(data.reports_dir);
    } catch {
      setFeedback({ tone: 'danger', text: '读取本机空间配置失败，请检查网络。' });
    } finally {
      setPrefsLoading(false);
    }
  };

  const handleSavePreferences = async () => {
    if (!connected || prefsSaving) return;
    const parsedMb = Number.parseInt(cacheMaxMbInput.trim(), 10);
    if (!Number.isFinite(parsedMb) || parsedMb < 64 || parsedMb > 102400) {
      setFeedback({ tone: 'warning', text: '缓存上限需在 64 MB 至 102400 MB 之间。' });
      return;
    }
    setPrefsSaving(true);
    setFeedback(null);
    try {
      const res = await fetch(withBase('/api/server/data-bridge/preferences'), {
        method: 'PUT',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          client_id: activeClientId || undefined,
          cache_max_mb: parsedMb,
          reports_dir: reportsDirInput.trim(),
        }),
      });
      const data = (await res.json().catch(() => ({}))) as BridgePreferencesData & {
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        const msg =
          data.error?.code === 'bridge_upgrade_required'
            ? '修改本机空间偏好需要客户端 v2.6.0+，请先更新客户端。'
            : data.error?.message || '保存本机空间设置失败，请检查研报目录是否存在。';
        setFeedback({ tone: 'danger', text: msg });
        return;
      }
      if (typeof data.home_dir === 'string') setPrefsHomeDir(data.home_dir);
      triggerRefresh();
      const msg = '本机空间设置已直写至你的电脑 config.env（不落服务端）。';
      if (!showBridgeToast(msg, 'success')) {
        setFeedback({ tone: 'success', text: msg });
      }
    } catch {
      setFeedback({ tone: 'danger', text: '保存本机空间设置失败，请检查网络。' });
    } finally {
      setPrefsSaving(false);
    }
  };

  const handleDisconnect = async (cid: string) => {
    if (disconnectingId !== null) return;
    setDisconnectingId(cid);
    setFeedback(null);
    try {
      const res = await fetch(
        withBase(`/api/server/data-bridge/devices/${encodeURIComponent(cid)}/disconnect`),
        { method: 'POST', credentials: 'same-origin' },
      );
      if (!res.ok) {
        setFeedback({ tone: 'danger', text: '断开设备失败，可能已离线。' });
        return;
      }
      triggerRefresh();
      showBridgeToast('已断开该设备的数据桥连接。', 'info');
    } catch {
      setFeedback({ tone: 'danger', text: '断开设备失败，请检查网络。' });
    } finally {
      setDisconnectingId(null);
    }
  };

  const targetOptions = [
    ...(devices.length > 1
      ? [{ value: '__all__', label: `全部在线设备 (${devices.length} 台同步)` }]
      : []),
    ...devices
      .filter((d): d is BridgeDeviceItem & { client_id: string } => Boolean(d.client_id))
      .map((d) => ({
        value: d.client_id,
        label: `${d.device_name || d.client_id} (${formatPlatform(d.host_platform)})`,
      })),
  ];

  const effectiveTargetValue =
    selectedTarget === '__all__' && devices.length > 1
      ? '__all__'
      : devices.some((d) => d.client_id === selectedTarget)
        ? selectedTarget
        : devices[0]?.client_id || '';

  return (
    <section
      className="rwb-sp-bridge-bar"
      data-local-bridge-bar=""
      data-bridge-connected={connected ? 'true' : 'false'}
      aria-label="本机数据桥状态"
    >
      <div className="rwb-sp-bridge-head">
        <div className="rwb-sp-bridge-meta">
          <ShellIcon name="network" className="rwb-sp-bridge-icon" />
          <span className="rwb-sp-bridge-title">本机数据桥</span>
          <Badge tone={connected ? 'success' : required ? 'warning' : 'neutral'}>
            {connected ? `已在线 · ${devices.length} 台设备` : required ? '未连接' : '未连接（可选）'}
          </Badge>
          {bridge?.update_available ? (
            <Badge tone="warning">可升级至 v{bridge.latest_version}</Badge>
          ) : null}
        </div>
        <div className="rwb-sp-bridge-actions">
          {connected && bridge?.update_available ? (
            <Button
              variant="secondary"
              size="sm"
              pending={updatingId !== null}
              onClick={() => void handleSelfUpdate(null, devices.length > 1)}
              data-bridge-self-update=""
            >
              {devices.length > 1 ? '全部更新' : '一键更新'}
            </Button>
          ) : null}
          {connected && devices.length > 1 && onSelectTarget ? (
            <div className="rwb-sp-bridge-device-select">
              <Select
                aria-label="目标设备"
                value={effectiveTargetValue}
                onChange={(event) => onSelectTarget(event.target.value)}
              >
                {targetOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </Select>
            </div>
          ) : connected && devices.length === 1 ? (
            <span
              className="rwb-sp-bridge-device-label rwb-ellipsis"
              data-tooltip={`${devices[0].device_name || devices[0].client_id} · ${formatPlatform(devices[0].host_platform)}`}
            >
              {devices[0].device_name || devices[0].client_id}
            </span>
          ) : null}
          {connected ? (
            <>
              <Button
                variant="ghost"
                size="sm"
                pending={diagnosingId !== null}
                onClick={() => void handleDiagnose()}
                data-bridge-diagnose=""
              >
                测源
              </Button>
              <Button
                variant="ghost"
                size="sm"
                pending={clearingId !== null}
                onClick={() => void handleClearCache()}
                data-bridge-clear-cache=""
              >
                清缓存
              </Button>
            </>
          ) : null}
          <a
            href={bundleHref}
            className="rwb-button is-ghost is-sm"
            download="rwb-local-data-bridge.zip"
            data-bridge-download=""
          >
            下载
          </a>
          <Button
            variant="secondary"
            size="sm"
            pressed={setupOpen}
            onClick={() => setSetupOpen(!setupOpen)}
            data-bridge-setup-toggle=""
          >
            {setupOpen ? '收起' : '接入'}
          </Button>
          <RefreshButton loading={loading} onClick={triggerRefresh} aria-label="刷新本机桥接状态" />
        </div>
      </div>

      <p className="rwb-sp-bridge-subcopy">
        {required
          ? connected
            ? '所有商业数据源账号/密钥仅保存于你的电脑本地（~/.rwb/connections/，兼容 ~/.rwb-bridge），绝不落地服务器；公开源亦经你的本机执行。'
            : '请先在本机安装启动 rwb 客户端：所有商业源凭据与缓存仅存于你的电脑硬盘，离线时可浏览目录但不可保存或测源。'
          : '管理员默认使用本机主实例凭据；也可按需接入办公机数据桥以复用远程 Wind/天软终端。'}
      </p>

      {feedback ? (
        <p className={`rwb-sp-bridge-feedback is-${feedback.tone}`} role={feedback.tone === 'danger' ? 'alert' : 'status'}>
          {feedback.text}
        </p>
      ) : null}

      {setupOpen ? (
        <div className="rwb-sp-bridge-drawer" data-bridge-setup-drawer="">
          <div className="rwb-sp-bridge-drawer-row">
            <SegmentedControl
              label="本机系统"
              hideLegend
              value={osTab}
              options={[
                { value: 'macos', label: 'macOS' },
                { value: 'windows', label: 'Windows' },
              ]}
              onChange={(val) => setOsTab(val as 'macos' | 'windows')}
            />
            <input
              type="text"
              className="rwb-sp-input rwb-sp-bridge-input"
              value={deviceNameInput}
              onChange={(e) => setDeviceNameInput(e.target.value)}
              placeholder="设备备注名（可选，如 办公机）"
              aria-label="设备备注名"
              maxLength={48}
            />
            <input
              type="text"
              className="rwb-sp-input rwb-sp-bridge-input"
              value={installDirInput}
              onChange={(e) => setInstallDirInput(e.target.value)}
              placeholder={osTab === 'windows' ? '安装目录（可选，如 D:\\rwb）' : '安装目录（可选，默认 ~/.rwb）'}
              aria-label="自定义安装目录"
              maxLength={120}
              data-bridge-install-dir=""
            />
            <Select
              aria-label="设备角色"
              value={deviceRoleInput}
              onChange={(event) =>
                setDeviceRoleInput(event.target.value as 'primary' | 'data' | 'compute')
              }
            >
              <option value="data">数据源节点</option>
              <option value="primary">主力设备</option>
              <option value="compute">计算节点</option>
            </Select>
            <Button
              variant="primary"
              size="sm"
              pending={generatingCmd}
              disabled={!mcpEnabled || !publicOrigin}
              onClick={() => void handleGenerateCmd()}
              data-bridge-generate-cmd=""
            >
              一键命令
            </Button>
          </div>

          {installCmd ? (
            <div className="rwb-sp-bridge-cmd">
              <CopyableCode value={installCmd} label="复制接入命令" />
              <p className="rwb-sp-bridge-hint">
                安装完成后可直接在终端使用统一命令：rwb status / rwb update / rwb doctor / rwb config / rwb uninstall。
              </p>
            </div>
          ) : null}

          {devices.length > 0 ? (
            <div className="rwb-sp-bridge-devices">
              {devices.map((dev) => {
                const freeGb = formatDiskGb(dev.disk_free_bytes);
                return (
                  <div key={dev.client_id} className="rwb-sp-bridge-device-row">
                    <div className="rwb-sp-bridge-device-info">
                      <span className="rwb-sp-row-title rwb-ellipsis" data-tooltip={dev.device_name || dev.client_id}>
                        {dev.device_name || dev.client_id}
                      </span>
                      <span className="rwb-sp-row-desc">
                        {formatPlatform(dev.host_platform)} · v{dev.client_version || '--'} · 缓存{' '}
                        {formatCacheMb(dev.cache_stats?.bytes)} · 就绪源 {dev.sources?.length || 0}
                        {freeGb ? ` · 安装盘剩余 ${freeGb}` : ''}
                      </span>
                    </div>
                    <div className="rwb-sp-bridge-device-ops">
                      {dev.update_available ? (
                        <Button
                          variant="secondary"
                          size="sm"
                          pending={updatingId === dev.client_id || updatingId === '__all__'}
                          onClick={() => void handleSelfUpdate(dev.client_id, false)}
                        >
                          更新
                        </Button>
                      ) : null}
                      <Button
                        variant="ghost"
                        size="sm"
                        pending={diagnosingId === dev.client_id}
                        onClick={() => void handleDiagnose(dev.client_id)}
                      >
                        测源
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        pending={clearingId === dev.client_id}
                        onClick={() => void handleClearCache(dev.client_id)}
                      >
                        清缓存
                      </Button>
                      <Button
                        variant="danger"
                        size="sm"
                        pending={disconnectingId === dev.client_id}
                        onClick={() => {
                          if (dev.client_id) void handleDisconnect(dev.client_id);
                        }}
                      >
                        断开
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : null}

          {connected ? (
            <div className="rwb-sp-bridge-prefs" data-bridge-preferences="">
              <div className="rwb-sp-bridge-prefs-head">
                <span className="rwb-sp-row-title">本机空间设置（直写本机，不占服务端 500 MB 配额）</span>
                <Button
                  variant="ghost"
                  size="sm"
                  pending={prefsLoading}
                  onClick={() => void handleLoadPreferences()}
                  data-bridge-prefs-load=""
                >
                  读取本机配置
                </Button>
              </div>
              <p className="rwb-sp-bridge-hint">
                {prefsHomeDir ? `当前安装目录：${prefsHomeDir} · ` : ''}
                行情缓存与只读研报目录均存放于你自己的电脑硬盘，互不影响 Mac mini 服务端个人空间配额。
              </p>
              <div className="rwb-sp-bridge-prefs-fields">
                <input
                  type="number"
                  min={64}
                  max={102400}
                  className="rwb-sp-input rwb-sp-bridge-input rwb-sp-bridge-prefs-num"
                  value={cacheMaxMbInput}
                  onChange={(e) => setCacheMaxMbInput(e.target.value)}
                  placeholder="缓存上限 MB"
                  aria-label="本机缓存上限（MB）"
                  data-bridge-cache-max-mb=""
                />
                <input
                  type="text"
                  className="rwb-sp-input rwb-sp-bridge-input"
                  value={reportsDirInput}
                  onChange={(e) => setReportsDirInput(e.target.value)}
                  placeholder="本机只读研报目录（可选，如 D:\\ResearchReports 或 ~/Documents/Reports）"
                  aria-label="本机只读研报目录"
                  maxLength={512}
                  data-bridge-reports-dir=""
                />
                <Button
                  variant="secondary"
                  size="sm"
                  pending={prefsSaving}
                  onClick={() => void handleSavePreferences()}
                  data-bridge-prefs-save=""
                >
                  保存至本机
                </Button>
              </div>
            </div>
          ) : null}

          {diagnosis?.diagnostics ? (
            <div className="rwb-sp-bridge-diag" data-bridge-diagnostics="">
              {Object.entries(diagnosis.diagnostics).map(([key, item]) => (
                <div key={key} className="rwb-sp-bridge-diag-row">
                  <span className="rwb-sp-bridge-diag-name">{key}</span>
                  <Badge tone={item.ready ? 'success' : 'warning'}>{item.ready ? '就绪' : '待配置'}</Badge>
                  <span className="rwb-sp-row-desc rwb-ellipsis" data-tooltip={item.detail || item.code || ''}>
                    {item.detail || item.code || '--'}
                  </span>
                </div>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
