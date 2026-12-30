export const rsiStages = {
  evidence: '原文证据',
  coverage: '数据核验',
  reproduction: '策略复现',
  review: '研究验收',
  backtest: '账户回测',
  simulation: '模拟运行',
  improvement: '策略改进',
  inbox: '独立复核',
  controls: '全局急停',
} as const;
export type Stage = keyof typeof rsiStages;
export function stageUrl(stage: Stage, draft = '') {
  return `#/fingpt?view=projects&rsi=${stage}${draft ? `&draft_id=${encodeURIComponent(draft)}` : ''}`;
}
