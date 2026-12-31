import { useCallback, useMemo, type FormEvent } from 'react';
import {
  asArray,
  readAndClearSecretFields,
  resolveCurrentMcpKey,
} from './helpers';
import {
  EMPTY_MCP_STATE,
  type PluginMcpActionsInput,
  type PluginMcpApproval,
  type PluginMcpBudget,
  type PluginMcpCredentialStatus,
  type PluginMcpEvaluationEntry,
  type PluginMcpEvaluationPreview,
  type PluginMcpPreview,
  type PluginMcpSnapshot,
  type PluginMcpTool,
} from './types';

export function usePluginMcpActions({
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
}: PluginMcpActionsInput) {
  // MCP API helper with strict stale-context cancellation
  const mcpCall = useCallback(
    async (action: string, body: Record<string, unknown> = {}) => {
      const snap = contextRef.current;
      const digest = snap.selectedDigest;
      const key = resolveCurrentMcpKey(digest, snap.mcpKey, snap.items, snap.runtimeItems);
      if (!key) {
        throw new Error('此版本没有可映射的 MCP 组件。');
      }
      const ticket = epochRef.current;
      const startScope = snap.scope;
      const prefix = isServerMode
        ? `/api/server/plugins/mcp/${digest}/${encodeURIComponent(key)}`
        : `/api/research/plugins/${digest}/mcp/${encodeURIComponent(key)}`;
      const value = await requestJson(`${prefix}/${action}`, 'POST', body);
      const after = contextRef.current;
      const afterKey = resolveCurrentMcpKey(
        after.selectedDigest,
        after.mcpKey,
        after.items,
        after.runtimeItems,
      );
      if (
        unmountedRef.current ||
        ticket !== epochRef.current ||
        startScope !== after.scope ||
        digest !== after.selectedDigest ||
        key !== afterKey
      ) {
        throw new Error('插件上下文已改变，请重新读取状态。');
      }
      return value;
    },
    [contextRef, epochRef, isServerMode, requestJson, unmountedRef],
  );

  const handleMcpComponentChange = useCallback(
    (nextKey: string) => {
      if (busyRef.current) return;
      epochRef.current += 1;
      contextRef.current.mcpKey = nextKey;
      setMcpState({ ...EMPTY_MCP_STATE, mcpKey: nextKey });
      setRiskDrafts({});
      setToolSessionDrafts({});
      setEvalSessionId(null);
      setEvalConfirmed(false);
    },
    [
      busyRef,
      contextRef,
      epochRef,
      setEvalConfirmed,
      setEvalSessionId,
      setMcpState,
      setRiskDrafts,
      setToolSessionDrafts,
    ],
  );

  const handleMcpSimpleAction = useCallback(
    (action: 'preview' | 'probe' | 'status' | 'enable' | 'disable' | 'review') => {
      void runOperation(async () => {
        if (action === 'preview') {
          const preview = (await mcpCall('preview')) as unknown as PluginMcpPreview;
          setMcpState((prev) => ({ ...prev, mcpPreview: preview }));
          setMessage('预览不执行安装。确认固定计划后再提交。');
          return;
        }
        if (action === 'status') {
          const snapshot = (await mcpCall('status')) as unknown as PluginMcpSnapshot;
          setMcpState((prev) => ({ ...prev, mcpSnapshot: snapshot }));
          return;
        }
        if (action === 'review') {
          await mcpCall('review', { expected: scopedMcp.mcpSnapshot?.fingerprint });
          setMessage('已锁定实际字节、配置与 schema。');
          return;
        }
        const result = await mcpCall(action);
        setMessage(
          result.admin_review_id
            ? `等待管理员审核：${String(result.admin_review_id)}`
            : `MCP：${String(result.status || '操作已完成，请检查 Host 状态')}`,
        );
      });
    },
    [mcpCall, runOperation, scopedMcp.mcpSnapshot, setMcpState, setMessage],
  );

  const handleMcpInstallSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (busyRef.current) return;
      const preview = scopedMcp.mcpPreview;
      const envNames = asArray<string>(preview?.plan?.environment_names);
      const token = preview?.confirmation_token;
      // Read and clear secret DOM inputs synchronously before any await
      const environmentValues = readAndClearSecretFields(event.currentTarget, envNames);

      void runOperation(async () => {
        setMcpState((prev) => ({ ...prev, mcpPreview: null }));
        await mcpCall('install', {
          confirmation_token: token,
          environment_values: environmentValues,
        });
        setMessage('原生安装已完成；探测和实际 schema 审核仍待执行。');
      });
    },
    [busyRef, mcpCall, runOperation, scopedMcp.mcpPreview, setMcpState, setMessage],
  );

  const handleMcpClassify = useCallback(
    (toolName: string, fallbackTier?: string) => {
      const risk = riskDrafts[toolName] ?? fallbackTier ?? 'read_only';
      void runOperation(async () => {
        await mcpCall('classify', {
          tool_name: toolName,
          risk_tier: risk,
          allow_unattended: false,
        });
        const snapshot = (await mcpCall('status')) as unknown as PluginMcpSnapshot;
        setMcpState((prev) => ({ ...prev, mcpSnapshot: snapshot }));
      });
    },
    [mcpCall, riskDrafts, runOperation, setMcpState],
  );

  const handleAuthorizeToolSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>, tool: PluginMcpTool) => {
      event.preventDefault();
      if (busyRef.current) return;
      const sessionId = toolSessionDrafts[tool.name] || '';
      if (!sessionId || !tool.schema_sha256 || !selectedMCP?.selection) return;
      const serverVersion = selectedMCP.selection.server_version;

      void runOperation(async () => {
        await mcpCall('authorize', {
          session_id: sessionId,
          version: serverVersion,
          tool_name: tool.name,
          schema_sha256: tool.schema_sha256,
        });
        setMessage('已由原生 MCP 授予此会话的固定工具权限。');
      });
    },
    [busyRef, mcpCall, runOperation, selectedMCP, setMessage, toolSessionDrafts],
  );

  const loadApprovalsInternal = useCallback(async () => {
    const session = contextRef.current.approvalSessionId;
    if (!session || !contextRef.current.sessions.some((s) => s.id === session)) {
      throw new Error('请先选择当前用户的研究会话。');
    }
    const value = await mcpCall('approvals', { session_id: session });
    if (!Array.isArray(value.items)) {
      throw new Error('待审状态响应不完整，请刷新核实。');
    }
    const nextPending = asArray<PluginMcpApproval>(value.items).filter(
      (item) => item.status === 'pending' && item.session_id === session,
    );
    if (contextRef.current.approvalSessionId === session) {
      setMcpState((prev) => ({ ...prev, mcpApprovals: nextPending }));
      contextRef.current.mcpApprovals = nextPending;
    }
    return nextPending;
  }, [contextRef, mcpCall, setMcpState]);

  const handleApprovalSessionChange = useCallback(
    (nextSessionId: string) => {
      if (busyRef.current) return;
      const valid = contextRef.current.sessions.some((s) => s.id === nextSessionId)
        ? nextSessionId
        : '';
      contextRef.current.approvalSessionId = valid;
      contextRef.current.mcpApprovals = [];
      setMcpState((prev) => ({ ...prev, approvalSessionId: valid, mcpApprovals: [] }));
    },
    [busyRef, contextRef, setMcpState],
  );

  const handleRefreshApprovals = useCallback(() => {
    void runOperation(async () => {
      const pendingApprovals = await loadApprovalsInternal();
      setMessage(`待审调用：${pendingApprovals.length} 项`);
    });
  }, [loadApprovalsInternal, runOperation, setMessage]);

  const handleDecideApproval = useCallback(
    (approvalId: string, approve: boolean) => {
      void runOperation(async () => {
        const curSession = contextRef.current.approvalSessionId;
        const match = contextRef.current.mcpApprovals.find(
          (item) =>
            item.id === approvalId &&
            item.session_id === curSession &&
            item.status === 'pending',
        );
        if (!match) {
          throw new Error('待审调用已变化，请先刷新状态。');
        }
        await mcpCall('decide', {
          session_id: curSession,
          approval_id: match.id,
          approve,
        });
        setMcpState((prev) => ({ ...prev, mcpApprovals: [] }));
        contextRef.current.mcpApprovals = [];
        logEvent('plugin_mcp_call_approval_decided', {
          decision: approve ? 'approved' : 'denied',
        });
        setMessage(
          approve ? '已批准本次调用；执行结果由原会话继续显示。' : '已拒绝本次调用。',
        );
        await loadApprovalsInternal();
      });
    },
    [contextRef, loadApprovalsInternal, logEvent, mcpCall, runOperation, setMcpState, setMessage],
  );

  // Personal MCP credential & fixed evaluation handlers
  const handleCredentialAction = useCallback(
    (action: 'credential-status' | 'credential-delete') => {
      const supportInfo = selectedMCP?.credential_support;
      void runOperation(async () => {
        if (!supportInfo) {
          throw new Error('此组件不支持个人静态凭据。');
        }
        const result = (await mcpCall(action, {
          resource: supportInfo.resource,
          slot: supportInfo.slot,
        })) as unknown as PluginMcpCredentialStatus;
        setMcpState((prev) => ({ ...prev, mcpCredential: result }));
      });
    },
    [mcpCall, runOperation, selectedMCP, setMcpState],
  );

  const handleCredentialSaveSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (busyRef.current) return;
      const supportInfo = selectedMCP?.credential_support;
      // Read and synchronously wipe password DOM field before awaiting
      const values = readAndClearSecretFields(event.currentTarget, ['token']);
      let bearer: string | null = values.token || '';

      void runOperation(async () => {
        if (!supportInfo || !bearer) {
          bearer = null;
          throw new Error('请填写当前组件的新凭据。');
        }
        try {
          const result = (await mcpCall('credential-save', {
            resource: supportInfo.resource,
            slot: supportInfo.slot,
            token: bearer,
          })) as unknown as PluginMcpCredentialStatus;
          setMcpState((prev) => ({ ...prev, mcpCredential: result }));
        } finally {
          bearer = null;
        }
        setMessage('个人凭据已保存；尚未启动查询。');
      });
    },
    [busyRef, mcpCall, runOperation, selectedMCP, setMcpState, setMessage],
  );

  const handleEvaluationPreviewSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (busyRef.current) return;
      const cutoff = scopedMcp.mcpEvaluationCutoff;
      void runOperation(async () => {
        const preview = (await mcpCall('evaluation-preview', {
          cutoff,
        })) as unknown as PluginMcpEvaluationPreview;
        setMcpState((prev) => ({
          ...prev,
          mcpEvaluationPreview: preview,
          mcpBudget: null,
        }));
        setEvalConfirmed(false);
        setMessage('仅生成固定清单，没有发起查询或授权费用。');
      });
    },
    [
      busyRef,
      mcpCall,
      runOperation,
      scopedMcp.mcpEvaluationCutoff,
      setEvalConfirmed,
      setMcpState,
      setMessage,
    ],
  );

  const handleEvaluationAuthorizeSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (busyRef.current) return;
      const preview = scopedMcp.mcpEvaluationPreview;
      const targetSession = evalSessionId !== null ? evalSessionId : scopedMcp.approvalSessionId;
      const confirmed = evalConfirmed;
      const serverVersion = selectedMCP?.selection?.server_version;

      void runOperation(async () => {
        if (
          !preview ||
          !confirmed ||
          !contextRef.current.sessions.some((s) => s.id === targetSession)
        ) {
          throw new Error('请确认固定清单、费用上限及当前账户会话。');
        }
        const budget = (await mcpCall('evaluation-authorize', {
          session_id: targetSession,
          version: serverVersion,
          entries: preview.entries,
          catalog_sha256: preview.catalog_sha256,
          max_credits: preview.max_credits,
          confirmed: true,
        })) as unknown as PluginMcpBudget;
        setMcpState((prev) => ({ ...prev, mcpBudget: budget }));
        setMessage('已记录固定清单授权，尚未执行收费调用。');
      });
    },
    [
      busyRef,
      contextRef,
      evalConfirmed,
      evalSessionId,
      mcpCall,
      runOperation,
      scopedMcp,
      selectedMCP,
      setMcpState,
      setMessage,
    ],
  );

  const handleEvaluationCall = useCallback(
    (entryId: string) => {
      const budget = scopedMcp.mcpBudget;
      const preview = scopedMcp.mcpEvaluationPreview;
      void runOperation(async () => {
        if (
          !budget ||
          !asArray<PluginMcpEvaluationEntry>(preview?.entries).some(
            (entry) => `${entry.subject}:${entry.query}` === entryId,
          )
        ) {
          throw new Error('请先检查并授权当前清单。');
        }
        const result = (await mcpCall('evaluation-call', {
          session_id: budget.session_id,
          budget_id: budget.id,
          entry_id: entryId,
        })) as {
          cost?: { status?: string };
          status?: string;
          evidence?: { dataset_id?: string };
        };
        setMessage(
          `调用状态：${result.cost?.status || result.status || ''}；已冻结为待核验线索 ${result.evidence?.dataset_id || ''}。`,
        );
      });
    },
    [mcpCall, runOperation, scopedMcp.mcpBudget, scopedMcp.mcpEvaluationPreview, setMessage],
  );

  const pendingSessionApprovals = useMemo(
    () =>
      scopedMcp.mcpApprovals.filter(
        (item) =>
          item.status === 'pending' && item.session_id === scopedMcp.approvalSessionId,
      ),
    [scopedMcp.approvalSessionId, scopedMcp.mcpApprovals],
  );

  return {
    handleMcpComponentChange,
    handleMcpSimpleAction,
    handleMcpInstallSubmit,
    handleMcpClassify,
    handleAuthorizeToolSubmit,
    handleApprovalSessionChange,
    handleRefreshApprovals,
    handleDecideApproval,
    handleCredentialAction,
    handleCredentialSaveSubmit,
    handleEvaluationPreviewSubmit,
    handleEvaluationAuthorizeSubmit,
    handleEvaluationCall,
    pendingSessionApprovals,
  };
}
