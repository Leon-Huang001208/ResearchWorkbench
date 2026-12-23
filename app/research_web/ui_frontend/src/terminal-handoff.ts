// Both workspaces use the same hash router. Never persist a question across a page reload.
let pending: { owner: string; text: string; created: number } | undefined;

export function queuePrompt(owner: string, text: string, now = Date.now()) {
  pending = { owner, text: text.trim(), created: now };
}

export function takePrompt(owner: string, now = Date.now()): string {
  const item = pending;
  pending = undefined;
  if (!item || !owner || item.owner !== owner) return '';
  const age = now - item.created;
  return age >= 0 && age < 120_000 ? item.text : '';
}
