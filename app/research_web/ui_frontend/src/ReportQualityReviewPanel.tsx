import { useCallback, useEffect, useState } from 'react';
import { Badge, Button, SegmentedControl, Select, StatusBanner } from './components';
import {
  reportRequest,
  type QualityPolicyConfig,
  type ReviewModeType,
  type RunReviewPackResponse,
  type WorkflowQualityPolicyResponse,
} from './report-editor-api';

const STATE_LABEL: Record<string, string> = {
  pending: '待核验',
  passed: '已通过',
  warning_accepted: '带说明通过',
  blocked: '阻断',
  approved: '已批准',
  rejected: '已退回',
  draft: '草稿',
  finalized: '已定稿',
  superseded: '已更正',
  delivered: '已交付',
  partial: '部分交付',
};

function stateTone(value: string): 'neutral' | 'info' | 'success' | 'warning' | 'danger' {
  if (value === 'passed' || value === 'approved' || value === 'finalized' || value === 'delivered') {
    return 'success';
  }
  if (value === 'blocked' || value === 'rejected') return 'danger';
  if (value === 'warning_accepted' || value === 'partial') return 'warning';
  return 'neutral';
}

function readApiBase(): string {
  const raw = (globalThis as { __RWB_API_BASE__?: string }).__RWB_API_BASE__;
  return typeof raw === 'string' && raw.trim() ? raw.replace(/\/+$/, '') : '';
}

export function WorkflowQualityPolicySection({ workflowId }: { workflowId: string }) {
  const [data, setData] = useState<WorkflowQualityPolicyResponse | null>(null);
  const [policy, setPolicy] = useState<QualityPolicyConfig | null>(null);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{ tone: 'success' | 'danger'; text: string } | null>(null);

  const load = useCallback(async () => {
    try {
      const resp = await reportRequest<WorkflowQualityPolicyResponse>(
        `${readApiBase()}/api/research/report-workflows/${encodeURIComponent(workflowId)}/quality-policy`,
      );
      setData(resp);
      setPolicy(resp.policy);
    } catch (err) {
      setNotice({ tone: 'danger', text: (err as Error).message || '加载质检策略失败' });
    }
  }, [workflowId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSave = async () => {
    if (!policy) return;
    setSaving(true);
    setNotice(null);
    try {
      const updated = await reportRequest<WorkflowQualityPolicyResponse>(
        `${readApiBase()}/api/research/report-workflows/${encodeURIComponent(workflowId)}/quality-policy`,
        {
          method: 'PUT',
          body: JSON.stringify({
            review_mode: policy.review_mode,
            agent_auto_check: policy.agent_auto_check,
            rules: policy.rules,
          }),
        },
      );
      setData(updated);
      setPolicy(updated.policy);
      setNotice({ tone: 'success', text: '8 维质量检查规则与审阅定稿策略已保存。' });
    } catch (err) {
      setNotice({ tone: 'danger', text: (err as Error).message || '保存质检策略失败' });
    } finally {
      setSaving(false);
    }
  };

  if (!policy || !data) return null;

  return (
    <div className="rwb-rep-subblock rwb-stack-md">
      <header className="rwb-rep-pane-head">
        <div>
          <h3>八维质量检查与审阅定稿规则</h3>
          <p className="rwb-muted-sm">
            配置 8 项质检维度、严重程度与定稿阻断条件；默认由 Agent 在权限内检查修订，人工最终定稿。
          </p>
        </div>
        <Button size="sm" variant="primary" pending={saving} onClick={() => void handleSave()}>
          保存质检规则
        </Button>
      </header>

      {notice ? (
        <StatusBanner tone={notice.tone} title={notice.tone === 'success' ? '已保存' : '质检提示'}>
          {notice.text}
        </StatusBanner>
      ) : null}

      <label className="rwb-field">
        <span>审阅与定稿模式</span>
        <Select
          aria-label="审阅与定稿模式"
          value={policy.review_mode}
          onChange={(e) =>
            setPolicy({ ...policy, review_mode: e.target.value as ReviewModeType })
          }
        >
          {data.review_modes.map((m) => (
            <option key={m.id} value={m.id}>
              {m.label}
            </option>
          ))}
        </Select>
      </label>

      <div className="rwb-stack-xs">
        {policy.rules.map((rule, idx) => {
          const meta = data.dimensions.find((d) => d.id === rule.dimension);
          return (
            <div key={rule.dimension} className="rwb-list-row rwb-report-hairline-row">
              <span>
                <strong>{meta?.label || rule.dimension}</strong>{' '}
                <small className="rwb-muted-sm">{meta?.description || ''}</small>
              </span>
              <div className="rwb-action-row">
                <Select
                  aria-label={`${meta?.label || rule.dimension}严重程度`}
                  value={rule.severity}
                  onChange={(e) =>
                    setPolicy({
                      ...policy,
                      rules: policy.rules.map((r, i) =>
                        i === idx
                          ? {
                              ...r,
                              severity: e.target.value as 'blocker' | 'warning' | 'info',
                              block_finalization: e.target.value === 'blocker',
                            }
                          : r,
                      ),
                    })
                  }
                >
                  <option value="blocker">阻断定稿</option>
                  <option value="warning">告警（可带说明放行）</option>
                  <option value="info">提示</option>
                </Select>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function RunQualityReviewSection({
  runId,
  activeFilename,
  activeObjectId,
  activeLabel,
  locked,
  onLocateObject,
  onMutated,
}: {
  runId: string;
  activeFilename?: string;
  activeObjectId?: string;
  activeLabel?: string;
  locked?: boolean;
  onLocateObject?: (objectId: string) => void;
  onMutated?: () => Promise<void> | void;
}) {
  const [pack, setPack] = useState<RunReviewPackResponse | null>(null);
  const [tab, setTab] = useState<'issues' | 'diff' | 'annotations'>('issues');
  const [checking, setChecking] = useState(false);
  const [busyId, setBusyId] = useState('');
  const [waiveNotes, setWaiveNotes] = useState<Record<string, string>>({});
  const [newComment, setNewComment] = useState('');
  const [notice, setNotice] = useState('');

  const load = useCallback(async () => {
    try {
      const q = activeFilename ? `?filename=${encodeURIComponent(activeFilename)}` : '';
      const resp = await reportRequest<RunReviewPackResponse>(
        `${readApiBase()}/api/research/report-runs/${encodeURIComponent(runId)}/review-pack${q}`,
      );
      setPack(resp);
    } catch {
      // Ignore legacy runs without review pack
    }
  }, [runId, activeFilename]);

  useEffect(() => {
    void load();
  }, [load]);

  const runCheck = async () => {
    setChecking(true);
    setNotice('');
    try {
      await reportRequest(
        `${readApiBase()}/api/research/report-runs/${encodeURIComponent(runId)}/quality-check`,
        {
          method: 'POST',
          body: JSON.stringify({ filename: activeFilename || '' }),
        },
      );
      await load();
      setNotice('已完成 8 维自动质检并更新 6 项独立状态。');
    } catch (err) {
      setNotice((err as Error).message || '质检执行失败');
    } finally {
      setChecking(false);
    }
  };

  const resolveIssue = async (
    issueId: string,
    action: 'apply_fix' | 'accept_with_note' | 'mark_fixed',
  ) => {
    setBusyId(issueId);
    setNotice('');
    try {
      await reportRequest(
        `${readApiBase()}/api/research/report-runs/${encodeURIComponent(runId)}/quality-issues/${encodeURIComponent(issueId)}/resolve`,
        {
          method: 'POST',
          body: JSON.stringify({
            action,
            acceptance_note: waiveNotes[issueId] || '',
          }),
        },
      );
      await load();
      await onMutated?.();
    } catch (err) {
      setNotice((err as Error).message || '处理质检项失败');
    } finally {
      setBusyId('');
    }
  };

  const addAnnotation = async () => {
    if (!activeFilename || !activeObjectId || !newComment.trim()) return;
    setBusyId('ann-new');
    setNotice('');
    try {
      await reportRequest(
        `${readApiBase()}/api/research/report-runs/${encodeURIComponent(runId)}/annotations`,
        {
          method: 'POST',
          body: JSON.stringify({
            filename: activeFilename,
            object_id: activeObjectId,
            label: activeLabel || activeObjectId,
            comment: newComment.trim(),
          }),
        },
      );
      setNewComment('');
      await load();
    } catch (err) {
      setNotice((err as Error).message || '添加批注失败');
    } finally {
      setBusyId('');
    }
  };

  if (!pack) return null;
  const s = pack.six_states;
  const sixItems = [
    { key: '数据核验', val: s.data_check },
    { key: '内容质量', val: s.content_quality },
    { key: '文件质量', val: s.file_quality },
    { key: '人工审阅', val: s.human_review },
    { key: '正式定稿', val: s.finalization },
    { key: '实际交付', val: s.delivery },
  ];

  return (
    <section className="rwb-stack-sm">
      <div className="rwb-list-row">
        <h3>六项独立状态与八维质检</h3>
        {!locked ? (
          <Button size="sm" variant="secondary" pending={checking} onClick={() => void runCheck()}>
            运行 8 维质检
          </Button>
        ) : null}
      </div>

      <div className="rwb-action-row">
        {sixItems.map((item) => (
          <span key={item.key} className="rwb-muted-sm">
            {item.key}{' '}
            <Badge tone={stateTone(item.val)}>{STATE_LABEL[item.val] || item.val}</Badge>
          </span>
        ))}
      </div>

      {!s.can_finalize && s.blocking_reasons.length > 0 ? (
        <StatusBanner tone="danger" title="存在定稿阻断项">
          {s.blocking_reasons.join('；')}
        </StatusBanner>
      ) : null}

      {notice ? <small className="rwb-muted-sm">{notice}</small> : null}

      <SegmentedControl
        label="审阅视图"
        hideLegend
        value={tab}
        onChange={(v) => setTab(v as 'issues' | 'diff' | 'annotations')}
        options={[
          { value: 'issues', label: `问题 ${pack.issues.length}` },
          { value: 'diff', label: `差异 ${pack.diff.changes.length}` },
          { value: 'annotations', label: `批注 ${pack.annotations.length}` },
        ]}
      />

      {tab === 'issues' ? (
        pack.issues.length ? (
          <div className="rwb-stack-xs">
            {pack.issues.map((issue) => (
              <div key={issue.id} className="rwb-report-hairline-row rwb-stack-xs">
                <div className="rwb-list-row">
                  <strong>
                    [{issue.dimension_label}] {issue.title}
                  </strong>
                  <Badge
                    tone={
                      issue.status === 'fixed'
                        ? 'success'
                        : issue.status === 'accepted_with_note'
                          ? 'warning'
                          : issue.block_finalization
                            ? 'danger'
                            : 'info'
                    }
                  >
                    {issue.status === 'fixed'
                      ? '已修复'
                      : issue.status === 'accepted_with_note'
                        ? '已带说明接受'
                        : issue.block_finalization
                          ? '阻断'
                          : '告警'}
                  </Badge>
                </div>
                <small className="rwb-muted-sm">{issue.detail}</small>
                {issue.acceptance_note ? (
                  <small className="rwb-muted-sm">接受理由：{issue.acceptance_note}</small>
                ) : null}
                {issue.status === 'open' && !locked ? (
                  <div className="rwb-stack-xs">
                    <div className="rwb-action-row">
                      {issue.object_id && onLocateObject ? (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => onLocateObject(issue.object_id)}
                        >
                          定位
                        </Button>
                      ) : null}
                      {issue.suggested_text ? (
                        <Button
                          size="sm"
                          variant="primary"
                          pending={busyId === issue.id}
                          onClick={() => void resolveIssue(issue.id, 'apply_fix')}
                        >
                          采纳修复
                        </Button>
                      ) : null}
                    </div>
                    {!issue.block_finalization ? (
                      <div className="rwb-action-row">
                        <input
                          className="rwb-input"
                          aria-label={`接受理由 ${issue.id}`}
                          placeholder="填写接受非阻断缺项的理由"
                          value={waiveNotes[issue.id] || ''}
                          onChange={(e) =>
                            setWaiveNotes((prev) => ({ ...prev, [issue.id]: e.target.value }))
                          }
                        />
                        <Button
                          size="sm"
                          variant="secondary"
                          pending={busyId === issue.id}
                          disabled={!(waiveNotes[issue.id] || '').trim()}
                          onClick={() => void resolveIssue(issue.id, 'accept_with_note')}
                        >
                          带说明接受
                        </Button>
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </div>
            ))}
          </div>
        ) : (
          <small className="rwb-muted-sm">当前无待处理质检问题。</small>
        )
      ) : null}

      {tab === 'diff' ? (
        pack.diff.changes.length ? (
          <div className="rwb-stack-xs">
            {pack.diff.changes.map((chg) => (
              <div key={chg.object_id} className="rwb-report-hairline-row rwb-stack-xs">
                <div className="rwb-list-row">
                  <strong>{chg.label}</strong>
                  {onLocateObject ? (
                    <Button size="sm" variant="ghost" onClick={() => onLocateObject(chg.object_id)}>
                      定位
                    </Button>
                  ) : null}
                </div>
                <small className="rwb-muted-sm">修改前：{chg.before || '（空）'}</small>
                <small>修改后：{chg.after || '（空）'}</small>
              </div>
            ))}
          </div>
        ) : (
          <small className="rwb-muted-sm">暂无可对比的修订版本差异。</small>
        )
      ) : null}

      {tab === 'annotations' ? (
        <div className="rwb-stack-xs">
          {!locked && activeFilename && activeObjectId ? (
            <div className="rwb-action-row">
              <input
                className="rwb-input"
                aria-label="原位批注内容"
                placeholder={`对「${activeLabel || activeObjectId}」添加原位批注`}
                value={newComment}
                onChange={(e) => setNewComment(e.target.value)}
              />
              <Button
                size="sm"
                variant="primary"
                pending={busyId === 'ann-new'}
                disabled={!newComment.trim()}
                onClick={() => void addAnnotation()}
              >
                添加批注
              </Button>
            </div>
          ) : null}
          {pack.annotations.length ? (
            pack.annotations.map((ann) => (
              <div key={ann.id} className="rwb-report-hairline-row rwb-stack-xs">
                <div className="rwb-list-row">
                  <strong>
                    {ann.label} · {ann.author}
                  </strong>
                  <Badge tone={ann.status === 'resolved' ? 'success' : 'warning'}>
                    {ann.status === 'resolved' ? '已复核' : '待处理'}
                  </Badge>
                </div>
                <small>{ann.comment}</small>
                {ann.verification_note ? (
                  <small className="rwb-muted-sm">复核记录：{ann.verification_note}</small>
                ) : null}
              </div>
            ))
          ) : (
            <small className="rwb-muted-sm">暂无原位审阅批注。</small>
          )}
        </div>
      ) : null}
    </section>
  );
}
