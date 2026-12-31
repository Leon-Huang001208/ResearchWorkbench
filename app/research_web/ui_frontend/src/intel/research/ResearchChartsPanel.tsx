import { Button, GlassModal, StateView, StatusBanner } from '../../components';
import { ShellIcon } from '../../icons';
import { handoffToFinGPT } from '../intel-handoffs';
import {
  buildResearchChartHarnessPrompt,
  formatDocDate,
  type ResearchChartItem,
  type ResearchChartsPayload,
  type ResearchExcelFeedback,
} from './research-types';

export interface ResearchChartsPanelProps {
  chartsData: ResearchChartsPayload | null;
  chartsLoading: boolean;
  chartsError: string | null;
  chartItems: ResearchChartItem[];
  selectedChart: ResearchChartItem | null;
  selectedChartIndex: number;
  chartLightboxOpen: boolean;
  excelDownloadingId: string | null;
  excelFeedback: ResearchExcelFeedback | null;
  onSelectChart: (picId: string) => void;
  onStepChart: (delta: number) => void;
  onRetry: () => void;
  onResetDefaultTopic: () => void;
  onSetLightboxOpen: (open: boolean) => void;
  onDownloadExcel: (chart: ResearchChartItem) => void;
  onOpenSourceReport: (chart: ResearchChartItem) => void;
}

export function ResearchChartsPanel({
  chartsData,
  chartsLoading,
  chartsError,
  chartItems,
  selectedChart,
  selectedChartIndex,
  chartLightboxOpen,
  excelDownloadingId,
  excelFeedback,
  onSelectChart,
  onStepChart,
  onRetry,
  onResetDefaultTopic,
  onSetLightboxOpen,
  onDownloadExcel,
  onOpenSourceReport,
}: ResearchChartsPanelProps) {
  return (
    <>
      <div className="rwb-res-split is-charts" data-res-charts-view="true">
        <div className="rwb-res-list-pane rwb-res-chart-gallery-pane">
          <div className="rwb-res-list-scroll">
            {chartsLoading && !chartItems.length ? (
              <div className="rwb-res-chart-grid" role="status" aria-label="正在语义检索研报图表">
                {[0, 1, 2, 3, 4, 5].map((idx) => (
                  <div key={idx} className="rwb-res-chart-skel-card" aria-hidden="true">
                    <div className="rwb-skel rwb-res-chart-skel-img" />
                    <div className="rwb-skel rwb-skel-title is-w2" />
                    <div className="rwb-skel rwb-skel-line is-short" />
                  </div>
                ))}
              </div>
            ) : chartsError ? (
              <StateView
                variant="error"
                title="研报图表检索失败"
                action={
                  <Button size="sm" variant="secondary" onClick={onRetry}>
                    重试
                  </Button>
                }
              >
                <p>{chartsError}</p>
              </StateView>
            ) : !chartItems.length ? (
              <StateView
                variant="empty"
                title="未找到匹配的研报图表"
                action={
                  <Button size="sm" variant="secondary" onClick={onResetDefaultTopic}>
                    查看 AI算力 图集
                  </Button>
                }
              >
                <p>{chartsData?.note || '请在上方搜索框输入行业、指标或公司关键词回车检索。'}</p>
              </StateView>
            ) : (
              <ul className="rwb-res-chart-grid" aria-label="研报图表画廊">
                {chartItems.map((chart) => {
                  const isSelected = selectedChart?.pic_id === chart.pic_id;
                  return (
                    <li
                      key={chart.pic_id}
                      className={`rwb-res-chart-card${isSelected ? ' is-selected' : ''}`}
                    >
                      <button
                        type="button"
                        className="rwb-res-chart-card-btn"
                        aria-pressed={isSelected}
                        onClick={() => onSelectChart(chart.pic_id)}
                      >
                        <div className="rwb-res-chart-thumb-wrap">
                          <img
                            src={chart.preview_url}
                            alt={chart.title}
                            loading="lazy"
                            className="rwb-res-chart-thumb"
                          />
                        </div>
                        <div className="rwb-res-chart-card-body">
                          <div className="rwb-res-chart-card-title">{chart.title}</div>
                          <div className="rwb-res-chart-card-meta">
                            <span>{chart.org}</span>
                            <span className="rwb-res-mono">{formatDocDate(chart.published_at)}</span>
                          </div>
                        </div>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>

        <aside className="rwb-res-reader-pane" aria-label="研报图表高清精览区">
          {!selectedChart ? (
            <div className="rwb-res-reader-scroll">
              <StateView variant="empty" title="选择左侧研报图表查看高清原图">
                <p>支持点击放大灯箱、一键下载原始 Excel 数据表，以及溯源打开原卖方研报 PDF。</p>
              </StateView>
            </div>
          ) : (
            <div className="rwb-res-reader-shell">
              <div className="rwb-res-reader-toolbar">
                <div className="rwb-res-reader-nav-left">
                  {chartItems.length > 1 ? (
                    <div className="rwb-res-reader-stepper" role="group" aria-label="切换上下张图表">
                      <button
                        type="button"
                        className="rwb-res-step-btn"
                        aria-label="上一张图表"
                        data-tooltip="上一张（k / ←）"
                        onClick={() => onStepChart(-1)}
                      >
                        <ShellIcon name="chevronLeft" />
                      </button>
                      <span className="rwb-res-stepper-val rwb-res-mono">
                        {selectedChartIndex + 1} / {chartItems.length}
                      </span>
                      <button
                        type="button"
                        className="rwb-res-step-btn"
                        aria-label="下一张图表"
                        data-tooltip="下一张（j / →）"
                        onClick={() => onStepChart(1)}
                      >
                        <ShellIcon name="chevronRight" />
                      </button>
                    </div>
                  ) : null}
                </div>
                <div className="rwb-res-reader-actions">
                  <Button
                    variant="secondary"
                    size="sm"
                    className="rwb-res-cta-btn"
                    data-res-chart-lightbox=""
                    data-tooltip="全屏灯箱查看高清原图"
                    onClick={() => onSetLightboxOpen(true)}
                  >
                    <ShellIcon name="maximize" className="rwb-res-btn-ico" />
                    <span>大图</span>
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    className="rwb-res-cta-btn"
                    data-res-chart-excel=""
                    disabled={excelDownloadingId === selectedChart.pic_id}
                    data-tooltip="下载该图表背后的原始 Excel 数据表"
                    onClick={() => onDownloadExcel(selectedChart)}
                  >
                    <ShellIcon name="download" className="rwb-res-btn-ico" />
                    <span>
                      {excelDownloadingId === selectedChart.pic_id ? '下载中…' : '下载 Excel'}
                    </span>
                  </Button>
                  {selectedChart.source_doc_id ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="rwb-res-cta-btn"
                      data-res-chart-source=""
                      data-tooltip="一键跳转到该图表所属的原卖方研报 PDF"
                      onClick={() => onOpenSourceReport(selectedChart)}
                    >
                      <ShellIcon name="fileText" className="rwb-res-btn-ico" />
                      <span>原研报</span>
                    </Button>
                  ) : null}
                  <Button
                    variant="primary"
                    size="sm"
                    className="rwb-res-cta-btn"
                    onClick={() =>
                      handoffToFinGPT({
                        prompt: buildResearchChartHarnessPrompt(selectedChart),
                        title: selectedChart.title,
                        toastPrefix: '已带入 FinGPT 解读图表',
                      })
                    }
                  >
                    <ShellIcon name="spark" className="rwb-res-btn-ico" />
                    <span>AI 解读</span>
                  </Button>
                </div>
              </div>

              <div className="rwb-res-reader-scroll">
                <article className="rwb-res-reader rwb-res-reader-wide rwb-res-chart-reader">
                  <header className="rwb-res-reader-head">
                    <div className="rwb-res-reader-badges">
                      <span className="rwb-res-type-badge is-report">研报图表</span>
                      {selectedChart.doc_category ? (
                        <span className="rwb-res-pdf-tag">{selectedChart.doc_category}</span>
                      ) : null}
                      <span className="rwb-res-card-ch">知丘图库</span>
                    </div>
                    <h2 className="rwb-res-reader-title">{selectedChart.title}</h2>
                    <div className="rwb-res-reader-meta-line">
                      <span>{selectedChart.org}</span>
                      {selectedChart.authors?.length ? (
                        <>
                          <span className="rwb-res-dot" aria-hidden="true">·</span>
                          <span>{selectedChart.authors.join('、')}</span>
                        </>
                      ) : null}
                      <span className="rwb-res-dot" aria-hidden="true">·</span>
                      <span className="rwb-res-mono">{formatDocDate(selectedChart.published_at)}</span>
                    </div>
                  </header>

                  {excelFeedback && excelFeedback.picId === selectedChart.pic_id ? (
                    <StatusBanner tone={excelFeedback.tone}>{excelFeedback.text}</StatusBanner>
                  ) : null}

                  <figure className="rwb-res-chart-stage">
                    <button
                      type="button"
                      className="rwb-res-chart-stage-btn"
                      aria-label="点击全屏放大查看原图"
                      data-tooltip="点击在全屏灯箱中放大查看"
                      onClick={() => onSetLightboxOpen(true)}
                    >
                      <img
                        src={selectedChart.preview_url}
                        alt={selectedChart.title}
                        className="rwb-res-chart-hero-img"
                      />
                    </button>
                    <figcaption className="rwb-res-chart-caption">
                      <span>点击图表可全屏放大 · 图表编号 {selectedChart.pic_id}</span>
                      <a
                        href={selectedChart.preview_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="rwb-res-pdf-act-link"
                      >
                        新标签看原图 ↗
                      </a>
                    </figcaption>
                  </figure>
                </article>
              </div>
            </div>
          )}
        </aside>
      </div>

      <GlassModal
        open={Boolean(chartLightboxOpen && selectedChart)}
        size="lg"
        title={selectedChart?.title || '研报图表原图预览'}
        returnFocusSelector="[data-res-chart-lightbox]"
        onClose={() => onSetLightboxOpen(false)}
      >
        {selectedChart ? (
          <div className="rwb-res-chart-lightbox">
            <div className="rwb-res-chart-lightbox-bar">
              <span className="muted small">
                {selectedChart.org}
                {selectedChart.authors?.length ? ` · ${selectedChart.authors.join('、')}` : ''}
                {selectedChart.published_at ? ` · ${formatDocDate(selectedChart.published_at)}` : ''}
              </span>
              <div className="rwb-res-pdf-actions">
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={excelDownloadingId === selectedChart.pic_id}
                  onClick={() => onDownloadExcel(selectedChart)}
                >
                  {excelDownloadingId === selectedChart.pic_id ? '下载中…' : '下载原始 Excel'}
                </Button>
                {selectedChart.source_doc_id ? (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => onOpenSourceReport(selectedChart)}
                  >
                    查看原研报
                  </Button>
                ) : null}
                <a
                  href={selectedChart.preview_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="rwb-res-pdf-act-link"
                >
                  新标签打开 ↗
                </a>
              </div>
            </div>
            <div className="rwb-res-chart-lightbox-stage">
              <img
                src={selectedChart.preview_url}
                alt={selectedChart.title}
                className="rwb-res-chart-lightbox-img"
              />
            </div>
          </div>
        ) : null}
      </GlassModal>
    </>
  );
}
