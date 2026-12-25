import type { ReactNode } from 'react';
import { Badge, Button, StateView } from '../../components';
import type { DataHubModuleId, SourceCatalogEntry } from '../types';

export interface SourcesModuleProps {
  sourceEntries: SourceCatalogEntry[];
  sourcesContent?: ReactNode;
  onJumpModule: (moduleId: DataHubModuleId) => void;
}

function healthTone(health: string, callable: boolean): 'success' | 'warning' | 'danger' | 'neutral' {
  if (health === 'unavailable') return 'danger';
  if (health === 'degraded') return 'warning';
  if (callable || health === 'healthy') return 'success';
  return 'neutral';
}

function healthLabel(health: string, callable: boolean): string {
  if (health === 'unavailable') return '不可用';
  if (health === 'degraded') return '降级';
  if (health === 'healthy') return '健康';
  if (health === 'checking') return '检测中';
  return callable ? '可调用（未探测）' : '未探测';
}

export function SourcesModule({ sourceEntries, sourcesContent, onJumpModule }: SourcesModuleProps) {
  return (
    <div className="rwb-dhc-section" data-datahub-module="sources">
      {sourcesContent ? <div data-datahub-sources-native-host="">{sourcesContent}</div> : null}

      <section className="rwb-dhc-section" aria-label="凭据就绪、限额与支持域清单">
        <div className="rwb-dhc-section-head">
          <h3 className="rwb-dhc-section-title">
            <span>连接就绪、配额披露与支持研究域</span>
            <span className="rwb-dhc-section-meta rwb-dhc-num">{sourceEntries.length} 个来源</span>
          </h3>
          <Button variant="ghost" size="sm" onClick={() => onJumpModule('catalog')}>
            在目录中对比
          </Button>
        </div>

        <p className="rwb-dhc-subtitle" data-sources-secret-safety-note="">
          安全边界：本视图仅显示配置项键名与凭据就绪状态，绝不回传、缓存或展示任何密钥明文。
        </p>

        {sourceEntries.length === 0 ? (
          <StateView variant="empty" title="暂无已加载的来源元数据">
            刷新页面或检查 DataHub 目录接口后查看各供应商连接就绪状态。
          </StateView>
        ) : (
          <div className="rwb-dhc-table-scroll">
            <table className="rwb-dhc-table" data-sources-readiness-table="">
              <thead>
                <tr>
                  <th>数据源</th>
                  <th>凭据就绪（零密钥泄露）</th>
                  <th>连接状态</th>
                  <th>配额 / 计费披露</th>
                  <th>支持研究域</th>
                </tr>
              </thead>
              <tbody>
                {sourceEntries.map((src) => (
                  <tr key={src.id} data-source-row={src.id}>
                    <td>
                      <div className="rwb-dhc-list-title">{src.name}</div>
                      <div className="rwb-dhc-mono">{src.id}</div>
                    </td>
                    <td>
                      <Badge
                        tone={src.authType === 'none' || src.secretConfigured ? 'success' : 'warning'}
                        size="sm"
                      >
                        {src.authType === 'none'
                          ? '免凭据'
                          : src.secretConfigured
                            ? '凭据已配置'
                            : '待配置凭据'}
                      </Badge>
                      {src.configKeys.length > 0 ? (
                        <div className="rwb-dhc-subtitle rwb-dhc-mono">
                          键名：{src.configKeys.join(', ')}
                        </div>
                      ) : null}
                    </td>
                    <td>
                      <Badge tone={healthTone(src.health, src.callable)} size="sm">
                        {healthLabel(src.health, src.callable)}
                      </Badge>
                      {typeof src.durationMs === 'number' ? (
                        <div className="rwb-dhc-subtitle rwb-dhc-num">{src.durationMs} ms</div>
                      ) : null}
                    </td>
                    <td>
                      <span className="rwb-dhc-list-desc">{src.rateQuotaNote}</span>
                    </td>
                    <td>
                      <span className="rwb-dhc-list-desc">
                        {src.supportedDomains.length > 0
                          ? src.supportedDomains.join('、')
                          : src.markets.join('、') || '--'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
