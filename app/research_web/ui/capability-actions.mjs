/**
 * Capabilities, preview dialog, editor, automation actions, and report workspace click bridge.
 */
import { refreshProbedSourceDetail } from './capability-controller.mjs';
import {
  capabilityTabKey,
  capabilityUseEligibility,
  creationArtifacts,
  reportWorkflowEligibility,
} from './capabilities.mjs';
import { moveStepWithFeedback, newWorkflowStep, readEditor } from './capability-editor.mjs';
import { capabilityWorkspaceKindKey } from './capability-workspace.mjs';
import { consumeComposerSlash } from './composer-menu.mjs';
import { mcpMarketplaceTabKey } from './mcp-marketplace.mjs';
import { reportHref } from './report-workspace.mjs';

export function createCapabilityActions({
  api,
  controller,
  capabilityController,
  mcpController,
  reportOperations,
  getCatalog,
  getState,
  getPageGeneration,
  getDraftRoute,
  getReportWorkflowBusy,
  getAutomationBusy,
  setAutomationBusy,
  setAutomationFormOpen,
  setPendingMCPMarketTabFocus,
  setReportWorkflowDetail,
  clearReportWorkflowDetail,
  loadReportPage,
  loadCatalog,
  showRoute,
  render,
  setSuccess,
  clearSearchAndMenus,
  safeLog,
  document = globalThis.document,
  history = globalThis.history,
  confirm = (...args) => globalThis.confirm?.(...args),
}) {
  let dialogReturnSelector = '';

  const capabilityState = capabilityController.state;
  const currentState = () => getState();
  const currentCatalog = () => getCatalog();

  function previewIsOpen() {
    return (
      capabilityState.form !== 'manage' &&
      Boolean(
        capabilityState.detail ||
          capabilityState.tool ||
          (capabilityState.dataDetail && capabilityState.dataDetailKind === 'capability'),
      )
    );
  }

  function focusPreview() {
    document.querySelector('.capability-preview-dialog [data-cap-close]')?.focus?.({ preventScroll: true });
  }

  function closePreview({ restoreFocus = true } = {}) {
    if (!previewIsOpen()) return false;
    const selector = dialogReturnSelector;
    dialogReturnSelector = '';
    capabilityController.close();
    if (restoreFocus && selector) document.querySelector(selector)?.focus?.({ preventScroll: true });
    return true;
  }

  function captureEditor() {
    const form = document.querySelector('#cap-editor-form');
    if (form && capabilityState.editor && !capabilityState.busy) {
      capabilityState.editor = readEditor(new FormData(form), capabilityState.editor);
    }
  }

  async function goToResearchDraft() {
    const state = currentState();
    if (['fingpt', 'claw', 'qa', 'specialist'].includes(state.route.page)) return;
    const route = getDraftRoute();
    history.pushState(null, '', `#/${route.page}${route.sessionId ? `?session=${encodeURIComponent(route.sessionId)}` : ''}`);
    await showRoute();
  }

  async function selectCapability(id) {
    const state = currentState();
    const item = currentCatalog().capabilities.find((cap) => cap.id === id);
    const eligibility = reportWorkflowEligibility(item);
    const use = capabilityUseEligibility(item);
    if (!use.available) {
      state.error = eligibility.report
        ? `报告 Workflow 暂不可用：${use.reason}`
        : use.reason || '所选能力暂不可用';
      render();
      return;
    }
    dialogReturnSelector = '';
    if (previewIsOpen()) capabilityController.close();
    await goToResearchDraft();
    if (item.kind === 'method') {
      try {
        controller.setMethods([...state.methodIds, item.id]);
      } catch (error) {
        safeLog('capability_method_selection_failed');
        state.error = error.message;
        render();
        return;
      }
    } else {
      controller.setCapability(eligibility.report ? { ...item, version: eligibility.version } : item);
    }
    if (state.draft.trimStart().startsWith('/')) {
      controller.setDraft(state.route.page === 'claw' ? consumeComposerSlash(state.draft) : '');
    }
    clearSearchAndMenus();
    render();
    document.querySelector('#prompt')?.focus();
  }

  async function useMethod(methodId) {
    const state = currentState();
    const item = currentCatalog().capabilities.find(
      (capability) =>
        capability.id === methodId &&
        capability.kind === 'method' &&
        capability.enabled &&
        capability.version,
    );
    if (!item) {
      state.error = '所选方法未启用或版本不可用。';
      render();
      return;
    }
    await goToResearchDraft();
    try {
      controller.setMethods([...state.methodIds, item.id]);
    } catch (error) {
      state.error = error.message;
    }
    render();
    document.querySelector('#prompt')?.focus();
  }

  function handleKeydown(event) {
    if ('capKindNav' in (event.target.dataset || {})) {
      const result = capabilityWorkspaceKindKey(event.key, event.target.dataset.capKindNav);
      if (result.handled) {
        event.preventDefault();
        const target = document.getElementById(`capability-kind-${result.kind}`);
        if (target) {
          target.click();
          target.focus({ preventScroll: true });
        }
        return true;
      }
    }
    if ('mcpMarketTab' in (event.target.dataset || {})) {
      const result = mcpMarketplaceTabKey(event.key, event.target.dataset.mcpMarketTab);
      if (result.handled) {
        event.preventDefault();
        const target = document.getElementById(`capability-tool-tab-${result.view}`);
        if (target) {
          setPendingMCPMarketTabFocus(result.view);
          target.click();
        }
        return true;
      }
    }
    if ('capKind' in (event.target.dataset || {})) {
      const result = capabilityTabKey(event.key, event.target.dataset.capKind);
      if (result.handled) {
        event.preventDefault();
        capabilityState.kind = result.kind;
        capabilityState.kindFilter = result.kind;
        capabilityState.category = '';
        capabilityState.query = '';
        capabilityState.dataDetail = null;
        capabilityState.dataDetailKind = '';
        render();
        document.getElementById(`capability-tab-${result.kind}`)?.focus({ preventScroll: true });
        return true;
      }
    }
    return false;
  }

  async function handleClick(data) {
    const state = currentState();
    const catalog = currentCatalog();
    const cap = capabilityState;

    if ('closeSkillDetail' in data) { capabilityController.close(); render(); return true; }
    if ('skillDetail' in data) {
      const ticket = getPageGeneration();
      dialogReturnSelector = `[data-cap-preview-trigger="${catalog.capabilities.find((item) => item.id === data.skillDetail)?.kind || 'skill'}:${data.skillDetail}"]`;
      await capabilityController.open(data.skillDetail);
      if (ticket !== getPageGeneration()) return true;
      if (state.route.page !== 'skills') {
        history.pushState(null, '', '#/skills');
        await showRoute();
      }
      focusPreview();
      return true;
    }
    if ('capRefresh' in data) {
      await loadCatalog([
        'capabilities',
        'tools',
        'reportWorkflows',
        'dataCatalog',
        'connections',
        ...(cap.kindFilter === 'skill' && cap.view === 'plans'
          ? ['automations', 'automationRuns', 'deliveryChannels']
          : []),
      ]);
      if (cap.kindFilter === 'connector' && cap.view === 'market') {
        await mcpController.loadMarketplace({ reloadRegistries: true });
      } else if (cap.kindFilter === 'connector') {
        await mcpController.loadRuntimeInventory();
        render();
      }
      return true;
    }
    if ('createAutomation' in data) {
      setAutomationFormOpen(true);
      render();
      document.querySelector('[data-automation-form] input')?.focus();
      return true;
    }
    if ('closeAutomationForm' in data) {
      setAutomationFormOpen(false);
      render();
      return true;
    }
    if (
      'runAutomation' in data ||
      'enableAutomation' in data ||
      'disableAutomation' in data ||
      'deleteAutomation' in data
    ) {
      const action =
        'runAutomation' in data
          ? 'run'
          : 'enableAutomation' in data
            ? 'enable'
            : 'disableAutomation' in data
              ? 'disable'
              : 'delete';
      const id = data[`${action}Automation`];
      if (action === 'delete' && !(await confirm('移除此 Automation？已有运行记录会保留。'))) return true;
      setAutomationBusy(true);
      state.error = '';
      setSuccess('');
      render();
      try {
        if (action === 'run') await api.runAutomation(id);
        else if (action === 'enable') await api.enableAutomation(id);
        else if (action === 'disable') await api.disableAutomation(id);
        else await api.deleteAutomation(id);
        setSuccess(
          {
            run: 'Automation 已受理；研究失败时不会自动重试。',
            enable: 'Automation 已启用。',
            disable: 'Automation 已停用。',
            delete: 'Automation 已移除。',
          }[action],
        );
        await loadCatalog(['automations', 'automationRuns']);
      } catch (error) {
        state.error = error.message;
      } finally {
        setAutomationBusy(false);
        render();
      }
      return true;
    }
    if ('retryAutomationRun' in data) {
      setAutomationBusy(true);
      state.error = '';
      setSuccess('');
      render();
      try {
        await api.retryAutomationRun(data.retryAutomationRun);
        setSuccess('已创建关联原运行记录的手动重试。');
        await loadCatalog(['automations', 'automationRuns']);
      } catch (error) {
        state.error = error.message;
      } finally {
        setAutomationBusy(false);
        render();
      }
      return true;
    }
    if ('migrateReportSchedule' in data) {
      if (!(await confirm('迁移此旧报告日程？只有新 Automation 保存成功后，旧日程才会停用。'))) return true;
      setAutomationBusy(true);
      state.error = '';
      setSuccess('');
      render();
      try {
        await api.applyReportScheduleMigrations([data.migrateReportSchedule]);
        setSuccess('旧报告日程已迁移为锁定版本的 Automation。');
        await loadCatalog(['automations', 'automationRuns', 'reportWorkflows']);
      } catch (error) {
        state.error = error.message;
      } finally {
        setAutomationBusy(false);
        render();
      }
      return true;
    }
    if ('capKind' in data) {
      cap.kind = data.capKind;
      cap.kindFilter = data.capKind;
      cap.category = '';
      cap.query = '';
      cap.dataDetail = null;
      cap.dataDetailKind = '';
      clearReportWorkflowDetail();
      render();
      return true;
    }
    if ('closeReportWorkflow' in data) {
      clearReportWorkflowDetail();
      history.pushState(null, '', '#/reports');
      await showRoute();
      return true;
    }
    if ('refreshReportWorkspace' in data) {
      if (!getReportWorkflowBusy()) await loadReportPage();
      return true;
    }
    if (reportOperations.matches(data)) return reportOperations.handle(data);
    if ('reportWorkflowDetail' in data) {
      history.pushState(null, '', reportHref(data.reportWorkflowDetail));
      await showRoute();
      return true;
    }
    if ('dataView' in data) {
      cap.dataView = data.dataView;
      cap.category = '';
      cap.query = '';
      cap.dataMarket = '';
      cap.dataStatus = '';
      cap.dataAuth = '';
      render();
      return true;
    }
    if ('dataCapabilityDetail' in data) {
      dialogReturnSelector = `[data-cap-preview-trigger="data:${data.dataCapabilityDetail}"]`;
      const ticket = getPageGeneration();
      const result = await capabilityController.run(() => api.dataCapability(data.dataCapabilityDetail));
      if (ticket !== getPageGeneration()) return true;
      if (result && state.route.page !== 'skills') {
        history.pushState(null, '', '#/skills?kind=data');
        await showRoute();
      }
      if (result) {
        cap.dataDetail = result;
        cap.dataDetailKind = 'capability';
        cap.form = '';
        render();
        focusPreview();
      }
      return true;
    }
    if ('dataSourceDetail' in data) {
      const result = await capabilityController.run(() => api.dataSource(data.dataSourceDetail));
      if (result) {
        cap.dataDetail = result;
        cap.dataDetailKind = 'source';
        cap.form = 'manage';
        render();
      }
      return true;
    }
    if ('probeSource' in data) {
      const key = `probe-${data.probeSource}-${crypto.randomUUID()}`;
      const accepted = await capabilityController.run(() => api.probeDataSource(data.probeSource, key));
      if (!accepted?.id) return true;
      cap.probe = accepted;
      render();
      for (let attempt = 0; attempt < 20 && cap.probe?.status === 'checking'; attempt++) {
        await new Promise((resolve) => setTimeout(resolve, 250));
        const current = await capabilityController.run(() => api.dataProbe(accepted.id));
        if (!current) break;
        cap.probe = current;
        if (current.status !== 'checking') {
          await loadCatalog(['dataCatalog']);
          if (cap.dataDetailKind === 'source') {
            const detail = await capabilityController.run(() =>
              refreshProbedSourceDetail(api, cap.dataDetail, data.probeSource),
            );
            if (detail) cap.dataDetail = detail;
          }
          render();
        } else {
          render();
        }
      }
      return true;
    }
    if ('useDataTool' in data) {
      const tool = data.useDataTool
        ? catalog.tools.find((item) => item.id === data.useDataTool && item.selectable)
        : null;
      if (!tool) {
        state.error = '这项数据能力目前没有可调用来源。';
        render();
        return true;
      }
      dialogReturnSelector = '';
      if (previewIsOpen()) capabilityController.close();
      await goToResearchDraft();
      controller.setTools([...state.toolIds, tool.id]);
      render();
      document.querySelector('#prompt')?.focus();
      return true;
    }
    if ('capClose' in data) {
      if (!closePreview()) capabilityController.close();
      return true;
    }
    if ('capManage' in data) {
      cap.form = 'manage';
      render();
      document.querySelector('#main')?.scrollTo({ top: 0 });
      return true;
    }
    if ('capCancelEdit' in data) {
      cap.form = '';
      cap.editor = null;
      render();
      return true;
    }
    if ('capCreate' in data) { capabilityController.create(data.capCreate); return true; }
    if ('capImport' in data) { document.querySelector('#cap-import-file')?.click(); return true; }
    if ('capEdit' in data) { capabilityController.edit(); return true; }
    if ('capCopy' in data) { cap.form = 'copy'; cap.copy = {}; render(); return true; }
    if ('capVersions' in data) { await capabilityController.versions(); return true; }
    if ('capVersion' in data) { await capabilityController.version(Number(data.capVersion)); return true; }
    if ('capAction' in data) { await capabilityController.action(data.capAction); return true; }
    if ('capRollback' in data) { await capabilityController.action('rollback', Number(data.capRollback)); return true; }
    if ('toolDetail' in data) {
      dialogReturnSelector = `[data-cap-preview-trigger="tool:${data.toolDetail}"]`;
      cap.tool = catalog.tools.find((tool) => tool.id === data.toolDetail);
      cap.detail = null;
      cap.dataDetail = null;
      cap.form = '';
      if (state.route.page !== 'skills') {
        history.pushState(null, '', '#/skills');
        await showRoute();
      } else {
        render();
      }
      focusPreview();
      return true;
    }
    if ('useSkill' in data) {
      await selectCapability(data.useSkill);
      return true;
    }
    if ('useMethod' in data) {
      await useMethod(data.useMethod);
      return true;
    }
    if ('useTool' in data) {
      const tool = catalog.tools.find((item) => item.id === data.useTool && item.selectable);
      if (!tool) {
        state.error = '此工具不可单独选择。';
        render();
        return true;
      }
      dialogReturnSelector = '';
      if (previewIsOpen()) capabilityController.close();
      await goToResearchDraft();
      controller.setTools([...state.toolIds, tool.id]);
      render();
      document.querySelector('#prompt')?.focus();
      return true;
    }
    if ('capArtifact' in data) {
      const ticket = getPageGeneration();
      if (!creationArtifacts(state.detail).some((file) => file.id === data.capArtifact)) {
        state.error = '请选择专用创建会话的实际候选产物。';
        render();
        return true;
      }
      const result = await capabilityController.fromArtifact(state.detail.id, data.capArtifact);
      if (ticket !== getPageGeneration()) return true;
      if (result) {
        history.pushState(null, '', '#/skills');
        await showRoute();
      } else {
        state.error = cap.error;
        render();
      }
      return true;
    }
    if (!cap.editor) return false;
    const editActions = [
      'inputAdd',
      'inputRemove',
      'stepAdd',
      'stepRemove',
      'stepMove',
      'packageFileAdd',
      'packageFileRemove',
      'reviewScript',
    ];
    if (!editActions.some((key) => key in data)) return false;
    captureEditor();
    const editor = cap.editor;
    if ('inputAdd' in data) editor.metadata.inputs.push({ name: '', label: '', type: 'text', required: true });
    if ('inputRemove' in data) editor.metadata.inputs.splice(Number(data.inputRemove), 1);
    if ('stepAdd' in data) editor.steps.push(newWorkflowStep());
    if ('stepRemove' in data) editor.steps.splice(Number(data.stepRemove), 1);
    let stepFocus = '';
    if ('stepMove' in data) {
      const feedback = moveStepWithFeedback(editor.steps, Number(data.stepMove), Number(data.direction));
      editor.steps = feedback.steps;
      cap.stepAnnouncement = feedback.announcement;
      stepFocus = feedback.focusId;
    }
    if ('packageFileAdd' in data) editor.files.push({ path: '', content: '' });
    if ('packageFileRemove' in data) {
      editor.files.splice(Number(data.packageFileRemove), 1);
      editor.reviewed_scripts = [];
    }
    if ('reviewScript' in data) {
      await capabilityController.run(async () => {
        const file = editor.files[Number(data.reviewScript)];
        if (!file || typeof file.content !== 'string' || !/^scripts\/.*\.py$/.test(file.path)) {
          throw new Error('只可审查当前候选的研究 Python 脚本。');
        }
        const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(file.content));
        file.sha256 = [...new Uint8Array(hash)].map((byte) => byte.toString(16).padStart(2, '0')).join('');
        editor.reviewed_scripts = [...new Set([...editor.reviewed_scripts, file.sha256])];
        cap.success = '已记录你对当前脚本字节的审查确认；仍需保存并检查。';
      });
    }
    render();
    if (stepFocus) document.getElementById(stepFocus)?.focus({ preventScroll: true });
    return true;
  }

  return {
    previewIsOpen,
    focusPreview,
    closePreview,
    captureEditor,
    goToResearchDraft,
    selectCapability,
    useMethod,
    handleKeydown,
    handleClick,
  };
}
