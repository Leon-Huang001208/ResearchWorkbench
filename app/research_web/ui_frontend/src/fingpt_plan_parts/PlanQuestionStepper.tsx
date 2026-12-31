import React from 'react';
import { ShellIcon } from '../icons';

export interface PlanQuestionStepperProps {
  questions: readonly string[];
  questionsOpen: boolean;
  activeQuestionIdx: number;
  questionAnswers: Record<number, string>;
  answeredQuestionCount: number;
  questionInputRef: React.RefObject<HTMLTextAreaElement | null>;
  onToggleOpen: () => void;
  onSelectQuestion: (idx: number) => void;
  onAnswerChange: (value: string) => void;
  onAdvance: () => void;
  onClose: () => void;
  onRun: () => void;
}

export function PlanQuestionStepper({
  questions,
  questionsOpen,
  activeQuestionIdx,
  questionAnswers,
  answeredQuestionCount,
  questionInputRef,
  onToggleOpen,
  onSelectQuestion,
  onAnswerChange,
  onAdvance,
  onClose,
  onRun,
}: PlanQuestionStepperProps) {
  if (questions.length === 0) return null;
  const safeQuestionIdx = Math.min(Math.max(activeQuestionIdx, 0), questions.length - 1);
  const currentQuestion = questions[safeQuestionIdx] || '';
  const currentQuestionAnswer = questionAnswers[safeQuestionIdx] || '';
  const isLastQuestion = safeQuestionIdx >= questions.length - 1;

  return (
    <div
      className="fg-plan-outline-questions"
      data-plan-outline-questions="true"
      data-open={questionsOpen ? 'true' : 'false'}
    >
      <button
        type="button"
        className={`fg-plan-outline-questions-toggle${questionsOpen ? ' is-open' : ''}${answeredQuestionCount > 0 ? ' has-answers' : ''}`}
        data-plan-outline-questions-toggle="true"
        aria-expanded={questionsOpen}
        onClick={onToggleOpen}
      >
        <span className="fg-plan-outline-questions-label">
          {answeredQuestionCount > 0
            ? `可选口径补充 · 已答 ${answeredQuestionCount} / ${questions.length} 项`
            : `可选口径补充 · ${questions.length} 项（不填将按默认执行）`}
        </span>
        <ShellIcon name="chevronDown" />
      </button>
      {questionsOpen && (
        <div className="fg-plan-q-stepper" data-plan-outline-stepper="true">
          <div className="fg-plan-q-tabs" role="tablist" aria-label="待确认问题列表">
            {questions.map((q, qIdx) => {
              const isAns = Boolean((questionAnswers[qIdx] || '').trim());
              const isCur = qIdx === safeQuestionIdx;
              return (
                <button
                  key={qIdx}
                  type="button"
                  role="tab"
                  className={`fg-plan-q-tab is-num${isCur ? ' is-active' : ''}${isAns ? ' is-answered' : ''}`}
                  data-plan-outline-question={qIdx + 1}
                  data-answered={isAns ? 'true' : undefined}
                  aria-selected={isCur}
                  aria-label={`问题 ${qIdx + 1}：${q}`}
                  onClick={() => onSelectQuestion(qIdx)}
                >
                  {String(qIdx + 1).padStart(2, '0')}
                </button>
              );
            })}
          </div>

          <div
            className="fg-plan-q-prompt"
            data-plan-outline-question-prompt={safeQuestionIdx + 1}
          >
            {currentQuestion}
          </div>

          <div className="fg-plan-q-input-wrap">
            <textarea
              ref={questionInputRef}
              className="fg-plan-q-input"
              data-plan-outline-question-input={safeQuestionIdx + 1}
              aria-label={`回答问题 ${safeQuestionIdx + 1}`}
              rows={
                currentQuestionAnswer.includes('\n') || currentQuestionAnswer.length > 48
                  ? 2
                  : 1
              }
              placeholder={
                isLastQuestion
                  ? '输入你的口径，Enter 完成（留空按默认）'
                  : '输入你的口径，Enter 下一题（留空按默认）'
              }
              value={currentQuestionAnswer}
              onChange={(e) => onAnswerChange(e.target.value)}
              onKeyDown={(e) => {
                if (e.nativeEvent.isComposing) return;
                if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
                  e.preventDefault();
                  onRun();
                } else if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  onAdvance();
                } else if (e.key === 'Escape') {
                  e.preventDefault();
                  onClose();
                }
              }}
            />
            <button
              type="button"
              className="fg-plan-q-next-btn"
              data-plan-outline-question-next="true"
              onClick={onAdvance}
            >
              <span>{isLastQuestion ? '完成' : '下一题'}</span>
              {!isLastQuestion && <ShellIcon name="arrowRight" />}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
