/** Login stays standalone; old /account links enter the authenticated workspace. */
import { createAccountAPI, legacyAccountTarget } from './account-api.mjs';
import { safeLog } from '../static/core.mjs';
const rawBasePath = typeof document !== 'undefined' ? (document.querySelector?.('meta[name="rwb-base-path"]')?.getAttribute?.('content') || '') : '';
const basePath = /^(?:\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(rawBasePath) ? rawBasePath : '';
globalThis.__RWB_BASE_PATH__ = basePath;
const withBase = p => (!basePath || typeof p !== 'string' || !p.startsWith('/') || p.startsWith('//') || p === basePath || p.startsWith(`${basePath}/`)) ? p : `${basePath}${p}`;
const target = legacyAccountTarget(location.pathname);
if (target) {
  document.getElementById('heading').textContent = '正在打开账号资料…';
  document.getElementById('description').textContent = '';
  location.replace(target);
} else {
  const form = document.getElementById('login-form');
  const message = document.getElementById('message');
  const toggle = document.getElementById('password-toggle');
  const api = createAccountAPI({logger:safeLog});
  let busy = false;
  form.hidden = false;
  if (toggle && typeof toggle.addEventListener === 'function') {
    toggle.addEventListener('click', () => {
      const pw = form.elements.password;
      const show = pw.type === 'password';
      pw.type = show ? 'text' : 'password';
      toggle.setAttribute('aria-pressed', String(show));
      toggle.setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
      pw.focus?.({ preventScroll: true });
    });
  }
  form.addEventListener('submit', event => {
    event.preventDefault(); if(busy)return;
    busy=true; const button=form.querySelector('button[type="submit"]')||form.querySelector('button');button.disabled=true;button.textContent='正在登录…';form.setAttribute('aria-busy','true');message.textContent='正在登录…';
    void (async()=>{
      try {const result=await api('login','POST',{username:form.elements.username.value,password:form.elements.password.value,return_to:new URLSearchParams(location.search).get('return_to')});
        if (typeof BroadcastChannel === 'function') {
          try {
            const channel = new BroadcastChannel(`rwb-session${basePath}`);
            channel.postMessage('invalidate');
            channel.close();
          } catch { safeLog('session_notification_failed'); }
        }
        try{sessionStorage.removeItem('rwb.bridge-landing.v1');}catch{}
        location.assign(withBase(result.return_to||'/'));
      }
      catch(error){message.textContent=error.message;safeLog('account_login_failed',{status:error.status||0});}
      finally {form.elements.password.value='';busy=false;button.disabled=false;button.textContent='登录';form.setAttribute('aria-busy','false');}
    })();
  });
}
