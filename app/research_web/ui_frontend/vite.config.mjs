import { defineConfig } from 'vite';
import { transform } from 'esbuild';

/**
 * Vite's `build.lib` with `formats: ['es']` disables whitespace minification by default
 * (to preserve pure annotations for library consumers). Because `shell.js` is a final
 * browser-served single-file ESM bundle governed by `app/research_web/shell_assets.py`'s
 * strict 3-file allowlist (shell.js, shell.css, THIRD_PARTY_LICENSES.md + build.json),
 * compacting whitespace/comments in `renderChunk` shrinks `shell.js` significantly while
 * keeping the manifest contract and ESM exports 100% intact.
 */
function compactShellEsBundle() {
  return {
    name: 'rwb-compact-shell-es-bundle',
    async renderChunk(code, chunk) {
      if (!chunk.fileName.endsWith('.js')) return null;
      const result = await transform(code, {
        loader: 'js',
        target: 'es2022',
        minifyWhitespace: true,
        minifySyntax: true,
        legalComments: 'none',
      });
      return { code: result.code, map: null };
    },
  };
}

export default defineConfig({
  base: './',
  define: { 'process.env.NODE_ENV': JSON.stringify('production') },
  plugins: [compactShellEsBundle()],
  build: {
    target: 'es2022',
    minify: 'esbuild',
    cssMinify: true,
    license: { fileName: 'THIRD_PARTY_LICENSES.md' },
    outDir: '../ui/shell-dist',
    emptyOutDir: true,
    lib: {
      entry: 'src/entry.tsx',
      formats: ['es'],
      fileName: () => 'shell.js',
      cssFileName: 'shell',
    },
  },
});
