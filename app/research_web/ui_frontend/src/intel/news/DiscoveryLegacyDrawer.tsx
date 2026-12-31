import React from 'react';
import { Badge, Button, Select, StatusBanner } from '../../components';
import { ShellIcon } from '../../icons';
import { sanitizeHref } from '../../workspace-utils';
import type {
  DiscoveryMaterialItem,
  IntelWorkspaceProps,
} from '../../workspace-types';
import { safeExternalProps } from '../intel-shared';

function DiscoveryMaterialList({
  materials,
  selectedIds,
  disabled,
  onToggle,
  onOpenSource,
}: {
  materials: DiscoveryMaterialItem[];
  selectedIds?: string[];
  disabled?: boolean;
  onToggle?: (next: string[]) => void;
  onOpenSource?: (materialId: string) => void;
}) {
  return (
    <>
      {materials.map((item) => {
        const safeUrl = sanitizeHref(item.url);
        const isChecked = selectedIds ? selectedIds.includes(item.id) : false;
        return (
          <article key={item.id} className="d-evidence">
            <div className="d-source-label">
              {selectedIds ? (
                <input
                  type="checkbox"
                  name="material_ids"
                  data-discovery-field="material_ids"
                  value={item.id}
                  aria-label={`选择 ${item.title}`}
                  checked={isChecked}
                  disabled={disabled}
                  onChange={(e) => {
                    const checked = e.currentTarget.checked;
                    const next = checked
                      ? [...new Set([...selectedIds, item.id])]
                      : selectedIds.filter((id) => id !== item.id);
                    onToggle?.(next);
                  }}
                />
              ) : (
                <span>{item.label || '事件资料包'}</span>
              )}
              <span>{item.kind || '事件汇总'}</span>
            </div>
            <div>
              <strong>{item.title || '未命名资料'}</strong>
              <p>{item.note || '选材时将核对归档原件；此处是现有事件摘要。'}</p>
              <small>
                {item.publisher || '来源待核实'} · 发布 {item.publishedAt || '时间待核实'} · 采集{' '}
                {item.acquiredAt || '时间待核实'} · 版本 {item.revision ?? '待核实'}
              </small>
              <details>
                <summary>完整资料身份与内容版本</summary>
                <p>{item.id || '未提供'}</p>
                <p>{item.contentSha256 || '内容哈希待核对'}</p>
              </details>
              {safeUrl ? (
                <a className="d-text-button" href={safeUrl} {...safeExternalProps(safeUrl)}>
                  打开来源入口 ↗
                </a>
              ) : null}
            </div>
            {!selectedIds && onOpenSource ? (
              <button
                type="button"
                className="d-text-button"
                data-discovery-open="source"
                data-discovery-action="source"
                data-id={item.id}
                onClick={() => onOpenSource(item.id)}
              >
                {item.revision == null ? '版本待核实' : `版本 ${item.revision}`}
              </button>
            ) : null}
          </article>
        );
      })}
    </>
  );
}

export interface DiscoveryLegacyDrawerProps {
  props: IntelWorkspaceProps;
  drawerRef: React.RefObject<HTMLElement | null>;
}

export function DiscoveryLegacyDrawer({ props, drawerRef }: DiscoveryLegacyDrawerProps) {
  const discovery = props.discovery;
  const drawer = discovery?.drawer;
  if (!discovery || !drawer) return null;

  const rDraft = drawer.researchDraft;
  const tDraft = drawer.trackDraft;

  return (
    <div
      className="d-drawer-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          props.onDiscoveryAction?.('close');
        }
      }}
    >
      <aside
        ref={drawerRef}
        className="d-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="discovery-drawer-title"
      >
        <header>
          <div>
            <span className="d-mini-label">实时资讯</span>
            <h2 id="discovery-drawer-title" tabIndex={-1}>
              {drawer.kind === 'research'
                ? '手动发起研究'
                : drawer.kind === 'tracking'
                  ? '设置持续跟踪'
                  : '资料与版本'}
            </h2>
            <p>
              {drawer.kind === 'research'
                ? '先核对问题与资料，再明确提交。'
                : drawer.kind === 'tracking'
                  ? '让下一次核查有明确的问题与条件。'
                  : '研究绑定选定版本，新增证据另记。'}
            </p>
          </div>
          <button
            type="button"
            className="d-close"
            data-discovery-close=""
            data-discovery-action="close"
            aria-label="关闭面板"
            onClick={() => props.onDiscoveryAction?.('close')}
          >
            <ShellIcon name="close" />
          </button>
        </header>

        <form
          data-discovery-form={drawer.kind}
          onSubmit={(e) => {
            e.preventDefault();
            if (drawer.kind === 'research' || drawer.kind === 'tracking') {
              props.onDiscoverySubmit?.(drawer.kind);
            }
          }}
        >
          <div className="d-drawer-body">
            {rDraft?.error || tDraft?.error ? (
              <StatusBanner tone="danger">{rDraft?.error || tDraft?.error}</StatusBanner>
            ) : null}

            {drawer.kind === 'source' && drawer.sourceMaterial ? (
              <>
                <h3>{drawer.sourceMaterial.title}</h3>
                <p>{drawer.sourceMaterial.note}</p>
                <dl className="d-review">
                  <div>
                    <dt>资料类型</dt>
                    <dd>{drawer.sourceMaterial.kind || '事件资料包'}</dd>
                  </div>
                  <div>
                    <dt>发布者</dt>
                    <dd>{drawer.sourceMaterial.publisher || '待核实'}</dd>
                  </div>
                  <div>
                    <dt>版本</dt>
                    <dd>{drawer.sourceMaterial.revision ?? '待核实'}</dd>
                  </div>
                  <div>
                    <dt>发布时间</dt>
                    <dd>{drawer.sourceMaterial.publishedAt || '待核实'}</dd>
                  </div>
                  <div>
                    <dt>采集时间</dt>
                    <dd>{drawer.sourceMaterial.acquiredAt || '待核实'}</dd>
                  </div>
                </dl>
              </>
            ) : null}

            {drawer.kind === 'research' && rDraft ? (
              rDraft.prepared || rDraft.unknown ? (
                <>
                  <div className="d-steps">
                    <span className="active">1 固定资料</span>
                    <span className={rDraft.prepared?.state === 'snapshot_ready' ? 'active' : ''}>
                      2 确认研究
                    </span>
                  </div>
                  <div className="d-confirm-notice">
                    <strong>
                      {rDraft.unknown
                        ? '操作结果尚未确认'
                        : rDraft.prepared?.state === 'snapshot_ready'
                          ? '资料已冻结 · 研究尚未提交'
                          : '研究准备状态'}
                    </strong>
                    <p>{rDraft.prepared?.state || '结果未知'}</p>
                  </div>
                  <dl className="d-review">
                    <div>
                      <dt>研究方式</dt>
                      <dd>{rDraft.targetMode === 'claw' ? 'Claw' : 'FinGPT'}</dd>
                    </div>
                    <div>
                      <dt>资料截止</dt>
                      <dd>{rDraft.prepared?.cutoff || rDraft.cutoff || '待核实'}</dd>
                    </div>
                    <div>
                      <dt>选定资料</dt>
                      <dd>{rDraft.materialIds.length} 份 · 以冻结原件为准</dd>
                    </div>
                  </dl>
                  <section className="d-review-question">
                    <h3>研究问题</h3>
                    <p>{rDraft.question}</p>
                  </section>
                  {rDraft.prepared?.scenarioRequirements?.length ? (
                    <details className="d-frozen-materials" open={Boolean(rDraft.prepared.scenarioIncomplete)}>
                      <summary>
                        场景要求 · {rDraft.prepared.scenarioRequirements.length} 项
                        {rDraft.prepared.scenarioIncomplete ? '（证据不完整）' : ''}
                      </summary>
                      <ul>
                        {rDraft.prepared.scenarioRequirements.map((req, rIdx) => (
                          <li key={`${req}-${rIdx}`}>{req}</li>
                        ))}
                      </ul>
                    </details>
                  ) : null}
                  {rDraft.prepared?.materials?.length ? (
                    <details className="d-frozen-materials">
                      <summary>本次实际冻结的资料 · {rDraft.prepared.materials.length} 项</summary>
                      <DiscoveryMaterialList materials={rDraft.prepared.materials} />
                    </details>
                  ) : null}
                </>
              ) : (
                <>
                  {rDraft.selectionLoading ? (
                    <p className="d-inline-note" role="status">
                      正在核对当前资料…此步骤只读取资料。
                    </p>
                  ) : null}
                  {rDraft.selectionError ? (
                    <StatusBanner
                      tone="danger"
                      actions={
                        <Button
                          size="sm"
                          variant="secondary"
                          data-discovery-action="selection-refresh"
                          onClick={() => props.onDiscoveryAction?.('selection-refresh')}
                        >
                          重新读取当前资料
                        </Button>
                      }
                    >
                      {rDraft.selectionError}
                    </StatusBanner>
                  ) : null}
                  {discovery.scenarioError ? (
                    <StatusBanner tone="warning">{discovery.scenarioError}</StatusBanner>
                  ) : null}
                  <label className="d-field">
                    研究方式
                    <Select
                      id="discovery-research-mode"
                      name="target_mode"
                      data-discovery-field="target_mode"
                      value={rDraft.targetMode}
                      disabled={Boolean(rDraft.busy)}
                      onChange={(e) =>
                        props.onDiscoveryDraftChange?.('target_mode', e.currentTarget.value)
                      }
                    >
                      <option value="fingpt">FinGPT</option>
                      <option value="claw">Claw</option>
                    </Select>
                  </label>
                  <section className="d-scenario-fields">
                    <label className="d-field">
                      研究场景（可选）
                      <Select
                        id="discovery-scenario"
                        name="scenario_id"
                        data-discovery-field="scenario_id"
                        value={rDraft.scenarioId || ''}
                        disabled={Boolean(rDraft.busy)}
                        onChange={(e) =>
                          props.onDiscoveryDraftChange?.('scenario_id', e.currentTarget.value)
                        }
                      >
                        <option value="">自由主题交接（无固定场景）</option>
                        {(discovery.scenarios || []).map((sc) => (
                          <option key={sc.id} value={sc.id}>
                            {sc.name}
                            {sc.unavailable ? '（部分能力不可用）' : ''}
                          </option>
                        ))}
                      </Select>
                    </label>
                    {rDraft.scenarioId ? (
                      <div className="d-scenario-grid">
                        <label className="d-field">
                          截止时点
                          <input
                            id="discovery-as-of"
                            name="as_of"
                            type="date"
                            data-discovery-field="as_of"
                            disabled={Boolean(rDraft.busy)}
                            value={rDraft.asOf || ''}
                            onChange={(e) =>
                              props.onDiscoveryDraftChange?.('as_of', e.currentTarget.value)
                            }
                          />
                        </label>
                        <label className="d-field">
                          对象类型
                          <Select
                            id="discovery-subject-kind"
                            name="subject_kind"
                            data-discovery-field="subject_kind"
                            disabled={Boolean(rDraft.busy)}
                            value={rDraft.subjectKind || 'topic'}
                            onChange={(e) =>
                              props.onDiscoveryDraftChange?.('subject_kind', e.currentTarget.value)
                            }
                          >
                            <option value="topic">主题</option>
                            <option value="stock">个股</option>
                            <option value="industry">行业</option>
                          </Select>
                        </label>
                        <label className="d-field">
                          对象标识
                          <input
                            id="discovery-subject-identity"
                            name="subject_identity"
                            type="text"
                            data-discovery-field="subject_identity"
                            placeholder="例如 600519 或 AI 算力"
                            disabled={Boolean(rDraft.busy)}
                            value={rDraft.subjectIdentity || ''}
                            onChange={(e) =>
                              props.onDiscoveryDraftChange?.('subject_identity', e.currentTarget.value)
                            }
                          />
                        </label>
                      </div>
                    ) : null}
                  </section>
                  <label className="d-field">
                    研究问题
                    <textarea
                      id="discovery-research-question"
                      name="question"
                      data-discovery-field="question"
                      rows={5}
                      required
                      maxLength={6000}
                      disabled={Boolean(rDraft.busy)}
                      value={rDraft.question}
                      onChange={(e) =>
                        props.onDiscoveryDraftChange?.('question', e.currentTarget.value)
                      }
                    />
                  </label>
                  <fieldset
                    className="d-material-selection"
                    disabled={Boolean(rDraft.busy || !rDraft.selectionReady)}
                  >
                    <legend className="sr-only">选择研究资料</legend>
                    {rDraft.selectionReady && drawer.theme?.materials?.length ? (
                      <DiscoveryMaterialList
                        materials={drawer.theme.materials}
                        selectedIds={rDraft.materialIds}
                        disabled={Boolean(rDraft.busy)}
                        onToggle={(next) =>
                          props.onDiscoveryDraftChange?.('material_ids', next)
                        }
                      />
                    ) : (
                      <p className="d-inline-note">当前资料核对完成后再选择研究依据。</p>
                    )}
                  </fieldset>
                </>
              )
            ) : null}

            {drawer.kind === 'tracking' && tDraft ? (
              <>
                <div className="d-tracking-status">
                  <Badge tone={tDraft.saved?.enabled ? 'success' : 'neutral'}>
                    {tDraft.unknown
                      ? '操作结果尚未确认'
                      : tDraft.saved?.enabled
                        ? '已开启'
                        : tDraft.saved
                          ? '已保存 · 未开启'
                          : '尚未开启'}
                  </Badge>
                  <p>保存草稿与开启跟踪是两个独立动作，创建不会立即执行。</p>
                </div>
                <label className="d-field">
                  核查条件
                  <textarea
                    id="discovery-track-condition"
                    name="condition"
                    data-discovery-field="condition"
                    rows={4}
                    maxLength={4000}
                    required
                    disabled={Boolean(tDraft.saved || tDraft.unknown || tDraft.busy)}
                    value={tDraft.condition}
                    onChange={(e) =>
                      props.onDiscoveryDraftChange?.('condition', e.currentTarget.value)
                    }
                  />
                </label>
                <div className="d-form-row">
                  <label className="d-field">
                    研究日程
                    <Select
                      id="discovery-track-frequency"
                      name="frequency"
                      data-discovery-field="frequency"
                      disabled={Boolean(tDraft.saved || tDraft.unknown || tDraft.busy)}
                      value={tDraft.frequency}
                      onChange={(e) =>
                        props.onDiscoveryDraftChange?.('frequency', e.currentTarget.value)
                      }
                    >
                      <option value="daily">每天</option>
                      <option value="weekly">每周五</option>
                    </Select>
                  </label>
                  <label className="d-field">
                    核查时间
                    <input
                      id="discovery-track-time"
                      type="time"
                      name="time"
                      data-discovery-field="time"
                      required
                      disabled={Boolean(tDraft.saved || tDraft.unknown || tDraft.busy)}
                      value={tDraft.time}
                      onChange={(e) =>
                        props.onDiscoveryDraftChange?.('time', e.currentTarget.value)
                      }
                    />
                  </label>
                </div>
              </>
            ) : null}
          </div>

          <footer>
            {drawer.kind === 'research' && rDraft ? (
              rDraft.prepared?.state === 'snapshot_ready' && !rDraft.unknown ? (
                <>
                  <Button
                    variant="secondary"
                    data-discovery-action="research-new"
                    disabled={Boolean(rDraft.busy)}
                    onClick={() => props.onDiscoveryAction?.('research-new')}
                  >
                    返回修改
                  </Button>
                  <span className="d-footer-note">提交可能产生模型费用</span>
                  <Button
                    variant="primary"
                    data-discovery-action="execute"
                    disabled={Boolean(rDraft.busy)}
                    onClick={() => props.onDiscoveryAction?.('execute')}
                  >
                    {rDraft.busy ? '正在受理…' : '确认并开始研究'}
                  </Button>
                </>
              ) : rDraft.prepared || rDraft.unknown ? (
                <>
                  {rDraft.prepared?.state === 'session_configuration_required' &&
                  !rDraft.unknown ? (
                    <Button
                      variant="primary"
                      data-discovery-action="prepare-resume"
                      disabled={Boolean(rDraft.busy)}
                      onClick={() => props.onDiscoveryAction?.('prepare-resume')}
                    >
                      继续完成准备
                    </Button>
                  ) : null}
                  <Button
                    variant="secondary"
                    data-discovery-action="handoff-status"
                    disabled={Boolean(rDraft.busy)}
                    onClick={() => props.onDiscoveryAction?.('handoff-status')}
                  >
                    查询原交接状态
                  </Button>
                </>
              ) : (
                <>
                  <span className="d-footer-note">这一步不调用模型</span>
                  <Button
                    type="submit"
                    variant="primary"
                    disabled={Boolean(
                      rDraft.busy || !rDraft.selectionReady || rDraft.selectionLoading,
                    )}
                  >
                    {rDraft.busy ? '核对并冻结中…' : '冻结资料，准备研究'}
                  </Button>
                </>
              )
            ) : drawer.kind === 'tracking' && tDraft ? (
              tDraft.unknown ? (
                <Button
                  variant="secondary"
                  data-discovery-action="track-status"
                  disabled={Boolean(tDraft.busy)}
                  onClick={() => props.onDiscoveryAction?.('track-status')}
                >
                  查询跟踪状态
                </Button>
              ) : tDraft.saved ? (
                <>
                  <Button
                    variant="secondary"
                    data-discovery-action="tracking-new"
                    disabled={Boolean(tDraft.busy)}
                    onClick={() => props.onDiscoveryAction?.('tracking-new')}
                  >
                    另建草稿
                  </Button>
                  <Button
                    variant={tDraft.saved.enabled ? 'secondary' : 'primary'}
                    data-discovery-action={
                      tDraft.saved.enabled ? 'track-disable' : 'track-enable'
                    }
                    disabled={Boolean(tDraft.busy)}
                    onClick={() =>
                      props.onDiscoveryAction?.(
                        tDraft.saved?.enabled ? 'track-disable' : 'track-enable',
                      )
                    }
                  >
                    {tDraft.saved.enabled ? '暂停跟踪' : '单独开启跟踪'}
                  </Button>
                </>
              ) : (
                <>
                  <span className="d-footer-note">保存后仍为未开启</span>
                  <Button
                    type="submit"
                    variant="primary"
                    disabled={Boolean(
                      tDraft.busy ||
                        discovery.tracksAvailable === false ||
                        !tDraft.selectionReady ||
                        tDraft.selectionLoading,
                    )}
                  >
                    {tDraft.busy ? '保存中…' : '保存跟踪草稿'}
                  </Button>
                </>
              )
            ) : (
              <Button
                variant="secondary"
                data-discovery-close=""
                data-discovery-action="close"
                onClick={() => props.onDiscoveryAction?.('close')}
              >
                关闭
              </Button>
            )}
          </footer>
        </form>
      </aside>
    </div>
  );
}
