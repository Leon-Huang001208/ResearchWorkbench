import { escapeHTML as e } from './markdown.mjs';
import { safeLog } from './core.mjs';
import { executeDataTool, systemExportUrl } from './datahub-client.mjs';
import { assetHref } from './asset-navigation.mjs';
import { terminalIndices, decisionStrip, indexCollection, evidencePanels, portfolioPanel, createTerminalController } from './market-terminal.mjs';

const VIEWS = { overview: '总览', quotes: '沪深北行情', sectors: '板块与资金' };
const MARKET_STATES = { preopen: '盘前', auction: '集合竞价', open: '交易中', lunch: '午间休市', closed: '已收盘', non_trading: '非交易日', unknown: '交易状态待确认' };
const EXCHANGES = { all: '全部市场', SH: '上海', SZ: '深圳', BJ: '北京' };
const BOARDS = { all: '全部板块', main: '主板', star: '科创板', chinext: '创业板', beijing: '北交所' };
const PERIODS = { today: '今日', '5d': '5日', '10d': '10日' };
const BASE_SECTIONS = ['quotes', 'indices', 'industry', 'concept', 'calendar'];
const DEFAULT_FILTERS = { exchange: 'all', board: 'all', search: '', sort: 'change_pct', direction: 'desc', offset: 0, limit: 50, board_id: '' };
export const MARKET_COLUMNS = [
  ['code', '代码'], ['name', '名称'], ['price', '最新价', '元'], ['change', '涨跌额', '元'], ['change_pct', '涨跌幅', '%'],
  ['volume', '成交量', '股'], ['amount', '成交额', '元'], ['amplitude_pct', '振幅', '%'], ['turnover_rate_pct', '换手率', '%'],
  ['volume_ratio', '量比', '倍'], ['pe_dynamic', 'PE（动态）', '倍'], ['pb', 'PB', '倍'], ['total_market_cap', '总市值', '元'], ['float_market_cap', '流通市值', '元'],
];
const DEFAULT_COLUMNS = MARKET_COLUMNS.map(([key]) => key);
const DEFAULT_INDEX_COMPARISON = ['000001.SH', '000300.SH', '399006.SZ'];
const finite = value => value === null || value === undefined || value === '' || typeof value === 'boolean' || typeof value === 'string' && !value.trim() || !Number.isFinite(Number(value)) ? null : Number(value);
const array = value => Array.isArray(value) ? value : [];
const boardID = value => /^BK\d{4,6}$/.test(String(value || '')) ? String(value) : '';
const object = value => value && typeof value === 'object' && !Array.isArray(value) ? value : {};
export function marketNumber(value, digits = 2) { const n = finite(value); return n === null ? '—' : n.toLocaleString('zh-CN', { maximumFractionDigits: digits }); }
export function marketSign(value) { const n = finite(value); return n === null ? 'unknown' : n > 0 ? 'up' : n < 0 ? 'down' : 'flat'; }
const pct = value => { const n = finite(value); return n === null ? '—' : `${n > 0 ? '+' : ''}${marketNumber(n)}%`; };
const money = value => { const n = finite(value); return n === null ? '—' : Math.abs(n) >= 1e8 ? `${marketNumber(n / 1e8)}亿` : Math.abs(n) >= 1e4 ? `${marketNumber(n / 1e4)}万` : marketNumber(n); };
const stamp = value => { if (!value) return '未提供'; const date = new Date(value); return Number.isFinite(date.getTime()) ? date.toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false }) : String(value); };
const tradingDate = value => { if (!value) return ''; const date = new Date(value); return Number.isFinite(date.getTime()) ? new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(date) : ''; };
const signed = (value, formatter = pct) => `<span class="market-${marketSign(value)}">${e(formatter(value))}</span>`;
const empty = (message = '暂无已取得的行情快照，可点击刷新。') => `<p class="market-empty">${e(message)}</p>`;

export function marketHref(view = 'overview', board = '') {
  const params = new URLSearchParams({ view: Object.hasOwn(VIEWS, view) ? view : 'overview' });
  if (boardID(board)) params.set('board_id', board);
  return `#/market?${params}`;
}

export function marketQuoteParams(filters = {}, snapshotID = '') {
  const params = new URLSearchParams();
  const values = { ...DEFAULT_FILTERS, ...filters };
  for (const key of ['exchange', 'board', 'search', 'sort', 'direction', 'offset', 'limit', 'board_id']) if (values[key] !== '' && values[key] !== undefined) params.set(key, String(values[key]));
  if (snapshotID) params.set('snapshot_id', snapshotID);
  return params;
}

function metadata(section = {}) {
  const rows = array(section.rows), total = finite(section.provider_total);
  const received = section.row_count ?? section.summary?.total ?? (Object.hasOwn(section, 'rows') ? rows.length : null);
  const coverage = total === null ? '覆盖数未提供' : `${marketNumber(received, 0)} / ${marketNumber(total, 0)} 条`;
  const state = section.stale ? '陈旧 · 保留上次快照' : section.complete === false || section.pagination_complete === false ? '未完整' : section.complete ? '完整' : '待采集';
  const error = typeof section.error === 'string' ? section.error : section.error?.message || section.error?.code;
  const missing = Object.entries(object(section.missing)).filter(([, value]) => value !== null && value !== 0 && value !== false).map(([key, value]) => `${key}：${typeof value === 'object' ? JSON.stringify(value) : value}`);
  return `<details class="market-metadata"><summary><span class="market-state-pill ${section.stale || section.complete === false ? 'warning' : ''}">${e(state)}</span>${section.summary?.temporal_complete === false ? '<span class="market-state-pill warning">行情日不齐</span>' : ''}<span>${e(section.provider === 'eastmoney' ? '东方财富' : section.provider || '来源待确认')} · ${e(coverage)}</span><span>行情 ${e(section.trade_date ? `${section.trade_date}（日线）` : stamp(section.as_of))}</span></summary><div><p>采集：${e(stamp(section.retrieved_at))} · 北京时间</p>${section.summary?.quote_trade_date ? `<p>统计行情日：${e(section.summary.quote_trade_date)}</p>` : ''}${section.summary?.temporal_complete === false ? '<p>存在跨日或日期缺失记录；当日合计仅在时间口径确认后发布。</p>' : ''}${section.trade_date ? `<p>行情日：${e(section.trade_date)}（日线）</p>` : ''}${section.started_at ? `<p>采集区间：${e(stamp(section.started_at))} — ${e(stamp(section.retrieved_at))}</p>` : ''}${section.snapshot_id ? `<p>快照：${e(section.snapshot_id)}</p>` : ''}${error ? `<p class="market-error">本次刷新：${e(error)}</p>` : ''}${missing.length ? `<p>缺失：${e(missing.join('；'))}</p>` : ''}${array(section.limitations).map(item => `<p>${e(item)}</p>`).join('')}</div></details>`;
}

function panel(title, content, section = {}, extra = '') {
  return `<section class="market-panel ${extra}"><header><h2>${e(title)}</h2>${section.complete === false ? '<span class="market-state-pill warning">部分覆盖</span>' : ''}</header>${content}${metadata(section)}</section>`;
}

const COLORS = ['#69a8ff', '#e8b348', '#d07ef3', '#48c0b0', '#ec8da4', '#a5b66b', '#7ec5e8', '#b68e6b', '#a9a9e5', '#e7b6d0', '#9cc3a9', '#e4c994'];
function tradingMinute(value) {
  const text = String(value || '');
  const matches = text.match(/(?:T|\s|^)(\d{2}):(\d{2})/);
  let hour, minute;
  if (matches && !/[zZ]|[+-]\d\d:\d\d$/.test(text)) { hour = Number(matches[1]); minute = Number(matches[2]); }
  else {
    const date = new Date(value); if (!Number.isFinite(date.getTime())) return null;
    const parts = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hour12: false }).format(date).split(':');
    [hour, minute] = parts.map(Number);
  }
  const total = hour * 60 + minute;
  if (total < 570 || total > 900 || total > 690 && total < 780) return null;
  return total <= 690 ? total - 570 : total - 660;
}

function indexChart(rows, selected = DEFAULT_INDEX_COMPARISON) {
  const eligible = rows.filter(row => array(row.series).some(item => finite(item.change_pct) !== null));
  const legend = `<div class="market-chart-legend">${eligible.map((row, index) => `<label><input type="checkbox" data-market-index="${e(row.asset)}" ${selected.includes(row.asset) ? 'checked' : ''}><i style="background:${COLORS[index % COLORS.length]}"></i>${e(row.name)}</label>`).join('')}</div>`;
  const visible = eligible.filter(row => selected.includes(row.asset));
  const series = visible.map(row => ({ ...row, points: array(row.series).map(point => ({ ...point, x: tradingMinute(point.time), y: finite(point.change_pct) })).filter(point => point.x !== null && point.y !== null) }));
  const points = series.flatMap(row => row.points);
  if (!points.length) return eligible.length ? `${legend}${empty('当前指数曲线已隐藏或缺少可绘制时点，可勾选指数查看。')}` : empty('分时对比需要真实分时数据及昨收基准；当前尚未取得，不补造曲线。');
  let low = Math.min(0, ...points.map(point => point.y)), high = Math.max(0, ...points.map(point => point.y));
  const pad = Math.max(0.2, (high - low) * 0.12); low -= pad; high += pad;
  const x = value => 48 + value / 240 * 700;
  const y = value => 208 - (value - low) / (high - low) * 186;
  const grid = [low, (low + high) / 2, high].map(value => `<line x1="48" x2="748" y1="${y(value)}" y2="${y(value)}"/><text x="40" y="${y(value) + 4}" text-anchor="end">${e(marketNumber(value))}%</text>`).join('');
  const paths = series.map(row => {
    const color = COLORS[eligible.findIndex(item => item.asset === row.asset) % COLORS.length];
    const path = row.points.map((point, index) => `${!index || point.x - row.points[index - 1].x > 1.5 ? 'M' : 'L'}${x(point.x).toFixed(2)},${y(point.y).toFixed(2)}`).join(' ');
    return `<path d="${path}" fill="none" stroke="${color}" stroke-width="1.8"><title>${e(row.name)} · ${e(pct(row.points.at(-1)?.y))}</title></path>${row.points.length === 1 ? `<circle cx="${x(row.points[0].x)}" cy="${y(row.points[0].y)}" r="2.5" fill="${color}"/>` : ''}`;
  }).join('');
  const times = [[0, '09:30'], [60, '10:30'], [120, '11:30 / 13:00'], [180, '14:00'], [240, '15:00']].map(([value, label]) => `<text x="${x(value)}" y="233" text-anchor="middle">${label}</text>`).join('');
  return `${legend}<svg class="market-intraday" viewBox="0 0 780 246" role="img" aria-label="主要指数当日涨跌幅分时对比"><g class="market-chart-grid">${grid}</g><line class="market-zero-line" x1="48" x2="748" y1="${y(0)}" y2="${y(0)}"/>${paths}<g class="market-chart-axis">${times}</g></svg><p class="market-caption">相对真实昨收的涨跌幅 · 午间休市折叠 · 缺失时点不补值</p>`;
}

function breadthPanels(section = {}) {
  const summary = object(section.summary), breadth = { ...object(summary.breadth), ...summary };
  const metrics = [['down', '下跌', 'down'], ['flat', '平盘', 'flat'], ['up', '上涨', 'up']];
  const otherMetrics = [['unknown', '缺报价', 'unknown']];
  for (const [key, label] of [['suspended', '停牌'], ['unlisted', '未上市']]) if (Object.hasOwn(breadth, key)) otherMetrics.push([key, label, 'unknown']);
  const counts = metrics.map(([key]) => finite(breadth[key])); const total = counts.every(n => n !== null && n >= 0) ? counts.reduce((a, b) => a + b, 0) : null;
  const bars = total > 0 ? `<div class="market-breadth-bar" role="img" aria-label="下跌、平盘、上涨占有效报价的比例">${metrics.map(([key, label, tone]) => `<span class="market-bg-${tone}" style="width:${Number(breadth[key]) / total * 100}%" title="${label} ${marketNumber(breadth[key], 0)}"></span>`).join('')}</div>` : '';
  const denominator = total === null ? '有效报价家数不完整或无效，暂不展示比例。' : `比例条分母：有效报价 ${marketNumber(total, 0)} 只（下跌＋平盘＋上涨）。${total === 0 ? '暂无可展示比例。' : ''}`;
  const other = `<p class="market-caption">${e(denominator)}缺报价、停牌和未上市单列，不计入比例条。</p><div class="market-metric-grid market-breadth-other" role="group" aria-label="其他证券状态">${otherMetrics.map(([key, label, tone]) => `<div><span>${label}</span><strong class="market-${tone}">${e(marketNumber(breadth[key], 0))}<small>只</small></strong></div>`).join('')}</div>`;
  const limits = `<div class="market-metric-grid">${[['limit_up', '确认涨停', 'up'], ['limit_down', '确认跌停', 'down'], ['limit_unknown', '限价未知', 'unknown']].map(([key,label,tone]) => `<div><span>${label}</span><strong class="market-${tone}">${e(marketNumber(summary[key], 0))}<small>只</small></strong></div>`).join('')}</div><p class="market-caption">有效限价覆盖 ${e(marketNumber(summary.limit_covered,0))} 只；按来源逐股涨停价／跌停价判断。未知不当作未涨跌停，停牌及未上市不参与。</p>`;
  const previous = object(summary.previous_amount);
  const cards = `<div class="market-metric-grid market-breadth-counts">${metrics.map(([key, label, tone]) => `<div><span>${label}</span><strong class="market-${tone}">${e(marketNumber(breadth[key], 0))}<small>只</small></strong></div>`).join('')}</div>${bars}${other}<div class="market-volume-summary"><span>沪深北成交额</span><strong>${e(money(summary.amount))}<small>元</small></strong></div><p class="market-caption">完整股票池统计，与下方筛选和分页独立。来源明确的停牌、未上市不计入平盘；缺报价指其余证券的实际报价缺口。${summary.amount_scope_count !== undefined ? `成交额覆盖已上市 ${e(marketNumber(summary.amount_scope_count, 0))} 只；未上市单列。` : ''}涨跌停及昨日同口径成交额未提供时不推算。</p>${limits}<div class="market-volume-summary"><span>昨日同口径成交额${previous.trade_date ? ` · ${e(previous.trade_date)}` : ''}</span><strong>${e(money(previous.amount))}<small>元</small></strong></div><p class="market-caption">${e(previous.reason || '缺少可靠的昨日同口径成交额，不以指数或交易所混合统计替代。')}${previous.scope_count !== undefined ? ` 本次股票池 ${e(marketNumber(previous.scope_count,0))} 只，昨日金额缺口 ${e(marketNumber(previous.missing_count,0))} 只。` : ''}${previous.retrieved_at ? ` 采集：${e(stamp(previous.retrieved_at))}` : ''}${previous.source_snapshot_id ? ` 来源快照：${e(previous.source_snapshot_id)}` : ''}</p>`;
  const bins = array(summary.histogram), max = Math.max(1, ...bins.map(bin => finite(bin.count) || 0));
  const histogram = bins.length ? `<div class="market-histogram" role="img" aria-label="全市场涨跌幅区间家数">${bins.map(bin => `<div class="market-bin"><span>${e(marketNumber(bin.count, 0))}</span><i class="market-bg-${marketSign(bin.lower ?? bin.min ?? (String(bin.label).includes('-') || String(bin.label).includes('−') ? -1 : 1))}" style="height:${Math.max(1, Number(bin.count || 0) / max * 150)}px"></i><small>${e(bin.label)}</small></div>`).join('')}</div>` : empty('完整股票池取得后显示涨跌幅分布。');
  return panel('市场广度与成交', cards, section) + panel('涨跌幅分布', histogram, section);
}

function boardHeatmap(section = {}, kind = 'industry') {
  const rows = [...array(section.rows)].sort((a, b) => (finite(b.change_pct) ?? -Infinity) - (finite(a.change_pct) ?? -Infinity));
  return rows.length ? `<div class="market-heatmap">${rows.map(row => `<button type="button" data-market-action="members" data-board-id="${e(row.board_id)}" data-board-name="${e(row.name)}" data-kind="${kind}" class="market-heat-cell market-heat-${marketSign(row.change_pct)}" style="--heat-strength:${Math.min(0.52, 0.09 + Math.abs(finite(row.change_pct) || 0) * 0.045)}" title="${e(row.name)} · ${e(pct(row.change_pct))} · 点击查看成分股"><span>${e(row.name)}</span><strong>${e(pct(row.change_pct))}</strong></button>`).join('')}</div>` : empty('板块数据尚未取得，不切换到其他分类口径。');
}

function movers(section = {}) {
  const summary = object(section.summary);
  const ranking = (title, rows) => `<div><h3>${title}</h3>${array(rows).length ? `<ol class="market-ranking">${array(rows).slice(0, 10).map((row, index) => `<li><span class="market-rank-number">${index + 1}</span><a href="${e(assetHref(row.asset))}"><span>${e(row.name || row.asset)}</span><small>${e(row.asset)}</small></a>${signed(row.change_pct)}</li>`).join('')}</ol>` : empty('完整行情取得后显示排行。')}</div>`;
  return panel('全市场涨跌排行', `<div class="market-movers">${ranking('涨幅前十', summary.gainers)}${ranking('跌幅前十', summary.losers)}</div>`, section);
}

function overview(state) {
  const sections = state.snapshot?.sections || {};
  return `${decisionStrip(state)}${indexCollection(state, metadata(terminalIndices(state)))}${evidencePanels(state)}${panel('指数分时对比', indexChart(array(terminalIndices(state).rows), state.selectedIndices ?? DEFAULT_INDEX_COMPARISON), terminalIndices(state), 'market-index-comparison')}<div class="market-grid">${breadthPanels(sections.quotes)}${panel('行业热力图', boardHeatmap(sections.industry, 'industry'), sections.industry)}${panel('概念热力图', boardHeatmap(sections.concept, 'concept'), sections.concept)}</div>${movers(sections.quotes)}${portfolioPanel(state)}`;
}

function fieldValue(row, key) {
  if (key === 'code') return `<a href="${e(assetHref(row.asset))}">${e(row.code || row.asset)}</a><small>${e(row.exchange || '')}</small>`;
  if (key === 'name') {
    const labels = { suspended: '停牌', unlisted: '未上市', delisted: '已退市' };
    const limit = row.limit_status === 'up' ? '<small>涨停</small>' : row.limit_status === 'down' ? '<small>跌停</small>' : '';
    return `<a href="${e(assetHref(row.asset))}">${e(row.name || '名称未提供')}</a>${Object.hasOwn(labels, row.trade_status) ? `<small>${e(labels[row.trade_status])}</small>` : ''}${limit}`;
  }
  if (key === 'price' && ['last_traded_reference', 'previous_close_reference', 'suspended_reference'].includes(row.price_basis)) return `${e(marketNumber(row.price))}<small>${row.price_basis === 'previous_close_reference' ? '昨收参考' : '停牌参考价'}</small>`;
  if (key.endsWith('_pct')) return e(pct(row[key]));
  if (['amount', 'total_market_cap', 'float_market_cap', 'volume'].includes(key)) return e(money(row[key]));
  return e(marketNumber(row[key]));
}

function quoteTable(state) {
  const filters = { ...DEFAULT_FILTERS, ...state.filters }, result = state.quotes || {}, section = state.snapshot?.sections?.quotes || {};
  const columns = MARKET_COLUMNS.filter(([key]) => ['code', 'name'].includes(key) || (state.columns || DEFAULT_COLUMNS).includes(key));
  const options = (source, selected) => Object.entries(source).map(([key, label]) => `<option value="${e(key)}" ${selected === key ? 'selected' : ''}>${e(label)}</option>`).join('');
  const snapshotID = result.snapshot_id || section.snapshot_id || '';
  const canExport = Boolean(snapshotID) && section.complete !== false;
  const params = marketQuoteParams(filters, snapshotID);
  const exportParams = new URLSearchParams(params); exportParams.delete('offset'); exportParams.delete('limit');
  const total = Number(result.total || 0), page = Math.floor(filters.offset / filters.limit) + 1, pages = Math.max(1, Math.ceil(total / filters.limit));
  const members = filters.board_id ? state.snapshot?.sections?.[`members:${filters.board_id}`] : null;
  const exportHref = result.export_url || section.export_url || (snapshotID ? systemExportUrl('market', snapshotID) : '#');
  const selector = `<form class="market-filters" data-market-search><label>市场<select name="exchange" data-market-filter="exchange">${options(EXCHANGES, filters.exchange)}</select></label><label>板块<select name="board" data-market-filter="board">${options(BOARDS, filters.board)}</select></label><label class="market-search"><span>代码 / 名称</span><input id="market-search" type="search" name="search" data-market-search-draft aria-label="搜索股票代码或名称" value="${e(state.draftSearch ?? filters.search)}" maxlength="80" placeholder="搜索股票代码或名称" autocomplete="off"></label><button type="submit" class="button secondary small">搜索</button><a class="button secondary small" href="${e(exportHref)}" ${canExport ? 'download' : 'aria-disabled="true" data-market-disabled title="取得完整快照后可导出"'}>导出 CSV</a><details class="market-column-menu" ${state.columnMenuOpen ? 'open' : ''}><summary class="button secondary small" data-market-action="columns">显示列</summary><fieldset><legend class="sr-only">行情列</legend>${MARKET_COLUMNS.filter(([key]) => !['code', 'name'].includes(key)).map(([key, label]) => `<label><input type="checkbox" data-market-column-toggle="${key}" ${(state.columns || DEFAULT_COLUMNS).includes(key) ? 'checked' : ''}>${label}</label>`).join('')}</fieldset></details></form>`;
  const membership = filters.board_id ? `<div class="market-board-filter"><span>成分股：${e(state.boardName || filters.board_id)} · ${e(marketNumber(total, 0))} 只已匹配</span><button type="button" class="text-button" data-market-action="clear-board">清除板块筛选</button></div>${members ? metadata(members) : '<p class="market-caption">板块成员尚未取得；来源成分与全市场证券池的匹配覆盖待确认。</p>'}` : '';
  const table = array(result.items).length ? `<div class="market-table-wrap"><table class="market-table"><thead><tr>${columns.map(([key, label, unit]) => `<th scope="col" class="market-col-${key}" aria-sort="${filters.sort === key ? filters.direction === 'asc' ? 'ascending' : 'descending' : 'none'}"><button type="button" data-market-action="sort" data-sort="${key}">${e(label)}${filters.sort === key ? filters.direction === 'asc' ? ' ↑' : ' ↓' : ''}${unit ? `<small>${e(unit)}</small>` : ''}</button></th>`).join('')}</tr></thead><tbody>${array(result.items).map(row => `<tr>${columns.map(([key]) => `<td data-market-column="${key}" class="market-col-${key} ${['price', 'change', 'change_pct'].includes(key) ? `market-${marketSign(row.change_pct)}` : ''}">${fieldValue(row, key)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` : empty(state.loading || state.tableLoading ? '正在读取行情表…' : filters.search || filters.board_id ? '当前条件没有匹配股票。' : '尚无股票行情快照，请刷新。');
  const pagination = `<footer class="market-pagination"><span>共 ${e(marketNumber(total, 0))} 只 · ${page} / ${pages} 页${state.tableLoading ? ' · 读取中' : ''}</span><label>每页<select data-market-filter="limit">${[25, 50, 100, 200].map(size => `<option value="${size}" ${filters.limit === size ? 'selected' : ''}>${size}</option>`).join('')}</select></label><button type="button" class="button secondary small" data-market-action="prev" ${filters.offset <= 0 || state.tableLoading ? 'disabled' : ''}>上一页</button><button type="button" class="button secondary small" data-market-action="next" ${filters.offset + filters.limit >= total || state.tableLoading ? 'disabled' : ''}>下一页</button></footer>`;
  return panel('沪深北股票行情', `${selector}${membership}${table}${pagination}`, section, 'market-quotes-panel');
}

function sectorsPage(state) {
  const kind = state.kind || 'industry', period = state.period || 'today', sections = state.snapshot?.sections || {}, boards = sections[kind] || {}, flows = sections[`flows:${kind}:${period}`] || {};
  const sorted = [...array(flows.rows)].sort((a, b) => (finite(b.main_net) ?? -Infinity) - (finite(a.main_net) ?? -Infinity));
  const table = sorted.length ? `<div class="market-table-wrap market-flow-wrap"><table class="market-table market-flow-table"><thead><tr>${['板块', '涨跌幅', '主力净流入（元）', '主力净占比', '超大单（元）', '大单（元）', '中单（元）', '小单（元）'].map(name => `<th>${name}</th>`).join('')}</tr></thead><tbody>${sorted.map(row => `<tr><td><button class="text-button" type="button" data-market-action="members" data-board-id="${e(row.board_id)}" data-board-name="${e(row.name)}">${e(row.name)}</button></td><td>${signed(row.change_pct)}</td><td>${signed(row.main_net, money)}</td><td>${e(pct(row.main_ratio_pct))}</td>${['super_net', 'large_net', 'medium_net', 'small_net'].map(key => `<td>${signed(row[key], money)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` : empty('尚无该分类与期间的资金数据，可点击刷新。');
  const marketFlow = array(flows.summary?.market_flow?.history_rows || flows.summary?.market_flow?.rows || flows.summary?.market_flow);
  const ownFlowMeta = object(flows.summary?.market_flow);
  const marketFlowMeta = { ...ownFlowMeta, stale: Boolean(ownFlowMeta.stale || flows.stale), error: flows.error || ownFlowMeta.error };
  const history = marketFlow.length ? `<p class="market-caption">快照来源 ${e(marketNumber(ownFlowMeta.row_count,0))} 日 · 已留存 ${e(marketNumber(ownFlowMeta.history_count ?? marketFlow.length,0))} 日 · 目标最近30个交易日${marketFlow.length < 30 ? '，历史未补齐' : '，连续性以来源实际日期为准'}。只留存实际取得的同源日线，不补造空白日期。</p><div class="market-table-wrap market-flow-wrap"><table class="market-table market-flow-table"><thead><tr>${['日期','主力净流入（元）','超大单（元）','大单（元）','中单（元）','小单（元）','采集时间（北京）'].map(label => `<th>${label}</th>`).join('')}</tr></thead><tbody>${marketFlow.slice(-30).reverse().map(row => `<tr><td>${e(row.date || row.as_of)}</td>${['main_net','super_net','large_net','medium_net','small_net'].map(key=>`<td>${signed(row[key],money)}</td>`).join('')}<td>${e(stamp(row.retrieved_at || ownFlowMeta.retrieved_at))}</td></tr>`).join('')}</tbody></table></div><p class="market-caption">日线 · 沪深口径，不包含北交所；板块今日／5日／10日选项不改变此历史表。</p>` : empty('尚未取得沪深大盘资金流。北交所不计入此项，机构／散户资金分时未提供。');
  return `<div class="market-section-toolbar"><div class="market-segmented" aria-label="板块分类">${[['industry', '行业'], ['concept', '概念']].map(([key, label]) => `<button type="button" data-market-action="kind" data-kind="${key}" aria-pressed="${kind === key}">${label}</button>`).join('')}</div><label>资金期间<select data-market-period>${Object.entries(PERIODS).map(([key, label]) => `<option value="${key}" ${period === key ? 'selected' : ''}>${label}</option>`).join('')}</select></label><span class="market-caption">东方财富分类 · 不与 Wind 行业口径混用</span></div>${panel(`${kind === 'industry' ? '行业' : '概念'}涨跌全景`, boardHeatmap(boards, kind), boards)}${panel(`${PERIODS[period]}板块资金流向`, table, flows)}${panel('沪深大盘资金流', history, marketFlowMeta)}`;
}

export function renderMarketPage(input = {}, route = {}) {
  const state = { ...input }, view = route.marketView || state.view || 'overview';
  state.view = Object.hasOwn(VIEWS, view) ? view : 'overview';
  const market = state.snapshot?.market_state || {}, known = MARKET_STATES[market.state] || MARKET_STATES.unknown;
  const busy = state.loading || state.refreshing;
  return `<div class="market-page" data-market-page><header class="market-page-heading"><div><p class="market-eyebrow">CHINA EQUITY MARKET</p><h1>全市场概览</h1><p class="market-subtitle">沪 · 深 · 北 A 股 <span class="market-state-pill ${market.state === 'open' ? 'active' : ''}">${e(known)}</span>${market.trade_date ? `<span>${e(market.trade_date)}</span>` : ''}</p></div><div class="market-actions"><span class="market-refresh-label">${state.paused ? '自动刷新已暂停' : market.state === 'unknown' || !market.state ? '交易日历待确认 · 手动刷新' : market.state === 'open' || market.state === 'auction' ? '行情 30秒 · 板块资金 60秒' : '交易时段自动刷新'}</span><button type="button" class="button secondary small" data-market-action="pause" aria-pressed="${Boolean(state.paused)}">${state.paused ? '恢复自动' : '暂停自动'}</button>${busy ? '<button type="button" class="button secondary small" data-market-action="cancel">取消采集</button>' : ''}<button type="button" class="button small" data-market-action="refresh" ${busy ? 'disabled' : ''}>${busy ? '更新中…' : '刷新行情'}</button></div></header><nav class="market-tabs" aria-label="全市场概览页面">${Object.entries(VIEWS).map(([key, label]) => `<a href="${e(marketHref(key))}" ${state.view === key ? 'aria-current="page" class="active"' : ''}>${label}</a>`).join('')}</nav>${state.error ? `<div class="notice warning market-error" role="alert">${e(state.error)}</div>` : ''}${state.notice ? `<p class="market-notice" role="status">${e(state.notice)}</p>` : ''}${state.loading && !state.snapshot ? '<p class="market-loading" role="status">正在读取市场快照…</p>' : ''}<div class="market-page-body" aria-busy="${Boolean(state.loading)}">${state.view === 'quotes' ? quoteTable(state) : state.view === 'sectors' ? sectorsPage(state) : overview(state)}</div><p class="market-footnote">行情按来源实际返回展示；部分覆盖、陈旧与缺失数据分别标识。页面浏览与自动刷新不会创建研究会话。</p></div>`;
}

export function createMarketController({ api, onChange = () => {}, onNavigate = hash => { globalThis.location.hash = hash; }, documentRef = globalThis.document, storage, setTimer = globalThis.setTimeout.bind(globalThis), clearTimer = globalThis.clearTimeout.bind(globalThis) } = {}) {
  if (!api?.request) throw new TypeError('market API request is required');
  const state = { view: 'overview', snapshot: null, quotes: { items: [], total: 0 }, filters: { ...DEFAULT_FILTERS }, draftSearch: '', columns: [...DEFAULT_COLUMNS], kind: 'industry', period: 'today', selectedIndices: [...DEFAULT_INDEX_COMPARISON], loading: false, tableLoading: false, refreshing: false, paused: false, error: '', notice: '', boardName: '' };
  const preferenceKey = `rwb:${globalThis.__RWB_USER_ID__ || 'local'}:market-columns-v1`;
  if (storage === undefined) { try { storage = globalThis.localStorage; } catch { safeLog('market_preferences_unavailable', { status: 'failed' }); } }
  try { const saved = JSON.parse(storage?.getItem(preferenceKey) || 'null'); if (Array.isArray(saved)) state.columns = DEFAULT_COLUMNS.filter(key => ['code', 'name'].includes(key) || saved.includes(key)); } catch { safeLog('market_preferences_read_failed', { status: 'failed' }); }
  let generation = 0, tableGeneration = 0, boardSelectionGeneration = 0, initialIndexAttempted = false, boardAbort, active = false, disposed = false, route = {}, abort = new AbortController();
  const timers = new Set(), refreshes = new Map();
  const controller = { state, api, document: documentRef };
  const terminalController = createTerminalController({ state, api, changed: () => changed(), storage, visible: () => visible() });
  const visible = () => active && !disposed && !documentRef?.hidden;
  const trading = () => ['open', 'auction'].includes(state.snapshot?.market_state?.state);
  const changed = () => { if (!disposed) onChange(); };
  function stopTimers() { for (const timer of timers) clearTimer(timer); timers.clear(); }
  function cancel(leave = true) { terminalController.cancel(leave); generation++; tableGeneration++; boardSelectionGeneration++; boardAbort?.abort(); boardAbort = null; stopTimers(); abort.abort(); abort = new AbortController(); refreshes.clear(); state.loading = false; state.refreshing = false; state.tableLoading = false; if (leave) active = false; }
  function later(fn, ms) { let timer; timer = setTimer(() => { timers.delete(timer); void fn(); }, ms); timers.add(timer); }
  function sectionsForView() { return state.view === 'sectors' ? [state.kind, 'flows', 'calendar'] : state.view === 'quotes' ? ['quotes', 'calendar'] : BASE_SECTIONS; }
  function projectSectionFromTool(sectionKey, res) {
    const meta = object(res?.provider_metadata);
    const rows = array(res?.rows);
    const complete = meta.complete ?? (res?.status === 'complete');
    const paginationComplete = res?.manifest?.pagination_complete ?? meta.pagination_complete ?? complete;
    const snapshotId = res?.dataset_id || res?.query_id || null;
    return {
      section: sectionKey,
      snapshot_id: snapshotId,
      export_url: res?.export_url || null,
      rows,
      row_count: res?.row_count ?? rows.length,
      provider_total: res?.manifest?.provider_total ?? meta.provider_total ?? rows.length,
      summary: object(meta.summary),
      missing: object(meta.missing),
      limitations: array(res?.limitations),
      as_of: res?.as_of || null,
      retrieved_at: meta.retrieved_at || res?.retrieved_at || null,
      started_at: meta.started_at || null,
      provider: res?.provider || res?.source || null,
      complete: Boolean(complete),
      pagination_complete: Boolean(paginationComplete),
      stale: res?.data_success === false || Boolean(meta.stale),
      ...(res?.data_success === false ? { error: { code: 'market_fetch_failed', message: array(res?.limitations)[0] || '部分市场采集失败，请查看区块来源与缺口。' } } : {}),
      ...(meta.index_set ? { index_set: meta.index_set } : {}),
      ...(meta.quote_trade_date ? { quote_trade_date: meta.quote_trade_date } : {}),
      ...(meta.temporal_complete !== undefined ? { temporal_complete: meta.temporal_complete } : {}),
    };
  }
  function projectQuotesTable() {
    const filters = { ...DEFAULT_FILTERS, ...state.filters };
    const section = state.snapshot?.sections?.quotes || {};
    let rows = array(section.rows);
    if (filters.board_id) {
      const membership = state.snapshot?.sections?.[`members:${filters.board_id}`];
      if (membership && Array.isArray(membership.rows)) {
        const allowedAssets = new Set(membership.rows.map(r => r.asset || r.code).filter(Boolean));
        rows = rows.filter(row => allowedAssets.has(row.asset) || allowedAssets.has(row.code));
      }
    }
    if (filters.exchange && filters.exchange !== 'all') rows = rows.filter(row => row.exchange === filters.exchange);
    if (filters.board && filters.board !== 'all') rows = rows.filter(row => row.board === filters.board);
    const needle = String(filters.search || '').trim().toLocaleLowerCase();
    if (needle) {
      rows = rows.filter(row => `${row.asset || ''} ${row.code || ''} ${row.name || ''}`.toLocaleLowerCase().includes(needle));
    }
    const sortKey = DEFAULT_COLUMNS.includes(filters.sort) ? filters.sort : 'change_pct';
    const numericSort = !['code', 'name'].includes(sortKey);
    const validRows = [], missingRows = [];
    for (const row of rows) {
      const value = row?.[sortKey];
      if (numericSort) {
        const n = finite(value);
        if (n === null) missingRows.push(row);
        else validRows.push(row);
      } else {
        if (value === null || value === undefined || value === '') missingRows.push(row);
        else validRows.push(row);
      }
    }
    const dir = filters.direction === 'asc' ? 1 : -1;
    validRows.sort((a, b) => numericSort
      ? (Number(a[sortKey]) - Number(b[sortKey])) * dir
      : String(a[sortKey] || '').localeCompare(String(b[sortKey] || '')) * dir);
    const sorted = [...validRows, ...missingRows];
    const offset = Math.max(0, Number(filters.offset) || 0);
    const limit = Math.max(1, Number(filters.limit) || 50);
    return {
      items: sorted.slice(offset, offset + limit),
      total: sorted.length,
      snapshot_id: section.snapshot_id || null,
      export_url: section.export_url || null,
    };
  }
  function toolCallForSection(section, extra = {}) {
    const kind = ['industry', 'concept'].includes(extra.kind) ? extra.kind : state.kind;
    const period = Object.hasOwn(PERIODS, extra.period) ? extra.period : state.period;
    const indexSet = extra.index_set || 'terminal-v2';
    if (section === 'quotes') return { key: 'quotes', tool: 'get_stock_quote', args: { exchange: 'ALL' } };
    if (section === 'indices') return { key: indexSet === 'core-v1' ? 'indices' : `indices:${indexSet}`, tool: 'get_index_quote', args: { index_set: indexSet, refresh: Boolean(extra.refresh) } };
    if (section === 'industry' || section === 'concept') return { key: section, tool: 'get_index_profile', args: { dataset: 'boards', kind: section } };
    if (section === 'flows') return { key: `flows:${kind}:${period}`, tool: 'get_index_profile', args: { dataset: 'flows', kind, period } };
    if (section === 'members') return { key: `members:${extra.board_id}`, tool: 'get_index_profile', args: { dataset: 'members', kind, board_id: extra.board_id } };
    const year = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric' }).format(new Date());
    return { key: 'calendar', tool: 'get_trading_calendar', args: { market: 'CN', start_date: `${year}-01-01`, end_date: `${year}-12-31` } };
  }
  function upgradeInitialIndices(ticket = generation) {
    if (ticket !== generation || !visible() || state.paused || state.loading || state.view !== 'overview' || state.catalog?.default_set !== 'terminal-v2' || initialIndexAttempted) return;
    const sections = state.snapshot?.sections;
    if (!sections?.indices?.snapshot_id || sections['indices:terminal-v2']?.snapshot_id) return;
    safeLog('market_terminal_initial_upgrade', { status: 'started', method: 'POST' });
    void refresh(['indices']).then(schedule);
  }
  function schedule() {
    stopTimers(); if (!visible() || state.paused || !state.snapshot?.market_state?.state || state.snapshot.market_state.state === 'unknown') return;
    const ticket = generation;
    const clock = async () => {
      if (ticket !== generation || !visible() || state.paused) return;
      const previous = state.snapshot?.market_state?.state;
      try {
        if (!await loadSnapshot(ticket, abort.signal)) return;
        if (previous !== state.snapshot?.market_state?.state) { if (trading()) await refresh(sectionsForView()); schedule(); return; }
      } catch (error) { if (ticket === generation && error.name !== 'AbortError') { state.error = error.message || '市场时段状态读取失败。'; changed(); safeLog('market_clock_read_failed', { status: 'failed', method: 'GET' }); } }
      if (ticket === generation && visible() && !state.paused) later(clock, 60000);
    };
    later(clock, 60000);
    if (!trading()) return;
    const repeat = (chooseSections, ms) => {
      const run = async () => {
        if (ticket !== generation || !visible() || state.paused || !trading()) return;
        await refresh(chooseSections());
        if (ticket === generation && visible() && !state.paused && trading()) later(run, ms);
      };
      later(run, ms);
    };
    repeat(() => ['quotes', 'indices'], 30000);
    repeat(() => state.view === 'sectors' ? [state.kind, 'flows'] : ['industry', 'concept'], 60000);
  }
  async function loadSnapshot(ticket, signal, isCurrent = () => true) {
    const result = await api.request('/market', { signal });
    if (ticket !== generation || !visible() || !isCurrent()) return false;
    state.snapshot = {
      ...(state.snapshot || {}),
      ...result,
      sections: { ...(state.snapshot?.sections || {}), ...(result?.sections || {}) },
    };
    changed();
    return true;
  }
  async function loadQuotes() {
    if (!visible() || state.view !== 'quotes') return;
    const ticket = generation, tableTicket = ++tableGeneration;
    state.tableLoading = true; changed();
    try {
      if (!state.snapshot?.sections?.quotes?.snapshot_id) {
        const res = await executeDataTool(api, 'get_stock_quote', { exchange: 'ALL' }, { scope: 'market', refresh: false, signal: abort.signal });
        if (ticket !== generation || tableTicket !== tableGeneration || !visible()) return;
        state.snapshot = {
          ...(state.snapshot || { market_state: { state: 'unknown' }, inflight: [] }),
          sections: { ...(state.snapshot?.sections || {}), quotes: projectSectionFromTool('quotes', res) },
        };
      }
      state.quotes = projectQuotesTable();
    } catch (error) {
      if (ticket !== generation || tableTicket !== tableGeneration || error.name === 'AbortError') return;
      state.error = error.message || '行情表读取失败。'; safeLog('market_quotes_failed', { status: 'failed', method: 'POST' });
    } finally { if (ticket === generation && tableTicket === tableGeneration) { state.tableLoading = false; changed(); } }
  }
  async function refresh(sections = sectionsForView(), extra = {}, context = {}) {
    if (!visible()) return;
    if (sections.includes('indices')) initialIndexAttempted = true;
    const key = `${sections.join(',')}:${state.kind}:${state.period}:${extra.board_id || ''}:${context.selection || ''}`;
    if (refreshes.has(key)) return refreshes.get(key);
    const ticket = generation, signal = context.signal ? AbortSignal.any([abort.signal, context.signal]) : abort.signal;
    const isCurrent = () => ticket === generation && visible() && !signal.aborted && (!context.isCurrent || context.isCurrent());
    const forceRefresh = context.forceRefresh !== false;
    const work = (async () => {
      state.refreshing = true; state.error = ''; state.notice = ''; changed();
      try {
        const calls = sections.map(section => toolCallForSection(section, { ...extra, refresh: forceRefresh }));
        const results = await Promise.all(calls.map(item =>
          executeDataTool(api, item.tool, item.args, { scope: 'market', refresh: forceRefresh, signal }),
        ));
        if (!isCurrent()) return false;
        const nextSections = { ...(state.snapshot?.sections || {}) };
        let hadFailure = false;
        let failureMessage = '';
        results.forEach((res, idx) => {
          const item = calls[idx];
          const projected = projectSectionFromTool(item.key, res);
          if (res?.data_success === false || res?.status === 'failed') {
            hadFailure = true;
            failureMessage = failureMessage || projected.error?.message || '部分市场采集失败，请查看区块来源与缺口。';
            if (nextSections[item.key]?.snapshot_id) {
              nextSections[item.key] = { ...nextSections[item.key], stale: true, error: projected.error };
            } else {
              nextSections[item.key] = projected;
            }
          } else {
            nextSections[item.key] = projected;
            if (item.key === 'indices:terminal-v2' && !nextSections.indices) nextSections.indices = projected;
          }
        });
        state.snapshot = {
          ...(state.snapshot || { market_state: { state: 'unknown' }, inflight: [] }),
          sections: nextSections,
        };
        if (hadFailure) state.error = failureMessage;
        if (state.view === 'quotes') state.quotes = projectQuotesTable();
        if (isCurrent()) void terminalController.analysis();
        changed();
        safeLog('market_refresh_finished', { status: hadFailure ? 'failed' : 'completed', method: 'POST' });
        return isCurrent() && !hadFailure;
      } catch (error) {
        if (!isCurrent() || error.name === 'AbortError') return false;
        state.error = error.message || '市场刷新失败，已保留原快照。'; safeLog('market_refresh_failed', { status: 'failed', method: 'POST' });
        return false;
      } finally {
        if (ticket === generation) { refreshes.delete(key); state.refreshing = refreshes.size > 0; changed(); }
      }
    })();
    refreshes.set(key, work); return work;
  }
  async function activate(nextRoute = {}) {
    if (disposed) return;
    cancel(); active = true; initialIndexAttempted = false; route = { ...nextRoute }; const ticket = generation;
    const nextView = route.marketView || route.view || route.params?.get?.('view') || 'overview';
    state.view = Object.hasOwn(VIEWS, nextView) ? nextView : 'overview';
    state.filters.board_id = boardID(route.marketBoardId || route.marketBoard || route.params?.get?.('board_id'));
    state.filters.offset = 0; state.loading = true; state.error = ''; changed();
    void terminalController.activate().then(() => upgradeInitialIndices(ticket));
    try {
      if (!await loadSnapshot(ticket, abort.signal)) return;
      const missing = sectionsForView().filter(key => !(key === 'indices' ? terminalIndices(state) : state.snapshot?.sections?.[key === 'flows' ? `flows:${state.kind}:${state.period}` : key])?.snapshot_id);
      if (missing.length) await refresh(missing, {}, { forceRefresh: false });
      await loadQuotes();
      if (ticket !== generation) return;
      if (state.filters.board_id && !state.snapshot?.sections?.[`members:${state.filters.board_id}`]?.snapshot_id) {
        await refresh(['members'], { board_id: state.filters.board_id }, { forceRefresh: false });
      }
    } catch (error) {
      if (ticket !== generation || error.name === 'AbortError') return;
      state.error = error.message || '市场快照读取失败。'; safeLog('market_load_failed', { status: 'failed', method: 'GET' });
    } finally { if (ticket === generation) { state.loading = false; changed(); upgradeInitialIndices(ticket); schedule(); } }
  }
  function setPaused(value) { state.paused = Boolean(value); if (state.paused) { cancel(false); state.notice = '自动刷新已暂停，仍可手动刷新。'; } else { state.notice = ''; upgradeInitialIndices(); schedule(); } changed(); }
  async function openBoard(id, name, kind) {
    if (!boardID(id)) return;
    const ticket = generation, selection = ++boardSelectionGeneration;
    boardAbort?.abort();
    const selectionAbort = new AbortController(); boardAbort = selectionAbort;
    const isCurrent = () => ticket === generation && selection === boardSelectionGeneration && visible() && !selectionAbort.signal.aborted;
    state.boardName = name || id;
    try {
      const ready = await refresh(['members'], { board_id: id, kind: ['industry', 'concept'].includes(kind) ? kind : state.kind }, { signal: selectionAbort.signal, selection, isCurrent });
      if (ready && isCurrent()) onNavigate(marketHref('quotes', id));
    } finally { if (boardAbort === selectionAbort) boardAbort = null; }
  }
  function handleClick(event) {
    const disabled = event.target?.closest?.('[data-market-disabled]'); if (disabled) { event.preventDefault(); return true; }
    const target = event.target?.closest?.('[data-market-action]'); if (!target) return false;
    event.preventDefault(); const data = target.dataset;
    if (terminalController.click(data)) return true;
    if (data.marketAction === 'refresh') void refresh().then(schedule);
    else if (data.marketAction === 'pause') setPaused(!state.paused);
    else if (data.marketAction === 'columns') { state.columnMenuOpen = !state.columnMenuOpen; changed(); }
    else if (data.marketAction === 'cancel') { cancel(false); state.notice = '本页采集已取消，保留已有快照。'; changed(); schedule(); }
    else if (data.marketAction === 'members') void openBoard(data.boardId, data.boardName, data.kind);
    else if (data.marketAction === 'clear-board') { boardSelectionGeneration++; boardAbort?.abort(); boardAbort = null; state.filters.board_id = ''; state.boardName = ''; onNavigate(marketHref('quotes')); }
    else if (data.marketAction === 'kind' && ['industry', 'concept'].includes(data.kind)) { state.kind = data.kind; changed(); void refresh([state.kind, 'flows']).then(schedule); }
    else if (data.marketAction === 'sort' && DEFAULT_COLUMNS.includes(data.sort)) { state.filters.direction = state.filters.sort === data.sort && state.filters.direction === 'desc' ? 'asc' : 'desc'; state.filters.sort = data.sort; state.filters.offset = 0; void loadQuotes(); }
    else if (['prev', 'next'].includes(data.marketAction)) { state.filters.offset = Math.max(0, state.filters.offset + (data.marketAction === 'next' ? 1 : -1) * state.filters.limit); void loadQuotes(); }
    return true;
  }
  function handleChange(event) {
    const target = event.target, data = target?.dataset || {};
    if ('marketCsvFile' in data) { void terminalController.file(target); return true; }
    if (terminalController.input(target)) return true;
    if (data.marketFilter) {
      const key = data.marketFilter;
      if (key === 'exchange' && Object.hasOwn(EXCHANGES, target.value) || key === 'board' && Object.hasOwn(BOARDS, target.value)) state.filters[key] = target.value;
      else if (key === 'limit' && [25, 50, 100, 200].includes(Number(target.value))) state.filters.limit = Number(target.value);
      else return false;
      state.filters.offset = 0; void loadQuotes(); return true;
    }
    if ('marketPeriod' in data && Object.hasOwn(PERIODS, target.value)) { state.period = target.value; changed(); void refresh(['flows']).then(schedule); return true; }
    if (data.marketColumnToggle && DEFAULT_COLUMNS.includes(data.marketColumnToggle)) {
      state.columns = DEFAULT_COLUMNS.filter(key => ['code', 'name'].includes(key) || key === data.marketColumnToggle ? ['code', 'name'].includes(key) || target.checked : state.columns.includes(key));
      try { storage?.setItem(preferenceKey, JSON.stringify(state.columns)); } catch { safeLog('market_preferences_write_failed', { status: 'failed' }); }
      changed(); return true;
    }
    if (data.marketIndex) {
      const current = new Set(state.selectedIndices ?? DEFAULT_INDEX_COMPARISON);
      current.delete('__none__');
      if (target.checked) current.add(data.marketIndex); else current.delete(data.marketIndex);
      state.selectedIndices = current.size ? [...current] : ['__none__']; changed(); return true;
    }
    return false;
  }
  function handleSubmit(event) {
    const form = event.target;
    if (form?.matches?.('[data-market-portfolio-form]')) { event.preventDefault(); void terminalController.preview(); return true; }
    if (form?.matches?.('[data-market-index-search]')) { event.preventDefault(); state.indexSearch = state.indexSearchDraft || ''; changed(); return true; }
    if (!form?.matches?.('[data-market-search]')) return false;
    event.preventDefault(); state.filters.search = String(form.elements?.namedItem?.('search')?.value ?? form.elements?.search?.value ?? state.draftSearch).trim().slice(0, 80); state.draftSearch = state.filters.search; state.filters.offset = 0; void loadQuotes(); return true;
  }
  function handleInput(event) { const target = event.target; if (terminalController.input(target)) return true; if (!target?.dataset || !('marketSearchDraft' in target.dataset)) return false; state.draftSearch = String(target.value || '').slice(0, 80); return true; }
  function visibilityChanged() { if (documentRef?.hidden) { cancel(false); changed(); } else if (active && !disposed) void activate(route); }
  documentRef?.addEventListener?.('visibilitychange', visibilityChanged);
  function dispose() { cancel(); disposed = true; documentRef?.removeEventListener?.('visibilitychange', visibilityChanged); }
  Object.assign(controller, { activate, cancel, dispose, refresh, loadQuotes, handleClick, handleChange, handleSubmit, handleInput, setPaused });
  return controller;
}
