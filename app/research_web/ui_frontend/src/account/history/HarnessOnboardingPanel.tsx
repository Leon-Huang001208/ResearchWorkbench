import React, { useState } from 'react';
import {
  Button,
  SegmentedControl,
  StatusBanner,
  notifyToast,
} from '../../components';
import { ShellIcon } from '../../icons';
import { sanitizeHref } from '../../workspace-utils';
import type { HarnessClientKind } from '../../workspace-types';
import { buildHarnessSnippet, formatCompactRelative } from './utils';

const HARNESS_CLIENT_OPTIONS: ReadonlyArray<{ value: HarnessClientKind; label: string }> = [
  { value: 'claude', label: 'Claude Code' },
  { value: 'codex', label: 'Codex' },
  { value: 'cursor', label: 'Cursor' },
];

export function HarnessOnboardingPanel({
  allowed = true,
  endpointUrl,
  lastConnectedAt,
  lastClientHint,
  tokenInMemory,
  onCreateTokenClick,
  showTokenLink = false,
}: {
  allowed?: boolean;
  endpointUrl: string;
  lastConnectedAt?: number | null;
  lastClientHint?: string | null;
  tokenInMemory?: string | null;
  onCreateTokenClick?: () => void;
  showTokenLink?: boolean;
}) {
  const [client, setClient] = useState<HarnessClientKind>('claude');
  const [copied, setCopied] = useState(false);

  if (allowed === false) {
    return (
      <StatusBanner tone="warning">
        管理员已关闭外部 Harness / MCP 接入（仅本机数据源 PAT 仍可用）
      </StatusBanner>
    );
  }

  const relTime = formatCompactRelative(lastConnectedAt);
  const connected = Boolean(relTime);
  const connLabel = connected
    ? `已接入 · 最近 ${relTime}${lastClientHint ? ` · ${lastClientHint}` : ''}`
    : '未检测到调用';
  const snippet = buildHarnessSnippet(client, endpointUrl, tokenInMemory || '<YOUR_RWB_MCP_TOKEN>');

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(snippet);
      setCopied(true);
      globalThis.setTimeout(() => setCopied(false), 1600);
      notifyToast('接入命令已复制', { tone: 'success', duration: 2200, dedupeKey: 'harness-copy' });
    } catch {
      notifyToast('剪贴板不可用，请手动复制', { tone: 'warning' });
    }
  };

  return (
    <div className="rwb-harness-panel" data-harness-onboarding-panel="">
      <div className="rwb-harness-top">
        <SegmentedControl
          label="选择外部 Agent"
          hideLegend
          gliding
          size="sm"
          value={client}
          options={HARNESS_CLIENT_OPTIONS}
          onChange={(next) => setClient(next as HarnessClientKind)}
        />
        <span
          className={`rwb-harness-conn-pill${connected ? ' is-connected' : ''}`}
          data-harness-connection={connected ? 'connected' : 'idle'}
          role="status"
        >
          <span className={`rwb-acct-dot${connected ? ' is-online' : ''}`} aria-hidden="true" />
          <span>{connLabel}</span>
        </span>
      </div>

      <pre className="rwb-harness-code">
        <code>{snippet}</code>
      </pre>

      <div className="rwb-harness-actions">
        <span className="rwb-acct-meta">
          {tokenInMemory
            ? '已自动填入当前新建令牌（仅本次展示，不会保存本地）'
            : client === 'cursor'
              ? '写入 .cursor/mcp.json 并替换 <YOUR_RWB_MCP_TOKEN>'
              : '运行前将 <YOUR_RWB_MCP_TOKEN> 替换为个人令牌'}
        </span>
        <div className="rwb-acct-row-right">
          {!tokenInMemory && onCreateTokenClick ? (
            <Button size="sm" variant="secondary" onClick={onCreateTokenClick}>
              生成令牌
            </Button>
          ) : null}
          {!tokenInMemory && showTokenLink ? (
            <a
              className="rwb-button"
              data-size="sm"
              data-variant="secondary"
              href={sanitizeHref('#/account')}
            >
              前往生成令牌
            </a>
          ) : null}
          <Button
            size="sm"
            variant="primary"
            data-harness-copy-cmd=""
            onClick={() => void handleCopy()}
          >
            <ShellIcon name={copied ? 'check' : 'copy'} />
            <span>{copied ? '已复制' : '复制命令'}</span>
          </Button>
        </div>
      </div>
    </div>
  );
}
