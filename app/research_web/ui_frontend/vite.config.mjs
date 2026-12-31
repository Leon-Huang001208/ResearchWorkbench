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

  // Skills & Plugins (keep /src/settings/plugins/ alongside PluginsSettingsTab to avoid cycles).
  if (
    norm.includes('/src/SkillsWorkspace') ||
    norm.includes('/src/skills/') ||
    norm.includes('/src/PluginsSettingsTab') ||
    norm.includes('/src/settings/plugins/')
  ) {
    return 'ws-skills';
  }

  // Strict 3-layer Report DAG (zero cycles with ws-rsi / ws-report-editor / ws-reports):
  //   ws-reports -> ws-report-editor -> ws-report-shared
  //   ws-reports -> ws-rsi -> ws-report-shared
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
    norm.includes('/src/ReportDesk') ||
    norm.includes('/src/ReportEditor') ||
    norm.includes('/src/report-editor') ||
    norm.includes('/src/reports/editor/') ||
    norm.includes('/src/reports/PlaceholderRulePanel')
  ) {
    return 'ws-report-editor';
  }
  if (
    norm.includes('/src/ReportsWorkspace') ||
    norm.includes('/src/ReportTemplateLibrary') ||
    norm.includes('/src/reports/')
  ) {
    return 'ws-reports';
  }

  // RSI + ResearchDrafts (one-way: ws-reports -> ws-rsi -> ws-report-shared).
  if (
    norm.includes('/src/rsi/') ||
    norm.includes('/src/ResearchRsi') ||
    norm.includes('/src/ResearchDrafts') ||
    norm.includes('/src/RsiFields') ||
    norm.includes('/src/RsiResults') ||
    norm.includes('/src/rsi-navigation') ||
    norm.includes('/src/rsi-model')
  ) {
    return 'ws-rsi';
  }

  // Strict 4-layer FinGPT DAG (zero circular chunks):
  //   ws-fingpt-terminal -> ws-fingpt -> ws-fingpt-composer -> ws-fingpt-panel
  if (
    norm.includes('/src/FinGPTResearchPanel') ||
    norm.includes('/src/FinGPTInteractiveChart') ||
    norm.includes('/src/FinGPTHistorySidebar') ||
    norm.includes('/src/FinGPTCodeViewer') ||
    norm.includes('/src/FinGPTSpreadsheetViewer') ||
    norm.includes('/src/FinGPTTickerCard') ||
    norm.includes('/src/FinGPTModelPicker') ||
    norm.includes('/src/FinGPTCitationCard') ||
    norm.includes('/src/FinGPTReaderSourcesPanel') ||
    norm.includes('/src/fingpt-ticker-links') ||
    norm.includes('/src/fingpt-m2-types') ||
    norm.includes('/src/fingpt/panel/')
  ) {
    return 'ws-fingpt-panel';
  }
  if (
    norm.includes('/src/FinGPTRichComposer') ||
    norm.includes('/src/FinGPTPlanOutlineCard') ||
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

  // Intel (one-way: ws-intel -> ws-intel-{legacy,research} -> ws-shared).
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
    norm.includes('/src/Intel') ||
    norm.includes('/src/EventLabSection') ||
    norm.includes('/src/event-lab/') ||
    norm.includes('/src/AlphaDeskNewsCenter') ||
    norm.includes('/src/intel/')
  ) {
    return 'ws-intel';
  }

  // Assets (keep /src/assets/f9/ alongside AssetF9View).
  if (
    norm.includes('/src/AssetF9View') ||
    norm.includes('/src/asset-f9-') ||
    norm.includes('/src/assets/f9/')
  ) {
    return 'ws-assets-f9';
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

  // Settings split into lean sub-chunks (ws-settings < 260 KiB, zero cycles via ws-shared).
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
  if (norm.includes('/src/Strategy')) {
    return 'ws-strategy';
  }
  if (
    norm.includes('/src/Logic') ||
    norm.includes('/src/logic-') ||
    norm.includes('/src/logic/')
  ) {
    return 'ws-logic';
  }
  if (norm.includes('/src/Market') || norm.includes('/src/market/')) {
    return 'ws-market';
  }
  if (
    norm.includes('/src/OperationsWorkspace') ||
    norm.includes('/src/operations/') ||
    norm.includes('/src/ProgressWorkspace') ||
    norm.includes('/src/AccountHistoryWorkspace') ||
    norm.includes('/src/DeliveryCenter') ||
    norm.includes('/src/TopicsWorkspace') ||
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
