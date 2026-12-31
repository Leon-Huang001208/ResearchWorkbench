import type { SkillsWorkspaceProps } from '../workspace-types';

export interface SkillsWorkspaceComponentProps extends SkillsWorkspaceProps {
  onMountPluginHost?: (el: HTMLElement | null) => void;
  onCapabilityVersionAction?: (
    id: string,
    action: 'versions' | 'versionDetail' | 'rollback',
    version?: number,
  ) => void;
}
