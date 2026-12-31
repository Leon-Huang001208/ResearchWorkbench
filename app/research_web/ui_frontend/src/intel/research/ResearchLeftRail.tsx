import React from 'react';
import type { ResearchDocRailGroup, ResearchRailTab } from './research-types';

export interface ResearchLeftRailProps {
  groups: ResearchDocRailGroup[];
  activeTab: ResearchRailTab;
  onSelectTab: (tab: ResearchRailTab) => void;
}

export function ResearchLeftRail({
  groups,
  activeTab,
  onSelectTab,
}: ResearchLeftRailProps) {
  return (
    <nav className="rwb-res-rail" data-res-rail="true" aria-label="研究洞察分类">
      {groups.map((grp, gIdx) => (
        <React.Fragment key={grp.group}>
          <div className={`rwb-res-rail-group${gIdx === 0 ? ' is-first' : ''}`}>
            {grp.group}
          </div>
          {grp.items.map((item) => {
            const isActive = activeTab === item.key;
            return (
              <button
                key={item.key}
                type="button"
                aria-pressed={isActive}
                data-res-rail-tab={item.key}
                className={`rwb-res-rail-item${isActive ? ' is-active' : ''}`}
                onClick={() => onSelectTab(item.key)}
              >
                <span className="rwb-res-rail-label">{item.label}</span>
                {item.count !== null ? (
                  <span
                    className={`rwb-res-rail-cnt${item.isHoldingAccent ? ' is-holding' : ''}`}
                  >
                    {item.count}
                  </span>
                ) : null}
              </button>
            );
          })}
        </React.Fragment>
      ))}
    </nav>
  );
}
