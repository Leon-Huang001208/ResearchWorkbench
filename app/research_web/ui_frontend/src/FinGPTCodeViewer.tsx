import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ShellIcon } from './icons';

export interface FileQuotePayload {
  text: string;
  note?: string;
  heading: string;
  path?: string;
  prefix?: string;
  suffix?: string;
  sendImmediately?: boolean;
}

type TokenKind = 'plain' | 'comment' | 'string' | 'keyword' | 'number' | 'key' | 'decorator' | 'builtin';

interface HighlightSpan {
  kind: TokenKind;
  text: string;
}

const MAX_HIGHLIGHT_LINES = 2500;
const MAX_HIGHLIGHT_CHARS = 150_000;

const PY_KEYWORDS = new Set([
  'False', 'None', 'True', 'and', 'as', 'assert', 'async', 'await', 'break',
  'class', 'continue', 'def', 'del', 'elif', 'else', 'except', 'finally',
  'for', 'from', 'global', 'if', 'import', 'in', 'is', 'lambda', 'nonlocal',
  'not', 'or', 'pass', 'raise', 'return', 'try', 'while', 'with', 'yield',
]);

const PY_BUILTINS = new Set([
  'abs', 'all', 'any', 'bool', 'dict', 'enumerate', 'filter', 'float', 'int',
  'isinstance', 'len', 'list', 'map', 'max', 'min', 'open', 'print', 'range',
  'round', 'set', 'sorted', 'str', 'sum', 'tuple', 'type', 'zip', 'Path',
]);

const JS_KEYWORDS = new Set([
  'as', 'async', 'await', 'break', 'case', 'catch', 'class', 'const', 'continue',
  'default', 'delete', 'do', 'else', 'enum', 'export', 'extends', 'false', 'finally',
  'for', 'from', 'function', 'if', 'implements', 'import', 'in', 'instanceof',
  'interface', 'let', 'new', 'null', 'of', 'private', 'protected', 'public',
  'readonly', 'return', 'static', 'super', 'switch', 'this', 'throw', 'true',
  'try', 'type', 'typeof', 'undefined', 'var', 'void', 'while', 'yield',
]);

const SQL_KEYWORDS = new Set([
  'SELECT', 'FROM', 'WHERE', 'JOIN', 'LEFT', 'RIGHT', 'INNER', 'OUTER', 'ON',
  'GROUP', 'BY', 'ORDER', 'ASC', 'DESC', 'LIMIT', 'OFFSET', 'HAVING', 'AS',
  'AND', 'OR', 'NOT', 'IN', 'IS', 'NULL', 'CASE', 'WHEN', 'THEN', 'ELSE', 'END',
  'WITH', 'UNION', 'ALL', 'DISTINCT', 'INSERT', 'INTO', 'VALUES', 'UPDATE',
  'SET', 'DELETE', 'CREATE', 'TABLE', 'VIEW', 'INDEX', 'DROP', 'ALTER', 'COUNT',
  'SUM', 'AVG', 'MIN', 'MAX',
]);

const SH_KEYWORDS = new Set([
  'if', 'then', 'else', 'elif', 'fi', 'for', 'in', 'do', 'done', 'while',
  'until', 'case', 'esac', 'function', 'return', 'export', 'local', 'readonly',
  'set', 'unset', 'shift', 'exit', 'true', 'false',
]);

type CodeLanguage = 'python' | 'js' | 'json' | 'sql' | 'shell' | 'yaml' | 'css' | 'plain';

export function detectCodeLanguage(filename?: string): CodeLanguage {
  const lower = String(filename || '').trim().toLowerCase();
  const ext = lower.includes('.') ? lower.slice(lower.lastIndexOf('.') + 1) : '';
  if (ext === 'py' || ext === 'pyi') return 'python';
  if (['js', 'mjs', 'cjs', 'ts', 'tsx', 'jsx'].includes(ext)) return 'js';
  if (ext === 'json' || ext === 'jsonl') return 'json';
  if (ext === 'sql') return 'sql';
  if (['sh', 'bash', 'zsh'].includes(ext)) return 'shell';
  if (ext === 'yml' || ext === 'yaml') return 'yaml';
  if (ext === 'css' || ext === 'scss') return 'css';
  return 'plain';
}

function tokenizeLine(line: string, lang: CodeLanguage): HighlightSpan[] {
  if (!line || lang === 'plain') return [{ kind: 'plain', text: line }];

  if (lang === 'json') {
    const spans: HighlightSpan[] = [];
    const re = /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
    let last = 0;
    let m: RegExpExecArray | null;
    while ((m = re.exec(line)) !== null) {
      if (m.index > last) spans.push({ kind: 'plain', text: line.slice(last, m.index) });
      if (m[1]) {
        spans.push({ kind: m[2] ? 'key' : 'string', text: m[1] });
        if (m[2]) spans.push({ kind: 'plain', text: m[2] });
      } else if (m[3]) {
        spans.push({ kind: 'keyword', text: m[3] });
      } else {
        spans.push({ kind: 'number', text: m[0] });
      }
      last = re.lastIndex;
    }
    if (last < line.length) spans.push({ kind: 'plain', text: line.slice(last) });
    return spans;
  }

  if (lang === 'yaml') {
    const trimmed = line.trimStart();
    if (trimmed.startsWith('#')) return [{ kind: 'comment', text: line }];
    const keyMatch = line.match(/^(\s*-?\s*)([A-Za-z0-9_.-]+)(\s*:)(.*)$/);
    if (keyMatch) {
      const spans: HighlightSpan[] = [];
      if (keyMatch[1]) spans.push({ kind: 'plain', text: keyMatch[1] });
      spans.push({ kind: 'key', text: keyMatch[2] });
      spans.push({ kind: 'plain', text: keyMatch[3] });
      if (keyMatch[4]) spans.push(...tokenizeLine(keyMatch[4], 'python'));
      return spans;
    }
  }

  if (lang === 'css') {
    const spans: HighlightSpan[] = [];
    const re = /(\/\*.*?\*\/)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(--[A-Za-z0-9_-]+)|([A-Za-z-]+(?=\s*:))|(-?\d+(?:\.\d+)?(?:px|rem|em|%|vh|vw|ms|s)?\b)/g;
    let last = 0;
    let m: RegExpExecArray | null;
    while ((m = re.exec(line)) !== null) {
      if (m.index > last) spans.push({ kind: 'plain', text: line.slice(last, m.index) });
      if (m[1]) spans.push({ kind: 'comment', text: m[1] });
      else if (m[2]) spans.push({ kind: 'string', text: m[2] });
      else if (m[3]) spans.push({ kind: 'decorator', text: m[3] });
      else if (m[4]) spans.push({ kind: 'key', text: m[4] });
      else if (m[5]) spans.push({ kind: 'number', text: m[5] });
      last = re.lastIndex;
    }
    if (last < line.length) spans.push({ kind: 'plain', text: line.slice(last) });
    return spans;
  }

  const re =
    lang === 'python'
      ? /(#.*$)|([fFrRbBuU]?(?:"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'))|(@[A-Za-z_][A-Za-z0-9_.]*)|\b(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\b|\b([A-Za-z_][A-Za-z0-9_]*)\b/g
      : lang === 'js'
        ? /(\/\/.*$|\/\*.*?\*\/)|(`(?:\\.|[^`\\])*`|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(@[A-Za-z_][A-Za-z0-9_]*)|\b(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\b|\b([A-Za-z_$][A-Za-z0-9_$]*)\b/g
        : lang === 'sql'
          ? /(--.*$)|('(?:''|[^'])*'|"(?:\\.|[^"\\])*")|\b(\d+(?:\.\d+)?)\b|\b([A-Za-z_][A-Za-z0-9_]*)\b/g
          : /(#.*$)|("(?:\\.|[^"\\])*"|'[^']*')|(\$\{?[A-Za-z_][A-Za-z0-9_]*\}?)|\b(\d+(?:\.\d+)?)\b|\b([A-Za-z_][A-Za-z0-9_]*)\b/g;

  const spans: HighlightSpan[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(line)) !== null) {
    if (m.index > last) spans.push({ kind: 'plain', text: line.slice(last, m.index) });
    if (m[1]) {
      spans.push({ kind: 'comment', text: m[1] });
    } else if (m[2]) {
      spans.push({ kind: 'string', text: m[2] });
    } else if (lang === 'sql') {
      if (m[3]) spans.push({ kind: 'number', text: m[3] });
      else if (m[4]) {
        const word = m[4];
        spans.push({ kind: SQL_KEYWORDS.has(word.toUpperCase()) ? 'keyword' : 'plain', text: word });
      }
    } else {
      if (m[3]) {
        spans.push({ kind: 'decorator', text: m[3] });
      } else if (m[4]) {
        spans.push({ kind: 'number', text: m[4] });
      } else if (m[5]) {
        const word = m[5];
        if (lang === 'python') {
          if (PY_KEYWORDS.has(word)) spans.push({ kind: 'keyword', text: word });
          else if (PY_BUILTINS.has(word)) spans.push({ kind: 'builtin', text: word });
          else spans.push({ kind: 'plain', text: word });
        } else if (lang === 'js') {
          spans.push({ kind: JS_KEYWORDS.has(word) ? 'keyword' : 'plain', text: word });
        } else {
          spans.push({ kind: SH_KEYWORDS.has(word) ? 'keyword' : 'plain', text: word });
        }
      }
    }
    last = re.lastIndex;
  }
  if (last < line.length) spans.push({ kind: 'plain', text: line.slice(last) });
  return spans;
}

export function FinGPTCodeViewer({
  code,
  filename,
  filePath,
  className = '',
  canSend = true,
  onQuoteLines,
}: {
  code: string;
  filename?: string;
  filePath?: string;
  className?: string;
  canSend?: boolean;
  onQuoteLines?: (payload: FileQuotePayload) => void;
}) {
  const lang = useMemo(() => detectCodeLanguage(filename), [filename]);
  const lines = useMemo(() => {
    const normalized = String(code ?? '').replace(/\r\n/g, '\n');
    const rawLines = normalized.split('\n');
    // Trim a single trailing newline so we don't show a phantom empty last line
    if (rawLines.length > 1 && rawLines[rawLines.length - 1] === '') {
      rawLines.pop();
    }
    const allowHighlight = normalized.length <= MAX_HIGHLIGHT_CHARS;
    return rawLines.map((line, idx) => ({
      num: idx + 1,
      raw: line,
      spans: allowHighlight && idx < MAX_HIGHLIGHT_LINES ? tokenizeLine(line, lang) : [{ kind: 'plain' as TokenKind, text: line }],
    }));
  }, [code, lang]);

  const [selectedRange, setSelectedRange] = useState<{ start: number; end: number } | null>(null);
  const [boxOpen, setBoxOpen] = useState(false);
  const [commentText, setCommentText] = useState('');
  const dragAnchorRef = useRef<number | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    setSelectedRange(null);
    setBoxOpen(false);
    setCommentText('');
    dragAnchorRef.current = null;
  }, [filePath, filename, code]);

  useEffect(() => {
    if (boxOpen) {
      requestAnimationFrame(() => textareaRef.current?.focus());
    }
  }, [boxOpen, selectedRange?.start, selectedRange?.end]);

  useEffect(() => {
    const finishDrag = () => {
      if (dragAnchorRef.current !== null) {
        dragAnchorRef.current = null;
        setBoxOpen(true);
      }
    };
    window.addEventListener('pointerup', finishDrag);
    return () => window.removeEventListener('pointerup', finishDrag);
  }, []);

  const rangeMin = selectedRange ? Math.min(selectedRange.start, selectedRange.end) : 0;
  const rangeMax = selectedRange ? Math.max(selectedRange.start, selectedRange.end) : 0;

  const displayName = (filename || filePath?.split('/').pop() || '文件').trim();

  const closeBox = () => {
    setBoxOpen(false);
    setSelectedRange(null);
    setCommentText('');
    dragAnchorRef.current = null;
  };

  const commitQuote = (sendImmediately: boolean) => {
    if (!onQuoteLines || !selectedRange) return;
    const picked = lines.slice(rangeMin - 1, rangeMax);
    const body = picked.map((l) => l.raw).join('\n').trim() || picked.map((l) => l.raw).join('\n');
    if (!body) return;
    const prevRaw = rangeMin > 1 ? (lines[rangeMin - 2]?.raw || '').trim() : '';
    const nextRaw = rangeMax < lines.length ? (lines[rangeMax]?.raw || '').trim() : '';
    const prefix = prevRaw ? `...${prevRaw.slice(-36)} ` : undefined;
    const suffix = nextRaw ? ` ${nextRaw.slice(0, 36)}...` : undefined;
    const lineTag = rangeMin === rangeMax ? `L${rangeMin}` : `L${rangeMin}-L${rangeMax}`;
    const heading = `${displayName}:${lineTag}`;
    const cleanNote = commentText.trim();
    onQuoteLines({
      text: body.slice(0, 8000),
      ...(cleanNote ? { note: cleanNote.slice(0, 2000) } : {}),
      heading: heading.slice(0, 240),
      ...(filePath ? { path: filePath } : {}),
      ...(prefix ? { prefix: prefix.slice(0, 160) } : {}),
      ...(suffix ? { suffix: suffix.slice(0, 160) } : {}),
      sendImmediately,
    });
    closeBox();
  };

  return (
    <div
      className={`fg-code-viewer ${onQuoteLines ? 'is-quotable' : ''} ${className}`.trim()}
      data-code-viewer="true"
      data-code-lang={lang}
    >
      <div className="fg-code-lines" role="presentation">
        {lines.map((entry) => {
          const isSelected = Boolean(selectedRange && entry.num >= rangeMin && entry.num <= rangeMax);
          const showInlineBox = Boolean(onQuoteLines && boxOpen && selectedRange && entry.num === rangeMax);
          return (
            <React.Fragment key={entry.num}>
              <div
                className="fg-code-line"
                data-line-num={entry.num}
                data-selected={isSelected ? 'true' : undefined}
                onPointerEnter={() => {
                  if (dragAnchorRef.current !== null) {
                    setSelectedRange({ start: dragAnchorRef.current, end: entry.num });
                  }
                }}
              >
                <span
                  className="fg-code-ln is-num"
                  onPointerDown={
                    onQuoteLines
                      ? (e) => {
                          if (e.button !== 0) return;
                          e.preventDefault();
                          if (e.shiftKey && selectedRange) {
                            setSelectedRange({ start: selectedRange.start, end: entry.num });
                            setBoxOpen(true);
                            return;
                          }
                          dragAnchorRef.current = entry.num;
                          setSelectedRange({ start: entry.num, end: entry.num });
                          setBoxOpen(false);
                        }
                      : undefined
                  }
                >
                  <span className="fg-code-ln-num">{entry.num}</span>
                  {onQuoteLines && (
                    <button
                      type="button"
                      className="fg-code-add-btn"
                      data-code-line-quote={entry.num}
                      aria-label={`引用第 ${entry.num} 行`}
                      data-tooltip="点击引用此行（拖选可多行）"
                      onPointerDown={(e) => {
                        if (e.button !== 0) return;
                        e.stopPropagation();
                        e.preventDefault();
                        if (e.shiftKey && selectedRange) {
                          setSelectedRange({ start: selectedRange.start, end: entry.num });
                          setBoxOpen(true);
                          return;
                        }
                        dragAnchorRef.current = entry.num;
                        setSelectedRange({ start: entry.num, end: entry.num });
                        setBoxOpen(false);
                      }}
                    >
                      <svg width="10" height="10" viewBox="0 0 12 12" fill="none" aria-hidden="true">
                        <path d="M6 2.25v7.5M2.25 6h7.5" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" />
                      </svg>
                    </button>
                  )}
                </span>
                <span className="fg-code-text">
                  {entry.spans.length === 1 && entry.spans[0].text === '' ? (
                    '\n'
                  ) : (
                    entry.spans.map((sp, sIdx) =>
                      sp.kind === 'plain' ? (
                        <React.Fragment key={sIdx}>{sp.text}</React.Fragment>
                      ) : (
                        <span key={sIdx} className={`fg-syn-${sp.kind}`}>
                          {sp.text}
                        </span>
                      ),
                    )
                  )}
                </span>
              </div>
              {showInlineBox && (
                <div className="fg-code-quote-row" data-code-quote-box="true">
                  <div className="fg-code-quote-gutter-spacer" aria-hidden="true" />
                  <div className="fg-code-quote-cell">
                    <div className="fg-code-quote-box">
                      <textarea
                        ref={textareaRef}
                        className="fg-code-quote-input"
                        data-code-quote-input="true"
                        rows={2}
                        placeholder="添加评论..."
                        aria-label={`为 ${displayName} 第 ${rangeMin === rangeMax ? rangeMin : `${rangeMin}-${rangeMax}`} 行添加评论`}
                        value={commentText}
                        onChange={(e) => setCommentText(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Escape') {
                            e.preventDefault();
                            closeBox();
                          } else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                            e.preventDefault();
                            commitQuote(Boolean(canSend));
                          }
                        }}
                      />
                      <div className="fg-code-quote-foot">
                        <span className="fg-code-quote-hint is-num">
                          <span className="fg-code-quote-loc">
                            {rangeMin === rangeMax ? `${displayName}:L${rangeMin}` : `${displayName}:L${rangeMin}-L${rangeMax}`}
                          </span>
                          <span className="fg-code-quote-kbd">⌘⏎ 发送</span>
                        </span>
                        <div className="fg-code-quote-actions">
                          <button
                            type="button"
                            className="fg-code-quote-cancel-btn"
                            data-code-quote-cancel="true"
                            onClick={closeBox}
                          >
                            取消
                          </button>
                          <button
                            type="button"
                            className="fg-code-quote-insert-btn"
                            data-code-quote-insert="true"
                            onClick={() => commitQuote(false)}
                          >
                            <ShellIcon name="quote" />
                            <span>引用</span>
                          </button>
                          <button
                            type="button"
                            className="fg-code-quote-send-btn"
                            data-code-quote-send="true"
                            aria-label="立即发送"
                            data-tooltip="立即发送 (⌘⏎)"
                            disabled={!canSend}
                            onClick={() => commitQuote(true)}
                          >
                            <ShellIcon name="arrowUp" />
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              )}
            </React.Fragment>
          );
        })}
      </div>
    </div>
  );
}
