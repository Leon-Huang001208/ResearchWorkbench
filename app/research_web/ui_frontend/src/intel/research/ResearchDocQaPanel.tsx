import { Button, StatusBanner } from '../../components';
import { SafeMarkdown } from '../../workspace-utils';
import { RESEARCH_DOCQA_PRESETS, type ResearchDocqaTurn } from './research-types';

export interface ResearchDocQaPanelProps {
  attachObjId: string;
  input: string;
  loading: boolean;
  error: string | null;
  history: ResearchDocqaTurn[];
  onInputChange: (next: string) => void;
  onAsk: (attachId: string, question: string) => void;
}

export function ResearchDocQaPanel({
  attachObjId,
  input,
  loading,
  error,
  history,
  onInputChange,
  onAsk,
}: ResearchDocQaPanelProps) {
  return (
    <section className="rwb-res-docqa-panel" aria-label="问这篇研报 PDF">
      <div className="rwb-res-docqa-head">
        <span className="rwb-res-docqa-title">问这篇研报（DocQA）</span>
        <div className="rwb-res-docqa-presets">
          {RESEARCH_DOCQA_PRESETS.map((preset) => (
            <button
              key={preset}
              type="button"
              className="rwb-res-docqa-chip"
              disabled={loading}
              onClick={() => onAsk(attachObjId, preset)}
            >
              {preset}
            </button>
          ))}
        </div>
      </div>
      <form
        className="rwb-res-docqa-form"
        onSubmit={(ev) => {
          ev.preventDefault();
          onAsk(attachObjId, input);
        }}
      >
        <input
          type="text"
          className="rwb-res-docqa-input"
          value={input}
          placeholder="直接询问这篇 PDF 的盈利预测、数据口径、结论或风险…"
          aria-label="向当前研报 PDF 提问"
          disabled={loading}
          onChange={(ev) => onInputChange(ev.currentTarget.value)}
        />
        <Button type="submit" variant="primary" size="sm" disabled={loading || !input.trim()}>
          {loading ? '解析中…' : '提问'}
        </Button>
      </form>
      {error ? <StatusBanner tone="danger">{error}</StatusBanner> : null}
      {loading ? (
        <div className="rwb-res-docqa-loading" role="status">
          正在读取原版 PDF 并生成结构化回答…
        </div>
      ) : null}
      {history.length > 0 ? (
        <div className="rwb-res-docqa-answers">
          {history.map((turn, idx) => (
            <div key={idx} className="rwb-res-docqa-turn">
              <div className="rwb-res-docqa-q">
                <span className="rwb-res-qa-badge rwb-res-mono">Q</span>
                <span>{turn.question}</span>
              </div>
              <div className="rwb-res-docqa-a">
                <SafeMarkdown content={turn.answer} />
              </div>
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}
