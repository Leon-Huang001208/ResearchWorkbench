import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import type { ReportProjectSummary } from './workspace-types';
import {
  reportRequest,
  type Period,
  type SmartTemplateItem,
  type SmartTemplateSlot,
  type StyleRuleItem,
} from './report-editor-api';

interface BindingDraft {
  action: 'confirm' | 'keep_image' | 'clear';
  workbook: string;
  sheet: string;
  coord: string;
  matched_token: string;
  metric_label: string;
  note: string;
}

function bindingTone(
  status: string,
): 'success' | 'info' | 'warning' | 'neutral' {
  if (status === 'confirmed') return 'success';
  if (status === 'auto_bound') return 'info';
  if (status === 'ambiguous' || status === 'suggested' || status === 'image_unlinked') {
    return 'warning';
  }
  return 'neutral';
}

function bindingLabel(status: string): string {
  const map: Record<string, string> = {
    confirmed: '已确认绑定',
    auto_bound: '自动绑定',
    suggested: '单一候选待确认',
    ambiguous: '多候选歧义',
    image_unlinked: '图片待关联',
    none: '未绑定',
  };
  return map[status] || status;
}

export function TemplateBindingsModal({
  base,
  template,
  onClose,
  onSaved,
}: {
  base: string;
  template: SmartTemplateItem | null;
  onClose: () => void;
  onSaved: (updated: SmartTemplateItem) => void;
}) {
  const api = base + '/api/research';
  const [drafts, setDrafts] = useState<Record<string, BindingDraft>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const slotEntries = useMemo(() => {
    if (!template) return [] as Array<{ secTitle: string; slot: SmartTemplateSlot }>;
    const list: Array<{ secTitle: string; slot: SmartTemplateSlot }> = [];
    for (const sec of template.sections) {
      for (const slot of sec.items) {
        if (
          slot.binding_status !== 'none' ||
          slot.role === 'dynamic_numeric' ||
          slot.confirmed_binding
        ) {
          list.push({ secTitle: sec.title, slot });
        }
      }
    }
    return list;
  }, [template]);

  const dataRules = (template?.rules?.data || {}) as {
    charts?: Array<{
      section?: string;
      chart: string;
      external_book?: string;
      sources?: string[];
      binding_status: string;
      confirmed_binding?: { workbook?: string; sheet?: string; coord?: string };
    }>;
    image_charts?: Array<{
      id: string;
      filename: string;
      media_path: string;
      binding_status: string;
      decision?: string;
      note?: string;
      confirmed_binding?: { workbook?: string; sheet?: string; coord?: string } | null;
    }>;
  };
  const chartEntries = dataRules.charts || [];
  const imageEntries = dataRules.image_charts || [];

  useEffect(() => {
    if (!template) return;
    setError('');
    const init: Record<string, BindingDraft> = {};
    for (const { slot } of slotEntries) {
      const cb = slot.confirmed_binding;
      const firstCand = slot.candidates?.[0];
      init[`slot:${slot.id}`] = {
        action: cb ? 'confirm' : 'clear',
        workbook: cb?.workbook || firstCand?.workbook || '',
        sheet: cb?.sheet || firstCand?.sheet || '',
        coord: cb?.coord || firstCand?.coord || '',
        matched_token: cb?.matched_token || firstCand?.matched_token || '',
        metric_label: cb?.metric_label || slot.label || '',
        note: cb?.note || '',
      };
    }
    for (const img of imageEntries) {
      init[`image:${img.id}`] = {
        action: img.binding_status === 'confirmed' ? 'confirm' : 'keep_image',
        workbook: img.confirmed_binding?.workbook || '',
        sheet: img.confirmed_binding?.sheet || '',
        coord: img.confirmed_binding?.coord || '',
        matched_token: '',
        metric_label: img.filename,
        note: img.note || '保留原图待关联',
      };
    }
    setDrafts(init);
  }, [template, slotEntries, imageEntries]);

  function patchDraft(key: string, patch: Partial<BindingDraft>) {
    setDrafts((prev) => ({
      ...prev,
      [key]: {
        ...(prev[key] || {
          action: 'confirm',
          workbook: '',
          sheet: '',
          coord: '',
          matched_token: '',
          metric_label: '',
          note: '',
        }),
        ...patch,
      },
    }));
  }

  async function saveBindings() {
    if (!template) return;
    setSaving(true);
    setError('');
    try {
      const decisions: Array<Record<string, unknown>> = [];
      for (const { slot } of slotEntries) {
        const d = drafts[`slot:${slot.id}`];
        if (!d) continue;
        if (d.action === 'confirm' && d.sheet.trim() && d.coord.trim()) {
          decisions.push({
            target_kind: 'slot',
            target_id: slot.id,
            action: 'confirm',
            binding_kind: 'excel_cell',
            workbook: d.workbook.trim(),
            sheet: d.sheet.trim(),
            coord: d.coord.trim(),
            matched_token: d.matched_token.trim(),
            metric_label: d.metric_label.trim() || slot.label,
            note: d.note.trim(),
          });
        } else if (d.action === 'clear' && slot.confirmed_binding) {
          decisions.push({
            target_kind: 'slot',
            target_id: slot.id,
            action: 'clear',
          });
        }
      }
      for (const img of imageEntries) {
        const d = drafts[`image:${img.id}`];
        if (!d) continue;
        if (d.action === 'confirm' && d.sheet.trim() && d.coord.trim()) {
          decisions.push({
            target_kind: 'image',
            target_id: img.id,
            action: 'confirm',
            binding_kind: 'excel_chart',
            workbook: d.workbook.trim(),
            sheet: d.sheet.trim(),
            coord: d.coord.trim(),
            metric_label: d.metric_label.trim() || img.filename,
            note: d.note.trim(),
          });
        } else {
          decisions.push({
            target_kind: 'image',
            target_id: img.id,
            action: 'keep_image',
            note: d.note.trim() || '保留原图待关联',
          });
        }
      }
      if (!decisions.length) {
        throw new Error('请至少填写或确认一项有效数据绑定（含工作表与单元格坐标）');
      }
      const updated = await reportRequest<SmartTemplateItem>(
        api + '/report-templates/' + encodeURIComponent(template.id) + '/bindings',
        {
          method: 'PATCH',
          body: JSON.stringify({ decisions }),
        },
      );
      notifyToast(`已保存 ${decisions.length} 项数据绑定确认`, { tone: 'success' });
      onSaved(updated);
      onClose();
    } catch (err) {
      setError((err as Error).message || '保存绑定确认失败');
    } finally {
      setSaving(false);
    }
  }

  return (
    <GlassModal
      title={template ? `数据绑定与歧义确认 · ${template.name}` : '数据绑定确认'}
      size="lg"
      open={Boolean(template)}
      onClose={() => {
        if (!saving) onClose();
      }}
      footer={
        <>
          <Button disabled={saving} onClick={onClose}>
            取消
          </Button>
          <Button variant="primary" pending={saving} onClick={() => void saveBindings()}>
            保存确认绑定
          </Button>
        </>
      }
    >
      <div className="rwb-stack-md rwb-report-form" data-binding-confirm-modal="">
        {error && <StatusBanner tone="danger">{error}</StatusBanner>}

        <p className="rwb-muted-sm">
          明确外链默认自动关联；单一候选与多候选歧义对象在此集中选定后才用于跨期自动更新；图片图表默认保留原图待关联。
        </p>

        {chartEntries.length > 0 && (
          <section className="rwb-stack-xs">
            <h4>原生图表外链关联（{chartEntries.length}）</h4>
            {chartEntries.map((ch) => (
              <div key={ch.chart} className="rwb-smart-slot-row">
                <div className="rwb-smart-tpl-head">
                  <strong>
                    {ch.section || '图表'} · {ch.chart}
                  </strong>
                  <Badge size="sm" tone={bindingTone(ch.binding_status)}>
                    {bindingLabel(ch.binding_status)}
                  </Badge>
                </div>
                <small className="rwb-muted-sm">
                  {ch.external_book
                    ? `外链底稿：${ch.external_book}（${(ch.sources || []).slice(0, 2).join('；')}）`
                    : '内嵌数据图表，可保持原样或改选外部底稿范围'}
                </small>
              </div>
            ))}
          </section>
        )}

        {imageEntries.length > 0 && (
          <section className="rwb-stack-xs">
            <h4>图片图表对象（{imageEntries.length} · 未确认前保留原图）</h4>
            {imageEntries.map((img) => {
              const key = `image:${img.id}`;
              const d = drafts[key];
              return (
                <div key={img.id} className="rwb-smart-slot-row rwb-stack-xs">
                  <div className="rwb-smart-tpl-head">
                    <strong>{img.filename}</strong>
                    <Badge size="sm" tone={bindingTone(img.binding_status)}>
                      {bindingLabel(img.binding_status)}
                    </Badge>
                  </div>
                  <div className="rwb-action-row">
                    <Button
                      size="sm"
                      variant={d?.action !== 'confirm' ? 'primary' : 'ghost'}
                      onClick={() => patchDraft(key, { action: 'keep_image' })}
                    >
                      保留原图待关联
                    </Button>
                    <Button
                      size="sm"
                      variant={d?.action === 'confirm' ? 'primary' : 'ghost'}
                      onClick={() => patchDraft(key, { action: 'confirm' })}
                    >
                      确认重建绑定来源
                    </Button>
                  </div>
                  {d?.action === 'confirm' && (
                    <div className="rwb-report-form-grid">
                      <input
                        className="rwb-input"
                        placeholder="工作簿文件名（如 周报图表.xlsx）"
                        value={d.workbook}
                        onChange={(e) => patchDraft(key, { workbook: e.target.value })}
                      />
                      <input
                        className="rwb-input"
                        placeholder="工作表名"
                        value={d.sheet}
                        onChange={(e) => patchDraft(key, { sheet: e.target.value })}
                      />
                      <input
                        className="rwb-input"
                        placeholder="数据区域（如 A1:C10）"
                        value={d.coord}
                        onChange={(e) => patchDraft(key, { coord: e.target.value })}
                      />
                    </div>
                  )}
                </div>
              );
            })}
          </section>
        )}

        <section className="rwb-stack-xs">
          <h4>正文数值与歧义候选槽位（{slotEntries.length}）</h4>
          {!slotEntries.length ? (
            <StateView variant="empty" title="当前模板暂无待绑定的数值槽位" />
          ) : (
            slotEntries.slice(0, 40).map(({ secTitle, slot }) => {
              const key = `slot:${slot.id}`;
              const d = drafts[key];
              return (
                <div key={slot.id} className="rwb-smart-slot-row rwb-stack-xs">
                  <div className="rwb-smart-tpl-head">
                    <strong>
                      {secTitle} · {slot.label}
                    </strong>
                    <Badge size="sm" tone={bindingTone(slot.binding_status)}>
                      {bindingLabel(slot.binding_status)}
                    </Badge>
                  </div>
                  <small className="rwb-muted-sm" data-tooltip={slot.sample}>
                    {slot.sample.slice(0, 140)}
                  </small>
                  {!!slot.candidates?.length && (
                    <div className="rwb-action-row">
                      {slot.candidates.map((cand, idx) => (
                        <Button
                          key={idx}
                          size="sm"
                          variant={
                            d?.action === 'confirm' &&
                            d.sheet === (cand.sheet || '') &&
                            d.coord === (cand.coord || '')
                              ? 'primary'
                              : 'ghost'
                          }
                          onClick={() =>
                            patchDraft(key, {
                              action: 'confirm',
                              workbook: cand.workbook || '',
                              sheet: cand.sheet || '',
                              coord: cand.coord || '',
                              matched_token: cand.matched_token || cand.value || '',
                            })
                          }
                        >
                          候选 {idx + 1}：{cand.sheet}!{cand.coord}（{cand.value}
                          {cand.formula ? ` · =${cand.formula}` : ''}）
                        </Button>
                      ))}
                    </div>
                  )}
                  <div className="rwb-report-form-grid">
                    <input
                      className="rwb-input"
                      placeholder="底稿工作簿"
                      value={d?.workbook || ''}
                      onChange={(e) => patchDraft(key, { action: 'confirm', workbook: e.target.value })}
                    />
                    <input
                      className="rwb-input"
                      placeholder="工作表"
                      value={d?.sheet || ''}
                      onChange={(e) => patchDraft(key, { action: 'confirm', sheet: e.target.value })}
                    />
                    <input
                      className="rwb-input"
                      placeholder="单元格（如 B2）"
                      value={d?.coord || ''}
                      onChange={(e) => patchDraft(key, { action: 'confirm', coord: e.target.value })}
                    />
                    <input
                      className="rwb-input"
                      placeholder="原句对应数值（如 2.35%）"
                      value={d?.matched_token || ''}
                      onChange={(e) =>
                        patchDraft(key, { action: 'confirm', matched_token: e.target.value })
                      }
                    />
                  </div>
                </div>
              );
            })
          )}
        </section>
      </div>
    </GlassModal>
  );
}

export function SmartUpdateModal({
  base,
  template,
  projects,
  runs,
  onClose,
  onCreated,
}: {
  base: string;
  template: SmartTemplateItem | null;
  projects: ReportProjectSummary[];
  runs: Period[];
  onClose: () => void;
  onCreated: (created: Period) => void;
}) {
  const api = base + '/api/research';
  const [period, setPeriod] = useState(() => new Date().toLocaleDateString('sv-SE'));
  const [title, setTitle] = useState('');
  const [workflowId, setWorkflowId] = useState('');
  const [sourceMode, setSourceMode] = useState<'run' | 'upload'>('run');
  const [sourceRunId, setSourceRunId] = useState('');
  const [sourceDoc, setSourceDoc] = useState<File | null>(null);
  const [workbooks, setWorkbooks] = useState<File[]>([]);
  const [updateMode, setUpdateMode] = useState<'classified_default' | 'confirm_each' | 'auto'>(
    'classified_default',
  );
  const [styleRules, setStyleRules] = useState<StyleRuleItem[]>([]);
  const [selectedRuleIds, setSelectedRuleIds] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const docInputRef = useRef<HTMLInputElement>(null);
  const wbInputRef = useRef<HTMLInputElement>(null);

  const reusableRuns = useMemo(
    () =>
      runs.filter(
        (r) =>
          (!workflowId || r.workflow === workflowId) &&
          r.final !== 'invalidated' &&
          r.artifacts.some((a) => /\.docx$/i.test(a)),
      ),
    [runs, workflowId],
  );

  useEffect(() => {
    if (!template) return;
    setError('');
    setTitle(template.name.replace(/智能模板$/, ''));
    setWorkflowId(template.source_workflow || '');
    setSourceRunId('');
    setSourceDoc(null);
    setWorkbooks([]);
    setUpdateMode('classified_default');
    reportRequest<{ items: StyleRuleItem[] }>(api + '/report-style-rules?status=confirmed')
      .then((res) => {
        const list = res.items || [];
        setStyleRules(list);
        setSelectedRuleIds(list.map((r) => r.id));
      })
      .catch(() => setStyleRules([]));
  }, [template, api]);

  async function submitUpdate() {
    if (!template) return;
    if (!workbooks.length) {
      setError('请至少上传 1 份本期新 Excel (.xlsx) 底稿');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      const form = new FormData();
      form.set('period', period.trim());
      if (title.trim()) form.set('title', title.trim());
      if (workflowId) form.set('workflow_id', workflowId);
      form.set('update_mode', updateMode);
      if (selectedRuleIds.length) form.set('style_rule_ids', selectedRuleIds.join(','));
      if (sourceMode === 'run' && sourceRunId) {
        form.set('source_run_id', sourceRunId);
      } else if (sourceMode === 'upload' && sourceDoc) {
        form.set('source_doc', sourceDoc);
      }
      workbooks.forEach((wb) => form.append('workbooks', wb));

      const created = await reportRequest<Period>(
        api + '/report-templates/' + encodeURIComponent(template.id) + '/smart-update',
        {
          method: 'POST',
          body: form,
        },
      );
      const su = created.editor?.smart_update;
      notifyToast(
        su
          ? `已生成新一期更新稿：更新 ${su.updated_numbers.length} 处数值，检出 ${su.sign_flips.length} 处正负反转，待核对 ${su.pending_count} 项`
          : '已生成新一期更新稿',
        { tone: 'success' },
      );
      onClose();
      onCreated(created);
    } catch (err) {
      setError((err as Error).message || '跨期智能更新失败');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <GlassModal
      title={template ? `跨期智能更新 · ${template.name}` : '跨期智能更新'}
      size="lg"
      open={Boolean(template)}
      onClose={() => {
        if (!submitting) onClose();
      }}
      footer={
        <>
          <Button disabled={submitting} onClick={onClose}>
            取消
          </Button>
          <Button
            variant="primary"
            pending={submitting}
            disabled={!period.trim() || !workbooks.length}
            onClick={() => void submitUpdate()}
          >
            生成本期更新稿
          </Button>
        </>
      }
    >
      <div className="rwb-stack-sm rwb-report-form" data-smart-update-modal="">
        {error && <StatusBanner tone="danger">{error}</StatusBanner>}

        <div className="rwb-report-form-grid">
          <label>
            新报告期
            <input
              className="rwb-input"
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
            />
          </label>
          <label>
            报告标题
            <input
              className="rwb-input"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
        </div>

        <label>
          归属报告项目
          <Select value={workflowId} onChange={(e) => setWorkflowId(e.target.value)}>
            <option value="">自动归属或新建专题项目</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
        </label>

        <SegmentedControl
          label="上期基准成稿来源"
          hideLegend
          size="sm"
          value={sourceMode}
          options={[
            { value: 'run', label: '沿用历史定稿（保留排版与图表）' },
            { value: 'upload', label: '上传上期 .docx 成稿' },
          ]}
          onChange={(v) => setSourceMode(v as 'run' | 'upload')}
        />

        {sourceMode === 'run' ? (
          <Select value={sourceRunId} onChange={(e) => setSourceRunId(e.target.value)}>
            <option value="">不指定（按智能模板结构生成初稿）</option>
            {reusableRuns.map((r) => (
              <option key={r.id} value={r.id}>
                {r.period} · {r.artifacts.filter((a) => /\.docx$/i.test(a)).join(' / ')}
              </option>
            ))}
          </Select>
        ) : (
          <div className="rwb-report-upload-row">
            <input
              ref={docInputRef}
              type="file"
              hidden
              accept=".docx"
              onChange={(e) => setSourceDoc(e.target.files?.[0] || null)}
            />
            <Button size="sm" variant="secondary" onClick={() => docInputRef.current?.click()}>
              <ShellIcon name="upload" />
              <span>{sourceDoc ? '更换上期成稿' : '选择上期 Word (.docx) 成稿'}</span>
            </Button>
            <span className="rwb-muted-sm">
              {sourceDoc ? sourceDoc.name : '保留原排版、样式、原生图表与未确认原图'}
            </span>
          </div>
        )}

        <div className="rwb-report-upload-row">
          <input
            ref={wbInputRef}
            type="file"
            hidden
            multiple
            accept=".xlsx"
            onChange={(e) => setWorkbooks(Array.from(e.target.files || []).slice(0, 3))}
          />
          <Button size="sm" variant="secondary" onClick={() => wbInputRef.current?.click()}>
            <ShellIcon name="table" />
            <span>{workbooks.length ? '更换本期底稿' : '上传本期新 Excel (.xlsx) 底稿'}</span>
          </Button>
          <span className="rwb-muted-sm">
            {workbooks.length
              ? workbooks.map((f) => f.name).join('、')
              : '必填：用于刷新绑定数值、原生图表并检测正负/方向反转'}
          </span>
        </div>

        <label>
          更新权限模式
          <SegmentedControl
            label="更新权限模式"
            hideLegend
            size="sm"
            value={updateMode}
            options={[
              { value: 'classified_default', label: '分类默认（自动改数/图，反转给建议）' },
              { value: 'confirm_each', label: '逐项确认（全部建议不覆盖原文）' },
              { value: 'auto', label: '全自动更新（保留版本轨迹）' },
            ]}
            onChange={(v) => setUpdateMode(v as 'classified_default' | 'confirm_each' | 'auto')}
          />
        </label>

        {styleRules.length > 0 && (
          <div className="rwb-stack-xs">
            <small>本次启用的已确认长期写作规则（{selectedRuleIds.length}/{styleRules.length}）</small>
            <div className="rwb-action-row">
              {styleRules.map((rule) => {
                const checked = selectedRuleIds.includes(rule.id);
                return (
                  <Button
                    key={rule.id}
                    size="sm"
                    variant={checked ? 'primary' : 'ghost'}
                    onClick={() =>
                      setSelectedRuleIds((prev) =>
                        prev.includes(rule.id)
                          ? prev.filter((id) => id !== rule.id)
                          : [...prev, rule.id],
                      )
                    }
                  >
                    {rule.title}
                  </Button>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </GlassModal>
  );
}
