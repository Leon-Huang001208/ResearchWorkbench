import { Component, Fragment, type ErrorInfo, type ReactNode } from 'react';
import { Button, CopyableCode } from '../components';
import { ShellIcon } from '../icons';
import '../styles/wave5-collab-ux.css';

const SECRET_ERROR_PATTERNS: Array<[RegExp, string]> = [
  [/Bearer\s+[A-Za-z0-9._~+/=-]+/gi, 'Bearer [redacted]'],
  [/\bsk-[A-Za-z0-9_-]{8,}\b/g, '[redacted-key]'],
  [/\b(?:api[_-]?key|token|secret|password|authorization)\s*[:=]\s*[^\s,;'"&]+/gi, '[redacted]'],
];

const LAST_REQUEST_ID_KEY = '__RWB_LAST_REQUEST_ID__';
let fallbackCounter = 0;

export function sanitizeWorkspaceErrorMessage(error: unknown): string {
  const raw =
    error instanceof Error
      ? error.message || error.name
      : typeof error === 'string'
        ? error
        : '';
  let cleaned = raw.replace(/\s+/g, ' ').trim();
  for (const [pattern, replacement] of SECRET_ERROR_PATTERNS) {
    cleaned = cleaned.replace(pattern, replacement);
  }
  if (cleaned.length > 180) {
    cleaned = `${cleaned.slice(0, 177).trimEnd()}...`;
  }
  return cleaned;
}

export function recordWorkspaceRequestId(requestId: string | null | undefined): void {
  const cleaned = String(requestId || '').trim();
  if (!cleaned) return;
  try {
    (globalThis as Record<string, unknown>)[LAST_REQUEST_ID_KEY] = cleaned.slice(0, 96);
  } catch {
    /* ignore restricted globals */
  }
}

export function resolveWorkspaceRequestId(
  explicitId?: string | null,
  moduleKey = 'workspace',
): string {
  const explicit = String(explicitId || '').trim();
  if (explicit) return explicit.slice(0, 96);
  try {
    const stored = (globalThis as Record<string, unknown>)[LAST_REQUEST_ID_KEY];
    if (typeof stored === 'string' && stored.trim()) {
      return stored.trim().slice(0, 96);
    }
  } catch {
    /* ignore restricted globals */
  }
  fallbackCounter += 1;
  const safeMod = String(moduleKey || 'workspace')
    .replace(/[^a-zA-Z0-9_-]/g, '')
    .slice(0, 20) || 'workspace';
  return `rwb-ui-${safeMod}-${fallbackCounter}`;
}

export interface WorkspaceErrorBoundaryProps {
  moduleKey: string;
  moduleLabel?: string;
  requestId?: string | null;
  retryLabel?: string;
  fallbackHref?: string;
  onRetry?: () => void;
  children: ReactNode;
}

interface WorkspaceErrorBoundaryState {
  hasError: boolean;
  errorSummary: string;
  requestId: string;
  retryNonce: number;
}

export class WorkspaceErrorBoundary extends Component<
  WorkspaceErrorBoundaryProps,
  WorkspaceErrorBoundaryState
> {
  constructor(props: WorkspaceErrorBoundaryProps) {
    super(props);
    this.state = { hasError: false, errorSummary: '', requestId: '', retryNonce: 0 };
  }

  static getDerivedStateFromError(error: unknown): Partial<WorkspaceErrorBoundaryState> {
    return {
      hasError: true,
      errorSummary: sanitizeWorkspaceErrorMessage(error),
    };
  }

  componentDidUpdate(prevProps: WorkspaceErrorBoundaryProps) {
    if (prevProps.moduleKey !== this.props.moduleKey && this.state.hasError) {
      this.setState({ hasError: false, errorSummary: '', requestId: '' });
    }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    const reqId = resolveWorkspaceRequestId(this.props.requestId, this.props.moduleKey);
    if (this.state.requestId !== reqId) {
      this.setState({ requestId: reqId });
    }
    const stackLines = String(info?.componentStack || '')
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean)
      .slice(0, 4);
    try {
      globalThis.console?.error?.('[ResearchWeb] workspace_render_failed', {
        module: this.props.moduleKey,
        requestId: reqId,
        errorName: error?.name || 'Error',
        message: sanitizeWorkspaceErrorMessage(error),
        componentStack: stackLines,
      });
    } catch {
      /* ignore console failures in restricted hosts */
    }
  }

  private handleRetry = () => {
    this.props.onRetry?.();
    this.setState((prev) => ({
      hasError: false,
      errorSummary: '',
      requestId: '',
      retryNonce: prev.retryNonce + 1,
    }));
  };

  render() {
    if (this.state.hasError) {
      const heading = this.props.moduleLabel
        ? `${this.props.moduleLabel}模块加载异常`
        : '当前模块加载异常';
      const displayRequestId =
        this.state.requestId || resolveWorkspaceRequestId(this.props.requestId, this.props.moduleKey);
      const retryLabel = this.props.retryLabel || '重新加载当前模块';
      const fallbackHref = this.props.fallbackHref || '#/market';

      return (
        <div
          className="page-content rwb-workspace-error-boundary"
          role="alert"
          data-workspace-error-boundary={this.props.moduleKey}
          data-error-request-id={displayRequestId}
        >
          <div className="rwb-workspace-error-panel">
            <div className="rwb-workspace-error-head">
              <span className="rwb-workspace-error-icon" aria-hidden="true">
                <ShellIcon name="warning" className="ui-icon" />
              </span>
              <h2 className="rwb-workspace-error-title">{heading}</h2>
            </div>
            <p className="rwb-workspace-error-desc">
              已隔离此工作区异常，侧边栏及其他模块仍可正常切换与使用。
            </p>
            <div className="rwb-workspace-error-request-row">
              <span className="rwb-workspace-error-request-label">Request-Id</span>
              <CopyableCode
                value={displayRequestId}
                label={`复制 Request-Id ${displayRequestId}`}
                toastMessage="已复制 Request-Id"
                className="rwb-workspace-error-request-code"
              />
            </div>
            {this.state.errorSummary ? (
              <p className="rwb-workspace-error-detail">{this.state.errorSummary}</p>
            ) : null}
            <div className="rwb-workspace-error-actions">
              <Button
                variant="primary"
                size="sm"
                data-workspace-error-retry=""
                onClick={this.handleRetry}
              >
                <ShellIcon name="refresh" className="ui-icon" />
                <span>{retryLabel}</span>
              </Button>
              <a
                className="rwb-button rwb-button--secondary rwb-button--sm"
                href={fallbackHref}
                data-workspace-error-home=""
              >
                <span>返回市场全景</span>
              </a>
            </div>
          </div>
        </div>
      );
    }
    return <Fragment key={this.state.retryNonce}>{this.props.children}</Fragment>;
  }
}
