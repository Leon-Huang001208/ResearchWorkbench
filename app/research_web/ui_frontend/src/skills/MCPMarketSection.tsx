import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Button,
  GlassCard,
  RefreshButton,
  Select,
  StateView,
  StatusBanner,
  type Tone,
} from '../components';
import { ShellIcon } from '../icons';
import type { SkillsWorkspaceComponentProps } from './types';

export function MCPMarketSection({ props }: { props: SkillsWorkspaceComponentProps }) {
  const market = props.mcpMarketplace;
  const [searchText, setSearchText] = useState(market?.query || '');
  const [pubSource, setPubSource] = useState(market?.publisher?.source || '');
  const [closing, setClosing] = useState(false);
  const closeTimerRef = useRef<number | null>(null);

  useEffect(() => {
    setSearchText(market?.query || '');
  }, [market?.query]);

  useEffect(() => {
    setPubSource(market?.publisher?.source || '');
  }, [market?.publisher?.source]);

  const navigateBack = useCallback(() => {
    if (props.onViewChange) {
      props.onViewChange('library');
    } else if (typeof window !== 'undefined' && window.location) {
      window.location.hash = '#/skills?kind=connector';
    }
  }, [props.onViewChange]);

  const requestClose = useCallback(() => {
    if (closing) return;
    if (
      typeof window === 'undefined' ||
      typeof window.matchMedia !== 'function' ||
      window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
      document.documentElement?.dataset?.motion === 'reduced'
    ) {
      navigateBack();
      return;
    }
    setClosing(true);
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      navigateBack();
    }, 170);
  }, [closing, navigateBack]);

  useEffect(() => () => {
    if (closeTimerRef.current !== null) window.clearTimeout(closeTimerRef.current);
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing) return;
      if (document.querySelector('dialog.rwb-dialog[open], .rwb-harness-drawer, .rwb-cmdk-dialog:not([hidden])')) {
        return;
      }
      event.preventDefault();
      requestClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [requestClose]);

  const modalNode = (
    <div
      className={`rwb-editor-backdrop${closing ? ' is-closing' : ''}`}
      data-rwb-react-skills="true"
      onPointerDown={(event) => {
        if (event.button === 0 && event.target === event.currentTarget) {
          requestClose();
        }
      }}
    >
      <div
        className="rwb-editor-stage rwb-market-modal-stage"
        onPointerDown={(event) => {
          if (event.button === 0 && event.target === event.currentTarget) {
            requestClose();
          }
        }}
      >
        <div className={`rwb-editor-card-wrap${closing ? ' is-closing' : ''}`}>
          <section
            className="mcp-marketplace capability-editor rwb-market-modal"
            role="dialog"
            aria-modal="true"
            data-mcp-workbench=""
            aria-labelledby="mcp-market-title"
          >
            <header className="rwb-market-modal-head">
              <div className="rwb-skills-hero-copy">
                <h2 id="mcp-market-title">添加 MCP</h2>
              </div>
              <button
                type="button"
                className="rwb-market-close-btn"
                aria-label="关闭添加 MCP"
                title="关闭 (ESC)"
                onClick={requestClose}
              >
                <ShellIcon name="close" />
              </button>
            </header>

            {!market ? (
              <div className="rwb-connector-empty">
                <p>MCP 市场尚未加载，请稍后重试</p>
              </div>
            ) : (
              <div className="rwb-market-modal-body">
                <div className="rwb-market-modal-bar">
                  <Select
                    id="mcp-market-registry"
                    className="rwb-market-select"
                    data-mcp-registry=""
                    aria-label="Registry"
                    disabled={market.loading || market.syncing || !market.registries.length}
                    value={market.selectedRegistryId}
                    onChange={(e) => props.onMCPAction?.('selectRegistry', { registryId: e.target.value })}
                  >
                    {market.registries.length ? (
                      market.registries.map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.name}
                          {r.official ? ' · 官方' : ''}
                        </option>
                      ))
                    ) : (
                      <option value="">{market.loading ? '读取 Registry…' : '暂无可用 Registry'}</option>
                    )}
                  </Select>

                  <form
                    className="rwb-market-search-form"
                    data-mcp-search=""
                    onSubmit={(e) => {
                      e.preventDefault();
                      props.onMCPAction?.('search', { query: searchText });
                    }}
                  >
                    <div className="rwb-search-box rwb-skills-search">
                      <label className="sr-only" htmlFor="mcp-market-search">
                        搜索 MCP Server
                      </label>
                      <ShellIcon name="search" />
                      <input
                        id="mcp-market-search"
                        data-mcp-query=""
                        type="search"
                        value={searchText}
                        aria-label="搜索 MCP Server"
                        placeholder="搜索 MCP Server…"
                        onChange={(e) => {
                          setSearchText(e.target.value);
                          props.onMCPAction?.('queryChange', { query: e.target.value });
                        }}
                      />
                      {searchText ? (
                        <button
                          type="button"
                          className="rwb-skills-search-clear"
                          aria-label="清空搜索"
                          title="清空"
                          onClick={() => {
                            setSearchText('');
                            props.onMCPAction?.('queryChange', { query: '' });
                          }}
                        >
                          <ShellIcon name="close" />
                        </button>
                      ) : null}
                    </div>
                  </form>

                  <Button
                    size="sm"
                    className="rwb-skills-btn-secondary"
                    data-mcp-sync=""
                    disabled={market.loading || market.syncing || !market.selectedRegistryId}
                    onClick={() => props.onMCPAction?.('sync')}
                  >
                    {market.syncing ? '同步中…' : '同步目录'}
                  </Button>
                </div>

                {market.error ? (
                  <StatusBanner
                    tone="danger"
                    actions={
                      <Button
                        size="sm"
                        data-mcp-market-retry=""
                        disabled={market.loading}
                        onClick={() => props.onMCPAction?.('retry')}
                      >
                        重新读取
                      </Button>
                    }
                  >
                    {market.error}
                  </StatusBanner>
                ) : null}

                {market.runtimeAvailable === false ? (
                  <StatusBanner tone="warning">
                    {market.runtimeError || 'MCP Runtime 当前不可用；仍可浏览 Registry。'}
                  </StatusBanner>
                ) : null}

                {market.approvals.length ? (
                  <GlassCard compact title="待处理高风险调用" className="mcp-approval-queue">
                    <div className="rwb-stack-sm">
                      {market.approvals.map((apr) => (
                        <div key={apr.id} className="rwb-list-row">
                          <div>
                            <strong>{apr.toolName}</strong>
                            <p className="rwb-muted-sm">
                              {apr.installationId} · {apr.version}
                            </p>
                          </div>
                          <div className="rwb-action-row">
                            <Button
                              size="sm"
                              disabled={Boolean(market.approvalBusyId)}
                              data-mcp-approval-deny={apr.id}
                              onClick={() => props.onMCPAction?.('denyApproval', { approvalId: apr.id })}
                            >
                              拒绝
                            </Button>
                            <Button
                              variant="primary"
                              size="sm"
                              disabled={Boolean(market.approvalBusyId)}
                              data-mcp-approval-approve={apr.id}
                              onClick={() => props.onMCPAction?.('approveApproval', { approvalId: apr.id })}
                            >
                              {market.approvalBusyId === apr.id ? '提交中…' : '批准本次调用'}
                            </Button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </GlassCard>
                ) : null}

                {market.stale ? (
                  <StatusBanner tone="warning">
                    正在显示离线缓存{market.failureCode ? ` · ${market.failureCode}` : ''}。
                  </StatusBanner>
                ) : null}

                {(market.loading || (!market.registries.length && !market.error)) && !market.items.length ? (
                  <StateView variant="loading" layout="cards" title="正在读取 MCP 目录…" />
                ) : market.items.length ? (
                  <div className="rwb-market-card-grid">
                    {market.items.map((item) => {
                      const title = item.title || item.name;
                      const tone: Tone = item.installable ? 'success' : 'neutral';
                      return (
                        <article
                          key={`${item.registryId}:${item.name}:${item.version}`}
                          role="button"
                          tabIndex={market.loading || market.syncing ? -1 : 0}
                          className="capability-workspace-card rwb-skill-card"
                          data-cap-tone={tone}
                          data-mcp-server-detail=""
                          data-registry-id={item.registryId}
                          data-server-name={item.name}
                          data-server-version={item.version}
                          onClick={() =>
                            !market.loading &&
                            !market.syncing &&
                            props.onOpenMCPServer?.({
                              registryId: item.registryId,
                              serverName: item.name,
                              serverVersion: item.version,
                            })
                          }
                          onKeyDown={(e) => {
                            if (!market.loading && !market.syncing && (e.key === 'Enter' || e.key === ' ')) {
                              e.preventDefault();
                              props.onOpenMCPServer?.({
                                registryId: item.registryId,
                                serverName: item.name,
                                serverVersion: item.version,
                              });
                            }
                          }}
                        >
                          <div className="rwb-skill-card-head">
                            <div className="rwb-skill-card-ident">
                              <h3 className="rwb-skill-card-title" title={title}>
                                {title}
                              </h3>
                            </div>
                            <div className="rwb-skill-card-status">
                              {item.version ? <span className="rwb-market-version">{item.version}</span> : null}
                              {tone !== 'success' ? (
                                <span
                                  className={`rwb-cap-status-dot is-${tone}`}
                                  title={item.supportLabel}
                                  aria-label={item.supportLabel}
                                />
                              ) : null}
                              <span className="rwb-skill-card-arrow" aria-hidden="true">
                                <ShellIcon name="arrowRight" />
                              </span>
                            </div>
                          </div>
                          <p className="rwb-skill-card-desc" data-tooltip={item.description || undefined}>
                            {item.description || '暂无说明'}
                          </p>
                        </article>
                      );
                    })}
                  </div>
                ) : (
                  <div className="rwb-connector-empty">
                    <p>
                      {market.registries.length
                        ? searchText.trim()
                          ? '未找到匹配的 MCP Server'
                          : '当前目录为空，可立即同步最新列表'
                        : '暂无可用 Registry，请检查连接设置'}
                    </p>
                    {market.registries.length ? (
                      searchText.trim() ? (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => {
                            setSearchText('');
                            props.onMCPAction?.('queryChange', { query: '' });
                          }}
                        >
                          清空搜索
                        </Button>
                      ) : (
                        <RefreshButton
                          size="sm"
                          label="立即同步目录"
                          loadingLabel="同步中…"
                          loading={Boolean(market.syncing)}
                          disabled={market.loading || market.syncing || !market.selectedRegistryId}
                          onClick={() => props.onMCPAction?.('sync')}
                        />
                      )
                    ) : null}
                  </div>
                )}

                <details className="rwb-editor-advanced mcp-publisher-handoff">
                  <summary className="rwb-editor-advanced-summary">
                    <span>登记到 Registry（外部 CLI）</span>
                    <div className="rwb-editor-advanced-right">
                      <span className="rwb-editor-advanced-hint">校验 server.json 并生成命令</span>
                      <ShellIcon name="chevronDown" className="ui-icon rwb-editor-advanced-chevron" />
                    </div>
                  </summary>
                  <div className="rwb-editor-advanced-body">
                    <label className="rwb-field" htmlFor="mcp-publisher-json">
                      <span>server.json</span>
                      <textarea
                        id="mcp-publisher-json"
                        className="rwb-editor-code"
                        data-mcp-publisher-source=""
                        rows={5}
                        spellCheck={false}
                        placeholder="粘贴完整 server.json"
                        value={pubSource}
                        onChange={(e) => setPubSource(e.target.value)}
                      />
                    </label>
                    <div className="rwb-action-row">
                      <Button
                        size="sm"
                        disabled={market.publisher?.busy || market.loading}
                        data-mcp-publisher-action="validate"
                        onClick={() => props.onMCPPublisherAction?.('validate', pubSource)}
                      >
                        校验 JSON
                      </Button>
                      <Button
                        size="sm"
                        variant="primary"
                        disabled={market.publisher?.busy || market.loading}
                        data-mcp-publisher-action="preview"
                        onClick={() => props.onMCPPublisherAction?.('preview', pubSource)}
                      >
                        生成外部命令
                      </Button>
                    </div>
                    {market.publisher?.error ? (
                      <StatusBanner tone="danger">{market.publisher.error}</StatusBanner>
                    ) : market.publisher?.result ? (
                      market.publisher.result.valid === false ? (
                        <StatusBanner tone="danger" title="校验未通过">
                          <ul>
                            {(market.publisher.result.issues || []).map((iss, idx) => (
                              <li key={`iss-${idx}`}>
                                {iss.path}：{iss.message}
                              </li>
                            ))}
                          </ul>
                        </StatusBanner>
                      ) : (
                        <StatusBanner tone="success" title="校验通过">
                          {market.publisher.result.sha256 ? (
                            <p>SHA-256：{market.publisher.result.sha256}</p>
                          ) : null}
                          {market.publisher.result.validateCmd ? (
                            <p>
                              校验命令：<code>{market.publisher.result.validateCmd}</code>
                            </p>
                          ) : null}
                          {market.publisher.result.publishCmd ? (
                            <p>
                              发布命令：<code>{market.publisher.result.publishCmd}</code>
                            </p>
                          ) : null}
                        </StatusBanner>
                      )
                    ) : null}
                  </div>
                </details>
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );

  return typeof document !== 'undefined' ? createPortal(modalNode, document.body) : modalNode;
}
