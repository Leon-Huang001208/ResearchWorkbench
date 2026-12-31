import React from 'react';
import { Button, StatusBanner } from '../../components';
import { ShellIcon } from '../../icons';
import { SafeMarkdown, sanitizeHref } from '../../workspace-utils';
import type { IntelDetailDrawerModel } from '../../workspace-types';
import { handoffToLogicIntake } from '../intel-handoffs';
import { safeExternalProps } from '../intel-shared';

export function IntelDetailDrawer({
  detail,
  onClose,
  onRetry,
  onHandoff,
}: {
  detail: IntelDetailDrawerModel;
  onClose: () => void;
  onRetry: () => void;
  onHandoff?: (id: string) => void;
}) {
  const safeSourceUrl = sanitizeHref(detail.sourceUrl);
  return (
    <aside
      className="intel-detail"
      aria-label={detail.kind === 'report' ? '研报详情' : '事件详情'}
    >
      <header className="intel-detail-header">
        <strong id="intel-detail-title" tabIndex={-1}>
          {detail.kind === 'report' ? '研报阅读' : '事件与证据'}
        </strong>
        <div className="button-row">
          <Button
            variant="ghost"
            size="sm"
            data-logic-intake-handoff={detail.id}
            onClick={() => {
              const bodyParts = [
                detail.summary,
                detail.explanation,
                detail.fullContentMarkdown,
                ...(detail.articles || []).slice(0, 3).map((a) => a.content || a.originalContent || ''),
              ]
                .map((p) => String(p || '').trim())
                .filter(Boolean);
              handoffToLogicIntake({
                title: detail.title,
                text: bodyParts.join('\n\n') || detail.title,
                source_label:
                  detail.sourceLabel ||
                  detail.metaTags?.[0] ||
                  (detail.kind === 'report' ? '研报详情' : '事件情报'),
                evidence_tier: 'L2',
                doc_date: detail.timeLabel,
              });
            }}
          >
            <ShellIcon name="layers" />
            <span>送入逻辑拆解</span>
          </Button>
          <Button
            variant="ghost"
            size="sm"
            data-intel-handoff={detail.id}
            onClick={() => onHandoff?.(detail.id)}
          >
            深入研究
          </Button>
          <Button
            variant="ghost"
            size="sm"
            data-intel-action="close"
            aria-label="关闭详情"
            onClick={onClose}
          >
            关闭 <ShellIcon name="close" />
          </Button>
        </div>
      </header>
      <div className="intel-detail-body">
        {detail.loading ? (
          <div className="rwb-inline-skel-rows" role="status" aria-label="正在读取详情与原文依据">
            <div className="rwb-skel-bar is-hero-title" />
            <div className="rwb-skel-bar is-line" />
            <div className="rwb-skel-bar is-line" />
            <div className="rwb-skel-bar is-line is-short" />
          </div>
        ) : null}
        {detail.error ? (
          <StatusBanner
            tone="danger"
            actions={
              <Button size="sm" variant="secondary" data-intel-action="detail-retry" onClick={onRetry}>
                重试详情
              </Button>
            }
          >
            {detail.error}
          </StatusBanner>
        ) : null}
        <div className="intel-item-meta">
          {(detail.metaTags || []).map((tagText, idx) => (
            <span key={`${tagText}-${idx}`} className="intel-tag">
              {tagText}
            </span>
          ))}
          {detail.timeLabel ? <time>{detail.timeLabel}</time> : null}
        </div>
        <h2>{detail.title}</h2>
        {detail.summary ? <p>{detail.summary}</p> : null}
        {safeSourceUrl ? (
          <a
            className="intel-source-link"
            href={safeSourceUrl}
            {...safeExternalProps(safeSourceUrl)}
          >
            {detail.sourceLabel || '查看原文'} ↗
          </a>
        ) : null}
        {detail.explanation ? (
          <section className="intel-detail-section">
            <h3>已有解读</h3>
            <p>{detail.explanation}</p>
          </section>
        ) : null}
        {(detail.extractions || []).map((ext, idx) => (
          <section key={`${ext.label}-${idx}`} className="intel-detail-section">
            <h3>{ext.label}</h3>
            {ext.items.map((item, i) => (
              <div key={i} className="intel-evidence">
                <p>{item.text}</p>
                {item.quote ? <blockquote>{item.quote}</blockquote> : null}
              </div>
            ))}
          </section>
        ))}
        {(detail.sections || []).map((sec, idx) => (
          <details key={`${sec.title}-${idx}`} className="intel-detail-section">
            <summary>
              <strong>{sec.title}</strong>{' '}
              {sec.statusLabel ? <span className="intel-tag">{sec.statusLabel}</span> : null}
            </summary>
            <div className="intel-document">
              {sec.summary ? <p>{sec.summary}</p> : null}
              {sec.topics?.length ? (
                <div className="intel-item-meta">
                  {sec.topics.map((topic, tIdx) => (
                    <span key={`${topic}-${tIdx}`} className="intel-tag">
                      {topic}
                    </span>
                  ))}
                </div>
              ) : null}
              {(sec.points || []).map((pt, pIdx) => (
                <div key={pIdx} className="intel-evidence">
                  <p>{pt.text}</p>
                  {pt.quote ? <blockquote>{pt.quote}</blockquote> : null}
                </div>
              ))}
              {sec.risks?.length ? (
                <div>
                  <h4>风险与不确定性</h4>
                  {sec.risks.map((risk, rIdx) => (
                    <p key={rIdx}>{risk}</p>
                  ))}
                </div>
              ) : null}
              {sec.markdown ? <SafeMarkdown content={sec.markdown} /> : null}
              {!sec.summary && !sec.points?.length && !sec.markdown ? (
                <p className="muted">本章节尚无分析结果。</p>
              ) : null}
            </div>
            {sec.original ? (
              <details>
                <summary>本章节原文</summary>
                <p>{sec.original}</p>
              </details>
            ) : null}
          </details>
        ))}
        {detail.kind === 'event' ? (
          <section className="intel-detail-section">
            <h3>原始报道 · {(detail.articles || []).length} 篇</h3>
            {detail.articles?.length ? (
              detail.articles.map((art, idx) => {
                const artHref = sanitizeHref(art.url);
                return (
                  <article key={idx} className="intel-evidence">
                    <div className="intel-item-meta">
                      <span>{art.source || '原始来源'}</span>
                      {art.receivedAt ? <time>{art.receivedAt}</time> : null}
                    </div>
                    {artHref ? (
                      <a className="intel-source-link" href={artHref} {...safeExternalProps(artHref)}>
                        查看原文 ↗
                      </a>
                    ) : null}
                    {art.content ? <p>{art.content}</p> : null}
                    {art.originalContent && art.originalContent !== art.content ? (
                      <details>
                        <summary>展开完整原文</summary>
                        <p>{art.originalContent}</p>
                      </details>
                    ) : null}
                  </article>
                );
              })
            ) : (
              <p className="muted">暂无原始报道。</p>
            )}
          </section>
        ) : null}
        {detail.revisions?.length ? (
          <details className="intel-detail-section">
            <summary>版本记录 · {detail.revisions.length}</summary>
            {detail.revisions.map((rev, idx) => (
              <div key={idx} className="intel-evidence">
                <span className="intel-tag">版本 {String(rev.revision ?? '待核实')}</span>
                {rev.reason ? <p>{rev.reason}</p> : null}
                {rev.updatedAt ? <span className="muted small">{rev.updatedAt}</span> : null}
              </div>
            ))}
          </details>
        ) : null}
        {detail.fullContentMarkdown ? (
          <details className="intel-detail-section" open={!detail.sections?.length}>
            <summary>完整报告原文</summary>
            <div className="intel-document">
              <SafeMarkdown content={detail.fullContentMarkdown} />
            </div>
          </details>
        ) : null}
      </div>
    </aside>
  );
}
