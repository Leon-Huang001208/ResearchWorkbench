import { Badge, Button } from '../../components';
import { asArray, resolveSupportTone, withBase } from './helpers';
import {
  PLUGIN_REASON_LABELS,
  PLUGIN_SUPPORT_LABELS,
  type PluginComponent,
  type PluginFileEntry,
  type PluginItem,
} from './types';

export interface PluginDetailOverviewProps {
  displayedItem: PluginItem;
  projected?: PluginItem;
  currentSourcePrefix: string;
  isAdmin: boolean;
  busy: boolean;
  itemPermissions: string[];
  activeGrants: Set<string>;
  allGranted: boolean;
  hasOtherEnabledVersion: boolean;
  onToggleGrant: (grant: string, checked: boolean) => void;
  onSelectAllGrants: () => void;
  onReview: () => void;
  onLifecycleAction: (action: 'enable' | 'disable') => void;
  onOpenUninstallConfirm: () => void;
}

export function PluginDetailOverview({
  displayedItem,
  projected,
  currentSourcePrefix,
  isAdmin,
  busy,
  itemPermissions,
  activeGrants,
  allGranted,
  hasOtherEnabledVersion,
  onToggleGrant,
  onSelectAllGrants,
  onReview,
  onLifecycleAction,
  onOpenUninstallConfirm,
}: PluginDetailOverviewProps) {
  return (
    <>
      {/* Component Support Table */}
      <div className="rwb-sp-plugin-table-wrap">
        <table className="plugin-components">
          <thead>
            <tr>
              <th>组件</th>
              <th>兼容程度</th>
              <th>当前执行状态</th>
            </tr>
          </thead>
          <tbody>
            {asArray<PluginComponent>(projected?.components).map((component) => {
              const supportLabel =
                (component.support && PLUGIN_SUPPORT_LABELS[component.support]) || '未知';
              const reasonText = component.ready
                ? 'Host 已加载并授权'
                : (component.reason && PLUGIN_REASON_LABELS[component.reason]) ||
                  component.reason ||
                  '尚未就绪';
              return (
                <tr key={`${component.kind}:${component.key}`}>
                  <td>
                    <code>
                      {component.kind} / {component.key}
                    </code>
                  </td>
                  <td>
                    <Badge tone={resolveSupportTone(component.support)} size="sm">
                      {supportLabel}
                    </Badge>
                  </td>
                  <td>
                    <span data-plugin-reason={component.reason || ''}>{reasonText}</span>
                    {component.issues && component.issues.length > 0 ? (
                      <ul className="rwb-sp-plugin-issues">
                        {component.issues.map((issue, idx) => (
                          <li key={`${issue.code}-${idx}`}>
                            {issue.code}：{issue.message}
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Raw File Inventory */}
      <details className="rwb-sp-plugin-inspect">
        <summary>
          检查原始文件与内容摘要（
          {asArray<PluginFileEntry>(displayedItem.file_inventory).length} 个）
        </summary>
        <ul className="plugin-files">
          {asArray<PluginFileEntry>(displayedItem.file_inventory).map((file) => {
            const safePath = String(file.path || '')
              .split('/')
              .map(encodeURIComponent)
              .join('/');
            const href = withBase(
              `${currentSourcePrefix}/${displayedItem.digest}/files/${safePath}`,
            );
            return (
              <li key={`${file.path}-${file.sha256}`}>
                <a href={href} download>
                  {file.path}
                </a>{' '}
                · {String(file.bytes ?? '')} B <code>{file.sha256}</code>
              </li>
            );
          })}
        </ul>
      </details>

      {/* Admin Permissions & Lifecycle */}
      {isAdmin ? (
        <>
          <section
            className="rwb-sp-plugin-section rwb-sp-plugin-grants"
            aria-label="本版本请求的权限"
          >
            <h4>本版本请求的权限</h4>
            {itemPermissions.length > 0 ? (
              <div className="rwb-sp-plugin-grant-list">
                {itemPermissions.map((grant, index) => (
                  <label key={grant} className="plugin-grant">
                    <input
                      type="checkbox"
                      data-plugin-grant={String(index)}
                      checked={activeGrants.has(grant)}
                      disabled={busy}
                      onChange={(event) => onToggleGrant(grant, event.target.checked)}
                    />
                    <code>{grant}</code>
                  </label>
                ))}
              </div>
            ) : (
              <p className="rwb-sp-row-desc">此包没有可执行组件权限。</p>
            )}
            <div className="button-row">
              <Button
                variant="secondary"
                size="sm"
                data-plugin-action="select-grants"
                disabled={busy}
                onClick={onSelectAllGrants}
              >
                选择本版本全部权限
              </Button>
              <Button
                variant="primary"
                size="sm"
                data-plugin-action="review"
                disabled={busy || !allGranted}
                onClick={onReview}
              >
                审核并授权所选权限
              </Button>
            </div>
            <p className="rwb-sp-row-desc">
              授权绑定本包摘要与全部权限。版本、脚本、依赖或新权限变化需要重新审核；安装不会运行包内安装脚本。
            </p>
          </section>

          <div className="button-row rwb-sp-plugin-lifecycle-row">
            <Button
              variant="primary"
              size="sm"
              data-plugin-action="enable"
              disabled={busy || !displayedItem.review}
              onClick={() => onLifecycleAction('enable')}
            >
              {hasOtherEnabledVersion ? '回滚到此已审版本' : '启用此已审版本'}
            </Button>
            <Button
              variant="secondary"
              size="sm"
              data-plugin-action="disable"
              disabled={busy || !(displayedItem.approved_for_sessions || displayedItem.enabled)}
              onClick={() => onLifecycleAction('disable')}
            >
              撤权并停用
            </Button>
            <Button
              variant="danger"
              size="sm"
              data-plugin-action="uninstall"
              disabled={busy}
              onClick={onOpenUninstallConfirm}
            >
              卸载本版本
            </Button>
          </div>
        </>
      ) : null}
    </>
  );
}
