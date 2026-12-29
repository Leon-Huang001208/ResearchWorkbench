/**
 * FinGPT & research-composer host bridge decoupled from app.mjs.
 * Owns FinGPT React workspace model assembly, session/workflow bootstrap,
 * Tabbit/slash/composer-menu state, and delegated composer/session DOM handlers.
 */
import { terminalModel } from './fingpt-terminal.mjs';
import { bindHarnessesCatalogSync, createOptimisticModelSwitcher } from './fingpt-harness-client.mjs';
import { handleSpecialistBudgetChange } from './specialist-panel.mjs';
import {
  closedComposerMenu,
  openComposerMenu,
  composerMenuRows,
  composerMenuKey,
  composerSlashQuery,
  consumeComposerSlash,
  nextComposerFormats,
} from './composer-menu.mjs';
import { captureQuestionForm, actionQuestion, collectQuestionGroup, questionStateKey } from './questionnaire.mjs';
import { isRunning, sessionHash } from './core.mjs';
import { canUploadToSession, createUploadHandler } from './uploads.mjs';
import { downloadAnswer } from './answer-actions.mjs';
import { copyResearchText } from './views.mjs';
import { researchRecipes } from './research-report.mjs';
import { removeTabbitMentionQuery, slashKey, skillMatches, tabbitKey, tabbitMentionQuery } from './composer.mjs';
import { fingptWorkspaceModel } from './shell-bridge.mjs';

export function createFinGPTHostBridge({
  api,
  root,
  controller,
  state,
  catalog,
  questionDrafts,
  researchBots,
  capabilityActions,
  clipboardActions,
  datasetReference,
  confirmDialog,
  getSelectedWorkspace,
  getDossierDraftOpening,
  getPageGeneration,
  getGlobalSearch,
  closeGlobalSearch,
  getCopiedTransient,
  setSuccess,
  isContextOpen,
  openContextPanel,
  sendBlockReason,
  retryBlockReason,
  loadCatalog,
  showRoute,
  render,
  safeLog,
}) {
  const answerFeedback = new Map();
  const tabbitGrants = new Set();
  const workflowVersions = new Map();

  let slashOpen = false;
  let slashIndex = 0;
  let tabbitOpen = false;
  let tabbitLoading = false;
  let tabbitIndex = 0;
  let tabbitCandidates = [];
  let tabbitRequest = 0;
  let composerMenu = closedComposerMenu();
  let quickCategory = '';
  let researchDraftRoute = { page: 'fingpt', sessionId: null };
  let researchStage = null;
  let questionAdvanceUntil = 0;
  let questionAdvanceKey = '';

  const configureComposerModel = createOptimisticModelSwitcher({
    state,
    catalog,
    api,
    render,
    safeLog,
    notify: (message, options) => globalThis.__RWB_TOAST__?.show?.(message, options),
    onBuiltinEngineChange: (engine) => {
      if (!state.route.sessionId) {
        try {
          controller.setTerminalOptions(engine);
        } catch {
          safeLog('fingpt_terminal_options_sync_failed');
        }
      }
    },
  });
  bindHarnessesCatalogSync({ loadCatalog, catalog, state, render });

  async function ensureSession(engine) {
    if (getDossierDraftOpening()) return false;
    if (state.detail) return true;
    if (state.route.sessionId) return false;
    const mode = ['qa', 'specialist'].includes(state.route.page) ? 'fingpt' : state.route.page;
    const result = await controller.create(mode, getSelectedWorkspace(), state.route.projectId, engine);
    if (!result?.id) return false;
    await showRoute();
    await loadCatalog(['sessions']);
    return state.detail?.id === result.id;
  }

  const uploadFiles = createUploadHandler({
    state,
    ensureSession,
    upload: (id, files) => controller.action(() => api.upload(id, files)),
    accept: (id, files) => controller.addAttachmentsForSession(id, files),
    notify: (message) => {
      state.error = message;
      render();
    },
    logger: safeLog,
  });

  function composerTaskPending() {
    return Boolean(
      state.detail &&
        (isRunning(state.detail.status) ||
          state.detail.can_cancel ||
          state.detail.can_recheck_stop ||
          ['pending', 'admission_unknown'].includes(state.detail.delivery?.status)),
    );
  }

  function currentComposerRows() {
    return composerMenuRows(composerMenu, {
      skills: catalog.capabilities,
      methods: catalog.capabilities.filter((item) => item.kind === 'method'),
      methodIds: state.methodIds,
      expectedFormats: state.expectedFormats,
      models: catalog.models,
      model: catalog.runtime?.model,
      modelProvider: catalog.runtime?.provider,
      modelEndpoint: catalog.runtime?.connection?.base_url,
      disabled: Boolean(
        state.busy ||
          state.loading ||
          (state.route.sessionId && !state.detail) ||
          state.detail?.execution_restricted ||
          state.detail?.execution_context,
      ),
      busy: state.busy || state.stopping || composerTaskPending(),
      uploadsAllowed: canUploadToSession(state.detail, state.sourceScope),
    });
  }

  function closeComposerMenu(consume = false) {
    const entry = composerMenu.entry;
    const modelView = composerMenu.view === 'models';
    if (consume && entry === 'slash') controller.setDraft(consumeComposerSlash(state.draft));
    composerMenu = closedComposerMenu();
    render();
    document
      .getElementById(entry === 'slash' ? 'prompt' : modelView ? 'composer-model' : 'composer-add')
      ?.focus({ preventScroll: true });
  }

  function focusComposerMenu() {
    const rows = currentComposerRows();
    if (!rows[composerMenu.index] || rows[composerMenu.index].disabled) {
      composerMenu.index = Math.max(
        0,
        rows.findIndex((row) => !row.disabled),
      );
    }
    render();
    const row = document.getElementById(`composer-command-${composerMenu.index}`);
    (
      document.getElementById('composer-command-search') ||
      (row && !row.disabled ? row : null) ||
      document.getElementById('claw-composer-menu')
    )?.focus({ preventScroll: true });
  }

  function backComposerMenu() {
    if (composerMenu.view === 'root') {
      closeComposerMenu();
      return;
    }
    composerMenu = openComposerMenu(
      composerMenu.entry,
      'root',
      composerMenu.entry === 'slash' ? composerSlashQuery(state.draft) || '' : '',
    );
    render();
    const prompt = document.getElementById('prompt');
    if (composerMenu.entry === 'slash' && prompt && !prompt.disabled) prompt.focus({ preventScroll: true });
    else focusComposerMenu();
  }

  async function activateComposerRow(row) {
    if (!row || row.disabled || state.detail?.execution_restricted || state.detail?.execution_context) return;
    try {
      if (row.action === 'view') {
        composerMenu = openComposerMenu(composerMenu.entry, row.value);
        focusComposerMenu();
        return;
      }
      if (state.busy || state.stopping || composerTaskPending()) return;
      if (row.action === 'upload') {
        if (!canUploadToSession(state.detail, state.sourceScope)) return;
        closeComposerMenu(true);
        document.getElementById('file-input')?.click();
        return;
      }
      if (row.action === 'capability') {
        await capabilityActions.selectCapability(row.value);
        if (state.capability?.id === row.value) closeComposerMenu();
        return;
      }
      if (row.action === 'method') {
        const ids = state.methodIds;
        if (!ids.includes(row.value) && ids.length >= 3) return;
        controller.setMethods(ids.includes(row.value) ? ids.filter((id) => id !== row.value) : [...ids, row.value]);
      } else if (row.action === 'format') {
        controller.setFormats(nextComposerFormats(state.expectedFormats, row.value));
      } else if (row.action === 'model') {
        const menu = composerMenu;
        const generation = getPageGeneration();
        const draft = state.draft;
        const pending = configureComposerModel(row.value);
        document.getElementById('claw-composer-menu')?.focus({ preventScroll: true });
        const configured = await pending;
        if (configured && generation === getPageGeneration() && menu === composerMenu && draft === state.draft) {
          closeComposerMenu(true);
        }
        return;
      }
      safeLog('claw_composer_selection_changed');
      render();
      document.getElementById(`composer-command-${composerMenu.index}`)?.focus({ preventScroll: true });
    } catch {
      safeLog('claw_composer_selection_failed');
      state.error = '无法应用所选选项，请刷新目录后重试。';
      render();
    }
  }

  function currentSlashMatches() {
    return skillMatches(state.draft.trimStart().replace(/^\//, ''), catalog.capabilities).slice(0, 6);
  }

  async function loadTabbitCandidates(query) {
    let request;
    try {
      if (!(await ensureSession())) throw new Error('请先创建或打开一个研究会话。');
      request = ++tabbitRequest;
      tabbitOpen = true;
      tabbitLoading = true;
      tabbitIndex = 0;
      tabbitCandidates = [];
      slashOpen = false;
      render();
      const id = state.detail?.id;
      if (!id) throw new Error('当前会话不可用。');
      if (!tabbitGrants.has(id)) {
        const approved =
          globalThis.confirm?.(
            '允许当前研究会话读取所选 Tabbit 实例的标签页标题和 URL 吗？授权仅在本次 Runtime 生命周期内有效。',
          ) !== false;
        if (!approved) {
          await api.tabbitAccess(id, 'deny');
          tabbitOpen = false;
          return;
        }
        const access = await api.tabbitAccess(id, 'approve');
        if (access.accepted !== true) throw new Error('Tabbit 页面访问授权未生效。');
        tabbitGrants.add(id);
      }
      const result = await api.tabbitTabs(id, query, 50);
      if (request !== tabbitRequest) return;
      tabbitCandidates = Array.isArray(result.items)
        ? result.items.filter(
            (item) =>
              !state.tabbitTabs.some(
                (selected) => selected.tab_id === item.tab_id && selected.instance_id === item.instance_id,
              ),
          )
        : [];
    } catch (error) {
      if (request === undefined || request === tabbitRequest) {
        state.error = error?.message || 'Tabbit 标签页列表不可用。';
      }
    } finally {
      if (request === undefined || request === tabbitRequest) {
        tabbitLoading = false;
        render();
      }
    }
  }

  function selectTabbit(tabId) {
    const item = tabbitCandidates.find((candidate) => candidate.tab_id === Number(tabId));
    if (!item) return;
    try {
      controller.addTabbit(item);
      controller.setDraft(removeTabbitMentionQuery(state.draft));
      tabbitOpen = false;
      tabbitCandidates = [];
      tabbitIndex = 0;
      render();
      document.querySelector('#prompt')?.focus();
    } catch (error) {
      state.error = error.message;
      render();
    }
  }

  async function loadWorkflowVersion() {
    const ref = state.detail?.capability;
    if (ref?.kind !== 'workflow') return;
    const key = `${ref.id}:${ref.version}`;
    if (workflowVersions.has(key)) return;
    workflowVersions.set(key, { ...ref, steps: [] });
    const versionError = '未能读取本次 Workflow 的不可变版本步骤；实际活动仍以 DSH 为准。';
    try {
      const version = await api.capabilityVersion(ref.id, ref.version);
      workflowVersions.set(key, { ...version, kind: 'workflow' });
      if (state.error === versionError) state.error = '';
    } catch {
      workflowVersions.delete(key);
      safeLog('workflow_version_read_failed');
      state.error = versionError;
    }
    render();
  }

  function buildWorkspaceModel({ accountNamespace, notices }) {
    return fingptWorkspaceModel({
      terminal: terminalModel({
        api,
        catalog,
        controller,
        researchBots,
        loadCatalog,
        openReferences: () => {
          openContextPanel({ tab: 'references' });
        },
        showRoute,
        render,
        uploadFiles,
        safeLog,
        answerFeedback,
      }),
      page: state.route.page,
      accountNamespace,
      route: state.route,
      state,
      detail: state.detail,
      catalog,
      contextExpanded: isContextOpen(),
      notices,
      answerFeedback,
      copiedTransient: getCopiedTransient(),
      slashOpen,
      tabbitOpen,
      tabbitCandidates,
      composerMenu,
      clawCommandRows: composerMenu.entry ? currentComposerRows() : [],
      questionDrafts,
      quickSkills: state.quickSkills || [],
      landingRecipes: Object.entries(researchRecipes || {}).map(([id, prompt]) => ({
        id,
        title: id,
        description: prompt,
        prompt,
      })),
      specialist:
        state.route.page === 'specialist'
          ? { active: true, ...(state.specialist || {}) }
          : state.specialist || null,
      onSelectSession: (id) => {
        location.hash = sessionHash({
          id,
          mode: state.route.page === 'qa' ? 'fingpt' : state.route.page,
        });
      },
      onModelChange: (modelVal) => {
        if (modelVal) void configureComposerModel(modelVal);
      },
      onResearchDepthChange: (mode) => {
        try {
          controller.setResearchMode(mode);
        } catch (err) {
          state.error = err.message;
        }
        render();
      },
      onResearchAsOfChange: (asOf) => {
        try {
          controller.setResearchAsOf(asOf);
        } catch (err) {
          state.error = err.message;
        }
        render();
      },
      onResearchSourceChange: (scope, checked) => {
        try {
          const next =
            checked === undefined
              ? state.sourceScope.includes(scope)
                ? state.sourceScope.filter((s) => s !== scope)
                : [...state.sourceScope, scope]
              : checked
                ? [...state.sourceScope, scope]
                : state.sourceScope.filter((s) => s !== scope);
          if (next.length) controller.setSourceScope(next);
        } catch (err) {
          state.error = err.message;
        }
        render();
      },
      onSelectSkill: (skillId, promptText) => {
        if (!skillId) {
          controller.setCapability(null);
          render();
        } else if (catalog.capabilities.some((c) => c.id === skillId)) {
          void capabilityActions.selectCapability(skillId);
        } else if (promptText) {
          controller.setDraft(promptText);
          render();
        }
      },
      onApprovalAction: (approvalId, decision) => {
        const sid = state.detail?.id;
        if (sid && approvalId) void controller.action(() => api.approve(sid, approvalId, decision));
      },
    });
  }

  function resetOnRoute() {
    quickCategory = '';
    composerMenu = closedComposerMenu();
    researchStage = null;
    slashOpen = false;
    slashIndex = 0;
    tabbitOpen = false;
    tabbitLoading = false;
    tabbitIndex = 0;
    tabbitCandidates = [];
    tabbitRequest += 1;
    answerFeedback.clear();
  }

  function resetOnEscape() {
    slashOpen = false;
    tabbitOpen = false;
    tabbitCandidates = [];
    tabbitRequest += 1;
  }

  function handleInput(event) {
    if (event.target.id === 'composer-command-search') {
      composerMenu.query = event.target.value;
      composerMenu.index = 0;
      if (!event.isComposing) render();
      return true;
    }
    if (event.target.id === 'prompt') {
      controller.setDraft(event.target.value);
      for (const button of root.querySelectorAll('[data-retry-round]')) {
        button.disabled = Boolean(retryBlockReason());
      }
      const wasCommandOpen = Boolean(composerMenu.entry);
      if (state.route.page === 'claw' && !state.detail?.execution_context && !event.isComposing) {
        const query = composerSlashQuery(event.target.value);
        composerMenu = query === null ? closedComposerMenu() : openComposerMenu('slash', 'root', query);
        if (composerMenu.entry) {
          tabbitOpen = false;
          tabbitCandidates = [];
          tabbitRequest += 1;
        }
      }
      const wasOpen = slashOpen;
      slashOpen = state.route.page !== 'claw' && event.target.value.trimStart().startsWith('/');
      slashIndex = 0;
      const query = state.route.page === 'qa' || state.route.terminal ? null : tabbitMentionQuery(event.target.value);
      if (query !== null && !slashOpen && !composerMenu.entry) {
        void loadTabbitCandidates(query);
      } else {
        const wasTabbitOpen = tabbitOpen;
        tabbitOpen = false;
        tabbitLoading = false;
        tabbitCandidates = [];
        tabbitRequest += 1;
        if (slashOpen || wasOpen || wasTabbitOpen || composerMenu.entry || wasCommandOpen) render();
      }
      return true;
    }
    const form = event.target.closest?.('[data-question-form]');
    if (form) {
      const question = state.detail?.questions?.find((item) => item.id === form.dataset.questionForm);
      if (question) captureQuestionForm(form, questionDrafts, state.detail.id, question);
      return true;
    }
    return false;
  }

  function shouldIgnoreEscapeKey(event) {
    if (event.key !== 'Escape') return false;
    if (root.querySelector('.fg-overview:popover-open')) return true;
    if (
      event.target.closest?.('.fg-terminal select') &&
      typeof CSS !== 'undefined' &&
      CSS.supports('selector(:open)') &&
      event.target.closest('select').matches(':open')
    ) {
      return true;
    }
    return false;
  }

  function handleClawComposerKeydown(event) {
    if (
      state.route.page !== 'claw' ||
      !composerMenu.entry ||
      !(event.target.id === 'prompt' || event.target.closest?.('#claw-composer-menu'))
    ) {
      return false;
    }
    if (event.isComposing || event.keyCode === 229) return true;
    if (event.key === 'Enter' && event.target.closest?.('[data-cm-back], [data-cm-done]')) return true;
    const rows = currentComposerRows();
    const clickedIndex = event.target.dataset?.cmRow;
    const index = clickedIndex === undefined ? composerMenu.index : Number(clickedIndex);
    const result = composerMenuKey(event.key, index, rows);
    if (!result.handled) return false;
    event.preventDefault();
    if (result.back) backComposerMenu();
    else if (result.select) void activateComposerRow(result.select);
    else if (result.index !== undefined) {
      composerMenu.index = result.index;
      render();
      if (clickedIndex !== undefined) {
        document.getElementById(`composer-command-${result.index}`)?.focus({ preventScroll: true });
      }
      document.getElementById(`composer-command-${result.index}`)?.scrollIntoView({ block: 'nearest' });
    }
    return true;
  }

  function handleQuestionKeydown(event) {
    if (
      event.target.type === 'radio' &&
      event.target.matches?.('.codex-question-option input') &&
      ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(event.key)
    ) {
      event.preventDefault();
      const form = event.target.closest('[data-question-form]');
      const question = state.detail?.questions?.find((item) => item.id === form.dataset.questionForm);
      if (!question || form.dataset.qSession !== state.detail.id || state.busy) return true;
      const inputs = [...form.querySelectorAll('input[type="radio"]')];
      const direction = ['ArrowUp', 'ArrowLeft'].includes(event.key) ? -1 : 1;
      const next = inputs[(inputs.indexOf(event.target) + direction + inputs.length) % inputs.length];
      try {
        next.checked = true;
        captureQuestionForm(form, questionDrafts, state.detail.id, question);
        next.focus();
      } catch (error) {
        safeLog('question_option_failed');
        state.error = error.message || '无法保存选项，请重试。';
        render();
      }
      return true;
    }
    if (
      ['radio', 'checkbox'].includes(event.target.type) &&
      event.target.matches?.('.codex-question-option input') &&
      ['Enter', ' '].includes(event.key)
    ) {
      event.preventDefault();
      if (!event.repeat) event.target.click();
      return true;
    }
    return false;
  }

  function handleComposerOverlayKeydown(event) {
    const modelMenu = root.querySelector('.composer-model-menu[open]');
    if (event.key === 'Escape' && modelMenu) {
      event.preventDefault();
      modelMenu.open = false;
      modelMenu.querySelector('summary')?.focus();
      return true;
    }
    if (
      modelMenu &&
      event.target.closest?.('.composer-model-menu') &&
      ['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)
    ) {
      const choices = [...modelMenu.querySelectorAll('[data-composer-model]:not(:disabled)')];
      if (choices.length) {
        event.preventDefault();
        const current = choices.indexOf(document.activeElement);
        const next =
          event.key === 'Home'
            ? 0
            : event.key === 'End'
              ? choices.length - 1
              : current < 0
                ? event.key === 'ArrowUp'
                  ? choices.length - 1
                  : 0
                : (current + (event.key === 'ArrowUp' ? -1 : 1) + choices.length) % choices.length;
        choices[next].focus();
      }
      return true;
    }
    const legacyComposerMenu = root.querySelector('.composer-more[open]');
    if (event.key === 'Escape' && legacyComposerMenu) {
      event.preventDefault();
      legacyComposerMenu.open = false;
      legacyComposerMenu.querySelector('summary')?.focus();
      return true;
    }
    return false;
  }

  function handlePromptKeydown(event) {
    if (event.target.id === 'prompt' && tabbitOpen && !event.isComposing) {
      const result = tabbitKey(event.key, tabbitIndex, tabbitCandidates);
      if (result.handled) {
        event.preventDefault();
        if (result.select !== undefined) selectTabbit(result.select);
        else {
          if (result.close) tabbitOpen = false;
          if (result.index !== undefined) tabbitIndex = result.index;
          render();
        }
        return true;
      }
    }
    if (
      state.route.page !== 'claw' &&
      event.target.id === 'prompt' &&
      (slashOpen || state.draft.trimStart().startsWith('/')) &&
      !event.isComposing
    ) {
      const result = slashKey(event.key, slashIndex, currentSlashMatches());
      if (result.handled) {
        event.preventDefault();
        if (result.select) void capabilityActions.selectCapability(result.select);
        else {
          if (result.close) slashOpen = false;
          if (result.index !== undefined) slashIndex = result.index;
          render();
        }
        return true;
      }
    }
    if (event.target.id === 'prompt' && event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      document.querySelector('#composer')?.requestSubmit();
      return true;
    }
    return false;
  }

  function captureQuestionChange(target) {
    const questionForm = target.closest?.('[data-question-form]');
    if (!questionForm) return;
    const question = state.detail?.questions?.find((q) => q.id === questionForm.dataset.questionForm);
    if (question) captureQuestionForm(questionForm, questionDrafts, state.detail.id, question);
  }

  async function handleChange(target) {
    const inReactFinGPT = Boolean(target.closest?.('[data-rwb-react-fingpt]'));
    if ('researchSource' in target.dataset && !inReactFinGPT) {
      if (target.tagName === 'SELECT') {
        if (target.value) controller.setSourceScope([target.value]);
      } else {
        const values = target.checked
          ? [...state.sourceScope, target.dataset.researchSource]
          : state.sourceScope.filter((s) => s !== target.dataset.researchSource);
        if (values.length) controller.setSourceScope(values);
      }
      render();
      return true;
    }
    if (handleSpecialistBudgetChange(target, controller)) {
      render();
      return true;
    }
    if (target.id === 'research-depth' && !inReactFinGPT) {
      controller.setResearchMode(target.value);
      render();
      return true;
    }
    if (target.id === 'research-as-of' && !inReactFinGPT) {
      controller.setResearchAsOf(target.value);
      render();
      return true;
    }
    if ('quickCategory' in target.dataset) {
      quickCategory = target.value;
      render();
      return true;
    }
    if (target.id === 'skill-select' && !inReactFinGPT) {
      if (target.value) await capabilityActions.selectCapability(target.value);
      else {
        controller.setCapability(null);
        render();
      }
      return true;
    }
    if ('autoFormats' in target.dataset) {
      controller.setFormats(target.checked ? null : []);
      render();
      return true;
    }
    if ('format' in target.dataset) {
      const selected = [...root.querySelectorAll('[data-format]:checked')].map((input) => input.dataset.format);
      controller.setFormats(selected);
      render();
      root.querySelector('.format-picker')?.setAttribute('open', '');
      return true;
    }
    if (target.id === 'model-select' && target.value && !inReactFinGPT) {
      await configureComposerModel(target.value);
      return true;
    }
    if (target.id === 'file-input' && target.files?.length) {
      await uploadFiles([...target.files]);
      return true;
    }
    return false;
  }

  async function handleSubmit(form) {
    if (form.dataset?.questionForm) {
      const id = state.detail?.id;
      const question = state.detail?.questions?.find((item) => item.id === form.dataset.questionForm);
      if (!id || !question?.items?.length) return true;
      if (state.busy) return true;
      captureQuestionForm(form, questionDrafts, id, question);
      let answers;
      try {
        answers = collectQuestionGroup(questionDrafts, id, question);
      } catch (error) {
        state.error = error.message;
        render();
        return true;
      }
      const result = await controller.action(() => api.answer(id, question.id, answers));
      if (result) {
        questionDrafts.delete(questionStateKey(id, question.id));
        render();
      }
      return true;
    }
    if (form.id === 'composer') {
      if (
        state.route.page === 'claw' &&
        !state.detail?.execution_context &&
        (composerMenu.entry || composerSlashQuery(state.draft) !== null)
      ) {
        if (!composerMenu.entry) composerMenu = openComposerMenu('slash', 'root', composerSlashQuery(state.draft));
        render();
        return true;
      }
      if (state.route.page !== 'claw' && state.draft.trimStart().startsWith('/')) {
        slashOpen = true;
        slashIndex = 0;
        render();
        return true;
      }
      if (!state.draft.trim() || state.busy || slashOpen) return true;
      const blocked = sendBlockReason();
      if (blocked) {
        state.error = blocked;
        render();
        return true;
      }
      if (await ensureSession()) {
        await controller.send();
        await loadCatalog(['sessions']);
      }
      return true;
    }
    if (form.id === 'tabbit-settings-form') {
      const values = new FormData(form);
      const instance = String(values.get('instance_id') || '').trim();
      const result = await controller.action(
        () =>
          api.configureTabbit({
            browser_enabled: values.get('browser_enabled') === 'on',
            web_fetch_enabled: values.get('web_fetch_enabled') === 'on',
            instance_id: instance || null,
          }),
        { refreshAfter: false },
      );
      if (result) {
        setSuccess('Tabbit 配置已保存；Runtime 空闲并重启后应用。');
        await loadCatalog(['tabbit']);
      }
      return true;
    }
    return false;
  }

  function handlePointerdown(event) {
    const form = event.target.closest?.('.codex-question-option')?.closest('[data-question-form]');
    if (
      form &&
      questionAdvanceKey === questionStateKey(form.dataset.qSession, form.dataset.questionForm) &&
      (event.detail > 1 || performance.now() < questionAdvanceUntil)
    ) {
      event.preventDefault();
    }
  }

  async function handleComposerMenuClick(event) {
    const commandTrigger = event.target.closest?.('[data-cm-open]');
    if (state.route.page === 'claw' && commandTrigger && Object.hasOwn(commandTrigger.dataset, 'cmOpen')) {
      if (commandTrigger.disabled || state.detail?.execution_restricted) return true;
      const view = commandTrigger.dataset.cmOpen;
      if (composerMenu.entry && composerMenu.view === view) closeComposerMenu();
      else {
        composerMenu = openComposerMenu('add', view);
        slashOpen = false;
        tabbitOpen = false;
        tabbitCandidates = [];
        tabbitRequest += 1;
        root.querySelectorAll('.composer-model-menu[open], .composer-more[open]').forEach((item) => {
          item.open = false;
        });
        safeLog('claw_composer_menu_opened');
        focusComposerMenu();
      }
      return true;
    }
    if (state.route.page === 'claw' && event.target.closest?.('#claw-composer-menu')) {
      if (event.target.closest('[data-cm-back]')) backComposerMenu();
      else if (event.target.closest('[data-cm-done]')) closeComposerMenu(true);
      else {
        const button = event.target.closest('[data-cm-row]');
        if (button && !button.disabled) {
          composerMenu.index = Number(button.dataset.cmRow);
          await activateComposerRow(currentComposerRows()[composerMenu.index]);
        }
      }
      return true;
    }
    if (
      composerMenu.entry &&
      !event.target.closest?.('#claw-composer-menu') &&
      !(composerMenu.entry === 'slash' && event.target.id === 'prompt')
    ) {
      composerMenu = closedComposerMenu();
      render();
    }
    return false;
  }

  async function handleAskFinGPTClick(event) {
    const askTerminal = event.target.closest?.('[data-ask-fingpt]');
    if (!askTerminal || !Object.hasOwn(askTerminal.dataset, 'askFingpt')) return false;
    event.preventDefault();
    const question = getGlobalSearch().trim();
    closeGlobalSearch();
    history.pushState(null, '', '#/fingpt?view=ask');
    await showRoute();
    if (state.route.terminal && !state.route.sessionId && question) {
      controller.setDraft([state.draft.trim(), question].filter(Boolean).join('\n\n'));
      render();
      requestAnimationFrame(() => document.getElementById('fingpt-question')?.focus());
    }
    return true;
  }

  async function handleResearchClick(event) {
    const questionOption = event.target.closest?.('.codex-question-option');
    const questionInput = questionOption?.querySelector?.('input');
    if (questionInput) {
      const input = questionInput;
      const form = questionOption.closest('[data-question-form]');
      const question = state.detail?.questions?.find((item) => item.id === form?.dataset.questionForm);
      const key = form && questionStateKey(form.dataset.qSession, form.dataset.questionForm);
      if (
        !question ||
        form.dataset.qSession !== state.detail.id ||
        state.busy ||
        event.detail > 1 ||
        (event.detail > 0 && key === questionAdvanceKey && performance.now() < questionAdvanceUntil)
      ) {
        event.preventDefault();
        return true;
      }
      // Checkboxes keep native toggle/keyboard semantics; change captures their draft.
      if (input?.type !== 'radio') return true;
      if (event.target !== input) {
        event.preventDefault();
        input.checked = true;
      }
      try {
        captureQuestionForm(form, questionDrafts, state.detail.id, question);
        const next = Number(form.dataset.qIndex) < question.items.length - 1;
        if (next) {
          actionQuestion(questionDrafts, state.detail.id, question, 'next');
          questionAdvanceKey = key;
          questionAdvanceUntil = performance.now() + 300;
          safeLog('question_option_advanced');
        }
        state.error = '';
        render();
        const nextForm = [...root.querySelectorAll('[data-question-form]')].find(
          (item) => item.dataset.questionForm === question.id,
        );
        if (next) nextForm?.querySelector('legend')?.focus({ preventScroll: true });
        else {
          [...(nextForm?.querySelectorAll('input[type="radio"]') || [])]
            .find((item) => item.value === input.value)
            ?.focus({ preventScroll: true });
        }
      } catch (error) {
        safeLog('question_option_failed');
        state.error = error.message || '无法保存选项，请重试。';
        render();
      }
      return true;
    }
    const modelMenu = root.querySelector('.composer-model-menu[open]');
    if (modelMenu && !event.target.closest?.('.composer-model-menu')) modelMenu.open = false;
    const legacyComposerMenu = root.querySelector('.composer-more[open]');
    if (legacyComposerMenu && !event.target.closest?.('.composer-more')) legacyComposerMenu.open = false;
    const modelChoice = event.target.closest?.('[data-composer-model]');
    if (modelChoice && Object.hasOwn(modelChoice.dataset, 'composerModel')) {
      if (modelChoice.disabled) return true;
      const picker = modelChoice.closest('.composer-model-menu');
      if (picker) picker.open = false;
      await configureComposerModel(modelChoice.dataset.composerModel);
      return true;
    }
    const answerAction = event.target.closest?.('[data-claw-answer-action]');
    if (answerAction && Object.hasOwn(answerAction.dataset, 'clawAnswerAction')) {
      const index = Number(answerAction.dataset.answerIndex);
      const detail = state.detail;
      if (
        answerAction.disabled ||
        detail?.mode !== 'claw' ||
        answerAction.dataset.answerSession !== detail.id ||
        !Number.isInteger(index) ||
        index < 0 ||
        detail.messages?.[index]?.role !== 'assistant'
      ) {
        return true;
      }
      const message = detail.messages[index];
      const action = answerAction.dataset.clawAnswerAction;
      const ticket = getPageGeneration();
      try {
        if (action === 'download') downloadAnswer(message.text);
        else if (action === 'share') {
          await copyResearchText(globalThis.location.href);
          if (ticket === getPageGeneration() && answerAction.isConnected) {
            answerAction.title = '已复制本机链接';
            answerAction.setAttribute('aria-label', '已复制本机链接');
          }
        } else if (['sources', 'files', 'process'].includes(action)) {
          openContextPanel({ tab: { sources: 'datasets', files: 'files', process: 'activity' }[action] });
          root.querySelector('.context-tabs [aria-selected="true"]')?.focus();
        } else if (action === 'retry') {
          const blocked = retryBlockReason();
          if (detail.execution_restricted || blocked) {
            throw new Error(blocked || '此执行会话不能重新发起研究，请返回原对话操作。');
          }
          const source = detail.messages.slice(0, index).findLast((item) => item.role === 'user');
          if (source?.text) {
            controller.setDraft(source.text);
            await controller.send();
          }
        }
      } catch (error) {
        safeLog('claw_answer_action_failed');
        if (ticket === getPageGeneration()) {
          state.error = error.message || '操作失败，请重试。';
          render();
        }
      }
      return true;
    }
    const copy = event.target.closest?.('[data-copy-message]');
    if (copy && Object.hasOwn(copy.dataset, 'copyMessage')) {
      const index = Number(copy.dataset.copyMessage);
      const detail = state.detail;
      if (
        copy.dataset.copySession !== detail?.id ||
        !Number.isInteger(index) ||
        index < 0 ||
        detail.messages?.[index]?.role !== 'assistant'
      ) {
        return true;
      }
      const ticket = getPageGeneration();
      try {
        await copyResearchText(detail.messages[index].text);
        if (ticket === getPageGeneration() && copy.isConnected) {
          copy.title = '已复制';
          copy.setAttribute('aria-label', '已复制回复');
        }
      } catch (error) {
        if (ticket === getPageGeneration()) {
          state.error = error.message;
          render();
        }
      }
      return true;
    }
    return false;
  }

  function handleRecipeClick(event) {
    const recipe = event.target.closest?.('[data-research-recipe]')?.dataset.researchRecipe;
    if (!recipe || !researchRecipes[recipe]) return false;
    if (state.busy) return true;
    controller.setDraft(researchRecipes[recipe] + '\n' + state.draft);
    render();
    root.querySelector('#prompt')?.focus();
    return true;
  }

  function handleQuestionButtonClick(button, data) {
    if (!['qPage', 'qClose', 'qOpen', 'qSkip'].some((name) => name in data)) return false;
    const form = button.closest('[data-question-form]');
    const question = state.detail?.questions?.find((q) => q.id === form?.dataset.questionForm);
    if (!question || form.dataset.qSession !== state.detail.id || state.busy) return true;
    questionAdvanceUntil = 0;
    questionAdvanceKey = '';
    captureQuestionForm(form, questionDrafts, state.detail.id, question);
    actionQuestion(
      questionDrafts,
      state.detail.id,
      question,
      data.qPage || ('qClose' in data ? 'close' : 'qOpen' in data ? 'open' : 'skip'),
    );
    state.error = '';
    render();
    const nextForm = [...root.querySelectorAll('[data-question-form]')].find(
      (f) => f.dataset.questionForm === question.id,
    );
    nextForm?.querySelector('legend, [data-q-open], textarea')?.focus?.({ preventScroll: true });
    return true;
  }

  async function handleActionClick(data) {
    if ('tabbitRefresh' in data) {
      await loadCatalog(['tabbit']);
      return true;
    }
    if ('tabbitSelect' in data) {
      selectTabbit(data.tabbitSelect);
      return true;
    }
    if ('removeTabbit' in data) {
      controller.removeTabbit(data.removeTabbit);
      render();
      return true;
    }
    if ('clearCapability' in data) {
      controller.setCapability(null);
      render();
      return true;
    }
    if ('removeTool' in data) {
      controller.setTools(state.toolIds.filter((id) => id !== data.removeTool));
      render();
      return true;
    }
    if ('removeMethod' in data) {
      controller.setMethods(state.methodIds.filter((id) => id !== data.removeMethod));
      render();
      return true;
    }
    if ('new' in data) {
      const target =
        state.route.page === 'claw'
          ? 'claw'
          : state.route.page === 'specialist'
            ? 'specialist'
            : state.route.terminal
              ? 'fingpt?view=ask'
              : 'fingpt';
      history.pushState(null, '', `#/${target}`);
      await showRoute();
      controller.setDraft('');
      render();
      document.querySelector('#prompt')?.focus();
      return true;
    }
    if (
      'continueResearch' in data &&
      state.detail?.mode === 'fingpt' &&
      state.detail.research_quality?.status === 'incomplete'
    ) {
      if (
        state.busy ||
        state.stopping ||
        isRunning(state.detail.status) ||
        state.detail.can_cancel ||
        state.detail.can_recheck_stop ||
        state.detail.execution_restricted
      ) {
        return true;
      }
      if (!state.draft.trim()) {
        controller.setDraft(
          '请基于本会话已有研究和新补充资料，继续核验尚未通过的质量检查项；保留原报告并生成新版本。',
        );
      }
      safeLog('research_continuation_draft_prepared', {});
      render();
      document.querySelector('#prompt')?.focus();
      return true;
    }
    if (
      'reportStage' in data &&
      state.detail?.research_report?.sections?.some((section) => section.id === data.reportStage)
    ) {
      researchStage = data.reportStage;
      openContextPanel({ tab: 'notes', keepOpenState: true });
      return true;
    }
    if ('upload' in data) {
      document.querySelector('#file-input')?.click();
      return true;
    }
    if ('slashSearch' in data) {
      const legacyComposerMenu = root.querySelector('.composer-more[open]');
      if (legacyComposerMenu) legacyComposerMenu.open = false;
      slashOpen = !slashOpen;
      tabbitOpen = false;
      tabbitCandidates = [];
      tabbitRequest += 1;
      slashIndex = 0;
      render();
      document.querySelector('#prompt')?.focus();
      return true;
    }
    if ('removeAttachment' in data) {
      controller.removeAttachment(data.removeAttachment);
      return true;
    }
    if ('noFormats' in data) {
      controller.setFormats([]);
      render();
      return true;
    }
    const id = state.detail?.id;
    if (!id) return false;
    if ('docRef' in data) {
      datasetReference.focus(data.docRef);
      return true;
    }
    if ('copyAnswer' in data) {
      await clipboardActions.copyAnswer(data.copyAnswer);
      return true;
    }
    if ('shareSession' in data) {
      await clipboardActions.shareSession();
      return true;
    }
    if ('retryRound' in data) {
      const source = (state.detail?.messages || []).find((item) => item.id === data.retryRound && item.role === 'user');
      const blocked = retryBlockReason();
      if (blocked) {
        state.error = blocked;
        render();
        return true;
      }
      if (source?.text) {
        controller.setDraft(source.text);
        await controller.send();
      }
      return true;
    }
    if ('answerFeedback' in data) {
      const messageId = data.message;
      const value = ['good', 'bad'].includes(data.answerFeedback) ? data.answerFeedback : null;
      if (messageId && value) {
        answerFeedback.set(messageId, answerFeedback.get(messageId) === value ? null : value);
        render();
      }
      return true;
    }
    if ('specialistRefresh' in data) {
      await controller.refresh();
      return true;
    }
    if ('specialistResume' in data) {
      const confirmed = await confirmDialog.confirm(
        '确认创建关联的新尝试继续研究？旧的已受理或未知请求不会重发。',
        { tone: 'default', confirmText: '继续研究' },
      );
      await controller.resumeSpecialist(confirmed);
      return true;
    }
    if ('cancel' in data) {
      await controller.cancel();
      await loadCatalog(['sessions']);
      return true;
    }
    if ('approval' in data) {
      await controller.action(() => api.approve(id, data.approval, data.decision));
      return true;
    }
    if ('upgrade' in data) {
      const upgraded = await controller.upgrade();
      if (upgraded?.id) {
        await showRoute();
        await loadCatalog(['sessions']);
      }
      return true;
    }
    if ('refreshFiles' in data) {
      const result = await controller.action(() => api.files(id), { refreshAfter: false });
      if (result?.items && state.detail?.id === id) {
        state.detail.files = result.items;
        render();
      }
      return true;
    }
    return false;
  }

  return {
    answerFeedback,
    uploadFiles,
    configureComposerModel,
    ensureSession,
    loadWorkflowVersion,
    composerTaskPending,
    composerRenderState: () => ({
      tabbitCandidates,
      tabbitOpen,
      tabbitLoading,
      tabbitIndex,
      slashOpen,
      slashIndex,
      composerMenu,
    }),
    getQuickCategory: () => quickCategory,
    getResearchDraftRoute: () => researchDraftRoute,
    setResearchDraftRoute: (next) => {
      researchDraftRoute = next;
    },
    getResearchStage: () => researchStage,
    setResearchStage: (next) => {
      researchStage = next;
    },
    getWorkflowVersion: (capability) =>
      capability ? workflowVersions.get(`${capability.id}:${capability.version}`) : null,
    clearSlash: () => {
      slashOpen = false;
    },
    resetOnRoute,
    resetOnEscape,
    buildWorkspaceModel,
    handleInput,
    shouldIgnoreEscapeKey,
    handleClawComposerKeydown,
    handleQuestionKeydown,
    handleComposerOverlayKeydown,
    handlePromptKeydown,
    captureQuestionChange,
    handleChange,
    handleSubmit,
    handlePointerdown,
    handleComposerMenuClick,
    handleAskFinGPTClick,
    handleResearchClick,
    handleRecipeClick,
    handleQuestionButtonClick,
    handleActionClick,
  };
}
