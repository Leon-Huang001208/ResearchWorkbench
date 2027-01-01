import { lazy, useCallback, useEffect, useState } from 'react';
import { Button, StatusBanner, notifyToast } from './components';
import { ShellIcon } from './icons';
import { LogicEntitiesView } from './LogicEntitiesView';
import { LogicIntakeDrawer } from './LogicIntakeDrawer';
import { LogicPulseView } from './LogicPulseView';
import { LogicThemesView } from './LogicThemesView';
import { consumeLogicIntakeHandoff, createLogicClaim, createLogicTheme, fetchLogicThemes } from './logic-api';
import type { LogicIntakeHandoffPayload, LogicSubView, LogicThemeSummary } from './logic-types';
import { DomainLazyPane, DomainModuleShell, domainFetchJson } from './vibe/DomainModuleShell';
import './styles/logic-os.css';

const LazyKnowledgeGraphWorkspace = lazy(() => import('./rsi600/KnowledgeGraphWorkspace'));

export interface LogicWorkspaceProps {
  subView: 'pulse' | 'themes' | 'entities';
  themeSlug?: string | null;
  themeTab?: string | null;
  entityId?: string | null;
  entityTab?: string | null;
  entityStageFilter?: string | null;
  onNavigate?: (hash: string) => void;
}

const LEGACY_SANDBOX_KEY = 'rwb.living.thesis.sandbox.v1';
const LEGACY_MIGRATED_KEY = 'rwb.logic.thesis_sandbox_migrated.v1';

interface LegacyThesisDraft {
  id: string;
  name: string;
  coreThesis?: string;
  killSwitch?: string;
  indicators?: Array<{
    name?: string;
    current?: string;
    threshold?: string;
    status?: string;
  }>;
}

function readLegacySandboxDrafts(): LegacyThesisDraft[] {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return [];
    if (window.localStorage.getItem(LEGACY_MIGRATED_KEY) === 'done') return [];
    const raw = window.localStorage.getItem(LEGACY_SANDBOX_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is LegacyThesisDraft =>
        Boolean(item && typeof item === 'object' && typeof item.name === 'string' && item.name.trim()),
    );
  } catch {
    return [];
  }
}

const SUBVIEW_HEADING: Record<LogicSubView, { title: string; subtitle: string }> = {
  pulse: {
    title: '今日裁决',
    subtitle: '主动推送到期证伪、排雷变动、跨源冲突、观察池唤醒与未来 90 天硬事件窗口',
  },
  themes: {
    title: '主线图谱',
    subtitle: '慢变量产业与宏观框架：锁定 Beta 周期、估值主锚与禁锚、全球前瞻映射及标的纯度',
  },
  entities: {
    title: '标的库',
    subtitle: '统一生命周期管理：跨界观察池隔离、在研跟踪、真核心底仓、双层排雷与七维共振双向同步',
  },
};

export function LogicWorkspace({
  subView = 'pulse',
  themeSlug = null,
  themeTab = null,
  entityId = null,
  entityTab = null,
  entityStageFilter = null,
  onNavigate,
}: LogicWorkspaceProps) {
  const [themesCache, setThemesCache] = useState<LogicThemeSummary[]>([]);
  const [refreshTick, setRefreshTick] = useState(0);
  const [intakeState, setIntakeState] = useState<{
    open: boolean;
    batchId: string | null;
    themeSlug: string | null;
    symbol: string | null;
    handoffDraft: LogicIntakeHandoffPayload | null;
  }>({
    open: false,
    batchId: null,
    themeSlug: null,
    symbol: null,
    handoffDraft: null,
  });

  const [legacyDrafts, setLegacyDrafts] = useState<LegacyThesisDraft[]>(() => readLegacySandboxDrafts());
  const [migratingLegacy, setMigratingLegacy] = useState(false);

  const navigate = useCallback(
    (hash: string) => {
      if (onNavigate) {
        onNavigate(hash);
      } else if (typeof window !== 'undefined') {
        window.location.hash = hash;
      }
    },
    [onNavigate],
  );

  // Preload themes list once so IntakeDrawer / PulseView / EntitiesView modals always have theme options
  useEffect(() => {
    const controller = new AbortController();
    void fetchLogicThemes({}, controller.signal)
      .then((res) => {
        if (res.items.length > 0) setThemesCache(res.items);
      })
      .catch(() => {
        // Subviews surface their own fetch errors when active.
      });
    return () => controller.abort();
  }, [refreshTick]);

  const openIntakeDrawer = useCallback(
    (opts?: {
      batchId?: string | null;
      themeSlug?: string | null;
      symbol?: string | null;
      handoffDraft?: LogicIntakeHandoffPayload | null;
    }) => {
      setIntakeState({
        open: true,
        batchId: opts?.batchId ?? null,
        themeSlug: opts?.themeSlug ?? opts?.handoffDraft?.target_theme_slug ?? themeSlug ?? null,
        symbol: opts?.symbol ?? opts?.handoffDraft?.target_symbol ?? null,
        handoffDraft: opts?.handoffDraft ?? null,
      });
    },
    [themeSlug],
  );

  // Consume Intel -> Logic Intake sessionStorage handoff on mount and when hash enters ?intake=1
  const tryConsumeIntakeHandoff = useCallback(() => {
    const payload = consumeLogicIntakeHandoff();
    if (!payload) return;
    setIntakeState({
      open: true,
      batchId: null,
      themeSlug: payload.target_theme_slug ?? themeSlug ?? null,
      symbol: payload.target_symbol ?? null,
      handoffDraft: payload,
    });
  }, [themeSlug]);

  useEffect(() => {
    tryConsumeIntakeHandoff();
  }, [tryConsumeIntakeHandoff]);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    const onHashChange = () => {
      const hash = window.location?.hash || '';
      if (hash.includes('intake=1')) {
        tryConsumeIntakeHandoff();
      }
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, [tryConsumeIntakeHandoff]);

  const closeIntakeDrawer = useCallback(() => {
    setIntakeState((prev) => ({ ...prev, open: false, handoffDraft: null }));
  }, []);

  const handleIntakeCommitted = useCallback(() => {
    setRefreshTick((t) => t + 1);
  }, []);

  const dismissLegacyBanner = () => {
    try {
      window.localStorage?.setItem(LEGACY_MIGRATED_KEY, 'done');
    } catch {
      // Ignore storage write errors
    }
    setLegacyDrafts([]);
  };

  const handleMigrateLegacySandbox = async () => {
    if (legacyDrafts.length === 0) return;
    setMigratingLegacy(true);
    let migratedCount = 0;
    try {
      for (const draft of legacyDrafts) {
        const slugBase = String(draft.id || draft.name)
          .toLowerCase()
          .replace(/[^a-z0-9-]+/g, '-')
          .replace(/^-+|-+$/g, '')
          .slice(0, 40);
        const slug = slugBase ? `sandbox-${slugBase}` : `sandbox-${Date.now()}-${migratedCount}`;
        try {
          const created = await createLogicTheme({
            slug,
            name: draft.name,
            domain: 'strategy',
            question: draft.coreThesis || '',
            beta_stage: 'watch',
            forbidden_anchor: draft.killSwitch || '',
          });
          migratedCount += 1;
          for (const ind of draft.indicators || []) {
            if (!ind.name?.trim()) continue;
            await createLogicClaim({
              target_kind: 'theme',
              target_id: created.slug,
              claim_kind: 'milestone',
              evidence_tier: 'L2',
              stance: ind.status === 'falsified' ? 'bearish' : ind.status === 'confirmed' ? 'bullish' : 'neutral',
              title: ind.name.trim(),
              verify_metric: [ind.threshold, ind.current ? `当前 ${ind.current}` : ''].filter(Boolean).join(' · '),
              source_label: '旧版推演沙盘迁移',
            });
          }
        } catch {
          // Continue migrating remaining drafts if one slug already exists
        }
      }
      try {
        window.localStorage?.setItem(LEGACY_MIGRATED_KEY, 'done');
      } catch {
        // Ignore storage write errors
      }
      setLegacyDrafts([]);
      setRefreshTick((t) => t + 1);
      notifyToast(
        migratedCount > 0 ? `已将 ${migratedCount} 份旧版沙盘推演迁移至逻辑底座` : '旧版沙盘草稿已同步完成',
        { tone: 'success' },
      );
    } finally {
      setMigratingLegacy(false);
    }
  };

  const heading = SUBVIEW_HEADING[subView] || SUBVIEW_HEADING.pulse;

  return (
    <div className="rwb-logic-root" data-logic-workspace={subView}>
      {/* Persistent Top Header across Pulse / Themes / Entities */}
      <header className="rwb-logic-header">
        <div className="rwb-logic-header-left">
          <div className="rwb-logic-title-row">
            <ShellIcon name="navLogic" className="ui-icon" />
            <h1>{heading.title}</h1>
          </div>
          <p className="rwb-logic-subtitle">{heading.subtitle}</p>
        </div>

        <div className="rwb-logic-header-actions">
          <Button
            variant="primary"
            size="sm"
            data-logic-open-intake="true"
            onClick={() => openIntakeDrawer()}
          >
            <ShellIcon name="plus" className="ui-icon" />
            投料拆解
          </Button>
        </div>
      </header>

      {/* Quiet SB-3 StatusBanner for 1-click legacy ThesisSandboxPanel localStorage migration */}
      {legacyDrafts.length > 0 ? (
        <StatusBanner
          tone="info"
          title={`检测到本机保留有 ${legacyDrafts.length} 份旧版推演沙盘草稿`}
          onDismiss={dismissLegacyBanner}
          actions={
            <Button
              variant="secondary"
              size="sm"
              pending={migratingLegacy}
              onClick={() => { void handleMigrateLegacySandbox(); }}
            >
              一键迁移至逻辑底座
            </Button>
          }
        >
          可无损导入为主线图谱与可证伪命题条目，告别浏览器本地缓存孤岛。
        </StatusBanner>
      ) : null}

      {/* Converged Domain Modules: Default Logic View + Knowledge Graph & Report Lineage */}
      <DomainModuleShell
        domain="logic"
        ariaLabel="逻辑工作区模块切换"
        hashParam="vibe_tab"
        tabs={[
          {
            id: 'logic',
            label: heading.title,
            render: () =>
              subView === 'pulse' ? (
                <LogicPulseView
                  refreshTick={refreshTick}
                  themes={themesCache}
                  onNavigate={navigate}
                  onOpenIntake={openIntakeDrawer}
                />
              ) : subView === 'themes' ? (
                <LogicThemesView
                  themeSlug={themeSlug}
                  themeTab={themeTab}
                  refreshTick={refreshTick}
                  onThemesLoaded={setThemesCache}
                  onNavigate={navigate}
                  onOpenIntake={openIntakeDrawer}
                />
              ) : (
                <LogicEntitiesView
                  entityId={entityId}
                  entityTab={entityTab}
                  entityStageFilter={entityStageFilter}
                  refreshTick={refreshTick}
                  themes={themesCache}
                  onNavigate={navigate}
                  onOpenIntake={openIntakeDrawer}
                />
              ),
          },
          {
            id: 'knowledge',
            label: '知识图谱与研报谱系',
            subtitle: '研报谱系 · 方法节点 · 产业链实体传播与冲突复核',
            render: () => (
              <DomainLazyPane loadingTitle="加载知识图谱与研报谱系">
                <LazyKnowledgeGraphWorkspace fetchJson={domainFetchJson} />
              </DomainLazyPane>
            ),
          },
        ]}
      />

      {/* Global Intake & L0 Crosscheck Drawer */}
      <LogicIntakeDrawer
        open={intakeState.open}
        onClose={closeIntakeDrawer}
        batchId={intakeState.batchId}
        defaultThemeSlug={intakeState.themeSlug}
        defaultSymbol={intakeState.symbol}
        handoffDraft={intakeState.handoffDraft}
        themes={themesCache}
        onCommitted={handleIntakeCommitted}
      />
    </div>
  );
}
