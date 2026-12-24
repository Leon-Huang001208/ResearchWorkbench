import { isNativeFramework } from './frameworks/embed-bridge.mjs';

const FRAMEWORK_META = {
  gold: {
    symbol: 'Au',
    domain: 'COMMODITY',
    name: '黄金研究框架',
    question: '黄金当前由哪组实际利率、美元、避险需求与实物资金力量共同定价？',
    chain: ['宏观状态', '定价驱动', '供需资金', '期权配置'],
  },
  dollar: {
    symbol: '$',
    domain: 'LIQUIDITY',
    name: '美元流动性研究框架',
    question: '美元流动性当前由总量、资金价格、财政水流、融资管道与跨境需求中的哪一环主导？',
    chain: ['Q 总量', 'P 价格', 'g 财政', 'M 管道', 'X 跨境'],
  },
  'ai-economy': {
    symbol: 'AI',
    domain: 'INDUSTRY',
    name: 'AI如何改变经济与市场',
    question: 'AI 如何从算力、模型、应用到宏观经济与市场定价逐层传导？',
    chain: ['算力', '模型', '应用', '经济', '市场'],
  },
  'bond-framework': {
    symbol: '债',
    domain: 'MACRO',
    name: '债市分析框架',
    question: '当前债市由基本面、政策面、资金面和供需面中的哪些力量主导？',
    chain: ['基本面', '政策面', '资金面', '供需面'],
  },
  elnino: {
    symbol: 'EN',
    domain: 'MACRO',
    name: '厄尔尼诺',
    question: '厄尔尼诺/拉尼娜周期如何影响农产品、能源与全球资产定价？',
    chain: ['周期', '气候', '农业', '能源', '资产'],
  },
  'fund-track-selection': {
    symbol: '基',
    domain: 'STRATEGY',
    name: '如何通过赛道选基金',
    question: '如何用赛道视角筛选、比较和跟踪主题基金？',
    chain: ['赛道定义', '基金筛选', '业绩比较', '跟踪调仓'],
  },
  'memory-chips-60': {
    symbol: '存',
    domain: 'INDUSTRY',
    name: '存储芯片60年',
    question: '存储芯片60年产业周期与技术变迁如何影响当前投资？',
    chain: ['历史', '周期', '技术', '竞争', '投资'],
  },
  'inference-chips-42': {
    symbol: '推',
    domain: 'INDUSTRY',
    name: '推理芯片42年',
    question: '推理芯片42年演进如何塑造 AI 算力竞争格局？',
    chain: ['历史', '架构', '生态', '竞争', '投资'],
  },
  'model-hardware-chain': {
    symbol: '硬',
    domain: 'INDUSTRY',
    name: '模型如何催化硬件产业链',
    question: '大模型迭代如何沿硬件产业链传导需求与供给？',
    chain: ['模型', '算力', '网络', '存储', '制造'],
  },
  'gold-cycle': {
    symbol: 'Au+',
    domain: 'COMMODITY',
    name: '黄金大周期研究框架',
    question: '黄金在大周期中由哪些长期力量定价？',
    chain: ['货币', '实际利率', '央行', '地缘', '周期'],
  },
  ainvest: {
    symbol: 'AI+',
    domain: 'INDUSTRY',
    name: 'AInvest AI产业链雷达',
    question: 'AI 产业链各环节的热度、映射、业绩与实物拆解如何变化？',
    chain: ['热力图', '产业链', '焦点', '实物拆解', '宏观'],
  },
};

const ETF_STATUS_LABELS = {
  submitted: '已提交模拟委托',
  partial: '部分模拟成交',
  filled: '模拟成交完成',
  deferred: '延期',
  expired: '过期',
  cancelled: '撤销',
};

const ETF_REASON_LABELS = {
  signal_expired: '信号过期',
  suspended: '停牌',
  execution_data_missing: '执行资料缺失',
  conservative_limit_no_fill: '涨跌停保守未成交',
  price_deviation_or_tick_limit: '价格偏离或价格单位不符',
  liquidity_inventory_cash_or_risk_cap: '成交量、可卖库存、现金或风险约束',
  security_or_industry_cap_reduced: '证券或行业上限缩减',
  non_positive_momentum: '动量非正',
  insufficient_or_unavailable_history: '可知历史不足',
  historical_eligibility_unknown: '历史资格未确认',
  post_fill_security_cap: '扣费后证券上限',
  post_fill_industry_cap: '扣费后行业上限',
  post_fill_total_risk_cap: '扣费后总风险上限',
  post_fill_cash_cap: '扣费后现金下限',
  simulated_next_session_open: '下一时段开盘价模拟',
  corporate_action_requires_new_plan: '公司行动后须重新规划',
  superseded_by_rebalance: '新调仓计划替换',
};

const STRATEGY_RULES = [
  ['volume_stall', '放量滞涨'],
  ['sma5_close', '跌破 5 日线'],
  ['sma10_close', '跌破 10 日线'],
  ['sma20_close', '跌破 20 日线'],
];
const STRATEGY_RULE_LABELS = Object.fromEntries(STRATEGY_RULES);
const STRATEGY_METRICS_META = [
  ['volume_ratio', '放量倍数', 1.3],
  ['near_high_pct', '距前高上限（%）', 2],
  ['ma_previous_gap_pct', '对照前日距均线上限（%）', 3],
  ['ma_close_gap_pct', '对照当日距均线上限（%）', 2.5],
  ['sell_cost_bps', '每次卖出摩擦（基点）', 10],
];
const STRATEGY_TIME_FORMAT = new Intl.DateTimeFormat('zh-CN', {
  dateStyle: 'medium',
  timeStyle: 'short',
  timeZone: 'Asia/Shanghai',
});

const CONTROL_CHARS_RE = /[\u0000-\u001f\u007f]/;
const SCHEME_RE = /^[a-zA-Z][a-zA-Z0-9+.-]*:/;

function sanitizeUrl(raw) {
  if (typeof raw !== 'string') return undefined;
  const trimmed = raw.trim();
  if (!trimmed || CONTROL_CHARS_RE.test(trimmed)) return undefined;
  if (trimmed.startsWith('//') || trimmed.startsWith('\\\\') || trimmed.startsWith('/\\')) {
    return undefined;
  }
  if (trimmed.startsWith('#') || trimmed.startsWith('/')) return trimmed;
  if (SCHEME_RE.test(trimmed)) {
    const lower = trimmed.toLowerCase();
    if (lower.startsWith('http://') || lower.startsWith('https://')) {
      try {
        const parsed = new URL(trimmed);
        return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? trimmed : undefined;
      } catch {
        return undefined;
      }
    }
    return undefined;
  }
  const firstSlash = trimmed.search(/[/?#]/);
  const head = firstSlash >= 0 ? trimmed.slice(0, firstSlash) : trimmed;
  if (head.includes(':')) return undefined;
  return trimmed;
}

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function safeText(value, fallback = '') {
  return value == null ? fallback : String(value);
}

function formatPct(value) {
  if (value == null || value === '') return '未能确认';
  const num = Number(value);
  return Number.isFinite(num) ? `${(num * 100).toFixed(2)}%` : '未能确认';
}

function formatAmount(value) {
  if (value == null || value === '') return '未能确认';
  const num = Number(value);
  return Number.isFinite(num) ? `${num.toFixed(2)} 元` : '未能确认';
}

function toneFromNumber(value) {
  const num = Number(value);
  if (!Number.isFinite(num) || num === 0) return 'default';
  return num > 0 ? 'up' : 'down';
}

function formatStrategyPercent(value) {
  return typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(2)}%` : '—';
}

function formatStrategyPoints(value) {
  return typeof value === 'number' && Number.isFinite(value) ? (value * 100).toFixed(3) : '—';
}

function formatStrategyRate(value) {
  if (
    value &&
    typeof value.rate === 'number' &&
    Number.isFinite(value.rate) &&
    Number.isInteger(value.events) &&
    Number.isInteger(value.n)
  ) {
    return `${formatStrategyPercent(value.rate)}（${value.events.toLocaleString('zh-CN')} / ${value.n.toLocaleString('zh-CN')}）`;
  }
  if (value?.n === 0) return '—（0 笔可计算）';
  return '—';
}

function formatStrategyInterval(values, formatter) {
  if (!Array.isArray(values) || values.length !== 2 || !values.every((v) => typeof v === 'number' && Number.isFinite(v))) {
    return undefined;
  }
  return `95% 区间 ${formatter(values[0])} 至 ${formatter(values[1])}`;
}

function formatStrategyTime(value) {
  if (value == null) return '—';
  const date = new Date(typeof value === 'number' && value < 1e12 ? value * 1000 : value);
  return Number.isNaN(date.getTime()) ? '—' : STRATEGY_TIME_FORMAT.format(date);
}

function resolveSimulationMode(route = {}) {
  if (route?.page === 'frameworks') return 'frameworks';
  if (route?.page === 'simulation') {
    if (route.simulationView === 'strategies') return 'strategies';
    if (route.simulationView === 'events') return 'events';
    if (route.simulationView === 'scores') return 'scores';
    if (route.simulationView === 'etf-legacy') return 'etf-paper';
    return 'etf-paper';
  }
  if (route?.page === 'workbench' && route?.section === 'etf-paper') return 'etf-paper';
  return 'etf-paper';
}

function buildFrameworksModel({ route, frameworkState = {}, frameworkBot = {}, frameworkEmbedBridge = null }) {
  const slug = route?.frameworkSlug ? safeText(route.frameworkSlug) : null;
  const anchor = route?.frameworkTab ? safeText(route.frameworkTab) : 'overview';
  const catalogItems = asArray(frameworkState?.catalog?.items);
  const bySlug = new Map(catalogItems.filter((item) => item?.slug).map((item) => [String(item.slug), item]));

  const items = [];
  for (const [key, meta] of Object.entries(FRAMEWORK_META)) {
    const item = bySlug.get(key) || {};
    items.push({
      slug: key,
      symbol: meta.symbol,
      domain: meta.domain,
      name: safeText(item.name || meta.name),
      question: safeText(item.question || meta.question),
      chain: [...meta.chain],
      version: item.version != null ? safeText(item.version) : undefined,
      status: item.status ? safeText(item.status) : undefined,
      coverage:
        typeof item.coverage === 'number'
          ? item.coverage
          : item.coverage != null && item.coverage !== '' && Number.isFinite(Number(item.coverage))
            ? Number(item.coverage)
            : null,
      updatedAt: item.updated_at || item.updatedAt ? safeText(item.updated_at || item.updatedAt) : undefined,
    });
  }
  for (const item of catalogItems) {
    const key = safeText(item?.slug);
    if (!key || Object.hasOwn(FRAMEWORK_META, key)) continue;
    items.push({
      slug: key,
      symbol: safeText(item.symbol || key.slice(0, 2).toUpperCase()),
      domain: safeText(item.domain || 'RESEARCH'),
      name: safeText(item.name || key),
      question: safeText(item.question || ''),
      chain: asArray(item.chain).map((part) => safeText(part)),
      version: item.version != null ? safeText(item.version) : undefined,
      status: item.status ? safeText(item.status) : undefined,
      coverage:
        typeof item.coverage === 'number'
          ? item.coverage
          : item.coverage != null && item.coverage !== '' && Number.isFinite(Number(item.coverage))
            ? Number(item.coverage)
            : null,
      updatedAt: item.updated_at || item.updatedAt ? safeText(item.updated_at || item.updatedAt) : undefined,
    });
  }

  const rawStatus = frameworkState?.status;
  let status = rawStatus === 'loading' || rawStatus === 'error' ? rawStatus : 'ready';
  const rawData = frameworkState?.data;
  const matchesSlug = Boolean(slug && rawData?.framework?.slug === slug);

  let detail = null;
  if (slug && matchesSlug) {
    const fw = rawData.framework;
    const snap = rawData.snapshot || {};
    const native = isNativeFramework(fw.slug);
    const rawBase = typeof globalThis.__RWB_BASE_PATH__ === 'string' ? globalThis.__RWB_BASE_PATH__ : '';
    const basePrefix = /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(rawBase) ? rawBase : '';
    const defaultEmbed = `/frameworks-embed/${encodeURIComponent(fw.slug)}/`;
    const rawEmbedUrl = sanitizeUrl(fw.display?.url || defaultEmbed) || defaultEmbed;
    const safeEmbedUrl = rawEmbedUrl.startsWith('/frameworks-embed/') ? `${basePrefix}${rawEmbedUrl}` : rawEmbedUrl;
    const revision = safeText(snap.revision || '');
    detail = {
      slug: safeText(fw.slug),
      name: safeText(fw.name || FRAMEWORK_META[fw.slug]?.name || fw.slug),
      embedUrl: safeEmbedUrl,
      native,
      revision,
      asOf: snap.as_of ? safeText(snap.as_of) : undefined,
      importedAt: fw.display?.imported_at ? safeText(fw.display.imported_at) : undefined,
    };
  } else if (slug && rawData?.framework?.slug && rawData.framework.slug !== slug && status === 'ready') {
    // Route transition guard: never expose a snapshot belonging to another framework.
    status = 'loading';
  }

  let bot = null;
  if (detail?.native) {
    const snapshotRev = detail.revision;
    const boundRevision = safeText(frameworkBot?.revision || snapshotRev);
    const stale = Boolean(frameworkBot?.sessionId && snapshotRev && boundRevision !== snapshotRev);
    const bridgeReady =
      typeof frameworkEmbedBridge?.ready === 'function'
        ? Boolean(frameworkEmbedBridge.ready(detail.slug, snapshotRev))
        : Boolean(frameworkBot?.bridgeReady);
    const rawMessages = asArray(frameworkBot?.detail?.messages || frameworkBot?.messages);
    bot = {
      open: Boolean(frameworkBot?.open),
      mode: frameworkBot?.mode === 'verify' ? 'verify' : 'explain',
      sessionId: frameworkBot?.sessionId ? safeText(frameworkBot.sessionId) : undefined,
      revision: boundRevision,
      bridgeReady,
      busy: Boolean(frameworkBot?.busy),
      error: frameworkBot?.error ? safeText(frameworkBot.error) : undefined,
      errorCode: stale
        ? 'framework_snapshot_changed'
        : frameworkBot?.errorCode
          ? safeText(frameworkBot.errorCode)
          : undefined,
      draft: safeText(frameworkBot?.draft || ''),
      messages: rawMessages.map((msg, idx) => ({
        id: msg?.id != null ? safeText(msg.id) : `fb-msg-${idx}`,
        role: msg?.role === 'user' ? 'user' : 'assistant',
        text: safeText(msg?.text ?? msg?.content ?? ''),
      })),
    };
  }

  return {
    slug,
    anchor,
    status,
    error: frameworkState?.error ? safeText(frameworkState.error) : undefined,
    items,
    detail,
    bot,
  };
}

function buildEtfPaperModel(etfState = {}) {
  const res = etfState?.result || null;
  const gaps = asArray(etfState?.readiness?.gaps || res?.real_chain?.gaps).map((g) => safeText(g));
  const runs = asArray(etfState?.runs).map((run) => ({
    id: safeText(run?.id),
    label: `${safeText(run?.strategy?.strategy_id)} · ${safeText(run?.strategy?.version)} · ${safeText(run?.data_cutoff)}`,
  }));

  let result = null;
  if (res) {
    const lastIntent = asArray(res.events).filter((ev) => ev?.intent).at(-1)?.intent;
    const lots = asArray(res.state?.lots);
    const assetPool = asArray(res.strategy?.asset_pool);

    const metrics = [
      { label: '已确认净值', value: formatAmount(res.curve?.at(-1)?.nav) },
      { label: '现金', value: formatAmount(res.state?.cash) },
      { label: '费用', value: formatAmount(res.state?.fees) },
      {
        label: '费用后收益',
        value: formatPct(res.review?.net_return),
        tone: toneFromNumber(res.review?.net_return),
      },
      {
        label: '费用前收益',
        value: formatPct(res.review?.gross_return),
        tone: toneFromNumber(res.review?.gross_return),
      },
      { label: '回撤', value: formatPct(res.review?.max_drawdown) },
      { label: '换手', value: formatPct(res.review?.turnover) },
      { label: `基准 ${safeText(res.review?.benchmark)}`, value: formatPct(res.review?.benchmark_return) },
      { label: '现金比例', value: formatPct(res.review?.cash_weight) },
      { label: '总风险预算', value: formatPct(res.strategy?.risk_budget), meta: '仓位约束' },
      { label: '单证券上限', value: formatPct(res.strategy?.security_cap), meta: '仓位约束' },
      { label: '现金下限', value: formatPct(res.strategy?.min_cash_weight), meta: '仓位约束' },
    ];

    const positions = assetPool.map((sym) => {
      const symbol = safeText(sym);
      const shares = lots
        .filter((lot) => lot?.symbol === symbol)
        .reduce((sum, lot) => sum + Number(lot?.quantity || 0), 0);
      const reasonCode = lastIntent?.reasons?.[symbol];
      return {
        symbol,
        shares,
        targetWeight: formatPct(lastIntent ? (lastIntent.weights?.[symbol] ?? '0') : null),
        reason: ETF_REASON_LABELS[reasonCode] || (lastIntent ? '按规则裁决' : '尚无有效目标组合'),
      };
    });

    const orders = asArray(res.orders).map((order) => ({
      symbol: safeText(order?.symbol),
      side: order?.side === 'buy' ? 'buy' : 'sell',
      quantity: Number(order?.quantity || 0),
      remaining: Number(order?.remaining || 0),
      status: ETF_STATUS_LABELS[order?.status] || safeText(order?.status),
      reason: ETF_REASON_LABELS[order?.reason] || safeText(order?.reason),
    }));

    result = {
      id: safeText(res.id),
      strategyId: safeText(res.strategy?.strategy_id),
      version: safeText(res.strategy?.version),
      dataSource: safeText(res.data_source),
      dataCutoff: safeText(res.data_cutoff),
      ledgerGapDay: res.ledger_gap?.day ? safeText(res.ledger_gap.day) : undefined,
      missing: asArray(res.missing).map((m) => safeText(m)),
      metrics,
      positions,
      orders,
      fillsCount: asArray(res.fills).length,
      limitations: asArray(res.review?.limitations).map((item) => safeText(item)),
      mechanicalShadowReturn:
        res.mechanical_shadow?.review?.net_return != null
          ? formatPct(res.mechanical_shadow.review.net_return)
          : undefined,
      reconciliationJson: JSON.stringify(
        { events: res.events ?? [], fills: res.fills ?? [], state: res.state ?? {} },
        null,
        2,
      ),
    };
  }

  return {
    readinessGaps: gaps,
    runs,
    selectedRunId: result?.id || (etfState?.selectedRunId ? safeText(etfState.selectedRunId) : undefined),
    result,
  };
}

function buildStrategiesModel(strategyController = null, state = {}) {
  const st = strategyController?.state || state?.strategyValidation || {};
  const datasets = asArray(st.datasets).map((item) => ({
    id: safeText(item?.id),
    name: safeText(item?.name || item?.id),
    sha256: item?.sha256 ? safeText(item.sha256) : undefined,
  }));
  const datasetNameOf = (id) => datasets.find((d) => d.id === id)?.name || safeText(id);

  const runs = asArray(st.runs).map((run) => ({
    id: safeText(run?.id),
    datasetId: safeText(run?.dataset_id),
    datasetName: datasetNameOf(run?.dataset_id),
    horizon: Number(run?.horizon || 0),
    createdAt: formatStrategyTime(run?.created_at),
  }));

  const rawDraft = st.draft || {};
  const draft = {
    dataset_id: safeText(rawDraft.dataset_id),
    rules: asArray(rawDraft.rules).length
      ? asArray(rawDraft.rules).map((r) => safeText(r))
      : STRATEGY_RULES.map(([id]) => id),
    horizon: Number(rawDraft.horizon ?? 5),
    high_window: Number(rawDraft.high_window ?? 20),
    volume_ratio: Number(rawDraft.volume_ratio ?? 1.3),
    near_high_pct: Number(rawDraft.near_high_pct ?? 2),
    ma_previous_gap_pct: Number(rawDraft.ma_previous_gap_pct ?? 3),
    ma_close_gap_pct: Number(rawDraft.ma_close_gap_pct ?? 2.5),
    sell_cost_bps: Number(rawDraft.sell_cost_bps ?? 10),
  };

  let detail = null;
  if (st.detail) {
    const cov = st.detail.coverage;
    const coverageSummary = cov
      ? `行情覆盖 ${safeText(cov.first_market_session, '—')} 至 ${safeText(cov.last_market_session, '—')} · ${safeText(cov.ticker_count, '—')} 只股票 · ${safeText(cov.analysis_days, '—')} 个交易日 · ${safeText(cov.raw_rows, '—')} 条日线`
      : undefined;
    const cfg = st.detail.configuration;
    const configurationRows =
      cfg && typeof cfg === 'object'
        ? [
            {
              label: '策略',
              value: Array.isArray(cfg.rules)
                ? cfg.rules.map((id) => STRATEGY_RULE_LABELS[id] || safeText(id)).join('、')
                : '—',
            },
            { label: '观察期限（交易日）', value: safeText(cfg.horizon, '—') },
            { label: '前高观察期（交易日）', value: safeText(cfg.high_window, '—') },
            ...STRATEGY_METRICS_META.map(([key, label]) => ({
              label,
              value: safeText(cfg[key], '—'),
            })),
          ]
        : undefined;

    detail = {
      id: safeText(st.detail.id),
      datasetName: datasetNameOf(st.detail.dataset_id),
      horizon: Number(st.detail.horizon || 0),
      createdAt: formatStrategyTime(st.detail.created_at),
      rules: asArray(st.detail.rules).map((row) => ({
        id: safeText(row?.id),
        label: STRATEGY_RULE_LABELS[row?.id] || safeText(row?.id),
        signalCount: row?.signal_count == null ? '—' : safeText(row.signal_count),
        downsideRate: formatStrategyRate(row?.downside),
        downsideCi95: formatStrategyInterval(row?.downside?.ci95, formatStrategyPercent),
        saleRate: formatStrategyRate(row?.sale),
        saleCi95: formatStrategyInterval(row?.sale?.ci95, formatStrategyPercent),
        saleMeanPts: formatStrategyPoints(row?.sale?.mean),
        saleCiEffect: formatStrategyInterval(row?.sale?.ci_effect, formatStrategyPoints),
        matchedCount: row?.matched?.n == null ? '—' : safeText(row.matched.n),
        triggerMean: formatStrategyPercent(row?.matched?.trigger_mean),
        controlMean: formatStrategyPercent(row?.matched?.control_mean),
        matchedDiffPts: formatStrategyPoints(row?.matched?.mean),
        matchedCi95: formatStrategyInterval(row?.matched?.ci95, formatStrategyPoints),
      })),
      coverageSummary,
      configurationRows,
    };
  }

  const events = st.events
    ? {
        offset: Number(st.events.offset || 0),
        limit: Number(st.events.limit || 50),
        total: Number(st.events.total || 0),
        items: asArray(st.events.items).map((row) => ({
          date: safeText(row?.date, '—') || '—',
          ticker: safeText(row?.ticker, '—') || '—',
          holdReturn: formatStrategyPercent(row?.hold_return),
          sellAdvantage: formatStrategyPoints(row?.sell_advantage),
          openExecutable:
            row?.open_executable === true
              ? '可按假设成交'
              : row?.open_executable === false
                ? '不可按假设成交'
                : '—',
          controlTicker: safeText(row?.control_ticker, '—') || '—',
          controlReturn: formatStrategyPercent(row?.control_return),
        })),
      }
    : null;

  return {
    stateMeta: {
      loading: Boolean(st.loading),
      busy: Boolean(st.busy),
      error: st.error ? safeText(st.error) : null,
      message: st.message
        ? safeText(st.message)
        : st.busy === 'import'
          ? '正在校验并导入行情…'
          : st.busy
            ? '正在计算策略与相似对照…'
            : null,
    },
    strategies: {
      datasets,
      runs,
      selectedFileName: st.file?.name ? safeText(st.file.name) : undefined,
      draft,
      detailLoading: Boolean(st.detailLoading),
      detail,
      selectedRule: st.selectedRule ? safeText(st.selectedRule) : undefined,
      eventsLoading: Boolean(st.eventsLoading),
      events,
    },
  };
}

function mapEventReferenceItem(record) {
  const payload = record?.payload || record || {};
  return {
    id: safeText(record?.id),
    revision: record?.revision != null ? Number(record.revision) : undefined,
    title: safeText(
      record?.label || payload.title || payload.label || payload.spec?.title || record?.id || '未命名资料',
    ),
    label: record?.label ? safeText(record.label) : payload.label ? safeText(payload.label) : undefined,
    priceRole: payload.price_role || record?.price_role ? safeText(payload.price_role || record.price_role) : undefined,
    role: record?.role || payload.role ? safeText(record.role || payload.role) : undefined,
    indexId: record?.index_id || payload.index_id ? safeText(record.index_id || payload.index_id) : undefined,
    status: record?.status || payload.status ? safeText(record.status || payload.status) : undefined,
    latestAsOf: record?.latest_as_of || payload.latest_as_of ? safeText(record.latest_as_of || payload.latest_as_of) : undefined,
  };
}

function mapEventRecord(record) {
  const p = record?.payload || record || {};
  const res = p.result || p;
  return {
    id: safeText(record?.id),
    revision: record?.revision != null ? Number(record.revision) : undefined,
    title: safeText(p.title || p.spec?.title || res.index_id || record?.id || '未命名'),
    category: p.category ? safeText(p.category) : undefined,
    occursAt: safeText(p.occurs_at || p.start_at || p.start_date || p.occurrence_start || '') || undefined,
    occurrenceStart: p.occurrence_start ? safeText(p.occurrence_start) : undefined,
    occurrenceEnd: p.occurrence_end != null ? safeText(p.occurrence_end) : null,
    datePrecision: p.date_precision ? safeText(p.date_precision) : undefined,
    markets: asArray(p.markets).map((m) => safeText(m)),
    lifecycle: p.lifecycle ? safeText(p.lifecycle) : undefined,
    admission: p.admission ? safeText(p.admission) : undefined,
    status: p.status ? safeText(p.status) : undefined,
    supersededBy: p.superseded_by != null ? safeText(p.superseded_by) : null,
    description: p.description ? safeText(p.description) : undefined,
    firstObserved: p.first_observed ? safeText(p.first_observed) : undefined,
    sourcePublishedAt: p.source_published_at ? safeText(p.source_published_at) : undefined,
    specTitle: p.spec?.title ? safeText(p.spec.title) : undefined,
    indexId: res.index_id ? safeText(res.index_id) : p.index_id ? safeText(p.index_id) : undefined,
    scoreStatus: res.status ? safeText(res.status) : undefined,
    researchScore: res.research_score !== undefined ? res.research_score : null,
  };
}

function buildEventLabModel(mode, eventResearch = null, callbacks = {}) {
  const el = eventResearch?.eventLab || eventResearch || {};
  const st = el.state || el || {};
  const view = mode === 'scores' ? 'scores' : 'studies';
  const rawItems = asArray(st.data?.items);
  const rawStudyDraft = st.studyDraft || {};
  const schedSource = safeText(st.scheduleSource || st.sources?.[0]?.id || '');
  const activeSchedObj = asArray(st.sources).find((s) => s?.id === schedSource);
  const schedDraftRaw = st.scheduleDrafts?.[schedSource] || activeSchedObj?.schedule?.payload || {};

  let detail = null;
  if (st.detail) {
    const dv = st.detail.payload || st.detail || {};
    const kind = st.detailKind || 'result';
    const summaryObj = dv.summary;
    const summaryRows =
      summaryObj && typeof summaryObj === 'object'
        ? Object.entries(summaryObj).map(([rule, stat]) => ({
            rule: safeText(rule),
            ruleLabel: '',
            n: Number(stat?.n || 0),
            mean: typeof stat?.mean === 'number' ? stat.mean : null,
            median: typeof stat?.median === 'number' ? stat.median : null,
            down: Number(stat?.down || 0),
          }))
        : undefined;
    const validRunId = /^[a-f0-9]{32}$/.test(safeText(st.detail.id));
    detail = {
      id: st.detail.id ? safeText(st.detail.id) : undefined,
      revision: st.detail.revision != null ? Number(st.detail.revision) : undefined,
      kind,
      title: safeText(dv.spec?.title || dv.title || dv.label || '研究证据与结果'),
      validationStatus: dv.validation?.status ? safeText(dv.validation.status) : undefined,
      calendarBasis: dv.calendar_basis ? safeText(dv.calendar_basis) : undefined,
      event: ['event_detail', 'event_historical'].includes(kind) ? mapEventRecord(st.detail) : undefined,
      summaryRows,
      historyRuns:
        kind === 'study_history' && Array.isArray(st.detail.items)
          ? st.detail.items.map((run) => {
              const rp = run?.payload || run || {};
              return {
                id: safeText(run?.id),
                label: safeText(rp.created_at || rp.status || '已保存研究结果'),
              };
            })
          : undefined,
      versions:
        kind === 'event_versions'
          ? asArray(st.detail.items).map((ver) => {
              const vp = ver?.payload || ver || {};
              return {
                revision: Number(ver?.revision || 0),
                title: safeText(vp.title || ver?.id || '未命名'),
                revisionReason: vp.revision_reason ? safeText(vp.revision_reason) : undefined,
              };
            })
          : undefined,
      splitChildren:
        kind === 'event_split'
          ? asArray(st.detail.children).map((child) => {
              const cp = child?.payload || child || {};
              return {
                id: safeText(child?.id),
                title: safeText(cp.title || child?.id || '未命名'),
                revision: Number(child?.revision || 0),
              };
            })
          : undefined,
      exportJsonHref:
        dv.study_id && validRunId
          ? `/api/research/event-studies/runs/${safeText(st.detail.id)}/export?format=json`
          : undefined,
      exportCsvHref:
        dv.study_id && validRunId
          ? `/api/research/event-studies/runs/${safeText(st.detail.id)}/export?format=csv`
          : undefined,
      canContinueSource: Boolean(
        dv.state === 'completed' &&
          dv.checkpoint &&
          (dv.checkpoint.next_page != null || dv.checkpoint.next_offset != null),
      ),
      rawJson: JSON.stringify(st.detail, null, 2),
    };
  }

  const evCallbacks = callbacks?.eventLab && typeof callbacks.eventLab === 'object' ? callbacks.eventLab : callbacks || {};

  return {
    view,
    title: view === 'scores' ? '六维评分' : '事件与日历研究',
    loading: Boolean(st.loading),
    busy: Boolean(st.busy),
    error: st.error ? safeText(st.error) : null,
    message: st.message ? safeText(st.message) : null,
    views: [
      { id: 'timeline', label: '事件时间线', href: '#/intel/timeline', active: false },
      { id: 'studies', label: '事件与日历研究', href: '#/simulation/events', active: view === 'studies' },
      { id: 'scores', label: '六维评分', href: '#/simulation/scores', active: view === 'scores' },
    ],
    filters: {
      period: safeText(st.filters?.period || 'future'),
      market: safeText(st.filters?.market || ''),
      category: safeText(st.filters?.category || ''),
      start: safeText(st.filters?.start || ''),
      end: safeText(st.filters?.end || ''),
      q: safeText(st.filters?.q || ''),
    },
    rows: rawItems.map(mapEventRecord),
    selectedIds: asArray(st.selected).map((id) => safeText(id)),
    hasMore: Boolean(st.data?.next_cursor),
    sources: asArray(st.sources).map((s) => ({
      id: safeText(s?.id),
      name: s?.name ? safeText(s.name) : undefined,
      label: s?.label ? safeText(s.label) : undefined,
      enabled: Boolean(s?.enabled),
      requiresCredentials: Boolean(s?.requires_credentials || s?.requires_token),
      coverageEnd: s?.coverage_end ? safeText(s.coverage_end) : undefined,
      schedule: s?.schedule
        ? {
            revision: s.schedule.revision != null ? Number(s.schedule.revision) : undefined,
            enabled: Boolean(s.schedule.enabled),
            intervalHours:
              s.schedule.interval_hours != null ? Number(s.schedule.interval_hours) : undefined,
          }
        : undefined,
    })),
    scheduleSource: schedSource,
    scheduleDraft: {
      expectedRevision:
        schedDraftRaw.expected_revision != null ? Number(schedDraftRaw.expected_revision) : undefined,
      enabled: Boolean(schedDraftRaw.enabled),
      intervalHours:
        schedDraftRaw.interval_hours != null
          ? Number(schedDraftRaw.interval_hours)
          : ['gdelt', 'ucdp'].includes(schedSource)
            ? 1
            : 24,
    },
    indices: asArray(st.indices).map((idx) => ({
      value: safeText(idx?.id ?? idx?.value),
      label: safeText(idx?.name ?? idx?.label ?? idx?.id),
    })),
    bundles: asArray(st.bundles)
      .filter((record) => (record?.payload || record)?.price_role !== 'proxy')
      .map(mapEventReferenceItem),
    freezes: asArray(st.freezes).map(mapEventReferenceItem),
    sourceChoices: asArray(st.sourceChoices).map((choice) => ({
      kind: ['prices', 'calendar', 'native'].includes(choice?.kind) ? choice.kind : 'prices',
      sessionId: safeText(choice?.session_id ?? choice?.sessionId),
      datasetId: safeText(choice?.dataset_id ?? choice?.datasetId),
      title: safeText(choice?.title),
      indexId: choice?.index_id || choice?.indexId ? safeText(choice.index_id ?? choice.indexId) : undefined,
      nativeKind: choice?.native_kind || choice?.nativeKind ? safeText(choice.native_kind ?? choice.nativeKind) : undefined,
    })),
    choices: {
      calendars: asArray(st.choices?.calendars).map(mapEventReferenceItem),
      proxies: asArray(st.choices?.proxies).map(mapEventReferenceItem),
      prices: asArray(st.choices?.prices).map(mapEventReferenceItem),
      inputs: asArray(st.choices?.inputs).map(mapEventReferenceItem),
      validations: asArray(st.choices?.validations).map(mapEventReferenceItem),
    },
    families: st.families && typeof st.families === 'object' ? st.families : {},
    studyDraft: {
      familyId: safeText(rawStudyDraft.family_id ?? rawStudyDraft.familyId ?? 'event-calendar-v1'),
      title: safeText(rawStudyDraft.title ?? ''),
      indexId: safeText(rawStudyDraft.index_id ?? rawStudyDraft.indexId ?? ''),
      bundleId: safeText(rawStudyDraft.bundle_id ?? rawStudyDraft.bundleId ?? ''),
      role: safeText(rawStudyDraft.role ?? 'calendar_overlay'),
      family: safeText(rawStudyDraft.family ?? 'holiday'),
      rule: safeText(rawStudyDraft.rule ?? ''),
      direction: safeText(rawStudyDraft.direction ?? '1'),
      freezeId: safeText(rawStudyDraft.freeze_id ?? rawStudyDraft.freezeId ?? ''),
    },
    studySelection: asArray(st.studySelection).map((id) => safeText(id)),
    validationBatches: asArray(st.validationBatches).map(mapEventReferenceItem),
    detail,
    onFilterChange: evCallbacks.onFilterChange,
    onApplyFilters: evCallbacks.onApplyFilters,
    onSelectEvent: evCallbacks.onSelectEvent,
    onOpenEventDetail: evCallbacks.onOpenEventDetail,
    onConfirmEvent: evCallbacks.onConfirmEvent,
    onRejectEvent: evCallbacks.onRejectEvent,
    onFreezeEvent: evCallbacks.onFreezeEvent,
    onOpenCoverage: evCallbacks.onOpenCoverage,
    onLoadMore: evCallbacks.onLoadMore,
    onCreateEvent: evCallbacks.onCreateEvent,
    onMergeEvents: evCallbacks.onMergeEvents,
    onReviseEvent: evCallbacks.onReviseEvent,
    onSplitEvent: evCallbacks.onSplitEvent,
    onViewEventVersions: evCallbacks.onViewEventVersions,
    onViewEventVersion: evCallbacks.onViewEventVersion,
    onViewLatestEvent: evCallbacks.onViewLatestEvent,
    onRefreshSource: evCallbacks.onRefreshSource,
    onSelectScheduleSource: evCallbacks.onSelectScheduleSource,
    onSaveSchedule: evCallbacks.onSaveSchedule,
    onContinueSource: evCallbacks.onContinueSource,
    onStudyDraftChange: evCallbacks.onStudyDraftChange,
    onCreateStudy: evCallbacks.onCreateStudy,
    onImportStudySource: evCallbacks.onImportStudySource,
    onAnalyzeStudy: evCallbacks.onAnalyzeStudy,
    onPreflightStudy: evCallbacks.onPreflightStudy,
    onViewStudyDetail: evCallbacks.onViewStudyDetail,
    onViewStudyHistory: evCallbacks.onViewStudyHistory,
    onViewStudyRun: evCallbacks.onViewStudyRun,
    onToggleStudySelection: evCallbacks.onToggleStudySelection,
    onSealStudies: evCallbacks.onSealStudies,
    onEvaluateBatch: evCallbacks.onEvaluateBatch,
    onRunStudy: evCallbacks.onRunStudy,
    onViewScoreDetail: evCallbacks.onViewScoreDetail,
    onCloseDetail: evCallbacks.onCloseDetail,
    onSubmitAction: evCallbacks.onSubmitAction,
  };
}

export function simulationWorkspaceModel({
  route = {},
  state = {},
  frameworkState = {},
  frameworkBot = {},
  frameworkEmbedBridge = null,
  strategyController = null,
  eventResearch = null,
  etfState = {},
  notices = [],
  callbacks = {},
} = {}) {
  const mode = resolveSimulationMode(route);
  const cb = callbacks && typeof callbacks === 'object' ? callbacks : {};

  let title = 'ETF 策略模拟';
  let subtitle = '固定 63 交易日正动量、周频调仓、最多 3 个标的。规则待研究验证。';
  if (mode === 'frameworks') {
    const slug = route?.frameworkSlug ? safeText(route.frameworkSlug) : '';
    title = slug
      ? safeText(frameworkState?.data?.framework?.name || FRAMEWORK_META[slug]?.name || '框架详情')
      : '研究框架';
    subtitle = '把核心问题、因果链、支持与反证、数据缺口组织成可重复验证的研究工作区。';
  } else if (mode === 'strategies') {
    title = '策略验证';
    subtitle = '用冻结行情研究卖出规则及相似对照。研究结果仅用于历史分析。';
  } else if (mode === 'events') {
    title = '事件与日历研究';
    subtitle = '预先固定窗口：节假日前后1／5／10交易日；月、季、年边界前后1／5日。失败及弃用试验同样留档。';
  } else if (mode === 'scores') {
    title = '六维评分';
    subtitle = '趋势、广度、情绪、资金、估值、风险六维等权；首版预测期为20交易日。事件修正合计限±5分。';
  }

  const frameworks =
    mode === 'frameworks'
      ? buildFrameworksModel({ route, frameworkState, frameworkBot, frameworkEmbedBridge })
      : null;

  const etfPaper = mode === 'etf-paper' ? buildEtfPaperModel(etfState) : null;
  const strategyBuilt = mode === 'strategies' ? buildStrategiesModel(strategyController, state) : null;
  const eventLab =
    mode === 'events' || mode === 'scores' ? buildEventLabModel(mode, eventResearch, cb) : null;

  const loading =
    mode === 'frameworks'
      ? Boolean(frameworks?.status === 'loading')
      : mode === 'strategies'
        ? Boolean(strategyBuilt?.stateMeta.loading)
        : mode === 'events' || mode === 'scores'
          ? Boolean(eventLab?.loading)
          : Boolean(state?.workbenchBusy);

  const busy =
    mode === 'frameworks'
      ? Boolean(frameworks?.bot?.busy)
      : mode === 'strategies'
        ? Boolean(strategyBuilt?.stateMeta.busy)
        : mode === 'events' || mode === 'scores'
          ? Boolean(eventLab?.busy)
          : Boolean(state?.workbenchBusy);

  const error =
    mode === 'strategies'
      ? strategyBuilt?.stateMeta.error || null
      : mode === 'frameworks'
        ? frameworks?.status === 'error' && frameworks?.error
          ? frameworks.error
          : null
        : mode === 'etf-paper' && state?.error
          ? safeText(state.error)
          : null;

  const message =
    mode === 'strategies'
      ? strategyBuilt?.stateMeta.message || null
      : mode === 'etf-paper' && state?.success
        ? safeText(state.success)
        : null;

  return {
    mode,
    title,
    subtitle,
    notices: asArray(notices).map((item, idx) => ({
      id: item?.id ? safeText(item.id) : `sim-notice-${idx}`,
      tone: ['info', 'success', 'warning', 'error'].includes(item?.tone) ? item.tone : 'info',
      text: safeText(item?.text),
    })),
    loading,
    busy,
    error,
    message,
    frameworks,
    etfPaper,
    strategies: strategyBuilt ? strategyBuilt.strategies : null,
    eventLab,
    onRefresh: cb.onRefresh,
    onFrameworkRetry: cb.onFrameworkRetry,
    onFrameworkAnchor: cb.onFrameworkAnchor,
    onFrameworkBotOpen: cb.onFrameworkBotOpen,
    onFrameworkBotClose: cb.onFrameworkBotClose,
    onFrameworkBotDraftChange: cb.onFrameworkBotDraftChange,
    onFrameworkBotSubmit: cb.onFrameworkBotSubmit,
    onFrameworkBotVerify: cb.onFrameworkBotVerify,
    onBindFrameworkIframe: cb.onBindFrameworkIframe,
    onEtfReplaySubmit: cb.onEtfReplaySubmit,
    onEtfSelectRun: cb.onEtfSelectRun,
    onStrategySelectFile: cb.onStrategySelectFile,
    onStrategyImport: cb.onStrategyImport,
    onStrategyDraftChange: cb.onStrategyDraftChange,
    onStrategyRun: cb.onStrategyRun,
    onStrategyReload: cb.onStrategyReload,
    onStrategySelectRun: cb.onStrategySelectRun,
    onStrategySelectRule: cb.onStrategySelectRule,
    onStrategyEventsPage: cb.onStrategyEventsPage,
  };
}
