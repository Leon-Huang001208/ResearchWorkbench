import { Badge, Button, StateView, StatusBanner } from '../components';
import { SafeMarkdown, sanitizeHref } from '../workspace-utils';
import type { AutomationPlanCard, OperationsWorkspaceProps } from '../workspace-types';
import { InlineMarkdownReport } from './shared';

type ClawViewsModel = NonNullable<OperationsWorkspaceProps['clawViews']>;
type ClawRunItem = NonNullable<ClawViewsModel['runs']>[number];
type ClawCapabilityItem = NonNullable<ClawViewsModel['capabilities']>[number];

export function ClawScheduleTableRows({
  automations,
  busy,
  onAction,
}: {
  automations: AutomationPlanCard[];
  busy: boolean;
  onAction?: OperationsWorkspaceProps['onClawScheduleAction'];
}) {
  if (!automations.length) {
    return (
      <tr>
        <td colSpan={6}>暂无任务。先在会话中说明研究内容和时间。</td>
      </tr>
    );
  }

  return (
    <>
      {automations.map((a) => (
        <tr key={a.id}>
          <td>
            <strong>{a.name}</strong>
            {a.researchStatusLabel ? (
              <details className="rwb-ops-details">
                <summary>研究内容</summary>
                <p className="small">{a.researchStatusLabel}</p>
              </details>
            ) : null}
          </td>
          <td>
            <span>{a.targetId}</span>
            <small className="muted"> · v{a.targetVersion ?? '—'}</small>
          </td>
          <td>{a.scheduleLabel || '—'}</td>
          <td>{a.nextRunAt || '尚未安排'}</td>
          <td>
            <Badge tone={a.enabled ? 'success' : 'neutral'}>
              {a.enabled ? '已启用' : '已停用'}
            </Badge>
          </td>
          <td>
            <div className="button-row">
              <Button
                size="sm"
                data-run-automation={a.id}
                disabled={busy}
                onClick={() => onAction?.('run', a.id)}
              >
                试跑
              </Button>
              <Button
                size="sm"
                data-claw-edit-task={a.id}
                disabled={busy}
                onClick={() => onAction?.('edit-in-chat', a.id)}
              >
                在对话中修改
              </Button>
              <Button
                size="sm"
                data-enable-automation={a.enabled ? undefined : a.id}
                data-disable-automation={a.enabled ? a.id : undefined}
                disabled={busy}
                onClick={() => onAction?.(a.enabled ? 'disable' : 'enable', a.id)}
              >
                {a.enabled ? '停用' : '启用'}
              </Button>
              <Button
                size="sm"
                variant="danger"
                data-delete-automation={a.id}
                disabled={busy}
                onClick={() => onAction?.('delete', a.id)}
              >
                删除
              </Button>
            </div>
          </td>
        </tr>
      ))}
    </>
  );
}

export function ClawScheduleRunsList({
  runs,
  filteredRuns,
  onClearFilter,
}: {
  runs: ClawRunItem[];
  filteredRuns: ClawRunItem[];
  onClearFilter: () => void;
}) {
  if (!runs.length) {
    return <p className="muted">尚无执行记录。</p>;
  }
  if (!filteredRuns.length) {
    return (
      <StateView
        variant="empty"
        title="没有匹配的运行记录"
        action={
          <Button size="sm" onClick={onClearFilter}>
            清空筛选
          </Button>
        }
      >
        <p>试试其他任务名称或状态关键词。</p>
      </StateView>
    );
  }
  return (
    <div className="rwb-claw-runs" aria-label="日程运行记录">
      {filteredRuns.map((r) => {
        const sessionHref = r.sessionId
          ? sanitizeHref(`#/claw?session=${encodeURIComponent(r.sessionId)}`)
          : undefined;
        return (
          <article key={r.id} className="rwb-claw-run-card">
            <header className="rwb-claw-run-header">
              <strong>{r.name}</strong>
              <div className="button-row">
                <Badge tone="neutral">{r.triggerLabel}</Badge>
                <Badge tone="info">{r.statusLabel}</Badge>
              </div>
            </header>
            <p className="muted small">
              来源：Automation {r.automationId} · 定义 {r.versionLabel} · {r.createdAtLabel}
            </p>
            {r.failureCode ? <StatusBanner tone="danger">{r.failureCode}</StatusBanner> : null}
            {r.resultError ? (
              <StatusBanner tone="warning">结果受限：{r.resultError}</StatusBanner>
            ) : null}
            {r.resultText ? (
              <details className="rwb-ops-details">
                <summary>运行结果</summary>
                <SafeMarkdown content={r.resultText} />
              </details>
            ) : null}
            {r.files?.length ? (
              <details className="rwb-ops-details">
                <summary>文件（{r.files.length}）</summary>
                <p className="muted small">
                  来源：执行会话 {r.sessionId || '尚未关联'} · 定义 {r.versionLabel}
                </p>
                {r.files.map((f) => {
                  const safeFileUrl = sanitizeHref(f.url);
                  const safePreviewUrl = sanitizeHref(f.previewUrl);
                  const isInlineMd =
                    /\.md$/i.test(f.name) && Boolean(r.sessionId) && Boolean(safePreviewUrl);
                  return (
                    <div key={f.id} className="rwb-claw-run-file">
                      {safeFileUrl ? (
                        <a className="text-button" href={safeFileUrl}>
                          {f.name}
                        </a>
                      ) : (
                        <span>{f.name}</span>
                      )}
                      {isInlineMd && safePreviewUrl ? (
                        <InlineMarkdownReport name={f.name} url={safePreviewUrl} />
                      ) : null}
                    </div>
                  );
                })}
              </details>
            ) : null}
            {sessionHref ? (
              <a className="rwb-button" data-size="sm" href={sessionHref}>
                查看执行会话与文件
              </a>
            ) : (
              <p className="muted small">执行会话尚未关联。</p>
            )}
          </article>
        );
      })}
    </div>
  );
}

export function ClawSkillsList({
  filteredCapabilities,
  onClearFilter,
  onSkillShortcut,
}: {
  filteredCapabilities: ClawCapabilityItem[];
  onClearFilter: () => void;
  onSkillShortcut?: (skillId: string) => void;
}) {
  if (!filteredCapabilities.length) {
    return (
      <StateView
        variant="empty"
        title="没有匹配的能力"
        action={
          <Button size="sm" onClick={onClearFilter}>
            清空筛选
          </Button>
        }
      >
        <p>试试其他能力名称或关键词。</p>
      </StateView>
    );
  }
  return (
    <div className="rwb-claw-file-grid">
      {filteredCapabilities.map((c) => (
        <article key={c.id} className="rwb-sp-row rwb-claw-project-row">
          <div className="rwb-sp-row-copy">
            <div className="rwb-claw-row-title-line">
              <strong className="rwb-sp-row-title">{c.name}</strong>
              <Badge tone={c.enabled !== false ? 'success' : 'neutral'} size="sm">
                {c.enabled !== false ? '已启用' : '未启用'}
              </Badge>
            </div>
            <span className="rwb-sp-row-desc">{c.description || '无描述'}</span>
          </div>
          <div className="rwb-sp-row-control">
            <Button
              size="sm"
              data-skill-shortcut={c.id}
              disabled={c.enabled === false}
              onClick={() => onSkillShortcut?.(c.id)}
            >
              选择能力
            </Button>
          </div>
        </article>
      ))}
    </div>
  );
}
