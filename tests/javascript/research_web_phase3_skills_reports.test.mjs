import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import {
  reportsWorkspaceModel,
  skillsWorkspaceModel,
} from '../../app/research_web/ui/skills-reports-bridge.mjs';

const root = new URL('../../', import.meta.url);
const read = (relPath) => fs.readFileSync(new URL(relPath, root), 'utf8');
const readSkillsBundle = () => {
  const skillsDir = new URL('app/research_web/ui_frontend/src/skills/', root);
  const subFiles = fs.existsSync(skillsDir)
    ? fs
        .readdirSync(skillsDir)
        .filter((f) => f.endsWith('.ts') || f.endsWith('.tsx'))
        .sort()
        .map((f) => fs.readFileSync(new URL(f, skillsDir), 'utf8'))
    : [];
  return [read('app/research_web/ui_frontend/src/SkillsWorkspace.tsx'), ...subFiles].join('\n');
};

function sampleCatalog() {
  return {
    capabilities: [
      {
        id: 'company-research',
        kind: 'skill',
        name: '公司研究',
        description: '深度公司分析',
        category: '基本面',
        builtin: true,
        enabled: true,
        status: 'enabled',
        version: 3,
        metadata: { default_formats: ['md', 'docx'], scenarios: ['财报季'], inputs: [], required_tools: ['read_financials'] },
      },
      {
        id: 'my-workflow',
        kind: 'workflow',
        name: '我的周报流程',
        description: '自定义流程',
        category: '周报',
        builtin: false,
        enabled: true,
        status: 'enabled',
        version: 1,
        metadata: { default_formats: ['docx'], scenarios: ['周五'], inputs: [] },
      },
      {
        id: 'report-only-wf',
        kind: 'workflow',
        name: '内部报告流程',
        category: '报告',
        builtin: true,
        enabled: true,
        version: 2,
        metadata: { report_workflow: { package_version: 2 } },
      },
    ],
    tools: [
      {
        id: 'read_financials',
        name: '财务查询',
        description: '只读财务指标',
        category: '数据工具',
        selectable: true,
        conditions: ['需要登录'],
      },
    ],
    reportWorkflows: [
      {
        id: 'huaan-etf-weekly',
        name: '华安ETF周报',
        status: 'enabled',
        current_version: 6,
        delivery_formats: ['docx'],
        next_run_at: '2026-12-04T15:30:00+08:00',
      },
    ],
    automations: [
      {
        id: 'auto-1',
        name: '每周ETF跟踪',
        enabled: true,
        target: { kind: 'workflow', id: 'my-workflow', version: 1 },
        next_run_at: '2026-12-05T09:00:00+08:00',
        last_run_id: 'run-auto-1',
        schedule: { kind: 'weekly' },
      },
    ],
    automationRuns: [
      {
        id: 'run-auto-1',
        automation_id: 'auto-1',
        research_status: 'failed',
        delivery_status: 'not_requested',
        scheduled_for: '2026-12-01T09:00:00+08:00',
      },
    ],
    deliveryChannels: [
      { id: 'ch-1', name: '飞书投研群', kind: 'feishu', enabled: true },
      { id: 'ch-2', name: '备用邮件', kind: 'smtp', enabled: false },
    ],
    dataCatalog: {
      summary: { capabilities: 1, sources: 2, callable_sources: 1, needs_configuration: 1, unavailable: 0 },
      capabilities: [
        {
          id: 'equity_quotes',
          name: '股票行情',
          category: '行情',
          description: 'A/H/US 行情',
          tool_id: 'read_financials',
          source_count: 2,
          callable_source_count: 1,
          fields: ['close', 'volume'],
          markets: ['A股', '港股'],
        },
      ],
      sources: [
        {
          id: 'baostock',
          name: 'BaoStock',
          family: 'datahub',
          source_type: 'public',
          description: '免费日线',
          auth_type: 'none',
          markets: ['A股'],
          readiness: {
            code_exists: true,
            integration_completed: true,
            configured: true,
            allowed: true,
            callable: true,
            integration_state: 'ready',
            health: 'healthy',
          },
        },
        {
          id: 'wind_terminal',
          name: 'Wind 终端',
          family: 'formal',
          source_type: 'terminal',
          description: '本机终端数据源',
          auth_type: 'terminal',
          markets: ['A股', '港股'],
          fee: 'account',
          readiness: {
            code_exists: true,
            integration_completed: true,
            configured: false,
            allowed: true,
            callable: false,
            integration_state: 'blocked_config',
            health: 'untested',
          },
        },
      ],
    },
    connections: {
      sources: [
        { id: 'excel', name: 'Microsoft Excel', group: 'local', callable: true, description: '本机 Office' },
      ],
    },
  };
}

test('skillsWorkspaceModel projects skill library, mine, plugin, data, and automation tabs', () => {
  const catalog = sampleCatalog();

  const lib = skillsWorkspaceModel({
    route: { page: 'skills', capabilityKind: 'skill', capabilityView: 'library' },
    catalog,
  });
  assert.equal(lib.routeMode, 'skills');
  assert.equal(lib.kind, 'skill');
  assert.equal(lib.view, 'library');
  assert.equal(lib.entries.some((e) => e.id === 'report-only-wf'), false);
  assert.equal(lib.entries.length, 2);

  const mine = skillsWorkspaceModel({
    route: { page: 'skills', capabilityKind: 'skill', capabilityView: 'mine' },
    catalog,
  });
  assert.equal(mine.view, 'mine');
  assert.deepEqual(
    mine.entries.map((e) => e.id),
    ['my-workflow'],
  );

  const plugin = skillsWorkspaceModel({
    route: { page: 'skills', capabilityKind: 'plugin', capabilityView: 'library' },
    catalog,
    pluginState: { mounted: true },
  });
  assert.equal(plugin.kind, 'plugin');
  assert.equal(plugin.view, 'library');
  assert.equal(plugin.pluginHostMounted, true);

  const dataModel = skillsWorkspaceModel({
    route: { page: 'skills', capabilityKind: 'connector', capabilityContext: 'data', capabilityView: 'library' },
    catalog,
    capabilityWorkspace: { dataView: 'sources', dataAuth: 'terminal', dataMarket: '港股' },
  });
  assert.equal(dataModel.context, 'data');
  assert.equal(dataModel.filters.dataView, 'sources');
  assert.deepEqual(
    dataModel.dataCatalog.sources.map((s) => s.id),
    ['wind_terminal'],
  );

  const auto = skillsWorkspaceModel({
    route: { page: 'automations', raw: '#/automations' },
    catalog,
    automationState: { formOpen: true },
  });
  assert.equal(auto.routeMode, 'automations');
  assert.equal(auto.view, 'plans');
  assert.equal(auto.automationFormOpen, true);
  assert.equal(auto.automations.length, 1);
  assert.equal(auto.automations[0].researchStatusLabel, '失败');
  assert.equal(auto.automationRuns[0].retryable, true);
  assert.equal(auto.automationTargets.length, 3);
  assert.equal(auto.deliveryChannels.length, 2);
});

test('skillsWorkspaceModel projects MCP marketplace, approvals, and .mcp-server-dialog', () => {
  const catalog = sampleCatalog();
  const mcpState = {
    registries: [{ id: 'official', name: 'Official Registry', official: true }],
    selectedRegistryId: 'official',
    query: 'sec',
    runtimeAvailable: true,
    page: {
      count: 1,
      items: [
        {
          registry_id: 'official',
          name: 'sec-edgar',
          title: 'SEC EDGAR',
          version: '1.2.0',
          is_latest: true,
          packages: [
            {
              registry_type: 'pypi',
              identifier: 'sec-edgar-mcp',
              version: '1.2.0',
              package_type_supported: true,
              immutable_reference: true,
              transport_type: 'stdio',
              environment_variables: [{ name: 'SEC_USER_AGENT', is_secret: false }],
            },
          ],
          remotes: [],
        },
      ],
    },
    installations: [
      {
        id: 'inst-1',
        runtime_status: 'enabled',
        active: true,
        plan: { registry_id: 'official', server_name: 'sec-edgar', server_version: '1.2.0' },
      },
    ],
    approvals: [
      { id: 'apr-1', status: 'pending', tool_name: 'submit_filing', installation_id: 'inst-1', version: '1.2.0' },
    ],
    detail: {
      registry_id: 'official',
      name: 'sec-edgar',
      title: 'SEC EDGAR',
      version: '1.2.0',
      status: 'active',
      is_latest: true,
      packages: [
        {
          registry_type: 'pypi',
          identifier: 'sec-edgar-mcp',
          version: '1.2.0',
          package_type_supported: true,
          immutable_reference: true,
          transport_type: 'stdio',
          environment_variables: [{ name: 'SEC_API_TOKEN', is_secret: true }],
        },
      ],
      remotes: [],
    },
    installation: {
      target: 'package:0',
      installStatus: 'installed',
      probeStatus: 'ready',
      enableStatus: 'enabled',
      authorizationStatus: 'not_authorized',
      installationId: 'inst-1',
      capabilities: {
        tools: [{ name: 'fetch_10k', risk_tier: 'read_only', allow_unattended: true, schema_sha256: 'abc' }],
      },
    },
  };

  const model = skillsWorkspaceModel({
    route: { page: 'skills', capabilityKind: 'connector', capabilityView: 'market' },
    state: { detail: { id: 'sess-1' } },
    catalog,
    mcpState,
  });

  assert.equal(model.view, 'market');
  assert.equal(model.mcpMarketplace.items.length, 1);
  assert.equal(model.mcpMarketplace.items[0].installable, true);
  assert.equal(model.mcpMarketplace.approvals.length, 1);
  assert.ok(model.mcpServerDialog);
  assert.equal(model.mcpServerDialog.installStatus, 'installed');
  assert.equal(model.mcpServerDialog.probeStatus, 'ready');
  assert.equal(model.mcpServerDialog.enableStatus, 'enabled');
  assert.equal(model.mcpServerDialog.canAuthorizeSession, true);
  assert.equal(model.mcpServerDialog.tools[0].riskTier, 'read_only');
});

test('reportsWorkspaceModel filters directory, separates historical vs formal runs, and blocks invalid/unsafe exports', () => {
  const detail = {
    id: 'huaan-etf-weekly',
    name: '华安ETF周报',
    status: 'enabled',
    current_version: 6,
    delivery_formats: ['docx'],
    weekly_production: {
      enabled: true,
      data_source: 'wind_excel',
    },
    versions: [{ current: true, version: 6, published: true, manifest: { resources: [], blocks: [] } }],
    runs: [
      {
        id: 'a'.repeat(32),
        version: 6,
        trigger: 'manual',
        status: 'historical_acceptance',
        execution_purpose: 'historical_acceptance',
        quality_status: 'passed',
        delivery_status: 'complete',
        finalization_status: 'not_eligible_historical',
        weekly_data_source: 'wind_excel',
        artifacts: [
          { name: 'valid.docx', valid: true, url: '/api/research/files/good.docx', preview_url: '/api/research/files/good/preview' },
          { name: 'bad-host.docx', valid: true, url: 'https://evil.example/a.docx', preview_url: 'javascript:alert(1)' },
          { name: 'unverified.docx', valid: false, url: '/api/research/files/bad.docx' },
        ],
      },
      {
        id: 'b'.repeat(32),
        version: 5,
        trigger: 'manual',
        status: 'cancelled',
        execution_purpose: 'production',
        quality_status: 'invalidated',
        finalization_status: 'invalidated',
        delivery_status: 'complete',
        artifacts: [{ name: 'old-invalid.docx', valid: true, url: '/api/research/files/old.docx' }],
      },
    ],
  };

  const dir = reportsWorkspaceModel({
    route: { page: 'reports', reportQuery: 'ETF', reportStatus: 'enabled' },
    reportWorkspace: {
      allowed: true,
      items: [detail, { id: 'other', name: '宏观月报', status: 'needs_attention' }],
    },
  });
  assert.equal(dir.allowed, true);
  assert.equal(dir.items.length, 1);
  assert.equal(dir.items[0].id, 'huaan-etf-weekly');

  const histProd = reportsWorkspaceModel({
    route: {
      page: 'reports',
      reportProjectId: 'huaan-etf-weekly',
      reportTab: 'production',
      reportRunId: 'a'.repeat(32),
    },
    reportWorkspace: { allowed: true, detail },
  });
  assert.equal(histProd.detail.isWeeklyExcel, true);
  assert.equal(histProd.detail.schedule.canEnable, true);
  const runA = histProd.detail.runs[0];
  assert.equal(runA.executionPurpose, 'historical_acceptance');
  assert.equal(runA.artifacts[0].valid, true);
  assert.equal(runA.artifacts[0].url, '/api/research/files/good.docx');
  assert.equal(runA.artifacts[1].valid, false);
  assert.equal(runA.artifacts[1].url, undefined);
  assert.equal(runA.artifacts[1].previewUrl, undefined);
  assert.equal(runA.artifacts[2].valid, false);
  assert.equal(runA.artifacts[2].url, undefined);

  const runB = histProd.detail.runs[1];
  assert.equal(runB.invalid, true);
  assert.equal(runB.artifacts[0].valid, false);
  assert.equal(runB.artifacts[0].url, undefined);

  const forbidden = reportsWorkspaceModel({
    route: { page: 'reports' },
    state: { userId: 'u-2', account: { id: 'u-2', role: 'user', primary: false } },
    reportWorkspace: { items: [detail] },
  });
  assert.equal(forbidden.allowed, false);
});

test('connector categories and group headings keep labels and counts without decorative icons', () => {
  const src = read('app/research_web/ui_frontend/src/SkillsWorkspace.tsx');
  const inventory = src.split('key="skills-connector-inventory"')[1].split('key="skills-catalog"')[0];
  assert.doesNotMatch(inventory, /rwb-skills-(rail|group)-icon/);
  assert.doesNotMatch(inventory, /dom\.icon|name=\"plug\"/);
  assert.match(inventory, /setSelectedConnectorSection\(dom.id\)[\s\S]*?{dom.name}[\s\S]*?{count}/);
  assert.match(inventory, /<h2>{dom.name}<\/h2>[\s\S]*?{items.length}/);
  assert.match(inventory, /MCP 连接器[\s\S]*?{installedMcp.length}/);
  assert.match(inventory, /<h2>外部 MCP 工具<\/h2>[\s\S]*?{filteredExternalMcpTools.length}/);
});

test('connector search header has no MCP creation link while the market remains available', () => {
  const src = read('app/research_web/ui_frontend/src/SkillsWorkspace.tsx');
  const header = src.match(/搜索数据接口或连接器[\s\S]*?<\/header>/)?.[0];
  assert.ok(header?.includes('data-cap-query'));
  assert.doesNotMatch(header, /添加 MCP|view=market|onViewChange\('market'\)/);
  assert.match(src, /showConnectorMarket \? <MCPMarketSection/);
});

test('skills catalog has only all and mine sources with no team template requests', () => {
  const src = read('app/research_web/ui_frontend/src/SkillsWorkspace.tsx');
  assert.deepEqual([...src.matchAll(/data-rail-source="([^"]+)"/g)].map((m) => m[1]), ['all', 'mine']);
  assert.equal(/is-three-col|shared-templates|团队模板|团队技能模板/.test(src), false);
  assert.match(src, /data-cap-import=""[\s\S]*?导入技能/);
  assert.doesNotMatch(src, /接入外部 Harness Agent/);
});

test('skill categories keep names and counts, favorites stay identifiable without dots', () => {
  const src = read('app/research_web/ui_frontend/src/SkillsWorkspace.tsx');
  assert.equal(/group\.icon|rwb-skill-quick-dot/.test(src), false);
  assert.match(src, /selectInstituteGroup\(group.id\)[\s\S]*?{group.shortName}[\s\S]*?{count}/);
  assert.match(src, /<h2>{group.name}<\/h2>[\s\S]*?{items.length}/);
  assert.match(src, /rwb-skill-quick-pill[\s\S]*?is-pinned[\s\S]*?sr-only">已收藏/);
});

test('SkillsWorkspace.tsx, ReportsWorkspace.tsx, and phase3-skills-reports.css satisfy Phase 3 security, leaf host, and token contracts', () => {
  const skillsSrc = readSkillsBundle();
  const reportsSrc = read('app/research_web/ui_frontend/src/ReportsWorkspace.tsx');
  const reportsBundleSrc = [
    reportsSrc,
    read('app/research_web/ui_frontend/src/ReportNavShell.tsx'),
    read('app/research_web/ui_frontend/src/reports/ReportSeriesView.tsx'),
    read('app/research_web/ui_frontend/src/reports/ReportSeriesSettingsDrawer.tsx'),
    read('app/research_web/ui_frontend/src/reports/ReportLibraryViews.tsx'),
  ].join('\n');

  for (const [name, src, cssImport] of [
    ['SkillsWorkspace.tsx', skillsSrc, /import '\.\/styles\/phase3-skills-reports\.css';/],
    ['ReportsWorkspace.tsx', reportsSrc, /import '\.\/styles\/reports\.css';/],
  ]) {
    assert.equal(src.includes('dangerouslySetInnerHTML'), false, `${name} must not use dangerouslySetInnerHTML`);
    assert.equal(src.includes('LegacyMarkup'), false, `${name} must not use LegacyMarkup`);
    assert.match(src, cssImport);
    assert.match(src, /sanitizeHref/);
  }
  assert.equal(reportsBundleSrc.includes('dangerouslySetInnerHTML'), false, 'reports modules must not use dangerouslySetInnerHTML');
  assert.equal(reportsBundleSrc.includes('LegacyMarkup'), false, 'reports modules must not use LegacyMarkup');

  assert.match(skillsSrc, /data-rwb-react-skills="true"/);
  assert.match(
    skillsSrc,
    /<PluginsSettingsTab\s+currentAccount=\{null\}\s*\/>/,
    'SkillsWorkspace plugin view must render native React PluginsSettingsTab',
  );
  assert.doesNotMatch(
    skillsSrc,
    /pluginHostRef/,
    'SkillsWorkspace must not retain duplicate legacy empty-leaf pluginHostRef',
  );
  assert.match(
    skillsSrc,
    /sanitizeHref\('#\/settings\/plugins'\)/,
    'SkillsWorkspace plugin header link must target #/settings/plugins',
  );
  for (const attr of [
    'data-cap-source',
    'data-cap-category',
    'data-cap-status',
    'data-data-category',
    'data-data-market',
    'data-data-status',
    'data-data-auth',
    'cap-editor-form',
    'data-skill-detail',
    'data-skill-shortcut',
    'capability-preview-dialog',
    'data-automation-form',
    'data-delivery-channel-form',
  ]) {
    assert.ok(skillsSrc.includes(attr), `SkillsWorkspace.tsx must preserve ${attr}`);
  }
  for (const datahubMarker of [
    'ext_finance_mcp',
    'ext_gjresearch',
    'DATAHUB_DOMAINS_CATALOG',
  ]) {
    assert.ok(skillsSrc.includes(datahubMarker), `SkillsWorkspace.tsx must preserve DataHub connector contract: ${datahubMarker}`);
  }

  assert.match(reportsSrc, /data-rwb-react-reports="true"/);
  for (const attr of [
    'data-report-workspace',
    'data-report-nav-create',
    'data-report-run-select',
    'data-report-workflow-detail',
    'data-report-trigger',
    'data-report-mainline',
    'data-report-advanced-policy',
  ]) {
    assert.ok(reportsBundleSrc.includes(attr), `Reports workspace modules must preserve ${attr}`);
  }

  const rawSkillsCss = read('app/research_web/ui_frontend/src/styles/phase3-skills-reports.css');
  const rawReportsCss = read('app/research_web/ui_frontend/src/styles/reports.css');
  const rawCss = `${rawSkillsCss}\n${rawReportsCss}`;
  const css = rawCss.replace(/\/\*[\s\S]*?\*\//g, '');
  const barePx = [...css.matchAll(/(\d+(?:\.\d+)?)px\b/g)]
    .map((m) => Number(m[1]))
    .filter((v) => v > 3);
  assert.deepEqual(barePx, [], `Unexpected bare px > 3px: ${barePx.join(', ')}`);
  const bareHex = [...css.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map((m) => m[0]);
  assert.deepEqual(bareHex, [], `Unexpected bare hex literals: ${bareHex.join(', ')}`);
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/);
  assert.match(css, /repeat\(4, minmax\(0, 1fr\)\)/);
  assert.match(css, /repeat\(3, minmax\(0, 1fr\)\)/);
  assert.match(css, /repeat\(2, minmax\(0, 1fr\)\)/);

  const tokensCss = read('app/research_web/ui/tokens.css');
  const stylesCss = read('app/research_web/ui/styles.css');
  const appearanceCss = read('app/research_web/ui/appearance.css');
  const shellCss = read('app/research_web/ui_frontend/src/styles/shell.css');
  const definedTokens = new Set();
  for (const sheet of [tokensCss, stylesCss, appearanceCss, shellCss, rawCss]) {
    for (const m of sheet.matchAll(/(--[a-zA-Z0-9_-]+)\s*:/g)) {
      definedTokens.add(m[1]);
    }
  }
  const unresolved = [...css.matchAll(/var\((--[a-zA-Z0-9_-]+)\s*(,)?/g)]
    .filter((m) => !m[2] && !definedTokens.has(m[1]))
    .map((m) => m[1]);
  assert.deepEqual(unresolved, [], `Unresolved CSS custom properties: ${unresolved.join(', ')}`);
});

test('Gate 2 Shard 3 / Challenger repairs: route priority, MCP remote/artifacts, editor preservation, SMTP, manageDetail, and weekly report actions', () => {
  const catalog = {
    capabilities: [
      {
        id: 'cap-draft',
        kind: 'workflow',
        name: '自定义工作流',
        description: '可发布检查测试',
        category: '策略',
        builtin: false,
        enabled: true,
        version: 2,
        checks: { valid: false, status: 'draft', issues: [{ code: 'missing_meta', message: '缺少字段' }] },
        steps: [{ type: '分析', title: '步骤1', instruction: '阅读财报' }],
        draft: { instructions: '# draft', files: [{ path: 'scripts/run.py', sha256: 'deadbeef' }] },
      },
    ],
    tools: [{ id: 'sec-fetch', name: 'SEC Fetch', selectable: true }],
    dataCatalog: { capabilities: [], sources: [], summary: {} },
    connections: { sources: [] },
    reportWorkflows: [],
    automations: [],
    automationRuns: [],
    deliveryChannels: [],
    sessions: [{ id: 's-1', status: 'running' }],
  };

  // 1. route.capabilityKind overrides stale cap.kindFilter & cap.context
  const pluginRoute = skillsWorkspaceModel({
    route: { page: 'skills', capabilityKind: 'plugin', capabilityView: 'library' },
    catalog,
    capabilityWorkspace: {
      kindFilter: 'connector',
      kind: 'connector',
      context: 'data',
      view: 'market',
      detail: catalog.capabilities[0],
      versions: [{ version: 1, current: false }, { version: 2, current: true }],
      versionDetail: { version: 1, metadata: {}, instructions: 'v1', files: [] },
    },
  });
  assert.equal(pluginRoute.kind, 'plugin');
  assert.equal(pluginRoute.context, '');
  assert.equal(pluginRoute.view, 'library');

  const connectorRoute = skillsWorkspaceModel({
    route: { page: 'skills', capabilityKind: 'connector' },
    catalog,
    capabilityWorkspace: {
      form: 'manage',
      kindFilter: 'skill',
      kind: 'skill',
      detail: catalog.capabilities[0],
      versions: [{ version: 1, current: false }, { version: 2, current: true }],
      versionDetail: { version: 1, metadata: {}, instructions: 'v1', files: [] },
    },
  });
  assert.equal(connectorRoute.kind, 'connector');
  assert.equal(connectorRoute.manageDetail.raw.running, true);
  assert.equal(connectorRoute.manageDetail.raw.versions.length, 2);
  assert.equal(connectorRoute.manageDetail.raw.versionDetail.version, 1);

  // 2. Connector market view remains valid alongside connector library
  const marketConnector = skillsWorkspaceModel({
    route: { page: 'skills', capabilityKind: 'connector', capabilityView: 'market' },
    catalog,
  });
  assert.equal(marketConnector.view, 'market');

  // 3. Reports weeklyProduction contract extras & subagents
  const weeklyDetail = {
    id: 'huaan-etf-weekly',
    name: '华安ETF周报',
    status: 'enabled',
    current_version: 6,
    weekly_production: {
      enabled: true,
      data_source: 'wind_client_api',
      prepared_version: 7,
    },
    versions: [
      {
        current: true,
        version: 6,
        published: true,
        manifest: {
          workbook_policies: [{ workbook: 'summary.xlsx', providers: [{ provider: 'Wind' }] }],
        },
      },
    ],
    runs: [
      {
        id: 'c'.repeat(32),
        version: 6,
        trigger: 'manual',
        status: 'completed',
        execution_purpose: 'production',
        quality_status: 'passed',
        delivery_status: 'complete',
        finalization_status: 'finalized',
        subagents: [{ name: 'DataCollector', status: 'completed' }],
        refresh_manifests: [{ workbook: 'summary.xlsx' }],
      },
    ],
  };
  const repModel = reportsWorkspaceModel({
    route: { page: 'reports', reportProjectId: 'huaan-etf-weekly', reportTab: 'configuration' },
    reportWorkspace: { allowed: true, detail: weeklyDetail },
  });
  assert.equal(repModel.detail.weeklyProduction.preparedVersion, 7);
  assert.equal(repModel.detail.weeklyProduction.dataSource, 'wind_client_api');
  assert.equal(repModel.detail.workbookPolicies[0].workbook, 'summary.xlsx');
  assert.equal(repModel.detail.runs[0].evidenceSummary.subagents[0].name, 'DataCollector');

  // 4. TSX source contracts for repaired Domain 3 surfaces
  const skillsSrc = readSkillsBundle();
  const reportsSrc = [
    read('app/research_web/ui_frontend/src/ReportsWorkspace.tsx'),
    read('app/research_web/ui_frontend/src/ReportNavShell.tsx'),
    read('app/research_web/ui_frontend/src/reports/ReportSeriesView.tsx'),
    read('app/research_web/ui_frontend/src/reports/ReportSeriesSettingsDrawer.tsx'),
  ].join('\n');

  for (const snippet of [
    'draft: nextLocal',
    'prevSyncRef',
    'step-${idx}-tools',
    'smtp_host',
    'smtp_port',
    'smtp_username',
    'name="sender"',
    'name="recipients"',
    'props.previewDialog.inputs',
    'props.previewDialog.linkedCapabilities',
    'data-tool-detail',
    'disabled={props.busy || !checksValid}',
    'data-cap-rollback',
    'versionDetail',
    'buildCapabilityExportHref',
    'data-use-data-tool',
    'data-use-tool',
    'config_keys',
    'rwb-truth-strip',
  ]) {
    assert.ok(skillsSrc.includes(snippet), `SkillsWorkspace.tsx must include ${snippet}`);
  }

  for (const snippet of [
    'data-create-report-workflow',
    'data-approve-report-run',
    'data-reject-report-run',
    'data-upload-report-artifact',
    'MCP 接入',
    '派发本期',
  ]) {
    assert.ok(reportsSrc.includes(snippet), `ReportsWorkspace.tsx must include ${snippet}`);
  }
});
