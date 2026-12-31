import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  Select,
  StatusBanner,
  notifyToast,
} from '../../components';
import { ShellIcon } from '../../icons';
import {
  decayShortTag,
  evaluatePreTradeGates,
  extractCode6,
  fmtNum,
  todayIso,
  toNum,
  withBase,
} from './helpers';
import {
  EMPTY_VETO_CHECK,
  type AnyRow,
  type LogicEntityOption,
  type VetoCheckState,
} from './types';

export interface JournalEntryDrawerProps {
  open: boolean;
  busy: boolean;
  entries: AnyRow[];
  frameworks: AnyRow[];
  logicEntities: LogicEntityOption[];
  targetEquity: number | null;
  openTotalPos: number;
  onClose: () => void;
  onRefresh: () => void;
  onCreateJournal?: (payload: any) => Promise<any> | void;
  onVetoCheck?: (symbol: string) => Promise<any>;
}

export function JournalEntryDrawer({
  open,
  busy,
  entries,
  frameworks,
  logicEntities,
  targetEquity,
  openTotalPos,
  onClose,
  onRefresh,
  onCreateJournal,
  onVetoCheck,
}: JournalEntryDrawerProps) {
  const [symbolInput, setSymbolInput] = useState('');
  const [actionInput, setActionInput] = useState<'buy' | 'sell' | 'hold' | 'skip'>('buy');
  const [tradeDateInput, setTradeDateInput] = useState(todayIso());
  const [fillInput, setFillInput] = useState('');
  const [stopInput, setStopInput] = useState('');
  const [sizeInput, setSizeInput] = useState('');
  const [frameworkInput, setFrameworkInput] = useState('');
  const [logicEntityId, setLogicEntityId] = useState('');
  const [logicEntityManual, setLogicEntityManual] = useState(false);
  const [plannedInput, setPlannedInput] = useState('');
  const [targetInput, setTargetInput] = useState('');
  const [notesInput, setNotesInput] = useState('');
  const [overrideConfirmed, setOverrideConfirmed] = useState(false);
  const [formError, setFormError] = useState('');
  const [vetoCheck, setVetoCheck] = useState<VetoCheckState>(EMPTY_VETO_CHECK);

  const vetoReqSeqRef = useRef(0);

  // Auto-match Logic OS entity by symbol when user types in drawer
  useEffect(() => {
    if (!open || logicEntityManual) return;
    const code6 = extractCode6(symbolInput);
    if (!code6 || code6.length < 6) {
      if (!symbolInput.trim()) setLogicEntityId('');
      return;
    }
    const matched = logicEntities.find((ent) => extractCode6(ent.symbol) === code6);
    if (matched) setLogicEntityId(matched.id);
  }, [open, symbolInput, logicEntities, logicEntityManual]);

  // Debounced real-time Pre-Trade Veto Check
  useEffect(() => {
    if (!open) return;
    const sym = symbolInput.trim();
    if (extractCode6(sym).length < 6) {
      setVetoCheck(EMPTY_VETO_CHECK);
      return;
    }
    const seq = ++vetoReqSeqRef.current;
    const timer = globalThis.setTimeout(async () => {
      setVetoCheck((prev) => ({ ...prev, loading: true, checkedSymbol: sym, error: '' }));
      try {
        let data: any = null;
        if (onVetoCheck) {
          data = await onVetoCheck(sym);
        } else if (typeof fetch === 'function') {
          const res = await fetch(
            withBase(`/api/research/pit-cockpit/veto-check?symbol=${encodeURIComponent(sym)}`),
            { credentials: 'same-origin', headers: { Accept: 'application/json' } },
          );
          if (res.ok) data = await res.json().catch(() => null);
        }
        if (seq !== vetoReqSeqRef.current) return;
        if (!data || data.available === false) {
          setVetoCheck({
            ...EMPTY_VETO_CHECK,
            checkedSymbol: sym,
            error: data?.reason || '排雷服务暂不可用',
          });
          return;
        }
        setVetoCheck({
          loading: false,
          checkedSymbol: String(data.symbol || sym),
          is_vetoed: Boolean(data.is_vetoed),
          veto_reasons: Array.isArray(data.veto_reasons) ? data.veto_reasons : [],
          latest_close: toNum(data.latest_close),
          latest_trade_date: String(data.latest_trade_date || ''),
          name: String(data.name || ''),
          sw1_industry: String(data.sw1_industry || ''),
          error: '',
        });
      } catch (err: any) {
        if (seq !== vetoReqSeqRef.current) return;
        setVetoCheck({
          ...EMPTY_VETO_CHECK,
          checkedSymbol: sym,
          error: String(err?.message || '排雷校验失败'),
        });
      }
    }, 320);

    return () => globalThis.clearTimeout(timer);
  }, [open, symbolInput, onVetoCheck]);

  const preTradeGates = useMemo(
    () =>
      evaluatePreTradeGates({
        vetoCheck,
        frameworkInput,
        frameworks,
        fillInput,
        plannedInput,
        stopInput,
        sizeInput,
        actionInput,
        targetEquity,
        openTotalPos,
      }),
    [
      vetoCheck,
      frameworkInput,
      frameworks,
      fillInput,
      plannedInput,
      stopInput,
      sizeInput,
      actionInput,
      targetEquity,
      openTotalPos,
    ],
  );

  const resetDrawerForm = () => {
    setSymbolInput('');
    setActionInput('buy');
    setTradeDateInput(todayIso());
    setFillInput('');
    setStopInput('');
    setSizeInput('');
    setFrameworkInput('');
    setLogicEntityId('');
    setLogicEntityManual(false);
    setPlannedInput('');
    setTargetInput('');
    setNotesInput('');
    setOverrideConfirmed(false);
    setFormError('');
    setVetoCheck(EMPTY_VETO_CHECK);
  };

  const handleCreateSubmit = async (ev: FormEvent) => {
    ev.preventDefault();
    setFormError('');
    const sym = symbolInput.trim();
    if (!sym) {
      setFormError('请输入标的代码（如 600519 或 300750.SZ）');
      return;
    }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(tradeDateInput.trim())) {
      setFormError('交易日期格式须为 YYYY-MM-DD');
      return;
    }
    if (preTradeGates.hasRedAlert && !overrideConfirmed) {
      setFormError('当前触发买前铁律红灯：请勾选下方例外确认并在逻辑摘要中写明理由后提交。');
      return;
    }

    const payload: Record<string, any> = {
      symbol: sym,
      action: actionInput,
      trade_date: tradeDateInput.trim(),
      notes: notesInput.trim(),
    };
    if (plannedInput.trim()) payload.planned_price = Number(plannedInput);
    if (fillInput.trim()) payload.fill_price = Number(fillInput);
    if (stopInput.trim()) payload.stop_loss_price = Number(stopInput);
    if (targetInput.trim()) payload.target_price = Number(targetInput);
    if (sizeInput.trim()) payload.position_size_pct = Number(sizeInput);
    if (frameworkInput.trim()) payload.framework_id = frameworkInput.trim();

    try {
      const createdRes = await onCreateJournal?.(payload);
      const selectedEntity = logicEntityId
        ? logicEntities.find((ent) => ent.id === logicEntityId) || null
        : null;
      if (selectedEntity && typeof fetch === 'function') {
        let createdEntryId = String(
          (createdRes as Record<string, any> | undefined)?.entry_id ||
            (createdRes as Record<string, any> | undefined)?.entry?.entry_id ||
            (createdRes as Record<string, any> | undefined)?.id ||
            '',
        ).trim();
        if (!createdEntryId) {
          try {
            const latestRes = await fetch(withBase('/api/research/pit-cockpit/journal'), {
              credentials: 'same-origin',
              headers: { Accept: 'application/json' },
            });
            const latestData = (await latestRes.json().catch(() => null)) as { entries?: AnyRow[] } | null;
            const matched = (latestData?.entries || []).find(
              (item) => item.symbol === sym && item.trade_date === payload.trade_date,
            );
            createdEntryId = String(matched?.entry_id || latestData?.entries?.[0]?.entry_id || '');
          } catch {
            const fallback = entries.find(
              (item) => item.symbol === sym && item.trade_date === payload.trade_date,
            );
            createdEntryId = String(fallback?.entry_id || '');
          }
        }
        if (createdEntryId) {
          try {
            const linkRes = await fetch(withBase('/api/research/logic/cockpit-links'), {
              method: 'POST',
              credentials: 'same-origin',
              headers: {
                Accept: 'application/json',
                'Content-Type': 'application/json',
                'X-Research-User-Action': '?1',
              },
              body: JSON.stringify({
                entry_id: createdEntryId,
                symbol: sym,
                entity_id: selectedEntity.id,
                ...(selectedEntity.primary_theme_slug
                  ? { theme_slug: selectedEntity.primary_theme_slug }
                  : {}),
              }),
            });
            if (linkRes.ok) {
              onRefresh();
            } else {
              notifyToast('交易已入账，但逻辑档案关联未能保存', { tone: 'warning' });
            }
          } catch {
            notifyToast('交易已入账，但逻辑档案关联未能保存', { tone: 'warning' });
          }
        }
      }
      resetDrawerForm();
      onClose();
      notifyToast('已记录投研决策与止损纪律', { tone: 'success' });
    } catch (err: any) {
      setFormError(String(err?.message || '写入交易账本失败'));
    }
  };

  return (
    <GlassModal
      title="记一笔投研决策"
      open={open}
      drawer
      size="md"
      onClose={onClose}
    >
      <div className="rwb-strat-gate-grid" role="region" aria-label="买前四项铁律实时门禁">
        {preTradeGates.rules.map((rule) => (
          <div key={rule.key} className="rwb-strat-gate-item" data-gate-tone={rule.tone}>
            <div className="rwb-strat-gate-head">
              <strong>{rule.title}</strong>
              <Badge tone={rule.tone} size="sm">{rule.status}</Badge>
            </div>
            <span className="rwb-strat-gate-detail" data-tooltip={rule.detail}>{rule.detail}</span>
          </div>
        ))}
      </div>

      <form className="rwb-strat-drawer-form" onSubmit={(ev) => { void handleCreateSubmit(ev); }}>
        <div className="rwb-strat-form-row-2">
          <Field label="标的代码" required>
            {(attrs) => (
              <input
                {...attrs}
                type="text"
                className="rwb-strat-input"
                placeholder="600519 或 300750.SZ"
                value={symbolInput}
                onChange={(e) => {
                  setSymbolInput(e.target.value);
                  setLogicEntityManual(false);
                }}
              />
            )}
          </Field>
          <Field label="交易方向">
            {(attrs) => (
              <Select
                {...attrs}
                aria-label="交易方向"
                value={actionInput}
                onChange={(e) => setActionInput(e.target.value as 'buy' | 'sell' | 'hold' | 'skip')}
              >
                <option value="buy">买入 (buy)</option>
                <option value="sell">卖出 (sell)</option>
                <option value="hold">持有观察 (hold)</option>
                <option value="skip">排雷放弃 (skip)</option>
              </Select>
            )}
          </Field>
        </div>

        {vetoCheck.checkedSymbol && (vetoCheck.name || vetoCheck.latest_close !== null) ? (
          <div className="rwb-strat-hint-row">
            <span>
              {vetoCheck.name ? <strong>{vetoCheck.name}</strong> : null}
              {vetoCheck.sw1_industry ? ` · ${vetoCheck.sw1_industry}` : ''}
              {vetoCheck.latest_close !== null ? ` · 参考现价 ${fmtNum(vetoCheck.latest_close)}` : ''}
            </span>
            {vetoCheck.latest_close !== null && !fillInput ? (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setFillInput(String(vetoCheck.latest_close))}
              >
                填入参考价
              </Button>
            ) : null}
          </div>
        ) : null}

        <div className="rwb-strat-form-row-2">
          <Field label="交易日期" required>
            {(attrs) => (
              <input
                {...attrs}
                type="date"
                className="rwb-strat-input"
                value={tradeDateInput}
                onChange={(e) => setTradeDateInput(e.target.value)}
              />
            )}
          </Field>
          <Field label="实际成交价">
            {(attrs) => (
              <input
                {...attrs}
                type="number"
                step="0.01"
                min="0.01"
                className="rwb-strat-input"
                placeholder="如 1523.50"
                value={fillInput}
                onChange={(e) => setFillInput(e.target.value)}
              />
            )}
          </Field>
        </div>

        <div className="rwb-strat-form-row-2">
          <Field label="盘中止损价">
            {(attrs) => (
              <input
                {...attrs}
                type="number"
                step="0.01"
                min="0.01"
                className="rwb-strat-input"
                placeholder="买入必填止损价"
                value={stopInput}
                onChange={(e) => setStopInput(e.target.value)}
              />
            )}
          </Field>
          <Field label="仓位占比 %">
            {(attrs) => (
              <input
                {...attrs}
                type="number"
                step="0.5"
                min="0"
                max="100"
                className="rwb-strat-input"
                placeholder="如 10"
                value={sizeInput}
                onChange={(e) => setSizeInput(e.target.value)}
              />
            )}
          </Field>
        </div>

        <Field label="所属常胜框架">
          {(attrs) => (
            <Select
              {...attrs}
              aria-label="所属常胜框架"
              value={frameworkInput}
              onChange={(e) => setFrameworkInput(e.target.value)}
            >
              <option value="">不指定框架（可选）</option>
              {frameworks.map((fw) => (
                <option key={fw.framework_id} value={fw.framework_id}>
                  {decayShortTag(fw.status)} {fw.name} ({fw.framework_id})
                </option>
              ))}
            </Select>
          )}
        </Field>

        <Field label="关联 Logic OS 逻辑档案">
          {(attrs) => (
            <Select
              {...attrs}
              aria-label="关联逻辑档案"
              data-cockpit-logic-entity-select=""
              value={logicEntityId}
              onChange={(e) => {
                setLogicEntityId(e.target.value);
                setLogicEntityManual(true);
              }}
            >
              <option value="">不关联逻辑档案（可选）</option>
              {logicEntities.map((ent) => (
                <option key={ent.id} value={ent.id}>
                  {ent.name}{ent.symbol ? ` (${ent.symbol})` : ''}
                </option>
              ))}
            </Select>
          )}
        </Field>

        <Field label="核心逻辑摘要 / 止损纪律">
          {(attrs) => (
            <input
              {...attrs}
              type="text"
              className="rwb-strat-input"
              placeholder="写明触发买入/放弃的核心依据与例外说明…"
              value={notesInput}
              onChange={(e) => setNotesInput(e.target.value)}
            />
          )}
        </Field>

        <details className="rwb-strat-details">
          <summary>
            <span>高级字段（计划价 / 目标止盈价）</span>
            <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>用于计算滑点与盈亏比</span>
          </summary>
          <div className="rwb-strat-details-body">
            <div className="rwb-strat-form-row-2">
              <Field label="计划价格">
                {(attrs) => (
                  <input
                    {...attrs}
                    type="number"
                    step="0.01"
                    min="0.01"
                    className="rwb-strat-input"
                    placeholder="可选"
                    value={plannedInput}
                    onChange={(e) => setPlannedInput(e.target.value)}
                  />
                )}
              </Field>
              <Field label="目标止盈价">
                {(attrs) => (
                  <input
                    {...attrs}
                    type="number"
                    step="0.01"
                    min="0.01"
                    className="rwb-strat-input"
                    placeholder="可选"
                    value={targetInput}
                    onChange={(e) => setTargetInput(e.target.value)}
                  />
                )}
              </Field>
            </div>
          </div>
        </details>

        {preTradeGates.hasRedAlert ? (
          <label className="rwb-strat-hint-row" style={{ cursor: 'pointer' }}>
            <span>
              <input
                type="checkbox"
                checked={overrideConfirmed}
                onChange={(e) => setOverrideConfirmed(e.target.checked)}
              />{' '}
              我已知悉买前铁律红灯告警，仍按买方裁量例外入账并留痕复盘
            </span>
          </label>
        ) : null}

        {formError ? (
          <StatusBanner tone="warning" title="请核对表单" onDismiss={() => setFormError('')}>
            {formError}
          </StatusBanner>
        ) : null}

        <div className="rwb-strat-row-actions">
          <Button variant="ghost" onClick={onClose}>
            取消
          </Button>
          <Button type="submit" variant="primary" pending={busy}>
            <ShellIcon name="save" />
            保存
          </Button>
        </div>
      </form>
    </GlassModal>
  );
}
