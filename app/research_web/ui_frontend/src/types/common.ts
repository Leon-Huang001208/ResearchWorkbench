export type WorkspaceNoticeTone = 'info' | 'success' | 'warning' | 'error';

export interface WorkspaceNotice {
  id?: string;
  tone: WorkspaceNoticeTone;
  text: string;
}

export interface WorkspaceOption {
  value: string;
  label: string;
  description?: string;
  disabled?: boolean;
  disabledReason?: string;
  group?: string;
  family?: 'external_harness' | 'builtin';
  harnessId?: string;
  statusLabel?: string;
  meta?: string;
}

export interface WorkspaceLink {
  label: string;
  href: string;
  variant?: 'default' | 'primary' | 'ghost';
  meta?: string;
}

export interface WorkspaceBadge {
  label: string;
  tone?: 'default' | 'accent' | 'success' | 'warning' | 'danger';
}

export interface WorkspaceMetric {
  label: string;
  value: string;
  change?: string;
  tone?: 'default' | 'up' | 'down' | 'warn';
  meta?: string;
}
