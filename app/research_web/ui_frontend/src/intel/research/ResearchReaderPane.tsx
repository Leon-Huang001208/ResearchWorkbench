import type { RefObject } from 'react';
import { Button, StateView, StatusBanner } from '../../components';
import { ShellIcon } from '../../icons';
import { sanitizeHref } from '../../workspace-utils';
import { handoffToFinGPT, handoffToLogicIntake } from '../intel-handoffs';
import { formatByteSize } from '../intel-shared';
import { ResearchDocQaPanel } from './ResearchDocQaPanel';
import { ResearchStructuredBody } from './ResearchStructuredBody';
import {
  buildResearchDocHarnessPrompt,
  formatDocDate,
  type ResearchDocDetail,
  type ResearchDocItem,
  type ResearchDocqaTurn,
} from './research-types';

export interface ResearchReaderPaneProps {
  selectedDoc: ResearchDocItem | null;
  selectedIndex: number;
  filteredDocsCount: number;
  featuredDocs: ResearchDocItem[];
  activeFeedLoading: boolean;
  hasActiveFeedData: boolean;
  activeDetail: ResearchDocDetail | null;
  detailLoading: boolean;
  copiedDocId: string | null;
  readerScrollRef: RefObject<HTMLDivElement | null>;
  docqaOpen: boolean;
  docqaInput: string;
  docqaLoading: boolean;
  docqaError: string | null;
  docqaHistory: ResearchDocqaTurn[];
  onSelectDoc: (docId: string | null) => void;
  onStepDoc: (delta: number) => void;
  onToggleDocqa: () => void;
  onDocqaInputChange: (next: string) => void;
  onAskDocqa: (attachId: string, question: string) => void;
  onCopySummary: (doc: ResearchDocItem) => void;
}

export function ResearchReaderPane({
  selectedDoc,
  selectedIndex,
  filteredDocsCount,
  featuredDocs,
  activeFeedLoading,
  hasActiveFeedData,
  activeDetail,
  detailLoading,
  copiedDocId,
  readerScrollRef,
  docqaOpen,
  docqaInput,
  docqaLoading,
  docqaError,
  docqaHistory,
  onSelectDoc,
  onStepDoc,
  onToggleDocqa,
  onDocqaInputChange,
  onAskDocqa,
  onCopySummary,
}: ResearchReaderPaneProps) {
  if (!selectedDoc) {
    return (
      <aside className="rwb-res-reader-pane" aria-label="研究文档精读区">
        <div className="rwb-res-reader-scroll" ref={readerScrollRef}>
          <div className="rwb-res-featured">
            <div className="rwb-res-featured-head">
              <div className="rwb-res-featured-head-left">
                <div className="rwb-res-featured-title-row">
                  <h2>重点精选</h2>
                  <span className="rwb-res-mono rwb-res-featured-count">
                    {featuredDocs.length} 篇
                  </span>
                </div>
              </div>
              <span className="rwb-res-featured-hint">
                点击左侧文档或以下精选进入精读 · 支持 j / k 切篇
              </span>
            </div>
            {activeFeedLoading && !hasActiveFeedData ? (
              <div className="rwb-news-skeleton-list" aria-hidden="true">
                {[0, 1, 2, 3, 4].map((idx) => (
                  <div key={idx} className="rwb-news-skeleton-card">
                    <div className="rwb-news-skeleton-meta">
                      <span className="rwb-skel rwb-skel-num" />
                      <span className="rwb-skel rwb-skel-badge is-short" />
                    </div>
                    <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
                    <div className="rwb-skel rwb-skel-line is-short" />
                  </div>
                ))}
              </div>
            ) : featuredDocs.length ? (
              <ol className="rwb-res-featured-list">
                {featuredDocs.map((doc, idx) => (
                  <li
                    key={doc.id}
                    role="button"
                    tabIndex={0}
                    className="rwb-res-featured-item"
                    onClick={() => onSelectDoc(doc.id)}
                    onKeyDown={(ev) => {
                      if (ev.key === 'Enter' || ev.key === ' ') {
                        ev.preventDefault();
                        onSelectDoc(doc.id);
                      }
                    }}
                  >
                    <span className="rwb-res-featured-num">
                      {String(idx + 1).padStart(2, '0')}
                    </span>
                    <div className="rwb-res-featured-body">
                      <div className="rwb-res-featured-tags">
                        {doc.is_holding ? (
                          <span
                            className="rwb-res-holding-badge"
                            data-res-holding-badge="true"
                            data-tooltip="命中当前策略持仓股"
                          >
                            持仓
                          </span>
                        ) : null}
                        <span className={`rwb-res-type-badge is-${doc.tab_key}`}>
                          {doc.doc_type}
                        </span>
                        {doc.is_watchlist ? (
                          <span
                            className="rwb-res-wl-star"
                            data-tooltip="自选标的"
                            aria-label="自选标的"
                          >
                            <ShellIcon name="star" />
                          </span>
                        ) : null}
                        {doc.has_pdf ? <span className="rwb-res-pdf-tag">PDF</span> : null}
                        <span className="rwb-res-featured-src">{doc.source || '—'}</span>
                        {doc.stock_code ? (
                          <span className="rwb-res-mono rwb-res-featured-code">
                            {doc.stock_name ? `${doc.stock_name} ` : ''}
                            {doc.stock_code}
                          </span>
                        ) : null}
                      </div>
                      <h3 data-tooltip={doc.title}>{doc.title}</h3>
                      {doc.summary ? <p>{doc.summary}</p> : null}
                    </div>
                    <span className="rwb-res-featured-arrow" aria-hidden="true">
                      <ShellIcon name="chevronRight" />
                    </span>
                  </li>
                ))}
              </ol>
            ) : (
              <StateView variant="empty" title="暂无重点精选">
                <p>可刷新数据或输入证券代码回车定向检索。</p>
              </StateView>
            )}
          </div>
        </div>
      </aside>
    );
  }

  const toolbarAtt = activeDetail?.attachments?.[0] || null;
  const toolbarPdfHref = sanitizeHref(
    toolbarAtt?.download_url || toolbarAtt?.url || activeDetail?.pdf_url || undefined,
  );
  const hasPdfAction = Boolean(selectedDoc.has_pdf && toolbarPdfHref);
  const originalHref = sanitizeHref(
    activeDetail?.pdf_url || activeDetail?.url || selectedDoc.url || undefined,
  );

  const primaryAtt = activeDetail?.attachments?.[0] || null;
  const rawPdfHref = sanitizeHref(primaryAtt?.url || activeDetail?.pdf_url || undefined);
  const isInlinePdf = Boolean(
    rawPdfHref && rawPdfHref.startsWith('/api/research/discovery/research-docs/pdf/preview'),
  );
  const downloadHref = sanitizeHref(
    primaryAtt?.download_url ||
      (isInlinePdf && rawPdfHref ? `${rawPdfHref}&download=1` : undefined),
  );
  const analystsText = activeDetail?.analysts?.length
    ? activeDetail.analysts.join('、')
    : activeDetail?.author || '';

  return (
    <aside className="rwb-res-reader-pane" aria-label="研究文档精读区">
      <div className="rwb-res-reader-shell">
        <div className="rwb-res-reader-toolbar rwb-res-reader-toolbar-slim">
          <div className="rwb-res-reader-nav-left">
            <button
              type="button"
              className="rwb-res-back-pill"
              data-tooltip="返回重点精选（Esc）"
              onClick={() => onSelectDoc(null)}
            >
              <ShellIcon name="chevronLeft" className="rwb-res-btn-ico" />
              <span>精选</span>
            </button>
            {selectedIndex >= 0 && filteredDocsCount > 1 ? (
              <div className="rwb-res-reader-stepper" role="group" aria-label="切换上下篇文档">
                <button
                  type="button"
                  className="rwb-res-step-btn"
                  aria-label="上一篇文档"
                  data-tooltip="上一篇（k / ↑）"
                  onClick={() => onStepDoc(-1)}
                >
                  <ShellIcon name="chevronLeft" />
                </button>
                <span className="rwb-res-stepper-val rwb-res-mono">
                  {selectedIndex + 1} / {filteredDocsCount}
                </span>
                <button
                  type="button"
                  className="rwb-res-step-btn"
                  aria-label="下一篇文档"
                  data-tooltip="下一篇（j / ↓）"
                  onClick={() => onStepDoc(1)}
                >
                  <ShellIcon name="chevronRight" />
                </button>
              </div>
            ) : null}
          </div>

          <div className="rwb-res-reader-actions">
            {hasPdfAction && toolbarPdfHref ? (
              <a
                href={toolbarPdfHref}
                target="_blank"
                rel="noopener noreferrer"
                className="rwb-res-ext-link"
                data-tooltip="打开原版 PDF"
              >
                <span>PDF</span>
              </a>
            ) : null}
            {selectedDoc.detail_kind === 'zhiqiu_report' && activeDetail?.attach_obj_id ? (
              <Button
                variant="ghost"
                size="sm"
                className="rwb-res-cta-btn rwb-res-docqa-toggle"
                pressed={docqaOpen}
                data-res-docqa-toggle=""
                data-tooltip="直接针对当前 PDF 原件向知丘 DocQA 提问"
                onClick={onToggleDocqa}
              >
                <span>DocQA</span>
              </Button>
            ) : null}
            <Button
              variant="ghost"
              size="sm"
              className="rwb-res-cta-btn"
              data-logic-intake-handoff={selectedDoc.id}
              data-tooltip="送入逻辑拆解（Logic OS）"
              onClick={() => {
                const detailSections = (activeDetail?.sections || [])
                  .slice(0, 6)
                  .map((s) => `${s.title}\n${s.text}`)
                  .join('\n\n');
                handoffToLogicIntake({
                  title: activeDetail?.title || selectedDoc.title,
                  text:
                    [
                      activeDetail?.body,
                      detailSections,
                      selectedDoc.summary,
                      selectedDoc.body_preview,
                    ]
                      .map((p) => String(p || '').trim())
                      .filter(Boolean)
                      .join('\n\n') || selectedDoc.title,
                  source_label:
                    [selectedDoc.broker || selectedDoc.source, selectedDoc.doc_type]
                      .filter(Boolean)
                      .join(' · ') || '研究洞察',
                  evidence_tier: 'L2',
                  doc_date: selectedDoc.published_at || undefined,
                  target_symbol: selectedDoc.stock_code || undefined,
                });
              }}
            >
              <ShellIcon name="layers" />
              <span>入逻辑库</span>
            </Button>
            <Button
              variant="secondary"
              size="sm"
              className="rwb-res-cta-btn"
              data-res-reader-ai="true"
              data-tooltip="带入 FinGPT 深度解读（不自动发送）"
              onClick={() =>
                handoffToFinGPT({
                  prompt: buildResearchDocHarnessPrompt(selectedDoc, activeDetail),
                  title: selectedDoc.title,
                  toastPrefix: '已带入 FinGPT 解读',
                })
              }
            >
              <ShellIcon name="spark" className="rwb-res-btn-ico" />
              <span>AI 解读</span>
            </Button>
            {originalHref ? (
              <a
                href={originalHref}
                target="_blank"
                rel="noopener noreferrer"
                className="rwb-res-ext-link"
                data-tooltip="在新标签页打开原始文档"
              >
                <span>原文 ↗</span>
              </a>
            ) : null}
            <button
              type="button"
              className="rwb-res-copy-icon-btn"
              aria-label={copiedDocId === selectedDoc.id ? '已复制摘要' : '复制标题与摘要'}
              data-tooltip={copiedDocId === selectedDoc.id ? '已复制摘要' : '复制标题与核心摘要'}
              onClick={() => onCopySummary(selectedDoc)}
            >
              {copiedDocId === selectedDoc.id ? (
                <ShellIcon name="check" className="rwb-res-btn-ico" />
              ) : (
                <ShellIcon name="copy" className="rwb-res-btn-ico" />
              )}
            </button>
          </div>
        </div>

        <div className="rwb-res-reader-scroll" ref={readerScrollRef}>
          <article
            className={`rwb-res-reader${isInlinePdf ? ' is-pdf-mode' : ''}`}
            key={selectedDoc.id}
          >
            <header className="rwb-res-reader-header">
              <div className="rwb-res-reader-eyebrow">
                {selectedDoc.is_holding ? (
                  <span
                    className="rwb-res-holding-badge"
                    data-res-holding-badge="true"
                    data-tooltip="命中当前策略持仓股"
                  >
                    持仓
                  </span>
                ) : null}
                <span className={`rwb-res-type-badge is-${selectedDoc.tab_key}`}>
                  {selectedDoc.doc_type}
                </span>
                {selectedDoc.is_watchlist ? (
                  <span className="rwb-res-wl-pill">
                    <ShellIcon name="star" />
                    自选
                  </span>
                ) : null}
                {selectedDoc.has_pdf ? <span className="rwb-res-pdf-tag">PDF</span> : null}
                {selectedDoc.stock_code ? (
                  <a
                    href={`#/assets?asset=${encodeURIComponent(selectedDoc.stock_code)}`}
                    className="rwb-res-reader-stock-pill"
                    data-tooltip={`前往 ${selectedDoc.stock_name || selectedDoc.stock_code} 标的终端`}
                  >
                    {selectedDoc.stock_name ? <span>{selectedDoc.stock_name}</span> : null}
                    <span className="rwb-res-mono">{selectedDoc.stock_code}</span>
                    <span aria-hidden="true">↗</span>
                  </a>
                ) : null}
              </div>

              <h2 className="rwb-res-reader-title">{selectedDoc.title}</h2>

              <div className="rwb-res-reader-meta">
                <span>{selectedDoc.source || '—'}</span>
                {analystsText ? (
                  <>
                    <span className="rwb-res-meta-dot" aria-hidden="true">·</span>
                    <span>{analystsText}</span>
                  </>
                ) : null}
                {selectedDoc.status_label && selectedDoc.status_label !== selectedDoc.doc_type ? (
                  <>
                    <span className="rwb-res-meta-dot" aria-hidden="true">·</span>
                    <span>{selectedDoc.status_label}</span>
                  </>
                ) : null}
                {selectedDoc.pages ? (
                  <>
                    <span className="rwb-res-meta-dot" aria-hidden="true">·</span>
                    <span className="rwb-res-mono">
                      {selectedDoc.pages} {selectedDoc.tab_key === 'quant' ? '次引用' : '页'}
                    </span>
                  </>
                ) : null}
                <span className="rwb-res-meta-dot" aria-hidden="true">·</span>
                <span className="rwb-res-mono">{formatDocDate(selectedDoc.published_at)}</span>
              </div>
            </header>

            {selectedDoc.summary ? (
              <div className="rwb-res-summary-box">
                <div className="rwb-res-summary-head">
                  <span className="rwb-res-summary-label">核心摘要</span>
                </div>
                <p>{selectedDoc.summary}</p>
              </div>
            ) : null}

            {docqaOpen &&
            selectedDoc.detail_kind === 'zhiqiu_report' &&
            activeDetail?.attach_obj_id ? (
              <ResearchDocQaPanel
                attachObjId={activeDetail.attach_obj_id}
                input={docqaInput}
                loading={docqaLoading}
                error={docqaError}
                history={docqaHistory}
                onInputChange={onDocqaInputChange}
                onAsk={onAskDocqa}
              />
            ) : null}

            {isInlinePdf && rawPdfHref ? (
              <section className="rwb-res-pdf-viewer" aria-label="原版 PDF 在线阅读器">
                <div className="rwb-res-pdf-bar">
                  <div className="rwb-res-pdf-info">
                    <ShellIcon name="fileText" className="rwb-res-btn-ico" />
                    <strong className="rwb-res-pdf-name">
                      {primaryAtt?.filename || `${selectedDoc.title}.pdf`}
                    </strong>
                    {primaryAtt?.size_bytes ? (
                      <span className="rwb-res-mono rwb-res-pdf-meta">
                        {formatByteSize(primaryAtt.size_bytes)}
                      </span>
                    ) : null}
                    {primaryAtt?.pages || selectedDoc.pages ? (
                      <span className="rwb-res-mono rwb-res-pdf-meta">
                        · {primaryAtt?.pages || selectedDoc.pages} 页
                      </span>
                    ) : null}
                  </div>
                  <div className="rwb-res-pdf-actions">
                    <a
                      href={rawPdfHref}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="rwb-res-pdf-act-link"
                      data-tooltip="在新标签页全屏阅读 PDF"
                    >
                      新标签打开 ↗
                    </a>
                    {downloadHref ? (
                      <a
                        href={downloadHref}
                        download={primaryAtt?.filename || undefined}
                        className="rwb-res-pdf-act-link is-primary"
                        data-tooltip="下载原版 PDF 到本地"
                      >
                        下载 PDF
                      </a>
                    ) : null}
                  </div>
                </div>
                <iframe
                  src={`${rawPdfHref}#toolbar=1&navpanes=0&view=FitH`}
                  className="rwb-res-pdf-frame"
                  title={`${selectedDoc.title} 原版 PDF 预览`}
                />
              </section>
            ) : activeDetail?.attachments?.length ? (
              <div className="rwb-opinion-detail-list rwb-res-att-list">
                {activeDetail.attachments.map((att, idx) => {
                  const attHref = sanitizeHref(att.url || undefined);
                  const attDownloadHref = sanitizeHref(att.download_url || undefined);
                  return (
                    <div key={idx} className="rwb-opinion-detail-card">
                      <strong>{att.filename || `研报附件 ${idx + 1}`}</strong>
                      <p>
                        {formatByteSize(att.size_bytes) || 'PDF 附件'}
                        {attHref ? (
                          <>
                            {' · '}
                            <a href={attHref} target="_blank" rel="noopener noreferrer">
                              打开 PDF ↗
                            </a>
                          </>
                        ) : null}
                        {attDownloadHref && attDownloadHref !== attHref ? (
                          <>
                            {' · '}
                            <a href={attDownloadHref} download={att.filename || undefined}>
                              下载
                            </a>
                          </>
                        ) : null}
                      </p>
                    </div>
                  );
                })}
              </div>
            ) : null}

            {isInlinePdf && activeDetail?.attachments && activeDetail.attachments.length > 1 ? (
              <div className="rwb-opinion-detail-list rwb-res-att-list">
                {activeDetail.attachments.slice(1).map((att, idx) => {
                  const attHref = sanitizeHref(att.url || undefined);
                  return (
                    <div key={idx} className="rwb-opinion-detail-card">
                      <strong>{att.filename || `附加 PDF ${idx + 2}`}</strong>
                      <p>
                        {formatByteSize(att.size_bytes) || 'PDF 附件'}
                        {attHref ? (
                          <>
                            {' · '}
                            <a href={attHref} target="_blank" rel="noopener noreferrer">
                              打开 PDF ↗
                            </a>
                          </>
                        ) : null}
                      </p>
                    </div>
                  );
                })}
              </div>
            ) : null}

            <div className="rwb-res-reader-content">
              {detailLoading ? (
                <div
                  className="rwb-inline-skel-rows"
                  role="status"
                  aria-label="正在读取文档正文与解析章节"
                >
                  <div className="rwb-skel-bar is-title is-w2" />
                  <div className="rwb-skel-bar is-line" />
                  <div className="rwb-skel-bar is-line" />
                  <div className="rwb-skel-bar is-line is-short" />
                  <div className="rwb-skel-detail-block">
                    <div className="rwb-skel-bar is-title is-w1" />
                    <div className="rwb-skel-bar is-line" />
                    <div className="rwb-skel-bar is-line is-short" />
                  </div>
                </div>
              ) : (
                <>
                  {activeDetail?.note ? (
                    <StatusBanner tone="info">{activeDetail.note}</StatusBanner>
                  ) : null}
                  {activeDetail?.sections?.length ? (
                    <div className="rwb-res-sections">
                      {activeDetail.sections.map((sec, idx) => (
                        <section key={`${sec.title}-${idx}`} className="rwb-res-section-card">
                          <h4 className="rwb-res-section-title">{sec.title}</h4>
                          {sec.text ? (
                            <ResearchStructuredBody text={sec.text} />
                          ) : (
                            <p className="muted small">—</p>
                          )}
                        </section>
                      ))}
                    </div>
                  ) : null}
                  {activeDetail?.body ? (
                    <ResearchStructuredBody text={activeDetail.body} className="rwb-res-body-text" />
                  ) : null}
                </>
              )}
            </div>
          </article>
        </div>
      </div>
    </aside>
  );
}
