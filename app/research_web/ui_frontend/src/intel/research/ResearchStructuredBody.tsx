import { useMemo } from 'react';
import { SafeMarkdown } from '../../workspace-utils';
import { parseResearchQaContent } from './research-types';

export function ResearchStructuredBody({
  text,
  className,
}: {
  text: string;
  className?: string;
}) {
  const parsed = useMemo(() => parseResearchQaContent(text), [text]);
  if (!parsed) {
    const inner = (
      <div className="rwb-res-reader-body">
        <SafeMarkdown content={text} />
      </div>
    );
    return className ? <div className={className}>{inner}</div> : inner;
  }
  return (
    <div className="rwb-res-reader-body rwb-res-qa-wrap">
      {parsed.preface ? (
        <div className="rwb-res-qa-preface">
          <SafeMarkdown content={parsed.preface} />
        </div>
      ) : null}
      <div className="rwb-res-qa-list">
        {parsed.items.map((item, idx) => (
          <div key={`${item.badge}-${idx}`} className="rwb-res-qa-card">
            <div className="rwb-res-qa-q">
              <span className="rwb-res-qa-badge rwb-res-mono">{item.badge}</span>
              <p className="rwb-res-qa-q-text">{item.question}</p>
            </div>
            {item.answer ? (
              <div className="rwb-res-qa-a">
                <SafeMarkdown content={item.answer} />
              </div>
            ) : null}
          </div>
        ))}
      </div>
    </div>
  );
}
