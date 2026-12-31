import { Button, TightSelect } from '../../components';
import type { PluginMcpApproval } from './types';

export interface PluginCallApprovalsSectionProps {
  approvalSessionId: string;
  sessionOptions: ReadonlyArray<readonly [string, string]>;
  pendingSessionApprovals: PluginMcpApproval[];
  busy: boolean;
  onApprovalSessionChange: (nextSessionId: string) => void;
  onRefreshApprovals: () => void;
  onDecideApproval: (approvalId: string, approve: boolean) => void;
}

export function PluginCallApprovalsSection({
  approvalSessionId,
  sessionOptions,
  pendingSessionApprovals,
  busy,
  onApprovalSessionChange,
  onRefreshApprovals,
  onDecideApproval,
}: PluginCallApprovalsSectionProps) {
  return (
    <section
      className="rwb-sp-plugin-section plugin-call-approvals"
      data-plugin-section="call-approvals"
    >
      <h4>待审工具调用</h4>
      <div className="rwb-sp-plugin-inline-form">
        <span className="rwb-sp-row-desc">待审批会话</span>
        <TightSelect
          label="待审批会话"
          value={approvalSessionId}
          options={sessionOptions}
          disabled={busy}
          selectDataAttr={{ 'data-plugin-approval-session': '' }}
          onChange={onApprovalSessionChange}
        />
        <Button
          variant="secondary"
          size="sm"
          data-plugin-action="mcp-approvals"
          disabled={busy || !approvalSessionId}
          onClick={onRefreshApprovals}
        >
          刷新待审调用
        </Button>
      </div>
      <p className="rwb-sp-row-desc">
        批准仅适用于本次调用、所选会话及已锁定的工具和输入摘要；参数正文不会在此显示。
      </p>
      {pendingSessionApprovals.length > 0 ? (
        <div className="rwb-sp-plugin-tool-list">
          {pendingSessionApprovals.map((approval) => (
            <div key={approval.id} className="rwb-sp-plugin-tool-row plugin-tool">
              <div className="rwb-sp-plugin-tool-head">
                <strong>{approval.tool_name}</strong>
                <small className="rwb-sp-row-desc">v{approval.version}</small>
              </div>
              <div className="button-row">
                <Button
                  variant="danger"
                  size="sm"
                  data-plugin-action="mcp-call-deny"
                  data-approval={approval.id}
                  disabled={busy}
                  onClick={() => onDecideApproval(approval.id, false)}
                >
                  拒绝本次调用
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  data-plugin-action="mcp-call-approve"
                  data-approval={approval.id}
                  disabled={busy}
                  onClick={() => onDecideApproval(approval.id, true)}
                >
                  批准本次调用
                </Button>
              </div>
            </div>
          ))}
        </div>
      ) : approvalSessionId ? (
        <p className="rwb-sp-row-desc">当前会话没有待审调用。</p>
      ) : null}
    </section>
  );
}
