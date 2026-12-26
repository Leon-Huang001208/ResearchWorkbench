import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  StatusBanner,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import {
  fetchExternalAgents,
  setDefaultExternalAgent,
  type ExternalAgentKind,
  type ExternalAgentProfile,
  type ExternalAgentsResponse,
} from './report-editor-api';

export const UNIFIED_AGENTS_SETTINGS_ROUTE = '#/settings/agents';

const KIND_LABELS: Record<ExternalAgentKind, string> = {
  local_cli: 'CLI',
  desktop_app: '桌面 App',
  openai_compatible: 'API',
  webhook: 'Webhook',
  mcp: 'MCP',
};

function navigateToUnifiedAgentSettings(onAfterNavigate?: () => void) {
  if (typeof window !== 'undefined') {
    window.location.hash = UNIFIED_AGENTS_SETTINGS_ROUTE;
  }
  onAfterNavigate?.();
}

/**
 * Slim read-only External Harness quick switcher + deep link to unified `#/settings/agents`.
 * All Agent creation, editing, secret management, and probing live solely in `#/settings/agents`
 * (`ExternalHarnessesSettings`) to align 100% with FinGPT V3 and eliminate duplicated config state.
 */
export function ExternalAgentsManager({
  api,
  workflowId = '',
  onChanged,
  onNavigateSettings,
}: {
  api: string;
  workflowId?: string;
  onChanged?: (data: ExternalAgentsResponse) => void;
  onModalChrome?: (chrome: { title: string; footer?: ReactNode }) => void;
  onNavigateSettings?: () => void;
}) {
  const [data, setData] = useState<ExternalAgentsResponse>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busyId, setBusyId] = useState('');

  const onChangedRef = useRef(onChanged);
  onChangedRef.current = onChanged;

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await fetchExternalAgents(api, workflowId);
      setData(res);
      onChangedRef.current?.(res);
    } catch (err) {
      setError((err as Error).message || '读取外部 Agent 状态失败');
    } finally {
      setLoading(false);
    }
  }, [api, workflowId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleSetDefault(item: ExternalAgentProfile) {
    setBusyId(item.id);
    try {
      const res = await setDefaultExternalAgent(api, item.id, workflowId);
      setData(res);
      onChanged?.(res);
      notifyToast(workflowId ? `已切换本项目默认底座为 ${item.name}` : `已设为默认底座：${item.name}`, {
        tone: 'success',
      });
    } catch (err) {
      notifyToast((err as Error).message || '切换默认底座失败', { tone: 'error' });
    } finally {
      setBusyId('');
    }
  }

  const effectiveDefault = data?.effective_default_agent_id || '';
  const items = (data?.items || []).filter((it) => it.kind !== 'desktop_app');

  return (
    <div className="rwb-stack-sm" data-external-agents-manager="" data-unified-settings-redirect="true">
      <div className="rwb-re-agent-bar">
        <span className="rwb-muted-sm">
          报告模块与 FinGPT 共享同一套外置 Harness 配置与思考档位。
        </span>
        <a
          className="rwb-button"
          data-variant="primary"
          data-size="sm"
          href={UNIFIED_AGENTS_SETTINGS_ROUTE}
          data-open-unified-agent-settings="true"
          onClick={() => onNavigateSettings?.()}
        >
          <ShellIcon name="settings" />
          <span>前往外置 Agent 设置</span>
        </a>
      </div>

      {error && <StatusBanner tone="danger">{error}</StatusBanner>}

      <div className="rwb-re-agent-list">
        {loading && !data ? (
          <p className="rwb-muted-sm">正在读取已就绪的外置底座…</p>
        ) : items.length === 0 ? (
          <p className="rwb-muted-sm">
            尚未检测到可用的外置 Harness，请前往设置页完成接入。
          </p>
        ) : (
          items.map((item) => {
            const isDefault = item.id === effectiveDefault;
            return (
              <div key={item.id} className="rwb-re-agent-row">
                <div className="rwb-re-agent-meta">
                  <div className="rwb-action-row">
                    <strong>{item.name}</strong>
                    <Badge size="sm" tone="neutral">
                      {KIND_LABELS[item.kind] || item.kind}
                    </Badge>
                    <Badge size="sm" tone={item.available ? 'success' : 'warning'}>
                      {item.available ? '就绪' : '待配置'}
                    </Badge>
                    {isDefault && (
                      <Badge size="sm" tone="info">
                        默认
                      </Badge>
                    )}
                  </div>
                  <small className="rwb-muted-sm" data-tooltip={item.status_label}>
                    {item.model ? `${item.model} · ${item.status_label}` : item.status_label}
                  </small>
                </div>
                <div className="rwb-action-row">
                  {!isDefault && item.available && (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busyId === item.id}
                      onClick={() => void handleSetDefault(item)}
                    >
                      设为默认
                    </Button>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}

/**
 * Legacy modal entry slimmed down to a read-only quick switcher + direct link to `#/settings/agents`.
 */
export function ReportExternalAgentsModal({
  open,
  api,
  workflowId = '',
  onClose,
  onChanged,
}: {
  open: boolean;
  api: string;
  workflowId?: string;
  onClose: () => void;
  onChanged?: (data: ExternalAgentsResponse) => void;
}) {
  return (
    <GlassModal
      open={open}
      title="外置 Harness 底座"
      size="sm"
      footer={
        <>
          <Button size="sm" variant="ghost" onClick={onClose}>
            关闭
          </Button>
          <Button
            size="sm"
            variant="primary"
            onClick={() => navigateToUnifiedAgentSettings(onClose)}
          >
            前往统一设置
          </Button>
        </>
      }
      onClose={onClose}
    >
      {open ? (
        <ExternalAgentsManager
          api={api}
          workflowId={workflowId}
          onChanged={onChanged}
          onNavigateSettings={onClose}
        />
      ) : null}
    </GlassModal>
  );
}
