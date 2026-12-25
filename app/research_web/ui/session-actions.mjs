/**
 * Session action menus, rename/delete/purge dialogs, and Office document editor controller.
 */
import { renderProjectEditor } from './conversation-navigation.mjs';
import { projectMenuPosition, renderSessionMenu, sessionMenuPosition } from './conversation-menus.mjs';
import { researchSessionPage } from './core.mjs';
import {
  documentCreationPayload,
  documentEditValue,
  documentTargets,
  renderDeleteConfirm,
  renderDocumentEditor,
  renderPurgeConfirm,
  renderRename,
} from './views.mjs';

export function createSessionActions({
  api,
  root,
  getCatalog,
  getState,
  conversationNavigation,
  loadCatalog,
  showRoute,
  render,
  setSuccess,
  safeLog,
  document = globalThis.document,
  window = globalThis.window,
  history = globalThis.history,
}) {
  let renameDraft = null;
  let renameSession = null;
  let deleteSession = null;
  let purgeSession = null;
  let sessionMenu = null;
  let sessionActionBusy = false;
  let sessionActionError = '';
  let documentEditor = null;
  let projectMenuOpenTimer = null;
  let projectMenuCloseTimer = null;

  function cancelProjectMenuTimers() {
    clearTimeout(projectMenuOpenTimer);
    clearTimeout(projectMenuCloseTimer);
  }

  function paintSessionMenu({ focusProjects = false, focusParent = false } = {}) {
    const old = root.querySelector('.session-action-menu');
    const session = getCatalog().sessions.find((row) => row.id === sessionMenu?.id);
    if (!old || !session || !sessionMenu) return;
    const active = document.activeElement;
    const hadFocus = old.contains(active);
    const identity = Object.entries(active?.dataset || {});
    const holder = document.createElement('div');
    holder.innerHTML = renderSessionMenu({
      session,
      position: sessionMenu,
      navigation: conversationNavigation.state(session.mode),
      move: sessionMenu.move || null,
    });
    old.replaceWith(holder.firstElementChild);
    const menu = root.querySelector('.session-action-menu');
    if (focusProjects) {
      menu.querySelector('.session-project-menu [role="menuitemradio"]')?.focus({ preventScroll: true });
    } else if (focusParent) {
      menu.querySelector('[data-nav-move-menu]')?.focus({ preventScroll: true });
    } else if (hadFocus) {
      (
        [...menu.querySelectorAll('button,a')].find(
          (node) => identity.length && identity.every(([key, value]) => node.dataset[key] === value),
        ) || menu.querySelector('[data-nav-move-menu]')
      )?.focus?.({ preventScroll: true });
    }
  }

  function openProjectMenu(button, focusProjects = false) {
    if (!sessionMenu || sessionMenu.id !== button.dataset.navMoveMenu || button.disabled) return;
    cancelProjectMenuTimers();
    const rect = button.getBoundingClientRect();
    const owner = button.closest('.session-action-menu')?.getBoundingClientRect() || rect;
    sessionMenu.move = projectMenuPosition(
      { left: owner.left, right: owner.right, top: rect.top },
      { width: window.innerWidth, height: window.innerHeight },
    );
    paintSessionMenu({ focusProjects });
  }

  function deferProjectMenuClose() {
    clearTimeout(projectMenuCloseTimer);
    const id = sessionMenu?.id;
    projectMenuCloseTimer = setTimeout(() => {
      if (sessionMenu?.id === id && sessionMenu.move) {
        sessionMenu.move = null;
        paintSessionMenu();
      }
    }, 220);
  }

  function bindPointerEvents() {
    root.addEventListener('pointerover', (event) => {
      if (event.pointerType !== 'mouse') return;
      const child = event.target.closest?.('.session-project-menu');
      if (child) {
        cancelProjectMenuTimers();
        return;
      }
      const button = event.target.closest?.('[data-nav-move-menu]');
      if (button && sessionMenu?.id === button.dataset.navMoveMenu && !button.disabled) {
        clearTimeout(projectMenuCloseTimer);
        if (!sessionMenu.move) {
          clearTimeout(projectMenuOpenTimer);
          const id = sessionMenu.id;
          projectMenuOpenTimer = setTimeout(() => {
            if (sessionMenu?.id === id && button.isConnected) openProjectMenu(button);
          }, 120);
        }
      } else if (event.target.closest?.('.session-action-menu')) {
        clearTimeout(projectMenuOpenTimer);
        if (sessionMenu?.move) deferProjectMenuClose();
      }
    });
    root.addEventListener('pointerout', (event) => {
      if (event.pointerType !== 'mouse') return;
      const menu = event.target.closest?.('.session-action-menu');
      if (menu && !menu.contains(event.relatedTarget)) {
        clearTimeout(projectMenuOpenTimer);
        if (sessionMenu?.move) deferProjectMenuClose();
      }
    });
  }

  function overlaysHtml() {
    const state = getState();
    const catalog = getCatalog();
    const menuSession = sessionMenu ? catalog.sessions.find((item) => item.id === sessionMenu.id) : null;
    const menu = menuSession
      ? renderSessionMenu({
          session: menuSession,
          position: sessionMenu,
          navigation: conversationNavigation.state(menuSession.mode),
          move: sessionMenu.move || null,
        })
      : '';
    const dialog = renameSession
      ? renderRename(renameDraft || '', sessionActionError, sessionActionBusy)
      : deleteSession
        ? renderDeleteConfirm(deleteSession, sessionActionError, sessionActionBusy)
        : purgeSession
          ? renderPurgeConfirm(purgeSession, sessionActionError, sessionActionBusy)
          : '';
    const editor = documentEditor?.sessionId === state.detail?.id ? renderDocumentEditor(documentEditor) : '';
    return menu + dialog + renderProjectEditor(conversationNavigation.state(state.route.page)) + editor;
  }

  function resetOnRoute() {
    cancelProjectMenuTimers();
    renameDraft = null;
    renameSession = null;
    deleteSession = null;
    purgeSession = null;
    sessionMenu = null;
    sessionActionBusy = false;
    sessionActionError = '';
  }

  function resetOnEscape() {
    const focusSession = sessionMenu?.id || renameSession?.id || deleteSession?.id || purgeSession?.id;
    renameDraft = null;
    renameSession = null;
    deleteSession = null;
    purgeSession = null;
    sessionMenu = null;
    sessionActionError = '';
    return focusSession;
  }

  function handleEscapeOrMenuKey(event) {
    if (sessionMenu?.move && ['Escape', 'ArrowLeft'].includes(event.key)) {
      event.preventDefault();
      cancelProjectMenuTimers();
      sessionMenu.move = null;
      paintSessionMenu({ focusParent: true });
      return true;
    }
    if (sessionMenu && event.key === 'Escape') {
      event.preventDefault();
      const id = sessionMenu.id;
      sessionMenu = null;
      render();
      [...root.querySelectorAll('[data-session-menu]')].find((node) => node.dataset.sessionMenu === id)?.focus?.({
        preventScroll: true,
      });
      return true;
    }
    return false;
  }

  function handleInput(target) {
    const documentForm = target.closest?.('#document-edit-form');
    if (documentForm && documentEditor) {
      const fields = new FormData(documentForm);
      documentEditor.draft = {
        target: Number(fields.get('target')),
        value: String(fields.get('value') || ''),
        mode: String(fields.get('mode')),
        value_type: String(fields.get('value_type') || 'string'),
      };
      return true;
    }
    const creationForm = target.closest?.('#document-create-form');
    if (creationForm && documentEditor?.creating && !documentEditor.busy) {
      documentEditor.draft = Object.fromEntries(new FormData(creationForm));
      return true;
    }
    if (target.id === 'rename-title') {
      renameDraft = target.value;
      return true;
    }
    return false;
  }

  function handleChange(target) {
    if (target.matches?.('[data-document-target]') && documentEditor) {
      const selected = documentTargets(documentEditor.result)[Number(target.value)];
      const input = target.closest('form')?.querySelector('textarea[name=value]');
      if (selected && input) {
        input.value = String(selected.value);
        const type = target.closest('form')?.querySelector('select[name=value_type]');
        if (type) {
          type.value =
            typeof selected.value === 'number'
              ? 'number'
              : typeof selected.value === 'boolean'
                ? 'boolean'
                : 'string';
        }
        documentEditor.draft = null;
      }
      return true;
    }
    return false;
  }

  async function handleSubmit(form) {
    const state = getState();
    if (form.id === 'document-create-form') {
      const editor = documentEditor;
      if (!editor || editor.busy || editor.sessionId !== state.detail?.id) return true;
      editor.draft = Object.fromEntries(new FormData(form));
      let body;
      try {
        body = documentCreationPayload({ ...editor.draft, format: editor.creating });
      } catch (error) {
        editor.error = error.message;
        render();
        return true;
      }
      editor.busy = true;
      editor.error = '';
      render();
      try {
        const result = await api.documentOperation(editor.sessionId, body);
        if (documentEditor !== editor || editor.sessionId !== state.detail?.id) return true;
        editor.lastResult = result;
        if (result.status !== 'completed' || !result.output) {
          editor.error = '生成未完成：' + (result.code || result.status);
          return true;
        }
        const read = await api.documentOperation(editor.sessionId, {
          format: body.format,
          operation: 'read',
          mode: 'file',
          file_id: result.output.id,
        });
        if (documentEditor !== editor || editor.sessionId !== state.detail?.id) return true;
        if (read.status !== 'completed') {
          editor.error = '文件已生成，但读回未完成；可刷新文件列表下载。';
          return true;
        }
        editor.creating = null;
        editor.file = result.output;
        editor.result = { ...read, output: result.output };
        editor.draft = null;
        await showRoute();
      } catch (error) {
        if (documentEditor === editor) editor.error = error.message;
      } finally {
        editor.busy = false;
        render();
      }
      return true;
    }
    if (form.id === 'document-edit-form') {
      const editor = documentEditor;
      if (!editor || editor.busy || editor.sessionId !== state.detail?.id) {
        safeLog('document_form_rejected', {
          status: !editor ? 'missing_editor' : editor.busy ? 'busy' : 'session_changed',
        });
        return true;
      }
      const values = new FormData(form);
      const target = documentTargets(editor.result)[Number(values.get('target'))];
      if (!target) {
        safeLog('document_form_rejected', { status: 'target_missing' });
        return true;
      }
      const value = String(values.get('value') ?? '');
      const change = { ...target.change };
      if (change.kind === 'cell') {
        try {
          change.value = documentEditValue(value, String(values.get('value_type') || 'string'));
        } catch (error) {
          editor.error = error.message;
          render();
          return true;
        }
      } else {
        change.text = value;
      }
      editor.draft = {
        target: Number(values.get('target')),
        value,
        mode: String(values.get('mode')),
        value_type: String(values.get('value_type') || 'string'),
      };
      editor.busy = true;
      editor.error = '';
      render();
      try {
        const result = await api.documentOperation(editor.sessionId, {
          format: editor.result.format,
          operation: 'modify',
          mode: String(values.get('mode')),
          file_id: editor.file.id,
          expected_sha256: editor.result.sha256,
          changes: [change],
        });
        if (documentEditor !== editor || state.detail?.id !== editor.sessionId) return true;
        editor.lastResult = result;
        if (result.status === 'completed' && result.output) {
          const read = await api.documentOperation(editor.sessionId, {
            format: result.format,
            operation: 'read',
            mode: 'file',
            file_id: result.output.id,
          });
          if (documentEditor !== editor || state.detail?.id !== editor.sessionId) return true;
          if (read.status !== 'completed') {
            editor.error = '新文件已生成，但读回未完成；原编辑内容仍保留。';
            return true;
          }
          editor.file = result.output;
          editor.result = { ...read, output: result.output };
          editor.draft = null;
          await showRoute();
        } else {
          editor.error = `未完成修改：${result.code || result.status}`;
        }
      } catch (error) {
        if (documentEditor === editor) editor.error = error.message;
      } finally {
        editor.busy = false;
        render();
      }
      return true;
    }
    if (form.id === 'rename-form') {
      const id = renameSession?.id;
      const title = String(new FormData(form).get('title') || '').trim();
      if (!id || !title || sessionActionBusy) {
        sessionActionError = '会话名称不能为空。';
        render();
        return true;
      }
      sessionActionBusy = true;
      sessionActionError = '';
      render();
      try {
        const result = await api.rename(id, title);
        if (state.detail?.id === id) state.detail.title = result.title || title;
        renameSession = null;
        renameDraft = null;
        setSuccess('会话名称已更新。');
        await loadCatalog(['sessions']);
      } catch (error) {
        sessionActionError = error.message;
      } finally {
        sessionActionBusy = false;
        render();
      }
      return true;
    }
    if (form.id === 'delete-session-form') {
      if (!deleteSession?.id || sessionActionBusy) return true;
      const removed = deleteSession;
      sessionActionBusy = true;
      sessionActionError = '';
      render();
      try {
        await api.deleteSession(removed.id);
        deleteSession = null;
        setSuccess('会话已移至“已删除”，将在 30 天后永久删除。');
        if (state.route.sessionId === removed.id) {
          history.pushState(null, '', `#/${researchSessionPage(removed)}`);
          await showRoute();
        }
        await loadCatalog(['sessions']);
      } catch (error) {
        sessionActionError = error.message;
      } finally {
        sessionActionBusy = false;
        render();
      }
      return true;
    }
    if (form.id === 'purge-session-form') {
      if (!purgeSession?.id || sessionActionBusy) return true;
      const removed = purgeSession;
      sessionActionBusy = true;
      sessionActionError = '';
      render();
      try {
        await api.purgeSession(removed.id);
        purgeSession = null;
        setSuccess('会话及其 DSH 日志、附件、数据集和产物已永久删除。');
        await loadCatalog(['deletedSessions', 'sessions']);
      } catch (error) {
        sessionActionError = error.message;
      } finally {
        sessionActionBusy = false;
        render();
      }
      return true;
    }
    return false;
  }

  async function handleClick({ event, data, button, clickedNavigationRect }) {
    const state = getState();
    const catalog = getCatalog();
    if ('sessionMenu' in data) {
      const id = data.sessionMenu;
      if (sessionMenu?.id === id) {
        sessionMenu = null;
        render();
        return true;
      }
      cancelProjectMenuTimers();
      const rect = clickedNavigationRect || button.getBoundingClientRect();
      const { left, top } = sessionMenuPosition(rect, { width: window.innerWidth, height: window.innerHeight });
      sessionMenu = { id, left, top };
      sessionActionError = '';
      render();
      document.querySelector('.session-action-menu [role="menuitem"]')?.focus({ preventScroll: true });
      return true;
    }
    if ('menuRename' in data) {
      renameSession = catalog.sessions.find((item) => item.id === data.menuRename) || null;
      if (renameSession) {
        renameDraft = renameSession.title || '';
        sessionMenu = null;
        sessionActionError = '';
        render();
        document.querySelector('#rename-title')?.focus();
        document.querySelector('#rename-title')?.select();
      }
      return true;
    }
    if ('menuDelete' in data) {
      deleteSession = catalog.sessions.find((item) => item.id === data.menuDelete) || null;
      if (deleteSession) {
        sessionMenu = null;
        sessionActionError = '';
        render();
        document.querySelector('#delete-session-form button[type="submit"]')?.focus();
      }
      return true;
    }
    if ('renameHistory' in data) {
      event.preventDefault();
      renameSession = catalog.sessions.find((item) => item.id === data.renameHistory) || null;
      if (renameSession) {
        renameDraft = renameSession.title || '';
        sessionMenu = null;
        sessionActionError = '';
        render();
        document.querySelector('#rename-title')?.focus();
        document.querySelector('#rename-title')?.select();
      }
      return true;
    }
    if ('deleteHistory' in data) {
      event.preventDefault();
      deleteSession = catalog.sessions.find((item) => item.id === data.deleteHistory) || null;
      if (deleteSession) {
        sessionMenu = null;
        sessionActionError = '';
        render();
        document.querySelector('#delete-session-form button[type="submit"]')?.focus();
      }
      return true;
    }
    if ('cancelRename' in data) {
      const id = renameSession?.id;
      renameDraft = null;
      renameSession = null;
      sessionActionError = '';
      render();
      if (id) document.querySelector(`[data-session-menu="${id}"]`)?.focus({ preventScroll: true });
      return true;
    }
    if ('cancelDelete' in data) {
      const id = deleteSession?.id;
      deleteSession = null;
      sessionActionError = '';
      render();
      if (id) document.querySelector(`[data-session-menu="${id}"]`)?.focus({ preventScroll: true });
      return true;
    }
    if ('cancelPurge' in data) {
      purgeSession = null;
      sessionActionError = '';
      render();
      return true;
    }
    if ('restoreSession' in data) {
      if (sessionActionBusy) return true;
      sessionActionBusy = true;
      state.error = '';
      render();
      try {
        await api.restoreSession(data.restoreSession);
        setSuccess('会话已恢复。');
        await loadCatalog(['deletedSessions', 'sessions']);
      } catch (error) {
        state.error = error.message;
      } finally {
        sessionActionBusy = false;
        render();
      }
      return true;
    }
    if ('purgeSession' in data) {
      purgeSession = catalog.deletedSessions.find((item) => item.id === data.purgeSession) || null;
      sessionActionError = '';
      render();
      document.querySelector('#purge-session-form button[type="submit"]')?.focus();
      return true;
    }
    if ('documentCreate' in data && ['docx', 'xlsx', 'pptx'].includes(data.documentCreate) && state.detail?.id) {
      documentEditor = {
        creating: data.documentCreate,
        file: { name: '新文件' },
        sessionId: state.detail.id,
        busy: false,
        error: '',
        draft: null,
      };
      render();
      return true;
    }
    if ('documentClose' in data) {
      documentEditor = null;
      render();
      return true;
    }
    if ('documentOpen' in data) {
      const file = state.detail?.files?.find((item) => item.id === data.documentOpen);
      const format = file?.name?.split('.').pop()?.toLowerCase();
      if (!file || !['docx', 'xlsx', 'pptx'].includes(format)) return true;
      const editor = { file, sessionId: state.detail.id, busy: true, result: null, error: '' };
      documentEditor = editor;
      render();
      try {
        const result = await api.documentOperation(editor.sessionId, {
          format,
          operation: 'read',
          mode: 'file',
          file_id: file.id,
        });
        if (documentEditor === editor && state.detail?.id === editor.sessionId) editor.result = result;
      } catch (error) {
        if (documentEditor === editor) editor.error = error.message;
      } finally {
        editor.busy = false;
        render();
      }
      return true;
    }
    return false;
  }

  function closeBackdrop() {
    renameDraft = null;
    renameSession = null;
    deleteSession = null;
    purgeSession = null;
    sessionActionError = '';
    render();
  }

  function dismissOutsideMenu(clickTarget) {
    if (sessionMenu && !clickTarget?.closest?.('.session-action-menu') && !clickTarget?.closest?.('[data-session-menu]')) {
      sessionMenu = null;
      render();
    }
  }

  return {
    get sessionMenu() {
      return sessionMenu;
    },
    set sessionMenu(val) {
      sessionMenu = val;
    },
    get documentEditorBusy() {
      return Boolean(documentEditor?.busy);
    },
    bindPointerEvents,
    cancelProjectMenuTimers,
    openProjectMenu,
    paintSessionMenu,
    overlaysHtml,
    resetOnRoute,
    resetOnEscape,
    handleEscapeOrMenuKey,
    handleInput,
    handleChange,
    handleSubmit,
    handleClick,
    closeBackdrop,
    dismissOutsideMenu,
  };
}
