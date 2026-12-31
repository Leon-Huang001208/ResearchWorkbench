import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import {
  intelNavTabs,
  intelWorkspaceModel,
  projectAihot,
  projectDiscovery,
  projectDossiers,
  projectHot,
  projectIntelFeed,
  projectSearch,
  projectTimelineEventLab,
  resolveIntelView,
  sanitizeIntelHref,
} from '../../app/research_web/ui/intel-bridge.mjs';
import { parseRoute } from '../../app/research_web/ui/core.mjs';

const root = new URL('../../', import.meta.url);
const read = (relPath) => fs.readFileSync(new URL(relPath, root), 'utf8');
const listTsUnder = (relDir) => {
  const out = [];
  const walk = (dirUrl, prefix) => {
    const entries = fs.readdirSync(dirUrl, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name));
    for (const entry of entries) {
      const rel = `${prefix}/${entry.name}`;
      if (entry.isDirectory()) walk(new URL(`${rel}/`, root), rel);
      else if (entry.name.endsWith('.ts') || entry.name.endsWith('.tsx')) out.push(rel);
    }
  };
  const baseUrl = new URL(`${relDir}/`, root);
  if (fs.existsSync(baseUrl)) walk(baseUrl, relDir);
  return out;
};
const INTEL_SPLIT_FILES = [
  'app/research_web/ui_frontend/src/IntelWorkspace.tsx',
  'app/research_web/ui_frontend/src/IntelNewsWorkspace.tsx',
  'app/research_web/ui_frontend/src/IntelResearchWorkspace.tsx',
  'app/research_web/ui_frontend/src/IntelCalendarWorkspace.tsx',
  'app/research_web/ui_frontend/src/IntelLegacyViews.tsx',
  ...listTsUnder('app/research_web/ui_frontend/src/intel'),
];
const readAllIntelTsx = () => INTEL_SPLIT_FILES.map((rel) => read(rel)).join('\n');

test('resolveIntelView and intelNavTabs map all Domain 1 routes cleanly', () => {
  assert.equal(resolveIntelView(parseRoute('#/intel/overview')), 'discovery');
  assert.equal(resolveIntelView(parseRoute('#/intel/events')), 'discovery');
  assert.equal(resolveIntelView({ page: 'intel', intelTab: 'overview' }), 'intel');
  assert.equal(resolveIntelView(parseRoute('#/intel/discovery')), 'discovery');
  assert.equal(resolveIntelView(parseRoute('#/intel/hot')), 'hot');
  assert.equal(resolveIntelView(parseRoute('#/intel/signals')), 'dossiers');
  assert.equal(resolveIntelView(parseRoute('#/assets?view=dossiers')), 'dossiers');
  assert.equal(resolveIntelView(parseRoute('#/intel/timeline')), 'timeline');
  assert.equal(resolveIntelView(parseRoute('#/intel/search?kind=news')), 'search');
  assert.equal(resolveIntelView(parseRoute('#/aihot/daily')), 'aihot');
  assert.equal(resolveIntelView(parseRoute('#/aihot/hot')), 'aihot');

  const intelTabsOut = intelNavTabs('discovery', parseRoute('#/intel/discovery'));
  assert.deepEqual(
    intelTabsOut.map((t) => [t.id, t.label, t.href]),
    [
      ['discovery', '实时资讯', '#/intel/discovery'],
      ['search', '研究洞察', '#/intel/search'],
      ['chain', '产业图谱', '#/intel/chain'],
      ['timeline', '财经日历', '#/intel/timeline'],
    ],
  );
  assert.equal(intelTabsOut.find((t) => t.id === 'discovery')?.active, true);
  assert.equal(intelTabsOut.some((t) => t.id === 'hot'), false);
  assert.ok(intelTabsOut.some((t) => t.id === 'timeline' && t.href === '#/intel/timeline'));

  const hotTabsOut = intelNavTabs('hot', parseRoute('#/intel/hot'));
  assert.equal(hotTabsOut.find((t) => t.id === 'hot')?.active, true);

  const assetDossierTabs = intelNavTabs('dossiers', parseRoute('#/assets?view=dossiers'));
  assert.equal(assetDossierTabs.find((t) => t.id === 'assets')?.active, true);
  assert.equal(intelNavTabs('aihot', parseRoute('#/aihot/daily')).length, 0);
});

for (const href of ['#/assets', '#/assets/search']) {
  test(`legacy dossier model highlights only its originating asset tab ${href}`, () => {
    const model = intelWorkspaceModel({ route: parseRoute(`${href}?view=dossiers`) });
    assert.equal(model.view, 'dossiers');
    assert.deepEqual(model.navTabs.filter((tab) => tab.active).map((tab) => tab.href), [href]);
  });
}

test('intelWorkspaceModel projects all intel feed sub-tabs and detail drawers', () => {
  const overviewModel = intelWorkspaceModel({
    route: { page: 'intel', intelTab: 'overview' },
    intelController: {
      state: {
        tab: 'overview',
        query: 'AI',
        impact: 'high',
        group: 'tech',
        category: 'all',
        limit: 20,
        detailId: 'ev-1',
        detailKind: 'event',
        detail: {
          event: {
            id: 'ev-1',
            title: 'AI 算力资本开支扩张',
            impact: 'high',
            credibility: 'high',
            first_public_at: '2026-10-12T08:00:00Z',
            last_change: '多家云厂商上调全年指引',
            extraction: {
              new_facts: [{ text: 'Q3 资本开支同比 +45%', quote: 'Capex grew 45% YoY' }],
            },
          },
          explanation: { text: '上游光模块需求同步改善。' },
          articles: [{ source: '财联社', received_at: '2026-10-12', url: 'https://example.com/a', content: '原文摘要' }],
          revisions: [{ revision: 2, change_reason: '补充指引', updated_at: '2026-10-12' }],
        },
        entries: {
          overview: {
            loading: false,
            error: '',
            data: {
              as_of: '2026-10-12T09:00:00Z',
              cache_stale: true,
              logics: [{ id: 'tech', name: '科技' }],
              reading: [
                { id: 'ev-1', title: 'AI 算力资本开支扩张', groups: ['tech'], impact: 'high' },
                { id: 'ev-2', title: '传统基建跟踪', groups: ['infra'] },
              ],
              challenges: [{ id: 'ev-1', title: 'AI 算力资本开支扩张' }],
              potential: [{ id: 'ev-3', title: '潜在需求拐点' }],
              trading: [{ name: '光模块', support_level: '高', summary: '成交放大', counter_ids: ['ev-1'] }],
            },
            stories: {
              stories: [{ id: 'st-1', title: 'AI 基础设施主线', why_now: '订单验证', timeline: [{ at: '2026-10-10', event_id: 'ev-1', title: '事件1' }] }],
            },
          },
        },
      },
    },
  });

  assert.equal(overviewModel.view, 'intel');
  assert.equal(overviewModel.intel.tab, 'overview');
  assert.equal(overviewModel.intel.cacheStale, true);
  assert.equal(overviewModel.intel.events.length, 1);
  assert.equal(overviewModel.intel.events[0].isCounter, true);
  assert.equal(overviewModel.intel.tradingFocus[0].confidenceScore, 75);
  assert.equal(overviewModel.intel.detail.id, 'ev-1');
  assert.equal(overviewModel.intel.detail.extractions[0].items[0].quote, 'Capex grew 45% YoY');

  const reports = projectIntelFeed(
    {
      tab: 'research-reports',
      entries: {
        'research-reports': {
          offset: 20,
          data: { total: 45, items: [{ id: 'rep-1', title: '半导体月报', source: '券商', processing: { status: 'complete' } }] },
        },
      },
    },
    parseRoute('#/intel/research-reports'),
  );
  assert.equal(reports.reports.length, 1);
  assert.equal(reports.reports[0].statusLabel, '处理完成');

  const radar = projectIntelFeed(
    {
      tab: 'investment-news',
      industry: 'semi',
      entries: {
        'investment-news': {
          data: {
            industries: [{ key: 'semi', name: '半导体', items: [{ id: 'n1', title: '晶圆扩产', url: 'https://example.com/n1' }] }],
          },
        },
      },
    },
    parseRoute('#/intel/investment-news'),
  );
  assert.equal(radar.articles.length, 1);
  assert.equal(radar.articles[0].url, 'https://example.com/n1');

  const wsc = projectIntelFeed({
    tab: 'wsc',
    entries: { wsc: { data: { items: [{ id: 'w1', title: '快讯1' }], has_more: true } } },
  });
  assert.equal(wsc.hasMoreWsc, true);
  assert.equal(wsc.articles[0].source, '华尔街见闻');

  const social = projectIntelFeed({
    tab: 'social',
    platform: 'x',
    account: '1',
    entries: {
      social: {
        data: {
          accounts: [{ id: 1, name: 'AnalystA', platform: 'x' }],
          posts: [{ id: 'p1', platform: 'x', account_id: 1, author: 'AnalystA', text: 'GPU demand strong' }],
        },
      },
    },
  });
  assert.equal(social.articles.length, 1);

  const eventsTab = projectIntelFeed({ tab: 'events', entries: {} });
  assert.equal(eventsTab.tab, 'events');
  assert.doesNotThrow(() => JSON.stringify(overviewModel));
});

test('intelWorkspaceModel projects discovery view including drawers and material selection', () => {
  const theme = {
    id: 'ai-capex',
    name: 'AI 算力',
    title: '算力需求是否持续？',
    category: '科技',
    source_kind: 'event',
    publisher: '数据源A',
    published_at: '2026-10-12',
    counter: ['电力瓶颈'],
    invalidation: ['资本开支下修'],
    chain: [{ title: '芯片', reason: '订单增长' }],
    materials: [{ id: 'm1', title: '事件包1', url: 'https://example.com/m1', revision: 2 }],
  };
  const model = intelWorkspaceModel({
    route: parseRoute('#/intel/discovery'),
    discoveryController: {
      state: {
        horizon: 'medium',
        view: 'events',
        query: '',
        publisher: '',
        selected: 'ai-capex',
        tab: 'evidence',
        chain: 0,
        feed: { feed_id: 'f1', news: [], events: [theme] },
        drawer: { kind: 'research', key: 'f1:medium:ai-capex', theme },
        researchDrafts: {
          'f1:medium:ai-capex': {
            key: 'f1:medium:ai-capex',
            theme_id: 'ai-capex',
            target_mode: 'claw',
            question: '分析景气持续性',
            material_ids: ['m1'],
            request_id: 'req-1',
            selection_ready: true,
            prepared: { handoff_id: 'ho-1', state: 'snapshot_ready', session_id: 'sess-1' },
          },
        },
        trackDrafts: {},
        handoffs: [{ handoff_id: 'ho-1', title: 'AI 算力', state: 'snapshot_ready', target_mode: 'claw' }],
      },
    },
  });

  assert.equal(model.view, 'discovery');
  assert.equal(model.discovery.feedView, 'events');
  assert.equal(model.discovery.themes.length, 1);
  assert.equal(model.discovery.drawer.kind, 'research');
  assert.equal(model.discovery.drawer.researchDraft.targetMode, 'claw');
  assert.equal(model.discovery.drawer.researchDraft.prepared.handoffId, 'ho-1');

  const trackModel = projectDiscovery({
    horizon: 'short',
    view: 'news',
    feed: { feed_id: 'f2', news: [{ ...theme, source_kind: 'news' }], events: [] },
    drawer: { kind: 'tracking', key: 'k-track', theme },
    trackDrafts: {
      'k-track': {
        key: 'k-track',
        theme_id: 'ai-capex',
        condition: '每日检查公告',
        frequency: 'weekly',
        time: '09:00',
        selection_ready: true,
        saved: { id: 'tr-1', enabled: true, version: 3 },
      },
    },
  });
  assert.equal(trackModel.drawer.kind, 'tracking');
  assert.equal(trackModel.drawer.trackDraft.saved.enabled, true);
  assert.equal(trackModel.drawer.trackDraft.saved.version, 3);
});

test('intelWorkspaceModel projects hot workspace across events, briefs, research, follows, plans', () => {
  const briefId = '11111111-1111-4111-8111-111111111111';
  const model = intelWorkspaceModel({
    route: parseRoute('#/intel/hot?view=events'),
    hotController: {
      state: {
        view: 'events',
        status: { state: 'initialized', model: 'ready' },
        config: { timezone: 'Asia/Shanghai' },
        channels: [{ channel_id: 'macro', version: 2, config: { name: '宏观', topics: ['利率'] } }],
        events: [
          {
            id: 'ev-hot-1',
            title: '央行逆回购操作',
            revision: 1,
            observedAt: '2026-10-12T01:00:00Z',
            judgment: { relevance: 9, importance: 8, heat: 7, informationIncrement: 6, reason: '流动性变化' },
            ruleEvidence: { reportCount: 3 },
          },
        ],
        detail: {
          canonicalId: 'ev-hot-1',
          requestedId: 'ev-hot-1',
          title: '央行逆回购操作',
          revision: 1,
          occurredAt: '2026-10-12T01:00:00Z',
          judgments: [{ channelId: 'macro', judgment: { relevance: 9, importance: 8, heat: 7, informationIncrement: 6, reason: 'ok', limitations: [] } }],
          reports: [{ materialId: 'mat-1', title: '报道A', url: 'https://example.com/hot-a', revision: 1 }],
          reportOffset: 0,
          materialCount: 1,
          history: [],
          links: [],
        },
        selectedMaterialIds: ['mat-1'],
        brief: {
          briefId,
          version: 1,
          contentHash: 'abc123',
          payload: {
            timezone: 'Asia/Shanghai',
            cutoff: '2026-10-12T02:00:00Z',
            channel: { channel_id: 'macro', version: 2 },
            limitations: ['仅包含公开来源'],
            events: [],
          },
        },
        follows: [{ followId: 'f1', version: 1, config: { kind: 'channel', target: 'macro', name: '宏观跟踪', enabled: true } }],
        plans: [{ planId: 'p1', version: 1, config: { name: '日简报', enabled: false }, nextDueAt: '2026-10-13T00:00:00Z' }],
        sources: [{ id: 'rss-1', operator: '央行官网', enabled: true, collection_state: 'scheduled' }],
        researchRows: [
          {
            runId: 'run-1',
            title: '流动性专题',
            runState: 'completed',
            deliveryState: 'completed',
            stateVerified: true,
            artifacts: [{ id: 'a1', name: 'report.md', url: '/api/research/sessions/s1/files/a1/download', verified: true }],
          },
        ],
      },
    },
  });

  assert.equal(model.view, 'hot');
  assert.equal(model.hot.events.length, 1);
  assert.equal(model.hot.detail.reports[0].materialId, 'mat-1');
  assert.equal(model.hot.brief.briefId, briefId);
  assert.equal(model.hot.follows.length, 1);
  assert.equal(model.hot.plans.length, 1);
  assert.equal(model.hot.researchRows[0].artifacts[0].url, '/api/research/sessions/s1/files/a1/download');
});

test('intelWorkspaceModel projects dossiers for both #/intel/signals and #/assets?view=dossiers', () => {
  const signalsModel = intelWorkspaceModel({
    route: parseRoute('#/intel/signals'),
    dossierController: {
      state: {
        mode: 'signals',
        query: '芯片',
        signalKind: 'opportunity',
        signals: [
          { id: 'sig-1', dossier_id: 'dos-1', title: '芯片产能紧张', signal_type: 'opportunity', state: 'open', body: '交期拉长' },
          { id: 'sig-2', dossier_id: 'dos-2', title: '消费疲软', signal_type: 'risk', state: 'open', body: '需求放缓' },
        ],
        coverage: { accepted: 2, evidence_total: 2, as_of: '2026-10-12', eligible: true },
      },
    },
  });
  assert.equal(signalsModel.view, 'dossiers');
  assert.equal(signalsModel.dossiers.mode, 'signals');
  assert.equal(signalsModel.dossiers.signals.length, 1);
  assert.equal(signalsModel.dossiers.signals[0].id, 'sig-1');

  const dossierModel = projectDossiers(
    {
      mode: 'dossiers',
      id: 'dos-1',
      items: [{ id: 'dos-1', title: '中芯国际档案', revision: 4, subject: { kind: 'company', key: '688981.SH', label: '中芯国际' } }],
      detail: {
        id: 'dos-1',
        title: '中芯国际档案',
        revision: 4,
        tracking: { enabled: false, eligible: true },
        records: [{ id: 'rec-1', kind: 'opinion', state: 'supported', title: '产能利用率回升', body: '环比提升' }],
        evidence: [{ id: 'ev-1', title: '季报快照', sha256: 'deadbeef' }],
        links: [{ id: 'lk-1', title: '深度报告', source_mode: 'fingpt', source_session_id: 'sess-1', state: 'available' }],
      },
      preview: { state: 'available', content: '证据正文内容' },
    },
    parseRoute('#/assets?view=dossiers&dossier=dos-1'),
  );
  assert.equal(dossierModel.mode, 'dossiers');
  assert.equal(dossierModel.detail.links[0].sessionHref, '#/fingpt?session=sess-1');
  assert.equal(dossierModel.preview.content, '证据正文内容');
});

test('intelWorkspaceModel projects timeline EventLabSectionProps, search, and aihot', () => {
  const timelineModel = intelWorkspaceModel({
    route: parseRoute('#/intel/timeline'),
    eventResearch: {
      state: {
        loading: false,
        busy: false,
        filters: { period: 'future', market: 'CN', category: 'macro', q: '' },
        selected: ['e1'],
        data: {
          items: [{ id: 'e1', revision: 1, payload: { title: 'FOMC 议息', markets: ['US'], occurrence_start: '2026-11-01', admission: 'confirmed' } }],
        },
        sources: [{ id: 'fed_fomc', name: '美联储 FOMC', enabled: true }],
      },
    },
  });
  assert.equal(timelineModel.view, 'timeline');
  assert.equal(timelineModel.eventLab.view, 'timeline');
  assert.equal(timelineModel.eventLab.rows[0].title, 'FOMC 议息');
  assert.deepEqual(timelineModel.eventLab.selectedIds, ['e1']);

  const searchModel = intelWorkspaceModel({
    route: parseRoute('#/intel/search?kind=research'),
    catalog: {
      dataCatalog: {
        capabilities: [{ id: 'search_research', description: '研报检索', source_count: 2, callable_source_count: 1 }],
        bindings: [{ capability_id: 'search_research', source_id: 'wind' }],
        sources: [{ id: 'wind', name: 'Wind', readiness: { callable: true } }],
      },
    },
    workbench: {
      queryDraft: { source: 'unavailable-source', parameters: { query: '算力', limit: 30 } },
      queries: [{ section: 'industry', session_id: 'wb-sess-1', status: 'completed', created_at: 10, dataset: { dataset_id: 'ds-1', provider: 'Wind', row_count: 12 } }],
    },
  });
  assert.equal(searchModel.view, 'search');
  assert.equal(searchModel.search.kind, 'industry');
  assert.equal(searchModel.search.selectedSource, 'auto');
  assert.equal(searchModel.search.sourceFallbackNotice, true);
  assert.equal(searchModel.search.handoffSessionId, 'wb-sess-1');
  assert.deepEqual(searchModel.search.handoffDatasetIds, ['ds-1']);

  const aihotDaily = projectAihot(
    {
      tab: 'daily',
      kind: 'daily',
      date: '2026-10-12',
      outlineOpen: true,
      editions: [{ key: '2026-10-12', title: '10月12日 AI 日报' }],
      openMonths: new Map([['2026-10', true]]),
      report: {
        key: '2026-10-12',
        lead: { title: 'AI 日报头条', leadParagraph: '导读内容' },
        sections: [{ label: '模型发布', items: [{ itemId: 'it-1', title: '新模型发布', sourceName: '官方' }] }],
        flashes: [{ itemId: 'fl-1', title: '快讯一条' }],
      },
    },
    parseRoute('#/aihot/daily'),
  );
  assert.equal(aihotDaily.tab, 'daily');
  assert.equal(aihotDaily.outlineOpen, true);
  assert.deepEqual(aihotDaily.openMonths, ['2026-10']);
  assert.equal(aihotDaily.report.pages[0].items[0].href, '#/aihot/item/it-1');

  const aihotHot = projectAihot(
    {
      tab: 'hot',
      hot: {
        entries: [{ rank: 1, heat: 98.6, story: { publicId: '11111111-1111-4111-8111-111111111111', title: '热点第一' }, participants: [{ name: '机构A' }] }],
      },
    },
    parseRoute('#/aihot/hot'),
  );
  assert.equal(aihotHot.hotEntries.length, 1);
  assert.equal(aihotHot.hotEntries[0].heat, '99');

  const aihotManage = projectAihot(
    {
      tab: 'manage',
      management: { accessDenied: false, section: 'sources', status: { state: 'running' }, data: { rows: [{ id: 's1', name: 'RSS', kind: 'rss', health: 'ok', enabled: true }] } },
    },
    parseRoute('#/aihot/manage'),
  );
  assert.equal(aihotManage.tab, 'manage');
  assert.equal(aihotManage.management.status, 'running');
});

test('XSS and dangerous href sanitization blocks javascript:, data:, vbscript:, and protocol-relative URLs', () => {
  for (const unsafe of [
    'javascript:alert(1)',
    '  JAVASCRIPT:alert(1)',
    'data:text/html,<script>alert(1)</script>',
    'vbscript:msgbox(1)',
    '//evil.example.com/payload',
    '/\\evil.example.com',
    'https://ok.example.com/\u0000bad',
  ]) {
    assert.equal(sanitizeIntelHref(unsafe), undefined, `must block ${unsafe}`);
  }
  assert.equal(sanitizeIntelHref('https://example.com/ok'), 'https://example.com/ok');
  assert.equal(sanitizeIntelHref('#/aihot/daily'), '#/aihot/daily');
  assert.equal(sanitizeIntelHref('/api/research/hot/briefs/1/markdown'), '/api/research/hot/briefs/1/markdown');

  const intelWithXss = projectIntelFeed({
    tab: 'wsc',
    detailId: 'rep-xss',
    detailKind: 'report',
    detail: {
      title: '<script>alert(1)</script>',
      source_url: 'javascript:alert(1)',
      content: '[bad](javascript:alert(1)) [good](https://example.com/safe)',
    },
    entries: {
      wsc: {
        data: {
          items: [{ id: 'w-xss', title: 'XSS Test', url: 'javascript:alert(1)' }],
        },
      },
    },
  });
  assert.equal(intelWithXss.articles[0].url, undefined);
  assert.equal(intelWithXss.detail.sourceUrl, undefined);
  assert.doesNotMatch(intelWithXss.detail.fullContentMarkdown, /javascript:/i);
  assert.match(intelWithXss.detail.fullContentMarkdown, /https:\/\/example\.com\/safe/);

  const discoveryXss = projectDiscovery({
    view: 'news',
    feed: {
      feed_id: 'f-xss',
      news: [{ id: 't1', title: 'Theme', materials: [{ id: 'm1', title: 'Mat', url: 'data:text/html,xss' }] }],
      events: [],
    },
  });
  assert.equal(discoveryXss.themes[0].materials[0].url, undefined);

  const hotXss = projectHot({
    view: 'research',
    researchRows: [{ runId: 'r1', title: 'R', artifacts: [{ id: 'a1', name: 'f', url: '//evil.com/f' }] }],
  });
  assert.equal(hotXss.researchRows[0].artifacts[0].url, undefined);
});

test('callbacks invoke cleanly and controller fallback actions work', () => {
  const calls = [];
  const fakeIntelCtrl = {
    state: { tab: 'overview', limit: 20, entries: { overview: { data: {} } } },
    load: (opts) => calls.push(['load', opts]),
    openDetail: (kind, id) => calls.push(['openDetail', kind, id]),
    closeDetail: () => calls.push(['closeDetail']),
    cancel: () => calls.push(['cancel']),
  };
  const modelWithFallback = intelWorkspaceModel({
    route: { page: 'intel', intelTab: 'overview' },
    intelController: fakeIntelCtrl,
  });
  modelWithFallback.onRefresh();
  modelWithFallback.onIntelAction('event', 'ev-9');
  modelWithFallback.onIntelAction('close');
  modelWithFallback.onIntelFilterChange({ impact: 'high' });
  assert.deepEqual(calls, [
    ['load', { refresh: true }],
    ['openDetail', 'event', 'ev-9'],
    ['closeDetail'],
    ['cancel'],
    ['closeDetail'],
    ['load', undefined],
  ]);

  const customCalls = [];
  const customModel = intelWorkspaceModel({
    route: parseRoute('#/intel/search?kind=news'),
    callbacks: {
      onSearchSubmit: (payload) => customCalls.push(['search', payload]),
      onSearchHandoff: (mode) => customCalls.push(['handoff', mode]),
      onDiscoveryAction: (a, id) => customCalls.push(['discovery', a, id]),
      onHotAction: (a, p) => customCalls.push(['hot', a, p]),
      onDossierAction: (a, p) => customCalls.push(['dossier', a, p]),
      onAihotAction: (a, p) => customCalls.push(['aihot', a, p]),
    },
  });
  customModel.onSearchSubmit({ source: 'auto', query: '半导体', limit: 15 });
  customModel.onSearchHandoff('claw');
  customModel.onDiscoveryAction('close');
  customModel.onHotAction('detail', { eventId: 'h1' });
  customModel.onDossierAction('scan');
  customModel.onAihotAction('brief', { id: 'daily-1' });
  assert.deepEqual(customCalls, [
    ['search', { source: 'auto', query: '半导体', limit: 15 }],
    ['handoff', 'claw'],
    ['discovery', 'close', undefined],
    ['hot', 'detail', { eventId: 'h1' }],
    ['dossier', 'scan', undefined],
    ['aihot', 'brief', { id: 'daily-1' }],
  ]);
});

test('IntelWorkspace.tsx preserves all Domain 1 contracts, drawer inert management, and security invariants', () => {
  const routerTsx = read('app/research_web/ui_frontend/src/IntelWorkspace.tsx');
  assert.ok(routerTsx.split('\n').length < 100, 'IntelWorkspace.tsx must remain a thin router shell (< 100 lines)');
  const tsx = readAllIntelTsx();
  assert.equal(tsx.includes('dangerouslySetInnerHTML'), false);
  assert.equal(tsx.includes('LegacyMarkup'), false);
  assert.match(tsx, /data-rwb-react-intel="true"/);
  assert.match(tsx, /import '\.\/styles\/phase3-intel\.css';/);
  assert.match(tsx, /sanitizeHref/);
  assert.match(tsx, /SafeMarkdown/);
  assert.match(tsx, /data-calendar-workspace="true"/);
  assert.match(tsx, /data-event-timeline="true"/);

  for (const marker of [
    'intel-page',
    'data-intel-refresh',
    'data-intel-filter',
    'data-intel-tab',
    'data-intel-article',
    'data-intel-handoff',
    'id="intel-detail-title"',
    'discovery-page',
    'data-discovery-feed',
    'data-discovery-open',
    'd-drawer-backdrop',
    'd-drawer',
    'id="discovery-drawer-title"',
    'data-discovery-close',
    'aria-modal="true"',
    'aria-labelledby="discovery-drawer-title"',
    '.navigation-column, .topbar',
    '.inert = true',
    '.inert = false',
    'data-hot-workspace',
    'data-hot-material',
    'data-hot-follow',
    'data-hot-brief',
    'data-hot-reader',
    'data-hot-research',
    'data-dossier-workspace',
    'data-dossier-select',
    'data-dossier-tab',
    'data-dossier-create',
    'data-dossier-handoff',
    'data-dossier-refresh',
    'data-workbench-search',
    'id="workbench-query"',
    'data-workbench-run',
    'data-workbench-kind',
    'data-aihot-page',
    'data-aihot-tab',
    'data-aihot-date',
    'data-aihot-item',
    'data-ai-news-manage',
    'data-aihot-brief',
    'data-aihot-handoff',
    'aihot-outline-dialog',
    '.aihot-faces[open]',
  ]) {
    assert.ok(tsx.includes(marker), `IntelWorkspace.tsx must contain ${marker}`);
  }
});

test('phase3-intel.css satisfies zero bare px > 3px, zero bare hex, and token resolution', () => {
  const rawCss = read('app/research_web/ui_frontend/src/styles/phase3-intel.css');
  const css = rawCss.replace(/\/\*[\s\S]*?\*\//g, '');
  const barePx = [...css.matchAll(/(\d+(?:\.\d+)?)px\b/g)]
    .map((m) => Number(m[1]))
    .filter((v) => v > 3);
  assert.deepEqual(barePx, [], `Unexpected bare px > 3px: ${barePx.join(', ')}`);

  const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `Unexpected bare hex literals: ${bareHex.join(', ')}`);

  assert.match(css, /@media \(max-width: 65\.625rem\)/);
  assert.match(css, /@media \(max-width: 40\.625rem\)/);
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/);

  const tokensCss = read('app/research_web/ui/tokens.css');
  const stylesCss = read('app/research_web/ui/styles.css');
  const appearanceCss = read('app/research_web/ui/appearance.css');
  const shellCss = read('app/research_web/ui_frontend/src/styles/shell.css');
  const defined = new Set();
  for (const src of [tokensCss, stylesCss, appearanceCss, shellCss, rawCss]) {
    for (const m of src.matchAll(/(--[a-zA-Z0-9_-]+)\s*:/g)) {
      defined.add(m[1]);
    }
  }
  const unresolved = [];
  for (const m of css.matchAll(/var\((--[a-zA-Z0-9_-]+)\s*(,)?/g)) {
    if (!m[2] && !defined.has(m[1])) unresolved.push(m[1]);
  }
  assert.deepEqual(unresolved, [], `Unresolved CSS tokens in phase3-intel.css: ${unresolved.join(', ')}`);
});

test('Gate 2 Shard 2 regressions: scheduleDraft/canContinueSource, archive month merging, drawer focus deps, and outside-click dismissal', () => {
  const tl = intelWorkspaceModel({
    route: parseRoute('#/intel/timeline'),
    eventResearch: {
      view: 'timeline',
      scheduleSource: 'bls_cpi',
      scheduleDrafts: {
        bls_cpi: { expected_revision: 4, enabled: true, interval_hours: 12 },
      },
      sources: [{ id: 'bls_cpi', label: '美国 CPI', enabled: true }],
      detailEventId: 'src-1',
      detailKind: 'event_detail',
      detail: {
        id: 'src-1',
        revision: 2,
        payload: {
          title: '来源分页拉取',
          state: 'completed',
          checkpoint: { next_page: 3 },
        },
      },
    },
  });
  assert.equal(tl.eventLab.scheduleSource, 'bls_cpi');
  assert.deepEqual(tl.eventLab.scheduleDraft, {
    expectedRevision: 4,
    enabled: true,
    intervalHours: 12,
  });
  assert.equal(tl.eventLab.detail.canContinueSource, true);

  const tlFallback = intelWorkspaceModel({
    route: parseRoute('#/intel/timeline'),
    eventResearch: {
      view: 'timeline',
      sources: [
        {
          id: 'gdelt',
          label: 'GDELT',
          enabled: false,
          schedule: { revision: 1, enabled: false, payload: { enabled: false } },
        },
      ],
    },
  });
  assert.equal(tlFallback.eventLab.scheduleSource, 'gdelt');
  assert.deepEqual(tlFallback.eventLab.scheduleDraft, {
    expectedRevision: 1,
    enabled: false,
    intervalHours: 1,
  });

  const aihotArchive = intelWorkspaceModel({
    route: parseRoute('#/aihot/archive'),
    aihotState: {
      tab: 'archive',
      kind: 'daily',
      editions: [{ key: '2026-10-15', title: '十月刊' }],
      months: {
        '2026-09': { loading: true, error: '' },
        '2026-08': { loading: false, error: '归档读取超时' },
      },
      openMonths: ['2026-10'],
    },
  });
  assert.equal(aihotArchive.aihot.tab, 'archive');
  assert.equal(aihotArchive.aihot.months['2026-10'].items[0].key, '2026-10-15');
  assert.equal(aihotArchive.aihot.months['2026-09'].loading, true);
  assert.equal(aihotArchive.aihot.months['2026-08'].error, '归档读取超时');

  const tsx = readAllIntelTsx();
  assert.match(tsx, /onDiscoveryActionRef\.current\s*=\s*props\.onDiscoveryAction/);
  assert.match(tsx, /onDiscoveryActionRef\.current\?\.\('close'\)/);
  assert.match(tsx, /\[\s*isDrawerOpen\s*\]/);
  assert.doesNotMatch(tsx, /\[\s*isDrawerOpen\s*,\s*props\.onDiscoveryAction\s*\]/);

  assert.match(tsx, /onIntelActionRef\.current\s*=\s*props\.onIntelAction/);
  assert.match(tsx, /onIntelActionRef\.current\?\.\('close'\)/);
  assert.match(tsx, /\[\s*isDetailOpen\s*\]/);
  assert.doesNotMatch(tsx, /\[\s*intel\?\.detail\s*,\s*props\.onIntelAction\s*\]/);

  assert.match(tsx, /addEventListener\('pointerdown',\s*onOutsidePointer\)/);
  assert.match(tsx, /addEventListener\('click',\s*onOutsidePointer\)/);

  for (const marker of [
    'data-intel-action="more"',
    'id="discovery-scenario"',
    'data-discovery-field="scenario_id"',
    'data-discovery-field="as_of"',
    'data-discovery-field="subject_kind"',
    'data-discovery-field="subject_identity"',
    'data-discovery-action="prepare-resume"',
    'data-discovery-action="track-status"',
    'data-hot-action="feed-sort"',
    'data-hot-action="more-reports"',
    'data-hot-form="correction"',
    'data-hot-form="source"',
    'data-hot-form="brief-plan"',
    'data-hot-action="edit-plan"',
    'data-hot-action="new-plan"',
    'data-dossier-action="more"',
    'data-dossier-action="timeline-more"',
    'data-dossier-action="revise"',
    'e.preventDefault()',
    'aihot-archive-book',
    'data-aihot-month-retry',
    'data-aihot-filter',
    'data-aihot-order',
    'data-aihot-group',
    'data-aihot-copy="markdown"',
    'data-news-source',
    'data-news-new',
    'data-news-form="source"',
    'data-news-form="receipt"',
    'data-news-form="requeue"',
    'data-news-form="budget"',
    'data-news-form="model"',
    'search.latestQuery.failureCode',
  ]) {
    assert.ok(tsx.includes(marker), `IntelWorkspace.tsx must include ${marker}`);
  }

  const rawCss = read('app/research_web/ui_frontend/src/styles/phase3-intel.css');
  assert.match(
    rawCss,
    /@media\s*\(max-width:\s*40\.625rem\)[\s\S]*\.aihot-participants\s*\{[\s\S]*inset-inline-start:\s*0;[\s\S]*inset-inline-end:\s*auto;/,
  );
});

test('Gate 2 Shard 2 follow-up: aihot.management detail/preview/banners, hot.sources bounds/catalog, and hot.plans draft sync', () => {
  const mgmtModel = intelWorkspaceModel({
    route: parseRoute('#/aihot/manage?section=sources'),
    aihotState: {
      tab: 'manage',
      canManage: true,
      management: {
        section: 'sources',
        status: { state: 'running' },
        error: '试抓警告',
        notice: '已保存配置',
        data: { rows: [{ id: 'src-a', name: 'Source A', kind: 'rss', enabled: true }] },
        selection: {
          id: 'src-a',
          name: 'Source A',
          kind: 'rss',
          tier: 'T1_5',
          interval_minutes: 15,
          participation_mode: 'hot_signal',
          site_fulltext: true,
          config: { feedUrl: 'https://example.com/feed.xml' },
          enabled: true,
        },
        sourceDetail: { runs: [{ id: 'run-1', status: 'ok' }], audit: [{ action: 'update' }] },
        preview: { items: [{ title: 'Preview 1' }] },
      },
    },
  });
  assert.equal(mgmtModel.error, '试抓警告');
  assert.equal(mgmtModel.message, '已保存配置');
  assert.equal(mgmtModel.aihot.management.selection.tier, 'T1_5');
  assert.equal(mgmtModel.aihot.management.selection.interval_minutes, 15);
  assert.equal(mgmtModel.aihot.management.selection.participation_mode, 'hot_signal');
  assert.equal(mgmtModel.aihot.management.selection.site_fulltext, true);
  assert.equal(
    mgmtModel.aihot.management.selection.config.feedUrl,
    'https://example.com/feed.xml',
  );
  assert.deepEqual(mgmtModel.aihot.management.sourceDetail.runs, [{ id: 'run-1', status: 'ok' }]);
  assert.deepEqual(mgmtModel.aihot.management.preview.items, [{ title: 'Preview 1' }]);

  const hotSourcesModel = intelWorkspaceModel({
    route: parseRoute('#/intel/hot?view=sources'),
    hotController: {
      state: {
        view: 'sources',
        status: { state: 'initialized' },
        sources: [
          {
            id: 'src-default',
            operator: 'Default Src',
            enabled: true,
            frequency_seconds: 0,
            catalog_activation_allowed: false,
          },
          {
            id: 'src-custom',
            operator: 'Custom Src',
            enabled: false,
            frequency_seconds: 300,
            catalog_activation_allowed: true,
          },
        ],
      },
    },
  });
  assert.equal(hotSourcesModel.hot.sources[0].frequencySeconds, 0);
  assert.equal(hotSourcesModel.hot.sources[0].catalogActivationAllowed, false);
  assert.equal(hotSourcesModel.hot.sources[1].frequencySeconds, 300);
  assert.equal(hotSourcesModel.hot.sources[1].catalogActivationAllowed, true);

  const hotPlansModel = intelWorkspaceModel({
    route: parseRoute('#/intel/hot?view=plans'),
    hotController: {
      state: {
        view: 'plans',
        status: { state: 'initialized' },
        editPlan: 'plan-1',
        editPlanVersion: 3,
        planDraft: {
          name: 'Macro Daily',
          channelId: 'ch-macro',
          firstRunAt: '2026-10-20T08:00:00.000Z',
          intervalSeconds: 43200,
          windowSeconds: 86400,
          maxEvents: 12,
          timezone: 'Asia/Shanghai',
          sort: 'heat',
          enabled: true,
        },
        plans: [
          {
            planId: 'plan-1',
            version: 3,
            config: {
              name: 'Macro Daily',
              channelId: 'ch-macro',
              firstRunAt: '2026-10-20T08:00:00.000Z',
              intervalSeconds: 43200,
              windowSeconds: 86400,
              maxEvents: 12,
              timezone: 'Asia/Shanghai',
              sort: 'heat',
              enabled: true,
            },
          },
        ],
      },
    },
  });
  assert.equal(hotPlansModel.hot.editPlan, 'plan-1');
  assert.equal(hotPlansModel.hot.editPlanVersion, 3);
  assert.equal(hotPlansModel.hot.planDraft.channelId, 'ch-macro');
  assert.equal(hotPlansModel.hot.planDraft.intervalSeconds, 43200);
  assert.equal(hotPlansModel.hot.planDraft.sort, 'heat');
  assert.equal(hotPlansModel.hot.plans[0].channelId, 'ch-macro');
  assert.equal(hotPlansModel.hot.plans[0].windowSeconds, 86400);
  assert.equal(hotPlansModel.hot.plans[0].maxEvents, 12);
  assert.equal(hotPlansModel.hot.plans[0].sort, 'heat');

  const tsx = readAllIntelTsx();
  assert.match(tsx, /min="0"\s+max="86400"/);
  assert.match(tsx, /disabled=\{!catalogAllowed\}/);
  assert.match(tsx, /required=\{Boolean\(catalogAllowed && draft\.useCatalog\)\}/);
  assert.match(tsx, /hot\?\.editPlan,\s*hot\?\.planDraft/);
  assert.match(tsx, /mgmt\.sourceDetail/);
  assert.match(tsx, /mgmt\.preview/);
  assert.match(tsx, /采集运行、内容、统计与审计历史/);
  assert.match(tsx, /本次免费试抓结果/);
});

test('R1/R2 discovery overhaul: dark theme tokens, searchQuery route, discovery projections, and IntelWorkspace hooks', () => {
  const tokensCss = read('app/research_web/ui/tokens.css');
  const darkBlock = tokensCss.match(/:root\[data-theme='dark'\]\s*\{([\s\S]*?)\}/)?.[1] || '';
  const darkHighContrastBlock =
    tokensCss.match(/:root\[data-theme='dark'\]\[data-contrast='high'\]\s*\{([\s\S]*?)\}/)?.[1] || '';
  for (const token of [
    '--color-well:',
    '--color-well-border:',
    '--color-wash:',
    '--color-wash-strong:',
    '--color-wash-border:',
    '--color-selected-wash:',
    '--color-hover-wash:',
  ]) {
    assert.ok(darkBlock.includes(token), `dark theme block must define ${token}`);
    assert.ok(
      darkHighContrastBlock.includes(token),
      `dark high-contrast block must define ${token}`,
    );
  }
  const lightBlock = tokensCss.slice(0, tokensCss.indexOf(":root[data-theme='dark']"));
  assert.match(lightBlock, /--color-well:\s*#f4f4f5/);
  assert.match(lightBlock, /--color-selected-wash:\s*#e4e4e7/);
  assert.equal(tokensCss.includes('--color-up: var(--color-danger)'), false);

  const plainSearchRoute = parseRoute('#/intel/search?kind=news');
  assert.equal('searchQuery' in plainSearchRoute, false);
  const blankSearchRoute = parseRoute('#/intel/search?kind=news&q=%20%20');
  assert.equal('searchQuery' in blankSearchRoute, false);
  const qSearchRoute = parseRoute('#/intel/search?kind=news&q=%E5%82%A8%E8%83%BD');
  assert.equal(qSearchRoute.searchQuery, '储能');
  const longTopic = 'A'.repeat(150);
  const longSearchRoute = parseRoute(`#/intel/search?kind=research&q=${longTopic}`);
  assert.equal(longSearchRoute.searchQuery.length, 120);

  const searchWithoutQ = projectSearch({
    route: plainSearchRoute,
    workbench: { queryDraft: { parameters: { query: '既有查询', limit: 20 } } },
  });
  assert.equal(searchWithoutQ.routeQuery, '');
  assert.equal(searchWithoutQ.query, '既有查询');

  const searchWithQ = projectSearch({
    route: qSearchRoute,
    workbench: { queryDraft: { parameters: { query: '既有查询', limit: 20 } } },
  });
  assert.equal(searchWithQ.routeQuery, '储能');
  assert.equal(searchWithQ.query, '既有查询');

  const newsItem = {
    id: 'news-1',
    name: '储能出海',
    title: '海外大储订单超预期',
    category: '制造',
    source_kind: 'news',
    publisher: '财联社',
    published_at: '2026-12-07T08:00:00Z',
    assets: ['300750.sz', '300750.SZ', ' 300274.sz '],
    related_events: [
      {
        event_id: 'ev-1',
        title: '全球储能装机上修',
        judgment_as_of: '2026-12-07T06:00:00Z',
        judgment: { description: '欧美需求高增', next: '核验四季度出货' },
        matched_url: 'https://example.com/ev1',
        event_updated_at: '2026-12-07T07:00:00Z',
      },
      {
        event_id: 'ev-xss-js',
        title: '危险 JS 链接测试',
        matched_url: 'javascript:alert(1)',
      },
      {
        event_id: 'ev-xss-data',
        title: '危险 Data 链接测试',
        matched_url: 'data:text/html,<script>alert(1)</script>',
      },
    ],
    materials: [{ id: 'mat-1', title: '报道原文', url: 'https://example.com/n1' }],
  };
  const eventItem = {
    id: 'ev-1',
    name: '全球储能装机上修',
    title: '全球储能装机上修',
    source_kind: 'event',
    judgment_as_of: '2026-12-07T06:00:00Z',
    materials: [],
  };

  const projectedArrayTracks = projectDiscovery({
    view: 'news',
    horizon: 'medium',
    selected: 'news-1',
    feed: {
      feed_id: 'f-disc',
      news: [newsItem],
      events: [eventItem],
      freshness: {
        news: { status: 'ready', retrieved_at: '2026-12-07T08:05:00Z' },
        events: { status: 'ready', cache_status: 'expired', source_as_of: '2026-12-07T05:00:00Z' },
      },
    },
    tracks: [
      {
        id: 'tr-arr-1',
        theme_id: 'news-1',
        enabled: true,
        schedule: { kind: 'weekly', hour: 9, minute: 5 },
        runs: [{ execution_status: 'completed', quality_status: 'passed' }],
      },
    ],
    handoffs: [
      {
        handoff_id: 'ho-claw',
        theme_id: 'news-1',
        title: '储能核验',
        state: 'snapshot_ready',
        target_mode: 'claw',
        session_id: 'sess-claw-1',
      },
      {
        handoff_id: 'ho-fin',
        theme_id: 'news-1',
        title: '储能研判',
        state: 'running',
        target_mode: 'fingpt',
        session_id: 'sess-fin-1',
      },
    ],
  });

  assert.equal(projectedArrayTracks.associationCandidates.length, 1);
  assert.equal(projectedArrayTracks.associationCandidates[0].id, 'ev-1');
  assert.deepEqual(projectedArrayTracks.themes[0].assets, ['300750.SZ', '300274.SZ']);
  assert.equal(projectedArrayTracks.themes[0].relatedEvents.length, 3);
  assert.equal(projectedArrayTracks.themes[0].relatedEvents[0].next, '核验四季度出货');
  assert.equal(projectedArrayTracks.themes[0].relatedEvents[0].matchedUrl, 'https://example.com/ev1');
  assert.equal(projectedArrayTracks.themes[0].relatedEvents[1].matchedUrl, undefined);
  assert.equal(projectedArrayTracks.themes[0].relatedEvents[2].matchedUrl, undefined);
  assert.equal(projectedArrayTracks.themes[0].trackSummary.id, 'tr-arr-1');
  assert.equal(projectedArrayTracks.themes[0].trackSummary.enabled, true);
  assert.equal(projectedArrayTracks.themes[0].trackSummary.scheduleLabel, '每周五 09:05');
  assert.equal(projectedArrayTracks.freshness.events.cacheStatus, 'expired');
  assert.equal(projectedArrayTracks.handoffs[0].sessionHref, '#/claw?session=sess-claw-1');
  assert.equal(projectedArrayTracks.handoffs[1].sessionHref, '#/fingpt?session=sess-fin-1');

  const projectedObjTracks = projectDiscovery({
    view: 'news',
    selected: 'news-1',
    feed: { feed_id: 'f-obj', news: [newsItem], events: [] },
    tracks: {
      items: [
        {
          id: 'tr-obj-1',
          theme_id: 'news-1',
          enabled: false,
          frequency: 'daily',
          time: '08:45',
        },
      ],
    },
  });
  assert.equal(projectedObjTracks.associationCandidates.length, 0);
  assert.equal(projectedObjTracks.themes[0].trackSummary.id, 'tr-obj-1');
  assert.equal(projectedObjTracks.themes[0].trackSummary.enabled, false);
  assert.equal(projectedObjTracks.themes[0].trackSummary.scheduleLabel, '每天 08:45');

  const tsx = readAllIntelTsx();
  for (const marker of [
    'data-discovery-filter-reset',
    'data-discovery-freshness',
    'discovery.freshness',
    'data-discovery-action="harness-analyze"',
    "'rwb:harness-open'",
    '#/assets?',
    '#/intel/search?kind=research&q=',
    '宏观经济',
    '大科技',
    '制造与新能源',
  ]) {
    assert.ok(tsx.includes(marker), `IntelWorkspace.tsx must include ${marker}`);
  }
});

test('Intel News v4 simplification: 2-mode 实时快讯 | AI 资讯 topbar, Beijing clock, and legacy CSS contracts', () => {
  const newsTsx = read('app/research_web/ui_frontend/src/IntelNewsWorkspace.tsx');
  const alphaTsx = read('app/research_web/ui_frontend/src/AlphaDeskNewsCenter.tsx');
  assert.equal(
    newsTsx.includes("op.published_at.slice(0, 16).replace('T', ' ')"),
    false,
    'IntelNewsWorkspace.tsx must not render raw UTC published_at slices',
  );
  assert.ok(newsTsx.includes('实时快讯'), 'IntelNewsWorkspace must expose 实时快讯 mode');
  assert.ok(newsTsx.includes('AI 资讯'), 'IntelNewsWorkspace must expose AI 资讯 mode');
  assert.equal(newsTsx.includes('机构观点'), false, 'IntelNewsWorkspace must retire 机构观点 tab from realtime news topbar');
  assert.ok(alphaTsx.includes("timeZone: 'Asia/Shanghai'"), 'AlphaDeskNewsCenter must format timestamps in Asia/Shanghai');

  const rawCss = read('app/research_web/ui_frontend/src/styles/phase3-intel.css');
  for (const cls of [
    '.rwb-opinions-toolbar',
    '.rwb-opinions-filter-pills',
    '.rwb-opinions-filter-pill.is-active',
    '.rwb-news-source-tag.is-meeting',
    '.rwb-news-source-tag.is-report',
    '.rwb-opinion-broker',
    '.rwb-opinion-tag',
    '.rwb-opinion-card-title-btn',
    '.rwb-opinion-reader-drawer',
  ]) {
    assert.ok(rawCss.includes(cls), `phase3-intel.css must define ${cls}`);
  }
});

test('Intel Hub UI_STANDARDS alignment: compositor-only motion, dual reduced-motion, StateView & SafeMarkdown', () => {
  const tsx = readAllIntelTsx();
  const rawCss = read('app/research_web/ui_frontend/src/styles/phase3-intel.css');

  // Zero dead private easing tokens or reflow-inducing left/top transitions on quadrant nodes
  assert.equal(rawCss.includes('--intel-ease-'), false, 'phase3-intel.css must use UI_STANDARDS easing tokens');
  assert.equal(
    /\.rwb-hot-qnode\s*\{[^}]*\b(left|top)\s+\d+ms/m.test(rawCss),
    false,
    '.rwb-hot-qnode must not animate layout properties left/top',
  );

  // Dual-track reduced motion, tabular-nums, and 48rem reading line measure
  for (const cssMarker of [
    "@media (prefers-reduced-motion: reduce)",
    ":root[data-motion='reduced']",
    'font-variant-numeric: tabular-nums;',
    'max-inline-size: 48rem;',
    'animation-fill-mode',
  ]) {
    if (cssMarker === 'animation-fill-mode') {
      assert.ok(rawCss.includes('backwards;'), 'Entrance animations must use backwards fill mode');
    } else {
      assert.ok(rawCss.includes(cssMarker), `phase3-intel.css must include ${cssMarker}`);
    }
  }

  // Zero decorative colored left accent borders/bars (UI_STANDARDS §4.1)
  assert.equal(
    /border-(?:left|inline-start)\s*:\s*[2-9]px\s+solid\s+var\(--(?:accent|blue|color-(?:up|down|info|warning|danger))\)/.test(
      rawCss,
    ),
    false,
    'phase3-intel.css must not use colored left accent borders on callouts/cards/rows',
  );
  assert.equal(
    rawCss.includes('.rwb-news-card::before'),
    false,
    'phase3-intel.css must not render a colored left accent bar on list rows',
  );

  // Zero dead assetInput state; global StateView & SafeMarkdown reuse; non-interactive data-tooltip
  assert.equal(tsx.includes('assetInput'), false, 'SearchWorkspaceView must not retain unused assetInput state');
  assert.ok(tsx.includes('<StateView'), 'IntelWorkspace must reuse global StateView for empty states');
  assert.ok(tsx.includes('className="rwb-res-reader-body"'), 'Research reader must apply 48rem reading measure');
  const alphaTsx = read('app/research_web/ui_frontend/src/AlphaDeskNewsCenter.tsx');
  assert.ok(alphaTsx.includes('data-tooltip={formatDateTime(event.ts)}'), 'Non-interactive clock in AlphaDeskNewsCenter must use data-tooltip');

  // Research Insights (SearchWorkspaceView) global components, keyboard nav, zero dead CSS & zero native title
  const searchSrc = [
    read('app/research_web/ui_frontend/src/IntelResearchWorkspace.tsx'),
    ...listTsUnder('app/research_web/ui_frontend/src/intel/research').map((rel) => read(rel)),
  ].join('\n');
  assert.ok(searchSrc.includes('function SearchWorkspaceView('), 'IntelResearchWorkspace.tsx must define SearchWorkspaceView');
  assert.ok(searchSrc.includes('<SegmentedControl'), 'SearchWorkspaceView must use global SegmentedControl for date range');
  assert.ok(searchSrc.includes('<ToggleSwitch'), 'SearchWorkspaceView must use global ToggleSwitch for deepOnly filter');
  assert.ok(searchSrc.includes('<GlassModal'), 'SearchWorkspaceView must render advanced DataHub snapshot inside global GlassModal drawer');
  assert.ok(searchSrc.includes('docsAbortRef'), 'SearchWorkspaceView must protect research-docs fetches with AbortController');
  assert.ok(searchSrc.includes("ev.key === 'j'") && searchSrc.includes("ev.key === 'k'"), 'SearchWorkspaceView must support j/k reader navigation');
  assert.equal(
    /<(?:a|article|aside|button|div|h[1-6]|input|label|li|p|section|span)\b[^>]*\btitle=/.test(searchSrc),
    false,
    'SearchWorkspaceView must use data-tooltip instead of native HTML title attributes'
  );
  assert.equal(searchSrc.includes('>返回重点精选<'), false, 'SearchWorkspaceView must not duplicate the back-to-featured button in the list header');
  assert.ok(tsx.includes('function parseResearchQaContent('), 'IntelWorkspace must parse transcript Q&A blocks into structured cards');
  assert.ok(searchSrc.includes('rwb-res-reader-toolbar'), 'SearchWorkspaceView must render a pinned reader toolbar');
  assert.ok(searchSrc.includes('serverQuery'), 'SearchWorkspaceView must support full-library backend search via serverQuery');
  assert.ok(searchSrc.includes('sourceChannel'), 'SearchWorkspaceView must support multi-source channel filter chips');
  assert.ok(searchSrc.includes("key: 'brief'"), 'SearchWorkspaceView must include 晨会与点评 (brief) tab');
  assert.ok(searchSrc.includes('data-res-docqa-toggle'), 'SearchWorkspaceView must expose 问 PDF (DocQA) toggle button');
  assert.ok(searchSrc.includes('/api/research/discovery/research-docs/docqa'), 'SearchWorkspaceView must wire DocQA endpoint');
  assert.ok(searchSrc.includes('rwb-res-docqa-panel'), 'SearchWorkspaceView must render DocQA interactive panel');
  assert.ok(rawCss.includes('.rwb-res-docqa-panel'), 'phase3-intel.css must style .rwb-res-docqa-panel');
  assert.ok(rawCss.includes('.rwb-res-type-badge.is-brief'), 'phase3-intel.css must style .rwb-res-type-badge.is-brief');
  assert.ok(searchSrc.includes("key: 'charts'"), 'SearchWorkspaceView must include 研报图表 (charts) tab');
  assert.ok(searchSrc.includes('/api/research/discovery/research-charts'), 'SearchWorkspaceView must wire research-charts endpoint');
  assert.ok(searchSrc.includes('data-res-chart-lightbox'), 'SearchWorkspaceView must expose chart lightbox trigger');
  assert.ok(searchSrc.includes('data-res-chart-excel'), 'SearchWorkspaceView must expose chart Excel download trigger');
  assert.ok(rawCss.includes('.rwb-res-chart-grid'), 'phase3-intel.css must style .rwb-res-chart-grid');
  assert.ok(rawCss.includes('.rwb-res-chart-lightbox'), 'phase3-intel.css must style .rwb-res-chart-lightbox');
  assert.ok(searchSrc.includes("key: 'quant'"), 'SearchWorkspaceView must include 量化论文 (quant) tab');
  assert.ok(searchSrc.includes("key: 'overseas'"), 'SearchWorkspaceView must include 海外官方 (overseas) tab');
  assert.ok(searchSrc.includes('data-res-quant-preset'), 'SearchWorkspaceView must expose quant preset chips');
  assert.ok(searchSrc.includes('data-res-overseas-ticker'), 'SearchWorkspaceView must expose overseas SEC ticker chips');
  assert.ok(rawCss.includes('.rwb-res-type-badge.is-quant'), 'phase3-intel.css must style .rwb-res-type-badge.is-quant');
  assert.ok(rawCss.includes('.rwb-res-type-badge.is-overseas'), 'phase3-intel.css must style .rwb-res-type-badge.is-overseas');
  assert.equal(rawCss.includes('.rwb-res-filters'), false, 'phase3-intel.css must not retain dead .rwb-res-filters rules');
  assert.equal(rawCss.includes('.rwb-res-topbar'), false, 'phase3-intel.css must not retain dead .rwb-res-topbar rules');
});
