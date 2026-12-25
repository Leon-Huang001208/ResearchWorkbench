import { useCallback, useEffect, useMemo, useState } from 'react';
import { withBase } from '../AccountHistoryWorkspace';
import {
  Badge,
  Button,
  Field,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  ToggleSwitch,
  type Tone,
} from '../components';
import { DataTable, type DataTableRow } from '../workspace-utils';

export interface HandoffItem {
  team_id: string;
  project_id: string;
  kind: string;
  object_id: string;
  version: string;
  author_id: string;
  owner_id: string | null;
  state: 'unassigned' | 'offered' | 'accepted' | string;
  assignee_id: string | null;
  candidate_id: string | null;
  revision: number;
}

export interface ApprovalContinuityInput {
  approvalScope: 'team' | 'personal' | 'missing_fields';
  recipientUnchanged: boolean;
  contentUnchanged: boolean;
  sourceLicenseValid: boolean;
  channelUnchanged: boolean;
  notExpired: boolean;
  approverAndAssigneeAuthorized: boolean;
}

export interface ApprovalContinuityResult {
  canContinue: boolean;
  badgeText: '团队审批可延续' | '个人审批/需重审';
  tone: Tone;
  reasons: string[];
}

export const PRIVATE_HANDOFF_KINDS = new Set([
  'private_note',
  'personal_note',
  'personal_credential',
  'private_draft',
]);

export function evaluateApprovalContinuity(input: ApprovalContinuityInput): ApprovalContinuityResult {
  const reasons: string[] = [];
  if (input.approvalScope === 'personal') {
    reasons.push('原审批限定为个人执行范围，更换负责人后不可沿用');
  } else if (input.approvalScope === 'missing_fields') {
    reasons.push('历史审批记录缺少范围声明字段，必须重新审批');
  }
  if (!input.recipientUnchanged) reasons.push('收件人列表已变化');
  if (!input.contentUnchanged) reasons.push('报告内容或版本已变化');
  if (!input.sourceLicenseValid) reasons.push('数据来源使用许可已失效或受限');
  if (!input.channelUnchanged) reasons.push('投递渠道已变化');
  if (!input.notExpired) reasons.push('原审批已超过有效期');
  if (!input.approverAndAssigneeAuthorized) reasons.push('原审批人已撤权或新接手人尚未获权');

  const canContinue = input.approvalScope === 'team' && reasons.length === 0;
  return {
    canContinue,
    badgeText: canContinue ? '团队审批可延续' : '个人审批/需重审',
    tone: canContinue ? 'success' : 'warning',
    reasons,
  };
}

export function filterVisibleHandoffItems(items: HandoffItem[]): {
  visible: HandoffItem[];
  filteredPrivateCount: number;
} {
  const visible: HandoffItem[] = [];
  let filteredPrivateCount = 0;
  for (const item of items) {
    if (PRIVATE_HANDOFF_KINDS.has(item.kind)) {
      filteredPrivateCount += 1;
      continue;
    }
    visible.push(item);
  }
  return { visible, filteredPrivateCount };
}

function handoffStateBadge(state: string): { label: string; tone: Tone } {
  if (state === 'accepted') return { label: '已接手', tone: 'success' };
  if (state === 'offered') return { label: '待接收人确认', tone: 'warning' };
  return { label: '待分配 / 已拒接', tone: 'neutral' };
}

const VALID_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;

export interface TeamHandoffPanelProps {
  userId: string;
  admin: boolean;
  onDeny: (reason: string) => void;
}

export function TeamHandoffPanel({ userId, admin, onDeny }: TeamHandoffPanelProps) {
  const [teamId, setTeamId] = useState('research-team');
  const [projectId, setProjectId] = useState('weekly-brief');
  const [viewMode, setViewMode] = useState<'inventory' | 'unassigned' | 'mine'>('inventory');
  const [items, setItems] = useState<HandoffItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState<{ tone: Tone; text: string } | null>(null);
  const [candidateDrafts, setCandidateDrafts] = useState<Record<string, string>>({});
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [assignmentReadout, setAssignmentReadout] = useState<Record<string, string>>({});

  // Checklist creation form (for departed/reassigned lead or admin)
  const [newKind, setNewKind] = useState('report_workflow');
  const [newObjectId, setNewObjectId] = useState('');
  const [newVersion, setNewVersion] = useState('v1');
  const [newAuthorId, setNewAuthorId] = useState(userId);
  const [newOwnerId, setNewOwnerId] = useState('');
  const [newPlanIds, setNewPlanIds] = useState('');
  const [creating, setCreating] = useState(false);

  // R33.3 Approval continuity inspector state
  const [approvalInput, setApprovalInput] = useState<ApprovalContinuityInput>({
    approvalScope: 'team',
    recipientUnchanged: true,
    contentUnchanged: true,
    sourceLicenseValid: true,
    channelUnchanged: true,
    notExpired: true,
    approverAndAssigneeAuthorized: true,
  });

  const continuity = useMemo(
    () => evaluateApprovalContinuity(approvalInput),
    [approvalInput],
  );

  const loadItems = useCallback(async () => {
    const cleanTeam = teamId.trim();
    const cleanProject = projectId.trim();
    if (!VALID_ID_RE.test(cleanTeam) || !VALID_ID_RE.test(cleanProject)) {
      setError('请输入合法的团队标识与项目标识（字母数字与 _ . : -）。');
      return;
    }
    setLoading(true);
    setError('');
    try {
      const base = `/api/server/team-handoff/projects/${encodeURIComponent(cleanTeam)}/${encodeURIComponent(cleanProject)}`;
      const suffix =
        viewMode === 'inventory'
          ? '/inventory'
          : viewMode === 'unassigned'
            ? '/pending?state=unassigned'
            : '/pending?state=offered&mine_only=true';
      const response = await fetch(withBase(base + suffix), {
        method: 'GET',
        credentials: 'same-origin',
        redirect: 'error',
        cache: 'no-store',
        headers: { 'X-RWB-Page-User': userId },
      });
      if (response.status === 401) {
        onDeny('账号已变更，请重新登录');
        return;
      }
      if (response.status === 403) {
        setError('当前账号无权查看该团队项目的交接清单；缺失权限的证据仅在授权后可见。');
        setItems([]);
        setHasLoaded(true);
        return;
      }
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        setError(typeof body?.message === 'string' ? body.message : '交接清单暂时无法读取，请刷新重试');
        setHasLoaded(true);
        return;
      }
      const data = await response.json();
      const rawItems = Array.isArray(data?.items) ? (data.items as HandoffItem[]) : [];
      const { visible } = filterVisibleHandoffItems(rawItems);
      setItems(visible);
      setHasLoaded(true);
    } catch {
      setError('交接清单请求失败，请检查网络连接后重试');
      setHasLoaded(true);
    } finally {
      setLoading(false);
    }
  }, [teamId, projectId, viewMode, userId, onDeny]);

  useEffect(() => {
    void loadItems();
  }, [loadItems]);

  const runDecision = async (
    item: HandoffItem,
    decision: 'offer' | 'accept' | 'decline',
    candidateId?: string,
  ) => {
    const key = `${item.kind}:${item.object_id}:${decision}`;
    setBusyKey(key);
    setNotice(null);
    try {
      const url = withBase(
        `/api/server/team-handoff/projects/${encodeURIComponent(item.team_id)}/${encodeURIComponent(item.project_id)}/items/${encodeURIComponent(item.kind)}/${encodeURIComponent(item.object_id)}/${decision}`,
      );
      const payload =
        decision === 'offer'
          ? {
              version: item.version,
              revision: item.revision,
              candidate_id: candidateId?.trim() || null,
            }
          : { version: item.version, revision: item.revision };
      const response = await fetch(url, {
        method: 'POST',
        credentials: 'same-origin',
        redirect: 'error',
        cache: 'no-store',
        headers: {
          'Content-Type': 'application/json',
          'X-RWB-Page-User': userId,
        },
        body: JSON.stringify(payload),
      });
      if (response.status === 401) {
        onDeny('账号已变更，请重新登录');
        return;
      }
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        setNotice({
          tone: 'danger',
          text: typeof data?.message === 'string' ? data.message : '交接操作被拒绝或版本已变化，请刷新重试',
        });
        return;
      }
      const actionLabel = decision === 'offer' ? '已指派接收人' : decision === 'accept' ? '已确认接手' : '已拒接并退回待分配队列';
      setNotice({
        tone: decision === 'decline' ? 'warning' : 'success',
        text: `${item.object_id} ${actionLabel}（修订 r${String(data?.revision ?? item.revision + 1)}）`,
      });
      await loadItems();
    } catch {
      setNotice({ tone: 'danger', text: '提交交接决定失败，请稍后重试' });
    } finally {
      setBusyKey(null);
    }
  };

  const verifyAssignment = async (item: HandoffItem) => {
    const itemKey = `${item.kind}:${item.object_id}`;
    setBusyKey(`${itemKey}:verify`);
    try {
      const url = withBase(
        `/api/server/team-handoff/projects/${encodeURIComponent(item.team_id)}/${encodeURIComponent(item.project_id)}/items/${encodeURIComponent(item.kind)}/${encodeURIComponent(item.object_id)}/assignment?version=${encodeURIComponent(item.version)}`,
      );
      const response = await fetch(url, {
        method: 'GET',
        credentials: 'same-origin',
        redirect: 'error',
        cache: 'no-store',
        headers: { 'X-RWB-Page-User': userId },
      });
      if (response.status === 401) {
        onDeny('账号已变更，请重新登录');
        return;
      }
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        setAssignmentReadout(prev => ({
          ...prev,
          [itemKey]: typeof data?.message === 'string' ? data.message : '归属核验失败',
        }));
        return;
      }
      setAssignmentReadout(prev => ({
        ...prev,
        [itemKey]: `实核：${handoffStateBadge(String(data.state)).label} · 归属 ${data.assignee_id || '待分配'} · r${data.revision}`,
      }));
    } catch {
      setAssignmentReadout(prev => ({ ...prev, [itemKey]: '归属核验请求失败' }));
    } finally {
      setBusyKey(null);
    }
  };

  const submitChecklist = async () => {
    const cleanTeam = teamId.trim();
    const cleanProject = projectId.trim();
    const cleanObj = newObjectId.trim();
    if (!VALID_ID_RE.test(cleanTeam) || !VALID_ID_RE.test(cleanProject) || !VALID_ID_RE.test(cleanObj)) {
      setNotice({ tone: 'warning', text: '请填写合法的团队、项目与交接对象标识' });
      return;
    }
    if (PRIVATE_HANDOFF_KINDS.has(newKind)) {
      setNotice({ tone: 'danger', text: '私人笔记、个人草稿与个人凭据禁止加入团队交接清单' });
      return;
    }
    setCreating(true);
    setNotice(null);
    try {
      const planIds = newPlanIds
        .split(',')
        .map(s => s.trim())
        .filter(Boolean);
      const response = await fetch(
        withBase(
          `/api/server/team-handoff/projects/${encodeURIComponent(cleanTeam)}/${encodeURIComponent(cleanProject)}/checklist`,
        ),
        {
          method: 'POST',
          credentials: 'same-origin',
          redirect: 'error',
          cache: 'no-store',
          headers: {
            'Content-Type': 'application/json',
            'X-RWB-Page-User': userId,
          },
          body: JSON.stringify({
            items: [
              {
                kind: newKind,
                object_id: cleanObj,
                version: newVersion.trim() || 'v1',
                author_id: newAuthorId.trim() || userId,
                owner_id: newOwnerId.trim() || null,
                visibility: 'team',
                plan_ids: planIds,
              },
            ],
          }),
        },
      );
      if (response.status === 401) {
        onDeny('账号已变更，请重新登录');
        return;
      }
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        setNotice({
          tone: 'danger',
          text: typeof data?.message === 'string' ? data.message : '登记交接清单失败（仅管理员或原项目负责人可发起）',
        });
        return;
      }
      const excluded = typeof data?.excluded_private_count === 'number' ? data.excluded_private_count : 0;
      setNotice({
        tone: 'success',
        text: `已更新团队交接清单${excluded > 0 ? `（服务端已自动剔除 ${excluded} 项私人/受限材料）` : ''}`,
      });
      setNewObjectId('');
      await loadItems();
    } catch {
      setNotice({ tone: 'danger', text: '提交交接清单请求失败' });
    } finally {
      setCreating(false);
    }
  };

  const unassignedCount = items.filter(i => i.state === 'unassigned').length;
  const offeredCount = items.filter(i => i.state === 'offered').length;
  const acceptedCount = items.filter(i => i.state === 'accepted').length;

  const tableRows: DataTableRow[] = items.map(item => {
    const itemKey = `${item.kind}:${item.object_id}`;
    const stateMeta = handoffStateBadge(item.state);
    const canDecide =
      item.state === 'offered' && (item.candidate_id === null || item.candidate_id === userId);
    const draftCandidate = candidateDrafts[itemKey] ?? item.candidate_id ?? '';
    return {
      id: `${itemKey}:${item.version}`,
      cells: {
        对象: (
          <div className="rwb-mgmt-head-copy">
            <strong className="rwb-mgmt-ellipsis" data-tooltip={`${item.kind} / ${item.object_id}`}>
              {item.object_id}
            </strong>
            <span className="rwb-mgmt-note">
              {item.kind} · {item.version} · r{item.revision}
            </span>
            {assignmentReadout[itemKey] ? (
              <span className="rwb-mgmt-note">{assignmentReadout[itemKey]}</span>
            ) : null}
          </div>
        ),
        原作者与负责人: (
          <div className="rwb-mgmt-head-copy">
            <span>原作者：{item.author_id}</span>
            <span className="rwb-mgmt-note">
              原负责人：{item.owner_id || '已离岗 / 待盘点'}
            </span>
          </div>
        ),
        当前状态: (
          <div className="rwb-mgmt-head-copy">
            <Badge tone={stateMeta.tone}>{stateMeta.label}</Badge>
            <span className="rwb-mgmt-note">
              {item.state === 'accepted'
                ? `接手人：${item.assignee_id || '--'}`
                : item.state === 'offered'
                  ? `指派给：${item.candidate_id || '任意获权成员'}`
                  : '保留在待分配队列'}
            </span>
          </div>
        ),
        交接动作: (
          <div className="rwb-mgmt-inline-actions">
            {item.state !== 'accepted' ? (
              <>
                <input
                  type="text"
                  className="rwb-mgmt-input rwb-mgmt-input-compact"
                  aria-label={`指派 ${item.object_id} 接收人`}
                  placeholder="接收人 ID"
                  value={draftCandidate}
                  onChange={e =>
                    setCandidateDrafts(prev => ({ ...prev, [itemKey]: e.target.value }))
                  }
                />
                <Button
                  size="sm"
                  variant="secondary"
                  pending={busyKey === `${itemKey}:offer`}
                  data-handoff-offer={item.object_id}
                  onClick={() => void runDecision(item, 'offer', draftCandidate)}
                >
                  指派
                </Button>
              </>
            ) : null}
            {canDecide ? (
              <>
                <Button
                  size="sm"
                  variant="primary"
                  pending={busyKey === `${itemKey}:accept`}
                  data-handoff-accept={item.object_id}
                  onClick={() => void runDecision(item, 'accept')}
                >
                  接手
                </Button>
                <Button
                  size="sm"
                  variant="danger"
                  pending={busyKey === `${itemKey}:decline`}
                  data-handoff-decline={item.object_id}
                  onClick={() => void runDecision(item, 'decline')}
                >
                  拒接
                </Button>
              </>
            ) : null}
            <Button
              size="sm"
              variant="ghost"
              pending={busyKey === `${itemKey}:verify`}
              data-handoff-verify={item.object_id}
              onClick={() => void verifyAssignment(item)}
            >
              核验
            </Button>
          </div>
        ),
      },
    };
  });

  return (
    <section
      className="rwb-mgmt-section"
      aria-label="团队交接与审批延续"
      data-panel="team-handoff"
    >
      <div className="rwb-mgmt-head">
        <div className="rwb-mgmt-head-copy">
          <h3 className="rwb-mgmt-title">项目交接清单与待分配队列（R33）</h3>
          <p className="rwb-mgmt-subtitle">
            直连 /api/server/team-handoff/*；按项目盘点团队资产，由指定接收人逐项确认接手或拒接。
          </p>
        </div>
        <div className="rwb-mgmt-actions">
          <RefreshButton loading={loading} onClick={() => void loadItems()} />
        </div>
      </div>

      <StatusBanner tone="neutral" title="隐私与权限边界强制生效">
        私人笔记、个人草稿与个人凭据永远不会出现在团队交接清单中；缺失权限的证据仅展示允许公开的缺口摘要，原责任人与审批记录永久保留且禁止转让个人凭据。
      </StatusBanner>

      <div className="rwb-mgmt-form-grid">
        <Field label="团队标识 (team_id)">
          {attrs => (
            <input
              {...attrs}
              className="rwb-mgmt-input"
              value={teamId}
              onChange={e => setTeamId(e.target.value)}
              placeholder="如 research-team"
            />
          )}
        </Field>
        <Field label="项目标识 (project_id)">
          {attrs => (
            <input
              {...attrs}
              className="rwb-mgmt-input"
              value={projectId}
              onChange={e => setProjectId(e.target.value)}
              placeholder="如 weekly-brief"
            />
          )}
        </Field>
      </div>

      <div className="rwb-mgmt-head">
        <SegmentedControl
          label="交接队列视图"
          hideLegend
          size="sm"
          value={viewMode}
          onChange={next => setViewMode(next as 'inventory' | 'unassigned' | 'mine')}
          options={[
            { value: 'inventory', label: '项目全部盘点', badge: items.length },
            { value: 'unassigned', label: '待分配 / 已拒接队列', badge: unassignedCount },
            { value: 'mine', label: '指派给我待确认', badge: offeredCount },
          ]}
        />
        <span className="rwb-mgmt-note">
          已接手 {acceptedCount} · 待确认 {offeredCount} · 待分配 {unassignedCount}
        </span>
      </div>

      {notice ? (
        <StatusBanner tone={notice.tone} onDismiss={() => setNotice(null)}>
          {notice.text}
        </StatusBanner>
      ) : null}

      {error ? <StatusBanner tone="warning">{error}</StatusBanner> : null}

      {!hasLoaded && loading ? (
        <StateView variant="loading" title="正在读取团队交接清单" layout="table" />
      ) : (
        <DataTable
          ariaLabel="团队项目交接清单"
          caption="团队项目交接清单"
          rows={tableRows}
          emptyTitle="当前项目尚无可见交接项"
          emptyText="仅团队成员可查看所属项目的团队级资产；如需盘点离岗或转岗负责人资产，请在下方登记清单。"
          columns={[
            { key: '对象', label: '交接对象', sortable: false },
            { key: '原作者与负责人', label: '原作者 / 原负责人', sortable: false },
            { key: '当前状态', label: '当前状态', sortable: false },
            { key: '交接动作', label: '逐项确认与指派', sortable: false },
          ]}
        />
      )}

      <details className="rwb-mgmt-details" data-handoff-checklist-form="">
        <summary>
          <span>发起 / 补录项目交接盘点项（仅团队管理员或原负责人可提交）</span>
          <Badge tone="neutral">{admin ? '管理员权限' : '需项目负责人权限'}</Badge>
        </summary>
        <div className="rwb-mgmt-details-body">
          <div className="rwb-mgmt-form-grid">
            <Field label="对象类型 (kind)">
              {attrs => (
                <Select
                  {...attrs}
                  value={newKind}
                  onChange={e => setNewKind(e.target.value)}
                >
                  <option value="report_workflow">报告工作流 (report_workflow)</option>
                  <option value="watchlist">观察池 (watchlist)</option>
                  <option value="schedule">定时计划 (schedule)</option>
                  <option value="dossier">研究档案 (dossier)</option>
                </Select>
              )}
            </Field>
            <Field label="对象标识 (object_id)">
              {attrs => (
                <input
                  {...attrs}
                  className="rwb-mgmt-input"
                  value={newObjectId}
                  onChange={e => setNewObjectId(e.target.value)}
                  placeholder="如 weekly-report-01"
                />
              )}
            </Field>
            <Field label="冻结版本 (version)">
              {attrs => (
                <input
                  {...attrs}
                  className="rwb-mgmt-input"
                  value={newVersion}
                  onChange={e => setNewVersion(e.target.value)}
                  placeholder="v1"
                />
              )}
            </Field>
            <Field label="原作者 (author_id)">
              {attrs => (
                <input
                  {...attrs}
                  className="rwb-mgmt-input"
                  value={newAuthorId}
                  onChange={e => setNewAuthorId(e.target.value)}
                />
              )}
            </Field>
            <Field label="原负责人 (owner_id，离岗可留空)">
              {attrs => (
                <input
                  {...attrs}
                  className="rwb-mgmt-input"
                  value={newOwnerId}
                  onChange={e => setNewOwnerId(e.target.value)}
                  placeholder="留空表示已离岗待盘点"
                />
              )}
            </Field>
            <Field label="关联定时计划 (逗号分隔)">
              {attrs => (
                <input
                  {...attrs}
                  className="rwb-mgmt-input"
                  value={newPlanIds}
                  onChange={e => setNewPlanIds(e.target.value)}
                  placeholder="plan-weekly-1, plan-weekly-2"
                />
              )}
            </Field>
          </div>
          <div className="rwb-mgmt-actions">
            <Button
              variant="primary"
              size="sm"
              pending={creating}
              data-handoff-create-submit=""
              onClick={() => void submitChecklist()}
            >
              保存盘点项
            </Button>
          </div>
        </div>
      </details>

      {/* R33.3 Explicit Approval Continuity Scope Inspector */}
      <div className="rwb-mgmt-block" data-approval-continuity="">
        <div className="rwb-mgmt-head">
          <div className="rwb-mgmt-head-copy">
            <h3 className="rwb-mgmt-title">审批延续范围核验（R33.3）</h3>
            <p className="rwb-mgmt-subtitle">
              仅当原审批明确声明为团队执行范围，且收件人、报告内容、来源许可、渠道、有效期及审批人/接手人权限均有效未变时才可延续。
            </p>
          </div>
          <Badge tone={continuity.tone} data-approval-continuity-badge="">
            {continuity.badgeText}
          </Badge>
        </div>

        <div className="rwb-mgmt-head">
          <SegmentedControl
            label="原审批声明范围"
            hideLegend
            size="sm"
            value={approvalInput.approvalScope}
            onChange={next =>
              setApprovalInput(prev => ({
                ...prev,
                approvalScope: next as ApprovalContinuityInput['approvalScope'],
              }))
            }
            options={[
              { value: 'team', label: '团队审批范围' },
              { value: 'personal', label: '个人审批范围' },
              { value: 'missing_fields', label: '旧记录缺字段' },
            ]}
          />
        </div>

        <div className="rwb-mgmt-check-grid">
          <div className="rwb-mgmt-check-item">
            <span>收件人列表未变化</span>
            <ToggleSwitch
              label=""
              aria-label="收件人列表未变化"
              checked={approvalInput.recipientUnchanged}
              onChange={e =>
                setApprovalInput(prev => ({ ...prev, recipientUnchanged: e.target.checked }))
              }
            />
          </div>
          <div className="rwb-mgmt-check-item">
            <span>报告内容与版本未变化</span>
            <ToggleSwitch
              label=""
              aria-label="报告内容与版本未变化"
              checked={approvalInput.contentUnchanged}
              onChange={e =>
                setApprovalInput(prev => ({ ...prev, contentUnchanged: e.target.checked }))
              }
            />
          </div>
          <div className="rwb-mgmt-check-item">
            <span>数据来源许可仍有效</span>
            <ToggleSwitch
              label=""
              aria-label="数据来源许可仍有效"
              checked={approvalInput.sourceLicenseValid}
              onChange={e =>
                setApprovalInput(prev => ({ ...prev, sourceLicenseValid: e.target.checked }))
              }
            />
          </div>
          <div className="rwb-mgmt-check-item">
            <span>投递渠道未变化</span>
            <ToggleSwitch
              label=""
              aria-label="投递渠道未变化"
              checked={approvalInput.channelUnchanged}
              onChange={e =>
                setApprovalInput(prev => ({ ...prev, channelUnchanged: e.target.checked }))
              }
            />
          </div>
          <div className="rwb-mgmt-check-item">
            <span>原审批在有效期内</span>
            <ToggleSwitch
              label=""
              aria-label="原审批在有效期内"
              checked={approvalInput.notExpired}
              onChange={e =>
                setApprovalInput(prev => ({ ...prev, notExpired: e.target.checked }))
              }
            />
          </div>
          <div className="rwb-mgmt-check-item">
            <span>审批人未撤权且接手人获权</span>
            <ToggleSwitch
              label=""
              aria-label="审批人未撤权且接手人获权"
              checked={approvalInput.approverAndAssigneeAuthorized}
              onChange={e =>
                setApprovalInput(prev => ({
                  ...prev,
                  approverAndAssigneeAuthorized: e.target.checked,
                }))
              }
            />
          </div>
        </div>

        {continuity.canContinue ? (
          <StatusBanner tone="success" title="团队审批可延续">
            收件人、内容版本、来源许可、投递渠道与有效期均满足原团队审批声明，且当前审批人与新执行人权限有效；对外投递仍遵循 R33.4 逐目标回执核对（未知项只读核实，发送次数为 0）。
          </StatusBanner>
        ) : (
          <StatusBanner tone="warning" title="个人审批/需重审">
            触发重审条件：{continuity.reasons.join('；')}。交接完成前对外投递保持暂停，已完成步骤保留原版本不重复执行。
          </StatusBanner>
        )}
      </div>
    </section>
  );
}
