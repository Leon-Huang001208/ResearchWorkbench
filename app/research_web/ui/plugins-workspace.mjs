/** Capability-center Plugin controls. Secrets stay in form DOM for one request. */
import { escapeHTML as e } from './markdown.mjs';
import { renderMCPCredentials } from './mcp-credentials.mjs';

const list = value => Array.isArray(value) ? value : [];
const support = { supported: '支持', limited: '有限支持', unsupported: '不支持' };
const reasons = {mcp_offline_python_sandbox_required:'仅支持 macOS 离线 Python MCP；禁网络、子进程与供应商凭据，需独立沙箱权限审核',mcp_managed_local_process_isolation_required:'受管本地 MCP 缺少操作系统进程隔离，保持停用；可使用固定远程端点',review_required:'等待本版本权限审核',native_discovery_pending:'等待 DSH 确认发现原生能力',native_preview_confirmation_required:'等待原生安装预览与确认',native_tool_session_authorization_required:'实际工具仍需当前会话授权',native_validation_failed:'未通过现有能力校验',component_path_missing:'声明的组件路径不存在',component_declaration_unsupported:'组件声明格式尚未适配',host_hook_scripts_require_os_sandbox_and_event_review:'当前宿主 Hook 尚未适配，保持停用',hook_semantics_unsupported:'此 Hook 事件或行为尚未适配',os_sandbox_unavailable:'当前平台缺少操作系统沙箱，保持停用',macos_seatbelt_shell_builtins_only:'macOS 沙箱 Shell 子集，禁网络与外部进程',host_specific_extension:'宿主专用扩展尚未适配',host_execution_or_configuration_unsupported:'宿主执行或配置变更尚未适配',native_registry_selection_required:'需要映射到原生固定版本 Registry 安装',plugin_instruction_semantics_unsupported:'指令含未适配的宿主权限或执行语法'};
const button = (action, label, busy, extra = '') => `<button type="button" class="button${action === 'uninstall' ? ' danger-outline' : ''}" data-plugin-action="${action}" ${busy ? 'disabled' : ''} ${extra}>${label}</button>`;
const REFRESH_SVG = '<svg class="ui-icon rwb-refresh-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/></svg>';
const UPLOAD_SVG = '<svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>';
const messageTone = text => /失败|未标为就绪|等待|未知|受限|停用/.test(String(text || '')) ? 'warning' : 'live';

function renderCallApprovals(state) {
  const session = state.approvalSessionId || '';
  const pending = list(state.mcpApprovals).filter(item => item.status === 'pending' && item.session_id === session);
  return `<section class="rwb-sp-plugin-section plugin-call-approvals"><h4>待审工具调用</h4><label>待审批会话 <select data-plugin-approval-session ${state.busy ? 'disabled' : ''}><option value="">选择当前用户的研究会话</option>${list(state.sessions).map(item => `<option value="${e(item.id)}" ${item.id === session ? 'selected' : ''}>${e(item.title || item.id)}</option>`).join('')}</select></label>${button('mcp-approvals', '刷新待审调用', state.busy || !session)}<p class="muted">批准仅适用于本次调用、所选会话及已锁定的工具和输入摘要；参数正文不会在此显示。</p>${pending.map(item => `<div class="rwb-sp-plugin-tool-row plugin-tool"><strong>${e(item.tool_name)}</strong><small>v${e(item.version)}</small><div class="button-row">${button('mcp-call-deny', '拒绝本次调用', state.busy, `data-approval="${e(item.id)}"`)}${button('mcp-call-approve', '批准本次调用', state.busy, `data-approval="${e(item.id)}"`)}</div></div>`).join('') || (session ? '<p class="muted">当前会话没有待审调用。</p>' : '')}</section>`;
}

export function renderPluginWorkspace(state) {
  const items = list(state.items);
  const rawQuery = typeof state.pluginQuery === 'string' ? state.pluginQuery : '';
  const query = rawQuery.trim().toLocaleLowerCase();
  const tools = list(state.mcpSnapshot?.capabilities?.tools);
  const filteredTools = query
    ? tools.filter(tool => [tool.name, tool.description].filter(Boolean).join(' ').toLocaleLowerCase().includes(query))
    : tools;
  const filteredItems = query
    ? items.filter(row => {
        const hay = [row.name, row.version, row.digest, ...list(row.components).map(c => `${c.kind || ''} ${c.key || ''}`)]
          .filter(Boolean)
          .join(' ')
          .toLocaleLowerCase();
        if (hay.includes(query)) return true;
        return row.digest === state.selected && filteredTools.length > 0;
      })
    : items;
  const item = filteredItems.find(row => row.digest === state.selected) || (query ? filteredItems[0] : items.find(row => row.digest === state.selected));
  const isSelectedActive = Boolean(item && item.digest === state.selected);
  const grantsSet = isSelectedActive
    ? (state.grants instanceof Set ? state.grants : new Set(Array.isArray(state.grants) ? state.grants : []))
    : new Set();
  const pendingList = Array.isArray(state.pending) ? state.pending : [];
  const scopedState = isSelectedActive
    ? state
    : { ...state, mcpKey: '', mcpPreview: null, mcpSnapshot: null, mcpApprovals: [], approvalSessionId: '', mcpCredential: null, mcpCandidate: null, mcpEvaluationPreview: null, mcpEvaluationCutoff: '', mcpBudget: null };
  const activeFilteredTools = isSelectedActive ? filteredTools : [];
  const activeTools = isSelectedActive ? tools : [];
  const admin = !state.user || state.user.role === 'admin';
  const busy = state.busy;
  const runtime = list(state.runtimeItems).find(row => row.digest === item?.digest);
  const projected = runtime || item;
  const grants = list(item?.permissions);
  const allGranted = grants.every(grant => grantsSet.has(grant));
  const mcp = list(projected?.components).filter(component => component.kind === 'mcp' && component.selection);
  const selectedMCP = mcp.find(component => component.key === scopedState.mcpKey) || mcp[0];
  const localMCPBlocked = selectedMCP?.selection?.package_index != null && (selectedMCP.sandbox_available === false || selectedMCP.reason === 'mcp_managed_local_process_isolation_required');
  const showFilter = items.length + tools.length > 3 || query !== '';
  return `<section class="plugin-workspace rwb-sp-plugins" aria-label="插件管理" aria-busy="${Boolean(busy)}">
    <div class="rwb-sp-group">
      <div class="rwb-sp-group-header">
        <h2 class="rwb-sp-group-title">扩展包导入与同步</h2>
        <button type="button" class="rwb-refresh-btn is-sm${busy ? ' is-spinning' : ''}" data-plugin-action="reload" ${busy ? 'disabled' : ''} aria-label="刷新状态" title="刷新状态">${REFRESH_SVG}<span>刷新状态</span></button>
      </div>
      <div class="rwb-sp-card">
        ${state.user ? `<div class="rwb-sp-row rwb-sp-plugin-row">
          <div class="rwb-sp-row-copy">
            <span class="rwb-sp-row-title">审批范围</span>
            <span class="rwb-sp-row-desc">管理员共享对所有用户生效；个人范围仅对当前账号生效。</span>
          </div>
          <div class="rwb-sp-row-control">
            <fieldset class="rwb-segments">
              <legend class="sr-only">审批范围</legend>
              <div role="radiogroup" aria-label="审批范围">
                <label><input type="radio" name="plugin-scope" data-plugin-scope value="shared" ${state.scope === 'shared' ? 'checked' : ''} ${busy ? 'disabled' : ''}><span>管理员共享</span></label>
                <label><input type="radio" name="plugin-scope" data-plugin-scope value="personal" ${state.scope === 'personal' ? 'checked' : ''} ${busy ? 'disabled' : ''}><span>个人</span></label>
              </div>
            </fieldset>
            ${button('refresh-runtime', '应用到当前实例', busy)}
          </div>
        </div>` : ''}
        ${admin ? `<form data-plugin-import class="rwb-sp-row rwb-sp-plugin-row plugin-import">
          <div class="rwb-sp-row-copy">
            <span class="rwb-sp-row-title">导入固定版本插件 ZIP</span>
            <span class="rwb-sp-row-desc">${state.file ? `<span class="rwb-sp-file-chip">${e(state.file.name)}</span>` : '仅做离线拆包与权限指纹预览，不执行包内任何脚本。'}</span>
          </div>
          <div class="rwb-sp-row-control">
            <label class="rwb-sp-file-trigger">${UPLOAD_SVG}<span>${state.file ? '重新选择' : '选择 ZIP'}</span><input name="file" type="file" accept=".zip,application/zip" ${busy ? 'disabled' : ''}></label>
            <button class="button primary" type="submit" ${busy ? 'disabled' : ''}>安全预览</button>
          </div>
        </form>` : '<div class="rwb-sp-row rwb-sp-plugin-row"><div class="rwb-sp-row-copy"><span class="rwb-sp-row-desc">仅管理员可导入、审核和分发插件。你可以查看支持状态，并为已批准的 MCP 配置自己的凭据与会话授权。</span></div></div>'}
        <div data-plugin-section="status">${state.message ? `<div class="rwb-sp-row rwb-sp-plugin-row rwb-sp-plugin-status-row is-${messageTone(state.message)}"><span class="rwb-sp-dot is-${messageTone(state.message)}" aria-hidden="true"></span><p role="status" aria-live="polite" class="rwb-sp-row-desc">${e(state.message)}</p></div>` : '<p role="status" aria-live="polite" class="sr-only"></p>'}${state.error ? `<div class="rwb-sp-row rwb-sp-plugin-row rwb-sp-plugin-status-row is-danger"><span class="rwb-sp-dot is-danger" aria-hidden="true"></span><p role="alert" class="rwb-sp-plugin-error-text">${e(state.error)}</p></div>` : ''}</div>
      </div>
    </div>

    ${showFilter ? `<div class="rwb-sp-plugin-filter-bar" data-plugin-section="filter">
      <div class="rwb-sp-ds-search">
        <input type="search" data-plugin-filter value="${e(rawQuery)}" placeholder="搜索已导入插件、组件或工具…" aria-label="搜索插件或工具" ${busy ? 'disabled' : ''}>
        <button type="button" class="rwb-sp-ds-search-clear" data-plugin-action="clear-filter" aria-label="清空插件搜索" ${query ? '' : 'hidden'} ${busy ? 'disabled' : ''}>×</button>
      </div>
    </div>` : ''}

    <div class="rwb-sp-group" data-plugin-section="inventory">
      <div class="rwb-sp-group-header">
        <h2 class="rwb-sp-group-title">已导入扩展包${items.length ? `<span class="rwb-sp-group-count">${query ? `${filteredItems.length}/${items.length}` : items.length}</span>` : ''}</h2>
      </div>
      <div class="rwb-sp-card rwb-sp-plugin-inventory-card">
        ${items.length && !filteredItems.length ? `<div class="rwb-sp-plugin-empty-state is-borderless"><div class="rwb-sp-row-copy"><span class="rwb-sp-row-title">未找到匹配「${e(rawQuery.trim())}」的插件或工具</span><p class="rwb-sp-row-desc rwb-sp-plugin-empty">可更换关键词或清空搜索条件查看全部已导入扩展包。</p></div>${button('clear-filter', '清空搜索', busy)}</div>` : `<div class="plugin-layout${items.length ? '' : ' is-empty'}"><nav aria-label="插件版本" class="plugin-versions">${filteredItems.length ? filteredItems.map(row => `<button type="button" class="plugin-version ${row.digest === item?.digest ? 'selected' : ''}" data-plugin-select="${e(row.digest)}" ${busy ? 'disabled' : ''}><strong>${e(row.name)}</strong><span>v${e(row.version)} · ${row.enabled ? (state.user ? '批准分发' : '已启用投影') : row.state === 'superseded' ? '旧会话保留' : row.review ? '已审核' : '待审核'}</span><small>${e(row.digest.slice(0, 16))}</small></button>`).join('') : `<div class="rwb-sp-plugin-empty-state is-borderless"><div class="rwb-sp-row-copy"><span class="rwb-sp-row-title">尚未导入扩展包</span><p class="rwb-sp-row-desc rwb-sp-plugin-empty">导入固定版本 ZIP 后，可逐项查看权限、SHA-256 指纹与组件支持状态。</p></div></div>`}</nav>
        <div class="plugin-detail">${item ? `<h3>${e(item.name)} <span class="muted">v${e(item.version)}</span></h3><p class="plugin-digest">SHA-256 ${e(item.digest)}</p><p class="muted">${runtime ? '以下就绪状态来自当前 Host。' : state.user ? '此版本是审批仓记录，尚未在当前 Host 发现。' : '发布投影与 DSH 发现分开记录；下一次研究会话会核对原生加载。'}</p>
          <table class="plugin-components"><thead><tr><th>组件</th><th>兼容程度</th><th>当前执行状态</th></tr></thead><tbody>${list(projected.components).map(component => `<tr><td>${e(component.kind)} / ${e(component.key)}</td><td>${e(support[component.support] || '未知')}</td><td><span data-plugin-reason="${e(component.reason || '')}">${component.ready ? 'Host 已加载并授权' : e(reasons[component.reason] || component.reason || '尚未就绪')}</span>${component.issues?.length ? `<ul>${component.issues.map(issue => `<li>${e(issue.code)}：${e(issue.message)}</li>`).join('')}</ul>` : ''}</td></tr>`).join('')}</tbody></table>
          <details class="rwb-sp-plugin-inspect"><summary>检查原始文件与内容摘要（${list(item.file_inventory).length} 个）</summary><ul class="plugin-files">${list(item.file_inventory).map(file => `<li><a href="${e(state.sourcePrefix + '/' + item.digest + '/files/' + file.path.split('/').map(encodeURIComponent).join('/'))}" download>${e(file.path)}</a> · ${e(String(file.bytes ?? ''))} B <code>${e(file.sha256)}</code></li>`).join('')}</ul></details>
          ${admin ? `<section class="rwb-sp-plugin-section rwb-sp-plugin-grants" aria-label="本版本请求的权限"><h4>本版本请求的权限</h4>${grants.map((grant, index) => `<label class="plugin-grant"><input type="checkbox" data-plugin-grant="${index}" ${grantsSet.has(grant) ? 'checked' : ''} ${busy ? 'disabled' : ''}> <code>${e(grant)}</code></label>`).join('') || '<p class="muted">此包没有可执行组件权限。</p>'}<div class="button-row">${button('select-grants', '选择本版本全部权限', busy)}${button('review', '审核并授权所选权限', busy || !allGranted)}</div><p class="muted">授权绑定本包摘要与全部权限。版本、脚本、依赖或新权限变化需要重新审核；安装不会运行包内安装脚本。</p></section>
          <div class="button-row">${button('enable', items.some(row => row.name === item.name && row.enabled && row.digest !== item.digest) ? '回滚到此已审版本' : '启用此已审版本', busy || !item.review)}${button('disable', '撤权并停用', busy || !(item.approved_for_sessions || item.enabled))}${button('uninstall', '卸载本版本', busy)}</div>` : ''}
          ${mcp.length ? `<section class="rwb-sp-plugin-section"><h3>此插件的 MCP</h3><label>组件 <select data-plugin-mcp ${busy ? 'disabled' : ''}>${mcp.map(component => `<option value="${e(component.key)}" ${component.key === selectedMCP?.key ? 'selected' : ''}>${e(component.key)}</option>`).join('')}</select></label><p class="muted">包审批、原生安装确认、实际字节/schema 审批、启用和会话授权各自保留。macOS 受管本地 MCP 仅开放离线 Python，安装包只读、独立临时目录可写，禁止网络、子进程与供应商凭据；其他本地运行方式保持停用。固定远程端点保留原审核流程。服务器 OAuth 回调尚未适配；需要 OAuth 的连接保持未就绪。</p><div class="button-row">${button('mcp-preview', '生成原生安装预览', busy || localMCPBlocked || !item.review)}${button('mcp-probe', '探测已安装组件', busy || localMCPBlocked)}${button('mcp-status', '查看当前工具与审批快照', busy)}${button('mcp-enable', '空闲时启用 MCP', busy || localMCPBlocked)}${button('mcp-disable', '停用 MCP', busy)}</div>
          ${scopedState.mcpPreview && !localMCPBlocked ? `<form data-plugin-mcp-install class="rwb-sp-plugin-subform"><h4>确认此固定安装计划</h4><details class="rwb-sp-plugin-inspect"><summary>查看固定安装计划</summary><pre class="rwb-sp-plugin-pre">${e(JSON.stringify(scopedState.mcpPreview.plan, null, 2))}</pre></details>${list(scopedState.mcpPreview.plan?.environment_names).map(name => `<label>${e(name)} <input type="password" name="${e(name)}" autocomplete="off" required ${busy ? 'disabled' : ''}></label>`).join('')}<button class="button primary" type="submit" ${busy ? 'disabled' : ''}>确认原生安装</button></form>` : ''}
          ${scopedState.mcpSnapshot ? `<h4>实际安装与工具快照</h4><details class="rwb-sp-plugin-inspect"><summary>查看安装指纹与 schema</summary><pre class="rwb-sp-plugin-pre">${e(JSON.stringify(scopedState.mcpSnapshot.fingerprint, null, 2))}</pre></details>${!state.user && admin ? button('mcp-review', '审核并锁定这份工具 schema', busy) : ''}<div class="rwb-sp-plugin-tool-list">${activeFilteredTools.length ? activeFilteredTools.map(tool => `<div class="rwb-sp-plugin-tool-row plugin-tool"><strong>${e(tool.name)}</strong><p>${e(tool.description || '')}</p><code>${e(tool.schema_sha256 || 'schema 尚未登记')}</code>${admin ? `<label>人工风险分类 <select data-plugin-risk="${e(tool.name)}" ${busy ? 'disabled' : ''}>${['read_only', 'private_data', 'external_write_high_risk'].map(risk => `<option value="${risk}" ${tool.risk_tier === risk ? 'selected' : ''}>${risk}</option>`).join('')}</select></label>${button('mcp-classify', '保存此工具风险分类', busy, `data-tool="${e(tool.name)}"`)}` : ''}<form data-plugin-authorize data-tool="${e(tool.name)}"><label>授权到已有会话 <select name="session_id" required ${busy ? 'disabled' : ''}><option value="">选择当前用户的研究会话</option>${list(state.sessions).map(session => `<option value="${e(session.id)}">${e(session.title || session.id)}</option>`).join('')}</select></label><button class="button" type="submit" ${busy || !tool.schema_sha256 ? 'disabled' : ''}>授予这个会话的固定工具权限</button></form></div>`).join('') : activeTools.length ? '<p class="muted">当前筛选下没有匹配的工具。</p>' : ''}</div>` : ''}</section>` : ''}
          ${renderMCPCredentials(scopedState, selectedMCP)}
          ${mcp.length ? renderCallApprovals(scopedState) : ''}
        ` : ''}</div></div>`}
      </div>
    </div>

    ${state.user?.role === 'admin' ? `<div class="rwb-sp-group" data-plugin-section="pending">
      <div class="rwb-sp-group-header">
        <h2 class="rwb-sp-group-title">待审的个人 MCP 实际快照${pendingList.length ? `<span class="rwb-sp-group-count">${pendingList.length}</span>` : ''}</h2>
      </div>
      <div class="rwb-sp-card">${pendingList.map(review => `<div class="rwb-sp-row rwb-sp-plugin-row rwb-sp-row-stacked"><div class="rwb-sp-row-top"><div class="rwb-sp-row-copy"><span class="rwb-sp-row-title">用户 ${e(review.owner)} · ${e(review.component)}</span></div><div class="rwb-sp-row-control">${button('approve-native', '批准这份固定快照', busy, `data-review="${e(review.id)}"`)}</div></div><details class="rwb-sp-plugin-inspect"><summary>查看个人 MCP 快照</summary><pre class="rwb-sp-plugin-pre">${e(JSON.stringify(review.snapshot, null, 2))}</pre></details></div>`).join('') || `<div class="rwb-sp-row rwb-sp-plugin-row"><div class="rwb-sp-plugin-empty-state is-borderless"><div class="rwb-sp-row-copy"><span class="rwb-sp-row-title">暂无待审快照</span><span class="rwb-sp-row-desc">用户探测组件后，由服务器生成锁定用户和安装的待审记录。</span></div></div></div>`}</div>
    </div>` : ''}
  </section>`;
}

export function createPluginWorkspace({ root, user = null, fetcher = globalThis.fetch.bind(globalThis), logger = () => {} } = {}) {
  const state = { user, scope: 'shared', items: [], runtimeItems: [], sessions: [], pending: [], selected: '', grants: new Set(), busy: false, error: '', message: '', mcpKey: '', mcpPreview: null, mcpSnapshot: null, mcpApprovals: [], approvalSessionId: '', sourcePrefix: '', file: null, pluginQuery: '' };
  let panel = null, loaded = false, epoch = 0;
  const sourcePrefix = () => user ? `/api/server/plugins/${state.scope}` : '/api/research/plugins';
  const selected = () => state.items.find(item => item.digest === state.selected);
  const mcpComponents = () => list((state.runtimeItems.find(item => item.digest === state.selected) || selected())?.components).filter(component => component.kind === 'mcp' && component.selection);
  const mcpKey = () => mcpComponents().find(component => component.key === state.mcpKey)?.key || mcpComponents()[0]?.key;
  function resetMCP() { state.mcpKey = ''; state.mcpPreview = null; state.mcpSnapshot = null; state.mcpApprovals = []; state.approvalSessionId = ''; state.mcpCredential = null; state.mcpCandidate = null; state.mcpEvaluationPreview = null; state.mcpEvaluationCutoff = ''; state.mcpBudget = null; }
  function paint({ patchOnly = false } = {}) {
    if (!panel?.isConnected || (typeof panel.hasAttribute === 'function' && (!panel.hasAttribute('data-plugin-workspace') || panel.hasAttribute('data-rwb-react-plugins')))) return;
    state.sourcePrefix = sourcePrefix();
    const nextHtml = renderPluginWorkspace(state);
    if (patchOnly && typeof globalThis.document?.createElement === 'function' && panel.querySelector?.('[data-plugin-section="inventory"]')) {
      const tpl = globalThis.document.createElement('template');
      tpl.innerHTML = nextHtml;
      const nextRoot = tpl.content.firstElementChild;
      const curRoot = panel.firstElementChild;
      if (nextRoot && curRoot) {
        curRoot.setAttribute('aria-busy', String(Boolean(state.busy)));
        for (const key of ['status', 'inventory', 'pending']) {
          const curEl = curRoot.querySelector(`[data-plugin-section="${key}"]`);
          const nextEl = nextRoot.querySelector(`[data-plugin-section="${key}"]`);
          if (curEl && nextEl && curEl.innerHTML !== nextEl.innerHTML) {
            curEl.innerHTML = nextEl.innerHTML;
          }
        }
        const curFilter = curRoot.querySelector('[data-plugin-section="filter"]');
        const nextFilter = nextRoot.querySelector('[data-plugin-section="filter"]');
        if (curFilter && nextFilter) {
          const curClear = curFilter.querySelector('[data-plugin-action="clear-filter"]');
          const nextClear = nextFilter.querySelector('[data-plugin-action="clear-filter"]');
          if (curClear && nextClear) curClear.hidden = nextClear.hidden;
          const curInput = curFilter.querySelector('[data-plugin-filter]');
          if (curInput) {
            curInput.disabled = Boolean(state.busy);
            if (curInput.value !== state.pluginQuery) curInput.value = state.pluginQuery;
          }
        } else if (!curFilter && nextFilter) {
          const inv = curRoot.querySelector('[data-plugin-section="inventory"]');
          inv?.parentNode?.insertBefore(nextFilter, inv);
        } else if (curFilter && !nextFilter) {
          curFilter.remove();
        }
        curRoot.querySelectorAll?.('[data-plugin-scope]').forEach(input => {
          input.checked = input.value === state.scope;
        });
        const curImport = curRoot.querySelector('[data-plugin-import]');
        const nextImport = nextRoot.querySelector('[data-plugin-import]');
        if (curImport && nextImport && !state.file && curImport.querySelector('.rwb-sp-file-chip')) {
          curImport.innerHTML = nextImport.innerHTML;
        }
        return;
      }
    }
    const prevInput = panel.querySelector?.('[data-plugin-filter]');
    const wasFilterFocused = Boolean(prevInput && globalThis.document?.activeElement === prevInput);
    const selStart = wasFilterFocused ? prevInput.selectionStart : null;
    const selEnd = wasFilterFocused ? prevInput.selectionEnd : null;
    panel.innerHTML = nextHtml;
    if (wasFilterFocused) {
      const nextInput = panel.querySelector?.('[data-plugin-filter]');
      if (nextInput) {
        nextInput.focus?.({ preventScroll: true });
        if (typeof selStart === 'number' && typeof selEnd === 'number' && typeof nextInput.setSelectionRange === 'function') {
          nextInput.setSelectionRange(selStart, selEnd);
        }
      }
    }
  }
  async function request(path, method = 'GET', body) {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), 180000);
    const form = body instanceof FormData;
    try {
      const response = await fetcher(path, { method, credentials: 'same-origin', cache: 'no-store', signal: abort.signal, headers: { ...(user ? { 'X-RWB-Page-User': user.id } : {}), ...(!form && body !== undefined ? { 'Content-Type': 'application/json' } : {}) }, ...(body !== undefined ? { body: form ? body : JSON.stringify(body) } : {}) });
      const value = await response.json();
      if (!response.ok) throw Object.assign(new Error(value?.error?.message || value?.reason || value?.error?.code || `请求未完成（${response.status}）`), { code: value?.error?.code || value?.status || 'plugin_request_failed' });
      return value;
    } catch (error) {
      logger('plugin_workspace_request_failed', { method, code: error.code || 'network_unknown' });
      if (error.code) throw error;
      throw new Error('请求结果尚未确认。请刷新状态核实；系统不会自动重试安装或授权。');
    } finally { clearTimeout(timer); }
  }
  async function load(preserveMessage = false) {
    const results = await Promise.allSettled([request(sourcePrefix()), request('/api/research/plugins'), request('/api/research/sessions'), user?.role === 'admin' ? request('/api/server/plugins/reviews/pending') : Promise.resolve({ items: [] })]);
    if (results[0].status === 'rejected') throw results[0].reason;
    state.items = list(results[0].value.items);
    state.runtimeItems = results[1].status === 'fulfilled' ? list(results[1].value.items) : [];
    state.sessions = results[2].status === 'fulfilled' ? list(results[2].value.items) : [];
    state.pending = results[3].status === 'fulfilled' ? list(results[3].value.items) : [];
    const problems = results.slice(1).filter(result => result.status === 'rejected');
    if (results[1].status === 'fulfilled' && Object.keys(results[1].value.deferred_updates || {}).length) state.message = '插件更新等待当前 MCP 安全停用与空闲激活；已有会话继续使用仍获批准的固定版本。';
    else if (problems.length) state.message = '部分 Host/会话/审批状态读取失败，未标为就绪。';
    else if (!preserveMessage) state.message = '';
    if (!state.items.some(item => item.digest === state.selected)) { state.selected = state.items[0]?.digest || ''; state.grants.clear(); resetMCP(); }
    if (state.approvalSessionId && !state.sessions.some(item => item.id === state.approvalSessionId)) { state.approvalSessionId = ''; state.mcpApprovals = []; }
    loaded = true;
  }
  async function operation(run, { smooth = false } = {}) {
    if (state.busy) return;
    const ticket = epoch;
    const isLoadOnly = run === load;
    state.busy = true; state.error = '';
    if (!isLoadOnly) state.message = '';
    let spinTimer = null;
    if (smooth) {
      spinTimer = setTimeout(() => {
        if (ticket === epoch && state.busy) {
          panel?.querySelector?.('[data-plugin-action="reload"]')?.classList?.add('is-spinning');
        }
      }, 220);
    } else {
      paint();
    }
    try { await run(); if (ticket === epoch && !isLoadOnly) await load(true); }
    catch (error) { if (ticket === epoch) state.error = error.message; }
    finally {
      if (spinTimer) clearTimeout(spinTimer);
      panel?.querySelector?.('[data-plugin-action="reload"]')?.classList?.remove('is-spinning');
      state.busy = false;
      if (ticket === epoch) paint({ patchOnly: smooth });
    }
  }
  const mcp = async (action, body = {}) => {
    const key = mcpKey();
    if (!key) throw new Error('此版本没有可映射的 MCP 组件。');
    const ticket = epoch, scope = state.scope, digest = state.selected;
    const prefix = user ? `/api/server/plugins/mcp/${digest}/${encodeURIComponent(key)}` : `/api/research/plugins/${digest}/mcp/${encodeURIComponent(key)}`;
    const value = await request(`${prefix}/${action}`, 'POST', body);
    if (ticket !== epoch || scope !== state.scope || digest !== state.selected || key !== mcpKey()) throw new Error('插件上下文已改变，请重新读取状态。');
    return value;
  };
  async function loadApprovals() {
    const session = state.approvalSessionId;
    if (!session || !state.sessions.some(item => item.id === session)) throw new Error('请先选择当前用户的研究会话。');
    const value = await mcp('approvals', {session_id: session});
    if (!Array.isArray(value.items)) throw new Error('待审状态响应不完整，请刷新核实。');
    if (state.approvalSessionId === session) state.mcpApprovals = list(value.items).filter(item => item.status === 'pending' && item.session_id === session);
  }
  root.addEventListener('change', event => {
    if (!panel?.contains(event.target)) return;
    event.stopImmediatePropagation();
    if (state.busy) return;
    if (event.target.matches('[data-plugin-import] input[type="file"]')) { state.file = event.target.files?.[0] || null; paint(); }
    if (event.target.matches('[data-plugin-grant]')) {
      const grant = selected()?.permissions[Number(event.target.dataset.pluginGrant)];
      if (grant) { if (event.target.checked) state.grants.add(grant); else state.grants.delete(grant); }
      paint();
    }
    if (event.target.matches('[data-plugin-evaluation-preview] input')) state.mcpEvaluationCutoff = event.target.value;
    if (event.target.matches('[data-plugin-mcp]')) { resetMCP(); state.mcpKey = event.target.value; paint(); }
    if (event.target.matches('[data-plugin-approval-session]')) { state.approvalSessionId = state.sessions.some(item => item.id === event.target.value) ? event.target.value : ''; state.mcpApprovals = []; paint(); }
    if (event.target.matches('[data-plugin-scope]')) { state.scope = event.target.value === 'personal' ? 'personal' : 'shared'; state.selected = ''; state.grants.clear(); resetMCP(); state.file = null; void operation(load, { smooth: true }); }
  });
  function syncFilteredSelection() {
    const q = String(state.pluginQuery || '').trim().toLocaleLowerCase();
    const items = list(state.items);
    if (!q) {
      if (!state.selected && items.length) {
        state.selected = items[0].digest;
        state.grants.clear();
        resetMCP();
      }
      return;
    }
    const tools = list(state.mcpSnapshot?.capabilities?.tools);
    const matchingTools = tools.filter(tool => [tool.name, tool.description].filter(Boolean).join(' ').toLocaleLowerCase().includes(q));
    const filteredItems = items.filter(row => {
      const hay = [row.name, row.version, row.digest, ...list(row.components).map(c => `${c.kind || ''} ${c.key || ''}`)]
        .filter(Boolean)
        .join(' ')
        .toLocaleLowerCase();
      if (hay.includes(q)) return true;
      return row.digest === state.selected && matchingTools.length > 0;
    });
    if (!filteredItems.some(row => row.digest === state.selected)) {
      const nextSelected = filteredItems[0]?.digest || '';
      if (nextSelected !== state.selected) {
        state.selected = nextSelected;
        state.grants.clear();
        resetMCP();
      }
    }
  }
  root.addEventListener('input', event => {
    if (!panel?.contains(event.target)) return;
    event.stopImmediatePropagation();
    if (event.target.matches?.('[data-plugin-filter]')) {
      state.pluginQuery = String(event.target.value || '');
      syncFilteredSelection();
      paint({ patchOnly: true });
    }
  });
  root.addEventListener('click', event => {
    if (panel?.contains(event.target)) event.stopImmediatePropagation();
    const target = event.target.closest('[data-plugin-action], [data-plugin-select]');
    if (!target || !panel?.contains(target) || state.busy) return;
    if (target.dataset.pluginSelect) { state.selected = target.dataset.pluginSelect; state.grants.clear(); resetMCP(); paint(); return; }
    const action = target.dataset.pluginAction;
    if (action === 'clear-filter') {
      state.pluginQuery = '';
      syncFilteredSelection();
      paint({ patchOnly: true });
      panel?.querySelector?.('[data-plugin-filter]')?.focus?.();
      return;
    }
    if (action === 'reload') { void operation(load); return; }
    if (action === 'select-grants') { state.grants = new Set(selected()?.permissions || []); paint(); return; }
    const risk = action === 'mcp-classify' ? panel.querySelector(`[data-plugin-risk="${CSS.escape(target.dataset.tool)}"]`)?.value : null;
    void operation(async () => {
      if (action === 'refresh-runtime') { const result = await request('/api/server/plugins/runtime/refresh', 'POST', {}); state.message = `当前实例：${result.status}`; return; }
      if (action === 'approve-native') { await request(`/api/server/plugins/reviews/${target.dataset.review}/approve`, 'POST', {}); state.message = '已批准该用户、安装与工具的固定快照。'; return; }
      if (action === 'review') { await request(`${sourcePrefix()}/${state.selected}/review`, 'POST', { permissions: [...state.grants].sort() }); state.message = '已记录此摘要的明确权限审核。'; return; }
      if (['enable', 'disable', 'uninstall'].includes(action)) { await request(`${sourcePrefix()}/${state.selected}${action === 'uninstall' ? '' : '/' + action}`, action === 'uninstall' ? 'DELETE' : 'POST', action === 'uninstall' ? undefined : {}); state.message = user ? '审批分发状态已保存；请空闲时应用到当前实例，查看 Host 实际就绪状态。' : 'Host 投影状态已更新；原生发现和会话授权单独显示。'; return; }
      if (['mcp-credential-status', 'mcp-credential-delete'].includes(action)) { const component = mcpComponents().find(item => item.key === mcpKey()); if (!component?.credential_support) throw new Error('此组件不支持个人静态凭据。'); state.mcpCredential = await mcp(action.slice(4), {resource: component.credential_support.resource, slot: component.credential_support.slot}); return; }
      if (action === 'mcp-evaluation-call') { if (!state.mcpBudget || !state.mcpEvaluationPreview?.entries.some(item => item.subject + ':' + item.query === target.dataset.entry)) throw new Error('请先检查并授权当前清单。'); const result = await mcp('evaluation-call', {session_id: state.mcpBudget.session_id, budget_id: state.mcpBudget.id, entry_id: target.dataset.entry}); state.message = `调用状态：${result.cost?.status || result.status}；已冻结为待核验线索 ${result.evidence?.dataset_id || ''}。`; return; }
      if (action === 'mcp-preview') { state.mcpPreview = await mcp('preview'); state.message = '预览不执行安装。确认固定计划后再提交。'; return; }
      if (action === 'mcp-status') { state.mcpSnapshot = await mcp('status'); return; }
      if (action === 'mcp-review') { await mcp('review', { expected: state.mcpSnapshot.fingerprint }); state.message = '已锁定实际字节、配置与 schema。'; return; }
      if (action === 'mcp-classify') { await mcp('classify', {tool_name: target.dataset.tool, risk_tier: risk, allow_unattended: false}); state.mcpSnapshot = await mcp('status'); return; }
      if (action === 'mcp-approvals') { await loadApprovals(); state.message = `待审调用：${state.mcpApprovals.length} 项`; return; }
      if (['mcp-call-approve', 'mcp-call-deny'].includes(action)) {
        const approval = state.mcpApprovals.find(item => item.id === target.dataset.approval && item.session_id === state.approvalSessionId && item.status === 'pending');
        if (!approval) throw new Error('待审调用已变化，请先刷新状态。');
        const approve = action === 'mcp-call-approve';
        await mcp('decide', {session_id: state.approvalSessionId, approval_id: approval.id, approve});
        state.mcpApprovals = [];
        logger('plugin_mcp_call_approval_decided', {decision: approve ? 'approved' : 'denied'});
        state.message = approve ? '已批准本次调用；执行结果由原会话继续显示。' : '已拒绝本次调用。';
        await loadApprovals(); return;
      }
      if (action?.startsWith('mcp-')) { const result = await mcp(action.slice(4)); state.message = result.admin_review_id ? `等待管理员审核：${result.admin_review_id}` : `MCP：${result.status || '操作已完成，请检查 Host 状态'}`; }
    });
  });
  root.addEventListener('submit', event => {
    if (!panel?.contains(event.target)) return;
    event.stopImmediatePropagation();
    const form = event.target;
    if (!form.matches('[data-plugin-import], [data-plugin-mcp-install], [data-plugin-authorize], [data-plugin-credential], [data-plugin-evaluation-preview], [data-plugin-evaluation-authorize]')) return;
    event.preventDefault();
    const data = new FormData(form);
    if (form.matches('[data-plugin-import]') && state.file) data.set('file', state.file);
    const token = state.mcpPreview?.confirmation_token;
    const environmentValues = form.matches('[data-plugin-mcp-install]') ? Object.fromEntries(list(state.mcpPreview?.plan?.environment_names).map(name => [name, String(data.get(name) || '')])) : null;
    const tool = state.mcpSnapshot?.capabilities?.tools?.find(item => item.name === form.dataset.tool);
    const session = data.get('session_id');
    let bearer = form.matches('[data-plugin-credential]') ? String(data.get('token') || '') : null;
    if (form.matches('[data-plugin-credential]')) data.delete('token');
    const cutoff = String(data.get('cutoff') || state.mcpEvaluationCutoff || '');
    const evaluationPreview = state.mcpEvaluationPreview;
    const confirmed = data.get('confirmed') === 'on';
    // Remove secret DOM values before any rerender/await; never persist them.
    form.querySelectorAll('input[type="password"]').forEach(input => { input.value = ''; });
    void operation(async () => {
      if (form.matches('[data-plugin-credential]')) { const component = mcpComponents().find(item => item.key === mcpKey()); if (!component?.credential_support || !bearer) throw new Error('请填写当前组件的新凭据。'); try { state.mcpCredential = await mcp('credential-save', {resource: component.credential_support.resource, slot: component.credential_support.slot, token: bearer}); } finally { bearer = null; } state.message = '个人凭据已保存；尚未启动查询。'; }
      else if (form.matches('[data-plugin-evaluation-preview]')) { state.mcpEvaluationCutoff = cutoff; state.mcpEvaluationPreview = await mcp('evaluation-preview', {cutoff}); state.mcpBudget = null; state.message = '仅生成固定清单，没有发起查询或授权费用。'; }
      else if (form.matches('[data-plugin-evaluation-authorize]')) { if (!evaluationPreview || !confirmed || !state.sessions.some(item => item.id === session)) throw new Error('请确认固定清单、费用上限及当前账户会话。'); const component = mcpComponents().find(item => item.key === mcpKey()); state.mcpBudget = await mcp('evaluation-authorize', {session_id: session, version: component.selection.server_version, entries: evaluationPreview.entries, catalog_sha256: evaluationPreview.catalog_sha256, max_credits: evaluationPreview.max_credits, confirmed: true}); state.message = '已记录固定清单授权，尚未执行收费调用。'; }
      else if (form.matches('[data-plugin-import]')) { const file = data.get('file'); if (!file?.size || file.size > 10 * 1024 * 1024) throw new Error('请选择不超过 10 MiB 的插件 ZIP。'); state.file = null; const value = await request(sourcePrefix() + '/preview', 'POST', data); state.selected = value.digest; state.grants.clear(); resetMCP(); state.message = '已安全预览，未执行任何包内脚本。'; }
      else if (form.matches('[data-plugin-mcp-install]')) { state.mcpPreview = null; await mcp('install', {confirmation_token: token, environment_values: environmentValues}); state.message = '原生安装已完成；探测和实际 schema 审核仍待执行。'; }
      else if (tool && session) { const component = list((state.runtimeItems.find(item => item.digest === state.selected) || selected())?.components).find(item => item.key === mcpKey() && item.kind === 'mcp'); await mcp('authorize', {session_id: session, version: component.selection.server_version, tool_name: tool.name, schema_sha256: tool.schema_sha256}); state.message = '已由原生 MCP 授予此会话的固定工具权限。'; }
    });
  });
  return { state, sync() { const candidate = root.querySelector('[data-plugin-workspace]:not([data-rwb-react-plugins])'); const next = candidate && !(typeof candidate.hasAttribute === 'function' && candidate.hasAttribute('data-rwb-react-plugins')) ? candidate : null; if (!next) { if (panel) { epoch++; state.mcpPreview = null; state.mcpSnapshot = null; } panel = null; return; } if (panel !== next) { panel = next; paint(); } if (!loaded && !state.busy) void operation(load); } };
}
