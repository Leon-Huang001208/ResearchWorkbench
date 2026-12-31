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
  if (
    norm.includes('/src/SkillsWorkspace') ||
    norm.includes('/src/skills/') ||
    norm.includes('/src/PluginsSettingsTab')
  ) {
    return 'ws-skills';
  }
  if (
    norm.includes('/src/ReportDesk') ||
    norm.includes('/src/report-editor') ||
    norm.includes('/src/reports/editor/') ||
    norm.includes('/src/reports/api/')
  ) {
    return 'ws-report-editor';
  }
  if (
    norm.includes('/src/ReportsWorkspace') ||
    norm.includes('/src/reports/')
  ) {
    return 'ws-reports';
  }
  if (
    norm.includes('/src/FinGPTResearchPanel') ||
    norm.includes('/src/FinGPTInteractiveChart') ||
    norm.includes('/src/fingpt/panel/')
  ) {
    return 'ws-fingpt-panel';
  }
  if (
    norm.includes('/src/FinGPTRichComposer') ||
    norm.includes('/src/FinGPTPlanOutlineCard') ||
    norm.includes('/src/fingpt/FinGPTComposer') ||
    norm.includes('/src/fingpt/FinGPTCompareCard')
  ) {
    return 'ws-fingpt-composer';
  }
  if (
    norm.includes('/src/FinGPTTerminal') ||
    norm.includes('/src/fingpt/terminal/')
  ) {
    return 'ws-fingpt-terminal';
  }
  if (norm.includes('/src/FinGPT') || norm.includes('/src/fingpt')) {
    return 'ws-fingpt';
  }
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
    norm.includes('/src/AlphaDeskNewsCenter') ||
    norm.includes('/src/intel/')
  ) {
    return 'ws-intel';
  }
  if (
    norm.includes('/src/AssetF9View') ||
    norm.includes('/src/asset-f9-')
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
  if (
    norm.includes('/src/SettingsWorkbench') ||
    norm.includes('/src/ExternalHarnessesSettings') ||
    norm.includes('/src/settings/')
  ) {
    return 'ws-settings';
  }
  if (
    norm.includes('/src/rsi/') ||
    norm.includes('/src/ResearchRsi')
  ) {
    return 'ws-rsi';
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
