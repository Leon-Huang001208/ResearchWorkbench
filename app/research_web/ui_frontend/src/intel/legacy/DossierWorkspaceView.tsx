import React, { useEffect, useState } from 'react';
import {
  Badge,
  Button,
  Select,
  StateView,
  StatusBanner,
} from '../../components';
import { sanitizeHref } from '../../workspace-utils';
import type { DossierDetailModel, IntelWorkspaceProps } from '../../workspace-types';
import { IntelNavStrip } from '../intel-shared';

const DOSSIER_KIND_LABELS: Record<string, string> = {
  opinion: '观点',
  catalyst: '催化剂',
  risk: '风险',
  note: '研究笔记',
  signal: '信号',
};

const DOSSIER_STATE_LABELS: Record<string, string> = {
  open: '待验证',
  supported: '已获支持',
  refuted: '已被反证',
  resolved: '已解除',
  dismissed: '已排除',
};

const DOSSIER_METHOD_OPTIONS = [
  { value: 'company', label: '公司研究' },
  { value: 'industry', label: '行业研究' },
  { value: 'research_prep', label: '调研准备' },
  { value: 'update_view', label: '研报增量与观点修订' },
  { value: 'check_risk', label: '风险检查' },
  { value: 'earnings_gap', label: '预期差观察' },
];


export function DossierWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const dossiers = props.dossiers;
  const [formState, setFormState] = useState<Record<string, string>>(
    dossiers?.formValues || {},
  );
  const [handoffMethod, setHandoffMethod] = useState(
    dossiers?.handoffAction || 'update_view',
  );

  useEffect(() => {
    setFormState(dossiers?.formValues || {});
  }, [dossiers?.activeForm, dossiers?.selectedId]);

  if (!dossiers) return null;

  const detail: DossierDetailModel | null | undefined = dossiers.detail;
  const busy = Boolean(props.busy || detail?.archived);

  const jumpToSection = (secId: string) => {
    props.onDossierAction?.('section', { section: secId });
    const el = document.getElementById(`dossier-${secId}`);
    el?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const renderForm = () => {
    const formName = dossiers.activeForm;
    if (!formName) return null;
    if (dossiers.review?.name === formName) {
      return (
        <section className="dossier-editor" aria-label="归档预览">
          <h3>归档预览</h3>
          <p>
            归入档案：{detail?.title} · 当前预览版本 {dossiers.review.revision ?? '—'}
          </p>
          <p>来源会话：{dossiers.review.values.source_session_id}</p>
          <p>
            类型／引用：{dossiers.review.values.type} ·{' '}
            {dossiers.review.values.reference_id || '由 Host 解析'}
          </p>
          <div className="button-row">
            <Button
              variant="primary"
              size="sm"
              disabled={Boolean(props.busy)}
              onClick={() => props.onDossierAction?.('confirm-import')}
            >
              确认写入新版本
            </Button>
            <Button
              variant="secondary"
              size="sm"
              disabled={Boolean(props.busy)}
              onClick={() => props.onDossierAction?.('edit-import')}
            >
              返回编辑
            </Button>
          </div>
        </section>
      );
    }

    return (
      <form
        className="dossier-editor"
        data-dossier-form={formName}
        onSubmit={(e) => {
          e.preventDefault();
          props.onDossierSubmit?.(formName, formState);
        }}
      >
        <h3>
          {formName === 'create'
            ? '新建长期研究档案'
            : formName === 'record'
              ? '新增或修订研究记录'
              : formName === 'evidence'
                ? '从原会话归入证据'
                : '关联已有研究成果'}
        </h3>
        <div className="dossier-form-grid">
          {formName === 'create' ? (
            <>
              <label>
                档案名称
                <input
                  name="title"
                  required
                  value={formState.title || ''}
                  onChange={(e) => setFormState({ ...formState, title: e.currentTarget.value })}
                />
              </label>
              <label>
                研究对象
                <Select
                  name="kind"
                  value={formState.kind || 'company'}
                  onChange={(e) => setFormState({ ...formState, kind: e.currentTarget.value })}
                >
                  <option value="company">公司</option>
                  <option value="industry">行业</option>
                  <option value="theme">主题</option>
                </Select>
              </label>
              <label>
                规范身份／分类代码
                <input
                  name="key"
                  required
                  value={formState.key || ''}
                  onChange={(e) => setFormState({ ...formState, key: e.currentTarget.value })}
                />
              </label>
              <label>
                对象名称
                <input
                  name="label"
                  required
                  value={formState.label || ''}
                  onChange={(e) => setFormState({ ...formState, label: e.currentTarget.value })}
                />
              </label>
            </>
          ) : null}
          {formName === 'record' ? (
            <>
              <label>
                记录类型
                <Select
                  name="kind"
                  value={formState.kind || 'opinion'}
                  onChange={(e) => setFormState({ ...formState, kind: e.currentTarget.value })}
                >
                  <option value="opinion">观点</option>
                  <option value="catalyst">催化剂</option>
                  <option value="risk">风险</option>
                  <option value="note">研究笔记</option>
                </Select>
              </label>
              <label>
                验证状态
                <Select
                  name="state"
                  value={formState.state || 'open'}
                  onChange={(e) => setFormState({ ...formState, state: e.currentTarget.value })}
                >
                  {Object.entries(DOSSIER_STATE_LABELS).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </Select>
              </label>
              <label>
                标题
                <input
                  name="title"
                  required
                  value={formState.title || ''}
                  onChange={(e) => setFormState({ ...formState, title: e.currentTarget.value })}
                />
              </label>
              <label className="dossier-wide">
                判断与待验证假设
                <textarea
                  name="body"
                  rows={3}
                  required
                  value={formState.body || ''}
                  onChange={(e) => setFormState({ ...formState, body: e.currentTarget.value })}
                />
              </label>
              <label className="dossier-wide">
                本次记录／修订原因
                <textarea
                  name="reason"
                  rows={2}
                  required
                  value={formState.reason || ''}
                  onChange={(e) => setFormState({ ...formState, reason: e.currentTarget.value })}
                />
              </label>
            </>
          ) : null}
          {formName === 'evidence' || formName === 'link' ? (
            <>
              <label>
                来源会话 ID
                <input
                  name="source_session_id"
                  required
                  value={formState.source_session_id || ''}
                  onChange={(e) =>
                    setFormState({ ...formState, source_session_id: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                材料类型
                <Select
                  name="type"
                  value={formState.type || (formName === 'evidence' ? 'dataset' : 'report')}
                  onChange={(e) => setFormState({ ...formState, type: e.currentTarget.value })}
                >
                  {formName === 'evidence' ? (
                    <>
                      <option value="dataset">数据快照</option>
                      <option value="file">文件</option>
                      <option value="source">网页来源</option>
                    </>
                  ) : (
                    <>
                      <option value="report">报告</option>
                      <option value="file">计算底稿／附件</option>
                      <option value="session">研究会话</option>
                    </>
                  )}
                </Select>
              </label>
              <label className="dossier-wide">
                来源 ID／会话内文件路径
                <input
                  name="reference_id"
                  value={formState.reference_id || ''}
                  onChange={(e) =>
                    setFormState({ ...formState, reference_id: e.currentTarget.value })
                  }
                />
              </label>
            </>
          ) : null}
        </div>
        <div className="button-row">
          <Button type="submit" variant="primary" size="sm" disabled={Boolean(props.busy)}>
            {props.busy
              ? '保存中…'
              : formName === 'evidence' || formName === 'link'
                ? '预览归档'
                : '保存新版本'}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => props.onDossierAction?.('form', { form: formName })}
          >
            收起（保留输入）
          </Button>
        </div>
      </form>
    );
  };

  return (
    <div
      className="dossier-workspace"
      data-dossier-workspace="true"
      aria-busy={Boolean(props.loading || props.busy)}
    >
      <IntelNavStrip tabs={props.navTabs} />

      <div className="dossier-status" aria-live="polite">
        {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
        {props.message ? <StatusBanner tone="success">{props.message}</StatusBanner> : null}
      </div>

      <div className="button-row">
        <Button
          variant="secondary"
          size="sm"
          data-dossier-refresh=""
          data-dossier-action="refresh"
          disabled={Boolean(props.loading || props.busy)}
          onClick={() =>
            props.onDossierAction ? props.onDossierAction('refresh') : props.onRefresh?.()
          }
        >
          刷新档案与状态
        </Button>
      </div>

      {dossiers.forbidden ? (
        <StateView
          variant="error"
          title="没有权限读取这部分档案"
        >
          <p>请重新登录或核对来源授权。</p>
        </StateView>
      ) : dossiers.mode === 'signals' ? (
        <>
          <div className="rwb-sticky-page-head">
            <header className="page-header">
              <div>
                <span className="eyebrow">RESEARCH INTELLIGENCE</span>
                <h1>机会与风险</h1>
                <p className="muted">关注对象的证据变化与待验证信号；扫描不会自动改写观点。</p>
              </div>
            </header>
          </div>
          <div className="dossier-signal-filters">
            <label>
              关键词
              <input
                id="dossier-signal-query"
                type="search"
                data-dossier-filter="query"
                value={dossiers.query}
                onChange={(e) => props.onDossierFilterChange?.('query', e.currentTarget.value)}
              />
            </label>
            <label>
              信号类型
              <Select
                id="dossier-signal-kind"
                data-dossier-filter="signalKind"
                value={dossiers.signalKind}
                onChange={(e) =>
                  props.onDossierFilterChange?.('signalKind', e.currentTarget.value)
                }
              >
                <option value="all">全部</option>
                <option value="review">待研究</option>
                <option value="signal">研究线索</option>
                <option value="opportunity">机会</option>
                <option value="risk">风险</option>
                <option value="catalyst">催化剂</option>
              </Select>
            </label>
            <a className="rwb-button" data-variant="secondary" href="#/frameworks/entities">
              管理研究档案与手动扫描
            </a>
          </div>
          {dossiers.coverageLabel ? (
            <p className="dossier-body">数据覆盖：{dossiers.coverageLabel}</p>
          ) : (
            <StatusBanner tone="warning">
              当前未提供完整数据覆盖，不能把没有信号解释为没有机会或风险。
            </StatusBanner>
          )}
          {dossiers.missingLabels?.length ? (
            <StatusBanner tone="warning">
              信号覆盖缺口：{dossiers.missingLabels.join('、')}
            </StatusBanner>
          ) : null}
          {(dossiers.signals || []).length ? (
            (dossiers.signals || []).map((sig) => {
              const targetHref = `#/frameworks/entities/${encodeURIComponent(sig.dossierId)}`;
              return (
                <article key={sig.id} className="dossier-record">
                  <header>
                    <h2>{sig.title}</h2>
                    <div className="button-row">
                      <Badge>{sig.kind}</Badge>
                      <Badge tone={sig.state === 'supported' ? 'success' : 'neutral'}>
                        {DOSSIER_STATE_LABELS[sig.state] || sig.state}
                      </Badge>
                    </div>
                  </header>
                  {sig.body ? <p className="dossier-body">{sig.body}</p> : null}
                  <p className="small muted">
                    时点：{sig.asOf || '未知'} · 来源：{sig.source || '待核验'}
                  </p>
                  <a
                    className="rwb-button"
                    data-variant="secondary"
                    href={targetHref}
                    data-dossier-select={sig.dossierId}
                    onClick={(e) => {
                      if (props.onDossierAction) {
                        e.preventDefault();
                        props.onDossierAction('select', { dossierId: sig.dossierId });
                      }
                    }}
                  >
                    查看证据与原观点
                  </a>
                </article>
              );
            })
          ) : (
            <p className="dossier-empty">
              {props.loading ? '正在读取信号…' : '当前筛选下没有已记录信号。'}
            </p>
          )}
        </>
      ) : (
        <div className="dossier-layout">
          <aside className="dossier-list" aria-label="长期研究档案">
            <h2>研究档案</h2>
            <Button
              variant="secondary"
              size="sm"
              data-dossier-create=""
              data-dossier-action="form"
              disabled={Boolean(props.busy)}
              onClick={() => props.onDossierAction?.('form', { form: 'create' })}
            >
              新建档案
            </Button>
            <label className="dossier-archived">
              <input
                type="checkbox"
                data-dossier-filter="includeArchived"
                checked={dossiers.includeArchived}
                onChange={(e) =>
                  props.onDossierFilterChange?.('includeArchived', e.currentTarget.checked)
                }
              />
              包含已归档
            </label>
            {dossiers.items.length ? (
              dossiers.items.map((item) => {
                const href = `#/frameworks/entities/${encodeURIComponent(item.id)}`;
                const active = item.id === dossiers.selectedId;
                return (
                  <a
                    key={item.id}
                    href={href}
                    className={`dossier-list-item ${active ? 'active' : ''}`}
                    aria-current={active ? 'page' : undefined}
                    data-dossier-select={item.id}
                    onClick={(e) => {
                      if (props.onDossierAction) {
                        e.preventDefault();
                        props.onDossierAction('select', { dossierId: item.id });
                      }
                    }}
                  >
                    <strong>{item.title}</strong>
                    <span>
                      {item.subject?.label || ''} · v{item.revision || 1}
                      {item.archived ? ' · 已归档' : ''}
                    </span>
                  </a>
                );
              })
            ) : (
              <p className="dossier-empty">尚无研究档案，先创建研究对象。</p>
            )}
            {dossiers.nextCursor ? (
              <Button
                size="sm"
                variant="secondary"
                data-dossier-action="more"
                disabled={Boolean(props.loading)}
                onClick={() => props.onDossierAction?.('more')}
              >
                加载更多档案
              </Button>
            ) : null}
          </aside>

          <div className="dossier-detail" role="region" aria-label="档案详情">
            {dossiers.activeForm === 'create' ? renderForm() : null}
            {!detail && dossiers.activeForm !== 'create' ? (
              <p className="dossier-empty">
                {dossiers.detailLoading
                  ? '正在读取档案与历史版本…'
                  : '选择一份档案，查看跨会话积累的判断与证据。'}
              </p>
            ) : null}
            {detail ? (
              <>
                <header className="dossier-detail-heading">
                  <div>
                    <span className="eyebrow">
                      {detail.subject?.label || ''} · {detail.subject?.key || ''}
                    </span>
                    <h1>{detail.title}</h1>
                    <p className="muted small">
                      档案版本 {detail.revision} · {detail.updatedAt || '更新时间未知'}
                      {detail.archived ? ' · 已归档' : ''}
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={Boolean(props.busy)}
                    onClick={() => props.onDossierAction?.('archive')}
                  >
                    {detail.archived ? '恢复档案' : '归档'}
                  </Button>
                </header>

                <div className="button-row">
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => props.onDossierAction?.('form', { form: 'record' })}
                  >
                    新增研究记录
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => props.onDossierAction?.('form', { form: 'evidence' })}
                  >
                    归入证据
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => props.onDossierAction?.('form', { form: 'link' })}
                  >
                    关联成果
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => props.onDossierAction?.('scan')}
                  >
                    手动扫描
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={
                      busy ||
                      (detail.tracking?.eligible !== true && detail.tracking?.enabled !== true)
                    }
                    onClick={() => props.onDossierAction?.('tracking')}
                  >
                    {detail.tracking?.enabled === true ? '关闭持续跟踪' : '开启持续跟踪'}
                  </Button>
                </div>

                {dossiers.scanCoverageLabel ? (
                  <p className="small muted">扫描覆盖：{dossiers.scanCoverageLabel}</p>
                ) : null}
                {dossiers.scanMissingLabels?.length ? (
                  <StatusBanner tone="warning">
                    扫描覆盖缺口：{dossiers.scanMissingLabels.join('、')}
                  </StatusBanner>
                ) : null}

                {dossiers.activeForm !== 'create' ? renderForm() : null}

                <nav className="dossier-anchor-nav" aria-label="档案内容">
                  {[
                    ['current', '当前判断'],
                    ['timeline', '观点时间线'],
                    ['evidence', '证据'],
                    ['risks', '催化剂与风险'],
                    ['results', '研究成果'],
                  ].map(([secId, label]) => (
                    <Button
                      key={secId}
                      size="sm"
                      variant="ghost"
                      data-dossier-tab={secId}
                      onClick={() => jumpToSection(secId)}
                    >
                      {label}
                    </Button>
                  ))}
                </nav>

                <section className="dossier-section" id="dossier-current">
                  <h2>当前判断</h2>
                  {detail.records
                    .filter((r) => ['opinion', 'note'].includes(r.kind))
                    .map((rec) => (
                      <article key={rec.id} className="dossier-record">
                        <header>
                          <h3>{rec.title}</h3>
                          <Badge>{DOSSIER_STATE_LABELS[rec.state] || rec.state}</Badge>
                        </header>
                        <p className="dossier-body">{rec.body}</p>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={busy}
                          onClick={() =>
                            props.onDossierAction?.('revise', { recordId: rec.id })
                          }
                        >
                          修订记录
                        </Button>
                      </article>
                    ))}
                </section>

                <section className="dossier-section" id="dossier-timeline">
                  <h2>观点时间线</h2>
                  {(dossiers.timeline || []).map((t, idx) => (
                    <article key={idx} className="dossier-timeline-item">
                      <p className="muted small">
                        {t.createdAt || ''} · 版本 {t.revision ?? ''}
                      </p>
                      <strong>{t.title}</strong>
                      {t.body || t.reason ? <p className="dossier-body">{t.body || t.reason}</p> : null}
                    </article>
                  ))}
                  {dossiers.timelineCursor ? (
                    <Button
                      size="sm"
                      variant="secondary"
                      data-dossier-action="timeline-more"
                      disabled={Boolean(props.loading)}
                      onClick={() => props.onDossierAction?.('timeline-more')}
                    >
                      加载更早版本
                    </Button>
                  ) : null}
                </section>

                <section className="dossier-section" id="dossier-evidence">
                  <h2>证据</h2>
                  {detail.evidence.map((ev) => (
                    <article key={ev.id} className="dossier-evidence">
                      <strong>{ev.title}</strong>
                      <p className="small">
                        来源：{ev.source || '待核验'} · 公开时间：{ev.publishedAt || '未知'}
                      </p>
                      {ev.sha256 ? <p className="small mono">{ev.sha256}</p> : null}
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={Boolean(props.busy)}
                        onClick={() =>
                          props.onDossierAction?.('evidence', { evidenceId: ev.id })
                        }
                      >
                        重新鉴权并读取
                      </Button>
                    </article>
                  ))}
                </section>

                <section className="dossier-section" id="dossier-risks">
                  <h2>催化剂与风险</h2>
                  {detail.records
                    .filter((r) => ['catalyst', 'risk', 'signal'].includes(r.kind))
                    .map((rec) => (
                      <article key={rec.id} className="dossier-record">
                        <header>
                          <h3>{rec.title}</h3>
                          <Badge>{DOSSIER_KIND_LABELS[rec.kind] || rec.kind}</Badge>
                        </header>
                        <p className="dossier-body">{rec.body}</p>
                        <Button
                          size="sm"
                          variant="ghost"
                          data-dossier-action="revise"
                          disabled={busy}
                          onClick={() =>
                            props.onDossierAction?.('revise', { recordId: rec.id })
                          }
                        >
                          {rec.kind === 'signal' ? '核验／处置信号' : '修订记录'}
                        </Button>
                      </article>
                    ))}
                </section>

                <section className="dossier-section" id="dossier-results">
                  <h2>研究成果</h2>
                  {detail.links.map((lk) => {
                    const sessionHref = sanitizeHref(lk.sessionHref);
                    return (
                      <article key={lk.id} className="dossier-result">
                        <strong>{lk.title}</strong>
                        <p className="small">
                          {lk.type || ''} · 质量状态：{lk.quality || '未核验'}
                        </p>
                        <div className="button-row">
                          <Button
                            size="sm"
                            variant="secondary"
                            disabled={lk.state !== 'available' || Boolean(props.busy)}
                            onClick={() =>
                              props.onDossierAction?.('link-preview', { linkId: lk.id })
                            }
                          >
                            受控原件预览
                          </Button>
                          {lk.state === 'available' && sessionHref ? (
                            <a className="rwb-button" data-variant="ghost" href={sessionHref}>
                              查看来源会话
                            </a>
                          ) : null}
                        </div>
                      </article>
                    );
                  })}
                </section>

                <section className="dossier-section">
                  <h2>继续研究</h2>
                  <label>
                    研究方法
                    <Select
                      name="action"
                      value={handoffMethod}
                      onChange={(e) => {
                        setHandoffMethod(e.currentTarget.value);
                        props.onDossierFilterChange?.('handoffAction', e.currentTarget.value);
                      }}
                    >
                      {DOSSIER_METHOD_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <div className="button-row">
                    <Button
                      size="sm"
                      variant="primary"
                      data-dossier-handoff="harness"
                      disabled={busy}
                      onClick={() =>
                        props.onDossierAction?.('handoff', {
                          mode: 'fingpt',
                          action: handoffMethod,
                        })
                      }
                    >
                      带入 Harness Agent
                    </Button>
                  </div>
                </section>
              </>
            ) : null}
          </div>
        </div>
      )}

      {dossiers.preview || dossiers.previewError ? (
        <aside className="dossier-preview" aria-label="证据读取结果">
          <div className="section-heading">
            <h2>原始证据预览</h2>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => props.onDossierAction?.('close-preview')}
            >
              关闭证据
            </Button>
          </div>
          {dossiers.previewError ? (
            <StatusBanner tone="danger">{dossiers.previewError}</StatusBanner>
          ) : dossiers.preview?.content ? (
            <pre>{dossiers.preview.content}</pre>
          ) : (
            <p className="muted">当前材料无可展示文本正文。</p>
          )}
        </aside>
      ) : null}
    </div>
  );
}
