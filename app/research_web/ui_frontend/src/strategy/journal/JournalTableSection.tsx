import { Badge, Button, Field } from '../../components';
import { ShellIcon } from '../../icons';
import { DataTable, sanitizeHref, type DataTableColumn, type DataTableRow } from '../../workspace-utils';
import {
  computeEntryRiskPct,
  fmtNum,
  fmtPct,
  logicAlertTone,
  pctToneClass,
  riskTone,
  toNum,
} from './helpers';
import type { AnyRow } from './types';

export const JOURNAL_TABLE_COLUMNS: DataTableColumn[] = [
  { key: 'symbol', label: '标的 / 行业', align: 'left' },
  { key: 'action', label: '方向 / 仓位', align: 'left' },
  { key: 'prices', label: '入场 / 止损 / 现价', align: 'right' },
  { key: 'dist', label: '距止损线', align: 'right' },
  { key: 'risk', label: '单笔风险', align: 'right' },
  { key: 'perf', label: '5D / 20D · β/α', align: 'right' },
  { key: 'discipline', label: '逻辑与纪律', align: 'left' },
  { key: 'ops', label: '操作', align: 'right' },
];

export interface BuildJournalRowsOptions {
  list: AnyRow[];
  busy: boolean;
  editingEntry: AnyRow | null;
  pendingDeleteId: string | null;
  onOpenAsset?: (symbol: string) => void;
  onOpenEditor: (entry: AnyRow) => void;
  onSetPendingDeleteId: (entryId: string | null) => void;
  onClearEditingEntry: () => void;
  onDeleteJournal?: (entryId: string) => Promise<any> | void;
}

export function buildJournalTableRows({
  list,
  busy,
  editingEntry,
  pendingDeleteId,
  onOpenAsset,
  onOpenEditor,
  onSetPendingDeleteId,
  onClearEditingEntry,
  onDeleteJournal,
}: BuildJournalRowsOptions): DataTableRow[] {
  return list.map((entry) => {
    const sym = String(entry.symbol || '').trim();
    const dist = toNum(entry.distance_to_stop_pct);
    const distClass =
      dist === null
        ? 'rwb-strat-num'
        : dist <= 0
          ? 'rwb-strat-num rwb-strat-danger'
          : dist <= 3.0
            ? 'rwb-strat-num rwb-strat-warn'
            : 'rwb-strat-num';
    const singleRisk = computeEntryRiskPct(entry);
    const ba = entry.beta_alpha;
    const hasBetaAlpha = Boolean(
      ba &&
        (typeof ba.sector_beta_pct === 'number' ||
          typeof ba.alpha_return_pct === 'number' ||
          typeof ba.stock_return_pct === 'number'),
    );
    const baTooltip = hasBetaAlpha
      ? `个股收益 ${fmtPct(ba?.stock_return_pct, 2)} · 行业 Beta ${fmtPct(ba?.sector_beta_pct, 2)} · 超额 Alpha ${fmtPct(ba?.alpha_return_pct, 2)}`
      : undefined;
    const alert = entry.logic_alert;
    const alertHref = sanitizeHref(
      alert?.href ||
        (alert?.entity_id ? `#/frameworks/entities/${encodeURIComponent(alert.entity_id)}` : undefined),
    );
    const alertTooltip = alert?.reasons?.length ? alert.reasons.join('；') : alert?.label || undefined;

    return {
      id: String(entry.entry_id),
      cells: {
        symbol: (
          <div>
            {onOpenAsset && sym ? (
              <button type="button" className="rwb-strat-sym-btn" onClick={() => onOpenAsset(sym)}>
                <span>{entry.name && entry.name !== sym ? entry.name : sym}</span>
                {entry.name && entry.name !== sym ? (
                  <span className="rwb-strat-muted rwb-strat-num">{sym}</span>
                ) : null}
              </button>
            ) : (
              <strong>
                {entry.name && entry.name !== sym ? `${entry.name} ` : ''}
                {sym}
              </strong>
            )}
            <div className="rwb-strat-pill-row" style={{ marginTop: 'var(--space-0-5)' }}>
              <Badge tone={entry.status === 'CLOSED' ? 'neutral' : 'info'} size="sm">
                {entry.status === 'CLOSED' ? '已平仓' : '持仓中'}
              </Badge>
              {entry.sw1_industry ? (
                <span className="rwb-strat-muted" style={{ fontSize: 'var(--text-xs)' }}>
                  {entry.sw1_industry}
                </span>
              ) : null}
            </div>
          </div>
        ),
        action: (
          <div>
            <span>
              {String(entry.action || '').toUpperCase()}
              {entry.position_size_pct != null ? (
                <strong className="rwb-strat-num"> · {fmtPct(entry.position_size_pct, 1, false)}</strong>
              ) : null}
            </span>
            <div className="rwb-strat-muted rwb-strat-num" style={{ fontSize: 'var(--text-xs)' }}>
              {entry.trade_date}
            </div>
          </div>
        ),
        prices: (
          <div className="rwb-strat-num">
            <div>入 {fmtNum(entry.fill_price ?? entry.planned_price)} / 损 {fmtNum(entry.stop_loss_price)}</div>
            <div className="rwb-strat-muted">现 {fmtNum(entry.latest_close ?? entry.exit_price)}</div>
          </div>
        ),
        dist: <span className={distClass}>{fmtPct(dist)}</span>,
        risk:
          singleRisk !== null ? (
            <Badge tone={riskTone(singleRisk)} size="sm">
              <span className="rwb-strat-num">{singleRisk.toFixed(2)}%</span>
            </Badge>
          ) : (
            <span className="rwb-strat-muted">--</span>
          ),
        perf: (
          <div className="rwb-strat-num">
            <span>{fmtPct(entry.subsequent_ret_5d_pct)} / {fmtPct(entry.subsequent_ret_20d_pct)}</span>
            {entry.realized_pnl_pct != null ? (
              <div className={pctToneClass(entry.realized_pnl_pct)}>实现 {fmtPct(entry.realized_pnl_pct)}</div>
            ) : null}
            {hasBetaAlpha ? (
              <div className="rwb-strat-beta-alpha rwb-strat-num" data-cockpit-beta-alpha="" data-tooltip={baTooltip}>
                <span>β {fmtPct(ba?.sector_beta_pct, 1)}</span>
                <span aria-hidden="true">·</span>
                <span className={pctToneClass(ba?.alpha_return_pct)}>α {fmtPct(ba?.alpha_return_pct, 1)}</span>
              </div>
            ) : null}
          </div>
        ),
        discipline: (
          <div className="rwb-strat-pill-row">
            {alert ? (
              alertHref ? (
                <a
                  className="rwb-strat-logic-link"
                  href={alertHref}
                  data-logic-alert-link=""
                  data-tooltip={alertTooltip}
                >
                  <Badge tone={logicAlertTone(alert.tone)} size="sm" data-logic-alert={alert.tone}>
                    {alert.label}
                  </Badge>
                </a>
              ) : (
                <Badge
                  tone={logicAlertTone(alert.tone)}
                  size="sm"
                  data-logic-alert={alert.tone}
                  data-tooltip={alertTooltip}
                >
                  {alert.label}
                </Badge>
              )
            ) : null}
            {entry.veto_triggered_at_entry ? (
              <Badge tone="danger" size="sm">排雷否决</Badge>
            ) : null}
            {entry.discipline_clean === false ? (
              <Badge
                tone="warning"
                size="sm"
                data-tooltip={(entry.discipline_violations || []).join('；')}
              >
                违约 ({(entry.discipline_violations || []).length})
              </Badge>
            ) : (
              <Badge tone="success" size="sm">合规</Badge>
            )}
          </div>
        ),
        ops: (
          <div className="rwb-strat-row-actions">
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => onOpenEditor(entry)}>
              调止损/平仓
            </Button>
            {pendingDeleteId === entry.entry_id ? (
              <>
                <Button
                  size="sm"
                  variant="danger"
                  disabled={busy}
                  onClick={() => {
                    if (editingEntry?.entry_id === entry.entry_id) onClearEditingEntry();
                    onSetPendingDeleteId(null);
                    void onDeleteJournal?.(entry.entry_id);
                  }}
                >
                  删除
                </Button>
                <Button size="sm" variant="ghost" disabled={busy} onClick={() => onSetPendingDeleteId(null)}>
                  取消
                </Button>
              </>
            ) : (
              <Button
                size="sm"
                variant="ghost"
                disabled={busy}
                aria-label={`删除 ${sym}`}
                data-tooltip="删除记录"
                onClick={() => onSetPendingDeleteId(entry.entry_id)}
              >
                <ShellIcon name="trash" />
              </Button>
            )}
          </div>
        ),
      },
    };
  });
}

export interface JournalInlineEditBarProps {
  editingEntry: AnyRow | null;
  editStopPrice: string;
  editExitPrice: string;
  editExitDate: string;
  editLesson: string;
  busy: boolean;
  onStopPriceChange: (v: string) => void;
  onExitPriceChange: (v: string) => void;
  onExitDateChange: (v: string) => void;
  onLessonChange: (v: string) => void;
  onSaveEdit: (closeTrade: boolean) => void;
  onCancel: () => void;
}

export function JournalInlineEditBar({
  editingEntry,
  editStopPrice,
  editExitPrice,
  editExitDate,
  editLesson,
  busy,
  onStopPriceChange,
  onExitPriceChange,
  onExitDateChange,
  onLessonChange,
  onSaveEdit,
  onCancel,
}: JournalInlineEditBarProps) {
  if (!editingEntry) return null;
  return (
    <div className="rwb-strat-inline-edit" role="region" aria-label="调整止损或平仓结算">
      <Field label={`调整 ${editingEntry.symbol} 止损价`}>
        {(attrs) => (
          <input
            {...attrs}
            type="number"
            step="0.01"
            min="0.01"
            className="rwb-strat-input"
            value={editStopPrice}
            onChange={(e) => onStopPriceChange(e.target.value)}
          />
        )}
      </Field>
      <Field label="平仓价（平仓时填写）">
        {(attrs) => (
          <input
            {...attrs}
            type="number"
            step="0.01"
            min="0.01"
            className="rwb-strat-input"
            value={editExitPrice}
            onChange={(e) => onExitPriceChange(e.target.value)}
          />
        )}
      </Field>
      <Field label="平仓日期">
        {(attrs) => (
          <input
            {...attrs}
            type="date"
            className="rwb-strat-input"
            value={editExitDate}
            onChange={(e) => onExitDateChange(e.target.value)}
          />
        )}
      </Field>
      <Field label="盘后教训 / 复盘">
        {(attrs) => (
          <input
            {...attrs}
            type="text"
            className="rwb-strat-input"
            value={editLesson}
            onChange={(e) => onLessonChange(e.target.value)}
          />
        )}
      </Field>
      <Button size="sm" variant="primary" disabled={busy} onClick={() => onSaveEdit(false)}>
        保存
      </Button>
      <Button size="sm" variant="secondary" disabled={busy} onClick={() => onSaveEdit(true)}>
        平仓
      </Button>
      <Button size="sm" variant="ghost" onClick={onCancel}>
        取消
      </Button>
    </div>
  );
}

export interface JournalTablePaneProps {
  ariaLabel: string;
  emptyTitle: string;
  emptyText: string;
  rows: DataTableRow[];
  inlineEditPanel: React.ReactNode;
}

export function JournalTablePane({
  ariaLabel,
  emptyTitle,
  emptyText,
  rows,
  inlineEditPanel,
}: JournalTablePaneProps) {
  return (
    <div className="rwb-strat-tier" style={{ marginTop: 'var(--space-3)' }}>
      {inlineEditPanel}
      <DataTable
        ariaLabel={ariaLabel}
        columns={JOURNAL_TABLE_COLUMNS}
        rows={rows}
        dense
        emptyTitle={emptyTitle}
        emptyText={emptyText}
      />
    </div>
  );
}
