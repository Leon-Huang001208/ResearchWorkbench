import { useEffect, useMemo, useState } from 'react';
import { Button, GlassModal, Select } from './components';
import { cleanHarnessDisplayName, ProviderIcon, ShellIcon } from './icons';
import type { CrossReviewPerspective } from './fingpt-m2-types';
import type { HarnessPickerProviderItem } from './workspace-types';

export interface FinGPTCrossReviewSubmitPayload {
  targetTurnId?: string;
  reviewerHarnessId: string;
  reviewerModel?: string;
  reviewerReasoningEffort?: string;
  perspective: CrossReviewPerspective;
  instructions?: string;
}

export interface FinGPTCrossReviewModalProps {
  open: boolean;
  targetTurnId?: string;
  targetHarnessId?: string;
  targetHarnessName?: string;
  targetModel?: string;
  providers: HarnessPickerProviderItem[];
  busy?: boolean;
  error?: string;
  onClose: () => void;
  onSubmit: (payload: FinGPTCrossReviewSubmitPayload) => void | Promise<void>;
}

export const CROSS_REVIEW_PERSPECTIVE_OPTIONS: ReadonlyArray<{
  id: CrossReviewPerspective;
  label: string;
  shortLabel: string;
  description: string;
  icon: string;
}> = [
  {
    id: 'data_audit',
    label: '数据口径与数字核验',
    shortLabel: '数据口径核验',
    description: '重读来源与底表，逐项核验财务口径与引用一致',
    icon: 'database',
  },
  {
    id: 'red_team',
    label: '反方质疑与逻辑漏洞',
    shortLabel: '反方压力测试',
    description: '对手方视角挑战核心假设、估值盲区与下行风险',
    icon: 'shield',
  },
  {
    id: 'comprehensive',
    label: '综合独立复核',
    shortLabel: '综合独立复核',
    description: '兼顾数据核对与反方质疑，输出可执行修正建议',
    icon: 'listChecks',
  },
];

export function pickSuggestedReviewer(
  providers: HarnessPickerProviderItem[],
  targetHarnessId?: string,
): HarnessPickerProviderItem | null {
  const ready = providers.filter((prov) => prov.available && !prov.disabled);
  if (!ready.length) return null;
  if (targetHarnessId) {
    const different = ready.find((prov) => prov.id !== targetHarnessId);
    if (different) return different;
  }
  return ready[0];
}

export function FinGPTCrossReviewModal({
  open,
  targetTurnId,
  targetHarnessId,
  targetHarnessName,
  targetModel,
  providers,
  busy = false,
  error = '',
  onClose,
  onSubmit,
}: FinGPTCrossReviewModalProps) {
  const readyProviders = useMemo(
    () => providers.filter((prov) => prov.available && !prov.disabled),
    [providers],
  );
  const suggested = useMemo(
    () => pickSuggestedReviewer(readyProviders, targetHarnessId),
    [readyProviders, targetHarnessId],
  );

  const [reviewerHarnessId, setReviewerHarnessId] = useState<string>(suggested?.id || '');
  const [reviewerModel, setReviewerModel] = useState<string>(
    suggested?.defaultModel || suggested?.models?.[0]?.id || '',
  );
  const [reviewerEffort, setReviewerEffort] = useState<string>('');
  const [perspective, setPerspective] = useState<CrossReviewPerspective>('comprehensive');
  const [instructions, setInstructions] = useState<string>('');

  useEffect(() => {
    if (!open) return;
    const initial = pickSuggestedReviewer(readyProviders, targetHarnessId);
    const nextId = initial?.id || '';
    const firstModelObj =
      initial?.models?.find((m) => m.id === initial.defaultModel) ||
      initial?.models?.[0] ||
      null;
    setReviewerHarnessId(nextId);
    setReviewerModel(firstModelObj?.id || initial?.defaultModel || '');
    setReviewerEffort(firstModelObj?.defaultReasoningEffort || firstModelObj?.reasoningLevels?.[0]?.id || '');
    setPerspective('comprehensive');
    setInstructions('');
  }, [open, readyProviders, targetHarnessId, targetTurnId]);

  const selectedProvider = useMemo(
    () => readyProviders.find((p) => p.id === reviewerHarnessId) || readyProviders[0] || null,
    [readyProviders, reviewerHarnessId],
  );

  const selectedModelObj = useMemo(
    () =>
      selectedProvider?.models?.find((m) => m.id === reviewerModel) ||
      selectedProvider?.models?.[0] ||
      null,
    [selectedProvider, reviewerModel],
  );

  const reasoningLevels = selectedModelObj?.reasoningLevels || [];
  const cleanTargetName = cleanHarnessDisplayName(targetHarnessName || targetHarnessId || '');
  const sameAsTarget = Boolean(targetHarnessId && selectedProvider && selectedProvider.id === targetHarnessId);

  const handleSelectProvider = (prov: HarnessPickerProviderItem) => {
    setReviewerHarnessId(prov.id);
    const nextModelObj =
      prov.models.find((m) => m.id === prov.defaultModel) ||
      prov.models[0] ||
      null;
    setReviewerModel(nextModelObj?.id || prov.defaultModel || '');
    setReviewerEffort(nextModelObj?.defaultReasoningEffort || nextModelObj?.reasoningLevels?.[0]?.id || '');
  };

  const handleSelectModel = (nextModelId: string) => {
    setReviewerModel(nextModelId);
    const modelObj = selectedProvider?.models?.find((m) => m.id === nextModelId) || null;
    setReviewerEffort(modelObj?.defaultReasoningEffort || modelObj?.reasoningLevels?.[0]?.id || '');
  };

  const handleSubmit = () => {
    if (!selectedProvider || busy) return;
    const cleanNote = instructions.trim();
    void onSubmit({
      ...(targetTurnId ? { targetTurnId } : {}),
      reviewerHarnessId: selectedProvider.id,
      ...(reviewerModel ? { reviewerModel } : {}),
      ...(reasoningLevels.length && reviewerEffort ? { reviewerReasoningEffort: reviewerEffort } : {}),
      perspective,
      ...(cleanNote ? { instructions: cleanNote.slice(0, 4000) } : {}),
    });
  };

  return (
    <GlassModal
      open={open}
      size="md"
      className="fg-cross-review-modal"
      title="发起交叉复核"
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <div className="fg-cr-dialog" data-cross-review-modal="true">
        {cleanTargetName && (
          <div className="fg-cr-target-note" data-cr-target="true">
            <span>
              复核对象：<strong>{cleanTargetName}</strong>
              {targetModel ? ` · ${targetModel}` : ''} · 原报告只读，以独立卡片追加
            </span>
          </div>
        )}

        <div className="fg-cr-section">
          <div className="fg-cr-section-head">
            <span>选择复核底座</span>
            {readyProviders.length > 1 && targetHarnessId && (
              <small>已自动推荐与主稿不同的就绪底座</small>
            )}
          </div>

          {readyProviders.length === 0 ? (
            <div className="fg-cr-empty" role="status">
              <p>当前暂无已就绪的外置 Harness 底座，请先前往外部 Agent 设置完成配置。</p>
              <a href="#/settings/agents" onClick={onClose}>
                前往外部 Agent 设置
              </a>
            </div>
          ) : (
            <div className="fg-cr-provider-grid" role="radiogroup" aria-label="选择复核底座">
              {readyProviders.map((prov) => {
                const active = selectedProvider?.id === prov.id;
                const cleanName = cleanHarnessDisplayName(prov.name) || prov.id;
                const isPrimary = Boolean(targetHarnessId && prov.id === targetHarnessId);
                return (
                  <button
                    key={prov.id}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    className={`fg-cr-provider-card ${active ? 'is-active' : ''} ${isPrimary && !active ? 'is-primary-muted' : ''}`.trim()}
                    data-cr-provider={prov.id}
                    data-active={active ? 'true' : undefined}
                    disabled={busy}
                    onClick={() => handleSelectProvider(prov)}
                  >
                    <ProviderIcon id={prov.id} size={17} className="fg-cr-provider-icon" />
                    <span className="fg-cr-provider-copy">
                      <span className="fg-cr-provider-name">{cleanName}</span>
                      <small className="fg-cr-provider-sub">
                        {isPrimary ? '当前主稿底座' : prov.defaultModel || prov.models[0]?.label || '默认模型'}
                      </small>
                    </span>
                    {active && <ShellIcon name="check" className="ui-icon fg-cr-provider-check" />}
                  </button>
                );
              })}
            </div>
          )}

          {sameAsTarget && readyProviders.length === 1 && (
            <p className="fg-cr-hint">仅检测到 1 个已就绪外置底座，将以独立上下文执行红蓝复核。</p>
          )}

          {selectedProvider && (selectedProvider.models.length > 0 || reasoningLevels.length > 0) && (
            <div className="fg-cr-model-row">
              {selectedProvider.models.length > 0 && (
                <label className="fg-cr-inline-field">
                  <span>复核模型</span>
                  <Select
                    aria-label="选择复核模型"
                    value={reviewerModel}
                    disabled={busy}
                    onChange={(e) => handleSelectModel(e.target.value)}
                  >
                    {selectedProvider.models.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.label}
                      </option>
                    ))}
                  </Select>
                </label>
              )}
              {reasoningLevels.length > 0 && (
                <label className="fg-cr-inline-field">
                  <span>思考深度</span>
                  <Select
                    aria-label="选择复核思考深度"
                    value={reviewerEffort}
                    disabled={busy}
                    onChange={(e) => setReviewerEffort(e.target.value)}
                  >
                    {reasoningLevels.map((lvl) => (
                      <option key={lvl.id} value={lvl.id}>
                        {lvl.label}
                      </option>
                    ))}
                  </Select>
                </label>
              )}
            </div>
          )}
        </div>

        <div className="fg-cr-section">
          <div className="fg-cr-section-head">
            <span>复核视角</span>
          </div>
          <div className="fg-cr-perspectives" role="radiogroup" aria-label="选择复核视角">
            {CROSS_REVIEW_PERSPECTIVE_OPTIONS.map((opt) => {
              const active = perspective === opt.id;
              return (
                <button
                  key={opt.id}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  aria-label={opt.label}
                  className={`fg-cr-perspective-card ${active ? 'is-active' : ''}`.trim()}
                  data-cr-perspective={opt.id}
                  data-active={active ? 'true' : undefined}
                  disabled={busy}
                  onClick={() => setPerspective(opt.id)}
                >
                  <span className="fg-cr-perspective-top">
                    <ShellIcon name={opt.icon} className="ui-icon fg-cr-perspective-icon" />
                    {active && <ShellIcon name="check" className="ui-icon fg-cr-provider-check" />}
                  </span>
                  <span className="fg-cr-perspective-copy">
                    <strong>{opt.shortLabel}</strong>
                    <small>{opt.description}</small>
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        <label className="fg-cr-section fg-cr-note-field">
          <span className="fg-cr-section-head">
            <span>重点关注说明（可选）</span>
            {instructions.length > 0 && <small className="is-num">{instructions.length}/4000</small>}
          </span>
          <textarea
            className="fg-cr-textarea"
            aria-label="交叉复核重点说明"
            placeholder="例如：重点复核估值敏感性表、资本开支假设与同业可比公司口径…"
            rows={2}
            maxLength={4000}
            value={instructions}
            disabled={busy}
            onChange={(e) => setInstructions(e.target.value)}
          />
        </label>

        {error && (
          <div role="alert" className="fg-error">
            {error}
          </div>
        )}

        <div className="fg-cr-footer">
          <Button variant="ghost" className="fg-cr-cancel" disabled={busy} onClick={onClose}>
            取消
          </Button>
          <Button
            variant="primary"
            className="fg-cr-submit"
            data-cr-submit="true"
            disabled={!selectedProvider || busy}
            pending={busy}
            onClick={handleSubmit}
          >
            {busy ? '复核中…' : '开始复核'}
          </Button>
        </div>
      </div>
    </GlassModal>
  );
}
