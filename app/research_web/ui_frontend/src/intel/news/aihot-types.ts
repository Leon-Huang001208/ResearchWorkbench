import type {
  NewsCenterLogicTheme,
  NewsCenterMatchedAsset,
} from '../../AlphaDeskNewsCenter';

export type NewsWorkspaceMode = 'flash' | 'aihot';
export type AihotDigestKind = 'daily' | 'weekly' | 'monthly';

export interface RemoteAihotTopic {
  rank: number;
  id: string;
  story_id: string;
  title: string;
  source_name: string;
  source_count: number;
  signal_count: number;
  participant_count?: number;
  source_names?: string[];
  latest_at?: string | null;
  original_url?: string | null;
  aihot_url?: string | null;
  story_url?: string | null;
}

export interface RemoteAihotSummary {
  available?: boolean;
  stale?: boolean;
  retrieved_at?: string;
  daily_date?: string | null;
  daily_lead?: { title?: string; summary?: string };
  summary?: string;
  hot_topics?: RemoteAihotTopic[];
  badge?: string;
}

export interface RemoteAihotDigestItem {
  id?: string;
  title: string;
  summary?: string;
  source_name?: string;
  original_url?: string | null;
  aihot_url?: string | null;
}

export interface RemoteAihotDigest {
  kind: AihotDigestKind;
  date?: string | null;
  stale?: boolean;
  retrieved_at?: string;
  aihot_url?: string;
  lead?: { title?: string; summary?: string };
  sections?: Array<{
    label: string;
    items: RemoteAihotDigestItem[];
  }>;
  flashes?: Array<{
    id?: string;
    title: string;
    summary?: string;
    original_url?: string | null;
    aihot_url?: string | null;
  }>;
}

export interface RemoteAihotStory {
  story_id: string;
  title: string;
  digest?: string;
  why_hot?: string;
  latest_at?: string | null;
  aihot_url?: string;
  timeline?: Array<{
    title: string;
    summary?: string;
    published_at?: string | null;
    source_name?: string;
    original_url?: string | null;
  }>;
}

export interface LogicThemeRecord {
  slug: string;
  name: string;
  archived?: boolean;
  sw1_industries?: string[];
  chain?: string[];
  nodes?: Array<{ label?: string; name?: string }>;
}

export interface AihotCardItem {
  key: string;
  title: string;
  summary: string;
  sourceName: string;
  sourceTooltip?: string;
  sectionLabel: string;
  externalUrl?: string;
  compactUrlHint?: string;
  storyId?: string;
  sourceCount?: number;
  signalCount?: number;
  matchedHoldings: NewsCenterMatchedAsset[];
  matchedWatchlist: NewsCenterMatchedAsset[];
  matchedThemes: NewsCenterLogicTheme[];
  compact: boolean;
  date?: string;
}

export interface AihotLeadModel {
  title: string;
  summary: string;
  rawTitleKey: string;
  displayTitleKey: string;
  storyId?: string;
  sourceCount?: number;
  signalCount?: number;
}

export interface AihotSectionGroup {
  label: string;
  items: AihotCardItem[];
}

export interface HotTopicLookup {
  byTitle: Map<string, RemoteAihotTopic>;
  byUrl: Map<string, RemoteAihotTopic>;
  byHandle: Map<string, RemoteAihotTopic>;
}
