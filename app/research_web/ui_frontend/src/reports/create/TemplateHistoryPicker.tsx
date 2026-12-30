import { Field, StateView, StatusBanner, TightSelect } from '../../components';
import type { Period, SmartTemplateItem } from '../../report-editor-api';
import type { ReportProjectSummary, SharedTemplateItem } from '../../workspace-types';

export type TemplateSourceKind = 'project' | 'smart' | 'shared';

export interface PresetTemplateData {
  id: string;
  title: string;
  content: string;
}

export interface TemplateSourcePickerProps {
  templateKind: TemplateSourceKind;
  availableProjects: ReportProjectSummary[];
  smartTemplates: SmartTemplateItem[];
  sharedTemplates: SharedTemplateItem[];
  presetTemplate: PresetTemplateData | null;
  templatesLoading: boolean;
  templatesError: string;
  workflowId: string;
  selectedSmartTemplateId: string;
  selectedTemplateId: string;
  title: string;
  period: string;
  audience: string;
  prompt: string;
  hideCoreFields?: boolean;
  onWorkflowIdChange: (value: string) => void;
  onSelectSmartTemplate: (id: string) => void;
  onSelectSharedTemplate: (id: string) => void;
  onTitleChange: (value: string) => void;
  onPeriodChange: (value: string) => void;
  onAudienceChange: (value: string) => void;
  onPromptChange: (value: string) => void;
}

export function TemplateSourcePicker({
  templateKind,
  availableProjects,
  smartTemplates,
  sharedTemplates,
  presetTemplate,
  templatesLoading,
  templatesError,
  workflowId,
  selectedSmartTemplateId,
  selectedTemplateId,
  title,
  period,
  audience,
  prompt,
  hideCoreFields,
  onWorkflowIdChange,
  onSelectSmartTemplate,
  onSelectSharedTemplate,
  onTitleChange,
  onPeriodChange,
  onAudienceChange,
  onPromptChange,
}: TemplateSourcePickerProps) {
  return (
    <div className="rwb-stack-sm" data-template-source-picker="">
      {templateKind === 'project' ? (
        !availableProjects.length ? (
          <StateView
            variant="empty"
            title="暂无固定报告项目模板"
            action={<a href="#/reports?view=workflows">前往固定报告</a>}
          />
        ) : (
          <Field label="项目模板" required>
            {() => (
              <TightSelect
                name="tpl_project"
                label="项目模板"
                value={workflowId}
                options={[
                  ['', '请选择项目'] as [string, string],
                  ...availableProjects.map((p): [string, string] => [
                    p.id,
                    `${p.name}（v${p.currentVersion}）`,
                  ]),
                ]}
                onChange={onWorkflowIdChange}
              />
            )}
          </Field>
        )
      ) : templateKind === 'smart' ? (
        <>
          {templatesError && <StatusBanner tone="warning">{templatesError}</StatusBanner>}
          {templatesLoading && !smartTemplates.length ? (
            <StateView variant="loading" layout="feed" title="正在读取智能模板" />
          ) : !smartTemplates.length ? (
            <StateView
              variant="empty"
              title="暂无智能模板"
              action={<a href="#/reports?view=templates">前往模板库提取</a>}
            />
          ) : (
            <div className={hideCoreFields ? 'rwb-stack-sm' : 'rwb-report-form-grid'}>
              <Field label="智能模板" required>
                {() => (
                  <TightSelect
                    name="tpl_smart"
                    label="智能模板"
                    value={selectedSmartTemplateId}
                    options={smartTemplates.map((t): [string, string] => [
                      t.id,
                      `${t.name}（${t.sections.length} 节）`,
                    ])}
                    onChange={onSelectSmartTemplate}
                  />
                )}
              </Field>
              {!hideCoreFields ? (
                <Field label="报告标题">
                  {(attrs) => (
                    <input
                      {...attrs}
                      placeholder="默认沿用模板名"
                      maxLength={160}
                      value={title}
                      onChange={(e) => onTitleChange(e.target.value)}
                    />
                  )}
                </Field>
              ) : null}
            </div>
          )}
        </>
      ) : (
        <>
          {templatesError && <StatusBanner tone="warning">{templatesError}</StatusBanner>}
          {templatesLoading && !sharedTemplates.length && !presetTemplate ? (
            <StateView variant="loading" layout="feed" title="正在读取团队模板" />
          ) : !sharedTemplates.length && !presetTemplate ? (
            <StateView
              variant="empty"
              title="暂无团队模板"
              action={<a href="#/reports?view=templates">查看模板库</a>}
            />
          ) : (
            <div className={hideCoreFields ? 'rwb-stack-sm' : 'rwb-report-form-grid'}>
              <Field label="团队模板" required>
                {() => (
                  <TightSelect
                    name="tpl_shared"
                    label="团队模板"
                    value={selectedTemplateId}
                    options={[
                      ...(presetTemplate
                        ? ([[presetTemplate.id, presetTemplate.title]] as Array<[string, string]>)
                        : []),
                      ...sharedTemplates
                        .filter((t) => t.id !== presetTemplate?.id)
                        .map((t): [string, string] => [
                          t.id,
                          t.category ? `${t.title} · ${t.category}` : t.title,
                        ]),
                    ]}
                    onChange={onSelectSharedTemplate}
                  />
                )}
              </Field>
              {!hideCoreFields ? (
                <Field label="报告标题">
                  {(attrs) => (
                    <input
                      {...attrs}
                      placeholder="默认沿用模板名"
                      maxLength={160}
                      value={title}
                      onChange={(e) => onTitleChange(e.target.value)}
                    />
                  )}
                </Field>
              ) : null}
            </div>
          )}
        </>
      )}

      {!hideCoreFields ? (
        <>
          <div className="rwb-report-form-grid">
            <Field label="报告期" required>
              {(attrs) => (
                <input
                  {...attrs}
                  value={period}
                  maxLength={80}
                  onChange={(e) => onPeriodChange(e.target.value)}
                />
              )}
            </Field>
            <Field label="目标读者">
              {(attrs) => (
                <input
                  {...attrs}
                  placeholder="可选"
                  maxLength={120}
                  value={audience}
                  onChange={(e) => onAudienceChange(e.target.value)}
                />
              )}
            </Field>
          </div>
          <Field label="补充要求">
            {(attrs) => (
              <textarea
                {...attrs}
                className="rwb-re-well-area"
                rows={2}
                maxLength={4000}
                placeholder="如 重点突出资金流向和行业轮动（可选）"
                value={prompt}
                onChange={(e) => onPromptChange(e.target.value)}
              />
            )}
          </Field>
        </>
      ) : null}
    </div>
  );
}

export interface HistoryPeriodPickerProps {
  availableProjects: ReportProjectSummary[];
  reusableRuns: Period[];
  workflowId: string;
  sourceRunId: string;
  period: string;
  prompt: string;
  hideCoreFields?: boolean;
  onWorkflowIdChange: (value: string) => void;
  onSourceRunIdChange: (value: string) => void;
  onPeriodChange: (value: string) => void;
  onPromptChange: (value: string) => void;
}

export function HistoryPeriodPicker({
  availableProjects,
  reusableRuns,
  workflowId,
  sourceRunId,
  period,
  prompt,
  hideCoreFields,
  onWorkflowIdChange,
  onSourceRunIdChange,
  onPeriodChange,
  onPromptChange,
}: HistoryPeriodPickerProps) {
  return (
    <div className="rwb-stack-sm" data-history-period-picker="">
      {!availableProjects.length ? (
        <StateView
          variant="empty"
          title="暂无可更新的报告项目"
          action={<a href="#/reports?view=workflows">查看固定报告</a>}
        />
      ) : (
        <>
          <div className="rwb-report-form-grid">
            <Field label="报告项目" required>
              {() => (
                <TightSelect
                  name="hist_workflow"
                  label="报告项目"
                  value={workflowId}
                  options={availableProjects.map((p): [string, string] => [p.id, p.name])}
                  onChange={onWorkflowIdChange}
                />
              )}
            </Field>
            {hideCoreFields ? (
              <Field label="来源历史期次" required>
                {() => (
                  <TightSelect
                    name="hist_source_run"
                    label="来源历史期次"
                    value={sourceRunId}
                    options={
                      reusableRuns.length
                        ? reusableRuns.map((r): [string, string] => [
                            r.id,
                            `${r.period || new Date(r.updated * 1000).toLocaleDateString('sv-SE')} · ${r.final === 'finalized' ? '已定稿' : r.status}`,
                          ])
                        : [['', '暂无可续写的 Office 历史稿']]
                    }
                    onChange={onSourceRunIdChange}
                  />
                )}
              </Field>
            ) : (
              <Field label="新报告期" required>
                {(attrs) => (
                  <input
                    {...attrs}
                    value={period}
                    maxLength={80}
                    onChange={(e) => onPeriodChange(e.target.value)}
                  />
                )}
              </Field>
            )}
          </div>
          {!hideCoreFields ? (
            <>
              <Field label="来源历史期次" required>
                {() => (
                  <TightSelect
                    name="hist_source_run"
                    label="来源历史期次"
                    value={sourceRunId}
                    options={
                      reusableRuns.length
                        ? reusableRuns.map((r): [string, string] => [
                            r.id,
                            `${r.period || new Date(r.updated * 1000).toLocaleDateString('sv-SE')} · ${r.final === 'finalized' ? '已定稿' : r.status}`,
                          ])
                        : [['', '暂无可续写的 Office 历史稿']]
                    }
                    onChange={onSourceRunIdChange}
                  />
                )}
              </Field>
              <Field label="本期更新重点">
                {(attrs) => (
                  <textarea
                    {...attrs}
                    className="rwb-re-well-area"
                    rows={2}
                    maxLength={4000}
                    placeholder="如 沿用上期版式，更新本周数据与判断（可选）"
                    value={prompt}
                    onChange={(e) => onPromptChange(e.target.value)}
                  />
                )}
              </Field>
            </>
          ) : null}
        </>
      )}
    </div>
  );
}
