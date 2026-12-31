import React, { useState } from 'react';
import { StatusBanner, type Tone } from '../components';
import { SafeMarkdown } from '../workspace-utils';
import type { WorkspaceNotice, WorkspaceNoticeTone } from '../workspace-types';

export const BOT_AVATARS: Record<string, string> = {
  cow: '🐮',
  cat: '🐱',
  dog: '🐶',
  bear: '🐻',
  rabbit: '🐰',
  panda: '🐼',
  fox: '🦊',
  penguin: '🐧',
};

export function noticeTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

export function InlineMarkdownReport({ name, url }: { name: string; url: string }) {
  const [content, setContent] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const handleToggle = (event: React.SyntheticEvent<HTMLDetailsElement>) => {
    if (!event.currentTarget.open || content !== null || loading) return;
    setLoading(true);
    setError('');
    fetch(url, { credentials: 'same-origin' })
      .then((resp) => {
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        return resp.text();
      })
      .then((text) => setContent(text))
      .catch((err) => setError(err instanceof Error ? err.message : '报告正文加载失败'))
      .finally(() => setLoading(false));
  };

  return (
    <details className="rwb-ops-details" onToggle={handleToggle}>
      <summary>完整报告 · {name}</summary>
      <div className="rwb-inline-md-report" data-inline-markdown-report="1">
        {loading ? <p className="muted small">正在加载报告正文…</p> : null}
        {error ? <p className="muted small">加载失败：{error}</p> : null}
        {content !== null ? <SafeMarkdown content={content} /> : null}
      </div>
    </details>
  );
}

export function renderNoticeStack(
  notices?: WorkspaceNotice[],
  error?: string | null,
  message?: string | null,
) {
  return (
    <>
      {notices?.map((n, idx) => (
        <StatusBanner key={n.id || `ops-notice-${idx}`} tone={noticeTone(n.tone)}>
          {n.text}
        </StatusBanner>
      ))}
      {error ? (
        <StatusBanner tone="danger" title="操作提示">
          {error}
        </StatusBanner>
      ) : null}
      {message ? <StatusBanner tone="info">{message}</StatusBanner> : null}
    </>
  );
}
