import { useEffect, useMemo, useState } from 'react';
import { Badge, Button, Select, StatusBanner, ToggleSwitch } from '../../components';
import { SCENARIO_MODE_LABELS, computeRoutingDiff } from '../model';
import type { RoutingDiffEntry, RoutingPolicyRule } from '../types';

export interface RoutingPolicyModuleProps {
  policies: RoutingPolicyRule[];
  canEditSharedPolicy: boolean;
  onCommitPolicies: (nextPolicies: RoutingPolicyRule[], diffs: RoutingDiffEntry[]) => void;
}

const SCENARIO_ENTRIES = Object.entries(SCENARIO_MODE_LABELS) as Array<
  [RoutingPolicyRule['scenarioMode'], string]
>;

export function RoutingPolicyModule({
  policies,
  canEditSharedPolicy,
  onCommitPolicies,
}: RoutingPolicyModuleProps) {
  const [draft, setDraft] = useState<RoutingPolicyRule[]>(policies);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [savedNotice, setSavedNotice] = useState('');

  useEffect(() => {
    setDraft(policies);
  }, [policies]);

  const diffs = useMemo(() => computeRoutingDiff(policies, draft), [policies, draft]);

  const updateRule = (domainId: string, updater: (rule: RoutingPolicyRule) => RoutingPolicyRule) => {
    setSavedNotice('');
    setConfirmOpen(false);
    setDraft((prev) => prev.map((r) => (r.domainId === domainId ? updater(r) : r)));
  };

  const handlePrimaryChange = (domainId: string, nextPrimary: string) => {
    updateRule(domainId, (rule) => {
      const rest = rule.availableSourceIds.filter((id) => id !== nextPrimary);
      return {
        ...rule,
        primarySourceId: nextPrimary,
        fallbackSourceIds: rest,
      };
    });
  };

  const promoteFallback = (domainId: string, sourceId: string) => {
    updateRule(domainId, (rule) => {
      const idx = rule.fallbackSourceIds.indexOf(sourceId);
      if (idx < 0) return rule;
      if (idx === 0) {
        // Promote first fallback to primary
        const nextFallbacks = [
          rule.primarySourceId,
          ...rule.fallbackSourceIds.filter((id) => id !== sourceId),
        ].filter((id) => id && id !== sourceId);
        return {
          ...rule,
          primarySourceId: sourceId,
          fallbackSourceIds: nextFallbacks,
        };
      }
      const next = [...rule.fallbackSourceIds];
      [next[idx - 1], next[idx]] = [next[idx], next[idx - 1]];
      return { ...rule, fallbackSourceIds: next };
    });
  };

  const handleDiscard = () => {
    setDraft(policies);
    setConfirmOpen(false);
    setSavedNotice('');
  };

  const handleConfirmSave = () => {
    if (diffs.length === 0) return;
    onCommitPolicies(draft, diffs);
    setConfirmOpen(false);
    setSavedNotice(`已保存 ${diffs.length} 项路由策略变更并记入审计日志。`);
  };

  return (
    <div className="rwb-dhc-section" data-datahub-module="routing">
      <StatusBanner tone="neutral" title="共享选源与路由策略保护">
        <span>
          临时查询切换来源不会改写长期默认源；变更共享主/备路由必须先核对修改前后差异（Before / After Diff）并明确确认。
          {!canEditSharedPolicy ? ' 当前角色仅可预览策略，保存共享默认路由需管理员权限。' : ''}
        </span>
      </StatusBanner>

      {savedNotice ? (
        <StatusBanner tone="success" onDismiss={() => setSavedNotice('')} data-routing-saved-notice="">
          {savedNotice}
        </StatusBanner>
      ) : null}

      <div className="rwb-dhc-section-head">
        <h3 className="rwb-dhc-section-title">
          <span>按研究域配置主源与备用优先级</span>
          <span className="rwb-dhc-section-meta rwb-dhc-num">{draft.length} 个域</span>
        </h3>
        <div className="rwb-dhc-toolbar-group">
          {diffs.length > 0 ? (
            <>
              <Button variant="ghost" size="sm" onClick={handleDiscard} data-routing-discard="">
                重置
              </Button>
              <Button
                variant="primary"
                size="sm"
                data-routing-preview-diff=""
                onClick={() => setConfirmOpen(true)}
              >
                核对差异 ({diffs.length})
              </Button>
            </>
          ) : (
            <Badge tone="neutral" size="sm">
              无未保存改动
            </Badge>
          )}
        </div>
      </div>

      {/* Before/After Diff Confirmation Preview */}
      {confirmOpen && diffs.length > 0 ? (
        <section
          className="rwb-dhc-diff-box"
          data-routing-diff-preview=""
          aria-label="保存前差异确认预览"
        >
          <div className="rwb-dhc-section-head">
            <h4 className="rwb-dhc-section-title">保存前差异确认（Before → After）</h4>
            <Badge tone="warning" size="sm">
              共 {diffs.length} 项变更
            </Badge>
          </div>
          <div>
            {diffs.map((d) => (
              <div
                key={`${d.domainId}-${d.field}`}
                className="rwb-dhc-diff-row"
                data-routing-diff-row={`${d.domainId}:${d.field}`}
              >
                <span>
                  {d.domainName} ·{' '}
                  {d.field === 'primarySourceId'
                    ? '主数据源'
                    : d.field === 'fallbackSourceIds'
                      ? '备用顺序'
                      : d.field === 'allowFallback'
                        ? '回退开关'
                        : '场景模式'}
                </span>
                <span className="rwb-dhc-diff-before">变更前：{d.before}</span>
                <span className="rwb-dhc-diff-after">变更后：{d.after}</span>
              </div>
            ))}
          </div>
          <div className="rwb-dhc-toolbar">
            <span className="rwb-dhc-subtitle">
              {canEditSharedPolicy
                ? '确认后将更新共享路由配置并写入只读审计日志。'
                : '当前角色无共享策略写权限；提交将被拒绝并记入审计日志。'}
            </span>
            <div className="rwb-dhc-toolbar-group">
              <Button variant="ghost" size="sm" onClick={() => setConfirmOpen(false)}>
                取消
              </Button>
              <Button
                variant="primary"
                size="sm"
                data-routing-confirm-save=""
                onClick={handleConfirmSave}
              >
                保存
              </Button>
            </div>
          </div>
        </section>
      ) : null}

      <div className="rwb-dhc-table-scroll">
        <table className="rwb-dhc-table" data-routing-policy-table="">
          <thead>
            <tr>
              <th>研究域</th>
              <th>主数据源 (Primary)</th>
              <th>备用顺序 (Fallback)</th>
              <th>场景规则</th>
              <th>允许回退</th>
            </tr>
          </thead>
          <tbody>
            {draft.map((rule) => (
              <tr key={rule.domainId} data-routing-domain={rule.domainId}>
                <td>
                  <div className="rwb-dhc-list-title">{rule.domainName}</div>
                  <div className="rwb-dhc-mono">{rule.domainId}</div>
                </td>
                <td>
                  <Select
                    aria-label={`${rule.domainName}主数据源`}
                    data-routing-primary-select={rule.domainId}
                    value={rule.primarySourceId}
                    onChange={(event) => handlePrimaryChange(rule.domainId, event.target.value)}
                  >
                    {(rule.availableSourceIds.length > 0
                      ? rule.availableSourceIds
                      : [rule.primarySourceId]
                    ).map((sid) => (
                      <option key={sid} value={sid}>
                        {sid}
                      </option>
                    ))}
                  </Select>
                </td>
                <td>
                  {rule.fallbackSourceIds.length > 0 ? (
                    <div className="rwb-dhc-toolbar-group">
                      {rule.fallbackSourceIds.map((fb, idx) => (
                        <button
                          key={fb}
                          type="button"
                          className="rwb-dhc-chip"
                          data-routing-promote={`${rule.domainId}:${fb}`}
                          data-tooltip={`点击将 ${fb} 向前提升优先级`}
                          onClick={() => promoteFallback(rule.domainId, fb)}
                        >
                          <span className="rwb-dhc-chip-count">#{idx + 2}</span>
                          <span className="rwb-dhc-mono">{fb}</span>
                        </button>
                      ))}
                    </div>
                  ) : (
                    <span className="rwb-dhc-subtitle">无备用源</span>
                  )}
                </td>
                <td>
                  <Select
                    aria-label={`${rule.domainName}场景规则`}
                    data-routing-scenario-select={rule.domainId}
                    value={rule.scenarioMode}
                    onChange={(event) =>
                      updateRule(rule.domainId, (r) => ({
                        ...r,
                        scenarioMode: event.target.value as RoutingPolicyRule['scenarioMode'],
                        allowFallback:
                          event.target.value === 'backtest_locked' ? false : r.allowFallback,
                      }))
                    }
                  >
                    {SCENARIO_ENTRIES.map(([val, label]) => (
                      <option key={val} value={val}>
                        {label}
                      </option>
                    ))}
                  </Select>
                </td>
                <td>
                  <ToggleSwitch
                    label={rule.allowFallback ? '开启' : '锁定'}
                    checked={rule.allowFallback}
                    disabled={rule.scenarioMode === 'backtest_locked'}
                    data-routing-fallback-toggle={rule.domainId}
                    onChange={(event) =>
                      updateRule(rule.domainId, (r) => ({
                        ...r,
                        allowFallback: event.currentTarget.checked,
                      }))
                    }
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
