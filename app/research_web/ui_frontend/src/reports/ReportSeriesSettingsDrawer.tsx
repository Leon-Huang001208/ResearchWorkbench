import { useEffect, useRef, useState } from 'react';
import {
  Button,
  GlassModal,
  SegmentedControl,
  Select,
  ToggleSwitch,
} from '../components';
import { ShellIcon } from '../icons';
import { sanitizeHref } from '../workspace-utils';
import type {
  ReportProjectDetailModel,
  ReportsWorkspaceProps,
} from '../workspace-types';
import { WorkflowOrchestrationSection } from '../ReportOrchestrationPanel';
import { WorkflowProductionControlSection } from '../ReportProductionControlPanel';
import { WorkflowQualityPolicySection } from '../ReportQualityReviewPanel';
import { WorkflowAccessPolicySection } from '../ReportAccessCollabPanel';
import { WorkflowKnowledgePolicySection } from '../ReportKnowledgeInsightsPanel';
import { WorkflowDeliveryPlansSection } from '../ReportDeliveryPlanPanel';
import {
  CODEX_CRON_PROMPT,
  FORMAT_OPTIONS,
  GROUP_OPTIONS,
  STEP_CHANNEL_PRESETS,
  WEEKDAYS,
  copyText,
} from './report-workspace-helpers';
import '../styles/report-r4-flow.css';

export function McpGuideModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const mcpTools = [
    ['list_report_workflows(due_only=true)', '扫描当前到期或待修订的固定报告清单'],
    ['claim_report_run(workflow_id, agent_name)', '认领生产单（或按到期周期建单）并获取完整规范 Brief'],
    ['get_report_workflow_brief(workflow_id)', '读取章节大纲、绑定 Skill、DataHub 工具与模板片段'],
    ['submit_report_run_artifact(run_id, filename, content)', '回传报告文件（支持 utf-8 / base64 与分片 append）'],
    ['update_report_run_status(run_id, status)', '上报进度、取证摘要或提交 awaiting_review 人工审阅'],
    ['list_report_runs(workflow_id)', '回看历期产物与审阅批注，保持跨期口径一致'],
  ] as const;

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      title="外部 Harness Agent · MCP 定时接入"
      size="lg"
      footer={
        <div className="rwb-action-row">
          <Button
            variant="primary"
            size="sm"
            onClick={() => void copyText(CODEX_CRON_PROMPT, 'Codex 定时任务 Prompt')}
          >
            <ShellIcon name="copy" />
            <span>复制 Codex 定时 Prompt</span>
          </Button>
        </div>
      }
    >
      <div className="rwb-stack-md">
        <p className="rwb-muted-sm">
          RWB 只承担控制面（规范、日程、派单、产物归档与审阅定稿），执行完全交给已接入 RWB MCP 的外部 Agent（如 Codex / Claude Code / Antigravity）。
        </p>

        <section className="rwb-report-guide-block">
          <div className="rwb-report-guide-head">
            <h3>1. Codex 定时任务提示词（建议按小时或收盘后定时运行）</h3>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => void copyText(CODEX_CRON_PROMPT, 'Codex 定时 Prompt')}
            >
              <ShellIcon name="copy" />
              <span>复制</span>
            </Button>
          </div>
          <pre className="rwb-pre-code">{CODEX_CRON_PROMPT}</pre>
        </section>

        <section className="rwb-report-guide-block">
          <div className="rwb-report-guide-head">
            <h3>2. RWB Inbound MCP 报告工作流工具组</h3>
          </div>
          <div className="rwb-report-mcp-list">
            {mcpTools.map(([sig, desc]) => (
              <div key={sig} className="rwb-report-mcp-row">
                <code className="rwb-mono-sm">{sig}</code>
                <span className="rwb-muted-sm">{desc}</span>
              </div>
            ))}
          </div>
        </section>
      </div>
    </GlassModal>
  );
}

export function DispatchModal({
  open,
  projectName,
  defaultWebhookUrl,
  busy,
  onClose,
  onConfirm,
}: {
  open: boolean;
  projectName: string;
  defaultWebhookUrl?: string;
  busy?: boolean;
  onClose: () => void;
  onConfirm: (payload: {
    periodLabel?: string;
    agentName?: string;
    revisionNotes?: string;
    webhookUrl?: string;
    openHarnessBridge?: boolean;
  }) => Promise<unknown> | void;
}) {
  const [periodLabel, setPeriodLabel] = useState('');
  const [agentName, setAgentName] = useState('codex');
  const [notes, setNotes] = useState('');
  const [webhookUrl, setWebhookUrl] = useState(defaultWebhookUrl || '');
  const [openBridge, setOpenBridge] = useState(false);

  useEffect(() => {
    if (open) {
      setPeriodLabel('');
      setNotes('');
      setWebhookUrl(defaultWebhookUrl || '');
      setOpenBridge(false);
    }
  }, [open, defaultWebhookUrl]);

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      title={`派发本期 · ${projectName}`}
      size="md"
      footer={
        <div className="rwb-action-row">
          <Button variant="secondary" size="sm" onClick={onClose} disabled={busy}>
            取消
          </Button>
          <Button
            variant="primary"
            size="sm"
            pending={busy}
            onClick={async () => {
              const res = await onConfirm({
                periodLabel: periodLabel.trim() || undefined,
                agentName: agentName.trim() || undefined,
                revisionNotes: notes.trim() || undefined,
                webhookUrl: webhookUrl.trim() || undefined,
                openHarnessBridge: openBridge,
              });
              if (res) onClose();
            }}
          >
            创建生产单
          </Button>
        </div>
      }
    >
      <div className="rwb-stack-md">
        <p className="rwb-muted-sm">
          创建后将锁定当前版本并进入「已派发待认领」，外部 Codex / Harness Agent 可通过 MCP 立即认领，也可复制任务包执行。
        </p>
        <div className="rwb-report-form-grid">
          <label className="rwb-field">
            <span>报告期标签（留空自动按周期生成）</span>
            <input
              className="rwb-input"
              placeholder="例如：2026-W50"
              value={periodLabel}
              onChange={(e) => setPeriodLabel(e.target.value)}
            />
          </label>
          <label className="rwb-field">
            <span>预期执行 Agent</span>
            <input
              className="rwb-input"
              placeholder="codex / claude-code"
              value={agentName}
              onChange={(e) => setAgentName(e.target.value)}
            />
          </label>
        </div>
        <label className="rwb-field">
          <span>本期补充指令（可选）</span>
          <textarea
            className="rwb-textarea"
            rows={3}
            placeholder="例如：本周重点补充 FOMC 议息会议与算力链资金流变化"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </label>
        <label className="rwb-field">
          <span>顺带推送至外部 Webhook（可选）</span>
          <input
            className="rwb-input"
            type="url"
            placeholder="留空则通过 MCP 拉取或手动复制任务包"
            value={webhookUrl}
            onChange={(e) => setWebhookUrl(e.target.value)}
          />
        </label>
        <ToggleSwitch
          label="创建后同步打开 Harness 派发抽屉"
          checked={openBridge}
          onChange={(e) => setOpenBridge(e.target.checked)}
        />
      </div>
    </GlassModal>
  );
}

export interface ReportSeriesSettingsDrawerProps {
  detail: ReportProjectDetailModel;
  busy?: boolean;
  onSaveSchedule?: ReportsWorkspaceProps['onSaveSchedule'];
  onSaveSpec?: ReportsWorkspaceProps['onSaveSpec'];
  onUploadTemplate?: ReportsWorkspaceProps['onUploadTemplate'];
  asDrawer?: boolean;
  open?: boolean;
  onClose?: () => void;
}

export function ReportSeriesSettingsDrawer({
  detail,
  busy,
  onSaveSchedule,
  onSaveSpec,
  onUploadTemplate,
  asDrawer = false,
  open = true,
  onClose,
}: ReportSeriesSettingsDrawerProps) {
  const templateInputRef = useRef<HTMLInputElement | null>(null);
  const [advancedPolicyTab, setAdvancedPolicyTab] = useState<
    'orchestration' | 'governance' | 'delivery'
  >('orchestration');

  const [kind, setKind] = useState<'manual' | 'once' | 'daily' | 'weekly' | 'monthly'>(
    detail.schedule.kind || 'manual',
  );
  const [dispatchMode, setDispatchMode] = useState<'mcp_pull' | 'webhook'>(
    detail.schedule.dispatchMode === 'webhook' ? 'webhook' : 'mcp_pull',
  );
  const [webhookUrl, setWebhookUrl] = useState(detail.schedule.webhookUrl || '');
  const [onceAt, setOnceAt] = useState(detail.schedule.onceAt);
  const [weekday, setWeekday] = useState(detail.schedule.weekday);
  const [dayOfMonth, setDayOfMonth] = useState(detail.schedule.dayOfMonth ?? 1);
  const [hour, setHour] = useState(detail.schedule.hour);
  const [minute, setMinute] = useState(detail.schedule.minute);
  // Spec 1.4: scheduled auto-draft strictly defaults OFF unless explicitly opted in.
  const [enabled, setEnabled] = useState(
    Boolean(detail.schedule.enabled && detail.schedule.kind !== 'manual'),
  );

  const [description, setDescription] = useState(detail.description || '');
  const [instituteGroup, setInstituteGroup] = useState(detail.instituteGroup || '');
  const [skillText, setSkillText] = useState((detail.skillIds || []).join(', '));
  const [toolsText, setToolsText] = useState((detail.datahubTools || []).join(', '));
  const [instructions, setInstructions] = useState(detail.instructions || '');
  const [formats, setFormats] = useState<string[]>(
    detail.deliveryFormats.length ? detail.deliveryFormats.map((f) => f.toLowerCase()) : ['html', 'md'],
  );
  const [blocksText, setBlocksText] = useState(detail.blocks.map((b) => b.title).join('\n'));
  const [stepDrafts, setStepDrafts] = useState<
    Array<{ id: string; title: string; stage: string; channelsText: string; instruction: string; targets: string[] }>
  >(() =>
    (detail.workflowSteps || []).map((s, idx) => ({
      id: s.id || `step_${idx + 1}`,
      title: s.title,
      stage: s.stage || 'custom',
      channelsText: (s.channels || []).join(', '),
      instruction: s.instruction || '',
      targets: s.targets || [],
    })),
  );
  const [stepsModified, setStepsModified] = useState(false);

  useEffect(() => {
    setKind(detail.schedule.kind);
    setDispatchMode(detail.schedule.dispatchMode === 'webhook' ? 'webhook' : 'mcp_pull');
    setWebhookUrl(detail.schedule.webhookUrl || '');
    setOnceAt(detail.schedule.onceAt);
    setWeekday(detail.schedule.weekday);
    setDayOfMonth(detail.schedule.dayOfMonth ?? 1);
    setHour(detail.schedule.hour);
    setMinute(detail.schedule.minute);
    setEnabled(Boolean(detail.schedule.enabled && detail.schedule.kind !== 'manual'));

    setDescription(detail.description || '');
    setInstituteGroup(detail.instituteGroup || '');
    setSkillText((detail.skillIds || []).join(', '));
    setToolsText((detail.datahubTools || []).join(', '));
    setInstructions(detail.instructions || '');
    setFormats(
      detail.deliveryFormats.length ? detail.deliveryFormats.map((f) => f.toLowerCase()) : ['html', 'md'],
    );
    setBlocksText(detail.blocks.map((b) => b.title).join('\n'));
    setStepDrafts(
      (detail.workflowSteps || []).map((s, idx) => ({
        id: s.id || `step_${idx + 1}`,
        title: s.title,
        stage: s.stage || 'custom',
        channelsText: (s.channels || []).join(', '),
        instruction: s.instruction || '',
        targets: s.targets || [],
      })),
    );
    setStepsModified(false);
  }, [detail.id, detail.currentVersion, detail.schedule]);

  const updateStepDraft = (
    idx: number,
    patch: Partial<{ title: string; channelsText: string; instruction: string }>,
  ) => {
    setStepsModified(true);
    setStepDrafts((prev) => prev.map((item, i) => (i === idx ? { ...item, ...patch } : item)));
  };

  const appendChannelPreset = (idx: number, preset: string) => {
    setStepsModified(true);
    setStepDrafts((prev) =>
      prev.map((item, i) => {
        if (i !== idx) return item;
        const current = item.channelsText
          .split(/[,\n，]+/)
          .map((s) => s.trim())
          .filter(Boolean);
        if (current.includes(preset)) return item;
        return { ...item, channelsText: [...current, preset].join(', ') };
      }),
    );
  };

  const moveStepDraft = (idx: number, dir: -1 | 1) => {
    const target = idx + dir;
    if (target < 0 || target >= stepDrafts.length) return;
    setStepsModified(true);
    setStepDrafts((prev) => {
      const next = [...prev];
      const [moved] = next.splice(idx, 1);
      next.splice(target, 0, moved);
      return next;
    });
  };

  const removeStepDraft = (idx: number) => {
    setStepsModified(true);
    setStepDrafts((prev) => prev.filter((_, i) => i !== idx));
  };

  const addStepDraft = () => {
    setStepsModified(true);
    setStepDrafts((prev) => [
      ...prev,
      {
        id: `step_${Date.now().toString(36).slice(-4)}_${prev.length + 1}`,
        title: '',
        stage: 'custom',
        channelsText: 'DataHub MCP, Web Search',
        instruction: '',
        targets: [],
      },
    ]);
  };

  const toggleFormat = (fmt: string) => {
    setFormats((prev) =>
      prev.includes(fmt) ? (prev.length > 1 ? prev.filter((item) => item !== fmt) : prev) : [...prev, fmt],
    );
  };

  const handleSaveSpec = async (e: React.FormEvent) => {
    e.preventDefault();
    const lines = blocksText
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean);
    const nextBlocks = lines.map((title, idx) => ({
      id: detail.blocks[idx]?.id || `sec_${idx + 1}`,
      title,
      kind: detail.blocks[idx]?.kind || (/表|清单|数据/.test(title) ? 'table' : 'narrative'),
      required: detail.blocks[idx]?.required ?? true,
      source_refs: detail.blocks[idx]?.sourceRefs || [],
    }));
    const nextWorkflow = stepsModified
      ? {
          steps: stepDrafts
            .filter((s) => s.title.trim())
            .map((s, idx) => ({
              id: s.id || `step_${idx + 1}`,
              title: s.title.trim(),
              type: s.stage || 'custom',
              stage: s.stage || 'custom',
              channels: s.channelsText
                .split(/[,\n，]+/)
                .map((c) => c.trim())
                .filter(Boolean),
              instruction: s.instruction.trim(),
              ...(s.targets.length ? { targets: s.targets } : {}),
            })),
        }
      : undefined;
    await onSaveSpec?.(
      detail.id,
      {
        description: description.trim(),
        institute_group: instituteGroup,
        execution_mode: 'external_harness',
        skill_ids: skillText
          .split(/[,\n，]+/)
          .map((s) => s.trim())
          .filter(Boolean),
        datahub_tools: toolsText
          .split(/[,\n，]+/)
          .map((s) => s.trim())
          .filter(Boolean),
        instructions: instructions.trim(),
        blocks: nextBlocks,
        delivery: {
          formats,
        },
      },
      { publish: true, workflow: nextWorkflow },
    );
  };

  const body = (
    <div className="rwb-stack-md">
      <div className="rwb-rep-config-grid">
        <section className="rwb-rep-pane">
          <header className="rwb-rep-pane-head">
            <div>
              <h3>定时自动出草稿与外部接入</h3>
              <span className="rwb-muted-sm">
                {detail.schedule.enabled && detail.schedule.kind !== 'manual'
                  ? `已按需开启 · ${detail.schedule.kind} · ${detail.schedule.dispatchMode === 'webhook' ? 'Webhook' : 'MCP 拉取'}${detail.schedule.nextRunAtLabel ? ` · 下次 ${detail.schedule.nextRunAtLabel}` : ''}`
                  : '默认关闭（仅手动点击「生成新一期」，杜绝后台静默消耗 token）'}
              </span>
            </div>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => void copyText(CODEX_CRON_PROMPT, 'Codex 定时 Prompt')}
            >
              <ShellIcon name="copy" />
              <span>复制定时 Prompt</span>
            </Button>
          </header>

          <form
            className="report-schedule-form"
            data-report-schedule-form={detail.id}
            onSubmit={(e) => {
              e.preventDefault();
              const effectiveEnabled = Boolean(enabled && kind !== 'manual');
              onSaveSchedule?.(detail.id, {
                kind: effectiveEnabled ? kind : 'manual',
                onceAt: effectiveEnabled && kind === 'once' ? onceAt : undefined,
                weekday: effectiveEnabled && kind === 'weekly' ? weekday : undefined,
                dayOfMonth: effectiveEnabled && kind === 'monthly' ? dayOfMonth : undefined,
                hour:
                  effectiveEnabled && ['daily', 'weekly', 'monthly'].includes(kind)
                    ? hour
                    : undefined,
                minute:
                  effectiveEnabled && ['daily', 'weekly', 'monthly'].includes(kind)
                    ? minute
                    : undefined,
                timezone: 'Asia/Shanghai',
                enabled: effectiveEnabled,
                dispatchMode,
                webhookUrl: dispatchMode === 'webhook' ? webhookUrl.trim() : undefined,
              });
            }}
          >
            <div className="rwb-r4-autodraft-box" data-r4-scheduled-autodraft-box="">
              <ToggleSwitch
                label="按需开启定时自动出草稿（默认关闭）"
                checked={enabled}
                data-scheduled-auto-draft-toggle=""
                onChange={(e) => {
                  const next = e.target.checked;
                  setEnabled(next);
                  if (next && kind === 'manual') {
                    setKind('weekly');
                  } else if (!next) {
                    setKind('manual');
                  }
                }}
              />
              <p className="rwb-r4-autodraft-note">
                开启后仅按日程自动拉取 DataHub/底稿并生成待审草稿与提醒；最终定稿与外部渠道推送永远须经人工显式确认，严禁无人值守自动外发。
              </p>
            </div>

            <div className="rwb-report-form-grid">
              <label className="rwb-field">
                <span>周期</span>
                <Select
                  name="kind"
                  value={kind}
                  onChange={(e) => {
                    const nextKind = e.target.value as
                      | 'manual'
                      | 'once'
                      | 'daily'
                      | 'weekly'
                      | 'monthly';
                    setKind(nextKind);
                    if (nextKind === 'manual') setEnabled(false);
                  }}
                >
                  <option value="manual">仅手动（默认）</option>
                  <option value="daily">每日</option>
                  <option value="weekly">每周</option>
                  <option value="monthly">每月</option>
                  <option value="once">一次性</option>
                </Select>
              </label>
              <label className="rwb-field">
                <span>调度方式</span>
                <Select
                  name="dispatch_mode"
                  value={dispatchMode}
                  onChange={(e) => setDispatchMode(e.target.value as 'mcp_pull' | 'webhook')}
                >
                  <option value="mcp_pull">MCP 定时拉取（Codex 推荐）</option>
                  <option value="webhook">Webhook 自动推送</option>
                </Select>
              </label>
            </div>

            {kind === 'once' ? (
              <label className="rwb-field">
                <span>执行时间</span>
                <input
                  type="datetime-local"
                  name="once_at"
                  value={onceAt}
                  onChange={(e) => setOnceAt(e.target.value)}
                />
              </label>
            ) : null}

            {kind === 'weekly' ? (
              <label className="rwb-field">
                <span>星期</span>
                <Select
                  name="weekday"
                  value={String(weekday)}
                  onChange={(e) => setWeekday(Number(e.target.value))}
                >
                  {WEEKDAYS.map((lbl, idx) => (
                    <option key={lbl} value={String(idx)}>
                      {lbl}
                    </option>
                  ))}
                </Select>
              </label>
            ) : null}

            {kind === 'monthly' ? (
              <label className="rwb-field">
                <span>每月几号</span>
                <input
                  type="number"
                  name="day_of_month"
                  min={1}
                  max={31}
                  value={dayOfMonth}
                  onChange={(e) => setDayOfMonth(Number(e.target.value))}
                />
              </label>
            ) : null}

            {['daily', 'weekly', 'monthly'].includes(kind) ? (
              <div className="rwb-report-form-grid">
                <label className="rwb-field">
                  <span>小时（北京时间）</span>
                  <input
                    type="number"
                    name="hour"
                    min={0}
                    max={23}
                    value={hour}
                    onChange={(e) => setHour(Number(e.target.value))}
                  />
                </label>
                <label className="rwb-field">
                  <span>分钟</span>
                  <input
                    type="number"
                    name="minute"
                    min={0}
                    max={59}
                    value={minute}
                    onChange={(e) => setMinute(Number(e.target.value))}
                  />
                </label>
              </div>
            ) : null}

            {dispatchMode === 'webhook' ? (
              <label className="rwb-field">
                <span>外部 Harness Webhook URL</span>
                <input
                  className="rwb-input"
                  type="url"
                  placeholder="https://your-harness-agent.example/dispatch"
                  value={webhookUrl}
                  onChange={(e) => setWebhookUrl(e.target.value)}
                />
              </label>
            ) : null}

            <div className="rwb-action-row">
              <Button type="submit" size="sm" variant="secondary" disabled={busy}>
                保存调度
              </Button>
            </div>
          </form>

          <div className="rwb-rep-subblock">
            <header className="rwb-rep-pane-head">
              <h3>模板与参考资产</h3>
              <div>
                <input
                  ref={templateInputRef}
                  type="file"
                  hidden
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) {
                      void onUploadTemplate?.(detail.id, file, 'templates');
                      e.target.value = '';
                    }
                  }}
                />
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={busy}
                  onClick={() => templateInputRef.current?.click()}
                >
                  <ShellIcon name="shareUp" />
                  <span>上传模板</span>
                </Button>
              </div>
            </header>
            {detail.resources.length ? (
              <ul className="rwb-resource-list">
                {detail.resources.map((res, idx) => (
                  <li key={`${res.path}-${idx}`} className={res.excluded ? 'resource-excluded' : ''}>
                    <div className="rwb-action-row">
                      <span className="rwb-muted-sm">{res.roleLabel}</span>
                      <strong className="rwb-mono-sm">{res.path}</strong>
                    </div>
                    <div className="rwb-action-row">
                      <span className="rwb-muted-sm rwb-mono-num">{res.sizeLabel}</span>
                      {res.downloadUrl ? (
                        <a className="rwb-rep-inline-btn" href={sanitizeHref(res.downloadUrl)}>
                          下载
                        </a>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="rwb-muted-sm">尚未上传固定模板或映射表。上传后将自动随任务包提供给外部 Agent。</p>
            )}
          </div>

          {detail.workbookPolicies.length ? (
            <div className="rwb-rep-subblock">
              <header className="rwb-rep-pane-head">
                <h3>Excel 底稿刷新契约</h3>
                <span className="rwb-muted-sm rwb-mono-num">{detail.workbookPolicies.length} 份</span>
              </header>
              <div className="rwb-rep-content-rows">
                {detail.workbookPolicies.map((pol) => (
                  <div key={pol.workbook} className="rwb-rep-content-row">
                    <div className="rwb-rep-content-main">
                      <strong className="rwb-mono-sm">{pol.name || pol.workbook}</strong>
                      <span className="rwb-rep-ch-chip">{pol.providersText}</span>
                    </div>
                    <div className="rwb-rep-content-meta rwb-mono-num">
                      {pol.requiredCellCount ? <span>必检 {pol.requiredCellCount} 格</span> : <span>图表刷新</span>}
                      {pol.requiredDateCell ? <span>日期 {pol.requiredDateCell}</span> : null}
                      {pol.stabilityChecks ? <span>稳定校验 {pol.stabilityChecks} 次</span> : null}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : null}
        </section>

        <section className="rwb-rep-pane rwb-rep-pane-side">
          <header className="rwb-rep-pane-head">
            <h3>报告规范与章节大纲</h3>
          </header>
          <form className="rwb-stack-sm" onSubmit={(e) => void handleSaveSpec(e)}>
            <label className="rwb-field">
              <span>报告说明</span>
              <input
                className="rwb-input"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </label>
            <div className="rwb-report-form-grid">
              <label className="rwb-field">
                <span>归属研究组</span>
                <Select value={instituteGroup} onChange={(e) => setInstituteGroup(e.target.value)}>
                  {GROUP_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </Select>
              </label>
              <div className="rwb-field">
                <span>必需交付格式</span>
                <div className="rwb-action-row">
                  {FORMAT_OPTIONS.map((fmt) => {
                    const active = formats.includes(fmt);
                    return (
                      <Button
                        key={fmt}
                        size="sm"
                        variant={active ? 'secondary' : 'ghost'}
                        pressed={active}
                        onClick={() => toggleFormat(fmt)}
                      >
                        {fmt.toUpperCase()}
                      </Button>
                    );
                  })}
                </div>
              </div>
            </div>
            <div className="rwb-report-form-grid">
              <label className="rwb-field">
                <span>绑定 Skill ID</span>
                <input
                  className="rwb-input rwb-mono-sm"
                  placeholder="逗号分隔"
                  value={skillText}
                  onChange={(e) => setSkillText(e.target.value)}
                />
              </label>
              <label className="rwb-field">
                <span>优先 DataHub 工具</span>
                <input
                  className="rwb-input rwb-mono-sm"
                  placeholder="逗号分隔"
                  value={toolsText}
                  onChange={(e) => setToolsText(e.target.value)}
                />
              </label>
            </div>
            <div className="rwb-rep-step-editor">
              <div className="rwb-rep-step-editor-head">
                <span>执行步骤编排（workflow.yaml）</span>
                <button type="button" className="rwb-rep-inline-btn" onClick={addStepDraft}>
                  + 添加步骤
                </button>
              </div>
              {stepDrafts.length ? (
                <div className="rwb-rep-step-editor-list">
                  {stepDrafts.map((step, idx) => (
                    <div key={step.id} className="rwb-rep-step-editor-row">
                      <div className="rwb-rep-step-editor-bar">
                        <span className="rwb-mono-num rwb-muted-sm">
                          {String(idx + 1).padStart(2, '0')}
                        </span>
                        <input
                          className="rwb-input"
                          placeholder="步骤名称，如：刷新 Excel Wind 底稿"
                          value={step.title}
                          onChange={(e) => updateStepDraft(idx, { title: e.target.value })}
                        />
                        <div className="rwb-rep-step-editor-ops">
                          <button
                            type="button"
                            className="rwb-rep-inline-btn"
                            disabled={idx === 0}
                            aria-label="上移步骤"
                            onClick={() => moveStepDraft(idx, -1)}
                          >
                            ↑
                          </button>
                          <button
                            type="button"
                            className="rwb-rep-inline-btn"
                            disabled={idx === stepDrafts.length - 1}
                            aria-label="下移步骤"
                            onClick={() => moveStepDraft(idx, 1)}
                          >
                            ↓
                          </button>
                          <button
                            type="button"
                            className="rwb-rep-inline-btn"
                            aria-label="删除步骤"
                            onClick={() => removeStepDraft(idx)}
                          >
                            删
                          </button>
                        </div>
                      </div>
                      <input
                        className="rwb-input rwb-mono-sm"
                        placeholder="涉及通道/工具（逗号分隔，如：Wind Excel, Web Search, 知识库检索）"
                        value={step.channelsText}
                        onChange={(e) => updateStepDraft(idx, { channelsText: e.target.value })}
                      />
                      <div className="rwb-rep-preset-row">
                        {STEP_CHANNEL_PRESETS.map((preset) => (
                          <button
                            key={preset}
                            type="button"
                            className="rwb-rep-preset-btn"
                            onClick={() => appendChannelPreset(idx, preset)}
                          >
                            +{preset}
                          </button>
                        ))}
                      </div>
                      <textarea
                        className="rwb-textarea"
                        rows={2}
                        placeholder="说明这一步需要拉取哪些数据、更新哪些图表/表格或执行哪些校验"
                        value={step.instruction}
                        onChange={(e) => updateStepDraft(idx, { instruction: e.target.value })}
                      />
                    </div>
                  ))}
                </div>
              ) : (
                <p className="rwb-muted-sm">暂未自定义步骤，将按章节大纲与工具自动生成默认流水线。</p>
              )}
            </div>

            <label className="rwb-field">
              <span>章节大纲（每行一节）</span>
              <textarea
                className="rwb-textarea"
                rows={5}
                value={blocksText}
                onChange={(e) => setBlocksText(e.target.value)}
              />
            </label>
            <label className="rwb-field">
              <span>固定口径与写作规范</span>
              <textarea
                className="rwb-textarea"
                rows={3}
                value={instructions}
                onChange={(e) => setInstructions(e.target.value)}
              />
            </label>
            <div className="rwb-action-row">
              <Button type="submit" size="sm" variant={detail.currentVersion ? 'secondary' : 'primary'} disabled={busy}>
                {detail.currentVersion ? '保存并发布新版本' : '保存并发布 v1'}
              </Button>
            </div>
          </form>

          <div className="rwb-rep-subblock">
            <header className="rwb-rep-pane-head">
              <h3>不可变版本</h3>
            </header>
            {detail.versions.length ? (
              <div className="rwb-stack-xs">
                {detail.versions.map((v) => (
                  <div key={v.version} className="rwb-list-row rwb-report-hairline-row">
                    <strong className="rwb-mono-num">v{v.version}</strong>
                    <span className="rwb-muted-sm">
                      {v.current ? '当前生效 · ' : ''}
                      {v.published ? '已发布' : '未发布'}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="rwb-muted-sm">尚无已发布版本。</p>
            )}
          </div>
        </section>
      </div>

      <details className="rwb-rep-advanced-policy" data-report-workflow-advanced-policy="">
        <summary className="rwb-rep-advanced-summary">
          <span className="rwb-rep-advanced-summary-title">
            <ShellIcon name="chevronDown" className="rwb-rep-advanced-chevron" />
            <span>高级策略</span>
          </span>
          <span className="rwb-rep-advanced-summary-desc">
            编排深度 · 触发控制与预算 · 质检与权限 ACL · 知识入库与交付方案
          </span>
        </summary>
        <div className="rwb-rep-advanced-body">
          <div className="rwb-re-subtab-bar">
            <SegmentedControl
              label="系列高级策略分组"
              hideLegend
              size="sm"
              value={advancedPolicyTab}
              options={[
                { value: 'orchestration', label: '编排与控制' },
                { value: 'governance', label: '质检与权限' },
                { value: 'delivery', label: '入库与交付' },
              ]}
              onChange={(val) =>
                setAdvancedPolicyTab(val as 'orchestration' | 'governance' | 'delivery')
              }
            />
          </div>

          {advancedPolicyTab === 'orchestration' && (
            <div className="rwb-stack-md">
              <WorkflowOrchestrationSection
                workflowId={detail.id}
                blocks={detail.blocks.map((b, i) => ({ id: b.id || `sec_${i + 1}`, title: b.title }))}
              />
              <WorkflowProductionControlSection workflowId={detail.id} />
            </div>
          )}

          {advancedPolicyTab === 'governance' && (
            <div className="rwb-stack-md">
              <WorkflowQualityPolicySection workflowId={detail.id} />
              <WorkflowAccessPolicySection workflowId={detail.id} />
            </div>
          )}

          {advancedPolicyTab === 'delivery' && (
            <div className="rwb-stack-md">
              <WorkflowDeliveryPlansSection workflowId={detail.id} />
              <WorkflowKnowledgePolicySection workflowId={detail.id} />
            </div>
          )}
        </div>
      </details>
    </div>
  );

  if (asDrawer) {
    return (
      <GlassModal
        open={open}
        drawer
        size="lg"
        title={`流程与治理 · ${detail.name}`}
        onClose={() => onClose?.()}
      >
        <div data-r4-governance-drawer="">{body}</div>
      </GlassModal>
    );
  }

  return body;
}
