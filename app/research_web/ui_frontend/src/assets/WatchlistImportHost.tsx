import React, { useEffect, useRef } from 'react';
import { Button } from '../components';
import type { AssetWorkspaceProps } from '../workspace-types';

export function WatchlistImportHost({
  accountNamespace,
  draftInstanceId,
  listsJson,
  onImportWatchlist,
}: {
  accountNamespace: string;
  draftInstanceId: string;
  listsJson: string;
  onImportWatchlist?: AssetWorkspaceProps['onImportWatchlist'];
}) {
  const hostRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    let el = host.querySelector('rwb-watchlist-import') as HTMLElement | null;
    if (!el) {
      el = document.createElement('rwb-watchlist-import');
      host.appendChild(el);
    }
    el.setAttribute('data-lists', listsJson || '[]');
    el.setAttribute('data-account-namespace', accountNamespace);
    el.setAttribute('data-draft-instance-id', draftInstanceId);
  }, [accountNamespace, draftInstanceId, listsJson]);

  return (
    <div className="asset-watchlist-import-wrap" key={`${accountNamespace}:${draftInstanceId}`}>
      <div ref={hostRef} className="asset-watchlist-import-host" />
      {onImportWatchlist ? (
        <Button
          type="button"
          variant="ghost"
          data-watchlist-quick-import=""
          onClick={() => onImportWatchlist({ listName: '默认自选' })}
        >
          导入自选清单
        </Button>
      ) : null}
    </div>
  );
}
