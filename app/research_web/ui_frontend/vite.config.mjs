import { defineConfig } from 'vite';
import { transform } from 'esbuild';

/**
 * Vite's `build.lib` with `formats: ['es']` disables whitespace minification by default
 * (to preserve pure annotations for library consumers). Because `shell.js` and its
 * SHA-256-verified `chunks/*.js` modules are final browser-served ESM assets governed by
 * `app/research_web/shell_assets.py`, compacting whitespace/comments in `renderChunk`
 * shrinks both entry and route chunks while keeping the manifest contract and all ESM
 * exports 100% intact.
 */
function compactShellEsBundle() {
  return {
    name: 'rwb-compact-shell-es-bundle',
    enforce: 'post',
    async generateBundle(_options, bundle) {
      for (const output of Object.values(bundle)) {
        if (output.type !== 'chunk' || !output.fileName.endsWith('.js')) continue;
        const result = await transform(output.code, {
          loader: 'js',
          target: 'es2022',
          charset: 'utf8',
          minifyWhitespace: true,
          minifySyntax: true,
          minifyIdentifiers: true,
          legalComments: 'none',
        });
        output.code = result.code;
      }
    },
  };
}

function classifyShellChunk(id) {
  const norm = id.replace(/\\/g, '/');
  if (norm.includes('/node_modules/')) return 'vendor-react';

  // Pure leaf UI primitives & utilities (imports ONLY vendor-react; prevents Rollup hoisting into workspaces).
  if (
    norm.includes('/src/components') ||
    norm.includes('/src/icons') ||
    norm.includes('/src/workspace-utils') ||
    norm.includes('/src/workspace-types') ||
    norm.includes('/src/device-prefs') ||
    norm.includes('/src/safe-return') ||
    norm.includes('/src/terminal-handoff') ||
    norm.includes('/src/FileTypeIcon')
  ) {
    return 'ws-ui-core';
  }

  // Neutral leaf shared helpers used across split workspace sub-chunks (imports ONLY ws-ui-core + vendor-react).
  if (
    norm.includes('/src/intel/intel-shared') ||
    norm.includes('/src/intel/intel-handoffs') ||
    norm.includes('/src/intel/IntelSearchBox') ||
    norm.includes('/src/settings/shared') ||
    norm.includes('/src/settings/types')
  ) {
    return 'ws-shared';
  }

  // Plugins & MCP settings tab (one-way: ws-skills / ws-settings -> ws-plugins -> ws-ui-core).
  if (
    norm.includes('/src/PluginsSettingsTab') ||
    norm.includes('/src/settings/plugins/')
  ) {
    return 'ws-plugins';
  }

  // Skills workspace (slimmed below 190 KiB via ws-plugins split).
  if (
    norm.includes('/src/SkillsWorkspace') ||
    norm.includes('/src/skills/')
  ) {
    return 'ws-skills';
  }

  // Strict 4-layer Report DAG (zero cycles with ws-rsi / ws-report-editor / ws-report-reader / ws-reports):
  //   ws-reports -> ws-report-editor -> ws-report-reader -> ws-report-shared
  //   ws-reports -> ws-rsi -> ws-rsi-panels -> ws-rsi-core -> ws-report-shared
  if (
    norm.includes('/src/report-editor-api') ||
    norm.includes('/src/reports/api/') ||
    norm.includes('/src/reports/report-workspace-helpers') ||
    norm.includes('/src/reports/ReportCorrectionCenterModal') ||
    norm.includes('/src/reports/create/') ||
    norm.includes('/src/ReportCreateModal') ||
    norm.includes('/src/ReportAccessCollabPanel') ||
    norm.includes('/src/ReportDeliveryPlanPanel') ||
    norm.includes('/src/ReportKnowledgeInsightsPanel') ||
    norm.includes('/src/ReportOrchestrationPanel') ||
    norm.includes('/src/ReportProductionControlPanel') ||
    norm.includes('/src/ReportQualityReviewPanel') ||
    norm.includes('/src/ReportOfficeSync') ||
    norm.includes('/src/ReportStyleRulesPanel')
  ) {
    return 'ws-report-shared';
  }
  if (
    norm.includes('/src/reports/editor/ReportReaderCanvas') ||
    norm.includes('/src/reports/editor/reader/') ||
    norm.includes('/src/reports/editor/ReportArtifactPreviewBridge')
  ) {
    return 'ws-report-reader';
  }
  if (
    norm.includes('/src/ReportDesk') ||
    norm.includes('/src/ReportEditor') ||
    norm.includes('/src/report-editor') ||
    norm.includes('/src/reports/editor/sidebar/') ||
    norm.includes('/src/reports/editor/') ||
    norm.includes('/src/reports/PlaceholderRulePanel')
  ) {
    return 'ws-report-editor';
  }
  if (
    norm.includes('/src/ReportsWorkspace') ||
    norm.includes('/src/ReportTemplateLibrary') ||
    norm.includes('/src/reports/library_parts/') ||
    norm.includes('/src/reports/')
  ) {
    return 'ws-reports';
  }

  // RSI 600-Question Batch A (4 isolated lazy workspaces, each strictly <190 KiB).
  if (
    norm.includes('/src/rsi600/AutopilotResearchHub') ||
    norm.includes('/src/styles/rsi600-autopilot')
  ) {
    return 'ws-rsi600-autopilot';
  }
  if (
    norm.includes('/src/rsi600/StrategyStudioWorkspace') ||
    norm.includes('/src/styles/rsi600-strategy-studio')
  ) {
    return 'ws-rsi600-studio';
  }
  if (
    norm.includes('/src/rsi600/KnowledgeGraphWorkspace') ||
    norm.includes('/src/styles/rsi600-knowledge')
  ) {
    return 'ws-rsi600-kg';
  }

  // RSI 600-Question Batch B (4 isolated lazy workspaces, each strictly <190 KiB).
  if (
    norm.includes('/src/rsi600/DeepResearchCenter') ||
    norm.includes('/src/styles/rsi600-deep-research')
  ) {
    return 'ws-rsi600-deep';
  }
  if (
    norm.includes('/src/rsi600/PortfolioDecisionCenter') ||
    norm.includes('/src/styles/rsi600-portfolio')
  ) {
    return 'ws-rsi600-portfolio';
  }
  if (
    norm.includes('/src/rsi600/PersonalExamHub') ||
    norm.includes('/src/styles/rsi600-personal-exam')
  ) {
    return 'ws-rsi600-personal';
  }
  if (
    norm.includes('/src/rsi600/Rsi600MatrixPanel') ||
    norm.includes('/src/styles/rsi600-matrix')
  ) {
    return 'ws-rsi600-matrix';
  }

  // Strict 3-layer RSI DAG (one-way: ws-reports / ws-ops -> ws-rsi -> ws-rsi-panels -> ws-rsi-core -> ws-report-shared).
  if (
    norm.includes('/src/rsi-navigation') ||
    norm.includes('/src/rsi-model') ||
    norm.includes('/src/ResearchDrafts') ||
    norm.includes('/src/rsi/LocalReportPickerModal') ||
    norm.includes('/src/rsi/RsiAdminGrantDrawer') ||
    norm.includes('/src/RsiFields') ||
    norm.includes('/src/RsiResults')
  ) {
    return 'ws-rsi-core';
  }
  if (
    norm.includes('/src/rsi/RsiReproductionCompare') ||
    norm.includes('/src/rsi/repro_parts/') ||
    norm.includes('/src/rsi/RsiBacktestPanel') ||
    norm.includes('/src/rsi/backtest_parts/') ||
    norm.includes('/src/rsi/RsiEvidenceWorkbench') ||
    norm.includes('/src/rsi/RsiCoverageMatrix')
  ) {
    return 'ws-rsi-panels';
  }
  if (
    norm.includes('/src/rsi/RsiForecastLedgerPanel') ||
    norm.includes('/src/rsi/RsiEvolutionCenterPanel') ||
    norm.includes('/src/rsi/RsiPreliveReadinessPanel')
  ) {
    return 'ws-rsi-wave11';
  }
  if (
    norm.includes('/src/rsi/') ||
    norm.includes('/src/ResearchRsi')
  ) {
    return 'ws-rsi';
  }

  // Vibe Investing Batch 1 isolated lazy chunks (each strictly <190 KiB, zero cycles).
  if (
    norm.includes('/src/vibe/LiveDataBridgeBar') ||
    norm.includes('/src/styles/vibe-live-bridge')
  ) {
    return 'ws-vibe-bridge';
  }
  if (
    norm.includes('/src/vibe/SelectToAskPopover') ||
    norm.includes('/src/vibe/selectToAskBus') ||
    norm.includes('/src/styles/vibe-select-to-ask')
  ) {
    return 'ws-vibe-s2a';
  }

  // Vibe Investing Batch 2 isolated lazy chunks (each strictly <190 KiB, zero cycles).
  // Acyclic institute DAG: ws-institute-studio -> {ws-institute-org, ws-institute-ops} -> ws-institute-core
  if (
    norm.includes('/src/institute/api') ||
    norm.includes('/src/institute/types')
  ) {
    return 'ws-institute-core';
  }
  if (
    norm.includes('/src/institute/InstituteOrgView') ||
    norm.includes('/src/institute/TaskDetailModal') ||
    norm.includes('/src/styles/vibe-institute-org')
  ) {
    return 'ws-institute-org';
  }
  if (norm.includes('/src/institute/InstituteOpsViews')) {
    return 'ws-institute-ops';
  }
  if (
    norm.includes('/src/institute/') ||
    norm.includes('/src/styles/vibe-institute-')
  ) {
    return 'ws-institute-studio';
  }
  if (
    norm.includes('/src/vibe/AgentHudRail') ||
    norm.includes('/src/vibe/AgentWarRoomPanel') ||
    norm.includes('/src/styles/vibe-agent-hud')
  ) {
    return 'ws-vibe-agent-hud';
  }
  if (
    norm.includes('/src/vibe/KlineAiDrawBar') ||
    norm.includes('/src/vibe/KlineSignalDrawer') ||
    norm.includes('/src/styles/vibe-kline-ai')
  ) {
    return 'ws-vibe-kline-ai';
  }
  if (
    norm.includes('/src/vibe/EvolutionLabPanel') ||
    norm.includes('/src/styles/vibe-evolution-lab')
  ) {
    return 'ws-vibe-evolution-lab';
  }
  if (
    norm.includes('/src/vibe/AlphaPurifyPanel') ||
    norm.includes('/src/styles/vibe-alphapurify')
  ) {
    return 'ws-vibe-alphapurify';
  }
  if (
    norm.includes('/src/vibe/DomainModuleShell') ||
    norm.includes('/src/vibe/registerVibeExtensions') ||
    norm.includes('/src/styles/vibe-convergence')
  ) {
    return 'ws-vibe-convergence';
  }

  // Strict 5-layer FinGPT DAG (zero circular chunks):
  //   ws-fingpt-terminal -> ws-fingpt -> ws-fingpt-composer -> ws-fingpt-panel -> ws-fingpt-viewers
  if (
    norm.includes('/src/FinGPTInteractiveChart') ||
    norm.includes('/src/FinGPTSpreadsheetViewer') ||
    norm.includes('/src/FinGPTCodeViewer') ||
    norm.includes('/src/FinGPTModelPicker') ||
    norm.includes('/src/FinGPTTickerCard') ||
    norm.includes('/src/fingpt-ticker-links') ||
    norm.includes('/src/fingpt-m2-types')
  ) {
    return 'ws-fingpt-viewers';
  }
  if (
    norm.includes('/src/FinGPTResearchPanel') ||
    norm.includes('/src/FinGPTHistorySidebar') ||
    norm.includes('/src/FinGPTCitationCard') ||
    norm.includes('/src/FinGPTReaderSourcesPanel') ||
    norm.includes('/src/fingpt/panel/')
  ) {
    return 'ws-fingpt-panel';
  }
  if (
    norm.includes('/src/FinGPTRichComposer') ||
    norm.includes('/src/fingpt/composer/') ||
    norm.includes('/src/FinGPTPlanOutlineCard') ||
    norm.includes('/src/fingpt_plan_parts/') ||
    norm.includes('/src/fingpt/FinGPTDateRangeCalendar') ||
    norm.includes('/src/fingpt/FinGPTCompareBar') ||
    norm.includes('/src/fingpt/FinGPTCompareCard') ||
    norm.includes('/src/fingpt/FinGPTCollabPopover') ||
    norm.includes('/src/fingpt/FinGPTMemoryRecallBar') ||
    norm.includes('/src/fingpt/FinGPTQuotePopover')
  ) {
    return 'ws-fingpt-composer';
  }
  if (
    norm.includes('/src/FinGPTTerminal') ||
    norm.includes('/src/FinGPTWorkspace') ||
    norm.includes('/src/ProjectTasks') ||
    norm.includes('/src/fingpt/terminal/')
  ) {
    return 'ws-fingpt-terminal';
  }
  if (norm.includes('/src/FinGPT') || norm.includes('/src/fingpt')) {
    return 'ws-fingpt';
  }

  // Intel (one-way: ws-intel -> ws-intel-{legacy,research,news} -> ws-shared; includes /src/intel/calendar/).
  if (
    norm.includes('/src/IntelLegacyViews') ||
    norm.includes('/src/intel/legacy/')
  ) {
    return 'ws-intel-legacy';
  }
  if (
    norm.includes('/src/IntelResearchWorkspace') ||
    norm.includes('/src/intel/research/')
  ) {
    return 'ws-intel-research';
  }
  if (
    norm.includes('/src/AlphaDeskNewsCenter') ||
    norm.includes('/src/news_parts/')
  ) {
    return 'ws-intel-news';
  }
  if (
    norm.includes('/src/Intel') ||
    norm.includes('/src/EventLabSection') ||
    norm.includes('/src/event-lab/') ||
    norm.includes('/src/intel/calendar/') ||
    norm.includes('/src/intel/')
  ) {
    return 'ws-intel';
  }

  // Assets (one-way: ws-assets -> ws-assets-{f9,chart} -> ws-ui-core; keeps ws-assets < 160K).
  if (
    norm.includes('/src/AssetF9View') ||
    norm.includes('/src/asset-f9-') ||
    norm.includes('/src/assets/f9/')
  ) {
    return 'ws-assets-f9';
  }
  if (
    norm.includes('/src/AssetChartTerminal') ||
    norm.includes('/src/AssetChartModals') ||
    norm.includes('/src/AssetChipPanel') ||
    norm.includes('/src/asset_chart_parts/')
  ) {
    return 'ws-assets-chart';
  }
  if (
    norm.includes('/src/Asset') ||
    norm.includes('/src/asset-') ||
    norm.includes('/src/assets/')
  ) {
    return 'ws-assets';
  }

  if (norm.includes('/src/datahub-center/')) {
    return 'ws-datahub';
  }

  // Settings split into lean sub-chunks (ws-settings < 190 KiB, zero cycles via ws-shared / ws-plugins).
  if (
    norm.includes('/src/settings/DataSourcesTabs') ||
    norm.includes('/src/settings/KnowledgeLocalHotTabs') ||
    norm.includes('/src/LocalBridgeStatusBar')
  ) {
    return 'ws-settings-data';
  }
  if (
    norm.includes('/src/settings/ChannelsAndChartTabs') ||
    norm.includes('/src/settings/ModelAndRuntimeTab') ||
    norm.includes('/src/ExternalHarnessesSettings') ||
    norm.includes('/src/ReportExternalAgentsModal')
  ) {
    return 'ws-settings-integrations';
  }
  if (
    norm.includes('/src/SystemWorkspace') ||
    norm.includes('/src/management/') ||
    norm.includes('/src/system-diagnostics') ||
    norm.includes('/src/UsersManagementTab') ||
    norm.includes('/src/SecurityAuditTab')
  ) {
    return 'ws-settings-admin';
  }
  if (
    norm.includes('/src/SettingsWorkbench') ||
    norm.includes('/src/settings/')
  ) {
    return 'ws-settings';
  }

  if (
    norm.includes('/src/SimulationWorkspace') ||
    norm.includes('/src/PitCockpitWorkspace')
  ) {
    return 'ws-simulation';
  }
  if (
    norm.includes('/src/StrategyEtfSimWorkspace') ||
    norm.includes('/src/strategy_etf_parts/')
  ) {
    return 'ws-strategy-etf';
  }
  if (
    norm.includes('/src/Strategy') ||
    norm.includes('/src/strategy/journal/') ||
    norm.includes('/src/strategy/')
  ) {
    return 'ws-strategy';
  }
  if (
    norm.includes('/src/Logic') ||
    norm.includes('/src/logic-') ||
    norm.includes('/src/logic/')
  ) {
    return 'ws-logic';
  }
  // Market (one-way: ws-market -> ws-market-parts -> ws-ui-core).
  if (
    norm.includes('/src/market-metrics') ||
    norm.includes('/src/market-handoffs') ||
    norm.includes('/src/market_dashboard_parts/') ||
    norm.includes('/src/market_sectors_parts/')
  ) {
    return 'ws-market-parts';
  }
  if (norm.includes('/src/Market') || norm.includes('/src/market/')) {
    return 'ws-market';
  }

  // Account & History (one-way leaf below ws-overlays / ws-ops; includes /src/account/history/).
  if (
    norm.includes('/src/AccountHistoryWorkspace') ||
    norm.includes('/src/account/history/')
  ) {
    return 'ws-account';
  }

  // Global overlays & inbox drawer (one-way: shell.js / ws-ops -> ws-overlays -> ws-account; includes /src/overlays/).
  if (
    norm.includes('/src/OverlaysHost') ||
    norm.includes('/src/overlays/') ||
    norm.includes('/src/GlobalInboxDrawer') ||
    norm.includes('/src/live-inbox-feed')
  ) {
    return 'ws-overlays';
  }

  // Topics & Frameworks catalog (isolated from ws-ops).
  if (
    norm.includes('/src/TopicsWorkspace') ||
    norm.includes('/src/topics-frameworks.json')
  ) {
    return 'ws-topics';
  }

  if (
    norm.includes('/src/OperationsWorkspace') ||
    norm.includes('/src/operations/') ||
    norm.includes('/src/ProgressWorkspace') ||
    norm.includes('/src/DeliveryCenter') ||
    norm.includes('/src/TodayWorkspace') ||
    norm.includes('/src/office-addin/')
  ) {
    return 'ws-ops';
  }
  return undefined;
}

export default defineConfig({
  base: './',
  define: { 'process.env.NODE_ENV': JSON.stringify('production') },
  plugins: [compactShellEsBundle()],
  build: {
    target: 'es2022',
    minify: 'esbuild',
    cssMinify: true,
    cssCodeSplit: false,
    license: { fileName: 'THIRD_PARTY_LICENSES.md' },
    outDir: '../ui/shell-dist',
    emptyOutDir: true,
    lib: {
      entry: 'src/entry.tsx',
      formats: ['es'],
      fileName: () => 'shell.js',
      cssFileName: 'shell',
    },
    rollupOptions: {
      output: {
        chunkFileNames: 'chunks/[name]-[hash].js',
        manualChunks: classifyShellChunk,
      },
    },
  },
});
