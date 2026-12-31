import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Button,
  CopyableCode,
  GlassModal,
  RefreshButton,
  Tabs,
  notifyToast,
  type Tone,
} from '../components';
import { ShellIcon } from '../icons';
import type { CapabilityWorkspaceEntry } from '../workspace-types';
import {
  DATAHUB_DOMAIN_BY_ID,
  DATAHUB_TOOL_TITLES,
  INSTITUTE_GROUP_BY_ID,
  KIND_LABELS,
  RUNTIME_TOOL_META,
  buildCapabilityExportHref,
  resolveDataToolAvailability,
  resolveDataToolTitle,
  resolveEntryInstituteGroup,
} from './skills-constants';
import { investorActions, renderSkillGuideContent } from './skill-guide';
import type { SkillsWorkspaceComponentProps } from './types';

export interface SkillPreviewModalProps {
  previewDialog: NonNullable<SkillsWorkspaceComponentProps['previewDialog']>;
  entries: CapabilityWorkspaceEntry[];
  tools: SkillsWorkspaceComponentProps['tools'];
  busy?: boolean;
  pinned: boolean;
  harnessHasPrimarySkill: boolean;
  onClosePreview?: () => void;
  onUseEntry?: SkillsWorkspaceComponentProps['onUseEntry'];
  onPreviewEntry?: SkillsWorkspaceComponentProps['onPreviewEntry'];
  onManageEntry?: SkillsWorkspaceComponentProps['onManageEntry'];
  onCapabilityAction?: SkillsWorkspaceComponentProps['onCapabilityAction'];
  onCapabilityVersionAction?: SkillsWorkspaceComponentProps['onCapabilityVersionAction'];
  onTogglePin: (skillId: string) => void;
  onOpenInvestor: (entry: CapabilityWorkspaceEntry, compare: boolean) => void;
  onOpenToolDoc: (toolId: string) => void;
}

export function SkillPreviewModal(props: SkillPreviewModalProps) {
  const dlg = props.previewDialog;
  const [skillDocTab, setSkillDocTab] = useState<'guide' | 'contract' | 'tools' | 'manage'>('guide');
  const [copiedSkillGuideId, setCopiedSkillGuideId] = useState<string | null>(null);
  const [hideVersionSnapshot, setHideVersionSnapshot] = useState<boolean>(false);
  const copyTimerRef = useRef<number | null>(null);

  const triggerTransientCopy = useCallback(
    (setter: React.Dispatch<React.SetStateAction<string | null>>, id: string) => {
      setter(id);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => {
        copyTimerRef.current = null;
        setter((prev) => (prev === id ? null : prev));
      }, 1800);
    },
    [],
  );

  useEffect(() => () => {
    if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
  }, []);

  const previewDialogId = dlg.id || null;
  const previewVersionDetailNum = dlg.versionDetail?.version ?? null;
  useEffect(() => {
    setSkillDocTab('guide');
    setCopiedSkillGuideId(null);
    setHideVersionSnapshot(false);
  }, [previewDialogId]);
  useEffect(() => {
    if (previewVersionDetailNum != null) setHideVersionSnapshot(false);
  }, [previewVersionDetailNum]);

  const resolvedGroup = INSTITUTE_GROUP_BY_ID.get(resolveEntryInstituteGroup(dlg));
  const scopeLabel =
    dlg.skillScopeLabel ||
    (dlg.skillScope === 'shared'
      ? '全 Agent 共用'
      : resolvedGroup
        ? `${resolvedGroup.name} Agent 专属`
        : `${KIND_LABELS[dlg.kind]} · ${dlg.source}`);
  const INPUT_TYPE_LABELS: Record<string, string> = {
    text: '文本',
    file: '文件',
    date: '日期',
    number: '数值',
  };
  const toolCatalogById = new Map((props.tools || []).map((t) => [t.id, t]));
  const boundTools = dlg.tools || [];
  const declaredInputs = props.previewDialog.inputs || [];
  const rawGuide = (dlg.instructions || '').trim();
  const cleanGuide = rawGuide
    ? rawGuide.replace(/^---\s*\n[\s\S]*?\n---\s*\n?/, '').trim()
    : '';
  const canEditSkill = !dlg.builtin && dlg.kind !== 'method' && dlg.kind !== 'tool' && dlg.kind !== 'data';
  const isCapabilityItem = ['skill', 'workflow', 'method'].includes(dlg.kind);

  return (
    <GlassModal
      open
      size="lg"
      className="capability-preview-dialog rwb-tool-doc-dialog rwb-skill-doc-dialog"
      title={
        <span className="rwb-tool-doc-title-inline">
          <span>{dlg.name}</span>
          <CopyableCode value={dlg.id} toastMessage="已复制技能标识" className="rwb-tool-doc-title-id" />
        </span>
      }
      closeLabel="×"
      onClose={() => props.onClosePreview?.()}
      footer={
        <div className="rwb-tool-doc-footer">
          <div className="rwb-action-row">
            {investorActions(dlg, props.busy, props.onOpenInvestor)}
            {canEditSkill ? (
              <Button
                size="sm"
                data-cap-edit=""
                disabled={props.busy}
                onClick={() => props.onCapabilityAction?.(dlg.id, 'edit')}
              >
                编辑草稿
              </Button>
            ) : null}
            <Button
              size="sm"
              variant="ghost"
              className={`rwb-skill-pin-btn${props.pinned ? ' is-pinned' : ''}`}
              onClick={() => props.onTogglePin(dlg.id)}
            >
              <ShellIcon name="pin" />
              <span>{props.pinned ? '已收藏' : '收藏'}</span>
            </Button>
          </div>
          <div className="rwb-action-row">
            <Button data-cap-close="" onClick={() => props.onClosePreview?.()}>
              关闭
            </Button>
            <Button
              variant="primary"
              disabled={props.busy || !dlg.available}
              onClick={(e) => {
                e.stopPropagation();
                props.onUseEntry?.(dlg);
              }}
            >
              {String(dlg.instituteGroup || '').startsWith('investors') && props.harnessHasPrimarySkill
                ? '叠加到当前任务'
                : '带入 Harness Agent'}
            </Button>
          </div>
        </div>
      }
    >
      <div className="rwb-tool-doc-body">
        <div className="rwb-tool-doc-hero">
          <div className="rwb-tool-doc-meta">
            {!dlg.available ? (
              <>
                <span className="rwb-tool-doc-status is-danger">
                  <span className="rwb-cap-status-dot is-danger" aria-hidden="true" />
                  <span>{dlg.statusLabel || '暂不可用'}</span>
                </span>
                <span className="rwb-tool-doc-sep" aria-hidden="true">·</span>
              </>
            ) : null}
            <span className="rwb-tool-doc-domain">{scopeLabel}</span>
            {dlg.version ? (
              <>
                <span className="rwb-tool-doc-sep" aria-hidden="true">·</span>
                <span className="rwb-tool-doc-domain">v{dlg.version}</span>
              </>
            ) : null}
            {dlg.formats?.length ? (
              <>
                <span className="rwb-tool-doc-sep" aria-hidden="true">·</span>
                <span className="rwb-tool-doc-domain">
                  {dlg.formats.map((f) => f.toUpperCase()).join(' / ')}
                </span>
              </>
            ) : null}
          </div>
          <p className="rwb-tool-doc-summary">{dlg.description || '尚未提供简介'}</p>
        </div>

        <Tabs
          label="技能详情视图"
          gliding
          className="rwb-tool-doc-tabs"
          value={skillDocTab}
          onChange={(next) => {
            const tab = next as 'guide' | 'contract' | 'tools' | 'manage';
            setSkillDocTab(tab);
            if (tab === 'manage' && !dlg.versions?.length) {
              props.onCapabilityVersionAction?.(dlg.id, 'versions');
            }
          }}
          items={[
            { value: 'guide', label: '说明' },
            {
              value: 'contract',
              label: '输入要求',
              badge: declaredInputs.length || undefined,
            },
            {
              value: 'tools',
              label: '绑定工具',
              badge: boundTools.length || undefined,
            },
            ...(isCapabilityItem
              ? [
                  {
                    value: 'manage',
                    label: '管理',
                    dataAttrs: { 'data-cap-manage-tab': dlg.id },
                  },
                ]
              : []),
          ]}
        />

        {skillDocTab === 'guide' ? (
          <div key="skill-tab-guide" className="rwb-tool-doc-section rwb-tab-panel-animated">
            {cleanGuide ? (
              <div className="rwb-tool-doc-code-card rwb-skill-guide-card">
                <div className="rwb-tool-doc-example-head">
                  <span>方法论与执行步骤</span>
                  <Button
                    size="sm"
                    onClick={() => {
                      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
                        void navigator.clipboard.writeText(cleanGuide);
                        triggerTransientCopy(setCopiedSkillGuideId, dlg.id);
                        notifyToast('已复制方法论说明', { tone: 'success', duration: 2000, dedupeKey: 'cap-copy-guide' });
                      }
                    }}
                  >
                    <ShellIcon name={copiedSkillGuideId === dlg.id ? 'check' : 'copy'} />
                    <span>{copiedSkillGuideId === dlg.id ? '已复制' : '复制'}</span>
                  </Button>
                </div>
                <div className="rwb-skill-guide-body">{renderSkillGuideContent(cleanGuide)}</div>
              </div>
            ) : (
              <p className="rwb-tool-doc-muted">暂无说明文档，可在「管理」页签查看完整包文件。</p>
            )}
          </div>
        ) : null}

        {skillDocTab === 'contract' ? (
          <div key="skill-tab-contract" className="rwb-tool-doc-section rwb-tab-panel-animated">
            {declaredInputs.length ? (
              <div className="rwb-tool-doc-param-list">
                {declaredInputs.map((input, idx) => (
                  <div key={`${input.name || 'input'}-${idx}`} className="rwb-tool-doc-param-row">
                    <div className="rwb-tool-doc-param-head">
                      <code className="rwb-tool-doc-param-name">{input.name || `input_${idx + 1}`}</code>
                      <span className="rwb-tool-doc-param-type">
                        {INPUT_TYPE_LABELS[input.type || ''] || input.type || '参数'}
                      </span>
                      <span className={`rwb-tool-doc-req-badge${input.required ? ' is-required' : ''}`}>
                        {input.required ? '必填' : '可选'}
                      </span>
                    </div>
                    <p className="rwb-tool-doc-param-desc">{input.label || input.name || '研究输入'}</p>
                  </div>
                ))}
              </div>
            ) : (
              <p className="rwb-tool-doc-muted">无需额外结构化表单输入，直接发送研究问题即可。</p>
            )}

            <div className="rwb-tool-doc-block">
              <h3>交付与运行约定</h3>
              <div className="rwb-tool-doc-param-list">
                <div className="rwb-tool-doc-param-row">
                  <div className="rwb-skill-doc-kv">
                    <span className="rwb-skill-doc-row-label">适用场景</span>
                    <span className="rwb-skill-doc-row-value">
                      {dlg.scenarios?.join(' · ') || '通用研究'}
                    </span>
                  </div>
                </div>
                <div className="rwb-tool-doc-param-row">
                  <div className="rwb-skill-doc-kv">
                    <span className="rwb-skill-doc-row-label">默认输出</span>
                    <span className="rwb-skill-doc-row-value">
                      {dlg.formats?.length
                        ? dlg.formats.map((f) => f.toUpperCase()).join(' / ')
                        : dlg.kind === 'data'
                          ? '结构化数据'
                          : '对话正文直接交付（按需导出文件）'}
                    </span>
                  </div>
                </div>
                {dlg.dependencies?.length ? (
                  <div className="rwb-tool-doc-param-row">
                    <div className="rwb-skill-doc-kv">
                      <span className="rwb-skill-doc-row-label">额外依赖</span>
                      <span className="rwb-skill-doc-row-value">{dlg.dependencies.join('、')}</span>
                    </div>
                  </div>
                ) : null}
                {dlg.kind === 'method' ? (
                  <div className="rwb-tool-doc-param-row">
                    <div className="rwb-skill-doc-kv">
                      <span className="rwb-skill-doc-row-label">关联业务能力</span>
                      <span className="rwb-skill-doc-row-value">
                        {props.previewDialog.linkedCapabilities?.length
                          ? props.previewDialog.linkedCapabilities
                              .map(
                                (value) =>
                                  `${value.name}（${value.source === 'required' ? '必需' : '推荐'}）`,
                              )
                              .join('、')
                          : '尚未进入默认策略，可手动选择'}
                      </span>
                    </div>
                  </div>
                ) : null}
                {dlg.reason ? (
                  <div className="rwb-tool-doc-param-row">
                    <div className="rwb-skill-doc-kv">
                      <span className="rwb-skill-doc-row-label">
                        {dlg.available ? '数据降级说明' : '暂不可用原因'}
                      </span>
                      <span className={`rwb-skill-doc-row-value${dlg.available ? ' is-muted' : ' is-warn'}`}>
                        {dlg.reason}
                      </span>
                    </div>
                  </div>
                ) : null}
              </div>
            </div>
          </div>
        ) : null}

        {skillDocTab === 'tools' ? (
          <div key="skill-tab-tools" className="rwb-tool-doc-section rwb-tab-panel-animated">
            {boundTools.length ? (
              <div className="rwb-tool-doc-provider-list rwb-skill-tool-list">
                {boundTools.map((toolId) => {
                  const matched =
                    props.entries.find((item) => item.kind === 'tool' && item.id === toolId) ||
                    null;
                  const matchedTool = toolCatalogById.get(toolId) || null;
                  const builtinMeta = RUNTIME_TOOL_META[toolId] || null;
                  const isDataHub = Boolean(matchedTool?.doc || DATAHUB_TOOL_TITLES[toolId]);
                  const isBuiltinRuntime = !isDataHub && Boolean(builtinMeta || !matchedTool);
                  const canOpenInspector = Boolean(matchedTool || builtinMeta);
                  const displayName =
                    DATAHUB_TOOL_TITLES[toolId] ||
                    builtinMeta?.name ||
                    (matchedTool ? resolveDataToolTitle(matchedTool) : null) ||
                    matched?.name ||
                    toolId;
                  const avail = isDataHub && matchedTool
                    ? resolveDataToolAvailability(matchedTool.availability)
                    : { tone: 'success' as Tone, label: builtinMeta?.access || '内置' };
                  const isFreeAccess = isDataHub && matchedTool
                    ? matchedTool.availability === 'public' || matchedTool.availability === 'available'
                    : Boolean(builtinMeta?.isFree ?? true);
                  const domainName = isDataHub && matchedTool?.domain
                    ? DATAHUB_DOMAIN_BY_ID.get(matchedTool.domain)?.name || ''
                    : builtinMeta?.domain || '';
                  const summary =
                    matchedTool?.doc?.summary ||
                    builtinMeta?.summary ||
                    matchedTool?.description ||
                    matched?.description ||
                    '';
                  const openTool = () => {
                    if (canOpenInspector) {
                      props.onOpenToolDoc(toolId);
                    } else if (matched) {
                      props.onPreviewEntry?.(matched);
                    } else {
                      props.onManageEntry?.(toolId);
                    }
                  };
                  return (
                    <article
                      key={`preview-tool-${toolId}`}
                      role="button"
                      tabIndex={0}
                      className={`rwb-tool-doc-provider-card rwb-skill-tool-card${canOpenInspector ? ' is-clickable' : ''}`}
                      data-tool-detail={toolId}
                      onClick={openTool}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          openTool();
                        }
                      }}
                    >
                      <div className="rwb-tool-doc-provider-head">
                        <div className="rwb-tool-doc-provider-ident">
                          <strong className="rwb-tool-doc-provider-name">{displayName}</strong>
                          <code className="rwb-tool-doc-provider-id">{toolId}</code>
                          {domainName ? (
                            <span className="rwb-tool-doc-priority-note">{domainName}</span>
                          ) : null}
                        </div>
                        <div className="rwb-skill-tool-card-right">
                          <span
                            className={`rwb-tool-doc-access-pill${isBuiltinRuntime ? ' is-builtin' : isFreeAccess ? ' is-free' : ''}`}
                          >
                            {avail.label}
                          </span>
                          {canOpenInspector ? (
                            <span className="rwb-skill-tool-card-arrow" aria-hidden="true">
                              <ShellIcon name="arrowRight" />
                            </span>
                          ) : null}
                        </div>
                      </div>
                      {summary ? (
                        <p className="rwb-tool-doc-provider-coverage">{summary}</p>
                      ) : null}
                    </article>
                  );
                })}
              </div>
            ) : (
              <p className="rwb-tool-doc-muted">
                无显式外部工具依赖，可直接结合对话上下文与用户上传资料开展分析。
              </p>
            )}
          </div>
        ) : null}

        {skillDocTab === 'manage' && isCapabilityItem ? (
          <div key="skill-tab-manage" className="rwb-tool-doc-section rwb-tab-panel-animated">
            {(canEditSkill || (dlg.version && dlg.kind !== 'method') || dlg.builtin) ? (
              <div className="rwb-tool-doc-param-list">
                {canEditSkill ? (
                  <div className="rwb-tool-doc-param-row">
                    <div className="rwb-skill-manage-row">
                      <div className="rwb-skill-manage-info">
                        <strong>编辑与校验草稿</strong>
                        <p className="rwb-tool-doc-param-desc">
                          修改指令、输入字段与工具声明；通过静态校验后可发布为不可变新版本。
                        </p>
                      </div>
                      <div className="rwb-action-row">
                        <Button
                          size="sm"
                          data-cap-edit=""
                          disabled={props.busy}
                          onClick={() => props.onCapabilityAction?.(dlg.id, 'edit')}
                        >
                          编辑
                        </Button>
                        <Button
                          size="sm"
                          data-cap-action="check"
                          disabled={props.busy}
                          onClick={() => props.onCapabilityAction?.(dlg.id, 'check')}
                        >
                          检查
                        </Button>
                        <Button
                          size="sm"
                          variant="primary"
                          data-cap-action="publish"
                          disabled={props.busy || !dlg.checksValid}
                          onClick={() => props.onCapabilityAction?.(dlg.id, 'publish')}
                        >
                          发布
                        </Button>
                      </div>
                    </div>
                  </div>
                ) : null}

                <div className="rwb-tool-doc-param-row">
                  <div className="rwb-skill-manage-row">
                    <div className="rwb-skill-manage-info">
                      <strong>归属与派生</strong>
                      <p className="rwb-tool-doc-param-desc">
                        {scopeLabel} · {dlg.statusLabel || (dlg.available ? '可用' : '暂不可用')}
                      </p>
                    </div>
                    {dlg.builtin && dlg.kind !== 'method' ? (
                      <Button
                        size="sm"
                        data-cap-copy=""
                        disabled={props.busy}
                        onClick={() => props.onCapabilityAction?.(dlg.id, 'copy')}
                      >
                        复制为自定义技能
                      </Button>
                    ) : (
                      <CopyableCode value={dlg.id} toastMessage="已复制技能标识" className="rwb-tool-doc-id" />
                    )}
                  </div>
                </div>

                {dlg.version && dlg.kind !== 'method' ? (
                  <div className="rwb-tool-doc-param-row">
                    <div className="rwb-skill-manage-row">
                      <div className="rwb-skill-manage-info">
                        <strong>启停状态</strong>
                        <p className="rwb-tool-doc-param-desc">
                          {dlg.enabled
                            ? '当前已启用，可在对话与 Agent 路由中直接调用。'
                            : '当前已停用，不会被 Agent 自动加载。'}
                        </p>
                      </div>
                      <Button
                        size="sm"
                        variant={dlg.enabled ? 'danger' : 'secondary'}
                        data-cap-action={dlg.enabled ? 'disable' : 'enable'}
                        disabled={props.busy}
                        onClick={() =>
                          props.onCapabilityAction?.(dlg.id, dlg.enabled ? 'disable' : 'enable')
                        }
                      >
                        {dlg.enabled ? '停用' : '启用'}
                      </Button>
                    </div>
                  </div>
                ) : null}
              </div>
            ) : null}

            <div className="rwb-tool-doc-block">
              <div className="rwb-skill-manage-head">
                <h3>历史版本与导出</h3>
                <RefreshButton
                  size="sm"
                  label="刷新版本"
                  data-cap-versions=""
                  disabled={props.busy}
                  onClick={() => props.onCapabilityVersionAction?.(dlg.id, 'versions')}
                />
              </div>
              {dlg.versions?.length ? (
                <div className="rwb-tool-doc-param-list">
                  {dlg.versions.map((ver) => {
                    const exportHref = buildCapabilityExportHref(dlg.id, ver.version);
                    return (
                      <div key={`preview-ver-${ver.version}`} className="rwb-tool-doc-param-row">
                        <div className="rwb-skill-manage-row">
                          <div className="rwb-tool-doc-param-head">
                            <code className="rwb-tool-doc-param-name">v{ver.version}</code>
                            {ver.current ? (
                              <span className="rwb-tool-doc-access-pill is-free">当前版本</span>
                            ) : null}
                          </div>
                          <div className="rwb-action-row">
                            <Button
                              size="sm"
                              data-cap-version={String(ver.version)}
                              disabled={props.busy}
                              onClick={() => {
                                setHideVersionSnapshot(false);
                                props.onCapabilityVersionAction?.(
                                  dlg.id,
                                  'versionDetail',
                                  ver.version,
                                );
                              }}
                            >
                              查看快照
                            </Button>
                            {exportHref ? (
                              <a
                                className="rwb-button rwb-button--sm"
                                download
                                href={exportHref}
                              >
                                导出 ZIP
                              </a>
                            ) : null}
                            {!ver.current && !dlg.builtin ? (
                              <Button
                                size="sm"
                                data-cap-rollback={String(ver.version)}
                                disabled={props.busy}
                                onClick={() =>
                                  props.onCapabilityVersionAction?.(
                                    dlg.id,
                                    'rollback',
                                    ver.version,
                                  )
                                }
                              >
                                回滚
                              </Button>
                            ) : null}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p className="rwb-tool-doc-muted">
                  {dlg.version ? '正在读取或点击「刷新版本」加载不可变版本记录。' : '尚未发布不可变版本。'}
                </p>
              )}

              {dlg.versionDetail && !hideVersionSnapshot ? (
                <div className="rwb-tool-doc-code-card">
                  <div className="rwb-tool-doc-example-head">
                    <span>只读版本快照 v{String(dlg.versionDetail.version || '')}</span>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setHideVersionSnapshot(true)}
                    >
                      收起
                    </Button>
                  </div>
                  <pre className="rwb-tool-doc-code">
                    <code>
                      {String(
                        dlg.versionDetail.instructions ||
                          JSON.stringify(dlg.versionDetail.metadata || {}, null, 2),
                      )}
                    </code>
                  </pre>
                </div>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>
    </GlassModal>
  );
}
