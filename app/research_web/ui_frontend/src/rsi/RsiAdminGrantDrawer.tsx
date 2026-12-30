import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  RefreshButton,
  StateView,
  StatusBanner,
} from '../components';
import { ShellIcon } from '../icons';
import { request } from '../ResearchDrafts';
import '../styles/rsi-admin-drawer.css';

export type RsiAdminFetcher = <T>(
  path: string,
  signal: AbortSignal,
  body?: object,
  method?: string,
) => Promise<T>;

export interface RsiAdminAllowedRecipient {
  recipient: string;
  label: string;
  default_model: string;
}

export interface RsiAdminExtractionGrant {
  id: string;
  owner: string;
  source_id: string;
  version: string;
  scope: 'account' | 'upload' | string;
  recipient: string;
  model: string;
  limit_cents: number | null;
  free: boolean;
  active: boolean;
  expired: boolean;
  allowed: boolean;
  created_at: string;
  expires_at: string;
  granted_by: string;
  revoked_at: string | null;
  note?: string;
}

export interface RsiAdminDataBinding {
  id: string;
  owner: string;
  market: string;
  role: 'original' | 'target' | string;
  source_id: string;
  fields: string[];
  field_count: number;
  provenance_mode: 'realtime_captured' | 'historical_vintage' | string;
  allow_post_hoc_acknowledged: boolean;
  active: boolean;
  granted_by: string;
  granted_at: string;
  revoked_at: string | null;
}

export interface RsiMonthlyStoreSource {
  source_id: string;
  fields: string[];
  field_count: number;
  provenance_mode: string;
  post_hoc_export_unverified?: boolean;
  post_hoc_acknowledged?: boolean;
  min_periods: number;
  max_periods: number;
  start_month: string;
  end_month: string;
}

export interface RsiMonthlyStoreMarket {
  market: string;
  fields: string[];
  field_count: number;
  min_periods: number;
  max_periods: number;
  start_month: string;
  end_month: string;
  sources: RsiMonthlyStoreSource[];
}

export interface RsiMonthlyStoreSummary {
  available: boolean;
  market_count: number;
  dataset_count: number;
  markets: RsiMonthlyStoreMarket[];
  datasets?: Array<{
    market: string;
    field: string;
    source_id: string;
    provenance_mode: string;
    period_count: number;
    start_month: string;
    end_month: string;
  }>;
}

export interface RsiAdminGrantsResponse {
  admin_owner: string;
  allowed_recipients: RsiAdminAllowedRecipient[];
  extraction_grants: RsiAdminExtractionGrant[];
  data_bindings: RsiAdminDataBinding[];
  monthly_store: RsiMonthlyStoreSummary;
}

export interface StoreMarketSummaryItem {
  market: string;
  fields: string[];
  fieldCount: number;
  minPeriods: number;
  maxPeriods: number;
  periodLabel: string;
  rangeLabel: string;
  summaryLine: string;
  primarySourceId: string;
  primaryProvenanceMode: string;
  isCurrentMarket: boolean;
}

export interface RsiAdminGrantDrawerProps {
  open: boolean;
  onClose: () => void;
  currentMarket?: string;
  onChanged?: () => void;
  fetcher?: RsiAdminFetcher;
}

export const AGY_NEON_PRESET = {
  recipient: 'harness://builtin-agy',
  model: 'gemini-4-neon-high',
  defaultLimitCents: 100,
  minLimitCents: 1,
  maxLimitCents: 100000,
} as const;

const RECIPIENT_LABELS: Record<string, string> = {
  'harness://builtin-agy': 'AGY Neon（builtin-agy）',
  'harness://builtin-claude': 'Claude Code（builtin-claude）',
  'harness://builtin-codex': 'Codex（builtin-codex）',
};

const PROVENANCE_LABELS: Record<string, string> = {
  historical_vintage: '历史快照',
  realtime_captured: '实时采录',
};

export function formatGrantRecipientLabel(recipient: string | null | undefined): string {
  const clean = typeof recipient === 'string' ? recipient.trim() : '';
  if (!clean) return '--';
  if (Object.hasOwn(RECIPIENT_LABELS, clean)) {
    return RECIPIENT_LABELS[clean];
  }
  if (clean.startsWith('harness://')) {
    const id = clean.slice('harness://'.length).trim();
    return id ? `本地 Harness（${id}）` : '--';
  }
  return clean;
}

export function isAdminDeniedError(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false;
  const candidate = error as { status?: unknown; code?: unknown };
  const status = typeof candidate.status === 'number' ? candidate.status : 0;
  const code = typeof candidate.code === 'string' ? candidate.code.trim() : '';
  return (
    status === 403 ||
    status === 401 ||
    code === 'administrator_required' ||
    code === 'draft_identity_required' ||
    code === 'login_required'
  );
}

export function normalizeLimitCents(raw: string | number): number | null {
  const parsed = typeof raw === 'number' ? raw : Number(String(raw ?? '').trim());
  if (!Number.isFinite(parsed) || !Number.isInteger(parsed)) return null;
  if (parsed < AGY_NEON_PRESET.minLimitCents || parsed > AGY_NEON_PRESET.maxLimitCents) {
    return null;
  }
  return parsed;
}

export function summarizeStoreMarkets(
  monthlyStore: RsiMonthlyStoreSummary | null | undefined,
  currentMarket?: string,
): StoreMarketSummaryItem[] {
  if (!monthlyStore || !monthlyStore.available) return [];
  const cleanCurrent = typeof currentMarket === 'string' ? currentMarket.trim() : '';
  const rawMarkets = Array.isArray(monthlyStore.markets) ? monthlyStore.markets : [];

  const items: StoreMarketSummaryItem[] = rawMarkets
    .filter((entry): entry is RsiMonthlyStoreMarket => Boolean(entry && typeof entry.market === 'string' && entry.market.trim()))
    .map((entry) => {
      const market = entry.market.trim();
      const fields = Array.isArray(entry.fields)
        ? entry.fields.filter((f): f is string => typeof f === 'string' && Boolean(f.trim()))
        : [];
      const fieldCount = typeof entry.field_count === 'number' && entry.field_count >= 0
        ? entry.field_count
        : fields.length;
      const minPeriods = typeof entry.min_periods === 'number' && Number.isFinite(entry.min_periods)
        ? Math.max(0, Math.floor(entry.min_periods))
        : 0;
      const maxPeriods = typeof entry.max_periods === 'number' && Number.isFinite(entry.max_periods)
        ? Math.max(minPeriods, Math.floor(entry.max_periods))
        : minPeriods;

      const periodLabel =
        maxPeriods <= 0
          ? '--'
          : minPeriods === maxPeriods
            ? `${maxPeriods} 期`
            : `${minPeriods}–${maxPeriods} 期`;
      const start = typeof entry.start_month === 'string' ? entry.start_month.trim() : '';
      const end = typeof entry.end_month === 'string' ? entry.end_month.trim() : '';
      const rangeLabel = start && end ? `${start} ~ ${end}` : '--';

      const sources = Array.isArray(entry.sources) ? entry.sources : [];
      const rankedSource = [...sources].sort((a, b) => (b.field_count ?? 0) - (a.field_count ?? 0))[0];
      const primarySourceId = rankedSource?.source_id?.trim() || '';
      const primaryProvenanceMode = rankedSource?.provenance_mode?.trim() || '';

      return {
        market,
        fields,
        fieldCount,
        minPeriods,
        maxPeriods,
        periodLabel,
        rangeLabel,
        summaryLine: `${market} · ${fieldCount} 项字段 · ${periodLabel}`,
        primarySourceId,
        primaryProvenanceMode,
        isCurrentMarket: Boolean(cleanCurrent && market === cleanCurrent),
      };
    });

  items.sort((a, b) => {
    if (a.isCurrentMarket !== b.isCurrentMarket) return a.isCurrentMarket ? -1 : 1;
    return a.market.localeCompare(b.market);
  });
  return items;
}

function formatDateShort(iso: string | null | undefined): string {
  if (typeof iso !== 'string' || !iso.trim()) return '--';
  return iso.trim().slice(0, 10);
}

function formatErrorMessage(error: unknown, fallback: string): string {
  if (error && typeof error === 'object') {
    const msg = (error as { message?: unknown }).message;
    if (typeof msg === 'string' && msg.trim()) return msg.trim();
  }
  return fallback;
}

export function RsiAdminGrantDrawer({
  open,
  onClose,
  currentMarket,
  onChanged,
  fetcher = request,
}: RsiAdminGrantDrawerProps) {
  const [data, setData] = useState<RsiAdminGrantsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [denied, setDenied] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [limitInput, setLimitInput] = useState(String(AGY_NEON_PRESET.defaultLimitCents));
  const [limitError, setLimitError] = useState('');
  const [busyKey, setBusyKey] = useState('');
  const [notice, setNotice] = useState('');
  const [actionError, setActionError] = useState('');

  const readController = useRef<AbortController | null>(null);
  const writeController = useRef<AbortController | null>(null);

  useEffect(
    () => () => {
      readController.current?.abort();
      writeController.current?.abort();
    },
    [],
  );

  async function loadGrants(silent = false) {
    if (!open) return;
    readController.current?.abort();
    const controller = (readController.current = new AbortController());
    if (silent || data !== null) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }
    setLoadError('');
    setDenied(false);
    try {
      const payload = await fetcher<RsiAdminGrantsResponse>('/rsi-admin/grants', controller.signal);
      if (controller.signal.aborted) return;
      setData(payload);
    } catch (err) {
      if (controller.signal.aborted) return;
      if (isAdminDeniedError(err)) {
        setDenied(true);
      } else {
        setLoadError(formatErrorMessage(err, '读取管理员授权状态失败，请稍后重试。'));
      }
    } finally {
      if (readController.current === controller) readController.current = null;
      if (!controller.signal.aborted) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  }

  useEffect(() => {
    if (!open) {
      readController.current?.abort();
      writeController.current?.abort();
      setBusyKey('');
      return;
    }
    setNotice('');
    setActionError('');
    setLimitError('');
    void loadGrants(false);
  }, [open]);

  const marketSummaries = useMemo(
    () => summarizeStoreMarkets(data?.monthly_store, currentMarket),
    [data?.monthly_store, currentMarket],
  );

  const activeGrants = useMemo(
    () => (data?.extraction_grants ?? []).filter((item) => item.active),
    [data?.extraction_grants],
  );

  const activeBindings = useMemo(
    () => (data?.data_bindings ?? []).filter((item) => item.active),
    [data?.data_bindings],
  );

  const boundMarketsForAdmin = useMemo(() => {
    const owner = data?.admin_owner || '';
    const set = new Set<string>();
    for (const item of activeBindings) {
      if (item.owner === owner && item.role === 'original') {
        set.add(item.market);
      }
    }
    return set;
  }, [activeBindings, data?.admin_owner]);

  async function handleGrantAgyNeon() {
    if (busyKey) return;
    const parsedLimit = normalizeLimitCents(limitInput);
    if (parsedLimit === null) {
      setLimitError(
        `请输入 ${AGY_NEON_PRESET.minLimitCents} 至 ${AGY_NEON_PRESET.maxLimitCents} 的整数分`,
      );
      return;
    }
    setLimitError('');
    setActionError('');
    setNotice('');
    writeController.current?.abort();
    const controller = (writeController.current = new AbortController());
    setBusyKey('grant-agy');
    try {
      await fetcher(
        '/rsi-admin/grants/extraction',
        controller.signal,
        {
          recipient: AGY_NEON_PRESET.recipient,
          model: AGY_NEON_PRESET.model,
          limit_cents: parsedLimit,
        },
        'POST',
      );
      if (controller.signal.aborted) return;
      setNotice(`已授予 AGY Neon（builtin-agy）研报解读权限，额度上限 ${parsedLimit} 分。`);
      onChanged?.();
      await loadGrants(true);
    } catch (err) {
      if (controller.signal.aborted) return;
      if (isAdminDeniedError(err)) {
        setDenied(true);
      } else {
        setActionError(formatErrorMessage(err, '授予 AGY Neon 权限失败，请稍后重试。'));
      }
    } finally {
      if (writeController.current === controller) writeController.current = null;
      if (!controller.signal.aborted) setBusyKey('');
    }
  }

  async function handleRevokeGrant(grant: RsiAdminExtractionGrant) {
    if (busyKey) return;
    setActionError('');
    setNotice('');
    writeController.current?.abort();
    const controller = (writeController.current = new AbortController());
    setBusyKey(`revoke-grant:${grant.id}`);
    try {
      await fetcher(
        `/rsi-admin/grants/extraction/${encodeURIComponent(grant.id)}`,
        controller.signal,
        undefined,
        'DELETE',
      );
      if (controller.signal.aborted) return;
      setNotice(`已撤销 ${formatGrantRecipientLabel(grant.recipient)} 的研报解读授权。`);
      onChanged?.();
      await loadGrants(true);
    } catch (err) {
      if (controller.signal.aborted) return;
      if (isAdminDeniedError(err)) {
        setDenied(true);
      } else {
        setActionError(formatErrorMessage(err, '撤销授权失败，请稍后重试。'));
      }
    } finally {
      if (writeController.current === controller) writeController.current = null;
      if (!controller.signal.aborted) setBusyKey('');
    }
  }

  async function handleBindMarket(item: StoreMarketSummaryItem) {
    if (busyKey) return;
    setActionError('');
    setNotice('');
    writeController.current?.abort();
    const controller = (writeController.current = new AbortController());
    setBusyKey(`bind:${item.market}`);
    try {
      await fetcher(
        '/rsi-admin/grants/data-binding',
        controller.signal,
        {
          market: item.market,
          ...(item.primarySourceId ? { source_id: item.primarySourceId } : {}),
          ...(item.fields.length ? { fields: item.fields } : {}),
          ...(item.primaryProvenanceMode ? { provenance_mode: item.primaryProvenanceMode } : {}),
        },
        'POST',
      );
      if (controller.signal.aborted) return;
      setNotice(`已将 ${item.market}（${item.fieldCount} 项字段）绑定到当前管理员账号。`);
      onChanged?.();
      await loadGrants(true);
    } catch (err) {
      if (controller.signal.aborted) return;
      if (isAdminDeniedError(err)) {
        setDenied(true);
      } else {
        setActionError(formatErrorMessage(err, `绑定市场 ${item.market} 失败，请核对数据仓状态。`));
      }
    } finally {
      if (writeController.current === controller) writeController.current = null;
      if (!controller.signal.aborted) setBusyKey('');
    }
  }

  async function handleRevokeBinding(binding: RsiAdminDataBinding) {
    if (busyKey) return;
    setActionError('');
    setNotice('');
    writeController.current?.abort();
    const controller = (writeController.current = new AbortController());
    setBusyKey(`unbind:${binding.id}`);
    try {
      await fetcher(
        `/rsi-admin/grants/data-binding/${encodeURIComponent(binding.id)}`,
        controller.signal,
        undefined,
        'DELETE',
      );
      if (controller.signal.aborted) return;
      setNotice(`已解除 ${binding.owner} 对 ${binding.market} 的月度数据源绑定。`);
      onChanged?.();
      await loadGrants(true);
    } catch (err) {
      if (controller.signal.aborted) return;
      if (isAdminDeniedError(err)) {
        setDenied(true);
      } else {
        setActionError(formatErrorMessage(err, '解除数据源绑定失败，请稍后重试。'));
      }
    } finally {
      if (writeController.current === controller) writeController.current = null;
      if (!controller.signal.aborted) setBusyKey('');
    }
  }

  return (
    <GlassModal
      title="管理员授权与数据绑定"
      open={open}
      onClose={onClose}
      drawer
      size="lg"
      headerActions={
        !denied ? (
          <RefreshButton
            size="sm"
            loading={refreshing}
            disabled={loading || Boolean(busyKey)}
            onClick={() => void loadGrants(true)}
          />
        ) : undefined
      }
      footer={
        <Button size="sm" variant="secondary" onClick={onClose}>
          关闭
        </Button>
      }
    >
      <div className="rsi-admin-drawer" data-rsi-admin-drawer="">
        {notice ? (
          <StatusBanner
            tone="success"
            onDismiss={() => setNotice('')}
            data-rsi-admin-notice=""
          >
            {notice}
          </StatusBanner>
        ) : null}

        {actionError ? (
          <StatusBanner
            tone="danger"
            onDismiss={() => setActionError('')}
            data-rsi-admin-error=""
          >
            {actionError}
          </StatusBanner>
        ) : null}

        {denied ? (
          <section className="rsi-admin-denied" data-rsi-admin-denied="" role="status">
            <div className="rsi-admin-denied-head">
              <ShellIcon name="lock" className="ui-icon rsi-admin-denied-icon" />
              <span>仅管理员可配置研报解读授权与月度数据绑定</span>
            </div>
            <p className="rsi-admin-denied-copy">
              当前账号不具备管理员角色，因此无法查看或修改服务端授权文件与 SQLite 月度数据绑定。如需开通 AGY Neon 研报解读或绑定历史月度数据，请联系系统管理员操作。
            </p>
          </section>
        ) : loading && data === null ? (
          <StateView variant="loading" layout="detail" title="正在读取管理员授权状态" />
        ) : loadError && data === null ? (
          <StateView
            variant="error"
            title="暂时无法读取管理员授权"
            action={
              <Button size="sm" variant="secondary" onClick={() => void loadGrants(false)}>
                重试
              </Button>
            }
          >
            {loadError}
          </StateView>
        ) : (
          <>
            {/* Section 1: AI 研报解读授权 */}
            <section
              className="rsi-admin-section"
              aria-label="AI 研报解读授权"
              data-rsi-admin-extraction=""
            >
              <div className="rsi-admin-section-head">
                <h3 className="rsi-admin-section-title">
                  <ShellIcon name="spark" className="ui-icon rsi-admin-section-icon" />
                  <span>AI 研报解读授权</span>
                </h3>
                <Badge tone={activeGrants.length > 0 ? 'success' : 'neutral'}>
                  {activeGrants.length > 0 ? `生效中 ${activeGrants.length}` : '未授权'}
                </Badge>
              </div>
              <p className="rsi-admin-section-sub">
                仅允许服务端白名单内的本地 Harness 接收方，以 0600 原子写入方式保存非秘密授权元数据。
              </p>

              <div className="rsi-admin-preset-bar" data-rsi-admin-agy-preset="">
                <div className="rsi-admin-preset-copy">
                  <span className="rsi-admin-preset-name">快捷预设 · AGY Neon（builtin-agy）</span>
                  <span
                    className="rsi-admin-preset-meta rsi-admin-ellipsis"
                    data-tooltip={`接收方 ${AGY_NEON_PRESET.recipient} · 模型 ${AGY_NEON_PRESET.model} · 账号 ${data?.admin_owner || '--'}`}
                  >
                    模型 {AGY_NEON_PRESET.model} · 当前账号 {data?.admin_owner || '--'}
                  </span>
                </div>
                <div className="rsi-admin-preset-controls">
                  <Field
                    label="额度上限（分）"
                    error={limitError || undefined}
                    className="rsi-admin-limit-field"
                  >
                    {(attrs) => (
                      <input
                        {...attrs}
                        type="number"
                        className="rwb-input rsi-admin-limit-input"
                        min={AGY_NEON_PRESET.minLimitCents}
                        max={AGY_NEON_PRESET.maxLimitCents}
                        step={1}
                        value={limitInput}
                        disabled={Boolean(busyKey)}
                        data-rsi-admin-limit-input=""
                        onChange={(event) => {
                          setLimitInput(event.currentTarget.value);
                          if (limitError) setLimitError('');
                        }}
                      />
                    )}
                  </Field>
                  <Button
                    size="sm"
                    variant="primary"
                    pending={busyKey === 'grant-agy'}
                    disabled={Boolean(busyKey)}
                    data-rsi-admin-grant-agy=""
                    onClick={() => void handleGrantAgyNeon()}
                  >
                    授权 AGY Neon（builtin-agy）
                  </Button>
                </div>
              </div>

              <div className="rsi-admin-list" data-rsi-admin-grant-list="">
                <p className="rsi-admin-list-label">生效中的提取授权</p>
                {activeGrants.length === 0 ? (
                  <p className="rsi-admin-empty">
                    当前暂无生效的 AI 研报解读授权，点击上方预设即可为当前账号一键开通。
                  </p>
                ) : (
                  activeGrants.map((grant) => {
                    const label = formatGrantRecipientLabel(grant.recipient);
                    const limitText =
                      typeof grant.limit_cents === 'number'
                        ? `上限 ${grant.limit_cents} 分`
                        : grant.free
                          ? '免费额度'
                          : '--';
                    const tooltipText = `${label} · ${grant.model} · ${grant.owner} · ${grant.source_id}`;
                    return (
                      <div
                        className="rsi-admin-row"
                        key={grant.id}
                        data-rsi-admin-grant-row={grant.id}
                      >
                        <div className="rsi-admin-row-copy">
                          <div className="rsi-admin-row-title-line">
                            <span
                              className="rsi-admin-row-title rsi-admin-ellipsis"
                              data-tooltip={tooltipText}
                            >
                              {label}
                            </span>
                            <Badge tone="success">已生效</Badge>
                          </div>
                          <div className="rsi-admin-row-meta">
                            <span
                              className="rsi-admin-mono rsi-admin-ellipsis"
                              data-tooltip={grant.model}
                            >
                              {grant.model}
                            </span>
                            <span>账号 {grant.owner}</span>
                            <span className="rsi-admin-num">{limitText}</span>
                            <span className="rsi-admin-num">
                              到期 {formatDateShort(grant.expires_at)}
                            </span>
                          </div>
                        </div>
                        <div className="rsi-admin-row-actions">
                          <Button
                            size="sm"
                            variant="danger"
                            pending={busyKey === `revoke-grant:${grant.id}`}
                            disabled={Boolean(busyKey)}
                            data-rsi-admin-revoke-grant={grant.id}
                            onClick={() => void handleRevokeGrant(grant)}
                          >
                            撤权
                          </Button>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </section>

            {/* Section 2: 月度数据源绑定 */}
            <section
              className="rsi-admin-section"
              aria-label="月度数据源绑定"
              data-rsi-admin-bindings=""
            >
              <div className="rsi-admin-section-head">
                <h3 className="rsi-admin-section-title">
                  <ShellIcon name="database" className="ui-icon rsi-admin-section-icon" />
                  <span>月度数据源绑定</span>
                </h3>
                <Badge tone={activeBindings.length > 0 ? 'success' : 'neutral'}>
                  {activeBindings.length > 0 ? `已绑定 ${activeBindings.length}` : '未绑定'}
                </Badge>
              </div>
              <p className="rsi-admin-section-sub">
                严格校验本地 SQLite 月度数据仓中实际存在的市场与字段，绝不伪造未入库的数据绑定。
              </p>

              <div className="rsi-admin-list" data-rsi-admin-store-markets="">
                <p className="rsi-admin-list-label">本地月度数据仓已入库市场</p>
                {marketSummaries.length === 0 ? (
                  <p className="rsi-admin-empty">
                    本地月度数据仓尚未检测到已入库市场数据，请先通过官方入库脚本写入后再绑定。
                  </p>
                ) : (
                  marketSummaries.map((item) => {
                    const alreadyBound = boundMarketsForAdmin.has(item.market);
                    const fieldsTooltip = `${item.market}（${item.rangeLabel}）：${item.fields.join(', ')}`;
                    return (
                      <div
                        className="rsi-admin-row"
                        key={item.market}
                        data-rsi-admin-market-row={item.market}
                      >
                        <div className="rsi-admin-row-copy">
                          <div className="rsi-admin-row-title-line">
                            <span
                              className="rsi-admin-row-title rsi-admin-num rsi-admin-ellipsis"
                              data-tooltip={fieldsTooltip}
                            >
                              {item.summaryLine}
                            </span>
                            {item.isCurrentMarket ? (
                              <Badge tone="neutral">当前市场</Badge>
                            ) : null}
                            {alreadyBound ? <Badge tone="success">已绑定</Badge> : null}
                          </div>
                          <div className="rsi-admin-row-meta">
                            <span className="rsi-admin-num">区间 {item.rangeLabel}</span>
                            {item.primarySourceId ? (
                              <span className="rsi-admin-mono">{item.primarySourceId}</span>
                            ) : null}
                            <span
                              className="rsi-admin-ellipsis"
                              data-tooltip={item.fields.join(', ')}
                            >
                              字段 {item.fields.join('、') || '--'}
                            </span>
                          </div>
                        </div>
                        <div className="rsi-admin-row-actions">
                          <Button
                            size="sm"
                            variant={alreadyBound ? 'secondary' : 'primary'}
                            pending={busyKey === `bind:${item.market}`}
                            disabled={Boolean(busyKey)}
                            data-rsi-admin-bind-market={item.market}
                            onClick={() => void handleBindMarket(item)}
                          >
                            绑定到当前账号
                          </Button>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>

              <div className="rsi-admin-list" data-rsi-admin-binding-list="">
                <p className="rsi-admin-list-label">生效中的账号绑定</p>
                {activeBindings.length === 0 ? (
                  <p className="rsi-admin-empty">当前暂无生效的月度数据源绑定。</p>
                ) : (
                  activeBindings.map((binding) => {
                    const modeLabel =
                      PROVENANCE_LABELS[binding.provenance_mode] || binding.provenance_mode || '--';
                    const bindingTooltip = `${binding.market} · ${binding.owner} · ${binding.source_id} · ${binding.fields.join(', ')}`;
                    return (
                      <div
                        className="rsi-admin-row"
                        key={binding.id}
                        data-rsi-admin-binding-row={binding.id}
                      >
                        <div className="rsi-admin-row-copy">
                          <div className="rsi-admin-row-title-line">
                            <span
                              className="rsi-admin-row-title rsi-admin-ellipsis"
                              data-tooltip={bindingTooltip}
                            >
                              {binding.market}
                            </span>
                            <Badge tone="success">已绑定</Badge>
                            <Badge tone="neutral">{modeLabel}</Badge>
                          </div>
                          <div className="rsi-admin-row-meta">
                            <span>账号 {binding.owner}</span>
                            <span className="rsi-admin-num">{binding.field_count} 项字段</span>
                            <span className="rsi-admin-mono">{binding.source_id}</span>
                          </div>
                        </div>
                        <div className="rsi-admin-row-actions">
                          <Button
                            size="sm"
                            variant="danger"
                            pending={busyKey === `unbind:${binding.id}`}
                            disabled={Boolean(busyKey)}
                            data-rsi-admin-revoke-binding={binding.id}
                            onClick={() => void handleRevokeBinding(binding)}
                          >
                            解绑
                          </Button>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </section>
          </>
        )}
      </div>
    </GlassModal>
  );
}
