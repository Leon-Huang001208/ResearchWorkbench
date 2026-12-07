import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassCard,
  GlassModal,
  GlassSurface,
  Select,
  StateView,
  StatusBanner,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import type {
  CapabilityEditorDraftModel,
  CapabilityWorkspaceEntry,
  DataCatalogCapabilityCard,
  DataCatalogSourceCard,
  MCPServerDialogModel,
  SkillsKindFilter,
  SkillsViewFilter,
  SkillsWorkspaceProps,
  WorkspaceNoticeTone,
} from './workspace-types';
import './styles/phase3-skills-reports.css';

export interface SkillsWorkspaceComponentProps extends SkillsWorkspaceProps {
  onMountPluginHost?: (el: HTMLElement | null) => void;
  onCapabilityVersionAction?: (
    id: string,
    action: 'versions' | 'versionDetail' | 'rollback',
    version?: number,
  ) => void;
}

const KIND_TABS: Array<{ id: 'skill' | 'connector' | 'plugin'; label: string }> = [
  { id: 'skill', label: '技能' },
  { id: 'connector', label: '连接器' },
  { id: 'plugin', label: '插件' },
];

const KIND_LABELS: Record<SkillsKindFilter, string> = {
  skill: '技能',
  connector: '连接器',
  plugin: '插件',
  method: '研究方法',
  workflow: '步骤模板',
  tool: '工具',
  data: '数据能力',
};

const SUBVIEWS: Record<'skill' | 'connector' | 'plugin', Array<{ id: SkillsViewFilter; label: string }>> = {
  skill: [
    { id: 'library', label: '全部技能' },
    { id: 'mine', label: '我的技能' },
  ],
  connector: [
    { id: 'library', label: '全部连接器' },
    { id: 'market', label: '添加 MCP' },
    { id: 'connections', label: '连接状态' },
  ],
  plugin: [],
};

const DATA_LABELS: Record<string, string> = {
  ready: '已接入',
  blocked_config: '待配置',
  blocked_dependency: '缺少依赖',
  disabled: '未接入',
  error: '接入异常',
  untested: '未检测',
  checking: '检测中',
  healthy: '健康',
  degraded: '降级',
  unavailable: '不可用',
  none: '无需鉴权',
  api_key: 'API Key',
  account: '账号授权',
  terminal: '本机终端',
  local: '本地数据',
  formal: '正式来源',
  datahub: '当前 DataHub',
  legacy: '旧适配器',
};

const STEP_TYPES = ['取数', '刷新底稿', '检索', '分析', '段落', '图表', '表格', '文件组装', '交付检查'];

function primaryKind(kind: SkillsKindFilter): 'skill' | 'connector' | 'plugin' {
  if (kind === 'method' || kind === 'workflow') return 'skill';
  if (kind === 'tool' || kind === 'data') return 'connector';
  return kind === 'connector' || kind === 'plugin' ? kind : 'skill';
}

function toTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

function entryIconName(kind: SkillsKindFilter, id: string): string {
  if (kind === 'tool') return 'grid';
  if (kind === 'workflow') return 'layers';
  if (kind === 'data') return 'database';
  if (id === 'company-research') return 'company';
  if (id === 'industry-research') return 'industry';
  if (id === 'fund-evaluation') return 'chart';
  return 'document';
}

function skillHash(kind: SkillsKindFilter, view: SkillsViewFilter): string {
  const safeKind = primaryKind(kind);
  const params = new URLSearchParams({ kind: safeKind });
  if (kind !== safeKind && ['method', 'workflow', 'tool', 'data'].includes(kind)) {
    params.set('kind', kind);
  }
  if (view !== 'library') params.set('view', view);
  return `#/skills?${params.toString()}`;
}

interface InstituteGroupMeta {
  id: string;
  name: string;
  shortName: string;
  division: 'macro_5' | 'industry_6' | 'foundation';
  divisionLabel: string;
  icon: string;
  description: string;
}

const INSTITUTE_GROUPS_CATALOG: InstituteGroupMeta[] = [
  { id: 'macro', name: '宏观经济', shortName: '宏观经济', division: 'macro_5', divisionLabel: '总量研究', icon: 'globe', description: '经济增长、通胀（CPI/PPI）、财政与货币政策、社融流动性与跨资产宏观传导。' },
  { id: 'geopolitics', name: '地缘政治与政策', shortName: '地缘与政策', division: 'macro_5', divisionLabel: '总量研究', icon: 'radar', description: '全球地缘冲突、大国博弈、关税制裁、选举与国内政策定调及事件时间线传导。' },
  { id: 'strategy', name: '策略研究', shortName: '策略研究', division: 'macro_5', divisionLabel: '总量研究', icon: 'navStrategy', description: '大盘择时、ERP、风格轮动、行业景气与拥挤度比较、市场心理与预期差定价。' },
  { id: 'fixed_income', name: '固定收益', shortName: '固定收益', division: 'macro_5', divisionLabel: '总量研究', icon: 'layers', description: '利率债收益率曲线、资金面、利率均线择时、信用债排雷与可转债研究。' },
  { id: 'quant', name: '金工量化', shortName: '金工量化', division: 'macro_5', divisionLabel: '总量研究', icon: 'navAssets', description: '多因子研究、形态学/缠论择时、公募基金评价、持仓穿透、组合重合度与 ETF 资金流。' },
  { id: 'tech', name: '大科技（TMT）', shortName: '大科技', division: 'industry_6', divisionLabel: '产业研究', icon: 'cpu', description: '电子行业、信息技术、通信、文化传媒及 AI 产业链。' },
  { id: 'manufacturing', name: '大制造与新能源', shortName: '制造与新能源', division: 'industry_6', divisionLabel: '产业研究', icon: 'industry', description: '机械设备、电气电力新能源、汽车零配、国防军工与机器人。' },
  { id: 'consumer', name: '大消费', shortName: '大消费', division: 'industry_6', divisionLabel: '产业研究', icon: 'flame', description: '食品饮料、家用电器、农林牧渔、纺织服装、造纸轻工、商业贸易、餐旅服劳。' },
  { id: 'healthcare', name: '医药保健', shortName: '医药保健', division: 'industry_6', divisionLabel: '产业研究', icon: 'activity', description: '化学原料药、化学制剂、中药、医疗器械、生物制品、医药流通与医疗服务。' },
  { id: 'energy_materials', name: '能源材料与基建公用', shortName: '能源与基建', division: 'industry_6', divisionLabel: '产业研究', icon: 'database', description: '煤炭开采、石油化工、基础化工、黑色金属、有色金属、建筑材料、公用事业与交运物流。' },
  { id: 'financials', name: '大金融与地产', shortName: '金融与地产', division: 'industry_6', divisionLabel: '产业研究', icon: 'company', description: '银行、非银金融（证券/保险/其他金融）与房地产。' },
  { id: 'common', name: '公共研究底座', shortName: '公共底座', division: 'foundation', divisionLabel: '底座与视角', icon: 'book', description: '跨组通用的公司财报、行业通用研究、卖方研报脱水、上传资料精读与框架补证。' },
  { id: 'investors', name: '买方大师视角库', shortName: '大师视角库', division: 'foundation', divisionLabel: '底座与视角', icon: 'spark', description: '投资大师公开方法论视角，统一第三人称框架应用，可叠加于各组结论交叉审视。' },
];

const INSTITUTE_GROUP_BY_ID = new Map(INSTITUTE_GROUPS_CATALOG.map((g) => [g.id, g]));

function resolveEntryInstituteGroup(item: CapabilityWorkspaceEntry): string {
  const direct = (item.instituteGroup || '').trim();
  if (direct && INSTITUTE_GROUP_BY_ID.has(direct)) return direct;
  const hay = `${item.name} ${item.category} ${item.id}`.toLowerCase();
  if (/宏观|macro|流动性|通胀/.test(hay)) return 'macro';
  if (/地缘|政策|事件|geopolit/.test(hay)) return 'geopolitics';
  if (/策略|市场|择时|情绪|轮动|erp|心理|拥挤/.test(hay)) return 'strategy';
  if (/固收|债券|利率|信用|可转债|fixed/.test(hay)) return 'fixed_income';
  if (/量化|因子|基金|缠论|etf|组合|quant/.test(hay)) return 'quant';
  if (/大师|perspective|巴菲特|芒格|达利欧|霍华德|彼得林奇|费雪|索罗斯|克拉曼/.test(hay)) return 'investors';
  return 'common';
}

function resolveSkillCardIcon(item: CapabilityWorkspaceEntry, groupId: string): string {
  const hay = `${item.id} ${item.name} ${item.category || ''}`.toLowerCase();
  if (item.kind === 'tool') return 'plug';
  if (item.kind === 'data') return 'database';
  if (groupId === 'investors' || /视角|perspective/.test(hay)) return 'spark';
  if (/简报|研报|新闻|资讯|daily|brief|report/.test(hay)) return 'newspaper';
  if (/景气|拥挤|温度|情绪|心理|叙事/.test(hay)) return 'gauge';
  if (/象限|轮动|择时|erp|溢价/.test(hay)) return 'navStrategy';
  if (/博弈|行为|偏差|决策|预期差/.test(hay)) return 'navLogic';
  if (/微观|盘口|资金流|仓位|流动性/.test(hay)) return 'activity';
  if (/跨市场|全球|宏观|汇率|国际/.test(hay)) return 'globe';
  if (/地缘|政策|事件|冲突|关税/.test(hay)) return 'radar';
  if (/公司|财报|业绩|财务|估值|一致预期/.test(hay)) return 'company';
  if (/行业|产业|供应链|主题/.test(hay)) return 'industry';
  if (/基金|etf|组合|持仓/.test(hay)) return 'pieChart';
  if (/因子|量化|缠论|形态|回测|k线/.test(hay)) return 'candles';
  if (/市场|大盘|行情/.test(hay)) return 'navMarket';
  if (/框架|验证|实验|研究方法/.test(hay)) return 'flask';
  if (/定时|跟踪|监控|披露/.test(hay)) return 'calendarClock';
  if (/资料|文档|精读/.test(hay)) return 'book';
  if (item.kind === 'workflow') return 'layers';
  return INSTITUTE_GROUP_BY_ID.get(groupId)?.icon || 'document';
}

function resolveSkillFooterBadge(
  item: CapabilityWorkspaceEntry,
  groupMeta: InstituteGroupMeta | undefined,
): string {
  const rawCat = (item.category || '').trim();
  if (
    rawCat &&
    rawCat !== '通用' &&
    rawCat !== '默认' &&
    rawCat !== groupMeta?.name &&
    rawCat !== groupMeta?.shortName
  ) {
    return rawCat;
  }
  if (item.kind === 'workflow') return '步骤模板';
  if (groupMeta?.id === 'investors') return '投资框架';
  if (groupMeta) return groupMeta.divisionLabel;
  return '研究技能';
}

function CapabilityCard({
  item,
  busy,
  showGroupTag = false,
  onPreview,
}: {
  item: CapabilityWorkspaceEntry;
  busy?: boolean;
  showGroupTag?: boolean;
  onPreview?: (entry: CapabilityWorkspaceEntry) => void;
  onUse?: (entry: CapabilityWorkspaceEntry) => void;
}) {
  const detailProps =
    item.kind === 'tool'
      ? { 'data-tool-detail': item.id }
      : item.kind === 'data'
        ? { 'data-data-capability-detail': item.id }
        : { 'data-skill-detail': item.id };

  const shortcutProps =
    item.kind === 'method'
      ? { 'data-use-method': item.id, 'data-skill-shortcut': item.id }
      : item.kind === 'skill' || item.kind === 'workflow'
        ? { 'data-use-skill': item.id, 'data-skill-shortcut': item.id }
        : {};

  const isHealthy = item.available || item.status === 'enabled';
  const statusTone: Tone = isHealthy
    ? 'success'
    : ['invalid', 'blocked_dependencies'].includes(item.status)
      ? 'danger'
      : 'neutral';

  const statusText = item.statusLabel || (isHealthy ? '已启用' : item.status);
  const groupId = resolveEntryInstituteGroup(item);
  const groupMeta = INSTITUTE_GROUP_BY_ID.get(groupId);
  const iconName = resolveSkillCardIcon(item, groupId);
  const formats = (item.formats || []).slice(0, 3);
  const footerBadge = resolveSkillFooterBadge(item, groupMeta);

  return (
    <article
      role="button"
      tabIndex={busy ? -1 : 0}
      className="capability-workspace-card rwb-skill-card"
      data-cap-tone={statusTone}
      data-cap-preview-trigger={`${item.kind}:${item.id}`}
      {...detailProps}
      {...shortcutProps}
      onClick={() => !busy && onPreview?.(item)}
      onKeyDown={(e) => {
        if (!busy && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          onPreview?.(item);
        }
      }}
    >
      <div className="rwb-skill-card-top">
        <span className="rwb-skill-card-icon" aria-hidden="true">
          <ShellIcon name={iconName} />
        </span>
        <div className="rwb-skill-card-status">
          {item.sourceKey === 'mine' ? (
            <span className="rwb-skill-mine-pill">自定义</span>
          ) : null}
          <span
            className={`rwb-cap-status-dot is-${statusTone}`}
            title={statusText}
            aria-label={statusText}
          />
        </div>
      </div>

      <div className="rwb-skill-card-body">
        <h3 className="rwb-skill-card-title" title={item.name}>
          {item.name}
        </h3>
        <p className="rwb-skill-card-desc" title={item.description || undefined}>
          {item.description || '尚未提供简介'}
        </p>
      </div>

      <div className="rwb-skill-card-foot">
        <div className="rwb-skill-card-tags">
          {showGroupTag && groupMeta ? (
            <span className="rwb-cap-group-tag">{groupMeta.shortName}</span>
          ) : null}
          {formats.length ? (
            formats.map((fmt) => (
              <span key={fmt} className="rwb-skill-format-chip">
                {fmt.toUpperCase()}
              </span>
            ))
          ) : !showGroupTag ? (
            <span className="rwb-skill-domain-label">{footerBadge}</span>
          ) : null}
        </div>
        <span className="rwb-skill-card-cta" aria-hidden="true">
          <span>详情</span>
          <ShellIcon name="arrowRight" />
        </span>
      </div>
    </article>
  );
}

function CapabilityEditorForm({
  draft,
  items,
  tools,
  busy,
  onSave,
  onCancel,
  onEditorAction,
}: {
  draft: CapabilityEditorDraftModel;
  items: CapabilityWorkspaceEntry[];
  tools: Array<{ id: string; name: string; description?: string; selectable?: boolean }>;
  busy?: boolean;
  onSave?: (draft: CapabilityEditorDraftModel) => void;
  onCancel?: () => void;
  onEditorAction?: (action: string, payload?: Record<string, unknown>) => void;
}) {
  const [local, setLocal] = useState<CapabilityEditorDraftModel>(draft);
  const [announcement, setAnnouncement] = useState(draft.announcement || '');
  const formId = useId();
  const draftIdentity = `${draft.id || 'new'}:${draft.kind}`;
  const inputsSig = JSON.stringify(
    draft.inputs.map((item) => `${item.name}|${item.label}|${item.type}|${Boolean(item.required)}`),
  );
  const stepsSig = JSON.stringify(draft.steps.map((item) => item.clientKey));
  const filesSig = JSON.stringify(
    draft.files.map((item) => `${item.path}|${item.sha256 || ''}|${Boolean(item.reviewed)}`),
  );
  const prevSyncRef = useRef({
    identity: draftIdentity,
    inputsSig,
    stepsSig,
    filesSig,
  });

  useEffect(() => {
    const prevSync = prevSyncRef.current;
    if (prevSync.identity !== draftIdentity) {
      setLocal(draft);
      setAnnouncement(draft.announcement || '');
      prevSyncRef.current = { identity: draftIdentity, inputsSig, stepsSig, filesSig };
      return;
    }
    const inputsChanged = prevSync.inputsSig !== inputsSig;
    const stepsChanged = prevSync.stepsSig !== stepsSig;
    const filesChanged = prevSync.filesSig !== filesSig;
    if (inputsChanged || stepsChanged || filesChanged) {
      setLocal((prev) => ({
        ...prev,
        ...(inputsChanged ? { inputs: draft.inputs } : {}),
        ...(stepsChanged ? { steps: draft.steps } : {}),
        ...(filesChanged ? { files: draft.files } : {}),
      }));
      prevSyncRef.current = { identity: draftIdentity, inputsSig, stepsSig, filesSig };
    }
    if (draft.announcement) setAnnouncement(draft.announcement);
  }, [draft, draftIdentity, inputsSig, stepsSig, filesSig]);

  const allToolIds = useMemo(() => {
    const knownIds = new Set(tools.map((t) => t.id));
    const extras = local.requiredTools
      .filter((id) => !knownIds.has(id))
      .map((id) => ({ id, name: `${id}（目录未声明）` }));
    return [...tools, ...extras];
  }, [tools, local.requiredTools]);

  const moveLocalStep = (index: number, dir: -1 | 1) => {
    const target = index + dir;
    if (target < 0 || target >= local.steps.length) return;
    const next = [...local.steps];
    const [moved] = next.splice(index, 1);
    next.splice(target, 0, moved);
    const nextLocal: CapabilityEditorDraftModel = { ...local, steps: next };
    setLocal(nextLocal);
    setAnnouncement(`${moved.title || `步骤 ${index + 1}`}已移动到第 ${target + 1} 步，共 ${next.length} 步`);
    onEditorAction?.('stepMove', { index, direction: dir, draft: nextLocal });
  };

  return (
    <GlassCard
      className="capability-editor"
      title={`${local.id ? '编辑' : '新建'} ${local.kind === 'workflow' ? 'Workflow' : 'Skill'} 草稿`}
      actions={
        <Button disabled={busy} data-cap-cancel-edit="" onClick={onCancel}>
          返回详情
        </Button>
      }
    >
      <StatusBanner tone="warning">
        保存完整候选，不改变当前启用版本。导入问题需你明确修正；保存不等于发布，静态检查不执行包。
      </StatusBanner>
      <form
        id="cap-editor-form"
        className="rwb-editor-form"
        onSubmit={(event) => {
          event.preventDefault();
          onSave?.(local);
        }}
      >
        <fieldset disabled={busy}>
          <div className="rwb-editor-grid">
            <label className="rwb-field" htmlFor={`${formId}-name`}>
              <span>中文名称</span>
              <input
                id={`${formId}-name`}
                name="name"
                required
                value={local.name}
                onChange={(e) => setLocal({ ...local, name: e.target.value })}
              />
            </label>
            <label className="rwb-field" htmlFor={`${formId}-slug`}>
              <span>技术名称 slug（须与 SKILL.md name 一致）</span>
              <input
                id={`${formId}-slug`}
                name="slug"
                required
                value={local.slug}
                onChange={(e) => setLocal({ ...local, slug: e.target.value })}
              />
            </label>
            <label className="rwb-field" htmlFor={`${formId}-category`}>
              <span>分类</span>
              <input
                id={`${formId}-category`}
                name="category"
                required
                value={local.category}
                onChange={(e) => setLocal({ ...local, category: e.target.value })}
              />
            </label>
          </div>

          <label className="rwb-field" htmlFor={`${formId}-desc`}>
            <span>中文简介</span>
            <textarea
              id={`${formId}-desc`}
              name="description"
              rows={3}
              required
              value={local.description}
              onChange={(e) => setLocal({ ...local, description: e.target.value })}
            />
          </label>

          <label className="rwb-field" htmlFor={`${formId}-scenarios`}>
            <span>适用场景（每行一项）</span>
            <textarea
              id={`${formId}-scenarios`}
              name="scenarios"
              rows={3}
              required
              value={local.scenariosText}
              onChange={(e) => setLocal({ ...local, scenariosText: e.target.value })}
            />
          </label>

          <div className="rwb-editor-section">
            <div className="rwb-section-head">
              <h3>输入与文件要求</h3>
              <Button
                size="sm"
                data-input-add=""
                onClick={() => {
                  const nextLocal: CapabilityEditorDraftModel = {
                    ...local,
                    inputs: [...local.inputs, { name: '', label: '', type: 'text', required: true }],
                  };
                  setLocal(nextLocal);
                  onEditorAction?.('inputAdd', { draft: nextLocal });
                }}
              >
                添加输入
              </Button>
            </div>
            {local.inputs.map((input, idx) => (
              <div key={`input-${idx}`} className="rwb-editor-row">
                <div className="rwb-editor-grid">
                  <label className="rwb-field">
                    <span>输入技术名称</span>
                    <input
                      name={`input-${idx}-name`}
                      required
                      value={input.name}
                      onChange={(e) => {
                        const next = [...local.inputs];
                        next[idx] = { ...next[idx], name: e.target.value };
                        setLocal({ ...local, inputs: next });
                      }}
                    />
                  </label>
                  <label className="rwb-field">
                    <span>中文标签</span>
                    <input
                      name={`input-${idx}-label`}
                      required
                      value={input.label}
                      onChange={(e) => {
                        const next = [...local.inputs];
                        next[idx] = { ...next[idx], label: e.target.value };
                        setLocal({ ...local, inputs: next });
                      }}
                    />
                  </label>
                  <label className="rwb-field">
                    <span>类型</span>
                    <Select
                      name={`input-${idx}-type`}
                      value={input.type}
                      onChange={(e) => {
                        const next = [...local.inputs];
                        next[idx] = { ...next[idx], type: e.target.value };
                        setLocal({ ...local, inputs: next });
                      }}
                    >
                      {['text', 'file', 'date', 'number'].map((t) => (
                        <option key={t} value={t}>
                          {t}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label className="rwb-check-label">
                    <input
                      type="checkbox"
                      name={`input-${idx}-required`}
                      checked={input.required}
                      onChange={(e) => {
                        const next = [...local.inputs];
                        next[idx] = { ...next[idx], required: e.target.checked };
                        setLocal({ ...local, inputs: next });
                      }}
                    />
                    <span>必填</span>
                  </label>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  data-input-remove={String(idx)}
                  onClick={() => {
                    const nextLocal: CapabilityEditorDraftModel = {
                      ...local,
                      inputs: local.inputs.filter((_, i) => i !== idx),
                    };
                    setLocal(nextLocal);
                    onEditorAction?.('inputRemove', { index: idx, draft: nextLocal });
                  }}
                >
                  移除此输入
                </Button>
              </div>
            ))}
          </div>

          <div className="rwb-editor-section">
            <h3>默认输出（发送时显式格式优先）</h3>
            <div className="rwb-check-group">
              {['md', 'html', 'docx', 'xlsx', 'png'].map((fmt) => (
                <label key={fmt} className="rwb-check-label">
                  <input
                    type="checkbox"
                    name="default_formats"
                    value={fmt}
                    checked={local.defaultFormats.includes(fmt)}
                    onChange={(e) => {
                      const next = e.target.checked
                        ? [...local.defaultFormats, fmt]
                        : local.defaultFormats.filter((v) => v !== fmt);
                      setLocal({ ...local, defaultFormats: next });
                    }}
                  />
                  <span>{fmt.toUpperCase()}</span>
                </label>
              ))}
            </div>
          </div>

          <div className="rwb-editor-section">
            <h3>所需工具（不改变原生审批）</h3>
            <div className="rwb-check-group">
              {allToolIds.map((tool) => (
                <label key={tool.id} className="rwb-check-label">
                  <input
                    type="checkbox"
                    name="required_tools"
                    value={tool.id}
                    checked={local.requiredTools.includes(tool.id)}
                    onChange={(e) => {
                      const next = e.target.checked
                        ? [...local.requiredTools, tool.id]
                        : local.requiredTools.filter((v) => v !== tool.id);
                      setLocal({ ...local, requiredTools: next });
                    }}
                  />
                  <span>{tool.name}</span>
                </label>
              ))}
            </div>
          </div>

          <label className="rwb-field" htmlFor={`${formId}-deps`}>
            <span>依赖（每行一项，不自动安装）</span>
            <textarea
              id={`${formId}-deps`}
              name="dependencies"
              rows={2}
              value={local.dependenciesText}
              onChange={(e) => setLocal({ ...local, dependenciesText: e.target.value })}
            />
          </label>

          <div className="rwb-editor-section">
            <h3>推理方法策略</h3>
            <div className="rwb-editor-grid">
              <label className="rwb-field">
                <span>必需方法</span>
                <textarea
                  name="method-required"
                  rows={2}
                  value={local.methodRequiredText}
                  onChange={(e) => setLocal({ ...local, methodRequiredText: e.target.value })}
                />
              </label>
              <label className="rwb-field">
                <span>推荐方法</span>
                <textarea
                  name="method-recommended"
                  rows={2}
                  value={local.methodRecommendedText}
                  onChange={(e) => setLocal({ ...local, methodRecommendedText: e.target.value })}
                />
              </label>
              <label className="rwb-field">
                <span>排除方法</span>
                <textarea
                  name="method-excluded"
                  rows={2}
                  value={local.methodExcludedText}
                  onChange={(e) => setLocal({ ...local, methodExcludedText: e.target.value })}
                />
              </label>
            </div>
          </div>

          {local.kind === 'workflow' ? (
            <section className="rwb-editor-section" aria-label="结构化 Workflow 步骤">
              <div className="rwb-section-head">
                <div>
                  <h3>结构化步骤</h3>
                  <p className="rwb-muted-sm">步骤顺序是模板，不代表执行证据。</p>
                </div>
                <Button
                  size="sm"
                  data-step-add=""
                  onClick={() => {
                    const key = `step-${Date.now().toString(36)}-${local.steps.length}`;
                    const nextLocal: CapabilityEditorDraftModel = {
                      ...local,
                      steps: [
                        ...local.steps,
                        { clientKey: key, type: '分析', title: '', instruction: '', skillId: '', tools: [] },
                      ],
                    };
                    setLocal(nextLocal);
                    onEditorAction?.('stepAdd', { draft: nextLocal });
                  }}
                >
                  添加步骤
                </Button>
              </div>
              {local.steps.map((step, idx) => (
                <div key={step.clientKey} className="rwb-editor-row" data-step-key={step.clientKey}>
                  <div className="rwb-section-head">
                    <strong>步骤 {idx + 1}</strong>
                    <code className="rwb-mono-sm">{step.clientKey}</code>
                  </div>
                  <div className="rwb-editor-grid">
                    <label className="rwb-field">
                      <span>步骤类型</span>
                      <Select
                        name={`step-${idx}-type`}
                        value={step.type}
                        onChange={(e) => {
                          const next = [...local.steps];
                          next[idx] = { ...next[idx], type: e.target.value };
                          setLocal({ ...local, steps: next });
                        }}
                      >
                        {STEP_TYPES.map((t) => (
                          <option key={t} value={t}>
                            {t}
                          </option>
                        ))}
                      </Select>
                    </label>
                    <label className="rwb-field">
                      <span>步骤名称</span>
                      <input
                        name={`step-${idx}-title`}
                        required
                        value={step.title}
                        onChange={(e) => {
                          const next = [...local.steps];
                          next[idx] = { ...next[idx], title: e.target.value };
                          setLocal({ ...local, steps: next });
                        }}
                      />
                    </label>
                    <label className="rwb-field">
                      <span>关联已启用 Skill</span>
                      <Select
                        name={`step-${idx}-skill`}
                        value={step.skillId}
                        onChange={(e) => {
                          const next = [...local.steps];
                          next[idx] = { ...next[idx], skillId: e.target.value };
                          setLocal({ ...local, steps: next });
                        }}
                      >
                        <option value="">不关联</option>
                        {items
                          .filter((item) => item.kind === 'skill')
                          .map((item) => (
                            <option key={item.id} value={item.id}>
                              {item.name}
                              {item.version ? ` · v${item.version}` : ''}
                            </option>
                          ))}
                      </Select>
                    </label>
                  </div>
                  <label className="rwb-field">
                    <span>步骤要求</span>
                    <textarea
                      name={`step-${idx}-instruction`}
                      rows={3}
                      required
                      value={step.instruction}
                      onChange={(e) => {
                        const next = [...local.steps];
                        next[idx] = { ...next[idx], instruction: e.target.value };
                        setLocal({ ...local, steps: next });
                      }}
                    />
                  </label>
                  <div className="rwb-editor-section">
                    <span className="rwb-muted-sm">步骤工具意图（不授予原生审批）</span>
                    <div className="rwb-check-grid">
                      {[
                        ...tools,
                        ...step.tools
                          .filter((id) => !tools.some((tool) => tool.id === id))
                          .map((id) => ({ id, name: `${id}（目录未声明）` })),
                      ].map((tool) => (
                        <label key={`${step.clientKey}-tool-${tool.id}`} className="rwb-check-label">
                          <input
                            type="checkbox"
                            name={`step-${idx}-tools`}
                            value={tool.id}
                            checked={step.tools.includes(tool.id)}
                            onChange={(e) => {
                              const nextTools = e.target.checked
                                ? Array.from(new Set([...step.tools, tool.id]))
                                : step.tools.filter((id) => id !== tool.id);
                              const next = [...local.steps];
                              next[idx] = { ...next[idx], tools: nextTools };
                              setLocal({ ...local, steps: next });
                            }}
                          />
                          <span>{tool.name}</span>
                        </label>
                      ))}
                    </div>
                  </div>
                  <div className="rwb-action-row">
                    <Button
                      size="sm"
                      disabled={idx === 0}
                      data-step-move={String(idx)}
                      data-direction="-1"
                      onClick={() => moveLocalStep(idx, -1)}
                    >
                      上移
                    </Button>
                    <Button
                      size="sm"
                      disabled={idx === local.steps.length - 1}
                      data-step-move={String(idx)}
                      data-direction="1"
                      onClick={() => moveLocalStep(idx, 1)}
                    >
                      下移
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      data-step-remove={String(idx)}
                      onClick={() => {
                        const nextLocal: CapabilityEditorDraftModel = {
                          ...local,
                          steps: local.steps.filter((_, i) => i !== idx),
                        };
                        setLocal(nextLocal);
                        onEditorAction?.('stepRemove', { index: idx, draft: nextLocal });
                      }}
                    >
                      移除步骤
                    </Button>
                  </div>
                </div>
              ))}
              <p className="sr-only" aria-live="polite" aria-atomic="true">
                {announcement || `当前 ${local.steps.length} 个步骤`}
              </p>
            </section>
          ) : null}

          <label className="rwb-field" htmlFor={`${formId}-instructions`}>
            <span>
              {local.kind === 'workflow'
                ? '补充指令（Workflow 可空，服务端按步骤编译）'
                : '完整 SKILL.md（含 YAML name / description）'}
            </span>
            <textarea
              id={`${formId}-instructions`}
              name="instructions"
              rows={6}
              required={local.kind !== 'workflow'}
              value={local.instructions}
              onChange={(e) => setLocal({ ...local, instructions: e.target.value })}
            />
          </label>

          <div className="rwb-editor-section">
            <div className="rwb-section-head">
              <h3>候选文件（审查后保留原字节）</h3>
              <Button
                size="sm"
                data-package-file-add=""
                onClick={() => {
                  const nextLocal: CapabilityEditorDraftModel = {
                    ...local,
                    files: [...local.files, { path: '', content: '' }],
                  };
                  setLocal(nextLocal);
                  onEditorAction?.('packageFileAdd', { draft: nextLocal });
                }}
              >
                添加文本文件
              </Button>
            </div>
            {local.files.map((file, idx) => (
              <div key={`file-${idx}`} className="rwb-editor-row">
                <label className="rwb-field">
                  <span>包内相对路径</span>
                  <input
                    name={`file-${idx}-path`}
                    required
                    value={file.path}
                    onChange={(e) => {
                      const next = [...local.files];
                      next[idx] = { ...next[idx], path: e.target.value };
                      setLocal({ ...local, files: next });
                    }}
                  />
                </label>
                {typeof file.content === 'string' ? (
                  <label className="rwb-field">
                    <span>文件内容</span>
                    <textarea
                      name={`file-${idx}-content`}
                      rows={4}
                      value={file.content}
                      onChange={(e) => {
                        const next = [...local.files];
                        next[idx] = { ...next[idx], content: e.target.value, reviewed: false };
                        setLocal({ ...local, files: next });
                      }}
                    />
                  </label>
                ) : (
                  <p className="rwb-muted-sm">二进制资源；不渲染、不执行。</p>
                )}
                {/^scripts\/.*\.py$/.test(file.path) ? (
                  <div className="rwb-action-row">
                    <span className="rwb-muted-sm">
                      脚本 SHA256：{file.sha256 || '点击审查后计算当前内容'}
                    </span>
                    <Button
                      size="sm"
                      data-review-script={String(idx)}
                      onClick={() => onEditorAction?.('reviewScript', { index: idx, draft: local })}
                    >
                      {file.reviewed ? '已确认审查此脚本' : '我已阅读，确认审查此脚本'}
                    </Button>
                  </div>
                ) : null}
                <Button
                  variant="ghost"
                  size="sm"
                  data-package-file-remove={String(idx)}
                  onClick={() => {
                    const nextLocal: CapabilityEditorDraftModel = {
                      ...local,
                      files: local.files.filter((_, i) => i !== idx),
                    };
                    setLocal(nextLocal);
                    onEditorAction?.('packageFileRemove', { index: idx, draft: nextLocal });
                  }}
                >
                  移除此文件
                </Button>
              </div>
            ))}
          </div>

          <div className="rwb-action-row">
            <Button type="submit" variant="primary" disabled={busy}>
              {busy ? '保存中…' : '保存草稿'}
            </Button>
          </div>
        </fieldset>
      </form>
    </GlassCard>
  );
}

function DataCatalogSection({
  props,
  embedded,
}: {
  props: SkillsWorkspaceComponentProps;
  embedded?: boolean;
}) {
  const dc = props.dataCatalog;
  if (!dc) return null;
  const dataView = props.filters.dataView === 'sources' ? 'sources' : 'capabilities';

  return (
    <section className="rwb-data-catalog" aria-label="DataHub 来源与能力">
      <GlassSurface className="rwb-data-summary" elevation="base">
        <div className="rwb-summary-metric">
          <strong>{dc.summary.capabilities}</strong>
          <span>数据能力</span>
        </div>
        <div className="rwb-summary-metric">
          <strong>{dc.summary.sources}</strong>
          <span>数据来源</span>
        </div>
        <div className="rwb-summary-metric">
          <strong>{dc.summary.callableSources}</strong>
          <span>当前可调用</span>
        </div>
        <div className="rwb-summary-metric">
          <strong>{dc.summary.needsConfiguration}</strong>
          <span>需要配置</span>
        </div>
        <div className="rwb-summary-metric">
          <strong>{dc.summary.unavailable}</strong>
          <span>检测不可用</span>
        </div>
      </GlassSurface>

      <div className="rwb-data-toolbar">
        <div className="rwb-subnav" role="tablist" aria-label="数据目录视图">
          <button
            type="button"
            role="tab"
            className="rwb-subnav-tab"
            aria-selected={dataView === 'capabilities'}
            data-data-view="capabilities"
            onClick={() => props.onFilterChange?.({ dataView: 'capabilities' })}
          >
            按数据能力
          </button>
          <button
            type="button"
            role="tab"
            className="rwb-subnav-tab"
            aria-selected={dataView === 'sources'}
            data-data-view="sources"
            onClick={() => props.onFilterChange?.({ dataView: 'sources' })}
          >
            按数据来源
          </button>
        </div>

        <div className="capability-workspace-filters">
          <label className="rwb-filter-field">
            <span>数据类型</span>
            <Select
              data-data-category=""
              aria-label="数据类型"
              value={props.filters.category}
              onChange={(e) => props.onFilterChange?.({ category: e.target.value })}
            >
              <option value="">全部类型</option>
              {dc.categories.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </Select>
          </label>
          <label className="rwb-filter-field">
            <span>鉴权</span>
            <Select
              data-data-auth=""
              aria-label="鉴权方式"
              value={props.filters.dataAuth || ''}
              onChange={(e) => props.onFilterChange?.({ dataAuth: e.target.value })}
            >
              <option value="">全部</option>
              <option value="none">无需鉴权</option>
              <option value="api_key">API Key</option>
              <option value="account">账号授权</option>
              <option value="terminal">本机终端</option>
              <option value="local">本地数据</option>
            </Select>
          </label>
          <label className="rwb-filter-field">
            <span>市场</span>
            <Select
              data-data-market=""
              aria-label="市场范围"
              value={props.filters.dataMarket || ''}
              onChange={(e) => props.onFilterChange?.({ dataMarket: e.target.value })}
            >
              <option value="">全部市场</option>
              {dc.markets.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </Select>
          </label>
          <label className="rwb-filter-field">
            <span>状态</span>
            <Select
              data-data-status=""
              aria-label="接入状态"
              value={props.filters.dataStatus || ''}
              onChange={(e) => props.onFilterChange?.({ dataStatus: e.target.value })}
            >
              <option value="">全部状态</option>
              <option value="ready">可调用 / 已接入</option>
              <option value="disabled">未接入</option>
              <option value="blocked_config">待配置</option>
              <option value="healthy">健康</option>
              <option value="unavailable">不可用</option>
            </Select>
          </label>
        </div>
      </div>

      {!embedded ? (
        <StatusBanner tone="warning">
          目录读取不会联网或启动专业终端。“有代码”不等于“已适配”，只有“当前可调用”的来源才能被 DSH 选中。
        </StatusBanner>
      ) : null}

      {props.probe ? (
        <StatusBanner
          tone={
            props.probe.health === 'healthy'
              ? 'success'
              : props.probe.health === 'checking'
                ? 'warning'
                : 'danger'
          }
        >
          {props.probe.sourceId}：{props.probe.healthLabel}
          {props.probe.durationMs != null ? ` · ${props.probe.durationMs}ms` : ''}
          {props.probe.failureCode ? ` · ${props.probe.failureCode}` : ''}
        </StatusBanner>
      ) : null}

      {dataView === 'sources' ? (
        dc.sources.length ? (
          <div className="rwb-skills-grid">
            {dc.sources.map((src: DataCatalogSourceCard) => {
              const feeWarning = src.fee === 'possibly_metered' || src.fee === 'account';
              const tone: Tone = src.callable
                ? 'success'
                : src.health === 'unavailable'
                  ? 'danger'
                  : 'neutral';
              return (
                <GlassCard
                  key={src.id}
                  compact
                  title={src.name}
                  subtitle={`${DATA_LABELS[src.family] || src.family} · ${src.sourceType}`}
                  footer={
                    <div className="rwb-cap-card-footer">
                      <Badge tone={tone} size="sm">
                        {`${DATA_LABELS[src.integrationState] || src.integrationState} · ${
                          DATA_LABELS[src.health] || src.health
                        }`}
                      </Badge>
                      <div className="rwb-action-row">
                        <Button
                          size="sm"
                          data-data-source-detail={src.id}
                          onClick={() => props.onManageEntry?.(src.id)}
                        >
                          查看详情
                        </Button>
                        <Button
                          size="sm"
                          disabled={props.busy || src.health === 'checking'}
                          data-probe-source={src.id}
                          onClick={() => props.onProbeSource?.(src.id)}
                        >
                          {src.health === 'checking'
                            ? '检测中…'
                            : feeWarning
                              ? '检测连接 · 可能计费'
                              : '检测连接'}
                        </Button>
                      </div>
                    </div>
                  }
                >
                  <p className="rwb-cap-desc">{src.description}</p>
                  <div className="rwb-truth-strip" aria-label="来源就绪状态">
                    <Badge tone={src.codeExists ? 'success' : 'neutral'} size="sm">
                      {src.codeExists ? '● 有代码' : '○ 有代码'}
                    </Badge>
                    <Badge tone={src.integrationCompleted ? 'success' : 'neutral'} size="sm">
                      {src.integrationCompleted ? '● 已适配' : '○ 已适配'}
                    </Badge>
                    <Badge tone={src.configured ? 'success' : 'neutral'} size="sm">
                      {src.configured ? '● 已配置' : '○ 已配置'}
                    </Badge>
                    <Badge tone={src.allowed ? 'success' : 'neutral'} size="sm">
                      {src.allowed ? '● 允许' : '○ 允许'}
                    </Badge>
                  </div>
                  <div className="capability-card-meta">
                    <Badge size="sm">{DATA_LABELS[src.authType] || src.authType}</Badge>
                    <Badge size="sm">{src.markets.join('、') || '覆盖未声明'}</Badge>
                  </div>
                </GlassCard>
              );
            })}
          </div>
        ) : (
          <StateView title="没有匹配的数据来源">
            <p>调整视图或筛选；目录不会把未接入来源伪装成可用。</p>
          </StateView>
        )
      ) : dc.capabilities.length ? (
        <div className="rwb-skills-grid">
          {dc.capabilities.map((capItem: DataCatalogCapabilityCard) => {
            const ready = capItem.callableSourceCount > 0;
            return (
              <GlassCard
                key={capItem.id}
                compact
                title={capItem.name}
                subtitle={capItem.category}
                footer={
                  <div className="rwb-cap-card-footer">
                    <Badge tone={ready ? 'success' : 'danger'} size="sm">
                      {ready ? '可通过 DataHub 调用' : '暂无已适配来源'}
                    </Badge>
                    <div className="rwb-action-row">
                      <Button
                        size="sm"
                        data-data-capability-detail={capItem.id}
                        data-cap-preview-trigger={`data:${capItem.id}`}
                        onClick={() =>
                          props.onPreviewEntry?.({
                            id: capItem.id,
                            kind: 'data',
                            name: capItem.name,
                            description: capItem.description,
                            category: capItem.category,
                            source: `${capItem.sourceCount} 个候选来源`,
                            sourceKey: 'builtin',
                            status: ready ? 'callable' : 'unavailable',
                            statusLabel: ready ? '当前可调用' : '暂无可调用来源',
                            available: ready,
                            toolId: capItem.toolId,
                          })
                        }
                      >
                        查看来源矩阵
                      </Button>
                      <Button
                        variant="primary"
                        size="sm"
                        disabled={props.busy || !ready}
                        data-use-data-tool={capItem.toolId}
                        onClick={() =>
                          props.onUseEntry?.({
                            id: capItem.id,
                            kind: 'data',
                            name: capItem.name,
                            description: capItem.description,
                            category: capItem.category,
                            source: `${capItem.sourceCount} 个候选来源`,
                            sourceKey: 'builtin',
                            status: ready ? 'callable' : 'unavailable',
                            statusLabel: ready ? '当前可调用' : '暂无可调用来源',
                            available: ready,
                            toolId: capItem.toolId,
                          })
                        }
                      >
                        放入研究草稿
                      </Button>
                    </div>
                  </div>
                }
              >
                <p className="rwb-cap-desc">{capItem.description}</p>
                <div className="capability-card-meta">
                  <Badge size="sm">{capItem.sourceCount} 个候选来源</Badge>
                  <Badge size="sm">{capItem.callableSourceCount} 个可调用</Badge>
                </div>
              </GlassCard>
            );
          })}
        </div>
      ) : (
        <StateView title="没有匹配的数据能力">
          <p>调整视图或筛选；目录不会把未接入来源伪装成可用。</p>
        </StateView>
      )}
    </section>
  );
}

function MCPMarketSection({ props }: { props: SkillsWorkspaceComponentProps }) {
  const market = props.mcpMarketplace;
  const [searchText, setSearchText] = useState(market?.query || '');
  const [pubSource, setPubSource] = useState(market?.publisher?.source || '');

  useEffect(() => {
    setSearchText(market?.query || '');
  }, [market?.query]);

  useEffect(() => {
    setPubSource(market?.publisher?.source || '');
  }, [market?.publisher?.source]);

  if (!market) {
    return (
      <StateView title="MCP 市场未加载">
        <p>请刷新状态以同步 MCP Registry。</p>
      </StateView>
    );
  }

  return (
    <section className="mcp-marketplace" data-mcp-workbench="" aria-labelledby="mcp-market-title">
      <div className="rwb-section-head">
        <div>
          <span className="eyebrow">MCP REGISTRY + RUNTIME</span>
          <h2 id="mcp-market-title">MCP 市场</h2>
          <p className="rwb-muted-sm">
            浏览只读 Registry 的真实版本记录。安装、健康探测、Runtime 启用和研究授权相互独立。
          </p>
        </div>
        <Button
          data-mcp-sync=""
          disabled={market.loading || market.syncing || !market.selectedRegistryId}
          onClick={() => props.onMCPAction?.('sync')}
        >
          {market.syncing ? '同步中…' : '同步当前目录'}
        </Button>
      </div>

      <form
        className="mcp-market-toolbar"
        data-mcp-search=""
        onSubmit={(e) => {
          e.preventDefault();
          props.onMCPAction?.('search', { query: searchText });
        }}
      >
        <label className="rwb-filter-field" htmlFor="mcp-market-registry">
          <span>Registry</span>
          <Select
            id="mcp-market-registry"
            data-mcp-registry=""
            disabled={market.loading || market.syncing || !market.registries.length}
            value={market.selectedRegistryId}
            onChange={(e) => props.onMCPAction?.('selectRegistry', { registryId: e.target.value })}
          >
            {market.registries.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
                {r.official ? ' · 官方' : ''}
              </option>
            ))}
          </Select>
        </label>
        <label className="rwb-search-box">
          <ShellIcon name="search" />
          <input
            id="mcp-market-search"
            data-mcp-query=""
            type="search"
            value={searchText}
            aria-label="搜索 MCP Server"
            placeholder="搜索 Server 名称或简介"
            onChange={(e) => {
              setSearchText(e.target.value);
              props.onMCPAction?.('queryChange', { query: e.target.value });
            }}
          />
        </label>
        <Button
          type="submit"
          disabled={market.loading || market.syncing || !market.selectedRegistryId}
        >
          搜索
        </Button>
      </form>

      {market.error ? (
        <StatusBanner
          tone="danger"
          actions={
            <Button
              size="sm"
              data-mcp-market-retry=""
              disabled={market.loading}
              onClick={() => props.onMCPAction?.('retry')}
            >
              重新读取
            </Button>
          }
        >
          {market.error}
        </StatusBanner>
      ) : null}

      {market.runtimeAvailable === false ? (
        <StatusBanner tone="warning">
          {market.runtimeError || 'MCP Runtime 当前不可用；仍可浏览 Registry。'}
        </StatusBanner>
      ) : null}

      {market.approvals.length ? (
        <GlassCard
          compact
          title="待处理高风险调用"
          subtitle="参数正文不会在此显示。批准仅适用于这一次、这一个会话和锁定的 schema。"
          className="mcp-approval-queue"
        >
          <div className="rwb-stack-sm">
            {market.approvals.map((apr) => (
              <div key={apr.id} className="rwb-list-row">
                <div>
                  <strong>{apr.toolName}</strong>
                  <p className="rwb-muted-sm">
                    {apr.installationId} · {apr.version}
                  </p>
                </div>
                <div className="rwb-action-row">
                  <Button
                    size="sm"
                    disabled={Boolean(market.approvalBusyId)}
                    data-mcp-approval-deny={apr.id}
                    onClick={() => props.onMCPAction?.('denyApproval', { approvalId: apr.id })}
                  >
                    拒绝
                  </Button>
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={Boolean(market.approvalBusyId)}
                    data-mcp-approval-approve={apr.id}
                    onClick={() => props.onMCPAction?.('approveApproval', { approvalId: apr.id })}
                  >
                    {market.approvalBusyId === apr.id ? '提交中…' : '批准本次调用'}
                  </Button>
                </div>
              </div>
            ))}
          </div>
        </GlassCard>
      ) : null}

      {market.stale ? (
        <StatusBanner tone="warning">
          正在显示离线缓存{market.failureCode ? ` · ${market.failureCode}` : ''}。同步失败不会清空上次成功目录。
        </StatusBanner>
      ) : market.fetchedAt ? (
        <p className="rwb-muted-sm" role="status">
          目录已同步 · {market.fetchedAt}
        </p>
      ) : null}

      {market.loading && !market.items.length ? (
        <StateView variant="loading" title="正在读取 MCP 目录…" />
      ) : market.items.length ? (
        <div className="rwb-skills-grid">
          {market.items.map((item) => (
            <GlassCard
              key={`${item.registryId}:${item.name}:${item.version}`}
              compact
              title={item.title || item.name}
              subtitle={`${item.registryId} · ${item.name} · ${item.version}`}
              actions={
                <Badge tone={item.installable ? 'success' : 'danger'} size="sm">
                  {item.supportLabel}
                </Badge>
              }
              footer={
                <div className="rwb-cap-card-footer">
                  <span className="rwb-muted-sm">
                    {item.isLatest ? '当前版本' : `版本 ${item.version}`}
                    {item.stale ? ' · 离线缓存' : ''}
                  </span>
                  <Button
                    size="sm"
                    disabled={market.loading || market.syncing}
                    data-mcp-server-detail=""
                    data-registry-id={item.registryId}
                    data-server-name={item.name}
                    data-server-version={item.version}
                    onClick={() =>
                      props.onOpenMCPServer?.({
                        registryId: item.registryId,
                        serverName: item.name,
                        serverVersion: item.version,
                      })
                    }
                  >
                    查看详情
                  </Button>
                </div>
              }
            >
              <p className="rwb-cap-desc">{item.description || '未提供说明'}</p>
              <div className="capability-card-meta">
                {item.packageFacts.map((fact, idx) => (
                  <Badge key={`${item.name}-fact-${idx}`} size="sm">
                    {fact}
                  </Badge>
                ))}
              </div>
              <p className="rwb-muted-sm">{item.artifactStatus}</p>
            </GlassCard>
          ))}
        </div>
      ) : (
        <StateView title="没有匹配的 MCP Server">
          <p>
            {market.registries.length
              ? '调整 Registry 或搜索条件；目录不会补充演示内容。'
              : '当前没有可用 Registry；请检查功能开关或连接状态。'}
          </p>
        </StateView>
      )}

      <details className="mcp-publisher-handoff">
        <summary>登记到 Registry（外部 CLI）</summary>
        <div className="rwb-stack-sm">
          <label className="rwb-field" htmlFor="mcp-publisher-json">
            <span>server.json</span>
            <textarea
              id="mcp-publisher-json"
              data-mcp-publisher-source=""
              rows={6}
              spellCheck={false}
              placeholder="粘贴完整 server.json"
              value={pubSource}
              onChange={(e) => setPubSource(e.target.value)}
            />
          </label>
          <div className="rwb-action-row">
            <Button
              disabled={market.publisher?.busy || market.loading}
              data-mcp-publisher-action="validate"
              onClick={() => props.onMCPPublisherAction?.('validate', pubSource)}
            >
              校验 JSON
            </Button>
            <Button
              variant="primary"
              disabled={market.publisher?.busy || market.loading}
              data-mcp-publisher-action="preview"
              onClick={() => props.onMCPPublisherAction?.('preview', pubSource)}
            >
              生成外部命令
            </Button>
          </div>
          {market.publisher?.error ? (
            <StatusBanner tone="danger">{market.publisher.error}</StatusBanner>
          ) : market.publisher?.result ? (
            market.publisher.result.valid === false ? (
              <StatusBanner tone="danger" title="校验未通过">
                <ul>
                  {(market.publisher.result.issues || []).map((iss, idx) => (
                    <li key={`iss-${idx}`}>
                      {iss.path}：{iss.message}
                    </li>
                  ))}
                </ul>
              </StatusBanner>
            ) : (
              <StatusBanner tone="success" title="校验通过">
                {market.publisher.result.sha256 ? (
                  <p>SHA-256：{market.publisher.result.sha256}</p>
                ) : null}
                {market.publisher.result.validateCmd ? (
                  <p>
                    校验命令：<code>{market.publisher.result.validateCmd}</code>
                  </p>
                ) : null}
                {market.publisher.result.publishCmd ? (
                  <p>
                    发布命令：<code>{market.publisher.result.publishCmd}</code>
                  </p>
                ) : null}
              </StatusBanner>
            )
          ) : null}
        </div>
      </details>
    </section>
  );
}

function MCPServerModal({
  dialog,
  onClose,
  onInstallAction,
  onToolPolicySubmit,
}: {
  dialog: MCPServerDialogModel;
  onClose: () => void;
  onInstallAction?: (action: string, payload?: Record<string, unknown>) => void;
  onToolPolicySubmit?: (
    toolName: string,
    payload: { riskTier: string; allowUnattended: boolean },
  ) => void;
}) {
  const [selectedTarget, setSelectedTarget] = useState(dialog.selectedTarget || '');
  const [confirmed, setConfirmed] = useState(false);
  const envRefs = useRef<Record<string, HTMLInputElement | null>>({});

  useEffect(() => {
    setSelectedTarget(dialog.selectedTarget || '');
    setConfirmed(false);
  }, [dialog.registryId, dialog.name, dialog.version, dialog.selectedTarget]);

  const activeTarget = dialog.selectedTarget || selectedTarget;

  return (
    <GlassModal
      open
      size="lg"
      className="capability-preview-dialog mcp-server-dialog"
      title={dialog.title || dialog.name}
      onClose={onClose}
      footer={
        <div className="rwb-action-row">
          <Button data-mcp-detail-close="" onClick={onClose}>
            关闭
          </Button>
          {dialog.targets.length && !dialog.preview && dialog.installStatus !== 'installed' ? (
            <Button
              variant="primary"
              data-mcp-install-preview=""
              disabled={dialog.runtimeAvailable === false || !activeTarget || Boolean(dialog.busy)}
              onClick={() => onInstallAction?.('preview', { target: activeTarget })}
            >
              {dialog.busy === 'preview' ? '解析中…' : '生成完整安装预览'}
            </Button>
          ) : null}
        </div>
      }
    >
      <div className="rwb-stack-sm">
        <div className="rwb-action-row">
          <Badge size="sm">{`${dialog.registryId} · ${dialog.name} · ${dialog.version}`}</Badge>
          <Badge tone={dialog.targets.length ? 'success' : 'danger'} size="sm">
            {dialog.targets.length ? '存在已审查安装目标' : '没有可安装目标'}
          </Badge>
        </div>

        {dialog.stale ? (
          <StatusBanner tone="warning">
            正在显示详情离线缓存{dialog.failureCode ? ` · ${dialog.failureCode}` : ''}。
          </StatusBanner>
        ) : null}

        <p>{dialog.description || '未提供说明'}</p>

        <dl className="rwb-detail-facts">
          <div>
            <dt>版本状态</dt>
            <dd>
              {dialog.status}
              {dialog.isLatest ? ' · 当前版本' : ''}
            </dd>
          </div>
          <div>
            <dt>包与制品</dt>
            <dd>{dialog.packageFacts.join('；') || '未声明'}</dd>
          </div>
          <div>
            <dt>远程传输</dt>
            <dd>{dialog.remoteFacts.join('；') || '未声明'}</dd>
          </div>
          <div>
            <dt>源码仓库</dt>
            <dd>{dialog.repository || '未声明'}</dd>
          </div>
          <div>
            <dt>支持与验证</dt>
            <dd>{dialog.supportReason}</dd>
          </div>
        </dl>

        <ol className="mcp-install-status" aria-label="MCP 生命周期状态">
          <li className={dialog.installStatus === 'installed' ? 'complete' : ''}>
            <span>1</span>
            <div>
              <strong>安装记录</strong>
              <small>
                {dialog.installStatus === 'installed'
                  ? '已安装'
                  : dialog.preview
                    ? '待确认'
                    : '未安装'}
              </small>
            </div>
          </li>
          <li className={dialog.probeStatus === 'ready' ? 'complete' : ''}>
            <span>2</span>
            <div>
              <strong>健康探测</strong>
              <small>
                {dialog.probeStatus === 'ready'
                  ? '已通过'
                  : dialog.probeStatus === 'failed'
                    ? '失败'
                    : '未执行'}
              </small>
            </div>
          </li>
          <li className={dialog.enableStatus === 'enabled' ? 'complete' : ''}>
            <span>3</span>
            <div>
              <strong>运行时启用</strong>
              <small>{dialog.enableStatus === 'enabled' ? '已启用' : '未启用'}</small>
            </div>
          </li>
          <li className={dialog.authorizationStatus === 'authorized' ? 'complete' : ''}>
            <span>4</span>
            <div>
              <strong>研究授权</strong>
              <small>{dialog.authorizationStatus === 'authorized' ? '已授权' : '未授权'}</small>
            </div>
          </li>
        </ol>

        {dialog.error && !dialog.preview ? (
          <StatusBanner tone="danger">{dialog.error}</StatusBanner>
        ) : null}

        {dialog.installStatus !== 'installed' ? (
          <fieldset className="mcp-install-targets">
            <legend>选择一个已审查目标</legend>
            {dialog.targets.length ? (
              dialog.targets.map((target) => (
                <label
                  key={target.value}
                  className={`mcp-install-target${activeTarget === target.value ? ' selected' : ''}`}
                >
                  <input
                    type="radio"
                    name="mcp-install-target"
                    value={target.value}
                    data-mcp-install-target=""
                    checked={activeTarget === target.value}
                    disabled={target.disabled}
                    onChange={() => {
                      setSelectedTarget(target.value);
                      onInstallAction?.('selectTarget', { target: target.value });
                    }}
                  />
                  <span>
                    <strong>{target.title}</strong>
                    <small>{target.subtitle}</small>
                  </span>
                </label>
              ))
            ) : (
              <StatusBanner tone="warning">
                此版本没有客户端可安装的固定本地包或 Streamable HTTP 目标。
              </StatusBanner>
            )}
          </fieldset>
        ) : null}

        {dialog.preview ? (
          <form
            className="mcp-install-confirmation"
            data-mcp-install-form=""
            onSubmit={(e) => {
              e.preventDefault();
              const envValues: Record<string, string> = {};
              for (const envVar of dialog.preview?.environmentVars || []) {
                const input = envRefs.current[envVar.name];
                if (input) {
                  envValues[envVar.name] = input.value;
                  input.value = '';
                }
              }
              onInstallAction?.('confirm', { confirmed, environmentValues: envValues });
            }}
          >
            <h4>核对完整安装摘要</h4>
            <p className="rwb-muted-sm">
              来源：{dialog.preview.source} · 版本：{dialog.preview.version} · SHA-256：
              <code>{dialog.preview.summarySha256}</code>
            </p>
            <section className="rwb-editor-section" aria-label="运行命令参数">
              <strong>运行 argv（逐项原样展示）</strong>
              {dialog.preview.argv.length ? (
                <ul className="rwb-resource-list">
                  {dialog.preview.argv.map((arg, idx) => (
                    <li key={`argv-${idx}`}>
                      <code>{arg}</code>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rwb-muted-sm">远程目标无本地 argv</p>
              )}
            </section>
            <section className="rwb-editor-section" aria-label="安装命令参数">
              <strong>安装 argv（逐项原样展示）</strong>
              {dialog.preview.installArgv.length ? (
                <ul className="rwb-resource-list">
                  {dialog.preview.installArgv.map((arg, idx) => (
                    <li key={`install-argv-${idx}`}>
                      <code>{arg}</code>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rwb-muted-sm">远程目标不执行本地安装命令</p>
              )}
            </section>
            <section className="rwb-editor-section" aria-label="已验证制品">
              <strong>全部已验证制品</strong>
              {dialog.preview.artifacts.length ? (
                <ul className="rwb-resource-list">
                  {dialog.preview.artifacts.map((art, idx) => (
                    <li key={`artifact-${idx}`}>
                      <div>
                        <strong>{art.name || art.filename || '制品'}</strong>
                        <p className="rwb-muted-sm">
                          {art.version ? `v${art.version} · ` : ''}
                          {art.sizeLabel || '大小未知'}
                        </p>
                      </div>
                      <code>{art.sha256 || art.integrity || '未声明哈希'}</code>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rwb-muted-sm">无外部制品记录</p>
              )}
            </section>
            {dialog.preview.environmentVars.map((envVar) => (
              <label key={envVar.name} className="rwb-field">
                <span>
                  {envVar.name}
                  {envVar.isSecret ? '（秘密）' : ''}
                </span>
                <input
                  ref={(el) => {
                    envRefs.current[envVar.name] = el;
                  }}
                  type={envVar.isSecret ? 'password' : 'text'}
                  name={envVar.name}
                  data-mcp-env-value=""
                  data-mcp-env-name={envVar.name}
                  autoComplete="off"
                  spellCheck={false}
                  required
                />
              </label>
            ))}
            <label className="rwb-check-label">
              <input
                type="checkbox"
                data-mcp-install-confirm=""
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
              />
              <span>我已核对完整命令、固定版本、来源、全部哈希和环境变量名称，并确认安装。</span>
            </label>
            <div className="rwb-action-row">
              <Button
                data-mcp-install-reset=""
                disabled={Boolean(dialog.busy)}
                onClick={() => onInstallAction?.('reset')}
              >
                返回重选
              </Button>
              <Button
                type="submit"
                variant="primary"
                data-mcp-install-confirm-action=""
                disabled={Boolean(dialog.busy)}
              >
                {dialog.busy === 'install' ? '安装中…' : '确认并安装'}
              </Button>
            </div>
          </form>
        ) : null}

        {dialog.installStatus === 'installed' ? (
          <div className="mcp-installed-actions">
            <StatusBanner tone="success">
              安装记录已保存。不会自动探测、启用或授予研究权限。
            </StatusBanner>
            <div className="rwb-action-row">
              <Button
                data-mcp-install-probe={dialog.installationId}
                disabled={Boolean(dialog.busy)}
                onClick={() => onInstallAction?.('probe')}
              >
                {dialog.busy === 'probe' ? '探测中…' : '运行健康探测'}
              </Button>
              {dialog.enableStatus === 'enabled' ? (
                <Button
                  data-mcp-install-disable={dialog.installationId}
                  disabled={Boolean(dialog.busy)}
                  onClick={() => onInstallAction?.('disable')}
                >
                  {dialog.busy === 'disable' ? '停用中…' : '停用 Runtime'}
                </Button>
              ) : (
                <Button
                  variant="primary"
                  data-mcp-install-enable={dialog.installationId}
                  disabled={Boolean(dialog.busy) || dialog.probeStatus !== 'ready'}
                  onClick={() => onInstallAction?.('enable')}
                >
                  {dialog.busy === 'enable' ? '启用中…' : '启用 Runtime'}
                </Button>
              )}
              {(dialog as MCPServerDialogModel & { isRemote?: boolean; installType?: string; oauthSupported?: boolean }).isRemote ||
              (dialog as MCPServerDialogModel & { installType?: string }).installType === 'remote' ||
              (dialog as MCPServerDialogModel & { oauthSupported?: boolean }).oauthSupported ||
              dialog.preview?.targetKind === 'remote' ||
              (dialog.targets || []).some(
                (t) => t.kind === 'remote' && (!dialog.selectedTarget || dialog.selectedTarget === t.value),
              ) ? (
                <Button
                  data-mcp-oauth-start={dialog.installationId}
                  disabled={Boolean(dialog.busy)}
                  onClick={() => onInstallAction?.('oauth')}
                >
                  {dialog.busy === 'oauth' ? '准备授权…' : '连接 OAuth'}
                </Button>
              ) : null}
              <Button
                variant="danger"
                data-mcp-install-remove={dialog.installationId}
                disabled={Boolean(dialog.busy) || dialog.enableStatus === 'enabled'}
                onClick={() => onInstallAction?.('remove')}
              >
                移除安装
              </Button>
            </div>
            {(dialog.tools || []).map((tool) => (
              <form
                key={tool.name}
                className="mcp-tool-policy"
                data-mcp-tool-policy={tool.name}
                onSubmit={(e) => {
                  e.preventDefault();
                  const data = new FormData(e.currentTarget);
                  onToolPolicySubmit?.(tool.name, {
                    riskTier: String(data.get('risk_tier') || 'external_write_high_risk'),
                    allowUnattended: data.get('allow_unattended') === 'on',
                  });
                }}
              >
                <div className="rwb-section-head">
                  <strong>{tool.name}</strong>
                  <code className="rwb-mono-sm">{tool.schemaSha256 || '未锁定'}</code>
                </div>
                <div className="rwb-action-row">
                  <Select name="risk_tier" defaultValue={tool.riskTier} data-mcp-risk-select="">
                    <option value="read_only">只读</option>
                    <option value="private_data">私有数据</option>
                    <option value="external_write_high_risk">外部写入 / 高风险</option>
                  </Select>
                  <label className="rwb-check-label">
                    <input
                      type="checkbox"
                      name="allow_unattended"
                      defaultChecked={tool.allowUnattended}
                    />
                    <span>允许无人值守只读调用</span>
                  </label>
                  <Button type="submit" size="sm" disabled={Boolean(dialog.busy)}>
                    保存分级
                  </Button>
                  <Button
                    size="sm"
                    data-mcp-authorize-tool={tool.name}
                    disabled={
                      Boolean(dialog.busy) ||
                      !dialog.canAuthorizeSession ||
                      tool.authorized === true
                    }
                    onClick={() => onInstallAction?.('authorizeTool', { toolName: tool.name })}
                  >
                    {tool.authorized ? '当前会话已授权' : '授权当前研究会话'}
                  </Button>
                </div>
              </form>
            ))}
          </div>
        ) : null}
      </div>
    </GlassModal>
  );
}

function PlansSection({ props }: { props: SkillsWorkspaceComponentProps }) {
  const plans = props.automations || [];
  const runs = props.automationRuns || [];
  const legacyItems = (props.reportWorkflows || []).filter((item) => item.nextRunAt);
  const channels = props.deliveryChannels || [];
  const targets = props.automationTargets || [];
  const [channelKind, setChannelKind] = useState('webhook');

  return (
    <div className="rwb-plans-stack">
      <div className="rwb-section-head">
        <div>
          <span className="eyebrow">AUTOMATIONS</span>
          <h2>定时任务</h2>
          <p className="rwb-muted-sm">
            通用 Automation 聚合锁定版本、最近运行、下一次执行和独立交付状态。
          </p>
        </div>
        <Button
          variant="primary"
          data-create-automation=""
          disabled={props.busy}
          onClick={() => props.onOpenAutomationForm?.(true)}
        >
          新建计划
        </Button>
      </div>

      <StatusBanner
        tone="info"
        title="Hot 周期简报"
        actions={
          <a className="rwb-button" href={sanitizeHref('#/intel/hot?view=plans')}>
            管理频道周期简报
          </a>
        }
      >
        由 Hot 的 PostgreSQL 队列管理计划与运行，保存后另行启用。
      </StatusBanner>

      {props.automationFormOpen ? (
        <GlassCard
          title="新建 Automation"
          subtitle="创建时锁定当前版本与内容哈希；保存后默认停用。"
          actions={
            <Button
              variant="ghost"
              size="sm"
              data-close-automation-form=""
              onClick={() => props.onOpenAutomationForm?.(false)}
            >
              ×
            </Button>
          }
        >
          <form
            className="automation-form"
            data-automation-form=""
            onSubmit={(e) => {
              e.preventDefault();
              const fd = new FormData(e.currentTarget);
              props.onSaveAutomation?.({
                name: String(fd.get('name') || ''),
                target: String(fd.get('target') || ''),
                schedule_kind: String(fd.get('schedule_kind') || 'daily'),
                timezone: String(fd.get('timezone') || 'Asia/Shanghai'),
                time: String(fd.get('time') || '09:00'),
                weekday: Number(fd.get('weekday') || 0),
                day: Number(fd.get('day') || 1),
                once_at: String(fd.get('once_at') || ''),
                channel_ids: fd.getAll('channel_id').map(String),
                include_attachments: fd.get('include_attachments') === 'on',
                input_template: String(fd.get('input_template') || ''),
              });
            }}
          >
            <div className="rwb-editor-grid">
              <label className="rwb-field">
                <span>任务名称</span>
                <input name="name" required maxLength={160} />
              </label>
              <label className="rwb-field">
                <span>锁定能力</span>
                <Select name="target" required>
                  {targets.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </Select>
              </label>
              <label className="rwb-field">
                <span>日程</span>
                <Select name="schedule_kind" defaultValue="daily">
                  <option value="daily">每日</option>
                  <option value="weekly">每周</option>
                  <option value="monthly">每月</option>
                  <option value="once">仅一次</option>
                </Select>
              </label>
              <label className="rwb-field">
                <span>IANA 时区</span>
                <input name="timezone" defaultValue="Asia/Shanghai" required />
              </label>
              <label className="rwb-field">
                <span>时间</span>
                <input name="time" type="time" defaultValue="09:00" required />
              </label>
              <label className="rwb-field">
                <span>周几（0=周一）</span>
                <input name="weekday" type="number" min={0} max={6} defaultValue={0} />
              </label>
              <label className="rwb-field">
                <span>每月日期</span>
                <input name="day" type="number" min={1} max={31} defaultValue={1} />
              </label>
              <label className="rwb-field">
                <span>一次执行时间</span>
                <input name="once_at" type="text" placeholder="2026-09-12T09:00:00+08:00" />
              </label>
              <label className="rwb-field">
                <span>交付渠道（可多选）</span>
                <select name="channel_id" multiple className="rwb-select">
                  {channels
                    .filter((c) => c.enabled)
                    .map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name} · {c.kind}
                      </option>
                    ))}
                </select>
              </label>
            </div>
            <label className="rwb-check-label">
              <input type="checkbox" name="include_attachments" />
              <span>显式附带研究文件引用</span>
            </label>
            <label className="rwb-field">
              <span>输入模板</span>
              <textarea
                name="input_template"
                required
                maxLength={100000}
                rows={3}
                placeholder="描述每次执行时固定使用的研究目标与边界"
              />
            </label>
            <div className="rwb-action-row">
              <Button data-close-automation-form="" onClick={() => props.onOpenAutomationForm?.(false)}>
                取消
              </Button>
              <Button
                type="submit"
                variant="primary"
                disabled={props.busy || !targets.length}
              >
                {props.busy ? '保存中…' : '保存计划'}
              </Button>
            </div>
          </form>
        </GlassCard>
      ) : null}

      <details className="delivery-channel-panel">
        <summary>配置外发渠道</summary>
        <div className="rwb-stack-sm">
          <p className="rwb-muted-sm">
            地址、密码、签名秘密和收件人只写入系统凭据库，不写入任务索引或日志。
          </p>
          <form
            data-delivery-channel-form=""
            onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget;
              const fd = new FormData(form);
              const payload: Record<string, string> = {};
              for (const [k, v] of fd.entries()) payload[k] = String(v);
              form.querySelectorAll<HTMLInputElement>('input[type="password"]').forEach((el) => {
                el.value = '';
              });
              props.onSaveDeliveryChannel?.(payload);
            }}
          >
            <div className="rwb-editor-grid">
              <label className="rwb-field">
                <span>名称</span>
                <input name="name" required maxLength={160} />
              </label>
              <label className="rwb-field">
                <span>类型</span>
                <Select
                  name="kind"
                  value={channelKind}
                  onChange={(e) => setChannelKind(e.target.value)}
                >
                  <option value="webhook">签名 Webhook</option>
                  <option value="smtp">SMTP</option>
                  <option value="feishu">飞书</option>
                  <option value="wecom">企业微信</option>
                  <option value="dingtalk">钉钉</option>
                </Select>
              </label>
              {channelKind === 'smtp' ? (
                <>
                  <label className="rwb-field">
                    <span>SMTP Host</span>
                    <input name="smtp_host" placeholder="smtp.example.com" />
                  </label>
                  <label className="rwb-field">
                    <span>SMTP Port</span>
                    <input name="smtp_port" type="number" min={1} max={65535} defaultValue="587" />
                  </label>
                  <label className="rwb-field">
                    <span>SMTP 用户名</span>
                    <input name="smtp_username" />
                  </label>
                  <label className="rwb-field">
                    <span>发件人</span>
                    <input name="sender" type="email" />
                  </label>
                  <label className="rwb-field">
                    <span>收件人（逗号分隔）</span>
                    <input name="recipients" placeholder="a@example.com, b@example.com" />
                  </label>
                </>
              ) : (
                <label className="rwb-field">
                  <span>Webhook 地址</span>
                  <input name="endpoint" type="url" placeholder="https://..." />
                </label>
              )}
              <label className="rwb-field">
                <span>密码 / 签名秘密</span>
                <input name="secret" type="password" autoComplete="new-password" />
              </label>
            </div>
            <div className="rwb-action-row">
              <Button type="submit" disabled={props.busy}>
                保存渠道
              </Button>
            </div>
          </form>
          {channels.length ? (
            <div className="rwb-stack-sm">
              {channels.map((ch) => (
                <div key={ch.id} className="rwb-list-row">
                  <span>
                    <strong>{ch.name}</strong> · {ch.kind}
                  </span>
                  <Badge tone={ch.enabled ? 'success' : 'neutral'} size="sm">
                    {ch.enabled ? '已启用' : '已停用'}
                  </Badge>
                </div>
              ))}
            </div>
          ) : null}
        </div>
      </details>

      <GlassCard title="通用 Automation" subtitle="研究失败只允许手动重试；外发失败不会改变研究结果。">
        {plans.length ? (
          <div className="rwb-skills-grid">
            {plans.map((plan) => (
              <GlassCard
                key={plan.id}
                compact
                title={plan.name}
                subtitle={`${plan.targetKind} · ${plan.targetId}`}
                actions={
                  <Badge tone={plan.enabled ? 'success' : 'neutral'} size="sm">
                    {plan.enabled ? '已启用' : '已停用'}
                  </Badge>
                }
                footer={
                  <div className="rwb-action-row">
                    <Button
                      size="sm"
                      disabled={props.busy}
                      data-run-automation={plan.id}
                      onClick={() => props.onAutomationAction?.(plan.id, 'run')}
                    >
                      立即运行
                    </Button>
                    <Button
                      size="sm"
                      disabled={props.busy}
                      data-enable-automation={plan.enabled ? undefined : plan.id}
                      data-disable-automation={plan.enabled ? plan.id : undefined}
                      onClick={() =>
                        props.onAutomationAction?.(plan.id, plan.enabled ? 'disable' : 'enable')
                      }
                    >
                      {plan.enabled ? '停用' : '启用'}
                    </Button>
                    <Button
                      variant="danger"
                      size="sm"
                      disabled={props.busy}
                      data-delete-automation={plan.id}
                      onClick={() => props.onAutomationAction?.(plan.id, 'delete')}
                    >
                      移除
                    </Button>
                  </div>
                }
              >
                <dl className="rwb-detail-facts">
                  <div>
                    <dt>锁定版本</dt>
                    <dd>{plan.targetVersion ? `v${String(plan.targetVersion)}` : '—'}</dd>
                  </div>
                  <div>
                    <dt>下次执行</dt>
                    <dd>{plan.nextRunAt || '未安排'}</dd>
                  </div>
                  <div>
                    <dt>最近运行</dt>
                    <dd>{plan.researchStatusLabel || '尚未运行'}</dd>
                  </div>
                  <div>
                    <dt>交付状态</dt>
                    <dd>{plan.deliveryStatus || '尚未交付'}</dd>
                  </div>
                </dl>
              </GlassCard>
            ))}
          </div>
        ) : (
          <StateView title="暂无通用 Automation">
            <p>从已发布的 Skill、Workflow 或报告 Workflow 创建版本锁定的运行计划。</p>
          </StateView>
        )}
      </GlassCard>

      <GlassCard title="最近运行记录" subtitle="研究状态与交付状态分别记录；失败研究仅支持显式手动重试。">
        {runs.length ? (
          <div className="rwb-stack-sm">
            {runs.map((run) => (
              <div key={run.id} className="rwb-list-row">
                <div>
                  <strong>{run.id}</strong>
                  <p className="rwb-muted-sm">
                    {run.researchStatusLabel} · 交付 {run.deliveryStatus || '未请求'} ·{' '}
                    {run.scheduledAt || '未安排'}
                  </p>
                </div>
                {run.retryable ? (
                  <Button
                    size="sm"
                    disabled={props.busy}
                    data-retry-automation-run={run.id}
                    onClick={() => props.onAutomationAction?.(run.id, 'retry-run')}
                  >
                    手动重试
                  </Button>
                ) : null}
              </div>
            ))}
          </div>
        ) : (
          <p className="rwb-muted-sm">暂无运行记录。</p>
        )}
      </GlassCard>

      <GlassCard title="旧报告日程" subtitle="迁移前旧接口持续可用；仅在对应 Automation 保存成功后停用旧日程。">
        {legacyItems.length ? (
          <div className="rwb-stack-sm">
            {legacyItems.map((item) => (
              <div key={item.id} className="rwb-list-row">
                <div>
                  <strong>{item.name}</strong>
                  <p className="rwb-muted-sm">
                    v{item.currentVersion ?? '—'} · 下次 {item.nextRunAt}
                  </p>
                </div>
                <div className="rwb-action-row">
                  <a
                    className="rwb-button"
                    data-report-workflow-detail={item.id}
                    href={sanitizeHref(`#/reports/${encodeURIComponent(item.id)}`)}
                  >
                    查看
                  </a>
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={props.busy}
                    data-migrate-report-schedule={item.id}
                    onClick={() => props.onAutomationAction?.(item.id, 'migrate-legacy')}
                  >
                    迁移
                  </Button>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="rwb-muted-sm">没有待迁移的旧报告日程。</p>
        )}
      </GlassCard>
    </div>
  );
}

export function SkillsWorkspace(props: SkillsWorkspaceComponentProps) {
  const baseKind = primaryKind(props.kind);
  const subviews = SUBVIEWS[baseKind] || [];
  const kindTabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const pluginHostRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [creationGoal, setCreationGoal] = useState(props.creationDraft?.goal || '');
  const [copyName, setCopyName] = useState(props.copyDraft?.name || '');
  const [copySlug, setCopySlug] = useState(props.copyDraft?.slug || '');
  const [selectedInstituteGroup, setSelectedInstituteGroup] = useState<string>('all');

  useEffect(() => {
    setCreationGoal(props.creationDraft?.goal || '');
  }, [props.creationDraft?.goal]);

  useEffect(() => {
    setCopyName(props.copyDraft?.name || '');
    setCopySlug(props.copyDraft?.slug || '');
  }, [props.copyDraft?.name, props.copyDraft?.slug]);

  const isPluginView = baseKind === 'plugin' && !props.formMode;
  useEffect(() => {
    if (!isPluginView) {
      props.onMountPluginHost?.(null);
      return;
    }
    props.onMountPluginHost?.(pluginHostRef.current);
    return () => props.onMountPluginHost?.(null);
  }, [isPluginView, props.onMountPluginHost]);

  const handleKindTabKeyDown = (event: React.KeyboardEvent, idx: number) => {
    let nextIdx = -1;
    if (event.key === 'ArrowRight') nextIdx = (idx + 1) % KIND_TABS.length;
    else if (event.key === 'ArrowLeft') nextIdx = (idx - 1 + KIND_TABS.length) % KIND_TABS.length;
    else if (event.key === 'Home') nextIdx = 0;
    else if (event.key === 'End') nextIdx = KIND_TABS.length - 1;
    if (nextIdx < 0) return;
    event.preventDefault();
    const targetKind = KIND_TABS[nextIdx].id;
    kindTabRefs.current[nextIdx]?.focus();
    props.onKindChange?.(targetKind);
  };

  if (props.formMode === 'editor' && props.editorDraft) {
    return (
      <div className="rwb-skills-workspace" data-rwb-react-skills="true">
        <CapabilityEditorForm
          draft={props.editorDraft}
          items={props.entries}
          tools={props.tools || []}
          busy={props.busy}
          onSave={props.onSaveEditorDraft}
          onCancel={props.onCancelForm}
          onEditorAction={props.onEditorAction}
        />
      </div>
    );
  }

  if (props.formMode === 'conversation' && props.creationDraft) {
    return (
      <div className="rwb-skills-workspace" data-rwb-react-skills="true">
        <GlassCard
          title={`对话创建 ${props.creationDraft.kind === 'workflow' ? 'Workflow' : 'Skill'}`}
          subtitle="先创建专用会话并放入未发送的制作草稿。你确认发送后才开始调用模型，产物还须导入、检查和发布。"
        >
          <form
            id="cap-creation-form"
            className="rwb-stack-sm"
            onSubmit={(e) => {
              e.preventDefault();
              props.onSubmitCreation?.(creationGoal);
            }}
          >
            <label className="rwb-field" htmlFor="cap-goal">
              <span>描述目标、输入和希望的交付</span>
              <textarea
                id="cap-goal"
                name="goal"
                rows={4}
                required
                value={creationGoal}
                onChange={(e) => setCreationGoal(e.target.value)}
              />
            </label>
            <div className="rwb-action-row">
              <Button type="submit" variant="primary" disabled={props.busy}>
                创建会话并准备草稿
              </Button>
              <Button data-cap-cancel-edit="" disabled={props.busy} onClick={props.onCancelForm}>
                取消
              </Button>
            </div>
          </form>
        </GlassCard>
      </div>
    );
  }

  if (props.formMode === 'copy' && props.copyDraft) {
    return (
      <div className="rwb-skills-workspace" data-rwb-react-skills="true">
        <GlassCard
          title={`复制 ${props.copyDraft.sourceName}`}
          subtitle="原包与内置版本保持不变；脚本在副本发布前需重新审查。"
        >
          <form
            id="cap-copy-form"
            className="rwb-stack-sm"
            onSubmit={(e) => {
              e.preventDefault();
              props.onSubmitCopy?.({ name: copyName, slug: copySlug });
            }}
          >
            <label className="rwb-field">
              <span>副本中文名称</span>
              <input
                name="copy-name"
                required
                value={copyName}
                onChange={(e) => setCopyName(e.target.value)}
              />
            </label>
            <label className="rwb-field">
              <span>副本技术名称 slug</span>
              <input
                name="copy-slug"
                required
                value={copySlug}
                onChange={(e) => setCopySlug(e.target.value)}
              />
            </label>
            <div className="rwb-action-row">
              <Button type="submit" variant="primary" disabled={props.busy}>
                创建副本草稿
              </Button>
              <Button data-cap-cancel-edit="" disabled={props.busy} onClick={props.onCancelForm}>
                取消
              </Button>
            </div>
          </form>
        </GlassCard>
      </div>
    );
  }

  if (props.formMode === 'manage' && props.manageDetail) {
    const md = props.manageDetail;
    const rawWrap = (md.raw || {}) as Record<string, unknown>;
    const rawDetail = ((md.kind === 'capability' ? rawWrap.detail : null) || rawWrap) as Record<string, unknown>;
    const metadata = (rawDetail.metadata || {}) as Record<string, unknown>;
    const draft = (rawDetail.draft || {}) as Record<string, unknown>;
    const checks = rawDetail.checks as
      | {
          valid?: boolean;
          status?: string;
          issues?: Array<{ code?: string; message?: string; path?: string }>;
          bindings?: Array<{ id?: string; version?: number; native_name?: string }>;
        }
      | undefined;
    const readiness = rawDetail.readiness as
      | {
          status?: string;
          missing?: Array<{ code?: string; capability?: string }>;
          omitted_sections?: string[];
        }
      | undefined;
    const reportCfg = (metadata.report_workflow || null) as Record<string, unknown> | null;
    const canEdit = md.kind === 'capability' && !rawDetail.builtin && rawDetail.kind !== 'method';
    const hasVersion = Boolean(rawDetail.version);
    const enabled = Boolean(rawDetail.enabled);
    const checksValid = Boolean(checks?.valid);
    const selectable =
      md.kind === 'capability'
        ? rawWrap.selectable !== undefined
          ? Boolean(rawWrap.selectable)
          : Boolean(rawDetail.enabled && rawDetail.version)
        : false;
    const eligibilityReason = typeof rawWrap.eligibilityReason === 'string' ? rawWrap.eligibilityReason : '';
    const versions = Array.isArray(rawWrap.versions)
      ? (rawWrap.versions as Array<{ version: number; current?: boolean }>)
      : [];
    const versionDetail = (rawWrap.versionDetail || null) as Record<string, unknown> | null;
    const runningSessionWarning = Boolean(rawWrap.running);
    const matchedEntry = props.entries.find((item) => item.id === md.id) || null;
    const capabilityInputs = Array.isArray(metadata.inputs)
      ? (metadata.inputs as Array<{ label?: string; name?: string; type?: string; required?: boolean }>)
      : [];
    const requiredTools = Array.isArray(metadata.required_tools)
      ? (metadata.required_tools as string[])
      : [];
    const workflowSteps = Array.isArray(rawDetail.steps)
      ? (rawDetail.steps as Array<{
          type?: string;
          title?: string;
          instruction?: string;
          skill_id?: string;
          tools?: string[];
        }>)
      : [];
    const draftFiles = Array.isArray(draft.files)
      ? (draft.files as Array<{ path?: string; size?: number; sha256?: string; content?: string }>)
      : [];

    const buildCapabilityExportHref = (capId: string, version: number): string | null => {
      if (!/^[a-z0-9-]{1,100}$/.test(capId) || !Number.isInteger(version) || version <= 0) {
        return null;
      }
      const url = sanitizeHref(`/api/research/capabilities/${capId}/versions/${version}/export`);
      return url && url !== '#' ? url : null;
    };

    const readinessLabelMap: Record<string, string> = {
      available: '声明范围可用',
      limited: '有限可用',
      unavailable: '不可用',
      unverified: '尚未验证',
    };
    const readinessMissingMap: Record<string, string> = {
      data_probe_required: '需完成最小数据探测',
      data_semantics_not_equivalent: '数据口径不等价',
      data_semantics_unverified: '数据口径未验证',
      data_contract_missing: '数据依赖声明待补齐',
      data_dependency_unavailable: '所需数据源当前不可用',
      model_tool_capability_unverified: '模型工具能力未验证',
      capability_disabled: '能力尚未启用',
    };
    const dataLabels: Record<string, string> = {
      ready: '已接入',
      blocked_config: '待配置',
      blocked_dependency: '缺少依赖',
      disabled: '未接入',
      error: '接入异常',
      untested: '未检测',
      checking: '检测中',
      healthy: '健康',
      degraded: '降级',
      unavailable: '不可用',
      none: '无需鉴权',
      api_key: 'API Key',
      account: '账号授权',
      terminal: '本机终端',
      local: '本地数据',
    };

    return (
      <div className="rwb-skills-workspace" data-rwb-react-skills="true">
        <GlassCard
          className="capability-detail"
          title={md.title}
          subtitle={md.subtitle}
          actions={
            <Button data-cap-close="" disabled={props.busy} onClick={props.onCancelForm}>
              关闭详情
            </Button>
          }
        >
          <div className="rwb-stack-sm">
            {md.description ? <p>{md.description}</p> : null}

            {md.kind === 'capability' ? (
              <>
                <details className="rwb-editor-section">
                  <summary>能力信息与依赖</summary>
                  <dl className="rwb-detail-facts">
                    <div>
                      <dt>技术 ID / 原生名称</dt>
                      <dd className="rwb-mono-sm">
                        {String(rawDetail.id || md.id)} / {String(rawDetail.native_name || '尚未发布')}
                      </dd>
                    </div>
                    <div>
                      <dt>分类 / 来源</dt>
                      <dd>
                        {String(rawDetail.category || '未分类')} / {String(rawDetail.source || '未知')}
                      </dd>
                    </div>
                    <div>
                      <dt>适用场景</dt>
                      <dd>
                        {Array.isArray(metadata.scenarios) && metadata.scenarios.length
                          ? metadata.scenarios.join('、')
                          : '未声明'}
                      </dd>
                    </div>
                    <div>
                      <dt>默认输出（显式格式优先）</dt>
                      <dd>
                        {Array.isArray(metadata.default_formats) && metadata.default_formats.length
                          ? metadata.default_formats.join('、')
                          : '无需文件'}
                      </dd>
                    </div>
                    <div>
                      <dt>所需工具（不授予权限）</dt>
                      <dd>
                        {requiredTools.length ? (
                          <div className="rwb-action-row">
                            {requiredTools.map((toolId) => (
                              <Button
                                key={`detail-req-tool-${toolId}`}
                                size="sm"
                                data-tool-detail={toolId}
                                onClick={() => props.onManageEntry?.(toolId)}
                              >
                                {toolId}
                              </Button>
                            ))}
                          </div>
                        ) : (
                          '无'
                        )}
                      </dd>
                    </div>
                    <div>
                      <dt>依赖（不自动安装）</dt>
                      <dd>
                        {Array.isArray(metadata.dependencies) && metadata.dependencies.length
                          ? metadata.dependencies.join('、')
                          : '无额外依赖'}
                      </dd>
                    </div>
                  </dl>
                </details>

                <section className="rwb-editor-section">
                  <h3>输入与文件要求</h3>
                  {capabilityInputs.length ? (
                    <ul className="rwb-resource-list">
                      {capabilityInputs.map((input, idx) => (
                        <li key={`cap-input-item-${idx}`}>
                          <span>
                            {input.label || input.name || '参数'} · {input.name || '—'} ·{' '}
                            {input.type || 'text'}
                          </span>
                          <Badge size="sm">{input.required ? '必填' : '可选'}</Badge>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="rwb-muted-sm">无显式输入要求</p>
                  )}
                </section>

                {eligibilityReason ? (
                  <StatusBanner tone={selectable ? 'info' : 'warning'}>{eligibilityReason}</StatusBanner>
                ) : null}

                <div className="rwb-action-row">
                  <Button
                    disabled={props.busy || !selectable}
                    data-use-skill={rawDetail.kind !== 'method' ? md.id : undefined}
                    data-use-method={rawDetail.kind === 'method' ? md.id : undefined}
                    onClick={() => {
                      const entry: CapabilityWorkspaceEntry = matchedEntry || {
                        id: md.id,
                        kind: (rawDetail.kind === 'workflow'
                          ? 'workflow'
                          : rawDetail.kind === 'method'
                            ? 'method'
                            : 'skill') as SkillsKindFilter,
                        name: md.title,
                        description: md.description || '',
                        category: String(rawDetail.category || ''),
                        source: String(rawDetail.source || ''),
                        sourceKey: rawDetail.builtin ? 'builtin' : 'mine',
                        status: String(rawDetail.status || ''),
                        statusLabel: String(rawWrap.statusLabel || ''),
                        available: selectable,
                      };
                      props.onUseEntry?.(entry);
                    }}
                  >
                    放入研究草稿
                  </Button>
                  <Button
                    data-cap-copy=""
                    disabled={props.busy}
                    onClick={() => props.onCapabilityAction?.(md.id, 'copy')}
                  >
                    复制为我的能力
                  </Button>
                  {canEdit ? (
                    <>
                      <Button
                        data-cap-edit=""
                        disabled={props.busy}
                        onClick={() => props.onCapabilityAction?.(md.id, 'edit')}
                      >
                        编辑草稿
                      </Button>
                      <Button
                        data-cap-action="check"
                        disabled={props.busy}
                        onClick={() => props.onCapabilityAction?.(md.id, 'check')}
                      >
                        检查草稿
                      </Button>
                      <Button
                        variant="primary"
                        data-cap-action="publish"
                        disabled={props.busy || !checksValid}
                        onClick={() => props.onCapabilityAction?.(md.id, 'publish')}
                      >
                        发布新版本
                      </Button>
                    </>
                  ) : null}
                  {hasVersion ? (
                    <Button
                      variant={enabled ? 'danger' : 'secondary'}
                      data-cap-action={enabled ? 'disable' : 'enable'}
                      disabled={props.busy}
                      onClick={() =>
                        props.onCapabilityAction?.(md.id, enabled ? 'disable' : 'enable')
                      }
                    >
                      {enabled ? '停用' : '启用'}
                    </Button>
                  ) : null}
                  <Button
                    data-cap-versions=""
                    disabled={props.busy}
                    onClick={() => props.onCapabilityVersionAction?.(md.id, 'versions')}
                  >
                    查看版本
                  </Button>
                </div>

                {runningSessionWarning ? (
                  <StatusBanner tone="warning">
                    会话列表显示有活动回合，可能尚未刷新；可保存草稿，发布等操作由后端确认全局活动状态。
                  </StatusBanner>
                ) : null}

                <section className="cap-readiness rwb-editor-section" aria-label="数据准入范围">
                  <h3>
                    数据准入：{readiness ? readinessLabelMap[String(readiness.status || '')] || '尚未验证' : '尚未验证'}
                  </h3>
                  <p className="rwb-muted-sm">
                    该范围独立于模型凭据、服务健康和真实推理；提交与每次调用仍由后端重检。
                  </p>
                  {Array.isArray(readiness?.missing)
                    ? readiness.missing.map((item, idx) => (
                        <StatusBanner key={`readiness-miss-${idx}`} tone="warning">
                          {readinessMissingMap[String(item.code || '')] || '条件尚未满足'}
                          {item.capability ? ` · ${item.capability}` : ''}
                        </StatusBanner>
                      ))
                    : null}
                  {Array.isArray(readiness?.omitted_sections) && readiness.omitted_sections.length ? (
                    <p className="rwb-muted-sm">本次省略：{readiness.omitted_sections.join('、')}</p>
                  ) : null}
                </section>

                <section className="cap-checks rwb-editor-section" aria-label="导入与发布检查">
                  <h3>
                    {checks
                      ? `${checks.valid ? '静态检查通过' : '检查未通过'} · ${String(checks.status || '')}`
                      : '尚无检查结果。保存后执行检查。'}
                  </h3>
                  <p className="rwb-muted-sm">
                    检查不执行代码，不证明脚本或资料绝对安全。脚本需逐项人工审查，不会自动安装依赖。
                  </p>
                  {Array.isArray(checks?.issues)
                    ? checks.issues.map((issue, idx) => (
                        <StatusBanner key={`check-issue-${idx}`} tone="danger">
                          <strong>{issue.code}</strong> {issue.message}
                          {issue.path ? ` · ${issue.path}` : ''}
                        </StatusBanner>
                      ))
                    : null}
                </section>

                {reportCfg ? (
                  <section className="report-workflow-detail rwb-editor-section" aria-label="报告 Workflow 管理">
                    <div className="rwb-section-head">
                      <div>
                        <span className="eyebrow">报告 Workflow</span>
                        <h3>模板、底稿与运行约束</h3>
                      </div>
                      <Badge size="sm">包版本 v{String(reportCfg.package_version || '—')}</Badge>
                    </div>
                    <p className="rwb-muted-sm">
                      报告专属文件属于此 Workflow 版本；Claw 运行时复制母版并锁定版本，不在这里直接执行。
                    </p>
                    {Array.isArray(reportCfg.resources) && reportCfg.resources.length ? (
                      <ul className="rwb-resource-list">
                        {(reportCfg.resources as Array<{ role?: string; name?: string; path?: string }>).map(
                          (res, idx) => (
                            <li key={`rw-res-${idx}`}>
                              <span>{res.name || res.path}</span>
                              <code>{res.path}</code>
                            </li>
                          ),
                        )}
                      </ul>
                    ) : null}
                  </section>
                ) : null}

                {rawDetail.kind === 'workflow' ? (
                  <section className="workflow-plan rwb-editor-section" aria-label="Workflow 预设步骤">
                    <h3>Workflow 预设步骤 · v{String(rawDetail.version || '草稿')}</h3>
                    {workflowSteps.length ? (
                      <ol className="rwb-resource-list">
                        {workflowSteps.map((step, idx) => (
                          <li key={`wf-step-${idx}`}>
                            <div>
                              <Badge size="sm">{step.type || '步骤'}</Badge>{' '}
                              <strong>{step.title || `步骤 ${idx + 1}`}</strong>
                              <p className="rwb-muted-sm">{step.instruction}</p>
                            </div>
                          </li>
                        ))}
                      </ol>
                    ) : (
                      <p className="rwb-muted-sm">尚未载入此版本的步骤。</p>
                    )}
                  </section>
                ) : null}

                <details className="package-source rwb-editor-section">
                  <summary>
                    当前候选指令与文件{rawDetail.has_draft ? '（未发布）' : ''}
                  </summary>
                  <pre className="rwb-pre-code">
                    {String(draft.instructions || 'Workflow 将由服务端编译为原生步骤模板。')}
                  </pre>
                  {draftFiles.map((file, idx) => (
                    <details key={`pkg-file-${idx}`} className="package-file">
                      <summary>
                        {file.path} · {file.size ?? '大小未知'} B
                      </summary>
                      <p className="rwb-mono-sm">SHA256：{file.sha256 || '保存后计算'}</p>
                      {typeof file.content === 'string' ? (
                        <pre className="rwb-pre-code">{file.content}</pre>
                      ) : (
                        <p className="rwb-muted-sm">二进制资源；通过版本导出下载，不在页面执行或直接渲染。</p>
                      )}
                    </details>
                  ))}
                </details>

                {versions.length ? (
                  <section className="cap-versions rwb-editor-section">
                    <h3>不可变版本</h3>
                    <ul className="rwb-resource-list">
                      {versions.map((ver) => {
                        const exportHref = buildCapabilityExportHref(md.id, ver.version);
                        return (
                          <li key={`cap-ver-${ver.version}`} className="version-row">
                            <span>
                              v{ver.version}
                              {ver.current ? ' · 当前' : ''}
                            </span>
                            <div className="rwb-action-row">
                              <Button
                                size="sm"
                                data-cap-version={String(ver.version)}
                                disabled={props.busy}
                                onClick={() =>
                                  props.onCapabilityVersionAction?.(md.id, 'versionDetail', ver.version)
                                }
                              >
                                查看内容
                              </Button>
                              {exportHref ? (
                                <a className="rwb-button rwb-button--sm" download href={exportHref}>
                                  导出 v{ver.version} ZIP
                                </a>
                              ) : null}
                              {!ver.current ? (
                                <Button
                                  size="sm"
                                  data-cap-rollback={String(ver.version)}
                                  disabled={props.busy}
                                  onClick={() =>
                                    props.onCapabilityVersionAction?.(md.id, 'rollback', ver.version)
                                  }
                                >
                                  回滚到此版本
                                </Button>
                              ) : null}
                            </div>
                          </li>
                        );
                      })}
                    </ul>
                  </section>
                ) : null}

                {versionDetail ? (
                  <section className="version-detail rwb-editor-section">
                    <h3>只读版本 v{String(versionDetail.version || '')}</h3>
                    <pre className="rwb-pre-code">
                      {JSON.stringify(versionDetail.metadata || {}, null, 2)}
                    </pre>
                    <pre className="rwb-pre-code">{String(versionDetail.instructions || '')}</pre>
                    {Array.isArray(versionDetail.files)
                      ? (versionDetail.files as Array<{ path?: string; size?: number; sha256?: string; content?: string }>).map(
                          (file, idx) => (
                            <details key={`ver-file-${idx}`} className="package-file">
                              <summary>
                                {file.path} · {file.size ?? '大小未知'} B
                              </summary>
                              <p className="rwb-mono-sm">SHA256：{file.sha256 || '未记录'}</p>
                              {typeof file.content === 'string' ? (
                                <pre className="rwb-pre-code">{file.content}</pre>
                              ) : null}
                            </details>
                          ),
                        )
                      : null}
                  </section>
                ) : null}
              </>
            ) : null}

            {md.kind === 'tool' ? (
              <>
                <dl className="rwb-detail-facts">
                  <div>
                    <dt>技术 ID</dt>
                    <dd className="rwb-mono-sm">{String(rawDetail.id || md.id)}</dd>
                  </div>
                  <div>
                    <dt>来源</dt>
                    <dd>
                      {String(rawDetail.source || '未提供')} {String(rawDetail.source_commit || '')}
                    </dd>
                  </div>
                  <div>
                    <dt>审批</dt>
                    <dd>{String(rawDetail.approval || '未声明')}</dd>
                  </div>
                </dl>
                {Array.isArray(rawDetail.conditions) && rawDetail.conditions.length ? (
                  <ul className="rwb-resource-list">
                    {(rawDetail.conditions as string[]).map((cond, idx) => (
                      <li key={`tool-cond-${idx}`}>{cond}</li>
                    ))}
                  </ul>
                ) : null}
                <details className="rwb-editor-section">
                  <summary>参数 schema 与资料来源</summary>
                  <pre className="rwb-pre-code">
                    {JSON.stringify(rawDetail.parameters || {}, null, 2)}
                  </pre>
                  <pre className="rwb-pre-code">
                    {JSON.stringify(rawDetail.data_sources || {}, null, 2)}
                  </pre>
                </details>
                {rawDetail.selectable ? (
                  <div className="rwb-action-row">
                    <Button
                      variant="primary"
                      data-use-tool={md.id}
                      disabled={props.busy}
                      onClick={() => {
                        const entry: CapabilityWorkspaceEntry = matchedEntry || {
                          id: md.id,
                          kind: 'tool',
                          name: md.title,
                          description: md.description || '',
                          category: 'tool',
                          source: String(rawDetail.source || 'Tool'),
                          sourceKey: 'builtin',
                          status: 'selectable',
                          statusLabel: '可选工具',
                          available: true,
                        };
                        props.onUseEntry?.(entry);
                      }}
                    >
                      放入研究草稿（仍需原生审批）
                    </Button>
                  </div>
                ) : (
                  <p className="rwb-muted-sm">Agent 内部控制工具，不可单独选择。</p>
                )}
              </>
            ) : null}

            {md.kind === 'data_capability' ? (
              <>
                <dl className="rwb-detail-facts">
                  <div>
                    <dt>工具 ID</dt>
                    <dd className="rwb-mono-sm">{String(rawDetail.tool_id || '')}</dd>
                  </div>
                  <div>
                    <dt>市场 / 资产</dt>
                    <dd>
                      {Array.isArray(rawDetail.markets) ? rawDetail.markets.join('、') : '—'} /{' '}
                      {Array.isArray(rawDetail.assets) ? rawDetail.assets.join('、') : '—'}
                    </dd>
                  </div>
                  <div>
                    <dt>参数</dt>
                    <dd>
                      {Array.isArray(rawDetail.parameters)
                        ? (rawDetail.parameters as Array<{ name?: string }>)
                            .map((p) => p.name || '')
                            .filter(Boolean)
                            .join('、')
                        : '—'}
                    </dd>
                  </div>
                  <div>
                    <dt>返回字段</dt>
                    <dd>{Array.isArray(rawDetail.fields) ? rawDetail.fields.join('、') : '—'}</dd>
                  </div>
                  <div>
                    <dt>候选 / 可调用来源</dt>
                    <dd>
                      {String(rawDetail.source_count ?? 0)} /{' '}
                      {String(rawDetail.callable_source_count ?? 0)}
                    </dd>
                  </div>
                </dl>
                <h3>来源矩阵</h3>
                <div className="source-matrix rwb-editor-section">
                  {Array.isArray(rawDetail.bindings) && rawDetail.bindings.length ? (
                    <ul className="rwb-resource-list">
                      {(rawDetail.bindings as Array<{
                        priority?: number;
                        datasets?: string[];
                        implemented?: boolean;
                        source?: { name?: string; readiness?: { health?: string } };
                      }>).map((binding, idx) => (
                        <li key={`dc-binding-${idx}`}>
                          <div>
                            <strong>{binding.source?.name || '来源'}</strong>
                            <p className="rwb-muted-sm">
                              优先级 {binding.priority ?? '—'} ·{' '}
                              {Array.isArray(binding.datasets) ? binding.datasets.join('、') : ''}
                            </p>
                          </div>
                          <span>
                            {binding.implemented ? '能力已适配' : '能力仅登记'} ·{' '}
                            {dataLabels[String(binding.source?.readiness?.health || '')] ||
                              String(binding.source?.readiness?.health || '')}
                          </span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="rwb-muted-sm">尚无绑定来源。</p>
                  )}
                </div>
                {Number(rawDetail.callable_source_count || 0) > 0 ? (
                  <div className="rwb-action-row">
                    <Button
                      variant="primary"
                      data-use-data-tool={String(rawDetail.tool_id || '')}
                      disabled={props.busy}
                      onClick={() => {
                        const entry: CapabilityWorkspaceEntry = matchedEntry || {
                          id: md.id,
                          kind: 'data',
                          name: md.title,
                          description: md.description || '',
                          category: String(rawDetail.category || 'data'),
                          source: 'DataHub',
                          sourceKey: 'builtin',
                          status: 'ready',
                          statusLabel: '可调用',
                          available: true,
                          toolId: String(rawDetail.tool_id || ''),
                        };
                        props.onUseEntry?.(entry);
                      }}
                    >
                      放入研究草稿
                    </Button>
                  </div>
                ) : (
                  <StatusBanner tone="warning">目前没有完成适配且满足配置的来源，不能运行。</StatusBanner>
                )}
              </>
            ) : null}

            {md.kind === 'data_source' ? (
              <>
                {(() => {
                  const srcReadiness = (rawDetail.readiness || {}) as Record<string, unknown>;
                  const truthItems = [
                    ['代码存在', Boolean(srcReadiness.code_exists)],
                    ['DataHub 已适配', Boolean(srcReadiness.integration_completed)],
                    ['配置齐备', Boolean(srcReadiness.configured)],
                    ['依赖齐备', Boolean(srcReadiness.dependency_ready)],
                    ['允许调用', Boolean(srcReadiness.allowed)],
                    ['当前可调用', Boolean(srcReadiness.callable)],
                  ] as const;
                  return (
                    <>
                      {md.id === 'mysql' ? (
                        <div className="rwb-action-row">
                          <a
                            className="rwb-button rwb-button--sm"
                            href={sanitizeHref('#/settings/data?connection=mysql')}
                          >
                            配置连接
                          </a>
                        </div>
                      ) : null}
                      <div className="rwb-truth-strip" aria-label="来源就绪状态">
                        {truthItems.map(([label, val]) => (
                          <Badge key={label} size="sm" tone={val ? 'success' : 'neutral'}>
                            {val ? '● ' : '○ '}
                            {label}
                          </Badge>
                        ))}
                      </div>
                      <dl className="rwb-detail-facts">
                        <div>
                          <dt>鉴权</dt>
                          <dd>
                            {dataLabels[String(rawDetail.auth_type || '')] ||
                              String(rawDetail.auth_type || '')}
                            ；仅显示配置项名称：
                            {Array.isArray(rawDetail.config_keys) && rawDetail.config_keys.length
                              ? (rawDetail.config_keys as string[]).join('、')
                              : '无'}
                          </dd>
                        </div>
                        <div>
                          <dt>依赖</dt>
                          <dd>
                            {Array.isArray(rawDetail.dependencies) && rawDetail.dependencies.length
                              ? (rawDetail.dependencies as string[]).join('、')
                              : '无额外依赖'}
                          </dd>
                        </div>
                        <div>
                          <dt>市场</dt>
                          <dd>
                            {Array.isArray(rawDetail.markets) ? (rawDetail.markets as string[]).join('、') : '—'}
                          </dd>
                        </div>
                        <div>
                          <dt>接入 / 健康</dt>
                          <dd>
                            {dataLabels[String(srcReadiness.integration_state || '')] ||
                              String(srcReadiness.integration_state || '')}{' '}
                            /{' '}
                            {dataLabels[String(srcReadiness.health || '')] ||
                              String(srcReadiness.health || '')}
                          </dd>
                        </div>
                      </dl>
                      <h3>已登记数据集</h3>
                      <div className="source-matrix rwb-editor-section">
                        {Array.isArray(rawDetail.bindings) && rawDetail.bindings.length ? (
                          <ul className="rwb-resource-list">
                            {(rawDetail.bindings as Array<{
                              priority?: number;
                              datasets?: string[];
                              implemented?: boolean;
                              capability?: { name?: string };
                            }>).map((binding, idx) => (
                              <li key={`ds-binding-${idx}`}>
                                <div>
                                  <strong>{binding.capability?.name || '数据能力'}</strong>
                                  <p className="rwb-muted-sm">
                                    {Array.isArray(binding.datasets) ? binding.datasets.join('、') : ''}
                                  </p>
                                </div>
                                <span>
                                  优先级 {binding.priority ?? '—'} · {binding.implemented ? '已适配' : '仅登记'}
                                </span>
                              </li>
                            ))}
                          </ul>
                        ) : (
                          <p className="rwb-muted-sm">尚无已登记数据集。</p>
                        )}
                      </div>
                      <div className="rwb-action-row">
                        <Button
                          data-probe-source={md.id}
                          disabled={props.busy}
                          onClick={() => props.onProbeSource?.(md.id)}
                        >
                          检测这个来源
                        </Button>
                      </div>
                    </>
                  );
                })()}
              </>
            ) : null}
          </div>
        </GlassCard>
      </div>
    );
  }

  const isPlans = props.view === 'plans' || props.routeMode === 'automations';
  const showSkillCatalog = baseKind === 'skill' && !isPlans;
  const showConnectorMarket = baseKind === 'connector' && props.view === 'market';
  const showConnectorInventory = baseKind === 'connector' && props.view !== 'market';

  return (
    <section
      className="capability-workspace rwb-skills-workspace"
      data-rwb-react-skills="true"
      aria-label={props.title}
    >
      {(props.notices || []).map((notice, idx) => (
        <StatusBanner key={notice.id || `sk-notice-${idx}`} tone={toTone(notice.tone)}>
          {notice.text}
        </StatusBanner>
      ))}
      {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
      {props.message ? <StatusBanner tone="success">{props.message}</StatusBanner> : null}

      {!showSkillCatalog ? (
        <header className="capability-workspace-header">
          <div>
            <h1>{props.title}</h1>
            {props.subtitle ? <p className="rwb-muted-sm">{props.subtitle}</p> : null}
          </div>
          <div className="rwb-action-row">
            {isPlans ? (
              <a className="rwb-button" href={sanitizeHref('#/skills')}>
                能力中心
              </a>
            ) : (
              <>
                <a className="rwb-button" href={sanitizeHref('#/automations')}>
                  <ShellIcon name="activity" />
                  <span>定时任务</span>
                </a>
                <Button
                  data-cap-refresh=""
                  disabled={props.busy || props.loading}
                  onClick={props.onRefresh}
                >
                  刷新状态
                </Button>
              </>
            )}
          </div>
        </header>
      ) : null}

      {!isPlans ? (
        <>
          <nav className="capability-workspace-nav" role="tablist" aria-label="能力类型">
            {KIND_TABS.map((tab, idx) => {
              const selected = baseKind === tab.id;
              return (
                <button
                  key={tab.id}
                  ref={(el) => {
                    kindTabRefs.current[idx] = el;
                  }}
                  type="button"
                  id={`capability-kind-${tab.id}`}
                  role="tab"
                  tabIndex={selected ? 0 : -1}
                  aria-selected={selected}
                  aria-controls="capability-workspace-panel"
                  data-cap-kind-nav={tab.id}
                  className={`rwb-kind-tab${selected ? ' is-active' : ''}`}
                  onClick={() => props.onKindChange?.(tab.id)}
                  onKeyDown={(e) => handleKindTabKeyDown(e, idx)}
                >
                  {tab.label}
                </button>
              );
            })}
          </nav>

          {subviews.length ? (
            <nav
              className="capability-workspace-subnav"
              role="tablist"
              aria-label={`${KIND_LABELS[baseKind]} 视图`}
            >
              {subviews.map((sub) => {
                const active = props.view === sub.id;
                return (
                  <a
                    key={sub.id}
                    id={baseKind === 'connector' ? `capability-tool-tab-${sub.id}` : undefined}
                    role="tab"
                    aria-selected={active}
                    aria-current={active ? 'page' : undefined}
                    href={sanitizeHref(skillHash(props.kind, sub.id))}
                    className={`rwb-subnav-tab${active ? ' is-active' : ''}`}
                    data-mcp-market-tab={baseKind === 'connector' ? sub.id : undefined}
                    onClick={(e) => {
                      if (props.onViewChange) {
                        e.preventDefault();
                        props.onViewChange(sub.id);
                      }
                    }}
                  >
                    {sub.label}
                  </a>
                );
              })}
            </nav>
          ) : null}
        </>
      ) : null}

      <div
        id="capability-workspace-panel"
        role={isPlans ? undefined : 'tabpanel'}
        aria-labelledby={isPlans ? undefined : `capability-kind-${baseKind}`}
        tabIndex={0}
      >
        {isPlans ? (
          <PlansSection key="skills-plans" props={props} />
        ) : isPluginView ? (
          <div key="skills-plugin-host">
            <div
              ref={pluginHostRef}
              className="plugin-workspace"
              data-plugin-workspace=""
            />
          </div>
        ) : showConnectorMarket ? (
          <MCPMarketSection key="skills-connector-market" props={props} />
        ) : showConnectorInventory ? (
          <div key="skills-connector-inventory" className="rwb-stack-md">
            <div className="rwb-search-box">
              <label className="sr-only" htmlFor="cap-search">搜索连接器</label>
              <ShellIcon name="search" />
              <input
                id="cap-search"
                data-cap-query=""
                type="search"
                aria-label="搜索连接器"
                value={props.filters.query}
                placeholder="搜索连接器…"
                onChange={(e) => props.onFilterChange?.({ query: e.target.value })}
              />
            </div>

            <section data-mcp-workbench="" aria-label="MCP 连接器">
              <div className="rwb-section-head">
                <h2>MCP 连接器</h2>
                <a className="rwb-button" href={sanitizeHref('#/skills?kind=connector&view=market')}>
                  添加 MCP
                </a>
              </div>
              {props.mcpMarketplace?.runtimeError ? (
                <p className="rwb-muted-sm" role="status">
                  {props.mcpMarketplace.runtimeError}
                </p>
              ) : null}
              {props.mcpMarketplace?.installations?.length ? (
                <div className="rwb-stack-sm">
                  {props.mcpMarketplace.installations.map((inst) => (
                    <div key={inst.id} className="rwb-list-row">
                      <div>
                        <strong>{inst.serverName}</strong>
                        <p className="rwb-muted-sm">MCP · {inst.serverVersion}</p>
                      </div>
                      <div className="rwb-action-row">
                        <Badge tone={inst.active ? 'success' : 'neutral'} size="sm">
                          {inst.runtimeStatus}
                          {inst.active ? ' · 已启用' : ''}
                        </Badge>
                        <Button
                          size="sm"
                          data-mcp-server-detail=""
                          data-registry-id={inst.registryId}
                          data-server-name={inst.serverName}
                          data-server-version={inst.serverVersion}
                          onClick={() =>
                            props.onOpenMCPServer?.({
                              registryId: inst.registryId,
                              serverName: inst.serverName,
                              serverVersion: inst.serverVersion,
                            })
                          }
                        >
                          查看连接与工具
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <StateView title="没有匹配的 MCP 连接器">
                  <p>安装、启用与实际调用权限分别确认。</p>
                </StateView>
              )}
            </section>

            <section aria-label="本机连接器">
              <div className="rwb-section-head">
                <div>
                  <h2>本机集成</h2>
                  <p className="rwb-muted-sm">配置、启用与实际可调用分别核验。</p>
                </div>
                <a className="rwb-button" href={sanitizeHref('#/settings/local')}>
                  配置本机集成
                </a>
              </div>
              {props.connections?.length ? (
                <div className="rwb-stack-sm">
                  {props.connections.map((conn) => (
                    <div key={conn.id} className="rwb-list-row">
                      <div>
                        <strong>{conn.name}</strong>
                        <p className="rwb-muted-sm">{conn.description || conn.id}</p>
                      </div>
                      <div className="rwb-action-row">
                        <Badge tone={conn.live ? 'success' : 'neutral'} size="sm">
                          {conn.statusLabel}
                        </Badge>
                        <a
                          className="rwb-button"
                          href={sanitizeHref(`#/settings/local?connection=${encodeURIComponent(conn.id)}`)}
                        >
                          配置
                        </a>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <StateView title="没有匹配的本机集成">
                  <p>请在本机连接设置中查看配置。</p>
                </StateView>
              )}
            </section>

            <DataCatalogSection props={props} embedded={props.context !== 'data'} />
          </div>
        ) : showSkillCatalog ? (() => {
          const groupCounts = new Map<string, number>();
          const entriesByGroup = new Map<string, CapabilityWorkspaceEntry[]>();
          for (const g of INSTITUTE_GROUPS_CATALOG) {
            groupCounts.set(g.id, 0);
            entriesByGroup.set(g.id, []);
          }
          for (const entry of props.entries) {
            const gid = resolveEntryInstituteGroup(entry);
            groupCounts.set(gid, (groupCounts.get(gid) || 0) + 1);
            const bucket = entriesByGroup.get(gid);
            if (bucket) bucket.push(entry);
          }

          const activeGroupMeta =
            selectedInstituteGroup !== 'all'
              ? INSTITUTE_GROUP_BY_ID.get(selectedInstituteGroup) || null
              : null;
          const visibleEntries =
            selectedInstituteGroup === 'all'
              ? props.entries
              : entriesByGroup.get(selectedInstituteGroup) || [];
          const hasSearchFilter = Boolean(
            props.filters.query.trim() ||
              props.filters.category ||
              props.filters.source !== 'all' ||
              props.filters.status !== 'all',
          );
          const showGroupedSections = selectedInstituteGroup === 'all' && !hasSearchFilter;

          const divisionSections: Array<{ key: InstituteGroupMeta['division']; label: string }> = [
            { key: 'macro_5', label: '总量研究' },
            { key: 'industry_6', label: '产业研究' },
            { key: 'foundation', label: '底座与视角' },
          ];

          const readyCount = visibleEntries.filter(
            (item) => item.available || item.status === 'enabled',
          ).length;

          return (
            <div key="skills-catalog" className="rwb-skills-split">
              <aside className="rwb-skills-rail" aria-label="研究所 Agent 能力架构">
                <div className="rwb-skills-rail-inner">
                  <div className="rwb-skills-rail-top">
                    <button
                      type="button"
                      className={`rwb-skills-rail-item rwb-skills-rail-all${selectedInstituteGroup === 'all' ? ' is-active' : ''}`}
                      aria-pressed={selectedInstituteGroup === 'all'}
                      onClick={() => setSelectedInstituteGroup('all')}
                    >
                      <span className="rwb-skills-rail-item-main">
                        <span className="rwb-skills-rail-icon" aria-hidden="true">
                          <ShellIcon name="grid" />
                        </span>
                        <span className="rwb-skills-rail-label">全部能力</span>
                      </span>
                      <span className="rwb-skills-rail-count">{props.entries.length}</span>
                    </button>
                  </div>

                  <div className="rwb-skills-rail-divider" aria-hidden="true" />

                  {divisionSections.map((sec) => {
                    const rowGroups = INSTITUTE_GROUPS_CATALOG.filter((g) => g.division === sec.key);
                    return (
                      <div key={sec.key} className="rwb-skills-rail-group">
                        <div className="rwb-skills-rail-head">{sec.label}</div>
                        {rowGroups.map((group) => {
                          const count = groupCounts.get(group.id) || 0;
                          const active = selectedInstituteGroup === group.id;
                          return (
                            <button
                              key={group.id}
                              type="button"
                              className={`rwb-skills-rail-item${active ? ' is-active' : ''}${count === 0 ? ' is-empty' : ''}`}
                              aria-pressed={active}
                              title={group.description}
                              onClick={() => setSelectedInstituteGroup(group.id)}
                            >
                              <span className="rwb-skills-rail-item-main">
                                <span className="rwb-skills-rail-icon" aria-hidden="true">
                                  <ShellIcon name={group.icon} />
                                </span>
                                <span className="rwb-skills-rail-label">{group.shortName}</span>
                              </span>
                              <span className="rwb-skills-rail-count">{count}</span>
                            </button>
                          );
                        })}
                      </div>
                    );
                  })}
                </div>
              </aside>

              <div className="rwb-skills-main">
                <div className="rwb-skills-stage">
                  <header className="rwb-skills-hero">
                    <div className="rwb-skills-hero-copy">
                      <div className="rwb-skills-hero-kicker">
                        <span>{activeGroupMeta ? activeGroupMeta.divisionLabel : '研究所能力库'}</span>
                        <span className="rwb-skills-kicker-sep" aria-hidden="true" />
                        <span className="rwb-skills-kicker-stat" role="status">
                          {visibleEntries.length} 项能力
                        </span>
                        {visibleEntries.length > 0 ? (
                          <>
                            <span className="rwb-skills-kicker-sep" aria-hidden="true" />
                            <span className="rwb-skills-kicker-ready">
                              <span className="rwb-cap-status-dot is-success" aria-hidden="true" />
                              {readyCount} 就绪
                            </span>
                          </>
                        ) : null}
                      </div>
                      <h1>{activeGroupMeta ? activeGroupMeta.name : '全部技能'}</h1>
                      <p>
                        {activeGroupMeta
                          ? activeGroupMeta.description
                          : '按研究所部门与专业能力分组，点击任意卡片查看定义、输入约束与交付格式。'}
                      </p>
                    </div>

                    <div className="rwb-skills-hero-actions">
                      <a
                        className="rwb-button rwb-skills-icon-action"
                        href={sanitizeHref('#/automations')}
                        title="定时任务"
                        aria-label="定时任务"
                      >
                        <ShellIcon name="activity" />
                      </a>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="rwb-skills-icon-action"
                        data-cap-refresh=""
                        disabled={props.busy || props.loading}
                        onClick={props.onRefresh}
                        title="刷新状态"
                        aria-label="刷新状态"
                      >
                        <ShellIcon name="refresh" />
                      </Button>
                      <Button
                        size="sm"
                        className="rwb-skills-btn-secondary"
                        data-cap-import=""
                        disabled={props.busy}
                        onClick={() => fileInputRef.current?.click()}
                      >
                        导入
                      </Button>
                      <Button
                        size="sm"
                        variant="primary"
                        className="rwb-skills-btn-primary"
                        data-cap-create="manual"
                        disabled={props.busy}
                        onClick={() => props.onCreateCapability?.('manual')}
                      >
                        <ShellIcon name="plus" />
                        <span>新建技能</span>
                      </Button>
                      <input
                        ref={fileInputRef}
                        id="cap-import-file"
                        type="file"
                        accept=".md,.zip"
                        hidden
                        onChange={(e) => {
                          const file = e.target.files?.[0];
                          if (file) props.onImportCapabilityFile?.(file);
                          e.currentTarget.value = '';
                        }}
                      />
                    </div>
                  </header>

                  <div className="rwb-skills-toolbar">
                    <div className="rwb-search-box rwb-skills-search">
                      <label className="sr-only" htmlFor="cap-search">
                        搜索 {KIND_LABELS[props.kind]}
                      </label>
                      <ShellIcon name="search" />
                      <input
                        id="cap-search"
                        data-cap-query=""
                        type="search"
                        aria-label={`搜索 ${KIND_LABELS[props.kind]}`}
                        value={props.filters.query}
                        placeholder="搜索技能名称、职责或关键词…"
                        onChange={(e) => props.onFilterChange?.({ query: e.target.value })}
                      />
                    </div>

                    <div className="rwb-skills-toolbar-right">
                      <div className="rwb-skills-source-seg" role="group" aria-label="来源">
                        {(
                          [
                            ['all', '全部'],
                            ['builtin', '内置'],
                            ['mine', '我的'],
                          ] as const
                        ).map(([val, label]) => (
                          <button
                            key={val}
                            type="button"
                            className={`rwb-skills-seg-btn${props.filters.source === val ? ' is-active' : ''}`}
                            onClick={() => props.onFilterChange?.({ source: val })}
                          >
                            {label}
                          </button>
                        ))}
                      </div>

                      <div className="sr-only" aria-hidden="true">
                        <Select
                          data-cap-source=""
                          aria-label="来源"
                          value={props.filters.source}
                          onChange={(e) => props.onFilterChange?.({ source: e.target.value })}
                        >
                          <option value="all">全部来源</option>
                          <option value="builtin">内置</option>
                          <option value="mine">我的</option>
                        </Select>
                        <Select
                          data-cap-category=""
                          aria-label="分类"
                          value={props.filters.category}
                          onChange={(e) => props.onFilterChange?.({ category: e.target.value })}
                        >
                          <option value="">全部分类</option>
                          {(props.categories || []).map((cat) => (
                            <option key={cat} value={cat}>
                              {cat}
                            </option>
                          ))}
                        </Select>
                        <Select
                          data-cap-status=""
                          aria-label="状态"
                          value={props.filters.status}
                          onChange={(e) => props.onFilterChange?.({ status: e.target.value })}
                        >
                          <option value="all">全部状态</option>
                          <option value="published">已有发布版本</option>
                          <option value="available">当前可用</option>
                          <option value="unavailable">暂不可选</option>
                        </Select>
                      </div>
                    </div>
                  </div>

                  {props.loading && !props.entries.length ? (
                    <StateView variant="loading" title="正在读取能力目录…" />
                  ) : visibleEntries.length ? (
                    showGroupedSections ? (
                      <div className="rwb-skills-section-list">
                        {INSTITUTE_GROUPS_CATALOG.map((group) => {
                          const items = entriesByGroup.get(group.id) || [];
                          if (!items.length) return null;
                          return (
                            <section key={group.id} className="rwb-skills-group-block">
                              <header className="rwb-skills-group-head">
                                <div className="rwb-skills-group-title">
                                  <span className="rwb-skills-group-icon" aria-hidden="true">
                                    <ShellIcon name={group.icon} />
                                  </span>
                                  <h2>{group.name}</h2>
                                  <span className="rwb-skills-group-div">{group.divisionLabel}</span>
                                </div>
                                <span className="rwb-skills-group-count">{items.length}</span>
                              </header>
                              <div className="rwb-skills-grid rwb-skills-card-grid">
                                {items.map((entry) => (
                                  <CapabilityCard
                                    key={`${entry.kind}:${entry.id}`}
                                    item={entry}
                                    busy={props.busy}
                                    onPreview={props.onPreviewEntry}
                                    onUse={props.onUseEntry}
                                  />
                                ))}
                              </div>
                            </section>
                          );
                        })}
                      </div>
                    ) : (
                      <div className="rwb-skills-grid rwb-skills-card-grid">
                        {visibleEntries.map((entry) => (
                          <CapabilityCard
                            key={`${entry.kind}:${entry.id}`}
                            item={entry}
                            busy={props.busy}
                            showGroupTag={selectedInstituteGroup === 'all'}
                            onPreview={props.onPreviewEntry}
                            onUse={props.onUseEntry}
                          />
                        ))}
                      </div>
                    )
                  ) : (
                    <StateView
                      title={
                        activeGroupMeta
                          ? `「${activeGroupMeta.name}」暂未沉淀专属技能`
                          : `没有匹配的 ${KIND_LABELS[props.kind]}`
                      }
                    >
                      <p>
                        {activeGroupMeta
                          ? '可点击右上角「新建技能」或「导入」为该研究组补充专属能力，或查看公共研究底座通用技能。'
                          : '调整搜索关键词或来源筛选重试。'}
                      </p>
                    </StateView>
                  )}
                </div>
              </div>
            </div>
          );
        })() : null}
      </div>

      {props.previewDialog ? (
        <GlassModal
          open
          size="lg"
          className="capability-preview-dialog"
          title={props.previewDialog.name}
          onClose={() => props.onClosePreview?.()}
          footer={
            <div className="rwb-action-row">
              <Button data-cap-close="" onClick={() => props.onClosePreview?.()}>
                取消
              </Button>
              <Button
                data-cap-manage={props.previewDialog.id}
                onClick={() => props.onManageEntry?.(props.previewDialog!.id)}
              >
                进入管理
              </Button>
              <Button
                variant="primary"
                disabled={props.busy || !props.previewDialog.available}
                data-use-skill={
                  props.previewDialog.kind === 'skill' || props.previewDialog.kind === 'workflow'
                    ? props.previewDialog.id
                    : undefined
                }
                data-use-method={
                  props.previewDialog.kind === 'method' ? props.previewDialog.id : undefined
                }
                data-use-tool={
                  props.previewDialog.kind === 'tool' ? props.previewDialog.id : undefined
                }
                data-use-data-tool={
                  props.previewDialog.kind === 'data' ? props.previewDialog.toolId || '' : undefined
                }
                onClick={() => props.onUseEntry?.(props.previewDialog!)}
              >
                立即使用
              </Button>
            </div>
          }
        >
          <div className="rwb-stack-sm">
            <div className="rwb-action-row">
              <Badge size="sm">
                {KIND_LABELS[props.previewDialog.kind]} · {props.previewDialog.source}
              </Badge>
              <Badge tone={props.previewDialog.available ? 'success' : 'danger'} size="sm">
                {props.previewDialog.statusLabel}
              </Badge>
            </div>
            <p>{props.previewDialog.description || '尚未提供简介'}</p>
            <dl className="rwb-detail-facts">
              <div>
                <dt>适用场景</dt>
                <dd>{props.previewDialog.scenarios?.join('、') || '未声明'}</dd>
              </div>
              <div>
                <dt>输入</dt>
                <dd>
                  {props.previewDialog.inputs?.length
                    ? props.previewDialog.inputs
                        .map(
                          (input) =>
                            `${input.label || input.name || '参数'}（${input.type || '参数'}${
                              input.required ? ' · 必填' : ''
                            }）`,
                        )
                        .join('、')
                    : '未声明'}
                </dd>
              </div>
              <div>
                <dt>输出</dt>
                <dd>
                  {props.previewDialog.formats?.join('、') ||
                    (props.previewDialog.kind === 'data' ? '结构化数据' : '无需文件')}
                </dd>
              </div>
              <div>
                <dt>所需工具</dt>
                <dd>
                  {props.previewDialog.tools?.length ? (
                    <div className="rwb-action-row">
                      {props.previewDialog.tools.map((toolId) => {
                        const matched =
                          props.entries.find((item) => item.kind === 'tool' && item.id === toolId) ||
                          null;
                        const matchedTool = (props.tools || []).find((tool) => tool.id === toolId) || null;
                        return (
                          <Button
                            key={`preview-tool-${toolId}`}
                            size="sm"
                            data-tool-detail={toolId}
                            onClick={() => {
                              if (matched) {
                                props.onPreviewEntry?.(matched);
                              } else {
                                props.onManageEntry?.(toolId);
                              }
                            }}
                          >
                            {matched?.name || matchedTool?.name || toolId}
                          </Button>
                        );
                      })}
                    </div>
                  ) : (
                    '无显式工具要求'
                  )}
                </dd>
              </div>
              <div>
                <dt>依赖</dt>
                <dd>{props.previewDialog.dependencies?.join('、') || '无额外依赖'}</dd>
              </div>
              {props.previewDialog.kind === 'method' ? (
                <div>
                  <dt>关联业务能力</dt>
                  <dd>
                    {props.previewDialog.linkedCapabilities?.length
                      ? props.previewDialog.linkedCapabilities
                          .map(
                            (value) =>
                              `${value.name}（${value.source === 'required' ? '必需' : '推荐'}）`,
                          )
                          .join('、')
                      : '尚未进入默认策略，可手动选择'}
                  </dd>
                </div>
              ) : null}
              <div>
                <dt>状态说明</dt>
                <dd>
                  {props.previewDialog.reason || '可加入草稿；实际调用仍按会话权限与运行时状态核验'}
                </dd>
              </div>
            </dl>
          </div>
        </GlassModal>
      ) : null}

      {props.mcpServerDialog ? (
        <MCPServerModal
          dialog={props.mcpServerDialog}
          onClose={() => props.onCloseMCPServer?.()}
          onInstallAction={props.onMCPInstallAction}
          onToolPolicySubmit={props.onMCPToolPolicySubmit}
        />
      ) : null}
    </section>
  );
}
