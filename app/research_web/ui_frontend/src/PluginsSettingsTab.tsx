import {
  Badge,
  Button,
  CopyableCode,
  GlassModal,
  RefreshButton,
  SecretInput,
  SegmentedControl,
  StateView,
  StatusBanner,
  TightSelect,
} from './components';
import { ShellIcon } from './icons';
import {
  asArray,
  resolveMessageTone,
  resolveVersionBadge,
} from './settings/plugins/helpers';
import { PluginCallApprovalsSection } from './settings/plugins/PluginCallApprovalsSection';
import { PluginCredentialsEvalSection } from './settings/plugins/PluginCredentialsEvalSection';
import { PluginDetailOverview } from './settings/plugins/PluginDetailOverview';
import { PluginMcpToolsSection } from './settings/plugins/PluginMcpToolsSection';
import { PluginPendingReviewsSection } from './settings/plugins/PluginPendingReviewsSection';
import {
  SCOPE_OPTIONS,
  type PluginsSettingsTabProps,
} from './settings/plugins/types';
import { usePluginsWorkspace } from './settings/plugins/usePluginsWorkspace';

export type {
  PluginComponent,
  PluginComponentIssue,
  PluginComponentSelection,
  PluginCredentialSupport,
  PluginFileEntry,
  PluginItem,
  PluginMcpApproval,
  PluginMcpBudget,
  PluginMcpCredentialStatus,
  PluginMcpEvaluationEntry,
  PluginMcpEvaluationPreview,
  PluginMcpPreview,
  PluginMcpSnapshot,
  PluginMcpTool,
  PluginPendingReview,
  PluginScope,
  PluginSessionItem,
  PluginsSettingsTabProps,
  PluginWorkspaceUser,
} from './settings/plugins/types';
export {
  PLUGIN_REASON_LABELS,
  PLUGIN_SUPPORT_LABELS,
} from './settings/plugins/types';
export {
  filterPluginItems,
  isLocalMcpBlocked,
} from './settings/plugins/helpers';

export function PluginsSettingsTab({
  currentAccount = null,
  fetcher,
  logger,
}: PluginsSettingsTabProps) {
  const ws = usePluginsWorkspace({ currentAccount, fetcher, logger });

  // Initial loading state: mutually exclusive skeleton (no flash on subsequent refreshes)
  if (!ws.hasLoadedOnce && ws.busy) {
    return (
      <section
        className="plugin-workspace rwb-sp-plugins rwb-settings-stack"
        data-plugin-workspace=""
        data-rwb-react-plugins="true"
        aria-label="插件管理"
        aria-busy="true"
      >
        <StateView variant="loading" layout="split" title="正在读取插件与沙箱状态…" />
      </section>
    );
  }

  // Initial load failed before any items loaded
  if (!ws.hasLoadedOnce && ws.error) {
    return (
      <section
        className="plugin-workspace rwb-sp-plugins rwb-settings-stack"
        data-plugin-workspace=""
        data-rwb-react-plugins="true"
        aria-label="插件管理"
        aria-busy={ws.busy}
      >
        <StateView
          variant="error"
          title="读取插件与沙箱状态失败"
          action={
            <Button variant="primary" size="sm" onClick={ws.handleReload} disabled={ws.busy}>
              重试
            </Button>
          }
        >
          {ws.error}
        </StateView>
      </section>
    );
  }

  const displayedBadge = ws.displayedItem
    ? resolveVersionBadge(ws.displayedItem, ws.isServerMode)
    : null;

  return (
    <section
      className="plugin-workspace rwb-sp-plugins rwb-settings-stack"
      data-plugin-workspace=""
      data-rwb-react-plugins="true"
      aria-label="插件管理"
      aria-busy={ws.busy}
    >
      {/* Group 1: Import & Scope Sync */}
      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">扩展包导入与同步</h2>
          <RefreshButton
            label="刷新状态"
            loadingLabel="刷新中…"
            size="sm"
            loading={ws.busy}
            disabled={ws.busy}
            data-plugin-action="reload"
            aria-label="刷新状态"
            onClick={ws.handleReload}
          />
        </div>
        <div className="rwb-sp-card">
          {ws.isServerMode ? (
            <div className="rwb-sp-row rwb-sp-plugin-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">审批范围</span>
                <span className="rwb-sp-row-desc">
                  管理员共享对所有用户生效；个人范围仅对当前账号生效。
                </span>
              </div>
              <div className="rwb-sp-row-control">
                <div data-plugin-scope-group="">
                  <SegmentedControl
                    label="审批范围"
                    hideLegend
                    size="sm"
                    options={SCOPE_OPTIONS}
                    value={ws.scope}
                    disabled={ws.mutating}
                    onChange={ws.handleScopeChange}
                  />
                </div>
                <Button
                  variant="secondary"
                  size="sm"
                  data-plugin-action="refresh-runtime"
                  disabled={ws.busy}
                  onClick={ws.handleRefreshRuntime}
                >
                  应用到当前实例
                </Button>
              </div>
            </div>
          ) : null}

          {ws.isAdmin ? (
            <form
              data-plugin-import=""
              className="rwb-sp-row rwb-sp-plugin-row plugin-import"
              onSubmit={ws.handleImportSubmit}
            >
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">导入固定版本插件 ZIP</span>
                <span className="rwb-sp-row-desc">
                  {ws.selectedFile ? (
                    <span className="rwb-sp-file-chip">{ws.selectedFile.name}</span>
                  ) : (
                    '仅做离线拆包与权限指纹预览，不执行包内任何脚本。'
                  )}
                </span>
              </div>
              <div className="rwb-sp-row-control">
                <label className="rwb-sp-file-trigger">
                  <ShellIcon name="upload" className="ui-icon" />
                  <span>{ws.selectedFile ? '重新选择' : '选择 ZIP'}</span>
                  <input
                    ref={ws.fileInputRef}
                    name="file"
                    type="file"
                    accept=".zip,application/zip"
                    disabled={ws.busy}
                    onChange={ws.handleFileChange}
                  />
                </label>
                <Button variant="primary" size="sm" type="submit" disabled={ws.busy}>
                  安全预览
                </Button>
              </div>
            </form>
          ) : (
            <div className="rwb-sp-row rwb-sp-plugin-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-desc">
                  仅管理员可导入、审核和分发插件。你可以查看支持状态，并为已批准的 MCP
                  配置自己的凭据与会话授权。
                </span>
              </div>
            </div>
          )}

          <div data-plugin-section="status" className="rwb-sp-plugin-status-region">
            {ws.message ? (
              <StatusBanner
                tone={resolveMessageTone(ws.message)}
                onDismiss={() => ws.setMessage('')}
              >
                {ws.message}
              </StatusBanner>
            ) : (
              <p role="status" aria-live="polite" className="rwb-sr-only" />
            )}
            {ws.error ? (
              <StatusBanner tone="danger" onDismiss={() => ws.setError('')}>
                {ws.error}
              </StatusBanner>
            ) : null}
          </div>
        </div>
      </div>

      {/* Outside-Inventory Search / Tool Filter Bar */}
      {ws.showFilter ? (
        <div className="rwb-sp-plugin-filter-bar" data-plugin-section="filter">
          <div className="rwb-sp-ds-search">
            <input
              ref={ws.filterInputRef}
              type="search"
              data-plugin-filter=""
              value={ws.pluginQuery}
              placeholder="搜索已导入插件、组件或工具…"
              aria-label="搜索插件或工具"
              disabled={ws.busy}
              onChange={(event) => ws.applyQueryChange(event.target.value)}
            />
            {ws.query ? (
              <button
                type="button"
                className="rwb-sp-ds-search-clear"
                data-plugin-action="clear-filter"
                aria-label="清空插件搜索"
                disabled={ws.busy}
                onClick={ws.handleClearFilter}
              >
                <ShellIcon name="close" className="ui-icon" />
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* Group 2: Imported Plugin Inventory & Detail */}
      <div className="rwb-sp-group" data-plugin-section="inventory">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">
            已导入扩展包
            {ws.items.length > 0 ? (
              <span className="rwb-sp-group-count">
                {ws.query ? `${ws.filteredItems.length}/${ws.items.length}` : ws.items.length}
              </span>
            ) : null}
          </h2>
        </div>

        <div className="rwb-sp-card rwb-sp-plugin-inventory-card">
          {ws.items.length > 0 && ws.filteredItems.length === 0 ? (
            <div className="rwb-sp-plugin-empty-state is-borderless">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">
                  {`未找到匹配「${ws.pluginQuery.trim()}」的插件或工具`}
                </span>
                <span className="rwb-sp-row-desc">
                  可更换关键词或清空搜索条件查看全部已导入扩展包。
                </span>
              </div>
              <Button
                variant="secondary"
                size="sm"
                data-plugin-action="clear-filter"
                disabled={ws.busy}
                onClick={ws.handleClearFilter}
              >
                清空搜索
              </Button>
            </div>
          ) : ws.items.length === 0 ? (
            <div className="rwb-sp-plugin-empty-state is-borderless">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">尚未导入扩展包</span>
                <span className="rwb-sp-row-desc">
                  导入固定版本 ZIP 后，可逐项查看权限、SHA-256 指纹与组件支持状态。
                </span>
              </div>
            </div>
          ) : (
            <div className="plugin-layout">
              <nav aria-label="插件版本" className="plugin-versions">
                {ws.filteredItems.map((row) => {
                  const badge = resolveVersionBadge(row, ws.isServerMode);
                  const isCurrent = row.digest === ws.displayedItem?.digest;
                  return (
                    <button
                      key={row.digest}
                      type="button"
                      className={`plugin-version${isCurrent ? ' selected' : ''}`}
                      data-plugin-select={row.digest}
                      aria-current={isCurrent ? 'true' : undefined}
                      disabled={ws.busy}
                      onClick={() => ws.handleSelectPlugin(row.digest)}
                    >
                      <strong className="rwb-ellipsis" data-tooltip={row.name}>
                        {row.name}
                      </strong>
                      <span className="rwb-sp-plugin-version-meta">
                        <span>v{row.version}</span>
                        <Badge tone={badge.tone} size="sm">
                          {badge.label}
                        </Badge>
                      </span>
                      <small className="rwb-sp-plugin-version-digest">
                        {row.digest.slice(0, 16)}
                      </small>
                    </button>
                  );
                })}
              </nav>

              <div className="plugin-detail">
                {ws.displayedItem ? (
                  <>
                    <div className="rwb-sp-plugin-detail-head">
                      <div className="rwb-sp-plugin-detail-title-row">
                        <h3>
                          {ws.displayedItem.name}{' '}
                          <span className="rwb-sp-plugin-ver-muted">
                            v{ws.displayedItem.version}
                          </span>
                        </h3>
                        {displayedBadge ? (
                          <Badge tone={displayedBadge.tone} size="sm">
                            {displayedBadge.label}
                          </Badge>
                        ) : null}
                      </div>
                      <div className="plugin-digest">
                        <span>SHA-256</span>
                        <CopyableCode
                          value={ws.displayedItem.digest}
                          label="复制 SHA-256 摘要"
                          toastMessage="已复制 SHA-256 摘要"
                        />
                      </div>
                      <p className="rwb-sp-row-desc">
                        {ws.runtimeItem
                          ? '以下就绪状态来自当前 Host。'
                          : ws.isServerMode
                            ? '此版本是审批仓记录，尚未在当前 Host 发现。'
                            : '发布投影与 DSH 发现分开记录；下一次研究会话会核对原生加载。'}
                      </p>
                    </div>

                    <PluginDetailOverview
                      displayedItem={ws.displayedItem}
                      projected={ws.projected}
                      currentSourcePrefix={ws.currentSourcePrefix}
                      isAdmin={ws.isAdmin}
                      busy={ws.busy}
                      itemPermissions={ws.itemPermissions}
                      activeGrants={ws.activeGrants}
                      allGranted={ws.allGranted}
                      hasOtherEnabledVersion={ws.hasOtherEnabledVersion}
                      onToggleGrant={ws.handleToggleGrant}
                      onSelectAllGrants={ws.handleSelectAllGrants}
                      onReview={ws.handleReview}
                      onLifecycleAction={ws.handleLifecycleAction}
                      onOpenUninstallConfirm={() => ws.setUninstallConfirmOpen(true)}
                    />

                    {/* MCP Component Controls */}
                    {ws.mcpComponents.length > 0 && ws.selectedMCP ? (
                      <section className="rwb-sp-plugin-section" data-plugin-section="mcp">
                        <div className="rwb-sp-plugin-section-head">
                          <h3>此插件的 MCP</h3>
                          <div className="rwb-sp-plugin-inline-control">
                            <span className="rwb-sp-row-desc">组件</span>
                            <TightSelect
                              label="选择 MCP 组件"
                              value={ws.selectedMCP.key}
                              options={ws.mcpComponentOptions}
                              disabled={ws.busy}
                              selectDataAttr={{ 'data-plugin-mcp': '' }}
                              onChange={ws.handleMcpComponentChange}
                            />
                          </div>
                        </div>

                        <p className="rwb-sp-row-desc">
                          包审批、原生安装确认、实际字节/schema
                          审批、启用和会话授权各自保留。macOS 受管本地 MCP 仅开放离线
                          Python，安装包只读、独立临时目录可写，禁止网络、子进程与供应商凭据；其他本地运行方式保持停用。固定远程端点保留原审核流程。服务器
                          OAuth 回调尚未适配；需要 OAuth 的连接保持未就绪。
                        </p>

                        <div className="button-row">
                          <Button
                            variant="secondary"
                            size="sm"
                            data-plugin-action="mcp-preview"
                            disabled={ws.busy || ws.localMCPBlocked || !ws.displayedItem.review}
                            onClick={() => ws.handleMcpSimpleAction('preview')}
                          >
                            生成原生安装预览
                          </Button>
                          <Button
                            variant="secondary"
                            size="sm"
                            data-plugin-action="mcp-probe"
                            disabled={ws.busy || ws.localMCPBlocked}
                            onClick={() => ws.handleMcpSimpleAction('probe')}
                          >
                            探测已安装组件
                          </Button>
                          <Button
                            variant="secondary"
                            size="sm"
                            data-plugin-action="mcp-status"
                            disabled={ws.busy}
                            onClick={() => ws.handleMcpSimpleAction('status')}
                          >
                            查看当前工具与审批快照
                          </Button>
                          <Button
                            variant="secondary"
                            size="sm"
                            data-plugin-action="mcp-enable"
                            disabled={ws.busy || ws.localMCPBlocked}
                            onClick={() => ws.handleMcpSimpleAction('enable')}
                          >
                            空闲时启用 MCP
                          </Button>
                          <Button
                            variant="danger"
                            size="sm"
                            data-plugin-action="mcp-disable"
                            disabled={ws.busy}
                            onClick={() => ws.handleMcpSimpleAction('disable')}
                          >
                            停用 MCP
                          </Button>
                        </div>

                        {/* Fixed Native Install Confirmation Form */}
                        {ws.scopedMcp.mcpPreview && !ws.localMCPBlocked ? (
                          <form
                            data-plugin-mcp-install=""
                            className="rwb-sp-plugin-subform"
                            onSubmit={ws.handleMcpInstallSubmit}
                          >
                            <h4>确认此固定安装计划</h4>
                            <details className="rwb-sp-plugin-inspect">
                              <summary>查看固定安装计划</summary>
                              <pre className="rwb-sp-plugin-pre">
                                {JSON.stringify(ws.scopedMcp.mcpPreview.plan, null, 2)}
                              </pre>
                            </details>
                            {asArray<string>(ws.scopedMcp.mcpPreview.plan?.environment_names).map(
                              (envName) => (
                                <label key={envName} className="rwb-sp-plugin-field-label">
                                  <span>{envName}</span>
                                  <SecretInput
                                    name={envName}
                                    autoComplete="off"
                                    required
                                    disabled={ws.busy}
                                  />
                                </label>
                              ),
                            )}
                            <div className="button-row">
                              <Button variant="primary" size="sm" type="submit" disabled={ws.busy}>
                                确认原生安装
                              </Button>
                            </div>
                          </form>
                        ) : null}

                        {/* Installed Snapshot & Tool List */}
                        {ws.scopedMcp.mcpSnapshot ? (
                          <PluginMcpToolsSection
                            mcpSnapshot={ws.scopedMcp.mcpSnapshot}
                            isServerMode={ws.isServerMode}
                            isAdmin={ws.isAdmin}
                            busy={ws.busy}
                            activeFilteredTools={ws.activeFilteredTools}
                            activeTools={ws.activeTools}
                            riskDrafts={ws.riskDrafts}
                            toolSessionDrafts={ws.toolSessionDrafts}
                            sessionOptions={ws.sessionOptions}
                            onReviewSchema={() => ws.handleMcpSimpleAction('review')}
                            onRiskDraftChange={(toolName, val) =>
                              ws.setRiskDrafts((prev) => ({ ...prev, [toolName]: val }))
                            }
                            onClassifyTool={ws.handleMcpClassify}
                            onToolSessionDraftChange={(toolName, val) =>
                              ws.setToolSessionDrafts((prev) => ({ ...prev, [toolName]: val }))
                            }
                            onAuthorizeToolSubmit={ws.handleAuthorizeToolSubmit}
                          />
                        ) : null}
                      </section>
                    ) : null}

                    {/* Personal MCP Credentials & Fixed Sample Evaluation */}
                    {ws.selectedMCP?.credential_support ? (
                      <PluginCredentialsEvalSection
                        scopedMcp={ws.scopedMcp}
                        busy={ws.busy}
                        evalSessionId={ws.evalSessionId}
                        evalConfirmed={ws.evalConfirmed}
                        sessionOptions={ws.sessionOptions}
                        onCredentialAction={ws.handleCredentialAction}
                        onCredentialSaveSubmit={ws.handleCredentialSaveSubmit}
                        onEvaluationCutoffChange={(cutoff) =>
                          ws.setMcpState((prev) => ({ ...prev, mcpEvaluationCutoff: cutoff }))
                        }
                        onEvaluationPreviewSubmit={ws.handleEvaluationPreviewSubmit}
                        onEvaluationCall={ws.handleEvaluationCall}
                        onEvalSessionIdChange={ws.setEvalSessionId}
                        onEvalConfirmedChange={ws.setEvalConfirmed}
                        onEvaluationAuthorizeSubmit={ws.handleEvaluationAuthorizeSubmit}
                      />
                    ) : null}

                    {/* Pending Tool Call Approvals */}
                    {ws.mcpComponents.length > 0 ? (
                      <PluginCallApprovalsSection
                        approvalSessionId={ws.scopedMcp.approvalSessionId}
                        sessionOptions={ws.sessionOptions}
                        pendingSessionApprovals={ws.pendingSessionApprovals}
                        busy={ws.busy}
                        onApprovalSessionChange={ws.handleApprovalSessionChange}
                        onRefreshApprovals={ws.handleRefreshApprovals}
                        onDecideApproval={ws.handleDecideApproval}
                      />
                    ) : null}
                  </>
                ) : null}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Group 3: Server Admin Pending Personal MCP Native Snapshot Queue */}
      {ws.isServerMode && ws.isAdmin ? (
        <PluginPendingReviewsSection
          pending={ws.pending}
          busy={ws.busy}
          onApproveNativeReview={ws.handleApproveNativeReview}
        />
      ) : null}

      {/* Uninstall Confirmation GlassModal */}
      <GlassModal
        open={ws.uninstallConfirmOpen}
        size="sm"
        title="卸载扩展包版本"
        onClose={() => ws.setUninstallConfirmOpen(false)}
        footer={
          <div className="button-row">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => ws.setUninstallConfirmOpen(false)}
              disabled={ws.busy}
            >
              取消
            </Button>
            <Button
              variant="danger"
              size="sm"
              data-plugin-action="uninstall-confirm"
              onClick={ws.handleConfirmUninstall}
              disabled={ws.busy}
            >
              卸载
            </Button>
          </div>
        }
      >
        <p className="rwb-sp-row-desc">
          确定卸载 {ws.displayedItem?.name} v{ws.displayedItem?.version}（
          <code>{ws.displayedItem?.digest.slice(0, 16)}</code>
          ）？此操作会移除该版本记录与审批投影。
        </p>
      </GlassModal>
    </section>
  );
}
