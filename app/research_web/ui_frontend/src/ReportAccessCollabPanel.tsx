import { useCallback, useEffect, useState } from 'react';
import {
  Badge,
  Button,
  SegmentedControl,
  Select,
  StatusBanner,
  notifyToast,
} from './components';
import {
  reportRequest,
  type AccessCheckResponse,
  type ReportRolePreset,
  type ReportShareScope,
  type ReportSpaceType,
  type RunCollaborationResponse,
  type WorkflowAccessPolicyResponse,
} from './report-editor-api';

function apiBase(): string {
  const path = window.location.pathname || '';
  const idx = path.indexOf('/reports');
  return (idx > 0 ? path.slice(0, idx) : '') + '/api/research';
}

export function WorkflowAccessPolicySection({ workflowId }: { workflowId: string }) {
  const [data, setData] = useState<WorkflowAccessPolicyResponse | null>(null);
  const [spaceType, setSpaceType] = useState<ReportSpaceType>('personal');
  const [ownerId, setOwnerId] = useState('owner_default');
  const [adminAccess, setAdminAccess] = useState<'explicit_only' | 'audit_metadata' | 'full'>(
    'explicit_only',
  );
  const [memberInput, setMemberInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    if (!workflowId) return;
    setError('');
    try {
      const resp = await reportRequest<WorkflowAccessPolicyResponse>(
        `${apiBase()}/report-workflows/${encodeURIComponent(workflowId)}/access-policy`,
      );
      setData(resp);
      setSpaceType(resp.policy.space_type);
      setOwnerId(resp.policy.owner_id);
      setAdminAccess(resp.policy.admin_personal_access);
      setMemberInput(resp.policy.members.map((m) => m.principal_id).join(', '));
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载空间与权限策略失败');
    }
  }, [workflowId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError('');
    try {
      const members = memberInput
        .split(/[,，\n]+/)
        .map((s) => s.trim())
        .filter(Boolean)
        .map((pid) => ({
          principal_id: pid,
          principal_type: (pid.startsWith('group:') ? 'group' : 'user') as 'user' | 'group',
          label: pid,
          role: 'member' as const,
        }));
      const resp = await reportRequest<WorkflowAccessPolicyResponse>(
        `${apiBase()}/report-workflows/${encodeURIComponent(workflowId)}/access-policy`,
        {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            space_type: spaceType,
            owner_id: ownerId.trim() || 'owner_default',
            admin_personal_access: adminAccess,
            default_member_actions: data?.policy.default_member_actions || ['read'],
            members,
          }),
        },
      );
      setData(resp);
      notifyToast('空间可见性与共享策略已保存', { tone: 'success' });
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存空间权限策略失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rwb-rep-subblock rwb-stack-sm" data-report-access-policy="">
      <header className="rwb-rep-pane-head">
        <h3>空间归属与默认共享规则</h3>
        <Button size="sm" variant="primary" pending={busy} onClick={() => void save()}>
          保存权限策略
        </Button>
      </header>
      {error ? <StatusBanner tone="danger">{error}</StatusBanner> : null}
      <div className="rwb-stack-xs">
        <Select
          aria-label="报告空间类型"
          value={spaceType}
          onChange={(e) => setSpaceType(e.target.value as ReportSpaceType)}
        >
          {(data?.space_types || []).map((st) => (
            <option key={st.id} value={st.id}>
              {st.label}
            </option>
          ))}
        </Select>
        <div className="rwb-action-row">
          <input
            className="rwb-input"
            aria-label="报告所有者"
            placeholder="所有者 ID（如 lead_analyst）"
            value={ownerId}
            onChange={(e) => setOwnerId(e.target.value)}
          />
          <Select
            aria-label="管理员个人内容访问规则"
            value={adminAccess}
            onChange={(e) =>
              setAdminAccess(e.target.value as 'explicit_only' | 'audit_metadata' | 'full')
            }
          >
            <option value="explicit_only">个人报告管理员需显式授权</option>
            <option value="audit_metadata">仅可审计元数据</option>
            <option value="full">允许管理员完整访问</option>
          </Select>
        </div>
        <input
          className="rwb-input"
          aria-label="空间成员清单"
          placeholder="成员或用户组（逗号分隔，如 group:etf_research, analyst_li）"
          value={memberInput}
          onChange={(e) => setMemberInput(e.target.value)}
        />
        <p className="rwb-muted-sm">
          个人报告默认私有；团队/项目成员默认仅获得可见范围内的阅读权，底稿公式与内部批注必须单独授权。
        </p>
      </div>
    </div>
  );
}

export function RunAccessCollabSection({
  runId,
  activeFilename = '',
  activeObjectId = '',
  locked = false,
  onMutated,
}: {
  runId: string;
  activeFilename?: string;
  activeObjectId?: string;
  locked?: boolean;
  onMutated?: () => Promise<void> | void;
}) {
  const [data, setData] = useState<RunCollaborationResponse | null>(null);
  const [tab, setTab] = useState<'shares' | 'chapters' | 'conflicts' | 'verify'>('shares');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  // Share grant form
  const [principalId, setPrincipalId] = useState('group:etf_readers');
  const [principalType, setPrincipalType] = useState<'user' | 'group' | 'project'>('group');
  const [rolePreset, setRolePreset] = useState<ReportRolePreset>('group_reader');
  const [resourceScope, setResourceScope] = useState<ReportShareScope>('customer_pdf');
  const [sectionRef, setSectionRef] = useState('');
  const [allowCite, setAllowCite] = useState(false);
  const [versionMode, setVersionMode] = useState<'pinned_version' | 'subscribe_future'>(
    'pinned_version',
  );

  // Chapter form
  const [chTitle, setChTitle] = useState('');
  const [chOwner, setChOwner] = useState('');
  const [chAgent, setChAgent] = useState('');
  const [chReviewer, setChReviewer] = useState('');

  // Access verify form
  const [checkPrincipal, setCheckPrincipal] = useState('reader_wang');
  const [checkGroup, setCheckGroup] = useState('group:etf_readers');
  const [checkAction, setCheckAction] = useState('agent_cite');
  const [checkScope, setCheckScope] = useState<ReportShareScope>('customer_pdf');
  const [checkResult, setCheckResult] = useState<AccessCheckResponse | null>(null);

  const load = useCallback(async () => {
    if (!runId) return;
    setError('');
    try {
      const resp = await reportRequest<RunCollaborationResponse>(
        `${apiBase()}/report-runs/${encodeURIComponent(runId)}/collaboration`,
      );
      setData(resp);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载团队协作与权限面板失败');
    }
  }, [runId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleGrant() {
    if (!principalId.trim()) return;
    setBusy(true);
    setError('');
    try {
      const preset = data?.role_presets.find((r) => r.id === rolePreset);
      const actions = [...(preset?.actions || ['read'])];
      if (allowCite && !actions.includes('agent_cite')) actions.push('agent_cite');
      await reportRequest(`${apiBase()}/report-runs/${encodeURIComponent(runId)}/shares`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          principal_type: principalType,
          principal_id: principalId.trim(),
          role_preset: rolePreset,
          actions,
          resource_scope: resourceScope,
          section_ref: sectionRef.trim(),
          filename: activeFilename,
          version_mode: versionMode,
        }),
      });
      notifyToast('已新增细粒度共享授权', { tone: 'success' });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '新增共享授权失败');
    } finally {
      setBusy(false);
    }
  }

  async function handleRevoke(grantId: string) {
    setBusy(true);
    setError('');
    try {
      await reportRequest(
        `${apiBase()}/report-runs/${encodeURIComponent(runId)}/shares/${encodeURIComponent(grantId)}/revoke`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ reason: '主笔撤回共享授权' }),
        },
      );
      notifyToast('共享授权已撤回，后续检索与引用即时失效', { tone: 'info' });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '撤回共享失败');
    } finally {
      setBusy(false);
    }
  }

  async function handleAssignChapter() {
    if (!chTitle.trim() || !chOwner.trim()) return;
    setBusy(true);
    setError('');
    try {
      await reportRequest(`${apiBase()}/report-runs/${encodeURIComponent(runId)}/chapters`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: chTitle.trim(),
          owner: chOwner.trim(),
          assigned_agent: chAgent.trim(),
          reviewer: chReviewer.trim(),
          status: 'in_progress',
        }),
      });
      setChTitle('');
      setChOwner('');
      setChAgent('');
      setChReviewer('');
      notifyToast('章节任务已分配并同步授予对应操作权', { tone: 'success' });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '分配章节失败');
    } finally {
      setBusy(false);
    }
  }

  async function handleMerge(conflictId: string, candidateId: string) {
    setBusy(true);
    setError('');
    try {
      await reportRequest(
        `${apiBase()}/report-runs/${encodeURIComponent(runId)}/conflicts/${encodeURIComponent(conflictId)}/merge`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            selected_candidate_id: candidateId,
            apply_to_document: true,
          }),
        },
      );
      notifyToast('已合稿并写回对应段落', { tone: 'success' });
      await load();
      await onMutated?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : '合稿失败');
    } finally {
      setBusy(false);
    }
  }

  async function handleAccessCheck() {
    setBusy(true);
    setError('');
    try {
      const resp = await reportRequest<AccessCheckResponse>(
        `${apiBase()}/report-runs/${encodeURIComponent(runId)}/access-check`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            principal_id: checkPrincipal.trim(),
            principal_groups: checkGroup.trim() ? [checkGroup.trim()] : [],
            action: checkAction,
            resource_scope: checkScope,
          }),
        },
      );
      setCheckResult(resp);
    } catch (err) {
      setError(err instanceof Error ? err.message : '权限校验失败');
    } finally {
      setBusy(false);
    }
  }

  const activeGrants = (data?.grants || []).filter((g) => g.status === 'active');
  const openConflicts = (data?.conflicts || []).filter((c) => c.status === 'open');

  return (
    <section className="rwb-rep-subblock rwb-stack-sm" data-report-access-collab="">
      <header className="rwb-rep-pane-head">
        <h3>团队协作、共享与细粒度权限</h3>
        <div className="rwb-action-row">
          <Badge tone="neutral">有效授权 {activeGrants.length}</Badge>
          <Badge tone={openConflicts.length ? 'warning' : 'neutral'}>
            待合稿 {openConflicts.length}
          </Badge>
        </div>
      </header>
      {error ? <StatusBanner tone="danger">{error}</StatusBanner> : null}
      <SegmentedControl
        label="协作与权限视图"
        hideLegend
        size="sm"
        value={tab}
        onChange={(v) => setTab(v as 'shares' | 'chapters' | 'conflicts' | 'verify')}
        options={[
          { value: 'shares', label: `共享权限 (${data?.grants.length ?? 0})` },
          { value: 'chapters', label: `分章协作 (${data?.chapters.length ?? 0})` },
          { value: 'conflicts', label: `合稿冲突 (${openConflicts.length})` },
          { value: 'verify', label: '权限实测' },
        ]}
      />

      {tab === 'shares' ? (
        <div className="rwb-stack-sm">
          <div className="rwb-stack-xs">
            <div className="rwb-action-row">
              <Select
                aria-label="接收主体类型"
                value={principalType}
                onChange={(e) => setPrincipalType(e.target.value as 'user' | 'group' | 'project')}
              >
                <option value="group">用户组</option>
                <option value="user">指定同事</option>
                <option value="project">项目空间</option>
              </Select>
              <input
                className="rwb-input"
                aria-label="接收主体 ID"
                placeholder="如 group:etf_readers 或 analyst_zhang"
                value={principalId}
                onChange={(e) => setPrincipalId(e.target.value)}
              />
            </div>
            <div className="rwb-action-row">
              <Select
                aria-label="预设角色"
                value={rolePreset}
                onChange={(e) => {
                  const next = e.target.value as ReportRolePreset;
                  setRolePreset(next);
                  const found = data?.role_presets.find((r) => r.id === next);
                  if (found) setResourceScope(found.default_scope);
                }}
              >
                {(data?.role_presets || []).map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.label}
                  </option>
                ))}
              </Select>
              <Select
                aria-label="共享资源范围"
                value={resourceScope}
                onChange={(e) => setResourceScope(e.target.value as ReportShareScope)}
              >
                {(data?.resource_scopes || []).map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.label}
                  </option>
                ))}
              </Select>
            </div>
            <div className="rwb-action-row">
              <input
                className="rwb-input"
                aria-label="限定章节"
                placeholder="限定章节（可选，如 第三章）"
                value={sectionRef}
                onChange={(e) => setSectionRef(e.target.value)}
              />
              <Select
                aria-label="共享版本模式"
                value={versionMode}
                onChange={(e) =>
                  setVersionMode(e.target.value as 'pinned_version' | 'subscribe_future')
                }
              >
                <option value="pinned_version">仅本期指定版本</option>
                <option value="subscribe_future">持续订阅后续定稿</option>
              </Select>
            </div>
            <div className="rwb-action-row">
              <label className="rwb-muted-sm">
                <input
                  type="checkbox"
                  checked={allowCite}
                  onChange={(e) => setAllowCite(e.target.checked)}
                />{' '}
                额外授予 Agent 检索引用权
              </label>
              <Button size="sm" variant="primary" pending={busy} onClick={() => void handleGrant()}>
                授予共享权限
              </Button>
            </div>
          </div>

          {(data?.grants || []).length ? (
            <div className="rwb-stack-xs">
              {data!.grants.map((g) => (
                <div key={g.id} className="rwb-list-row rwb-report-hairline-row">
                  <div className="rwb-stack-xs">
                    <strong>
                      {g.principal_label}{' '}
                      <Badge tone={g.status === 'active' ? 'success' : 'neutral'}>
                        {g.status === 'active' ? '生效中' : '已撤回'}
                      </Badge>
                    </strong>
                    <span className="rwb-muted-sm">{g.visible_summary}</span>
                  </div>
                  {g.status === 'active' ? (
                    <Button size="sm" disabled={busy} onClick={() => void handleRevoke(g.id)}>
                      撤回
                    </Button>
                  ) : null}
                </div>
              ))}
            </div>
          ) : (
            <p className="rwb-muted-sm">当前尚未对外共享，遵循空间默认可见规则。</p>
          )}
        </div>
      ) : null}

      {tab === 'chapters' ? (
        <div className="rwb-stack-sm">
          {!locked ? (
            <div className="rwb-stack-xs">
              <div className="rwb-action-row">
                <input
                  className="rwb-input"
                  aria-label="章节名称"
                  placeholder="章节（如 第三章 资金流向）"
                  value={chTitle}
                  onChange={(e) => setChTitle(e.target.value)}
                />
                <input
                  className="rwb-input"
                  aria-label="章节负责人"
                  placeholder="负责人（如 策略研究员A）"
                  value={chOwner}
                  onChange={(e) => setChOwner(e.target.value)}
                />
              </div>
              <div className="rwb-action-row">
                <input
                  className="rwb-input"
                  aria-label="执行 Agent"
                  placeholder="执行 Agent（可选）"
                  value={chAgent}
                  onChange={(e) => setChAgent(e.target.value)}
                />
                <input
                  className="rwb-input"
                  aria-label="章节审阅人"
                  placeholder="审阅人（可选）"
                  value={chReviewer}
                  onChange={(e) => setChReviewer(e.target.value)}
                />
                <Button
                  size="sm"
                  variant="primary"
                  pending={busy}
                  onClick={() => void handleAssignChapter()}
                >
                  分配章节
                </Button>
              </div>
            </div>
          ) : null}
          {(data?.chapters || []).length ? (
            <div className="rwb-stack-xs">
              {data!.chapters.map((c) => (
                <div key={c.section_id} className="rwb-list-row rwb-report-hairline-row">
                  <div className="rwb-stack-xs">
                    <strong>
                      {c.title} <Badge tone="neutral">{c.status}</Badge>
                    </strong>
                    <span className="rwb-muted-sm">
                      负责人：{c.owner}
                      {c.assigned_agent ? ` · Agent：${c.assigned_agent}` : ''}
                      {c.reviewer ? ` · 审阅：${c.reviewer}` : ''} · 进度 {c.progress_pct}%
                    </span>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p className="rwb-muted-sm">尚无分章协作任务，可由主笔按章节分配负责人与 Agent。</p>
          )}
        </div>
      ) : null}

      {tab === 'conflicts' ? (
        <div className="rwb-stack-sm">
          {(data?.conflicts || []).length ? (
            data!.conflicts.map((conf) => (
              <div key={conf.id} className="rwb-stack-xs rwb-report-hairline-row">
                <div className="rwb-action-row">
                  <strong>{conf.section_label}</strong>
                  <Badge tone={conf.status === 'open' ? 'warning' : 'success'}>
                    {conf.status === 'open' ? '待合稿' : `已合稿（${conf.merged_by}）`}
                  </Badge>
                </div>
                {conf.base_text ? <p className="rwb-muted-sm">原稿：{conf.base_text}</p> : null}
                {conf.candidates.map((cand) => (
                  <div key={cand.id} className="rwb-list-row">
                    <span className="rwb-muted-sm">
                      [{cand.author_kind === 'agent' ? 'Agent' : '人工'} · {cand.author}]{' '}
                      {cand.text}
                    </span>
                    {conf.status === 'open' && !locked ? (
                      <Button
                        size="sm"
                        disabled={busy}
                        onClick={() => void handleMerge(conf.id, cand.id)}
                      >
                        采用此版合稿
                      </Button>
                    ) : null}
                  </div>
                ))}
              </div>
            ))
          ) : (
            <p className="rwb-muted-sm">
              当前无并发合稿冲突{activeObjectId ? `（当前段落 ${activeObjectId} 同步一致）` : ''}。
            </p>
          )}
        </div>
      ) : null}

      {tab === 'verify' ? (
        <div className="rwb-stack-sm">
          <div className="rwb-action-row">
            <input
              className="rwb-input"
              aria-label="测试主体 ID"
              placeholder="主体 ID（如 reader_wang）"
              value={checkPrincipal}
              onChange={(e) => setCheckPrincipal(e.target.value)}
            />
            <input
              className="rwb-input"
              aria-label="所属用户组"
              placeholder="所属组（如 group:etf_readers）"
              value={checkGroup}
              onChange={(e) => setCheckGroup(e.target.value)}
            />
          </div>
          <div className="rwb-action-row">
            <Select
              aria-label="校验操作"
              value={checkAction}
              onChange={(e) => setCheckAction(e.target.value)}
            >
              {(data?.permissions || []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}（{p.id}）
                </option>
              ))}
            </Select>
            <Select
              aria-label="校验资源"
              value={checkScope}
              onChange={(e) => setCheckScope(e.target.value as ReportShareScope)}
            >
              {(data?.resource_scopes || []).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            </Select>
            <Button size="sm" variant="primary" pending={busy} onClick={() => void handleAccessCheck()}>
              校验权限与引用
            </Button>
          </div>
          {checkResult ? (
            <StatusBanner tone={checkResult.allowed ? 'success' : 'warning'}>
              {checkResult.allowed ? '允许访问' : '已拦截'} · {checkResult.reason}
              {checkResult.visible_excerpts.length
                ? `（可引用 ${checkResult.visible_excerpts.length} 条原稿片段）`
                : ''}
            </StatusBanner>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
