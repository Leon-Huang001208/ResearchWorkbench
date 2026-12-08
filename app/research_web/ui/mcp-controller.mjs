/**
 * MCP Marketplace, registry sync, installation lifecycle, OAuth, and publisher controller.
 */
import {
  emptyMCPInstallation,
  mcpEnvironmentPayload,
  mcpInstallationFor,
  mcpInstallationState,
  mcpInstallSelection,
} from './mcp-marketplace.mjs';

export function createMCPController({
  api,
  getState,
  getCapabilityState,
  getPageGeneration,
  getDraftSessionId,
  render,
  safeLog,
  document = globalThis.document,
  location = globalThis.location,
  confirm = (...args) => globalThis.confirm?.(...args),
}) {
  let mcpCatalogGeneration = 0;
  let mcpDetailGeneration = 0;
  let mcpPublisherGeneration = 0;
  let mcpInstallGeneration = 0;
  let mcpDetailRequestIdentity = '';

  let state = {
    registries: [],
    installations: [],
    approvals: [],
    approvalBusy: '',
    runtimeAvailable: null,
    runtimeError: '',
    selectedRegistryId: '',
    query: '',
    page: null,
    detail: null,
    returnIdentity: null,
    loading: false,
    syncing: false,
    error: '',
    installation: emptyMCPInstallation(),
    publisher: { source: '', result: null, resultSource: '', error: '', busy: false },
  };

  const currentRoute = () => getState().route;

  function focusDialog() {
    document.querySelector('.mcp-server-dialog [data-mcp-detail-close]')?.focus?.({ preventScroll: true });
  }

  function currentMarketRoute() {
    const cap = getCapabilityState();
    return currentRoute().page === 'skills' && cap.kindFilter === 'connector' && cap.view === 'market';
  }

  function findTrigger(identity) {
    if (!identity) return null;
    return [...(document.querySelectorAll?.('[data-mcp-server-detail]') || [])].find(
      (item) =>
        item.dataset.registryId === identity.registryId &&
        item.dataset.serverName === identity.serverName &&
        item.dataset.serverVersion === identity.version,
    ) || null;
  }

  function invalidateDetailRequest() {
    mcpDetailGeneration += 1;
    mcpInstallGeneration += 1;
    mcpDetailRequestIdentity = '';
    state.loading = false;
    state.detail = null;
    state.returnIdentity = null;
    state.installation = emptyMCPInstallation();
  }

  function invalidateRequests() {
    mcpCatalogGeneration += 1;
    mcpPublisherGeneration += 1;
    invalidateDetailRequest();
    state.loading = false;
    state.syncing = false;
    state.publisher.busy = false;
  }

  function closeDialog({ restoreFocus = true } = {}) {
    if (!state.detail) return false;
    const identity = state.returnIdentity;
    mcpInstallGeneration += 1;
    state.detail = null;
    state.returnIdentity = null;
    state.installation = emptyMCPInstallation();
    render();
    if (restoreFocus && identity) {
      findTrigger(identity)?.focus?.({ preventScroll: true });
    }
    return true;
  }

  function replaceInstallation(record) {
    if (!record?.id) return;
    state.installations = [
      record,
      ...state.installations.filter((item) => item?.id !== record.id),
    ];
  }

  async function loadRuntimeInventory() {
    try {
      const [response, approvals] = await Promise.all([api.mcpInstallations(), api.mcpApprovals()]);
      state.installations = Array.isArray(response?.items) ? response.items : [];
      state.approvals = Array.isArray(approvals?.items)
        ? approvals.items.filter((item) => item?.status === 'pending')
        : [];
      state.runtimeAvailable = true;
      state.runtimeError = '';
    } catch (error) {
      state.installations = [];
      state.approvals = [];
      state.runtimeAvailable = false;
      state.runtimeError =
        error?.code === 'mcp_runtime_disabled'
          ? 'MCP Runtime 功能开关尚未启用；当前仍可浏览 Registry。'
          : error?.message || 'MCP Runtime 状态读取失败；Registry 浏览仍可使用。';
      safeLog('mcp_runtime_inventory_failed', { status: error?.code || 'request_failed' });
    }
  }

  async function decideApproval(approvalId, approve) {
    const approval = state.approvals.find((item) => item?.id === approvalId);
    if (!approval?.session_id || state.approvalBusy) return;
    state.approvalBusy = approvalId;
    state.runtimeError = '';
    render();
    try {
      if (approve) await api.mcpApprove(approvalId, { session_id: approval.session_id });
      else await api.mcpDeny(approvalId, { session_id: approval.session_id });
      state.approvals = state.approvals.filter((item) => item?.id !== approvalId);
      safeLog('mcp_approval_decided', { status: approve ? 'approved' : 'denied' });
    } catch (error) {
      state.runtimeError = error?.message || 'MCP 人工审批提交失败。';
      safeLog('mcp_approval_decision_failed', { status: error?.code || 'request_failed' });
    } finally {
      state.approvalBusy = '';
      render();
    }
  }

  async function loadMarketplace({ sync = false, reloadRegistries = false } = {}) {
    if (state.loading || state.syncing) return;
    const ticket = getPageGeneration();
    const operation = ++mcpCatalogGeneration;
    const request = { registryId: state.selectedRegistryId, query: state.query, sync };
    const current = () =>
      operation === mcpCatalogGeneration &&
      ticket === getPageGeneration() &&
      currentMarketRoute() &&
      request.query === state.query &&
      (!request.registryId || request.registryId === state.selectedRegistryId);
    state.error = '';
    state[sync ? 'syncing' : 'loading'] = true;
    render();
    try {
      if (reloadRegistries || state.runtimeAvailable === null) {
        await loadRuntimeInventory();
        if (!current()) return;
      }
      if (reloadRegistries || !state.registries.length) {
        const response = await api.mcpRegistries();
        if (!current()) return;
        const registries = Array.isArray(response.items) ? response.items : [];
        state.registries = registries;
        if (!registries.some((item) => item.id === state.selectedRegistryId)) {
          state.selectedRegistryId = registries[0]?.id || '';
        }
      }
      if (
        operation !== mcpCatalogGeneration ||
        ticket !== getPageGeneration() ||
        !currentMarketRoute() ||
        request.query !== state.query
      ) {
        return;
      }
      const registryId = state.selectedRegistryId;
      request.registryId = registryId;
      if (!registryId) {
        state.page = null;
        return;
      }
      const page = sync
        ? await api.mcpSyncRegistry(registryId, { search: request.query || null, cursor: null, limit: 100 })
        : await api.mcpServers({ registryId, search: request.query, limit: 100 });
      if (!current()) return;
      state.page = page;
      safeLog(sync ? 'mcp_registry_sync_finished' : 'mcp_registry_catalog_loaded', {
        status: state.page?.stale ? 'stale' : 'ready',
      });
    } catch (error) {
      if (!current()) return;
      state.error = error?.message || 'MCP Registry 暂时不可用，请稍后重试。';
      safeLog(sync ? 'mcp_registry_sync_failed' : 'mcp_registry_catalog_failed', {
        status: error?.code || 'request_failed',
      });
    } finally {
      if (operation === mcpCatalogGeneration) {
        state.loading = false;
        state.syncing = false;
        render();
      }
    }
  }

  async function openServerDetail(identity) {
    if (state.loading || state.syncing || !identity.registryId || !identity.serverName || !identity.version) return;
    const ticket = getPageGeneration();
    const operation = ++mcpDetailGeneration;
    const requested = {
      registryId: identity.registryId,
      serverName: identity.serverName,
      version: identity.version,
    };
    const identityKey = JSON.stringify([requested.registryId, requested.serverName, requested.version]);
    mcpDetailRequestIdentity = identityKey;
    mcpInstallGeneration += 1;
    state.installation = emptyMCPInstallation();
    const current = () =>
      operation === mcpDetailGeneration &&
      identityKey === mcpDetailRequestIdentity &&
      ticket === getPageGeneration() &&
      currentRoute().page === 'skills' &&
      getCapabilityState().kindFilter === 'connector';
    state.loading = true;
    state.error = '';
    render();
    try {
      const detail = await api.mcpServerVersion(requested.registryId, requested.serverName, requested.version);
      if (!current()) return;
      state.detail = detail;
      state.returnIdentity = requested;
      const existing = mcpInstallationFor(requested, state.installations);
      if (existing) {
        state.installation = mcpInstallationState(existing);
        if (state.installation.probeStatus === 'ready') {
          try {
            const capabilities = await api.mcpInstallationCapabilities(existing.id);
            if (current()) state.installation.capabilities = capabilities;
          } catch (error) {
            if (current() && error?.code !== 'mcp_capabilities_unavailable') {
              state.installation.error = error?.message || 'MCP 能力快照读取失败。';
            }
          }
        }
      }
    } catch (error) {
      if (!current()) return;
      state.error = error?.message || 'MCP Server 详情读取失败。';
      safeLog('mcp_registry_detail_failed', { status: error?.code || 'request_failed' });
    } finally {
      if (operation !== mcpDetailGeneration) return;
      state.loading = false;
      render();
      if (state.detail) focusDialog();
      else findTrigger(requested)?.focus?.({ preventScroll: true });
    }
  }

  async function runInstallPreview() {
    const detail = state.detail;
    const installation = state.installation;
    if (!detail || !installation.target || installation.busy) return;
    let selection;
    try {
      selection = mcpInstallSelection(detail, installation.target);
    } catch {
      installation.error = '请选择客户端已验证的固定本地包或 Streamable HTTP 目标。';
      render();
      return;
    }
    const ticket = getPageGeneration();
    const operation = ++mcpInstallGeneration;
    installation.busy = 'preview';
    installation.error = '';
    installation.preview = null;
    installation.confirmationToken = '';
    render();
    try {
      const result = await api.mcpInstallationPreview(selection);
      if (operation !== mcpInstallGeneration || ticket !== getPageGeneration() || state.detail !== detail) return;
      if (!result?.plan || typeof result.confirmation_token !== 'string' || !result.confirmation_token) {
        throw new Error('安装预览响应格式异常。');
      }
      installation.preview = result.plan;
      installation.confirmationToken = result.confirmation_token;
      installation.installStatus = 'preview_ready';
      safeLog('mcp_installation_preview_ready', {
        status: result.plan.target_kind === 'remote' ? 'remote' : 'local',
      });
    } catch (error) {
      if (operation !== mcpInstallGeneration || ticket !== getPageGeneration() || state.detail !== detail) return;
      installation.error = error?.message || '安装预览失败，请检查固定版本与制品完整性。';
      safeLog('mcp_installation_preview_failed', { status: error?.code || 'request_failed' });
    } finally {
      if (operation === mcpInstallGeneration) {
        installation.busy = '';
        render();
      }
    }
  }

  async function runInstallConfirmation() {
    const detail = state.detail;
    const installation = state.installation;
    const form = document.querySelector('[data-mcp-install-form]');
    if (!detail || !installation.preview || !installation.confirmationToken || installation.busy || !form) return;
    const inputs = [...(form.querySelectorAll?.('[data-mcp-env-value]') || [])];
    let environmentValues;
    try {
      environmentValues = mcpEnvironmentPayload(
        inputs.map((input) => ({ name: input.dataset.mcpEnvName, value: input.value })),
        installation.preview.environment_names,
        form.querySelector?.('[data-mcp-install-confirm]')?.checked === true,
      );
    } catch (error) {
      installation.error =
        error.message === 'installation_confirmation_required'
          ? '请先勾选二次确认，确认你已核对完整安装摘要。'
          : '请为预览列出的每个环境变量填写本次值。';
      render();
      return;
    }
    const ticket = getPageGeneration();
    const operation = ++mcpInstallGeneration;
    installation.busy = 'install';
    installation.error = '';
    render();
    const request = { confirmation_token: installation.confirmationToken, environment_values: environmentValues };
    const pending = api.mcpInstall(request);
    inputs.forEach((input) => {
      input.value = '';
    });
    Object.keys(environmentValues).forEach((name) => {
      delete environmentValues[name];
    });
    request.confirmation_token = '';
    request.environment_values = {};
    try {
      const result = await pending;
      if (operation !== mcpInstallGeneration || ticket !== getPageGeneration() || state.detail !== detail) return;
      const installationId = result?.installation?.id;
      if (typeof installationId !== 'string' || !installationId) throw new Error('安装结果缺少记录 ID。');
      installation.preview = null;
      installation.confirmationToken = '';
      installation.installationId = installationId;
      installation.installStatus = 'installed';
      installation.probeStatus = 'not_run';
      installation.enableStatus = 'disabled';
      installation.authorizationStatus = 'not_authorized';
      installation.record = { ...result.installation, runtime_status: 'installed', active: false };
      replaceInstallation(installation.record);
      safeLog('mcp_installation_finished', { status: 'installed' });
    } catch (error) {
      if (operation !== mcpInstallGeneration || ticket !== getPageGeneration() || state.detail !== detail) return;
      installation.error = error?.message || '安装失败；未自动探测、启用或授权。';
      safeLog('mcp_installation_failed', { status: error?.code || 'request_failed' });
    } finally {
      Object.keys(environmentValues).forEach((name) => {
        delete environmentValues[name];
      });
      if (operation === mcpInstallGeneration) {
        installation.busy = '';
        render();
      }
    }
  }

  async function runInstalledAction(action) {
    const detail = state.detail;
    const installation = state.installation;
    if (!detail || installation.installStatus !== 'installed' || !installation.installationId || installation.busy) {
      return;
    }
    if (action === 'enable' && installation.probeStatus !== 'ready') return;
    if (action === 'disable' && installation.enableStatus !== 'enabled') return;
    const ticket = getPageGeneration();
    const operation = ++mcpInstallGeneration;
    installation.busy = action;
    installation.error = '';
    render();
    try {
      const result =
        action === 'probe'
          ? await api.mcpProbeInstallation(installation.installationId)
          : action === 'enable'
            ? await api.mcpEnableInstallation(installation.installationId)
            : await api.mcpDisableInstallation(installation.installationId);
      if (operation !== mcpInstallGeneration || ticket !== getPageGeneration() || state.detail !== detail) return;
      if (action === 'probe') {
        installation.probeStatus = 'ready';
        installation.capabilities = result;
      } else if (action === 'enable') {
        installation.probeStatus = 'ready';
        installation.enableStatus = result?.active === true || result?.status === 'enabled' ? 'enabled' : 'disabled';
        if (installation.enableStatus !== 'enabled') throw new Error('Runtime 未确认启用状态。');
      } else {
        installation.enableStatus = result?.active === false ? 'disabled' : 'enabled';
        if (installation.enableStatus !== 'disabled') throw new Error('Runtime 未确认停用状态。');
      }
      if (installation.record) {
        installation.record = {
          ...installation.record,
          runtime_status: action === 'probe' ? 'ready' : installation.enableStatus,
          active: installation.enableStatus === 'enabled',
        };
        replaceInstallation(installation.record);
      }
      safeLog(`mcp_installation_${action}_finished`, {
        status: action === 'probe' ? 'ready' : installation.enableStatus,
      });
    } catch (error) {
      if (operation !== mcpInstallGeneration || ticket !== getPageGeneration() || state.detail !== detail) return;
      if (action === 'probe') installation.probeStatus = 'failed';
      installation.error =
        error?.message ||
        `${action === 'probe' ? '健康探测' : action === 'enable' ? 'Runtime 启用' : 'Runtime 停用'}失败。`;
      safeLog(`mcp_installation_${action}_failed`, { status: error?.code || 'request_failed' });
    } finally {
      if (operation === mcpInstallGeneration) {
        installation.busy = '';
        render();
      }
    }
  }

  async function removeInstallation() {
    const detail = state.detail;
    const installation = state.installation;
    if (!detail || !installation.installationId || installation.busy || installation.enableStatus === 'enabled') return;
    if (!(await confirm('移除此 MCP 安装记录及其隔离文件？已启用的安装必须先停用。'))) return;
    const ticket = getPageGeneration();
    const operation = ++mcpInstallGeneration;
    installation.busy = 'remove';
    installation.error = '';
    render();
    try {
      await api.mcpDeleteInstallation(installation.installationId);
      if (operation !== mcpInstallGeneration || ticket !== getPageGeneration() || state.detail !== detail) return;
      state.installations = state.installations.filter((item) => item?.id !== installation.installationId);
      state.installation = emptyMCPInstallation();
      safeLog('mcp_installation_removed', { status: 'deleted' });
    } catch (error) {
      if (operation !== mcpInstallGeneration || ticket !== getPageGeneration() || state.detail !== detail) return;
      installation.error = error?.message || 'MCP 安装移除失败。';
      safeLog('mcp_installation_remove_failed', { status: error?.code || 'request_failed' });
    } finally {
      if (operation === mcpInstallGeneration) {
        state.installation.busy = '';
        render();
      }
    }
  }

  async function classifyTool(toolName, riskTier, allowUnattended) {
    const installation = state.installation;
    if (!installation.installationId || installation.busy) return;
    installation.busy = `classify:${toolName}`;
    installation.error = '';
    render();
    try {
      const result = await api.mcpClassifyTool(installation.installationId, {
        tool_name: toolName,
        risk_tier: riskTier,
        allow_unattended: allowUnattended === true && riskTier === 'read_only',
      });
      const tools = installation.capabilities?.tools;
      const tool = Array.isArray(tools) ? tools.find((item) => item?.name === toolName) : null;
      if (tool) {
        tool.risk_tier = result.risk_tier;
        tool.allow_unattended = result.allow_unattended === true;
        tool.schema_sha256 = result.schema_sha256;
      }
      installation.authorizationStatus = 'not_authorized';
      safeLog('mcp_tool_policy_updated', { status: result.risk_tier || 'updated' });
    } catch (error) {
      installation.error = error?.message || 'MCP 工具风险分级保存失败。';
      safeLog('mcp_tool_policy_failed', { status: error?.code || 'request_failed' });
    } finally {
      installation.busy = '';
      render();
    }
  }

  async function authorizeTool(toolName) {
    const installation = state.installation;
    const sessionId = getDraftSessionId();
    const tool = installation.capabilities?.tools?.find?.((item) => item?.name === toolName);
    const version = installation.record?.plan?.server_version;
    if (
      !sessionId ||
      !installation.installationId ||
      installation.enableStatus !== 'enabled' ||
      !tool?.schema_sha256 ||
      !version ||
      installation.busy
    ) {
      return;
    }
    installation.busy = `authorize:${toolName}`;
    installation.error = '';
    render();
    try {
      await api.mcpAuthorizeSession(sessionId, {
        installation_id: installation.installationId,
        version,
        tool_name: toolName,
        schema_sha256: tool.schema_sha256,
      });
      tool.authorized = true;
      installation.authorizationStatus = 'authorized';
      safeLog('mcp_session_tool_authorized', { status: 'active' });
    } catch (error) {
      installation.error = error?.message || '当前研究会话的 MCP 工具授权失败。';
      safeLog('mcp_session_tool_authorization_failed', { status: error?.code || 'request_failed' });
    } finally {
      installation.busy = '';
      render();
    }
  }

  async function startOAuth() {
    const installation = state.installation;
    const resource = installation.record?.plan?.endpoint;
    if (!installation.installationId || !resource || installation.busy) return;
    installation.busy = 'oauth';
    installation.error = '';
    render();
    try {
      const result = await api.mcpStartOAuth(installation.installationId, { resource });
      if (typeof result?.authorization_url !== 'string' || !result.authorization_url.startsWith('https://')) {
        throw new Error('OAuth 授权地址无效。');
      }
      location.assign?.(result.authorization_url);
    } catch (error) {
      installation.error = error?.message || 'MCP OAuth 授权启动失败。';
      safeLog('mcp_oauth_start_failed', { status: error?.code || 'request_failed' });
    } finally {
      installation.busy = '';
      render();
    }
  }

  async function runPublisherAction(action) {
    const publisher = state.publisher;
    if (publisher.busy) return;
    publisher.error = '';
    publisher.result = null;
    let value;
    try {
      value = JSON.parse(publisher.source);
    } catch {
      publisher.error = 'server.json 不是有效 JSON；请修正后重试。';
      render();
      return;
    }
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      publisher.error = 'server.json 顶层必须是对象。';
      render();
      return;
    }
    const ticket = getPageGeneration();
    const operation = ++mcpPublisherGeneration;
    const source = publisher.source;
    const current = () =>
      operation === mcpPublisherGeneration && ticket === getPageGeneration() && source === publisher.source;
    publisher.busy = true;
    render();
    try {
      const result = action === 'preview' ? await api.mcpPublisherPreview(value) : await api.mcpPublisherValidate(value);
      if (!current()) return;
      publisher.result = result;
      publisher.resultSource = source;
      safeLog('mcp_publisher_handoff_finished', {
        status: publisher.result?.valid === false ? 'invalid' : 'valid',
      });
    } catch (error) {
      if (!current()) return;
      publisher.error = error?.message || 'server.json 处理失败，请检查后重试。';
      safeLog('mcp_publisher_handoff_failed', { status: error?.code || 'request_failed' });
    } finally {
      if (operation === mcpPublisherGeneration) {
        publisher.busy = false;
        render();
      }
    }
  }

  async function handleClick(data) {
    if ('mcpDetailClose' in data) { closeDialog(); return true; }
    if ('mcpMarketRetry' in data) { await loadMarketplace({ reloadRegistries: !state.registries.length }); return true; }
    if ('mcpSync' in data) { await loadMarketplace({ sync: true }); return true; }
    if ('mcpServerDetail' in data) {
      await openServerDetail({
        registryId: data.registryId,
        serverName: data.serverName,
        version: data.serverVersion,
      });
      return true;
    }
    if ('mcpInstallPreview' in data) { await runInstallPreview(); return true; }
    if ('mcpInstallReset' in data) {
      mcpInstallGeneration += 1;
      state.installation = { ...emptyMCPInstallation(), target: state.installation.target };
      render();
      return true;
    }
    if ('mcpInstallConfirmAction' in data) { await runInstallConfirmation(); return true; }
    if ('mcpInstallProbe' in data) { await runInstalledAction('probe'); return true; }
    if ('mcpInstallEnable' in data) { await runInstalledAction('enable'); return true; }
    if ('mcpInstallDisable' in data) { await runInstalledAction('disable'); return true; }
    if ('mcpInstallRemove' in data) { await removeInstallation(); return true; }
    if ('mcpAuthorizeTool' in data) { await authorizeTool(data.mcpAuthorizeTool); return true; }
    if ('mcpOauthStart' in data) { await startOAuth(); return true; }
    if ('mcpApprovalApprove' in data) { await decideApproval(data.mcpApprovalApprove, true); return true; }
    if ('mcpApprovalDeny' in data) { await decideApproval(data.mcpApprovalDeny, false); return true; }
    if ('mcpPublisherAction' in data) { await runPublisherAction(data.mcpPublisherAction); return true; }
    return false;
  }

  async function handleChange(target) {
    if ('mcpRegistry' in target.dataset) {
      const preserveContextFocus = document.activeElement === target;
      invalidateDetailRequest();
      state.selectedRegistryId = target.value;
      state.page = null;
      state.detail = null;
      state.error = '';
      await loadMarketplace();
      if (
        preserveContextFocus &&
        currentMarketRoute() &&
        (!document.activeElement?.id || document.activeElement.id === target.id)
      ) {
        document.getElementById(target.id)?.focus?.({ preventScroll: true });
      }
      return true;
    }
    if ('mcpInstallTarget' in target.dataset) {
      mcpInstallGeneration += 1;
      state.installation = { ...emptyMCPInstallation(), target: target.value };
      render();
      return true;
    }
    if ('mcpRiskSelect' in target.dataset) {
      const checkbox = target.closest('[data-mcp-tool-policy]')?.querySelector('[name="allow_unattended"]');
      if (checkbox) {
        checkbox.disabled = target.value !== 'read_only';
        if (checkbox.disabled) checkbox.checked = false;
      }
      return true;
    }
    return false;
  }

  function handleInput(target) {
    if ('mcpQuery' in target.dataset) {
      invalidateDetailRequest();
      mcpCatalogGeneration += 1;
      state.loading = false;
      state.syncing = false;
      state.query = target.value;
      state.page = null;
      render();
      return true;
    }
    if ('mcpPublisherSource' in target.dataset) {
      mcpPublisherGeneration += 1;
      state.publisher.busy = false;
      state.publisher.source = target.value;
      state.publisher.result = null;
      state.publisher.resultSource = '';
      state.publisher.error = '';
      render();
      return true;
    }
    return false;
  }

  async function handleSubmit(form) {
    if (form.matches?.('[data-mcp-search]')) {
      await loadMarketplace();
      return true;
    }
    if (form.matches?.('[data-mcp-tool-policy]')) {
      const values = new FormData(form);
      await classifyTool(
        form.dataset.mcpToolPolicy,
        String(values.get('risk_tier') || 'external_write_high_risk'),
        values.get('allow_unattended') === 'on',
      );
      return true;
    }
    return false;
  }

  function resetOnContextChange({ resetDetailOnly = false } = {}) {
    if (resetDetailOnly) {
      state = {
        ...state,
        detail: null,
        returnIdentity: null,
        error: '',
        loading: false,
        syncing: false,
      };
      return;
    }
    state = {
      ...state,
      query: '',
      page: null,
      detail: null,
      returnIdentity: null,
      error: '',
      loading: false,
      syncing: false,
    };
  }

  return {
    get state() {
      return state;
    },
    invalidateRequests,
    closeDialog,
    loadRuntimeInventory,
    loadMarketplace,
    handleClick,
    handleChange,
    handleInput,
    handleSubmit,
    resetOnContextChange,
  };
}
