// Facade re-exporting domain workspace types from ./types/*
import type { EventLabSectionPropsContract } from './types/event-lab';
import type { IntelWorkspacePropsContract } from './types/intel';
import type { SimulationWorkspacePropsContract } from './types/simulation';
import type { SkillsWorkspacePropsContract } from './types/skills';
import type { ReportsWorkspacePropsContract } from './types/reports';
import type {
  AccountHistoryWorkspacePropsContract,
  OperationsWorkspacePropsContract,
  OverlaysHostPropsContract,
  ProgressWorkspacePropsContract,
} from './types/operations';

export * from './types/common';
export * from './types/fingpt';
export * from './types/market';
export * from './types/asset';
export * from './types/event-lab';
export * from './types/intel';
export * from './types/simulation';
export * from './types/skills';
export * from './types/reports';
export * from './types/operations';
export * from './types/governance';

export interface EventLabSectionProps extends EventLabSectionPropsContract {}
export interface IntelWorkspaceProps extends IntelWorkspacePropsContract {}
export interface SimulationWorkspaceProps extends SimulationWorkspacePropsContract {}
export interface SkillsWorkspaceProps extends SkillsWorkspacePropsContract {}
export interface ReportsWorkspaceProps extends ReportsWorkspacePropsContract {}
export interface OperationsWorkspaceProps extends OperationsWorkspacePropsContract {}
export interface ProgressWorkspaceProps extends ProgressWorkspacePropsContract {}
export interface AccountHistoryWorkspaceProps extends AccountHistoryWorkspacePropsContract {}
export interface OverlaysHostProps extends OverlaysHostPropsContract {}
