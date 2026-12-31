import React, { useEffect, useState } from 'react';
import {
  Button,
  GlassCard,
  Select,
  StateView,
  StatusBanner,
} from '../../components';
import { DataTable, type DataTableColumn, type DataTableRow } from '../../workspace-utils';
import type { IntelWorkspaceProps } from '../../workspace-types';

const AI_NEWS_SECTIONS: Array<{ id: string; label: string }> = [
  { id: 'sources', label: '信源' },
  { id: 'content', label: '采编内容' },
  { id: 'runs', label: '阶段与出刊' },
  { id: 'settings', label: '标准与预算' },
  { id: 'models', label: '模型配置' },
  { id: 'audit', label: '审计' },
  { id: 'evaluation', label: '模型评测' },
];

type AihotModel = NonNullable<IntelWorkspaceProps['aihot']>;

export interface AihotManageViewProps {
  aihot: AihotModel;
  props: IntelWorkspaceProps;
  sectionRef: React.RefObject<HTMLElement | null>;
}

export function AihotManageView({ aihot, props, sectionRef }: AihotManageViewProps) {
  const [newsSourceForm, setNewsSourceForm] = useState({
    id: '',
    name: '',
    kind: 'rss',
    tier: 'T2',
    interval: '30',
    mode: 'editorial',
    config: '{\n  "feedUrl": ""\n}',
    fulltext: false,
    enabled: true,
    reason: '',
    editing: false,
  });
  const [newsReceiptForm, setNewsReceiptForm] = useState({
    id: '',
    billed: 'false',
    note: '',
  });
  const [newsRequeueForm, setNewsRequeueForm] = useState({
    group: '',
    reason: '',
  });
  const [newsBudgetForm, setNewsBudgetForm] = useState({
    service: '',
    minute: '0',
    hour: '0',
    day: '0',
    reason: '',
  });
  const [newsModelForm, setNewsModelForm] = useState({
    capability: '',
    model: '',
    reason: '',
  });

  const mgmtSelection = aihot.management?.selection || null;
  useEffect(() => {
    if (!mgmtSelection) return;
    const rawCfg =
      mgmtSelection.configText ??
      (mgmtSelection.config ? JSON.stringify(mgmtSelection.config, null, 2) : '{\n  "feedUrl": ""\n}');
    setNewsSourceForm({
      id: String(mgmtSelection.id || ''),
      name: String(mgmtSelection.name || ''),
      kind: String(mgmtSelection.kind || 'rss'),
      tier: String(mgmtSelection.tier || 'T2'),
      interval: String(mgmtSelection.interval_minutes ?? 30),
      mode: String(mgmtSelection.participation_mode || 'editorial'),
      config: typeof rawCfg === 'string' ? rawCfg : JSON.stringify(rawCfg, null, 2),
      fulltext: Boolean(mgmtSelection.site_fulltext),
      enabled: Boolean(mgmtSelection.enabled),
      reason: String(mgmtSelection.reason || ''),
      editing: Boolean(mgmtSelection.id),
    });
  }, [mgmtSelection]);

  const mgmt = aihot.management;
  const rows = Array.isArray((mgmt?.data as { rows?: unknown[] } | null)?.rows)
    ? ((mgmt?.data as { rows: Array<Record<string, unknown>> }).rows)
    : [];
  const tableCols: DataTableColumn[] = [
    { key: 'name', label: '信源' },
    { key: 'kind', label: '类型' },
    { key: 'health', label: '状态' },
    { key: 'items_7d', label: '近7日', align: 'right' },
  ];
  const tableRows: DataTableRow[] = rows.map((r, idx) => ({
    id: String(r.id || `src-${idx}`),
    cells: {
      name: String(r.name || ''),
      kind: String(r.kind || ''),
      health: `${String(r.health || 'unknown')} · ${r.enabled ? '启用' : '暂停'}`,
      items_7d: String(r.items_7d ?? '—'),
    },
  }));

  return (
    <section
      ref={sectionRef}
      className="aihot-page ai-news-manage"
      data-aihot-page="manage"
      data-ai-news-manage="true"
      aria-busy={Boolean(props.loading)}
    >
      <nav className="aihot-module-bar" aria-label="AI 资讯管理">
        <a href="#/aihot/daily" data-aihot-tab="daily">
          ← 阅读资讯
        </a>
        <strong>自主采编管理</strong>
        <Button
          size="sm"
          variant="ghost"
          disabled={Boolean(props.loading)}
          onClick={() => props.onAihotAction?.('refresh')}
        >
          刷新
        </Button>
      </nav>

      {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
      {props.message ? <StatusBanner tone="info">{props.message}</StatusBanner> : null}

      {mgmt?.accessDenied ? (
        <StateView variant="error" title="采编管理">
          <p>仅管理员可以配置全局信源、模型与预算。你可以在本模块阅读已发布资讯。</p>
        </StateView>
      ) : (
        <>
          <nav className="aihot-reading-actions" aria-label="采编管理栏目">
            {AI_NEWS_SECTIONS.map((sec) => (
              <a
                key={sec.id}
                href={`#/aihot/manage?section=${sec.id}`}
                aria-current={mgmt?.section === sec.id ? 'page' : undefined}
              >
                {sec.label}
              </a>
            ))}
          </nav>
          <GlassCard title={AI_NEWS_SECTIONS.find((s) => s.id === mgmt?.section)?.label || '采编管理'}>
            <p>本机原版引擎 · {mgmt?.status || '正在检查'} · 模型验收 NOT_RUN</p>
            {mgmt?.section === 'sources' ? (
              <>
                <DataTable columns={tableCols} rows={tableRows} emptyTitle="暂无信源记录" />
                {rows.length ? (
                  <div className="ai-news-source-actions button-row">
                    {rows.map((r, idx) => {
                      const rowId = String(r.id || `src-${idx}`);
                      return (
                        <Button
                          key={rowId}
                          size="sm"
                          variant="secondary"
                          data-news-source={rowId}
                          onClick={() => {
                            const rawCfg =
                              r.configText ??
                              (r.config && typeof r.config === 'object'
                                ? JSON.stringify(r.config, null, 2)
                                : undefined);
                            setNewsSourceForm((prev) => ({
                              ...prev,
                              id: rowId,
                              name: String(r.name || ''),
                              kind: String(r.kind || 'rss'),
                              tier: String(r.tier || prev.tier || 'T2'),
                              interval: String(r.interval_minutes ?? prev.interval ?? '30'),
                              mode: String(r.participation_mode || prev.mode || 'editorial'),
                              config: typeof rawCfg === 'string' ? rawCfg : prev.config,
                              fulltext:
                                r.site_fulltext !== undefined
                                  ? Boolean(r.site_fulltext)
                                  : prev.fulltext,
                              enabled: Boolean(r.enabled),
                              editing: true,
                            }));
                            props.onAihotAction?.('news-source', { id: rowId });
                          }}
                        >
                          编辑与记录 · {String(r.name || rowId)}
                        </Button>
                      );
                    })}
                  </div>
                ) : null}
                <form
                  data-news-form="source"
                  className="aihot-panel"
                  onSubmit={(e) => {
                    e.preventDefault();
                    const submitter = (e.nativeEvent as SubmitEvent).submitter as
                      | HTMLButtonElement
                      | undefined;
                    const operation = submitter?.value || 'save';
                    props.onAihotAction?.('news-submit', {
                      form: 'source',
                      operation,
                      id: newsSourceForm.id,
                      name: newsSourceForm.name,
                      kind: newsSourceForm.kind,
                      tier: newsSourceForm.tier,
                      interval: newsSourceForm.interval,
                      mode: newsSourceForm.mode,
                      config: newsSourceForm.config,
                      fulltext: newsSourceForm.fulltext ? 'on' : '',
                      enabled: newsSourceForm.enabled ? 'on' : '',
                      reason: newsSourceForm.reason,
                    });
                  }}
                >
                  <h3>{newsSourceForm.editing ? '编辑信源' : '添加信源'}</h3>
                  <div className="ai-news-fields">
                    <label>
                      标识
                      <input
                        name="id"
                        required
                        pattern="[a-z0-9][a-z0-9-]{2,79}"
                        readOnly={newsSourceForm.editing}
                        value={newsSourceForm.id}
                        onChange={(e) =>
                          setNewsSourceForm({ ...newsSourceForm, id: e.currentTarget.value })
                        }
                      />
                    </label>
                    <label>
                      名称
                      <input
                        name="name"
                        required
                        maxLength={200}
                        value={newsSourceForm.name}
                        onChange={(e) =>
                          setNewsSourceForm({ ...newsSourceForm, name: e.currentTarget.value })
                        }
                      />
                    </label>
                    <label>
                      类型
                      <Select
                        name="kind"
                        disabled={newsSourceForm.editing}
                        value={newsSourceForm.kind}
                        onChange={(e) =>
                          setNewsSourceForm({ ...newsSourceForm, kind: e.currentTarget.value })
                        }
                      >
                        <option value="rss">RSS</option>
                        <option value="web_list">网页</option>
                        <option value="json_list">JSON</option>
                        <option value="x_search">X（待凭据与预算）</option>
                        <option value="mp_account">微信公众号（待凭据与预算）</option>
                        <option value="external">外部推送（待接入密钥）</option>
                      </Select>
                    </label>
                    <label>
                      等级
                      <Select
                        name="tier"
                        value={newsSourceForm.tier}
                        onChange={(e) =>
                          setNewsSourceForm({ ...newsSourceForm, tier: e.currentTarget.value })
                        }
                      >
                        <option value="T1">T1</option>
                        <option value="T1_5">T1_5</option>
                        <option value="T2">T2</option>
                        <option value="EXCLUDE_MP">EXCLUDE_MP</option>
                      </Select>
                    </label>
                    <label>
                      间隔（分钟）
                      <input
                        name="interval"
                        type="number"
                        min="1"
                        max="1440"
                        required
                        value={newsSourceForm.interval}
                        onChange={(e) =>
                          setNewsSourceForm({
                            ...newsSourceForm,
                            interval: e.currentTarget.value,
                          })
                        }
                      />
                    </label>
                    <label>
                      参与方式
                      <Select
                        name="mode"
                        value={newsSourceForm.mode}
                        onChange={(e) =>
                          setNewsSourceForm({ ...newsSourceForm, mode: e.currentTarget.value })
                        }
                      >
                        <option value="editorial">editorial</option>
                        <option value="hot_signal">hot_signal</option>
                        <option value="isolated">isolated</option>
                      </Select>
                    </label>
                  </div>
                  <label>
                    采集规则（原引擎 JSON；请勿填写秘密）
                    <textarea
                      name="config"
                      rows={6}
                      required
                      value={newsSourceForm.config}
                      onChange={(e) =>
                        setNewsSourceForm({ ...newsSourceForm, config: e.currentTarget.value })
                      }
                    />
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      name="fulltext"
                      checked={newsSourceForm.fulltext}
                      onChange={(e) =>
                        setNewsSourceForm({
                          ...newsSourceForm,
                          fulltext: e.currentTarget.checked,
                        })
                      }
                    />{' '}
                    允许站内全文（须有来源许可）
                  </label>
                  {newsSourceForm.editing ? (
                    <>
                      <label>
                        <input
                          type="checkbox"
                          name="enabled"
                          checked={newsSourceForm.enabled}
                          onChange={(e) =>
                            setNewsSourceForm({
                              ...newsSourceForm,
                              enabled: e.currentTarget.checked,
                            })
                          }
                        />{' '}
                        启用信源（仍受全局采集授权门控制）
                      </label>
                      <label>
                        修改原因
                        <input
                          name="reason"
                          required
                          value={newsSourceForm.reason}
                          onChange={(e) =>
                            setNewsSourceForm({
                              ...newsSourceForm,
                              reason: e.currentTarget.value,
                            })
                          }
                        />
                      </label>
                    </>
                  ) : null}
                  <div className="aihot-reading-actions">
                    <Button type="submit" variant="primary" name="operation" value="save">
                      保存配置
                    </Button>
                    <Button type="submit" variant="secondary" name="operation" value="preview">
                      免费试抓
                    </Button>
                    {newsSourceForm.editing ? (
                      <Button
                        type="button"
                        variant="ghost"
                        data-news-new=""
                        onClick={() => {
                          setNewsSourceForm({
                            id: '',
                            name: '',
                            kind: 'rss',
                            tier: 'T2',
                            interval: '30',
                            mode: 'editorial',
                            config: '{\n  "feedUrl": ""\n}',
                            fulltext: false,
                            enabled: true,
                            reason: '',
                            editing: false,
                          });
                          props.onAihotAction?.('news-new');
                        }}
                      >
                        新建另一个信源
                      </Button>
                    ) : null}
                  </div>
                </form>
                {mgmt.sourceDetail ? (
                  <details className="aihot-panel" open>
                    <summary>采集运行、内容、统计与审计历史</summary>
                    <pre className="ai-news-json">
                      {JSON.stringify(mgmt.sourceDetail, null, 2)}
                    </pre>
                  </details>
                ) : null}
                {mgmt.preview ? (
                  <details className="aihot-panel" open>
                    <summary>本次免费试抓结果</summary>
                    <pre className="ai-news-json">
                      {JSON.stringify(mgmt.preview, null, 2)}
                    </pre>
                  </details>
                ) : null}
              </>
            ) : (
              <>
                <pre className="ai-news-json">{JSON.stringify(mgmt?.data || {}, null, 2)}</pre>
                {mgmt?.section === 'runs' ? (
                  <>
                    <form
                      data-news-form="receipt"
                      className="aihot-panel"
                      onSubmit={(e) => {
                        e.preventDefault();
                        props.onAihotAction?.('news-submit', {
                          form: 'receipt',
                          ...newsReceiptForm,
                        });
                      }}
                    >
                      <h3>人工核账后释放未知回执</h3>
                      <label>
                        回执编号
                        <input
                          name="id"
                          type="number"
                          min="1"
                          required
                          value={newsReceiptForm.id}
                          onChange={(e) =>
                            setNewsReceiptForm({ ...newsReceiptForm, id: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        账单结论
                        <Select
                          name="billed"
                          value={newsReceiptForm.billed}
                          onChange={(e) =>
                            setNewsReceiptForm({
                              ...newsReceiptForm,
                              billed: e.currentTarget.value,
                            })
                          }
                        >
                          <option value="true">已确认计费</option>
                          <option value="false">已确认未计费</option>
                        </Select>
                      </label>
                      <label>
                        核账依据
                        <textarea
                          name="note"
                          required
                          value={newsReceiptForm.note}
                          onChange={(e) =>
                            setNewsReceiptForm({
                              ...newsReceiptForm,
                              note: e.currentTarget.value,
                            })
                          }
                        />
                      </label>
                      <Button type="submit" variant="primary">
                        记录核账并释放
                      </Button>
                    </form>
                    <form
                      data-news-form="requeue"
                      className="aihot-panel"
                      onSubmit={(e) => {
                        e.preventDefault();
                        props.onAihotAction?.('news-submit', {
                          form: 'requeue',
                          ...newsRequeueForm,
                        });
                      }}
                    >
                      <h3>重排失败处理</h3>
                      <label>
                        失败分组（空白为近30天全部失败）
                        <input
                          name="group"
                          value={newsRequeueForm.group}
                          onChange={(e) =>
                            setNewsRequeueForm({
                              ...newsRequeueForm,
                              group: e.currentTarget.value,
                            })
                          }
                        />
                      </label>
                      <label>
                        恢复原因
                        <input
                          name="reason"
                          required
                          value={newsRequeueForm.reason}
                          onChange={(e) =>
                            setNewsRequeueForm({
                              ...newsRequeueForm,
                              reason: e.currentTarget.value,
                            })
                          }
                        />
                      </label>
                      <Button type="submit" variant="secondary">
                        按当前授权重排
                      </Button>
                    </form>
                  </>
                ) : null}
                {mgmt?.section === 'settings' ? (
                  <form
                    data-news-form="budget"
                    className="aihot-panel"
                    onSubmit={(e) => {
                      e.preventDefault();
                      props.onAihotAction?.('news-submit', {
                        form: 'budget',
                        ...newsBudgetForm,
                      });
                    }}
                  >
                    <h3>调整持久预算</h3>
                    <label>
                      服务标识
                      <input
                        name="service"
                        required
                        value={newsBudgetForm.service}
                        onChange={(e) =>
                          setNewsBudgetForm({ ...newsBudgetForm, service: e.currentTarget.value })
                        }
                      />
                    </label>
                    <label>
                      每分钟
                      <input
                        name="minute"
                        type="number"
                        min="0"
                        required
                        value={newsBudgetForm.minute}
                        onChange={(e) =>
                          setNewsBudgetForm({ ...newsBudgetForm, minute: e.currentTarget.value })
                        }
                      />
                    </label>
                    <label>
                      每小时
                      <input
                        name="hour"
                        type="number"
                        min="0"
                        required
                        value={newsBudgetForm.hour}
                        onChange={(e) =>
                          setNewsBudgetForm({ ...newsBudgetForm, hour: e.currentTarget.value })
                        }
                      />
                    </label>
                    <label>
                      每天
                      <input
                        name="day"
                        type="number"
                        min="0"
                        required
                        value={newsBudgetForm.day}
                        onChange={(e) =>
                          setNewsBudgetForm({ ...newsBudgetForm, day: e.currentTarget.value })
                        }
                      />
                    </label>
                    <label>
                      原因
                      <input
                        name="reason"
                        required
                        value={newsBudgetForm.reason}
                        onChange={(e) =>
                          setNewsBudgetForm({ ...newsBudgetForm, reason: e.currentTarget.value })
                        }
                      />
                    </label>
                    <Button type="submit" variant="primary">
                      保存预算
                    </Button>
                  </form>
                ) : null}
                {mgmt?.section === 'models' ? (
                  <form
                    data-news-form="model"
                    className="aihot-panel"
                    onSubmit={(e) => {
                      e.preventDefault();
                      props.onAihotAction?.('news-submit', {
                        form: 'model',
                        ...newsModelForm,
                      });
                    }}
                  >
                    <h3>任务模型映射</h3>
                    <label>
                      任务 capability
                      <input
                        name="capability"
                        required
                        value={newsModelForm.capability}
                        onChange={(e) =>
                          setNewsModelForm({
                            ...newsModelForm,
                            capability: e.currentTarget.value,
                          })
                        }
                      />
                    </label>
                    <label>
                      已注册模型标识（留空使用原默认）
                      <input
                        name="model"
                        value={newsModelForm.model}
                        onChange={(e) =>
                          setNewsModelForm({ ...newsModelForm, model: e.currentTarget.value })
                        }
                      />
                    </label>
                    <label>
                      原因
                      <input
                        name="reason"
                        required
                        value={newsModelForm.reason}
                        onChange={(e) =>
                          setNewsModelForm({ ...newsModelForm, reason: e.currentTarget.value })
                        }
                      />
                    </label>
                    <Button type="submit" variant="primary">
                      保存映射
                    </Button>
                  </form>
                ) : null}
              </>
            )}
          </GlassCard>
        </>
      )}
    </section>
  );
}
