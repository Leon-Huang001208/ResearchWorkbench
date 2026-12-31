import React from 'react';
import { Button, Field, Select, StatusBanner } from '../components';
import type { OverlaysHostProps } from '../workspace-types';

type ScenarioPanelState = NonNullable<OverlaysHostProps['scenarioPanel']>;
type ScenarioItem = ScenarioPanelState['items'][number];

export function ScenarioOverviewSection({
  scenario,
  options,
  selectedItem,
  locked,
  onFieldChange,
  onClearQuery,
  onIndependent,
}: {
  scenario: ScenarioPanelState;
  options: ScenarioItem[];
  selectedItem: ScenarioItem | null;
  locked: boolean;
  onFieldChange?: OverlaysHostProps['onScenarioFieldChange'];
  onClearQuery: () => void;
  onIndependent?: () => void;
}) {
  return (
    <>
      <Field id="scenario-scenario" label="场景">
        {(attrs) => (
          <Select
            {...attrs}
            data-scenario-field="scenario"
            disabled={locked}
            value={scenario.selectedId}
            onChange={(e) => onFieldChange?.('scenario', e.currentTarget.value)}
          >
            <option value="">选择一个场景</option>
            {options.map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
                {x.capabilities.some((c) => !c.available) ? ' · 能力不可用' : ''}
              </option>
            ))}
          </Select>
        )}
      </Field>

      {!options.length ? (
        <div className="rwb-scenario-empty">
          <p className="muted">没有匹配的场景。</p>
          {scenario.query && !locked ? (
            <Button size="sm" onClick={onClearQuery}>
              清空搜索
            </Button>
          ) : null}
        </div>
      ) : null}

      {selectedItem ? (
        <section className="rwb-scenario-overview">
          <h3>{selectedItem.name}</h3>
          <p>{selectedItem.coverage.join('；')}</p>
          <ol>
            {selectedItem.steps.map((step, idx) => (
              <li key={`step-${idx}`}>{step}</li>
            ))}
          </ol>
          <p className="small">
            当前能力：
            {selectedItem.capabilities
              .map((c) =>
                c.available
                  ? `${c.id} v${c.version || ''} · ${c.executionStatus || '待核验'}`
                  : c.code || '不可用',
              )
              .join('；')}
          </p>
          {selectedItem.examples[0] ? (
            <p className="small muted">示例：{selectedItem.examples[0].question}</p>
          ) : null}
          <p className="small muted">输出：{selectedItem.expectedArtifacts.join('；')}</p>
        </section>
      ) : null}

      {selectedItem?.subjectKinds &&
      !selectedItem.subjectKinds.includes(scenario.inputs.subjectKind) ? (
        <StatusBanner
          tone="warning"
          actions={
            <Button size="sm" data-scenario-action="independent" onClick={onIndependent}>
              另行填写独立行业身份
            </Button>
          }
        >
          当前证券不是行业身份，尚无可核验的行业关联。
        </StatusBanner>
      ) : null}
    </>
  );
}

export function ScenarioInputsFieldset({
  scenario,
  selectedItem,
  locked,
  onFieldChange,
}: {
  scenario: ScenarioPanelState;
  selectedItem: ScenarioItem | null;
  locked: boolean;
  onFieldChange?: OverlaysHostProps['onScenarioFieldChange'];
}) {
  const isOwnedCompanyOrPrep = ['owned-company-evidence', 'owned-research-prep'].includes(
    scenario.selectedId,
  );
  const isOwnedNewsOrPrep = ['owned-news-evidence', 'owned-research-prep'].includes(
    scenario.selectedId,
  );

  return (
    <fieldset disabled={locked} className="rwb-overlay-fieldset">
      <legend>冻结研究输入</legend>

      {isOwnedCompanyOrPrep ? (
        <>
          <Field id="scenario-question-preset" label="固定问题预置">
            {(attrs) => (
              <Select
                {...attrs}
                data-scenario-field="question_preset"
                value={scenario.inputs.questionPreset || ''}
                onChange={(e) => onFieldChange?.('question_preset', e.currentTarget.value)}
              >
                <option value="">使用原研究问题</option>
                {scenario.selectedId === 'owned-company-evidence' ? (
                  <>
                    <option value="company_one_pager">公司简报问题</option>
                    <option value="fundamental_analysis">基本面核验问题</option>
                  </>
                ) : (
                  <option value="research_outline">调研提纲问题</option>
                )}
              </Select>
            )}
          </Field>
          {scenario.inputs.questionPreset ? (
            <Field id="scenario-preset-query" label="预置研究问题">
              {(attrs) => (
                <input
                  {...attrs}
                  type="text"
                  data-scenario-field="preset_query"
                  value={scenario.inputs.presetQuery || ''}
                  onChange={(e) => onFieldChange?.('preset_query', e.currentTarget.value)}
                />
              )}
            </Field>
          ) : null}
        </>
      ) : null}

      {isOwnedNewsOrPrep ? (
        <Field id="scenario-cutoff-at" label="资料截止时刻（含时区）">
          {(attrs) => (
            <input
              {...attrs}
              type="text"
              data-scenario-field="cutoff_at"
              placeholder="YYYY-MM-DDTHH:mm:ss+08:00"
              value={scenario.inputs.cutoffAt || ''}
              onChange={(e) => onFieldChange?.('cutoff_at', e.currentTarget.value)}
            />
          )}
        </Field>
      ) : null}

      <Field id="scenario-kind" label="标的类型">
        {(attrs) => (
          <Select
            {...attrs}
            data-scenario-field="kind"
            disabled={locked || Boolean(scenario.observationLocked)}
            value={scenario.inputs.subjectKind}
            onChange={(e) => onFieldChange?.('kind', e.currentTarget.value)}
          >
            <option value="stock">证券</option>
            <option value="industry">行业分类</option>
            <option value="topic">独立主题</option>
          </Select>
        )}
      </Field>

      <Field id="scenario-identity" label="规范身份">
        {(attrs) => (
          <input
            {...attrs}
            data-scenario-field="identity"
            placeholder="600600.SH / SW:801080 / 主题"
            readOnly={Boolean(scenario.observationLocked)}
            value={scenario.inputs.subjectIdentity}
            onChange={(e) => onFieldChange?.('identity', e.currentTarget.value)}
          />
        )}
      </Field>

      <Field id="scenario-as_of" label="研究截止" required>
        {(attrs) => (
          <input
            {...attrs}
            type="date"
            data-scenario-field="as_of"
            required
            value={scenario.inputs.asOf}
            onChange={(e) => onFieldChange?.('as_of', e.currentTarget.value)}
          />
        )}
      </Field>

      {selectedItem?.requiredInputs.includes('window_start') ? (
        <Field id="scenario-window_start" label="历史起点" required>
          {(attrs) => (
            <input
              {...attrs}
              type="date"
              data-scenario-field="window_start"
              required
              value={scenario.inputs.windowStart || ''}
              onChange={(e) => onFieldChange?.('window_start', e.currentTarget.value)}
            />
          )}
        </Field>
      ) : null}

      <Field id="scenario-question" label="研究问题">
        {(attrs) => (
          <textarea
            {...attrs}
            rows={4}
            maxLength={6000}
            data-scenario-field="question"
            required={!scenario.inputs.questionPreset}
            value={scenario.inputs.question}
            onChange={(e) => onFieldChange?.('question', e.currentTarget.value)}
          />
        )}
      </Field>

      {scenario.materialSessions &&
      scenario.materialSessions.length > 0 &&
      !scenario.observationLocked ? (
        <Field id="scenario-source-session" label="选择本人已有材料的原会话">
          {(attrs) => (
            <Select
              {...attrs}
              data-scenario-field="source_session"
              value={scenario.sourceSession || ''}
              onChange={(e) => onFieldChange?.('source_session', e.currentTarget.value)}
            >
              <option value="">选择一个原会话</option>
              {scenario.materialSessions?.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.title || m.id}
                </option>
              ))}
            </Select>
          )}
        </Field>
      ) : null}

      {scenario.datasets && scenario.datasets.length > 0 ? (
        <div className="rwb-scenario-materials">
          <span className="small muted">已取得资料（仅勾选项）</span>
          {scenario.datasets.map((ds) => {
            const checked = scenario.inputs.materialIds.includes(ds.datasetId);
            return (
              <label key={ds.datasetId} className="check-label">
                <input
                  type="checkbox"
                  name="scenario-material"
                  data-scenario-field="material_ids"
                  value={ds.datasetId}
                  checked={checked}
                  onChange={(e) => {
                    const next = e.currentTarget.checked
                      ? [...scenario.inputs.materialIds, ds.datasetId]
                      : scenario.inputs.materialIds.filter((id) => id !== ds.datasetId);
                    onFieldChange?.('material_ids', next);
                  }}
                />
                <span>
                  {ds.label} · {ds.asOf || '日期未提供'}
                </span>
              </label>
            );
          })}
        </div>
      ) : (
        <p className="muted small">
          当前没有已选快照，将保留资料缺口。原输入附件仍保留在原草稿。
        </p>
      )}

      {scenario.materialMode === 'sources' && scenario.sourceItems ? (
        <div className="rwb-scenario-sources">
          {scenario.sourceError ? (
            <StatusBanner tone="danger">{scenario.sourceError}</StatusBanner>
          ) : null}
          {scenario.sourceItems.map((src) => {
            const checked = (scenario.sourceIds || []).includes(src.key);
            return (
              <label key={src.key} className="check-label">
                <input
                  type="checkbox"
                  name="scenario-source"
                  data-scenario-field="source_ids"
                  value={src.key}
                  checked={checked}
                  disabled={locked || (!src.selectable && !checked)}
                  onChange={(e) => {
                    const current = scenario.sourceIds || [];
                    const next = e.currentTarget.checked
                      ? [...current, src.key]
                      : current.filter((k) => k !== src.key);
                    onFieldChange?.('source_ids', next);
                  }}
                />
                <span>{src.label}</span>
              </label>
            );
          })}
        </div>
      ) : null}
    </fieldset>
  );
}

export function ScenarioResultSection({ scenario }: { scenario: ScenarioPanelState }) {
  return (
    <>
      {scenario.previewSummary ? (
        <StatusBanner tone={scenario.previewBlocked ? 'warning' : 'info'}>
          {scenario.previewSummary}
        </StatusBanner>
      ) : scenario.stale ? (
        <StatusBanner tone="warning">
          参数或材料已变化，资格预览失效；请重新预览。输入已保留。
        </StatusBanner>
      ) : null}

      {scenario.resultState ? (
        <section className="rwb-scenario-frozen">
          <h3>
            {scenario.resultState === 'prepared' ? '已准备草稿' : '准备状态待确认'}
          </h3>
          {scenario.resultAsOf || scenario.resultIdentity ? (
            <p className="small">
              截止 {scenario.resultAsOf || '—'} · {scenario.resultIdentity || '—'}
            </p>
          ) : null}
          {scenario.resultRequirements?.length ? (
            <ul>
              {scenario.resultRequirements.map((req, idx) => (
                <li key={`req-${idx}`}>{req}</li>
              ))}
            </ul>
          ) : null}
        </section>
      ) : null}
    </>
  );
}
