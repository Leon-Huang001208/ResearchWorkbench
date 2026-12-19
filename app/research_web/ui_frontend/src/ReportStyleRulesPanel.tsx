import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { reportRequest, type StyleRuleItem } from './report-editor-api';

const STATUS_OPTIONS = [
  { value: 'all', label: '全部规则' },
  { value: 'proposed', label: '待确认建议' },
  { value: 'confirmed', label: '已生效规则' },
  { value: 'archived', label: '已归档' },
] as const;

const CATEGORY_LABELS: Record<StyleRuleItem['category'], string> = {
  writing: '写作风格',
  structure: '结构规则',
  data: '数据口径',
  visual: '版式视觉',
  analysis: '分析框架',
};

const STATUS_META: Record<StyleRuleItem['status'], { label: string; tone: 'warning' | 'success' | 'neutral' }> = {
  proposed: { label: '待确认', tone: 'warning' },
  confirmed: { label: '已生效', tone: 'success' },
  archived: { label: '已归档', tone: 'neutral' },
};

export function ReportStyleRulesPanel({ base }: { base: string }) {
  const api = base + '/api/research';
  const [items, setItems] = useState<StyleRuleItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [categoryFilter, setCategoryFilter] = useState('all');

  // Create / propose modal state
  const [createOpen, setCreateOpen] = useState(false);
  const [createMode, setCreateMode] = useState<'create' | 'propose_from_diff'>('create');
  const [title, setTitle] = useState('');
  const [category, setCategory] = useState<StyleRuleItem['category']>('writing');
  const [audience, setAudience] = useState('');
  const [sectionScope, setSectionScope] = useState('全部章节');
  const [ruleText, setRuleText] = useState('');
  const [beforeText, setBeforeText] = useState('');
  const [afterText, setAfterText] = useState('');
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState('');

  const loadRules = useCallback(
    async ({ silent = false }: { silent?: boolean } = {}) => {
      if (silent) setRefreshing(true);
      else setLoading(true);
      setError('');
      try {
        const res = await reportRequest<{ items: StyleRuleItem[] }>(api + '/report-style-rules');
        setItems(res.items || []);
      } catch (err) {
        setError((err as Error).message || '读取写作风格与规则库失败');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [api],
  );

  useEffect(() => {
    void loadRules();
  }, [loadRules]);

  const visible = useMemo(
    () =>
      items.filter((row) => {
        if (statusFilter !== 'all' && row.status !== statusFilter) return false;
        if (categoryFilter !== 'all' && row.category !== categoryFilter) return false;
        return true;
      }),
    [items, statusFilter, categoryFilter],
  );

  function openCreateModal(initialMode: 'create' | 'propose_from_diff') {
    setCreateMode(initialMode);
    setTitle('');
    setCategory('writing');
    setAudience('');
    setSectionScope('全部章节');
    setRuleText('');
    setBeforeText('');
    setAfterText('');
    setFormError('');
    setCreateOpen(true);
  }

  async function submitCreate() {
    setSaving(true);
    setFormError('');
    try {
      const created = await reportRequest<StyleRuleItem>(api + '/report-style-rules', {
        method: 'POST',
        body: JSON.stringify({
          mode: createMode,
          title: title.trim(),
          category,
          audience: audience.trim(),
          section_scope: sectionScope.trim() || '全部章节',
          rule_text: ruleText.trim(),
          before_text: beforeText.trim(),
          after_text: afterText.trim(),
          source_kind: createMode === 'propose_from_diff' ? 'manual_edit' : 'custom',
          status: createMode === 'propose_from_diff' ? 'proposed' : 'confirmed',
        }),
      });
      setCreateOpen(false);
      notifyToast(
        created.status === 'proposed'
          ? `已提炼待确认建议「${created.title}」，确认后将对后续期次生效`
          : `已保存并生效规则「${created.title}」`,
        { tone: 'success' },
      );
      await loadRules({ silent: true });
    } catch (err) {
      setFormError((err as Error).message || '保存规则失败');
    } finally {
      setSaving(false);
    }
  }

  async function setRuleStatus(rule: StyleRuleItem, nextStatus: StyleRuleItem['status']) {
    try {
      await reportRequest<StyleRuleItem>(
        api + '/report-style-rules/' + encodeURIComponent(rule.id),
        {
          method: 'PATCH',
          body: JSON.stringify({ status: nextStatus }),
        },
      );
      notifyToast(
        nextStatus === 'confirmed'
          ? `规则「${rule.title}」已确认生效，将在后续智能更新与外部 Agent 改稿时自动带入`
          : `规则「${rule.title}」状态已更新`,
        { tone: 'success' },
      );
      await loadRules({ silent: true });
    } catch (err) {
      notifyToast((err as Error).message || '更新规则状态失败', { tone: 'error' });
    }
  }

  async function removeRule(rule: StyleRuleItem) {
    try {
      await reportRequest(api + '/report-style-rules/' + encodeURIComponent(rule.id), {
        method: 'DELETE',
      });
      notifyToast(`已删除规则「${rule.title}」`, { tone: 'info' });
      await loadRules({ silent: true });
    } catch (err) {
      notifyToast((err as Error).message || '删除规则失败', { tone: 'error' });
    }
  }

  return (
    <div className="rwb-stack-md" data-report-style-rules="">
      <div className="rwb-report-toolbar">
        <div className="rwb-action-row">
          <SegmentedControl
            label="规则状态"
            hideLegend
            size="sm"
            value={statusFilter}
            options={STATUS_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
            onChange={setStatusFilter}
          />
          <Select
            aria-label="按类别筛选规则"
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
          >
            <option value="all">全部类别</option>
            {Object.entries(CATEGORY_LABELS).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </Select>
        </div>
        <div className="rwb-action-row">
          <Button size="sm" variant="ghost" onClick={() => openCreateModal('propose_from_diff')}>
            <ShellIcon name="sparkle" />
            <span>从修改对比提炼</span>
          </Button>
          <Button size="sm" variant="primary" onClick={() => openCreateModal('create')}>
            <ShellIcon name="plus" />
            <span>新建长期规则</span>
          </Button>
          <RefreshButton loading={refreshing} onClick={() => void loadRules({ silent: true })} />
        </div>
      </div>

      {error && <StatusBanner tone="danger">{error}</StatusBanner>}

      {loading && !items.length ? (
        <StateView variant="loading" layout="feed" title="正在读取风格与长期规则" />
      ) : !visible.length ? (
        <StateView variant="empty" title="暂无写作风格或长期规则">
          <p className="rwb-muted-sm">
            可直接新建面向不同读者与章节的写作规则，或比较初稿与人工定稿自动提炼偏好建议（确认后对后续期次生效）。
          </p>
        </StateView>
      ) : (
        <div className="rwb-smart-tpl-grid">
          {visible.map((rule) => {
            const meta = STATUS_META[rule.status];
            return (
              <div key={rule.id} className="rwb-smart-tpl-card">
                <div className="rwb-smart-tpl-head">
                  <strong>{rule.title}</strong>
                  <div className="rwb-action-row">
                    <Badge size="sm" tone={meta.tone}>
                      {meta.label}
                    </Badge>
                    <Badge size="sm" tone="neutral">
                      {CATEGORY_LABELS[rule.category]}
                    </Badge>
                  </div>
                </div>
                <p className="rwb-muted-sm">{rule.rule_text}</p>
                <div className="rwb-smart-tpl-meta">
                  <small>适用章节：{rule.section_scope || '全部章节'}</small>
                  {rule.audience && <small> · 读者：{rule.audience}</small>}
                </div>
                {rule.source_diff && (
                  <details className="rwb-report-advanced">
                    <summary>查看修改前后对比依据</summary>
                    <div className="rwb-stack-xs">
                      <small>修改前：{rule.source_diff.before.slice(0, 180)}</small>
                      <small>修改后：{rule.source_diff.after.slice(0, 180)}</small>
                    </div>
                  </details>
                )}
                <div className="rwb-action-row">
                  {rule.status !== 'confirmed' && (
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={() => void setRuleStatus(rule, 'confirmed')}
                    >
                      确认生效
                    </Button>
                  )}
                  {rule.status === 'confirmed' && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => void setRuleStatus(rule, 'archived')}
                    >
                      归档停用
                    </Button>
                  )}
                  <Button size="sm" variant="ghost" onClick={() => void removeRule(rule)}>
                    删除
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <GlassModal
        title={createMode === 'propose_from_diff' ? '从人工修改提炼规则建议' : '新建写作风格与长期规则'}
        size="lg"
        open={createOpen}
        onClose={() => {
          if (!saving) setCreateOpen(false);
        }}
        footer={
          <>
            <Button disabled={saving} onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button variant="primary" pending={saving} onClick={() => void submitCreate()}>
              {createMode === 'propose_from_diff' ? '生成待确认建议' : '保存并生效'}
            </Button>
          </>
        }
      >
        <div className="rwb-stack-sm rwb-report-form">
          <SegmentedControl
            label="创建方式"
            hideLegend
            size="sm"
            value={createMode}
            options={[
              { value: 'create', label: '手动编写规则' },
              { value: 'propose_from_diff', label: '对比初稿与人工稿提炼' },
            ]}
            onChange={(v) => setCreateMode(v as 'create' | 'propose_from_diff')}
          />
          {formError && <StatusBanner tone="danger">{formError}</StatusBanner>}
          <div className="rwb-report-form-grid">
            <label>
              规则名称
              <input
                className="rwb-input"
                placeholder={createMode === 'propose_from_diff' ? '留空自动命名' : '例如：ETF周报客户版开篇风格'}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </label>
            <label>
              规则类别
              <Select
                value={category}
                onChange={(e) => setCategory(e.target.value as StyleRuleItem['category'])}
              >
                {Object.entries(CATEGORY_LABELS).map(([k, label]) => (
                  <option key={k} value={k}>
                    {label}
                  </option>
                ))}
              </Select>
            </label>
          </div>
          <div className="rwb-report-form-grid">
            <label>
              适用章节
              <input
                className="rwb-input"
                placeholder="例如：全部章节 / A股市场回顾 / 资金流向"
                value={sectionScope}
                onChange={(e) => setSectionScope(e.target.value)}
              />
            </label>
            <label>
              目标读者（可选）
              <input
                className="rwb-input"
                placeholder="例如：内部投研 / 客户周报 / 路演页"
                value={audience}
                onChange={(e) => setAudience(e.target.value)}
              />
            </label>
          </div>

          {createMode === 'propose_from_diff' ? (
            <>
              <label>
                修改前原文（Agent 初稿或旧版）
                <textarea
                  rows={3}
                  placeholder="粘贴修改前的原段落"
                  value={beforeText}
                  onChange={(e) => setBeforeText(e.target.value)}
                />
              </label>
              <label>
                人工修改后的定稿
                <textarea
                  rows={3}
                  placeholder="粘贴人工润色后的段落，系统将提炼待确认建议"
                  value={afterText}
                  onChange={(e) => setAfterText(e.target.value)}
                />
              </label>
              <small className="rwb-muted-sm">
                按长期规则约定，提炼出的建议默认为「待确认」，需你明确点击「确认生效」后才对后续期次生效。
              </small>
            </>
          ) : (
            <label>
              长期规则要求
              <textarea
                rows={4}
                placeholder="例如：先给出本期总量与分项环比变化，再拆解核心贡献与风险提示，避免通用套话开篇。"
                value={ruleText}
                onChange={(e) => setRuleText(e.target.value)}
              />
            </label>
          )}
        </div>
      </GlassModal>
    </div>
  );
}
