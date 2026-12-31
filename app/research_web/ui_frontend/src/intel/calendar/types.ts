export type CalendarTabId = 'all' | 'macro' | 'company' | 'events' | 'holidays';
export type CalendarViewMode = 'week' | 'month';

export interface CalendarDayHighlight {
  label: string;
  tone: 'holding' | 'holiday' | 'high' | 'watchlist' | 'event';
}

export interface CalendarDaySummary {
  date: string;
  day_num?: number;
  label: string;
  weekday: string;
  in_month?: boolean;
  is_today: boolean;
  total: number;
  high_count: number;
  watchlist_count: number;
  holding_count?: number;
  holiday_badge?: string;
  highlights?: CalendarDayHighlight[];
}

export interface CalendarDeliveryChannel {
  id: string;
  name: string;
  kind: string;
  enabled: boolean;
}

export interface CalendarFeedItem {
  id: string;
  date: string;
  end_date: string | null;
  time_label: string;
  title: string;
  original_title?: string | null;
  category: 'macro' | 'company' | 'events' | 'holidays' | 'exchange' | 'catalyst';
  category_label: string;
  sub_category?: string;
  kind_badge?: string;
  holiday_badge?: string;
  region: string;
  region_label: string;
  currency: string;
  importance: 'high' | 'medium' | 'low';
  previous: string | null;
  forecast: string | null;
  actual: string | null;
  surprise_direction?: 'up' | 'down' | 'flat' | 'pending';
  metric_primary?: string;
  metric_secondary?: string;
  imminent_label?: string;
  is_holding?: boolean;
  is_watchlist: boolean;
  is_logic_node?: boolean;
  logic_theme_slug?: string;
  logic_theme_name?: string;
  logic_entity_symbol?: string;
  bookmarked?: boolean;
  is_custom?: boolean;
  stock_code: string;
  stock_name: string;
  sector_tag?: string;
  source: string;
  source_url: string | null;
  summary: string;
  event_study_hint: string;
  days_until?: number;
}

export interface CalendarFeedPayload {
  view?: CalendarViewMode;
  anchor_date: string;
  today: string;
  week_start: string;
  week_end: string;
  range_start?: string;
  range_end?: string;
  month_label?: string;
  days: CalendarDaySummary[];
  items: CalendarFeedItem[];
  upcoming_holidays?: CalendarFeedItem[];
  upcoming_highlights: CalendarFeedItem[];
  delivery_channels?: CalendarDeliveryChannel[];
  summary: {
    week_total: number;
    week_high: number;
    week_watchlist: number;
    week_holding?: number;
    total_loaded: number;
  };
  sources_status: Array<{ id: string; label: string; status: string; count: number }>;
  retrieved_at?: string;
}

export interface CalendarMacroTrendPoint {
  date: string;
  value: number;
}

export interface CalendarMacroTrendPayload {
  available: boolean;
  series_key: string;
  series_name: string;
  unit: string;
  frequency: string;
  latest_value: number | null;
  previous_value: number | null;
  delta: number | null;
  points: CalendarMacroTrendPoint[];
}

export interface CalendarRelatedNewsItem {
  id: string;
  title: string;
  ts: number;
  src: string;
  url: string;
  text: string;
}

export interface CalendarRelatedNewsPayload {
  items: CalendarRelatedNewsItem[];
  query: string;
  stock_code: string;
}

export interface CalendarPushResponse {
  pushed: boolean;
  dry_run: boolean;
  days: number;
  item_count: number;
  title: string;
  markdown: string;
  channel_id: string | null;
  channel_name?: string;
  channels?: CalendarDeliveryChannel[];
  reason?: 'channel_not_configured' | 'delivery_failed' | string;
  message?: string;
}
