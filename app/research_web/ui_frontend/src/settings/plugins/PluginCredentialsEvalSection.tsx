import type { FormEvent } from 'react';
import { Badge, Button, SecretInput, TightSelect } from '../../components';
import { asArray } from './helpers';
import type { McpScopedState, PluginMcpEvaluationEntry } from './types';

export interface PluginCredentialsEvalSectionProps {
  scopedMcp: McpScopedState;
  busy: boolean;
  evalSessionId: string | null;
  evalConfirmed: boolean;
  sessionOptions: ReadonlyArray<readonly [string, string]>;
  onCredentialAction: (action: 'credential-status' | 'credential-delete') => void;
  onCredentialSaveSubmit: (event: FormEvent<HTMLFormElement>) => void;
  onEvaluationCutoffChange: (cutoff: string) => void;
  onEvaluationPreviewSubmit: (event: FormEvent<HTMLFormElement>) => void;
  onEvaluationCall: (entryId: string) => void;
  onEvalSessionIdChange: (sessionId: string) => void;
  onEvalConfirmedChange: (confirmed: boolean) => void;
  onEvaluationAuthorizeSubmit: (event: FormEvent<HTMLFormElement>) => void;
}

export function PluginCredentialsEvalSection({
  scopedMcp,
  busy,
  evalSessionId,
  evalConfirmed,
  sessionOptions,
  onCredentialAction,
  onCredentialSaveSubmit,
  onEvaluationCutoffChange,
  onEvaluationPreviewSubmit,
  onEvaluationCall,
  onEvalSessionIdChange,
  onEvalConfirmedChange,
  onEvaluationAuthorizeSubmit,
}: PluginCredentialsEvalSectionProps) {
  return (
    <section
      className="rwb-sp-plugin-section"
      aria-label="个人数据连接"
      data-plugin-section="credentials"
    >
      <h4>小创个人数据连接</h4>
      <p className="rwb-sp-row-desc">
        凭据仅存于当前账户的系统凭据库；不会回显。此连接尚未通过内容准入，返回内容作为待核验线索。研究与收费调用默认关闭。
      </p>
      <div className="rwb-sp-plugin-inline-form">
        <Button
          variant="secondary"
          size="sm"
          data-plugin-action="mcp-credential-status"
          disabled={busy}
          onClick={() => onCredentialAction('credential-status')}
        >
          读取凭据状态
        </Button>
        <span role="status" className="rwb-sp-plugin-cred-status">
          <Badge
            tone={
              scopedMcp.mcpCredential?.configured === true
                ? 'success'
                : scopedMcp.mcpCredential?.configured === false
                  ? 'warning'
                  : 'neutral'
            }
            size="sm"
          >
            {scopedMcp.mcpCredential?.configured === true
              ? '已配置'
              : scopedMcp.mcpCredential?.configured === false
                ? '未配置'
                : '尚未读取凭据状态'}
          </Badge>
        </span>
        <Button
          variant="danger"
          size="sm"
          data-plugin-action="mcp-credential-delete"
          disabled={busy}
          onClick={() => onCredentialAction('credential-delete')}
        >
          删除个人凭据
        </Button>
      </div>

      <form
        data-plugin-credential=""
        className="rwb-sp-plugin-inline-form"
        onSubmit={onCredentialSaveSubmit}
      >
        <label className="rwb-sp-plugin-field-label">
          <span>新的访问令牌</span>
          <SecretInput name="token" autoComplete="new-password" required disabled={busy} />
        </label>
        <Button variant="primary" size="sm" type="submit" disabled={busy}>
          保存个人凭据
        </Button>
      </form>

      <div className="rwb-sp-plugin-section">
        <h4>固定样本评估</h4>
        <p className="rwb-sp-row-desc">
          贵州茅台、宁德时代、中芯国际；产业链、机构调研、一致预期、预测调整、预告超预期、风险标签。18
          次调用，最高 54 子弹。产业链仅代表当前关系，不能冒充历史数据。
        </p>
        <form
          data-plugin-evaluation-preview=""
          className="rwb-sp-plugin-inline-form"
          onSubmit={onEvaluationPreviewSubmit}
        >
          <label className="rwb-sp-plugin-field-label">
            <span>评估截止日期</span>
            <input
              type="date"
              name="cutoff"
              className="rwb-sp-plugin-date-input"
              value={scopedMcp.mcpEvaluationCutoff}
              required
              disabled={busy}
              onChange={(event) => onEvaluationCutoffChange(event.target.value)}
            />
          </label>
          <Button variant="secondary" size="sm" type="submit" disabled={busy}>
            生成固定调用清单
          </Button>
        </form>

        {scopedMcp.mcpCandidate ? (
          <p className="rwb-sp-row-desc">
            {scopedMcp.mcpCandidate.status} · 正式报告准入：未通过
          </p>
        ) : null}

        {scopedMcp.mcpEvaluationPreview ? (
          <div className="rwb-sp-plugin-eval-preview">
            <p className="rwb-sp-row-title">
              清单 {scopedMcp.mcpEvaluationPreview.cutoff} · {scopedMcp.mcpEvaluationPreview.calls}{' '}
              次 · 最高 {scopedMcp.mcpEvaluationPreview.max_credits} 子弹
            </p>
            <div className="rwb-sp-plugin-table-wrap">
              <table className="plugin-components">
                <thead>
                  <tr>
                    <th>标的</th>
                    <th>查询</th>
                    <th>固定参数</th>
                    <th className="is-num">上限</th>
                    <th>执行</th>
                  </tr>
                </thead>
                <tbody>
                  {asArray<PluginMcpEvaluationEntry>(scopedMcp.mcpEvaluationPreview.entries).map(
                    (entry) => {
                      const entryKey = `${entry.subject}:${entry.query}`;
                      return (
                        <tr key={entryKey}>
                          <td>{entry.subject}</td>
                          <td>
                            <div>{entry.query}</div>
                            <code>{entry.tool_name}</code>
                          </td>
                          <td>
                            <code>{JSON.stringify(entry.arguments)}</code>
                          </td>
                          <td className="is-num">{entry.credits}</td>
                          <td>
                            {scopedMcp.mcpBudget ? (
                              <Button
                                variant="secondary"
                                size="sm"
                                data-plugin-action="mcp-evaluation-call"
                                data-entry={entryKey}
                                disabled={busy}
                                onClick={() => onEvaluationCall(entryKey)}
                              >
                                执行此查询
                              </Button>
                            ) : (
                              <span className="rwb-sp-row-desc">需先明确授权</span>
                            )}
                          </td>
                        </tr>
                      );
                    },
                  )}
                </tbody>
              </table>
            </div>
            <p className="rwb-sp-row-desc">
              工具与参数已绑定当前审批的
              schema。授权不会执行调用；真实评估须再显式启动，不能自动重试未知结果。
            </p>
            <form
              data-plugin-evaluation-authorize=""
              className="rwb-sp-plugin-subform"
              onSubmit={onEvaluationAuthorizeSubmit}
            >
              <div className="rwb-sp-plugin-inline-form">
                <span className="rwb-sp-row-desc">授权会话</span>
                <TightSelect
                  label="授权会话"
                  name="session_id"
                  value={evalSessionId !== null ? evalSessionId : scopedMcp.approvalSessionId}
                  options={sessionOptions}
                  disabled={busy}
                  onChange={onEvalSessionIdChange}
                />
              </div>
              <label className="plugin-grant">
                <input
                  type="checkbox"
                  name="confirmed"
                  checked={evalConfirmed}
                  required
                  disabled={busy}
                  onChange={(event) => onEvalConfirmedChange(event.target.checked)}
                />
                <span>
                  我授权此清单最多 {scopedMcp.mcpEvaluationPreview.max_credits}{' '}
                  子弹；未知受理继续占用额度，取消不推定退款。
                </span>
              </label>
              <div className="button-row">
                <Button variant="primary" size="sm" type="submit" disabled={busy}>
                  授权这份固定清单
                </Button>
              </div>
            </form>
          </div>
        ) : null}

        {scopedMcp.mcpBudget ? (
          <p role="status" className="rwb-sp-row-desc">
            固定预算已记录；每次点击仅执行清单中的一项，重复点击只恢复原调用。授权编号{' '}
            <code>{scopedMcp.mcpBudget.id}</code>
          </p>
        ) : null}
      </div>
    </section>
  );
}
