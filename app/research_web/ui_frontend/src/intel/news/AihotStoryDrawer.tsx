import React from 'react';
import { Button, GlassModal, StateView, StatusBanner } from '../../components';
import { ShellIcon } from '../../icons';
import { sanitizeHref } from '../../workspace-utils';
import { handoffToFinGPT, handoffToLogicIntake } from '../intel-handoffs';
import { safeExternalProps } from '../intel-shared';
import { buildAihotFinGPTPrompt } from './aihot-helpers';
import type { AihotCardItem, RemoteAihotStory } from './aihot-types';

export interface AihotStoryDrawerProps {
  open: boolean;
  loading: boolean;
  error: string;
  story: RemoteAihotStory | null;
  fallbackItem: AihotCardItem | null;
  onClose: () => void;
}

export function AihotStoryDrawer({
  open,
  loading,
  error,
  story,
  fallbackItem,
  onClose,
}: AihotStoryDrawerProps) {
  const footer =
    story || fallbackItem
      ? (() => {
          const title = story?.title || fallbackItem?.title || 'AI 资讯';
          const summary = story
            ? [story.why_hot, story.digest].filter(Boolean).join('\n\n')
            : fallbackItem?.summary || '';
          const extHref = sanitizeHref(story?.aihot_url || fallbackItem?.externalUrl);
          const sourceLabel = story ? 'AI 资讯 · AIHOT' : fallbackItem?.sourceName || 'AI 资讯';
          const docDate = story?.latest_at || fallbackItem?.date || undefined;
          return (
            <div className="rwb-nc-reader-actions">
              <div className="rwb-nc-reader-actions-right">
                {extHref ? (
                  <a href={extHref} {...safeExternalProps(extHref)} className="rwb-nc-action-btn">
                    <span>原文</span>
                    <ShellIcon name="externalLink" />
                  </a>
                ) : null}
                <Button
                  variant="secondary"
                  size="sm"
                  data-logic-intake-handoff={story?.story_id || fallbackItem?.key || 'aihot-drawer'}
                  aria-label="送入逻辑拆解（Logic OS）"
                  data-tooltip="送入逻辑拆解（Logic OS）"
                  onClick={() => {
                    onClose();
                    handoffToLogicIntake({
                      title,
                      text: [summary, extHref ? `原文：${extHref}` : ''].filter(Boolean).join('\n\n') || title,
                      source_label: sourceLabel,
                      evidence_tier: 'L2',
                      doc_date: docDate,
                    });
                  }}
                >
                  <ShellIcon name="layers" />
                  入逻辑库
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  data-discovery-action="harness-analyze"
                  onClick={() => {
                    onClose();
                    handoffToFinGPT({
                      prompt: buildAihotFinGPTPrompt(title, summary, sourceLabel, extHref),
                      title,
                      toastPrefix: '已带入 AI 资讯到 FinGPT',
                    });
                  }}
                >
                  <ShellIcon name="spark" />
                  AI 解读
                </Button>
              </div>
            </div>
          );
        })()
      : null;

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      drawer
      size="lg"
      title={story?.title || fallbackItem?.title || 'AI 资讯详情'}
      footer={footer}
    >
      {loading ? (
        <StateView variant="loading" layout="detail" title="正在加载 AI 资讯演进时间线…" />
      ) : error ? (
        <div className="rwb-nc-reader">
          <StatusBanner tone="warning">{error}</StatusBanner>
          {fallbackItem?.summary ? <p className="rwb-nc-reader-body">{fallbackItem.summary}</p> : null}
        </div>
      ) : story ? (
        <div className="rwb-nc-reader">
          {story.why_hot ? (
            <div className="rwb-aihot-lead-card">
              <span className="rwb-aihot-lead-kicker">热度动因</span>
              <p className="rwb-aihot-lead-summary">{story.why_hot}</p>
            </div>
          ) : null}
          {story.digest ? <p className="rwb-nc-reader-body">{story.digest}</p> : null}
          {story.timeline?.length ? (
            <div className="rwb-nc-reader-reports">
              <h4 className="rwb-nc-reader-subhead">事件演进时间线</h4>
              <ol className="rwb-aihot-story-timeline">
                {story.timeline.map((step, idx) => {
                  const safeUrl = sanitizeHref(step.original_url || undefined);
                  return (
                    <li key={idx} className="rwb-aihot-story-step">
                      <time>
                        {step.published_at || '最新'}
                        {step.source_name ? ` · ${step.source_name}` : ''}
                      </time>
                      {safeUrl ? (
                        <a href={safeUrl} {...safeExternalProps(safeUrl)}>
                          <strong>{step.title}</strong>
                        </a>
                      ) : (
                        <strong>{step.title}</strong>
                      )}
                      {step.summary ? <p className="rwb-nc-rule-note">{step.summary}</p> : null}
                    </li>
                  );
                })}
              </ol>
            </div>
          ) : null}
        </div>
      ) : fallbackItem ? (
        <div className="rwb-nc-reader">
          <div className="rwb-nc-reader-meta">
            <span className="rwb-news-source-tag">{fallbackItem.sourceName}</span>
            <span className="rwb-news-sector-tag">{fallbackItem.sectionLabel}</span>
            {fallbackItem.date ? <span>{fallbackItem.date}</span> : null}
          </div>
          <p className="rwb-nc-reader-body">{fallbackItem.summary || fallbackItem.title}</p>
        </div>
      ) : null}
    </GlassModal>
  );
}
