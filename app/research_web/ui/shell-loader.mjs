export const isHttpBrowserSession =
  typeof window !== 'undefined' &&
  /^https?:$/i.test(String(window.location?.protocol || '')) &&
  typeof fetch === 'function';

const MAX_RECOVERY_TRIES = 30;
const RECOVERY_INTERVAL_MS = 2000;

let shellRecoveryStarted = false;
let shellRecoveryTimer = null;

function staticPath(path) {
  return `${globalThis.__RWB_BASE_PATH__ || ''}${path}`;
}

async function probeShellBundle(tag) {
  try {
    const res = await fetch(`${staticPath('/static/shell-dist/shell.js')}?${tag}&t=${Date.now()}`, {
      method: 'GET',
      headers: { Range: 'bytes=0-0' },
      cache: 'no-store',
    });
    res.body?.cancel?.();
    return res.status === 200 || res.status === 206;
  } catch {
    return false;
  }
}

export function startShellRecoveryPolling({ onStatus } = {}) {
  if (!isHttpBrowserSession || shellRecoveryStarted) return;
  shellRecoveryStarted = true;
  let tries = 0;
  const poll = async () => {
    shellRecoveryTimer = null;
    tries += 1;
    onStatus?.({ state: 'probing', tries, max: MAX_RECOVERY_TRIES });
    const ready = await probeShellBundle(`recover=${tries}`);
    if (ready) {
      onStatus?.({ state: 'ready', tries, max: MAX_RECOVERY_TRIES });
      window.location.reload();
      return;
    }
    if (tries < MAX_RECOVERY_TRIES) {
      onStatus?.({ state: 'waiting', tries, max: MAX_RECOVERY_TRIES });
      shellRecoveryTimer = window.setTimeout(poll, RECOVERY_INTERVAL_MS);
    } else {
      shellRecoveryStarted = false;
      onStatus?.({ state: 'paused', tries, max: MAX_RECOVERY_TRIES });
    }
  };
  shellRecoveryTimer = window.setTimeout(poll, RECOVERY_INTERVAL_MS);
}

export async function importWorkbenchShell() {
  const baseUrl = staticPath('/static/shell-dist/shell.js');
  try {
    return await import(baseUrl);
  } catch (firstErr) {
    if (!isHttpBrowserSession) throw firstErr;
    for (let attempt = 1; attempt <= 3; attempt += 1) {
      await new Promise((resolve) => window.setTimeout(resolve, 1000 * attempt));
      let shouldRetry = false;
      try {
        const probe = await fetch(`${baseUrl}?probe=${attempt}&t=${Date.now()}`, {
          method: 'GET',
          headers: { Range: 'bytes=0-0' },
          cache: 'no-store',
        });
        probe.body?.cancel?.();
        shouldRetry = [200, 206, 502, 503, 504].includes(probe.status);
      } catch {
        shouldRetry = true;
      }
      if (!shouldRetry) throw firstErr;
      try {
        return await import(`${baseUrl}?retry=${attempt}&t=${Date.now()}`);
      } catch (retryErr) {
        if (attempt === 3) throw retryErr;
      }
    }
    throw firstErr;
  }
}

export function renderShellRecoveryView(root) {
  if (root.querySelector?.('.shell-recovery-view[data-shell-unavailable="1"]')) {
    return;
  }
  const refreshIcon =
    '<svg class="rwb-shell-recovery-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13.5 8a5.5 5.5 0 1 1-1.45-3.72"/><path d="M13.5 2.75v2.75h-2.75"/></svg>';
  root.innerHTML = `<main id="main" class="shell-recovery-view" data-shell-unavailable="1" data-recovery-state="waiting">
    <section class="rwb-shell-recovery-stage" aria-labelledby="rwb-shell-recovery-title">
      <div class="rwb-shell-recovery-logo" aria-hidden="true">
        <img src="${staticPath('/static/assets/brand/brand-mark.png')}" alt="" width="40" height="44" decoding="async" />
      </div>
      <h1 id="rwb-shell-recovery-title" class="rwb-shell-recovery-title">正在更新工作台</h1>
      <div class="rwb-shell-recovery-track" aria-hidden="true">
        <span class="rwb-shell-recovery-bar"></span>
      </div>
      <p class="rwb-shell-recovery-meta" data-shell-meta role="status" aria-live="polite">构建就绪后将自动重新加载</p>
      <div class="rwb-shell-recovery-actions">
        <button type="button" data-shell-reload="1" class="rwb-shell-recovery-action">${refreshIcon}<span>立即刷新</span></button>
        <button type="button" data-shell-probe="1" class="rwb-shell-recovery-action is-subtle" hidden>重新探测</button>
      </div>
    </section>
  </main>`;

  const mainEl = root.querySelector('.shell-recovery-view');
  const metaEl = root.querySelector('[data-shell-meta]');
  const reloadBtn = root.querySelector('[data-shell-reload]');
  const probeBtn = root.querySelector('[data-shell-probe]');

  const updateStatus = ({ state, tries = 0, max = MAX_RECOVERY_TRIES } = {}) => {
    if (mainEl) mainEl.dataset.recoveryState = state || 'waiting';
    if (state === 'ready') {
      if (metaEl) metaEl.textContent = '更新已就绪，正在进入工作台…';
      if (probeBtn) probeBtn.hidden = true;
      return;
    }
    if (state === 'paused') {
      if (metaEl) metaEl.textContent = '等待时间较长，请确认前端构建完成后重试';
      if (probeBtn) probeBtn.hidden = false;
      return;
    }
    if (probeBtn) probeBtn.hidden = true;
    if (metaEl && tries > 0) {
      metaEl.textContent = `构建就绪后将自动重新加载 · ${tries}/${max}`;
    }
  };

  reloadBtn?.addEventListener(
    'click',
    () => {
      reloadBtn.disabled = true;
      reloadBtn.classList.add('is-busy');
      const label = reloadBtn.querySelector('span');
      if (label) label.textContent = '正在刷新…';
      window.location.reload();
    },
    { once: true },
  );

  probeBtn?.addEventListener('click', async () => {
    if (probeBtn.disabled) return;
    probeBtn.disabled = true;
    probeBtn.textContent = '探测中…';
    const ready = await probeShellBundle('manual=1');
    if (ready) {
      updateStatus({ state: 'ready' });
      window.location.reload();
      return;
    }
    probeBtn.disabled = false;
    probeBtn.textContent = '重新探测';
    if (!shellRecoveryStarted) {
      updateStatus({ state: 'waiting', tries: 0, max: MAX_RECOVERY_TRIES });
      startShellRecoveryPolling({ onStatus: updateStatus });
    }
  });

  startShellRecoveryPolling({ onStatus: updateStatus });
}
