import type { CalendarFeedPayload, CalendarViewMode } from './types';

export interface CalendarPeriodOverviewProps {
  viewMode: CalendarViewMode;
  feed: CalendarFeedPayload | null;
  loading: boolean;
  selectedDay: string | null;
  onSelectDay: (day: string | null) => void;
}

export function CalendarPeriodOverview({
  viewMode,
  feed,
  loading,
  selectedDay,
  onSelectDay,
}: CalendarPeriodOverviewProps) {
  if (viewMode === 'week') {
    return (
      <div className="rwb-cal2-week-strip" role="tablist" aria-label="本周7日分布">
        <button
          type="button"
          role="tab"
          aria-selected={selectedDay === null}
          className={`rwb-cal2-day-cell${selectedDay === null ? ' is-active' : ''}`}
          onClick={() => onSelectDay(null)}
        >
          <div className="rwb-cal2-day-head">
            <span className="rwb-cal2-day-wk">整周</span>
          </div>
          {loading && !feed ? (
            <span className="rwb-skel-bar is-col-sm" aria-hidden="true" />
          ) : (
            <>
              <strong className="rwb-cal2-day-num">{feed?.summary.week_total ?? 0} 项</strong>
              <div className="rwb-cal2-day-labels">
                {(feed?.summary.week_holding ?? 0) > 0 ? (
                  <span className="is-hold" data-cal-summary="holding">
                    持仓 {feed?.summary.week_holding}
                  </span>
                ) : null}
                {(feed?.summary.week_high ?? 0) > 0 ? (
                  <span className="is-imp">重磅 {feed?.summary.week_high}</span>
                ) : null}
                {(feed?.summary.week_watchlist ?? 0) > 0 ? (
                  <span className="is-wl">自选 {feed?.summary.week_watchlist}</span>
                ) : null}
              </div>
            </>
          )}
        </button>

        {loading && !feed
          ? [0, 1, 2, 3, 4, 5, 6].map((idx) => (
              <div key={idx} className="rwb-cal2-day-cell is-skel" aria-hidden="true">
                <span className="rwb-skel-bar is-col-sm" />
                <span className="rwb-skel-bar is-col-md" />
              </div>
            ))
          : (feed?.days || []).slice(0, 7).map((d) => {
              const isActive = selectedDay === d.date;
              const holdingCnt = d.holding_count ?? 0;
              return (
                <button
                  key={d.date}
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  className={`rwb-cal2-day-cell${isActive ? ' is-active' : ''}${d.is_today ? ' is-today' : ''}`}
                  onClick={() => onSelectDay(isActive ? null : d.date)}
                >
                  <div className="rwb-cal2-day-head">
                    <span className="rwb-cal2-day-wk">{d.weekday}</span>
                    {d.is_today ? (
                      <span className="rwb-cal2-today-tag">今日</span>
                    ) : d.holiday_badge ? (
                      <span className="rwb-cal2-hol-tag">{d.holiday_badge}</span>
                    ) : (
                      <span className="rwb-cal2-day-cnt">{d.total}</span>
                    )}
                  </div>
                  <strong className="rwb-cal2-day-num">{d.label}</strong>
                  <div className="rwb-cal2-day-labels">
                    {holdingCnt > 0 ? <span className="is-hold">持仓 {holdingCnt}</span> : null}
                    {d.high_count > 0 ? <span className="is-imp">重磅 {d.high_count}</span> : null}
                    {d.watchlist_count > 0 ? <span className="is-wl">自选 {d.watchlist_count}</span> : null}
                  </div>
                </button>
              );
            })}
      </div>
    );
  }

  return (
    <div className="rwb-cal2-month-wrap" aria-label="月历视图">
      <div className="rwb-cal2-month-weekdays">
        {['周一', '周二', '周三', '周四', '周五', '周六', '周日'].map((wk) => (
          <span key={wk}>{wk}</span>
        ))}
      </div>
      <div className="rwb-cal2-month-grid">
        {(feed?.days || []).map((d) => {
          const isActive = selectedDay === d.date;
          const hasHol = Boolean(d.holiday_badge);
          const holdingCnt = d.holding_count ?? 0;
          const hasHoldingTag = (d.highlights || []).some((h) => h.tone === 'holding');
          return (
            <button
              key={d.date}
              type="button"
              className={`rwb-cal2-mcell${d.in_month === false ? ' is-dim' : ''}${hasHol ? ' is-hol' : ''}${isActive ? ' is-active' : ''}`}
              onClick={() => onSelectDay(isActive ? null : d.date)}
            >
              <div className="rwb-cal2-mcell-top">
                <span className="rwb-cal2-mcell-day">{d.day_num ?? Number(d.date.slice(8))}</span>
                {d.is_today ? (
                  <span className="rwb-cal2-today-tag">今</span>
                ) : d.total > 0 ? (
                  <span className="rwb-cal2-day-cnt">{d.total}</span>
                ) : null}
              </div>
              {holdingCnt > 0 && !hasHoldingTag ? (
                <span className="rwb-cal2-mtag is-holding">持仓 {holdingCnt}</span>
              ) : null}
              {(d.highlights || []).slice(0, 2).map((h, i) => (
                <span key={i} className={`rwb-cal2-mtag is-${h.tone}`} data-tooltip={h.label}>
                  {h.label}
                </span>
              ))}
            </button>
          );
        })}
      </div>
    </div>
  );
}
