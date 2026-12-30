import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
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
  { value: 'all', label: '全部' },
  { value: 'proposed', label: '待确认' },
  { value: 'confirmed', label: '已生效' },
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
  const [catMenuOpen, setCatMenuOpen] = useState(false);
  const [scopePanelOpen, setScopePanelOpen] = useState(false);
  const catMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!catMenuOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (catMenuRef.current && !catMenuRef.current.contains(e.target as Node)) {
        setCatMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, [catMenuOpen]);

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
    setCatMenuOpen(false);
    setScopePanelOpen(false);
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
            <span>对比提炼</span>
          </Button>
          <Button size="sm" variant="primary" onClick={() => openCreateModal('create')}>
            <ShellIcon name="plus" />
            <span>新建</span>
          </Button>
          <RefreshButton size="sm" iconOnly loading={refreshing} onClick={() => void loadRules({ silent: true })} />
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
        className="rwb-composer-dialog"
        title={createMode === 'propose_from_diff' ? '对比提炼规则' : '新建写作规则'}
        size="md"
        open={createOpen}
        onClose={() => {
          if (!saving) setCreateOpen(false);
        }}
      >
        <div
          className="rwb-composer-wrap"
          onKeyDown={(e) => {
            const ready =
              createMode === 'propose_from_diff'
                ? Boolean(beforeText.trim() && afterText.trim())
                : Boolean(title.trim() && ruleText.trim());
            if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && ready && !saving) {
              e.preventDefault();
              void submitCreate();
            }
          }}
        >
          {formError && <StatusBanner tone="danger">{formError}</StatusBanner>}

          <div className="rwb-composer-canvas">
            <input
              type="text"
              className="rwb-composer-title"
              data-autofocus=""
              aria-label="规则名称"
              placeholder={
                createMode === 'propose_from_diff'
                  ? '规则名称（留空自动命名）'
                  : '规则名称，如：ETF 周报客户版开篇风格'
              }
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
            {createMode === 'create' && (
              <textarea
                className="rwb-composer-body"
                rows={4}
                aria-label="长期规则要求"
                placeholder="例如：先给出本期总量与分项环比变化，再拆解核心贡献与风险提示，避免通用套话开篇…"
                value={ruleText}
                onChange={(e) => setRuleText(e.target.value)}
              />
            )}

            {((sectionScope.trim() && sectionScope.trim() !== '全部章节') || audience.trim()) && (
              <div className="rwb-composer-pills">
                {sectionScope.trim() && sectionScope.trim() !== '全部章节' && (
                  <span className="rwb-composer-pill">
                    <span>章节 · {sectionScope.trim()}</span>
                    <button
                      type="button"
                      className="rwb-composer-pill-x"
                      aria-label="重置适用章节"
                      onClick={() => setSectionScope('全部章节')}
                    >
                      <ShellIcon name="close" />
                    </button>
                  </span>
                )}
                {audience.trim() && (
                  <span className="rwb-composer-pill">
                    <span>读者 · {audience.trim()}</span>
                    <button
                      type="button"
                      className="rwb-composer-pill-x"
                      aria-label="清空目标读者"
                      onClick={() => setAudience('')}
                    >
                      <ShellIcon name="close" />
                    </button>
                  </span>
                )}
              </div>
            )}
          </div>

          {createMode === 'propose_from_diff' && (
            <div className="rwb-composer-panel">
              <div className="rwb-stack-sm">
                <div className="rwb-stack-xs">
                  <span className="rwb-muted-sm">修改前原文（Agent 初稿或旧版）</span>
                  <textarea
                    rows={3}
                    aria-label="修改前原文"
                    placeholder="粘贴修改前的原段落…"
                    value={beforeText}
                    onChange={(e) => setBeforeText(e.target.value)}
                  />
                </div>
                <div className="rwb-stack-xs">
                  <span className="rwb-muted-sm">人工修改后的定稿</span>
                  <textarea
                    rows={3}
                    aria-label="人工修改后的定稿"
                    placeholder="粘贴人工润色后的段落，系统将提炼待确认建议…"
                    value={afterText}
                    onChange={(e) => setAfterText(e.target.value)}
                  />
                </div>
                <small className="rwb-muted-sm">
                  提炼出的建议默认为「待确认」，需点击「确认生效」后才对后续期次生效。
                </small>
              </div>
            </div>
          )}

          {scopePanelOpen && (
            <div className="rwb-composer-panel">
              <div className="rwb-report-form-grid">
                <div className="rwb-stack-xs">
                  <span className="rwb-muted-sm">适用章节</span>
                  <input
                    className="rwb-input"
                    aria-label="适用章节"
                    placeholder="全部章节 / 市场回顾 / 资金流向"
                    value={sectionScope}
                    onChange={(e) => setSectionScope(e.target.value)}
                  />
                </div>
                <div className="rwb-stack-xs">
                  <span className="rwb-muted-sm">目标读者（可选）</span>
                  <input
                    className="rwb-input"
                    aria-label="目标读者"
                    placeholder="内部投研 / 客户周报 / 路演页"
                    value={audience}
                    onChange={(e) => setAudience(e.target.value)}
                  />
                </div>
              </div>
            </div>
          )}

          <footer className="rwb-composer-foot">
            <div className="rwb-composer-tools">
              <div className="rwb-composer-menu-wrap" ref={catMenuRef}>
                <button
                  type="button"
                  className={`rwb-composer-tool${catMenuOpen ? ' is-active' : ''}`}
                  aria-haspopup="menu"
                  aria-expanded={catMenuOpen}
                  onClick={() => setCatMenuOpen((v) => !v)}
                >
                  <span>{CATEGORY_LABELS[category]}</span>
                  <span
                    className={`rwb-composer-chev${catMenuOpen ? ' is-open' : ''}`}
                    aria-hidden="true"
                  >
                    <ShellIcon name="chevronDown" />
                  </span>
                </button>
                {catMenuOpen && (
                  <div className="rwb-composer-menu" role="menu" aria-label="规则类别">
                    {(Object.entries(CATEGORY_LABELS) as Array<[StyleRuleItem['category'], string]>).map(
                      ([k, label]) => (
                        <button
                          key={k}
                          type="button"
                          role="menuitemradio"
                          aria-checked={category === k}
                          className={`rwb-composer-menu-opt${category === k ? ' is-active' : ''}`}
                          onClick={() => {
                            setCategory(k);
                            setCatMenuOpen(false);
                          }}
                        >
                          {label}
                        </button>
                      ),
                    )}
                  </div>
                )}
              </div>

              <span className="rwb-composer-sep" aria-hidden="true" />

              <button
                type="button"
                className={`rwb-composer-tool${createMode === 'propose_from_diff' ? ' is-active' : ''}`}
                onClick={() => {
                  setCreateMode((m) => (m === 'create' ? 'propose_from_diff' : 'create'));
                  setFormError('');
                }}
              >
                <ShellIcon name="sparkle" />
                <span>对比提炼</span>
              </button>

              <button
                type="button"
                className={`rwb-composer-tool rwb-composer-tool-icon${
                  scopePanelOpen || Boolean(audience.trim()) || sectionScope.trim() !== '全部章节'
                    ? ' is-active'
                    : ''
                }`}
                aria-label="适用范围与读者"
                data-tooltip="适用章节与目标读者"
                onClick={() => setScopePanelOpen((v) => !v)}
              >
                <ShellIcon name="more" />
              </button>
            </div>

            <div className="rwb-composer-actions">
              <Button
                size="sm"
                variant="primary"
                pending={saving}
                disabled={
                  createMode === 'propose_from_diff'
                    ? !beforeText.trim() || !afterText.trim()
                    : !title.trim() || !ruleText.trim()
                }
                onClick={() => void submitCreate()}
              >
                <span>{createMode === 'propose_from_diff' ? '提炼' : '保存'}</span>
                {!saving &&
                (createMode === 'propose_from_diff'
                  ? Boolean(beforeText.trim() && afterText.trim())
                  : Boolean(title.trim() && ruleText.trim())) ? (
                  <kbd className="rwb-composer-kbd">⌘↵</kbd>
                ) : null}
              </Button>
            </div>
          </footer>
        </div>
      </GlassModal>
    </div>
  );
}
