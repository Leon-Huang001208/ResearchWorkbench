import { notifyToast } from '../components';
import { queuePrompt } from '../terminal-handoff';

export const LOGIC_INTAKE_HANDOFF_KEY = 'rwb.logic.intake_handoff.v1';

export interface LogicIntakeHandoffPayload {
  title: string;
  text: string;
  source_label?: string;
  evidence_tier?: 'L0' | 'L1' | 'L2';
  doc_date?: string;
  target_symbol?: string;
  target_theme_slug?: string;
  origin_href?: string;
}

export interface FinGPTHandoffPayload {
  prompt: string;
  title?: string;
  toastPrefix?: string;
}

export function normalizeLogicIntakeDate(raw?: string | null): string {
  const s = String(raw || '').trim();
  const matched = s.match(/(\d{4}-\d{2}-\d{2})/);
  return matched ? matched[1] : new Date().toISOString().slice(0, 10);
}

export function handoffToLogicIntake(payload: LogicIntakeHandoffPayload): void {
  if (typeof window === 'undefined') return;
  const title = String(payload.title || '').trim();
  const text = String(payload.text || title || '').trim();
  const record = {
    title,
    text,
    source_label: String(payload.source_label || '').trim() || undefined,
    evidence_tier: payload.evidence_tier || 'L2',
    doc_date: normalizeLogicIntakeDate(payload.doc_date),
    target_symbol: String(payload.target_symbol || '').trim() || undefined,
    ...(payload.target_theme_slug ? { target_theme_slug: payload.target_theme_slug } : {}),
    origin_href: String(payload.origin_href || '').trim() || window.location.hash || '#/intel',
  };
  try {
    window.sessionStorage.setItem(LOGIC_INTAKE_HANDOFF_KEY, JSON.stringify(record));
  } catch {
    // Ignore storage quota or private-mode restrictions.
  }
  notifyToast(`已送入逻辑拆解：「${title.slice(0, 22) || '情报内容'}」`, { tone: 'info' });
  window.location.hash = '#/frameworks?intake=1';
}

/**
 * Prefill `#/fingpt?view=ask` with a structured research prompt via `queuePrompt`.
 * Never auto-sends: user reviews and edits the prompt inside FinGPT before submitting.
 */
export function handoffToFinGPT(
  input: string | FinGPTHandoffPayload,
  fallbackTitle = '情报内容',
): void {
  if (typeof window === 'undefined') return;
  const prompt = typeof input === 'string' ? input.trim() : String(input.prompt || '').trim();
  if (!prompt) return;
  const title =
    typeof input === 'string'
      ? fallbackTitle
      : String(input.title || fallbackTitle).trim() || '情报内容';
  const toastPrefix =
    typeof input === 'string'
      ? '准备带入 FinGPT'
      : String(input.toastPrefix || '准备带入 FinGPT').trim() || '准备带入 FinGPT';
  const account = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  queuePrompt(String(account || 'single-user'), prompt);
  notifyToast(`${toastPrefix}：「${title.slice(0, 22) || '情报内容'}」（未自动发送）`, {
    tone: 'info',
  });
  if (window.location.hash === '#/fingpt?view=ask') {
    window.dispatchEvent(new CustomEvent('rwb:fingpt-prefill'));
  } else {
    window.location.hash = '#/fingpt?view=ask';
  }
}
