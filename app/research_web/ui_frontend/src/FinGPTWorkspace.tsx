import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Badge, Button, GlassCard, StateView, StatusBanner, type Tone } from './components';
import { ProjectTasks } from './ProjectTasks';
import { ShellIcon } from './icons';
import { FinGPTTerminal } from './FinGPTTerminal';
import { subscribeSelectToAsk } from './vibe/selectToAskBus';

const LazyVibeWorkspaceSplitPane = React.lazy(() => import('./vibe/VibeWorkspaceSplitPane'));
import type {
  FinGPTApprovalItem,
  FinGPTArtifactItem,
  FinGPTChartSpec,
  FinGPTCitationItem,
  FinGPTMessageItem,
  FinGPTPackItem,
  FinGPTQuestionnaire,
  FinGPTToolStep,
  FinGPTWorkspaceProps,
  WorkspaceNoticeTone,
} from './workspace-types';

function toTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

const SAFE_URL_RE = /^(?:https?:\/\/|mailto:|\/(?!\/)|#)/i;

export function sanitizeHref(raw: string | undefined): string | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  if (SAFE_URL_RE.test(trimmed)) return trimmed;
  return null;
}

function renderInlineMarkdown(text: string, keyPrefix: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  const tokenRe = /(\[([^\]]+)\]\(([^)]+)\)|`([^`]+)`|\*\*([^*]+)\*\*|\*([^*]+)\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let partIdx = 0;

  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const key = `${keyPrefix}-${partIdx++}`;
    if (match[2] !== undefined && match[3] !== undefined) {
      const safeUrl = sanitizeHref(match[3]);
      if (safeUrl) {
        const external = /^https?:/i.test(safeUrl);
        nodes.push(
          <a
            key={key}
            className="rwb-md-link"
            href={safeUrl}
            target={external ? '_blank' : undefined}
            rel={external ? 'noopener noreferrer' : undefined}
          >
            {match[2]}
          </a>,
        );
      } else {
        nodes.push(
          <span key={key} className="rwb-md-blocked-link">
            {match[2]}
          </span>,
        );
      }
    } else if (match[4] !== undefined) {
      nodes.push(
        <code key={key} className="rwb-md-inline-code">
          {match[4]}
        </code>,
      );
    } else if (match[5] !== undefined) {
      nodes.push(<strong key={key}>{match[5]}</strong>);
    } else if (match[6] !== undefined) {
      nodes.push(<em key={key}>{match[6]}</em>);
    }
    lastIndex = tokenRe.lastIndex;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function renderSafeMarkdown(markdown: string, keyPrefix: string): React.ReactNode {
  const source = String(markdown || '');
  if (!source.trim()) return null;

  const lines = source.replace(/\r\n/g, '\n').split('\n');
  const blocks: React.ReactNode[] = [];
  let i = 0;
  let blockIdx = 0;

  while (i < lines.length) {
    const line = lines[i];
    const bKey = `${keyPrefix}-b-${blockIdx++}`;

    if (line.trim().startsWith('```')) {
      const lang = line.trim().slice(3).trim();
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      blocks.push(
        <pre key={bKey} className="rwb-md-pre" data-lang={lang || undefined}>
          <code>{codeLines.join('\n')}</code>
        </pre>,
      );
      continue;
    }

    const headingMatch = /^(#{1,3})\s+(.+)$/.exec(line);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const content = renderInlineMarkdown(headingMatch[2], bKey);
      if (level === 1) {
        blocks.push(
          <h2 key={bKey} className="rwb-md-h2">
            {content}
          </h2>,
        );
      } else if (level === 2) {
        blocks.push(
          <h3 key={bKey} className="rwb-md-h3">
            {content}
          </h3>,
        );
      } else {
        blocks.push(
          <h4 key={bKey} className="rwb-md-h4">
            {content}
          </h4>,
        );
      }
      i += 1;
      continue;
    }

    if (line.trim().startsWith('>')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      blocks.push(
        <blockquote key={bKey} className="rwb-md-quote">
          {renderInlineMarkdown(quoteLines.join(' '), bKey)}
        </blockquote>,
      );
      continue;
    }

    if (/^\s*[-*]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*]\s+/, ''));
        i += 1;
      }
      blocks.push(
        <ul key={bKey} className="rwb-md-list">
          {items.map((item, idx) => (
            <li key={`${bKey}-li-${idx}`}>{renderInlineMarkdown(item, `${bKey}-${idx}`)}</li>
          ))}
        </ul>,
      );
      continue;
    }

    if (/^\s*\d+\.\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+\.\s+/, ''));
        i += 1;
      }
      blocks.push(
        <ol key={bKey} className="rwb-md-list rwb-md-olist">
          {items.map((item, idx) => (
            <li key={`${bKey}-li-${idx}`}>{renderInlineMarkdown(item, `${bKey}-${idx}`)}</li>
          ))}
        </ol>,
      );
      continue;
    }

    if (!line.trim()) {
      i += 1;
      continue;
    }

    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].trim().startsWith('```') &&
      !/^(#{1,3})\s+/.test(lines[i]) &&
      !lines[i].trim().startsWith('>') &&
      !/^\s*[-*]\s+/.test(lines[i]) &&
      !/^\s*\d+\.\s+/.test(lines[i])
    ) {
      paraLines.push(lines[i]);
      i += 1;
    }
    blocks.push(
      <p key={bKey} className="rwb-md-p">
        {renderInlineMarkdown(paraLines.join(' '), bKey)}
      </p>,
    );
  }

  return <div className="rwb-md-body">{blocks}</div>;
}

function readFinGPTChartTheme() {
  const root = typeof document !== 'undefined' ? document.documentElement : null;
  const isDark = root?.dataset?.theme === 'dark';
  const intl = root?.dataset?.marketColor === 'intl';
  const fallback = {
    text: isDark ? '#f4f4f5' : '#111114',
    muted: isDark ? '#8f8f9b' : '#6c6c78',
    line: isDark ? '#232329' : '#e6e6eb',
    surface: isDark ? '#141418' : '#ffffff',
    up: intl ? '#00c896' : '#ff4d4f',
    down: intl ? '#ff4d4f' : '#00c896',
  };
  try {
    const styles = root && typeof window !== 'undefined' ? window.getComputedStyle(root) : null;
    if (!styles) return fallback;
    return {
      text: styles.getPropertyValue('--text').trim() || fallback.text,
      muted: styles.getPropertyValue('--muted').trim() || fallback.muted,
      line: styles.getPropertyValue('--line').trim() || fallback.line,
      surface: styles.getPropertyValue('--surface').trim() || fallback.surface,
      up: fallback.up,
      down: fallback.down,
    };
  } catch {
    return fallback;
  }
}

function FinGPTChartCard({ chart }: { chart: FinGPTChartSpec }) {
  const chartRef = useRef<HTMLDivElement | null>(null);
  const [chartReady, setChartReady] = useState(false);

  useEffect(() => {
    const node = chartRef.current;
    const echarts = (
      globalThis as {
        echarts?: {
          init: (el: HTMLElement) => {
            setOption: (opt: unknown, notMerge?: boolean) => void;
            getOption?: () => Record<string, unknown>;
            resize: () => void;
            dispose: () => void;
            isDisposed?: () => boolean;
          };
        };
      }
    ).echarts;
    if (!node || !echarts?.init || !chart.option) {
      setChartReady(false);
      return;
    }

    const instance = echarts.init(node);
    const applyTheme = () => {
      if (instance.isDisposed?.()) return;
      const theme = readFinGPTChartTheme();
      const current = instance.getOption?.() || {};
      const patch: Record<string, unknown> = {
        backgroundColor: 'transparent',
        textStyle: { color: theme.text },
        tooltip: {
          backgroundColor: theme.surface,
          borderColor: theme.line,
          textStyle: { color: theme.text },
        },
      };
      if (Array.isArray(current.xAxis) && current.xAxis.length) {
        patch.xAxis = current.xAxis.map(() => ({
          axisLine: { lineStyle: { color: theme.line } },
          axisLabel: { color: theme.muted },
          splitLine: { lineStyle: { color: theme.line } },
        }));
      }
      if (Array.isArray(current.yAxis) && current.yAxis.length) {
        patch.yAxis = current.yAxis.map(() => ({
          axisLine: { lineStyle: { color: theme.line } },
          axisLabel: { color: theme.muted },
          splitLine: { lineStyle: { color: theme.line } },
        }));
      }
      if (Array.isArray(current.legend) && current.legend.length) {
        patch.legend = current.legend.map(() => ({
          textStyle: { color: theme.muted },
        }));
      }
      if (Array.isArray(current.series) && current.series.length) {
        let hasCandle = false;
        const seriesPatch = current.series.map((s) => {
          if ((s as { type?: string })?.type === 'candlestick') {
            hasCandle = true;
            return {
              itemStyle: {
                color: theme.up,
                color0: theme.down,
                borderColor: theme.up,
                borderColor0: theme.down,
              },
            };
          }
          return {};
        });
        if (hasCandle) patch.series = seriesPatch;
      }
      instance.setOption(patch, false);
    };

    instance.setOption(chart.option, true);
    applyTheme();
    node.setAttribute('data-chart-ready', 'true');
    setChartReady(true);

    let observer: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => {
        instance.resize();
      });
      observer.observe(node);
    }
    let themeObserver: MutationObserver | null = null;
    if (typeof MutationObserver !== 'undefined' && typeof document !== 'undefined' && document.documentElement) {
      themeObserver = new MutationObserver(applyTheme);
      themeObserver.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ['data-theme', 'data-theme-preset', 'data-market-color'],
      });
    }

    return () => {
      themeObserver?.disconnect();
      observer?.disconnect();
      instance.dispose();
      node.removeAttribute('data-chart-ready');
      setChartReady(false);
    };
  }, [chart.id, chart.option]);

  const series = chart.series || [];
  const firstSeries = series[0];

  return (
    <div className="fingpt-chart-card">
      {chart.title ? <div className="fingpt-chart-title">{chart.title}</div> : null}
      {chart.option ? (
        <div
          ref={chartRef}
          className="fingpt-chart-canvas"
          data-chart-id={chart.id}
          data-chart-ready={chartReady ? 'true' : undefined}
        />
      ) : firstSeries && firstSeries.values.length ? (
        <div className="fingpt-mini-bars" role="img" aria-label={chart.title || 'Chart'}>
          {firstSeries.values.map((val, idx) => {
            const max = Math.max(...firstSeries.values.map((v) => Math.abs(v)), 1);
            const pct = Math.max(8, Math.round((Math.abs(val) / max) * 100));
            const label = chart.labels?.[idx] ?? `${idx + 1}`;
            return (
              <div key={`${chart.id}-bar-${idx}`} className="fingpt-mini-bar-col">
                <div className="fingpt-mini-bar" style={{ height: `${pct}%` }} />
                <span className="fingpt-mini-bar-label">{label}</span>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="rwb-muted">{chart.caption || '暂无图表数据'}</div>
      )}
      {chart.caption ? <div className="fingpt-chart-caption">{chart.caption}</div> : null}
    </div>
  );
}

function renderToolSteps(steps: FinGPTToolStep[] | undefined) {
  if (!steps?.length) return null;
  return (
    <details className="tool-step-list">
      <summary>
        <ShellIcon name="activity" />
        <span>执行步骤（{steps.length}）</span>
      </summary>
      <div className="tool-step-items">
        {steps.map((step) => (
          <div key={step.id} className="tool-step-item" data-step-status={step.status}>
            <div className="tool-step-head">
              <strong>{step.name}</strong>
              <Badge tone={step.status === 'failed' ? 'danger' : step.status === 'done' ? 'success' : 'info'}>
                {step.status}
              </Badge>
            </div>
            {step.summary ? <div className="tool-step-summary">{step.summary}</div> : null}
            {step.detail ? <div className="tool-step-detail">{step.detail}</div> : null}
          </div>
        ))}
      </div>
    </details>
  );
}

function renderCitations(citations: FinGPTCitationItem[] | undefined) {
  if (!citations?.length) return null;
  return (
    <div className="citation-grid">
      {citations.map((item, idx) => {
        const href = sanitizeHref(item.href);
        return (
          <div key={item.id || `cit-${idx}`} className="citation-card">
            <div className="citation-head">
              <span className="citation-title">
                {href ? (
                  <a href={href} target="_blank" rel="noopener noreferrer">
                    {item.title}
                  </a>
                ) : (
                  item.title
                )}
              </span>
              {item.source ? <Badge>{item.source}</Badge> : null}
            </div>
            {item.snippet ? <p className="citation-snippet">{item.snippet}</p> : null}
            {item.publishedAt ? <div className="citation-meta">{item.publishedAt}</div> : null}
          </div>
        );
      })}
    </div>
  );
}

function renderArtifacts(artifacts: FinGPTArtifactItem[] | undefined) {
  if (!artifacts?.length) return null;
  return (
    <div className="artifact-grid">
      {artifacts.map((art, idx) => {
        const href = sanitizeHref(art.href);
        return (
          <div key={art.id || `art-${idx}`} className="artifact-card">
            <div className="artifact-head">
              <span className="artifact-title">
                <ShellIcon name="document" />
                {art.title}
              </span>
              {art.format || art.kind ? <Badge tone="info">{art.format || art.kind}</Badge> : null}
            </div>
            {art.summary ? <p className="artifact-summary">{art.summary}</p> : null}
            {art.previewText ? <pre className="artifact-preview">{art.previewText}</pre> : null}
            {href ? (
              <div className="artifact-actions">
                <a
                  className="rwb-btn"
                  href={href}
                  download={art.downloadName || undefined}
                  target={/^https?:/i.test(href) ? '_blank' : undefined}
                  rel={/^https?:/i.test(href) ? 'noopener noreferrer' : undefined}
                >
                  <ShellIcon name="download" />
                  <span>下载产物</span>
                </a>
              </div>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

function renderPacks(packs: FinGPTPackItem[] | undefined) {
  if (!packs?.length) return null;
  return (
    <div className="pack-grid">
      {packs.map((pack) => (
        <div key={pack.id} className="pack-card">
          <div className="pack-head">
            <strong>{pack.title}</strong>
            {pack.badge ? <Badge tone="info">{pack.badge}</Badge> : null}
          </div>
          {pack.subtitle ? <div className="rwb-muted">{pack.subtitle}</div> : null}
          {pack.rows?.length ? (
            <div className="pack-rows">
              {pack.rows.map((row, idx) => (
                <div key={`${pack.id}-row-${idx}`} className="pack-row">
                  {Object.entries(row).map(([k, v]) => (
                    <span key={k} className="pack-cell">
                      <strong>{k}:</strong> {v}
                    </span>
                  ))}
                </div>
              ))}
            </div>
          ) : null}
        </div>
      ))}
    </div>
  );
}

function QuestionnaireCard({
  questionnaire,
  sessionId,
  disabled = false,
  onSubmit,
}: {
  questionnaire: FinGPTQuestionnaire;
  sessionId?: string;
  disabled?: boolean;
  onSubmit?: (questionnaireId: string, values: Record<string, string>) => void;
}) {
  const [values, setValues] = useState<Record<string, string>>(() => {
    const initial: Record<string, string> = {};
    for (const f of questionnaire.fields) {
      initial[f.id] = typeof f.value === 'string' ? f.value : Array.isArray(f.value) ? f.value.join(', ') : '';
    }
    return initial;
  });

  if (questionnaire.steps?.length) {
    const activeIndex = Math.max(0, Math.min(questionnaire.activeIndex ?? 0, questionnaire.steps.length - 1));
    const step = questionnaire.steps[activeIndex];
    if (questionnaire.collapsed) {
      return (
        <form
          className="decision-card questionnaire-card question-form"
          data-question-form={questionnaire.id}
          data-questionnaire-id={questionnaire.id}
          data-q-session={sessionId || ''}
          data-q-index={String(activeIndex)}
        >
          <div className="questionnaire-head">
            <strong>{questionnaire.title}</strong>
            <Badge tone="info">待确认</Badge>
          </div>
          <div className="codex-question-folded">
            <button type="button" className="text-button" data-q-open={questionnaire.id} disabled={Boolean(disabled)}>
              继续回答
            </button>
          </div>
        </form>
      );
    }

    return (
      <form
        className="decision-card questionnaire-card question-form"
        data-question-form={questionnaire.id}
        data-questionnaire-id={questionnaire.id}
        data-q-session={sessionId || ''}
        data-q-index={String(activeIndex)}
        onSubmit={
          onSubmit
            ? (e) => {
                e.preventDefault();
                onSubmit(questionnaire.id, values);
              }
            : undefined
        }
      >
        <div className="questionnaire-head">
          <strong>{questionnaire.title}</strong>
          <Badge tone={questionnaire.status === 'submitted' ? 'success' : 'info'}>
            {questionnaire.status === 'submitted' ? '已提交' : `${activeIndex + 1} / ${questionnaire.steps.length}`}
          </Badge>
        </div>
        <fieldset key={`${questionnaire.id}:${activeIndex}`}>
          <legend className="codex-question-title" tabIndex={-1}>
            <span>{step.question}</span>
            <span className="codex-question-pager" role="group" aria-label="切换问题">
              <button
                type="button"
                className="codex-question-arrow"
                data-q-page="prev"
                aria-label="上一题"
                disabled={Boolean(disabled) || activeIndex === 0}
              >
                ‹
              </button>
              <button
                type="button"
                className="codex-question-arrow"
                data-q-page="next"
                aria-label="下一题"
                disabled={Boolean(disabled) || activeIndex >= questionnaire.steps.length - 1}
              >
                ›
              </button>
              <button
                type="button"
                className="codex-question-close"
                data-q-close={questionnaire.id}
                aria-label="收起问题"
                disabled={Boolean(disabled)}
              >
                ×
              </button>
            </span>
          </legend>
          <div className="codex-question-options">
            {step.options.map((opt) => (
              <label key={opt.value} className="codex-question-option">
                <input
                  type={step.multiSelect ? 'checkbox' : 'radio'}
                  name={`selection-${activeIndex}`}
                  value={opt.value}
                  defaultChecked={Boolean(step.selected?.includes(opt.value))}
                />
                <span className="question-option-copy">
                  <strong>{opt.label}</strong>
                  {opt.description ? <span className="rwb-muted">{opt.description}</span> : null}
                </span>
              </label>
            ))}
          </div>
          {step.skipped ? <p className="rwb-muted">本题已跳过，可重新作答。</p> : null}
        </fieldset>
        <footer className="codex-question-footer">
          <textarea
            className="rwb-input"
            name={`custom-${activeIndex}`}
            maxLength={10000}
            rows={1}
            placeholder="补充你的回答，或说明你希望如何调整…"
            defaultValue={step.custom || ''}
          />
          <div className="questionnaire-actions">
            <button
              type="button"
              className="rwb-btn rwb-btn-ghost"
              data-q-skip={questionnaire.id}
              disabled={Boolean(disabled)}
            >
              跳过
            </button>
            {activeIndex < questionnaire.steps.length - 1 ? (
              <button
                type="button"
                className="rwb-btn rwb-btn-ghost"
                data-q-page="next"
                disabled={Boolean(disabled)}
              >
                下一题
              </button>
            ) : (
              <Button
                type="submit"
                variant="primary"
                data-questionnaire-submit={questionnaire.id}
                disabled={Boolean(disabled)}
              >
                提交回答
              </Button>
            )}
          </div>
        </footer>
      </form>
    );
  }

  return (
    <form
      className="questionnaire-card question-form"
      data-question-form={questionnaire.id}
      data-questionnaire-id={questionnaire.id}
      data-q-session={sessionId || ''}
      data-q-index="0"
      onSubmit={(e) => {
        if (onSubmit) {
          e.preventDefault();
          onSubmit(questionnaire.id, values);
        }
      }}
    >
      <div className="questionnaire-head">
        <strong>{questionnaire.title}</strong>
        <Badge tone={questionnaire.status === 'submitted' ? 'success' : 'info'}>
          {questionnaire.status === 'submitted' ? '已提交' : '待确认'}
        </Badge>
      </div>
      {questionnaire.subtitle ? <div className="rwb-muted">{questionnaire.subtitle}</div> : null}
      <div className="questionnaire-fields">
        {questionnaire.fields.map((field) => (
          <label key={field.id} className="questionnaire-field">
            <span>{field.label}</span>
            {field.options?.length ? (
              <select
                className="rwb-select"
                name={field.id}
                data-questionnaire-field={field.id}
                value={values[field.id] ?? ''}
                onChange={(e) => setValues((prev) => ({ ...prev, [field.id]: e.currentTarget.value }))}
              >
                {field.options.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            ) : (
              <input
                className="rwb-input"
                type="text"
                name={field.id}
                data-questionnaire-field={field.id}
                placeholder={field.placeholder || ''}
                value={values[field.id] ?? ''}
                onChange={(e) => setValues((prev) => ({ ...prev, [field.id]: e.currentTarget.value }))}
              />
            )}
          </label>
        ))}
      </div>
      {questionnaire.status === 'pending' ? (
        <div className="questionnaire-actions">
          <Button
            type="submit"
            variant="primary"
            data-questionnaire-submit={questionnaire.id}
            disabled={Boolean(disabled)}
          >
            提交问卷
          </Button>
        </div>
      ) : null}
    </form>
  );
}

function ApprovalList({
  approvals,
  disabled = false,
  onApprovalAction,
}: {
  approvals: FinGPTApprovalItem[] | undefined;
  disabled?: boolean;
  onApprovalAction?: (approvalId: string, decision: 'approve' | 'deny' | 'reject') => void;
}) {
  if (!approvals?.length) return null;
  return (
    <div className="approval-list">
      {approvals.map((item) => (
        <div key={item.id} className="approval-card" data-approval-id={item.id}>
          <div className="approval-head">
            <strong>{item.title}</strong>
            {item.risk ? <Badge tone="warning">{item.risk}</Badge> : null}
          </div>
          {item.detail ? <p className="rwb-muted">{item.detail}</p> : null}
          {item.status === 'pending' || !item.status ? (
            <div className="approval-actions">
              <Button
                variant="primary"
                data-approval={item.id}
                data-decision="approve"
                disabled={Boolean(disabled)}
                onClick={onApprovalAction ? () => onApprovalAction(item.id, 'approve') : undefined}
              >
                批准执行
              </Button>
              <Button
                variant="danger"
                data-approval={item.id}
                data-decision="deny"
                disabled={Boolean(disabled)}
                onClick={onApprovalAction ? () => onApprovalAction(item.id, 'deny') : undefined}
              >
                拒绝
              </Button>
            </div>
          ) : (
            <Badge tone={item.status === 'approved' ? 'success' : 'danger'}>{item.status}</Badge>
          )}
        </div>
      ))}
    </div>
  );
}

export function FinGPTWorkspace(props: FinGPTWorkspaceProps) {
  if (!props.terminal) return <ConversationWorkspace {...props} />;
  return (
    <FinGPTTerminal key={props.accountNamespace} {...props} terminal={props.terminal}
      delegation={props.sessionId && props.page !== 'specialist' && <ProjectTasks key={`${props.accountNamespace}:${props.sessionId}`} sessionId={props.sessionId} />}>
      <ApprovalList approvals={props.approvals} disabled={Boolean(props.busy)} onApprovalAction={props.onApprovalAction} />
      {props.pendingQuestionnaire ? (
        <QuestionnaireCard questionnaire={props.pendingQuestionnaire} sessionId={props.sessionId}
          disabled={Boolean(props.busy)} onSubmit={props.onSubmitQuestionnaire} />
      ) : null}
    </FinGPTTerminal>
  );
}

function ConversationWorkspace(props: FinGPTWorkspaceProps) {
  const {
    page,
    accountNamespace,
    title,
    subtitle,
    notices = [],
    sessionId,
    sessionTitle,
    sessionModel = '',
    contextExpanded = false,
    canUpgrade = false,
    upgradeDisabled = false,
    sendDisabled = false,
    sessions = [],
    messages,
    streaming,
    busy = false,
    loading = false,
    error = null,
    draft,
    model,
    modelOptions,
    researchDepth,
    researchDepthOptions,
    researchAsOf,
    researchSourceScope,
    researchSourceScopes,
    researchSourceOptions,
    selectedSkill = '',
    skillOptions = [],
    quickSkills,
    slashMenuOpen = false,
    slashQuery = '',
    slashItems = [],
    tabbitMenuOpen = false,
    tabbitItems = [],
    clawCommandsOpen = false,
    clawCommandItems = [],
    clawCommandView = 'root',
    clawCommandQuery = '',
    attachments = [],
    specialist = null,
    landingRecipes = [],
    researchAttention = [],
    approvals = [],
    pendingQuestionnaire = null,
    qaRouteQuery = '',
    onSubmit,
    onCancel,
    onNewSession,
    onSelectSession,
    onPromptChange,
    onModelChange,
    onResearchDepthChange,
    onResearchAsOfChange,
    onResearchSourceChange,
    onSelectSkill,
    onSlashSearch,
    onUploadFiles,
    onRemoveAttachment,
    onConfirmSpecialist,
    onFeedback,
    onCopyMessage,
    onSubmitQuestionnaire,
    onApprovalAction,
    onRetry,
  } = props;

  const promptRef = useRef<HTMLTextAreaElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const qaHostRef = useRef<HTMLDivElement | null>(null);
  const isComposingRef = useRef(false);
  const [asOfDraft, setAsOfDraft] = useState(researchAsOf);
  const [slashFilter, setSlashFilter] = useState(slashQuery);
  const [vibeWorkspaceOpen, setVibeWorkspaceOpen] = useState<boolean>(() =>
    Boolean(
      typeof window !== 'undefined' &&
        typeof window.location?.hash === 'string' &&
        window.location.hash.includes('vibe_workspace=1'),
    ),
  );

  useEffect(() => {
    return subscribeSelectToAsk(
      (detail) => {
        if (promptRef.current) {
          promptRef.current.value = detail.prompt;
          promptRef.current.focus();
        }
        onPromptChange?.(detail.prompt);
      },
      { consumePending: true },
    );
  }, [onPromptChange]);

  useEffect(() => {
    setAsOfDraft(researchAsOf);
  }, [researchAsOf]);

  useEffect(() => {
    setSlashFilter(slashQuery);
  }, [slashQuery]);

  const normalizedSlashFilter = slashFilter.trim().toLowerCase();
  const visibleSlashItems = normalizedSlashFilter
    ? slashItems.filter((item) =>
        `${item.label} ${item.command || ''} ${item.description || ''} ${item.id}`
          .toLowerCase()
          .includes(normalizedSlashFilter),
      )
    : slashItems;
  const effectiveSlashOpen = Boolean(slashMenuOpen || normalizedSlashFilter.length > 0);

  useLayoutEffect(() => {
    const el = promptRef.current;
    if (!el || isComposingRef.current) return;
    if (el.value !== draft) {
      el.value = draft;
    }
  }, [draft, accountNamespace]);

  useEffect(() => {
    const qaNode = qaHostRef.current;
    if (qaNode && qaRouteQuery !== undefined) {
      qaNode.setAttribute('data-qa-route', qaRouteQuery);
    }
  }, [qaRouteQuery]);

  const activeSourceScopes = researchSourceScopes?.length
    ? researchSourceScopes
    : researchSourceScope
      ? [researchSourceScope]
      : [];

  const handleFormSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    if (!onSubmit) return;
    event.preventDefault();
    const promptValue = promptRef.current?.value ?? draft;
    onSubmit({ prompt: promptValue, sessionId });
  };

  const handleTextareaKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (
      event.key === 'Enter' &&
      !event.shiftKey &&
      !event.metaKey &&
      !event.ctrlKey &&
      !isComposingRef.current &&
      !event.nativeEvent.isComposing
    ) {
      if (onSubmit) {
        event.preventDefault();
        onSubmit({ prompt: event.currentTarget.value, sessionId });
      }
    }
  };

  return (
    <section
      className={page === 'qa' ? 'fingpt-workspace fingpt-qa-workspace' : 'fingpt-workspace'}
      data-rwb-react-fingpt="true"
      data-fingpt-page={page}
      data-account-namespace={accountNamespace}
    >
      {page !== 'qa' ? (
        <header className="fingpt-workspace-header">
          <div className="fingpt-workspace-heading">
            <h1>{title}</h1>
            {subtitle ? <p className="rwb-muted">{subtitle}</p> : null}
          </div>
          <div className="fingpt-workspace-actions">
            {sessionTitle ? <Badge tone="info">{sessionTitle}</Badge> : null}
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-pressed={vibeWorkspaceOpen}
              data-vibe-workspace-toggle="true"
              onClick={() => setVibeWorkspaceOpen((prev) => !prev)}
            >
              <ShellIcon name="layers" />
              <span>{vibeWorkspaceOpen ? '收起工作空间' : '研究工作空间'}</span>
            </Button>
            <Button
              type="button"
              variant="ghost"
              data-new=""
              onClick={onNewSession ? () => onNewSession() : undefined}
            >
              <ShellIcon name="plus" />
              <span>新会话</span>
            </Button>
          </div>
        </header>
      ) : null}

      {vibeWorkspaceOpen ? (
        <div className="fg-vibe-pane" data-vibe-workspace-pane="true">
          <React.Suspense fallback={null}>
            <LazyVibeWorkspaceSplitPane />
          </React.Suspense>
        </div>
      ) : null}

      {notices.map((n, idx) => (
        <StatusBanner key={n.id || `notice-${idx}`} tone={toTone(n.tone)}>
          {n.text}
        </StatusBanner>
      ))}

      {sessionId ? (
        <header className="session-toolbar" aria-label="会话状态与资料">
          <div className="session-meta">
            {sessionModel ? <span>{sessionModel}</span> : null}
          </div>
          <div className="button-row">
            {page !== 'specialist' && <ProjectTasks key={`${accountNamespace}:${sessionId}`} sessionId={sessionId} />}
            {canUpgrade && page !== 'claw' ? (
              <button
                type="button"
                className="button small"
                data-upgrade=""
                disabled={upgradeDisabled}
              >
                升级为 Claw ↗
              </button>
            ) : null}
            <button
              id="session-context-toggle"
              type="button"
              className="button small context-toggle"
              data-toggle-context=""
              aria-expanded={contextExpanded ? 'true' : 'false'}
            >
              活动与文件
            </button>
          </div>
        </header>
      ) : null}

      {sessions.length > 0 ? (
        <div className="fingpt-session-strip" role="navigation" aria-label="会话切换">
          {sessions.map((sess) =>
            onSelectSession ? (
              <button
                key={sess.id}
                type="button"
                className={`fingpt-session-pill${sess.active ? ' is-active' : ''}`}
                data-session-id={sess.id}
                aria-current={sess.active ? 'page' : undefined}
                onClick={() => onSelectSession(sess.id)}
              >
                <span>{sess.title}</span>
                {sess.mode ? <Badge>{sess.mode}</Badge> : null}
              </button>
            ) : (
              <a
                key={sess.id}
                href={`#/${sess.mode || page}?session=${encodeURIComponent(sess.id)}`}
                className={`fingpt-session-pill${sess.active ? ' is-active' : ''}`}
                data-session-id={sess.id}
                aria-current={sess.active ? 'page' : undefined}
              >
                <span>{sess.title}</span>
                {sess.mode ? <Badge>{sess.mode}</Badge> : null}
              </a>
            ),
          )}
        </div>
      ) : null}

      {specialist?.active ? (
        <GlassCard
          title={specialist.title || '专家深度研究模式'}
          subtitle={specialist.subtitle}
          className="specialist-panel rwb-fingpt-calm-card"
          compact
          actions={
            <Badge tone={specialist.confirmed ? 'success' : 'info'}>
              {specialist.confirmed ? '预算已确认' : '待确认预算'}
            </Badge>
          }
        >
          <fieldset className="specialist-budget" data-specialist-budget="">
            <legend>研究预算配置</legend>
            <div className="specialist-budget-grid">
              {specialist.target ? (
                <div className="specialist-budget-cell">
                  <span>研究目标</span>
                  <strong>{specialist.target}</strong>
                </div>
              ) : null}
              {specialist.budgetTokens ? (
                <div className="specialist-budget-cell">
                  <span>Token 上限</span>
                  <strong>{specialist.budgetTokens}</strong>
                </div>
              ) : null}
              {specialist.budgetSteps ? (
                <div className="specialist-budget-cell">
                  <span>步骤上限</span>
                  <strong>{specialist.budgetSteps}</strong>
                </div>
              ) : null}
              {specialist.budgetMinutes ? (
                <div className="specialist-budget-cell">
                  <span>时间预算</span>
                  <strong>{specialist.budgetMinutes}</strong>
                </div>
              ) : null}
              {(specialist.summaryRows || []).map((row) => (
                <div key={row.label} className="specialist-budget-cell">
                  <span>{row.label}</span>
                  <strong>{row.value}</strong>
                </div>
              ))}
            </div>
          </fieldset>
          <div className="specialist-panel-actions">
            <Button
              type="button"
              variant="primary"
              data-specialist-confirm=""
              onClick={onConfirmSpecialist ? () => onConfirmSpecialist() : undefined}
            >
              {specialist.confirmLabel || '确认预算并启动研究'}
            </Button>
          </div>
        </GlassCard>
      ) : null}

      {researchAttention.length > 0 ? (
        <div className="research-attention-list">
          {researchAttention.map((item, idx) => (
            <StatusBanner key={`attn-${idx}`} tone={item.tone === 'warning' ? 'warning' : 'info'}>
              <strong>{item.title}：</strong>
              {item.detail}
            </StatusBanner>
          ))}
        </div>
      ) : null}

      {page === 'qa' ? (
        <div className="qa-workspace-shell">
          <div ref={qaHostRef} data-qa-app="" data-qa-route={qaRouteQuery} role="region" aria-label="问答工作区" />
          {error ? (
            <button type="button" className="button" data-reload-session="" onClick={onRetry}>
              重新读取
            </button>
          ) : null}
        </div>
      ) : (
      <div className="stream" aria-live="polite" aria-busy={streaming || loading ? 'true' : 'false'}>
        {error ? (
          <StateView
            variant="error"
            title="会话加载异常"
            action={
              onRetry ? (
                <Button type="button" variant="primary" data-reload-session="" onClick={onRetry}>
                  重试
                </Button>
              ) : (
                <button type="button" className="button" data-reload-session="">
                  重新读取
                </button>
              )
            }
          >
            <p>{error}</p>
          </StateView>
        ) : loading && messages.length === 0 ? (
          <StateView variant="loading" title="正在同步研究对话">
            <p>正在加载当前会话消息与上下文。</p>
          </StateView>
        ) : messages.length === 0 ? (
          <div className="fingpt-landing">
            <GlassCard
              title="开始机构级投研协作"
              subtitle="选择研究模板、快捷技能或直接在下方输入问题。"
              className="fingpt-landing-card rwb-fingpt-calm-card"
              compact
            >
              {landingRecipes.length > 0 ? (
                <div className="fingpt-recipe-grid">
                  {landingRecipes.map((recipe) => (
                    <button
                      key={recipe.id}
                      type="button"
                      className="fingpt-recipe-card"
                      data-research-recipe={recipe.id}
                      onClick={onSelectSkill ? () => onSelectSkill(recipe.id, recipe.prompt) : undefined}
                    >
                      <div className="fingpt-recipe-head">
                        <strong>{recipe.title}</strong>
                        {recipe.badge ? <Badge tone="info">{recipe.badge}</Badge> : null}
                      </div>
                      <span className="rwb-muted">{recipe.description}</span>
                    </button>
                  ))}
                </div>
              ) : null}
            </GlassCard>
          </div>
        ) : (
          messages.map((msg: FinGPTMessageItem, msgIdx: number) => (
            <article
              key={msg.id}
              className={`message-round ${msg.role === 'user' ? 'user-card' : 'assistant-card'}`}
              data-message-id={msg.id}
              data-role={msg.role}
            >
              <header className="message-head">
                <div className="message-author">
                  <strong>{msg.title || (msg.role === 'user' ? '研究员' : 'FinGPT')}</strong>
                  {msg.modelLabel ? <Badge>{msg.modelLabel}</Badge> : null}
                  {msg.streaming ? <Badge tone="info">生成中</Badge> : null}
                  {msg.stopped ? <Badge tone="warning">已中止</Badge> : null}
                </div>
                {msg.timestamp ? <span className="rwb-muted">{msg.timestamp}</span> : null}
              </header>

              {msg.thinking ? (
                <details className="thinking-disclosure">
                  <summary>推理过程</summary>
                  <div className="thinking-body">{renderSafeMarkdown(msg.thinking, `${msg.id}-think`)}</div>
                </details>
              ) : null}

              {renderToolSteps(msg.toolSteps)}

              {msg.error ? (
                <StatusBanner tone="danger">{msg.error}</StatusBanner>
              ) : (
                <div className="message-body">{renderSafeMarkdown(msg.content, msg.id)}</div>
              )}

              {msg.charts?.length ? (
                <div className="message-charts">
                  {msg.charts.map((chart) => (
                    <FinGPTChartCard key={chart.id} chart={chart} />
                  ))}
                </div>
              ) : null}

              {renderPacks(msg.packs)}
              {renderCitations(msg.citations)}
              {renderArtifacts(msg.artifacts)}

              {msg.questionnaire ? (
                <QuestionnaireCard
                  questionnaire={msg.questionnaire}
                  sessionId={sessionId}
                  disabled={Boolean(busy)}
                  onSubmit={onSubmitQuestionnaire}
                />
              ) : null}

              <ApprovalList approvals={msg.approvals} disabled={Boolean(busy)} onApprovalAction={onApprovalAction} />

              {msg.role === 'assistant' && !msg.streaming ? (
                <footer className="message-actions">
                  <Button
                    type="button"
                    variant="ghost"
                    data-copy-message={String(msgIdx)}
                    data-copy-session={sessionId || ''}
                    onClick={onCopyMessage ? () => onCopyMessage(msg.id) : undefined}
                  >
                    <ShellIcon name="copy" />
                    <span>复制</span>
                  </Button>
                  <Button
                    type="button"
                    variant={msg.feedback === 'good' || msg.feedback === 'up' ? 'primary' : 'ghost'}
                    data-answer-feedback="good"
                    data-message={msg.id}
                    onClick={onFeedback ? () => onFeedback(msg.id, 'good') : undefined}
                  >
                    <ShellIcon name="thumbUp" />
                  </Button>
                  <Button
                    type="button"
                    variant={msg.feedback === 'bad' || msg.feedback === 'down' ? 'danger' : 'ghost'}
                    data-answer-feedback="bad"
                    data-message={msg.id}
                    onClick={onFeedback ? () => onFeedback(msg.id, 'bad') : undefined}
                  >
                    <ShellIcon name="thumbDown" />
                  </Button>
                </footer>
              ) : null}
            </article>
          ))
        )}

        <ApprovalList approvals={approvals} disabled={Boolean(busy)} onApprovalAction={onApprovalAction} />

        {pendingQuestionnaire ? (
          <QuestionnaireCard
            questionnaire={pendingQuestionnaire}
            sessionId={sessionId}
            disabled={Boolean(busy)}
            onSubmit={onSubmitQuestionnaire}
          />
        ) : null}
      </div>
      )}

      {quickSkills.length > 0 ? (
        <div className="quick-skills" role="toolbar" aria-label="快捷投研技能">
          {quickSkills.map((skill) => (
            <button
              key={skill.id}
              type="button"
              className={`quick-skill-chip${skill.active ? ' is-active' : ''}`}
              data-skill-shortcut={skill.id}
              data-skill-prompt={skill.prompt || ''}
              onClick={onSelectSkill ? () => onSelectSkill(skill.id, skill.prompt) : undefined}
            >
              <span>{skill.label}</span>
            </button>
          ))}
        </div>
      ) : null}

      <div className="composer-dock">
      <form
        id="composer"
        className="composer"
        data-dropzone=""
        data-paste-support="true"
        onSubmit={handleFormSubmit}
      >
        <div className="composer-controls-row">
          <label className="composer-control">
            <span>模型</span>
            <select
              id="model-select"
              className="rwb-select"
              value={model}
              onChange={(e) => onModelChange?.(e.currentTarget.value)}
            >
              {modelOptions.map((opt) => (
                <option key={opt.value} value={opt.value} disabled={opt.disabled}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>

          <label className="composer-control">
            <span>研究深度</span>
            <select
              id="research-depth"
              className="rwb-select"
              value={researchDepth}
              onChange={(e) => onResearchDepthChange?.(e.currentTarget.value)}
            >
              {researchDepthOptions.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>

          <label className="composer-control">
            <span>截至日期</span>
            <input
              id="research-as-of"
              className="rwb-input"
              type="text"
              placeholder="YYYY-MM-DD"
              value={asOfDraft}
              onChange={(e) => {
                const val = e.currentTarget.value;
                setAsOfDraft(val);
                if (val === '' || /^\d{4}-\d{2}-\d{2}$/.test(val)) {
                  onResearchAsOfChange?.(val);
                }
              }}
              onBlur={(e) => {
                const val = e.currentTarget.value;
                if (val !== researchAsOf) {
                  onResearchAsOfChange?.(val);
                }
              }}
            />
          </label>

          <div className="composer-control">
            <span>数据源</span>
            <div className="composer-source-group" role="group" aria-label="资料范围">
              {researchSourceOptions.map((opt) => (
                <label key={opt.value} className="composer-source-item">
                  <input
                    type="checkbox"
                    data-research-source={opt.value}
                    checked={activeSourceScopes.includes(opt.value)}
                    onChange={
                      onResearchSourceChange
                        ? (e) => onResearchSourceChange(opt.value, e.currentTarget.checked)
                        : undefined
                    }
                  />
                  <span>{opt.label}</span>
                </label>
              ))}
            </div>
          </div>

          {skillOptions.length > 0 ? (
            <label className="composer-control">
              <span>技能</span>
              <select
                id="skill-select"
                className="rwb-select"
                value={selectedSkill}
                onChange={(e) => onSelectSkill?.(e.currentTarget.value)}
              >
                {!skillOptions.some((opt) => opt.value === '') ? <option value="">不使用技能</option> : null}
                {skillOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>
          ) : null}

          <input
            className="rwb-input composer-slash-search"
            type="search"
            data-slash-search=""
            placeholder="搜索 / 指令或技能"
            value={slashFilter}
            onChange={(e) => {
              const val = e.currentTarget.value;
              setSlashFilter(val);
              onSlashSearch?.(val);
            }}
          />
        </div>

        {(effectiveSlashOpen || tabbitMenuOpen || clawCommandsOpen) && (
          <div className="composer-menus">
            {effectiveSlashOpen && visibleSlashItems.length > 0 ? (
              <div id="slash-options" className="composer-menu-panel" role="listbox" aria-label="指令列表">
                {visibleSlashItems.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className="composer-menu-item"
                    data-slash-command={item.command || item.id}
                    data-skill-shortcut={item.id}
                    onClick={onSelectSkill ? () => onSelectSkill(item.id, item.command) : undefined}
                  >
                    <strong>{item.label}</strong>
                    {item.description ? <span className="rwb-muted">{item.description}</span> : null}
                  </button>
                ))}
              </div>
            ) : null}

            {tabbitMenuOpen && tabbitItems.length > 0 ? (
              <div id="tabbit-options" className="composer-menu-panel" role="listbox" aria-label="@ 上下文引用">
                {tabbitItems.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className="composer-menu-item"
                    data-tabbit-item={item.id}
                    data-tabbit-select={item.id}
                  >
                    <strong>{item.label}</strong>
                    {item.description ? <span className="rwb-muted">{item.description}</span> : null}
                  </button>
                ))}
              </div>
            ) : null}

            {clawCommandsOpen ? (
              <div id="claw-composer-menu" className="composer-menu-panel" role="listbox" aria-label="Claw 指令">
                <div className="composer-menu-bar">
                  {clawCommandView !== 'root' ? (
                    <button type="button" className="rwb-btn rwb-btn-ghost" data-cm-back="">
                      返回
                    </button>
                  ) : null}
                  <input
                    id="composer-command-search"
                    type="search"
                    className="rwb-input"
                    placeholder="筛选指令、技能或模型…"
                    defaultValue={clawCommandQuery}
                  />
                  <button type="button" className="rwb-btn rwb-btn-ghost" data-cm-done="">
                    完成
                  </button>
                </div>
                {clawCommandItems.map((item, idx) => (
                  <button
                    key={item.id}
                    id={`composer-command-${idx}`}
                    type="button"
                    className="composer-menu-item"
                    data-cm-row={String(idx)}
                    data-claw-command={item.id}
                    disabled={Boolean(item.disabled)}
                  >
                    <strong>{item.label}</strong>
                    {item.description ? <span className="rwb-muted">{item.description}</span> : null}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        )}

        {attachments.length > 0 ? (
          <div className="composer-attachments">
            {attachments.map((att) => (
              <div key={att.id} className="composer-attachment-chip">
                <ShellIcon name="document" />
                <span>{att.name}</span>
                {att.sizeLabel ? <span className="rwb-muted">{att.sizeLabel}</span> : null}
                <button
                  type="button"
                  className="rwb-icon-btn"
                  aria-label={`移除 ${att.name}`}
                  data-remove-attachment={att.id}
                  onClick={onRemoveAttachment ? () => onRemoveAttachment(att.id) : undefined}
                >
                  <ShellIcon name="close" />
                </button>
              </div>
            ))}
          </div>
        ) : null}

        <div className="composer-input-wrap">
          <textarea
            id="prompt"
            key={accountNamespace}
            ref={promptRef}
            className="composer-prompt"
            rows={3}
            placeholder="输入研究问题、标的代码、/ 指令或粘贴研报截图..."
            defaultValue={draft}
            onCompositionStart={() => {
              isComposingRef.current = true;
            }}
            onCompositionEnd={(e) => {
              isComposingRef.current = false;
              onPromptChange?.(e.currentTarget.value);
            }}
            onInput={(e) => {
              if (!isComposingRef.current) {
                onPromptChange?.(e.currentTarget.value);
              }
            }}
            onKeyDown={handleTextareaKeyDown}
          />
        </div>

        <div className="composer-footer">
          <div className="composer-footer-left">
            <input
              id="file-input"
              ref={fileInputRef}
              type="file"
              multiple
              hidden
              onChange={(e) => {
                if (e.currentTarget.files?.length) {
                  onUploadFiles?.(e.currentTarget.files);
                }
              }}
            />
            {page === 'claw' ? (
              <Button
                type="button"
                variant="ghost"
                id="composer-add"
                data-cm-open="root"
                disabled={Boolean(busy)}
                aria-expanded={clawCommandsOpen}
                aria-controls="claw-composer-menu"
              >
                <ShellIcon name="plus" />
                <span>添加或指令</span>
              </Button>
            ) : (
              <Button
                type="button"
                variant="ghost"
                id="composer-add"
                data-upload=""
                disabled={Boolean(busy)}
                onClick={
                  onUploadFiles
                    ? () => {
                        fileInputRef.current?.click();
                      }
                    : undefined
                }
              >
                <ShellIcon name="plus" />
                <span>上传文件</span>
              </Button>
            )}
            <Button
              type="button"
              variant="ghost"
              id="composer-model"
              data-cm-open={page === 'claw' ? 'models' : undefined}
              disabled={Boolean(busy)}
            >
              <ShellIcon name="sliders" />
              <span>{modelOptions.find((m) => m.value === model)?.label || model}</span>
            </Button>
          </div>

          <div className="composer-footer-right">
            {streaming ? (
              <Button
                type="button"
                variant="danger"
                data-cancel=""
                onClick={onCancel ? () => onCancel() : undefined}
              >
                <ShellIcon name="stop" />
                <span>停止生成</span>
              </Button>
            ) : null}
            <Button type="submit" variant="primary" disabled={sendDisabled}>
              <ShellIcon name="arrowUp" />
              <span>发送</span>
            </Button>
          </div>
        </div>
      </form>
      </div>
    </section>
  );
}
