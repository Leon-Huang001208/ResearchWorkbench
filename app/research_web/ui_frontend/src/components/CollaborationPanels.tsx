import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  Tabs,
  notifyToast,
} from '../components';
import { ShellIcon } from '../icons';
import { showUndoToast } from './UndoToastHost';
import '../styles/wave5-collab-ux.css';

/* ============================================================================
 * 1. RoleBadge (Owner / Editor / Viewer)
 * ============================================================================ */

export type CanonicalWorkspaceRole = 'owner' | 'editor' | 'viewer';

const ROLE_META: Record<
  CanonicalWorkspaceRole,
  { label: string; icon: string; tooltip: string }
> = {
  owner: {
    label: 'Owner',
    icon: 'shield',
    tooltip: '所有者：具备成员管理、删除、恢复与交接权限',
  },
  editor: {
    label: 'Editor',
    icon: 'edit',
    tooltip: '协作者：可编辑内容、发表评论与执行研究任务',
  },
  viewer: {
    label: 'Viewer',
    icon: 'eye',
    tooltip: '只读成员：仅可查看与导出，不可修改工作区状态',
  },
};

export function normalizeWorkspaceRole(role: string | null | undefined): CanonicalWorkspaceRole {
  const cleaned = String(role || '').trim().toLowerCase();
  if (cleaned === 'owner' || cleaned === 'admin') return 'owner';
  if (cleaned === 'editor') return 'editor';
  return 'viewer';
}

export interface RoleBadgeProps {
  role: CanonicalWorkspaceRole | 'Owner' | 'Editor' | 'Viewer' | string;
  showIcon?: boolean;
  size?: 'sm' | 'md';
  className?: string;
}

export function RoleBadge({ role, showIcon = true, size = 'sm', className }: RoleBadgeProps) {
  const canonical = normalizeWorkspaceRole(role);
  const meta = ROLE_META[canonical];
  return (
    <Badge
      tone="neutral"
      size={size}
      className={['rwb-role-badge', className].filter(Boolean).join(' ')}
      data-workspace-role={canonical}
      data-tooltip={meta.tooltip}
    >
      {showIcon ? <ShellIcon name={meta.icon} className="ui-icon" /> : null}
      <span>{meta.label}</span>
    </Badge>
  );
}

/* ============================================================================
 * 2. VersionConflictBanner (HTTP 409 version_conflict overwrite / save-copy)
 * ============================================================================ */

export interface VersionConflictBannerProps {
  resourceName?: string;
  currentVersion: number;
  expectedVersion: number;
  serverUpdatedBy?: string;
  serverUpdatedAt?: string;
  pendingAction?: 'overwrite' | 'save-copy' | 'reload' | null;
  onOverwrite: () => void;
  onSaveCopy: () => void;
  onReload?: () => void;
  onDismiss?: () => void;
  className?: string;
}

export function VersionConflictBanner({
  resourceName,
  currentVersion,
  expectedVersion,
  serverUpdatedBy,
  serverUpdatedAt,
  pendingAction = null,
  onOverwrite,
  onSaveCopy,
  onReload,
  onDismiss,
  className,
}: VersionConflictBannerProps) {
  const busy = pendingAction !== null;
  return (
    <StatusBanner
      tone="warning"
      className={className}
      data-version-conflict-banner="true"
      data-conflict-code="version_conflict"
      data-http-status="409"
      title={
        resourceName
          ? `${resourceName} 发生版本冲突（409 version_conflict）`
          : '保存受阻：检测到版本冲突（409 version_conflict）'
      }
      onDismiss={onDismiss}
      actions={
        <>
          <Button
            variant="primary"
            size="sm"
            pending={pendingAction === 'save-copy'}
            disabled={busy && pendingAction !== 'save-copy'}
            data-conflict-action="save-copy"
            onClick={onSaveCopy}
          >
            另存副本
          </Button>
          {onReload ? (
            <Button
              variant="secondary"
              size="sm"
              pending={pendingAction === 'reload'}
              disabled={busy && pendingAction !== 'reload'}
              data-conflict-action="reload"
              onClick={onReload}
            >
              重新加载
            </Button>
          ) : null}
          <Button
            variant="danger"
            size="sm"
            pending={pendingAction === 'overwrite'}
            disabled={busy && pendingAction !== 'overwrite'}
            data-conflict-action="overwrite"
            onClick={onOverwrite}
          >
            强制覆盖
          </Button>
        </>
      }
    >
      <div className="rwb-conflict-meta">
        <span>本地基线 v{expectedVersion}</span>
        <span>远端最新 v{currentVersion}</span>
        {serverUpdatedBy ? <span>最近修改：{serverUpdatedBy}</span> : null}
        {serverUpdatedAt ? <span>更新时间：{serverUpdatedAt}</span> : null}
      </div>
    </StatusBanner>
  );
}

/* ============================================================================
 * 3. SoftDeleteRecycleBin (list + restore)
 * ============================================================================ */

export interface SoftDeletedItem {
  id: string;
  title: string;
  kind: string;
  deletedAt: string;
  deletedBy?: string;
  expiresAt?: string;
  summary?: string;
}

export interface SoftDeleteRecycleBinProps {
  items: readonly SoftDeletedItem[];
  onRestore: (item: SoftDeletedItem) => void;
  onPurge?: (item: SoftDeletedItem) => void;
  restoringId?: string | null;
  canManage?: boolean;
  loading?: boolean;
  emptyTitle?: string;
  className?: string;
}

export function SoftDeleteRecycleBin({
  items,
  onRestore,
  onPurge,
  restoringId = null,
  canManage = true,
  loading = false,
  emptyTitle = '回收站为空',
  className,
}: SoftDeleteRecycleBinProps) {
  return (
    <section
      className={['rwb-recycle-bin', className].filter(Boolean).join(' ')}
      aria-label="软删除回收站"
      data-recycle-bin="true"
    >
      <header className="rwb-recycle-bin-header">
        <h3 className="rwb-recycle-bin-title">
          <span>回收站</span>
          <span className="rwb-recycle-bin-count">{items.length}</span>
        </h3>
        <Badge tone="neutral" size="sm">
          保留期内可一键恢复
        </Badge>
      </header>

      {loading && items.length === 0 ? (
        <StateView variant="loading" layout="feed" title="正在加载回收站…" />
      ) : items.length === 0 ? (
        <StateView variant="empty" title={emptyTitle}>
          被软删除或归档的研报、自选池与任务会暂存于此。
        </StateView>
      ) : (
        <ul className="rwb-recycle-list">
          {items.map((item) => {
            const isRestoring = restoringId === item.id;
            return (
              <li key={item.id} className="rwb-recycle-row" data-recycle-item-id={item.id}>
                <div className="rwb-recycle-row-copy">
                  <div className="rwb-recycle-row-head">
                    <span className="rwb-recycle-row-title" data-tooltip={item.title}>
                      {item.title}
                    </span>
                    <Badge tone="neutral" size="sm">
                      {item.kind}
                    </Badge>
                  </div>
                  <div className="rwb-recycle-row-meta">
                    <span>删除时间 {item.deletedAt}</span>
                    {item.deletedBy ? <span>操作人 {item.deletedBy}</span> : null}
                    {item.expiresAt ? <span>到期清理 {item.expiresAt}</span> : null}
                  </div>
                </div>
                <div className="rwb-recycle-row-actions">
                  {canManage ? (
                    <>
                      {onPurge ? (
                        <Button
                          variant="danger"
                          size="sm"
                          disabled={isRestoring}
                          aria-label={`彻底删除 ${item.title}`}
                          data-tooltip="彻底删除"
                          data-recycle-purge={item.id}
                          onClick={() => onPurge(item)}
                        >
                          <ShellIcon name="trash" className="ui-icon" />
                        </Button>
                      ) : null}
                      <Button
                        variant="primary"
                        size="sm"
                        pending={isRestoring}
                        data-recycle-restore={item.id}
                        onClick={() => onRestore(item)}
                      >
                        <ShellIcon name="restore" className="ui-icon" />
                        <span>恢复</span>
                      </Button>
                    </>
                  ) : (
                    <Badge tone="neutral" size="sm">
                      仅管理员可恢复
                    </Badge>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/* ============================================================================
 * 4. OffboardUserModal (admin offboarding + successor handover)
 * ============================================================================ */

export interface OffboardAccountOption {
  id: string;
  username: string;
  displayName?: string;
  role?: string;
  enabled?: boolean;
  ownedCount?: number;
}

export interface OffboardUserPayload {
  targetUserId: string;
  successorUserId: string;
  revokeSessions: boolean;
  revokeShareLinks: boolean;
  reason: string;
}

export interface OffboardUserModalProps {
  open: boolean;
  onClose: () => void;
  targetUser: OffboardAccountOption | null;
  successors: readonly OffboardAccountOption[];
  onConfirmOffboard: (payload: OffboardUserPayload) => void | Promise<void>;
  pending?: boolean;
  error?: string | null;
  className?: string;
}

export function OffboardUserModal({
  open,
  onClose,
  targetUser,
  successors,
  onConfirmOffboard,
  pending = false,
  error = null,
  className,
}: OffboardUserModalProps) {
  const eligibleSuccessors = useMemo(
    () =>
      successors.filter(
        (candidate) =>
          candidate.enabled !== false && (!targetUser || candidate.id !== targetUser.id),
      ),
    [successors, targetUser],
  );

  const [successorId, setSuccessorId] = useState<string>('');
  const [revokeSessions, setRevokeSessions] = useState(true);
  const [revokeShareLinks, setRevokeShareLinks] = useState(true);
  const [reason, setReason] = useState('');

  useEffect(() => {
    if (!open) return;
    setSuccessorId(eligibleSuccessors[0]?.id || '');
    setRevokeSessions(true);
    setRevokeShareLinks(true);
    setReason('');
  }, [open, targetUser?.id, eligibleSuccessors]);

  const canSubmit = Boolean(targetUser && successorId && !pending);

  const handleSubmit = () => {
    if (!targetUser || !successorId || pending) return;
    void onConfirmOffboard({
      targetUserId: targetUser.id,
      successorUserId: successorId,
      revokeSessions,
      revokeShareLinks,
      reason: reason.trim(),
    });
  };

  return (
    <GlassModal
      title="成员离职与资产交接"
      open={open}
      onClose={onClose}
      size="md"
      className={className}
      footer={
        <div className="rwb-offboard-footer">
          <Button variant="secondary" size="md" disabled={pending} onClick={onClose}>
            取消
          </Button>
          <Button
            variant="danger"
            size="md"
            pending={pending}
            disabled={!canSubmit}
            data-offboard-submit="true"
            onClick={handleSubmit}
          >
            移交停用
          </Button>
        </div>
      }
    >
      <div className="rwb-offboard-form" data-offboard-modal="true">
        {targetUser ? (
          <div className="rwb-offboard-summary">
            <span>
              待停用成员：
              <strong>{targetUser.displayName || targetUser.username}</strong>（{targetUser.username}）
            </span>
            {typeof targetUser.ownedCount === 'number' ? (
              <Badge tone="neutral" size="sm">
                名下资产 {targetUser.ownedCount} 项
              </Badge>
            ) : null}
          </div>
        ) : null}

        <StatusBanner tone="warning" title="资产所有权将一次性移交">
          停用后该账号将无法登录，其负责的团队自选池、共享模板与研究项目会转交至指定接任人并写入审计日志。
        </StatusBanner>

        {error ? <StatusBanner tone="danger">{error}</StatusBanner> : null}

        <Field
          label="指定接任人"
          required
          description="接任人将继承该成员名下的全部团队协作资产所有权。"
          error={eligibleSuccessors.length === 0 ? '暂无可用的在职接任账号' : undefined}
        >
          {(attrs) => (
            <Select
              {...attrs}
              data-offboard-successor="true"
              value={successorId}
              disabled={pending || eligibleSuccessors.length === 0}
              onChange={(event) => setSuccessorId(event.currentTarget.value)}
            >
              {eligibleSuccessors.length === 0 ? (
                <option value="">无可用接任人</option>
              ) : (
                eligibleSuccessors.map((candidate) => (
                  <option key={candidate.id} value={candidate.id}>
                    {candidate.displayName
                      ? `${candidate.displayName} (${candidate.username})`
                      : candidate.username}
                  </option>
                ))
              )}
            </Select>
          )}
        </Field>

        <div className="rwb-offboard-checks">
          <label className="rwb-offboard-check">
            <input
              type="checkbox"
              checked={revokeSessions}
              disabled={pending}
              data-offboard-revoke-sessions="true"
              onChange={(event) => setRevokeSessions(event.currentTarget.checked)}
            />
            <span>立即吊销全部活跃浏览器会话与访问令牌</span>
          </label>
          <label className="rwb-offboard-check">
            <input
              type="checkbox"
              checked={revokeShareLinks}
              disabled={pending}
              data-offboard-revoke-links="true"
              onChange={(event) => setRevokeShareLinks(event.currentTarget.checked)}
            />
            <span>同步吊销该成员创建的全部只读分享链接</span>
          </label>
        </div>

        <Field label="交接备注" description="可选，记录审计原因（如人员离职或岗位调整）。">
          {(attrs) => (
            <input
              {...attrs}
              type="text"
              className="rwb-offboard-input"
              placeholder="例如：2026Q4 岗位轮换交接"
              value={reason}
              disabled={pending}
              data-offboard-reason="true"
              onChange={(event) => setReason(event.currentTarget.value)}
            />
          )}
        </Field>
      </div>
    </GlassModal>
  );
}

/* ============================================================================
 * 5. OfflineReadOnlyBanner (offline / weak-network local-lake read-only banner)
 * ============================================================================ */

export interface OfflineReadOnlyBannerProps {
  offline?: boolean;
  networkQuality?: 'offline' | 'weak';
  localLakeReady?: boolean;
  lastSyncedAt?: string;
  onRetry?: () => void;
  retrying?: boolean;
  onDismiss?: () => void;
  className?: string;
}

export function OfflineReadOnlyBanner({
  offline = true,
  networkQuality = 'offline',
  localLakeReady = true,
  lastSyncedAt,
  onRetry,
  retrying = false,
  onDismiss,
  className,
}: OfflineReadOnlyBannerProps) {
  if (!offline) return null;

  const isWeak = networkQuality === 'weak';
  const title = isWeak ? '弱网只读保护已启用' : '离线只读模式';

  return (
    <StatusBanner
      tone="warning"
      className={className}
      data-offline-readonly-banner="true"
      data-network-quality={networkQuality}
      title={title}
      onDismiss={onDismiss}
      actions={
        onRetry ? (
          <Button
            variant="secondary"
            size="sm"
            pending={retrying}
            data-offline-retry="true"
            onClick={onRetry}
          >
            <ShellIcon name="refresh" className="ui-icon" />
            <span>重试连接</span>
          </Button>
        ) : undefined
      }
    >
      <span>
        {localLakeReady
          ? '当前可继续只读浏览本地研究湖缓存行情与历史研报，写入与远端同步操作已暂时锁定。'
          : '当前网络不可用且本地研究湖未完成全量缓存，写入与远端同步操作已暂时锁定。'}
      </span>
      {lastSyncedAt ? (
        <span className="rwb-conflict-meta"> · 最近同步 {lastSyncedAt}</span>
      ) : null}
    </StatusBanner>
  );
}

/* ============================================================================
 * 6. McpConfigCopyCard (Cursor / Claude / Codex readonly MCP config copy)
 * ============================================================================ */

export type McpClientTarget = 'cursor' | 'claude' | 'codex';

export interface McpConfigOptions {
  endpointUrl?: string;
  serverName?: string;
  tokenEnvVar?: string;
}

const RAW_SECRET_PATTERNS: readonly RegExp[] = [
  /\bsk-[A-Za-z0-9_-]{8,}\b/,
  /\brwb_(?:pat|secret|master)_[A-Za-z0-9_-]{6,}\b/i,
  /\bghp_[A-Za-z0-9]{12,}\b/,
  /\bBearer\s+(?!\$\{[A-Z0-9_]+\})[A-Za-z0-9._-]{12,}\b/i,
];

function sanitizeEndpointUrl(raw?: string): string {
  const fallback = 'http://127.0.0.1:8088/mcp/readonly';
  const cleaned = String(raw || '').trim();
  if (!cleaned) return fallback;
  try {
    const parsed = new URL(cleaned);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return fallback;
    parsed.username = '';
    parsed.password = '';
    parsed.search = '';
    parsed.hash = '';
    return parsed.toString();
  } catch {
    return fallback;
  }
}

function sanitizeEnvVarName(raw?: string): string {
  const cleaned = String(raw || '').trim().toUpperCase();
  if (/^[A-Z][A-Z0-9_]{2,63}$/.test(cleaned)) return cleaned;
  return 'RWB_MCP_READONLY_TOKEN';
}

export function assertZeroRawSecretsInConfig(configText: string): boolean {
  return !RAW_SECRET_PATTERNS.some((pattern) => pattern.test(configText));
}

export function buildReadonlyMcpConfig(
  client: McpClientTarget,
  options: McpConfigOptions = {},
): string {
  const endpoint = sanitizeEndpointUrl(options.endpointUrl);
  const serverName =
    String(options.serverName || 'research-workbench-readonly')
      .trim()
      .replace(/[^a-zA-Z0-9._-]/g, '-') || 'research-workbench-readonly';
  const envVar = sanitizeEnvVarName(options.tokenEnvVar);
  const tokenPlaceholder = `\${${envVar}}`;

  if (client === 'codex') {
    return JSON.stringify(
      {
        mcp_servers: {
          [serverName]: {
            transport: 'streamable_http',
            url: endpoint,
            read_only: true,
            bearer_token_env_var: envVar,
            headers: {
              'X-RWB-Scope': 'readonly',
            },
          },
        },
      },
      null,
      2,
    );
  }

  if (client === 'claude') {
    return JSON.stringify(
      {
        mcpServers: {
          [serverName]: {
            type: 'http',
            url: endpoint,
            readOnly: true,
            headers: {
              Authorization: `Bearer ${tokenPlaceholder}`,
              'X-RWB-Scope': 'readonly',
            },
          },
        },
      },
      null,
      2,
    );
  }

  // Cursor default
  return JSON.stringify(
    {
      mcpServers: {
        [serverName]: {
          url: endpoint,
          readOnly: true,
          headers: {
            Authorization: `Bearer ${tokenPlaceholder}`,
            'X-RWB-Scope': 'readonly',
          },
        },
      },
    },
    null,
    2,
  );
}

const MCP_CLIENT_OPTIONS = [
  { value: 'cursor', label: 'Cursor' },
  { value: 'claude', label: 'Claude' },
  { value: 'codex', label: 'Codex' },
] as const;

export interface McpConfigCopyCardProps {
  endpointUrl?: string;
  serverName?: string;
  tokenEnvVar?: string;
  defaultClient?: McpClientTarget;
  onCopied?: (client: McpClientTarget, configJson: string) => void;
  className?: string;
}

export function McpConfigCopyCard({
  endpointUrl,
  serverName,
  tokenEnvVar = 'RWB_MCP_READONLY_TOKEN',
  defaultClient = 'cursor',
  onCopied,
  className,
}: McpConfigCopyCardProps) {
  const [client, setClient] = useState<McpClientTarget>(defaultClient);
  const [copied, setCopied] = useState(false);
  const copyTimerRef = useRef<ReturnType<typeof globalThis.setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        globalThis.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const configJson = useMemo(
    () => buildReadonlyMcpConfig(client, { endpointUrl, serverName, tokenEnvVar }),
    [client, endpointUrl, serverName, tokenEnvVar],
  );

  const handleCopy = async () => {
    if (!assertZeroRawSecretsInConfig(configJson)) return;
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(configJson);
    }
    setCopied(true);
    notifyToast(`已复制 ${client.toUpperCase()} 只读 MCP 配置`, {
      tone: 'success',
      duration: 2000,
      dedupeKey: 'rwb-mcp-config-copy',
    });
    onCopied?.(client, configJson);
    if (copyTimerRef.current !== null) globalThis.clearTimeout(copyTimerRef.current);
    copyTimerRef.current = globalThis.setTimeout(() => {
      copyTimerRef.current = null;
      setCopied(false);
    }, 1500);
  };

  return (
    <section
      className={['rwb-mcp-copy-card', className].filter(Boolean).join(' ')}
      aria-label="只读 MCP 客户端配置"
      data-mcp-config-card="true"
      data-mcp-client={client}
    >
      <div className="rwb-mcp-copy-head">
        <div className="rwb-mcp-copy-title-group">
          <h3 className="rwb-mcp-copy-title">外部 AI 客户端只读 MCP 配置</h3>
          <Badge tone="success" size="sm">
            只读范围
          </Badge>
          <Badge tone="neutral" size="sm">
            零主密钥明文
          </Badge>
        </div>
      </div>

      <div className="rwb-mcp-copy-toolbar">
        <SegmentedControl
          label="选择 MCP 客户端"
          hideLegend
          size="sm"
          options={MCP_CLIENT_OPTIONS}
          value={client}
          onChange={(next) => setClient(next as McpClientTarget)}
        />
        <Button
          variant="primary"
          size="sm"
          data-mcp-copy-btn="true"
          onClick={() => {
            void handleCopy();
          }}
        >
          <ShellIcon name={copied ? 'check' : 'copy'} className="ui-icon" />
          <span>{copied ? '已复制' : '复制配置'}</span>
        </Button>
      </div>

      <pre className="rwb-mcp-copy-pre" data-mcp-config-preview="true">
        <code>{configJson}</code>
      </pre>

      <p className="rwb-mcp-copy-note">
        配置仅引用环境变量占位符（不导出原始主密钥或个人访问令牌明文），请在本地 Shell 或系统凭据库注入只读令牌。
      </p>
    </section>
  );
}

/* ============================================================================
 * 7. CollaborationCenterDrawer (shell-mounted drawer uniting Wave 5 collab panels)
 * ============================================================================ */

export const COLLAB_DRAWER_EVENT = 'rwb:open-collab-drawer';

export type CollaborationDrawerTab = 'access' | 'recycle' | 'mcp';

export interface CollaborationCenterDrawerProps {
  open: boolean;
  onClose: () => void;
  currentRole?: string | null;
  accountName?: string | null;
  offline?: boolean;
  localLakeReady?: boolean;
  endpointUrl?: string;
  initialTab?: CollaborationDrawerTab;
  recycleItems?: readonly SoftDeletedItem[];
  onRestoreItem?: (item: SoftDeletedItem) => void;
  onPurgeItem?: (item: SoftDeletedItem) => void;
  offboardTargets?: readonly OffboardAccountOption[];
  onConfirmOffboard?: (payload: OffboardUserPayload) => void | Promise<void>;
  conflictState?: {
    resourceName?: string;
    currentVersion: number;
    expectedVersion: number;
    serverUpdatedBy?: string;
    serverUpdatedAt?: string;
    onOverwrite: () => void;
    onSaveCopy: () => void;
    onReload?: () => void;
    onDismiss?: () => void;
  } | null;
}

export function CollaborationCenterDrawer({
  open,
  onClose,
  currentRole = 'owner',
  accountName,
  offline = false,
  localLakeReady = true,
  endpointUrl,
  initialTab = 'access',
  recycleItems = [],
  onRestoreItem,
  onPurgeItem,
  offboardTargets = [],
  onConfirmOffboard,
  conflictState = null,
}: CollaborationCenterDrawerProps) {
  const [activeTab, setActiveTab] = useState<CollaborationDrawerTab>(initialTab);
  const [localRecycle, setLocalRecycle] = useState<SoftDeletedItem[]>(() => [...recycleItems]);
  const [offboardOpen, setOffboardOpen] = useState(false);

  useEffect(() => {
    setLocalRecycle([...recycleItems]);
  }, [recycleItems]);

  useEffect(() => {
    if (open) setActiveTab(initialTab);
  }, [open, initialTab]);

  const canonicalRole = normalizeWorkspaceRole(currentRole);
  const canManage = canonicalRole === 'owner';

  const handleRestore = (item: SoftDeletedItem) => {
    if (onRestoreItem) {
      onRestoreItem(item);
      return;
    }
    setLocalRecycle((prev) => prev.filter((row) => row.id !== item.id));
    showUndoToast({
      message: `已恢复「${item.title}」`,
      detail: item.kind,
      actionLabel: '放回回收站',
      onUndo: () => {
        setLocalRecycle((prev) => (prev.some((row) => row.id === item.id) ? prev : [item, ...prev]));
      },
    });
  };

  const handlePurge = (item: SoftDeletedItem) => {
    if (onPurgeItem) {
      onPurgeItem(item);
      return;
    }
    setLocalRecycle((prev) => prev.filter((row) => row.id !== item.id));
    showUndoToast({
      message: `已移除「${item.title}」`,
      detail: '5 秒内可撤销清理',
      onUndo: () => {
        setLocalRecycle((prev) => (prev.some((row) => row.id === item.id) ? prev : [item, ...prev]));
      },
    });
  };

  const tabItems = [
    {
      value: 'access',
      label: '角色与协作',
      panel: (
        <div className="rwb-collab-section" data-collab-panel="access">
          <div className="rwb-collab-role-row">
            <div className="rwb-collab-role-copy">
              <span className="rwb-collab-role-title">
                {accountName ? `当前账号：${accountName}` : '当前工作区身份'}
              </span>
              <span className="rwb-collab-role-sub">
                多用户 RBAC 权限隔离与乐观锁版本冲突保护已启用
              </span>
            </div>
            <RoleBadge role={canonicalRole} />
          </div>

          {conflictState ? (
            <VersionConflictBanner {...conflictState} />
          ) : null}

          {offline ? (
            <OfflineReadOnlyBanner offline={true} localLakeReady={localLakeReady} />
          ) : null}

          {canManage && offboardTargets.length >= 2 && onConfirmOffboard ? (
            <div className="rwb-collab-action-row">
              <span className="rwb-collab-role-sub">管理员成员交接与停用工作流</span>
              <Button
                variant="secondary"
                size="sm"
                data-collab-open-offboard="true"
                onClick={() => setOffboardOpen(true)}
              >
                <ShellIcon name="user" className="ui-icon" />
                <span>成员离职交接</span>
              </Button>
            </div>
          ) : null}
        </div>
      ),
    },
    {
      value: 'recycle',
      label: '回收站',
      badge: localRecycle.length > 0 ? String(localRecycle.length) : undefined,
      panel: (
        <div className="rwb-collab-section" data-collab-panel="recycle">
          <SoftDeleteRecycleBin
            items={localRecycle}
            canManage={canManage}
            onRestore={handleRestore}
            onPurge={canManage ? handlePurge : undefined}
          />
        </div>
      ),
    },
    {
      value: 'mcp',
      label: '只读 MCP',
      panel: (
        <div className="rwb-collab-section" data-collab-panel="mcp">
          <McpConfigCopyCard endpointUrl={endpointUrl} />
        </div>
      ),
    },
  ];

  if (!open) return null;

  return (
    <>
      <GlassModal
        title="协作与连接中心"
        open={open}
        onClose={onClose}
        drawer={true}
        size="md"
        className="rwb-collab-drawer"
        headerActions={<RoleBadge role={canonicalRole} />}
      >
        <div className="rwb-collab-drawer-body" data-collab-drawer-body="true">
          <Tabs
            label="协作与连接模块"
            items={tabItems}
            value={activeTab}
            onChange={(next) => setActiveTab(next as CollaborationDrawerTab)}
            gliding={true}
          />
        </div>
      </GlassModal>

      {offboardTargets.length >= 2 && onConfirmOffboard ? (
        <OffboardUserModal
          open={offboardOpen}
          onClose={() => setOffboardOpen(false)}
          targetUser={offboardTargets[0] || null}
          successors={offboardTargets}
          onConfirmOffboard={async (payload) => {
            await onConfirmOffboard(payload);
            setOffboardOpen(false);
          }}
        />
      ) : null}
    </>
  );
}
