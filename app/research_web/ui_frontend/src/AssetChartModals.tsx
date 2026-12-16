import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, GlassModal } from './components';
import { ShellIcon } from './icons';
import type {
  AssetChartChipAgeMeta,
  AssetChartChipSettingsModel,
  AssetChartIndicatorCatalogItem,
  AssetChartIndicatorRuleTuple,
  AssetChartPresetItem,
  AssetChartUnavailableIndicatorItem,
} from './workspace-types';

const PARAMETER_LABELS: Record<string, string> = {
  short: '短周期',
  middle: '中周期',
  long: '长周期',
  period: '周期',
  fast: '快线周期',
  slow: '慢线周期',
  signal: '信号周期',
  k: 'K 平滑',
  d: 'D 平滑',
  deviation: '标准差倍数',
  step: '步长',
  maximum: '步长上限',
  adx: 'ADX 平滑',
  average: '均线周期',
};

function formatIndicatorTitle(
  id: string,
  catalog: AssetChartIndicatorCatalogItem[],
  rules: Record<string, Record<string, AssetChartIndicatorRuleTuple>>,
  settings: Record<string, Record<string, number>>,
): string {
  const itemName = catalog.find((item) => item.id === id)?.name || id;
  const params =
    settings?.[id] ||
    Object.fromEntries(Object.entries(rules?.[id] || {}).map(([k, rule]) => [k, rule[0]]));
  const displayValues =
    id === 'rsi'
      ? [params.short, params.middle, params.long]
      : Object.values(params);
  return `${itemName}(${displayValues.join(',')})`;
}

export interface IndicatorManagerModalProps {
  open: boolean;
  mode: 'manage' | 'add' | 'replace';
  anchor: string;
  panels: string[];
  favorites: string[];
  indicatorSettings: Record<string, Record<string, number>>;
  catalog: AssetChartIndicatorCatalogItem[];
  unavailableIndicators: AssetChartUnavailableIndicatorItem[];
  indicatorRules: Record<string, Record<string, AssetChartIndicatorRuleTuple>>;
  presets: AssetChartPresetItem[];
  activePresetId: string;
  onClose: () => void;
  onSave: (payload: {
    panels: string[];
    favorites: string[];
    indicatorSettings: Record<string, Record<string, number>>;
  }) => void;
  onResetDefault: () => void;
  onApplyPreset: (presetId: string) => void;
  onSavePreset: (
    name: string,
    draft: {
      panels: string[];
      favorites: string[];
      indicatorSettings: Record<string, Record<string, number>>;
    },
  ) => void;
  onReplacePanel: (
    anchorId: string,
    nextId: string,
    draft: { favorites: string[]; settings: Record<string, Record<string, number>> },
  ) => void;
  onValidateParameters?: (
    id: string,
    rawParams: Record<string, string | number>,
    baseSettings: Record<string, Record<string, number>>,
  ) => Record<string, Record<string, number>>;
}

export function IndicatorManagerModal({
  open,
  mode,
  anchor,
  panels,
  favorites,
  indicatorSettings,
  catalog,
  unavailableIndicators,
  indicatorRules,
  presets,
  activePresetId,
  onClose,
  onSave,
  onResetDefault,
  onApplyPreset,
  onSavePreset,
  onReplacePanel,
  onValidateParameters,
}: IndicatorManagerModalProps) {
  const [group, setGroup] = useState('全部');
  const [query, setQuery] = useState('');
  const [draftPanels, setDraftPanels] = useState<string[]>(panels);
  const [draftFavorites, setDraftFavorites] = useState<string[]>(favorites);
  const [draftSettings, setDraftSettings] = useState<Record<string, Record<string, number>>>(indicatorSettings);
  const [draftAnchor, setDraftAnchor] = useState(anchor);
  const [addingPreset, setAddingPreset] = useState(false);
  const [presetName, setPresetName] = useState('');
  const [paramModalId, setParamModalId] = useState<string | null>(null);
  const presetInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) {
      setParamModalId(null);
      setAddingPreset(false);
      setPresetName('');
      return;
    }
    setGroup('全部');
    setQuery('');
    setDraftPanels([...panels]);
    setDraftFavorites([...favorites]);
    setDraftSettings(structuredClone ? structuredClone(indicatorSettings) : JSON.parse(JSON.stringify(indicatorSettings)));
    setDraftAnchor(anchor);
    setAddingPreset(false);
    setPresetName('');
    setParamModalId(null);
  }, [open, mode, anchor]);

  useEffect(() => {
    if (!open) return;
    setDraftPanels([...panels]);
    setDraftFavorites([...favorites]);
    setDraftSettings(structuredClone ? structuredClone(indicatorSettings) : JSON.parse(JSON.stringify(indicatorSettings)));
  }, [panels, favorites, indicatorSettings, open]);

  useEffect(() => {
    if (addingPreset) {
      presetInputRef.current?.focus?.({ preventScroll: true });
    }
  }, [addingPreset]);

  const allItems = useMemo(
    () => [
      ...catalog.map((item) => ({ ...item, reason: '' })),
      ...unavailableIndicators.map((item) => ({ ...item })),
    ],
    [catalog, unavailableIndicators],
  );

  const groups = useMemo(() => {
    const seen = new Set<string>();
    const list = ['全部'];
    for (const item of allItems) {
      if (item.group && !seen.has(item.group)) {
        seen.add(item.group);
        list.push(item.group);
      }
    }
    return list;
  }, [allItems]);

  const needle = query.trim().toLowerCase();
  const matches = useMemo(
    () =>
      allItems.filter(
        (item) =>
          (group === '全部' || item.group === group) &&
          (!needle || `${item.id} ${item.name}`.toLowerCase().includes(needle)),
      ),
    [allItems, group, needle],
  );

  const title = mode === 'add' ? '增加副图' : mode === 'replace' ? '替换副图' : '指标管理';
  const hint =
    mode === 'replace'
      ? '点击任意指标即可替换当前副图'
      : '可连续添加或移除多个副图，调完点「确定」关闭 · ★ 仅控制常用收藏';

  const handleSelectIndicator = (id: string) => {
    if (mode === 'replace') {
      onReplacePanel(draftAnchor, id, { favorites: [...draftFavorites], settings: draftSettings });
      onClose();
      return;
    }
    if (!draftPanels.includes(id)) {
      const nextPanels = [...draftPanels];
      const idx = nextPanels.indexOf(draftAnchor);
      nextPanels.splice(idx < 0 ? nextPanels.length : idx + 1, 0, id);
      setDraftPanels(nextPanels);
      setDraftAnchor(id);
      onSave({
        panels: nextPanels,
        favorites: [...draftFavorites],
        indicatorSettings: draftSettings,
      });
    }
  };

  const handleRemovePanel = (id: string) => {
    const nextPanels = draftPanels.filter((item) => item !== id);
    setDraftPanels(nextPanels);
    onSave({
      panels: nextPanels,
      favorites: [...draftFavorites],
      indicatorSettings: draftSettings,
    });
  };

  const handleToggleFavorite = (id: string) => {
    setDraftFavorites((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  };

  const handleReorderFavorite = (id: string, delta: -1 | 1) => {
    setDraftFavorites((prev) => {
      const idx = prev.indexOf(id);
      const other = idx + delta;
      if (idx < 0 || other < 0 || other >= prev.length) return prev;
      const next = [...prev];
      [next[idx], next[other]] = [next[other], next[idx]];
      return next;
    });
  };

  const handleCommitPreset = (event: React.FormEvent) => {
    event.preventDefault();
    const clean = presetName.trim().slice(0, 20);
    if (!clean) return;
    onSavePreset(clean, {
      panels: [...draftPanels],
      favorites: [...draftFavorites],
      indicatorSettings: draftSettings,
    });
    setAddingPreset(false);
    setPresetName('');
  };

  return (
    <>
      <GlassModal
        open={open}
        onClose={onClose}
        title={title}
        size="lg"
        closeOnEscape={!paramModalId}
        className="asset-indicator-dialog rwb-chart-modal"
        returnFocusSelector="[data-asset-echarts]"
        footer={
          <div className="rwb-chart-modal-foot">
            <Button
              variant="ghost"
              size="sm"
              data-asset-chart-action="indicator-default"
              onClick={onResetDefault}
            >
              恢复默认
            </Button>
            <div className="rwb-chart-modal-foot-right">
              <Button
                variant="secondary"
                size="sm"
                data-asset-chart-action="indicator-cancel"
                onClick={onClose}
              >
                取消
              </Button>
              <Button
                variant="primary"
                size="sm"
                data-asset-chart-action="indicator-save"
                onClick={() => {
                  onSave({
                    panels: [...draftPanels],
                    favorites: [...draftFavorites],
                    indicatorSettings: draftSettings,
                  });
                  onClose();
                }}
              >
                确定
              </Button>
            </div>
          </div>
        }
      >
        <div className="rwb-indicator-manager-body" data-asset-indicator-manager="">
          <div className="asset-ind-preset-bar">
            <span className="asset-ind-current-label">配置方案</span>
            <div className="asset-ind-preset-list">
              <button
                type="button"
                className={`kline-btn asset-ind-preset-btn${activePresetId === 'default' ? ' is-active' : ''}`}
                data-asset-chart-action="indicator-preset-default"
                title="默认方案：成交量 / MACD"
                onClick={() => onApplyPreset('default')}
              >
                默认方案
              </button>
              {presets.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  className={`kline-btn asset-ind-preset-btn${activePresetId === preset.id ? ' is-active' : ''}`}
                  data-asset-chart-action={`indicator-preset-${preset.id}`}
                  title={`${preset.name}：${preset.panelsText}`}
                  onClick={() => onApplyPreset(preset.id)}
                >
                  {preset.name}
                </button>
              ))}
              {addingPreset ? (
                <form
                  className="asset-ind-preset-form"
                  data-asset-preset-save-form=""
                  onSubmit={handleCommitPreset}
                >
                  <input
                    ref={presetInputRef}
                    type="text"
                    name="preset_name"
                    maxLength={20}
                    placeholder="输入方案名称"
                    value={presetName}
                    autoComplete="off"
                    onChange={(event) => setPresetName(event.currentTarget.value)}
                  />
                  <button type="submit" className="kline-btn asset-ind-preset-submit">
                    保存
                  </button>
                  <button
                    type="button"
                    className="kline-btn"
                    data-asset-chart-action="indicator-preset-cancel-save"
                    onClick={() => {
                      setAddingPreset(false);
                      setPresetName('');
                    }}
                  >
                    取消
                  </button>
                </form>
              ) : (
                <button
                  type="button"
                  className="kline-btn asset-ind-preset-add"
                  data-asset-chart-action="indicator-preset-open-save"
                  title="将当前副图和参数保存为配置方案（与设置页同步）"
                  onClick={() => setAddingPreset(true)}
                >
                  <ShellIcon name="plus" className="rwb-chart-inline-icon" />
                  <span>存为方案</span>
                </button>
              )}
            </div>
          </div>

          <div className="asset-ind-current-bar">
            <span className="asset-ind-current-label">当前副图</span>
            <div className="asset-ind-current-chips">
              {draftPanels.length > 0 ? (
                draftPanels.map((id) => {
                  const item = catalog.find((x) => x.id === id);
                  if (!item) return null;
                  return (
                    <span key={id} className="asset-ind-active-chip">
                      <span>{item.name}</span>
                      <button
                        type="button"
                        data-asset-chart-action={`indicator-remove-panel-${id}`}
                        aria-label={`移除副图 ${item.name}`}
                        title={`从图表移除 ${item.name}`}
                        onClick={() => handleRemovePanel(id)}
                      >
                        <ShellIcon name="close" className="rwb-chart-inline-icon" />
                      </button>
                    </span>
                  );
                })
              ) : (
                <span className="muted">当前无副图</span>
              )}
            </div>
            <span className="asset-ind-hint">{hint}</span>
          </div>

          <label className="rwb-sr-only" htmlFor="asset-indicator-search">
            搜索指标
          </label>
          <input
            id="asset-indicator-search"
            className="rwb-input rwb-indicator-search-input"
            data-asset-indicator-search=""
            type="search"
            placeholder="输入指标名称或代码"
            value={query}
            onChange={(event) => setQuery(event.currentTarget.value)}
          />

          <div className="asset-indicator-catalog">
            <nav aria-label="指标分类">
              {groups.map((name) => (
                <button
                  key={name}
                  type="button"
                  className={`kline-btn${name === group ? ' active' : ''}`}
                  data-asset-indicator-group={name}
                  onClick={() => setGroup(name)}
                >
                  {name}
                </button>
              ))}
            </nav>

            <section>
              <h3>指标目录</h3>
              <div className="asset-indicator-options">
                {matches.length > 0 ? (
                  matches.map((item) => {
                    if (item.reason) {
                      return (
                        <div key={item.id} className="asset-indicator-unavailable">
                          <span>{item.name}</span>
                          <span className="muted">{item.reason}</span>
                        </div>
                      );
                    }
                    const shown = draftPanels.includes(item.id);
                    const fav = draftFavorites.includes(item.id);
                    return (
                      <div
                        key={item.id}
                        className={`asset-indicator-option${shown ? ' is-shown' : ''}`}
                      >
                        <button
                          type="button"
                          className="kline-btn asset-ind-pick"
                          data-asset-chart-action={`indicator-select-${item.id}`}
                          title={formatIndicatorTitle(item.id, catalog, indicatorRules, draftSettings)}
                          onClick={() => handleSelectIndicator(item.id)}
                        >
                          <span>{item.name}</span>
                          <em className={`asset-ind-tag ${shown ? 'is-on' : 'is-add'}`}>
                            {shown ? '已显示' : mode === 'replace' ? '替换' : '＋ 添加'}
                          </em>
                        </button>
                        {shown ? (
                          <button
                            type="button"
                            className="kline-btn asset-ind-rm"
                            data-asset-chart-action={`indicator-remove-panel-${item.id}`}
                            aria-label={`移除副图 ${item.name}`}
                            title="从图表移除副图"
                            onClick={() => handleRemovePanel(item.id)}
                          >
                            移除
                          </button>
                        ) : null}
                        <button
                          type="button"
                          className={`kline-btn asset-ind-fav${fav ? ' is-fav' : ''}`}
                          data-asset-chart-action={`indicator-favorite-${item.id}`}
                          aria-label={`${fav ? '移出常用' : '加入常用'} ${item.name}`}
                          title={fav ? '移出常用指标' : '加入常用指标'}
                          onClick={() => handleToggleFavorite(item.id)}
                        >
                          <ShellIcon name="star" className="rwb-chart-inline-icon" />
                        </button>
                      </div>
                    );
                  })
                ) : (
                  <p className="muted">没有匹配的指标</p>
                )}
              </div>
            </section>

            <section>
              <h3>常用指标</h3>
              <div className="asset-indicator-favorites">
                {draftFavorites.map((id, index) => {
                  const item = catalog.find((entry) => entry.id === id);
                  if (!item) return null;
                  const shown = draftPanels.includes(id);
                  return (
                    <div
                      key={id}
                      className={`asset-indicator-favorite${shown ? ' is-shown' : ''}`}
                    >
                      <button
                        type="button"
                        className="kline-btn asset-ind-pick"
                        data-asset-chart-action={`indicator-select-${id}`}
                        title={`点击${mode === 'replace' ? '替换为' : '添加'} ${item.name}`}
                        onClick={() => handleSelectIndicator(id)}
                      >
                        <span>{item.name}</span>
                        <em className={`asset-ind-tag ${shown ? 'is-on' : 'is-add'}`}>
                          {shown ? '已显示' : mode === 'replace' ? '替换' : '＋ 添加'}
                        </em>
                      </button>
                      <button
                        type="button"
                        className="kline-btn"
                        data-asset-chart-action={`indicator-up-${id}`}
                        aria-label={`上移 ${item.name}`}
                        disabled={index === 0}
                        onClick={() => handleReorderFavorite(id, -1)}
                      >
                        <ShellIcon name="arrowUp" className="rwb-chart-inline-icon" />
                      </button>
                      <button
                        type="button"
                        className="kline-btn"
                        data-asset-chart-action={`indicator-down-${id}`}
                        aria-label={`下移 ${item.name}`}
                        disabled={index === draftFavorites.length - 1}
                        onClick={() => handleReorderFavorite(id, 1)}
                      >
                        <ShellIcon name="arrowDown" className="rwb-chart-inline-icon" />
                      </button>
                      <button
                        type="button"
                        className="kline-btn"
                        data-asset-chart-action={`indicator-parameters-${id}`}
                        aria-label={`${item.name} 参数`}
                        onClick={() => setParamModalId(id)}
                      >
                        参数
                      </button>
                      <button
                        type="button"
                        className="kline-btn asset-ind-fav is-fav"
                        data-asset-chart-action={`indicator-favorite-${id}`}
                        aria-label={`移出常用 ${item.name}`}
                        title="移出常用指标"
                        onClick={() => handleToggleFavorite(id)}
                      >
                        <ShellIcon name="star" className="rwb-chart-inline-icon" />
                      </button>
                    </div>
                  );
                })}
              </div>
            </section>
          </div>
        </div>
      </GlassModal>

      <IndicatorParameterModal
        open={Boolean(paramModalId)}
        indicatorId={paramModalId}
        catalog={catalog}
        indicatorRules={indicatorRules}
        settings={draftSettings}
        onClose={() => setParamModalId(null)}
        onApply={(nextSettings) => {
          setDraftSettings(nextSettings);
          setParamModalId(null);
        }}
        onValidateParameters={onValidateParameters}
      />
    </>
  );
}

export interface IndicatorParameterModalProps {
  open: boolean;
  indicatorId: string | null;
  catalog: AssetChartIndicatorCatalogItem[];
  indicatorRules: Record<string, Record<string, AssetChartIndicatorRuleTuple>>;
  settings: Record<string, Record<string, number>>;
  onClose: () => void;
  onApply: (nextSettings: Record<string, Record<string, number>>) => void;
  onValidateParameters?: (
    id: string,
    rawParams: Record<string, string | number>,
    baseSettings: Record<string, Record<string, number>>,
  ) => Record<string, Record<string, number>>;
}

function defaultValidateIndicatorParams(
  id: string,
  rawParams: Record<string, string | number>,
  rules: Record<string, Record<string, AssetChartIndicatorRuleTuple>>,
  baseSettings: Record<string, Record<string, number>>,
): Record<string, Record<string, number>> {
  const spec = rules[id];
  if (!spec) throw new Error('invalid');
  const next: Record<string, number> = {};
  for (const [key, [fallback, min, max, integer]] of Object.entries(spec)) {
    if (id === 'rsi' && key === 'period') {
      next[key] = baseSettings?.rsi?.period ?? fallback;
      continue;
    }
    const raw = String(rawParams[key] ?? '').trim();
    if (!raw) throw new Error('empty');
    const n = Number(raw);
    if (!Number.isFinite(n) || n < min || n > max || (integer && !Number.isInteger(n))) {
      throw new Error('range');
    }
    next[key] = n;
  }
  if (
    (['volume', 'wr'].includes(id) && next.short >= next.long) ||
    (id === 'macd' && next.fast >= next.slow) ||
    (['bias', 'rsi'].includes(id) && !(next.short < next.middle && next.middle < next.long)) ||
    (id === 'sar' && next.step > next.maximum)
  ) {
    throw new Error('ordering');
  }
  return { ...baseSettings, [id]: next };
}

export function IndicatorParameterModal({
  open,
  indicatorId,
  catalog,
  indicatorRules,
  settings,
  onClose,
  onApply,
  onValidateParameters,
}: IndicatorParameterModalProps) {
  const entries = useMemo(() => {
    if (!indicatorId || !indicatorRules[indicatorId]) return [];
    return Object.entries(indicatorRules[indicatorId]).filter(
      ([key]) => !(indicatorId === 'rsi' && key === 'period'),
    );
  }, [indicatorId, indicatorRules]);

  const [values, setValues] = useState<Record<string, string>>({});
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open || !indicatorId) {
      setError('');
      return;
    }
    const current = settings?.[indicatorId] || {};
    const initial: Record<string, string> = {};
    for (const [key, [fallback]] of entries) {
      initial[key] = String(current[key] ?? fallback);
    }
    setValues(initial);
    setError('');
  }, [open, indicatorId, entries, settings]);

  const name = catalog.find((item) => item.id === indicatorId)?.name || indicatorId || '';

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!indicatorId) return;
    try {
      const normalized = onValidateParameters
        ? onValidateParameters(indicatorId, values, settings)
        : defaultValidateIndicatorParams(indicatorId, values, indicatorRules, settings);
      setError('');
      onApply(normalized);
    } catch {
      setError('请检查参数范围和周期顺序。');
    }
  };

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      title={`${name} 参数`}
      size="sm"
      className="asset-indicator-dialog asset-indicator-parameters-dialog rwb-chart-modal"
    >
      <form
        data-asset-indicator-parameters=""
        data-asset-indicator-parameter-dialog=""
        onSubmit={handleSubmit}
      >
        <input type="hidden" name="indicator_id" value={indicatorId || ''} />
        <div className="asset-indicator-parameter-fields">
          {entries.map(([key, [, min, max, integer]]) => (
            <label key={key}>
              <span>{PARAMETER_LABELS[key] || key}</span>
              <input
                type="number"
                className="rwb-input"
                name={key}
                value={values[key] ?? ''}
                min={min}
                max={max}
                step={integer ? '1' : 'any'}
                required
                onChange={(event) => {
                  const val = event.currentTarget.value;
                  setValues((prev) => ({ ...prev, [key]: val }));
                }}
              />
            </label>
          ))}
        </div>
        {error ? (
          <p className="asset-indicator-error" data-asset-indicator-parameter-error="" role="alert">
            {error}
          </p>
        ) : null}
        <div className="rwb-chart-modal-foot rwb-chart-modal-foot-param">
          <span className="muted">确定后暂存，返回指标管理统一保存</span>
          <div className="rwb-chart-modal-foot-right">
            <Button
              variant="secondary"
              size="sm"
              data-asset-chart-action="indicator-parameters-cancel"
              onClick={onClose}
            >
              取消
            </Button>
            <Button type="submit" variant="primary" size="sm">
              确定
            </Button>
          </div>
        </div>
      </form>
    </GlassModal>
  );
}

export interface ChipSettingsModalProps {
  open: boolean;
  settings: AssetChartChipSettingsModel;
  agesMeta: AssetChartChipAgeMeta[];
  onClose: () => void;
  onSave: (next: AssetChartChipSettingsModel) => AssetChartChipSettingsModel | void;
  onGetDefaults?: () => AssetChartChipSettingsModel;
}

const DEFAULT_CHIP_SETTINGS: AssetChartChipSettingsModel = {
  algorithm: 'triangle',
  decay: 1,
  peakUpperPct: 10,
  peakLowerPct: 10,
  showPeak: true,
  ageShort: 2,
  ageMiddle: 10,
  ageLong: 100,
  visibleAges: ['long', 'middle', 'short', 'ultra'],
  overlayEnabled: false,
  overlayDays: 100,
};

function validateChipDraft(draft: {
  algorithm: string;
  decay: string;
  peakUpperPct: string;
  peakLowerPct: string;
  showPeak: boolean;
  ageShort: string;
  ageMiddle: string;
  ageLong: string;
  visibleAges: string[];
  overlayEnabled: boolean;
  overlayDays: string;
}): AssetChartChipSettingsModel {
  const num = (raw: string, min: number, max: number, integer = false): number => {
    const t = String(raw ?? '').trim();
    if (!t) throw new Error('empty');
    const n = Number(t);
    if (!Number.isFinite(n) || n < min || n > max || (integer && !Number.isSafeInteger(n))) {
      throw new Error('range');
    }
    return n;
  };
  const parsed: AssetChartChipSettingsModel = {
    algorithm: draft.algorithm === 'uniform' ? 'uniform' : 'triangle',
    decay: num(draft.decay, 0, 10),
    peakUpperPct: num(draft.peakUpperPct, 0, 100),
    peakLowerPct: num(draft.peakLowerPct, 0, 100),
    showPeak: Boolean(draft.showPeak),
    ageShort: num(draft.ageShort, 1, 10000, true),
    ageMiddle: num(draft.ageMiddle, 1, 10000, true),
    ageLong: num(draft.ageLong, 1, 10000, true),
    visibleAges: ['long', 'middle', 'short', 'ultra'].filter((id) => draft.visibleAges.includes(id)),
    overlayEnabled: Boolean(draft.overlayEnabled),
    overlayDays: num(draft.overlayDays, 1, 10000, true),
  };
  if (!(parsed.ageShort < parsed.ageMiddle && parsed.ageMiddle < parsed.ageLong)) {
    throw new Error('ordering');
  }
  return parsed;
}

export function ChipSettingsModal({
  open,
  settings,
  agesMeta,
  onClose,
  onSave,
  onGetDefaults,
}: ChipSettingsModalProps) {
  const toDraft = (s: AssetChartChipSettingsModel) => ({
    algorithm: s.algorithm || 'triangle',
    decay: String(s.decay),
    peakUpperPct: String(s.peakUpperPct),
    peakLowerPct: String(s.peakLowerPct),
    showPeak: Boolean(s.showPeak),
    ageShort: String(s.ageShort),
    ageMiddle: String(s.ageMiddle),
    ageLong: String(s.ageLong),
    visibleAges: [...(s.visibleAges || [])],
    overlayEnabled: Boolean(s.overlayEnabled),
    overlayDays: String(s.overlayDays),
  });

  const [draft, setDraft] = useState(() => toDraft(settings));
  const [error, setError] = useState('');

  useEffect(() => {
    if (open) {
      setDraft(toDraft(settings));
      setError('');
    }
  }, [open, settings]);

  const toggleAge = (id: string) => {
    setDraft((prev) => ({
      ...prev,
      visibleAges: prev.visibleAges.includes(id)
        ? prev.visibleAges.filter((item) => item !== id)
        : [...prev.visibleAges, id],
    }));
  };

  const handleResetDefault = () => {
    const defaults = onGetDefaults ? onGetDefaults() : DEFAULT_CHIP_SETTINGS;
    setDraft(toDraft(defaults));
    setError('');
  };

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    try {
      const parsed = validateChipDraft(draft);
      onSave(parsed);
      setError('');
      onClose();
    } catch {
      setError('请检查数值范围，并保持短线起点＜中线起点＜长线起点。');
    }
  };

  const ageShortNum = Number(draft.ageShort) || settings.ageShort;
  const ageMiddleNum = Number(draft.ageMiddle) || settings.ageMiddle;
  const ageLongNum = Number(draft.ageLong) || settings.ageLong;

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      title="筹码分布设置"
      size="md"
      className="asset-chip-settings rwb-chart-modal"
    >
      <form
        data-asset-chip-settings=""
        data-asset-chip-settings-form=""
        onSubmit={handleSubmit}
      >
        <fieldset>
          <legend>分布算法</legend>
          <label>
            <input
              type="radio"
              name="algorithm"
              value="triangle"
              checked={draft.algorithm === 'triangle'}
              onChange={() => setDraft((prev) => ({ ...prev, algorithm: 'triangle' }))}
            />
            三角形分布
          </label>
          <label>
            <input
              type="radio"
              name="algorithm"
              value="uniform"
              checked={draft.algorithm === 'uniform'}
              onChange={() => setDraft((prev) => ({ ...prev, algorithm: 'uniform' }))}
            />
            平均分布
          </label>
        </fieldset>

        <label className="chip-setting-row">
          <span>历史衰减换手系数</span>
          <input
            type="number"
            name="decay"
            value={draft.decay}
            min={0}
            max={10}
            step={0.01}
            required
            onChange={(event) => {
              const value = event.currentTarget.value;
              setDraft((prev) => ({ ...prev, decay: value }));
            }}
          />
        </label>
        <label className="chip-setting-row">
          <span>峰上界高于峰值（%）</span>
          <input
            type="number"
            name="peakUpperPct"
            value={draft.peakUpperPct}
            min={0}
            max={100}
            step={0.01}
            required
            onChange={(event) => {
              const value = event.currentTarget.value;
              setDraft((prev) => ({ ...prev, peakUpperPct: value }));
            }}
          />
        </label>
        <label className="chip-setting-row">
          <span>峰下界低于峰值（%）</span>
          <input
            type="number"
            name="peakLowerPct"
            value={draft.peakLowerPct}
            min={0}
            max={100}
            step={0.01}
            required
            onChange={(event) => {
              const value = event.currentTarget.value;
              setDraft((prev) => ({ ...prev, peakLowerPct: value }));
            }}
          />
        </label>
        <label className="chip-setting-check">
          <input
            type="checkbox"
            name="showPeak"
            checked={draft.showPeak}
            onChange={(event) => {
              const checked = event.currentTarget.checked;
              setDraft((prev) => ({ ...prev, showPeak: checked }));
            }}
          />
          显示筹码峰区域
        </label>

        <fieldset>
          <legend>筹码龄定义与显示 · 按已取得日线期数</legend>
          <label className="chip-setting-row">
            <span>长线：此前的筹码</span>
            <input
              type="number"
              name="ageLong"
              value={draft.ageLong}
              min={1}
              max={10000}
              step={1}
              required
              onChange={(event) => {
                const value = event.currentTarget.value;
                setDraft((prev) => ({ ...prev, ageLong: value }));
              }}
            />
          </label>
          <label className="chip-setting-row">
            <span>中线起点</span>
            <input
              type="number"
              name="ageMiddle"
              value={draft.ageMiddle}
              min={1}
              max={10000}
              step={1}
              required
              onChange={(event) => {
                const value = event.currentTarget.value;
                setDraft((prev) => ({ ...prev, ageMiddle: value }));
              }}
            />
          </label>
          <label className="chip-setting-row">
            <span>短线起点／超短上界</span>
            <input
              type="number"
              name="ageShort"
              value={draft.ageShort}
              min={1}
              max={10000}
              step={1}
              required
              onChange={(event) => {
                const value = event.currentTarget.value;
                setDraft((prev) => ({ ...prev, ageShort: value }));
              }}
            />
          </label>
          <div className="chip-setting-ages">
            {agesMeta.map((age) => (
              <label key={age.id}>
                <input
                  type="checkbox"
                  name={`age-${age.id}`}
                  checked={draft.visibleAges.includes(age.id)}
                  onChange={() => toggleAge(age.id)}
                />
                <i style={{ background: age.color }} />
                {age.name}
              </label>
            ))}
          </div>
          <small>
            超短 &lt;{ageShortNum}；短线 {ageShortNum}–{ageMiddleNum - 1}；中线 {ageMiddleNum}–
            {ageLongNum - 1}；长线 ≥{ageLongNum}。
          </small>
        </fieldset>

        <label className="chip-setting-check">
          <input
            type="checkbox"
            name="overlayEnabled"
            checked={draft.overlayEnabled}
            onChange={(event) => {
              const checked = event.currentTarget.checked;
              setDraft((prev) => ({ ...prev, overlayEnabled: checked }));
            }}
          />
          叠加历史筹码
        </label>
        <label className="chip-setting-row">
          <span>叠加所选日期之前的日线期数</span>
          <input
            type="number"
            name="overlayDays"
            value={draft.overlayDays}
            min={1}
            max={10000}
            step={1}
            required
            onChange={(event) => {
              const value = event.currentTarget.value;
              setDraft((prev) => ({ ...prev, overlayDays: value }));
            }}
          />
        </label>
        <p className="chip-settings-explanation">
          三角分布以单位已核验的同复权日均价为峰；换手率按百分数输入，超过100%的有效置换按100%处理。结果为
          RWB 自有估算。
        </p>
        {error ? (
          <p className="chip-settings-error" data-chip-settings-error="" role="alert">
            {error}
          </p>
        ) : null}
        <div className="rwb-chart-modal-foot">
          <Button
            variant="ghost"
            size="sm"
            data-asset-chart-action="chip-settings-default"
            onClick={handleResetDefault}
          >
            恢复默认
          </Button>
          <div className="rwb-chart-modal-foot-right">
            <Button
              variant="secondary"
              size="sm"
              data-asset-chart-action="chip-settings-cancel"
              onClick={onClose}
            >
              取消
            </Button>
            <Button type="submit" variant="primary" size="sm">
              确认
            </Button>
          </div>
        </div>
      </form>
    </GlassModal>
  );
}
