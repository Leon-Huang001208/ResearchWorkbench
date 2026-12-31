import { Badge, Button, Field, Select, StateView } from '../components';
import { sanitizeHref } from '../workspace-utils';
import type { OperationsWorkspaceProps } from '../workspace-types';

type ClawViewsModel = NonNullable<OperationsWorkspaceProps['clawViews']>;
type ClawProjectSummary = ClawViewsModel['projects'][number];
type ClawProjectDetail = NonNullable<ClawViewsModel['projectDetail']>;
type ClawSessionItem = ClawProjectDetail['sessions'][number];
type ClawDatasetItem = ClawProjectDetail['datasets'][number];

export function ClawProjectToolbar({
  visibleProjects,
  selectedProjectId,
  busy,
  newName,
  onNewNameChange,
  onProjectSelect,
  onProjectCreate,
}: {
  visibleProjects: ClawProjectSummary[];
  selectedProjectId: string;
  busy: boolean;
  newName: string;
  onNewNameChange: (value: string) => void;
  onProjectSelect?: (projectId: string) => void;
  onProjectCreate?: (name: string) => void;
}) {
  return (
    <div className="rwb-claw-project-toolbar">
      <Field id="claw-project-select" label="项目">
        {(attrs) => (
          <Select
            {...attrs}
            data-claw-project-select=""
            disabled={busy}
            value={selectedProjectId}
            onChange={(e) => onProjectSelect?.(e.currentTarget.value)}
          >
            {visibleProjects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
                {p.archived ? ' · 已归档' : ''}
              </option>
            ))}
          </Select>
        )}
      </Field>

      <form
        className="rwb-claw-inline-form"
        data-claw-project-create=""
        onSubmit={(e) => {
          e.preventDefault();
          if (!busy && newName.trim()) onProjectCreate?.(newName.trim());
        }}
      >
        <Field id="claw-project-new-name" label="新项目名称" required>
          {(attrs) => (
            <input
              {...attrs}
              name="name"
              maxLength={120}
              required
              disabled={busy}
              value={newName}
              onChange={(e) => onNewNameChange(e.currentTarget.value)}
            />
          )}
        </Field>
        <Button type="submit" disabled={busy || !newName.trim()}>
          创建项目
        </Button>
      </form>
    </div>
  );
}

export function ClawProjectDetailHeader({
  detail,
  busy,
  renameName,
  onRenameNameChange,
  onNewSession,
  onProjectRename,
  onProjectArchive,
}: {
  detail: ClawProjectDetail;
  busy: boolean;
  renameName: string;
  onRenameNameChange: (value: string) => void;
  onNewSession?: (projectId: string) => void;
  onProjectRename?: (projectId: string, name: string) => void;
  onProjectArchive?: (projectId: string, archived: boolean) => void;
}) {
  return (
    <section className="rwb-sp-ops-section" aria-label={detail.name}>
      <div className="rwb-sp-ops-sec-head">
        <h2 className="rwb-sp-ops-sec-title">
          {`${detail.name}${detail.archived ? ' · 已归档' : ''}`}
        </h2>
        {!detail.archived ? (
          <Button
            variant="primary"
            size="sm"
            data-claw-new-session={detail.id}
            disabled={busy}
            onClick={() => onNewSession?.(detail.id)}
          >
            在项目中新建研究
          </Button>
        ) : (
          <Badge tone="warning">已归档</Badge>
        )}
      </div>
      {detail.id !== 'default' ? (
        <form
          className="rwb-claw-inline-form"
          data-claw-project-update={detail.id}
          onSubmit={(e) => {
            e.preventDefault();
            if (!busy && renameName.trim()) {
              onProjectRename?.(detail.id, renameName.trim());
            }
          }}
        >
          <Field id="claw-project-name" label="项目名称" required>
            {(attrs) => (
              <input
                {...attrs}
                name="name"
                maxLength={120}
                required
                disabled={busy}
                value={renameName}
                onChange={(e) => onRenameNameChange(e.currentTarget.value)}
              />
            )}
          </Field>
          <Button type="submit" disabled={busy || !renameName.trim()}>
            改名
          </Button>
          <Button
            type="button"
            data-claw-project-archive={detail.id}
            data-archived={detail.archived ? 'false' : 'true'}
            disabled={busy}
            onClick={() => onProjectArchive?.(detail.id, !detail.archived)}
          >
            {detail.archived ? '恢复项目' : '归档项目'}
          </Button>
        </form>
      ) : null}
    </section>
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
    return <p className="muted">项目内尚无会话。</p>;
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
              <a className="text-button" href={safeSessionHref}>
                {s.title}
              </a>
            ) : (
              <span>{s.title}</span>
            )}
            <label className="rwb-claw-move-label">
              <span className="small muted">移入项目</span>
              <Select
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
  return (
    <section className="rwb-sp-ops-section" aria-label="资料与产物">
      <div className="rwb-sp-ops-sec-head">
        <h2 className="rwb-sp-ops-sec-title">
          资料与产物
          {detail.files.length ? (
            <span className="rwb-sp-ops-sec-sub">{detail.files.length} 项</span>
          ) : null}
        </h2>
      </div>
      <Field id="claw-reference-target" label="显式引用到">
        {(attrs) => (
          <Select
            {...attrs}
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

      {detail.files.length ? (
        <div className="rwb-claw-file-grid">
          {detail.files.map((f) => {
            const safePreview = sanitizeHref(f.previewUrl);
            const safeUrl = sanitizeHref(f.url);
            return (
              <article key={f.id} className="rwb-sp-row rwb-claw-project-row">
                <div>
                  <strong>{f.name}</strong>
                  <p className="muted small">
                    来源：{f.sessionTitle} · {f.kindLabel}
                  </p>
                </div>
                <div className="button-row">
                  {safePreview ? (
                    <a
                      className="rwb-button"
                      data-size="sm"
                      href={safePreview}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      预览
                    </a>
                  ) : null}
                  {safeUrl ? (
                    <a className="rwb-button" data-size="sm" href={safeUrl}>
                      下载
                    </a>
                  ) : null}
                  {!detail.archived ? (
                    <Button
                      size="sm"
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
      ) : (
        <p className="muted">尚无可用文件。</p>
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
        <p className="muted">尚无数据资料；查看来源会话不会自动载入其他会话。</p>
      )}
    </section>
  );
}
