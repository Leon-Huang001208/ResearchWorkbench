import React, { useId, useMemo } from 'react';
import { StatusBanner } from './components';
import type { IntelWorkspaceProps } from './workspace-types';
import { toTone } from './intel/intel-shared';
import { IntelNewsWorkspace } from './IntelNewsWorkspace';
import { IntelResearchWorkspace } from './IntelResearchWorkspace';
import { IntelCalendarWorkspace } from './IntelCalendarWorkspace';
import { IndustryChain } from './IndustryChain';
import {
  AihotWorkspaceView,
  DossierWorkspaceView,
  HotWorkspaceView,
  IntelFeedView,
} from './IntelLegacyViews';
import './styles/phase3-intel.css';

export function IntelWorkspace(props: IntelWorkspaceProps) {
  const headingId = useId();
  const topNotices = useMemo(() => props.notices || [], [props.notices]);

  return (
    <div className="rwb-intel-workspace" data-rwb-react-intel="true" aria-labelledby={headingId}>
      <span id={headingId} className="sr-only">
        {props.title || '研究情报'}
      </span>

      {topNotices.length ? (
        <div className="rwb-intel-notices">
          {topNotices.map((n, idx) => (
            <StatusBanner key={n.id || `intel-notice-${idx}`} tone={toTone(n.tone)}>
              {n.text}
            </StatusBanner>
          ))}
        </div>
      ) : null}

      {props.view === 'chain' ? <IndustryChain hash={props.routeHash} onError={props.onChainError} assetHref={props.chainAssetHref} /> : null}
      {props.view === 'intel' ? <IntelFeedView props={props} /> : null}
      {props.view === 'discovery' ? <IntelNewsWorkspace props={props} /> : null}
      {props.view === 'hot' ? <HotWorkspaceView props={props} /> : null}
      {props.view === 'dossiers' ? <DossierWorkspaceView props={props} /> : null}
      {props.view === 'timeline' ? <IntelCalendarWorkspace props={props} /> : null}
      {props.view === 'search' ? <IntelResearchWorkspace props={props} /> : null}
      {props.view === 'aihot' ? <AihotWorkspaceView props={props} /> : null}
    </div>
  );
}
