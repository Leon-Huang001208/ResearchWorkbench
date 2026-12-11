import { reportHref } from './report-workspace.mjs';
import { safeLog } from './core.mjs';

const ACTIONS = [
  'prepareWeeklyProduction',
  'publishWeeklyProduction',
  'runReportWorkflow',
  'runHistoricalReportWorkflow',
  'probeReportProvider',
  'cancelReportRun',
  'retryReportRun',
];

function notifyToast(message, tone = 'success') {
  try {
    globalThis.__RWB_TOAST__?.show?.(message, { tone });
  } catch {
    /* ignore toast unavailability */
  }
}

// UI request coordination only: RWB acts as control plane while external Harness Agents execute.
export function createReportOperations({
  api,
  scope,
  detail,
  setDetail,
  allowed,
  busy,
  setBusy,
  feedback,
  navigate,
  refreshCatalog,
  delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  logger = safeLog,
}) {
  const current = (captured) => {
    const now = scope();
    return (
      now.generation === captured.generation &&
      now.page === captured.page &&
      now.projectId === captured.projectId
    );
  };

  async function refresh(captured, workflowId) {
    if (!current(captured)) return false;
    if (!workflowId) return true;
    const next = await api.reportWorkflow(workflowId);
    if (!current(captured) || detail()?.id !== workflowId || next?.id !== workflowId) return false;
    setDetail(next);
    return true;
  }

  async function perform(operation) {
    if (!allowed() || busy()) return null;
    const captured = { ...scope() };
    const workflowId = detail()?.id;
    feedback({ error: '', success: '' });
    setBusy(true);
    try {
      return await operation(captured, workflowId);
    } catch (error) {
      if (current(captured)) {
        const msg = error.message || '报告操作未完成，请核对当前状态。';
        feedback({ error: msg, success: '' });
        notifyToast(msg, 'error');
      }
      logger('report_operation_failed', { code: error.code || 'request_failed' });
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function submit(data, captured) {
    let run =
      'runHistoricalReportWorkflow' in data
        ? await api.runHistoricalReportWorkflow(data.runHistoricalReportWorkflow)
        : await api.runReportWorkflow(data.runReportWorkflow);
    if (!current(captured)) return;
    for (
      let attempt = 0;
      attempt < 12 && !run.session_id && ['queued', 'preparing_data', 'running'].includes(run.status);
      attempt++
    ) {
      await delay(500);
      if (!current(captured)) return;
      run = await api.reportRun(run.id);
      if (!current(captured)) return;
    }
    await refreshCatalog();
    if (!current(captured)) return;
    if (captured.page === 'reports') {
      await navigate(reportHref(run.workflow_id || captured.projectId, 'production', run.id));
    } else if (run.session_id) {
      await navigate(`#/claw?session=${encodeURIComponent(run.session_id)}`);
    } else if (
      [
        'blocked_data',
        'blocked_approval',
        'delivery_incomplete',
        'failed',
        'cancelled',
        'skipped_overlap',
        'needs_attention',
      ].includes(run.status)
    ) {
      feedback({ error: `报告未进入执行：${run.failure_code || run.status}。`, success: '' });
    } else {
      feedback({ error: '', success: '报告请求已受理，数据与实际执行状态仍需核对。' });
    }
  }

  return {
    matches: (data) => ACTIONS.some((key) => key in data),

    async handle(data) {
      if (!ACTIONS.some((key) => key in data)) return false;
      await perform(async (captured, workflowId) => {
        if ('runReportWorkflow' in data || 'runHistoricalReportWorkflow' in data)
          return submit(data, captured);
        if ('prepareWeeklyProduction' in data) {
          const next = await api.prepareWeeklyProduction(data.prepareWeeklyProduction);
          if (current(captured) && detail()?.id === workflowId && next?.id === workflowId) {
            setDetail(next);
            feedback({ error: '', success: '已准备新的生产版本；验收通过前不能启用日程。' });
          }
        } else if ('publishWeeklyProduction' in data) {
          const version = Number(data.publishWeeklyProduction);
          if (workflowId !== 'huaan-etf-weekly' || !Number.isInteger(version) || version < 1) {
            throw new Error('生产版本无效。');
          }
          const next = await api.publishReportWorkflowVersion(workflowId, version);
          if (current(captured) && detail()?.id === workflowId && next?.id === workflowId) {
            setDetail(next);
            feedback({ error: '', success: '生产合同已发布。' });
          }
        } else if ('probeReportProvider' in data) {
          const result = await api.probeReportProvider(
            data.probeReportProvider,
            globalThis.crypto.randomUUID(),
          );
          if (await refresh(captured, workflowId)) {
            feedback({
              error: '',
              success: result.ready
                ? '数据插件探测通过。'
                : `数据插件探测未通过：${result.code || '状态未知'}。`,
            });
          }
        } else if ('cancelReportRun' in data) {
          const result = await api.cancelReportRun(data.cancelReportRun);
          if (await refresh(captured, workflowId)) {
            await refreshCatalog();
            const msg =
              result.status === 'cancelled'
                ? '本期生产单已取消。'
                : '取消结果尚未确认，请核对原运行状态。';
            feedback({ error: '', success: msg });
            notifyToast(msg, 'info');
          }
        } else if ('retryReportRun' in data) {
          const run = await api.retryReportRun(data.retryReportRun);
          if (await refresh(captured, workflowId)) {
            feedback({
              error: '',
              success:
                run.id === data.retryReportRun
                  ? '已核对原运行记录，未创建新的执行。'
                  : `已创建重试记录 ${run.id}。`,
            });
          }
        }
      });
      return true;
    },

    async saveSchedule(workflowId, body) {
      return perform(async (captured, originalId) => {
        if (originalId && originalId !== workflowId) {
          throw new Error('报告项目已变化，请重新打开后操作。');
        }
        await api.saveReportSchedule(workflowId, body);
        await refreshCatalog();
        if (await refresh(captured, workflowId)) {
          const msg = body.enabled ? '定时调度已保存并启用。' : '定时调度已保存（当前仅手动）。';
          feedback({ error: '', success: msg });
          notifyToast(msg, 'success');
        }
        return true;
      });
    },

    async quickCreate(payload) {
      return perform(async (captured) => {
        const created = await api.quickCreateReportWorkflow(payload);
        await refreshCatalog();
        if (!current(captured)) return created;
        const published = payload?.publish !== false;
        notifyToast(published ? `已创建并发布「${created.name}」` : `已创建「${created.name}」`, 'success');
        await navigate(reportHref(created.id, published ? 'production' : 'configuration'));
        return created;
      });
    },

    async renameWorkflow(workflowId, name) {
      const cleanName = String(name || '').trim();
      if (!workflowId || !cleanName) return null;
      return perform(async (captured, activeId) => {
        const updated = await api.renameReportWorkflow(workflowId, { name: cleanName });
        await refreshCatalog();
        if (current(captured) && activeId === workflowId && updated?.id === workflowId) {
          setDetail(updated);
        }
        notifyToast(`已重命名为「${cleanName}」`, 'success');
        return updated;
      });
    },

    async reorderWorkflows(workflowIds) {
      if (!allowed() || !Array.isArray(workflowIds) || !workflowIds.length) return null;
      try {
        const result = await api.reorderReportWorkflows(workflowIds);
        await refreshCatalog();
        return result;
      } catch (error) {
        notifyToast(error.message || '调整顺序失败，请重试。', 'error');
        logger('report_reorder_failed', { code: error.code || 'request_failed' });
        await refreshCatalog();
        return null;
      }
    },

    async deleteWorkflow(workflowId, displayName = '') {
      if (!workflowId) return null;
      return perform(async (captured, activeId) => {
        const result = await api.deleteReportWorkflow(workflowId);
        await refreshCatalog();
        notifyToast(`已删除「${displayName || workflowId}」`, 'info');
        if (!current(captured)) return result;
        if (activeId === workflowId) {
          const remaining = Array.isArray(result?.items) ? result.items : [];
          if (remaining.length > 0 && remaining[0]?.id) {
            await navigate(reportHref(remaining[0].id, 'production'));
          } else {
            setDetail(null);
            await navigate('#/reports');
          }
        }
        return result;
      });
    },

    async dispatchHarness(workflowId, payload = {}) {
      return perform(async (captured) => {
        const result = await api.dispatchReportWorkflow(workflowId, {
          period_label: payload.periodLabel || '',
          agent_name: payload.agentName || '',
          revision_notes: payload.revisionNotes || '',
          webhook_url: payload.webhookUrl || null,
        });
        await refreshCatalog();
        const runId = result?.run?.id || '';
        const webhookStatus = result?.run?.webhook_delivery?.status;
        if (payload.openHarnessBridge && result?.brief?.clipboard_prompt) {
          globalThis.dispatchEvent?.(
            new CustomEvent('rwb:harness-open', {
              detail: {
                groupId: result.brief.institute_group || 'strategy',
                prompt: result.brief.clipboard_prompt,
                primarySkill: result.brief.recommended_skills?.[0] || '',
                attachedTools: result.brief.recommended_datahub_tools || [],
                statusMessage: `固定报告 ${result.brief.name}（${result.brief.period_label}）已生成生产单 ${runId}`,
              },
            }),
          );
        }
        const msg =
          webhookStatus === 'delivered'
            ? `已创建本期生产单并推送至外部 Webhook（${result.run.period_label}）。`
            : webhookStatus === 'failed' || webhookStatus === 'rejected'
              ? `已创建生产单，但 Webhook 推送未成功（${result.run.webhook_delivery.error || webhookStatus}），可通过 MCP 或复制任务包接手。`
              : `已创建本期生产单（${result?.run?.period_label || runId}），外部 Harness Agent 可直接通过 MCP 认领或粘贴任务包执行。`;
        feedback({ error: '', success: msg });
        notifyToast(msg, webhookStatus === 'failed' ? 'warning' : 'success');
        if (current(captured)) {
          await navigate(reportHref(workflowId, 'production', runId));
        }
        return result;
      });
    },

    async uploadArtifact(runId, files, { markReadyForReview = true } = {}) {
      return perform(async (captured, workflowId) => {
        const list = Array.from(files || []);
        if (!list.length) return null;
        let last = null;
        for (let i = 0; i < list.length; i += 1) {
          const fd = new FormData();
          fd.append('file', list[i]);
          fd.append('mark_ready_for_review', String(Boolean(markReadyForReview && i === list.length - 1)));
          last = await api.uploadReportRunArtifact(runId, fd);
        }
        await refreshCatalog();
        if (await refresh(captured, workflowId)) {
          const msg = `已上传 ${list.length} 个交付文件${markReadyForReview ? '并转入待审阅' : ''}。`;
          feedback({ error: '', success: msg });
          notifyToast(msg, 'success');
        }
        return last;
      });
    },

    async reviewRun(runId, { decision, notes = '', redispatch = false }) {
      return perform(async (captured, workflowId) => {
        const result = await api.reviewReportRun(runId, { decision, notes, redispatch });
        await refreshCatalog();
        const nextRunId = result?.redispatched?.run?.id || runId;
        if (current(captured)) {
          await refresh(captured, workflowId);
          if (redispatch && nextRunId !== runId && workflowId) {
            await navigate(reportHref(workflowId, 'production', nextRunId));
          }
        }
        const msg =
          decision === 'approve'
            ? '本期报告已正式定稿并锁定文件校验摘要。'
            : redispatch
              ? '已退回修改并生成带批注的新派发单，外部 Agent 可通过 MCP 自动接手。'
              : '已标记为退回待修订。';
        feedback({ error: '', success: msg });
        notifyToast(msg, decision === 'approve' ? 'success' : 'info');
        return result;
      });
    },

    async saveSpec(workflowId, manifestPatch, { publish = true, workflow = undefined } = {}) {
      return perform(async (captured) => {
        const currentDetail = detail();
        const base = currentDetail?.draft || {};
        const mergedDelivery = manifestPatch?.delivery
          ? { ...(base.delivery || {}), ...manifestPatch.delivery }
          : base.delivery;
        const merged = {
          ...base,
          ...manifestPatch,
          ...(mergedDelivery ? { delivery: mergedDelivery } : {}),
          workflow_id: workflowId,
        };
        const draftBody = { manifest: merged };
        if (workflow && Array.isArray(workflow.steps)) {
          draftBody.workflow = workflow;
        }
        await api.updateReportWorkflowDraft(workflowId, draftBody);
        if (publish) {
          const ver = await api.createReportWorkflowVersion(workflowId);
          await api.publishReportWorkflowVersion(workflowId, ver.version);
        }
        await refreshCatalog();
        if (await refresh(captured, workflowId)) {
          const msg = publish ? '报告规范已保存并发布为最新正式版本。' : '草稿规范已保存。';
          feedback({ error: '', success: msg });
          notifyToast(msg, 'success');
        }
        return true;
      });
    },

    async uploadTemplate(workflowId, file, targetDir = 'templates') {
      return perform(async (captured) => {
        if (!file) return null;
        const cleanName = String(file.name || 'template.md').replace(/[^A-Za-z0-9._\-\u4e00-\u9fa5]/g, '_');
        const fd = new FormData();
        fd.append('file', file);
        fd.append('path', `${targetDir}/${cleanName}`);
        await api.uploadReportWorkflowResource(workflowId, fd);
        const ver = await api.createReportWorkflowVersion(workflowId);
        await api.publishReportWorkflowVersion(workflowId, ver.version);
        await refreshCatalog();
        if (await refresh(captured, workflowId)) {
          const msg = `已上传资源 ${targetDir}/${cleanName} 并发布 v${ver.version}。`;
          feedback({ error: '', success: msg });
          notifyToast(msg, 'success');
        }
        return true;
      });
    },

    async fetchBrief(workflowId, runId = '') {
      if (!allowed()) return null;
      try {
        return runId
          ? await api.reportRunBrief(runId)
          : await api.reportWorkflowBrief(workflowId);
      } catch (error) {
        notifyToast(error.message || '获取任务包失败。', 'error');
        return null;
      }
    },
  };
}

export function createReportPageController({
  api,
  getRoute,
  setRoute,
  getTicket,
  nextTicket,
  getCatalogList,
  getCatalogError,
  loadCatalogList,
  allowed,
  getDetail,
  setDetail,
  setLoading,
  setError,
  clearPageError,
  render,
  armRefresh,
  clearRefresh,
  pickDefaultId,
  logger = safeLog,
}) {
  const cache = new Map();
  let readGen = 0;

  const remember = (value) => {
    setDetail(value);
    if (value?.id) cache.set(value.id, value);
  };

  async function load(ticket = getTicket(), { refreshList = false } = {}) {
    const gen = ++readGen;
    const route = getRoute();
    const projectId = route.reportProjectId;
    if (route.page !== 'reports' || !allowed() || route.reportInvalid) {
      setDetail(null); setLoading(false); setError(''); return;
    }
    const needCatalog = refreshList || !Array.isArray(getCatalogList()) || !getCatalogList().length;
    const cached = projectId ? cache.get(projectId) : null;
    setError('');
    if (cached) {
      setDetail(cached);
      setLoading(false);
    } else {
      setLoading(true);
    }
    render();
    try {
      if (needCatalog) await loadCatalogList();
      const targetId = projectId || pickDefaultId(getCatalogList());
      const next = targetId ? await api.reportWorkflow(targetId) : null;
      const now = getRoute();
      if (ticket !== getTicket() || gen !== readGen || now.page !== 'reports' || now.reportProjectId !== projectId) return;
      remember(next);
      setError(getCatalogError() || '');
    } catch (error) {
      if (ticket === getTicket() && gen === readGen) {
        if (projectId && getDetail()?.id !== projectId) setDetail(null);
        setError(error.message || '报告项目读取失败。');
      }
      logger('report_workspace_read_failed', { code: error.code || 'request_failed' });
    } finally {
      if (ticket === getTicket() && gen === readGen) { setLoading(false); render(); }
    }
  }

  async function trySamePageSwitch(requestedRoute) {
    if (getRoute().page !== 'reports' || requestedRoute.page !== 'reports' || !allowed() || requestedRoute.reportInvalid) {
      return false;
    }
    const prevId = getRoute().reportProjectId || getDetail()?.id || '';
    const nextId = requestedRoute.reportProjectId || prevId;
    clearRefresh();
    const ticket = nextTicket();
    setRoute(requestedRoute);
    clearPageError();
    if (nextId && nextId === getDetail()?.id) {
      render();
      armRefresh(ticket);
      return true;
    }
    await load(ticket, { refreshList: false });
    armRefresh(ticket);
    return true;
  }

  return { load, remember, trySamePageSwitch };
}
