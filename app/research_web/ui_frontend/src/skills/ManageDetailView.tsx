import React from 'react';
import { Badge, Button, GlassCard, StatusBanner } from '../components';
import { sanitizeHref } from '../workspace-utils';
import type { CapabilityWorkspaceEntry, SkillsKindFilter } from '../workspace-types';
import {
  DATAHUB_TOOL_TITLES,
  RUNTIME_TOOL_META,
  buildCapabilityExportHref,
} from './skills-constants';
import type { SkillsWorkspaceComponentProps } from './types';

export function ManageDetailView({
  props,
  onOpenToolDoc,
}: {
  props: SkillsWorkspaceComponentProps;
  onOpenToolDoc: (toolId: string) => void;
}) {
  const md = props.manageDetail;
  if (!md) return null;

  const rawWrap = (md.raw || {}) as Record<string, unknown>;
  const rawDetail = ((md.kind === 'capability' ? rawWrap.detail : null) || rawWrap) as Record<string, unknown>;
  const metadata = (rawDetail.metadata || {}) as Record<string, unknown>;
  const draft = (rawDetail.draft || {}) as Record<string, unknown>;
  const checks = rawDetail.checks as
    | {
        valid?: boolean;
        status?: string;
        issues?: Array<{ code?: string; message?: string; path?: string }>;
        bindings?: Array<{ id?: string; version?: number; native_name?: string }>;
      }
    | undefined;
  const readiness = rawDetail.readiness as
    | {
        status?: string;
        missing?: Array<{ code?: string; capability?: string }>;
        omitted_sections?: string[];
      }
    | undefined;
  const reportCfg = (metadata.report_workflow || null) as Record<string, unknown> | null;
  const canEdit = md.kind === 'capability' && !rawDetail.builtin && rawDetail.kind !== 'method';
  const hasVersion = Boolean(rawDetail.version);
  const enabled = Boolean(rawDetail.enabled);
  const checksValid = Boolean(checks?.valid);
  const selectable =
    md.kind === 'capability'
      ? rawWrap.selectable !== undefined
        ? Boolean(rawWrap.selectable)
        : Boolean(rawDetail.enabled && rawDetail.version)
      : false;
  const eligibilityReason = typeof rawWrap.eligibilityReason === 'string' ? rawWrap.eligibilityReason : '';
  const versions = Array.isArray(rawWrap.versions)
    ? (rawWrap.versions as Array<{ version: number; current?: boolean }>)
    : [];
  const versionDetail = (rawWrap.versionDetail || null) as Record<string, unknown> | null;
  const runningSessionWarning = Boolean(rawWrap.running);
  const matchedEntry = props.entries.find((item) => item.id === md.id) || null;
  const capabilityInputs = Array.isArray(metadata.inputs)
    ? (metadata.inputs as Array<{ label?: string; name?: string; type?: string; required?: boolean }>)
    : [];
  const requiredTools = Array.isArray(metadata.required_tools)
    ? (metadata.required_tools as string[])
    : [];
  const workflowSteps = Array.isArray(rawDetail.steps)
    ? (rawDetail.steps as Array<{
        type?: string;
        title?: string;
        instruction?: string;
        skill_id?: string;
        tools?: string[];
      }>)
    : [];
  const draftFiles = Array.isArray(draft.files)
    ? (draft.files as Array<{ path?: string; size?: number; sha256?: string; content?: string }>)
    : [];

  const readinessLabelMap: Record<string, string> = {
    available: '声明范围可用',
    limited: '有限可用',
    unavailable: '不可用',
    unverified: '尚未验证',
  };
  const readinessMissingMap: Record<string, string> = {
    data_probe_required: '需完成最小数据探测',
    data_semantics_not_equivalent: '数据口径不等价',
    data_semantics_unverified: '数据口径未验证',
    data_contract_missing: '数据依赖声明待补齐',
    data_dependency_unavailable: '所需数据源当前不可用',
    model_tool_capability_unverified: '模型工具能力未验证',
    capability_disabled: '能力尚未启用',
  };
  const dataLabels: Record<string, string> = {
    ready: '已接入',
    blocked_config: '待配置',
    blocked_dependency: '缺少依赖',
    disabled: '未接入',
    error: '接入异常',
    untested: '未检测',
    checking: '检测中',
    healthy: '健康',
    degraded: '降级',
    unavailable: '不可用',
    none: '无需鉴权',
    api_key: 'API Key',
    account: '账号授权',
    terminal: '本机终端',
    local: '本地数据',
  };

  return (
    <div className="rwb-skills-workspace" data-rwb-react-skills="true">
      <GlassCard
        className="capability-detail"
        title={md.title}
        subtitle={md.subtitle}
        actions={
          <Button data-cap-close="" disabled={props.busy} onClick={props.onCancelForm}>
            关闭详情
          </Button>
        }
      >
        <div className="rwb-stack-sm">
          {md.description ? <p>{md.description}</p> : null}

          {md.kind === 'capability' ? (
            <>
              <details className="rwb-editor-section">
                <summary>能力信息与依赖</summary>
                <dl className="rwb-detail-facts">
                  <div>
                    <dt>技术 ID / 原生名称</dt>
                    <dd className="rwb-mono-sm">
                      {String(rawDetail.id || md.id)} / {String(rawDetail.native_name || '尚未发布')}
                    </dd>
                  </div>
                  <div>
                    <dt>分类 / 来源</dt>
                    <dd>
                      {String(rawDetail.category || '未分类')} / {String(rawDetail.source || '未知')}
                    </dd>
                  </div>
                  <div>
                    <dt>适用场景</dt>
                    <dd>
                      {Array.isArray(metadata.scenarios) && metadata.scenarios.length
                        ? metadata.scenarios.join('、')
                        : '未声明'}
                    </dd>
                  </div>
                  <div>
                    <dt>默认输出（显式格式优先）</dt>
                    <dd>
                      {Array.isArray(metadata.default_formats) && metadata.default_formats.length
                        ? metadata.default_formats.join('、')
                        : '无需文件'}
                    </dd>
                  </div>
                  <div>
                    <dt>所需工具（不授予权限）</dt>
                    <dd>
                      {requiredTools.length ? (
                        <div className="rwb-action-row">
                          {requiredTools.map((toolId) => (
                            <Button
                              key={`detail-req-tool-${toolId}`}
                              size="sm"
                              data-tool-detail={toolId}
                              onClick={() => onOpenToolDoc(toolId)}
                            >
                              {DATAHUB_TOOL_TITLES[toolId] || RUNTIME_TOOL_META[toolId]?.name || toolId}
                            </Button>
                          ))}
                        </div>
                      ) : (
                        '无'
                      )}
                    </dd>
                  </div>
                  <div>
                    <dt>依赖（不自动安装）</dt>
                    <dd>
                      {Array.isArray(metadata.dependencies) && metadata.dependencies.length
                        ? metadata.dependencies.join('、')
                        : '无额外依赖'}
                    </dd>
                  </div>
                </dl>
              </details>

              <section className="rwb-editor-section">
                <h3>输入与文件要求</h3>
                {capabilityInputs.length ? (
                  <ul className="rwb-resource-list">
                    {capabilityInputs.map((input, idx) => (
                      <li key={`cap-input-item-${idx}`}>
                        <span>
                          {input.label || input.name || '参数'} · {input.name || '—'} ·{' '}
                          {input.type || 'text'}
                        </span>
                        <Badge size="sm">{input.required ? '必填' : '可选'}</Badge>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="rwb-muted-sm">无显式输入要求</p>
                )}
              </section>

              {eligibilityReason ? (
                <StatusBanner tone={selectable ? 'info' : 'warning'}>{eligibilityReason}</StatusBanner>
              ) : null}

              <div className="rwb-action-row">
                <Button
                  disabled={props.busy || !selectable}
                  data-use-skill={rawDetail.kind !== 'method' ? md.id : undefined}
                  data-use-method={rawDetail.kind === 'method' ? md.id : undefined}
                  onClick={(e) => {
                    e.stopPropagation();
                    const entry: CapabilityWorkspaceEntry = matchedEntry || {
                      id: md.id,
                      kind: (rawDetail.kind === 'workflow'
                        ? 'workflow'
                        : rawDetail.kind === 'method'
                          ? 'method'
                          : 'skill') as SkillsKindFilter,
                      name: md.title,
                      description: md.description || '',
                      category: String(rawDetail.category || ''),
                      source: String(rawDetail.source || ''),
                      sourceKey: rawDetail.builtin ? 'builtin' : 'mine',
                      status: String(rawDetail.status || ''),
                      statusLabel: String(rawWrap.statusLabel || ''),
                      available: selectable,
                    };
                    props.onUseEntry?.(entry);
                  }}
                >
                  带入 Harness Agent
                </Button>
                <Button
                  data-cap-copy=""
                  disabled={props.busy}
                  onClick={() => props.onCapabilityAction?.(md.id, 'copy')}
                >
                  复制为我的能力
                </Button>
                {canEdit ? (
                  <>
                    <Button
                      data-cap-edit=""
                      disabled={props.busy}
                      onClick={() => props.onCapabilityAction?.(md.id, 'edit')}
                    >
                      编辑草稿
                    </Button>
                    <Button
                      data-cap-action="check"
                      disabled={props.busy}
                      onClick={() => props.onCapabilityAction?.(md.id, 'check')}
                    >
                      检查草稿
                    </Button>
                    <Button
                      variant="primary"
                      data-cap-action="publish"
                      disabled={props.busy || !checksValid}
                      onClick={() => props.onCapabilityAction?.(md.id, 'publish')}
                    >
                      发布新版本
                    </Button>
                  </>
                ) : null}
                {hasVersion ? (
                  <Button
                    variant={enabled ? 'danger' : 'secondary'}
                    data-cap-action={enabled ? 'disable' : 'enable'}
                    disabled={props.busy}
                    onClick={() =>
                      props.onCapabilityAction?.(md.id, enabled ? 'disable' : 'enable')
                    }
                  >
                    {enabled ? '停用' : '启用'}
                  </Button>
                ) : null}
                <Button
                  data-cap-versions=""
                  disabled={props.busy}
                  onClick={() => props.onCapabilityVersionAction?.(md.id, 'versions')}
                >
                  查看版本
                </Button>
              </div>

              {runningSessionWarning ? (
                <StatusBanner tone="warning">
                  会话列表显示有活动回合，可能尚未刷新；可保存草稿，发布等操作由后端确认全局活动状态。
                </StatusBanner>
              ) : null}

              <section className="cap-readiness rwb-editor-section" aria-label="数据准入范围">
                <h3>
                  数据准入：{readiness ? readinessLabelMap[String(readiness.status || '')] || '尚未验证' : '尚未验证'}
                </h3>
                <p className="rwb-muted-sm">
                  该范围独立于模型凭据、服务健康和真实推理；提交与每次调用仍由后端重检。
                </p>
                {Array.isArray(readiness?.missing)
                  ? readiness.missing.map((item, idx) => (
                      <StatusBanner key={`readiness-miss-${idx}`} tone="warning">
                        {readinessMissingMap[String(item.code || '')] || '条件尚未满足'}
                        {item.capability ? ` · ${item.capability}` : ''}
                      </StatusBanner>
                    ))
                  : null}
                {Array.isArray(readiness?.omitted_sections) && readiness.omitted_sections.length ? (
                  <p className="rwb-muted-sm">本次省略：{readiness.omitted_sections.join('、')}</p>
                ) : null}
              </section>

              <section className="cap-checks rwb-editor-section" aria-label="导入与发布检查">
                <h3>
                  {checks
                    ? `${checks.valid ? '静态检查通过' : '检查未通过'} · ${String(checks.status || '')}`
                    : '尚无检查结果。保存后执行检查。'}
                </h3>
                <p className="rwb-muted-sm">
                  检查不执行代码，不证明脚本或资料绝对安全。脚本需逐项人工审查，不会自动安装依赖。
                </p>
                {Array.isArray(checks?.issues)
                  ? checks.issues.map((issue, idx) => (
                      <StatusBanner key={`check-issue-${idx}`} tone="danger">
                        <strong>{issue.code}</strong> {issue.message}
                        {issue.path ? ` · ${issue.path}` : ''}
                      </StatusBanner>
                    ))
                  : null}
              </section>

              {reportCfg ? (
                <section className="report-workflow-detail rwb-editor-section" aria-label="报告 Workflow 管理">
                  <div className="rwb-section-head">
                    <div>
                      <span className="eyebrow">报告 Workflow</span>
                      <h3>模板、底稿与运行约束</h3>
                    </div>
                    <Badge size="sm">包版本 v{String(reportCfg.package_version || '—')}</Badge>
                  </div>
                  <p className="rwb-muted-sm">
                    报告专属文件属于此 Workflow 版本；Claw 运行时复制母版并锁定版本，不在这里直接执行。
                  </p>
                  {Array.isArray(reportCfg.resources) && reportCfg.resources.length ? (
                    <ul className="rwb-resource-list">
                      {(reportCfg.resources as Array<{ role?: string; name?: string; path?: string }>).map(
                        (res, idx) => (
                          <li key={`rw-res-${idx}`}>
                            <span>{res.name || res.path}</span>
                            <code>{res.path}</code>
                          </li>
                        ),
                      )}
                    </ul>
                  ) : null}
                </section>
              ) : null}

              {rawDetail.kind === 'workflow' ? (
                <section className="workflow-plan rwb-editor-section" aria-label="Workflow 预设步骤">
                  <h3>Workflow 预设步骤 · v{String(rawDetail.version || '草稿')}</h3>
                  {workflowSteps.length ? (
                    <ol className="rwb-resource-list">
                      {workflowSteps.map((step, idx) => (
                        <li key={`wf-step-${idx}`}>
                          <div>
                            <Badge size="sm">{step.type || '步骤'}</Badge>{' '}
                            <strong>{step.title || `步骤 ${idx + 1}`}</strong>
                            <p className="rwb-muted-sm">{step.instruction}</p>
                          </div>
                        </li>
                      ))}
                    </ol>
                  ) : (
                    <p className="rwb-muted-sm">尚未载入此版本的步骤。</p>
                  )}
                </section>
              ) : null}

              <details className="package-source rwb-editor-section">
                <summary>
                  当前候选指令与文件{rawDetail.has_draft ? '（未发布）' : ''}
                </summary>
                <pre className="rwb-pre-code">
                  {String(draft.instructions || 'Workflow 将由服务端编译为原生步骤模板。')}
                </pre>
                {draftFiles.map((file, idx) => (
                  <details key={`pkg-file-${idx}`} className="package-file">
                    <summary>
                      {file.path} · {file.size ?? '大小未知'} B
                    </summary>
                    <p className="rwb-mono-sm">SHA256：{file.sha256 || '保存后计算'}</p>
                    {typeof file.content === 'string' ? (
                      <pre className="rwb-pre-code">{file.content}</pre>
                    ) : (
                      <p className="rwb-muted-sm">二进制资源；通过版本导出下载，不在页面执行或直接渲染。</p>
                    )}
                  </details>
                ))}
              </details>

              {versions.length ? (
                <section className="cap-versions rwb-editor-section">
                  <h3>不可变版本</h3>
                  <ul className="rwb-resource-list">
                    {versions.map((ver) => {
                      const exportHref = buildCapabilityExportHref(md.id, ver.version);
                      return (
                        <li key={`cap-ver-${ver.version}`} className="version-row">
                          <span>
                            v{ver.version}
                            {ver.current ? ' · 当前' : ''}
                          </span>
                          <div className="rwb-action-row">
                            <Button
                              size="sm"
                              data-cap-version={String(ver.version)}
                              disabled={props.busy}
                              onClick={() =>
                                props.onCapabilityVersionAction?.(md.id, 'versionDetail', ver.version)
                              }
                            >
                              查看内容
                            </Button>
                            {exportHref ? (
                              <a className="rwb-button rwb-button--sm" download href={exportHref}>
                                导出 v{ver.version} ZIP
                              </a>
                            ) : null}
                            {!ver.current ? (
                              <Button
                                size="sm"
                                data-cap-rollback={String(ver.version)}
                                disabled={props.busy}
                                onClick={() =>
                                  props.onCapabilityVersionAction?.(md.id, 'rollback', ver.version)
                                }
                              >
                                回滚到此版本
                              </Button>
                            ) : null}
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </section>
              ) : null}

              {versionDetail ? (
                <section className="version-detail rwb-editor-section">
                  <h3>只读版本 v{String(versionDetail.version || '')}</h3>
                  <pre className="rwb-pre-code">
                    {JSON.stringify(versionDetail.metadata || {}, null, 2)}
                  </pre>
                  <pre className="rwb-pre-code">{String(versionDetail.instructions || '')}</pre>
                  {Array.isArray(versionDetail.files)
                    ? (versionDetail.files as Array<{ path?: string; size?: number; sha256?: string; content?: string }>).map(
                        (file, idx) => (
                          <details key={`ver-file-${idx}`} className="package-file">
                            <summary>
                              {file.path} · {file.size ?? '大小未知'} B
                            </summary>
                            <p className="rwb-mono-sm">SHA256：{file.sha256 || '未记录'}</p>
                            {typeof file.content === 'string' ? (
                              <pre className="rwb-pre-code">{file.content}</pre>
                            ) : null}
                          </details>
                        ),
                      )
                    : null}
                </section>
              ) : null}
            </>
          ) : null}

          {md.kind === 'tool' ? (
            <>
              <dl className="rwb-detail-facts">
                <div>
                  <dt>技术 ID</dt>
                  <dd className="rwb-mono-sm">{String(rawDetail.id || md.id)}</dd>
                </div>
                <div>
                  <dt>来源</dt>
                  <dd>
                    {String(rawDetail.source || '未提供')} {String(rawDetail.source_commit || '')}
                  </dd>
                </div>
                <div>
                  <dt>审批</dt>
                  <dd>{String(rawDetail.approval || '未声明')}</dd>
                </div>
              </dl>
              {Array.isArray(rawDetail.conditions) && rawDetail.conditions.length ? (
                <ul className="rwb-resource-list">
                  {(rawDetail.conditions as string[]).map((cond, idx) => (
                    <li key={`tool-cond-${idx}`}>{cond}</li>
                  ))}
                </ul>
              ) : null}
              <details className="rwb-editor-section">
                <summary>参数 schema 与资料来源</summary>
                <pre className="rwb-pre-code">
                  {JSON.stringify(rawDetail.parameters || {}, null, 2)}
                </pre>
                <pre className="rwb-pre-code">
                  {JSON.stringify(rawDetail.data_sources || {}, null, 2)}
                </pre>
              </details>
              {rawDetail.selectable ? (
                <div className="rwb-action-row">
                  <Button
                    variant="primary"
                    data-use-tool={md.id}
                    disabled={props.busy}
                    onClick={(e) => {
                      e.stopPropagation();
                      const entry: CapabilityWorkspaceEntry = matchedEntry || {
                        id: md.id,
                        kind: 'tool',
                        name: md.title,
                        description: md.description || '',
                        category: 'tool',
                        source: String(rawDetail.source || 'Tool'),
                        sourceKey: 'builtin',
                        status: 'selectable',
                        statusLabel: '可选工具',
                        available: true,
                      };
                      props.onUseEntry?.(entry);
                    }}
                  >
                    带入 Harness Agent
                  </Button>
                </div>
              ) : (
                <p className="rwb-muted-sm">Agent 内部控制工具，不可单独选择。</p>
              )}
            </>
          ) : null}

          {md.kind === 'data_capability' ? (
            <>
              <dl className="rwb-detail-facts">
                <div>
                  <dt>工具 ID</dt>
                  <dd className="rwb-mono-sm">{String(rawDetail.tool_id || '')}</dd>
                </div>
                <div>
                  <dt>市场 / 资产</dt>
                  <dd>
                    {Array.isArray(rawDetail.markets) ? rawDetail.markets.join('、') : '—'} /{' '}
                    {Array.isArray(rawDetail.assets) ? rawDetail.assets.join('、') : '—'}
                  </dd>
                </div>
                <div>
                  <dt>参数</dt>
                  <dd>
                    {Array.isArray(rawDetail.parameters)
                      ? (rawDetail.parameters as Array<{ name?: string }>)
                          .map((p) => p.name || '')
                          .filter(Boolean)
                          .join('、')
                      : '—'}
                  </dd>
                </div>
                <div>
                  <dt>返回字段</dt>
                  <dd>{Array.isArray(rawDetail.fields) ? rawDetail.fields.join('、') : '—'}</dd>
                </div>
                <div>
                  <dt>候选 / 可调用来源</dt>
                  <dd>
                    {String(rawDetail.source_count ?? 0)} /{' '}
                    {String(rawDetail.callable_source_count ?? 0)}
                  </dd>
                </div>
              </dl>
              <h3>来源矩阵</h3>
              <div className="source-matrix rwb-editor-section">
                {Array.isArray(rawDetail.bindings) && rawDetail.bindings.length ? (
                  <ul className="rwb-resource-list">
                    {(rawDetail.bindings as Array<{
                      priority?: number;
                      datasets?: string[];
                      implemented?: boolean;
                      source?: { name?: string; readiness?: { health?: string } };
                    }>).map((binding, idx) => (
                      <li key={`dc-binding-${idx}`}>
                        <div>
                          <strong>{binding.source?.name || '来源'}</strong>
                          <p className="rwb-muted-sm">
                            优先级 {binding.priority ?? '—'} ·{' '}
                            {Array.isArray(binding.datasets) ? binding.datasets.join('、') : ''}
                          </p>
                        </div>
                        <span>
                          {binding.implemented ? '能力已适配' : '能力仅登记'} ·{' '}
                          {dataLabels[String(binding.source?.readiness?.health || '')] ||
                            String(binding.source?.readiness?.health || '')}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="rwb-muted-sm">尚无绑定来源。</p>
                )}
              </div>
              {Number(rawDetail.callable_source_count || 0) > 0 ? (
                <div className="rwb-action-row">
                  <Button
                    variant="primary"
                    data-use-data-tool={String(rawDetail.tool_id || '')}
                    disabled={props.busy}
                    onClick={(e) => {
                      e.stopPropagation();
                      const entry: CapabilityWorkspaceEntry = matchedEntry || {
                        id: md.id,
                        kind: 'data',
                        name: md.title,
                        description: md.description || '',
                        category: String(rawDetail.category || 'data'),
                        source: 'DataHub',
                        sourceKey: 'builtin',
                        status: 'ready',
                        statusLabel: '可调用',
                        available: true,
                        toolId: String(rawDetail.tool_id || ''),
                      };
                      props.onUseEntry?.(entry);
                    }}
                  >
                    带入 Harness Agent
                  </Button>
                </div>
              ) : (
                <StatusBanner tone="warning">目前没有完成适配且满足配置的来源，不能运行。</StatusBanner>
              )}
            </>
          ) : null}

          {md.kind === 'data_source' ? (
            <>
              {(() => {
                const srcReadiness = (rawDetail.readiness || {}) as Record<string, unknown>;
                const truthItems = [
                  ['代码存在', Boolean(srcReadiness.code_exists)],
                  ['DataHub 已适配', Boolean(srcReadiness.integration_completed)],
                  ['配置齐备', Boolean(srcReadiness.configured)],
                  ['依赖齐备', Boolean(srcReadiness.dependency_ready)],
                  ['允许调用', Boolean(srcReadiness.allowed)],
                  ['当前可调用', Boolean(srcReadiness.callable)],
                ] as const;
                return (
                  <>
                    {md.id === 'mysql' ? (
                      <div className="rwb-action-row">
                        <a
                          className="rwb-button rwb-button--sm"
                          href={sanitizeHref('#/settings/data?connection=mysql')}
                        >
                          配置连接
                        </a>
                      </div>
                    ) : null}
                    <div className="rwb-truth-strip" aria-label="来源就绪状态">
                      {truthItems.map(([label, val]) => (
                        <Badge key={label} size="sm" tone={val ? 'success' : 'neutral'}>
                          {val ? '● ' : '○ '}
                          {label}
                        </Badge>
                      ))}
                    </div>
                    <dl className="rwb-detail-facts">
                      <div>
                        <dt>鉴权</dt>
                        <dd>
                          {dataLabels[String(rawDetail.auth_type || '')] ||
                            String(rawDetail.auth_type || '')}
                          ；仅显示配置项名称：
                          {Array.isArray(rawDetail.config_keys) && rawDetail.config_keys.length
                            ? (rawDetail.config_keys as string[]).join('、')
                            : '无'}
                        </dd>
                      </div>
                      <div>
                        <dt>依赖</dt>
                        <dd>
                          {Array.isArray(rawDetail.dependencies) && rawDetail.dependencies.length
                            ? (rawDetail.dependencies as string[]).join('、')
                            : '无额外依赖'}
                        </dd>
                      </div>
                      <div>
                        <dt>市场</dt>
                        <dd>
                          {Array.isArray(rawDetail.markets) ? (rawDetail.markets as string[]).join('、') : '—'}
                        </dd>
                      </div>
                      <div>
                        <dt>接入 / 健康</dt>
                        <dd>
                          {dataLabels[String(srcReadiness.integration_state || '')] ||
                            String(srcReadiness.integration_state || '')}{' '}
                          /{' '}
                          {dataLabels[String(srcReadiness.health || '')] ||
                            String(srcReadiness.health || '')}
                        </dd>
                      </div>
                    </dl>
                    <h3>已登记数据集</h3>
                    <div className="source-matrix rwb-editor-section">
                      {Array.isArray(rawDetail.bindings) && rawDetail.bindings.length ? (
                        <ul className="rwb-resource-list">
                          {(rawDetail.bindings as Array<{
                            priority?: number;
                            datasets?: string[];
                            implemented?: boolean;
                            capability?: { name?: string };
                          }>).map((binding, idx) => (
                            <li key={`ds-binding-${idx}`}>
                              <div>
                                <strong>{binding.capability?.name || '数据能力'}</strong>
                                <p className="rwb-muted-sm">
                                  {Array.isArray(binding.datasets) ? binding.datasets.join('、') : ''}
                                </p>
                              </div>
                              <span>
                                优先级 {binding.priority ?? '—'} · {binding.implemented ? '已适配' : '仅登记'}
                              </span>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="rwb-muted-sm">尚无已登记数据集。</p>
                      )}
                    </div>
                    <div className="rwb-action-row">
                      <Button
                        data-probe-source={md.id}
                        disabled={props.busy}
                        onClick={() => props.onProbeSource?.(md.id)}
                      >
                        检测这个来源
                      </Button>
                    </div>
                  </>
                );
              })()}
            </>
          ) : null}
        </div>
      </GlassCard>
    </div>
  );
}
