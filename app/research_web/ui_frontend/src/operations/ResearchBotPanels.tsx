import { Button, Field, Select, StatusBanner } from '../components';
import { sanitizeHref } from '../workspace-utils';
import type {
  OperationsWorkspaceProps,
  ResearchBotDraftModel,
  ResearchBotItemModel,
  WorkspaceOption,
} from '../workspace-types';
import { BOT_AVATARS } from './shared';

type ResearchBotHistory = NonNullable<
  NonNullable<OperationsWorkspaceProps['researchBots']>['history']
>;

export function ResearchBotCoreFields({
  draftState,
  busy,
  modelOptions,
  onUpdateDraft,
}: {
  draftState: ResearchBotDraftModel;
  busy: boolean;
  modelOptions: WorkspaceOption[];
  onUpdateDraft: (patch: Partial<ResearchBotDraftModel>) => void;
}) {
  return (
    <>
      <div className="rwb-ops-form-grid">
        <Field id="bot-name" label="名称" required>
          {(attrs) => (
            <input
              {...attrs}
              name="name"
              required
              maxLength={80}
              disabled={busy}
              value={draftState.name}
              onChange={(e) => onUpdateDraft({ name: e.currentTarget.value })}
            />
          )}
        </Field>
        <Field id="bot-avatar" label="头像">
          {(attrs) => (
            <Select
              {...attrs}
              name="avatar"
              disabled={busy}
              value={draftState.avatar}
              onChange={(e) => onUpdateDraft({ avatar: e.currentTarget.value })}
            >
              {Object.entries(BOT_AVATARS).map(([id, iconChar]) => (
                <option key={id} value={id}>
                  {iconChar} {id}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field id="bot-color" label="颜色">
          {(attrs) => (
            <input
              {...attrs}
              type="color"
              name="color"
              disabled={busy}
              value={draftState.color}
              onChange={(e) => onUpdateDraft({ color: e.currentTarget.value })}
            />
          )}
        </Field>
        <Field id="bot-interval" label="检查间隔（分钟）" required>
          {(attrs) => (
            <input
              {...attrs}
              type="number"
              min={5}
              max={1440}
              name="interval_minutes"
              required
              disabled={busy}
              value={draftState.intervalMinutes}
              onChange={(e) =>
                onUpdateDraft({ intervalMinutes: Number(e.currentTarget.value) || 30 })
              }
            />
          )}
        </Field>
      </div>

      <Field id="bot-objective" label="研究目标" required>
        {(attrs) => (
          <textarea
            {...attrs}
            name="objective"
            rows={3}
            maxLength={3000}
            required
            disabled={busy}
            value={draftState.objective}
            onChange={(e) => onUpdateDraft({ objective: e.currentTarget.value })}
          />
        )}
      </Field>

      <div className="rwb-ops-form-grid">
        <Field id="bot-keywords" label="关键词（逗号分隔）">
          {(attrs) => (
            <input
              {...attrs}
              name="keywords"
              disabled={busy}
              value={draftState.keywordsText}
              onChange={(e) => onUpdateDraft({ keywordsText: e.currentTarget.value })}
            />
          )}
        </Field>
        <Field id="bot-watchlist" label="观察标的代码（逗号分隔）">
          {(attrs) => (
            <input
              {...attrs}
              name="watchlist"
              disabled={busy}
              value={draftState.watchlistText}
              onChange={(e) => onUpdateDraft({ watchlistText: e.currentTarget.value })}
            />
          )}
        </Field>
      </div>

      <Field id="bot-model" label="分析模型" required>
        {(attrs) => (
          <Select
            {...attrs}
            name="model"
            required
            disabled={busy}
            value={draftState.model}
            onChange={(e) => onUpdateDraft({ model: e.currentTarget.value })}
          >
            {modelOptions.map((opt) => (
              <option key={opt.value} value={opt.value} disabled={opt.disabled}>
                {opt.label}
              </option>
            ))}
          </Select>
        )}
      </Field>
    </>
  );
}

export function ResearchBotLatestResult({
  latestRun,
}: {
  latestRun: ResearchBotItemModel['latestRun'];
}) {
  if (!latestRun) return null;
  return (
    <>
      {latestRun.botResult ? (
        <div className="rwb-bot-result">
          <strong>{latestRun.botResult.headline}</strong>
          <p>{latestRun.botResult.judgment}</p>
          <p className="small">
            研判：{latestRun.botResult.signal} · 置信度：
            {latestRun.botResult.confidence ?? '未提供'}（非收益概率）
          </p>
          <p className="small">
            观察条件：{latestRun.botResult.buyZone || '未提供'} · 失效条件：
            {latestRun.botResult.sellZone || '未提供'}
          </p>
          {latestRun.botResult.risks?.length ? (
            <p className="small">风险：{latestRun.botResult.risks.join('；')}</p>
          ) : null}
          {latestRun.botResult.triggers?.length ? (
            <p className="small">下一验证点：{latestRun.botResult.triggers.join('；')}</p>
          ) : null}
        </div>
      ) : latestRun.summary ? (
        <p className="small rwb-bot-summary">{latestRun.summary}</p>
      ) : null}
      {latestRun.failureCode ? (
        <StatusBanner tone="danger">
          {latestRun.failureCode}；请检查原运行记录。
        </StatusBanner>
      ) : null}
    </>
  );
}

export function ResearchBotHistorySection({
  history,
  onClose,
  onOlder,
}: {
  history: ResearchBotHistory;
  onClose?: () => void;
  onOlder?: () => void;
}) {
  return (
    <section
      className="rwb-sp-ops-section rwb-bot-history-section"
      aria-label={`运行历史与来源 · ${history.botName}`}
    >
      <div className="rwb-sp-ops-sec-head">
        <h2 className="rwb-sp-ops-sec-title">{`运行历史与来源 · ${history.botName}`}</h2>
        <Button size="sm" variant="ghost" data-bot-close-history="" onClick={() => onClose?.()}>
          关闭
        </Button>
      </div>
      {history.error ? <StatusBanner tone="danger">{history.error}</StatusBanner> : null}
      {!history.items.length && !history.loading && !history.error ? (
        <p className="muted">暂无运行历史。</p>
      ) : null}
      <div className="rwb-bot-history-list">
        {history.items.map((run) => {
          const sessionHref = run.sessionId
            ? sanitizeHref(`#/claw?session=${encodeURIComponent(run.sessionId)}`)
            : undefined;
          return (
            <article key={run.id} className="rwb-bot-history-item">
              <header>
                <strong>{run.statusLabel}</strong>
                <span className="muted small">
                  {run.timestampLabel} · {run.trigger} · 定义v{run.definitionVersion}
                </span>
              </header>
              {sessionHref ? (
                <a className="text-button" href={sessionHref}>
                  查看原研究会话
                </a>
              ) : null}
              {run.summary ? <p className="small">{run.summary}</p> : null}
              {run.evidenceJson ? (
                <details className="rwb-ops-details">
                  <summary>本次冻结资讯与技能</summary>
                  <pre className="rwb-ops-pre">{run.evidenceJson}</pre>
                </details>
              ) : null}
            </article>
          );
        })}
      </div>
      {history.loading ? (
        <p role="status" className="muted small">
          读取历史…
        </p>
      ) : null}
      {history.nextBefore ? (
        <div className="button-row">
          <Button
            size="sm"
            data-bot-older-history=""
            disabled={Boolean(history.loading)}
            onClick={() => onOlder?.()}
          >
            加载更早
          </Button>
        </div>
      ) : null}
    </section>
  );
}
