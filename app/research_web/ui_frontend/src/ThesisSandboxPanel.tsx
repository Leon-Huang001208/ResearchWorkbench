import React, { useMemo, useRef, useState } from 'react';
import { Badge, Button, GlassCard } from './components';
import { ShellIcon } from './icons';
import './styles/batch4-research-depth.css';
import './styles/phase3-simulation.css';

type IndicatorStatus = 'watching' | 'confirmed' | 'falsified';

interface ThesisIndicator {
  id: string;
  name: string;
  current: string;
  threshold: string;
  status: IndicatorStatus;
}

interface ScenarioBranch {
  id: 'bull' | 'base' | 'bear';
  label: string;
  probability: number;
  outcome: string;
  trigger: string;
}

interface ThesisModel {
  id: string;
  name: string;
  coreThesis: string;
  killSwitch: string;
  scenarios: ScenarioBranch[];
  indicators: ThesisIndicator[];
}

const DEFAULT_THESES: ReadonlyArray<ThesisModel> = [
  {
    id: 'macro-style-rotation',
    name: '宏观流动性与风格轮动',
    coreThesis:
      '当长端利率下行叠加 ERP 处于历史高位、社融企稳时，市场由防御红利向成长/小盘景气切换；若拥挤度触顶则回归均衡质量。',
    killSwitch: '10Y 国债收益率持续上行突破 60 日均线且成交额跌破地量中枢。',
    scenarios: [
      {
        id: 'bull',
        label: '乐观情景',
        probability: 30,
        outcome: '宽信用落地，科技成长与高景气弹性方向领涨',
        trigger: '社融同比回升 + 沪深 300 ERP 向下修复',
      },
      {
        id: 'base',
        label: '基准情景',
        probability: 50,
        outcome: '结构性轮动，低拥挤高景气行业与红利质量哑铃配置占优',
        trigger: '成交额维持中枢，风格相对动量温和切换',
      },
      {
        id: 'bear',
        label: '悲观情景',
        probability: 20,
        outcome: '外围利率/汇率冲击叠加盈利下修，防御红利与利率债占优',
        trigger: '北向/主力连续净流出 + 市场宽度跌破预警位',
      },
    ],
    indicators: [
      { id: 'ind-erp', name: '沪深 300 股债性价比 (ERP)', current: '待更新', threshold: '> 历史 75% 分位', status: 'watching' },
      { id: 'ind-rate', name: '10Y 国债收益率 vs 60D 均线', current: '待更新', threshold: '低于均线偏宽松', status: 'watching' },
      { id: 'ind-crowd', name: '主线行业成交额占比拥挤度', current: '待更新', threshold: '< 历史 85% 分位', status: 'watching' },
    ],
  },
  {
    id: 'ai-capex-cycle',
    name: 'AI 算力景气与资本开支周期',
    coreThesis:
      '海外云厂商与国内大模型 CapEx 延续扩张，算力链从训练向推理与存储/光模块扩散，估值中枢取决于商业化 ROI 与订单兑现节奏。',
    killSwitch: '北美头部云厂季度 CapEx 指引下修或核心龙头毛利率连续两季下滑。',
    scenarios: [
      {
        id: 'bull',
        label: '乐观情景',
        probability: 35,
        outcome: '推理 Token 需求爆发，业绩持续上修消化估值',
        trigger: '头部云厂上调年度 CapEx + 存储/光模块排产满载',
      },
      {
        id: 'base',
        label: '基准情景',
        probability: 45,
        outcome: '景气高位分化，具备壁垒与海外订单的核心环节跑赢',
        trigger: '季度营收增速符合预期，行业拥挤度高位震荡',
      },
      {
        id: 'bear',
        label: '悲观情景',
        probability: 20,
        outcome: '资本开支消化期到来，高估值题材回撤',
        trigger: '订单递延 + 出口/关税监管加码',
      },
    ],
    indicators: [
      { id: 'ind-capex', name: '北美四大云厂季度 CapEx 增速', current: '待更新', threshold: 'YoY > 25%', status: 'watching' },
      { id: 'ind-hbm', name: 'HBM/DRAM 合约价与交期', current: '待更新', threshold: '环比持平或上行', status: 'watching' },
      { id: 'ind-token', name: '推理侧 API 调用量与毛利', current: '待更新', threshold: '季度环比加速', status: 'watching' },
    ],
  },
  {
    id: 'stock-7d-resonance',
    name: '个股多维共振推演模板',
    coreThesis:
      '将标的拆分至基本面、景气度、资金、政策、情绪、量化技术与系统性风险七维分别验证，只在逻辑与资金共振且具备失效底线时采取行动。',
    killSwitch: '核心经营假设被季报证伪，或放量跌破关键平台支撑位且资金持续净流出。',
    scenarios: [
      {
        id: 'bull',
        label: '乐观情景',
        probability: 25,
        outcome: '业绩超预期叠加主线资金共振，戴维斯双击',
        trigger: '财报/订单超预期 + 突破箱体上沿',
      },
      {
        id: 'base',
        label: '基准情景',
        probability: 50,
        outcome: '基本面稳步兑现，随行业景气温和重估',
        trigger: '盈利预测稳定，换手率处于健康区间',
      },
      {
        id: 'bear',
        label: '悲观情景',
        probability: 25,
        outcome: '纯题材退潮或业绩低于预期，估值回归',
        trigger: '游资撤离高位放量滞涨或大盘系统性回撤',
      },
    ],
    indicators: [
      { id: 'ind-rev', name: '单季营收与扣非净利增速', current: '待更新', threshold: '高于一致预期', status: 'watching' },
      { id: 'ind-flow', name: '近 5 日主力/机构净流向', current: '待更新', threshold: '持续净流入', status: 'watching' },
      { id: 'ind-tech', name: '关键平台/均线支撑位', current: '待更新', threshold: '收盘未有效跌破', status: 'watching' },
    ],
  },
];

const STATUS_META: Record<
  IndicatorStatus,
  { label: string; tone: 'warning' | 'success' | 'danger' }
> = {
  watching: { label: '观察中', tone: 'warning' },
  confirmed: { label: '已验证', tone: 'success' },
  falsified: { label: '已证伪', tone: 'danger' },
};

const STORAGE_KEY = 'rwb.living.thesis.sandbox.v1';

function cloneThesis(model: ThesisModel): ThesisModel {
  return {
    ...model,
    scenarios: Array.isArray(model.scenarios) ? model.scenarios.map((s) => ({ ...s })) : [],
    indicators: Array.isArray(model.indicators) ? model.indicators.map((ind) => ({ ...ind })) : [],
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function toText(value: unknown, fallback = ''): string {
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return fallback;
}

const VALID_BRANCH_IDS: ReadonlyArray<ScenarioBranch['id']> = ['bull', 'base', 'bear'];
const DEFAULT_BRANCH_LABELS: Record<ScenarioBranch['id'], string> = {
  bull: '乐观情景',
  base: '基准情景',
  bear: '悲观情景',
};

function normalizeIndicatorStatus(value: unknown): IndicatorStatus {
  if (value === 'confirmed' || value === 'falsified' || value === 'watching') {
    return value;
  }
  return 'watching';
}

function normalizeScenarioBranch(raw: unknown, idx: number): ScenarioBranch | null {
  if (!isRecord(raw)) return null;
  const rawId = typeof raw.id === 'string' ? raw.id : '';
  const id: ScenarioBranch['id'] =
    rawId === 'bull' || rawId === 'base' || rawId === 'bear'
      ? rawId
      : VALID_BRANCH_IDS[idx % VALID_BRANCH_IDS.length];
  const probNum = Number(raw.probability);
  const probability = Number.isFinite(probNum) ? Math.max(0, Math.min(100, probNum)) : 0;
  return {
    id,
    label: toText(raw.label, DEFAULT_BRANCH_LABELS[id]) || DEFAULT_BRANCH_LABELS[id],
    probability,
    outcome: toText(raw.outcome, ''),
    trigger: toText(raw.trigger, ''),
  };
}

function normalizeThesisIndicator(raw: unknown, idx: number): ThesisIndicator | null {
  if (!isRecord(raw)) return null;
  const id = toText(raw.id).trim() || `ind-restored-${idx + 1}`;
  return {
    id,
    name: toText(raw.name ?? raw.label, ''),
    current: toText(raw.current, ''),
    threshold: toText(raw.threshold, ''),
    status: normalizeIndicatorStatus(raw.status),
  };
}

function normalizeThesis(raw: unknown): ThesisModel | null {
  if (!isRecord(raw)) return null;
  const id = toText(raw.id).trim();
  const name = toText(raw.name).trim();
  if (!id || !name) return null;
  const rawScenarios = Array.isArray(raw.scenarios) ? raw.scenarios : [];
  const rawIndicators = Array.isArray(raw.indicators) ? raw.indicators : [];
  return {
    id,
    name,
    coreThesis: toText(raw.coreThesis, ''),
    killSwitch: toText(raw.killSwitch, ''),
    scenarios: rawScenarios
      .map((item, idx) => normalizeScenarioBranch(item, idx))
      .filter((item): item is ScenarioBranch => item !== null),
    indicators: rawIndicators
      .map((item, idx) => normalizeThesisIndicator(item, idx))
      .filter((item): item is ThesisIndicator => item !== null),
  };
}

export function normalizeThesesList(parsed: unknown): ThesisModel[] {
  if (Array.isArray(parsed)) {
    const valid = parsed
      .map((item) => normalizeThesis(item))
      .filter((item): item is ThesisModel => item !== null);
    if (valid.length > 0) return valid;
  }
  return DEFAULT_THESES.map(cloneThesis);
}

function loadTheses(): ThesisModel[] {
  try {
    const raw = globalThis.localStorage?.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_THESES.map(cloneThesis);
    return normalizeThesesList(JSON.parse(raw));
  } catch {
    // Fallback to defaults.
  }
  return DEFAULT_THESES.map(cloneThesis);
}

function saveTheses(list: ThesisModel[]): void {
  try {
    globalThis.localStorage?.setItem(STORAGE_KEY, JSON.stringify(list));
  } catch {
    // Ignore storage errors.
  }
}

function hasCustomChanges(thesis: ThesisModel): boolean {
  const preset = DEFAULT_THESES.find((item) => item.id === thesis.id);
  if (!preset) return true;
  return JSON.stringify(thesis) !== JSON.stringify(preset);
}

export function ThesisSandboxPanel() {
  const [theses, setTheses] = useState<ThesisModel[]>(() => loadTheses());
  const [activeId, setActiveId] = useState<string>(() => theses[0]?.id || DEFAULT_THESES[0].id);
  const [copied, setCopied] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);
  const [undoSnapshot, setUndoSnapshot] = useState<ThesisModel | null>(null);
  const [saveTick, setSaveTick] = useState<number>(0);
  const indicatorSeqRef = useRef(0);

  const active = useMemo(
    () => theses.find((item) => item.id === activeId) || theses[0] || cloneThesis(DEFAULT_THESES[0]),
    [theses, activeId],
  );

  const activeScenarios = Array.isArray(active.scenarios) ? active.scenarios : [];
  const activeIndicators = Array.isArray(active.indicators) ? active.indicators : [];

  const isDirty = useMemo(() => hasCustomChanges(active), [active]);

  const totalProb = useMemo(
    () => activeScenarios.reduce((acc, s) => acc + (Number.isFinite(s.probability) ? s.probability : 0), 0),
    [activeScenarios],
  );

  const updateActive = (updater: (cur: ThesisModel) => ThesisModel) => {
    setTheses((prev) => {
      const next = prev.map((item) => (item.id === active.id ? updater(item) : item));
      saveTheses(next);
      return next;
    });
    setConfirmReset(false);
    setUndoSnapshot(null);
    setSaveTick((n) => n + 1);
  };

  const handleCopyMarkdown = async () => {
    const lines = [
      `# Living Thesis 逻辑与情景推演 — ${active.name}`,
      '',
      `## 核心假设 (Core Thesis)`,
      active.coreThesis,
      '',
      `## 失效底线 (Kill Switch)`,
      active.killSwitch,
      '',
      `## 情景推演 (概率合计 ${totalProb}%)`,
      ...activeScenarios.map(
        (s) => `- **${s.label} (${s.probability}%)**：${s.outcome}（触发条件：${s.trigger}）`,
      ),
      '',
      `## 关键观测指标`,
      '| 指标 | 当前值 | 触发阈值 | 状态 |',
      '| --- | --- | --- | --- |',
      ...activeIndicators.map(
        (ind) => `| ${ind.name} | ${ind.current} | ${ind.threshold} | ${(STATUS_META[ind.status] || STATUS_META.watching).label} |`,
      ),
    ];
    try {
      await globalThis.navigator?.clipboard?.writeText(lines.join('\n'));
      setCopied(true);
      globalThis.setTimeout?.(() => setCopied(false), 2200);
    } catch {
      setCopied(false);
    }
  };

  const handleAddIndicator = () => {
    indicatorSeqRef.current += 1;
    const newId = `custom-${Date.now().toString(36)}-${indicatorSeqRef.current}`;
    updateActive((cur) => ({
      ...cur,
      indicators: [
        ...(Array.isArray(cur.indicators) ? cur.indicators : []),
        {
          id: newId,
          name: '',
          current: '',
          threshold: '',
          status: 'watching',
        },
      ],
    }));
  };

  const handleRemoveIndicator = (indicatorId: string) => {
    updateActive((cur) => ({
      ...cur,
      indicators: (Array.isArray(cur.indicators) ? cur.indicators : []).filter(
        (row) => row.id !== indicatorId,
      ),
    }));
  };

  const handleConfirmReset = () => {
    const preset = DEFAULT_THESES.find((item) => item.id === active.id);
    if (!preset) return;
    const previous = cloneThesis(active);
    setTheses((prev) => {
      const next = prev.map((item) => (item.id === active.id ? cloneThesis(preset) : item));
      saveTheses(next);
      return next;
    });
    setConfirmReset(false);
    setUndoSnapshot(previous);
    setSaveTick((n) => n + 1);
  };

  const handleUndoReset = () => {
    if (!undoSnapshot) return;
    const restored = cloneThesis(undoSnapshot);
    setTheses((prev) => {
      const next = prev.map((item) => (item.id === restored.id ? restored : item));
      saveTheses(next);
      return next;
    });
    setUndoSnapshot(null);
    setSaveTick((n) => n + 1);
  };

  return (
    <GlassCard
      title="逻辑与情景沙盒"
      className="rwb-thesis-sandbox"
      data-thesis-sandbox=""
      actions={
        <div className="rwb-resonance-actions rwb-thesis-actions">
          <span
            className="rwb-thesis-persistence"
            data-thesis-persistence=""
            data-dirty={isDirty || saveTick > 0 ? 'true' : 'false'}
            role="status"
          >
            已自动保存至本机
          </span>
          <Badge tone={totalProb === 100 ? 'success' : 'warning'}>
            合计 {totalProb}%
          </Badge>
          {confirmReset ? (
            <span className="rwb-thesis-reset-confirm" role="group" aria-label="确认重置推演">
              <Button
                type="button"
                variant="danger"
                size="sm"
                data-thesis-reset-confirm=""
                onClick={handleConfirmReset}
              >
                确认重置
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                data-thesis-reset-cancel=""
                onClick={() => setConfirmReset(false)}
              >
                取消
              </Button>
            </span>
          ) : undoSnapshot && undoSnapshot.id === active.id ? (
            <Button
              type="button"
              variant="secondary"
              size="sm"
              data-thesis-reset-undo=""
              onClick={handleUndoReset}
            >
              <ShellIcon name="undo" />
              <span>撤销重置</span>
            </Button>
          ) : (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              data-thesis-reset=""
              disabled={!isDirty}
              onClick={() => setConfirmReset(true)}
            >
              重置推演
            </Button>
          )}
          <Button type="button" variant="secondary" size="sm" onClick={handleCopyMarkdown}>
            {copied ? '已复制' : '复制逻辑卡'}
          </Button>
        </div>
      }
    >
      <div className="rwb-thesis-presets" role="tablist" aria-label="逻辑推演模板">
        {theses.map((item) => {
          const isCurrent = item.id === active.id;
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={isCurrent}
              className={`rwb-thesis-preset-btn${isCurrent ? ' is-active' : ''}`}
              data-thesis-preset={item.id}
              onClick={() => {
                setActiveId(item.id);
                setCopied(false);
                setConfirmReset(false);
              }}
            >
              {item.name}
            </button>
          );
        })}
      </div>

      <div className="rwb-thesis-layout">
        <div className="rwb-thesis-core">
          <label className="rwb-thesis-core-box">
            <span className="rwb-thesis-label">核心逻辑 · Core Thesis</span>
            <textarea
              className="rwb-input rwb-thesis-textarea"
              value={active.coreThesis}
              onChange={(e) => updateActive((cur) => ({ ...cur, coreThesis: e.target.value }))}
            />
          </label>
          <label className="rwb-thesis-core-box is-kill-switch">
            <span className="rwb-thesis-label">失效底线 · Kill Switch</span>
            <textarea
              className="rwb-input rwb-thesis-textarea"
              value={active.killSwitch}
              onChange={(e) => updateActive((cur) => ({ ...cur, killSwitch: e.target.value }))}
            />
          </label>
        </div>

        <div className="rwb-scenario-prob-bar" aria-hidden="true">
          {activeScenarios.map((scenario, idx) => {
            const denom = totalProb > 0 ? totalProb : 100;
            const widthPct = Math.max(0, (scenario.probability / denom) * 100);
            return (
              <span
                key={`${scenario.id}-${idx}`}
                className={`rwb-prob-seg is-${scenario.id}`}
                style={{ width: `${widthPct}%` }}
              />
            );
          })}
        </div>

        <div className="rwb-scenario-grid">
          {activeScenarios.map((scenario, idx) => (
            <div key={`${scenario.id}-${idx}`} className="rwb-scenario-card" data-scenario-branch={scenario.id}>
              <div className="rwb-scenario-head">
                <strong>{scenario.label}</strong>
                <label className="rwb-scenario-prob">
                  <input
                    type="number"
                    min={0}
                    max={100}
                    step={5}
                    aria-label={`${scenario.label}概率`}
                    className="rwb-input"
                    value={scenario.probability}
                    onChange={(e) => {
                      const val = Math.max(0, Math.min(100, Number(e.target.value) || 0));
                      updateActive((cur) => ({
                        ...cur,
                        scenarios: cur.scenarios.map((s) =>
                          s.id === scenario.id ? { ...s, probability: val } : s,
                        ),
                      }));
                    }}
                  />
                  <span>%</span>
                </label>
              </div>
              <div className="rwb-scenario-field">
                <span className="rwb-scenario-key">结果</span>
                <input
                  type="text"
                  className="rwb-input"
                  value={scenario.outcome}
                  placeholder="情景推演结果"
                  onChange={(e) =>
                    updateActive((cur) => ({
                      ...cur,
                      scenarios: cur.scenarios.map((s) =>
                        s.id === scenario.id ? { ...s, outcome: e.target.value } : s,
                      ),
                    }))
                  }
                />
              </div>
              <div className="rwb-scenario-field">
                <span className="rwb-scenario-key">触发</span>
                <input
                  type="text"
                  className="rwb-input"
                  value={scenario.trigger}
                  placeholder="关键触发条件"
                  onChange={(e) =>
                    updateActive((cur) => ({
                      ...cur,
                      scenarios: cur.scenarios.map((s) =>
                        s.id === scenario.id ? { ...s, trigger: e.target.value } : s,
                      ),
                    }))
                  }
                />
              </div>
            </div>
          ))}
        </div>

        <div className="rwb-indicator-list">
          <div className="rwb-indicator-toolbar">
            <span className="rwb-thesis-label">关键验证指标（{activeIndicators.length}）</span>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              data-thesis-add-indicator=""
              onClick={handleAddIndicator}
            >
              <ShellIcon name="plus" />
              <span>添加观测指标</span>
            </Button>
          </div>
          {activeIndicators.length > 0 ? (
            <>
              <div className="rwb-indicator-head">
                <span>观测指标</span>
                <span>当前读数</span>
                <span>触发阈值</span>
                <span>状态</span>
                <span className="sr-only">操作</span>
              </div>
              {activeIndicators.map((ind, idx) => (
                <div key={ind.id} className="rwb-indicator-row" data-thesis-indicator={ind.id}>
                  <input
                    type="text"
                    className="rwb-input"
                    value={ind.name}
                    aria-label="指标名称"
                    placeholder="指标名称"
                    onChange={(e) =>
                      updateActive((cur) => ({
                        ...cur,
                        indicators: cur.indicators.map((row) =>
                          row.id === ind.id ? { ...row, name: e.target.value } : row,
                        ),
                      }))
                    }
                  />
                  <input
                    type="text"
                    className="rwb-input"
                    value={ind.current}
                    aria-label="当前读数"
                    placeholder="当前读数"
                    onChange={(e) =>
                      updateActive((cur) => ({
                        ...cur,
                        indicators: cur.indicators.map((row) =>
                          row.id === ind.id ? { ...row, current: e.target.value } : row,
                        ),
                      }))
                    }
                  />
                  <input
                    type="text"
                    className="rwb-input"
                    value={ind.threshold}
                    aria-label="触发阈值"
                    placeholder="触发阈值"
                    onChange={(e) =>
                      updateActive((cur) => ({
                        ...cur,
                        indicators: cur.indicators.map((row) =>
                          row.id === ind.id ? { ...row, threshold: e.target.value } : row,
                        ),
                      }))
                    }
                  />
                  <select
                    className="rwb-select rwb-indicator-status"
                    data-indicator-status={ind.status}
                    aria-label="验证状态"
                    value={ind.status}
                    onChange={(e) => {
                      const status = e.target.value as IndicatorStatus;
                      updateActive((cur) => ({
                        ...cur,
                        indicators: cur.indicators.map((row) =>
                          row.id === ind.id ? { ...row, status } : row,
                        ),
                      }));
                    }}
                  >
                    <option value="watching">观察中</option>
                    <option value="confirmed">已验证</option>
                    <option value="falsified">已证伪</option>
                  </select>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="rwb-indicator-remove"
                    data-thesis-remove-indicator={ind.id}
                    aria-label={`移除指标 ${ind.name || idx + 1}`}
                    onClick={() => handleRemoveIndicator(ind.id)}
                  >
                    <ShellIcon name="close" />
                  </Button>
                </div>
              ))}
            </>
          ) : (
            <p className="rwb-muted rwb-indicator-empty">
              暂无观测指标，点击「添加观测指标」自定义验证条目。
            </p>
          )}
        </div>
      </div>
    </GlassCard>
  );
}
