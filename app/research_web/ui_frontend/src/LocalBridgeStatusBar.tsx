import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Badge,
  Button,
  CopyableCode,
  GlassModal,
  notifyToast,
  RefreshButton,
  SegmentedControl,
  TightSelect,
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
  type BridgeStatusData,
} from './AccountHistoryWorkspace';

function showBridgeToast(
  message: string,
  tone: 'success' | 'info' | 'warning' | 'error' = 'info',
): void {
  notifyToast(message, { tone, dedupeKey: 'rwb-local-bridge' });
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

const BRIDGE_ERROR_MESSAGES: Record<string, string> = {
  local_data_bridge_timeout: '本机客户端响应超时，请稍后点击刷新确认最新状态。',
  local_data_bridge_offline: '本机连接已离线，请确认电脑端客户端正在运行。',
  bridge_device_offline: '本机连接已离线，请确认电脑端客户端正在运行。',
  local_data_bridge_busy: '本机客户端正在处理其他任务，请稍后重试。',
  bridge_upgrade_required: '当前电脑客户端版本较旧，请先更新至最新版后再操作。',
  invalid_reports_dir: '所选研报目录不可用，请确认文件夹存在且非快捷方式。',
  gui_picker_unavailable: '当前电脑环境不支持弹窗选择文件夹，请手动输入目录路径。',
  invalid_bridge_preferences: '本地存储配置参数无效，请检查后重试。',
};

function formatBridgeError(
  err: { code?: string; message?: string } | undefined | null,
  fallback: string,
): string {
  const code = (err?.code || '').trim();
  if (code && BRIDGE_ERROR_MESSAGES[code]) return BRIDGE_ERROR_MESSAGES[code];
  const rawMessage = (err?.message || '').trim();
  if (rawMessage && BRIDGE_ERROR_MESSAGES[rawMessage]) return BRIDGE_ERROR_MESSAGES[rawMessage];
  if (rawMessage && !/^[a-z0-9_]+$/i.test(rawMessage)) return rawMessage;
  return fallback;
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
  const [addDeviceOpen, setAddDeviceOpen] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [advancedSettled, setAdvancedSettled] = useState(false);
  const [guideOpen, setGuideOpen] = useState(false);
  const [osTab, setOsTab] = useState<'macos' | 'windows'>(() => detectClientOs());
  const [deviceNameInput, setDeviceNameInput] = useState('');
  const [installDirPreset, setInstallDirPreset] = useState<string>('auto');
  const [customInstallDir, setCustomInstallDir] = useState('');
  const [generatingCmd, setGeneratingCmd] = useState(false);
  const [installCmd, setInstallCmd] = useState<string | null>(null);
  const [cmdCopied, setCmdCopied] = useState(false);
  const [showCmdPreview, setShowCmdPreview] = useState(false);
  const [clearingId, setClearingId] = useState<string | null>(null);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [disconnectingId, setDisconnectingId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ tone: Tone; text: string } | null>(null);
  const [modalFeedback, setModalFeedback] = useState<{ tone: Tone; text: string } | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const guideBackBtnRef = useRef<HTMLButtonElement | null>(null);
  const guideInfoBtnRef = useRef<HTMLButtonElement | null>(null);
  const prevGuideOpenRef = useRef(false);

  const managedExternally = externalBridge !== undefined;
  const bridge = managedExternally ? externalBridge : internalBridge;
  const loading = managedExternally ? externalLoading : internalLoading;
  const setupOpen = controlledSetupOpen !== undefined ? controlledSetupOpen : internalSetupOpen;
  const setSetupOpen = useCallback(
    (next: boolean) => {
      if (!next) {
        setInstallCmd(null);
        setCmdCopied(false);
        setShowCmdPreview(false);
        setAddDeviceOpen(false);
        setAdvancedOpen(false);
        setGuideOpen(false);
        setModalFeedback(null);
      }
      if (onSetupOpenChange) onSetupOpenChange(next);
      else setInternalSetupOpen(next);
    },
    [onSetupOpenChange],
  );

  useEffect(() => {
    if (!setupOpen) {
      setInstallCmd(null);
      setCmdCopied(false);
      setShowCmdPreview(false);
      setAddDeviceOpen(false);
      setAdvancedOpen(false);
      setAdvancedSettled(false);
      setGuideOpen(false);
      setModalFeedback(null);
    }
  }, [setupOpen]);

  useEffect(() => {
    if (!advancedOpen) {
      setAdvancedSettled(false);
      return;
    }
    const timer = globalThis.setTimeout(() => setAdvancedSettled(true), 220);
    return () => globalThis.clearTimeout(timer);
  }, [advancedOpen]);

  useEffect(() => {
    if (!setupOpen || prevGuideOpenRef.current === guideOpen) {
      prevGuideOpenRef.current = guideOpen;
      return;
    }
    prevGuideOpenRef.current = guideOpen;
    const raf = globalThis.requestAnimationFrame?.(() => {
      if (guideOpen) guideBackBtnRef.current?.focus();
      else guideInfoBtnRef.current?.focus();
    });
    return () => {
      if (typeof raf === 'number') globalThis.cancelAnimationFrame?.(raf);
    };
  }, [guideOpen, setupOpen]);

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
      // Single-user mode without multiuser gateway quietly hides status errors.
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
    setInstallDirPreset('auto');
    setCustomInstallDir('');
  }, [osTab]);

  useEffect(() => {
    setInstallCmd(null);
    setCmdCopied(false);
    setShowCmdPreview(false);
  }, [osTab, deviceNameInput, installDirPreset, customInstallDir]);

  const triggerRefresh = useCallback(() => {
    if (onRefresh) onRefresh();
    else void loadSelfStatus();
  }, [onRefresh, loadSelfStatus]);

  useEffect(() => {
    if (connected && !bridge?.update_available) {
      setFeedback((prev) => (prev && prev.tone !== 'success' ? null : prev));
    }
  }, [connected, bridge?.update_available]);

  const handleGenerateCmd = async () => {
    if (!mcpEnabled || !publicOrigin || generatingCmd) return;
    if (installCmd) {
      let copied = false;
      try {
        if (navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(installCmd);
          copied = true;
        }
      } catch {
        copied = false;
      }
      setCmdCopied(copied);
      if (!copied) {
        setShowCmdPreview(true);
        setModalFeedback({ tone: 'warning', text: '未能自动写入剪贴板，请点击下方命令框手动复制。' });
      } else {
        setModalFeedback(null);
      }
      showBridgeToast(
        copied
          ? `已复制安装命令，请打开「${osTab === 'windows' ? 'PowerShell' : '终端'}」粘贴并回车。`
          : '未能自动写入剪贴板，请手动复制下方命令。',
        copied ? 'success' : 'warning',
      );
      return;
    }
    setGeneratingCmd(true);
    setModalFeedback(null);
    try {
      const label = deviceNameInput.trim()
        ? `本机连接-${deviceNameInput.trim()}`
        : `本机连接 (${osTab === 'windows' ? 'Windows' : 'macOS'})`;
      const res = await fetch(withBase('/api/server/me/mcp-tokens'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ label, ttl_days: null }),
      });
      const data = (await res.json().catch(() => ({}))) as {
        token?: string;
        error?: { code?: string; message?: string };
      };
      if (!res.ok || !data.token) {
        setModalFeedback({
          tone: 'danger',
          text: formatBridgeError(data.error, '生成安装命令失败，请稍后重试。'),
        });
        return;
      }
      const effectiveInstallDir =
        installDirPreset === 'auto'
          ? ''
          : installDirPreset === 'pick'
            ? '__PICK__'
            : installDirPreset === 'custom'
              ? customInstallDir.trim()
              : installDirPreset;
      const cmd = buildOneLineInstallCommand(
        osTab,
        publicOrigin,
        data.token,
        deviceNameInput,
        'primary',
        effectiveInstallDir,
      );
      setInstallCmd(cmd);
      let copied = false;
      try {
        if (navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(cmd);
          copied = true;
        }
      } catch {
        copied = false;
      }
      setCmdCopied(copied);
      if (!copied) {
        setShowCmdPreview(true);
        setModalFeedback({ tone: 'warning', text: '未能自动写入剪贴板，请点击下方命令框手动复制。' });
      } else {
        setModalFeedback(null);
      }
      showBridgeToast(
        copied
          ? `已复制安装命令，请打开「${osTab === 'windows' ? 'PowerShell' : '终端'}」粘贴并回车。`
          : '未能自动写入剪贴板，请手动复制下方命令。',
        copied ? 'success' : 'warning',
      );
    } catch {
      setModalFeedback({ tone: 'danger', text: '网络异常，生成安装命令失败。' });
    } finally {
      setGeneratingCmd(false);
    }
  };

  const handleClearCache = async (targetCid?: string | null) => {
    if (!connected || clearingId !== null) return;
    const cid = targetCid || activeClientId;
    setClearingId(cid || '__default__');
    setModalFeedback(null);
    try {
      const res = await fetch(withBase('/api/server/data-bridge/clear-cache'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(cid ? { client_id: cid } : {}),
      });
      const data = (await res.json().catch(() => ({}))) as {
        cleared?: number;
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        setModalFeedback({
          tone: 'danger',
          text: formatBridgeError(data.error, '清理缓存失败。'),
        });
        return;
      }
      triggerRefresh();
      const msg = `已清理本地缓存（共清除 ${data.cleared ?? 0} 条）。`;
      setModalFeedback({ tone: 'success', text: msg });
      showBridgeToast(msg, 'success');
    } catch {
      setModalFeedback({ tone: 'danger', text: '清理缓存失败，请检查网络连接。' });
    } finally {
      setClearingId(null);
    }
  };

  const handleSelfUpdate = async (targetCid?: string | null, allDevices = false) => {
    if (!connected || updatingId !== null) return;
    const cid = allDevices ? null : targetCid || activeClientId;
    setUpdatingId(allDevices ? '__all__' : cid || '__default__');
    setFeedback(null);
    setModalFeedback(null);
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
        if (data.error?.code === 'bridge_upgrade_required') {
          setSetupOpen(true);
          setAddDeviceOpen(true);
          setModalFeedback({
            tone: 'warning',
            text: '当前电脑运行的是旧版客户端，请先复制下方安装命令运行一次完成升级，之后即可一键自动更新。',
          });
          return;
        }
        const isTimeout =
          res.status === 504 ||
          data.error?.code === 'local_data_bridge_timeout' ||
          data.error?.message === 'local_data_bridge_timeout';
        if (isTimeout) {
          const msg = '更新指令已下发，电脑正在安装依赖并重启客户端，请稍候点击刷新确认版本。';
          triggerRefresh();
          if (setupOpen) setModalFeedback({ tone: 'warning', text: msg });
          else setFeedback({ tone: 'warning', text: msg });
          showBridgeToast(msg, 'warning');
          return;
        }
        const errMsg = formatBridgeError(data.error, '触发客户端更新失败。');
        if (setupOpen) setModalFeedback({ tone: 'danger', text: errMsg });
        else setFeedback({ tone: 'danger', text: errMsg });
        return;
      }
      const syncedCount = data.synced_devices?.length ?? 1;
      const failedCount = data.failed_devices?.length ?? 0;
      const msg =
        failedCount > 0
          ? `已触发 ${syncedCount} 台电脑升级（${failedCount} 台失败），客户端重启后自动重连。`
          : `已向 ${syncedCount} 台电脑下发安全更新，完成后将自动重连。`;
      triggerRefresh();
      if (setupOpen) setModalFeedback({ tone: 'success', text: msg });
      else setFeedback({ tone: 'success', text: msg });
      showBridgeToast(msg, 'success');
    } catch {
      const errMsg = '触发更新失败，请检查网络连接。';
      if (setupOpen) setModalFeedback({ tone: 'danger', text: errMsg });
      else setFeedback({ tone: 'danger', text: errMsg });
    } finally {
      setUpdatingId(null);
    }
  };

  const handleDisconnect = async (targetCid: string) => {
    if (!connected || disconnectingId !== null) return;
    setDisconnectingId(targetCid);
    setModalFeedback(null);
    try {
      const res = await fetch(withBase('/api/server/data-bridge/disconnect'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ client_id: targetCid }),
      });
      if (!res.ok) {
        setModalFeedback({ tone: 'danger', text: '断开连接失败。' });
        return;
      }
      triggerRefresh();
      const msg = '已断开该电脑连接。';
      setModalFeedback({ tone: 'success', text: msg });
      showBridgeToast(msg, 'info');
    } catch {
      setModalFeedback({ tone: 'danger', text: '断开连接失败，请检查网络。' });
    } finally {
      setDisconnectingId(null);
    }
  };

  const targetOptions = [
    ...(devices.length > 1
      ? [{ value: '__all__', label: `全部电脑（${devices.length} 台同步）` }]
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

  const installDirOptions: ReadonlyArray<readonly [string, string]> =
    osTab === 'windows'
      ? [
          ['auto', '自动选择（推荐）'],
          ['pick', '安装时在电脑上弹窗选择…'],
          ['D:\\rwb', 'D:\\rwb'],
          ['custom', '自定义路径…'],
        ]
      : [
          ['auto', '默认目录（~/.rwb，推荐）'],
          ['pick', '安装时在电脑上弹窗选择…'],
          ['custom', '自定义路径…'],
        ];

  const primaryDeviceName = devices[0]?.device_name || devices[0]?.client_id || '';
  const showInstallSection = !connected || addDeviceOpen;

  return (
    <>
      <section
        className="rwb-sp-bridge-bar"
        data-local-bridge-bar=""
        data-bridge-connected={connected ? 'true' : 'false'}
        aria-label="本机连接状态"
      >
        <div className="rwb-sp-bridge-head">
          <div className="rwb-sp-bridge-meta">
            <ShellIcon name="network" className="rwb-sp-bridge-icon" />
            <span className="rwb-sp-bridge-title">本机连接</span>
            <Badge tone={connected ? 'success' : required ? 'warning' : 'neutral'}>
              {connected
                ? devices.length === 1 && primaryDeviceName
                  ? `已连接 · ${primaryDeviceName}`
                  : `已连接 · ${devices.length} 台电脑`
                : required
                  ? '未连接'
                  : '未连接（可选）'}
            </Badge>
            {connected && bridge?.update_available ? (
              <Badge tone="warning">有新版本</Badge>
            ) : null}
          </div>
          <div className="rwb-sp-bridge-actions">
            {connected && bridge?.update_available ? (
              <Button
                variant="primary"
                size="sm"
                pending={updatingId !== null}
                onClick={() => void handleSelfUpdate(null, devices.length > 1)}
                data-bridge-self-update=""
              >
                {devices.length > 1 ? '全部更新' : '更新'}
              </Button>
            ) : null}
            {connected && devices.length > 1 && onSelectTarget ? (
              <div className="rwb-sp-bridge-device-select">
                <TightSelect
                  label="目标电脑"
                  className="rwb-sp-bridge-target-select"
                  value={effectiveTargetValue}
                  options={targetOptions.map((opt) => [opt.value, opt.label] as const)}
                  onChange={(val) => onSelectTarget(val)}
                />
              </div>
            ) : null}
            <Button
              variant={connected ? 'ghost' : 'primary'}
              size="sm"
              onClick={() => setSetupOpen(true)}
              data-bridge-toggle-setup=""
            >
              {connected ? '管理本机' : '连接我的电脑'}
            </Button>
            <RefreshButton
              size="sm"
              loading={loading}
              onClick={() => {
                setFeedback(null);
                triggerRefresh();
              }}
              label="刷新"
              aria-label="刷新本机连接状态"
            />
          </div>
        </div>

        <p className="rwb-sp-bridge-subcopy">
          {required
            ? connected
              ? '商业数据源账号与行情缓存仅保存在你自己的电脑中，绝不上传服务器。'
              : '连接你的电脑后，即可使用本机 Wind 与个人商业数据源，账号仅保存在你本机。'
            : '管理员默认使用主服务器凭据；如需复用办公机 Wind 或天软，可按需连接。'}
        </p>

        {feedback ? (
          <p
            className={`rwb-sp-bridge-feedback is-${feedback.tone}`}
            role={feedback.tone === 'danger' ? 'alert' : 'status'}
          >
            {feedback.text}
          </p>
        ) : null}
      </section>

      <GlassModal
        open={setupOpen}
        onClose={() => setSetupOpen(false)}
        title={
          guideOpen ? (
            <span className="rwb-sp-bridge-modal-title">
              <button
                ref={guideBackBtnRef}
                type="button"
                className="rwb-sp-bridge-title-info"
                aria-label="返回连接"
                data-tooltip="返回连接"
                onClick={() => setGuideOpen(false)}
                data-bridge-guide-back=""
              >
                <ShellIcon name="chevronLeft" className="rwb-sp-bridge-info-icon" />
              </button>
              <span>安装说明</span>
            </span>
          ) : (
            <span className="rwb-sp-bridge-modal-title">
              <span>{connected ? '管理本机连接' : '连接我的电脑'}</span>
              {showInstallSection ? (
                <button
                  ref={guideInfoBtnRef}
                  type="button"
                  className="rwb-sp-bridge-title-info"
                  aria-label="安装说明"
                  data-tooltip="安装说明"
                  onClick={() => setGuideOpen(true)}
                  data-bridge-install-guide-toggle=""
                >
                  <ShellIcon name="info" className="rwb-sp-bridge-info-icon" />
                </button>
              ) : null}
            </span>
          )
        }
        size="md"
        returnFocusSelector="[data-bridge-toggle-setup]"
        className="rwb-sp-bridge-modal"
        footer={
          guideOpen ? (
            <div className="rwb-sp-bridge-modal-footer">
              <Button variant="ghost" size="sm" onClick={() => setGuideOpen(false)}>
                返回连接
              </Button>
              <Button variant="primary" size="sm" onClick={() => setGuideOpen(false)}>
                我知道了
              </Button>
            </div>
          ) : !connected ? (
            <div className="rwb-sp-bridge-modal-footer">
              {bundleHref ? (
                <a
                  className="rwb-button"
                  data-variant="ghost"
                  data-size="sm"
                  href={bundleHref}
                  download="rwb-local-data-bridge.zip"
                >
                  下载离线包（免敲命令）
                </a>
              ) : (
                <span />
              )}
              <div className="rwb-sp-bridge-modal-footer-right">
                {installCmd ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setShowCmdPreview((prev) => !prev)}
                  >
                    {showCmdPreview ? '隐藏命令' : '查看命令'}
                  </Button>
                ) : null}
                <Button
                  variant="primary"
                  size="sm"
                  pending={generatingCmd}
                  disabled={!mcpEnabled || !publicOrigin}
                  onClick={() => void handleGenerateCmd()}
                  data-bridge-generate-cmd=""
                >
                  {cmdCopied ? '再次复制' : '复制安装命令'}
                </Button>
              </div>
            </div>
          ) : undefined
        }
      >
        {guideOpen ? (
          <div
            className="rwb-sp-bridge-modal-body rwb-sp-bridge-view-guide"
            data-bridge-install-guide=""
          >
            <div className="rwb-sp-bridge-section-head">
              <span className="rwb-sp-group-title">查看系统步骤</span>
              <SegmentedControl
                label="查看系统步骤"
                hideLegend
                value={osTab}
                options={[
                  { value: 'macos', label: 'macOS' },
                  { value: 'windows', label: 'Windows' },
                ]}
                onChange={(val) => setOsTab(val as 'macos' | 'windows')}
              />
            </div>

            <div className="rwb-sp-bridge-guide">
              <div className="rwb-sp-bridge-guide-item">
                <span className="rwb-sp-row-title">方式一：命令行一键安装（推荐）</span>
                <ol className="rwb-sp-bridge-guide-steps">
                  <li>点击「复制安装命令」</li>
                  <li>
                    {osTab === 'windows'
                      ? '右键桌面左下角开始菜单，打开「PowerShell」'
                      : '按 ⌘+空格 搜索并打开「终端」'}
                  </li>
                  <li>
                    {osTab === 'windows'
                      ? '在窗口内右键粘贴并回车，提示「本地客户端已就绪」后刷新页面即可（支持网页一键更新）'
                      : '按 ⌘+V 粘贴并回车，提示「本地客户端已就绪」后刷新页面即可（支持网页一键更新）'}
                  </li>
                </ol>
              </div>

              <div className="rwb-sp-bridge-guide-item">
                <span className="rwb-sp-row-title">方式二：下载离线包双击启动（免敲命令）</span>
                <ol className="rwb-sp-bridge-guide-steps">
                  <li>点击「下载离线包（免敲命令）」并解压 ZIP</li>
                  <li>
                    {osTab === 'windows'
                      ? '双击 start-windows.bat（已内置你的专属令牌与天软组件；若弹出安全提醒，点「更多信息 → 仍要运行」）'
                      : '右键 start-macos.command 选择「打开」（已内置你的专属令牌与天软组件，无需手动粘贴命令）'}
                  </li>
                </ol>
              </div>

              <p className="rwb-sp-bridge-hint">
                隐私与空间：所有商业数据源账号、行情缓存与本地研报仅保存在你的电脑，绝不上传服务器；连上后可在「知识库与数据仓」配置本机研报目录。
              </p>
            </div>
          </div>
        ) : (
        <div className="rwb-sp-bridge-modal-body rwb-sp-bridge-view-main" data-bridge-setup-drawer="">
          {modalFeedback ? (
            <p
              className={`rwb-sp-bridge-feedback is-${modalFeedback.tone}`}
              role={modalFeedback.tone === 'danger' ? 'alert' : 'status'}
            >
              {modalFeedback.text}
            </p>
          ) : null}

          {connected ? (
            <div className="rwb-sp-bridge-section">
              <div className="rwb-sp-bridge-section-head">
                <span className="rwb-sp-group-title">我的电脑</span>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setAddDeviceOpen((prev) => !prev)}
                >
                  {addDeviceOpen ? '收起添加' : '连接另一台'}
                </Button>
              </div>
              <div className="rwb-sp-bridge-devices">
                {devices.map((dev) => {
                  const freeGb = formatDiskGb(dev.disk_free_bytes);
                  const versionLabel = dev.update_available
                    ? `可更新至 v${bridge?.latest_version || ''}`
                    : dev.client_version
                      ? `v${dev.client_version} · 已是最新`
                      : '已在线';
                  return (
                    <div key={dev.client_id} className="rwb-sp-bridge-device-row">
                      <div className="rwb-sp-bridge-device-info">
                        <span
                          className="rwb-sp-row-title rwb-ellipsis"
                          data-tooltip={dev.device_name || dev.client_id}
                        >
                          {dev.device_name || dev.client_id}
                        </span>
                        <span className="rwb-sp-row-desc">
                          {formatPlatform(dev.host_platform)} · {versionLabel}
                          {freeGb ? ` · 剩余空间 ${freeGb}` : ''} · 缓存 {formatCacheMb(dev.cache_stats?.bytes)}
                        </span>
                      </div>
                      <div className="rwb-sp-bridge-device-ops">
                        {dev.update_available ? (
                          <Button
                            variant="primary"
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
            </div>
          ) : null}

          {showInstallSection ? (
            <div className="rwb-sp-bridge-section">
              <div className="rwb-sp-bridge-section-head">
                <span className={connected ? 'rwb-sp-group-title' : 'rwb-sp-row-title'}>
                  {connected ? '连接另一台电脑' : '电脑系统'}
                </span>
                <SegmentedControl
                  label="电脑系统"
                  hideLegend
                  value={osTab}
                  options={[
                    { value: 'macos', label: 'macOS' },
                    { value: 'windows', label: 'Windows' },
                  ]}
                  onChange={(val) => setOsTab(val as 'macos' | 'windows')}
                />
              </div>

              <div className="rwb-sp-bridge-advanced-wrap">
                <button
                  type="button"
                  className="rwb-sp-bridge-disclosure"
                  aria-expanded={advancedOpen}
                  onClick={() => setAdvancedOpen((prev) => !prev)}
                >
                  <ShellIcon
                    name="chevronRight"
                    className={`rwb-sp-bridge-disclosure-icon${advancedOpen ? ' is-open' : ''}`}
                  />
                  <span>自定义名称与目录（可选）</span>
                </button>

                <div
                  className={`rwb-sp-bridge-collapse${advancedOpen ? ' is-open' : ''}${advancedSettled ? ' is-settled' : ''}`}
                  aria-hidden={!advancedOpen}
                  inert={!advancedOpen ? true : undefined}
                >
                  <div className="rwb-sp-bridge-collapse-inner">
                    <div className="rwb-sp-bridge-advanced">
                      <div className="rwb-sp-bridge-field-row">
                        <div className="rwb-sp-bridge-field-copy">
                          <span className="rwb-sp-row-title">电脑名称</span>
                          <span className="rwb-sp-row-desc">多台电脑时方便区分，可留空</span>
                        </div>
                        <input
                          type="text"
                          className="rwb-sp-bridge-input rwb-sp-bridge-field-control"
                          value={deviceNameInput}
                          onChange={(e) => setDeviceNameInput(e.target.value)}
                          placeholder="例如：办公机"
                          aria-label="电脑名称"
                          maxLength={48}
                        />
                      </div>
                      <div className="rwb-sp-bridge-field-row">
                        <div className="rwb-sp-bridge-field-copy">
                          <span className="rwb-sp-row-title">安装目录</span>
                          <span className="rwb-sp-row-desc">
                            {installDirPreset === 'pick'
                              ? '执行安装命令时在你的电脑弹出文件夹选择窗'
                              : osTab === 'windows'
                                ? '自动选择会在 C 盘空间不足时推荐 D:\\rwb'
                                : '默认安装于 ~/.rwb，也可选择其他目录'}
                          </span>
                        </div>
                        <div className="rwb-sp-bridge-field-control" data-bridge-install-dir-select="">
                          <TightSelect
                            label="安装目录"
                            className="rwb-sp-bridge-dir-select"
                            value={installDirPreset}
                            options={installDirOptions}
                            onChange={(val) => setInstallDirPreset(val)}
                          />
                        </div>
                      </div>
                      {installDirPreset === 'custom' ? (
                        <div className="rwb-sp-bridge-field-row rwb-sp-bridge-row-enter">
                          <div className="rwb-sp-bridge-field-copy">
                            <span className="rwb-sp-row-title">自定义路径</span>
                            <span className="rwb-sp-row-desc">输入完整文件夹路径</span>
                          </div>
                          <input
                            type="text"
                            className="rwb-sp-bridge-input rwb-sp-bridge-field-control"
                            value={customInstallDir}
                            onChange={(e) => setCustomInstallDir(e.target.value)}
                            placeholder={osTab === 'windows' ? '如 D:\\rwb' : '如 ~/rwb'}
                            aria-label="自定义安装目录"
                            maxLength={120}
                            data-bridge-install-dir=""
                          />
                        </div>
                      ) : null}
                    </div>
                  </div>
                </div>
              </div>

              <p className="rwb-sp-bridge-hint">
                两种方式任选其一：推荐「复制安装命令」到
                {osTab === 'windows' ? ' PowerShell ' : ' 终端 '}
                粘贴回车；不便用终端可「下载离线包」解压双击。
              </p>

              {installCmd && showCmdPreview ? (
                <div className="rwb-sp-bridge-cmd">
                  <CopyableCode value={installCmd} label="复制安装命令" />
                </div>
              ) : null}

              {connected ? (
                <div className="rwb-sp-bridge-modal-footer">
                  {bundleHref ? (
                    <a
                      className="rwb-button"
                      data-variant="ghost"
                      data-size="sm"
                      href={bundleHref}
                      download="rwb-local-data-bridge.zip"
                    >
                      下载离线包（免敲命令）
                    </a>
                  ) : (
                    <span />
                  )}
                  <div className="rwb-sp-bridge-modal-footer-right">
                    {installCmd ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setShowCmdPreview((prev) => !prev)}
                      >
                        {showCmdPreview ? '隐藏命令' : '查看命令'}
                      </Button>
                    ) : null}
                    <Button
                      variant="primary"
                      size="sm"
                      pending={generatingCmd}
                      disabled={!mcpEnabled || !publicOrigin}
                      onClick={() => void handleGenerateCmd()}
                      data-bridge-generate-cmd=""
                    >
                      {cmdCopied ? '再次复制' : '复制安装命令'}
                    </Button>
                  </div>
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
        )}
      </GlassModal>
    </>
  );
}

export function LocalBridgeReportsDirCard() {
  const [bridge, setBridge] = useState<BridgeStatusData | null>(null);
  const [loading, setLoading] = useState(true);
  const [reportsDirInput, setReportsDirInput] = useState('');
  const [saving, setSaving] = useState(false);
  const [picking, setPicking] = useState(false);
  const [notice, setNotice] = useState<{ tone: Tone; text: string } | null>(null);
  const loadedClientRef = useRef<string | null>(null);

  const loadStatus = useCallback(async () => {
    if (typeof fetch !== 'function') {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const res = await fetch(withBase('/api/server/data-bridge/status'), {
        credentials: 'same-origin',
        cache: 'no-store',
      });
      if (res.ok) {
        setBridge((await res.json()) as BridgeStatusData);
      } else {
        setBridge(null);
      }
    } catch {
      setBridge(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  const devices = resolveBridgeDevices(bridge);
  const connected = Boolean(bridge?.connected) && devices.length > 0;
  const activeDevice = devices[0] || null;
  const activeClientId = activeDevice?.client_id || null;
  const deviceLabel = activeDevice?.device_name || activeDevice?.client_id || '已连接电脑';

  useEffect(() => {
    if (!connected || !activeClientId || typeof fetch !== 'function') return;
    if (loadedClientRef.current === activeClientId) return;
    loadedClientRef.current = activeClientId;
    void (async () => {
      try {
        const res = await fetch(
          withBase(`/api/server/data-bridge/preferences?client_id=${encodeURIComponent(activeClientId)}`),
          { credentials: 'same-origin', cache: 'no-store' },
        );
        if (!res.ok) return;
        const data = (await res.json().catch(() => ({}))) as BridgePreferencesData;
        if (typeof data.reports_dir === 'string') setReportsDirInput(data.reports_dir);
      } catch {
        // Ignore silent auto-load failures.
      }
    })();
  }, [connected, activeClientId]);

  const handlePick = async () => {
    if (!connected || picking || typeof fetch !== 'function') return;
    setPicking(true);
    setNotice({ tone: 'neutral', text: '请在电脑弹出的系统文件夹窗口中选择研报目录…' });
    try {
      const res = await fetch(withBase('/api/server/data-bridge/pick-directory'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ client_id: activeClientId || undefined, purpose: 'reports_dir' }),
      });
      const data = (await res.json().catch(() => ({}))) as {
        ok?: boolean;
        cancelled?: boolean;
        path?: string;
        message?: string;
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        const msg =
          data.error?.code === 'bridge_upgrade_required'
            ? '当前电脑客户端版本较旧，请先在「数据源」页更新客户端后再弹窗选择，或直接输入路径。'
            : formatBridgeError(data.error, '打开系统文件夹选择窗口失败。');
        setNotice({ tone: 'warning', text: msg });
        return;
      }
      if (data.ok === false) {
        setNotice({
          tone: 'warning',
          text: data.message || '当前环境不支持弹窗选择文件夹，请手动输入目录路径。',
        });
        return;
      }
      if (data.cancelled || !data.path) {
        setNotice(null);
        return;
      }
      setReportsDirInput(data.path);
      setNotice({ tone: 'success', text: '已选定本地研报目录，点击「保存」即可生效。' });
    } catch {
      setNotice({ tone: 'danger', text: '调用本机文件夹选择窗口失败，请检查网络连接。' });
    } finally {
      setPicking(false);
    }
  };

  const handleSave = async () => {
    if (!connected || saving || typeof fetch !== 'function') return;
    setSaving(true);
    setNotice(null);
    try {
      const res = await fetch(withBase('/api/server/data-bridge/preferences'), {
        method: 'PUT',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          client_id: activeClientId || undefined,
          reports_dir: reportsDirInput.trim(),
        }),
      });
      const data = (await res.json().catch(() => ({}))) as BridgePreferencesData & {
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        const msg =
          data.error?.code === 'bridge_upgrade_required'
            ? '当前电脑客户端版本较旧，请先在「数据源」页更新客户端后再修改本机研报目录。'
            : formatBridgeError(data.error, '保存本机研报目录失败。');
        setNotice({ tone: 'danger', text: msg });
        return;
      }
      if (typeof data.reports_dir === 'string') setReportsDirInput(data.reports_dir);
      const msg = reportsDirInput.trim()
        ? '已保存本机研报目录，网页可直接只读检索其中的 PDF 研报。'
        : '已清除本机研报目录。';
      setNotice({ tone: 'success', text: msg });
      showBridgeToast(msg, 'success');
    } catch {
      setNotice({ tone: 'danger', text: '保存本机研报目录失败，请检查网络连接。' });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rwb-sp-group" data-bridge-knowledge-reports="">
      <div className="rwb-sp-group-header">
        <h2 className="rwb-sp-group-title">本机研报目录</h2>
      </div>
      <div className="rwb-sp-card">
        <div className="rwb-sp-bridge-reports-body">
          <div className="rwb-sp-row">
            <div className="rwb-sp-ds-left">
              <span className="rwb-sp-ds-avatar" aria-hidden="true">
                <ShellIcon name="folder" className="rwb-sp-ds-svg-icon" />
              </span>
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">
                  {connected ? `本机研报文件夹 · ${deviceLabel}` : '本机研报文件夹（可选）'}
                </span>
                <span className="rwb-sp-row-desc">
                  {loading
                    ? '正在检查本机连接状态…'
                    : connected
                      ? '只读挂载你电脑中的 PDF / Markdown 研报文件夹，文件不上传服务器，不占 500 MB 配额。'
                      : '在「数据源」连接你的电脑后，可直接只读检索本机研报，不占服务器配额。'}
                </span>
              </div>
            </div>
            {!loading && !connected ? (
              <div className="rwb-sp-row-control">
                <a className="rwb-button" data-variant="ghost" data-size="sm" href="#/settings/data">
                  前往连接电脑
                </a>
              </div>
            ) : null}
          </div>

          {connected ? (
            <div className="rwb-sp-bridge-reports-control" data-bridge-preferences="">
              <div className="rwb-sp-bridge-dir-row">
                <input
                  type="text"
                  className="rwb-sp-bridge-input"
                  value={reportsDirInput}
                  onChange={(e) => setReportsDirInput(e.target.value)}
                  placeholder="如 D:\ResearchReports"
                  aria-label="本机研报目录"
                  maxLength={512}
                  data-bridge-reports-dir=""
                />
                <Button
                  variant="ghost"
                  size="sm"
                  pending={picking}
                  onClick={() => void handlePick()}
                  data-bridge-pick-reports-dir=""
                >
                  选择
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  pending={saving}
                  onClick={() => void handleSave()}
                  data-bridge-prefs-save=""
                >
                  保存
                </Button>
              </div>
              {notice ? (
                <p
                  className={`rwb-sp-bridge-feedback is-${notice.tone}`}
                  role={notice.tone === 'danger' ? 'alert' : 'status'}
                >
                  {notice.text}
                </p>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
