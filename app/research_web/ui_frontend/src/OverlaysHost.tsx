import React, { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  StatusBanner,
} from './components';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import type { OverlaysHostProps } from './workspace-types';
import { GlobalInboxDrawer } from './GlobalInboxDrawer';
import {
  DocumentCreateFields,
  DocumentEditFields,
  useDocumentEditorForm,
} from './overlays/DocumentEditorFields';
import {
  ScenarioInputsFieldset,
  ScenarioOverviewSection,
  ScenarioResultSection,
} from './overlays/ScenarioDrawerSections';
import {
  SessionMenuItems,
  SessionProjectSubmenuItems,
  handleSessionMenuNavigationKey,
  useSessionMenuTimers,
} from './overlays/SessionMenuContent';
import {
  FOCUSABLE_SELECTOR,
  appendSessionFallbackSelectors,
  collectSecondaryFocusSelectors,
  escapeAttrValue,
  resolveCapturedFocusTarget,
  type CapturedFocusTarget,
} from './overlays/focus-helpers';
import { useGlobalInboxLiveFeed } from './overlays/useGlobalInboxLiveFeed';
import './styles/phase3-ops-overlays.css';

function setShellInert(inert: boolean) {
  if (typeof document === 'undefined') return;
  const targets = document.querySelectorAll<HTMLElement>('.app-shell, .mobile-backdrop');
  targets.forEach((node) => {
    node.inert = inert;
  });
}

function captureFocusTarget(active: Element | null): CapturedFocusTarget {
  const el =
    active && typeof (active as HTMLElement).focus === 'function'
      ? (active as HTMLElement)
      : null;
  if (!el) return { element: null, fallbackSelectors: [] };
  const fallbackSelectors: string[] = [];
  const ds = el.dataset;
  if (ds?.assetResearchAction !== undefined) {
    fallbackSelectors.push(
      ds.assetResearchAction
        ? `[data-asset-research-action="${escapeAttrValue(ds.assetResearchAction)}"]`
        : '[data-asset-research-action]',
    );
  }
  fallbackSelectors.push(...collectSecondaryFocusSelectors(el));
  return { element: el, fallbackSelectors };
}

function trapContainerTabKey(
  event: KeyboardEvent<HTMLElement>,
  container: HTMLElement | null,
): void {
  if (event.key !== 'Tab' || !container) return;
  const controls = Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    (node) => !node.hasAttribute('disabled') && !node.closest('[hidden], [inert]'),
  );
  if (!controls.length) {
    event.preventDefault();
    container.focus({ preventScroll: true });
    return;
  }
  const first = controls[0];
  const last = controls[controls.length - 1];
  const active = document.activeElement;
  if (event.shiftKey) {
    if (active === first || active === container || !container.contains(active)) {
      event.preventDefault();
      last.focus({ preventScroll: true });
    }
  } else if (active === last || active === container || !container.contains(active)) {
    event.preventDefault();
    first.focus({ preventScroll: true });
  }
}

function restoreCapturedFocus(captured: CapturedFocusTarget | null): void {
  if (!captured || typeof document === 'undefined') return;
  const attempt = () => {
    setShellInert(false);
    const target = resolveCapturedFocusTarget(captured);
    if (target) {
      target.focus({ preventScroll: true });
    }
  };
  attempt();
  if (typeof requestAnimationFrame === 'function') {
    requestAnimationFrame(() => {
      if (typeof document === 'undefined') return;
      const active = document.activeElement as HTMLElement | null;
      if (
        !active ||
        active === document.body ||
        active === document.documentElement ||
        active.isConnected === false
      ) {
        attempt();
      }
    });
  }
}

function useInertOverlayFocus(
  open: boolean,
  primaryRef: React.RefObject<HTMLInputElement | null>,
  fallbackRef: React.RefObject<HTMLElement | null>,
) {
  const previousFocusRef = useRef<CapturedFocusTarget | null>(null);
  const wasOpenRef = useRef(false);

  useLayoutEffect(() => {
    if (open && !wasOpenRef.current) {
      previousFocusRef.current = captureFocusTarget(document.activeElement);
      wasOpenRef.current = true;
      setShellInert(true);
      const target =
        primaryRef.current && !primaryRef.current.disabled ? primaryRef.current : fallbackRef.current;
      target?.focus({ preventScroll: true });
      return;
    }
    if (!open && wasOpenRef.current) {
      wasOpenRef.current = false;
      const prior = previousFocusRef.current;
      previousFocusRef.current = null;
      restoreCapturedFocus(prior);
    }
  }, [open, primaryRef, fallbackRef]);

  useEffect(() => {
    return () => {
      if (wasOpenRef.current) {
        wasOpenRef.current = false;
        const prior = previousFocusRef.current;
        previousFocusRef.current = null;
        restoreCapturedFocus(prior);
      }
    };
  }, []);
}

function DocumentEditorModal({ props }: { props: OverlaysHostProps }) {
  const form = useDocumentEditorForm(props);
  const { editor, open, creating, title } = form;
  const safeDownloadUrl = sanitizeHref(editor?.downloadUrl);

  return (
    <GlassModal
      title={title}
      open={open}
      size="md"
      closeOnBackdrop={!editor?.busy}
      closeOnEscape={!editor?.busy}
      onClose={() => {
        if (!editor?.busy) props.onDocumentClose?.();
      }}
    >
      {editor ? (
        creating ? (
          <div className="rwb-overlay-body">
            {creating !== 'docx' ? (
              <p className="muted small">文件生成；不会启动本机 Office。</p>
            ) : null}
            {editor.error ? <StatusBanner tone="danger">{editor.error}</StatusBanner> : null}
            <form
              id="document-create-form"
              className="rwb-overlay-form"
              onSubmit={form.handleCreateSubmit}
            >
              <DocumentCreateFields
                creating={creating}
                busy={Boolean(editor.busy)}
                createValues={form.createValues}
                onUpdateValues={form.handleCreateUpdate}
                onClose={() => props.onDocumentClose?.()}
              />
            </form>
          </div>
        ) : (
          <div className="rwb-overlay-body">
            {editor.busy ? <p role="status">正在执行文档操作…</p> : null}
            {editor.error ? <StatusBanner tone="danger">{editor.error}</StatusBanner> : null}
            {editor.statusLine ? <p className="small">{editor.statusLine}</p> : null}
            {editor.cleanupLine ? <p className="small muted">{editor.cleanupLine}</p> : null}
            {editor.calculationLine ? <p className="small muted">{editor.calculationLine}</p> : null}

            {editor.targets && editor.targets.length > 0 ? (
              <form
                id="document-edit-form"
                className="rwb-overlay-form"
                data-document-revision={editor.revision || ''}
                data-document-busy={editor.busy ? 'true' : 'false'}
                onSubmit={form.handleEditSubmit}
              >
                <DocumentEditFields
                  editor={editor}
                  editTarget={form.editTarget}
                  editValue={form.editValue}
                  editValueType={form.editValueType}
                  editMode={form.editMode}
                  safeDownloadUrl={safeDownloadUrl}
                  onTargetChange={form.handleTargetChange}
                  onValueChange={form.handleValueChange}
                  onValueTypeChange={form.handleValueTypeChange}
                  onModeChange={form.handleModeChange}
                  onClose={() => props.onDocumentClose?.()}
                />
              </form>
            ) : safeDownloadUrl ? (
              <div className="button-row">
                <a
                  className="rwb-button"
                  href={safeDownloadUrl}
                  download={editor.downloadName || undefined}
                >
                  下载新版本
                </a>
              </div>
            ) : null}
          </div>
        )
      ) : null}
    </GlassModal>
  );
}

function ProjectEditorOverlay({ props }: { props: OverlaysHostProps }) {
  const editor = props.projectEditor;
  const open = Boolean(editor?.open);
  const dialogRef = useRef<HTMLFormElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const [name, setName] = useState(editor?.name || '');

  useEffect(() => {
    setName(editor?.name || '');
  }, [open, editor?.id, editor?.name]);

  useInertOverlayFocus(open, inputRef, dialogRef);

  if (!open || !editor) return null;
  const creating = !editor.id;
  const title = creating ? '创建项目' : '重命名项目';

  const handleKeyDown = (event: KeyboardEvent<HTMLFormElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      if (!editor.busy) props.onProjectEditorClose?.();
      return;
    }
    if (event.key === 'Tab') {
      trapContainerTabKey(event, dialogRef.current);
    }
  };

  return (
    <div
      className="nav-project-backdrop"
      data-nav-project-backdrop=""
      onClick={(e) => {
        if (e.target === e.currentTarget && !editor.busy) props.onProjectEditorClose?.();
      }}
    >
      <form
        ref={dialogRef}
        className="nav-project-dialog"
        data-nav-project-form=""
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="nav-project-heading"
        aria-busy={Boolean(editor.busy)}
        onKeyDown={handleKeyDown}
        onSubmit={(e) => {
          e.preventDefault();
          if (!editor.busy) props.onProjectEditorSubmit?.(name.trim());
        }}
      >
        <header>
          <h2 id="nav-project-heading">{title}</h2>
          <button
            type="button"
            className="icon-button"
            data-nav-editor-close=""
            aria-label={`关闭${title}`}
            disabled={Boolean(editor.busy)}
            onClick={() => props.onProjectEditorClose?.()}
          >
            <ShellIcon name="close" />
          </button>
        </header>
        <label className="nav-project-name-field" htmlFor="nav-project-name">
          <ShellIcon name="folder" />
          <span className="sr-only">项目名称</span>
          <input
            ref={inputRef}
            id="nav-project-name"
            name="name"
            value={name}
            placeholder="项目名称"
            maxLength={120}
            required
            disabled={Boolean(editor.busy)}
            onChange={(e) => {
              const next = e.currentTarget.value;
              setName(next);
              props.onProjectEditorChange?.(next);
            }}
          />
        </label>
        {editor.error ? <StatusBanner tone="danger">{editor.error}</StatusBanner> : null}
        <footer>
          <button
            type="button"
            className="text-button"
            data-nav-editor-close=""
            disabled={Boolean(editor.busy)}
            onClick={() => props.onProjectEditorClose?.()}
          >
            取消
          </button>
          <Button type="submit" variant="primary" disabled={Boolean(editor.busy)}>
            {editor.busy ? '正在保存…' : creating ? '创建项目' : '保存'}
          </Button>
        </footer>
      </form>
    </div>
  );
}

function SessionMenuOverlay({ props }: { props: OverlaysHostProps }) {
  const menu = props.sessionMenu;
  const menuRef = useRef<HTMLDivElement>(null);
  const { clearTimers, onMoveMouseEnter, onMoveMouseLeave, onSubmenuMouseLeave } =
    useSessionMenuTimers(menu, menuRef, props.onSessionMenuClose, props.onSessionMenuHoverMove);

  if (!menu?.open) return null;

  const menuStyle = {
    '--menu-left': `${Math.max(0, menu.left)}px`,
    '--menu-top': `${Math.max(0, menu.top)}px`,
  } as React.CSSProperties;

  const moveStyle = menu.move
    ? ({
        '--menu-left': `${Math.max(0, menu.move.left)}px`,
        '--menu-top': `${Math.max(0, menu.move.top)}px`,
        '--project-menu-width': `${Math.min(232, Math.max(0, menu.move.width))}px`,
      } as React.CSSProperties)
    : undefined;

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement | null;
    if (menu.move && (event.key === 'Escape' || event.key === 'ArrowLeft')) {
      event.preventDefault();
      event.stopPropagation();
      clearTimers();
      props.onSessionMenuHoverMove?.(false);
      menuRef.current?.querySelector<HTMLElement>('[data-nav-move-menu]')?.focus({ preventScroll: true });
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      const menuMeta = menu as typeof menu & {
        sessionMenuTargetId?: string;
        returnFocusSelector?: string;
      };
      const targetId = menuMeta.sessionMenuTargetId || menu.sessionId;
      const fallbackSelectors: string[] = [];
      if (menuMeta.returnFocusSelector) fallbackSelectors.push(menuMeta.returnFocusSelector);
      if (targetId) {
        const menuTriggerSel = `[data-session-menu="${escapeAttrValue(targetId)}"]`;
        if (!fallbackSelectors.includes(menuTriggerSel)) fallbackSelectors.push(menuTriggerSel);
      }
      clearTimers();
      props.onSessionMenuClose?.();
      restoreCapturedFocus({ element: null, fallbackSelectors });
      return;
    }
    if (event.key === 'ArrowRight' && target?.matches?.('[data-nav-move-menu]')) {
      event.preventDefault();
      props.onSessionMenuHoverMove?.(true);
      return;
    }
    handleSessionMenuNavigationKey(event, menuRef.current);
  };

  return (
    <div
      ref={menuRef}
      className="session-action-menu conversation-action-menu"
      role="menu"
      aria-label="会话操作"
      style={menuStyle}
      onKeyDown={handleKeyDown}
    >
      <SessionMenuItems
        menu={menu}
        onAction={props.onSessionMenuAction}
        onMoveMouseEnter={onMoveMouseEnter}
        onMoveMouseLeave={onMoveMouseLeave}
      />

      {menu.move ? (
        <div
          className="session-project-menu conversation-action-menu"
          role="menu"
          aria-label="选择项目"
          style={moveStyle}
          onMouseEnter={clearTimers}
          onMouseLeave={onSubmenuMouseLeave}
        >
          <SessionProjectSubmenuItems
            sessionId={menu.sessionId}
            move={menu.move}
            onAction={props.onSessionMenuAction}
          />
        </div>
      ) : null}
    </div>
  );
}

function ScenarioDrawerOverlay({ props }: { props: OverlaysHostProps }) {
  const scenario = props.scenarioPanel;
  const open = Boolean(scenario?.open);
  const drawerRef = useRef<HTMLElement>(null);
  const queryRef = useRef<HTMLInputElement>(null);

  useInertOverlayFocus(open, queryRef, drawerRef);

  if (!open || !scenario) return null;

  const locked = Boolean(scenario.busy || scenario.requestKey || scenario.resultState);
  const queryLower = scenario.query.toLowerCase();
  const options = scenario.items.filter((item) =>
    `${item.name} ${item.description || ''} ${item.coverage.join(' ')}`.toLowerCase().includes(queryLower),
  );
  const selectedItem = scenario.items.find((x) => x.id === scenario.selectedId) || null;
  const hasPackOrOwned = Boolean(selectedItem?.packId);

  const handleClearQuery = () => {
    props.onScenarioFieldChange?.('query', '');
    queryRef.current?.focus({ preventScroll: true });
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement | null;
    if (
      event.key === 'Enter' &&
      (target?.dataset?.scenarioField === 'query' ||
        target?.tagName === 'INPUT' ||
        target?.tagName === 'SELECT')
    ) {
      event.preventDefault();
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      props.onScenarioClose?.();
      return;
    }
    if (event.key === 'Tab') {
      trapContainerTabKey(event, drawerRef.current);
    }
  };

  return (
    <div
      className="d-drawer-backdrop scenario-panel"
      onKeyDown={handleKeyDown}
      onClick={(e) => {
        if (e.target === e.currentTarget) props.onScenarioClose?.();
      }}
    >
      <aside
        ref={drawerRef}
        className="d-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="研究场景"
        tabIndex={-1}
      >
        <header>
          <h2>研究场景</h2>
          <Button
            variant="ghost"
            size="sm"
            data-scenario-close=""
            data-scenario-action="close"
            onClick={() => props.onScenarioClose?.()}
          >
            关闭
          </Button>
        </header>

        <form
          data-scenario-form=""
          onSubmit={(e) => {
            e.preventDefault();
            props.onScenarioFreeze?.();
          }}
        >
          <div className="d-drawer-body" data-scenario-view={scenario.selectedId}>
            {scenario.error ? <StatusBanner tone="danger">{scenario.error}</StatusBanner> : null}
            {scenario.loading ? (
              <p role="status" className="muted small">
                正在读取当前场景与能力版本…
              </p>
            ) : null}

            <Field id="scenario-query" label="搜索场景">
              {(attrs) => (
                <div className="rwb-scenario-query-row">
                  <input
                    {...attrs}
                    ref={queryRef}
                    type="search"
                    data-scenario-field="query"
                    disabled={locked}
                    value={scenario.query}
                    onChange={(e) => props.onScenarioFieldChange?.('query', e.currentTarget.value)}
                  />
                  {scenario.query && !locked ? (
                    <button
                      type="button"
                      className="rwb-search-clear-btn"
                      data-scenario-clear-query=""
                      aria-label="清空场景搜索"
                      title="清空场景搜索"
                      onClick={handleClearQuery}
                    >
                      <ShellIcon name="close" />
                    </button>
                  ) : null}
                </div>
              )}
            </Field>

            <ScenarioOverviewSection
              scenario={scenario}
              options={options}
              selectedItem={selectedItem}
              locked={locked}
              onFieldChange={props.onScenarioFieldChange}
              onClearQuery={handleClearQuery}
              onIndependent={props.onScenarioIndependent}
            />

            <ScenarioInputsFieldset
              scenario={scenario}
              selectedItem={selectedItem}
              locked={locked}
              onFieldChange={props.onScenarioFieldChange}
            />

            <ScenarioResultSection scenario={scenario} />
          </div>

          <footer>
            {scenario.resultState === 'prepared' ? (
              <Button
                variant="primary"
                data-scenario-action="open"
                onClick={() => props.onScenarioOpen?.()}
              >
                确认冻结资料，进入研究草稿
              </Button>
            ) : scenario.requestKey ? (
              <div className="button-row">
                <Badge tone="warning">创建结果尚未确认；不自动重复创建</Badge>
                <Button
                  data-scenario-action="lookup"
                  disabled={Boolean(scenario.busy)}
                  onClick={() => props.onScenarioLookup?.()}
                >
                  查询原请求
                </Button>
              </div>
            ) : (
              <div className="button-row">
                {hasPackOrOwned ? (
                  <Button
                    data-scenario-action="preview"
                    disabled={Boolean(
                      scenario.loading ||
                        scenario.busy ||
                        scenario.previewing ||
                        scenario.materialLoading,
                    )}
                    onClick={() => props.onScenarioPreview?.()}
                  >
                    {scenario.previewing ? '正在核验资格…' : '只读资格预览'}
                  </Button>
                ) : null}
                <Button
                  type="submit"
                  variant="primary"
                  data-scenario-freeze=""
                  disabled={Boolean(
                    scenario.loading ||
                      scenario.busy ||
                      !selectedItem ||
                      selectedItem.capabilities.some((c) => !c.available) ||
                      (selectedItem.packId && (!scenario.previewSummary || scenario.previewBlocked)),
                  )}
                >
                  {selectedItem?.packId ? '明确准备研究草稿' : '冻结资料并准备草稿'}
                </Button>
              </div>
            )}
          </footer>
        </form>
      </aside>
    </div>
  );
}

type SessionDialogWithReturn = {
  open: boolean;
  sessionId?: string;
  sessionMenuTargetId?: string;
  returnFocusSelector?: string;
};

function useSessionDialogFocus({
  dialog,
  extraSelectors,
  initialFocusRef,
}: {
  dialog: SessionDialogWithReturn | null | undefined;
  extraSelectors: (sessionId: string) => string[];
  initialFocusRef?: React.RefObject<HTMLInputElement | null>;
}) {
  const open = Boolean(dialog?.open);
  const previousFocusRef = useRef<CapturedFocusTarget | null>(null);
  const wasOpenRef = useRef(false);

  useLayoutEffect(() => {
    if (open && !wasOpenRef.current) {
      const sid = dialog?.sessionId || dialog?.sessionMenuTargetId || '';
      const fallbacks = [
        dialog?.returnFocusSelector,
        ...(sid ? extraSelectors(sid) : []),
      ];
      previousFocusRef.current = appendSessionFallbackSelectors(
        captureFocusTarget(document.activeElement),
        sid,
        fallbacks,
      );
      wasOpenRef.current = true;
      const input = initialFocusRef?.current;
      if (input && !input.disabled) {
        input.focus({ preventScroll: true });
      }
      return;
    }
    if (!open && wasOpenRef.current) {
      wasOpenRef.current = false;
      const prior = previousFocusRef.current;
      previousFocusRef.current = null;
      restoreCapturedFocus(prior);
    }
  }, [open, dialog?.sessionId, dialog?.sessionMenuTargetId, dialog?.returnFocusSelector]);

  useEffect(() => {
    return () => {
      if (wasOpenRef.current) {
        wasOpenRef.current = false;
        const prior = previousFocusRef.current;
        previousFocusRef.current = null;
        restoreCapturedFocus(prior);
      }
    };
  }, []);
}

function GlobalInboxOverlayHost({ props }: { props: OverlaysHostProps }) {
  const feed = useGlobalInboxLiveFeed(props.globalInbox);
  return (
    <GlobalInboxDrawer
      open={feed.open}
      events={feed.events}
      loading={feed.loading}
      refreshing={feed.refreshing}
      failedSources={feed.failedSources}
      canAccessRoute={props.globalInbox?.canAccessRoute}
      onNavigate={props.globalInbox?.onNavigate}
      onRefresh={feed.onRefresh}
      onClose={feed.onClose}
    />
  );
}

export function OverlaysHost(props: OverlaysHostProps) {
  const rename = props.renameDialog as
    | (NonNullable<OverlaysHostProps['renameDialog']> & SessionDialogWithReturn)
    | null
    | undefined;
  const del = props.deleteDialog as
    | (NonNullable<OverlaysHostProps['deleteDialog']> & SessionDialogWithReturn)
    | null
    | undefined;
  const purge = props.purgeDialog as
    | (NonNullable<OverlaysHostProps['purgeDialog']> & SessionDialogWithReturn)
    | null
    | undefined;

  const renameInputRef = useRef<HTMLInputElement>(null);

  useSessionDialogFocus({
    dialog: rename,
    extraSelectors: (sid) => [
      `[data-session-menu="${escapeAttrValue(sid)}"]`,
      `[data-rename-history="${escapeAttrValue(sid)}"]`,
    ],
    initialFocusRef: renameInputRef,
  });

  useSessionDialogFocus({
    dialog: del,
    extraSelectors: (sid) => [
      `[data-session-menu="${escapeAttrValue(sid)}"]`,
      `[data-delete-history="${escapeAttrValue(sid)}"]`,
    ],
  });

  useSessionDialogFocus({
    dialog: purge,
    extraSelectors: (sid) => [
      `[data-purge-session="${escapeAttrValue(sid)}"]`,
      `[data-session-menu="${escapeAttrValue(sid)}"]`,
    ],
  });

  const hasAnyOpenOverlay = Boolean(
    rename?.open ||
      del?.open ||
      purge?.open ||
      props.documentEditor?.open ||
      props.projectEditor?.open ||
      props.sessionMenu?.open ||
      props.scenarioPanel?.open,
  );

  const renameSid = rename?.sessionId || rename?.sessionMenuTargetId || '';
  const renameReturnSelector =
    rename?.returnFocusSelector ||
    (renameSid
      ? `[data-session-menu="${escapeAttrValue(renameSid)}"], [data-rename-history="${escapeAttrValue(renameSid)}"]`
      : undefined);
  const delSid = del?.sessionId || del?.sessionMenuTargetId || '';
  const delReturnSelector =
    del?.returnFocusSelector ||
    (delSid
      ? `[data-session-menu="${escapeAttrValue(delSid)}"], [data-delete-history="${escapeAttrValue(delSid)}"]`
      : undefined);
  const purgeSid = purge?.sessionId || purge?.sessionMenuTargetId || '';
  const purgeReturnSelector =
    purge?.returnFocusSelector ||
    (purgeSid
      ? `[data-purge-session="${escapeAttrValue(purgeSid)}"], [data-session-menu="${escapeAttrValue(purgeSid)}"]`
      : undefined);

  return (
    <div
      className="rwb-overlays-host"
      data-rwb-react-overlays="true"
      onKeyDown={(event) => {
        if (event.key === 'Escape' && hasAnyOpenOverlay) {
          event.stopPropagation();
        }
      }}
    >
      <GlassModal
        title="重命名会话"
        open={Boolean(rename?.open)}
        size="sm"
        closeOnBackdrop={!rename?.busy}
        closeOnEscape={!rename?.busy}
        returnFocusSelector={renameReturnSelector}
        fallbackFocusSelector={
          renameSid ? `[data-rename-history="${escapeAttrValue(renameSid)}"]` : undefined
        }
        onClose={() => {
          if (!rename?.busy) props.onRenameCancel?.();
        }}
      >
        {rename?.open ? (
          <form
            id="rename-form"
            className="session-dialog rename-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (!rename.busy) props.onRenameSubmit?.(rename.title);
            }}
          >
            <div className="eyebrow">会话管理</div>
            <Field id="rename-title" label="会话名称" required>
              {(attrs) => (
                <input
                  {...attrs}
                  ref={renameInputRef}
                  id="rename-title"
                  name="title"
                  autoFocus
                  data-autofocus="true"
                  value={rename.title}
                  required
                  maxLength={120}
                  autoComplete="off"
                  disabled={Boolean(rename.busy)}
                  onChange={(e) => props.onRenameChange?.(e.currentTarget.value)}
                />
              )}
            </Field>
            {rename.error ? <StatusBanner tone="danger">{rename.error}</StatusBanner> : null}
            <div className="button-row">
              <Button
                type="button"
                data-cancel-rename=""
                disabled={Boolean(rename.busy)}
                onClick={() => props.onRenameCancel?.()}
              >
                取消
              </Button>
              <Button type="submit" variant="primary" pending={Boolean(rename.busy)}>
                {rename.busy ? '正在保存…' : '保存名称'}
              </Button>
            </div>
          </form>
        ) : null}
      </GlassModal>

      <GlassModal
        title={del?.open ? `删除“${del.sessionTitle || '未命名会话'}”？` : '删除会话'}
        open={Boolean(del?.open)}
        size="sm"
        closeOnBackdrop={!del?.busy}
        closeOnEscape={!del?.busy}
        returnFocusSelector={delReturnSelector}
        fallbackFocusSelector={
          delSid ? `[data-delete-history="${escapeAttrValue(delSid)}"]` : undefined
        }
        onClose={() => {
          if (!del?.busy) props.onDeleteCancel?.();
        }}
      >
        {del?.open ? (
          <form
            id="delete-session-form"
            className="session-dialog"
            onSubmit={(e) => {
              e.preventDefault();
              if (!del.busy) props.onDeleteConfirm?.();
            }}
          >
            <div className="eyebrow">移至已删除</div>
            <p>
              会话将移至“已删除”并保留 30 天，期间可以恢复；研究记录和文件不会立即清除。
            </p>
            {del.error ? <StatusBanner tone="danger">{del.error}</StatusBanner> : null}
            <div className="button-row">
              <Button
                type="button"
                data-cancel-delete=""
                disabled={Boolean(del.busy)}
                onClick={() => props.onDeleteCancel?.()}
              >
                取消
              </Button>
              <Button type="submit" variant="danger" pending={Boolean(del.busy)}>
                {del.busy ? '正在删除…' : '移至已删除'}
              </Button>
            </div>
          </form>
        ) : null}
      </GlassModal>

      <GlassModal
        title={purge?.open ? `永久删除“${purge.sessionTitle || '未命名会话'}”？` : '永久删除会话'}
        open={Boolean(purge?.open)}
        size="sm"
        closeOnBackdrop={!purge?.busy}
        closeOnEscape={!purge?.busy}
        returnFocusSelector={purgeReturnSelector}
        fallbackFocusSelector={
          purgeSid ? `[data-purge-session="${escapeAttrValue(purgeSid)}"]` : undefined
        }
        onClose={() => {
          if (!purge?.busy) props.onPurgeCancel?.();
        }}
      >
        {purge?.open ? (
          <form
            id="purge-session-form"
            className="session-dialog"
            onSubmit={(e) => {
              e.preventDefault();
              if (!purge.busy) props.onPurgeConfirm?.();
            }}
          >
            <div className="eyebrow">永久删除</div>
            <p>
              此操作无法撤销。DSH 原生对话日志，以及 Workbench
              保存的本会话附件、数据集、产物和索引记录都会被清除。
            </p>
            {purge.error ? <StatusBanner tone="danger">{purge.error}</StatusBanner> : null}
            <div className="button-row">
              <Button
                type="button"
                data-cancel-purge=""
                disabled={Boolean(purge.busy)}
                onClick={() => props.onPurgeCancel?.()}
              >
                取消
              </Button>
              <Button type="submit" variant="danger" pending={Boolean(purge.busy)}>
                {purge.busy ? '正在永久删除…' : '永久删除'}
              </Button>
            </div>
          </form>
        ) : null}
      </GlassModal>

      <DocumentEditorModal props={props} />
      <ProjectEditorOverlay props={props} />
      <SessionMenuOverlay props={props} />
      <ScenarioDrawerOverlay props={props} />
      <GlobalInboxOverlayHost props={props} />
    </div>
  );
}
