import { Button } from '../../components';
import type { PluginPendingReview } from './types';

export interface PluginPendingReviewsSectionProps {
  pending: PluginPendingReview[];
  busy: boolean;
  onApproveNativeReview: (reviewId: string) => void;
}

export function PluginPendingReviewsSection({
  pending,
  busy,
  onApproveNativeReview,
}: PluginPendingReviewsSectionProps) {
  return (
    <div className="rwb-sp-group" data-plugin-section="pending">
      <div className="rwb-sp-group-header">
        <h2 className="rwb-sp-group-title">
          待审的个人 MCP 实际快照
          {pending.length > 0 ? <span className="rwb-sp-group-count">{pending.length}</span> : null}
        </h2>
      </div>
      <div className="rwb-sp-card">
        {pending.length > 0 ? (
          pending.map((review) => (
            <div key={review.id} className="rwb-sp-row rwb-sp-plugin-row rwb-sp-row-stacked">
              <div className="rwb-sp-row-top">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">
                    用户 {review.owner} · {review.component}
                  </span>
                </div>
                <div className="rwb-sp-row-control">
                  <Button
                    variant="primary"
                    size="sm"
                    data-plugin-action="approve-native"
                    data-review={review.id}
                    disabled={busy}
                    onClick={() => onApproveNativeReview(review.id)}
                  >
                    批准这份固定快照
                  </Button>
                </div>
              </div>
              <details className="rwb-sp-plugin-inspect">
                <summary>查看个人 MCP 快照</summary>
                <pre className="rwb-sp-plugin-pre">{JSON.stringify(review.snapshot, null, 2)}</pre>
              </details>
            </div>
          ))
        ) : (
          <div className="rwb-sp-plugin-empty-state is-borderless">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">暂无待审快照</span>
              <span className="rwb-sp-row-desc">
                用户探测组件后，由服务器生成锁定用户和安装的待审记录。
              </span>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
