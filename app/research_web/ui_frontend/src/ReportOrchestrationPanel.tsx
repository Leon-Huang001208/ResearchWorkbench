import React, { useCallback, useEffect, useState } from 'react';
import { Badge, Button, GlassModal, Select, StatusBanner } from './components';
import {
  reportRequest,
  type CapabilityConstraintItem,
  type CapabilityTierType,
  type CollaborationModeType,
  type GapPolicyMode,
  type ResearchDepthTier,
  type RunCollaborationItem,
  type RunCollaborationsResponse,
  type SectionAssignmentItem,
  type SectionDepthRuleItem,
  type WorkflowOrchestrationConfig,
  type WorkflowOrchestrationResponse,
} from './report-editor-api';

const DEPTH_BADGE_TONE: Record<ResearchDepthTier, 'neutral' | 'info' | 'warning'> = {
  L0: 'neutral',
  L1: 'neutral',
  L2: 'info',
  L3: 'info',
  L4: 'warning',
  L5: 'warning',
};

const TIER_TONE: Record<CapabilityTierType, 'success' | 'info' | 'neutral' | 'danger'> = {
  required: 'success',
  recommended: 'info',
  optional: 'neutral',
  disabled: 'danger',
};

const TIER_LABEL: Record<CapabilityTierType, string> = {
  required: '必用',
  recommended: '推荐',
  optional: '可选',
  disabled: '禁用',
};

const COLLAB_STATUS_LABEL: Record<RunCollaborationItem['status'], string> = {
  pending: '待执行',
  running: '协作中',
  completed: '已完成',
  blocked: '来源受阻',
  cancelled: '已取消',
};

const COLLAB_STATUS_TONE: Record<
  RunCollaborationItem['status'],
  'neutral' | 'info' | 'success' | 'warning' | 'danger'
> = {
  pending: 'neutral',
  running: 'info',
  completed: 'success',
  blocked: 'warning',
  cancelled: 'neutral',
};

function readApiBase(): string {
  const raw = (globalThis as { __RWB_API_BASE__?: string }).__RWB_API_BASE__;
  return typeof raw === 'string' && raw.trim() ? raw.replace(/\/+$/, '') : '';
}

export function WorkflowOrchestrationSection({
  workflowId,
  blocks,
}: {
  workflowId: string;
  blocks: Array<{ id: string; title: string }>;
}) {
  const [data, setData] = useState<WorkflowOrchestrationResponse | null>(null);
  const [cfg, setCfg] = useState<WorkflowOrchestrationConfig | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{ tone: 'success' | 'danger'; text: string } | null>(null);

  const [newCapId, setNewCapId] = useState('');
  const [newCapKind, setNewCapKind] = useState<'skill' | 'tool' | 'framework'>('skill');
  const [newCapTier, setNewCapTier] = useState<CapabilityTierType>('required');
  const [newCapScope, setNewCapScope] = useState<'report' | 'section'>('report');
  const [newCapSection, setNewCapSection] = useState('');

  const [newAssignSec, setNewAssignSec] = useState('');
  const [newAssignGroup, setNewAssignGroup] = useState('strategy');
  const [newAssignRole, setNewAssignRole] = useState<'author' | 'co_researcher' | 'independent_reviewer'>('co_researcher');
  const [newAssignExecutor, setNewAssignExecutor] = useState('external_harness');

  const [newDepthSec, setNewDepthSec] = useState('');
  const [newDepthTier, setNewDepthTier] = useState<ResearchDepthTier>('L4');

  const load = useCallback(async () => {
    setLoading(true);
    setNotice(null);
    try {
      const resp = await reportRequest<WorkflowOrchestrationResponse>(
        `${readApiBase()}/api/research/report-workflows/${encodeURIComponent(workflowId)}/orchestration`,
      );
      setData(resp);
      setCfg(resp.config);
    } catch (err) {
      setNotice({ tone: 'danger', text: (err as Error).message || '加载编排规则失败' });
    } finally {
      setLoading(false);
    }
  }, [workflowId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSave = async () => {
    if (!cfg) return;
    setSaving(true);
    setNotice(null);
    try {
      const payload = {
        default_depth: cfg.default_depth,
        gap_policy: cfg.gap_policy,
        section_depths: cfg.section_depths,
        collaboration_mode: cfg.collaboration_mode,
        lead_agent: {
          name: cfg.lead_agent.name || 'external_harness',
          connection_id: cfg.lead_agent.connection_id || '',
          institute_group: cfg.lead_agent.institute_group || '',
        },
        section_assignments: cfg.section_assignments.map((item) => ({
          section_id: item.section_id,
          section_title: item.section_title,
          institute_group: item.institute_group,
          executor: item.executor,
          role: item.role,
          independent_review: item.independent_review,
          notes: item.notes,
        })),
        capability_constraints: cfg.capability_constraints,
      };
      const updated = await reportRequest<WorkflowOrchestrationResponse>(
        `${readApiBase()}/api/research/report-workflows/${encodeURIComponent(workflowId)}/orchestration`,
        { method: 'PUT', body: JSON.stringify(payload) },
      );
      setData(updated);
      setCfg(updated.config);
      setNotice({ tone: 'success', text: '编排规则已保存，将在派单任务单（Brief）中自动生效。' });
    } catch (err) {
      setNotice({ tone: 'danger', text: (err as Error).message || '保存编排规则失败' });
    } finally {
      setSaving(false);
    }
  };

  const addSectionDepth = () => {
    if (!cfg || !newDepthSec.trim()) return;
    const matched = blocks.find((b) => b.id === newDepthSec || b.title === newDepthSec);
    const secId = matched?.id || newDepthSec.trim();
    const secTitle = matched?.title || newDepthSec.trim();
    const next: SectionDepthRuleItem[] = [
      ...cfg.section_depths.filter((s) => s.section_id !== secId),
      { section_id: secId, section_title: secTitle, depth: newDepthTier, gap_policy: null, object_overrides: [] },
    ];
    setCfg({ ...cfg, section_depths: next });
    setNewDepthSec('');
  };

  const addAssignment = () => {
    if (!cfg || !newAssignSec.trim()) return;
    const matched = blocks.find((b) => b.id === newAssignSec || b.title === newAssignSec);
    const secId = matched?.id || newAssignSec.trim();
    const secTitle = matched?.title || newAssignSec.trim();
    const groupName = data?.institute_groups.find((g) => g.id === newAssignGroup)?.name || '';
    const item: SectionAssignmentItem = {
      section_id: secId,
      section_title: secTitle,
      institute_group: newAssignGroup,
      institute_group_name: groupName,
      executor: newAssignExecutor.trim() || 'external_harness',
      role: newAssignRole,
      independent_review: newAssignRole === 'independent_reviewer',
      notes: '',
    };
    setCfg({ ...cfg, section_assignments: [...cfg.section_assignments, item] });
    setNewAssignSec('');
  };

  const addConstraint = () => {
    if (!cfg || !newCapId.trim()) return;
    if (newCapScope === 'section' && !newCapSection.trim()) {
      setNotice({ tone: 'danger', text: '章节级能力约束需填写目标章节 ID。' });
      return;
    }
    const item: CapabilityConstraintItem = {
      id: newCapId.trim(),
      name: newCapId.trim(),
      kind: newCapKind,
      tier: newCapTier,
      scope: newCapScope,
      section_id: newCapScope === 'section' ? newCapSection.trim() : '',
      note: '',
    };
    setCfg({ ...cfg, capability_constraints: [...cfg.capability_constraints, item] });
    setNewCapId('');
  };

  if (loading && !cfg) {
    return <p className="rwb-muted-sm">正在加载研究深度与协作编排配置…</p>;
  }
  if (!cfg || !data) return null;

  return (
    <div className="rwb-rep-subblock rwb-stack-md">
      <header className="rwb-rep-pane-head">
        <div>
          <h3>研究深度、研究所分工与能力约束</h3>
          <p className="rwb-muted-sm">
            默认遇到证据缺口主动补查、由主笔按复杂度组织协作；配置会自动注入外部 Harness 任务单。
          </p>
        </div>
        <Button size="sm" variant="primary" pending={saving} onClick={() => void handleSave()}>
          保存编排
        </Button>
      </header>

      {notice ? (
        <StatusBanner tone={notice.tone} title={notice.tone === 'success' ? '已更新' : '配置提示'}>
          {notice.text}
        </StatusBanner>
      ) : null}

      <div className="rwb-grid-2">
        <label className="rwb-field">
          <span>默认研究深度（L0–L5）</span>
          <Select
            aria-label="默认研究深度"
            value={cfg.default_depth}
            onChange={(e) => setCfg({ ...cfg, default_depth: e.target.value as ResearchDepthTier })}
          >
            {data.depth_tiers.map((t) => (
              <option key={t.id} value={t.id}>
                {t.label} — {t.description}
              </option>
            ))}
          </Select>
        </label>

        <label className="rwb-field">
          <span>证据缺口策略</span>
          <Select
            aria-label="证据缺口策略"
            value={cfg.gap_policy}
            onChange={(e) => setCfg({ ...cfg, gap_policy: e.target.value as GapPolicyMode })}
          >
            {data.gap_policies.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </Select>
        </label>
      </div>

      <div className="rwb-grid-2">
        <label className="rwb-field">
          <span>分工协作模式</span>
          <Select
            aria-label="分工协作模式"
            value={cfg.collaboration_mode}
            onChange={(e) =>
              setCfg({ ...cfg, collaboration_mode: e.target.value as CollaborationModeType })
            }
          >
            {data.collaboration_modes.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </Select>
        </label>

        <label className="rwb-field">
          <span>主笔执行者与归属组</span>
          <div className="rwb-action-row">
            <input
              className="rwb-input"
              aria-label="主笔执行者"
              placeholder="如 codex / external_harness"
              value={cfg.lead_agent.name}
              onChange={(e) =>
                setCfg({ ...cfg, lead_agent: { ...cfg.lead_agent, name: e.target.value } })
              }
            />
            <Select
              aria-label="主笔研究组"
              value={cfg.lead_agent.institute_group}
              onChange={(e) =>
                setCfg({ ...cfg, lead_agent: { ...cfg.lead_agent, institute_group: e.target.value } })
              }
            >
              <option value="">不限研究组</option>
              {data.institute_groups.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}（{g.division}）
                </option>
              ))}
            </Select>
          </div>
        </label>
      </div>

      <div className="rwb-stack-xs">
        <strong className="rwb-muted-sm">章节研究深度覆盖</strong>
        <div className="rwb-action-row">
          <input
            className="rwb-input"
            aria-label="深度覆盖章节"
            placeholder="章节 ID 或标题（如 资金流向分析）"
            value={newDepthSec}
            onChange={(e) => setNewDepthSec(e.target.value)}
          />
          <Select
            aria-label="覆盖深度档位"
            value={newDepthTier}
            onChange={(e) => setNewDepthTier(e.target.value as ResearchDepthTier)}
          >
            {data.depth_tiers.map((t) => (
              <option key={t.id} value={t.id}>
                {t.label}
              </option>
            ))}
          </Select>
          <Button size="sm" variant="secondary" onClick={addSectionDepth}>
            添加
          </Button>
        </div>
        {cfg.section_depths.length ? (
          <div className="rwb-stack-xs">
            {cfg.section_depths.map((rule) => (
              <div key={rule.section_id} className="rwb-list-row rwb-report-hairline-row">
                <span>
                  {rule.section_title} <Badge tone={DEPTH_BADGE_TONE[rule.depth]}>{rule.depth}</Badge>
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() =>
                    setCfg({
                      ...cfg,
                      section_depths: cfg.section_depths.filter((s) => s.section_id !== rule.section_id),
                    })
                  }
                >
                  移除
                </Button>
              </div>
            ))}
          </div>
        ) : null}
      </div>

      <div className="rwb-stack-xs">
        <strong className="rwb-muted-sm">章节研究所分工</strong>
        <div className="rwb-action-row">
          <input
            className="rwb-input"
            aria-label="分工章节"
            placeholder="章节 ID 或标题"
            value={newAssignSec}
            onChange={(e) => setNewAssignSec(e.target.value)}
          />
          <Select
            aria-label="协作研究组"
            value={newAssignGroup}
            onChange={(e) => setNewAssignGroup(e.target.value)}
          >
            {data.institute_groups.map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </Select>
          <Select
            aria-label="分工角色"
            value={newAssignRole}
            onChange={(e) =>
              setNewAssignRole(
                e.target.value as 'author' | 'co_researcher' | 'independent_reviewer',
              )
            }
          >
            <option value="co_researcher">协作研究</option>
            <option value="independent_reviewer">独立审阅</option>
            <option value="author">章节主写</option>
          </Select>
          <input
            className="rwb-input"
            aria-label="指定执行者"
            placeholder="执行者"
            value={newAssignExecutor}
            onChange={(e) => setNewAssignExecutor(e.target.value)}
          />
          <Button size="sm" variant="secondary" onClick={addAssignment}>
            指派
          </Button>
        </div>
        {cfg.section_assignments.length ? (
          <div className="rwb-stack-xs">
            {cfg.section_assignments.map((a, idx) => (
              <div key={`${a.section_id}-${idx}`} className="rwb-list-row rwb-report-hairline-row">
                <span>
                  {a.section_title} · {a.institute_group_name || a.institute_group} · {a.executor}{' '}
                  <Badge tone={a.independent_review ? 'warning' : 'info'}>
                    {a.role === 'independent_reviewer'
                      ? '独立审阅'
                      : a.role === 'co_researcher'
                        ? '协作研究'
                        : '主写'}
                  </Badge>
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() =>
                    setCfg({
                      ...cfg,
                      section_assignments: cfg.section_assignments.filter((_, i) => i !== idx),
                    })
                  }
                >
                  移除
                </Button>
              </div>
            ))}
          </div>
        ) : null}
      </div>

      <div className="rwb-stack-xs">
        <strong className="rwb-muted-sm">能力四档约束（必用 / 推荐 / 可选 / 禁用）</strong>
        <div className="rwb-action-row">
          <input
            className="rwb-input"
            aria-label="能力标识"
            placeholder="Skill / Tool / Framework 标识"
            value={newCapId}
            onChange={(e) => setNewCapId(e.target.value)}
          />
          <Select
            aria-label="能力类型"
            value={newCapKind}
            onChange={(e) => setNewCapKind(e.target.value as 'skill' | 'tool' | 'framework')}
          >
            <option value="skill">Skill</option>
            <option value="tool">工具</option>
            <option value="framework">研究框架</option>
          </Select>
          <Select
            aria-label="约束档位"
            value={newCapTier}
            onChange={(e) => setNewCapTier(e.target.value as CapabilityTierType)}
          >
            <option value="required">必用</option>
            <option value="recommended">推荐</option>
            <option value="optional">可选</option>
            <option value="disabled">禁用</option>
          </Select>
          <Select
            aria-label="作用范围"
            value={newCapScope}
            onChange={(e) => setNewCapScope(e.target.value as 'report' | 'section')}
          >
            <option value="report">整份报告</option>
            <option value="section">指定章节</option>
          </Select>
          {newCapScope === 'section' ? (
            <input
              className="rwb-input"
              aria-label="约束章节 ID"
              placeholder="章节 ID"
              value={newCapSection}
              onChange={(e) => setNewCapSection(e.target.value)}
            />
          ) : null}
          <Button size="sm" variant="secondary" onClick={addConstraint}>
            添加约束
          </Button>
        </div>
        {cfg.capability_constraints.length ? (
          <div className="rwb-stack-xs">
            {cfg.capability_constraints.map((c, idx) => (
              <div key={`${c.id}-${idx}`} className="rwb-list-row rwb-report-hairline-row">
                <span>
                  <Badge tone={TIER_TONE[c.tier]}>{TIER_LABEL[c.tier]}</Badge> {c.id}（{c.kind}
                  {c.scope === 'section' ? ` · ${c.section_id}` : ''}）
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() =>
                    setCfg({
                      ...cfg,
                      capability_constraints: cfg.capability_constraints.filter((_, i) => i !== idx),
                    })
                  }
                >
                  移除
                </Button>
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}

export function RunCollaborationSection({
  runId,
  defaultSectionTitle,
  locked,
  compact,
  onSavedWorkflow,
}: {
  runId: string;
  defaultSectionTitle?: string;
  locked?: boolean;
  compact?: boolean;
  onSavedWorkflow?: (workflowId: string) => void;
}) {
  const [data, setData] = useState<RunCollaborationsResponse | null>(null);
  const [adding, setAdding] = useState(false);
  const [sectionTitle, setSectionTitle] = useState(defaultSectionTitle || '');
  const [group, setGroup] = useState('strategy');
  const [role, setRole] = useState<'research' | 'independent_review' | 'verification'>('independent_review');
  const [depth, setDepth] = useState<ResearchDepthTier>('L4');
  const [instruction, setInstruction] = useState('');
  const [notice, setNotice] = useState<string>('');
  const [saveModalOpen, setSaveModalOpen] = useState(false);

  const load = useCallback(async () => {
    try {
      const resp = await reportRequest<RunCollaborationsResponse>(
        `${readApiBase()}/api/research/report-runs/${encodeURIComponent(runId)}/collaborations`,
      );
      setData(resp);
    } catch {
      // Ignore transient load issues for legacy runs
    }
  }, [runId]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (defaultSectionTitle && !sectionTitle) {
      setSectionTitle(defaultSectionTitle);
    }
  }, [defaultSectionTitle, sectionTitle]);

  const handleAdd = async () => {
    if (!sectionTitle.trim() || !instruction.trim()) return;
    setAdding(true);
    setNotice('');
    try {
      const secId = sectionTitle.trim().toLowerCase().replace(/\s+/g, '_').slice(0, 64);
      const resp = await reportRequest<RunCollaborationsResponse>(
        `${readApiBase()}/api/research/report-runs/${encodeURIComponent(runId)}/collaborations`,
        {
          method: 'POST',
          body: JSON.stringify({
            section_id: secId,
            section_title: sectionTitle.trim(),
            institute_group: group,
            role,
            depth,
            instruction: instruction.trim(),
            elevate_section_depth: true,
          }),
        },
      );
      setData(resp);
      setInstruction('');
      setNotice(`已追加「${sectionTitle.trim()}」协作任务，其他章节进度保持不变。`);
    } catch (err) {
      setNotice((err as Error).message || '追加协作失败');
    } finally {
      setAdding(false);
    }
  };

  return (
    <section className="rwb-stack-sm">
      <div className="rwb-list-row">
        <h3>
          研究所协作与流程复用
          {data?.summary.total ? ` · ${data.summary.total}` : ''}
        </h3>
        <Button size="sm" variant="secondary" onClick={() => setSaveModalOpen(true)}>
          保存为生产流程
        </Button>
      </div>

      {data?.summary.unresolved_divergences ? (
        <StatusBanner tone="warning" title="存在未解决分歧">
          当前有 {data.summary.unresolved_divergences} 处多组观点分歧待审阅人裁决。
        </StatusBanner>
      ) : null}

      {notice ? <small className="rwb-muted-sm">{notice}</small> : null}

      {!locked ? (
        <div className="rwb-stack-xs">
          <div className={compact ? 'rwb-stack-xs' : 'rwb-action-row'}>
            <input
              className="rwb-input"
              aria-label="追加协作章节"
              placeholder="目标章节（如 第三章 资金流向分析）"
              value={sectionTitle}
              onChange={(e) => setSectionTitle(e.target.value)}
            />
            <Select
              aria-label="追加研究组"
              value={group}
              onChange={(e) => setGroup(e.target.value)}
            >
              {(data?.institute_groups || [
                { id: 'strategy', name: '策略研究', division: '总量研究' },
                { id: 'quant', name: '金工量化', division: '总量研究' },
                { id: 'macro', name: '宏观经济', division: '总量研究' },
              ]).map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
            </Select>
            <Select
              aria-label="协作角色"
              value={role}
              onChange={(e) =>
                setRole(e.target.value as 'research' | 'independent_review' | 'verification')
              }
            >
              <option value="independent_review">独立复核</option>
              <option value="research">主动补查</option>
              <option value="verification">数据核验</option>
            </Select>
            <Select
              aria-label="提升深度"
              value={depth}
              onChange={(e) => setDepth(e.target.value as ResearchDepthTier)}
            >
              {(['L2', 'L3', 'L4', 'L5'] as ResearchDepthTier[]).map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </Select>
          </div>
          <textarea
            className="rwb-textarea"
            rows={2}
            aria-label="协作要求"
            placeholder="例如：请策略研究组复核第三章净流入放缓归因，并列出反证与分歧"
            value={instruction}
            onChange={(e) => setInstruction(e.target.value)}
          />
          <div className="rwb-action-row">
            <Button
              size="sm"
              variant="primary"
              pending={adding}
              disabled={!sectionTitle.trim() || !instruction.trim()}
              onClick={() => void handleAdd()}
            >
              追加章节协作
            </Button>
          </div>
        </div>
      ) : null}

      {data?.items.length ? (
        <div className="rwb-stack-xs">
          {data.items.map((item) => (
            <div key={item.id} className="rwb-report-hairline-row rwb-stack-xs">
              <div className="rwb-list-row">
                <strong>
                  {item.section_title} · {item.institute_group_name || item.institute_group}
                </strong>
                <span>
                  <Badge tone={DEPTH_BADGE_TONE[item.depth]}>{item.depth}</Badge>{' '}
                  <Badge tone={COLLAB_STATUS_TONE[item.status]}>
                    {COLLAB_STATUS_LABEL[item.status]}
                  </Badge>
                </span>
              </div>
              <small className="rwb-muted-sm">{item.instruction}</small>
              {(item.actual_executor || item.skills_used.length > 0 || item.data_sources.length > 0) ? (
                <small className="rwb-muted-sm">
                  执行：{item.actual_executor || item.executor}
                  {item.skills_used.length ? ` · Skill：${item.skills_used.join(', ')}` : ''}
                  {item.data_sources.length ? ` · 来源：${item.data_sources.join(', ')}` : ''}
                </small>
              ) : null}
              {item.conclusion ? <p>{item.conclusion}</p> : null}
              {item.missing_sources.length > 0 ? (
                <small className="rwb-muted-sm">
                  暂不可读来源：{item.missing_sources.join('、')}（已保留其他章节进度
                  {item.affected_objects.length
                    ? `，受影响 ${item.affected_objects.length} 处数值`
                    : ''}
                  ）
                </small>
              ) : null}
              {item.divergences.map((div, idx) => (
                <div key={`${item.id}-div-${idx}`} className="rwb-muted-sm">
                  分歧「{div.topic}」：{div.viewpoint_a} vs {div.viewpoint_b}{' '}
                  <Badge tone={div.resolved ? 'success' : 'warning'}>
                    {div.resolved ? '已裁决' : '待解决'}
                  </Badge>
                </div>
              ))}
            </div>
          ))}
        </div>
      ) : (
        <small className="rwb-muted-sm">暂未追加额外章节协作任务。</small>
      )}

      <SaveAsWorkflowModal
        open={saveModalOpen}
        runId={runId}
        onClose={() => setSaveModalOpen(false)}
        onSaved={(wfId) => {
          setSaveModalOpen(false);
          setNotice(`已保存为可复用生产流程：${wfId}`);
          onSavedWorkflow?.(wfId);
        }}
      />
    </section>
  );
}

export function SaveAsWorkflowModal({
  open,
  runId,
  onClose,
  onSaved,
}: {
  open: boolean;
  runId: string;
  onClose: () => void;
  onSaved: (workflowId: string) => void;
}) {
  const [mode, setMode] = useState<'create_workflow' | 'update_project'>('create_workflow');
  const [workflowId, setWorkflowId] = useState('');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (open) {
      setError('');
      const suffix = runId.slice(-6).toLowerCase().replace(/[^a-z0-9]/g, 'x');
      setWorkflowId((prev) => prev || `flow-${suffix}`);
    }
  }, [open, runId]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError('');
    try {
      const resp = await reportRequest<{ target_workflow_id: string }>(
        `${readApiBase()}/api/research/report-runs/${encodeURIComponent(runId)}/save-as-workflow`,
        {
          method: 'POST',
          body: JSON.stringify({
            mode,
            workflow_id: workflowId.trim(),
            name: name.trim(),
            description: description.trim(),
            publish: true,
            include_orchestration: true,
            include_steps: true,
          }),
        },
      );
      onSaved(resp.target_workflow_id);
    } catch (err) {
      setError((err as Error).message || '保存生产流程失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <GlassModal
      open={open}
      title="保存为生产流程"
      onClose={onClose}
      footer={
        <div className="rwb-action-row">
          <Button size="sm" variant="ghost" onClick={onClose}>
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            pending={saving}
            disabled={mode === 'create_workflow' && (!workflowId.trim() || !name.trim())}
            onClick={(e) => void handleSubmit(e)}
          >
            保存流程
          </Button>
        </div>
      }
    >
      <form className="rwb-stack-sm" onSubmit={(e) => void handleSubmit(e)}>
        <p className="rwb-muted-sm">
          自动提取本期实际采用的执行步骤、研究所分工、研究深度、能力约束、Skill/工具与交付格式，沉淀为可复用的固定报告生产流程。
        </p>
        {error ? <StatusBanner tone="danger" title="保存失败">{error}</StatusBanner> : null}
        <label className="rwb-field">
          <span>保存方式</span>
          <Select
            aria-label="保存方式"
            value={mode}
            onChange={(e) => setMode(e.target.value as 'create_workflow' | 'update_project')}
          >
            <option value="create_workflow">新建独立生产流程（发布 v1）</option>
            <option value="update_project">回写并更新当前报告项目流程</option>
          </Select>
        </label>
        {mode === 'create_workflow' ? (
          <>
            <label className="rwb-field">
              <span>新流程 ID（小写字母、数字和连字符）</span>
              <input
                className="rwb-input"
                aria-label="新流程 ID"
                value={workflowId}
                onChange={(e) => setWorkflowId(e.target.value)}
                placeholder="例如 etf-weekly-reusable"
              />
            </label>
            <label className="rwb-field">
              <span>新流程名称</span>
              <input
                className="rwb-input"
                aria-label="新流程名称"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="例如 ETF 周报标准生产流程"
              />
            </label>
          </>
        ) : null}
        <label className="rwb-field">
          <span>流程说明（可选）</span>
          <textarea
            className="rwb-textarea"
            rows={2}
            aria-label="流程说明"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="说明适用场景、分工角色与交付要求"
          />
        </label>
      </form>
    </GlassModal>
  );
}
