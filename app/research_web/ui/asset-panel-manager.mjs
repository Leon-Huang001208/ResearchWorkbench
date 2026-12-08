import {escapeHTML as e} from './markdown.mjs';
import {DEFAULT_FAVORITES, INDICATOR_CATALOG, INDICATOR_RULES, UNAVAILABLE_INDICATORS, indicatorTitle, normalizeFavorites, normalizeIndicatorSettings} from './asset-indicator-library.mjs';

export const CHART_PRESETS_STORAGE_KEY = 'rwb-chart-presets-v1';
const DEFAULT_PANELS = ['volume', 'macd'];
const PARAMETER_LABELS={short:'短周期',middle:'中周期',long:'长周期',period:'周期',fast:'快线周期',slow:'慢线周期',signal:'信号周期',k:'K 平滑',d:'D 平滑',deviation:'标准差倍数',step:'步长',maximum:'步长上限',adx:'ADX 平滑',average:'均线周期'};

function normalizePanelsList(panels) {
  if (!Array.isArray(panels)) return [...DEFAULT_PANELS];
  return [...new Set(panels.filter(id => Object.hasOwn(INDICATOR_RULES, id)))];
}

export function readStoredChartPresets() {
  try {
    const raw = globalThis.localStorage?.getItem?.(CHART_PRESETS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(item => item && typeof item.id === 'string' && typeof item.name === 'string' && item.config && typeof item.config === 'object')
      .slice(0, 8)
      .map(item => ({
        id: item.id,
        name: item.name.trim().slice(0, 20),
        config: {
          panels: normalizePanelsList(item.config.panels),
          favorites: normalizeFavorites(item.config.favorites),
          indicator_settings: normalizeIndicatorSettings(item.config.indicator_settings || {}),
          ...(item.config.chip_settings && typeof item.config.chip_settings === 'object' ? { chip_settings: item.config.chip_settings } : {}),
        },
      }))
      .filter(item => item.name.length > 0);
  } catch {
    return [];
  }
}

export function writeStoredChartPresets(presets = []) {
  try {
    globalThis.localStorage?.setItem?.(CHART_PRESETS_STORAGE_KEY, JSON.stringify((Array.isArray(presets) ? presets : []).slice(0, 8)));
  } catch { /* Ignore storage quota / sandbox errors. */ }
}

function presetFingerprint(config = {}) {
  return JSON.stringify({
    panels: normalizePanelsList(config.panels),
    favorites: normalizeFavorites(config.favorites),
    indicator_settings: normalizeIndicatorSettings(config.indicator_settings || config.indicatorSettings || {}),
  });
}

export function activePresetIdFor(state = {}, presets = readStoredChartPresets()) {
  const current = presetFingerprint({
    panels: state.panels,
    favorites: state.favorites,
    indicator_settings: state.indicatorSettings || state.indicator_settings,
  });
  const defaultFp = presetFingerprint({
    panels: DEFAULT_PANELS,
    favorites: DEFAULT_FAVORITES,
    indicator_settings: normalizeIndicatorSettings({}),
  });
  if (current === defaultFp) return 'default';
  const hit = presets.find(p => presetFingerprint(p.config) === current);
  return hit ? hit.id : '';
}

function panelNamesText(panels = []) {
  const names = normalizePanelsList(panels).map(id => INDICATOR_CATALOG.find(item => item.id === id)?.name || id);
  return names.length ? names.join(' / ') : '无副图';
}

export function indicatorStrip(state={}) {
  const panels=[...new Set((Array.isArray(state.panels)?state.panels:['volume','macd']).filter(id=>Object.hasOwn(INDICATOR_RULES,id)))];
  const favorites=Array.isArray(state.favorites)?normalizeFavorites(state.favorites):[...DEFAULT_FAVORITES];
  const items=[...new Set([...favorites,...panels])];
  const presets=readStoredChartPresets();
  const activePreset=presets.length?activePresetIdFor(state,presets):'';
  const presetBar=presets.length
    ? `<span class="asset-ind-strip-sep" aria-hidden="true"></span><div class="asset-ind-preset-quick" role="group" aria-label="快捷切换配置方案"><button type="button" class="kline-btn asset-ind-preset-pill${activePreset==='default'?' is-active':''}" data-asset-chart-action="indicator-preset-default" aria-pressed="${activePreset==='default'}" title="默认方案：成交量 / MACD">默认</button>${presets.map(p=>`<button type="button" class="kline-btn asset-ind-preset-pill${activePreset===p.id?' is-active':''}" data-asset-chart-action="indicator-preset-${e(p.id)}" aria-pressed="${activePreset===p.id}" title="${e(`${p.name}：${panelNamesText(p.config.panels)}`)}">${e(p.name)}</button>`).join('')}</div>`
    : '';
  return `<div class="asset-indicator-strip" role="toolbar" aria-label="副图指标开关">${items.map(id=>{const open=panels.includes(id);const name=INDICATOR_CATALOG.find(item=>item.id===id)?.name||id;return `<button type="button" class="kline-btn${open?' active':''}" data-asset-chart-action="panel-toggle-${id}" aria-pressed="${open}" title="${e(open?`点击关闭 ${name} 副图`:`点击打开 ${name} 副图`)}">${e(name)}</button>`;}).join('')}<button type="button" class="kline-btn" data-asset-chart-action="indicator-add" aria-label="增加副图与管理指标" title="增加副图与管理指标">＋</button>${presetBar}</div>`;
}
export function indicatorManager(model={}) {
  const {mode='manage',group='全部',query='',addingPreset=false,presetName=''}=model; const favorites=normalizeFavorites(model.favorites);
  const activePanels=Array.isArray(model.panels)?model.panels:[];
  const settings=normalizeIndicatorSettings(model.settings||{}); const needle=query.trim().toLowerCase();
  const presets=Array.isArray(model.presets)?model.presets:readStoredChartPresets();
  const activePreset=activePresetIdFor({panels:activePanels,favorites,indicatorSettings:settings},presets);
  const all=[...INDICATOR_CATALOG,...UNAVAILABLE_INDICATORS];
  const groups=['全部',...[...new Set(all.map(item=>item.group))]];
  const matches=all.filter(item=>(group==='全部'||item.group===group)&&(!needle||`${item.id} ${item.name}`.toLowerCase().includes(needle)));
  const title=mode==='add'?'增加副图':mode==='replace'?'替换副图':'指标管理';
  const presetRowHtml=`<div class="asset-ind-preset-bar"><span class="asset-ind-current-label">配置方案</span><div class="asset-ind-preset-list"><button type="button" class="kline-btn asset-ind-preset-btn${activePreset==='default'?' is-active':''}" data-asset-chart-action="indicator-preset-default" title="默认方案：成交量 / MACD">默认方案</button>${presets.map(p=>`<button type="button" class="kline-btn asset-ind-preset-btn${activePreset===p.id?' is-active':''}" data-asset-chart-action="indicator-preset-${e(p.id)}" title="${e(`${p.name}：${panelNamesText(p.config.panels)}`)}">${e(p.name)}</button>`).join('')}${addingPreset?`<form class="asset-ind-preset-form" data-asset-preset-save-form><input type="text" name="preset_name" maxlength="20" placeholder="输入方案名称" value="${e(presetName)}" autocomplete="off" /><button type="submit" class="kline-btn asset-ind-preset-submit">保存</button><button type="button" class="kline-btn" data-asset-chart-action="indicator-preset-cancel-save">取消</button></form>`:`<button type="button" class="kline-btn asset-ind-preset-add" data-asset-chart-action="indicator-preset-open-save" title="将当前副图和参数保存为配置方案（与设置页同步）">＋ 存为方案</button>`}</div></div>`;
  const activeSummary=activePanels.length
    ? activePanels.map(id=>{const item=INDICATOR_CATALOG.find(x=>x.id===id);return item?`<span class="asset-ind-active-chip">${e(item.name)}<button type="button" data-asset-chart-action="indicator-remove-panel-${id}" aria-label="移除副图 ${e(item.name)}" title="从图表移除 ${e(item.name)}">×</button></span>`:'';}).join('')
    : '<span class="muted">当前无副图</span>';
  const hint=mode==='replace'?'点击任意指标即可替换当前副图':'可连续添加或移除多个副图，调完点「确定」关闭 · ★ 仅控制常用收藏';
  return `<header class="asset-indicator-dialog-header"><h2>${title}</h2><button type="button" class="kline-btn" data-asset-chart-action="indicator-cancel" aria-label="关闭指标管理">×</button></header>${presetRowHtml}<div class="asset-ind-current-bar"><span class="asset-ind-current-label">当前副图</span><div class="asset-ind-current-chips">${activeSummary}</div><span class="asset-ind-hint">${hint}</span></div><label class="visually-hidden" for="asset-indicator-search">搜索指标</label><input id="asset-indicator-search" data-asset-indicator-search type="search" placeholder="输入指标名称或代码" value="${e(query)}"><div class="asset-indicator-catalog"><nav aria-label="指标分类">${groups.map(name=>`<button type="button" class="kline-btn${name===group?' active':''}" data-asset-indicator-group="${e(name)}">${e(name)}</button>`).join('')}</nav><section><h3>指标目录</h3><div class="asset-indicator-options">${matches.length?matches.map(item=>{if(item.reason)return `<div class="asset-indicator-unavailable"><span>${e(item.name)}</span><span class="muted">${e(item.reason)}</span></div>`;const shown=activePanels.includes(item.id);const fav=favorites.includes(item.id);const actionTag=shown?'<em class="asset-ind-tag is-on">已显示</em>':`<em class="asset-ind-tag is-add">${mode==='replace'?'替换':'＋ 添加'}</em>`;return `<div class="asset-indicator-option${shown?' is-shown':''}"><button type="button" class="kline-btn asset-ind-pick" data-asset-chart-action="indicator-select-${item.id}" title="${e(indicatorTitle(item.id,settings))}"><span>${e(item.name)}</span>${actionTag}</button>${shown?`<button type="button" class="kline-btn asset-ind-rm" data-asset-chart-action="indicator-remove-panel-${item.id}" aria-label="移除副图 ${e(item.name)}" title="从图表移除副图">移除</button>`:''}<button type="button" class="kline-btn asset-ind-fav${fav?' is-fav':''}" data-asset-chart-action="indicator-favorite-${item.id}" aria-label="${fav?'移出常用':'加入常用'} ${e(item.name)}" title="${fav?'移出常用指标':'加入常用指标'}">${fav?'★':'☆'}</button></div>`;}).join(''):'<p class="muted">没有匹配的指标</p>'}</div></section><section><h3>常用指标</h3><div class="asset-indicator-favorites">${favorites.map((id,index)=>{const name=INDICATOR_CATALOG.find(item=>item.id===id).name;const shown=activePanels.includes(id);return `<div class="asset-indicator-favorite${shown?' is-shown':''}"><button type="button" class="kline-btn asset-ind-pick" data-asset-chart-action="indicator-select-${id}" title="点击${mode==='replace'?'替换为':'添加'} ${e(name)}"><span>${e(name)}</span><em class="asset-ind-tag ${shown?'is-on':'is-add'}">${shown?'已显示':mode==='replace'?'替换':'＋ 添加'}</em></button><button type="button" class="kline-btn" data-asset-chart-action="indicator-up-${id}" aria-label="上移 ${e(name)}"${index===0?' disabled':''}>↑</button><button type="button" class="kline-btn" data-asset-chart-action="indicator-down-${id}" aria-label="下移 ${e(name)}"${index===favorites.length-1?' disabled':''}>↓</button><button type="button" class="kline-btn" data-asset-chart-action="indicator-parameters-${id}" aria-label="${e(name)} 参数">参数</button><button type="button" class="kline-btn asset-ind-fav is-fav" data-asset-chart-action="indicator-favorite-${id}" aria-label="移出常用 ${e(name)}" title="移出常用指标">★</button></div>`;}).join('')}</div></section></div><p class="asset-indicator-error" data-asset-indicator-error role="alert" hidden></p><footer><button type="button" class="kline-btn" data-asset-chart-action="indicator-default">恢复默认</button><div><button type="button" class="kline-btn" data-asset-chart-action="indicator-cancel">取消</button><button type="button" class="button primary" data-asset-chart-action="indicator-save">确定</button></div></footer>`;
}
export function indicatorParameterForm(id,provided={}) {
  if(!Object.hasOwn(INDICATOR_RULES,id)) throw new Error('unsupported indicator');
  const settings=normalizeIndicatorSettings(provided); const name=INDICATOR_CATALOG.find(item=>item.id===id).name;
  const entries=Object.entries(INDICATOR_RULES[id]).filter(([key])=>!(id==='rsi'&&key==='period'));
  return `<form data-asset-indicator-parameters><input type="hidden" name="indicator_id" value="${id}"><header class="asset-indicator-dialog-header"><h2>${e(name)} 参数</h2><button type="button" class="kline-btn" data-asset-chart-action="indicator-parameters-cancel" aria-label="关闭指标参数">×</button></header><div class="asset-indicator-parameter-fields">${entries.map(([key,[,min,max,integer]])=>`<label>${e(PARAMETER_LABELS[key]||key)}<input type="number" name="${key}" value="${settings[id][key]}" min="${min}" max="${max}" step="${integer?'1':'any'}" required></label>`).join('')}</div><p class="asset-indicator-error" data-asset-indicator-parameter-error role="alert" hidden></p><footer><span class="muted">确定后暂存，返回指标管理统一保存</span><div><button type="button" class="kline-btn" data-asset-chart-action="indicator-parameters-cancel">取消</button><button type="submit" class="button primary">确定</button></div></footer></form>`;
}
