import { Button } from '../../components';

export interface ResearchBasketBarProps {
  count: number;
  onHandoff: () => void;
  onClear: () => void;
}

export function ResearchBasketBar({
  count,
  onHandoff,
  onClear,
}: ResearchBasketBarProps) {
  if (count <= 0) return null;
  return (
    <div
      className="rwb-res-batch-bar rwb-res-basket-bar"
      role="region"
      aria-label="多文档研报对比篮"
      data-res-basket-bar="true"
    >
      <div className="rwb-res-basket-meta">
        <span className="rwb-res-batch-text">
          已选 <strong className="rwb-res-mono">{count}/5</strong> 篇
        </span>
        <span className="rwb-res-basket-hint">支持跨研报 / 纪要 / 公告 / 公众号 / 论文混选</span>
      </div>
      <div className="rwb-res-batch-actions">
        <Button
          variant="primary"
          size="sm"
          data-res-basket-handoff="true"
          onClick={onHandoff}
        >
          带入 FinGPT 联合深研
        </Button>
        <Button variant="ghost" size="sm" onClick={onClear}>
          清空
        </Button>
      </div>
    </div>
  );
}
