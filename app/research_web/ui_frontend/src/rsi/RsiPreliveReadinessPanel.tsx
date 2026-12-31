import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import '../styles/rsi-wave11-prelive.css';

export type PreliveGateStatus = 'pass' | 'observing' | 'blocked';
export type PreliveOverallStatus = 'ready_for_live_review' | 'observing' | 'blocked';
export type PreliveTone = 'success' | 'warning' | 'danger';

export interface PreliveGate {
  id: string;
  acceptance_id: string;
  title: string;
  status: PreliveGateStatus;
  summary: string;
  next_action: string;
  evidence_ids: string[];
}

export interface PreliveObservationProgress {
  run_id: string | null;
  status: string;
  elapsed_months: number;
  target_months: number;
  reconciled_count: number;
  reconciled_streak?: number;
  pending_count: number;
  unreconciled_gaps: number;
  next_rebalance_action: string;
}

export interface PreliveReadinessReport {
  overall_status: PreliveOverallStatus;
  passed_count: number;
  observing_count: number;
  blocked_count: number;
  total_gates: number;
  readiness_score_pct: number;
  observation_progress: PreliveObservationProgress;
  gates: PreliveGate[];
  blocking_reasons: string[];
}

export interface PreliveJsonPack {
  generated_at: string;
  draft_id: string;
  version: string;
  mode?: string;
  overall_status: PreliveOverallStatus;
  passed_count?: number;
  observing_count?: number;
  blocked_count?: number;
  total_gates?: number;
  readiness_score_pct?: number;
  blocking_reasons?: string[];
  gates: PreliveGate[];
  observation_progress: PreliveObservationProgress;
  freeze_snapshot: Record<string, unknown> | null;
  disclaimer: string;
}

export interface PreliveAuditPackResponse {
  report: PreliveReadinessReport;
  json_pack: PreliveJsonPack;
  markdown: string;
}

export interface RsiPreliveReadinessPanelProps {
  draftId: string;
  accountId?: string;
  minObservationMonths?: number;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
}

export const OBSERVATION_MONTH_OPTIONS = [3, 6, 12] as const;

export const OVERALL_STATUS_META: Record<PreliveOverallStatus, { label: string; tone: PreliveTone }> = {
  ready_for_live_review: { label: '可进入实盘前评审', tone: 'success' },
  observing: { label: '模拟观察中', tone: 'warning' },
  blocked: { label: '存在阻断项', tone: 'danger' },
};

export const GATE_STATUS_META: Record<PreliveGateStatus, { label: string; tone: PreliveTone }> = {
  pass: { label: '通过', tone: 'success' },
  observing: { label: '观察中', tone: 'warning' },
  blocked: { label: '阻断', tone: 'danger' },
};

const RUN_STATE_LABELS: Record<string, string> = {
  running: '运行中',
  paused: '已暂停',
  stopped: '已停止',
  ended: '已结束',
  missing: '未启动',
};

export function clampObservationMonths(value: number | undefined): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) return 3;
  const rounded = Math.round(value);
  return Math.min(60, Math.max(1, rounded));
}

export function buildPreliveReadinessUrl(
  draftId: string,
  minMonths: number,
  accountId?: string,
): string {
  const safeMonths = clampObservationMonths(minMonths);
  const base = `/api/research-drafts/${encodeURIComponent(draftId)}/rsi/prelive-readiness?min_months=${safeMonths}`;
  if (accountId && accountId.trim()) {
    return `${base}&account_id=${encodeURIComponent(accountId.trim())}`;
  }
  return base;
}

export function formatOverallStatus(status: string | undefined): { label: string; tone: PreliveTone } {
  if (status === 'ready_for_live_review') return OVERALL_STATUS_META.ready_for_live_review;
  if (status === 'observing') return OVERALL_STATUS_META.observing;
  return OVERALL_STATUS_META.blocked;
}

export function formatGateStatus(status: string | undefined): { label: string; tone: PreliveTone } {
  if (status === 'pass') return GATE_STATUS_META.pass;
  if (status === 'observing') return GATE_STATUS_META.observing;
  return GATE_STATUS_META.blocked;
}

export function formatRunStateLabel(status: string | undefined): string {
  if (!status) return '状态未知';
  return RUN_STATE_LABELS[status] ?? status;
}

export function normalizeAuditPackPayload(raw: unknown): PreliveAuditPackResponse | null {
  if (!raw || typeof raw !== 'object') return null;
  const obj = raw as Partial<PreliveAuditPackResponse>;
  if (!obj.report || typeof obj.report !== 'object') return null;
  if (!Array.isArray(obj.report.gates)) return null;
  if (!obj.report.observation_progress || typeof obj.report.observation_progress !== 'object') {
    return null;
  }
  const markdown = typeof obj.markdown === 'string' ? obj.markdown : '';
  const jsonPack: PreliveJsonPack =
    obj.json_pack && typeof obj.json_pack === 'object'
      ? obj.json_pack
      : {
          generated_at: '',
          draft_id: '',
          version: '',
          overall_status: obj.report.overall_status,
          gates: obj.report.gates,
          observation_progress: obj.report.observation_progress,
          freeze_snapshot: null,
          disclaimer: '仅供研究与模拟观察核对，不构成投资建议或自动实盘下单授权',
        };
  return {
    report: obj.report,
    json_pack: jsonPack,
    markdown,
  };
}

export function buildJsonDownloadPayload(pack: PreliveAuditPackResponse): {
  filename: string;
  content: string;
} {
  const safeDraft = (pack.json_pack.draft_id || 'rsi-draft').replace(/[^a-zA-Z0-9_-]/g, '_');
  const stamp = (pack.json_pack.generated_at || '').slice(0, 10) || 'audit';
  return {
    filename: `prelive-audit-${safeDraft}-${stamp}.json`,
    content: JSON.stringify(pack.json_pack, null, 2),
  };
}

async function defaultFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    credentials: 'same-origin',
    ...init,
    headers: {
      Accept: 'application/json',
      ...(init?.headers ?? {}),
    },
  });
  if (!response.ok) {
    let message = `请求失败（HTTP ${response.status}）`;
    try {
      const errBody = (await response.json()) as { detail?: string; message?: string };
      if (typeof errBody?.detail === 'string' && errBody.detail.trim()) {
        message = errBody.detail.trim();
      } else if (typeof errBody?.message === 'string' && errBody.message.trim()) {
        message = errBody.message.trim();
      }
    } catch {
      // Keep status message fallback
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export function RsiPreliveReadinessPanel({
  draftId,
  accountId,
  minObservationMonths = 3,
  fetchJson,
}: RsiPreliveReadinessPanelProps) {
  const [targetMonths, setTargetMonths] = useState<number>(() =>
    clampObservationMonths(minObservationMonths),
  );
  const [pack, setPack] = useState<PreliveAuditPackResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string>('');
  const [copiedMd, setCopiedMd] = useState<boolean>(false);
  const [revision, setRevision] = useState<number>(0);

  const copyTimerRef = useRef<number | null>(null);
  const requestSeqRef = useRef<number>(0);
  const transport = fetchJson ?? defaultFetchJson;

  useEffect(() => {
    setTargetMonths(clampObservationMonths(minObservationMonths));
  }, [minObservationMonths]);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (!draftId || !draftId.trim()) {
      setPack(null);
      setError('缺少研究项目标识（draftId）。');
      return;
    }
    const controller = new AbortController();
    const seq = ++requestSeqRef.current;
    const url = buildPreliveReadinessUrl(draftId, targetMonths, accountId);

    setLoading(true);
    setError('');

    transport<PreliveAuditPackResponse>(url, { method: 'GET', signal: controller.signal })
      .then((raw) => {
        if (controller.signal.aborted || seq !== requestSeqRef.current) return;
        const normalized = normalizeAuditPackPayload(raw);
        if (!normalized) {
          setError('返回数据格式不符合实盘前就绪度契约。');
          return;
        }
        setPack(normalized);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted || seq !== requestSeqRef.current) return;
        const message =
          err instanceof Error && err.message ? err.message : '加载实盘前模拟观察核验失败。';
        setError(message);
      })
      .finally(() => {
        if (!controller.signal.aborted && seq === requestSeqRef.current) {
          setLoading(false);
        }
      });

    return () => controller.abort();
  }, [draftId, accountId, targetMonths, revision, transport]);

  const handleRefresh = useCallback(() => {
    setRevision((prev) => prev + 1);
  }, []);

  const handleCopyMarkdown = useCallback(async () => {
    if (!pack?.markdown) return;
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        await navigator.clipboard.writeText(pack.markdown);
      }
      setCopiedMd(true);
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = window.setTimeout(() => {
        setCopiedMd(false);
        copyTimerRef.current = null;
      }, 1400);
    } catch {
      setError('无法写入剪贴板，请展开下方预览手动复制 Markdown。');
    }
  }, [pack]);

  const handleExportJson = useCallback(() => {
    if (!pack) return;
    const { filename, content } = buildJsonDownloadPayload(pack);
    try {
      const blob = new Blob([content], { type: 'application/json;charset=utf-8' });
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = objectUrl;
      anchor.download = filename;
      anchor.click();
      URL.revokeObjectURL(objectUrl);
    } catch {
      setError('当前浏览器不支持 JSON 文件导出。');
    }
  }, [pack]);

  const overallMeta = useMemo(
    () => formatOverallStatus(pack?.report.overall_status),
    [pack?.report.overall_status],
  );

  const monthChoices = useMemo(() => {
    const base: number[] = [...OBSERVATION_MONTH_OPTIONS];
    if (!base.includes(targetMonths)) {
      base.push(targetMonths);
      base.sort((a, b) => a - b);
    }
    return base;
  }, [targetMonths]);

  if (loading && !pack) {
    return (
      <section className="rsi-prelive-panel" data-rsi-prelive-panel="">
        <StateView variant="loading" layout="table" title="正在核验实盘前模拟观察状态…" />
      </section>
    );
  }

  if (error && !pack) {
    return (
      <section className="rsi-prelive-panel" data-rsi-prelive-panel="">
        <StateView
          variant="error"
          title="无法加载实盘前模拟观察核验"
          action={
            <Button variant="secondary" size="sm" onClick={handleRefresh}>
              重试
            </Button>
          }
        >
          {error}
        </StateView>
      </section>
    );
  }

  if (!pack) {
    return (
      <section className="rsi-prelive-panel" data-rsi-prelive-panel="">
        <StateView
          variant="empty"
          title="暂无实盘前核验记录"
          action={
            <Button variant="secondary" size="sm" onClick={handleRefresh}>
              重新核验
            </Button>
          }
        >
          点击重新核验以评估当前研究项目的 A03–A20 就绪状态。
        </StateView>
      </section>
    );
  }

  const { report, json_pack: jsonPack, markdown } = pack;
  const obs = report.observation_progress;
  const blockedTone: PreliveTone = report.blocked_count > 0 ? 'danger' : 'success';
  const pendingTone: PreliveTone =
    obs.unreconciled_gaps > 0 ? 'danger' : obs.pending_count > 0 ? 'warning' : 'success';
  const obsTone: PreliveTone =
    obs.reconciled_count >= obs.target_months && obs.unreconciled_gaps === 0
      ? 'success'
      : obs.status === 'running'
        ? 'warning'
        : 'danger';
  const firstBlocker = report.blocking_reasons[0] || '当前无阻断项';

  return (
    <section
      className="rsi-prelive-panel"
      aria-label="实盘前模拟观察自检与月度审计包"
      data-rsi-prelive-panel=""
      data-overall-status={report.overall_status}
    >
      <header className="rsi-prelive-header" data-rsi-prelive-header="">
        <div className="rsi-prelive-title-group">
          <h2 className="rsi-prelive-title">实盘前模拟观察自检</h2>
          <Badge tone={overallMeta.tone} data-rsi-prelive-status="">
            {overallMeta.label}
          </Badge>
          <span className="rsi-prelive-score">
            就绪度 {report.readiness_score_pct.toFixed(1)}%
          </span>
        </div>

        <div className="rsi-prelive-controls">
          <div
            className="rsi-prelive-months"
            role="group"
            aria-label="目标模拟观察月数"
            data-rsi-prelive-months=""
          >
            <span className="rsi-prelive-months-label">观察期</span>
            {monthChoices.map((months) => (
              <button
                key={months}
                type="button"
                className="rsi-prelive-month-btn"
                aria-pressed={targetMonths === months}
                data-month-option={months}
                onClick={() => setTargetMonths(months)}
              >
                {months} 个月
              </button>
            ))}
          </div>

          <div className="rsi-prelive-actions">
            <button
              type="button"
              className="rsi-prelive-action-link"
              data-rsi-prelive-copy-md=""
              data-copied={copiedMd ? 'true' : undefined}
              disabled={!markdown}
              onClick={handleCopyMarkdown}
            >
              <ShellIcon name={copiedMd ? 'check' : 'copy'} className="rsi-prelive-icon" />
              <span>{copiedMd ? '已复制' : '复制 Markdown 审计包'}</span>
            </button>

            <button
              type="button"
              className="rsi-prelive-action-link"
              data-rsi-prelive-export-json=""
              onClick={handleExportJson}
            >
              <ShellIcon name="download" className="rsi-prelive-icon" />
              <span>导出 JSON</span>
            </button>

            <button
              type="button"
              className="rsi-prelive-action-link"
              data-rsi-prelive-refresh=""
              disabled={loading}
              aria-busy={loading || undefined}
              onClick={handleRefresh}
            >
              <ShellIcon name="refresh" className="rsi-prelive-icon" />
              <span>{loading ? '核验中…' : '重新核验'}</span>
            </button>
          </div>
        </div>
      </header>

      {error ? (
        <StatusBanner
          tone="warning"
          actions={
            <Button variant="ghost" size="sm" onClick={handleRefresh}>
              重试
            </Button>
          }
        >
          {error}
        </StatusBanner>
      ) : null}

      <div className="rsi-prelive-kpi-strip" data-rsi-prelive-kpis="">
        <div className="rsi-prelive-kpi" data-rsi-prelive-kpi="passed">
          <span className="rsi-prelive-kpi-label">通过门数</span>
          <div className="rsi-prelive-kpi-value" data-tone={overallMeta.tone}>
            <span>
              {report.passed_count} / {report.total_gates}
            </span>
          </div>
          <span className="rsi-prelive-kpi-sub">
            观察中 {report.observing_count} · 阻断 {report.blocked_count}
          </span>
        </div>

        <div className="rsi-prelive-kpi" data-rsi-prelive-kpi="observation">
          <span className="rsi-prelive-kpi-label">模拟观察月数</span>
          <div className="rsi-prelive-kpi-value" data-tone={obsTone}>
            <span>
              {obs.elapsed_months} / {obs.target_months}
            </span>
            <span className="rsi-prelive-kpi-unit">个月</span>
          </div>
          <span
            className="rsi-prelive-kpi-sub"
            data-tooltip={`已对账 ${obs.reconciled_count} 月 · 状态 ${formatRunStateLabel(obs.status)}`}
          >
            已对账 {obs.reconciled_count} 月 · {formatRunStateLabel(obs.status)}
          </span>
        </div>

        <div className="rsi-prelive-kpi" data-rsi-prelive-kpi="pending">
          <span className="rsi-prelive-kpi-label">待对账项</span>
          <div className="rsi-prelive-kpi-value" data-tone={pendingTone}>
            <span>{obs.pending_count}</span>
            <span className="rsi-prelive-kpi-unit">笔</span>
          </div>
          <span
            className="rsi-prelive-kpi-sub"
            data-tooltip={`缺口 ${obs.unreconciled_gaps} 项 · ${obs.next_rebalance_action}`}
          >
            缺口 {obs.unreconciled_gaps} · {obs.next_rebalance_action}
          </span>
        </div>

        <div className="rsi-prelive-kpi" data-rsi-prelive-kpi="blocked">
          <span className="rsi-prelive-kpi-label">阻断项</span>
          <div className="rsi-prelive-kpi-value" data-tone={blockedTone}>
            <span>{report.blocked_count}</span>
            <span className="rsi-prelive-kpi-unit">项</span>
          </div>
          <span className="rsi-prelive-kpi-sub" data-tooltip={firstBlocker}>
            {firstBlocker}
          </span>
        </div>
      </div>

      {report.blocking_reasons.length > 0 ? (
        <StatusBanner tone="danger" data-rsi-prelive-blockers="">
          当前存在 {report.blocking_reasons.length} 项阻断：{report.blocking_reasons[0]}
        </StatusBanner>
      ) : null}

      <div className="rsi-prelive-table-wrap">
        <table className="rsi-prelive-table" data-rsi-prelive-table="">
          <thead>
            <tr>
              <th scope="col">验收编号</th>
              <th scope="col">门禁项</th>
              <th scope="col">状态</th>
              <th scope="col">核验摘要与证据</th>
              <th scope="col">下一步动作</th>
            </tr>
          </thead>
          <tbody>
            {report.gates.map((gate) => {
              const gateMeta = formatGateStatus(gate.status);
              const evidenceText =
                gate.evidence_ids.length > 0 ? gate.evidence_ids.join(', ') : '';
              return (
                <tr key={gate.id} data-rsi-prelive-gate={gate.id} data-gate-status={gate.status}>
                  <td className="rsi-prelive-acc-id">{gate.acceptance_id}</td>
                  <td className="rsi-prelive-gate-title">{gate.title}</td>
                  <td>
                    <span className="rsi-prelive-gate-status" data-tone={gateMeta.tone}>
                      {gateMeta.label}
                    </span>
                  </td>
                  <td>
                    <div className="rsi-prelive-gate-summary">
                      <span data-tooltip={gate.summary}>{gate.summary}</span>
                      {evidenceText ? (
                        <span className="rsi-prelive-evidence-list" data-tooltip={evidenceText}>
                          证据：{evidenceText}
                        </span>
                      ) : null}
                    </div>
                  </td>
                  <td className="rsi-prelive-next-action" data-tooltip={gate.next_action}>
                    {gate.next_action}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <details className="rsi-prelive-md-details" data-rsi-prelive-markdown="">
        <summary className="rsi-prelive-md-summary">
          <span className="rsi-prelive-md-summary-label">
            <ShellIcon name="document" className="rsi-prelive-icon" />
            <span>月度观察审计包预览（Markdown）</span>
          </span>
          <span>展开 / 收起</span>
        </summary>
        <pre className="rsi-prelive-md-pre">
          <code>{markdown}</code>
        </pre>
      </details>

      <p className="rsi-prelive-disclaimer">{jsonPack.disclaimer}</p>
    </section>
  );
}

export default RsiPreliveReadinessPanel;
