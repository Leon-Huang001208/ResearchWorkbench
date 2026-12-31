import React, { useEffect, useRef, useState } from 'react';
import { Badge, Button, GlassModal, Select, StatusBanner } from '../components';
import type { MCPServerDialogModel } from '../workspace-types';

export function MCPServerModal({
  dialog,
  onClose,
  onInstallAction,
  onToolPolicySubmit,
}: {
  dialog: MCPServerDialogModel;
  onClose: () => void;
  onInstallAction?: (action: string, payload?: Record<string, unknown>) => void;
  onToolPolicySubmit?: (
    toolName: string,
    payload: { riskTier: string; allowUnattended: boolean },
  ) => void;
}) {
  const [selectedTarget, setSelectedTarget] = useState(dialog.selectedTarget || '');
  const [confirmed, setConfirmed] = useState(false);
  const envRefs = useRef<Record<string, HTMLInputElement | null>>({});

  useEffect(() => {
    setSelectedTarget(dialog.selectedTarget || '');
    setConfirmed(false);
  }, [dialog.registryId, dialog.name, dialog.version, dialog.selectedTarget]);

  const activeTarget = dialog.selectedTarget || selectedTarget;

  return (
    <GlassModal
      open
      size="lg"
      className="capability-preview-dialog mcp-server-dialog"
      title={dialog.title || dialog.name}
      onClose={onClose}
      footer={
        <div className="rwb-action-row">
          <Button data-mcp-detail-close="" onClick={onClose}>
            关闭
          </Button>
          {dialog.targets.length && !dialog.preview && dialog.installStatus !== 'installed' ? (
            <Button
              variant="primary"
              data-mcp-install-preview=""
              disabled={dialog.runtimeAvailable === false || !activeTarget || Boolean(dialog.busy)}
              onClick={() => onInstallAction?.('preview', { target: activeTarget })}
            >
              {dialog.busy === 'preview' ? '解析中…' : '生成完整安装预览'}
            </Button>
          ) : null}
        </div>
      }
    >
      <div className="rwb-stack-sm">
        <div className="rwb-action-row">
          <Badge size="sm">{`${dialog.registryId} · ${dialog.name} · ${dialog.version}`}</Badge>
          <Badge tone={dialog.targets.length ? 'success' : 'danger'} size="sm">
            {dialog.targets.length ? '存在已审查安装目标' : '没有可安装目标'}
          </Badge>
        </div>

        {dialog.stale ? (
          <StatusBanner tone="warning">
            正在显示详情离线缓存{dialog.failureCode ? ` · ${dialog.failureCode}` : ''}。
          </StatusBanner>
        ) : null}

        <p>{dialog.description || '未提供说明'}</p>

        <dl className="rwb-detail-facts">
          <div>
            <dt>版本状态</dt>
            <dd>
              {dialog.status}
              {dialog.isLatest ? ' · 当前版本' : ''}
            </dd>
          </div>
          <div>
            <dt>包与制品</dt>
            <dd>{dialog.packageFacts.join('；') || '未声明'}</dd>
          </div>
          <div>
            <dt>远程传输</dt>
            <dd>{dialog.remoteFacts.join('；') || '未声明'}</dd>
          </div>
          <div>
            <dt>源码仓库</dt>
            <dd>{dialog.repository || '未声明'}</dd>
          </div>
          <div>
            <dt>支持与验证</dt>
            <dd>{dialog.supportReason}</dd>
          </div>
        </dl>

        <ol className="mcp-install-status" aria-label="MCP 生命周期状态">
          <li className={dialog.installStatus === 'installed' ? 'complete' : ''}>
            <span>1</span>
            <div>
              <strong>安装记录</strong>
              <small>
                {dialog.installStatus === 'installed'
                  ? '已安装'
                  : dialog.preview
                    ? '待确认'
                    : '未安装'}
              </small>
            </div>
          </li>
          <li className={dialog.probeStatus === 'ready' ? 'complete' : ''}>
            <span>2</span>
            <div>
              <strong>健康探测</strong>
              <small>
                {dialog.probeStatus === 'ready'
                  ? '已通过'
                  : dialog.probeStatus === 'failed'
                    ? '失败'
                    : '未执行'}
              </small>
            </div>
          </li>
          <li className={dialog.enableStatus === 'enabled' ? 'complete' : ''}>
            <span>3</span>
            <div>
              <strong>运行时启用</strong>
              <small>{dialog.enableStatus === 'enabled' ? '已启用' : '未启用'}</small>
            </div>
          </li>
          <li className={dialog.authorizationStatus === 'authorized' ? 'complete' : ''}>
            <span>4</span>
            <div>
              <strong>研究授权</strong>
              <small>{dialog.authorizationStatus === 'authorized' ? '已授权' : '未授权'}</small>
            </div>
          </li>
        </ol>

        {dialog.error && !dialog.preview ? (
          <StatusBanner tone="danger">{dialog.error}</StatusBanner>
        ) : null}

        {dialog.installStatus !== 'installed' ? (
          <fieldset className="mcp-install-targets">
            <legend>选择一个已审查目标</legend>
            {dialog.targets.length ? (
              dialog.targets.map((target) => (
                <label
                  key={target.value}
                  className={`mcp-install-target${activeTarget === target.value ? ' selected' : ''}`}
                >
                  <input
                    type="radio"
                    name="mcp-install-target"
                    value={target.value}
                    data-mcp-install-target=""
                    checked={activeTarget === target.value}
                    disabled={target.disabled}
                    onChange={() => {
                      setSelectedTarget(target.value);
                      onInstallAction?.('selectTarget', { target: target.value });
                    }}
                  />
                  <span>
                    <strong>{target.title}</strong>
                    <small>{target.subtitle}</small>
                  </span>
                </label>
              ))
            ) : (
              <StatusBanner tone="warning">
                此版本没有客户端可安装的固定本地包或 Streamable HTTP 目标。
              </StatusBanner>
            )}
          </fieldset>
        ) : null}

        {dialog.preview ? (
          <form
            className="mcp-install-confirmation"
            data-mcp-install-form=""
            onSubmit={(e) => {
              e.preventDefault();
              const envValues: Record<string, string> = {};
              for (const envVar of dialog.preview?.environmentVars || []) {
                const input = envRefs.current[envVar.name];
                if (input) {
                  envValues[envVar.name] = input.value;
                  input.value = '';
                }
              }
              onInstallAction?.('confirm', { confirmed, environmentValues: envValues });
            }}
          >
            <h4>核对完整安装摘要</h4>
            <p className="rwb-muted-sm">
              来源：{dialog.preview.source} · 版本：{dialog.preview.version} · SHA-256：
              <code>{dialog.preview.summarySha256}</code>
            </p>
            <section className="rwb-editor-section" aria-label="运行命令参数">
              <strong>运行 argv（逐项原样展示）</strong>
              {dialog.preview.argv.length ? (
                <ul className="rwb-resource-list">
                  {dialog.preview.argv.map((arg, idx) => (
                    <li key={`argv-${idx}`}>
                      <code>{arg}</code>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rwb-muted-sm">远程目标无本地 argv</p>
              )}
            </section>
            <section className="rwb-editor-section" aria-label="安装命令参数">
              <strong>安装 argv（逐项原样展示）</strong>
              {dialog.preview.installArgv.length ? (
                <ul className="rwb-resource-list">
                  {dialog.preview.installArgv.map((arg, idx) => (
                    <li key={`install-argv-${idx}`}>
                      <code>{arg}</code>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rwb-muted-sm">远程目标不执行本地安装命令</p>
              )}
            </section>
            <section className="rwb-editor-section" aria-label="已验证制品">
              <strong>全部已验证制品</strong>
              {dialog.preview.artifacts.length ? (
                <ul className="rwb-resource-list">
                  {dialog.preview.artifacts.map((art, idx) => (
                    <li key={`artifact-${idx}`}>
                      <div>
                        <strong>{art.name || art.filename || '制品'}</strong>
                        <p className="rwb-muted-sm">
                          {art.version ? `v${art.version} · ` : ''}
                          {art.sizeLabel || '大小未知'}
                        </p>
                      </div>
                      <code>{art.sha256 || art.integrity || '未声明哈希'}</code>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rwb-muted-sm">无外部制品记录</p>
              )}
            </section>
            {dialog.preview.environmentVars.map((envVar) => (
              <label key={envVar.name} className="rwb-field">
                <span>
                  {envVar.name}
                  {envVar.isSecret ? '（秘密）' : ''}
                </span>
                <input
                  ref={(el) => {
                    envRefs.current[envVar.name] = el;
                  }}
                  type={envVar.isSecret ? 'password' : 'text'}
                  name={envVar.name}
                  data-mcp-env-value=""
                  data-mcp-env-name={envVar.name}
                  autoComplete="off"
                  spellCheck={false}
                  required
                />
              </label>
            ))}
            <label className="rwb-check-label">
              <input
                type="checkbox"
                data-mcp-install-confirm=""
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
              />
              <span>我已核对完整命令、固定版本、来源、全部哈希和环境变量名称，并确认安装。</span>
            </label>
            <div className="rwb-action-row">
              <Button
                data-mcp-install-reset=""
                disabled={Boolean(dialog.busy)}
                onClick={() => onInstallAction?.('reset')}
              >
                返回重选
              </Button>
              <Button
                type="submit"
                variant="primary"
                data-mcp-install-confirm-action=""
                disabled={Boolean(dialog.busy)}
              >
                {dialog.busy === 'install' ? '安装中…' : '确认并安装'}
              </Button>
            </div>
          </form>
        ) : null}

        {dialog.installStatus === 'installed' ? (
          <div className="mcp-installed-actions">
            <StatusBanner tone="success">
              安装记录已保存。不会自动探测、启用或授予研究权限。
            </StatusBanner>
            <div className="rwb-action-row">
              <Button
                data-mcp-install-probe={dialog.installationId}
                disabled={Boolean(dialog.busy)}
                onClick={() => onInstallAction?.('probe')}
              >
                {dialog.busy === 'probe' ? '探测中…' : '运行健康探测'}
              </Button>
              {dialog.enableStatus === 'enabled' ? (
                <Button
                  data-mcp-install-disable={dialog.installationId}
                  disabled={Boolean(dialog.busy)}
                  onClick={() => onInstallAction?.('disable')}
                >
                  {dialog.busy === 'disable' ? '停用中…' : '停用 Runtime'}
                </Button>
              ) : (
                <Button
                  variant="primary"
                  data-mcp-install-enable={dialog.installationId}
                  disabled={Boolean(dialog.busy) || dialog.probeStatus !== 'ready'}
                  onClick={() => onInstallAction?.('enable')}
                >
                  {dialog.busy === 'enable' ? '启用中…' : '启用 Runtime'}
                </Button>
              )}
              {(dialog as MCPServerDialogModel & { isRemote?: boolean; installType?: string; oauthSupported?: boolean }).isRemote ||
              (dialog as MCPServerDialogModel & { installType?: string }).installType === 'remote' ||
              (dialog as MCPServerDialogModel & { oauthSupported?: boolean }).oauthSupported ||
              dialog.preview?.targetKind === 'remote' ||
              (dialog.targets || []).some(
                (t) => t.kind === 'remote' && (!dialog.selectedTarget || dialog.selectedTarget === t.value),
              ) ? (
                <Button
                  data-mcp-oauth-start={dialog.installationId}
                  disabled={Boolean(dialog.busy)}
                  onClick={() => onInstallAction?.('oauth')}
                >
                  {dialog.busy === 'oauth' ? '准备授权…' : '连接 OAuth'}
                </Button>
              ) : null}
              <Button
                variant="danger"
                data-mcp-install-remove={dialog.installationId}
                disabled={Boolean(dialog.busy) || dialog.enableStatus === 'enabled'}
                onClick={() => onInstallAction?.('remove')}
              >
                移除安装
              </Button>
            </div>
            {(dialog.tools || []).map((tool) => (
              <form
                key={tool.name}
                className="mcp-tool-policy"
                data-mcp-tool-policy={tool.name}
                onSubmit={(e) => {
                  e.preventDefault();
                  const data = new FormData(e.currentTarget);
                  onToolPolicySubmit?.(tool.name, {
                    riskTier: String(data.get('risk_tier') || 'external_write_high_risk'),
                    allowUnattended: data.get('allow_unattended') === 'on',
                  });
                }}
              >
                <div className="rwb-section-head">
                  <strong>{tool.name}</strong>
                  <code className="rwb-mono-sm">{tool.schemaSha256 || '未锁定'}</code>
                </div>
                <div className="rwb-action-row">
                  <Select name="risk_tier" defaultValue={tool.riskTier} data-mcp-risk-select="">
                    <option value="read_only">只读</option>
                    <option value="private_data">私有数据</option>
                    <option value="external_write_high_risk">外部写入 / 高风险</option>
                  </Select>
                  <label className="rwb-check-label">
                    <input
                      type="checkbox"
                      name="allow_unattended"
                      defaultChecked={tool.allowUnattended}
                    />
                    <span>允许无人值守只读调用</span>
                  </label>
                  <Button type="submit" size="sm" disabled={Boolean(dialog.busy)}>
                    保存分级
                  </Button>
                  <Button
                    size="sm"
                    data-mcp-authorize-tool={tool.name}
                    disabled={
                      Boolean(dialog.busy) ||
                      !dialog.canAuthorizeSession ||
                      tool.authorized === true
                    }
                    onClick={() => onInstallAction?.('authorizeTool', { toolName: tool.name })}
                  >
                    {tool.authorized ? '当前会话已授权' : '授权当前研究会话'}
                  </Button>
                </div>
              </form>
            ))}
          </div>
        ) : null}
      </div>
    </GlassModal>
  );
}
