import { useCallback, useEffect, useState } from 'react';
import {
  Badge,
  Button,
  StatusBanner,
  Tabs,
  TightSelect,
  ToggleSwitch,
  notifyToast,
} from './components';
import {
  reportRequest,
  type ReportLibrarySearchResponse,
  type ReportViewpointRecord,
  type ViewpointScorecard,
  type ViewpointTraceResponse,
  type WorkflowKnowledgePolicyResponse,
} from './report-editor-api';

function apiBase(): string {
  const path = window.location.pathname || '';
  const idx = path.indexOf('/reports');
  return (idx > 0 ? path.slice(0, idx) : '') + '/api/research';
}

export function WorkflowKnowledgePolicySection({ workflowId }: { workflowId: string }) {
  const [data, setData] = useState<WorkflowKnowledgePolicyResponse | null>(null);
  const [autoIngest, setAutoIngest] = useState(true);
  const [includeDrafts, setIncludeDrafts] = useState(false);
  const [includeWorkbook, setIncludeWorkbook] = useState(false);
  const [includeAnnotations, setIncludeAnnotations] = useState(false);
  const [symbolsText, setSymbolsText] = useState('');
  const [sector, setSector] = useState('');
  const [tagsText, setTagsText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    if (!workflowId) return;
    setError('');
    try {
      const resp = await reportRequest<WorkflowKnowledgePolicyResponse>(
        `${apiBase()}/report-workflows/${encodeURIComponent(workflowId)}/knowledge-policy`,
      );
      setData(resp);
      setAutoIngest(resp.policy.auto_ingest_on_finalize);
      setIncludeDrafts(resp.policy.include_drafts);
      setIncludeWorkbook(resp.policy.include_workbook);
      setIncludeAnnotations(resp.policy.include_annotations);
      setSymbolsText(resp.policy.default_symbols.join(', '));
      setSector(resp.policy.default_sector);
      setTagsText(resp.policy.default_tags.join(', '));
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载知识库入库策略失败');
    }
  }, [workflowId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function save() {
    setBusy(true);
    setError('');
    try {
      const resp = await reportRequest<WorkflowKnowledgePolicyResponse>(
        `${apiBase()}/report-workflows/${encodeURIComponent(workflowId)}/knowledge-policy`,
        {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            auto_ingest_on_finalize: autoIngest,
            ingest_scopes: data?.policy.ingest_scopes || [
              'formal_report',
              'sections',
              'charts_data',
              'viewpoints',
              'methods',
            ],
            include_drafts: includeDrafts,
            include_annotations: includeAnnotations,
            include_workbook: includeWorkbook,
            extraction_rules: data?.policy.extraction_rules || [],
            default_symbols: symbolsText
              .split(/[,，\s]+/)
              .map((s) => s.trim())
              .filter(Boolean),
            default_sector: sector.trim(),
            default_tags: tagsText
              .split(/[,，\s]+/)
              .map((s) => s.trim())
              .filter(Boolean),
          }),
        },
      );
      setData(resp);
      notifyToast('知识库入库与观点提取策略已保存', { tone: 'success' });
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存入库策略失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rwb-rep-subblock rwb-stack-sm" data-report-knowledge-policy="">
      <header className="rwb-rep-pane-head">
        <h3>知识库自动入库与观点提取范围</h3>
        <Button size="sm" variant="primary" pending={busy} onClick={() => void save()}>
          保存入库策略
        </Button>
      </header>
      {error ? <StatusBanner tone="danger">{error}</StatusBanner> : null}
      <div className="rwb-stack-xs">
        <div className="rwb-action-row">
          <ToggleSwitch
            label="定稿后自动增量入库"
            checked={autoIngest}
            onChange={(e) => setAutoIngest(e.target.checked)}
          />
          <ToggleSwitch
            label="允许收录草稿"
            checked={includeDrafts}
            onChange={(e) => setIncludeDrafts(e.target.checked)}
          />
          <ToggleSwitch
            label="同步收录底稿"
            checked={includeWorkbook}
            onChange={(e) => setIncludeWorkbook(e.target.checked)}
          />
          <ToggleSwitch
            label="同步收录内部批注"
            checked={includeAnnotations}
            onChange={(e) => setIncludeAnnotations(e.target.checked)}
          />
        </div>
        <div className="rwb-action-row">
          <input
            className="rwb-input"
            aria-label="默认关联标的"
            placeholder="默认标的（如 510300.SH, 宽基ETF）"
            value={symbolsText}
            onChange={(e) => setSymbolsText(e.target.value)}
          />
          <input
            className="rwb-input"
            aria-label="默认行业主题"
            placeholder="行业/主题（如 ETF资金流向）"
            value={sector}
            onChange={(e) => setSector(e.target.value)}
          />
          <input
            className="rwb-input"
            aria-label="默认标签"
            placeholder="标签（逗号分隔）"
            value={tagsText}
            onChange={(e) => setTagsText(e.target.value)}
          />
        </div>
      </div>
    </div>
  );
}

export function RunKnowledgeIngestSection({
  runId,
  activeFilename = '',
}: {
  runId: string;
  activeFilename?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [summary, setSummary] = useState('');
  const [viewpoints, setViewpoints] = useState<ReportViewpointRecord[]>([]);
  const [manualOverride, setManualOverride] = useState(true);

  async function runIngest() {
    setBusy(true);
    setError('');
    try {
      const resp = await reportRequest<{
        run_id: string;
        record: { sections_count: number; revision: string };
        viewpoints: ReportViewpointRecord[];
        incremental_update: boolean;
      }>(`${apiBase()}/report-runs/${encodeURIComponent(runId)}/knowledge-ingest`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          filename: activeFilename,
          manual_override: manualOverride,
        }),
      });
      setViewpoints(resp.viewpoints);
      setSummary(
        `${resp.incremental_update ? '增量更新' : '首次入库'}完成 · 章节段落 ${resp.record.sections_count} 条 · 提取观点 ${resp.viewpoints.length} 条 · 版本 ${resp.record.revision.slice(0, 12)}`,
      );
      notifyToast('报告结构化内容与研究观点已入库', { tone: 'success' });
    } catch (err) {
      setError(err instanceof Error ? err.message : '入库与观点提取失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="rwb-rep-subblock rwb-stack-sm" data-report-knowledge-ingest="">
      <header className="rwb-rep-pane-head">
        <h3>知识库增量入库与观点提取</h3>
        <div className="rwb-action-row">
          <label className="rwb-muted-sm">
            <input
              type="checkbox"
              checked={manualOverride}
              onChange={(e) => setManualOverride(e.target.checked)}
            />{' '}
            允许手动提取未定稿
          </label>
          <Button size="sm" variant="primary" pending={busy} onClick={() => void runIngest()}>
            提取并增量入库
          </Button>
        </div>
      </header>
      {error ? <StatusBanner tone="danger">{error}</StatusBanner> : null}
      {summary ? <StatusBanner tone="success">{summary}</StatusBanner> : null}
      {viewpoints.length ? (
        <div className="rwb-stack-xs">
          {viewpoints.map((vp) => (
            <div key={vp.id} className="rwb-list-row rwb-report-hairline-row">
              <div className="rwb-stack-xs">
                <strong>
                  {vp.quote}{' '}
                  <Badge tone={vp.classification === 'quantifiable' ? 'info' : 'neutral'}>
                    {vp.classification === 'quantifiable' ? '可量化验证' : '定性待确认'}
                  </Badge>
                </strong>
                <span className="rwb-muted-sm">
                  标的：{vp.symbols.join('、') || '—'} · 时间窗：{vp.time_window || '待补充'} · 基准：
                  {vp.benchmark || '待补充'}
                </span>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <p className="rwb-muted-sm">
          定稿或手动入库时自动提取章节、图表口径与可验证研究观点，并保留版本 SHA-256 与修订留痕。
        </p>
      )}
    </section>
  );
}

export function ReportLibraryInsightsSection({
  mode,
  projectNames,
}: {
  mode?: 'search' | 'viewpoints';
  projectNames?: Map<string, string>;
} = {}) {
  const [innerTab, setInnerTab] = useState<'search' | 'viewpoints'>(mode || 'search');
  const tab = mode || innerTab;
  const [query, setQuery] = useState('');
  const [space, setSpace] = useState('all');
  const [symbol, setSymbol] = useState('');
  const [sector, setSector] = useState('');
  const [principalId, setPrincipalId] = useState('');
  const [searchData, setSearchData] = useState<ReportLibrarySearchResponse | null>(null);

  const [traceQuery, setTraceQuery] = useState('');
  const [traceData, setTraceData] = useState<ViewpointTraceResponse | null>(null);
  const [viewpoints, setViewpoints] = useState<ReportViewpointRecord[]>([]);
  const [scorecard, setScorecard] = useState<ViewpointScorecard | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const runSearch = useCallback(async () => {
    setBusy(true);
    setError('');
    try {
      const params = new URLSearchParams();
      if (query.trim()) params.set('query', query.trim());
      if (space !== 'all') params.set('space', space);
      if (symbol.trim()) params.set('symbol', symbol.trim());
      if (sector.trim()) params.set('sector', sector.trim());
      if (principalId.trim()) params.set('principal_id', principalId.trim());
      const resp = await reportRequest<ReportLibrarySearchResponse>(
        `${apiBase()}/report-library/search?${params.toString()}`,
      );
      setSearchData(resp);
    } catch (err) {
      setError(err instanceof Error ? err.message : '检索报告库失败');
    } finally {
      setBusy(false);
    }
  }, [query, space, symbol, sector, principalId]);

  const loadViewpoints = useCallback(async () => {
    setBusy(true);
    setError('');
    try {
      const params = new URLSearchParams();
      if (symbol.trim()) params.set('symbol', symbol.trim());
      if (principalId.trim()) params.set('principal_id', principalId.trim());
      const resp = await reportRequest<{
        items: ReportViewpointRecord[];
        scorecard: ViewpointScorecard;
      }>(`${apiBase()}/report-viewpoints?${params.toString()}`);
      setViewpoints(resp.items);
      setScorecard(resp.scorecard);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载跨期观点列表失败');
    } finally {
      setBusy(false);
    }
  }, [symbol, principalId]);

  useEffect(() => {
    if (tab === 'search') {
      void runSearch();
    } else {
      void loadViewpoints();
    }
  }, [tab, runSearch, loadViewpoints]);

  async function handleTrace() {
    if (!traceQuery.trim()) return;
    setBusy(true);
    setError('');
    try {
      const params = new URLSearchParams({ query: traceQuery.trim() });
      if (symbol.trim()) params.set('symbol', symbol.trim());
      if (principalId.trim()) params.set('principal_id', principalId.trim());
      const resp = await reportRequest<ViewpointTraceResponse>(
        `${apiBase()}/report-viewpoints/trace?${params.toString()}`,
      );
      setTraceData(resp);
    } catch (err) {
      setError(err instanceof Error ? err.message : '观点溯源查询失败');
    } finally {
      setBusy(false);
    }
  }

  async function handleQuickVerify(vpId: string, outcome: 'matured_correct' | 'matured_incorrect') {
    setBusy(true);
    setError('');
    try {
      await reportRequest(`${apiBase()}/report-viewpoints/${encodeURIComponent(vpId)}/verify`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          outcome,
          attribution: outcome === 'matured_correct' ? 'correct_call' : 'judgment_error',
          review_note: outcome === 'matured_correct' ? '按原约定期限与基准核对一致' : '到期复盘未达预期基准',
        }),
      });
      notifyToast('观点到期验证与归因已记录', { tone: 'success' });
      await loadViewpoints();
    } catch (err) {
      setError(err instanceof Error ? err.message : '观点验证失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="rwb-rd-insights rwb-stack-sm" data-report-library-insights="">
      {!mode && (
        <header className="rwb-rd-bar">
          <Tabs
            label="报告库与观点视图"
            gliding
            value={tab}
            onChange={(v) => setInnerTab(v as 'search' | 'viewpoints')}
            items={[
              { value: 'search', label: '知识库多维检索' },
              { value: 'viewpoints', label: '跨期观点与溯源' },
            ]}
          />
        </header>
      )}
      {error ? <StatusBanner tone="danger">{error}</StatusBanner> : null}

      {tab === 'search' ? (
        <div className="rwb-stack-sm">
          <div className="rwb-rd-insights-filters">
            <input
              type="search"
              className="rwb-rd-search-input"
              aria-label="报告库关键词"
              placeholder="检索标题、正文或观点…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <TightSelect
              name="library_space"
              label="空间范围"
              value={space}
              options={[
                ['all', '全部空间'],
                ['personal', '个人空间'],
                ['team', '团队空间'],
                ['project', '项目空间'],
              ]}
              onChange={setSpace}
            />
            <input
              className="rwb-rd-search-input"
              aria-label="标的筛选"
              placeholder="标的（如 510300.SH）"
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
            />
            <input
              className="rwb-rd-search-input"
              aria-label="行业筛选"
              placeholder="行业 / 主题"
              value={sector}
              onChange={(e) => setSector(e.target.value)}
            />
            <input
              className="rwb-rd-search-input"
              aria-label="按主体权限过滤"
              placeholder="主体（可选）"
              value={principalId}
              onChange={(e) => setPrincipalId(e.target.value)}
            />
            <Button size="sm" variant="primary" pending={busy} onClick={() => void runSearch()}>
              检索
            </Button>
          </div>
          {searchData?.items.length ? (
            <div className="rwb-rd-list-wrap">
              {searchData.items.map((item) => (
                <div key={item.run_id} className="rwb-rd-kb-row">
                  <div className="rwb-rd-kb-main">
                    <strong className="rwb-rd-kb-title">
                      {projectNames?.get(item.workflow_id) || item.workflow_name}
                    </strong>
                    <span className="rwb-rd-cell-period">
                      {item.period || item.run_id.slice(0, 8)}
                    </span>
                    <Badge size="sm" tone={item.kb_ingested ? 'success' : 'neutral'}>
                      {item.kb_ingested ? `已入库 · ${item.viewpoint_count} 观点` : '未入库'}
                    </Badge>
                  </div>
                  <span className="rwb-muted-sm">
                    空间：{item.space_type} · 标的：{item.symbols.join('、') || '—'} · 文件：
                    {item.artifacts.join('、') || '—'}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="rwb-muted-sm">暂无符合筛选条件及当前权限范围的报告。</p>
          )}
        </div>
      ) : (
        <div className="rwb-stack-sm">
          {scorecard ? (
            <div className="rwb-action-row">
              <Badge tone="neutral">样本总计 {scorecard.sample_total}</Badge>
              <Badge tone="info">可量化 {scorecard.quantifiable_count}</Badge>
              <Badge tone="neutral">待确认定性 {scorecard.qualitative_pending_count}</Badge>
              <Badge tone="success">
                已到期 {scorecard.matured_count} · 胜率{' '}
                {scorecard.hit_rate !== null ? `${(scorecard.hit_rate * 100).toFixed(1)}%` : '--'}
              </Badge>
            </div>
          ) : null}
          <div className="rwb-action-row">
            <input
              className="rwb-input"
              aria-label="最早观点溯源关键词"
              placeholder="溯源历史观点（如 宽基 ETF 净流入放缓）"
              value={traceQuery}
              onChange={(e) => setTraceQuery(e.target.value)}
            />
            <Button size="sm" variant="primary" pending={busy} onClick={() => void handleTrace()}>
              溯源最早判断
            </Button>
          </div>
          {traceData?.earliest_match ? (
            <StatusBanner tone="info">
              最早可核实判断：{traceData.earliest_match.period} ·{' '}
              {traceData.earliest_match.author}（版本 {traceData.earliest_match.original_revision}
              ）｜「{traceData.earliest_match.quote}」｜验证结果：
              {traceData.earliest_match.verification
                ? `${traceData.earliest_match.verification.outcome}（${traceData.earliest_match.verification.attribution}）`
                : '待到期验证'}
              {traceData.earliest_match.correction_notes.length
                ? `｜后续更正 ${traceData.earliest_match.correction_notes.length} 条`
                : ''}
            </StatusBanner>
          ) : null}
          {viewpoints.length ? (
            <div className="rwb-stack-xs">
              {viewpoints.map((vp) => (
                <div key={vp.id} className="rwb-list-row rwb-report-hairline-row">
                  <div className="rwb-stack-xs">
                    <strong>
                      [{vp.period}] {vp.quote}{' '}
                      <Badge
                        tone={
                          vp.status === 'matured_correct'
                            ? 'success'
                            : vp.status === 'matured_incorrect'
                              ? 'danger'
                              : 'neutral'
                        }
                      >
                        {vp.status}
                      </Badge>
                    </strong>
                    <span className="rwb-muted-sm">
                      口径：{vp.time_window || '定性'} / {vp.benchmark || '待补基准'} · 证据：
                      {vp.evidence_ref.filename}（{vp.evidence_ref.locator}）
                      {vp.correction_notes.length
                        ? ` · 更正说明：${vp.correction_notes[vp.correction_notes.length - 1].note}`
                        : ''}
                    </span>
                  </div>
                  {vp.status === 'open' ? (
                    <div className="rwb-action-row">
                      <Button
                        size="sm"
                        disabled={busy}
                        onClick={() => void handleQuickVerify(vp.id, 'matured_correct')}
                      >
                        验证正确
                      </Button>
                      <Button
                        size="sm"
                        disabled={busy}
                        onClick={() => void handleQuickVerify(vp.id, 'matured_incorrect')}
                      >
                        复盘偏差
                      </Button>
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
          ) : (
            <p className="rwb-muted-sm">尚无已提取的跨期研究观点，可在期次详情或编辑器中点击入库提取。</p>
          )}
        </div>
      )}
    </section>
  );
}
