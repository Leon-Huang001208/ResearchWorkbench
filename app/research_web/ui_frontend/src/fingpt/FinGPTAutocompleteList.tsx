import React, { useEffect, useRef } from 'react';
import { FileTypeIcon } from '../FileTypeIcon';
import { InlineTokenGlyph, type AsOfPreset } from '../FinGPTRichComposer';
import { ShellIcon } from '../icons';
import type { FinGPTSkillItem } from '../fingpt-m2-types';
import { skillBadgeMeta } from './fingpt-helpers';
import type { MentionRowItem } from './fingpt-types';

export function FinGPTAutocompleteList({
  mode,
  loading,
  query,
  mentions,
  mentionCategories,
  mentionCategory,
  onSelectMentionCategory,
  skills,
  commands,
  asOfPresets,
  selectedSkillIds,
  activeIndex,
  onHoverIndex,
  onPickMention,
  onPickSkill,
  onPickAsOfPreset,
  onRunCommand,
}: {
  mode: 'mention' | 'skill' | 'slash' | 'asof';
  loading: boolean;
  query: string;
  mentions: MentionRowItem[];
  mentionCategories?: string[];
  mentionCategory?: string;
  onSelectMentionCategory?: (cat: string) => void;
  skills: FinGPTSkillItem[];
  commands: ReadonlyArray<{ id: string; command: string; description: string }>;
  asOfPresets: AsOfPreset[];
  selectedSkillIds: Set<string>;
  activeIndex: number;
  onHoverIndex: (idx: number) => void;
  onPickMention: (item: MentionRowItem) => void;
  onPickSkill: (skill: FinGPTSkillItem) => void;
  onPickAsOfPreset: (preset: AsOfPreset) => void;
  onRunCommand: (cmdId: string) => void;
}) {
  const listRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const activeEl = listRef.current?.querySelector<HTMLElement>('[data-active="true"]');
    activeEl?.scrollIntoView?.({ block: 'nearest' });
  }, [activeIndex, mode, query]);

  const ariaLabel =
    mode === 'mention'
      ? '引用标的、文件、知识库或研报'
      : mode === 'skill'
        ? '选择投研技能'
        : mode === 'asof'
          ? '选择历史研究时点'
          : '快捷指令';

  return (
    <div
      ref={listRef}
      className="fg-ac-popover"
      role="listbox"
      aria-label={ariaLabel}
      data-autocomplete-popover={mode}
      data-mention-popover={mode === 'mention' ? 'true' : undefined}
      data-skill-popover={mode === 'skill' ? 'true' : undefined}
      data-slash-popover={mode === 'slash' ? 'true' : undefined}
      data-asof-presets-popover={mode === 'asof' ? 'true' : undefined}
    >
      {mode === 'mention' ? (
        loading && mentions.length === 0 ? (
          <p className="fg-ac-empty">正在检索标的与投研资料…</p>
        ) : mentions.length === 0 ? (
          <p className="fg-ac-empty">{query ? `未找到匹配「${query}」的标的或资料` : '暂无可引用的会话文件或资料'}</p>
        ) : (
          <>
            {mentionCategories && mentionCategories.length >= 2 && onSelectMentionCategory && (
              <div className="fg-ac-filter-bar" role="tablist" aria-label="按品类筛选候选" data-mention-filter-bar="true">
                {['全部', ...mentionCategories].map((cat) => {
                  const selected = (mentionCategory || '全部') === cat;
                  return (
                    <button
                      key={cat}
                      type="button"
                      role="tab"
                      aria-selected={selected}
                      className="fg-ac-filter-chip"
                      data-mention-filter={cat}
                      data-active={selected ? 'true' : undefined}
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => onSelectMentionCategory(cat)}
                    >
                      {cat}
                    </button>
                  );
                })}
              </div>
            )}
            <div className="fg-ac-scroll-list">
              {mentions.map((item, idx) => {
                const active = idx === activeIndex;
                return (
                  <button
                    key={item.key}
                    type="button"
                    role="option"
                    aria-selected={active}
                    className="fg-ac-row"
                    data-ac-index={idx}
                    data-mention-option={item.key}
                    data-mention-kind={item.rowKind}
                    data-active={active ? 'true' : undefined}
                    onMouseEnter={() => onHoverIndex(idx)}
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => onPickMention(item)}
                  >
                    <span className="fg-ac-lead-icon" data-mention-icon={item.rowKind}>
                      {item.rowKind === 'ticker' ? (
                        <InlineTokenGlyph token={item.token} size={15} />
                      ) : (
                        <FileTypeIcon
                          name={item.fileName}
                          format={item.format}
                          sourceType={item.sourceType}
                          size={15}
                        />
                      )}
                    </span>
                    <span className="fg-ac-title">{item.title}</span>
                    {item.subtitle && <span className="fg-ac-desc is-num">{item.subtitle}</span>}
                    <span className="fg-ac-badge" data-mention-badge={item.groupLabel}>
                      <span>{item.groupLabel}</span>
                    </span>
                  </button>
                );
              })}
            </div>
          </>
        )
      ) : mode === 'skill' ? (
        loading ? (
          <p className="fg-ac-empty">正在读取投研技能目录…</p>
        ) : skills.length === 0 ? (
          <p className="fg-ac-empty">{query ? `未找到匹配「${query}」的技能` : '暂无可用投研技能'}</p>
        ) : (
          skills.map((sk, idx) => {
            const active = idx === activeIndex;
            const chosen = selectedSkillIds.has(sk.id);
            const badge = skillBadgeMeta(sk);
            return (
              <button
                key={sk.id}
                type="button"
                role="option"
                aria-selected={active}
                className="fg-ac-row"
                data-ac-index={idx}
                data-skill-option={sk.id}
                data-active={active ? 'true' : undefined}
                data-selected={chosen ? 'true' : undefined}
                onMouseEnter={() => onHoverIndex(idx)}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => onPickSkill(sk)}
              >
                <span className="fg-ac-lead-icon fg-ac-lead-icon--skill">
                  <InlineTokenGlyph token={{ kind: 'skill', id: sk.id, label: sk.name }} size={14} />
                </span>
                <span className="fg-ac-title">{sk.name || sk.id}</span>
                {sk.description && <span className="fg-ac-desc">{sk.description}</span>}
                <span className="fg-ac-badge" data-skill-badge={badge.label}>
                  <ShellIcon name={badge.icon} />
                  <span>{badge.label}</span>
                </span>
              </button>
            );
          })
        )
      ) : mode === 'asof' ? (
        <>
          {asOfPresets.map((preset, idx) => {
            const active = idx === activeIndex;
            return (
              <button
                key={preset.id}
                type="button"
                role="option"
                aria-selected={active}
                className="fg-ac-row"
                data-ac-index={idx}
                data-asof-preset={preset.date}
                data-active={active ? 'true' : undefined}
                onMouseEnter={() => onHoverIndex(idx)}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => onPickAsOfPreset(preset)}
              >
                <span className="fg-ac-lead-icon fg-ac-lead-icon--asof">
                  <InlineTokenGlyph token={{ kind: 'asof', date: preset.date, label: preset.label }} size={14} />
                </span>
                <span className="fg-ac-title">{preset.name}</span>
                <span className="fg-ac-desc is-num">{preset.date}</span>
                <span className="fg-ac-badge">历史时点</span>
              </button>
            );
          })}
          <p className="fg-ac-hint">支持直接输入 YYYY-MM-DD / YYYYMMDD / YYYY/MM/DD（合法历史日期自动成块）</p>
        </>
      ) : commands.length === 0 ? (
        <p className="fg-ac-empty">未找到匹配指令</p>
      ) : (
        commands.map((cmd, idx) => {
          const active = idx === activeIndex;
          return (
            <button
              key={cmd.id}
              type="button"
              role="option"
              aria-selected={active}
              className="fg-ac-row"
              data-ac-index={idx}
              data-slash-option={cmd.id}
              data-active={active ? 'true' : undefined}
              onMouseEnter={() => onHoverIndex(idx)}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => onRunCommand(cmd.id)}
            >
              <span className="fg-ac-title">{cmd.command}</span>
              <span className="fg-ac-desc">{cmd.description}</span>
            </button>
          );
        })
      )}
    </div>
  );
}
