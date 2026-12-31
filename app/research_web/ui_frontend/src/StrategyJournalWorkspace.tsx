import { useEffect, useMemo, useState } from 'react';
import {
  Badge,
  Button,
  RefreshButton,
  StateView,
  StatusBanner,
  Tabs,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { JournalAlertsModal } from './strategy/journal/JournalAlertsModal';
import { JournalEntryDrawer } from './strategy/journal/JournalEntryDrawer';
import { JournalReviewTab } from './strategy/journal/JournalReviewTab';
import {
  JournalInlineEditBar,
  JournalTablePane,
  buildJournalTableRows,
} from './strategy/journal/JournalTableSection';
import { PortfolioBudgetStrip } from './strategy/journal/PortfolioBudgetStrip';
import {
  NOOP,
  computeAlertCounts,
  computeBudgetStatus,
  computePortfolioSummary,
  openUrgencyScore,
  todayIso,
  withBase,
} from './strategy/journal/helpers';
import type {
  AnyRow,
  LogicEntityOption,
  StrategyJournalWorkspaceProps,
} from './strategy/journal/types';
import './styles/strategy-workspace.css';

export type { StrategyJournalWorkspaceProps };

export function StrategyJournalWorkspace({
  loading = false,
  busy = false,
  alertsLoading = false,
  pushingAlerts = false,
  error = '',
  overview = null,
  journal = null,
  alerts = null,
  onRefresh = NOOP,
  onRefreshAlerts,
  onPushAlerts,
  onCreateJournal,
  onUpdateJournal,
  onDeleteJournal,
  onVetoCheck,
  onOpenAsset,
}: StrategyJournalWorkspaceProps) {
  const [activeTab, setActiveTab] = useState<'open' | 'closed' | 'all' | 'review'>('open');
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [alertsModalOpen, setAlertsModalOpen] = useState(false);
  const [recomputingAttribution, setRecomputingAttribution] = useState(false);

  // Logic OS entities catalog
  const [logicEntities, setLogicEntities] = useState<LogicEntityOption[]>([]);

  // Inline stop/close editor state
  const [editingEntry, setEditingEntry] = useState<AnyRow | null>(null);
  const [editStopPrice, setEditStopPrice] = useState('');
  const [editExitPrice, setEditExitPrice] = useState('');
  const [editExitDate, setEditExitDate] = useState(todayIso());
  const [editLesson, setEditLesson] = useState('');
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);

  // Fetch Logic OS entities (matching PitCockpitWorkspace pattern)
  useEffect(() => {
    if (typeof fetch !== 'function') return;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    fetch(withBase('/api/research/logic/entities'), {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
      ...(controller ? { signal: controller.signal } : {}),
    })
      .then(async (res) => {
        if (!res.ok) return null;
        return (await res.json().catch(() => null)) as Record<string, unknown> | null;
      })
      .then((data) => {
        if (!data || controller?.signal.aborted) return;
        const rawList = Array.isArray(data.items)
          ? data.items
          : Array.isArray(data.entities)
            ? data.entities
            : [];
        const mapped: LogicEntityOption[] = [];
        for (const row of rawList) {
          if (!row || typeof row !== 'object') continue;
          const r = row as Record<string, unknown>;
          const id = String(r.id || r.entity_id || '').trim();
          const symbol = String(r.symbol || '').trim();
          const name = String(r.name || symbol || id).trim();
          if (!id) continue;
          mapped.push({
            id,
            symbol,
            name,
            primary_theme_slug: r.primary_theme_slug ? String(r.primary_theme_slug) : null,
          });
        }
        setLogicEntities(mapped);
      })
      .catch(() => {
        // Silent fallback when Logic OS entities are unavailable
      });
    return () => controller?.abort();
  }, []);

  const entries: AnyRow[] = useMemo(
    () => (Array.isArray(journal?.entries) ? journal.entries : []),
    [journal?.entries],
  );
  const stats = journal?.stats || {};
  const frameworks: AnyRow[] = useMemo(
    () => (Array.isArray(overview?.decay_monitor?.frameworks) ? overview.decay_monitor.frameworks : []),
    [overview?.decay_monitor?.frameworks],
  );

  const openEntries = useMemo(
    () => entries.filter((e) => e.status === 'OPEN').sort((a, b) => openUrgencyScore(b) - openUrgencyScore(a)),
    [entries],
  );
  const closedEntries = useMemo(
    () =>
      entries
        .filter((e) => e.status === 'CLOSED')
        .sort((a, b) => String(b.exit_date || b.trade_date || '').localeCompare(String(a.exit_date || a.trade_date || ''))),
    [entries],
  );

  const portfolioSummary = useMemo(
    () => computePortfolioSummary(journal, openEntries, entries, overview),
    [journal, openEntries, entries, overview],
  );
  const budgetStatus = useMemo(
    () => computeBudgetStatus(portfolioSummary.budgetGap),
    [portfolioSummary.budgetGap],
  );

  const alertItems: AnyRow[] = useMemo(
    () => (Array.isArray(alerts?.alerts) ? alerts.alerts : []),
    [alerts?.alerts],
  );
  const alertCounts = useMemo(
    () => computeAlertCounts(alerts, alertItems),
    [alerts, alertItems],
  );

  const handleRecomputeAttribution = async () => {
    if (recomputingAttribution || typeof fetch !== 'function') return;
    setRecomputingAttribution(true);
    try {
      const res = await fetch(withBase('/api/research/logic/attribution/recompute'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({}),
      });
      const data = (await res.json().catch(() => null)) as Record<string, unknown> | null;
      if (!res.ok) {
        const msg = String(
          (data?.detail as Record<string, unknown> | undefined)?.message ||
            data?.detail ||
            data?.message ||
            `重算归因失败 (HTTP ${res.status})`,
        );
        notifyToast(msg, { tone: 'error' });
        return;
      }
      const updatedCount =
        typeof data?.updated_links_count === 'number'
          ? data.updated_links_count
          : typeof data?.updated_links === 'number'
            ? data.updated_links
            : typeof data?.recomputed === 'number'
              ? data.recomputed
              : null;
      notifyToast(
        updatedCount !== null
          ? `已完成 Beta/Alpha 归因重算（更新 ${updatedCount} 条）`
          : '已完成 Beta/Alpha 归因重算',
        { tone: 'success' },
      );
      onRefresh();
    } catch (err: any) {
      notifyToast(String(err?.message || '重算归因失败'), { tone: 'error' });
    } finally {
      setRecomputingAttribution(false);
    }
  };

  const openEditor = (entry: AnyRow) => {
    setEditingEntry(entry);
    setEditStopPrice(entry.stop_loss_price != null ? String(entry.stop_loss_price) : '');
    setEditExitPrice(entry.exit_price != null ? String(entry.exit_price) : '');
    setEditExitDate(entry.exit_date || todayIso());
    setEditLesson(entry.lesson_learned || '');
  };

  const handleSaveEdit = async (closeTrade: boolean) => {
    if (!editingEntry) return;
    const payload: Record<string, any> = {};
    if (editStopPrice.trim()) payload.stop_loss_price = Number(editStopPrice);
    if (editLesson.trim()) payload.lesson_learned = editLesson.trim();
    if (closeTrade) {
      if (!editExitPrice.trim()) {
        notifyToast('平仓结算须填写卖出/平仓价格', { tone: 'warning' });
        return;
      }
      payload.status = 'CLOSED';
      payload.exit_price = Number(editExitPrice);
      payload.exit_date = editExitDate.trim() || todayIso();
    }
    try {
      await onUpdateJournal?.(editingEntry.entry_id, payload);
      setEditingEntry(null);
      notifyToast(closeTrade ? '已平仓并更新复盘记录' : '已更新止损线与复盘备注', { tone: 'success' });
    } catch (err: any) {
      notifyToast(String(err?.message || '更新失败'), { tone: 'error' });
    }
  };

  const inlineEditPanel = (
    <JournalInlineEditBar
      editingEntry={editingEntry}
      editStopPrice={editStopPrice}
      editExitPrice={editExitPrice}
      editExitDate={editExitDate}
      editLesson={editLesson}
      busy={busy}
      onStopPriceChange={setEditStopPrice}
      onExitPriceChange={setEditExitPrice}
      onExitDateChange={setEditExitDate}
      onLessonChange={setEditLesson}
      onSaveEdit={(closeTrade) => { void handleSaveEdit(closeTrade); }}
      onCancel={() => setEditingEntry(null)}
    />
  );

  const rowBuilderShared = {
    busy,
    editingEntry,
    pendingDeleteId,
    onOpenAsset,
    onOpenEditor: openEditor,
    onSetPendingDeleteId: setPendingDeleteId,
    onClearEditingEntry: () => setEditingEntry(null),
    onDeleteJournal,
  };

  const tabItems = [
    {
      value: 'open',
      label: '持仓中',
      badge: openEntries.length,
      panel: (
        <JournalTablePane
          ariaLabel="当前持仓与盘中止损作战表"
          rows={buildJournalTableRows({ ...rowBuilderShared, list: openEntries })}
          inlineEditPanel={inlineEditPanel}
          emptyTitle="当前无进行中持仓"
          emptyText="点击右上角「+ 记一笔决策」登记建仓与止损线，系统将自动按风控紧迫度排序监控。"
        />
      ),
    },
    {
      value: 'closed',
      label: '已平仓',
      badge: closedEntries.length,
      panel: (
        <JournalTablePane
          ariaLabel="已平仓交易记录表"
          rows={buildJournalTableRows({ ...rowBuilderShared, list: closedEntries })}
          inlineEditPanel={inlineEditPanel}
          emptyTitle="暂无已平仓交易"
          emptyText="在持仓中点击「调止损/平仓」并填入平仓价后即可结算归档。"
        />
      ),
    },
    {
      value: 'all',
      label: '全部',
      badge: entries.length,
      panel: (
        <JournalTablePane
          ariaLabel="全部交易决策记录表"
          rows={buildJournalTableRows({ ...rowBuilderShared, list: entries })}
          inlineEditPanel={inlineEditPanel}
          emptyTitle="账本尚无交易记录"
          emptyText="点击右上角「+ 记一笔决策」开始记录您的买方交易与风控纪律。"
        />
      ),
    },
    {
      value: 'review',
      label: '纪律与心魔复盘',
      panel: (
        <JournalReviewTab
          entries={entries}
          closedEntries={closedEntries}
          stats={stats}
          portfolioSummary={portfolioSummary}
        />
      ),
    },
  ];

  const lakeUnavailable = Boolean(journal && journal.available === false);

  return (
    <div className="rwb-strat-root" data-strategy-journal-workspace="true">
      <header className="rwb-strat-header rwb-sticky-page-head">
        <div className="rwb-strat-title-group">
          <p className="rwb-strat-eyebrow">STRATEGY · PORTFOLIO &amp; RISK JOURNAL</p>
          <div className="rwb-strat-title-row">
            <ShellIcon name="shield" />
            <h1>持仓与风控</h1>
            <Badge tone="info" size="sm">
              持仓中 <span className="rwb-strat-num">{openEntries.length}</span>
            </Badge>
          </div>
        </div>
        <div className="rwb-strat-header-actions">
          <Button
            variant="secondary"
            size="sm"
            data-journal-alerts-trigger=""
            onClick={() => {
              setAlertsModalOpen(true);
              if (onRefreshAlerts && !alerts) {
                void onRefreshAlerts();
              }
            }}
          >
            <ShellIcon name="bell" />
            <span>风控预警 &amp; 推送</span>
            {alertCounts.total > 0 ? (
              <Badge
                tone={alertCounts.critical > 0 ? 'danger' : alertCounts.warning > 0 ? 'warning' : 'neutral'}
                size="sm"
              >
                <span className="rwb-strat-num">{alertCounts.total}</span>
              </Badge>
            ) : null}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            data-cockpit-recompute-attribution=""
            pending={recomputingAttribution}
            disabled={busy || recomputingAttribution}
            onClick={() => { void handleRecomputeAttribution(); }}
          >
            <ShellIcon name="refresh" />
            <span>重算归因</span>
          </Button>
          <Button
            variant="primary"
            size="sm"
            data-strategy-new-decision=""
            onClick={() => setDrawerOpen(true)}
          >
            <ShellIcon name="plus" />
            <span>+ 记一笔决策</span>
          </Button>
          <RefreshButton label="刷新" loading={loading} onClick={() => onRefresh()} />
        </div>
      </header>

      {error ? (
        <StatusBanner tone="danger" title="持仓与风控数据异常">
          {error}
        </StatusBanner>
      ) : null}

      {loading && !journal ? (
        <StateView variant="loading" layout="table" title="正在加载持仓与风控账本" />
      ) : lakeUnavailable ? (
        <StateView
          variant="empty"
          title="尚未检测到本地 PIT 投研数据湖"
          action={<Button variant="primary" onClick={() => onRefresh()}>重新检测</Button>}
        >
          当前环境未挂载 WorkDisk 或本地 PIT SQLite 库（{journal?.reason || 'pit_lake_not_found'}）。
        </StateView>
      ) : (
        <>
          <PortfolioBudgetStrip
            portfolioSummary={portfolioSummary}
            budgetStatus={budgetStatus}
          />

          <Tabs
            label="持仓与复盘视图"
            gliding
            value={activeTab}
            onChange={(next) => setActiveTab(next as 'open' | 'closed' | 'all' | 'review')}
            items={tabItems}
          />
        </>
      )}

      <JournalAlertsModal
        open={alertsModalOpen}
        alertsLoading={alertsLoading}
        pushingAlerts={pushingAlerts}
        alerts={alerts}
        alertItems={alertItems}
        alertCounts={alertCounts}
        onClose={() => setAlertsModalOpen(false)}
        onOpenAsset={onOpenAsset}
        onPushAlerts={onPushAlerts}
      />

      <JournalEntryDrawer
        open={drawerOpen}
        busy={busy}
        entries={entries}
        frameworks={frameworks}
        logicEntities={logicEntities}
        targetEquity={portfolioSummary.targetEquity}
        openTotalPos={portfolioSummary.openTotalPos}
        onClose={() => setDrawerOpen(false)}
        onRefresh={onRefresh}
        onCreateJournal={onCreateJournal}
        onVetoCheck={onVetoCheck}
      />
    </div>
  );
}
