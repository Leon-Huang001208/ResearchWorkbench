import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  notifyToast,
} from '../components';
import { ShellIcon } from '../icons';
import type { ReportProjectSummary } from '../workspace-types';
import {
  aiEditTemplatePackage,
  createTemplatePackage,
  fetchExternalAgents,
  fetchTemplatePackageDetail,
  fetchTemplatePackageVersionDiff,
  fetchTemplatePackages,
  getTemplatePackageDownloadUrl,
  rollbackTemplatePackage,
  uploadTemplatePackage,
  type AiEditTemplatePackageResponse,
  type ExcelFormulaCheck,
  type ExternalAgentProfile,
  type ReasoningEffortLevel,
  type SlideOverflowCheck,
  type TemplatePackageDetailResponse,
  type TemplatePackageDiffMetadata,
  type TemplatePackageFormat,
  type TemplatePackageMeta,
} from '../report-editor-api';

export interface TemplatePackageStudioProps {
  api: string;
  projects: ReportProjectSummary[];
}

const FORMAT_LABELS: Record<TemplatePackageFormat, string> = {
  docx: 'Word (.docx)',
  pptx: 'PPT (.pptx)',
  xlsx: 'Excel (.xlsx)',
};

const REASONING_OPTIONS: Array<{ value: ReasoningEffortLevel; label: string }> = [
  { value: '', label: '默认档位' },
  { value: 'low', label: '低 (low)' },
  { value: 'medium', label: '中 (medium)' },
  { value: 'high', label: '高 (high)' },
  { value: 'max', label: '深度 (max)' },
];

function formatDateTime(ts: number | undefined): string {
  if (!ts || !Number.isFinite(ts)) return '--';
  return new Date(ts * 1000).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function SlideOverflowGuardBlock({ check }: { check?: SlideOverflowCheck }) {
  if (!check) return null;
  const riskySlides = (check.slides || []).filter((s) => s.overflow_risk !== 'none');
  return (
    <div className="rwb-tp-qa-box rwb-stack-xs" data-pptx-overflow-check="">
      <div className="rwb-cr-head">
        <strong>PPT 逐页防文字溢出校验</strong>
        <Badge
          size="sm"
          tone={check.passed ? (check.warning_count > 0 ? 'warning' : 'success') : 'danger'}
        >
          {check.passed
            ? check.warning_count > 0
              ? `共 ${check.slide_count} 页 · ${check.warning_count} 处偏满`
              : `共 ${check.slide_count} 页 · 全部通过`
            : `发现 ${check.overflow_count} 处文字溢出`}
        </Badge>
      </div>
      {riskySlides.length > 0 ? (
        <div className="rwb-stack-xs">
          {riskySlides.map((slide) => (
            <div key={slide.slide_part} className="rwb-tp-qa-item">
              <div className="rwb-action-row">
                <strong>第 {slide.slide_index} 页</strong>
                <Badge size="sm" tone={slide.overflow_risk === 'overflow' ? 'danger' : 'warning'}>
                  {slide.overflow_risk === 'overflow' ? '可能溢出' : '接近上限'}
                </Badge>
              </div>
              {slide.issues.map((issue, idx) => (
                <small key={`${slide.slide_index}-${idx}`} className="rwb-muted-sm">
                  {issue.shape_name} · 预计填充率 {Math.round(issue.estimated_fill_ratio * 100)}%（
                  {issue.estimated_lines} 行 / {issue.font_pt}pt）· {issue.text_preview}
                </small>
              ))}
            </div>
          ))}
        </div>
      ) : (
        <small className="rwb-muted-sm">所有幻灯片文本框容量充裕，未检测到文字溢出风险。</small>
      )}
    </div>
  );
}

function ExcelFormulaGuardBlock({ check }: { check?: ExcelFormulaCheck }) {
  if (!check) return null;
  return (
    <div className="rwb-tp-qa-box rwb-stack-xs" data-excel-formula-check="">
      <div className="rwb-cr-head">
        <strong>Excel 公式保护与平台边界</strong>
        <div className="rwb-action-row">
          <Badge size="sm" tone="neutral">
            标准公式 {check.formula_count} 处
          </Badge>
          {check.wind_formula_count > 0 && (
            <Badge size="sm" tone="warning">
              Wind 公式 {check.wind_formula_count} 处
            </Badge>
          )}
        </div>
      </div>
      <small className="rwb-muted-sm">{check.wind_honest_note}</small>
    </div>
  );
}

function PackageDiffBlock({
  diff,
  heading,
}: {
  diff: TemplatePackageDiffMetadata;
  heading: string;
}) {
  const lines = (diff.outline_unified_diff || '').split('\n').filter(Boolean);
  return (
    <div className="rwb-tp-diff-box rwb-stack-sm" data-template-package-diff="">
      <div className="rwb-cr-head">
        <strong>{heading}</strong>
        <div className="rwb-action-row">
          {diff.placeholders_added.length > 0 && (
            <Badge size="sm" tone="success">
              新增占位符 +{diff.placeholders_added.length}
            </Badge>
          )}
          {diff.placeholders_removed.length > 0 && (
            <Badge size="sm" tone="danger">
              移除 -{diff.placeholders_removed.length}
            </Badge>
          )}
          {diff.placeholders_modified.length > 0 && (
            <Badge size="sm" tone="warning">
              规则更新 ~{diff.placeholders_modified.length}
            </Badge>
          )}
          {diff.extraction_rules_changed && (
            <Badge size="sm" tone="info">
              抽取规则已同步
            </Badge>
          )}
        </div>
      </div>

      {(diff.placeholders_added.length > 0 ||
        diff.placeholders_removed.length > 0 ||
        diff.placeholders_modified.length > 0) && (
        <div className="rwb-tp-ph-diff-chips">
          {diff.placeholders_added.map((k) => (
            <span key={`add-${k}`} className="rwb-tp-chip is-add">
              + {k}
            </span>
          ))}
          {diff.placeholders_removed.map((k) => (
            <span key={`rem-${k}`} className="rwb-tp-chip is-rem">
              - {k}
            </span>
          ))}
          {diff.placeholders_modified.map((k) => (
            <span key={`mod-${k}`} className="rwb-tp-chip is-mod">
              ~ {k}
            </span>
          ))}
        </div>
      )}

      {lines.length > 0 ? (
        <pre className="rwb-tp-diff-pre">
          {lines.map((line, idx) => {
            const cls =
              line.startsWith('+') && !line.startsWith('+++')
                ? 'is-ins'
                : line.startsWith('-') && !line.startsWith('---')
                  ? 'is-del'
                  : '';
            return (
              <span key={`dl-${idx}`} className={`rwb-tp-diff-line ${cls}`}>
                {line}
              </span>
            );
          })}
        </pre>
      ) : (
        <small className="rwb-muted-sm">文档大纲正文无文本差异（仅规则或元数据更新）。</small>
      )}

      <SlideOverflowGuardBlock check={diff.slide_overflow_check} />
      <ExcelFormulaGuardBlock check={diff.excel_formula_check} />
    </div>
  );
}

export function TemplatePackageStudio({ api, projects }: TemplatePackageStudioProps) {
  const [packages, setPackages] = useState<TemplatePackageMeta[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [formatFilter, setFormatFilter] = useState<'all' | TemplatePackageFormat>('all');

  // Create / Upload modal
  const [createOpen, setCreateOpen] = useState(false);
  const [createMode, setCreateMode] = useState<'upload' | 'scaffold'>('upload');
  const [newName, setNewName] = useState('');
  const [newFormat, setNewFormat] = useState<TemplatePackageFormat>('docx');
  const [newWorkflowId, setNewWorkflowId] = useState('');
  const [newDescription, setNewDescription] = useState('');
  const [newSectionsText, setNewSectionsText] = useState('核心结论\n市场与数据跟踪\n风险提示');
  const [newSheetsText, setNewSheetsText] = useState('核心数据\n图表底稿');
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState('');

  // Detail Drawer
  const [detail, setDetail] = useState<TemplatePackageDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailTab, setDetailTab] = useState<'ai_edit' | 'versions' | 'rules'>('ai_edit');
  const [detailError, setDetailError] = useState('');

  // External Harnesses for AI editing
  const [agents, setAgents] = useState<ExternalAgentProfile[]>([]);
  const [selectedAgentId, setSelectedAgentId] = useState('');
  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffortLevel>('');
  const [instruction, setInstruction] = useState('');
  const [changeSummary, setChangeSummary] = useState('');
  const [aiBusy, setAiBusy] = useState(false);
  const [aiPreview, setAiPreview] = useState<AiEditTemplatePackageResponse | null>(null);

  // Version Diff & Rollback
  const [diffVersion, setDiffVersion] = useState<number | null>(null);
  const [diffAgainst, setDiffAgainst] = useState<number | null>(null);
  const [loadedDiff, setLoadedDiff] = useState<TemplatePackageDiffMetadata | null>(null);
  const [diffLoading, setDiffLoading] = useState(false);
  const [rollingBackVer, setRollingBackVer] = useState<number | null>(null);

  const loadPackages = useCallback(
    async ({ silent = false }: { silent?: boolean } = {}) => {
      if (silent) setRefreshing(true);
      else setLoading(true);
      setError('');
      try {
        const res = await fetchTemplatePackages(api, { format: formatFilter });
        setPackages(res.items || []);
      } catch (err) {
        setError((err as Error).message || '读取版本化模板包失败');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [api, formatFilter],
  );

  useEffect(() => {
    void loadPackages();
  }, [loadPackages]);

  const loadAgents = useCallback(
    async (workflowId = '') => {
      try {
        const res = await fetchExternalAgents(api, workflowId);
        const usable = (res.items || []).filter((a) => a.kind !== 'mcp');
        setAgents(usable);
        setSelectedAgentId((prev) =>
          prev && usable.some((a) => a.id === prev)
            ? prev
            : res.effective_default_agent_id || usable.find((a) => a.available)?.id || usable[0]?.id || '',
        );
      } catch {
        // Keep empty harness list gracefully.
      }
    },
    [api],
  );

  async function openPackageDetail(packageId: string) {
    setDetailLoading(true);
    setDetailError('');
    setAiPreview(null);
    setLoadedDiff(null);
    setDiffVersion(null);
    try {
      const res = await fetchTemplatePackageDetail(api, packageId);
      setDetail(res);
      setDetailTab('ai_edit');
      void loadAgents(res.package.workflow_id);
      if (res.current_snapshot?.diff_metadata) {
        setDiffVersion(res.package.current_version);
        setDiffAgainst(res.current_snapshot.parent_version);
        setLoadedDiff(res.current_snapshot.diff_metadata);
      }
    } catch (err) {
      notifyToast((err as Error).message || '打开模板包详情失败', { tone: 'error' });
    } finally {
      setDetailLoading(false);
    }
  }

  function openCreateModal(mode: 'upload' | 'scaffold') {
    setCreateMode(mode);
    setNewName('');
    setNewFormat('docx');
    setNewWorkflowId('');
    setNewDescription('');
    setUploadFile(null);
    setCreateError('');
    setCreateOpen(true);
  }

  async function handleCreateSubmit() {
    if (creating) return;
    const cleanName = newName.trim();
    if (!cleanName) {
      setCreateError('请输入模板包名称');
      return;
    }
    setCreating(true);
    setCreateError('');
    try {
      if (createMode === 'upload') {
        if (!uploadFile) {
          setCreateError('请选择 Word (.docx)、PPT (.pptx) 或 Excel (.xlsx) 母版文件');
          setCreating(false);
          return;
        }
        const res = await uploadTemplatePackage(api, {
          file: uploadFile,
          name: cleanName,
          workflow_id: newWorkflowId,
          description: newDescription.trim(),
        });
        setCreateOpen(false);
        notifyToast(`已上传母版并生成模板包「${res.package.name}」v1`, { tone: 'success' });
        await loadPackages({ silent: true });
        await openPackageDetail(res.package.id);
      } else {
        const splitLines = (txt: string) =>
          txt
            .split(/[\n,，]+/)
            .map((s) => s.trim())
            .filter(Boolean);
        const res = await createTemplatePackage(api, {
          name: cleanName,
          format: newFormat,
          workflow_id: newWorkflowId,
          description: newDescription.trim(),
          sections: newFormat === 'xlsx' ? [] : splitLines(newSectionsText),
          sheets: newFormat === 'xlsx' ? splitLines(newSheetsText) : [],
        });
        setCreateOpen(false);
        notifyToast(`已创建模板包「${res.package.name}」v1`, { tone: 'success' });
        await loadPackages({ silent: true });
        await openPackageDetail(res.package.id);
      }
    } catch (err) {
      setCreateError((err as Error).message || '创建模板包失败');
    } finally {
      setCreating(false);
    }
  }

  async function handleAiEdit(dryRun: boolean) {
    if (!detail || aiBusy) return;
    if (!instruction.trim()) {
      setDetailError('请输入自然语言修改指令（例如：新增章节、插入占位符或调整表格/公式）');
      return;
    }
    setAiBusy(true);
    setDetailError('');
    try {
      const res = await aiEditTemplatePackage(api, detail.package.id, {
        instruction: instruction.trim(),
        agent_id: selectedAgentId,
        reasoning_effort: reasoningEffort,
        change_summary: changeSummary.trim(),
        dry_run: dryRun,
      });
      setAiPreview(res);
      if (!dryRun && res.package) {
        notifyToast(
          `模板包已原子升级至 v${res.package.current_version}（placeholders.json 已同步）`,
          { tone: 'success' },
        );
        setInstruction('');
        setChangeSummary('');
        const refreshed = await fetchTemplatePackageDetail(api, detail.package.id);
        setDetail(refreshed);
        if (res.diff) {
          setDiffVersion(refreshed.package.current_version);
          setDiffAgainst(refreshed.current_snapshot.parent_version);
          setLoadedDiff(res.diff);
        }
        await loadPackages({ silent: true });
      }
    } catch (err) {
      setDetailError((err as Error).message || 'AI 辅助调整模板失败');
    } finally {
      setAiBusy(false);
    }
  }

  async function handleLoadVersionDiff(version: number, against?: number | null) {
    if (!detail) return;
    setDiffLoading(true);
    setDetailError('');
    try {
      const res = await fetchTemplatePackageVersionDiff(
        api,
        detail.package.id,
        version,
        against ?? undefined,
      );
      setDiffVersion(res.version);
      setDiffAgainst(res.against_version);
      setLoadedDiff(res.diff);
    } catch (err) {
      setDetailError((err as Error).message || '读取版本差异失败');
    } finally {
      setDiffLoading(false);
    }
  }

  async function handleRollback(targetVersion: number) {
    if (!detail || rollingBackVer !== null) return;
    setRollingBackVer(targetVersion);
    setDetailError('');
    try {
      const res = await rollbackTemplatePackage(api, detail.package.id, {
        target_version: targetVersion,
        reason: `从 v${detail.package.current_version} 一键回滚至 v${targetVersion}`,
      });
      notifyToast(
        `已回滚至 v${targetVersion}（生成可审计快照 v${res.package.current_version}）`,
        { tone: 'success' },
      );
      const refreshed = await fetchTemplatePackageDetail(api, detail.package.id);
      setDetail(refreshed);
      setDiffVersion(refreshed.package.current_version);
      setDiffAgainst(refreshed.current_snapshot.parent_version);
      setLoadedDiff(res.diff);
      await loadPackages({ silent: true });
    } catch (err) {
      setDetailError((err as Error).message || '版本回滚失败');
    } finally {
      setRollingBackVer(null);
    }
  }

  const slotEntries = useMemo(() => {
    const slots = detail?.placeholders?.slots;
    if (!slots || typeof slots !== 'object') return [];
    return Object.values(slots);
  }, [detail]);

  return (
    <div className="rwb-stack-md" data-template-package-studio="">
      <div className="rwb-rd-subbar">
        <SegmentedControl
          label="按模板格式筛选"
          hideLegend
          size="sm"
          value={formatFilter}
          options={[
            { value: 'all', label: '全部格式' },
            { value: 'docx', label: 'Word (.docx)' },
            { value: 'pptx', label: 'PPT (.pptx)' },
            { value: 'xlsx', label: 'Excel (.xlsx)' },
          ]}
          onChange={(val) => setFormatFilter(val as 'all' | TemplatePackageFormat)}
        />
        <div className="rwb-action-row">
          <RefreshButton
            size="sm"
            iconOnly
            label="刷新模板包"
            loading={refreshing}
            onClick={() => void loadPackages({ silent: true })}
          />
          <Button
            size="sm"
            variant="secondary"
            data-upload-template-package=""
            onClick={() => openCreateModal('upload')}
          >
            <ShellIcon name="upload" />
            <span>上传母版</span>
          </Button>
          <Button
            size="sm"
            variant="primary"
            data-create-template-package=""
            onClick={() => openCreateModal('scaffold')}
          >
            <ShellIcon name="plus" />
            <span>新建模板包</span>
          </Button>
        </div>
      </div>

      {error && <StatusBanner tone="danger">{error}</StatusBanner>}

      {loading && packages.length === 0 ? (
        <StateView variant="loading" layout="feed" title="正在读取版本化模板包" />
      ) : packages.length === 0 ? (
        <StateView
          variant="empty"
          title="暂无版本化模板包"
          action={
            <div className="rwb-action-row">
              <Button size="sm" variant="primary" onClick={() => openCreateModal('upload')}>
                上传 Word / PPT / Excel 母版
              </Button>
              <Button size="sm" variant="ghost" onClick={() => openCreateModal('scaffold')}>
                新建脚手架
              </Button>
            </div>
          }
        >
          <p className="rwb-muted-sm">
            支持上传机构 .docx / .pptx / .xlsx 母版或创建新模板包，外置 Harness 可通过自然语言调整母版并原子同步
            placeholders.json，自动保留 v1 → vN 版本对比与一键回滚。
          </p>
        </StateView>
      ) : (
        <div className="rwb-rd-list-wrap">
          {packages.map((pkg) => (
            <div key={pkg.id} className="rwb-report-period" data-template-package-id={pkg.id}>
              <div className="rwb-report-tpl-info">
                <div className="rwb-action-row">
                  <strong>{pkg.name}</strong>
                  <Badge size="sm" tone="neutral">
                    {pkg.format.toUpperCase()}
                  </Badge>
                  <Badge size="sm" tone="info">
                    v{pkg.current_version}
                  </Badge>
                  <span className="rwb-muted-sm rwb-mono-num">
                    {formatDateTime(pkg.updated_at)}
                  </span>
                </div>
                <small data-tooltip={pkg.description || pkg.template_filename}>
                  {pkg.description || `${FORMAT_LABELS[pkg.format]} · ${pkg.template_filename}`}
                </small>
              </div>
              <div className="rwb-action-row">
                <Button
                  size="sm"
                  variant="primary"
                  pending={detailLoading}
                  data-open-template-package={pkg.id}
                  onClick={() => void openPackageDetail(pkg.id)}
                >
                  <ShellIcon name="spark" />
                  <span>AI 调整与版本</span>
                </Button>
                <a
                  className="rwb-button rwb-button--sm rwb-button--ghost"
                  href={getTemplatePackageDownloadUrl(api, pkg.id, pkg.current_version)}
                >
                  <ShellIcon name="download" />
                  <span>下载 v{pkg.current_version}</span>
                </a>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Create / Upload Modal */}
      <GlassModal
        open={createOpen}
        size="md"
        title={createMode === 'upload' ? '上传机构母版为版本化模板包' : '新建版本化模板包'}
        onClose={() => {
          if (!creating) setCreateOpen(false);
        }}
        footer={
          <>
            <Button size="sm" disabled={creating} onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button
              size="sm"
              variant="primary"
              pending={creating}
              data-submit-template-package=""
              onClick={() => void handleCreateSubmit()}
            >
              创建 v1
            </Button>
          </>
        }
      >
        <div className="rwb-stack-md rwb-report-form">
          {createError && <StatusBanner tone="danger">{createError}</StatusBanner>}

          <SegmentedControl
            label="创建方式"
            hideLegend
            size="sm"
            value={createMode}
            options={[
              { value: 'upload', label: '上传既有母版' },
              { value: 'scaffold', label: '创建标准脚手架' },
            ]}
            onChange={(val) => {
              setCreateMode(val as 'upload' | 'scaffold');
              setCreateError('');
            }}
          />

          <label>
            模板包名称
            <input
              className="rwb-input"
              maxLength={160}
              placeholder="例如：华安 ETF 周报机构母版"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
            />
          </label>

          {createMode === 'upload' ? (
            <div className="rwb-report-upload-row">
              <input
                ref={fileInputRef}
                type="file"
                hidden
                accept=".docx,.pptx,.xlsx"
                onChange={(e) => {
                  const chosen = e.target.files?.[0] || null;
                  setUploadFile(chosen);
                  if (chosen && !newName.trim()) {
                    setNewName(chosen.name.replace(/\.(docx|pptx|xlsx)$/i, ''));
                  }
                }}
              />
              <Button size="sm" variant="secondary" onClick={() => fileInputRef.current?.click()}>
                <ShellIcon name="upload" />
                <span>选择 .docx / .pptx / .xlsx 文件</span>
              </Button>
              <span className="rwb-muted-sm">
                {uploadFile ? uploadFile.name : '上传后自动解析占位符、图表与公式生成 v1'}
              </span>
            </div>
          ) : (
            <>
              <label>
                模板格式
                <Select
                  value={newFormat}
                  onChange={(e) => setNewFormat(e.target.value as TemplatePackageFormat)}
                >
                  <option value="docx">Word 文档 (.docx)</option>
                  <option value="pptx">PowerPoint 演示 (.pptx)</option>
                  <option value="xlsx">Excel 底稿 (.xlsx)</option>
                </Select>
              </label>
              {newFormat === 'xlsx' ? (
                <label>
                  初始 Sheet 列表（每行一个）
                  <textarea
                    rows={3}
                    value={newSheetsText}
                    onChange={(e) => setNewSheetsText(e.target.value)}
                  />
                </label>
              ) : (
                <label>
                  初始章节 / 页面（每行一个）
                  <textarea
                    rows={3}
                    value={newSectionsText}
                    onChange={(e) => setNewSectionsText(e.target.value)}
                  />
                </label>
              )}
            </>
          )}

          <div className="rwb-report-form-grid">
            <label>
              关联报告项目（可选）
              <Select value={newWorkflowId} onChange={(e) => setNewWorkflowId(e.target.value)}>
                <option value="">通用模板包</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            </label>
            <label>
              说明（可选）
              <input
                className="rwb-input"
                maxLength={200}
                placeholder="适用口径或母版规范"
                value={newDescription}
                onChange={(e) => setNewDescription(e.target.value)}
              />
            </label>
          </div>
        </div>
      </GlassModal>

      {/* Package Detail, AI Edit, Version Diff & Rollback Drawer */}
      <GlassModal
        open={Boolean(detail)}
        drawer
        size="lg"
        title={detail ? `${detail.package.name} · v${detail.package.current_version}` : '模板包工作室'}
        onClose={() => {
          if (!aiBusy && rollingBackVer === null) setDetail(null);
        }}
        footer={
          detail ? (
            <div className="rwb-action-row rwb-ph-footer-row">
              <a
                className="rwb-button rwb-button--sm rwb-button--ghost"
                href={getTemplatePackageDownloadUrl(
                  api,
                  detail.package.id,
                  detail.package.current_version,
                )}
              >
                <ShellIcon name="download" />
                <span>下载当前 v{detail.package.current_version}</span>
              </a>
              <Button size="sm" variant="ghost" onClick={() => setDetail(null)}>
                关闭
              </Button>
            </div>
          ) : null
        }
      >
        {detail ? (
          <div className="rwb-stack-md" data-template-package-detail={detail.package.id}>
            {detailError && <StatusBanner tone="danger">{detailError}</StatusBanner>}

            <div className="rwb-ph-meta-bar">
              <div className="rwb-action-row">
                <Badge size="sm" tone="neutral">
                  {FORMAT_LABELS[detail.package.format]}
                </Badge>
                <Badge size="sm" tone="info">
                  当前 v{detail.package.current_version}（共 {detail.versions.length} 版）
                </Badge>
                <Badge size="sm" tone="neutral">
                  槽位 {detail.current_snapshot.slot_count}
                </Badge>
              </div>
              <SegmentedControl
                label="模板包视图"
                hideLegend
                size="sm"
                value={detailTab}
                options={[
                  { value: 'ai_edit', label: 'AI 辅助调整' },
                  { value: 'versions', label: `版本与回滚 (${detail.versions.length})` },
                  { value: 'rules', label: '占位符与规则 JSON' },
                ]}
                onChange={(val) => setDetailTab(val as 'ai_edit' | 'versions' | 'rules')}
              />
            </div>

            {detailTab === 'ai_edit' && (
              <div className="rwb-stack-md" data-template-ai-edit-panel="">
                <div className="rwb-ph-two-col">
                  <label className="rwb-ph-field">
                    <span>外置 Harness</span>
                    <Select
                      disabled={aiBusy}
                      value={selectedAgentId}
                      onChange={(e) => setSelectedAgentId(e.target.value)}
                    >
                      {agents.length === 0 ? (
                        <option value="">默认外置 Harness</option>
                      ) : (
                        agents.map((a) => (
                          <option key={a.id} value={a.id} disabled={!a.available}>
                            {a.name}
                            {!a.available ? '（不可用）' : ''}
                          </option>
                        ))
                      )}
                    </Select>
                  </label>
                  <label className="rwb-ph-field">
                    <span>思考档位</span>
                    <Select
                      disabled={aiBusy}
                      value={reasoningEffort}
                      onChange={(e) => setReasoningEffort(e.target.value as ReasoningEffortLevel)}
                    >
                      {REASONING_OPTIONS.map((opt) => (
                        <option key={opt.value || 'default'} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </Select>
                  </label>
                </div>

                <label className="rwb-ph-field">
                  <span>自然语言模板调整指令（原子同步母版与 placeholders.json）</span>
                  <textarea
                    rows={4}
                    disabled={aiBusy}
                    data-template-ai-instruction=""
                    placeholder={
                      detail.package.format === 'xlsx'
                        ? '例如：新增“周度资金流”Sheet，编写标准环比公式（禁止写死公式结果）并同步更新抽取规则'
                        : detail.package.format === 'pptx'
                          ? '例如：新增第 3 页“资金流向与风险提示”，插入 {{fund_flow_summary}} 占位符并控制文字不溢出'
                          : '例如：在“核心结论”后新增“估值分位”章节，插入 {{valuation_summary}} 占位符并绑定 DataHub 口径提示词'
                    }
                    value={instruction}
                    onChange={(e) => setInstruction(e.target.value)}
                  />
                </label>

                <label className="rwb-ph-field">
                  <span>本次版本备注（可选）</span>
                  <input
                    className="rwb-input"
                    disabled={aiBusy}
                    placeholder={`例如：v${detail.package.current_version + 1} 新增估值分位占位符`}
                    value={changeSummary}
                    onChange={(e) => setChangeSummary(e.target.value)}
                  />
                </label>

                <div className="rwb-action-row rwb-ph-diff-actions">
                  <Button
                    size="sm"
                    variant="secondary"
                    pending={aiBusy}
                    data-template-ai-dryrun=""
                    onClick={() => void handleAiEdit(true)}
                  >
                    预览变更 (Dry Run)
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    pending={aiBusy}
                    data-template-ai-apply=""
                    onClick={() => void handleAiEdit(false)}
                  >
                    <ShellIcon name="spark" />
                    <span>执行并生成 v{detail.package.current_version + 1}</span>
                  </Button>
                </div>

                {aiPreview?.status === 'handoff' && aiPreview.handoff_prompt && (
                  <div className="rwb-ph-diff-card rwb-stack-xs">
                    <div className="rwb-cr-head">
                      <strong>桌面端代理派发提示词</strong>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          navigator.clipboard?.writeText(aiPreview.handoff_prompt || '').catch(() => {});
                          notifyToast('已复制模板编辑提示词', { tone: 'info' });
                        }}
                      >
                        <ShellIcon name="copy" />
                        <span>复制</span>
                      </Button>
                    </div>
                    <pre className="rwb-ph-pre">{aiPreview.handoff_prompt}</pre>
                  </div>
                )}

                {aiPreview?.diff && (
                  <PackageDiffBlock
                    diff={aiPreview.diff}
                    heading={
                      aiPreview.dry_run
                        ? `预览差异 · v${aiPreview.from_version} → 拟 v${aiPreview.proposed_version}（未落盘）`
                        : `已提交差异 · v${detail.package.current_version}`
                    }
                  />
                )}

                {!aiPreview?.diff && detail.current_snapshot?.diff_metadata && (
                  <>
                    <SlideOverflowGuardBlock
                      check={detail.current_snapshot.diff_metadata.slide_overflow_check}
                    />
                    <ExcelFormulaGuardBlock
                      check={detail.current_snapshot.diff_metadata.excel_formula_check}
                    />
                  </>
                )}
              </div>
            )}

            {detailTab === 'versions' && (
              <div className="rwb-stack-md" data-template-versions-panel="">
                <div className="rwb-rd-list-wrap">
                  {detail.versions.map((ver) => {
                    const isCurrent = ver.version === detail.package.current_version;
                    return (
                      <div
                        key={ver.version}
                        className="rwb-tp-version-row"
                        data-template-version-row={ver.version}
                      >
                        <div className="rwb-stack-xs">
                          <div className="rwb-action-row">
                            <strong>{ver.version_label}</strong>
                            {isCurrent && (
                              <Badge size="sm" tone="success">
                                当前版本
                              </Badge>
                            )}
                            {ver.rolled_back_from != null && (
                              <Badge size="sm" tone="warning">
                                回滚自 v{ver.rolled_back_from}
                              </Badge>
                            )}
                            <span className="rwb-muted-sm rwb-mono-num">
                              {formatDateTime(ver.created_at)}
                            </span>
                          </div>
                          <small className="rwb-muted-sm">
                            {ver.change_summary || '版本快照'} · 槽位 {ver.slot_count}
                            {ver.agent_id ? ` · Agent: ${ver.agent_id}` : ''}
                          </small>
                        </div>
                        <div className="rwb-action-row">
                          <Button
                            size="sm"
                            variant="ghost"
                            pending={diffLoading && diffVersion === ver.version}
                            onClick={() => void handleLoadVersionDiff(ver.version, ver.parent_version)}
                          >
                            对比
                          </Button>
                          <a
                            className="rwb-button rwb-button--sm rwb-button--ghost"
                            href={getTemplatePackageDownloadUrl(api, detail.package.id, ver.version)}
                          >
                            下载
                          </a>
                          {!isCurrent && (
                            <Button
                              size="sm"
                              variant="secondary"
                              pending={rollingBackVer === ver.version}
                              data-rollback-template-version={ver.version}
                              onClick={() => void handleRollback(ver.version)}
                            >
                              <ShellIcon name="undo" />
                              <span>回滚</span>
                            </Button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>

                {loadedDiff && diffVersion !== null && (
                  <PackageDiffBlock
                    diff={loadedDiff}
                    heading={
                      diffAgainst != null
                        ? `版本差异对比 · v${diffAgainst} → v${diffVersion}`
                        : `版本 v${diffVersion} 结构与校验摘要`
                    }
                  />
                )}
              </div>
            )}

            {detailTab === 'rules' && (
              <div className="rwb-stack-md" data-template-rules-json-panel="">
                <section className="rwb-stack-xs">
                  <div className="rwb-cr-head">
                    <h4>已同步 placeholders.json（{slotEntries.length} 个槽位）</h4>
                    <Badge size="sm" tone="success">
                      与模板文件原子同步
                    </Badge>
                  </div>
                  {slotEntries.length === 0 ? (
                    <p className="rwb-muted-sm">当前模板暂无文本占位符槽位。</p>
                  ) : (
                    <div className="rwb-stack-xs">
                      {slotEntries.slice(0, 20).map((slot) => (
                        <div key={slot.slot_id} className="rwb-cr-cit-row">
                          <div className="rwb-cr-row-top">
                            <strong>{slot.label || slot.slot_id}</strong>
                            <Badge size="sm" tone={slot.placeholder_key ? 'info' : 'neutral'}>
                              {slot.section || '正文'}
                            </Badge>
                          </div>
                          {slot.prompt && <small className="rwb-muted-sm">提示词：{slot.prompt}</small>}
                          {slot.keywords?.length > 0 && (
                            <small className="rwb-muted-sm">关键词：{slot.keywords.join('、')}</small>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </section>

                <section className="rwb-stack-xs">
                  <h4>extraction_rules.json（图表 / Sheet / 公式抽取规则）</h4>
                  <pre className="rwb-ph-pre">
                    {JSON.stringify(detail.extraction_rules || {}, null, 2)}
                  </pre>
                </section>
              </div>
            )}
          </div>
        ) : null}
      </GlassModal>
    </div>
  );
}
