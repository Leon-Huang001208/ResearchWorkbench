import type { Tone } from '../../components';
import type { HarnessClientKind, WorkspaceNoticeTone } from '../../workspace-types';
import type { BridgeDeviceItem, BridgeStatusData } from './types';

export function noticeTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

export function historyStatusTone(status: string): Tone {
  if (['running', 'queued', 'pending', 'busy'].includes(status)) return 'info';
  if (['failed', 'error'].includes(status)) return 'danger';
  if (['waiting_approval', 'awaiting_approval', 'waiting_input'].includes(status)) return 'warning';
  if (status === 'completed') return 'success';
  return 'neutral';
}

export function readBasePath(): string {
  const fromGlobal = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__;
  if (typeof fromGlobal === 'string' && /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(fromGlobal)) {
    return fromGlobal;
  }
  const meta =
    typeof document !== 'undefined' && typeof document.querySelector === 'function'
      ? document.querySelector('meta[name="rwb-base-path"]')?.getAttribute('content') || ''
      : '';
  return /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(meta) ? meta : '';
}

export function withBase(path: string): string {
  const base = readBasePath();
  if (!base || !path.startsWith('/') || path.startsWith('//')) return path;
  if (path === base || path.startsWith(`${base}/`)) return path;
  return `${base}${path}`;
}

export function parseTimestampSec(ts?: number | string | null): number | null {
  if (ts === null || ts === undefined || ts === '') return null;
  if (typeof ts === 'number') {
    if (!Number.isFinite(ts) || ts <= 0) return null;
    return ts > 1e12 ? ts / 1000 : ts;
  }
  const numeric = Number(ts);
  if (Number.isFinite(numeric) && numeric > 0) {
    return numeric > 1e12 ? numeric / 1000 : numeric;
  }
  const parsed = Date.parse(String(ts));
  return Number.isFinite(parsed) && parsed > 0 ? parsed / 1000 : null;
}

export function formatRelativeTime(ts?: number | string | null): string {
  const sec = parseTimestampSec(ts);
  if (sec === null) return '未使用';
  const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - sec));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)} 小时前`;
  if (diffSec < 86400 * 30) return `${Math.floor(diffSec / 86400)} 天前`;
  try {
    const d = new Date(sec * 1000);
    if (Number.isNaN(d.getTime())) return '—';
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${m}-${day}`;
  } catch {
    return '—';
  }
}

export function formatFullTime(ts?: number | string | null): string {
  const sec = parseTimestampSec(ts);
  if (sec === null) return '尚未使用';
  try {
    const d = new Date(sec * 1000);
    return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString();
  } catch {
    return '—';
  }
}

export function formatBridgeBytes(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function detectClientOs(): 'macos' | 'windows' {
  if (typeof navigator === 'undefined') return 'macos';
  const ua = `${navigator.platform || ''} ${navigator.userAgent || ''}`.toLowerCase();
  return ua.includes('win') ? 'windows' : 'macos';
}

export function buildOneLineInstallCommand(
  os: 'macos' | 'windows',
  publicOrigin: string,
  token: string,
  deviceName = '',
  deviceRole: 'primary' | 'data' | 'compute' = 'data',
  installDir = '',
): string {
  const safeName = deviceName.replace(/[^A-Za-z0-9._\u4e00-\u9fa5 -]/g, '').trim().slice(0, 48);
  const safeRole = ['primary', 'data', 'compute'].includes(deviceRole) ? deviceRole : 'data';
  const pickInstallDir = installDir === '__PICK__';
  const safeDir = pickInstallDir
    ? ''
    : installDir.replace(/[\r\n\x00"'`$&|<>%!]/g, '').trim().slice(0, 120);
  if (os === 'windows') {
    const psQuote = (value: string) => `'${value.replace(/'/g, "''")}'`;
    const psParts = [
      `$env:RWB_URL=${psQuote(publicOrigin)}`,
      `$env:RWB_TOKEN=${psQuote(token)}`,
    ];
    if (pickInstallDir) psParts.push(`$env:RWB_HOME_PICK='1'`);
    else if (safeDir) psParts.push(`$env:RWB_HOME=${psQuote(safeDir)}`);
    if (safeName) psParts.push(`$env:RWB_BRIDGE_DEVICE_NAME=${psQuote(safeName)}`);
    if (safeRole !== 'data') psParts.push(`$env:RWB_BRIDGE_DEVICE_ROLE=${psQuote(safeRole)}`);
    const scriptUrl = `${publicOrigin}/api/server/data-bridge/install.ps1`;
    psParts.push(`irm -Headers @{Authorization="Bearer $env:RWB_TOKEN"} ${psQuote(scriptUrl)} | iex`);
    return psParts.join('; ');
  }
  const shQuote = (value: string) => `'${value.replace(/'/g, "'\\''")}'`;
  const shParts = [
    `export RWB_URL=${shQuote(publicOrigin)}`,
    `export RWB_TOKEN=${shQuote(token)}`,
  ];
  if (pickInstallDir) shParts.push(`export RWB_HOME_PICK='1'`);
  else if (safeDir) shParts.push(`export RWB_HOME=${shQuote(safeDir)}`);
  if (safeName) shParts.push(`export RWB_BRIDGE_DEVICE_NAME=${shQuote(safeName)}`);
  if (safeRole !== 'data') shParts.push(`export RWB_BRIDGE_DEVICE_ROLE=${shQuote(safeRole)}`);
  const scriptUrl = `${publicOrigin}/api/server/data-bridge/install.sh`;
  shParts.push(`curl -fsSL -H "Authorization: Bearer $RWB_TOKEN" ${shQuote(scriptUrl)} | bash`);
  return `(${shParts.join('; ')})`;
}

export function formatDeviceRole(role?: string | null): string {
  const low = (role || '').toLowerCase();
  if (low === 'primary') return '主节点';
  if (low === 'compute') return '计算节点';
  return '数据节点';
}

export function formatDeviceType(type?: string | null): string {
  const low = (type || '').toLowerCase();
  if (low === 'mobile') return '手机';
  if (low === 'tablet') return '平板';
  if (low === 'desktop') return '电脑';
  return '终端';
}

export function resolveBridgeDevices(bridge: BridgeStatusData | null): BridgeDeviceItem[] {
  if (!bridge) return [];
  if (Array.isArray(bridge.devices) && bridge.devices.length > 0) {
    return bridge.devices;
  }
  if (bridge.connected && bridge.client_id) {
    return [
      {
        connected: true,
        client_id: bridge.client_id,
        device_name: bridge.device_name || bridge.client_id,
        device_role: bridge.device_role || 'data',
        client_version: bridge.client_version,
        latest_version: bridge.latest_version,
        update_available: bridge.update_available,
        host_platform: bridge.host_platform,
        mode: bridge.mode,
        sources: Array.isArray(bridge.sources) ? bridge.sources : [],
        cache_stats: bridge.cache_stats,
        reports_mounted: bridge.reports_mounted,
        reports_root_name: bridge.reports_root_name,
        last_seen_at: bridge.last_seen_at,
      },
    ];
  }
  return [];
}

export const LOCAL_BRIDGE_SOURCE_CATALOG: ReadonlyArray<{
  id: string;
  name: string;
  hint: string;
}> = [
  { id: 'wind', name: 'Wind 万得', hint: '在本机打开并登录个人 Wind 终端（Windows / macOS）后自动识别' },
  { id: 'tinysoft', name: 'TinySoft 天软', hint: '启动包已内置 cjpy，在本机 ~/.rwb-bridge.env 添加 CJ_KEY 后重启即可' },
  { id: 'akshare', name: 'AKShare 公开行情', hint: '启动包首次运行自动通过国内镜像安装' },
  { id: 'baostock', name: 'BaoStock 历史数据', hint: '启动包首次运行自动通过国内镜像安装' },
  { id: 'eastmoney_fund', name: '东方财富基金', hint: '无需额外依赖，通过你本机网络直连' },
  { id: 'cls', name: '财联社快讯', hint: '无需额外依赖，通过你本机网络直连' },
  { id: 'tushare', name: 'Tushare Pro', hint: '按需在 ~/.rwb-bridge.env 添加 TUSHARE_TOKEN 后启用' },
];

export function formatPlatform(platform?: string | null): string {
  if (!platform) return '';
  const low = platform.toLowerCase();
  if (low === 'windows' || low === 'win32') return 'Windows';
  if (low === 'darwin' || low === 'macos') return 'macOS';
  if (low === 'linux') return 'Linux';
  return platform;
}

export function showToast(
  message: string,
  tone: 'info' | 'success' | 'warning' | 'error' = 'info',
): boolean {
  const api = (
    globalThis as {
      __RWB_TOAST__?: { show?: (msg: string, opts?: { tone?: string }) => void };
    }
  ).__RWB_TOAST__;
  if (api && typeof api.show === 'function') {
    api.show(message, { tone });
    return true;
  }
  return false;
}

export function formatCompactRelative(ts?: number | string | null): string {
  const sec = parseTimestampSec(ts);
  if (sec === null) return '';
  const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - sec));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m 前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h 前`;
  return `${Math.floor(diffSec / 86400)}d 前`;
}

export function buildHarnessSnippet(
  client: HarnessClientKind,
  endpointUrl: string,
  token: string,
): string {
  const resolvedUrl = endpointUrl || '/mcp/harness';
  const resolvedToken = token || '<YOUR_RWB_MCP_TOKEN>';
  if (client === 'codex') {
    return `codex mcp add rwb --url ${resolvedUrl} --bearer-token ${resolvedToken}`;
  }
  if (client === 'cursor') {
    return JSON.stringify(
      {
        mcpServers: {
          rwb: {
            url: resolvedUrl,
            headers: {
              Authorization: `Bearer ${resolvedToken}`,
            },
          },
        },
      },
      null,
      2,
    );
  }
  return `claude mcp add --transport http rwb ${resolvedUrl} --header "Authorization: Bearer ${resolvedToken}"`;
}
