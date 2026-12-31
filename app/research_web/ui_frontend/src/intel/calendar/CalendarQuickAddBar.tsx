import type React from 'react';
import { Button, Select } from '../../components';

export interface CalendarQuickAddBarProps {
  titleInputRef: React.RefObject<HTMLInputElement | null>;
  title: string;
  date: string;
  fallbackDate: string;
  category: 'events' | 'macro' | 'company' | 'holidays';
  stockCode: string;
  busy: boolean;
  onTitleChange: (val: string) => void;
  onDateChange: (val: string) => void;
  onCategoryChange: (val: 'events' | 'macro' | 'company' | 'holidays') => void;
  onStockCodeChange: (val: string) => void;
  onSubmit: (e?: React.FormEvent) => void;
  onCancel: () => void;
}

export function CalendarQuickAddBar({
  titleInputRef,
  title,
  date,
  fallbackDate,
  category,
  stockCode,
  busy,
  onTitleChange,
  onDateChange,
  onCategoryChange,
  onStockCodeChange,
  onSubmit,
  onCancel,
}: CalendarQuickAddBarProps) {
  return (
    <form className="rwb-cal2-quick-add" onSubmit={(e) => onSubmit(e)}>
      <input
        ref={titleInputRef}
        type="text"
        className="rwb-cal2-input is-title"
        value={title}
        onChange={(e) => onTitleChange(e.target.value)}
        placeholder="输入自定义事件名称（如：英伟达 GTC / 公司调研 / 政策窗口）"
        maxLength={180}
      />
      <input
        type="date"
        className="rwb-cal2-input is-date"
        value={date || fallbackDate}
        onChange={(e) => onDateChange(e.target.value)}
        aria-label="事件日期"
      />
      <Select
        value={category}
        onChange={(e) => onCategoryChange(e.target.value as 'events' | 'macro' | 'company' | 'holidays')}
        aria-label="事件类别"
        className="rwb-cal2-select"
      >
        <option value="events">活动与赛事</option>
        <option value="macro">宏观经济</option>
        <option value="company">公司与交易</option>
        <option value="holidays">节假与休市</option>
      </Select>
      <input
        type="text"
        className="rwb-cal2-input is-code"
        value={stockCode}
        onChange={(e) => onStockCodeChange(e.target.value)}
        placeholder="关联代码（可选）"
        maxLength={20}
      />
      <Button type="submit" variant="primary" size="sm" pending={busy}>
        保存
      </Button>
      <Button type="button" variant="ghost" size="sm" onClick={onCancel}>
        取消
      </Button>
    </form>
  );
}
