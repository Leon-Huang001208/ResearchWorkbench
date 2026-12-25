import { useEffect, useMemo, useRef, useState } from 'react';
import { cleanHarnessDisplayName, ProviderIcon, ShellIcon } from './icons';
import type {
  HarnessPickerData,
  HarnessPickerModelItem,
  HarnessPickerReasoningLevel,
} from './workspace-types';

interface PreviewTarget {
  harnessId: string;
  harnessName: string;
  modelId: string;
  modelLabel: string;
  reasoningLevels: HarnessPickerReasoningLevel[];
  defaultReasoningEffort: string;
  disabled?: boolean;
}

const BUILTIN_TAB = '__builtin__';
const FAVORITES_TAB = '__favorites__';

function encodeExternal(harnessId: string, modelId: string, reasoningEffort?: string) {
  const payload: Record<string, string> = {
    kind: 'external_harness',
    harnessId,
    model: modelId,
  };
  if (reasoningEffort) payload.reasoningEffort = reasoningEffort;
  return JSON.stringify(payload);
}

export function FinGPTModelPicker({
  data,
  local,
  currentValue,
  disabled,
  home,
  boundaryHint,
  onSelect,
}: {
  data: HarnessPickerData & { legacyEnginesEnabled?: boolean };
  local: boolean;
  currentValue: string;
  disabled?: boolean;
  home?: boolean;
  boundaryHint?: string;
  onSelect: (value: string) => void;
}) {
  const showBuiltinTab = data.legacyEnginesEnabled !== false || data.sessionFamily === 'builtin';
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [railTab, setRailTab] = useState<string>('');
  const [previewed, setPreviewed] = useState<PreviewTarget | null>(null);
  const [placement, setPlacement] = useState<'top' | 'bottom'>(home ? 'bottom' : 'top');
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  const openPicker = () => {
    if (disabled) return;
    const rect = triggerRef.current?.getBoundingClientRect();
    if (rect && typeof window !== 'undefined' && window.innerHeight > 0) {
      const spaceBelow = window.innerHeight - rect.bottom;
      const spaceAbove = rect.top;
      if (home) setPlacement(spaceBelow < 320 && spaceAbove > spaceBelow ? 'top' : 'bottom');
      else setPlacement(spaceAbove < 320 && spaceBelow > spaceAbove ? 'bottom' : 'top');
    } else {
      setPlacement(home ? 'bottom' : 'top');
    }

    setQuery('');
    if (showBuiltinTab && (local || data.active.kind === 'builtin' || data.externalDisabled)) {
      setRailTab(BUILTIN_TAB);
      setPreviewed(null);
    } else {
      const targetProvider =
        data.providers.find((p) => p.id === data.active.harnessId) ||
        data.providers.find((p) => p.available) ||
        data.providers[0];
      setRailTab(targetProvider?.id || (showBuiltinTab ? BUILTIN_TAB : FAVORITES_TAB));
      const targetModel =
        targetProvider?.models.find((m) => m.id === data.active.modelId) ||
        targetProvider?.models[0] ||
        null;
      setPreviewed(
        targetProvider && targetModel
          ? {
              harnessId: targetProvider.id,
              harnessName: targetProvider.name,
              modelId: targetModel.id,
              modelLabel: targetModel.label,
              reasoningLevels: targetModel.reasoningLevels || [],
              defaultReasoningEffort: targetModel.defaultReasoningEffort || '',
              disabled: targetProvider.disabled,
            }
          : null,
      );
    }
    setOpen(true);
  };

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, [open]);

  const activeBuiltinLabel = useMemo(() => {
    if (local) return '本地检索';
    const matched = data.builtinOptions.find((o) => o.value === currentValue);
    return matched?.label || '过渡内置';
  }, [currentValue, data.builtinOptions, local]);

  const triggerLabel = local
    ? '本地检索'
    : data.active.kind === 'external_harness' && data.active.triggerLabel
      ? cleanHarnessDisplayName(data.active.triggerLabel)
      : activeBuiltinLabel;

  const cleanActiveHarnessName = cleanHarnessDisplayName(data.active.harnessName);
  const triggerTooltip = boundaryHint || (cleanActiveHarnessName ? `${cleanActiveHarnessName} · ${triggerLabel}` : triggerLabel);

  const normalizedQuery = query.trim().toLowerCase();

  const searchResults = useMemo(() => {
    if (!normalizedQuery) return [];
    const results: Array<{
      key: string;
      harnessId: string;
      harnessName: string;
      modelId: string;
      modelLabel: string;
      reasoningLevels: HarnessPickerReasoningLevel[];
      defaultReasoningEffort: string;
      disabled?: boolean;
      disabledReason?: string;
    }> = [];
    for (const provider of data.providers) {
      if (!provider.models.length) {
        if (provider.name.toLowerCase().includes(normalizedQuery)) {
          results.push({
            key: `${provider.id}::default`,
            harnessId: provider.id,
            harnessName: provider.name,
            modelId: '',
            modelLabel: `${provider.name}（跟随 CLI 默认）`,
            reasoningLevels: [],
            defaultReasoningEffort: '',
            disabled: provider.disabled,
            disabledReason: provider.disabledReason,
          });
        }
        continue;
      }
      for (const m of provider.models) {
        if (
          m.label.toLowerCase().includes(normalizedQuery) ||
          m.id.toLowerCase().includes(normalizedQuery) ||
          provider.name.toLowerCase().includes(normalizedQuery)
        ) {
          results.push({
            key: `${provider.id}::${m.id}`,
            harnessId: provider.id,
            harnessName: provider.name,
            modelId: m.id,
            modelLabel: m.label,
            reasoningLevels: m.reasoningLevels || [],
            defaultReasoningEffort: m.defaultReasoningEffort || '',
            disabled: provider.disabled,
            disabledReason: provider.disabledReason,
          });
        }
      }
    }
    return results;
  }, [data.providers, normalizedQuery]);

  const currentProvider = useMemo(
    () => data.providers.find((p) => p.id === railTab) || null,
    [data.providers, railTab],
  );

  const commitExternal = (
    harnessId: string,
    modelId: string,
    reasoningEffort?: string,
  ) => {
    const val = encodeExternal(harnessId, modelId, reasoningEffort);
    onSelect(val);
    setOpen(false);
  };

  const commitBuiltinOrLocal = (val: string) => {
    onSelect(val);
    setOpen(false);
  };

  const handleModelClick = (target: PreviewTarget) => {
    if (target.disabled) return;
    const isSame =
      !local &&
      data.active.kind === 'external_harness' &&
      data.active.harnessId === target.harnessId &&
      data.active.modelId === target.modelId;
    const nextEffort = target.reasoningLevels.length
      ? (isSame && data.active.reasoningEffort ? data.active.reasoningEffort : target.defaultReasoningEffort || target.reasoningLevels[0].id)
      : '';
    commitExternal(target.harnessId, target.modelId, nextEffort);
  };

  const handleModelPreview = (target: PreviewTarget) => {
    setPreviewed(target);
  };

  const showLevelsPane = Boolean(previewed && previewed.reasoningLevels.length > 0 && railTab !== BUILTIN_TAB);

  const isSelectedExternal = (harnessId: string, modelId: string) =>
    !local &&
    data.active.kind === 'external_harness' &&
    data.active.harnessId === harnessId &&
    data.active.modelId === modelId;

  const isSelectedLevel = (harnessId: string, modelId: string, levelId: string) =>
    isSelectedExternal(harnessId, modelId) && data.active.reasoningEffort === levelId;

  const renderModelRow = (
    item: PreviewTarget & { key: string; subtitle?: string; disabledReason?: string },
  ) => {
    const active = isSelectedExternal(item.harnessId, item.modelId);
    const isPreviewing =
      previewed?.harnessId === item.harnessId && previewed?.modelId === item.modelId;
    return (
      <button
        key={item.key}
        type="button"
        className="fg-picker-row"
        data-picker-model={item.modelId || 'default'}
        data-picker-harness={item.harnessId}
        data-active={active || undefined}
        data-preview={isPreviewing || undefined}
        disabled={item.disabled}
        title={item.disabledReason || undefined}
        onMouseEnter={() => handleModelPreview(item)}
        onFocus={() => handleModelPreview(item)}
        onClick={() => handleModelClick(item)}
      >
        <span className="fg-picker-row-copy">
          <span className="fg-picker-row-label">{item.modelLabel}</span>
          {item.subtitle && <span className="fg-picker-row-sub">{item.subtitle}</span>}
        </span>
        {item.reasoningLevels.length > 0 && <ShellIcon name="chevronRight" />}
      </button>
    );
  };

  return (
    <div ref={rootRef} className="fg-picker-wrap" data-picker-open={open || undefined}>
      <button
        ref={triggerRef}
        type="button"
        className="fg-model fg-picker-trigger"
        aria-label="选择模型"
        aria-haspopup="dialog"
        aria-expanded={open}
        data-session-family={data.sessionFamily || 'new'}
        data-tooltip={triggerTooltip}
        disabled={disabled}
        onClick={() => (open ? setOpen(false) : openPicker())}
      >
        <ProviderIcon
          id={local ? '__local__' : data.active.kind === 'external_harness' ? data.active.harnessId : '__builtin__'}
          size={15}
          className="fg-picker-trigger-icon"
        />
        <span className="fg-picker-trigger-label">{triggerLabel}</span>
        <ShellIcon name="chevronDown" className="ui-icon fg-picker-trigger-chevron" />
      </button>

      {open && (
        <div
          className="fg-picker-popover"
          role="dialog"
          aria-label="选择模型与思考深度"
          data-placement={placement}
          data-has-levels={showLevelsPane || undefined}
        >
          <div className="fg-picker-rail" role="tablist" aria-label="模型提供方" aria-orientation="vertical">
            <button
              type="button"
              role="tab"
              className="fg-picker-rail-btn"
              aria-selected={railTab === FAVORITES_TAB}
              aria-label="收藏模型"
              data-tooltip={data.externalDisabled ? data.providers[0]?.disabledReason : '收藏模型'}
              data-rail-tab="favorites"
              disabled={data.externalDisabled}
              onClick={() => {
                setRailTab(FAVORITES_TAB);
                const first = data.favorites[0];
                setPreviewed(
                  first
                    ? {
                        harnessId: first.harnessId,
                        harnessName: first.harnessName,
                        modelId: first.modelId,
                        modelLabel: first.modelLabel,
                        reasoningLevels: first.reasoningLevels || [],
                        defaultReasoningEffort: first.defaultReasoningEffort || '',
                        disabled: first.disabled,
                      }
                    : null,
                );
              }}
            >
              <ShellIcon name="star" />
            </button>

            <div className="fg-picker-rail-list">
              {data.providers.map((provider) => {
                const selected = railTab === provider.id;
                const cleanProvName = cleanHarnessDisplayName(provider.name);
                const tip = provider.disabledReason
                  ? provider.disabledReason
                  : provider.available
                    ? cleanProvName
                    : `${cleanProvName}（${provider.statusLabel}）`;
                return (
                  <button
                    key={provider.id}
                    type="button"
                    role="tab"
                    className="fg-picker-rail-btn"
                    aria-selected={selected}
                    aria-label={cleanProvName}
                    data-tooltip={tip}
                    data-rail-tab={provider.id}
                    disabled={provider.disabled}
                    title={provider.disabledReason || undefined}
                    onClick={() => {
                      setRailTab(provider.id);
                      const matched =
                        provider.models.find((m) => m.id === data.active.modelId) ||
                        provider.models[0] ||
                        null;
                      setPreviewed(
                        matched
                          ? {
                              harnessId: provider.id,
                              harnessName: cleanProvName,
                              modelId: matched.id,
                              modelLabel: matched.label,
                              reasoningLevels: matched.reasoningLevels || [],
                              defaultReasoningEffort: matched.defaultReasoningEffort || '',
                              disabled: provider.disabled,
                            }
                          : null,
                      );
                    }}
                  >
                    <ProviderIcon id={provider.id} size={18} className="fg-picker-rail-icon" />
                  </button>
                );
              })}
            </div>

            {showBuiltinTab && (
              <>
                <div className="fg-picker-rail-sep" aria-hidden="true" />

                <button
                  type="button"
                  role="tab"
                  className="fg-picker-rail-btn"
                  aria-selected={railTab === BUILTIN_TAB}
                  aria-label="过渡内置引擎"
                  data-tooltip={data.builtinDisabled ? data.builtinOptions[0]?.disabledReason : '过渡内置 · 即将下线'}
                  data-rail-tab="builtin"
                  disabled={data.builtinDisabled}
                  title={data.builtinDisabled ? data.builtinOptions[0]?.disabledReason : undefined}
                  onClick={() => {
                    setRailTab(BUILTIN_TAB);
                    setPreviewed(null);
                  }}
                >
                  <ProviderIcon id="__builtin__" size={18} className="fg-picker-rail-icon" />
                </button>
              </>
            )}

            <a
              className="fg-picker-rail-btn fg-picker-rail-settings"
              href="#/settings/agents"
              aria-label="管理外部提供方"
              data-tooltip="管理提供方与模型"
              onClick={() => setOpen(false)}
            >
              <ShellIcon name="plus" />
            </a>
          </div>

          <div className="fg-picker-models">
            <div className="fg-picker-search-wrap">
              <input
                ref={searchRef}
                type="search"
                className="fg-picker-search"
                aria-label="搜索模型"
                placeholder="搜索模型…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>

            <div className="fg-picker-list" data-picker-list="">
              {normalizedQuery ? (
                searchResults.length > 0 ? (
                  searchResults.map((res) =>
                    renderModelRow({
                      ...res,
                      subtitle: res.harnessName,
                    }),
                  )
                ) : (
                  <p className="fg-picker-empty">没有匹配的模型</p>
                )
              ) : railTab === FAVORITES_TAB ? (
                data.favorites.length > 0 ? (
                  data.favorites.map((fav) =>
                    renderModelRow({
                      key: `fav::${fav.harnessId}::${fav.modelId}`,
                      harnessId: fav.harnessId,
                      harnessName: fav.harnessName,
                      modelId: fav.modelId,
                      modelLabel: fav.modelLabel,
                      subtitle: fav.harnessShortLabel || fav.harnessName,
                      reasoningLevels: fav.reasoningLevels || [],
                      defaultReasoningEffort: fav.defaultReasoningEffort || '',
                      disabled: fav.disabled,
                      disabledReason: fav.disabledReason,
                    }),
                  )
                ) : (
                  <p className="fg-picker-empty">暂无收藏模型，可在设置中星标常用模型</p>
                )
              ) : railTab === BUILTIN_TAB ? (
                <>
                  {data.builtinOptions.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      className="fg-picker-row"
                      data-picker-builtin={opt.value}
                      data-active={!local && currentValue === opt.value ? true : undefined}
                      disabled={opt.disabled}
                      title={opt.disabledReason || undefined}
                      onClick={() => commitBuiltinOrLocal(opt.value)}
                    >
                      <span className="fg-picker-row-copy">
                        <span className="fg-picker-row-label">{opt.label}</span>
                      </span>
                    </button>
                  ))}
                  <button
                    type="button"
                    className="fg-picker-row"
                    data-picker-local="true"
                    data-active={local || undefined}
                    onClick={() => commitBuiltinOrLocal('local')}
                  >
                    <span className="fg-picker-row-copy">
                      <span className="fg-picker-row-label">本地检索</span>
                      <span className="fg-picker-row-sub">直查 DataHub 快照</span>
                    </span>
                  </button>
                </>
              ) : currentProvider ? (
                <>
                  <div className="fg-picker-section-head">
                    <span>{cleanHarnessDisplayName(currentProvider.name)}</span>
                    {!currentProvider.available && <span>{currentProvider.statusLabel}</span>}
                  </div>
                  {currentProvider.models.length > 0 ? (
                    currentProvider.models.map((m: HarnessPickerModelItem) =>
                      renderModelRow({
                        key: `${currentProvider.id}::${m.id}`,
                        harnessId: currentProvider.id,
                        harnessName: cleanHarnessDisplayName(currentProvider.name),
                        modelId: m.id,
                        modelLabel: m.label,
                        reasoningLevels: m.reasoningLevels || [],
                        defaultReasoningEffort: m.defaultReasoningEffort || '',
                        disabled: currentProvider.disabled,
                        disabledReason: currentProvider.disabledReason,
                      }),
                    )
                  ) : (
                    renderModelRow({
                      key: `${currentProvider.id}::default`,
                      harnessId: currentProvider.id,
                      harnessName: cleanHarnessDisplayName(currentProvider.name),
                      modelId: '',
                      modelLabel: `${cleanHarnessDisplayName(currentProvider.name)}（跟随 CLI 默认）`,
                      reasoningLevels: [],
                      defaultReasoningEffort: '',
                      disabled: currentProvider.disabled,
                      disabledReason: currentProvider.disabledReason,
                    })
                  )}
                </>
              ) : (
                <p className="fg-picker-empty">暂无可用提供方</p>
              )}
            </div>
          </div>

          {showLevelsPane && previewed && (
            <div className="fg-picker-levels" data-picker-levels="">
              <div className="fg-picker-levels-head">
                <strong>Thinking Level</strong>
                <span>{previewed.modelLabel}</span>
              </div>
              <div className="fg-picker-levels-list">
                {previewed.reasoningLevels.map((lvl) => {
                  const selected = isSelectedLevel(previewed.harnessId, previewed.modelId, lvl.id);
                  const isDefault = !selected && previewed.defaultReasoningEffort === lvl.id;
                  return (
                    <button
                      key={lvl.id}
                      type="button"
                      className="fg-picker-row fg-picker-level-btn"
                      data-picker-level={lvl.id}
                      data-active={selected || undefined}
                      disabled={previewed.disabled}
                      onClick={() => commitExternal(previewed.harnessId, previewed.modelId, lvl.id)}
                    >
                      <span className="fg-picker-row-label">{lvl.label}</span>
                      {isDefault && <span className="fg-picker-row-sub">默认</span>}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
