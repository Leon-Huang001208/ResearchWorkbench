import { Badge, Button, Field, RefreshButton, Select, StateView } from '../components';
import { ShellIcon } from '../icons';
import { sanitizeHref } from '../workspace-utils';
import type { OperationsWorkspaceProps } from '../workspace-types';

type ClawViewsModel = NonNullable<OperationsWorkspaceProps['clawViews']>;
type ClawProjectSummary = ClawViewsModel['projects'][number];
type ClawProjectDetail = NonNullable<ClawViewsModel['projectDetail']>;
type ClawSessionItem = ClawProjectDetail['sessions'][number];
type ClawDatasetItem = ClawProjectDetail['datasets'][number];

function closeParentDetails(target: HTMLElement | null) {
  target?.closest('details')?.removeAttribute('open');
}

export function ClawProjectHeaderActions({
  detail,
  busy,
  loading,
  newName,
  renameName,
  onNewNameChange,
  onRenameNameChange,
  onNewSession,
  onProjectCreate,
  onProjectRename,
  onProjectArchive,
  onRefresh,
}: {
  detail: ClawProjectDetail | null | undefined;
  busy: boolean;
  loading: boolean;
  newName: string;
  renameName: string;
  onNewNameChange: (value: string) => void;
  onRenameNameChange: (value: string) => void;
  onNewSession?: (projectId: string) => void;
  onProjectCreate?: (name: string) => void;
  onProjectRename?: (projectId: string, name: string) => void;
  onProjectArchive?: (projectId: string, archived: boolean) => void;
  onRefresh?: () => void;
}) {
  return (
    <div className="rwb-projects-v3-actions">
      {detail && !detail.archived ? (
        <Button
          variant="primary"
          size="sm"
          data-claw-new-session={detail.id}
          disabled={busy}
          onClick={() => onNewSession?.(detail.id)}
        >
          <ShellIcon name="plus" className="ui-icon" />
          在项目中新建研究
        </Button>
      ) : detail?.archived ? (
        <Badge tone="warning">已归档</Badge>
      ) : null}

      <details className="rwb-projects-v3-popover" data-claw-project-create-disclosure="">
        <summary className="rwb-button rwb-button-ghost rwb-button-sm rwb-projects-v3-trigger">
          <ShellIcon name="plus" className="ui-icon" />
          <span>新建项目</span>
        </summary>
        <div className="rwb-projects-v3-popover-panel">
          <form
            className="rwb-projects-v3-popover-form"
            data-claw-project-create=""
            onSubmit={(e) => {
              e.preventDefault();
              if (!busy && newName.trim()) {
                onProjectCreate?.(newName.trim());
                closeParentDetails(e.currentTarget);
              }
            }}
          >
            <Field id="claw-project-new-name" label="新项目名称" required>
              {(attrs) => (
                <input
                  {...attrs}
                  className="rwb-input"
                  name="name"
                  placeholder="输入项目名称…"
                  maxLength={120}
                  required
                  disabled={busy}
                  value={newName}
                  onChange={(e) => onNewNameChange(e.currentTarget.value)}
                />
              )}
            </Field>
            <div className="rwb-projects-v3-popover-foot">
              <Button type="submit" size="sm" variant="primary" disabled={busy || !newName.trim()}>
                创建项目
              </Button>
            </div>
          </form>
        </div>
      </details>

      <details className="rwb-projects-v3-popover" data-claw-project-more="">
        <summary
          className="rwb-button rwb-button-ghost rwb-button-sm rwb-projects-v3-icon-trigger"
          aria-label="更多项目操作"
          data-tooltip="更多项目操作"
        >
          <ShellIcon name="more" className="ui-icon" />
        </summary>
        <div className="rwb-projects-v3-popover-panel">
          <div className="rwb-projects-v3-menu-item">
            <RefreshButton
              size="sm"
              label="刷新项目"
              loading={loading}
              disabled={busy}
              data-claw-project-refresh=""
              onClick={() => onRefresh?.()}
            />
          </div>
          {detail && detail.id !== 'default' ? (
            <>
              <form
                className="rwb-projects-v3-popover-form rwb-projects-v3-popover-divider"
                data-claw-project-update={detail.id}
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!busy && renameName.trim()) {
                    onProjectRename?.(detail.id, renameName.trim());
                    closeParentDetails(e.currentTarget);
                  }
                }}
              >
                <Field id="claw-project-name" label="重命名项目" required>
                  {(attrs) => (
                    <input
                      {...attrs}
                      className="rwb-input"
                      name="name"
                      maxLength={120}
                      required
                      disabled={busy}
                      value={renameName}
                      onChange={(e) => onRenameNameChange(e.currentTarget.value)}
                    />
                  )}
                </Field>
                <div className="rwb-projects-v3-popover-foot">
                  <Button type="submit" size="sm" variant="secondary" disabled={busy || !renameName.trim()}>
                    改名
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    data-claw-project-archive={detail.id}
                    data-archived={detail.archived ? 'false' : 'true'}
                    disabled={busy}
                    onClick={(e) => {
                      onProjectArchive?.(detail.id, !detail.archived);
                      closeParentDetails(e.currentTarget);
                    }}
                  >
                    {detail.archived ? '恢复项目' : '归档项目'}
                  </Button>
                </div>
              </form>
            </>
          ) : null}
        </div>
      </details>
    </div>
  );
}

export function ClawProjectSessionsList({
  sessions,
  filteredSessions,
  activeProjects,
  busy,
  onClearFilter,
  onMoveSession,
}: {
  sessions: ClawSessionItem[];
  filteredSessions: ClawSessionItem[];
  activeProjects: ClawProjectSummary[];
  busy: boolean;
  onClearFilter: () => void;
  onMoveSession?: (sessionId: string, projectId: string) => void;
}) {
  if (!sessions.length) {
    return <p className="rwb-projects-v3-empty">当前项目尚无研究会话。</p>;
  }
  if (!filteredSessions.length) {
    return (
      <StateView
        variant="empty"
        title="没有匹配的研究会话"
        action={
          <Button size="sm" onClick={onClearFilter}>
            清空筛选
          </Button>
        }
      >
        <p>试试其他会话关键词。</p>
      </StateView>
    );
  }
  return (
    <div className="rwb-claw-file-grid">
      {filteredSessions.map((s) => {
        const safeSessionHref = sanitizeHref(s.href);
        return (
          <article key={s.id} className="rwb-sp-row rwb-claw-project-row">
            {safeSessionHref ? (
              <a className="rwb-projects-v3-session-link" href={safeSessionHref}>
                {s.title}
              </a>
            ) : (
              <span className="rwb-projects-v3-session-link">{s.title}</span>
            )}
            <label className="rwb-claw-move-label">
              <span className="small muted">移入项目</span>
              <Select
                className="rwb-projects-v3-move-select"
                data-claw-session-project={s.id}
                disabled={busy}
                value=""
                onChange={(e) => {
                  const nextProj = e.currentTarget.value;
                  if (nextProj) onMoveSession?.(s.id, nextProj);
                }}
              >
                <option value="">选择项目</option>
                {activeProjects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            </label>
          </article>
        );
      })}
    </div>
  );
}

export function ClawProjectFilesSection({
  detail,
  sessions,
  targetSession,
  busy,
  onTargetSessionChange,
  onReferenceFile,
}: {
  detail: ClawProjectDetail;
  sessions: ClawSessionItem[];
  targetSession: string;
  busy: boolean;
  onTargetSessionChange: (val: string) => void;
  onReferenceFile?: OperationsWorkspaceProps['onClawReferenceFile'];
}) {
  const targetSelector = (
    <Field id="claw-reference-target" label="显式引用到">
      {(attrs) => (
        <Select
          {...attrs}
          className="rwb-projects-v3-select"
          data-claw-reference-target=""
          disabled={busy}
          value={targetSession}
          onChange={(e) => onTargetSessionChange(e.currentTarget.value)}
        >
          <option value="">选择接收会话</option>
          {sessions.map((s) => (
            <option key={s.id} value={s.id}>
              {s.title}
            </option>
          ))}
        </Select>
      )}
    </Field>
  );

  return (
    <section className="rwb-sp-ops-section" aria-label="资料与产物">
      <div className="rwb-sp-ops-sec-head">
        <h2 className="rwb-sp-ops-sec-title">
          资料与产物
          {detail.files.length ? (
            <span className="rwb-sp-ops-sec-sub">{detail.files.length} 项</span>
          ) : null}
        </h2>
        {!detail.files.length ? (
          <details className="rwb-projects-v3-popover" data-claw-reference-disclosure="">
            <summary className="rwb-button rwb-button-ghost rwb-button-sm rwb-projects-v3-trigger">
              <span>引用设置</span>
            </summary>
            <div className="rwb-projects-v3-popover-panel">
              {targetSelector}
            </div>
          </details>
        ) : null}
      </div>

      {detail.files.length ? (
        <>
          <div className="rwb-projects-v3-ref-row">{targetSelector}</div>
          <div className="rwb-claw-file-grid">
            {detail.files.map((f) => {
              const safePreview = sanitizeHref(f.previewUrl);
              const safeUrl = sanitizeHref(f.url);
              return (
                <article key={f.id} className="rwb-sp-row rwb-claw-project-row">
                  <div className="rwb-projects-v3-file-copy">
                    <strong>{f.name}</strong>
                    <p className="muted small">
                      来源：{f.sessionTitle} · {f.kindLabel}
                    </p>
                  </div>
                  <div className="rwb-projects-v3-file-actions">
                    {safePreview ? (
                      <a
                        className="rwb-button rwb-button-ghost rwb-button-sm"
                        href={safePreview}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        预览
                      </a>
                    ) : null}
                    {safeUrl ? (
                      <a className="rwb-button rwb-button-ghost rwb-button-sm" href={safeUrl}>
                        下载
                      </a>
                    ) : null}
                    {!detail.archived ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        data-claw-reference={f.id}
                        data-source-session={f.sessionId}
                        data-sha256={f.sha256}
                        disabled={busy}
                        onClick={() =>
                          onReferenceFile?.({
                            fileId: f.id,
                            sourceSessionId: f.sessionId,
                            sha256: f.sha256,
                          })
                        }
                      >
                        引用到草稿
                      </Button>
                    ) : null}
                  </div>
                </article>
              );
            })}
          </div>
        </>
      ) : (
        <p className="rwb-projects-v3-empty">尚无项目文件。</p>
      )}
    </section>
  );
}

export function ClawProjectDatasetsSection({
  datasets,
  mode,
}: {
  datasets: ClawDatasetItem[];
  mode: ClawViewsModel['mode'];
}) {
  return (
    <section className="rwb-sp-ops-section" aria-label="数据资料快照">
      <div className="rwb-sp-ops-sec-head">
        <h2 className="rwb-sp-ops-sec-title">
          数据资料快照
          {datasets.length ? <span className="rwb-sp-ops-sec-sub">{datasets.length} 项</span> : null}
        </h2>
      </div>
      {datasets.length ? (
        <ul className="rwb-ops-simple-list">
          {datasets.map((d) => {
            const href = sanitizeHref(`#/${mode}?session=${encodeURIComponent(d.sessionId)}`);
            return (
              <li key={`${d.datasetId}:${d.sessionId}`}>
                {href ? (
                  <a className="text-button" href={href}>
                    {d.name} · {d.sessionTitle}
                  </a>
                ) : (
                  <span>
                    {d.name} · {d.sessionTitle}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="rwb-projects-v3-empty">尚无数据快照。</p>
      )}
    </section>
  );
}
