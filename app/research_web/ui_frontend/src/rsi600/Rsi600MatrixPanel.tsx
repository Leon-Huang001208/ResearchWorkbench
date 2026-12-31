import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { Button, RefreshButton, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import '../styles/rsi600-matrix.css';

export type MatrixQuestionStatus = 'implemented_verified' | 'boundary_guarded' | 'missing_module';
export type MatrixStatusFilter = 'all' | MatrixQuestionStatus;

export interface MatrixDbProbe {
  db_filename: string;
  exists: boolean;
  readable: boolean;
  owner_row_count: number;
  owner_scoped_tables: number;
  unscoped_tables_skipped: number;
  error: string | null;
}

export interface MatrixPillarBreakdown {
  pillar_id: string;
  order: number;
  title: string;
  summary: string;
  backend_module: string;
  api_prefix: string;
  ui_view: string;
  sqlite_dbs: string[];
  module_present: boolean;
  status: 'implemented_verified' | 'missing_module';
  question_count: number;
  implemented_verified_count: number;
  boundary_guarded_count: number;
  missing_module_count: number;
  dbs_expected: number;
  dbs_present: number;
  owner_record_count: number;
  db_probes: MatrixDbProbe[];
}

export interface MatrixBoundaryDisclosure {
  id: string;
  category: string;
  title: string;
  question_ids: string[];
  summary: string;
  status: string;
}

export interface MatrixAuditResponse {
  generated_at: string;
  owner: string;
  total_questions: number;
  parsed_from_doc: boolean;
  source_mode: 'markdown_doc' | 'embedded_fallback' | string;
  doc_path: string | null;
  pillars_total: number;
  pillars_implemented: number;
  pillars_missing: number;
  status_counts: {
    implemented_verified: number;
    boundary_guarded: number;
    missing_module: number;
  };
  owner_total_records: number;
  workdisk_mounted: boolean;
  pillar_breakdown: MatrixPillarBreakdown[];
  honest_boundaries: MatrixBoundaryDisclosure[];
}

export interface MatrixQuestionItem {
  qid: string;
  number: number;
  topic: string;
  choice: string;
  requirement: string;
  pillar_id: string;
  pillar_title: string;
  backend_module: string;
  api_prefix: string;
  ui_view: string;
  boundary_note: string | null;
  boundary_category: string | null;
  status: MatrixQuestionStatus;
  module_present: boolean;
}

export interface MatrixQuestionsResponse {
  total_questions: number;
  filtered_total: number;
  limit: number;
  offset: number;
  parsed_from_doc: boolean;
  source_mode: string;
  items: MatrixQuestionItem[];
}

export interface Rsi600MatrixPanelProps {
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
}

export const RSI_MATRIX_AUDIT_ENDPOINT = '/api/research/rsi-matrix/audit';
export const RSI_MATRIX_QUESTIONS_ENDPOINT = '/api/research/rsi-matrix/questions';

const PAGE_SIZE_OPTIONS: ReadonlyArray<number> = [25, 50, 100];

const STATUS_TABS: ReadonlyArray<{ id: MatrixStatusFilter; label: string }> = [
  { id: 'all', label: '全部决定' },
  { id: 'implemented_verified', label: '已贯通' },
  { id: 'boundary_guarded', label: '边界护栏' },
  { id: 'missing_module', label: '缺模块' },
];

async function defaultFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: 'same-origin',
    headers: {
      Accept: 'application/json',
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  const text = await res.text();
  let parsed: unknown = null;
  if (text.trim()) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }
  if (!res.ok) {
    const detail =
      parsed && typeof parsed === 'object' && 'detail' in parsed && typeof (parsed as { detail?: unknown }).detail === 'string'
        ? (parsed as { detail: string }).detail
        : `请求失败（HTTP ${res.status}）`;
    throw new Error(detail);
  }
  return parsed as T;
}

function statusLabel(status: MatrixQuestionStatus): string {
  if (status === 'implemented_verified') return '已贯通';
  if (status === 'boundary_guarded') return '边界护栏';
  return '缺模块';
}

function formatRatio(part: number, total: number): string {
  if (!total || total <= 0) return '—';
  return `${((part / total) * 100).toFixed(1)}%`;
}

function formatTimestamp(iso: string | undefined): string {
  if (!iso) return '—';
  return iso.replace('T', ' ').replace(/\+00:00$|Z$/, ' UTC');
}

export function Rsi600MatrixPanel({ fetchJson }: Rsi600MatrixPanelProps = {}) {
  const fetcher = fetchJson ?? defaultFetchJson;

  const [audit, setAudit] = useState<MatrixAuditResponse | null>(null);
  const [questions, setQuestions] = useState<MatrixQuestionsResponse | null>(null);
  const [auditLoading, setAuditLoading] = useState<boolean>(true);
  const [questionsLoading, setQuestionsLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [selectedPillar, setSelectedPillar] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<MatrixStatusFilter>('all');
  const [searchInput, setSearchInput] = useState<string>('');
  const [appliedQuery, setAppliedQuery] = useState<string>('');
  const [limit, setLimit] = useState<number>(50);
  const [offset, setOffset] = useState<number>(0);

  const debounceRef = useRef<number | null>(null);

  useEffect(() => {
    if (debounceRef.current !== null) {
      window.clearTimeout(debounceRef.current);
    }
    debounceRef.current = window.setTimeout(() => {
      setAppliedQuery(searchInput.trim());
      setOffset(0);
    }, 180);
    return () => {
      if (debounceRef.current !== null) {
        window.clearTimeout(debounceRef.current);
      }
    };
  }, [searchInput]);

  const loadAudit = useCallback(async () => {
    setAuditLoading(true);
    try {
      const data = await fetcher<MatrixAuditResponse>(RSI_MATRIX_AUDIT_ENDPOINT);
      setAudit(data);
      setError(null);
    } catch (err) {
      const msg = err instanceof Error ? err.message : '加载 600 项运行时自检失败';
      setError(msg);
    } finally {
      setAuditLoading(false);
    }
  }, [fetcher]);

  const loadQuestions = useCallback(async () => {
    setQuestionsLoading(true);
    try {
      const params = new URLSearchParams();
      if (selectedPillar) params.set('pillar', selectedPillar);
      if (statusFilter !== 'all') params.set('status', statusFilter);
      if (appliedQuery) params.set('q', appliedQuery);
      params.set('limit', String(limit));
      params.set('offset', String(offset));
      const data = await fetcher<MatrixQuestionsResponse>(
        `${RSI_MATRIX_QUESTIONS_ENDPOINT}?${params.toString()}`,
      );
      setQuestions(data);
      setError(null);
    } catch (err) {
      const msg = err instanceof Error ? err.message : '加载 Q1–Q600 追溯台账失败';
      setError(msg);
    } finally {
      setQuestionsLoading(false);
    }
  }, [fetcher, selectedPillar, statusFilter, appliedQuery, limit, offset]);

  useEffect(() => {
    void loadAudit();
  }, [loadAudit]);

  useEffect(() => {
    void loadQuestions();
  }, [loadQuestions]);

  const handleRefreshAll = useCallback(() => {
    void loadAudit();
    void loadQuestions();
  }, [loadAudit, loadQuestions]);

  const handleTogglePillar = useCallback((pillarId: string) => {
    setSelectedPillar(prev => (prev === pillarId ? '' : pillarId));
    setOffset(0);
  }, []);

  const handlePillarRowKeyDown = useCallback(
    (event: KeyboardEvent<HTMLTableRowElement>, pillarId: string) => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        handleTogglePillar(pillarId);
      }
    },
    [handleTogglePillar],
  );

  const handleResetFilters = useCallback(() => {
    setSelectedPillar('');
    setStatusFilter('all');
    setSearchInput('');
    setAppliedQuery('');
    setOffset(0);
  }, []);

  const activePillarTitle = useMemo(() => {
    if (!selectedPillar || !audit) return '';
    return audit.pillar_breakdown.find(p => p.pillar_id === selectedPillar)?.title ?? selectedPillar;
  }, [audit, selectedPillar]);

  const hasFilters = Boolean(selectedPillar || statusFilter !== 'all' || appliedQuery);
  const filteredTotal = questions?.filtered_total ?? 0;
  const pageItems = questions?.items ?? [];
  const rangeStart = filteredTotal === 0 ? 0 : offset + 1;
  const rangeEnd = filteredTotal === 0 ? 0 : Math.min(offset + pageItems.length, filteredTotal);
  const canPrev = offset > 0;
  const canNext = offset + limit < filteredTotal;
  const refreshing = auditLoading || questionsLoading;

  if (auditLoading && !audit && !error) {
    return (
      <section className="rsi600-mx-panel" aria-label="600 项产品决定实时追溯矩阵">
        <StateView variant="loading" layout="table" title="正在执行 600 项决定实时运行时探测…" />
      </section>
    );
  }

  return (
    <section className="rsi600-mx-panel" aria-label="600 项产品决定实时追溯矩阵" data-rsi600-matrix="">
      {/* Quiet Editorial Header */}
      <header className="rsi600-mx-header">
        <div className="rsi600-mx-title-group">
          <h2 className="rsi600-mx-title">600 项产品决定实时追溯矩阵</h2>
          <p className="rsi600-mx-subtitle">
            {audit ? (
              <>
                <span>
                  来源：{audit.parsed_from_doc ? audit.doc_path ?? 'docs/plans/2026-12-28-rwb-rsi.md' : '内置精简目录回退（未检出计划文档）'}
                </span>
                <span aria-hidden="true"> · </span>
                <span>只读探测时间：{formatTimestamp(audit.generated_at)}</span>
                <span aria-hidden="true"> · </span>
                <span>WorkDisk：{audit.workdisk_mounted ? '已挂载' : '未挂载'}</span>
              </>
            ) : (
              '实时核验 Q1–Q600 八大支柱模块实装状态、当前账号数据记录与明确运行边界'
            )}
          </p>
        </div>
        <div className="rsi600-mx-actions">
          <RefreshButton
            label="重新探测"
            loadingLabel="探测中…"
            loading={refreshing}
            onClick={handleRefreshAll}
          />
        </div>
      </header>

      {error ? (
        <StatusBanner
          tone="danger"
          title="实时探测异常"
          actions={
            <Button variant="ghost" size="sm" onClick={handleRefreshAll}>
              重试
            </Button>
          }
        >
          {error}
        </StatusBanner>
      ) : null}

      {/* 4-KPI Borderless Strip (tabular-nums, zero vertical rules) */}
      {audit ? (
        <div className="rsi600-mx-kpi-strip" role="region" aria-label="600 项决定总览指标">
          <div className="rsi600-mx-kpi">
            <span className="rsi600-mx-kpi-label">决定总数</span>
            <span className="rsi600-mx-kpi-value">{audit.total_questions}</span>
            <span className="rsi600-mx-kpi-sub">
              {audit.parsed_from_doc ? '实时解析 Q1–Q600 原文' : '内置回退目录 600 项'}
            </span>
          </div>
          <div className="rsi600-mx-kpi">
            <span className="rsi600-mx-kpi-label">已实装板块</span>
            <span className="rsi600-mx-kpi-value">
              {audit.pillars_implemented}
              <span className="rsi600-mx-kpi-unit">/ {audit.pillars_total}</span>
            </span>
            <span className="rsi600-mx-kpi-sub">
              {audit.pillars_missing === 0
                ? '全部 8 支柱模块均可探测'
                : `尚有 ${audit.pillars_missing} 个板块待接入`}
            </span>
          </div>
          <div className="rsi600-mx-kpi">
            <span className="rsi600-mx-kpi-label">已贯通决定</span>
            <span className="rsi600-mx-kpi-value">{audit.status_counts.implemented_verified}</span>
            <span className="rsi600-mx-kpi-sub">
              占全部决定 {formatRatio(audit.status_counts.implemented_verified, audit.total_questions)}
            </span>
          </div>
          <div className="rsi600-mx-kpi">
            <span className="rsi600-mx-kpi-label">边界护栏项</span>
            <span className="rsi600-mx-kpi-value">{audit.status_counts.boundary_guarded}</span>
            <span className="rsi600-mx-kpi-sub">
              {audit.status_counts.missing_module > 0
                ? `另有 ${audit.status_counts.missing_module} 项缺模块`
                : `当前账号库记录 ${audit.owner_total_records} 条`}
            </span>
          </div>
        </div>
      ) : null}

      {/* 8-Pillar Overview Table */}
      {audit ? (
        <section className="rsi600-mx-section" aria-label="八大支柱实装概览">
          <div className="rsi600-mx-section-head">
            <div className="rsi600-mx-section-title-row">
              <h3 className="rsi600-mx-section-title">八大支柱模块实装与租户库探测</h3>
              <span className="rsi600-mx-section-hint">点击任意支柱行可筛选下方 Q1–Q600 台账</span>
            </div>
            {selectedPillar ? (
              <Button variant="ghost" size="sm" onClick={() => handleTogglePillar(selectedPillar)}>
                取消支柱筛选（{activePillarTitle}）
              </Button>
            ) : null}
          </div>

          <div className="market-table-scroll rsi600-mx-table-scroll">
            <table className="rsi600-mx-table" data-rsi600-pillars-table="">
              <thead>
                <tr>
                  <th scope="col">支柱板块</th>
                  <th scope="col">后端模块与 API 前缀</th>
                  <th scope="col">前端工作区</th>
                  <th scope="col" className="is-num">
                    决定数
                  </th>
                  <th scope="col" className="is-num">
                    账号记录
                  </th>
                  <th scope="col" className="is-status">
                    实时状态
                  </th>
                </tr>
              </thead>
              <tbody>
                {audit.pillar_breakdown.map(pillar => {
                  const isSelected = selectedPillar === pillar.pillar_id;
                  return (
                    <tr
                      key={pillar.pillar_id}
                      className="rsi600-mx-pillar-row"
                      data-selected={isSelected ? 'true' : undefined}
                      data-pillar-id={pillar.pillar_id}
                      tabIndex={0}
                      aria-selected={isSelected}
                      onClick={() => handleTogglePillar(pillar.pillar_id)}
                      onKeyDown={event => handlePillarRowKeyDown(event, pillar.pillar_id)}
                    >
                      <td>
                        <div className="rsi600-mx-pillar-name">
                          <span className="rsi600-mx-pillar-order">P{pillar.order}</span>
                          <span>{pillar.title}</span>
                        </div>
                        <div className="rsi600-mx-cell-sub" data-tooltip={pillar.summary}>
                          {pillar.summary}
                        </div>
                      </td>
                      <td>
                        <div className="rsi600-mx-code">{pillar.api_prefix}</div>
                        <div className="rsi600-mx-cell-sub rsi600-mx-mono">{pillar.backend_module}</div>
                      </td>
                      <td>
                        <span className="rsi600-mx-mono">{pillar.ui_view}</span>
                        <div className="rsi600-mx-cell-sub">
                          SQLite {pillar.dbs_present}/{pillar.dbs_expected} 就绪
                        </div>
                      </td>
                      <td className="is-num">
                        <span className="rsi600-mx-num">{pillar.question_count}</span>
                        {pillar.boundary_guarded_count > 0 ? (
                          <div className="rsi600-mx-cell-sub">
                            护栏 {pillar.boundary_guarded_count}
                          </div>
                        ) : null}
                      </td>
                      <td className="is-num">
                        <span className="rsi600-mx-num">{pillar.owner_record_count}</span>
                      </td>
                      <td className="is-status">
                        <span
                          className="rsi600-mx-status-text"
                          data-tone={pillar.module_present ? 'success' : 'warning'}
                        >
                          {pillar.module_present ? '已实装' : '缺模块'}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {/* Searchable, Paginated Q1-Q600 Ledger */}
      <section className="rsi600-mx-section" aria-label="Q1 至 Q600 决定明细台账">
        <div className="rsi600-mx-ledger-bar">
          <div className="rsi600-mx-tabs" role="tablist" aria-label="按实时状态筛选">
            {STATUS_TABS.map(tab => {
              const active = statusFilter === tab.id;
              const count =
                tab.id === 'all'
                  ? audit?.total_questions
                  : audit?.status_counts[tab.id];
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  className="rsi600-mx-tab"
                  aria-selected={active}
                  onClick={() => {
                    setStatusFilter(tab.id);
                    setOffset(0);
                  }}
                >
                  <span>{tab.label}</span>
                  {typeof count === 'number' ? (
                    <span className="rsi600-mx-tab-count">{count}</span>
                  ) : null}
                </button>
              );
            })}
          </div>

          <div className="rsi600-mx-search-controls">
            <div className="rsi600-mx-search-wrap">
              <span className="rsi600-mx-search-icon" aria-hidden="true">
                <ShellIcon name="search" className="rsi600-mx-search-svg" />
              </span>
              <input
                type="search"
                className="rsi600-mx-search-input"
                value={searchInput}
                onChange={event => setSearchInput(event.target.value)}
                placeholder="筛选 Q1–Q600 编号、主题、需求含义或模块…"
                aria-label="筛选 600 项决定"
                data-rsi600-search=""
              />
            </div>
            {hasFilters ? (
              <Button variant="ghost" size="sm" onClick={handleResetFilters}>
                重置
              </Button>
            ) : null}
          </div>
        </div>

        {questionsLoading && !questions ? (
          <StateView variant="loading" layout="table" title="正在加载 Q1–Q600 台账…" />
        ) : pageItems.length === 0 ? (
          <StateView
            variant="empty"
            title="未找到匹配的决定条目"
            action={
              hasFilters ? (
                <Button variant="secondary" size="sm" onClick={handleResetFilters}>
                  重置筛选
                </Button>
              ) : undefined
            }
          >
            请调整关键词、状态页签或点击上方支柱行切换筛选范围。
          </StateView>
        ) : (
          <>
            <div className="market-table-scroll rsi600-mx-table-scroll">
              <table className="rsi600-mx-table" data-rsi600-ledger-table="">
                <thead>
                  <tr>
                    <th scope="col" className="rsi600-mx-col-qid">
                      编号
                    </th>
                    <th scope="col" className="rsi600-mx-col-topic">
                      主题
                    </th>
                    <th scope="col" className="rsi600-mx-col-choice">
                      选择
                    </th>
                    <th scope="col">需求含义</th>
                    <th scope="col" className="rsi600-mx-col-module">
                      对应模块
                    </th>
                    <th scope="col" className="is-status">
                      实时状态
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {pageItems.map(item => (
                    <tr key={item.qid} data-qid={item.qid}>
                      <td className="rsi600-mx-col-qid">
                        <span className="rsi600-mx-qid">{item.qid}</span>
                      </td>
                      <td className="rsi600-mx-col-topic">
                        <span className="rsi600-mx-topic" data-tooltip={item.topic}>
                          {item.topic}
                        </span>
                      </td>
                      <td className="rsi600-mx-col-choice">
                        <span className="rsi600-mx-choice">{item.choice}</span>
                      </td>
                      <td>
                        <div className="rsi600-mx-requirement" data-tooltip={item.requirement}>
                          {item.requirement}
                        </div>
                        {item.boundary_note ? (
                          <div className="rsi600-mx-boundary-inline">{item.boundary_note}</div>
                        ) : null}
                      </td>
                      <td className="rsi600-mx-col-module">
                        <div className="rsi600-mx-module-title">{item.pillar_title}</div>
                        <div className="rsi600-mx-cell-sub rsi600-mx-mono">
                          {item.api_prefix} · {item.ui_view}
                        </div>
                      </td>
                      <td className="is-status">
                        <span
                          className="rsi600-mx-status-text"
                          data-tone={
                            item.status === 'implemented_verified'
                              ? 'success'
                              : item.status === 'boundary_guarded'
                                ? 'warning'
                                : 'danger'
                          }
                        >
                          {statusLabel(item.status)}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Quiet Pagination Footer */}
            <div className="rsi600-mx-pagination" role="navigation" aria-label="台账分页">
              <div className="rsi600-mx-page-info">
                <span className="rsi600-mx-num">
                  第 {rangeStart}–{rangeEnd} 项 / 共 {filteredTotal} 项
                </span>
                {selectedPillar ? (
                  <span className="rsi600-mx-page-scope"> · 当前支柱：{activePillarTitle}</span>
                ) : null}
              </div>

              <div className="rsi600-mx-page-controls">
                <div className="rsi600-mx-page-sizes" role="group" aria-label="每页条数">
                  <span className="rsi600-mx-page-size-label">每页</span>
                  {PAGE_SIZE_OPTIONS.map(size => (
                    <button
                      key={size}
                      type="button"
                      className="rsi600-mx-size-btn"
                      aria-pressed={limit === size}
                      onClick={() => {
                        setLimit(size);
                        setOffset(0);
                      }}
                    >
                      {size}
                    </button>
                  ))}
                </div>
                <div className="rsi600-mx-page-nav">
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={!canPrev || questionsLoading}
                    onClick={() => setOffset(prev => Math.max(0, prev - limit))}
                  >
                    上一页
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={!canNext || questionsLoading}
                    onClick={() => setOffset(prev => prev + limit)}
                  >
                    下一页
                  </Button>
                </div>
              </div>
            </div>
          </>
        )}
      </section>

      {/* Honest Boundary Disclosure Block */}
      {audit && audit.honest_boundaries.length > 0 ? (
        <section
          className="rsi600-mx-boundaries"
          aria-label="诚实运行边界与非自动化范围声明"
          data-rsi600-boundaries=""
        >
          <div className="rsi600-mx-section-head">
            <div className="rsi600-mx-section-title-row">
              <h3 className="rsi600-mx-section-title">诚实运行边界与非自动化范围声明</h3>
              <span className="rsi600-mx-section-hint">
                以下边界在运行时硬性生效，绝不宣称为自动实盘或已完成多月真实运行
              </span>
            </div>
          </div>

          <ul className="rsi600-mx-boundary-list">
            {audit.honest_boundaries.map(item => (
              <li key={item.id} className="rsi600-mx-boundary-item">
                <div className="rsi600-mx-boundary-head">
                  <span className="rsi600-mx-boundary-title">{item.title}</span>
                  <span className="rsi600-mx-boundary-qids">
                    {item.question_ids.join(' · ')}
                  </span>
                </div>
                <p className="rsi600-mx-boundary-summary">{item.summary}</p>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </section>
  );
}

export default Rsi600MatrixPanel;
