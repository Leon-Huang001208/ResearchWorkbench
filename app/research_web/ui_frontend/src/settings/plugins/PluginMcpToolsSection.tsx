import type { FormEvent } from 'react';
import { Button, TightSelect } from '../../components';
import {
  RISK_TIER_OPTIONS,
  type PluginMcpSnapshot,
  type PluginMcpTool,
} from './types';

export interface PluginMcpToolsSectionProps {
  mcpSnapshot: PluginMcpSnapshot;
  isServerMode: boolean;
  isAdmin: boolean;
  busy: boolean;
  activeFilteredTools: PluginMcpTool[];
  activeTools: PluginMcpTool[];
  riskDrafts: Record<string, string>;
  toolSessionDrafts: Record<string, string>;
  sessionOptions: ReadonlyArray<readonly [string, string]>;
  onReviewSchema: () => void;
  onRiskDraftChange: (toolName: string, value: string) => void;
  onClassifyTool: (toolName: string, fallbackTier?: string) => void;
  onToolSessionDraftChange: (toolName: string, value: string) => void;
  onAuthorizeToolSubmit: (event: FormEvent<HTMLFormElement>, tool: PluginMcpTool) => void;
}

export function PluginMcpToolsSection({
  mcpSnapshot,
  isServerMode,
  isAdmin,
  busy,
  activeFilteredTools,
  activeTools,
  riskDrafts,
  toolSessionDrafts,
  sessionOptions,
  onReviewSchema,
  onRiskDraftChange,
  onClassifyTool,
  onToolSessionDraftChange,
  onAuthorizeToolSubmit,
}: PluginMcpToolsSectionProps) {
  return (
    <div className="rwb-sp-plugin-snapshot">
      <h4>实际安装与工具快照</h4>
      <details className="rwb-sp-plugin-inspect">
        <summary>查看安装指纹与 schema</summary>
        <pre className="rwb-sp-plugin-pre">{JSON.stringify(mcpSnapshot.fingerprint, null, 2)}</pre>
      </details>
      {!isServerMode && isAdmin ? (
        <div className="button-row">
          <Button
            variant="primary"
            size="sm"
            data-plugin-action="mcp-review"
            disabled={busy}
            onClick={onReviewSchema}
          >
            审核并锁定这份工具 schema
          </Button>
        </div>
      ) : null}
      <div className="rwb-sp-plugin-tool-list">
        {activeFilteredTools.length > 0 ? (
          activeFilteredTools.map((tool) => (
            <div key={tool.name} className="rwb-sp-plugin-tool-row plugin-tool">
              <div className="rwb-sp-plugin-tool-head">
                <strong>{tool.name}</strong>
                <code className="rwb-sp-plugin-tool-schema">
                  {tool.schema_sha256 || 'schema 尚未登记'}
                </code>
              </div>
              {tool.description ? <p className="rwb-sp-row-desc">{tool.description}</p> : null}
              {isAdmin ? (
                <div className="rwb-sp-plugin-inline-form">
                  <span className="rwb-sp-row-desc">人工风险分类</span>
                  <TightSelect
                    label={`人工风险分类 ${tool.name}`}
                    value={riskDrafts[tool.name] ?? tool.risk_tier ?? 'read_only'}
                    options={RISK_TIER_OPTIONS}
                    disabled={busy}
                    selectDataAttr={{ 'data-plugin-risk': tool.name }}
                    onChange={(val) => onRiskDraftChange(tool.name, val)}
                  />
                  <Button
                    variant="secondary"
                    size="sm"
                    data-plugin-action="mcp-classify"
                    data-tool={tool.name}
                    disabled={busy}
                    onClick={() => onClassifyTool(tool.name, tool.risk_tier)}
                  >
                    保存此工具风险分类
                  </Button>
                </div>
              ) : null}
              <form
                data-plugin-authorize=""
                data-tool={tool.name}
                className="rwb-sp-plugin-inline-form"
                onSubmit={(event) => onAuthorizeToolSubmit(event, tool)}
              >
                <span className="rwb-sp-row-desc">授权到已有会话</span>
                <TightSelect
                  label={`授权到已有会话 ${tool.name}`}
                  name="session_id"
                  value={toolSessionDrafts[tool.name] || ''}
                  options={sessionOptions}
                  disabled={busy}
                  onChange={(val) => onToolSessionDraftChange(tool.name, val)}
                />
                <Button
                  variant="secondary"
                  size="sm"
                  type="submit"
                  disabled={busy || !tool.schema_sha256 || !toolSessionDrafts[tool.name]}
                >
                  授予这个会话的固定工具权限
                </Button>
              </form>
            </div>
          ))
        ) : activeTools.length > 0 ? (
          <p className="rwb-sp-row-desc">当前筛选下没有匹配的工具。</p>
        ) : null}
      </div>
    </div>
  );
}
