import React, { useMemo, useState } from 'react';
import { Badge, Button, GlassCard } from './components';
import './styles/batch4-research-depth.css';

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

function loadTheses(): ThesisModel[] {
  try {
    const raw = globalThis.localStorage?.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_THESES.map((item) => ({ ...item }));
    const parsed = JSON.parse(raw) as ThesisModel[];
    if (Array.isArray(parsed) && parsed.length > 0) return parsed;
  } catch {
    // Fallback to defaults.
  }
  return DEFAULT_THESES.map((item) => ({ ...item }));
}

function saveTheses(list: ThesisModel[]): void {
  try {
    globalThis.localStorage?.setItem(STORAGE_KEY, JSON.stringify(list));
  } catch {
    // Ignore storage errors.
  }
}

export function ThesisSandboxPanel() {
  const [theses, setTheses] = useState<ThesisModel[]>(() => loadTheses());
  const [activeId, setActiveId] = useState<string>(() => theses[0]?.id || DEFAULT_THESES[0].id);
  const [copied, setCopied] = useState(false);

  const active = useMemo(
    () => theses.find((item) => item.id === activeId) || theses[0],
    [theses, activeId],
  );

  const totalProb = useMemo(
    () => active.scenarios.reduce((acc, s) => acc + (Number.isFinite(s.probability) ? s.probability : 0), 0),
    [active],
  );

  const updateActive = (updater: (cur: ThesisModel) => ThesisModel) => {
    setTheses((prev) => {
      const next = prev.map((item) => (item.id === active.id ? updater(item) : item));
      saveTheses(next);
      return next;
    });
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
      ...active.scenarios.map(
        (s) => `- **${s.label} (${s.probability}%)**：${s.outcome}（触发条件：${s.trigger}）`,
      ),
      '',
      `## 关键观测指标`,
      '| 指标 | 当前值 | 触发阈值 | 状态 |',
      '| --- | --- | --- | --- |',
      ...active.indicators.map(
        (ind) => `| ${ind.name} | ${ind.current} | ${ind.threshold} | ${STATUS_META[ind.status].label} |`,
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

  const handleResetActive = () => {
    const preset = DEFAULT_THESES.find((item) => item.id === active.id);
    if (!preset) return;
    updateActive(() => ({ ...preset }));
  };

  return (
    <GlassCard
      title="逻辑与情景沙盒"
      className="rwb-thesis-sandbox"
      data-thesis-sandbox=""
      actions={
        <div className="rwb-resonance-actions">
          <Badge tone={totalProb === 100 ? 'success' : 'warning'}>
            合计 {totalProb}%
          </Badge>
          <Button type="button" variant="ghost" size="sm" onClick={handleResetActive}>
            恢复模板
          </Button>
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
          {active.scenarios.map((scenario) => {
            const denom = totalProb > 0 ? totalProb : 100;
            const widthPct = Math.max(0, (scenario.probability / denom) * 100);
            return (
              <span
                key={scenario.id}
                className={`rwb-prob-seg is-${scenario.id}`}
                style={{ width: `${widthPct}%` }}
              />
            );
          })}
        </div>

        <div className="rwb-scenario-grid">
          {active.scenarios.map((scenario) => (
            <div key={scenario.id} className="rwb-scenario-card" data-scenario-branch={scenario.id}>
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
          <div className="rwb-indicator-head">
            <span>观测指标</span>
            <span>当前读数</span>
            <span>触发阈值</span>
            <span>状态</span>
          </div>
          {active.indicators.map((ind) => (
            <div key={ind.id} className="rwb-indicator-row" data-thesis-indicator={ind.id}>
              <input
                type="text"
                className="rwb-input"
                value={ind.name}
                aria-label="指标名称"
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
            </div>
          ))}
        </div>
      </div>
    </GlassCard>
  );
}
