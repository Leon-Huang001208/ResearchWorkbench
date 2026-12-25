import { createToastController } from './toast.mjs';
import { createTooltipController } from './tooltip.mjs';

const toastController = createToastController();
const tooltipController = createTooltipController();
tooltipController.mount();
if (typeof window !== 'undefined') {
  window.__RWB_TOAST__ = toastController;
}

const base =
  typeof globalThis.__RWB_BASE_PATH__ === 'string' &&
  /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(globalThis.__RWB_BASE_PATH__)
    ? globalThis.__RWB_BASE_PATH__
    : '';

const rootEl = document.getElementById('office-addin-root');
if (rootEl) {
  import(`${base}/static/shell-dist/shell.js`)
    .then(({ mountOfficeAddin }) => {
      if (typeof mountOfficeAddin !== 'function') {
        throw new Error('office_addin_entry_missing');
      }
      mountOfficeAddin(rootEl);
    })
    .catch((err) => {
      rootEl.textContent = `无法加载 Office 助手资源：${err instanceof Error ? err.message : String(err)}`;
    });
}
