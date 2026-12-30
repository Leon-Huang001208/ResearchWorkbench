import React, { useMemo, useState } from 'react';
import { ShellIcon } from '../icons';

const WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日'] as const;
const MONTH_NAMES = ['1月', '2月', '3月', '4月', '5月', '6月', '7月', '8月', '9月', '10月', '11月', '12月'] as const;

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

function toIso(year: number, monthIndex: number, day: number): string {
  return `${year}-${pad2(monthIndex + 1)}-${pad2(day)}`;
}

function parseIso(iso?: string): { year: number; month: number; day: number } | null {
  if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null;
  const [y, m, d] = iso.split('-').map(Number);
  if (!y || !m || !d || m < 1 || m > 12 || d < 1 || d > 31) return null;
  return { year: y, month: m - 1, day: d };
}

function todayIso(): string {
  const now = new Date();
  return toIso(now.getFullYear(), now.getMonth(), now.getDate());
}

function formatSummaryRange(start: string, end: string): string {
  if (!start) return '请选择起始日期';
  if (!end) return `${start} — 至今`;
  if (start.slice(0, 4) === end.slice(0, 4)) return `${start} — ${end.slice(5)}`;
  return `${start} — ${end}`;
}

interface DayCell {
  iso: string;
  day: number;
  inMonth: boolean;
  disabled: boolean;
}

function buildMonthGrid(year: number, month: number, maxDate: string): DayCell[] {
  const firstOfMonth = new Date(year, month, 1);
  // Monday-first weekday offset (0 = Mon ... 6 = Sun)
  const leading = (firstOfMonth.getDay() + 6) % 7;
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const prevMonthDate = new Date(year, month, 0);
  const prevYear = prevMonthDate.getFullYear();
  const prevMonth = prevMonthDate.getMonth();
  const prevDays = prevMonthDate.getDate();

  const cells: DayCell[] = [];
  for (let i = leading - 1; i >= 0; i -= 1) {
    const d = prevDays - i;
    const iso = toIso(prevYear, prevMonth, d);
    cells.push({ iso, day: d, inMonth: false, disabled: iso > maxDate });
  }
  for (let d = 1; d <= daysInMonth; d += 1) {
    const iso = toIso(year, month, d);
    cells.push({ iso, day: d, inMonth: true, disabled: iso > maxDate });
  }
  const nextMonthDate = new Date(year, month + 1, 1);
  const nextYear = nextMonthDate.getFullYear();
  const nextMonth = nextMonthDate.getMonth();
  const totalCells = cells.length <= 35 ? 35 : 42;
  for (let d = 1; cells.length < totalCells; d += 1) {
    const iso = toIso(nextYear, nextMonth, d);
    cells.push({ iso, day: d, inMonth: false, disabled: iso > maxDate });
  }
  return cells;
}

export function FinGPTDateRangeCalendar({
  initialStart,
  initialEnd,
  onBack,
  onApply,
}: {
  initialStart?: string;
  initialEnd?: string;
  onBack?: () => void;
  onApply: (range: { startDate: string; endDate?: string }) => void;
}) {
  const maxIso = useMemo(() => todayIso(), []);
  const maxParsed = useMemo(() => parseIso(maxIso)!, [maxIso]);

  const initStart = initialStart && initialStart <= maxIso ? initialStart : '';
  const initEnd = initialEnd && initialEnd <= maxIso && (!initStart || initialEnd > initStart) ? initialEnd : '';

  const [startDate, setStartDate] = useState(initStart);
  const [endDate, setEndDate] = useState(initEnd);
  const [hoverDate, setHoverDate] = useState('');
  const [pickingEnd, setPickingEnd] = useState(false);
  const [ymPickerOpen, setYmPickerOpen] = useState(false);

  const anchor = parseIso(initEnd || initStart) || maxParsed;
  const [viewYear, setViewYear] = useState(anchor.year);
  const [viewMonth, setViewMonth] = useState(anchor.month);

  const cells = useMemo(() => buildMonthGrid(viewYear, viewMonth, maxIso), [viewYear, viewMonth, maxIso]);

  const canNextMonth =
    viewYear < maxParsed.year || (viewYear === maxParsed.year && viewMonth < maxParsed.month);

  const stepMonth = (delta: number) => {
    const dt = new Date(viewYear, viewMonth + delta, 1);
    const ny = dt.getFullYear();
    const nm = dt.getMonth();
    if (ny > maxParsed.year || (ny === maxParsed.year && nm > maxParsed.month)) return;
    setViewYear(ny);
    setViewMonth(nm);
  };

  const handleDayClick = (iso: string) => {
    if (iso > maxIso) return;
    if (!pickingEnd || !startDate) {
      setStartDate(iso);
      setEndDate('');
      setPickingEnd(true);
      return;
    }
    if (iso === startDate) {
      setEndDate('');
      setPickingEnd(false);
      return;
    }
    if (iso < startDate) {
      setEndDate(startDate);
      setStartDate(iso);
    } else {
      setEndDate(iso);
    }
    setPickingEnd(false);
    setHoverDate('');
  };

  // Effective range for highlighting (including live hover preview while picking end date)
  let rangeStart = startDate;
  let rangeEnd = endDate;
  if (pickingEnd && startDate && hoverDate && hoverDate !== startDate) {
    if (hoverDate < startDate) {
      rangeStart = hoverDate;
      rangeEnd = startDate;
    } else {
      rangeStart = startDate;
      rangeEnd = hoverDate;
    }
  }

  const yearChoices = useMemo(() => {
    const years: number[] = [];
    for (let y = maxParsed.year; y >= maxParsed.year - 9; y -= 1) years.push(y);
    return years;
  }, [maxParsed.year]);

  const canApply = Boolean(startDate && startDate <= maxIso && (!endDate || endDate > startDate));

  return (
    <div className="fg-cal" data-compare-date-panel="true">
      <div className="fg-cal-top">
        {onBack ? (
          <button type="button" className="fg-cal-back" onClick={onBack}>
            ← 预设
          </button>
        ) : (
          <span className="fg-cal-title">自定义区间</span>
        )}
        <span className="fg-cal-summary is-num" data-compare-cal-summary="true">
          {formatSummaryRange(startDate, endDate)}
        </span>
      </div>

      <div className="fg-cal-nav">
        <button
          type="button"
          className="fg-cal-nav-btn"
          aria-label="上一年"
          onClick={() => setViewYear((y) => Math.max(maxParsed.year - 15, y - 1))}
        >
          «
        </button>
        <button
          type="button"
          className="fg-cal-nav-btn"
          aria-label="上一月"
          onClick={() => stepMonth(-1)}
        >
          ‹
        </button>
        <button
          type="button"
          className={`fg-cal-ym-btn${ymPickerOpen ? ' is-open' : ''}`}
          data-compare-cal-ym="true"
          aria-expanded={ymPickerOpen}
          onClick={() => setYmPickerOpen((v) => !v)}
        >
          <span className="is-num">
            {viewYear}年 {viewMonth + 1}月
          </span>
          <ShellIcon name="chevronDown" className="ui-icon fg-cal-ym-chev" />
        </button>
        <button
          type="button"
          className="fg-cal-nav-btn"
          aria-label="下一月"
          disabled={!canNextMonth}
          onClick={() => stepMonth(1)}
        >
          ›
        </button>
        <button
          type="button"
          className="fg-cal-nav-btn"
          aria-label="下一年"
          disabled={viewYear >= maxParsed.year}
          onClick={() => {
            const ny = Math.min(maxParsed.year, viewYear + 1);
            setViewYear(ny);
            if (ny === maxParsed.year && viewMonth > maxParsed.month) setViewMonth(maxParsed.month);
          }}
        >
          »
        </button>
      </div>

      {ymPickerOpen ? (
        <div className="fg-cal-ym-panel" data-compare-cal-ym-panel="true">
          <div className="fg-cal-year-row">
            {yearChoices.map((y) => (
              <button
                key={y}
                type="button"
                className={`fg-cal-ym-cell is-num${y === viewYear ? ' is-active' : ''}`}
                onClick={() => {
                  setViewYear(y);
                  if (y === maxParsed.year && viewMonth > maxParsed.month) setViewMonth(maxParsed.month);
                }}
              >
                {y}
              </button>
            ))}
          </div>
          <div className="fg-cal-month-grid">
            {MONTH_NAMES.map((label, idx) => {
              const disabled = viewYear === maxParsed.year && idx > maxParsed.month;
              return (
                <button
                  key={label}
                  type="button"
                  disabled={disabled}
                  className={`fg-cal-ym-cell${idx === viewMonth ? ' is-active' : ''}`}
                  onClick={() => {
                    setViewMonth(idx);
                    setYmPickerOpen(false);
                  }}
                >
                  {label}
                </button>
              );
            })}
          </div>
        </div>
      ) : (
        <>
          <div className="fg-cal-weekdays" aria-hidden="true">
            {WEEKDAYS.map((w) => (
              <span key={w} className="fg-cal-weekday">
                {w}
              </span>
            ))}
          </div>

          <div
            className="fg-cal-grid"
            role="grid"
            aria-label={`${viewYear}年${viewMonth + 1}月`}
            onMouseLeave={() => setHoverDate('')}
          >
            {cells.map((cell) => {
              const isStart = Boolean(rangeStart && cell.iso === rangeStart);
              const isEnd = Boolean(rangeEnd && cell.iso === rangeEnd);
              const inRange = Boolean(
                rangeStart && rangeEnd && cell.iso > rangeStart && cell.iso < rangeEnd,
              );
              const isToday = cell.iso === maxIso;
              const cls = [
                'fg-cal-day',
                'is-num',
                !cell.inMonth ? 'is-outside' : '',
                isToday ? 'is-today' : '',
                inRange ? 'is-in-range' : '',
                isStart ? 'is-start' : '',
                isEnd ? 'is-end' : '',
                isStart && rangeEnd && rangeEnd !== rangeStart ? 'has-range-right' : '',
                isEnd && rangeStart && rangeEnd !== rangeStart ? 'has-range-left' : '',
              ]
                .filter(Boolean)
                .join(' ');
              return (
                <button
                  key={cell.iso}
                  type="button"
                  disabled={cell.disabled}
                  className={cls}
                  data-cal-date={cell.iso}
                  aria-label={cell.iso}
                  aria-pressed={isStart || isEnd}
                  onMouseEnter={() => {
                    if (pickingEnd && !cell.disabled) setHoverDate(cell.iso);
                  }}
                  onClick={() => handleDayClick(cell.iso)}
                >
                  <span className="fg-cal-day-num">{cell.day}</span>
                </button>
              );
            })}
          </div>
        </>
      )}

      <div className="fg-cal-foot">
        <div className="fg-cal-foot-left">
          {endDate ? (
            <button
              type="button"
              className="fg-cal-link"
              onClick={() => {
                setEndDate('');
                setPickingEnd(false);
              }}
            >
              设至今日
            </button>
          ) : (
            <span className="fg-cal-hint">{pickingEnd ? '再点一日定截止，或直接应用至今' : '点选起始与截止日期'}</span>
          )}
        </div>
        <button
          type="button"
          className="fg-cal-apply"
          data-compare-date-apply="true"
          disabled={!canApply}
          onClick={() => {
            if (!canApply) return;
            onApply({ startDate, endDate: endDate || undefined });
          }}
        >
          应用
        </button>
      </div>
    </div>
  );
}
