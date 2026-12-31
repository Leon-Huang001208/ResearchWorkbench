import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
} from 'react';
import {
  asArray,
  filterPluginItems,
  isLocalMcpBlocked,
  requestPluginJson,
  resolveUserId,
  sourcePrefixForScope,
} from './helpers';
import {
  EMPTY_MCP_STATE,
  MAX_ZIP_BYTES,
  type McpScopedState,
  type PluginComponent,
  type PluginItem,
  type PluginMcpTool,
  type PluginPendingReview,
  type PluginScope,
  type PluginSessionItem,
  type PluginsSettingsTabProps,
  type PluginWorkspaceContext,
} from './types';
import { usePluginMcpActions } from './usePluginMcpActions';

export function usePluginsWorkspace({
  currentAccount = null,
  fetcher,
  logger,
}: PluginsSettingsTabProps) {
  const isServerMode = Boolean(currentAccount);
  const userId = resolveUserId(currentAccount);
  const isAdmin = !currentAccount || currentAccount.role === 'admin';

  const [scope, setScope] = useState<PluginScope>('shared');
  const [items, setItems] = useState<PluginItem[]>([]);
  const [runtimeItems, setRuntimeItems] = useState<PluginItem[]>([]);
  const [sessions, setSessions] = useState<PluginSessionItem[]>([]);
  const [pending, setPending] = useState<PluginPendingReview[]>([]);
  const [selectedDigest, setSelectedDigest] = useState('');
  const [grants, setGrants] = useState<Set<string>>(() => new Set());
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [pluginQuery, setPluginQuery] = useState('');

  const [mcpState, setMcpState] = useState<McpScopedState>(EMPTY_MCP_STATE);
  const [riskDrafts, setRiskDrafts] = useState<Record<string, string>>({});
  const [toolSessionDrafts, setToolSessionDrafts] = useState<Record<string, string>>({});
  const [evalSessionId, setEvalSessionId] = useState<string | null>(null);
  const [evalConfirmed, setEvalConfirmed] = useState(false);
  const [uninstallConfirmOpen, setUninstallConfirmOpen] = useState(false);

  const [hasLoadedOnce, setHasLoadedOnce] = useState(false);
  const [busy, setBusy] = useState(false);
  const [mutating, setMutating] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const filterInputRef = useRef<HTMLInputElement | null>(null);

  // Refs for race-free stale-response cancellation & synchronous context reads
  const unmountedRef = useRef(false);
  const epochRef = useRef(0);
  const loadTicketRef = useRef(0);
  const busyRef = useRef(false);
  const activeAbortRef = useRef<AbortController | null>(null);

  const contextRef = useRef<PluginWorkspaceContext>({
    scope,
    selectedDigest,
    mcpKey: mcpState.mcpKey,
    approvalSessionId: mcpState.approvalSessionId,
    items,
    runtimeItems,
    sessions,
    mcpApprovals: mcpState.mcpApprovals,
  });
  contextRef.current = {
    scope,
    selectedDigest,
    mcpKey: mcpState.mcpKey,
    approvalSessionId: mcpState.approvalSessionId,
    items,
    runtimeItems,
    sessions,
    mcpApprovals: mcpState.mcpApprovals,
  };

  const logEvent = useCallback(
    (eventName: string, payload?: Record<string, unknown>) => {
      if (logger) {
        logger(eventName, payload);
      }
    },
    [logger],
  );

  const sourcePrefixFor = useCallback(
    (targetScope: PluginScope) => sourcePrefixForScope(isServerMode, targetScope),
    [isServerMode],
  );

  const resetMcpContext = useCallback(() => {
    setMcpState(EMPTY_MCP_STATE);
    setRiskDrafts({});
    setToolSessionDrafts({});
    setEvalSessionId(null);
    setEvalConfirmed(false);
    setUninstallConfirmOpen(false);
  }, []);

  const requestJson = useCallback(
    (path: string, method = 'GET', body?: unknown, externalSignal?: AbortSignal) =>
      requestPluginJson({
        fetcher,
        isServerMode,
        userId,
        logEvent,
        path,
        method,
        body,
        externalSignal,
      }),
    [fetcher, isServerMode, logEvent, userId],
  );

  const loadWorkspaceData = useCallback(
    async ({
      preserveMessage = false,
      scopeOverride,
      expectedEpoch,
      signal,
    }: {
      preserveMessage?: boolean;
      scopeOverride?: PluginScope;
      expectedEpoch?: number;
      signal?: AbortSignal;
    } = {}) => {
      const targetScope = scopeOverride ?? contextRef.current.scope;
      const ticket = ++loadTicketRef.current;
      const startEpoch = expectedEpoch ?? epochRef.current;

      const results = await Promise.allSettled([
        requestJson(sourcePrefixFor(targetScope), 'GET', undefined, signal),
        requestJson('/api/research/plugins', 'GET', undefined, signal),
        requestJson('/api/research/sessions', 'GET', undefined, signal),
        isServerMode && isAdmin
          ? requestJson('/api/server/plugins/reviews/pending', 'GET', undefined, signal)
          : Promise.resolve({ items: [] }),
      ]);

      // Discard stale responses if unmounted, superseded by newer load, or scope/epoch changed
      if (
        unmountedRef.current ||
        ticket !== loadTicketRef.current ||
        startEpoch !== epochRef.current ||
        targetScope !== contextRef.current.scope
      ) {
        return;
      }

      if (results[0].status === 'rejected') {
        throw results[0].reason;
      }

      const nextItems = asArray<PluginItem>(results[0].value.items);
      const nextRuntimeItems =
        results[1].status === 'fulfilled' ? asArray<PluginItem>(results[1].value.items) : [];
      const nextSessions =
        results[2].status === 'fulfilled'
          ? asArray<PluginSessionItem>(results[2].value.items)
          : [];
      const nextPending =
        results[3].status === 'fulfilled'
          ? asArray<PluginPendingReview>(results[3].value.items)
          : [];

      const problems = results.slice(1).filter((result) => result.status === 'rejected');
      const deferredUpdates =
        results[1].status === 'fulfilled' &&
        results[1].value.deferred_updates &&
        typeof results[1].value.deferred_updates === 'object'
          ? Object.keys(results[1].value.deferred_updates as Record<string, unknown>)
          : [];

      setItems(nextItems);
      setRuntimeItems(nextRuntimeItems);
      setSessions(nextSessions);
      setPending(nextPending);

      if (deferredUpdates.length > 0) {
        setMessage(
          '插件更新等待当前 MCP 安全停用与空闲激活；已有会话继续使用仍获批准的固定版本。',
        );
      } else if (problems.length > 0) {
        setMessage('部分 Host/会话/审批状态读取失败，未标为就绪。');
      } else if (!preserveMessage) {
        setMessage('');
      }

      const curSelected = contextRef.current.selectedDigest;
      if (!nextItems.some((row) => row.digest === curSelected)) {
        const fallbackDigest = nextItems[0]?.digest || '';
        setSelectedDigest(fallbackDigest);
        contextRef.current.selectedDigest = fallbackDigest;
        setGrants(new Set());
        resetMcpContext();
      }

      const curApprovalSession = contextRef.current.approvalSessionId;
      if (curApprovalSession && !nextSessions.some((s) => s.id === curApprovalSession)) {
        setMcpState((prev) => ({ ...prev, approvalSessionId: '', mcpApprovals: [] }));
      }

      setHasLoadedOnce(true);
    },
    [isAdmin, isServerMode, requestJson, resetMcpContext, sourcePrefixFor],
  );

  const runOperation = useCallback(
    async (
      task: () => Promise<void>,
      {
        reloadAfter = true,
        clearMessage = true,
        allowConcurrentAbort = false,
        readOnly = false,
      }: {
        reloadAfter?: boolean;
        clearMessage?: boolean;
        allowConcurrentAbort?: boolean;
        readOnly?: boolean;
      } = {},
    ) => {
      if (busyRef.current && !allowConcurrentAbort) return;
      if (allowConcurrentAbort) {
        activeAbortRef.current?.abort();
      }
      const controller = typeof AbortController === 'function' ? new AbortController() : null;
      activeAbortRef.current = controller;
      const opEpoch = epochRef.current;

      busyRef.current = true;
      setBusy(true);
      if (!readOnly) setMutating(true);
      setError('');
      if (clearMessage) setMessage('');

      try {
        await task();
        if (!unmountedRef.current && opEpoch === epochRef.current && reloadAfter) {
          await loadWorkspaceData({
            preserveMessage: true,
            expectedEpoch: opEpoch,
            signal: controller?.signal,
          });
        }
      } catch (err) {
        if (!unmountedRef.current && opEpoch === epochRef.current) {
          setError(err instanceof Error ? err.message : '操作未完成，请刷新核实。');
        }
      } finally {
        if (activeAbortRef.current === controller) {
          activeAbortRef.current = null;
        }
        if (!unmountedRef.current && opEpoch === epochRef.current) {
          busyRef.current = false;
          setBusy(false);
          setMutating(false);
        }
      }
    },
    [loadWorkspaceData],
  );

  // Initial load & cleanup on unmount
  useEffect(() => {
    unmountedRef.current = false;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    activeAbortRef.current = controller;
    const initEpoch = ++epochRef.current;

    busyRef.current = true;
    setBusy(true);
    setError('');

    void (async () => {
      try {
        await loadWorkspaceData({
          preserveMessage: false,
          expectedEpoch: initEpoch,
          signal: controller?.signal,
        });
      } catch (err) {
        if (!unmountedRef.current && initEpoch === epochRef.current) {
          setError(err instanceof Error ? err.message : '读取插件状态失败，请刷新重试。');
        }
      } finally {
        if (activeAbortRef.current === controller) activeAbortRef.current = null;
        if (!unmountedRef.current && initEpoch === epochRef.current) {
          busyRef.current = false;
          setBusy(false);
        }
      }
    })();

    return () => {
      unmountedRef.current = true;
      epochRef.current += 1;
      activeAbortRef.current?.abort();
      activeAbortRef.current = null;
    };
  }, [loadWorkspaceData]);

  // Derived filtered inventory & tools
  const tools = useMemo(
    () => asArray<PluginMcpTool>(mcpState.mcpSnapshot?.capabilities?.tools),
    [mcpState.mcpSnapshot],
  );

  const { query, filteredTools, filteredItems } = useMemo(
    () => filterPluginItems(items, selectedDigest, tools, pluginQuery),
    [items, selectedDigest, tools, pluginQuery],
  );

  const displayedItem = useMemo(() => {
    const exact = filteredItems.find((row) => row.digest === selectedDigest);
    if (exact) return exact;
    return query ? filteredItems[0] : items.find((row) => row.digest === selectedDigest);
  }, [filteredItems, items, query, selectedDigest]);

  const isSelectedActive = Boolean(displayedItem && displayedItem.digest === selectedDigest);
  const activeGrants = isSelectedActive ? grants : new Set<string>();
  const scopedMcp = isSelectedActive ? mcpState : EMPTY_MCP_STATE;
  const activeFilteredTools = isSelectedActive ? filteredTools : [];
  const activeTools = isSelectedActive ? tools : [];

  const runtimeItem = useMemo(
    () => runtimeItems.find((row) => row.digest === displayedItem?.digest),
    [runtimeItems, displayedItem?.digest],
  );
  const projected = runtimeItem || displayedItem;
  const itemPermissions = asArray<string>(displayedItem?.permissions);
  const allGranted = itemPermissions.every((grant) => activeGrants.has(grant));

  const mcpComponents = useMemo(
    () =>
      asArray<PluginComponent>(projected?.components).filter(
        (component) => component.kind === 'mcp' && component.selection,
      ),
    [projected],
  );
  const selectedMCP =
    mcpComponents.find((c) => c.key === scopedMcp.mcpKey) || mcpComponents[0] || null;
  const localMCPBlocked = isLocalMcpBlocked(selectedMCP);
  const showFilter = items.length + tools.length > 3 || query !== '';
  const hasOtherEnabledVersion = Boolean(
    displayedItem &&
      items.some(
        (row) =>
          row.name === displayedItem.name && row.enabled && row.digest !== displayedItem.digest,
      ),
  );
  const currentSourcePrefix = sourcePrefixFor(scope);

  const sessionOptions = useMemo<ReadonlyArray<readonly [string, string]>>(
    () => [
      ['', '选择当前用户的研究会话'],
      ...sessions.map((s): readonly [string, string] => [s.id, s.title || s.id]),
    ],
    [sessions],
  );

  const mcpComponentOptions = useMemo<ReadonlyArray<readonly [string, string]>>(
    () => mcpComponents.map((c): readonly [string, string] => [c.key, c.key]),
    [mcpComponents],
  );

  // Sync filtered selection immediately when filter changes so actions always hit the displayed plugin
  const applyQueryChange = useCallback(
    (nextRaw: string) => {
      setPluginQuery(nextRaw);
      const q = String(nextRaw || '').trim().toLocaleLowerCase();
      if (!q) {
        if (!contextRef.current.selectedDigest && items.length > 0) {
          const nextDigest = items[0].digest;
          epochRef.current += 1;
          setSelectedDigest(nextDigest);
          contextRef.current.selectedDigest = nextDigest;
          setGrants(new Set());
          resetMcpContext();
        }
        return;
      }
      const { filteredItems: nextFiltered } = filterPluginItems(
        items,
        contextRef.current.selectedDigest,
        tools,
        nextRaw,
      );
      if (!nextFiltered.some((row) => row.digest === contextRef.current.selectedDigest)) {
        const nextSelected = nextFiltered[0]?.digest || '';
        if (nextSelected !== contextRef.current.selectedDigest) {
          epochRef.current += 1;
          setSelectedDigest(nextSelected);
          contextRef.current.selectedDigest = nextSelected;
          setGrants(new Set());
          resetMcpContext();
        }
      }
    },
    [items, resetMcpContext, tools],
  );

  const handleReload = useCallback(() => {
    void runOperation(
      async () => {
        await loadWorkspaceData({
          preserveMessage: false,
          expectedEpoch: epochRef.current,
          signal: activeAbortRef.current?.signal,
        });
      },
      { reloadAfter: false, clearMessage: false, readOnly: true },
    );
  }, [loadWorkspaceData, runOperation]);

  const handleScopeChange = useCallback(
    (nextValue: string) => {
      const nextScope: PluginScope = nextValue === 'personal' ? 'personal' : 'shared';
      if (mutating) return;
      if (nextScope === contextRef.current.scope && busyRef.current) return;
      epochRef.current += 1;
      const targetEpoch = epochRef.current;
      contextRef.current.scope = nextScope;
      contextRef.current.selectedDigest = '';
      setScope(nextScope);
      setSelectedDigest('');
      setGrants(new Set());
      setSelectedFile(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
      resetMcpContext();

      void runOperation(
        async () => {
          await loadWorkspaceData({
            preserveMessage: false,
            scopeOverride: nextScope,
            expectedEpoch: targetEpoch,
            signal: activeAbortRef.current?.signal,
          });
        },
        { reloadAfter: false, clearMessage: false, allowConcurrentAbort: true, readOnly: true },
      );
    },
    [loadWorkspaceData, mutating, resetMcpContext, runOperation],
  );

  const handleSelectPlugin = useCallback(
    (digest: string) => {
      if (busyRef.current || digest === contextRef.current.selectedDigest) return;
      epochRef.current += 1;
      contextRef.current.selectedDigest = digest;
      setSelectedDigest(digest);
      setGrants(new Set());
      resetMcpContext();
      setError('');
    },
    [resetMcpContext],
  );

  const handleClearFilter = useCallback(() => {
    applyQueryChange('');
    filterInputRef.current?.focus?.();
  }, [applyQueryChange]);

  const handleFileChange = useCallback((event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0] || null;
    setSelectedFile(file);
  }, []);

  const handleImportSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (busyRef.current) return;
      const file = selectedFile || fileInputRef.current?.files?.[0] || null;
      const formData = new FormData();
      if (file) formData.set('file', file);

      void runOperation(async () => {
        if (!file || !file.size || file.size > MAX_ZIP_BYTES) {
          throw new Error('请选择不超过 10 MiB 的插件 ZIP。');
        }
        setSelectedFile(null);
        if (fileInputRef.current) fileInputRef.current.value = '';
        const value = await requestJson(
          `${sourcePrefixFor(contextRef.current.scope)}/preview`,
          'POST',
          formData,
        );
        const newDigest = typeof value.digest === 'string' ? value.digest : '';
        // Bump epoch only after preview resolves, then update context before post-op load
        contextRef.current.selectedDigest = newDigest;
        setSelectedDigest(newDigest);
        setGrants(new Set());
        resetMcpContext();
        setMessage('已安全预览，未执行任何包内脚本。');
      });
    },
    [requestJson, resetMcpContext, runOperation, selectedFile, sourcePrefixFor],
  );

  const handleRefreshRuntime = useCallback(() => {
    void runOperation(async () => {
      const result = await requestJson('/api/server/plugins/runtime/refresh', 'POST', {});
      setMessage(`当前实例：${String(result.status ?? '')}`);
    });
  }, [requestJson, runOperation]);

  const handleToggleGrant = useCallback((grant: string, checked: boolean) => {
    setGrants((prev) => {
      const next = new Set(prev);
      if (checked) next.add(grant);
      else next.delete(grant);
      return next;
    });
  }, []);

  const handleSelectAllGrants = useCallback(() => {
    setGrants(new Set(itemPermissions));
  }, [itemPermissions]);

  const handleReview = useCallback(() => {
    const digest = contextRef.current.selectedDigest;
    const sortedPermissions = [...grants].sort();
    void runOperation(async () => {
      await requestJson(`${sourcePrefixFor(contextRef.current.scope)}/${digest}/review`, 'POST', {
        permissions: sortedPermissions,
      });
      setMessage('已记录此摘要的明确权限审核。');
    });
  }, [grants, requestJson, runOperation, sourcePrefixFor]);

  const handleLifecycleAction = useCallback(
    (action: 'enable' | 'disable' | 'uninstall') => {
      const digest = contextRef.current.selectedDigest;
      void runOperation(async () => {
        const method = action === 'uninstall' ? 'DELETE' : 'POST';
        const suffix = action === 'uninstall' ? '' : `/${action}`;
        await requestJson(
          `${sourcePrefixFor(contextRef.current.scope)}/${digest}${suffix}`,
          method,
          action === 'uninstall' ? undefined : {},
        );
        setMessage(
          isServerMode
            ? '审批分发状态已保存；请空闲时应用到当前实例，查看 Host 实际就绪状态。'
            : 'Host 投影状态已更新；原生发现和会话授权单独显示。',
        );
      });
    },
    [isServerMode, requestJson, runOperation, sourcePrefixFor],
  );

  const handleConfirmUninstall = useCallback(() => {
    setUninstallConfirmOpen(false);
    handleLifecycleAction('uninstall');
  }, [handleLifecycleAction]);

  const handleApproveNativeReview = useCallback(
    (reviewId: string) => {
      void runOperation(async () => {
        await requestJson(`/api/server/plugins/reviews/${reviewId}/approve`, 'POST', {});
        setMessage('已批准该用户、安装与工具的固定快照。');
      });
    },
    [requestJson, runOperation],
  );

  const mcpActions = usePluginMcpActions({
    isServerMode,
    selectedMCP,
    scopedMcp,
    riskDrafts,
    setRiskDrafts,
    toolSessionDrafts,
    setToolSessionDrafts,
    evalSessionId,
    setEvalSessionId,
    evalConfirmed,
    setEvalConfirmed,
    setMcpState,
    setMessage,
    unmountedRef,
    epochRef,
    busyRef,
    contextRef,
    requestJson,
    runOperation,
    logEvent,
  });

  return {
    isServerMode,
    isAdmin,
    scope,
    items,
    pending,
    selectedFile,
    pluginQuery,
    riskDrafts,
    setRiskDrafts,
    toolSessionDrafts,
    setToolSessionDrafts,
    evalSessionId,
    setEvalSessionId,
    evalConfirmed,
    setEvalConfirmed,
    uninstallConfirmOpen,
    setUninstallConfirmOpen,
    hasLoadedOnce,
    busy,
    mutating,
    message,
    setMessage,
    error,
    setError,
    fileInputRef,
    filterInputRef,
    query,
    filteredItems,
    displayedItem,
    activeGrants,
    scopedMcp,
    activeFilteredTools,
    activeTools,
    runtimeItem,
    projected,
    itemPermissions,
    allGranted,
    mcpComponents,
    selectedMCP,
    localMCPBlocked,
    showFilter,
    hasOtherEnabledVersion,
    currentSourcePrefix,
    sessionOptions,
    mcpComponentOptions,
    setMcpState,
    applyQueryChange,
    handleReload,
    handleScopeChange,
    handleSelectPlugin,
    handleClearFilter,
    handleFileChange,
    handleImportSubmit,
    handleRefreshRuntime,
    handleToggleGrant,
    handleSelectAllGrants,
    handleReview,
    handleLifecycleAction,
    handleConfirmUninstall,
    handleApproveNativeReview,
    ...mcpActions,
  };
}
