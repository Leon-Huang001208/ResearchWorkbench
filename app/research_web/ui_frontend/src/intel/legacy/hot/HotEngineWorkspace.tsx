import React, { useEffect, useState } from 'react';
import { Button, Select, StateView, StatusBanner } from '../../../components';
import { sanitizeHref } from '../../../workspace-utils';
import type { HotEventCardModel, IntelWorkspaceProps } from '../../../workspace-types';
import { HOT_TABS } from './hot-helpers';
import { HotEngineConfigTabs } from './HotEngineConfigTabs';
import { HotEngineEventDetail } from './HotEngineEventDetail';

type HotModel = NonNullable<IntelWorkspaceProps['hot']>;

export interface HotEngineWorkspaceProps {
  hot: HotModel;
  props: IntelWorkspaceProps;
}

export function HotEngineWorkspace({ hot, props }: HotEngineWorkspaceProps) {
  const [filterDraft, setFilterDraft] = useState({
    channelId: hot.filters.channelId || '',
    sort: hot.filters.sort || 'recent',
    q: hot.filters.q || '',
    topic: hot.filters.topic || '',
    institution: hot.filters.institution || '',
    asset: hot.filters.asset || '',
    from: hot.filters.from || '',
    to: hot.filters.to || '',
  });
  const [researchQuestion, setResearchQuestion] = useState('');
  const [researchMode, setResearchMode] = useState<'fingpt' | 'claw'>('fingpt');
  const [selectedBriefMaterials, setSelectedBriefMaterials] = useState<string[]>([]);
  const [followForm, setFollowForm] = useState({
    kind: 'channel',
    target: '',
    name: '',
    reason: '',
  });

  useEffect(() => {
    setFilterDraft({
      channelId: hot.filters.channelId || '',
      sort: hot.filters.sort || 'recent',
      q: hot.filters.q || '',
      topic: hot.filters.topic || '',
      institution: hot.filters.institution || '',
      asset: hot.filters.asset || '',
      from: hot.filters.from || '',
      to: hot.filters.to || '',
    });
  }, [
    hot.filters.channelId,
    hot.filters.sort,
    hot.filters.q,
    hot.filters.topic,
    hot.filters.institution,
    hot.filters.asset,
    hot.filters.from,
    hot.filters.to,
  ]);

  const disabled = Boolean(props.busy || hot.pendingRequestId);
  const statusLabel =
    hot.statusState === 'initialized'
      ? '运行中'
      : hot.statusState === 'stopped'
        ? '已停止'
        : '尚未配置';
  const briefMaterials = (hot.brief?.events || []).flatMap((ev) => ev.reports || []);

  return (
    <>
          <div className="hot-status">
            <span>{hot.view === 'research' ? '已保存研究与报告' : statusLabel}</span>
            <span className="muted">显示时区：{hot.timezone}</span>
            {hot.modelBlocked ? <span className="muted">模型未就绪，保留待处理资料</span> : null}
            <a className="d-text-button" href="#/settings/hot">
              运行配置
            </a>
            <Button
              variant="secondary"
              size="sm"
              data-hot-action="refresh"
              disabled={Boolean(props.loading)}
              onClick={() => (props.onHotAction ? props.onHotAction('refresh') : props.onRefresh?.())}
            >
              刷新读取
            </Button>
          </div>

          {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
          {props.message ? <StatusBanner tone="info">{props.message}</StatusBanner> : null}
          {hot.pendingRequestId ? (
            <StatusBanner
              tone="warning"
              title="操作结果尚不确定"
              actions={
                <Button
                  size="sm"
                  variant="secondary"
                  data-hot-action="retry"
                  disabled={Boolean(props.busy)}
                  onClick={() => props.onHotAction?.('retry')}
                >
                  核对并重试原请求
                </Button>
              }
            >
              请求 {hot.pendingRequestId} 已保留。重试使用完全相同参数。
            </StatusBanner>
          ) : null}

          <nav className="hot-tabs" aria-label="热点视图">
            {HOT_TABS.map((t) => (
              <a
                key={t.id}
                href={`#/intel/hot?view=${t.id}`}
                className={hot.view === t.id ? 'active' : undefined}
                aria-current={hot.view === t.id ? 'page' : undefined}
              >
                {t.label}
              </a>
            ))}
          </nav>

      {hot.view === 'events' ? (
        <div data-hot-reader="true">
          <div className="hot-reader-toolbar">
            <nav className="hot-reader-channels" aria-label="研究频道">
              {[{ channelId: '', name: '全部频道' }, ...hot.channels].map((ch) => (
                <Button
                  key={ch.channelId || 'all'}
                  size="sm"
                  variant={hot.filters.channelId === ch.channelId ? 'primary' : 'ghost'}
                  pressed={(hot.filters.channelId || '') === ch.channelId}
                  data-hot-action="feed-channel"
                  data-channel={ch.channelId}
                  onClick={() =>
                    props.onHotAction?.('feed-channel', { channelId: ch.channelId })
                  }
                >
                  {ch.name}
                </Button>
              ))}
            </nav>
            <nav className="hot-reader-sorts" aria-label="排序方式">
              {(
                [
                  ['recent', '最近观察'],
                  ['importance', '研究重要性'],
                  ['heat', '传播热度'],
                ] as const
              ).map(([sortKey, sortLabel]) => {
                const sortDisabled = !hot.filters.channelId && sortKey !== 'recent';
                return (
                  <Button
                    key={sortKey}
                    size="sm"
                    variant={(hot.filters.sort || 'recent') === sortKey ? 'primary' : 'ghost'}
                    pressed={(hot.filters.sort || 'recent') === sortKey}
                    data-hot-action="feed-sort"
                    data-sort={sortKey}
                    disabled={sortDisabled}
                    onClick={() => props.onHotAction?.('feed-sort', { sort: sortKey })}
                  >
                    {sortLabel}
                  </Button>
                );
              })}
            </nav>
          </div>

          <details className="hot-reader-filter-panel">
            <summary>搜索、机构、资产与时间筛选</summary>
            <form
              className="hot-filters"
              data-hot-form="filters"
              onSubmit={(e) => {
                e.preventDefault();
                props.onHotSubmit?.('filters', filterDraft);
              }}
            >
              <label>
                频道
                <Select
                  name="channelId"
                  value={filterDraft.channelId}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, channelId: e.currentTarget.value })
                  }
                >
                  <option value="">全部频道</option>
                  {hot.channels.map((ch) => (
                    <option key={ch.channelId} value={ch.channelId}>
                      {ch.name}
                    </option>
                  ))}
                </Select>
              </label>
              <label>
                排序
                <Select
                  name="sort"
                  value={filterDraft.sort}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, sort: e.currentTarget.value })
                  }
                >
                  <option value="recent">最近观察</option>
                  <option value="importance">研究重要性</option>
                  <option value="heat">传播热度</option>
                </Select>
              </label>
              <label>
                开始日期
                <input
                  name="from"
                  type="date"
                  value={filterDraft.from}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, from: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                结束日期
                <input
                  name="to"
                  type="date"
                  value={filterDraft.to}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, to: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                关键词
                <input
                  name="q"
                  value={filterDraft.q}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, q: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                主题
                <input
                  name="topic"
                  value={filterDraft.topic}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, topic: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                机构
                <input
                  name="institution"
                  value={filterDraft.institution}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, institution: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                资产
                <input
                  name="asset"
                  value={filterDraft.asset}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, asset: e.currentTarget.value })
                  }
                />
              </label>
              <Button type="submit" variant="primary" disabled={Boolean(props.loading)}>
                筛选
              </Button>
            </form>
          </details>

          <div className="hot-layout">
            <div>
              {hot.events.length ? (
                hot.events.map((ev: HotEventCardModel) => {
                  const score = ev.channelScores?.[0];
                  return (
                    <article key={ev.canonicalId} className="hot-card">
                      <h2>
                        <button
                          type="button"
                          className="hot-event-title"
                          data-hot-action="detail"
                          data-event={ev.canonicalId}
                          onClick={() =>
                            props.onHotAction?.('detail', { eventId: ev.canonicalId })
                          }
                        >
                          {ev.title}
                        </button>
                      </h2>
                      {ev.summary ? <p>{ev.summary}</p> : null}
                      <dl className="hot-reader-scores">
                        <div>
                          <dt>传播热度</dt>
                          <dd>{score?.heat ?? '—'}</dd>
                        </div>
                        <div>
                          <dt>研究重要性</dt>
                          <dd>{score?.importance ?? '—'}</dd>
                        </div>
                        <div>
                          <dt>信息增量</dt>
                          <dd>{score?.increment ?? '—'}</dd>
                        </div>
                        <div>
                          <dt>相关性</dt>
                          <dd>{score?.relevance ?? '—'}</dd>
                        </div>
                      </dl>
                      <footer className="button-row">
                        <span className="muted small">
                          {ev.materialCount ?? 0} 份报道 · {ev.occurredAt || '时间未知'}
                        </span>
                        <Button
                          size="sm"
                          variant="ghost"
                          data-hot-action="detail"
                          onClick={() =>
                            props.onHotAction?.('detail', { eventId: ev.canonicalId })
                          }
                        >
                          查看来源与进展 →
                        </Button>
                      </footer>
                    </article>
                  );
                })
              ) : (
                <StateView
                  variant={props.loading ? 'loading' : 'empty'}
                  title={props.loading ? '正在读取资料…' : '此范围暂无事件'}
                >
                  <p>
                    {hot.modelBlocked
                      ? '资料可以继续采集，模型条件满足后再处理。'
                      : '配置 Hot 后，真实事件会显示在这里。'}
                  </p>
                </StateView>
              )}
              {hot.hasMore ? (
                <Button
                  variant="secondary"
                  data-hot-action="more"
                  onClick={() => props.onHotAction?.('more')}
                >
                  下一页事件
                </Button>
              ) : null}
            </div>
            {hot.detail ? <HotEngineEventDetail detail={hot.detail} hot={hot} props={props} disabled={disabled} /> : null}
          </div>
        </div>
      ) : null}

      {hot.view === 'follows' ? (
        <div data-hot-follow="list">
          <div className="hot-source-grid">
            {(hot.follows || []).length ? (
              (hot.follows || []).map((f) => (
                <article key={f.followId} className="hot-card" data-hot-follow={f.followId}>
                  <h2>{f.name}</h2>
                  <p>
                    {f.kind} · {f.target}
                  </p>
                  <p className="small muted">
                    版本 {f.version} · {f.enabled ? '已关注' : '已暂停'}
                  </p>
                  <div className="button-row">
                    <Button
                      size="sm"
                      variant="secondary"
                      data-hot-action="open-follow"
                      onClick={() =>
                        props.onHotAction?.('open-follow', { followId: f.followId })
                      }
                    >
                      查看已有事件
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      data-hot-action="toggle-follow"
                      disabled={disabled}
                      onClick={() =>
                        props.onHotAction?.('toggle-follow', { followId: f.followId })
                      }
                    >
                      {f.enabled ? '暂停关注' : '恢复关注'}
                    </Button>
                  </div>
                </article>
              ))
            ) : (
              <p className="muted">暂无关注。</p>
            )}
          </div>
          <form
            data-hot-form="follow"
            onSubmit={(e) => {
              e.preventDefault();
              props.onHotSubmit?.('follow', followForm);
            }}
          >
            <h2>新增关注</h2>
            <label>
              关注类型
              <Select
                name="kind"
                value={followForm.kind}
                onChange={(e) =>
                  setFollowForm({ ...followForm, kind: e.currentTarget.value })
                }
              >
                <option value="channel">频道</option>
                <option value="event">事件</option>
                <option value="keyword">关键词</option>
                <option value="institution">机构</option>
                <option value="asset">资产</option>
              </Select>
            </label>
            <label>
              目标
              <input
                name="target"
                required
                value={followForm.target}
                onChange={(e) =>
                  setFollowForm({ ...followForm, target: e.currentTarget.value })
                }
              />
            </label>
            <label>
              关注名称
              <input
                name="name"
                required
                value={followForm.name}
                onChange={(e) =>
                  setFollowForm({ ...followForm, name: e.currentTarget.value })
                }
              />
            </label>
            <label>
              关注理由
              <textarea
                name="reason"
                required
                rows={2}
                value={followForm.reason}
                onChange={(e) =>
                  setFollowForm({ ...followForm, reason: e.currentTarget.value })
                }
              />
            </label>
            <Button type="submit" variant="primary" disabled={disabled}>
              保存关注
            </Button>
          </form>
        </div>
      ) : null}

      {hot.view === 'briefs' ? (
        <div data-hot-brief="list">
          <div className="hot-source-grid">
            {(hot.briefs || []).length ? (
              (hot.briefs || []).map((b) => (
                <article
                  key={`${b.briefId}-${b.version}`}
                  className="hot-card"
                  data-hot-brief={b.briefId}
                >
                  <h2>
                    {b.channelId} · 简报版本 {b.version}
                  </h2>
                  <p>选材截止 {b.cutoff}</p>
                  <Button
                    variant="secondary"
                    size="sm"
                    data-hot-action="open-brief"
                    onClick={() =>
                      props.onHotAction?.('open-brief', {
                        briefId: b.briefId,
                        version: String(b.version),
                      })
                    }
                  >
                    查看冻结简报
                  </Button>
                </article>
              ))
            ) : (
              <p className="muted">暂无已保存简报。打开事件详情可显式生成。</p>
            )}
          </div>
          {hot.briefHasMore ? (
            <Button
              variant="secondary"
              size="sm"
              data-hot-action="more-briefs"
              disabled={Boolean(props.loading)}
              onClick={() => props.onHotAction?.('more-briefs')}
            >
              更多已保存简报
            </Button>
          ) : null}
        </div>
      ) : null}

      {hot.view === 'research' ? (
        <div data-hot-research="list">
          <div className="hot-source-grid">
            {(hot.researchRows || []).length ? (
              (hot.researchRows || []).map((row) => (
                <article key={row.runId} className="hot-card" data-hot-research={row.runId}>
                  <h2>{row.title}</h2>
                  <p>
                    <strong>{row.runState}</strong> · {row.deliveryState}
                  </p>
                  <div className="button-row">
                    {(row.artifacts || []).map((file) => {
                      const safeUrl = sanitizeHref(file.url);
                      return safeUrl ? (
                        <a
                          key={file.id}
                          className="rwb-button"
                          data-variant="secondary"
                          href={safeUrl}
                          download
                        >
                          下载 {file.name}
                        </a>
                      ) : (
                        <span key={file.id}>{file.name}</span>
                      );
                    })}
                    <Button
                      size="sm"
                      variant="ghost"
                      data-hot-action="refresh-run"
                      disabled={disabled}
                      onClick={() =>
                        props.onHotAction?.('refresh-run', { runId: row.runId })
                      }
                    >
                      核对运行状态
                    </Button>
                  </div>
                </article>
              ))
            ) : (
              <p className="muted">暂无已保存的 Hot 研究。冻结简报后可继续研究。</p>
            )}
          </div>
          {hot.researchHasMore ? (
            <Button
              variant="secondary"
              size="sm"
              data-hot-action="more-research"
              disabled={Boolean(props.loading)}
              onClick={() => props.onHotAction?.('more-research')}
            >
              更多研究记录
            </Button>
          ) : null}
          {hot.researchDraft?.state === 'snapshot_ready' ? (
            <form
              data-hot-form="research-execute"
              data-hot-research="execute"
              onSubmit={(e) => {
                e.preventDefault();
                props.onHotSubmit?.('research-execute', {
                  runId: hot.researchDraft!.runId,
                  question: researchQuestion,
                });
              }}
            >
              <h3>提交研究问题</h3>
              <label>
                研究问题
                <textarea
                  name="question"
                  required
                  rows={3}
                  value={researchQuestion}
                  onChange={(e) => setResearchQuestion(e.currentTarget.value)}
                />
              </label>
              <Button type="submit" variant="primary" disabled={disabled}>
                开始研究（使用现有额度）
              </Button>
            </form>
          ) : null}
        </div>
      ) : null}

      <HotEngineConfigTabs hot={hot} props={props} disabled={disabled} />

      {hot.brief ? (
        <aside className="hot-detail" data-hot-brief={hot.brief.briefId}>
          <header>
            <h2>冻结简报 · 版本 {hot.brief.version}</h2>
            <Button
              size="sm"
              variant="ghost"
              data-hot-action="close-brief"
              onClick={() => props.onHotAction?.('close-brief')}
            >
              关闭简报
            </Button>
          </header>
          <p>
            截止 {hot.brief.cutoff} · 频道 {hot.brief.channelId}
          </p>
          <div className="button-row">
            {sanitizeHref(hot.brief.markdownUrl) ? (
              <a
                className="rwb-button"
                data-variant="secondary"
                href={sanitizeHref(hot.brief.markdownUrl)}
                download
              >
                下载 Markdown
              </a>
            ) : null}
            {sanitizeHref(hot.brief.docxUrl) ? (
              <a
                className="rwb-button"
                data-variant="secondary"
                href={sanitizeHref(hot.brief.docxUrl)}
                download
              >
                下载 DOCX
              </a>
            ) : null}
          </div>
          {briefMaterials.length ? (
            <form
              data-hot-form="research-prepare"
              data-hot-research="prepare"
              onSubmit={(e) => {
                e.preventDefault();
                props.onHotSubmit?.('research-prepare', {
                  materialIds: selectedBriefMaterials,
                  targetMode: researchMode,
                });
              }}
            >
              <h3>继续研究</h3>
              {briefMaterials.map((item) => (
                <label key={item.materialId}>
                  <input
                    type="checkbox"
                    name="materialIds"
                    data-hot-material={item.materialId}
                    checked={selectedBriefMaterials.includes(item.materialId)}
                    onChange={(e) => {
                      const checked = e.currentTarget.checked;
                      setSelectedBriefMaterials((prev) =>
                        checked
                          ? [...new Set([...prev, item.materialId])]
                          : prev.filter((id) => id !== item.materialId),
                      );
                    }}
                  />{' '}
                  {item.title} · 版本 {item.revision}
                </label>
              ))}
              <label>
                研究模式
                <Select
                  name="targetMode"
                  value={researchMode}
                  onChange={(e) =>
                    setResearchMode(e.currentTarget.value === 'claw' ? 'claw' : 'fingpt')
                  }
                >
                  <option value="fingpt">FinGPT</option>
                  <option value="claw">Claw</option>
                </Select>
              </label>
              <Button type="submit" variant="primary" disabled={disabled}>
                冻结所选资料并准备研究
              </Button>
            </form>
          ) : null}
        </aside>
      ) : null}
    </>
  );
}
