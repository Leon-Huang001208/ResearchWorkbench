/**
 * Live in-place theme & market-color synchronization for all non-K-line charts
 * (Market index/panel ECharts, FinGPT ECharts, Asset capital-flow Chart.js).
 *
 * Refreshes axis labels, grid lines, tooltips, and candlestick up/down colors
 * directly on already-mounted chart instances without refetching data or
 * tearing down DOM nodes.
 */

const CN_UP = '#ff4d4f';
const CN_DOWN = '#00c896';

export function readChartThemeTokens(doc = globalThis.document, win = globalThis.window) {
  const root = doc?.documentElement;
  const isDark = root?.dataset?.theme === 'dark';
  const intl = root?.dataset?.marketColor === 'intl';
  const fallback = {
    mode: isDark ? 'dark' : 'light',
    text: isDark ? '#f4f4f5' : '#111114',
    muted: isDark ? '#8f8f9b' : '#6c6c78',
    line: isDark ? '#232329' : '#e6e6eb',
    surface: isDark ? '#141418' : '#ffffff',
    accent: isDark ? '#60a5fa' : '#2563eb',
    up: intl ? CN_DOWN : CN_UP,
    down: intl ? CN_UP : CN_DOWN,
  };
  try {
    const styles = root && win?.getComputedStyle ? win.getComputedStyle(root) : null;
    if (!styles) return fallback;
    const pick = (token, fb) => styles.getPropertyValue(token).trim() || fb;
    return {
      mode: fallback.mode,
      text: pick('--text', fallback.text),
      muted: pick('--muted', fallback.muted),
      line: pick('--line', fallback.line),
      surface: pick('--surface', fallback.surface),
      accent: pick('--accent', fallback.accent),
      up: intl ? CN_DOWN : CN_UP,
      down: intl ? CN_UP : CN_DOWN,
    };
  } catch {
    return fallback;
  }
}

export function buildEChartsThemePatch(currentOption = {}, tokens = readChartThemeTokens()) {
  const patch = {
    backgroundColor: 'transparent',
    textStyle: { color: tokens.text },
    tooltip: {
      backgroundColor: tokens.surface,
      borderColor: tokens.line,
      textStyle: { color: tokens.text },
    },
  };

  if (Array.isArray(currentOption.xAxis) && currentOption.xAxis.length) {
    patch.xAxis = currentOption.xAxis.map(() => ({
      axisLine: { lineStyle: { color: tokens.line } },
      axisLabel: { color: tokens.muted },
      splitLine: { lineStyle: { color: tokens.line } },
    }));
  }
  if (Array.isArray(currentOption.yAxis) && currentOption.yAxis.length) {
    patch.yAxis = currentOption.yAxis.map(() => ({
      axisLine: { lineStyle: { color: tokens.line } },
      axisLabel: { color: tokens.muted },
      splitLine: { lineStyle: { color: tokens.line } },
    }));
  }
  if (Array.isArray(currentOption.legend) && currentOption.legend.length) {
    patch.legend = currentOption.legend.map(() => ({
      textStyle: { color: tokens.muted },
    }));
  }
  if (Array.isArray(currentOption.series) && currentOption.series.length) {
    let touchedSeries = false;
    const seriesPatch = currentOption.series.map((item) => {
      if (item?.type === 'candlestick') {
        touchedSeries = true;
        return {
          itemStyle: {
            color: tokens.up,
            color0: tokens.down,
            borderColor: tokens.up,
            borderColor0: tokens.down,
          },
        };
      }
      return {};
    });
    if (touchedSeries) patch.series = seriesPatch;
  }

  return patch;
}

export function refreshWorkspaceCharts(
  root = globalThis.document,
  {
    echarts = globalThis.echarts,
    Chart = globalThis.Chart,
    doc = globalThis.document,
    win = globalThis.window,
    logger = () => {},
  } = {},
) {
  if (!root || typeof root.querySelectorAll !== 'function') return 0;
  const tokens = readChartThemeTokens(doc, win);
  let updated = 0;

  if (echarts && typeof echarts.getInstanceByDom === 'function') {
    const nodes = root.querySelectorAll('[data-md-chart], [data-market-chart], [data-chart-id]');
    for (const node of nodes) {
      if (node.isConnected === false) continue;
      if (node.matches?.('[data-asset-echarts], [data-asset-chip-chart]')) continue;
      try {
        const instance = echarts.getInstanceByDom(node);
        if (!instance || instance.isDisposed?.()) continue;
        const currentOption = typeof instance.getOption === 'function' ? instance.getOption() || {} : {};
        instance.setOption(buildEChartsThemePatch(currentOption, tokens), false);
        updated += 1;
      } catch (error) {
        logger('workspace_chart_theme_refresh_failed', { error: error?.name || 'error' });
      }
    }
  }

  if (Chart && typeof Chart.getChart === 'function') {
    const canvases = root.querySelectorAll('canvas[data-capital-flow-canvas], canvas[data-chart-ready="true"]');
    for (const canvas of canvases) {
      if (canvas.isConnected === false) continue;
      try {
        const instance = Chart.getChart(canvas);
        if (!instance || !instance.options) continue;
        const opts = instance.options;
        if (opts.plugins?.legend?.labels) opts.plugins.legend.labels.color = tokens.text;
        if (opts.plugins?.tooltip) {
          opts.plugins.tooltip.backgroundColor = tokens.surface;
          opts.plugins.tooltip.titleColor = tokens.text;
          opts.plugins.tooltip.bodyColor = tokens.text;
          opts.plugins.tooltip.borderColor = tokens.line;
        }
        if (opts.scales && typeof opts.scales === 'object') {
          for (const axis of Object.values(opts.scales)) {
            if (!axis || typeof axis !== 'object') continue;
            if (axis.ticks) axis.ticks.color = tokens.muted;
            if (axis.grid) axis.grid.color = tokens.line;
          }
        }
        instance.update?.('none');
        updated += 1;
      } catch (error) {
        logger('workspace_chartjs_theme_refresh_failed', { error: error?.name || 'error' });
      }
    }
  }

  return updated;
}
